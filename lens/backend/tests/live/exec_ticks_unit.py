"""execute.Exec.on_ticks — what Lens does when the tick watcher says a level was touched (2026-12-14: the target is watched by Lens while the
stop rests at the broker, Desk.protect). Run in a one-off lens container:
  docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v ./backend/app/live:/app/app/live lens-api python -m tests.live.exec_ticks_unit
Checks: a touched level whose own order rests at the broker → chase (the broker's order fills; Lens takes it out if not); a touched level with no
order at the broker → out at once; the trailing stop moves the stop order only while it rests; with the stop not at the broker → out at once."""
import asyncio

from app.live.execute import Exec

FAILS = []


def ok(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


class FakeDesk:
    def __init__(self, ps, pt):
        self.p, self.moved = (ps, pt), []

    def protected(self, key):
        return self.p

    async def move_sl(self, key, sl, s):
        self.moved.append(sl)


def make(ps, pt, at_broker=True):
    ex = Exec.__new__(Exec)
    ex.s = {"sl_at_broker": at_broker}
    ex.desk = FakeDesk(ps, pt)
    ex.real = {(1, 0): {"key": "d:1:0", "state": "open"}}
    ex.did = []

    async def chase(tno, k, r):
        ex.did.append("chase")

    async def exit_leg(tno, k, why):
        ex.did.append(f"exit:{why}")
    ex.chase, ex.exit_leg = chase, exit_leg
    return ex


async def run(ex, kind, **more):
    await ex.on_ticks([("tick", {"tno": 1, "k": 0, "kind": kind, **more})])
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    return ex.did


async def main():
    # target touched
    ok(await run(make(True, False), 4) == ["exit:take profit"], "target touched, only the stop rests (the default) → out at once")
    ok(await run(make(True, True), 4) == ["chase"], "target touched, a target order rests → chase (the broker's order fills)")
    ok(await run(make(False, False), 4) == ["exit:take profit"], "target touched, nothing at the broker → out at once")
    # stop touched
    ok(await run(make(True, False), 2) == ["chase"], "stop touched, the stop rests → chase")
    ok(await run(make(False, True), 2) == ["exit:stop loss"], "stop touched, the stop was refused (only a target rests) → out at once")
    ok(await run(make(True, True, at_broker=False), 2) == ["exit:stop loss"], "stop touched, stops not at the broker (setting) → out at once")
    # trailing
    ex = make(True, False)
    await run(ex, 1, sl=105.0)
    ok(ex.desk.moved == [105.0] and ex.did == [], "trailing: the resting stop order is moved, nothing else")
    ex = make(False, True)
    await run(ex, 1, sl=105.0)
    ok(ex.desk.moved == [] and ex.did == [], "trailing with no stop at the broker: nothing sent (Lens watches the stop)")
    # a closed leg is left alone
    ex = make(True, False)
    ex.real[(1, 0)]["state"] = "closed"
    ok(await run(ex, 4) == [], "a closed leg: nothing")
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}", flush=True)
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    asyncio.run(main())
