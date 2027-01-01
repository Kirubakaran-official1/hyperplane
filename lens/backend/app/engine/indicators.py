"""Indicators for the backtest engine — on any timeframe up to 1 hour, on the index (spot) or the futures, candles or Heikin Ashi.

Every series lives on the 1-minute grid of the run (days × 375 minutes, flattened). A timeframe's bar is built from its minutes inside
the day (09:15 … 15:29; the last bar of a day may be shorter), and its value becomes visible at the bar's LAST minute — a decision at
minute m only ever sees bars that closed by the end of m (no look-ahead). Warm-up comes from the days loaded before the run's start.

The formulas follow TradingView's built-in versions (Wilder smoothing = its rma). Day-based ones (CPR, yesterday's candle, the candle
at a time) are worked out from the day's minutes whatever candle interval is chosen (owner 2026-11-24: "CPR works on the daily, not on
minutes or hours"). A value some candles back ("previous value") is asked for with `agos` ([output, candles back] pairs).
"""
import contextvars
import math
import os

import numpy as np

from . import core as _core

N = 375                                     # the NSE day; a market's own comes with its data (round 58: MCX 895)
_NDAY = contextvars.ContextVar("lens_minutes_a_day", default=N)   # compute() sets it from its data


def _n():
    return _NDAY.get()
TIMEFRAMES = (1, 3, 5, 10, 15, 30, 45, 60)
FIELDS = ("open", "high", "low", "close", "volume", "oi")
DAILY = ("cpr", "yesterday", "candle_at", "dte")        # worked out from the day's minutes: the candle interval does not apply


# ── bars ──
# exact reuse (owner 2026-11-27: "for the smaller combination it takes so much time" — O597 worked out 1,520 Bollinger variants, and every one
# re-built the same 3-minute candles and the same average / spread for each of the 19 deviations): the candles of a source at an interval and
# the parts an indicator's other settings only scale are kept for the next variant — the very same arrays, so the same numbers
_BARS, _PART, _CUR = {}, {}, [None, None]
_NO_REUSE = bool(os.environ.get("LENS_NO_REUSE"))                 # (tests: every variant worked out from scratch)


def bars(base, tf, share=False):
    """base: (D, N, F) 1-minute fields → dict of (D * nb) bar arrays + the bar-end minute of each bar slot (each call gets its own copies;
    share: the kept arrays themselves, not to be written to)"""
    if _NO_REUSE:
        return _bars(base, tf)
    k = (id(base), base.shape, tf)
    e = _BARS.get(k)
    if e is None or e[0] is not base:
        out, nb = _bars(base, tf)
        if len(_BARS) >= 8:
            _BARS.pop(next(iter(_BARS)))
        e = _BARS[k] = (base, out, nb)
    if share:
        ro = {}
        for kk, v in e[1].items():
            ro[kk] = v.view()
            ro[kk].flags.writeable = False
        return ro, e[2]
    return {kk: v.copy() for kk, v in e[1].items()}, e[2]


def _part(name, make):
    """a part of an indicator kept for the variants of the same source, interval and chart (compute sets _CUR) — e.g. Bollinger's average and
    spread, which its deviation only scales"""
    if _CUR[0] is None or _NO_REUSE:
        return make()
    k = (_CUR[0], name)
    e = _PART.get(k)
    if e is None or e[0] is not _CUR[1]:
        if len(_PART) >= 16:
            _PART.pop(next(iter(_PART)))
        e = _PART[k] = (_CUR[1], make())
    return e[1]


def clear_reuse():
    """let go of the kept candles and parts (runner.give_back, when a job ends)"""
    _BARS.clear()
    _PART.clear()


# round 59 (owner 2026-11-29: "use Rust as much as possible — Python just the backup"): the numpy steps on the Rust core (core/src/npx.rs),
# numpy's own numbers (npx_unit.py, core_cmp's every indicator, the Quantman comparisons); LENS_NPX=0 = numpy, the reference
NPX = os.environ.get("LENS_NPX", "1") != "0"


def _npx():
    return NPX and _core.LIB is not None


def _bars(base, tf):
    if _npx():
        return _core.bars(base, tf)
    D, N = base.shape[0], base.shape[1]
    nb = math.ceil(N / tf)
    pad = nb * tf - N
    a = np.concatenate([base, np.full((D, pad, base.shape[2]), np.nan, base.dtype)], axis=1) if pad else base
    a = a.reshape(D, nb, tf, base.shape[2])
    ends = np.minimum((np.arange(nb) + 1) * tf, N) - 1
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            out = {"open": a[:, :, 0, 0], "high": np.nanmax(a[..., 1], axis=2), "low": np.nanmin(a[..., 2], axis=2),
                   "close": base[:, ends, 3]}
            if base.shape[2] > 4:
                out["volume"] = np.nansum(a[..., 4], axis=2)
            if base.shape[2] > 5:
                out["oi"] = base[:, ends, 5]
    return {k: v.reshape(-1).astype(np.float64) for k, v in out.items()}, nb


def to_minutes(bar_values, D, tf):
    """bar series (D * nb) → the 1-minute grid: at minute m the value of the last bar that has closed by m"""
    N = _n()
    if _npx():
        return _core.to_minutes(bar_values, D, N, tf)
    nb = math.ceil(N / tf)
    ends = np.minimum((np.arange(nb) + 1) * tf, N) - 1
    k_in_day = np.searchsorted(ends, np.arange(N), side="right") - 1          # -1: no bar closed yet today → yesterday's last bar
    g = (np.arange(D)[:, None] * nb + k_in_day[None, :]).reshape(-1)
    out = np.full(D * N, np.nan)
    ok = g >= 0
    out[ok] = bar_values[g[ok]]
    return out


def heikin_ashi(b):
    o, h, l, c = b["open"], b["high"], b["low"], b["close"]
    hc = (o + h + l + c) / 4
    ho = np.empty_like(hc)
    if _core.LIB is not None:                                     # the Rust core: the same loop (engine/core.py)
        _core.ha_open(o, c, hc, ho)
    else:
        prev_o = prev_c = np.nan
        for i in range(len(hc)):
            if np.isnan(hc[i]):
                ho[i] = np.nan
                continue
            ho[i] = (o[i] + c[i]) / 2 if np.isnan(prev_o) else (prev_o + prev_c) / 2
            prev_o, prev_c = ho[i], hc[i]
    out = dict(b)
    out.update(open=ho, close=hc, high=np.fmax(h, np.fmax(ho, hc)), low=np.fmin(l, np.fmin(ho, hc)))
    return out


# ── building blocks (NaN-aware: computed on the valid points, written back in place) ──
def _valid(fn, *xs):
    ok = ~np.isnan(xs[0])
    for x in xs[1:]:
        ok &= ~np.isnan(x)
    out = fn(*(x[ok] for x in xs))
    res = []
    for o in (out if isinstance(out, tuple) else (out,)):
        r = np.full(len(xs[0]), np.nan)
        r[ok] = o
        res.append(r)
    return tuple(res) if isinstance(out, tuple) else res[0]


def _sma(x, n):
    if _npx():
        return _core.sma(x, n)
    out = np.full(len(x), np.nan)
    if n >= 1 and len(x) >= n:
        cs = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def _ema(x, n, alpha=None):
    out = np.full(len(x), np.nan)
    if n < 1 or len(x) < n:
        return out
    a = alpha if alpha is not None else 2.0 / (n + 1)
    v = x[:n].mean()
    if _core.LIB is not None:
        _core.ema(x, n, a, v, out)
        return out
    out[n - 1] = v
    for i in range(n, len(x)):
        v += a * (x[i] - v)
        out[i] = v
    return out


def _rma(x, n):                                  # Wilder's smoothing (RSI, ATR, ADX)
    return _ema(x, n, 1.0 / max(n, 1))


def _wma(x, n):
    out = np.full(len(x), np.nan)
    if n >= 1 and len(x) >= n:
        w = np.arange(1, n + 1, dtype=np.float64)
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n) @ w / w.sum()
    return out


def _std(x, n):
    if _npx():
        return _core.window(x, n, "std")
    out = np.full(len(x), np.nan)
    if n >= 1 and len(x) >= n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = w.std(axis=1)
    return out


def _roll(x, n, f):
    """a window function (np.max, np.min, np.sum) over the last n points"""
    if _npx() and f in (np.max, np.min, np.sum):
        return _core.window(x, n, {np.max: "max", np.min: "min", np.sum: "sum"}[f])
    out = np.full(len(x), np.nan)
    if n >= 1 and len(x) >= n:
        out[n - 1:] = f(np.lib.stride_tricks.sliding_window_view(x, n), axis=1)
    return out


def _shift(x, k):
    """the value k points back"""
    k = int(k)
    if k <= 0:
        return x
    if k >= len(x):
        return np.full(len(x), np.nan)
    return np.concatenate([np.full(k, np.nan), x[:-k]])


def _rsi(c, n):
    d = np.diff(c, prepend=np.nan)
    up, dn = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    au, ad = _rma(up[1:], n), _rma(dn[1:], n)
    with np.errstate(all="ignore"):
        r = 100 - 100 / (1 + au / ad)
    r = np.where(ad == 0, 100.0, r)
    return np.concatenate([[np.nan], r])


def _tr(h, l, c):
    pc = np.concatenate([[np.nan], c[:-1]])
    return np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)


def _atr(h, l, c, n, how="wilder"):
    tr = _tr(h, l, c)
    return _sma(tr, n) if how == "sma" else _ema(tr, n) if how == "ema" else _rma(tr, n)


def _supertrend(h, l, c, n, mult):
    atr = _part(("atr_rma", n), lambda: _rma(_tr(h, l, c), n))    # (the multiplier only scales it: kept for the next variant)
    mid = (h + l) / 2
    ub, lb = mid + mult * atr, mid - mult * atr
    st, dirn = np.full(len(c), np.nan), np.full(len(c), np.nan)
    if _core.LIB is not None:
        _core.supertrend(c, ub, lb, atr, st, dirn)
        return st, dirn
    fu = fl = np.nan
    d = 1
    for i in range(len(c)):
        if np.isnan(atr[i]):
            continue
        fu = ub[i] if np.isnan(fu) or ub[i] < fu or c[i - 1] > fu else fu
        fl = lb[i] if np.isnan(fl) or lb[i] > fl or c[i - 1] < fl else fl
        if d == 1 and c[i] < fl:
            d = -1
        elif d == -1 and c[i] > fu:
            d = 1
        st[i], dirn[i] = (fl if d == 1 else fu), d
    return st, dirn


def _cci(h, l, c, n):
    tp = (h + l + c) / 3
    if _npx():
        m, md = _core.window(tp, n, "mean"), _core.window(tp, n, "mad")
        with np.errstate(all="ignore"):
            return (tp - m) / (0.015 * md)
    out = np.full(len(tp), np.nan)
    if len(tp) >= n:
        w = np.lib.stride_tricks.sliding_window_view(tp, n)
        m = w.mean(axis=1)
        md = np.abs(w - m[:, None]).mean(axis=1)
        with np.errstate(all="ignore"):
            out[n - 1:] = (tp[n - 1:] - m) / (0.015 * md)
    return out


def _adx(h, l, c, n, m):
    """TradingView's DMI: +DI, −DI and ADX (Wilder smoothing)"""
    up, dn = np.diff(h, prepend=np.nan), -np.diff(l, prepend=np.nan)
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdm[0] = mdm[0] = np.nan
    tr = _rma(_tr(h, l, c), n)
    with np.errstate(all="ignore"):
        plus = 100 * _valid(lambda x: _rma(x, n), pdm) / tr
        minus = 100 * _valid(lambda x: _rma(x, n), mdm) / tr
        s = plus + minus
        dx = np.abs(plus - minus) / np.where(s == 0, 1, s)
    return 100 * _valid(lambda x: _rma(x, m), dx), plus, minus


def _aroon(h, l, n):
    # Quantman's Aroon (2026-12-15, from two Quantman exports): the last n candles, scaled by n − 1 — Aroon 14 = 100 × (13 − candles since
    # the high) ÷ 13. TradingView / TA-Lib take n + 1 candles scaled by n (LENS_AROON=tv, the formula before): on Q648 (the research's BN
    # reversal) the 30-minute Aroon exit then fired one candle later than Qubit's in 12 of 12 such exits — with Quantman's, at Qubit's very
    # minute and price; Q550 vs its Quantman export: identical 110 → 114, Lens-only 15 → 6; copy-38 (Aroon up above 90) unchanged. It also
    # explains the Q550 note "Quantman's Aroon above 50 where Lens's is exactly 50": 100 × k ÷ 13 is never 50
    w = n + 1 if os.environ.get("LENS_AROON") == "tv" else n
    sc = w - 1
    up, dn = np.full(len(h), np.nan), np.full(len(h), np.nan)
    if sc < 1:
        return up, dn, up - dn
    if _npx() and len(h) >= w:
        ah, al = _core.window(h, w, "argmax_new"), _core.window(l, w, "argmin_new")
        up[w - 1:] = 100 * (sc - ah[w - 1:]) / sc
        dn[w - 1:] = 100 * (sc - al[w - 1:]) / sc
        return up, dn, up - dn
    if len(h) >= w:
        wh = np.lib.stride_tricks.sliding_window_view(h, w)[:, ::-1]               # newest first: argmax = candles since the high
        wl = np.lib.stride_tricks.sliding_window_view(l, w)[:, ::-1]
        up[w - 1:] = 100 * (sc - np.argmax(wh, axis=1)) / sc
        dn[w - 1:] = 100 * (sc - np.argmin(wl, axis=1)) / sc
    return up, dn, up - dn


def _fisher(h, l, n):
    hl2 = (h + l) / 2
    hi, lo = _roll(hl2, n, np.max), _roll(hl2, n, np.min)
    fish = np.full(len(hl2), np.nan)
    if _core.LIB is not None:
        _core.fisher(hl2, hi, lo, fish)
        return fish, _shift(fish, 1)
    pv = pf = 0.0
    for i in range(len(hl2)):
        rng = hi[i] - lo[i]
        if np.isnan(rng) or rng == 0:
            pv = pf = 0.0
            continue
        v = 0.66 * ((hl2[i] - lo[i]) / rng - 0.5) + 0.67 * pv
        v = 0.999 if v > 0.99 else -0.999 if v < -0.99 else v
        f = 0.5 * math.log((1 + v) / (1 - v)) + 0.5 * pf
        fish[i], pv, pf = f, v, f
    return fish, _shift(fish, 1)


def _halftrend(h, l, c, amp, dev_mult):
    """HalfTrend (everget, TradingView): the line, its direction (1 up, −1 down) and the ATR channel around it"""
    L = len(c)
    atr2 = _rma(_tr(h, l, c), 100) / 2
    dev = dev_mult * atr2
    hp, lp = _roll(h, amp, np.max), _roll(l, amp, np.min)
    hma, lma = _sma(h, amp), _sma(l, amp)
    ht, dirn, hi, lo = (np.full(L, np.nan) for _ in range(4))
    if _core.LIB is not None:
        _core.halftrend(h, l, c, hp, lp, hma, lma, dev, ht, dirn, hi, lo)
        return ht, dirn, hi, lo
    trend, nxt, prev_trend = 0, 0, None
    up = down = 0.0
    maxlow, minhigh = (l[0], h[0]) if L else (0.0, 0.0)
    for i in range(L):
        if np.isnan(hp[i]):
            continue
        pl, ph = (l[i - 1], h[i - 1]) if i else (l[i], h[i])
        if nxt == 1:
            maxlow = max(lp[i], maxlow)
            if hma[i] < maxlow and c[i] < pl:
                trend, nxt, minhigh = 1, 0, hp[i]
        else:
            minhigh = min(hp[i], minhigh)
            if lma[i] > minhigh and c[i] > ph:
                trend, nxt, maxlow = 0, 1, lp[i]
        if trend == 0:
            up = down if prev_trend is not None and prev_trend != 0 else max(maxlow, up)
            line = up
        else:
            down = up if prev_trend is not None and prev_trend != 1 else min(minhigh, down)
            line = down
        ht[i], dirn[i], hi[i], lo[i] = line, 1 if trend == 0 else -1, line + dev[i], line - dev[i]
        prev_trend = trend
    return ht, dirn, hi, lo


def _chandelier(h, l, c, n, mult, use_close):
    """Chandelier Exit (everget, TradingView): the trailing long and short stops and the direction"""
    atr = mult * _rma(_tr(h, l, c), n)
    hh = _roll(c if use_close else h, n, np.max)
    ll = _roll(c if use_close else l, n, np.min)
    ls, ss, dirn = (np.full(len(c), np.nan) for _ in range(3))
    if _core.LIB is not None:
        _core.chandelier(c, hh, ll, atr, ls, ss, dirn)
        return ls, ss, dirn
    pls = pss = np.nan
    d = 1
    for i in range(len(c)):
        a, b = hh[i] - atr[i], ll[i] + atr[i]
        if np.isnan(a) or np.isnan(b):
            continue
        lp = a if np.isnan(pls) else pls
        sp = b if np.isnan(pss) else pss
        if i and c[i - 1] > lp:
            a = max(a, lp)
        if i and c[i - 1] < sp:
            b = min(b, sp)
        d = 1 if c[i] > sp else -1 if c[i] < lp else d
        ls[i], ss[i], dirn[i] = a, b, d
        pls, pss = a, b
    return ls, ss, dirn


def _psar(h, l, c, start, inc, mx):
    """Parabolic SAR as TradingView's ta.sar: the stop and the direction (1 = price above it)"""
    L = len(c)
    out, dirn = np.full(L, np.nan), np.full(L, np.nan)
    if L < 2:
        return out, dirn
    if _core.LIB is not None:
        _core.psar(h, l, c, start, inc, mx, out, dirn)
        return out, dirn
    below = c[1] > c[0]
    mm, res, acc = (h[1], l[0], start) if below else (l[1], h[0], start)
    for i in range(1, L):
        first = i == 1
        res = res + acc * (mm - res)
        if below:
            if res > l[i]:
                first, below, res, mm, acc = True, False, max(h[i], mm), l[i], start
        else:
            if res < h[i]:
                first, below, res, mm, acc = True, True, min(l[i], mm), h[i], start
        if not first:
            if below and h[i] > mm:
                mm, acc = h[i], min(acc + inc, mx)
            elif not below and l[i] < mm:
                mm, acc = l[i], min(acc + inc, mx)
        if below:
            res = min(res, l[i - 1], l[i - 2]) if i > 1 else min(res, l[i - 1])
        else:
            res = max(res, h[i - 1], h[i - 2]) if i > 1 else max(res, h[i - 1])
        out[i], dirn[i] = res, 1 if below else -1
    return out, dirn


def _stoch(x, h, l, n):
    hh, ll = _roll(h, n, np.max), _roll(l, n, np.min)
    with np.errstate(all="ignore"):
        return np.where(hh > ll, 100 * (x - ll) / (hh - ll), np.nan)


def _willr(h, l, c, n):
    hh, ll = _roll(h, n, np.max), _roll(l, n, np.min)
    with np.errstate(all="ignore"):
        return np.where(hh > ll, -100 * (hh - c) / (hh - ll), np.nan)


def _stochastic(h, l, c, kp, ks, dp):
    k = _valid(lambda x: _sma(x, ks), _stoch(c, h, l, kp))
    return k, _valid(lambda x: _sma(x, dp), k)


def _stoch_rsi(c, rp, sp, ks, dp):
    raw = _valid(lambda r: _stoch(r, r, r, sp), _rsi(c, rp))
    k = _valid(lambda x: _sma(x, ks), raw)
    return k, _valid(lambda x: _sma(x, dp), k)


def _lastn(o, h, l, c, n):
    """the n candles BEFORE this one as a whole: the first one's open, the highest high, the lowest low, the last close. Quantman's "Last N
    Candles" leaves the candle that just closed out (2027-01-01: every quant that reads it — 1- and 3-minute — matches more trades so:
    Q1893 315 → 332 of 468, its family 81 → 92 of 110, Q1940 58 → 79 of 119), so "close above the last N candles' high" can happen"""
    hi = _shift(_roll(h, n, np.max), 1)
    return _shift(o, n), hi, _shift(_roll(l, n, np.min), 1), np.where(np.isnan(hi), np.nan, _shift(c, 1))


def _mfi(h, l, c, v, n):
    tp = (h + l + c) / 3
    ch = np.diff(tp, prepend=np.nan)
    up = _roll(np.where(ch > 0, tp * v, 0.0), n, np.sum)
    dn = _roll(np.where(ch < 0, tp * v, 0.0), n, np.sum)
    vol = _roll(v, n, np.sum)                                     # no volume in the window = no value (2026-12-31: it said 100, as if all money flowed in)
    with np.errstate(all="ignore"):
        return np.where(vol > 0, np.where(dn > 0, 100 - 100 / (1 + up / dn), 100.0), np.nan)


def _obv(c, v):
    """on balance volume; no value before the first traded volume"""
    return np.where(np.cumsum(v) > 0, np.cumsum(np.sign(np.diff(c, prepend=c[:1])) * v), np.nan)


# ── day-based: the day's open, high, low and close from its minutes ──
def _days(b):
    """(open, high, low, close) of every day; b is on 1-minute bars (D * 375)"""
    N = _n()
    O, H, L, C = (b[k].reshape(-1, N) for k in ("open", "high", "low", "close"))
    have = ~np.isnan(C)
    first = np.where(have.any(axis=1), have.argmax(axis=1), 0)
    last = np.where(have.any(axis=1), N - 1 - have[:, ::-1].argmax(axis=1), 0)
    rows = np.arange(len(C))
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        o, hh, ll, cc = O[rows, first], np.nanmax(H, axis=1), np.nanmin(L, axis=1), C[rows, last]
    none = ~have.any(axis=1)
    for a in (o, hh, ll, cc):
        a[none] = np.nan
    return o, hh, ll, cc


def _per_day(vals):
    """one value a day → every minute of that day"""
    return np.repeat(vals, _n())


def _cpr_levels(cat, h, l, c):
    pv = (h + l + 2 * c) / 4 if cat == "woodie" else (h + l + c) / 3
    rg = h - l
    bc0 = (h + l) / 2
    tc0 = 2 * pv - bc0
    bc, tc = np.fmin(bc0, tc0), np.fmax(bc0, tc0)               # TC is the upper edge of the range, BC the lower
    nan = np.full(len(pv), np.nan)
    if cat == "fibonacci":
        r = [pv + f * rg for f in (0.382, 0.618, 1.0)] + [nan]
        s = [pv - f * rg for f in (0.382, 0.618, 1.0)] + [nan]
    elif cat == "camarilla":
        r = [c + rg * 1.1 / k for k in (12, 6, 4, 2)]
        s = [c - rg * 1.1 / k for k in (12, 6, 4, 2)]
    elif cat == "woodie":
        r = [2 * pv - l, pv + rg, h + 2 * (pv - l), h + 2 * (pv - l) + rg]
        s = [2 * pv - h, pv - rg, l - 2 * (h - pv), l - 2 * (h - pv) - rg]
    else:                                                       # classic (traditional)
        r = [2 * pv - l, pv + rg, h + 2 * (pv - l), 3 * pv + (h - 3 * l)]
        s = [2 * pv - h, pv - rg, l - 2 * (h - pv), 3 * pv - (3 * h - l)]
    out = {"pivot": pv, "bc": bc, "tc": tc}
    out.update({f"r{i + 1}": v for i, v in enumerate(r)})
    out.update({f"s{i + 1}": v for i, v in enumerate(s)})
    return out


def _period_key(days, basis):
    if basis == "week":
        return [tuple(d.isocalendar()[:2]) for d in days]
    if basis == "month":
        return [(d.year, d.month) for d in days]
    return list(range(len(days)))


def _cpr(b, p, day_of_bar, days):
    """Central pivot range from the previous day's / week's / month's high, low and close — classic, Fibonacci, Camarilla or Woodie —
    with its width (% of the pivot) and the range type: 1 narrow (width up to `narrow`), 3 wide (above `wide`), 2 moderate between"""
    o, hh, ll, cc = _days(b)
    D = len(cc)
    basis = p.get("basis", "day")
    keys = _period_key(days, basis) if days is not None and len(days) == D else list(range(D))
    H, L, C = (np.full(D, np.nan) for _ in range(3))            # the previous period's numbers, for every day
    ph = pl = pc = np.nan
    cur_h = cur_l = cur_c = np.nan
    for d in range(D):
        if d and keys[d] != keys[d - 1]:                         # a new period: the one that just ended becomes "previous"
            ph, pl, pc = cur_h, cur_l, cur_c
            cur_h = cur_l = cur_c = np.nan
        H[d], L[d], C[d] = ph, pl, pc
        if not np.isnan(cc[d]):
            cur_h = hh[d] if np.isnan(cur_h) else max(cur_h, hh[d])
            cur_l = ll[d] if np.isnan(cur_l) else min(cur_l, ll[d])
            cur_c = cc[d]
    lv = _cpr_levels(p.get("category", "classic"), H, L, C)
    with np.errstate(all="ignore"):
        lv["width"] = (lv["tc"] - lv["bc"]) / lv["pivot"] * 100
    w = lv["width"]
    lv["range"] = np.where(np.isnan(w), np.nan, np.where(w <= float(p["narrow"]), 1.0, np.where(w > float(p["wide"]), 3.0, 2.0)))
    lv["wide"] = np.where(np.isnan(w), np.nan, (w > float(p["wide"])).astype(float))           # "CPR is wide" — 1 true, 0 false
    lv["narrow"] = np.where(np.isnan(w), np.nan, (w <= float(p["narrow"])).astype(float))
    return {k: _per_day(v) for k, v in lv.items()}


def _yesterday(b, p, *_):
    k = max(1, int(p.get("days", 1)))
    return {f: _per_day(_shift(v, k)) for f, v in zip(("open", "high", "low", "close"), _days(b))}


def _hhmm(t):
    hh, mm = str(t).split(":")
    from ..session import at, of_n
    return at(int(hh) * 60 + int(mm), of_n(_n()))                 # (the market's opening minute: 09:15 NSE · 09:00 MCX)


def _candle_at(b, p, *_):
    """the candle from `start` up to `end` (end not included) of each day — seen from the end of its last minute"""
    N = _n()
    s = min(max(_hhmm(p["start"]), 0), N - 1)
    e = min(max(_hhmm(p["end"]), s + 1), N)
    O, H, L, C = (b[k].reshape(-1, N)[:, s:e] for k in ("open", "high", "low", "close"))
    D = len(O)
    have = ~np.isnan(C)
    rows = np.arange(D)
    first = have.argmax(axis=1)
    last = e - s - 1 - have[:, ::-1].argmax(axis=1)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        vals = {"open": O[rows, first], "high": np.nanmax(H, axis=1), "low": np.nanmin(L, axis=1), "close": C[rows, last]}
    out = {}
    for k, v in vals.items():
        v = np.where(have.any(axis=1), v, np.nan)
        a = np.full((D, N), np.nan)
        a[:, e - 1:] = v[:, None]
        out[k] = a.reshape(-1)
    return out


def _mrc(b, p, *_):
    """Mean Reversion Channel (TradingView's MRC; owner 2026-11-25, "BN 3N - 1 live"): the typical price and the true range, each smoothed
    over `period` (RMA, SMA or EMA); bands at ± π × the inner / outer multiplier × the smoothed range — R1 / S1 inner, R2 / S2 outer"""
    n, f = int(p["period"]), {"rma": _rma, "sma": _sma, "ema": _ema}[p.get("filter", "rma")]

    def g(h, l, c):
        return f((h + l + c) / 3, n), f(_tr(h, l, c), n)
    mid, rng = _valid(g, b["high"], b["low"], b["close"])
    k1, k2 = math.pi * float(p["inner"]), math.pi * float(p["outer"])
    return {"mean": mid, "r1": mid + k1 * rng, "s1": mid - k1 * rng, "r2": mid + k2 * rng, "s2": mid - k2 * rng}


def _tii(c, major, minor):
    """Trend Intensity Index (M. H. Pee): of the last `minor` closes' distances from the `major`-candle average, the share above it — 0 – 100"""
    dev = c - _sma(c, major)
    pos = _roll(np.where(np.isnan(dev), np.nan, np.maximum(dev, 0.0)), minor, np.sum)
    neg = _roll(np.where(np.isnan(dev), np.nan, np.maximum(-dev, 0.0)), minor, np.sum)
    t = pos + neg
    with np.errstate(all="ignore"):
        return np.where(np.isnan(t), np.nan, np.where(t > 0, 100 * pos / np.where(t > 0, t, 1.0), 50.0))


# ── the catalogue: type → (parameters with defaults, outputs, function(bars, params, day_of_bar, days) → {output: bar array}) ──
def _candle(b, p, *_):
    k = int(p.get("shift", 0))
    return {f: _shift(b[f], k) for f in FIELDS if f in b}


def _vwap(b, p, day_of_bar, *_):
    how = p.get("price", "typical")
    tp = {"close": b["close"], "hl2": (b["high"] + b["low"]) / 2, "ohlc4": (b["open"] + b["high"] + b["low"] + b["close"]) / 4}.get(
        how, (b["high"] + b["low"] + b["close"]) / 3)
    v = np.nan_to_num(b.get("volume", np.zeros_like(tp)))
    out = np.full(len(tp), np.nan)
    nb = int(np.count_nonzero(day_of_bar == day_of_bar[0])) if len(day_of_bar) else 0
    if _core.LIB is not None and nb and len(tp) % nb == 0:        # the days' bars in order, nb a day (compute: np.repeat)
        _core.vwap(tp, v, nb, out)
        return {"value": out}
    for d in np.unique(day_of_bar):
        s = day_of_bar == d
        pv, vv = np.nancumsum(tp[s] * v[s]), np.cumsum(v[s])
        with np.errstate(all="ignore"):
            out[s] = np.where(vv > 0, pv / vv, np.nan)
    return {"value": out}


def _donchian(b, p, *_):
    n, lag = int(p.get("period", 20)), 1 if p.get("lag") == "yes" else 0
    hi, lo = _valid(lambda h, l: (_shift(_roll(h, n, np.max), lag), _shift(_roll(l, n, np.min), lag)), b["high"], b["low"])
    return {"upper": hi, "lower": lo, "middle": (hi + lo) / 2}


def _macd(b, p, *_):
    def f(c):
        fast, slow = _ema(c, int(p["fast"])), _ema(c, int(p["slow"]))
        line = fast - slow
        sig = _valid(lambda x: _ema(x, int(p["signal"])), line)
        return line, sig, line - sig
    m, s, h = _valid(f, b["close"])
    return {"macd": m, "signal": s, "histogram": h}


def _bollinger(b, p, *_):
    n, k = int(p["period"]), float(p["deviation"])
    mid, sd = _part(("bollinger", n), lambda: (_valid(lambda c: _sma(c, n), b["close"]), _valid(lambda c: _std(c, n), b["close"])))
    return {"upper": mid + k * sd, "middle": mid, "lower": mid - k * sd}


def _keltner(b, p, *_):
    def f(h, l, c):
        mid = _part(("ema", int(p["length"])), lambda: _ema(c, int(p["length"])))
        rng = _part(("atr_rma", int(p["atr_length"])), lambda: _rma(_tr(h, l, c), int(p["atr_length"])))
        k = float(p["multiplier"])
        return mid + k * rng, mid, mid - k * rng
    u, m, lo = _valid(f, b["high"], b["low"], b["close"])
    return {"upper": u, "middle": m, "lower": lo}


def _ichimoku(b, p, *_):
    def dc(h, l, n):
        return (_roll(h, n, np.max) + _roll(l, n, np.min)) / 2

    def f(h, l):
        conv, base = dc(h, l, int(p["conversion"])), dc(h, l, int(p["base"]))
        la, lb = (conv + base) / 2, dc(h, l, int(p["span"]))
        k = max(0, int(p["displacement"]) - 1)                    # the cloud drawn displacement − 1 candles ahead, as TradingView
        return conv, base, _shift(la, k), _shift(lb, k), la, lb
    r = _valid(f, b["high"], b["low"])
    return dict(zip(("conversion", "base", "span_a", "span_b", "lead_a", "lead_b"), r))


def _hma(c, n):
    half = _wma(c, max(1, n // 2))
    full = _wma(c, n)
    return _valid(lambda x: _wma(x, max(1, int(math.sqrt(n)))), 2 * half - full)


def _vol(b):
    return b.get("volume", np.full(len(b["close"]), np.nan))


CATALOGUE = {
    # price & moving averages
    "candle": ({"shift": 0}, FIELDS, _candle),
    "lastn": ({"period": 15}, ("open", "high", "low", "close"),
              lambda b, p, *_: dict(zip(("open", "high", "low", "close"), _valid(lambda o, h, l, c: _lastn(o, h, l, c, int(p["period"])),
                                                                             b["open"], b["high"], b["low"], b["close"])))),
    "yesterday": ({"days": 1}, ("open", "high", "low", "close"), _yesterday),
    "candle_at": ({"start": "09:15", "end": "09:16"}, ("open", "high", "low", "close"), _candle_at),
    # owner 2026-12-20 (Quantman's "Days To Expire"): trading days from today to the option expiry of this kind (0 on the expiry day) — worked
    # out from the market's own expiry dates by sim.Run.indicator (no prices: compute() is never called for it)
    "dte": ({"expiry": "current_month"}, ("value",), None),
    "sma": ({"period": 20}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: _sma(c, int(p["period"])), b["close"])}),
    "ema": ({"period": 20}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: _ema(c, int(p["period"])), b["close"])}),
    "wma": ({"period": 20}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: _wma(c, int(p["period"])), b["close"])}),
    "hma": ({"period": 20}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: _hma(c, int(p["period"])), b["close"])}),
    "vwap": ({"price": "typical"}, ("value",), _vwap),
    # trend
    "supertrend": ({"period": 10, "multiplier": 3}, ("value", "direction"),
                   lambda b, p, *_: dict(zip(("value", "direction"), _valid(lambda h, l, c: _supertrend(h, l, c, int(p["period"]), float(p["multiplier"])),
                                                                           b["high"], b["low"], b["close"])))),
    "halftrend": ({"amplitude": 2, "deviation": 2}, ("value", "direction", "upper", "lower"),
                  lambda b, p, *_: dict(zip(("value", "direction", "upper", "lower"), _valid(
                      lambda h, l, c: _halftrend(h, l, c, int(p["amplitude"]), float(p["deviation"])), b["high"], b["low"], b["close"])))),
    "chandelier": ({"period": 22, "multiplier": 3, "use_close": "yes"}, ("long_stop", "short_stop", "direction"),
                   lambda b, p, *_: dict(zip(("long_stop", "short_stop", "direction"), _valid(
                       lambda h, l, c: _chandelier(h, l, c, int(p["period"]), float(p["multiplier"]), p.get("use_close") != "no"),
                       b["high"], b["low"], b["close"])))),
    "psar": ({"start": 0.02, "increment": 0.02, "maximum": 0.2}, ("value", "direction"),
             lambda b, p, *_: dict(zip(("value", "direction"), _valid(
                 lambda h, l, c: _psar(h, l, c, float(p["start"]), float(p["increment"]), float(p["maximum"])), b["high"], b["low"], b["close"])))),
    "adx": ({"di_length": 14, "adx_smoothing": 14}, ("adx", "plus_di", "minus_di"),
            lambda b, p, *_: dict(zip(("adx", "plus_di", "minus_di"), _valid(
                lambda h, l, c: _adx(h, l, c, int(p["di_length"]), int(p["adx_smoothing"])), b["high"], b["low"], b["close"])))),
    "aroon": ({"period": 14}, ("up", "down", "oscillator"),
              lambda b, p, *_: dict(zip(("up", "down", "oscillator"), _valid(lambda h, l: _aroon(h, l, int(p["period"])), b["high"], b["low"])))),
    "ichimoku": ({"conversion": 9, "base": 26, "span": 52, "displacement": 26}, ("conversion", "base", "span_a", "span_b", "lead_a", "lead_b"), _ichimoku),
    "macd": ({"fast": 12, "slow": 26, "signal": 9}, ("macd", "signal", "histogram"), _macd),
    # momentum
    "rsi": ({"period": 14}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: _rsi(c, int(p["period"])), b["close"])}),
    "stochastic": ({"k_period": 14, "k_smooth": 3, "d_period": 3}, ("k", "d"),       # (%K over 3 candles, as Quantman's: lines.K_SMOOTH)
                   lambda b, p, *_: dict(zip(("k", "d"), _valid(lambda h, l, c: _stochastic(h, l, c, int(p["k_period"]), int(p["k_smooth"]), int(p["d_period"])),
                                                                b["high"], b["low"], b["close"])))),
    "stoch_rsi": ({"rsi_period": 14, "stoch_period": 14, "k_smooth": 3, "d_period": 3}, ("k", "d"),
                  lambda b, p, *_: dict(zip(("k", "d"), _valid(lambda c: _stoch_rsi(c, int(p["rsi_period"]), int(p["stoch_period"]), int(p["k_smooth"]),
                                                                                int(p["d_period"])), b["close"])))),
    "cci": ({"period": 20}, ("value",), lambda b, p, *_: {"value": _valid(lambda h, l, c: _cci(h, l, c, int(p["period"])), b["high"], b["low"], b["close"])}),
    "williams_r": ({"period": 14}, ("value",),
                   lambda b, p, *_: {"value": _valid(lambda h, l, c: _willr(h, l, c, int(p["period"])), b["high"], b["low"], b["close"])}),
    "tii": ({"major": 60, "minor": 30}, ("value",),
            lambda b, p, *_: {"value": _valid(lambda c: _tii(c, int(p["major"]), int(p["minor"])), b["close"])}),
    "fisher": ({"period": 9}, ("fisher", "trigger"),
               lambda b, p, *_: dict(zip(("fisher", "trigger"), _valid(lambda h, l: _fisher(h, l, int(p["period"])), b["high"], b["low"])))),
    "roc": ({"period": 9}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: 100 * (c - _shift(c, int(p["period"]))) / _shift(c, int(p["period"])), b["close"])}),
    "momentum": ({"period": 10}, ("value",), lambda b, p, *_: {"value": _valid(lambda c: c - _shift(c, int(p["period"])), b["close"])}),
    # volatility & bands
    "atr": ({"period": 14, "smoothing": "wilder"}, ("value",),
            lambda b, p, *_: {"value": _valid(lambda h, l, c: _atr(h, l, c, int(p["period"]), p.get("smoothing", "wilder")), b["high"], b["low"], b["close"])}),
    "bollinger": ({"period": 20, "deviation": 2}, ("upper", "middle", "lower"), _bollinger),
    "keltner": ({"length": 20, "multiplier": 2, "atr_length": 10}, ("upper", "middle", "lower"), _keltner),
    "donchian": ({"period": 20, "lag": "no"}, ("upper", "middle", "lower"), _donchian),
    "mrc": ({"period": 200, "filter": "rma", "inner": 1, "outer": 2.415}, ("mean", "r1", "s1", "r2", "s2"), _mrc),
    # levels
    "cpr": ({"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5},
            ("pivot", "bc", "tc", "r1", "r2", "r3", "r4", "s1", "s2", "s3", "s4", "width", "range", "wide", "narrow"), _cpr),
    # volume (futures and options; the index has none)
    "mfi": ({"period": 14}, ("value",),
            lambda b, p, *_: {"value": _valid(lambda h, l, c, v: _mfi(h, l, c, v, int(p["period"])), b["high"], b["low"], b["close"], _vol(b))}),
    "obv": ({}, ("value",),
            lambda b, p, *_: {"value": _valid(_obv, b["close"], _vol(b))}),
}
# the choices a setting can take (the rest are numbers; candle_at's start / end are times like 09:15)
CHOICES = {
    "cpr": {"basis": ("day", "week", "month"), "category": ("classic", "fibonacci", "camarilla", "woodie")},
    "dte": {"expiry": ("current_week", "next_week", "current_month", "next_month")},
    "vwap": {"price": ("typical", "close", "hl2", "ohlc4")},
    "atr": {"smoothing": ("wilder", "sma", "ema")},
    "donchian": {"lag": ("no", "yes")},
    "chandelier": {"use_close": ("yes", "no")},
    "mrc": {"filter": ("rma", "sma", "ema")},
}
TIMES = {"candle_at": ("start", "end")}


def warmup_bars(spec, N=None):
    """the bars an indicator needs before its value has settled — where it began no longer moves it by 1 % (owner 2026-11-21: "1-hour
    candles with a 100 lookback need much more data"): Wilder smoothing (RSI, ATR, Super Trend, ADX) ≈ 4.6 × the period, an EMA ≈ 2.3 ×,
    a plain window (SMA, Bollinger, CCI, Donchian) exactly its period; + the candles back any condition looks"""
    N = N or _n()
    t, p = spec["type"], {**CATALOGUE[spec["type"]][0], **(spec.get("params") or {})}
    n = int(p.get("period", 0)) if not isinstance(p.get("period", 0), str) else 0
    g = lambda k, d=0: int(float(p.get(k, d)))                            # noqa: E731
    need = {"rsi": 5 * n, "atr": 5 * n, "supertrend": 5 * n, "ema": 3 * n, "macd": 3 * g("slow", 26) + 3 * g("signal", 9),
            "sma": n, "wma": n, "hma": n + int(math.sqrt(max(n, 1))), "bollinger": n, "cci": n, "donchian": n + 1, "candle": g("shift") + 1,
            "lastn": n + 1, "adx": 5 * (g("di_length") + g("adx_smoothing")), "aroon": n + 1, "williams_r": n, "fisher": n + 20,
            "keltner": max(3 * g("length"), 5 * g("atr_length")), "ichimoku": g("span") + g("displacement"), "halftrend": 500,
            "chandelier": 5 * n, "psar": 50, "stochastic": g("k_period") + g("k_smooth") + g("d_period"),
            "stoch_rsi": 5 * g("rsi_period") + g("stoch_period") + g("k_smooth") + g("d_period"), "roc": n + 1, "momentum": n + 1, "mfi": n + 1,
            "mrc": (n if p.get("filter") == "sma" else 5 * n), "tii": g("major") + g("minor"),
            "cpr": {"week": 9, "month": 44}.get(p.get("basis"), 0) * N, "yesterday": (g("days", 1) - 1) * N}.get(t, 0)
    need += max([int(k) for _, k in spec.get("agos") or []] or [0])
    return need + (10 if spec.get("chart") == "heikin_ashi" else 0)


def warmup_days(spec, n=None):
    """the trading days of history an indicator needs before the first trade (a day has 375 minutes ÷ the timeframe bars; + 1 day so
    yesterday is always there — CPR, the first bars of the day)"""
    tf = 1 if spec["type"] in DAILY else int(spec.get("tf", 1))
    N = n or _n()
    return math.ceil(warmup_bars(spec, N) / math.ceil(N / tf)) + 1


def compute(spec, base, days=None):
    """one indicator → {output: 1-minute array (D * N)}, plus "<output>@<k>" for every [output, k] in spec["agos"] (the value k candles
    back). base = (D, N, F) minute fields of its source (index, futures or an option); days = their dates (weekly / monthly CPR)."""
    typ = spec["type"]
    defaults, outs, fn = CATALOGUE[typ]
    params = {**defaults, **(spec.get("params") or {})}
    tf = 1 if typ in DAILY else int(spec.get("tf", 1))
    D, N = base.shape[0], base.shape[1]
    tok = _NDAY.set(N)                                            # (the day's length for the helpers: this data's)
    try:
        return _compute(spec, base, days, typ, params, fn, tf, D, N)
    finally:
        _NDAY.reset(tok)


def compute_bars(spec, base, days, want):
    """compute()'s outputs `want` ("out" or "out@k") before they are read into minutes: one value a candle of the indicator's interval —
    the optimizer's grid keeps thousands of variants so, and its threads read them into minutes (core/src/sweep.rs slot_arr). Not for the
    day-based types and the candle type (a k-minute candle has no value between its closes)"""
    typ = spec["type"]
    defaults, _, fn = CATALOGUE[typ]
    tf, D, N = int(spec.get("tf", 1)), base.shape[0], base.shape[1]
    tok = _NDAY.set(N)
    try:
        res = _values(spec, base, days, {**defaults, **(spec.get("params") or {})}, fn, tf, D, True)[0]
    finally:
        _NDAY.reset(tok)
    return {w: _shift(res[w.split("@")[0]], int(w.split("@")[1])) if "@" in w else res[w] for w in want}


# 2026-12-26 (owner: "move the indicator to Rust"): whole indicators on the core, many variants at once on its threads (core/src/indv.rs; the
# formulas above stay the reference, indv_cmp.py holds the two equal); LENS_IV=0 = off. Aroon only as Quantman's
IV = os.environ.get("LENS_IV", "1") != "0"


def on_core(spec):
    """does the core work this indicator out whole (else the formulas above)"""
    return IV and _npx() and spec["type"] in _core.IV and spec.get("source") != "opt" and \
        not (spec["type"] == "aroon" and os.environ.get("LENS_AROON") == "tv")


def core_source(base, tf, chart, cap=600e6):
    """a source's candles on the core, for compute_bars_many"""
    b, _ = bars(base, tf, True)
    return _core.Vars(heikin_ashi(b) if chart == "heikin_ashi" else b, cap)


def compute_bars_many(src, specs, want, arrs, threads):
    """compute_bars for many variants of one type on one source (core_source): the outputs `want` into the arrays at these addresses.
    False = the core does not take them"""
    typ = specs[0]["type"]
    defaults, names, _ = CATALOGUE[typ]
    outs = [(names.index(w.split("@")[0]), int(w.split("@")[1]) if "@" in w else 0) for w in want]
    return src.run(typ, [{**defaults, **(x.get("params") or {})} for x in specs], outs, arrs, threads)


def _values(spec, base, days, params, fn, tf, D, share=False):
    """an indicator's outputs, one value a candle, and the candles a day"""
    b, nb = bars(base, tf, share)
    if spec.get("chart") == "heikin_ashi":
        b = heikin_ashi(b)
    day_of_bar = np.repeat(np.arange(D), nb)
    _CUR[:] = [(id(base), base.shape, tf, spec.get("chart") or "candle"), base]
    try:
        return fn(b, params, day_of_bar, list(days) if days is not None else None), nb
    finally:
        _CUR[:] = [None, None]


def _compute(spec, base, days, typ, params, fn, tf, D, N):
    res, nb = _values(spec, base, days, params, fn, tf, D)
    out = {k: to_minutes(v, D, tf) for k, v in res.items()}
    # "close~" (strategy.HELD): the candle's value inside a formula — its last completed candle's, all the time (2026-12-31, below)
    for o, k in spec.get("agos") or []:
        v = res[o.rstrip("~^")]
        v = to_minutes(_shift(v, int(k)) if k else v, D, tf)
        if o.endswith("^"):                                       # (strategy._open_candles: not known at the new day's first price)
            v = np.array(v, dtype=np.float64)
            v[N - 1::N] = np.nan
        out[f"{o}@{int(k)}" if k else o] = v
    if typ == "candle" and tf > 1:
        # a k-minute candle is known when it closes (owner 2026-11-25, "BN 3N - 1 live": all 174 of Quantman's entries sit on a 3-minute
        # close although the entry also reads 1-minute RSIs) — between its closes it has no value, so a condition on it is true only then
        fresh = np.zeros(N, bool)
        fresh[np.minimum((np.arange(nb) + 1) * tf, N) - 1] = True
        stale = ~np.tile(fresh, D)
        # … but a formula (Math) reads the last completed candle's value until the next one closes, as Quantman does (owner 2026-12-31, Q1893:
        # 468 Quantman legs against 211 — its exit is a formula of a 3-minute candle; 22 exports compared, only formulas hold the value)
        for k, v in out.items():
            if "~" not in k:
                v[stale] = np.nan
    return out

