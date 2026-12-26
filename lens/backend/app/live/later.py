"""Lens Live — the database never holds up an order, and no loop ever ends the service (2026-12-26, the full live-trading audit).

  · Writer: everything the live service stores (orders, events, what is held, a deployment's state) is written in the order it happened by ONE
    background step, never by the event loop. The database away (a restart, a full disk, no free connection) → what was to be written waits
    and is written when it is back; prices, stops, exits and entries go on meanwhile.
  · forever: a loop of the service that fails is said and started again after a second. Before, ONE unexpected error in any loop (a full disk
    while the minute's bars were written) ended the whole live service in the middle of the session.
  · spawn: a background step kept referenced until it ends (asyncio keeps only weak references), its error printed."""
import asyncio
import collections
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

MAX_WAITING = 50_000
_TASKS = set()


async def _guarded(coro):
    try:
        return await coro
    except Exception:                                            # noqa: BLE001 — said, never an unhandled error
        traceback.print_exc()


def spawn(coro):
    t = asyncio.get_running_loop().create_task(_guarded(coro))
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)
    return t


async def forever(name, fn, stop=None):
    """fn() (a loop) — started again whenever it fails"""
    while stop is None or not stop.is_set():
        try:
            await fn()
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:                                   # noqa: BLE001
            traceback.print_exc()
            from . import notify
            notify.send(f"A part of Lens Live ({name}) failed and was started again: {type(e).__name__}: {e}"[:400], key=f"loop:{name}")
            await asyncio.sleep(1.0)


def _for_good(e):
    """is it the statement that is wrong (dropped), not the database that is away (tried again)?"""
    if isinstance(e, (TypeError, ValueError, KeyError, AttributeError, IndexError)):
        return True
    st = getattr(e, "sqlstate", None)
    return bool(st) and st[:2] not in ("08", "40", "53", "55", "57", "58")


class Writer:
    def __init__(self, pool):
        self.pool, self.q, self.task = pool, collections.deque(), None
        self.ex = ThreadPoolExecutor(1, thread_name_prefix="lens-write")
        self.away = None                                          # since when the database does not take anything

    def put(self, fn, alt=None):
        """fn(connection) → written soon, after everything put before it; alt(connection) = what to do when the statement itself is refused"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:                                      # not in the event loop: written now
            self._one(fn, alt)
            return
        self.q.append((fn, alt))
        while len(self.q) > MAX_WAITING:
            self.q.popleft()
        if self.task is None or self.task.done():
            self.task = loop.create_task(self._drain(loop))

    def _one(self, fn, alt):
        """→ True: written (or dropped for good), False: the database is away"""
        for f in (fn, alt):
            if f is None:
                break
            try:
                with self.pool.connection() as c:
                    f(c)
                return True
            except Exception as e:                               # noqa: BLE001
                if not _for_good(e):
                    return False
                if getattr(e, "sqlstate", None) == "23503" and "dep_id" in str(e):
                    return True                                  # its deployment was deleted meanwhile: nothing left to write for
                if alt is None or f is alt:
                    traceback.print_exc()
        return True

    def _many(self):
        n = 0
        while self.q and n < 200:
            if not self._one(*self.q[0]):
                return False
            self.q.popleft()
            n += 1
        return True

    async def _drain(self, loop):
        while self.q:
            if await loop.run_in_executor(self.ex, self._many):
                self.away = None
            else:
                self.away = self.away or time.time()
                await asyncio.sleep(1.0)

    async def flush(self, secs=10.0):
        """everything put so far is written → True (False: the database is still away after `secs`)"""
        end = time.monotonic() + secs
        while self.q or (self.task is not None and not self.task.done()):
            if time.monotonic() > end:
                return False
            await asyncio.sleep(0.05)
        return True


_W = {}


def writer(pool):
    """the one writer of this pool (one order of writing for the whole service)"""
    w = _W.get(id(pool))
    if w is None or w.pool is not pool:
        w = _W[id(pool)] = Writer(pool)
    return w
