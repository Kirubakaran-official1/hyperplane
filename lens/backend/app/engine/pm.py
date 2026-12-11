"""The portfolio manager (owner 2026-12-02: "about ₹1 Cr in my demat … due to the huge lot quantity … within a fraction of a month I lost ~₹60 L
… I was poor on diversification — all the money on 10 – 15 quants … I want an advanced portfolio manager, the best quant manager / research
analyst: position size and scalability, even at ₹10 Cr or ₹100 Cr … I need to sleep in peace with your tool").

A portfolio = finished quants (their latest backtests) + the capital + the loss the owner can live with over 1 – 3 months + how sure. The job
works out, from the quants' own trades and the market's own minute volumes:
  · each quant's P&L a day at 1 unit (the quant exactly as built — a size is a whole multiple of its own lots), its worst point inside the day
    and the money it ties up;
  · hidden concentration: how many independent bets the quants really are, and the groups that win and lose together;
  · the loss over 1 / 2 / 3 months at any set of sizes — the worst stretches in history and 10,000 made-up futures built from blocks of 10
    real days (all quants together, so bad stretches and correlations stay intact);
  · liquidity: how many lots really traded at each entry and exit minute → each quant's capacity, and the price impact that grows with size;
  · the recommended sizes (greedy: the most profit per unit of added tail risk, within the loss limit, the capital, each quant's capacity,
    20 % of the risk per quant, 35 % per group, half weight for a quant that faded);
  · the owner's own sizes against them, a size-vs-risk curve, stress tests, a scaling ladder ₹1 Cr → ₹100 Cr, the quants worth adding, and the
    rules to follow (each quant's stop, the monthly brake).
Nothing here changes how a quant trades: the trades are the backtests' own."""
import math
import time
from collections import defaultdict
from datetime import date

import numpy as np

SEED = 20261202
DAYS_IN = {1: 21, 2: 42, 3: 63}                 # trading days in 1 / 2 / 3 months
BLOCK = 10                                       # the made-up futures: blocks of 10 real days
PATHS, PATHS_FAST = 10000, 3000
IMPACT = 0.01                                    # extra slippage a side when taking a whole minute's quantity (∝ √ share): 10 % → 0.32 %
CAP_USE = 0.70                                   # the busiest day may tie up at most 70 % of the capital
QUANT_CAP, GROUP_CAP = 0.20, 0.35                # one quant / one group: at most this share of the risk
GROUP_RHO = 0.5                                  # quants whose daily P&L moves together at least this much form a group
LADDER = [1e7, 5e7, 1e8, 2.5e8, 1e9]             # ₹1 Cr · 5 Cr · 10 Cr · 25 Cr · 100 Cr
RECENT = 126                                     # the last ~6 months (the fade check)
ROUGH = 1.5                                      # the stress the recommended sizes must survive: every loss this much bigger
OPT_MARGIN, FUT_MARGIN = 0.12, 0.15              # a sold option / a future: margin as a share of the strike (or price) × quantity — an estimate


def rs(x):
    """₹ the Indian way: ₹1.25 Cr · ₹62.4 L · ₹8,450"""
    a, s = abs(float(x)), "−" if x < 0 else ""
    if a >= 1e7:
        return f"{s}₹{a / 1e7:.2f} Cr"
    if a >= 1e5:
        return f"{s}₹{a / 1e5:.1f} L"
    return f"{s}₹{a:,.0f}"


def _mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


# ── one quant, from its backtest ──
def quant_days(trades):
    """{day: [P&L, the day's worst point, money tied up, turnover]} at 1 unit (the quant as built), from its counted trades. A trade held
    overnight books its P&L (and its worst point) on the day it closes; its money is tied up from the day it opened."""
    out = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    run = defaultdict(lambda: [0.0, 0.0])                    # day → [the P&L so far, the worst so far]
    for t in sorted(trades, key=lambda t: (t.get("exit_day") or t["day"], t["entry_time"])):
        if t.get("illiquid"):
            continue
        d = t.get("exit_day") or t["day"]
        r = run[d]
        r[1] = min(r[1], r[0] + min(float(t.get("low", 0.0)), float(t["pnl"]), 0.0))
        r[0] += float(t["pnl"])
        o = out[d]
        o[0] = r[0]
        o[1] = min(r[1], r[0])
        money, turn = 0.0, 0.0
        for L in t.get("legs") or []:
            q, e, x = float(L.get("qty") or 0), float(L.get("entry") or 0), float(L.get("exit") or 0)
            turn += (e + x) * q
            ref = L.get("ref") or []
            if L.get("action") == "sell":
                money += (float(ref[2]) if len(ref) > 2 and ref[0] == "opt" else e) * q * (OPT_MARGIN if ref and ref[0] == "opt" else FUT_MARGIN)
            elif ref and ref[0] == "fut":
                money += e * q * FUT_MARGIN
            else:
                money += e * q
        o2 = out[t["day"]]
        o2[2] = max(o2[2], money)                            # one trade at a time per quant: its biggest
        o[3] += turn
    return dict(out)


def traits(strategy, trades):
    """what a quant is, in words: the market, CE / PE, bought / sold, held overnight or not, when it enters"""
    legs = [L for c in strategy.get("cases") or [] for L in c.get("legs") or []]
    kinds = sorted({("future" if L.get("segment") == "future" else L.get("cp", "?")) + (" sold" if L.get("action") == "sell" else " bought")
                    for L in legs})
    ems = sorted(_mins(t["entry_time"]) for t in trades if not t.get("illiquid"))
    when = ""
    if ems:
        m = ems[len(ems) // 2]
        when = f"entries around {m // 60:02d}:{m % 60:02d}"
    held = any(t.get("exit_day") for t in trades)
    return {"index": strategy.get("index", "?"), "kinds": kinds, "when": when, "held": held,
            "text": " · ".join(x for x in [strategy.get("index", "?"), ", ".join(kinds), "held overnight" if held else "intraday", when] if x)}


# ── liquidity ──
def _rk(ref):
    return tuple(ref) if ref[0] != "opt" else (ref[0], ref[1], float(ref[2]), ref[3])


def read_volumes(quants, tick=None, window=1):
    """{(script, day, contract, minute): the contract's traded quantity in the `window` minutes from that minute} for every leg's entry
    and exit minute of every quant — an order spread over those minutes (owner 2026-12-02: "a ₹100 Cr order doesn't fill in a fraction
    of a second, it takes some seconds") — each day's option chain (or futures) read once from the blocks"""
    from .market import Market
    need = defaultdict(lambda: defaultdict(set))                 # script → (day, chain) → {(contract, minute)}
    for q in quants:
        idx = q["strategy"].get("index")
        for t in q["trades"]:
            if t.get("illiquid"):
                continue
            for L in t.get("legs") or []:
                ref = L.get("ref")
                if not ref:
                    continue
                script = L.get("script") or idx
                for day, minute in ((L.get("ed") or t["day"], L.get("em", t.get("em", 0))),
                                    (L.get("xd") or t.get("exit_day") or t["day"], L.get("xm", t.get("xm", 0)))):
                    need[script][(day, ("opt", ref[1]) if ref[0] == "opt" else ("fut",))].add((_rk(ref), int(minute)))
    out = {}
    done, total = 0, sum(len(v) for v in need.values())
    for script, by_day in need.items():
        days = sorted(d for d, _ in by_day)
        try:
            mk = Market(script, date.fromisoformat(days[0]), date.fromisoformat(days[-1]), warm=0, history=0)
        except Exception:                                        # noqa: BLE001 — no data for that script: no capacity figure
            continue
        pos = {d.isoformat(): i for i, d in enumerate(mk.days)}
        for (day, chain), items in sorted(by_day.items()):
            done += 1
            if tick and done % 200 == 0:
                tick(0.05 + 0.25 * done / max(1, total), f"Market volume: {done:,} of {total:,} trading days")
            di = pos.get(day)
            if di is None:
                continue
            try:
                if chain[0] == "opt":
                    ks, arr = mk.chain(di, chain[1])
                else:
                    ks, arr = None, None
            except Exception:                                    # noqa: BLE001 — a day without that expiry
                continue
            for ref, minute in items:
                try:
                    if ref[0] == "fut":
                        a = mk.fut[int(ref[1])][di]
                    else:
                        k = int(np.argmin(np.abs(ks - float(ref[2]))))
                        a = arr[k, 0 if ref[3] == "CE" else 1]
                except Exception:                                # noqa: BLE001
                    continue
                u = min(max(minute, 0), a.shape[0] - 1)
                v = float(np.nansum(a[u:u + max(1, int(window)), 4]))
                if not v > 0 and u + window < a.shape[0]:        # no trade in the window: the next minute
                    v = float(a[u + window, 4])
                out[(script, day, ref, minute)] = v if v > 0 else 0.0
    return out


def capacity(trades, index, vol, fill):
    """(the units that fit on 9 of 10 trades, the median, the impact coefficient c: impact ₹ a year at m units = c · m^1.5 per traded day)
    — each leg's quantity against fill × the contract's traded quantity at its entry minute and at its exit minute"""
    caps, c_sum, n = [], 0.0, 0
    for t in trades:
        if t.get("illiquid"):
            continue
        fit, imp = math.inf, 0.0
        for L in t.get("legs") or []:
            q, ref = float(L.get("qty") or 0), L.get("ref")
            if not q or not ref:
                continue
            script = L.get("script") or index
            for day, minute, px in ((L.get("ed") or t["day"], L.get("em", t.get("em", 0)), L.get("entry")),
                                    (L.get("xd") or t.get("exit_day") or t["day"], L.get("xm", t.get("xm", 0)), L.get("exit"))):
                v = vol(script, day, ref, minute)
                if v is None:
                    continue
                fit = min(fit, fill * v / q)
                if v > 0:
                    imp += IMPACT * float(px or 0) * q * math.sqrt(q / v)
                else:
                    imp += IMPACT * float(px or 0) * q          # no volume that minute: as if taking it all
        if fit < math.inf:
            caps.append(fit)
            c_sum += imp
            n += 1
    if not caps:
        return None, None, 0.0
    a = np.array(caps)
    return int(np.floor(np.percentile(a, 10))), int(np.floor(np.median(a))), c_sum


# ── risk ──
class Paths:
    """made-up futures of h trading days: blocks of BLOCK real days drawn at random (all quants together) — fixed seed"""
    def __init__(self, n_days, h, n, seed=SEED, last=None):
        rng = np.random.default_rng(seed)
        lo = 0 if last is None else max(0, n_days - last)
        hi = max(lo + 1, n_days - BLOCK + 1)
        nb = -(-h // BLOCK)
        starts = rng.integers(lo, hi, (n, nb))
        idx = (starts[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(n, -1)[:, :h]
        self.idx = np.minimum(idx, n_days - 1)
        self.starts = starts


def worst_drop(x, lo):
    """the deepest fall from a high (the start counts as one) to a low inside each row: x = each day's P&L, lo = each day's worst point
    (≤ min(0, the day's P&L)) — rows of paths or windows"""
    eq = np.cumsum(x, axis=1)
    prev = eq - x
    peak = np.maximum.accumulate(np.maximum(prev, 0.0), axis=1)
    return np.maximum((peak - (prev + lo)).max(axis=1), 0.0)


def windows(n_days, h):
    if n_days < h:
        return np.arange(n_days)[None, :]
    return np.arange(n_days - h + 1)[:, None] + np.arange(h)[None, :]


class Book:
    """the quants on their common days: P (days × quants) at 1 unit, LO the days' worst points, K the money tied up, T the turnover"""
    def __init__(self, days, P, LO, K, T):
        self.days, self.P, self.LO, self.K, self.T = days, P, LO, K, T
        self.D, self.Q = P.shape
        self._paths = {}

    def paths(self, h, n, last=None):
        k = (h, n, last)
        if k not in self._paths:
            self._paths[k] = Paths(self.D, h, n, last=last)
        return self._paths[k]

    def series(self, m, P=None, LO=None):
        P = self.P if P is None else P
        LO = self.LO if LO is None else LO
        return P @ m, LO @ m

    def drops(self, m, h, n=PATHS, P=None, LO=None, last=None):
        s, lo = self.series(m, P, LO)
        ix = self.paths(h, n, last).idx
        return worst_drop(s[ix], lo[ix])

    def history(self, m, h):
        s, lo = self.series(m)
        w = windows(self.D, h)
        d = worst_drop(s[w], lo[w])
        i = int(np.argmax(d)) if len(d) else 0
        return float(d.max()) if len(d) else 0.0, (self.days[int(w[i, 0])], self.days[int(w[i, -1])]) if len(d) else None


def tail(drops, sure):
    return float(np.quantile(drops, 1 - 1 / sure)) if len(drops) else 0.0


def eff_bets(corr):
    """how many independent bets the quants are: (Σλ)² / Σλ² of the correlation matrix — two copies count as one, unrelated ones each"""
    lam = np.clip(np.linalg.eigvalsh(corr), 0, None)
    return float(lam.sum() ** 2 / (lam ** 2).sum()) if (lam ** 2).sum() > 0 else 0.0


def correlation(P):
    sd = P.std(axis=0)
    ok = sd > 0
    C = np.eye(P.shape[1])
    if ok.sum() >= 2:
        C[np.ix_(ok, ok)] = np.corrcoef(P[:, ok].T)
    return np.nan_to_num(C)


def groups(C, rho=GROUP_RHO):
    """quants that win and lose together: average-link merging while two groups' average correlation is ≥ rho → lists of indices
    (cluster sums kept, so a merge costs one row)"""
    n = len(C)
    G = [[i] for i in range(n)]
    S = np.array(C, dtype=float).copy()
    cnt = np.ones(n)
    alive = np.ones(n, bool)
    while alive.sum() > 1:
        A = S / np.outer(cnt, cnt)
        A[~alive, :] = -np.inf
        A[:, ~alive] = -np.inf
        np.fill_diagonal(A, -np.inf)
        k = int(np.argmax(A))
        i, j = divmod(k, n)
        if A[i, j] < rho:
            break
        i, j = min(i, j), max(i, j)
        S[i, :] += S[j, :]
        S[:, i] += S[:, j]
        cnt[i] += cnt[j]
        alive[j] = False
        G[i] += G[j]
        G[j] = []
    return sorted([g for g in G if g], key=lambda g: (-len(g), g[0]))


def risk_shares(cov, m):
    v = cov @ m
    tot = float(m @ v)
    return (m * v / tot) if tot > 0 else np.zeros(len(m))


# ── the sizes ──
def rough(P, LO):
    """a rougher market: every losing day's loss 1.5 × bigger (and the days' worst points with it)"""
    return np.where(P < 0, ROUGH * P, P), ROUGH * LO


class Sizer:
    """greedy whole units: the next unit goes to the quant that adds the most profit (net of price impact) per unit of added tail risk"""
    def __init__(self, book, h, sure, mu, impact, cap, weight, grp_of, n_paths=PATHS_FAST, worst=None):
        self.b, self.h, self.sure, self.mu, self.imp, self.cap, self.w, self.grp = book, h, sure, mu, impact, cap, weight, grp_of
        ix = book.paths(h, n_paths).idx
        P15, L15 = rough(book.P, book.LO)                          # a rougher market: the limit must hold there too
        self.X = [P15[:, i][ix] for i in range(book.Q)]           # each quant's paths at 1 unit (paths × h)
        self.L = [L15[:, i][ix] for i in range(book.Q)]
        self.worst = np.zeros(book.Q) if worst is None else np.asarray(worst, float)   # each quant's worst month at 1 unit
        self.cov = np.cov(book.P.T) if book.Q > 1 else np.array([[float(np.var(book.P[:, 0]))]])
        self.cov = np.atleast_2d(self.cov)

    def tail_of(self, S, Lo):
        return tail(worst_drop(S, Lo), self.sure)

    def profit(self, m):
        """₹ a year, net of the price impact"""
        return float(self.mu @ m - (self.imp * np.power(np.maximum(m, 0), 1.5)).sum())

    def money(self, m):
        return float((self.b.K @ m).max()) if self.b.D else 0.0

    def shares_ok(self, m):
        n = int((m > 0).sum())
        if n < 2:
            return True
        sh = risk_shares(self.cov, m)
        qcap = max(QUANT_CAP, 1.5 / n)
        gs = defaultdict(float)
        for i, g in enumerate(self.grp):
            gs[g] += sh[i]
        ng = len({self.grp[i] for i in range(len(m)) if m[i] > 0})
        gcap = max(GROUP_CAP, 1.2 / max(1, ng))
        return sh.max() <= qcap + 1e-9 and max(gs.values()) <= gcap + 1e-9

    def size(self, limit, capital, start=None, max_steps=40000):
        """the next units go to the quant with the most profit (net of the price impact, its fade weight) per unit of added daily risk;
        each step's pick is then checked on the made-up futures (the 1-in-N loss within the limit) — a quant that would break it, or the
        capital, its capacity or the price impact, stops there (`why`)"""
        Q = self.b.Q
        K = self.b.K
        C = self.cov
        limit = limit * (1 - 1e-9)                                   # (the report sums the same paths in another order)
        m = np.zeros(Q) if start is None else start.astype(float).copy()
        S = sum(self.X[i] * m[i] for i in range(Q)) if m.any() else np.zeros_like(self.X[0])
        Lo = sum(self.L[i] * m[i] for i in range(Q)) if m.any() else np.zeros_like(self.L[0])
        km = K @ m if self.b.D else np.zeros(0)
        why = {i: ("losing" if self.mu[i] <= 0 else "volume") for i in range(Q)}   # what stopped each quant (the report says it)
        live = [i for i in range(Q) if self.mu[i] > 0 and (self.cap[i] is None or self.cap[i] >= 1)]
        cur = self.tail_of(S, Lo) if m.any() else 0.0
        if start is None:
            # first every quant that can take one unit, the most efficient first; then the greedy with the risk caps
            order = sorted(live, key=lambda i: -(self.mu[i] * self.w[i]) / max(1e-9, tail(worst_drop(self.X[i], self.L[i]), self.sure)))
            for i in order:
                t2 = self.tail_of(S + self.X[i], Lo + self.L[i])
                money2 = float((km + K[:, i]).max()) if self.b.D else 0.0
                if t2 <= limit and money2 <= CAP_USE * capital and float(self.worst @ m) + self.worst[i] <= limit:
                    m[i] = 1
                    S, Lo, km, cur = S + self.X[i], Lo + self.L[i], km + K[:, i], t2
                else:
                    why[i] = "limit" if t2 > limit else "capital"
            live = [i for i in live if m[i] >= 1]
        v = C @ m
        var = float(m @ v)
        steps = 0
        while live and steps < max_steps:
            steps += 1
            sd0 = math.sqrt(max(var, 0.0))
            cands = []
            for i in list(live):
                d = max(1, int(m[i] * 0.1))
                if self.cap[i] is not None and m[i] + d > self.cap[i]:
                    d = int(self.cap[i] - m[i])
                    if d < 1:
                        why[i] = "volume"
                        live.remove(i)
                        continue
                if self.b.D and float((km + d * K[:, i]).max()) > CAP_USE * capital:
                    why[i] = "capital"
                    live.remove(i)
                    continue
                gain = (self.mu[i] * d - self.imp[i] * ((m[i] + d) ** 1.5 - m[i] ** 1.5)) * self.w[i]
                if gain <= 0:
                    why[i] = "impact"
                    live.remove(i)
                    continue
                var2 = var + 2 * d * v[i] + d * d * C[i, i]
                dsd = math.sqrt(max(var2, 0.0)) - sd0
                cands.append((gain / max(dsd, 1e-9 * max(1.0, sd0)), i, d, var2))
            if not cands:
                break
            cands.sort(key=lambda x: -x[0])
            caps_on = m.sum() >= 10 * len(live)            # the risk caps once the sizes are big enough to mean shares
            picked = False
            for _, i, d, var2 in cands:
                if caps_on:
                    m2 = m.copy()
                    m2[i] += d
                    if not self.shares_ok(m2):
                        why[i] = "spread"                  # this round only: the others' units make room again
                        continue
                if float(self.worst @ m) + d * self.worst[i] > limit:
                    why[i] = "limit"                       # every quant's worst month at once
                    live.remove(i)
                    continue
                t2 = self.tail_of(S + self.X[i] * d, Lo + self.L[i] * d)
                if t2 > limit:
                    why[i] = "limit"
                    live.remove(i)
                    continue
                m[i] += d
                S, Lo, cur = S + self.X[i] * d, Lo + self.L[i] * d, t2
                if self.b.D:
                    km = km + d * K[:, i]
                v = v + d * C[:, i]
                var = var2
                picked = True
                break
            if not picked:
                break
        self.why = why
        return m.astype(int)


# ── the portfolio optimizer (owner 2026-12-05: "how to optimize the portfolio to use less investment for better results … look how the top quant
# companies do it, from the research … you know the backstory of my loss — it must not happen again") ──
# Every way of sizing below keeps the same rules as the recommended sizes: the 1-in-N loss within the limit in a ROUGHER market (every loss
# 1.5×), every quant's worst month in the same month within the limit, the busiest day within 70 % of the capital, and what the market can
# fill. They differ only in how the units are shared out:
#   · per rupee — the next unit goes where it adds the most profit for each ₹ of capital it needs (the premium tied up at once + the loss to sit
#     through) — the owner's aim
#   · recommended — the most profit per unit of added risk (Sizer.size)
#   · equal — the same number of units of every quant (the plain baseline)
#   · risk parity — units ∝ 1 ÷ each quant's day-to-day swing (Maillard, Roncalli & Teïletche 2010: each brings about the same risk)
#   · HRP — hierarchical risk parity (López de Prado 2016): quants that move together are grouped first, the risk split between the groups,
#     then inside them — steadier out of sample than optimizers that trust the covariance
# and each is also chosen on the first 70 % of the days and checked on the last 30 % (as the optimizer does), so a method that only fits
# the past shows it.
def _fits(sizer, m, limit, capital):
    """the shared rules for a set of whole units"""
    if not m.any():
        return True
    for i in range(len(m)):
        if sizer.cap[i] is not None and m[i] > sizer.cap[i]:
            return False
    if float(sizer.worst @ m) > limit:
        return False
    if sizer.b.D and sizer.money(m) > CAP_USE * capital:
        return False
    S = sum(sizer.X[i] * m[i] for i in range(len(m)) if m[i])
    L = sum(sizer.L[i] * m[i] for i in range(len(m)) if m[i])
    return sizer.tail_of(S, L) <= limit * (1 - 1e-9)


def _scale(sizer, wv, limit, capital, live):
    """the largest whole units in the proportions wv (a quant whose share rounds below one unit gets none) that keep the shared rules"""
    wv = np.where(live, np.maximum(wv, 0.0), 0.0)
    if wv.max() <= 0:
        return np.zeros(len(wv), int)
    wv = wv / wv.max()                                             # (the largest share = 1 unit at scale 1; small shares round to 0)
    capv = np.array([np.inf if c_ is None else float(c_) for c_ in sizer.cap])
    # (a quant at what the market can fill stays there while the others grow — one thin quant must not stop the whole portfolio)
    m_of = lambda s: np.where(live, np.minimum(np.floor(s * wv + 0.5), capv), 0).astype(float)   # noqa: E731
    if not _fits(sizer, m_of(1.0), limit, capital):
        return np.zeros(len(wv), int)
    lo, hi = 1.0, 2.0
    while _fits(sizer, m_of(hi), limit, capital) and hi < 1e6:
        lo, hi = hi, hi * 2
    for _ in range(30):
        mid = (lo + hi) / 2
        if _fits(sizer, m_of(mid), limit, capital):
            lo = mid
        else:
            hi = mid
    return m_of(lo).astype(int)


def _hrp(cov):
    """hierarchical risk parity weights (López de Prado 2016): single-linkage on the correlation distance → the quants in tree order → the
    weight split top-down between each cluster's two halves by their inverse-variance risk"""
    n = len(cov)
    sd = np.sqrt(np.maximum(np.diag(cov), 1e-18))
    corr = np.clip(cov / np.outer(sd, sd), -1, 1)
    dist = np.sqrt(np.maximum(0.0, 0.5 * (1 - corr)))
    clusters = {i: [i] for i in range(n)}
    while len(clusters) > 1:                                       # single linkage: merge the two nearest clusters
        keys = list(clusters)
        best = None
        for a in range(len(keys)):
            for b in range(a + 1, len(keys)):
                d = min(dist[i, j] for i in clusters[keys[a]] for j in clusters[keys[b]])
                if best is None or d < best[0]:
                    best = (d, keys[a], keys[b])
        _, ka, kb = best
        clusters[ka] = clusters[ka] + clusters.pop(kb)
    order = next(iter(clusters.values()))
    w = np.ones(n)

    def cvar(ix):
        c = cov[np.ix_(ix, ix)]
        iv = 1 / np.maximum(np.diag(c), 1e-18)
        iv /= iv.sum()
        return float(iv @ c @ iv)
    parts = [order]
    while parts:
        nxt = []
        for p in parts:
            if len(p) < 2:
                continue
            a, b = p[:len(p) // 2], p[len(p) // 2:]
            va, vb = cvar(a), cvar(b)
            alpha = 1 - va / (va + vb) if va + vb > 0 else 0.5
            w[a] *= alpha
            w[b] *= 1 - alpha
            nxt += [a, b]
        parts = nxt
    return w


def _per_rupee(sizer, limit, capital, live, max_steps=20000):
    """the owner's aim: the next units go to the quant that adds the most profit (net of price impact, its fade weight) for each ₹ of capital
    it needs — the extra premium tied up on the busiest day plus the extra bad-stretch loss (its added daily swing × how far the loss reaches
    beyond the swing now) — while the shared rules hold"""
    Q, K, C = sizer.b.Q, sizer.b.K, sizer.cov
    m = np.zeros(Q)
    km = np.zeros(sizer.b.D)
    for i in sorted([i for i in range(Q) if live[i]], key=lambda i: -sizer.mu[i] * sizer.w[i]):   # a unit of each that fits, the best first
        m2 = m.copy()
        m2[i] = 1
        if _fits(sizer, m2, limit, capital):
            m, km = m2, km + K[:, i]
    alive = [i for i in range(Q) if live[i] and m[i] >= 1]
    var = float(m @ C @ m)
    S = sum(sizer.X[i] * m[i] for i in range(Q) if m[i]) if m.any() else np.zeros_like(sizer.X[0])
    L = sum(sizer.L[i] * m[i] for i in range(Q) if m[i]) if m.any() else np.zeros_like(sizer.L[0])
    cur = sizer.tail_of(S, L) if m.any() else 0.0
    steps = 0
    while alive and steps < max_steps:
        steps += 1
        sd0 = math.sqrt(max(var, 0.0))
        reach = cur / sd0 if sd0 > 0 else 3.0                       # how many daily swings the bad stretch reaches now
        peak0 = float(km.max()) if sizer.b.D else 0.0
        cands = []
        for i in list(alive):
            d = max(1, int(m[i] * 0.1))
            if sizer.cap[i] is not None and m[i] + d > sizer.cap[i]:
                d = int(sizer.cap[i] - m[i])
                if d < 1:
                    alive.remove(i)
                    continue
            gain = (sizer.mu[i] * d - sizer.imp[i] * ((m[i] + d) ** 1.5 - m[i] ** 1.5)) * sizer.w[i]
            if gain <= 0:
                alive.remove(i)
                continue
            var2 = var + 2 * d * float(C[i] @ m) + d * d * C[i, i]
            need = (float((km + d * K[:, i]).max()) - peak0 if sizer.b.D else 0.0) + reach * (math.sqrt(max(var2, 0.0)) - sd0)
            cands.append((gain / max(need, 1.0), i, d, var2))
        if not cands:
            break
        cands.sort(key=lambda x: -x[0])
        picked = False
        for _, i, d, var2 in cands:
            # the shared rules, from the running totals (only this quant's step added): capacity checked above, every worst month together,
            # the busiest day, the 1-in-N loss in a rougher market
            if float(sizer.worst @ m) + d * sizer.worst[i] > limit or (sizer.b.D and float((km + d * K[:, i]).max()) > CAP_USE * capital):
                alive.remove(i)
                continue
            t2 = sizer.tail_of(S + sizer.X[i] * d, L + sizer.L[i] * d)
            if t2 > limit * (1 - 1e-9):
                alive.remove(i)
                continue
            m[i] += d
            km = km + d * K[:, i]
            S, L = S + sizer.X[i] * d, L + sizer.L[i] * d
            cur, var = t2, var2
            picked = True
            break
        if not picked:
            break
    return m.astype(int)


METHODS = [("rupee", "Most profit per rupee"), ("rec", "Recommended (profit per unit of risk)"), ("equal", "Equal units"),
           ("parity", "Risk parity"), ("hrp", "Hierarchical risk parity")]


def allocations(book, sizer, limit, capital, m_rec=None):
    """every method's whole units on this book (the shared rules on its own made-up futures)"""
    Q = book.Q
    live = np.array([sizer.mu[i] > 0 and (sizer.cap[i] is None or sizer.cap[i] >= 1) for i in range(Q)])
    sd = np.sqrt(np.maximum(np.diag(sizer.cov), 1e-18))
    out = {"rupee": _per_rupee(sizer, limit, capital, live),
           "rec": m_rec if m_rec is not None else sizer.size(limit, capital),
           "equal": _scale(sizer, np.ones(Q), limit, capital, live),
           "parity": _scale(sizer, 1 / sd, limit, capital, live)}
    if live.sum() >= 2:
        ix = np.flatnonzero(live)
        w = np.zeros(Q)
        w[ix] = _hrp(sizer.cov[np.ix_(ix, ix)])
        out["hrp"] = _scale(sizer, w, limit, capital, live)
    else:
        out["hrp"] = out["parity"]
    return out


def optimizer(book, sizer, P, LO, K, T, days, h, sure, limit, capital, mu_of, imp, cap, w, grp_of, worst_of, m_rec, months):
    """the methods on the whole period (the sizes to use) and — honest — chosen on the first 70 % of the days, checked on the last 30 %"""
    full = allocations(book, sizer, limit, capital, m_rec)
    D = len(days)
    split = int(D * 0.7)
    test = None
    if D >= 300 and D - split >= 60:
        btr = Book(days[:split], P[:split], LO[:split], K[:split], T[:split])
        str_ = Sizer(btr, h, sure, mu_of(P[:split]), imp, cap, w, grp_of, worst=worst_of(btr))
        ch = allocations(btr, str_, limit, capital)
        bte = Book(days[split:], P[split:], LO[split:], K[split:], T[split:])
        yrs = max((D - split) / 252, 1e-9)
        test = {}
        for k, m in ch.items():
            s, lo = bte.series(m.astype(float))
            worst, _ = bte.history(m.astype(float), min(h, bte.D))
            peak = float((bte.K @ m.astype(float)).max()) if bte.D else 0.0
            test[k] = {"sizes": [int(x) for x in m], "profit_year": round(float(s.sum()) / yrs, 0), "worst_fall": round(worst, 0),
                       "capital_needed": round(peak + worst, 0)}
    rows = []
    for k, name in METHODS:
        m = full[k].astype(float)
        r = measure(book, sizer, m, sure, limit, months)
        need = r["money_peak"] + r["tail"]
        rows.append({"key": k, "name": name, "sizes": [int(x) for x in m], "profit_year": r["profit_year"], "tail": r["tail"],
                     "money_peak": r["money_peak"], "capital_needed": round(need, 0), "return_pct": round(100 * r["profit_year"] / need, 1) if need > 0 else 0.0,
                     "max_drawdown": r["max_drawdown"], "longest_under_days": r["longest_under_days"], "chance_limit": r["chance_limit"],
                     "units": int(m.sum()), "quants": int((m > 0).sum()), "unseen": test.get(k) if test else None})
    # the best: among the ways that use the risk budget (at least 75 % of the largest profit — a tiny portfolio always has a high return on its
    # small capital), the most profit per rupee on the days it never saw when they exist, else over the whole period
    top = max((r_["profit_year"] for r_ in rows), default=0.0)
    full_use = [r_ for r_ in rows if r_["profit_year"] > 0 and r_["profit_year"] >= 0.75 * top] or rows

    def later_roc(r_):
        u = r_.get("unseen")
        if not u:
            return r_["return_pct"]
        need = u["capital_needed"]                                  # (the premium those sizes tied up there + the fall they really had)
        return 100 * u["profit_year"] / need if need > 0 else 0.0
    best = max(full_use, key=lambda r_: (later_roc(r_), r_["return_pct"]))
    return {"methods": rows, "best": best["key"], "split": days[split] if test else None, "split_days": [split, D - split] if test else None}


# ── the report ──
def measure(book, sizer, m, sure, limit, months):
    """everything the page shows for one set of sizes"""
    out = {"sizes": [int(x) for x in m], "profit_year": round(sizer.profit(m), 0), "impact_year": round(float((sizer.imp * np.power(np.maximum(m, 0), 1.5)).sum()), 0),
           "money_peak": round(sizer.money(m), 0), "by_months": {}}
    for mo, h in DAYS_IN.items():
        dr = book.drops(m, h)
        worst, when = book.history(m, h)
        out["by_months"][str(mo)] = {"1in20": round(tail(dr, 20), 0), "1in100": round(tail(dr, 100), 0), "1in1000": round(tail(dr, 1000), 0),
                                     "chance_limit": round(float((dr >= limit).mean()) * 100, 2) if limit > 0 else 0.0,
                                     "worst_history": round(worst, 0), "worst_when": when}
    s, lo = book.series(m)
    eq = np.cumsum(s)
    peak = np.maximum.accumulate(np.maximum(eq, 0))
    under = eq < peak - 1e-9
    prev = np.concatenate([[0.0], eq[:-1]])                       # (the fall: from the highest close BEFORE the day to the day's low —
    peak_prev = np.maximum.accumulate(np.maximum(prev, 0.0))        # as worst_drop; a big up day is not a fall)
    longest, run = 0, 0
    for u in under:
        run = run + 1 if u else 0
        longest = max(longest, run)
    out["max_drawdown"] = round(float(np.maximum(peak_prev - (prev + lo), 0.0).max()), 0) if len(eq) else 0
    out["longest_under_days"] = int(longest)
    out["tail"] = out["by_months"][str(months)][f"1in{sure}"]
    out["chance_limit"] = out["by_months"][str(months)]["chance_limit"]
    return out


def analyse(quants, settings, others=(), progress=None, t0=None):
    """quants = [{id, name, strategy, trades, run_days, size_now, capacity, capacity_med, impact_c}] → the report"""
    t0 = t0 or time.monotonic()
    tick = (lambda f, msg: progress(f, msg)) if progress else (lambda f, msg: True)
    capital = float(settings["capital"])
    months = int(settings.get("months", 2))
    h = DAYS_IN[months]
    sure = int(settings.get("sure", 100))
    limit = float(settings["limit"])
    Q = len(quants)
    # the common period: the days every quant covers
    first = max(q["run_days"][0] for q in quants)
    last = min(q["run_days"][-1] for q in quants)
    days = sorted({d for q in quants for d in q["run_days"] if first <= d <= last})
    D = len(days)
    pos = {d: i for i, d in enumerate(days)}
    P, LO, K, T = (np.zeros((D, Q)) for _ in range(4))
    for j, q in enumerate(quants):
        for d, (p, lo, k, tv) in quant_days(q["trades"]).items():
            i = pos.get(d)
            if i is not None:
                P[i, j], LO[i, j], K[i, j], T[i, j] = p, lo, k, tv
    book = Book(days, P, LO, K, T)
    years = max(D / 252, 1e-9)
    mu = P.sum(axis=0) / years                                   # ₹ a year at 1 unit
    traded_days = np.array([max(1, len({t["day"] for t in q["trades"] if not t.get("illiquid")})) for q in quants])
    run_years = np.array([max(len(q["run_days"]) / 252, 1e-9) for q in quants])
    imp = np.array([q.get("impact_c") or 0.0 for q in quants]) / run_years   # c · m^1.5 ₹ a year
    cap_raw = [q.get("capacity") for q in quants]
    cap = [None if c_ is None else max(1, c_) for c_ in cap_raw]   # 1 lot is the least one can trade: a thin quant stays at 1 (flagged)
    # the fade: the last ~6 months well below the rest
    w = np.ones(Q)
    fade = [False] * Q
    if D > RECENT + 60:
        rec, old = P[-RECENT:].mean(axis=0), P[:-RECENT].mean(axis=0)
        for j in range(Q):
            if old[j] > 0 and rec[j] < 0.5 * old[j]:
                w[j], fade[j] = 0.5, True
    C = correlation(P)
    G = groups(C)
    grp_of = [0] * Q
    for gi, g in enumerate(G):
        for j in g:
            grp_of[j] = gi
    tick(0.35, "Sizing the quants")
    worst1 = np.array([book.history(np.eye(Q)[j], DAYS_IN[1])[0] for j in range(Q)])   # each quant's worst month at 1 unit
    sizer = Sizer(book, h, sure, mu, imp, cap, w, grp_of, n_paths=PATHS, worst=worst1)  # the report's own made-up futures
    m_now = np.array([max(0, int(q.get("size_now", 1))) for q in quants])
    m_rec = sizer.size(limit, capital)
    why_rec = dict(sizer.why)
    now, rec = measure(book, sizer, m_now, sure, limit, months), measure(book, sizer, m_rec, sure, limit, months)
    sh_now, sh_rec = risk_shares(sizer.cov, m_now.astype(float)), risk_shares(sizer.cov, m_rec.astype(float))
    tick(0.5, "The portfolio optimizer — every way of sizing, and how each held on the later days")
    opt = optimizer(book, sizer, P, LO, K, T, days, h, sure, limit, capital,
                    lambda Pp: Pp.sum(axis=0) / max(len(Pp) / 252, 1e-9), imp, cap, np.ones(Q), grp_of,      # (no fade weights: the fade is in the later days)
                    lambda b: np.array([b.history(np.eye(Q)[j], DAYS_IN[1])[0] for j in range(Q)]), m_rec, months)
    tick(0.55, "Stress tests")
    # the size-vs-risk curve
    curve = []
    for f in (0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4):
        m = np.round(m_rec * f).astype(int)
        dr = book.drops(m, h, PATHS_FAST)
        curve.append({"times": f, "profit_year": round(sizer.profit(m), 0), "tail": round(tail(dr, sure), 0),
                      "chance_limit": round(float((dr >= limit).mean()) * 100, 2), "impact_year": round(float((imp * np.power(m, 1.5)).sum()), 0)})
    # stress tests at the recommended sizes
    stress = []
    together = float(worst1 @ m_rec)
    stress.append({"key": "together", "name": "Every quant's worst month in the same month", "loss": round(together, 0), "ok": together <= limit})
    P15, L15 = rough(P, LO)
    t15 = tail(book.drops(m_rec, h, PATHS_FAST, P15, L15), sure)
    stress.append({"key": "vol", "name": "A rougher market: every loss 1.5 × bigger", "loss": round(t15, 0), "ok": t15 <= limit})
    Ps = P - 0.005 * T
    ts = tail(book.drops(m_rec, h, PATHS_FAST, Ps, np.minimum(LO - 0.005 * T, 0)), sure)
    stress.append({"key": "slip", "name": "Fills 0.5 % worse on every order", "loss": round(ts, 0), "ok": ts <= limit,
                   "profit_year": round(float((Ps @ m_rec).sum() / years), 0)})
    if D > RECENT:
        tr_ = tail(book.drops(m_rec, h, PATHS_FAST, last=RECENT), sure)
        rec_profit = float((P[-RECENT:] @ m_rec).sum() / (RECENT / 252))
        stress.append({"key": "recent", "name": "The last 6 months, again and again", "loss": round(tr_, 0), "ok": tr_ <= limit,
                       "profit_year": round(rec_profit, 0)})
    # each quant's years
    yrs = sorted({d[:4] for d in days})
    yearly = [{y: round(float(sum(P[i, j] for i, d in enumerate(days) if d.startswith(y))) * int(m_rec[j]), 0) for y in yrs} for j in range(Q)]
    tick(0.7, "The scaling ladder")
    ladder = []
    pct = limit / capital if capital > 0 else 0.15
    prev = None
    fast = Sizer(book, h, sure, mu, imp, cap, w, grp_of, worst=worst1)         # a guide: 3,000 futures
    for cap_ in LADDER:
        m = fast.size(pct * cap_, cap_, start=prev)
        prev = m
        p = sizer.profit(m)
        gross = float(mu @ m)
        at_cap = [quants[j]["name"] for j in range(Q) if cap[j] is not None and m[j] >= cap[j] and m[j] > 0]
        ladder.append({"capital": cap_, "sizes": [int(x) for x in m], "profit_year": round(p, 0), "return_pct": round(100 * p / cap_, 1),
                       "impact_pct": round(100 * (gross - p) / gross, 1) if gross > 0 else 0.0,
                       "money_peak_pct": round(100 * sizer.money(m) / cap_, 1), "at_capacity": at_cap,
                       "tail": round(tail(book.drops(m, h, PATHS_FAST), sure), 0)})
    tick(0.8, "The quants worth adding")
    add = []
    s_rec = P @ m_rec
    base_ratio = rec["profit_year"] / max(rec["tail"], 1.0)
    for o in others:
        try:
            od = quant_days(o["trades"])
        except Exception:                                        # noqa: BLE001
            continue
        x = np.array([od.get(d, (0, 0, 0, 0))[0] for d in days])
        lx = np.array([od.get(d, (0, 0, 0, 0))[1] for d in days])
        cover = sum(1 for d in o["run_days"] if first <= d <= last) / max(1, D)
        if cover < 0.7 or not x.any() or x.sum() <= 0 or s_rec.std() == 0:
            continue
        unit = max(1, round(0.1 * s_rec.std() / max(x.std(), 1e-9)))
        ix = book.paths(h, PATHS_FAST).idx
        S2, L2 = (s_rec + unit * x)[ix], (book.LO @ m_rec + unit * lx)[ix]
        t2 = tail(worst_drop(S2, L2), sure)
        p2 = rec["profit_year"] + unit * float(x.sum()) / years
        ratio = p2 / max(t2, 1.0)
        rho = float(np.corrcoef(s_rec, x)[0, 1]) if x.std() > 0 else 0.0
        add.append({"id": o["id"], "name": o["name"], "units": int(unit), "better_pct": round(100 * (ratio / base_ratio - 1), 1) if base_ratio > 0 else 0.0,
                    "corr": round(rho, 2), "what": traits(o.get("strategy") or {}, o["trades"])["text"], "profit_year": round(unit * float(x.sum()) / years, 0),
                    "_x": x})
    kept = []
    for a_ in sorted([a for a in add if a["better_pct"] > 0], key=lambda a: -a["better_pct"]):
        if any(a_["_x"].std() > 0 and k["_x"].std() > 0 and np.corrcoef(a_["_x"], k["_x"])[0, 1] > 0.95 for k in kept):
            continue                                             # a near-copy of one already listed
        kept.append(a_)
        if len(kept) == 6:
            break
    add = [{k: v for k, v in a_.items() if k != "_x"} for a_ in kept]
    tick(0.9, "The report")
    # the rules: each quant's stop (1.5 × its own 1-in-N fall over the horizon at its size) and the monthly brake
    rules_q = []
    for j in range(Q):
        if m_rec[j] <= 0:
            continue
        e = np.zeros(Q)
        e[j] = m_rec[j]
        own = tail(book.drops(e, h, PATHS_FAST), sure)
        rules_q.append({"id": quants[j]["id"], "pause_at": round(1.5 * own, 0)})
    tr = [traits(q["strategy"], q["trades"]) for q in quants]
    gcards = []
    for gi, g in enumerate(G):
        names = [quants[j]["name"] for j in g]
        common = [k for k in ("index",) if len({tr[j][k] for j in g}) == 1]
        kinds = set.intersection(*[set(tr[j]["kinds"]) for j in g]) if g else set()
        ems = sorted(_mins(t["entry_time"]) for j in g for t in quants[j]["trades"] if not t.get("illiquid"))
        when = f"around {ems[len(ems) // 2] // 60:02d}:{ems[len(ems) // 2] % 60:02d}" if ems else ""
        label = " · ".join(([tr[g[0]]["index"]] if common else []) + sorted(kinds) + ([when] if when else [])) or "Mixed"
        gcards.append({"members": [quants[j]["id"] for j in g], "names": names, "label": label,
                       "share_now": round(100 * float(sum(sh_now[j] for j in g)), 1), "share_rec": round(100 * float(sum(sh_rec[j] for j in g)), 1),
                       "avg_corr": round(float(np.mean([C[a, b] for a in g for b in g if a < b])) if len(g) > 1 else 1.0, 2)})
    neff = eff_bets(C)
    now_rough = tail(book.drops(m_now, h, PATHS_FAST, P15, L15), sure)
    now_together = float(worst1 @ m_now)
    now.update(rough=round(now_rough, 0), together=round(now_together, 0))
    rec.update(rough=round(t15, 0), together=round(together, 0))
    too_big = now["tail"] > limit or now_rough > limit or now_together > limit
    # the checklist
    checks = []
    checks.append({"ok": neff >= min(6.0, 0.6 * Q), "text": f"Your {Q} quants behave like {neff:.1f} independent bets"
                   + ("" if neff >= min(6.0, 0.6 * Q) else " — many of them win and lose on the same days")})
    checks.append({"ok": not too_big, "text": f"At your own sizes a 1-in-{sure} {months}-month loss is {rs(now['tail'])}, {rs(now_rough)} in a rougher "
                   f"market and {rs(now_together)} if every quant had its worst month together — "
                   + ("all within" if not too_big else "more than") + f" your maximum drawdown of {rs(limit)}"})
    checks.append({"ok": True, "text": f"At the recommended sizes: {rs(rec['tail'])} · {rs(t15)} in a rougher market · {rs(together)} with every worst month "
                   f"together (chance of reaching {rs(limit)}: {rec['chance_limit']:.1f} %)"})
    big = max(gcards, key=lambda g: g["share_now"]) if gcards else None
    if big and len(big["members"]) > 1:
        checks.append({"ok": big["share_now"] <= GROUP_CAP * 100, "text": f"The biggest group ({big['label']}, {len(big['members'])} quants) carries "
                       f"{big['share_now']:.0f} % of the risk at your sizes"})
    over = [quants[j]["name"] for j in range(Q) if cap_raw[j] is not None and m_now[j] > cap_raw[j]]
    checks.append({"ok": not over, "text": "Every quant's size fits the market's traded quantity" if not over
                   else f"{len(over)} quant{'s' if len(over) > 1 else ''} trade more than the market's volume allows: {', '.join(over[:3])}"})
    faded = [quants[j]["name"] for j in range(Q) if fade[j]]
    checks.append({"ok": not faded, "text": "No quant has faded in the last 6 months" if not faded
                   else f"{len(faded)} quant{'s' if len(faded) > 1 else ''} earned less than half as much in the last 6 months: {', '.join(faded[:3])}"})
    losers = [quants[j]["name"] for j in range(Q) if mu[j] <= 0]
    if losers:
        checks.append({"ok": False, "text": f"{len(losers)} quant{'s' if len(losers) > 1 else ''} lost money over the common period and get no size: {', '.join(losers[:3])}"})
    checks.append({"ok": D >= 500, "text": f"{D} common trading days ({days[0] if days else '—'} → {days[-1] if days else '—'})"
                   + ("" if D >= 500 else " — under 2 years: the figures are less sure")})
    used = rec["tail"] / limit if limit > 0 else 0.0
    reasons = [why_rec.get(j) for j in range(Q) if m_rec[j] > 0]
    top = max(set(reasons), key=reasons.count) if reasons else "limit"
    STOP_TXT = {"limit": "the maximum drawdown you can handle", "capital": "your capital", "volume": "the market's traded quantity",
                "spread": "keeping the risk spread (no group above its share)", "impact": "the price impact of bigger orders", "losing": "—"}
    checks.append({"ok": used >= 0.6 or top == "limit", "text": f"The recommended sizes use {100 * used:.0f} % of your loss limit — the sizes stop at "
                   f"{STOP_TXT.get(top, top)}" + ("" if top != "spread" else "; more independent quants would let the rest be used")})
    checks.append({"ok": rec["money_peak"] <= CAP_USE * capital, "text": f"The busiest day ties up {rs(rec['money_peak'])} of your {rs(capital)}"})
    verdict = ("too_big" if too_big else "concentrated" if neff < min(6.0, 0.6 * Q) else "ok") if rec["profit_year"] > 0 else "rethink"
    qrows = []
    for j, q in enumerate(quants):
        legs = [L for c in q["strategy"].get("cases") or [] for L in c.get("legs") or []]
        qrows.append({"id": q["id"], "name": q["name"], "what": tr[j]["text"], "index": tr[j]["index"], "lots": [int(L.get("lots", 1)) for L in legs],
                      "size_now": int(m_now[j]), "size_rec": int(m_rec[j]), "profit_unit_year": round(float(mu[j]), 0),
                      "worst_month_unit": round(float(worst1[j]), 0), "capacity": cap_raw[j], "capacity_med": q.get("capacity_med"),
                      "share_now": round(100 * float(sh_now[j]), 1), "share_rec": round(100 * float(sh_rec[j]), 1), "group": grp_of[j], "faded": fade[j],
                      "yearly": yearly[j], "money_unit": round(float(K[:, j].max()), 0), "impact_c": round(float(imp[j]), 2),
                      "trades": int(sum(1 for t in q["trades"] if not t.get("illiquid"))), "traded_days": int(traded_days[j]),
                      "stops_at": why_rec.get(j, "limit")})
    order = [j for g in G for j in g]
    return {
        "verdict": verdict, "checks": checks,
        "settings": {**settings, "days_in": h},
        "period": {"from": days[0] if days else None, "to": days[-1] if days else None, "days": D},
        "quants": qrows, "corr": [[round(float(C[a, b]), 2) for b in order] for a in order], "order": order, "groups": gcards,
        "eff_bets": round(neff, 2), "now": now, "rec": rec, "budget_used_pct": round(100 * used, 1), "limited_by": top, "curve": curve, "stress": stress, "ladder": ladder, "add": add,
        "rules": {"quants": rules_q, "brake": round(0.5 * limit, 0)}, "optimizer": opt,
        "matrix": {"days": days, "pnl": np.round(P, 2).tolist(), "low": np.round(LO, 2).tolist(), "money": np.round(K, 0).tolist(),
                   "starts": book.paths(h, PATHS).starts.tolist(), "block": BLOCK, "impact": [round(float(x), 4) for x in imp], "mu": [round(float(x), 2) for x in mu]},
        "seconds": round(time.monotonic() - t0, 1),
    }


def run(c, job, progress=None, user_id=None):
    """the engine job: load the quants' backtests and the market's volumes, then analyse (only the job owner's own backtests — a second
    line behind the API's user check, 2026-12-10 multi-tenant)"""
    own = " AND user_id = %s" if user_id is not None else ""
    from .market import Market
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
        quants.append({"id": q["id"], "name": q["name"], "strategy": r["strategy"], "trades": r["trades"], "run_days": r["result"]["run_days"],
                       "size_now": q.get("size", 1)})
    if len(quants) < 2:
        raise ValueError("A portfolio needs at least two quants with a finished backtest")
    first = max(q["run_days"][0] for q in quants)
    last = min(q["run_days"][-1] for q in quants)
    if first > last:
        raise ValueError("These quants' backtests share no common days — run them over overlapping dates")
    tick(0.05, "Reading each trade's market volume")
    fill = float(job.get("fill_pct", 10)) / 100
    vols = read_volumes(quants, tick, int(job.get("window", 3)))
    for q in quants:
        q["capacity"], q["capacity_med"], q["impact_c"] = capacity(q["trades"], q["strategy"].get("index"),
                                                                 lambda s_, d_, ref, mi: vols.get((s_, d_, _rk(ref), int(mi))), fill)
    others = []
    if job.get("others"):
        oids = [o["run_id"] for o in job["others"]][:200]
        names = {o["run_id"]: o for o in job["others"]}
        for r in c.execute("SELECT id, strategy, result, trades FROM bt_runs WHERE id = ANY(%s) AND status = 'done'" + own,
                           (oids,) + ((user_id,) if own else ())).fetchall():
            if r["trades"] and (r["result"] or {}).get("run_days"):
                o = names[r["id"]]
                others.append({"id": o["id"], "name": o["name"], "strategy": r["strategy"], "trades": r["trades"], "run_days": r["result"]["run_days"]})
    settings = {k: job[k] for k in ("capital", "limit", "months", "sure", "fill_pct", "window") if k in job}
    return analyse(quants, settings, others, progress, t0)
