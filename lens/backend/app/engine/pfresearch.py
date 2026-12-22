"""The compound RESEARCH v2 (owner 2026-12-18: "the deep research, mutation and optimization for the compound itself, on the same Rust engines";
then "why only a few indicators — bring the combinations of the indicators, and Math … the most safest compounding with very less drawdown with
the historical proof … why only 20k — up to 1 crore on Rust … compounding can reduce the overall drawdown, can increase the Kelly … the
compounding can also fade — monitor it, mutate the saved compounding strategy … validate and test everything").

The compound strategy (engine/pfcomp.py) steps the size by rules; here its rules read the portfolio's P&L at the starting lots (source "pnl") —
the same whatever the sizing does — so every candidate condition is worked out ONCE per path on the Rust core (comp.rs lc_comp_lib, a bitset
per condition and path) and the search only combines them (lc_comp_gen, millions of genomes; the account rules — the floor, the cushion, whole
lots of each quant, the money, the cap — run in full for each one).

  the library — about 3,000 conditions to step up / down: the curve against any moving average (SMA · EMA · WMA · Hull · DEMA · TEMA), one average
                against another of ANY kind, an average rising / falling (against itself N days ago), RSI / Stochastic RSI / CMO / ROC / momentum /
                TRIX / Z-score levels, RSI and TRIX rising, MACD / PPO (histogram, line against signal, rising), Bollinger %B / middle / lower,
                highest / lowest close, ADX, and Math: (fast − slow average) ÷ the curve, (the curve − its average) ÷ ATR. A genome = up to 3 of
                them to step up (all), up to 2 to step down (any), one condition on the account itself each side (a new high, profit since the
                last step, the fall from the high, days since the last step), the step sizes, the cadence (at most one step up every 3 – 20
                trading days — a decent pace, never a hundred changes a week; more than 4 changes a month is penalised), the size range, the floor
  1 research   — random genomes (15 % of the budget)
  2 mutation   — a genetic search: tournament of 3, uniform crossover, mutation to a neighbouring setting / another condition / one less,
                 10 % newcomers a generation, elitism; until 90 % of the budget (up to 1 crore genomes)
  3 optimize   — the best 400 again on 8 × more made-up years; the best 5 of them one setting at a time while it helps
  4 the proof  — the finalists on the general engine (lc_comp — the same numbers as the screening; scratchpad pfresearch_unit.py checks it):
                 the whole real history and 1,000 made-up years + a 1.5× rougher market against NO compounding, the last 30 % of the real days
                 the search never saw, and the history in 4 periods each from the starting money

The search sees only the first 70 % of the real days. Aims (`AIMS`): safest (the default — the smallest fall that still ends higher than no
compounding with a Kelly at least as high), protect (the best bad-year end), grow, steady. Only strategies safe by the modes' rule count."""
import math
import time

import numpy as np

from . import pfcomp as C

AIMS = {"safest": "Safest — less fall, more Kelly", "protect": "Protect my money first", "grow": "Grow the most", "steady": "Steadiest growth"}
BUDGETS = {"1 lakh": 1_00_000, "5 lakh": 5_00_000, "10 lakh": 10_00_000, "20 lakh": 20_00_000, "30 lakh": 30_00_000, "50 lakh": 50_00_000,
           "1 crore": 1_00_00_000}
TRAIN = 0.7
NA, NB = 16, 128                                                   # made-up years a screen (each normal and rough) · at the optimize step
CHG_MAX = 4.0                                                      # size changes a month that still count as a decent pace (above = penalised)
MA = ["sma", "ema", "wma", "hma", "dema", "tema"]
LS = [5, 10, 15, 20, 30, 40, 50, 75, 100]
MACD = ["12:26:9", "8:21:5", "5:35:5", "19:39:9"]


class Stop(Exception):
    """the person stopped the research"""


# ── the library: (family, setting indices, condition); a family's settings in grid order, so a neighbour is one step on one setting ──
def _fam():
    up, dn = [], []

    def add(lst, fam, grid, fn):
        keys = list(grid)
        idx = [[]]
        for k in keys:
            idx = [i + [j] for i in idx for j in range(len(grid[k]))]
        for ii in idx:
            c = fn({k: grid[k][j] for k, j in zip(keys, ii)})
            if c is not None:
                lst.append((fam, tuple(ii), c))
    for lst, gt, s in ((up, ">", 1), (dn, "<", -1)):
        add(lst, "curve_ma", {"k": MA, "n": LS}, lambda p: ("curve", gt, f"{p['k']}:{p['n']}"))
        add(lst, "ma_ma", {"k": MA, "n": [5, 10, 15, 20, 30], "k2": MA, "m": [20, 30, 40, 50, 75, 100]},
            lambda p: (f"{p['k']}:{p['n']}", gt, f"{p['k2']}:{p['m']}") if p["n"] < p["m"] else None)
        add(lst, "ma_slope", {"k": MA, "n": LS, "j": [1, 3, 5, 10]}, lambda p: (f"{p['k']}:{p['n']}", gt, f"{p['k']}:{p['n']}#{p['j']}"))
        add(lst, "rsi", {"n": [7, 10, 14, 21, 30], "x": [45, 50, 55, 60, 65, 70] if s > 0 else [30, 35, 40, 45, 50, 55]},
            lambda p: (f"rsi:{p['n']}", gt, p["x"]))
        add(lst, "rsi_slope", {"n": [7, 14, 21], "j": [1, 3, 5]}, lambda p: (f"rsi:{p['n']}", gt, f"rsi:{p['n']}#{p['j']}"))
        add(lst, "srsi", {"n": [10, 14, 21], "x": [50, 60, 70, 80] if s > 0 else [10, 20, 30, 40]}, lambda p: (f"stochrsi:{p['n']}", gt, p["x"]))
        add(lst, "cmo", {"n": [9, 14, 20], "x": [0, 10, 20, 30, 40] if s > 0 else [-40, -30, -20, -10, 0]}, lambda p: (f"cmo:{p['n']}", gt, p["x"]))
        add(lst, "roc", {"n": [5, 10, 20, 40, 60], "x": [0, 0.5, 1, 2, 3, 5] if s > 0 else [-5, -3, -2, -1, -0.5, 0]}, lambda p: (f"roc:{p['n']}", gt, p["x"]))
        add(lst, "mom", {"n": [5, 10, 20, 40]}, lambda p: (f"mom:{p['n']}", gt, 0))
        add(lst, "trix", {"n": [9, 15, 20, 30]}, lambda p: (f"trix:{p['n']}", gt, 0))
        add(lst, "trix_slope", {"n": [9, 15, 20, 30]}, lambda p: (f"trix:{p['n']}", gt, f"trix:{p['n']}#1"))
        add(lst, "z", {"n": [10, 20, 40], "x": [0, 0.5, 1, 1.5]}, lambda p: (f"zscore:{p['n']}", gt, s * p["x"]))
        add(lst, "macd_hist", {"c": MACD}, lambda p: (f"macd:{p['c']}@hist", gt, 0))
        add(lst, "macd_line", {"c": MACD}, lambda p: (f"macd:{p['c']}@line", gt, f"macd:{p['c']}@signal"))
        add(lst, "macd_slope", {"c": MACD}, lambda p: (f"macd:{p['c']}@hist", gt, f"macd:{p['c']}@hist#1"))
        add(lst, "ppo", {"c": MACD, "x": [0, 0.25, 0.5, 1]}, lambda p: (f"ppo:{p['c']}@hist", gt, s * p["x"]))
        add(lst, "bbp", {"n": [10, 20, 40], "k": [1.5, 2, 2.5], "x": [50, 60, 70, 80, 90] if s > 0 else [10, 20, 30, 40, 50]},
            lambda p: (f"bb:{p['n']}:{p['k']}@pctb", gt, p["x"]))
        add(lst, "bb_mid", {"n": [10, 20, 40]}, lambda p: ("curve", gt, f"bb:{p['n']}:2@middle"))
        add(lst, "spread", {"n": [5, 10, 20], "m": [30, 50, 100], "x": [0, 0.001, 0.0025, 0.005]},
            lambda p: ({"math": [{"math": [f"ema:{p['n']}", "-", f"sma:{p['m']}"]}, "/", "curve"]}, gt, s * p["x"]))
        add(lst, "stretch", {"n": [10, 20, 50], "x": [0, 0.5, 1, 2]},
            lambda p: ({"math": [{"math": ["curve", "-", f"sma:{p['n']}"]}, "/", "atr:14"]}, gt, s * p["x"]))
        add(lst, "adx", {"n": [10, 14, 20], "x": [20, 25, 30] if s > 0 else [15, 20]}, lambda p: (f"adx:{p['n']}", gt, p["x"]))
    add(up, "breakout", {"n": [10, 20, 40, 60]}, lambda p: ("curve", ">=", f"hh:{p['n']}"))
    add(dn, "breakdown", {"n": [10, 20, 40, 60]}, lambda p: ("curve", "<=", f"ll:{p['n']}"))
    add(dn, "bb_low", {"n": [10, 20, 40], "k": [1.5, 2, 2.5]}, lambda p: ("curve", "<", f"bb:{p['n']}:{p['k']}@lower"))
    return up, dn


UP_LIB, DN_LIB = _fam()
# the conditions on the account itself (comp.rs lc_comp_gen kinds): up 1 a new high · 2 profit since the last step ≥ · 3 the fall ≤ · 4 days since ≥;
# down 1 the fall ≥ · 2 profit since the last step ≤
STATE_UP = [None, ("new_high", ">=", 1, 1)] + [("since_step", ">=", v, 2) for v in (1, 2, 3, 5, 8)] + [("fall", "<=", v, 3) for v in (5, 10, 15, 20)] + \
           [("days_since", ">=", v, 4) for v in (5, 10, 20)]
STATE_DN = [None] + [("fall", ">=", v, 1) for v in (10, 15, 20, 25, 30, 40, 50, 60)] + [("since_step", "<=", v, 2) for v in (-1, -2, -3, -5)]
ST_UP = np.array([[0.0, 0.0]] + [[x[3], float(x[2])] for x in STATE_UP[1:]])
ST_DN = np.array([[0.0, 0.0]] + [[x[3], float(x[2])] for x in STATE_DN[1:]])
STEPS = {"up_by": [0.25, 0.5], "down_by": [0.25, 0.5, 1.0], "every": [3, 5, 10, 15, 20], "min": [0.25, 0.5, 0.75, 1.0],
         "max": [1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0], "protect": ["safe", "balanced", "aggressive"]}
SK = list(STEPS)
# a genome = 13 whole numbers: 0 – 2 up conditions (library index, −1 = none), 3 – 4 down conditions, 5 the up state condition, 6 the down one,
# 7 – 12 the step settings' indices (up_by, down_by, every, min, max, protect)
# 13 kind (0 steps · 1 profit-funded), 14 – 17 the profit-funded numbers' indices (buffer, dd_at, dd_more, cut), 18 de-compounding on (0 / 1)
FUND = {"buffer": [0, 5, 10, 20, 30], "dd_at": [10, 20, 30, 50, 75], "dd_more": [5, 10, 20, 30], "cut": [25, 50, 75]}
FK = list(FUND)
NG = 19


class Lib:
    """the conditions of one research (the library + a seeded strategy's own), their neighbours, the library as one Rust strategy"""
    def __init__(self, extra_up=(), extra_dn=()):
        self.items = list(UP_LIB) + [("own", (j,), c) for j, c in enumerate(extra_up)]
        self.nup = len(self.items)
        self.items += list(DN_LIB) + [("own", (j,), c) for j, c in enumerate(extra_dn)]
        self.K = len(self.items)
        self.parsed = [(C._opnd(c[0]), c[1], C._opnd(c[2])) for _, _, c in self.items]
        pos = {(k < self.nup, f, i): k for k, (f, i, _) in enumerate(self.items)}
        nb = []
        for k, (f, i, _) in enumerate(self.items):
            ns = []
            for a in range(len(i)):
                for d in (-1, 1):
                    j = list(i)
                    j[a] += d
                    x = pos.get((k < self.nup, f, tuple(j)))
                    if x is not None and f != "own":
                        ns.append(x)
            nb.append(ns)
        w = max(1, max(len(x) for x in nb))
        self.nb = np.full((self.K, w), -1, np.int64)
        for k, ns in enumerate(nb):
            self.nb[k, :len(ns)] = ns
        self.nbn = np.array([len(x) for x in nb])
        self.enc = C.encode({"src": "pnl", "up_by": 0.25, "down_by": 0.25, "every": 1, "min": 0.25, "max": 1.0}, (self.parsed, []))
        names = sorted({f for f, _, _ in self.items})
        self.fam = np.array([names.index(f) for f, _, _ in self.items], np.int64)    # each condition's family (the concept)

    def cond(self, k):
        L_, op, R_ = self.items[k][2]
        return {"left": C.opnd_text(L_), "op": op, "right": C.opnd_text(R_)}


def strategy_of(lib, g, name="Researched"):
    """a genome → the strategy it is (what the general engine runs, what is saved)"""
    S = {"name": name, "src": "pnl", "up": [], "down": [], **{k: STEPS[k][int(g[7 + i])] for i, k in enumerate(SK)}}
    for j in (0, 1, 2):
        if g[j] >= 0:
            S["up"].append(lib.cond(int(g[j])))
    if g[5] > 0:
        a, op, v, _ = STATE_UP[int(g[5])]
        S["up"].append({"left": a, "op": op, "right": v})
    for j in (3, 4):
        if g[j] >= 0:
            S["down"].append(lib.cond(int(g[j])))
    if g[6] > 0:
        a, op, v, _ = STATE_DN[int(g[6])]
        S["down"].append({"left": a, "op": op, "right": v})
    if S["min"] > S["max"]:
        S["min"] = STEPS["min"][0]
    if len(g) > 13 and g[13] == 1:                                # profit-funded: the size from the spare profit, de-compounding on the fall
        S.update(kind="funded", down_on=bool(g[18]), max=C.F_MAX, **{k: FUND[k][int(g[14 + i])] for i, k in enumerate(FK)})   # no top but its ladder's
    return C.check_strategy(S)


class Bench:
    """the book, the made-up years, the library's bitsets and the screening"""
    def __init__(self, P, lots1, cap, K, C0, L, seed, threads, lib):
        self.P, self.lots1, self.C0, self.L, self.threads, self.lib = np.ascontiguousarray(P, float), np.asarray(lots1, float), float(C0), float(L), threads, lib
        self.cap = C.fill(cap, len(lots1))                          # no market fill unless pfcomp.MARKET_FILL
        self.D = len(P)
        self.n_tr = max(C.BLOCK + 1, int(self.D * TRAIN))
        self.U, self.fmax, self.money1 = C.setup(self.P, self.lots1, C0, L, K, self.cap)
        self.seed, self.core, self.tested, self.sets = seed, C._rust(), 0, {}
        self.lad = C.ladder_of(self.lots1, self.cap, self.P)
        self.DM = C.dd_money(self.P, self.lots1, self.U)          # the drawdown money of "Money you need" (profit-funded's 1×)
        self.f0 = np.zeros((3, len(STEPS["max"])))
        self.prm = np.zeros((3, len(STEPS["max"]), 6))
        for a, pk in enumerate(STEPS["protect"]):
            for b, mx in enumerate(STEPS["max"]):
                S = C.check_strategy({"src": "pnl", "up": [{"left": "new_high", "op": ">=", "right": 1}], "max": mx, "protect": pk})
                pr = self.prm_of(S)
                self.f0[a, b] = float(C.Custom(S, pr, 1).st["f"][0])
                self.prm[a, b] = [pr["C0"], pr["L"], pr["U"], pr["floor"], pr["fmax"], pr["money1"]]

    def prm_of(self, S):
        if S.get("kind") == "funded":                              # profit-funded: along the ladder, up to its top (= genes())
            return C.custom_params(S, self.C0, self.L, self.U, min(C.F_MAX, float(self.lad[0][-1])), self.money1, self.lots1, self.lad, self.DM,
                                   getattr(self, "own1", None))
        return C.custom_params(S, self.C0, self.L, self.U, self.fmax, self.money1, self.lots1, own1=getattr(self, "own1", None))

    def paths(self, name, n=NA):
        """a set of paths — the first 70 % of the real days (one path), or n normal + n rough (1.5×) made-up years cut from them — and the
        library's bitsets on it"""
        if name in self.sets:
            return self.sets[name]
        if name in ("hist", "W"):                                # the first 70 % of the real days · the same in 3 stretches, each from the start money
            w = self.n_tr // 3
            ix = np.arange(self.n_tr)[None, :] if name == "hist" else np.ascontiguousarray(np.arange(3 * w).reshape(3, w))
            rough = np.ones(len(ix))
            bits, _ = self.core.comp_lib(self.lib.enc, self.P, self.lots1, ix, 1.0, self.C0, self.threads)
        else:
            sd = self.seed + (0 if name == "A" else 100)
            i1 = np.ascontiguousarray(C.boot_ix(self.D, n=n, seed=sd, hi=self.n_tr))
            i2 = np.ascontiguousarray(C.boot_ix(self.D, n=n, seed=sd + 1, hi=self.n_tr))
            ix = np.ascontiguousarray(np.vstack([i1, i2]))
            rough = np.concatenate([np.ones(n), np.full(n, 1.5)])
            b1, k = self.core.comp_lib(self.lib.enc, self.P, self.lots1, i1, 1.0, self.C0, self.threads)
            b2, _ = self.core.comp_lib(self.lib.enc, self.P, self.lots1, i2, 1.5, self.C0, self.threads)
            nw = (ix.shape[1] + 63) // 64
            bits = np.ascontiguousarray(np.concatenate([b1.reshape(k, n, nw), b2.reshape(k, n, nw)], axis=1).reshape(-1))
        self.sets[name] = (ix, rough, bits)
        return self.sets[name]

    def genes(self, G):
        """the genomes as comp.rs reads them (rows of 21 numbers) + each one's params (7) and starting size"""
        gen = np.zeros((len(G), 21))
        gen[:, 0:5] = G[:, 0:5]
        gen[:, 5:7] = ST_UP[G[:, 5]]
        gen[:, 7:9] = ST_DN[G[:, 6]]
        for i, k in enumerate(SK[:5]):
            gen[:, 9 + i] = np.asarray(STEPS[k], float)[G[:, 7 + i]]
        fund = G[:, 13] == 1
        gen[:, 13] = np.where(fund, C.F_MAX, gen[:, 13])                # profit-funded: no top but its ladder's (= strategy_of)
        gen[:, 12] = np.where(gen[:, 12] > gen[:, 13], STEPS["min"][0], gen[:, 12])
        gen[:, 14] = G[:, 12]
        gen[:, 15] = fund
        for i, k in enumerate(FK[1:]):                            # dd_at, dd_more, cut
            gen[:, 16 + i] = np.asarray(FUND[k], float)[G[:, 15 + i]]
        gen[:, 19] = G[:, 18]
        prm = np.zeros((len(G), 7))
        prm[:, :6] = self.prm[G[:, 12], G[:, 11]]
        buf = np.asarray(FUND["buffer"], float)[G[:, 14]]
        prm[:, 6] = np.where(fund, self.money1 + self.DM + buf / 100.0 * self.money1, 0.0)
        top = float(self.lad[0][-1])
        prm[:, 4] = np.where(fund, min(C.F_MAX, top), prm[:, 4])
        return np.ascontiguousarray(gen), np.ascontiguousarray(prm), np.ascontiguousarray(self.f0[G[:, 12], G[:, 11]])

    def run(self, G, name, n=NA):
        """the genomes G (rows) on a set of paths → G × npath × 9 (end, low, floor hit, worst fall %, wins Σ / n, losses Σ / n, size changes)"""
        ix, rough, bits = self.paths(name, n)
        gen, prm, f0 = self.genes(G)
        return self.core.comp_gen(bits, self.lib.K, ix.shape[0], ix.shape[1], gen, prm, f0, self.P, self.lots1, self.cap, ix, rough, self.threads, self.lad)

    def fixed(self, name, n=NA):
        """no compounding on the same paths: the starting lots all the way (the modes' "No compounding")"""
        ix, rough, _ = self.paths(name, n)
        lots = C.lots_at(self.lots1, np.array([1.0]), self.cap)[0]
        out = np.zeros((ix.shape[0], 9))
        for p_ in range(ix.shape[0]):
            Pd = self.P[ix[p_]]
            if rough[p_] != 1.0:
                Pd = np.where(Pd < 0, Pd * rough[p_], Pd)
            v = Pd @ lots
            eq = self.C0 + np.cumsum(v)
            prev = np.concatenate([[self.C0], eq[:-1]])
            hi = np.maximum.accumulate(np.maximum(eq, self.C0))
            r = np.where(prev > 0, v / np.where(prev > 0, prev, 1), 0.0)
            out[p_] = [eq[-1], min(self.C0, eq.min()), float(eq.min() <= self.C0 - self.L), float(((hi - eq) / hi).max()),
                       r[r > 0].sum(), float((r > 0).sum()), r[r < 0].sum(), float((r < 0).sum()), 0]
        return out


def kelly(o):
    """the account's Kelly (pfcomp.kelly_of — win rate and the average winning ÷ losing day) from a path's report"""
    return C.kelly_of(o[..., 4], o[..., 5], o[..., 6], o[..., 7])


def scores(B, H, S_, aim, FH, FS, W=None, FW=None):
    """the aim's number for each genome (higher = better) from its train-history row H (G × 8) and its made-up years S_ (G × 2n × 8, the second
    half rough), against no compounding on the same (FH, FS). Safe by the modes' rule and a decent pace are required (a big penalty otherwise);
    "safest" also requires ending higher than no compounding with a Kelly at least as high, on the real days and in the typical year"""
    C0 = B.C0
    n = S_.shape[1] // 2
    nrm, rgh = S_[:, :n], S_[:, n:]
    p_loss = 100 * (nrm[:, :, 0] < C0).mean(axis=1)
    p_floor = 100 * nrm[:, :, 2].mean(axis=1)
    r_floor = 100 * rgh[:, :, 2].mean(axis=1)
    end_med = np.median(nrm[:, :, 0], axis=1)
    end_p5 = np.quantile(nrm[:, :, 0], 0.05, axis=1)
    dd95 = 100 * np.quantile(nrm[:, :, 3], 0.95, axis=1)
    kh, kf = kelly(H), float(kelly(FH))
    k_med, fk_med = np.median(kelly(nrm), axis=1), float(np.median(kelly(FS[:n])))
    chg = H[:, 8] / max(1.0, B.n_tr / 21.0)
    viol = np.maximum(p_loss - 2, 0) + np.maximum(p_floor - 1, 0) + np.maximum(r_floor - 5, 0) + 10 * H[:, 2] + 5 * np.maximum(chg - CHG_MAX, 0)
    fix_end, fix_dd = float(FH[0]), 100 * float(FH[3])
    fix_med, fix_dd95 = float(np.median(FS[:n, 0])), 100 * float(np.quantile(FS[:n, 3], 0.95))
    if aim == "safest":
        need = (np.maximum(fix_end - H[:, 0], 0) / C0 * 100 + np.maximum(kf - kh, 0) / max(abs(kf), 0.01) * 10
                + np.maximum(fix_med - end_med, 0) / C0 * 100 + np.maximum(fk_med - k_med, 0) / max(abs(fk_med), 0.01) * 10)
        if W is not None:                                         # the historical proof's own test, inside the training days: each stretch
            kw, fkw = kelly(W), kelly(FW)                         # from the start money no deeper a fall and no lower a Kelly than no compounding
            need = need + (np.maximum(100 * (W[:, :, 3] - FW[None, :, 3]), 0).sum(axis=1)
                           + (np.maximum(fkw[None, :] - kw, 0) / np.maximum(np.abs(fkw[None, :]), 0.01) * 10).sum(axis=1))
        J = (0.5 * fix_dd + 0.5 * fix_dd95) - (0.5 * 100 * H[:, 3] + 0.5 * dd95) + 0.05 * np.clip(kh / max(abs(kf), 0.01), 0, 10) - 20 * need
    elif aim == "grow":
        J = end_med / C0
    elif aim == "steady":
        J = (end_med - C0) / C0 / np.maximum(dd95, 0.5) * 10
    else:
        J = end_p5 / C0
    return J - 100 * viol


def _random(rg, lib, n):
    G = np.full((n, NG), -1, np.int64)
    nu = rg.integers(1, 4, n)
    for j in range(3):
        G[:, j] = np.where(j < nu, rg.integers(0, lib.nup, n), -1)
    nd = rg.integers(0, 3, n)
    for j in range(2):
        G[:, 3 + j] = np.where(j < nd, rg.integers(lib.nup, lib.K, n), -1)
    G[:, 5] = np.where(rg.random(n) < 0.35, rg.integers(1, len(STATE_UP), n), 0)
    G[:, 6] = np.where(rg.random(n) < 0.5, rg.integers(1, len(STATE_DN), n), 0)
    for i, k in enumerate(SK):
        G[:, 7 + i] = rg.integers(0, len(STEPS[k]), n)
    G[:, 13] = rg.integers(0, 2, n)                               # half of them profit-funded
    for i, k in enumerate(FK):
        G[:, 14 + i] = rg.integers(0, len(FUND[k]), n)
    G[:, 18] = (rg.random(n) < 0.8).astype(np.int64)
    return _repair(G)


# owner 2026-12-18: "the profit-based compound as the condition need to be met + profit … the research must happen based on this" — every
# genome is profit-funded (it compounds only when its conditions hold AND the spare profit pays for it; de-compounds on the fall) with at
# least one condition. False = both kinds, as before.
# owner, later: "bring the option — normal compound and profit-based compound": the research's KIND = "funded" (the default) or "steps"
# (compound / de-compound by fixed steps when the conditions hold); set per research (each engine job is its own process)
KIND = "funded"


def _repair(G):
    if KIND in ("funded", "steps"):
        G[:, 13] = 1 if KIND == "funded" else 0
    none = (G[:, 0] < 0) & (G[:, 1] < 0) & (G[:, 2] < 0) & (G[:, 5] == 0)   # always a condition to compound on
    G[none, 5] = 1                                               # no condition to step up at all = "at a new high"
    mn = np.asarray(STEPS["min"])[G[:, 10]]
    mx = np.asarray(STEPS["max"])[G[:, 11]]
    G[mn > mx, 10] = 0
    return G


def _mutate(rg, lib, G):
    G = G.copy()
    n = len(G)
    for rnd_ in range(2):
        col = rg.integers(0, NG, n)
        act = rg.random(n) < (0.95 if rnd_ == 0 else 0.4)
        r = rg.random(n)
        for c in range(NG):
            idx = np.where(act & (col == c))[0]
            if not len(idx):
                continue
            if c <= 4:
                up = c <= 2
                cur = G[idx, c]
                has = cur >= 0
                nbn = np.where(has, lib.nbn[np.maximum(cur, 0)], 0)
                pick = (rg.random(len(idx)) * np.maximum(nbn, 1)).astype(np.int64)
                nbr = lib.nb[np.maximum(cur, 0), np.minimum(pick, lib.nb.shape[1] - 1)]
                rnd = rg.integers(0, lib.nup, len(idx)) if up else rg.integers(lib.nup, lib.K, len(idx))
                rr = r[idx]
                new = np.where(has & (rr < 0.55) & (nbn > 0) & (nbr >= 0), nbr, np.where(rr < 0.85, rnd, -1))
                if c == 0:
                    new = np.where(new < 0, rnd, new)
                G[idx, c] = new
            elif c == 5:
                G[idx, c] = rg.integers(0, len(STATE_UP), len(idx))
            elif c == 6:
                G[idx, c] = rg.integers(0, len(STATE_DN), len(idx))
            elif c <= 12:
                G[idx, c] = np.clip(G[idx, c] + rg.choice([-1, 1], len(idx)), 0, len(STEPS[SK[c - 7]]) - 1)
            elif c == 13 or c == 18:                              # the kind / de-compounding on: flipped now and then
                G[idx, c] = np.where(rg.random(len(idx)) < 0.3, 1 - G[idx, c], G[idx, c])
            else:
                G[idx, c] = np.clip(G[idx, c] + rg.choice([-1, 1], len(idx)), 0, len(FUND[FK[c - 14]]) - 1)
    return _repair(G)


def _cross(rg, A, B_):
    return _repair(np.where(rg.random(A.shape) < 0.5, A, B_))


def _concept(lib, G):
    """a genome's concept = the family of its first compound condition × the family of its first de-compound condition"""
    up = np.where(G[:, 0] >= 0, lib.fam[np.maximum(G[:, 0], 0)], -1)
    dn = np.where(G[:, 3] >= 0, lib.fam[np.maximum(G[:, 3], 0)], -1)
    return (up + 1) * 1000 + (dn + 1)


def _niche(lib, G, J, n, share=0.12):
    """the best n of G (by J, unique) with no concept above `share` of them while others wait — the search keeps many concepts alive
    (owner 2026-12-18: "1,000s of concepts for compound and de-compound … you only explore a little")"""
    o = np.argsort(-J, kind="stable")
    G, J = G[o], J[o]
    _, first = np.unique(G, axis=0, return_index=True)
    first = np.sort(first)
    G, J = G[first], J[first]
    key = _concept(lib, G)
    cap_ = max(3, int(share * n))
    seen, take, rest = {}, [], []
    for i, k in enumerate(key):
        if seen.get(k, 0) < cap_:
            seen[k] = seen.get(k, 0) + 1
            take.append(i)
        else:
            rest.append(i)
        if len(take) >= n:
            break
    idx = np.array((take + rest)[:n], np.int64)
    idx = idx[np.argsort(-J[idx], kind="stable")]
    return G[idx], J[idx]


def _uniq(G):
    _, i = np.unique(G, axis=0, return_index=True)
    return G[np.sort(i)]


def _neighbours(lib, g):
    """every genome one setting away from g (the optimize step)"""
    out = []
    for c in range(NG):
        if c <= 4:
            cur = g[c]
            if cur >= 0:
                for x in lib.nb[cur][lib.nb[cur] >= 0]:
                    h = g.copy()
                    h[c] = x
                    out.append(h)
            continue
        if c == 13 or c == 18:
            h = g.copy()
            h[c] = 1 - h[c]
            out.append(h)
            continue
        top = (len(STATE_UP) if c == 5 else len(STATE_DN) if c == 6 else len(STEPS[SK[c - 7]]) if c <= 12 else len(FUND[FK[c - 14]])) - 1
        for d in (-1, 1):
            if 0 <= g[c] + d <= top:
                h = g.copy()
                h[c] += d
                out.append(h)
    return _uniq(_repair(np.array(out))) if out else np.zeros((0, NG), np.int64)


def seed_genomes(lib, S):
    """a saved strategy as a genome the search starts from (its own conditions are in the library as "own")"""
    g = np.full(NG, -1, np.int64)
    k_up = [k for k in range(lib.nup) if lib.items[k][0] == "own"][:3]
    k_dn = [k for k in range(lib.nup, lib.K) if lib.items[k][0] == "own"][:2]
    g[0:len(k_up)] = k_up
    g[3:3 + len(k_dn)] = k_dn
    g[5] = g[6] = 0
    for i, k in enumerate(SK):
        vals = STEPS[k]
        g[7 + i] = vals.index(S[k]) if k == "protect" and S[k] in vals else 1 if k == "protect" else int(np.argmin([abs(x - S[k]) for x in vals]))
    g[13] = 1 if S.get("kind") == "funded" else 0
    for i, k in enumerate(FK):
        g[14 + i] = int(np.argmin([abs(x - float(S.get(k, FUND[k][1]))) for x in FUND[k]]))
    g[18] = 1 if S.get("down_on", True) else 0
    return _repair(g[None, :])


def research(P, lots1, days, C0, L, cap, K, aim="safest", budget=BUDGETS["1 lakh"], threads=1, progress=None, seed=7, modes=None, seed_strategy=None,
             kind="funded"):
    """the whole research → the report (see the module's docstring). progress(fraction, text) → False stops it. kind = "funded" | "steps" """
    global KIND
    KIND = kind if kind in ("funded", "steps") else "funded"
    t0 = time.time()
    aim = aim if aim in AIMS else "safest"
    budget = int(max(1000, min(budget, BUDGETS["1 crore"])))
    if C._rust() is None:
        raise C.Bad("The compound research needs the Rust engine, which is not loaded here")
    own_up, own_dn, seeded = [], [], None
    if seed_strategy:
        seeded = C.check_strategy(seed_strategy)
        for side, acc in (("up", own_up), ("down", own_dn)):
            for r in seeded[side]:
                L_, R_ = C._opnd(r["left"]), C._opnd(r["right"])
                if _signal_only(L_) and _signal_only(R_):
                    conv = (lambda x: x) if seeded["src"] == "pnl" else _to_curve
                    acc.append((conv(r["left"]), r["op"], conv(r["right"])))
    lib = Lib(own_up[:3], own_dn[:2])
    B = Bench(P, lots1, cap, K, C0, L, seed, threads, lib)
    rg = np.random.default_rng(seed)
    journey, gens = [], []

    def say(text):
        if progress and progress(min(0.95, 0.9 * B.tested / budget), text) is False:
            raise Stop()
    say("Working out the library's conditions on the made-up years")
    FH, FSA, FW = B.fixed("hist")[0], B.fixed("A"), B.fixed("W")

    def score(G, name="A", n=NA, FS=None):
        H = B.run(G, "hist")[:, 0, :]
        S_ = B.run(G, name, n)
        W = B.run(G, "W") if aim == "safest" else None
        B.tested += len(G)
        return scores(B, H, S_, aim, FH, FSA if FS is None else FS, W, FW)

    # 1 · research — a wide random look (+ the saved strategy and its mutations when improving it)
    pop_n = int(np.clip(budget // 150, 400, 20_000))
    G = _random(rg, lib, max(pop_n, int(budget * 0.15)))
    if seeded is not None:
        s0 = seed_genomes(lib, seeded)
        G = np.vstack([s0, _mutate(rg, lib, s0.repeat(pop_n // 4, axis=0)), G])
    G = _uniq(G)
    Js = []
    for i in range(0, len(G), 20_000):
        Js.append(score(G[i:i + 20_000]))
        say(f"Researching — {B.tested:,} strategies tested")
    J = np.concatenate(Js)
    o = np.argsort(-J, kind="stable")[:pop_n]
    pop, pj = G[o], J[o]
    seed_j = float(J[0]) if seeded is not None else None
    journey.append({"step": "research", "tested": B.tested, "best": round(float(pj[0]), 4)})

    # 2 · the deep search in ROUNDS (owner 2026-12-18: "try some, mutate, then again mutate, then optimize … then bring the best"): each round =
    # a fresh wide look + the elites so far mutated again → the genetic mutation for its share of the budget → the round's best optimized one
    # setting at a time → the elites. The population keeps many concepts (_niche), so it never narrows to one idea.
    R = 2 if budget <= 1_00_000 else 3 if budget <= 5_00_000 else 4 if budget <= 20_00_000 else 6
    elite, ej = pop[:0], pj[:0]
    stale, best, restarts = 0, float(pj[0]), 0
    for rnd in range(R):
        end_at = budget * 0.85 * (rnd + 1) / R
        if rnd > 0:                                               # a new round: fresh + the elites mutated again (and again)
            m1 = _mutate(rg, lib, elite.repeat(max(2, pop_n // max(1, 2 * len(elite))), axis=0))
            fresh = _uniq(np.vstack([_random(rg, lib, pop_n), m1, _mutate(rg, lib, m1)]))
            fj = score(fresh)
            pop, pj = _niche(lib, np.vstack([pop, fresh, elite]), np.concatenate([pj, fj, ej]), pop_n)
            stale = 0
            say(f"Round {rnd + 1} of {R} — a fresh look + the best so far mutated again, {B.tested:,} tested")
        g0 = len(gens)
        while B.tested < end_at:
            if stale >= 25:                                       # stuck: keep the best 5 %, the rest new
                keep_n = max(8, pop_n // 20)
                fresh = _uniq(np.vstack([_random(rg, lib, pop_n), _mutate(rg, lib, pop[:keep_n].repeat(4, axis=0))]))
                fj = score(fresh)
                pop, pj = _niche(lib, np.vstack([pop[:keep_n], fresh]), np.concatenate([pj[:keep_n], fj]), pop_n)
                stale, restarts = 0, restarts + 1
                say(f"Round {rnd + 1} — a fresh start ({restarts}), {B.tested:,} tested")
                continue
            k_ = min(pop_n, int(end_at) - B.tested)
            if k_ < 50:
                break
            t = rg.integers(0, len(pop), (k_, 3))
            pa = t[np.arange(k_), np.argmax(pj[t], axis=1)]
            t = rg.integers(0, len(pop), (k_, 3))
            pb = t[np.arange(k_), np.argmax(pj[t], axis=1)]
            kids = np.where((rg.random(k_) < 0.7)[:, None], _cross(rg, pop[pa], pop[pb]), pop[pa])
            kids = _mutate(rg, lib, kids)
            imm = max(1, k_ // 10)                               # newcomers keep the search wide
            kids[-imm:] = _random(rg, lib, imm)
            kids = _uniq(kids)
            kj = score(kids)
            pop, pj = _niche(lib, np.vstack([pop, kids]), np.concatenate([pj, kj]), pop_n)
            stale = 0 if pj[0] > best + 1e-6 else stale + 1
            best = max(best, float(pj[0]))
            gens.append(round(float(pj[0]), 4))
            say(f"Round {rnd + 1} of {R} — mutating, generation {len(gens)}, {B.tested:,} tested")
        journey.append({"step": "mutation", "round": rnd + 1, "tested": B.tested, "best": round(best, 4), "generations": len(gens) - g0})
        # the round's best of different concepts, optimized one setting at a time
        cand, cj = _niche(lib, pop, pj, 6, share=0.2)
        opt_g, opt_j = [], []
        for g, gj in zip(cand, cj):
            g, gj = g.copy(), float(gj)
            for _ in range(4):
                nb = _neighbours(lib, g)
                if not len(nb):
                    break
                nj = score(nb)
                j = int(np.argmax(nj))
                if nj[j] <= gj + 1e-9:
                    break
                g, gj = nb[j].copy(), float(nj[j])
            opt_g.append(g)
            opt_j.append(gj)
        say(f"Round {rnd + 1} of {R} — optimized its best, {B.tested:,} tested")
        elite, ej = _niche(lib, np.vstack([elite, np.array(opt_g), pop[:40]]), np.concatenate([ej, opt_j, pj[:40]]), 120, share=0.1)
        pop, pj = _niche(lib, np.vstack([pop, np.array(opt_g)]), np.concatenate([pj, opt_j]), pop_n)
        best = max(best, float(np.max(opt_j)))
        journey.append({"step": "optimize", "round": rnd + 1, "tested": B.tested, "best": round(best, 4)})
    pop, pj = _niche(lib, np.vstack([elite, pop]), np.concatenate([ej, pj]), pop_n)

    # 3 · the final optimize — the best 400 (of many concepts) on 8 × more made-up years, then the best 5 one setting at a time while it helps
    say("Optimizing the best on 8 × more made-up years")
    FSB = B.fixed("B", NB)
    top = pop[:400]
    JB = score(top, "B", NB, FSB)
    o = np.argsort(-JB, kind="stable")
    top, JB = top[o], JB[o]
    better = []
    for i in range(min(5, len(top))):
        g, gj = top[i].copy(), float(JB[i])
        for _ in range(6):
            nb = _neighbours(lib, g)
            if not len(nb):
                break
            nj = score(nb, "B", NB, FSB)
            j = int(np.argmax(nj))
            if nj[j] <= gj + 1e-9:
                break
            g, gj = nb[j].copy(), float(nj[j])
            say(f"Optimizing the best ones — {B.tested:,} tested")
        better.append((gj, g))
    allg = np.vstack([np.array([g for _, g in better]), top]) if better else top
    allj = np.concatenate([[j for j, _ in better], JB]) if better else JB
    o = np.argsort(-allj, kind="stable")
    top = _uniq(allg[o])
    journey.append({"step": "optimize", "round": "final", "tested": B.tested, "best": round(float(allj[o][0]), 4)})

    # 4 · the proof — the finalists on the general engine
    say("The proof: the whole history, the days the search never saw, 4 periods and 1,000 made-up years")
    mon = _months(days)
    fixed = fixed_row(B, days, mon)
    rows, seen = [], set()
    key_, per, cands = _concept(lib, top), {}, []                 # the finalists: at most 3 of one concept (compound × de-compound family)
    for g, k in zip(top, key_):
        if per.get(k, 0) < 3:
            per[k] = per.get(k, 0) + 1
            cands.append(g)
        if len(cands) >= 60:
            break
    if seeded is not None:                                       # the saved strategy itself, for the comparison
        cands.append(None)
    for g in cands:
        if len(rows) == 10 and g is not None:
            continue
        S = strategy_of(lib, g, "x") if g is not None else {**seeded}
        row = C.run_custom(B.P, B.lots1, days, mon, C0, L, B.cap, K, S, threads=threads)
        sig = (row["hist"]["end"], row["hist"]["dd"], row["boot"]["end_p5"], row["boot"]["end_med"])
        if sig in seen and g is not None:
            continue
        seen.add(sig)
        row["unseen"] = unseen(B, S, days)
        row["periods"] = periods(B, S, days)
        row["proof"] = proof(row, fixed)
        row["aim_value"] = round(_aim_value(row, aim, C0, fixed), 4)
        row["fade"] = fade(B, S, days)
        if g is None:
            row["is_saved"] = True
        rows.append(row)
    saved_row = next((r for r in rows if r.get("is_saved")), None)
    rows = [r for r in rows if not r.get("is_saved")]
    rows.sort(key=lambda r: (not (r["safe"] and r["proof"]["passed"] >= r["proof"]["of"] - 1), not r["safe"], -r["aim_value"]))
    for k_, r in enumerate(rows):
        r["name"] = f"Research #{k_ + 1}"
        r["strategy"]["name"] = r["name"]
        r["key"] = f"r{k_ + 1}"
    for r in rows[5:]:
        r.pop("curve", None)
        r.pop("months", None)
    best_mode = None
    if modes:
        sm = [m for m in modes if m.get("key") in C.MODES and m.get("safe") and m.get("hist") and (m.get("start_f") or 0) > 0]
        if sm:
            best_mode = max(sm, key=lambda m: _aim_value(m, aim, C0, fixed))
    top_ = rows[0] if rows else None
    beats = bool(top_ and best_mode and top_["safe"] and top_["aim_value"] > _aim_value(best_mode, aim, C0, fixed))
    if not top_ or not top_["safe"]:
        verdict = "No strategy found that is safe — keep the size fixed or use the Safe mode."
    else:
        pr = top_["proof"]
        verdict = (f"{top_['name']} passes {pr['passed']} of {pr['of']} proofs against no compounding"
                   + (f" — worst fall {top_['hist']['dd_pct']} % vs {fixed['hist']['dd_pct']} %, Kelly {top_['hist']['kelly']} vs {fixed['hist']['kelly']}"
                      if aim == "safest" else "")
                   + (f"; it beats the best mode ({best_mode['name']}) on “{AIMS[aim]}”." if beats else
                      f"; the {best_mode['name']} mode is as good or better on “{AIMS[aim]}”." if best_mode else "."))
        if saved_row is not None:
            verdict += (f" Better than your “{saved_row['strategy']['name']}” ({saved_row['proof']['passed']} of {saved_row['proof']['of']} proofs)."
                        if top_["aim_value"] > saved_row["aim_value"] else f" Your “{saved_row['strategy']['name']}” is as good — keep it.")
    if saved_row is not None:
        saved_row["key"] = "saved"
        for k_ in ("curve", "months"):
            saved_row.pop(k_, None)
    return {"v": 4, "aim": aim, "aim_name": AIMS[aim], "budget": budget, "tested": B.tested, "seconds": round(time.time() - t0, 1), "engine": "rust",
            "library": {"up": lib.nup, "down": lib.K - lib.nup, "families": len({f for f, _, _ in lib.items})}, "train_to": days[B.n_tr - 1],
            "unseen_from": days[B.n_tr] if B.n_tr < len(days) else None, "journey": journey, "gens": gens[-200:], "rows": rows, "fixed": fixed,
            "saved": saved_row, "seeded": seeded["name"] if seeded else None, "seed_j": seed_j, "best_mode": best_mode["key"] if best_mode else None,
            "beats_mode": beats, "verdict": verdict, "C0": C0, "L": L, "U": round(B.U, 0), "fmax": round(B.fmax, 2), "lots1": [float(x) for x in B.lots1]}


def _signal_only(o):
    """an operand that reads only the curve, numbers and indicators (no values of the account itself) — it can join the library"""
    if o[0] == "bin":
        return _signal_only(o[2]) and _signal_only(o[3])
    return o[0] in ("num", "ind") or (o[0] == "base" and o[1] in ("curve", "equity"))


def _to_curve(x):
    """an account-source operand read on the P&L curve (the account → the curve)"""
    if isinstance(x, dict):
        a, op, b = x["math"]
        return {"math": [_to_curve(a), op, _to_curve(b)]}
    return "curve" if x == "equity" else x


def _months(days):
    ym = [int(d[:4]) * 12 + int(d[5:7]) for d in days]
    return np.array([m - ym[0] for m in ym], int)


def _aim_value(row, aim, C0, fixed):
    b, h = row["boot"], row["hist"]
    if aim == "grow":
        return b["end_med"] / C0
    if aim == "steady":
        return (b["end_med"] - C0) / C0 / max(b["dd95"], 0.5) * 10
    if aim == "safest":
        return (fixed["hist"]["dd_pct"] - h["dd_pct"]) + (fixed["boot"]["dd95"] - b["dd95"]) + 10 * (h.get("kelly", 0) - fixed["hist"].get("kelly", 0)) \
            - (100 if h["end"] < fixed["hist"]["end"] else 0)
    return b["end_p5"] / C0


def fixed_row(B, days, mon):
    """no compounding on the whole history and on the same 1,000 + 1,000 made-up years, in the numbers of a compound row"""
    lots = C.lots_at(B.lots1, np.array([1.0]), B.cap)[0]
    v = B.P @ lots
    eq = B.C0 + np.cumsum(v)
    h = C._hist_stats(days, mon, v, eq, np.ones(len(v)), B.C0)
    res = {}
    for name, sd, rough in (("n", 7, 1.0), ("r", 8, 1.5)):
        ix = C.boot_ix(B.D, seed=sd)
        Pd = B.P if rough == 1.0 else np.where(B.P < 0, B.P * rough, B.P)
        E = B.C0 + np.cumsum(Pd[ix] @ lots, axis=1)
        Hh = np.maximum.accumulate(np.maximum(E, B.C0), axis=1)
        res[name] = {"end": E[:, -1], "low": np.minimum(B.C0, E.min(axis=1)), "hit": E.min(axis=1) <= B.C0 - B.L, "dd": ((Hh - E) / Hh).max(axis=1)}
    th = max(1, math.ceil(len(days) / 300))
    return {"hist": h, "boot": C.boot_stats(res["n"], res["r"], B.C0),
            "curve": [[days[i], round(float(eq[i]), 0), 1.0] for i in range(0, len(days), th)] + [[days[-1], round(float(eq[-1]), 0), 1.0]]}


def _window(B, S, lo, hi):
    """the strategy and no compounding on the real days lo … hi − 1, each from the starting money → (profit, worst fall %, Kelly) each + floor hit"""
    r = C.evaluate([S], [B.prm_of(S)], B.P, B.lots1, B.cap, np.arange(lo, hi)[None, :], curve=True, threads=B.threads)[0]
    pnl, _, eqs = r["curve"]
    lots = C.lots_at(B.lots1, np.array([1.0]), B.cap)[0]
    fx = B.P[lo:hi] @ lots

    def stats(v, e):
        prev = np.concatenate([[B.C0], e[:-1]])
        top = np.maximum.accumulate(np.maximum(e, B.C0))
        return round(float(e[-1] - B.C0), 0), round(100 * float(((top - e) / top).max()), 2), round(C.kelly_days(v, prev), 2)
    return stats(pnl, eqs), stats(fx, B.C0 + np.cumsum(fx)), bool(r["hit"][0])


def unseen(B, S, days):
    """the last 30 % of the real days (the search never saw them), from the starting money, against no compounding there"""
    if B.n_tr >= B.D - 5:
        return {"days": 0, "holds": False}
    (p, dd, k), (fp, fdd, fk), hit = _window(B, S, B.n_tr, B.D)
    return {"days": int(B.D - B.n_tr), "from": days[B.n_tr], "profit": p, "dd_pct": dd, "kelly": k, "fixed_profit": fp, "fixed_dd_pct": fdd,
            "fixed_kelly": fk, "floor_hit": hit, "holds": bool(not hit and p >= fp and dd <= fdd + 1e-9)}


def periods(B, S, days, n=4):
    """the whole history in n equal periods, each from the starting money: compounding against no compounding"""
    out = []
    cut = np.linspace(0, B.D, n + 1).astype(int)
    for a, b in zip(cut[:-1], cut[1:]):
        if b - a < 10:
            continue
        (p, dd, k), (fp, fdd, fk), hit = _window(B, S, a, b)
        out.append({"from": days[a], "to": days[b - 1], "profit": p, "dd_pct": dd, "kelly": k, "fixed_profit": fp, "fixed_dd_pct": fdd, "fixed_kelly": fk,
                    "better": bool(not hit and dd <= fdd + 1e-9 and k >= fk - 1e-9)})
    return out


def fade(B, S, days, part=0.2):
    """is the compounding fading (owner: "compounding can also fade off — I need that monitor")? On the last 20 % of the real days, from the
    starting money: does compounding still beat no compounding (less fall, Kelly not lower) as it did on the days before?"""
    lo = int(B.D * (1 - part))
    if B.D - lo < 20:
        return {"days": 0, "faded": False}
    (p, dd, k), (fp, fdd, fk), hit = _window(B, S, lo, B.D)
    (p0, dd0, k0), (fp0, fdd0, fk0), _ = _window(B, S, 0, lo)
    edge_then = (k0 - fk0) / max(abs(fk0), 0.01)
    edge_now = (k - fk) / max(abs(fk), 0.01)
    # faded = it hit the floor, or it helped before (a higher Kelly than no compounding) and now it hurts (a lower Kelly AND a deeper fall)
    faded = bool(hit or (edge_then > 0 and edge_now < 0 and dd > fdd + 1e-9))
    return {"days": int(B.D - lo), "from": days[lo], "profit": p, "fixed_profit": fp, "dd_pct": dd, "fixed_dd_pct": fdd, "kelly": k, "fixed_kelly": fk,
            "edge_then": round(edge_then * 100, 1), "edge_now": round(edge_now * 100, 1), "faded": faded}


def proof(row, fixed):
    """the historical proof against no compounding, as ✓ / ✗ lines"""
    h, b, fh, fb = row["hist"], row["boot"], fixed["hist"], fixed["boot"]
    u, ps = row.get("unseen") or {}, row.get("periods") or []
    lines = [
        ("No deeper fall on the real history", h["dd_pct"] <= fh["dd_pct"] + 1e-9, f"{h['dd_pct']} % vs {fh['dd_pct']} %"),
        ("A Kelly at least as high on the real history", h.get("kelly", 0) >= fh.get("kelly", 0) - 1e-9, f"{h.get('kelly')} vs {fh.get('kelly')}"),
        ("Ends higher on the real history", h["end"] >= fh["end"], f"₹{h['end']:,.0f} vs ₹{fh['end']:,.0f}"),
        ("Held on the days the search never saw", bool(u.get("holds")),
         f"₹{u.get('profit', 0):,.0f} vs ₹{u.get('fixed_profit', 0):,.0f} · fall {u.get('dd_pct')} % vs {u.get('fixed_dd_pct')} %" if u.get("days") else "too few days"),
        ("Better in most of 4 periods (no deeper fall, Kelly not lower)", sum(p["better"] for p in ps) >= max(1, math.ceil(0.75 * len(ps))),
         f"{sum(p['better'] for p in ps)} of {len(ps)}"),
        ("A bad year's fall no deeper than without compounding (1,000 made-up years)", b["dd95"] <= fb["dd95"] + 1e-9, f"{b['dd95']} % vs {fb['dd95']} %"),
        ("Safe by the rule in 1,000 made-up years and a rougher market", bool(row["safe"]),
         f"{b['p_loss']} % ended under the start · floor {b['p_floor']} % · rougher {b['rough_p_floor']} %"),
    ]
    return {"lines": [{"text": t, "ok": bool(ok), "say": s} for t, ok, s in lines], "passed": int(sum(ok for _, ok, _ in lines)), "of": len(lines)}


def assess(P, lots1, cap, K, C0, L, S, days, row, threads=1, own1=None):
    """your own compound strategy put through the same proof as the research's picks (the analysis and the builder's Test): the whole history and
    the made-up years against no compounding, the last 30 % of the real days, 4 periods, and whether its edge is fading lately"""
    B = Bench(P, lots1, cap, K, C0, L, 7, threads, None)
    B.own1 = own1                                                  # your money per lot (owner 2026-12-22) — the same 1× money as its test
    S = C.check_strategy(S)
    fixed = fixed_row(B, days, _months(days))
    row["unseen"] = unseen(B, S, days)
    row["periods"] = periods(B, S, days)
    row["proof"] = proof(row, fixed)
    row["fade"] = fade(B, S, days)
    row["fixed_ref"] = {"dd_pct": fixed["hist"]["dd_pct"], "kelly": fixed["hist"]["kelly"], "end": fixed["hist"]["end"], "dd95": fixed["boot"]["dd95"]}
    return row
