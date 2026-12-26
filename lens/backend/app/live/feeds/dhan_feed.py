"""Dhan's live market feed (Full mode: LTP, last trade time, volume, OI) — its own socket, its own reconnects; never depends on Fyers.
Packets are decoded in Rust (core.dhan_decode). Dhan sends a ping every 10 s (the library answers); a code-50 packet says why it disconnected
(805 too many connections, 806 not subscribed, 807 – 810 the token / client id): those wait 5 minutes for a new token instead of hammering."""
import asyncio
import json
import time

import websockets

from ... import dhan as dh
from ...db import pool
from ...engine import core
from .. import hours
from ..universe import SEG_NUM

URL = "wss://api-feed.dhan.co"
SEG_NAME = {v: k for k, v in SEG_NUM.items()}
FATAL = {806: "Data APIs not subscribed", 807: "access token expired", 808: "authentication failed", 809: "access token invalid",
         810: "client id invalid", 805: "too many connections"}


def creds():
    with pool.connection() as c:
        r = dh.row(c)
    if r.get("mode") == "paused" or not r["client_id"] or "access_token" not in r["sealed"]:
        return None
    return r["client_id"], dh.unseal("access_token", r["sealed"]["access_token"])


class Disconnected(Exception):
    pass


QUIET_S = 45                    # prices came and then nothing for this long while a market trades → a new connection (2026-12-26: a line that
#                                 broke without a word stayed "connected" for the rest of the day)


def _ts(ltt):
    """Dhan's last-trade time → epoch seconds (it may come as IST clock seconds: then it is 5½ h ahead of the real epoch)"""
    if ltt > time.time() + 3600:
        return ltt - 19800
    return ltt


async def run(hub, stop):
    subs = [x for x in hub.inst if x.get("dhan_id")]
    backoff = 2
    while not stop.is_set():
        if not hours.feeds_on(hub.markets):                      # outside the market hours: no socket at all
            hub.state("dhan", "off", hours.why_off(hub.markets))
            await asyncio.sleep(30)
            continue
        try:
            cr = await asyncio.to_thread(creds)
        except Exception as e:                                   # noqa: BLE001 — the database away: asked again
            hub.state("dhan", "reconnecting", f"its settings could not be read ({type(e).__name__})")
            await asyncio.sleep(5)
            continue
        if not cr:
            hub.state("dhan", "off", "Dhan is not set up, or Paused")
            await asyncio.sleep(30)
            continue
        cid, tok = cr
        try:
            hub.state("dhan", "connecting")
            async with websockets.connect(f"{URL}?version=2&token={tok}&clientId={cid}&authType=2", max_size=2 ** 23, ping_interval=None,
                                          open_timeout=20, close_timeout=5) as ws:
                for k in range(0, len(subs), 100):
                    part = subs[k:k + 100]
                    await ws.send(json.dumps({"RequestCode": 21, "InstrumentCount": len(part),
                                              "InstrumentList": [{"ExchangeSegment": x["dhan_seg"], "SecurityId": str(x["dhan_id"])} for x in part]}))
                hub.feed["dhan"]["subscribed"] = len(subs)
                hub.state("dhan", "connected")
                backoff = 2
                last_ts, got = {}, 0.0
                while not stop.is_set():
                    try:
                        msg = await asyncio.wait_for(ws.recv(), 10)
                    except asyncio.TimeoutError:
                        msg = None
                    if msg is not None:
                        got = time.time()
                    elif got and time.time() - got > QUIET_S and any(hours.in_session(m) for m in hub.markets):
                        raise ConnectionError(f"no prices for {QUIET_S} s — connecting again")
                    if not hours.feeds_on(hub.markets):          # the day's last session ended: close the socket
                        hub.state("dhan", "off", hours.why_off(hub.markets))
                        break
                    if not isinstance(msg, (bytes, bytearray)):
                        continue
                    for r in core.dhan_decode(msg):
                        code = int(r[0])
                        if code == 50:
                            raise Disconnected(int(r[7]))
                        i = hub.by_dhan.get((SEG_NAME.get(int(r[1]), "?"), str(int(r[2]))))
                        if i is None:
                            continue
                        if code in (1, 2, 4, 8):
                            ts = _ts(int(r[4])) if r[4] == r[4] and r[4] > 0 else int(time.time())
                            last_ts[i] = ts
                            hub.put(1, i, ts, ts if r[4] == r[4] and r[4] > 0 else 0, round(float(r[3]), 2), r[5], r[6])   # Dhan sends float32: back to paise
                        elif code == 5:                          # OI alone
                            hub.put(1, i, last_ts.get(i, int(time.time())), 0, float("nan"), float("nan"), r[6])
        except Disconnected as e:
            code = e.args[0]
            why = FATAL.get(code, f"code {code}")
            hub.state("dhan", "error" if code in FATAL else "reconnecting", f"Dhan closed the feed: {why}")
            await asyncio.sleep(300 if code in FATAL else backoff)
            continue
        except Exception as e:                                   # noqa: BLE001 — network: try again
            hub.state("dhan", "reconnecting", f"{type(e).__name__}: {e}")
        await asyncio.sleep(backoff)
        backoff = min(60, backoff * 2)
