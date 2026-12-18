"""The compound RESEARCH (owner 2026-12-18: "it must use the deep research, mutation and optimization for the compound itself — reuse the same Rust
engines … if I change the P&L, ask for the re-run, but store the previous research against the portfolio").

It looks for the compound strategy (engine/pfcomp.py — rules on the account's own curve decide the steps; the protected floor, the cushion cap,
the money and the size cap always on) that serves the aim best, on the book of the last analysis (the goal's lots = 1×, each quant's own lot):

  1 research   — random strategies from the building blocks below (1 – 3 conditions to step up, 0 – 2 to step down, any close-price indicator
                 of the catalogue, the step sizes, the floor)
  2 mutation   — a genetic search: the best breed (each side's conditions mixed), every child mutated (an indicator, a length, a level, a
                 condition added / dropped, a step size …), the best always kept
  3 optimize   — the best few tuned number by number (each setting one step either way while it helps)
  4 the check  — the finalists on the whole history (1,000 made-up years + a 1.5× rougher market, like every mode) and on the LAST 30 % of the
                 real days, which the search never saw (it chose on made-up years cut from the first 70 % only)

Every strategy of a step is tested in one batch on the Rust core (comp.rs lc_comp; the Python reference when it is missing — the same numbers),
all on the same made-up years (common random numbers, seeded by the book's fingerprint: the same book gives the same research).

The aims (the return OF the investment first, the owner's rule): protect = the best year-end in a bad year (5th percentile), grow = the best
typical year-end (median), steady = the most growth per % of a bad year's fall. Only strategies safe by the modes' rule count (≤ 2 % of the
made-up years end under the start, ≤ 1 % touch the floor, ≤ 5 % in the rougher market)."""
import math
import time

import numpy as np

from . import pfcomp as C

AIMS = {"protect": "Protect my money first", "grow": "Grow the most", "steady": "Steadiest growth"}
BUDGETS = {"quick": 1200, "deep": 5000, "deepest": 20000}
TRAIN = 0.7                                                        # the search sees only the first 70 % of the real days
NP = 300                                                           # made-up years per test during the search (1,000 at the check)
MA = ["sma", "ema", "wma", "hma", "dema", "tema"]
LS = [5, 10, 15, 20, 30, 40, 50, 75, 100]
MACD = ["12:26:9", "8:21:5", "5:35:5", "19:39:9"]

# the building blocks: name → (the settings and their values, the condition it makes)
UP = {
    "eq_ma": ({"k": MA, "n": LS}, lambda p: ("equity", ">", f"{p['k']}:{p['n']}")),
    "ma_ma": ({"k": MA, "n": LS[:6], "m": LS[2:]}, lambda p: (f"{p['k']}:{min(p['n'], p['m'] - 1)}", ">", f"{p['k']}:{p['m']}")),
    "rsi": ({"n": [7, 10, 14, 21, 30], "x": [50, 52, 55, 58, 60, 65, 70]}, lambda p: (f"rsi:{p['n']}", ">", p["x"])),
    "srsi": ({"n": [10, 14, 21], "x": [50, 60, 70, 80]}, lambda p: (f"stochrsi:{p['n']}", ">", p["x"])),
    "cmo": ({"n": [9, 14, 20], "x": [0, 10, 20, 30, 40]}, lambda p: (f"cmo:{p['n']}", ">", p["x"])),
    "roc": ({"n": [5, 10, 20, 40, 60], "x": [0, 0.5, 1, 2, 3, 5]}, lambda p: (f"roc:{p['n']}", ">", p["x"])),
    "mom": ({"n": [5, 10, 20, 40]}, lambda p: (f"mom:{p['n']}", ">", 0)),
    "trix": ({"n": [9, 15, 20, 30]}, lambda p: (f"trix:{p['n']}", ">", 0)),
    "z": ({"n": [10, 20, 40], "x": [0, 0.5, 1, 1.5]}, lambda p: (f"zscore:{p['n']}", ">", p["x"])),
    "macd": ({"c": MACD, "o": ["hist", "line"]}, lambda p: (f"macd:{p['c']}@hist", ">", 0) if p["o"] == "hist" else (f"macd:{p['c']}@line", ">", f"macd:{p['c']}@signal")),
    "ppo": ({"c": MACD}, lambda p: (f"ppo:{p['c']}@hist", ">", 0)),
    "bbp": ({"n": [10, 20, 40], "k": [1.5, 2, 2.5], "x": [50, 60, 70, 80, 90]}, lambda p: (f"bb:{p['n']}:{p['k']}@pctb", ">", p["x"])),
    "brk": ({"n": [10, 20, 40, 60]}, lambda p: ("equity", ">=", f"hh:{p['n']}")),
    "nh": ({}, lambda p: ("new_high", ">=", 1)),
    "earn": ({"x": [1, 2, 3, 5, 8, 12]}, lambda p: ("since_step", ">=", p["x"])),
    "shallow": ({"x": [5, 10, 15, 20]}, lambda p: ("fall", "<=", p["x"])),
    "adx": ({"n": [10, 14, 20], "x": [20, 25, 30]}, lambda p: (f"adx:{p['n']}", ">", p["x"])),
}
DOWN = {
    "eq_ma": ({"k": MA, "n": LS}, lambda p: ("equity", "<", f"{p['k']}:{p['n']}")),
    "ma_ma": ({"k": MA, "n": LS[:6], "m": LS[2:]}, lambda p: (f"{p['k']}:{min(p['n'], p['m'] - 1)}", "<", f"{p['k']}:{p['m']}")),
    "rsi": ({"n": [7, 10, 14, 21, 30], "x": [30, 35, 40, 45, 50]}, lambda p: (f"rsi:{p['n']}", "<", p["x"])),
    "srsi": ({"n": [10, 14, 21], "x": [10, 20, 30, 40]}, lambda p: (f"stochrsi:{p['n']}", "<", p["x"])),
    "cmo": ({"n": [9, 14, 20], "x": [-40, -30, -20, -10, 0]}, lambda p: (f"cmo:{p['n']}", "<", p["x"])),
    "roc": ({"n": [5, 10, 20, 40, 60], "x": [-5, -3, -2, -1, 0]}, lambda p: (f"roc:{p['n']}", "<", p["x"])),
    "mom": ({"n": [5, 10, 20, 40]}, lambda p: (f"mom:{p['n']}", "<", 0)),
    "trix": ({"n": [9, 15, 20, 30]}, lambda p: (f"trix:{p['n']}", "<", 0)),
    "z": ({"n": [10, 20, 40], "x": [0, 0.5, 1, 1.5, 2]}, lambda p: (f"zscore:{p['n']}", "<", -p["x"])),
    "macd": ({"c": MACD, "o": ["hist", "line"]}, lambda p: (f"macd:{p['c']}@hist", "<", 0) if p["o"] == "hist" else (f"macd:{p['c']}@line", "<", f"macd:{p['c']}@signal")),
    "ppo": ({"c": MACD}, lambda p: (f"ppo:{p['c']}@hist", "<", 0)),
    "bbp": ({"n": [10, 20, 40], "k": [1.5, 2, 2.5], "x": [10, 20, 30, 40, 50]}, lambda p: (f"bb:{p['n']}:{p['k']}@pctb", "<", p["x"])),
    "bbm": ({"n": [10, 20, 40], "k": [1.5, 2, 2.5]}, lambda p: ("equity", "<", f"bb:{p['n']}:{p['k']}@middle")),
    "brkd": ({"n": [10, 20, 40, 60]}, lambda p: ("equity", "<=", f"ll:{p['n']}")),
    "fall": ({"x": [10, 15, 20, 25, 30, 40, 50, 60]}, lambda p: ("fall", ">=", p["x"])),
    "adx": ({"n": [10, 14, 20], "x": [15, 20]}, lambda p: (f"adx:{p['n']}", "<", p["x"])),
}
STEPS = {"up_by": [0.25, 0.5, 0.75], "down_by": [0.25, 0.5, 1.0], "every": [1, 2, 3, 5, 10, 15, 20], "min": [0.25, 0.5, 0.75, 1.0],
         "max": [1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0], "protect": ["safe", "balanced", "aggressive"]}


# ── a strategy as genes: {"up": [(block, settings)], "down": [...], "s": {step settings}} ──
def _rand_gene(rg, side):
    T = UP if side == "up" else DOWN
    b = list(T)[int(rg.integers(len(T)))]
    return (b, {k: v[int(rg.integers(len(v)))] for k, v in T[b][0].items()})


def _rand(rg, fmax):
    g = {"up": [_rand_gene(rg, "up") for _ in range(int(rg.integers(1, 4)))],
         "down": [_rand_gene(rg, "down") for _ in range(int(rg.integers(0, 3)))],
         "s": {k: v[int(rg.integers(len(v)))] for k, v in STEPS.items()}}
    return _fit(g, fmax)


def _fit(g, fmax):
    s = g["s"]
    s["max"] = min(s["max"], max(0.5, math.floor(fmax / C.STEP) * C.STEP))
    if s["min"] > s["max"]:
        s["min"] = min(STEPS["min"][0], s["max"])
    seen, up = set(), []
    for x in g["up"]:                                            # one of each block a side
        if x[0] not in seen:
            seen.add(x[0])
            up.append(x)
    g["up"] = up[:3] or [("nh", {})]
    seen, dn = set(), []
    for x in g["down"]:
        if x[0] not in seen:
            seen.add(x[0])
            dn.append(x)
    g["down"] = dn[:3]
    return g


def strategy_of(g, name="Researched"):
    S = {"name": name, "up": [], "down": [], **{k: g["s"][k] for k in STEPS}}
    for side, T in (("up", UP), ("down", DOWN)):
        for b, p in g[side]:
            l_, op, r_ = T[b][1](p)
            S[side].append({"left": l_, "op": op, "right": r_})
    return C.check_strategy(S)


def _key(g):
    return repr((sorted((b, tuple(sorted(p.items()))) for b, p in g["up"]), sorted((b, tuple(sorted(p.items()))) for b, p in g["down"]),
                 tuple(sorted(g["s"].items()))))


def _mutate(rg, g, fmax):
    g = {"up": list(g["up"]), "down": list(g["down"]), "s": dict(g["s"])}
    for _ in range(int(rg.integers(1, 3))):
        r = rg.random()
        side = "up" if rg.random() < 0.6 or not g["down"] else "down"
        T = UP if side == "up" else DOWN
        if r < 0.4 and g[side]:                                  # one setting of one block, one step either way (or anywhere)
            i = int(rg.integers(len(g[side])))
            b, p = g[side][i]
            if T[b][0]:
                k = list(T[b][0])[int(rg.integers(len(T[b][0])))]
                vals = T[b][0][k]
                j = vals.index(p[k]) if p[k] in vals else 0
                j = int(np.clip(j + (rg.choice([-1, 1]) if rg.random() < 0.8 else rg.integers(-len(vals), len(vals))), 0, len(vals) - 1))
                g[side][i] = (b, {**p, k: vals[j]})
        elif r < 0.55 and g[side]:                               # another block in its place
            g[side][int(rg.integers(len(g[side])))] = _rand_gene(rg, side)
        elif r < 0.68:                                           # a condition more
            g[side].append(_rand_gene(rg, side))
        elif r < 0.78 and len(g[side]) > (1 if side == "up" else 0):   # a condition less
            g[side].pop(int(rg.integers(len(g[side]))))
        else:                                                    # a step setting
            k = list(STEPS)[int(rg.integers(len(STEPS)))]
            vals = STEPS[k]
            j = vals.index(g["s"][k]) if g["s"][k] in vals else 0
            g["s"][k] = vals[int(np.clip(j + rg.choice([-1, 1]), 0, len(vals) - 1))]
    return _fit(g, fmax)


def _cross(rg, a, b, fmax):
    g = {"up": [x for x in a["up"] + b["up"] if rg.random() < 0.5], "down": [x for x in a["down"] + b["down"] if rg.random() < 0.5],
         "s": {k: (a if rg.random() < 0.5 else b)["s"][k] for k in STEPS}}
    if not g["up"]:
        g["up"] = [a["up"][0]]
    return _fit(g, fmax)


def _neighbours(g, fmax):
    """every strategy one setting away (the optimizer's step)"""
    out = []
    for side, T in (("up", UP), ("down", DOWN)):
        for i, (b, p) in enumerate(g[side]):
            for k, vals in T[b][0].items():
                j = vals.index(p[k]) if p[k] in vals else 0
                for d in (-1, 1):
                    if 0 <= j + d < len(vals):
                        h = {"up": list(g["up"]), "down": list(g["down"]), "s": dict(g["s"])}
                        h[side][i] = (b, {**p, k: vals[j + d]})
                        out.append(_fit(h, fmax))
    for k, vals in STEPS.items():
        j = vals.index(g["s"][k]) if g["s"][k] in vals else 0
        for d in (-1, 1):
            if 0 <= j + d < len(vals):
                h = {"up": list(g["up"]), "down": list(g["down"]), "s": {**g["s"], k: vals[j + d]}}
                out.append(_fit(h, fmax))
    return out


def value(b, aim, C0):
    """the aim's number (higher is better) from the made-up years' numbers"""
    if aim == "grow":
        return b["end_med"] / C0
    if aim == "steady":
        return (b["end_med"] - C0) / C0 / max(b["dd95"], 0.5) * 10
    return b["end_p5"] / C0


class Stop(Exception):
    """the person stopped the research"""


class Bench:
    """the book and the made-up years the research tests on"""
    def __init__(self, P, lots1, cap, K, C0, L, seed, threads):
        self.P, self.lots1, self.C0, self.L, self.threads = np.ascontiguousarray(P, float), np.asarray(lots1, float), float(C0), float(L), threads
        self.cap = np.asarray(cap if cap is not None else np.full(len(lots1), 1e15), float)
        self.D = len(P)
        self.n_tr = max(C.BLOCK + 1, int(self.D * TRAIN))
        self.U, self.fmax, self.money1 = C.setup(self.P, self.lots1, C0, L, K)
        self.ix1 = C.boot_ix(self.D, n=NP, seed=seed, hi=self.n_tr)
        self.ix2 = C.boot_ix(self.D, n=NP, seed=seed + 1, hi=self.n_tr)
        self.ixh = np.arange(self.n_tr)[None, :]
        self.tested = 0
        self.cache = {}

    def prm(self, S):
        return C.custom_params(S, self.C0, self.L, self.U, self.fmax, self.money1, self.lots1)

    def score(self, gs, aim):
        """J for each gene set (cached by its key): the aim's number when safe on the first 70 %, else below every safe one"""
        new = [g for g in gs if _key(g) not in self.cache]
        if new:
            Ss = [strategy_of(g) for g in new]
            prms = [self.prm(S) for S in Ss]
            r1 = C.evaluate(Ss, prms, self.P, self.lots1, self.cap, self.ix1, threads=self.threads)
            r2 = C.evaluate(Ss, prms, self.P, self.lots1, self.cap, self.ix2, rough=1.5, threads=self.threads)
            rh = C.evaluate(Ss, prms, self.P, self.lots1, self.cap, self.ixh, threads=self.threads)
            for g, a, b, h in zip(new, r1, r2, rh):
                st = C.boot_stats(a, b, self.C0)
                safe = C.is_safe(st) and not bool(h["hit"][0])
                v = value(st, aim, self.C0)
                bad = max(0, st["p_loss"] - 2) + max(0, st["p_floor"] - 1) + max(0, st["rough_p_floor"] - 5) + (10 if h["hit"][0] else 0)
                self.cache[_key(g)] = (v if safe else -100 - bad + 0.01 * v, st, safe)
            self.tested += len(new)
        return [self.cache[_key(g)][0] for g in gs]


def research(P, lots1, days, C0, L, cap, K, aim="protect", budget=BUDGETS["quick"], threads=1, progress=None, seed=7, modes=None):
    """the whole research → the report (see the module's docstring). progress(fraction, text) → False stops it."""
    t0 = time.time()
    aim = aim if aim in AIMS else "protect"
    budget = int(max(200, min(budget, 200_000)))
    B = Bench(P, lots1, cap, K, C0, L, seed, threads)
    rg = np.random.default_rng(seed)
    journey, gens = [], []

    def say(text):
        if progress and progress(min(0.99, B.tested / budget), text) is False:
            raise Stop()

    # 1 · research: a wide random look over the building blocks
    n1 = max(64, int(budget * 0.3))
    pop = []
    while len(pop) < n1:
        pop.append(_rand(rg, B.fmax))
    for i in range(0, len(pop), 256):
        B.score(pop[i:i + 256], aim)
        say(f"Researching — {B.tested:,} strategies tested")
    pop.sort(key=lambda g: -B.cache[_key(g)][0])
    journey.append({"step": "research", "tested": B.tested, "best": round(B.cache[_key(pop[0])][0], 4)})

    # 2 · mutation: a genetic search (elitism, tournament, crossover, mutation)
    P_SIZE, ELITE = 48, 8
    pop = _diverse(pop, P_SIZE)
    stale, best = 0, B.cache[_key(pop[0])][0]
    while B.tested < budget * 0.85 and stale < 12:
        J = {(_key(g)): B.cache[_key(g)][0] for g in pop}

        def pick():
            c = [pop[int(rg.integers(len(pop)))] for _ in range(3)]
            return max(c, key=lambda g: J[_key(g)])
        kids = []
        tries = 0
        while len(kids) < P_SIZE and tries < P_SIZE * 20:
            tries += 1
            k = _mutate(rg, _cross(rg, pick(), pick(), B.fmax) if rg.random() < 0.7 else pick(), B.fmax)
            if _key(k) not in B.cache and _key(k) not in {_key(x) for x in kids}:
                kids.append(k)
        if not kids:
            break
        B.score(kids, aim)
        pop = _diverse(sorted(pop[:ELITE] + kids + pop[ELITE:], key=lambda g: -B.cache[_key(g)][0]), P_SIZE)
        nb = B.cache[_key(pop[0])][0]
        stale = 0 if nb > best + 1e-6 else stale + 1
        best = max(best, nb)
        gens.append(round(nb, 4))
        say(f"Mutating — generation {len(gens)}, {B.tested:,} tested")
    journey.append({"step": "mutation", "tested": B.tested, "best": round(best, 4), "generations": len(gens)})

    # 3 · optimize: the best few, setting by setting, while it helps
    tops = _diverse(sorted(pop, key=lambda g: -B.cache[_key(g)][0]), 3)
    for i, g in enumerate(tops):
        while B.tested < budget:
            nb = _neighbours(g, B.fmax)
            J = B.score(nb, aim)
            j = int(np.argmax(J))
            if J[j] <= B.cache[_key(g)][0] + 1e-9:
                break
            g = nb[j]
            say(f"Optimizing the best ones — {B.tested:,} tested")
        tops[i] = g
    pool = sorted({_key(g): g for g in tops + pop}.values(), key=lambda g: -B.cache[_key(g)][0])
    journey.append({"step": "optimize", "tested": B.tested, "best": round(B.cache[_key(pool[0])][0], 4)})

    # 4 · the check: the finalists on the whole history and on the unseen last 30 %
    say("Checking the best on the whole history and the days the search never saw")
    fin = _diverse(pool, 40)
    mon = _months(days)
    rows, seen = [], set()
    for k_, g in enumerate(fin):                                 # ten that END differently (two rule sets that step the same way are one)
        if len(rows) == 10:
            break
        S = strategy_of(g, f"Research #{k_ + 1}")
        row = C.run_custom(B.P, B.lots1, days, mon, C0, L, B.cap, K, S, threads=threads)
        sig = (row["hist"]["end"], row["hist"]["dd"], row["boot"]["end_p5"], row["boot"]["end_med"])
        if sig in seen:
            continue
        seen.add(sig)
        row["unseen"] = unseen(B, S, days)
        row["train"] = {"J": round(B.cache[_key(g)][0], 4), "safe": B.cache[_key(g)][2], **{k: B.cache[_key(g)][1][k] for k in ("p_loss", "p_floor", "end_p5", "end_med", "dd95")}}
        row["aim_value"] = round(value(row["boot"], aim, C0), 4)
        rows.append(row)
    ok = [r for r in rows if r["safe"] and r["unseen"]["holds"]]
    rows.sort(key=lambda r: (not (r["safe"] and r["unseen"]["holds"]), not r["safe"], -r["aim_value"]))
    for k_, r in enumerate(rows):
        r["name"] = f"Research #{k_ + 1}"
        r["strategy"]["name"] = r["name"]
        r["key"] = f"r{k_ + 1}"
    best_mode = None
    if modes:
        safe_modes = [m for m in modes if m.get("key") in C.MODES and m.get("safe")]
        if safe_modes:
            best_mode = max(safe_modes, key=lambda m: value(m["boot"], aim, C0))
    top = rows[0] if rows else None
    beats = bool(top and best_mode and top["safe"] and top["aim_value"] > value(best_mode["boot"], aim, C0))
    th = max(1, math.ceil(len(days) / 300))
    for r in rows[5:]:
        r.pop("curve", None)
        r.pop("months", None)
    verdict = ("No strategy found that is safe — keep the size fixed or use the Safe mode." if not top or not top["safe"] else
               (f"{top['name']} is safe and held up on the days the search never saw" if top["unseen"]["holds"] else
                f"{top['name']} is safe on the whole history, but it did not beat a fixed size on the days the search never saw")
               + (f"; it beats the best mode ({best_mode['name']}) on “{AIMS[aim]}”." if beats else
                  f"; the {best_mode['name']} mode is as good or better on “{AIMS[aim]}” — keep it." if best_mode else "."))
    return {"aim": aim, "aim_name": AIMS[aim], "budget": budget, "tested": B.tested, "seconds": round(time.time() - t0, 1),
            "engine": "rust" if C._rust() is not None else "python", "train_to": days[B.n_tr - 1], "unseen_from": days[B.n_tr] if B.n_tr < len(days) else None,
            "journey": journey, "gens": gens, "rows": rows, "ok": len(ok), "best_mode": best_mode["key"] if best_mode else None, "beats_mode": beats,
            "verdict": verdict, "C0": C0, "L": L, "U": round(B.U, 0), "fmax": round(B.fmax, 2), "lots1": [float(x) for x in B.lots1], "th": th}


def _diverse(gs, n):
    """the best n with no two of the same blocks and steps (a crowd of near-copies teaches the search nothing)"""
    out, seen = [], set()
    for g in gs:
        sig = (tuple(sorted(b for b, _ in g["up"])), tuple(sorted(b for b, _ in g["down"])), g["s"]["protect"], g["s"]["max"])
        if sig in seen:
            continue
        seen.add(sig)
        out.append(g)
        if len(out) == n:
            break
    if len(out) < n:
        ks = {_key(g) for g in out}
        out += [g for g in gs if _key(g) not in ks][:n - len(out)]
    return out


def _months(days):
    ym = [int(d[:4]) * 12 + int(d[5:7]) for d in days]
    return np.array([m - ym[0] for m in ym], int)


def unseen(B, S, days):
    """the strategy on the last 30 % of the real days only, from the starting capital — against the same days at a fixed 1× (no compounding)"""
    lo_ = B.n_tr
    if lo_ >= B.D - 5:
        return {"days": 0, "holds": False}
    ix = np.arange(lo_, B.D)[None, :]
    r = C.evaluate([S], [B.prm(S)], B.P, B.lots1, B.cap, ix, curve=True, threads=B.threads)[0]
    pnl, fs, eqs = r["curve"]
    fixed_l = C.lots_at(B.lots1, np.array([1.0]), B.cap)[0]
    fixed = np.zeros(B.D - lo_)
    for q in range(len(B.lots1)):
        fixed = fixed + B.P[lo_:, q] * fixed_l[q]
    fx = B.C0 + np.cumsum(fixed)
    hi = np.maximum.accumulate(np.maximum(eqs, B.C0))
    return {"days": int(B.D - lo_), "from": days[lo_], "profit": round(float(eqs[-1] - B.C0), 0), "fixed_profit": round(float(fx[-1] - B.C0), 0),
            "dd": round(float((hi - eqs).max()), 0), "low": round(float(min(B.C0, eqs.min())), 0), "floor_hit": bool(r["hit"][0]),
            "holds": bool(not r["hit"][0] and eqs[-1] >= fx[-1])}
