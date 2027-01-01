"""A live entry the broker refused (owner 2026-12-15, his CRUDEOILM at Shoonya: three entries refused for margin, then the page showed the
leg entered, today's P&L, "Square off all" and "no new trades today"). Now: the trade not taken is dropped from today's replay (its signal
minute voided) and the quant looks for its next entry from the next minute; only a leg still held / in doubt at the broker, an adjustment's
leg, a halted account or 5 such entries a day stop the day (with the reason in words). Run in a one-off lens container:
  docker compose run --rm --no-deps -e PYTHONPATH=/app -e LENS_SECRET=<any 32+ characters, a test value> -e LENS_ADMIN_KEY=<the same> \
      -v ./backend/tests:/app/tests -v ./backend/app:/app/app lens-engine python -m tests.live.entryfail_unit
(Part D imports app.main, which needs a LENS_SECRET of 32+ characters — never the real one.)
Part A: execute.Exec decisions on fake objects + paper.Deployment.apply_voids. Part C: the run page's state (paper._finish) — legs
never placed are "not placed" (never open: no Square off, no P&L). Part D: the Transactions tab (main._dep_history) keeps the trade not
taken apart from the next trade with its number. Part B (stored NIFTY days): the engine with the voided
minute — the trade is gone, the next one comes later (a crossing) or exactly one minute later (a clock entry)."""
import asyncio
from datetime import date
from types import SimpleNamespace as NS

from app.live import paper
from app.live.execute import MAX_FAILED_ENTRIES, Exec

FAILS = []
REF = "['opt', '2026-12-16', 7300.0, 'CE']"
REFUSED = "the broker refused the order: RED:Margin Shortfall:INR 99999.00 Available:INR 0.00"


def ok(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


class Desk:
    def __init__(self, res=None, stuck=False, doubt=None, blocked=None):
        self.legs, self.lost, self.adopt, self.blocked = {}, {}, {}, blocked
        self.res, self.stuck, self.doubt, self.exits = res or {}, stuck, doubt, []

    async def enter(self, key, c, side, qty, s, product="M"):
        n, avg, why = self.res.get(key, (0, None, REFUSED))
        self.legs[key] = NS(qty=n, doubt=self.doubt if not n else None, stuck="a test: it cannot be closed" if self.stuck else None, kind=None, dead=False)
        return n, avg, why

    async def protect(self, *a, **k):
        pass

    async def exit(self, key, s, why, again=0, more=False, wide=None):
        self.exits.append(key)
        q = self.legs[key].qty
        if self.stuck:
            return 0, None
        self.legs[key].qty = 0
        return q, 100.0


def make(desk, legs=1, em=50, trades=(1,), squareoff=True):
    N = 375
    run = NS(_trs={t: {"ci": 0, "legs": [{"eg": N + em, "carried": False} for _ in range(legs)]} for t in trades}, mk=NS(days=[0, 1]), N=N)
    d = NS(id=9, last_run=run, last_t=em - 1, day_stop=None, day_stop_why=None, void_q=[], open_min=555, alerts=[])
    ex = Exec.__new__(Exec)
    ex.d, ex.desk, ex.s, ex.product = d, desk, {"squareoff_on_fail": squareoff, "sl_at_broker": False}, "M"
    ex.real, ex.failed, ex.voids, ex.pending, ex.busy = {}, set(), 0, {}, set()
    ex.behind = set()
    ex.alerts, ex.events = [], []
    ex.alert = ex.alerts.append
    ex.event = lambda kind, det: ex.events.append((kind, det))
    ex.contract = lambda ref, script=None: (NS(mult=1, lot=1, tsym="CRUDEOILM16DEC26C7300"), None)
    return ex


def ins(tno, k, em, n=10):
    return ("in", tno, k, em, REF, "buy", n, 100.0)


async def part_a():
    # 1. the owner's case: the one leg refused → no day stop, the minute voided, the trade number free, the next entry from the next minute
    ex = make(Desk())
    await ex.on_step({"new": [ins(1, 0, 50)], "minute": 49})
    ok(ex.d.day_stop is None, "refused entry: no 'no new trades today'")
    ok(len(ex.d.void_q) == 1 and ex.d.void_q[0][:3] == (49, 0, 1), f"its signal minute voided for its case: {ex.d.void_q}")
    ok(1 not in ex.failed and not ex.real and ex.voids == 1, "the trade number is free again (the next trade gets it)")
    ok(any(k == "live_failed" and d.get("void") and d["t"] == 49 for k, d in ex.events), "logged (a restart drops it again)")
    ok(any("looks for the next entry from the next minute" in a for a in ex.alerts), f"alert in words: {ex.alerts[-1:]}")
    ex.desk.res = {"9:1:0": (10, 101.0, "")}                      # the next signal (the next trade, the same number) is entered
    await ex.on_step({"new": [ins(1, 0, 53)], "minute": 52})
    ok((ex.real.get((1, 0)) or {}).get("state") == "open", "the next signal is entered (not blocked as a failed trade)")

    # 2. two legs: the first fills, the second is refused → the first squared off, then the same wait
    ex = make(Desk(res={"9:1:0": (10, 100.0, "")}), legs=2)
    await ex.on_step({"new": [ins(1, 0, 50), ins(1, 1, 50)], "minute": 49})
    ok(ex.desk.exits == ["9:1:0"] and ex.d.day_stop is None and ex.d.void_q, "a filled leg squared off, no day stop, voided")
    ok(any("squared off" in a and "next entry" in a for a in ex.alerts), "alert names the square-off and the wait")

    # 3. the filled leg could not be squared off (still held) → the day stops, the reason in words
    ex = make(Desk(res={"9:1:0": (10, 100.0, "")}, stuck=True), legs=2)
    await ex.on_step({"new": [ins(1, 0, 50), ins(1, 1, 50)], "minute": 49})
    ok(ex.d.day_stop == 49 and "still held" in (ex.d.day_stop_why or "") and not ex.d.void_q, f"held at the broker → day stop: {ex.d.day_stop_why}")

    # 4. the 6th refused entry of the day → the day stops
    ex = make(Desk())
    ex.voids = MAX_FAILED_ENTRIES
    await ex.on_step({"new": [ins(1, 0, 50)], "minute": 49})
    ok(ex.d.day_stop is not None and f"{MAX_FAILED_ENTRIES} entries" in ex.d.day_stop_why, f"cap → day stop: {ex.d.day_stop_why}")

    # 5. an adjustment's new leg refused (the trade is already open) → the old rule (day stop), the trade is kept
    ex = make(Desk())
    ex.d.last_run._trs[1]["legs"].append({"eg": 375 + 60, "carried": False})
    ex.real[(1, 0)] = {"qty": 10, "avg": 100.0, "key": "9:1:0", "state": "open", "side": "buy"}
    await ex.on_step({"new": [ins(1, 1, 60)], "minute": 59})
    ok(ex.d.day_stop is not None and "adjustment" in ex.d.day_stop_why and not ex.d.void_q, f"adjustment leg → day stop: {ex.d.day_stop_why}")

    # 6. the account is halted / 7. a lost order in doubt / 8. a later trade beside it / 9. no contract / 10. the setting keeps legs
    ex = make(Desk(blocked="you pressed Stop all orders"))
    await ex.on_step({"new": [ins(1, 0, 50)], "minute": 49})
    ok(ex.d.day_stop is not None and "stopped sending" in ex.d.day_stop_why, f"halted account → day stop: {ex.d.day_stop_why}")
    ex = make(Desk(doubt="an order's answer was lost"))
    await ex.on_step({"new": [ins(1, 0, 50)], "minute": 49})
    ok(ex.d.day_stop is not None and "not sure" in ex.d.day_stop_why, f"in doubt → day stop: {ex.d.day_stop_why}")
    ex = make(Desk(), trades=(1, 2))
    await ex.on_step({"new": [ins(1, 0, 50)], "minute": 49})
    ok(ex.d.day_stop is not None and not ex.d.void_q, f"a later trade exists → day stop (no renumbering): {ex.d.day_stop_why}")
    ex = make(Desk())
    ex.contract = lambda ref, script=None: (None, "not in today's instrument map")
    await ex.on_step({"new": [ins(1, 0, 50)], "minute": 49})
    ok(ex.d.day_stop is not None and "contract" in ex.d.day_stop_why, f"no contract → day stop: {ex.d.day_stop_why}")
    ex = make(Desk(res={"9:1:0": (10, 100.0, "")}), legs=2, squareoff=False)
    await ex.on_step({"new": [ins(1, 0, 50), ins(1, 1, 50)], "minute": 49})
    ok(ex.d.day_stop is not None and not ex.desk.exits, "squareoff_on_fail off: the legs kept, day stop (as before)")

    # 11. paper.Deployment.apply_voids: the case's entry pinned False at the minute (others / adjustments kept), the old ticks dropped
    nan = float("nan")
    o = NS(void_q=[(10, 0, 1, 12)], s={"cases": [{}, {}]},
           pins={"c": {10: {"e": {0: [True, True], 1: [True, False]}, "a": {0: {0: [True, True]}}}}, "ref": {}},
           ticks={(1, 0): [(11, 2, 90.0, nan, 0.0, 0), (13, 4, 120.0, nan, 0.0, 0)], (2, 0): [(11, 2, 80.0, nan, 0.0, 0)]})
    paper.Deployment.apply_voids(o)
    ok(o.pins["c"][10]["e"] == {0: [False, False], 1: [True, False]} and o.pins["c"][10]["a"] == {0: {0: [True, True]}},
       f"pinned: {o.pins['c'][10]}")
    ok([x[0] for x in o.ticks[(1, 0)]] == [13] and len(o.ticks[(2, 0)]) == 1 and not o.void_q, "the void's ticks dropped, others kept")
    o = NS(void_q=[(7, None, 1, 8)], s={"cases": [{}, {}]}, pins={"c": {}, "ref": {}}, ticks={})
    paper.Deployment.apply_voids(o)
    ok(o.pins["c"][7]["e"] == {0: [False, False], 1: [False, False]}, "no case known → every case voided at the minute")


def part_c():
    """paper.Deployment._finish (the run page's state): a Live trade not taken — legs never placed are "not placed" (never open: no Square
    off, no P&L); a leg filled and squared off because the trade was not taken says so; a leg still held stays open"""
    import threading
    nan = float("nan")

    def fin(trs, failed, real):
        run = NS(_trs={tr["no"]: {"legs": [{"sl": None, "tp": None, "trails": 0} for _ in tr["legs"]]} for tr in trs})
        o = NS(open_min=555, hub=NS(lock=threading.Lock(), bars=NS(last=lambda n: [[nan]]), health={}, feed={}, primary="fyers"), row={"settings": {}},
               leg_inst=lambda ref, script=None: None, price=lambda mk, ref, t: 110.0, arm=lambda *a: None, disarm=lambda: None, seen={},
               spot_i=None, fut_i=None, last_stored=date(2026, 12, 15), armed={}, unwatched=[], alerts=[], day_stop=None, day_stop_why=None,
               exec=NS(failed=set(failed), real=real, not_placed=len(failed)))
        return paper.Deployment._finish(o, 60, None, False, None, run, trs, [], [], [], {})

    def leg(k, em=50):
        return {"instrument": f"X{k}", "action": "buy", "qty": 10, "entry": 100.0, "entry_time": "10:05", "em": em, "ref": ["opt"]}
    st = fin([{"no": 1, "em": 50, "legs": [leg(0)]}], {1}, {})
    tr = st["trades"][0]
    ok(tr["legs"][0].get("failed") and not tr["open"] and tr["pnl"] is None and tr.get("failed"), f"never placed → not open, no P&L: {tr}")
    ok(st["open"] == 0 and st["count"] == 0 and st["pnl"] == 0 and st["not_placed"] == 1, "no open trade, no P&L, 1 not placed")
    st = fin([{"no": 1, "em": 50, "legs": [leg(0), leg(1)]}], {1}, {(1, 0): {"state": "closed", "unwound": True, "key": "9:1:0"}})
    ok(all(x.get("failed") for x in st["trades"][0]["legs"]) and "squared off" in st["trades"][0]["legs"][0]["reason"],
       "a leg filled then squared off (the trade not taken) says so; the other: not placed")
    st = fin([{"no": 1, "em": 50, "legs": [leg(0), leg(1)]}], {1}, {(1, 0): {"state": "stuck", "unwound": True, "key": "9:1:0"}})
    ok(st["trades"][0]["open"] and st["trades"][0]["legs"][0].get("mtm") == 100.0 and not st["trades"][0]["legs"][0].get("failed"),
       "a leg still held at the broker stays open (its Square off stays)")
    st = fin([{"no": 1, "em": 50, "legs": [leg(0), leg(1, 58)]}], {1}, {(1, 0): {"state": "open", "key": "9:1:0"}})
    L0, L1 = st["trades"][0]["legs"]
    ok(st["trades"][0]["open"] and L0.get("mtm") == 100.0 and L1.get("failed") and st["pnl"] == 100.0,
       "an adjustment leg not placed: the trade's real leg stays open with its P&L, the new leg not placed")
    st = fin([{"no": 1, "em": 50, "legs": [leg(0)]}], set(), {(1, 0): {"state": "open", "key": "9:1:0"}})
    ok(st["open"] == 1 and st["count"] == 1 and not st["trades"][0]["legs"][0].get("failed"), "a normal trade unchanged")


def part_d():
    """main._dep_history (the Transactions tab): the trade not taken is kept — "not placed", the broker's words, no number, no P&L — apart
    from the next trade that took its number; a trade not taken that stopped the day is kept too"""
    from datetime import datetime, timedelta, timezone
    from app import main
    T0 = datetime(2026, 12, 15, 4, 35, tzinfo=timezone.utc)                 # 10:05 IST
    at = lambda s_: T0 + timedelta(seconds=s_)
    D = date(2026, 12, 15)

    class C:
        def __init__(self, ev, od):
            self.ev, self.od = ev, od

        def execute(self, sql, args=()):
            if "FROM live_orders" in sql:
                rows = self.od
            elif "kind = 'paper_in'" in sql:
                rows = [{"day": D, "detail": x["detail"]} for x in self.ev if x["kind"] == "paper_in"]
            elif "FROM live_versions" in sql:
                rows = []
            else:
                rows = self.ev
            return NS(fetchall=lambda: rows)
    ev = [{"day": D, "kind": "paper_in", "detail": {"e": ["in", 1, 0, 50, REF, "buy", 10, 100.0]}, "at": at(0)},
          {"day": D, "kind": "live_failed", "detail": {"tno": 1, "t": 49, "void": True, "why": REFUSED}, "at": at(9)},
          {"day": D, "kind": "paper_in", "detail": {"e": ["in", 1, 0, 53, REF, "buy", 10, 101.0]}, "at": at(180)},
          {"day": D, "kind": "paper_out", "detail": {"e": ["out", 1, 0, 60, 111.0, "exit condition"]}, "at": at(600)}]
    pl = lambda oid, tag, t_, side="B": {"at": at(t_), "kind": "placed", "tag": tag, "oid": oid,
                                         "detail": {"side": side, "qty": 10, "kind": "LMT", "price": 100, "tsym": "CRUDEOILM16DEC26C7300"}}
    od = [pl("A", "9:1:0:in0.0", 1), {"at": at(2), "kind": "order", "tag": "9:1:0:in0.0", "oid": "A",
                                      "detail": {"status": "rejected", "filled": 0, "reason": "RED:Margin Shortfall:INR 99999.00"}},
          pl("B", "9:1:0:in0.0.r1", 181), {"at": at(182), "kind": "order", "tag": "9:1:0:in0.0.r1", "oid": "B",
                                           "detail": {"status": "complete", "filled": 10, "avg": 100.0}},
          pl("C", "9:1:0:out0.0.r1", 601, "S"), {"at": at(602), "kind": "order", "tag": "9:1:0:out0.0.r1", "oid": "C",
                                                 "detail": {"status": "complete", "filled": 10, "avg": 110.0}}]
    h = main._dep_history(C(ev, od), 9, "CRUDEOILM", "live")
    T = h["trades"]
    bad = [t for t in T if t.get("failed")]
    good = [t for t in T if not t.get("failed")]
    ok(len(T) == 2 and len(bad) == 1 and len(good) == 1, f"two transactions kept apart: {[(t['key'], t.get('failed')) for t in T]}")
    if len(bad) == 1 and len(good) == 1:
        b, g = bad[0], good[0]
        ok(b["legs"][0].get("failed") and "Margin Shortfall" in b["legs"][0]["why"] and b["pnl"] is None and not b["open"] and b["txn"] is None,
           f"not placed, the broker's words, no P&L, no number: {b['legs'][0].get('why')}")
        ok(g["pnl"] == 100.0 and g["txn"] == 1 and len(g["legs"][0]["orders"]) == 2, f"the next trade: its own orders and P&L ({g['pnl']}, #{g['txn']})")
        ok(h["summary"]["closed"] == 1 and h["summary"]["pnl"] == 100.0, "the totals count only the trade taken")
    ev2 = [{"day": D, "kind": "paper_in", "detail": {"e": ["in", 1, 0, 50, REF, "buy", 10, 100.0]}, "at": at(0)},
           {"day": D, "kind": "live_failed", "detail": {"tno": 1, "t": 49, "why": "5 entries were not taken today"}, "at": at(9)},
           {"day": D, "kind": "paper_out", "detail": {"e": ["out", 1, 0, 60, 90.0, "stop loss"]}, "at": at(600)}]
    h = main._dep_history(C(ev2, od[:2]), 9, "CRUDEOILM", "live")
    t = h["trades"][0]
    ok(len(h["trades"]) == 1 and t.get("failed") and not t["open"] and t["pnl"] is None and "Margin" in t["legs"][0]["why"] and t["txn"] == 1,
       "a trade not taken that stopped the day: kept, not placed, not open, its number")


def leg(cp="CE", **kw):
    return {"segment": "option", "expiry": "current_week", "cp": cp, "strike": {"by": "atm"}, "lots": 1, "action": "buy", **kw}


def quants(day):
    ex5 = {"terms": [{"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 5}}], "joins": []}
    rsi = {"name": "VOID RSI", "index": "NIFTY", "from": day, "to": day,
           "indicators": [{"id": "rsi", "type": "rsi", "source": "spot", "tf": 1, "params": {"period": 14}}],
           "cases": [{"name": "Case 1", "exit": ex5, "legs": [leg(sl={"unit": "pct", "value": 15})],
                      "entry": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "crosses_above", "right": {"num": 52}}], "joins": []}}],
           "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 8}}
    clock = {"name": "VOID CLOCK", "index": "NIFTY", "from": day, "to": day,
             "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
             "cases": [{"name": "Case 1", "exit": ex5, "legs": [leg()],
                        "entry": {"terms": [{"left": {"clock": "now"}, "op": "at_or_above", "right": {"time": "10:00"}}], "joins": []}}],
             "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 3}}
    return rsi, clock


def part_b():
    from app.db import pool
    from app import fyers as fy
    from app.blocks import trading_days
    from app.engine.sim import Run
    from app.live import engine
    pool.open(wait=True)
    days = trading_days("NIFTY")
    if not days:
        print("SKIP part B — no stored NIFTY days")
        return
    D = date.fromisoformat(str(days[-1])[:10])
    with pool.connection() as c:
        fy.load_scripts(c)
        lot = paper._lot(c, "NIFTY")
    for strat, clock in zip(quants(D.isoformat()), (False, True)):
        s = engine.normalize(strat)
        mk = engine.day_market(s, D)
        di, N = len(mk.days) - 1, mk.N
        base = Run(s, mk, lot).run()
        if not base:
            print(f"SKIP {strat['name']} {D}: no trade that day")
            continue
        t0 = base[0]["em"] - 1                                    # the first trade's signal minute (today)
        pins = {"c": {di * N + t0: {"e": {0: [False, False]}, "a": {}}}, "ref": {}}
        got = Run(s, mk, lot, pins=pins).run()
        ok(all(tr["em"] != t0 + 1 for tr in got), f"{strat['name']} {D}: no trade at the voided minute ({t0 + 1})")
        if got:
            ok(got[0]["no"] == base[0]["no"] and got[0]["em"] > t0 + 1, f"{strat['name']}: the next trade gets its number, later "
               f"(minute {got[0]['em']} vs {t0 + 1})")
        if clock:
            ok(bool(got) and got[0]["em"] == t0 + 2, f"{strat['name']}: a clock entry comes back exactly one minute later "
               f"({got[0]['em'] if got else None} vs {t0 + 2})")
        if clock:                                                 # (every later clock trade moves by the same minute)
            ok(len(got) == len(base), f"{strat['name']}: the day still takes its {len(base)} trades ({len(got)})")
        else:
            later = [tr for tr in base if tr["em"] > (got[0]["xm"] if got and got[0].get("xm") is not None else 10 ** 6)]
            ok(not later or any(g["em"] == later[0]["em"] for g in got), f"{strat['name']}: the later trades of the day come back as before")


def main():
    asyncio.run(part_a())
    part_c()
    part_d()
    part_b()
    print("FAILS:", FAILS or "none")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
