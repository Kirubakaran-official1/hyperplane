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
STEP, WAIT, F_MAX = 0.25, 5, 20.0
YEAR, PATHS, BLOCK = 252, 1000, 10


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
    can_up = at_high & (day - st["last_up"] >= WAIT) & ~stopped
    up = (t > f0 + 1e-9) & can_up
    f = np.where(t < f0 - 1e-9, t, f0)                          # down at once
    f = np.where(up, np.minimum(t, f0 + STEP), f)               # up: one step, at a new high, every 5 days at most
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
    return np.minimum(n, 1000)


def simulate(P_days, lots1, prm, cap=None, f_fixed=None, naive=False):
    """one account over the real days: P_days (D × Q, profit at 1 lot of each quant); returns the day profit, the size and the account"""
    D = len(P_days)
    st = start(1, prm)
    pnl, fs, eqs = np.zeros(D), np.zeros(D), np.zeros(D)
    for d in range(D):
        f = np.array([1.0 if f_fixed else (st["eq"][0] / prm["C0"] if naive else st["f"][0])])
        if naive:
            f = np.maximum(np.floor(np.maximum(f, 0) / STEP + 1e-9) * STEP, STEP)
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
            f = np.maximum(np.floor(np.maximum(st["eq"] / prm["C0"], 0) / STEP + 1e-9) * STEP, STEP)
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
    ups = int(np.sum(np.diff(fs) > 1e-9))
    downs = int(np.sum(np.diff(fs) < -1e-9))
    stop = next((days[i] for i, f in enumerate(fs) if f == 0 and i > 0), None)
    return {"end": round(float(eqs[-1]), 0), "profit": round(float(eqs[-1] - C0), 0), "ret_pct": round(100 * float(eqs[-1] - C0) / C0, 1),
            "dd": round(float(dd_rs.max()), 0), "dd_pct": round(100 * float(dd_pct.max()), 2), "low": round(float(min(C0, eqs.min())), 0),
            "low_pct": round(100 * float(min(C0, eqs.min()) - C0) / C0, 2), "worst_month": round(float(min(0.0, ms.min())), 0),
            "under_days": int(under), "double_on": two, "ups": ups, "downs": downs, "stopped_on": stop, "f_end": round(float(fs[-1]), 2),
            "f_max": round(float(fs.max()), 2)}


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


def run(P_days, lots1, days, mon, C0, L, cap=None, money_days=None):
    """every mode on the real history and on 1,000 made-up years (and a rougher market) → the report's `compound`"""
    lots1 = np.asarray(lots1, float)
    if not (lots1 > 0).any():
        return None
    s1 = P_days @ lots1
    U = unit_risk(s1)
    # each quant stops at its own market limit inside lots_at (a capped quant only lowers the risk, so every rule still holds); the size itself
    # stops at F_MAX and where the biggest quant reaches 1,000 lots
    fmax = min(F_MAX, 1000.0 / max(1.0, float(lots1.max())))
    money1 = float((money_days @ lots1).max()) if money_days is not None else 0.0
    out = {"C0": C0, "L": L, "U": round(U, 0), "fmax": round(fmax, 2), "money1": round(money1, 0), "modes": []}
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
                             "start_f": float(start(1, prm)["f"][0]) if kind == "rule" else 1.0, "curve": curves[key]})
    rule = [m for m in out["modes"] if m["key"] in MODES and m["safe"]]
    out["recommended"] = max(rule, key=lambda m: m["hist"]["ret_pct"])["key"] if rule else "safe"
    return out


# ── the compound STRATEGY (owner 2026-12-18: "the compounding itself as a strategy — apply the indicators on top of the P&L, EMA, SMA, RSI,
# ADX, ATR … whenever the condition is met it compounds some points"): rules on the account's own daily curve decide the steps; the protected
# floor, the cushion cap (a bad 3 months can not cross the floor), the money and the size cap stay on whatever the rules say.
# The account is a daily candle: open = yesterday's account, close = today's, low = open + the day's loss (if any), high = max(open, close).
# Every indicator is worked out step by step over any number of accounts at once (the same code for the history, the made-up years and live,
# where the live account replays its whole live curve each close) ──
OPERANDS = {"equity": "Account (₹)", "profit": "Profit since the start (₹)", "fall": "Fall from the high (% of your limit)",
            "since_step": "Profit since the last step (% of the capital)", "days_since": "Trading days since the last step",
            "new_high": "At a new high (1 = yes)", "ema": "EMA of the account", "sma": "SMA of the account", "rsi": "RSI of the account",
            "atr": "ATR of the account (₹)", "adx": "ADX of the account"}
IND = ("ema", "sma", "rsi", "atr", "adx")
OPS = (">", "<", ">=", "<=", "crosses_above", "crosses_below")
PRESETS = {
    "trend": {"name": "Trend — above its EMA", "up": [{"left": "equity", "op": ">", "right": "ema:20"}, {"left": "rsi:14", "op": ">", "right": 50}],
              "down": [{"left": "equity", "op": "<", "right": "ema:50"}, {"left": "fall", "op": ">=", "right": 30}],
              "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25, "protect": "balanced"},
    "momentum": {"name": "Momentum — RSI", "up": [{"left": "rsi:14", "op": ">", "right": 60}], "down": [{"left": "rsi:14", "op": "<", "right": 40}],
                 "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25, "protect": "balanced"},
    "adx": {"name": "Strong trend — ADX", "up": [{"left": "adx:14", "op": ">", "right": 25}, {"left": "equity", "op": ">", "right": "sma:20"}],
            "down": [{"left": "equity", "op": "<", "right": "sma:20"}], "up_by": 0.25, "down_by": 0.25, "every": 10, "max": 3.0, "min": 0.25,
            "protect": "balanced"},
    "earn": {"name": "Earn your way up", "up": [{"left": "since_step", "op": ">=", "right": 5}, {"left": "new_high", "op": ">=", "right": 1}],
             "down": [{"left": "fall", "op": ">=", "right": 25}], "up_by": 0.25, "down_by": 0.25, "every": 5, "max": 3.0, "min": 0.25,
             "protect": "safe"},
}


class Bad(ValueError):
    """a compound strategy that can not run — said in plain words"""


def _opnd(x):
    """'ema:20' → ('ema', 20); 'equity' → ('equity', 0); a number → ('num', value)"""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return ("num", float(x))
    k, _, n = str(x).partition(":")
    if k not in OPERANDS:
        raise Bad(f"Unknown value “{x}”")
    if k in IND:
        try:
            n = int(n)
        except ValueError:
            raise Bad(f"{OPERANDS[k]} needs a length, e.g. {k}:20")
        if not 2 <= n <= 250:
            raise Bad(f"{OPERANDS[k]}: the length is 2 – 250 days")
        return (k, n)
    return (k, 0)


def check_strategy(S):
    """the strategy in plain checks → a clean copy"""
    if not isinstance(S, dict):
        raise Bad("No strategy")
    out = {"name": str(S.get("name") or "My compound strategy")[:60]}
    for side in ("up", "down"):
        rules = S.get(side) or []
        if not isinstance(rules, list) or len(rules) > 6:
            raise Bad(f"“Step {side} when” takes at most 6 conditions")
        clean = []
        for r in rules:
            if r.get("op") not in OPS:
                raise Bad(f"Unknown comparison “{r.get('op')}”")
            _opnd(r.get("left"))
            _opnd(r.get("right"))
            clean.append({"left": r["left"], "op": r["op"], "right": r["right"]})
        out[side] = clean
    if not out["up"]:
        raise Bad("Give at least one condition to step up")
    for k, lo, hi in (("up_by", 0.25, 2.0), ("down_by", 0.25, 2.0), ("max", 0.5, F_MAX), ("min", 0.25, 1.0)):
        v = float(S.get(k, PRESETS["trend"][k]))
        if not lo <= v <= hi or abs(v / STEP - round(v / STEP)) > 1e-9:
            raise Bad(f"{k.replace('_', ' ')} is {lo} – {hi}, in steps of ¼")
        out[k] = v
    out["every"] = int(S.get("every", 5))
    if not 1 <= out["every"] <= 60:
        raise Bad("At most one step up every 1 – 60 trading days")
    out["protect"] = S.get("protect") if S.get("protect") in MODES else "balanced"
    if out["min"] > out["max"]:
        raise Bad("The smallest size is above the largest")
    return out


class Ind:
    """one indicator over n accounts, a day at a time (Wilder's smoothing for RSI / ATR / ADX; seeded with the plain average of the first n)"""
    def __init__(self, kind, k, n):
        self.kind, self.k, self.n, self.t = kind, k, n, 0
        self.v = np.full(n, np.nan)
        self.buf = np.zeros((n, k)) if kind == "sma" else None
        self.prev_c = self.prev_h = self.prev_l = None
        self.a = self.b = self.c = self.dx = None
        self.seed = []

    def update(self, o, h, l, c):
        k = self.k
        if self.kind == "ema":
            self.v = np.where(np.isnan(self.v), c, self.v + 2.0 / (k + 1) * (c - self.v))
        elif self.kind == "sma":
            self.buf[:, self.t % k] = c
            self.v = self.buf.mean(axis=1) if self.t + 1 >= k else np.full(self.n, np.nan)
        elif self.kind == "rsi":
            if self.prev_c is not None:
                ch = c - self.prev_c
                g, ls = np.maximum(ch, 0), np.maximum(-ch, 0)
                if self.a is None:
                    self.seed.append((g, ls))
                    if len(self.seed) == k:
                        self.a = np.mean([x[0] for x in self.seed], axis=0)
                        self.b = np.mean([x[1] for x in self.seed], axis=0)
                else:
                    self.a = (self.a * (k - 1) + g) / k
                    self.b = (self.b * (k - 1) + ls) / k
                if self.a is not None:
                    self.v = np.where(self.b > 0, 100 - 100 / (1 + self.a / np.where(self.b > 0, self.b, 1)), 100.0)
        elif self.kind == "atr":
            tr = h - l if self.prev_c is None else np.maximum.reduce([h - l, np.abs(h - self.prev_c), np.abs(l - self.prev_c)])
            if self.a is None:
                self.seed.append(tr)
                if len(self.seed) == k:
                    self.a = np.mean(self.seed, axis=0)
            else:
                self.a = (self.a * (k - 1) + tr) / k
            if self.a is not None:
                self.v = self.a
        elif self.kind == "adx":
            if self.prev_c is not None:
                tr = np.maximum.reduce([h - l, np.abs(h - self.prev_c), np.abs(l - self.prev_c)])
                up, dn = h - self.prev_h, self.prev_l - l
                pdm = np.where((up > dn) & (up > 0), up, 0.0)
                mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
                if self.a is None:
                    self.seed.append((tr, pdm, mdm))
                    if len(self.seed) == k:
                        self.a = np.sum([x[0] for x in self.seed], axis=0)
                        self.b = np.sum([x[1] for x in self.seed], axis=0)
                        self.c = np.sum([x[2] for x in self.seed], axis=0)
                        self.dxs = []
                else:
                    self.a = self.a - self.a / k + tr
                    self.b = self.b - self.b / k + pdm
                    self.c = self.c - self.c / k + mdm
                if self.a is not None:
                    pdi = 100 * np.where(self.a > 0, self.b / np.where(self.a > 0, self.a, 1), 0.0)
                    mdi = 100 * np.where(self.a > 0, self.c / np.where(self.a > 0, self.a, 1), 0.0)
                    s = pdi + mdi
                    dx = np.where(s > 0, 100 * np.abs(pdi - mdi) / np.where(s > 0, s, 1), 0.0)
                    if self.dx is None:
                        self.dxs.append(dx)
                        if len(self.dxs) == k:
                            self.dx = np.mean(self.dxs, axis=0)
                            self.v = self.dx
                    else:
                        self.dx = (self.dx * (k - 1) + dx) / k
                        self.v = self.dx
        self.prev_c, self.prev_h, self.prev_l = c, h, l
        self.t += 1
        return self.v


class Custom:
    """a compound strategy run over n accounts: day(pnl) → the size for the next day"""
    def __init__(self, S, prm, n):
        self.S, self.P, self.n = S, prm, n
        self.ind = {}
        for side in ("up", "down"):
            for r in S[side]:
                for x in (r["left"], r["right"]):
                    kk = _opnd(x)
                    if kk[0] in IND:
                        self.ind.setdefault(kk, Ind(kk[0], kk[1], n))
        self.prev = {}
        self.st = start(n, prm)
        self.st["f"] = np.minimum(self.st["f"], S["max"])
        self.st["f"] = np.where(self.st["f"] > 0, np.maximum(self.st["f"], np.minimum(S["min"], self.st["f"])), 0.0)
        self.anchor = self.st["eq"].copy()
        self.last = np.zeros(n)

    def _val(self, x, vals):
        kk = _opnd(x)
        if kk[0] == "num":
            return np.full(self.n, kk[1])
        if kk[0] in IND:
            return self.ind[kk].v
        return vals[kk[0]]

    def _cond(self, r, vals, key):
        a, b = self._val(r["left"], vals), self._val(r["right"], vals)
        ok = ~(np.isnan(a) | np.isnan(b))
        op = r["op"]
        if op in (">", "<", ">=", "<="):
            out = {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
        else:
            pa, pb = self.prev.get(key, (np.full(self.n, np.nan), np.full(self.n, np.nan)))
            okp = ~(np.isnan(pa) | np.isnan(pb))
            out = okp & ((pa <= pb) & (a > b) if op == "crosses_above" else (pa >= pb) & (a < b))
        self.prev[key] = (a, b)
        return ok & out

    def day(self, pnl):
        P, S, st = self.P, self.S, self.st
        o = st["eq"]
        c = o + pnl
        lo = o + np.minimum(pnl, 0.0)
        hi = np.maximum(o, c)
        for ind in self.ind.values():
            ind.update(o, hi, lo, c)
        high = np.maximum(st["high"], c)
        d = st["day"] + 1
        floor = P["C0"] - P["floor"] * P["L"]
        Lt = P["L"] * np.maximum(c, P["C0"]) / P["C0"]
        vals = {"equity": c, "profit": c - P["C0"], "fall": 100 * (high - c) / Lt, "since_step": 100 * (c - self.anchor) / P["C0"],
                "days_since": d - self.last, "new_high": (c >= high - 1e-9).astype(float)}
        up = np.ones(self.n, bool)
        for i, r in enumerate(S["up"]):
            up &= self._cond(r, vals, ("u", i))
        down = np.zeros(self.n, bool)
        for i, r in enumerate(S["down"]):
            down |= self._cond(r, vals, ("d", i))
        stopped = st["stopped"] | (c <= floor)
        f0 = st["f"]
        up &= (d - self.last >= S["every"]) & ~down & ~stopped & (f0 > 0)
        f = np.where(down, f0 - S["down_by"], np.where(up, f0 + S["up_by"], f0))
        f = np.clip(f, S["min"], S["max"])
        # the safety rails, whatever the rules said: the cushion over the floor (the REAL size), the money, the size cap
        U = max(P["U"], 1e-9)
        cap = np.minimum.reduce([(c - floor) / U, (c / P["money1"]) if P.get("money1") else np.full(self.n, F_MAX),
                                 np.full(self.n, float(P.get("fmax", F_MAX)))])
        f = np.floor(np.minimum(f, np.maximum(cap, 0)) / STEP + 1e-9) * STEP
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
        self.st = {"eq": c, "high": high, "f": f, "last_up": self.last, "stopped": stopped, "braked": down, "day": d}
        return self.st


def custom_params(S, C0, L, U, fmax, money1, lots1):
    return params(S["protect"], C0, L, U, min(fmax, S["max"]), money1, lots1)


def run_custom(P_days, lots1, days, mon, C0, L, cap, money_days, S, seed=7):
    """a compound strategy on the real history and on 1,000 made-up years → a row like the modes'"""
    S = check_strategy(S)
    lots1 = np.asarray(lots1, float)
    s1 = P_days @ lots1
    U = unit_risk(s1)
    fmax = min(F_MAX, 1000.0 / max(1.0, float(lots1.max())))
    money1 = float((money_days @ lots1).max()) if money_days is not None else 0.0
    prm = custom_params(S, C0, L, U, fmax, money1, lots1)
    D = len(P_days)
    cu = Custom(S, prm, 1)
    pnl, fs, eqs = np.zeros(D), np.zeros(D), np.zeros(D)
    for d in range(D):
        f = cu.st["f"]
        v = float(P_days[d] @ lots_at(lots1, f, cap)[0])
        pnl[d], fs[d] = v, f[0]
        cu.day(np.array([v]))
        eqs[d] = cu.st["eq"][0]
    h = _hist_stats(days, mon, pnl, eqs, fs, C0)

    def boot(rough, sd):
        n, dd_ = PATHS, YEAR
        rng = np.random.default_rng(sd)
        st_ = rng.integers(0, max(1, D - BLOCK + 1), (n, -(-dd_ // BLOCK)))
        ix = np.minimum((st_[:, :, None] + np.arange(BLOCK)[None, None, :]).reshape(n, -1)[:, :dd_], D - 1)
        Pd = P_days if rough == 1.0 else np.where(P_days < 0, P_days * rough, P_days)
        cb = Custom(S, prm, n)
        low = cb.st["eq"].copy()
        hit = np.zeros(n, bool)
        flo = prm["C0"] - prm["floor"] * prm["L"]
        dd = np.zeros(n)
        for d in range(dd_):
            v = (Pd[ix[:, d]] * lots_at(lots1, cb.st["f"], cap)).sum(axis=1)
            s = cb.day(v)
            low = np.minimum(low, s["eq"])
            hit |= s["eq"] <= flo
            dd = np.maximum(dd, (s["high"] - s["eq"]) / s["high"])
        return s["eq"], low, hit, dd
    e1, l1, h1, d1 = boot(1.0, seed)
    e2, l2, h2, _ = boot(1.5, seed + 1)
    b = {"p_loss": round(100 * float((e1 < C0).mean()), 2), "p_floor": round(100 * float(h1.mean()), 2), "end_p5": round(float(np.quantile(e1, 0.05)), 0),
         "end_med": round(float(np.median(e1)), 0), "dd95": round(100 * float(np.quantile(d1, 0.95)), 2), "low_p1": round(float(np.quantile(l1, 0.01)), 0),
         "rough_p_loss": round(100 * float((e2 < C0).mean()), 2), "rough_p_floor": round(100 * float(h2.mean()), 2), "rough_low_p1": round(float(np.quantile(l2, 0.01)), 0)}
    th = max(1, math.ceil(len(days) / 300))
    return {"key": "custom", "name": S["name"], "say": f"Your rules, with the {MODES[S['protect']]['name']} floor and the cushion cap always on.", "strategy": S,
            "hist": h, "boot": b, "safe": bool(b["p_loss"] <= 2 and b["p_floor"] <= 1 and b["rough_p_floor"] <= 5),
            "floor": round(C0 - MODES[S["protect"]]["floor"] * L, 0), "start_f": float(Custom(S, prm, 1).st["f"][0]),
            "curve": [[days[i], round(float(eqs[i]), 0), round(float(fs[i]), 2)] for i in range(0, len(days), th)] + [[days[-1], round(float(eqs[-1]), 0), round(float(fs[-1]), 2)]],
            "U": round(U, 0)}
