"""The Rust core (lens/core → liblens_core.so): the engine's hot loops at compiled speed, giving the Python engine's numbers bit for bit
(owner 2026-11-26: "extreme speed with absolute accuracy … move the most time-taking part to Rust").

  · indicators.py hands its recursive loops here (EMA / Wilder smoothing, Super Trend, Fisher, Half Trend, Chandelier, Parabolic SAR,
    Heikin Ashi, VWAP); the numpy parts (windows, the seed mean) stay numpy so their rounding is numpy's own
  · sim.Run.manage — a trade's minutes: stops, trailing, targets, Exit when, adjustments, re-entries — runs in the kernel; opening a leg
    (the strike pick) stays in Python and is asked for through a callback
  · the optimizer's whole run (Run(lean=True).run: the day loop, the entry search, positional days, the lean record) runs in the kernel
    too (lc_run) — Python only opens legs (the pick is memoized) and rolls a held leg to its next day
  · the Python engine stays the reference: LENS_CORE=0 runs everything in Python, and the tests run both and compare every trade.
    The library is loaded with ctypes (plain C functions, no Python headers): built by the backend image's builder stage, /opt/lens
"""
import ctypes as C
import os
import weakref
from bisect import bisect_right

import numpy as np

VERSION = 46                                    # 46: a closing adjustment read one step after a leg closed · adjustments opened at once (kern.rs, 2027-01-01) · 45: a premium's strike counted from the cheap end + last N candles = the N before this one (pick.rs, indv.rs, 2027-01-01) · 44: Upstox, a third live vendor (live.rs, 2027-01-01) · 43: a trade held overnight is read at the new day's first price (sim.Run.held_step, 2026-12-31) · 42: Quantman's four steps a minute (sim.Run.ticks, 2026-12-31) · 41: MFI without volume has no value (indv.rs, 2026-12-31) · 40: the non-correlated finder's correlation, day by day and week by week, on the fast engine (gm.rs corr_max, 2026-12-30) · 39: the genetic mutation of a quant whose Exit when reads a leg (minutes from entry, profit % …) on the fast engine (sweep.rs Mix, lc_gm_mix, 2026-12-30) · 38: a Signal beside a leg's number in one condition — read as a condition, so the sweep / the mutation can vary and name it (kern.rs Node::Bit, 2026-12-27) · 37: the fade on the unseen days (gm.rs Fit.nuf, lc_gm_new flag 16, 2026-12-27) · 36: the genetic mutation's ticked conditions (gm.rs Fit.must, lc_gm_must, 2026-12-27) · 35: the indicators’ candles worked out in Rust (indv.rs), a one-interval condition answered once a candle, the mutation’s trade limit (2026-12-26) · 34: the manual grid — trades remembered across an adjustment's changing condition, conditions joined where they are read, the variants a value a candle (sweep.rs, kern.rs Case.asked, 2026-12-25) · 33: the Premium Finder's market scan + trade-leg tracking (prem.rs, 2026-12-24) · 32: a touched adjustment — a leg's profit / loss / price read at the minute's low / high (kern.rs Cond kind 3, cond_touch; sim.touches, 2026-12-24) · 31: an adjustment's gate + switched-off terms (the adjustment mutation on Rust, kern.rs Adj.gate, ops 9 / 10, 2026-12-19) · 30: the profit-funded compounder with de-compounding (comp.rs FAcct, the ladder; 2026-12-18) · 29: the compound account's Kelly from its winning / losing days (scale-free, 2026-12-18) · 28: the compound strategy v2 (Math, days ago, the P&L as the source, Kelly / changes; the research's library bitsets + genomes, lc_comp_lib / lc_comp_gen, 2026-12-18) · 27: the compound strategy (comp.rs lc_comp — indicators on the account's curve, the rails; the compound research, 2026-12-18) · 26: the portfolio manager's shared capital + batch evaluation (pf.rs lc_pf_batch, 2026-12-17) · 25: the portfolio manager's lot search (pf.rs, lc_pf_eval / lc_pf_search, 2026-12-17) · 24: the genetic mutation's second-script share rule (the catalogue's pct, own, adjustments, gene + own-term flags, gmsearch.rs Br::ok, 2026-12-16) · 23: Lens Live — the delay histogram for the feeds' minute log (lc_bars_hist, 2026-12-15) · 22: Lens Live — one leg squared off by you (live event kind 5, reason 10, 2026-12-14) · 21: the genetic mutation's realistic trailing = auto's numbers, passed per pair (2026-12-14) · 20: the non-correlated finder (the genetic mutation's correlation with reference quants, lc_gm_new, 2026-12-13) · 19: Lens Live — the kernel's stops from the tick watcher's events (lc_live_events, 2026-12-11) · 18: Lens Live — the primary / backup merged stream + the tick stop watcher (live.rs, 2026-12-11) · 17: Lens Live — Dhan decode + the live bar builder (live.rs, 2026-12-10) · 16: the template maker (tpl.rs, 2026-12-10) · 15: the genetic mutation pauses and carries on (its journal, 2026-12-05) · 14: the next-gen genetic mutation (formulas, learning, validation — round 67) · 10: minutes from entry / exit are clock minutes (lc_set_days, 2026-11-29)
                                                # 11: Quantman's minute walk (a PE low first, leg row 34) + an MCX step kept (2026-12-02)
                                                # 12: the genetic mutation's evaluator (gm.rs, lc_gm_*; round 66)
LF, CAP, NBY = 36, 2048, 64                     # a leg row's numbers · legs a trade can have · leg numbers
ABSENT, NONE = 2.0, 0.0                          # a leg's "wait": not set · None (1 / −1 as in sim.reenter)
REASON_CODE = {"stop loss": 1.0, "trailing stop loss": 2.0, "take profit": 3.0, "squared off by you": 10.0}
WORDS = {1: "stop loss", 2: "trailing stop loss", 3: "take profit", 5: "exit condition", 6: "transaction stop loss",
         7: "transaction take profit", 8: "daily stop loss", 9: "daily take profit", 10: "squared off by you"}
OPS = {"above": 0, "below": 1, "at_or_above": 2, "at_or_below": 3, "equal": 4, "is_true": 5, "is_false": 6,
       "crosses_above": 7, "crosses_below": 8}
MATH = {"+": 0, "-": 1, "*": 2}                  # anything else divides (sim.Run.sval)
UNIT = {"pct": 0, "rs": 1, "pts": 2}
MAX_NODES = 60
BIG = 1.0e12                                     # a leg whose expiry is after the data (sim.close_plan: the end of the test)


class Unsupported(Exception):
    """this quant needs something the kernel does not take — the Python engine runs it"""


def set_days(mk):
    """each run day's calendar date for the Rust side's clock minutes (minutes from entry / exit) — kept while the same market runs"""
    key = (id(mk), len(mk.days))
    if _DAYS.get("key") != key and LIB is not None:
        a = np.array([d.toordinal() for d in mk.days], np.int64)
        _DAYS.update(key=key, a=a)
        LIB.lc_set_days(_addr(a), len(a))


_DAYS = {}


def _addr(a):
    return a.__array_interface__["data"][0]


def _load():
    if os.environ.get("LENS_CORE", "1") == "0":
        return None
    try:
        lib = C.CDLL(os.environ.get("LENS_CORE_LIB", "/opt/lens/liblens_core.so"))
        lib.lc_version.restype = C.c_int
        if lib.lc_version() != VERSION:
            return None
    except (OSError, AttributeError):
        return None
    p, z, i64, d, i = C.c_void_p, C.c_size_t, C.c_int64, C.c_double, C.c_int
    sig = {"lc_ema": [p, z, i64, d, d, p], "lc_supertrend": [p, p, p, p, z, p, p], "lc_fisher": [p, p, p, z, p],
           "lc_halftrend": [p] * 8 + [z, p, p, p, p], "lc_chandelier": [p, p, p, p, z, p, p, p], "lc_psar": [p, p, p, z, d, d, d, p, p],
           "lc_ha_open": [p, p, p, z, p], "lc_vwap": [p, p, z, z, p]}
    for name, args in sig.items():
        f = getattr(lib, name)
        f.argtypes, f.restype = args, None
    lib.lc_live_events.argtypes, lib.lc_live_events.restype = [p, i64], i64
    lib.lc_round.argtypes, lib.lc_round.restype = [d, i], d
    pf = [z, z, p, p, p, p, p, p, p, z, p, p, p, i]             # the portfolio manager (pf.rs): the base matrices + sides, the rules, the goal
    lib.lc_pf_eval.argtypes, lib.lc_pf_eval.restype = pf + [z, p, p], i
    lib.lc_pf_search.argtypes, lib.lc_pf_search.restype = pf + [z, z, z, C.c_uint64, z, p, p], i
    lib.lc_pf_batch.argtypes, lib.lc_pf_batch.restype = pf + [z, p, z, z, p], i
    lib.lc_comp.argtypes, lib.lc_comp.restype = [p, p, z, p, p, p, z, z, p, p, p, z, z, d, z, p, p, p, p, z, p, p, p], i
    lib.lc_comp_lib.argtypes, lib.lc_comp_lib.restype = [p, z, p, z, z, p, p, z, z, d, d, z, p], i
    lib.lc_comp_gen.argtypes, lib.lc_comp_gen.restype = [p, z, z, z, p, z, p, p, p, z, z, p, p, p, p, z, p, z, p, p, p], i
    lib.lc_on_tick.argtypes, lib.lc_on_tick.restype = [d, i], d
    lib.lc_floordiv.argtypes, lib.lc_floordiv.restype = [d, d], d
    lib.lc_manage.argtypes = [p, z, p, z, p, p, z, z, p, z, p, p, z, i64, i64, i64, d, i, i, i, d, i64, CB, p, i64, i64, i, i64]
    lib.lc_manage.restype = i
    lib.lc_run.argtypes = [p, z, p, p, p, p, p, p, z, CB, p, p, p, p, p, z, p]
    lib.lc_run.restype = i
    lib.lc_set_days.argtypes, lib.lc_set_days.restype = [p, z], None
    lib.lc_ltp_rows.argtypes, lib.lc_ltp_rows.restype = [p, z, z, z, z, p], None
    lib.lc_prem_scan.argtypes, lib.lc_prem_scan.restype = [p, p, z, z, p, p, z, d, d, p, z, d, i64, d, p, p, i], i
    lib.lc_prem_leg.argtypes, lib.lc_prem_leg.restype = [p, z, z, p, p, z, z, d, d, p], i
    lib.lc_with_carry.argtypes, lib.lc_with_carry.restype = [p, p, z, i, i, p], None
    lib.lc_row.argtypes, lib.lc_row.restype = [p, p, z, p, z, p, z], i64
    lib.lc_np_sum.argtypes, lib.lc_np_sum.restype = [p, z], d
    lib.lc_fsum.argtypes, lib.lc_fsum.restype = [p, z], d
    lib.lc_term.argtypes, lib.lc_term.restype = [p, z, p, z, z, i, p], i
    lib.lc_combine.argtypes, lib.lc_combine.restype = [p, z, p, z, p], None
    return lib


CB = C.CFUNCTYPE(C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)     # kern.rs Cb
LIB = _load()


def on():
    return LIB is not None


# ── indicators: out arrays come in filled with NaN ──
def _f(x):
    return np.ascontiguousarray(x, dtype=np.float64)


def ema(x, n, a, seed, out):
    x = _f(x)
    LIB.lc_ema(_addr(x), len(x), int(n), float(a), float(seed), _addr(out))


def supertrend(c, ub, lb, atr, st, dirn):
    c, ub, lb, atr = _f(c), _f(ub), _f(lb), _f(atr)
    LIB.lc_supertrend(_addr(c), _addr(ub), _addr(lb), _addr(atr), len(c), _addr(st), _addr(dirn))


def fisher(hl2, hi, lo, fish):
    hl2, hi, lo = _f(hl2), _f(hi), _f(lo)
    LIB.lc_fisher(_addr(hl2), _addr(hi), _addr(lo), len(hl2), _addr(fish))


def halftrend(h, l, c, hp, lp, hma, lma, dev, ht, dirn, hi, lo):
    a = [_f(x) for x in (h, l, c, hp, lp, hma, lma, dev)]
    LIB.lc_halftrend(*[_addr(x) for x in a], len(a[0]), _addr(ht), _addr(dirn), _addr(hi), _addr(lo))


def chandelier(c, hh, ll, atr, ls, ss, dirn):
    c, hh, ll, atr = _f(c), _f(hh), _f(ll), _f(atr)
    LIB.lc_chandelier(_addr(c), _addr(hh), _addr(ll), _addr(atr), len(c), _addr(ls), _addr(ss), _addr(dirn))


def psar(h, l, c, start, inc, mx, out, dirn):
    h, l, c = _f(h), _f(l), _f(c)
    LIB.lc_psar(_addr(h), _addr(l), _addr(c), len(c), float(start), float(inc), float(mx), _addr(out), _addr(dirn))


def ha_open(o, c, hc, ho):
    o, c, hc = _f(o), _f(c), _f(hc)
    LIB.lc_ha_open(_addr(o), _addr(c), _addr(hc), len(hc), _addr(ho))


def vwap(tp, v, nb, out):
    tp, v = _f(tp), _f(v)
    LIB.lc_vwap(_addr(tp), _addr(v), len(tp), int(nb), _addr(out))


def ltp_rows(closes, out):
    """sim.ltp_rows on a (strikes, minutes) float32 view of a chain's closes"""
    LIB.lc_ltp_rows(_addr(closes), closes.shape[0], closes.strides[0] // 4, closes.strides[1] // 4, closes.shape[1], _addr(out))


PREM_HB, PREM_TRK = 64, 14                         # prem.rs HB / TRK
PREM_F = 5 + PREM_HB + 2 * PREM_TRK + 2            # prem.rs F: the numbers kept per group


def prem_scan(chain, strikes, spot, fut, cp, step, lot, bands, half, off_max, stuck, acc_a, acc_b=None):
    """one day · one expiry · one side of the chain → added into acc_a (and acc_b) — prem.rs lc_prem_scan"""
    chain = np.ascontiguousarray(chain, np.float32)
    strikes, bands = np.ascontiguousarray(strikes, np.float64), np.ascontiguousarray(bands, np.float64)
    spot = np.ascontiguousarray(spot, np.float64)
    fut = None if fut is None else np.ascontiguousarray(fut, np.float64)
    st = LIB.lc_prem_scan(_addr(chain), _addr(strikes), chain.shape[0], chain.shape[2], _addr(spot), None if fut is None else _addr(fut),
                          int(cp), float(step), float(lot), _addr(bands), len(bands), float(half), int(off_max), float(stuck),
                          _addr(acc_a), None if acc_b is None else _addr(acc_b), int(acc_b is not None))
    if st != 0:
        raise ValueError(f"prem_scan status {st}")


def prem_leg(close, spot, fut, m0, m1, cp_sign, stuck):
    """one trade leg's held minutes → (2 · PREM_TRK) tracking sums against the index and the futures — prem.rs lc_prem_leg"""
    out = np.zeros(2 * PREM_TRK, np.float64)
    spot = np.ascontiguousarray(spot, np.float64)
    fut = None if fut is None else np.ascontiguousarray(fut, np.float64)
    st = LIB.lc_prem_leg(_addr(close), close.strides[0] // 4, close.shape[0], _addr(spot), None if fut is None else _addr(fut),
                         int(m0), int(m1), float(cp_sign), float(stuck), _addr(out))
    return out if st == 0 else None


def with_carry(today, yday, ci, always, out):
    yday = _f(yday)
    LIB.lc_with_carry(_addr(today), _addr(yday), len(today), int(ci), int(bool(always)), _addr(out))


# ── conditions as bits (round 66: the optimizer's runs — sim.Run.cond_b) ──
def term_bits(op, a, b, m):
    """sim.Run._term on the core (cond.rs: numpy's element-wise rules, crosses against the minute before) → m minutes as bits (bit i of word
    i // 64), or None when an operand is not a float64 array of m minutes or a number (numpy then compares it — a float32 price is compared
    in float32, NEP 50)"""
    nodes, ptrs, keep = [], [], []
    for x in (a, b):
        if isinstance(x, (bool, np.bool_)) or (isinstance(x, np.ndarray) and x.ndim and x.dtype != np.float64):
            return None
        if np.ndim(x) == 0:
            if isinstance(x, np.generic) and x.dtype != np.float64:
                return None
            nodes += [1, 1, float(x)]
        else:
            if x.shape != (m,):
                return None
            x = np.ascontiguousarray(x)
            keep.append(x)
            ptrs.append(x.__array_interface__["data"][0])
            nodes += [1, 2, len(ptrs) - 1]
    td = np.array([OPS[op]] + nodes, np.float64)
    pa = np.array(ptrs or [0], np.uint64)
    w = np.empty((m + 63) // 64, np.uint64)
    st = LIB.lc_term(_addr(td), len(td), _addr(pa), len(ptrs), m, 0, _addr(w))
    if st != 0:
        raise RuntimeError(f"the condition core stopped ({st})")
    return w


def combine_bits(ws, joins):
    """terms' bits read left to right (AND / OR as they come — sim.Run.cond)"""
    if len(ws) == 1:
        return ws[0]
    out = np.empty(len(ws[0]), np.uint64)
    tw = np.array([_addr(w) for w in ws], np.uint64)
    js = np.array([0 if j == "AND" else 1 for j in joins], np.uint8)
    LIB.lc_combine(_addr(tw), len(ws), _addr(js), len(out), _addr(out))
    return out


def pack_bits(b, m):
    """a bool array of m minutes → bits (the Rust condition's layout)"""
    w = np.zeros(((m + 63) // 64) * 8, np.uint8)
    pk = np.packbits(np.asarray(b, bool), bitorder="little")
    w[:len(pk)] = pk
    return w.view(np.uint64)


def unpack_bits(w, m):
    return np.unpackbits(np.asarray(w, np.uint64).view(np.uint8), bitorder="little", count=m).astype(bool)


def row(di, pnl, spec):
    """optimise.Search.row on the core (stats.rs): the result numbers of a setting's counted trades"""
    di, pnl = np.ascontiguousarray(di, dtype=np.int32), _f(pnl)
    width = 11 * (3 + (8 if spec[3] else 0) + 2) + 2 * int(spec[10])
    out = np.empty(width)
    n = LIB.lc_row(_addr(di), _addr(pnl), len(pnl), _addr(spec), len(spec), _addr(out), width)
    if n != width:
        raise RuntimeError(f"the engine core's row stopped ({n})")
    return out


# ── the indicators' numpy steps (core/src/npx.rs, round 59: "Rust as much as possible, Python the backup") — numpy's own numbers ──
_NPX = False


def _npx_sigs():
    global _NPX
    if _NPX:
        return
    p, z, i = C.c_void_p, C.c_size_t, C.c_int
    LIB.lc_bars.argtypes, LIB.lc_bars.restype = [p, z, z, z, z, p], i
    LIB.lc_to_minutes.argtypes, LIB.lc_to_minutes.restype = [p, z, z, z, p], None
    LIB.lc_sma.argtypes, LIB.lc_sma.restype = [p, z, z, p], None
    LIB.lc_window.argtypes, LIB.lc_window.restype = [p, z, z, i, p], None
    _NPX = True


def bars(base, tf):
    """indicators._bars on the core: (D, N, F) float32 minutes → {field: D · nb float64}, nb"""
    _npx_sigs()
    b = np.ascontiguousarray(base, dtype=np.float32)
    D, N, F = b.shape
    nb = -(-N // tf)
    names = ["open", "high", "low", "close"] + (["volume"] if F > 4 else []) + (["oi"] if F > 5 else [])
    out = np.empty((len(names), D * nb))
    if LIB.lc_bars(_addr(b), D, N, F, int(tf), _addr(out)) != 0:
        raise RuntimeError("the engine core's candles")
    return {k: out[i] for i, k in enumerate(names)}, nb


def to_minutes(v, D, N, tf):
    _npx_sigs()
    v = _f(v)
    out = np.empty(D * N)
    LIB.lc_to_minutes(_addr(v), D, N, int(tf), _addr(out))
    return out


def sma(x, n):
    _npx_sigs()
    x = _f(x)
    out = np.empty(len(x))
    LIB.lc_sma(_addr(x), len(x), int(n), _addr(out))
    return out


WINDOW = {"max": 0, "min": 1, "sum": 2, "std": 3, "mean": 4, "mad": 5, "argmax_new": 6, "argmin_new": 7}


def window(x, n, kind):
    """a function of each window of the last n points (NaN before the first full one)"""
    _npx_sigs()
    x = _f(x)
    out = np.empty(len(x))
    LIB.lc_window(_addr(x), len(x), int(n), WINDOW[kind], _addr(out))
    return out


# ── whole indicators, many variants at once on threads (core/src/indv.rs, 2026-12-26: "move the indicator work to Rust") ──
# type → (its number there, its settings in order; a choice as its place in indicators.CHOICES)
IV = {"sma": (1, ("period",)), "ema": (2, ("period",)), "rsi": (3, ("period",)), "macd": (4, ("fast", "slow", "signal")), "atr": (5, ("period", "smoothing")),
      "supertrend": (6, ("period", "multiplier")), "adx": (7, ("di_length", "adx_smoothing")), "bollinger": (8, ("period", "deviation")),
      "keltner": (9, ("length", "multiplier", "atr_length")), "stochastic": (10, ("k_period", "k_smooth", "d_period")),
      "stoch_rsi": (11, ("rsi_period", "stoch_period", "k_smooth", "d_period")), "cci": (12, ("period",)), "williams_r": (13, ("period",)),
      "roc": (14, ("period",)), "momentum": (15, ("period",)), "donchian": (16, ("period", "lag")), "mrc": (17, ("period", "filter", "inner", "outer")),
      "tii": (18, ("major", "minor")), "aroon": (19, ("period",)), "ichimoku": (20, ("conversion", "base", "span", "displacement")),
      "chandelier": (21, ("period", "multiplier", "use_close")), "halftrend": (22, ("amplitude", "deviation")), "psar": (23, ("start", "increment", "maximum")),
      "mfi": (24, ("period",)), "fisher": (25, ("period",)), "lastn": (26, ("period",))}
_IV_INT = ("period", "fast", "slow", "signal", "di_length", "adx_smoothing", "length", "atr_length", "k_period", "k_smooth", "d_period", "rsi_period",
           "stoch_period", "major", "minor", "conversion", "base", "span", "displacement", "amplitude")
_IVS = False


class Vars:
    """the candles of one source (indicators.bars' fields) on the core, and any indicator's variants worked out from them"""

    def __init__(self, b, cap=600e6):
        global _IVS
        if not _IVS:
            p, z, i = C.c_void_p, C.c_size_t, C.c_int
            LIB.lc_iv_new.argtypes, LIB.lc_iv_new.restype = [p, z, z], p
            LIB.lc_iv_free.argtypes, LIB.lc_iv_free.restype = [p], None
            LIB.lc_iv_run.argtypes, LIB.lc_iv_run.restype = [p, i, p, z, z, p, z, p, z], i
            _IVS = True
        f = [np.ascontiguousarray(b[k], np.float64) if k in b else None for k in ("open", "high", "low", "close", "volume")]
        at = np.array([_addr(x) if x is not None else 0 for x in f], np.uint64)
        self.n = len(b["close"])
        self.h = LIB.lc_iv_new(_addr(at), self.n, int(cap))          # (the core keeps its own copy)

    def run(self, typ, params, outs, arrs, threads=1):
        """params = each variant's settings (with the defaults), outs = [(the output's place in the catalogue, candles back)], arrs = the
        address of each variant's array for each output → True, or False when the core does not work this one out (Python does)"""
        kind, names = IV[typ]
        ch = {"smoothing": ("wilder", "sma", "ema"), "lag": ("no", "yes"), "filter": ("rma", "sma", "ema"), "use_close": ("no", "yes")}
        try:
            pa = np.array([[ch[k].index(q[k]) if k in ch else int(q[k]) if k in _IV_INT else float(q[k]) for k in names] for q in params], np.float64)
        except (ValueError, TypeError, KeyError):
            return False                                             # a choice / number only Python knows
        oa, aa = np.array(outs, np.int64).reshape(-1), np.array(arrs, np.uint64)
        r = LIB.lc_iv_run(self.h, kind, _addr(pa), len(pa), len(names), _addr(oa), len(outs), _addr(aa), int(threads))
        if r not in (0, -4):
            raise RuntimeError(f"the engine core's {typ} (status {r})")
        return r == 0

    def __del__(self):
        if getattr(self, "h", None):
            LIB.lc_iv_free(self.h)
            self.h = None


# ── the template maker (core/src/tpl.rs, 2026-12-10): the calls are made by tplmake.py ──
_TPL = False


def tpl_sigs():
    global _TPL
    if _TPL:
        return
    p, z, i64, d, i = C.c_void_p, C.c_size_t, C.c_int64, C.c_double, C.c_int
    LIB.lc_tpl_base.argtypes, LIB.lc_tpl_base.restype = [p, z, z, p, z, i64, i, p, z, d, p], i
    LIB.lc_tpl_stats.argtypes, LIB.lc_tpl_stats.restype = [p, z, z, p, z, z, p, z, i64, i64, i, p, d, i, p, p, z], i
    LIB.lc_tpl_overlap.argtypes, LIB.lc_tpl_overlap.restype = [p, z, z, p, p, z], i
    LIB.lc_tpl_eps.argtypes, LIB.lc_tpl_eps.restype = [p, z, z, p, z, z, p, z, i64, i64, i, p, p, z], i64
    LIB.lc_tpl_compose.argtypes, LIB.lc_tpl_compose.restype = [p, z, z, p, z, z, p, z, i64, i64, i, p, d, i, p, p, p, p, p, p, p, z, p, p, p, z], i64
    LIB.lc_tpl_exit_eval.argtypes, LIB.lc_tpl_exit_eval.restype = [p, z, z, p, z, z, p, z, i64, i, p, z, d, i, d, p, p, z, p, z], i
    LIB.lc_tpl_setstats.argtypes, LIB.lc_tpl_setstats.restype = [p, z, p, z, z, p, z, i64, i64, i, p, d, i, p, p, p, z, p, z, p, z], i
    LIB.lc_tpl_exits.argtypes, LIB.lc_tpl_exits.restype = [p, z, z, p, z, z, p, z, i64, i, p, z, d, i, p, p, p, p, p, p, p, z], i64
    _TPL = True


# ── the optimizer report on every core (core/src/rep.rs, round 57): numpy's own numbers, worked out on THREADS threads ──
THREADS = 1                                      # optimise.run sets it to the search's cores (the answer does not depend on it)
_REP = False


def _rep_sigs():
    global _REP
    if _REP:
        return
    p, z, i = C.c_void_p, C.c_size_t, C.c_int
    LIB.lc_pct.argtypes, LIB.lc_pct.restype = [p, z, p, z], i
    LIB.lc_argsort.argtypes, LIB.lc_argsort.restype = [p, z, p, z], i
    LIB.lc_strict.argtypes, LIB.lc_strict.restype = [p, z, z, p, C.c_double, p], i   # (the goals in strict order, 2026-12-05)
    LIB.lc_plateau.argtypes, LIB.lc_plateau.restype = [p, z, p, z, p, p, z], i
    LIB.lc_cons.argtypes, LIB.lc_cons.restype = [p, p, z, z, p, p, z], i
    LIB.lc_pbo.argtypes, LIB.lc_pbo.restype = [p, p, z, z, p, p, z, p, z], i
    _REP = True


def _ok(st, what):
    if st != 0:
        raise RuntimeError(f"the engine core's {what} stopped ({st})")


def pct(x):
    """optimise.pct: each value's standing 0 – 1, ties sharing their average place"""
    _rep_sigs()
    x = _f(x)
    out = np.empty(len(x))
    _ok(LIB.lc_pct(_addr(x), len(x), _addr(out), THREADS), "pct")
    return out


def argsort(x):
    """np.argsort(x, kind="stable")"""
    _rep_sigs()
    x = _f(x)
    out = np.empty(len(x), np.int64)
    _ok(LIB.lc_argsort(_addr(x), len(x), _addr(out), THREADS), "argsort")
    return out


def strict_place(xcols, sh, band):
    """optimise.score_strict's places: xcols = the goals' columns (signed, non-finite → −inf), sh = the Sharpe → each setting's place"""
    _rep_sigs()
    x = np.ascontiguousarray(np.concatenate([np.asarray(c, np.float64) for c in xcols]))
    sh = _f(sh)
    out = np.empty(len(sh))
    _ok(LIB.lc_strict(_addr(x), len(sh), len(xcols), _addr(sh), float(band), _addr(out)), "strict order")
    return out


def plateau(combos, sizes, rv):
    """Search.robustness's plateau of the settings with enough trades (combos n × K), or None when the grid is too large for it"""
    _rep_sigs()
    cb = np.ascontiguousarray(combos, dtype=np.int32)
    sz, rv = np.array(sizes, np.int64), _f(rv)
    out = np.empty(len(rv))
    st = LIB.lc_plateau(_addr(cb), len(rv), _addr(sz), len(sz), _addr(rv), _addr(out), THREADS)
    if st == -1:
        return None
    _ok(st, "plateau")
    return out


def consistency(sums, ranks):
    """the stretches' (profitable count, 0.5 × their share + 0.5 × the mean standing) of every setting"""
    _rep_sigs()
    sums, ranks = [_f(x) for x in sums], [_f(x) for x in ranks]
    n = len(sums[0])
    sp, rp = np.array([_addr(x) for x in sums], np.uint64), np.array([_addr(x) for x in ranks], np.uint64)
    up, cons = np.empty(n), np.empty(n)
    _ok(LIB.lc_cons(_addr(sp), _addr(rp), len(sums), n, _addr(up), _addr(cons), THREADS), "consistency")
    return up, cons


def pbo_splits(sums, sqs, blen, splits):
    """for each split (the stretches it trains on): (the best setting there, how many rank below / equal to it on the others)"""
    _rep_sigs()
    sums, sqs = [_f(x) for x in sums], [_f(x) for x in sqs]
    S, n = len(sums), len(sums[0])
    sp, qp = np.array([_addr(x) for x in sums], np.uint64), np.array([_addr(x) for x in sqs], np.uint64)
    sel = np.zeros((len(splits), S), np.uint8)
    for k, J in enumerate(splits):
        sel[k, list(J)] = 1
    bl, out = _f(blen), np.empty(3 * len(splits), np.int64)
    _ok(LIB.lc_pbo(_addr(sp), _addr(qp), S, n, _addr(bl), _addr(sel), len(splits), _addr(out), THREADS), "PBO")
    return out.reshape(-1, 3)


# ── the trade kernel ──
_LFB = np.zeros((CAP, LF))                       # the leg table, shared by every Run of this process (one trade at a time)
_LPB = np.zeros(CAP, np.uint64)
_BY = np.full(NBY, -1, np.int64)
_OUT = np.zeros(4)
_DONE0 = np.zeros(1, np.uint8)
_A = (_addr(_LFB), _addr(_LPB), _addr(_BY), _addr(_OUT))
_CUR = [None]                                    # the kernel whose trade is running (its callback)
_RUN = [np.zeros(0, np.int64)]                   # lc_run's trades: day, last day, profit, illiquid (grown to the run's size)
_RUN_N = np.zeros(1, np.int64)


@CB
def _callback(kind, a, b, u, v, at_open, di, ci):
    k = _CUR[0]
    try:
        return k.opened(kind, a, b, u, v, int(at_open), di, ci)
    except BaseException as e:                     # never across the C boundary: kept and raised by manage
        k.err = e
        return -1


def _ticks(r):
    """kern.rs: 0 no steps inside a minute · 1 the steps · 2 the steps, an adjustment's new leg at the signal's price (sim.Run.adj_now)"""
    return (2 if getattr(r, "adj_now", False) else 1) if getattr(r, "ticks", False) else 0


class Kernel:
    """sim.Run.manage on the Rust core, for one Run"""

    def __init__(self, run):
        from .sim import has_clock, reads_legs           # noqa: F401 (the same rules as the Python engine)
        # a weak link back: Run → Kernel → Run would be a cycle, and each finished Run (its clock and condition arrays, ~10 – 20 MB) would
        # wait for Python's slow full collection — an optimizer core piled them up to ~0.6 GB (round 53)
        self.r, self.err, self.ctx = weakref.proxy(run), None, None
        set_days(run.mk)
        self._has_clock = has_clock
        if not LEG_FIELD:
            from .strategy import LEG_FIELDS
            LEG_FIELD.update({f: i for i, f in enumerate(LEG_FIELDS)})
        nos = [L.get("no", 1) for c in run.s["cases"] for L in c["legs"]] + \
              [x["leg"].get("no", 1) for c in run.s["cases"] for a in c.get("adjustments") or [] for x in a["actions"] if x["do"] == "open"] + \
              [x["leg"] for c in run.s["cases"] for a in c.get("adjustments") or [] for x in a["actions"] if x["do"] == "close"]
        if any(not isinstance(n, int) or n < 0 or n >= NBY for n in nos):
            raise Unsupported("leg numbers")
        pos = run.s["options"].get("positional")
        self.pos_days = int(pos["days_before"]) if pos else -1
        self.cases = [self._case(ci) for ci in range(len(run.s["cases"]))]
        self._lt = []                                    # lc_run: the running trade's legs (rows)

    # the case descriptor (kern.rs Rd::case)
    def _case(self, ci):
        r = self.r
        c = r.s["cases"][ci]
        keep, ptrs, sigs = [], [], {}
        cdt = np.uint64 if getattr(r, "_bits", False) else np.bool_   # the conditions: bits (the optimizer's runs) or numpy's bool bytes

        def ptr(a, dt):
            a = np.ascontiguousarray(a, dtype=dt)
            keep.append(a)
            ptrs.append(_addr(a))
            return len(ptrs) - 1

        def nodes(o, path):
            out = []

            def walk(o, path):
                if "leg" in o:
                    out.extend((4, o["leg"], LEG_FIELD[o["field"]]))
                elif "clock" in o:
                    out.extend((3, 0, 0))
                elif "math" in o:
                    a, op, b = o["math"]
                    walk(a, path + ("math", 0))
                    walk(b, path + ("math", 2))
                    out.extend((5, MATH.get(op, 3), 0))
                elif "num" in o:
                    out.extend((1, float(o["num"]), 0))
                elif "time" in o:
                    out.extend((1, float(o["time"]), 0))
                elif "cond" in o:                          # a Signal (2026-12-27): its condition array read as 1 / 0 — sigs tells the sweep which
                    j = ptr(r.cond_b(o["cond"]) if cdt is np.uint64 else r.cond(o["cond"]), cdt)
                    sigs[j] = (o["cond"], path + ("cond",))
                    out.extend((6, j, 0))
                else:
                    out.extend((2, ptr(r.operand(o), np.float64), 0))
            walk(o, path)
            if len(out) // 3 > MAX_NODES:
                raise Unsupported("a long formula")
            return [len(out) // 3] + out

        def cond(cd, arr, arr_nc, slot, path, touch=False):
            if not cd:
                return [0, 0, -1, 0, -1, slot, 0], 0
            clock = self._has_clock(cd)
            terms = touch or arr is None or (clock and arr_nc is None)
            out = [3 if touch else 1 if arr is not None else 2, int(clock), ptr(arr, cdt) if arr is not None else -1,
                   int(arr_nc is not None), ptr(arr_nc, cdt) if arr_nc is not None else -1, slot, len(cd["terms"]) if terms else 0]
            if terms:
                for k, t in enumerate(cd["terms"]):
                    if t["op"] not in OPS:
                        raise Unsupported(t["op"])
                    out += [OPS[t["op"]], 0 if k == 0 or cd["joins"][k - 1] == "AND" else 1] + nodes(t["left"], path + ("terms", k, "left")) + nodes(t["right"], path + ("terms", k, "right"))
            return out, len(cd["terms"]) if terms else 0

        tg, daily = c.get("targets") or {}, r.s["options"].get("daily") or {}
        out = [4, int(bool(tg or daily))]
        for key in ("sl", "tp"):
            t = tg.get(key)
            out += [1, UNIT[t["unit"]], float(t["value"])] if t else [0, 0, 0.0]
        out += [float(daily.get("sl") or 0), float(daily.get("tp") or 0)]
        out += [len(r.entry)] + [ptr(e, cdt) for e in r.entry]
        adjs = c.get("adjustments") or []
        body, maxt = [], 1
        x, n = cond(c["exit"], r.exit[ci], r.exit_nc[ci], 0, ("cases", ci, "exit"))
        body += x
        maxt = max(maxt, n)
        body.append(len(adjs))
        gate_at, opn = [], []                            # (round 70: where each adjustment's gate and its terms' ops sit — adjplan.py patches them)
        for k, a in enumerate(adjs):
            at0 = len(body)
            x, n = cond(a["when"], r.adj[ci][k], r.adj_nc[ci][k], 2 + 2 * k, ("cases", ci, "adjustments", k, "when"), touch=bool(getattr(r, "adj_touch", None) and r.adj_touch[ci][k]))     # (kern.rs: touched only while a leg it reads is open)
            maxt = max(maxt, n)
            body += x + [len(a["actions"])]
            for act in a["actions"]:
                body += [0, act["leg"]] if act["do"] == "close" else [1, 0]
            body.append(int(any(act["do"] == "open" for act in a["actions"])))
            gate_at.append(len(body))
            body.append(-1)                              # its gate: none
            opn.append(at0)
        out += [maxt]
        b0 = len(out)
        out += body
        gate_at = [b0 + g for g in gate_at]
        cond_at = [b0 + o for o in opn]
        nc = r.entry_nc[ci]
        out += [ci, len(c["legs"]), ptr(nc, cdt) if nc is not None else -1]     # its own entry (entries[ci]), its legs, entry_nc
        cd = np.array(out, np.float64)
        pt = np.array(ptrs, np.uint64) if ptrs else np.zeros(1, np.uint64)
        return {"cd": cd, "ptrs": pt, "n": len(ptrs), "keep": keep, "need": (2 + 2 * len(adjs)) * maxt * 3, "adjs": adjs, "gate_at": gate_at,
                "cond_at": cond_at, "sigs": sigs}

    # a leg into the table (kern.rs: the leg row)
    def pack(self, row, L):
        s = L["series"]
        nd = getattr(self.r, "N", 375)
        if s.dtype != np.float32 or s.ndim != 2 or s.shape[0] < nd or s.shape[1] < 4:
            raise TypeError(f"a leg's minutes are {s.dtype} {s.shape}, the kernel reads float32 ({nd}, ≥ 4)")
        tr, re_ = L["trail"], L["spec"].get("reentry")
        book = tr.get("book") if tr else None
        w = L.get("wait", ABSENT) if "wait" in L else ABSENT
        w = NONE if w is None else float(w)
        nan = np.nan
        _LFB[row] = (L["entry"], L["qty"], L["dir"], nan if L["sl"] is None else L["sl"], nan if L["sl0"] is None else L["sl0"],
                     nan if L["tp"] is None else L["tp"], 1.0 if L["open"] else 0.0, L.get("exit", nan),
                     -1 if L["exit_m"] is None else L["exit_m"], -1 if L["xg"] is None else L["xg"],
                     REASON_CODE.get(L.get("reason"), 99.0) if "reason" in L else 0.0, L.get("pnl", 0.0),
                     1.0 if tr else 0.0, tr["x"] if tr else 0, tr["y"] if tr else 0, 1.0 if book else 0.0, book["p1"] if book else 0,
                     book["p2"] if book else 0, L["trails"], L["best"], L["no"], L["em"], L["eg"], L["re_left"], L["re"],
                     1.0 if re_ else 0.0, {"sl": 0, "tp": 1}.get(re_["after"], 2) if re_ else 0, 0.0 if not re_ or re_["mode"] == "asap" else 1.0,
                     w, L.get("last", nan), s.strides[0] // 4, s.strides[1] // 4, self.kexp(L["exp"]) if self.pos_days >= 0 else 0.0,
                     float(L.get("tick", 0.0)),                  # (row 33: the contract's price step — 0 = 5 paise, round 58)
                     1.0 if len(L.get("ref") or ()) > 3 and L["ref"][0] == "opt" and L["ref"][3] == "PE" else 0.0,   # (34: a PE walks low first)
                     -1.0 if L.get("xt") is None else L["xt"])   # (35: the step it closed at)
        _LPB[row] = _addr(s)

    def kexp(self, e):
        """the trading day index of an expiry (sim.close_plan), BIG after the data"""
        days = self.r.mk.days
        return float(bisect_right(days, e) - 1) if e <= days[-1] else BIG

    # the callback: Python opens a leg (an adjustment's, or a re-entry — sim.Run.add_again) into the next row
    def opened(self, kind, a, b, u, v, at_open, di, ci):
        r = self.r
        legs = self.ctx[0]["legs"] if self.ctx else self._lt
        if kind == 3:                                         # an entry leg (lc_run): leg 0 starts a new trade
            if a == 0:
                legs = self._lt = []
            r._tick = at_open - 2 if at_open >= 2 else None       # (2 + the step inside minute v it is made at)
            try:
                L = r.open_leg(r.s["cases"][ci]["legs"][a], di, u, v, at_open=at_open == 1)
            finally:
                r._tick = None
            if not L:
                return 0
        elif kind == 4:                                       # a held leg's next day (sim.Run.roll): only its minutes change in the row
            L = legs[a]
            r.roll(L, di)
            s = L["series"]
            _LFB[a, 29], _LFB[a, 30], _LFB[a, 31] = L.get("last", np.nan), s.strides[0] // 4, s.strides[1] // 4
            _LPB[a] = _addr(s)
            return 1
        elif kind == 5:                                       # a day Fyers has no options for: not tried again (and forgotten)
            if getattr(r, "_no_options_day", False):
                r._no_options_day = False
                return 1
            return 0
        elif kind == 1:
            adj = r.s["cases"][ci]["adjustments"][a]
            L = r.open_leg(adj["actions"][b]["leg"], di, u, v, at_open=bool(at_open))
            if not L:
                return 0
            L.update(adj=adj["name"])
        else:                                                 # a re-entry (sim.Run.add_again)
            P = legs[a]
            L = r.open_leg(P["spec"], di, u, v, same=P if b else None)
            if not L:
                return 0
            L.update(no=P["no"], re_left=P["re_left"] - 1, re=P["re"] + 1, **({"adj": P["adj"]} if P.get("adj") else {}))
        if L["no"] >= NBY or len(legs) >= CAP:
            raise RuntimeError("too many legs in one trade for the kernel")
        legs.append(L)
        self.pack(len(legs) - 1, L)
        return 1

    def manage(self, tr, di, m0, end, day_pnl, carry, end_why, more, step0=0):
        r = self.r
        r._di = di
        k = self.cases[tr["ci"]]
        legs = tr["legs"]
        n0 = len(legs)
        if n0 > CAP:
            raise RuntimeError("too many legs in one trade for the kernel")
        pos = {}
        for j, L in enumerate(legs):
            self.pack(j, L)
            pos[id(L)] = j
        was_open = [L["open"] for L in legs]
        _BY.fill(-1)
        for no, L in tr["by_no"].items():
            _BY[no] = pos[id(L)]
        done = np.array(tr["done"], np.uint8) if tr["done"] else _DONE0
        mem = tr.get("kmem")
        if mem is None:
            mem = tr["kmem"] = np.zeros(max(k["need"], 3))
        self.ctx, self.err, _CUR[0] = (tr, di), None, self
        if r.live is not None:                                    # Lens Live: this trade's stops come from the tick watcher's events
            ev = [[k, *e] for (tno, k), es in r.live.items() if tno == tr["no"] for e in es]
            evs = np.ascontiguousarray(np.array(ev, np.float64).reshape(-1, 7))
            LIB.lc_live_events(_addr(evs) if len(evs) else None, len(evs))
        try:
            st = LIB.lc_manage(_addr(k["cd"]), len(k["cd"]), _addr(k["ptrs"]), k["n"], _A[0], _A[1], n0, CAP, _A[2], NBY, _addr(done),
                               _addr(mem), len(mem), di, m0, end, float(day_pnl), int(bool(carry)), int(bool(more)), int(bool(r.at_signal)),
                               float(r.slip), int(r.first), _callback, _A[3], int(getattr(r, "N", 375)), int(step0), _ticks(r), int(r.s["options"]["start"]))
        finally:
            self.ctx, _CUR[0] = None, None
            if r.live is not None:
                LIB.lc_live_events(None, -1)
        if st != 0:
            if self.err is not None:
                raise self.err
            raise RuntimeError(f"the engine core stopped (status {st})")
        u, why, stop, n = int(_OUT[0]), float(_OUT[1]), bool(_OUT[2]), int(_OUT[3])
        if n != len(legs):
            raise RuntimeError("the engine core lost a leg")
        rows = _LFB[:n].tolist()
        for j, L in enumerate(legs):
            f = rows[j]
            if j >= n0 or was_open[j]:
                L["sl"] = None if f[3] != f[3] else f[3]
                L["trails"], L["best"] = int(f[18]), f[19]
                if not f[6]:
                    L.update(open=False, exit=f[7], exit_m=int(f[8]), xg=int(f[9]), reason=self.word(f[10], k, end_why), pnl=f[11], **({"xt": int(f[35])} if f[35] >= 0 else {}))
            w = f[28]
            if w == ABSENT:
                L.pop("wait", None)
            else:
                L["wait"] = None if w == NONE else int(w)
        if tr["done"]:
            tr["done"][:] = [bool(x) for x in done.tolist()]
        tr["by_no"] = {int(no): legs[int(_BY[no])] for no in np.flatnonzero(_BY >= 0)}
        if why == -1.0:
            return u, None, stop
        if why == -2.0:
            return u, " / ".join(sorted({L["reason"] for L in legs})), stop
        return u, self.word(why, k, end_why), stop

    def head(self):
        """lc_run's header (kern.rs parse_head): [4, the first trading day, days, start, end, max trades a day, the first signal minute, at the
        signal?, slippage, positional days, cases]"""
        r = self.r
        o = r.s["options"]
        nd = getattr(r, "N", 375)
        bits = bool(getattr(r, "_bits", False))                   # (round 66: the conditions are bitsets — kern.rs Head.bits)
        return np.array([4, r.mk.first, r.D, o["start"], min(o["end"], nd - 1), o["max_trades_per_day"], r.first, int(bool(r.at_signal)),
                         float(r.slip), self.pos_days, len(self.cases)] + [nd, int(bits), _ticks(r)], np.float64)

    def run_lean(self):
        """sim.Run.run for the optimizer (Run(lean=True)) on the kernel: the trades as record_lean makes them, the same numbers"""
        r = self.r
        o = r.s["options"]
        rd = self.head()
        cdp = np.array([_addr(k["cd"]) for k in self.cases], np.uint64)
        cdn = np.array([len(k["cd"]) for k in self.cases], np.uint64)
        ptp = np.array([_addr(k["ptrs"]) for k in self.cases], np.uint64)
        ptn = np.array([k["n"] for k in self.cases], np.uint64)
        cap = (r.D - r.mk.first) * max(1, int(o["max_trades_per_day"])) + 2
        if len(_RUN[0]) < cap:
            _RUN[:] = [np.zeros(cap, np.int64), np.zeros(cap, np.int64), np.zeros(cap), np.zeros(cap, np.uint8)]
        day, xday, pnl, ill = _RUN[:4]
        from . import native                              # round 54: legs opened in Rust (native.py); None = through the callback
        nat = native.legs(r) if native.ON else None
        self.ctx, self.err, self._lt, _CUR[0] = None, None, [], self
        try:
            st = LIB.lc_run(_addr(rd), len(rd), _addr(cdp), _addr(cdn), _addr(ptp), _addr(ptn), _A[0], _A[1], CAP, _callback,
                            nat.h if nat is not None else None, _addr(day), _addr(xday), _addr(pnl), _addr(ill), len(day), _addr(_RUN_N))
        finally:
            self._lt, _CUR[0] = [], None
            if nat is not None:
                nat.free()
        if st == -5:                                      # a chain the Rust tables do not hold: this market goes through Python
            r.mk._nat_off = True
            return self.run_lean()
        if st != 0:
            if self.err is not None:
                raise self.err
            raise RuntimeError(f"the engine core stopped (status {st})")
        n = int(_RUN_N[0])
        days = getattr(r.mk, "_iso", None)
        if days is None or len(days) != len(r.mk.days):
            days = r.mk._iso = [d.isoformat() for d in r.mk.days]
        out = []
        for a, b, p_, i in zip(day[:n].tolist(), xday[:n].tolist(), pnl[:n].tolist(), ill[:n].tolist()):
            t = {"day": days[a], "pnl": p_, "illiquid": bool(i)}
            if b >= 0:
                t["exit_day"] = days[b]
            out.append(t)
        return out

    @staticmethod
    def word(code, k, end_why):
        code = int(code)
        if code == 4:
            return end_why
        if code >= 100:
            return k["adjs"][code - 100]["name"]
        return WORDS[code]


LEG_FIELD = {}                                    # strategy.LEG_FIELDS → its number (filled on the first Kernel: strategy imports indicators)


# ── Lens Live (core/src/live.rs, 2026-12-10): Dhan's and Upstox's binary feeds and the vendors' minute bars ──
_LIVE = False
DHAN_ROW, BAR_ROW = 8, 10
WATCH_IN, WATCH_EV = 15, 10                     # live.rs LW_IN / LW_EV


def live_sigs():
    global _LIVE
    if _LIVE:
        return
    p, i64, i = C.c_void_p, C.c_int64, C.c_int
    LIB.lc_dhan_decode.argtypes, LIB.lc_dhan_decode.restype = [p, i64, p, i64], i64
    LIB.lc_upstox_decode.argtypes, LIB.lc_upstox_decode.restype = [p, i64, p, i64], i64
    LIB.lc_bars_cover.argtypes, LIB.lc_bars_cover.restype = [p, i, i64, p], i64
    LIB.lc_bars_new.argtypes, LIB.lc_bars_new.restype = [i64], p
    LIB.lc_bars_free.argtypes, LIB.lc_bars_free.restype = [p], None
    LIB.lc_bars_tick.argtypes, LIB.lc_bars_tick.restype = [p, i, i64, p, p, p, p, p, p, p], i64
    LIB.lc_bars_close.argtypes, LIB.lc_bars_close.restype = [p, i64], i64
    LIB.lc_bars_drain.argtypes, LIB.lc_bars_drain.restype = [p, p, i64], i64
    LIB.lc_bars_current.argtypes, LIB.lc_bars_current.restype = [p, i, p], i64
    LIB.lc_bars_last.argtypes, LIB.lc_bars_last.restype = [p, i, p], i64
    LIB.lc_bars_stats.argtypes, LIB.lc_bars_stats.restype = [p, i, i64, i64, p], i64
    LIB.lc_bars_hist.argtypes, LIB.lc_bars_hist.restype = [p, i, p], i64
    LIB.lc_bars_set.argtypes, LIB.lc_bars_set.restype = [p, i, i64], i64
    LIB.lc_bars_first.argtypes, LIB.lc_bars_first.restype = [p, i64, p], i64
    LIB.lc_watch_put.argtypes, LIB.lc_watch_put.restype = [p, C.c_double, i64, p], i64
    LIB.lc_watch_drain.argtypes, LIB.lc_watch_drain.restype = [p, p, i64], i64
    LIB.lc_watch_state.argtypes, LIB.lc_watch_state.restype = [p, p, i64], i64
    _LIVE = True


def dhan_decode(buf):
    """Dhan feed bytes → (n, 8) float64: code, segment, security id, ltp, ltt, volume, oi, extra"""
    live_sigs()
    b = np.frombuffer(bytes(buf), dtype=np.uint8)
    cap = max(1, len(b) // 10 + 1)
    out = np.empty((cap, DHAN_ROW), dtype=np.float64)
    n = LIB.lc_dhan_decode(_addr(b), len(b), _addr(out), cap)
    return out[:max(0, n)]


def upstox_decode(buf):
    """one message of Upstox's feed → (head, rows): head = (type 0 first / 1 live / 2 market info, its time ms, instruments); rows (n, 8) float64:
    the key's place and length in the message, ltp, last trade ms, volume today, oi, kind (0 price only, 1 market, 2 index, 3 with Greeks) —
    None when the message is broken"""
    live_sigs()
    b = np.frombuffer(bytes(buf), dtype=np.uint8)
    if not len(b):
        return (0.0, 0.0, 0.0), np.empty((0, 8))
    cap = len(b) // 8 + 2                                       # (an instrument takes at least a key and its two tags)
    out = np.empty((cap, 8), dtype=np.float64)
    n = LIB.lc_upstox_decode(_addr(b), len(b), _addr(out), cap)
    return None if n < 1 else (tuple(float(x) for x in out[0, :3]), out[1:n])


class LiveBars:
    """the running minute bars of every subscribed instrument, per source (0 Fyers, 1 Dhan, 2 merged, 3 Upstox)"""

    def __init__(self, n):
        live_sigs()
        self.n = int(n)
        self.h = LIB.lc_bars_new(self.n)

    def __del__(self):
        if getattr(self, "h", None) and LIB is not None:
            LIB.lc_bars_free(self.h)
            self.h = None

    def tick(self, src, inst, ts, ltt, ltp, cum, oi, recv):
        a = [np.ascontiguousarray(inst, dtype=np.int32), np.ascontiguousarray(ts, dtype=np.int64), np.ascontiguousarray(ltt, dtype=np.int64),
             np.ascontiguousarray(ltp, dtype=np.float64), np.ascontiguousarray(cum, dtype=np.float64), np.ascontiguousarray(oi, dtype=np.float64),
             np.ascontiguousarray(recv, dtype=np.int64)]
        return LIB.lc_bars_tick(self.h, int(src), len(a[0]), *[_addr(x) for x in a])

    def close(self, minute):
        return LIB.lc_bars_close(self.h, int(minute))

    def drain(self, cap=200000):
        out = np.empty((cap, BAR_ROW), dtype=np.float64)
        n = LIB.lc_bars_drain(self.h, _addr(out), cap)
        return out[:n].copy()                                     # a slice would keep the whole 16 MB buffer alive for as long as the bars

    def current(self, src):
        out = np.empty((self.n, 8), dtype=np.float64)
        LIB.lc_bars_current(self.h, int(src), _addr(out))
        return out

    def last(self, src):
        out = np.empty((self.n, 3), dtype=np.float64)
        LIB.lc_bars_last(self.h, int(src), _addr(out))
        return out

    def stats(self, src, now_ms, silent_ms=3000):
        out = np.empty(6, dtype=np.float64)
        LIB.lc_bars_stats(self.h, int(src), int(now_ms), int(silent_ms), _addr(out))
        return out

    def hist(self, src):
        """the vendor's delay histogram so far today: 600 counts, bucket k = k × 100 ms … (k + 1) × 100 ms (the last one = 60 s and more)"""
        out = np.empty(600, dtype=np.float64)
        LIB.lc_bars_hist(self.h, int(src), _addr(out))
        return out

    def set(self, key, val):
        """0 = the primary vendor (0 Fyers, 1 Dhan, 3 Upstox), 1 = the failover time in ms → the value now (−1 = unknown key)"""
        return LIB.lc_bars_set(self.h, int(key), int(val))

    def cover(self, src, on):
        """which instruments a vendor follows (a flag each): one it does not follow never counts as silent"""
        a = np.ascontiguousarray(on, dtype=np.uint8)
        return LIB.lc_bars_cover(self.h, int(src), len(a), _addr(a))

    def set_first(self, mins):
        """each instrument's session open today (IST minute numbers): its first minute's volume counts from 0"""
        a = np.ascontiguousarray(mins, dtype=np.int64)
        return LIB.lc_bars_first(self.h, len(a), _addr(a))

    def watch_put(self, group, rows):
        """the stop watcher: group's legs = rows (n × WATCH_IN: key, inst, dir, entry, sl, tp, trail x, y, book p1, p2, sl0, best, trails,
        tick, the minute the trail last counted; NaN = none) — [] removes the group → legs watched in all"""
        a = np.ascontiguousarray(np.asarray(rows, dtype=np.float64).reshape(-1, WATCH_IN))
        return LIB.lc_watch_put(self.h, float(group), len(a), _addr(a) if len(a) else None)

    def watch_drain(self, cap=20000):
        """events (n × WATCH_EV: group, key, kind 1 trail moved / 2 stop / 4 take profit, exchange time s, price, sl, best, trails, IST
        minute number, receive ms)"""
        out = np.empty((cap, WATCH_EV), dtype=np.float64)
        n = LIB.lc_watch_drain(self.h, _addr(out), cap)
        return out[:n].copy()

    def watch_state(self, cap=100000):
        out = np.empty((cap, 6), dtype=np.float64)
        n = LIB.lc_watch_state(self.h, _addr(out), cap)
        return out[:n].copy()


COMP_OUT = ("end", "low", "hit", "dd", "sw", "nw", "sl", "nl", "chg")


COMP_FUNDED = True                                # the profit-funded kind runs on the core too (VERSION 30)


def _ladder_args(lad):
    if lad is None:
        return [0, None, None, None], None
    fs, L, e = _f(lad[0]), _f(np.asarray(lad[1]).reshape(-1)), _f(lad[2])
    return [len(fs), _addr(fs), _addr(L), _addr(e)], (fs, L, e)


def comp_eval(encs, prms, f0, P, lots1, cap, ix, rough, curve, threads, lad=None):
    """engine/pfcomp.evaluate on the Rust core (comp.rs lc_comp): per strategy {end, low, hit, dd, sw, nw, sl, nl, chg, curve} — None when a strategy
    does not decode"""
    off = np.zeros(len(encs) + 1, np.int64)
    off[1:] = np.cumsum([len(e) for e in encs])
    enc = _f(np.concatenate(encs)) if encs else np.zeros(1)
    pr = _f(np.array([[p_["C0"], p_["L"], p_["U"], p_["floor"], p_.get("fmax", 20.0), p_.get("money1") or 0.0, p_.get("N1") or 0.0] for p_ in prms],
                     float).reshape(-1))
    la, keep_lad = _ladder_args(lad)
    f0 = _f(f0)
    ns, (npath, nd) = len(encs), ix.shape
    D, Q = P.shape
    out = np.empty(ns * npath * 9)
    cv = [np.empty(ns * nd) for _ in range(3)] if curve else None
    st = LIB.lc_comp(_addr(enc), _addr(off), ns, _addr(pr), _addr(f0), _addr(P), D, Q, _addr(lots1), _addr(cap), _addr(ix), npath, nd, float(rough),
                     max(1, int(threads)), _addr(out), *([_addr(x) for x in cv] if cv else [None, None, None]), *la)
    if st == -2:
        return None
    _ok(st, "compound strategy")
    out = out.reshape(ns, npath, 9)
    res = []
    for i in range(ns):
        r = {k: out[i, :, j].copy() for j, k in enumerate(COMP_OUT)}
        r["hit"] = r["hit"] > 0.5
        r["curve"] = tuple(x[i * nd:(i + 1) * nd].copy() for x in cv) if cv else None
        res.append(r)
    return res


def comp_lib(enc, P, lots1, ix, rough, C0, threads):
    """the research library's bitsets (comp.rs lc_comp_lib): K × npath × words (uint64)"""
    enc = _f(enc)
    npath, nd = ix.shape
    D, Q = P.shape
    k = int(enc[0 + 3 + 4 * int(enc[2]) + 1 + 4 * int(enc[3 + 4 * int(enc[2])])])   # n_up after the indicators and the nodes
    bits = np.zeros(k * npath * ((nd + 63) // 64), np.uint64)
    _ok(LIB.lc_comp_lib(_addr(enc), len(enc), _addr(P), D, Q, _addr(lots1), _addr(ix), npath, nd, float(rough), float(C0), max(1, int(threads)), _addr(bits)),
        "compound library")
    return bits, k


def comp_gen(bits, k, npath, nd, gen, prm, f0, P, lots1, cap, ix, rough, threads, lad=None):
    """many genomes on the library's bitsets (comp.rs lc_comp_gen) → G × npath × 9 (as comp_eval)"""
    gen, prm, f0, rough = _f(gen), _f(prm), _f(f0), _f(rough)
    G = len(f0)
    D, Q = P.shape
    out = np.empty(G * npath * 9)
    la, keep_lad = _ladder_args(lad)
    _ok(LIB.lc_comp_gen(_addr(bits), k, npath, nd, _addr(gen), G, _addr(prm), _addr(f0), _addr(P), D, Q, _addr(lots1), _addr(cap), _addr(ix), _addr(rough),
                        max(1, int(threads)), _addr(out), *la), "compound genomes")
    return out.reshape(G, npath, 9)
