"""Delta Exchange (India) as a broker of Lens Live (2027-01-01) — the same interface as Shoonya / Flattrade (base.Broker), signed with the account's own
API key (no daily sign-in). What is different at Delta and handled here, so that the order desk needs no rule of its own for it:

  · an order never ends with the day (good-till-cancelled) while Lens begins a new order book each day: the order's name carries the day ("~0102").
    Yesterday's entries and exits still open are cancelled at the first reading; yesterday's resting STOP stays until the new day's stop (or the exit)
    of the same deployment has been placed — a held position is never without one
  · an exit, a stop and a target are sent "reduce only": they can close a position, never open one
  · a whole finished order disappears from the list of open orders: it is asked for by its number, and after a lost answer the history is read
  · a limit order waits at Delta as "open", a stop as "pending" until it is touched"""
import threading
import time
from datetime import datetime

from ... import delta
from ... import fyers as fy
from .. import hours
from .base import Broker, Network, OrderState, RateLimited, Rejected, SessionExpired

KEY_TROUBLE = {"invalid_api_key", "ip_not_whitelisted_for_api_key", "UnauthorizedApiAccess", "unauthorized", "Signature Mismatch", "api_key_expired"}
CLOCK = {"SignatureExpired", "expired_signature"}
NO_POSITION = {"no_position_for_reduce_only", "no_position_left_for_reduce_only", "offset_by_reduce_only", "no_open_position"}
WHY = {"no_position_for_reduce_only": "nothing of this contract is held", "no_position_left_for_reduce_only": "nothing of this contract is held any more",
       "insufficient_commission": "Not enough money in the Delta Exchange wallet for the fee", "close_position_insufficient_margin": "Not enough money in the Delta Exchange wallet",
       "trading_blocked": "Delta Exchange has blocked trading for this account", "kyc_pending": "Delta Exchange still checks the account's documents (KYC)",
       "less_than_order_min_size": "Smaller than Delta Exchange's smallest order", "order_max_size_exceeded": "Larger than Delta Exchange takes in one order",
       "leverage_limit_exceeded": "Too large for the leverage set at Delta Exchange", "out_of_bankruptcy": "The price is too far from the market for Delta Exchange",
       "naked_short_restricted": "Delta Exchange does not allow this sale without a bought option", "position_under_liquidation": "Delta Exchange is closing this position itself",
       "max_orders_count_exceeded": "Too many open orders at Delta Exchange", "only_reduce_only_orders_allowed": "Delta Exchange takes only closing orders in this contract now"}


def num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def txt(p):
    """a price as Delta wants it: plain digits, no 1e-05"""
    return f"{p:.9f}".rstrip("0").rstrip(".")


class Delta(Broker):
    name = broker = "delta"
    max_ops = 10

    def __init__(self, client_id, secrets, public=None, base=None):
        self.uid = self.actid = client_id
        self.sec, self.pub, self.base = secrets, public or {}, base
        self.token = secrets.get("api_key")                          # (the key IS the sign-in: it works until it is deleted)
        self.lock = threading.RLock()
        self.pid, self.sym = {}, {}                                  # contract ↔ Delta's number of it
        self.done = {}                                               # oid → a finished order of today (never changes again)
        self.live = {}                                               # oid → Lens's order that was open at the last reading
        self.old = {}                                                # oid → (name without the day, product) of an earlier day's stop still resting
        self.again, self.day, self.touched = True, None, {}
        self.calls = []

    # ── the wire ──
    def _call(self, method, path, query=None, body=None):
        if not (self.sec.get("api_key") and self.sec.get("api_secret")):
            raise SessionExpired("Save the API key and secret of Delta Exchange first")
        for k in range(2):
            t0 = time.perf_counter()
            try:
                return delta.call(path, query, method, body, self.sec["api_key"], self.sec["api_secret"], timeout=10, tries=2 if method == "GET" else 1, base=self.base)
            except delta.Offline as e:
                raise Network(str(e)) from None
            except delta.Refused as e:
                if e.code in CLOCK and k == 0:                       # (Delta looked at it too late: it did nothing with it)
                    continue
                if e.code == "rate_limit_exceeded" or e.http == 429:
                    raise RateLimited(str(e)) from None
                if e.http >= 500:                                    # an order may have arrived all the same: looked for, never repeated blindly
                    raise Network(str(e)) from None
                if e.code in KEY_TROUBLE or e.http == 401:
                    raise SessionExpired(str(e)) from None
                r = Rejected(WHY.get(e.code) or str(e))
                r.code = e.code
                raise r from None
            finally:
                self.calls = (self.calls + [(time.time(), path, int((time.perf_counter() - t0) * 1000))])[-200:]

    def _pages(self, path, query, most=20):
        out, after = [], None
        for _ in range(most):
            r = self._call("GET", path, {**query, "page_size": 100, **({"after": after} if after else {})})
            out += r.get("result") or []
            after = (r.get("meta") or {}).get("after")
            if not after or not r.get("result"):
                return out
        raise Network("Delta Exchange's order list is longer than expected")

    def login(self):
        g = delta.key_check(self.sec.get("api_key"), self.sec.get("api_secret"), base=self.base)
        if not g["ok"]:
            raise Rejected(g["note"])
        return {"name": self.uid, "actid": self.uid, "wallet": g["wallet"]}

    def logout(self):
        pass                                                         # (nothing to end: the key stays until it is deleted at Delta)

    def product(self, c):
        """Delta's number of a contract"""
        if c.tsym not in self.pid:
            r = self._call("GET", f"/v2/products/{c.tsym}").get("result") or {}
            if not r.get("id"):
                raise Rejected(f"Delta Exchange has no contract {c.tsym} now")
            self._know(r["id"], c.tsym)
        return self.pid[c.tsym]

    def _know(self, pid, sym):
        if pid and sym:
            self.pid[sym], self.sym[int(pid)] = int(pid), sym

    # ── the day in an order's name ──
    @staticmethod
    def _end():
        return f"~{hours.day():%m%d}"

    def _roll(self):
        """a new day in a running client: yesterday's book is over"""
        d = hours.day()
        if d != self.day:
            self.day, self.again = d, True
            self.done, self.live, self.touched = {}, {}, {}

    # ── orders ──
    def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
        part = (tag.split(":") + [""] * 4)[3]
        closing = part.startswith(("out", "sl", "tp", "fix")) or tag.startswith("LENS-CLOSE")
        with self.lock:
            self._roll()
        pid = self.product(c)
        body = {"product_id": pid, "size": int(qty), "side": "buy" if side == "B" else "sell", "order_type": "limit_order", "limit_price": txt(price),
                "time_in_force": "gtc", "client_order_id": (tag + self._end())[:32]}
        if kind == "SL-LMT":
            body.update(stop_order_type="stop_loss_order", stop_price=txt(trigger), stop_trigger_method="last_traded_price")
        if closing:
            body["reduce_only"] = True
        if part.startswith("out"):
            self._drop_old(tag, pid)                                 # (yesterday's stop beside the exit could fill too)
        try:
            r = self._call("POST", "/v2/orders", body=body).get("result") or {}
        except Network:
            self.again = True                                        # it may have reached Delta and be finished already: the next reading looks in the history too
            raise
        if not r.get("id"):
            raise Rejected("no order number in Delta Exchange's answer")
        oid = str(r["id"])
        with self.lock:
            self.touched[pid] = time.time()
            self.live[oid] = self._state({**r, "product_symbol": c.tsym, "client_order_id": body["client_order_id"]})
        if part.startswith("sl"):
            self._drop_old(tag, pid)
        return oid

    def _drop_old(self, tag, pid):
        """an earlier day's stop of this deployment in this contract: cancelled now that today's order takes its place"""
        dep = tag.split(":")[0]
        for oid, (name, p) in list(self.old.items()):
            if p == pid and name.split(":")[0] == dep:
                try:
                    self._call("DELETE", "/v2/orders", body={"id": int(oid), "product_id": pid})
                except Rejected:                                     # (gone already)
                    pass
                self.old.pop(oid, None)

    def modify(self, oid, c, qty, kind, price, trigger=None):
        o = self.live.get(str(oid))
        body = {"id": int(oid), "product_id": self.product(c), "limit_price": txt(price), "size": int(qty) + (o.filled if o else 0)}      # (Delta: the total size)
        if kind == "SL-LMT":
            body["stop_price"] = txt(trigger)
        self._call("PUT", "/v2/orders", body=body)

    def cancel(self, oid):
        o = self.live.get(str(oid)) or self.done.get(str(oid))
        if o is None or not self.pid.get(o.tsym):
            r = self._call("GET", f"/v2/orders/{int(oid)}").get("result") or {}
            pid = r.get("product_id")
        else:
            pid = self.pid[o.tsym]
        self._call("DELETE", "/v2/orders", body={"id": int(oid), "product_id": pid})

    def _state(self, r):
        size, left = int(num(r.get("size")) or 0), int(num(r.get("unfilled_size")) or 0)
        self._know(r.get("product_id"), r.get("product_symbol"))
        st, filled = r.get("state"), max(0, size - left)
        name = str(r.get("client_order_id") or "")
        at = num(r.get("updated_at")) or num(r.get("created_at"))
        if at is None and isinstance(r.get("updated_at") or r.get("created_at"), str):
            try:
                at = datetime.fromisoformat((r.get("updated_at") or r["created_at"]).replace("Z", "+00:00")).timestamp()
            except ValueError:
                at = None
        at = at / 1e6 if at and at > 1e12 else at
        t = datetime.fromtimestamp(at, fy.IST) if at else None
        why = str(r.get("cancellation_reason") or "").replace("_", " ")
        return OrderState(oid=str(r.get("id")), tag=name.rsplit("~", 1)[0], qty=size, filled=filled, avg=num(r.get("average_fill_price")) if filled else None,
                          status="open" if st in ("open", "pending") else "complete" if filled >= size > 0 else "cancelled",
                          price=num(r.get("limit_price")), trigger=num(r.get("stop_price")), kind="SL-LMT" if r.get("stop_order_type") else "LMT",
                          side="B" if r.get("side") == "buy" else "S", tsym=r.get("product_symbol") or self.sym.get(int(r.get("product_id") or 0), ""),
                          reason="" if st in ("open", "pending", "closed") or why == "cancelled by user" else why,
                          raw={"exch": "DELTA", "day": name.rsplit("~", 1)[1] if "~" in name else None, "state": st, "fee": num(r.get("paid_commission")),
                               "at": f"{t:%Y-%m-%d %H:%M:%S}" if t else "", "norentm": f"{t:%H:%M:%S %d-%m-%Y}" if t else ""})

    def orders(self):
        """today's order book: what is open now, and every order of today that has finished"""
        with self.lock:
            self._roll()
            again, end = self.again, self._end()[1:]
        rows = [self._state(r) for r in self._pages("/v2/orders", {"states": "open,pending"})]
        openn, stale = {}, []
        for o in rows:
            d = o.raw["day"]
            if d is None or d == end:
                openn[o.oid] = o
            elif (o.tag.split(":") + [""] * 4)[3].startswith("sl"):
                self.old[o.oid] = (o.tag, self.pid.get(o.tsym))
            else:
                stale.append(o)
        for o in stale:                                              # yesterday's entry / exit / target: over
            try:
                self._call("DELETE", "/v2/orders", body={"id": int(o.oid), "product_id": self.pid.get(o.tsym)})
            except Rejected:
                pass
        if again:
            t0 = delta.day_start(hours.day())
            for r in self._pages("/v2/orders/history", {"start_time": t0 * 1_000_000}):
                o = self._state(r)
                if o.status != "open" and o.raw["day"] in (None, end):
                    self.done[o.oid] = o
        for oid, was in list(self.live.items()):                     # finished since the last reading
            if oid not in openn and oid not in self.done:
                o = self._state(self._call("GET", f"/v2/orders/{int(oid)}").get("result") or {})
                if o.status == "open":                               # (placed while the list was being read)
                    openn[oid] = o
                else:
                    self.done[oid] = o
                    self.touched[self.pid.get(o.tsym)] = time.time()
        with self.lock:
            self.live = {**{k: v for k, v in self.live.items() if k not in self.done}, **{k: v for k, v in openn.items() if k not in self.done}}
            if again:
                self.again = False
            return list(self.live.values()) + list(self.done.values())

    # ── what is held ──
    def _held(self):
        rows = {}
        for r in self._call("GET", "/v2/positions/margined").get("result") or []:
            self._know(r.get("product_id"), r.get("product_symbol"))
            rows[int(r["product_id"])] = {"symbol": r.get("product_symbol"), "size": int(num(r.get("size")) or 0), "entry": num(r.get("entry_price")),
                                          "liq": num(r.get("liquidation_price")), "margin": num(r.get("margin"))}
        now = time.time()
        for pid in [p for p, at in self.touched.items() if p and now - at < 120]:       # that list may be 10 s late: what Lens just traded is asked for directly
            r = self._call("GET", "/v2/positions", {"product_id": pid}).get("result") or {}
            r = r[0] if isinstance(r, list) and r else r
            size = int(num((r or {}).get("size")) or 0) if isinstance(r, dict) else 0
            rows[pid] = {**rows.get(pid, {"liq": None, "margin": None}), "symbol": self.sym.get(pid), "size": size, "entry": num((r or {}).get("entry_price")) if r else None}
        return rows

    def positions(self):
        return {r["symbol"]: r["size"] for r in self._held().values() if r["symbol"] and r["size"]}

    def position_rows(self):
        return [{"exch": "DELTA", "tsym": r["symbol"], "netqty": str(r["size"]), "prd": "M", "netavgprc": r["entry"], "lp": self._last(r["symbol"]), "liq": r["liq"]}
                for r in self._held().values() if r["symbol"] and r["size"]]

    def _last(self, symbol):
        try:
            t = delta.call(f"/v2/tickers/{symbol}", tries=1, timeout=5, base=self.base).get("result") or {}
            return num(t.get("close")) or num(t.get("mark_price"))
        except (delta.Offline, delta.Refused):
            return None

    def funds(self, seg=None):
        rate = float(self.pub.get("usd_inr") or 85)
        rows = self._call("GET", "/v2/wallet/balances").get("result") or []
        inr = lambda w, k: num(w.get(f"{k}_inr")) if num(w.get(f"{k}_inr")) is not None else (num(w.get(k)) or 0) * (1 if w.get("asset_symbol") == "INR" else rate)   # noqa: E731
        rows = [w for w in rows if w.get("asset_symbol") in ("USD", "USDT", "INR")]
        return {"cash": round(sum(inr(w, "available_balance") for w in rows), 2), "marginused": round(sum(inr(w, "blocked_margin") for w in rows), 2)}
