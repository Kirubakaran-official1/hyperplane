"""When to scale up (owner 2026-12-17: "bring the scale-up option — this is the major one … I was losing most of my money in the scaling …
where to scale? can a technical indicator on top of the P&L identify the best place to scale? how do big companies scale at the right time?").

How the professionals do it, and how Lens tests it on the person's own portfolio:
  · they do not time size by feel — size follows a CUSHION: it grows only out of profit already made and shrinks as the fall from the high eats
    that cushion (Grossman & Zhou 1993's drawdown control; multi-manager funds cut a team's money after a fall and give more only after it earns
    — "earn your way up"); and they never scale on a hot streak (the usual retail loss: full size after a great month, just before its drawdown).
  · whether an indicator on the P&L tells WHEN to scale is a question of evidence, not opinion: `states` measures what the next 20 trading days
    earned after each state of the portfolio's own curve (a new high, a quarter / half / all of its worst fall below the high, above / below its
    20-day average, after a winning / losing streak) and whether that differs from any 20 days by more than luck (2,000 random draws).
  · `rules` runs every scaling rule on the real history, its settings chosen on the first 70 % of the days and judged on the last 30 %:
      full      — the target lots from day one (no scaling)
      ladder    — "earn your way up": ¼ → ½ → ¾ → full of the target lots; one step up after the profit since the last step reaches X × the
                  worst fall at the current step, one step down when the fall from the high reaches Y × it
      trend     — the equity curve's own trend: one step up (at most every 20 days) while it is above its short and long averages, one down
                  below the long one
      compound  — the lots follow the account: × (capital + profit) ÷ capital, rebalanced monthly
      hot       — what most traders do, shown as a warning: ¼ size, then FULL after 10 winning days in a row or a month earning twice the average
  · `today`: where the chosen rule stands now and the exact condition of its next step.
Steps are decided on a day's close and act from the next day; lots are whole and never above what the market fills."""
import math

import numpy as np

RUNGS = (0.25, 0.5, 0.75, 1.0)
H = 20                         # the days ahead a state is judged on
N_BOOT = 2000


def _lots(target, f, cap):
    n = np.floor(target * f + 0.5)
    n = np.where((target > 0) & (n < 1), 1.0, n)              # a quant in the portfolio keeps at least one lot
    return n if cap is None else np.minimum(n, cap)


def stats(s, mon, a=0, b=None):
    b = len(s) if b is None else b
    x = s[a:b]
    if not len(x):
        return {"profit": 0.0, "dd": 0.0, "worst_month": 0.0, "pdd": 0.0}
    cum = np.cumsum(x)
    peak = np.maximum.accumulate(np.maximum(cum, 0.0))
    dd = float((peak - cum).max())
    ms = np.bincount(mon[a:b] - mon[a], weights=x)
    return {"profit": round(float(cum[-1]), 2), "dd": round(dd, 2), "worst_month": round(float(min(0.0, ms.min())), 2),
            "pdd": round(float(cum[-1]) / dd, 3) if dd > 0 else (999.0 if cum[-1] > 0 else 0.0)}


def _worst_fall(s):
    if not len(s):
        return 0.0
    cum = np.cumsum(s)
    return float((np.maximum.accumulate(np.maximum(cum, 0.0)) - cum).max())


class Book:
    """the target lots' day profit at every rung (whole lots, within the market)"""
    def __init__(self, P, target, cap):
        self.P, self.target, self.cap = P, np.asarray(target, float), cap
        self.at = {f: P @ _lots(self.target, f, cap) for f in RUNGS}
        self.lots = {f: [int(x) for x in _lots(self.target, f, cap)] for f in RUNGS}

    def run(self, rung_of_day):
        """the day profit when day d trades at RUNGS[rung_of_day[d]]"""
        return np.array([self.at[RUNGS[r]][d] for d, r in enumerate(rung_of_day)])


def rule_ladder(bk, unit_dd, X, Y, start=0):
    """earn your way up: one rung up after the profit since the last step ≥ X × the worst fall at the current rung (unit_dd × rung); one
    rung down when the fall from the high since the last step ≥ Y × it"""
    D = len(bk.at[1.0])
    r, rungs, cum, anchor, peak = start, [], 0.0, 0.0, 0.0
    for d in range(D):
        rungs.append(r)
        cum += bk.at[RUNGS[r]][d]
        peak = max(peak, cum)
        u = unit_dd * RUNGS[r]
        if r < len(RUNGS) - 1 and cum - anchor >= X * u:
            r, anchor, peak = r + 1, cum, cum
        elif r > 0 and peak - cum >= Y * u:
            r, anchor, peak = r - 1, cum, cum
    return rungs


def rule_trend(bk, short, long_, start=0, every=20):
    D = len(bk.at[1.0])
    r, rungs, cum, hist, last = start, [], 0.0, [], -10 ** 9
    for d in range(D):
        rungs.append(r)
        cum += bk.at[RUNGS[r]][d]
        hist.append(cum)
        if len(hist) >= long_:
            ms, ml = float(np.mean(hist[-short:])), float(np.mean(hist[-long_:]))
            if cum < ml and r > 0 and d - last >= 5:
                r, last = r - 1, d
            elif cum > ms and cum > ml and r < len(RUNGS) - 1 and d - last >= every:
                r, last = r + 1, d
    return rungs


def rule_hot(bk, mon, start=0):
    """the trap: full size after a hot streak (10 winning days in a row, or a month earning twice the average month so far)"""
    D = len(bk.at[1.0])
    r, rungs, streak, cum, mon_sum, done_months = start, [], 0, 0.0, {}, []
    for d in range(D):
        rungs.append(r)
        v = bk.at[RUNGS[r]][d]
        cum += v
        streak = streak + 1 if v > 0 else 0 if v < 0 else streak
        mon_sum[mon[d]] = mon_sum.get(mon[d], 0.0) + v / RUNGS[r]
        new_month = d + 1 < D and mon[d + 1] != mon[d]
        if new_month:
            done_months.append(mon_sum[mon[d]])
        hot_month = new_month and len(done_months) >= 3 and done_months[-1] > 2 * float(np.mean(done_months[:-1]))
        if r < len(RUNGS) - 1 and (streak >= 10 or hot_month):
            r = len(RUNGS) - 1
    return rungs


def compound(bk, mon, capital):
    s1 = bk.at[1.0]
    starts = np.flatnonzero(np.concatenate([[True], mon[1:] != mon[:-1]]))
    out, acc = np.zeros(len(s1)), 0.0
    for k, st in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(s1)
        f = max(0.25, (capital + acc) / capital) if capital > 0 else 1.0
        n = _lots(bk.target, f, bk.cap)
        out[st:end] = bk.P[st:end] @ n
        acc += float(out[st:end].sum())
    return out


def states(s1, mon, unit_dd, h=H, seed=11):
    """after each state of the portfolio's own curve (full target lots), what the next h trading days earned — against any h days"""
    D = len(s1)
    if D < h + 60:
        return None
    cum = np.cumsum(s1)
    fwd = np.array([cum[min(t + h, D - 1)] - cum[t] for t in range(D - h)])
    peak = np.maximum.accumulate(np.maximum(cum, 0.0))
    under = peak - cum
    ma20 = np.array([cum[max(0, t - 19):t + 1].mean() for t in range(D)])
    win = np.zeros(D, int)
    lose = np.zeros(D, int)
    for t in range(D):
        win[t] = (win[t - 1] + 1 if t and s1[t] > 0 else 1 if s1[t] > 0 else 0)
        lose[t] = (lose[t - 1] + 1 if t and s1[t] < 0 else 1 if s1[t] < 0 else 0)
    u = max(unit_dd, 1e-9)
    defs = [("high", "At a new high", under <= 1e-9),
            ("dd_q", "Below the high by under ¼ of its worst fall", (under > 1e-9) & (under < 0.25 * u)),
            ("dd_h", "¼ – ½ of its worst fall below the high", (under >= 0.25 * u) & (under < 0.5 * u)),
            ("dd_f", "½ of its worst fall or more below the high", under >= 0.5 * u),
            ("above", "Above its 20-day average", cum > ma20),
            ("below", "Below its 20-day average", cum <= ma20),
            ("wins", "After 5+ winning days in a row", win >= 5),
            ("losses", "After 3+ losing days in a row", lose >= 3)]
    rng = np.random.default_rng(seed)
    base = float(fwd.mean())
    out = []
    for key, name, mask in defs:
        ix = np.flatnonzero(mask[:D - h])
        if len(ix) < 10:
            out.append({"key": key, "name": name, "n": int(len(ix)), "mean": None})
            continue
        m = float(fwd[ix].mean())
        draws = rng.choice(fwd, size=(N_BOOT, len(ix)), replace=True).mean(axis=1)
        p = float(min(1.0, 2 * min((draws >= m).mean(), (draws <= m).mean())))
        out.append({"key": key, "name": name, "n": int(len(ix)), "mean": round(m, 0), "pos": round(100 * float((fwd[ix] > 0).mean()), 1),
                    "worst": round(float(fwd[ix].min()), 0), "p": round(p, 3), "sure": bool(p < 0.05 and len(ix) >= 30),
                    "vs": "better" if m > base else "worse"})
    return {"h": h, "base": round(base, 0), "base_pos": round(100 * float((fwd > 0).mean()), 1), "states": out}


def run(P, target, days, mon, first, limit, capital, cap=None, now_lots=None):
    """→ {unit_dd, safe, states, rules, best, today} for the target lots (the goal's)"""
    target = np.asarray(target, float)
    if not (target > 0).any() or first >= len(days) - 40:
        return None
    bk = Book(P, target, cap)
    s1 = bk.at[1.0]
    unit_dd = max(_worst_fall(s1[:first]), 1e-9)            # the worst fall of the full target lots on the first part
    # the safe size for your limit: the bad 3-month stretch 1 in 100 (blocks of 10 real days) at full lots
    rng = np.random.default_rng(20261217)
    D = len(s1)
    starts = rng.integers(0, max(1, D - 10), (2000, 7))
    ix = np.minimum((starts[:, :, None] + np.arange(10)[None, None, :]).reshape(2000, -1)[:, :63], D - 1)
    paths = s1[ix]
    cum = np.cumsum(paths, axis=1)
    falls = (np.maximum.accumulate(np.maximum(cum, 0.0), axis=1) - cum).max(axis=1)
    bad = float(np.quantile(falls, 0.99))
    safe = round(min(1.0, limit / bad), 2) if bad > 0 else 1.0
    st = states(s1, mon, unit_dd)
    rules = []
    # each rule: settings chosen on the first part (profit ÷ drawdown), all days run, judged on the rest
    full = s1
    rules.append(("full", "Full size from day one", {}, full, [3] * D))
    best = None
    for X in (0.5, 1.0, 2.0):
        for Y in (0.5, 1.0):
            rg = rule_ladder(bk, unit_dd, X, Y)
            s = bk.run(rg)
            sc = stats(s, mon, 0, first)["pdd"]
            if best is None or sc > best[0]:
                best = (sc, {"X": X, "Y": Y}, s, rg)
    rules.append(("ladder", "Earn your way up (¼ → ½ → ¾ → full)", best[1], best[2], best[3]))
    best = None
    for sh, lo in ((10, 40), (20, 60)):
        rg = rule_trend(bk, sh, lo)
        s = bk.run(rg)
        sc = stats(s, mon, 0, first)["pdd"]
        if best is None or sc > best[0]:
            best = (sc, {"short": sh, "long": lo}, s, rg)
    rules.append(("trend", "Follow the profit curve's trend", best[1], best[2], best[3]))
    cs = compound(bk, mon, capital)
    rules.append(("compound", "Compound with the account", {}, cs, None))
    rg = rule_hot(bk, mon)
    rules.append(("hot", "Full size after a hot streak (the usual trap)", {}, bk.run(rg), rg))
    out = []
    for key, name, params, s, rg in rules:
        w, u = stats(s, mon), stats(s, mon, first)
        reach = None
        if rg is not None:
            full_at = next((d for d, r in enumerate(rg) if r == len(RUNGS) - 1), None)
            reach = days[full_at] if full_at is not None else None
        th = max(1, math.ceil(len(s) / 300))
        c_ = np.cumsum(s)
        out.append({"key": key, "name": name, "params": params, "whole": w, "unseen": u, "full_from": reach,
                    "rung_now": RUNGS[rg[-1]] if rg is not None else None,
                    "curve": [[days[i], round(float(c_[i]), 0)] for i in range(0, len(s), th)] + [[days[-1], round(float(c_[-1]), 0)]]})
    fu = next(o for o in out if o["key"] == "full")["unseen"]
    cands = [o for o in out if o["key"] in ("ladder", "trend")]
    pick = max(cands, key=lambda o: o["unseen"]["pdd"])
    pick["chosen"] = True
    # today: the chosen rule's rung now and its next step
    today = None
    if pick["key"] == "ladder":
        X, Y = pick["params"]["X"], pick["params"]["Y"]
        rg = next(r for r in rules if r[0] == "ladder")[4]
        r = rg[-1]
        cum_all = np.cumsum(bk.run(rg))
        # the last step's day: where the rung last changed
        last = max([d for d in range(1, len(rg)) if rg[d] != rg[d - 1]] or [0])
        base_ = float(cum_all[last - 1]) if last else 0.0
        since = float(cum_all[-1]) - base_
        peak = max(base_, float(np.max(cum_all[last:])))
        u = unit_dd * RUNGS[r]
        today = {"rule": "ladder", "rung": RUNGS[r], "lots": bk.lots[RUNGS[r]],
                 "up": None if r == len(RUNGS) - 1 else {"rung": RUNGS[r + 1], "lots": bk.lots[RUNGS[r + 1]], "need": round(max(0.0, X * u - since), 0)},
                 "down": None if r == 0 else {"rung": RUNGS[r - 1], "lots": bk.lots[RUNGS[r - 1]], "fall": round(Y * u - (peak - float(cum_all[-1])), 0)}}
    else:
        rg = next(r for r in rules if r[0] == "trend")[4]
        today = {"rule": "trend", "rung": RUNGS[rg[-1]], "lots": bk.lots[RUNGS[rg[-1]]], "up": None, "down": None}
    return {"unit_dd": round(unit_dd, 0), "bad_3m": round(bad, 0), "safe": safe, "states": st, "rules": out,
            "full_unseen": fu, "chosen": pick["key"], "today": today, "rung_lots": {str(k): v for k, v in bk.lots.items()},
            "params": pick["params"]}
