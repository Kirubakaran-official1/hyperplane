"""Lens Live — the simulated exchange (2026-12-11): the Broker interface without a broker, for Paper through the order manager and for the
tests. A LMT buy fills when the last price is at or below its limit (a sell: at or above), at the limit or better (the last price); a SL-LMT
waits until the last price crosses its trigger, then works as its limit. `feed(tsym, ltp)` moves the market; `fail` makes the next
actions fail on purpose (rejection, rate limit, session expired, a network drop), `partial` fills only part of an order."""
import itertools
import threading

from .base import Broker, Network, OrderState, RateLimited, Rejected, SessionExpired


class Sim(Broker):
    name = "sim"
    max_ops = 10

    def __init__(self):
        self.lock = threading.Lock()
        self.book, self.ltp, self.pos = {}, {}, {}
        self.ids = itertools.count(1)
        self.fail = []                                            # e.g. ["reject:Margin Exceeds", "rate", "session", "network"]
        self.partial = {}                                         # tag prefix → the share of an order to fill (0 … 1)
        self.actions = []                                         # every call (kind, oid, time)

    def login(self):
        return {"name": "Simulated", "actid": "SIM"}

    def _maybe_fail(self):
        if self.fail:
            f = self.fail.pop(0)
            if f.startswith("reject"):
                raise Rejected(f.split(":", 1)[1] if ":" in f else "RMS: rejected")
            if f == "rate":
                raise RateLimited("Rate_Limited: too many requests")
            if f == "session":
                raise SessionExpired("Session Expired : Invalid Session Key")
            if f == "network":
                raise Network("no answer")

    def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
        import time
        with self.lock:
            self.actions.append(("place", tag, time.time()))
            self._maybe_fail()
            oid = str(next(self.ids))
            self.book[oid] = OrderState(oid=oid, tag=tag, status="open", qty=int(qty), price=price, trigger=trigger, kind=kind, side=side, tsym=c.tsym)
            self.book[oid].raw = {"armed": kind != "SL-LMT"}
            self._match(c.tsym)
            return oid

    def modify(self, oid, c, qty, kind, price, trigger=None):
        import time
        with self.lock:
            self.actions.append(("modify", oid, time.time()))
            self._maybe_fail()
            o = self.book.get(oid)
            if not o or o.status != "open":
                raise Rejected("Rejected : ORA:Order not found")
            o.qty, o.price, o.trigger, o.kind = int(qty), price, trigger, kind
            self._match(o.tsym)

    def cancel(self, oid):
        import time
        with self.lock:
            self.actions.append(("cancel", oid, time.time()))
            self._maybe_fail()
            o = self.book.get(oid)
            if not o or o.status != "open":
                raise Rejected("Rejected : ORA:Order not found to Cancel")
            o.status = "cancelled"

    def orders(self):
        with self.lock:
            return [OrderState(**{k: v for k, v in o.__dict__.items()}) for o in self.book.values()]

    def positions(self):
        with self.lock:
            return dict(self.pos)

    def position_rows(self):
        with self.lock:
            return [{"exch": "NFO", "tsym": t, "netqty": str(q), "prd": "M", "lp": str(self.ltp.get(t, "")), "ti": "0.05"}
                    for t, q in self.pos.items()]

    def feed(self, tsym, ltp):
        with self.lock:
            self.ltp[tsym] = ltp
            self._match(tsym)

    def _fill(self, o, n, px):
        if n <= 0:
            return
        prev = o.filled
        o.avg = px if not prev else (o.avg * prev + px * n) / (prev + n)
        o.filled += n
        self.pos[o.tsym] = self.pos.get(o.tsym, 0) + (n if o.side == "B" else -n)
        if o.filled >= o.qty:
            o.status = "complete"

    def _match(self, tsym):
        p = self.ltp.get(tsym)
        if p is None:
            return
        for o in self.book.values():
            if o.tsym != tsym or o.status != "open":
                continue
            if not o.raw.get("armed"):                            # a stop waits for its trigger
                if (o.side == "S" and p <= o.trigger) or (o.side == "B" and p >= o.trigger):
                    o.raw["armed"] = True
                else:
                    continue
            if (o.side == "B" and p <= o.price) or (o.side == "S" and p >= o.price):
                share = next((v for k, v in self.partial.items() if o.tag.startswith(k)), 1.0)
                want = o.qty - o.filled
                n = want if share >= 1 else max(0, min(want, int(o.qty * share) - o.filled))
                self._fill(o, n, p)


class Shadow(Sim):
    """Shadow mode (2026-12-11, for testing on the one production account): every order Lens WOULD send to the real broker, worked out the
    same way (the broker's own symbols, buffers, stop / target levels, trailing modifies, exits) and filled here against the live prices —
    nothing reaches the broker. ltp(tsym) = the live price now."""
    name = "shadow"

    def __init__(self, ltp):
        super().__init__()
        self.ltp_of = ltp

    def _prices(self):
        for o in list(self.book.values()):
            if o.status == "open":
                p = self.ltp_of(o.tsym)
                if p:
                    self.ltp[o.tsym] = p
                    self._match(o.tsym)

    def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
        p = self.ltp_of(c.tsym)
        if p:
            self.ltp[c.tsym] = p
        return super().place(c, side, qty, kind, price, trigger, product, tag)

    def orders(self):
        with self.lock:
            self._prices()
        return super().orders()
