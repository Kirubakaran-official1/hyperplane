"""The results of a backtest — the numbers of the owner's results page (2026-11-21).

  profit · winning probability (hits ÷ trades) · win:loss count · average profit / average loss · win / loss streak ·
  max profit / max loss of one trade · max drawdown (₹, on the day-by-day profit curve) and drawdown days (trading days from the peak
  before it until the curve is back at that peak, or the end) · risk per trade = Kelly fraction × 5 (owner: "out of 5; near 5 good,
  1 is average, below 1 is bad"), Kelly = W − (1 − W) ÷ (average profit ÷ average loss) — checked against the owner's screenshot:
  W 60.87%, ₹1,812.1 / ₹552 → Kelly 0.4895 → 2.45 ·
  Sharpe ratio = the average daily profit ÷ its standard deviation × √252, over every trading day of the run (a day without a trade
  counts as 0; no capital or interest rate needed) ·
  breakdowns by weekday and year (hits, misses, profit of the winners, loss of the losers), net profit by month, the profit curve on the
  days that traded (owner 2026-11-21: "the equity graph shows only traded days").
  The result page works the same numbers out again in the browser (frontend src/stats.js) so its filters (illiquid trades, one leg, a
  portfolio of quants) change everything at once — the two are kept equal by the tests.
"""
from collections import defaultdict

import numpy as np

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _streak(flags, want):
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f == want else 0
        best = max(best, cur)
    return best


def kelly_score(win_p, avg_win, avg_loss):
    """risk per trade on the owner's 0 – 5 scale (Kelly fraction × 5, not below 0)"""
    if avg_loss <= 0:
        k = win_p
    elif avg_win <= 0:
        k = 0.0
    else:
        k = win_p - (1 - win_p) / (avg_win / avg_loss)
    return round(max(0.0, k) * 5, 2)


def sharpe(daily):
    """annualised Sharpe ratio of a day-by-day profit series (0 when it cannot be measured)"""
    d = np.asarray(daily, dtype=np.float64)
    if len(d) < 2:
        return 0.0
    sd = d.std(ddof=1)
    return round(float(d.mean() / sd * np.sqrt(252)), 2) if sd > 0 else 0.0


def summarize(trades, run_days):
    pnl = np.array([t["pnl"] for t in trades], dtype=np.float64)
    n = len(pnl)
    wins = pnl > 0
    W = float(wins.mean()) if n else 0.0
    avg_win = float(pnl[wins].mean()) if wins.any() else 0.0
    avg_loss = float(-pnl[~wins].mean()) if (~wins).any() else 0.0
    by_day = defaultdict(float)
    for t in trades:                                            # a positional trade counts on the day it closed
        by_day[t.get("exit_day", t["day"])] += t["pnl"]
    days = [d.isoformat() for d in run_days]
    eq, cum = [], 0.0
    for d in days:
        cum += by_day.get(d, 0.0)
        eq.append(round(cum, 2))
    curve = np.array([0.0] + eq)
    peak = np.maximum.accumulate(curve)
    dd = peak - curve
    j = int(dd.argmax()) if len(dd) else 0
    max_dd = float(dd[j]) if len(dd) else 0.0
    dd_days = 0
    if max_dd > 0:
        p = int(np.flatnonzero(curve[:j + 1] == peak[j])[-1])
        rec = np.flatnonzero(curve[j:] >= peak[j])
        r = j + int(rec[0]) if len(rec) else len(curve) - 1
        dd_days = r - p
    cycles = dd_cycles(curve, max_dd)
    metrics = {
        "drawdown_cycles": cycles,
        "trades": n, "profit": round(float(pnl.sum()), 2), "win_pct": round(W * 100, 2), "wins": int(wins.sum()), "losses": int(n - wins.sum()),
        "avg_profit": round(avg_win, 2), "avg_loss": round(avg_loss, 2), "risk_per_trade": kelly_score(W, avg_win, avg_loss),
        "max_drawdown": round(max_dd, 2), "drawdown_days": dd_days, "win_streak": _streak(wins, True), "loss_streak": _streak(wins, False),
        "max_profit": round(float(pnl.max()), 2) if n else 0.0, "max_loss": round(float(-pnl.min()), 2) if n and pnl.min() < 0 else 0.0,
        "days": len(days), "days_traded": len(by_day), "sharpe": sharpe([by_day.get(d, 0.0) for d in days])}

    def groups(key):
        g = defaultdict(lambda: {"hit": 0, "miss": 0, "profit": 0.0, "loss": 0.0})
        for t in trades:
            x = g[key(t)]
            if t["pnl"] > 0:
                x["hit"] += 1; x["profit"] += t["pnl"]
            else:
                x["miss"] += 1; x["loss"] += -t["pnl"]
        # a list of [key, numbers], not an object: the database re-sorts an object's keys (Friday before Monday)
        return [[k, {**v, "profit": round(v["profit"], 2), "loss": round(v["loss"], 2)}] for k, v in sorted(g.items())]

    by_month = defaultdict(float)
    for t in trades:
        by_month[t.get("exit_day", t["day"])[:7]] += t["pnl"]
    return {"metrics": metrics, "by_weekday": [[WEEKDAYS[k], v] for k, v in groups(lambda t: t["weekday"])],
            "by_year": groups(lambda t: t.get("exit_day", t["day"])[:4]), "by_case": groups(lambda t: t["case"]),
            "by_month": {k: round(v, 2) for k, v in sorted(by_month.items())}, "equity": [(d, v) for d, v in zip(days, eq) if d in by_day]}


def dd_cycles(curve, max_dd, frac=0.25, thr=None):
    """drawdown cycles (owner 2026-11-27: "how many times the strategy went into drawdown — the count beside the max drawdown"): how many
    times the profit curve fell from a high by at least a quarter of its worst fall (thr when given), counted once until it makes a new high"""
    curve = np.asarray(curve, float)
    if not len(curve):
        return 0
    t = (frac * max_dd) if thr is None else thr
    if t <= 0:
        return 0
    peak = np.maximum.accumulate(curve)
    d = peak - curve
    n, armed = 0, True
    for x in d:
        if x <= 1e-9:
            armed = True
        elif armed and x >= t:
            n += 1
            armed = False
    return n
