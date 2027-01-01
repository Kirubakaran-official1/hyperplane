"""Delta Exchange in Lens Live: the days that ended but are not in the stored day files yet (Delta's day ends at 17:30 and the next one begins in the same
second). Their minutes are asked from Delta itself and added to the stored history the way the day files are built (delta.load_script, blocks.build):
a quant trades on at 17:31 and its indicators still have every day before today. No sign-in is needed."""
import threading
import time
from datetime import timedelta

import numpy as np

from .. import delta
from .. import fyers as fy
from ..engine import market as mkt_mod
from . import hours

MOST = 5                        # days not stored that are filled in like this; more = the evening's loading has failed for days: no trading
_DAY, _LOCK = {}, threading.Lock()


def grid(rows, t0, fields):
    from ..blocks import ffill
    g = np.full((hours.MINUTES["DELTA"], 5 + (fields == 6)), np.nan, np.float32)
    for r in rows:
        u = (int(r[0]) - t0) // 60
        if 0 <= u < len(g):
            g[u, :5] = (*r[1:5], r[5] or 0)
    return ffill(g, 3, (0, 1, 2), 4, carry=(5,) if fields == 6 else ())


def minutes(idx, d):
    """one finished day → (its price line, its perpetual), as in the day files"""
    with _LOCK:
        if (idx, d) in _DAY:
            return _DAY[(idx, d)]
    t0 = delta.day_start(d)
    for k in range(6):                                            # (asked in the day's last seconds: Delta's last candle comes a moment later)
        fut = delta.candles(idx, t0, t0 + 86400)
        if (fut and fut[-1][0] >= t0 + 86340) or time.time() > t0 + 86400 + 60:
            break
        time.sleep(2)
    if not fut:
        raise mkt_mod.NoData(f"Delta Exchange has no {idx} prices of {d:%d %b}")
    ix = ((fy.INDICES.get(idx) or {}).get("info") or {}).get("index")
    line = delta.candles(ix, t0, t0 + 86400) if ix else []
    got = grid([(*r[:5], 0) for r in (line if len(line) >= 720 else fut)], t0, 5), grid(fut, t0, 6)
    with _LOCK:
        for k in [k for k in _DAY if k[1] < d - timedelta(days=MOST + 2)]:
            del _DAY[k]
        _DAY[(idx, d)] = got
    return got


def market(idx, start, last, stored, **kw):
    """the stored history up to `stored` + the finished days after it up to `last`"""
    m = mkt_mod.Market(idx, min(start, stored), stored, **kw)
    for k in range(1, (last - stored).days + 1):
        d = stored + timedelta(days=k)
        sp, fu = minutes(idx, d)
        n = mkt_mod.Market.__new__(mkt_mod.Market)
        n.__dict__.update(m.__dict__)
        n.days = list(m.days) + [d]
        n.spot = np.concatenate([m.spot, sp[None]], axis=0)
        f2 = np.full((2, 1, *fu.shape), np.nan, np.float32)
        f2[0, 0] = fu
        n.fut = np.concatenate([m.fut, f2], axis=1)
        n.meta = list(m.meta) + [{"day": d.isoformat(), "fut": list(m.meta[-1].get("fut") or []), "opt": {}, "_exps": []}]
        n.first = len(n.days) - 1
        m = n
    return m
