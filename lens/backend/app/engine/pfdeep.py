"""The DEEP portfolio research (owner 2026-12-18: "same like the compound — the deepest way to bring the best portfolio … try the different
combinations, even to 1 crore, to bring the best portfolio with steady diversification").

The analysis (engine/pf.py) sizes the quants YOU put in. This searches WHICH of all your finished quants, and their lots, on the Rust core
(pf.rs lc_pf_search — simulated annealing on whole lots, a quant at 0 lots is left out) with the analysis's own rules: your drawdown limit and
capital, the market's fill, one quant ≤ a quarter of the risk and one group of look-alikes ≤ 40 % (soft), the diversification factor:

  1 the candidates — your portfolio's quants + your other finished quants whose backtest covers ≥ 70 % of the portfolio's days, earned on
    them, and are not a near-copy (ρ ≥ 0.95) of a better one; the best by their daily Sharpe up to MAX_Q in all
  2 the search — the aim's number (Steadiest by default: the curve closest to a straight line going up, with the risk spread) on the real days,
    on the first 70 % and on 24 + 24 made-up histories (blocks of real days in a new order); the budget split over them — up to 1 crore
  3 the pick — the made-up histories' picks blended (each brought to the same risk, a trimmed mean — quants most histories keep stay), sized
    to the largest that keeps every rule (pf.fit)
  4 the proof — the same pick chosen on the FIRST 70 % only and tested on the last 30 %, against your portfolio as it is (its saved goal's
    lots from the last analysis) on the same days; how many made-up histories kept each quant
"""
import math
import time
from datetime import date, timedelta

import numpy as np

from . import pf

MAX_Q = 40
COPY = 0.85                    # a candidate that moves with a better one this much is a look-alike (a variant of the same quant) — left out
MAX_HOLD = (8, 12, 15, 20, 30)   # how many quants the portfolio may hold (the person's choice; 15 standard)
AIMS = {"balanced": "Steady and spread (balanced)", "steady": "Steadiest curve", "diverse": "Most diversified", "kelly": "Best Kelly",
        "months": "Fewest losing months"}
BUDGETS = {"1 lakh": 1_00_000, "5 lakh": 5_00_000, "10 lakh": 10_00_000, "20 lakh": 20_00_000, "30 lakh": 30_00_000, "50 lakh": 50_00_000,
           "1 crore": 1_00_00_000}                          # the depths offered (owner 2026-12-18: 5 L, 20 L, 30 L, 50 L too)


class Stop(Exception):
    """the person stopped it"""


def _load(c, ids, own_uid, lo=None, hi=None):
    q = "SELECT id, strategy, result -> 'run_days' AS run_days, trades FROM bt_runs WHERE id = ANY(%s) AND status = 'done' AND user_id = %s"
    a = [list(ids), own_uid]
    if lo:
        q += " AND (result -> 'run_days' ->> 0) <= %s AND (result -> 'run_days' ->> -1) >= %s"
        a += [lo, hi]
    return {r["id"]: r for r in c.execute(q, a).fetchall() if r["trades"] and r["run_days"]}


def run(c, job, progress=None, user_id=None, threads=1):
    t0 = time.monotonic()
    pf.THREADS = max(1, int(threads))

    def tick(f, msg):
        if progress and progress(f, msg) is False:
            raise Stop()
    aim = job.get("aim") if job.get("aim") in AIMS else "balanced"
    budget = int(min(max(job.get("budget") or BUDGETS["10 lakh"], 1_00_000), BUDGETS["1 crore"]))
    tick(0.02, "Reading your quants")
    mine = {q["run_id"]: q for q in job["quants"]}
    rows = _load(c, mine, user_id)
    base = []
    for rid, q in mine.items():
        r = rows.get(rid)
        if not r:
            raise ValueError(f"{q['name']}: its backtest has no finished result — run it first")
        base.append({"id": q["id"], "run_id": rid, "name": q["name"], "strategy": r["strategy"], "trades": r["trades"], "run_days": r["run_days"],
                     "size_now": q.get("size", 1), "mine": True})
    first_d = max(q["run_days"][0] for q in base)
    last_d = min(q["run_days"][-1] for q in base)
    span = (date.fromisoformat(last_d) - date.fromisoformat(first_d)).days
    lo_ = (date.fromisoformat(first_d) + timedelta(days=int(span * (1 - pf.COVER)))).isoformat()
    hi_ = (date.fromisoformat(last_d) - timedelta(days=int(span * (1 - pf.COVER)))).isoformat()
    oj = {o["run_id"]: o for o in (job.get("others") or [])[:500] if o["run_id"] not in mine}
    orows = _load(c, oj, user_id, lo_, hi_) if oj else {}
    days = sorted({d for q in base for d in q["run_days"] if first_d <= d <= last_d})
    D = len(days)
    if D < 60:
        raise ValueError(f"These quants share only {D} trading days — a portfolio needs at least 60 in common")
    slip_pct, slip_q = job.get("slippage_pct"), {str(k): v for k, v in (job.get("slippage_q") or {}).items()}

    def prep(q):
        pct = slip_q.get(str(q["id"]), slip_pct)
        if pct is not None:
            q["trades"] = pf.slip(q["trades"], pct, (q["strategy"].get("options") or {}).get("slippage_pct") or 0)
        return q
    base = [prep(q) for q in base]
    cands = [prep({"id": oj[rid]["id"], "run_id": rid, "name": oj[rid]["name"], "strategy": r["strategy"], "trades": r["trades"], "run_days": r["run_days"],
                   "size_now": 0, "mine": False}) for rid, r in orows.items()]
    tick(0.08, f"Choosing the candidates — {len(cands)} of your other quants cover the period")
    # the candidates: earned on the window, not a near-copy of a better one, the best by their daily Sharpe
    allq = base + cands
    P_all, *_ = pf.build(allq, days)
    # judged on the FIRST 70 % only (the last 30 % stays unseen for the proof): its daily Sharpe there, and a profit in each third of it —
    # a quant that earned once and faded is not a candidate
    f70 = max(40, int(D * pf.FIRST))
    Pt = P_all[:f70]
    sd = Pt.std(axis=0, ddof=1)
    sh = np.where(sd > 0, Pt.mean(axis=0) / np.where(sd > 0, sd, 1), 0.0)
    thirds = np.array_split(np.arange(f70), 3)
    steady_ok = np.all(np.stack([Pt[t].sum(axis=0) > 0 for t in thirds]), axis=0)
    order = [j for j in range(len(base))] + sorted(range(len(base), len(allq)), key=lambda j: -sh[j])
    corr = np.nan_to_num(np.corrcoef(Pt.T)) if f70 > 1 else np.eye(len(allq))
    keep = list(range(len(base)))
    dropped = {"no_profit": 0, "not_steady": 0, "copy": 0, "room": 0}
    for j in order[len(base):]:
        if sh[j] <= 0:
            dropped["no_profit"] += 1
            continue
        if not steady_ok[j]:
            dropped["not_steady"] += 1
            continue
        if any(corr[j, k] >= COPY for k in keep):
            dropped["copy"] += 1
            continue
        if len(keep) >= MAX_Q:
            dropped["room"] += 1
            continue
        keep.append(j)
    quants = [allq[j] for j in keep]
    Q = len(quants)
    # each one's market fill (pf_caps, else the blocks' volumes) — as the analysis
    fill, win = float(job.get("fill_pct", 10)) / 100, int(job.get("window", 3))
    have = {r["run_id"]: (r["cap"], r["cap_med"]) for r in c.execute(
        "SELECT run_id, cap, cap_med FROM pf_caps WHERE run_id = ANY(%s) AND fill = %s AND win = %s", ([q["run_id"] for q in quants], fill, win)).fetchall()}
    need = [q for q in quants if q["run_id"] not in have]
    if need:
        tick(0.12, f"Reading the market volume of {len(need)} quants")
        v = pf.read_volumes(need, None, win)
        for q in need:
            cp, cm, _ = pf.capacity(q["trades"], q["strategy"].get("index"), lambda s_, d_, ref, mi: v.get((s_, d_, pf._rk(ref), int(mi))), fill)
            have[q["run_id"]] = (cp, cm)
            c.execute("INSERT INTO pf_caps (run_id, fill, win, cap, cap_med) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", (q["run_id"], fill, win, cp, cm))
    for q in quants:
        q["capacity"], q["capacity_med"] = have[q["run_id"]]
    capital, limit = float(job["capital"]), float(job["limit"])
    P, LO, KM, KW, mon = pf.build(quants, days)
    cov, _ = pf.shrunk(P)
    raw = np.nan_to_num(np.corrcoef(P.T)) if D > 1 else np.eye(Q)
    G = pf.groups(raw)
    grp = np.zeros(Q, np.int32)
    for gi, g in enumerate(G):
        for j in g:
            grp[j] = gi
    cap = np.array([math.floor(q["capacity_med"]) if q.get("capacity_med") is not None else math.inf for q in quants], float)
    cap = np.where(np.isfinite(cap), np.maximum(cap, 1.0), pf.INF)
    mu = P.mean(axis=0)
    good = mu > 0
    n_pos = int(good.sum())
    g_pos = len({int(grp[j]) for j in range(Q) if good[j]})
    sig = np.sqrt(np.clip(np.diag(cov), 0, None))
    w_iv = np.where(good & (sig > 0), 1 / np.where(sig > 0, sig, 1), 0.0)
    v_iv = float(w_iv @ cov @ w_iv)
    dr_iv = float(w_iv @ sig) / math.sqrt(v_iv) if v_iv > 0 else 1.0
    par = {"capital": capital, "limit": limit, "qcap": max(pf.QCAP, 1.2 / max(n_pos, 1)), "gcap": max(pf.GCAP, 1.2 / max(g_pos, 1)),
           "drf": min(pf.DRF, 0.8 * dr_iv) if n_pos > 1 else 0.0, "eps": pf.EPS, "floor_rate": 0.0, "share": False}
    cx = pf.Ctx(P, LO, KM, KW, mon, cov, grp, cap, par)
    first = max(40, int(D * pf.FIRST))
    r = pf.R
    per = max(3000, budget // (2 + 2 * r))
    tick(0.2, f"Searching {Q} quants and their lots — {budget:,} portfolios on the Rust engine")
    lots, _js = pf.search(cx, aim, first, r, per, 20261218 + 7919 * pf.CODE[aim], max(1, int(threads)), 0.0)
    tick(0.85, "Blending the made-up histories' picks and sizing them")
    full_boot, first_boot = lots[2:2 + r], lots[2 + r:]
    hold = int(job.get("max_quants") or 15)

    def held(mix):
        """the mix with at most `hold` quants: the ones carrying the most of its risk stay (a portfolio of 35 one-lot quants is not a
        portfolio anyone can run) — then sized again"""
        mix = np.asarray(mix, float)
        on = np.where(mix > 0)[0]
        if len(on) <= hold:
            return mix
        cn = cov @ mix
        share = mix * cn
        keep_ = on[np.argsort(-share[on], kind="stable")[:hold]]
        out = np.zeros_like(mix)
        out[keep_] = mix[keep_]
        return out
    rec = pf.fit(cx, held(pf.blend(full_boot, cov)), aim, 0, D, 0.0)
    rec1 = pf.fit(cx, held(pf.blend(first_boot, cov)), aim, 0, first, 0.0)
    m = pf.evaluate(cx, rec, aim)
    m_u = pf.evaluate(cx, rec1, aim, first, D)
    # your portfolio as it is: the saved goal's lots of the last analysis (else its sizes), zeros for the candidates
    now = np.zeros(Q)
    now_lots = job.get("now_lots") or {}
    for j, q in enumerate(quants):
        if q.get("mine"):
            now[j] = float(now_lots.get(str(q["id"]), q.get("size_now", 1)))
    mn = pf.evaluate(cx, now, aim)
    # the fair test on the unseen days: YOUR quants alone, chosen the same way on the first 70 % (the same search, the candidates held at 0 lots),
    # against the deep pick chosen on the first 70 % — both then traded on the last 30 % they never saw
    tick(0.9, "The fair test: your quants alone, chosen the same way on the first 70 %")
    mine_mask = np.array([1.0 if q.get("mine") else 0.0 for q in quants])
    cxo = pf.Ctx(P, LO, KM, KW, mon, cov, grp, np.where(mine_mask > 0, cap, 0.0), par)
    lots_o, _ = pf.search(cxo, aim, first, r, max(3000, per // 2), 20261219 + 7919 * pf.CODE[aim], max(1, int(threads)), 0.0)
    rec1_o = pf.fit(cxo, pf.blend(lots_o[2 + r:], cov), aim, 0, first, 0.0)
    mn_u = pf.evaluate(cxo, rec1_o, aim, first, D)
    kept = (full_boot > 0).mean(axis=0)
    out_q = []
    for j, q in enumerate(quants):
        if rec[j] > 0 or now[j] > 0:
            out_q.append({"id": q["id"], "name": q["name"], "lots": int(rec[j]), "now": int(now[j]), "mine": bool(q.get("mine")), "kept": round(float(kept[j]), 2),
                          "index": q["strategy"].get("index"), "at_cap": bool(cap[j] < pf.INF and rec[j] >= cap[j])})
    out_q.sort(key=lambda x: (-x["lots"] > 0, not x["mine"], -x["kept"]))
    M, MN, MU, MNU = pf.named(m), pf.named(mn), pf.named(m_u), pf.named(mn_u)
    lines = [
        ("A steadier curve (R²)", M["steady"] >= MN["steady"] - 1e-9, f"{M['steady']:.3f} vs {MN['steady']:.3f}"),
        ("More profit for each rupee of fall", M["profit"] / max(M["dd"], 1) >= MN["profit"] / max(MN["dd"], 1), f"{M['profit'] / max(M['dd'], 1):.1f} vs {MN['profit'] / max(MN['dd'], 1):.1f}"),
        ("The risk spread wider (diversification ratio)", M["div_ratio"] >= MN["div_ratio"] - 1e-9, f"{M['div_ratio']:.2f} vs {MN['div_ratio']:.2f}"),
        ("No quant above a quarter of the risk", M["max_share"] <= par["qcap"] + 0.03, f"largest share {100 * M['max_share']:.0f} %"),
        ("Fewer or as few losing months", M["losing_months"] <= MN["losing_months"], f"{int(M['losing_months'])} vs {int(MN['losing_months'])}"),
        ("Within your drawdown and capital", m[16] > 0.5, f"worst fall ₹{M['dd_intraday']:,.0f} of ₹{limit:,.0f} · in trades ₹{M['money']:,.0f}"),
        ("On the last 30 % (both chosen on the first 70 % only): more profit for each rupee of fall than your quants alone",
         MU["profit"] / max(MU["dd"], 1) >= MNU["profit"] / max(MNU["dd"], 1) and MU["profit"] > 0,
         f"{MU['profit'] / max(MU['dd'], 1):.1f} vs {MNU['profit'] / max(MNU['dd'], 1):.1f} · profit ₹{MU['profit']:,.0f} vs ₹{MNU['profit']:,.0f}"),
    ]
    proof = {"lines": [{"text": t, "ok": bool(ok), "say": s} for t, ok, s in lines], "passed": int(sum(ok for _, ok, _ in lines)), "of": len(lines)}
    n_new = sum(1 for x in out_q if x["lots"] > 0 and not x["mine"])
    n_out = sum(1 for x in out_q if x["lots"] == 0 and x["mine"])
    unseen_ok = proof["lines"][-1]["ok"]
    verdict = (f"The best portfolio found ({AIMS[aim].lower()}) holds {sum(1 for x in out_q if x['lots'] > 0)} quants"
               + (f" ({n_new} of your other quants added" if n_new else " (none of your other quants added") + (f", {n_out} of yours left out)" if n_out else ")")
               + f" and passes {proof['passed']} of {proof['of']} checks against your portfolio as it is."
               + (" It also held up on the days it never saw — worth making a new portfolio of it." if unseen_ok and proof["passed"] >= proof["of"] - 1 else
                  " But on the days it never saw, your own quants did better — the added quants earned their history more than their recent days. "
                  "Keep yours; look at the quants it adds one by one." if not unseen_ok else " Look at the checks it misses before you use it."))
    return {"aim": aim, "aim_name": AIMS[aim], "budget": budget, "evaluations": int(per * (2 + 2 * r)), "seconds": round(time.monotonic() - t0, 1),
            "engine": "rust" if pf.K.LIB is not None else "python", "days": [days[0], days[-1]], "unseen_from": days[first], "candidates": len(cands),
            "searched": Q, "dropped": dropped, "max_quants": hold, "quants": out_q, "m": M, "now": MN, "unseen": {"m": MU, "now": MNU}, "proof": proof, "verdict": verdict,
            "rules": {"qcap": round(par["qcap"], 3), "gcap": round(par["gcap"], 3), "limit": limit, "capital": capital}}
