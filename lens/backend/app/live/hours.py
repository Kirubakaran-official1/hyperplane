"""Lens Live — market hours (owner 2026-12-11: "based on NSE or MCX, Lens stops checking after the market hours and before the market hours").

  · NSE / BSE (indices, F&O, stocks): 09:15 – 15:30 IST, decisions from the 09:15 candle's close to the end of the session;
  · MCX: 09:00 – 23:55 IST; 23:30 while the US is on summer time (second Sunday of March – first Sunday of November). 2026-12-26: the close
    follows the date (close_min) — before, a quant ending at 23:45 decided its exit in the summer after the exchange had closed.
  · The feeds connect from 08:55 (the morning restart builds the day's list then) until the last session of the day ends (+ 5 minutes),
    Monday – Friday; outside that the sockets are closed and nothing is stepped. A weekday without a single tick (a holiday) does nothing:
    a deployment only steps on live prices of today."""
from datetime import date, datetime, timedelta

from .. import fyers as fy

OPEN = {"NSE": 9 * 60 + 15, "MCX": 9 * 60}
CLOSE = {"NSE": 15 * 60 + 30, "MCX": 23 * 60 + 55}
MCX_SUMMER = 23 * 60 + 30
FEEDS_FROM = 8 * 60 + 55
GRACE = 5


def now_ist():
    return datetime.now(fy.IST)


def _mins(n):
    return n.hour * 60 + n.minute


def us_summer(d):
    """is the US on summer time on day d? (the MCX evening session then ends at 23:30)"""
    m, v = date(d.year, 3, 1), date(d.year, 11, 1)
    return m + timedelta(days=(6 - m.weekday()) % 7 + 7) <= d < v + timedelta(days=(6 - v.weekday()) % 7)


def close_min(mkt, d=None):
    """the minute of the day (IST) market mkt closes on day d"""
    d = d or now_ist().date()
    return MCX_SUMMER if mkt == "MCX" and us_summer(d) else CLOSE[mkt]


def in_session(mkt, now=None):
    """is market mkt ("NSE" / "MCX") trading now?"""
    n = now or now_ist()
    return n.weekday() < 5 and OPEN[mkt] <= _mins(n) < close_min(mkt, n.date())


def left(mkt, now=None):
    """the seconds until market mkt closes (0 = not trading)"""
    n = now or now_ist()
    return close_min(mkt, n.date()) * 60 - _mins(n) * 60 - n.second if in_session(mkt, n) else 0


def feeds_on(markets=("NSE", "MCX"), now=None):
    """should the feeds be connected now (the markets the day's list holds)?"""
    n = now or now_ist()
    if n.weekday() >= 5:
        return False
    end = max(close_min(m, n.date()) for m in markets) + GRACE if markets else 0
    return FEEDS_FROM <= _mins(n) < end


def why_off(markets=("NSE", "MCX"), now=None):
    n = now or now_ist()
    if n.weekday() >= 5:
        return "Markets are closed for the weekend"
    if _mins(n) < FEEDS_FROM:
        return "Before the market opens — the feeds connect at 08:55"
    return "After the market closed — the feeds connect again at 08:55 on the next trading day"
