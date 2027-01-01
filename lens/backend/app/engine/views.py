"""The output's lists of up to 1,000 settings (owner 2026-12-27: "we do up to 1 crore permutations but only 100 are visible in the final report —
bring 1000 in the output as the table with the different categories … requested is the default one … one better tab called unseen based output").

Every setting tested is ranked; the report itself keeps only the ranking's first 100. build() takes, from the same tested settings:

  req     Requested          the ranking exactly as it is (its first 1,000)
  unseen  Unseen days        the best on the days never used to choose: Kelly and profit there 35 % each, a small worst fall 20 %, Sharpe 10 %
  steady  No recent fade     the unseen days earn at least 80 % of the ranked days' pace, the most profit first
  profit  More profit        the most profit over the whole period
  kelly   Higher Kelly       the highest Kelly         } among the settings that keep at least half of the quant now's profit
  drawdown Less drawdown     the smallest worst fall   }

All but "req" are taken from every setting with enough trades that is realistic and follows the timeframe rule — better than now or not, faded or not —
and show settings with the same result once. The rows are the search's own (every number the very one the ranking uses). They are kept beside the
result (table opt_views, one gzip a list, runner.optimise_job), never in it: the result is read on every look at the page. add_own() works the same
settings out at the slippage of the quant's own page, on the Rust sweep. Nothing here changes what the search finds or recommends."""
import gzip
import json
import time

import numpy as np

from . import core, optimise as O

N = 1000                                                           # settings a list
LINE = 60                                                          # points of a row's small line
ORDER = ("req", "unseen", "steady", "profit", "kelly", "drawdown")
OWN_SECONDS = 150                                                  # at most this long for the numbers at the quant page's own slippage
PART = 500                                                         # settings a call of the sweep (their trades in memory)


def _best(ix, keys, same, n):
    """the first n of ix by keys (the first decides, higher = better), settings with the same numbers `same` only once"""
    k, out, m = 40 * n, [], len(ix)
    while True:
        if k >= m:
            c = ix
        else:
            x = keys[0][ix]
            c = ix[x >= np.partition(x, m - k)[m - k]]             # (every tie of the last place too: the same on every computer)
        o = c[np.lexsort([-y[c] for y in reversed(keys)])]
        seen, out = set(), []
        for i, sig in zip(o.tolist(), zip(*[s[o].tolist() for s in same])):
            if sig not in seen:
                seen.add(sig)
                out.append(i)
                if len(out) >= n:
                    return out
        if k >= m:
            return out
        k *= 12


def thin(di, pnl, D):
    """a small line: the running profit on its traded days, at most LINE points (the first, the last, the highest, the lowest always)"""
    cm, tr = np.cumsum(np.bincount(di, weights=pnl, minlength=D)), np.flatnonzero(np.bincount(di, minlength=D) > 0)
    if len(tr) > LINE:
        v = cm[tr]
        tr = tr[np.unique(np.concatenate([np.linspace(0, len(v) - 1, LINE - 2).round().astype(int), [int(np.argmax(v)), int(np.argmin(v))]]))]
    return [[int(i), int(round(float(cm[i])))] for i in tr]


def _nums(S, r):
    """a row's numbers as the page reads them"""
    ro, pf = S.ro, O.FIELDS.index("profit")
    d = {"is": O.dic(r[:O.NF]), "oos": O.dic(r[O.NF:2 * O.NF]), "all": O.dic(r[2 * O.NF:3 * O.NF]),
         "prev": {"profit": round(float(r[ro + pf]), 2)}, "recent": {"profit": round(float(r[ro + O.NF + pf]), 2)}}
    d["holds"] = O.holds(d["is"], d["oos"])
    return d


def _run(S, plan, combos, threads, until=None):
    """settings on the sweep's threads → {combo: (row, trades)} (missing: not worked out in time / no sweep)"""
    out = {}
    if plan is None:
        return out
    for part in plan.batches(combos, PART):
        if until is not None and time.monotonic() > until:
            break
        got = plan.many_any(part, rows=True, trades=True, threads=threads)
        if got is False:
            break
        for c, v in got.items():
            if v is not None:
                out[c] = (v[0], v[1])
    return out


def build(S, combos, M, ok, free, tg, order, is_t, oos_t, n=N):
    """the lists of a finished search, while its sweep plan is alive → {key: {"total", "rows": [...]}, …} (finish() adds the robustness)"""
    F, NF = O.FIELDS.index, O.NF
    col = lambda part, k: O.M_col(M, part * NF + F(k))                                     # noqa: E731
    have = lambda part, k: getattr(M, "vmap", None) is None or part * NF + F(k) in M.vmap  # noqa: E731
    P2, K2, D2, T2, P1 = col(2, "profit"), col(2, "kelly"), col(2, "max_dd"), col(2, "trades"), col(1, "profit")
    same = (P2, T2, D2)
    lists, total = {}, {}

    def put(key, mask, keys):
        ix = np.flatnonzero(mask)
        total[key] = int(len(ix))
        lists[key] = _best(ix, keys, same, n) if len(ix) else []
    if len(P2) > 500_000 and O._mem_free() < 100 * len(P2) + 2e8:  # (a very large search on a small machine: only the ranking itself)
        free = np.zeros(len(P2), bool)
    v = order[ok[order]]
    total["req"], lists["req"] = int(len(v)), [int(i) for i in v[:n]]
    pos = free & (P2 > 0)
    cur = S.cur
    if all(have(1, k) for k in ("trades", "kelly", "max_dd", "sharpe")):
        T1 = col(1, "trades")
        least = max(5.0, 0.25 * float(cur[NF + F("trades")]) if cur is not None else 0.0)   # (one lucky trade is no unseen result)
        u = np.flatnonzero(pos & (P1 > 0) & (T1 >= least))
        x = np.full(len(P2), -np.inf)
        if len(u):
            x[u] = (0.35 * O.pct(col(1, "kelly")[u]) + 0.35 * O.pct(P1[u]) + 0.2 * O.pct(-col(1, "max_dd")[u]) + 0.1 * O.pct(col(1, "sharpe")[u]))
        m = np.zeros(len(P2), bool)
        m[u] = True
        put("unseen", m, (x, P2))
        del x, m, u, T1
    put("steady", pos & ~np.asarray(S.unseen_fades(M), bool), (P2, -D2))
    put("profit", pos, (P2, -D2))
    keep = pos & (P2 >= 0.5 * float(cur[2 * NF + F("profit")])) if cur is not None else pos
    put("kelly", keep, (K2, P2))
    put("drawdown", keep, (-D2, P2))
    del keep, pos
    # the rows: every setting once, whichever lists it is in — with its line, on the sweep; without a sweep only what the store holds
    ids = list(dict.fromkeys(i for k in ORDER for i in lists.get(k) or []))
    cb = {i: tuple(int(x) for x in combos[i]) for i in ids}
    got = _run(S, getattr(S, "_plan", None), [cb[i] for i in ids], core.THREADS)
    rows, D = {}, len(S.days)
    lean = getattr(M, "vmap", None) is not None
    for i in ids:
        g = got.get(cb[i])
        if g is None and lean:
            continue
        r = g[0] if g else M[i]
        d = _nums(S, r)
        if S.goals:
            d["is"]["score"], d["oos"]["score"] = (float(is_t[i]), float(oos_t[i])) if ok[i] else (None, None)
        rows[i] = {"combo": list(cb[i]), "ok": True, **d, "fade": bool(tg[i, 0]), "beats": bool(tg[i, 1]), "whole": S.whole(r),
                   "ufade": bool(S.unseen_fades(r)), **({"curve": thin(*g[1], D)} if g and g[1] else {})}
        if S.refd and g and g[1]:                                  # (the non-correlated finder: how much it moves with the reference quants)
            from .auto import corr_two
            dl = np.bincount(g[1][0], weights=g[1][1], minlength=D).astype(np.float64)
            rows[i]["corr"] = round(max(corr_two(dl[:S.split], x[:S.split]) for x in S.refd), 3)
    return {"_rows": rows, "_lists": lists, "total": total}


def finish(V, R, days):
    """the robustness of each setting (worked out after the plan was let go) → {key: {"total", "rows"}}"""
    rows, out = V["_rows"], {}
    for i, r in rows.items():
        if len(R) and not np.isnan(R[i]):
            r["robust"] = {"score": float(R[i])}
    for k in ORDER:
        if k in V["_lists"]:
            out[k] = {"total": V["total"][k], "days": days, "rows": [rows[i] for i in V["_lists"][k] if i in rows]}
    return out


def add_own(job, rep, views, mk, lot, own, cores=1, keep=0):
    """the same settings at the slippage of the quant's own page (engine/plain.py does the ranking's first 100 one by one; these are thousands: a
    second sweep plan at that slippage, checked against the Python engine as every plan) → row["own"]. In OWN_SECONDS: what was not reached
    keeps only the numbers the search judged by (the page says after which slippage)"""
    from . import sweep
    from .sim import Run
    from .strategy import normalize
    au = rep.get("auto") or {}
    base, knobs = au.get("base") or job["base"], au.get("knobs") if au.get("base") else job.get("knobs") or []
    slip = lambda q: {**q, "options": {**(q.get("options") or {}), "slippage_pct": own}}    # noqa: E731
    if abs(float((base.get("options") or {}).get("slippage_pct") or 0) - own) < 1e-9 or not core.on() or not knobs:
        return 0
    rows = {}
    for v in views.values():
        for r in v["rows"]:
            rows.setdefault(tuple(r["combo"]), []).append(r)
    t0, plan, now = time.monotonic(), None, job.get("cur_base") or job["base"]
    j = {**{k: job[k] for k in ("goals", "goal_targets", "focus", "must", "recent_pct", "no_unseen_fade", "aim") if k in job}, "base": slip(base), "knobs": knobs,
         "target": "profit", "min_trades": 1, "oos_pct": job["oos_pct"], "method": "grid", "budget": 1, "check_n": 16}
    S = O.Search(j, mk, lot)
    mk._nat_off = False                                            # (a large search let the option chains go: read again for this)
    mk.keep(keep)
    try:
        if keep:
            mk.keep_all()
        S.counted(Run(normalize(slip(base)), mk, lot, cache=S.cache, lean=True).run())      # (its indicators kept for every setting)
        S.cache.pin()
        S.cur = S.row(*S.counted(Run(normalize(slip(now)), mk, lot, lean=True).run()))
        S.load_cores = cores
        plan = sweep.plan_for(S)
        if plan is None:
            print(f"views: no numbers at the page's own slippage — {getattr(S, 'sweep_off', '?')}", flush=True)
            return 0
        got, D = _run(S, plan, list(rows), cores, until=t0 + OWN_SECONDS), len(S.days)
        for c, (r, t) in got.items():
            fade, beats = S.tags(r)
            o = {**_nums(S, r), "fade": fade, "beats": beats, "whole": S.whole(r), "ufade": bool(S.unseen_fades(r)), **({"curve": thin(*t, D)} if t else {})}
            for x in rows[c]:
                x["own"] = o
        return len(got)
    finally:
        mk.keep(0)
        if plan is not None:
            plan.free()
            plan.keep = []
        mk._kept.clear()
        mk.__dict__.pop("_nat", None)


def pack(v, **more):
    """one list as the page gets it: gzip JSON, sent as it is"""
    return gzip.compress(json.dumps({**more, **v}, separators=(",", ":")).encode(), 6)
