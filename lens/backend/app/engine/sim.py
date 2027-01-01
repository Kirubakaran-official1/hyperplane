"""The backtest simulation (first version: intraday, one trade at a time).

  · every condition is evaluated for all minutes at once (whole-array maths); the minute loop only runs where something can happen:
    looking for the next entry of a day, and the minutes a trade is open
  · a signal is read at the close of minute t. Fills (owner 2026-11-25: "make it equal to the Quantman engine" — its BANKNIFTY trade list
    fills at the last traded price at the signal, hh:mm:00, and a stop loss exactly at its level): options.fill "signal" (the default) —
    orders at the close of minute t (stamped t + 1), stop loss / take profit at their exact level; "next_open" — orders at the OPEN of
    minute t + 1, a stop loss / take profit at its level or the minute's open when it opened beyond it (stricter). A held positional
    trade's 09:15 minute always fills a gap at the open (the night moved it)
  · never on the 09:15 candle's close (owner 2026-11-25: "no entry on the 09:15 close — trades start from the 09:16 close, intraday and
    positional"): the first entry signal is the 09:16 close (filled at 09:17); a positional trade held overnight reads its Exit when,
    adjustments, transaction / daily targets and re-entries from the 09:16 close too — its stop loss / take profit levels work from the
    open as always (an order resting at the exchange). options.signal_0915 (owner 2026-11-25, "__Bn Ce New copy-38": Quantman enters
    at 09:16:00 on the 09:15 candle's close): that quant's signals start from the 09:15 close
  · conditions read left to right, as Quantman ("A OR B AND C" = "(A OR B) AND C"); a stop loss level sits on the 5-paise tick,
    towards the entry (as Quantman: 18 % below ₹287.75 is ₹236.00)
  · cases are checked in order — the first one whose entry is true opens all its legs; nothing else opens until that trade is over
  · a trade ends when its case's exit condition is true (all legs closed at the next minute's open), when every leg has hit its stop loss
    or take profit (inside the minute: a stop loss and a take profit in the same minute count as the stop loss), or at the end time
  · strikes: ATM = the listed strike nearest the index; ITM / OTM n = n listed strikes away (CE: ITM is lower; PE: ITM is higher);
    premium = the strike whose premium at the entry minute is nearest ₹X, at or below it, or at or above it — the crossing nearest the
    ATM (by_premium) — a strike not traded yet today at its last price the day before (with_carry); "ind" = the contract an option
    indicator watched that day (optind.py), its expiry and CE / PE
  · quantity = lots × today's lot size of the index (owner 2026-11-21)
  · slippage (owner 2026-11-21): one percentage on every fill — a buy fills that much higher, a sell that much lower, at entry and exit;
    stop loss / take profit levels are measured from the filled entry price
  · illiquid (owner 2026-11-21: "starting and ending there is no movement — the same price without any movement in the middle"): a leg
    whose open, high, low and close stayed one price from its entry minute to its exit minute; a trade with such a leg is illiquid
  · each trade keeps where its legs were (ref) and its minutes, so its minute-by-minute profit can be drawn later (trade_path), and its
    best and worst moment (peak / low, marked at each minute's close)
  · owner 2026-11-24 — inside a trade, minute by minute:
      trailing stop loss: after the minute's stop loss / take profit check, the stop moves for the next minute — every X % the price
        moved the leg's way (its best so far, of the entry price) the stop moves Y % of the entry price; with Book profit, at P1 % profit
        the stop locks P2 % once, then every X % beyond P1 it moves Y % more
      transaction targets: the whole trade's profit at the minute's close (pct of the money at entry · ₹ · the legs' points added)
      daily targets: the day's closed trades + the open one, in ₹ — reached: everything closes and the day trades no more
      Exit when / adjustments may read the legs' own numbers (profit %, exited, entry time … — LEG_FIELDS); such a condition is worked
        out minute by minute, the others for all minutes at once as before
      adjustments: each at most once a trade, its orders (open a new leg / close a leg) at the next minute's open; a trade whose legs
        are all closed stays open only while an adjustment that opens legs has not fired yet (until the end time)
  · positional (owner 2026-11-24: "based on the expiry it needs to close"): the trade is not closed at the end time — it is held overnight
    (watched to 15:29, stop losses checked at the next day's open as usual) and closed at the end time of the day N trading days before
    the nearest expiry of its open legs (0 = on the expiry day), or on the last day of the test. A held leg keeps its contract: each day
    the same expiry and strike (a futures leg the same expiry). One trade at a time still: no new entry while one is held.
  · re-entry (owner 2026-11-24): a leg closed by its stop loss / take profit opens again — "asap": at the next minute's open by its own
    strike rule; "cost": the same contract, at the next minute's open after a minute closes back at its entry price (the trade stays open
    meanwhile, until the end time). The new leg keeps the leg number (conditions read the latest one) and its own stop loss / take profit;
    it can re-enter again while times are left. A leg closed by the exit condition, a target or an adjustment does not re-enter.
  · Quantman's four steps a minute (owner 2026-12-31: "the lens must work similar like the quant man"; its exports stamp every order :14, :29,
    :44 or :00): a minute = its first price → along the index its high → its low (a PE the other way) → its close, and one order a step. At
    the first three steps the indicators are the last closed minute's. So: right after an entry the next step already reads Exit when and the
    adjustments that only close (true at the entry = sold at once); after an exit the next step may enter again (the strike picked from that
    step's prices); a touched adjustment is read at the first price, the low / high and the close; an adjustment's new leg opens at the next
    minute's first price ("Next Minute Start") and the closing adjustments are read again a step later. Backtests only (Run.ticks), not
    Lens Live and not "next_open" fills
"""
import json
import math
import os
import warnings
from bisect import bisect_right
from datetime import date, timedelta

import numpy as np

from . import core
from .indicators import N, compute
from .market import NoData
from .optind import STEP, option_indicator, pick


RUST_COND = os.environ.get("LENS_RUST_COND", "1") != "0"   # round 66: the optimizer's conditions on the core (Run.cond_b)
FIRST = 1                                                         # the first minute whose close can signal: 09:16
TICK = 0.05                                                       # the price step of index options and futures
TICKS = os.environ.get("LENS_TICKS", "1") != "0"                  # Quantman's four steps a minute (Run.ticks); 0 = the rules before 2026-12-31 (tests)
FIELD = {False: (0, 1, 2), True: (0, 2, 1)}                       # the price at step 0 / 1 / 2 (open, then along the index: a PE's low comes first)
TRIG = {"sl": ("stop loss", "trailing stop loss"), "tp": ("take profit",), "any": ("stop loss", "trailing stop loss", "take profit")}


def is_pe(L):
    ref = L.get("ref") or ()
    return len(ref) > 3 and ref[0] == "opt" and ref[3] == "PE"


def tick_of(script, fut=False):
    """a script's price step: an MCX contract's own (fyers.INDICES tick_opt / tick_fut), else 5 paise"""
    from .. import fyers as fy
    m = fy.INDICES.get(script) or {}
    return float(m.get("tick_fut" if fut else "tick_opt") or 0) or TICK


def decimals(tick):
    """the decimals a price of this step has, at least 2 (NSE, MCX) — Delta's XRP moves by 0.0001, DOGE by 0.000001 (2027-01-01)"""
    return max(2, math.ceil(-math.log10(tick) - 1e-9)) if tick and tick > 0 else 2


def on_tick(level, d, tick=TICK):
    """a stop loss level on the price step, towards the entry — as Quantman (owner 2026-11-25: its 12 stop-loss exits of "__Bn Ce New
    copy-38" are all 18 % below the entry rounded up to 5 paise: ₹287.75 → ₹236.00, not ₹235.955; the trailed ₹267.385 → ₹267.40)"""
    nd = decimals(tick)
    q = round(level, nd + 2) / tick                               # (the minutes are stored as float32: ₹34.40 reads ₹34.4000015)
    return round((math.ceil(q - 1e-6) if d == 1 else math.floor(q + 1e-6)) * tick, nd)


def with_carry(today, yday, ci, always):
    """each strike's price at the signal: today's last trade, else its last price the day before — Quantman's last traded price (owner
    2026-11-25, "__Bn Ce New copy-38": on 5 Jul 2022 at 09:17 it bought 35200 CE at ₹307.05, that contract's close the day before).
    always = False (a premium pick after the first two minutes): yesterday's price counts only where it still fits between today's traded
    strikes (no dearer strike above it, no cheaper one below it for a CE) — Fyers' minutes miss some early trades Quantman's feed has, and
    such a price would pick a strike Quantman saw trading higher (4 Oct 2022 09:18: 40100 CE ₹265.85 yesterday, ~₹420 that morning).
    Measured: copy-38 99.5 % of Quantman's profit (was 88 %), the ₹300-premium quant 95 % (was 93 %)"""
    if core.LIB is not None and today.dtype == np.float64 and today.ndim == 1:      # the same loop on the Rust core
        out = np.empty_like(today)
        core.with_carry(today, yday, ci, always, out)
        return out
    out = today.copy()
    for k in np.flatnonzero(np.isnan(today) & ~np.isnan(yday)):
        if not always:
            dear, cheap = (today[:k], today[k + 1:]) if ci == 0 else (today[k + 1:], today[:k])
            if (not np.isnan(dear).all() and yday[k] > np.nanmin(dear)) or (not np.isnan(cheap).all() and yday[k] < np.nanmax(cheap)):
                continue
        out[k] = yday[k]
    return out


def ltp(series, u):
    """the last traded price at the close of minute u (the latest close up to it); NaN when none yet"""
    c = series[:u + 1, 3]
    c = c[~np.isnan(c)]
    return float(c[-1]) if len(c) else np.nan


def ltp_rows(closes):
    """each row's last traded price (its latest non-missing close); NaN for a row with none"""
    if core.LIB is not None and closes.dtype == np.float32 and closes.ndim == 2 and closes.shape[1] > 0 and closes.strides[0] % 4 == 0 \
            and closes.strides[1] % 4 == 0:
        out = np.empty(closes.shape[0])
        core.ltp_rows(closes, out)
        return out
    ok = ~np.isnan(closes)
    last = np.where(ok, np.arange(closes.shape[1]), -1).max(axis=1)
    out = closes[np.arange(len(closes)), np.maximum(last, 0)].astype(np.float64)
    out[last < 0] = np.nan
    return out


def reads_legs(c):
    """True when a condition reads a leg's own numbers (then it is worked out minute by minute)"""
    def has(o):
        return "leg" in o or ("math" in o and (has(o["math"][0]) or has(o["math"][2]))) or             ("cond" in o and any(has(t["left"]) or has(t.get("right") or {}) for t in o["cond"]["terms"]))
    return bool(c) and any(has(t["left"]) or has(t.get("right") or {}) for t in c["terms"])


# an adjustment reading a leg's profit / loss / price is "touched" inside the minute (owner 2026-12-24, Q795 vs Qubit "BN PE 3N LE Live Copy 1"):
# Qubit / Quantman checks such a leg number against every price the leg traded in the minute — a "profit % ≤ −1.3" against the minute's LOW
# (2023-12-20: 13:30 low 470.55 = its exit 13:30:29 at 470.55; 2021-12-17 09:24 low 478.00; 2024-01-08 14:27 low 450.85), a "profit % ≥ 30" against
# its HIGH (2023-01-25: the 09:33 high 635.25 ≥ 632 → the second add at 09:34:14; the close only at 09:35) — while the indicators and the time
# of day are the last closed minute's. When it fires, the leg it read is closed in that minute at that very price; legs it opens come at the
# next minute, as before. Exit when, the transaction / daily targets and adjustments reading nothing of a leg's price are unchanged.
PRICE_FIELDS = ("profit_pct", "loss_pct", "profit_amount", "loss_amount", "profit_pts", "loss_pts", "ltp")


def touches(c):
    """the legs whose profit / loss / price a condition compares directly (a side that is just that leg number, under > < ≥ ≤) — the
    condition is touched inside the minute while one of them is OPEN (a closed leg's number is its exit's: nothing moves in the minute —
    BN 3N's "the PE closed under 20 % profit" stays read at the close, as Quantman: its CE entries 74 of 76 to the minute)"""
    if not c:
        return frozenset()
    return frozenset(t[k]["leg"] for t in c["terms"] for k in ("left", "right") if isinstance(t.get(k), dict) and "leg" in t[k]
                     and t[k].get("field") in PRICE_FIELDS and t["op"] in ("above", "below", "at_or_above", "at_or_below"))


def has_clock(c):
    """True when a condition reads the time of day"""
    def has(o):
        return "clock" in o or ("math" in o and (has(o["math"][0]) or has(o["math"][2]))) or \
            ("cond" in o and any(has(t["left"]) or has(t.get("right") or {}) for t in o["cond"]["terms"]))
    return bool(c) and any(has(t["left"]) or has(t.get("right") or {}) for t in c["terms"])


def fut_name(idx, exp):
    """a future's name on the pages: a Delta Exchange perpetual (stored as expiry 2099-12-31) never expires"""
    return f"{idx} perpetual" if str(exp).startswith("2099") else f"{idx} FUT {exp}"


def hhmm(m, N=375):
    """minute of the day → "HH:MM" on its market (a day of N minutes: NSE opens 09:15, MCX 09:00 — round 58)"""
    from ..session import of_n
    t = of_n(N)["open_min"] + int(m)
    if N == 1440:                                                 # (Delta's day runs over midnight)
        t %= 1440
    return f"{t // 60:02d}:{t % 60:02d}"


class Cancelled(Exception):
    pass


class Paused(Exception):
    """owner 2026-12-05: an optimization paused — what it did is saved (opt_checkpoints + the work folder) and Resume carries on from it"""


def by_premium(prices, atm, cp, X, side):
    """the strike (index) for "premium nearest / at or below / at or above ₹X". Count from the cheap end — the far out-of-the-money strikes
    — towards the dear ones and stop at the first strike costing ₹X or more: "above" is that strike, "below" the one before it, "nearest"
    the closer of the two. A deep in-the-money strike whose stale price happens to sit near ₹X is never reached. Learned from 2,189 Quantman
    entries of 20 quants (2027-01-01, Q1940): on a morning gap the strikes near the money have not traded yet and carry yesterday's far
    lower price; Quantman does not take those, it takes the first one from the cheap end. Counting from the ATM (before core 45) bought
    them: Q1940 showed ₹6.8 L against Quantman's ₹3.9 L. With every strike traded both ways give the same strike. `atm` is not read any
    more (kept for the callers). None = no such strike."""
    order = np.arange(len(prices)) if cp == "PE" else np.arange(len(prices))[::-1]          # along `order` the premium rises
    order = order[~np.isnan(prices[order])]
    if not len(order):
        return None
    p = prices[order]
    up = np.flatnonzero(p >= X)
    hi = int(up[0]) if len(up) else None                                                    # the first at ₹X or more
    if hi is not None and p[hi] == X:
        return int(order[hi])
    lo = (hi if hi is not None else len(p)) - 1                                             # the one just before it
    lo = lo if lo >= 0 else None
    if side == "above":
        k = hi
    elif side == "below":
        k = lo
    else:
        k = min([i for i in (lo, hi) if i is not None], key=lambda i: abs(p[i] - X), default=None)
    return None if k is None else int(order[k])


def leg_curve(series, entry, d, qty, em, xm, pnl, out, lem=None, px0=None):
    """one leg's profit at the close of each minute em … out; from its exit minute xm on, what it made. lem = the leg's own entry minute
    (a leg an adjustment opened later): 0 before it. px0 = its last price before em (a held leg's day after the first)"""
    lem = em if lem is None else max(em, lem)
    c = series[lem:out + 1, 3].astype(np.float64)
    pos = np.where(~np.isnan(c), np.arange(len(c)), -1)
    np.maximum.accumulate(pos, out=pos)
    px = np.where(pos >= 0, c[np.maximum(pos, 0)], entry if px0 is None else px0)
    v = (px - entry) * d * qty
    v[max(0, xm - lem):] = pnl
    return np.concatenate([np.zeros(lem - em), v]) if lem > em else v


def trade_curves(legs, segs, series_of, N=N):
    """each leg's profit at each minute's close over the trade's days — segs = [(day index, first minute, last minute)]; a leg has entry,
    dir, qty, pnl and eg / xg (its entry / exit as day index × 375 + minute); series_of(j, day index) = leg j's minutes that day or None"""
    out, last = [[] for _ in legs], [None] * len(legs)
    for di, m0, m1 in segs:
        g0 = di * N
        for j, L in enumerate(legs):
            if L["eg"] > g0 + m1:
                out[j].append(np.zeros(m1 - m0 + 1))
            elif L["xg"] < g0 + m0:
                out[j].append(np.full(m1 - m0 + 1, float(L["pnl"])))
            else:
                s = series_of(j, di)
                s = np.full((N, 4), np.nan) if s is None else s
                lem = L["eg"] - g0 if L["eg"] >= g0 else m0
                out[j].append(leg_curve(s, L["entry"], L["dir"], L["qty"], m0, L["xg"] - g0, L["pnl"], m1, lem, last[j]))
                c = s[lem:m1 + 1, 3]
                c = c[~np.isnan(c)]
                if len(c):
                    last[j] = float(c[-1])
    return [np.concatenate(v) for v in out]


def flat(series, em, xm):
    """True when the instrument's price did not move at all from minute em to minute xm (illiquid)"""
    seg = series[em:xm + 1, :4]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        hi, lo = np.nanmax(seg), np.nanmin(seg)
    return bool(not np.isfinite(hi) or hi == lo)


def old_price(L, N, slip):
    """True when a leg was entered at a price of an earlier day nobody could trade at (owner 2027-01-01, "no fake profits"): the contract had not
    traded yet that day and the price was not there in the entry minute either. Counted as illiquid (left out of the numbers and the searches)"""
    s, em = L["s"].get(L["eg"] // N), L["eg"] % N
    if s is None or (em and not np.isnan(s[:em, 3]).all()):
        return False
    hi, lo, px = float(s[em, 1]), float(s[em, 2]), L["entry"] / (1 + L["dir"] * slip)
    return not (lo - 0.011 <= px <= hi + 0.011)                       # (no trade in that minute: nan → True)


def trade_path(idx, t, root=None):
    """a stored trade's profit minute by minute (the result page's trade chart): the times, the total and each leg"""
    from .market import instrument_minutes
    from ..session import of as session_of
    N = session_of(idx)["n"]                                          # (the market's day: NSE 375 · MCX 895)
    days = t.get("days") or [t["day"]]                               # a positional trade: every day it was held
    pos, em, out, last = {d: k for k, d in enumerate(days)}, t["em"], t["xm"], len(days) - 1
    segs = [(k, em if k == 0 else 0, out if k == last else N - 1) for k in range(len(days))]
    meta = [{"entry": L["entry"], "dir": 1 if L["action"] == "buy" else -1, "qty": L["qty"], "pnl": L["pnl"],
             "eg": pos.get(L.get("ed"), 0) * N + L.get("em", em), "xg": pos.get(L.get("xd"), last) * N + L["xm"]} for L in t["legs"]]

    def series_of(j, k):
        try:
            return instrument_minutes(t["legs"][j].get("script") or idx, date.fromisoformat(days[k]), t["legs"][j]["ref"], root)
        except NoData:
            if len(days) == 1:
                raise
            return None
    legs = trade_curves(meta, segs, series_of, N)
    total = np.sum(legs, axis=0)
    times = [(f"{date.fromisoformat(days[k]):%d %b} " if len(days) > 1 else "") + hhmm(m, N) for k, a, b in segs for m in range(a, b + 1)]
    return {"times": times, "total": np.round(total, 2).tolist(),
            "legs": [{"name": f"Leg {L.get('leg', i + 1)} · {'Buy' if L['action'] == 'buy' else 'Sell'} {L['instrument']}", "pnl": np.round(v, 2).tolist()}
                     for i, (L, v) in enumerate(zip(t["legs"], legs))]}


class _Share(dict):
    """cases in parallel: the indicators (and conditions) one case's run worked out, for the others — Run(cache=)'s interface"""
    def put(self, k, v):
        self[k] = v


def dte_values(mk, which):
    """Days To Expire (as Quantman): each run day's trading days from that day to the option expiry `which` means on it (0 on the expiry day;
    NaN where no such expiry is stored), the same for every minute of the day → {"value": (D * N)}"""
    from ..blocks import trading_days
    N = getattr(mk, "N", 375)
    allday = sorted({d.isoformat() if hasattr(d, "isoformat") else str(d) for d in trading_days(mk.idx)} | {d.isoformat() for d in mk.days})
    pos = {d: i for i, d in enumerate(allday)}
    out = np.full(len(mk.days) * N, np.nan)
    for di, d in enumerate(mk.days):
        e = mk.expiry(di, which) if mk.meta[di] else None
        if e is None:
            continue
        e = e.isoformat() if hasattr(e, "isoformat") else str(e)
        i, j = pos.get(d.isoformat()), pos.get(e)
        if j is None:                                             # an expiry past the stored days (a holiday-moved or future date)
            j = next((k for k, x in enumerate(allday) if x >= e), len(allday))
        if i is not None and j >= i:
            out[di * N:(di + 1) * N] = j - i
    return {"value": out}


def _parallel(s):
    """the quant's cases run in parallel (owner 2026-12-20) — with more than one case"""
    return (s.get("options") or {}).get("cases") == "parallel" and len(s.get("cases") or []) > 1


class Run:
    _sub = False                                                  # (a case's own run inside cases in parallel)
    def __init__(self, strat, market, lot, cache=None, lean=False, live=None, pins=None):
        self.s, self.mk, self.lot, self.lean = strat, market, lot, lean       # lean: the optimizer's trades (record_lean)
        # Lens Live (owner 2026-12-11: "entry, exit and adjustment on the 1-minute candle; TP, TSL and SL live, tick based"): live = the stop
        # watcher's events {(trade no, leg place): [(minute, kind, price, sl, best, trails), …]} — the legs' stop loss / take profit / trailing
        # stop then come ONLY from them (nothing from the minute bars); everything else is this engine as it is
        self.live, self._trs, self._tno = live, {}, None
        # Lens Live, entries at :59 (owner 2026-12-14: "only the 0th entry at :59, the -1 to -n look back on the :00 close"): pins = the
        # decisions taken at each :59 on the running candle — {"c": {minute g: {"e": {case: [v, v_nc]}, "a": {case: {adj: [v, v_nc]}}}},
        # "ref": {(entry minute g, leg no): (contract ref, entry price)}} — kept by the re-runs on the finished candles (Run._pin, pick_contract)
        self.pins = pins or {}
        self.D = len(market.days)
        self._ikey, self._tc, self._lk = {}, cache, {}
        # cases in parallel (owner 2026-12-20): each case runs on its own (run → _run_parallel) — they share the indicators worked out here
        self._share = cache if cache is not None else (_Share() if _parallel(strat) else None)
        self.vals = {ind["id"]: self.indicator(ind, self._share) for ind in strat["indicators"]}
        self._noclk = False
        # the time of day at a candle's close (owner 2026-11-25, "BN 3N - 1 live": Quantman's "time = 15:14" closes at 15:14, on the close of the
        # 15:13 candle) — a condition read at minute u's close sees u + 1 minutes after 09:15
        self.N = getattr(market, "N", N)                            # minutes in the market's day (round 58: MCX 895)
        # (a day's last minute: 0 — nothing is read at that close; its place holds the reading at the new day's first price, 2026-12-31)
        self.clock = np.tile(np.arange(1, self.N + 1, dtype=np.float64) % self.N, self.D)
        # round 66 (owner 2026-12-04: "move everything to Rust, Python only the backup"): the optimizer's runs work their conditions out on the
        # core as bits (cond.rs — numpy's rules, bit for bit), and the kernel reads them as bits; LENS_RUST_COND=0 = numpy's bool arrays
        self._bits = bool(lean and RUST_COND and core.on())
        cond = self.cond_b if self._bits else self.cond
        self.entry = [cond(c["entry"]) for c in strat["cases"]]
        self._ops = {}
        # Exit when and the adjustments: all minutes at once, unless they read a leg's numbers (then minute by minute: None)
        self.exit = [cond(c["exit"]) if c["exit"] and not reads_legs(c["exit"]) else None for c in strat["cases"]]
        self.adj = [[None if reads_legs(a["when"]) else cond(a["when"]) for a in c.get("adjustments") or []] for c in strat["cases"]]
        # (checked inside the minute) — the BACKTEST only. Lens Live, owner 2026-12-26: "quick exit: condition based: wait for the minute end for
        # the close, if the condition met exit" — a leg's profit / loss / price is read on the minute's close there, never on its low / high
        self.adj_touch = [[frozenset() if live is not None else touches(a["when"]) for a in c.get("adjustments") or []] for c in strat["cases"]]
        # owner 2026-11-25 ("BN 3N - 1 live"): Quantman reads the time of day as a minute starts and fills such an order at that minute's first
        # price (its "time = 15:14" exits: the 15:14 open, 17 of 20) — an order a condition makes only because of the clock fills at the next
        # minute's open; an order on a candle's close, at that close. The same conditions read with the time of day one minute earlier tell the
        # two apart (still true: a candle made it; false: the minute changing did).
        self._noclk = True
        self.entry_nc = [cond(c["entry"]) if has_clock(c["entry"]) else None for c in strat["cases"]]
        self.exit_nc = [cond(c["exit"]) if has_clock(c["exit"]) and not reads_legs(c["exit"]) else None for c in strat["cases"]]
        self.adj_nc = [[cond(a["when"]) if has_clock(a["when"]) and not reads_legs(a["when"]) else None for a in c.get("adjustments") or []]
                       for c in strat["cases"]]
        self._noclk = False
        if self.pins.get("c"):
            self._pin(self.pins["c"])
        self.skipped = {}
        self.slip = strat["options"].get("slippage_pct", 0) / 100
        self.at_signal = strat["options"].get("fill", "signal") == "signal"
        self.first = 0 if strat["options"].get("signal_0915") else FIRST      # the first minute whose close can signal
        # Quantman's minute has four steps — its first price :14, along the index the high :29, the low :44, the close :00 — and one order a step
        # (owner 2026-12-31: "the lens must work similar like the quant man"). Backtests only; Lens Live keeps its own rules
        self.ticks = TICKS and self.at_signal and live is None
        self.adj_now = strat["options"].get("adjust_at") == "immediate"     # an adjustment's new leg at the signal's price, not a step later
        self._tick = None                                         # the step an entry is made at inside its minute (None: at a minute's close)
        # a trade's minutes on the Rust core (owner 2026-11-26: "extreme speed with absolute accuracy"): the same rules, the same numbers —
        # core.py; a quant it does not take, or LENS_CORE=0, stays on the Python engine below
        self._kern = None
        if core.on() and os.environ.get("LENS_LIVE_RUST", "1") != "0":   # (live too: the kernel reads the watcher's events — LENS_LIVE_RUST=0 = Python)
            try:
                self._kern = core.Kernel(self)
            except core.Unsupported:
                pass
        if self._bits and self._kern is None:                         # (the Python engine reads numpy's bool arrays)
            self._unbits()

    def _pin(self, pc):
        """the :59 decisions over the finished candles' conditions (copies: the arrays may be shared through the minute's cache)"""
        own = set()

        def put(lst, i, g, v):
            if lst[i] is None or not 0 <= g < len(lst[i]):
                return
            if id(lst) * 1000 + i not in own:
                lst[i] = np.array(lst[i], copy=True)
                own.add(id(lst) * 1000 + i)
            lst[i][g] = bool(v)
        for g, p in pc.items():
            for ci, (v, vnc) in (p.get("e") or {}).items():
                if ci < len(self.entry):
                    put(self.entry, ci, g, v)
                    put(self.entry_nc, ci, g, vnc)
            for ci, ks in (p.get("a") or {}).items():
                for k, (v, vnc) in ks.items():
                    if ci < len(self.adj) and k < len(self.adj[ci]):
                        put(self.adj[ci], k, g, v)
                        put(self.adj_nc[ci], k, g, vnc)

    def pinned(self, leg, idx, mk, dd, di, em):
        """a leg entered at a :59 (Run.pins["ref"]): that contract at that price, whatever the finished candle would pick → the
        pick_contract answer, or None (not pinned)"""
        pin = (self.pins.get("ref") or {}).get((di * self.N + em, leg.get("no", 1)))
        if pin is None:
            return None
        ref, price = pin
        d = 1 if leg["action"] == "buy" else -1
        raw = float(price) / (1 + d * self.slip)
        if ref[0] == "fut":
            exps = mk.meta[dd]["fut"]
            if ref[2] not in exps:
                return None
            k = exps.index(ref[2])
            return mk.fut[k, dd, :, :4], fut_name(idx, ref[2]), list(ref), ref[2], raw, False
        try:
            strikes, ch = mk.chain(dd, ref[1])
        except NoData:
            return None
        m = np.flatnonzero(strikes == ref[2])
        if not len(m):
            return None
        st = float(ref[2])
        return (ch[int(m[0]), 0 if ref[3] == "CE" else 1], f"{idx} {ref[1]} {int(st) if st.is_integer() else st} {ref[3]}", list(ref), ref[1],
                raw, False)

    def indicator(self, ind, cache):
        """an indicator's values — from the optimiser's shared cache when another setting already worked out the same one"""
        if ind["type"] == "dte":                                   # days to expiry (owner 2026-12-20) — from the market's expiry dates
            return dte_values(self.mk, ind["params"].get("expiry", "current_month"))
        work = (lambda: option_indicator(ind, self.mk)) if ind["source"] == "opt" else \
            (lambda: compute(ind, self.mk.series(ind["source"], ind.get("script")), self.mk.days))
        if cache is None:
            return work()
        key = json.dumps([ind["type"], ind["source"], ind["tf"], ind.get("chart", "candle"), ind["params"], ind.get("option"), ind.get("agos"),
                          ind.get("script")], sort_keys=True)
        self._ikey[ind["id"]] = key
        if key not in cache:
            cache.put(key, work())
        return cache[key]

    # ── conditions ──
    def operand(self, o):
        N = self.N
        if "num" in o:
            return np.full(self.D * N, o["num"])
        if "time" in o:
            return np.full(self.D * N, float(o["time"]))
        if "clock" in o:
            return self.clock - 1 if self._noclk else self.clock      # (_noclk: the time of day one minute earlier)
        if "ind" in o:
            return self.vals[o["ind"]][f"{o['out']}@{o['ago']}" if o.get("ago") else o["out"]]
        if "cond" in o:                                           # a Signal: 1 true, 0 false
            return self.cond(o["cond"]).astype(np.float64)
        a, op, b = o["math"]
        x, y = self.operand(a), self.operand(b)
        with np.errstate(all="ignore"):
            if op == "+":
                return x + y
            if op == "-":
                return x - y
            if op == "*":
                return x * y
            return np.where(y != 0, x / y, np.nan)

    def _unbits(self):
        """the conditions back as numpy's bool arrays (the same minutes) — a quant the kernel does not take runs on the Python engine"""
        m, ub = self.D * self.N, lambda w: None if w is None else core.unpack_bits(w, m)          # noqa: E731
        self.entry, self.entry_nc = [ub(w) for w in self.entry], [ub(w) for w in self.entry_nc]
        self.exit, self.exit_nc = [ub(w) for w in self.exit], [ub(w) for w in self.exit_nc]
        self.adj, self.adj_nc = [[ub(w) for w in a] for a in self.adj], [[ub(w) for w in a] for a in self.adj_nc]
        self._bits = False

    def term_b(self, t):
        """term() as bits, worked out on the core (cond.rs) — kept in the optimizer's shared cache like term(), 64× smaller; an operand the
        core does not compare exactly (not float64) is compared by numpy (term) and packed"""
        key = None
        if self._tc is not None:
            key = "bits:" + self._tkey(t)
            hit = self._tc.get(key)
            if hit is not None:
                return hit["v"]
        m = self.D * self.N
        w = core.term_bits(t["op"], self.operand_c(t["left"]), self.operand_c(t["right"]), m)
        if w is None:
            w = core.pack_bits(self.term(t), m)
        if key is not None:
            self._tc.put(key, {"v": w})
        return w

    def cond_b(self, c):
        """cond() as bits: the terms read left to right, as Quantman"""
        return core.combine_bits([self.term_b(t) for t in c["terms"]], c["joins"])

    def _tkey(self, t):
        refs = []

        def walk(o):
            if "ind" in o:
                refs.append(self._ikey.get(o["ind"], o["ind"]))
            for x in (o.get("math") or [])[::2]:
                walk(x)
            for x in (o.get("cond") or {}).get("terms", []):
                walk(x["left"])
                walk(x["right"])
        walk(t["left"])
        walk(t["right"])
        return json.dumps([t, refs, self._noclk, self.s["options"].get("signal_0915", False)], sort_keys=True)

    def term(self, t):
        """one comparison for every minute — in the optimizer kept in its shared cache (owner 2026-11-26: "increase the speed"): a setting that
        changes one indicator works out again only the comparisons that read it, keyed by the exact indicators they read"""
        if self._tc is None:
            return self._term(t)
        refs = []

        def walk(o):
            if "ind" in o:
                refs.append(self._ikey.get(o["ind"], o["ind"]))
            for x in (o.get("math") or [])[::2]:
                walk(x)
            for x in (o.get("cond") or {}).get("terms", []):
                walk(x["left"])
                walk(x["right"])
        walk(t["left"])
        walk(t["right"])
        key = "term:" + json.dumps([t, refs, self._noclk, self.s["options"].get("signal_0915", False)], sort_keys=True)
        hit = self._tc.get(key)
        if hit is None:
            hit = {"v": self._term(t)}
            self._tc.put(key, hit)
        return hit["v"]

    def operand_c(self, o):
        """a comparison's side — a formula's values kept in the optimizer's shared cache (2026-11-29, the genetic mutation: on 5 years of
        commodity minutes a formula took ~20 ms to work out again for every quant that compared it with another level). The same numbers:
        the same arrays, the same steps; only reused. Keyed by the formula and the exact indicators it reads, like the comparisons"""
        if self._tc is None or "math" not in o:
            return self.operand(o)
        refs = []

        def walk(x):
            if "ind" in x:
                refs.append(self._ikey.get(x["ind"], x["ind"]))
            for y in (x.get("math") or [])[::2]:
                walk(y)
            for y in (x.get("cond") or {}).get("terms", []):
                walk(y["left"])
                walk(y["right"])
        walk(o)
        key = "op:" + json.dumps([o, refs, self._noclk], sort_keys=True)
        hit = self._tc.get(key)
        if hit is None:
            hit = {"v": self.operand(o)}
            self._tc.put(key, hit)
        return hit["v"]

    def _term(self, t):
        a, b = self.operand_c(t["left"]), self.operand_c(t["right"])
        op = t["op"]
        with np.errstate(invalid="ignore"):
            if op == "above":
                return a > b
            if op == "below":
                return a < b
            if op == "at_or_above":
                return a >= b
            if op == "at_or_below":
                return a <= b
            if op == "equal":
                return np.abs(a - b) < 1e-9
            if op == "is_true":
                return a >= 0.5
            if op == "is_false":
                return a < 0.5
            pa, pb = np.concatenate([[np.nan], a[:-1]]), np.concatenate([[np.nan], b[:-1]])
            return (pa <= pb) & (a > b) if op == "crosses_above" else (pa >= pb) & (a < b)

    def cond(self, c):
        """the terms read left to right, as Quantman: "A OR B AND C" = "(A OR B) AND C" (owner 2026-11-25 — with AND first, the
        "__Bn Ce New copy-38" adjustment closed 32 trades early; read in order, 210 of 225 trades came out the same instead of 194)"""
        cur = self.term(c["terms"][0])
        for j, t in zip(c["joins"], c["terms"][1:]):
            cur = cur & self.term(t) if j == "AND" else cur | self.term(t)
        return cur

    # ── legs ──
    def skip(self, why):
        self.skipped[why] = self.skipped.get(why, 0) + 1
        return None

    def open_leg(self, leg, di, t, em, same=None, at_open=False):
        """a new leg at the open of minute em (signal at minute t) — same = an earlier leg whose contract it takes (a re-entry at cost); a leg
        on the pair's other script (leg["script"]) reads that script's day"""
        N = self.N
        idx = leg.get("script") or self.mk.idx
        mk, dd = self.day_of(idx, di)
        if mk is None:
            return self.skip(f"no {idx} data that day")
        lot = self.lot if idx == self.mk.idx else (getattr(self.mk, "lots", None) or {}).get(idx)
        if not lot:
            return self.skip(f"no lot size for {idx}")
        at_open = 2 + self._tick if self._tick is not None and same is None else int(bool(at_open))      # 0 the signal's close · 1 the minute's open · 2 + step
        # the optimizer (owner 2026-11-26, speed — exact reuse only): every setting entering at this minute picks the same contract at the
        # same price, so the pick is worked out once and kept in the search's shared cache (the leg's own numbers are worked out below)
        memo, key, got = (getattr(self._tc, "picks", None) if same is None else None), None, None
        if memo is not None:
            lk = self._lk.get(id(leg))                            # the leg's part of the key, worked out once a Run
            if lk is None:
                st = leg.get("strike")
                by_ind = bool(st and st.get("by") == "ind")
                lk = self._lk[id(leg)] = (leg["segment"], leg.get("expiry"), leg.get("cp"), json.dumps(st, sort_keys=True) if st else None,
                                          self._ikey.get(st["ind"]) if by_ind else None, by_ind)
            key = (idx, di, t, em, at_open, self.at_signal) + lk[:5]
            if lk[5] and not lk[4]:
                memo = None                                       # (no indicator key: never shared)
            else:
                got = memo.get(key)
        if got is None and same is None and self.pins.get("ref"):
            got = self.pinned(leg, idx, mk, dd, di, em)
        if got is None:
            got = self.pick_contract(leg, idx, mk, dd, di, t, em, same, at_open)
            if memo is not None and got[-1]:
                if len(memo) > 60_000:                            # ~30 MB a core (runner.safe plans 0.3 GB a core)
                    memo.clear()
                memo[key] = got
        if got[0] is None:
            if got[2]:
                self._no_options_day = True                       # counted once a day; the day is not tried again
            return self.skip(got[1])
        series, desc, ref, exp, raw = got[:5]
        qty = leg["lots"] * lot
        d = 1 if leg["action"] == "buy" else -1
        entry = raw * (1 + d * self.slip)                         # a buy fills higher, a sell lower

        def dist(tg):
            if tg is None:
                return None
            v = tg["value"]
            return entry * v / 100 if tg["unit"] == "pct" else v if tg["unit"] == "pts" else v / qty

        sl, tp = dist(leg["sl"]), dist(leg["tp"])
        tick = tick_of(idx, leg.get("segment") == "future")
        slv = None if sl is None else on_tick(entry - d * sl, d, tick)
        return {"desc": desc, "series": series, "entry": entry, "qty": qty, "dir": d, "action": leg["action"], "lots": leg["lots"], "ref": ref,
                "sl": slv, "sl0": None if sl is None else entry - d * sl, "tp": None if tp is None else on_tick(entry + d * tp, -d, tick), "open": True, "trail": leg.get("trail"), "trails": 0, "best": 0.0,
                "no": leg.get("no", 1), "em": em, "exit_m": None, "eg": di * N + em, "xg": None, "s": {di: series},
                "exp": date.fromisoformat(str(exp)[:10]), "spec": leg, "re_left": (leg.get("reentry") or {}).get("times", 0), "re": 0,
                "script": idx, **({"tick": tick} if tick != TICK else {})}

    def pick_contract(self, leg, idx, mk, dd, di, t, em, same, at_open):
        """the leg's contract and its fill price → (series, desc, ref, expiry, raw price, keep?) — or (None, why skipped, no options at all
        that day, keep?). keep: the same answer for every setting (an option chain held in memory, or the futures). at_open: 0 the prices at the
        signal's close · 1 the minute's first price · 2 + j the prices at step j inside minute em (FIELD: its open, high or low along the index)"""
        N = self.N
        step = at_open - 2 if at_open >= 2 else None
        px = 0 if step is None else FIELD[leg["segment"] != "future" and leg.get("cp") == "PE"][step]
        def no(why, no_opt=False):
            return None, why, no_opt, True
        carry, kept = np.nan, True
        if same is not None:
            series, desc, ref, exp = same["series"], same["desc"], same["ref"], same["exp"]
        elif leg["segment"] == "future":
            k = 0 if leg["expiry"] in ("current_month", "current_week") else 1
            exps = mk.meta[dd]["fut"]
            if len(exps) <= k:
                return no("no futures data")
            series = mk.fut[k, dd, :, :4]
            desc = fut_name(idx, exps[k])
            ref = ["fut", k, exps[k]]
            exp = exps[k]
        else:
            st = leg["strike"]
            if st["by"] == "ind":                                   # the contract its indicator watched today
                exp = self.vals[st["ind"]]["_exp"][di]
                if not exp:
                    return no("the indicator's option had no data that day")
            else:
                exp = mk.expiry(dd, leg["expiry"])
            if not exp:
                if not mk.meta[dd]["opt"]:                       # owner 2026-11-25 ("no false hope"): a signal on a day Fyers has no options for
                    return no("no option data at Fyers that day — a live trade would have happened", True)
                return no(f"no {leg['expiry'].replace('_', ' ')} expiry in the data")
            try:
                strikes, ch = mk.chain(dd, exp)
            except NoData:
                return no("no option data")
            kept = (dd, exp) in mk._kept                             # a chain in the small cache may go: its pick is not kept
            ci = 0 if leg["cp"] == "CE" else 1
            opens = ltp_rows(ch[:, ci, :em, 3]) if self.at_signal else ch[:, ci, em, 0]     # each strike's price at the signal
            if at_open and self.at_signal and em < N:                 # an order of the clock: the minute's first price where it traded
                opens = np.where(np.isnan(ch[:, ci, em, px]), opens, ch[:, ci, em, px])
            carried = mk.prev_last(dd, exp, strikes) if self.at_signal else None
            if carried is not None:                                   # a strike not traded yet today: its last price the day before
                opens = with_carry(opens, carried[:, ci], ci, st["by"] != "premium" or t <= 1)
            spot = mk.spot[dd, t, 3]
            if step is not None and not np.isnan(mk.spot[dd, em, step]):
                spot = mk.spot[dd, em, step]
            if np.isnan(spot):
                return no("no index price")
            if st["by"] == "ind":
                m = np.flatnonzero(strikes == self.vals[st["ind"]]["_k"][di])
                if not len(m):
                    return no("the indicator's strike is not stored that day")
                k = int(m[0])
            elif st["by"] == "premium":
                if np.isnan(opens).all():
                    return no("no option prices at the entry minute")
                k = pick(strikes, opens, spot, leg["cp"], st, STEP.get(idx))
                if k is None:
                    return no(f"no premium {'at or below' if st['side'] == 'below' else 'at or above'} ₹{st['premium']:g}")
            else:
                k = pick(strikes, opens, spot, leg["cp"], st, STEP.get(idx))
                if k is None:
                    return no("the chosen strike is not stored that day")
            series = ch[k, ci]
            strike = strikes[k]
            carry = float(carried[k, ci]) if carried is not None else np.nan
            desc = f"{idx} {exp} {int(strike) if float(strike).is_integer() else strike} {leg['cp']}"
            ref = ["opt", exp, float(strike), leg["cp"]]
        raw = ltp(series, em - 1) if self.at_signal else float(series[em, 0])
        if at_open and self.at_signal and em < N and not np.isnan(series[em, px]):
            raw = float(series[em, px])
        if np.isnan(raw) and self.at_signal and same is None and leg["segment"] == "option":
            raw = carry                                               # not traded yet today: its last price the day before
        if np.isnan(raw) or raw <= 0:
            return None, "no price at the entry minute", False, kept
        return series, desc, ref, exp, raw, kept

    def day_of(self, script, di):
        """(the Market of a leg's script, its day index for this run's day di) — (None, None) when that script has no such day"""
        if script == self.mk.idx:
            return self.mk, di
        m, dmap = self.mk.other(script)
        return (m, int(dmap[di])) if dmap[di] >= 0 else (None, None)

    def roll(self, L, di):
        """a held leg on the next day: the same contract's minutes (all missing when it is not stored that day — its last price holds)"""
        N = self.N
        c = L["series"][:, 3]
        c = c[~np.isnan(c)]
        if len(c):
            L["last"] = float(c[-1])
        series, ref = None, L["ref"]
        mk, dd = self.day_of(L.get("script") or self.mk.idx, di)
        if mk is None:
            pass
        elif ref[0] == "fut":
            exps = mk.meta[dd]["fut"]
            if ref[2] in exps and exps.index(ref[2]) < 2:
                series = mk.fut[exps.index(ref[2]), dd, :, :4]
        else:
            try:
                strikes, ch = mk.chain(dd, ref[1])
                m = np.flatnonzero(strikes == ref[2])
                if len(m):
                    series = ch[int(m[0]), 0 if ref[3] == "CE" else 1]
            except NoData:
                pass
        L["series"] = L["s"][di] = (np.full((N, np.shape(L["series"])[-1] if L.get("series") is not None else 4), np.nan, np.float32)   # (as wide as its other days)
                                     if series is None else series)

    def fill(self, L, u, at_open=False):
        """the price an order made at the close of minute u - 1 fills at, in minute u (exit condition, adjustment, end time) — at_open: an
        order made only by the time of day, at minute u's first price"""
        return self.price(L, u - 1, 3) if self.at_signal and u > 0 and not at_open else self.price(L, u)

    def by_clock(self, c, arr_nc, i, by_no, u, mem, key):
        """the condition (true at minute u) was made true by the minute changing: read with the time of day a minute earlier it is false"""
        if not has_clock(c):
            return False
        return not (bool(arr_nc[i]) if arr_nc is not None else self.cond_at(c, None, i, by_no, u, mem, key + "nc", noclk=True))

    @staticmethod
    def price(L, u, f=0):
        v = L["series"][u, f]
        if not np.isnan(v):
            return float(v)
        prev = L["series"][:u, 3]
        prev = prev[~np.isnan(prev)]
        return float(prev[-1]) if len(prev) else L.get("last", L["entry"])

    def close(self, L, px, u, why):
        N = self.N
        fill = px * (1 - L["dir"] * self.slip)                    # closing a buy sells (lower), closing a sell buys (higher)
        L.update(open=False, exit=fill, exit_m=u, xg=self._di * N + u, reason=why, pnl=(fill - L["entry"]) * L["dir"] * L["qty"])

    # ── inside a trade ──
    def trail(self, L, u):
        """the trailing stop loss after minute u: from the best profit % so far (the minute's high for a buy, low for a sell)"""
        tr, d, e = L["trail"], L["dir"], L["entry"]
        ext = L["series"][u, 1 if d == 1 else 2]
        if np.isnan(ext) or e <= 0:
            return
        L["best"] = b = max(L["best"], d * (float(ext) - e) / e * 100)
        book = tr.get("book")
        if book:
            if b < book["p1"]:
                return
            new = e * (1 + d * book["p2"] / 100) + d * int((b - book["p1"]) // tr["x"]) * tr["y"] / 100 * e
        else:
            steps = int(b // tr["x"])
            if steps <= 0 or L["sl0"] is None:
                return
            new = L["sl0"] + d * steps * tr["y"] / 100 * e
        new = on_tick(new, d, L.get("tick", TICK))
        if L["sl"] is None or d * (new - L["sl"]) > 1e-9:
            L["sl"] = new
            L["trails"] += 1

    def mtm(self, legs, u):
        """the trade at the close of minute u: profit, the legs' points added, the money at entry"""
        pnl = pts = money = 0.0
        for L in legs:
            px = L["exit"] if not L["open"] else self.price(L, u, 3)
            x = L["dir"] * (px - L["entry"])
            pnl, pts, money = pnl + x * L["qty"], pts + x, money + L["entry"] * L["qty"]
        return pnl, pts, money

    def clock_gap(self, now, then):
        """clock minutes from global minute `then` to `now` (owner 2026-11-29: "minutes from entry 18 = around 15:38, 1 hr = 16:18 — not row
        wise"): the same day = the minutes between; another day = the calendar days between × 1 440 + the minutes of the day between"""
        N = self.N
        d1, u1, d0, u0 = now // N, now % N, then // N, then % N
        if d1 == d0:
            return float(now - then)
        days = self.mk.days
        return float((days[d1].toordinal() - days[d0].toordinal()) * 1440 + (u1 - u0))

    def leg_value(self, L, field, u, at=3):
        """a leg's number at the close of minute u (owner 2026-11-24 — the Tradetron list); NaN when it does not apply yet. at = the price of
        the minute it is read at: 3 the close · 2 the low · 1 the high (a touched adjustment, touches())"""
        N = self.N
        g = self._di * N + u
        if L is None or g < L["eg"]:
            return 0.0 if field in ("entered", "exited", "exited_profit", "exited_loss", "moved_to_cost", "sl_trails") else np.nan
        closed = not L["open"] and L["xg"] is not None and g >= L["xg"]
        d, e = L["dir"], L["entry"]
        ltp = self.price(L, u, at)
        pts = d * ((L["exit"] if closed else ltp) - e)
        v = {"profit_pts": pts, "loss_pts": -pts, "profit_amount": pts * L["qty"], "loss_amount": -pts * L["qty"],
             "profit_pct": 100 * pts / e if e else np.nan, "loss_pct": -100 * pts / e if e else np.nan, "entry_price": e,
             "exit_price": L["exit"] if closed else np.nan, "ltp": ltp, "entry_time": float(L["em"]), "exit_time": float(L["exit_m"]) if closed else np.nan,
             "since_entry": self.clock_gap(g, L["eg"]), "since_exit": self.clock_gap(g, L["xg"]) if closed else np.nan, "entered": 1.0, "exited": float(closed),
             "exited_profit": float(closed and L["pnl"] > 0), "exited_loss": float(closed and L["pnl"] < 0),
             "moved_to_cost": float(L["sl"] is not None and d * (L["sl"] - e) >= -1e-9), "sl_trails": float(L["trails"])}
        return float(v[field])

    def sval(self, o, i, by_no, u, noclk=False, at=3):
        if "leg" in o:
            return self.leg_value(by_no.get(o["leg"]), o["field"], u, at)
        if "clock" in o:
            return float(self.clock[i]) - (1 if noclk else 0)
        if "math" in o:
            a, op, b = o["math"]
            x, y = self.sval(a, i, by_no, u, noclk, at), self.sval(b, i, by_no, u, noclk, at)
            return x + y if op == "+" else x - y if op == "-" else x * y if op == "*" else (x / y if y else np.nan)
        arr = self._ops.get(id(o))
        if arr is None:
            arr = self._ops[id(o)] = self.operand(o)
        return float(arr[i])

    def cond_touch(self, c, i, by_no, u, mem, key, first=False):
        """a touched adjustment inside minute u (touches()): a side that is a leg's profit / loss / price is read at the minute's low and high and
        counts at whichever meets the comparison; every other number is the last closed minute's (i − 1). → (true?, {leg no: the price it was
        met at}) — only the terms that came out true record their leg's price (the same as kern.rs cond_touch). first: at the minute's first
        price instead (nothing remembered for the crossings: the low / high reading that follows does)"""
        cur, picks = None, {}
        for k, t in enumerate(c["terms"]):
            op = t["op"]
            sides = []
            for side in ("left", "right"):
                o = t[side]
                if "leg" in o and o.get("field") in PRICE_FIELDS and op in ("above", "below", "at_or_above", "at_or_below"):
                    L = by_no.get(o["leg"])
                    if first:
                        val = self.leg_value(L, o["field"], u, 0)
                        sides.append((val, (o["leg"], self.price(L, u, 0) if L is not None and L["open"] else None)))
                        continue
                    lo, hi = self.leg_value(L, o["field"], u, 2), self.leg_value(L, o["field"], u, 1)
                    want_max = (op in ("above", "at_or_above")) == (side == "left")      # left > right: the larger left (smaller right) meets it
                    if np.isnan(lo) or np.isnan(hi):
                        val, px = (hi if np.isnan(lo) else lo), None
                    else:
                        use_hi = (hi >= lo) == want_max
                        val = hi if use_hi else lo
                        px = (self.price(L, u, 1) if use_hi else self.price(L, u, 2)) if L is not None and L["open"] else None
                    sides.append((val, (o["leg"], px)))
                else:
                    sides.append((self.sval(o, i - 1, by_no, u), None))
            (a, pa), (b, pb) = sides
            prev = mem.get((key, k))
            if not first:
                mem[(key, k)] = (a, b)
            if np.isnan(a) or np.isnan(b):
                v = False
            elif op in ("crosses_above", "crosses_below"):
                v = bool(prev) and not (np.isnan(prev[0]) or np.isnan(prev[1])) and (prev[0] <= prev[1] and a > b if op == "crosses_above" else prev[0] >= prev[1] and a < b)
            else:
                v = {"above": a > b, "below": a < b, "at_or_above": a >= b, "at_or_below": a <= b, "equal": abs(a - b) < 1e-9,
                     "is_true": a >= 0.5, "is_false": a < 0.5}[op]
            if v:
                for pk in (pa, pb):
                    if pk and pk[1] is not None:
                        picks[pk[0]] = float(pk[1])
            cur = v if k == 0 else (cur and v) if c["joins"][k - 1] == "AND" else (cur or v)
        return bool(cur), picks

    def cond_at(self, c, arr, i, by_no, u, mem, key, noclk=False):
        """a condition at minute u: from its all-minutes array, or worked out now from the legs' numbers (noclk: the time of day a minute earlier)"""
        if not c:
            return False
        if arr is not None:
            return bool(arr[i])
        cur = None
        for k, t in enumerate(c["terms"]):
            a, b = self.sval(t["left"], i, by_no, u, noclk), self.sval(t["right"], i, by_no, u, noclk)
            prev, mem[(key, k)] = mem.get((key, k)), (a, b)
            op = t["op"]
            if np.isnan(a) or np.isnan(b):
                v = False
            elif op in ("crosses_above", "crosses_below"):
                v = bool(prev) and not (np.isnan(prev[0]) or np.isnan(prev[1])) and (prev[0] <= prev[1] and a > b if op == "crosses_above" else prev[0] >= prev[1] and a < b)
            else:
                v = {"above": a > b, "below": a < b, "at_or_above": a >= b, "at_or_below": a <= b, "equal": abs(a - b) < 1e-9,
                     "is_true": a >= 0.5, "is_false": a < 0.5}[op]
            cur = v if k == 0 else (cur and v) if c["joins"][k - 1] == "AND" else (cur or v)     # left to right, as cond()
        return bool(cur)

    def stops(self, live, u):
        """each open leg's stop loss / take profit inside minute u, then its trailing stop for the next minute.
        Owner 2026-12-02 ("change the engine like Quantman"): Quantman walks every minute along the index — open → high → low → close (its exit
        stamps :14 / :29 / :44 in every CSV: CE targets at :29, CE stops at :44, PE stops at :29). A CE or a future goes the same way, a PE the
        other way (low first). When the leg's favourable extreme comes first (a CE or future bought, a PE sold), a target there closes it, else
        the trailing stop moves on it before the adverse extreme is checked against the moved stop (15 May 2025, 24600 CE: high 287 lifts the
        stop to 235.35, the low 230.55 hits it at 13:09:44). Otherwise the stop first, as before."""
        N = self.N
        if self.live is not None:
            self.tick_stops(live, u)
            return
        for L in live:
            o, h, l = L["series"][u, 0], L["series"][u, 1], L["series"][u, 2]
            if np.isnan(o):
                continue
            sl0, tp0 = L["sl"], L["tp"]
            self.leg_stops(L, u, o, h, l)
            # past its level at the minute's first price already: closed at that step (Quantman's :14), not at the low / high
            if self.ticks and not L["open"]:
                if L["reason"] == "take profit":
                    if o >= tp0 if L["dir"] == 1 else o <= tp0:
                        L["xt"] = 0
                elif sl0 is not None and (o <= sl0 if L["dir"] == 1 else o >= sl0):
                    L["xt"] = 0

    def leg_stops(self, L, u, o, h, l):
        """stops for one open leg (its minute's open, high, low)"""
        N = self.N                                                # (the market's day: MCX / Delta held trades, not NSE's 375 — 2027-01-01)
        d, ref = L["dir"], L.get("ref") or ()
        if (not (len(ref) > 3 and ref[0] == "opt" and ref[3] == "PE")) == (d == 1) and not (
                L["sl"] is not None and (o <= L["sl"] if d == 1 else o >= L["sl"])):     # favourable first (the open not already past the stop)
            gap = not self.at_signal or (u == 0 and L["eg"] < self._di * N)
            if L["tp"] is not None and (h >= L["tp"] if d == 1 else l <= L["tp"]):
                self.close(L, float((max(o, L["tp"]) if d == 1 else min(o, L["tp"])) if gap else L["tp"]), u, "take profit")
                return
            if L["trail"]:
                self.trail(L, u)
        gap = not self.at_signal or (u == 0 and L["eg"] < self._di * N)    # stricter fills, or a held trade's first minute of the day
        # a held trade's stop on a later day, after its first minute, fills at that minute's worst price (owner 2026-11-27, "SX CE -
        # Live copy-1": Quantman's next-day stops are the minute's low — 310.70, 305.50, 285.05 —, 4 of 4; same-day ones at the level)
        later = self.at_signal and u > 0 and L["eg"] < self._di * N
        if L["dir"] == 1:
            if L["sl"] is not None and l <= L["sl"]:
                self.close(L, float(min(o, L["sl"]) if gap else l if later else L["sl"]), u, "trailing stop loss" if L["trails"] else "stop loss")
            elif L["tp"] is not None and h >= L["tp"]:
                self.close(L, float(max(o, L["tp"]) if gap else L["tp"]), u, "take profit")
        else:
            if L["sl"] is not None and h >= L["sl"]:
                self.close(L, float(max(o, L["sl"]) if gap else h if later else L["sl"]), u, "trailing stop loss" if L["trails"] else "stop loss")
            elif L["tp"] is not None and l <= L["tp"]:
                self.close(L, float(min(o, L["tp"]) if gap else L["tp"]), u, "take profit")
        if L["open"] and L["trail"]:
            self.trail(L, u)

    def tick_stops(self, live, u):
        """Lens Live: the stop watcher's events of minute u for the open legs — the trailing stop's moves, then a stop loss / take profit at
        the tick's price (an event before the leg's entry minute counts in it: a tick between the :59 decision and the next minute)"""
        legs = self._trs[self._tno]["legs"]
        for L in live:
            k = next(j for j, x in enumerate(legs) if x is L)
            em = L["eg"] - self._di * self.N                         # its entry minute today (negative: carried from an earlier day)
            for m, kind, px, sl, best, trails in self.live.get((self._tno, k), ()):
                if max(m, em) != u or not L["open"]:
                    continue
                if sl == sl:
                    L["sl"] = sl
                L["best"], L["trails"] = best, int(trails)
                if kind == 2:
                    self.close(L, px, u, "trailing stop loss" if L["trails"] else "stop loss")
                elif kind == 4:
                    self.close(L, px, u, "take profit")
                elif kind == 5:                                   # Lens Live: this leg squared off by you (never re-entered)
                    self.close(L, px, u, "squared off by you")
                elif kind >= 10:                                  # Lens Live: closed by adjustment kind − 10, right after another leg was out (paper.linked)
                    tr, n = self._trs[self._tno], int(kind) - 10
                    adjs = self.s["cases"][tr["ci"]].get("adjustments") or []
                    self.close(L, px, u, adjs[n]["name"] if n < len(adjs) else "adjustment")
                    if n < len(tr["done"]):
                        tr["done"][n] = True

    # ── the steps inside a minute (backtests: self.ticks) ──
    def cond_step(self, c, arr, i, by_no, u):
        """a condition at a step inside minute u: the indicators of the last closed minute (i = u − 1), a leg's numbers at the step's first
        price; a crossing comes at a close only"""
        if not c:
            return False
        if arr is not None:
            return bool(arr[i])
        cur = False
        for k, t in enumerate(c["terms"]):
            op = t["op"]
            a, b = self.sval(t["left"], i, by_no, u, at=0), self.sval(t["right"], i, by_no, u, at=0)
            v = False if np.isnan(a) or np.isnan(b) or op.startswith("crosses") else {
                "above": a > b, "below": a < b, "at_or_above": a >= b, "at_or_below": a <= b, "equal": abs(a - b) < 1e-9,
                "is_true": a >= 0.5, "is_false": a < 0.5}[op]
            cur = v if k == 0 else (cur and v) if c["joins"][k - 1] == "AND" else (cur or v)
        return bool(cur)

    def early(self, tr, u, j, leave=True):
        """right after a leg opened in minute u, at the next step j: Exit when (after an entry), then the adjustments that only close legs →
        "exit" when Exit when closed the trade. A closed leg keeps its step (xt)"""
        ci, legs, by_no = tr["ci"], tr["legs"], tr["by_no"]
        case, i = self.s["cases"][ci], self._di * self.N + u - 1

        def shut(L, why):
            v = L["series"][u, FIELD[is_pe(L)][j]]
            self.close(L, float(v) if not np.isnan(v) else self.price(L, u - 1, 3) if u else self.price(L, 0), u, why)
            L["xt"] = j
        if leave and any(L["open"] for L in legs) and self.cond_step(case["exit"], self.exit[ci], i, by_no, u):
            for L in legs:
                if L["open"]:
                    shut(L, "exit condition")
            return "exit"
        for k, a in enumerate(case.get("adjustments") or []):
            if tr["done"][k] or self.adj_touch[ci][k] or any(x["do"] != "close" for x in a["actions"]) or \
                    not any((by_no.get(x["leg"]) or {}).get("open") for x in a["actions"]) or \
                    not self.cond_step(a["when"], self.adj[ci][k], i, by_no, u):
                continue
            tr["done"][k] = True
            for x in a["actions"]:
                L = by_no.get(x["leg"])
                if L and L["open"]:
                    shut(L, a["name"])
        return None

    def next_step(self, legs, g):
        """a trade whose legs closed, the last at global minute g → the step inside that minute a new entry may come at (0 – 2), or None: at
        its close"""
        if max((L["xg"] for L in legs), default=-1) != g:
            return None
        out = 0
        for L in legs:
            if L["xg"] != g:
                continue
            if L.get("xt") is not None:
                n = L["xt"] + 1
            elif L["reason"] in ("stop loss", "trailing stop loss", "take profit"):
                n = 2 if ((L["reason"] == "take profit") == (L["dir"] == 1)) != is_pe(L) else 3
            elif L["reason"] in ("before expiry", "end time", "end of the test", "squared off by you"):
                n = 3
            else:
                n = 0
            out = max(out, n)
        return out if out < 3 else None

    def close_plan(self, legs, di, end):
        """(the last minute today, held overnight?, why it closes then) — positional: held until the day N trading days before the
        nearest expiry of its open legs"""
        N = self.N
        pos = self.s["options"].get("positional")
        exps = [L["exp"] for L in legs if L["open"] or L.get("wait")]
        if not pos or not exps:
            return end, False, "end time"
        days, e = self.mk.days, min(exps)
        if e <= days[-1]:
            k, why = bisect_right(days, e) - 1 - pos["days_before"], "before expiry"
        elif self.live is not None:
            # Lens Live: today is always the data's last day, never "the end of the test" — the trading days still to come up to the expiry
            # are counted forward (Monday – Friday; an expiry date is itself a trading day, so days_before 0 is exact)
            ahead = (e - days[-1]).days if N == 1440 else sum(1 for k in range(1, (e - days[-1]).days + 1) if (days[-1] + timedelta(days=k)).weekday() < 5)
            k, why = len(days) - 1 + ahead - pos["days_before"], "before expiry"
        else:
            k, why = len(days) - 1, "end of the test"
        return (N - 1, True, why) if di < k else (end, False, why)

    def held_step(self):
        """manage()'s step0 for a trade held overnight: 1 — Exit when and the closing adjustments are read at the new day's first price with
        yesterday's last indicators and the clock at 09:15:00 (owner 2026-12-31, the copy of Q1905: 16 of 16 exits at 09:15:14; "minutes from
        entry above 30" was false at 15:30 for an entry at 15:17 and true overnight). Not without signal_0915, nor in Lens Live"""
        return int(self.ticks and self.first == 0)

    def manage(self, tr, di, m0, end, day_pnl=0.0, carry=False, end_why="end time", more=False, step0=0):
        """the trade on day di from minute m0 to end → (last minute, why, the day stops); why None = held overnight (positional).
        step0 (self.ticks): the trade was just entered in minute m0 — 1 + j: step j comes next · 4 at its last step · 0 not a new trade ·
        1 also for a trade held overnight (held_step): read at the new day's first price"""
        if self.live is not None:                                 # Lens Live: the trades worked on (the legs the watcher is armed with)
            self._trs[tr["no"]], self._tno = tr, tr["no"]
        if self._kern is not None:
            return self._kern.manage(tr, di, m0, end, day_pnl, carry, end_why, more, step0)
        return self.manage_py(tr, di, m0, end, day_pnl, carry, end_why, more, step0)

    def manage_py(self, tr, di, m0, end, day_pnl=0.0, carry=False, end_why="end time", more=False, step0=0):
        """manage in Python: the reference the Rust core is checked against, and the engine without it"""
        N = self.N
        self._di = di
        if self.live is not None:
            self._trs[tr["no"]], self._tno = tr, tr["no"]
        ci, legs, done, mem, by_no = tr["ci"], tr["legs"], tr["done"], tr["mem"], tr["by_no"]
        case, base = self.s["cases"][ci], di * N
        adjs = case.get("adjustments") or []
        tg, daily = case.get("targets") or {}, self.s["options"].get("daily") or {}
        opens_later = [any(x["do"] == "open" for x in a["actions"]) for a in adjs]

        def joined():
            return max(L["xg"] for L in legs) - base, " / ".join(sorted({L["reason"] for L in legs})), False      # e.g. "stop loss"
        if 1 <= step0 <= 3:                                       # just entered: the next step inside the entry minute
            if self.early(tr, m0, step0 - 1):
                return m0, "exit condition", False
            if not any(L["open"] or L.get("wait") for L in legs) and not any(not done[k] and opens_later[k] for k in range(len(adjs))):
                return joined()
        for u in range(m0, end + 1):
            live = [L for L in legs if L["open"]]
            if step0 == 4 and u == m0:                            # (entered at the minute's last price: nothing of it is left)
                live = []
            if u == end:
                if carry and live:
                    self.stops(live, u)
                    if any(L["open"] for L in legs):
                        return u, None, False
                    return u, " / ".join(sorted({L["reason"] for L in legs})), False
                for L in live:
                    self.close(L, self.fill(L, u), u, end_why)
                return u, end_why, False
            self.stops(live, u)
            # a leg closed inside this minute: the next step already reads the adjustments that only close ("when leg 1 exits, close leg 2",
            # Quantman's Quick adjustments — 60 of 60 one step later, 2027-01-01)
            if self.ticks and adjs and any(L["open"] for L in legs):
                j = self.next_step([L for L in live if not L["open"]], base + u)
                if j is not None:
                    self.early(tr, u, j, leave=False)
            # every leg closed inside this minute, an opening adjustment still to come: a new entry may come at the next step already
            if self.ticks and more and u < end - 1 and u > max(self.s["options"]["start"], self.first) and \
                    not any(L["open"] or L.get("wait") or ("wait" not in L and self.comes_back(L)) for L in legs) and \
                    self.next_step(legs, base + u) is not None and any(eb[base + u - 1] for eb in self.entry):
                return joined()
            if u < self.first:                                    # the 09:15 candle's close: no signal acts on it (unless signal_0915)
                continue
            v, hit, stop_day = u + 1, None, False
            if (tg or daily) and any(L["open"] for L in legs):
                pnl, pts, money = self.mtm(legs, u)
                now = {"pct": 100 * pnl / money if money else 0.0, "rs": pnl, "pts": pts}
                if tg.get("sl") and now[tg["sl"]["unit"]] <= -tg["sl"]["value"]:
                    hit = "transaction stop loss"
                elif tg.get("tp") and now[tg["tp"]["unit"]] >= tg["tp"]["value"]:
                    hit = "transaction take profit"
                elif daily.get("sl") and day_pnl + pnl <= -daily["sl"]:
                    hit, stop_day = "daily stop loss", True
                elif daily.get("tp") and day_pnl + pnl >= daily["tp"]:
                    hit, stop_day = "daily take profit", True
            clk = False
            if not hit and any(L["open"] for L in legs) and self.cond_at(case["exit"], self.exit[ci], base + u, by_no, u, mem, "exit"):
                hit = "exit condition"
                clk = self.by_clock(case["exit"], self.exit_nc[ci], base + u, by_no, u, mem, "exit")
            if hit:
                for L in legs:
                    if L["open"]:
                        self.close(L, self.fill(L, v, clk), v, hit)
                        if clk:
                            L["xt"] = 0
                    L.pop("wait", None)
                return v, hit, stop_day
            self.reenter(legs, by_no, di, u, v)
            opened = False
            for k, a in enumerate(adjs):                           # adjustments: once a trade, their orders at the next minute's open
                if done[k]:
                    continue
                picks = None
                tl = self.adj_touch[ci][k]
                if tl and any(by_no.get(n) is not None and by_no[n]["open"] for n in tl):    # touched inside the minute (touches(), 2026-12-24)
                    # touched at the minute's first price, at its low / high, and at its close with that close's indicators (Quantman's steps)
                    ok, at = False, None
                    if self.ticks:
                        ok, picks = self.cond_touch(a["when"], base + u, by_no, u, mem, f"adj{k}", first=True)
                        at = 0
                    if not ok:
                        ok, picks = self.cond_touch(a["when"], base + u, by_no, u, mem, f"adj{k}")
                        at = None
                    if not ok and self.ticks:
                        ok, picks = self.cond_at(a["when"], None, base + u, by_no, u, mem, f"adj{k}nc"), None
                    if not ok:
                        continue
                    clk = False
                else:
                    if not self.cond_at(a["when"], self.adj[ci][k], base + u, by_no, u, mem, f"adj{k}"):
                        continue
                    clk = self.by_clock(a["when"], self.adj_nc[ci][k], base + u, by_no, u, mem, f"adj{k}")
                done[k] = True
                for x in a["actions"]:
                    if x["do"] == "close":
                        L = by_no.get(x["leg"])
                        if L and L["open"]:
                            if picks and x["leg"] in picks:        # the leg the touched condition read: in this minute, at that price
                                px = picks[x["leg"]]
                                self.close(L, px, u, a["name"])
                                L["xt"] = at if at is not None else 2 if (px == self.price(L, u, 2)) != is_pe(L) else 1
                            else:
                                self.close(L, self.fill(L, v, clk), v, a["name"])
                                if clk:
                                    L["xt"] = 0
                    else:
                        L = self.open_leg(x["leg"], di, u, v, at_open=clk or (self.ticks and not self.adj_now))     # (Quantman: "Next Minute Start" — its first price; "Immediate" — the signal's)
                        if L:
                            opened = True
                            L.update(adj=a["name"])
                            legs.append(L)
                            by_no[L["no"]] = L
            if opened and self.ticks and v < end:                  # the step after it opened: the adjustments that only close
                self.early(tr, v, 0 if self.adj_now else 1, leave=False)
            if not any(L["open"] or L.get("wait") for L in legs) and not any(not done[k] and opens_later[k] for k in range(len(adjs))):
                return joined()
            # every leg closed, only an adjustment that opens a leg still to come: a new entry may start a new trade (owner 2026-11-25,
            # "BN 3N - 1 live" — 18 days where Quantman entered again after a PE exit whose CE adjustment never fired); this one ends there
            if more and not any(L["open"] or L.get("wait") for L in legs) and u < end - 1 and any(eb[base + u] for eb in self.entry):
                return joined()
        return end, end_why, False

    @staticmethod
    def comes_back(L):
        """a closed leg whose re-entry is due at this minute's close (reenter)"""
        re_ = L["spec"].get("reentry")
        return bool(re_ and L["re_left"] > 0 and L["reason"] in TRIG[re_["after"]])

    def reenter(self, legs, by_no, di, u, v):
        """re-entries after minute u: a leg its stop loss / take profit closed in it, and legs waiting to come back at cost"""
        N = self.N
        trig = TRIG
        for L in list(legs):
            re_ = L["spec"].get("reentry")
            if not re_ or L["re_left"] <= 0:
                continue
            if not L["open"] and L["xg"] <= di * N + u and L["reason"] in trig[re_["after"]] and "wait" not in L:     # (closed at 09:15: now)
                if re_["mode"] == "asap":
                    self.add_again(legs, by_no, L, di, u, v)
                else:
                    L["wait"] = 1 if L["exit"] < L["entry"] else -1       # 1: wait for the price to come back up to the entry, -1: down
            elif L.get("wait"):
                c = L["series"][u, 3]
                if not np.isnan(c) and L["wait"] * (c - L["entry"] / (1 + L["dir"] * self.slip)) >= 0:
                    self.add_again(legs, by_no, L, di, u, v, same=L)

    def add_again(self, legs, by_no, L, di, u, v, same=None):
        L["wait"] = None
        n = self.open_leg(L["spec"], di, u, v, same=same)
        if n:
            n.update(no=L["no"], re_left=L["re_left"] - 1, re=L["re"] + 1, **({"adj": L["adj"]} if L.get("adj") else {}))
            legs.append(n)
            by_no[n["no"]] = n

    def record_lean(self, tr):
        """the optimizer's trade (Run(lean=True)): what its search reads — the day it closed, its profit, illiquid (Search.counted);
        the same numbers as record's"""
        N = self.N
        legs, segs, days = tr["legs"], tr["segs"], self.mk.days
        out = {"day": days[segs[0][0]].isoformat(), "pnl": round(sum(L["pnl"] for L in legs), 2), "illiquid": False}
        if len(segs) > 1:
            out["exit_day"] = days[segs[-1][0]].isoformat()
        for L in legs:
            if self.at_signal and self.live is None and old_price(L, N, self.slip):
                out["illiquid"] = True
                break
            if len(segs) == 1:
                di, m0, m1 = segs[0]
                x = L["s"][di][max(m0, L["eg"] - di * N): min(m1, L["xg"] - di * N) + 1, :4] if di in L["s"] else None
                if x is None or not len(x):
                    out["illiquid"] = True
                    break
                v = x[~np.isnan(x)]                                   # flat(): nanmax == nanmin, or nothing finite
                if not v.size or not np.isfinite(v.max()) or v.max() == v.min():
                    out["illiquid"] = True
                    break
            else:
                seg = [L["s"][di][max(m0, L["eg"] - di * N): min(m1, L["xg"] - di * N) + 1] for di, m0, m1 in segs if di in L["s"]]
                seg = [x for x in seg if len(x)]
                if not seg or flat(np.concatenate(seg), 0, sum(map(len, seg)) - 1):
                    out["illiquid"] = True
                    break
        return out

    def record(self, tr, why):
        """the stored trade"""
        N = self.N
        if self.lean:
            return self.record_lean(tr)
        legs, segs, days = tr["legs"], tr["segs"], self.mk.days
        # the optimizer (a cache given) needs a trade's day, profit and whether it was illiquid — not its minute-by-minute curve
        curves = trade_curves(legs, segs, lambda j, di: legs[j]["s"].get(di), N) if self._tc is None else [np.zeros(1) for _ in legs]
        total = np.sum(curves, axis=0)
        for L in legs:
            seg = [L["s"][di][max(m0, L["eg"] - di * N): min(m1, L["xg"] - di * N) + 1] for di, m0, m1 in segs if di in L["s"]]
            seg = [x for x in seg if len(x)]
            L["old"] = self.at_signal and self.live is None and old_price(L, N, self.slip)
            L["flat"] = L["old"] or (flat(np.concatenate(seg), 0, sum(map(len, seg)) - 1) if seg else True)
        day, em, out_m = days[segs[0][0]], segs[0][1], segs[-1][2]
        many = len(segs) > 1
        return {
            "no": tr["no"], "case": self.s["cases"][tr["ci"]]["name"], "day": day.isoformat(), "weekday": day.weekday(),
            "entry_time": hhmm(em, N), "exit_time": hhmm(out_m, N), "reason": why, "em": em, "xm": out_m,
            **({"exit_day": days[segs[-1][0]].isoformat(), "days": [days[di].isoformat() for di, _, _ in segs]} if many else {}),
            "pnl": round(sum(L["pnl"] for L in legs), 2), "peak": round(float(total.max()), 2), "low": round(float(total.min()), 2),
            "illiquid": any(L["flat"] for L in legs),
            "legs": [{"leg": L["no"], "instrument": L["desc"], "action": L["action"], "lots": L["lots"], "qty": L["qty"], "entry": round(L["entry"], decimals(L.get("tick"))),
                      "exit": round(L["exit"], decimals(L.get("tick"))), "exit_time": hhmm(L["exit_m"], N), "reason": L["reason"], "pnl": round(L["pnl"], 2),
                      "peak": round(float(cv.max()), 2), "low": round(float(cv.min()), 2), "illiquid": L["flat"], **({"old": True} if L["old"] else {}), "xm": L["exit_m"], "ref": L["ref"],
                      "em": L["em"], "entry_time": hhmm(L["em"], N), **({"adj": L["adj"]} if L.get("adj") else {}),
                      **({"script": L["script"]} if L.get("script") and L["script"] != self.mk.idx else {}),
                      **({"trails": L["trails"]} if L["trails"] else {}), **({"re": L["re"]} if L["re"] else {}),
                      **({"ed": days[L["eg"] // N].isoformat(), "xd": days[L["xg"] // N].isoformat()} if many else {})}
                     for L, cv in zip(legs, curves)]}

    # ── the run ──
    def run(self, progress=None, held0=None):
        if _parallel(self.s) and not self._sub:
            return self._run_parallel(progress, held0)
        N = self.N
        if self.lean and self._kern is not None and progress is None:     # the optimizer's run: the whole day loop on the Rust core
            return self._kern.run_lean()
        o = self.s["options"]
        start, end, maxt = o["start"], min(o["end"], N - 1), o["max_trades_per_day"]
        trades, held = [], None                                   # held = a positional trade carried overnight
        if held0:                                                 # Lens Live: a positional trade held from an earlier day (carry_out)
            held = self._restore(held0)
        trades = self._run_days(trades, held, start, end, maxt, progress)
        if self.live is not None and self._held is not None:      # Lens Live: a trade still held at "now" is shown and its entry logged
            trades.append(self.record_open(self._held))
        return trades

    def _run_parallel(self, progress, held0):
        """cases in parallel: each case as its own quant (its trades a day, daily targets, positional days), every one from this run's market and
        indicators; the trades together in time order (the same day: by entry minute, then the case's place), numbered again. Lens Live runs
        cases in sequence only (paper.paper_ready refuses parallel), so no live / held trade comes here"""
        if self.live is not None or held0:
            raise RuntimeError("cases in parallel are not run live")
        out, n = [], len(self.s["cases"])
        self.skipped = {}
        for ci, case in enumerate(self.s["cases"]):
            r = Run({**self.s, "cases": [case]}, self.mk, self.lot, cache=self._share, lean=self.lean)
            r._sub, r._tc = True, self._tc                        # (a backtest keeps its trades' curves: no trade cache unless the optimizer's)
            pr = (lambda f, ci=ci: progress((ci + f) / n)) if progress is not None else None
            for t in r.run(pr):
                out.append((t["day"], t.get("em", 0), ci, t))
            for why, k in (getattr(r, "skipped", None) or {}).items():
                self.skipped[why] = self.skipped.get(why, 0) + k
        out.sort(key=lambda x: x[:3])
        trades = [x[3] for x in out]
        if not self.lean:
            for k, t in enumerate(trades):
                t["no"] = k + 1
        return trades

    def _run_days(self, trades, held, start, end, maxt, progress):
        N = self.N
        self._held = None
        span = max(1, self.D - self.mk.first)
        for di in range(self.mk.first, self.D):
            if progress and (di - self.mk.first) % 20 == 0 and progress((di - self.mk.first) / span) is False:
                raise Cancelled()
            base, taken, m, day_pnl, nt = di * N, 0, max(start, self.first), 0.0, None      # nt = the step a new entry may come at inside minute m
            if held:
                for L in held["legs"]:
                    if L["open"] or L.get("wait"):
                        self.roll(L, di)
                last, carry, end_why = self.close_plan(held["legs"], di, end)
                out_m, why, stop_day = self.manage(held, di, 0, last, -held["base"], carry, end_why, step0=self.held_step())
                held["segs"].append((di, 0, out_m))
                if why is None:
                    held["base"] = self.mtm(held["legs"], N - 1)[0]
                    continue
                trades.append(self.record(held, why))
                nt = self.next_step(held["legs"], base + out_m) if self.ticks and out_m > max(start, self.first) else None
                day_pnl, m, held = trades[-1]["pnl"] - held["base"], max(out_m, start, self.first), None
                if stop_day:
                    continue
            while taken < maxt and m < end - 1:
                best = None
                step, nt = nt, None
                if step is not None and m <= end - 2:             # the entry stood at the last close: in again at the next step of this minute
                    best = next(((m - 1, ci) for ci, eb in enumerate(self.entry) if eb[base + m - 1]), None)
                if best is None:
                    step = None
                for ci, eb in enumerate(self.entry) if step is None else ():
                    hits = np.flatnonzero(eb[base + m: base + end - 1])
                    if len(hits) and (best is None or m + hits[0] < best[0]):
                        best = (m + int(hits[0]), ci)
                if best is None:
                    break
                t, ci = best
                em = t + 1
                legs = []
                at_open = self.entry_nc[ci] is not None and not self.entry_nc[ci][base + t]     # entered only because of the time of day
                self._tick = step
                for leg in self.s["cases"][ci]["legs"]:
                    L = self.open_leg(leg, di, t, em, at_open=at_open)
                    if L is None:
                        legs = None
                        break
                    legs.append(L)
                self._tick = None
                if not legs:
                    if getattr(self, "_no_options_day", False):
                        self._no_options_day = False
                        break
                    m = t + 1
                    continue
                tr = {"no": len(trades) + 1, "ci": ci, "legs": legs, "done": [False] * len(self.s["cases"][ci].get("adjustments") or []), "mem": {},
                      "by_no": {L["no"]: L for L in legs}, "segs": [], "base": 0.0}
                last, carry, end_why = self.close_plan(legs, di, end)
                out_m, why, stop_day = self.manage(tr, di, em, last, day_pnl, carry, end_why, more=taken + 1 < maxt,
                                                     step0=0 if not self.ticks else 1 if step is None else 2 + step)
                tr["segs"].append((di, em, out_m))
                taken += 1
                if why is None:                                   # positional: held overnight
                    tr["base"], held = self.mtm(legs, N - 1)[0], tr
                    break
                trades.append(self.record(tr, why))
                day_pnl += trades[-1]["pnl"]
                m = max(out_m, t + 1)
                nt = self.next_step(legs, base + out_m) if self.ticks and out_m > max(start, self.first) else None
                if stop_day:                                      # the daily stop loss / take profit: no more trades today
                    break
        self._held = held
        return trades

    # ── Lens Live: a positional trade carried from one day's run to the next ──
    def _spec_path(self, spec):
        for ci, cs in enumerate(self.s["cases"]):
            for j, g in enumerate(cs["legs"]):
                if g is spec:
                    return ["leg", ci, j]
            for k, a in enumerate(cs.get("adjustments") or []):
                for x, act in enumerate(a["actions"]):
                    if act["do"] == "open" and act["leg"] is spec:
                        return ["adj", ci, k, x]
        return None

    def _spec_of(self, path):
        cs = self.s["cases"][path[1]]
        return cs["legs"][path[2]] if path[0] == "leg" else cs["adjustments"][path[2]]["actions"][path[3]]["leg"]

    def carry_out(self):
        """the trade still held at the end of this run (positional) → plain numbers for tomorrow's run (None = nothing held)"""
        tr = self._held
        if tr is None:
            return None
        N, days = self.N, self.mk.days
        legs = []
        for L in tr["legs"]:
            c = L["series"][:, 3]
            c = c[~np.isnan(c)]
            x = {k: L.get(k) for k in ("desc", "entry", "qty", "dir", "action", "lots", "ref", "sl", "sl0", "tp", "open", "trail", "trails", "best",
                                         "no", "em", "exit_m", "exit", "reason", "pnl", "re_left", "re", "script", "tick", "adj", "wait")}
            x.update(exp=L["exp"].isoformat(), spec=self._spec_path(L["spec"]), last=float(c[-1]) if len(c) else L.get("last", L["entry"]),
                     e_day=days[L["eg"] // N].isoformat(), x_day=days[L["xg"] // N].isoformat() if L.get("xg") is not None else None,
                     x_min=(L["xg"] % N) if L.get("xg") is not None else None, e_min=L["eg"] % N)
            x["has_wait"] = "wait" in L                           # (absent ≠ None: None = its re-entry already came)
            legs.append({k: v for k, v in x.items() if v is not None or k in ("sl", "sl0", "tp", "trail", "exit_m", "wait")})
        return {"no": tr["no"], "ci": tr["ci"], "done": list(tr["done"]), "base": float(tr["base"]), "legs": legs,
                "mem": [[list(k) if isinstance(k, tuple) else k, list(v) if isinstance(v, tuple) else v] for k, v in tr["mem"].items()]}

    def _restore(self, st):
        """carry_out's numbers → a held trade on this run's days (its entry day is in the stored history by then)"""
        N = self.N
        pos = {d.isoformat(): i for i, d in enumerate(self.mk.days)}
        legs = []
        for x in st["legs"]:
            L = {k: v for k, v in x.items() if k not in ("spec", "last", "e_day", "x_day", "x_min", "e_min", "exp", "has_wait")}
            if not x.get("has_wait"):
                L.pop("wait", None)
            L["spec"] = self._spec_of(x["spec"])
            L["exp"] = date.fromisoformat(x["exp"])
            L["ref"] = list(x["ref"])
            L["eg"] = pos.get(x["e_day"], -1) * N + x["e_min"]
            L["xg"] = pos.get(x["x_day"], -1) * N + x["x_min"] if x.get("x_day") else None
            L["s"], L["last"] = {}, x["last"]
            # (a whole day's shape: roll() gives an open leg today's minutes; a leg already closed on an earlier day keeps this one, and the Rust
            # kernel reads every leg's day — one row made each minute of the next day fail when one of two legs was closed (2026-12-26))
            L["series"] = np.full((N, 4), np.nan, np.float32)
            L.setdefault("trails", 0)
            L.setdefault("re", 0)
            L.setdefault("re_left", 0)
            L.setdefault("no", 1)
            L["carried"] = True
            legs.append(L)
        by_no = {}
        for L in legs:
            by_no[L["no"]] = L
        mem = {tuple(k) if isinstance(k, list) else k: tuple(v) if isinstance(v, list) else v for k, v in st.get("mem") or []}
        return {"no": 0, "ci": st["ci"], "legs": legs, "done": list(st["done"]), "mem": mem, "by_no": by_no, "segs": [],
                "base": st["base"]}                               # (number 0: today's own trades are numbered 1, 2 …)

    def record_open(self, tr):
        """Lens Live: the trade still open at "now" (held past the end of today's data) as a trade record with its open legs"""
        N = self.N
        out = {"no": tr["no"], "case": self.s["cases"][tr["ci"]]["name"], "day": self.mk.days[-1].isoformat(), "entry_time": None,
               "em": None, "open": True, "carried": any(L.get("carried") for L in tr["legs"]), "pnl": None, "legs": []}
        D = len(self.mk.days) - 1
        for L in tr["legs"]:
            em = L["eg"] - D * N
            closed = not L["open"] and L.get("exit") is not None
            before = closed and L.get("xg") is not None and L["xg"] < D * N          # closed on an earlier day (its profit was that day's)
            out["legs"].append({"closed_before": before, "leg": L["no"], "instrument": L["desc"], "action": L["action"], "lots": L["lots"], "qty": L["qty"],
                                "entry": round(L["entry"], decimals(L.get("tick"))), "em": em, "entry_time": hhmm(em, N) if em >= 0 else None, "ref": L["ref"],
                                "exit": round(L["exit"], decimals(L.get("tick"))) if closed else None, "xm": L["exit_m"] if closed else None,
                                "exit_time": hhmm(L["exit_m"], N) if closed else None, "reason": L.get("reason") if closed else None,
                                "pnl": round(L["pnl"], 2) if closed else None, "carried": bool(L.get("carried")),
                                **({"script": L["script"]} if L.get("script") and L["script"] != self.mk.idx else {})})
        out["em"] = min((x["em"] for x in out["legs"]), default=0)
        out["entry_time"] = hhmm(out["em"], N) if out["em"] >= 0 else None
        return out
