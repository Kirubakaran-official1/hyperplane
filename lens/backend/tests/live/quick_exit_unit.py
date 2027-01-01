"""Quick exit (an adjustment that reads a leg's own profit / loss / price and closes it) — the owner's rule, 2026-12-26:
  live     — waits for the minute's end, reads the leg's CLOSE, and exits when the condition is met;
  backtest — checks the minute's LOW (a loss, for a bought leg) / HIGH (a profit) and closes at that price, as Qubit;
  the stop loss and the target stay inside the minute in both.

  docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v ./backend/app:/app/app lens-api python -m tests.live.quick_exit_unit
  (the stored NIFTY days and the database, only read; DAYS=…)

Every expected exit is worked out here from the stored option minutes, not by the engine. Each case runs on the Rust core and on Python."""
import os
import sys
from datetime import date

import numpy as np

from app import fyers as fy
from app.blocks import trading_days
from app.db import pool
from app.engine import core
from app.engine.runner import lot_sizes
from app.engine.sim import Run
from app.live import engine

FAIL = []


def ok(cond, what, info=""):
    print(("PASS " if cond else "FAIL ") + what + (f"   [{info}]" if not cond and info != "" else ""), flush=True)
    if not cond:
        FAIL.append(what)


def quant(cp, action, field, x, sl=None):
    return {"name": "QE", "index": "NIFTY", "from": "2026-01-01", "to": "2026-01-01", "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
            "cases": [{"name": "Case 1", "entry": {"terms": [{"left": {"clock": "now"}, "op": "at_or_above", "right": {"time": "10:00"}}], "joins": []}, "exit": None,
                       "legs": [{"segment": "option", "expiry": "current_month", "cp": cp, "strike": {"by": "atm"}, "lots": 1, "action": action,
                                 "sl": {"unit": "pct", "value": sl} if sl else None, "tp": None}],
                       "adjustments": [{"name": "Quick exit", "when": {"terms": [{"left": {"leg": 1, "field": field}, "op": "at_or_above", "right": {"num": x}}], "joins": []},
                                        "actions": [{"do": "close", "leg": 1}]}]}],
            "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 1}}


def first(series, L, field, x, how):
    """(minute the exit is known in, its price) by hand: how = "touch" (the minute's first price where it is there already, else its worst / best price) or "close" """
    d, e, em = 1 if L["action"] == "buy" else -1, float(L["entry"]), int(L["em"])
    for u in range(em, 355):
        o, hi, lo, c = [float(v) for v in series[u, :4]]
        if np.isnan(c):
            continue
        for p in ([c] if how == "close" else [o, lo if (field == "loss_pct") == (d > 0) else hi]):
            if d * (p - e) / e * 100 * (-1 if field == "loss_pct" else 1) >= x - 1e-9:
                return u, p
    return None


def main():
    pool.open(wait=True)
    with pool.connection() as c:
        fy.load_scripts(c)
        lot = int(lot_sizes(c)["NIFTY"])
        c.commit()
    ds = [date.fromisoformat(str(x)[:10]) for x in trading_days("NIFTY")][-1 - int(os.environ.get("DAYS", "12")):-1]
    lib = core.LIB
    cases = [("bought CE, loss", "CE", "buy", "loss_pct", 4), ("bought PE, loss", "PE", "buy", "loss_pct", 4), ("bought CE, profit", "CE", "buy", "profit_pct", 5),
             ("sold CE, loss", "CE", "sell", "loss_pct", 4)]
    for name, cp, act, field, x in cases:
        n = later = 0
        pnl = [0.0, 0.0]
        bad = []
        for D in ds:
            s = engine.normalize({**quant(cp, act, field, x), "from": D.isoformat(), "to": D.isoformat()})
            mk = engine.day_market(s, D)
            di = len(mk.days) - 1
            for on in (True, False):
                core.LIB = lib if on else None
                got = []
                for live in (None, {}):
                    trs = Run(s, mk, lot, live=live).run()
                    got.append(trs[0]["legs"][0] if trs else None)
                core.LIB = lib
                if got[0] is None or got[1] is None:
                    if got[0] is not got[1]:
                        bad.append((str(D), "a trade in one only"))
                    continue
                strikes, ch = mk.chain(di, got[0]["ref"][1])
                ser = ch[list(map(float, strikes)).index(float(got[0]["ref"][2])), 0 if cp == "CE" else 1]
                for L, how in zip(got, ("touch", "close")):
                    w = first(ser, L, field, x, how)
                    is_q = L["reason"] == "Quick exit"
                    if w is None:
                        if is_q:
                            bad.append((str(D), how, "exit without its condition"))
                    elif not is_q or abs(L["exit"] - w[1]) > 0.006 or L["xm"] != w[0] + (how == "close"):
                        bad.append((str(D), how, "rust" if on else "python", w, (L["xm"], L["exit"], L["reason"])))
                if on:
                    n += got[0]["reason"] == "Quick exit"
                    later += got[1]["xm"] > got[0]["xm"] + 1
                    for i in (0, 1):
                        pnl[i] += (got[i]["exit"] - got[i]["entry"]) * (1 if act == "buy" else -1)
        ok(not bad and n > 0, f"{name} {x} %: {len(ds)} days, {n} quick exits — backtest at the minute's {'low' if (field == 'loss_pct') == (act == 'buy') else 'high'}, live at the close "
           f"(Rust and Python)", bad[:4])
        print(f"     live exited in a later minute (or not at all) on {later} days: the touch alone did not close it; points: backtest {pnl[0]:.1f}, live {pnl[1]:.1f}")
    # inside the running minute nothing is decided: the day known only up to minute t gives the exit for t + 1, never earlier
    D = ds[-1]
    s = engine.normalize({**quant("CE", "buy", "loss_pct", 4), "from": D.isoformat(), "to": D.isoformat()})
    mk = engine.day_market(s, D)
    di = len(mk.days) - 1
    full = [e for e in engine.events(Run(s, mk, lot, live={}).run()) if e[0] == "out"]
    if full and full[0][5] == "Quick exit":
        x = full[0][3]
        at = [[e for e in engine.events(Run(s, engine.masked(mk, di, t), lot, live={}).run(), upto=t + 1) if e[0] == "out"] for t in (x - 2, x - 1)]
        ok(at[0] == [] and at[1] == full, f"minute by minute ({D}): decided on the close of its minute, not before", (at, full))
    # the stop loss stays inside the minute in live: its level comes from the tick, before any close
    s = engine.normalize({**quant("CE", "buy", "loss_pct", 90, sl=4), "from": D.isoformat(), "to": D.isoformat()})
    base = Run(s, mk, lot).run()[0]["legs"][0]
    r = Run(s, mk, lot, live={(1, 0): [(base["xm"], 2, round(base["exit"], 2), base["exit"], None, 0)]} if base["reason"] == "stop loss" else {}).run()[0]["legs"][0]
    ok(base["reason"] != "stop loss" or (r["reason"] == "stop loss" and r["xm"] == base["xm"] and abs(r["exit"] - base["exit"]) < 0.01),
       f"the stop loss still acts inside its minute, at its level ({base['reason']} {base['exit']})", (base["xm"], r["xm"], r["exit"], r["reason"]))


if __name__ == "__main__":
    main()
    print("ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: " + " · ".join(FAIL))
    sys.exit(1 if FAIL else 0)
