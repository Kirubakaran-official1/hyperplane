"""Lens worker (container lens-worker): runs the Fyers Data Lab jobs one at a time — the only process that calls Fyers.

  queued → running → done / failed
  waiting   today's Fyers allowance is used up (continues after midnight IST), or the Fyers sign-in expired (continues once reconnected)
  paused / cancelled  set by the admin; the job stops between two requests and resumes where it stopped (the manifest remembers)
A restart puts a running job back in the queue. Every day after 18:45 IST the index minutes of the day are added (nightly), once the
bulk download has run and the consent is recorded.
"""
import json
import os
import re
import time
import traceback
from datetime import date, datetime, timedelta

from . import delta
from . import dhan as dh
from . import dhanfill
from . import futfill
from . import fyers as fy
from . import lab
from . import upfill
from . import vendors
from .db import init_db, pool

KINDS = {"depth": lab.probe_depth, "coverage": lab.probe_coverage, "speed": lab.probe_speed, "nightly": lab.nightly, "update": lab.update,
         "day_fill": lab.day_fill,
         "bulk": lambda c, f, j: (lab.plan_bulk(c, f, j), lab.run_bulk(c, f, j)), "quality": lambda c, f, j: lab.quality(c, j), "delete": lab.delete_data,
         # Dhan (2026-12-10): its own engine — never needs Fyers to be connected
         "dhan_scan": lambda c, f, j: dhanfill.scan(c, j["params"].get("indices")), "dhan_check": dhanfill.verify, "dhan_fill": dhanfill.fill,
         # the gaps of both — index options (Dhan fills) and futures (Fyers' continuous series fills) — and the futures fill
         "gap_scan": lambda c, f, j: (dhanfill.scan(c), futfill.scan(c)), "fut_fill": futfill.fill,
         # Upstox (2027-01-01): days Fyers could not bring, from contracts still trading — never needs Fyers
         "upstox_check": upfill.check, "upstox_fill": upfill.fill,
         # Delta Exchange (2027-01-01): its public candles — no sign-in, never needs Fyers
         "delta_load": delta.job, "delta_daily": delta.job}
STORES_DATA = ("bulk", "speed", "nightly", "update", "fut_fill", "day_fill")
NO_FYERS = ("quality", "delete", "dhan_scan", "dhan_check", "dhan_fill", "gap_scan", "upstox_check", "upstox_fill", "delta_load", "delta_daily")   # jobs that never call Fyers


def finish(c, jid, status, message="", wait=None):
    c.rollback()
    c.execute("UPDATE fyers_jobs SET status = %s, message = %s, wait_until = %s, ended_at = CASE WHEN %s IN ('done', 'failed') THEN now() END "
              "WHERE id = %s AND status NOT IN ('paused', 'cancelled')", (status, message[:400], wait, status, jid))
    c.commit()


def tomorrow():
    n = datetime.now(fy.IST)
    return datetime.combine(n.date() + timedelta(days=1), datetime.min.time(), fy.IST) + timedelta(minutes=5)


def run_one(c):
    job = c.execute("SELECT * FROM fyers_jobs WHERE status = 'queued' OR (status = 'waiting' AND wait_until <= now()) "
                    "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED").fetchone()
    if not job:
        c.commit()
        return False
    c.execute("UPDATE fyers_jobs SET status = 'running', started_at = COALESCE(started_at, now()), message = '' WHERE id = %s", (job["id"],))
    c.commit()
    s = fy.settings(c)
    try:
        if job["kind"] in STORES_DATA and not s["consent_on"]:
            raise ValueError("Record Fyers' written consent first (Compliance) — storing a copy of Fyers data needs it")
        f = fy.Fyers(c, job["id"])
        if job["kind"] not in NO_FYERS and not f.connected:
            raise fy.NotConnected("Fyers is not connected")
        KINDS[job["kind"]](c, f, job)
        finish(c, job["id"], "done", "Finished")

    except fy.QuotaWait as e:
        why = str(e) if "limit was hit" in str(e) else "Today's Fyers allowance is used up"
        finish(c, job["id"], "waiting", f"{why} — this continues after midnight", tomorrow())
    except upfill.Wait as e:
        finish(c, job["id"], "waiting", f"{e} — tried again in 2 minutes", datetime.now(fy.IST) + timedelta(minutes=2))
    except delta.Offline as e:
        finish(c, job["id"], "waiting", f"{e} — tried again in 2 minutes", datetime.now(fy.IST) + timedelta(minutes=2))
    except upfill.Gone as e:
        finish(c, job["id"], "failed", str(e))
    except fy.NotConnected as e:
        finish(c, job["id"], "waiting", f"{e} — continues once Fyers is connected again", datetime.now(fy.IST) + timedelta(minutes=2))
    except dh.Wait as e:
        finish(c, job["id"], "waiting", f"{e} — this continues by itself", e.until)
    except dh.Offline as e:
        finish(c, job["id"], "waiting", f"{e} — tried again in 2 minutes", datetime.now(fy.IST) + timedelta(minutes=2))
    except dh.Stop as e:
        finish(c, job["id"], "failed", str(e))
    except lab.Stop as e:
        c.rollback()
        c.execute("UPDATE fyers_jobs SET message = %s WHERE id = %s", ("Paused — resume to continue where it stopped" if str(e) == "paused" else "Cancelled",
                                                                       job["id"]))
        c.commit()
    except Exception as e:                                       # noqa: BLE001
        traceback.print_exc()
        finish(c, job["id"], "failed", str(e)[:400] or e.__class__.__name__)
    if job["kind"] in ("bulk", "nightly", "update", "delete", "dhan_fill", "fut_fill", "day_fill", "upstox_fill", "delta_load", "delta_daily"):     # however it ended (done, waiting, paused, failed): what it stored is used
        lab.blocks_sync(c, after=job["kind"])
    return True


def nightly_due(c):
    n = datetime.now(fy.IST)
    if n.hour < 18 or (n.hour == 18 and n.minute < 45) or n.weekday() >= 5:
        return
    s = fy.settings(c)
    if not s["consent_on"] or not fy.token_valid(s) or not s.get("nightly_on", True):
        return
    if c.execute("SELECT 1 FROM fyers_jobs WHERE kind = 'nightly' AND created_at >= date_trunc('day', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE "
                 "'Asia/Kolkata'").fetchone() or not c.execute("SELECT 1 FROM fyers_manifest WHERE kind = 'spot' AND status = 'done' LIMIT 1").fetchone():
        return
    c.execute("INSERT INTO fyers_jobs (kind, by_admin) VALUES ('nightly', 'schedule')")
    c.commit()


_MAP_FAIL = [0.0]


def live_days_due(c):
    """Lens Live (2026-12-11): a running deployment's script missing a trading day before today in the stored data (the service was off, the
    evening update did not run …) → a day_fill job for just those days and scripts, at once — never more than one data job at a time, never
    the same days twice within 20 minutes; needs Fyers signed in and the consent recorded"""
    from .blocks import trading_days
    rows = c.execute("SELECT strategy FROM live_deployments WHERE status IN ('running', 'paused', 'stopping')").fetchall()
    if not rows:
        return
    want = set()
    for r in rows:
        st = r["strategy"] or {}
        want.add(st.get("index"))
        txt = json.dumps(st)
        want |= {m for m in re.findall(r'"script": "([A-Z0-9&-]+)"', txt)}
    want = sorted(x for x in want if x in fy.INDICES and fy.INDICES[x].get("grp") != "delta")      # (Delta's days come from Delta itself: delta.due)
    today = datetime.now(fy.IST).date()
    miss = {}
    for idx in want:
        ds = trading_days(idx)
        last = max((d if isinstance(d, date) else date.fromisoformat(str(d)[:10]) for d in ds), default=None)
        if last is None:
            continue
        for r in c.execute("SELECT d FROM fyers_spot_daily WHERE idx = %s AND d > %s AND d < %s", (idx, last, today)).fetchall():
            miss.setdefault(idx, []).append(r["d"])
    if not miss:
        return
    s = fy.settings(c)
    if not s["consent_on"] or not fy.token_valid(s):
        return
    if c.execute("SELECT 1 FROM fyers_jobs WHERE status IN ('queued', 'running') OR (kind = 'day_fill' AND created_at > now() - interval '20 minutes')").fetchone():
        return
    days = sorted({d for v in miss.values() for d in v})
    c.execute("INSERT INTO fyers_jobs (kind, params, by_admin) VALUES ('day_fill', %s::jsonb, 'Lens Live (a missing day)')",
              (json.dumps({"from": days[0].isoformat(), "to": days[-1].isoformat(), "pick": {"symbols": sorted(miss), "data": ["spot", "futures", "options"]}}),))
    c.commit()
    print(f"Lens Live: loading {', '.join(d.isoformat() for d in days)} for {', '.join(sorted(miss))}", flush=True)


def live_map_due(c):
    """Lens Live: today's instrument map from 08:30 IST (a failed download is tried again 10 minutes later)"""
    from .live import instruments
    if time.time() - _MAP_FAIL[0] < 120:                         # (was 10 minutes: a failed 08:30 download kept the day's map until 09:20)
        return
    try:
        got = instruments.due(c)
        if got:
            print(f"Live instrument map: {got}", flush=True)
    except Exception as e:                                       # noqa: BLE001 — never stops the data jobs
        c.rollback()
        _MAP_FAIL[0] = time.time()
        print(f"Live instrument map failed: {e}", flush=True)


def logins_due(c):
    """the daily sign-ins by themselves (2026-12-10): Fyers' refresh token + PIN after 06:30, Dhan's RenewToken before its token ends —
    each only in Automatic mode; a failure never stops the data jobs. 2026-12-12: each result on Telegram, and Fyers' 15-day sign-in reminded
    2 days before it ends (Fyers' own page has a bot check — that one Connect stays by hand)"""
    from .live import notify
    for f in (fy.auto_refresh, dh.auto_renew):
        try:
            got = f(c)
            if got is not None:
                who = "Fyers" if f is fy.auto_refresh else "Dhan"
                print(f"{f.__module__.split('.')[-1]} sign-in: {'renewed' if got else 'failed'}", flush=True)
                notify.send(f"✓ {who} (data) signed in by itself at {datetime.now(fy.IST):%H:%M}" if got
                            else f"✗ {who} (data) could not sign in by itself — Hyperplane ⚙ Admin → Lens admin → {who} → Connect",
                            key=f"data-signin-{who}-{datetime.now(fy.IST).date()}-{bool(got)}", every=6 * 3600)
        except Exception as e:                                   # noqa: BLE001
            c.rollback()
            print(f"Automatic sign-in error ({f.__name__}): {e}", flush=True)
    try:                                                         # Fyers' 15-day sign-in: a reminder from 2 days before it ends
        s = fy.settings(c)
        left = fy.refresh_left(s)
        if left is not None and left <= 2 and vendors.is_on(s):    # (switched off: no reminders)
            notify.send(f"Fyers' 15-day sign-in ends in {max(0, left):.1f} days — Hyperplane ⚙ Admin → Lens admin → Fyers → Connect once "
                        "(Fyers' own page, about 1 minute). Live data stops without it.", key=f"fyers-15d-{datetime.now(fy.IST).date()}", every=86400)
            notify.inbox("admins", "data", "fyers_15d", f"Fyers' 15-day sign-in ends in {max(0, left):.1f} days", {"text": "Hyperplane ⚙ Admin → "
                         "Lens admin → Fyers login → Connect once (Fyers' own page, about a minute). Live data stops without it."},
                         key=f"fyers-15d-{datetime.now(fy.IST).date()}", sev="warn")
    except Exception as e:                                       # noqa: BLE001
        c.rollback()
        print(f"Fyers reminder: {e}", flush=True)


# 2026-12-12 (owner: "avoid the junk data occupying my storage … the most optimized way"): once a night, rows that only ever grow and are
# never read past a few days go, and the space comes back to the disk. Measured on the laptop: the Fyers call log 111 MB (every request since
# November), the instrument map 168 MB (7 days kept, 2 needed), the optimizer's checkpoints 105 MB of dead space (0 rows).
CALLS_KEEP_DAYS = int(os.environ.get("LENS_CALLS_KEEP_DAYS", "30"))      # the usage page and the load estimate read the last days only
_HOUSE = {"day": None}


def housekeeping_due(c, now=None):
    """03:10 IST, once a day, only while no data job and no backtest / optimization runs"""
    n = now or datetime.now(fy.IST)
    if _HOUSE["day"] == n.date() or not (3 * 60 + 10 <= n.hour * 60 + n.minute < 5 * 60):
        return None
    if c.execute("SELECT 1 FROM fyers_jobs WHERE status = 'running' UNION ALL SELECT 1 FROM bt_runs WHERE status = 'running' LIMIT 1").fetchone():
        return None
    _HOUSE["day"] = n.date()
    return housekeeping(c)


def housekeeping(c):
    out = {}
    out["calls"] = c.execute("DELETE FROM fyers_calls WHERE at < now() - make_interval(days => %s)", (CALLS_KEEP_DAYS,)).rowcount
    c.commit()
    c.autocommit = True                                          # VACUUM runs outside a transaction
    try:
        for t in ("fyers_calls", "opt_checkpoints", "live_instruments", "bt_runs", "fyers_manifest"):
            # FULL gives the freed space back to the disk (a short lock — only at night, with nothing running); the others: plain
            c.execute(f"VACUUM (FULL, ANALYZE) {t}" if t in ("fyers_calls", "opt_checkpoints", "live_instruments") else f"VACUUM (ANALYZE) {t}")
    finally:
        c.autocommit = False
    print(f"housekeeping: {out['calls']} old Fyers call rows removed, tables vacuumed", flush=True)
    return out


def notices_loop():
    """the Inbox and the phones in their OWN thread (2026-12-15: a data job runs inside the main loop for hours — the evening update held
    back the owner's test ring, and would have held back the 08:00 – 09:30 broker reminders): every 3 s new trades / orders → notices,
    the reminders, the day's summaries (inbox.tick), then every new notice to the person's phones (push.from_inbox). Never stops."""
    import threading
    from . import inbox, push

    def run():
        while True:
            try:
                with pool.connection() as c:
                    try:
                        inbox.tick(c)
                    except Exception as e:                       # noqa: BLE001
                        c.rollback()
                        print(f"Inbox: {e}", flush=True)
                    try:
                        push.from_inbox(c)
                    except Exception as e:                       # noqa: BLE001
                        c.rollback()
                        print(f"Phone notifications: {e}", flush=True)
            except Exception as e:                               # noqa: BLE001 — the database away for a moment
                print(f"Notices: {e}", flush=True)
            time.sleep(3)
    threading.Thread(target=run, daemon=True, name="notices").start()


def main():
    init_db()
    notices_loop()
    with pool.connection() as c:
        c.execute("UPDATE fyers_jobs SET status = 'queued' WHERE status = 'running'")
        c.execute("UPDATE fyers_manifest SET status = 'pending' WHERE status = 'running'")
    print(f"Lens worker ready — {datetime.now(fy.IST):%d %b %Y %H:%M} IST", flush=True)
    while True:
        try:
            with pool.connection() as c:
                fy.load_scripts(c)
                nightly_due(c)
                delta.due(c)
                try:
                    if upfill.due(c):
                        c.commit()
                except Exception as e:                           # noqa: BLE001 — never stops the data jobs
                    c.rollback()
                    print(f"Upstox evening check: {e}", flush=True)
                live_map_due(c)
                logins_due(c)
                try:
                    live_days_due(c)
                except Exception as e:                           # noqa: BLE001 — never stops the data jobs
                    c.rollback()
                    print(f"Lens Live missing-day check: {e}", flush=True)
                lab.blocks_sync(c)
                try:
                    housekeeping_due(c)
                except Exception as e:                           # noqa: BLE001 — never stops the data jobs
                    c.rollback()
                    print(f"housekeeping: {e}", flush=True)
                busy = run_one(c)
        except Exception:                                        # noqa: BLE001
            traceback.print_exc()
            busy = False
        time.sleep(1 if busy else 5)


if __name__ == "__main__":
    main()
