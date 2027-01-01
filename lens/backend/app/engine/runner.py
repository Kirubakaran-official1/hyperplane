"""The backtest engine service (container lens-engine): runs backtests and data-block builds from the bt_runs queue, several at once —
one worker process per CPU core (ENGINE_WORKERS). The workers read the same day blocks, so the operating system's file cache serves
them all from one copy in memory. Each worker opens its own database connection.

Today's lot sizes come from Fyers' public symbol lists (NSE_FO / BSE_FO, no sign-in) once a day (owner 2026-11-21: "today's lot size
always"); until the first refresh the known sizes of 20 Nov 2026 are used.
"""
import copy
import functools
import json
import math
import os
import time
import traceback
import urllib.request
import multiprocessing as mp
from datetime import date, datetime

import psycopg
from psycopg.rows import dict_row

from .. import fyers as fy

SCHEMA = """
CREATE TABLE IF NOT EXISTS bt_runs (
    id          BIGSERIAL PRIMARY KEY,
    kind        TEXT NOT NULL DEFAULT 'backtest',          -- backtest · blocks
    name        TEXT NOT NULL DEFAULT '',
    strategy    JSONB NOT NULL DEFAULT '{}'::jsonb,
    status      TEXT NOT NULL DEFAULT 'queued',            -- queued · running · done · failed · cancelled
    message     TEXT NOT NULL DEFAULT '',
    progress    REAL NOT NULL DEFAULT 0,
    result      JSONB,
    trades      JSONB,
    by_admin    TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at  TIMESTAMPTZ,
    ended_at    TIMESTAMPTZ,
    ms          INT
);
-- an optimization's tested settings while it runs (round 50): Resume after a stop or a failure, and an engine restart, carry on from them
CREATE TABLE IF NOT EXISTS opt_checkpoints (
    run_id      BIGINT PRIMARY KEY REFERENCES bt_runs (id) ON DELETE CASCADE,
    data        BYTEA NOT NULL,
    tested      INT NOT NULL,
    elapsed     REAL NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS bt_runs_open ON bt_runs (id) WHERE status IN ('queued', 'running');
-- a finished optimization's lists of up to 1,000 settings (owner 2026-12-27, engine/views.py): one gzip JSON a list, read when its tab is opened
CREATE TABLE IF NOT EXISTS opt_views (
    run_id      BIGINT NOT NULL REFERENCES bt_runs (id) ON DELETE CASCADE,
    view        TEXT NOT NULL,                             -- req · unseen · steady · profit · kelly · drawdown
    n           INT NOT NULL,
    total       INT NOT NULL,
    data        BYTEA NOT NULL,
    PRIMARY KEY (run_id, view)
);
-- the Premium Finder app (2026-12-25): the best premium of each script · weekly / monthly · CE / PE from the market itself (engine/pfmarket.py),
-- shared by everyone (market data, no one's quant) — read-only to the web login
CREATE TABLE IF NOT EXISTS pf_best (
    idx         TEXT NOT NULL,
    kname       TEXT NOT NULL,                             -- weekly · monthly
    cp          TEXT NOT NULL,                             -- CE · PE
    summary     JSONB NOT NULL,
    report      JSONB NOT NULL,
    built_at    TEXT,                                      -- the backtest data build it read (blocks summary built_at)
    run_id      BIGINT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (idx, kname, cp)
);
-- every backtest belongs to the Lens user who ran it (owner 2026-11-21: backtests live in the Lens app); data builds have none
ALTER TABLE bt_runs ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES lens_users(id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS bt_runs_user ON bt_runs (user_id, id DESC);
-- the quant a run belongs to (a quant keeps every run; deleting the quant deletes them)
ALTER TABLE bt_runs ADD COLUMN IF NOT EXISTS quant_id BIGINT REFERENCES lens_quants(id) ON DELETE CASCADE;
ALTER TABLE bt_runs ADD COLUMN IF NOT EXISTS starred BOOLEAN NOT NULL DEFAULT false;
-- an optimization copied from another Lens (2026-12-23, transfer.py): 'local' / 'server' = where it was tested; '' = made here
ALTER TABLE bt_runs ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT '';     -- an optimizer run kept as a favourite (owner 2026-11-25)
-- kind 'optimise' (the optimiser, owner 2026-11-21): strategy = the search (the quant's strategy + the knobs), result = its report
-- the admin's limits for a search (owner 2026-11-24: "lakhs of setups — show how long it takes — give the control to the admin app")
CREATE TABLE IF NOT EXISTS lens_limits (
    id              SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    opt_max_combos  INT NOT NULL DEFAULT 200000,
    opt_max_hours   REAL NOT NULL DEFAULT 12,
    updated_by      TEXT NOT NULL DEFAULT '',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO lens_limits (id) VALUES (1) ON CONFLICT DO NOTHING;
-- machine & speed (owner 2026-11-24: "the admin console manages the cores — the server as now, the laptop 12 cores"): downloads at once,
-- backtests at once (engine workers), cores for one search; `machine` = what the engine's container may use (it reports it)
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS dl_at_once INT NOT NULL DEFAULT 1;
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS engine_workers INT NOT NULL DEFAULT 2;
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS search_cores INT NOT NULL DEFAULT 1;
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS machine JSONB NOT NULL DEFAULT '{}'::jsonb;
-- the most lots one live quant may hold (owner 2026-12-22: "an admin setting, 1,000 by default, I can extend it") — a multiple of the quant's
-- own lots, per live quant (deployment); the deploy / edit checks and live auto-compound read it
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS live_max_lots INT NOT NULL DEFAULT 1000;
-- the admin's one-click choice (owner 2026-11-24: "a toggle — local vs server: the server is free and small, the laptop is for research")
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS profile TEXT NOT NULL DEFAULT 'server';
CREATE TABLE IF NOT EXISTS lot_sizes (
    idx         TEXT PRIMARY KEY,
    lot         INT NOT NULL,
    source      TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE lot_sizes ADD COLUMN IF NOT EXISTS unit DOUBLE PRECISION;   -- Delta: the rupees a point of a lot (a fraction)
INSERT INTO lot_sizes (idx, lot, source) VALUES ('NIFTY', 65, 'Fyers symbol list, 20 Nov 2026'), ('BANKNIFTY', 30, 'Fyers symbol list, 20 Nov 2026'),
    ('SENSEX', 20, 'Fyers symbol list, 20 Nov 2026') ON CONFLICT DO NOTHING;
-- the queue of searches (2027-01-01, app/jobqueue.py): its place (null = its own number) · what it found, in a few numbers for the list
ALTER TABLE bt_runs ADD COLUMN IF NOT EXISTS qpos DOUBLE PRECISION;
ALTER TABLE bt_runs ADD COLUMN IF NOT EXISTS brief JSONB;
"""
WORKERS = max(1, int(os.environ.get("ENGINE_WORKERS", os.cpu_count() or 1)))       # until the admin sets "backtests at once"
POOL_MAX = 16                           # the most backtests at once the admin can choose
VIEW_ROWS = int(os.environ.get("LENS_VIEW_ROWS", "1000"))   # settings in each list of an optimization's output (0: only the ranking's 100)
OPT_SECONDS = int(os.environ.get("OPT_SECONDS", "1800"))     # a search stops after this long and reports what it tested
# memory, measured 2026-11-25 on six years of BANKNIFTY / NIFTY options: a backtest peaks at 0.4 GB; a search at ~0.5 GB + the option
# chains it keeps (1.4 – 1.7 GB) + ~0.25 GB a core (12 cores: 3.9 – 5.4 GB) — planned with room to spare
BT_GB, SEARCH_GB, CORE_GB = 0.5, 0.5, 0.3
SYMBOL_LISTS = {"NSE": f"{fy.SYMBOLS}/NSE_FO.csv", "BSE": f"{fy.SYMBOLS}/BSE_FO.csv"}


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True)


def refresh_lots(c):
    """today's lot size of each index = the lot size of its futures in Fyers' public symbol list (column 4; column 14 = underlying)"""
    found = {}
    for ex, url in SYMBOL_LISTS.items():
        req = urllib.request.Request(url, headers={"User-Agent": fy.UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            for line in r.read().decode("utf-8", "replace").splitlines():
                p = line.split(",")
                if len(p) > 14 and p[13] in fy.INDICES and p[9].endswith("FUT") and p[3].isdigit():
                    found.setdefault(p[13], int(p[3]))
    mcx = {}
    if any(v.get("grp") == "commodity" for v in fy.INDICES.values()):       # a commodity: the rupees a point of a lot (qtyMultiplier)
        try:
            for und_, b in fy.mcx_list().items():
                if und_ in fy.INDICES and b["fut"]:
                    mcx[und_] = int(round(sorted(b["fut"])[0][2]))
        except (OSError, ValueError):
            pass
    for idx, lot in found.items():
        c.execute("INSERT INTO lot_sizes (idx, lot, source, updated_at) VALUES (%s, %s, %s, now()) ON CONFLICT (idx) DO UPDATE SET "
                  "lot = EXCLUDED.lot, source = EXCLUDED.source, updated_at = now()", (idx, lot, f"Fyers symbol list, {date.today():%d %b %Y}"))
    for idx, lot in mcx.items():
        c.execute("INSERT INTO lot_sizes (idx, lot, source, updated_at) VALUES (%s, %s, %s, now()) ON CONFLICT (idx) DO UPDATE SET "
                  "lot = EXCLUDED.lot, source = EXCLUDED.source, updated_at = now()", (idx, lot, f"Fyers MCX list (rupees a point), {date.today():%d %b %Y}"))
    return {**found, **mcx}




def lots_job():
    """the day's lot sizes in their own process (2026-12-25): the lists are several MB, and on a slow line the loop waited minutes for them
    before it started any job. Until they are in, a job uses the stored sizes — as it always did when the download failed"""
    try:
        with connect() as c:
            fy.load_scripts(c)
            print(f"lot sizes: {len(refresh_lots(c))} scripts", flush=True)
    except Exception as e:                                    # noqa: BLE001 — keep the known sizes
        print(f"lot sizes not refreshed: {e}", flush=True)


# ── one job, in a worker process ──
def execute(run_id, kind=""):
    """one job in its own process (round 55: one process a job — in the old shared pool one killed job broke the pool and took every other
    job with it, O622 2026-11-28). A plain backtest offers itself first to the kernel when the memory runs out (it is quick to run again);
    a search keeps the container's default, its helper cores offer themselves before everything (auto._helper_init)"""
    if kind != "optimise":
        oom_adj(700)
    try:
        return _execute(run_id)
    finally:
        try:                                                      # the Inbox (2026-12-15): research finished / failed → its owner
            from .. import inbox
            with connect() as c:
                r = c.execute("SELECT r.id, r.kind, r.status, r.message, r.user_id, r.quant_id, coalesce(q.name, r.name) AS name, "
                              "CASE WHEN r.kind IN ('portfolio', 'compres', 'pfdeep') THEN r.strategy ->> 'portfolio_id' END AS pm "
                              "FROM bt_runs r LEFT JOIN lens_quants q ON q.id = r.quant_id WHERE r.id = %s", (run_id,)).fetchone()
                if r and r["user_id"]:
                    inbox.research_done(c, r)
        except Exception:                                         # noqa: BLE001 — a notice never fails a run
            traceback.print_exc()
        give_back()


def oom_adj(v):
    """this process's place in the kernel's out-of-memory order (higher = killed first; raising needs no rights)"""
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write(str(v))
    except OSError:
        pass


KILLED_MSG = "Started again — the engine ran short of memory while other jobs ran beside it"
FAILED_MSG = ("Stopped: the engine ran out of memory twice while other jobs ran beside it. Please run it again when fewer backtests "
              "or optimizations are running.")


# 2026-12-21 (O2080: helpers killed for memory 22 times, then the search locked up — asleep on a lock, 0 CPU, 14 GB held, "running" for ever):
# a search / backtest whose whole process tree has used NO CPU for STALL_S is stuck — ended, marked failed in plain words (not started again: the
# same could happen again). A working job always uses CPU (its helpers too); day-file builds, which may wait on a folder, are left alone.
STALL_S = float(os.environ.get("LENS_STALL_S", "1200"))
STALL_MSG = ("Stopped: it stopped responding — no work at all for 20 minutes (usually the engine ran out of memory and a helper was killed). "
             "Nothing more could be saved; please start it again")
KIND_OF, _STALL = {}, {}


def _tree_ticks(pid):
    """the CPU ticks of a process and every process under it (from /proc; None when it can not be read)"""
    try:
        kids = {}
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    pp = int(open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[1])
                except (OSError, IndexError, ValueError):
                    continue
                kids.setdefault(pp, []).append(int(p))
        tot, todo, seen = 0, [pid], set()
        while todo:
            q = todo.pop()
            if q in seen:
                continue
            seen.add(q)
            try:
                f = open(f"/proc/{q}/stat").read().rsplit(")", 1)[1].split()
                tot += int(f[11]) + int(f[12])                     # utime + stime
            except (OSError, IndexError, ValueError):
                pass
            todo += kids.get(q, [])
        return tot, seen
    except OSError:
        return None


def stalled(c, running, now=None):
    """stuck jobs (see STALL_S) → failed with STALL_MSG, their processes ended"""
    import signal
    now = now or time.monotonic()
    for rid, p in list(running.items()):
        if not p.is_alive() or KIND_OF.get(rid) == "blocks":
            _STALL.pop(rid, None)
            continue
        got = _tree_ticks(p.pid)
        if got is None:
            continue
        ticks, pids = got
        last = _STALL.get(rid)
        if last is None or ticks != last[0]:
            _STALL[rid] = (ticks, now)
            continue
        if now - last[1] < STALL_S:
            continue
        print(f"job {rid} stuck: no CPU for {round(now - last[1])} s — ended", flush=True)
        c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s AND status = 'running'", (STALL_MSG, rid))
        for q in sorted(pids, reverse=True):
            try:
                os.kill(q, signal.SIGKILL)
            except OSError:
                pass
        _STALL.pop(rid, None)


def reap(c, running, tries):
    """jobs whose process ended: a job the kernel killed (out of memory) still says 'running' — it is started again once, then stopped
    with a plain message, never left 'running' for ever"""
    for rid, p in list(running.items()):
        if p.is_alive():
            continue
        p.join()
        running.pop(rid)
        if p.exitcode == 0:
            continue
        print(f"job {rid} ended abruptly (exit {p.exitcode})", flush=True)
        tries[rid] = tries.get(rid, 0) + 1
        if tries[rid] <= 1:
            c.execute("UPDATE bt_runs SET status = 'queued', progress = 0, started_at = NULL, message = %s WHERE id = %s AND status = 'running'",
                      (KILLED_MSG, rid))
        else:
            c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s AND status = 'running'",
                      (FAILED_MSG, rid))


MIN_FREE = int(float(os.environ.get("LENS_MIN_FREE_GB", "6")) * 1e9)     # the disk margin a day-file build keeps (2026-12-11)


def give_back():
    import ctypes
    import gc
    from .indicators import clear_reuse
    clear_reuse()                                                  # the candles / parts kept for indicator variants (round 55)
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):                              # not glibc: nothing to do
        pass


def _execute(run_id):
    from .. import blocks
    from .market import HISTORY, Market, NoData
    from .metrics import summarize
    from .sim import Cancelled, Paused, Run
    from .strategy import Invalid, normalize
    t0 = time.monotonic()
    with connect() as c:
        fy.load_scripts(c)                                        # the script list (indices + stocks) this job may use
        r = c.execute("SELECT * FROM bt_runs WHERE id = %s", (run_id,)).fetchone()
        try:
            if r["kind"] == "blocks":
                p = r["strategy"]
                out = {}
                c.execute(fy.CORP_SCHEMA)
                import shutil as _sh
                for idx in p.get("indices") or list(fy.INDICES):
                    # 2026-12-11 (the server's disk filled up): (1) a script another build finished after this one was queued is not built
                    # again; (2) the disk keeps a safe margin — under it the build stops in words instead of filling the disk (a full disk
                    # broke both databases); (3) the old copy is kept only while a backtest runs (it may be reading it)
                    cur = (blocks._summary(idx) or (None, None))[0]          # (its summary, its days) — the summary
                    if cur and cur.get("built_at") and not p.get("force"):
                        try:
                            bt = datetime.strptime(cur["built_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=fy.IST)
                            if bt > r["created_at"]:
                                out[idx] = {"skipped": "built by another job after this one was queued"}
                                continue
                        except (ValueError, TypeError):
                            pass
                    free = _sh.disk_usage(blocks.BLOCKS).free
                    need = max(MIN_FREE, 2 * int((cur or {}).get("bytes") or 0))
                    if free < need:
                        msg = (f"Stopped before {idx}: only {free / 1e9:.1f} GB free on the disk (needs {need / 1e9:.1f} GB to build it safely). "
                               "Free space on the server, then build again.")
                        c.execute("UPDATE bt_runs SET status = 'failed', message = %s, result = %s, ended_at = now() WHERE id = %s", (msg, json.dumps(out), run_id))
                        print(msg, flush=True)
                        return
                    busy = c.execute("SELECT 1 FROM bt_runs WHERE status = 'running' AND kind <> 'blocks' LIMIT 1").fetchone()
                    c.execute("UPDATE bt_runs SET message = %s WHERE id = %s", (f"Building {idx}…", run_id))
                    acts = c.execute("SELECT ex_date, ratio, on_ FROM lens_corp_actions WHERE symbol = %s", (idx,)).fetchall()
                    try:
                        out[idx] = blocks.build(idx, int(p.get("width", 25)), log=lambda m: print(m, flush=True), keep_old=bool(busy),
                                                incremental=not p.get("force") and os.environ.get("LENS_INCREMENTAL", "1") != "0",
                                                actions=[{"ex_date": a["ex_date"], "ratio": a["ratio"], "on": a["on_"]} for a in acts])
                        for d_, r in out[idx].get("detected") or []:           # found in the prices: kept, and shown to the admin
                            c.execute("INSERT INTO lens_corp_actions (symbol, ex_date, ratio, source) VALUES (%s, %s, %s, 'detected') ON CONFLICT DO NOTHING",
                                      (idx, d_, r))
                    except ValueError as e:
                        out[idx] = {"error": str(e)}
                c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = 'Finished', ended_at = now(), ms = %s WHERE id = %s",
                          (json.dumps(out), int((time.monotonic() - t0) * 1000), run_id))
                return
            if r["kind"] == "pfmkt":                               # the Premium Finder app (engine/pfmarket.py, owner 2026-12-25)
                pfmkt_job(c, r, t0)
                return
            if r["kind"] == "tpl":                                 # the template maker / the suggestions (owner 2026-12-10)
                tpl_job(c, r, t0)
                return
            if r["kind"] == "optimise":
                optimise_job(c, r, t0)
                return
            if r["kind"] == "pfdeep":                              # the deep portfolio research (engine/pfdeep.py, owner 2026-12-18)
                from . import pfdeep

                def dprog(f, msg):
                    st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status", (round(f, 3), msg, run_id)).fetchone()
                    return st["status"] != "cancelled"
                try:
                    res = pfdeep.run(c, r["strategy"], dprog, user_id=r["user_id"], threads=speed(c)[1])
                except pfdeep.Stop:
                    c.execute("UPDATE bt_runs SET message = 'Stopped', ended_at = now() WHERE id = %s", (run_id,))
                    return
                except ValueError as e:
                    c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", (str(e)[:400], run_id))
                    return
                res["sig"] = r["strategy"].get("sig")
                ms = int((time.monotonic() - t0) * 1000)
                c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s WHERE id = %s AND status = 'running'",
                          (json.dumps(res), res["verdict"][:400], ms, run_id))
                return
            if r["kind"] == "compres":                             # the compound research (engine/pfresearch.py, owner 2026-12-18)
                compres_job(c, r, run_id, t0)
                return
            if r["kind"] == "portfolio":                           # the portfolio manager (engine/pf.py — round 2026-12-17; pm.py's helpers)
                from . import pf

                def pm_progress(f, msg):
                    st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status", (round(f, 3), msg, run_id)).fetchone()
                    return bool(st) and st["status"] != "cancelled"     # a row deleted meanwhile (its portfolio deleted) = stop
                try:
                    res = pf.run(c, r["strategy"], pm_progress, user_id=r["user_id"], threads=speed(c)[1])
                except ValueError as e:
                    c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", (str(e)[:400], run_id))
                    return
                ms = int((time.monotonic() - t0) * 1000)
                c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s "
                          "WHERE id = %s AND status = 'running'", (json.dumps(res), f"{len(res['quants'])} quants analysed in {ms / 1000:.0f} s", ms, run_id))
                return
            s = normalize(r["strategy"])
            lot = lot_of(c, s["index"])
            mk = Market(s["index"], date.fromisoformat(s["from"]), date.fromisoformat(s["to"]), warm=s["warmup"]["days"], history=HISTORY)
            mk.lots = lot_sizes(c)                                # a leg on a pair quant's other script trades that script's lot
            run = Run(s, mk, lot)

            def progress(f):
                st = c.execute("UPDATE bt_runs SET progress = %s WHERE id = %s RETURNING status", (round(f, 3), run_id)).fetchone()
                return st["status"] != "cancelled"

            trades = run.run(progress)
            counted = [t for t in trades if not t["illiquid"]]         # illiquid trades are left out unless the person ticks them in
            res = summarize(counted, mk.days[mk.first:])
            res.update(lot=lot, skipped=run.skipped, illiquid=len(trades) - len(counted), slippage_pct=s["options"]["slippage_pct"],
                       run_days=[d.isoformat() for d in mk.days[mk.first:]],
                       warmup={**s["warmup"], "first_day": mk.days[mk.first].isoformat(), "late": mk.days[mk.first] != mk.wanted})
            ms = int((time.monotonic() - t0) * 1000)
            res["seconds"] = round(ms / 1000, 2)
            c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, trades = %s, message = %s, ended_at = now(), ms = %s "
                      "WHERE id = %s AND status = 'running'",
                      (json.dumps(res), json.dumps(trades), f"{len(trades)} trades in {ms / 1000:.1f} s", ms, run_id))
            kb_learn(c, r["user_id"], "backtest", r["strategy"], res.get("metrics") or {}, note=f"run {run_id}")
        except Cancelled:
            c.execute("UPDATE bt_runs SET message = 'Cancelled', ended_at = now() WHERE id = %s", (run_id,))
        except Paused:                                            # owner 2026-12-05: saved — Resume carries on from it
            ck = c.execute("SELECT tested FROM opt_checkpoints WHERE run_id = %s", (run_id,)).fetchone()
            c.execute("UPDATE bt_runs SET message = %s, ended_at = now() WHERE id = %s AND status = 'paused'",
                      (f"Paused · {inr(ck['tested'])} settings tested — Resume carries on from here" if ck else "Paused", run_id))
        except (Invalid, NoData) as e:
            c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", (str(e)[:400], run_id))
        except Exception as e:                                    # noqa: BLE001
            traceback.print_exc()
            c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", (f"{e.__class__.__name__}: {e}"[:400], run_id))


GM_MARK = b"GMJ1"                                                 # opt_checkpoints.data of a paused genetic mutation (pause, 2026-12-05)
CF_MARK = b"CFJ1"                                                 # … of a paused non-correlated finder (its place: engine/corrfind.py state_path, 2026-12-30)
SM_MARK = b"SMJ1"                                                 # … of a paused genetic optimization


def _grp(idx):
    return (fy.INDICES.get(idx) or {}).get("grp") or "index"


def kb_learn(c, uid, source, s, metrics, note=""):
    """the template agent's knowledge base learns from a finished quant (never fails the run)"""
    try:
        from . import kb
        kb.learn_quant(c, uid, s, metrics, _grp(s.get("index")), source=source, note=note)
    except Exception:                                             # noqa: BLE001
        traceback.print_exc()


def kb_opt(c, uid, job, rep, source, run_id):
    """… and from an optimization: what its pick added / removed / re-levelled, and whether it beat the quant (its unseen days too)"""
    try:
        from . import kb, optimise
        sm = rep.get("summary") or {}
        pick = sm.get("robust") or sm.get("best")
        cur = rep.get("current")
        if not pick or not cur or pick.get("combo") is None:
            return
        base2, knobs = ((rep["auto"]["base"], rep["auto"]["knobs"]) if rep.get("auto") else (job["base"], job.get("knobs") or []))
        after = optimise.apply(base2, knobs, pick["combo"]) if knobs else base2
        po, co = float((pick.get("oos") or {}).get("profit") or 0.0), float((cur.get("oos") or {}).get("profit") or 0.0)
        scale = max(abs(co), float((cur.get("all") or {}).get("max_dd") or 0.0), 1.0)
        imp = 0.6 * math.tanh((po - co) / scale) + (0.4 if pick.get("beats") else 0.0)
        kb.learn_diff(c, uid, job["base"], after, max(-1.0, min(1.0, imp)), _grp(job["base"].get("index")), source=source, note=f"run {run_id}")
    except Exception:                                             # noqa: BLE001
        traceback.print_exc()


def tpl_job(c, r, t0):
    """the template maker (mode make) and "+ Add similar indicators" (mode suggest) — engine/tplmake.py; a made template's unseen months
    teach the knowledge base"""
    from .. import blocks
    from . import kb, tplmake
    p, run_id = r["strategy"], r["id"]

    def log(m):
        c.execute("UPDATE bt_runs SET message = %s WHERE id = %s", (m[:200], run_id))
    try:
        idx = p["index"]
        grp = _grp(idx)
        days = blocks.trading_days(idx)
        if not days:
            raise ValueError(f"No backtest data for {idx}")
        if p.get("mode") == "suggest":
            kind, style = tplmake.kind_style(p["strategy"])
            K = kb.KB(c, r["user_id"], kind, style, grp) if kind != "other" else None
            res = tplmake.suggest(idx, p["strategy"], p.get("side", "entry"), days_avail=days, grp=grp, kb=K, threads=_tpl_threads(), log=log)
        else:
            lot = lot_of(c, idx)
            K = kb.KB(c, r["user_id"], p["kind"], p["style"], grp) if p.get("source") == "agent" else None
            res = tplmake.make(idx, p["kind"], p["style"], days_avail=days, lot=lot, grp=grp, source=p.get("source", "default"), kb=K,
                               avoid_days=p.get("avoid_days"), threads=_tpl_threads(), log=log, tf_same=p.get("tf_same"))
            if K is not None:
                res["profile"]["evidence"] = K.evidence
            for o in res["templates"]:                            # each template judged on its UNSEEN months teaches the agent
                un = o["backtest"]["unseen"]
                if un["trades"] >= 3:
                    kb.learn_quant(c, r["user_id"], o["strategy"], un, grp, source="template", weight=kb.W_TEMPLATE, note=f"run {run_id}")
        ms = int((time.monotonic() - t0) * 1000)
        n = len(res.get("templates") or res.get("blocks") or [])
        c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s WHERE id = %s",
                  (json.dumps(res, default=str), f"{n} {'templates' if p.get('mode') != 'suggest' else 'suggestions'} in {ms / 1000:.1f} s", ms, run_id))
    except ValueError as e:
        c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", (str(e)[:400], run_id))


def _tpl_threads():
    try:
        return max(1, min(8, int(machine().get("safe", {}).get("search_cores") or 1)))
    except Exception:                                             # noqa: BLE001
        return 2


def pfmkt_job(c, r, t0):
    """the Premium Finder app: mode "all" = every script with options, automatic premiums, each (weekly / monthly × CE / PE) into pf_best;
    mode "one" = the person's own search (a script, CE / PE / both, from · to · step, lots) → the run's result"""
    from .. import blocks
    from . import pfmarket
    from .market import Market, NoData
    p, run_id = r["strategy"], r["id"]
    lots = lot_sizes(c)
    sums = blocks.summaries()
    scripts = [p["script"]] if p.get("mode") == "one" else (p.get("scripts") or [k for k, v in sums.items() if v.get("with_options")])
    done, res, t_load, errs = [0], [], 0.0, []

    def say(text):
        st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                       (round(min(0.99, done[0] / max(1, len(scripts))), 4), text, run_id)).fetchone()
        if (st or {}).get("status") == "cancelled":
            raise Cancelled()

    class Cancelled(Exception):
        pass
    try:
        for idx in scripts:
            sm = sums.get(idx) or {}
            if not sm.get("opt_first"):
                done[0] += 1
                continue
            say(f"{idx} · reading its stored days")
            t1 = time.monotonic()
            try:
                mk = Market(idx, date.fromisoformat(sm["opt_first"]), date.fromisoformat(sm["opt_last"]), warm=0, history=0)
            except NoData:
                done[0] += 1
                continue
            t_load += time.monotonic() - t1
            lot = float(lots.get(idx) or 1)
            if mk.N != 375:                                        # MCX: Fyers gives option volume in lots already (Crude oil's
                lot = 1.0                                          # at-the-money call 10 Dec 2026: 133 a minute, 1.8 lakh a day)
            if p.get("mode") == "one":
                rng = {"from": float(p["from"]), "to": float(p["to"]), "step": float(p["step"])} if p.get("from") else None
                cps = ("CE", "PE") if p.get("cp") in (None, "", "both") else (p["cp"],)
                reps = pfmarket.analyse(mk, idx, lot, kinds=p.get("kinds"), cps=cps, rng=rng, ref_lots=float(p.get("lots") or 10),
                                        side=p.get("side") or "buy", progress=say)
                res += reps
            else:
                try:                                               # one script's trouble never stops the others
                    reps = pfmarket.analyse(mk, idx, lot, progress=say)
                except Cancelled:
                    raise
                except Exception as e:                             # noqa: BLE001
                    traceback.print_exc()
                    errs.append(f"{idx}: {e}")
                    reps = []
                for rep in reps:
                    c.execute("INSERT INTO pf_best (idx, kname, cp, summary, report, built_at, run_id, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, now()) "
                              "ON CONFLICT (idx, kname, cp) DO UPDATE SET summary = EXCLUDED.summary, report = EXCLUDED.report, built_at = EXCLUDED.built_at, "
                              "run_id = EXCLUDED.run_id, updated_at = now()",
                              (idx, rep["kname"], rep["cp"], json.dumps(pfmarket.summary_of(rep)), json.dumps(_pf_clean(rep)), mk.built, run_id))
                    res.append({"idx": idx, "kname": rep["kname"], "cp": rep["cp"], "best": rep.get("best")})
            mk = None
            give_back()
            done[0] += 1
    except Cancelled:
        c.execute("UPDATE bt_runs SET message = 'Stopped', ended_at = now() WHERE id = %s", (run_id,))
        return
    ms = int((time.monotonic() - t0) * 1000)
    if p.get("mode") == "one":
        found = [x for x in res if x.get("best") is not None]
        msg = f"{p['script']} · " + " · ".join(f"{x['label']} ₹{x['best']:g}" for x in found) if found else f"{p['script']} · no premium found"
        out = _pf_clean({"pfmkt": res, "script": p["script"], "seconds": round(ms / 1000, 1), "load_s": round(t_load, 1)})
    else:
        msg = f"{len(scripts)} scripts · {len(res)} best premiums in {ms / 1000:.0f} s" + (f" · {len(errs)} could not be worked out" if errs else "")
        out = {"scripts": len(scripts), "found": res, "errors": errs, "seconds": round(ms / 1000, 1)}
    c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s WHERE id = %s AND status = 'running'",
              (json.dumps(out), msg[:400], ms, run_id))


def _pf_clean(o):
    from .premfind import _clean
    return _clean(o)


def premfind_job(c, r, t0):
    """the Premium Finder (engine/premfind.py, owner 2026-12-24): one option leg backtested at each premium, every trade's contract liquidity read"""
    from . import premfind
    from .market import HISTORY, Market
    from .strategy import normalize
    job, run_id = r["strategy"], r["id"]
    s = normalize(job["base"])
    lot = lot_of(c, s["index"])
    lots, (ci, li) = lot_sizes(c), job["premfind"]["leg"]
    held = {"key": None, "mk": None}

    def market_for(st):                                                   # one expiry's dates (the deep search: each expiry its own) → its Market
        s2 = normalize(premfind.set_dates(job["base"], st, ci, li))
        key = (s2["index"], s2["from"], s2["to"], s2["warmup"]["days"])
        if held["key"] == key:
            return held["mk"]
        if held["mk"] is not None:
            held["mk"].keep(0)
            held["mk"] = None
            give_back()
        mk = Market(s2["index"], date.fromisoformat(s2["from"]), date.fromisoformat(s2["to"]), warm=s2["warmup"]["days"], history=HISTORY)
        mk.lots = lots
        mk.keep(int(machine()["safe"]["keep_gb"] * 1e9))                   # every premium reads the same days' chains: kept once when they fit
        held.update(key=key, mk=mk)
        return mk

    def progress(done, total, text):
        st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                       (round(done / max(1, total), 4), f"{text} · {done} of {total} premiums tested", run_id)).fetchone()
        return (st or {}).get("status") != "cancelled"
    try:
        res = premfind.run(job, market_for, lot, progress)
    finally:
        if held["mk"] is not None:
            held["mk"].keep(0)
    if res is None:
        c.execute("UPDATE bt_runs SET message = 'Stopped', ended_at = now() WHERE id = %s", (run_id,))
        return
    ms = int((time.monotonic() - t0) * 1000)
    res["summary"]["seconds"] = round(ms / 1000, 1)
    pf = res["premfind"]
    nset = len(pf.get("sets") or [1])
    what = f"{len(pf['rows'])} premiums{f' × {nset} expiries' if nset > 1 else ''} tested in {ms / 1000:.0f} s"
    msg = f"{what} · best ₹{pf['best']['premium']:g}{(' · ' + pf['best']['label'].lower()) if nset > 1 else ''}" if pf.get("best") else what
    c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s WHERE id = %s AND status = 'running'",
              (json.dumps(res), msg, ms, run_id))


def optimise_job(c, r, t0):
    from .market import HISTORY, Market
    from . import optimise
    from .sim import Paused
    from .strategy import normalize
    job, run_id = r["strategy"], r["id"]
    if job.get("method") == "premfind":                          # the Premium Finder (2026-12-24)
        return premfind_job(c, r, t0)
    if job.get("method") == "agent":                              # the LENS Agent: templates → mutation / optimization steps (engine/agent.py)
        return agent_job(c, r, t0)
    try:                                                          # the genetic mutation tries the template agent's best-known genes first
        from . import kb, tplmake
        kd, st = tplmake.kind_style(job["base"])
        kb.CURRENT = kb.KB(c, r["user_id"], kd, st, _grp(job["base"].get("index"))) if kd != "other" else None
    except Exception:                                             # noqa: BLE001 — only a prior
        traceback.print_exc()
    s = normalize(job["base"])
    lot = lot_of(c, s["index"])
    gm = job.get("method") == "genmut"                             # the genetic mutation optimizer (engine/genmut.py, owner 2026-11-29)
    cf = job.get("method") == "corrfind"                           # the non-correlated finder: mutation + optimization in stages (engine/corrfind.py, 2026-12-13)
    sb = job.get("method") == "steps"                              # step by step with both engines (engine/steps.py, 2026-12-26)
    ar = job.get("method") == "adjres"                             # the Adjustment Research (engine/adjres.py, 2026-12-15): ready-made adjustments' numbers
    smart = job.get("method") == "smartauto" or gm or cf or ar or sb     # the genetic optimization (engine/auto.py, round 55) — the same plumbing
    if smart:
        from . import adjres, auto, corrfind, genmut, steps
    warm = ((adjres.warm_need(job["base"], job.get("adj_mode")) if ar else max(genmut.warm_need(job["base"]), auto.warm_need(job["base"])) if cf or sb
             else genmut.warm_need(job["base"]) if gm else auto.warm_need(job["base"]))
            if smart else optimise.max_warm(job["base"], job["knobs"]))
    mk = Market(s["index"], date.fromisoformat(s["from"]), date.fromisoformat(s["to"]), warm=warm, history=HISTORY)
    mk.lots = lot_sizes(c)
    last, began, prefix = [0.0], time.monotonic(), [""]
    job["_run_id"] = run_id                                       # (names a grid's results file in the work folder: pause / resume)
    job["_views"] = VIEW_ROWS                                     # the output's lists of up to 1,000 settings (engine/views.py)
    if cf:                                                        # (its page shows every number at the slippage of the quant's own page too)
        q1 = c.execute("SELECT strategy FROM lens_quants WHERE id = %s", (r["quant_id"],)).fetchone()
        job["_own_slip"] = float(((q1 or {}).get("strategy") or {}).get("options", {}).get("slippage_pct") or 0) if q1 else None

    def told(st):
        """the run's status → what the engine does: stopped (False) · paused (owner 2026-12-05: "pause", it saves and ends) · go on (True)"""
        s_ = st["status"] if st else "cancelled"
        return False if s_ == "cancelled" else "pause" if s_ == "paused" else True

    def say(text, done=0, planned=0):                              # the smart optimizer's step, shown before the settings tested
        t = text.rstrip(" ·")
        prefix[0] = t + " · "
        if planned:                                                # with the count so far (never 100 % while it is still working)
            planned = max(planned, done)                           # quick tests come on top of the budget's grids
            st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                           (round(min(0.99, done / planned), 4), f"{t} · {done:,} of {planned:,} settings tested", run_id)).fetchone()
        else:
            st = c.execute("UPDATE bt_runs SET message = %s WHERE id = %s RETURNING status", (t, run_id)).fetchone()
        return told(st)

    def progress(done, planned):
        if smart and planned:                                      # the smart optimizer: out of its budget, no time guess (it may stop early)
            planned = max(planned, done)
            if time.monotonic() - last[0] < 2:
                return True
            last[0] = time.monotonic()
            st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                           (round(min(0.99, done / planned), 4), f"{prefix[0]}{done:,} of {planned:,} settings tested", run_id)).fetchone()
            return told(st)
        if not planned:                                            # every setting tested (optimise.run): the report is being prepared
            st = c.execute("UPDATE bt_runs SET progress = 1, message = %s WHERE id = %s RETURNING status",
                           (f"{prefix[0]}{done:,} settings tested — preparing the report", run_id)).fetchone()
            return told(st)
        if time.monotonic() - last[0] < 2 and done < planned:
            return True
        last[0] = time.monotonic()
        per = (time.monotonic() - began) / max(1, done)
        left = int(per * max(0, planned - done) / 60)
        eta = f" · about {left // 60} h {left % 60} min left" if left >= 60 else f" · about {max(1, left)} min left"
        st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                       (round(min(1.0, done / max(1, planned)), 4), f"{prefix[0]}{done:,} of {planned:,} settings tested{eta}", run_id)).fetchone()
        return told(st)

    # carry on from the settings it tested before it stopped, failed or the engine restarted (owner 2026-11-26: "give the restart button to
    # start from where it stopped")
    ck = c.execute("SELECT data, tested, elapsed FROM opt_checkpoints WHERE run_id = %s", (run_id,)).fetchone()
    resume, sweep_resume, spent, gm_resume, cf_resume = None, None, 0.0, False, False
    if ck and bytes(ck["data"][:4]) == GM_MARK:                    # a paused genetic mutation: its journal is in the work folder
        gm_resume = gm and os.path.exists(genmut.journal_path(run_id))
        spent = float(ck["elapsed"])
    elif ck and bytes(ck["data"][:4]) == CF_MARK:                  # a paused finder: every finished step's result is in the work folder
        cf_resume = cf and os.path.exists(corrfind.state_path(run_id))
        spent = float(ck["elapsed"])
    elif ck and bytes(ck["data"][:4]) == SM_MARK:                  # a paused genetic optimization: its journal is in the work folder
        if smart and not gm and os.path.exists(auto.journal_path(run_id)):
            job["_sm_resume"] = True
            gm_resume = True                                       # (counted as carried on)
        spent = float(ck["elapsed"])
    elif ck:
        try:
            resume, sweep_resume = optimise.unpack_ck(ck["data"])     # (a grid on the sweep: its states + results file — pause, 2026-12-05)
            spent = float(ck["elapsed"])
        except (ValueError, KeyError, OSError) as e:
            print(f"run {run_id}: the saved progress could not be read ({e}) — starting again", flush=True)
    carried = ck["tested"] if ck and (resume or sweep_resume is not None or gm_resume or cf_resume) else 0
    if gm_resume:
        job["_gm_resume"] = True

    def save(done, secs, tested=None):
        """the progress kept: a dict of settings → rows (packed here), or bytes already packed (the sweep's states, with their count)"""
        data = done if isinstance(done, (bytes, bytearray)) else optimise.pack_done(done)
        c.execute("INSERT INTO opt_checkpoints (run_id, data, tested, elapsed) VALUES (%s, %s, %s, %s) ON CONFLICT (run_id) DO UPDATE SET "
                  "data = EXCLUDED.data, tested = EXCLUDED.tested, elapsed = EXCLUDED.elapsed, updated_at = now()",
                  (run_id, data, tested if tested is not None else len(done), secs))
    cores = speed(c)[1]                                            # cores for this search (the admin's setting, within the safe limit)
    keep = int(machine()["safe"]["keep_gb"] * 1e9)                 # the option chains it holds in memory
    c.execute("UPDATE bt_runs SET message = 'Loading the option data once — then every setting reads it from memory' WHERE id = %s", (run_id,))
    if smart:
        try:
            res = (adjres if ar else corrfind if cf else steps if sb else genmut if gm else auto).run(job, mk, lot, progress, int(job.get("seconds") or OPT_SECONDS), cores=cores, keep=keep, say=say)
        except Paused as e:                                       # paused: its journal is in the work folder
            if gm and os.path.exists(genmut.journal_path(run_id)):
                save(GM_MARK, spent + time.monotonic() - t0, tested=int(e.args[0]) if e.args and e.args[0] else 0)
            elif cf and os.path.exists(corrfind.state_path(run_id)):
                save(CF_MARK, spent + time.monotonic() - t0, tested=int(e.args[0]) if e.args and e.args[0] else 0)
            elif not gm and not cf and not ar and not sb and os.path.exists(auto.journal_path(run_id)):
                save(SM_MARK, spent + time.monotonic() - t0, tested=int(e.args[0]) if e.args and e.args[0] else 0)
            raise
        resume = None
        if job.get("second"):                                      # (2026-12-16) the second script: what the final quant reads of it
            res["second"] = auto.second_report(job["second"], (res.get("auto") or {}).get("base"), job.get("base"))
    else:
        res = optimise.run(job, mk, lot, progress, int(job.get("seconds") or OPT_SECONDS), cores=cores, keep=keep, resume=resume, save=save, spent=spent,
                           sweep_resume=sweep_resume)
    res["summary"]["cores"] = cores
    lists = res.pop("_views", None)                                # (kept beside the result: opt_views)
    try:                                                          # the comparison at the slippage of the quant's own page too (engine/plain.py, 2026-12-26)
        from . import plain
        q0 = c.execute("SELECT strategy FROM lens_quants WHERE id = %s", (r["quant_id"],)).fetchone()
        if q0:
            res["plain"] = plain.attach(job, res, mk, lot, plain._of(q0["strategy"]))
        if q0 and lists:
            from . import views
            c.execute("UPDATE bt_runs SET message = 'Preparing the lists of settings' WHERE id = %s AND status = 'running'", (run_id,))
            views.add_own(job, res, lists, mk, lot, plain._of(q0["strategy"]), cores=cores, keep=keep)
    except Exception:                                             # noqa: BLE001 — the result itself is never lost for it
        traceback.print_exc()
    if lists:
        try:
            from . import views
            c.execute("DELETE FROM opt_views WHERE run_id = %s", (run_id,))
            for k, v in lists.items():
                if v["rows"]:
                    c.execute("INSERT INTO opt_views (run_id, view, n, total, data) VALUES (%s, %s, %s, %s, %s)", (run_id, k, len(v["rows"]), v["total"], views.pack(v, view=k)))
            res["views"] = [{"k": k, "n": len(v["rows"]), "total": v["total"]} for k, v in lists.items()]
        except Exception:                                         # noqa: BLE001 — the page then shows the ranking's first 100, as before
            traceback.print_exc()
    for st in (res.get("steps") or {}).get("stages") or []:
        st.pop("_q", None)
    sm = res["summary"]
    ms = int((time.monotonic() - t0) * 1000)
    secs = round(ms / 1000)
    took = f"{secs // 60} min {secs % 60} s" if secs >= 60 else f"{secs} s"
    c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s WHERE id = %s AND status = 'running'",
              (json.dumps(res), f"{inr(sm.get('tested_all') or sm['tested'])} settings tested in {took}" + (" by the adjustment research" if ar else " by the non-correlated finder" if cf else " step by step" if sb else " by the genetic mutation" if gm else " by the genetic optimization" if smart else "")
               + (f" (carried on from {inr(carried)})" if carried else ""), ms, run_id))
    c.execute("DELETE FROM opt_checkpoints WHERE run_id = %s", (run_id,))
    if not cf and not ar and not sb:
        kb_opt(c, r["user_id"], job, res, "genmut" if gm else "genetic" if smart else "manual", run_id)


def agent_job(c, r, t0):
    """the LENS Agent (owner 2026-12-13: "the deep genetic research mode … I only give the script, from / to, number of trades, intraday / HF /
    swing, what matters … stepping, not a single process"): the template maker builds the starting quants on the chosen period, engine/agent.py
    walks the genetic mutation and the genetic optimization in steps, and the best quant found is saved (folder "LENS Agent") and backtested."""
    from .. import blocks
    from . import agent, auto, genmut, kb, tpl as TP, tplmake
    from .market import HISTORY, Market
    from .strategy import Invalid, normalize
    job, run_id, uid = r["strategy"], r["id"], r["user_id"]
    idx, kind, style = job["index"], job["kind"], job["style"]
    grp = _grp(idx)

    def msg(m):
        st = c.execute("UPDATE bt_runs SET message = %s WHERE id = %s RETURNING status", (m[:200], run_id)).fetchone()
        return (st or {}).get("status") != "cancelled"
    days = [d for d in blocks.trading_days(idx) if job["from"] <= str(d) <= job["to"]]
    if len(days) < 120:
        raise Invalid("Choose a longer period — the LENS Agent needs at least about 6 months of stored data")
    lot = lot_of(c, idx)
    d0, d1 = date.fromisoformat(str(days[0])), date.fromisoformat(str(days[-1]))
    months = max(4.0, (d1 - d0).days / 30.44)
    unseen = min(float(TP.STYLES[style]["unseen"]), max(1.0, months * 0.25))
    K = kb.KB(c, uid, kind, style, grp)
    kb.CURRENT = K
    msg("Step 0 · building the starting quants from the templates")
    made = tplmake.make(idx, kind, style, days_avail=[str(d) for d in days], lot=lot, grp=grp, source="agent", kb=K, d_to=str(d1),
                        threads=_tpl_threads(), log=lambda m: msg(f"Step 0 · templates · {m}"), months=months, unseen=unseen, lines=job.get("lines"))
    if not msg(f"Step 0 · {len(made['templates'])} starting quants made"):
        from .sim import Cancelled
        raise Cancelled()
    starts, tpls = [], list(made["templates"])
    n_t = int(job.get("max_trades") or 0)
    if n_t:                                                       # "around N trades": the templates inside the band first, then the nearest
        def _tr(o):
            a = o["backtest"].get("all") or {}
            return a.get("trades") if a.get("trades") is not None else sum((o["backtest"].get(x) or {}).get("trades", 0) for x in ("ranked", "val", "unseen"))
        tpls.sort(key=lambda o: (not agent.in_band(_tr(o), n_t), abs(_tr(o) - n_t) / n_t))   # (stable: the score order inside each)
    for k, o in enumerate(tpls[:agent.MAX_STARTS]):
        q = o["strategy"]
        q["from"], q["to"] = job["from"], job["to"]
        q.setdefault("options", {})["slippage_pct"] = agent.slip_of(kind)   # judged after slippage (owner 2026-12-13)
        starts.append({"strategy": q, "name": f"Template #{k + 1}", "unseen": o["backtest"]["unseen"], "all": o["backtest"].get("all")})
    if not starts:
        raise Invalid("No starting template could be built for this script, kind and style in this period")
    give_back()
    warm = max(max(genmut.warm_need(x["strategy"]), auto.warm_need(x["strategy"])) for x in starts)
    s0 = normalize(copy.deepcopy(starts[0]["strategy"]))
    mk = Market(s0["index"], date.fromisoformat(job["from"]), date.fromisoformat(job["to"]), warm=warm, history=HISTORY)
    mk.lots = lot_sizes(c)
    last, prefix = [0.0], [""]
    job["_run_id"] = run_id

    def say(text, done=0, planned=0):
        t = text.rstrip(" ·")
        prefix[0] = t + " · "
        if planned:
            planned = max(planned, done)
            st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                           (round(min(0.99, done / planned), 4), f"{t} · {done:,} of {planned:,} settings tested", run_id)).fetchone()
        else:
            st = c.execute("UPDATE bt_runs SET message = %s WHERE id = %s RETURNING status", (t, run_id)).fetchone()
        return (st or {}).get("status", "cancelled") != "cancelled"

    def progress(done, planned):
        if not planned or time.monotonic() - last[0] < 2:
            return True
        last[0] = time.monotonic()
        planned = max(planned, done)
        st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status",
                       (round(min(0.99, done / planned), 4), f"{prefix[0]}{done:,} of {planned:,} settings tested", run_id)).fetchone()
        return (st or {}).get("status", "cancelled") != "cancelled"
    cores = speed(c)[1]
    keep = int(machine()["safe"]["keep_gb"] * 1e9)
    msg("Loading the option data once — then every step reads it from memory")
    res = agent.run(job, mk, lot, starts, progress, int(job.get("seconds") or OPT_SECONDS), cores=cores, keep=keep, say=say)
    ag = res["agent"]
    ag["templates"] = [{"name": x["name"], "unseen": x["unseen"], "all": x["all"]} for x in starts]
    ag["profile"] = {k: made["profile"].get(k) for k in ("split", "expiry", "premium", "seconds")}
    ag["slippage_pct"] = agent.slip_of(kind)
    if job.get("second"):                                          # (2026-12-16) the second script: what the agent's quant reads of it
        res["second"] = auto.second_report(job["second"], ag.get("strategy") or (res.get("auto") or {}).get("base"))
    res["summary"]["cores"] = cores
    # the best quant found → the person's quants (folder "LENS Agent"), backtested
    qid = None
    if c.execute("SELECT count(*) AS n FROM lens_quants WHERE user_id = %s", (uid,)).fetchone()["n"] < 500:
        fid = c.execute("INSERT INTO lens_folders (user_id, name) VALUES (%s, 'LENS Agent') ON CONFLICT (user_id, name) DO UPDATE SET name = EXCLUDED.name "
                        "RETURNING id", (uid,)).fetchone()["id"]
        name = f"LENS Agent · {idx} {agent.KIND.get(kind, kind)} {agent.STYLE.get(style, style)}"[:80]
        from . import volsrc
        qs = volsrc.fix(ag["strategy"])[0]                         # (volume read on the future, never the index — 2026-12-31)
        normalize(copy.deepcopy(qs))
        qid = c.execute("INSERT INTO lens_quants (user_id, folder_id, name, strategy) VALUES (%s, %s, %s, %s) RETURNING id",
                        (uid, fid, name, json.dumps(qs))).fetchone()["id"]
        brid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('backtest', %s, %s, %s, %s) RETURNING id",
                         (name, json.dumps(qs), uid, qid)).fetchone()["id"]
        c.execute("UPDATE lens_quants SET last_run_id = %s WHERE id = %s", (brid, qid))
        ag["quant_id"], ag["quant_name"] = qid, name
    ms = int((time.monotonic() - t0) * 1000)
    secs = round(ms / 1000)
    took = f"{secs // 3600} h {secs % 3600 // 60} min" if secs >= 3600 else f"{secs // 60} min {secs % 60} s" if secs >= 60 else f"{secs} s"
    # (the report page reads the last kept step's quant as the job's "base", like any genetic search)
    c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, quant_id = COALESCE(%s, quant_id), message = %s, ended_at = now(), ms = %s, "
              "strategy = strategy || %s::jsonb WHERE id = %s AND status = 'running'",
              (json.dumps(res), qid, f"{inr(ag['used'])} settings tested in {took} by the LENS Agent · {len(ag['stages'])} steps", ms,
               json.dumps({"base": res["auto"]["base"]}), run_id))
    give_back()


def inr(n):
    """a whole number in Indian grouping: 100352 → 1,00,352"""
    s = str(int(n))
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([g for g in [head, *groups] if g] + [tail])


def lot_sizes(c):
    """today's lot size of every script"""
    return {r["idx"]: r["lot"] if r["unit"] is None else r["unit"] for r in c.execute("SELECT idx, lot, unit FROM lot_sizes").fetchall()}


def lot_of(c, idx):
    """one script's lot: the shares of a lot — on MCX and Delta the rupees a point of a lot (Delta's are fractions: unit)"""
    r = c.execute("SELECT lot, unit FROM lot_sizes WHERE idx = %s", (idx,)).fetchone()
    return r["lot"] if r["unit"] is None else float(r["unit"])


@functools.cache
def machine():
    """what this container may use: CPU cores (its docker limit, else the computer's) and memory — and the most it can safely run"""
    cores, mem = float(os.cpu_count() or 1), None
    try:
        q, per = open("/sys/fs/cgroup/cpu.max").read().split()
        if q != "max":
            cores = min(cores, int(q) / int(per))
    except (OSError, ValueError):
        pass
    try:
        v = open("/sys/fs/cgroup/memory.max").read().strip()
        mem = None if v == "max" else int(v)
    except (OSError, ValueError):
        pass
    if mem is None:
        try:
            mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        except (OSError, ValueError):
            pass
    h, why = host_info()
    m = {"cores": round(cores, 1), "computer_cores": os.cpu_count(), "mem_gb": round(mem / 1e9, 1) if mem else None, "host": h, "host_why": why,
         **cpu_name()}
    return {**m, "safe": safe(m)}


# ARM parts (Oracle's Ampere servers and others) by /proc/cpuinfo's "CPU part"
_ARM_PARTS = {"0xd0c": "Neoverse N1 (Ampere Altra)", "0xd40": "Neoverse V1", "0xd49": "Neoverse N2", "0xd4f": "Neoverse V2", "0xac3": "AmpereOne",
              "0xd08": "Cortex-A72", "0xd0b": "Cortex-A76", "0xd41": "Cortex-A78"}


def cpu_name():
    """which processor this is (owner 2026-11-28: "in the admin identify the cores"): its name and kind (x86 / ARM)"""
    import platform
    arch, name = platform.machine(), None
    try:
        info = open("/proc/cpuinfo").read()
        for line in info.splitlines():
            k, _, v = line.partition(":")
            k, v = k.strip(), v.strip()
            if k in ("model name", "Model") and v:
                name = v
                break
            if k == "CPU part" and v:
                name = _ARM_PARTS.get(v.lower(), f"ARM (part {v})")
                break
    except OSError:
        pass
    return {"cpu": name or arch, "arch": {"x86_64": "x86", "aarch64": "ARM", "arm64": "ARM"}.get(arch, arch)}


def host_info():
    """which machine this is — found by itself (owner 2026-11-29: "Lens must understand the CPU, cores and RAM, adapt itself and change the
    type to server or local in the admin"): Docker Desktop (the owner's Windows laptop: a WSL2 / LinuxKit kernel) = local; any other Linux
    (the Oracle server) = the server. LENS_HOST = local / server forces it (tests); auto (the default) detects. A laptop's lens/.env copied to
    the server can no longer make the free server run the laptop's settings."""
    want = os.environ.get("LENS_HOST", "auto").strip().lower()
    try:
        kernel = open("/proc/version").read().lower()
    except OSError:
        kernel = ""
    desktop = "microsoft" in kernel or "wsl" in kernel or "linuxkit" in kernel
    if want in ("local", "server") and os.environ.get("LENS_HOST_FORCE") == "1":
        return want, f"set by LENS_HOST={want}"
    if desktop:
        return "local", "Docker Desktop on this computer (a laptop / PC)"
    return "server", "a Linux server"


def host():
    return host_info()[0]


# the Server preset (Hyperplane admin → Lens admin → Machine & speed): on the server it is also the ceiling. Round 57 (owner 2026-11-28:
# "today the free server works on one core … if I increase the server limit, it should scale"): its cores and backtests follow what the
# engine's Docker share can safely take (ENGINE_CPUS / ENGINE_MEM in lens/.env — one core on the free server), and its combinations grow
# with those cores (the Rust sweep tests ~1,500 – 2,000 settings a second on one server core: 2 lakh ≈ 2 – 3 minutes)
SERVER = {"dl_at_once": 1, "engine_workers": 2, "search_cores": 1, "opt_max_combos": 20000, "opt_max_hours": 4.0}
SERVER_COMBOS_PER_CORE = 2_00_000


def server_limits(m):
    """the Server settings of this engine (m = machine(), or the one the engine stored): the most it may run on the server"""
    s = (m or {}).get("safe") or {}
    cores = max(1, int(s.get("search_cores") or 1))
    return {"dl_at_once": 1, "engine_workers": max(1, min(SERVER["engine_workers"], int(s.get("workers") or 1))), "search_cores": cores,
            "opt_max_combos": min(10_000_000, SERVER_COMBOS_PER_CORE * cores), "opt_max_hours": SERVER["opt_max_hours"]}


LOCAL = {"dl_at_once": 8, "opt_max_combos": 10_000_000, "opt_max_hours": 12.0}


def local_limits(m):
    """the Local settings of this engine: the laptop at full power — every number what this machine can safely take (Hyperplane fyerslab.jsx
    PROFILES.local does the same)"""
    s = (m or {}).get("safe") or {}
    return {"dl_at_once": LOCAL["dl_at_once"], "engine_workers": max(1, int(s.get("workers") or 1)), "search_cores": max(1, int(s.get("search_cores") or 1)),
            "opt_max_combos": LOCAL["opt_max_combos"], "opt_max_hours": LOCAL["opt_max_hours"]}


def auto_preset(c, m):
    """at engine start: the preset of the machine found (round 59). The server: the Server settings (a Local choice, or any number above them,
    is put back). The laptop: a saved Server / Local profile follows this machine's Local numbers (more cores or memory given to Docker →
    used). A Custom choice is kept (the engine still runs at most the safe numbers; on the server at most the Server ones)."""
    r = c.execute("SELECT profile, dl_at_once, engine_workers, search_cores, opt_max_combos, opt_max_hours FROM lens_limits WHERE id = 1").fetchone()
    if not r:
        return None
    if m["host"] == "server":
        want, prof = server_limits(m), "server"
        if r["profile"] != "local" and all(r[k] <= v for k, v in want.items()) and (r["profile"] == "custom" or all(r[k] == v for k, v in want.items())):
            return None
    else:
        if r["profile"] == "custom":
            return None
        want, prof = local_limits(m), "local"
        if r["profile"] == "local" and all(r[k] == v for k, v in want.items()):
            return None
    c.execute(f"UPDATE lens_limits SET {', '.join(f'{k} = %s' for k in want)}, profile = %s, updated_by = %s, updated_at = now() WHERE id = 1",
              (*want.values(), prof, f"Lens engine — found {m['host_why']}: {m['cores']:g} cores · {m['mem_gb']} GB"))
    return prof


def server_preset(c, m):
    """(kept for older callers) the server's part of auto_preset"""
    return m["host"] == "server" and auto_preset(c, m) == "server"


def safe(m):
    """the most backtests at once and cores for a search this container can take without running out (owner 2026-11-25: "on the laptop
    the full power; on the server — Oracle's free 2 OCPU — never hit its peak"). Three quarters of its memory are planned: one search
    (a quarter of the memory for its option chains, its cores within the CPU limit) and the other backtests beside it"""
    mem = m["mem_gb"] or 1.5
    use, keep = 0.75 * mem, 0.25 * mem
    cores = max(1, min(int(m["cores"]), int((use - keep - SEARCH_GB - BT_GB) / CORE_GB)))
    search = keep + SEARCH_GB + cores * CORE_GB
    return {"workers": max(1, min(POOL_MAX, int((use - search) / BT_GB) + 1)), "search_cores": cores, "keep_gb": round(keep, 2)}


def compres_job(c, r, run_id, t0):
    """the compound research on the book of one portfolio analysis (the job names it; the analysis row stays, so the research can always be
    shown next to the P&L it was made on)"""
    from . import pfcomp, pfresearch
    job = r["strategy"]
    an = c.execute("SELECT result FROM bt_runs WHERE id = %s AND user_id = %s", (job["analysis"], r["user_id"])).fetchone()
    res = (an or {}).get("result") or {}
    if res.get("version") != 2 or not res.get("compound"):
        c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", ("Analyse the portfolio again first", run_id))
        return
    b = pfcomp.book_of(res)

    def prog(f, msg):
        st = c.execute("UPDATE bt_runs SET progress = %s, message = %s WHERE id = %s RETURNING status", (round(f, 3), msg, run_id)).fetchone()
        return st["status"] != "cancelled"
    try:
        rep = pfresearch.research(b["P"], b["lots1"], b["days"], b["C0"], b["L"], b["cap"], b["K"], job.get("aim", "safest"), int(job.get("budget", 100_000)),
                                  threads=speed(c)[1], progress=prog, seed=int(job["fp"][:8], 16) % (2 ** 31), modes=res["compound"].get("modes"),
                                  seed_strategy=job.get("seed_strategy"), kind=job.get("kind", "funded"))
    except pfresearch.Stop:
        c.execute("UPDATE bt_runs SET message = 'Stopped', ended_at = now() WHERE id = %s", (run_id,))
        return
    except pfcomp.Bad as e:
        c.execute("UPDATE bt_runs SET status = 'failed', message = %s, ended_at = now() WHERE id = %s", (str(e)[:400], run_id))
        return
    rep.update(fp=job["fp"], analysis=job["analysis"], portfolio_id=job["portfolio_id"], threads=speed(c)[1])
    ms = int((time.monotonic() - t0) * 1000)
    c.execute("UPDATE bt_runs SET status = 'done', progress = 1, result = %s, message = %s, ended_at = now(), ms = %s WHERE id = %s AND status = 'running'",
              (json.dumps(rep), f"{rep['tested']:,} compound strategies tested in {ms / 1000:.0f} s — {rep['verdict']}"[:400], ms, run_id))


def speed(c):
    """(backtests at once, cores for a search): the admin's numbers, never above what this machine can safely take"""
    s = machine()["safe"]
    r = c.execute("SELECT engine_workers, search_cores FROM lens_limits WHERE id = 1").fetchone()
    w, sc = (r["engine_workers"], r["search_cores"]) if r else (WORKERS, 1)
    return max(1, min(w, s["workers"])), max(1, min(sc, s["search_cores"]))


def mirrors():
    """the engine's fast copies of the index blocks (blocks.mirror): checked every 10 minutes. Safe beside a data build — a copy taken while
    its index is being rebuilt is older than the new build, so it is never read (fast_root) and the next turn copies the new one"""
    from .. import blocks
    while True:
        try:
            for idx in (blocks.FAST_IDX if blocks.FAST else ()):
                blocks.mirror(idx, log=lambda m: print(m, flush=True))
            n = blocks.prune_old()                                # round 59: old copies past KEEP_OLD, on every machine (the server's disk)
            if n:
                print(f"blocks: {n} old copies removed", flush=True)
        except Exception:                                         # noqa: BLE001 — the blocks themselves are always there
            traceback.print_exc()
        time.sleep(600)


def research_paused(now=None):
    """owner 2026-12-11 ("my server must not be affected by the research … what if my live quant runs while a genetic optimization runs"):
    on the server, optimizations (grid, smart, genetic) start only outside the NSE session (09:00 – 15:35 IST, Mon – Fri); a plain backtest
    still runs, at the lowest CPU priority (compose). LENS_RESEARCH_WINDOW=off lifts it; on the laptop it never applies."""
    if os.environ.get("LENS_RESEARCH_WINDOW", "auto") == "off":
        return False
    try:
        if host() != "server" and os.environ.get("LENS_RESEARCH_WINDOW") != "on":
            return False
    except Exception:                                            # noqa: BLE001
        return False
    n = now or datetime.now(fy.IST)
    return n.weekday() < 5 and 9 * 60 <= n.hour * 60 + n.minute < 15 * 60 + 35


def main():
    import threading
    threading.Thread(target=mirrors, daemon=True, name="fast-blocks").start()
    with connect() as c:
        with c.transaction():                                     # (2026-12-15: the same lock as every service's init_db — a deploy
            c.execute("SELECT pg_advisory_xact_lock(727101)")     #  restarts them together and two schema runs deadlocked)
            c.execute(SCHEMA)
        c.execute("UPDATE bt_runs SET status = 'queued', progress = 0 WHERE status = 'running'")
        m = machine()
        c.execute("UPDATE lens_limits SET machine = %s WHERE id = 1", (json.dumps(m),))
        prof = auto_preset(c, m)
        if prof:
            print(f"Machine found: {m['host_why']} ({m['cores']:g} cores, {m['mem_gb']} GB) — the {prof.title()} settings are on", flush=True)
    print(f"Lens engine ready — machine {m}", flush=True)
    lots_day = None
    running, tries = {}, {}
    fork = mp.get_context("fork")
    cleaned = 0.0
    while True:
        try:
            with connect() as c:
                if time.monotonic() - cleaned > 600:              # the work folder: results files of runs that can no longer carry on
                    cleaned = time.monotonic()
                    from . import sweep as SW
                    keep = {r["id"] for r in c.execute("SELECT id FROM bt_runs WHERE kind = 'optimise' AND (status IN ('queued', 'running', 'paused') "
                                                       "OR (status IN ('cancelled', 'failed') AND created_at > now() - interval '3 days'))").fetchall()}
                    n = SW.clean_work(keep)
                    if n:
                        print(f"work folder: {n} old results files removed", flush=True)
                if lots_day != date.today() and datetime.now(fy.IST).hour >= 8:
                    fy.load_scripts(c)
                    if c.execute("SELECT 1 FROM lot_sizes LIMIT 1").fetchone():
                        fork.Process(target=lots_job, daemon=True, name="lots").start()
                    else:                                     # (a new Lens: no sizes at all yet — the jobs need them first)
                        lots_job()
                    lots_day = date.today()
                reap(c, running, tries)
                if time.monotonic() - _STALL.get("_at", (0, 0))[1] >= 30:     # the stuck-job guard, every 30 s
                    _STALL["_at"] = (0, time.monotonic())
                    stalled(c, {k: v for k, v in running.items() if k != "_at"})
                workers, _ = speed(c)                          # backtests at once (the admin's setting, read every turn)
                free = workers - len(running)
                # one search at a time: it takes the search cores and its share of the memory; the others wait (with two workers
                # or more, one always stays free for ordinary backtests)
                opt_at_once = 1
                if research_paused():                          # the server in market hours: optimizations wait until the close
                    opt_at_once = 0
                    c.execute("UPDATE bt_runs SET message = %s WHERE status = 'queued' AND kind = 'optimise' AND message = ''",
                              ("Starts after the market closes (15:35) — in market hours the server keeps its cores for live trading",))
                if free > 0:
                    # the oldest waiting jobs; an optimiser search only while fewer than opt_at_once are running
                    opt_free = opt_at_once - c.execute("SELECT count(*) AS n FROM bt_runs WHERE kind = 'optimise' AND status = 'running'").fetchone()["n"]
                    # (one search at a time: only the first of the queue, in the person's own order — qpos)
                    for r in c.execute("UPDATE bt_runs SET status = 'running', started_at = now(), message = '' WHERE id IN "
                                       "(SELECT id FROM bt_runs WHERE status = 'queued' AND (kind <> 'optimise' OR (%s > 0 AND id = (SELECT id FROM bt_runs "
                                       "WHERE status = 'queued' AND kind = 'optimise' ORDER BY coalesce(qpos, id), id LIMIT 1))) "
                                       "ORDER BY coalesce(qpos, id), id LIMIT %s FOR UPDATE SKIP LOCKED) AND status = 'queued' RETURNING id, kind", (opt_free, free)).fetchall():
                        p = fork.Process(target=execute, args=(r["id"], r["kind"]), name=f"job-{r['id']}")
                        p.start()
                        running[r["id"]] = p
                        KIND_OF[r["id"]] = r["kind"]
        except Exception:                                     # noqa: BLE001
            traceback.print_exc()
        time.sleep(1 if running else 2)


if __name__ == "__main__":
    main()
