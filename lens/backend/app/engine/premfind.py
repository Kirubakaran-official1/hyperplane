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
GRADES = ((80, "Very liquid"), (65, "Liquid"), (45, "Thin"), (0, "Illiquid"))


def grade(score):
    return next(g for lo, g in GRADES if score >= lo)


def option_legs(s):
    """the option legs a finder can work on: [(case index, leg index, its pair partner or None, a label)]"""
    out = []
    for ci, c in enumerate(s.get("cases") or []):
        for li, l in enumerate(c.get("legs") or []):
            if l.get("segment") != "option" or (l.get("strike") or {}).get("by") == "ind":
                continue
            peer = next((k for k, x in enumerate(c["legs"]) if k != li and l.get("pair") and x.get("pair") == l.get("pair")), None)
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
        return {"fill_in": bool(vol[em] > 0), "fill_out": bool(np.nan_to_num(bx[xm, 4]) > 0), "alive": float(np.mean(held > 0)) if len(held) else 0.0,
                "depth": float(np.nanmedian(np.nan_to_num(around, nan=0.0))) / qty if len(around) else 0.0, "oi": float(oi[em]) / qty if np.isfinite(oi[em]) else 0.0,
                "vol_in": float(vol[em]), "qty": qty, "premium": float(L["entry"]), "pos": self.where(day_in, L),
                "cost": cost(a, em, float(L["entry"])) + cost(bx, xm, float(L["exit"]))}


def _dd(pnls):
    if not pnls:
        return 0.0
    eq = np.cumsum(pnls)
    return float(np.max(np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq)) if len(eq) else 0.0


def judge(trades, liq, legs_no, since=None):
    """the trades (of one period) → the numbers of that premium"""
    tr = list(trades)                                             # every trade: an illiquid one (no price movement) is the point here
    if since:
        tr = [t for t in tr if t["day"] >= since]
    facts, pnl, pnl_after = [], [], []
    for t in tr:
        c = 0.0
        for L in t["legs"]:
            if L.get("leg") not in legs_no:
                continue
            f = liq.leg(t, L)
            if f is not None:
                facts.append(f)
                c += f["cost"]
        pnl.append(float(t["pnl"]))
        pnl_after.append(float(t["pnl"]) - c)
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
    return {"trades": len(tr), "illiquid": sum(1 for t in tr if t.get("illiquid")), "legs": n, "score": round(score, 1), "grade": grade(score), "where": where, "fill": round(100 * fill, 1), "fill_in": round(100 * fill_in, 1),
            "alive": round(100 * alive, 1), "depth": round(depth, 2), "oi": round(oi, 1), "premium": round(float(np.median([f["premium"] for f in facts])), 2),
            "vol_in": round(float(np.median([f["vol_in"] for f in facts])), 0),
            "profit": round(sum(pnl), 2), "profit_after": round(sum(pnl_after), 2), "cost": round(sum(f["cost"] for f in facts), 2),
            "max_dd_after": round(_dd(pnl_after), 2), "win_pct_after": round(100 * wins / len(pnl_after), 1) if pnl_after else 0.0}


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


def run(job, mk, lot, progress):
    """the search → the report (progress(done, total, text) → False = stop)"""
    base, p = job["base"], job["premfind"]
    ci, li = p["leg"]
    legs = option_legs(base)
    hit = next((x for x in legs if x[0] == ci and x[1] == li), None)
    if hit is None:
        raise ValueError("Pick an option leg of this quant")
    _, _, peer, label = hit
    legs_no = {li + 1} | ({peer + 1} if peer is not None else set())
    vals = values_of(p)
    end = date.fromisoformat(str(base["to"]))
    since = max(date.fromisoformat(str(base["from"])), end - timedelta(days=RECENT_DAYS)).isoformat()
    liq = Liq(mk)
    leg0 = base["cases"][ci]["legs"][li]
    now_st = leg0.get("strike") or {}
    rows, cur = [], None
    total = len(vals) + 1
    for k, x in enumerate([None] + vals):
        if not progress(k, total, f"Premium ₹{x:g}" if x is not None else "Your quant as it is"):
            return None
        s = base if x is None else with_premium(base, ci, li, peer, x)
        trades = Run(normalize(s), mk, lot).run()
        row = {"premium": x, "whole": judge(trades, liq, legs_no), "recent": judge(trades, liq, legs_no, since)}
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
    return _clean({"premfind": {"leg": label, "leg_at": [ci, li], "pair": peer is not None, "now": now_st, "values": vals, "rows": rows, "current": cur,
                         "recommended": rec["premium"] if rec else None, "why": why, "since": since, "from": base["from"], "to": base["to"],
                         "liquid": LIQUID, "grades": [[lo, g] for lo, g in GRADES], "weights": [W_FILL, W_ALIVE, W_DEPTH, W_OI]},
            "summary": {"tested": len(rows) + 1, "planned": total, "engine": "premium finder"}})
