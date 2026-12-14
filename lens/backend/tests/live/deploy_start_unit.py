"""A deployment started in the middle of the session trades only from the minute it started (2026-12-14, paper.from_deploy).

Run inside a Lens container: python -m tests.live.deploy_start_unit
Part 1 needs nothing; part 2 runs the engine on the last stored NIFTY day (skipped when the container has no stored data)."""
import sys
from datetime import date, datetime, timedelta, timezone

from app.engine.strategy import normalize
from app.live.paper import from_deploy

IST = timezone(timedelta(hours=5, minutes=30))
FAIL = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {info}" if info else ""))
    if not ok:
        FAIL.append(name)


def quant(frm, to):
    pct = lambda v: {"unit": "pct", "value": v}
    leg = lambda cp, **kw: {"segment": "option", "expiry": "current_week", "cp": cp, "strike": {"by": "premium", "premium": 8, "side": "nearest"},
                            "lots": 1, "action": "buy", **kw}
    return {"name": "LIVE CHECK", "index": "NIFTY", "from": frm, "to": to,
            "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
            "cases": [{"name": "Case 1",
                       "entry": {"terms": [{"left": {"ind": "c1", "out": "close"}, "op": "above", "right": {"num": 0}}], "joins": []},
                       "exit": {"terms": [{"left": {"leg": 2, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 6}}], "joins": []},
                       "legs": [leg("CE", sl=pct(10), tp=pct(10), trail={"x": 5, "y": 3}), leg("PE", sl=pct(12))]}],
            "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 5}}


def part1():
    d = date(2026, 12, 14)
    s = normalize(quant(d.isoformat(), d.isoformat()))
    s0 = s["options"]["start"]
    at = lambda h, m: datetime(2026, 12, 14, h, m, 30, tzinfo=IST)
    check("before the open: the quant's own start", from_deploy(dict(s, options=dict(s["options"])), at(8, 50), d) == s0)
    check("deployed 12:00 → first signal on the 12:00 close (minute 165)", from_deploy(dict(s, options=dict(s["options"])), at(12, 0), d) == 165)
    check("deployed yesterday → the quant's own start", from_deploy(dict(s, options=dict(s["options"])), at(12, 0) - timedelta(days=1), d) == s0)
    check("no time → the quant's own start", from_deploy(dict(s, options=dict(s["options"])), None, d) == s0)
    utc = datetime(2026, 12, 14, 6, 30, tzinfo=timezone.utc)       # = 12:00 IST (the database gives UTC times)
    check("a UTC time is read in IST", from_deploy(dict(s, options=dict(s["options"])), utc, d) == 165)


def part2():
    try:
        from app.blocks import trading_days
        from app.engine.market import Market
        from app.engine.sim import Run
        days = trading_days("NIFTY")
    except Exception as e:                                         # noqa: BLE001
        print("SKIP part 2 —", e)
        return
    if not days:
        print("SKIP part 2 — no stored NIFTY days")
        return
    day = date.fromisoformat(str(days[-1])[:10])

    def trades(started):
        s = normalize(quant(day.isoformat(), day.isoformat()))
        from_deploy(s, started, day)
        mk = Market("NIFTY", day, day, warm=s["warmup"]["days"], history=40)
        mk.lots = {"NIFTY": 65}
        return Run(s, mk, 65).run(lambda f: True)

    whole = trades(None)
    late = trades(datetime(day.year, day.month, day.day, 12, 0, 20, tzinfo=IST))
    check(f"{day}: the whole day trades from 09:20", bool(whole) and whole[0]["entry_time"] <= "09:22", whole[0]["entry_time"] if whole else "none")
    check(f"{day}: deployed 12:00 → no entry before 12:01", bool(late) and min(t["entry_time"] for t in late) >= "12:01",
          ", ".join(t["entry_time"] for t in late))
    check(f"{day}: deployed 12:00 → the day's 5 trades still all taken", len(late) == 5, str(len(late)))


if __name__ == "__main__":
    part1()
    part2()
    print("ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
    sys.exit(1 if FAIL else 0)
