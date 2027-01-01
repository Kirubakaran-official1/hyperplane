"""The optimization's comparison at the slippage of the quant's own page (owner 2026-12-26: "the actual P&L is 1,83,280 … on its mutation it
shows a lesser value").

An optimization judges every setting after slippage (step by step: 1 % on every buy and sell, unasked), the quant's page shows the quant's own
(mostly none). Both were right — the same 97 trades: 1,83,280 − 65,856.6 = 1,17,423.4 — but the page said nothing, so the old quant's profit
looked wrong. attach() works the quant and EVERY setting the page shows (the ranking's 100 too: "the bottom table is not yet resolved") out once more,
as ordinary runs, at the quant's own slippage:

  rep["plain"] = {"slip": the quant's own, "judged": the search's, "current": {all, is, oos, prev, recent, fade}, "cur_equity": [[day, cum]],
                  "rows": [{"combo", all, is, oos, prev, recent, fade, holds, beats, "curve"}], "full": every row is there,
                  "mc" / "mc_now": Monte Carlo of the recommended setting / the quant now, "hall": the mutation's other quants (genmut.hall's order),
                  "stages" / "from": step by step's numbers (only where the step's quant is known: st["_q"], taken out of the report here)}

The search, its ranking and its choice stay after slippage. Nothing is attached when both slippages are the same — or when the quant run again at the
search's slippage does not give the report's own numbers to the last digit ("why" says so): a wrong table is worse than none."""
import copy
import time

import numpy as np

from . import optimise as O, years as Y
from .sim import Run
from .strategy import Invalid, normalize


SECONDS = 180                                                      # at most this long: a row not reached keeps the page's ranking after slippage


def _slip(q, v=None):
    q = copy.deepcopy(q)
    if v is not None:
        q.setdefault("options", {})["slippage_pct"] = v
    return q


def _of(q):
    return float((q.get("options") or {}).get("slippage_pct") or 0)


def attach(job, rep, mk, lot, own):
    """own = the slippage of the quant's page. → rep["plain"] or None"""
    stages = (rep.get("steps") or {}).get("stages") or []
    qs = [st.pop("_q", None) for st in stages]                     # (never kept in the report: a quant each)
    au = rep.get("auto") or {}
    base, knobs = au.get("base") or job["base"], au.get("knobs") if au.get("base") else job.get("knobs") or []
    judged = _of(job["base"])
    cur = (rep.get("current") or {}).get("all")
    if not cur or not rep.get("top") or abs(judged - own) < 1e-9 or _of(base) != judged:
        return None
    S = O.Search({"base": base, "knobs": [], "goals": [], "target": "profit", "min_trades": 1, "oos_pct": job["oos_pct"], "recent_pct": rep.get("recent_pct"),
                  "method": "grid", "budget": 1, "no_unseen_fade": job.get("no_unseen_fade"), "aim": job.get("aim")}, mk, lot)
    te = rep.get("top_equity") or {}
    if te.get("days") and te["days"] != S.days or rep.get("split_day") != S.days[S.split]:
        return {"why": "other days"}
    D, NF = len(S.days), O.NF

    def work(q):
        di, p = S.counted(Run(normalize(q), mk, lot, cache=S.cache, lean=True).run())
        r = S.row(di, p)
        cm, tr = np.cumsum(np.bincount(di, weights=p, minlength=D)), np.bincount(di, minlength=D) > 0
        d = lambda a: O.dic(r[a:a + NF])                                                    # noqa: E731
        x = {"all": d(2 * NF), "is": d(0), "oos": d(NF), "prev": d(S.ro), "recent": d(S.ro + NF), "fade": S.tags(r)[0]}
        return x, [[i, round(float(cm[i]), 2)] for i in range(D) if tr[i]], di, p

    def thin(line):                                                # the ranking's small lines: as optimise.lines (first, last, highest, lowest)
        if len(line) <= O.LINE_POINTS:
            return line
        v = np.array([y for _, y in line])
        ix = np.unique(np.concatenate([np.linspace(0, len(v) - 1, O.LINE_POINTS - 2).round().astype(int), [int(np.argmax(v)), int(np.argmin(v))]]))
        return [line[i] for i in ix]

    def brief(x, di, p):                                           # a step's row (steps._brief), its worst year on the same trades
        a, b = Y.spans(S.days, S.split)
        yr = [float(p[(di >= i) & (di < j)].sum()) for _, i, j in [*a, *b]]
        al = x["all"]
        return {"profit": al["profit"], "kelly": al["kelly"], "trades": al["trades"], "max_dd": al["max_dd"], "oos": x["oos"]["profit"], "worst": round(min(yr), 2) if yr else None}

    now = job.get("cur_base") or job["base"]
    if work(now)[0]["all"] != cur:
        return {"why": "the quant run again is not the report's"}
    t0 = time.monotonic()
    a, eq, di0, p0 = work(_slip(now, own))
    out = {"slip": own, "judged": judged, "current": a, "cur_equity": eq, "mc_now": O.monte_carlo(p0, np.random.default_rng(7))}
    sm0 = rep.get("summary") or {}
    foc, must, tg = sm0.get("focus"), sm0.get("must"), sm0.get("tg")
    rob = (rep.get("summary") or {}).get("robust")
    pick = rob or rep["top"][0]
    rows, seen, full = [], set(), True
    whole = {tuple(c["combo"]) for c in te.get("curves") or []}
    for c in [*([rob] if rob else []), *(te.get("curves") or []), *(x for x in rep.get("top") or [] if x.get("ok"))]:
        k = tuple(c["combo"])
        if k in seen:
            continue
        seen.add(k)
        if time.monotonic() - t0 > SECONDS:
            full = False
            break
        try:
            x, line, di, p = work(_slip(O.apply(base, knobs, k), own))
        except Invalid:
            full = False
            continue
        x["holds"] = O.holds(x["is"], x["oos"])
        x["whole"] = bool(O.wins(foc, must, lambda n, x=x: x["all"][n], lambda n: a["all"][n], tg))
        x["beats"] = x["whole"] and not x["fade"]
        rows.append({"combo": list(c["combo"]), **x, "curve": line if k in whole else thin(line)})
        if k == tuple(pick["combo"]):
            out["mc"] = O.monte_carlo(p, np.random.default_rng(7))
            last = brief(x, di, p)
    out.update(rows=rows, full=full)
    hall = (rep.get("genmut") or {}).get("hall") or []
    if hall:                                                       # the mutation's other quants: whole quants of their own
        out["hall"] = []
        for h in hall:
            try:
                x = work(_slip(h["quant"], own))[0]
                out["hall"].append({"profit": x["all"]["profit"], "is_profit": x["is"]["profit"], "oos_profit": x["oos"]["profit"], "max_dd": x["all"]["max_dd"],
                                    "kelly": x["all"]["kelly"], "trades": x["all"]["trades"]})
            except Invalid:
                out["hall"].append(None)
    if stages:
        out["from"], out["stages"] = brief(a, di0, p0), {}
        kept = [st for st in stages if st.get("kept")]
        for st, q in zip(stages, qs):
            if q is not None:
                x, _, di, p = work(_slip(q, own))
                out["stages"][str(st["step"])] = brief(x, di, p)
            elif kept and st is kept[-1] and "mc" in out:          # the last kept step = the recommended setting
                out["stages"][str(st["step"])] = last
    return out
