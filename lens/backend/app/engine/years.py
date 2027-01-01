"""The worst-year test (owner 2026-12-26: "a quant must survive its worst year").

A quant is re-run after slippage (1 % on every fill when it buys one side, 0.5 % else — or its own, when that is more) and its profit is
added up per calendar year. A year with fewer than PART days counts with its neighbour (a few weeks are no year).

  grade 2  every year made money
  grade 1  a year lost, but no year lost more than the worst year of the quant now
  grade 0  its worst year is worse than the quant now's

The choice between settings reads the RANKED days only (learned); the unseen days' years are shown beside them, never used to choose —
one hidden year is no exam (2025 / 2026, 25 Dec), so several years are always read together."""
import copy
import os

ON = os.environ.get("LENS_YEARS", "1") != "0"      # 0 = only shown, never chooses (tests)
PART = 60                       # trading days: fewer = joined to the year beside it
TRY = 24                        # the settings looked at, best first
SECONDS = 60                    # … for at most this long


def slip_for(s):
    """the slippage a quant is judged at: 1 % when every leg buys and all are the same side (a CE or a PE buy), else 0.5 %; never under its own"""
    legs = [g for c in s.get("cases") or [] for g in c.get("legs") or []]
    one = bool(legs) and all(g.get("action") == "buy" for g in legs) and len({g.get("cp") for g in legs}) == 1
    own = float((s.get("options") or {}).get("slippage_pct") or 0)
    from ..session import is_delta
    if is_delta(s.get("index")) and legs and all(g.get("segment") != "option" for g in legs):
        from ..delta import cost_pct                               # a perpetual's own cost (fee + gap), not an option's 0.5 – 1 %
        return max(cost_pct(s["index"]), own)
    return max(1.0 if one else 0.5, own)


def spans(days, split=None):
    """[(name, first day index, after the last)] of the calendar years in days[0 : split] and, apart, days[split :]"""
    def cut(a, b):
        out = []
        for i in range(a, b):
            y = str(days[i])[:4]
            if out and out[-1][0] == y:
                out[-1][2] = i + 1
            else:
                out.append([y, i, i + 1])
        k = 0
        while len(out) > 1 and k < len(out):                       # a part of a year joins its neighbour (the shorter one beside it)
            if out[k][2] - out[k][1] >= PART:
                k += 1
                continue
            j = 1 if k == 0 else k - 1 if k == len(out) - 1 or out[k - 1][2] - out[k - 1][1] <= out[k + 1][2] - out[k + 1][1] else k + 1
            a_, b_ = min(k, j), max(k, j)
            out[a_] = [f"{out[a_][0][:4]} – {out[b_][0][-4:]}", out[a_][1], out[b_][2]]
            out.pop(b_)
            k = 0
        return [tuple(x) for x in out]
    n = len(days)
    return cut(0, n if split is None else split), ([] if split is None or split >= n else cut(split, n))


def of(S, strategy):
    """a quant's years after slippage on the search's market → {"slip", "learned": [[name, profit, trades]], "unseen": [...]} — None: no valid quant"""
    from .sim import Run
    from .strategy import Invalid, normalize
    q = copy.deepcopy(strategy)
    q["options"] = {**(q.get("options") or {}), "slippage_pct": slip_for(q)}
    try:
        di, p = S.counted(Run(normalize(q), S.mk, S.lot, cache=S.cache, lean=True).run())
    except Invalid:
        return None
    a, b = spans(S.days, S.split)
    f = lambda sp: [[y, round(float(p[(di >= i) & (di < j)].sum()), 2), int(((di >= i) & (di < j)).sum())] for y, i, j in sp]      # noqa: E731
    return {"slip": q["options"]["slippage_pct"], "learned": f(a), "unseen": f(b)}


def worst(y, every=False):
    """the worst year's profit — on the ranked days, or (every) over all"""
    v = [x[1] for x in (y or {}).get("learned") or []] + ([x[1] for x in (y or {}).get("unseen") or []] if every else [])
    return min(v) if v else 0.0


def grade(y, now, every=False):
    if y is None:
        return -1
    w = worst(y, every)
    return 2 if w > 0 else 1 if now is not None and w >= worst(now, every) else 0


def choose(S, combos, apply_):
    """the first of combos (best first) with the best grade → (its place, its years, the quant now's, how many were looked at)"""
    import time
    t0 = time.monotonic()
    now = of(S, S.job.get("cur_base") or S.job.get("year_now") or S.base)
    got = (0, None, -2)
    n = 0
    for k, c in enumerate(combos[:TRY if ON else 1]):
        if n and time.monotonic() - t0 > SECONDS:
            break
        y = of(S, apply_(c))
        n += 1
        g = grade(y, now)
        if g > got[2]:
            got = (k, y, g)
        if g == 2:
            break
    return got[0], got[1], now, n


def result(y, now, tried):
    """what the report keeps"""
    return y and {**y, "now": now, "grade": grade(y, now), "worst": round(worst(y, True), 2), "tried": tried,
                  "up": sum(1 for x in y["learned"] + y["unseen"] if x[1] > 0), "of": len(y["learned"]) + len(y["unseen"])}
