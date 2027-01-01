"""Adjustment Research (owner 2026-12-15: "the searches only consider the entry and exit … we can make n number money only from the
adjustment legs … all the research in my control rather than the random loops"; round 3, the same day: "the mutation and optimization won't
bring the proper reversal trades, and the system does not notice my existing reversal — it creates a new one … if I choose optimization
under the adjustment I want all the options the real optimization has; the mutation must add any number of indicators or Math to the
adjustment … a reversal only after the main trade closes, to re-use the same funds … the research page exactly like the optimization or the
mutation, with the additional stats of the adjustment legs").

The quant's own entry, exit and legs stay FROZEN (and so does an adjustment that is really your exit). Steps:

  0 sense      your own adjustments, grouped into units (an adjustment that opens a leg + the ones that only close that leg) and named by
               family from the leg they open against your main leg: reverse / scale / repair / quick exit / your exit (units()).
  1 ready-made each family chosen: YOUR OWN ones first (their numbers searched as they are; a reverse trade with "only after your trade
               closes": the same opening once your leg has closed), then each ready-made one INSTEAD of yours (Swap) — or, with none of
               your own, the ready-made ones added. Each way = its numbers on the optimizer's Rust sweep within its share of the budget;
               the best of each family, then the winners all together; the best of those is where the next step starts.
               reverse  the trade turns against you: a small opposite option trade ("keep and hedge" — more money while both run —,
                        "flip", "after your leg closes in a loss", "after it closes, when the trend turns" — the same money)
               quick    N minutes after the entry the trade is still not working: close it
               scale    the trade runs your way: a buyer adds lots, a writer the trend-side buy (never adds to a loser)
               repair   straddle / strangle: re-centre, roll in, close the other side, buy a wing
  2 the mode   Optimization (AdjSmart = the genetic optimization, auto.Smart, on the adjustments only: its two paths of rounds, its aims,
               a better exit for the adjustment legs, a filter on when they open and a target only if needed) · Mutation (AdjMut: a
               genetic search adding any number of indicator / Math conditions to when an adjustment opens and as new exits for its legs,
               removing its conditions, moving its numbers) · Ready-made only (no step 2).
  3 final      the final grid on the adjustments' numbers (the ranking you see), the pick re-run as an ordinary backtest — the
               optimizer's own report, + "adjres": your adjustments sensed, every way tried, the other good choices, what each
               adjustment did (its legs' wins, losses, money, the trades it rescued).
Every candidate is an ordinary backtest on the Rust kernel (the sweep checked against the Python engine); every choice on the ranked days,
the unseen days shown as they are; every stop loss 10 % or more (the owner's live rules).
"""
import copy
import heapq
import math
import os
import time

import numpy as np

from . import auto as A, core, lines as LN, optimise as O, tfrule as TF, volsrc
from .sim import Run
from .strategy import Invalid, normalize

FAMS = {"reverse": "Reverse trade", "quick": "Quick exit", "scale": "Scaling", "repair": "Straddle / strangle repair"}
ORDER = ("reverse", "quick", "scale", "repair")
MIN_VARIANT = 20                # the optimizer's smallest sampled search
MODES = ("ready", "optimize", "mutate")   # how the adjustments are searched (owner 2026-12-15): ready-made numbers · + remove and tune
                                          # everything about the adjustments · + indicator conditions added to the adjustments (mutation)
MODE_SHARE = 0.4                # optimize / mutate: the ready-made research gets this share of the budget, the mode the rest
FLAGS = ("exited", "entered", "exited_loss", "exited_profit", "moved_to_cost")    # a leg's yes / no numbers: the adjustment's shape
# Qubit's indicator list (frontend quantman.jsx: Q_IND + Q_SEEN_NAME) + Math / Previous value / Signal — a Mutation gene outside it, or one
# reading more than 5 candles back (Qubit's Previous Value list ends at 5), would stop the Qubit fill (owner 2026-12-15: "all must support Qubit")
QUBIT_TYPES = {"candle", "bollinger", "rsi", "cci", "supertrend", "adx", "atr", "cpr", "mrc", "ichimoku", "macd", "tii", "chandelier", "yesterday",
               "candle_at", "keltner", "aroon", "williams_r", "fisher", "ema", "sma", "wma", "hma", "vwap", "stochastic", "stoch_rsi", "psar",
               "halftrend", "donchian", "roc", "mfi", "lastn", "math", "prev", "signal"}
QUBIT_PV = 5
# 2026-12-22 (owner: "it should work on Qubit as well"): the types Qubit's fill (quantman.jsx Q_IND) sets up by itself — VWAP, Half Trend, ROC,
# MFI and Last N Candles are in Qubit's list but become a MANUAL step; Qubit's Stochastic always smooths %K over 3 candles
# (lines.K_SMOOTH, measured 2026-12-31): any other smoothing gives other numbers. The adjustment mutation adds only genes Qubit takes whole (strict)
QUBIT_AUTO = QUBIT_TYPES - {"vwap", "halftrend", "roc", "mfi", "lastn"}


def qubit_ok(items, strict=False):
    """True when Qubit can take every item of a gene (its types, at most 5 candles back); strict: and fills each by itself, the same numbers"""
    def back(o):
        return isinstance(o, dict) and (int(o.get("ago") or 0) > QUBIT_PV or ("math" in o and (back(o["math"][0]) or back(o["math"][2]))))
    for x in items:
        if x.get("type") not in QUBIT_TYPES or (x.get("type") == "prev" and int(x.get("n") or 1) > QUBIT_PV) \
                or (x.get("type") == "yesterday" and int((x.get("params") or {}).get("days") or 1) > 1):     # Qubit: yesterday only
            return False
        if strict and (x.get("type") not in QUBIT_AUTO
                       or (x.get("type") == "stochastic" and int((x.get("params") or {}).get("k_smooth") or 1) != LN.K_SMOOTH)):
            return False
        if any(back(o) for o in x.get("expr") or []) or any(back(o) for o in (x.get("left"), x.get("right"))):
            return False
    return True


MUT_GENES = 160                 # genes the mutation works out once (as many as the memory allows; their levels from the ranked days)
# quality (owner 2026-12-22: "the output of the reverse trade, quick exit or scaling is not up to the best quality … still giving garbage"):
# judged on the ranked days only (the unseen days stay the honest report, round 68)
MIN_ACT, ACT_SHARE = 8, 0.05    # a change must act on at least max(8, 5 % of the ranked days' trades) — fewer is luck, not an edge
COMPLEX = 0.02                  # each piece the mutation adds must lift its number by 2 % (was 0.004: 13 conditions for 7 trades)
SCREEN_SHARE = 0.75             # the gene bank: 3 / 4 the genes that best split the trades your adjustment helped from those it hurt, 1 / 4 drawn
SCREEN_PER = 3                  # at most 3 genes of one kind among the screened ones (RSI at 5 settings is one idea, not five)
ALTS = 10                       # the other good choices shown
SL_MIN = 10                     # owner's rule for every automatic search: a stop loss of 10 % or more (memory: lens_live_rules)


class K(str):
    """a searched number's place inside a template (its key)"""


def _place(adjs, v):
    """the template with its numbers filled in → (adjustments, {key: [paths inside the list]})"""
    at = {}

    def walk(o, path):
        if isinstance(o, K):
            at.setdefault(str(o), []).append(path)
            return v[str(o)]
        if isinstance(o, dict):
            return {k: walk(x, path + (k,)) for k, x in o.items()}
        if isinstance(o, list):
            return [walk(x, path + (i,)) for i, x in enumerate(o)]
        return o
    return walk(adjs, ()), at


def _t(leg, field, op, num):
    return {"left": {"leg": leg, "field": field}, "op": op, "right": {"num": num}}


def _f(leg, field, yes=True):
    """a leg's yes / no number (exited, entered, exited in loss) as "is true / is false" — Qubit's own form for these items"""
    return {"left": {"leg": leg, "field": field}, "op": "is_true" if yes else "is_false"}


def _w(*terms):
    return {"terms": list(terms), "joins": ["AND"] * (len(terms) - 1)}


def _flip(cp):
    return "PE" if cp == "CE" else "CE"


def _leg(main, cp, action, strike, sl, tp=None, lots=None):
    g = {"segment": "option", "expiry": main["expiry"], "cp": cp, "strike": strike, "lots": lots or main["lots"], "action": action,
         "sl": {"unit": "pct", "value": sl}, "tp": {"unit": "pct", "value": tp} if tp is not None else None}
    if main.get("script"):
        g["script"] = main["script"]
    return g


def _open(g):
    return {"do": "open", "leg": g}


def _close(n):
    return {"do": "close", "leg": n}


def _sl_levels(main, shares=(0.3, 0.5, 0.7), fallback=(5, 10, 15, 20)):
    """a loss % trigger as a share of the main leg's own stop loss (its % stop), else plain levels"""
    sl = main.get("sl") or {}
    if sl.get("unit") == "pct" and sl.get("value"):
        v = sorted({max(2, int(round(sl["value"] * f))) for f in shares})
        return v if len(v) > 1 else list(fallback)
    return list(fallback)


def _rnd(x):
    return int(round(x)) if abs(x - round(x)) < 1e-9 else round(x, 2)


def _rng(lo, hi, step):
    """round values lo, lo + step … ≤ hi (whole numbers when the step is)"""
    n = int(math.floor((hi - lo) / step + 1e-9)) + 1
    return [_rnd(lo + i * step) for i in range(max(1, n))]


def _sl_fine(main, lo_f=0.2, hi_f=0.9, plain=(2, 40)):
    """the finer levels of a loss % trigger: whole numbers from a fifth to nine tenths of the main leg's % stop loss (under it, or it never
    fires), else plain levels"""
    sl = main.get("sl") or {}
    if sl.get("unit") == "pct" and sl.get("value"):
        lo = max(2, int(round(sl["value"] * lo_f)))
        hi = max(lo + 2, int(round(sl["value"] * hi_f)))
    else:
        lo, hi = plain
    return [_rng(lo, hi, 2), _rng(lo, hi, 1)]


def _thin(vals, n):
    """n of the values, evenly spread, the first and the last kept"""
    if n >= len(vals):
        return list(vals)
    if n <= 1:
        return [vals[len(vals) // 2]]
    return sorted({vals[int(round(i * (len(vals) - 1) / (n - 1)))] for i in range(n)})


class Tpl:
    """one ready-made adjustment: build(nxt) → the adjustments with K places; nums: key → (values, label[, finer levels]); words(v): what it
    does, plainly. The budget decides how finely each number is tried (fit): the values the person sees first, then finer and finer steps
    of round values (owner 2026-12-15: "the same 1 crore budget for the adjustment research")"""

    def __init__(self, fam, key, label, nums, build, words, inds=()):
        self.fam, self.key, self.label, self.build, self.words = fam, key, label, build, words
        self.nums = {k: (v[0], v[1]) for k, v in nums.items()}
        self.fine = {k: [list(x) for x in (v[2] if len(v) > 2 else [])] for k, v in nums.items()}
        self.inds = list(inds)                                     # indicators the template reads (added to the quant with it)

    def size(self):
        return math.prod(len(v) for v, _ in self.nums.values())

    def make(self, base, s0, vals=None, ci=0, grid=None):
        """this adjustment on the quant → (quant, knobs for the optimizer)"""
        return variant(base, s0, self, vals, ci, grid)

    def default(self):
        return {k: vals[len(vals) // 2] for k, (vals, _) in self.nums.items()}

    def levels(self, k):
        """a number's value lists, coarse → fine (each longer than the one before): half the first values, the first values, the finer ones"""
        v = list(self.nums[k][0])
        out = [_thin(v, max(2, (len(v) + 1) // 2)) if len(v) > 2 else v]
        for x in [v] + self.fine[k]:
            if len(x) > len(out[-1]):
                out.append(x)
        return out

    def fit(self, vb):
        """the values of each number within vb settings (every combination tested), every number refined by the same ratio of its first
        values (binary search), capped at its finest steps; the room left then goes to one number at a time. A count between two levels =
        that many values of the finer level, evenly spread (whole numbers). None when even the coarsest values are more than vb"""
        lv = {k: self.levels(k) for k in self.nums}
        low = {k: len(x[0]) for k, x in lv.items()}
        top = {k: len(x[-1]) for k, x in lv.items()}
        mid = {k: len(self.nums[k][0]) for k in lv}

        def counts(r):
            return {k: max(low[k], min(top[k], int(mid[k] * r + 1e-9))) for k in lv}
        if math.prod(low.values()) > vb:
            return None
        lo, hi = 0.0, max(top[k] / mid[k] for k in lv) + 1
        for _ in range(60):
            r = (lo + hi) / 2
            lo, hi = (r, hi) if math.prod(counts(r).values()) <= vb else (lo, r)
        n = counts(lo)
        for k in sorted(lv, key=lambda k: n[k] / top[k]):           # (the room left: the least refined number first)
            rest = math.prod(n.values()) // n[k]
            n[k] = max(n[k], min(top[k], vb // max(1, rest)))
        return {k: _thin(next(x for x in lv[k] if len(x) >= n[k]), n[k]) for k in lv}

def _shape(s0, ci=0):
    """the quant's case ci as the templates read it: its base legs (normalized), the main leg (the first option leg), the next leg number"""
    c = s0["cases"][ci]
    legs = c["legs"]
    opts = [g for g in legs if g["segment"] == "option"]
    nxt = len(legs) + sum(1 for a in c.get("adjustments") or [] for x in a["actions"] if x["do"] == "open") + 1
    return legs, (opts[0] if opts else None), nxt


AFTER_KEYS = ("flip", "after_sl", "turn")      # the reverse trades that open only once your leg is closed: the same money (owner 2026-12-15)


def templates(s0, fam, ci=0, when="any"):
    """the family's templates for this quant (normalized) — [] when it does not apply, with the reason. when = "after": the reverse trade
    only after your leg has closed (owner 2026-12-15: "the reversal after the main trade closes — then I can re-use the same fund; while the
    trade runs I need more funds")"""
    legs, main, nxt0 = _shape(s0, ci)
    if main is None:
        return [], "the quant has no option leg"
    m = main["no"]
    cp, act = main["cp"], main["action"]
    open_m = _f(m, "exited", False)                                # (the main leg still open)
    out = []
    if fam == "reverse":
        rcp = _flip(cp) if act == "buy" else cp                    # the option that gains when yours loses (buy CE → PE; sell CE → CE)
        W, Y = [3, 5, 10, 15, 20, 30], _sl_levels(main)
        S, T, M = [10, 15, 20], [10, 15, 25, 40], [5, 10, 15, 30]
        nums = {"W": (W, "Within minutes of the entry", [_rng(2, 30, 2), _rng(1, 60, 1)]),
                "Y": (Y, "Your leg down by (%)", _sl_fine(main)),
                "S": (S, "Reverse leg stop loss (%)", [_rng(SL_MIN, 30, 5), _rng(SL_MIN, 40, 1)]),
                "T": (T, "Reverse leg target (%)", [_rng(10, 60, 5), _rng(10, 80, 1)]),
                "M": (M, "Close the reverse leg after (minutes)", [_rng(5, 60, 5), _rng(3, 180, 1)])}
        nums3 = {k: nums[k] for k in ("W", "S", "T", "M")}

        def rev(close_main, strike, after_sl=False):
            def build(nxt):
                trig = _w(_f(m, "exited_loss"), _t(m, "since_entry", "at_or_below", K("W"))) if after_sl else \
                    _w(open_m, _t(m, "since_entry", "at_or_below", K("W")), _t(m, "loss_pct", "at_or_above", K("Y")))
                acts = ([_close(m)] if close_main else []) + [_open(_leg(main, rcp, "buy", strike, K("S"), K("T")))]
                return [{"name": "Reverse trade", "when": trig, "actions": acts},
                        {"name": "Reverse trade · time limit", "when": _w(_t(nxt, "since_entry", "at_or_above", K("M"))), "actions": [_close(nxt)]}]
            return build
        st = lambda s: "ATM" if s["by"] == "atm" else f"OTM {s['n']}"                                         # noqa: E731
        for key, label, close_main, strike in (("hedge", "Keep your trade, add the opposite (ATM)", False, {"by": "atm"}),
                                               ("hedge1", "Keep your trade, add the opposite (OTM 1)", False, {"by": "otm", "n": 1}),
                                               ("flip", "Close your trade, take the opposite (ATM)", True, {"by": "atm"})):
            out.append(Tpl(fam, key, label, nums, rev(close_main, strike),
                           lambda v, cm=close_main, s=strike: f"If your leg is down {_rnd(v['Y'])} % within {_rnd(v['W'])} minutes of the entry, "
                           f"{'close it and ' if cm else ''}buy 1 × {st(s)} {rcp} (stop loss {_rnd(v['S'])} %, target {_rnd(v['T'])} %, "
                           f"closed after {_rnd(v['M'])} minutes)"))
        out.append(Tpl(fam, "after_sl", "After your leg closes in a loss, take the opposite (ATM)", nums3, rev(False, {"by": "atm"}, True),
                       lambda v: f"If your leg closes in a loss within {_rnd(v['W'])} minutes of the entry, buy 1 × ATM {rcp} (stop loss "
                                 f"{_rnd(v['S'])} %, target {_rnd(v['T'])} %, closed after {_rnd(v['M'])} minutes)"))
        # the owner's own reversal ("BN 3N - 1 live": after the PE closes under 20 % profit, a CE when the trend is up — price above the
        # Super Trend, RSI above 60 — closed under the Super Trend): after your leg closes without a big profit, the opposite option once the
        # trend has turned that way, closed when the price falls back through the Super Trend (or after M minutes)
        up = rcp == "CE"
        src = next((x.get("source") for x in s0.get("indicators") or [] if x.get("source") in ("spot", "fut")), "spot")
        ids = {x["id"] for x in s0.get("indicators") or []}

        def iid(b):
            n, k = b, 2
            while n in ids:
                n, k = f"{b}{k}", k + 1
            ids.add(n)
            return n
        PX = {"id": iid("ar_px3"), "name": "Price (3 min)", "type": "candle", "tf": 3, "source": src, "params": {"shift": 0}}
        STI = {"id": iid("ar_st3"), "name": "Super Trend 10 3 (3 min)", "type": "supertrend", "tf": 3, "source": src, "params": {"period": 10, "multiplier": 3}}
        RS = {"id": iid("ar_rsi3"), "name": "RSI 14 (3 min)", "type": "rsi", "tf": 3, "source": src, "params": {"period": 14}}
        cl, stv, rsv = {"ind": PX["id"], "out": "close"}, {"ind": STI["id"], "out": "value"}, {"ind": RS["id"], "out": "value"}
        numsT = {"P": ([0, 10, 20], "Your leg closed with profit under (%)", [_rng(-10, 30, 5), _rng(-20, 40, 1)]),
                 "R": (([50, 55, 60, 65] if up else [35, 40, 45, 50]), "RSI 14 (3 min) " + ("at or above" if up else "at or below"),
                       [_rng(50, 70, 1) if up else _rng(30, 50, 1)]),
                 "S": ([10, 12, 15, 20], "Reverse leg stop loss (%)", [_rng(SL_MIN, 30, 2), _rng(SL_MIN, 30, 1)]),
                 "T": ([10, 12, 15, 25], "Reverse leg target (%)", [_rng(10, 40, 2), _rng(10, 60, 1)]),
                 "M": ([15, 30, 60, 120], "Close the reverse leg after (minutes)", [_rng(15, 180, 15), _rng(5, 240, 5)])}

        def turn(nxt):
            trend = [{"left": cl, "op": "above" if up else "below", "right": stv},
                     {"left": rsv, "op": "at_or_above" if up else "at_or_below", "right": {"num": K("R")}}]
            back = {"left": cl, "op": "below" if up else "above", "right": stv}
            return [{"name": "Reverse trade", "when": _w(_f(m, "exited"), _t(m, "profit_pct", "below", K("P")), *trend),
                     "actions": [_open(_leg(main, rcp, "buy", {"by": "atm"}, K("S"), K("T")))]},
                    # (read left to right: (back through the Super Trend OR the time limit) AND the reverse leg is in — so it cannot fire,
                    # and be used up, before the leg opens)
                    {"name": "Reverse trade · trend over", "when": {"terms": [back, _t(nxt, "since_entry", "at_or_above", K("M")), _f(nxt, "entered")],
                                                                     "joins": ["OR", "AND"]}, "actions": [_close(nxt)]}]
        out.append(Tpl(fam, "turn", f"After your leg closes, the opposite when the trend turns ({rcp})", numsT, turn,
                       lambda v: f"After your leg closes with under {_rnd(v['P'])} % profit, once the trend turns {'up' if up else 'down'} (price "
                                 f"{'above' if up else 'below'} the Super Trend 10 3 and RSI 14 {'at or above' if up else 'at or below'} {_rnd(v['R'])}, "
                                 f"3-minute candles), buy 1 × ATM {rcp} (stop loss {_rnd(v['S'])} %, target {_rnd(v['T'])} %; closed when the price "
                                 f"goes back {'below' if up else 'above'} the Super Trend or after {_rnd(v['M'])} minutes)", inds=[PX, STI, RS]))
    elif fam == "quick":
        nums = {"N": ([3, 5, 8, 10, 15, 20, 30, 45], "After minutes", [_rng(2, 60, 2), _rng(1, 120, 1)]),
                "X": ([-10, -5, -3, -1, 0, 2], "Profit at or below (%)", [_rng(-20, 5, 1), _rng(-30, 10, 1)])}

        def build(nxt):
            return [{"name": "Quick exit", "when": _w(open_m, _t(m, "since_entry", "at_or_above", K("N")), _t(m, "profit_pct", "at_or_below", K("X"))),
                     "actions": [_close(g["no"]) for g in legs]}]
        out.append(Tpl(fam, "quick", "Close a trade that is not working", nums, build,
                       lambda v: f"If the trade is not working {_rnd(v['N'])} minutes after the entry (your leg's profit at or below "
                                 f"{_rnd(v['X'])} %), close it"))
    elif fam == "scale":
        N, P, S = [5, 10, 15, 30, 45], [10, 20, 30, 50], [10, 15, 20, 30]
        fN, fP, fS = [_rng(5, 60, 5), _rng(2, 120, 1)], [_rng(10, 60, 5), _rng(5, 100, 1)], [_rng(SL_MIN, 40, 5), _rng(SL_MIN, 50, 1)]
        if act == "buy":
            nums = {"N": (N, "After minutes", fN), "P": (P, "Your leg up by (%)", fP), "S": (S, "Added lot stop loss (%)", fS)}

            def add(nxt):
                return [{"name": "Scale in", "when": _w(open_m, _t(m, "since_entry", "at_or_above", K("N")), _t(m, "profit_pct", "at_or_above", K("P"))),
                         "actions": [_open(_leg(main, cp, "buy", {"by": "atm"}, K("S")))]}]

            def pyr(nxt):
                return add(nxt) + [{"name": "Scale in · second add", "when": _w(open_m, _t(m, "profit_pct", "at_or_above", K("P2"))),
                                    "actions": [_open(_leg(main, cp, "buy", {"by": "atm"}, K("S")))]}]
            out.append(Tpl(fam, "add", "Add 1 lot when it runs your way", nums, add,
                           lambda v: f"If your leg is up {_rnd(v['P'])} % at least {_rnd(v['N'])} minutes after the entry, buy 1 more ATM {cp} "
                                     f"(stop loss {_rnd(v['S'])} %)"))
            out.append(Tpl(fam, "pyramid", "Add twice (pyramid)", {**nums, "P2": ([40, 60, 80, 100], "Second add when up by (%)", [_rng(30, 150, 10), _rng(30, 200, 5)])}, pyr,
                           lambda v: f"If your leg is up {_rnd(v['P'])} % at least {_rnd(v['N'])} minutes after the entry, buy 1 more ATM {cp}; "
                                     f"at {_rnd(v['P2'])} % one more (each stop loss {_rnd(v['S'])} %)"))
        else:
            tcp = _flip(cp)                                        # a writer's trend side: PE sell (up) → CE buy, CE sell (down) → PE buy
            nums = {"N": (N, "After minutes", fN), "P": (P, "Your leg up by (%)", fP), "S": (S, "Trend buy stop loss (%)", fS)}

            def tb(nxt):
                return [{"name": "Trend-side buy", "when": _w(open_m, _t(m, "since_entry", "at_or_above", K("N")), _t(m, "profit_pct", "at_or_above", K("P"))),
                         "actions": [_open(_leg(main, tcp, "buy", {"by": "atm"}, K("S")))]}]
            out.append(Tpl(fam, "trend_buy", f"Add the trend-side buy ({tcp})", nums, tb,
                           lambda v: f"If your {cp} sell is up {_rnd(v['P'])} % at least {_rnd(v['N'])} minutes after the entry, buy 1 × ATM {tcp} "
                                     f"(stop loss {_rnd(v['S'])} %)"))
    elif fam == "repair":
        pair = [g for g in legs if g["segment"] == "option" and g["action"] == "sell"]
        ce = next((g for g in pair if g["cp"] == "CE"), None)
        pe = next((g for g in pair if g["cp"] == "PE"), None)
        if not ce or not pe:
            return [], "no sold CE + PE pair (a straddle / strangle) in the quant"
        base_sl = (ce.get("sl") or {}).get("value") if (ce.get("sl") or {}).get("unit") == "pct" else None
        S = sorted({max(SL_MIN, int(round(base_sl * f))) for f in (0.5, 0.75, 1, 1.5)}) if base_sl else [20, 30, 40, 60]
        slo, shi = (max(SL_MIN, int(round(base_sl * 0.5))), max(SL_MIN + 5, int(round(base_sl * 2)))) if base_sl else (SL_MIN, 100)
        fS = [_rng(slo, shi, 5), _rng(slo, shi, 1)]
        sides = ((ce, pe), (pe, ce))

        def recentre(nxt):
            return [{"name": f"Re-centre the {x['cp']}", "when": _w(_f(x["no"], "exited_loss")),
                     "actions": [_open(_leg(x, x["cp"], "sell", {"by": "atm"}, K("S")))]} for x, _ in sides]

        def roll(nxt):
            return [{"name": f"Roll the {y['cp']} in", "when": _w(_f(x["no"], "exited_loss")),
                     "actions": [_close(y["no"]), _open(_leg(y, y["cp"], "sell", {"by": "atm"}, K("S")))]} for x, y in sides]

        def close_other(nxt):
            return [{"name": f"Close the {y['cp']} too", "when": _w(_f(x["no"], "exited_loss"), _t(x["no"], "since_entry", "at_or_below", K("W"))),
                     "actions": [_close(y["no"])]} for x, y in sides]

        def wing(nxt):
            return [{"name": f"Wing on the {x['cp']}", "when": _w(_f(x["no"], "exited", False), _t(x["no"], "loss_pct", "at_or_above", K("Y"))),
                     "actions": [_open(_leg(x, x["cp"], "buy", {"by": "otm", "n": 2}, 50))]} for x, _ in sides]
        out += [Tpl(fam, "recentre", "Re-centre the side that hit its stop loss", {"S": (S, "New leg stop loss (%)", fS)}, recentre,
                    lambda v: f"When a side's stop loss is hit, sell that side again at the money (stop loss {_rnd(v['S'])} %)"),
                Tpl(fam, "roll", "Roll the other side in", {"S": (S, "New leg stop loss (%)", fS)}, roll,
                    lambda v: f"When a side's stop loss is hit, close the other side and sell it again at the money (stop loss {_rnd(v['S'])} %)"),
                Tpl(fam, "close_other", "Close the other side too", {"W": ([15, 30, 60, 120, 240], "If the stop loss came within (minutes)", [_rng(15, 300, 15), _rng(5, 360, 5)])},
                    close_other, lambda v: f"When a side's stop loss is hit within {_rnd(v['W'])} minutes of the entry, close the other side too"),
                Tpl(fam, "wing", "Buy a wing while a side is tested", {"Y": (_sl_levels(ce, fallback=(10, 20, 30, 50)), "Side down by (%)", _sl_fine(ce, plain=(5, 60)))}, wing,
                    lambda v: f"When a side is down {_rnd(v['Y'])} %, buy the OTM 2 option of that side as a wing (stop loss 50 %)")]
    else:
        return [], "unknown"
    if fam == "reverse" and when == "after":
        out = [t for t in out if t.key in AFTER_KEYS]
    return out, ""


def warm_need(base, mode=None):
    """the longest warm-up the quant or any template's indicators need (the Market is loaded once for every family); the mutation's genes
    need up to genmut.WARM_MAX days"""
    need = O.max_warm(base, [])
    if mode == "mutate":
        from . import genmut as GM
        need = max(need, GM.WARM_MAX)
    s0 = normalize(base)
    for f in ORDER:
        for t in templates(s0, f)[0]:
            if t.inds:
                need = max(need, O.max_warm(variant(base, s0, t)[0], []))
    return need


def variant(base, s0, tpl, vals=None, ci=0, grid=None):
    """the quant (raw, as the person saved it; s0 = it normalized) with the template added to case ci, after its own adjustments, and the
    indicators the template reads → (quant, knobs for the optimizer)"""
    q = copy.deepcopy(base)
    have = {x["id"] for x in q.get("indicators") or []}
    q["indicators"] = list(q.get("indicators") or []) + [copy.deepcopy(x) for x in tpl.inds if x["id"] not in have]
    case = q["cases"][ci]
    adjs = list(case.get("adjustments") or [])
    a0 = len(adjs)
    placed, at = _place(tpl.build(_shape(s0, ci)[2]), {**tpl.default(), **(vals or {})})
    case["adjustments"] = adjs + placed
    knobs = []
    for k, (values, label) in tpl.nums.items():
        paths = [["cases", ci, "adjustments", a0 + p[0], *p[1:]] for p in at.get(k, [])]
        if paths:
            knobs.append({"path": paths[0], "values": list((grid or {}).get(k) or values), "label": f"{FAMS[tpl.fam]} · {label}", "scope": "both",
                          **({"also": paths[1:]} if len(paths) > 1 else {})})
    return q, knobs


def vals_of(knobs, combo, tpl):
    """a setting (combo) → the template's numbers by key"""
    # (2026-12-20, O2050) optimise.check_knobs cuts a knob's label at 80 characters — a long condition text of the owner's own adjustment
    # did not match its full label: match on the label as check_knobs keeps it, each template number once, in order
    left = [(k, f"{FAMS[tpl.fam]} · {label}"[:80]) for k, (_, label) in tpl.nums.items()]
    out = {}
    for kb, i in zip(knobs, combo):
        j = next(n for n, (_, lab) in enumerate(left) if lab == kb["label"][:80])
        out[left.pop(j)[0]] = kb["values"][i]
    return out


def _daily(H, trades):
    di, pnl = H.counted(trades)
    return np.bincount(di, weights=pnl, minlength=len(H.days)) if len(di) else np.zeros(len(H.days))


def cvar(daily, q=0.05):
    """the average of the worst 5 % days (expected shortfall), in rupees (a loss is negative)"""
    d = np.sort(np.asarray(daily, float))
    n = max(1, int(math.ceil(q * len(d))))
    return round(float(d[:n].mean()), 2) if len(d) else 0.0


def _tkey(t):
    lg = t.get("legs") or []
    return (t.get("day"), lg[0].get("entry_time") if lg else None)


def compare(base_trades, new_trades):
    """the adjustment's own numbers: money made by the adjustment legs, trades it changed, rescued trades (a loss turned into a profit),
    loss saved on the trades that lost, its hit rate and its cost when it did not help"""
    base_trades = [t for t in base_trades if not t.get("illiquid")]
    new_trades = [t for t in new_trades if not t.get("illiquid")]
    b = {_tkey(t): float(t["pnl"]) for t in base_trades if t.get("pnl") is not None}
    n = {_tkey(t): float(t["pnl"]) for t in new_trades if t.get("pnl") is not None}
    both = [k for k in b if k in n]
    ch = [(b[k], n[k]) for k in both if abs(n[k] - b[k]) > 0.01]
    up = [y - x for x, y in ch if y > x]
    dn = [y - x for x, y in ch if y < x]
    return {"changed": len(ch), "improved": len(up), "worse": len(dn),
            "gained": round(sum(up), 2), "cost": round(sum(dn), 2), "hit_rate": round(100 * len(up) / len(ch), 1) if ch else None,
            "rescued": sum(1 for x, y in ch if x < 0 < y), "loss_saved": round(sum(y - x for x, y in ch if x < 0), 2),
            "new_trades": len([k for k in n if k not in b]), "gone_trades": len([k for k in b if k not in n]),
            "legs_money": round(sum(float(L.get("pnl") or 0) for t in new_trades for L in t.get("legs") or [] if L.get("adj")), 2),
            "legs_opened": sum(1 for t in new_trades for L in t.get("legs") or [] if L.get("adj"))}


def adj_stats(base_trades, new_trades, s, names=None):
    """what each adjustment did (owner 2026-12-15: "how many trades scaled, how many made the profit, how many hit the loss, the max loss —
    for all 4 types"), by its name: the trades it acted on (opened a leg or closed one), its own legs' wins / losses / biggest loss and
    profit, the trades it closed, how those trades ended, and against your quant on the same trades (helped / hurt, ₹)"""
    bt = [t for t in base_trades if not t.get("illiquid") and t.get("pnl") is not None]
    nt = [t for t in new_trades if not t.get("illiquid") and t.get("pnl") is not None]
    b = {_tkey(t): float(t["pnl"]) for t in bt}
    names = names or list(dict.fromkeys(a["name"] for c in s["cases"] for a in c.get("adjustments") or []))
    out = []
    for nm in names:
        legs = [L for t in nt for L in t.get("legs") or [] if L.get("adj") == nm]
        hit = [t for t in nt if any(L.get("adj") == nm or L.get("reason") == nm for L in t.get("legs") or [])]
        closed = sum(1 for t in nt if any(L.get("reason") == nm for L in t.get("legs") or []))
        lp = [float(L.get("pnl") or 0) for L in legs]
        tp = [float(t["pnl"]) for t in hit]
        df = [float(t["pnl"]) - b[_tkey(t)] for t in hit if _tkey(t) in b]
        win, los = [x for x in lp if x > 0], [x for x in lp if x < 0]
        out.append({"name": nm, "trades": len(hit), "closed": closed, "legs": len(legs),
                    "legs_won": len(win), "legs_lost": len(los), "legs_money": round(sum(lp), 2),
                    "legs_max_loss": round(min(los), 2) if los else 0.0, "legs_max_profit": round(max(win), 2) if win else 0.0,
                    "legs_avg_win": round(sum(win) / len(win), 2) if win else 0.0, "legs_avg_loss": round(sum(los) / len(los), 2) if los else 0.0,
                    "trades_won": sum(1 for x in tp if x > 0), "trades_lost": sum(1 for x in tp if x < 0),
                    "trades_max_loss": round(min(tp), 2) if tp and min(tp) < 0 else 0.0, "trades_money": round(sum(tp), 2),
                    "helped": sum(1 for d in df if d > 0.01), "hurt": sum(1 for d in df if d < -0.01), "vs_quant": round(sum(df), 2)})
    return out


def _row_of(d):
    """a report's numbers (a dict) back into a row of the ranked part (O.FIELDS order) — to score settings of different searches together"""
    return [float(d.get(f) or 0.0) for f in O.FIELDS]


# ── your own adjustments, sensed (owner 2026-12-15: "the mutation and optimization won't bring the proper reversal trades, and the system
# does not notice the existing reversal — it creates a new one; I need it to sense the existing one as well"). A UNIT = an adjustment that
# opens a leg + the adjustments that only close that leg; its family from the leg it opens against your main leg (the first option leg).
# A close-only adjustment of your own legs is a quick exit when it reads their profit / minutes, a straddle repair when it reads a side's
# stop loss, else it is your own exit — never changed by the research.
UNIT_FAMS = {**FAMS, "quick": "Quick / second exit", "exit": "Your exit", "other": "Other adjustment"}
QUICK_FIELDS = ("since_entry", "profit_pct", "loss_pct", "profit_amount", "loss_amount", "profit_pts", "loss_pts", "ltp", "sl_trails")


def opened(s, ci=0):
    """[(adjustment k, action i, leg number, leg)] — the legs the adjustments open, numbered after your own legs, in their order (strategy.py)"""
    c = s["cases"][ci]
    n, out = len(c["legs"]), []
    for k, a in enumerate(c.get("adjustments") or []):
        for ai, x in enumerate(a.get("actions") or []):
            if x.get("do") == "open":
                n += 1
                out.append((k, ai, n, x.get("leg") or {}))
    return out


def _leg_refs(o, out):
    if isinstance(o, dict):
        if isinstance(o.get("leg"), int) and "field" in o:
            out.append((o["leg"], o.get("field")))
        for x in o.get("math") or []:
            _leg_refs(x, out)
    return out


def _flag(t):
    """a term that gives an adjustment its shape — which leg, and whether it is in / out (never removed)"""
    return ((t.get("left") or {}).get("field")) in FLAGS


def _main(s, ci=0):
    for i, g in enumerate(s["cases"][ci]["legs"], 1):
        if g.get("segment") == "option":
            return i, g
    return None, None


def _pair(s, ci=0):
    sold = {g.get("cp") for g in s["cases"][ci]["legs"] if g.get("segment") == "option" and g.get("action") == "sell"}
    return {"CE", "PE"} <= sold


def _fam_of(main, g, pair, closes_main):
    """the family of a leg an adjustment opens, against your main leg"""
    if main is None or g.get("segment") != "option":
        return "other"
    st = g.get("strike") or {}
    if pair and (g.get("action") == "sell" or (st.get("by") == "otm" and int(st.get("n") or 0) >= 2)):
        return "repair"
    if main.get("action") == "buy":
        if g.get("action") != "buy":
            return "other"
        if g.get("cp") == main.get("cp"):
            return "other" if closes_main else "scale"
        return "reverse"
    if g.get("action") == "buy":
        return "reverse" if g.get("cp") == main.get("cp") else "scale"
    return "scale" if g.get("cp") == main.get("cp") else "other"


def _after(a, m):
    """does this adjustment open only once your leg m has closed? It closes it itself, or its condition needs "leg m exited" — read left to
    right (as Quantman), so that term and every join from just before it on must be AND"""
    if any(x.get("do") == "close" and x.get("leg") == m for x in a.get("actions") or []):
        return True
    w = a.get("when") or {}
    ts = w.get("terms") or []
    js = list(w.get("joins") or ["AND"] * max(0, len(ts) - 1))
    for i, t in enumerate(ts):
        L = t.get("left") or {}
        if L.get("leg") == m and L.get("field") in ("exited", "exited_loss", "exited_profit") and t.get("op") == "is_true" \
                and all(j == "AND" for j in js[max(0, i - 1):]):
            return True
    return False


def _strike_txt(st):
    by = (st or {}).get("by")
    if by == "atm":
        return "ATM"
    if by in ("itm", "otm"):
        return f"{by.upper()} {st.get('n', 1)}"
    if by == "premium":
        side = {"nearest": "nearest", "above": "at or above", "below": "at or below"}.get(st.get("side"), st.get("side") or "")
        return f"premium {side} ₹{_rnd(float(st.get('premium') or 0))}"
    return by or "?"


def _cond_txt(s, w):
    ts = (w or {}).get("terms") or []
    js = list((w or {}).get("joins") or ["AND"] * max(0, len(ts) - 1))
    out = []
    for i, t in enumerate(ts):
        if i:
            out.append(js[i - 1] if i - 1 < len(js) else "AND")
        out.append(A.term_text(s, t))
    return " ".join(out)


def _leg_txt(g):
    u = {"pct": "%", "pts": " points", "rs": " ₹"}
    sl, tp = g.get("sl") or {}, g.get("tp") or {}
    ex = ([f"stop loss {_rnd(sl['value'])}{u.get(sl.get('unit') or 'pct', '%')}"] if sl.get("value") else []) + \
         ([f"target {_rnd(tp['value'])}{u.get(tp.get('unit') or 'pct', '%')}"] if tp.get("value") else [])
    what = f"{_strike_txt(g.get('strike'))} {g.get('cp')}" if g.get("segment") == "option" else "the future"
    return f"{'buys' if g.get('action') == 'buy' else 'sells'} {g.get('lots') or 1} × {what}" + (f" ({', '.join(ex)})" if ex else "")


def units(s, ci=0):
    """your adjustments of case ci, grouped and named: [{fam, adjs, open, legs, after, name, words}] (works on the quant as saved or normalized)"""
    c = s["cases"][ci]
    adjs = c.get("adjustments") or []
    m, main = _main(s, ci)
    pair, nb, ops = _pair(s, ci), len(c["legs"]), opened(s, ci)
    nm = lambda j: adjs[j].get("name") or f"Adjustment {j + 1}"          # noqa: E731
    out, taken = [], set()
    for k, a in enumerate(adjs):
        new = [(no, g) for kk, _, no, g in ops if kk == k]
        if not new or k in taken:
            continue
        nos = {no for no, _ in new}
        grp = [k] + [j for j, b in enumerate(adjs) if j != k and j not in taken and not any(x.get("do") == "open" for x in b.get("actions") or [])
                     and any(x.get("do") == "close" and x.get("leg") in nos for x in b.get("actions") or [])]
        taken |= set(grp)
        fam = _fam_of(main, new[0][1], pair, any(x.get("do") == "close" and x.get("leg") == m for x in a.get("actions") or []))
        words = [f"{nm(k)} {', '.join(f'opens leg {no}: ' + _leg_txt(g) for no, g in new)} when {_cond_txt(s, a.get('when'))}"]
        words += [f"{nm(j)} closes it when {_cond_txt(s, adjs[j].get('when'))}" for j in grp[1:]]
        out.append({"fam": fam, "adjs": sorted(grp), "open": k, "legs": sorted(nos), "after": bool(m) and _after(a, m),
                    "name": " + ".join(nm(j) for j in sorted(grp)), "words": words})
    # 2026-12-22 (owner: "it was not sensing the existing manually added quick exit or secondary exit … even added by me, the system must
    # identify it"; Q736 → Q737: "Adjustment 1" closes leg 1 on Math RSI / MACD while the case has its own Exit when — it was "your exit",
    # so the research stacked a second "Quick exit" beside it). An adjustment that only closes your legs is your quick / second exit when
    # it reads the legs' profit / time in, OR reads indicators / Signals while the case already has its own exit conditions (or a first
    # such adjustment already stands for the exit). Only a time-only square-off — and, with no Exit when, the first indicator one (Q193:
    # "Signal Ex OR 15:14" is the quant's exit) — stays "your exit", left alone.
    own_exit = bool(((c.get("exit") or {}).get("terms")))
    for k, a in enumerate(adjs):
        if k in taken:
            continue
        closes = [x.get("leg") for x in a.get("actions") or [] if x.get("do") == "close"]
        terms = (a.get("when") or {}).get("terms") or []
        reads = [lf for t in terms for o in (t.get("left"), t.get("right")) for lf in _leg_refs(o, [])]
        if closes and all(isinstance(n, int) and n <= nb for n in closes):
            # (a side closed — "exited is true" — is the repair's trigger; a quick exit's "exited is false" = "still open" is not)
            side_out = any((t.get("left") or {}).get("leg") is not None and (t.get("left") or {}).get("leg") <= nb
                           and (t.get("left") or {}).get("field") in ("exited", "exited_loss") and t.get("op") == "is_true" for t in terms)
            clock_only = bool(terms) and all("clock" in (t.get("left") or {}) or "clock" in (t.get("right") or {}) for t in terms)
            linked = bool(terms) and all(_flag(t) for t in terms)          # (only another leg's in / out: "close leg 2 when leg 1 exits")
            if pair and side_out:
                fam = "repair"
            elif any(f in QUICK_FIELDS and n <= nb for n, f in reads):
                fam = "quick"
            elif linked:
                fam = "exit"
            elif clock_only or not own_exit:
                fam = "exit"
                own_exit = own_exit or not clock_only
            else:
                fam = "quick"
        else:
            fam = "other"
        out.append({"fam": fam, "adjs": [k], "open": None, "legs": [], "after": False, "name": nm(k),
                    "words": [f"{nm(k)} closes leg {', '.join(str(n) for n in closes)} when {_cond_txt(s, a.get('when'))}"]})
    return sorted(out, key=lambda u: u["adjs"][0])


def work_of(s, fams, ci=0):
    """the adjustments the research may change: those of the families chosen — your own ones and the added ones (your exit never)"""
    return {(ci, k) for u in units(s, ci) if u["fam"] in fams for k in u["adjs"]}


class _Gone(Exception):
    pass


def without_units(q, ks, ci=0):
    """the quant (as saved) without adjustments ks: the legs they opened gone, the later opened legs renumbered everywhere, the indicators
    only they read left out. None when anything else still reads or closes one of their legs"""
    ks = set(ks)
    q2 = copy.deepcopy(q)
    if not ks:
        return q2
    c = q2["cases"][ci]
    adjs = c.get("adjustments") or []
    nb = len(c["legs"])
    mp, n, gone = {i: i for i in range(1, nb + 1)}, nb, set()
    for k, _, no, _ in opened(q2, ci):
        if k in ks:
            gone.add(no)
        else:
            n += 1
            mp[no] = n

    def fix(o):
        if isinstance(o, dict):
            if isinstance(o.get("leg"), int) and "field" in o:
                if o["leg"] in gone:
                    raise _Gone()
                o["leg"] = mp.get(o["leg"], o["leg"])
            for x in o.get("math") or []:
                fix(x)
    try:
        keep = []
        for k, a in enumerate(adjs):
            if k in ks:
                continue
            for t in (a.get("when") or {}).get("terms") or []:
                fix(t.get("left"))
                fix(t.get("right"))
            for x in a.get("actions") or []:
                if x.get("do") == "close":
                    if x.get("leg") in gone:
                        raise _Gone()
                    x["leg"] = mp.get(x.get("leg"), x.get("leg"))
            keep.append(a)
        for t in (c.get("exit") or {}).get("terms") or []:
            fix(t.get("left"))
            fix(t.get("right"))
    except _Gone:
        return None
    before = A.used_ids(q)
    c["adjustments"] = keep
    lost = before - A.used_ids(q2)
    q2["indicators"] = [x for x in q2.get("indicators") or [] if x["id"] not in lost]
    return q2


def with_after(q, ks, m, ci=0):
    """the adjustments ks open only once your leg m has closed ("leg m exited" added with AND — the same money, owner 2026-12-15)"""
    q2 = copy.deepcopy(q)
    for k in ks:
        w = q2["cases"][ci]["adjustments"][k]["when"]
        n = len(w["terms"])
        w["joins"] = list(w.get("joins") or ["AND"] * max(0, n - 1)) + ["AND"]
        w["terms"] = list(w["terms"]) + [_f(m, "exited")]
    return q2


class OwnTpl(Tpl):
    """your own adjustments of a family (the units sensed), their numbers searched as they are — never a second one stacked on them"""

    def __init__(self, fam, us, base, after_m=None):
        self.ks = sorted(k for u in us for k in u["adjs"])
        self.after_m = after_m
        self.after_ks = [u["open"] for u in us if u["open"] is not None and not u["after"]] if after_m else []
        q = with_after(base, self.after_ks, after_m) if self.after_ks else base
        lr = _leg_read_ids(q)                                      # (not on the sweep: see _leg_read_ids — tuned by the later steps)
        ks = [k for k in adj_knobs(q, {(0, k) for k in self.ks}) if not (k["path"][0] == "indicators" and q["indicators"][k["path"][1]]["id"] in lr)]
        nums, self.at, seen = {}, {}, set()
        for i, k in enumerate(ks[:8]):                             # (the optimizer's grid takes at most 8 numbers)
            lab, j = k["label"], 2
            while lab in seen:
                lab, j = f"{k['label']} ({j})", j + 1
            seen.add(lab)
            nums[f"n{i}"] = (A.values_of(k, 5), lab, [A.values_of(k, 9), A.values_of(k, 17), A.values_of(k, 33)])
            self.at[f"n{i}"] = k
        self.names = " + ".join(u["name"] for u in us)
        super().__init__(fam, "own_after" if self.after_ks else "own",
                         f"Your own ({self.names})" + (", only after your leg closes" if self.after_ks else ""), nums, None, self._words)

    def _words(self, v):
        ch = [f"{self.nums[k][1].split(' · ', 1)[-1].replace(' …', '')} {_rnd(self.at[k]['cur'])} → {_rnd(x)}" for k, x in v.items()
              if k in self.at and _rnd(x) != _rnd(self.at[k]["cur"])]
        head = f"Your own {self.names}" + (" — it now opens only after your leg has closed (the same money)" if self.after_ks else "")
        return head + (": " + "; ".join(ch) if ch else " as it is")

    def default(self):
        return {k: self.at[k]["cur"] for k in self.nums}

    def make(self, base, s0, vals=None, ci=0, grid=None):
        q = with_after(base, self.after_ks, self.after_m, ci) if self.after_ks else copy.deepcopy(base)
        for k, v in (vals or {}).items():
            kb = self.at[k]
            for p in [kb["path"], *kb.get("also", [])]:
                O._at(q, p[:-1])[p[-1]] = v
        knobs = [{"path": self.at[k]["path"], "values": list((grid or {}).get(k) or vals0), "label": f"{FAMS[self.fam]} · {lab}", "scope": "both",
                  **({"also": self.at[k]["also"]} if self.at[k].get("also") else {})} for k, (vals0, lab) in self.nums.items()]
        return q, knobs


class Swap(Tpl):
    """a ready-made adjustment INSTEAD of your own ones of the family (yours taken out, the ready-made one added)"""

    def __init__(self, tpl, ks, names):
        self.tpl, self.ks, self.names = tpl, sorted(ks), names
        super().__init__(tpl.fam, "swap_" + tpl.key, f"{tpl.label} — instead of yours", {}, tpl.build,
                         lambda v: f"{tpl.words(v)} — instead of your own {names}", tpl.inds)
        self.nums, self.fine = tpl.nums, tpl.fine

    def make(self, base, s0, vals=None, ci=0, grid=None):
        qw = without_units(base, self.ks, ci)
        return variant(qw, normalize(qw), self.tpl, vals, ci, grid)


def family_ways(base, s0, fam, when="any"):
    """the ways the research tries for a family → (ways, why none, your own units of it). Your own ones first (their numbers searched, and —
    a reverse trade, "only after your trade closes" — the same opening only once your leg has closed), then each ready-made one INSTEAD of
    yours; with none of your own, the ready-made ones added"""
    us = [u for u in units(base) if u["fam"] == fam]
    if not us:
        ts, why = templates(s0, fam, when=when)
        return ts, why, []
    ways = [OwnTpl(fam, us, base)]
    m = _main(base)[0]
    if fam == "reverse" and when == "after" and m and any(u["open"] is not None and not u["after"] for u in us):
        ways.append(OwnTpl(fam, us, base, after_m=m))
    ks = [k for u in us for k in u["adjs"]]
    qw = without_units(base, ks)
    if qw is not None:
        ts, _ = templates(normalize(qw), fam, when=when)
        ways += [Swap(t, ks, " + ".join(u["name"] for u in us)) for t in ts]
    return ways, "", us


def combine(base, picks):
    """the family winners together: your own ones' numbers first (in place), then the replaced ones taken out (all at once), then the
    ready-made ones added in order (their legs numbered on)"""
    q = base
    for tpl, v in picks:
        if isinstance(tpl, OwnTpl):
            q = tpl.make(q, None, v)[0]
    rm = sorted({k for tpl, _ in picks if isinstance(tpl, Swap) for k in tpl.ks})
    if rm:
        q = without_units(q, rm)
        if q is None:
            return None
    for tpl, v in picks:
        if not isinstance(tpl, OwnTpl):
            t = tpl.tpl if isinstance(tpl, Swap) else tpl
            q = variant(q, normalize(q), t, v)[0]
    return q


def _only_ids(s, work=None):
    """indicators read only by the adjustments in work (all adjustments when None): their settings belong to the research"""
    s2 = copy.deepcopy(s)
    for ci, c in enumerate(s2["cases"]):
        c["adjustments"] = [a for k, a in enumerate(c.get("adjustments") or []) if work is not None and (ci, k) not in work]
    return A.used_ids(s) - A.used_ids(s2)


def _adj_only_ids(s):
    return _only_ids(s)


def adj_knobs(s, work=None):
    """every number of the adjustments in work (all when None), auto.knobs_of's format: the levels in their conditions (minutes as whole
    numbers), the opened legs' stop loss / target / trailing (the owner's live floors: SL ≥ 10 %, TP ≥ 10 %, X ≥ 15, Y ≥ 5), and the settings
    and candle intervals of the indicators only they read"""
    out = []
    only = _only_ids(s, work)
    for i, x in enumerate(s.get("indicators") or []):
        if x["id"] not in only or x.get("type") in ("math", "prev", "signal"):
            continue
        nm = x.get("name") or x["id"]
        for p_, v in (x.get("params") or {}).items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or p_ in A.FIXED_PARAMS:
                continue
            out.append({"path": ["indicators", i, "params", p_], "label": f"{nm} · {A.PL.get(p_, p_)}", "kind": "int" if p_ in O.INT_PARAMS else "float", "cur": v})
        if x.get("type") not in A.DAILY:
            out.append({"path": ["indicators", i, "tf"], "label": f"{nm} · candle interval", "kind": "tf", "cur": int(x.get("tf") or 1)})
    for ci, c in enumerate(s["cases"]):
        for k, a in enumerate(c.get("adjustments") or []):
            if work is not None and (ci, k) not in work:
                continue
            for ti, t in enumerate(a["when"]["terms"]):
                o, L = t.get("right") or {}, t.get("left") or {}
                if not isinstance(o.get("num"), (int, float)) or isinstance(o.get("num"), bool):
                    continue
                kind = "int" if L.get("field") in ("since_entry", "since_exit") else "level"
                lab = A._opnd(s, L)
                out.append({"path": ["cases", ci, "adjustments", k, "when", "terms", ti, "right", "num"], "kind": kind, "cur": o["num"],
                            "label": f"{a['name']} · {lab} {A.OPS_TXT.get(t['op'], t['op'])} …"[:80]})
            for ai, x in enumerate(a["actions"]):
                if x["do"] != "open":
                    continue
                g = x["leg"]
                for sub, fl, lab in ((("sl", "value"), A.REAL_SL, "stop loss (%)"), (("tp", "value"), A.REAL_TP, "target (%)"),
                                     (("trail", "x"), A.REAL_X, "trailing X"), (("trail", "y"), A.REAL_Y, "trailing Y")):
                    blk = g.get(sub[0]) or {}
                    v = blk.get(sub[1])
                    if not isinstance(v, (int, float)) or isinstance(v, bool) or (sub[0] in ("sl", "tp") and (blk.get("unit") or "pct") != "pct"):
                        continue
                    out.append({"path": ["cases", ci, "adjustments", k, "actions", ai, "leg", *sub], "kind": "pct", "cur": v, "floor": min(fl, v),
                                "label": f"{a['name']} · new leg {lab}"})
    return out


def _floor_ok(r, ref, cur, jp=0):
    """a change never lowers Kelly nor deepens the worst fall below the weaker of the step before and the quant as it is (ranked days; jp:
    the part of the row it is judged by, optimise.Search.jp)"""
    k, d = jp + O.FIELDS.index("kelly"), jp + O.FIELDS.index("max_dd")
    return r[k] >= min(ref[k], cur[k]) - 1e-9 and r[d] <= max(ref[d], cur[d]) + 1e-9


def _ok(sm, r, ref):
    return r is not None and sm.oos_ok(r, ref, A.TOL_OOS) and not sm.new_fade(r, ref) and _floor_ok(r, ref, sm.cur, sm.jp)


def _leg_read_ids(s):
    """indicators read by an adjustment condition that also reads a leg (worked out minute by minute inside a trade): the Rust sweep does
    not vary those (its check against the Python engine finds the difference) — they are tuned by single tests on the Rust kernel instead"""
    def has(o):
        return isinstance(o, dict) and ("leg" in o or ("math" in o and (has(o["math"][0]) or has(o["math"][2]))) or
                                        ("cond" in o and any(has(t.get("left")) or has(t.get("right")) for t in o["cond"]["terms"])))
    q = copy.deepcopy(s)
    for c in q["cases"]:
        c["adjustments"] = [a for a in c.get("adjustments") or []
                            if any(has(t.get("left")) or has(t.get("right")) for t in (a.get("when") or {}).get("terms") or [])]
    return _adj_only_ids(s) & A.used_ids(q)


def _orig_adj(base0, s, path):
    """a number of the researched quant in your quant as it is: an adjustment matched by its name, its condition by its words"""
    try:
        if path[0] == "cases" and path[2] == "adjustments":
            a = s["cases"][path[1]]["adjustments"][path[3]]
            same = [b for b in base0["cases"][path[1]].get("adjustments") or [] if b.get("name") == a.get("name")]
            if len(same) != 1:
                return None
            b = same[0]
            if path[4] == "when":
                t = a["when"]["terms"][path[6]]
                words = A.term_text(s, {**t, path[7]: {"num": 0}})
                for t0 in b["when"]["terms"]:
                    if A.term_text(base0, {**t0, path[7]: {"num": 0}}) == words:
                        return O._at(t0, path[7:])
                return None
            return O._at(b, path[4:])
        return A._orig_of(base0, s, path)
    except (KeyError, IndexError, TypeError):
        return None


def _adj_changes(base0, s, knobs, fams):
    """the adjustment numbers an earlier step changed (fixed in the final ranking): [{label, path, old, new}]"""
    fixed = {tuple(k["path"]) for k in knobs}
    out = []
    for k in adj_knobs(s, work_of(s, fams)):
        if tuple(k["path"]) in fixed:
            continue
        o = _orig_adj(base0, s, k["path"])
        if o is not None and A._r(o) != A._r(k["cur"]):
            out.append({"label": k["label"], "path": k["path"], "old": o, "new": k["cur"]})
    return out


def _new_id(ids, b):
    n, k = b, 2
    while n in ids:
        n, k = f"{b}{k}", k + 1
    ids.add(n)
    return n


def _leg_dir(g):
    """1: the leg gains when the index rises (CE buy, PE sell), −1 when it falls"""
    return (1 if g.get("cp") == "CE" else -1) * (1 if g.get("action") == "buy" else -1)


def _src(s):
    return next((x.get("source") for x in s.get("indicators") or [] if x.get("source") in ("spot", "fut")), "spot")


def _adj_exits(s, d, src=None):
    """exits for an adjustment leg that gains when the index moves in direction d — momentum or the trend turning against it"""
    src, ids = src or _src(s), {x["id"] for x in s.get("indicators") or []}
    px, rsi, st2, st3, mac = (_new_id(ids, b) for b in ("ax_px", "ax_rsi", "ax_st2", "ax_st3", "ax_macd"))
    P = {"id": px, "name": "Price (1 min)", "type": "candle", "tf": 1, "source": src, "params": {"shift": 0}}
    RSI = {"id": rsi, "name": "RSI 14 (adjustment exit)", "type": "rsi", "tf": 1, "source": src, "params": {"period": 14}}
    ST = lambda i, m: {"id": i, "name": f"Super Trend 10 {m} (adjustment exit)", "type": "supertrend", "tf": 1, "source": src,   # noqa: E731
                       "params": {"period": 10, "multiplier": m}}
    MACD = {"id": mac, "name": "MACD (adjustment exit)", "type": "macd", "tf": 1, "source": src, "params": {"fast": 12, "slow": 26, "signal": 9}}
    dn, up = ("crosses_below", "below") if d > 0 else ("crosses_above", "above")
    word = "below" if d > 0 else "above"
    out = [(f"close it when RSI 14 crosses {word} {lv}", [RSI], {"left": {"ind": rsi, "out": "value"}, "op": dn, "right": {"num": lv}})
           for lv in ((60, 50, 40) if d > 0 else (40, 50, 60))]
    out += [(f"close it when the price closes {word} the Super Trend (10, {m})", [P, ST(i, m)], {"left": {"ind": px, "out": "close"}, "op": up,
                                                                                            "right": {"ind": i, "out": "value"}}) for i, m in ((st2, 2), (st3, 3))]
    out.append((f"close it when the MACD histogram crosses {word} 0", [MACD], {"left": {"ind": mac, "out": "histogram"}, "op": dn, "right": {"num": 0}}))
    return out


def _adj_filters(s, d, src=None):
    """filters for when an adjustment opens a leg that gains when the index moves in direction d — the trend that way"""
    src, ids = src or _src(s), {x["id"] for x in s.get("indicators") or []}
    px, st, rsi, adx = (_new_id(ids, b) for b in ("af_px3", "af_st3", "af_rsi3", "af_adx"))
    P = {"id": px, "name": "Price (3 min)", "type": "candle", "tf": 3, "source": src, "params": {"shift": 0}}
    ST = {"id": st, "name": "Super Trend 10 3 (3 min, adjustment)", "type": "supertrend", "tf": 3, "source": src, "params": {"period": 10, "multiplier": 3}}
    RSI = {"id": rsi, "name": "RSI 14 (3 min, adjustment)", "type": "rsi", "tf": 3, "source": src, "params": {"period": 14}}
    ADX = {"id": adx, "name": "ADX 14 (5 min, adjustment)", "type": "adx", "tf": 5, "source": src, "params": {"di_length": 14, "adx_smoothing": 14}}
    side, cl = ("above" if d > 0 else "below"), {"ind": px, "out": "close"}
    # (no VWAP: Qubit's indicator form cannot be filled with it by itself — every filter here fills automatically, qubit_adj3_dump.py)
    out = [(f"only when the price is {side} the Super Trend (10, 3)", [P, ST], {"left": cl, "op": side, "right": {"ind": st, "out": "value"}})]
    out += [(f"only when RSI 14 is {'at or above' if d > 0 else 'at or below'} {lv}", [RSI],
             {"left": {"ind": rsi, "out": "value"}, "op": "at_or_above" if d > 0 else "at_or_below", "right": {"num": lv}})
            for lv in ((55, 60) if d > 0 else (45, 40))]
    out += [(f"only when the trend is strong (ADX 14 above {lv})", [ADX], {"left": {"ind": adx, "out": "adx"}, "op": "above", "right": {"num": lv}})
            for lv in (20, 25)]
    return out


def _add_items(s, inds):
    have = {x["id"] for x in s.get("indicators") or []}
    s["indicators"] = list(s.get("indicators") or []) + [copy.deepcopy(x) for x in inds if x["id"] not in have]


def _without_term(s, ci, k, ti):
    s2 = copy.deepcopy(s)
    w = s2["cases"][ci]["adjustments"][k]["when"]
    joins = list(w.get("joins") or ["AND"] * (len(w["terms"]) - 1))
    del w["terms"][ti]
    if joins:
        del joins[max(0, ti - 1)]
    w["joins"] = joins
    return s2


class AdjSmart(A.Smart):
    """the genetic optimization (auto.Smart) on the adjustments only — owner 2026-12-15: "if I choose optimization under the adjustment, I
    want all the options the real optimization has". Its rounds on two paths (remove the conditions that give little value and bring back
    the needed ones · feel each number alone · tune the ones that matter together on the Rust sweep · zoom in), its aims (better in every
    way · one thing · remove the fade), a better exit for the adjustment legs and — only if still not better — a filter on when they open and
    a target, then the final grid (the ranking you see) and the check as an ordinary backtest. It works on the adjustments of the families
    chosen, your own ones included (sensed: units); your entry, exit, legs and your own exit adjustment never change."""

    SECOND_STEP = False                                            # (the entry / exit stay yours: the second script is the Mutation's — 2026-12-16)

    def __init__(self, job, market, lot, progress, seconds, cores, keep, say, fams):
        super().__init__(job, market, lot, progress, seconds, cores, keep, say)
        self.fams, self.thin, self._no_lr = tuple(fams), None, False
        self.start_ref, self.start_label, self.reserve = None, "Your quant now", 9
        self.adj_rows = []

    def work(self, s):
        return work_of(s, self.fams)

    def knobs(self, s, with_tp=False):
        ks = LN.tunable(adj_knobs(s, self.work(s)), s, self.lines)
        if self._no_lr:                                            # (the grids: not the indicators a leg-reading condition reads)
            lr = _leg_read_ids(s)
            ks = [k for k in ks if not (k["path"][0] == "indicators" and s["indicators"][k["path"][1]]["id"] in lr)]
        return ks

    def snap(self, label, s, r):
        n0 = len(self.journey)
        super().snap(label, s, r)
        if len(self.journey) > n0:                                 # (the adjustments' conditions, not the entry's and exit's)
            self.journey[-1]["conds"] = sum(len(s["cases"][ci]["adjustments"][k]["when"]["terms"]) for ci, k in self.work(s))

    # ── structure: the adjustments' conditions ──
    def _prune(self, s, ref):
        removed, fade0 = [], self.S.tags(ref)[0]
        while self.left() > 90:
            best, cands = None, []
            for ci, k in sorted(self.work(s)):
                a = s["cases"][ci]["adjustments"][k]
                ts = a["when"]["terms"]
                for ti, t in enumerate(ts):
                    if _flag(t) or self.tkey(s, ci, f"adj{k}", t) in self.tabu:
                        continue
                    if not any(not _flag(x) for j, x in enumerate(ts) if j != ti):
                        continue                                    # (never left with only "already in / exited" checks)
                    cands.append((ci, k, a, ts, ti, t, _without_term(s, ci, k, ti)))
            for (ci, k, a, ts, ti, t, s2), r in zip(cands, self.rows([x[-1] for x in cands])):
                if r is None:
                    continue
                if (self.worst_rel(r, ref) < -A.TOL or self.worst_rel(r, self.cur) < -A.TOL or not self.oos_ok(r, ref, A.TOL_OOS)
                        or not self.oos_ok(r, self.cur, A.TOL_OOS) or (self.S.tags(r)[0] and not fade0) or not self.keeps_better(r, self.cur)
                        or self.new_fade(r, ref)):
                    continue
                j = self.J(r, ref)
                if best is None or j > best[0]:
                    joins = a["when"].get("joins") or ["AND"] * (len(ts) - 1)
                    best = (j, s2, r, {"case": ci, "adj": k, "side": f"adj{k}", "term": copy.deepcopy(t), "pos": ti,
                                       "join": "AND" if ti == 0 else joins[ti - 1], "text": f"{a['name']}: {A.term_text(s, t)}"})
            if best is None:
                break
            _, s, ref, item = best
            removed.append(item)
            self.say(f"Removing the adjustment conditions that give little value · {len(removed)} so far")
        return s, ref, removed

    def _readd(self, s, ref, pool):
        back = []
        while pool and self.left() > 90:
            best, cands = None, []
            for it in pool:
                ci, k = it["case"], it["adj"]
                if (ci, k) not in self.work(s) or it["join"] != "AND":
                    continue
                w = s["cases"][ci]["adjustments"][k]["when"]
                if any(j != "AND" for j in w.get("joins") or []):
                    continue
                s2 = copy.deepcopy(s)
                w2 = s2["cases"][ci]["adjustments"][k]["when"]
                w2["terms"] = list(w2["terms"]) + [copy.deepcopy(it["term"])]
                w2["joins"] = list(w2.get("joins") or ["AND"] * (len(w2["terms"]) - 2)) + ["AND"]
                cands.append((it, s2))
            for (it, s2), r in zip(cands, self.rows([x[1] for x in cands])):
                if r is None or not self.oos_ok(r, ref, 0.0) or self.new_fade(r, ref):
                    continue
                j = self.J(r, ref)
                if j >= self.READD_GAIN and (best is None or j > best[0]):
                    best = (j, s2, r, it)
            if best is None:
                break
            _, s, ref, it = best
            pool.remove(it)
            back.append(it)
            self.tabu.add(self.tkey(s, it["case"], it["side"], it["term"]))
        return s, ref, back

    # ── numbers ──
    def _alone(self, s, ref, imp):
        """the settings of indicators read by a leg-reading condition (not on the sweep): their best single value, kept when the whole is better"""
        lr = _leg_read_ids(s)
        ks = [k for k in self.knobs(s) if k["path"][0] == "indicators" and s["indicators"][k["path"][1]]["id"] in lr]
        s1, ch = copy.deepcopy(s), []
        for k in ks:
            iv = imp.get(tuple(k["path"]))
            if iv and iv[0] > 1e-4 and iv[1] != k["cur"]:
                for p in [k["path"], *k.get("also", [])]:
                    O._at(s1, p[:-1])[p[-1]] = iv[1]
                ch.append(k["label"])
        if not ch:
            return s, ref, False
        r1 = self.row(s1)
        if _ok(self, r1, ref) and self.J(r1, ref) > self.MIN_GAIN:
            self.note("tune", f"Tuned {len(ch)} setting{'s' if len(ch) > 1 else ''} of indicators read inside a trade, one by one — better, taken", items=ch)
            return s1, r1, True
        return s, ref, False

    def _tune_round(self, s, ref, imp, scale, budget, tag):
        s, ref, ch0 = self._alone(s, ref, imp)
        self._no_lr = True
        try:
            s, ref, ch = super()._tune_round(s, ref, imp, scale, budget, tag)
        finally:
            self._no_lr = False
        return s, ref, ch or ch0

    def _final(self, s, imp, extra_paths=()):
        self._no_lr = True
        try:
            return super()._final(s, imp, extra_paths)
        finally:
            self._no_lr = False

    # ── a better exit for the adjustment legs, a filter on when they open, a target (only if needed) ──
    def _open_units(self, s):
        out = []
        legs = {no: g for _, _, no, g in opened(s)}
        for u in units(s):
            if u["fam"] in self.fams and u["open"] is not None and legs.get(u["legs"][0], {}).get("segment") == "option":
                out.append((u, legs[u["legs"][0]]))
        return out

    def _add_exit(self, s, ref, tag):
        cands = []
        if len(s["cases"][0].get("adjustments") or []) >= 20:
            return s, ref, None
        for u, g in self._open_units(s):
            for name, inds, term in LN.each(_adj_exits, s, self.lines, _leg_dir(g)):
                key = (u["name"], name)
                if key in self.exits_done:
                    continue
                s2 = copy.deepcopy(s)
                _add_items(s2, inds)
                s2["cases"][0]["adjustments"].append({"name": f"Exit of leg {u['legs'][0]}"[:60], "when": {"terms": [copy.deepcopy(term), _f(u["legs"][0], "entered")],
                                                     "joins": ["AND"]}, "actions": [_close(n) for n in u["legs"]]})
                cands.append((key, f"{u['name']} — {name}", s2))
        if not cands:
            return s, ref, None
        self.say(f"{tag} · trying {len(cands)} better exits for the adjustment legs")
        best = None
        for (key, txt, s2), r in zip(cands, self.rows([x[2] for x in cands])):
            if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                continue
            j = self.J(r, ref)
            if j >= A.GAIN_ADD and (best is None or j > best[0]):
                best = (j, s2, r, key, txt)
        if best is None:
            return s, ref, None
        self.exits_done.add(best[3])
        a = best[1]["cases"][0]["adjustments"][-1]
        self.tabu.add(self.tkey(best[1], 0, f"adj{len(best[1]['cases'][0]['adjustments']) - 1}", a["when"]["terms"][0]))
        self.adj_rows.append({"part": best[4].split(" — ")[0], "what": best[4].split(" — ", 1)[-1], "tag": "added"})
        return best[1], best[2], best[4]

    def _add_filter(self, s, ref):
        self._tried_add = True
        cands = []
        for u, g in self._open_units(s):
            for name, inds, term in LN.each(_adj_filters, s, self.lines, _leg_dir(g)):
                s2 = copy.deepcopy(s)
                _add_items(s2, inds)
                w = s2["cases"][0]["adjustments"][u["open"]]["when"]
                w["joins"] = list(w.get("joins") or ["AND"] * (len(w["terms"]) - 1)) + ["AND"]
                w["terms"] = list(w["terms"]) + [copy.deepcopy(term)]
                cands.append((f"{u['name']} — opens {name}", s2))
        if not cands:
            return s, ref, None
        self.say(f"The adjustments' own numbers were not enough — trying {len(cands)} filters on when they open")
        best = None
        for (name, s2), r in zip(cands, self.rows([x[1] for x in cands])):
            if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                continue
            j = self.J(r, ref)
            if j >= A.GAIN_ADD and (best is None or j > best[0]):
                best = (j, s2, r, name)
        if best is None:
            return s, ref, None
        self.note("add", f"Added one filter on when an adjustment opens, because tuning alone did not beat your quant now: {best[3]}", items=[best[3]])
        self.adj_rows.append({"part": best[3].split(" — ")[0], "what": best[3].split(" — ", 1)[-1], "tag": "added"})
        return best[1], best[2], best[3]

    def _add_target(self, s, ref):
        self._tried_tp = True
        cands, w = [], self.work(s)
        for k, ai, no, g in opened(s):
            if (0, k) not in w or g.get("tp") or g.get("segment") != "option":
                continue
            for v in (10, 15, 20, 25, 30, 40, 50, 75, 100):
                s2 = copy.deepcopy(s)
                s2["cases"][0]["adjustments"][k]["actions"][ai]["leg"]["tp"] = {"unit": "pct", "value": v}
                cands.append((f"Leg {no}: take profit at {v}%", s2))
        if not cands:
            return s, ref, None
        self.say("Trying a target on the adjustment legs")
        best = None
        for (name, s2), r in zip(cands, self.rows([x[1] for x in cands])):
            if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                continue
            j = self.J(r, ref)
            if j >= A.GAIN_ADD and (best is None or j > best[0]):
                best = (j, s2, r, name)
        if best is None:
            return s, ref, None
        self.note("target", f"Added a target on an adjustment leg, because nothing else beat your quant now: {best[3]}", items=[best[3]])
        return best[1], best[2], best[3]

    # ── the whole run ──
    def run_adj(self, base0, q0, start_label, walk=True):
        """from q0 (the ready-made research's pick, or your quant): the optimization's rounds (walk), then — only if still not better — a filter
        and a target, the final grid (the ranking you see) and the check → the report (with "auto"), or None when there is no adjustment number"""
        self.start_ref, self.start_label = self.row(q0), start_label
        if self.start_ref is None:
            return None
        self.journey = []
        self.snap("Your quant now", base0, self.cur)
        head = self.journey[:]
        ends = []
        if walk:
            paths = [("Remove first", True), ("Tune first", False)] if self.allow["remove"] else [("Tune", False)]
            for i, (name, pf) in enumerate(paths):
                cap = (self.budget - self.reserve - self.used) // (len(paths) - i)
                if cap < 2000 or self.left() < 240:
                    break
                ends.append(self._path(name, pf, cap, q0))
        removed_all, back_all, rnd = [], [], 0
        if ends:
            if O.STRICT and not self.fade_aim and len(ends) > 1:
                for e_, sv in zip(ends, O.score(np.array([self.S.judged(e_["ref"]) for e_ in ends]), self.goals, self.tg)):
                    e_["_strict"] = float(sv)
            win = max(ends, key=self._better_end)
            s, ref, imp = win["s"], win["ref"], win["imp"]
            self.steps, self.journey, self.tabu, self.exits_done = win["steps"], win["journey"], win["tabu"], win["exits_done"]
            removed_all, back_all, rnd = win["removed_all"], win["back_all"], win["rounds"]
            if len(ends) > 1:
                self.steps.insert(0, {"step": "paths", "text": f"Walked {len(ends)} paths and kept the better one — {win['name'].lower()}",
                                      "items": [f"{p['name']}: ₹{p['ref'][2 * O.NF]:,.0f} whole period" for p in ends]})
            self.journey = head + [j for j in self.journey if j["label"] != "Your quant now" or start_label != "Your quant now"]
        else:
            s, ref = copy.deepcopy(q0), self.start_ref
            if start_label != "Your quant now":
                self.snap(start_label, s, ref)
            self.say("Feeling each adjustment number alone")
            imp = self._feel(s, self.knobs(s), ref, 1.0)
        added = tp = None
        extra = []
        if walk and not self.goal_met(ref) and self.allow["add"] and self.left() > 150:
            s, ref, added = self._add_filter(s, ref)
            if added:
                extra += [k["path"] for k in self.knobs(s) if k["path"][4:5] == ["when"] and k["path"][6] == len(O._at(s, k["path"][:6])) - 1][:2]
                self.snap("Filter added", s, ref)
        if walk and not self.goal_met(ref) and self.allow["target"] and self.left() > 150:
            s, ref, tp = self._add_target(s, ref)
            if tp:
                extra += [k["path"] for k in self.knobs(s) if k["path"][-2:] == ["tp", "value"]]
                self.snap("Target added", s, ref)
        s, dropped = A.drop_unused(s)
        if not self.knobs(s):
            return None
        rep, last = self._final(s, imp, extra)
        b = rep["summary"].get("robust") or rep["summary"].get("best")
        if b:
            qb = O.apply(last["base"], last["knobs"], b["combo"])
            self.snap("Recommended", qb, self.row(qb))
        self.say("Checking the pick as an ordinary backtest")
        ver = self._verify(rep, last)
        for k in last["knobs"]:
            k["orig"] = _orig_adj(base0, last["base"], k["path"])
        rep["auto"] = {"base": last["base"], "knobs": last["knobs"], "nuf": bool(self.nuf), "steps": self.steps,
                       "removed": [x["text"] for x in removed_all if x not in back_all], "dropped": dropped, "added": None, "exits": [],
                       "target": tp, "budget": self.budget, "tested": self.used, "tested_alone": self.tested, "rounds": rnd, "journey": self.journey,
                       "verified": ver, "changes": _adj_changes(base0, last["base"], last["knobs"], self.fams),
                       "mattered": sorted([[k["label"], round(float(imp[tuple(k["path"])][0]), 4), imp[tuple(k["path"])][1], k["cur"]]
                                           for k in self.knobs(last["base"]) if tuple(k["path"]) in imp], key=lambda x: -x[1])[:20],
                       "direction": A.direction(base0), "kind": A.kind_of(base0), "kind_text": A.KIND_TXT.get(A.kind_of(base0), ""), "built": [],
                       "aim": "fade" if self.fade_aim else "better", "focus": self.job.get("focus"), "must": self.must, "adj_rows": self.adj_rows, "tf_rule": self.tf_rule}
        return rep


class AdjMut(AdjSmart):
    """the genetic mutation on the adjustments (owner 2026-12-15: "it really needs to add any number of indicators or Math — not to the entry
    and exit, to the adjustment"): a genetic search over the adjustments of the families chosen — conditions on the genetic mutation's genes
    (the catalogue's indicators; with Math also the ready-made formulas, where you choose: when an adjustment opens, when its leg closes, or
    both) added to WHEN AN ADJUSTMENT OPENS (AND) and as a NEW EXIT FOR ITS LEG (any of them, OR) — up to 6 and 4 each —, its own conditions
    removed, its numbers moved; tournament, crossover, stronger mutation while stuck, newcomers; then the best ones walked step by step;
    every candidate an ordinary backtest on the Rust kernel, on the search's cores, the genes worked out once and shared. Then the final grid
    (the ranking you see) and the check."""

    MAX_O, MAX_C = 3, 2         # (2026-12-22, was 6 / 4: more conditions on an adjustment that acts on few trades fit the past, not an edge)

    def __init__(self, job, market, lot, progress, seconds, cores, keep, say, fams, seed=11):
        super().__init__(job, market, lot, progress, seconds, cores, keep, say, fams)
        from . import genmut as GM
        from ..session import of as session_of
        self.GM = GM
        al = self.allow
        self.math = al.get("math", True) is not False
        self.mside = al.get("math_side") if al.get("math_side") in ("entry", "exit") else "both"
        self.rng = np.random.default_rng(seed)
        b = job["base"]
        self.second = job.get("second") or None                    # a second script (2026-12-16): its genes, within its share of the conditions
        if self.second and int(self.second.get("pct", 20)) <= 0:
            self.second = None                                     # (0 %: nothing on it)
        # 2026-12-22: the wider pool (more periods and intervals, more CPR levels) and only genes Qubit fills by itself (strict)
        self.genes = [g for g in GM.gene_pool(b, session_of(b["index"]), self._vol(), math=self.math, second=self.second, wide=True, lines=job.get("lines"))
                      if qubit_ok(g.items, strict=True)]
        self.screen_info = None
        if self.tf_rule and self.tf_rule.get("main"):                # the timeframe rule: genes on the quant's main interval (or day-based)
            self.genes = GM.same_tf(self.genes, self.tf_rule["main"])
        self.hall, self.seen, self.gens, self.bank, self.T, self.R, self.NK = {}, set(), 0, [], [], [], []
        # owner 2026-12-19 ("the mutation on the adjustments takes 40 minutes for 10 lakh"): a generation = 16 a core (was 4) — each core builds,
        # checks and tests its own candidates (_gene_task), so the cores are busy instead of waiting on the main process
        self.batch = max(64, 16 * self.cores)
        # 2026-12-20: breeding draws from Python's random (numpy's scalar draws cost microseconds each — the main process bred slower than
        # 16 Rust threads tested); seeded from the search's own generator, so a run is reproducible
        import random as _random
        self.pr = _random.Random(int(self.rng.integers(1 << 62)))

    def _vol(self):
        return volsrc.source(self.mk, self.job["base"]["index"])   # ("fut" on an index — 2026-12-31)

    def _bank(self, q0):
        """the genes worked out once here (as many as the memory allows), pinned and shared by the cores; each one's levels from the ranked days"""
        from .indicators import CATALOGUE
        cache = self.S.cache
        per = len(self.mk.days) * getattr(self.mk, "N", 375) * 8
        want = int(min(4e9, max(3e8, 0.25 * (self.GM._mem_limit() - A.KEEP_MB))))
        chosen, used = [], 0
        perm = [int(x) for x in self.rng.permutation(len(self.genes))]
        pref = self._screen(q0)                                    # (2026-12-22: the promising genes first, then the drawn ones)
        if pref:
            top = set(pref)
            perm = pref + [i for i in perm if i not in top]
        if self.second:                                            # (the second script's genes first: up to a fifth of the bank — 2026-12-16)
            sec = [i for i in perm if self.genes[i].sec][:MUT_GENES // 5]
            perm = sec + [i for i in perm if i not in set(sec)]
        for i in perm:
            g = self.genes[i]
            est = (sum(len(CATALOGUE[x["type"]][1]) for x in g.items if x.get("type") in CATALOGUE) + (1 if g.items[-1].get("type") == "math" else 0)) * per
            if used + est > want and len(chosen) >= 12:
                continue
            chosen.append(i)
            used += est
            if len(chosen) >= MUT_GENES:
                break
        sb = copy.deepcopy(q0)
        have, terms = {x["id"] for x in sb.get("indicators") or []}, []
        for i in chosen:
            g = self.genes[i]
            sb["indicators"] += [copy.deepcopy(x) for x in g.items if x["id"] not in have]
            have |= {x["id"] for x in g.items}
            terms.append({"left": copy.deepcopy(g.operand), "op": "above", "right": {"num": 0}})
        sb["cases"][0]["entry"] = {"terms": terms, "joins": ["OR"] * (len(terms) - 1)}
        n = normalize(sb)
        base_keys = set(cache)
        pinned, cache.pinned = cache.pinned, None                  # (nothing let go while the bank is worked out)
        r = Run(n, self.mk, self.lot, cache=cache)
        lo, hi = self.mk.first * r.N, (self.mk.first + self.S.split) * r.N
        for i, t in zip(chosen, n["cases"][0]["entry"]["terms"]):
            self.genes[i].levels = self.GM.levels_of(np.asarray(r.operand(t["left"]), float)[lo:hi])
        for k in [k for k in cache if k.startswith("term:") and k not in base_keys]:
            cache.pop(k)
        cache.pinned = (pinned or set()) | (set(cache) - base_keys)
        cache.bytes = 0
        del r
        self.bank = [i for i in chosen if self.genes[i].levels]
        self.close(keep=True)                                      # (the cores forked again: they share the bank)
        self._fork()
        self.note("genes", f"Gene pool: {len(self.bank)} indicators{' and ready-made formulas' if self.math else ''} worked out once and shared by every core "
                  f"(of {len(self.genes)}), each with its levels from the ranked days")

    def _setup(self, q0):
        self.q0 = q0
        us = [u for u in units(q0) if u["fam"] in self.fams]
        self.T = []
        for u in us:
            if u["open"] is not None:
                self.T.append(("o", u["open"], tuple(u["legs"]), u["name"]))
                self.T.append(("c", u["open"], tuple(u["legs"]), u["name"]))
            else:
                self.T.append(("o", u["adjs"][0], (), u["name"]))
        adjs = q0["cases"][0]["adjustments"]
        self.R = [(k, ti) for _, k in sorted(work_of(q0, self.fams)) for ti, t in enumerate(adjs[k]["when"]["terms"])
                  if not _flag(t) and any(not _flag(x) for j, x in enumerate(adjs[k]["when"]["terms"]) if j != ti)]
        self.NK = [(k, A.values_of(k, 7)) for k in adj_knobs(q0, work_of(q0, self.fams)) if k["path"][0] == "cases"]

    def build(self, gn):
        s = copy.deepcopy(self.q0)
        adjs = s["cases"][0]["adjustments"]
        for x in gn:
            if x[0] == "n":
                k, vals = self.NK[x[1]]
                for p in [k["path"], *k.get("also", [])]:
                    O._at(s, p[:-1])[p[-1]] = vals[x[2]]
        rm = {}
        for x in gn:
            if x[0] == "r":
                k, ti = self.R[x[1]]
                rm.setdefault(k, set()).add(ti)
        for k, tis in rm.items():
            w = adjs[k]["when"]
            ts, js = list(w["terms"]), list(w.get("joins") or ["AND"] * (len(w["terms"]) - 1))
            if not any(not _flag(t) for i, t in enumerate(ts) if i not in tis):
                continue                                           # (never left with only "already in / exited" checks)
            for i in sorted(tis, reverse=True):
                del ts[i]
                if js:
                    del js[max(0, i - 1)]
            w["terms"], w["joins"] = ts, js
        have = {x["id"] for x in s.get("indicators") or []}
        o_add, c_add = {}, {}
        for x in gn:
            if x[0] != "a":
                continue
            kind, k, legs, nm = self.T[x[1]]
            g = self.genes[x[2]]
            s["indicators"] = list(s.get("indicators") or []) + [copy.deepcopy(y) for y in g.items if y["id"] not in have]
            have |= {y["id"] for y in g.items}
            t = {"left": copy.deepcopy(g.operand), "op": x[3], "right": {"num": float(g.levels[x[4]])}}
            (o_add if kind == "o" else c_add).setdefault((k, legs, nm), []).append(t)
        for (k, _, _), ts in o_add.items():
            w = adjs[k]["when"]
            n0 = len(w["terms"])
            w["joins"] = list(w.get("joins") or ["AND"] * max(0, n0 - 1)) + ["AND"] * len(ts)
            w["terms"] = list(w["terms"]) + ts
        for (k, legs, nm), ts in c_add.items():
            if len(adjs) >= 20:
                break
            adjs.append({"name": f"Exit of leg {legs[0]} (mutation)"[:60], "when": {"terms": ts + [_f(legs[0], "entered")],
                         "joins": ["OR"] * (len(ts) - 1) + ["AND"]}, "actions": [_close(n) for n in legs]})
        return s

    def tf_ok_g(self, gn):
        """does the version keep the timeframe rule (tfrule.ok on what build() makes)? Counted from its own conditions left + its genes'
        indicators, without building it (a mutation asks this for every version)"""
        tr = self.tf_rule
        if not tr:
            return True
        memo = self.__dict__.setdefault("_tf_memo", {})
        rm = tuple(sorted(x for x in gn if x[0] == "r"))
        own = memo.get(rm)
        if own is None:
            q = self.build(rm)
            own = memo[rm] = {q["indicators"][i]["id"]: tf for i, tf in TF._counted(q)}
        used = dict(own)
        for x in gn:
            if x[0] == "a":
                m = memo.get(x[2])
                if m is None:                                      # what this gene adds: read by one condition of a quant of its own
                    g = self.genes[x[2]]
                    q = {"indicators": g.items, "cases": [{"entry": {"terms": [{"left": g.operand, "op": "above", "right": {"num": 0}}], "joins": []},
                                                           "legs": []}]}
                    m = memo[x[2]] = {g.items[i]["id"]: tf for i, tf in TF._counted(q)}
                used.update(m)
        if not used:
            return True
        n = {}
        for tf in used.values():
            n[tf] = n.get(tf, 0) + 1
        sh = max(n.values()) / len(used)
        return sh >= tr["pct"] / 100.0 - 1e-9 or sh >= tr["floor"] - 1e-9

    def _gene_ok(self, gi, kind):
        g = self.genes[gi]
        return not (self.mside != "both" and g.items[-1].get("type") == "math" and (self.mside == "entry") != (kind == "o"))

    def _rand_add(self, gn):
        cnt = {}
        for x in gn:
            if x[0] == "a":
                cnt[x[1]] = cnt.get(x[1], 0) + 1
        for _ in range(30):
            ti = self.pr.randrange(len(self.T))
            kind = self.T[ti][0]
            if cnt.get(ti, 0) >= (self.MAX_O if kind == "o" else self.MAX_C):
                continue
            gi = self.bank[self.pr.randrange(len(self.bank))]
            if not self._gene_ok(gi, kind):
                continue
            return ("a", ti, gi, self.GM.OPS[self.pr.randrange(2)], self.pr.randrange(len(self.genes[gi].levels)))
        return None

    def _canon(self, gn):
        """one form for a genome: one number per knob (the last), no number for a condition it removes; and the second script's share rule
        (auto.sec_ok on the quant it builds — the last of its conditions on the second script dropped until it holds, 2026-12-16)"""
        last_n, out = {}, []
        for x in gn:
            if x[0] == "n":
                last_n[x[1]] = x
            else:
                out.append(x)
        gone = {self.R[x[1]] for x in out if x[0] == "r"}
        keep_n = [x for x in last_n.values() if not (self.NK[x[1]][0]["path"][4:5] == ["when"]
                                                     and (self.NK[x[1]][0]["path"][3], self.NK[x[1]][0]["path"][6]) in gone)]
        if self.second and getattr(self, "q0", None) is not None:
            while True:
                secs = [i for i, x in enumerate(out) if x[0] == "a" and self.genes[x[2]].sec]
                if not secs or A.sec_ok(self.build(tuple(out) + tuple(keep_n)), self.second):
                    break
                out.pop(secs[-1])
        return tuple(sorted(set(out) | set(keep_n), key=str))

    def mutate(self, gn, strength=1):
        gn = list(gn)
        for _ in range(max(1, strength)):
            p = self.pr.random()
            adds = [i for i, x in enumerate(gn) if x[0] == "a"]
            if p < 0.32 or not gn:
                x = self._rand_add(gn)
                if x:
                    gn.append(x)
            elif p < 0.44:
                del gn[self.pr.randrange(len(gn))]
            elif p < 0.52 and self.R:
                x = ("r", self.pr.randrange(len(self.R)))
                if x in gn:
                    gn.remove(x)
                else:
                    gn.append(x)
            elif p < 0.62 and self.NK:
                ni = self.pr.randrange(len(self.NK))
                gn = [x for x in gn if not (x[0] == "n" and x[1] == ni)] + [("n", ni, self.pr.randrange(len(self.NK[ni][1])))]
            elif adds:
                i = adds[self.pr.randrange(len(adds))]
                _, ti, gi, op, li = gn[i]
                q = self.pr.random()
                if q < 0.3:
                    for _ in range(10):
                        g2 = self.bank[self.pr.randrange(len(self.bank))]
                        if self._gene_ok(g2, self.T[ti][0]):
                            gn[i] = ("a", ti, g2, op, self.pr.randrange(len(self.genes[g2].levels)))
                            break
                elif q < 0.5:
                    gn[i] = ("a", ti, gi, "below" if op == "above" else "above", li)
                elif q < 0.62 and len(self.T) > 1:
                    t2 = self.pr.randrange(len(self.T))
                    if self._gene_ok(gi, self.T[t2][0]):
                        gn[i] = ("a", t2, gi, op, li)
                else:
                    L = len(self.genes[gi].levels)
                    gn[i] = ("a", ti, gi, op, int(min(L - 1, max(0, li + (1 if self.pr.random() < 0.5 else -1)))))
            else:
                x = self._rand_add(gn)
                if x:
                    gn.append(x)
        return self._canon(gn)

    def cross(self, a, b):
        pool = list(dict.fromkeys(list(a) + list(b)))
        if not pool:
            return ()
        child = [x for x in pool if self.pr.random() < 0.5] or [pool[self.pr.randrange(len(pool))]]
        return self._canon(child)

    def fit(self, gn, r):
        """one number on the ranked days (the genetic mutation's own, genmut.GenMut.fit): the goals against your quant now, a step and more
        for being worse than it in profit, worst fall or Kelly, earning in more of the 8 stretches, a fade costs heavily, simpler wins ties"""
        if r is None or self.under_k(r):
            return None
        f, c = self.J(r, self.cur), self.cur
        if not self.fade_aim:
            pf, d, k = (self.jp + O.FIELDS.index(x) for x in ("profit", "max_dd", "kelly"))
            short = 0.0
            if r[pf] < c[pf]:
                short += min(1.0, (c[pf] - r[pf]) / max(abs(c[pf]), 1.0))
            if r[d] > c[d]:
                short += min(1.0, (r[d] - c[d]) / max(abs(c[d]), 1.0))
            if r[k] < c[k]:
                short += min(1.0, (c[k] - r[k]) / max(abs(c[k]), 1e-6))
            more, miss = self.missed(r) if self.must else (0.0, 0)    # (the ticked conditions, 2026-12-27)
            short += more
            if short > 0:
                f -= 0.15 + 1.5 * short
            if miss:
                f -= 0.15 * miss
        S = self.S.S
        if S:
            W = self.W
            f += 0.15 * (float((np.asarray(r[W - 2 * S:W - S]) > 0).mean()) - float((np.asarray(c[W - 2 * S:W - S]) > 0).mean()))
        if self.new_fade(r, self.cur):
            f -= 0.25
        return float(f - COMPLEX * sum(1 for x in gn if x[0] == "a"))

    def evaluate(self, gs):
        self._collect(self._submit(gs))

    def _submit(self, gs, ex=None):
        """the new genomes marked tried and sent to the engine — on Rust through `ex` (a thread: the core releases the GIL, so the main
        process breeds the next generation while every core tests this one, 2026-12-20), else at once; _collect takes their rows"""
        gs = [g for g in dict.fromkeys(gs) if g is not None and g not in self.seen]
        self.seen.update(gs)
        if not gs:
            return None
        if getattr(self, "rplan", None) is not None:
            if ex is not None:
                return (gs, ex.submit(self.rplan.eval, gs, self.cores))
            return (gs, self.rplan.eval(gs, self.cores))
        return (gs, (self.rows_g(gs), None))

    def _collect(self, h):
        if h is None:
            return
        gs, x = h
        rows, ok_ = x.result() if hasattr(x, "result") else x
        if ok_ is not None:
            self.tested += ok_
        for g, r in zip(gs, rows):
            f = self.fit(g, r)
            if f is not None:
                self.hall[g] = (f, r)
        if len(self.hall) > 800:                                   # (the best 400 kept — 2026-12-20: it dropped only 400 a time, so with
            self.hall = dict(heapq.nlargest(400, self.hall.items(), key=lambda kv: kv[1][0]))   # 1,000 new a generation it grew past 1 lakh)

    def _row_g(self, g):
        """one genome → (checked, its row): built, checked (normalize, realistic) and tested — exactly what rows([build(g)]) does"""
        q = self.build(g)
        try:
            n = normalize(q)
        except Invalid:
            return (False, None)
        if n is None or not self.realistic(q):
            return (False, None)
        return (True, self._row_n(n))

    def rows_g(self, gs):
        """the genomes' rows, each built, checked and tested in a forked core (they hold q0, the genes and their levels — forked after
        _bank); the main process sends only the small genomes (profile 2026-12-19: building + normalize here took 2.4 ms a candidate, one at
        a time, so 16 cores waited on it). The same rows as rows([build(g)]): the same build, normalize and engine"""
        out = [None] * len(gs)
        if not gs:
            return out
        t0 = time.monotonic()
        rp = (self._rp or {}).get("grows") or {}
        todo = [i for i, g in enumerate(gs) if repr(g) not in rp]
        ok = 0
        for i, g in enumerate(gs):
            if repr(g) in rp:
                ok_, out[i] = rp[repr(g)]
                ok += ok_
        res = self._on_cores_g([gs[i] for i in todo]) if len(todo) >= 2 else None
        if res is None:
            res = [self._row_g(gs[i]) for i in todo]
        jr = self._jr.setdefault("grows", {})
        for i, (ok_, r) in zip(todo, res):
            out[i] = r
            ok += ok_
            jr[repr(gs[i])] = (ok_, r)
        self.tested += ok                                          # (as rows(): the candidates that passed the check)
        self.tm["quick"] += time.monotonic() - t0
        return out

    def _on_cores_g(self, gs):
        """_on_cores for genomes (the same watch for a killed core, the same fork-again)"""
        if os.environ.get("AUTO_SERIAL"):
            return None
        for _ in range(4):
            free = A._mem_free()
            if self.pool is not None and free is not None and free < A.LOW_MB:
                self.close(keep=True)
            if self.pool is None:
                self._fork()
                if self.pool is None:
                    return None
            procs = list(self.pool._pool)
            res = self.pool.map_async(_gene_task, gs, chunksize=max(1, len(gs) // (self.pool_n * 2)))
            t0 = time.monotonic()
            while not res.ready():
                res.wait(1)
                if any(p.exitcode is not None for p in procs):
                    break
                if time.monotonic() - t0 > O.WATCH:
                    raise RuntimeError("A core of the mutation stopped answering — start it again with a smaller budget")
            else:
                return res.get()
            self.close(keep=True)
            self.shrink += 1
        return None

    def _best_f(self):
        return max((v[0] for v in self.hall.values()), default=-9.0)

    def _pick(self, top):
        return top[min(self.pr.randrange(len(top)) for _ in range(3))][0]      # (a tournament of 3 among the best)

    def explore(self, cap, until):
        t0 = self.tested
        first = [()] + [self._canon([x]) for x in (self._rand_add(()) for _ in range(2 * self.batch)) if x]
        first += [self.mutate(g, 1) for g in first[1:self.batch + 1]]
        self.evaluate(first)
        best, stale, self.epochs = self._best_f(), 0, 1
        self.dry, self.exhausted, self.lvl = 0, False, 0
        from concurrent.futures import ThreadPoolExecutor
        ex = ThreadPoolExecutor(1) if getattr(self, "rplan", None) is not None else None
        try:
            self._explore_loop(t0, cap, until, best, stale, ex)
        finally:
            if ex is not None:
                ex.shutdown(wait=True)

    def _explore_loop(self, t0, cap, until, best, stale, ex):
        pending = None
        while self.tested - t0 < cap and time.monotonic() < until and self.left() > 180:
            if stale >= 25:
                self._collect(pending)
                pending = None                                        # stuck: a fresh start from new random versions and the best few — the
                self.epochs += 1                                   # budget is used to explore further, never left unspent
                top = heapq.nlargest(6, self.hall.items(), key=lambda kv: kv[1][0])
                fresh = [self._canon([x]) for x in (self._rand_add(()) for _ in range(self.batch)) if x]
                fresh += [self.mutate(g, 3) for g, _ in top]
                self.evaluate(fresh)
                stale = 0
                continue
            self.gens += 1
            top = heapq.nlargest(24, self.hall.items(), key=lambda kv: kv[1][0]) or [((), (0.0, None))]
            # 2026-12-20 (O2014: 19 generations a second but ~3 new versions each — 1,024 children made in Python, nearly all tried
            # before, so the Rust threads waited): children are made until the batch is NEW versions; each round of repeats mutates
            # harder and brings more random ones. A generation that finds under 1 / 20 of a batch new after every round counts as
            # "used up"; three in a row → the search around the best is exhausted and it moves on (the budget is "up to").
            kids, local = [], set()
            r0 = min(6, max(0, self.lvl - 1))                      # (start one round below where the last generation filled up)
            for rnd in range(r0, r0 + 8):
                want = self.batch - len(kids)
                if want <= 0:
                    break
                self.lvl = rnd
                for _ in range(2 * want if rnd > r0 else want):
                    p = self.pr.random()
                    if p < 0.15 and len(top) > 1:
                        g = self.mutate(self.cross(self._pick(top), self._pick(top)), 1 + rnd)
                    elif p < min(0.6, 0.25 + 0.05 * rnd):
                        x = self._rand_add(())
                        g = self.mutate(self._canon([x]), rnd) if x and rnd else (self._canon([x]) if x else ())
                    else:
                        g = self.mutate(self._pick(top), 1 + stale // 6 + rnd)
                    if g in self.seen or g in local:
                        continue
                    local.add(g)
                    kids.append(g)
                    if len(kids) >= self.batch:
                        break
            if len(kids) < max(1, self.batch // 20):
                self.dry = getattr(self, "dry", 0) + 1
                if self.dry >= 3:
                    self.exhausted = True
                    self._collect(pending)
                    self.evaluate(kids)
                    return
            else:
                self.dry = 0
            h = self._submit(kids, ex)                            # (this generation on the cores …)
            self._collect(pending)                                 # (… while the last one's rows are read)
            pending = h
            if self.tested == t0 and len(self.seen) >= max(3000, 3 * self.batch):
                self._collect(pending)                             # 2026-12-27 (O3237: 36 lakh versions made in 20 minutes, every one refused,
                pending = None                                     # the count frozen): thousands and not one may run → no use going on
                if self.tested == t0:
                    self.refused = True
                    return
            nb = self._best_f()
            stale = 0 if nb > best + 1e-6 else stale + 1
            best = max(best, nb)
            self.say(f"Mutation · generation {self.gens} · {len(self.seen):,} versions of the adjustments tried")
        self._collect(pending)

    def _neighbours(self, gn):
        out = []
        for i, x in enumerate(gn):
            out.append(self._canon(gn[:i] + gn[i + 1:]))
            if x[0] == "a":
                _, ti, gi, op, li = x
                out.append(self._canon(gn[:i] + (("a", ti, gi, "below" if op == "above" else "above", li),) + gn[i + 1:]))
                for d in (-1, 1):
                    if 0 <= li + d < len(self.genes[gi].levels):
                        out.append(self._canon(gn[:i] + (("a", ti, gi, op, li + d),) + gn[i + 1:]))
            elif x[0] == "n":
                for d in (-1, 1):
                    if 0 <= x[2] + d < len(self.NK[x[1]][1]):
                        out.append(self._canon(gn[:i] + (("n", x[1], x[2] + d),) + gn[i + 1:]))
        for _ in range(4):
            y = self._rand_add(gn)
            if y:
                out.append(self._canon(list(gn) + [y]))
        return out

    def refine(self, cap, until):
        """the most different best ones walked step by step: a better neighbour → a step there; none → stop"""
        t0, seen_r, tops = self.tested, set(), []
        for g, (f, r) in sorted(self.hall.items(), key=lambda kv: -kv[1][0]):
            key = (round(float(r[2 * O.NF]), 0), int(r[2 * O.NF + 1]))
            if key in seen_r:
                continue
            seen_r.add(key)
            tops.append(g)
            if len(tops) >= 3:
                break
        for g0 in tops:
            cur_g, cur_f = g0, self.hall[g0][0]
            for _ in range(12):
                if self.tested - t0 >= cap or time.monotonic() >= until or self.left() < 150:
                    return
                nb = self._neighbours(cur_g)
                self.evaluate(nb)
                cands = [(self.hall[g][0], g) for g in nb if g in self.hall]
                if not cands or max(cands)[0] <= cur_f + 1e-6:
                    break
                cur_f, cur_g = max(cands)
                self.say(f"Mutation · walking the best ones step by step · {len(self.seen):,} tried")

    def _words(self, gn):
        out = []
        adjs = self.q0["cases"][0]["adjustments"]
        for x in gn:
            if x[0] == "a":
                kind, k, legs, nm = self.T[x[1]]
                g = self.genes[x[2]]
                out.append(f"{nm} — {'opens only when' if kind == 'o' else 'its leg also closes when'} {g.name} is {x[3]} {_rnd(float(g.levels[x[4]]))}")
            elif x[0] == "r":
                k, ti = self.R[x[1]]
                out.append(f"{adjs[k].get('name')} — no longer needs: {A.term_text(self.q0, adjs[k]['when']['terms'][ti])}")
            else:
                k, vals = self.NK[x[1]]
                out.append(f"{k['label'].replace(' …', '')}: {_rnd(k['cur'])} → {_rnd(vals[x[2]])}")
        return out

    def _ranked_trades(self, q):
        """q's trades on the ranked days (an ordinary backtest; illiquid ones left out) — None when it does not check"""
        try:
            n = normalize(q)
        except Invalid:
            return None
        cut = str(self.S.days[self.S.split])
        return [t for t in Run(n, self.mk, self.lot).run() if not t.get("illiquid") and t.get("pnl") is not None and str(t["day"]) < cut]

    def _events(self, q0):
        """the moments your adjustments (of the families worked on) acted on the ranked days: [(day index, minute, what it did to that trade
        against the quant without that adjustment, ₹)] — an opening by the minute its leg opened, a close by the minute it closed"""
        base_t = self._ranked_trades(q0)
        if not base_t:
            return []
        adjs = q0["cases"][0].get("adjustments") or []
        dmap = {str(d): i for i, d in enumerate(self.mk.days)}
        ev = []
        for u in units(q0):
            if u["fam"] not in self.fams:
                continue
            qw = without_units(q0, u["adjs"])
            wo = self._ranked_trades(qw) if qw is not None else None
            if wo is None:
                continue
            w = {_tkey(t): float(t["pnl"]) for t in wo}
            opener = adjs[u["open"]].get("name") if u["open"] is not None else None
            closers = {adjs[k].get("name") for k in u["adjs"]}
            for t in base_t:
                k = _tkey(t)
                if k not in w or str(t["day"]) not in dmap:
                    continue
                if opener:
                    ms = [L.get("em") for L in t.get("legs") or [] if L.get("adj") == opener]
                else:
                    ms = [L.get("xm") for L in t.get("legs") or [] if L.get("reason") in closers]
                ms = [m for m in ms if isinstance(m, int)]
                if ms:
                    ev.append((dmap[str(t["day"])], min(ms), float(t["pnl"]) - w[k]))
        return ev

    @staticmethod
    def _split_gain(x, d):
        """how much of your adjustment's harm a condition "x above / below a level" would have cut, keeping its help, as a share of all it
        did (0 … 1): the best level, keeping at least a fifth (≥ 3) of the moments and dropping ≥ 2 (a level that keeps almost nothing proves
        nothing). A moment with no value (warm-up) counts as the condition false"""
        ok = np.isfinite(x)
        n_all = len(d)
        tot = float(np.abs(d).sum())
        if ok.sum() < 6 or tot <= 0:
            return 0.0
        o = np.argsort(x[ok], kind="stable")
        xs, ds = x[ok][o], d[ok][o]
        lost = float(d[~ok].sum())                                 # (dropped by any level)
        n = len(ds)
        cs = np.cumsum(ds)
        i = np.arange(1, n)                                        # split between i − 1 and i
        real = xs[i - 1] < xs[i]
        keep_min = max(3, int(0.2 * n_all))
        g_above = np.where(real & (n - i >= keep_min) & (i >= 2), -cs[i - 1] - lost, -np.inf)            # keep the top n − i
        g_below = np.where(real & (i >= keep_min) & (n - i >= 2), -(cs[-1] - cs[i - 1]) - lost, -np.inf)  # keep the first i
        best = max(float(g_above.max(initial=-np.inf)), float(g_below.max(initial=-np.inf)), 0.0)
        return best / tot

    def _screen(self, q0):
        """2026-12-22 (owner: "the mutation must try different things … all the indicators, different settings, even the CPR"; it drew 160
        of ~300 genes at random): every gene read at the moments your adjustments acted on the ranked days, scored by how well one level of
        it splits the trades they helped from those they hurt (_split_gain) → the bank's order: the promising ones (≤ SCREEN_PER of a kind)
        for SCREEN_SHARE of the bank, the rest drawn as before. [] when the adjustments acted too rarely to read anything (< 6 moments)"""
        import re
        t0 = time.monotonic()
        try:
            ev = self._events(q0)
        except Exception as e:                                    # noqa: BLE001 — never fatal: the bank is drawn as before
            print(f"adjres: screen skipped — {e}", flush=True)
            return []
        if len(ev) < 6:
            return []
        d = np.array([e[2] for e in ev], float)
        score = {}
        idx = None
        CH = 24
        cand = [i for i, g in enumerate(self.genes) if not g.sec or self.second]
        for a in range(0, len(cand), CH):
            part = cand[a:a + CH]
            sb = copy.deepcopy(q0)
            have = {x["id"] for x in sb.get("indicators") or []}
            terms = []
            for i in part:
                g = self.genes[i]
                sb["indicators"] = list(sb.get("indicators") or []) + [copy.deepcopy(x) for x in g.items if x["id"] not in have]
                have |= {x["id"] for x in g.items}
                terms.append({"left": copy.deepcopy(g.operand), "op": "above", "right": {"num": 0}})
            sb["cases"][0]["entry"] = {"terms": terms, "joins": ["OR"] * (len(terms) - 1)}
            try:
                n = normalize(sb)
                r = Run(n, self.mk, self.lot)
                if idx is None:
                    idx = np.array([di * r.N + m for di, m, _ in ev], np.int64)
                for i, t in zip(part, n["cases"][0]["entry"]["terms"]):
                    v = np.asarray(r.operand(t["left"]), float)
                    score[i] = self._split_gain(v[idx], d)
                del r
            except (Invalid, IndexError, KeyError, ValueError) as e:
                print(f"adjres: screen part skipped — {e}", flush=True)
        kind = lambda g: re.sub(r"[\d_.]+(m\d+|w)?$", "", g.key.split("·")[-1].strip())          # noqa: E731 — rsi14_5 → rsi, kcpos_2_m15 → kcpos
        per, pref = {}, []
        for i in sorted(score, key=lambda i: -score[i]):
            if score[i] <= 0.02 or len(pref) >= int(SCREEN_SHARE * MUT_GENES):
                break
            k = kind(self.genes[i])
            if per.get(k, 0) >= SCREEN_PER:
                continue
            per[k] = per.get(k, 0) + 1
            pref.append(i)
        self.screen_info = {"pool": len(self.genes), "events": len(ev), "screened": len(score), "promising": len(pref),
                            "seconds": round(time.monotonic() - t0, 1),
                            "top": [f"{self.genes[i].name} — {round(100 * score[i])} % of the harm cut" for i in pref[:6]]}
        return pref

    def _prune(self, g):
        """backward steps (2026-12-22): a piece of the version (an added condition, a removal, a moved number) goes when the version without it
        scores as well — each piece must earn its place (COMPLEX per added condition is in the number)"""
        cur = g
        for _ in range(16):
            if cur not in self.hall:
                self.evaluate([cur])
            if cur not in self.hall or not cur:
                return cur
            f0 = self.hall[cur][0]
            subs = [self._canon(cur[:i] + cur[i + 1:]) for i in range(len(cur))]
            self.evaluate(subs)
            ok = [(self.hall[x][0], -len(x), x) for x in subs if x in self.hall and self.hall[x][0] >= f0 - 1e-9]
            if not ok:
                return cur
            cur = max(ok)[2]
        return cur

    def _quality(self, fins, q0):
        """the pick, with its quality (2026-12-22): the best versions in order, each trimmed (_prune), kept only when it acts on enough trades
        of the ranked days against where the mutation started (MIN_ACT / ACT_SHARE); none → the adjustments as they started"""
        base_t = self._ranked_trades(q0) or []
        need = max(MIN_ACT, int(round(ACT_SHARE * len(base_t))))
        seen, items, pick, acted_pick, cut = set(), [], (), 0, 0
        for _, g, _ in fins[:12]:
            g2 = self._prune(g)
            if g2 in seen:
                continue
            seen.add(g2)
            if not g2:                                             # (trimmed to nothing, or the start itself ranks here: it stays)
                break
            cut += sum(1 for x in g if x[0] == "a") - sum(1 for x in g2 if x[0] == "a")
            nt = self._ranked_trades(self.build(g2))
            if nt is None:
                continue
            c = compare(base_t, nt)
            acted = c["changed"] + c["new_trades"] + c["gone_trades"]
            if acted >= need:
                pick, acted_pick = g2, acted
                break
            items.append(f"Left out: {'; '.join(self._words(g2))[:160]} — it changed only {acted} trade{'' if acted == 1 else 's'} of the ranked days")
            if len(seen) >= 8:
                break
        if pick:
            text = (f"Quality: the mutation's pick changes {acted_pick} trades of the ranked days (at least {need} needed), and every piece it adds "
                    f"earns its place" + (f" — {cut} condition{'' if cut == 1 else 's'} that added nothing taken out" if cut else ""))
        else:
            text = (f"Quality: no version of the mutation changed at least {need} trades of the ranked days with every piece earning its place — "
                    "the adjustments stay as the mutation found them at the start (fewer trades would be luck, not an edge)")
        return {"pick": pick, "need": need, "acted": acted_pick, "trimmed": cut, "text": text, "items": items[:6]}

    def run_mut(self, base0, q0, start_label, budget):
        """the search on q0's adjustments with `budget` quick tests, then the final grid on the best one → the report"""
        self._setup(q0)
        if not self.T:
            return self.run_adj(base0, q0, start_label, walk=False), {"why": "no adjustment of the families chosen to work on"}
        self.say("Mutation · working out the genes once")
        self._bank(q0)
        if not self.bank:
            return self.run_adj(base0, q0, start_label, walk=False), {"why": "no gene with levels"}
        # round 70 (owner 2026-12-19: "1 crore under 10 minutes … Rust alone, Python only the backup"): the candidates on the Rust mutation
        # engine (engine/adjplan.py) once 40 random ones equal the Python engine bit for bit — else the Python path (rows_g), and why
        self.rplan, self.rust_why = None, ""
        if os.environ.get("LENS_ADJ_RUST", "1") != "0":
            from . import adjplan
            self.say("Mutation · preparing the Rust engine and checking it against the Python engine")
            try:
                rp_ = adjplan.AdjPlan(self, cores=self.cores)
                ok_, why_ = rp_.check(threads=self.cores)
                if ok_:
                    self.rplan = rp_
                    self.close(keep=True)                          # (2026-12-25: the idle helper cores' memory back — the Rust threads do the work)
                    self.batch = max(self.batch, 64 * self.cores)  # (no Python per candidate: large generations keep the threads busy)
                else:
                    rp_.free()
                    self.rust_why = why_
            except (adjplan.Unsupported, core.Unsupported) as e:
                self.rust_why = str(e)
            if self.rust_why:
                print(f"adjres: the mutation stays on Python — {self.rust_why}", flush=True)
                self.slow_txt = A.SLOW_TXT
        T = self.left()
        self.explore(int(budget * 0.75), time.monotonic() + max(60.0, 0.55 * T))
        n1 = self.tested
        self.refine(max(0, budget - n1), time.monotonic() + max(60.0, 0.25 * T))
        fins = []
        for g, (f, r) in self.hall.items():
            fins.append(((self.goal_met(r), self.oos_ok(r, self.cur, A.TOL_OOS), not self.fades_in(r), f), g, r))
        fins.sort(key=lambda x: x[0], reverse=True)
        qual = self._quality(fins, q0) if fins else None
        info = {"generations": self.gens, "epochs": getattr(self, "epochs", 1), "tried": len(self.seen), "tested": self.tested, "genes": len(self.bank),
                "engine": "rust" if getattr(self, "rplan", None) is not None else "python", "why_python": getattr(self, "rust_why", ""), "exhausted": bool(getattr(self, "exhausted", False)), "hall": []}
        if getattr(self, "rplan", None) is not None:
            self.rplan.free()
            self.rplan = None
        if not fins:
            why_ = "no version with enough trades"
            if getattr(self, "refused", False):
                why_ = ("every version was refused by your limits" + (f" (at least {self.tf_rule['pct']:.0f} % of the indicators on one timeframe)" if self.tf_rule else "")
                        + " — only the adjustments' own numbers were searched")
                self.note("explore", f"Mutation stopped early: {why_}", items=[])
            return self.run_adj(base0, q0, start_label, walk=False), {**info, "why": why_}
        _, gb, rb = fins[0]
        if qual is not None:
            gb = qual["pick"]
            info["quality"] = {k: v for k, v in qual.items() if k != "pick"}
        info["added"] = self._words(gb)
        shapes = set()
        for _, g, r in fins:
            key = (round(float(r[2 * O.NF]), 0), int(r[2 * O.NF + 1]), round(float(r[2 * O.NF + O.FIELDS.index("max_dd")]), 0))
            if key in shapes or len(info["hall"]) >= 10:
                continue
            shapes.add(key)
            gg = lambda part, k_: round(float(r[part * O.NF + O.FIELDS.index(k_)]), 2)          # noqa: E731
            info["hall"].append({"quant": self.build(g), "adj": self._words(g) or ["the adjustments as they were"], "entry": [], "exit": [],
                                 "beats": bool(self.goal_met(r)), "whole": self.S.whole(r), "oos_ok": bool(self.unseen_ok(r, self.cur, A.TOL_OOS)),
                                 "profit": gg(2, "profit"), "is_profit": gg(0, "profit"), "oos_profit": gg(1, "profit"), "max_dd": gg(2, "max_dd"),
                                 "kelly": gg(2, "kelly"), "trades": int(r[2 * O.NF + 1])})
        q1 = self.build(gb)
        self.budget = max(self.reserve, self.budget - self.tested)  # (the search's own tests count: the final ranking gets what is left)
        self.note("explore", f"Mutation: {len(self.seen):,} versions of the adjustments tried in {self.gens} generations"
                  + (" (every new version around the best was tried — the search stopped there)" if info["exhausted"] else "")
                  + ", then the best ones walked step by step", items=info["added"] or ["nothing better than where it started — the adjustments stay as they were"])
        self.adj_rows += [{"part": w.split(" — ")[0], "what": w.split(" — ", 1)[-1], "tag": "added" if " no longer needs" not in w else "removed"}
                          for w in info["added"] if " — " in w]
        if self.screen_info:
            si = self.screen_info
            self.note("screen", f"Gene pool: {si['pool']:,} indicators and formulas Qubit fills by itself, each read at the {si['events']} moments your "
                      f"adjustments acted on the ranked days — {si['promising']} split the trades they helped from those they hurt; the best of them "
                      f"went to the search first", items=si["top"])
        if qual is not None:
            self.note("quality", qual["text"], items=qual["items"])
        rep = self.run_adj(base0, q1, "The mutation's best", walk=False)
        return rep, info


def _gene_task(g):
    """one genome's (checked, row) in a forked core of the adjustment mutation (AdjMut.rows_g) — a small indicator cache, as auto._row_task"""
    sm = A._SM["sm"]
    sm.S.cache.LIMIT = 30e6
    return sm._row_g(g)


def plan_budget(plan, sh, B):
    """each family's share of the budget, then each way's: its fitted values (every combination within its share); what a way or a family
    cannot use (its finest values are fewer) goes on to the ones after it — (family budgets, {(fam, key): (values, settings, share)})"""
    tot = sum(sh.values())
    rem = {f: B * sh[f] / tot for f, _ in plan}
    budgets, grids = {}, {}
    for i, (f, ts) in enumerate(plan):
        left = budgets[f] = max(MIN_VARIANT * len(ts), int(rem[f]))
        for j, tpl in enumerate(ts):
            vb = max(MIN_VARIANT, left // (len(ts) - j))
            g = tpl.fit(vb) if tpl.nums else {}
            n = math.prod(len(x) for x in g.values()) if g else (1 if not tpl.nums else min(vb, tpl.size()))
            grids[(f, tpl.key)] = (g, n, vb)
            left = max(0, left - n)
        later = [g for g, _ in plan[i + 1:]]
        if left and later:
            w = sum(sh[g] for g in later)
            for g in later:
                rem[g] += left * sh[g] / w
    return budgets, grids


READY_SHARE = {"ready": 0.8, "optimize": 0.3, "mutate": 0.3}      # the ready-made research's share of the budget; the final grid 20 %; the mode the rest
FINAL_SHARE = 0.2


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, say=None):
    """the Adjustment Research → the optimizer's report (the final grid on the adjustments' numbers: the ranking, the comparison with your
    quant, the checks against luck — the page of the optimization / the mutation) + "auto" (what it did, step by step) + "adjres" (your
    adjustments sensed, every way tried, the other good choices, what each adjustment did)"""
    t0 = time.monotonic()
    base = job["base"]
    s0 = normalize(base)
    goals = [g for g in (job.get("goals") or []) if g in O.GOALS] or ["profit", "drawdown", "smooth"]
    focus = [f for f in ORDER if f in (job.get("adj_focus") or ORDER)]
    B_all = int(job["budget"])
    mode = job.get("adj_mode") if job.get("adj_mode") in MODES else "ready"
    when = job.get("adj_when") if job.get("adj_when") in ("after", "any") else "any"
    B = max(MIN_VARIANT, int(B_all * READY_SHARE[mode]))
    H = O.Search({**job, "knobs": [], "method": "grid", "budget": 1, "goals": goals, "target": "score"}, market, lot)
    tfr = TF.rule(base, job.get("tf_same"))                       # the timeframe rule (owner 2026-12-15), None = off

    def tf_ok(q):                                                  # (2026-12-27, O3237: a pick breaking the rule was handed on to the mutation —
        return q is not None and (not tfr or TF.ok(q, tfr["pct"], tfr["floor"]))          # every version bred from it was then refused)

    def lean(q):
        return Run(normalize(q), market, lot, cache=H.cache, lean=True).run()

    market.keep(keep)
    try:
        cur_t = H.counted(lean(base))
        H.cur = cur = H.row(*cur_t)
    finally:
        market.keep(0)
    sensed = units(base)
    plan, skipped, owns = [], {}, {}
    for f in focus:
        ways, why, own = family_ways(base, s0, f, when)
        if own:
            owns[f] = own
        if ways:
            plan.append((f, ways))
        else:
            skipped[f] = why
    if not plan:
        raise O.Invalid("None of the chosen adjustments fits this quant: " + "; ".join(f"{FAMS[f]} — {w}" for f, w in skipped.items()))
    sh = {f: max(0.0, float((job.get("adj_shares") or {}).get(f) or 0)) for f, _ in plan}
    if not sum(sh.values()):
        sh = {f: 1.0 for f, _ in plan}
    tot = sum(sh.values())
    budgets, grids = plan_budget(plan, sh, B)
    planned = sum(g[1] for g in grids.values()) + (B_all - B)
    done_before, deadline = [0], t0 + seconds
    n_var = sum(len(ts) for _, ts in plan)
    fams, winners, k_var, alts, fam_best, cands = [], [], 0, [], {}, []
    only = job.get("only_better", True)

    for f, ts in plan:
        rows = []
        for tpl in ts:
            k_var += 1
            grid, size, vb = grids[(f, tpl.key)]
            method = "grid" if grid or not tpl.nums else "smart"
            if say and say(f"{FAMS[f]} · {tpl.label} ({k_var} of {n_var})", done_before[0], planned) in (False, "pause"):
                raise O.Cancelled()
            try:
                q, knobs = tpl.make(base, s0, grid=grid)
                normalize(q)
                if tfr and not TF.ok(q, tfr["pct"], tfr["floor"]):
                    raise O.Invalid(f"it reads indicators on other timeframes — your limit is {tfr['pct']:.0f} % on one timeframe")
                sub = {**job, "_views": 0, "base": q, "knobs": O.check_knobs(q, knobs) if knobs else [], "method": method, "goals": goals, "target": "score",
                       "budget": size, **({"tf_rule": tfr} if tfr else {})}
            except O.Invalid as e:                                 # (a quant at its limits: 20 adjustments / 30 legs) — said, not fatal
                fams.append({"fam": f, "key": tpl.key, "label": tpl.label, "tested": 0, "found": False, "why": str(e)})
                continue
            info = {"key": tpl.key, "label": tpl.label, "own": isinstance(tpl, OwnTpl), "swap": isinstance(tpl, Swap), "budget": vb, "method": method,
                    "ranges": [{"label": kb["label"].split(" · ", 1)[-1], "lo": _rnd(kb["values"][0]), "hi": _rnd(kb["values"][-1]), "n": len(kb["values"])}
                               for kb in sub["knobs"]]}
            if not sub["knobs"]:                                   # (your own adjustment with no number to search: it as it is)
                r = H.row(*H.counted(lean(q)))
                done_before[0] += 1
                fade, beats = H.tags(r)
                v = {}
                info.update(tested=1, engine="kernel", better=int(bool(beats)), found=bool(beats), vals=v, words=tpl.words(v), beats=beats, fade=fade,
                            ranked=O.dic(r[:O.NF]), unseen=O.dic(r[O.NF:2 * O.NF]))
                rows.append((tpl, v, r))
                fams.append({"fam": f, **info})
                continue
            off = done_before[0]

            def prog(d, p, off=off):
                return progress(off + d, planned) if progress else True
            secs = max(60.0, (deadline - time.monotonic()) / max(1, n_var - k_var + 2))
            rep = O.run(sub, market, lot, prog, secs, cores=cores, keep=keep, cur_of=(cur, cur_t))
            tested = int(rep["summary"].get("tested") or 0)
            done_before[0] += tested
            sm = rep["summary"]
            pick = sm.get("robust") or sm.get("best")
            top_ = rep.get("top") or []
            mt = int(job.get("min_trades") or 20)
            near = [y for y in top_ if y.get("ok")] or [y for y in top_ if (y.get("all") or {}).get("trades", 0) >= mt]
            if tfr:
                near = [y for y in near if tf_ok(O.apply(q, sub["knobs"], y["combo"]))]
                if pick and not tf_ok(O.apply(q, sub["knobs"], pick["combo"])):
                    pick = None
            show = pick or (near[0] if near else None)
            info.update(tested=tested, engine=sm.get("engine"), better=sm.get("better"), found=bool(pick))
            if show:
                v = vals_of(sub["knobs"], show["combo"], tpl)
                qa = O.apply(q, sub["knobs"], show["combo"])
                r = H.row(*H.counted(lean(qa)))
                fade, beats = H.tags(r)
                info.update(vals=v, words=tpl.words(v), beats=beats, fade=fade, ranked=O.dic(r[:O.NF]), unseen=O.dic(r[O.NF:2 * O.NF]))
                rows.append((tpl, v, r))
            for x in near[:5]:
                alts.append((f, tpl, vals_of(sub["knobs"], x["combo"], tpl), x))
            fams.append({"fam": f, **info})
        if rows:
            sc = O.score(np.array([H.judged(x[2]) for x in rows] + [H.judged(cur)]), goals, H.jtg)
            i = int(np.argmax(sc[:-1]))
            fam_best[f] = (f, rows[i][0], rows[i][1], rows[i][2], float(sc[i]))
        ok = [x for x in rows if (H.tags(x[2])[1] or not only)]
        if ok:
            sc = O.score(np.array([H.judged(x[2]) for x in ok] + [H.judged(cur)]), goals, H.jtg)
            tpl, v, r = ok[int(np.argmax(sc[:-1]))]
            winners.append((f, tpl, v, r))
            for x in fams:
                if x["fam"] == f and x["key"] == tpl.key:
                    x["winner"] = True
    # all at once: the family winners together
    cands = [(w[0], [w], w[3], combine(base, [(w[1], w[2])])) for w in winners]
    if len(winners) > 1:
        qc = combine(base, [(w[1], w[2]) for w in winners])
        if qc is not None:
            cands.append(("all", winners, H.row(*H.counted(lean(qc))), qc))

    # quality (2026-12-22): a ready-made pick must act on enough trades of the ranked days (MIN_ACT / ACT_SHARE) — fewer is luck, not an edge
    cut_day = str(H.days[H.split])

    def ranked_t(q):
        try:
            n_ = normalize(q)
        except Invalid:
            return None
        return [t for t in Run(n_, market, lot).run() if not t.get("illiquid") and t.get("pnl") is not None and str(t["day"]) < cut_day]
    market.keep(keep)
    try:
        base_rt = ranked_t(base) or []
    finally:
        market.keep(0)
    need = max(MIN_ACT, int(round(ACT_SHARE * len(base_rt))))
    thin, acted_of, thin_final = [], {}, None

    def acts(c):
        key = id(c[3])
        if key not in acted_of:
            nt = ranked_t(c[3]) if c[3] is not None else None
            cm = compare(base_rt, nt) if nt is not None else None
            acted_of[key] = (cm["changed"] + cm["new_trades"] + cm["gone_trades"]) if cm else 0
            if acted_of[key] < need:
                nm = "all at once" if c[0] == "all" else f"{FAMS[c[0]]} · {c[1][0][1].label}"
                thin.append(f"{nm} — changed only {acted_of[key]} trade{'' if acted_of[key] == 1 else 's'} of the ranked days")
        return acted_of[key] >= need

    def best_of(cs):
        good = [c for c in cs if c[2] is not None and tf_ok(c[3]) and (H.tags(c[2])[1] or not only)]
        market.keep(keep)
        try:
            good = [c for c in good if acts(c)]
        finally:
            market.keep(0)
        if not good:
            return None
        sc = O.score(np.array([H.judged(c[2]) for c in good] + [H.judged(cur)]), goals, H.jtg)
        return good[int(np.argmax(sc[:-1]))]
    final = best_of(cands)
    if final is not None:
        q_ready = final[3]
        start = ("Ready-made: all at once" if final[0] == "all" else f"Ready-made: {FAMS[final[0]]} · {final[1][0][1].label}")
    elif fam_best:                                                 # none better than now: the best one found still starts the next step
        fb = max(fam_best.values(), key=lambda x: x[4])
        q_ready = combine(base, [(fb[1], fb[2])]) or base
        start = f"Ready-made: {FAMS[fb[0]]} · {fb[1].label} (not better than now on its own)"
        if not tf_ok(q_ready):
            q_ready, start, fb = base, "Your quant now", None
    else:
        q_ready, start = base, "Your quant now"
    rows_ready = []                                                # (the Changes table: what the ready-made step did)
    for f, tpl, v, _ in (final[1] if final is not None else ([(fb[0], fb[1], fb[2], None)] if fam_best and fb else [])):
        if isinstance(tpl, Swap):
            rows_ready.append({"part": f"Your own {tpl.names}", "what": f"taken out — replaced by the ready-made {FAMS[f].lower()}", "tag": "removed"})
        if not isinstance(tpl, OwnTpl):
            rows_ready.append({"part": f"{FAMS[f]} (ready-made)", "what": (tpl.tpl if isinstance(tpl, Swap) else tpl).words(v), "tag": "added"})
        elif tpl.after_ks:
            rows_ready.append({"part": f"Your own {tpl.names}", "what": "now opens only after your leg has closed (the same money)", "tag": "changed"})
    # the mode (Optimization / Mutation), then the final grid on the adjustments' numbers — the report you see
    rest = max(MIN_VARIANT, B_all - B)
    off = done_before[0]

    def m_say(text, d=0, p=0):
        return say(text, off + d, planned) if say else True

    def m_prog(d, p):
        return progress(off + d, planned) if progress else True
    al = {"remove": True, "add": True, "target": True, **(job.get("allow") or {})}
    cls = AdjMut if mode == "mutate" else AdjSmart
    sm = cls({**job, "base": base, "budget": rest, "goals": goals, "knobs": [], "allow": al}, market, lot, m_prog,
             max(120.0, deadline - time.monotonic()), cores, keep, m_say, focus)
    sm.reserve = max(9, int(B_all * FINAL_SHARE))
    sm.adj_rows = rows_ready
    mut = None
    try:
        if mode == "mutate":
            rep, mut = sm.run_mut(base, q_ready, start, max(200, rest - sm.reserve))
        else:
            rep = sm.run_adj(base, q_ready, start, walk=(mode == "optimize"))
        used_m = sm.tested + sm.used
    finally:
        sm.close()
        market.keep(0)
    done_before[0] += used_m
    out_fams = [{"fam": f, "name": FAMS[f], "share": round(100 * sh[f] / tot), "budget": budgets[f],
                 "settings": sum(grids[(f, t.key)][1] for t in ts)} for f, ts in plan]
    res = {"focus": focus, "when": when, "skipped": {f: {"name": FAMS[f], "why": w} for f, w in skipped.items()}, "families": out_fams, "templates": fams,
           "sensed": [{"fam": u["fam"], "fam_name": UNIT_FAMS.get(u["fam"], u["fam"]), "name": u["name"], "words": u["words"], "after": u["after"],
                       "worked": u["fam"] in focus} for u in sensed],
           "goals": goals, "budget": B_all, "mode": mode, "used": done_before[0], "ready_found": final is not None, "start": start,
           "quality": {"need": need, "ranked_trades": len(base_rt), "thin": thin},
           "current": {"ranked": O.dic(cur[:O.NF]), "unseen": O.dic(cur[O.NF:2 * O.NF]), "all": O.dic(cur[2 * O.NF:3 * O.NF])}}
    if mut is not None:
        res["mutation"] = {k: v for k, v in mut.items() if k != "hall"}
    if alts:
        sc = O.score(np.array([_row_of(x["all" if H.nuf else "is"]) for _, _, _, x in alts] + [H.judged(cur).tolist()]), goals, H.jtg)[:-1]
        seen, out = set(), []
        for i in np.argsort(-sc, kind="stable"):
            f, tpl, v, x = alts[int(i)]
            key = (f, tpl.key, tuple(sorted(v.items())))
            if key in seen:
                continue
            seen.add(key)
            qa = tpl.make(base, s0, v)[0]
            out.append({"fam": f, "name": FAMS[f], "key": tpl.key, "label": tpl.label, "vals": v, "words": tpl.words(v), "score": round(float(sc[int(i)]), 1),
                        "ranked": x["is"], "unseen": x["oos"], "all": x["all"], "beats": x["beats"], "fade": x["fade"],
                        "robust": (x.get("robust") or {}).get("score"), "quant": qa})
            if len(out) >= ALTS:
                break
        res["alternatives"] = out
    # what each adjustment did (each an ordinary backtest with its trades): the recommended setting, and each family's best
    market.keep(keep)
    try:
        bt = Run(s0, market, lot).run()
        for f, tpl, v, *_ in fam_best.values():
            qw = tpl.make(base, s0, v)[0]
            names = [qw["cases"][0]["adjustments"][k]["name"] for _, k in sorted(work_of(qw, [f]))]
            st = adj_stats(bt, Run(normalize(qw), market, lot).run(), qw, list(dict.fromkeys(names)) or None)
            for x in fams:
                if x["fam"] == f and x["key"] == tpl.key:
                    x["stats"] = st
        b = (rep or {}).get("summary", {}).get("robust") or (rep or {}).get("summary", {}).get("best") if rep else None
        if rep and b:
            q_fin = O.apply(rep["auto"]["base"], rep["auto"]["knobs"], b["combo"])
            nt = Run(normalize(q_fin), market, lot).run()
            bd, nd = _daily(H, bt), _daily(H, nt)
            res["final"] = {"quant": q_fin, "per_adj": adj_stats(bt, nt, q_fin), "cvar_before": cvar(bd), "cvar_after": cvar(nd), **compare(bt, nt)}
            frt = ranked_t(q_fin)                                  # (2026-12-22) the pick itself must act on enough trades of the ranked days
            fc = compare(base_rt, frt) if frt is not None else None
            f_acted = (fc["changed"] + fc["new_trades"] + fc["gone_trades"]) if fc else 0
            res["quality"]["final_acted"] = f_acted
            res["quality"]["final_thin"] = f_acted < need
            if f_acted < need:
                thin_final = (f"Quality: the best version found changes only {f_acted} trade{'' if f_acted == 1 else 's'} of the ranked days "
                              f"(at least {need} needed) — too few to tell an edge from luck; keeping your quant as it is is just as good")
    finally:
        market.keep(0)
    if rep is None:                                                # no adjustment number at all to search
        rep = {"summary": {"tested": done_before[0], "best": None, "robust": None}, "top": []}
    if mut is not None:
        rep["genmut"] = {**mut, "formulas": None, "formulas_used": [], "genes_used": [], "removed": []}
    if thin_final and rep.get("auto"):
        rep["auto"]["steps"].insert(0, {"step": "quality", "text": thin_final, "items": []})
    if thin and rep.get("auto"):                                    # (2026-12-22: the ready-made picks left out for acting on too few trades)
        rep["auto"]["steps"].insert(0, {"step": "quality", "text": f"Quality: a ready-made adjustment had to change at least {need} trades of the "
                                        f"ranked days ({ACT_SHARE * 100:.0f} % of {len(base_rt)}, at least {MIN_ACT}) — these did not and were left out",
                                        "items": thin[:6]})
    rep["adjres"] = res
    rep["summary"]["tested_all"] = done_before[0]
    rep["summary"]["adj_secs"] = round(time.monotonic() - t0, 1)
    rep["summary"].setdefault("auto_phases", {"total": round(time.monotonic() - t0, 1), "budget": B_all})
    return rep
