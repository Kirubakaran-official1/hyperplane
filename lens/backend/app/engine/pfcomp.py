"""The compounder (owner 2026-12-17: "auto-compound in live — it tracks my amount in the account and the quants, and compounds to the next level
by itself, with a proper drawdown … it must never compound the wrong way; compounding can also bring a portfolio to a loss … safe, aggressive
… all must be safe, never wipe my investment — the return OF investment matters more than the return ON it").

ONE rule (`step`, numpy over any number of accounts at once) is used by the backtest, by the 1,000 made-up years and by the live account —
so live does exactly what was tested. The size is a multiple f of the starting lots (1× = the lots sized for the starting capital C0):

  1. compound only out of PROFIT: base = (C0 + reinvest × profit) ÷ C0 above the start; under the start the size stays (losses meet 2 and 3)
  2. the drawdown brake: once the fall from the account's high reaches `brake` × the drawdown it may take (your limit L, growing with the
     account), the size is halved — full again only at a new high
  3. the protected floor (the return OF your investment): floor = C0 − `floor` × L. The size is capped so that a bad 3 months (1 in 100, at
     1× = U) can not take the account below it: f ≤ (account − floor) ÷ U. At or under the floor the account STOPS (no lots) until you start it
  4. up slowly, down at once: a step up is +¼ at most, only at a new high, at most every 5 trading days; any step down acts the next day
  5. never above the 1,000-lot cap or the money (the busiest day's money at f ≤ the account); each quant also stops at its own market fill
Sizes are steps of ¼, the lots rounded down but each quant of the book keeps at least one lot — and the risk checks use that REAL size
(`eff`): if even that is too much near the floor, the size goes to 0. Decided after a day's close, acting from the next day.

The modes (all with every rule; only how much they reinvest and how close to the limit they let the account go differ):"""
import math

import numpy as np

MODES = {
    "safe": {"name": "Safe", "reinvest": 0.5, "brake": 0.3, "floor": 0.5,
             "say": "Reinvests half the profit, halves the lots after a fall of 30 % of your limit, protects all but half of your limit."},
    "balanced": {"name": "Balanced", "reinvest": 0.75, "brake": 0.4, "floor": 0.75,
                 "say": "Reinvests three quarters of the profit, halves after 40 % of your limit, protects all but three quarters of it."},
    "aggressive": {"name": "Aggressive", "reinvest": 1.0, "brake": 0.5, "floor": 1.0,
                   "say": "Reinvests all the profit, halves after half your limit, may use the whole limit — still never below it."},
}
STEP, WAIT, F_MAX = 0.25, 5, 1_000_000.0     # owner 2026-12-22 ("no ceiling"): the backtest's compounding has no size top (was 1,000 lots a quant)
LOTS_MAX = 1_000_000.0                       # lots of one quant the backtest may reach — in effect none (live still holds 1,000 a deployment)
YEAR, PATHS, BLOCK = 252, 1000, 10


QCAP, GCAP, DR_KEEP = 0.25, 0.40, 0.90   # the analysis's own spread rules (engine/pf.py QCAP / GCAP)
# owner 2026-12-18: "remove the market fill concept completely — no market fill, no restriction" — compounding grows every quant exactly with
# the size (whole lots, at most 1,000 a deployment); a quant's market fill no longer holds it (or the book) back. True brings the fill back.
MARKET_FILL = False


def fill(cap, n):
    """the market fill each compounding path uses: the quants' fills, or none at all (MARKET_FILL off)"""
    return np.asarray(cap, float) if (MARKET_FILL and cap is not None) else np.full(n, 1e15)


def fmax_of(lots1, cap=None, P=None):
    """the largest size the compounder may reach (owner 2026-12-18: "if you compound you have to compound in the same way … everything must be
    diversified properly — CE to PE, different correlation, different strategy"; then, with every way stuck at 1×: "even after the re-analyse
    it shows the same as no compounding — why"). Every quant grows by the size f, a quant at its market's fill stays there — and the size
    stops before the book's risk bends: no quant above max(¼, its share at 1×) + 3 points of the risk, no group of look-alikes above
    max(40 %, its share at 1×) + 3 points, the diversification ratio not under 90 % of the 1× one (the analysis's own spread rules), never
    above 1,000 lots or F_MAX. Without the day profits (P) only the strict rule: no quant held back at all"""
    l1 = np.asarray(lots1, float)
    on = l1 > 0
    if not on.any():
        return 1.0
    top = min(F_MAX, LOTS_MAX / float(l1[on].max()))
    capv = fill(cap, len(l1))
    strict = float((capv[on] / l1[on]).min())
    if P is None or strict >= top:
        return max(1.0, math.floor(min(top, strict) / STEP + 1e-9) * STEP)
    P = np.asarray(P, float)
    cov = np.cov(P.T) if P.shape[0] > 1 else np.eye(len(l1))
    cov = np.atleast_2d(cov)
    sig = np.sqrt(np.clip(np.diag(cov), 0, None))
    corr = np.nan_to_num(np.corrcoef(P.T)) if P.shape[0] > 1 else np.eye(len(l1))
    from .pm import groups
    grp = np.zeros(len(l1), int)
    for gi, g in enumerate(groups(np.atleast_2d(corr))):
        for j in g:
            grp[j] = gi

    def spread(n):
        cn = cov @ n
        v = float(n @ cn)
        if v <= 0:
            return 0.0, 0.0, 0.0
        sh = n * cn / v
        return float(sh.max()), float(np.bincount(grp, weights=sh).max()), float(n @ sig) / math.sqrt(v)
    q1, g1, d1 = spread(lots_at(l1, np.array([1.0]), capv)[0])
    qlim, glim = max(QCAP, q1) + 0.03, max(GCAP, g1) + 0.03
    best, f = 1.0, 1.0 + STEP
    while f <= top + 1e-9:
        q, g, d = spread(lots_at(l1, np.array([f]), capv)[0])
        if q > qlim or g > glim or d < DR_KEEP * d1:
            break
        best = f
        f += STEP
    return best


def unit_risk(s1, seed=20261217, n=2000, h=63):
    """U: the fall of a bad 3 months (1 in 100 of n made-up stretches of h days, blocks of 10 real days) at 1× — `s1` the day profit at 1×"""
    D = len(s1)
    if D < BLOCK + 1:
        return float(max(0.0, -np.sum(np.minimum(s1, 0))))
    rng = np.random.default_rng(seed)
    st = rng.integers(0, D - BLOCK + 1, (n, -(-h // BLOCK)))
    ix = np.minimum((st[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(n, -1)[:, :h], D - 1)
    cum = np.cumsum(s1[ix], axis=1)
    falls = (np.maximum.accumulate(np.maximum(cum, 0.0), axis=1) - cum).max(axis=1)
    return float(np.quantile(falls, 0.99))


def init(n, C0):
    """the state of n accounts at the start"""
    return {"eq": np.full(n, float(C0)), "high": np.full(n, float(C0)), "f": np.ones(n), "last_up": np.full(n, -10 ** 6), "stopped": np.zeros(n, bool),
            "braked": np.zeros(n, bool), "day": 0}


def start(n, P):
    """n accounts at the start, already at the size the rules allow (Safe may start under 1× when a bad 3 months at 1× is more than its cushion)"""
    st = init(n, P["C0"])
    st["f"] = target(st, P)[0]
    return st


def eff(f, lots1):
    """the real size of a nominal size f once the lots are whole (each quant in the book keeps at least one lot): the largest of its quants'
    lots ÷ their 1× lots — what the risk checks use"""
    f = np.atleast_1d(np.asarray(f, float))
    l1 = np.asarray(lots1, float)
    on = l1 > 0
    if not on.any():
        return np.zeros(len(f))
    n = np.maximum(np.floor(np.outer(f, l1[on]) + 1e-9), 1.0)
    return np.where(f > 0, (n / l1[on][None, :]).max(axis=1), 0.0)


def target(st, P):
    """the size the rules allow for the next day (before 'up slowly') — and why"""
    C0, L, U = P["C0"], P["L"], max(P["U"], 1e-9)
    eq, high = st["eq"], st["high"]
    floor = C0 - P["floor"] * L
    # compound only out of profit; under the start the size stays (a small dip must not cut a 1-lot book to nothing) — losses are met by the
    # brake below and, near the floor, by the cushion check
    base = np.where(eq >= C0, (C0 + P["reinvest"] * (eq - C0)) / C0, 1.0)
    Lt = L * np.maximum(eq, C0) / C0                            # the drawdown it may take grows with the account
    braked = (high - eq) >= P["brake"] * Lt
    base = np.where(braked, base * 0.5, base)
    cppi = (eq - floor) / U                                     # a bad 3 months can not cross the floor
    money = (eq / P["money1"]) if P.get("money1") else np.full(len(eq), F_MAX)
    t = np.minimum.reduce([base, cppi, np.full(len(eq), float(P.get("fmax", F_MAX))), money])
    t = np.floor(np.maximum(t, 0.0) / STEP + 1e-9) * STEP
    if P.get("lots1") is not None:                             # whole lots (≥ 1 a quant) can be more than t: step down until the REAL size fits
        for _ in range(int(F_MAX / STEP) + 1):
            e = eff(t, P["lots1"])
            over = (t > 0) & ((e * U > eq - floor + 1e-9) | (e > base + 1e-9) | (e * P.get("money1", 0) > eq + 1e-9))
            if not over.any():
                break
            t = np.where(over, np.maximum(t - STEP, 0.0), t)
    return t, braked, floor


def step(st, pnl, P):
    """one day for every account: its profit (₹, at the size it traded) → the state for the next day. P = {C0, L, U, reinvest, brake, floor,
    fmax, money1}"""
    eq = st["eq"] + pnl
    high = np.maximum(st["high"], eq)
    day = st["day"] + 1
    s2 = {**st, "eq": eq, "high": high, "day": day}
    t, braked, floor = target(s2, P)
    stopped = st["stopped"] | (eq <= floor)
    f0 = st["f"]
    at_high = eq >= high - 1e-9
    can_up = at_high & (day - st["last_up"] >= P.get("wait", WAIT)) & ~stopped
    up = (t > f0 + 1e-9) & can_up
    f = np.where(t < f0 - 1e-9, t, f0)                          # down at once
    f = np.where(up, np.minimum(t, f0 + P.get("up", STEP)), f)  # up: one step, at a new high, every 5 days at most (an edited copy: its own)
    f = np.where(stopped, 0.0, f)
    last_up = np.where(up, day, st["last_up"])
    return {"eq": eq, "high": high, "f": f, "last_up": last_up, "stopped": stopped, "braked": braked, "day": day}


def lots_at(lots1, f, cap=None):
    """whole lots for a size f (rounded down; each quant of the book keeps at least one lot while f > 0), never above its market or 1,000"""
    f = np.atleast_1d(np.asarray(f, float))
    n = np.floor(np.outer(f, lots1) + 1e-9)
    n = np.where((f[:, None] > 0) & (np.asarray(lots1)[None, :] > 0), np.maximum(n, 1.0), n)
    if cap is not None:
        n = np.minimum(n, cap[None, :])
    return np.minimum(n, LOTS_MAX)


def simulate(P_days, lots1, prm, cap=None, f_fixed=None, naive=False):
    """one account over the real days: P_days (D × Q, profit at 1 lot of each quant); returns the day profit, the size and the account"""
    D = len(P_days)
    st = start(1, prm)
    pnl, fs, eqs = np.zeros(D), np.zeros(D), np.zeros(D)
    for d in range(D):
        f = np.array([1.0 if f_fixed else (st["eq"][0] / prm["C0"] if naive else st["f"][0])])
        if naive:                                                # (it keeps the mix too: never past the size where the first quant stops)
            f = np.minimum(np.maximum(np.floor(np.maximum(f, 0) / STEP + 1e-9) * STEP, STEP), float(prm.get("fmax", F_MAX)))
        n = lots_at(lots1, f, cap)[0]
        v = float(P_days[d] @ n)
        pnl[d], fs[d] = v, f[0]
        if f_fixed or naive:
            st = {**st, "eq": st["eq"] + v, "high": np.maximum(st["high"], st["eq"] + v), "day": st["day"] + 1}
        else:
            st = step(st, np.array([v]), prm)
        eqs[d] = st["eq"][0]
    return pnl, fs, eqs, st


def paths(P_days, lots1, prm, cap=None, n=PATHS, days=YEAR, rough=1.0, seed=7, mode="rule"):
    """n made-up years (blocks of 10 real days, every quant together) of one rule, all accounts at once → their ends, lowest points, falls"""
    D = len(P_days)
    rng = np.random.default_rng(seed)
    st_ = rng.integers(0, max(1, D - BLOCK + 1), (n, -(-days // BLOCK)))
    ix = np.minimum((st_[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(n, -1)[:, :days], D - 1)
    Pd = P_days if rough == 1.0 else np.where(P_days < 0, P_days * rough, P_days)
    st = start(n, prm)
    low = st["eq"].copy()
    worst_dd = np.zeros(n)
    hit = np.zeros(n, bool)
    floor = prm["C0"] - prm["floor"] * prm["L"]
    for d in range(days):
        if mode == "fixed":
            f = np.ones(n)
        elif mode == "naive":
            f = np.minimum(np.maximum(np.floor(np.maximum(st["eq"] / prm["C0"], 0) / STEP + 1e-9) * STEP, STEP), float(prm.get("fmax", F_MAX)))
        else:
            f = st["f"]
        L = lots_at(lots1, f, cap)                               # n × Q
        v = (Pd[ix[:, d]] * L).sum(axis=1)
        if mode in ("fixed", "naive"):
            eq = st["eq"] + v
            st = {**st, "eq": eq, "high": np.maximum(st["high"], eq), "day": st["day"] + 1}
        else:
            st = step(st, v, prm)
        low = np.minimum(low, st["eq"])
        worst_dd = np.maximum(worst_dd, (st["high"] - st["eq"]) / st["high"])
        hit |= st["eq"] <= floor
    return {"end": st["eq"], "low": low, "dd": worst_dd, "floor_hit": hit}


def _hist_stats(days, mon, pnl, eqs, fs, C0):
    if not len(pnl):
        return {}
    high = np.maximum.accumulate(np.maximum(eqs, C0))
    dd_rs = high - eqs
    dd_pct = dd_rs / high
    ms = np.bincount(mon - mon[0], weights=pnl)
    under = 0
    run = 0
    for v in dd_rs:
        run = run + 1 if v > 1e-6 else 0
        under = max(under, run)
    two = next((days[i] for i, e in enumerate(eqs) if e >= 2 * C0), None)
    kelly = kelly_days(pnl, np.concatenate([[C0], eqs[:-1]]))
    nmon = int(mon[-1] - mon[0] + 1) if len(mon) else 1
    ups = int(np.sum(np.diff(fs) > 1e-9))
    downs = int(np.sum(np.diff(fs) < -1e-9))
    stop = next((days[i] for i, f in enumerate(fs) if f == 0 and i > 0), None)
    return {"end": round(float(eqs[-1]), 0), "profit": round(float(eqs[-1] - C0), 0), "ret_pct": round(100 * float(eqs[-1] - C0) / C0, 1),
            "dd": round(float(dd_rs.max()), 0), "dd_pct": round(100 * float(dd_pct.max()), 2), "low": round(float(min(C0, eqs.min())), 0),
            "low_pct": round(100 * float(min(C0, eqs.min()) - C0) / C0, 2), "worst_month": round(float(min(0.0, ms.min())), 0),
            "under_days": int(under), "double_on": two, "ups": ups, "downs": downs, "stopped_on": stop, "f_end": round(float(fs[-1]), 2),
            "f_max": round(float(fs.max()), 2), "kelly": round(kelly, 2),
            "chg_month": round(float(np.sum(np.abs(np.diff(np.concatenate([[fs[0]], fs]))) > 1e-9)) / max(1, nmon), 2)}


def kelly_of(sw, nw, sl, nl):
    """Kelly as on the quant pages, from the account's days: win rate − (1 − win rate) ÷ (average winning day ÷ average losing day), the days
    as returns (the day's profit ÷ the account before it). It does not move when the size is simply larger (both sides scale) — it rises only
    when compounding puts the bigger size on the better days (owner 2026-12-18: "compounding can increase the Kelly")"""
    sw, nw, sl, nl = (np.asarray(x, float) for x in (sw, nw, sl, nl))
    n = nw + nl
    wr = np.where(n > 0, nw / np.where(n > 0, n, 1), 0.0)
    aw = np.where(nw > 0, sw / np.where(nw > 0, nw, 1), 0.0)
    al = np.where(nl > 0, -sl / np.where(nl > 0, nl, 1), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.where(al <= 0, wr, np.where(aw <= 0, 0.0, wr - (1 - wr) / np.where(al > 0, aw / np.where(al > 0, al, 1), 1)))
    return np.where(n > 0, k, 0.0)


def kelly_days(v, prev):
    """the account's Kelly over a curve (v the day profits, prev the account before each day) on the QUANT PAGE's scale (owner 2026-12-18: "keep
    all the Kelly out of 5 like the quant"): the Kelly fraction × 5, never below 0 — near 5 good, about 1 average, below 1 weak"""
    v, prev = np.asarray(v, float), np.asarray(prev, float)
    ok = prev > 0
    r = np.where(ok, v / np.where(ok, prev, 1), 0.0)
    return max(0.0, 5.0 * float(kelly_of(r[r > 0].sum(), float((r > 0).sum()), r[r < 0].sum(), float((r < 0).sum()))))


def _boot(P_days, lots1, prm, cap, mode):
    r = paths(P_days, lots1, prm, cap, mode=mode)
    rr = paths(P_days, lots1, prm, cap, rough=1.5, seed=8, mode=mode)
    C0 = prm["C0"]
    return {"p_loss": round(100 * float((r["end"] < C0).mean()), 2), "p_floor": round(100 * float(r["floor_hit"].mean()), 2),
            "end_p5": round(float(np.quantile(r["end"], 0.05)), 0), "end_med": round(float(np.median(r["end"])), 0),
            "dd95": round(100 * float(np.quantile(r["dd"], 0.95)), 2), "low_p1": round(float(np.quantile(r["low"], 0.01)), 0),
            "rough_p_loss": round(100 * float((rr["end"] < C0).mean()), 2), "rough_p_floor": round(100 * float(rr["floor_hit"].mean()), 2),
            "rough_low_p1": round(float(np.quantile(rr["low"], 0.01)), 0)}


def params(mode, C0, L, U, fmax, money1, lots1=None):
    m = MODES[mode]
    return {"C0": float(C0), "L": float(L), "U": float(U), "reinvest": m["reinvest"], "brake": m["brake"], "floor": m["floor"],
            "fmax": float(fmax), "money1": float(money1) if money1 else 0.0, "lots1": None if lots1 is None else [float(x) for x in lots1]}


# the profit-funded row of every analysis (owner 2026-12-18; prototype on portfolio 60: dd_at 20 / dd_more 10 / cut 50 kept the bad year's fall
# lowest for nearly the same end) — no conditions: it grows whenever the spare profit pays for it
# conditions AND profit (owner 2026-12-18: "I did not ask to compound on every profit — when the condition is met, check the profit I have"):
# it compounds only at a new high of the account with the P&L above its 20-day EMA, and only to the size the spare profit pays for
FUNDED_STD = {"name": "Profit-funded", "kind": "funded", "src": "pnl", "buffer": 10, "dd_at": 20, "dd_more": 10, "cut": 50,
              "up": [{"left": "new_high", "op": ">=", "right": 1}, {"left": "curve", "op": ">", "right": "ema:20"}], "down": [],
              "down_on": True, "every": 5, "min": 0.25, "max": F_MAX, "protect": "aggressive", "use": 100}
def funded_use(v):
    """the profit-funded row's share of the profit, 10 – 100 % (anything else = the whole profit)"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 100.0
    return v if 10 <= v <= 100 else 100.0


# the floor = capital − your whole drawdown limit (the owner's "drawdown money"): with the Balanced floor the cushion above it barely held one bad
# 3 months at 1×, so an early dip took the size to 0 and a third of the made-up years ended under the start (portfolio 60: 32 % → 2.8 %)


def _mode_tx(days, pnl, fs, eqs, lots1, cap, C0, kind):
    """a mode's size changes on the real days (fs = the size the day traded at, eqs = the account after it)"""
    out, high, f_prev = [], -np.inf, float(fs[0]) if len(fs) else 1.0
    for d in range(len(days)):
        high = max(high, float(eqs[d]))
        f_next = float(fs[d + 1]) if d + 1 < len(fs) else float(fs[d])
        if f_next != float(fs[d]) and len(out) < TX_MAX:
            up = f_next > float(fs[d])
            why = ("compound everything: the lots follow the account" if kind == "naive" else
                   "a new high — the profit reinvested, one step" if up else "the brake (a fall from the high) or the cushion above the floor got smaller")
            out.append(_tx_row(days[d], fs[d], f_next, eqs[d], high, pnl[d], C0, lots_at(lots1, np.array([float(fs[d])]), cap)[0],
                               lots_at(lots1, np.array([f_next]), cap)[0], why))
    return out


def run(P_days, lots1, days, mon, C0, L, cap=None, money_days=None, own1=None, use=100):
    """every mode on the real history and on 1,000 made-up years (and a rougher market) → the report's `compound`.
    use = the profit-funded row's share of the profit (owner 2026-12-23: "in the main itself … only use 70 or 80 %"; the portfolio's `funded_use`)"""
    lots1 = np.asarray(lots1, float)
    if not (lots1 > 0).any():
        return None
    cap = cap if MARKET_FILL else None                             # no market fill (owner 2026-12-18)
    s1 = P_days @ lots1
    U = unit_risk(s1)
    # each quant stops at its own market limit inside lots_at (a capped quant only lowers the risk, so every rule still holds); the size itself
    # stops at F_MAX and where the biggest quant reaches 1,000 lots
    fmax = fmax_of(lots1, cap, P_days)
    money1 = float((money_days @ lots1).max()) if money_days is not None else 0.0
    if own1:                                                       # your own money per lot × the lots (owner 2026-12-22) — drawdown included
        money1 = float(own1)
    out = {"v": 4, "own1": round(float(own1), 0) if own1 else None, "C0": C0, "L": L, "U": round(U, 0), "fmax": round(fmax, 2), "money1": round(money1, 0), "modes": []}
    curves = {}
    for key, name, kind in [("fixed", "No compounding", "fixed"), ("naive", "Compound everything (no protection)", "naive")] + \
            [(k, MODES[k]["name"], "rule") for k in MODES]:
        prm = params(key if kind == "rule" else "aggressive", C0, L, U, fmax, money1, lots1)
        pnl, fs, eqs, _ = simulate(P_days, lots1, prm, cap, f_fixed=kind == "fixed", naive=kind == "naive")
        h = _hist_stats(days, mon, pnl, eqs, fs, C0)
        b = _boot(P_days, lots1, prm, cap, "fixed" if kind == "fixed" else "naive" if kind == "naive" else "rule")
        safe = b["p_loss"] <= 2 and b["p_floor"] <= 1 and b["rough_p_floor"] <= 5
        th = max(1, math.ceil(len(days) / 300))
        curves[key] = [[days[i], round(float(eqs[i]), 0), round(float(fs[i]), 2)] for i in range(0, len(days), th)] + [[days[-1], round(float(eqs[-1]), 0), round(float(fs[-1]), 2)]]
        out["modes"].append({"key": key, "name": name, "say": MODES[key]["say"] if key in MODES else
                             ("The starting lots all the way — the profit is not reinvested." if key == "fixed" else
                              "The lots follow the account every day, no brake and no floor — shown to see what compounding without protection does."),
                             "hist": h, "boot": b, "safe": bool(safe), "floor": round(C0 - (MODES[key]["floor"] if key in MODES else 1.0) * L, 0) if key != "fixed" else None,
                             "start_f": float(start(1, prm)["f"][0]) if kind == "rule" else 1.0, "curve": curves[key],
                             "months": months_of(days, pnl), "lots": lots_line(lots1, cap, fs), "tx": _mode_tx(days, pnl, fs, eqs, lots1, cap, C0, kind)})
    try:                                                           # the profit-funded row (owner 2026-12-18) on the same engine as a strategy
        use = funded_use(use)
        fr = run_custom(P_days, lots1, days, mon, C0, L, cap, money_days, {**FUNDED_STD, "use": use}, own1=own1)
        fr.update(key="funded", name="Profit-funded", use=use, say=("At a new high with the P&L above its 20-day EMA, it moves to the size "
                  + (f"your capital + {use:g} % of the profit pays for " if use < 100 else "the account pays for ")
                  + ("(÷ your money for one 1×: your amount per lot × the lots)" if own1 else
                     "(÷ the money one 1× needs: in trades + drawdown money + a 10 % buffer)")
                  + "; cuts the size when a fall passes 20 % of your limit, again every 10 % more; never below your capital less your limit."))
        out["modes"].append(fr)
    except Bad:
        pass
    rule = [m for m in out["modes"] if (m["key"] in MODES or m["key"] == "funded") and m["safe"]]
    out["recommended"] = max(rule, key=lambda m: m["hist"]["ret_pct"])["key"] if rule else "safe"
    return out


# ── the compound STRATEGY (owner 2026-12-18: "the compounding itself as a strategy — apply the indicators on top of the P&L, EMA, SMA, RSI,
# ADX, ATR … whenever the condition is met it compounds some points"; then "not only those — any indicator that needs only the close price … the
# deep research, mutation and optimization for the compound itself, on the same Rust engines"): rules on the account's own daily curve decide
# the steps; the protected floor, the cushion cap (a bad 3 months can not cross the floor), the money and the size cap stay on whatever the
# rules say. The account is a daily candle: open = yesterday's account, close = today's, low = open + the day's loss (if any), high =
# max(open, close) — only ATR / ADX read the high / low; every other indicator reads the close alone.
#
# EXACT: the Rust core (core/src/comp.rs, lc_comp) runs the same steps per account, so every sum here is written out in a fixed order (oldest
# first, from 0.0) — no numpy reduction, no BLAS — and the day's profit of the lots is added quant by quant. The Python below is the reference
# and the backup (no library / LENS_CORE=0); the scratchpad's pfcomp_rust_unit.py checks the two give the same numbers bit for bit. ──
import os

OPERANDS = {"equity": "Account (₹)", "profit": "Profit since the start (₹)", "fall": "Fall from the high (% of your limit)",
            "since_step": "Profit since the last step (% of the capital)", "days_since": "Trading days since the last step",
            "new_high": "At a new high (1 = yes)", "curve": "The curve the indicators read (₹)"}
BASE = ("equity", "profit", "fall", "since_step", "days_since", "new_high", "curve")   # comp.rs NBASE — only append
# what the indicators read (owner 2026-12-18): "pnl" = the portfolio's P&L at the starting lots (C0 + its profit at 1×) — the same whatever the
# compounder does, so a rule reads the quants' own form, not its own sizing (and the research works each condition out once); "account" = the
# compounded account (the first version's, kept for strategies saved before)
SOURCES = {"pnl": "Your portfolio's P&L at the starting lots", "account": "The compounded account"}
MATH = {"+": 0, "-": 1, "*": 2, "/": 3}
# the indicators: kind → name, settings [key, label, lowest, highest, standard, step], outputs (the first is the standard one), unit
# ("rs" = in rupees like the account — compare it with the account or another ₹ line; "pct" / "osc" = a number to compare with a level)
CAT = {
    "sma": {"name": "SMA", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "SMA"}, "unit": "rs"},
    "ema": {"name": "EMA", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "EMA"}, "unit": "rs"},
    "wma": {"name": "WMA", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "WMA"}, "unit": "rs"},
    "hma": {"name": "Hull MA", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "Hull MA"}, "unit": "rs"},
    "dema": {"name": "DEMA", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "DEMA"}, "unit": "rs"},
    "tema": {"name": "TEMA", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "TEMA"}, "unit": "rs"},
    "bb": {"name": "Bollinger Bands", "p": [["n", "Length", 2, 250, 20, 1], ["k", "Std devs", 0.5, 5, 2, 0.5]],
           "outs": {"upper": "Upper band", "middle": "Middle", "lower": "Lower band", "pctb": "%B (0 – 100)", "width": "Width (%)"}, "unit": "rs"},
    "hh": {"name": "Highest close", "p": [["n", "Days", 2, 250, 20, 1]], "outs": {"v": "Highest close"}, "unit": "rs"},
    "ll": {"name": "Lowest close", "p": [["n", "Days", 2, 250, 20, 1]], "outs": {"v": "Lowest close"}, "unit": "rs"},
    "rsi": {"name": "RSI", "p": [["n", "Length", 2, 250, 14, 1]], "outs": {"v": "RSI (0 – 100)"}, "unit": "osc"},
    "stochrsi": {"name": "Stochastic RSI", "p": [["n", "Length", 2, 250, 14, 1]], "outs": {"v": "Stoch RSI (0 – 100)"}, "unit": "osc"},
    "cmo": {"name": "Chande Momentum", "p": [["n", "Length", 2, 250, 14, 1]], "outs": {"v": "CMO (−100 – 100)"}, "unit": "osc"},
    "roc": {"name": "Rate of change", "p": [["n", "Days", 1, 250, 10, 1]], "outs": {"v": "ROC (%)"}, "unit": "pct"},
    "mom": {"name": "Momentum", "p": [["n", "Days", 1, 250, 10, 1]], "outs": {"v": "Momentum (₹)"}, "unit": "rs_diff"},
    "trix": {"name": "TRIX", "p": [["n", "Length", 2, 250, 15, 1]], "outs": {"v": "TRIX (%)"}, "unit": "pct"},
    "zscore": {"name": "Z-score", "p": [["n", "Length", 2, 250, 20, 1]], "outs": {"v": "Z-score"}, "unit": "osc"},
    "macd": {"name": "MACD", "p": [["fast", "Fast", 2, 100, 12, 1], ["slow", "Slow", 3, 250, 26, 1], ["sig", "Signal", 2, 100, 9, 1]],
             "outs": {"line": "MACD line", "signal": "Signal line", "hist": "Histogram"}, "unit": "rs_diff"},
    "ppo": {"name": "PPO (MACD in %)", "p": [["fast", "Fast", 2, 100, 12, 1], ["slow", "Slow", 3, 250, 26, 1], ["sig", "Signal", 2, 100, 9, 1]],
            "outs": {"line": "PPO line", "signal": "Signal line", "hist": "Histogram"}, "unit": "pct"},
    "atr": {"name": "ATR (uses the day's loss)", "p": [["n", "Length", 2, 250, 14, 1]], "outs": {"v": "ATR (₹)"}, "unit": "rs_diff"},
    "adx": {"name": "ADX (uses the day's loss)", "p": [["n", "Length", 2, 250, 14, 1]], "outs": {"v": "ADX (0 – 100)"}, "unit": "osc"},
}
IND = tuple(CAT)
KIND_ID = {k: i + 1 for i, k in enumerate(CAT)}                  # the Rust core's numbers (comp.rs KIND_*) — never reorder, only append
OPS = (">", "<", ">=", "<=", "crosses_above", "crosses_below")
OP_ID = {o: i for i, o in enumerate(OPS)}
PRESETS = {
    "trend": {"name": "Trend — above its EMA", "up": [{"left": "curve", "op": ">", "right": "ema:20"}, {"left": "rsi:14", "op": ">", "right": 50}],
              "down": [{"left": "curve", "op": "<", "right": "ema:50"}, {"left": "fall", "op": ">=", "right": 30}],
              "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25, "protect": "balanced", "src": "pnl"},
    "momentum": {"name": "Momentum — RSI", "up": [{"left": "rsi:14", "op": ">", "right": 60}], "down": [{"left": "rsi:14", "op": "<", "right": 40}],
                 "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25, "protect": "balanced", "src": "pnl"},
    "macd": {"name": "MACD on the account", "up": [{"left": "macd:12:26:9@hist", "op": ">", "right": 0}, {"left": "new_high", "op": ">=", "right": 1}],
             "down": [{"left": "macd:12:26:9@hist", "op": "<", "right": 0}, {"left": "fall", "op": ">=", "right": 30}],
             "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25, "protect": "balanced", "src": "pnl"},
    "bands": {"name": "Bollinger — strength", "up": [{"left": "bb:20:2@pctb", "op": ">", "right": 60}],
              "down": [{"left": "curve", "op": "<", "right": "bb:20:2@middle"}], "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25,
              "protect": "balanced", "src": "pnl"},
    "adx": {"name": "Strong trend — ADX", "up": [{"left": "adx:14", "op": ">", "right": 25}, {"left": "curve", "op": ">", "right": "sma:20"}],
            "down": [{"left": "curve", "op": "<", "right": "sma:20"}], "up_by": 0.25, "down_by": 0.25, "every": 10, "max": 3.0, "min": 0.25,
            "protect": "balanced", "src": "pnl"},
    "slope": {"name": "Rising average + spread", "up": [{"left": "ema:20", "op": ">", "right": "ema:20#5"},
                                                      {"left": {"math": ["ema:10", "-", "sma:40"]}, "op": ">", "right": 0}],
              "down": [{"left": "ema:20", "op": "<", "right": "ema:20#5"}, {"left": "fall", "op": ">=", "right": 30}], "up_by": 0.25, "down_by": 0.5,
              "every": 10, "max": 3.0, "min": 0.25, "protect": "safe", "src": "pnl"},
    "earn": {"name": "Earn your way up", "up": [{"left": "since_step", "op": ">=", "right": 5}, {"left": "new_high", "op": ">=", "right": 1}],
             "down": [{"left": "fall", "op": ">=", "right": 25}], "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25,
             "protect": "safe", "src": "pnl"},
}

PRESETS["funded"] = {**FUNDED_STD, "name": "Profit-funded — grow from spare profit"}   # the analysis's profit-funded row, to edit
# Safe / Balanced / Aggressive as strategies (owner 2026-12-22: "the quant behind the default compound … an edit button to tamper it slightly — the
# original stays"): kind "share" = the modes' own rule (reinvest a share of the profit, the brake, the protected floor, one step up at a new high)
# with its numbers editable; a copy is saved as your own compound strategy
for _k, _m in MODES.items():
    PRESETS[_k] = {"name": f"{_m['name']} — share of the profit", "kind": "share", "reinvest": _m["reinvest"] * 100, "brake": _m["brake"] * 100,
                   "floor": _m["floor"] * 100, "every": WAIT, "up_by": STEP, "down_by": STEP, "min": 0.25, "max": F_MAX, "up": [], "down": [],
                   "protect": _k, "src": "pnl"}


class Bad(ValueError):
    """a compound strategy that can not run — said in plain words"""


def _opnd(x, depth=0):
    """an operand → ('num', v) · ('base', name) · ('ind', kind, params, output, days ago) · ('bin', op, A, B).
    Text: 'curve' · 'ema:20' · 'macd:12:26:9@hist' · 'bb:20:2.5@upper' · 'ema:20#5' (its value 5 trading days ago) — settings after ':', the output
    after '@', days ago after '#'; no settings = the standard ones. Math: {"math": [A, "+" | "-" | "*" | "/", B]} (A, B operands, 3 levels deep)"""
    if isinstance(x, dict):
        m = x.get("math")
        if not isinstance(m, list) or len(m) != 3 or m[1] not in MATH:
            raise Bad("Math is {math: [A, +, B]} with + − × ÷")
        if depth >= 3:
            raise Bad("Math goes at most 3 levels deep")
        return ("bin", m[1], _opnd(m[0], depth + 1), _opnd(m[2], depth + 1))
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        if not math.isfinite(float(x)):
            raise Bad("A number must be finite")
        return ("num", float(x))
    s_ = str(x)
    if s_ in BASE:
        return ("base", s_)
    s_, _, ago = s_.partition("#")
    head, _, out = s_.partition("@")
    k, *ps = head.split(":")
    if k not in CAT:
        raise Bad(f"Unknown value “{x}”")
    c = CAT[k]
    if len(ps) > len(c["p"]):
        raise Bad(f"{c['name']} takes {len(c['p'])} setting(s)")
    vals = []
    for i, (key, lab, lo, hi, std, stp) in enumerate(c["p"]):
        raw = ps[i] if i < len(ps) and ps[i] != "" else std
        try:
            v = float(raw)
        except ValueError:
            raise Bad(f"{c['name']}: “{raw}” is not a number")
        if not lo <= v <= hi or abs(v / stp - round(v / stp)) > 1e-9:
            raise Bad(f"{c['name']}: {lab.lower()} is {lo} – {hi}" + ("" if stp == 1 else f", in steps of {stp}"))
        vals.append(int(v) if stp == 1 else v)
    if k in ("macd", "ppo") and vals[0] >= vals[1]:
        raise Bad(f"{c['name']}: the fast length must be shorter than the slow one")
    out = out or next(iter(c["outs"]))
    if out not in c["outs"]:
        raise Bad(f"{c['name']} has no output “{out}” — {', '.join(c['outs'])}")
    try:
        ago = int(ago or 0)
    except ValueError:
        raise Bad(f"{c['name']}: “days ago” is a whole number")
    if not 0 <= ago <= 60:
        raise Bad(f"{c['name']}: days ago is 0 – 60")
    return ("ind", k, tuple(vals), out, ago)


def _text(o):
    if o[0] == "num":
        return o[1]
    if o[0] == "base":
        return o[1]
    if o[0] == "bin":
        return {"math": [_text(o[2]), o[1], _text(o[3])]}
    _, k, ps, out, ago = o
    t = k + "".join(f":{(int(p) if float(p).is_integer() else p)}" for p in ps)
    t = t if out == next(iter(CAT[k]["outs"])) else f"{t}@{out}"
    return f"{t}#{ago}" if ago else t


def opnd_text(x):
    """the canonical form of an operand (what is saved)"""
    return _text(_opnd(x))


def _inds_of(o, acc):
    """the indicators (kind, settings) an operand reads, in order of first use"""
    if o[0] == "ind" and (o[1], o[2]) not in acc:
        acc.append((o[1], o[2]))
    elif o[0] == "bin":
        _inds_of(o[2], acc)
        _inds_of(o[3], acc)
    return acc


def check_strategy(S):
    """the strategy in plain checks → a clean copy"""
    if not isinstance(S, dict):
        raise Bad("No strategy")
    out = {"name": str(S.get("name") or "My compound strategy")[:60], "src": S.get("src") if S.get("src") in SOURCES else "account"}
    for side in ("up", "down"):
        rules = S.get(side) or []
        if not isinstance(rules, list) or len(rules) > 6:
            raise Bad(f"“Step {side} when” takes at most 6 conditions")
        clean = []
        for r in rules:
            if not isinstance(r, dict) or r.get("op") not in OPS:
                raise Bad(f"Unknown comparison “{(r or {}).get('op') if isinstance(r, dict) else r}”")
            clean.append({"left": opnd_text(r.get("left")), "op": r["op"], "right": opnd_text(r.get("right"))})
        out[side] = clean
    out["kind"] = S.get("kind") if S.get("kind") in ("funded", "share") else "steps"
    if out["kind"] == "share":                                    # an edited Safe / Balanced / Aggressive (owner 2026-12-22) — its own numbers
        for k, lo, hi, msg in (("reinvest", 10, 100, "The share of the profit reinvested is 10 – 100 %"),
                               ("brake", 10, 100, "The brake comes at a fall of 10 – 100 % of your limit"),
                               ("floor", 10, 100, "The protected floor uses 10 – 100 % of your limit")):
            try:
                v = float(S.get(k, PRESETS["balanced"][k]))
            except (TypeError, ValueError):
                raise Bad(msg)
            if not lo <= v <= hi:
                raise Bad(msg)
            out[k] = v
        out["up"], out["down"] = [], []
    if not out["up"] and out["kind"] == "steps":
        raise Bad("Give at least one condition to step up")
    if out["kind"] == "funded":                                   # profit-funded (owner 2026-12-18) — its own numbers
        for k, lo, hi, std in (("buffer", 0, 50, 10), ("dd_at", 10, 100, 50), ("dd_more", 5, 100, 25), ("cut", 5, 75, 25)):
            try:
                v = float(S.get(k, std))
            except (TypeError, ValueError):
                raise Bad(f"{k.replace('_', ' ')} must be a number")
            if not lo <= v <= hi:
                raise Bad({"buffer": "The buffer is 0 – 50 % of the money in trades", "dd_at": "De-compounding starts at 10 – 100 % of your drawdown limit",
                           "dd_more": "Each further step comes after 5 – 100 % more of the limit", "cut": "Each de-compounding cuts 5 – 75 % of the size"}[k])
            out[k] = v
        out["down_on"] = bool(S.get("down_on", True))
        try:                                                      # how much of the profit it may use (owner 2026-12-22: "whole profit or 80 %")
            out["use"] = float(S.get("use", 100))
        except (TypeError, ValueError):
            raise Bad("The share of the profit to use is 10 – 100 %")
        if not 10 <= out["use"] <= 100:
            raise Bad("The share of the profit to use is 10 – 100 %")
    for k, lo, hi in (("up_by", 0.25, 2.0), ("down_by", 0.25, 2.0), ("max", 0.5, F_MAX), ("min", 0.25, 1.0)):
        try:
            v = float(S.get(k, PRESETS["trend"][k]))
        except (TypeError, ValueError):
            raise Bad(f"{k.replace('_', ' ')} must be a number")
        if not lo <= v <= hi or abs(v / STEP - round(v / STEP)) > 1e-9:
            raise Bad(f"{k.replace('_', ' ')} is {lo} – {hi}, in steps of ¼")
        out[k] = v
    try:
        out["every"] = int(S.get("every", 5))
    except (TypeError, ValueError):
        raise Bad("“at most every” must be a whole number of days")
    if not 1 <= out["every"] <= 60:
        raise Bad("At most one step up every 1 – 60 trading days")
    out["protect"] = S.get("protect") if S.get("protect") in MODES else "balanced"
    if out["min"] > out["max"]:
        raise Bad("The smallest size is above the largest")
    return out


def strategy_lines(S):
    """the conditions one per line (owner 2026-12-18: "a View details for every compound method — which indicators and Math are used")"""
    return strategy_words(S, lines=True)


def strategy_words(S, lines=False):
    """a strategy in one plain sentence (the research's picks, the saved strategy); lines=True → {"up": [...], "down": [...]}"""
    def o(p):
        if p[0] == "num":
            v = p[1]
            return f"{int(v) if float(v).is_integer() else round(v, 4)}"
        if p[0] == "base":
            return "the P&L curve" if p[1] == "curve" and S.get("src") == "pnl" else OPERANDS[p[1]].split(" (")[0].lower()
        if p[0] == "bin":
            return f"({o(p[2])} {dict(zip('+-*/', '+−×÷'))[p[1]]} {o(p[3])})"
        _, k, ps, out, ago = p
        c = CAT[k]
        nm = c["name"].split(" (")[0]
        lab = "" if len(c["outs"]) == 1 else " " + c["outs"][out].split(" (")[0].lower()
        return f"{nm} {'·'.join(str(int(v) if float(v).is_integer() else v) for v in ps)}{lab}" + (f" {ago} days ago" if ago else "")
    w = {">": "above", "<": "below", ">=": "at least", "<=": "at most", "crosses_above": "crosses above", "crosses_below": "crosses below"}
    unit = {"fall": " % of your limit", "since_step": " % of the capital", "days_since": " days"}

    def one(r):
        L_, R_ = _opnd(r["left"]), _opnd(r["right"])
        if L_ == ("base", "new_high") and r["op"] in (">=", ">") and R_[0] == "num" and 0 <= R_[1] <= 1:
            return "at a new high"
        u = unit.get(r["left"], "") if R_[0] == "num" and isinstance(r["left"], str) else ""
        return f"{o(L_)} {w[r['op']]} {o(R_)}{u}"
    if lines:
        return {"up": [one(r) for r in S["up"]], "down": [one(r) for r in S["down"]]}
    up = " and ".join(one(r) for r in S["up"])
    dn = " or ".join(one(r) for r in S["down"])
    if S.get("kind") == "share":
        return (f"Reinvests {S['reinvest']:g} % of the profit: one step of {S['up_by']:g}× up at a new high, at most every {S['every']} trading days; "
                f"halves the size after a fall of {S['brake']:g} % of your limit; protects all but {S['floor']:g} % of your limit (a bad 3 months can "
                f"not cross it, at it the portfolio stops); size {S['min']:g}× – {S['max']:g}×.")
    if S.get("kind") == "funded":
        use = float(S.get("use", 100))
        return ("Profit-funded: compounds to the size the account pays for (account ÷ the money one 1× needs: in trades + drawdown money + a "
                f"{S['buffer']:g} % buffer" + (f"; only {use:g} % of the profit counts" if use < 100 else "") + f"), at most every {S['every']} trading days" + (f", when {up}" if up else "") + "; "
                + (f"de-compounds at {S['dd_at']:g} % of your drawdown limit and every {S['dd_more']:g} % more, by at least {S['cut']:g} %"
                   if S["down_on"] else "never de-compounds") + (f", or when {dn}" if dn else "")
                + f"; size {S['min']:g}× – {S['max']:g}×, {MODES[S['protect']]['name']} floor.")
    return (f"Compound ×{S['up_by']:g} when {up}" + (f" (at most every {S['every']} trading days); " if S["every"] > 1 else "; ")
            + (f"de-compound ×{S['down_by']:g} when {dn}; " if dn else "")
            + f"size {S['min']:g}× – {S['max']:g}×, {MODES[S['protect']]['name']} floor"
            + ("" if S.get("src", "account") == "pnl" else "; the indicators read the compounded account") + ".")


# ── the indicators, a day at a time over n accounts. Small building blocks (an EMA, a window …) fed only once their input is ready — the
# readiness depends on the day count alone, so it is one flag for every account ──
def _sumw(buf, k, f=None):
    """Σ of the last k entries of buf (a list of n-vectors), oldest first from 0.0 — with weights f(j) when given"""
    s = np.zeros_like(buf[-1])
    m = len(buf)
    for j in range(k):
        x = buf[m - k + j]
        s = s + (float(j + 1) * x if f else x)
    return s


class _Ema:
    def __init__(self, k):
        self.a, self.v, self.ok = 2.0 / (k + 1), None, False

    def put(self, x):
        self.v = x.copy() if not self.ok else self.v + self.a * (x - self.v)
        self.ok = True


class _Win:
    """the last k inputs — their mean / weighted mean / max / min / population std (around a given mean)"""
    def __init__(self, k):
        self.k, self.buf, self.ok = k, [], False

    def put(self, x):
        self.buf.append(x)
        self.ok = len(self.buf) >= self.k

    def mean(self):
        return _sumw(self.buf, self.k) / self.k

    def wmean(self):
        return _sumw(self.buf, self.k, True) / (self.k * (self.k + 1) / 2)

    def hi(self):
        m = len(self.buf)
        h = self.buf[m - self.k]
        for j in range(1, self.k):
            x = self.buf[m - self.k + j]
            h = np.where(x > h, x, h)
        return h

    def lo(self):
        m = len(self.buf)
        h = self.buf[m - self.k]
        for j in range(1, self.k):
            x = self.buf[m - self.k + j]
            h = np.where(x < h, x, h)
        return h

    def std(self, mu):
        m = len(self.buf)
        s = np.zeros_like(mu)
        for j in range(self.k):
            d = self.buf[m - self.k + j] - mu
            s = s + d * d
        return np.sqrt(s / self.k)


class _Rsi:
    def __init__(self, k):
        self.k, self.prev, self.g, self.l, self.cnt, self.a, self.b, self.ok, self.v = k, None, None, None, 0, None, None, False, None

    def put(self, x):
        if self.prev is not None:
            ch = x - self.prev
            g, ls = np.where(ch >= 0, ch, 0.0), np.where(-ch >= 0, -ch, 0.0)
            if self.a is None:
                self.g = g if self.g is None else self.g + g
                self.l = ls if self.l is None else self.l + ls
                self.cnt += 1
                if self.cnt == self.k:
                    self.a, self.b = self.g / self.k, self.l / self.k
            else:
                self.a = (self.a * (self.k - 1) + g) / self.k
                self.b = (self.b * (self.k - 1) + ls) / self.k
            if self.a is not None:
                with np.errstate(divide="ignore", invalid="ignore"):
                    self.v = np.where(self.b > 0, 100.0 - 100.0 / (1.0 + self.a / np.where(self.b > 0, self.b, 1.0)), 100.0)
                self.ok = True
        self.prev = x


class Ind:
    """one indicator (kind, settings) over n accounts: put(o, h, l, c) after each close; out[name] = its outputs (NaN until ready)"""
    def __init__(self, kind, ps, n):
        self.kind, self.ps, self.n = kind, ps, n
        self.out = {o: np.full(n, np.nan) for o in CAT[kind]["outs"]}
        self.keep, self.past = False, []
        k = int(ps[0]) if ps else 0
        self.k, self.t = k, 0
        K = kind
        if K == "sma" or K == "bb" or K == "zscore":
            self.w = _Win(k)
        elif K == "ema":
            self.e = _Ema(k)
        elif K == "wma":
            self.w = _Win(k)
        elif K == "hma":
            self.w1, self.w2, self.w3 = _Win(max(k // 2, 1)), _Win(k), _Win(max(int(math.sqrt(k)), 1))
        elif K in ("dema", "tema", "trix"):
            self.e1, self.e2, self.e3 = _Ema(k), _Ema(k), _Ema(k)
            self.p3 = None
        elif K == "hh" or K == "ll":
            self.w = _Win(k)
        elif K == "rsi":
            self.r = _Rsi(k)
        elif K == "stochrsi":
            self.r, self.w = _Rsi(k), _Win(k)
        elif K in ("roc", "mom", "cmo"):
            self.hist = []
        elif K in ("macd", "ppo"):
            self.ef, self.es, self.sg = _Ema(int(ps[0])), _Ema(int(ps[1])), _Ema(int(ps[2]))
        elif K in ("atr", "adx"):
            self.prev_c = self.prev_h = self.prev_l = None
            self.cnt, self.a, self.b, self.c, self.dxs, self.dxn, self.dx = 0, None, None, None, None, 0, None
            self.sa = self.sb = self.sc = None

    def put(self, o, h, l, c):
        K, k, out = self.kind, self.k, self.out
        if K == "sma":
            self.w.put(c)
            if self.w.ok:
                out["v"] = self.w.mean()
        elif K == "ema":
            self.e.put(c)
            out["v"] = self.e.v
        elif K == "wma":
            self.w.put(c)
            if self.w.ok:
                out["v"] = self.w.wmean()
        elif K == "hma":
            self.w1.put(c)
            self.w2.put(c)
            if self.w1.ok and self.w2.ok:
                self.w3.put(2.0 * self.w1.wmean() - self.w2.wmean())
                if self.w3.ok:
                    out["v"] = self.w3.wmean()
        elif K in ("dema", "tema", "trix"):
            self.e1.put(c)
            self.e2.put(self.e1.v)
            if K == "dema":
                out["v"] = 2.0 * self.e1.v - self.e2.v
            else:
                self.e3.put(self.e2.v)
                if K == "tema":
                    out["v"] = 3.0 * self.e1.v - 3.0 * self.e2.v + self.e3.v
                else:
                    if self.p3 is not None:
                        with np.errstate(divide="ignore", invalid="ignore"):
                            out["v"] = np.where(self.p3 != 0, 100.0 * (self.e3.v - self.p3) / self.p3, np.nan)
                    self.p3 = self.e3.v
        elif K == "bb" or K == "zscore":
            self.w.put(c)
            if self.w.ok:
                mu = self.w.mean()
                sd = self.w.std(mu)
                with np.errstate(divide="ignore", invalid="ignore"):
                    if K == "zscore":
                        out["v"] = np.where(sd > 0, (c - mu) / sd, 0.0)
                    else:
                        kk = float(self.ps[1])
                        up, lo = mu + kk * sd, mu - kk * sd
                        out["upper"], out["middle"], out["lower"] = up, mu, lo
                        out["pctb"] = np.where(up > lo, 100.0 * (c - lo) / (up - lo), 50.0)
                        out["width"] = np.where(mu != 0, 100.0 * (up - lo) / mu, 0.0)
        elif K == "hh" or K == "ll":
            self.w.put(c)
            if self.w.ok:
                out["v"] = self.w.hi() if K == "hh" else self.w.lo()
        elif K == "rsi":
            self.r.put(c)
            if self.r.ok:
                out["v"] = self.r.v
        elif K == "stochrsi":
            self.r.put(c)
            if self.r.ok:
                self.w.put(self.r.v)
                if self.w.ok:
                    hi, lo = self.w.hi(), self.w.lo()
                    with np.errstate(divide="ignore", invalid="ignore"):
                        out["v"] = np.where(hi > lo, 100.0 * (self.r.v - lo) / (hi - lo), 50.0)
        elif K in ("roc", "mom", "cmo"):
            self.hist.append(c)
            t = len(self.hist) - 1
            if t >= k:
                if K == "roc":
                    p = self.hist[t - k]
                    with np.errstate(divide="ignore", invalid="ignore"):
                        out["v"] = np.where(p != 0, 100.0 * (c - p) / p, np.nan)
                elif K == "mom":
                    out["v"] = c - self.hist[t - k]
                else:
                    su, sd = np.zeros(self.n), np.zeros(self.n)
                    for j in range(k):
                        ch = self.hist[t - k + 1 + j] - self.hist[t - k + j]
                        su = su + np.where(ch >= 0, ch, 0.0)
                        sd = sd + np.where(-ch >= 0, -ch, 0.0)
                    with np.errstate(divide="ignore", invalid="ignore"):
                        out["v"] = np.where(su + sd > 0, 100.0 * (su - sd) / (su + sd), 0.0)
        elif K in ("macd", "ppo"):
            self.ef.put(c)
            self.es.put(c)
            if K == "macd":
                line = self.ef.v - self.es.v
            else:
                with np.errstate(divide="ignore", invalid="ignore"):
                    line = np.where(self.es.v != 0, 100.0 * (self.ef.v - self.es.v) / self.es.v, 0.0)
            self.sg.put(line)
            out["line"], out["signal"], out["hist"] = line, self.sg.v, line - self.sg.v
        elif K == "atr":
            pc = self.prev_c
            tr = h - l if pc is None else np.maximum(np.maximum(h - l, np.abs(h - pc)), np.abs(l - pc))
            if self.a is None:
                self.sa = tr if self.sa is None else self.sa + tr
                self.cnt += 1
                if self.cnt == k:
                    self.a = self.sa / k
            else:
                self.a = (self.a * (k - 1) + tr) / k
            if self.a is not None:
                out["v"] = self.a
            self.prev_c, self.prev_h, self.prev_l = c, h, l
        elif K == "adx":
            if self.prev_c is not None:
                pc = self.prev_c
                tr = np.maximum(np.maximum(h - l, np.abs(h - pc)), np.abs(l - pc))
                up, dn = h - self.prev_h, self.prev_l - l
                pdm = np.where((up > dn) & (up > 0), up, 0.0)
                mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
                if self.a is None:
                    self.sa = tr if self.sa is None else self.sa + tr
                    self.sb = pdm if self.sb is None else self.sb + pdm
                    self.sc = mdm if self.sc is None else self.sc + mdm
                    self.cnt += 1
                    if self.cnt == k:
                        self.a, self.b, self.c = self.sa, self.sb, self.sc
                else:
                    self.a = self.a - self.a / k + tr
                    self.b = self.b - self.b / k + pdm
                    self.c = self.c - self.c / k + mdm
                if self.a is not None:
                    with np.errstate(divide="ignore", invalid="ignore"):
                        pdi = 100.0 * np.where(self.a > 0, self.b / np.where(self.a > 0, self.a, 1.0), 0.0)
                        mdi = 100.0 * np.where(self.a > 0, self.c / np.where(self.a > 0, self.a, 1.0), 0.0)
                        s = pdi + mdi
                        dx = np.where(s > 0, 100.0 * np.abs(pdi - mdi) / np.where(s > 0, s, 1.0), 0.0)
                    if self.dx is None:
                        self.dxs = dx if self.dxs is None else self.dxs + dx
                        self.dxn += 1
                        if self.dxn == k:
                            self.dx = self.dxs / k
                            out["v"] = self.dx
                    else:
                        self.dx = (self.dx * (k - 1) + dx) / k
                        out["v"] = self.dx
            self.prev_c, self.prev_h, self.prev_l = c, h, l
        self.t += 1
        if self.keep:
            self.past.append({o: v.copy() for o, v in self.out.items()})

    def ago(self, o, k):
        if k == 0:
            return self.out[o]
        return self.past[-1 - k][o] if len(self.past) > k else np.full(self.n, np.nan)


class Custom:
    """a compound strategy run over n accounts: day(pnl, pnl1) → the size for the next day (pnl1 = the day's profit at the starting lots — what
    the indicators read when the source is the P&L)"""
    def __init__(self, S, prm, n):
        self.P = prm
        self._init_conds(S, n)
        self.st = start(n, prm)
        self.st["f"] = np.minimum(self.st["f"], S["max"])
        self.anchor = self.st["eq"].copy()
        self.last = np.zeros(n)
        self.c1 = self.st["eq"].copy()

    def _init_conds(self, S, n):
        self.S, self.n = S, n
        self.src = S.get("src", "account")
        self.conds = [(_opnd(r["left"]), r["op"], _opnd(r["right"])) for side in ("up", "down") for r in S[side]]
        self.nup = len(S["up"])
        self.ind = {}
        for L_, _, R_ in self.conds:
            for o in (L_, R_):
                for key in _inds_of(o, []):
                    self.ind.setdefault(key, Ind(key[0], key[1], n))
        for L_, _, R_ in self.conds:
            for o in (L_, R_):
                self._keep(o)
        self.prev = {}

    def _feed(self, o, c, o1, c1, pnl, pnl1, high, d, last, P, anchor=None):
        """the indicators fed with today's candle of the source; the base values → for the conditions"""
        so, sc, sv = (o1, c1, pnl1) if self.src == "pnl" else (o, c, pnl)
        lo = so + np.where(sv <= 0, sv, 0.0)
        hi = np.where(so >= sc, so, sc)
        for ind in self.ind.values():
            ind.put(so, hi, lo, sc)
        Lt = P["L"] * np.where(c >= P["C0"], c, P["C0"]) / P["C0"]
        anchor = self.anchor if anchor is None and hasattr(self, "anchor") else (anchor if anchor is not None else o)
        return {"equity": c, "profit": c - P["C0"], "fall": 100.0 * (high - c) / Lt, "since_step": 100.0 * (c - anchor) / P["C0"],
                "days_since": d - last, "new_high": (c >= high - 1e-9).astype(float), "curve": sc}

    def lots(self, lots1, cap):
        return lots_at(lots1, self.st["f"], cap)

    def _keep(self, o):
        if o[0] == "ind" and o[4] > 0:
            self.ind[(o[1], o[2])].keep = True
        elif o[0] == "bin":
            self._keep(o[2])
            self._keep(o[3])

    def _val(self, o, vals):
        if o[0] == "num":
            return np.full(self.n, o[1])
        if o[0] == "ind":
            return self.ind[(o[1], o[2])].ago(o[3], o[4])
        if o[0] == "bin":
            a, b = self._val(o[2], vals), self._val(o[3], vals)
            if o[1] == "+":
                return a + b
            if o[1] == "-":
                return a - b
            if o[1] == "*":
                return a * b
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.where(b != 0, a / np.where(b != 0, b, 1.0), np.nan)
        return vals[o[1]]

    def _cond(self, i, vals):
        L_, op, R_ = self.conds[i]
        a, b = self._val(L_, vals), self._val(R_, vals)
        ok = ~(np.isnan(a) | np.isnan(b))
        if op in (">", "<", ">=", "<="):
            out = {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
        else:
            pa, pb = self.prev.get(i, (np.full(self.n, np.nan), np.full(self.n, np.nan)))
            okp = ~(np.isnan(pa) | np.isnan(pb))
            out = okp & ((pa <= pb) & (a > b) if op == "crosses_above" else (pa >= pb) & (a < b))
        self.prev[i] = (a, b)
        return ok & out

    def day(self, pnl, pnl1=None):
        P, S, st = self.P, self.S, self.st
        pnl1 = pnl if pnl1 is None else pnl1
        o = st["eq"]
        c = o + pnl
        o1 = self.c1
        c1 = o1 + pnl1
        so, sc, sv = (o1, c1, pnl1) if self.src == "pnl" else (o, c, pnl)
        lo = so + np.where(sv <= 0, sv, 0.0)
        hi = np.where(so >= sc, so, sc)
        for ind in self.ind.values():
            ind.put(so, hi, lo, sc)
        high = np.where(st["high"] >= c, st["high"], c)
        d = st["day"] + 1
        floor = P["C0"] - P["floor"] * P["L"]
        Lt = P["L"] * np.where(c >= P["C0"], c, P["C0"]) / P["C0"]
        vals = {"equity": c, "profit": c - P["C0"], "fall": 100.0 * (high - c) / Lt, "since_step": 100.0 * (c - self.anchor) / P["C0"],
                "days_since": d - self.last, "new_high": (c >= high - 1e-9).astype(float), "curve": sc}
        up = np.ones(self.n, bool)
        down = np.zeros(self.n, bool)
        for i in range(len(self.conds)):
            r = self._cond(i, vals)
            if i < self.nup:
                up &= r
            else:
                down |= r
        stopped = st["stopped"] | (c <= floor)
        f0 = st["f"]
        up &= (d - self.last >= S["every"]) & ~down & ~stopped & (f0 > 0)
        f = np.where(down, f0 - S["down_by"], np.where(up, f0 + S["up_by"], f0))
        f = np.minimum(np.maximum(f, S["min"]), S["max"])
        # the safety rails, whatever the rules said: the cushion over the floor (the REAL size), the money, the size cap
        U = max(P["U"], 1e-9)
        cap = (c - floor) / U
        if P.get("money1"):
            cap = np.minimum(cap, c / P["money1"])
        cap = np.minimum(cap, float(P.get("fmax", F_MAX)))
        f = np.floor(np.minimum(f, np.maximum(cap, 0.0)) / STEP + 1e-9) * STEP
        if P.get("lots1") is not None:
            for _ in range(int(F_MAX / STEP) + 1):
                e = eff(f, P["lots1"])
                over = (f > 0) & ((e * U > c - floor + 1e-9) | (e * P.get("money1", 0) > c + 1e-9) | (e > S["max"] + 1e-9))
                if not over.any():
                    break
                f = np.where(over, np.maximum(f - STEP, 0.0), f)
        f = np.where(stopped, 0.0, f)
        moved = np.abs(f - f0) > 1e-9
        self.anchor = np.where(moved, c, self.anchor)
        self.last = np.where(moved, d, self.last)
        self.c1 = c1
        self.st = {"eq": c, "high": high, "f": f, "last_up": self.last, "stopped": stopped, "braked": down, "day": d, "moved": moved}
        return self.st


def dd_money(P_days, lots1, U):
    """the drawdown money of the page's "Money you need" (pm.jsx LotsTable): the bigger of the worst fall at the 1× lots on the real days and a
    bad 3 months (U)"""
    s = np.cumsum(np.asarray(P_days, float) @ np.asarray(lots1, float))
    worst = float((np.maximum.accumulate(np.concatenate([[0.0], s])) - np.concatenate([[0.0], s])).max()) if len(s) else 0.0
    return max(float(U), worst)


def own_money1(settings, ids, P, K, lots1):
    """your money for one 1× (owner 2026-12-22: "a manual amount per lot — it includes the drawdown — just multiply by the lots"): Σ lots × your
    amount per lot of each quant, a quant without one at its automatic amount (its busiest day's money + its own worst fall, at 1 lot — the
    page's "Money · worst fall" ÷ its lots). None when the portfolio uses the automatic money"""
    st = settings or {}
    if st.get("money_mode") != "mine":
        return None
    pl = {str(k): v for k, v in (st.get("per_lot") or {}).items()}
    P, K, l1 = np.asarray(P, float), np.asarray(K, float), np.asarray(lots1, float)
    tot = 0.0
    for i, q in enumerate(ids):
        if l1[i] <= 0:
            continue
        try:
            a = float(pl.get(str(q)) or 0)
        except (TypeError, ValueError):
            a = 0.0
        if a <= 0:
            a = auto_per_lot(P[:, i], K[:, i])
        tot += a * float(l1[i])
    return tot if tot > 0 else None


def auto_per_lot(p, k):
    """one quant's automatic money for 1 lot: its busiest day's money + the deepest fall of its own curve (pm.jsx LotsTable, at 1 lot)"""
    s = np.cumsum(np.asarray(p, float))
    dd = float((np.maximum.accumulate(np.concatenate([[0.0], s])) - np.concatenate([[0.0], s])).max()) if len(s) else 0.0
    return float(np.max(k)) + dd if len(k) else dd


def custom_params(S, C0, L, U, fmax, money1, lots1, ladder=None, dm=None, own1=None):
    prm = params(S["protect"], C0, L, U, min(fmax, S["max"]), float(own1) if own1 else money1, lots1)
    if S.get("kind") == "share":                                  # an edited Safe / Balanced / Aggressive: its own numbers
        prm.update(reinvest=S["reinvest"] / 100.0, brake=S["brake"] / 100.0, floor=S["floor"] / 100.0, up=float(S["up_by"]), wait=int(S["every"]))
    if S.get("kind") == "funded":
        # the money ONE 1× of the book needs = the page's "Money you need": in trades + the drawdown money + the buffer (owner 2026-12-18: "my
        # portfolio needs ₹12 Cr — capital + DD + buffer — and I have ₹1 Cr more: when the condition is met, use that ₹1 Cr for a few points")
        prm["N1"] = float(money1 + (U if dm is None else dm) + S["buffer"] / 100.0 * money1)
        prm["DM"] = float(U if dm is None else dm)
        if own1:                                                  # your own money per lot × the lots — drawdown included, nothing added
            prm["N1"], prm["DM"], prm["own"] = float(own1), 0.0, True
        if ladder is None:
            raise ValueError("a profit-funded strategy needs its ladder (ladder_of)")
        prm["ladder"] = ladder
    return prm


LSTEP = 0.05                    # the profit-funded ladder's step (× the starting lots)


def ladder_of(lots1, cap, P, fmin=0.25):
    """the profit-funded ladder (owner 2026-12-18: "increase the portfolio based on the investment equally"): the lots of every quant at each
    size fmin, fmin + 0.05 … — every quant × the size (whole lots, ≥ 1), a quant at its market's fill waits there, and above 1× a quant that
    would carry more than max(¼, its 1× share) + 3 points of the risk waits too while the others go on; a rung never has fewer lots than the
    one below (compounding and de-compounding move along the same ladder). It ends where the lots stop changing (all at their fill / waiting)
    — every rung keeps the analysis's spread rules (each quant, each group of look-alikes, the diversification ratio, as fmax_of); a size
    whose whole lots would break one is skipped
    → (sizes, lots K × Q, the real size of each rung = its largest lots ÷ 1× lots)"""
    l1 = np.asarray(lots1, float)
    capv = np.maximum(np.floor(fill(cap, len(l1)) + 1e-9), 1.0)   # whole lots a market fills (none: MARKET_FILL off)
    P = np.asarray(P, float)
    cov = np.atleast_2d(np.cov(P.T)) if P.shape[0] > 1 else np.eye(len(l1))
    n1 = lots_at(l1, np.array([1.0]), capv)[0]
    v1 = float(n1 @ cov @ n1)
    s1 = n1 * (cov @ n1) / v1 if v1 > 0 else np.zeros(len(l1))
    lim = np.maximum(QCAP, s1) + 0.03
    # the book's other spread rules (= fmax_of): no group of look-alikes above max(40 %, its 1× share) + 3 points, the diversification ratio
    # not under 90 % of the 1× one — the ladder ENDS at the first rung that would break them (owner 2026-12-18: "everything diversified")
    sig = np.sqrt(np.clip(np.diag(cov), 0, None))
    grp = np.zeros(len(l1), int)
    if P.shape[0] > 1:
        from .pm import groups
        for gi, g in enumerate(groups(np.atleast_2d(np.nan_to_num(np.corrcoef(P.T))))):
            for j in g:
                grp[j] = gi
    g1 = float(np.bincount(grp, weights=s1).max()) if v1 > 0 else 0.0
    d1 = float(n1 @ sig) / math.sqrt(v1) if v1 > 0 else 0.0
    glim = max(GCAP, g1) + 0.03
    on = l1 > 0
    top = min(F_MAX, LOTS_MAX / float(l1[on].max())) if on.any() else 1.0
    fs, rows = [], []
    f = fmin
    while f <= 1.0 + 1e-9:
        fs.append(round(f, 4))
        rows.append(lots_at(l1, np.array([f]), capv)[0])
        f += LSTEP
    prev, stale = rows[-1].copy(), 0
    f = 1.0 + LSTEP
    while f <= top + 1e-9 and stale < 40:
        n = np.maximum(lots_at(l1, np.array([f]), capv)[0], prev)
        for _ in range(int(n.sum()) + 1):
            v = float(n @ cov @ n)
            if v <= 0:
                break
            sh = n * (cov @ n) / v
            over = (sh > lim + 1e-9) & (n > prev)
            if not over.any():
                break
            j = int(np.argmax(np.where(over, sh - lim, -1.0)))
            n[j] = max(prev[j], n[j] - 1)
        v = float(n @ cov @ n)
        if v > 0 and not np.array_equal(n, prev):
            sh = n * (cov @ n) / v                               # a rung that still bends the risk (whole lots, a quant held at its fill) is
            if (sh > lim + 1e-9).any() or float(np.bincount(grp, weights=sh).max()) > glim + 1e-9 or \
                    float(n @ sig) / math.sqrt(v) < DR_KEEP * d1 - 1e-9:   # skipped — the next size may fit again
                stale += 1
                f = round(f + LSTEP, 4)
                continue
        if np.array_equal(n, prev):
            stale += 1
        else:
            stale = 0
            fs.append(round(f, 4))
            rows.append(n.copy())
            prev = n
        f = round(max(f + LSTEP, f * 1.02), 4)                    # above 1× each rung 2 % above the one before (at least 0.05×)
    Lr = np.array(rows, float)
    e = np.array([float((r[on] / l1[on]).max()) if on.any() else 0.0 for r in Lr])
    return np.array(fs, float), Lr, e


def funded_aff(c, P, S):
    """the size the account pays for: account ÷ the money one 1× needs; with a share of the profit (owner 2026-12-22: "how much of the profit I
    use — whole or 80 %"), only that share of the profit above the capital counts (comp.rs FAcct::day, the same sum)"""
    use = float(S.get("use", 100))
    if use >= 100:
        return c / P["N1"]
    C0 = float(P["C0"])
    return np.where(c > C0, C0 + use / 100.0 * (c - C0), c) / P["N1"]


class Share:
    """an edited Safe / Balanced / Aggressive over n accounts (kind "share"): the modes' own start / step with its numbers (custom_params)"""
    def __init__(self, S, prm, n):
        self.S, self.P, self.n = S, prm, n
        self.st = {**start(n, prm), "moved": np.zeros(n, bool)}
        self.st["f"] = np.minimum(self.st["f"], S["max"])

    def lots(self, lots1=None, cap=None):
        return lots_at(np.asarray(lots1, float), self.st["f"], cap)

    def day(self, pnl, pnl1=None):
        s = step({k: v for k, v in self.st.items() if k != "moved"}, np.asarray(pnl, float), self.P)
        s["f"] = np.minimum(s["f"], self.S["max"])
        s["moved"] = s["f"] != self.st["f"]
        self.st = s
        return s


class Funded:
    """the PROFIT-FUNDED compounder over n accounts (owner 2026-12-18): the size rises only when the spare profit pays for it — the money a
    bigger book needs (in trades + a bad 3 months + the buffer, N1 for each 1×): affordable size = 1 + (account − capital) ÷ N1 — small profit,
    a small step, more profit, a bigger one; at most every `every` days, only when the up conditions (if any) hold. De-compounding (`down_on`):
    once the fall from the high reaches `dd_at` % of the drawdown limit, and again after every `dd_more` % more, the size goes down to what the
    money pays for, by at least `cut` %; the down conditions (if any) cut the same way. A new high re-arms it. Along the ladder (ladder_of);
    the protected floor stops it; the cushion and the money on the real size always"""
    def __init__(self, S, prm, n):
        self.S, self.P, self.n = S, prm, n
        self.fs, self.L, self.e = prm["ladder"]
        self.K = len(self.fs)
        self.cond = Custom.__new__(Custom)                       # the indicators and conditions of a Custom (the same code)
        Custom._init_conds(self.cond, S, n)
        self.k1 = int(np.argmin(np.abs(self.fs - 1.0)))
        self.kmax = int(np.searchsorted(self.fs, float(S["max"]) + 1e-9, side="right") - 1)
        self.kmin = int(np.searchsorted(self.fs, float(S["min"]) - 1e-9, side="left"))
        C0 = float(prm["C0"])
        self.eq, self.high, self.c1 = np.full(n, C0), np.full(n, C0), np.full(n, C0)
        self.k = np.full(n, min(self.k1, self.kmax), np.int64)
        self.k = self._rails(self.k, self.eq)
        self.dmark = np.zeros(n)
        self.anchor = np.full(n, C0)
        self.last = np.zeros(n)
        self.day_n = 0
        self.stopped = np.zeros(n, bool)
        self.st = self._st(np.zeros(n, bool))

    def _feasible(self, c):
        """the highest rung the account can hold now: the cushion (a bad 3 months on the real size not across the floor) and the money"""
        P = self.P
        U = max(P["U"], 1e-9)
        floor = P["C0"] - P["floor"] * P["L"]
        ok = (self.e[None, :] * U <= (c - floor)[:, None] + 1e-9) & (self.e[None, :] * P.get("money1", 0) <= c[:, None] + 1e-9) & \
             (self.fs[None, :] <= float(P.get("fmax", F_MAX)) + 1e-9)
        # rungs are in order and e only grows: the highest feasible = the count of feasible from the bottom, minus one
        return np.where(ok[:, 0], np.cumprod(ok, axis=1).sum(axis=1) - 1, -1)

    def _rails(self, k, c):
        return np.minimum(k, self._feasible(c))

    def _st(self, moved):
        f = np.where(self.k >= 0, self.fs[np.maximum(self.k, 0)], 0.0)
        return {"eq": self.eq.copy(), "high": self.high.copy(), "f": f, "k": self.k.copy(), "stopped": self.stopped.copy(), "day": self.day_n,
                "moved": moved, "last_up": self.last.copy(), "braked": np.zeros(self.n, bool)}

    def lots(self, lots1=None, cap=None):
        return np.where((self.k >= 0)[:, None], self.L[np.maximum(self.k, 0)], 0.0)

    def day(self, pnl, pnl1=None):
        P, S = self.P, self.S
        pnl1 = pnl if pnl1 is None else pnl1
        o = self.eq
        c = o + pnl
        c1 = self.c1 + pnl1
        high = np.where(self.high >= c, self.high, c)
        d = self.day_n + 1
        vals = self.cond._feed(o, c, self.c1, c1, pnl, pnl1, high, d, self.last, P, anchor=self.anchor)
        up_ok = np.ones(self.n, bool)
        dn = np.zeros(self.n, bool)
        for i in range(len(self.cond.conds)):
            r = self.cond._cond(i, vals)
            if i < self.cond.nup:
                up_ok &= r
            else:
                dn |= r
        floor = P["C0"] - P["floor"] * P["L"]
        Lt = P["L"] * np.where(c >= P["C0"], c, P["C0"]) / P["C0"]
        fall = high - c
        newhi = c >= high - 1e-9
        dmark = np.where(newhi, 0.0, self.dmark)
        aff = funded_aff(c, P, S)                                 # the size the account pays for = account ÷ the money one 1× needs
        k_aff = np.searchsorted(self.fs, aff + 1e-9, side="right") - 1
        k = self.k.copy()
        if S["down_on"]:
            trig = (fall >= S["dd_at"] / 100.0 * Lt) & (fall >= dmark + np.where(dmark > 0, S["dd_more"] / 100.0 * Lt, 0.0)) & ~newhi
        else:
            trig = np.zeros(self.n, bool)
        down = (trig | dn) & (k > self.kmin)
        f_now = np.where(k >= 0, self.fs[np.maximum(k, 0)], 0.0)
        tgt = np.maximum(float(S["min"]), np.minimum(aff, f_now * (1.0 - S["cut"] / 100.0)))
        k_dn = np.searchsorted(self.fs, tgt + 1e-9, side="right") - 1
        k_dn = np.maximum(np.minimum(k_dn, k - 1), self.kmin)
        k = np.where(down, k_dn, k)
        dmark = np.where(trig, fall, dmark)
        up = ~down & up_ok & (d - self.last >= S["every"]) & ~self.stopped & (k >= 0) & (np.minimum(k_aff, self.kmax) > k)
        k = np.where(up, np.minimum(k_aff, self.kmax), k)
        stopped = self.stopped | (c <= floor)
        k_pre = k.copy()
        k = self._rails(k, c)
        # why the size moved (the transaction table, owner 2026-12-18 — read only, it changes nothing above)
        self.why = {"aff": aff, "up_ok": up_ok, "up": up, "trig": trig, "dn": dn & ~trig, "fall": fall, "Lt": Lt, "rail": k < k_pre}
        k = np.where(stopped, -1, k)
        moved = k != self.k
        self.last = np.where(moved, d, self.last)
        self.anchor = np.where(moved, c, self.anchor)
        self.eq, self.high, self.c1, self.k, self.dmark, self.stopped, self.day_n = c, high, c1, k, dmark, stopped, d
        self.st = self._st(moved)
        return self.st


def compounder(S, prm, n):
    """the account for a strategy: the steps (Custom) or profit-funded (Funded)"""
    return Funded(S, prm, n) if S.get("kind") == "funded" else Share(S, prm, n) if S.get("kind") == "share" else Custom(S, prm, n)


def lots_q(lots1, f, cap):
    """lots_at for one quant column at a time — the same numbers, used where the day's profit is added quant by quant"""
    return lots_at(lots1, f, cap)


def _sim_py(S, prm, P, lots1, cap, ix, rough, curve=False):
    """the Python reference: one strategy over the paths ix (npath × days, rows of P) → end, low, floor hit, worst fall %, the winning days' Σ
    return and count, the losing days', size changes (a return = the day's profit ÷ the account before it) (+ the curve of path 0)"""
    npath, days = ix.shape
    Pd = P if rough == 1.0 else np.where(P < 0, P * rough, P)
    cu = compounder(S, prm, npath)
    low = cu.st["eq"].copy()
    hit = np.zeros(npath, bool)
    flo = prm["C0"] - prm["floor"] * prm["L"]
    dd = np.zeros(npath)
    sw, nw, sl, nl, chg = np.zeros(npath), np.zeros(npath), np.zeros(npath), np.zeros(npath), np.zeros(npath)
    Q = len(lots1)
    cv = (np.zeros(days), np.zeros(days), np.zeros(days)) if curve else None
    for d in range(days):
        f = cu.st["f"]
        L = cu.lots(lots1, cap)
        v, v1 = np.zeros(npath), np.zeros(npath)
        rows = Pd[ix[:, d]]
        for q in range(Q):
            v = v + rows[:, q] * L[:, q]
            v1 = v1 + rows[:, q] * lots1[q]
        if curve:
            cv[0][d], cv[1][d] = v[0], f[0]
        o = cu.st["eq"]
        s = cu.day(v, v1)
        chg = chg + s["moved"]
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(o > 0, v / np.where(o > 0, o, 1.0), 0.0)
        win, los = (o > 0) & (r > 0), (o > 0) & (r < 0)
        sw, nw = np.where(win, sw + r, sw), np.where(win, nw + 1.0, nw)
        sl, nl = np.where(los, sl + r, sl), np.where(los, nl + 1.0, nl)
        if curve:
            cv[2][d] = s["eq"][0]
        low = np.where(s["eq"] < low, s["eq"], low)
        hit |= s["eq"] <= flo
        dd = np.maximum(dd, (s["high"] - s["eq"]) / s["high"])
    return {"end": cu.st["eq"].copy(), "low": low, "hit": hit, "dd": dd, "sw": sw, "nw": nw, "sl": sl, "nl": nl, "chg": chg, "curve": cv}


# ── the Rust core: the strategy as numbers (comp.rs reads them in this order) ──
def encode(S, conds=None):
    """a checked strategy → float64 (comp.rs decode, version 2): [2, source, n_ind, (kind, p1, p2, p3) × n_ind, n_nodes, (type, a, b, c) × n_nodes,
    n_up, (left node, op, right node) × n_up, n_down, … , up_by, down_by, every, min, max]. Nodes: 0 base (a = BASE index), 1 a number (a),
    2 an indicator output (a = indicator, b = output, c = days ago), 3 + − × ÷ (a = op, b, c = the two nodes before it). `conds` = (up, down)
    lists of parsed conditions to use instead of S's (the research's library)"""
    up, dn = conds if conds is not None else ([(_opnd(r["left"]), r["op"], _opnd(r["right"])) for r in S["up"]],
                                              [(_opnd(r["left"]), r["op"], _opnd(r["right"])) for r in S["down"]])
    inds, nodes, memo = [], [], {}
    for L_, _, R_ in up + dn:
        _inds_of(L_, inds)
        _inds_of(R_, inds)

    def node(o):
        key = repr(o)
        if key in memo:
            return memo[key]
        if o[0] == "base":
            nd = (0.0, float(BASE.index(o[1])), 0.0, 0.0)
        elif o[0] == "num":
            nd = (1.0, o[1], 0.0, 0.0)
        elif o[0] == "ind":
            nd = (2.0, float(inds.index((o[1], o[2]))), float(list(CAT[o[1]]["outs"]).index(o[3])), float(o[4]))
        else:
            a_, b_ = node(o[2]), node(o[3])
            nd = (3.0, float(MATH[o[1]]), float(a_), float(b_))
        nodes.append(nd)
        memo[key] = len(nodes) - 1
        return memo[key]
    cs = [[(node(L_), OP_ID[op], node(R_)) for L_, op, R_ in side] for side in (up, dn)]
    a = [2.0, 1.0 if S.get("src", "account") == "pnl" else 0.0, float(len(inds))]
    for k, ps in inds:
        a += [float(KIND_ID[k])] + [float(v) for v in ps] + [0.0] * (3 - len(ps))
    a.append(float(len(nodes)))
    for nd in nodes:
        a += list(nd)
    for side in cs:
        a.append(float(len(side)))
        for l_, op, r_ in side:
            a += [float(l_), float(op), float(r_)]
    a += [S["up_by"], S["down_by"], float(S["every"]), S["min"], S["max"]]
    if S.get("kind") == "funded":                                 # the profit-funded block (comp.rs decode)
        a += [1.0, float(S["buffer"]), float(S["dd_at"]), float(S["dd_more"]), float(S["cut"]), 1.0 if S["down_on"] else 0.0, float(S.get("use", 100))]
    return np.array(a, float)


def _rust():
    if os.environ.get("LENS_CORE") == "0" or os.environ.get("LENS_COMP_RUST") == "0":
        return None
    try:
        from . import core
    except Exception:                                            # noqa: BLE001
        return None
    return core if getattr(core, "LIB", None) is not None and hasattr(core, "comp_eval") else None


def evaluate(Ss, prms, P, lots1, cap, ix, rough=1.0, curve=False, threads=1, engine=None):
    """many strategies over the same paths → per strategy {end, low, hit, dd, curve} — the Rust core when it is there (the same numbers), else
    the Python reference. Ss checked strategies, prms their params (custom_params), P (D × Q day profit at 1 lot), ix (npath × days)"""
    P = np.ascontiguousarray(P, float)
    lots1 = np.ascontiguousarray(lots1, float)
    cap = np.ascontiguousarray(fill(cap, len(lots1)), float)
    ix = np.ascontiguousarray(ix, np.int64)
    core = _rust() if engine != "python" and not any(S.get("kind") == "share" for S in Ss) else None   # "share": the modes' Python step
    if core is not None:
        f0 = np.array([float(compounder(S, prm, 1).st["f"][0]) for S, prm in zip(Ss, prms)], float)
        lad = next((prm.get("ladder") for S, prm in zip(Ss, prms) if S.get("kind") == "funded"), None)
        out = core.comp_eval([encode(S) for S in Ss], prms, f0, P, lots1, cap, ix, float(rough), curve, threads, lad)
        if out is not None:
            return out
    return [_sim_py(S, prm, P, lots1, cap, ix, rough, curve) for S, prm in zip(Ss, prms)]


def boot_ix(D, n=PATHS, days=YEAR, seed=7, lo=0, hi=None):
    """the made-up years' rows: blocks of 10 real days (from the rows lo … hi) in a new order"""
    hi = D if hi is None else hi
    rng = np.random.default_rng(seed)
    st_ = lo + rng.integers(0, max(1, hi - lo - BLOCK + 1), (n, -(-days // BLOCK)))
    return np.minimum((st_[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(n, -1)[:, :days], hi - 1)


def boot_stats(r1, r2, C0):
    return {"p_loss": round(100 * float((r1["end"] < C0).mean()), 2), "p_floor": round(100 * float(r1["hit"].mean()), 2),
            "end_p5": round(float(np.quantile(r1["end"], 0.05)), 0), "end_med": round(float(np.median(r1["end"])), 0),
            "dd95": round(100 * float(np.quantile(r1["dd"], 0.95)), 2), "low_p1": round(float(np.quantile(r1["low"], 0.01)), 0),
            "rough_p_loss": round(100 * float((r2["end"] < C0).mean()), 2), "rough_p_floor": round(100 * float(r2["hit"].mean()), 2),
            "rough_low_p1": round(float(np.quantile(r2["low"], 0.01)), 0)}


def is_safe(b):
    return bool(b["p_loss"] <= 2 and b["p_floor"] <= 1 and b["rough_p_floor"] <= 5)


def setup(P_days, lots1, C0, L, money_days, cap=None):
    """U, fmax, money1 for a book (shared by the modes, your strategy and the research)"""
    lots1 = np.asarray(lots1, float)
    U = unit_risk(P_days @ lots1)
    fmax = fmax_of(lots1, cap, P_days)
    money1 = float((money_days @ lots1).max()) if money_days is not None else 0.0
    return U, fmax, money1


def months_of(days, pnl):
    """the profit of each calendar month [YYYY-MM, ₹]"""
    out = {}
    for d, v in zip(days, pnl):
        out[d[:7]] = out.get(d[:7], 0.0) + float(v)
    return [[m, round(v, 0)] for m, v in out.items()]


def lots_line(lots1, cap, fs, lad=None):
    """the lots of each quant at the starting size, the largest and the last — whole lots of each quant's own lot size (a profit-funded
    strategy: its ladder's rung at that size)"""
    lots1 = np.asarray(lots1, float)
    pick = {"start": float(fs[0]) if len(fs) else 1.0, "max": float(np.max(fs)) if len(fs) else 1.0, "end": float(fs[-1]) if len(fs) else 1.0}

    def at(v):
        if lad is None:
            return lots_at(lots1, np.array([v]), cap)[0]
        if v <= 0:
            return np.zeros(len(lots1))
        return lad[1][int(np.argmin(np.abs(lad[0] - v)))]
    return {k: {"f": v, "lots": [int(x) for x in at(v)]} for k, v in pick.items()}


TX_MAX = 600                    # the transaction table keeps the first 600 size changes


def _tx_row(d, f0, f1, eq, high, pnl, C0, lots_from, lots_to, why, extra=None):
    return {"d": d, "act": "compound" if f1 > f0 else "de-compound" if f1 > 0 else "stopped", "from": round(float(f0), 2), "to": round(float(f1), 2),
            "eq": round(float(eq), 0), "high": round(float(high), 0), "pnl": round(float(pnl), 0), "spare": round(float(eq - C0), 0),
            "lots_from": [int(x) for x in lots_from], "lots_to": [int(x) for x in lots_to], "why": why, **(extra or {})}


def transactions(S, prm, P_days, lots1, cap, days):
    """every size change of a strategy on the real days (owner 2026-12-18: "the transaction table for the compounding"): the same compounder
    replayed in Python (= Rust, bit for bit), with why each one happened — the conditions, the spare profit, the fall, the safety rails"""
    lots1 = np.asarray(lots1, float)
    cu = compounder(S, prm, 1)
    funded = isinstance(cu, Funded)
    share = isinstance(cu, Share)
    out = []
    for d in range(len(days)):
        L0 = cu.lots(lots1, cap)[0]
        v = float(P_days[d] @ L0)
        v1 = float(P_days[d] @ lots1)
        f0 = float(cu.st["f"][0])
        st = cu.day(np.array([v]), np.array([v1]))
        f1 = float(st["f"][0])
        if f1 == f0 or len(out) >= TX_MAX:
            continue
        L1 = cu.lots(lots1, cap)[0]
        eq, high = float(st["eq"][0]), float(st["high"][0])
        if funded:
            w = {k: (x[0] if hasattr(x, "__len__") else x) for k, x in cu.why.items()}
            if bool(st["stopped"][0]):
                why = "the protected floor was reached — stopped"
            elif f1 > f0:
                use = float(S.get("use", 100))
                why = (("your compound conditions held and " if S["up"] else "") + (f"your capital + {use:g} % of the profit" if use < 100 else f"the account {rs_(eq)}")
                       + f" pays for {w['aff']:.2f}× ({rs_(prm['N1'])} for each 1×: "
                       + ("your amount per lot × the lots" if prm.get("own") else "in trades + drawdown money + buffer") + ") — "
                       + (f"capped at its largest size {min(float(S['max']), float(prm['fmax'])):g}×" if f1 >= min(float(S["max"]), float(prm["fmax"])) - 0.05 else "")).rstrip(" —")
            elif w["trig"]:
                why = f"a fall of {rs_(w['fall'])} from the high = {100 * w['fall'] / w['Lt']:.0f} % of your limit — de-compounding by at least {S['cut']:g} %"
            elif w["dn"]:
                why = f"your de-compound conditions held — cut by at least {S['cut']:g} %"
            else:
                why = "the safety rail: the cushion above your floor or the money in the account no longer covers this size"
            extra = {"aff": round(float(w["aff"]), 2), "need": round(float(prm["N1"]) * f1, 0), "spare": round(eq - float(prm["N1"]) * f0, 0)}
        elif share:
            why = ("the protected floor was reached — stopped" if bool(st["stopped"][0]) else
                   f"a new high — {S['reinvest']:g} % of the profit reinvested, one step" if f1 > f0 else
                   f"the brake: a fall of {S['brake']:g} % of your limit — size halved" if bool(st["braked"][0]) else
                   "the cushion above your protected floor got smaller")
            extra = None
        else:
            why = ("your compound conditions held" if f1 > f0 else "your de-compound conditions held, or the safety rail") if S.get("kind") != "funded" else ""
            extra = None
        out.append(_tx_row(days[d], f0, f1, eq, high, v, prm["C0"], L0, L1, why, extra))
    return out


def rs_(v):
    v = float(v)
    a = abs(v)
    t = f"{a / 1e7:.2f} Cr" if a >= 1e7 else f"{a / 1e5:.2f} L" if a >= 1e5 else f"{a:,.0f}"
    return ("−₹" if v < 0 else "₹") + t


def run_custom(P_days, lots1, days, mon, C0, L, cap, money_days, S, seed=7, threads=1, engine=None, own1=None):
    """a compound strategy on the real history and on 1,000 made-up years → a row like the modes'"""
    S = check_strategy(S)
    lots1 = np.asarray(lots1, float)
    U, fmax, money1 = setup(P_days, lots1, C0, L, money_days, cap)
    capv = fill(cap, len(lots1))
    lad = ladder_of(lots1, capv, P_days) if S.get("kind") == "funded" else None
    if lad is not None:
        fmax = min(F_MAX, float(lad[0][-1]))
    prm = custom_params(S, C0, L, U, fmax, money1, lots1, lad, dd_money(P_days, lots1, U), own1)
    if own1:
        money1 = float(own1)
    D = len(P_days)
    h_ = evaluate([S], [prm], P_days, lots1, capv, np.arange(D)[None, :], curve=True, threads=threads, engine=engine)[0]
    pnl, fs, eqs = h_["curve"]
    h = _hist_stats(days, mon, pnl, eqs, fs, C0)
    r1 = evaluate([S], [prm], P_days, lots1, capv, boot_ix(D, seed=seed), threads=threads, engine=engine)[0]
    r2 = evaluate([S], [prm], P_days, lots1, capv, boot_ix(D, seed=seed + 1), rough=1.5, threads=threads, engine=engine)[0]
    b = boot_stats(r1, r2, C0)
    th = max(1, math.ceil(len(days) / 300))
    _tx = transactions(S, prm, P_days, lots1, capv, days)
    top_ = min(float(S["max"]), float(prm["fmax"]))                 # the largest size it can reach (its max, the book's spread rules)
    return {"key": "custom", "name": S["name"], "say": (strategy_words(S) if S.get("kind") == "share" else
                                                       f"Your rules, with the {MODES[S['protect']]['name']} floor and the cushion cap always on."), "strategy": S,
            "words": strategy_words(S), "hist": h, "boot": b, "safe": is_safe(b), "floor": round(C0 - float(prm["floor"]) * L, 0), "own1": round(float(own1), 0) if own1 else None,
            "start_f": float(compounder(S, prm, 1).st["f"][0]), "months": months_of(days, pnl), "lots": lots_line(lots1, capv, fs, lad),
            "tx": _tx, "lines": strategy_lines(S),
            **({"fund": {"N1": round(float(prm["N1"]), 0), "money1": round(float(money1), 0), "U": round(float(U), 0), "DM": round(float(prm["DM"]), 0),
                         "L": float(L), "top": round(top_, 2), "ceiling_at": next((t["d"] for t in _tx if t["to"] >= top_ - 0.05), None),
                         "buffer": 0.0 if own1 else round(float(S["buffer"]) / 100.0 * float(money1), 0), "C0": float(C0), "use": float(S.get("use", 100)),
                         "own": bool(own1)}} if S.get("kind") == "funded" else {}),
            "curve": [[days[i], round(float(eqs[i]), 0), round(float(fs[i]), 2)] for i in range(0, len(days), th)] + [[days[-1], round(float(eqs[-1]), 0), round(float(fs[-1]), 2)]],
            "U": round(U, 0)}


def fingerprint(P, lots1, C0, L, cap):
    """what a compound research was made on: the day profits at 1 lot, the 1× lots, the capital, the limit, the market caps — a new analysis
    with other quants / lots / days gives another one ("if I change the P&L, ask to run it again")"""
    import hashlib
    h = hashlib.sha256()
    for a in (np.round(np.asarray(P, float), 2), np.asarray(lots1, float), np.asarray(cap, float) if cap is not None else np.zeros(1),
              np.array([float(C0), float(L)])):
        h.update(np.ascontiguousarray(a).tobytes())
    return h.hexdigest()[:16]


def book_of(res):
    """the book of a portfolio analysis (bt_runs result, version 2) for the compounder: the day profits at 1 lot (D × Q), the money tied up,
    each quant's market cap (whole lots it can fill), the 1× lots (the goal's lots — whole lots of each quant's own lot size), the capital,
    the limit and the fingerprint"""
    cmp_ = res["compound"]
    P = np.array(res["matrix"]["pnl"], float)
    K = np.array(res["matrix"]["money"], float)
    cap = np.array([q_.get("capacity_med") if q_.get("capacity_med") is not None else np.inf for q_ in res["quants"]], float)
    cap = fill(np.where(np.isfinite(cap), np.maximum(cap, 1.0), 1e15), len(cap))
    lots1 = np.array(cmp_["lots1"], float)
    days = res["matrix"]["days"]
    ym = [int(d[:4]) * 12 + int(d[5:7]) for d in days]
    return {"P": P, "K": K, "cap": cap, "lots1": lots1, "days": days, "mon": np.array([m - ym[0] for m in ym], int), "C0": float(cmp_["C0"]),
            "L": float(cmp_["L"]), "fp": fingerprint(P, lots1, float(cmp_["C0"]), float(cmp_["L"]), cap),
            "names": [f"Q{q_['id']}" for q_ in res["quants"]]}

