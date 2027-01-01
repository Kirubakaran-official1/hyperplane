"""Indicators on an option contract itself (owner 2026-11-22: "in future I plan to apply the indicators on top of the option contract").

Each trading day the contract is chosen at 09:15 — the expiry (current / next week, current / next month), CE or PE, and the strike:
ATM, ITM / OTM n by the index's opening price, or the strike whose 09:15 premium is nearest / at or below / at or above ₹X. The
indicator then runs on that contract's own minutes (open, high, low, close, volume, open interest): today's, and before them the same
contract's earlier days for its warm-up — a weekly contract is stored for its last 16 days, a monthly one for its last 66, so an
indicator on a weekly contract has up to about two weeks of that contract's history. Nothing of a later minute is ever seen: the
contract is fixed before the first minute closes and each value only uses bars that have closed (as for the index).

The day's contract is kept with the values (_exp, _k) so a leg can trade exactly the contract its indicator watched (strike by "ind").
"""
import numpy as np

from .indicators import CATALOGUE, N, compute, warmup_days
from .market import NoData
from ..fyers import INDICES


class _Steps(dict):
    """the strike step of every script (the live list: a stock added later is known too)"""
    def get(self, k, default=None):
        m = INDICES.get(k)
        return m["step"] if m else default


STEP = _Steps()


def pick(strikes, opens, spot, cp, st, step=None):
    """the strike (index into strikes) of a choice — ATM / ITM n / OTM n by the index level `spot`; premium by `opens` (the options' prices).
    ATM is the index level rounded to the strike step; ITM / OTM n are exactly n steps from it (owner 2026-11-24: "the perfect strike") —
    when that strike is not stored that day (e.g. Fyers has no NIFTY 23-Mar-2023 17000 contracts) the answer is None and the trade is
    skipped with the reason, never a neighbour counted along the stored list"""
    from .sim import by_premium
    if not len(strikes):
        return None
    step = step or (float(np.min(np.diff(strikes))) if len(strikes) > 1 else 1.0)
    at = round(spot / step) * step
    near = int(np.argmin(np.abs(strikes - spot)))                 # where the premium walk starts
    if st["by"] == "premium":
        return None if np.isnan(opens).all() else by_premium(opens, near, cp, st["premium"], st["side"])
    lower = (st["by"] == "itm") == (cp == "CE")                  # CE ITM and PE OTM are the lower strikes
    want = at if st["by"] == "atm" else at - st["n"] * step if lower else at + st["n"] * step
    hit = np.flatnonzero(np.abs(strikes - want) < step / 1000)
    return int(hit[0]) if len(hit) else None


def option_indicator(ind, mk):
    """{output: 1-minute values (days × 375)} of an indicator on the day's option contract, plus _exp / _k (the contract of each day)"""
    o, D = ind["option"], len(mk.days)
    N = getattr(mk, "N", 375)                                     # (the market's day)
    ci = 0 if o["cp"] == "CE" else 1
    back = warmup_days(ind, N)                                       # the contract's earlier days read for the warm-up
    spec = {k: v for k, v in ind.items() if k not in ("source", "option")}
    keys = list(CATALOGUE[ind["type"]][1]) + [f"{a}@{int(k)}" if k else a for a, k in ind.get("agos") or []]
    out = {k: np.full(D * N, np.nan) for k in keys}
    exps, ks = np.full(D, "", dtype=object), np.full(D, np.nan)
    for d in range(D):
        e = mk.expiry(d, o["expiry"])
        spot = mk.spot[d, 0, 0]
        if not e or np.isnan(spot):
            continue
        try:
            strikes, ch = mk.chain(d, e)
        except NoData:
            continue
        k = pick(strikes, ch[:, ci, 0, 0], spot, o["cp"], o["strike"], STEP.get(mk.idx))
        if k is None:
            continue
        K = strikes[k]
        hist, when = [], []
        for j in range(max(0, d - back), d):                      # the same contract on the days before (days it was not stored are left out)
            if e not in mk.meta[j]["opt"]:
                continue
            sj, cj = mk.chain(j, e)
            m = np.flatnonzero(sj == K)
            if len(m) and cj.shape[-1] == ch.shape[-1]:
                hist.append(cj[m[0], ci])
                when.append(mk.days[j])
        vals = compute(spec, np.stack(hist + [ch[k, ci]]), when + [mk.days[d]])
        for name, v in vals.items():
            out[name][d * N:(d + 1) * N] = v[-N:]
        exps[d], ks[d] = e, float(K)
    out["_exp"], out["_k"] = exps, ks
    return out
