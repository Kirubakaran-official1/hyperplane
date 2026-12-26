"""Fyers' live data socket through Fyers' official SDK (fyers-apiv3; its protocol is binary and not published) — its own thread, its own
reconnects; never depends on Dhan. SymbolUpdate gives LTP, last trade time, exchange feed time and the day's volume (no OI on this socket)."""
import asyncio
import threading
import time

from ... import fyers as fy
from ...db import pool
from .. import hours

CHUNK = 100
QUIET_S = 45                    # prices came and then nothing for this long while a market trades → a new socket (2026-12-26: the SDK gives up
#                                 for good after 50 tries, and a line that broke without a word stayed "connected")


def creds():
    with pool.connection() as c:
        s = fy.settings(c)
    if s.get("mode") == "paused" or not fy.token_valid(s):
        return None
    return f"{s['app_id']}:{fy.unseal(s['token_enc'])}"


class FyersFeed:
    def __init__(self, hub):
        self.hub, self.sock, self.tok = hub, None, None
        self.at, self.n, self.t0 = 0.0, 0, 0.0                                  # the last price's time · the socket's number (an older one says nothing more)
        self.syms = [x["fyers"] for x in hub.inst if x.get("fyers")]

    def _msg(self, m, n):
        if not isinstance(m, dict) or n != self.n:
            return
        i = self.hub.by_fyers.get(m.get("symbol"))
        ltp = m.get("ltp")
        if i is None or ltp is None:
            return
        self.at = time.time()
        ltt = int(m.get("last_traded_time") or 0)
        ts = int(m.get("exch_feed_time") or ltt or time.time())
        cum = m.get("vol_traded_today")
        oi = m.get("oi")
        self.hub.put(0, i, ts, ltt, float(ltp), float(cum) if cum is not None else float("nan"), float(oi) if oi is not None else float("nan"))

    def _open(self):
        try:
            for k in range(0, len(self.syms), CHUNK):
                self.sock.subscribe(symbols=self.syms[k:k + CHUNK], data_type="SymbolUpdate")
            self.hub.feed["fyers"]["subscribed"] = len(self.syms)
            self.hub.state("fyers", "connected")
        except Exception as e:                                   # noqa: BLE001
            self.hub.state("fyers", "error", f"subscribe: {e}")

    def start(self, tok):
        from fyers_apiv3.FyersWebsocket import data_ws
        self.n += 1
        n, self.tok, self.at, self.t0 = self.n, tok, 0.0, time.time()
        say = lambda what: self.hub.state("fyers", "reconnecting", what) if n == self.n else None          # noqa: E731
        self.hub.state("fyers", "connecting")
        self.sock = data_ws.FyersDataSocket(access_token=tok, log_path="/tmp/", litemode=False, write_to_file=False, reconnect=True,
                                            on_connect=self._open, on_close=lambda m: say(f"closed: {m}"),
                                            on_error=lambda m: say(f"error: {m}"), on_message=lambda m: self._msg(m, n),
                                            reconnect_retry=50)
        threading.Thread(target=self.sock.connect, daemon=True).start()

    def stop(self):
        """the socket closed on a thread of its own (the SDK waits for its threads: never in the event loop, never waited for)"""
        s, self.sock = self.sock, None
        self.n += 1

        def close():
            try:
                s.close_connection()
            except Exception:                                    # noqa: BLE001
                pass
        if s is not None:
            threading.Thread(target=close, daemon=True).start()

    def quiet(self):
        since = time.time() - self.at > QUIET_S if self.at else time.time() - self.t0 > 300          # (no price at all yet, a holiday: every 5 min)
        return bool(self.sock) and since and any(hours.in_session(m) for m in self.hub.markets)


async def run(hub, stop):
    """start the SDK when Fyers is signed in; start again when the token changes (the morning sign-in)"""
    f = FyersFeed(hub)
    while not stop.is_set():
        if not hours.feeds_on(hub.markets):                      # outside the market hours: no socket at all
            if f.sock:
                f.stop()
                f.tok = None
            hub.state("fyers", "off", hours.why_off(hub.markets))
            await asyncio.sleep(30)
            continue
        try:
            tok = await asyncio.to_thread(creds)
        except Exception:                                        # noqa: BLE001 — the database away: the socket stays as it is
            await asyncio.sleep(5)
            continue
        if not tok:
            if f.sock:
                f.stop()
            hub.state("fyers", "off", "Fyers is not signed in, or Paused")
        elif tok != f.tok or not f.sock or f.quiet():
            if f.quiet():
                hub.state("fyers", "reconnecting", f"no prices for {QUIET_S} s — connecting again")
            f.stop()
            f.start(tok)
        await asyncio.sleep(10)
    f.stop()
