"""The Live test of a Delta Exchange account (Brokers → Live test, 2027-01-01): the same three parts as the other brokers', with one contract of XRPUSD (1 XRP, about ₹65:
it fits any wallet at any leverage — one BTCUSD contract needs about ₹4,200 at 1×) — through the same connection (brokers/delta.py) the live quants use.
  read    the key, the money, the order list, the positions — nothing is sent
  never   a buy limit 3 % below the price: placed, read back, changed, cancelled — it cannot fill
  real    one contract bought, its stop loss placed at Delta, moved, cancelled, then sold (the position read before and after)"""
import time

from .. import delta
from .brokers.base import BrokerError, Contract, round_tick

SYM = "XRPUSD"


class Broke(Exception):
    pass


class DeltaTest:
    def __init__(self, n, tick, unit, save, log, stopped, sym=SYM):
        self.sym, self.dec = sym, max(1, len(f"{tick:.10f}".rstrip("0").split(".")[1]))   # (the price's own decimals)
        self.n, self.save, self.log, self.stopped, self.unit = n, save, log, stopped, unit
        self.c = Contract(exch="DELTA", tsym=self.sym, lot=1, tick=tick)
        self.steps, self.pnl, self.fee, self.mine, self.k = [], None, 0.0, {}, 0

    def step(self, ok, text):
        self.steps.append({"case": f"D{len(self.steps) + 1}", "ok": ok, "at": time.strftime("%H:%M:%S"), "text": text})
        self.save(self.steps)
        return ok

    def summary(self):
        return {"passed": sum(s["ok"] is True for s in self.steps), "failed": sum(s["ok"] is False for s in self.steps), "notes": sum(s["ok"] is None for s in self.steps),
                **({"pnl": round(self.pnl, 2)} if self.pnl is not None else {})}

    def price(self):
        t = delta.call(f"/v2/tickers/{self.sym}", tries=2, timeout=8, base=self.n.base).get("result") or {}
        q = t.get("quotes") or {}
        return float(t["close"]), float(q.get("best_bid") or t["close"]), float(q.get("best_ask") or t["close"])

    def place(self, part, side, kind, px, trg=None):
        self.k += 1
        tag = f"LENS-TEST:{int(time.time()) % 100000}:{self.k}:{part}"
        oid = self.n.place(self.c, side, 1, kind, px, trg, tag=tag)
        self.mine[oid] = part
        self.log({"step": "placed", "tsym": self.sym, "side": side, "kind": kind, "price": px, "trigger": trg, "qty": 1}, tag, oid)
        return oid

    def order(self, oid, want=None, secs=8):
        end = time.time() + secs
        while True:
            o = next((x for x in self.n.orders() if x.oid == oid), None)
            if (o is not None and (want is None or o.status in want)) or time.time() > end:
                return o
            time.sleep(0.5)

    def holds(self):
        return self.n.positions().get(self.sym, 0)

    def near(self, side, pct):
        p, bid, ask = self.price()
        v = (ask if side == "B" else bid) * (1 + pct / 100)
        return p, round_tick(v, self.c.tick, up=side == "B")

    def run(self, parts, trips=1):
        try:
            f = self.n.funds()
            self.step(True, f"The key works. Free money: ₹{f['cash']:,.2f}" + (f", in use: ₹{f['marginused']:,.2f}" if f.get("marginused") else ""))
            book, pos = self.n.orders(), self.n.positions()
            self.step(True, f"Read: {len(book)} orders today, {len(pos)} open position{'s' if len(pos) != 1 else ''}")
            if "never" in parts:
                self.never()
            if "real" in parts:
                for _ in range(trips):
                    self.trip()
            return "done", self.summary()
        except Broke as e:
            self.step(None, str(e))
            return "stopped", self.summary()
        except (BrokerError, delta.Offline, delta.Refused) as e:
            self.step(False, f"Delta Exchange said: {e}")
            return "failed", self.summary()
        finally:
            self.clean()

    def check(self):
        if self.stopped():
            raise Broke("You stopped the test")

    def never(self):
        self.check()
        p, px = self.near("B", -3)
        oid = self.place("in0", "B", "LMT", px)
        self.step(True, f"Order placed: buy 1 {self.sym} at {px:,.{self.dec}f}, 3 % below the price ({p:,.{self.dec}f}) — order {oid}")
        o = self.order(oid)
        self.step(bool(o and o.status == "open" and o.qty == 1 and abs((o.price or 0) - px) < 1e-9), f"Read back: {o.status if o else 'not found'} at {o.price if o else '—'}")
        px2 = round_tick(px * 0.995, self.c.tick, up=False)
        self.n.modify(oid, self.c, 1, "LMT", px2)
        time.sleep(0.6)
        o = self.order(oid)
        self.step(bool(o and abs((o.price or 0) - px2) < 1e-9 and o.qty == 1), f"Changed to {px2:,.{self.dec}f}: the order shows {o.price if o else '—'}")
        self.n.cancel(oid)
        o = self.order(oid, ("cancelled", "complete"))
        self.step(bool(o and o.status == "cancelled" and not o.filled), f"Cancelled: {o.status if o else 'not found'}")

    def trip(self):
        self.check()
        h0 = self.holds()
        if h0:
            raise Broke(f"The account already holds {h0} {self.sym} — the real part is left out (it would mix with your position)")
        p, px = self.near("B", 0.1)
        oid = self.place("in1", "B", "LMT", px)
        o = self.order(oid, ("complete", "cancelled"))
        if not o or o.status != "complete":
            self.n.cancel(oid)
            o = self.order(oid, ("complete", "cancelled"))
            if not o or not o.filled:
                raise Broke(f"The buy at {px:,.{self.dec}f} did not fill — cancelled, nothing bought")
        buy = o.avg
        self.fee += o.raw.get("fee") or 0
        self.step(True, f"Bought 1 {self.sym} at {buy:,.{self.dec}f} (limit {px:,.{self.dec}f}, last price {p:,.{self.dec}f})")
        h = self.holds()
        self.step(h == 1, f"The position list shows {h}")
        trg = round_tick(buy * 0.99, self.c.tick, up=False)
        sid = self.place("sl", "S", "SL-LMT", round_tick(trg * 0.995, self.c.tick, up=False), trg)
        o = self.order(sid)
        self.step(bool(o and o.status == "open" and abs((o.trigger or 0) - trg) < 1e-9), f"Stop loss at Delta: trigger {o.trigger if o else '—'} ({o.raw.get('state') if o else 'not found'})")
        trg2 = round_tick(buy * 0.992, self.c.tick, up=False)
        self.n.modify(sid, self.c, 1, "SL-LMT", round_tick(trg2 * 0.995, self.c.tick, up=False), trg2)
        time.sleep(0.6)
        o = self.order(sid)
        self.step(bool(o and abs((o.trigger or 0) - trg2) < 1e-9), f"Stop loss moved up to {o.trigger if o else '—'}")
        self.n.cancel(sid)
        o = self.order(sid, ("cancelled", "complete"))
        self.step(bool(o and o.status == "cancelled"), f"Stop loss cancelled: {o.status if o else 'not found'}")
        self.sell(buy)

    def sell(self, buy=None):
        for k in range(4):
            if self.holds() <= 0:
                break
            p, px = self.near("S", -0.1 * (k + 1))
            oid = self.place(f"out{k}", "S", "LMT", px)
            o = self.order(oid, ("complete", "cancelled"))
            if o and o.status == "open":
                self.n.cancel(oid)
                o = self.order(oid, ("complete", "cancelled"))
            if o and o.filled:
                self.fee += o.raw.get("fee") or 0
                if buy:
                    self.pnl = (self.pnl or 0) + (o.avg - buy) * self.unit
                self.step(True, f"Sold at {o.avg:,.{self.dec}f} (limit {px:,.{self.dec}f})" + (f" · result ₹{(o.avg - buy) * self.unit:,.2f} before fees, fees so far {self.fee:.5f} USD" if buy else ""))
        h = self.holds()
        self.step(h == 0, "Nothing is held any more" if h == 0 else f"STILL HELD: {h} {self.sym} — close it in the Delta Exchange app")

    def clean(self):
        """whatever happened: the test's own open orders go, and what it bought and still holds is sold"""
        try:
            left = [o for o in self.n.orders() if o.oid in self.mine and o.status == "open"]
            for o in left:
                self.n.cancel(o.oid)
            got = sum((1 if o.side == "B" else -1) * o.filled for o in self.n.orders() if o.oid in self.mine)
            if got > 0 and self.holds() > 0:
                self.step(None, "Selling what the test still holds")
                self.sell()
        except (BrokerError, delta.Offline, delta.Refused) as e:
            self.step(False, f"At the end Delta Exchange could not be read ({e}) — check the Delta Exchange app for an open {self.sym} position")
