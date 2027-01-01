"""2026-12-14 (after the incident: "a square off button for each leg … Close everything at the broker: check how many are there, then ask me"):
the new controls, without a real broker. Run in a one-off lens container:
  docker compose run --rm --no-deps -v ./backend/app:/app/app -v ./backend/tests:/app/tests lens-api python -m tests.live.control_unit
A. flatten.close_all on the simulated exchange (a virtual clock): longs + shorts closed with limits beyond the last price; every open order (also
   resting stop losses) cancelled first; an order that cannot be cancelled → nothing sent for that contract; part fills → the position read again
   each round, bounded; refusals → left and said; the session ended → stops, said; no last price → left, said; freeze slicing; nothing open.
   In EVERY case the account never ends the other way (never more sold / bought than held).
B. execute.Exec.square_leg — the branches: nothing held → closed in Lens only · an exit already working → refused · a stopped deployment →
   refused · a leg Lens had given up on → one more bounded try · closed at the broker → the engine closes it at the traded price · not closed
   → the words say why and what is still held."""
import asyncio

from app.live import flatten
from app.live.brokers.base import Rejected
from app.live.brokers.sim import Sim
from app.live.execute import Exec

FAILS = []


def ok(cond, what, got=None):
    print(("PASS " if cond else "FAIL ") + what + ("" if cond or got is None else f"  →  {got}"), flush=True)
    if not cond:
        FAILS.append(what)


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Ex(Sim):
    """Sim + every position the account ever held (to prove it never went the other way) + orders that cannot be cancelled"""

    def __init__(self):
        super().__init__()
        self.hist, self.stuck_ids, self.start = [], set(), {}

    def _fill(self, o, n, px):
        super()._fill(o, n, px)
        self.hist.append((o.tsym, self.pos.get(o.tsym, 0)))

    def cancel(self, oid):
        if oid in self.stuck_ids:
            with self.lock:
                self.actions.append(("cancel", oid, 0))
            raise Rejected("Rejected : order is being processed")
        super().cancel(oid)

    def hold(self, tsym, q, ltp):
        self.pos[tsym], self.ltp[tsym], self.start[tsym] = q, ltp, q

    def rest(self, tsym, side, qty, kind, price, trigger=None, tag="x"):
        """an order resting at the broker that does not fill now"""
        from app.live.brokers.base import OrderState
        oid = str(next(self.ids))
        o = OrderState(oid=oid, tag=tag, status="open", qty=qty, price=price, trigger=trigger, kind=kind, side=side, tsym=tsym)
        o.raw = {"armed": kind != "SL-LMT"}
        self.book[oid] = o
        return oid

    def flipped(self):
        """any contract that ever held the other way from where it started"""
        return [(t, q) for t, q in self.hist if self.start.get(t) and self.start[t] * q < 0]


def run(ex, freeze=None):
    ck = Clock()
    return flatten.close_all(ex, freeze_of=(lambda t: freeze) if freeze else None, sleep=ck.sleep, now=ck.now)


def placed(ex):
    return [o for o in ex.book.values() if o.tag.startswith("LENS-CLOSE")]


def part_a():
    # 1. a long and a short, both closed
    ex = Ex()
    ex.hold("NIFTY24DEC25000CE", 75, 100.0)
    ex.hold("CRUDEOIL24DEC5000PE", -100, 50.0)
    r = run(ex)
    ok(r["ok"] and not ex.pos.get("NIFTY24DEC25000CE") and not ex.pos.get("CRUDEOIL24DEC5000PE"), "a long and a short: both closed, ok", r["steps"])
    p = {o.tsym: o for o in placed(ex)}
    ok(p["NIFTY24DEC25000CE"].side == "S" and p["NIFTY24DEC25000CE"].kind == "LMT" and abs(p["NIFTY24DEC25000CE"].price - 98.0) < 1e-9,
       "the long is sold with a LIMIT 2 % under the last price (₹98.00), never a market order", p["NIFTY24DEC25000CE"].__dict__)
    ok(p["CRUDEOIL24DEC5000PE"].side == "B" and abs(p["CRUDEOIL24DEC5000PE"].price - 51.0) < 1e-9, "the short is bought back with a limit 2 % above (₹51.00)")
    ok(not ex.flipped(), "never the other way")

    # 1b. sold options with their bought cover (2026-12-31): the sold ones first, else the broker wants the full margin and refuses
    ex = Ex()
    for x, q, ltp in (("NIFTY05JAN27C26500", 65, 9.0), ("NIFTY05JAN27C26400", -65, 15.0), ("NIFTY05JAN27P25500", 65, 9.0), ("NIFTY05JAN27P25600", -65, 15.0)):
        ex.hold(x, q, ltp)
    r = run(ex)
    ok(r["ok"] and not any(ex.pos.values()) and [o.side for o in placed(ex)] == ["B", "B", "S", "S"], "four legs: both sold ones bought back first, then the bought ones sold",
       [(o.tsym, o.side) for o in placed(ex)])

    ex = Ex()                                                     # the sold one cannot be closed → its cover stays, and it is said why
    ex.hold("NIFTY05JAN27C26500", 65, 9.0)
    ex.hold("NIFTY05JAN27C26400", -65, 15.0)
    ex.hold("NIFTY05JAN27P25500", 65, 9.0)
    ex.stuck_ids.add(ex.rest("NIFTY05JAN27C26400", "B", 65, "SL-LMT", 99.0, 98.0))
    r = run(ex)
    ok({t: q for t, q in ex.pos.items() if q} == {"NIFTY05JAN27C26500": 65, "NIFTY05JAN27C26400": -65} and any("limits the loss" in x["text"] for x in r["steps"]),
       "a sold leg that cannot be closed keeps its cover, and Lens says so; the rest is closed", (ex.pos, r["steps"]))

    # 2. resting stop loss + a target + an order of yours: all cancelled first, then closed
    ex = Ex()
    ex.hold("BANKNIFTY24DEC50000PE", -30, 200.0)
    a = ex.rest("BANKNIFTY24DEC50000PE", "B", 30, "SL-LMT", 250.0, 249.0, tag="7:1:0:sl.0")
    b = ex.rest("BANKNIFTY24DEC50000PE", "B", 30, "LMT", 150.0, tag="7:1:0:tp.0")
    c = ex.rest("NIFTY24DEC24000CE", "B", 75, "LMT", 1.0, tag="")
    r = run(ex)
    ok(all(ex.book[x].status == "cancelled" for x in (a, b, c)), "every open order cancelled: the stop loss, the target and an order placed by hand")
    first_close = min(i for i, x in enumerate(ex.actions) if x[0] == "place")
    last_cancel = max(i for i, x in enumerate(ex.actions) if x[0] == "cancel")
    ok(last_cancel < first_close, "the cancels come BEFORE any closing order")
    ok(r["ok"] and ex.pos.get("BANKNIFTY24DEC50000PE") == 0 and not ex.flipped(), "then the short closed, never the other way", r["steps"])

    # 3. a stop that cannot be cancelled: nothing is sent for that contract (both could fill → the other way)
    ex = Ex()
    ex.hold("NIFTY24DEC25000PE", -75, 80.0)
    ex.hold("NIFTY24DEC25500CE", 75, 60.0)
    s = ex.rest("NIFTY24DEC25000PE", "B", 75, "SL-LMT", 100.0, 99.0, tag="9:1:0:sl.0")
    ex.stuck_ids.add(s)
    r = run(ex)
    ok(not [o for o in placed(ex) if o.tsym == "NIFTY24DEC25000PE"], "an order that cannot be cancelled → no closing order for that contract")
    ok(ex.pos.get("NIFTY24DEC25500CE") == 0, "the other contract is still closed")
    ok(not r["ok"] and any("could not be cancelled" in x["text"] for x in r["steps"]) and r["positions"] and r["orders"],
       "said: could not be cancelled, what is still open, the order still working")

    # 4. part fills: each round reads the position again — bounded, never more than held
    ex = Ex()
    ex.hold("SENSEX24DEC80000CE", 100, 300.0)
    ex.partial["LENS-CLOSE"] = 0.4
    r = run(ex)
    sent = placed(ex)
    ok(len(sent) <= flatten.ROUNDS and all(o.qty <= 100 for o in sent), f"part fills: at most {flatten.ROUNDS} rounds, each ≤ what was held",
       [(o.qty, o.filled) for o in sent])
    ok(ex.pos["SENSEX24DEC80000CE"] >= 0 and not ex.flipped(), "part fills: never the other way", ex.pos)
    ok(sent[1].qty == 100 - sent[0].filled if len(sent) > 1 else True, "round 2 sells only what round 1 left (the position read again)")
    ok(not r["ok"] and any("Still open" in x["text"] for x in r["steps"]), "part fills: what is left is said")

    # 5. refused twice → left and said, the rest closed
    ex = Ex()
    ex.hold("CRUDEOIL24DEC5100CE", 100, 40.0)
    ex.fail = ["reject:RMS:Margin Exceeds", "reject:RMS:Margin Exceeds"]
    r = run(ex)
    ok(ex.pos["CRUDEOIL24DEC5100CE"] == 100 and not r["ok"] and sum("refused" in x["text"] for x in r["steps"]) == 2,
       "refused twice → left alone, both refusals said", r["steps"])

    # 6. the session ended → stops at once, said
    ex = Ex()
    ex.hold("GOLD24DEC80000CE", 100, 500.0)
    ex.fail = ["session"]
    r = run(ex)
    ok(not placed(ex) and any("session ended" in x["text"] for x in r["steps"]), "the session ended → nothing more sent, 'sign in again' said", r["steps"])

    # 7. no last price → not closed, said
    ex = Ex()
    ex.pos["NIFTY24DEC23000PE"], ex.start["NIFTY24DEC23000PE"] = 75, 75
    r = run(ex)
    ok(not placed(ex) and any("no last price" in x["text"] for x in r["steps"]) and not r["ok"], "no last price → not closed, said")

    # 8. freeze slicing
    ex = Ex()
    ex.hold("NIFTY24DEC25000CE", 120, 100.0)
    r = run(ex, freeze=50)
    ok(sorted(o.qty for o in placed(ex)) == [20, 50, 50] and r["ok"], "freeze 50: 120 is sent as 50 + 50 + 20", [o.qty for o in placed(ex)])

    # 9. nothing open
    ex = Ex()
    r = run(ex)
    ok(r["ok"] and not ex.actions and any("No open orders" in x["text"] for x in r["steps"]) and any("No open positions" in x["text"] for x in r["steps"]),
       "nothing open → nothing sent, 'nothing open' said", r["steps"])

    # 10. many random books: never the other way, never more orders than rounds × contracts × slices, flat whenever nothing blocks it
    rnd, bad = __import__("random").Random(7), []
    for i in range(400):
        ex = Ex()
        n = rnd.randint(1, 5)
        for j in range(n):
            q = rnd.choice([1, -1]) * rnd.choice([25, 50, 75, 100, 150])
            ex.hold(f"{'ABCDE'[j]}X{i}", q, rnd.choice([0.5, 10.0, 120.0]))
            if rnd.random() < 0.4:
                oid = ex.rest(f"{'ABCDE'[j]}X{i}", "B" if q < 0 else "S", abs(q), "SL-LMT", 9999.0 if q < 0 else 0.05, 9998.0 if q < 0 else 0.1)
                if rnd.random() < 0.2:
                    ex.stuck_ids.add(oid)
        if rnd.random() < 0.3:
            ex.partial["LENS-CLOSE"] = rnd.choice([0.3, 0.5, 0.9])
        r = run(ex, freeze=rnd.choice([None, 50]))
        stuck = {ex.book[x].tsym for x in ex.stuck_ids}
        if ex.flipped():
            bad.append((i, "flipped"))
        if not ex.partial and any(ex.pos[t] for t in ex.pos if t not in stuck):
            bad.append((i, "not flat", {t: q for t, q in ex.pos.items() if q}))
        if any(o.tsym in stuck for o in placed(ex)):
            bad.append((i, "sent beside a stuck order"))
        if r["ok"] != (not any(ex.pos.values()) and not any(o.status == "open" for o in ex.book.values())):
            bad.append((i, "ok wrong"))
    ok(not bad, "400 random books: never the other way, flat unless a stuck order / part fills, nothing beside a stuck order, 'ok' true", bad[:3])


class FakeDesk:
    def __init__(self, held, exit_closes=True, stuck=None):
        self.legs = {"5:1:0": type("L", (), {"qty": held, "dead": False, "stuck": stuck, "exit_avg": None})()}
        self.exit_closes = exit_closes


class FakeDep:
    def __init__(self, px=101.5):
        self.px, self.closed = px, []

    def leg_price(self, tno, k):
        return self.px

    def square_leg(self, tno, k, px):
        self.closed.append((tno, k, px))
        return [("square", tno, k, px)]


def make(state="open", held=75, closes=True, dead=False, stuck=None, busy=False, px=101.5):
    ex = Exec.__new__(Exec)
    ex.d = FakeDep(px)
    ex.desk = FakeDesk(held, closes, stuck)
    ex.desk.legs["5:1:0"].dead = dead
    ex.real = {(1, 0): {"key": "5:1:0", "state": state}} if state else {}
    ex.busy, ex.behind = {(1, 0)} if busy else set(), set()
    ex.logged, ex.exits = [], []
    ex.log = lambda k, d: ex.logged.append((k, d))

    async def exit_leg(tno, k, why):
        ex.exits.append(why)
        L = ex.desk.legs["5:1:0"]
        if ex.desk.exit_closes and not L.stuck:
            L.qty, L.exit_avg = 0, 99.95
            ex.real[(tno, k)].update(state="closed", exit=99.95)
        elif not ex.desk.exit_closes:
            L.stuck = L.stuck or "the broker refused the exit twice (RMS: margin)"
    ex.exit_leg = exit_leg
    return ex


async def part_b():
    ex = make(state=None)
    done, words, rows = await ex.square_leg(1, 0)
    ok(done and "closed in Lens only" in words and ex.d.closed == [(1, 0, 101.5)] and not ex.exits,
       "nothing held at the broker for the leg → closed in Lens only at its live price, nothing sent", words)
    ex = make(state=None, px=None)
    done, words, rows = await ex.square_leg(1, 0)
    ok(not done and not ex.d.closed, "nothing held and no live price → not done, said", words)
    ex = make(busy=True)
    done, words, rows = await ex.square_leg(1, 0)
    ok(not done and "already working" in words and not ex.exits, "an exit already working for the leg → refused, nothing sent twice", words)
    ex = make(dead=True)
    done, words, rows = await ex.square_leg(1, 0)
    ok(not done and "stopped" in words and not ex.exits, "a stopped deployment → refused (it sends nothing more), points to Close everything", words)
    ex = make()
    done, words, rows = await ex.square_leg(1, 0)
    ok(done and ex.exits == ["squared off by you"] and ex.d.closed == [(1, 0, 99.95)] and ex.logged and ex.logged[0][0] == "squared",
       "held → one bounded exit 'squared off by you', the engine closes the leg at the TRADED price ₹99.95, logged", (words, ex.d.closed))
    ex = make(state="stuck", stuck="gave up earlier")
    ex.desk.legs["5:1:0"].stuck = "gave up earlier"
    done, words, rows = await ex.square_leg(1, 0)
    ok(done and ex.exits == ["squared off by you"], "a leg Lens had given up on → one more bounded try (you asked for it)", words)
    ex = make(closes=False)
    done, words, rows = await ex.square_leg(1, 0)
    ok(not done and "Not closed" in words and "75 still held" in words and not ex.d.closed,
       "the exit fails → not closed in the engine, the words say why and that 75 is still held", words)


async def main():
    part_a()
    await part_b()
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
