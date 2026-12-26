"""Nothing is sent when the exchange takes no orders any more (2026-12-26, world.py seeds 41264 / 41333 / 42653 / 47107): an exit condition met on the
session's last candle was sent at 15:30:00, refused three times, and that stopped the whole account until Resume — also the next morning.
python -m tests.live.market_closed_unit"""
import asyncio
from datetime import date
from types import SimpleNamespace as NS

from app.live.brokers.base import Rejected
from app.live.orders import Desk, Leg, Stopped
from app.live.paper import rolled

FAILS = []


def ok(c, t):
    print("PASS" if c else "FAIL", t)
    if not c:
        FAILS.append(t)


async def main():
    d = Desk(NS(name="t", max_ops=10), lambda c_: 100.0)
    L = d.legs["1:1:0"] = Leg("1:1:0", NS(tsym="X", tick=0.05, lot=65, freeze=None, exch="NFO"), "B", "M")
    L.qty, L.avg, L.sl = 65, 100.0, ["s"]
    seen, reads = [], []
    d.on_event = lambda what, x: seen.append((what, x))

    async def held(L_):
        reads.append(1)
        return 65
    d.held, d.clock, d.hours = held, lambda e: False, lambda e, g: False
    n, _ = await d.exit("1:1:0", {"exit_buffer_pct": 2, "exit_retries": 3, "exit_every_s": 1}, "exit")
    ok(n == 0 and L.qty == 65 and L.waits == "exit" and L.sl == ["s"] and not reads and not L.busy, "the exit after the close: nothing asked, nothing cancelled, it waits")
    ok(any(w == "alert" and "next open" in x["text"] for w, x in seen), "… and it is said")
    for _ in range(5):
        d._refused("1:1:0:out0.0", "market closed")
    ok(d.halted is None and d.refused_row == 0, "refusals after the close never stop the account")
    try:
        d._may_send("1:1:0:out0.0")
        ok(False, "a new order after the close is not sent")
    except Stopped:
        ok(True, "a new order after the close is not sent")
    await d.protect("1:1:0", 80.0, None, {"sll_buffer_pct": 5})
    ok(L.sl_level == 80.0 and L.sl == ["s"], "a stop after the close: only its level is kept (placed at the next open)")

    d.clock, d.hours = lambda e: True, lambda e, g: False            # the clock says open, no price came yet (a restart, the feeds away)
    d._may_send("1:1:0:out0.0")
    ok(True, "in the session without one price yet: an order goes all the same")
    d.hours = lambda e, g: True
    for _ in range(3):
        d._refused("1:1:0:out0.0", str(Rejected("price band")))
    ok(d.halted, "three refusals in a row in the session still stop the account")

    leg = {"tno": 2, "k": 0, "tsym": "X", "side": "B", "qty": 65, "avg": 100.0, "sl": 80.0, "tp": None}
    _, h = rolled({"day": "2026-12-28"}, {"day": "2026-12-28", "legs": [{**leg, "due": "exit"}]}, date(2026, 12, 29))
    ok(h["start"] == [{**leg, "tno": 0, "due": "exit"}] and not h["left"], "over the night: the exit that waited is kept with its leg")
    _, h = rolled({"day": "2026-12-28"}, {"day": "2026-12-28", "legs": [leg]}, date(2026, 12, 29))
    ok(h["left"] == [leg] and not h["start"], "a leg nobody was closing is still only said")
    c = {"no": 2, "legs": []}
    _, h = rolled({"day": "2026-12-28", "carry": c}, {"day": "2026-12-28", "legs": [leg, {**leg, "tno": 1, "due": "exit"}]}, date(2026, 12, 29))
    ok(h["start"] == [{**leg, "tno": 0}] and len(h["left"]) == 1, "a trade held over the night keeps its place")


asyncio.run(main())
print("ALL PASSED" if not FAILS else f"FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
