"""The queue of searches (owner 2027-01-01: "if something is already running and I add another one, ask: cancel or add to the queue … a sub-app
to monitor the whole queue"). One optimization / mutation / finder / agent runs at a time (engine/runner.py); the others wait as bt_runs rows with
status 'queued' and start by themselves, in the order of `qpos` (null = the run's own number, so a new one goes to the end).

gate()    — main.py asks it right before a search is stored: nothing of this person's is running → go; else 409 {code: "queue", …} and the page
            asks; the same request with ?queue=1 puts it in the queue.
brief     — what a finished search found, in a few numbers kept beside it (its whole result is 2 – 3 MB: too slow to read for a list)."""
import json
from statistics import median

from fastapi import HTTPException

QUEUE_MAX = 25                                                    # searches waiting, per person
POS = "coalesce(qpos, id)"
OPEN_SQL = "status IN ('queued', 'running') AND NOT (kind = 'optimise' AND status = 'queued')"     # (a search in the queue uses nothing yet)
NAMES = {"grid": "Optimization", "smart": "Smart search", "smartauto": "Genetic optimization", "genmut": "Genetic mutation", "steps": "Step by step",
         "corrfind": "Non-correlated finder", "agent": "LENS Agent", "adjres": "Adjustment research", "premfind": "Premium Finder"}
PAUSABLE = ("grid", "smart", "genmut", "smartauto", "corrfind")
COLS = ("r.id, r.quant_id, r.status, r.message, r.progress, r.created_at, r.started_at, r.ended_at, r.ms, r.starred, coalesce(r.qpos, r.id) AS pos, "
        "coalesce(q.name, r.name) AS name, r.strategy ->> 'method' AS method, (r.strategy ->> 'budget')::numeric::bigint AS budget, "
        "coalesce(r.strategy -> 'base' ->> 'index', r.strategy ->> 'index') AS idx, extract(epoch FROM now() - r.started_at)::int AS secs")
FROM = "FROM bt_runs r LEFT JOIN lens_quants q ON q.id = r.quant_id WHERE r.user_id = %s AND r.kind = 'optimise'"


def busy(c, uid, skip=None):
    return c.execute(f"SELECT {COLS} {FROM} AND r.status IN ('queued', 'running') AND r.id <> %s ORDER BY (r.status = 'running') DESC, pos, r.id",
                     (uid, skip or 0)).fetchall()


def gate(c, u, per_user, skip=None):
    """may this search start? → its place in the queue (0 = nothing in front of it). Refuses with 409 {code: "queue"} unless the person chose the queue"""
    c.execute("SELECT pg_advisory_xact_lock(727102, %s)", (int(u["id"]) % 2_000_000_000,))      # (two clicks at once: one of them waits)
    rows = busy(c, u["id"], skip)
    if not rows:
        if c.execute(f"SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND {OPEN_SQL}", (u["id"],)).fetchone()["n"] >= per_user:
            raise HTTPException(429, f"You already have {per_user} backtests running — let one finish first")
        return 0
    waiting = sum(r["status"] == "queued" for r in rows)
    if waiting >= QUEUE_MAX:
        raise HTTPException(429, f"The queue is full ({QUEUE_MAX} are waiting) — remove one in Queue, or let some finish")
    if not u.get("queue"):
        est = pace(c, u["id"])
        now = rows[0]
        raise HTTPException(409, {"code": "queue", "message": "A search is already running — add this one to the queue, or let it finish first",
                                  "now": {**shown(now, est), "started_at": None, "created_at": None}, "waiting": waiting, "place": waiting + 1})
    return waiting + 1


def last_place(c, uid):
    """the place after everything waiting (a paused search that goes back into the queue keeps its old, small number)"""
    return c.execute(f"SELECT max({POS}) + 0.5 AS p FROM bt_runs WHERE user_id = %s AND kind = 'optimise' AND status IN ('queued', 'running')", (uid,)).fetchone()["p"]


def pace(c, uid):
    """seconds per setting of each kind of search, from this person's last finished ones (the middle one of 9); None = the whole time of one"""
    out = {}
    for r in c.execute("SELECT method, ms, budget FROM (SELECT strategy ->> 'method' AS method, ms, (strategy ->> 'budget')::numeric AS budget, "
                       "row_number() OVER (PARTITION BY strategy ->> 'method' ORDER BY id DESC) AS n FROM bt_runs "
                       "WHERE user_id = %s AND kind = 'optimise' AND status = 'done' AND ms > 0) z WHERE n <= 9", (uid,)).fetchall():
        out.setdefault(r["method"], []).append((r["ms"] / 1000, float(r["budget"] or 0)))
    return out


def takes(est, method, budget):
    """about how long a search of this kind and size takes, in seconds (None = never run one)"""
    xs = est.get(method)
    if not xs:
        return None
    if not budget or any(b <= 0 for _, b in xs):
        return round(median(s for s, _ in xs))
    near = [x for x in xs if budget / 4 <= x[1] <= budget * 4]     # (the same size is the best guide: the time does not grow with the budget alone)
    return round(median(s for s, _ in near)) if near else round(min(max(median(s / b for s, b in xs) * budget, median(s for s, _ in xs) * 0.2), 12 * 3600))


def shown(r, est):
    t = takes(est, r["method"], r["budget"])
    left = None
    if r["status"] == "running":
        p, s = float(r["progress"] or 0), r["secs"] or 0
        left = round(s * (1 - p) / p) if p >= 0.1 and s >= 10 else max(t - s, 5) if t else None
    return {**{k: r[k] for k in ("id", "quant_id", "status", "message", "progress", "created_at", "started_at", "ended_at", "ms", "name", "method", "budget", "idx", "secs", "starred")},
            "kind": NAMES.get(r["method"], "Search"), "takes": t, "left": left, "can_pause": r["method"] in PAUSABLE}


def view(c, uid):
    """what runs, what waits (in its order, with about when it starts) and what is paused"""
    est = pace(c, uid)
    rows = c.execute(f"SELECT {COLS} {FROM} AND r.status IN ('queued', 'running', 'paused') ORDER BY pos, r.id", (uid,)).fetchall()
    run = [shown(r, est) for r in rows if r["status"] == "running"]
    wait = [shown(r, est) for r in rows if r["status"] == "queued"]
    at = max([x["left"] if x["left"] is not None else -1 for x in run], default=0)
    for x in wait:                                                 # seconds from now; unknown once one before it is unknown
        x["starts"] = at if at is not None and at >= 0 else None
        at = None if x["starts"] is None or x["takes"] is None else at + x["takes"]
    n = c.execute("SELECT count(*) AS n, max(ended_at) AS at FROM bt_runs WHERE user_id = %s AND kind = 'optimise' AND status IN ('done', 'failed', 'cancelled')", (uid,)).fetchone()
    return {"running": run, "waiting": wait, "paused": [shown(r, est) for r in reversed(rows) if r["status"] == "paused"], "ends": at if (run or wait) and at is not None and at >= 0 else None,
            "max": QUEUE_MAX, "last": f"{n['n']}|{n['at']}"}


def counts(c, uid):
    r = c.execute("SELECT count(*) FILTER (WHERE status = 'running') AS running, count(*) FILTER (WHERE status = 'queued') AS waiting, "
                  "max(progress) FILTER (WHERE status = 'running') AS progress FROM bt_runs WHERE user_id = %s AND kind = 'optimise' AND status IN ('queued', 'running')", (uid,)).fetchone()
    return {"running": r["running"], "waiting": r["waiting"], "progress": r["progress"] or 0}


def order(c, uid, ids):
    """the waiting searches in this order; one not named (added meanwhile) keeps its place after them, one that started meanwhile is left out"""
    c.execute("SELECT pg_advisory_xact_lock(727102, %s)", (int(uid) % 2_000_000_000,))
    rows = c.execute(f"SELECT id, {POS} AS pos FROM bt_runs WHERE user_id = %s AND kind = 'optimise' AND status = 'queued' ORDER BY {POS}, id FOR UPDATE", (uid,)).fetchall()
    have = [r["id"] for r in rows]
    want = [i for i in dict.fromkeys(ids) if i in have]
    if not want:
        raise HTTPException(409, "These searches are not waiting any more")
    prev = None
    for i, p in zip(want + [i for i in have if i not in want], sorted(float(r["pos"]) for r in rows)):
        p = p if prev is None or p > prev else prev + 1e-4          # (only the places these searches already had: another person's stay where they are)
        c.execute("UPDATE bt_runs SET qpos = %s WHERE id = %s", (p, i))
        prev = p


def _brief(method, res):
    """a search's result in a few numbers: did it find something better, and by how much (over the whole period, after the search's slippage)"""
    s, cur = res.get("s") or {}, res.get("cur") or {}
    pick, ag = res.get("pick") or None, res.get("agent") or {}
    out = {"tested": int(float(s.get("tested_all") or s.get("tested") or 0)), "better": int(float(s.get("better") or 0))}
    if method == "agent":
        out["quant"] = ag.get("quant_id")
        out["what"] = "quant" if ag.get("quant_id") else "none"
        return out
    out["what"] = "none" if not pick else "better" if out["better"] else "found"
    if pick:
        out["now"] = [cur.get(k) for k in ("profit", "max_dd", "kelly", "trades")]
        out["new"] = [pick.get(k) for k in ("profit", "max_dd", "kelly", "trades")]
    return out


def fill_briefs(c, uid, n=40):
    """the newest finished searches without their few numbers get them (kept in the row) → how many are still without"""
    for r in c.execute("SELECT id, strategy ->> 'method' AS method, jsonb_build_object('s', jsonb_build_object('tested', result #> '{summary,tested}', "
                       "'tested_all', result #> '{summary,tested_all}', 'better', result #> '{summary,better}'), 'cur', result #> '{current,all}', "
                       "'pick', coalesce(nullif(result #> '{summary,robust,all}', 'null'), nullif(result #> '{summary,best,all}', 'null')), "
                       "'agent', jsonb_build_object('quant_id', result #> '{agent,quant_id}')) AS res "
                       "FROM bt_runs WHERE user_id = %s AND kind = 'optimise' AND status = 'done' AND brief IS NULL AND result IS NOT NULL ORDER BY id DESC LIMIT %s", (uid, n)).fetchall():
        c.execute("UPDATE bt_runs SET brief = %s WHERE id = %s", (json.dumps(_brief(r["method"], r["res"] or {})), r["id"]))
    return c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND kind = 'optimise' AND status = 'done' AND brief IS NULL AND result IS NOT NULL", (uid,)).fetchone()["n"]


SHOW = {"all": "AND r.status = 'done'", "better": "AND r.status = 'done' AND r.brief ->> 'what' IN ('better', 'found', 'quant')", "none": "AND r.status = 'done' AND r.brief ->> 'what' = 'none'",
        "stopped": "AND r.status IN ('failed', 'cancelled')"}


def done(c, uid, show, text, before, limit):
    """the finished searches, newest first (before = the last row's end, for the next page)"""
    left = fill_briefs(c, uid)
    end = "coalesce(r.ended_at, r.created_at)"
    like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" if text else None
    rows = c.execute(f"SELECT {COLS}, r.brief, extract(epoch FROM {end})::float8 AS at {FROM} AND r.status IN ('done', 'failed', 'cancelled') {SHOW[show]} "
                     f"AND (%s::float8 IS NULL OR extract(epoch FROM {end}) < %s) "
                     "AND (%s::text IS NULL OR coalesce(q.name, r.name) ILIKE %s OR ('O' || r.id) ILIKE %s OR ('Q' || r.quant_id) ILIKE %s) "
                     f"ORDER BY {end} DESC LIMIT %s", (uid, before, before, like, like, like, like, limit + 1)).fetchall()
    n = c.execute("SELECT " + ", ".join(f"count(*) FILTER (WHERE true {w}) AS \"{k}\"" for k, w in SHOW.items()) +
                  " FROM bt_runs r WHERE r.user_id = %s AND r.kind = 'optimise' AND r.status IN ('done', 'failed', 'cancelled')", (uid,)).fetchone()
    out = [{**{k: r[k] for k in ("id", "quant_id", "status", "message", "created_at", "started_at", "ended_at", "ms", "name", "method", "budget", "idx", "starred", "brief", "at")},
            "kind": NAMES.get(r["method"], "Search")} for r in rows[:limit]]
    return {"rows": out, "more": len(rows) > limit, "counts": n, "filling": left}
