"""
Premium Finder (owner 2026-12-24: "in the manual optimization I need the most liquid premium finder — I give some nearest premium but I don't know if
it was a liquid or an illiquid premium … I don't want ATM / ITM / OTM … one more engine like the optimization, mutation, adjustment … that goes
through all the premiums and brings the best, most liquid premium for the recent regime … a proper depth advanced engine"). Chosen: the finder
only — it recommends the premium VALUE; the quant keeps the ordinary "premium nearest ₹X" rule (as in Quantman / Qubit). Judged on the whole
quant period AND the latest 6 months.

For one option leg (a straddle / strangle pair together) and each candidate premium X: the quant is backtested as it is, with that leg's
strike = premium nearest ₹X (premium legs keep their own nearest / at or below / at or above) — the ordinary engine (sim.Run), so the very
contracts Lens would trade. For every trade's leg, its contract's own stored minutes (o h l c, traded volume, open interest) say:
  * filled in the minute: the contract traded in its entry minute — and in its exit minute
  * alive while held: the share of the minutes from entry to exit in which it traded (the rest = a stale price)
  * depth: the median contracts traded a minute around the trade, against the leg's quantity
  * open interest at the entry
  * the cost of thin trading (an estimate): each fill pays half the minute's high – low range (the spread a market order crosses), more when the
    order is big against that minute's volume (× √(quantity ÷ volume), within ½ … 3) and 3 × when the minute had no trade at all — the profit
    after it is "profit after liquidity". The backtest's own slippage stays in the profit as well.
Liquidity score 0 – 100 = 35 % filled (entry and exit) + 25 % alive while held + 25 % depth (log scale: 100 × your quantity a minute = full)
+ 15 % open interest (50 × your quantity = full). Very liquid ≥ 80 · Liquid ≥ 65 · Thin ≥ 45 · Illiquid below.
The recommendation: liquid in the latest 6 months (≥ 65) and over the whole period (≥ 55), with enough trades, the most profit after liquidity
in the latest 6 months while the whole period stays profitable after liquidity; none → the most liquid one (said so).
"""
import copy
import math
from datetime import date, timedelta

import numpy as np

from .sim import Run
from .strategy import normalize

RECENT_DAYS = 183
W_FILL, W_ALIVE, W_DEPTH, W_OI = 0.35, 0.25, 0.25, 0.15
DEPTH_FULL, OI_FULL = 100.0, 50.0                              # depth counted on a log scale (1× … 100× your quantity)
LIQUID, LIQUID_WHOLE, MIN_TRADES = 65.0, 55.0, 10
MAX_VALUES = 40
SECS_CAP, FAST_SECS = 600.0, 5.0                                   # estimated seconds to fill: capped at 10 minutes; "fast" = within 5 s
STUCK_MOVE = 0.0004                                                # a minute the index moved ≥ 0.04 % of its level (BANKNIFTY ~23 pts)
EARLY_SHARE = 0.5                                                  # an early stop: the index moved < half of what the loss needs
MONTH_MIN, WIN_MIN = 2, 3                                          # trades a month / a 1- or 3-month window needs to name a best premium
GRADES = ((80, "Very liquid"), (65, "Liquid"), (45, "Thin"), (0, "Illiquid"))


def grade(score):
    return next(g for lo, g in GRADES if score >= lo)


def option_legs(s, split=False):
    """the option legs a finder can work on: [(case index, leg index, its pair partner or None, a label)] — split: every leg on its own
    (a straddle / strangle's CE and PE searched apart)"""
    out = []
    for ci, c in enumerate(s.get("cases") or []):
        for li, l in enumerate(c.get("legs") or []):
            if l.get("segment") != "option" or (l.get("strike") or {}).get("by") == "ind":
                continue
            peer = None if split else next((k for k, x in enumerate(c["legs"]) if k != li and l.get("pair") and x.get("pair") == l.get("pair")), None)
            if peer is not None and peer < li:
                continue
            lab = f"{c.get('name') + ' · ' if len(s['cases']) > 1 else ''}Leg {li + 1}{f' + {peer + 1}' if peer is not None else ''} · " \
                  f"{'Sell' if l.get('action') == 'sell' else 'Buy'} {l.get('cp')}"
            out.append((ci, li, peer, lab))
    return out


def with_premium(base, ci, li, peer, x):
    s = copy.deepcopy(base)
    for k in [li] + ([peer] if peer is not None else []):
        leg = s["cases"][ci]["legs"][k]
        st = leg.get("strike") or {}
        side = st.get("side") if st.get("by") == "premium" and st.get("side") in ("nearest", "below", "above") else "nearest"
        leg["strike"] = {"by": "premium", "premium": float(x), "side": side}
    return s


class Liq:
    """reads a leg's contract minutes from the market (each (day, expiry) chain once)"""

    def __init__(self, mk):
        from .optind import STEP
        self.mk = mk
        self.step = STEP.get(mk.idx)
        self.di = {d.isoformat(): i for i, d in enumerate(mk.days)}
        self.memo = {}

    def series(self, day, ref):
        if not ref or ref[0] != "opt":
            return None
        di = self.di.get(day)
        if di is None:
            return None
        key = (di, ref[1], float(ref[2]), ref[3])
        if key in self.memo:
            return self.memo[key]
        try:
            strikes, arr = self.mk.chain(di, ref[1])
        except Exception:                                         # noqa: BLE001 — no chain that day: unknown
            self.memo[key] = None
            return None
        k = np.where(np.isclose(strikes, float(ref[2])))[0]
        out = arr[int(k[0]), 0 if ref[3] == "CE" else 1].astype(np.float64) if len(k) and arr.shape[-1] >= 6 else None
        self.memo[key] = out
        return out

    def where(self, day, L):
        """where the leg's strike sat (owner 2026-12-24: "where each premium sits — ITM 1 or OTM 2"): steps from the ATM — the index level at the
        signal minute rounded to the strike step, the very ATM the engine picks by (optind.pick) — negative = in the money, positive = out of
        the money, 0 = ATM; None when unknown"""
        ref = L.get("ref")
        di = self.di.get(day)
        if not ref or ref[0] != "opt" or di is None:
            return None
        t = max(0, int(L["em"]) - 1)
        spot = float(self.mk.spot[di, t, 3])
        step = self.step
        if not step:
            try:
                strikes = self.mk.chain(di, ref[1])[0]
                step = float(np.min(np.diff(strikes))) if len(strikes) > 1 else None
            except Exception:                                     # noqa: BLE001
                step = None
        if not step or not np.isfinite(spot):
            return None
        n = int(round((float(ref[2]) - round(spot / step) * step) / step))
        return n if ref[3] == "CE" else -n                        # a CE above the ATM is out of the money; a PE below it

    def leg(self, t, L):
        """one leg of one trade → its liquidity facts (None when its minutes are not stored)"""
        day_in = L.get("ed") or t["day"]
        day_out = L.get("xd") or t.get("exit_day") or t["day"]
        a = self.series(day_in, L.get("ref"))
        if a is None:
            return None
        b = a if day_out == day_in else self.series(day_out, L.get("ref"))
        em, xm = int(L["em"]), int(L["xm"])
        n = a.shape[0]
        em = max(0, min(n - 1, em))
        vol, oi = np.nan_to_num(a[:, 4], nan=0.0), a[:, 5]          # (a minute with no stored volume — MCX often — counts as no trade)
        if b is a:
            xm = max(em, min(n - 1, xm))
            held = vol[em: xm + 1]
        else:
            xm = max(0, min(n - 1, xm))
            held = np.concatenate([vol[em:], np.nan_to_num(b[: xm + 1, 4], nan=0.0)])
        bx = b if b is not None else a
        lo = max(0, em - 5)
        around = np.concatenate([vol[lo: em + 6], np.nan_to_num(bx[max(0, xm - 5): xm + 6, 4], nan=0.0)])
        qty = max(1.0, float(L["qty"]))

        def cost(arr, m, price):                                  # what one fill pays for thin trading (₹)
            o, h, l_, c, v = arr[m, 0], arr[m, 1], arr[m, 2], arr[m, 3], arr[m, 4]
            if not (price > 0) or not np.isfinite(price):
                return 0.0
            rng = (h - l_) / c if c > 0 and np.isfinite(h) and np.isfinite(l_) else 0.0
            half = max(0.5 * rng, 0.0025)                          # at least a quarter per cent: a fill is never free
            mult = 3.0 if not (v > 0) else min(3.0, max(0.5, math.sqrt(qty / v)))
            return qty * price * half * mult
        # (owner 2026-12-24, round 2) fill speed · how the premium follows the index · the stop loss — from the leg's own minutes
        di = self.di.get(day_in)
        sp = self.mk.spot[di, :, 3].astype(np.float64) if di is not None else None
        s_cp = 1.0 if L["ref"][3] == "CE" else -1.0                # the index moving this way lifts this option
        dd = 1.0 if L.get("action") != "sell" else -1.0
        m1 = xm if b is a else n - 1                              # (a held trade: its entry day's minutes)
        tr = None
        if sp is not None and m1 - em >= 2:
            c = a[max(0, em - 1): m1 + 1, 3].astype(np.float64)
            ok = ~np.isnan(c)
            if ok.any():
                c = c[np.maximum.accumulate(np.where(ok, np.arange(len(c)), 0))]            # no trade in a minute: its price stays
                S = sp[max(0, em - 1): m1 + 1]
                y, x = np.diff(c), s_cp * np.diff(S)
                g = ~(np.isnan(y) | np.isnan(x))
                y, x = y[g], x[g]
                if len(x) >= 2:
                    big = np.abs(x) >= STUCK_MOVE * np.nanmean(np.abs(S))
                    w, ag = dd * x > 0, dd * x < 0                # the index moving with this leg / against it
                    xl, yl = x[:-1], y[1:]                         # the option's change one minute after the index's
                    tr = [len(x), x.sum(), y.sum(), (x * x).sum(), (y * y).sum(), (x * y).sum(),
                          (x[w] * y[w]).sum(), (x[w] * x[w]).sum(), (x[ag] * y[ag]).sum(), (x[ag] * x[ag]).sum(),
                          (xl * yl).sum(), (xl * xl).sum(), int(big.sum()), int((big & (np.abs(y) < 1e-9)).sum())]
        why = str(L.get("reason") or "")
        s_sig = sp[max(0, em - 1)] if sp is not None else np.nan
        s_x = sp[xm] if (sp is not None and b is a) else np.nan
        against = -dd * s_cp * (s_x - s_sig) if np.isfinite(s_sig) and np.isfinite(s_x) else np.nan     # index points moved against the leg
        loss = dd * (float(L["entry"]) - float(L["exit"]))         # the premium lost (₹ a unit)
        v_in = float(vol[em])
        return {"secs": min(SECS_CAP, 60.0 * qty / v_in) if v_in > 0 else None, "track": tr, "sl": why == "stop loss", "tsl": why == "trailing stop loss",
                "against": float(against) if np.isfinite(against) else None, "loss": loss,
                "fill_in": bool(vol[em] > 0), "fill_out": bool(np.nan_to_num(bx[xm, 4]) > 0), "alive": float(np.mean(held > 0)) if len(held) else 0.0,
                "depth": float(np.nanmedian(np.nan_to_num(around, nan=0.0))) / qty if len(around) else 0.0, "oi": float(oi[em]) / qty if np.isfinite(oi[em]) else 0.0,
                "vol_in": float(vol[em]), "qty": qty, "premium": float(L["entry"]), "pos": self.where(day_in, L),
                "cost": cost(a, em, float(L["entry"])) + cost(bx, xm, float(L["exit"]))}


def _dd(pnls):
    if not pnls:
        return 0.0
    eq = np.cumsum(pnls)
    return float(np.max(np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq)) if len(eq) else 0.0


def collect(trades, liq, legs_no):
    """every trade with its chosen leg(s)' facts → [{day, pnl, cost, illiquid, facts}] (read once, added up per period / month)"""
    out = []
    for t in trades:
        fs = [f for L in t["legs"] if L.get("leg") in legs_no for f in [liq.leg(t, L)] if f is not None]
        out.append({"day": t["day"], "pnl": float(t["pnl"]), "cost": sum(f["cost"] for f in fs), "illiquid": bool(t.get("illiquid")), "facts": fs})
    return out


def judge(items, since=None, until=None):
    """the trades of one period → the numbers of that premium (liquidity, where it sits, fill speed, how it follows the index, the stop loss)"""
    tr = [x for x in items if (not since or x["day"] >= since) and (not until or x["day"] <= until)]
    facts = [f for x in tr for f in x["facts"]]
    pnl = [x["pnl"] for x in tr]
    pnl_after = [x["pnl"] - x["cost"] for x in tr]
    n = len(facts)
    if not n:
        return {"trades": len(tr), "legs": 0, "score": 0.0, "grade": "No data", "profit": round(sum(pnl), 2), "profit_after": round(sum(pnl_after), 2)}
    pos = [f["pos"] for f in facts if f.get("pos") is not None]
    where = None
    if pos:                                                       # where the premium sat: its usual place, the middle 80 %, every place's share
        cnt = {}
        for p in pos:
            cnt[p] = cnt.get(p, 0) + 1
        where = {"typical": int(round(float(np.median(pos)))), "lo": int(np.percentile(pos, 10, method="nearest")),
                 "hi": int(np.percentile(pos, 90, method="nearest")), "share": {str(k): round(100 * v / len(pos), 1) for k, v in sorted(cnt.items())}}
    fill = sum(f["fill_in"] and f["fill_out"] for f in facts) / n
    fill_in = sum(f["fill_in"] for f in facts) / n
    alive = float(np.mean([f["alive"] for f in facts]))
    depth = float(np.median([f["depth"] for f in facts]))
    oi = float(np.median([f["oi"] for f in facts]))
    d_sc = min(1.0, math.log1p(max(0.0, depth)) / math.log1p(DEPTH_FULL))
    score = 100 * (W_FILL * fill + W_ALIVE * alive + W_DEPTH * d_sc + W_OI * min(1.0, oi / OI_FULL))
    wins = sum(1 for p in pnl_after if p > 0)
    # 1 fill speed: 60 × quantity ÷ the entry minute's traded contracts (a minute with no trade: not filled in it)
    secs = [f["secs"] for f in facts if f.get("secs") is not None]
    speed = {"secs": round(float(np.median(secs)), 1) if secs else None, "fast": round(100 * sum(1 for v in secs if v <= FAST_SECS) / n, 1),
             "none": round(100 * sum(1 for f in facts if f.get("secs") is None) / n, 1)}
    # 2 how the premium follows the index (pooled minute changes while held, signed so that + = the option's own direction)
    T = np.sum([f["track"] for f in facts if f.get("track")], axis=0) if any(f.get("track") for f in facts) else None
    track = None
    slope = None
    if T is not None and T[0] >= 5:
        N_, Sx, Sy, Sxx, Syy, Sxy = T[:6]
        vx, vy = N_ * Sxx - Sx * Sx, N_ * Syy - Sy * Sy
        corr = (N_ * Sxy - Sx * Sy) / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
        slope = (N_ * Sxy - Sx * Sy) / vx if vx > 0 else None
        withr = T[6] / T[7] if T[7] > 0 else None
        againr = T[8] / T[9] if T[9] > 0 else None
        lag = T[10] / T[11] if T[11] > 0 else None
        late = (lag / (slope + lag)) if (slope and lag and slope + lag > 0 and lag > 0) else 0.0
        track = {"corr": round(100 * corr, 1) if corr is not None else None, "per100": round(100 * slope, 1) if slope is not None else None,
                 "with": round(100 * withr, 1) if withr is not None else None, "against": round(100 * againr, 1) if againr is not None else None,
                 "ratio": round(againr / withr, 2) if (withr and againr is not None and withr > 0) else None,
                 "late": round(100 * late, 1), "stuck": round(100 * T[13] / T[12], 1) if T[12] else None, "minutes": int(N_)}
    # 3 the stop loss: how often, and how often early (the index moved < half of what that loss needs at this premium's sensitivity)
    sls = [f for f in facts if f["sl"]]
    early = [f for f in sls if slope and slope > 0 and f.get("against") is not None and f["against"] < EARLY_SHARE * f["loss"] / slope]
    stop = {"sl": round(100 * len(sls) / n, 1), "tsl": round(100 * sum(1 for f in facts if f["tsl"]) / n, 1),
            "early": round(100 * len(early) / len(sls), 1) if sls and slope else None, "n_sl": len(sls), "n_early": len(early)}
    return {"trades": len(tr), "illiquid": sum(1 for x in tr if x["illiquid"]), "legs": n, "score": round(score, 1), "grade": grade(score), "where": where,
            "fill": round(100 * fill, 1), "fill_in": round(100 * fill_in, 1), "alive": round(100 * alive, 1), "depth": round(depth, 2), "oi": round(oi, 1),
            "premium": round(float(np.median([f["premium"] for f in facts])), 2), "vol_in": round(float(np.median([f["vol_in"] for f in facts])), 0),
            "speed": speed, "track": track, "stop": stop,
            "profit": round(sum(pnl), 2), "profit_after": round(sum(pnl_after), 2), "cost": round(sum(f["cost"] for f in facts), 2),
            "max_dd_after": round(_dd(pnl_after), 2), "win_pct_after": round(100 * wins / len(pnl_after), 1) if pnl_after else 0.0}


def _key(p):
    """a premium as the page writes it (100.0 → "100", 100.5 → "100.5")"""
    return str(int(p)) if float(p).is_integer() else str(p)


def best_of(rows, key, need):
    """the premium with the most profit after liquidity among the liquid ones of a window (row[key]) with enough trades"""
    ok = [r for r in rows if r[key]["trades"] >= need and r[key]["score"] >= LIQUID]
    return max(ok, key=lambda r: (r[key]["profit_after"], r[key]["score"]))["premium"] if ok else None


def values_of(p):
    vals, x = [], float(p["from"])
    while x <= float(p["to"]) + 1e-9 and len(vals) < MAX_VALUES:
        vals.append(round(x, 2))
        x += float(p["step"])
    return vals


def _clean(o):
    """no NaN / ∞ in the report (JSON and Postgres refuse them — O2885 on CRUDEOIL, 2026-12-24): → None"""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


# (owner 2026-12-24, round 3: "CE and PE work slightly differently — ask CE or PE before the run … the deep search across all the data … at the
# end I need the best premium"): a pair's CE and PE are searched apart (`split`), and with `sets` the leg is searched on each stored expiry over
# its own whole stored dates; the final pick is one premium on one expiry.
EXPIRIES = ("current_week", "next_week", "current_month", "next_month")
EXP_LABEL = {"current_week": "This week's expiry", "next_week": "Next week's expiry", "current_month": "This month's expiry",
             "next_month": "Next month's expiry"}
YEAR_MIN = 5                                                       # trades a year needs to name its best premium
STALE_DAYS = 31                                                    # an expiry ending this long before the others is not "now"
MIN_SET_DAYS = 120                                                 # an expiry needs this many stored trading days to be searched


def set_dates(base, st, ci, li):
    """the quant on one search set: its dates, and the searched leg on that expiry"""
    s = copy.deepcopy(base)
    if st:
        s["from"], s["to"] = st["from"], st["to"]
        if st.get("kind"):
            s["cases"][ci]["legs"][li]["expiry"] = st["kind"]
    return s


def _row_of(rows, x):
    return next((r for r in rows if r["premium"] == x), None)


def run_set(base, ci, li, peer, vals, st, mk, lot, prog):
    """one expiry over its dates → that set's rows, recommendation, timeline, years, trend (None = stopped)"""
    b = set_dates(base, st, ci, li)
    legs_no = {li + 1} | ({peer + 1} if peer is not None else set())
    end, first = date.fromisoformat(str(b["to"])), date.fromisoformat(str(b["from"]))
    since = max(first, end - timedelta(days=RECENT_DAYS)).isoformat()
    since3 = max(first, end - timedelta(days=92)).isoformat()      # the latest 3 months · 1 month (the trend now)
    since1 = max(first, end - timedelta(days=31)).isoformat()
    liq = Liq(mk)
    rows, cur = [], None
    for x in [None] + vals:
        if not prog(f"₹{x:g}" if x is not None else "your quant as it is"):
            return None
        s = b if x is None else with_premium(b, ci, li, peer, x)
        items = collect(Run(normalize(s), mk, lot).run(), liq, legs_no)
        row = {"premium": x, "whole": judge(items), "recent": judge(items, since), "m3": judge(items, since3), "m1": judge(items, since1)}
        for mo in sorted({it["day"][:7] for it in items}):          # every month (the best premium on the timeline)
            row.setdefault("months", {})[mo] = {k: v for k, v in judge(items, mo + "-01", mo + "-31").items() if k in ("trades", "score", "profit_after", "grade")}
        for y in sorted({it["day"][:4] for it in items}):           # every year (best in history, year by year)
            row.setdefault("years", {})[y] = {k: v for k, v in judge(items, y + "-01-01", y + "-12-31").items() if k in ("trades", "score", "profit_after", "grade")}
        if x is None:
            cur = row
        else:
            rows.append(row)
    ok = [r for r in rows if r["recent"]["score"] >= LIQUID and r["whole"]["score"] >= LIQUID_WHOLE and r["recent"]["trades"] >= MIN_TRADES
          and r["whole"]["profit_after"] > 0]
    if ok:
        rec = max(ok, key=lambda r: (r["recent"]["profit_after"], r["recent"]["score"]))
        why = (f"Liquid in the latest 6 months ({rec['recent']['grade'].lower()}, score {rec['recent']['score']:g}) and over the whole period "
               f"(score {rec['whole']['score']:g}), with the most profit after liquidity in the latest 6 months.")
        if len(vals) > 2 and rec["premium"] in (vals[0], vals[-1]):
            why += f" It is at the {'top' if rec['premium'] == vals[-1] else 'bottom'} of the premiums tried — try a wider range to see if it goes on improving."
    else:
        rec = max(rows, key=lambda r: (r["recent"]["score"], r["whole"]["score"])) if rows else None
        why = ("No premium tried was liquid and profitable after liquidity in both periods — this is the most liquid one; widen the range or "
               "check the quant.") if rec else ""

    def by(key, need):                                             # the best premium of each month / year
        out = []
        for p in sorted({p for r in rows for p in (r.get(key) or {})}):
            pr = [{"premium": r["premium"], "x": (r.get(key) or {}).get(p) or {"trades": 0, "score": 0, "profit_after": 0}} for r in rows]
            out.append({"m" if key == "months" else "y": p, "best": best_of(pr, "x", need),
                        "rows": {_key(r["premium"]): [mr["x"].get("profit_after"), mr["x"].get("score"), mr["x"].get("trades")] for r, mr in zip(rows, pr)}})
        return out
    timeline, years = by("months", MONTH_MIN), by("years", YEAR_MIN)
    for r in rows + ([cur] if cur else []):
        r.pop("months", None)
        r.pop("years", None)
    whole_ok = [r for r in rows if r["whole"]["score"] >= LIQUID_WHOLE and r["whole"]["trades"] >= MIN_TRADES]
    trend = {"m1": best_of(rows, "m1", WIN_MIN), "m3": best_of(rows, "m3", WIN_MIN), "m6": rec["premium"] if ok and rec else None,
             "whole": max(whole_ok, key=lambda r: (r["whole"]["profit_after"], r["whole"]["score"]))["premium"] if whole_ok else None,
             "since1": since1, "since3": since3}
    kind = b["cases"][ci]["legs"][li].get("expiry")
    return {"kind": kind, "label": EXP_LABEL.get(kind, kind), "from": b["from"], "to": b["to"], "rows": rows, "current": cur,
            "recommended": rec["premium"] if rec else None, "ok": bool(ok), "why": why, "since": since, "timeline": timeline, "years": years,
            "trend": trend}


def run(job, market_for, lot, progress):
    """the search → the report (market_for(set) → the Market of that set's dates; progress(done, total, text) → False = stop)"""
    base, p = job["base"], job["premfind"]
    ci, li = p["leg"]
    split = bool(p.get("split"))
    hit = next((x for x in option_legs(base, split) if x[0] == ci and x[1] == li), None)
    if hit is None:
        raise ValueError("Pick an option leg of this quant")
    _, _, peer, label = hit
    vals = values_of(p)
    sets_in = p.get("sets") or [None]
    total, done = len(sets_in) * (len(vals) + 1), [0]
    sets = []
    for st in sets_in:
        mk = market_for(st)
        lab = EXP_LABEL.get((st or {}).get("kind"), "")

        def prog(text, lab=lab):
            ok_ = progress(done[0], total, f"{lab + ' · ' if lab and len(sets_in) > 1 else ''}{text}")
            done[0] += 1
            return ok_
        res = run_set(base, ci, li, peer, vals, st, mk, lot, prog)
        if res is None:
            return None
        sets.append(res)
    # the final pick: on every expiry its own recommendation (liquid now and over its whole stored history, earning after liquidity in both);
    # among those the one with the most profit after liquidity in the latest 6 months; none qualified → the most liquid one
    # an expiry whose stored data stopped more than a month before the others (BANKNIFTY's weeklies, ended Nov 2024) has no "now": shown, never picked
    last = max(date.fromisoformat(str(x["to"])) for x in sets)
    for x in sets:
        x["ended"] = date.fromisoformat(str(x["to"])) < last - timedelta(days=STALE_DAYS)
    own = base["cases"][ci]["legs"][li].get("expiry")
    ranked = [k for k, s in enumerate(sets) if s["recommended"] is not None and not s["ended"]] or \
             [k for k, s in enumerate(sets) if s["recommended"] is not None]
    good = [k for k in ranked if sets[k]["ok"]]
    if good:                                                        # ties (the same contract on two expiries): the quant's own expiry first
        bi = max(good, key=lambda k: (_row_of(sets[k]["rows"], sets[k]["recommended"])["recent"]["profit_after"], sets[k]["kind"] == own,
                                      _row_of(sets[k]["rows"], sets[k]["recommended"])["recent"]["score"]))
    elif ranked:
        bi = max(ranked, key=lambda k: (_row_of(sets[k]["rows"], sets[k]["recommended"])["recent"]["score"],
                                        _row_of(sets[k]["rows"], sets[k]["recommended"])["whole"]["score"]))
    else:
        bi = 0
    B = sets[bi]
    leg0 = base["cases"][ci]["legs"][li]
    best = None
    if B["recommended"] is not None:
        r = _row_of(B["rows"], B["recommended"])
        best = {"premium": B["recommended"], "kind": B["kind"], "label": B["label"], "ok": B["ok"], "from": B["from"], "to": B["to"],
                "now": B["trend"]["m6"], "whole": B["trend"]["whole"], "recent_profit": r["recent"]["profit_after"], "whole_profit": r["whole"]["profit_after"],
                "score": r["recent"]["score"], "grade": r["recent"]["grade"], "others": len(sets) - 1}
    return _clean({"premfind": {**B, "sets": sets, "best_set": bi, "best": best, "leg": label, "leg_at": [ci, li], "pair": peer is not None,
                                "split": split, "cp": leg0.get("cp"), "own_kind": leg0.get("expiry"), "now": leg0.get("strike") or {}, "values": vals,
                                "liquid": LIQUID, "grades": [[lo, g] for lo, g in GRADES], "weights": [W_FILL, W_ALIVE, W_DEPTH, W_OI]},
                   "summary": {"tested": done[0], "planned": total, "engine": "premium finder", "sets": len(sets)}})
