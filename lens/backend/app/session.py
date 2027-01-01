"""The trading day of each market (round 58, owner 2026-11-28: "bring the commodities — gold, silver, crude oil … both sessions").

    NSE / BSE (indices, stocks)   09:15 … 15:29   375 one-minute candles a day
    MCX (commodities)             09:00 … 23:54   895 one-minute candles a day — the whole trading day, both sessions (23:30 in the US
                                                  summer: the minutes after the close stay empty)
    Delta Exchange (crypto, US stock and metal perpetuals, owner 2027-01-01)   17:30 … 17:29 the next day   1,440 candles a day, every day of
                                                  the year. The owner's choice: its options expire at 17:30 IST, so a day is the life of one daily
                                                  option, and CPR / yesterday / the week read those days (Delta's own daily candle on its chart
                                                  starts at 05:30 IST, 00:00 UTC — its daily numbers differ a little). A day carries the date it
                                                  ENDS on = the expiry date of its daily option: 31 Dec 17:30 … 1 Jan 17:29 is the day "1 Jan"

A minute is its place in the day: 0 = the opening minute. A day's arrays are (days, n, fields), so a day's length can always be read
from its data (array.shape[1]); every NSE path keeps 375 — its numbers do not change."""

NSE = {"kind": "nse", "n": 375, "open_min": 9 * 60 + 15, "open": "09:15", "close": "15:30", "last": "15:29", "start": "09:15", "end": "15:15"}
MCX = {"kind": "mcx", "n": 895, "open_min": 9 * 60, "open": "09:00", "close": "23:55", "last": "23:54", "start": "09:00", "end": "23:15"}
DELTA = {"kind": "delta", "n": 1440, "open_min": 17 * 60 + 30, "open": "17:30", "close": "17:30", "last": "17:29", "start": "17:30", "end": "17:25"}
BY_N = {NSE["n"]: NSE, MCX["n"]: MCX, DELTA["n"]: DELTA}
MKT = {"nse": "NSE", "mcx": "MCX", "delta": "DELTA"}              # a session → Lens Live's name of the market


def of(idx):
    """the session of a script (fyers.INDICES: a commodity → MCX, a Delta Exchange perpetual → DELTA, anything else → NSE)"""
    from . import fyers as fy
    g = (fy.INDICES.get(idx) or {}).get("grp")
    return MCX if g == "commodity" else DELTA if g == "delta" else NSE


def of_n(n):
    """the session of a day of n minutes (a day's arrays carry their length): MCX for 895, Delta for 1,440, NSE otherwise"""
    return BY_N.get(int(n), NSE)


def is_commodity(idx):
    return of(idx) is MCX


def day_of(ses, now):
    """the trading day a moment (IST) belongs to: its date — on Delta from 17:30 on the next date (the day is named after the 17:30 it ends at)"""
    from datetime import timedelta
    return (now + timedelta(minutes=1440 - ses["open_min"])).date() if ses["n"] == 1440 else now.date()


def date_at(ses, day, m):
    """the calendar date of minute m of a trading day"""
    from datetime import timedelta
    return day - timedelta(days=1) if ses["n"] == 1440 and int(m) < 1440 - ses["open_min"] else day


def is_delta(idx):
    return of(idx) is DELTA


def market(idx):
    """Lens Live's name of a script's market: NSE · MCX · DELTA"""
    return MKT[of(idx)["kind"]]


def at(mins, ses):
    """minutes after midnight → the minute of the session (Delta's day runs over midnight: 02:00 is its minute 510)"""
    v = int(mins) - ses["open_min"]
    return v % 1440 if ses["n"] == 1440 else v


def hhmm(m, ses=NSE):
    """minute of the session → "HH:MM" (0 = its opening minute)"""
    t = (ses["open_min"] + int(m)) % 1440 if ses["n"] == 1440 else ses["open_min"] + int(m)
    return f"{t // 60:02d}:{t % 60:02d}"
