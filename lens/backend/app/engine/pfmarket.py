"""
Premium Finder — the app (owner 2026-12-25: "move the premium finder into its own app instead of quant-wise … every script that has options —
stock or commodity — with a filter … the table directly brings the best premium: NIFTY weekly CE, weekly PE, monthly CE, monthly PE … only monthly
when it has only monthly … a Premium Finder button: the script, CE or PE, from / to premium with steps (more than 40) … the graphs: filling the
lots, the deviation from the spot, the liquidity upward and downward … the same Rust engine").

No quant here: the market itself. For one script, one expiry kind (weekly = the nearest expiry while weekly contracts are stored · monthly = the
nearest monthly) and each side (CE, PE), the Rust scan (core.prem_scan, prem.rs) reads every stored strike's every minute of every stored day →
per premium band (the candidates ± half a step) and per strike place (ATM ± 40): lots traded a minute (median and a slow minute), minutes with a
trade, OI, how the premium moved with the index and the futures (correlation, ₹ per 100 points as the index rises / falls, stuck minutes).
The best premium = the most liquid one that also follows the index (≥ 70 %) and does not hunt the stop loss (falls ≤ 1.1× as fast as it
rises) — owner 2026-12-25: "the more liquid is the best, not the profit". No profit or value part. Marks shown:
  fills   lots that trade in an average minute (median minute's lots × minutes with a trade) ÷ the most liquid premium tried's = the score
  tracks  the index and futures correlation × (1 − stuck minutes), 50 % → 90 %
  stops   falls ÷ rises: how much faster it falls when the index turns against a buyer than it rises when it helps (0.9× full … 1.3× none);
          for a seller the other way round
          per rupee, dearer ones fill and track better: the balance is the point
Eligible: minutes with a trade ≥ 50 %, your lots fill within a minute, moves with the index ≥ 50 % (else the best of the rest, said so).
Judged on the latest 6 months; the whole stored history is shown beside it.
"""
import math
from datetime import date, timedelta

import numpy as np

from . import core
from .premfind import OFF_MAX, STUCK_MOVE, _group

RECENT_DAYS = 183
MAX_VALUES = 200
FILL_HEAD, TRACK_LO, TRACK_HI, HUNT_GOOD, HUNT_BAD = 20.0, 50.0, 90.0, 0.9, 1.3
W = {"fill": 0.5, "track": 0.25, "hunt": 0.25}      # owner 2026-12-25: "the more liquid is the best, not the profit" — liquidity leads, no value / profit part
OK_TRADED, OK_SECS, OK_CORR, OK_RATIO = 50.0, 60.0, 50.0, 1.10
OK_TRACK = 70.0                                     # "Tracks the index": moves with it at least 70 % (a gate for the best premium)
MIN_DAYS, STALE_DAYS = 60, 31
KINDS = (("weekly", "current_week"), ("monthly", "current_month"))
LABEL = {"weekly": "Weekly", "monthly": "Monthly"}


def values_of(frm, to, step):
    vals, x = [], float(frm)
    while x <= float(to) + 1e-9 and len(vals) < MAX_VALUES:
        vals.append(round(x, 2))
        x += float(step)
    return vals


def _nice(x):
    """a round step: 1 · 2 · 2.5 · 5 × 10^k at or above x"""
    m = 10 ** math.floor(math.log10(max(x, 1e-9)))
    return next(f * m for f in (1, 2, 2.5, 5, 10) if f * m >= x - 1e-9)


def windows(mk):
    """the days each kind can be read: weekly = from the first to the last day whose nearest expiry is a weekly one (BANKNIFTY's weeklies end
    Nov 2024); monthly = every day with a monthly expiry stored → {"weekly": (i0, i1) | None, "monthly": …}"""
    wk, mo = [], []
    for di, m in enumerate(mk.meta):
        opt = (m or {}).get("opt") or {}
        if not opt:
            continue
        exps = (m or {}).get("_exps") or sorted(opt)
        if exps and not opt[exps[0]].get("monthly"):
            wk.append(di)
        if any(v.get("monthly") for v in opt.values()):
            mo.append(di)
    return {"weekly": (wk[0], wk[-1]) if len(wk) >= MIN_DAYS else None, "monthly": (mo[0], mo[-1]) if len(mo) >= MIN_DAYS else None}


def auto_range(mk, kind, cp, i1):
    """the premiums to try when none are given: around the at-the-money premium of the last stored days (10:00), from a tenth of it to 1.3 ×,
    in about 30 round steps"""
    from .optind import STEP
    seen = []
    for di in range(i1, max(-1, i1 - 15), -1):
        try:
            ex = mk.expiry(di, kind)
            strikes, arr = mk.chain(di, ex) if ex else (None, None)
        except Exception:                                         # noqa: BLE001
            continue
        if strikes is None or len(strikes) < 2:
            continue
        t = min(45, arr.shape[2] - 1)
        line = mk.spot[di, :, 3]
        ok = np.flatnonzero(np.isfinite(line))                    # the minute-45 price, else the nearest stored one (a commodity's
        if not len(ok):                                           # line comes from its futures and can be empty at a minute)
            continue
        t = int(ok[np.argmin(np.abs(ok - t))])
        s = float(line[t])
        step = STEP.get(mk.idx) or float(np.min(np.diff(strikes)))
        k = np.where(np.isclose(strikes, round(s / step) * step))[0]
        if len(k):
            c = arr[int(k[0]), 0 if cp == "CE" else 1, :, 3]
            v = float(np.nanmedian(c)) if np.isfinite(c).any() else np.nan
            if np.isfinite(v) and v > 0:
                seen.append(v)
    if not seen:
        return None
    a = float(np.median(seen))
    st = _nice(max(0.5, 1.2 * a / 30))
    lo = max(st, math.floor(0.1 * a / st) * st)
    hi = math.ceil(1.3 * a / st) * st
    return {"from": round(lo, 2), "to": round(hi, 2), "step": round(st, 2), "atm": round(a, 1)}


def scan_both(mk, kind, i0, i1, cps, bands, half, lot, since):
    """one pass over the days: each chain read once, scanned for every side asked → {cp: (A whole, R recent)}"""
    from .optind import STEP
    G = len(bands) + 2 * OFF_MAX + 1
    acc = {cp: (np.zeros((G, core.PREM_F)), np.zeros((G, core.PREM_F))) for cp in cps}
    bands = np.array(bands, np.float64)
    step0, days = STEP.get(mk.idx), 0
    for di in range(i0, i1 + 1):
        try:
            ex = mk.expiry(di, kind)
            if not ex:
                continue
            strikes, arr = mk.chain(di, ex)
        except Exception:                                         # noqa: BLE001 — no chain that day
            continue
        if arr.shape[-1] < 6 or len(strikes) < 2:
            continue
        step = step0 or float(np.min(np.diff(strikes)))
        rec = mk.days[di].isoformat() >= since
        for cp in cps:
            A, R = acc[cp]
            core.prem_scan(arr, strikes, mk.spot[di, :, 3], mk.fut[0, di, :, 3], 0 if cp == "CE" else 1, step, lot, bands, half, OFF_MAX,
                           STUCK_MOVE, A, R if rec else None)
        days += 1
    return acc, days


def _raw(g, ref_lots):
    if not g:
        return None
    corr = [c for c in (g.get("corr"), g.get("corr_f")) if c is not None]
    lev = (g["per100"] / g["premium"] * 100) if (g.get("per100") is not None and g.get("premium")) else None
    return {"lpm": g["lpm"], "traded": g["traded"], "secs": round(60.0 * ref_lots / g["lpm"], 1) if g.get("lpm") else None,
            "track": (sum(corr) / len(corr)) * (1 - (g.get("stuck") or 0) / 100) if corr else None, "ratio": g.get("ratio"),
            "lev": round(lev, 2) if lev is not None else None, "corr": g.get("corr"), "corr_f": g.get("corr_f")}


def choose(rows, ref_lots, per="recent"):
    """the best premium → (row, tier); row[key] = {score, parts, raw} on the eligible ones"""
    key = "best" if per == "recent" else "best_whole"
    for r in rows:
        g = r.get(per) if per == "whole" else (r.get("recent") or r.get("whole"))
        r[key] = {"raw": _raw(g, ref_lots)}

    def passes(r, tier):
        b = r[key]["raw"]
        if not b:
            return False
        if tier == 3:
            return True
        if (b["corr"] or 0) < OK_CORR:
            return False
        return tier == 2 or ((b["traded"] or 0) >= OK_TRADED and b["secs"] is not None and b["secs"] <= OK_SECS)
    tier = next((t for t in (1, 2, 3) if any(passes(r, t) for r in rows)), None)
    if tier is None:
        return None, None
    pool = [r for r in rows if passes(r, tier)]
    clip = lambda x: max(0.0, min(1.0, x))                          # noqa: E731
    # liquidity = lots that trade in an average minute (the median minute's lots × the share of minutes with a trade), against the most liquid
    # premium tried — straight, not on a log scale (owner 2026-12-25: "which has the more liquid is the best, not the profit"; on a log scale
    # 1,386 and 1,704 lots a minute looked the same and tracking decided)
    flow = lambda b: (b["lpm"] or 0) * (b["traded"] or 0) / 100     # noqa: E731
    top = max([flow(r[key]["raw"]) for r in pool] or [0])
    for r in pool:
        b = r[key]["raw"]
        parts = {"fill": clip(flow(b) / top) if top > 0 else 0.0,
                 "track": clip((b["track"] - TRACK_LO) / (TRACK_HI - TRACK_LO)) if b["track"] is not None else 0.5,
                 "hunt": clip((HUNT_BAD - b["ratio"]) / (HUNT_BAD - HUNT_GOOD)) if b["ratio"] is not None else 0.5}
        r[key]["parts"] = {k: round(100 * v) for k, v in parts.items()}
        r[key]["gates"] = int(b["corr"] is not None and b["corr"] >= OK_TRACK) + int(b["ratio"] is not None and b["ratio"] <= OK_RATIO)
        r[key]["score"] = round(100 * parts["fill"], 1)            # the score = liquidity against the most liquid premium tried
        r[key]["pool"] = True
    # the best = the most liquid premium among those that follow the index and do not hunt the stop loss (both checks; else one; else any)
    # (thin markets — GOLD / SILVER options — trade nothing in the median minute: then the share of minutes with a trade decides)
    return max(pool, key=lambda r: (r[key]["gates"], flow(r[key]["raw"]), r[key]["raw"]["traded"] or 0, -r["premium"])), tier


def _n(v):
    if v >= 100:
        t = str(int(round(v)))
        head, tail = t[:-3], t[-3:]
        while len(head) > 2:
            tail, head = head[-2:] + "," + tail, head[:-2]
        return (head + "," + tail) if head else tail
    return f"{v:g}"


def checks(r, ref_lots, side):
    b = r["best"]["raw"]
    g = r.get("recent") or r.get("whole") or {}
    lots = f"{ref_lots:g} lot{'s' if ref_lots != 1 else ''}"
    sec = b.get("secs")
    when = "under a second" if sec is not None and sec < 1 else f"about {sec:g} s" if sec is not None and sec < 60 else \
        f"about {sec / 60:.1f} min" if sec is not None else None
    up, dn = g.get("with"), g.get("against")
    return [
        {"k": "fill", "label": "Fills fast", "ok": bool(sec is not None and sec <= OK_SECS and (b.get("traded") or 0) >= OK_TRADED),
         "text": f"{lots} fill in {when} · {_n(b['lpm'])} lots trade a minute · a trade in {b['traded']:g}% of minutes" if when else "not enough market data"},
        {"k": "track", "label": "Tracks the index", "ok": bool(b.get("corr") is not None and b["corr"] >= OK_TRACK),
         "text": (f"moves with the index {b['corr']:g}%" + (f" · with the futures {b['corr_f']:g}%" if b.get("corr_f") is not None else "")
                  + (f" · stuck {g['stuck']:g}% of big index moves" if g.get("stuck") is not None else "")) if b.get("corr") is not None else "not enough data"},
        {"k": "hunt", "label": "Does not hunt the stop loss", "ok": bool(b.get("ratio") is not None and b["ratio"] <= OK_RATIO),
         "text": (f"falls {b['ratio']:g}× as fast as it rises" + (f" · ₹{abs(up):g} up / ₹{abs(dn):g} down per 100 index points" if up is not None and dn is not None else ""))
         if b.get("ratio") is not None else "not enough data"},
    ]


def analyse(mk, idx, lot, kinds=None, cps=("CE", "PE"), rng=None, ref_lots=10.0, side="buy", progress=None):
    """one script → [report per (kind, cp)] (kinds: subset of weekly / monthly; rng = {from, to, step} or None = automatic per kind and side)"""
    if core.LIB is None:
        raise ValueError("The Rust engine core is not loaded")
    win = windows(mk)
    last = len(mk.days) - 1
    out = []
    for kname, kind in KINDS:
        if kinds and kname not in kinds:
            continue
        w = win.get(kname)
        if not w:
            out += [{"idx": idx, "kname": kname, "cp": cp, "none": True,
                     "why": f"No {kname} options stored for {idx}"} for cp in cps]
            continue
        i0, i1 = w
        frm, to = mk.days[i0].isoformat(), mk.days[i1].isoformat()
        since = max(mk.days[i0], mk.days[i1] - timedelta(days=RECENT_DAYS)).isoformat()
        ended = (mk.days[last] - mk.days[i1]).days > STALE_DAYS
        if ended:                                                  # owner 2026-12-25: "BN doesn't have the weekly — how does it show a best
            out += [{"idx": idx, "kname": kname, "cp": cp, "none": True, "stopped": to, "from": frm,   # premium?" (NSE stopped it in Nov 2024)
                     "why": f"{idx} has no {kname} options now — they stopped in {mk.days[i1]:%b %Y}"} for cp in cps]
            continue
        rngs = {cp: (rng or auto_range(mk, kind, cp, i1)) for cp in cps}
        groups = {}                                                # one scan per distinct range (automatic ranges differ per side)
        for cp in cps:
            r_ = rngs[cp]
            if not r_:
                continue
            groups.setdefault((r_["from"], r_["to"], r_["step"]), []).append(cp)
        for (a, b_, st), cpl in groups.items():
            if progress:
                progress(f"{idx} · {LABEL[kname]} {' / '.join(cpl)}")
            vals = values_of(a, b_, st)
            acc, days = scan_both(mk, kind, i0, i1, cpl, vals, st / 2, lot, since)
            for cp in cpl:
                A, R = acc[cp]
                sell = side == "sell"
                rows = [{"premium": v, "whole": _group(A[i], sell), "recent": _group(R[i], sell)} for i, v in enumerate(vals)]
                places = []
                for o in range(-OFF_MAX, OFF_MAX + 1):
                    i = len(vals) + o + OFF_MAX
                    gw, gr = _group(A[i], sell, 200), _group(R[i], sell, 100)
                    if gw or gr:
                        places.append({"off": o, "whole": gw, "recent": gr})
                rec, tier = choose(rows, ref_lots)
                recw, _ = choose(rows, ref_lots, "whole")
                rep = {"idx": idx, "kname": kname, "kind": kind, "label": f"{LABEL[kname]} {cp}", "cp": cp, "side": side, "lot": lot,
                       "ref_lots": ref_lots, "from": frm, "to": to, "since": since, "ended": ended, "days": days, "range": rngs[cp],
                       "values": vals, "rows": rows, "places": places, "best": rec["premium"] if rec else None, "tier": tier,
                       "best_whole": recw["premium"] if recw else None, "checks": checks(rec, ref_lots, side) if rec else None,
                       "score": rec["best"]["score"] if rec else None, "parts": rec["best"]["parts"] if rec else None,
                       "why": {1: "Fills your lots within a minute, trades most minutes and moves with the index — the most liquid premium that also follows the index and does not hunt the stop loss.",
                               2: "No premium filled your lots within a minute — this one moves with the index and has the best balance of the rest.",
                               3: "No premium moved with the index at least half the time — this is the best of what is there."}.get(tier, "")}
                out.append(rep)
    return out


def summary_of(rep):
    """the dashboard's cell: the best premium and its headline numbers"""
    if rep.get("none") or rep.get("best") is None:
        return {"none": True, "why": rep.get("why"), "stopped": rep.get("stopped")}
    r = next(x for x in rep["rows"] if x["premium"] == rep["best"])
    b = r["best"]["raw"]
    return {"best": rep["best"], "best_whole": rep["best_whole"], "score": rep["score"], "tier": rep["tier"], "ended": rep["ended"], "to": rep["to"],
            "lpm": b["lpm"], "secs": b["secs"], "corr": b["corr"], "corr_f": b["corr_f"], "ratio": b["ratio"], "lev": b["lev"],
            "ok": sum(1 for c in rep["checks"] or [] if c["ok"]), "n": len(rep["checks"] or [])}
