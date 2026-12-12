"""Today's missed minutes, once (2026-12-11 evening, owner: "the live trades need today's data — the server started at 19:00"): when a
deployment starts in the middle of a session (the service's first start, a restart after the stream was down), the minutes of today it never
saw are asked from Fyers ONCE — today's 1-minute candles of the deployment's price line and futures, the same candles the backtest's day files
are built from — and put into the hub's day where a minute is missing (never over a minute the stream made). One request per instrument per day,
through the data limiter (counted in fyers_calls). Option chains are not filled (an entry reads only the current price of its contract)."""
import threading
import time
from datetime import datetime

import numpy as np

from .. import fyers as fy
from .hub import OPEN

_DONE, _LOCK = set(), threading.Lock()


def fill(hub, c, insts):
    """insts: hub instrument numbers (None skipped). Returns {instrument: minutes filled}."""
    now = datetime.now(fy.IST)
    day = now.date()
    out = {}
    if now.weekday() >= 5:                                        # no session on a weekend: nothing to catch up
        return out
    for i in [x for x in insts if x is not None]:
        with _LOCK:
            if (day, i) in _DONE:
                continue
            _DONE.add((day, i))
        mkt = hub.mkt.get(i)
        x = hub.inst[i] if i < len(hub.inst) and hub.inst[i]["i"] == i else next((y for y in hub.inst if y["i"] == i), None)
        if mkt is None or not x or not x.get("fyers"):
            continue
        u_now = now.hour * 60 + now.minute - OPEN[mkt]                # minutes before this one are finished
        if u_now < 2:
            continue
        row = hub.row[i]
        with hub.lock:
            miss = np.isnan(hub.dec[mkt][row, :u_now, 3])
        if miss.sum() < 2:                                            # the stream saw the day (a minute without trades is normal)
            continue
        try:
            f = fy.Fyers(c)
            j = f.call("history", "/data/history", {"symbol": x["fyers"], "resolution": "1", "date_format": 1, "range_from": day.isoformat(),
                                                    "range_to": day.isoformat(), "cont_flag": 1}, symbol=x["fyers"])
            c.commit()
        except Exception as e:                                        # noqa: BLE001 — never stops a deployment; it waits for live prices instead
            print(f"catch-up {x['fyers']}: {type(e).__name__}: {e}", flush=True)
            continue
        cols, rows = fy._candles(j)
        n = 0
        with hub.lock:
            for r in rows:
                ts = int(r[0])
                u = (ts + 19800) // 60 % 1440 - OPEN[mkt]
                if not (0 <= u < u_now) or not np.isnan(hub.dec[mkt][row, u, 3]):
                    continue
                bar = (float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]) if len(r) > 5 and r[5] is not None else 0.0,
                       float(r[6]) if len(r) > 6 and r[6] is not None else np.nan)
                hub.dec[mkt][row, u] = bar
                hub.day_bars[mkt][row, u] = bar
                n += 1
        out[i] = n
        print(f"catch-up {x['fyers']}: {n} of today's minutes filled from Fyers ({int(miss.sum())} were missing)", flush=True)
        time.sleep(0.05)
    return out
