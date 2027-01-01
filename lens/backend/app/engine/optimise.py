"""Find the best settings of a quant — the optimiser (owner 2026-11-21: "the most important … I sit and test one by one … I need the
probability testing, or the repeater with different RSI values, like brute force, to get the best one — like the big hedge funds").

  · knobs: the numbers of the quant the person lets vary — indicator settings and candle intervals, the numbers in the entry / exit
    conditions, stop loss and take profit, the ITM / OTM step, the premium — each with its list of values
  · search: every combination (grid) when they are few; otherwise a genetic search — a population of settings, the better ones bred
    together (crossover) with small random changes (mutation), generation after generation, within a budget of tests
  · every setting is backtested once over the whole period (intraday: nothing is carried overnight, so a stretch of days has exactly that
    stretch's trades), but the ranking only ever looks at the first part (in-sample). The last part (out-of-sample, 30 % by default) stays
    unseen while choosing: it shows whether a winner holds up or was luck
  · walk-forward: the period in 5 pieces; for each of the last 4, the best setting on everything before it is traded on it — the way the
    settings would really have been chosen over time
  · Monte Carlo: the best setting's trades re-drawn 2,000 times in random order (with replacement): how likely a loss is, and how deep the
    drawdown can realistically go
  · which knobs matter: how much of the spread of the results each one explains (η², one-way analysis of variance)
  · the robust pick (owner 2026-11-24: "not more charts — a really meaningful way to identify the best one"): four checks the big quant
    shops use, each 0 – 1, averaged into a robustness score out of 100 — and the recommended setting is the most robust one among the top
    quarter by the person's goals:
      plateau      its ±1 neighbours on every knob are good too (a lone peak among poor neighbours is luck)
      walk-forward its profit rate on the unseen days against the ranked part, and in how many of the 4 later pieces it made money
      deflated Sharpe  the probability its Sharpe ratio is real after testing this many settings (Bailey & López de Prado 2014)
      consistency  how it did in 8 equal blocks of the ranked part — profitable blocks, and its standing in each
    and for the sweep as a whole the probability of backtest overfitting (PBO, by combinatorially symmetric cross-validation over the
    8 blocks: how often the best setting of half the blocks lands in the bottom half of the other half)
Illiquid trades never count (as on the result page's default).
"""
import copy
import gc
import io
import itertools
import json
import math
import multiprocessing as mp
import os
import time

import numpy as np

from . import core
from .cores import shut as shut_cores
from .indicators import TIMEFRAMES, warmup_days
from .metrics import kelly_score
from .sim import Cancelled, Paused, Run
from .strategy import Invalid, minute_of, normalize

TARGETS = ("smooth", "sharpe", "profit", "kelly", "ratio", "win_pct")
# the admin sets the real limits (Lens admin → Backtest data → Search limits: lens_limits); these are only the ceilings of the screen
GRID_MAX = 10_000_000
SMART_MAX = 10_000_000
FIELDS = ("profit", "trades", "win_pct", "sharpe", "max_dd", "kelly", "ratio", "smooth", "best_day", "skew", "kurt")
NF = len(FIELDS)
DICT_MAX = int(os.environ.get("LENS_SWEEP_DICT", "200000"))       # a sweep above this many settings keeps its rows in the store only
UI_ROWS = 20_000                         # settings sent to the screen for the two-number grid (the best ones)
WATCH = 1800                             # seconds without any answer from a search's cores: one stopped (test_many)
# goals in priority order (owner 2026-11-24: "multi-select with priority — steady growth, less drawdown, more profit, good Kelly, good Sharpe,
# fewer trades"): each setting's standing among all the settings tested (0 – 1, its percentile) for every goal, weighted by the order —
# with n goals the 1st weighs n, the 2nd n − 1 … (3 goals: 50 % · 33 % · 17 %) — makes one score out of 100
GOALS = {"smooth": ("smooth", 1), "drawdown": ("max_dd", -1), "profit": ("profit", 1), "kelly": ("kelly", 1), "sharpe": ("sharpe", 1),
         "trades": ("trades", -1), "win": ("win_pct", 1), "ratio": ("ratio", 1)}


def targets(job):
    """owner 2026-12-15 ("if i choose the less trades … the option to bring the trades count … same for the kelly"): the optional goal
    targets — "trades around N" (with Fewer trades) and "Kelly at least K" (with Good Kelly); none given = exactly as before"""
    t, g = job.get("goal_targets") or {}, set(job.get("goals") or [])
    n, k = t.get("trades"), t.get("kelly")
    return {**({"trades": float(n)} if n and "trades" in g else {}), **({"kelly": float(k)} if k is not None and "kelly" in g else {})}


def gcol(block, g, tg=None):
    """a goal's column, higher = better: "trades around N" = −|trades − N| ÷ N (the closer the better); "Kelly at least K": −∞ below K"""
    f, sign = GOALS[g]
    x = np.asarray(block[:, FIELDS.index(f)], np.float64)
    x = -np.abs(x - tg["trades"]) / tg["trades"] if (tg and g == "trades" and "trades" in tg) else sign * x
    if tg and "kelly" in tg:
        x = np.where(np.asarray(block[:, FIELDS.index("kelly")], np.float64) >= tg["kelly"], x, -np.inf)
    return x


def _below(block, tg):
    """the settings under "Kelly at least K" (not ranked: their ranking number is 0)"""
    if not tg or "kelly" not in tg:
        return None
    return ~(np.asarray(block[:, FIELDS.index("kelly")], np.float64) >= tg["kelly"])


FOCUS = ("trades", "drawdown", "profit", "kelly")                  # the one number to improve (job["focus"])
FOCUS_TOL = 0.02                                                   # … while profit, Kelly and the worst fall each stay within 2 % of now


def beat(focus, P, K, D, T, c):
    """better than now: the plain rule (more profit, Kelly as good, worst fall as small) or, with a focus, that one number better and the
    others kept within FOCUS_TOL (c = the quant now's (profit, kelly, max_dd, trades)); works on numbers and on numpy arrays alike"""
    cP, cK, cD, cT = c
    if not focus:
        return (P > cP) & (K >= cK) & (D <= cD)
    t = FOCUS_TOL
    kP, kK, kD = P >= cP - t * abs(cP), K >= cK - t * abs(cK), D <= cD + t * abs(cD)
    if focus == "profit":
        return (P > cP) & kK & kD
    if focus == "kelly":
        return (K > cK) & kP & kD
    if focus == "drawdown":
        return (D < cD) & kP & kK
    return (T < cT) & kP & kK & kD


# owner 2026-12-27 ("if I choose more profit at the top and good Kelly, fewer trades, less drawdown at the bottom, I need more profit WITH the
# higher Kelly, fewer trades and less drawdown — interconnect both"): with a focus, the ticked goals (job["must"]) are conditions — each one
# better than the quant now too; everything not ticked is still kept within FOCUS_TOL
GOAL_SAY = {"smooth": "steadier growth", "drawdown": "a smaller worst fall", "profit": "more profit", "kelly": "a higher Kelly", "sharpe": "a higher Sharpe ratio",
            "trades": "fewer trades", "win": "more winning trades", "ratio": "more profit for its worst fall"}


def musts(job):
    """the conditions of a focus run, in the order ticked (none without a focus)"""
    if job.get("focus") not in FOCUS:
        return []
    return [g for g in dict.fromkeys(job.get("must") or []) if g in GOALS and g != job["focus"]]


def met(g, get, now, tg=None):
    """one condition met: goal g better than now — with a number typed for it, that number reached ("trades around N": within 10 % of N, or
    nearer to it than now; "Kelly at least K")"""
    f, sign = GOALS[g]
    a, b, tg = get(f), now(f), tg or {}
    if g == "trades" and "trades" in tg:
        n = tg["trades"]
        return (abs(a - n) <= 0.1 * n) | (abs(a - n) < abs(b - n))
    if g == "kelly" and "kelly" in tg:
        return a >= tg["kelly"]
    return sign * a > sign * b


def wins(focus, must, get, now, tg=None):
    """better than now (beat) and every condition met: get / now give a number by its field name — numbers and numpy arrays alike"""
    ok = beat(focus, *(get(k) for k in ("profit", "kelly", "max_dd", "trades")), tuple(now(k) for k in ("profit", "kelly", "max_dd", "trades")))
    for g in (must or []) if focus else []:
        ok = ok & met(g, get, now, tg)
    return ok


def behind(focus, must, get, now, tg=None):
    """how far from passing (0 = passes): each thing asked for that is missed costs a step of 0.15 and more the further it is, as a share of
    the quant now — the "closest" setting shown when none passes"""
    asked = {focus or "profit": 0.0, **{g: 0.0 for g in (must or [])}}
    for g in ("profit", "kelly", "drawdown"):
        asked.setdefault(g, FOCUS_TOL if focus else 0.0)
    out = 0.0
    for g, tol in asked.items():
        f, sign = GOALS[g]
        a, b = np.asarray(get(f), float), float(now(f))
        if tol or (not focus and g != "profit"):                   # only to be kept
            ok, gap = sign * a >= sign * b - tol * abs(b), sign * (b - a)
        elif g == "trades" and "trades" in (tg or {}):
            ok, gap = met(g, get, now, tg), np.abs(a - tg["trades"]) - abs(b - tg["trades"])
        else:
            ok, gap = met(g, get, now, tg), sign * (((tg or {}).get("kelly", b) if g == "kelly" else b) - a)
        out = out + np.where(ok, 0.0, 0.15 + np.clip(gap / max(abs(b), 1e-6), 0.0, 1.0))
    return out


def weights(goals):
    n = len(goals)
    return [(n - k) / (n * (n + 1) / 2) for k in range(n)]


# round 57 (owner 2026-11-28: "increase the speed of the reporting … it should scale"): the report's heavy steps on every core
# (core/src/rep.rs) — numpy's own numbers (report_cmp / rep_cmp: the same report); LENS_REP_RUST=0 = numpy, the reference
REP_RUST = os.environ.get("LENS_REP_RUST", "1") != "0"


def _rep():
    return REP_RUST and core.LIB is not None


def pct(x):
    """each value's standing among all of them, 0 (worst) – 1 (best); ties share their average place"""
    if _rep():
        return core.pct(x)
    if len(x) < 2:
        return np.ones(len(x))
    order = np.argsort(x, kind="stable")
    r = np.empty(len(x))
    r[order] = np.arange(len(x))
    _, inv, cnt = np.unique(x, return_inverse=True, return_counts=True)
    r = (np.bincount(inv, weights=r) / cnt)[inv]
    return r / (len(x) - 1)


def _trace(what):
    """LENS_TRACE=1: the process's memory at a step of the report (finding the peak of a large search)"""
    if os.environ.get("LENS_TRACE"):
        try:
            st = {x.split(":")[0]: int(x.split()[1]) / 1e6 for x in open("/proc/self/status") if x.startswith(("RssAnon", "RssFile", "VmHWM"))}
            print(f"TRACE {time.strftime('%H:%M:%S')} {what}: own memory {st.get('RssAnon', 0):.2f} GB · file pages {st.get('RssFile', 0):.2f} GB · "
                  f"peak {st.get('VmHWM', 0):.2f} GB", flush=True)
        except (OSError, StopIteration):
            pass


# round 68 (owner 2026-12-04: "the unseen part is not steady … it was flat"): the bench jobs' every setting (copy-38's exit, BN 3N's legs, a NIFTY
# RSI quant) — the top 10 % by the goals alone earned ₹30,270 / 39,976 / 42,698 on the unseen days, with a quarter for the ranked days' Sharpe
# ₹38,397 / 41,323 / 42,765 (a steady daily edge carries on; on copy-38 the goals alone even ranked against the unseen days). LENS_STEADY=0: off
STEADY = os.environ.get("LENS_STEADY", "1") != "0"
# round 68 (owner 2026-12-04: "which is best for my research … go with that"): "Only better than now", "Still strong lately" and every choice
# the smart optimizer / the genetic mutation makes read the ranked days only (before: the whole period and its last 20 %, which hold the
# unseen days) — the unseen days are then a clean test, shown as they are. LENS_HONEST=0: as before
HONEST = os.environ.get("LENS_HONEST", "1") != "0"


# owner 2026-12-05 ("Steady growth · less drawdown · more profit — the hierarchy, not sure it works, make it work properly"; chosen: strict order
# with a small band): goal 1 decides; only settings within 5 % of the best on goal 1 are told apart by goal 2 (again in 5 % bands), then
# goal 3 by its value; the Sharpe ratio only breaks exact ties. Before (LENS_STRICT=0): the goals' standings weighed 50 / 33 / 17 % and a
# quarter the Sharpe's — a setting could rank first without being near the best on goal 1
STRICT = os.environ.get("LENS_STRICT", "1") != "0"
BAND = 0.05


def strict_keys(block, goals, tg=None):
    """the sort keys of the strict order (lower = better): per goal but the last its band step (0 = within 5 % of the best of the settings
    alike on every goal before it), the last goal's value, then the Sharpe ratio"""
    n = len(block)
    xs = []
    for g in goals:
        x = gcol(block, g, tg)
        xs.append(np.where(np.isfinite(x), x, -np.inf))
    sh = np.asarray(block[:, FIELDS.index("sharpe")], np.float64)
    keys, grp = [], np.zeros(n, np.int64)
    for k, x in enumerate(xs):
        if k == len(xs) - 1:
            keys.append(-x)
            break
        best = np.full(int(grp.max()) + 1 if n else 0, -np.inf)
        np.maximum.at(best, grp, x)                                 # (the best of each group of settings alike so far)
        best = best[grp]
        width = BAND * np.abs(best)
        with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
            t = np.floor((best - x) / np.where(width > 0, width, 1.0))
        t = np.where(width > 0, t, np.where(x >= best, 0.0, 1.0))  # (a best of exactly 0: equal to it, or not)
        t = np.where(np.isfinite(x), np.minimum(t, 1e6), 2e6)
        t = np.where(np.isfinite(best), t, 0.0)                    # (no number at all in the group: all alike)
        keys.append(t)
        _, grp = np.unique(grp * 4_000_003 + t.astype(np.int64), return_inverse=True)
        grp = grp.astype(np.int64)
    keys.append(-np.where(np.isfinite(sh), sh, -np.inf))
    return keys


def score_strict(block, goals, rust=None, tg=None):
    """the strict order as the ranking number: 100 = first … 0 = last; settings equal on every key share their place. On the Rust core
    (rep.rs lc_strict, the same float steps — rep_unit / strict_cmp check it equals this numpy reference); rust=False: numpy"""
    n = len(block)
    if n == 0:
        return np.zeros(0)
    if n == 1:
        return np.array([100.0])
    if (_rep() if rust is None else rust) and hasattr(core.LIB, "lc_strict"):
        xs = []
        for g in goals:
            x = gcol(block, g, tg)
            xs.append(np.where(np.isfinite(x), x, -np.inf))
        r = core.strict_place(xs, np.asarray(block[:, FIELDS.index("sharpe")], np.float64), BAND)
        return np.round(100 * (1 - r / (n - 1)), 1)
    keys = strict_keys(block, goals, tg)
    order = np.lexsort(keys[::-1])                                 # (np.lexsort: its last key is the first)
    new = np.zeros(n, bool)
    new[0] = True
    for k in keys:
        ks = k[order]
        new[1:] |= ks[1:] != ks[:-1]
    start = np.flatnonzero(new)
    cnt = np.diff(np.append(start, n))
    place = start + (cnt - 1) / 2.0
    r = np.empty(n)
    r[order] = place[np.cumsum(new) - 1]
    return np.round(100 * (1 - r / (n - 1)), 1)


def score(block, goals, tg=None):
    """the ranking number (0 – 100) of rows of numbers (each row: FIELDS): the goals in strict order (above); LENS_STRICT=0: the goals'
    standings in their order — 75 %, and 25 % the standing of the Sharpe ratio (a steady daily edge). tg: the goal targets (targets())"""
    if STRICT and goals:
        out = score_strict(block, goals, tg=tg)
    else:
        out = np.zeros(len(block))
        for w, g in zip(weights(goals), goals):
            out += w * pct(gcol(block, g, tg))
        if STEADY:
            out = 0.75 * out + 0.25 * pct(block[:, FIELDS.index("sharpe")])
        out = np.round(100 * out, 1)
    lo = _below(block, tg)
    if lo is not None and len(out):
        out = np.where(lo, 0.0, out)
    return out
MC_SAMPLES = 2000
BLOCKS = 8                                # the ranked part in this many blocks: consistency and the PBO (C(8, 4) = 70 splits)
EULER = 0.5772156649015329


def _cdf(x):
    return 0.5 * (1 + np.vectorize(math.erf)(np.asarray(x, float) / math.sqrt(2)))


def _ppf(p):
    """the standard normal quantile (Acklam's rational approximation, |error| < 1.2e-9)"""
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    p = min(max(p, 1e-12), 1 - 1e-12)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
TOP_CURVES = 25                           # the top settings whose whole curves are kept: the comparison chart (owner 2026-11-28)
# every ranking row's P&L line (owner 2026-11-28: "only the first page of the ranking table has the P&L line — I found it while sorting"):
# the curves of the top settings (all of them on the Rust sweep: ~1 ms a setting; else as many as fit LINE_SECONDS), each at most
# LINE_POINTS points (the line is 132 px wide: every k-th traded day + the highest and the lowest)
LINE_POINTS = 240
LINE_SECONDS = 25.0


def M_col(M, k):
    """column k of a matrix of rows — or of the sweep's store (sweep.Cols: read once, kept)"""
    return M.col(k) if hasattr(M, "col") else np.asarray(M[:, k], np.float64)

INT_PARAMS = ("period", "fast", "slow", "signal", "shift", "days", "di_length", "adx_smoothing", "length", "atr_length", "amplitude", "conversion",
              "base", "span", "displacement", "k_period", "k_smooth", "d_period", "rsi_period", "stoch_period")


class TimeUp(Exception):
    pass


# ── the knobs ──
def _at(s, path):
    node = s
    for p in path:
        node = node[p]
    return node


def _repoint(o, old, new):
    """an operand (and the math inside it) that reads indicator `old` reads `new` instead"""
    if o.get("ind") == old:
        o["ind"] = new
    if "math" in o:
        _repoint(o["math"][0], old, new)
        _repoint(o["math"][2], old, new)


def split_scope(base, knobs):
    """owner 2026-11-24: "the same indicator may be set for the entry and not for the exit": a setting of an indicator used in both can vary
    for the entry only (or the exit only) — that side gets its own copy of the indicator ("RSI 14 (exit)"), its conditions read the copy,
    and the knob points at the copy. Math / Previous value items keep reading the original. Returns (the quant to search, the knobs)."""
    s, out, made = copy.deepcopy(base), [], {}
    ids = {x.get("id") for x in s.get("indicators") or []}
    for k in knobs:
        k = dict(k)
        scope, path = k.pop("scope", "both") or "both", list(k["path"])
        if scope in ("entry", "exit") and len(path) >= 3 and path[0] == "indicators" and isinstance(path[1], int) and 0 <= path[1] < len(s["indicators"]):
            key = (path[1], scope)
            if key not in made:
                src = s["indicators"][path[1]]
                cp = copy.deepcopy(src)
                nid, n = f"{src['id']}_{scope}"[:36], 2
                while nid in ids:
                    nid, n = f"{src['id']}_{scope}{n}"[:36], n + 1
                ids.add(nid)
                cp.update(id=nid, name=f"{src.get('name') or src['id']} ({scope})"[:30])
                s["indicators"].append(cp)
                made[key] = len(s["indicators"]) - 1
                for c in s.get("cases") or []:
                    for t in (c.get(scope) or {}).get("terms") or []:
                        _repoint(t.get("left") or {}, src["id"], nid)
                        _repoint(t.get("right") or {}, src["id"], nid)
            path[1] = made[key]
            k["label"] = f"{k.get('label') or ''} ({scope} only)"[:80]
        out.append({**k, "path": path})
    return s, out


def knob_path(path):
    """True for a number of a quant the search may vary. Owner 2026-11-24: besides the indicators, the levels and the legs' stop loss /
    take profit / strike — the trailing stop (X, Y, Book profit P1 / P2), the re-entries, the trade's and the day's targets, the positional
    days and the adjustments' levels; a knob's "also" = more numbers that take the same value (the other leg of a straddle / strangle)"""
    P = lambda i, *names: len(path) > i and path[i] in names                                      # noqa: E731
    I = lambda i: len(path) > i and isinstance(path[i], int) and not isinstance(path[i], bool)    # noqa: E731
    leg = len(path) >= 5 and P(0, "cases") and I(1) and P(2, "legs") and I(3)
    n = len(path)
    return ((n == 4 and P(0, "indicators") and I(1) and P(2, "params") and isinstance(path[3], str))
            or (n == 5 and P(0, "indicators") and I(1) and path[2:4] == ["option", "strike"] and P(4, "n", "premium"))
            or (n == 3 and P(0, "indicators") and I(1) and P(2, "tf"))
            or (n == 7 and P(0, "cases") and I(1) and P(2, "entry", "exit") and P(3, "terms") and I(4) and P(5, "left", "right") and P(6, "num", "time", "out"))
            # a level inside a condition's Signal (2026-12-01, the genetic mutation on the sweep: a switchable condition slot)
            or (n == 11 and P(0, "cases") and I(1) and P(2, "entry", "exit") and P(3, "terms") and I(4) and P(5, "left") and P(6, "cond")
                and P(7, "terms") and I(8) and P(9, "left", "right") and P(10, "num"))
            or (n == 6 and leg and P(4, "sl", "tp") and P(5, "value"))
            or (n == 6 and leg and P(4, "strike") and P(5, "n", "premium"))
            or (n == 6 and leg and P(4, "trail") and P(5, "x", "y"))
            or (n == 6 and leg and P(4, "reentry") and P(5, "times"))
            or (n == 7 and leg and P(4, "trail") and P(5, "book") and P(6, "p1", "p2"))
            or (n == 5 and P(0, "cases") and I(1) and P(2, "targets") and P(3, "sl", "tp") and P(4, "value"))
            or (n == 3 and P(0, "options") and ((P(1, "daily") and P(2, "sl", "tp")) or (P(1, "positional") and P(2, "days_before"))))
            or (n == 9 and P(0, "cases") and I(1) and P(2, "adjustments") and I(3) and P(4, "when") and P(5, "terms") and I(6)
                and P(7, "left", "right") and P(8, "num", "time", "out"))
            # the stop loss / take profit / trailing of a leg an adjustment opens (2026-12-15, the Adjustment Research: engine/adjres.py)
            or (n == 9 and P(0, "cases") and I(1) and P(2, "adjustments") and I(3) and P(4, "actions") and I(5) and P(6, "leg")
                and ((P(7, "sl", "tp") and P(8, "value")) or (P(7, "trail") and P(8, "x", "y"))))
            # (owner 2026-12-20) an adjustment leg's book profit P1 / P2, and a number / time inside a Signal item ("iteration inside the signal")
            or (n == 10 and P(0, "cases") and I(1) and P(2, "adjustments") and I(3) and P(4, "actions") and I(5) and P(6, "leg")
                and P(7, "trail") and P(8, "book") and P(9, "p1", "p2"))
            or (n == 7 and P(0, "indicators") and I(1) and P(2, "cond") and P(3, "terms") and I(4) and P(5, "left", "right") and P(6, "num", "time")))


# a CPR level read by a condition as a knob (owner 2026-11-28: "bring the CPR levels for the optimization"): its values are level names —
# the condition reads R1, or R2, or TC … of the same CPR. The sweep takes it as one more variant of that CPR (sweep.Plan: a virtual output)
CPR_LEVELS = ("s4", "s3", "s2", "s1", "bc", "pivot", "tc", "r1", "r2", "r3", "r4")


def _level_knob(base, path, raw, name):
    """a level knob checked: the condition reads a CPR, the values are its levels (in order low → high); → the values"""
    try:
        o = _at(base, path[:-1])
        ind = next(x for x in base["indicators"] if x["id"] == o["ind"])
    except (KeyError, IndexError, TypeError, StopIteration):
        raise Invalid(f"'{name}' is not a CPR level this quant reads") from None
    if ind.get("type") != "cpr" or o.get("out") not in CPR_LEVELS:
        raise Invalid(f"'{name}' is not a CPR level this quant reads")
    vals = {str(v).lower() for v in raw}
    if not vals <= set(CPR_LEVELS):
        raise Invalid(f"{name}: CPR levels are {', '.join(x.upper() if len(x) == 2 else x.title() for x in CPR_LEVELS)}")
    return [x for x in CPR_LEVELS if x in vals]


# a fixed time in a condition as a knob (owner 2026-11-28: "add the time of day in the manual optimization … from 09:15 to 3:30"): its values
# are the minutes of the session (0 = 09:15 … 375 = 15:30) — the very number strategy.normalize makes of "HH:MM", so the sweep's slots and
# its checks see the knob's own value; apply writes them back as "HH:MM"
def hhmm(m, ses=None):
    """minute of the session → "HH:MM" (ses: the quant's market — NSE opens 09:15, MCX 09:00)"""
    from ..session import NSE
    m = int(m) + (ses or NSE)["open_min"]
    if (ses or NSE)["n"] == 1440:                                 # (Delta's day runs over midnight)
        m %= 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _is_hhmm(x, ses=None):
    try:
        minute_of(x, "", ses)
        return True
    except Invalid:
        return False


def add_missing(base, knobs):
    """numbers the quant does not have yet (owner 2026-12-24: "bring all the legs … even if there is no value, bring it in the manual
    optimization to find the best combination"): a leg's stop loss / take profit (%), its trailing X / Y (%), an adjustment leg's, the trade's
    stop loss / take profit (₹) and the day's (₹). A knob with create=True whose setting is missing gets it in a COPY of the quant (the first
    value; trailing: X the largest, Y the smallest of theirs, the one not chosen half / twice the other) — every combination then has it; the
    quant itself stays the "now" it is compared with (job["cur_base"]). → (the copy, the knobs, each created one marked orig None / created)"""
    s = copy.deepcopy(base)
    out, trails = [], {}
    for k in knobs:
        k = dict(k)
        if not k.pop("create", False):
            out.append(k)
            continue
        path = list(k["path"])
        try:
            vals = [float(v) for v in k["values"]]
        except (TypeError, ValueError):
            raise Invalid(f"{k.get('label') or 'a number'}: numbers only") from None
        if not vals or not knob_path(path) or path[-1] not in ("value", "x", "y", "sl", "tp"):
            raise Invalid(f"'{k.get('label') or '.'.join(map(str, path))}' cannot be added to the quant")
        try:
            _at(s, path)
            out.append(k)                                         # it is there already: an ordinary knob
            continue
        except (KeyError, IndexError, TypeError):
            pass
        try:
            if path[-1] == "value" and path[-2] in ("sl", "tp") and "targets" in path:          # the trade's stop loss / take profit (₹)
                _at(s, path[:-3]).setdefault("targets", {})[path[-2]] = {"unit": "rs", "value": min(vals)}
            elif path[-1] == "value" and path[-2] in ("sl", "tp"):                               # a leg's (or an adjustment leg's) stop loss / take profit (%)
                _at(s, path[:-2])[path[-2]] = {"unit": "pct", "value": min(vals)}
            elif path[-1] in ("x", "y") and path[-2] == "trail":
                trails.setdefault(json.dumps(path[:-2]), {})[path[-1]] = vals
            elif path[:2] == ["options", "daily"]:                                               # the day's stop loss / take profit (₹)
                s.setdefault("options", {}).setdefault("daily", {})[path[-1]] = min(vals)
            else:
                raise Invalid(f"'{k.get('label')}' cannot be added to the quant")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise Invalid(f"'{k.get('label') or '.'.join(map(str, path))}' is not a leg of this quant") from None
        for a in k.get("also") or []:                             # a straddle's other leg gets the same
            try:
                _at(s, a)
            except (KeyError, IndexError, TypeError):
                if a[-2] == "trail":
                    trails.setdefault(json.dumps(a[:-2]), {})[a[-1]] = vals
                elif a[-1] == "value":
                    _at(s, a[:-2])[a[-2]] = {"unit": "pct", "value": min(vals)}
        out.append({**k, "orig": None, "created": True})
    for leg_path, t in trails.items():
        xs, ys = t.get("x"), t.get("y")
        x = max(xs) if xs else round(2 * max(ys), 2)
        y = min(ys) if ys else round(min(xs) / 2, 2)
        if y > x:
            raise Invalid("Trailing: the stop moves Y % must not be above every X % move — lower Y or raise X")
        _at(s, json.loads(leg_path))["trail"] = {"x": x, "y": y}
    if s != base:
        try:
            normalize(s)
        except Invalid as e:
            raise Invalid(f"{e} (with the numbers added for the search — e.g. a trailing stop loss needs the leg's stop loss: tick that too)") from None
    return (s if s != base else base), out


def check_knobs(base, knobs):
    """the knobs as the engine uses them (paths that exist in the quant, clean sorted values) — raises Invalid in plain words"""
    from ..session import of as session_of
    ses = session_of(base.get("index"))                           # (its times on its own market: NSE 09:15 – 15:30 · MCX 09:00 – 23:55)
    out = []
    for k in knobs:
        path = list(k["path"])
        also = [list(a) for a in k.get("also") or []]
        name = k.get("label") or ".".join(map(str, path))
        if path[-1] == "out" and knob_path(path):                  # a CPR level (strings)
            if also:
                raise Invalid(f"{name}: a CPR level varies alone")
            out.append({"path": path, "values": _level_knob(base, path, k["values"], name), "label": str(k.get("label") or ".".join(map(str, path)))[:80]})
            continue
        try:
            vals = sorted({float(v) for v in k["values"]})
        except (TypeError, ValueError):
            raise Invalid(f"{name}: numbers only") from None
        ok = knob_path(path) and all(knob_path(a) and a[-1] == path[-1] and a[0] == path[0] for a in also)
        try:
            cur = [_at(base, p) for p in [path, *also]] if ok else [None]
        except (KeyError, IndexError, TypeError):
            cur = [None]
        last = path[-1]
        if not ok or (any(not isinstance(x, str) or not _is_hhmm(x, ses) for x in cur) if last == "time"
                      else any(not isinstance(x, (int, float)) or isinstance(x, bool) for x in cur)):
            raise Invalid(f"'{name}' is not a {'time' if last == 'time' else 'number'} this quant has")
        if last == "time":
            if any(v != int(v) or not 0 <= v <= ses["n"] for v in vals):
                raise Invalid(f"{name}: times {ses['open']} – {ses['close']}, whole minutes")
            vals = [int(v) for v in vals]
        elif last == "tf":
            if any(v not in TIMEFRAMES for v in vals):
                raise Invalid(f"{name}: candle intervals are {', '.join(map(str, TIMEFRAMES))} minutes")
            vals = [int(v) for v in vals]
        elif last == "n":
            if any(v != int(v) or not 1 <= v <= 20 for v in vals):
                raise Invalid(f"{name}: ITM / OTM steps are whole numbers 1 – 20")
            vals = [int(v) for v in vals]
        elif path[0] == "indicators" and path[2] not in ("option", "cond"):     # (a Signal's level may be negative: Williams %R −16)
            if any(not 0 <= v <= 100_000 for v in vals):
                raise Invalid(f"{name}: settings are 0 – 1,00,000")
            if last in INT_PARAMS:
                if any(v != int(v) or v < 1 for v in vals):
                    raise Invalid(f"{name}: whole numbers from 1")
                vals = [int(v) for v in vals]
        elif last == "times":
            if any(v != int(v) or not 1 <= v <= 10 for v in vals):
                raise Invalid(f"{name}: re-entries 1 – 10 times")
            vals = [int(v) for v in vals]
        elif last == "days_before":
            if any(v != int(v) or not 0 <= v <= 20 for v in vals):
                raise Invalid(f"{name}: whole trading days 0 – 20")
            vals = [int(v) for v in vals]
        elif last == "p2" and any(v < 0 for v in vals):
            raise Invalid(f"{name}: from 0")
        elif last in ("value", "premium", "x", "y", "p1", "sl", "tp") and any(v <= 0 for v in vals):
            raise Invalid(f"{name}: values above 0")
        out.append({"path": path, "values": vals, "label": str(k.get("label") or ".".join(map(str, path)))[:80], **({"also": also} if also else {}),
                    **({"orig": None, "created": True} if k.get("created") else {})})
    if len({json.dumps(p) for k in out for p in [k["path"], *k.get("also", [])]}) != sum(1 + len(k.get("also", [])) for k in out):
        raise Invalid("The same number is chosen twice")
    return out


def apply(base, knobs, combo):
    from ..session import of as session_of
    s = copy.deepcopy(base)
    ses = session_of(base.get("index"))
    for k, i in zip(knobs, combo):
        for p in [k["path"], *k.get("also", [])]:
            _at(s, p[:-1])[p[-1]] = hhmm(k["values"][i], ses) if p[-1] == "time" else k["values"][i]
    return s


def max_warm(base, knobs):
    """the longest warm-up any combination needs (so every setting trades the same days)"""
    from ..session import of as session_of
    s = normalize(base)
    need = s["warmup"]["days"]
    for i, ind in enumerate(base.get("indicators") or []):
        mine = [k for k in knobs if k["path"][0] == "indicators" and k["path"][1] == i]
        for vals in itertools.product(*[k["values"] for k in mine]):
            x = copy.deepcopy(ind)
            for k, v in zip(mine, vals):
                _at(x, k["path"][2:-1])[k["path"][-1]] = v
            try:
                need = max(need, warmup_days({**x, "params": {**x.get("params", {})}, "tf": int(x.get("tf", 1))}, session_of(base.get("index"))["n"]))
            except (KeyError, ValueError, TypeError):
                pass
    return need


# ── numbers of a stretch of days ──
def _corr_line(cum):
    """np.corrcoef(np.arange(D), cum)[0, 1] — how straight the profit curve rises — with exactly rounded sums (round 54): np.corrcoef's dot
    product goes through BLAS, whose order of adding differs between computers (the laptop's x86 and the server's ARM gave different last
    digits); the Rust core (stats.rs corr_line) works it out the same way, so both give the same number everywhere"""
    D = len(cum)
    x = np.arange(D, dtype=np.float64)
    dx, dy = x - x.mean(), cum - cum.mean()
    f = np.true_divide(1, D - 1)
    c00, c11, c01 = math.fsum(dx * dx) * f, math.fsum(dy * dy) * f, math.fsum(dx * dy) * f
    r = float(c01 / math.sqrt(c00) / math.sqrt(c11))             # a Python float, as np.corrcoef's float() was: round() below is then
    return 1.0 if r > 1.0 else -1.0 if r < -1.0 else r          # Python's own (numpy's round of an np.float64 splits ties differently)


def numbers(di, pnl, lo, hi):
    """the result numbers of the trades on run days lo … hi − 1 (di = each trade's run-day index); the same rules as metrics.py"""
    m = (di >= lo) & (di < hi)
    p, d = pnl[m], di[m] - lo
    n, D = len(p), max(1, hi - lo)
    daily = np.bincount(d, weights=p, minlength=D) if n else np.zeros(D)
    curve = np.concatenate([[0.0], np.cumsum(daily)])
    dd = float((np.maximum.accumulate(curve) - curve).max())
    win = p > 0
    W = float(win.mean()) if n else 0.0
    aw = float(p[win].mean()) if win.any() else 0.0
    al = float(-p[~win].mean()) if (~win).any() else 0.0
    sd = float(daily.std(ddof=1)) if D > 1 else 0.0
    profit = float(p.sum())
    # smooth growth (owner 2026-11-24: "the steady growth, not one day's jump and silent the other days"): how straight the profit curve
    # rises — R² of a line through the cumulative daily profit, 0 – 100 — cut down when the best single day made over a third of the profit
    cum = np.cumsum(daily)
    r = _corr_line(cum) if D >= 3 and cum.std() > 0 else 0.0
    share = float(daily.max()) / profit if profit > 0 else 1.0
    smooth = 100 * r * r * min(1.0, (1 / 3) / share) if profit > 0 and r > 0 else (-100 * r * r if r < 0 else 0.0)
    sd0 = float(daily.std())                                         # the shape of the daily returns, for the deflated Sharpe ratio
    z = (daily - daily.mean()) / sd0 if sd0 > 0 else None
    skew, kurt = (float((z ** 3).mean()), float((z ** 4).mean())) if z is not None else (0.0, 3.0)
    return {"profit": round(profit, 2), "trades": int(n), "win_pct": round(W * 100, 2), "sharpe": round(float(daily.mean()) / sd * math.sqrt(252), 2) if sd > 0 else 0.0,
            "max_dd": round(dd, 2), "kelly": kelly_score(W, aw, al), "ratio": round(profit / max(dd, abs(profit) * 0.05, 1.0), 2),
            "smooth": round(smooth, 1), "best_day": round(100 * share, 1) if profit > 0 else 0.0, "skew": round(skew, 3), "kurt": round(kurt, 3)}


vec = lambda n: [n[f] for f in FIELDS]
dic = lambda a: {f: (int(v) if f == "trades" else round(float(v), 2)) for f, v in zip(FIELDS, a)}


def holds(i_s, o_s):
    """a winner holds up when it also made money on the unseen days, with at least half its in-sample steadiness"""
    return bool(o_s["trades"] >= 3 and o_s["profit"] > 0 and (i_s["sharpe"] <= 0 or o_s["sharpe"] >= 0.5 * i_s["sharpe"]))


class _Cache(dict):
    """computed indicators shared by the tests (only a knob of that indicator changes them). The quant's own indicators are pinned (worked
    out once, before the cores split, shared by them); the settings' new ones are kept up to ~300 MB, the oldest going first.
    Owner 2026-11-26 ("why does O422 take so long"): with 46 indicators over five years of minutes the quant alone was over 300 MB — the
    oldest out first were its own, so every setting worked out ~31 indicators again: 9 s a setting instead of ~1 s.
    Round 53: nothing goes before pin() — the quant's own run keeps every indicator it works out, whatever their size (at a 150 MB limit
    copy-38's own did not fit and every setting worked out 24 of them again: 1.3 s instead of 9 ms); the limit is for the settings' new ones"""
    LIMIT = 150e6                                             # a core (round 53: 16 cores × this stay inside the engine's share; a grid needs ~30 MB)

    def __init__(self):
        super().__init__()
        self.bytes, self.pinned = 0, None                         # None: the quant's own run, before pin() — nothing is let go
        self.picks = {}                                           # sim.Run.open_leg: each entry minute's contract and price (exact reuse)

    def pin(self):
        """what is in now stays (the quant's own indicators)"""
        self.pinned = set(self)
        self.bytes = 0

    def put(self, key, val):
        size = sum(v.nbytes for v in val.values())
        if self.pinned is not None:
            for k in [k for k in self if k not in self.pinned]:
                if self.bytes + size <= self.LIMIT:
                    break
                self.bytes -= sum(v.nbytes for v in self.pop(k).values())
            self.bytes += size
        self[key] = val


class Search:
    """one search. Each setting tested keeps only a compact row of numbers (first part, unseen part, whole period, the 4 walk-forward pieces)
    — so lakhs of settings fit in memory; the few winners are run once more at the end for their curve and Monte Carlo"""

    def __init__(self, job, market, lot, progress=None, seconds=1800, seed=7, resume=None, save=None, spent=0.0):
        self.job, self.base, self.knobs = job, job["base"], job["knobs"]
        self.goals = [g for g in (job.get("goals") or []) if g in GOALS]
        self.tg_all = targets(job)                                # "trades around N" as typed: the whole period's
        self.tg = dict(self.tg_all)                                # … and its share of the ranked days (the split is known below)
        self.T, self.min_trades = ("score" if self.goals else job["target"]), job["min_trades"]
        self.mk, self.lot, self.progress = market, lot, progress
        self.days = [d.isoformat() for d in market.days[market.first:]]
        self.dix = {d: i for i, d in enumerate(self.days)}
        D = len(self.days)
        self.split = max(1, min(D - 1, int(round(D * (1 - job["oos_pct"] / 100)))))
        self.edges = np.linspace(0, D, 6).astype(int) if D >= 50 else None
        # resume (round 50): the settings tested before it stopped — handed out as the search asks for them again, so it takes the very same
        # path as one run straight through (a smart search avoids settings it has tested: filled in up front, it would draw others)
        self.cache, self.done, self.resumed = _Cache(), {}, dict(resume or {})
        # owner 2026-12-05 (pause): the grid on the Rust sweep carries on from its own saved states + results file (sweep.Plan.run); run_id
        # names that file; _ck_sweep = this search's progress was saved that way (the dict checkpoint must not overwrite it)
        self.run_id, self.sweep_resume, self._ck_sweep = job.get("_run_id"), None, False
        self.deadline = time.monotonic() + (max(min(60.0, seconds), seconds - spent) if spent else seconds)    # carried on: a minute at least
        self.save, self.spent, self.t0, self._ck = save, spent, time.monotonic(), time.monotonic()
        self.rng = np.random.default_rng(seed)
        self.sizes = [len(k["values"]) for k in self.knobs]
        self.total = math.prod(self.sizes)
        self.planned = self.total if job["method"] == "grid" else min(self.total, job["budget"])
        self.stopped = ""
        self.pool, self.cores = None, 1
        self._scores = {}
        if "trades" in self.tg:                                    # (2026-12-27: N was read as the ranked days' count — 200 asked gave ~285 in all)
            self.tg["trades"] = max(1.0, self.tg["trades"] * self.split / D)
        self.S = BLOCKS if self.split >= 2 * BLOCKS else 0               # the ranked part in 8 blocks (consistency, PBO)
        # the recent part (owner 2026-11-26: "a recent fade-off tag — the last 20 %"): the last recent_pct % of the days, and the days before it
        self.rpct = int(job.get("recent_pct") or 20)
        self.rs = max(1, min(D - 1, int(round(D * (1 - self.rpct / 100)))))
        self.only_better = bool(job.get("only_better"))
        # "improve one thing" (owner 2026-12-13: "reduce the trade count without affecting the profit … the same for drawdown … everything is
        # good, increase the profit … only increase the Kelly"): that number better than now, the others kept within FOCUS_TOL
        self.focus = job.get("focus") if job.get("focus") in FOCUS else None
        self.must = musts(job)                                     # … and the ticked conditions, each better than now too
        self.refd = job.get("_refd")                              # the finder: the reference quants' daily P&L (each ranking line's correlation)
        self.cur = None                                                   # the current quant's own row (run() works it out)
        # "remove the fade on the unseen days" (owner 2026-12-27: "I only need to remove the unseen fade … with the more profit, with good
        # drawdown"): off unless ticked. With it a fade = the unseen days earn under FADE_OK of the ranked days' pace (or lose money), and the
        # goals, the conditions and "better than now" are read over the WHOLE period — the unseen days then take part in the choice, so they
        # are no clean test any more (the page says so). jp = where the numbers a setting is judged by start in its row, jtg = their targets
        self.nuf = bool(job.get("no_unseen_fade")) and job.get("aim") != "fade"
        self.jp = 2 * NF if self.nuf else 0
        self.jtg = self.tg_all if self.nuf else self.tg
        self.bedges = np.linspace(0, self.split, self.S + 1).astype(int) if self.S else None

    def judged(self, r):
        """the part of a row (or of a matrix of rows) a setting is judged by: the ranked days — the whole period with nuf"""
        return r[..., self.jp:self.jp + NF]

    def unseen_paces(self, r):
        """profit a day on the ranked days and on the unseen days (a row, or a matrix / the store: a column at a time)"""
        pf, D = FIELDS.index("profit"), len(self.days)
        a, b = (r[pf], r[NF + pf]) if getattr(r, "ndim", 2) == 1 else (M_col(r, pf), M_col(r, NF + pf))
        return a / self.split, b / max(1, D - self.split)

    def unseen_fades(self, r):
        """a fade on the unseen days: they lost money, or earned under FADE_OK of the ranked days' pace"""
        p0, p1 = self.unseen_paces(r)
        return (p1 <= 0) | ((p0 > 0) & (p1 < self.FADE_OK * p0))

    def unseen_depth(self, r):
        """how deep that fade is, 0 (none) … 1 (the unseen days made nothing or lost) — of one row"""
        p0, p1 = (float(x) for x in self.unseen_paces(r))
        if p0 <= 0:
            return 0.0 if p1 > 0 else 1.0
        want = self.FADE_OK * p0
        return max(0.0, min(1.0, (want - p1) / want))

    def lean_cols(self, extra=True):
        """round 57: the numbers of each row a large search's report reads (the store keeps only these; every row shown is worked out
        whole) → (columns of the full row, per part of the row which slow numbers to work out: 1 the curve's straightness, 2 skew / kurt)"""
        f = FIELDS.index
        goal = {GOALS[g][0] for g in self.goals} if self.goals else {self.T}
        want = {}

        def add(part, names):
            want.setdefault(part, set()).update(f(x) for x in names)
        add(0, goal | {"profit", "trades", "sharpe", "skew", "kurt", "kelly", "max_dd"})   # (round 68: the honest tags read Kelly / drawdown here)
        add(1, goal | {"profit", "sharpe"} | ({"trades", "kelly", "max_dd"} if extra else set()))   # (round 68: the ranking's quarter for the Sharpe,
        # wherever it is scored · extra: the "Unseen days" list of the output, 2026-12-27; a search paused before that keeps its own columns)
        if self.nuf:
            add(2, goal | {"sharpe"})
        add(2, {"profit", "trades", "kelly", "max_dd", "smooth"} | {GOALS[g][0] for g in self.must})   # (2026-12-25: trades — "around N trades" of Deep research reads the whole
        # period's; without it a grid above DICT_MAX settings stopped at its report: run 3116, 1 crore)
        parts = 3
        if self.edges is not None:
            for i in range(4):
                add(3 + 2 * i, goal | {"profit", "trades", "sharpe"})  # a walk-forward piece's training days
                add(4 + 2 * i, {"profit"})                         # its test days
            parts = 11
        add(parts, {"profit"})                                     # earlier · recent
        add(parts + 1, {"profit"})
        W = NF * (parts + 2) + 2 * self.S
        cols = sorted(p * NF + x for p, xs in want.items() for x in xs) + list(range(W - 2 * self.S, W))
        need = [(1 if f("smooth") in want.get(p, ()) else 0) | (2 if want.get(p, set()) & {f("skew"), f("kurt")} else 0)
                for p in range(parts + 2)]
        return cols, need

    def trades_fast(self, combo):
        """trades(combo) — on the Rust sweep while its plan is alive (the very trades: Plan._check compares them), else the Python legs"""
        plan = getattr(self, "_plan", None)
        if plan is not None:
            t = plan.trades(combo)
            if t is not False:
                return t
        return self.trades(combo)

    def release(self):
        """the sweep's plan let go (its variants, programs, the Rust side); a large search also lets the option chains go — the report
        re-runs only a few settings after this, through the Market's small cache (round 54)"""
        plan, self._plan = getattr(self, "_plan", None), None
        if plan is None:
            return
        plan.free()
        plan.keep = []
        for k in ("tb", "_var", "specs", "picks"):                 # (the native tables hold the option chains: let go with the plan)
            plan.__dict__.pop(k, None)
        if getattr(self, "_store", None) is not None and not (self.job.get("_keep_chains") and _mem_free() > CHAINS_ROOM):
            mk = self.mk
            mk._kept.clear()
            mk._keep = 0
            mk.__dict__.pop("_nat", None)
            mk._nat_off = True
            gc.collect()
            trim()

    def trades(self, combo):
        """one setting → its counted trades as (run-day index, profit); None when the setting makes no valid quant"""
        try:
            s = normalize(apply(self.base, self.knobs, combo))
        except Invalid:
            return None
        return self.counted(Run(s, self.mk, self.lot, cache=self.cache, lean=True).run())

    def counted(self, trades):
        tr = [t for t in trades if not t["illiquid"]]
        return np.array([self.dix[t.get("exit_day", t["day"])] for t in tr], np.int32), np.array([t["pnl"] for t in tr], np.float64)

    @property
    def ro(self):
        """where a row's earlier · recent numbers start"""
        return 3 * NF + (8 * NF if self.edges is not None else 0)

    def _blocks_at(self):
        """where the ranked days' 8 stretches' profits sit in a row"""
        W = NF * (3 + (8 if self.edges is not None else 0) + 2) + 2 * self.S
        return W - 2 * self.S, W - self.S

    def tags(self, r):
        """(fades, beats the current quant) of a row — fades: the recent part lost money, or earned under half its earlier pace a day;
        beats: over the whole period more profit, Kelly as good or better, drawdown as small or smaller than the current quant, and no fade.
        HONEST (round 68): on the ranked days only — fades: the ranked days' last quarter (2 of their 8 stretches) lost money or earned under
        half the pace of the rest; beats: on the ranked days more profit, Kelly as good, drawdown as small, and no fade"""
        if self.nuf:
            fade, c = bool(self.unseen_fades(r)), self.cur
            return fade, bool(c is not None and not fade and self.whole(r))
        if HONEST and self.S:
            a, z = self._blocks_at()
            b = np.asarray(r[a:z], float)
            q = max(1, self.S // 4)
            late, early = float(b[-q:].mean()), float(b[:-q].mean())
            fade = bool(late <= 0 or (early > 0 and late < 0.5 * early))
            c, f = self.cur, FIELDS.index
            g = lambda x, k: x[f(k)]                                                     # noqa: E731
            beats = bool(c is not None and not fade and wins(self.focus, self.must, lambda k: g(r, k), lambda k: g(c, k), self.tg))
            return fade, beats
        D, ro = len(self.days), self.ro
        pf, ix = FIELDS.index("profit"), lambda k: 2 * NF + FIELDS.index(k)
        prev, rec = r[ro + pf], r[ro + NF + pf]
        pace0, pace1 = prev / self.rs, rec / (D - self.rs)
        fade = bool(rec <= 0 or (pace0 > 0 and pace1 < 0.5 * pace0))
        c = self.cur
        beats = bool(c is not None and not fade and wins(self.focus, self.must, lambda k: r[ix(k)], lambda k: c[ix(k)], self.tg_all))
        return fade, beats

    def whole(self, r):
        """better than now over the WHOLE period too (the unseen days in it) — said on the page, never used to choose"""
        ix = lambda k: 2 * NF + FIELDS.index(k)                                          # noqa: E731
        return bool(self.cur is not None and wins(self.focus, self.must, lambda k: r[ix(k)], lambda k: self.cur[ix(k)], self.tg_all))

    # ── "remove the fade" (owner 2026-11-27: "a specific option in the smart optimizer only to remove the fade — its ultimate goal to remove the
    # current fade, a quant common for all the period"): how steady a row is over the WHOLE period, 0 … 1 ──
    FADE_OK = 0.8                                                  # fade removed: the recent part earns at least 80 % of the earlier pace

    def paces(self, M):
        """profit a day in the 5 equal pieces of the whole period (the walk-forward pieces' numbers) → (n, 5); and earlier · recent pace"""
        if not hasattr(M, "col"):                                  # a row or a matrix (the store's Cols: a column at a time)
            M = np.atleast_2d(np.asarray(M, float))
        D, pf = len(self.days), FIELDS.index("profit")
        if self.edges is not None:
            e = self.edges
            cols = [M[:, 3 * NF + pf] / max(1, e[1])] + [M[:, 3 * NF + (i - 1) * 2 * NF + NF + pf] / max(1, e[i + 1] - e[i]) for i in range(1, 5)]
            P = np.stack(cols, axis=1)
        else:
            P = None
        ro = self.ro
        return P, M[:, ro + pf] / self.rs, M[:, ro + NF + pf] / max(1, D - self.rs)

    def steady(self, M):
        """steadiness 0 … 1 of each row: 35 % the weakest piece's pace against the average (a losing piece = 0), 35 % the recent pace
        against the earlier one (capped at 1), 20 % the pieces that made money, 10 % the whole period's steady growth"""
        if not hasattr(M, "col"):
            M = np.atleast_2d(np.asarray(M, float))
        P, p0, p1 = self.paces(M)
        rec = np.where(p0 > 0, np.clip(p1 / np.where(p0 > 0, p0, 1), 0, 1), (p1 > 0).astype(float))
        sm = np.clip(M[:, 2 * NF + FIELDS.index("smooth")] / 100, 0, 1)
        if P is None:
            return 0.7 * rec + 0.3 * sm
        m = P.mean(axis=1)
        weak = np.where(m > 0, np.clip(P.min(axis=1) / np.where(m > 0, m, 1), 0, 1), 0.0)
        up = (P > 0).mean(axis=1)
        return 0.35 * weak + 0.35 * rec + 0.2 * up + 0.1 * sm

    def fade_gone(self, M):
        """the fade removed (strict): the recent part made money at ≥ FADE_OK of the earlier pace"""
        _, p0, p1 = self.paces(M)
        return (p1 > 0) & ((p0 <= 0) | (p1 >= self.FADE_OK * p0))

    def mk_days_bytes(self):
        """one minute-by-minute output array's bytes (the sweep's variant groups)"""
        return len(self.mk.days) * int(getattr(self.mk, "N", 375)) * 8

    def tags_all(self, M):
        """tags() of every row at once (the same comparisons, element by element): (fades, beats) as two bool arrays"""
        if self.nuf:
            fade, c, w = np.asarray(self.unseen_fades(M), bool), self.cur, lambda k: 2 * NF + FIELDS.index(k)                    # noqa: E731
            if c is None:
                return fade, np.zeros(len(fade), bool)
            return fade, np.asarray(~fade & wins(self.focus, self.must, lambda k: M[:, w(k)], lambda k: c[w(k)], self.tg_all), bool)
        if HONEST and self.S:
            a, z = self._blocks_at()
            q = max(1, self.S // 4)
            b = np.stack([np.asarray(M[:, k], float) for k in range(a, z)], axis=1)
            late, early = b[:, -q:].mean(1), b[:, :-q].mean(1)
            fade = (late <= 0) | ((early > 0) & (late < 0.5 * early))
            c, f = self.cur, FIELDS.index
            if c is None:
                beats = np.zeros(len(fade), bool)
            else:
                beats = ~fade & wins(self.focus, self.must, lambda k: M[:, f(k)], lambda k: c[f(k)], self.tg)
            return np.asarray(fade, bool), np.asarray(beats, bool)
        D, ro = len(self.days), self.ro
        pf, ix = FIELDS.index("profit"), lambda k: 2 * NF + FIELDS.index(k)
        prev, rec = M[:, ro + pf], M[:, ro + NF + pf]
        pace0, pace1 = prev / self.rs, rec / (D - self.rs)
        fade = (rec <= 0) | ((pace0 > 0) & (pace1 < 0.5 * pace0))
        c = self.cur
        if c is None:
            beats = np.zeros(len(fade), bool)
        else:
            beats = ~fade & wins(self.focus, self.must, lambda k: M[:, ix(k)], lambda k: c[ix(k)], self.tg_all)
        return np.asarray(fade, bool), np.asarray(beats, bool)

    def items(self):
        """(combos, M) of the tested valid settings in the grid's order — from the sweep's store (a large search) or from done"""
        st = getattr(self, "_store", None)
        if st is not None:
            from .sweep import Cols
            rows, state, block, W, ws, keep = st
            g = np.flatnonzero(state == 1)
            combos = np.empty((len(g), len(self.knobs)), np.int32)       # np.unravel_index, a knob at a time
            stride = 1
            for j in range(len(self.sizes) - 1, -1, -1):
                combos[:, j] = (g // stride) % self.sizes[j]
                stride *= self.sizes[j]
            wp = np.zeros(len(g), np.int64)                              # where each row sits in the file (the work order)
            for j in range(len(self.sizes)):
                wp += combos[:, j].astype(np.int64) * int(ws[j])
            return combos, Cols(rows, block, W, g, wp, cols=keep)
        items = [(c, r) for c, r in self.done.items() if r is not None]
        combos = np.array([c for c, _ in items], np.int32).reshape(len(items), len(self.knobs))
        M = np.array([r for _, r in items], np.float64).reshape(len(items), -1)
        return combos, M

    def tested(self):
        st = getattr(self, "_store", None)
        return int((st[1] != 0).sum()) if st is not None else len(self.done)

    def row(self, di, pnl):
        """the compact row: first part · unseen part · whole period · per walk-forward piece: its training numbers and its test numbers"""
        if core.LIB is not None:                                  # the Rust core (stats.rs): the same numbers, bit for bit
            return core.row(di, pnl, self.row_spec())
        return self.row_py(di, pnl)

    def row_spec(self):
        """the row's layout for the core: [days, split, recent start, has walk-forward, its 6 edges, blocks, the blocks' edges]"""
        if getattr(self, "_spec", None) is None:
            e = [int(x) for x in self.edges] if self.edges is not None else [0] * 6
            b = [int(x) for x in self.bedges] if self.S else []
            self._spec = np.array([len(self.days), self.split, self.rs, int(self.edges is not None), *e, self.S, *b], np.int64)
        return self._spec

    def row_py(self, di, pnl):
        """Search.row in Python (the reference the core is checked against, and the engine without it)"""
        D = len(self.days)
        out = vec(numbers(di, pnl, 0, self.split)) + vec(numbers(di, pnl, self.split, D)) + vec(numbers(di, pnl, 0, D))
        if self.edges is not None:
            e = self.edges
            for i in range(1, 5):
                out += vec(numbers(di, pnl, 0, e[i])) + vec(numbers(di, pnl, e[i], e[i + 1]))
        out += vec(numbers(di, pnl, 0, self.rs)) + vec(numbers(di, pnl, self.rs, D))        # earlier · recent (at RO, before the blocks)
        if self.S:                                                    # per block of the ranked part: Σ daily profit, Σ daily profit²
            m = di < self.split
            daily = np.bincount(di[m], weights=pnl[m], minlength=self.split)
            b = self.bedges
            out += [float(daily[b[k]:b[k + 1]].sum()) for k in range(self.S)] + [float((daily[b[k]:b[k + 1]] ** 2).sum()) for k in range(self.S)]
        return np.array(out, np.float64)

    def test(self, combo):
        if combo in self.done:
            return self.done[combo]
        if combo in self.resumed:                                 # tested before it stopped: not tested again
            self.done[combo] = self.resumed.pop(combo)
        else:
            if time.monotonic() > self.deadline:
                raise TimeUp()
            r = self.trades(combo)
            self.done[combo] = None if r is None else self.row(*r)
        self.checkpoint()
        self._poll()
        return self.done[combo]

    def _poll(self):
        """the run's own state, read through progress: stopped → Cancelled; paused (owner 2026-12-05) → what it tested saved, then Paused"""
        if not self.progress:
            return
        r = self.progress(len(self.done), self.planned)
        if r is False:
            raise Cancelled()
        if r == "pause":
            self.checkpoint(now=True)
            raise Paused()

    def checkpoint(self, now=False):
        """the settings tested so far kept (every minute, and when it stops or fails) — so it can carry on from them"""
        if self._ck_sweep:                                        # (the sweep saved its own progress: kept as it is)
            return
        if self.save and (now or time.monotonic() - self._ck >= 60):
            self.save({**self.resumed, **self.done}, self.spent + time.monotonic() - self.t0)
            self._ck = time.monotonic()

    def fitness(self, combo):
        r = self.test(combo)
        if r is None:
            return -math.inf
        if self.goals:                                           # goals: the standing among everything tested so far
            return self._scores.get(combo, -math.inf)
        return r[FIELDS.index(self.T)] if r[FIELDS.index("trades")] >= self.min_trades else -math.inf

    def rescore(self):
        """the goals' score of every setting tested so far (on the first part), for the smart search's choices"""
        ok = [(c, r) for c, r in self.done.items() if r is not None and r[FIELDS.index("trades")] >= self.min_trades]
        self._scores = dict(zip([c for c, _ in ok], score(np.array([r[:NF] for _, r in ok]).reshape(len(ok), NF), self.goals, self.tg))) if ok else {}

    def test_many(self, combos):
        """several settings — split over the search's cores when it has more than one (each core a forked copy of this search, sharing
        the loaded market data)"""
        todo = [c for c in dict.fromkeys(combos) if c not in self.done]
        for c in [c for c in todo if c in self.resumed]:          # tested before it stopped
            self.done[c] = self.resumed.pop(c)
        todo = [c for c in todo if c not in self.done]
        plan = getattr(self, "_plan", None)
        if plan is not None and todo and getattr(self, "engine", None) == "sweep":
            # round 66 (owner 2026-12-04: "Rust always the primary, for any kind of optimization, even 100 runs"): the sampled search's
            # settings on the Rust sweep's threads — the same rows as test() (the plan was checked against the Python engine)
            for i in range(0, len(todo), 4000):
                if time.monotonic() > self.deadline:
                    raise TimeUp()
                part = todo[i:i + 4000]
                got = plan.many(part, rows=True, threads=getattr(self, "sweep_threads", 1))
                if got is False:                                   # (the plan cannot any more: the Python engine below)
                    todo = todo[i:]
                    break
                for c in part:
                    self.done[c] = None if got[c] is None else got[c][0]
                self.checkpoint()
                self._poll()
            else:
                return
        if not self.pool:
            for c in todo:
                self.test(c)
            return
        chunk = max(1, len(todo) // (self.cores * 4))
        it = self.pool.imap_unordered(_eval_many, [todo[i:i + chunk] for i in range(0, len(todo), chunk)])   # (its iterator can time out)
        while True:
            # a core the computer stopped (out of memory) never answers, and the pool would wait for ever (seen 2026-11-26 in a test):
            # no answer for WATCH seconds — the search stops, and what it tested is kept for Resume (run: checkpoint)
            try:
                rows = it.next(timeout=WATCH)
            except StopIteration:
                break
            except mp.TimeoutError:
                raise RuntimeError("A core of this optimization stopped answering (the computer ran short of memory?) — the settings "
                                   "tested are kept: press Resume to carry on") from None
            self.done.update(rows)
            self.checkpoint()
            if time.monotonic() > self.deadline:
                raise TimeUp()
            self._poll()

    def probe(self, top=10):
        """the smart search tests part of the grid only: around its best settings every ±1 neighbour is tested too, so the plateau check
        sees each winner's surroundings"""
        if self.goals:
            self.rescore()
        fit = {c: self.fitness(c) for c in list(self.done)}
        todo = []
        for c in sorted(fit, key=fit.get, reverse=True)[:top]:
            for j, size in enumerate(self.sizes):
                for st in (-1, 1):
                    v = c[j] + st
                    if 0 <= v < size and (c[:j] + (v,) + c[j + 1:]) not in self.done:
                        todo.append(c[:j] + (v,) + c[j + 1:])
        self.test_many(todo)

    def robustness(self, combos, M, ok, is_t):
        """the four checks of every setting with enough trades, each 0 – 1, and the score out of 100; the sweep's PBO"""
        n, D = len(M), len(self.days)
        parts = {k: np.full(n, np.nan) for k in ("plateau", "wf", "dsr", "consistency", "pieces", "blocks_up")}
        R = np.full(n, np.nan)
        V = np.flatnonzero(ok)
        if len(V) < 2:
            return R, parts, None
        rank = np.full(n, np.nan)
        rank[V] = pct(is_t[V])
        # 1 · plateau: the mean standing of the setting and its tested ±1 neighbours, discounted when neighbours are missing
        rv = rank[V]
        pl = core.plateau(combos[V], self.sizes, rv) if _rep() else None     # (round 57: by their places in the grid, on every core)
        if pl is not None:
            parts["plateau"][V] = pl
            del pl
        else:
            self._plateau_np(combos, V, rank, parts)
        _trace("  plateau")
        self._robust_rest(combos, M, ok, is_t, V, rank, parts, R)
        return R, parts, self._rinfo

    def _plateau_np(self, combos, V, rank, parts):
        """the plateau the numpy way (the reference; a grid too large for the place table)"""
        mult = np.cumprod([1] + [int(x) for x in self.sizes[:-1]]).astype(np.int64)
        kv = np.zeros(len(V), np.int64)                           # (combos[V] @ mult, a knob at a time: the same integers, less memory)
        for j in range(len(self.sizes)):
            kv += combos[V, j].astype(np.int64) * mult[j]
        order = np.argsort(kv)
        ks, rv = kv[order], rank[V]
        tot, cnt, possible = rv.copy(), np.ones(len(V)), np.zeros(len(V))
        for j, size in enumerate(self.sizes):
            if size < 2:
                continue
            cj = combos[V, j]
            for st in (-1, 1):
                inside = (cj + st >= 0) & (cj + st < size)
                possible += inside
                nk = kv + st * mult[j]
                at = np.minimum(np.searchsorted(ks, nk), len(ks) - 1)
                hit = inside & (ks[at] == nk)
                tot[hit] += rv[order[at[hit]]]
                cnt[hit] += 1
        cover = np.where(possible > 0, (cnt - 1) / np.maximum(possible, 1), 1.0)
        parts["plateau"][V] = tot / cnt * (0.5 + 0.5 * cover)
        cj = inside = nk = at = hit = None                         # (a large search: each step's temporaries go before the next step)
        del kv, order, ks, tot, cnt, possible, cover

    def _robust_rest(self, combos, M, ok, is_t, V, rank, parts, R):
        n, D = len(M), len(self.days)
        # 2 · walk-forward: profit a day on the unseen part against the ranked part (capped at 1), and the later pieces that made money
        ip, op, ind, outd = M[V, 0], M[V, NF], max(1, self.split), max(1, D - self.split)
        wfe = np.where(ip > 0, np.clip((op / outd) / np.where(ip > 0, ip / ind, 1), 0, 1), 0.0)
        if self.edges is not None:
            tp = np.stack([M[V, 3 * NF + (i - 1) * 2 * NF + NF] for i in range(1, 5)], axis=1)
            parts["pieces"][V] = (tp > 0).sum(axis=1)
            parts["wf"][V] = 0.5 * wfe + 0.5 * (tp > 0).mean(axis=1)
        else:
            parts["wf"][V] = wfe
        ip = op = wfe = None
        # 3 · deflated Sharpe ratio: is the daily Sharpe above what the best of N tries would show by luck alone?
        f = FIELDS.index
        sr, sk, ku = M[V, f("sharpe")] / math.sqrt(252), M[V, f("skew")], M[V, f("kurt")]
        N, var = len(V), float(np.var(sr, ddof=1))
        sr0 = math.sqrt(var) * ((1 - EULER) * _ppf(1 - 1 / N) + EULER * _ppf(1 - 1 / (N * math.e))) if var > 0 else 0.0
        den = np.sqrt(np.maximum(1e-9, 1 - sk * sr + (ku - 1) / 4 * sr ** 2))
        parts["dsr"][V] = _cdf((sr - sr0) * math.sqrt(max(1, self.split - 1)) / den)
        del sr, sk, ku, den
        _trace("  walk-forward part, deflated Sharpe")
        # 4 · consistency over the 8 blocks, and the sweep's probability of backtest overfitting (CSCV)
        pbo = None
        if self.S:
            S = self.S
            W_ = M.shape[1]
            # the blocks' Σ and Σ² columns once; everything per row is worked out in slices of rows (the same numpy steps on each row,
            # so the same numbers — round 54: at 1 crore settings the whole (rows × 8) copies did not fit in memory)
            if hasattr(M, "_c"):
                M._c.clear()                                         # (the store's kept columns are not read from here on)
            if hasattr(M, "load"):
                M.load([W_ - 2 * S + k for k in range(S)])
            scol = [np.asarray(M[V, W_ - 2 * S + k], np.float64) for k in range(S)]
            blen = np.diff(self.bedges).astype(float)
            bcol = [pct(scol[k]) for k in range(S)]
            CH = 1_000_000
            nV = len(V)
            if _rep():                                             # (numpy's row sums, on every core)
                up, cons = core.consistency(scol, bcol)
            else:
                up, cons = np.empty(nV), np.empty(nV)
                for a in range(0, nV, CH):
                    sl = slice(a, min(nV, a + CH))
                    sums = np.stack([c[sl] for c in scol], axis=1)
                    brank = np.stack([c[sl] for c in bcol], axis=1)
                    up[sl] = (sums > 0).sum(axis=1)
                    cons[sl] = 0.5 * (sums > 0).mean(axis=1) + 0.5 * brank.mean(axis=1)
            parts["blocks_up"][V] = up
            parts["consistency"][V] = cons
            _trace("  consistency")
            del bcol, up, cons
            qcol = [np.asarray(M[V, W_ - S + k], np.float64) for k in range(S)]    # the Σ² columns only now (after the ranks went)

            def shp(ix):
                nd = blen[ix].sum()
                out_ = np.empty(nV)
                for a in range(0, nV, CH):
                    sl = slice(a, min(nV, a + CH))
                    sums = np.stack([scol[k][sl] for k in ix], axis=1)          # = the whole (rows × 8)[:, ix]: the same array
                    sq = np.stack([qcol[k][sl] for k in ix], axis=1)
                    mu = sums.sum(axis=1) / nd
                    v = sq.sum(axis=1) / nd - mu ** 2
                    out_[sl] = np.where(v > 1e-12, mu / np.sqrt(np.maximum(v, 1e-12)), 0.0)
                return out_
            lam = []
            splits = list(itertools.combinations(range(S), S // 2))
            if _rep():                                             # (each split one pass on every core: the same best and counts)
                for b, lo, eq in core.pbo_splits(scol, qcol, blen, splits).tolist():
                    w = (1 + lo + 0.5 * (eq - 1)) / (nV + 1)
                    lam.append(math.log(w / (1 - w)))
            for J in ([] if _rep() else splits):
                tr, te = shp(list(J)), shp([k for k in range(S) if k not in J])
                b = int(np.argmax(tr))
                w = (1 + np.sum(te < te[b]) + 0.5 * (np.sum(te == te[b]) - 1)) / (len(te) + 1)
                lam.append(math.log(w / (1 - w)))
            pbo = {"value": round(100 * float(np.mean(np.array(lam) <= 0)), 1), "splits": len(lam), "blocks": S}
        else:
            parts["consistency"][V] = rank[V]
        R[V] = np.round(100 * (parts["plateau"][V] + parts["wf"][V] + parts["dsr"][V] + parts["consistency"][V]) / 4, 1)
        self._rinfo = {"pbo": pbo, "trials": N, "sr0": round(sr0 * math.sqrt(252), 2), "rank": rank}

    def grid(self):
        """every combination — the knobs that change an indicator outermost (owner 2026-11-26, speed): each core then gets runs of settings
        that share their indicators, and works out each new indicator once instead of again and again. The rows are the same"""
        K = len(self.sizes)
        order = sorted(range(K), key=lambda j: (self.knobs[j]["path"][0] != "indicators", j))
        back = [order.index(j) for j in range(K)]
        it = itertools.product(*[range(self.sizes[j]) for j in order])
        while True:
            batch = [tuple(c[back[j]] for j in range(K)) for c in itertools.islice(it, 4000 if self.pool else 1)]
            if not batch:
                break
            self.test_many(batch)

    def sweep(self, plan, cores):
        """round 54: the grid on the Rust sweep (engine/sweep.py, core/src/sweep.rs) — every setting's row, the very row test() gives
        (the plan was checked against the Python engine before it is used); the rows go into done in the grid's order"""
        cancelled, paused = [False], [False]

        def stop():
            if time.monotonic() > self.deadline:
                self.stopped = "time"
                return True
            return cancelled[0] or paused[0]

        def told(n):
            if not self.progress:
                return
            r = self.progress(len(self.resumed) + getattr(plan, "resumed_n", 0) + n, self.planned)
            if r is False:
                cancelled[0] = True
            elif r == "pause":                                     # owner 2026-12-05: the threads finish their span (1 – 2 s) and stop
                paused[0] = True
        from . import sweep as SW
        big = self.total > DICT_MAX                                # a large search: the report reads the store (sweep.Cols), no dict
        keep = self.lean_cols() if big and SW.LEAN else None
        if keep and self.sweep_resume is not None:                 # (paused by an earlier version: its store has fewer columns — carried on as it is)
            old = self.lean_cols(extra=False)
            keep = old if self.sweep_resume[1].get("cols") == [int(x) for x in old[0]] else keep
        rows, state, block, _ = plan.run(cores, stop, told, keep=keep)
        self.skipped = getattr(plan, "skipped", 0)
        if (paused[0] or cancelled[0]) and self.save and self.run_id:
            # paused or stopped: which settings are tested + the store's layout; the rows stay in the run's file (work folder) — Resume carries
            # on from them (sweep.Plan.run), the same rows as one run straight through
            self._plan = plan
            meta = plan.pause_meta(rows)
            self.save(pack_sweep(state, meta), self.spent + time.monotonic() - self.t0, tested=int(np.count_nonzero(state)))
            self._ck_sweep = True
            raise Paused() if paused[0] else Cancelled()
        if paused[0] and not self.save:                           # (a grid inside the genetic optimization / mutation: nothing of its own kept)
            self._plan = plan
            plan.drop_rows(self)
            raise Paused()
        # (otherwise a stop without a run's results file: the rows tested go into done below and the checkpoint keeps them, as before)
        # the plan stays until the report has the ranking's P&L lines (Search.release); its variants and programs then go
        self._plan = plan
        W = plan.width
        if big:
            self._store = (rows, state, block, W, plan.wstride(), plan.store_cols)
            self.resumed = {}
            if cancelled[0] or paused[0]:
                raise Paused() if paused[0] else Cancelled()
            return
        g = np.flatnonzero(state)
        ix = np.unravel_index(g, self.sizes)
        wp = np.zeros(len(g), np.int64)                                  # each row's place in the store (the work order)
        for j, ws in enumerate(plan.wstride()):
            wp += ix[j].astype(np.int64) * int(ws)
        R = rows.reshape(-1, plan.store_width, block)[wp // block, :, wp % block]        # (settings, W)
        ok = state[g] == 1
        for k, c in enumerate(zip(*[x.tolist() for x in ix])):
            self.done[c] = R[k] if ok[k] else None
        self.resumed = {}
        if getattr(plan, "mem_path", None) and os.path.exists(plan.mem_path):  # (a resumed small grid's saved rows: in done now)
            try:
                os.remove(plan.mem_path)
            except OSError:
                pass
        if cancelled[0] or paused[0]:
            raise Paused() if paused[0] else Cancelled()

    def genetic(self):
        K, sizes, rng, budget = len(self.sizes), self.sizes, self.rng, self.planned
        P = int(min(48, max(8, budget // 8)))
        rand = lambda: tuple(int(rng.integers(0, s)) for s in sizes)
        pop = list(dict.fromkeys(rand() for _ in range(P * 4)))[:P]
        pm, best, stale = max(1 / K, 0.25), -math.inf, 0
        while len(self.done) < budget:
            self.test_many([c for c in pop if c not in self.done][:max(0, budget - len(self.done))])
            if self.goals:
                self.rescore()
            fit = {c: self.fitness(c) for c in pop if c in self.done or len(self.done) < budget}
            ranked = sorted(fit, key=fit.get, reverse=True)
            if not ranked:
                break
            if fit[ranked[0]] > best + 1e-9:
                best, stale = fit[ranked[0]], 0
            else:
                stale += 1
            if stale >= 8:                                       # 8 generations without a better setting: settled
                self.stopped = "settled"
                break
            pick = lambda: ranked[min(rng.integers(0, len(ranked), 3))]           # tournament of three: the best of three wins
            nxt, tries = ranked[:2], 0
            while len(nxt) < P - 1 and tries < P * 30:
                tries += 1
                a, b = pick(), pick()
                child = tuple(a[i] if rng.random() < 0.5 else b[i] for i in range(K))
                step = (-2, -1, 1, 2) if max(sizes) < 50 else (-5, -2, -1, 1, 2, 5)
                child = tuple(int(min(sizes[i] - 1, max(0, g + int(rng.choice(step))))) if rng.random() < pm else g for i, g in enumerate(child))
                if (child in self.done or child in nxt) and rng.random() < 0.85:
                    continue
                nxt.append(child)
            nxt.append(rand())                                   # one newcomer a generation keeps the search from settling too early
            pop = nxt

    # ── the report ──
    def report(self, seconds):
        D, T = len(self.days), self.T
        # the smart optimizer's in-between grids (job["lean_report"]) read only the ranking, the tags and the robust pick — not the curves,
        # the Monte Carlo or the walk-forward picks, which each re-run settings on the Python engine (~5 s a grid, round 55 profile)
        lean_rep = bool(self.job.get("lean_report"))
        ni = FIELDS.index("trades")
        _trace("report start")
        combos, M = self.items()
        items = range(len(M))
        _trace("items")
        ok = M[:, ni] >= self.min_trades if len(items) else np.zeros(0, bool)
        if self.job.get("trades_cap") and len(items):           # the mutation's most trades on the ranked days (genmut._trades_cap)
            few = ok & (M[:, ni] <= self.job["trades_cap"])
            ok = few if few.any() else ok
        tg = np.stack(self.tags_all(M), axis=1) if len(items) else np.zeros((0, 2), bool)
        n_better = int((ok & tg[:, 1]).sum()) if len(items) else 0
        free, way = ok, False                                      # (the same without "only better": the closest setting when none passes)
        if self.only_better:                                      # Rank and test: only settings better than the current quant in every way
            ok = ok & tg[:, 1]
            if self.job.get("on_the_way") and (self.must or self.nuf) and len(items) and not ok.any():     # a grid between the steps (auto.Smart): none meets
                f_ = lambda k: self.jp + FIELDS.index(k)           # noqa: E731   every condition yet → the ones that give nothing up, a step on the way
                g_, n_ = (lambda k: M[:, f_(k)]), (lambda k: self.cur[f_(k)])
                way = True
                if self.nuf:                                       # (the unseen fade goes step by step: never a deeper one than now)
                    (p0, p1), (c0, c1) = self.unseen_paces(M), self.unseen_paces(self.cur)
                    calm = ~tg[:, 0] | ((p0 > 0) & (p1 * c0 >= c1 * p0) if c0 > 0 else p1 >= c1)
                else:
                    calm = ~tg[:, 0]
                ok = free & calm & (g_("profit") >= (1 - FOCUS_TOL) * n_("profit")) & (g_("kelly") >= (1 - FOCUS_TOL) * n_("kelly")) \
                    & (g_("max_dd") <= (1 + FOCUS_TOL) * n_("max_dd"))
        if (self.job.get("no_fade") or self.nuf) and len(items) and not way:   # "Still strong lately" (owner 2026-11-27): no recent fade · nuf: none
            ok = ok & ~tg[:, 0]
        for rr in (self.job.get("realism") or []) if len(items) else []:   # the smart optimizer: realistic trailing only (engine/auto.py)
            v = lambda q: (np.asarray(self.knobs[q[0]]["values"], float)[combos[:, q[0]]] if q[0] is not None    # noqa: E731
                           else np.full(len(combos), float(q[1])))
            xs, ys = v(rr["x"]), v(rr["y"])
            real = (ys <= rr.get("ratio", 0.75) * xs + 1e-9) | ((xs == rr["orig"][0]) & (ys == rr["orig"][1]))
            ok, free = ok & real, free & real
        if self.job.get("tf_rule") and len(items):              # the timeframe rule (owner 2026-12-15, engine/tfrule.py): never ranked
            from .tfrule import mask as _tf_mask
            same_tf = _tf_mask(self.job["base"], self.knobs, combos, self.job["tf_rule"])
            ok, free = ok & same_tf, free & same_tf
        band = self.job.get("trades_band")                      # the LENS Agent's "around N trades" (owner 2026-12-13: ±10 %, never past ±20 %)
        if band and len(items):                                   # whole-period trades inside the band; none → those nearer to it than the
            tt = M[:, 2 * NF + ni]                                # quant the search began from (a step on the way); none of those → as before
            inb = ok & (tt >= band[0]) & (tt <= band[1])
            if inb.any():
                ok = inb
            elif self.cur is not None:
                mid = (band[0] + band[1]) / 2
                near = ok & (np.abs(tt - mid) < abs(float(self.cur[2 * NF + ni]) - mid))
                if near.any():
                    ok = near
        fade_aim = self.job.get("aim") == "fade"
        n_gone = 0
        if fade_aim and len(items) and self.cur is not None:      # remove the fade: no deeper worst fall than the quant now (whole period)
            ok = ok & (M[:, 2 * NF + FIELDS.index("max_dd")] <= self.cur[2 * NF + FIELDS.index("max_dd")] + 1e-9)
            gone = ok & self.fade_gone(M)                          # … and, when any setting has it, only those whose fade is gone —
            n_gone = int(gone.sum())                               # keeping ≥ 90 % of the quant's profit when any can (a fade "fixed" by
            kp = ok & (M[:, 2 * NF + FIELDS.index("profit")] >= 0.9 * self.cur[2 * NF + FIELDS.index("profit")])   # earning a third is no fix)
            for m_ in (gone & kp, gone, kp):                       # the fade gone keeping the profit · the fade gone · the profit kept
                if m_.any():
                    ok = m_
                    break
        # the ranking number of the first part and of the unseen part: one target, or the goals' score among the settings with enough trades
        if fade_aim:                                              # remove the fade: steadiness over the whole period, 0 … 100
            is_t = np.full(len(items), -1.0)
            if ok.any():
                # the same mix as the smart optimizer's own number (auto.Smart.J): 60 % steadiness, 20 % profit, 20 % worst fall — the last two
                # against the quant now, so a steady setting that earns little does not come first
                c = self.cur
                pr, dd = M[:, 2 * NF + FIELDS.index("profit")], M[:, 2 * NF + FIELDS.index("max_dd")]
                if c is not None:
                    cp, cd = c[2 * NF + FIELDS.index("profit")], c[2 * NF + FIELDS.index("max_dd")]
                    rp = np.clip((pr - cp) / max(abs(cp), 1e-6), -1, 1)
                    rd = np.clip((cd - dd) / max(abs(cd), 1e-6), -1, 1)
                else:
                    rp = rd = np.zeros(len(pr))
                is_t[ok] = (100 * (0.6 * self.steady(M) + 0.2 * (1 + rp) / 2 + 0.2 * (1 + rd) / 2))[ok]
            oos_t = is_t.copy()
        elif self.goals:
            is_t, oos_t = np.full(len(items), -1.0), np.full(len(items), -1.0)
            if ok.any():
                jp = self.jp
                if isinstance(M, np.ndarray):
                    is_t[ok], oos_t[ok] = score(M[ok, jp:jp + NF], self.goals, self.jtg), score(M[ok, NF:2 * NF], self.goals, self.tg)
                else:                                                # the store: only the goals' columns are read
                    from .sweep import Part
                    is_t[ok], oos_t[ok] = score(Part(M, ok, jp), self.goals, self.jtg), score(Part(M, ok, NF), self.goals, self.tg)
        else:
            ti = FIELDS.index(T)
            is_t, oos_t = M[:, self.jp + ti] if len(items) else np.zeros(0), M[:, NF + ti] if len(items) else np.zeros(0)
        _trace("ok, tags, scores")
        trd = M.col(ni) if hasattr(M, "col") else (M[:, ni] if len(items) else np.zeros(0))
        if _rep() and len(items):                                  # enough trades first, then by the target (np.lexsort's order)
            oi, ni_ = np.flatnonzero(ok), np.flatnonzero(~ok)
            order = np.concatenate([oi[core.argsort(-is_t[oi])], ni_[core.argsort(-is_t[ni_])]])
            del oi, ni_
        else:
            order = np.lexsort((-is_t, ~ok)) if len(items) else np.zeros(0, int)
        part = lambda r, k: dic(r[k * NF:(k + 1) * NF])
        lean = getattr(M, "vmap", None) is not None                # a lean store: a shown row is worked out whole (the same numbers)
        whole = {}

        def wholes(ix):
            """the whole rows of settings ix of a lean store (on the sweep's threads while its plan is alive)"""
            cs = [tuple(int(x) for x in combos[i]) for i in ix]
            cs = [c for c in dict.fromkeys(cs) if c not in whole]
            plan = getattr(self, "_plan", None)
            got = plan.many(cs, rows=True, threads=core.THREADS) if plan is not None and cs else False
            for c in cs:
                whole[c] = got[c][0] if got else self.row(*self.trades(c))

        def rowof(i):
            if not lean:
                return M[i]
            c = tuple(int(x) for x in combos[i])
            if c not in whole:
                wholes([i])
            return whole[c]

        # every ranking row's P&L line, while the sweep's plan is alive
        lines = [] if lean_rep or not len(items) else self.lines([combos[i] for i in order[:100] if ok[i]])
        if lean:
            wholes(order[:100])
        views = None
        if self.job.get("_views") and not lean_rep and len(items):    # the output's other lists (engine/views.py)
            from . import views as VW
            try:
                views = VW.build(self, combos, M, ok, free, tg, order, is_t, oos_t, int(self.job["_views"]))
            except Exception:                                      # noqa: BLE001 — the report itself is never lost for them
                import traceback
                traceback.print_exc()
            _trace("views")
        # the plan stays through the robustness steps when the memory allows (the shown rows after it on the sweep too), else it goes now
        if len(items) and _mem_free() < 40 * 8 * len(items) + 1.5e9:
            self.release()
        _trace("lines")

        if hasattr(M, "_c"):                                       # (the store's kept columns: the robustness steps read their own)
            M._c.clear()
        R, rp, rinfo = self.robustness(combos, M, ok, is_t) if len(items) else (np.zeros(0), {}, None)
        _trace("robustness")
        if views:
            views = VW.finish(views, R, [str(d) for d in self.days])

        def full(i):
            Mi = rowof(i)
            i_s, o_s = part(Mi, 0), part(Mi, 1)
            if self.goals:
                i_s["score"], o_s["score"] = float(is_t[i]), float(oos_t[i])
            ro = self.ro // NF
            out_ = {"combo": combos[i].tolist(), "is": i_s, "oos": o_s, "all": part(Mi, 2), "ok": bool(ok[i]), "holds": holds(i_s, o_s),
                    "prev": part(Mi, ro), "recent": part(Mi, ro + 1), "fade": bool(tg[i, 0]), "beats": bool(tg[i, 1]), "whole": self.whole(Mi)}
            if len(R) and not np.isnan(R[i]):
                out_["robust"] = {"score": float(R[i]), **{k: (None if np.isnan(rp[k][i]) else round(float(rp[k][i]), 3)) for k in rp}}
            return out_
        if lean and rinfo:                                         # (the robust ones' whole rows in one batch)
            wholes(self._top_robust(R, ok))
        top = [full(i) for i in order[:100]]
        _trace("top 100")
        closest = None
        if (self.only_better or self.nuf) and not lean_rep and not fade_aim and self.cur is not None and not ok.any() and free.any():     # none passes: the closest one
            f_, c_ = (lambda k: self.jp + FIELDS.index(k)), self.cur
            col = lambda k: np.asarray(M[:, f_(k)], float)                                                                  # noqa: E731
            free = free & (col("profit") > 0) & ~((col("profit") == c_[f_("profit")]) & (col("trades") == c_[f_("trades")]) & (col("max_dd") == c_[f_("max_dd")]))
            if free.any():
                far = behind(self.focus, self.must, col, lambda k: c_[f_(k)], self.jtg) + 0.3 * tg[:, 0]
                closest = full(int(np.flatnonzero(free)[np.argmin(far[free])]))
        pick, robust, yres = None, None, None
        if rinfo:                                                  # the recommended: the most robust among the top quarter by the goals
            V = np.flatnonzero(ok)
            cand = V[rinfo["rank"][V] >= 0.75] if (rinfo["rank"][V] >= 0.75).any() else V
            # np.lexsort((-is_t[cand], -R[cand]))[0]: the highest robustness, then the highest ranking number, then the first (one pass)
            rc = R[cand]
            c1 = cand[rc == rc.max()]
            ic = is_t[c1]
            pick = int(c1[np.flatnonzero(ic == ic.max())[0]])
            del c1, ic
            if not lean_rep:                                       # the worst-year test (engine/years.py): the searches that choose the
                from . import years as Y                           # numbers themselves take the first of the most robust ones that
                ys = [pick]                                        # survives its worst year; a manual one only shows it
                if self.job.get("year_test"):
                    near = np.flatnonzero(rc >= np.partition(rc, len(rc) - Y.TRY)[len(rc) - Y.TRY]) if len(rc) > Y.TRY else np.arange(len(rc))
                    ys += [int(i) for i in cand[near[np.lexsort((-is_t[cand[near]], -rc[near]))]] if int(i) != pick]
                at = lambda c: apply(self.base, self.knobs, c)     # noqa: E731
                k_, y_, now_, n_ = Y.choose(self, [tuple(int(x) for x in combos[i]) for i in ys], at)
                yres, pick = Y.result(y_, now_, n_), ys[k_]
                _trace("worst year")
            del rc
            rb = full(pick)
            x = rb["robust"]
            checks = [["plateau", x["plateau"] >= 0.6, "Its neighbouring settings are good too (not a lone peak)"],
                      ["holds", rb["holds"], "It made money on the unseen days, with at least half its steadiness"],
                      ["dsr", x["dsr"] >= 0.95, f"Its Sharpe ratio is real with 95 % confidence after testing {rinfo['trials']:,} settings"],
                      ["consistency", (x["blocks_up"] or 0) >= 0.6 * self.S if self.S else x["consistency"] >= 0.6,
                       f"Profitable in {int(x['blocks_up'] or 0)} of {self.S} stretches of the ranked days" if self.S else "Consistent through the ranked days"]]
            if x.get("pieces") is not None:
                checks.insert(2, ["walk", x["pieces"] >= 3, f"Made money in {int(x['pieces'])} of the 4 later pieces (walk-forward)"])
            robust = {**rb, "checks": checks, "rank_pct": round(100 * float(rinfo["rank"][pick]), 1), "same_as_best": bool(order[0] == pick)}
        valid = order[ok[order]] if len(items) else order
        best = top[0] if top and top[0]["ok"] else None
        out = {
            "summary": {"tested": self.tested(), "valid": int(ok.sum()), "planned": self.planned, "total": self.total, "seconds": round(seconds, 1),
                        "stopped": self.stopped, "best": best and {"combo": best["combo"], "is": best["is"], "oos": best["oos"], "holds": best["holds"]},
                        "held": sum(1 for x in top[:10] if x["ok"] and x["holds"]), "better": n_better, "focus": self.focus, "must": self.must, **({"tg": self.tg_all} if self.tg_all else {}),
                        **({"closest": closest} if closest else {}), "only_better": self.only_better, "no_fade": bool(self.job.get("no_fade")),
                        **({"no_unseen_fade": True, "unseen_ok": int((free & ~tg[:, 0]).sum()) if len(items) else 0} if self.nuf else {}),
                        **({"aim": "fade", "fade_gone": n_gone} if fade_aim else {}),
                        "engine": getattr(self, "engine", None), **({"engine_note": self.sweep_off} if getattr(self, "sweep_off", None) else {})},
            "recent_pct": self.rpct, "recent_day": self.days[self.rs],
            "current": self.cur is not None and {"all": dic(self.cur[2 * NF:3 * NF]), "is": dic(self.cur[:NF]), "oos": dic(self.cur[NF:2 * NF]),
                                                 "prev": dic(self.cur[self.ro:self.ro + NF]),
                                                 "recent": dic(self.cur[self.ro + NF:self.ro + 2 * NF]), "fade": self.tags(self.cur)[0]},
            "days": [self.days[0], self.days[-1]], "split_day": self.days[self.split], "in_days": self.split, "out_days": D - self.split,
            # the data starts too close to the quant's start for the longest setting's warm-up: the search traded from a later day
            "late": self.mk.days[self.mk.first] != self.mk.wanted,
            "top": top,
            "all": [[*combos[i].tolist(), round(float(is_t[i]), 2), round(float(oos_t[i]), 2), int(trd[i]), int(ok[i])] for i in order[:UI_ROWS]],
            "goals": self.goals,
            "breadth": {"is_profitable": round(100 * float((M[valid, 0] > 0).mean()), 1) if len(valid) else 0,
                        "oos_profitable": round(100 * float((M[valid, NF] > 0).mean()), 1) if len(valid) else 0},
            "importance": self.importance(combos[valid], is_t[valid]),
            "walk": None if lean_rep else self.walk(combos, M, ok, rowof),
            "robustness": rinfo and {"pbo": rinfo["pbo"], "trials": rinfo["trials"], "sr0": rinfo["sr0"],
                                     "top": [full(int(i)) for i in self._top_robust(R, ok)]},
        }
        if lines:
            out["top_lines"] = lines
        if views:
            out["_views"] = views                                  # (taken out by the runner: its own table, never in the result)
        if self.refd:                                              # the finder: the references' cumulative profit per day (the together chart)
            out["corr_refs"] = np.cumsum(np.sum(self.refd, axis=0)).round(2).tolist()
        out["summary"]["robust"] = robust
        if yres:
            out["years"] = yres
        _trace("importance, walk-forward, robust top")
        if best and not lean_rep:
            di, pnl = self._tc(tuple(best["combo"]))
            daily = np.bincount(di, weights=pnl, minlength=D)
            cum, traded = np.cumsum(daily), np.bincount(di, minlength=D) > 0
            out["best_equity"] = [[self.days[i], round(float(cum[i]), 2)] for i in range(D) if traded[i]]
            mc_t = self._tc(tuple(robust["combo"])) if robust else None
            out["mc"] = monte_carlo((mc_t[1] if mc_t else pnl), self.rng)           # Monte Carlo of the recommended setting
            out["mc_of"] = "recommended" if robust else "best"
            # the curves of the top settings together (owner 2026-11-24: "the graph of all the top tests, click one for its details")
            curves = []
            for r in [x for x in top if x["ok"]][:TOP_CURVES] + ([robust] if robust and not any(x["combo"] == robust["combo"] for x in top[:TOP_CURVES]) else []):
                t = self._tc(tuple(r["combo"]))
                if t is None:
                    continue
                d_, p_ = t
                cm, tr = np.cumsum(np.bincount(d_, weights=p_, minlength=D)), np.bincount(d_, minlength=D) > 0
                curves.append({"combo": r["combo"], "curve": [[i, round(float(cm[i]), 2)] for i in range(D) if tr[i]],
                               "robust": bool(robust and r["combo"] == robust["combo"])})
            out["top_equity"] = {"days": self.days, "curves": curves}
        if getattr(self, "cur_t", None) is not None and not lean_rep:
            d_, p_ = self.cur_t
            cm, tr = np.cumsum(np.bincount(d_, weights=p_, minlength=D)), np.bincount(d_, minlength=D) > 0
            out["cur_equity"] = [[i, round(float(cm[i]), 2)] for i in range(D) if tr[i]]
            out["mc_now"] = monte_carlo(p_, np.random.default_rng(7))
        return out

    def lines(self, combos):
        """the P&L lines of the ranking's settings (owner 2026-11-28): each line its whole-period cumulative profit on its traded days, at
        most LINE_POINTS points — every setting on the Rust sweep; else (the Python engine) the first TOP_CURVES, then as many as fit
        LINE_SECONDS"""
        D, out, t0 = len(self.days), [], time.monotonic()
        plan = getattr(self, "_plan", None)
        got = plan.many(combos, trades=True, threads=core.THREADS) if plan is not None else False
        fast = got is not False
        self._tcache = {}
        for k, c in enumerate(combos):
            if not fast and k >= TOP_CURVES and time.monotonic() - t0 > LINE_SECONDS:
                break
            c = tuple(int(x) for x in c)
            t = (got[c][1] if got[c] is not None else None) if fast else self.trades(c)
            if t is None:
                continue
            if k < TOP_CURVES:                                     # (the first ones' trades kept: their whole curves, the best's Monte Carlo)
                self._tcache[c] = t
            d_, p_ = t
            cm, tr = np.cumsum(np.bincount(d_, weights=p_, minlength=D)), np.bincount(d_, minlength=D) > 0
            ix = np.flatnonzero(tr)
            if len(ix) > LINE_POINTS:                              # every k-th traded day, the first, the last, the highest, the lowest
                v = cm[ix]
                keep = np.unique(np.concatenate([np.linspace(0, len(ix) - 1, LINE_POINTS - 2).round().astype(int), [int(np.argmax(v)), int(np.argmin(v))]]))
                ix = ix[keep]
            ln = {"combo": list(c), "curve": [[int(i), round(float(cm[i]), 2)] for i in ix]}
            if self.refd:                                          # the finder: its correlation with the references (ranked days, as the
                from .auto import corr_two                         # search measures it) and over the whole period
                dl, sp = np.bincount(d_, weights=p_, minlength=D).astype(np.float64), self.split
                ln["corr"] = round(max(corr_two(dl[:sp], rd[:sp]) for rd in self.refd), 3)
                ln["corr_all"] = round(max(corr_two(dl, rd) for rd in self.refd), 3)
            out.append(ln)
        return out

    def _tc(self, combo):
        """a setting's trades: kept by lines() for the first ones, else worked out (trades_fast)"""
        t = self.__dict__.setdefault("_tcache", {}).get(tuple(combo))
        return t if t is not None else self.trades_fast(tuple(combo))

    def _top_robust(self, R, ok):
        """the 20 most robust settings with enough trades — ties in the order tested (a stable sort: the same on every computer)"""
        ix = np.flatnonzero(ok)
        o = core.argsort(-R[ix]) if _rep() else np.argsort(-R[ix], kind="stable")
        return ix[o[:20]]

    def importance(self, combos, x):
        """η² of each knob: the share of the spread of the in-sample results explained by that knob's value (0 – 100 %)"""
        out = []
        if len(x) < 3:
            return out
        tot = float(((x - x.mean()) ** 2).sum())
        for k, knob in enumerate(self.knobs):
            if len(knob["values"]) < 2:
                continue
            g = combos[:, k]
            cnt = np.bincount(g, minlength=len(knob["values"]))
            sm = np.bincount(g, weights=x, minlength=len(knob["values"]))
            have = np.flatnonzero(cnt)
            means = [[knob["values"][j], round(float(sm[j] / cnt[j]), 2), int(cnt[j])] for j in have]
            between = float((cnt[have] * (sm[have] / cnt[have] - x.mean()) ** 2).sum())
            out.append({"knob": k, "eta": round(100 * between / tot, 1) if tot > 0 else 0.0, "means": means})
        return sorted(out, key=lambda v: -v["eta"])

    def walk(self, combos, M, ok, rowof=None):
        """anchored walk-forward in 5 pieces: choose on everything before a piece, trade that piece"""
        rowof = rowof or (lambda i: M[i])
        if self.edges is None or ok.sum() < 2:
            return None
        e = self.edges
        ni = FIELDS.index("trades")
        wins, eq, cum, chosen = [], [], 0.0, {}
        for i in range(1, 5):
            base = 3 * NF + (i - 1) * 2 * NF                       # this piece's training numbers, then its test numbers
            need = max(3, int(self.min_trades * e[i] / self.split))
            cand = np.flatnonzero(ok & (M[:, base + ni] >= need))
            w = {"train": [self.days[0], self.days[e[i] - 1]], "test": [self.days[e[i]], self.days[e[i + 1] - 1]]}
            if not len(cand):
                wins.append({**w, "combo": None})
                continue
            if self.goals:
                if isinstance(M, np.ndarray):
                    train = score(M[cand, base:base + NF], self.goals, self.tg)
                else:
                    from .sweep import Part
                    train = score(Part(M, cand, base), self.goals, self.tg)
            else:
                train = M[cand, base + FIELDS.index(self.T)]
            b = int(cand[np.argmax(train)])
            b_target = float(np.max(train))
            combo = tuple(combos[b].tolist())
            if combo not in chosen:                                # its trades, once, for the joined curve
                chosen[combo] = self._tc(combo)
            di, pnl = chosen[combo]
            m = (di >= e[i]) & (di < e[i + 1])
            daily = np.bincount(di[m] - e[i], weights=pnl[m], minlength=e[i + 1] - e[i])
            traded = np.bincount(di[m] - e[i], minlength=e[i + 1] - e[i]) > 0
            for j in range(len(daily)):
                cum += float(daily[j])
                if traded[j]:
                    eq.append([self.days[e[i] + j], round(cum, 2)])
            rb = rowof(b)
            wins.append({**w, "combo": list(combo), "train_target": round(b_target, 2), "train_profit": round(float(rb[base]), 2),
                         "result": dic(rb[base + NF:base + 2 * NF])})
        done = [w for w in wins if w["combo"] is not None]
        return {"windows": wins, "equity": eq, "profit": round(sum(w["result"]["profit"] for w in done), 2),
                "profitable": sum(1 for w in done if w["result"]["profit"] > 0), "same": len({json.dumps(w["combo"]) for w in done}) == 1 and len(done) > 1}


def monte_carlo(pnl, rng):
    """the trades re-drawn in random order, with replacement: the spread of the final profit and of the worst fall"""
    n = len(pnl)
    if n < 10:
        return None
    S = int(min(MC_SAMPLES, max(200, 4_000_000 // n)))
    cum = np.cumsum(pnl[rng.integers(0, n, (S, n))], axis=1)
    final = cum[:, -1]
    curve = np.concatenate([np.zeros((S, 1)), cum], axis=1)
    dd = (np.maximum.accumulate(curve, axis=1) - curve).max(axis=1)
    act = np.concatenate([[0.0], np.cumsum(pnl)])
    lo, hi = np.percentile(final, [0.5, 99.5])
    cnt, edges = np.histogram(np.clip(final, lo, hi), bins=30, range=(lo, hi) if hi > lo else None)
    pct = lambda a, q: round(float(np.percentile(a, q)), 2)
    return {"samples": S, "trades": n, "prob_loss": round(float((final < 0).mean() * 100), 1),
            "profit": {"p5": pct(final, 5), "p50": pct(final, 50), "p95": pct(final, 95)}, "dd": {"p50": pct(dd, 50), "p95": pct(dd, 95), "p99": pct(dd, 99)},
            "actual": {"profit": round(float(pnl.sum()), 2), "dd": round(float((np.maximum.accumulate(act) - act).max()), 2)},
            "hist": [[round(float(edges[i]), 2), round(float(edges[i + 1]), 2), int(cnt[i])] for i in range(len(cnt))]}


_W = {}
KEEP_LAST = False                                             # bench_opt.py sets it to read run.last; never in the engine (it holds the chains)


CHAINS_ROOM = 5e9                                               # a genetic run's grids keep the option chains while this much is free (the next step needs them)


def mem_used():
    """what the engine's container really needs: its processes' memory, the shared blocks (indicator variants, the gene bank) and what the
    system has already moved to the disk (2026-12-25: that part was left out — the memory looked free while 6.7 GB lay on the disk, so 16
    helper cores were forked again and the main process read its own data back at 50 MB/s). File pages are given back, they do not count"""
    st = dict(x.split() for x in open("/sys/fs/cgroup/memory.stat"))
    try:
        swap = int(open("/sys/fs/cgroup/memory.swap.current").read())
    except (OSError, ValueError):
        swap = 0
    return int(st["anon"]) + int(st.get("shmem") or 0) + swap


def _mem_free():
    """bytes this process may still take: the engine container's memory limit less what it uses (no limit: the machine's free memory)"""
    try:
        lim = open("/sys/fs/cgroup/memory.max").read().strip()
        # the container's own memory, not the file pages (the store's file read through a map: the system gives those back)
        anon = mem_used()
        if lim != "max":
            return int(lim) - anon
    except (OSError, ValueError, KeyError):
        pass
    try:
        return int(next(x for x in open("/proc/meminfo") if x.startswith("MemAvailable")).split()[1]) * 1024
    except (OSError, StopIteration, ValueError):
        return 0


def trim():
    """the memory this process has freed goes back to the computer (glibc keeps it otherwise)"""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def _eval_many(combos):
    """a batch of settings in one core of a split search → [(combo, row)]"""
    s = _W["s"]
    out = []
    for c in combos:
        r = s.trades(c)
        out.append((c, None if r is None else s.row(*r)))
    return out


def _eval(combo):
    """one setting, in a core of a split search (a forked copy of the search: the market data is shared, not copied)"""
    s = _W["s"]
    r = s.trades(combo)
    return combo, (None if r is None else s.row(*r))


def pack_done(done):
    """the tested settings → bytes (numpy, no pickle): their combos, their rows, which were valid"""
    keys = list(done)
    width = max((len(r) for r in done.values() if r is not None), default=0)
    rows, ok = np.full((len(keys), width), np.nan), np.zeros(len(keys), bool)
    for i, k in enumerate(keys):
        if done[k] is not None:
            rows[i], ok[i] = done[k], True
    buf = io.BytesIO()
    # (nothing tested yet — a Stop during the Rust sweep, whose rows are not kept here: O883 2026-12-05 failed on the empty reshape instead of
    # being cancelled)
    combos = np.array(keys, np.int32).reshape(len(keys), -1) if keys else np.zeros((0, 0), np.int32)
    np.savez_compressed(buf, combos=combos, rows=rows, ok=ok)
    return buf.getvalue()


def unpack_done(blob):
    z = np.load(io.BytesIO(blob), allow_pickle=False)
    return {tuple(int(x) for x in c): (r.copy() if o else None) for c, r, o in zip(z["combos"], z["rows"], z["ok"])}


def pack_sweep(state, meta):
    """a paused / stopped sweep (owner 2026-12-05): each setting's state (0 untested · 1 tested · 2 invalid) + the store's layout and file"""
    buf = io.BytesIO()
    np.savez_compressed(buf, sweep_state=np.asarray(state, np.uint8), sweep_meta=np.frombuffer(json.dumps(meta).encode(), np.uint8))
    return buf.getvalue()


def unpack_ck(blob):
    """a checkpoint → (settings tested as a dict | None, the sweep's (state, meta) | None)"""
    z = np.load(io.BytesIO(blob), allow_pickle=False)
    if "sweep_state" in z.files:
        return None, (z["sweep_state"].copy(), json.loads(bytes(z["sweep_meta"]).decode()))
    return unpack_done(blob), None


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, resume=None, save=None, spent=0.0, cur_of=None, sweep_resume=None):
    """the whole search → the report (cores > 1: the settings are tested on that many cores at once; keep: bytes of option chains to
    hold in memory for every setting and every core — all of the period's when they fit, else the ones the quant itself reads)"""
    t0 = time.monotonic()
    s = Search(job, market, lot, progress, seconds, resume=resume, save=save, spent=spent)
    s.sweep_resume = sweep_resume                                 # (a paused / stopped grid on the sweep: its states + results file)
    market.keep(keep)
    try:
        if keep:
            market.keep_all()
        # the quant itself once, before the cores split: its indicators worked out and pinned for every setting and core (and, when the
        # chains did not all fit, the ones it reads kept)
        # (job["cur_base"]: the quant as it is, when the search added numbers it does not have — optimise.add_missing, 2026-12-24)
        s.cur_t = s.counted(Run(normalize(job.get("cur_base") or job["base"]), market, lot, cache=s.cache, lean=True).run())   # its trades (its curve on the result page)
        s.cur = s.row(*s.cur_t)                                    # and its own numbers: "the current"
        if cur_of is not None:                                     # the smart optimizer: compared with the quant as it was (engine/auto.py)
            s.cur, s.cur_t = cur_of
    finally:
        market.keep(0)
    t_load = time.monotonic() - t0                                # the phases' times: the setup's estimate is measured from them
    s.cache.pin()
    if s.cur is not None:                                         # a checkpoint from an engine that kept other numbers a row: test those again
        s.resumed = {k: r for k, r in s.resumed.items() if r is None or len(r) == len(s.cur)}
    s._ck = time.monotonic()                                      # the first checkpoint a minute after the data is ready
    plan = None
    if core.on():                                                 # round 54: the grid on the Rust sweep, when it takes this quant · round 66:
        from . import sweep                                       # the sampled search too (its settings in batches on the sweep's threads)
        s.load_cores = cores                                      # (the indicator variants are worked out on the cores)
        plan = sweep.plan_for(s)
        if plan is not None and job["method"] != "grid" and (plan.lazy or plan.lazy2):
            s.sweep_off = "the indicator variants do not fit the memory together (a sampled search needs them all at once)"
            plan.free()
            plan = None
        if plan is None:                                           # (the reason in the engine's log and the report — a slow search is no mystery)
            print(f"optimizer: the Rust sweep did not take this search — {getattr(s, 'sweep_off', '?')}; the Python engine runs it", flush=True)
    s.engine = "sweep" if plan is not None else "python"
    if plan is not None and job["method"] != "grid":
        s._plan, s.sweep_threads = plan, max(1, int(cores))        # (the report's P&L lines come from the plan too; Search.release frees it)
    if plan is None and cores > 1 and s.planned > cores:
        _W["s"] = s
        # the cores share the loaded data (fork, copy-on-write): gc.freeze keeps Python's garbage collector in each core from writing into
        # every object it inherited — that turned the shared memory into each core's own (~0.6 GB a core in a 1-lakh test, round 53)
        # and the memory this process freed (the chains' unpacking, the quant's own run) goes back first: left in its heap, every core reused
        # those inherited free blocks and so made its own copy of them — ~0.65 GB a core instead of ~0.35 (round 53)
        gc.collect()
        trim()
        gc.freeze()
        s.pool, s.cores = mp.get_context("fork").Pool(cores), cores
    t1, n0 = time.monotonic(), len(s.resumed)                     # (settings carried over from a stopped run are not timed)
    try:
        if plan is not None and job["method"] == "grid":
            s.sweep(plan, cores)
        else:                                                     # (the sampled search: its batches on the sweep — test_many — when it has one)
            s.grid() if job["method"] == "grid" else s.genetic()
        if job["method"] != "grid":
            s.probe()
    except TimeUp:
        s.stopped = "time"
    except BaseException:                                         # stopped or failed: what it tested is kept for Resume
        s.checkpoint(now=True)
        s.release()
        if plan is not None:
            plan.free()
        raise
    finally:
        if s.pool:
            shut_cores(s.pool)
            s.pool = None
        _W.pop("s", None)                                         # the search (and its market's option chains) let go when it ends
        gc.unfreeze()
        # (the sweep's plan lives on until the report has the ranking's P&L lines: Search.release)
    if job["method"] == "grid" and getattr(s, "_store", None) is None:   # the rows in the grid's own order (the cores: any order)
        s.done = {c: s.done[c] for c in itertools.product(*map(range, s.sizes)) if c in s.done}
    run.last = s if KEEP_LAST else None                           # the benchmark / exactness checks read every tested row from it
    t2 = time.monotonic()
    if progress:                                                  # every setting tested: the screen says the report is being prepared
        progress(s.tested(), 0)
    core.THREADS = max(1, int(cores))                              # the report's heavy steps on the search's cores (round 57)
    from . import sweep as SW
    SW.Cols.THREADS = core.THREADS
    try:
        rep = s.report(time.monotonic() - t0)
        n = max(0, s.tested() - n0 - (getattr(plan, "resumed_n", 0) if plan is not None else 0))
        rep["summary"]["phases"] = {"load": round(t_load, 1), "test": round(t2 - t1, 1), "report": round(time.monotonic() - t2, 1),
                                    "tested": n, "rate": round(n / max(1e-3, t2 - t1), 1), "engine": s.engine,
                                    **({"same": int(s.skipped)} if getattr(s, "skipped", 0) else {})}
        return rep
    finally:
        s.release()
        if plan is not None:
            plan.free()
            if not KEEP_LAST:
                plan.drop_rows(s)
