"""The portfolio manager's helpers (round 65, 2026-12-02 — the owner: "about ₹1 Cr in my demat … due to the huge lot quantity … within a fraction
of a month I lost ~₹60 L … I need to sleep in peace with your tool"). Since 2026-12-17 the analysis itself is engine/pf.py (portfolio
intelligence + the Rust lot search core/src/pf.rs); this file keeps what it reads:
  · quant_days — each quant's P&L a day at 1 unit (the quant as built), its worst point inside the day and the money it ties up;
  · traits — what a quant is, in words;
  · read_volumes / capacity — how many units the market really filled at each entry and exit minute (the market limit);
  · groups — the quants whose daily P&L moves together (look-alike groups).
Nothing here changes how a quant trades: the trades are the backtests' own."""
import math
from collections import defaultdict
from datetime import date

import numpy as np

IMPACT = 0.01                                    # extra slippage a side when taking a whole minute's quantity (∝ √ share): 10 % → 0.32 %
GROUP_RHO = 0.5                                  # quants whose daily P&L moves together at least this much form a group
OPT_MARGIN, FUT_MARGIN = 0.12, 0.15              # a sold option / a future: margin as a share of the strike (or price) × quantity — an estimate


def rs(x):
    """₹ the Indian way: ₹1.25 Cr · ₹62.4 L · ₹8,450"""
    a, s = abs(float(x)), "−" if x < 0 else ""
    if a >= 1e7:
        return f"{s}₹{a / 1e7:.2f} Cr"
    if a >= 1e5:
        return f"{s}₹{a / 1e5:.1f} L"
    return f"{s}₹{a:,.0f}"


def _mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


# ── one quant, from its backtest ──
def quant_days(trades):
    """{day: [P&L, the day's worst point, money tied up, turnover]} at 1 unit (the quant as built), from its counted trades. A trade held
    overnight books its P&L (and its worst point) on the day it closes; its money is tied up from the day it opened."""
    out = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    run = defaultdict(lambda: [0.0, 0.0])                    # day → [the P&L so far, the worst so far]
    for t in sorted(trades, key=lambda t: (t.get("exit_day") or t["day"], t["entry_time"])):
        if t.get("illiquid"):
            continue
        d = t.get("exit_day") or t["day"]
        r = run[d]
        r[1] = min(r[1], r[0] + min(float(t.get("low", 0.0)), float(t["pnl"]), 0.0))
        r[0] += float(t["pnl"])
        o = out[d]
        o[0] = r[0]
        o[1] = min(r[1], r[0])
        # owner 2026-12-20: the money of a trade = the most its legs hold AT THE SAME MOMENT — a leg an adjustment opens after the earlier leg
        # closed (a reverse trade, PE 3N's legs one after another) reuses that money; legs open together add up (each leg's entry / exit
        # day and minute; a leg closing in a minute frees its money before one opening in that minute takes it)
        turn, ev = 0.0, []
        for L in t.get("legs") or []:
            q, e, x = float(L.get("qty") or 0), float(L.get("entry") or 0), float(L.get("exit") or 0)
            turn += (e + x) * q
            ref = L.get("ref") or []
            if L.get("action") == "sell":
                m = (float(ref[2]) if len(ref) > 2 and ref[0] == "opt" else e) * q * (OPT_MARGIN if ref and ref[0] == "opt" else FUT_MARGIN)
            elif ref and ref[0] == "fut":
                m = e * q * FUT_MARGIN
            else:
                m = e * q
            d0 = L.get("ed") or t["day"]
            ev.append(((d0, int(L.get("em") if L.get("em") is not None else -1), 1), m))
            ev.append(((L.get("xd") or d0, int(L.get("xm") if L.get("xm") is not None else 10 ** 6), 0), -m))
        money = held = 0.0
        for _, m in sorted(ev, key=lambda z: z[0]):
            held += m
            money = max(money, held)
        o2 = out[t["day"]]
        o2[2] = max(o2[2], money)                            # one trade at a time per quant: its biggest
        o[3] += turn
    return dict(out)


def traits(strategy, trades):
    """what a quant is, in words: the market, CE / PE, bought / sold, held overnight or not, when it enters"""
    legs = [L for c in strategy.get("cases") or [] for L in c.get("legs") or []]
    kinds = sorted({("future" if L.get("segment") == "future" else L.get("cp", "?")) + (" sold" if L.get("action") == "sell" else " bought")
                    for L in legs})
    ems = sorted(_mins(t["entry_time"]) for t in trades if not t.get("illiquid"))
    when = ""
    if ems:
        m = ems[len(ems) // 2]
        when = f"entries around {m // 60:02d}:{m % 60:02d}"
    held = any(t.get("exit_day") for t in trades)
    return {"index": strategy.get("index", "?"), "kinds": kinds, "when": when, "held": held,
            "text": " · ".join(x for x in [strategy.get("index", "?"), ", ".join(kinds), "held overnight" if held else "intraday", when] if x)}


# ── liquidity ──
def _rk(ref):
    return tuple(ref) if ref[0] != "opt" else (ref[0], ref[1], float(ref[2]), ref[3])


def read_volumes(quants, tick=None, window=1):
    """{(script, day, contract, minute): the contract's traded quantity in the `window` minutes from that minute} for every leg's entry
    and exit minute of every quant — an order spread over those minutes (owner 2026-12-02: "a ₹100 Cr order doesn't fill in a fraction
    of a second, it takes some seconds") — each day's option chain (or futures) read once from the blocks"""
    from .market import Market
    need = defaultdict(lambda: defaultdict(set))                 # script → (day, chain) → {(contract, minute)}
    for q in quants:
        idx = q["strategy"].get("index")
        for t in q["trades"]:
            if t.get("illiquid"):
                continue
            for L in t.get("legs") or []:
                ref = L.get("ref")
                if not ref:
                    continue
                script = L.get("script") or idx
                for day, minute in ((L.get("ed") or t["day"], L.get("em", t.get("em", 0))),
                                    (L.get("xd") or t.get("exit_day") or t["day"], L.get("xm", t.get("xm", 0)))):
                    need[script][(day, ("opt", ref[1]) if ref[0] == "opt" else ("fut",))].add((_rk(ref), int(minute)))
    out = {}
    done, total = 0, sum(len(v) for v in need.values())
    for script, by_day in need.items():
        days = sorted(d for d, _ in by_day)
        try:
            mk = Market(script, date.fromisoformat(days[0]), date.fromisoformat(days[-1]), warm=0, history=0)
        except Exception:                                        # noqa: BLE001 — no data for that script: no capacity figure
            continue
        pos = {d.isoformat(): i for i, d in enumerate(mk.days)}
        for (day, chain), items in sorted(by_day.items()):
            done += 1
            if tick and done % 200 == 0:
                tick(0.05 + 0.25 * done / max(1, total), f"Market volume: {done:,} of {total:,} trading days")
            di = pos.get(day)
            if di is None:
                continue
            try:
                if chain[0] == "opt":
                    ks, arr = mk.chain(di, chain[1])
                else:
                    ks, arr = None, None
            except Exception:                                    # noqa: BLE001 — a day without that expiry
                continue
            for ref, minute in items:
                try:
                    if ref[0] == "fut":
                        a = mk.fut[int(ref[1])][di]
                    else:
                        k = int(np.argmin(np.abs(ks - float(ref[2]))))
                        a = arr[k, 0 if ref[3] == "CE" else 1]
                except Exception:                                # noqa: BLE001
                    continue
                u = min(max(minute, 0), a.shape[0] - 1)
                v = float(np.nansum(a[u:u + max(1, int(window)), 4]))
                if not v > 0 and u + window < a.shape[0]:        # no trade in the window: the next minute
                    v = float(a[u + window, 4])
                out[(script, day, ref, minute)] = v if v > 0 else 0.0
    return out


def capacity(trades, index, vol, fill):
    """(the units that fit on 9 of 10 trades, the median, the impact coefficient c: impact ₹ a year at m units = c · m^1.5 per traded day)
    — each leg's quantity against fill × the contract's traded quantity at its entry minute and at its exit minute"""
    caps, c_sum, n = [], 0.0, 0
    for t in trades:
        if t.get("illiquid"):
            continue
        fit, imp = math.inf, 0.0
        for L in t.get("legs") or []:
            q, ref = float(L.get("qty") or 0), L.get("ref")
            if not q or not ref:
                continue
            script = L.get("script") or index
            for day, minute, px in ((L.get("ed") or t["day"], L.get("em", t.get("em", 0)), L.get("entry")),
                                    (L.get("xd") or t.get("exit_day") or t["day"], L.get("xm", t.get("xm", 0)), L.get("exit"))):
                v = vol(script, day, ref, minute)
                if v is None:
                    continue
                fit = min(fit, fill * v / q)
                if v > 0:
                    imp += IMPACT * float(px or 0) * q * math.sqrt(q / v)
                else:
                    imp += IMPACT * float(px or 0) * q          # no volume that minute: as if taking it all
        if fit < math.inf:
            caps.append(fit)
            c_sum += imp
            n += 1
    if not caps:
        return None, None, 0.0
    a = np.array(caps)
    return int(np.floor(np.percentile(a, 10))), int(np.floor(np.median(a))), c_sum


def groups(C, rho=GROUP_RHO):
    """quants that win and lose together: average-link merging while two groups' average correlation is ≥ rho → lists of indices
    (cluster sums kept, so a merge costs one row)"""
    n = len(C)
    G = [[i] for i in range(n)]
    S = np.array(C, dtype=float).copy()
    cnt = np.ones(n)
    alive = np.ones(n, bool)
    while alive.sum() > 1:
        A = S / np.outer(cnt, cnt)
        A[~alive, :] = -np.inf
        A[:, ~alive] = -np.inf
        np.fill_diagonal(A, -np.inf)
        k = int(np.argmax(A))
        i, j = divmod(k, n)
        if A[i, j] < rho:
            break
        i, j = min(i, j), max(i, j)
        S[i, :] += S[j, :]
        S[:, i] += S[:, j]
        cnt[i] += cnt[j]
        alive[j] = False
        G[i] += G[j]
        G[j] = []
    return sorted([g for g in G if g], key=lambda g: (-len(g), g[0]))
