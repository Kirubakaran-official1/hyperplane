"""Portfolio intelligence (owner 2026-12-17: "the current portfolio manager is completely the worst … I need the smart portfolio manager …
the best suggestion by the filter first … the lots that bring the best Kelly, the steadiest, the best standard deviation, less drawdown along
with the proper diversification ratio … the 1 crore permutation and combination engine … the engine in Rust … even for ₹100 Cr …
research how the best quant firms manage a portfolio").

What it does, the way a multi-strategy desk does it:
  1. know each quant — its edge after luck (the deflated Sharpe ratio over every quant tried: with 200 quants some look great by chance),
     whether it is fading (its last 20 / 100 trades against its own history, the alarm level taken from resampling its own trades —
     both windows low = decay, only the short one = a bad patch), the market it earns in (trend / range × calm / wild days);
  2. know the quants together — the correlation shrunk towards none (Ledoit-Wolf: fewer days than pairs make raw correlations noisy),
     the look-alike groups (one budget each);
  3. build — integer units per quant (0 = left out) found by the Rust search (core/src/pf.rs: simulated annealing, every move worked out
     incrementally) for each goal, on the real history AND on R made-up histories (blocks of 10 real days): the recommended lots are the
     blend of the made-up histories' best lots (each brought to the same risk, a 20 % trimmed average — `blend`) (resampled efficiency — the lots that win in most histories, not in the one history), then
     fitted to the real history's rules; the same done on the first 70 % only and tested on the last 30 % (days it never saw).
Rules every portfolio keeps: the worst fall inside a day ≤ your drawdown limit · the busiest day's money + that limit ≤ your capital · units ≤
what the market fills on a typical trade; and, as a strong penalty (whole lots can't always meet it exactly), one quant ≤ 25 % of the risk ·
one look-alike group ≤ 40 %.
Every number in the report comes from `evaluate` here (the Rust search follows it term for term — the tests compare the two)."""
import math
import time
from collections import defaultdict
from datetime import date, timedelta
from statistics import NormalDist

import numpy as np

from . import core as K
from . import pfcomp, pfplay, pfscale
from .pm import _rk, capacity, groups, quant_days, read_volumes, rs, traits

SCHEMA = """
CREATE TABLE IF NOT EXISTS pf_caps (
  run_id bigint NOT NULL, fill real NOT NULL, win int NOT NULL, cap int, cap_med int, at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, fill, win));
"""                            # (each backtest's market limit at a market share and order window — read once, the blocks' volumes are slow)

GOALS = [
    ("balanced", "Balanced", "The best mix of everything: profit for each rupee of drawdown, a steady curve, few losing months and the risk spread "
                             "over many quants. The lots grow until your drawdown or capital stops them."),
    ("kelly", "Best Kelly", "The lots whose trades together have the best Kelly number — the most edge for each rupee risked on a trade — while "
                            "the risk stays spread (no quant above a quarter of it). The lots grow until your drawdown or capital stops them."),
    ("steady", "Steadiest", "The lots whose profit curve is closest to a straight line going up (R² of the curve). The lots grow until your "
                            "drawdown or capital stops them."),
    ("lowvol", "Lowest volatility", "The smallest day-to-day swing (standard deviation of the daily profit) that still earns at least 60 % of "
                                    "the Balanced portfolio's profit."),
    ("leastdd", "Least drawdown", "The smallest drawdown that still earns at least 60 % of the Balanced portfolio's profit."),
    ("diverse", "Most diversified", "The risk spread the widest: the highest diversification ratio (each quant's own swing added up ÷ the "
                                    "portfolio's swing — 1 = no spreading, higher = the quants cancel each other's bad days)."),
    ("months", "Fewest losing months", "The fewest months that end in a loss, then the smallest such losses. The lots grow until your drawdown or "
                                       "capital stops them."),
]
CODE = {k: i for i, (k, _, _) in enumerate(GOALS)}
FLOOR_GOALS = {"lowvol", "leastdd"}
FLOOR = 0.6                    # the profit floor of those goals: a share of the balanced portfolio's profit
QCAP, GCAP, DRF, EPS = 0.25, 0.40, 1.5, 0.05
R = 24                         # made-up histories of the whole and of the first part (each)
R_PY = 4                       # … when the Python search stands in for the Rust one
FIRST = 0.7                    # the lots chosen on the first 70 % of the days are tested on the rest
BUDGET = 10_000_000            # evaluations for the whole analysis (the owner: "1 crore")
NMET = 18
NAMES = ["profit", "dd", "dd_intraday", "money", "losing_months", "months", "worst_month", "loss_depth", "sharpe", "sd", "steady", "kelly",
         "div_ratio", "max_share", "max_group", "score", "feasible", "days"]
INF = 1e15
ND = NormalDist()


# ── slippage and the shared capital (owner 2026-12-17: "bring the slippage option" · "long and short can hold the same capital — give this
# button") ──
def slip(trades, pct, s0):
    """the trades at another slippage than their run's (stats.js withSlippage, the quant page's own rule): every fill moved by pct % — a buy
    fills higher, a sell lower, at entry and exit; the run's own s0 taken out first; peak and low move with the profit"""
    s, s0 = float(pct) / 100, float(s0 or 0) / 100
    if abs(s - s0) < 1e-12:
        return trades
    out = []
    for t in trades:
        legs, tot = [], 0.0
        for L in t.get("legs") or []:
            if L.get("entry") is None or L.get("exit") is None:
                legs.append(L)
                tot += float(L.get("pnl") or 0)
                continue
            d = 1 if L.get("action") == "buy" else -1
            e = float(L["entry"]) / (1 + d * s0) * (1 + d * s)
            x = float(L["exit"]) / (1 - d * s0) * (1 - d * s)
            pn = (x - e) * d * float(L.get("qty") or 0)
            legs.append({**L, "entry": e, "exit": x, "pnl": pn})
            tot += pn
        if not legs:
            out.append(t)
            continue
        sh = tot - float(t["pnl"])
        out.append({**t, "legs": legs, "pnl": tot, "peak": None if t.get("peak") is None else float(t["peak"]) + sh,
                    "low": None if t.get("low") is None else float(t["low"]) + sh})
    return out


def side_of(t):
    """+1 long (CE bought, PE sold, a future bought), −1 short (PE bought, CE sold, a future sold), 0 both ways — pm.jsx sideOf"""
    d = 0
    for L in t.get("legs") or []:
        r = L.get("ref") or []
        b = -1 if L.get("action") == "sell" else 1
        d += b if r and r[0] == "fut" else b if len(r) > 3 and r[3] == "CE" else -b if len(r) > 3 and r[3] == "PE" else 0
    return (d > 0) - (d < 0)


def _mkey(di, hhmm):
    h = str(hhmm or "00:00")
    return di * 1440 + int(h[:2]) * 60 + int(h[3:5])


def share_capital(quants, days):
    """long and short on the same capital: one side at a time — a trade does not enter while a quant of the other side is in one (first
    come, first served, minute by minute; pm.jsx buildBook, the same rule) → (each quant's trades kept, each quant's side, what was left
    out: trades, their profit, days)"""
    di = {d: i for i, d in enumerate(days)}
    ev, votes = [], [0] * len(quants)
    for i, q in enumerate(quants):
        for t in q["trades"]:
            if t.get("illiquid"):
                continue
            xd = di.get(t.get("exit_day") or t["day"])
            if xd is None:
                continue
            ed = di.get(t["day"], xd)
            a = _mkey(ed, t.get("entry_time"))
            b = max(a, _mkey(xd, t.get("exit_time")))
            sd = side_of(t)
            votes[i] += sd
            ev.append((a, i, b, sd, t))
    ev.sort(key=lambda e: (e[0], e[1]))
    open_ = {1: -1, -1: -1}
    keep = [[] for _ in quants]
    out_n, out_pnl, out_days = 0, 0.0, set()
    for a, i, b, sd, t in ev:
        if sd and open_[-sd] > a:
            out_n += 1
            out_pnl += float(t["pnl"])
            out_days.add(t.get("exit_day") or t["day"])
            continue
        if sd:
            open_[sd] = max(open_[sd], b)
        keep[i].append(t)
    sides = [(v > 0) - (v < 0) for v in votes]
    return keep, sides, {"trades": out_n, "pnl": round(out_pnl, 2), "days": len(out_days)}


# ── the matrices ──
def build(quants, days):
    """per day × quant at 1 unit: P profit, LO the day's worst point, KM money tied up, KW (wins, win sum, losses, loss sum) of the trades
    closed that day; mon = each day's calendar month (0 …)"""
    D, Q = len(days), len(quants)
    pos = {d: i for i, d in enumerate(days)}
    P, LO, KM = (np.zeros((D, Q)) for _ in range(3))
    KW = np.zeros((D, Q, 4))
    for j, q in enumerate(quants):
        for d, (p, lo, k, _t) in quant_days(q["trades"]).items():
            i = pos.get(d)
            if i is not None:
                P[i, j], LO[i, j], KM[i, j] = p, lo, k
        for t in q["trades"]:
            if t.get("illiquid"):
                continue
            i = pos.get(t.get("exit_day") or t["day"])
            if i is None:
                continue
            v = float(t["pnl"])
            if v > 0:
                KW[i, j, 0] += 1
                KW[i, j, 1] += v
            else:
                KW[i, j, 2] += 1
                KW[i, j, 3] += v
    ym = [int(d[:4]) * 12 + int(d[5:7]) for d in days]
    mon = np.array([m - ym[0] for m in ym], np.int32) if days else np.zeros(0, np.int32)
    return P, LO, KM, KW, mon


def shrunk(P):
    """(covariance, correlation) of the daily profits, the correlation shrunk towards none by Ledoit-Wolf (on the standardised columns; each
    quant keeps its own variance)"""
    D, Q = P.shape
    sd = P.std(axis=0)
    ok = sd > 0
    X = np.zeros_like(P)
    X[:, ok] = (P[:, ok] - P[:, ok].mean(axis=0)) / sd[ok]
    if D < 2 or Q < 2:
        Rm = np.eye(Q)
    else:
        S = X.T @ X / D
        X2 = X ** 2
        mu = np.trace(S) / Q
        delta_ = float(((X.T @ X) ** 2).sum()) / D ** 2
        beta_ = float((X2.T @ X2).sum())
        beta = (beta_ / D - delta_) / (Q * D)
        delta = (delta_ - 2 * mu * np.trace(S) + Q * mu ** 2) / Q
        beta = min(beta, delta)
        a = 0.0 if delta <= 0 else beta / delta
        Rm = (1 - a) * S + a * mu * np.eye(Q)
        dg = np.sqrt(np.clip(np.diag(Rm), 1e-300, None))
        Rm = Rm / dg[:, None] / dg[None, :]
        Rm[~ok, :] = 0
        Rm[:, ~ok] = 0
        np.fill_diagonal(Rm, 1.0)
    return Rm * sd[:, None] * sd[None, :], Rm


# ── the reference evaluation (pf.rs `metrics` / `objective`, term for term) ──
class Ctx:
    def __init__(self, P, LO, KM, KW, mon, cov, grp, cap, par, side=None):
        self.P, self.LO, self.KM, self.KW, self.mon = P, LO, KM, KW, mon
        self.side = np.zeros(P.shape[1], np.int32) if side is None else np.asarray(side, np.int32)
        self.cov, self.grp, self.cap, self.par = cov, np.asarray(grp, np.int32), np.asarray(cap, float), par
        self.sig = np.sqrt(np.clip(np.diag(cov), 0, None))
        self.ng = int(self.grp.max()) + 1 if len(self.grp) else 0
        self.D, self.Q = P.shape


def evaluate(cx, n, goal, a=0, b=None, floor_rate=None):
    """every number of units n on days a … b of the real history — NAMES order (as pf.rs)"""
    b = cx.D if b is None else b
    n = np.asarray(n, float)
    par = cx.par
    fr = par["floor_rate"] if floor_rate is None else floor_rate
    s = cx.P[a:b] @ n
    lo = cx.LO[a:b] @ n
    kd = cx.KM[a:b] * n[None, :]
    if par.get("share"):                                         # long and short share the capital: the larger side + the both-ways quants
        k = np.maximum(kd[:, cx.side == 1].sum(axis=1), kd[:, cx.side == -1].sum(axis=1)) + kd[:, cx.side == 0].sum(axis=1)
    else:
        k = kd.sum(axis=1)
    mon = cx.mon[a:b] - (cx.mon[a] if b > a else 0)
    dd = len(s)
    cum = np.cumsum(s)
    prev = cum - s
    peakp = np.maximum.accumulate(np.maximum(prev, 0.0)) if dd else prev
    ddi = float(max(0.0, (peakp - (prev + lo)).max())) if dd else 0.0
    peak = np.maximum.accumulate(np.maximum(cum, 0.0)) if dd else cum
    ddc = float(max(0.0, (peak - cum).max())) if dd else 0.0
    money = float(max(0.0, k.max())) if dd else 0.0
    nm = int(mon.max()) + 1 if dd else 0
    ms = np.bincount(mon, weights=s, minlength=nm) if dd else np.zeros(0)
    profit = float(cum[-1]) if dd else 0.0
    nf = max(dd, 1)
    mean = s.sum() / nf
    sd = math.sqrt(float(((s - mean) ** 2).sum()) / (nf - 1)) if dd > 1 else 0.0
    sharpe = mean / sd * math.sqrt(252) if sd > 0 else 0.0
    t = np.arange(1, dd + 1) - (nf + 1) / 2
    c = cum - cum.sum() / nf
    tc, tt, cc = float((t * c).sum()), float((t * t).sum()), float((c * c).sum())
    steady = tc * tc / (tt * cc) if profit > 0 and tt > 0 and cc > 0 and tc > 0 else 0.0
    lm = float((ms < 0).sum())
    worst = float(min(0.0, ms.min())) if nm else 0.0
    pos, neg = float(ms[ms >= 0].sum()), float(-ms[ms < 0].sum())
    depth = min(1.0, neg / pos) if pos > 0 else (1.0 if neg > 0 else 0.0)
    on = n > 0
    kw = cx.KW[a:b].sum(axis=0)
    w, l = float(kw[on, 0].sum()), float(kw[on, 2].sum())
    ws, ls = float((n[on] * kw[on, 1]).sum()), float((n[on] * kw[on, 3]).sum())
    if w + l > 0:
        wr = w / (w + l)
        aw = ws / w if w > 0 else 0.0
        al = -ls / l if l > 0 else 0.0
        kelly = wr if al <= 0 else 0.0 if aw <= 0 else wr - (1 - wr) / (aw / al)
    else:
        kelly = 0.0
    cn = cx.cov @ n
    v = float(n @ cn)
    mx = mg = dr = 0.0
    if v > 0:
        dr = float(n @ cx.sig) / math.sqrt(v)
        sh = n * cn / v
        mx = float(sh.max())
        mg = float(np.bincount(np.maximum(cx.grp, 0), weights=sh, minlength=max(cx.ng, 1)).max())
    feas = ddi <= par["limit"] + 1e-9 and money + par["limit"] <= par["capital"] + 1e-9
    m = [profit, ddc, ddi, money, lm, float(nm), worst, depth, sharpe, sd, steady, kelly, dr, mx, mg, 0.0, 1.0 if feas else 0.0, float(dd)]
    m[15] = objective(m, par, CODE[goal], fr)
    return m


def objective(m, par, goal, floor_rate):
    profit, ddc, lm, nm, depth, sd, steady, kelly, dr = m[0], m[1], m[4], max(m[5], 1.0), m[7], m[9], m[10], m[11], m[12]
    lim = max(par["limit"], 1e-9)
    years = max(m[17] / 252.0, 1e-9)
    py = profit / years
    drf = min(dr / par["drf"], 1.0) if par["drf"] > 0 else 1.0
    if goal == 0:
        prim = py / max(ddc, 0.01 * lim) * steady * (1.0 - lm / nm) * drf if profit > 0 else profit / lim
    elif goal == 1:
        prim = kelly * drf
    elif goal == 2:
        prim = steady * drf
    elif goal == 3:
        prim = -sd / lim
    elif goal == 4:
        prim = -ddc / lim
    elif goal == 5:
        prim = dr if profit > 0 else profit / lim
    else:
        prim = (1.0 - lm / nm - 0.25 * depth) * drf
    over = max(m[13] - par["qcap"], 0.0) + max(m[14] - par["gcap"], 0.0)       # the risk spread: a penalty in proportion to the goal's size
    j = prim + max(abs(prim), 1e-3) * par["eps"] * math.tanh(py / lim) - max(abs(prim), 1e-3) * 4.0 * over
    if floor_rate > 0:
        floor = floor_rate * m[17]
        if profit < floor:
            j -= 10.0 * (floor - profit) / lim
    return j


def named(m):
    return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in zip(NAMES, m)}


# ── the search ──
def _f(a):
    return np.ascontiguousarray(a, np.float64)


def _args(cx):
    """the base matrices for pf.rs: column by column (Q × D) so one quant's days are together"""
    keep = [_f(cx.P.T), _f(cx.LO.T), _f(cx.KM.T), _f(np.transpose(cx.KW, (1, 0, 2))), np.ascontiguousarray(cx.mon, np.int32), _f(cx.cov),
            np.ascontiguousarray(cx.grp, np.int32), _f(np.where(np.isfinite(cx.cap), cx.cap, INF)), np.ascontiguousarray(cx.side, np.int32)]
    a = K._addr
    return keep, [cx.D, cx.Q, a(keep[0]), a(keep[1]), a(keep[2]), a(keep[3]), a(keep[4]), a(keep[5]), a(keep[6]), max(cx.ng, 1), a(keep[7]),
                  a(keep[8])]


def _pp(cx, floor_rate):
    p = cx.par
    return _f([p["capital"], p["limit"], p["qcap"], p["gcap"], p["drf"], p["eps"], floor_rate, 1.0 if p.get("share") else 0.0])


def rust_eval(cx, n, goal, length=None, floor_rate=None):
    keep, base = _args(cx)
    pp = _pp(cx, cx.par["floor_rate"] if floor_rate is None else floor_rate)
    nn, out = _f(n), np.zeros(NMET)
    st = K.LIB.lc_pf_eval(*base, K._addr(pp), CODE[goal], cx.D if length is None else length, K._addr(nn), K._addr(out))
    K._ok(st, "pf eval")
    return out.tolist()


THREADS = 1                    # the analysis's cores (run sets it)


def batch(cx, rows, goal, length=None, floor_rate=0.0):
    """every number of many lot sets (rows: k × Q) on the first `length` days — pf.rs on all the analysis's cores (the Python reference
    when the core is missing)"""
    rows = np.atleast_2d(np.asarray(rows, float))
    length = cx.D if length is None else length
    if not len(rows):
        return np.zeros((0, NMET))
    if K.LIB is None:
        return np.array([evaluate(cx, n, goal, 0, length, floor_rate) for n in rows])
    keep, base = _args(cx)
    pp, nn, out = _pp(cx, floor_rate), _f(rows), np.zeros((len(rows), NMET))
    K._ok(K.LIB.lc_pf_batch(*base, K._addr(pp), CODE[goal], length, K._addr(nn), len(rows), THREADS, K._addr(out)), "pf batch")
    return out


def search(cx, goal, first, r, budget, seed, threads, floor_rate):
    """the best units on each history: 0 = real, 1 = the first part, 2 … r+1 made-up of the whole, r+2 … 2r+1 made-up of the first part"""
    tasks = 2 + 2 * r
    if K.LIB is not None:
        keep, base = _args(cx)
        pp = _pp(cx, floor_rate)
        out, js = np.zeros(tasks * cx.Q), np.zeros(tasks)
        st = K.LIB.lc_pf_search(*base, K._addr(pp), CODE[goal], first, r, budget, seed, threads, K._addr(out), K._addr(js))
        K._ok(st, "pf search")
        return out.reshape(tasks, cx.Q), js
    return _py_search(cx, goal, first, r, budget, seed, floor_rate)


def _py_search(cx, goal, first, r, budget, seed, floor_rate):
    """the stand-in when the Rust core is missing: the same annealing on fewer evaluations (slow, exact by its own evaluation)"""
    rng = np.random.default_rng(seed)
    outs, js = [], []
    for t in range(2 + 2 * r):
        if t == 0:
            ix = np.arange(cx.D)
        elif t == 1:
            ix = np.arange(first)
        else:
            ln = cx.D if t < 2 + r else first
            st = rng.integers(0, max(1, ln - 10 + 1), -(-ln // 10))
            ix = np.minimum((st[:, None] + np.arange(10)[None, :]).reshape(-1)[:ln], ln - 1)
        sub = Ctx(cx.P[ix], cx.LO[ix], cx.KM[ix], cx.KW[ix], (cx.mon[ix] - cx.mon[ix][0]) if t < 2 else (np.arange(len(ix)) // 21).astype(np.int32),
                  cx.cov, cx.grp, cx.cap, cx.par)
        n, j = _anneal_py(sub, goal, budget, rng, floor_rate)
        outs.append(n)
        js.append(j)
    return np.array(outs), np.array(js)


def _anneal_py(cx, goal, budget, rng, fr):
    mu = cx.P.mean(axis=0)
    w = np.where((mu > 0) & (cx.sig > 0) & (cx.cap >= 1), 1.0 / np.where(cx.sig > 0, cx.sig, 1), 0.0)
    n = np.zeros(cx.Q)
    if w.max() > 0:
        w = w / w.max()
        lo_, hi = 0.0, 1.0
        while hi < 1e7 and evaluate(cx, np.minimum(np.round(hi * w), cx.cap), goal, floor_rate=fr)[16] > 0.5:
            lo_, hi = hi, hi * 2
        for _ in range(25):
            if hi - lo_ <= 0.5:
                break
            mid = (lo_ + hi) / 2
            if evaluate(cx, np.minimum(np.round(mid * w), cx.cap), goal, floor_rate=fr)[16] > 0.5:
                lo_ = mid
            else:
                hi = mid
        n = np.minimum(np.round(lo_ * w), cx.cap)
    m = evaluate(cx, n, goal, floor_rate=fr)
    if m[16] < 0.5:
        n = np.zeros(cx.Q)
        m = evaluate(cx, n, goal, floor_rate=fr)
    cur = best = m[15]
    best_n = n.copy()
    mov = np.flatnonzero(cx.cap >= 1)
    if not len(mov):
        return best_n, best
    t0 = 0.05 * max(abs(cur), 1e-3)
    for it in range(budget):
        temp = t0 * math.exp(math.log(1e-4) * it / budget)
        j = int(rng.choice(mov))
        mag = 1.0 if n[j] < 1 or rng.random() < 0.5 else max(1.0, round(0.05 * n[j]))
        d = mag if rng.random() < 0.5 else -mag
        d = min(d, cx.cap[j] - n[j]) if d > 0 else -min(-d, n[j])
        if d == 0:
            continue
        n2 = n.copy()
        n2[j] += d
        m = evaluate(cx, n2, goal, floor_rate=fr)
        if m[16] > 0.5 and (m[15] >= cur or rng.random() < math.exp((m[15] - cur) / temp)):
            n, cur = n2, m[15]
            if cur > best:
                best, best_n = cur, n.copy()
    return best_n, best


def fit(cx, n, goal, a, b, floor_rate):
    """the averaged lots of the made-up histories are a mix; the real days a … b set its size: every size from tiny to huge (3 % apart) in
    whole units (worked out together in Rust — `batch`). The goal judges the mix, so a growing goal takes the LARGEST size that keeps every
    rule (your drawdown and capital are there to be used) while the risk stays as spread as the mix; a floor goal the size with its best
    number — just past its profit floor"""
    grow = goal not in FLOOR_GOALS
    w = np.asarray(n, float)
    if not (w > 0).any():
        return np.zeros(cx.Q)
    xs, last, f = [], None, 0.5 / w.max()
    while f * w.max() < 1e7:
        x = np.minimum(np.floor(w * f + 0.5), cx.cap)
        if x.any() and (last is None or not np.array_equal(x, last)):
            xs.append(x)
            last = x
        f *= 1.03
    if not xs:
        return np.zeros(cx.Q)
    if a == 0:
        M = batch(cx, xs, goal, b, floor_rate)
    else:
        M = np.array([evaluate(cx, x, goal, a, b, floor_rate) for x in xs])
    seen, miss = [], 0
    for x, m in zip(xs, M):
        if miss >= 40:
            break
        if m[16] > 0.5:
            miss = 0
            seen.append((m[15], x, (m[13], m[14])))
        else:
            miss += 1
    if not seen:
        return np.zeros(cx.Q)
    if not grow:
        top = max(j for j, _, _ in seen)
        return next(x for j, x, _ in seen if j == top)
    # growing: the largest size that keeps every rule while the risk stays as spread as the mix itself — once quants stop at what the
    # market fills, the others growing on would pile the risk into a few (the mix bends); that is where it stops
    cn = cx.cov @ w
    v = float(w @ cn)
    own = float((w * cn / v).max()) if v > 0 else 1.0
    gown = float(np.bincount(np.maximum(cx.grp, 0), weights=w * cn / v, minlength=max(cx.ng, 1)).max()) if v > 0 else 1.0
    qlim, glim = max(cx.par["qcap"], own) + 0.03, max(cx.par["gcap"], gown) + 0.03
    ok = [x for _, x, sh in seen if sh[0] <= qlim and sh[1] <= glim]
    return ok[-1] if ok else seen[-1][1]


def blend(boots, cov, trim=0.2):
    """the made-up histories' picks as one mix (resampled efficiency): each pick brought to the same total risk (n ÷ √(n·Σ·n)), then per quant
    the average without the highest and lowest 20 % — a few odd histories can't drag the mix"""
    V = [b / math.sqrt(v) for b in boots for v in [float(b @ cov @ b)] if v > 0]
    if not V:
        return np.zeros(cov.shape[0])
    V = np.sort(np.array(V), axis=0)
    k = int(len(V) * trim)
    return V[k:len(V) - k].mean(axis=0) if len(V) - 2 * k > 0 else V.mean(axis=0)


# ── each quant ──
def dsr(x, n_trials, sr_var):
    """the deflated Sharpe ratio (Bailey & López de Prado 2014) of a daily profit series: the chance its Sharpe is real after `n_trials`
    quants were tried, whose Sharpe ratios vary by `sr_var`"""
    x = np.asarray(x, float)
    T = len(x)
    sd = x.std(ddof=1) if T > 1 else 0.0
    if T < 30 or sd <= 0:
        return None
    sr = x.mean() / sd
    z = (x - x.mean()) / x.std()
    g3, g4 = float((z ** 3).mean()), float((z ** 4).mean())
    N = max(2, int(n_trials))
    eg = 0.5772156649
    sr0 = math.sqrt(max(sr_var, 0.0)) * ((1 - eg) * ND.inv_cdf(1 - 1 / N) + eg * ND.inv_cdf(1 - 1 / (N * math.e)))
    den = 1 - g3 * sr + (g4 - 1) / 4 * sr ** 2
    if den <= 0:
        return None
    return ND.cdf((sr - sr0) * math.sqrt(T - 1) / math.sqrt(den))


def decay(trades, seed=7, n_boot=2000):
    """is the quant fading? its last 20 and last 100 trades against the trades before them: the share of 2,000 same-sized draws from the
    earlier trades whose average was this low or lower (p). Both low = fading (it changed); only the short one = a bad patch"""
    pn = [float(t["pnl"]) for t in sorted((t for t in trades if not t.get("illiquid")),
                                           key=lambda t: (t.get("exit_day") or t["day"], t.get("exit_time") or t.get("entry_time") or ""))]
    out = {"trades": len(pn), "state": "short", "p20": None, "p100": None, "pace": None}
    if len(pn) < 60:
        return out
    rng = np.random.default_rng(seed)
    w_long = 100 if len(pn) >= 220 else None
    base = np.array(pn[:-(w_long or 20)])
    if base.mean() == 0:
        return out

    def p_of(w):
        obs = float(np.mean(pn[-w:]))
        draws = rng.choice(base, size=(n_boot, w), replace=True).mean(axis=1)
        return float((draws <= obs).mean()), obs

    p20, o20 = p_of(20)
    out["p20"] = round(p20, 3)
    if w_long:
        p100, o100 = p_of(w_long)
        out["p100"] = round(p100, 3)
        out["pace"] = round(o100 / base.mean(), 2) if base.mean() > 0 else None
    else:
        p100 = None
        out["pace"] = round(o20 / base.mean(), 2) if base.mean() > 0 else None
    out["state"] = "fading" if p100 is not None and p100 < 0.05 and p20 < 0.10 else "patch" if p20 < 0.05 else "ok"
    return out


def regimes(c, index, days):
    """each common day's market: trend up / down / sideways (the close against its 20-day average and that average's slope over 5 days)
    × calm / wild (the day's range against the 60 days before it) — from the index's daily candles"""
    if not days:
        return {}
    d0 = date.fromisoformat(days[0]) - timedelta(days=130)
    rows = c.execute("SELECT d, high, low, close FROM fyers_spot_daily WHERE idx = %s AND d BETWEEN %s AND %s ORDER BY d",
                     (index, d0, date.fromisoformat(days[-1]))).fetchall()
    if len(rows) < 80:
        return {}
    cl = np.array([float(r["close"]) for r in rows])
    rg = np.array([(float(r["high"]) - float(r["low"])) / float(r["close"]) if float(r["close"]) else 0.0 for r in rows])
    out = {}
    for i in range(65, len(rows)):
        sma = cl[i - 19:i + 1].mean()
        sma5 = cl[i - 24:i - 4].mean()
        tr = "up" if cl[i] > sma and sma > sma5 else "down" if cl[i] < sma and sma < sma5 else "side"
        vol = "wild" if rg[i] > 1.25 * float(np.median(rg[i - 60:i])) else "calm"
        out[rows[i]["d"].isoformat()] = f"{tr}-{vol}"
    return out


CELL_TXT = {"up": "rising", "down": "falling", "side": "sideways", "calm": "calm", "wild": "wild"}


def cell_words(k):
    a, b = k.split("-")
    return f"{CELL_TXT[a]}, {CELL_TXT[b]} days"


# ── step 2 (owner 2026-12-17: "a global auto search — scan all the quants in the db and bring the best quant that really impacts the
# portfolio"): every other finished quant of the person, each added at its best lots to the portfolio's lots of the chosen goal ──
COVER = 0.7                    # a candidate must have traded over at least 70 % of the portfolio's days
ADD_SHOW, ADD_SET = 10, 5      # the list · the best set added together (one by one, each re-checked with the ones before)
COPY_RHO = 0.95                # a near-copy of a quant already in the portfolio (or of one listed)


def extend(cx, cols):
    """the context with extra quants: cols = [(P, LO, KM, KW, cap)] each one column; the correlation shrunk again; a new quant joins the
    group of the quant it moves with most when that is ≥ 0.5, else its own group"""
    P = np.hstack([cx.P] + [c_[0] for c_ in cols])
    LO = np.hstack([cx.LO] + [c_[1] for c_ in cols])
    KM = np.hstack([cx.KM] + [c_[2] for c_ in cols])
    KW = np.concatenate([cx.KW] + [c_[3] for c_ in cols], axis=1)
    cov, _ = shrunk(P)
    raw = np.nan_to_num(np.corrcoef(P.T)) if P.shape[0] > 1 else np.eye(P.shape[1])
    grp = list(cx.grp)
    ng = cx.ng
    for k in range(len(cols)):
        j = cx.Q + k
        r = raw[j, :j]
        b = int(np.argmax(r)) if j else 0
        if j and r[b] >= 0.5:
            grp.append(grp[b])
        else:
            grp.append(ng)
            ng += 1
    cap = np.concatenate([cx.cap, [c_[4] for c_ in cols]])
    side = np.concatenate([cx.side, [c_[5] if len(c_) > 5 else 0 for c_ in cols]]).astype(np.int32)
    return Ctx(P, LO, KM, KW, cx.mon, cov, np.array(grp, np.int32), cap, cx.par, side)


def best_add(cx, base, cols, goal, fr=0.0):
    """the last quant of cols added to `base` lots: its lots 1, 2, 3 … (3 % apart past 30) until a rule breaks — the lots with the goal's best
    number → (lots, numbers) or (0, None) when no lots help. All the sizes worked out together in Rust (`batch`)"""
    ex = extend(cx, cols)
    n = np.concatenate([base, np.zeros(len(cols))])
    j = len(n) - 1
    ks, k = [0], 1
    while k <= min(ex.cap[j], 1e6) and len(ks) < 600:
        ks.append(k)
        k = k + 1 if k < 30 else int(math.ceil(k * 1.03))
    rows = np.repeat(n[None, :], len(ks), axis=0)
    rows[:, j] = ks
    M = batch(ex, rows, goal, None, fr)
    best_k, best_m, miss = 0, M[0], 0
    for kk, m in zip(ks[1:], M[1:]):
        if miss >= 6:
            break
        if m[16] > 0.5:
            miss = 0
            if m[15] > best_m[15]:
                best_k, best_m = kk, m
        else:
            miss += 1
    return best_k, (list(best_m) if best_k else None)


def auto_search(cx, quants, others, days, base, goal, cells, fr, tick, caps_of):
    """→ the quants that make the portfolio better (one by one at their best lots) and the best set of them added together"""
    D = len(days)
    m_base = evaluate(cx, base, goal, floor_rate=fr)
    s_base = cx.P @ base
    ms_base = np.bincount(cx.mon, weights=s_base)
    losing = ms_base < 0
    own_cols = [cx.P[:, j] for j in range(cx.Q)]
    cand = []
    for o in others:
        P1, LO1, KM1, KW1, _ = build([o], days)
        cover = sum(1 for d in o["run_days"] if days[0] <= d <= days[-1]) / max(D, 1)
        if cover < COVER or P1[:, 0].sum() <= 0 or P1[:, 0].std() == 0:
            continue
        x = P1[:, 0]
        near = [quants[j]["id"] for j, col in enumerate(own_cols) if col.std() > 0 and np.corrcoef(col, x)[0, 1] > COPY_RHO]
        if near:
            continue
        sd = sum(side_of(t) for t in o["trades"] if not t.get("illiquid"))
        cand.append({"o": o, "col": (P1, LO1, KM1, KW1, INF, (sd > 0) - (sd < 0))})
    scored = []
    for i, cd in enumerate(cand):
        if i % 20 == 0:
            tick(0.955 + 0.03 * i / max(len(cand), 1), f"The auto search — {i} of {len(cand)} of your other quants")
        k, m = best_add(cx, base, [cd["col"]], goal, fr)
        if k and m[15] > m_base[15]:
            scored.append((m[15], cd, k, m))
    scored.sort(key=lambda t: -t[0])
    top = scored[:ADD_SHOW + 5]
    # the market limit for the ones near the top (reading the volumes of every quant would take long): re-scored within it
    caps = caps_of([t[1]["o"] for t in top]) if top else {}
    out, kept_cols = [], []
    for _j, cd, _k, _m in top:
        capk = caps.get(cd["o"]["id"])
        cap_v = INF if capk is None else max(1.0, float(math.floor(capk)))
        col = cd["col"][:4] + (cap_v, cd["col"][5])
        k, m = best_add(cx, base, [col], goal, fr)
        if not k or m[15] <= m_base[15]:
            continue
        x = col[0][:, 0]
        if any(np.corrcoef(x, y)[0, 1] > COPY_RHO for y in kept_cols):
            continue
        kept_cols.append(x)
        mx = np.bincount(cx.mon, weights=k * x, minlength=len(ms_base))
        fills = int(((ms_base < 0) & (ms_base + mx >= 0)).sum())
        helps = int((losing & (mx > 0)).sum())
        rho = float(np.corrcoef(s_base, x)[0, 1]) if s_base.std() > 0 else 0.0
        cl = defaultdict(lambda: [0.0, 0])
        for i, dd in enumerate(days):
            if cells.get(dd):
                cl[cells[dd]][0] += float(x[i])
                cl[cells[dd]][1] += 1
        best_cell = max(((v[0] / v[1], kk) for kk, v in cl.items() if v[1] >= 20), default=(0, None))[1]
        o = cd["o"]
        out.append({"id": o["id"], "name": o["name"], "what": traits(o["strategy"], o["trades"])["text"], "lots": int(k), "capacity_med": capk,
                    "m": named(m), "corr": round(rho, 2), "fills": fills, "helps": helps, "best_cell": best_cell,
                    "gain": {"score_pct": round(100 * (m[15] - m_base[15]) / max(abs(m_base[15]), 1e-9), 1), "profit": round(m[0] - m_base[0], 0),
                             "dd": round(m[1] - m_base[1], 0), "losing_months": int(m[4] - m_base[4])},
                    "_col": col})
        if len(out) == ADD_SHOW:
            break
    # the best set: added one at a time, each at its best lots with the ones before already in
    chosen, cols, n_cur, m_cur = [], [], base.copy(), m_base
    for _ in range(min(ADD_SET, len(out))):
        best = None
        for it in out:
            if it["id"] in [c_["id"] for c_ in chosen]:
                continue
            ex = extend(cx, cols)
            k, m = best_add(ex, n_cur, [it["_col"]], goal, fr)
            if k and m[15] > m_cur[15] and (best is None or m[15] > best[2][15]):
                best = (it, k, m)
        if not best:
            break
        it, k, m = best
        chosen.append({"id": it["id"], "lots": int(k)})
        cols.append(it["_col"])
        n_cur, m_cur = np.concatenate([n_cur, [k]]), m
    for it in out:
        it.pop("_col")
    return {"scanned": len(others), "eligible": len(cand), "goal": goal, "base": named(m_base), "list": out,
            "set": {"add": chosen, "m": named(m_cur)} if chosen else None}


# ── "Lens recommends" (owner 2026-12-17: "in which way can it help me make more profit"): the few actions with the most effect, each with its
# number — from the goals, the auto search, the playbook, each quant's tests and the capital ──
def advise(cx, quants, g0, goal_sets, now, m_now, m_now_u, auto, play, prof, sides, share, limit, capital, D, first, scale=None):
    out = []
    comp = (scale or {}).get("_comp")
    if comp and not comp.get("market_bound"):                    # grow the size (owner: "I lost most of my money in the scaling")
        rec = next(m_ for m_ in comp["modes"] if m_["key"] == comp["recommended"])
        fix = next(m_ for m_ in comp["modes"] if m_["key"] == "fixed")
        if rec["safe"] and rec["hist"]["profit"] > fix["hist"]["profit"]:
            out.append({"kind": "scale", "gain": 1e12, "text": f"Grow the lots with “{rec['name']}” compounding: on your history {rs(rec['hist']['end'])} instead of "
                        f"{rs(fix['hist']['end'])} without compounding, a worst fall of {rec['hist']['dd_pct']} % and never more than {abs(rec['hist']['low_pct'])} % "
                        f"under your starting money; in 1,000 made-up years {rec['boot']['p_loss']} % ended under the start. Turn it on when you deploy."})
    if scale:
        R = {r["key"]: r for r in scale["rules"]}
        fu, hot = R["full"], R["hot"]
        if hot["whole"]["dd"] > fu["whole"]["dd"] * 1.02 or hot["whole"]["profit"] < fu["whole"]["profit"]:
            out.append({"kind": "trap", "gain": 1e11, "text": f"Never jump to full size after a hot streak: done on this history it made {rs(hot['whole']['profit'])} "
                        f"with a worst fall of {rs(hot['whole']['dd'])}, against {rs(fu['whole']['profit'])} and {rs(fu['whole']['dd'])} at one steady size — "
                        "the bigger lots arrive just before the drawdown."})
        stt = (scale.get("states") or {}).get("states") or []
        base_ = (scale.get("states") or {}).get("base") or 0
        good = [x for x in stt if x.get("sure") and x["vs"] == "better"]
        bad = [x for x in stt if x.get("sure") and x["vs"] == "worse"]
        pct = lambda x: f"{abs(round(100 * (x['mean'] - base_) / base_))} %" if base_ else ""          # noqa: E731
        if good or bad:
            out.append({"kind": "timing", "gain": 5e11, "text": "Your profit curve has a pattern worth using when you scale: "
                        + "; ".join([f"step up after “{x['name'].lower()}” — the next 20 days earned {pct(x)} more ({x['n']} times)" for x in good]
                                    + [f"hold (don't step up) when “{x['name'].lower()}” — the next 20 days earned {pct(x)} less ({x['n']} times)" for x in bad])
                        + ". More than luck in 2,000 random draws."})
        else:
            out.append({"kind": "timing", "gain": 5e11, "text": "Your profit curve shows no timing pattern stronger than luck — scale by fixed steps (earn your "
                        "way up), never by how the last weeks felt."})
        if scale["safe"] < 1:
            out.append({"kind": "safe", "gain": 1e10, "text": f"At full size a bad 3 months (1 in 100) can fall {rs(scale['bad_3m'])} — more than the {rs(limit)} you "
                        f"accept. Stay at or under {int(100 * scale['safe'])} % of these lots."})
    yrs = max(D / 252, 1e-9)
    m, u = g0["m"], g0["unseen"]["m"]
    if m["profit"] > 1.05 * m_now[0] and u["profit"] > m_now_u[0]:
        out.append({"kind": "lots", "goal": g0["key"], "gain": round((m["profit"] - m_now[0]) / yrs, 0),
                    "text": f"Trade the {g0['name']} lots: {rs(m['profit'] / yrs)} a year instead of {rs(m_now[0] / yrs)} with your lots — a drawdown of "
                            f"{rs(m['dd'])} (yours {rs(m_now[1])}). Chosen without the last 30 % of the days, it still made {rs(u['profit'])} there "
                            f"against {rs(m_now_u[0])}."})
    if auto and auto["list"]:
        a = auto["list"][0]
        out.append({"kind": "add", "add": [{"id": a["id"], "lots": a["lots"]}], "gain": round(a["gain"]["profit"] / yrs, 0),
                    "text": f"Add Q{a['id']} {a['name']} × {a['lots']}: {rs(a['gain']['profit'] / yrs)} more a year, the drawdown "
                            f"{'down' if a['gain']['dd'] <= 0 else 'up'} {rs(abs(a['gain']['dd']))}, {a['fills']} losing month{'s' if a['fills'] != 1 else ''} turned into profit."})
    for lv in [x for x in (play or {}).get("levers", []) if x["verdict"] == "helps"][:2]:
        b = play["base"]["unseen"]
        uu = lv["unseen"]
        extra = ""
        if lv["key"] == "vol":
            extra = f" This month's lots: × {lv['extra'].get('now_factor')} of the goal's."
        elif lv["key"] == "equity" and lv["extra"].get("off_now"):
            extra = f" Waiting now: {', '.join(lv['extra']['off_now'][:4])}."
        out.append({"kind": "lever", "lever": lv["key"], "gain": round((uu["profit"] - b["profit"]) / max((D - first) / 252, 1e-9), 0),
                    "text": f"{lv['name']}: on the days its settings never saw it made {rs(uu['profit'])} with a drawdown of {rs(uu['dd'])}, against "
                            f"{rs(b['profit'])} and {rs(b['dd'])} as it is.{extra}"})
    weak = [(q, p_) for q, p_, n in zip(quants, prof, g0["lots"]) if n > 0 and ((p_["decay"] or {}).get("state") == "fading" or
                                                                               (p_["dsr"] is not None and p_["dsr"] < 0.8))]
    if weak:
        out.append({"kind": "trim", "ids": [q["id"] for q, _ in weak], "gain": 0,
                    "text": "Watch " + "; ".join(f"Q{q['id']} {q['name']} ({'fading — its recent trades earn ' + str(round(100 * (p_['decay'].get('pace') or 0))) + ' % of before' if (p_['decay'] or {}).get('state') == 'fading' else 'its edge could be luck'})"
                                                for q, p_ in weak[:3]) + " — fewer lots or paper until it shows its edge again."})
    if not share and 1 in sides and -1 in sides:
        n = np.array(g0["lots"], float)
        m1 = evaluate(cx, n, g0["key"])[3]
        cx.par["share"] = True
        m2 = evaluate(cx, n, g0["key"])[3]
        cx.par["share"] = False
        if m1 - m2 > 0.05 * capital:
            out.append({"kind": "share", "gain": 0, "text": f"Your long and short quants seldom trade at the same time: sharing one capital would free "
                        f"{rs(m1 - m2)} of the {rs(m1)} in trades on the busiest day — turn on “Long and short share the capital”."})
    if g0.get("limited_by") == "market":
        free = capital - m["money"] - limit
        if free > 0.2 * capital:
            out.append({"kind": "market", "gain": 0, "text": f"The market's traded quantity, not your money, stops these lots: {rs(free)} of your capital "
                        "stays free. To use it, add quants on other instruments (the auto search lists the ones that help) or allow a bigger share "
                        "of the market per order (worse fills)."})
    return sorted(out, key=lambda a: -a["gain"])


# ── the analysis ──
def compound_for(P, base_lots, days, mon, capital, limit, cap, KM, settings, quants, threads=1, base=None):
    """the report's `compound` for 1× = base_lots: every way to grow (pfcomp.run), your compound strategy with its proof, why the mix may stop
    growing. The analysis calls it with the goal's lots; the page again with the lots of its table (owner 2026-12-18: "based on the base lot
    size do the compound … if I change the lot size, re-analyse the compound for the new lots")"""
    own1 = pfcomp.own_money1(settings, [q["id"] for q in quants], P, KM, base_lots)   # your money per lot (owner 2026-12-22), else None
    comp = pfcomp.run(P, base_lots, days, mon, capital, limit, cap, KM, own1=own1, use=(settings or {}).get("funded_use", 100))
    if comp:
        comp["base"] = base
        comp["lots1"] = [int(x) for x in base_lots]
        if settings.get("compound_rules"):                                     # your compound strategy (owner 2026-12-18), tested the same way
            try:
                comp["custom"] = pfcomp.run_custom(P, base_lots, days, mon, capital, limit, cap, KM, settings["compound_rules"], threads=threads, own1=own1)
                from . import pfresearch                                   # the same proof as the research, and whether it fades lately
                pfresearch.assess(P, base_lots, cap, KM, capital, limit, settings["compound_rules"], days, comp["custom"], threads=threads, own1=own1)
            except pfcomp.Bad as e:
                comp["custom_error"] = str(e)
        comp["market_bound"] = bool(comp["fmax"] <= 1.0)              # the book can not grow without its risk bending (see pfcomp.fmax_of)
        on_ = base_lots > 0
        if on_.any():                                                   # which quant stops the mix growing (its market fill ÷ its lots is the smallest)
            ratio = np.where(on_, cap / np.where(on_, base_lots, 1), np.inf)
            jb = int(np.argmin(ratio))
            if pfcomp.MARKET_FILL and np.isfinite(ratio[jb]) and cap[jb] < INF:
                comp["bound_by"] = {"id": quants[jb]["id"], "name": quants[jb]["name"], "lots": int(base_lots[jb]), "cap": int(cap[jb])}
    return comp


def analyse(c, quants, settings, n_trials, threads=1, progress=None, t0=None, others=(), caps_of=None, scanned=None):
    t0 = t0 or time.monotonic()
    tick = (lambda f, msg: progress(f, msg)) if progress else (lambda f, msg: True)
    capital, limit = float(settings["capital"]), float(settings["limit"])
    budget = int(settings.get("budget") or BUDGET)
    Q = len(quants)
    first_d = max(q["run_days"][0] for q in quants)
    last_d = min(q["run_days"][-1] for q in quants)
    days = sorted({d for q in quants for d in q["run_days"] if first_d <= d <= last_d})
    D = len(days)
    if D < 60:
        raise ValueError(f"These quants share only {D} trading days — a portfolio needs at least 60 in common")
    # slippage (the analysis's own, else each backtest's) and the shared capital — before anything is worked out
    # each quant at its own slippage if one is set for it, else the portfolio's, else its backtest's (it REPLACES the backtest's, never adds)
    slip_pct, slip_q = settings.get("slippage_pct"), {str(k): v for k, v in (settings.get("slippage_q") or {}).items()}
    for q in quants:
        pct = slip_q.get(str(q["id"]), slip_pct)
        if pct is not None:
            q["trades"] = slip(q["trades"], pct, (q["strategy"].get("options") or {}).get("slippage_pct") or 0)
    share = bool(settings.get("share"))
    kept, sides, left_out = share_capital(quants, days)
    if share:
        for q, t in zip(quants, kept):
            q["trades"] = t
    P, LO, KM, KW, mon = build(quants, days)
    cov, corr = shrunk(P)
    raw = np.corrcoef(P.T) if D > 1 else np.eye(Q)
    raw = np.nan_to_num(raw)
    G = groups(raw)
    grp = np.zeros(Q, np.int32)
    for gi, g in enumerate(G):
        for j in g:
            grp[j] = gi
    cap = np.array([math.floor(q["capacity_med"]) if q.get("capacity_med") is not None else math.inf for q in quants], float)
    cap = np.where(np.isfinite(cap), np.maximum(cap, 1.0), INF)
    mu = P.mean(axis=0)
    good = mu > 0
    n_pos = int(good.sum())
    g_pos = len({int(grp[j]) for j in range(Q) if good[j]})
    sig = np.sqrt(np.clip(np.diag(cov), 0, None))
    w_iv = np.where(good & (sig > 0), 1 / np.where(sig > 0, sig, 1), 0.0)
    v_iv = float(w_iv @ cov @ w_iv)
    dr_iv = float(w_iv @ sig) / math.sqrt(v_iv) if v_iv > 0 else 1.0
    par = {"capital": capital, "limit": limit, "qcap": max(QCAP, 1.2 / max(n_pos, 1)), "gcap": max(GCAP, 1.2 / max(g_pos, 1)),
           "drf": min(DRF, 0.8 * dr_iv) if n_pos > 1 else 0.0, "eps": EPS, "floor_rate": 0.0, "share": share}
    cx = Ctx(P, LO, KM, KW, mon, cov, grp, cap, par, sides)
    first = max(40, int(D * FIRST))
    r = R if K.LIB is not None else R_PY
    # the search's evaluations a history: about 3,500 a quant is plenty for the annealing (measured), never more than the budget allows —
    # a portfolio of 4 quants does not need 1 crore (owner 2026-12-17: "it takes more time for the small ones")
    per = max(3000, min(budget // (len(GOALS) * (2 + 2 * r)), 3500 * Q)) if K.LIB is not None else 600
    engine = "rust" if K.LIB is not None else "python"
    tick(0.35, "Each quant: luck, fading, the market it earns in")
    # 1 · each quant
    srs = [P[:, j].mean() / P[:, j].std(ddof=1) for j in range(Q) if P[:, j].std(ddof=1) > 0]
    sr_var = float(np.var(srs, ddof=1)) if len(srs) > 2 else (float(np.mean(srs)) ** 2 if srs else 0.0)
    reg_by_index = {}
    prof = []
    for j, q in enumerate(quants):
        idx = q["strategy"].get("index")
        if idx not in reg_by_index:
            try:
                reg_by_index[idx] = regimes(c, idx, days) if c is not None else {}
            except Exception:                                    # noqa: BLE001 — no daily candles: no market split
                reg_by_index[idx] = {}
        rg = reg_by_index[idx]
        cells = defaultdict(lambda: [0.0, 0])
        for i, d in enumerate(days):
            k = rg.get(d)
            if k:
                cells[k][0] += float(P[i, j])
                cells[k][1] += 1
        cl = {k: [round(v[0], 0), v[1]] for k, v in cells.items()}
        ranked = sorted(((v[0] / max(v[1], 1), k) for k, v in cells.items() if v[1] >= 20), reverse=True)
        p_dsr = dsr(P[:, j], n_trials, sr_var)
        prof.append({"dsr": None if p_dsr is None else round(p_dsr, 3), "decay": decay(q["trades"]), "cells": cl,
                     "best_cell": ranked[0][1] if ranked else None, "worst_cell": ranked[-1][1] if ranked and ranked[-1][0] < 0 else None})
    # 2 · the goals — within what the market fills on a typical trade, and (when that limits any quant) without that limit
    names = {k: (nm, info) for k, nm, info in GOALS}
    order = ["balanced"] + [k for k, _, _ in GOALS if k != "balanced"]
    modes = [("fill", cap)] + ([("free", np.full(Q, INF))] if (cap < INF).any() else [])
    goal_sets, total_evals = {}, 0
    for mi, (mode, cap_m) in enumerate(modes):
        cxm = Ctx(P, LO, KM, KW, mon, cov, grp, cap_m, par)
        out, bal_profit = [], None
        for gi, key in enumerate(order):
            step = mi * len(order) + gi
            tick(0.4 + 0.55 * step / (len(order) * len(modes)), f"Searching the best lots — {names[key][0]}"
                 + (" (no market limit)" if mode == "free" else "") + f" ({step + 1} of {len(order) * len(modes)})")
            fr = FLOOR * bal_profit / D if key in FLOOR_GOALS and bal_profit and bal_profit > 0 else 0.0
            lots, _js = search(cxm, key, first, r, per, 20261217 + 7919 * CODE[key] + 104729 * mi, threads, fr)
            total_evals += per * (2 + 2 * r)
            full_boot, first_boot = lots[2:2 + r], lots[2 + r:]
            rec = fit(cxm, blend(full_boot, cov), key, 0, D, fr)
            m = evaluate(cxm, rec, key, floor_rate=fr)
            if key == "balanced":
                bal_profit = m[0]
            rec1 = fit(cxm, blend(first_boot, cov), key, 0, first, fr)                  # (the floor is a profit a day)
            unseen = evaluate(cxm, rec1, key, first, D, fr)
            kept = (full_boot > 0).mean(axis=0)
            mean_b = full_boot.mean(axis=0)
            spread = np.where(mean_b > 0, full_boot.std(axis=0) / np.maximum(mean_b, 1e-9), 0.0)
            at_cap = [bool(cap_m[j] < INF and rec[j] >= cap_m[j]) for j in range(Q)]
            limited = ("floor" if key in FLOOR_GOALS else "drawdown" if m[2] >= 0.97 * limit else
                       "capital" if m[3] + limit >= 0.97 * capital else "market" if any(at_cap) else "spread")
            out.append({"key": key, "name": names[key][0], "info": names[key][1], "lots": [int(x) for x in rec], "m": named(m),
                        "unseen": {"lots": [int(x) for x in rec1], "m": named(unseen)}, "at_cap": at_cap, "limited_by": limited,
                        "kept": [round(float(x), 2) for x in kept], "spread": [round(float(x), 2) for x in spread]})
        out.sort(key=lambda g: CODE[g["key"]])
        goal_sets[mode] = out
    now = np.array([max(0, int(q.get("size_now", 1))) for q in quants], float)
    # the market days of the portfolio's main index (the most quants' index) — the losing map and the auto search read them
    idx_main = max({q["strategy"].get("index") for q in quants}, key=lambda i: sum(1 for q in quants if q["strategy"].get("index") == i))
    cells = reg_by_index.get(idx_main) or {}
    # 3 · the auto search, on the saved goal's lots within the market's fill
    goal0 = settings.get("goal") if settings.get("goal") in CODE else "balanced"
    g0 = next(g for g in goal_sets["fill"] if g["key"] == goal0)
    fr0 = FLOOR * next(g for g in goal_sets["fill"] if g["key"] == "balanced")["m"]["profit"] / D if goal0 in FLOOR_GOALS else 0.0
    auto = None
    if scanned is not None:                                       # (the person's other finished quants; those covering too few days are not loaded)
        tick(0.955, f"The auto search — {len(others)} of your other quants")
        auto = auto_search(cx, quants, others, days, np.array(g0["lots"], float), goal0, cells, fr0, tick, caps_of or (lambda os_: {}))
        auto["scanned"] = int(scanned)
    m_now = evaluate(cx, now, "balanced")
    m_now_unseen = evaluate(cx, now, "balanced", first, D)
    # 4 · the playbook: what large books do beyond the sizes, each tested on these quants (engine/pfplay.py)
    tick(0.985, "The playbook — testing what could earn more")
    play = pfplay.run(P, np.array(g0["lots"], float), days, mon, first, limit, capital, cov, [cells.get(d, "") for d in days],
                      [f"Q{q['id']}" for q in quants], cap)
    tick(0.988, "Compounding — every mode on your history and 1,000 made-up years")
    base_lots = np.array(g0["lots"], float)                                   # 1× = the lots your capital supports (the saved goal's)
    comp = compound_for(P, base_lots, days, mon, capital, limit, cap, KM, settings, quants, threads, g0["key"])
    tick(0.99, "When to scale up")
    scale = pfscale.run(P, np.array(g0["lots"], float), days, mon, first, limit, capital, cap, now)
    if scale is not None:
        scale["_comp"] = comp                                     # (the advice reads both; dropped before the report)
    advice = advise(cx, quants, g0, goal_sets, now, m_now, m_now_unseen, auto, play, prof, sides, share, limit, capital, D, first, scale)
    if scale is not None:
        scale.pop("_comp", None)
    tick(0.95, "The report")
    tr = [traits(q["strategy"], q["trades"]) for q in quants]
    qrows = []
    for j, q in enumerate(quants):
        legs = [L for cc in q["strategy"].get("cases") or [] for L in cc.get("legs") or []]
        qrows.append({"id": q["id"], "name": q["name"], "what": tr[j]["text"], "index": tr[j]["index"], "lots": [int(L.get("lots", 1)) for L in legs],
                      "size_now": int(now[j]), "capacity": q.get("capacity"), "capacity_med": q.get("capacity_med"),
                      "group": int(grp[j]), "profit_unit": round(float(P[:, j].sum()), 0), "money_unit": round(float(KM[:, j].max()), 0),
                      **prof[j]})
    gcards = []
    for gi, g in enumerate(G):
        gcards.append({"members": [quants[j]["id"] for j in g], "avg_corr": round(float(np.mean([raw[a, b] for a in g for b in g if a < b])) if len(g) > 1 else 1.0, 2)})
    order = [j for g in G for j in g]                                       # the quants by look-alike group (the correlation table)
    lam = np.clip(np.linalg.eigvalsh(corr), 0, None)
    neff = float(lam.sum() ** 2 / (lam ** 2).sum()) if (lam ** 2).sum() > 0 else 1.0
    return {
        "version": 2, "engine": {"name": engine, "evaluations": total_evals, "histories": 2 + 2 * r, "per_history": per, "threads": threads,
                                 "seconds": round(time.monotonic() - t0, 1)},
        "settings": {**settings, "capital": capital, "limit": limit},
        "rules": {k: round(v, 4) for k, v in par.items() if k != "floor_rate"} | {"floor": FLOOR},
        "period": {"from": days[0], "to": days[-1], "days": D, "first_to": days[first - 1], "unseen_from": days[first] if first < D else None},
        "quants": qrows, "goals": goal_sets["fill"], "goals_free": goal_sets.get("free"),
        "now": {"lots": [int(x) for x in now], "m": named(m_now), "unseen": named(m_now_unseen)},
        "order": order, "corr": [[round(float(corr[a, b]), 3) for b in order] for a in order], "groups": gcards, "eff_bets": round(neff, 2),
        "matrix": {"days": days, "pnl": np.round(P, 2).tolist(), "money": np.round(KM, 0).tolist()},
        "n_trials": int(n_trials), "auto": auto, "play": play, "advice": advice, "scale": scale, "compound": comp,
        "slippage_q": slip_q, "s0": [float((q["strategy"].get("options") or {}).get("slippage_pct") or 0) for q in quants],
        "share": {"on": share, "sides": sides, "left_out": left_out}, "slippage_pct": slip_pct,
        "cells": {"index": idx_main, "days": [cells.get(d, "") for d in days]},
    }


def run(c, job, progress=None, user_id=None, threads=1):
    """the engine job: the quants' finished backtests (the job owner's own only) and the market's volumes, then the analysis"""
    global THREADS
    THREADS = max(1, int(threads))
    own = " AND user_id = %s" if user_id is not None else ""
    t0 = time.monotonic()
    tick = (lambda f, msg: progress(f, msg)) if progress else (lambda f, msg: True)
    ids = [q["run_id"] for q in job["quants"]]
    rows = {r["id"]: r for r in c.execute("SELECT id, strategy, result, trades FROM bt_runs WHERE id = ANY(%s) AND status = 'done'" + own,
                                          (ids,) + ((user_id,) if own else ())).fetchall()}
    quants = []
    for q in job["quants"]:
        r = rows.get(q["run_id"])
        if not r or not r["trades"] or not (r["result"] or {}).get("run_days"):
            raise ValueError(f"{q['name']}: its backtest has no finished result — run it first")
        quants.append({"id": q["id"], "run_id": q["run_id"], "name": q["name"], "strategy": r["strategy"], "trades": r["trades"],
                       "run_days": r["result"]["run_days"], "size_now": q.get("size", 1)})
    if len(quants) < 2:
        raise ValueError("A portfolio needs at least two quants with a finished backtest")
    if max(q["run_days"][0] for q in quants) > min(q["run_days"][-1] for q in quants):
        raise ValueError("These quants' backtests share no common days — run them over overlapping dates")
    fill, win = float(job.get("fill_pct", 10)) / 100, int(job.get("window", 3))

    def caps(qs, tk=None):
        """each backtest's market limit (9 of 10 trades · a typical trade) at this market share and window — from pf_caps when read before
        (a backtest never changes), else from the blocks' volumes, then kept"""
        have = {r["run_id"]: (r["cap"], r["cap_med"]) for r in c.execute(
            "SELECT run_id, cap, cap_med FROM pf_caps WHERE run_id = ANY(%s) AND fill = %s AND win = %s",
            ([q_["run_id"] for q_ in qs], fill, win)).fetchall()}
        need = [q_ for q_ in qs if q_["run_id"] not in have]
        if need:
            v = read_volumes(need, tk, win)
            for q_ in need:
                cp, cm, _ = capacity(q_["trades"], q_["strategy"].get("index"), lambda s_, d_, ref, mi: v.get((s_, d_, _rk(ref), int(mi))), fill)
                have[q_["run_id"]] = (cp, cm)
                c.execute("INSERT INTO pf_caps (run_id, fill, win, cap, cap_med) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                          (q_["run_id"], fill, win, cp, cm))
        return have

    tick(0.05, "Reading each trade's market volume")
    cc = caps(quants, tick)
    for q in quants:
        q["capacity"], q["capacity_med"] = cc[q["run_id"]]
    settings = {k: job[k] for k in ("capital", "limit", "fill_pct", "window", "budget", "goal", "slippage_pct", "slippage_q", "share", "compound_rules") if k in job}
    # the auto search's candidates: the person's other finished quants whose backtest covers most of the portfolio's period
    first_d = max(q["run_days"][0] for q in quants)
    last_d = min(q["run_days"][-1] for q in quants)
    others = []
    oj = {o["run_id"]: o for o in (job.get("others") or [])[:500]}
    if oj:
        tick(0.33, f"Reading your other {len(oj)} quants for the auto search")
        span = (date.fromisoformat(last_d) - date.fromisoformat(first_d)).days
        lo_ = (date.fromisoformat(first_d) + timedelta(days=int(span * (1 - COVER)))).isoformat()
        hi_ = (date.fromisoformat(last_d) - timedelta(days=int(span * (1 - COVER)))).isoformat()
        for r in c.execute("SELECT id, strategy, result -> 'run_days' AS run_days, trades FROM bt_runs WHERE id = ANY(%s) AND status = 'done' "
                           "AND (result -> 'run_days' ->> 0) <= %s AND (result -> 'run_days' ->> -1) >= %s" + own,
                           (list(oj), lo_, hi_) + ((user_id,) if own else ())).fetchall():
            if r["trades"] and r["run_days"]:
                o = oj[r["id"]]
                tr_ = r["trades"]
                if job.get("slippage_pct") is not None:
                    tr_ = slip(tr_, job["slippage_pct"], (r["strategy"].get("options") or {}).get("slippage_pct") or 0)
                others.append({"id": o["id"], "run_id": r["id"], "name": o["name"], "strategy": r["strategy"], "trades": tr_, "run_days": r["run_days"]})

    def caps_of(qs):
        """the market limit (a typical fill) of the auto search's best candidates"""
        cc_ = caps(qs)
        return {q_["id"]: cc_[q_["run_id"]][1] for q_ in qs}
    return analyse(c, quants, settings, int(job.get("n_trials") or len(quants)), threads, progress, t0, others, caps_of, scanned=len(oj))
