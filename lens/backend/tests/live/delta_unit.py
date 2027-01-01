"""Delta Exchange live (2027-01-01) against a fake Delta Exchange — nothing real is sent:
  LIVE_MARKET=delta python -m tests.live.delta_unit          (one-off container, no network)
Checks: the day (17:30 → 17:29), the signed calls, place / change / cancel / stop, a partly filled order, a lost answer, the new day (yesterday's stop kept
until today's stands, yesterday's other orders cancelled), reduce-only exits, the order desk from entry to exit, the Live test, the price messages → minute bars."""
import asyncio
import hashlib
import hmac
import json
import os
import threading
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

os.environ["LIVE_MARKET"] = "delta"
os.environ.setdefault("DATABASE_URL", "postgresql://x@127.0.0.1/x")

from app import delta  # noqa: E402
from app import fyers as fy  # noqa: E402
from app.live import hours  # noqa: E402
from app.live.brokers.base import Contract, Network, Rejected, SessionExpired, round_tick  # noqa: E402
from app.live.brokers.delta import Delta, txt  # noqa: E402
from app.live.deltatest import DeltaTest  # noqa: E402

FAILS = []
KEY, SEC = "key1", "secret1"


def ok(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


class Fake:
    """enough of Delta Exchange: one wallet, limit and stop orders matched against one price a contract"""

    def __init__(self):
        self.px = {"BTCUSD": 100000.0, "C-BTC-100000-020127": 500.0}
        self.ids = {"BTCUSD": 27, "C-BTC-100000-020127": 901}
        self.orders, self.pos, self.n, self.log = {}, {}, 1000, []
        self.lose = self.part = self.down = None
        self.lock = threading.RLock()
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def out(self, code, j):
                b = json.dumps(j).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def go(self):
                u = urlsplit(self.path)
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                with me.lock:
                    me.log.append((self.command, u.path, json.loads(body) if body else q))
                    if me.down:
                        return self.out(me.down, {})
                    if not u.path.startswith(("/v2/tickers", "/v2/products")):
                        want = hmac.new(SEC.encode(), (self.command + self.headers.get("timestamp", "") + u.path + ("?" + u.query if u.query else "") + body).encode(), hashlib.sha256).hexdigest()
                        if self.headers.get("api-key") != KEY:
                            return self.out(401, {"success": False, "error": {"code": "invalid_api_key"}})
                        if self.headers.get("signature") != want:
                            return self.out(401, {"success": False, "error": {"code": "Signature Mismatch"}})
                    r = me.do(self.command, u.path, q, json.loads(body) if body else {})
                    if self.command == "POST" and me.lose:
                        me.lose = None
                        self.connection.close()                  # the order is in, its answer is lost
                        return None
                if r.get("error"):
                    return self.out(400, {"success": False, "error": r["error"]})
                return self.out(200, {"success": True, **r})
            do_GET = do_POST = do_PUT = do_DELETE = go
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.handle_error = lambda *a: None
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}"

    def fill(self, o, n, px):
        n = min(n, o["unfilled_size"])
        s = 1 if o["side"] == "buy" else -1
        p = self.pos.get(o["product_symbol"], 0)
        if o.get("reduce_only"):
            n = min(n, max(0, -s * p))
        if n <= 0:
            return
        done = o["size"] - o["unfilled_size"]
        o["average_fill_price"] = str(((float(o["average_fill_price"] or 0)) * done + px * n) / (done + n))
        o["unfilled_size"] -= n
        o["paid_commission"] = str(n * px * 0.001 * 0.0005)
        self.pos[o["product_symbol"]] = p + s * n
        if not o["unfilled_size"]:
            o["state"] = "closed"

    def match(self):
        for o in self.orders.values():
            px, lim, buy = self.px[o["product_symbol"]], float(o["limit_price"]), o["side"] == "buy"
            if o["state"] == "pending" and (px >= float(o["stop_price"]) if buy else px <= float(o["stop_price"])):
                o["state"] = "open"
            if o["state"] == "open" and (px <= lim if buy else px >= lim):
                self.fill(o, self.part or 10 ** 9, px)

    def set(self, sym, px):
        with self.lock:
            self.px[sym] = px
            self.match()

    def do(self, m, p, q, b):
        sym = {v: k for k, v in self.ids.items()}
        if p.startswith("/v2/products/"):
            s = p.rsplit("/", 1)[1]
            return {"result": {"id": self.ids[s], "symbol": s}} if s in self.ids else {"error": {"code": "not_found"}}
        if p.startswith("/v2/tickers/"):
            x = self.px[p.rsplit("/", 1)[1]]
            return {"result": {"close": x, "mark_price": str(x), "quotes": {"best_bid": str(x), "best_ask": str(x)}}}
        if p == "/v2/wallet/balances":
            return {"result": [{"asset_symbol": "USD", "available_balance": "5.8", "available_balance_inr": "500", "blocked_margin": "0", "blocked_margin_inr": "0"}]}
        if p == "/v2/positions/margined":
            return {"result": [{"product_id": self.ids[s], "product_symbol": s, "size": n, "entry_price": "1"} for s, n in self.pos.items() if n]}
        if p == "/v2/positions":
            return {"result": {"size": self.pos.get(sym[int(q["product_id"])], 0), "entry_price": "1"}}
        if p == "/v2/orders/history":
            return {"result": [o for o in self.orders.values() if o["state"] in ("closed", "cancelled")], "meta": {"after": None}}
        if p == "/v2/orders" and m == "GET":
            rows = [o for o in self.orders.values() if o["state"] in q["states"].split(",")]
            i = int(q.get("after") or 0)
            n = 2                                                # (two a page: the pages are followed)
            return {"result": rows[i:i + n], "meta": {"after": str(i + n) if i + n < len(rows) else None}}
        if p.startswith("/v2/orders/") and m == "GET":
            return {"result": self.orders[int(p.rsplit("/", 1)[1])]}
        if p == "/v2/orders" and m == "POST":
            s = sym[b["product_id"]]
            if b.get("reduce_only") and not (self.pos.get(s, 0) * (1 if b["side"] == "sell" else -1) > 0):
                return {"error": {"code": "no_position_for_reduce_only"}}
            if any(o["client_order_id"] == b["client_order_id"] and o["state"] in ("open", "pending") for o in self.orders.values()):
                return {"error": {"code": "duplicate_client_order_id"}}
            self.n += 1
            self.orders[self.n] = o = {**b, "id": self.n, "product_symbol": s, "unfilled_size": b["size"], "state": "pending" if b.get("stop_price") else "open",
                                       "average_fill_price": None, "created_at": int(time.time() * 1e6)}
            self.match()
            return {"result": o}
        o = self.orders.get(b.get("id"))
        if not o or o["state"] not in ("open", "pending"):
            return {"error": {"code": "open_order_not_found"}}
        if m == "DELETE":
            o["state"] = "cancelled"
            return {"result": o}
        o["unfilled_size"] = b["size"] - (o["size"] - o["unfilled_size"])
        o.update({k: b[k] for k in ("size", "limit_price", "stop_price") if k in b})
        self.match()
        return {"result": o}


def client(f, key=KEY):
    return Delta("t", {"api_key": key, "api_secret": SEC}, base=f.base)


def wait(n, oid):
    return next((o for o in n.orders() if o.oid == oid), None)


def days():
    at = lambda *a: datetime(*a, tzinfo=fy.IST)                  # noqa: E731
    ok(hours.DELTA and hours.day(at(2027, 1, 1, 17, 29)) == date(2027, 1, 1) and hours.day(at(2027, 1, 1, 17, 30)) == date(2027, 1, 2), "the day changes at 17:30")
    ok(hours.place("DELTA", at(2027, 1, 1, 17, 30)) == 0 and hours.place("DELTA", at(2027, 1, 2, 0, 0)) == 390 and hours.place("DELTA", at(2027, 1, 2, 17, 29)) == 1439, "17:30 is minute 0, midnight 390, 17:29 the last one")
    ok(hours.in_session("DELTA", at(2027, 1, 3, 4, 0)), "open on a Sunday night")
    ok(txt(0.00001234) == "0.00001234" and txt(95000.5) == "95000.5", "prices are written out in full")
    ok(round_tick(0.00001234, 0.00000001, up=True) == 0.00001234, "a coin's tiny price keeps its digits")


def orders():
    f = Fake()
    n, c = client(f), Contract("DELTA", "BTCUSD", tick=0.5)
    ok(n.login()["wallet"] == 500 and n.funds()["cash"] == 500, "the key signs in, the wallet is read in rupees")
    try:
        client(f, "wrong").orders()
        ok(False, "a wrong key is refused")
    except SessionExpired:
        ok(True, "a wrong key is refused")
    a = [n.place(c, "B", 2, "LMT", 90000 + k, tag=f"7:1:{k}:in0") for k in range(5)]
    ok(len(n.orders()) == 5 and all(o.status == "open" for o in n.orders()), "five waiting orders over three pages are all read")
    ok({o.tag for o in n.orders()} == {f"7:1:{k}:in0" for k in range(5)}, "the names come back without the day")
    n.modify(a[0], c, 2, "LMT", 91000)
    ok(wait(n, a[0]).price == 91000, "changed price read back")
    n.cancel(a[0])
    ok(wait(n, a[0]).status == "cancelled", "a cancelled order stays in today's book")
    f.part = 1
    f.set("BTCUSD", 90001.0)
    f.part = None
    o = wait(n, a[1])
    ok(o.filled == 1 and o.status == "open", "a partly filled order: 1 of 2, still open")
    n.modify(a[1], c, 1, "LMT", 90001.5)                         # (the desk passes what is still to be filled)
    f.set("BTCUSD", 90001.5)
    o = wait(n, a[1])
    ok(o.status == "complete" and o.qty == 2 and o.filled == 2, "the rest changed and filled: 2 of 2, never 3")
    for x in a[2:]:
        if wait(n, x).status == "open":
            n.cancel(x)
    ok(n.positions().get("BTCUSD") == sum(o.filled for o in n.orders()), "the position equals what the orders filled")
    # a lost answer
    f.lose = True
    try:
        n.place(c, "B", 1, "LMT", 95000, tag="7:2:0:in0")
        ok(False, "a lost answer is said")
    except Network:
        ok(True, "a lost answer is said, the order is not sent a second time")
    got = [o for o in n.orders() if o.tag == "7:2:0:in0"]
    ok(len(got) == 1 and got[0].status == "complete" and sum(m == "POST" and b.get("client_order_id", "").startswith("7:2:0") for m, _, b in f.log) == 1, "… and found again by its name, already filled")
    # exits only close
    try:
        n.place(Contract("DELTA", "C-BTC-100000-020127", tick=0.1), "S", 1, "LMT", 400, tag="7:3:0:out0")
        ok(False, "an exit without a position is refused")
    except Rejected as e:
        ok("held" in str(e), "an exit without a position is refused — it can never open a sale")
    f.down = 503
    try:
        n.place(c, "B", 1, "LMT", 1, tag="7:9:0:in0")
        ok(False, "Delta down")
    except Network:
        ok(True, "Delta down while placing = not known, looked for afterwards")
    f.down = None


def new_day():
    f = Fake()
    real = hours.day
    c = Contract("DELTA", "BTCUSD", tick=0.5)
    try:
        hours.day = lambda n=None: date(2027, 1, 1)
        n = client(f)
        n.place(c, "B", 1, "LMT", 101000, tag="7:1:0:in0")
        sl = n.place(c, "S", 1, "SL-LMT", 98000, 99000, tag="7:1:0:sl0")
        far = n.place(c, "B", 1, "LMT", 50000, tag="8:1:0:in0")
        ok({o.status for o in n.orders() if o.oid in (sl, far)} == {"open"}, "day 1: bought, its stop and a far order rest")
        for who in ("the running service", "a restarted service"):
            hours.day = lambda n=None: date(2027, 1, 2)
            m = n if who.startswith("the") else client(f)
            book = m.orders()
            ok(not book, f"{who}: the new day's book is empty")
            ok(f.orders[int(sl)]["state"] == "pending", f"{who}: the held position's stop stays at Delta over 17:30")
            ok(f.orders[int(far)]["state"] == "cancelled", f"{who}: yesterday's entry is cancelled")
        ok(m.positions() == {"BTCUSD": 1}, "the position is still there")
        s2 = m.place(c, "S", 1, "SL-LMT", 98500, 99500, tag="7:0:0:sl0")
        ok(f.orders[int(sl)]["state"] == "cancelled" and f.orders[int(s2)]["state"] == "pending", "today's stop stands, then yesterday's goes")
        order = [(x[0], x[2].get("client_order_id") or x[2].get("id")) for x in f.log if x[0] in ("POST", "DELETE")][-2:]
        ok(order[0][0] == "POST" and order[1][0] == "DELETE", "in this order: never a moment without a stop")
        f.set("BTCUSD", 99400.0)
        ok(m.positions() == {} and f.pos["BTCUSD"] == 0, "the stop closes it, once")
    finally:
        hours.day = real


def desk():
    from app.live.orders import Desk
    from app.live.brokercheck import S as S0
    f = Fake()
    n, c = client(f), Contract("DELTA", "BTCUSD", tick=0.5)
    ev = []

    async def go():
        d = Desk(n, lambda c_: f.px[c_.tsym], on_event=lambda k, x: ev.append((k, x)), poll=0.2)
        d.start()
        try:
            await d.refresh()
            got, avg, why = await d.enter("7:1:0", c, "B", 3, S0)
            ok(got == 3 and avg == 100000.0, f"the order desk buys 3 contracts ({why or 'filled'})")
            await d.protect("7:1:0", 99000.0, None, S0)
            await d.refresh()
            ok(any(o["state"] == "pending" and o["reduce_only"] for o in f.orders.values()), "its stop rests at Delta, closing only")
            await d.move_sl("7:1:0", 99500.0, S0)
            await d.refresh()
            ok(any(o["state"] == "pending" and float(o["stop_price"]) == 99500 for o in f.orders.values()), "the trailed stop is moved there")
            tot, xavg = await d.exit("7:1:0", S0, "test")
            await d.refresh()
            ok(tot == 3 and f.pos["BTCUSD"] == 0, f"the desk sells all 3 ({tot} at {xavg})")
            ok(not [o for o in f.orders.values() if o["state"] in ("open", "pending")], "nothing is left open at Delta")
            # the stop fires at Delta
            await d.enter("7:2:0", c, "B", 1, S0)
            await d.protect("7:2:0", 99000.0, None, S0)
            f.set("BTCUSD", 99000.0)
            await asyncio.sleep(1)
            await d.refresh()
            sold = sum(o["size"] - o["unfilled_size"] for o in f.orders.values() if o["side"] == "sell")
            tot, _ = await d.exit("7:2:0", S0, "test")
            ok(f.pos["BTCUSD"] == 0 and sold == 4 and sum(o["size"] - o["unfilled_size"] for o in f.orders.values() if o["side"] == "sell") == 4,
               "a stop filled at Delta is seen; an exit at the same moment sells nothing twice")
        finally:
            await d.stop()
    asyncio.run(go())


def test():
    f = Fake()
    n, seen = client(f), []
    t = DeltaTest(n, 0.5, 0.085, lambda s: seen.append(len(s)), lambda *a: None, lambda: False, sym="BTCUSD")
    out, s = t.run(["read", "never", "real"])
    for x in t.steps:
        print("    ", x["ok"], x["text"])
    ok(out == "done" and s["failed"] == 0 and s["passed"] >= 12, f"the Live test passes ({s})")
    ok(f.pos.get("BTCUSD", 0) == 0 and not [o for o in f.orders.values() if o["state"] in ("open", "pending")], "… and leaves nothing behind")
    ok(max(o["size"] for o in f.orders.values()) == 1, "… never more than one contract")
    f = Fake()
    f.pos["BTCUSD"] = 4
    t = DeltaTest(client(f), 0.5, 0.085, lambda s: None, lambda *a: None, lambda: False, sym="BTCUSD")
    out, _ = t.run(["real"])
    ok(out == "stopped" and not f.orders and f.pos["BTCUSD"] == 4, "an own position is never touched: the real part is left out")


def prices():
    from app.live.feeds.delta_feed import Line
    from app.live.hub import Hub
    day = hours.day()
    base = {"fyers": None, "dhan_id": None, "upstox": None, "mkt": "DELTA"}
    inst = [{"i": 0, "key": "DX", "under": "BTCUSD", "kind": "INDEX", "symbol": ".DEXBTUSD", **base}, {"i": 1, "key": "DF", "under": "BTCUSD", "kind": "FUT", "symbol": "BTCUSD", **base},
            {"i": 2, "key": "DO", "under": "BTCUSD", "kind": "OPT", "symbol": f"C-BTC-100000-{day:%d%m%y}", **base}]
    h = Hub(inst, day)
    L = Line(h)
    ch, ids = L.channels({"BTCUSD"})
    ok({x["name"] for x in ch} == {"trades", "spot_price", "mark_price"} and ids == [0, 1, 2] and ch[0]["symbols"] == ["BTCUSD", f"BTC-{day:%d%m%y}"], f"asked for: {ch}")
    m0 = int(time.time()) // 60 * 60 - 180
    opt = inst[2]["symbol"]
    for k, (px, n) in enumerate([(100, 2), (105, 3), (95, 1), (101, 4)]):
        L.take({"type": "trades", "sy": "BTCUSD", "t": (m0 + 5 + k * 10) * 1e6, "p": str(px), "s": n})
    L.take({"type": "spot_price", "sy": ".DEXBTUSD", "ts": (m0 + 7) * 1e6, "p": "100.5"})
    L.take({"type": "trades", "sy": opt, "t": (m0 + 9) * 1e6, "p": "50", "s": 1})
    L.take({"type": "mark_price", "sy": "MARK:" + opt, "ts": (m0 + 20) * 1e6, "p": "77"})
    L.take({"type": "trades", "sy": "BTCUSD", "t": (m0 + 65) * 1e6, "p": "110", "s": 7})
    L.take({"type": "mark_price", "sy": "MARK:" + opt, "ts": (m0 + 70) * 1e6, "p": "52"})
    h.flush()
    h.minute(m0 + 120)
    u = h.at("DELTA", (m0 + 19800) // 60)
    if not 0 <= u < 1438:
        print("  (at the day's edge: the bar check is left out)")
        return
    a = h.today([0, 1, 2], u + 1)
    ok(list(a[1, u, :5]) == [100, 105, 95, 101, 10], f"the perpetual's minute: open 100 high 105 low 95 close 101 volume 10 → {list(a[1, u, :5])}")
    ok(list(a[1, u + 1, [0, 3, 4]]) == [110, 110, 7], f"the next minute's volume counts its own trades only → {list(a[1, u + 1, [0, 3, 4]])}")
    ok(a[0, u, 3] == 100.5, "the index price is the price line")
    ok(a[2, u, 3] == 50 and a[2, u + 1, 3] == 52, "an option: its trade; in a minute without one Delta's fair price")
    ok(not L.take({"type": "heartbeat"}), "a heartbeat is no price")


def main():
    for g in (days, orders, new_day, desk, test, prices):
        print("── " + g.__name__, flush=True)
        g()
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
