"""Upstox's live market feed V3 (2027-01-01) — its own socket, its own reconnects; never depends on Fyers or Dhan. Messages are protobuf,
decoded in Rust (core.upstox_decode).

  · Opening: GET /v3/feed/market-data-feed/authorize gives a one-time wss address. Requests are JSON in BINARY frames (a text frame is ignored).
  · Limits of a free account on one connection: Full 2,000 alone, or Full 1,500 + Option Greeks 2,000. Both carry price, last trade, volume and
    OI. The day's list (~4,150) is larger: `choose` follows what matters first, the far strikes of stock options are left to the other vendors,
    and the hub knows which instruments are not followed (never counted as gaps).
  · Should Upstox close the line right after the subscription (twice), the next smaller plan of LADDER is used until the next morning.
  · The first message repeats the last trade of an earlier day for what has not traded today: such rows are left out."""
import asyncio
import json
import time
from datetime import datetime

import websockets

from ... import fyers as fy
from ... import upstox as up
from ... import vendors
from ...db import pool
from ...engine import core
from .. import hours
from . import signin

NAME, SRC = "upstox", 3
LADDER = ((1500, 2000), (2000, 0), (1000, 0), (100, 0))          # (Full, Option Greeks)
CHUNK = 500
QUIET_S = 45
EARLY_S = 30                                                     # closed this soon after the subscription = the subscription was refused
FIRST = {"INDEX": 0, "FUT": 1, "MCX": 1, "OPT": 2, "MOPT": 3, "STOCK": 4, "SFUT": 5, "SOPT": 6}


def creds(skip=()):
    """(("year" | "day", token), None) or (None, why not)"""
    with pool.connection() as c:
        r = up.row(c)
    why = vendors.off_why(NAME, r)
    if why:
        return None, why
    t = up.token({**r, "bad": {**(r["bad"] or {}), **{k: "refused for the feed" for k in skip}}}) or up.token(r)
    return (t, None) if t else (None, "Upstox is not signed in")


def wanted():
    """the scripts the running quants trade or read: their stock options are followed first"""
    import re
    with pool.connection() as c:
        rows = c.execute("SELECT strategy FROM live_deployments WHERE status IN ('running', 'paused', 'stopping')").fetchall()
    out = set()
    for r in rows:
        st = r["strategy"] or {}
        out |= {st.get("index")} | set(re.findall(r'"script": "([A-Z0-9&-]+)"', json.dumps(st)))
    return out - {None}


def choose(inst, full, greeks, want=()):
    """→ {instrument: "full" | "option_greeks"}: what matters first (indices, futures, MCX, index options, stocks), then stock options — the running
    quants' stocks first, the strikes nearest the money before the far ones"""
    have = [x for x in inst if x.get("upstox")]
    chain = {}
    for x in have:
        if x["kind"] == "SOPT":
            chain.setdefault((x["under"], x["expiry"]), set()).add(x["strike"])
    far = {}
    for k, s in chain.items():
        s = sorted(s)
        far.update({(k, v): abs(j - (len(s) - 1) / 2) for j, v in enumerate(s)})
    rank = lambda x: (x["under"] not in want, FIRST.get(x["kind"], 9), far.get(((x["under"], x["expiry"]), x["strike"]), 0), x["i"]) \
        if x["kind"] == "SOPT" else (False, FIRST.get(x["kind"], 9), 0, x["i"])       # noqa: E731
    # a future, a stock and an index can only be had as Full: their places are kept, the options take what is left of it, then the Greeks' places
    out, kept = {}, min(full, sum(x["cp"] is None for x in have))
    left = {"kept": kept, "full": full - kept, "option_greeks": greeks}
    for x in sorted(have, key=rank):
        for m in ("kept",) if x["cp"] is None else ("option_greeks", "full") if x["kind"] == "SOPT" else ("full", "option_greeks"):
            if left[m] > 0:
                out[x["i"]] = "full" if m == "kept" else m
                left[m] -= 1
                break
    return out


def day_start():
    n = datetime.now(fy.IST)
    return int(n.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


class Line:
    """one connection: what it follows, and its messages → the hub"""

    def __init__(self, hub, ws, by, day0):
        self.hub, self.ws, self.by, self.day0 = hub, ws, by, day0
        self.on, self.n = {}, 0

    async def _ask(self, method, mode, keys):
        for k in range(0, len(keys), CHUNK):
            self.n += 1
            await self.ws.send(json.dumps({"guid": f"lens{self.n}", "method": method, "data": {"mode": mode, "instrumentKeys": keys[k:k + CHUNK]}}).encode())

    async def follow(self, want):
        """from what is followed now to `want` ({instrument: mode}): what goes first, so the limit is never passed"""
        key = lambda i: self.hub.inst[i]["upstox"]               # noqa: E731
        for m in ("full", "option_greeks"):
            await self._ask("unsub", m, [key(i) for i, x in self.on.items() if x == m and want.get(i) != m])
        for m in ("full", "option_greeks"):
            await self._ask("sub", m, [key(i) for i, x in want.items() if x == m and self.on.get(i) != m])
        self.on = dict(want)
        self.hub.follow(NAME, self.on)

    def take(self, msg):
        """one message → how many prices it gave"""
        got = core.upstox_decode(msg)
        if got is None:
            return 0
        n = 0
        for a, ln, ltp, ltt, vtt, oi, kind, _ in got[1].tolist():
            i = self.by.get(msg[int(a):int(a + ln)])
            if i is None or kind < 0:
                continue
            t = int(ltt) // 1000
            if t < self.day0 or t > time.time() + 60:            # an earlier day's last trade · a clock that cannot be
                continue
            self.hub.put(SRC, i, t, t, ltp if ltp != ltp else round(ltp, 4), vtt, oi)
            n += 1
        return n


async def run(hub, stop):
    by = {x["upstox"].encode(): x["i"] for x in hub.inst if x.get("upstox")}
    state = lambda s, why="": hub.state(NAME, s, why)            # noqa: E731
    backoff, level, early, skip = 2, 0, 0, {}
    while not stop.is_set():
        if not hours.feeds_on(hub.markets):                      # outside the market hours: no socket at all
            state("off", hours.why_off(hub.markets))
            await asyncio.sleep(30)
            continue
        skip = {k: t for k, t in skip.items() if t > time.time()}
        ask = lambda s=tuple(skip): creds(s)                     # noqa: E731
        try:
            cr = await asyncio.to_thread(ask)
        except Exception as e:                                   # noqa: BLE001 — the database away: asked again
            state("reconnecting", f"its settings could not be read ({type(e).__name__})")
            await asyncio.sleep(5)
            continue
        if cr[0] is None:
            state("off", cr[1])
            await signin.wait(ask, cr, 30, stop)
            continue
        which, tok = cr[0]
        watch, opened, quit_ = None, 0.0, False
        try:
            state("connecting")
            st, j = await asyncio.to_thread(up._call, "/v3/feed/market-data-feed/authorize", tok)
            d = j.get("data") if isinstance(j.get("data"), dict) else {}
            url = d.get("authorized_redirect_uri") or d.get("authorizedRedirectUri")
            if st == 401:                                        # ended or withdrawn: not asked with it again until it is replaced
                def bad(w=which, t=tok, why=up.why(j)):
                    with pool.connection() as c:
                        if up.token(up.row(c)) == (w, t):        # (a token pasted in this very moment is not the refused one)
                            up.mark_bad(c, w, f"Upstox refused it: {why}")
                await asyncio.to_thread(bad)
                state("error", f"Upstox refused the sign-in: {up.why(j)}")
                await asyncio.sleep(2)
                continue
            if st in (403, 429):
                state("error", f"Upstox refused the live feed: {up.why(j)}")
                if st == 403:
                    skip[which] = time.time() + 600              # (the other token, if there is one, is tried next)
                other = await asyncio.to_thread(creds, tuple(skip))
                await signin.wait(ask, cr, 65 if st == 429 else 300 if other[0] in (None, cr[0]) else 5, stop)
                continue
            if st != 200 or not url:
                raise ConnectionError(up.why(j) if st != 200 else "no address for the feed")
            want = await asyncio.to_thread(wanted)
            async with websockets.connect(url, max_size=2 ** 25, ping_interval=None, open_timeout=20, close_timeout=5) as ws:
                line = Line(hub, ws, by, day_start())
                await line.follow(choose(hub.inst, *LADDER[level], want))
                opened = time.time()
                state("connected")
                watch = signin.Watch(ask, cr)
                got, again = 0.0, time.time() + 60
                while not stop.is_set():
                    try:
                        msg = await asyncio.wait_for(ws.recv(), 5)
                    except asyncio.TimeoutError:
                        msg = None
                    now = time.time()
                    if isinstance(msg, (bytes, bytearray)) and line.take(bytes(msg)):
                        got = now
                    elif got and now - got > QUIET_S and any(hours.in_session(m) for m in hub.markets):
                        raise ConnectionError(f"no prices for {QUIET_S} s — connecting again")
                    if early and now - opened > EARLY_S:
                        early, backoff = 0, 2
                    if watch.now != cr:                          # switched off, signed out, or another token
                        if watch.now[0] is None:
                            state("off", watch.now[1])
                        quit_ = True
                        break
                    if not hours.feeds_on(hub.markets):          # the day's last session ended
                        state("off", hours.why_off(hub.markets))
                        quit_ = True
                        break
                    if now > again:                              # each minute: a quant started since → its stock's options
                        again = now + 60
                        w = await asyncio.to_thread(wanted)
                        if w != want:
                            want = w
                            await line.follow(choose(hub.inst, *LADDER[level], want))
        except Exception as e:                                   # noqa: BLE001 — network: try again
            if opened and time.time() - opened < EARLY_S and isinstance(e, websockets.ConnectionClosed):
                early += 1
                if early >= 2 and level < len(LADDER) - 1:
                    level, early = level + 1, 0
                    print(f"Upstox closed the line after the subscription twice — following fewer instruments (step {level + 1})", flush=True)
            elif opened and time.time() - opened >= EARLY_S:
                early, backoff = 0, 2
            state("reconnecting", f"{type(e).__name__}: {e}")
        finally:
            if watch:
                watch.stop()
        if quit_:
            continue
        await asyncio.sleep(backoff)
        backoff = min(60, backoff * 2)
