"""A leg closed at the very moment its stop / target order is on its way to the broker (2026-12-26, chaos.py seeds 827 / 1046 / 1288 / 2468): the exit puts
a new order list on the leg while the placing still waits. The order that comes back must be known to the leg AND taken away at once — never left
resting at the broker without a leg.   python -m tests.live.stop_race_unit"""
import asyncio
from types import SimpleNamespace as NS

from app.live.orders import Desk, Leg

FAILS = []


def ok(c, t):
    print("PASS" if c else "FAIL", t)
    if not c:
        FAILS.append(t)


async def case(which, how):
    c = NS(tsym="X", tick=0.05, lot=65, freeze=None, exch="NFO")
    d, L = Desk(NS(name="t", max_ops=10), lambda c_: 100.0), Leg("9:1:0", c, "B", "M")
    L.qty, L.avg = 65, 100.0
    d.legs["9:1:0"], gone, placed = L, [], []

    async def place(pri, tag, c_, side, qty, kind, px, trig, product, guard=None):
        await asyncio.sleep(0.02)                                  # on its way …
        if how == "closed":                                        # … the leg went out meanwhile, its lists emptied (sync / exit)
            L.sl, L.tp, L.qty = [], [], 0
        elif how == "busy":                                        # … an exit began and keeps only what still rests
            L.sl, L.tp, L.busy = [x for x in L.sl], [x for x in L.tp], True
        placed.append(f"o{len(placed) + 1}")
        d.book[placed[-1]] = NS(oid=placed[-1], status="open", tag=tag)
        return placed[-1]

    async def cancel(oid):
        gone.append(oid)
        d.book[oid].status = "cancelled"
    d._place, d._cancel = place, cancel
    s = {"sll_buffer_pct": 5, "tp_with_sl": True}
    await d.protect("9:1:0", 80.0 if which == "sl" else None, 130.0 if which == "tp" else None, s)
    held = L.sl if which == "sl" else L.tp
    if how == "calm":
        ok(placed == ["o1"] and held == ["o1"] and not gone, f"{which}: nothing happens meanwhile → it rests, the leg knows it")
    else:
        ok(placed and gone == placed and held == placed, f"{which}, {how} meanwhile → known to the leg and cancelled at once ({placed} / {gone} / {held})")


async def main():
    for w in ("sl", "tp"):
        for h in ("calm", "closed", "busy"):
            await case(w, h)


asyncio.run(main())
print("ALL PASSED" if not FAILS else f"FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
