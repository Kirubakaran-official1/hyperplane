"""Lens Live service (container lens-live, 2026-12-10, Phase 1 of the Lens Live plan): the vendors' live feeds → the hub's minute bars
(Rust) → the snapshot and health served on :8010 inside the docker network (lens-api passes them on). Restarts itself each morning at 08:55 IST
(docker brings it back with today's instruments)."""
import asyncio
import os
import time
from datetime import datetime

import uvicorn
from fastapi import FastAPI

from .. import fyers as fy
from ..db import init_db, pool
from . import hours, paper, universe
from .feeds import dhan_feed, fyers_feed, upstox_feed
from .hub import SCHEMA, VENDORS, Hub
from .later import forever, writer

PORT = int(os.environ.get("LIVE_PORT", "8010"))
api = FastAPI()
HUB = {}


@api.get("/health")
def health():
    h = HUB.get("hub")
    if not h:
        return {"ready": False}
    kinds = {}
    for x in h.inst:
        kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
    return {"ready": True, "day": HUB["day"], "instruments": len(h.inst), "kinds": kinds, "feeds": h.health or h.stats(), "primary": h.primary,
            "watched": len(h.bars.watch_state())}


@api.get("/leg_minutes")
def leg_minutes(dep: int, ref: str, script: str | None = None):
    """today's minute closes of one deployment leg's contract (the run page's trade chart, 2026-12-12) — None where it has not traded yet"""
    from . import paper
    from .execute import parse_ref
    hub, d = HUB.get("hub"), paper.DEPS.get(dep)
    if hub is None or d is None:
        return {"close": None, "why": "not running in the live service now"}
    i = d.leg_inst(parse_ref(ref), script)
    if i is None:
        return {"close": None, "why": "its contract is not streamed"}
    m = hub.mkt[i]
    a = hub.today([i], max(0, min(hours.place(m), hours.MINUTES[m] - 1)))[0]
    return {"close": [None if v != v else round(float(v), hours.DEC) for v in a[:, 3]]}


@api.get("/snapshot")
def snapshot(kind: str | None = None, q: str | None = None, limit: int = 600):
    h = HUB.get("hub")
    return {"ready": bool(h), "rows": h.snapshot(kind, q, min(max(limit, 1), 6000)) if h else []}


def prune_live_days(keep=None, today=None):
    """the stream's day folders (data/live/YYYY-MM-DD — ~70 MB a day, never cleaned before 12 Dec 2026): only today's is read (a restart
    reloads the day from it); the evening update stores every day in the market files for good. The last LENS_LIVE_KEEP_DAYS (5) are kept
    as a margin; older ones go. Runs at every start — the service restarts itself each morning at 08:55."""
    import re
    import shutil
    from datetime import date, timedelta
    from .hub import LIVE_DIR
    keep = int(os.environ.get("LENS_LIVE_KEEP_DAYS", "5")) if keep is None else keep
    cut = (today or datetime.now(fy.IST).date()) - timedelta(days=keep)
    gone = []
    for n in sorted(os.listdir(LIVE_DIR)) if os.path.isdir(LIVE_DIR) else []:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", n) and date.fromisoformat(n) < cut:
            shutil.rmtree(os.path.join(LIVE_DIR, n), ignore_errors=True)
            gone.append(n)
    if gone:
        print(f"stream folders older than {keep} days removed: {', '.join(gone)}", flush=True)
    return gone


def loops(hub, stop):
    """the hub's own loops: (name, function)"""
    async def flush():
        while not stop.is_set():
            hub.flush()
            await asyncio.sleep(0.1)

    async def minutes():
        n = 0
        while not stop.is_set():
            await asyncio.sleep(60.3 - (time.time() % 60))
            hub.flush()
            hub.minute(time.time())
            n += 1
            try:
                await asyncio.to_thread(hub.write, HUB["day"])   # every minute: a restart reloads the day from these files
            except Exception as e:                               # noqa: BLE001 — 2026-12-26: a full disk here ended the whole service; the bars
                print(f"the minute's bars were not written ({type(e).__name__}: {e}) — kept for the next minute", flush=True)    # are kept

    async def stats():
        n_ = 0
        while not stop.is_set():
            await asyncio.sleep(60)
            hub.stats()
            n_ += 1
            if n_ % 30 == 1:                                     # every 30 minutes: the disk (2026-12-12 — a full disk stopped both databases)
                try:
                    import shutil
                    from . import notify
                    from .hub import LIVE_DIR
                    free = shutil.disk_usage(LIVE_DIR if os.path.isdir(LIVE_DIR) else "/").free / 1e9
                    if free < float(os.environ.get("LENS_DISK_ALERT_GB", "15")):
                        notify.send(f"Disk space low on the server: {free:.1f} GB free. Day-file builds stop below 6 GB; databases fail when it is "
                                    "full. Free space: docker builder prune -f · docker image prune -f · old exports.", key="disk-low", every=6 * 3600)
                        notify.inbox("admins", "system", "disk", f"Disk space low: {free:.1f} GB free", {"text": "Day-file builds stop below 6 GB; "
                                     "databases fail when the disk is full. Free space on the server: docker builder prune -f · docker image prune -f."},
                                     key=f"disk-{datetime.now(fy.IST).date()}", sev="alert")
                except Exception as e:                           # noqa: BLE001
                    print(f"disk check: {e}", flush=True)
            def store():
                with pool.connection() as c:
                    if not hours.DELTA:                          # (the admin's feed report is about NSE / MCX's three vendors)
                        hub.store_stats(c, HUB["day"])
                    return c.execute("SELECT live_primary FROM lens_limits WHERE id = 1").fetchone()
            try:
                r = await asyncio.to_thread(store)
                if r and r["live_primary"] in VENDORS and r["live_primary"] != hub.primary:
                    hub.set_primary(r["live_primary"])
                    print(f"primary feed: {hub.primary}", flush=True)
            except Exception as e:                               # noqa: BLE001
                print(f"stats: {e}", flush=True)

    async def morning():
        while not stop.is_set():
            n = datetime.now(fy.IST)
            cut = n.replace(hour=8, minute=55, second=0, microsecond=0)
            if n >= cut and HUB["started"] < cut:                    # started before this morning's 08:55 → restart with today's list
                hub.flush()
                try:
                    await asyncio.to_thread(hub.write, HUB["day"])
                    await writer(pool).flush(20)                 # (what was decided and done is stored first)
                except Exception as e:                           # noqa: BLE001 — the restart itself never fails
                    print(f"before the restart: {type(e).__name__}: {e}", flush=True)
                print("08:55 — restarting for today's instruments", flush=True)
                os._exit(0)
            await asyncio.sleep(20)

    async def next_day():
        """Delta Exchange: a new day begins at 17:30, in the second the old one ends → started again with its daily options, once the last minute's
        orders are out (the day's own step is at 17:30:00) — before the next minute is got ready (:45)"""
        while not stop.is_set():
            if hours.day().isoformat() != HUB["day"] and time.time() % 60 >= 8:
                end = time.time() + 20
                while time.time() < end and any(getattr(d, "exec", None) is not None and d.exec.working() for d in paper.DEPS.values()):
                    await asyncio.sleep(0.5)
                hub.flush()
                try:
                    await asyncio.to_thread(hub.write, HUB["day"])
                    await writer(pool).flush(10)
                except Exception as e:                           # noqa: BLE001
                    print(f"before the restart: {type(e).__name__}: {e}", flush=True)
                print("17:30 — a new Delta Exchange day: starting again with its options", flush=True)
                os._exit(0)
            await asyncio.sleep(1)

    return [("prices", flush), ("minute bars", minutes), ("feed numbers", stats), ("new day", next_day) if hours.DELTA else ("morning restart", morning)]


def parts(hub, stop, pool, feeds=()):
    """everything the live service does, each part started again by itself if it ever fails (later.forever): one error never ends the others"""
    return [forever(name, fn, stop) for name, fn in [*loops(hub, stop), ("deployments", lambda: paper.run(hub, stop, pool)), *feeds]]


async def main():
    init_db()
    today = hours.day()                                           # (one day for the list, the bars and the folder)
    with pool.connection() as c:
        c.execute(SCHEMA)
        c.commit()
        fy.load_scripts(c)
        inst = await asyncio.to_thread(universe.build, c, today)
        prim = c.execute("SELECT live_primary FROM lens_limits WHERE id = 1").fetchone()
    hub = Hub(inst, today)
    if prim and prim["live_primary"] in VENDORS:
        hub.set_primary(prim["live_primary"])
    day = today.isoformat()
    got = await asyncio.to_thread(hub.reload, day)               # a restart in the day: today's bars so far come back
    await asyncio.to_thread(prune_live_days)
    HUB.update(hub=hub, day=day, started=datetime.now(fy.IST))
    print(f"Lens Live ready — {len(inst)} instruments, primary feed {hub.primary}, {got} bars of today reloaded", flush=True)
    stop = asyncio.Event()
    server = uvicorn.Server(uvicorn.Config(api, host="0.0.0.0", port=PORT, log_level="warning"))
    feeds = (("Dhan feed", lambda: dhan_feed.run(hub, stop)), ("Fyers feed", lambda: fyers_feed.run(hub, stop)),
             ("Upstox feed", lambda: upstox_feed.run(hub, stop)))
    if hours.DELTA:
        from .feeds import delta_feed
        feeds = (("Delta Exchange feed", lambda: delta_feed.run(hub, stop)),)
    await asyncio.gather(server.serve(), *parts(hub, stop, pool, feeds))


if __name__ == "__main__":
    asyncio.run(main())
