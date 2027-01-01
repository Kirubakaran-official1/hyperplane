"""The smart optimizer (round 55, owner 2026-11-27): "I have lots of unwanted indicators in my quant … a smart optimizer that does the regression
testing automatically … it asks for the count (1 lakh, 5 lakh … 1 crore) … no input from me … eliminate what is not good … add an indicator if
needed … never the premium or the strike … only the indicators, the stop loss, the trailing stop and a target … smart should be really smart".
Then: "remove a condition only if it does not give much value, else keep it" · "round numbers: 26, not 25.67; a multiplier in steps of .2 or
.5" · "additional indicators and a target only if really required — when the existing indicators cannot be optimized, don't simply add them".

One job, in steps, every decision made on the ranked days only (the first part) and checked on the unseen days:
  1 · remove: each entry / exit condition switched off in turn (the whole quant re-tested: ~5 ms, the Rust kernel); the one whose removal
      costs the least is dropped when the quant stays as good without it (every goal within TOL on the ranked days, the unseen days' profit
      within TOL_OOS, enough trades, no new recent fade); again until none qualifies. Indicators nothing reads any more are left out.
  2 · feel: every number the quant may change (indicator settings and candle intervals, the levels of its conditions, each leg's stop loss
      and trailing X / Y) tried alone over a coarse round-number range → how much each one moves the result.
  3 · tune: the most important numbers (≤ 8) together on the Rust sweep (every combination of round-number values, ~70 % of the budget),
      the next ones on the rest, then a finer grid around the best (the final ranking).
  4 · only if the tuned quant is still not better than the quant now in every way (or did not hold up on the unseen days): one filter from
      a short list (trend strength, Super Trend side, VWAP side, RSI band, CPR side) added to the entry when it really helps, then a target
      on the legs — each re-tuned in a last grid.
The strike / premium, expiry, lots, re-entries, adjustments and the day's settings never change.
"""
import copy
import re
import gc
import math
import multiprocessing as mp
import os
import time

import numpy as np

from . import lines as LN, metrics as M, optimise as O, volsrc
from .cores import shut as shut_cores
from .indicators import DAILY, TIMEFRAMES
from .sim import Cancelled, Paused, Run
from .strategy import Invalid, normalize

TOL = 0.03                 # a condition "gives little value" when, without it, every goal on the ranked days is within 3 % (or better)
TOL_OOS = 0.05             # … and the unseen days' profit within 5 %
GAIN_ADD = 0.03            # an added filter / target must lift the goals by 3 % on the ranked days and not lower the unseen days' profit
MAX_GRID_KNOBS = 8
FIXED_PARAMS = ("shift", "days")   # which candle a condition reads (this one, 1 back …; yesterday, 2 days back …): its meaning, not a value to tune
COARSE = 7                 # values a number tries alone (step 2)

PL = {"period": "period", "multiplier": "multiplier", "fast": "fast period", "slow": "slow period", "signal": "signal period", "deviation": "deviation",
      "shift": "candles back", "days": "days back", "di_length": "DI length", "adx_smoothing": "ADX smoothing", "length": "length", "atr_length": "ATR length",
      "amplitude": "amplitude", "conversion": "conversion period", "base": "base period", "span": "span B period", "displacement": "displacement",
      "k_period": "%K period", "k_smooth": "%K smoothing", "d_period": "%D period", "rsi_period": "RSI period", "stoch_period": "stochastic period",
      "narrow": "narrow up to %", "wide": "wide above %", "start": "start", "increment": "increment", "maximum": "maximum"}
OPS_TXT = {"above": "is above", "below": "is below", "crosses_above": "crosses above", "crosses_below": "crosses below", "at_or_above": "is at or above",
           "at_or_below": "is at or below", "equal": "is equal to", "is_true": "is true", "is_false": "is false"}


# ── names in the screen's words ──
def _nm(s, iid):
    x = next((i for i in s.get("indicators") or [] if i.get("id") == iid), None)
    return (x.get("name") or x["id"]) if x else str(iid)


def _opnd(s, o):
    if not o:
        return ""
    if "ind" in o:
        out = o.get("out") or "value"
        ago = f" {o['ago']} back" if o.get("ago") else ""
        return f"{_nm(s, o['ind'])}{'' if out == 'value' else ' ' + out}{ago}"
    if "num" in o:
        return f"{o['num']:g}" if isinstance(o["num"], float) else str(o["num"])
    if "clock" in o:
        return "time of day"
    if "time" in o:
        return str(o["time"])
    if "leg" in o:
        return f"leg {o['leg']} {str(o.get('field', '')).replace('_', ' ')}"
    if "math" in o:
        return "a formula"
    return ""


def term_text(s, t):
    return f"{_opnd(s, t.get('left'))} {OPS_TXT.get(t.get('op'), t.get('op'))}{'' if t.get('op') in ('is_true', 'is_false') else ' ' + _opnd(s, t.get('right'))}".strip()


# ── which indicators are still read ──
def _refs(o, out):
    if not isinstance(o, dict):
        return
    if "ind" in o:
        out.add(o["ind"])
    for x in (o.get("math") or [])[::2]:
        _refs(x, out)
    for t in (o.get("cond") or {}).get("terms", []):
        _refs(t.get("left"), out)
        _refs(t.get("right"), out)


# (2026-12-27, O3289: a search that had to run on Python only looked stuck — the page says so)
SLOW_TXT = " · on the slower engine: this quant uses a rule the fast one cannot run"


def used_ids(s):
    """the indicators the quant reads (directly or through Math / Previous value / Signal / a leg's strike)"""
    used = set()
    for c in s["cases"]:
        for cd in [c.get("entry"), c.get("exit")] + [a.get("when") for a in c.get("adjustments") or []]:
            for t in (cd or {}).get("terms", []):
                _refs(t.get("left"), used)
                _refs(t.get("right"), used)
        for g in c["legs"] + [x["leg"] for a in c.get("adjustments") or [] for x in a.get("actions") or [] if x.get("do") == "open"]:
            if (g.get("strike") or {}).get("by") == "ind":
                used.add(g["strike"]["ind"])
    by = {x["id"]: x for x in s.get("indicators") or []}
    todo = list(used)
    while todo:                                                   # what the read ones read
        x = by.get(todo.pop())
        if not x:
            continue
        more = set()
        for e in (x.get("expr") or []):
            _refs(e, more)
        _refs(x.get("left"), more)
        _refs(x.get("right"), more)
        if x.get("of"):
            more.add(x["of"])
        for t in (x.get("cond") or {}).get("terms", []):
            _refs(t.get("left"), more)
            _refs(t.get("right"), more)
        for m in more - used:
            used.add(m)
            todo.append(m)
    return used


def drop_unused(s):
    """the quant without the indicators nothing reads (owner: "lots of unwanted indicators in my quant") → (quant, names dropped)"""
    keep = used_ids(s)
    gone = [x for x in s.get("indicators") or [] if x["id"] not in keep]
    if not gone:
        return s, []
    s2 = copy.deepcopy(s)
    s2["indicators"] = [x for x in s2["indicators"] if x["id"] in keep]
    try:
        normalize(s2)
    except Invalid:
        return s, []
    return s2, [x.get("name") or x["id"] for x in gone]


# ── the numbers it may change, and their round-number values ──
def knobs_of(s, with_tp=False):
    """every number the smart optimizer may change: indicator settings and intervals (of indicators still read), the levels of the entry /
    exit conditions, each leg's stop loss and trailing X / Y (and its target when with_tp) — never a strike, premium, expiry or lots.
    Each: {path, also, label, kind (int · float · tf · level · pct), cur}"""
    out, used, multi = [], used_ids(s), len(s["cases"]) > 1
    for i, x in enumerate(s.get("indicators") or []):
        if x.get("type") in ("math", "prev", "signal") or x["id"] not in used:
            continue
        nm = x.get("name") or x["id"]
        for p, v in (x.get("params") or {}).items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or p in FIXED_PARAMS:
                continue
            out.append({"path": ["indicators", i, "params", p], "label": f"{nm} · {PL.get(p, p)}", "kind": "int" if p in O.INT_PARAMS else "float", "cur": v})
        if x.get("type") not in DAILY:
            out.append({"path": ["indicators", i, "tf"], "label": f"{nm} · candle interval", "kind": "tf", "cur": int(x.get("tf") or 1)})
    for ci, c in enumerate(s["cases"]):
        pre = f"{c.get('name') or f'Case {ci + 1}'} · " if multi else ""
        for side in ("entry", "exit"):
            for ti, t in enumerate((c.get(side) or {}).get("terms") or []):
                for lr in ("left", "right"):
                    o = t.get(lr) or {}
                    if isinstance(o.get("num"), (int, float)) and not isinstance(o.get("num"), bool):
                        a = "…" if lr == "left" else _opnd(s, t.get("left"))
                        b = "…" if lr == "right" else _opnd(s, t.get("right"))
                        out.append({"path": ["cases", ci, side, "terms", ti, lr, "num"], "kind": "level", "cur": o["num"],
                                    "label": f"{pre}{'Entry' if side == 'entry' else 'Exit'} level: {a} {OPS_TXT.get(t['op'], t['op'])} {b}"})
        for li, g in enumerate(c["legs"]):
            peer = next((k for k, y in enumerate(c["legs"]) if k != li and g.get("pair") and y.get("pair") == g.get("pair")), -1)
            if 0 <= peer < li:
                continue
            lp = f"{pre}Legs {li + 1} + {peer + 1}" if peer >= 0 else f"{pre}Leg {li + 1}"

            def add(sub, label, v, kind="pct"):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    k = {"path": ["cases", ci, "legs", li, *sub], "label": f"{lp} · {label}", "kind": kind, "cur": v}
                    if g.get("segment") == "option":              # the owner's live-trading rules (REAL_*): never a smaller stop / trail / target
                        k["floor"] = {("sl", "value"): REAL_SL, ("tp", "value"): REAL_TP, ("trail", "x"): REAL_X, ("trail", "y"): REAL_Y}[tuple(sub)]
                    else:                                         # a futures leg moves less: its own floors (no stop a tick away)
                        fl = {("sl", "value"): 5, ("trail", "x"): 5, ("trail", "y"): 2}.get(tuple(sub))
                        if fl:
                            k["floor"] = min(fl, v)
                    if peer >= 0:
                        k["also"] = [["cases", ci, "legs", peer, *sub]]
                    out.append(k)
            if g.get("sl") and (g["sl"].get("unit") or "pct") == "pct":   # (a fixed ₹ / points stop is never tuned — REAL rules)
                add(["sl", "value"], f"stop loss ({ {'pct': '%', 'pts': 'points', 'rs': '₹'}.get(g['sl'].get('unit'), '%') })", g["sl"].get("value"))
            if g.get("trail"):
                add(["trail", "x"], "trailing: every X % move", g["trail"].get("x"))
                add(["trail", "y"], "trailing: stop moves Y %", g["trail"].get("y"))
            if g.get("tp") and (g["tp"].get("unit") or "pct") == "pct":   # the quant's own % target is tuned; a new one only in step 4
                add(["tp", "value"], f"take profit ({ {'pct': '%', 'pts': 'points', 'rs': '₹'}.get(g['tp'].get('unit'), '%') })", g["tp"].get("value"))
        tg = c.get("targets") or {}                              # the whole trade's stop loss / target (a straddle, strangle, iron condor …)
        for kk in ("sl", "tp"):
            t_ = tg.get(kk) or {}
            if isinstance(t_.get("value"), (int, float)) and not isinstance(t_.get("value"), bool) and (t_.get("unit") or "pct") == "pct":
                out.append({"path": ["cases", ci, "targets", kk, "value"], "kind": "pct", "cur": t_["value"], "floor": REAL_SL if kk == "sl" else REAL_TP,
                            "label": f"{pre}Trade {'stop loss' if kk == 'sl' else 'take profit'} (%)"})
    # (the day's ₹ stop loss / target and any ₹ / points stop are never tuned: a fixed amount found on the past does not hold live — REAL rules)
    return out


# the owner's live-trading rules for every automatic search — the smart optimizer, the genetic mutation and the LENS Agent (owner
# 2026-12-13: "a stop loss under 10 % gives attractive results but won't work in real life … TSL 20 / 10 or 20 / 8 works, trailing X is
# more important than Y … a specific number like 1000 does not work — remove it for any optimization, mutation or research … a strong
# condition for the SL and TP"): an option leg's new values never go below these (the quant's own value stays a choice), ₹ / points amounts
# are never tuned or added, a trailing stop moves at most REAL_RATIO of the move it follows. Numbers chosen by Claude — the owner may tune.
REAL_SL = 10                     # stop loss ≥ 10 % (a leg's, and a whole trade's in %)
REAL_TP = 10                     # take profit ≥ 10 %
REAL_X = 15                      # trailing: every X % move, X ≥ 15
REAL_Y = 5                       # … the stop moves Y %, Y ≥ 5
REAL_RATIO = 0.6                 # … and Y ≤ 0.6 X (20 / 10, 20 / 8, 40 / 24 pass; 20 / 15 does not)


def _r(x):
    return round(float(x), 4)


def _nice(x, unit):
    """the smallest round step ≥ x: unit × 1, 2, 5, 10, 20, 50 …"""
    m = unit
    while True:
        for f in (1, 2, 5):
            if f * m >= x - 1e-9:
                return _r(f * m)
        m *= 10


def unit_of(kind, v):
    if kind in ("int", "tf", "pct"):
        return 1
    if kind == "float":                                          # a multiplier / deviation: steps of 0.5, or 0.2 under 2 (owner 2026-11-27)
        return 0.5 if abs(v) >= 2 else 0.2
    a = abs(v)                                                    # a level: whole numbers from 2 up
    return 1 if a >= 2 else 0.1


def span_of(kind, v):
    a = abs(float(v))
    if kind == "int":
        return max(3.0, 0.5 * a)
    if kind == "float":
        return max(1.0, 0.5 * a)
    if kind == "pct":
        return max(4.0, 0.5 * a)
    return max(5.0, 0.3 * a) if a >= 10 else max(1.0, 0.5 * a)  # level


def values_of(k, n, center=None, step=None, scale=1.0):
    """n round-number values around the number (its current value always in): integers stay ≥ 1, percentages ≥ 1, multipliers > 0"""
    v = k["cur"] if center is None else center
    if k["kind"] == "tf":
        tfs = list(TIMEFRAMES)
        i = min(range(len(tfs)), key=lambda j: abs(tfs[j] - v))
        lo = max(0, min(i - (n - 1) // 2, len(tfs) - n))
        return sorted(set(tfs[lo:lo + n]) | {int(k["cur"])})
    u = unit_of(k["kind"], k["cur"])
    st = step or _nice(2 * span_of(k["kind"], v) * scale / max(1, n - 1), u)
    base = round(v / st) * st
    m = (n - 1) // 2
    floor = k.get("floor", {"int": 1, "pct": 1, "float": u}.get(k["kind"]))
    vals = {_r(base + j * st) for j in range(-m - 2, m + 3)}
    if floor is not None:
        vals = {x for x in vals if x >= floor - 1e-9}
    must = [_r(k["cur"])] + ([_r(center)] if center is not None else [])          # the quant's own value (and the best one alone) always in
    rest = [x for x in sorted(vals, key=lambda x: (abs(x - v), x)) if x not in must]
    out = sorted(set(must) | set(rest[:max(0, n - len(set(must)))]))
    return [int(x) if k["kind"] in ("int",) or (float(x).is_integer() and isinstance(k["cur"], int)) else x for x in out]


# ── the short list of filters (step 4) ──
def direction(s):
    """the quant's side: 1 gains when the index rises (buys CE / sells PE), -1 when it falls, 0 both sides (a straddle, strangle, iron
    condor — options on both CE and PE) or a future (owner 2026-11-27: "don't only focus on long and short: bi-directional too")"""
    ds = set()
    for c in s["cases"]:
        for g in c["legs"]:
            if g.get("segment") != "option":
                ds.add(1 if g.get("action") == "buy" else -1)
            else:
                ds.add((1 if g.get("cp") == "CE" else -1) * (1 if g.get("action") == "buy" else -1))
    return ds.pop() if len(ds) == 1 else 0


def _filters(s, src=None):
    """[(name, indicators to add, terms)] — each read on the quant's own source (spot / futures) at a 1-minute candle; a one-sided quant
    gets trend filters in its own direction, a two-sided one (straddle, strangle, iron condor) range-market filters"""
    src = src or LN.own(s)
    ids = {x["id"] for x in s.get("indicators") or []}

    def iid(b):
        n, k = b, 2
        while n in ids:
            n, k = f"{b}{k}", k + 1
        ids.add(n)
        return n
    px, adx, st, vw, rsi, cpr = iid("a_px"), iid("a_adx"), iid("a_st"), iid("a_vwap"), iid("a_rsi"), iid("a_cpr")
    P = {"id": px, "name": "Price (1 min)", "type": "candle", "tf": 1, "source": src, "params": {"shift": 0}}
    close = {"ind": px, "out": "close"}
    out, d = [], direction(s)
    ADX = {"id": adx, "name": "ADX 14", "type": "adx", "tf": 1, "source": src, "params": {"di_length": 14, "adx_smoothing": 14}}
    RSI = {"id": rsi, "name": "RSI 14", "type": "rsi", "tf": 1, "source": src, "params": {"period": 14}}
    CPR = {"id": cpr, "name": "CPR (day)", "type": "cpr", "tf": 1, "source": src, "params": {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5}}
    if d == 0:                                                     # two-sided: a quiet, range-bound market
        for lv in (15, 20, 25, 30):
            out.append((f"Trend strength (ADX 14) is below {lv} — a quiet market", [ADX], [{"left": {"ind": adx, "out": "adx"}, "op": "below", "right": {"num": lv}}]))
        for a, b in ((40, 60), (35, 65), (45, 55)):
            out.append((f"RSI 14 is between {a} and {b} — no strong side", [RSI], [{"left": {"ind": rsi, "out": "value"}, "op": "above", "right": {"num": a}},
                                                                             {"left": {"ind": rsi, "out": "value"}, "op": "below", "right": {"num": b}}]))
        for w in ("wide", "narrow"):
            out.append((f"Today's CPR is {w}", [CPR], [{"left": {"ind": cpr, "out": w}, "op": "is_true"}]))
        out.append(("Price is inside the CPR", [P, CPR], [{"left": close, "op": "above", "right": {"ind": cpr, "out": "bc"}},
                                                          {"left": close, "op": "below", "right": {"ind": cpr, "out": "tc"}}]))
        return out
    for lv in (15, 20, 25, 30):
        out.append((f"Trend strength (ADX 14) is above {lv}", [ADX], [{"left": {"ind": adx, "out": "adx"}, "op": "above", "right": {"num": lv}}]))
    for op, w in ((("above", "above"),) if d > 0 else (("below", "below"),)):
        out.append((f"Price is {w} the Super Trend (10, 3)", [P, {"id": st, "name": "Super Trend 10 3", "type": "supertrend", "tf": 1, "source": src,
                                                                  "params": {"period": 10, "multiplier": 3}}],
                    [{"left": close, "op": op, "right": {"ind": st, "out": "value"}}]))
        vs = volsrc.line_source(s.get("index"), src)               # (an index has no volume: the VWAP and its price on the future, 2026-12-31)
        PV = P if vs == src else {**P, "id": iid("a_pxf"), "name": "Future price (1 min)", "source": vs}
        out.append((f"Price is {w} the VWAP", [PV, {"id": vw, "name": "VWAP", "type": "vwap", "tf": 1, "source": vs, "params": {"price": "typical"}}],
                    [{"left": {"ind": PV["id"], "out": "close"}, "op": op, "right": {"ind": vw, "out": "value"}}]))
        out.append((f"Price is {w} the CPR", [P, CPR], [{"left": close, "op": op, "right": {"ind": cpr, "out": "tc" if op == "above" else "bc"}}]))
    for lv in ((40, 50, 60) if d > 0 else (60, 50, 40)):
        op = "above" if d > 0 else "below"
        out.append((f"RSI 14 is {op} {lv}", [RSI], [{"left": {"ind": rsi, "out": "value"}, "op": op, "right": {"num": lv}}]))
    return out


def _exits(s, src=None):
    """[(name, indicators to add, terms)] — exits in the trade's own direction (an exit when momentum or the trend turns against it); a
    two-sided quant (straddle, strangle, iron condor) exits when a trend starts. Each is added to Exit when with OR (exit when any is true)."""
    src = src or LN.own(s)
    ids = {x["id"] for x in s.get("indicators") or []}

    def iid(b):
        n, k = b, 2
        while n in ids:
            n, k = f"{b}{k}", k + 1
        ids.add(n)
        return n
    px, rsi, st2, st3, mac, adx = iid("x_px"), iid("x_rsi"), iid("x_st2"), iid("x_st3"), iid("x_macd"), iid("x_adx")
    P = {"id": px, "name": "Price (1 min)", "type": "candle", "tf": 1, "source": src, "params": {"shift": 0}}
    RSI = {"id": rsi, "name": "RSI 14 (exit)", "type": "rsi", "tf": 1, "source": src, "params": {"period": 14}}
    ST = lambda i, m: {"id": i, "name": f"Super Trend 10 {m} (exit)", "type": "supertrend", "tf": 1, "source": src, "params": {"period": 10, "multiplier": m}}   # noqa: E731
    MACD = {"id": mac, "name": "MACD (exit)", "type": "macd", "tf": 1, "source": src, "params": {"fast": 12, "slow": 26, "signal": 9}}
    close, d, out = {"ind": px, "out": "close"}, direction(s), []
    if d == 0:
        ADX = {"id": adx, "name": "ADX 14 (exit)", "type": "adx", "tf": 1, "source": src, "params": {"di_length": 14, "adx_smoothing": 14}}
        for lv in (25, 30, 35):
            out.append((f"Exit when a trend starts: ADX 14 crosses above {lv}", [ADX], [{"left": {"ind": adx, "out": "adx"}, "op": "crosses_above", "right": {"num": lv}}]))
        for a, b in ((70, 30), (75, 25)):
            out.append((f"Exit when RSI 14 goes above {a} or below {b}", [RSI], [{"left": {"ind": rsi, "out": "value"}, "op": "above", "right": {"num": a}},
                                                                                {"left": {"ind": rsi, "out": "value"}, "op": "below", "right": {"num": b}}]))
        return out
    dn, up = ("crosses_below", "below") if d > 0 else ("crosses_above", "above")
    word = "below" if d > 0 else "above"
    for lv in ((60, 50, 40) if d > 0 else (40, 50, 60)):
        out.append((f"Exit when RSI 14 crosses {word} {lv}", [RSI], [{"left": {"ind": rsi, "out": "value"}, "op": dn, "right": {"num": lv}}]))
    for i, m in ((st2, 2), (st3, 3)):
        out.append((f"Exit when the price closes {word} the Super Trend (10, {m})", [P, ST(i, m)], [{"left": close, "op": up, "right": {"ind": i, "out": "value"}}]))
    out.append((f"Exit when the MACD histogram crosses {word} 0", [MACD], [{"left": {"ind": mac, "out": "histogram"}, "op": dn, "right": {"num": 0}}]))
    return out


# ── a thin quant built up (owner 2026-11-27: "sometimes I give only 2 – 3 indicators — the smart optimizer should understand I am building a
# CE or PE strategy, a straddle or a strangle, and help me add more indicators with the proper setup") ──
KIND_TXT = {"ce_buy": "a CE buy — it gains when the index rises", "pe_buy": "a PE buy — it gains when the index falls",
            "ce_sell": "a CE sell — it gains when the index stays below or falls", "pe_sell": "a PE sell — it gains when the index stays above or rises",
            "straddle_sell": "a short straddle — it gains when the index stays in a range", "strangle_sell": "a short strangle — it gains when the index stays in a range",
            "iron_condor": "an iron condor — it gains when the index stays in a range", "straddle_buy": "a long straddle — it gains from a big move either way",
            "strangle_buy": "a long strangle — it gains from a big move either way", "fut_long": "a futures buy — it gains when the index rises",
            "fut_short": "a futures sell — it gains when the index falls", "mixed": "a mix of legs"}
THIN = 4                        # a quant whose conditions read at most this many indicators (a price candle counts) is built up first
MAX_BUILD = 3                   # at most this many setups added (each its own family: one trend check, one momentum check …)


def kind_of(s):
    """what the quant trades, from its legs (the first case's): CE / PE buy or sell, a straddle (both at the money) or a strangle, an iron
    condor (sold CE + PE with bought wings), futures"""
    legs = [g for g in s["cases"][0]["legs"]]
    opts = [g for g in legs if g.get("segment") == "option"]
    if not opts:
        acts = {g.get("action") for g in legs}
        return "fut_long" if acts == {"buy"} else "fut_short" if acts == {"sell"} else "mixed"
    cps, acts = {g.get("cp") for g in opts}, {g.get("action") for g in opts}
    if len(cps) == 1 and len(acts) == 1:
        return f"{next(iter(cps)).lower()}_{next(iter(acts))}"
    if cps == {"CE", "PE"}:
        if len(acts) == 1:
            atm = all((g.get("strike") or {}).get("by") == "atm" for g in opts)
            return f"{'straddle' if atm else 'strangle'}_{next(iter(acts))}"
        if len(opts) >= 4 and sum(g.get("action") == "sell" for g in opts) == sum(g.get("action") == "buy" for g in opts):
            return "iron_condor"
    return "mixed"


def _setups(s, kind, src=None):
    """[(family, name, indicators to add, entry terms)] — common, well-known confirmations for this kind of quant, read on the quant's own
    source (spot / futures). One-sided quants get trend / momentum checks in their own direction (buys: stronger momentum and breakouts;
    sells: steadier ones); two-sided sells get quiet-market checks, two-sided buys trend-day checks. Each is tried and kept only when it
    helps (Smart._build)."""
    src = src or LN.own(s)
    ids = {x["id"] for x in s.get("indicators") or []}

    def iid(b):
        n, k = b, 2
        while n in ids:
            n, k = f"{b}{k}", k + 1
        ids.add(n)
        return n

    def ind(b, name, typ, tf, params):
        return {"id": iid(b), "name": name, "type": typ, "tf": tf, "source": src, "params": params}

    P1, P5 = ind("b_px1", "Price (1 min)", "candle", 1, {"shift": 0}), ind("b_px5", "Price (5 min)", "candle", 5, {"shift": 0})
    P3 = ind("b_px3", "Price (3 min)", "candle", 3, {"shift": 0})
    c1, c3, c5 = ({"ind": P["id"], "out": "close"} for P in (P1, P3, P5))
    ST5 = ind("b_st5", "Super Trend 10 3 (5 min)", "supertrend", 5, {"period": 10, "multiplier": 3})
    ST3 = ind("b_st3", "Super Trend 10 2 (3 min)", "supertrend", 3, {"period": 10, "multiplier": 2})
    E9, E21 = ind("b_e9", "EMA 9 (5 min)", "ema", 5, {"period": 9}), ind("b_e21", "EMA 21 (5 min)", "ema", 5, {"period": 21})
    E50 = ind("b_e50", "EMA 50 (5 min)", "ema", 5, {"period": 50})
    VW = ind("b_vwap", "VWAP", "vwap", 1, {"price": "typical"})
    PV, vs = P1, volsrc.line_source(s.get("index"), src)
    if vs != src:                                                         # (an index has no volume: the VWAP and its price on the future, 2026-12-31)
        VW["source"], PV = vs, {**ind("b_pxf", "Future price (1 min)", "candle", 1, {"shift": 0}), "source": vs}
    ADX = ind("b_adx", "ADX 14 (5 min)", "adx", 5, {"di_length": 14, "adx_smoothing": 14})
    RSI = ind("b_rsi", "RSI 14 (5 min)", "rsi", 5, {"period": 14})
    MACD = ind("b_macd", "MACD 12 26 9 (5 min)", "macd", 5, {"fast": 12, "slow": 26, "signal": 9})
    BB = ind("b_bb", "Bollinger 20 2 (5 min)", "bollinger", 5, {"period": 20, "deviation": 2})
    YD = ind("b_yday", "Yesterday's candle", "yesterday", 1, {"days": 1})
    CPR = ind("b_cpr", "CPR (day)", "cpr", 1, {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5})
    o = lambda x, out: {"ind": x["id"], "out": out}                       # noqa: E731
    T = lambda l_, op, r_: {"left": l_, "op": op, "right": r_}            # noqa: E731
    num = lambda v: {"num": v}                                            # noqa: E731
    clock = lambda op, t: {"left": {"clock": "now"}, "op": op, "right": {"time": t}}   # noqa: E731
    out = [("time", "Only from 09:30 — the opening minutes settle first", [], [clock("above", "09:30")])]
    if kind in ("straddle_sell", "strangle_sell", "iron_condor"):
        for lv in (20, 25):
            out.append(("adx", f"A quiet market: ADX 14 (5 min) below {lv}", [ADX], [T(o(ADX, "adx"), "below", num(lv))]))
        out.append(("rsi", "No strong side: RSI 14 (5 min) between 40 and 60", [RSI], [T(o(RSI, "value"), "above", num(40)), T(o(RSI, "value"), "below", num(60))]))
        out.append(("bb", "Price inside the Bollinger bands (20, 2, 5 min)", [P5, BB], [T(c5, "below", o(BB, "upper")), T(c5, "above", o(BB, "lower"))]))
        out.append(("yday", "Price inside yesterday's range", [P1, YD], [T(c1, "below", o(YD, "high")), T(c1, "above", o(YD, "low"))]))
        out.append(("cpr", "Today's CPR is wide — a range day", [CPR], [T(o(CPR, "wide"), "is_true", None)]))
        out.append(("late", "Not after 14:00", [], [clock("below", "14:00")]))
        out.append(("time", "Only from 09:45", [], [clock("above", "09:45")]))
        return [(f, n, i, [{k: v for k, v in t.items() if v is not None} for t in ts]) for f, n, i, ts in out]
    if kind in ("straddle_buy", "strangle_buy"):
        out.append(("cpr", "Today's CPR is narrow — a trend day", [CPR], [T(o(CPR, "narrow"), "is_true", None)]))
        for lv in (20, 25):
            out.append(("adx", f"A trend is starting: ADX 14 (5 min) above {lv}", [ADX], [T(o(ADX, "adx"), "above", num(lv))]))
        out.append(("late", "Not after 14:30 — time decay is fastest late in the day", [], [clock("below", "14:30")]))
        return [(f, n, i, [{k: v for k, v in t.items() if v is not None} for t in ts]) for f, n, i, ts in out]
    d = direction(s)
    if d == 0:
        return []
    buy = kind in ("ce_buy", "pe_buy", "fut_long", "fut_short")
    up, w = ("above", "above") if d > 0 else ("below", "below")
    dn = "below" if d > 0 else "above"
    out += [("trend", f"Price {w} the Super Trend (10, 3) on 5-minute candles", [P5, ST5], [T(c5, up, o(ST5, "value"))]),
            ("trend", f"Price {w} the Super Trend (10, 2) on 3-minute candles", [P3, ST3], [T(c3, up, o(ST3, "value"))]),
            ("ema", f"EMA 9 {w} EMA 21 (5 min) — the short trend agrees", [E9, E21], [T(o(E9, "value"), up, o(E21, "value"))]),
            ("ema", f"Price {w} EMA 50 (5 min) — the bigger trend agrees", [P5, E50], [T(c5, up, o(E50, "value"))]),
            ("vwap", f"Price {w} the VWAP", [PV, VW], [T(o(PV, "close"), up, o(VW, "value"))]),
            ("macd", f"MACD line {w} its signal line (5 min)", [MACD], [T(o(MACD, "macd"), up, o(MACD, "signal"))]),
            ("cpr", f"Price {w} today's CPR", [P1, CPR], [T(c1, up, o(CPR, "tc" if d > 0 else "bc"))])]
    di, dj = ("plus_di", "minus_di") if d > 0 else ("minus_di", "plus_di")
    if buy:                                                        # a buyer needs a move: momentum and breakouts
        for lv in (20, 25):
            out.append(("adx", f"A real trend: ADX 14 (5 min) above {lv} and the {'+DI above −DI' if d > 0 else '−DI above +DI'}", [ADX],
                        [T(o(ADX, "adx"), "above", num(lv)), T(o(ADX, di), "above", o(ADX, dj))]))
        for lv in ((55, 60) if d > 0 else (45, 40)):
            out.append(("rsi", f"Momentum: RSI 14 (5 min) {up} {lv}", [RSI], [T(o(RSI, "value"), up, num(lv))]))
        out.append(("bb", f"A breakout: price {w} the upper Bollinger band (20, 2, 5 min)" if d > 0 else "A breakdown: price below the lower Bollinger band (20, 2, 5 min)",
                    [P5, BB], [T(c5, up, o(BB, "upper" if d > 0 else "lower"))]))
        out.append(("yday", f"Price {w} yesterday's {'high' if d > 0 else 'low'}", [P1, YD], [T(c1, up, o(YD, "high" if d > 0 else "low"))]))
        out.append(("late", "Not after 14:30 — time decay is fastest late in the day", [], [clock("below", "14:30")]))
    else:                                                          # a seller wants the price to stay on its side: steadier checks
        out.append(("rsi", f"RSI 14 (5 min) {up} 50", [RSI], [T(o(RSI, "value"), up, num(50))]))
        out.append(("rsi", f"Not stretched: RSI 14 (5 min) {dn} {70 if d > 0 else 30}", [RSI], [T(o(RSI, "value"), dn, num(70 if d > 0 else 30))]))
        out.append(("bb", f"Price {w} the middle Bollinger band (20, 2, 5 min)", [P5, BB], [T(c5, up, o(BB, "middle"))]))
        out.append(("yday", f"Price {w} yesterday's close", [P1, YD], [T(c1, up, o(YD, "close"))]))
    return out


# ── a second script (owner 2026-12-16: "use NIFTY as another script to strengthen the existing quant — only a few conditions, not entirely") ──
def sec_terms(s, ids):
    """how many Entry / Exit conditions read any of these indicator ids (directly or through a Math / Previous value / Signal item)"""
    if not ids:
        return 0
    by = {x["id"]: x for x in s.get("indicators") or []}

    def reads(o, seen):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("ind", "of") and isinstance(v, str) and v not in seen:
                    if v in ids:
                        return True
                    seen.add(v)
                    if v in by and reads(by[v], seen):
                        return True
                elif isinstance(v, (dict, list)) and reads(v, seen):
                    return True
        elif isinstance(o, list):
            return any(reads(v, seen) for v in o)
        return False
    return sum(1 for c in s["cases"] for side in ("entry", "exit") for t in (c.get(side) or {}).get("terms") or [] if reads(t, set()))


def _all_terms(s):
    for c in s["cases"]:
        for side in ("entry", "exit"):
            yield from ((c.get(side) or {}).get("terms") or [])
        for a in c.get("adjustments") or []:
            yield from ((a.get("when") or {}).get("terms") or [])


def n_conds(s):
    """every condition of s: Entry, Exit and the adjustments' when-conditions"""
    return sum(1 for _ in _all_terms(s))


def sec_count(s, script):
    """how many conditions of s (Entry, Exit, adjustments) read the script — its own ones or ones a search added"""
    ids = {x["id"] for x in s.get("indicators") or [] if x.get("script") == script}
    if not ids:
        return 0
    inds = s.get("indicators") or []
    return sum(1 for t in _all_terms(s) if sec_terms({"cases": [{"entry": {"terms": [t]}}], "indicators": inds}, ids))


def sec_ok(s, sec):
    """the share rule (owner 2026-12-16: "a slider 0 to 40 % to use the index in the entry, exit and adjustments"): the conditions a search
    ADDED on the second script — all that read it, less the person's own (`own`, counted when the research was asked for) — are at most pct %
    of all the quant's conditions. Whole numbers on both sides (exact in Python and Rust). Steps in a row (the LENS Agent, the finder) are
    judged on the whole quant, so they never add up past it"""
    return (sec_count(s, sec["script"]) - int(sec.get("own") or 0)) * 100 <= int(sec.get("pct", 20)) * n_conds(s)


def second_report(sec, s, orig=None):
    """what the result page shows about the second script: the job's choice + every condition of the final quant that reads it (Entry,
    Exit, the adjustments), in words, each marked own (the person's quant had it — `orig`) or added by the research"""
    out = {k: sec.get(k) for k in ("script", "name", "kind", "sources", "pct", "own", "from", "to", "was", "cut", "why", "span", "days")}
    if not s:
        return {**out, "conds": [], "n": 0, "added": 0, "n_all": 0}
    ids = {x["id"] for x in s.get("indicators") or [] if x.get("script") == sec["script"]}
    # own = it reads only the quant's own indicators on the script (a tuned level or a flipped side is still yours); added = it reads one the
    # research brought (the same rule the limit counts: the genes' / the checks' own new indicators)
    new = ids - {x["id"] for x in (orig or {}).get("indicators") or []} if orig else ids
    conds = []
    for ci, c in enumerate(s["cases"]):
        for side in ("entry", "exit"):
            for t in (c.get(side) or {}).get("terms") or []:
                if sec_terms({"cases": [{"entry": {"terms": [t]}}], "indicators": s.get("indicators") or []}, ids):
                    conds.append({"where": "Entry" if side == "entry" else "Exit", "text": term_text(s, t),
                                  "own": not sec_terms({"cases": [{"entry": {"terms": [t]}}], "indicators": s.get("indicators") or []}, new)})
        for a in c.get("adjustments") or []:
            for t in ((a.get("when") or {}).get("terms") or []):
                if sec_terms({"cases": [{"entry": {"terms": [t]}}], "indicators": s.get("indicators") or []}, ids):
                    conds.append({"where": f"Adjustment · {a.get('name') or ''}".rstrip(" ·"), "text": term_text(s, t),
                                  "own": not sec_terms({"cases": [{"entry": {"terms": [t]}}], "indicators": s.get("indicators") or []}, new)})
    for x in conds:                                                # (a yes / no output read at 0.5, in words)
        x["text"] = re.sub(r" (wide|narrow) is above 0\.5$", "", x["text"])
        x["text"] = re.sub(r" (wide|narrow) is below 0\.5$", " — no", x["text"])
    n_all = n_conds(s)
    added = sum(1 for x in conds if not x["own"])
    return {**out, "conds": conds, "n": sum(1 for x in conds if x["where"] in ("Entry", "Exit")), "added": added, "n_all": n_all,
            "share": round(100 * added / n_all, 1) if n_all else 0.0}


def second_setups(s, sec, ses_open="09:15"):
    """[(family, name, side, indicators to add, terms)] — well-known checks on the second script, on every ticked price line (spot /
    futures), in the quant's own direction: is the parent with the trade (its trend, its day, its momentum)? An Entry check is added with AND,
    an Exit with OR. A two-sided quant (straddle, strangle) gets the parent's quiet / trend-day checks. Each is tried and kept only when it helps."""
    ids = {x["id"] for x in s.get("indicators") or []}
    out = []
    for src in sec.get("sources") or ["spot"]:
        out += [(f"{src}:{f}", n, side, i, t) for f, n, side, i, t in _setups_on(s, sec["script"], src, ses_open, ids)]
    return out


def _setups_on(s, sc, src, ses_open, ids):
    lab = sc if src == "spot" else f"{sc} futures"
    pos = f"{lab}'" if lab.endswith("s") else f"{lab}'s"

    def iid(b):
        n, k = b, 2
        while n in ids:
            n, k = f"{b}{k}", k + 1
        ids.add(n)
        return n

    def ind(b, name, typ, tf, params):
        return {"id": iid(f"s2{'f' if src == 'fut' else ''}_{b}"), "name": f"{lab} · {name}", "type": typ, "tf": tf, "source": src, "script": sc, "params": params}
    o = lambda x, out: {"ind": x["id"], "out": out}                       # noqa: E731
    T = lambda l_, op, r_: {"left": l_, "op": op, "right": r_}            # noqa: E731
    num = lambda v: {"num": v}                                            # noqa: E731
    P1, P3, P5 = ind("px1", "Price (1 min)", "candle", 1, {"shift": 0}), ind("px3", "Price (3 min)", "candle", 3, {"shift": 0}), ind("px5", "Price (5 min)", "candle", 5, {"shift": 0})
    c1, c3, c5 = o(P1, "close"), o(P3, "close"), o(P5, "close")
    ST5 = ind("st5", "Super Trend 10 3 (5 min)", "supertrend", 5, {"period": 10, "multiplier": 3})
    ST3 = ind("st3", "Super Trend 10 2 (3 min)", "supertrend", 3, {"period": 10, "multiplier": 2})
    E9, E21 = ind("e9", "EMA 9 (5 min)", "ema", 5, {"period": 9}), ind("e21", "EMA 21 (5 min)", "ema", 5, {"period": 21})
    E50 = ind("e50", "EMA 50 (5 min)", "ema", 5, {"period": 50})
    RSI = ind("rsi", "RSI 14 (5 min)", "rsi", 5, {"period": 14})
    ADX = ind("adx", "ADX 14 (5 min)", "adx", 5, {"di_length": 14, "adx_smoothing": 14})
    YD = ind("yday", "Yesterday's candle", "yesterday", 1, {"days": 1})
    h, m = (int(x) for x in ses_open.split(":"))
    OP = ind("open", "Today's first candle", "candle_at", 1, {"start": ses_open, "end": f"{h + (m + 1) // 60:02d}:{(m + 1) % 60:02d}"})
    CPR = ind("cpr", "CPR (day)", "cpr", 1, {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5})
    VW = ind("vwap", "VWAP", "vwap", 1, {"price": "typical"})
    d, kind = direction(s), kind_of(s)
    out = []
    if d == 0:
        if kind in ("straddle_sell", "strangle_sell", "iron_condor"):
            for lv in (20, 25):
                out.append(("adx", f"{lab} is quiet: its ADX 14 (5 min) below {lv}", "entry", [ADX], [T(o(ADX, "adx"), "below", num(lv))]))
            out.append(("cpr", f"{pos} CPR is wide today — a range day", "entry", [CPR], [T(o(CPR, "wide"), "is_true", None)]))
            out.append(("yday", f"{lab} inside yesterday's range", "entry", [P1, YD], [T(c1, "below", o(YD, "high")), T(c1, "above", o(YD, "low"))]))
            out.append(("x_adx", f"Exit when {lab} starts a trend: its ADX 14 (5 min) above 30", "exit", [ADX], [T(o(ADX, "adx"), "above", num(30))]))
        else:
            for lv in (20, 25):
                out.append(("adx", f"{lab} is trending: its ADX 14 (5 min) above {lv}", "entry", [ADX], [T(o(ADX, "adx"), "above", num(lv))]))
            out.append(("cpr", f"{pos} CPR is narrow today — a trend day", "entry", [CPR], [T(o(CPR, "narrow"), "is_true", None)]))
    else:
        up, w = ("above", "above") if d > 0 else ("below", "below")
        dn = "below" if d > 0 else "above"
        out += [("trend", f"{lab} {w} its Super Trend (10, 3) on 5-minute candles", "entry", [P5, ST5], [T(c5, up, o(ST5, "value"))]),
                ("trend", f"{lab} {w} its Super Trend (10, 2) on 3-minute candles", "entry", [P3, ST3], [T(c3, up, o(ST3, "value"))]),
                ("ema", f"{pos} EMA 9 {w} its EMA 21 (5 min) — its short trend agrees", "entry", [E9, E21], [T(o(E9, "value"), up, o(E21, "value"))]),
                ("ema", f"{lab} {w} its EMA 50 (5 min) — its bigger trend agrees", "entry", [P5, E50], [T(c5, up, o(E50, "value"))]),
                ("day", f"{lab} {w} yesterday's close — it is {'up' if d > 0 else 'down'} on the day", "entry", [P1, YD], [T(c1, up, o(YD, "close"))]),
                ("open", f"{lab} {w} today's open", "entry", [P1, OP], [T(c1, up, o(OP, "open"))]),
                ("cpr", f"{lab} {w} its CPR", "entry", [P1, CPR], [T(c1, up, o(CPR, "tc" if d > 0 else "bc"))])]
        for lv in ((50, 55) if d > 0 else (50, 45)):
            out.append(("rsi", f"{pos} momentum: its RSI 14 (5 min) {up} {lv}", "entry", [RSI], [T(o(RSI, "value"), up, num(lv))]))
        if kind in ("ce_buy", "pe_buy", "fut_long", "fut_short"):
            out.append(("adx", f"{lab} is trending: its ADX 14 (5 min) above 20", "entry", [ADX], [T(o(ADX, "adx"), "above", num(20))]))
        if src == "fut":                                              # (the futures have volume; an index's spot has none)
            out.append(("vwap", f"{lab} {w} its VWAP", "entry", [P1, VW], [T(c1, up, o(VW, "value"))]))
        out += [("x_trend", f"Exit when {lab} closes {dn} its Super Trend (10, 3, 5 min)", "exit", [P5, ST5], [T(c5, dn, o(ST5, "value"))]),
                ("x_rsi", f"Exit when {pos} RSI 14 (5 min) goes {dn} {40 if d > 0 else 60}", "exit", [RSI], [T(o(RSI, "value"), dn, num(40 if d > 0 else 60))]),
                ("x_day", f"Exit when {lab} goes {dn} yesterday's close", "exit", [P1, YD], [T(c1, dn, o(YD, "close"))])]
    return [(f, n, side, i, [{k: v for k, v in t.items() if v is not None} for t in ts]) for f, n, side, i, ts in out]


def with_exit(s, inds, terms):
    """the exit added to every case's Exit when with OR (exit when any is true)"""
    s2 = copy.deepcopy(s)
    have = {x["id"] for x in s2["indicators"]}
    s2["indicators"] += [copy.deepcopy(x) for x in inds if x["id"] not in have]
    for c in s2["cases"]:
        ex = c.get("exit") or {"terms": [], "joins": []}
        for t in terms:
            if ex["terms"]:
                ex["joins"] = list(ex.get("joins") or []) + ["OR"]
            ex["terms"] = list(ex["terms"]) + [copy.deepcopy(t)]
        c["exit"] = ex
    return s2


def side_reads(s):
    """which indicators each side reads (directly or through Math / Previous value / Signal): {"entry": ids, "exit": ids, "other": ids} —
    other = the adjustments and the legs' strikes"""
    by = {x["id"]: x for x in s.get("indicators") or []}

    def close(ids):
        todo, out = list(ids), set(ids)
        while todo:
            x = by.get(todo.pop())
            if not x:
                continue
            more = set()
            for e in (x.get("expr") or []):
                _refs(e, more)
            _refs(x.get("left"), more)
            _refs(x.get("right"), more)
            if x.get("of"):
                more.add(x["of"])
            for t in (x.get("cond") or {}).get("terms", []):
                _refs(t.get("left"), more)
                _refs(t.get("right"), more)
            for m in more - out:
                out.add(m)
                todo.append(m)
        return out
    out = {"entry": set(), "exit": set(), "other": set()}
    for c in s["cases"]:
        for side in ("entry", "exit"):
            for t in (c.get(side) or {}).get("terms", []):
                _refs(t.get("left"), out[side])
                _refs(t.get("right"), out[side])
        for a in c.get("adjustments") or []:
            for t in (a.get("when") or {}).get("terms", []):
                _refs(t.get("left"), out["other"])
                _refs(t.get("right"), out["other"])
        for g in c["legs"] + [x["leg"] for a in c.get("adjustments") or [] for x in a.get("actions") or [] if x.get("do") == "open"]:
            if (g.get("strike") or {}).get("by") == "ind":
                out["other"].add(g["strike"]["ind"])
    return {k: close(v) for k, v in out.items()}


def in_focus(s, k, focus, reads=None):
    """owner 2026-12-05 ("only for Entry, or Exit, or both — if I choose Exit it focuses only on the SL, TSL, target and the exit conditions"):
    may this number change? Exit: an Exit level, a leg's stop loss / trailing / target, the trade's or the day's target, or an indicator only
    the Exit reads. Entry: an Entry level, or an indicator only the Entry reads. Both: everything."""
    if focus not in ("entry", "exit"):
        return True
    p = k["path"]
    if p[0] == "indicators":
        r = reads if reads is not None else side_reads(s)
        iid = s["indicators"][p[1]]["id"]
        sides = {sd for sd, ids in r.items() if iid in ids}
        return bool(sides) and sides <= {focus}
    if focus == "exit":
        return is_exit_side(k)
    return p[0] == "cases" and p[2] == "entry"


def is_exit_side(k):
    """a number of the exit side: an Exit when level, a leg's stop loss / trailing / target, the trade's or the day's"""
    p = k["path"]
    return (p[0] == "cases" and (p[2] == "exit" or p[2] == "targets" or (p[2] == "legs" and p[4] in ("sl", "tp", "trail")))) or p[:2] == ["options", "daily"]


def trail_pairs(s):
    """every trailing stop: (case, leg, x, y)"""
    return [(ci, li, g["trail"].get("x"), g["trail"].get("y")) for ci, c in enumerate(s["cases"]) for li, g in enumerate(c["legs"]) if g.get("trail")]


def with_filter(s, inds, terms):
    s2 = copy.deepcopy(s)
    have = {x["id"] for x in s2["indicators"]}
    s2["indicators"] += [copy.deepcopy(x) for x in inds if x["id"] not in have]
    for c in s2["cases"]:
        for t in terms:
            c["entry"]["terms"].append(copy.deepcopy(t))
            c["entry"]["joins"] = list(c["entry"].get("joins") or []) + ["AND"]
    return s2


def without(s, ci, side, ti):
    s2 = copy.deepcopy(s)
    cd = s2["cases"][ci][side]
    cd["terms"].pop(ti)
    j = list(cd.get("joins") or [])
    if j:
        j.pop(ti - 1 if ti > 0 else 0)                           # its own join (read left to right, as Quantman)
    cd["joins"] = j
    return s2


# ── the job ──
def alloc(imps, budget, caps):
    """values per number for one grid: 3 each to start (fewer numbers when even that is over the budget), then one more value at a time to
    the number with the most importance per value, while the combinations stay within the budget"""
    k = len(imps)
    while k > 1 and 3 ** k > budget:
        k -= 1
    n = [min(3, caps[j]) for j in range(k)]
    while True:
        best, bj = None, -1
        for j in range(k):
            if n[j] >= caps[j]:
                continue
            if math.prod(n) // n[j] * (n[j] + 1) > budget:
                continue
            q = (imps[j] + 1e-9) / n[j]
            if best is None or q > best:
                best, bj = q, j
        if bj < 0:
            return n
        n[bj] += 1


def cap_of(k):
    return len(TIMEFRAMES) if k["kind"] == "tf" else 41


# "improve one thing" (optimise.beat): the words for the aim reached
FOCUS_SAY = {"trades": "fewer trades, profit · Kelly · worst fall kept", "drawdown": "a smaller worst fall, profit · Kelly kept",
             "profit": "more profit, Kelly · worst fall kept", "kelly": "a higher Kelly, profit · worst fall kept"}

def corr_part(a):
    """a series' exactly rounded sum and its squares about the mean (0 = flat)"""
    s, q = math.fsum(a), math.fsum(a * a)
    v = q - s * s / len(a)
    return s, (v if v > 1e-12 * q else 0.0)


def corr_exact(a, b):
    """Pearson correlation of two P&L series with exactly rounded sums (math.fsum) — the Rust core (gm.rs corr_exact) works it out the
    same way, so the search's numbers are the same everywhere (the non-correlated finder, 2026-12-13). 0 when either series is flat."""
    n = len(a)
    if n < 3:
        return 0.0
    (sa, va), (sb, vb) = corr_part(a), corr_part(b)
    if not (va > 0.0 and vb > 0.0):
        return 0.0
    r = (math.fsum(a * b) - sa * sb / n) / math.sqrt(va) / math.sqrt(vb)
    return 1.0 if r > 1.0 else -1.0 if r < -1.0 else float(r)


WEEK, WEEKS_MIN = 5, 20                                            # (fewer weeks than this: only day by day)


def weekly(a):
    """every five trading days added up (the last ones may be fewer)"""
    x = np.concatenate([a, np.zeros(-len(a) % WEEK)]).reshape(-1, WEEK)
    out = np.zeros(len(x))
    for j in range(WEEK):                                          # (one after the other, as the Rust core adds them)
        out = out + x[:, j]
    return out


def corr_two(a, b):
    """how much two quants move together: day by day or week by week, the higher one (2026-12-30: two quants that never trade on the same day can
    still lose in the same weeks — day by day alone called those different). = gm.rs corr_max"""
    d = corr_exact(a, b)
    return max(d, corr_exact(weekly(a), weekly(b))) if len(a) >= WEEK * WEEKS_MIN else d


def refs_of(job, S, mk, lot):
    """the reference quants' daily P&L on a search's days (each a plain backtest on the same market, at the search's own slippage) — and
    (2026-12-17, the portfolio manager's "Build a quant for this portfolio") a given day series: the whole portfolio's daily P&L at its lots, any
    instruments, by date (0 on days it has none)"""
    b, out = job["base"], []
    ser = job["corr"].get("series")
    if ser:
        by = dict(zip(ser["days"], ser["pnl"]))
        out.append(np.array([float(by.get(d, 0.0)) for d in S.days], np.float64))
    slip = (b.get("options") or {}).get("slippage_pct")
    for st in job["corr"].get("refs") or []:
        q = {**st, "from": b["from"], "to": b["to"], "options": {**(st.get("options") or {}), **({"slippage_pct": slip} if slip is not None else {})}}
        t = S.counted(Run(normalize(q), mk, lot, cache=S.cache, lean=True).run())
        out.append(np.bincount(t[0], weights=t[1], minlength=len(S.days)).astype(np.float64))
    return out


def corr_report(dn, refd, days, sp, names, target, curve=True):
    """one quant's days (dn) read beside the reference quants': how much they move together, what happens in the weeks yours lost, and the two in
    one account → the page's "beside your quant" """
    refd = [np.asarray(x, np.float64) for x in refd]
    rf = np.sum(refd, axis=0)

    def stats(d):
        cum = np.cumsum(d)
        dd = float((cum - np.maximum.accumulate(np.concatenate([[0.0], cum]))[1:]).min()) if len(d) else 0.0
        sd = float(d.std())
        by = {}
        for x, v in zip(days, d):
            by[str(x)[:7]] = by.get(str(x)[:7], 0.0) + float(v)
        return {"profit": round(float(d.sum()), 2), "max_dd": round(dd, 2), "sharpe": round(float(d.mean()) / sd * math.sqrt(252), 2) if sd > 0 else 0.0,
                "days": int((d != 0).sum()), "bad_months": sum(1 for v in by.values() if v < 0), "months": len(by), "worst_month": round(min(by.values()), 2) if by else 0.0}
    wr, wn = weekly(rf), weekly(dn)
    lost = wr < 0
    two = lambda d, x: round(corr_two(d, x), 3)                                             # noqa: E731
    out = {"target": target, "names": names, "picked": max((two(dn[:sp], x[:sp]) for x in refd), default=0.0), "whole": max((two(dn, x) for x in refd), default=0.0),
           "per": [{"name": names[i] if i < len(names) else f"Quant {i + 1}", "ranked": two(dn[:sp], x[:sp]), "whole": two(dn, x), "day": round(corr_exact(dn, x), 3),
                    "week": round(corr_exact(weekly(dn), weekly(x)), 3)} for i, x in enumerate(refd)],
           "both_days": int(((dn != 0) & (rf != 0)).sum()),
           # the weeks (five trading days) your quant(s) lost: what the new one did in them
           "weeks": {"lost": int(lost.sum()), "earned": int((lost & (wn > 0)).sum()), "also": int((lost & (wn < 0)).sum()), "idle": int((lost & (wn == 0)).sum())},
           "refs": stats(rf), "pick": stats(dn), "together": stats(rf + dn)}
    if curve:
        k = max(1, len(days) // 400)
        out["curve"] = {"step": k, "days": [str(x) for x in days[::k]], "refs": np.cumsum(rf)[::k].round(2).tolist(), "pick": np.cumsum(dn)[::k].round(2).tolist(),
                        "together": np.cumsum(rf + dn)[::k].round(2).tolist()}
    return out


class Smart:
    """the smart optimizer, v2 (owner 2026-11-27: "from good to great … the most regression to identify the best algorithm … any number of
    steps … quality is important"). Rounds of stepwise selection (backward removal + floating re-adding, the classic stepwise regression) and
    block-coordinate tuning on the Rust sweep, zooming in until a round finds nothing better; then, only when needed, a filter and a target;
    then a final grid (the ranking shown) and the pick re-run as a plain backtest. Every change is taken only when it is better on the
    ranked days AND not worse on the unseen days; every grid keeps only settings better than the quant now in every way."""

    MAX_ROUNDS = 8
    MIN_GAIN = 0.002            # a grid's pick is taken when the goals rise at least 0.2 % on the ranked days
    READD_GAIN = TOL            # a removed condition comes back when it lifts the goals by 3 % (as much as removing may cost)

    def __init__(self, job, market, lot, progress, seconds, cores, keep, say):
        self.job, self.mk, self.lot, self.cores, self.keep = job, market, lot, cores, keep
        # the non-correlated finder (2026-12-13): each row's highest daily-P&L correlation with the reference quants (ranked days) is one more
        # number after the drawdown cycles — the genetic mutation (genmut) and the genetic optimization (here) both read it
        cj = job.get("corr") or {}
        self.corr_on, self.corr_t, self.refd = bool(cj.get("refs") or cj.get("series")), float(cj.get("target", 0.3)), None
        self.progress, self._say = progress, (say or (lambda *a: True))
        self.t0, self.seconds = time.monotonic(), seconds
        # pause (2026-12-05): this run's journal (every row and grid report it receives) and a paused run's, replayed on Resume
        self._jr = {"rows": {}, "grids": {}}
        self._rp = load_journal(job.get("_run_id")) if (job.get("_sm_resume") or job.get("_gm_resume")) else None
        self.budget, self.used = int(job["budget"]), 0
        self.tm = {"quick": 0.0, "grid_load": 0.0, "grid_test": 0.0, "grid_report": 0.0, "grid_other": 0.0, "grids": 0}   # where the time goes
        self.goals = [g for g in (job.get("goals") or []) if g in O.GOALS] or ["smooth", "drawdown", "profit"]
        self.tg = O.targets({**job, "goals": self.goals})                # owner 2026-12-15: "trades around N" / "Kelly at least K"
        self.allow = {"remove": True, "add": True, "target": True, **(job.get("allow") or {})}
        # owner 2026-12-05: what it may change — "entry" (the Entry's conditions and the indicators only it reads), "exit" (the Exit's
        # conditions, the stop loss, trailing, targets and the indicators only the Exit reads) or "both"
        self.focus = self.allow.get("focus") if self.allow.get("focus") in ("entry", "exit") else "both"
        # the aim (owner 2026-11-27: "a specific option only to remove the fade — its ultimate goal to remove the current fade, a quant common
        # for all the period"): "better" = better than now in every way (the default) · "fade" = steady in every part of the period
        self.fade_aim = job.get("aim") == "fade"
        # round 68 (owner 2026-12-04: "the unseen part … the last few months or a year is not steady — it was flat"): measured on 1,700
        # different quants of 3 quants, the ranked days' Sharpe predicts a steady unseen curve on all three, a high Kelly or "strong lately"
        # does not (often the opposite) → the number weighs the Sharpe gained 25 % (was the recency-weighted profit) and Kelly 10 % (was 20 %).
        # LENS_STEADY=0: the number as before
        # MEASURED AFTER: searching FOR it (the Sharpe gained 25 % instead of the recency-weighted profit, Kelly 10 % instead of 20 %) made
        # the genetic mutation's best quants hold worse on the unseen days (3 quants × 3 seeds: 0.79 → 0.63 × the quant now's unseen
        # profit) — a number searched for hard is fitted to the noise. So it is off; LENS_STEADY_FIT=1 switches it on (gm.rs reads the
        # same flag). The ranking's quarter for the Sharpe (optimise.score) stays: it only ranks settings tested anyway, and there it held
        # on all three bench jobs
        self.steady_fit = os.environ.get("LENS_STEADY_FIT", "0") == "1"
        self.steps, self.journey, self.tested, self.tabu, self.exits_done = [], [], 0, set(), set()
        self._tried_add = self._tried_tp = False
        ev_job = {**job, "knobs": [], "method": "grid", "budget": 1, "target": "score", "goals": self.goals}
        self.S = O.Search(ev_job, market, lot, seconds=seconds)
        self.tg, self.must = self.S.jtg, self.S.must               # ("trades around N": its share of the ranked days · the ticked conditions)
        # "remove the fade on the unseen days" (owner 2026-12-27, optimise.Search.nuf): the numbers a quant is judged by are the whole
        # period's (jp = where they start in a row) and a fade is the unseen days' — core gm.rs Fit does the same
        self.nuf, self.jp = self.S.nuf, self.S.jp
        self._ready()
        self.cur_t = self.S.counted(Run(normalize(job["base"]), market, lot, cache=self.S.cache, lean=True).run())
        plain = self.S.row(*self.cur_t)
        self.S.cur, self.cur_plain, self.W = plain, plain, len(plain)
        # drawdown cycles (owner 2026-11-27): counted with one yardstick for every setting — a fall of a quarter of the quant's own worst
        # fall on the ranked days
        self.thr = 0.25 * float(plain[O.FIELDS.index("max_dd")])
        self.cur = self._ext(plain, self.cur_t)                    # the quant as it is now: every comparison is against it
        self.orig_trails = {(ci, li): (x, y) for ci, li, x, y in trail_pairs(job["base"])}
        # the timeframe rule (owner 2026-12-15: "80 % the same timeframe, 20 % different — or it becomes curve fitting"): a quant breaking it is
        # never tested (realistic), a grid's setting breaking it never ranked (optimise.Search.report); None = off
        from . import tfrule
        self.tf_rule = tfrule.rule(job["base"], job.get("tf_same"))
        self.thin = None                                            # (kind, indicators read) when the quant is thin
        # a second script (owner 2026-12-16): up to job["second"]["pct"] % of the conditions on it, each kept only when it helps (_add_second)
        self.second = job.get("second") or None
        self.lines = list(job.get("lines") or []) or None        # the price lines this search reads (engine/lines.py; None = a search from before 31 Dec 2026)
        self.S.cache.pin()
        self.pool, self.pool_n, self.shrink, self.ok_n = None, 0, 0, 0
        self._fork()
        self.load_s = time.monotonic() - self.t0

    def _ext(self, r, t):
        """a row + its drawdown cycles on the ranked days and on the whole period"""
        di, pnl = t
        D, sp = len(self.S.days), self.S.split
        daily = np.bincount(di, weights=pnl, minlength=D)
        c_is = np.concatenate([[0.0], np.cumsum(daily[:sp])])
        c_all = np.concatenate([[0.0], np.cumsum(daily)])
        out = np.concatenate([r, [M.dd_cycles(c_is, 0, thr=self.thr), M.dd_cycles(c_all, 0, thr=self.thr)]])
        if not self.corr_on:
            return out
        if self.refd is None:
            self.refd = self._refs()
        return np.concatenate([out, [max(corr_two(daily[:sp], rd[:sp]) for rd in self.refd)]])

    def _refs(self):
        return refs_of(self.job, self.S, self.mk, self.lot)

    def corr_of(self, r):
        return float(r[self.W + 2]) if self.corr_on else None

    def corr_pick(self, rep):
        """the finder: the final grid's pick must stay under the correlation limit — the best-ranked setting that does (its correlation from the
        report's P&L lines, the same measure as corr_of); the stage's start above the target (the reference itself) → the target, else the start's
        own correlation is the limit; none under it from the reference → the closest"""
        lines = {tuple(x["combo"]): x.get("corr") for x in rep.get("top_lines") or [] if x.get("corr") is not None}
        if not lines:
            return
        bc = self.corr_of(self.cur)
        lim = self.corr_t if bc is None or bc >= 0.999 else max(self.corr_t, bc)
        sm = rep["summary"]
        b = sm.get("robust") or sm.get("best")
        if b and lines.get(tuple(b["combo"]), 9) <= lim + 1e-9:
            return
        only = sm.get("only_better")
        cand = [x for x in rep.get("top") or [] if x.get("ok") and (not only or x.get("beats")) and tuple(x["combo"]) in lines]
        hit = next((x for x in cand if lines[tuple(x["combo"])] <= lim + 1e-9), None)
        if hit is None and cand and (bc is None or bc >= 0.999):
            hit = min(cand, key=lambda x: lines[tuple(x["combo"])])
        sm["robust"] = None
        sm["best"] = hit and {"combo": hit["combo"], "is": hit["is"], "oos": hit["oos"], "holds": hit["holds"]}
        sm["corr_pick"] = {"corr": hit and lines[tuple(hit["combo"])], "limit": round(lim, 3)}

    def corr_block(self, rep, pick):
        """the non-correlated finder: the pick against the references (each one and together) — rep["corr"]"""
        t = self.S.counted(Run(normalize(pick), self.mk, self.lot, cache=self.S.cache, lean=True).run())
        dn = np.bincount(t[0], weights=t[1], minlength=len(self.S.days)).astype(np.float64)
        rep["corr"] = {**corr_report(dn, self.refd, self.S.days, self.S.split, self.job["corr"].get("names") or [], self.corr_t), "base": round(self.corr_of(self.cur), 3)}
        return rep["corr"]

    def corr_ok(self, r, ref):
        """the finder: a step never lifts the correlation above the target (or above where it already was, when that is higher)"""
        if not self.corr_on or r is None:
            return True
        return self.corr_of(r) <= max(self.corr_t, self.corr_of(ref)) + 1e-9

    def realistic(self, s):
        """realistic only (owner 2026-11-27 / 2026-12-13, REAL_*): a trailing stop moves at most REAL_RATIO of the move it follows, X ≥ REAL_X,
        Y ≥ REAL_Y on an option leg — the quant's own pair is always allowed; and the timeframe rule when it is on"""
        tr = getattr(self, "tf_rule", None)
        if tr:
            from .tfrule import ok as _tf_ok
            if not _tf_ok(s, tr["pct"], tr["floor"]):
                return False
        for ci, li, x, y in trail_pairs(s):
            if x is None or y is None or self.orig_trails.get((ci, li)) == (x, y):
                continue
            opt = s["cases"][ci]["legs"][li].get("segment") == "option"
            if y > REAL_RATIO * x + 1e-9 or (opt and (x < REAL_X - 1e-9 or y < REAL_Y - 1e-9)):
                return False
        return True

    # ── plumbing ──
    def _ready(self):
        """the option chains held again and the Rust legs back on (a large sweep lets them go for its report)"""
        mk = self.mk
        nat = mk.__dict__.get("_nat")
        if getattr(mk, "_nat_off", False) or not mk._kept or (nat and None in nat.values()):
            mk.__dict__.pop("_nat", None)                          # (2026-12-25: only when the chains were let go — the Rust legs' tables were
            # built again, 3 s, at every step and in every forked core, though nothing in them had changed)
        mk._nat_off = False
        mk.keep(self.keep)
        if self.keep:
            mk.keep_all()

    def left(self):
        return self.seconds - (time.monotonic() - self.t0)

    def knobs(self, s, with_tp=False):
        """the numbers it may tune: knobs_of, within the focus (in_focus)"""
        ks = LN.tunable(knobs_of(s, with_tp=with_tp), s, self.lines)
        if self.focus == "both":
            return ks
        r = side_reads(s)
        return [k for k in ks if in_focus(s, k, self.focus, r)]

    def say(self, text):
        """the step on the screen — and Stop pressed: the job ends here"""
        r = self._say(text + getattr(self, "slow_txt", ""), self.used + self.tested, self.budget)          # the step + how far through the budget
        if r is False:
            raise Cancelled()
        if r == "pause":                                           # owner 2026-12-05: paused — the job saves its place and ends
            raise Paused()

    def row(self, s):
        """one quant → its row (None: refused, or too few trades on the ranked days)"""
        return self.rows([s])[0]

    def _row_n(self, n):
        t = self.S.counted(Run(n, self.mk, self.lot, cache=self.S.cache, lean=True).run())
        r = self.S.row(*t)
        return self._ext(r, t) if r[O.FIELDS.index("trades")] >= self.S.min_trades else None

    def rows(self, qs):
        """several quants → their rows, tested on the search's cores at once (owner 2026-11-27: "the smart optimization takes too much time
        compared to the normal one" — the one-by-one tests were 45 % of a run, on one core). Each core is a forked copy of this run: the
        market's option chains and the quant's pinned indicators are shared, not copied. The first quant runs here first, so what the
        Rust legs build (the native tables) exists before the fork. The same rows as one by one — the same engine on the same inputs."""
        ns = []
        for q in qs:
            try:
                n = normalize(q)
            except Invalid:
                n = None
            ns.append(n if n is not None and self.realistic(q) else None)
        idx = [i for i, n in enumerate(ns) if n is not None]
        out = [None] * len(qs)
        if not idx:
            return out
        self.tested += len(idx)
        t0 = time.monotonic()
        keys = {i: _jkey(ns[i]) for i in idx}
        rp = (self._rp or {}).get("rows") or {}
        run_i = [i for i in idx if keys[i] not in rp]             # (a resumed run: the rows it had are taken from its journal)
        for i in idx:
            if keys[i] in rp:
                out[i] = rp[keys[i]]
        if len(run_i) >= 8:
            self._hold([ns[i] for i in run_i])
        t1 = time.monotonic()
        res = self._on_cores([ns[i] for i in run_i]) if len(run_i) >= 2 else None
        self.tm["q_cores"] = self.tm.get("q_cores", 0) + time.monotonic() - t1
        if res is not None:
            for i, r in zip(run_i, res):
                out[i] = r
        else:
            for i in run_i:
                out[i] = self._row_n(ns[i])
        for i in idx:
            self._jr["rows"][keys[i]] = out[i]
        self.tm["quick"] += time.monotonic() - t0
        if self.shrink:                                            # 20 batches since a core was stopped: the other job has likely ended
            self.ok_n += 1
            if self.ok_n >= 20:
                self.shrink, self.ok_n = self.shrink - 1, 0
                self.close(keep=True)                              # (forked again, from what is free then, at the next batch)
        return out

    def rows_alone(self, s, cands):
        """cands = [(knob, value, the quant with it)], each ONE number of s changed → their rows, on the Rust sweep's threads in this very
        process (owner 2026-12-25: "the quick tests still use the slower Python code — move all the time-taking code to Rust"; and the
        16 forked cores each grew to 1.1 – 1.4 GB, so the engine's memory went to the disk and the next step read it back for 2 minutes). The
        numbers are put into a few sweep plans — a plan holds one number of each indicator, so its variants stay few — and every plan first
        shows CHECK samples equal to the Python engine's rows and trades, bit for bit. What a plan does not take runs as before (rows)"""
        from . import core, sweep
        if os.environ.get("LENS_QUICK_RUST", "1") == "0" or not core.on() or len(cands) < 8:
            return self.rows([q for *_, q in cands])
        self.close(keep=True)                                      # (idle helper cores: their memory back first)
        t0, out, ns = time.monotonic(), [None] * len(cands), []
        for _, _, q in cands:
            try:
                n = normalize(q)
            except Invalid:
                n = None
            ns.append(n if n is not None and self.realistic(q) else None)
        rp = (self._rp or {}).get("rows") or {}
        keys = {i: _jkey(n) for i, n in enumerate(ns) if n is not None}
        plans, seen = [], {}                                       # [[candidate, …]]: the k-th number of an indicator goes to plan k
        where = {}
        for i, (k, _, _) in enumerate(cands):
            if i not in keys:
                continue
            if keys[i] in rp:
                out[i] = rp[keys[i]]
                continue
            p = tuple(k["path"])
            if p not in where:
                j = 0
                if p[0] == "indicators":
                    j = seen.get(p[1], 0)
                    seen[p[1]] = j + 1
                where[p] = j
            while len(plans) <= where[p]:
                plans.append([])
            plans[where[p]].append(i)
        rest, done = [], 0
        todo = [ns[i] for pl in plans for i in pl]
        if len(todo) >= 8:
            self._hold(todo)                                       # (the quant as it is now: its indicators worked out once, for every plan)
        ready = {}
        for j, pl in enumerate(plans):
            if len(pl) >= 4:
                ready[j] = (self._alone_search(s, [cands[i] for i in pl]), [ns[i] for i in pl])
        room, sets = max(0.6e9, 0.25 * (_mem_free() or 0)), []     # (as many plans' values worked out together as a quarter of the free memory)
        for j in ready:
            if sets and self.S.cache and (lambda q: q[1] * q[2] * 8)(sweep.quick_todo([ready[x] for x in sets[-1] + [j]])) <= room:
                sets[-1].append(j)
            else:
                sets.append([j])
        if ready:
            self.warm_tables(s)
        for j, pl in enumerate(plans):
            if not pl:
                continue
            got, why = None, "few"
            if j in ready:
                t1 = time.monotonic()
                if sets and sets[0][0] == j:                       # (a set's plans follow one another)
                    sweep.quick_prepare([ready[x] for x in sets.pop(0)], self.cores)
                t2 = time.monotonic()
                one = ready.pop(j)
                got, why = self._alone_plan(one[0])
                self.tm["q_prepare"] = self.tm.get("q_prepare", 0) + t2 - t1
                self.tm["q_rust"] = self.tm.get("q_rust", 0) + time.monotonic() - t2
                one[0].pre = one[0].refs = None
            if got is None:
                if why != "few":
                    print(f"quick tests: {len(pl)} on the Python engine — {why}", flush=True)
                rest += pl
                continue
            for i, r in zip(pl, got):
                out[i] = r
            done += len(pl)
            self.say(f"Feeling each number alone · {done} of {len(keys)} tests")
        self.tested += len(keys) - len(rest)
        self.tm["quick"] += time.monotonic() - t0
        self.tm["quick_rust"] = self.tm.get("quick_rust", 0) + done
        if rest:                                                   # (counted and timed there)
            for i, r in zip(rest, self.rows([cands[i][2] for i in rest])):
                out[i] = r
        for i in keys:
            self._jr["rows"][keys[i]] = out[i]
        return out

    def _alone_search(self, s, cands):
        """the search one sweep plan of rows_alone belongs to: its numbers, and the only settings that will be asked (singles)"""
        ks, vals = [], []
        for k, v, _ in cands:
            j = next((j for j, x in enumerate(ks) if x["path"] == k["path"]), None)
            if j is None:
                ks.append(k)
                vals.append([k["cur"]])
                j = len(ks) - 1
            if v not in vals[j]:
                vals[j].append(v)
        knobs = [{"path": k["path"], "values": v, "label": k["label"], "also": k.get("also", [])} for k, v in zip(ks, vals)]
        job = {**self.job, "base": s, "knobs": knobs, "method": "grid", "budget": 1, "target": "score", "goals": self.goals, "check_n": 24}
        S = O.Search(job, self.mk, self.lot, seconds=max(60, self.left()))
        S.cache, S.load_cores = self.S.cache, self.cores
        S.singles = []
        for k, v, _ in cands:
            c = [0] * len(ks)
            j = next(j for j, x in enumerate(ks) if x["path"] == k["path"])
            c[j] = vals[j].index(v)
            S.singles.append(tuple(c))
        return S

    def _alone_plan(self, S):
        """one sweep plan of rows_alone → (rows, None), or (None, why it did not take them)"""
        from . import core, sweep
        P = None
        try:
            P = sweep.Plan(S)
            got = P.many(S.singles, rows=True, trades=True, threads=self.cores)
            if got is False:
                return None, "its variants did not fit"
            it, out = O.FIELDS.index("trades"), []
            for c in S.singles:
                g = got[c]
                if g is None:
                    return None, "a setting the sweep calls invalid"
                r, t = g
                out.append(self._ext(r, t) if r[it] >= self.S.min_trades else None)
            return out, None
        except core.Unsupported as e:
            return None, str(e)
        except (Invalid, ValueError, RuntimeError) as e:
            return None, f"{type(e).__name__}: {e}"
        finally:
            if P is not None:
                P.free()
                P.keep = []
                for k in ("tb", "_var", "specs", "picks"):         # (P and its search point at each other: the values let go here)
                    P.__dict__.pop(k, None)

    def _hold(self, ns):
        """the indicators most of these quants share, worked out once here and kept while such batches last (2026-12-25: after the first
        tuning the quant's indicators are no longer the pinned ones, and every quick test worked ~25 ms an indicator out again)"""
        from . import sweep
        cnt, spec = {}, {}
        for n in ns:
            for x in n["indicators"]:
                if x["type"] != "dte":
                    k = sweep.ind_key(x)
                    cnt[k] = cnt.get(k, 0) + 1
                    spec.setdefault(k, x)
        c = self.S.cache
        if c.pinned is None:
            return
        t0 = time.monotonic()
        held = getattr(self, "_held", set())
        want = {k for k, m in cnt.items() if m >= max(3, len(ns) // 4)}
        new = [k for k in want if k not in c.pinned]
        if len(new) * len(ns) < 200:                               # (cheaper to work them out where they are read)
            return
        for k in held - want:
            c.pinned.discard(k)
            c.pop(k, None)
        for k in new:
            v = c.pop(k, None)
            if v is not None:
                c.bytes -= sum(y.nbytes for y in v.values())
            else:
                v = Run.indicator(sweep._R(self.mk), spec[k], None)
            c[k] = v
            c.pinned.add(k)
        self._held = (held & want) | set(new)
        self.tm["q_hold"] = self.tm.get("q_hold", 0) + time.monotonic() - t0
        self.close(keep=True)                                      # (the cores forked again with them)

    def _on_cores(self, ns):
        """the rows of these quants on the forked cores, or None (then here, one by one). Safe beside other jobs (owner 2026-11-28, O622:
        "my run got stuck … due to I did the normal quant load"): the cores are forked again — fewer — when the engine's free memory runs
        low, and a core the kernel killed (out of memory) costs only that batch: the pool is forked again from what is free and the batch
        is done again (each row depends only on its quant, so the same rows)."""
        if os.environ.get("AUTO_SERIAL"):
            return None
        for _ in range(4):
            free = _mem_free()
            if self.pool is not None and free is not None and free < LOW_MB:
                self.close(keep=True)                              # low: forked again from what is free now (fewer, and fresh)
            if self.pool is None:
                self._fork()
                if self.pool is None:
                    return None
            procs = list(self.pool._pool)
            res = self.pool.map_async(_row_task, ns, chunksize=max(1, len(ns) // (self.pool_n * 3)))
            t0 = time.monotonic()
            while not res.ready():
                res.wait(1)
                if any(p.exitcode is not None for p in procs):     # a core was killed: its quants would never answer
                    break
                if time.monotonic() - t0 > O.WATCH:
                    raise RuntimeError("A core of the genetic optimization stopped answering — start it again with a smaller budget")
            else:
                return res.get()
            self.ok_n = 0
            print(f"smart: a core was stopped (free {(_mem_free() or 0) / 1e9:.1f} GB) — forking fewer and repeating the batch", flush=True)
            self.close(keep=True)
            self.shrink += 1
        return None

    def _fork(self):
        """the cores for the quick tests, forked ONCE, right after the quant's own run (round 55: a fresh fork per batch cost ~1 s a batch —
        as much as the tests). Each holds this moment's market, the quant's pinned indicators and the Rust legs' tables, shared copy-on-write;
        none of that changes during the run (the grids' own sweeps run here, in this process). As many as the memory allows."""
        free = _mem_free()
        w = self.cores if free is None else int((free - KEEP_MB) / CORE_MB)
        w = min(self.cores, w >> self.shrink)                      # halved again after each core the kernel stopped
        if w < 2 or os.environ.get("AUTO_SERIAL"):
            return
        _SM["sm"] = self
        self.warm_tables(self.job["base"])
        gc.collect()
        O.trim()
        gc.freeze()
        try:
            self.pool, self.pool_n = mp.get_context("fork").Pool(w, initializer=_helper_init), w
        finally:
            gc.unfreeze()

    def warm_tables(self, s):
        """the Rust legs' tables of the market built here, before cores are forked (else every core builds its own)"""
        from . import core, native
        try:
            if core.on():
                native.tables(Run(normalize(s), self.mk, self.lot, cache=self.S.cache, lean=True))
        except (Invalid, core.Unsupported):
            pass

    def close(self, keep=False):
        if self.pool is not None:
            shut_cores(self.pool)
            self.pool = None
        if not keep:
            _SM.clear()

    def steady(self, r):
        """steadiness 0 … 1 over the whole period (optimise.Search.steady: the 5 pieces, recent against earlier, steady growth)"""
        return float(self.S.steady(np.asarray(r[:self.W], float))[0])

    def fade_gone(self, r):
        """the recent part earns at least 80 % of the earlier pace (and makes money)"""
        return bool(self.S.fade_gone(np.asarray(r[:self.W], float))[0])

    def pace(self, r):
        """the recent part's profit a day as a % of the earlier part's (None when the earlier part did not make money)"""
        _, p0, p1 = self.S.paces(np.asarray(r[:self.W], float))
        return round(100 * float(p1[0]) / float(p0[0])) if p0[0] > 0 else None

    def keeps_profit(self, r):
        """aiming to remove the fade: the whole period still earns ≥ 90 % of the quant now (a fade "fixed" by earning far less is no fix)"""
        pf = 2 * O.NF + O.FIELDS.index("profit")
        return bool(r[pf] >= 0.9 * self.cur[pf])

    def goal_met(self, r):
        """the aim reached: better than now in every way — or, aiming to remove the fade, the fade gone"""
        return self.fade_gone(r) if self.fade_aim else bool(self.S.tags(r)[1])

    def rel_all(self, r, ref, f, sign=1):
        """how much better r is than ref over the whole period on one number, as a share, −1 … +1"""
        a, b = r[2 * O.NF + O.FIELDS.index(f)], ref[2 * O.NF + O.FIELDS.index(f)]
        return max(-1.0, min(1.0, sign * (a - b) / max(abs(b), 1e-6)))

    def worst_rel(self, r, ref):
        """the most a change gives up on any goal (a removal may give up at most TOL) — aiming to remove the fade: the steadiness, the whole
        period's profit and its worst fall"""
        if self.fade_aim:
            return min(self.steady(r) - self.steady(ref), self.rel_all(r, ref, "profit"), self.rel_all(r, ref, "max_dd", -1))
        return min(self.rel(r, ref).values())

    def rel(self, r, ref, part=None):
        """per goal: how much better r is than ref on a part (0 ranked days · 1 unseen days · None: the one it is judged by), as a share, −1 … +1"""
        out = {}
        part = self.jp // O.NF if part is None else part
        tn = self.tg.get("trades")
        for g in self.goals:
            f, sign = O.GOALS[g]
            a, b = r[part * O.NF + O.FIELDS.index(f)], ref[part * O.NF + O.FIELDS.index(f)]
            if g == "trades" and tn:                               # "trades around N": the step closer to N, as a share of N
                out[g] = max(-1.0, min(1.0, (abs(b - tn) - abs(a - tn)) / tn))
            else:
                out[g] = max(-1.0, min(1.0, sign * (a - b) / max(abs(b), 1e-6)))
        return out

    def missed(self, r):
        """the ticked conditions (optimise.musts) on the ranked days → (how much worse than now the ones that profit, Kelly and the worst fall do
        not cover are, how many are not met) — the same steps as core gm.rs Fit::missed"""
        short, n = 0.0, 0
        for g in self.must:
            f, sign = O.GOALS[g]
            a, b = float(r[self.jp + O.FIELDS.index(f)]), float(self.cur[self.jp + O.FIELDS.index(f)])
            tn, k = self.tg.get("trades") if g == "trades" else None, self.tg.get("kelly") if g == "kelly" else None
            if tn:
                da, db = abs(a - tn), abs(b - tn)
                ok, worse = da <= 0.1 * tn or da < db, (da - db) / tn
            elif k is not None:
                ok, worse = a >= k, 0.0
            else:
                ok, worse = sign * a > sign * b, sign * (b - a) / max(abs(b), 1e-6)
            if not ok:
                n += 1
                if f not in ("profit", "kelly", "max_dd") and worse > 0:
                    short += min(1.0, worse)
        return short, n

    def under_k(self, r):
        """below "Kelly at least K" on the ranked days: never chosen"""
        k = self.tg.get("kelly")
        return k is not None and not r[self.jp + O.FIELDS.index("kelly")] >= k

    def J(self, r, ref):
        """one number: the goals (in their order) — and Kelly, which "better than now in every way" also asks for. Aiming to remove the fade:
        60 % the steadiness over the whole period (every piece earning, the recent part as the earlier), 20 % the whole period's profit, 20 %
        its worst fall"""
        if self.under_k(r):
            return -10.0
        if self.fade_aim:
            return 0.6 * (self.steady(r) - self.steady(ref)) + 0.2 * self.rel_all(r, ref, "profit") + 0.2 * self.rel_all(r, ref, "max_dd", -1)
        j = 0.0                                                    # added in order, as core/src/gm.rs — never sum(): Python 3.12's sum()
        for w, x in zip(O.weights(self.goals), self.rel(r, ref).values()):    # compensates plain floats but not numpy's, so a goal capped
            j += w * x                                             # at ±1 (a plain float) moved the last digit (2026-12-14: O1195's Rust
                                                                   # check failed on it and the search ran on Python)
        if "kelly" not in self.goals:
            k = self.jp + O.FIELDS.index("kelly")
            if self.steady_fit:
                j = 0.9 * j + 0.1 * max(-1.0, min(1.0, (r[k] - ref[k]) / max(abs(ref[k]), 1e-6)))
            else:
                j = 0.8 * j + 0.2 * max(-1.0, min(1.0, (r[k] - ref[k]) / max(abs(ref[k]), 1e-6)))
        if self.steady_fit:                                        # a steady daily edge: 25 % of the number is the Sharpe gained
            sh = self.jp + O.FIELDS.index("sharpe")
            j = 0.75 * j + 0.25 * max(-1.0, min(1.0, (r[sh] - ref[sh]) / max(abs(ref[sh]), 1e-6)))
        else:
            a, b = self.recency(r), self.recency(ref)
            if a is not None:                                      # lately counts more: 25 % of the number is the recency-weighted profit
                j = 0.75 * j + 0.25 * max(-1.0, min(1.0, (a - b) / max(abs(b), 1e-6)))
        y = self.W + (1 if self.nuf else 0)
        cr, cb = r[y], ref[y]                                      # fewer drawdown cycles on the ranked days (nuf: the whole period): 10 %
        j = 0.9 * j + 0.1 * max(-1.0, min(1.0, (cb - cr) / max(cb, 1.0)))
        if self.nuf:                                               # … and the unseen fade getting shallower, up to half a point
            j += 0.5 * (self.S.unseen_depth(ref) - self.S.unseen_depth(r))
        return j

    def recency(self, r):
        """the ranked days' profit with the later stretches weighing more (stretch k of 8 weighs k): what works lately counts more"""
        S = self.S.S
        if not S:
            return None
        bs = np.asarray(r[self.W - 2 * S:self.W - S], float)
        w = np.arange(1, S + 1, dtype=float)
        return float((w * bs).sum() / w.sum())

    def fades_in(self, r):
        """a fade inside the ranked days: its last quarter earned under half the pace of the rest (or lost money)"""
        if self.nuf:                                               # (the option: the fade on the unseen days instead)
            return bool(self.S.unseen_fades(r))
        S = self.S.S
        if not S:
            return False
        bs = np.asarray(r[self.W - 2 * S:self.W - S], float)
        q = max(1, S // 4)
        late, early = bs[-q:].mean(), bs[:-q].mean()
        return bool(late <= 0 or (early > 0 and late < 0.5 * early))

    def new_fade(self, r, ref):
        if self.fade_aim:                                          # aiming to remove the fade: once gone, it must not come back
            return self.fade_gone(ref) and not self.fade_gone(r)
        return self.fades_in(r) and not self.fades_in(ref)

    def keeps_better(self, r, ref0):
        return self._keeps_better(r, ref0) and self.corr_ok(r, ref0)

    def _keeps_better(self, r, ref0):
        """not a lower Kelly nor a deeper worst fall than the quant as it was (ranked days): "better than now in every way" stays in reach"""
        k, d = O.FIELDS.index("kelly"), O.FIELDS.index("max_dd")
        w = 2 * O.NF
        if self.fade_aim:                                          # aiming to remove the fade: never a deeper worst fall over the whole period
            return r[w + d] <= ref0[w + d] + 1e-9
        for g in self.must:                                        # … nor worse on a ticked condition (2026-12-27)
            f, sign = O.GOALS[g]
            i, tn = self.jp + O.FIELDS.index(f), self.tg.get("trades") if g == "trades" else None
            if (abs(r[i] - tn) > max(0.1 * tn, abs(ref0[i] - tn)) + 1e-9) if tn else sign * r[i] < sign * ref0[i] - 1e-9:
                return False
        k, d = self.jp + k, self.jp + d
        if O.HONEST or self.nuf:                                   # (round 68: the ranked days only)
            return r[k] >= ref0[k] - 1e-9 and r[d] <= ref0[d] + 1e-9
        w = 2 * O.NF                                               # … on the ranked days and over the whole period ("better than now" is judged there)
        return r[k] >= ref0[k] - 1e-9 and r[d] <= ref0[d] + 1e-9 and r[w + k] >= ref0[w + k] - 1e-9 and r[w + d] <= ref0[w + d] + 1e-9

    def oos_ok(self, r, ref, tol):
        """a change holds: HONEST (round 68) — on the ranked days' latest quarter (their last 2 of 8 stretches), the profit not below ref's
        by more than tol (the unseen days are never used to choose); else the unseen days' profit"""
        S = self.S.S
        if O.HONEST and S and not self.fade_aim and not self.nuf:
            q = max(1, S // 4)
            a = float(np.asarray(r[self.W - S - q:self.W - S], float).sum())
            b = float(np.asarray(ref[self.W - S - q:self.W - S], float).sum())
            return a >= b - tol * max(abs(b), 1.0)
        return self.unseen_ok(r, ref, tol)

    def unseen_ok(self, r, ref, tol):
        """the unseen days' profit not below ref's by more than tol (shown on the page; HONEST: never a reason to choose)"""
        pf = O.NF + O.FIELDS.index("profit")
        return r[pf] >= ref[pf] - tol * max(abs(ref[pf]), 1.0)

    def note(self, step, text, items=None):
        self.steps.append({"step": step, "text": text, **({"items": items} if items else {})})

    def snap(self, label, s, r):
        """a point of the journey: the quant after a step, on the ranked days, the unseen days and the whole period"""
        if r is None:
            return
        f = lambda part, k: round(float(r[part * O.NF + O.FIELDS.index(k)]), 2)          # noqa: E731
        conds = sum(len(c["entry"]["terms"]) + len((c.get("exit") or {}).get("terms") or []) for c in s["cases"])
        self.journey.append({"label": label, "conds": conds, "inds": len(used_ids(s)), "is_profit": f(0, "profit"), "oos_profit": f(1, "profit"),
                             "profit": f(2, "profit"), "max_dd": f(2, "max_dd"), "kelly": f(2, "kelly"), "trades": int(r[2 * O.NF + 1]),
                             "cycles": int(r[self.W + 1]) if len(r) > self.W + 1 else None, "beats": bool(self.S.tags(r)[1]), "whole": self.S.whole(r),
                             "steady": round(100 * self.steady(r)), "pace": self.pace(r), "fade_gone": self.fade_gone(r)})

    @staticmethod
    def tkey(s, ci, side, t):
        """a condition's identity without its numbers (a tuned level is still the same condition)"""
        return (ci, side, term_text(s, {**t, "left": {"num": 0} if "num" in (t.get("left") or {}) else t.get("left"),
                                        "right": {"num": 0} if "num" in (t.get("right") or {}) else t.get("right")}))

    # ── structure: stepwise selection ──
    def _prune(self, s, ref):
        """backward: the condition whose removal costs the least goes when it gives little value — every goal within TOL of the step before
        and of the quant as it was, the unseen profit within TOL_OOS of both, Kelly and the worst fall no worse than the quant as it was, no
        new fade — again until none qualifies. Conditions brought back (tabu) stay."""
        removed, fade0 = [], self.S.tags(ref)[0]
        while self.left() > 90:
            best, cands = None, []
            for ci, c in enumerate(s["cases"]):
                for side in ("entry", "exit"):
                    if self.focus != "both" and side != self.focus:
                        continue                                    # (the other side is not to be changed)
                    terms = (c.get(side) or {}).get("terms") or []
                    if len(terms) < 2:
                        continue
                    for ti, t in enumerate(terms):
                        if self.tkey(s, ci, side, t) not in self.tabu:
                            cands.append((ci, c, side, terms, ti, t, without(s, ci, side, ti)))
            for (ci, c, side, terms, ti, t, s2), r in zip(cands, self.rows([x[-1] for x in cands])):
                if r is None:
                    continue
                if (self.worst_rel(r, ref) < -TOL or self.worst_rel(r, self.cur) < -TOL or not self.oos_ok(r, ref, TOL_OOS)
                        or not self.oos_ok(r, self.cur, TOL_OOS) or (self.S.tags(r)[0] and not fade0) or not self.keeps_better(r, self.cur)
                        or self.new_fade(r, ref)):
                    continue
                j = self.J(r, ref)
                if best is None or j > best[0]:
                    best = (j, s2, r, {"case": ci, "side": side, "term": copy.deepcopy(t), "pos": ti,
                                       "join": "AND" if ti == 0 else (c[side].get("joins") or ["AND"] * len(terms))[ti - 1],
                                       "text": f"{'Entry' if side == 'entry' else 'Exit'}: {term_text(s, t)}"})
            if best is None:
                break
            _, s, ref, item = best
            removed.append(item)
            self.say(f"Removing the conditions that give little value · {len(removed)} so far")
        return s, ref, removed

    def _readd(self, s, ref, pool):
        """floating forward: a removed condition comes back when, at today's tuning, it lifts the goals by READD_GAIN on the ranked days and
        does not lower the unseen days' profit (it is then kept for good: no ping-pong)"""
        back = []
        while pool and self.left() > 90:
            best, cands = None, []
            for it in pool:
                cd = s["cases"][it["case"]].get(it["side"])
                if cd is None or any(j != "AND" for j in cd.get("joins") or []) or it["join"] != "AND":
                    continue                                        # only into an all-AND condition (read left to right, the order matters with OR)
                s2 = copy.deepcopy(s)
                c2 = s2["cases"][it["case"]][it["side"]]
                c2["terms"].append(copy.deepcopy(it["term"]))
                c2["joins"] = list(c2.get("joins") or []) + ["AND"]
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
    def _feel(self, s, ks, ref, scale):
        """each number alone over 7 round values (zoomed by scale) → (importance = its best improvement, its best value)"""
        out = {}
        if self.left() < 120:
            return out
        self.say(f"Feeling each number alone · {len(ks)} numbers on {self.cores} core{'s' if self.cores > 1 else ''}")
        cands = [(k, v, O.apply(s, [{**k, "values": [v]}], [0])) for k in ks for v in values_of(k, COARSE, scale=scale)]
        got = {}
        for (k, v, _), r in zip(cands, self.rows_alone(s, cands)):
            if r is not None:
                got.setdefault(tuple(k["path"]), []).append((self.J(r, ref), v))
        for k in ks:
            js = got.get(tuple(k["path"]), [])
            if len(js) >= 2:
                jb, vb = max(js)
                out[tuple(k["path"])] = (max(0.0, jb) + 0.05 * (jb - min(j for j, _ in js)), vb if jb > 0 else k["cur"])
        return out

    def _grid(self, s, ks, vals, label, final):
        """one grid of round-number values on the Rust sweep (optimise.run) → (its report, the base and knobs it applies to)"""
        knobs = O.check_knobs(s, [{"path": k["path"], "values": v, "label": k["label"], "also": k.get("also", [])} for k, v in zip(ks, vals)])
        total = math.prod(len(k["values"]) for k in knobs)
        job = {**self.job, "base": s, "knobs": knobs, "method": "grid", "budget": total, "target": "score", "goals": self.goals,
               "only_better": False if self.fade_aim else True if not final else bool(self.job.get("only_better")), "realism": self._realism(s, knobs),
               **({"tf_rule": self.tf_rule} if getattr(self, "tf_rule", None) else {}),
               **({"no_fade": False} if self.fade_aim else {}),
               "_keep_chains": True,
               **({"year_test": True, "year_now": self.job["base"]} if final else {"lean_report": True, "check_n": 12, "on_the_way": True}),
               **({"_refd": self.refd} if self.corr_on and self.refd is not None else {})}
        self._ready()
        self.say(f"{label} · ")
        # progress of the WHOLE smart run (owner 2026-11-27: "it shows completed but actually not"): a grid's own count added to what the
        # earlier steps tested, out of the budget — never the grid's "every setting tested, preparing the report", which read as 100 %
        base_n = self.used + self.tested
        g0 = time.monotonic()
        gk = _jkey({k: v for k, v in job.items() if not k.startswith("_")})
        rp = (self._rp or {}).get("grids") or {}
        if gk in rp:                                              # (a resumed run: this grid's report from its journal)
            rep = rp[gk]
        else:
            self.close(keep=True)                                  # (2026-12-25: the helper cores' memory back before a grid — idle, they held
            # up to 1.4 GB each and the grid waited for the disk; forked again at the next quick tests, about a second)
            rep = O.run(job, self.mk, self.lot, lambda d, p: self.progress(base_n + d, self.budget) if self.progress else True, max(60, self.left()),
                        cores=self.cores, keep=self.keep, cur_of=(self.cur_plain, self.cur_t))
            gc.collect()                                           # (2026-12-25: a finished grid's search and plan point at each other — their
            O.trim()                                               # ~0.4 GB waited for Python's rare full collection, grid after grid)
        self._jr["grids"][gk] = rep
        self.used += total
        ph, took = (rep.get("summary") or {}).get("phases") or {}, time.monotonic() - g0
        self.tm["grids"] += 1
        for k in ("load", "test", "report"):
            self.tm["grid_" + k] += float(ph.get(k) or 0)
        self.tm["grid_other"] += took - sum(float(ph.get(k) or 0) for k in ("load", "test", "report"))
        if os.environ.get("AUTO_DEBUG"):
            print(f"GRID {label}: {total:,} settings {took:.1f} s {ph}", flush=True)
        return rep, {"base": s, "knobs": knobs}

    def _realism(self, s, knobs):
        """the report's realism mask: each trailing stop's X and Y (a knob's index, or its fixed value) and the quant's own pair"""
        out = []
        for ci, li, x, y in trail_pairs(s):
            kx = next((j for j, k in enumerate(knobs) if k["path"] == ["cases", ci, "legs", li, "trail", "x"]), None)
            ky = next((j for j, k in enumerate(knobs) if k["path"] == ["cases", ci, "legs", li, "trail", "y"]), None)
            if kx is None and ky is None:
                continue
            o = self.orig_trails.get((ci, li), (None, None))
            out.append({"x": [kx, x], "y": [ky, y], "ratio": REAL_RATIO, "orig": [o[0] if o[0] is not None else -1, o[1] if o[1] is not None else -1]})
        return out

    def _accept(self, rep, last, ref):
        """a grid's pick, taken only when it lifts the goals on the ranked days and keeps the unseen days' profit: the most robust of the
        top settings first, else the top score; none → the quant stays as it was"""
        sm = rep["summary"]
        if os.environ.get("AUTO_DEBUG"):
            print(f"DEBUG grid: tested {sm.get('tested')} valid {sm.get('valid')} better-than-now {sm.get('better')} best {bool(sm.get('best'))} robust {bool(sm.get('robust'))}", flush=True)
        cands, seen, bs = [], set(), []
        for b in [sm.get("robust")] + [x for x in rep["top"][:10] if x.get("ok")]:
            if b and tuple(b["combo"]) not in seen:
                seen.add(tuple(b["combo"]))
                bs.append((b, O.apply(last["base"], last["knobs"], b["combo"])))
        for (b, s2), r2 in zip(bs, self.rows([x[1] for x in bs])):
            if os.environ.get("AUTO_DEBUG") and r2 is not None:
                print(f"DEBUG  cand J {self.J(r2, ref):+.4f} rel {[round(x, 3) for x in self.rel(r2, ref).values()]} oos_ok {self.oos_ok(r2, ref, TOL_OOS)} "
                      f"new_fade {self.new_fade(r2, ref)} cyc {r2[self.W]} vs {ref[self.W]} rec {self.recency(r2):.0f} vs {self.recency(ref):.0f}", flush=True)
            if r2 is None or not self.oos_ok(r2, ref, TOL_OOS) or self.new_fade(r2, ref) or not self.corr_ok(r2, ref):
                continue
            j = self.J(r2, ref)
            reach = self.goal_met(r2) and not self.goal_met(ref)       # it reaches the aim (better in every way / the fade gone), the quant had not
            if j > self.MIN_GAIN or (reach and j > -TOL):
                rb = (b.get("robust") or {}).get("score") or 0
                kp = self.keeps_profit(r2) if self.fade_aim else True    # (aiming to remove the fade: keeping the profit comes next)
                cands.append((self.goal_met(r2), kp, rb >= 60, j, s2, r2))   # the aim reached first, then robust (≥ 60), then the number
        if not cands:
            return None
        cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
        return cands[0][4], cands[0][5]

    def _rank(self, ks, imp, skip=()):
        return [k for k in sorted(ks, key=lambda k: -imp.get(tuple(k["path"]), (0,))[0])
                if imp.get(tuple(k["path"]), (0,))[0] > 1e-4 and tuple(k["path"]) not in skip]

    def _tune_round(self, s, ref, imp, scale, budget, tag):
        """the most important numbers (≤ 8) together, then the next ones — each grid taken only when better"""
        ks = self.knobs(s)
        changed, done = False, set()
        for part, share in ((1, 0.8), (2, 0.2)):
            ranked = self._rank(ks, imp, done)
            ex = [k for k in ranked if is_exit_side(k)][:3]
            block = (ex + [k for k in ranked if k not in ex])[:MAX_GRID_KNOBS]
            block = sorted(block, key=lambda k: -imp[tuple(k["path"])][0])
            bud = int(budget * share)
            if not block or bud < 9 or self.left() < 150:
                break
            n = alloc([imp[tuple(k["path"])][0] for k in block], bud, [cap_of(k) for k in block])
            block = block[:len(n)]
            vals = [values_of(k, m, center=imp[tuple(k["path"])][1], scale=scale) for k, m in zip(block, n)]
            if math.prod(len(v) for v in vals) < 2:
                break
            rep, last = self._grid(s, block, vals, f"{tag} · tuning {len(block)} numbers together", final=False)
            done |= {tuple(k["path"]) for k in block}
            got = self._accept(rep, last, ref)
            total = math.prod(len(v) for v in vals)
            if got:
                s, ref = got
                changed = True
                self.note("tune", f"{tag.split(' · ')[-1].capitalize()}: tuned {len(block)} numbers together ({total:,} settings) — better, taken", items=[k["label"] for k in block])
                self.snap(f"{tag.split(' · ')[-1].capitalize()} · tuned", s, ref)
                ks = self.knobs(s)
            else:
                self.note("tune", f"{tag.split(' · ')[-1].capitalize()}: tuned {len(block)} numbers together ({total:,} settings) — nothing better, kept as it was",
                          items=[k["label"] for k in block])
        return s, ref, changed

    def _add_exit(self, s, ref, tag):
        """a better exit (RSI / Super Trend / MACD histogram turning against the trade; a trend starting for a two-sided quant) added with
        OR — kept only when it lifts the goals GAIN_ADD on the ranked days, keeps the unseen days' profit and adds no fade"""
        best, cands = None, [c for c in LN.each(_exits, s, self.lines) if c[0] not in self.exits_done]
        self.say(f"{tag} · trying {len(cands)} better exits")
        qs = [with_exit(s, inds, terms) for name, inds, terms in cands]
        for (name, inds, terms), s2, r in zip(cands, qs, self.rows(qs)):
            if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                continue
            j = self.J(r, ref)
            if j >= GAIN_ADD and (best is None or j > best[0]):
                best = (j, s2, r, name, terms)
        if best is None:
            return s, ref, None
        self.exits_done.add(best[3])
        for t in best[4]:                                          # an exit it chose is not removed again
            self.tabu.add(self.tkey(best[1], 0, "exit", t))
        return best[1], best[2], best[3]

    def _build(self, s, ref):
        """a thin quant built up (forward, step by step): each round every setup of this kind not tried yet is added on its own, the best
        one is kept when it lifts the goals GAIN_ADD on the ranked days, keeps the unseen days' profit, adds no fade and leaves Kelly and the
        worst fall no worse than the quant now — up to MAX_BUILD, one per family (one trend check, one momentum check …)"""
        kind, added, fams = kind_of(s), [], set()
        cands = LN.each(_setups, s, self.lines, kind)
        while cands and len(added) < MAX_BUILD and self.left() > 240:
            todo = [c for c in cands if c[0] not in fams]
            if not todo:
                break
            self.say(f"Building up your {kind.replace('_', ' ')} quant · trying {len(todo)} proven setups (step {len(added) + 1})")
            qs = [with_filter(s, inds, terms) for f, name, inds, terms in todo]
            best = None
            for (f, name, inds, terms), s2, r in zip(todo, qs, self.rows(qs)):
                if os.environ.get("AUTO_DEBUG") and r is not None:
                    print(f"BUILD {name[:50]:50} J {self.J(r, ref):+.3f} oos {self.oos_ok(r, ref, TOL_OOS)} keeps {self.keeps_better(r, self.cur)} "
                          f"fade {self.new_fade(r, ref)} rel {[round(float(x), 2) for x in self.rel(r, ref).values()]}", flush=True)
                # a filter takes trades away, so the unseen days may earn up to 5 % less — only while the ranked days' goals rise ≥ 3 %
                if r is None or not self.oos_ok(r, ref, TOL_OOS) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                    continue
                j = self.J(r, ref)
                if j >= GAIN_ADD and (best is None or j > best[0]):
                    best = (j, s2, r, f, name, terms)
            if best is None:
                break
            _, s, ref, f, name, terms = best
            fams.add(f)
            added.append(name)
            for t in terms:                                         # a setup it chose is not removed again straight away
                self.tabu.add(self.tkey(s, 0, "entry", t))
            cands = LN.each(_setups, s, self.lines, kind)           # (new ids: the indicators it added are in the quant now)
        return s, ref, added

    def _move_lines(self, s, ref):
        """the quant's own indicators on the other price line (owner 2026-12-31: "you can also use the future and combined, whichever brings the
        better output"): all of them, the entry's, the exit's, each alone — the best one kept when it lifts the goals GAIN_ADD on the ranked
        days, keeps the unseen days' profit, adds no fade and leaves Kelly and the worst fall no worse; up to 3 steps"""
        done = []
        while len(done) < 3 and self.lines and len(self.lines) > 1 and self.SECOND_STEP and self.left() > 120:
            cands = LN.moves(s, self.lines, self.focus)
            if not cands:
                break
            self.say(f"Trying your indicators on the index and on its future · {len(cands)} ways")
            best = None
            for (w, q), r in zip(cands, self.rows([q for _, q in cands])):
                if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                    continue
                j = self.J(r, ref)
                if j >= GAIN_ADD and (best is None or j > best[0]):
                    best = (j, q, r, w)
            if best is None:
                break
            _, s, ref, w = best
            done.append(w)
        return s, ref, done

    SECOND_STEP = True                                             # (the Adjustment Research's own paths never touch the entry / exit)

    def _add_second(self, s, ref, tag):
        """the second script (owner 2026-12-16: "only a few conditions, not entirely … a slider 0 to 40 %"): forward, step by step —
        every check of second_setups not tried yet is added on its own, the best is kept when it lifts the goals GAIN_ADD on the ranked days,
        keeps the unseen days' profit, adds no fade and leaves Kelly and the worst fall no worse than the quant now; one per family, as long
        as the quant keeps the share rule (sec_ok) — then the next rounds tune their numbers like the quant's own"""
        from ..session import of as session_of
        sec, added, fams = self.second, [], set()
        sc, pct = sec["script"], int(sec.get("pct", 20))
        opn = session_of(s["index"])["open"]
        while self.left() > 150:
            todo, qs = [], []
            for c in second_setups(s, sec, opn):
                if c[0] in fams or not (self.focus == "both" or self.focus == c[2]):
                    continue
                f, name, side, inds, terms = c
                q = with_filter(s, inds, terms) if side == "entry" else with_exit(s, inds, terms)
                if sec_ok(q, sec):                                  # (the share rule on the quant it would make)
                    todo.append(c)
                    qs.append(q)
            if not todo:
                break
            self.say(f"{tag} · trying {len(todo)} conditions on {sc} (the second script — up to {pct}% of the conditions)")
            best = None
            for (f, name, side, inds, terms), s2, r in zip(todo, qs, self.rows(qs)):
                if r is None or not self.oos_ok(r, ref, TOL_OOS) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                    continue
                j = self.J(r, ref)
                if j >= GAIN_ADD and (best is None or j > best[0]):
                    best = (j, s2, r, f, name, side, terms)
            if best is None:
                break
            _, s, ref, f, name, side, terms = best
            fams.add(f)
            added.append(name)
            for t in terms:                                         # (not removed again straight away)
                self.tabu.add(self.tkey(s, 0, side, t))
        return s, ref, added

    # ── only if needed: a filter, a target ──
    def _add_filter(self, s, ref):
        """one filter from the short list, each at its levels — kept only when it lifts the goals GAIN_ADD on the ranked days and does not
        lower the unseen days' profit"""
        self._tried_add = True
        best, cands = None, LN.each(_filters, s, self.lines)
        self.say(f"Your indicators alone were not enough — trying {len(cands)} filters")
        qs = [with_filter(s, inds, term) for name, inds, term in cands]
        for (name, inds, term), s2, r in zip(cands, qs, self.rows(qs)):
            if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                continue
            j = self.J(r, ref)
            if j >= GAIN_ADD and (best is None or j > best[0]):
                best = (j, s2, r, name)
        if best is None:
            return s, ref, None
        self.note("add", f"Added one filter, because tuning your own indicators did not beat your quant now: {best[3]}", items=[best[3]])
        return best[1], best[2], best[3]

    def _add_target(self, s, ref):
        self._tried_tp = True
        best, cands = None, []
        self.say("Trying a target on the option legs")
        for ci, c in enumerate(s["cases"]):
            for li, g in enumerate(c["legs"]):
                if g.get("tp") or g.get("segment") != "option":
                    continue
                for v in (10, 15, 20, 25, 30, 40, 50, 75, 100):
                    s2 = copy.deepcopy(s)
                    for g2 in s2["cases"][ci]["legs"]:
                        if g2 is s2["cases"][ci]["legs"][li] or (g.get("pair") and g2.get("pair") == g.get("pair")):
                            g2["tp"] = {"unit": "pct", "value": v}
                    cands.append((li, v, s2))
        for (li, v, s2), r in zip(cands, self.rows([x[2] for x in cands])):
            if r is None or not self.oos_ok(r, ref, 0.0) or not self.keeps_better(r, self.cur) or self.new_fade(r, ref):
                continue
            j = self.J(r, ref)
            if j >= GAIN_ADD and (best is None or j > best[0]):
                best = (j, s2, r, f"Leg {li + 1}: take profit at {v}%")
        if best is None:
            return s, ref, None
        self.note("target", f"Added a target, because nothing else beat your quant now: {best[3]}", items=[best[3]])
        return best[1], best[2], best[3]

    # ── the final grid (its ranking is the one shown) and the check ──
    def _final(self, s, imp, extra_paths=()):
        ks = self.knobs(s, with_tp=any(p[-2:] == ["tp", "value"] for p in extra_paths))
        extra = [k for k in ks if k["path"] in [list(p) for p in extra_paths]]
        ranked = [k for k in self._rank(ks, imp) if k not in extra]
        ex = [k for k in ranked if is_exit_side(k)][:2]                 # the exit side keeps its room in the last grid too
        top = (ex + [k for k in ranked if k not in ex])[:max(2, 6 - len(extra))]
        fin = top + extra or ks[:min(4, len(ks))]
        if not fin:
            raise Invalid("This quant has no number the genetic optimization may change (indicator settings, levels, stop loss, trailing)")
        bud = max(9, self.budget - self.used)
        n = alloc([imp.get(tuple(k["path"]), (0.01,))[0] + (0.05 if k in extra else 0) for k in fin], bud, [cap_of(k) for k in fin])
        fin = fin[:len(n)]
        vals = []
        for k, m in zip(fin, n):
            u = unit_of(k["kind"], k["cur"])
            st = None if k["kind"] == "tf" or k in extra else _nice(span_of(k["kind"], k["cur"]) / max(1, m - 1) / 2, u)
            vals.append(values_of(k, m, step=st))
        rep, last = self._grid(s, fin, vals, "Final · finer around the best (the ranking you see)", final=True)
        self.note("fine", f"Final: finer around the best — {math.prod(len(v) for v in vals):,} settings, the ranking below", items=[k["label"] for k in fin])
        return rep, last

    def _verify(self, rep, last):
        """the pick re-run as an ordinary backtest (the full engine, not the sweep): its profit and trades must be the very same"""
        sm = rep["summary"]
        b = sm.get("robust") or sm.get("best")
        if not b:
            return None
        b = sm.get("robust") or next((x for x in rep["top"] if x["combo"] == b["combo"]), None)
        if not b or "all" not in b:
            return None
        q = O.apply(last["base"], last["knobs"], b["combo"])
        tr = [t for t in Run(normalize(q), self.mk, self.lot).run() if not t["illiquid"]]
        p, n = round(sum(t["pnl"] for t in tr), 2), len(tr)
        return {"ok": abs(p - b["all"]["profit"]) < 0.01 and n == b["all"]["trades"], "profit": p, "trades": n}

    def _path(self, name, prune_first, cap, base0):
        """one complete path of rounds (owner 2026-11-27: "the most regression to identify the best … any number of steps"): remove first, or
        tune first — greedy steps depend on where they start, so more than one path is walked and the better end is kept. Each path keeps
        its own notes, journey and memory; it may test `cap` settings in its grids."""
        saved = (self.steps, self.journey, self.tabu, self.exits_done)
        self.steps, self.journey, self.tabu, self.exits_done, self.exits_added = [], [], set(), set(), []
        # (the Adjustment Research starts a path from its ready-made pick, judged against your quant as it is: start_ref / start_label)
        s, ref = copy.deepcopy(base0), (self.start_ref if getattr(self, "start_ref", None) is not None else self.cur)
        self.snap(getattr(self, "start_label", None) or "Your quant now", s, ref)
        built, p_sec = [], [[]]
        start = self.used
        pool, removed_all, back_all, scale, rnd, imp = [], [], [], 1.0, 0, {}
        while rnd < self.MAX_ROUNDS and self.left() > 180:
            rnd += 1
            changed = False
            tag = f"{name} · round {rnd}"
            # structure: backward, then floating forward (the tune-first path removes from its second round on)
            if self.allow["remove"] and (prune_first or rnd > 1):
                self.say(f"{tag} · removing the conditions that give little value")
                s, ref, rem = self._prune(s, ref)
                if rem:
                    changed = True
                    pool += rem
                    removed_all += rem
                    self.note("remove", f"Round {rnd}: removed {len(rem)} condition{'s' if len(rem) > 1 else ''} that gave little value",
                              items=[x["text"] for x in rem])
                    self.snap(f"Round {rnd} · removed {len(rem)}", s, ref)
                if pool and rnd > 1:
                    self.say(f"{tag} · checking whether a removed condition is needed again")
                    s, ref, back = self._readd(s, ref, pool)
                    if back:
                        changed = True
                        back_all += back
                        self.note("readd", f"Round {rnd}: brought back {len(back)} condition{'s' if len(back) > 1 else ''} — needed again after the tuning",
                                  items=[x["text"] for x in back])
                        self.snap(f"Round {rnd} · brought back {len(back)}", s, ref)
            # numbers: feel, then blocks
            avail = cap - (self.used - start)
            if avail < 2000:
                break
            self.say(f"{tag} · feeling each number alone")
            imp = self._feel(s, self.knobs(s), ref, scale) or imp
            s, ref, ch = self._tune_round(s, ref, imp, scale, int(avail * (0.6 if rnd == 1 else 0.4)), f"{tag}")
            changed |= ch
            if rnd == 1 and self.thin and self.left() > 240:        # a thin quant built up — judged against its own tuned numbers
                kind, n_used = self.thin
                self.say(f"{tag} · your quant reads only {n_used} indicators — trying proven setups for {KIND_TXT.get(kind, kind).split(' — ')[0]}")
                s, ref, built = self._build(s, ref)
                head = f"Round 1: your quant reads only {n_used} indicator{'s' if n_used != 1 else ''} and looks like {KIND_TXT.get(kind, kind)}"
                if built:
                    changed = True
                    self.note("build", f"{head} — added {len(built)} proven setup{'s' if len(built) > 1 else ''} that helped (tuned in the next rounds)", items=built)
                    self.snap(f"Round 1 · built up ({len(built)} added)", s, ref)
                else:
                    self.note("build", f"{head} — tried the proven setups for it; none helped on both the ranked and the unseen days")
            if rnd == 1 and self.lines and len(self.lines) > 1 and self.SECOND_STEP:
                s, ref, moved = self._move_lines(s, ref)
                if moved:
                    changed = True
                    self.note("lines", f"Round 1: read on the better price line — {'; '.join(moved)}", items=moved)
                    self.snap("Round 1 · better price line", s, ref)
            if rnd == 1 and self.second and self.SECOND_STEP and self.left() > 200:   # the second script (2026-12-16): a few conditions on it
                s, ref, sec_added = self._add_second(s, ref, tag)
                sc = self.second["script"]
                if sec_added:
                    changed = True
                    self.note("second", f"Round 1: added {len(sec_added)} condition{'s' if len(sec_added) > 1 else ''} on {sc} (the second script) — each kept "
                              "because it helped on both the ranked and the unseen days", items=sec_added)
                    self.snap(f"Round 1 · {sc} ({len(sec_added)} added)", s, ref)
                else:
                    self.note("second", f"Round 1: tried {sc} (the second script) — none of its checks helped on both the ranked and the unseen days, "
                              "so the quant does not read it")
                p_sec[0] = sec_added
            if self.allow["add"] and self.focus != "entry" and self.left() > 150:   # exits matter as much as entries (owner 2026-11-27)
                s, ref, ex = self._add_exit(s, ref, tag)
                if ex:
                    changed = True
                    self.exits_added.append(ex)
                    self.note("exit", f"Round {rnd}: added a better exit — {ex}", items=[ex])
                    self.snap(f"Round {rnd} · better exit", s, ref)
            if not changed:
                if scale <= 0.25:
                    break                                          # nothing better even zoomed in: done
                scale /= 2
                self.note("zoom", f"Round {rnd}: nothing better at this range — zooming in (values closer together)")
        out = {"name": name, "s": s, "ref": ref, "steps": self.steps, "journey": self.journey, "tabu": self.tabu, "exits_done": self.exits_done,
               "exits_added": self.exits_added, "removed_all": removed_all, "back_all": back_all, "imp": imp, "rounds": rnd, "built": built,
               "second_added": p_sec[0]}
        self.steps, self.journey, self.tabu, self.exits_done = saved
        return out

    def _better_end(self, p):
        """how good a path's end is: better than now in every way first, then held up on the unseen days, then the number"""
        r = p["ref"]
        return (self.goal_met(r), self.keeps_profit(r) if self.fade_aim else True, bool(r[O.NF] > 0), p.get("_strict", 0.0), self.J(r, self.cur))

    def run(self):
        base0 = copy.deepcopy(self.job["base"])
        kind, n_used = kind_of(base0), len(used_ids(base0))
        if self.allow["add"] and self.focus != "exit" and n_used <= THIN:
            self.thin = (kind, n_used)
        reserve = max(9, int(self.budget * 0.2))                   # the final grid's share
        paths = [("Remove first", True), ("Tune first", False)] if self.allow["remove"] else [("Tune", False)]
        ends = []
        for i, (name, pf) in enumerate(paths):
            left_b = self.budget - reserve - self.used
            cap = left_b // (len(paths) - i)                        # the paths share the budget (a path that stops early leaves it to the next)
            if cap < 2000 or self.left() < 240:
                break
            ends.append(self._path(name, pf, cap, base0))
        if not ends:
            raise Invalid("Too little budget or time for the genetic optimization — give it more settings")
        if O.STRICT and not self.fade_aim and len(ends) > 1:        # (owner 2026-12-05: the goals in strict order between the paths' ends)
            for e_, sv in zip(ends, O.score(np.array([self.S.judged(e_["ref"]) for e_ in ends]), self.goals, self.tg)):
                e_["_strict"] = float(sv)
        win = max(ends, key=self._better_end)
        s, ref, imp = win["s"], win["ref"], win["imp"]
        self.steps, self.journey, self.tabu, self.exits_done, self.exits_added = win["steps"], win["journey"], win["tabu"], win["exits_done"], win["exits_added"]
        removed_all, back_all, rnd, built = win["removed_all"], win["back_all"], win["rounds"], win["built"]
        if len(ends) > 1:
            f = lambda p: f"{p['name']}: ₹{p['ref'][2 * O.NF]:,.0f} whole period, {('the fade gone' if self.fade_aim else FOCUS_SAY.get(self.job.get('focus'), 'better than now in every way')) if self.goal_met(p['ref']) else ('still fading' if self.fade_aim else 'not there yet')}"   # noqa: E731
            self.steps.insert(0, {"step": "paths", "text": f"Walked {len(ends)} paths and kept the better one — {win['name'].lower()}",
                                  "items": [f(p) for p in ends]})
        # only if still not better than now in every way: a filter, then a target (each re-tuned by the final grid)
        added = tp = None
        extra = []
        if not self.goal_met(ref) and self.allow["add"] and self.focus != "exit" and self.left() > 150:
            n0 = len(s["cases"][0]["entry"]["terms"])
            s, ref, added = self._add_filter(s, ref)
            if added:
                extra += [k["path"] for k in self.knobs(s) if k["path"][:3] == ["cases", 0, "entry"] and k["path"][4] >= n0][:2]
                self.snap("Filter added", s, ref)
        if not self.goal_met(ref) and self.allow["target"] and self.focus != "entry" and self.left() > 150:
            s, ref, tp = self._add_target(s, ref)
            if tp:
                extra += [k["path"] for k in self.knobs(s, with_tp=True) if k["path"][-2:] == ["tp", "value"]]
                self.snap("Target added", s, ref)
        if not added and self.allow["add"]:
            self.note("add", "No indicator added: " + ("tuning your own indicators was enough" if not self._tried_add else
                                                        "none of the short list helped on both the ranked and the unseen days"))
        if not tp and self.allow["target"]:
            self.note("target", "No target added: " + ("not needed" if not self._tried_tp else "a target did not help on both parts"))
        s, dropped = drop_unused(s)
        if dropped:
            self.note("drop", f"Left out {len(dropped)} indicator{'s' if len(dropped) > 1 else ''} nothing reads any more", items=dropped)
        rep, last = self._final(s, imp, extra)
        if self.corr_on:
            self.corr_pick(rep)
        b = rep["summary"].get("robust") or rep["summary"].get("best")
        if b:
            self.snap("Recommended", O.apply(last["base"], last["knobs"], b["combo"]), self.row(O.apply(last["base"], last["knobs"], b["combo"])))
        self.say("Checking the pick as an ordinary backtest")
        ver = self._verify(rep, last)
        if self.corr_on:
            self.corr_block(rep, O.apply(last["base"], last["knobs"], b["combo"]) if b else last["base"])
        for k in last["knobs"]:
            k["orig"] = _orig_of(base0, last["base"], k["path"])
        removed_final = [x["text"] for x in removed_all if x not in back_all]
        rep["auto"] = {"base": last["base"], "knobs": last["knobs"], "nuf": bool(self.nuf), "steps": self.steps, "removed": removed_final, "dropped": dropped,
                       "added": added, "exits": self.exits_added, "target": tp, "budget": self.budget, "tested": self.used, "tested_alone": self.tested, "rounds": rnd,
                       "journey": self.journey, "verified": ver, "changes": _changes(base0, last["base"], last["knobs"]),
                       "mattered": sorted([[k["label"], round(float(imp[tuple(k["path"])][0]), 4), imp[tuple(k["path"])][1], k["cur"]]
                                           for k in self.knobs(last["base"]) if tuple(k["path"]) in imp], key=lambda x: -x[1])[:20]}
        if not b and removed_final:                                 # nothing better in every way — the simpler quant (same result) is still offered
            r_s = self.row(s)
            if r_s is not None:
                f = lambda part, k: round(float(r_s[part * O.NF + O.FIELDS.index(k)]), 2)          # noqa: E731
                rep["auto"]["simplified"] = {"base": s, "profit": f(2, "profit"), "max_dd": f(2, "max_dd"), "kelly": f(2, "kelly"), "trades": int(r_s[2 * O.NF + 1]),
                                             "oos_profit": f(1, "profit"), "conds": self.journey[-1]["conds"] if self.journey else None}
        rep["auto"]["direction"] = direction(base0)
        rep["auto"]["kind"], rep["auto"]["kind_text"], rep["auto"]["built"] = kind, KIND_TXT.get(kind, kind), built
        rep["auto"]["second_added"] = win.get("second_added") or []
        rep["auto"]["aim"] = "fade" if self.fade_aim else "better"
        rep["auto"]["focus"], rep["auto"]["must"] = self.job.get("focus"), self.must
        rep["auto"]["tf_rule"] = self.tf_rule
        rep["summary"]["auto_phases"] = {"load": round(self.load_s, 1), "total": round(time.monotonic() - self.t0, 1), "budget": self.budget,
                                         **{k: round(v, 1) for k, v in self.tm.items()}, "quick_n": self.tested}
        rep["summary"]["tested_all"] = self.used
        return rep


_SM = {}
CORE_MB = 500e6                 # the memory one forked core grows to (its quick tests' indicators and runs; O622 saw ~0.5 – 0.8 GB with shared pages)
KEEP_MB = 3.0e9                 # left free when forking: room for a normal backtest beside the run (one took 2.4 GB, O623)
LOW_MB = 1.5e9                  # below this free, the cores are forked again from what is free (a backtest started beside the run)


def _helper_init():
    """a forked core offers itself first to the kernel when the memory runs out — the run notices and goes on with fewer cores"""
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except OSError:
        pass


def _mem_free():
    """bytes the engine's container can still give (its limit minus the memory its processes hold; file cache does not count), or None"""
    try:
        lim = open("/sys/fs/cgroup/memory.max").read().strip()
        lim = int(lim) if lim != "max" else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        anon = O.mem_used()
        return lim - anon
    except (OSError, ValueError, KeyError):
        return None


def _row_task(n):
    """one quant's row in a forked core of the smart optimizer (Smart.rows) — the core keeps only a small indicator cache: its quick tests'
    indicators are mostly new and used once, and every core's own cache is memory the others cannot share"""
    sm = _SM["sm"]
    sm.S.cache.LIMIT = 30e6
    return sm._row_n(n)


def _orig_of(base0, s, path):
    """the value at a path of the final quant in the quant as it is now — matched by the indicator's id or the condition's words"""
    try:
        if path[0] == "indicators":
            iid = s["indicators"][path[1]]["id"]
            j = next((i for i, x in enumerate(base0["indicators"]) if x["id"] == iid), None)
            return None if j is None else O._at(base0, ["indicators", j, *path[2:]])
        if path[0] == "cases" and path[2] in ("entry", "exit"):
            t = s["cases"][path[1]][path[2]]["terms"][path[4]]
            words = term_text(s, {**t, path[5]: {"num": 0}})
            for t0 in (base0["cases"][path[1]].get(path[2]) or {}).get("terms") or []:
                if term_text(base0, {**t0, path[5]: {"num": 0}}) == words:
                    return O._at(t0, path[5:])
            return None
        return O._at(base0, path)
    except (KeyError, IndexError, TypeError):
        return None


def _changes(base0, s, knobs):
    """the numbers an earlier step changed (fixed in the final ranking): [label, path, old, new], shown above the final numbers' rows"""
    out = []
    fixed = {tuple(k["path"]) for k in knobs}
    for k in knobs_of(s, with_tp=True):
        if tuple(k["path"]) in fixed:
            continue
        o = _orig_of(base0, s, k["path"])
        if o is not None and _r(o) != _r(k["cur"]):
            out.append({"label": k["label"], "path": k["path"], "old": o, "new": k["cur"]})
    return out


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, say=None):
    sm = Smart(job, market, lot, progress, seconds, cores, keep, say)
    try:
        return sm.run()
    except Paused:
        save_journal(job.get("_run_id"), sm._jr)                  # owner 2026-12-05: Resume replays it and carries on
        raise Paused(sm.used + sm.tested) from None
    finally:
        sm.close()


# ── pause (owner 2026-12-05: "a pause button for all the optimizations, restart from the pause … must not affect the quality") ──
# The genetic optimization decides only from the rows and grid reports it receives (no random numbers): its journal keeps every one of them
# by the exact quant / grid asked for; Resume runs it again from the start with each answer taken from the journal — the same decisions, in
# seconds, up to the pause — then it carries on. The genetic mutation's final steps use the same journal.
def journal_path(run_id):
    from .sweep import work_dir
    return os.path.join(work_dir(), f"smart_run{run_id}.journal")


def save_journal(run_id, jr):
    import pickle
    import zlib
    if not run_id or not jr or not (jr["rows"] or jr["grids"]):
        return
    p = journal_path(run_id)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "wb") as f:
        f.write(zlib.compress(pickle.dumps(jr, protocol=pickle.HIGHEST_PROTOCOL), 3))
    os.replace(p + ".tmp", p)


def load_journal(run_id):
    import pickle
    import zlib
    try:
        with open(journal_path(run_id), "rb") as f:
            return pickle.loads(zlib.decompress(f.read()))           # (written by this engine for this run only)
    except (OSError, ValueError, EOFError, zlib.error, pickle.UnpicklingError):
        return None


def _jkey(x):
    import hashlib
    import json
    return hashlib.sha1(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()


def warm_need(base):
    """the longest warm-up any value it may try needs (the Market is loaded once for every step)"""
    from .indicators import warmup_days
    ks = knobs_of(base)
    wide = [{"path": k["path"], "values": [60] if k["kind"] == "tf" else [2 * max(values_of(k, 41))] if k["kind"] == "int" else [k["cur"]]}
            for k in ks if k["path"][0] == "indicators"]
    need = O.max_warm(base, wide)
    for _, inds, _ in _filters(base):
        for x in inds:
            try:
                need = max(need, warmup_days({**x, "tf": 1}))
            except (KeyError, ValueError, TypeError):
                pass
    return need
