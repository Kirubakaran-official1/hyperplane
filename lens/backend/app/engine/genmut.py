"""The genetic mutation optimizer — the third optimization (owner 2026-11-29: "the most powerful optimization … it can add, remove both the
indicators and conditions … search for some lakhs, then identify the best from the best by changing the other parameters … work combined
with AND / OR … create maths … 100 % freedom to do the random aggressive search to identify the bestest algo … works for stocks and
commodities, and later currency or crypto"; "use only above or below — crosses mostly don't work"; "search, stop, see the result, research,
not working — go back a step … multiple thousands of ways … capped to the budget I allocated"; "plan based on the budget — random run, and
stop in the middle once the budget closes").

What it may change (the owner's optimizer rules): the entry and exit conditions (add, remove, replace, AND / OR, above / below, levels),
the indicators they read (from the catalogue and the ready-made formulas, engine/formulas.py; their numbers and candle intervals), each
leg's stop loss, trailing X / Y and target. Never the strike, premium, expiry, lots, legs, re-entries, adjustments, the day's settings, the
market or the dates. The engine's trading rules are untouched (Quantman's) — every quant tried is an ordinary backtest on the Rust kernel.

The budget plans the search (each phase its share; it stops wherever the budget runs out):
    1 explore  ~60 %  islands of quants evolving apart (tournament, crossover, mutation that grows stronger while an island is stuck,
                       random newcomers, the best moving between islands) over a gene bank of indicators worked out once and shared by
                       every core
    2 refine   ~25 %  the most different best quants, each walked step by step: try neighbours → better: step there; not better: try other
                       neighbours, then go back a step and try another way; stuck: a bigger jump ("search, stop, see, research, go back")
    3 tune     ~15 %  the winner's numbers on the Rust sweep (the genetic optimization's final grid), then re-run as an ordinary backtest

Against luck (lakhs of random quants will include lucky ones): every choice is made on the ranked days only (the unseen days are never
used to choose — only the finalists are checked on them, as the genetic optimization does); the levels a condition may use come from the
ranked days' values; a fade inside the ranked days costs heavily; simpler quants win ties; the final report keeps PBO, walk-forward and
the plateau check."""
import copy
import gc
import hashlib
import json
import math
import multiprocessing as mp
import os
import re
import threading
import time

import numpy as np

from . import auto as A, formulas as FX, lines as LN, optimise as O, volsrc, years
from .indicators import CATALOGUE, DAILY, TIMEFRAMES, warmup_days
from .sim import Cancelled, Paused, Run
from .strategy import Invalid, normalize

MAX_ENTRY, MAX_EXIT, MAX_INDS = 8, 6, 48         # the most conditions in Entry when / Exit when, and items in the quant
WARM_MAX = 30                                      # a gene needs at most this many trading days of warm-up
SHARE = {"explore": 0.60, "refine": 0.25}         # the rest: the final tuning (and its feel)
TIME_SHARE = {"explore": 0.55, "refine": 0.25}     # of the time limit (the final grid + the report need the rest)
OPS = ("above", "below")                           # owner: only above / below


corr_exact = A.corr_exact                                          # (the finder's correlation, defined in auto.py — the same function)


# ── the genes: one value a condition can read (an indicator's output, or a ready-made formula) ──
def _raw_genes():
    """indicator outputs with a scale of their own (RSI 0–100, a direction ±1 …) — read as they are"""
    out = []
    for n in (7, 14, 21):
        for tf in (1, 5, 15):
            out.append((f"rsi{n}_{tf}", f"RSI {n} ({tf} min)", "rsi", {"period": n}, tf, "value", "Momentum"))
    for tf in (1, 5, 15):
        out += [(f"adx14_{tf}", f"ADX 14 ({tf} min)", "adx", {"di_length": 14, "adx_smoothing": 14}, tf, "adx", "Trend strength"),
                (f"cci20_{tf}", f"CCI 20 ({tf} min)", "cci", {"period": 20}, tf, "value", "Momentum"),
                (f"stk14_{tf}", f"Stochastic %K 14 3 ({tf} min)", "stochastic", {"k_period": 14, "k_smooth": 3, "d_period": 3}, tf, "k", "Momentum")]
    for tf in (5, 15):
        out += [(f"wr14_{tf}", f"Williams %R 14 ({tf} min)", "williams_r", {"period": 14}, tf, "value", "Momentum")]
    # owner 2026-12-05 ("Super Trend side · Direction (1 up, −1 down) is not in Quantman — Quantman has only the Super Trend value"): the trend
    # sides and the Aroon oscillator are no longer raw outputs here; they are built with a Math item from outputs Quantman has (side_genes:
    # close − the line, above 0 = the price above it — the same as "direction up"; Aroon up − down). Chandelier side is gone (no single line).
    out += [("cprwide", "Today's CPR is wide", "cpr", {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5}, 1, "wide", "Day type"),
            ("cprnarrow", "Today's CPR is narrow", "cpr", {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5}, 1, "narrow", "Day type")]
    return out


def side_genes():
    """the trend sides and the Aroon oscillator as Quantman builds them: a Math item over outputs Quantman has (FX formula dicts)"""
    out = []
    for per, mul in ((10, 3), (10, 2)):
        for tf in (1, 3, 5, 15):
            out.append(FX._f(f"stside{per}{mul}_{tf}", f"Close − Super Trend {per} {mul} ({tf} min)", "Trend side",
                             "Above 0 = the price above the Super Trend line (its up side).", "pts",
                             {"s": ("supertrend", {"period": per, "multiplier": mul}, tf), "c": FX.PRICE}, "c.close - s.value"))
    for tf in (1, 5):
        out.append(FX._f(f"psarside_{tf}", f"Close − Parabolic SAR ({tf} min)", "Trend side", "Above 0 = the price above the SAR (its up side).", "pts",
                         {"s": ("psar", {"start": 0.02, "increment": 0.02, "maximum": 0.2}, tf), "c": FX.PRICE}, "c.close - s.value"))
        out.append(FX._f(f"htside_{tf}", f"Close − Half Trend ({tf} min)", "Trend side", "Above 0 = the price above the Half Trend line.", "pts",
                         {"s": ("halftrend", {"amplitude": 2, "deviation": 2}, tf), "c": FX.PRICE}, "c.close - s.value"))
    for tf in (5, 15):
        out.append(FX._f(f"aroon14osc_{tf}", f"Aroon up − down 14 ({tf} min)", "Trend strength", "Aroon up less Aroon down (−100 … 100).", "osc",
                         {"a": ("aroon", {"period": 14}, tf)}, "a.up - a.down"))
    return out


def _wide_raw():
    """2026-12-22 (owner: "the mutation must try different things — all the indicators, different types of those settings, even the CPR"):
    the adjustment mutation's extra raw genes — the same indicators at more periods and intervals (1 · 3 · 5 · 15 · 30 · 60 min), only types
    Qubit fills by itself (the Stochastic here has %K smoothing 1, as Qubit's has none). None repeats a _raw_genes() one"""
    have = {k for k, *_ in _raw_genes()}
    out = []
    for n in (5, 7, 9, 14, 21, 28):
        for tf in (1, 3, 5, 15, 30, 60):
            out.append((f"rsi{n}_{tf}", f"RSI {n} ({tf} min)", "rsi", {"period": n}, tf, "value", "Momentum"))
    for tf in (1, 3, 5, 15, 30, 60):
        out += [(f"adx14_{tf}", f"ADX 14 ({tf} min)", "adx", {"di_length": 14, "adx_smoothing": 14}, tf, "adx", "Trend strength"),
                (f"cci20_{tf}", f"CCI 20 ({tf} min)", "cci", {"period": 20}, tf, "value", "Momentum"),
                (f"stk14s1_{tf}", f"Stochastic %K 14 ({tf} min)", "stochastic", {"k_period": 14, "k_smooth": 1, "d_period": 3}, tf, "k", "Momentum"),
                (f"wr14_{tf}", f"Williams %R 14 ({tf} min)", "williams_r", {"period": 14}, tf, "value", "Momentum")]
    for tf in (1, 5, 15):
        out += [(f"adx7_{tf}", f"ADX 7 ({tf} min)", "adx", {"di_length": 7, "adx_smoothing": 7}, tf, "adx", "Trend strength"),
                (f"cci14_{tf}", f"CCI 14 ({tf} min)", "cci", {"period": 14}, tf, "value", "Momentum"),
                (f"cci50_{tf}", f"CCI 50 ({tf} min)", "cci", {"period": 50}, tf, "value", "Momentum")]
    for n in (14, 25):
        for tf in (5, 15, 30):
            out.append((f"aroonosc{n}_{tf}", f"Aroon oscillator {n} ({tf} min)", "aroon", {"period": n}, tf, "oscillator", "Trend strength"))
    return [x for x in out if x[0] not in have]


def _wide_lib():
    """the adjustment mutation's extra Math genes (2026-12-22): the Super Trend side at more settings, the slow averages, the day's CPR by
    Fibonacci and Camarilla levels, R2 / S2 (Qubit has every CPR category) — built only from types Qubit fills by itself"""
    p, out = FX.PRICE, []
    for per, mul in ((7, 3), (14, 3), (10, 1.5)):
        for tf in (1, 3, 5, 15, 30):
            out.append(FX._f(f"stside{per}{str(mul).replace('.', '')}_{tf}w", f"Close − Super Trend {per} {mul} ({tf} min)", "Trend side",
                             "Above 0 = the price above the Super Trend line (its up side).", "pts",
                             {"s": ("supertrend", {"period": per, "multiplier": mul}, tf), "c": p}, "c.close - s.value"))
    for a, b in ((9, 21), (20, 50), (50, 200)):
        for tf in (1, 5, 15):
            out.append(FX._f(f"ema{a}_{b}_{tf}w", f"EMA {a} − EMA {b} % ({tf} min)", "Trend side", f"How far the EMA {a} is above the EMA {b}, in %.", "%",
                             {"a": ("ema", {"period": a}, tf), "b": ("ema", {"period": b}, tf)}, "( a.value - b.value ) / b.value * 100"))
    for n in (50, 200):
        for tf in (5, 15):
            out.append(FX._f(f"px_ema{n}_{tf}w", f"Price vs EMA {n} % ({tf} min)", "Trend side", f"The price against the EMA {n}, in %.", "%",
                             {"e": ("ema", {"period": n}, tf), "c": p}, "( c.close - e.value ) / e.value * 100"))
    for cat, lo, hi, nm in (("fibonacci", "s1", "r1", "Fibonacci S1 – R1"), ("fibonacci", "s2", "r2", "Fibonacci S2 – R2"),
                            ("camarilla", "s3", "r3", "Camarilla S3 – R3"), ("camarilla", "s4", "r4", "Camarilla S4 – R4")):
        cpr = ("cpr", {"basis": "day", "category": cat, "narrow": 0.2, "wide": 0.5})
        out.append(FX._f(f"cpr_{cat}_{lo}{hi}_pos", f"Position between {nm} (day)", "Bands & levels",
                         f"Where the price is between today's {nm} levels (0 = the lower, 1 = the upper).", "0-1",
                         {"r": cpr, "c": p}, f"( c.close - r.{lo} ) / ( r.{hi} - r.{lo} )"))
    for basis in ("day", "week"):
        cpr = ("cpr", {"basis": basis, "category": "classic", "narrow": 0.2, "wide": 0.5})
        out += [FX._f(f"to_r2_{basis}w", f"Room to R2 ({basis}) %", "Bands & levels", f"How far the {basis}'s R2 is above the price, in %.", "%",
                      {"r": cpr, "c": p}, "( r.r2 - c.close ) / c.close * 100"),
                FX._f(f"to_s2_{basis}w", f"Room to S2 ({basis}) %", "Bands & levels", f"How far the price is above the {basis}'s S2, in %.", "%",
                      {"r": cpr, "c": p}, "( c.close - r.s2 ) / c.close * 100")]
    return out


def _raw_tf(tf):
    """the raw outputs on one interval, at more settings (2026-12-25)"""
    nm = FX._tf_name(tf)
    out = [(f"rsi{n}_{tf}", f"RSI {n} ({nm})", "rsi", {"period": n}, tf, "value", "Momentum") for n in (5, 7, 9, 14, 21, 28)]
    out += [(f"adx{n}_{tf}", f"ADX {n} ({nm})", "adx", {"di_length": n, "adx_smoothing": n}, tf, "adx", "Trend strength") for n in (7, 14, 21)]
    out += [(f"cci{n}_{tf}", f"CCI {n} ({nm})", "cci", {"period": n}, tf, "value", "Momentum") for n in (14, 20, 50)]
    out += [(f"stk{n}_{tf}", f"Stochastic %K {n} 3 ({nm})", "stochastic", {"k_period": n, "k_smooth": 3, "d_period": 3}, tf, "k", "Momentum") for n in (5, 14, 21)]
    out += [(f"wr{n}_{tf}", f"Williams %R {n} ({nm})", "williams_r", {"period": n}, tf, "value", "Momentum") for n in (14, 28)]
    return out + [x for x in _raw_genes() if x[-1] == "Day type"]


def same_tf(genes, tf):
    """the genes whose indicators are all on interval tf (or have none — day-based, formulas), renumbered in order (Gene.i = its place)"""
    keep = [g for g in genes if all(int(x.get("tf") or tf) == tf or x.get("type") in DAILY or x.get("type") in ("math", "prev", "signal")
                                    for x in g.items)]
    for i, g in enumerate(keep):
        g.i = i
    return keep


class Gene:
    __slots__ = ("i", "key", "name", "group", "items", "operand", "levels", "nbytes", "warm", "vol", "unit", "sec")

    def __init__(self, i, key, name, group, items, operand, vol=False, unit=None, sec=False):
        self.i, self.key, self.name, self.group, self.items, self.operand, self.vol = i, key, name, group, items, operand, vol
        self.levels, self.nbytes, self.warm = None, 0, 0
        self.unit = unit                                   # what its numbers mean: osc / side (raw), else the formula's unit (%, ×, 0-1, pts)
        self.sec = sec                                     # it reads the second script (2026-12-16: within job["second"]["pct"] % of the conditions)


def _nice_level(x):
    """a level in round numbers: 2 significant figures (0.0123 → 0.012, 47.3 → 47, 1234 → 1200)"""
    if not math.isfinite(x) or x == 0:
        return 0.0
    e = math.floor(math.log10(abs(x))) - 1
    return round(round(x / 10 ** e) * 10 ** e, 10)


def levels_of(v):
    """a gene's levels from its values on the ranked days: 2-figure round numbers at the 5 … 95 % points (0 too when it changes sign);
    a side (−1 / 1) or a yes / no: the points between its values"""
    v = v[np.isfinite(v)]
    if len(v) < 50:
        return [0.0]
    u = np.unique(v[:200_000])
    if len(u) <= 4:
        return [float((a + b) / 2) for a, b in zip(u[:-1], u[1:])] or [0.0]
    qs = np.quantile(v, [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95])
    lv = sorted({_nice_level(float(x)) for x in qs})
    if qs[0] < 0 < qs[-1]:
        lv = sorted(set(lv) | {0.0})
    return lv


SEC_DAY = ("day_change", "day_move", "gap_pct")    # the second script's day: where it stands against yesterday's close and today's open


def tf_pool(base, ses, vol, tf, math=True, second=None, lines=None):
    """2026-12-25: every gene on the quant's own interval (formulas.library_tf + the raw outputs), for the timeframe rule"""
    out = _own(base, ses, vol, math, lines, tf=tf)
    for src in (second.get("sources") or ["spot"]) if second else ():
        out += _pool(base, ses, False, math, {**second, "source": src}, start=len(out), taken={x["id"] for g in out for x in g.items}, tf=tf)
    return LN.quantman(out, _same_as) if lines and second else out


MORE_TF = (5, 15, 3, 1)                             # "More indicators": the whole library on each of these candle intervals
MORE_MEM = 0.12                                    # … at most this share of the engine's memory (one byte a minute a gene)


def _same_as(g):
    """what a gene works out, whatever its ids and name are (two genes of the same numbers are one)"""
    pos = {x["id"]: k for k, x in enumerate(g.items)}

    def f(o):
        if isinstance(o, dict):
            return {k: (pos.get(v, v) if k in ("ind", "of") and isinstance(v, str) else f(v)) for k, v in o.items() if k not in ("id", "name", "built")}
        return [f(x) for x in o] if isinstance(o, (list, tuple)) else o
    return json.dumps([f(g.items), f(g.operand)], sort_keys=True, default=str)


def more_pool(base, ses, vol, math=True, second=None, minutes=0, tfs=MORE_TF, lines=None):
    """"More indicators" (owner 2026-12-25: "add more indicators with changed parameters … the predefined math around 1000"): the usual genes
    (their ids unchanged), the adjustment mutation's wider set, then the whole library with more settings on the 5, 15, 3 and 1-minute
    candles — each value once. minutes = the market's days × minutes a day: the last ones are left out where the memory would not do"""
    out = gene_pool(base, ses, vol, math=math, second=second, wide=True, lines=lines)
    seen, ids = {_same_as(g) for g in out}, {x["id"] for g in out for x in g.items}
    cap = max(len(out), int(MORE_MEM * _mem_limit() / minutes)) if minutes else 10 ** 6
    for tf in tfs:
        for g in _own(base, ses, vol, math, lines, start=len(out), taken=ids, tf=tf):
            k = _same_as(g)
            if k in seen or len(out) >= cap:
                continue
            seen.add(k)
            ids |= {x["id"] for x in g.items}
            g.i = len(out)
            out.append(g)
    return out


def _own(base, ses, vol, math, lines, start=0, taken=(), wide=False, tf=None):
    """the genes on the quant's own script: without lines as before 31 Dec 2026 (its price line; volume where volsrc says); with lines (the
    search's job["lines"]) every gene on each of them — the index, its future, or both — and only what Quantman has (engine/lines.py).
    The volume genes read one line only: once"""
    if not lines:
        return _pool(base, ses, vol, math, start=start, taken=taken, wide=wide, tf=tf)
    out, taken = [], set(taken)
    for k, src in enumerate(lines):
        out += _pool(base, ses, vol if k == 0 else False, math, start=start + len(out), taken=taken, wide=wide, tf=tf, line=src)
        taken |= {x["id"] for g in out for x in g.items}
    if len(lines) > 1 and math and not wide and not tf:                      # both together: how far the future stands above the index
        f = FX._f("basis", "Future above the index %", "Index and future", "The future against the index itself, in %.", "%", {"f": FX.PRICE, "c": FX.PRICE},
                  "( f.close - c.close ) / c.close * 100")
        i = start + len(out)
        items, m = FX.build(f, f"g{i}", taken | {x["id"] for x in base.get("indicators") or []}, source="spot")
        items[0].update(source="fut", name="Future price (1 min)")
        out.append(Gene(i, f["key"], f["name"], f["group"], items + [m], {"ind": m["id"]}, unit=f["unit"]))
    out = LN.quantman(out, _same_as)
    for g in out:
        g.i += start
    return out


def gene_pool(base, ses, vol, math=True, second=None, wide=False, lines=None):
    """every gene for this quant's market: the raw outputs + the ready-made formulas (those needing volume only when the script has it),
    each with its own ids (g<i>_…) — the same gene always brings the same items, so a gene in two quants is worked out once.
    math=False (the owner's "Add indicators with Math" unticked): the raw outputs only.
    second (job["second"], 2026-12-16): the second script's own genes after them — the raw outputs, the trend sides and its day (change
    from yesterday's close, move since today's open, the gap), on its price line (spot / futures), named "<script> · …", flagged sec; no
    volume ones (an index's spot has none), never in the formula bank (gmplan._bank_pick: a built formula never mixes the two scripts)"""
    out = _own(base, ses, vol, math, lines)
    if wide:                                                       # (the adjustment mutation, 2026-12-22: more settings — after the usual
        out += _own(base, ses, vol, math, lines, start=len(out), taken={x["id"] for g in out for x in g.items}, wide=True)   # genes: their ids unchanged)
    for src in (second.get("sources") or ["spot"]) if second else ():     # (each ticked price line: "NIFTY · …" spot, "NIFTY futures · …")
        out += _pool(base, ses, False, math, {**second, "source": src}, start=len(out), taken={x["id"] for g in out for x in g.items})
    return LN.quantman(out, _same_as) if lines and second else out


def _pool(base, ses, vol, math, second=None, start=0, taken=(), wide=False, tf=None, line=None):
    taken = {x["id"] for x in base.get("indicators") or []} | set(taken)
    sc = second["script"] if second else None
    src = second["source"] if second else line or "spot"
    at = ({"script": sc} if sc else {})
    pre = (f"{sc} · " if src == "spot" else f"{sc} futures · ") if sc else "Future · " if src == "fut" else ""
    out = []
    own_tf = tf
    for key, name, typ, params, tf, o, grp in (_raw_tf(own_tf) if own_tf else _wide_raw() if wide else _raw_genes()):
        i = start + len(out)
        iid = f"g{i}"
        while iid in taken:
            iid += "x"
        taken.add(iid)
        out.append(Gene(i, pre + key, pre + name, grp, [{"id": iid, "name": pre + name, "type": typ, "tf": tf, "source": src, **at, "params": dict(params)}],
                        {"ind": iid, "out": o}, unit="side" if grp in ("Trend side", "Day type") else "osc", sec=bool(sc)))
    lib = (side_genes() + ([f for f in FX.library(ses) if f["key"] in SEC_DAY] if sc else FX.library(ses))) if math else ()
    if wide:
        lib = _wide_lib() if math else ()
    if own_tf:                                                     # (2026-12-25: everything on the quant's own interval)
        full = FX.library_tf(own_tf, ses) if math else []
        lib = [f for f in full if f["key"].split("@")[0] in SEC_DAY] + [f for f in full if f["group"] in ("Trend spread", "Position in a band")] if sc else full
    for f in lib:
        if f["vol"] and not vol:
            continue
        i = start + len(out)
        items, math_ = FX.build(f, f"g{i}", taken, source=vol if f["vol"] and isinstance(vol, str) else src)   # (vol = where volume is read: volsrc.source)
        for x in items:
            x.update(at)
            x["name"] = pre + x["name"]
        math_["name"] = pre + math_["name"]
        taken |= {x["id"] for x in items} | {math_["id"]}
        out.append(Gene(i, pre + f["key"], pre + f["name"], f["group"], items + [math_], {"ind": math_["id"]}, vol=f["vol"], unit=f["unit"], sec=bool(sc)))
    for g in out:
        try:
            g.warm = max(warmup_days(x) for x in g.items if x.get("type") != "math")
        except (KeyError, ValueError, TypeError):
            g.warm = 0
    return [g for g in out if g.warm <= WARM_MAX]


def _mem_limit():
    """the engine's memory limit (its container's), else the machine's"""
    try:
        lim = open("/sys/fs/cgroup/memory.max").read().strip()
        if lim != "max":
            return int(lim)
    except OSError:
        pass
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def _hm(m):
    m %= 1440                                                     # (Delta's day runs over midnight)
    return f"{m // 60:02d}:{m % 60:02d}"


def time_genes(ses):
    """time of day: from 15 minutes after the open to 30 before the end time, every 15 minutes (the market's own clock)"""
    o, n = ses["open_min"], ses["n"]
    return [_hm(o + m) for m in range(15, n - 30, 15)]


# ── the quant's structure ──
def _ids(s):
    return {x["id"] for x in s.get("indicators") or []}


def _terms(s, ci, side):
    return ((s["cases"][ci].get(side) or {}).get("terms")) or []


def n_terms(s):
    return sum(len(_terms(s, ci, side)) for ci in range(len(s["cases"])) for side in ("entry", "exit"))


sec_terms = A.sec_terms                                            # (the conditions reading the second script's genes — auto.py, 2026-12-16)


def built_ops(s, own=()):
    """the operations of the formulas the search built (Math items marked built) its conditions read — each costs a little fitness
    (round 67: simpler wins; core/src/gm.rs counts the same: only formulas THIS search made). own = the quant's own indicator ids: a
    quant that came from an earlier mutation keeps its Math items marked built (2026-12-14, Q636: nf17150, nf20600) — they are the
    owner's now and cost nothing (Python charged them, Rust did not → the Rust check failed and O1187 ran on Python)"""
    by = {x["id"]: x for x in s.get("indicators") or [] if x.get("built") and x["id"] not in own}
    n = 0
    for c in s["cases"]:
        for side in ("entry", "exit"):
            for t in (c.get(side) or {}).get("terms") or []:
                x = by.get((t.get("left") or {}).get("ind"))
                if x:
                    n += sum(1 for e in x.get("expr") or [] if "op" in e)
    return n


def tidy(s):
    """indicators nothing reads left out (their order kept: a formula after the items it reads)"""
    keep = A.used_ids(s)
    s["indicators"] = [x for x in s.get("indicators") or [] if x["id"] in keep]
    return s


# a name Lens gave itself ("RSI 21 (5 min)") says its numbers: type → (the word, the settings in the name's order)
_NAMED = {"rsi": ("RSI", ("period",)), "cci": ("CCI", ("period",)), "adx": ("ADX", ("di_length", "adx_smoothing")), "williams_r": ("Williams %R", ("period",)),
          "stochastic": ("Stochastic %K", ("k_period", "k_smooth")), "ema": ("EMA", ("period",)), "sma": ("SMA", ("period",)), "supertrend": ("Super Trend", ("period", "multiplier")),
          "bollinger": ("Bollinger", ("period", "deviation")), "macd": ("MACD", ("fast", "slow", "signal")), "atr": ("ATR", ("period",)), "mfi": ("MFI", ("period",))}


def relabel(s):
    """2026-12-30: tuning changes an indicator's period but left its name ("RSI 21 (5 min)" with period 28). Names in Lens's own style get the numbers they now have, and a formula
    built from them too; a name the person wrote in their own words is never touched"""
    items, done = s.get("indicators") or [], []
    for x in items:
        w, ks = _NAMED.get(x.get("type")) or (None, ())
        m = w and re.fullmatch(re.escape(w) + r"((?: \d+(?:\.\d+)?)+)( \((\d+ min|\d+ h)\).*)?", str(x.get("name") or ""))
        p = x.get("params") or {}
        if not m or any(p.get(k) is None for k in ks):
            continue
        n = m.group(1).split()
        v = [f"{float(p[k]):g}" for k in ks]
        if x["type"] == "adx":
            v = v[:1] if v[0] == v[1] else v
        elif len(n) > len(v):
            continue
        else:
            v = v[:len(n)]
        old, new = f"{w} {' '.join(n)}", f"{w} {' '.join(v)}"
        tail, tf = m.group(2) or "", int(x.get("tf") or 1)
        if tail and int(m.group(3).split()[0]) * (60 if m.group(3).endswith("h") else 1) != tf:
            tail = tail.replace(m.group(3), FX._tf_name(tf), 1)
        if old + (m.group(2) or "") != new + tail:
            x["name"] = new + tail
            done.append((x["id"], old, new))
    for x in items:
        if x.get("type") == "math" and done:
            uses = json.dumps(x)
            for i, old, new in done:
                if f'"ind": "{i}"' in uses and old != new:
                    x["name"] = re.sub(re.escape(old) + r"(?![\d.])", lambda _m, _n=new: _n, str(x.get("name") or ""))
    return s


def signature(s):
    """the quant's identity for "tried before": its conditions, the legs' exits and the numbers of the indicators it reads"""
    by = {x["id"]: x for x in s.get("indicators") or []}
    used = sorted(A.used_ids(s))
    key = [[c.get("entry"), c.get("exit"), [[g.get("sl"), g.get("trail"), g.get("tp")] for g in c["legs"]], c.get("targets")] for c in s["cases"]]
    inds = [[i, by[i].get("type"), by[i].get("params"), by[i].get("tf"), by[i].get("expr"), by[i].get("of")] for i in used if i in by]
    return hashlib.md5(json.dumps([key, inds], sort_keys=True, default=str).encode()).hexdigest()


def shape(s):
    """a quant's conditions without their levels (two quants of one shape differ only in numbers)"""
    return tuple(sorted((ci, side, A.term_text(s, {**t, "right": {"num": 0} if "num" in (t.get("right") or {}) else t.get("right")}))
                        for ci, c in enumerate(s["cases"]) for side in ("entry", "exit") for t in (c.get(side) or {}).get("terms") or []))


def _rewrite(o, mp_):
    """ids renamed inside a condition / formula / item (a crossover's donor whose id means something else in the child)"""
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k in ("ind", "of") and isinstance(v, str) and v in mp_:
                out[k] = mp_[v]
            else:
                out[k] = _rewrite(v, mp_)
        return out
    if isinstance(o, list):
        return [_rewrite(v, mp_) for v in o]
    return o


def _spec(x):
    return json.dumps({k: v for k, v in x.items() if k not in ("name",)}, sort_keys=True, default=str)


class Breeder:
    """the mutations and the crossover — pure functions of (quant, random numbers): the same in the run and in a forked core"""

    def __init__(self, base, genes, times, legs_ok=True):
        self.base, self.genes, self.times, self.legs_ok = base, genes, times, legs_ok
        self.by_id = {}
        for g in genes:
            for x in g.items:
                self.by_id[x["id"]] = g.i
        self.bank = list(range(len(genes)))            # the genes this epoch draws from (the ones worked out and shared)

    # a new condition
    def term(self, rng, g=None):
        if g is None and self.times and rng.random() < 0.06:
            t = self.times[int(rng.integers(len(self.times)))]
            return {"left": {"clock": "now"}, "op": OPS[int(rng.integers(2))], "right": {"time": t}}, None
        if g is None and not self.bank:
            t = self.times[int(rng.integers(len(self.times)))]
            return {"left": {"clock": "now"}, "op": OPS[int(rng.integers(2))], "right": {"time": t}}, None
        g = g if g is not None else self.genes[self.bank[int(rng.integers(len(self.bank)))]]
        lv = g.levels or [0.0]
        return {"left": copy.deepcopy(g.operand), "op": OPS[int(rng.integers(2))], "right": {"num": float(lv[int(rng.integers(len(lv)))])}}, g

    def _put(self, s, g):
        if g is None:
            return
        have = _ids(s)
        s["indicators"] += [copy.deepcopy(x) for x in g.items if x["id"] not in have]

    def add(self, s, rng, side=None, ci=None):
        ci = int(rng.integers(len(s["cases"]))) if ci is None else ci
        side = side or ("entry" if rng.random() < 0.6 else "exit")
        cd = s["cases"][ci].get(side)
        terms = (cd or {}).get("terms") or []
        if len(terms) >= (MAX_ENTRY if side == "entry" else MAX_EXIT):
            return False
        t, g = self.term(rng)
        self._put(s, g)
        if not terms:
            s["cases"][ci][side] = {"terms": [t], "joins": []}
            return True
        j = "AND" if rng.random() < (0.75 if side == "entry" else 0.25) else "OR"
        pos = int(rng.integers(len(terms) + 1))
        terms, joins = list(terms), list(cd.get("joins") or ["AND"] * (len(terms) - 1))
        terms.insert(pos, t)
        joins.insert(max(0, pos - 1), j)
        s["cases"][ci][side] = {"terms": terms, "joins": joins}
        return True

    def remove(self, s, rng):
        cands = [(ci, side, ti) for ci in range(len(s["cases"])) for side in ("entry", "exit") for ti in range(len(_terms(s, ci, side)))
                 if not (side == "entry" and len(_terms(s, ci, side)) <= 1)]
        if not cands:
            return False
        ci, side, ti = cands[int(rng.integers(len(cands)))]
        cd = s["cases"][ci][side]
        terms, joins = list(cd["terms"]), list(cd.get("joins") or [])
        terms.pop(ti)
        if joins:
            joins.pop(ti - 1 if ti > 0 else 0)
        s["cases"][ci][side] = {"terms": terms, "joins": joins} if terms else None
        return True

    def replace(self, s, rng):
        cands = [(ci, side, ti) for ci in range(len(s["cases"])) for side in ("entry", "exit") for ti in range(len(_terms(s, ci, side)))]
        if not cands:
            return self.add(s, rng)
        ci, side, ti = cands[int(rng.integers(len(cands)))]
        t, g = self.term(rng)
        self._put(s, g)
        s["cases"][ci][side]["terms"][ti] = t
        return True

    def flip_op(self, s, rng):
        cands = [(ci, side, ti) for ci in range(len(s["cases"])) for side in ("entry", "exit") for ti, t in enumerate(_terms(s, ci, side))
                 if t.get("op") in OPS]
        if not cands:
            return False
        ci, side, ti = cands[int(rng.integers(len(cands)))]
        t = s["cases"][ci][side]["terms"][ti]
        t["op"] = "below" if t["op"] == "above" else "above"
        return True

    def flip_join(self, s, rng):
        cands = [(ci, side, k) for ci in range(len(s["cases"])) for side in ("entry", "exit")
                 for k in range(len((s["cases"][ci].get(side) or {}).get("joins") or []))]
        if not cands:
            return False
        ci, side, k = cands[int(rng.integers(len(cands)))]
        j = s["cases"][ci][side]["joins"]
        j[k] = "OR" if j[k] == "AND" else "AND"
        return True

    def move_level(self, s, rng):
        cands = [(ci, side, ti) for ci in range(len(s["cases"])) for side in ("entry", "exit") for ti, t in enumerate(_terms(s, ci, side))
                 if "num" in (t.get("right") or {})]
        if not cands:
            return False
        ci, side, ti = cands[int(rng.integers(len(cands)))]
        t = s["cases"][ci][side]["terms"][ti]
        v = float(t["right"]["num"])
        g = self.by_id.get((t.get("left") or {}).get("ind"))
        lv = self.genes[g].levels if g is not None else None
        if lv and len(lv) > 1:
            k = min(range(len(lv)), key=lambda j: abs(lv[j] - v))
            k = max(0, min(len(lv) - 1, k + int(rng.choice([-2, -1, 1, 2]))))
            nv = lv[k]
        else:
            step = A._nice(max(abs(v), 1e-6) * 0.08, A.unit_of("level", v))
            nv = A._r(v + step * int(rng.choice([-2, -1, 1, 2])))
        if nv == v:
            return False
        t["right"] = {"num": float(nv)}
        return True

    def tweak_number(self, s, rng, genes_too=False):
        """an indicator's number or candle interval, a leg's stop loss / trailing / target — round values (the optimizer's own). While
        exploring, a gene's own indicators keep their numbers (they are worked out once and shared — another gene is tried instead); the
        refine step may change them too"""
        ind = s.get("indicators") or []
        ks = [k for k in LN.tunable(A.knobs_of(s, with_tp=True), s, getattr(self, "lines", None))
              if (k["path"][0] == "indicators" and (genes_too or ind[k["path"][1]]["id"] not in self.by_id))
              or (self.legs_ok and k["path"][0] == "cases" and k["path"][2] in ("legs", "targets"))]
        if not ks:
            return False
        k = ks[int(rng.integers(len(ks)))]
        vals = [v for v in A.values_of(k, 7) if v != k["cur"]]
        if not vals:
            return False
        v = vals[int(rng.integers(len(vals)))]
        s2 = O.apply(s, [{**k, "values": [v]}], [0])
        s.clear()
        s.update(s2)
        return True

    OPS_W = (("add", 0.22), ("remove", 0.14), ("replace", 0.16), ("move_level", 0.18), ("flip_op", 0.07), ("flip_join", 0.06), ("tweak_number", 0.17))

    def mutate(self, s, rng, n_ops=1, small=False):
        """n_ops random changes (small: the refine step's neighbours — levels, numbers, one condition)"""
        names, w = zip(*self.OPS_W)
        w = np.array(w, float)
        if small:
            w = w * np.array([0.7, 0.8, 0.8, 1.6, 0.6, 0.6, 1.6])
        w /= w.sum()
        done = 0
        for _ in range(n_ops * 3):
            if done >= n_ops:
                break
            op = names[int(rng.choice(len(names), p=w))]
            if (self.tweak_number(s, rng, genes_too=small) if op == "tweak_number" else getattr(self, op)(s, rng)):
                done += 1
        return done > 0

    def cross(self, a, b, rng):
        """a child of two quants: one side (entry or exit) of a case from b, the rest from a — or, half the time, entry terms mixed from both"""
        child = copy.deepcopy(a)
        ci = int(rng.integers(min(len(a["cases"]), len(b["cases"]))))
        side = "entry" if rng.random() < 0.6 else "exit"
        cb = (b["cases"][ci].get(side))
        if cb is None and side == "entry":
            return child
        if side == "entry" and cb and rng.random() < 0.5 and _terms(a, ci, "entry"):
            ta, tb = list(zip(_terms(a, ci, "entry"), ["AND"] + list((a["cases"][ci]["entry"].get("joins")) or []))), \
                list(zip(cb["terms"], ["AND"] + list(cb.get("joins") or [])))
            mix = [x for x in ta + tb if rng.random() < 0.5][:MAX_ENTRY] or [ta[0]]
            cond = {"terms": [t for t, _ in mix], "joins": [j for _, j in mix[1:]]}
        else:
            cond = copy.deepcopy(cb)
        # the donor's items its condition reads (and what they read), renamed where the child has the same id for something else
        need = A.used_ids({"cases": [{"entry": cond, "exit": None, "legs": []}], "indicators": b["indicators"]}) if cond else set()
        mine = {x["id"]: x for x in child["indicators"]}
        ren = {}
        for x in b["indicators"]:
            if x["id"] in need and x["id"] in mine and _spec(_rewrite(x, ren)) != _spec(mine[x["id"]]):
                k = 2
                while f"{x['id']}_{k}" in mine or f"{x['id']}_{k}" in ren.values():
                    k += 1
                ren[x["id"]] = f"{x['id']}_{k}"
        for x in b["indicators"]:
            if x["id"] in need:
                y = _rewrite(copy.deepcopy(x), ren)
                y["id"] = ren.get(x["id"], x["id"])
                if y["id"] not in mine:
                    child["indicators"].append(y)
                    mine[y["id"]] = y
        child["cases"][ci][side] = _rewrite(cond, ren) if cond else None
        return child

    def random_quant(self, rng):
        """a fresh quant on the owner's legs: 1 – 4 entry conditions, 0 – 2 exit conditions from the bank"""
        s = copy.deepcopy(self.base)
        for c in s["cases"]:
            c["entry"], c["exit"] = None, None
        tidy(s)                                                    # (what the adjustments and the legs read stays)
        for ci in range(len(s["cases"])):
            for _ in range(int(rng.integers(1, 5))):
                self.add(s, rng, "entry", ci)
            for _ in range(int(rng.integers(0, 3))):
                self.add(s, rng, "exit", ci)
        return s


# ── the forked cores: a child bred and tested there (the parents and the random seed travel; the market, the gene bank stay shared) ──
_GM = {}


def _breed_task(task):
    gm = _GM["gm"]
    gm.S.cache.LIMIT = 120e6                                       # (a core's own: the genes' variants a refine step makes, kept for its next ones)
    kind, seed, a, b, n_ops, small = task
    rng = np.random.default_rng(seed)
    try:
        if kind == "random":
            s = gm.br.random_quant(rng)
        elif kind == "cross":
            s = gm.br.cross(a, b, rng)
            gm.br.mutate(s, rng, n_ops, small)
        elif kind == "same":
            s = copy.deepcopy(a)
        else:
            s = copy.deepcopy(a)
            if not gm.br.mutate(s, rng, n_ops, small):
                return None, None, None
        tidy(s)
        if len(s["indicators"]) > MAX_INDS or (gm.sec_pct is not None and not A.sec_ok(s, gm.second)):
            return None, None, None
        n = normalize(s)
        if not gm.realistic(s):
            return None, None, None
        return s, gm._row_n(n), signature(s)
    except (Invalid, KeyError, IndexError, TypeError, ValueError):
        return None, None, None


class _Quants:
    """what the clean-up (GenMut._clean) works on when the search ran in Python: quants"""

    def __init__(self, gm):
        self.gm = gm

    def drops(self, s):
        return [A.without(s, ci, side, ti) for ci in range(len(s["cases"])) for side in ("entry", "exit") if self.gm.focus in ("both", side)
                for n in [len(_terms(s, ci, side))] if n >= 2 for ti in range(n)]

    def rows(self, qs):
        return [(r, self.gm.fit(q, r) if r is not None else None) for q, r in zip(qs, self.gm.rows(qs))]

    def key(self, s):
        return signature(s)

    def fine(self, s):
        return True                                                # (rows() refuses what is not realistic)

    def inds(self, s):
        return len(A.used_ids(s))

    def quant(self, s):
        return tidy(copy.deepcopy(s))


class _Genomes:
    """… and after the Rust search: genomes, every one a plain backtest on the Rust kernel (gmplan.GmPlan.eval)"""

    def __init__(self, gm, P):
        self.gm, self.P, self._ids = gm, P, {}
        self.always = A.used_ids(P.to_quant((list(P.k0), [None] * P.nslot)))   # (what the legs and the adjustments read)

    def drops(self, g):
        out = []
        for sl, c in enumerate(g[1]):
            if not c or len(c[0]) < 2 or self.gm.focus not in ("both", ("entry", "exit")[sl % 2]):
                continue
            for ti in range(len(c[0])):
                terms, joins = list(c[0]), list(c[1])
                terms.pop(ti)
                joins.pop(ti - 1 if ti > 0 else 0)                 # (= auto.without)
                out.append((g[0], [*g[1][:sl], (terms, joins), *g[1][sl + 1:]]))
        return out

    def rows(self, gs):
        if not gs:
            return []
        rows, fit, st = self.P.eval(gs, self.gm.cores)
        self.gm.tested += len(gs)
        t = O.FIELDS.index("trades")
        return [(rows[k], float(fit[k])) if st[k] == 1 and np.isfinite(fit[k]) and rows[k][t] >= self.gm.S.min_trades else (None, None) for k in range(len(gs))]

    def key(self, g):
        return tuple(self.P.encode(g))

    def fine(self, g):
        return self.gm.tf_rule is None or self.gm.realistic(self.P.to_quant(g))

    def inds(self, g):
        ids = set(self.always)
        for sl, c in enumerate(g[1]):
            for t in (c[0] if c else ()):
                k = (sl, t[0], t[1])
                if k not in self._ids:
                    one = [None] * self.P.nslot
                    one[sl] = ([t], [])
                    self._ids[k] = A.used_ids(self.P.to_quant((g[0], one)))
                ids |= self._ids[k]
        return len(ids)

    def quant(self, g):
        return self.P.to_quant(g)


class GenMut(A.Smart):
    """the genetic mutation optimizer (see the module notes) — the genetic optimization's machinery (the ranked / unseen rows, the goals,
    the forked cores, the final grid and the check) with a search of its own"""

    def __init__(self, job, market, lot, progress, seconds, cores, keep, say):
        self.seed = int(job.get("seed") or 29)
        self.own_ids = frozenset(x["id"] for x in (job.get("base") or {}).get("indicators") or [])   # (built_ops: the quant's own formulas cost nothing)
        self.rng = np.random.default_rng(self.seed)
        # the non-correlated finder (owner 2026-12-13: "scaling's greatest enemy — every NF CE quant is correlated … find a good, steady quant
        # in the same segment and type that is NOT correlated"): each candidate's daily P&L correlation with the reference quants (the
        # highest one, ranked days only) is one more number of its row, and the search's score pays for every point above the target
        super().__init__(job, market, lot, progress, seconds, cores, keep, say)     # (Smart sets corr_on / corr_t / refd)
        from ..session import of as session_of
        base = job["base"]
        self.ses = session_of(base["index"])
        self.math = (job.get("allow") or {}).get("math", True) is not False      # (older jobs: on, as before)
        self.second = job.get("second") or None                    # a second script (2026-12-16): its genes, at most `max` conditions reading them
        on = bool(self.second) and int(self.second.get("pct", 20)) > 0   # (0 %: its genes are not even worked out)
        self.more = bool((job.get("allow") or {}).get("more")) or os.environ.get("LENS_GM_TFLIB") == "1"      # the page's "More indicators" (off unless ticked)
        if self.more and self.tf_rule and self.tf_rule.get("main"):
            # the timeframe rule: the whole library on the quant's main interval (2026-12-25; before: what of the usual genes happened to be on it)
            self.genes = tf_pool(base, self.ses, self._has_volume(), self.tf_rule["main"], math=self.math, second=self.second if on else None, lines=self.lines)
        elif self.more:
            self.genes = more_pool(base, self.ses, self._has_volume(), math=self.math, second=self.second if on else None,
                                   minutes=len(market.days) * int(getattr(market, "N", 375)), lines=self.lines)
        else:
            self.genes = gene_pool(base, self.ses, self._has_volume(), math=self.math, second=self.second if on else None, lines=self.lines)
            if self.tf_rule and self.tf_rule.get("main"):            # (genes on the quant's main interval, or day-based)
                self.genes = same_tf(self.genes, self.tf_rule["main"])
        self.sec_pct = int(self.second.get("pct", 20)) if on else None
        self.br = Breeder(base, self.genes, time_genes(self.ses), legs_ok=True)
        self.br.lines = self.lines
        self.n0 = n_terms(base)
        self.hall, self.seen = {}, set()
        self.timeline, self.gens, self.epochs = [], 0, 0
        self.best = None                                           # (fit, s, r)
        self.engine, self.engine_why, self.n_seen = "python", "", None
        self.forms = None
        self._journal = None                                       # (the Rust search's journal: pause, 2026-12-05)
        self.clean_n = 0                                           # the clean-up's own tests: on top of the budget (the final tuning keeps its share)
        self._cleaned, self.clean = [], None                       # the finalists without what adds nothing (_clean_up) · what it did
        self.t_cap = self._trades_cap()
        self.strong = self._strong_par() if job.get("search") == "strong" and not self.fade_aim else None

    def _trades_cap(self):
        """2026-12-26 (owner: "find out why some mutations are slow" · "a proper trade count"): the most trades on the ranked days a quant may
        have. Without one the search walked into quants trading ten times as often as the quant now (a run of 194 trades was answered with 705,
        one of 366 with 9,999): sixteen times the work a quant, and nothing that survives slippage. Twice the quant now, but always 100 a year;
        with "around N trades" asked, 1.5 × N (never under the quant now). LENS_GM_CAP=0 = off"""
        if os.environ.get("LENS_GM_CAP", "1") == "0":
            return 0
        now, yrs = float(self.cur[O.FIELDS.index("trades")]), max(1, self.S.split) / 250.0
        if self.job.get("_trades_now"):                            # (the non-correlated finder: the person's quant, not the idea this look began from)
            now = float(self.job["_trades_now"])
        n, band = (self.S.tg or {}).get("trades"), self.job.get("trades_band")
        if not n and band:
            n = (band[0] + band[1]) / 2 * float(self.cur[O.FIELDS.index("trades")]) / max(1.0, float(self.cur[2 * O.NF + O.FIELDS.index("trades")]))
        cap = max(1.5 * n, 1.2 * now) if n else max(2.0 * now, (40.0 if self.job.get("_trades_now") else 100.0) * yrs)
        self.job["trades_cap"] = int(cap)                          # (the final grid's ranking too: optimise.Search.report)
        return int(cap)

    def _strong_par(self):
        """2026-12-25 (owner: "more profit, a proper trade count, good Kelly, very low drawdown … the strategy must pass all, with limited
        indicators"): the numbers of the pass-all score (fit_strong = core gm.rs Strong). The references (0.5 of a part) are the quant now's
        profit a year and worst fall on the ranked days — a quant that earns little for its fall is asked for twice its fall a year —, the
        weights 70 % the same for every search and 30 % the chosen goals in their order"""
        F, yrs = (lambda k: self.jp + O.FIELDS.index(k)), max(1, len(self.S.days) if self.nuf else self.S.split) / 250.0
        d0 = max(1.0, float(self.cur[F("max_dd")]))
        p0 = max(float(self.cur[F("profit")]) / yrs, 2.0 * d0)
        n = (self.tg or {}).get("trades")
        lo, hi = (0.8 * n / yrs, 1.25 * n / yrs) if n else (30.0, 200.0)
        w = [0.7 * x for x in (0.15, 0.18, 0.30, 0.07, 0.14, 0.08, 0.08, 0.0)]
        at = {"profit": (0,), "drawdown": (1,), "sharpe": (2,), "kelly": (3,), "trades": (5,), "smooth": (6,), "win": (7,), "ratio": (0, 1)}
        g = [x for x in self.goals if x in at]
        for k, x in enumerate(g):
            for j in at[x]:
                w[j] += 0.3 * (len(g) - k) / (len(g) * (len(g) + 1) / 2) / len(at[x])
        out = [p0, d0, lo, hi, *w, 0.25, 0.01, 8.0, 0.01, 7.0]
        ov = self.job.get("_strong") or {}                         # (tests: other numbers by place)
        return [float(ov.get(str(k), v)) for k, v in enumerate(out)]

    def fit_strong(self, s, r):
        """= core gm.rs Strong::score, bit for bit"""
        F, v, S, W = (lambda k: self.jp + O.FIELDS.index(k)), self.strong, self.S.S, self.W
        yrs = (len(self.S.days) if self.nuf else self.S.split) / 250.0
        p = float(r[F("profit")]) / yrs
        if not p > 0:
            return -5.0 + max(-4.0, p / v[0])
        n = float(r[F("trades")]) / yrs
        bs = [float(x) for x in r[W - 2 * S:W - S]] if S else []
        up = sum(1 for x in bs if x > 0) / max(float(len(bs)), 1.0)
        m = float(r[O.FIELDS.index("profit")]) / max(float(len(bs)), 1.0)      # (the stretches are the ranked days', whatever part is judged)
        weak = (max(0.0, min(1.0, min(bs) / m)) if m > 0 else 0.0) if bs else 1.0
        sh, k = max(float(r[F("sharpe")]), 0.0), max(float(r[F("kelly")]), 0.0)
        x = (p / (p + v[0]), v[1] / (float(r[F("max_dd")]) + v[1]), sh / (sh + 2.0), k / (k + 2.0), 0.7 * up + 0.3 * weak,
             n / v[2] if n < v[2] else v[3] / n if n > v[3] else 1.0, float(r[F("smooth")]) / 100.0, float(r[F("win_pct")]) / 100.0)
        f = low = 0.0
        for j in range(8):
            if v[4 + j] > 0:
                g = math.log(max(x[j], 0.01))
                f += v[4 + j] * g
                low = min(low, g)
        f += v[12] * low
        f -= v[13] * max(float(n_terms(s)) - v[14], 0.0)
        f -= v[15] * float(built_ops(s, self.own_ids))
        if self.fades_in(r):
            f -= 0.15
        if self.nuf:
            f -= 0.5 * self.S.unseen_depth(r)
        return f

    def _fork(self):
        _GM["gm"] = self                                           # (before the cores are forked: they find the engine here)
        super()._fork()

    def _has_volume(self):
        """where this script's volume is read ("fut" on an index), None = none over the period (volsrc, 2026-12-31)"""
        return volsrc.source(self.mk, self.job["base"]["index"])

    # ── how good a quant is: one number on the ranked days only ──
    def fit(self, s, r):
        if r is None or 0 < self.t_cap < r[O.FIELDS.index("trades")] or self.under_k(r):                           # (below "Kelly at least K": not ranked, as too few trades)
            return None
        if self.strong:
            f = self.fit_strong(s, r)
            if self.corr_on:
                cr = float(r[self.W + 2])
                f -= 0.1 * max(0.0, cr)
                if cr > self.corr_t:
                    f -= (cr - self.corr_t) / max(1e-9, 1.0 - self.corr_t)
            return float(f)
        f = self.J(r, self.cur)
        c = self.cur
        if not self.fade_aim:                                      # "better than now in every way" is the aim: less profit, a deeper worst
            pf, d, k = (self.jp + O.FIELDS.index(x) for x in ("profit", "max_dd", "kelly"))    # fall or a lower Kelly than the
            short = 0.0                                            # quant now (ranked days) costs a step and more the further it is
            if r[pf] < c[pf]:
                short += min(1.0, (c[pf] - r[pf]) / max(abs(c[pf]), 1.0))
            if r[d] > c[d]:
                short += min(1.0, (r[d] - c[d]) / max(abs(c[d]), 1.0))
            if r[k] < c[k]:
                short += min(1.0, (c[k] - r[k]) / max(abs(c[k]), 1e-6))
            miss = 0
            if self.must:                                          # the ticked conditions: each one not met costs a step too (2026-12-27)
                more, miss = self.missed(r)
                short += more
            if short > 0:                                          # (the non-correlated finder: half — a different quant earns differently)
                f -= (0.15 + 1.5 * short) * (0.5 if self.corr_on else 1.0)
            if miss:
                f -= 0.15 * miss
        S = self.S.S                                               # consistency: earning in more of the ranked days' 8 stretches (the best
        if S:                                                      # guard against a lucky fit — profit spread over time, not one burst)
            W = self.W
            f += 0.15 * (float((np.asarray(r[W - 2 * S:W - S]) > 0).mean()) - float((np.asarray(c[W - 2 * S:W - S]) > 0).mean()))
        if self.new_fade(r, self.cur):
            f -= 0.25                                              # a fade inside the ranked days costs heavily
        f -= 0.004 * max(0, n_terms(s) - self.n0)                 # simpler wins a tie
        f -= 0.002 * built_ops(s, self.own_ids)                    # … and a formula the search built costs a little per operation
        if self.corr_on:                                           # lower is better; above the target it costs heavily
            cr = float(r[self.W + 2])
            f -= 0.1 * max(0.0, cr)
            if cr > self.corr_t:
                f -= (cr - self.corr_t) / max(1e-9, 1.0 - self.corr_t)
        return float(f)

    def _keep(self, s, r, f, where, sig=None):
        """into the hall of fame (the best different quants found) and the run's best"""
        if f is None:
            return
        sig = sig or signature(s)
        old = self.hall.get(sig)
        if old is None or f > old[0]:
            self.hall[sig] = (f, s, r, where)
            if len(self.hall) > 400:                               # the best 200 kept
                for k, _ in sorted(self.hall.items(), key=lambda kv: kv[1][0])[:200]:
                    self.hall.pop(k)
        if self.best is None or f > self.best[0]:
            self.best = (f, s, r)

    # ── the gene bank: genes worked out once in this process, shared by every core ──
    def _bank(self, want_bytes):
        """choose this epoch's genes (as many as the memory allows; the hall of fame's own genes always in), work them out here, pin them,
        and work out each one's levels from the ranked days"""
        cache = self.S.cache
        if getattr(self, "_bank_keys", None):                       # the last epoch's genes let go
            for k in self._bank_keys:
                if k in cache and k not in self._base_keys:
                    cache.pinned.discard(k)
                    cache.pop(k, None)
            gc.collect()
            O.trim()
        else:
            self._base_keys = set(cache)
        keep = set()
        for _, s, _, _ in sorted(self.hall.values(), key=lambda v: -v[0])[:30]:
            for x in s.get("indicators") or []:
                g = self.br.by_id.get(x["id"])
                if g is not None:
                    keep.add(g)
        D, N = len(self.mk.days), getattr(self.mk, "N", 375)
        per_out = D * N * 8
        order = list(keep) + [int(i) for i in self.rng.permutation(len(self.genes)) if int(i) not in keep]
        chosen, used = [], 0
        for i in order:
            g = self.genes[i]
            est = (sum(len(CATALOGUE[x["type"]][1]) for x in g.items if x.get("type") in CATALOGUE) + (1 if g.items[-1].get("type") == "math" else 0)) * per_out
            if used + est > want_bytes and len(chosen) >= 12:
                continue
            chosen.append(i)
            used += est
        # work them out: one quant reading every chosen gene (each gene's own items: their candles-back go with them)
        s = copy.deepcopy(self.job["base"])
        have = _ids(s)
        terms = []
        for i in chosen:
            g = self.genes[i]
            s["indicators"] += [copy.deepcopy(x) for x in g.items if x["id"] not in have]
            have |= {x["id"] for x in g.items}
            terms.append({"left": copy.deepcopy(g.operand), "op": "above", "right": {"num": 0}})
        s["cases"][0]["entry"] = {"terms": terms, "joins": ["OR"] * (len(terms) - 1)}
        n = normalize(s)
        pinned, cache.pinned = cache.pinned, None                  # nothing let go while the bank is worked out
        r = Run(n, self.mk, self.lot, cache=cache)
        lo, hi = self.mk.first * r.N, (self.mk.first + self.S.split) * r.N
        for i, t in zip(chosen, n["cases"][0]["entry"]["terms"]):
            self.genes[i].levels = levels_of(np.asarray(r.operand(t["left"]), float)[lo:hi])
        for k in [k for k in cache if k.startswith("term:") and k not in self._base_keys]:
            cache.pop(k)                                           # (the bank quant's own "above 0" comparisons: no use)
        self._bank_keys = set(cache) - self._base_keys
        cache.pinned = (pinned or set()) | self._bank_keys
        cache.bytes = 0
        self.br.bank = [i for i in chosen if self.genes[i].levels]
        self.epochs += 1
        del r
        return len(chosen)

    # ── the cores ──
    def _map(self, tasks):
        """breed and test on the forked cores → [(quant, row)]; when no core can be had, here one by one"""
        if not tasks:
            return []
        self.tested += len(tasks)
        _GM["gm"] = self
        t0_ = time.monotonic()
        try:
            return self._map_(tasks)
        finally:
            self.tm["breed"] = self.tm.get("breed", 0.0) + time.monotonic() - t0_
            self.tm["batches"] = self.tm.get("batches", 0) + 1

    def _map_(self, tasks):
        if self.pool is not None:
            for _ in range(3):
                procs = list(self.pool._pool)
                res = self.pool.map_async(_breed_task, tasks, chunksize=max(1, len(tasks) // (self.pool_n * 4)))
                t0 = time.monotonic()
                while not res.ready():
                    res.wait(1)
                    if any(p.exitcode is not None for p in procs):
                        break
                    if time.monotonic() - t0 > O.WATCH:
                        raise RuntimeError("A core of the genetic mutation stopped answering — start it again with a smaller budget")
                else:
                    return res.get()
                print("genmut: a core was stopped — forking fewer and repeating the batch", flush=True)
                self.close(keep=True)
                self.shrink += 1
                self._fork()
                if self.pool is None:
                    break
        return [_breed_task(t) for t in tasks]

    def _seed(self):
        return int(self.rng.integers(2 ** 62))

    def spent(self):
        return self.used + self.tested

    # ── 1 · explore: islands ──
    def explore(self, cap, until):
        t_end = time.monotonic() + until
        k = 4 if cap >= 20_000 else 2
        P = int(max(24, min(600, cap / k / 60)))                  # each island's size: ~60 generations in its share
        isl = []
        base = copy.deepcopy(self.job["base"])
        start = self.spent()
        # first generation: the owner's quant, changed a little and a lot, and quants from nothing
        for j in range(k):
            tasks = [("same", self._seed(), base, None, 0, False)]
            tasks += [("mut", self._seed(), base, None, int(self.rng.integers(1, 4)), False) for _ in range(P // 2)]
            tasks += [("random", self._seed(), None, None, 0, False) for _ in range(P - len(tasks))]
            pop = []
            for s, r, sg in self._map(tasks):
                f = self.fit(s, r) if s is not None else None
                if f is not None:
                    pop.append((f, s, r, sg))
                    self._keep(s, r, f, f"island {j + 1}", sg)
            isl.append({"pop": sorted(pop, key=lambda x: -x[0])[:P], "heat": 1, "stuck": 0, "best": max([x[0] for x in pop], default=-9)})
            self.say(f"Exploring · the first quants of island {j + 1} of {k} · best so far {self._pct(self.best[0] if self.best else None)}")
        gen = 0
        while self.spent() - start < cap and time.monotonic() < t_end and self.left() > 240:
            gen += 1
            self.gens += 1
            tasks, owner = [], []
            for j, it in enumerate(isl):
                pop = it["pop"]
                if len(pop) < 2:
                    tasks += [("random", self._seed(), None, None, 0, False) for _ in range(P)]
                    owner += [j] * P
                    continue
                fs = np.array([x[0] for x in pop])
                imm = min(0.3, 0.05 + 0.04 * it["stuck"])            # newcomers: more while the island is stuck
                for _ in range(P):
                    if self.rng.random() < imm:
                        tasks.append(("random", self._seed(), None, None, 0, False))
                    else:
                        a = pop[self._tour(fs)][1]
                        if self.rng.random() < 0.35:
                            b = pop[self._tour(fs)][1]
                            tasks.append(("cross", self._seed(), a, b, int(self.rng.integers(0, it["heat"] + 1)), False))
                        else:
                            tasks.append(("mut", self._seed(), a, None, int(self.rng.integers(1, it["heat"] + 2)), False))
                    owner.append(j)
            got = self._map(tasks)
            for j, (s, r, sig) in zip(owner, got):
                f = self.fit(s, r) if s is not None else None
                if f is None or sig in self.seen:
                    continue
                self.seen.add(sig)
                isl[j]["pop"].append((f, s, r, sig))
                self._keep(s, r, f, f"island {j + 1}", sig)
            for it in isl:                                          # (μ + λ): the best P stay, one copy of each quant
                uniq, seen = [], set()
                for x in sorted(it["pop"], key=lambda x: -x[0]):
                    if x[3] not in seen:
                        seen.add(x[3])
                        uniq.append(x)
                    if len(uniq) >= P:
                        break
                it["pop"] = uniq
                b = uniq[0][0] if uniq else -9
                if b > it["best"] + 1e-4:
                    it["best"], it["stuck"], it["heat"] = b, 0, 1
                else:
                    it["stuck"] += 1
                    it["heat"] = min(5, it["heat"] + (1 if it["stuck"] % 2 == 0 else 0))   # stuck: stronger mutations
            if gen % 5 == 0 and len(isl) > 1:                       # the best of each island visit the next
                for j, it in enumerate(isl):
                    if it["pop"]:
                        isl[(j + 1) % len(isl)]["pop"].append(copy.deepcopy(it["pop"][0]))
            if gen % 25 == 0 and len(self.genes) > len(self.br.bank) and self.spent() - start < 0.8 * cap:
                self.close(keep=True)                               # a new epoch: other genes into the bank, the cores forked again
                self._bank(self.bank_bytes)
                self._fork()
            bf = self.best[0] if self.best else None
            self.timeline.append([self.spent(), round(bf, 4) if bf is not None else None])
            self.say(f"Exploring · generation {gen} · {len(isl)} islands · {len(self.seen):,} quants · best so far {self._pct(bf)}")
        return isl

    def _tour(self, fs, k=3):
        idx = self.rng.integers(len(fs), size=k)
        return int(idx[np.argmax(fs[idx])])

    def _pct(self, f):
        return "—" if f is None else f"{100 * f:+.0f}% vs your quant"

    # ── 2 · refine: walk step by step from the most different best quants, going back a step when a way does not work ──
    def refine(self, cap, until):
        t_end = time.monotonic() + until
        start = self.spent()
        seeds, used_struct = [], set()
        for f, s, r, _ in sorted(self.hall.values(), key=lambda v: -v[0]):
            struct = shape(s)
            if struct in used_struct:
                continue
            used_struct.add(struct)
            seeds.append((f, s, r))
            if len(seeds) >= 6:
                break
        if not seeds:
            return
        M = max(8, min(64, 2 * self.cores * 2))
        per = cap // len(seeds)
        for w, (f0, s0, r0) in enumerate(seeds):
            stack, fails, walk0 = [(f0, s0, r0)], 0, self.spent()
            while self.spent() - walk0 < per and self.spent() - start < cap and time.monotonic() < t_end and self.left() > 200:
                f, s, r = stack[-1]
                big = fails >= 4                                    # stuck: a bigger jump ("research")
                tasks = [("mut", self._seed(), s, None, int(self.rng.integers(2, 4)) if big else 1, not big) for _ in range(M)]
                best = None
                for s2, r2, sg2 in self._map(tasks):
                    f2 = self.fit(s2, r2) if s2 is not None else None
                    if f2 is None:
                        continue
                    self._keep(s2, r2, f2, f"refine {w + 1}", sg2)
                    if best is None or f2 > best[0]:
                        best = (f2, s2, r2)
                if best is not None and best[0] > f + self.MIN_GAIN:
                    stack.append(best)                              # better: a step forward
                    fails = 0
                elif big and best is not None and best[0] > f - 0.02:
                    stack.append(best)                              # the jump kept nearly as good: a new way to walk
                    fails = 0
                else:
                    fails += 1
                    if fails in (2, 6) and len(stack) > 1:
                        stack.pop()                                 # not working: go back a step and try another way
                    if fails >= 8:
                        break
                bf = self.best[0] if self.best else None
                self.timeline.append([self.spent(), round(bf, 4) if bf is not None else None])
                self.say(f"Refining the best {w + 1} of {len(seeds)} · step {len(stack)} · best so far {self._pct(bf)}")

    # ── explore + refine in Rust (round 66, owner 2026-12-03: "convert the entire mutation to Rust") ──
    def tried(self):
        return self.n_seen if self.n_seen is not None else len(self.seen)

    def _search_rust(self, T):
        """the whole search (explore + refine, the same rules as above) in Rust — core/src/gmsearch.rs through engine/gmplan.py: every gene
        worked out once, every candidate a plain backtest on the Rust kernel, Python only prepares it and reads the progress. Before it
        starts, 40 random genomes must equal the Python engine's backtests bit for bit (gmplan.check). Returns None when it ran, else why
        the Python search runs instead (LENS_GM_RUST=0 switches it off)"""
        if os.environ.get("LENS_GM_RUST", "1") == "0":
            return "switched off (LENS_GM_RUST=0)"
        from . import core, gmplan
        if core.LIB is None or not hasattr(core.LIB, "lc_gm_search"):
            return "the engine core has no Rust genetic mutation"
        self.close(keep=True)                                      # (the cores' memory back while every gene is worked out)
        self.say("Preparing · every gene worked out once for the search")
        t0 = time.monotonic()
        P = None
        try:
            P = gmplan.GmPlan(self, cores=self.cores)
            ok, why = P.check(40, self.seed, threads=self.cores)
            if not ok:
                return f"its check against the Python engine found a difference ({why})"
            self.tm["rust_plan"] = time.monotonic() - t0
            ctr, box = np.zeros(8, np.int64), {}
            sec_e = max(30.0, min(T * TIME_SHARE["explore"], T - 240.0))
            sec_r = max(60.0, T * TIME_SHARE["refine"])

            replay = load_journal(self.job.get("_run_id")) if self.job.get("_gm_resume") else None
            if replay:
                self.say("Carrying on from the pause · catching up with the quants already tried")

            def go():
                try:
                    box["res"] = P.search(self.budget, seed=self.seed, threads=self.cores, share=(SHARE["explore"], SHARE["refine"]),
                                          seconds=(sec_e, sec_r), m=max(8, min(64, 2 * self.cores * 2)), ctr=ctr, replay=replay)
                except Exception as e:                             # noqa: BLE001
                    box["err"] = e

            th = threading.Thread(target=go, name="gm-search", daemon=True)
            t1 = time.monotonic()
            th.start()
            try:
                while th.is_alive():
                    th.join(1.0)
                    self.tested, self.gens = int(ctr[0]), int(ctr[1])
                    bf = float(np.array([ctr[5]], np.int64).view(np.float64)[0])
                    if int(ctr[2]) <= 1:
                        self.say(f"Exploring · generation {self.gens} · {int(ctr[4]):,} quants · best so far {self._pct(bf)}")
                    else:
                        self.say(f"Refining the most different best quants step by step · best so far {self._pct(bf)}")
            except BaseException as ex:
                # Stop (or the job ended): the search stops at once (the quants started finish); Pause (owner 2026-12-05): the same, and
                # it writes its journal — Resume replays it and carries on
                ctr[3] = 2 if isinstance(ex, Paused) else 1
                th.join()
                if isinstance(ex, Paused) and isinstance(box.get("res"), dict) and box["res"].get("journal"):
                    self._journal = box["res"]["journal"]
                raise
            if "err" in box:
                return f"it stopped ({box['err']})"
            res = box["res"]
            self._journal = res.pop("journal", None)               # (a pause in the final steps carries on from the whole search)
            if res.get("paused"):                                 # (paused just as the search ended)
                raise Paused()
            self.tm["rust_search"] = time.monotonic() - t1
            self.tested, self.gens, self.n_seen, self.epochs = res["spent"], res["gens"], res["seen"], 1
            self.timeline = [[sp, round(bf, 4)] for sp, bf in res["timeline"]]
            names = lambda w: f"island {w + 1}" if w < 100 else f"refine {w - 99}"        # noqa: E731
            gof = {}                                               # the quant's signature → its genome (the clean-up works on these)
            for g, row, f, w in res["hall"]:
                if w != -1:                                        # (the quant now is kept with its own row already)
                    q = P.to_quant(g)
                    sg = signature(q)
                    gof[sg] = g
                    self._keep(q, row, f, names(w), sg)
            try:
                self._clean_up(_Genomes(self, P), gof, P.base_genome())
            except (Cancelled, Paused):
                raise
            except Exception as e:                                 # noqa: BLE001 — the search's own result stays as it is
                self._cleaned = []
                print(f"genmut: the clean-up was left out ({type(e).__name__}: {str(e)[:160]})", flush=True)
            self.bank_bytes = sum(int(b.nbytes) for b in P.gbytes if b is not None)
            self.forms = P.form_stats() if P.bank else None
            if self.forms:
                self.bank_bytes += self.forms["bank"] * P.DN * 8
                self.note("formulas", f"New formulas: {self.forms['made']:,} built from {self.forms['bank']} values while searching, "
                          f"{self.forms['worked_out']:,} of them worked out and tried")
            self.note("genes", f"Gene pool: {len(self.genes)} values to build conditions from ({sum(1 for g in self.genes if g.items[-1].get('type') == 'math')} "
                      f"ready-made formulas) — every one worked out once, the search on {self.cores} core{'s' if self.cores > 1 else ''} in Rust",
                      items=sorted({g.group for g in self.genes}))
            return None
        except (Cancelled, Paused):
            raise
        except Exception as e:                                     # noqa: BLE001
            return f"it could not be prepared ({type(e).__name__}: {str(e)[:160]})"
        finally:
            if P is not None:
                P.free()

    # ── the clean-up: a condition that has no value goes (owner 2026-12-25: "cleaning only happens if the indicator has 0 value to the quant —
    # don't forcefully do the clean-up"): no target count, nothing given up for fewer indicators ──
    def _clean(self, ops, x, win):
        """one finalist, backward: a condition goes only when the quant without it is at least as good AS IT WAS FOUND in every number that
        counts — profit, Kelly and worst fall on the ranked days AND over the whole period (a veto only: which one goes is chosen on the
        ranked days), every goal, the latest quarter —, with no new fade and not over 10 % more trades. One at a time (the best of those first), then two together (each covers for the other), until every one left has a value →
        (the quant, its row, fitness, conditions left out)"""
        F = O.FIELDS.index
        t = F("trades")
        tn, band, all_t = (self.tg or {}).get("trades"), self.job.get("trades_band"), 2 * O.NF + F("trades")

        def no_worse(q):
            for w in (0, 2 * O.NF):
                if q[w + F("profit")] < win[w + F("profit")] - 1e-9 or q[w + F("kelly")] < win[w + F("kelly")] - 1e-9 or q[w + F("max_dd")] > win[w + F("max_dd")] + 1e-9:
                    return False
            if (self.worst_rel(q, win) < -1e-9 or self.J(q, win) < -1e-9 or not self.oos_ok(q, win, 0.0) or self.new_fade(q, win) or not self.corr_ok(q, win)):
                return False
            if band and band[0] <= win[all_t] <= band[1] and not band[0] <= q[all_t] <= band[1]:      # (Deep research's "around N trades")
                return False
            jt = self.jp + t
            if tn and abs(q[jt] - tn) > abs(win[jt] - tn) + 1e-9 and abs(q[jt] - tn) > 0.1 * tn:
                return False
            return q[t] <= 1.1 * win[t]

        def best(cs):
            got = [(self.J(q, win), -i, q, f, c) for i, (c, (q, f)) in enumerate(zip(cs, ops.rows(cs))) if q is not None and f is not None and no_worse(q)]
            return next((v for v in sorted(got, key=lambda v: v[:2], reverse=True) if ops.fine(v[4])), None)

        row, fit, n = win, None, 0
        while self.left() > 60:
            one = ops.drops(x)
            pick = best(one)
            if pick is None and 2 < len(one) <= 40:
                tried, two = {ops.key(c) for c in one}, {}
                for c in one:
                    for c2 in ops.drops(c):
                        two.setdefault(ops.key(c2), c2)
                pick = best([c for kk, c in two.items() if kk not in tried])
            if pick is None:
                break
            _, _, row, fit, x = pick
            n += 1
        return x, row, fit, n

    def _clean_up(self, ops, of, own):
        """the search's finalists, each without what has no value (_clean); the final pick is made among them. of = a quant's signature →
        what ops works on; own = the quant now (it takes part when something in it has no value)"""
        t0, was = time.monotonic(), self.spent()
        self.say("Checking for indicators that add nothing")
        starts, seen = [], set()
        for _, s, r, where in self._finalists(12):
            x = of.get(signature(s))
            if x is not None:
                starts.append((x, r, where))
        starts.append((own, self.cur, "your quant"))
        for k, (x, r, where) in enumerate(starts):
            if self.left() < 90:
                break
            self.say(f"Checking for indicators that add nothing · quant {k + 1} of {len(starts)}")
            x2, r2, f2, n = self._clean(ops, x, r)
            q = ops.quant(x2)
            sg = signature(q)
            if sg in seen:
                continue
            seen.add(sg)
            f2 = self.fit(q, r2) if f2 is None else f2
            if f2 is None or (where == "your quant" and not n):
                continue
            self._cleaned.append((float(f2), q, r2, where, ops.inds(x), ops.inds(x2), ops.quant(x)))
            if n:
                self._keep(q, r2, float(f2), f"{where}, cleaned up", sg)
        self.tm["clean_up"] = time.monotonic() - t0
        self.clean_n = self.spent() - was

    # ── the final pick: better than now in every way first, then held on the unseen days, then the number ──
    def _finalists(self, n=12, pool=None):
        """pool: the cleaned-up quants instead of the hall"""
        top = sorted(self.hall.values(), key=lambda v: -v[0])[:200] if pool is None else [v[:4] for v in pool]
        if self.tf_rule:                                          # (the Rust search does not know the timeframe rule: its quants are judged here)
            top = [v for v in top if self.realistic(v[1])]
        # owner 2026-12-05 (goals in strict order): after the gates, the goals' order on the ranked days decides (optimise.score) — the
        # search's own number only breaks ties; the fade aim keeps its own number
        st = O.score(np.array([self.S.judged(r) for _, _, r, _ in top]), self.goals, self.tg) if (O.STRICT and top and not self.fade_aim) else [0.0] * len(top)
        out = []
        for (f, s, r, where), sv in zip(top, st):
            ok_oos = self.oos_ok(r, self.cur, A.TOL_OOS)
            key = (self.goal_met(r), ok_oos, not self.fades_in(r), float(sv), f)
            if self.corr_on:                                       # the non-correlated finder: under the target first
                key = (self.corr_of(r) <= self.corr_t,) + key
            out.append((key, s, r, where))
        out.sort(key=lambda x: x[0], reverse=True)
        return out[:n]

    def _final(self, s, imp, extra_paths=()):
        """the genetic optimization's final grid (auto.Smart._final) on what is left of the budget — the quick tests count too"""
        ks = self.knobs(s, with_tp=True)
        ranked = self._rank(ks, imp)
        ex = [k for k in ranked if A.is_exit_side(k)][:2]
        fin = (ex + [k for k in ranked if k not in ex])[:6] or ks[:4]
        if not fin:
            raise Invalid("The quant found has no number to tune")
        bud = max(9, self.budget + self.clean_n - self.spent())
        n = A.alloc([imp.get(tuple(k["path"]), (0.01,))[0] for k in fin], bud, [A.cap_of(k) for k in fin])
        fin = fin[:len(n)]
        vals = []
        for k, m in zip(fin, n):
            st = None if k["kind"] == "tf" else A._nice(A.span_of(k["kind"], k["cur"]) / max(1, m - 1) / 2, A.unit_of(k["kind"], k["cur"]))
            vals.append(A.values_of(k, m, step=st))
        self.close(keep=True)                                      # (forked cores of a Python fallback: their memory back first)
        rep, last = self._grid(s, fin, vals, "Final · the winner's numbers, finer (the ranking you see)", final=True)
        self.note("fine", f"Final: the winner's numbers tuned — {math.prod(len(v) for v in vals):,} settings, the ranking below", items=[k["label"] for k in fin])
        return rep, last

    @staticmethod
    def _words(q):
        return {(side, A.term_text(q, t)) for c in q["cases"] for side in ("entry", "exit") for t in (c.get(side) or {}).get("terms") or []}

    def run(self):
        base0 = copy.deepcopy(self.job["base"])
        self.snap("Your quant now", base0, self.cur)
        self._keep(base0, self.cur, self.fit(base0, self.cur), "your quant")
        T = self.left()
        why = self._search_rust(T)
        if why is None:
            self.engine = "rust"                                   # (2026-12-25: no forked cores for the final steps — the quick tests run on Rust
            # threads; 16 cores of 1.1 – 1.4 GB each pushed the engine's memory to the disk and the final step read it back for 2 minutes)
            if self.best:
                self.snap("Best found by the search", self.best[1], self.best[2])
            self.note("explore", f"Explored, then refined the most different best quants step by step (going back a step when a way did not work): "
                      f"{self.tried():,} different quants of {self.spent():,} tried in {self.gens} generations — best {self._pct(self.best[0] if self.best else None)}")
        else:
            self.engine_why = why
            print(f"genmut: the Python search runs — the Rust search {why}", flush=True)
            self.slow_txt = A.SLOW_TXT
            T = self.left()
            # the bank's size from the engine's memory limit (not what happens to be free now): the same quant, seed and machine always
            # search the same way; fewer cores are forked when less is free (auto.Smart._fork)
            self.bank_bytes = int(min(4e9, max(3e8, 0.25 * (_mem_limit() - A.KEEP_MB))))
            self.close(keep=True)                                  # the cores forked again once the bank is in
            nb = self._bank(self.bank_bytes)
            self._fork()
            self.note("genes", f"Gene pool: {len(self.genes)} values to build conditions from ({sum(1 for g in self.genes if g.items[-1].get('type') == 'math')} "
                      f"ready-made formulas) — {nb} worked out at a time and shared by every core", items=sorted({g.group for g in self.genes}))
            self.explore(int(self.budget * SHARE["explore"]), T * TIME_SHARE["explore"])
            if self.best:
                self.snap("Best after exploring", self.best[1], self.best[2])
            self.note("explore", f"Explored: {len(self.seen):,} different quants in {self.gens} generations on {self.epochs} gene bank{'s' if self.epochs > 1 else ''} — "
                      f"best {self._pct(self.best[0] if self.best else None)}")
            n_before = self.spent()
            self.refine(int(self.budget * (SHARE["explore"] + SHARE["refine"])) - self.spent(), max(60.0, self.left() - 0.2 * T))
            self.note("refine", f"Refined the most different best quants step by step (going back a step when a way did not work): {self.spent() - n_before:,} more quants — "
                      f"best {self._pct(self.best[0] if self.best else None)}")
            try:
                self._clean_up(_Quants(self), {signature(v[1]): v[1] for v in self.hall.values()}, base0)
            except (Cancelled, Paused):
                raise
            except Exception as e:                                 # noqa: BLE001 — the search's own result stays as it is
                self._cleaned = []
                print(f"genmut: the clean-up was left out ({type(e).__name__}: {str(e)[:160]})", flush=True)
        fins = (self._finalists(pool=self._cleaned) if self._cleaned else []) or self._finalists()
        if not fins:
            raise Invalid("No quant with enough trades was found — give it a bigger budget or fewer days unseen")
        if not self.fade_aim and len(fins) > 1:                    # the first finalist that survives its worst year (engine/years.py)
            self.say("Checking each finalist's worst year")
            t0 = time.monotonic()
            k = years.choose(self.S, [f[1] for f in fins], lambda q: q)[0]
            self.tm["worst_year"] = time.monotonic() - t0
            if k:
                fins.insert(0, fins.pop(k))
                self.note("year", f"The finalist ranked {k + 1} was taken: the ones before it did worse in their worst year after slippage")
        (_, s, r, where) = fins[0]
        cl = next((v for v in self._cleaned if v[1] is s), None)
        s = tidy(copy.deepcopy(s))
        if cl:
            was, now_n, before = cl[4], cl[5], cl[6]
            gone = [f"{'Entry' if sd == 'entry' else 'Exit'}: {t}" for sd, t in sorted(self._words(before) - self._words(s))]
            self.clean = {"start": len(A.used_ids(base0)), "before": was, "after": now_n, "removed": gone}
            self.note("clean", (f"Clean-up: {len(gone)} condition{'' if len(gone) == 1 else 's'} that added nothing left out — {was} indicators became {now_n} "
                                if gone else f"Clean-up: every condition has a value, none left out — {now_n} indicators ")
                      + f"(your quant uses {self.clean['start']})", items=gone)
        self.snap("Cleaned up" if cl and cl[4] != cl[5] else "Best found", s, r)
        s, r, moved = self._move_lines(s, r)                       # (the index or its future: what each indicator reads, 2026-12-31)
        if moved:
            self.note("lines", f"Read on the better price line: {'; '.join(moved)}", items=moved)
            self.snap("Better price line", s, r)
        self.say("Tuning the winner's numbers")
        imp = self._feel(s, self.knobs(s), r, 1.0)
        rep, last = self._final(s, imp)
        if self.corr_on:
            self.corr_pick(rep)
        b = rep["summary"].get("robust") or rep["summary"].get("best")
        if b:
            q = O.apply(last["base"], last["knobs"], b["combo"])
            self.snap("Recommended", q, self.row(q))
        self.say("Checking the pick as an ordinary backtest")
        ver = self._verify(rep, last)
        if self.corr_on:                                           # the non-correlated finder: the pick against the references, and together
            self.corr_block(rep, O.apply(last["base"], last["knobs"], b["combo"]) if b else last["base"])
        for k in last["knobs"]:
            k["orig"] = A._orig_of(base0, last["base"], k["path"])
        w0, w1 = self._words(base0), self._words(last["base"])
        removed = [f"{'Entry' if sd == 'entry' else 'Exit'}: {t}" for sd, t in sorted(w0 - w1)]
        added = [f"{'Entry' if sd == 'entry' else 'Exit'}: {t}" for sd, t in sorted(w1 - w0)]
        rep["auto"] = {"base": last["base"], "knobs": last["knobs"], "nuf": bool(self.nuf), "steps": self.steps, "removed": removed, "dropped": [], "added": None, "exits": [],
                       "target": None, "budget": self.budget, "tested": self.used, "tested_alone": self.tested, "rounds": self.gens, "journey": self.journey,
                       "verified": ver, "changes": A._changes(base0, last["base"], last["knobs"]),
                       "mattered": sorted([[k["label"], round(float(imp[tuple(k["path"])][0]), 4), imp[tuple(k["path"])][1], k["cur"]]
                                           for k in self.knobs(last["base"]) if tuple(k["path"]) in imp], key=lambda x: -x[1])[:20],
                       "direction": A.direction(base0), "kind": A.kind_of(base0), "kind_text": A.KIND_TXT.get(A.kind_of(base0), ""), "built": [],
                       "aim": "fade" if self.fade_aim else "better", "focus": self.job.get("focus"), "must": self.must, "tf_rule": self.tf_rule}
        hall, shapes = [], set()
        for key, s2, r2, where2 in self._finalists(200):
            seen_as = (round(float(r2[2 * O.NF]), 0), int(r2[2 * O.NF + 1]), round(float(r2[2 * O.NF + O.FIELDS.index("max_dd")]), 0))   # the same result = the same quant
            if seen_as in shapes or len(hall) >= 10:
                continue
            shapes.add(seen_as)
            g = lambda part, k_: round(float(r2[part * O.NF + O.FIELDS.index(k_)]), 2)            # noqa: E731
            k0 = 1 if self.corr_on else 0
            hall.append({"quant": tidy(copy.deepcopy(s2)), "fit": round(key[k0 + 3], 4), "beats": bool(key[k0]), "whole": self.S.whole(r2), "corr": self.corr_of(r2), "oos_ok": bool(self.unseen_ok(r2, self.cur, A.TOL_OOS)), "found": where2,
                         "entry": [A.term_text(s2, t) for t in _terms(s2, 0, "entry")], "exit": [A.term_text(s2, t) for t in _terms(s2, 0, "exit")],
                         "profit": g(2, "profit"), "is_profit": g(0, "profit"), "oos_profit": g(1, "profit"), "max_dd": g(2, "max_dd"),
                         "kelly": g(2, "kelly"), "trades": int(r2[2 * O.NF + 1])})
        used_f = sorted({self.genes[self.br.by_id[x["id"]]].name for x in last["base"]["indicators"] if x["id"] in self.br.by_id})
        built = [x["name"] for x in last["base"]["indicators"] if x.get("type") == "math" and str(x["id"]).startswith("nf")]
        rep["genmut"] = {"generations": self.gens, "epochs": self.epochs, "genes": len(self.genes), "tried": self.tried(), "tested": self.tested,
                         "engine": self.engine, "engine_why": self.engine_why,
                         "hall": hall, "timeline": self.timeline[-400:], "genes_used": used_f, "added": added, "removed": removed,
                         "formulas": self.forms, "formulas_used": built, "more": self.more, **({"clean": self.clean} if self.clean else {})}
        rep["summary"]["auto_phases"] = {"load": round(self.load_s, 1), "total": round(time.monotonic() - self.t0, 1), "budget": self.budget,
                                         **{k: round(v, 1) for k, v in self.tm.items()}, "quick_n": self.tested, "clean_n": self.clean_n, "cores_used": self.pool_n,
                                         "bank_mb": round(self.bank_bytes / 1e6)}
        rep["summary"]["tested_all"] = self.spent()
        return rep


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, say=None):
    gm = GenMut(job, market, lot, progress, seconds, cores, keep, say)
    try:
        return gm.run()
    except Paused:
        # owner 2026-12-05 (pause): the search's journal kept for Resume — paused during the search (its journal up to the pause) or in the
        # final steps (the whole search's: replayed in seconds); paused while preparing: nothing to keep, Resume starts again
        if gm._journal:
            save_journal(job.get("_run_id"), gm._journal)
        A.save_journal(job.get("_run_id"), gm._jr)                 # (the final steps' rows and grids: replayed too)
        raise Paused(gm.tested) from None
    finally:
        gm.close()


def journal_path(run_id):
    from .sweep import work_dir
    return os.path.join(work_dir(), f"gm_run{run_id}.journal")


def save_journal(run_id, data):
    """a paused genetic mutation's journal → the work folder (kept by a restart; removed when the run is done or deleted)"""
    if not run_id or not data:
        return
    p = journal_path(run_id)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "wb") as f:
        f.write(data)
    os.replace(p + ".tmp", p)


def load_journal(run_id):
    try:
        with open(journal_path(run_id), "rb") as f:
            return f.read()
    except OSError:
        return None


def warm_need(base):
    """the warm-up the market is loaded with: the quant's own and the gene pool's (every gene needs at most WARM_MAX days)"""
    return max(A.warm_need(base), WARM_MAX)
