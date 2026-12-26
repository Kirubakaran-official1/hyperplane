"""Stop / target orders left at the broker without a position (2026-12-26, world.py seeds 31606 / 31838 / 30002): a leg closed by hand while the
account was signed out — its stop could not be cancelled and was forgotten; touched later it opens a position the other way.
python -m tests.live.sweep_unit"""
import asyncio
from types import SimpleNamespace as NS

from app.live.brokers.base import OrderState, SessionExpired
from app.live.orders import Desk, Leg

FAILS = []


def ok(c, t):
    print("PASS" if c else "FAIL", t)
    if not c:
        FAILS.append(t)


def desk(orders, legs=(), refuse=False):
    d = Desk(NS(name="t", max_ops=10), lambda c_: 100.0)
    gone = []
    for key, side, qty in legs:
        L = d.legs[key] = Leg(key, NS(tsym="X", tick=0.05, lot=65, freeze=None, exch="NFO"), side, "M")
        L.qty = qty
    for oid, tag, side, qty in orders:
        d.book[oid] = OrderState(oid=oid, tag=tag, status="open", qty=qty, side=side, tsym="X", raw={"exch": "NFO"})

    async def cancel(oid):
        if d.refuse:
            return                                                # (no session: Desk._cancel swallows it, the order goes on resting)
        gone.append(oid)
        d.book[oid].status = "cancelled"
    d.refuse, d._cancel = refuse, cancel
    return d, gone


async def twice(d, net):
    await d.sweep({"X": net})
    await d.sweep({"X": net})


async def main():
    d, gone = desk([("s", "1:1:0:sl.0", "S", 65)], [("1:1:0", "B", 65)])
    await twice(d, 65)
    ok(not gone, "a held leg's own stop rests on")
    d, gone = desk([("s", "1:1:0:sl.0", "S", 65)], [("1:1:0", "B", 0)])
    await d.sweep({"X": 0})
    ok(not gone, "a leg that is over: nothing at the first check")
    await d.sweep({"X": 0})
    ok(gone == ["s"], "… its stop is cancelled at the second")
    d, gone = desk([("s", "1:1:0:sl.0", "S", 65)], [("1:1:0", "B", 0)], refuse=True)
    for _ in range(4):
        await d.sweep({"X": 0})
    d.refuse = False
    await d.sweep({"X": 0})
    ok(gone == ["s"], "refused for the missing session → tried again until it is gone")
    d, gone = desk([("s", "1:1:0:sl.0", "S", 65)], [("1:1:0", "B", 0)])
    d.legs["1:1:0"].entering = True
    await twice(d, 0)
    ok(not gone, "a leg just entering is left alone")
    d, gone = desk([("s", "1:1:0:sl.0", "S", 65)], [("1:1:0", "B", 0)])
    d.ready = False
    await twice(d, 0)
    ok(not gone, "just started, the legs not known yet → nothing")
    d, gone = desk([("s", "7:1:0:sl.0", "S", 65), ("t", "7:1:0:tp.0", "S", 65)], [("1:1:0", "B", 65)])
    await twice(d, 130)
    ok(not gone, "a deleted quant's stop and target that still protect what is held rest on")
    d, gone = desk([("s", "7:1:0:sl.0", "S", 65), ("m", "1:1:0:sl.0", "S", 65)], [("1:1:0", "B", 65)])
    await twice(d, 65)
    ok(gone == ["s"], "a deleted quant's stop that covers nothing any more is cancelled, the other quant's stays")
    d, gone = desk([("s", "7:1:0:sl.0", "B", 65)], [("1:1:0", "S", 0)])
    await twice(d, -65)
    ok(not gone, "the same for a sold leg: its stop protects the short that is held")
    await twice(d, 0)
    ok(gone == ["s"], "… and goes when the short is gone")
    d, gone = desk([("x", "", "S", 65), ("i", "1:1:0:in0.0", "B", 65)], [("1:1:0", "B", 0)])
    await twice(d, 0)
    ok(not gone, "the owner's own order and an entry are never touched")

    # the whole way: the session missing while the position is closed by hand, then signed in again
    d = Desk(NS(name="t", max_ops=10), lambda c_: 100.0)
    L = d.legs["1:1:0"] = Leg("1:1:0", NS(tsym="X", tick=0.05, lot=65, freeze=None, exch="NFO"), "B", "M")
    L.qty, L.sl = 65, ["s"]
    d.book["s"] = OrderState(oid="s", tag="1:1:0:sl.0", status="open", qty=65, side="S", tsym="X")
    sent = []

    async def call(pri, fn, *a, **k):
        if d.away:
            raise SessionExpired("no session")
        sent.append(a[0])
        d.book[a[0]].status = "cancelled"

    async def refresh():
        return True
    d.call, d.refresh, d.away, d.b.cancel = call, refresh, True, None
    await d.sync_positions({"X": 0})
    await d.sync_positions({"X": 0})
    ok(L.qty == 0 and not sent and d.book["s"].status == "open", "closed by hand while signed out: the leg is over, the stop still rests at the broker")
    d.away = False
    d.kick_waiting()
    await asyncio.sleep(0.05)
    ok(sent == ["s"], "signed in again → it is cancelled at once")

    # one quant's exit and the owner's closing by hand in the same moment, another quant in the same contract (31838)
    d, gone = desk([], [("1:1:0", "B", 800), ("2:1:0", "B", 0)])
    back = []

    async def undo(L, n, why=None):
        back.append((L.key, n))

    async def held(L):
        return -30
    d._undo, d.held = undo, held
    await d._check_other_way(d.legs["2:1:0"], 30, "the exit")
    ok(not back, "another quant still counts the contract: nothing yet")
    await d.sync_positions({"X": -30})
    await d.sync_positions({"X": -30})
    await asyncio.sleep(0.05)
    ok(back == [("2:1:0", 30)] and d.legs["1:1:0"].qty == 0, "that one turns out closed by hand too → only what Lens sold too much is bought back")


asyncio.run(main())
print("ALL PASSED" if not FAILS else f"FAILED: {FAILS}")
raise SystemExit(1 if FAILS else 0)
