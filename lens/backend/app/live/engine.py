"""Lens Live — the decision engine (Phase 3, 2026-12-11). The live engine IS the backtest: each minute it runs the backtest's own code
(sim.Run — the Rust kernel underneath) on the day so far, with every minute after "now" unknown (NaN), and acts only on the decisions that fall
due now. Nothing is re-implemented, so a live decision can only differ from the backtest if the engine looked ahead somewhere.

The replay gate proves it: a stored day is replayed minute by minute (masked at each minute) and every entry and exit the replay decides must
equal the full-day backtest's — same minute, contract, side, quantity, price and reason — and nothing more. (Pair quants, which read another
script, and positional trades held overnight come in a later step.)"""
import copy
from datetime import date

import numpy as np

from ..engine.market import Market
from ..engine.sim import Run
from ..engine.strategy import normalize
from . import hours

HISTORY = 40


def masked(mk, di, t):
    """a copy of the market in which day di is known only up to minute t (everything after is NaN); other days untouched"""
    m = copy.copy(mk)
    m.spot = mk.spot.copy()
    m.spot[di, t + 1:] = np.nan
    m.fut = mk.fut.copy()
    m.fut[:, di, t + 1:] = np.nan
    m._kept, m._prev = dict(mk._kept), dict(mk._prev)
    m._chains = copy.copy(mk._chains)
    for e in ((mk.meta[di] or {}).get("opt") or {}):
        strikes, ch = mk.chain(di, e)
        ch2 = ch.copy()
        ch2[:, :, t + 1:, :] = np.nan
        m._kept[(di, e)] = (strikes, ch2)
    return m


def events(trades, upto=None):
    """a run's trades → its decisions: ("in", trade, leg, minute, contract, side, qty, price) and ("out", trade, leg, minute, price, reason);
    upto = only those due by that minute (the replay's "now + 1": an order made on minute t's close fills at t + 1)"""
    out = []
    for tr in trades:
        for k, L in enumerate(tr["legs"]):
            em = L.get("em", tr.get("em"))
            if upto is None or em <= upto:
                out.append(("in", tr["no"], k, int(em), str(L.get("ref")), L.get("action"), L.get("qty"), round(float(L["entry"]), hours.DEC)))
            xm = L.get("xm")
            if xm is not None and (upto is None or xm <= upto) and L.get("exit") is not None and L["exit"] == L["exit"]:
                out.append(("out", tr["no"], k, int(xm), round(float(L["exit"]), hours.DEC), L.get("reason")))
    return out


def day_market(s, day):
    return Market(s["index"], day, day, warm=s["warmup"]["days"], history=HISTORY)


def minute_run(s, mk, lot):
    """the engine as live decides: at each minute's close, without the backtest's steps inside a minute (sim.Run.ticks, 2026-12-31)"""
    r = Run(s, mk, lot)
    r.ticks = False
    return r


def replay(strategy, day, lot=1, step=1, log=None):
    """the gate for one stored day: the full-day backtest's decisions vs the decisions made minute by minute on the masked day"""
    s = normalize({**strategy, "from": day.isoformat(), "to": day.isoformat()})
    if any(i.get("script") for i in s["indicators"]) or any(L.get("script") for c in s["cases"] for L in c["legs"]):
        return {"skipped": "a pair quant (reads another script) — replayed in a later step"}
    if (s["options"].get("positional") or {}):
        return {"skipped": "a positional quant — replayed in a later step"}
    mk = day_market(s, day)
    di = len(mk.days) - 1
    full = events(minute_run(s, mk, lot).run())
    seen = {}
    N = mk.N
    for t in range(0, N, step):
        got = events(minute_run(s, masked(mk, di, t), lot).run(), upto=t + 1)
        for e in got:
            if e not in seen:
                seen[e] = t
        if log and t % 75 == 0:
            log(f"{day} minute {t}: {len(seen)} decisions so far")
    live = sorted(seen, key=lambda e: (e[3], e))
    full_s, live_s = set(full), set(live)
    # on time = known on the close of the minute before it falls due (decided on t's close, filled at t + 1); "late" = known only later
    late = [e for e in live if seen[e] > e[3] - 1 + (step - 1)]
    return {"day": day.isoformat(), "full": len(full), "live": len(live), "same": full_s == live_s,
            "missing": sorted(full_s - live_s)[:10], "extra": sorted(live_s - full_s)[:10], "late": late[:10], "n_late": len(late)}


def gate(strategy, days, lot=1, log=None):
    out = [replay(strategy, d if isinstance(d, date) else date.fromisoformat(d), lot, log=log) for d in days]
    return {"days": out, "ok": all(r.get("same") or r.get("skipped") for r in out)}
