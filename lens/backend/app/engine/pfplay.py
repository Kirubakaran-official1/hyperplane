"""The portfolio playbook (owner 2026-12-17: "I still couldn't find any intelligence — in which way can it help me make more profit … use the
existing engine to make the portfolio the best … read how the hedge funds / HFT firms manage ₹1,000 crore").

What large multi-strategy books do beyond choosing the sizes, each one TESTED on the person's own quants before it is suggested — the
research is mixed on all of them (volatility targeting helps some books and not others, Moreira & Muir 2017 vs later replications; trading
the equity curve often hurts; drawdown control à la Grossman & Zhou 1993 trades profit for safety), so Lens never assumes; it measures:

  · vol      — volatility targeting: the whole book's lots × (the swing it had on the first part ÷ the swing of the last W days), set once a
               month (the live way: lots change at the month's start), between ×0.5 and the cap
  · brake    — the drawdown brake (the pod rule): half lots once the fall from the high reaches x of your limit, full again at a new high
  · equity   — the equity-curve switch: a quant trades only while its own (shadow) curve is above its N-day average
  · regime   — lots by yesterday's market: a quant sits out the day after a kind of market day (index rising / falling / sideways × calm /
               wild) on which it lost money on the first part
  · budget   — return-for-risk budgeting: each quant's lots × √(its share of the profit ÷ its share of the risk) — more where a rupee of risk
               earned more — at the same drawdown as now
  · compound — compounding: lots grow with the account (×(capital + profit) ÷ capital, monthly)

Every lever's settings are chosen on the first 70 % of the days only (the same split as the goals), then it runs on all days; the verdict
reads the last 30 % (days its settings never saw) against the lots as they are. Yesterday's information only — nothing looks ahead."""
import math

import numpy as np

HELP_GAIN = 0.05            # a lever helps when, on the unseen days, profit ÷ drawdown is ≥ 5 % better and it keeps ≥ 90 % of the profit,
HELP_KEEP = 0.90            # or it earns ≥ 5 % more with no more than 5 % more drawdown
POINTS = 300


def stats(s, mon, a=0, b=None):
    """profit, max drawdown on the closes, losing months / months, worst month, Sharpe of a day series s on days a … b"""
    b = len(s) if b is None else b
    x = s[a:b]
    if not len(x):
        return {"profit": 0.0, "dd": 0.0, "losing_months": 0, "months": 0, "worst_month": 0.0, "sharpe": 0.0, "pdd": 0.0}
    cum = np.cumsum(x)
    peak = np.maximum.accumulate(np.maximum(cum, 0.0))
    dd = float((peak - cum).max())
    m = mon[a:b] - mon[a]
    ms = np.bincount(m, weights=x)
    sd = float(x.std(ddof=1)) if len(x) > 1 else 0.0
    return {"profit": round(float(cum[-1]), 2), "dd": round(dd, 2), "losing_months": int((ms < 0).sum()), "months": int(len(ms)),
            "worst_month": round(float(min(0.0, ms.min())), 2), "sharpe": round(float(x.mean() / sd * math.sqrt(252)) if sd > 0 else 0.0, 3),
            "pdd": round(float(cum[-1]) / dd, 3) if dd > 0 else (999.0 if cum[-1] > 0 else 0.0)}


CAP = None                     # each quant's market limit (run sets it): no lever trades more lots than the market fills


def series(P, lots, W=None):
    """the book's day profit with whole lots: lots × W (day × quant multipliers), rounded per day to whole lots, never above the market"""
    if W is None:
        return P @ lots
    L = np.floor(lots[None, :] * W + 0.5)
    if CAP is not None:
        L = np.minimum(L, CAP[None, :])
    return (P * L).sum(axis=1)


def _month_starts(mon):
    return np.flatnonzero(np.concatenate([[True], mon[1:] != mon[:-1]]))


def _score(st):
    """how a setting is chosen on the first part: profit per rupee of drawdown, a lower Sharpe breaking near ties"""
    return st["pdd"] + 0.01 * st["sharpe"]


def lever_vol(P, lots, mon, first, limit):
    s0 = P @ lots
    target = float(s0[:first].std()) or 1.0
    starts = _month_starts(mon)
    best = None
    for win in (20, 40, 60):
        for cap in (1.0, 1.5):
            f = np.ones(len(s0))
            for k, st in enumerate(starts):
                end = starts[k + 1] if k + 1 < len(starts) else len(s0)
                past = s0[max(0, st - win):st]
                if len(past) >= 10 and past.std() > 0:
                    f[st:end] = min(cap, max(0.5, target / float(past.std())))
            s = series(P, lots, np.repeat(f[:, None], P.shape[1], axis=1))
            sc = _score(stats(s, mon, 0, first))
            if stats(s, mon, 0, first)["dd"] <= limit and (best is None or sc > best[0]):
                best = (sc, {"window": win, "cap": cap}, s, f)
    if best is None:
        return None
    f_now = best[3][-1]
    win = best[1]["window"]
    past = s0[-win:]
    now = min(best[1]["cap"], max(0.5, target / float(past.std()))) if past.std() > 0 else 1.0
    return best[1], best[2], {"now_factor": round(float(now), 2), "last_factor": round(float(f_now), 2)}


def lever_brake(P, lots, mon, first, limit):
    best = None
    s0 = P @ lots
    sh = P @ np.floor(lots * 0.5 + 0.5)                       # half lots, whole
    for x in (0.25, 0.5):
        s = np.zeros(len(s0))
        cum = peak = 0.0
        half = False
        for d in range(len(s0)):
            s[d] = sh[d] if half else s0[d]
            cum += s[d]
            if cum >= peak:
                peak, half = cum, False
            elif peak - cum >= x * limit:
                half = True
        sc = _score(stats(s, mon, 0, first))
        if best is None or sc > best[0]:
            best = (sc, {"at": x}, s)
    return best[1], best[2], {}


def lever_equity(P, lots, mon, first, limit):
    best = None
    E = np.cumsum(P, axis=0)
    for n in (20, 40, 80):
        W = np.ones_like(P)
        for j in range(P.shape[1]):
            e = E[:, j]
            ma = np.convolve(e, np.ones(n) / n, mode="full")[:len(e)]
            for d in range(n + 1, len(e)):
                W[d, j] = 1.0 if e[d - 1] >= ma[d - 1] else 0.0
        s = series(P, lots, W)
        sc = _score(stats(s, mon, 0, first))
        if best is None or sc > best[0]:
            best = (sc, {"days": n}, s, W)
    off_now = [j for j in range(P.shape[1]) if lots[j] > 0 and best[3][-1, j] == 0]
    return best[1], best[2], {"off_now": off_now}


def lever_regime(P, lots, mon, first, limit, cells):
    if not cells or not any(cells):
        return None
    prev = [""] + list(cells[:-1])
    kinds = sorted({k for k in prev if k})
    W = np.ones_like(P)
    skip = {}
    for j in range(P.shape[1]):
        for k in kinds:
            ix = [d for d in range(first) if prev[d] == k and P[d, j] != 0]
            if len(ix) >= 15 and P[ix, j].mean() < 0:
                skip.setdefault(j, []).append(k)
        for d in range(len(P)):
            if prev[d] in skip.get(j, ()):
                W[d, j] = 0.0
    if not skip:
        return None
    return {"rules": sum(len(v) for v in skip.values())}, series(P, lots, W), {"skip": {int(j): v for j, v in skip.items()}}


def lever_budget(P, lots, mon, first, limit, cov):
    if (lots > 0).sum() < 2:
        return None
    mu = P[:first].mean(axis=0)
    cn = cov @ lots
    v = float(lots @ cn)
    if v <= 0:
        return None
    rc = lots * cn / v
    pc_tot = float((lots * mu).sum())
    if pc_tot <= 0:
        return None
    pc = lots * mu / pc_tot
    m = np.where((lots > 0) & (pc > 0) & (rc > 0), np.sqrt(np.clip(pc / np.where(rc > 0, rc, 1), 0, 4)), 0.0)
    m = np.clip(m, 0, 2)
    new = lots * m
    dd0 = stats(P @ lots, mon, 0, first)["dd"]
    lo_, hi = 0.0, 4.0                                     # the same drawdown as now on the first part
    for _ in range(30):
        mid = (lo_ + hi) / 2
        d_ = stats(P @ (np.floor(new * mid + 0.5) if CAP is None else np.minimum(np.floor(new * mid + 0.5), CAP)), mon, 0, first)["dd"]
        lo_, hi = (mid, hi) if d_ <= dd0 else (lo_, mid)
    n2 = np.floor(new * lo_ + 0.5)
    if CAP is not None:
        n2 = np.minimum(n2, CAP)
    if not n2.any():
        return None
    return {"same_drawdown_as_now": True}, P @ n2, {"lots": [int(x) for x in n2]}


def lever_compound(P, lots, mon, first, limit, capital):
    s0 = P @ lots
    starts = _month_starts(mon)
    s = np.zeros(len(s0))
    acc = 0.0
    for k, st in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(s0)
        f = max(0.25, (capital + acc) / capital) if capital > 0 else 1.0
        s[st:end] = s0[st:end] * f
        acc += float(s[st:end].sum())
    return {"monthly": True}, s, {"grows_to": round(float((capital + acc) / capital), 2) if capital > 0 else None}


LEVERS = [
    ("vol", "Size by volatility each month", "Each month the lots follow how calm the portfolio has been: smaller after wild weeks, bigger (up to the cap) after calm ones."),
    ("brake", "Drawdown brake", "Half the lots once the fall from the high reaches part of your drawdown limit, full lots again at a new high — the rule multi-manager funds use for their teams."),
    ("equity", "Equity-curve switch", "A quant trades only while its own profit curve is above its recent average; below it, it waits (its curve keeps being followed on paper)."),
    ("regime", "Lots by yesterday's market", "A quant sits out the day after a kind of market day on which it lost money (on the first part of the history)."),
    ("budget", "More lots where risk earns more", "Each quant's lots scaled by its share of the profit against its share of the risk, kept at the same drawdown as now."),
    ("compound", "Compounding", "The lots grow with the account each month (profit stays in), and shrink after losses."),
]


def _thin(days, a, b):
    n = len(a)
    step = max(1, math.ceil(n / POINTS))
    ix = list(range(0, n, step)) + ([n - 1] if (n - 1) % step else [])
    ca, cb = np.cumsum(a), np.cumsum(b)
    return [[days[i], round(float(ca[i]), 0), round(float(cb[i]), 0)] for i in ix]


def run(P, lots, days, mon, first, limit, capital, cov, cells, names, cap=None):
    """every lever on the portfolio's lots → [{key, name, info, params, whole, unseen, now: {whole, unseen}, verdict, extra, curve}]"""
    global CAP
    CAP = None if cap is None else np.asarray(cap, float)
    lots = np.asarray(lots, float)
    if not (lots > 0).any() or first >= len(days) - 20:
        return []
    s0 = P @ lots
    base_w, base_u = stats(s0, mon), stats(s0, mon, first)
    out = []
    for key, name, info in LEVERS:
        try:
            r = {"vol": lambda: lever_vol(P, lots, mon, first, limit), "brake": lambda: lever_brake(P, lots, mon, first, limit),
                 "equity": lambda: lever_equity(P, lots, mon, first, limit), "regime": lambda: lever_regime(P, lots, mon, first, limit, cells),
                 "budget": lambda: lever_budget(P, lots, mon, first, limit, cov),
                 "compound": lambda: lever_compound(P, lots, mon, first, limit, capital)}[key]()
        except Exception:                                    # noqa: BLE001 — one lever's trouble never stops the report
            r = None
        if r is None:
            continue
        params, s, extra = r
        w, u = stats(s, mon), stats(s, mon, first)
        better_ratio = u["pdd"] >= base_u["pdd"] * (1 + HELP_GAIN) and u["profit"] >= HELP_KEEP * base_u["profit"]
        more_profit = u["profit"] >= base_u["profit"] * (1 + HELP_GAIN) and u["dd"] <= base_u["dd"] * 1.05
        verdict = "helps" if (better_ratio or more_profit) and u["profit"] > 0 else "no"
        if key == "compound":
            verdict = "info" if u["profit"] > base_u["profit"] else "no"
        if "off_now" in extra:
            extra["off_now"] = [names[j] for j in extra["off_now"]]
        if "skip" in extra:
            extra["skip"] = {names[j]: v for j, v in extra["skip"].items()}
        out.append({"key": key, "name": name, "info": info, "params": params, "whole": w, "unseen": u, "verdict": verdict, "extra": extra,
                    "curve": _thin(days, s0, s)})
    order = {"helps": 0, "info": 1, "no": 2}
    out.sort(key=lambda x: (order[x["verdict"]], -(x["unseen"]["profit"] - base_u["profit"])))
    return {"base": {"whole": base_w, "unseen": base_u}, "levers": out}
