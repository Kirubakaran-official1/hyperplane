"""Lens Live regression — the 50 scenarios (2026-12-13). Each is written once for a leg of either side (d = +1 a buy leg, −1 a sell leg:
the stop is below a buy and above a sell) and runs for every broker × segment × side (run.py). Prices are worked from the leg's start price P:
fav(x) = x % in the leg's favour, adv(x) = x % against it. Each scenario states what must happen (t.ok) and how it ends (t.end); the
money-safety rules every case must keep are checked afterwards in run.py."""
import asyncio
import time

from app.live.brokers.base import Network, SessionExpired, round_tick
from app.live.orders import slices

S = {"entry_buffer_pct": 1.0, "entry_cancel_s": 0.3, "entry_retries": 2, "entry_every_s": 0.05, "exit_buffer_pct": 2.0, "exit_retries": 2,
     "exit_every_s": 0.2, "sll_buffer_pct": 0.0, "tp_with_sl": True}
# (tp_with_sl: the cases below test a stop AND a target both resting at the broker — the old way, kept for brokers / accounts that carry the
# margin; the live default since 2026-12-14 is the stop at the broker and the target watched by Lens: E52)


class T:
    """one running case"""

    def __init__(self, case, st, nb, desk, c, P):
        self.case, self.st, self.ex, self.nb, self.desk, self.c, self.P = case, st, st.ex, nb, desk, c, P
        self.side = case["side"]
        self.d = 1 if self.side == "B" else -1
        self.qty = 2 * c.lot
        self.total = self.qty           # the most this case may ever hold
        self.key = "7:1:0"
        self.S = dict(S)
        self.fails, self.notes, self.events, self.protects = [], [], [], []
        self.end = None                 # flat · held · held_protected · none · (None = the scenario checks it)
        self.no_price = False
        self.relogin_broken = False

    # prices
    def on(self, v):
        t = self.c.tick or 0.05
        return round(round(v / t) * t, 2)

    def fav(self, pct):
        return self.on(self.P * (1 + self.d * pct / 100))

    def adv(self, pct):
        return self.on(self.P * (1 - self.d * pct / 100))

    @property
    def sl(self):
        return self.adv(18)

    @property
    def tp(self):
        return self.fav(30)

    def feed(self, v):
        self.ex.feed(self.c.tsym, v)

    def ltp(self, c):
        return None if self.no_price else self.ex.ltp.get(c.tsym)

    # state
    def held(self):
        return self.d * int(self.ex.positions().get(self.c.tsym, 0))

    def placed(self, part=None):
        return [p for p in list(self.ex.placed) if part is None or part in p["tag"]]

    def wire(self, ep):
        return [w for w in list(self.st.wire) if w[1] == ep]

    def alerts(self, words):
        return [e for e in self.events if e[0] == "alert" and words in e[1].get("text", "")]

    def ok(self, cond, text):
        (self.notes if cond else self.fails).append(text)

    async def enter(self, qty=None, key=None):
        return await self.desk.enter(key or self.key, self.c, self.side, qty or self.qty, self.S)

    async def protect(self, sl=True, tp=True, key=None):
        await self.desk.protect(key or self.key, self.sl if sl else None, self.tp if tp else None, self.S)

    async def until(self, cond, secs=3.0):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            if cond():
                return True
            await asyncio.sleep(0.05)
        return cond()

    async def filled_and_protected(self):
        n, avg, why = await self.enter()
        self.ok(n == self.qty, f"entry filled {n} of {self.qty} ({why})")
        await self.protect()
        return n


EVENTS = []


def ev(code, area, title, expected, rule):
    def wrap(fn):
        EVENTS.append({"code": code, "area": area, "title": title, "expected": expected, "rule": rule, "fn": fn})
        return fn
    return wrap


# ── entry ──
@ev("E01", "Entry", "Entry fills at once", "the whole quantity filled at the market price", "Limit orders only")
async def e01(t):
    n, avg, why = await t.enter()
    t.ok(n == t.qty, f"filled {n} of {t.qty}")
    t.ok(avg is not None and abs(avg - t.P) < 1e-6, f"average ₹{avg} = the market ₹{t.P}")
    t.end = "held"


@ev("E02", "Entry", "Entry not filled at first, filled on the retry", "first limit cancelled, second placed at the new price and filled",
    "Never chase blindly: cancel, then a fresh limit")
async def e02(t):
    t.ex.hook = lambda ex, o: ex.ltp.__setitem__(o.tsym, t.fav(5)) if ":in0" in o.tag else None
    n, avg, why = await t.enter()
    ins = t.placed(":in")
    t.ok(n == t.qty, f"filled {n} of {t.qty} ({why})")
    t.ok(len(ins) == 2, f"{len(ins)} entry orders (2 expected)")
    first = t.ex.book.get(ins[0]["oid"]) if ins else None
    t.ok(first is not None and first.status == "cancelled" and first.filled == 0, "the first order was cancelled unfilled")
    t.end = "held"


@ev("E03", "Entry", "Price runs away on every try", "nothing held, no stop placed, the reason said", "Never hold what was not filled")
async def e03(t):
    def away(ex, o):
        if ":in" in o.tag:
            ex.ltp[o.tsym] = t.on(ex.ltp[o.tsym] * (1 + t.d * 0.05))
    t.ex.hook = away
    n, avg, why = await t.enter()
    t.ok(n == 0, f"nothing filled ({n})")
    t.ok(len(t.placed(":in")) == t.S["entry_retries"] + 1, f"{len(t.placed(':in'))} tries ({t.S['entry_retries'] + 1} expected)")
    t.ok("only 0" in why, f"the reason is said: {why}")
    await t.protect()
    t.ok(not t.placed(":sl") and not t.placed(":tp"), "no stop / target for an empty leg")
    t.end = "none"


@ev("E04", "Entry", "Half filled, the rest on the retry", "the whole quantity filled across two orders", "Partial fills counted exactly")
async def e04(t):
    t.ex.partial = {t.key + ":in0": 0.5}
    n, avg, why = await t.enter()
    t.ok(n == t.qty, f"filled {n} of {t.qty} ({why})")
    t.ok(t.held() == t.qty, f"the broker holds {t.held()}")
    t.end = "held"


@ev("E05", "Entry", "Half filled, the rest never fills", "only the filled half held, the stop placed for exactly that half",
    "The stop always covers what is held — no more")
async def e05(t):
    t.ex.partial = {t.key + ":in0": 0.5}
    def away(ex, o):
        if ":in1" in o.tag or ":in2" in o.tag:
            ex.ltp[o.tsym] = t.on(ex.ltp[o.tsym] * (1 + t.d * 0.05))
    t.ex.hook = away
    n, avg, why = await t.enter()
    half = int(t.qty * 0.5)
    t.ok(n == half, f"held {n} ({half} expected) — {why}")
    t.P = t.ex.ltp[t.c.tsym]
    await t.protect()
    sl = sum(p["qty"] for p in t.placed(":sl"))
    t.ok(sl == half, f"the stop is for {sl} ({half} held)")
    t.end = "held_protected"


def _reject(code, title, words):
    @ev(code, "Entry", f"Entry refused by the broker: {title}", "nothing held, refused once (not sent again), the broker's words kept",
        "A refused order is never repeated blindly")
    async def fn(t):
        t.st.fails = [("PlaceOrder", "reject:" + words)]
        n, avg, why = await t.enter()
        t.ok(n == 0, f"nothing filled ({n})")
        t.ok(len(t.wire("PlaceOrder")) == 1, f"{len(t.wire('PlaceOrder'))} PlaceOrder calls (1 expected)")
        t.ok(words.split(":")[0].lower() in why.lower() or words[:12].lower() in why.lower(), f"the broker's words kept: {why}")
        t.end = "none"
    return fn


_reject("E06", "no margin", "RMS:Margin Exceeds,Required:12500.00, Available:0.00")
_reject("E07", "outside the price band", "RMS:Rule: Check circuit limit including square off order exceeds")
_reject("E08", "unknown symbol", "Invalid Trading Symbol")


@ev("E09", "Entry", "Rate limited once while placing", "waits and places exactly one order", "≤ 10 orders a second (SEBI / broker)")
async def e09(t):
    t.st.fails = [("PlaceOrder", "rate")]
    n, avg, why = await t.enter()
    t.ok(n == t.qty and len(t.placed(":in")) == 1, f"filled {n}, {len(t.placed(':in'))} order at the exchange")
    t.end = "held"


@ev("E10", "Entry", "Rate limited three times in a row", "still exactly one order, filled", "≤ 10 orders a second (SEBI / broker)")
async def e10(t):
    t.st.fails = [("PlaceOrder", "rate")] * 3
    n, avg, why = await t.enter()
    t.ok(n == t.qty and len(t.placed(":in")) == 1, f"filled {n}, {len(t.placed(':in'))} order at the exchange")
    t.end = "held"


@ev("E11", "Entry", "Session expired while placing", "signs in again once, then exactly one order", "Daily 2-factor sign-in (SEBI)")
async def e11(t):
    t.st.fails = [("PlaceOrder", "session")]
    n, avg, why = await t.enter()
    t.ok(n == t.qty and len(t.placed(":in")) == 1, f"filled {n}, {len(t.placed(':in'))} order")
    t.ok(t.st.logins == 2, f"signed in {t.st.logins} times (2 expected)")
    t.end = "held"


@ev("E12", "Entry", "No answer before the order reached the broker", "the failure is raised, nothing at the exchange, nothing sent again",
    "A lost order is looked up, never re-sent blindly")
async def e12(t):
    t.st.fails = [("PlaceOrder", "network")]
    try:
        await t.enter()
        t.ok(False, "the network failure was raised")
    except Network:
        t.ok(True, "raised")
    t.ok(not t.placed(), f"{len(t.placed())} orders at the exchange")
    t.ok(len(t.wire("PlaceOrder")) == 1, f"{len(t.wire('PlaceOrder'))} PlaceOrder calls (1)")
    t.end = "none"


@ev("E13", "Entry", "The order reached the broker, its answer was lost", "found again by its tag — one order, not two",
    "A lost order is looked up, never re-sent blindly")
async def e13(t):
    t.st.fails = [("PlaceOrder", "lost")]
    n, avg, why = await t.enter()
    t.ok(n == t.qty, f"filled {n} of {t.qty} ({why})")
    t.ok(len(t.placed(":in")) == 1, f"{len(t.placed(':in'))} entry orders at the exchange (1)")
    t.end = "held"


@ev("E14", "Entry", "Quantity above the freeze limit", "sliced into whole-lot orders each ≤ the freeze quantity, all filled",
    "Exchange freeze quantity")
async def e14(t):
    q = (t.c.freeze * 2 + t.c.lot) if t.c.freeze else 5 * t.c.lot
    t.total = q
    n, avg, why = await t.enter(q)
    want = slices(q, t.c)
    got = [p["qty"] for p in t.placed(":in")]
    t.ok(n == q, f"filled {n} of {q}")
    t.ok(sorted(got) == sorted(want), f"orders {got} (expected {want})")
    t.end = "held"


@ev("E15", "Entry", "No live price for the contract", "no order sent, the reason said", "Never trade without a price")
async def e15(t):
    t.no_price = True
    n, avg, why = await t.enter()
    t.ok(n == 0 and "no live price" in why and not t.placed(), f"{n} filled, {len(t.placed())} orders — {why}")
    t.end = "none"


@ev("E16", "Entry", "A price off the contract's tick", "the limit is on the tick and on the right side of the market", "Prices on the tick")
async def e16(t):
    p = t.on(t.P * 1.0037)
    t.feed(p)
    n, avg, why = await t.enter()
    px = t.placed(":in")[0]["price"] if t.placed(":in") else None
    t.ok(px is not None and (px >= p if t.d > 0 else px <= p), f"limit ₹{px} vs market ₹{p}")
    t.end = "held"


# ── protection at the broker ──
@ev("E17", "Protection", "Stop loss and target placed after the fill", "SL-LIMIT + LIMIT at the broker for the whole quantity within 1.5 s",
    "A stop always rests after a fill")
async def e17(t):
    await t.enter()
    t0 = time.monotonic()
    await t.protect()
    dt = time.monotonic() - t0
    t.ok(t.desk.protected(t.key) == (True, True), f"protected {t.desk.protected(t.key)}")
    t.ok(sum(p["qty"] for p in t.placed(":sl")) == t.qty, "the stop covers the whole quantity")
    t.ok(dt < 1.5, f"{dt:.2f} s after the fill")
    t.end = "held_protected"


@ev("E18", "Protection", "Stop loss only", "only the SL-LIMIT rests", "A stop always rests after a fill")
async def e18(t):
    await t.enter()
    await t.protect(tp=False)
    t.ok(t.desk.protected(t.key) == (True, False), f"protected {t.desk.protected(t.key)}")
    t.end = "held_protected"


@ev("E19", "Protection", "Target only (no stop in the quant)", "only the target LIMIT rests", "Settings obeyed exactly")
async def e19(t):
    await t.enter()
    await t.protect(sl=False)
    t.ok(t.desk.protected(t.key) == (False, True), f"protected {t.desk.protected(t.key)}")
    t.end = "held"


@ev("E20", "Protection", "The broker refuses the stop order", "an alert says so (Lens watches the stop itself), the target still placed",
    "Never silent about a missing stop")
async def e20(t):
    await t.enter()
    t.st.fails = [("PlaceOrder", "reject:RMS:Trigger price is invalid")]
    await t.protect()
    t.ok(bool(t.alerts("stop loss order was refused")), "alert raised")
    t.ok(t.desk.protected(t.key) == (False, True), f"protected {t.desk.protected(t.key)}")
    t.end = "held"


@ev("E21", "Protection", "Trailing stop moves three times", "the stop order modified each time, ending at the last level",
    "Trailing stop at the broker")
async def e21(t):
    await t.filled_and_protected()
    lv = None
    for k in (1, 2, 3):
        lv = t.adv(18 - 3 * k)
        await t.desk.move_sl(t.key, lv, t.S)
    mods = t.wire("ModifyOrder")
    trig = float(mods[-1][2]["trgprc"]) if mods else None
    t.ok(len(mods) == 3, f"{len(mods)} modifies (3)")
    t.ok(trig == round_tick(lv, t.c.tick, up=t.d < 0), f"stop now ₹{trig} (₹{lv})")
    t.end = "held_protected"


@ev("E22", "Protection", "Trailing stop never moves back", "a worse level is ignored", "Trailing stop at the broker")
async def e22(t):
    await t.filled_and_protected()
    await t.desk.move_sl(t.key, t.adv(12), t.S)
    await t.desk.move_sl(t.key, t.adv(15), t.S)
    t.ok(len(t.wire("ModifyOrder")) == 1, f"{len(t.wire('ModifyOrder'))} modify (1)")
    t.end = "held_protected"


@ev("E23", "Protection", "The stop is hit", "the stop fills, the target is cancelled, nothing left", "One-cancels-other")
async def e23(t):
    await t.filled_and_protected()
    t.feed(t.sl)
    await t.until(lambda: t.protects)
    await asyncio.sleep(0.3)
    t.ok(t.protects and t.protects[0][1] == "sl", f"stop reported {t.protects}")
    tp = [t.ex.book[p["oid"]] for p in t.placed(":tp")]
    t.ok(all(o.status == "cancelled" for o in tp), "the target cancelled")
    t.end = "flat"


@ev("E24", "Protection", "The target is hit", "the target fills, the stop is cancelled, nothing left", "One-cancels-other")
async def e24(t):
    await t.filled_and_protected()
    t.feed(t.tp)
    await t.until(lambda: t.protects)
    await asyncio.sleep(0.3)
    t.ok(t.protects and t.protects[0][1] == "tp", f"target reported {t.protects}")
    sl = [t.ex.book[p["oid"]] for p in t.placed(":sl")]
    t.ok(all(o.status == "cancelled" for o in sl), "the stop cancelled")
    t.end = "flat"


@ev("E25", "Protection", "The price jumps over the stop (a gap)", "the stop is touched but not filled; Lens chases the leg out itself",
    "A position is never left open")
async def e25(t):
    await t.filled_and_protected()
    t.feed(t.adv(25))
    await t.desk.ensure_out(t.key, t.S, grace=0.3)
    t.ok(bool(t.alerts("Lens exits the leg itself")), "alert: chased out")
    t.ok(t.held() == 0, f"held {t.held()}")
    t.end = "flat"


@ev("E26", "Protection", "Moving a stop that the broker no longer has", "the refusal is said in an alert", "Never silent about a missing stop")
async def e26(t):
    await t.filled_and_protected()
    sl = t.placed(":sl")
    if sl:
        t.ex.cancel(sl[0]["oid"])
    await t.desk.move_sl(t.key, t.adv(10), t.S)
    t.ok(bool(t.alerts("was refused")), "alert raised")
    t.end = "held"


# ── exits ──
@ev("E27", "Exit", "Exit by the quant's rule", "stop / target cancelled first, then the exit fills, nothing left", "A position is never left open")
async def e27(t):
    await t.filled_and_protected()
    n, avg = await t.desk.exit(t.key, t.S, "rule")
    cancels = [w[0] for w in t.wire("CancelOrder")]
    outs = [p["t"] for p in t.placed(":out")]
    t.ok(n == t.qty, f"closed {n}")
    t.ok(cancels and outs and max(cancels) < min(outs), "protective orders cancelled before the exit order")
    t.end = "flat"


@ev("E28", "Exit", "No buyer / seller for a while (illiquid)", "keeps trying, alerts after the retries, out when the market trades",
    "A position is never left open")
async def e28(t):
    await t.filled_and_protected()
    t.ex.halt = True
    job = asyncio.create_task(t.desk.exit(t.key, t.S, "rule"))
    await t.until(lambda: t.alerts("not filled after"), 8)
    t.ex.unhalt(t.c.tsym)
    await asyncio.wait_for(job, 20)
    t.ok(bool(t.alerts("not filled after")), "alert: exit not filled yet")
    t.end = "flat"


@ev("E29", "Exit", "The broker refuses the exit once", "an alert, then the next exit fills", "A position is never left open")
async def e29(t):
    await t.filled_and_protected()
    t.st.fails = [("PlaceOrder", "reject:RMS:Order rejected by exchange")]
    await t.desk.exit(t.key, t.S, "rule")
    t.ok(bool(t.alerts("exit order was refused")), "alert raised")
    t.end = "flat"


@ev("E30", "Exit", "Rate limited on the exit", "waits, then out", "≤ 10 orders a second (SEBI / broker)")
async def e30(t):
    await t.filled_and_protected()
    t.st.fails = [("PlaceOrder", "rate")]
    await t.desk.exit(t.key, t.S, "rule")
    t.end = "flat"


@ev("E31", "Exit", "Session expired during the exit", "signs in again, then out", "Daily 2-factor sign-in (SEBI)")
async def e31(t):
    await t.filled_and_protected()
    t.st.fails = [("CancelOrder", "session")]
    await t.desk.exit(t.key, t.S, "rule")
    t.ok(t.st.logins == 2, f"signed in {t.st.logins} times")
    t.end = "flat"


@ev("E32", "Exit", "No answer to a cancel during the exit", "the cancel is tried again (safe), then out", "A position is never left open")
async def e32(t):
    await t.filled_and_protected()
    t.st.fails = [("CancelOrder", "network")]
    await t.desk.exit(t.key, t.S, "rule")
    t.end = "flat"


@ev("E33", "Exit", "The owner closed the whole position by hand at the broker", "no exit order sent (nothing to sell), said in the log",
    "Never sell what is not held — no accidental short")
async def e33(t):
    await t.filled_and_protected()
    t.ex.manual(t.c.tsym, -t.d * t.qty)
    await t.desk.exit(t.key, t.S, "rule")
    t.ok(not t.placed(":out"), f"{len(t.placed(':out'))} exit orders (0)")
    t.ok(any(e[0] == "manual_close" for e in t.events), "said: closed by hand")
    t.end = "flat"


@ev("E34", "Exit", "The owner closed part of the position by hand", "the exit sells only what is still held",
    "Never sell what is not held — no accidental short")
async def e34(t):
    await t.filled_and_protected()
    t.ex.manual(t.c.tsym, -t.d * t.c.lot)
    await t.desk.exit(t.key, t.S, "rule")
    out = sum(p["qty"] for p in t.placed(":out"))
    t.ok(out == t.qty - t.c.lot, f"exit orders for {out} ({t.qty - t.c.lot} held)")
    t.end = "flat"


@ev("E35", "Exit", "The stop filled just as the exit started", "the stop's fill counted — no second sale", "No accidental short")
async def e35(t):
    await t.filled_and_protected()
    t.feed(t.sl)
    await t.desk.exit(t.key, t.S, "rule")
    t.ok(not t.placed(":out"), f"{len(t.placed(':out'))} extra exit orders (0)")
    t.end = "flat"


@ev("E36", "Exit", "Two exit signals at the same moment", "only one exit works; the other does nothing", "No accidental short")
async def e36(t):
    await t.filled_and_protected()
    await asyncio.gather(t.desk.exit(t.key, t.S, "rule"), t.desk.exit(t.key, t.S, "rule"))
    out = sum(p["qty"] for p in t.placed(":out"))
    t.ok(out == t.qty, f"exit orders for {out} ({t.qty})")
    t.end = "flat"


@ev("E37", "Exit", "Exit of a quantity above the freeze limit", "sliced like the entry, all out", "Exchange freeze quantity")
async def e37(t):
    q = (t.c.freeze * 2 + t.c.lot) if t.c.freeze else 5 * t.c.lot
    t.total = q
    n, avg, why = await t.enter(q)
    await t.protect()
    await t.desk.exit(t.key, t.S, "rule")
    t.ok(all(p["qty"] <= (t.c.freeze or q) for p in t.placed(":out")), "every exit order ≤ the freeze quantity")
    t.end = "flat"


# ── the broker's own books ──
@ev("E38", "Reconcile", "Closed by hand: seen on two checks in a row", "Lens counts the leg closed, cancels its stop / target, sends nothing",
    "No resting stop left to open a short")
async def e38(t):
    await t.filled_and_protected()
    t.ex.manual(t.c.tsym, -t.d * t.qty)
    got = t.nb.positions()
    a = await t.desk.sync_positions(got)
    b = await t.desk.sync_positions(got)
    t.ok(a == [] and b == [t.key], f"first check {a}, second {b}")
    t.ok(not t.placed(":out"), "nothing sent")
    t.ok(t.desk.protected(t.key) == (False, False), "its stop and target cancelled")
    t.end = "flat"


@ev("E39", "Reconcile", "The position book lags a fill for a moment", "a single empty reading changes nothing", "Never act on one stale reading")
async def e39(t):
    await t.filled_and_protected()
    a = await t.desk.sync_positions({})
    b = await t.desk.sync_positions(t.nb.positions())
    c = await t.desk.sync_positions({})
    t.ok(a == b == c == [], f"{a} {b} {c}")
    t.ok(t.desk.protected(t.key) == (True, True), "stop and target still resting")
    t.end = "held_protected"


@ev("E40", "Reconcile", "Lens's count differs from the broker's", "the difference is reported", "Audit trail")
async def e40(t):
    await t.enter()
    r = await t.desk.reconcile({t.c.tsym: t.d * (t.qty + t.c.lot)})
    r2 = await t.desk.reconcile({t.c.tsym: t.d * t.qty})
    t.ok(t.c.tsym in r.get("diff", {}) and r2.get("diff") == {}, f"{r.get('diff')} / {r2.get('diff')}")
    t.end = "held"


@ev("E41", "Pacing", "Twelve legs enter at the same moment", "every leg filled once, never more than the broker's limit a second",
    "≤ 10 orders a second (SEBI / broker)")
async def e41(t):
    keys = [f"7:{k}:0" for k in range(12)]
    t.total = 12 * t.qty
    res = await asyncio.gather(*[t.enter(key=k) for k in keys])
    t.ok(all(r[0] == t.qty for r in res), f"filled {[r[0] for r in res]}")
    t.end = "held"


@ev("E42", "Books", "Empty order / position book (\"no data\")", "read as empty, not as an error", "Broker answers read correctly")
async def e42(t):
    t.ok(t.nb.orders() == [] and t.nb.positions() == {}, "empty books")
    n, avg, why = await t.enter()
    t.ok(not t.desk.errors, f"no errors {t.desk.errors}")
    t.end = "held"


@ev("E43", "Books", "The order book cannot be read for a moment", "no false fill; the entry completes", "Broker answers read correctly")
async def e43(t):
    t.st.fails = [("OrderBook", "network")]
    n, avg, why = await t.enter()
    t.ok(n == t.held() == t.qty, f"Lens {n}, broker {t.held()}")
    t.end = "held"


@ev("E44", "Books", "Funds read", "the broker's numbers come back", "Read-only checks")
async def e44(t):
    f = t.nb.funds()
    t.ok(f.get("cash") == "500000.00", f"{f}")
    t.end = "none"


@ev("E45", "Broker down", "The broker does not answer at all", "the failure is raised, nothing at the exchange", "Never trade blind")
async def e45(t):
    t.st.fails = [("*", "network")] * 12
    try:
        await t.enter()
        t.ok(False, "the failure was raised")
    except Network:
        t.ok(True, "raised")
    t.ok(not t.placed(), f"{len(t.placed())} orders")
    t.end = "none"


@ev("E46", "Broker down", "Session expired and signing in again fails", "the failure is raised, nothing sent", "Daily 2-factor sign-in (SEBI)")
async def e46(t):
    t.relogin_broken = True
    t.st.fails = [("PlaceOrder", "session")]
    try:
        await t.enter()
        t.ok(False, "the failure was raised")
    except SessionExpired:
        t.ok(True, "raised")
    t.ok(not t.placed(), f"{len(t.placed())} orders")
    t.end = "none"


@ev("E47", "Protection", "The target fills in part, then the price falls to the stop", "never sells more than held — no accidental short",
    "No accidental short")
async def e47(t):
    await t.filled_and_protected()
    t.ex.partial = {t.key + ":tp": 0.5}
    t.feed(t.tp)
    trimmed = await t.until(lambda: t.wire("ModifyOrder") or len(t.wire("CancelOrder")) > 0, 5)
    t.ok(trimmed, "the stop was cut to what is still held before the price reached it")
    t.feed(t.sl)
    await asyncio.sleep(0.5)
    await t.desk.exit(t.key, t.S, "rule")
    t.end = "flat"


@ev("E48", "Protection", "The stop fills in part (a fast market), then the exit", "the part counted, only the rest sold", "No accidental short")
async def e48(t):
    await t.filled_and_protected()
    t.ex.partial = {t.key + ":sl": 0.5}
    t.feed(t.sl)
    await asyncio.sleep(0.3)
    await t.desk.exit(t.key, t.S, "rule")
    t.end = "flat"


@ev("E49", "Exit", "The live price stops during the exit", "waits for a price, then out", "Never trade without a price")
async def e49(t):
    await t.filled_and_protected()
    t.no_price = True
    job = asyncio.create_task(t.desk.exit(t.key, t.S, "rule"))
    await asyncio.sleep(1.3)
    t.no_price = False
    await asyncio.wait_for(job, 20)
    t.end = "flat"


@ev("E50", "Entry", "The same entry signal arrives twice", "the leg is entered once — never double the quantity", "Never more than the settings")
async def e50(t):
    await t.enter()
    await t.enter()
    t.end = "held"


@ev("E51", "Protection", "Target part-filled and stop hit in the same instant", "the extra closed again at once (within 3 s), said in an alert",
    "No opposite position left")
async def e51(t):
    await t.filled_and_protected()
    t.ex.partial = {t.key + ":tp": 0.5}
    t.feed(t.tp)
    t.feed(t.sl)                                                 # before Lens can read the book
    await t.until(lambda: any(e[0] == "fix" for e in t.events), 8)
    t.ok(bool(t.alerts("closed") and [e for e in t.events if e[0] == "fix"]), "the opposite part closed again, with an alert")
    t.end = "flat"


@ev("E52", "Protection", "The default: the stop rests, the target is watched by Lens",
    "only the SL-LIMIT at the broker; no target order (a second closing order would be a new short / long sale to the broker)",
    "No accidental opposite position")
async def e52(t):
    t.S["tp_with_sl"] = False
    await t.enter()
    await t.protect()
    t.ok(t.desk.protected(t.key) == (True, False), f"protected {t.desk.protected(t.key)}")
    t.ok(not t.placed(":tp"), f"{len(t.placed(':tp'))} target orders sent (0)")
    t.ok(t.desk.legs[t.key].tp_level == t.tp, f"the target kept for Lens to watch ({t.desk.legs[t.key].tp_level})")
    t.end = "held_protected"
