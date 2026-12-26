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
ALTER TABLE live_dep_days ADD COLUMN IF NOT EXISTS lots int;     -- the lots that day (2026-12-18: a compound strategy on the P&L reads the 1× P&L)
"""
CF_DAYS = 40                                                      # live days before the compounding fade monitor judges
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
        c.execute("INSERT INTO live_dep_days (dep_id, day, pnl, trades, lots) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (dep_id, day) DO NOTHING",
                  (dep["dep"], d, round(pnl, 2), n, int(dep.get("lot_mult") or 1)))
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
    n += compound(c, p, deps, market, today)
    # 2026-12-27: what the quants stopped or taken out made and lost in these live copies stays in the portfolio's own line — a losing quant taken
    # out must not make the drawdown look smaller
    lps = sorted({d["live_pf_id"] for d in deps if d.get("live_pf_id")})
    for r in (c.execute("SELECT x.day, sum(x.pnl) AS pnl FROM live_dep_days x JOIN live_deployments d ON d.id = x.dep_id WHERE d.live_pf_id = ANY(%s) "
                        "AND d.status NOT IN ('running', 'paused') GROUP BY x.day", (lps,)).fetchall() if lps else []):
        by_day[r["day"]] = by_day.get(r["day"], 0.0) + float(r["pnl"])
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


# ── auto-compounding (owner 2026-12-17): the SAME rule as the tested one (engine/pfcomp.step), one account = this live portfolio. After the
# close of the portfolio's last market: each closed day's live profit steps the state; the size gives each deployment's lots; a lot change is
# written only to a deployment that holds nothing overnight (lens-live rebuilds it from the next session) — one that holds a positional
# trade keeps its lots until it is flat. At the floor: every deployment paused, an alert that rings. ──
def max_lots(c):
    """the admin's most lots per live quant (lens_limits.live_max_lots, 1,000 by default — owner 2026-12-22)"""
    try:
        r = c.execute("SELECT live_max_lots FROM lens_limits WHERE id = 1").fetchone()
        return int(r["live_max_lots"]) if r and r.get("live_max_lots") else 1000
    except Exception:                                            # noqa: BLE001
        return 1000


def compound(c, p, deps, market, today):
    from ..engine import pfcomp as PC
    cmp_ = (p["settings"] or {}).get("compound") or {}
    if not cmp_.get("on") or not deps:
        return 0
    # 2026-12-21 (owner: "compound on the profit of the whole portfolio"): one live copy is one account — only ITS quants' profit counts and only
    # its lots move, even when the same portfolio runs as another live copy (older settings: the first live copy running)
    lp = cmp_.get("live_pf")
    if lp is None:
        own = sorted({d.get("live_pf_id") for d in deps if d.get("live_pf_id")})
        lp = cmp_["live_pf"] = own[0] if own else None
    if lp is not None:
        deps = [d for d in deps if d.get("live_pf_id") == lp]
        if not deps:
            return 0
    mks = {"MCX" if (ib.fy.INDICES.get(d["idx"]) or {}).get("grp") == "commodity" else "NSE" for d in deps}
    if market != ("MCX" if "MCX" in mks else "NSE"):              # once a day, after the last of its markets has closed
        return 0
    prm = cmp_["params"]
    last = cmp_.get("last_day")
    lots1 = {int(k): float(v) for k, v in cmp_["lots1"].items()}
    # (2026-12-27: the account's profit is every quant's, one stopped or taken out since too — as view() counts it; only the running ones get new lots)
    gone = c.execute(f"SELECT {ib.DEP_COLS} FROM live_deployments d WHERE d.live_pf_id = %s AND d.status NOT IN ('running', 'paused')", (lp,)).fetchall() \
        if lp is not None else []
    allrows = live_days(c, [*deps, *gone], lots1, cmp_["start"], today)
    by = {str(r["day"]): r for r in allrows}
    # every TRADING day is a step, a quiet one too (P&L 0) — as the tested rule counts its days (owner 2026-12-18 forward test: a day when no
    # quant traded was skipped live, so "at most one step up every N days" drifted from the test). A weekday counts when a quant of the
    # portfolio closed a trade or the market's feeds ticked (a holiday has neither)
    ts = str(today)
    # the trading days: a quant's row, the feeds ticked (today, live), or the market's stored daily candle (a day the live service missed is
    # still counted once its candle is stored — the whole run is replayed every close, so it lands where the test has it)
    idxs = sorted({d["idx"] for d in deps if d.get("idx")})
    cal = {str(r["d"]) for r in c.execute("SELECT DISTINCT d FROM fyers_spot_daily WHERE idx = ANY(%s) AND d >= %s AND d <= %s",
                                          (idxs, cmp_["start"], today)).fetchall()} if idxs else set()
    seen = set(cmp_.get("days") or []) | set(by) | cal
    if ts >= str(cmp_["start"]) and (ts in by or market_day(c, today)):
        seen.add(ts)
    days = sorted(d for d in seen if str(cmp_["start"]) <= d <= ts)
    new = [d for d in days if not last or d > str(last)]
    if not new and days == (cmp_.get("days") or []):
        return 0
    new = new or days[-1:]
    rows = [by.get(d, {"day": d, "pnl": 0.0, "pnl1": 0.0}) for d in new]
    cu = None
    if cmp_.get("mode") in ("custom", "funded"):                 # a compound strategy: the whole live curve replayed (its indicators need it)
        if prm.get("ladder") is not None:                        # profit-funded: its ladder of lots, stored as lists
            prm = {**prm, "ladder": tuple(np.asarray(a, float) for a in prm["ladder"])}
        cu = PC.compounder(cmp_["strategy"], prm, 1)
        f_before = float(cmp_["state"]["f"][0])
        for d in days:
            r = by.get(d, {"pnl": 0.0, "pnl1": 0.0})
            cu.day(np.array([r["pnl"]]), np.array([r["pnl1"]]))
        st = cu.st
    else:                                                        # a mode: replayed from its start too (the same days as the test, always)
        f_before = float(cmp_["state"]["f"][0])
        st = PC.start(1, prm)
        for d in days:
            st = PC.step(st, np.array([float(by.get(d, {"pnl": 0.0})["pnl"])]), prm)
    cmp_["days"] = days
    f = float(st["f"][0])
    capq = {int(k): float(v) for k, v in (cmp_.get("cap") or {}).items()}
    ids = [int(x) for x in (cmp_.get("ids") or [])]
    rung = cu.lots()[0] if cu is not None and isinstance(cu, PC.Funded) else None
    n = 0
    moved, waiting, capped = [], [], []
    for d in deps:
        q = d.get("quant_id")
        if q not in lots1:
            continue
        if rung is not None and q in ids:                        # profit-funded: the lots of its ladder's rung (every quant equally)
            want = int(rung[ids.index(q)])
        else:
            want = int(PC.lots_at(np.array([lots1[q]]), np.array([f]), np.array([capq.get(q, 1e9)]))[0][0])
        if want == int(d.get("lot_mult") or 1) or want < 1:
            continue
        carry = bool((d.get("state") or {}).get("carry"))
        if carry:
            waiting.append(d["name"])
            continue
        mx = max_lots(c)                                          # the admin's most lots per live quant (1,000 by default)
        if int(d.get("lot_mult") or 1) >= mx and want > mx:
            capped.append(d["name"])
            continue
        c.execute("UPDATE live_deployments SET lot_mult = %s, updated_at = now() WHERE id = %s", (min(mx, want), d["dep"]))
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'lots', %s::jsonb)",
                  (d["dep"], today, json.dumps({"from": int(d.get("lot_mult") or 1), "to": min(mx, want), "by": "auto-compound", "size": f})))
        if want > mx:
            capped.append(d["name"])
        moved.append(f"{d['name']} {int(d.get('lot_mult') or 1)} → {want}")
    uid = p["user_id"]
    if bool(st["stopped"][0]):
        c.execute("UPDATE live_deployments SET status = 'paused', updated_at = now() WHERE portfolio_id = %s AND status = 'running'", (p["id"],))
        n += int(ib.post(c, uid, "safety", "pf_floor", f"Portfolio “{p['name']}” reached its protected floor — paused",
                         {"text": f"The account is {_rs(round(float(st['eq'][0])))} against a floor of {_rs(round(prm['C0'] - prm['floor'] * prm['L']))} "
                                  f"(the {'profit-funded' if cmp_['mode'] == 'funded' else cmp_['mode']} compounder protects the rest of your money). Every deployment of this portfolio is paused. "
                                  "Look at it again before starting it."}, {"pm": p["id"]}, key=f"pf-floor-{p['id']}", sev="alert") is not None)
    elif moved or abs(f - f_before) > 1e-9:
        why = ((f"your strategy “{cmp_['strategy']['name']}”" + (" — compounded" if f > f_before else " — de-compounded"))
               if cmp_.get("mode") == "custom" else ("spare profit paid for a bigger size" if f > f_before else
                                                       "the fall from the high — de-compounding") if cmp_.get("mode") == "funded" else "a new high — compounded one step" if f > f_before else
               "the brake (a fall from the high)" if bool(st["braked"][0]) else "the cushion above your protected floor got smaller")
        n += int(ib.post(c, uid, "live", "pf_comp", f"Auto-compound: “{p['name']}” to {f:g}× — {why}",
                         {"text": f"Account {_rs(round(float(st['eq'][0])))} (high {_rs(round(float(st['high'][0])))}). New lots from the next session: "
                                  + ("; ".join(moved) if moved else "no change yet")
                                  + (f". Waiting until flat (holding overnight): {', '.join(waiting)}." if waiting else "")
                                  + (f". Held at the admin's limit of {max_lots(c):,} lots: {', '.join(capped)}." if capped else "")},
                         {"pm": p["id"]}, key=f"pf-comp-{p['id']}-{today}", sev="info") is not None)
    elif waiting:
        pass
    n += health(c, p, cmp_, allrows)
    cmp_["state"] = {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in st.items()}
    cmp_["last_day"] = str(new[-1])
    cmp_.setdefault("log", []).append({"day": str(new[-1]), "eq": round(float(st["eq"][0]), 2), "f": f})
    cmp_["log"] = cmp_["log"][-400:]
    c.execute("UPDATE lens_portfolios SET settings = jsonb_set(settings, '{compound}', %s::jsonb) WHERE id = %s", (json.dumps(cmp_), p["id"]))
    return n


def view(c, p, lid):
    """the live portfolio page's compounding (owner 2026-12-21: "the compound's live indicator data — what criteria, is it met — like the live
    quant; how many times it compounded / de-compounded and their transactions; on the overall portfolio profit"). Read only: the SAME days the
    live step used (settings.compound.days) replayed with the same code → the size changes with their reasons and lots, and the rules as they
    stand for the next close, each with its value now and whether it holds."""
    from ..engine import pfcomp as PC
    cmp_ = (p["settings"] or {}).get("compound") or {}
    out = {"on": bool(cmp_.get("on")), "mode": cmp_.get("mode"), "pid": p["id"], "capital": float((p["settings"] or {}).get("capital") or 0),
           "has_rules": bool((p["settings"] or {}).get("compound_rules")),
           "modes": {k: {"name": m["name"], "say": m["say"]} for k, m in PC.MODES.items()}}
    if not cmp_.get("on"):
        return out
    if cmp_.get("live_pf") not in (None, lid):
        return {**out, "on": False, "other": cmp_["live_pf"]}
    deps = c.execute(f"SELECT {ib.DEP_COLS} FROM live_deployments d WHERE d.live_pf_id = %s", (lid,)).fetchall()
    prm = dict(cmp_["params"])
    lots1 = {int(k): float(v) for k, v in cmp_["lots1"].items()}
    capq = {int(k): float(v) for k, v in (cmp_.get("cap") or {}).items()}
    ids = [int(x) for x in (cmp_.get("ids") or [])]
    qs = [q for q in lots1]
    names = {d["quant_id"]: d["name"] for d in deps}
    days = [str(d) for d in (cmp_.get("days") or [])]
    rows = live_days(c, deps, lots1, cmp_["start"], days[-1] if days else cmp_["start"])
    by = {str(r["day"]): r for r in rows}
    C0, L = float(prm["C0"]), float(prm["L"])
    floor = C0 - float(prm["floor"]) * L
    mode = cmp_.get("mode")
    strat = cmp_.get("strategy")
    cu, rec = None, {}
    share = (strat or {}).get("kind") == "share"                   # an edited Safe / Balanced / Aggressive: the modes' own step with its numbers
    if mode in ("custom", "funded") and not share:
        if prm.get("ladder") is not None:
            prm = {**prm, "ladder": tuple(np.asarray(a, float) for a in prm["ladder"])}
        cu = PC.compounder(strat, prm, 1)
        tgt = cu.cond if isinstance(cu, PC.Funded) else cu

        def _rc(i, vals, _t=tgt):                                 # each condition's answer on the day (read only)
            r = PC.Custom._cond(_t, i, vals)
            rec[i] = bool(r[0])
            return r
        tgt._cond = _rc
        st = cu.st
    else:
        st = PC.start(1, prm)
    mx = max_lots(c)

    def lots_of(f, before):
        """the lots the live step leaves (compound() above): the size's whole lots — never under 1 (a want under 1 keeps the lots it had)"""
        if cu is not None and isinstance(cu, PC.Funded):
            rung = cu.lots()[0]
            want = {q: int(rung[ids.index(q)]) if q in ids else int(lots1[q]) for q in qs}
        else:
            want = {q: int(PC.lots_at(np.array([lots1[q]]), np.array([f]), np.array([capq.get(q, 1e9)]))[0][0]) for q in qs}
        return {q: (min(mx, w) if w >= 1 else before[q]) for q, w in want.items()}

    f_prev = float(st["f"][0])
    lots_prev = lots_of(f_prev, {q: int(lots1[q]) for q in qs})
    tx, curve = [], []
    for d in days:
        r = by.get(d, {"pnl": 0.0, "pnl1": 0.0})
        if cu is not None:
            s = cu.day(np.array([float(r["pnl"])]), np.array([float(r.get("pnl1", r["pnl"]))]))
        else:
            st = s = PC.step(st, np.array([float(r["pnl"])]), prm)
        f, eq, hi = float(s["f"][0]), float(s["eq"][0]), float(s["high"][0])
        curve.append([d, round(eq, 2), f])
        if abs(f - f_prev) > 1e-9:
            up = f > f_prev
            if bool(s["stopped"][0]):
                why = "the protected floor was reached — every quant paused"
            elif mode == "funded":
                w = cu.why
                why = ("the spare profit pays for a bigger size" + (" and its conditions held" if strat.get("up") else "")) if up else                       (f"the fall from the high reached {strat['dd_at']:g} % of your limit (or {strat['dd_more']:g} % more)" if bool(w["trig"][0]) else
                       "a de-compound condition was met" if bool(w["dn"][0]) else "the cushion above your protected floor got smaller")
            elif mode == "custom" and not share:
                why = "every compound condition was met" if up and not bool(s["braked"][0]) else                       "a de-compound condition was met" if bool(s["braked"][0]) else "the cushion above your protected floor got smaller"
            else:
                why = "a new high — the profit reinvested, one step up" if up else                       f"the brake — the fall from the high reached {100 * float(prm['brake']):g} % of your limit" if bool(s["braked"][0]) else                       "the cushion above your protected floor got smaller"
            lots_new = lots_of(f, lots_prev)
            tx.append({"day": d, "act": "compound" if up else "decompound", "from": f_prev, "to": f, "eq": round(eq, 2), "high": round(hi, 2),
                       "pnl": round(float(r["pnl"]), 2), "why": why,
                       "lots": [{"q": q, "name": names.get(q) or f"Q{q}", "from": lots_prev[q], "to": lots_new[q]} for q in qs]})
            lots_prev = lots_new
        f_prev = f
    s = cu.st if cu is not None else st
    eq, hi, f = float(s["eq"][0]), float(s["high"][0]), float(s["f"][0])
    Lt = L * max(eq, C0) / C0
    fall = hi - eq
    U = max(float(prm["U"]), 1e-9)
    checks_up, checks_dn = [], []
    if cu is None:
        t = float(PC.target(s, prm)[0][0])
        since = int(s["day"] - s["last_up"][0])
        wait = int(prm.get("wait", PC.WAIT))
        checks_up = [
            {"name": "The account is at a new high", "now": round(eq, 2), "need": f"≥ {_rs(hi)}", "unit": "rs", "ok": eq >= hi - 1e-9},
            {"name": f"At least {wait} trading days since the last step up", "now": since if since < 10 ** 5 else None, "need": f"≥ {wait}",
             "unit": "days", "ok": since >= wait},
            {"name": "The profit pays for a bigger size", "now": t, "need": f"> {f:g}×", "unit": "x", "ok": t > f + 1e-9},
            {"name": "Above the protected floor", "now": round(eq, 2), "need": f"> {_rs(floor)}", "unit": "rs", "ok": eq > floor}]
        checks_dn = [
            {"name": f"The brake: the fall from the high reaches {100 * float(prm['brake']):g} % of your limit", "now": round(fall, 2),
             "need": f"≥ {_rs(float(prm['brake']) * Lt)}", "unit": "rs", "ok": fall >= float(prm["brake"]) * Lt},
            {"name": "The cushion above the floor no longer holds a bad 3 months at this size", "now": round((eq - floor) / U, 2), "need": f"< {f:g}×",
             "unit": "x", "ok": (eq - floor) / U < f}]
        rule = PC.strategy_words(strat) if share else PC.MODES[mode]["say"] if mode in PC.MODES else ""
    else:
        lines = PC.strategy_lines(strat)
        tgt = cu.cond if isinstance(cu, PC.Funded) else cu
        nup = tgt.nup
        for i, txt in enumerate(lines["up"] + lines["down"]):
            a, b = tgt.prev.get(i, (np.array([np.nan]), np.array([np.nan])))
            av, bv = float(a[0]), float(b[0])
            row = {"name": txt, "now": None if av != av else round(av, 4), "need": None if bv != bv else round(bv, 4), "unit": "val", "ok": rec.get(i, False)}
            (checks_up if i < nup else checks_dn).append(row)
        last = float(cu.last[0])
        dnow = int(cu.day_n if isinstance(cu, PC.Funded) else s["day"])
        every = int(strat.get("every") or 1)
        checks_up.append({"name": f"At least {every} trading days since the last size change", "now": int(dnow - last), "need": f"≥ {every}", "unit": "days",
                          "ok": dnow - last >= every})
        if isinstance(cu, PC.Funded):
            aff = float(np.atleast_1d(PC.funded_aff(np.array([eq]), prm, strat))[0])
            checks_up.append({"name": "The spare profit pays for a bigger size", "now": round(aff, 2), "need": f"> {f:g}×", "unit": "x", "ok": aff > f + 1e-9})
            if strat.get("down_on"):
                checks_dn.append({"name": f"The fall from the high reaches {strat['dd_at']:g} % of your limit", "now": round(fall, 2),
                                  "need": f"≥ {_rs(strat['dd_at'] / 100.0 * Lt)}", "unit": "rs", "ok": fall >= strat["dd_at"] / 100.0 * Lt})
        checks_up.append({"name": "Above the protected floor", "now": round(eq, 2), "need": f"> {_rs(floor)}", "unit": "rs", "ok": eq > floor})
        rule = PC.strategy_words(strat)
    n_up = sum(1 for x in tx if x["act"] == "compound")
    live_f = float(((cmp_.get("state") or {}).get("f") or [f])[0])
    return {**out, "rule": rule, "start": cmp_["start"], "C0": C0, "floor": round(floor, 2), "eq": round(eq, 2), "high": round(hi, 2), "fall": round(fall, 2),
            "size": f, "stopped": bool(s["stopped"][0]), "days": len(days), "compounds": n_up, "decompounds": len(tx) - n_up,
            "checks": {"up": checks_up, "down": checks_dn}, "tx": list(reversed(tx)), "curve": curve, "same": abs(live_f - f) < 1e-9,
            "lots": [{"q": q, "name": names.get(q) or f"Q{q}", "start": int(lots1[q]), "now": lots_prev[q]} for q in qs],
            "strategy_name": (strat or {}).get("name"),
            "below_one": f < 1 and any(int(lots1[q] * f + 1e-9) < 1 for q in qs) and not bool(s["stopped"][0])}


def market_day(c, day):
    """did the markets trade that day — the live feeds ticked (live_feed_stats)? (a weekday holiday has no ticks)"""
    r = c.execute("SELECT coalesce(sum(ticks), 0) AS n FROM live_feed_stats WHERE day = %s", (day,)).fetchone()
    return bool(r and r["n"] and r["n"] > 0)


def live_days(c, deps, lots1, start, today):
    """the live days of a compounding portfolio: the day's profit at the lots it ran (pnl) and at the starting lots (pnl1 — what a compound
    strategy on the P&L reads): each deployment's day × its 1× lots ÷ the lots it ran that day (stored with the day; older days: the lots now)"""
    by = {d["dep"]: d for d in deps}
    out = {}
    for r in c.execute("SELECT dep_id, day, pnl, lots FROM live_dep_days WHERE dep_id = ANY(%s) AND day >= %s AND day <= %s ORDER BY day",
                       (list(by), start, today)).fetchall():
        d = by[r["dep_id"]]
        o = out.setdefault(r["day"], {"day": r["day"], "pnl": 0.0, "pnl1": 0.0})
        v = float(r["pnl"])
        o["pnl"] += v
        q = d.get("quant_id")
        ran = float(r["lots"] or d.get("lot_mult") or 1)
        o["pnl1"] += v * lots1.get(q, ran) / ran if ran > 0 else 0.0
    return [out[k] for k in sorted(out)]


def health(c, p, cmp_, rows):
    """the compounding fade monitor (owner 2026-12-18: "compounding can also fade off — I need that monitor … when to improve it"): on the live days
    the compounded account against the same quants at the starting lots — a lower Kelly AND a deeper fall (after CF_DAYS live days) = not helping
    lately (Inbox, "Improve it" on the portfolio page); a fall past the tested bad year = a warning. Back to helping = settled"""
    if not rows:
        return 0
    C0 = float(cmp_["C0"])
    v = np.array([r["pnl"] for r in rows])
    v1 = np.array([r["pnl1"] for r in rows])

    def stats(x):
        e = C0 + np.cumsum(x)
        prev = np.concatenate([[C0], e[:-1]])
        top = np.maximum.accumulate(np.maximum(e, C0))
        from ..engine import pfcomp as PC_
        return float(e[-1] - C0), 100 * float(((top - e) / top).max()), PC_.kelly_days(x, prev), 100 * float((top[-1] - e[-1]) / top[-1])
    p_, dd, k, now = stats(v)
    fp, fdd, fk, _ = stats(v1)
    faded = len(rows) >= CF_DAYS and k < fk and dd > fdd
    cmp_["health"] = {"days": len(rows), "profit": round(p_, 0), "fixed_profit": round(fp, 0), "dd_pct": round(dd, 2), "fixed_dd_pct": round(fdd, 2),
                      "kelly": round(k, 2), "fixed_kelly": round(fk, 2), "faded": bool(faded), "judged": len(rows) >= CF_DAYS}
    uid, n = p["user_id"], 0
    key = f"pf-cfade-{p['id']}"
    if faded:
        n += _say(c, uid, "pf_cfade", key, "warn", f"Compounding is not helping “{p['name']}” lately",
                  {"text": f"Over {len(rows)} live days the compounded account made {_rs(round(p_))} with a worst fall of {dd:.2f} % and a Kelly of {k:.2f} out of 5; "
                           f"the same quants at the starting lots made {_rs(round(fp))}, fell {fdd:.2f} % at most, Kelly {fk:.2f}. Open the portfolio → Grow the size "
                           "→ Research → “Improve it” to search from your strategy, or switch the compounding to Safe.",
                   "kelly": round(k, 2), "fixed_kelly": round(fk, 2), "dd_pct": round(dd, 2), "fixed_dd_pct": round(fdd, 2)}, {"pm": p["id"]})
    elif len(rows) >= CF_DAYS and k >= fk:
        _settle(c, uid, key, f"Compounding helps “{p['name']}” again ✓")
    bad = cmp_.get("expect_dd95")
    key2 = f"pf-cdd-{p['id']}"
    if bad and now > bad:
        n += _say(c, uid, "pf_cdd", key2, "warn", f"“{p['name']}”: the compounded account is {now:.2f} % below its high — past its tested bad year ({bad:.2f} %)",
                  {"text": "A fall this deep came in fewer than 1 in 20 of the made-up years of this compounding's test. The floor and the cushion still "
                           "protect your money; look at the portfolio before it steps up again.", "fall_pct": round(now, 2), "bad_year_pct": bad}, {"pm": p["id"]})
    elif bad and now <= 1e-9:
        _settle(c, uid, key2, f"“{p['name']}”: back at a new high ✓")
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
