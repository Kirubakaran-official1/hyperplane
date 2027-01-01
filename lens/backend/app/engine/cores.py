"""Ending the helper cores of a search — always, whatever happened to one of them (2026-12-30).

Python's own Pool.terminate() first waits for the lock of the queue the cores read their work from. When the computer runs short of memory the
kernel kills a core; killed while it held that lock, nobody gives it back, and terminate() waits for ever: the search stood still at its last
message with every process asleep, until somebody stopped it. shut() needs no lock: no new cores first, then every core is killed, then the pipes'
ends are closed, which ends the pool's own threads. Call it only when the pool's answers are in hand or given up."""
from multiprocessing.pool import TERMINATE


def shut(pool):
    if pool is None:
        return
    pool._terminate.cancel()                                       # (the finalizer Python would run at the end: the same terminate())
    pool._state = TERMINATE
    hs = (pool._worker_handler, pool._task_handler, pool._result_handler)
    for h in hs:
        h._state = TERMINATE
    pool._change_notifier.put(None)
    hs[0].join(10)                                                 # no killed core is replaced from here on
    ps = list(pool._pool)
    for p in ps:
        if p.exitcode is None:
            p.kill()
    for p in ps:
        p.join(10)
    lock = pool._outqueue._wlock
    if lock is not None:                                           # held by a core that is gone: given back
        if lock.acquire(timeout=0.3):
            lock.release()
        else:
            try:
                lock.release()
            except ValueError:
                pass
    for end, h in ((pool._inqueue._reader, hs[1]), (pool._outqueue._writer, hs[2])):
        try:
            if end is pool._outqueue._writer:
                end.close()
                h.join(5)
            else:
                h.join(0.5)                                        # (it may still be writing work nobody will read)
                end.close()
                h.join(5)
        except OSError:
            pass
