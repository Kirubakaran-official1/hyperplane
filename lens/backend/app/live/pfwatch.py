"""The live portfolio's watch (owner 2026-12-17: "once the portfolio starts fading off I need the alert in the Inbox — which quant is fading —
and crossing the max drawdown and all needed"). Run by lens-worker at each market's close (inbox.tick), for every portfolio moved to live
(live_deployments.portfolio_id). Alerts only — it never changes a lot or stops a deployment; the words say what a multi-manager desk does
at that point (cut a quant's lots by half at half its budget, stop it at the full budget), the person decides.

  · a quant past its backtest's worst fall: its live fall from its own high as it stands (closed P&L by day) ≥ the deepest fall of its backtest at its
    lots (warn), ≥ 1.5 × (alert)                                                                              → safety · pf_qdd
  · a quant fading: over its last 20 traded days it earns under half the backtest's pace on traded days, and 2,000 draws of 20 of the
    backtest's traded days at its lots come out that low less than 1 time in 20                                → safety · pf_fade
  · the portfolio near its limit: all its live quants together fall ≥ 50 % of the drawdown you accept (warn), ≥ 100 % (alert, rings)
                                                                                                                → safety · pf_dd
A notice is posted again only when its level rises; back at a new high, it is marked resolved (it waits for you in the Inbox).
The day's closed P&L of each deployment is kept in live_dep_days (inbox.day_pnl, the day summary's own sums)."""
import json
from datetime import date, datetime

import numpy as np

from .. import inbox as ib

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_dep_days (
  dep_id bigint NOT NULL REFERENCES live_deployments(id) ON DELETE CASCADE, day date NOT NULL,
  pnl double precision NOT NULL, trades int NOT NULL, PRIMARY KEY (dep_id, day));
"""
FADE_DAYS, FADE_PACE, FADE_P, N_BOOT = 20, 0.5, 0.05, 2000
Q_WARN, Q_ALERT = 1.0, 1.5
P_WARN, P_ALERT = 0.5, 1.0
SEV_RANK = {"info": 0, "warn": 1, "alert": 2}


def _dd(x, worst=False):
    """the fall from the high on the closes (the start counts as a high): where it stands now (or the deepest one, worst=True — a backtest's)
    and whether the last day is a new high"""
    if not len(x):
        return 0.0, True
    cum = np.cumsum(x)
    peak = np.maximum.accumulate(np.maximum(cum, 0.0))
    dd = peak - cum
    return float(dd.max() if worst else dd[-1]), bool(dd[-1] <= 1e-9)


def _rs(v):
    return ib.rs(abs(v)).lstrip("+")


def _days(c, dep, mk, today):
    """the deployment's closed P&L by day (stored once per day; today's only after its market's close)"""
    have = {r["day"] for r in c.execute("SELECT day FROM live_dep_days WHERE dep_id = %s", (dep["dep"],)).fetchall()}
    seen = {r["day"] for r in c.execute(
        "SELECT DISTINCT day FROM live_events WHERE dep_id = %s AND kind = 'paper_out' UNION "
        "SELECT DISTINCT day FROM live_orders WHERE dep_id = %s AND kind IN ('exit', 'fill', 'squared')", (dep["dep"], dep["dep"])).fetchall()}
    for d in sorted(seen - have):
        if d > today:
            continue
        pnl, n = ib.day_pnl(c, dep, d)
        c.execute("INSERT INTO live_dep_days (dep_id, day, pnl, trades) VALUES (%s, %s, %s, %s) ON CONFLICT (dep_id, day) DO NOTHING",
                  (dep["dep"], d, round(pnl, 2), n))
    return [(r["day"], float(r["pnl"]), int(r["trades"])) for r in
            c.execute("SELECT day, pnl, trades FROM live_dep_days WHERE dep_id = %s ORDER BY day", (dep["dep"],)).fetchall()]


def _say(c, uid, kind, key, sev, title, body, ref):
    """post when the level is new or higher than the open notice's; nothing again for the same level"""
    r = c.execute("SELECT sev, resolved_at, done_at FROM lens_inbox WHERE user_id = %s AND key = %s", (uid, key)).fetchone()
    if r and r["resolved_at"] is None and r["done_at"] is None and SEV_RANK.get(r["sev"], 0) >= SEV_RANK[sev]:
        return False
    return ib.post(c, uid, "safety", kind, title, body, ref, key=key, sev=sev) is not None


def _settle(c, uid, key, title):
    r = c.execute("SELECT 1 FROM lens_inbox WHERE user_id = %s AND key = %s AND resolved_at IS NULL AND done_at IS NULL", (uid, key)).fetchone()
    if r:
        ib.resolve(c, uid, key, title)


def backtest_cols(res):
    """per quant id: its backtest's day-by-day profit at 1 unit on the analysis's days (the report's matrix)"""
    if not res or res.get("version") != 2:
        return {}
    P = np.array(res["matrix"]["pnl"], float)
    return {q["id"]: P[:, j] for j, q in enumerate(res["quants"])}


def check_portfolio(c, pid, market, today, rng=None):
    """the alerts of one portfolio for the deployments of `market` (NSE / MCX) — the portfolio's own line counts every market's days"""
    rng = rng or np.random.default_rng(int(pid))
    p = c.execute("SELECT p.id, p.user_id, p.name, p.settings, r.result FROM lens_portfolios p LEFT JOIN bt_runs r ON r.id = p.last_run_id "
                  "WHERE p.id = %s", (pid,)).fetchone()
    if not p:
        return 0
    uid, limit = p["user_id"], float(p["settings"].get("limit") or 0)
    cols = backtest_cols(p["result"])
    deps = c.execute(f"SELECT {ib.DEP_COLS} FROM live_deployments d WHERE d.portfolio_id = %s AND d.status IN ('running', 'paused')", (pid,)).fetchall()
    n, by_day = 0, {}
    for d in deps:
        mk = "MCX" if (ib.fy.INDICES.get(d["idx"]) or {}).get("grp") == "commodity" else "NSE"
        rows = _days(c, d, mk, today) if mk == market else [(r["day"], float(r["pnl"]), int(r["trades"])) for r in c.execute(
            "SELECT day, pnl, trades FROM live_dep_days WHERE dep_id = %s ORDER BY day", (d["dep"],)).fetchall()]
        for day, v, _t in rows:
            by_day[day] = by_day.get(day, 0.0) + v
        if mk != market or not rows:
            continue
        lots = int(d.get("lot_mult") or 1)
        x = np.array([v for _, v, _ in rows])
        name = d["name"] or f"Deployment {d['dep']}"
        col = cols.get(d.get("quant_id"))
        ref = {"dep": d["dep"], "pm": pid}
        # a quant past its backtest's worst fall
        if col is not None and len(col):
            bt_dd, _ = _dd(col * lots, worst=True)
            dd, at_high = _dd(x)
            if bt_dd > 0 and dd >= Q_WARN * bt_dd:
                sev = "alert" if dd >= Q_ALERT * bt_dd else "warn"
                n += _say(c, uid, "pf_qdd", f"pf-qdd-{d['dep']}", sev,
                          f"{name}: fell {_rs(round(dd))} — {'1.5 × ' if sev == 'alert' else ''}past its backtest's worst fall ({_rs(round(bt_dd))})",
                          {"text": f"In the portfolio “{p['name']}” this quant has fallen {_rs(round(dd))} from its live high, at {lots} lots. Its "
                                   f"backtest never fell more than {_rs(round(bt_dd))} at these lots. A multi-manager desk would "
                                   + ("stop this quant now and look at it again." if sev == "alert" else "halve its lots and watch it."),
                           "fall": round(dd, 2), "backtest_fall": round(bt_dd, 2), "lots": lots}, ref)
            elif at_high:
                _settle(c, uid, f"pf-qdd-{d['dep']}", f"{name}: back at a new high ✓")
            # a quant fading
            traded = x[np.array([t for _, _, t in rows]) > 0]
            bt = col[col != 0] * lots
            if len(traded) >= FADE_DAYS and len(bt) >= 60 and bt.mean() > 0:
                last = float(traded[-FADE_DAYS:].mean())
                draws = rng.choice(bt, size=(N_BOOT, FADE_DAYS), replace=True).mean(axis=1)
                pv = float((draws <= last).mean())
                key = f"pf-fade-{d['dep']}"
                if last < FADE_PACE * bt.mean() and pv < FADE_P:
                    n += _say(c, uid, "pf_fade", key, "warn",
                              f"{name} is fading: {_rs(round(last))} a traded day lately vs {_rs(round(float(bt.mean())))} in its backtest",
                              {"text": f"Over its last {FADE_DAYS} traded days live, this quant of “{p['name']}” made {_rs(round(last))} a day; its "
                                       f"backtest made {_rs(round(float(bt.mean())))} on a traded day at {lots} lots. A stretch this weak came up in "
                                       f"fewer than {max(1, round(100 * pv))} of 100 tries from its backtest days — more than bad luck. Look at it "
                                       "again (Analyse again on the portfolio page shows its fading test).",
                               "pace": round(last, 2), "backtest_pace": round(float(bt.mean()), 2), "p": round(pv, 3)}, ref)
                elif last >= FADE_PACE * bt.mean():
                    _settle(c, uid, key, f"{name}: back to its backtest pace ✓")
    # when to scale (owner 2026-12-17: "I lost most of my money in the scaling"): earn your way up, CONFIRMED LIVE — a step up only after the
    # live profit since the start reached X × the worst fall at the current size, over ≥ 20 traded days at ≥ 70 % of the backtest's pace, with
    # the live curve above its 20-day average; a step down when the fall from the live high reaches Y × it. Advice only (lots never change here)
    n += _scale(c, p, uid, deps, by_day, cols)
    n += compound(c, p, deps, market, today)
    # the portfolio together
    if limit > 0 and by_day:
        series = np.array([by_day[k] for k in sorted(by_day)])
        dd, at_high = _dd(series)
        key = f"pf-dd-{pid}"
        if dd >= P_WARN * limit:
            sev = "alert" if dd >= P_ALERT * limit else "warn"
            n += _say(c, uid, "pf_dd", key, sev,
                      f"Portfolio “{p['name']}”: fallen {_rs(round(dd))} — {round(100 * dd / limit)} % of the {_rs(round(limit))} you accept",
                      {"text": f"All the live quants of “{p['name']}” together are {_rs(round(dd))} below their high. "
                               + ("That is the whole drawdown you accept: stop the portfolio and look at it again before trading on."
                                  if sev == "alert" else "Half your limit is used — the usual rule is to halve the lots until it makes a new high."),
                       "fall": round(dd, 2), "limit": limit}, {"pm": pid})
        elif at_high:
            _settle(c, uid, key, f"Portfolio “{p['name']}”: back at a new high ✓")
    return n


LIVE_DAYS, LIVE_PACE = 20, 0.7


def _scale(c, p, uid, deps, by_day, cols):
    sc = ((p["result"] or {}).get("scale") or {})
    if not sc or sc.get("chosen") != "ladder" or not by_day or not deps:
        return 0
    rungs = [0.25, 0.5, 0.75, 1.0]
    target = {q["id"]: n for q, n in zip(p["result"]["quants"], sc["rung_lots"]["1.0"])}
    live_lots = {d["quant_id"]: int(d.get("lot_mult") or 1) for d in deps}
    tot_t = sum(target.get(i, 0) for i in live_lots) or 1
    r_now = sum(live_lots.values()) / tot_t
    k = min(range(len(rungs)), key=lambda i: abs(rungs[i] - r_now))
    unit = float(sc["unit_dd"]) * rungs[k]
    X, Y = float(sc["params"]["X"]), float(sc["params"]["Y"])
    days = sorted(by_day)
    x = np.array([by_day[d] for d in days])
    cum = np.cumsum(x)
    traded = x[x != 0]
    bt = np.zeros(len(next(iter(cols.values())))) if cols else np.zeros(0)
    for qid, n in live_lots.items():
        if qid in cols:
            bt = bt + cols[qid] * n
    bt_pace = float(bt[bt != 0].mean()) if (bt != 0).any() else 0.0
    pace_ok = len(traded) >= LIVE_DAYS and bt_pace > 0 and float(traded[-LIVE_DAYS:].mean()) >= LIVE_PACE * bt_pace
    above = len(cum) >= 20 and cum[-1] > cum[-20:].mean()
    fall = float(np.maximum.accumulate(np.maximum(cum, 0.0))[-1] - cum[-1])
    lots_txt = lambda r: ", ".join(f"Q{q} × {max(1, round(target[q] * r))}" for q in live_lots if target.get(q))           # noqa: E731
    if k > 0 and fall >= Y * unit:
        return int(_say(c, uid, "pf_scale", f"pf-scale-{p['id']}-down-{rungs[k - 1]}", "warn", f"Portfolio “{p['name']}”: step DOWN to {int(100 * rungs[k - 1])} % size",
                        {"text": f"Live it has fallen {_rs(round(fall))} from its high — {Y:g} × the backtest's worst fall at this size ({_rs(round(unit))}). "
                                 f"The scaling rule steps down one rung: {lots_txt(rungs[k - 1])}. Change the lots on the Live page (Lens never does it by itself).",
                         "rung": rungs[k - 1]}, {"pm": p["id"]}))
    if k < len(rungs) - 1 and float(cum[-1]) >= X * unit and pace_ok and above:
        return int(_say(c, uid, "pf_scale", f"pf-scale-{p['id']}-up-{rungs[k + 1]}", "info", f"Portfolio “{p['name']}” earned its next step: up to {int(100 * rungs[k + 1])} % size",
                        {"text": f"Live it made {_rs(round(float(cum[-1])))} (the rule asks {_rs(round(X * unit))} at this size), its last {LIVE_DAYS} traded days ran at "
                                 f"{round(100 * float(traded[-LIVE_DAYS:].mean()) / bt_pace)} % of the backtest's pace, and its curve is above its 20-day average. "
                                 f"The next rung: {lots_txt(rungs[k + 1])}. Change the lots on the Live page when you are ready.",
                         "rung": rungs[k + 1]}, {"pm": p["id"]}))
    return 0


# ── auto-compounding (owner 2026-12-17): the SAME rule as the tested one (engine/pfcomp.step), one account = this live portfolio. After the
# close of the portfolio's last market: each closed day's live profit steps the state; the size gives each deployment's lots; a lot change is
# written only to a deployment that holds nothing overnight (lens-live rebuilds it from the next session) — one that holds a positional
# trade keeps its lots until it is flat. At the floor: every deployment paused, an alert that rings. ──
def compound(c, p, deps, market, today):
    from ..engine import pfcomp as PC
    cmp_ = (p["settings"] or {}).get("compound") or {}
    if not cmp_.get("on") or not deps:
        return 0
    mks = {"MCX" if (ib.fy.INDICES.get(d["idx"]) or {}).get("grp") == "commodity" else "NSE" for d in deps}
    if market != ("MCX" if "MCX" in mks else "NSE"):              # once a day, after the last of its markets has closed
        return 0
    prm = cmp_["params"]
    st = {k: np.array(v) if isinstance(v, list) else v for k, v in cmp_["state"].items()}
    st["stopped"] = st["stopped"].astype(bool)
    st["braked"] = st["braked"].astype(bool)
    last = cmp_.get("last_day")
    rows = c.execute("SELECT day, sum(pnl) AS pnl FROM live_dep_days WHERE dep_id = ANY(%s) AND day >= %s AND day <= %s "
                     + ("AND day > %s " if last else "") + "GROUP BY day ORDER BY day",
                     ([d["dep"] for d in deps], cmp_["start"], today) + ((last,) if last else ())).fetchall()
    if not rows:
        return 0
    f_before = float(st["f"][0])
    for r in rows:
        st = PC.step(st, np.array([float(r["pnl"])]), prm)
    f = float(st["f"][0])
    lots1 = {int(k): float(v) for k, v in cmp_["lots1"].items()}
    capq = {int(k): float(v) for k, v in (cmp_.get("cap") or {}).items()}
    n = 0
    moved, waiting = [], []
    for d in deps:
        q = d.get("quant_id")
        if q not in lots1:
            continue
        want = int(PC.lots_at(np.array([lots1[q]]), np.array([f]), np.array([capq.get(q, 1e9)]))[0][0])
        if want == int(d.get("lot_mult") or 1) or want < 1:
            continue
        carry = bool((d.get("state") or {}).get("carry"))
        if carry:
            waiting.append(d["name"])
            continue
        c.execute("UPDATE live_deployments SET lot_mult = %s, updated_at = now() WHERE id = %s", (min(1000, want), d["dep"]))
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'lots', %s::jsonb)",
                  (d["dep"], today, json.dumps({"from": int(d.get("lot_mult") or 1), "to": min(1000, want), "by": "auto-compound", "size": f})))
        moved.append(f"{d['name']} {int(d.get('lot_mult') or 1)} → {want}")
    uid = p["user_id"]
    if bool(st["stopped"][0]):
        c.execute("UPDATE live_deployments SET status = 'paused', updated_at = now() WHERE portfolio_id = %s AND status = 'running'", (p["id"],))
        n += int(ib.post(c, uid, "safety", "pf_floor", f"Portfolio “{p['name']}” reached its protected floor — paused",
                         {"text": f"The account is {_rs(round(float(st['eq'][0])))} against a floor of {_rs(round(prm['C0'] - prm['floor'] * prm['L']))} "
                                  f"(the {cmp_['mode']} compounder protects the rest of your money). Every deployment of this portfolio is paused. "
                                  "Look at it again before starting it."}, {"pm": p["id"]}, key=f"pf-floor-{p['id']}", sev="alert") is not None)
    elif moved or abs(f - f_before) > 1e-9:
        why = ("a new high — one step up" if f > f_before else "the brake (a fall from the high)" if bool(st["braked"][0])
               else "the cushion above your protected floor got smaller")
        n += int(ib.post(c, uid, "live", "pf_comp", f"Auto-compound: “{p['name']}” to {f:g}× — {why}",
                         {"text": f"Account {_rs(round(float(st['eq'][0])))} (high {_rs(round(float(st['high'][0])))}). New lots from the next session: "
                                  + ("; ".join(moved) if moved else "no change yet")
                                  + (f". Waiting until flat (holding overnight): {', '.join(waiting)}." if waiting else "")},
                         {"pm": p["id"]}, key=f"pf-comp-{p['id']}-{today}", sev="info") is not None)
    elif waiting:
        pass
    cmp_["state"] = {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in st.items()}
    cmp_["last_day"] = str(rows[-1]["day"])
    cmp_.setdefault("log", []).append({"day": str(rows[-1]["day"]), "eq": round(float(st["eq"][0]), 2), "f": f})
    cmp_["log"] = cmp_["log"][-400:]
    c.execute("UPDATE lens_portfolios SET settings = jsonb_set(settings, '{compound}', %s::jsonb) WHERE id = %s", (json.dumps(cmp_), p["id"]))
    return n


def check(c, market, today=None):
    """every portfolio with live deployments of `market` — at that market's close"""
    today = today or datetime.now(ib.IST).date()
    if isinstance(today, str):
        today = date.fromisoformat(today)
    n = 0
    for r in c.execute("SELECT DISTINCT portfolio_id FROM live_deployments WHERE portfolio_id IS NOT NULL AND status IN ('running', 'paused')").fetchall():
        n += check_portfolio(c, r["portfolio_id"], market, today)
    return n
