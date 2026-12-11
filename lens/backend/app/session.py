"""The trading day of each market (round 58, owner 2026-11-28: "bring the commodities — gold, silver, crude oil … both sessions").

    NSE / BSE (indices, stocks)   09:15 … 15:29   375 one-minute candles a day
    MCX (commodities)             09:00 … 23:54   895 one-minute candles a day — the whole trading day, both sessions (23:30 in the US
                                                  summer: the minutes after the close stay empty)

A minute is its place in the day: 0 = the opening minute. A day's arrays are (days, n, fields), so a day's length can always be read
from its data (array.shape[1]); every NSE path keeps 375 — its numbers do not change."""

NSE = {"kind": "nse", "n": 375, "open_min": 9 * 60 + 15, "open": "09:15", "close": "15:30", "last": "15:29", "start": "09:15", "end": "15:15"}
MCX = {"kind": "mcx", "n": 895, "open_min": 9 * 60, "open": "09:00", "close": "23:55", "last": "23:54", "start": "09:00", "end": "23:15"}
BY_N = {NSE["n"]: NSE, MCX["n"]: MCX}


def of(idx):
    """the session of a script (fyers.INDICES: a commodity → MCX, anything else → NSE)"""
    from . import fyers as fy
    return MCX if (fy.INDICES.get(idx) or {}).get("grp") == "commodity" else NSE


def of_n(n):
    """the session of a day of n minutes (a day's arrays carry their length): MCX for 895, NSE otherwise"""
    return BY_N.get(int(n), NSE)


def is_commodity(idx):
    return of(idx) is MCX


def hhmm(m, ses=NSE):
    """minute of the session → "HH:MM" (0 = its opening minute)"""
    t = ses["open_min"] + int(m)
    return f"{t // 60:02d}:{t % 60:02d}"
