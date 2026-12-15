"""The timeframe rule (owner 2026-12-15: "a timeframe selector in the templates, the optimization and the mutation — if I choose 80 % same
timeframe and 20 % different, it must follow that; today every indicator has a different timeframe — that becomes curve fitting … the most
different timeframes can lose the validity of the alpha"; a check box, and when ticked a slider "same timeframe", 80 % by default).

The share = of the indicators a quant's conditions read (entry, exit, adjustments — through Math / Previous value / Signal too), the share on
their most common candle interval. Day-based ones (CPR, yesterday's candle, a candle at a time) have no interval and Math / Previous value /
Signal items are formulas, so neither counts. A quant passes when its share is at least the setting — or at least the quant's own share as it
was (a quant that already mixes more never mixes more than it does now)."""
import numpy as np

from .indicators import DAILY

FORMULA = ("math", "prev", "signal")


def _counted(s):
    """[(index in indicators, its interval)] of the indicators the conditions read that have an interval"""
    from .auto import used_ids
    used = used_ids(s)
    return [(i, int(x.get("tf") or 1)) for i, x in enumerate(s.get("indicators") or [])
            if x["id"] in used and x.get("type") not in FORMULA and x.get("type") not in DAILY]


def share(s):
    """→ (the most common interval, its share 0 … 1, how many indicators counted); a quant with none → (None, 1.0, 0)"""
    tfs = [tf for _, tf in _counted(s)]
    if not tfs:
        return None, 1.0, 0
    vals, cnt = np.unique(tfs, return_counts=True)
    k = int(np.argmax(cnt))
    return int(vals[k]), float(cnt[k]) / len(tfs), len(tfs)


def ok(s, pct, floor=None):
    """does the quant keep the rule? pct = the share asked (50 – 100); floor = the starting quant's own share"""
    if not pct:
        return True
    sh = share(s)[1]
    return sh >= pct / 100.0 - 1e-9 or (floor is not None and sh >= floor - 1e-9)


def rule(base, pct):
    """the rule for a search started from `base` → {"pct", "floor", "main"} (None when off)"""
    if not pct:
        return None
    main, sh, n = share(base)
    return {"pct": float(pct), "floor": sh, "main": main}


def mask(base, knobs, combos, r):
    """the grid's settings that keep the rule (a bool per row of combos): the knobs that set an indicator's interval change the share; any
    other knob leaves it as the base has it"""
    n = len(combos)
    if not r or not n:
        return np.ones(n, bool)
    cnt = _counted(base)
    if not cnt:
        return np.ones(n, bool)
    cols = []
    for i, tf in cnt:
        j = next((j for j, k in enumerate(knobs) if list(k["path"]) == ["indicators", i, "tf"]), None)
        cols.append(np.asarray(knobs[j]["values"], float)[combos[:, j]] if j is not None else np.full(n, float(tf)))
    T = np.stack(cols, axis=1)
    best = np.zeros(n)
    for v in np.unique(T):
        best = np.maximum(best, (T == v).sum(axis=1))
    sh = best / T.shape[1]
    return (sh >= r["pct"] / 100.0 - 1e-9) | (sh >= r["floor"] - 1e-9)
