"""Lens Live — market hours (owner 2026-12-11: "based on NSE or MCX, Lens stops checking after the market hours and before the market hours").

  · NSE / BSE (indices, F&O, stocks): 09:15 – 15:30 IST, decisions from the 09:15 candle's close to the end of the session;
  · MCX: 09:00 – 23:55 IST (23:30 in the US summer: the minutes after the close simply have no ticks).
  · The feeds connect from 08:55 (the morning restart builds the day's list then) until the last session of the day ends (+ 5 minutes),
    Monday – Friday; outside that the sockets are closed and nothing is stepped. A weekday without a single tick (a holiday) does nothing:
    a deployment only steps on live prices of today."""
from datetime import datetime

from .. import fyers as fy

OPEN = {"NSE": 9 * 60 + 15, "MCX": 9 * 60}
CLOSE = {"NSE": 15 * 60 + 30, "MCX": 23 * 60 + 55}
FEEDS_FROM = 8 * 60 + 55
GRACE = 5


def now_ist():
    return datetime.now(fy.IST)


def _mins(n):
    return n.hour * 60 + n.minute


def in_session(mkt, now=None):
    """is market mkt ("NSE" / "MCX") trading now?"""
    n = now or now_ist()
    return n.weekday() < 5 and OPEN[mkt] <= _mins(n) < CLOSE[mkt]


def feeds_on(markets=("NSE", "MCX"), now=None):
    """should the feeds be connected now (the markets the day's list holds)?"""
    n = now or now_ist()
    if n.weekday() >= 5:
        return False
    end = max(CLOSE[m] for m in markets) + GRACE if markets else 0
    return FEEDS_FROM <= _mins(n) < end


def why_off(markets=("NSE", "MCX"), now=None):
    n = now or now_ist()
    if n.weekday() >= 5:
        return "Markets are closed for the weekend"
    if _mins(n) < FEEDS_FROM:
        return "Before the market opens — the feeds connect at 08:55"
    return "After the market closed — the feeds connect again at 08:55 on the next trading day"
