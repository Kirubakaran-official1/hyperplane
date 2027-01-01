"""Delta Exchange's public prices (2027-01-01) — one socket, no sign-in (docs: wss://public-socket.india.delta.exchange).

  · a perpetual: every trade (price, size, its own time); the volume = the contracts traded since the socket opened, counted here (the bar builder
    takes differences)
  · the spot index (spot_price, about twice a second) = the quant's price line
  · today's daily options of BTC / ETH: every trade; in a minute without one, Delta's mark price (every 2 s) — the stored days' own rule
    (delta.option_day): never a price that is hours old
Only the scripts a running quant reads are followed (asked every 20 s), so nothing is streamed while no Delta quant runs. A gap (the network away)
is filled from Delta's own minute candles as soon as the minute has ended."""
import asyncio
import json
import os
import time

from ...db import pool

URL = os.environ.get("DELTA_WS_PUBLIC", "wss://public-socket.india.delta.exchange")
QUIET_S = 40                    # Delta sends a heartbeat every 5 – 30 s: silent this long = the line is dead
NAN = float("nan")


def wanted():
    """the scripts the running Delta quants read or trade"""
    from .. import paper
    with pool.connection() as c:
        rows = c.execute("SELECT strategy FROM live_deployments WHERE status IN ('running', 'paused', 'stopping') AND " + paper.MINE).fetchall()
    out = set()
    for r in rows:
        s = r["strategy"]
        out |= {s.get("index")} | {i.get("script") for i in s.get("indicators") or []}
        for cs in s.get("cases") or []:
            out |= {x.get("script") for x in cs.get("legs") or []}
            out |= {(x.get("leg") or {}).get("script") for a in cs.get("adjustments") or [] for x in a.get("actions") or [] if isinstance(x.get("leg"), dict)}
    return {x for x in out if x}


class Line:
    """the messages of one socket → the hub"""

    def __init__(self, hub):
        self.hub = hub
        self.trade, self.spot, self.mark = {}, {}, {}
        for x in hub.inst:
            if x["kind"] == "INDEX":
                (self.spot if x["symbol"].startswith(".") else self.trade).setdefault(x["symbol"], []).append(x["i"])
            else:
                self.trade.setdefault(x["symbol"], []).append(x["i"])
                if x["kind"] == "OPT":
                    self.mark["MARK:" + x["symbol"]] = x["i"]
        self.sum, self.at = {}, {}                               # contracts traded since the start · the minute of an option's last trade
        self.index = {x["i"] for x in hub.inst if x["kind"] == "INDEX"}

    def channels(self, want):
        """the subscription for these scripts → (Delta's list, the instruments it covers)"""
        xs = [x for x in self.hub.inst if x["under"] in want]
        chains = sorted({x["symbol"].split("-")[1] + "-" + x["symbol"].split("-")[3] for x in xs if x["kind"] == "OPT"})
        tr = sorted({x["symbol"] for x in xs if x["kind"] != "OPT" and not x["symbol"].startswith(".")}) + chains
        sp = sorted({x["symbol"] for x in xs if x["symbol"].startswith(".")})
        out = [{"name": "trades", "symbols": tr}] if tr else []
        if sp:
            out.append({"name": "spot_price", "symbols": sp})
        if chains:
            out.append({"name": "mark_price", "symbols": chains})
        return out, [x["i"] for x in xs]

    def take(self, m):
        """one message → was it a price?"""
        k, sy = m.get("type"), m.get("sy")
        if k == "trades":
            at, px, n = m["t"] / 1e6, float(m["p"]), float(m.get("s") or 0)
            for i in self.trade.get(sy, ()):
                if i in self.index:                              # (a script without an index of its own)
                    self.hub.put(0, i, int(at), int(at), px, NAN, NAN)
                    continue
                if i not in self.sum:
                    self.sum[i] = 0.0                            # the count starts before this first trade
                    self.hub.put(0, i, int(at), 0, NAN, 0.0, NAN)
                self.sum[i] += n
                self.at[i] = int(at) // 60
                self.hub.put(0, i, int(at), int(at), px, self.sum[i], NAN)
            return True
        if k == "spot_price":
            at = int((m.get("ts") or time.time() * 1e6) / 1e6)
            for i in self.spot.get(sy, ()):
                self.hub.put(0, i, at, at, float(m["p"]), NAN, NAN)
            return True
        if k == "mark_price":
            i = self.mark.get(sy)
            at = int((m.get("ts") or time.time() * 1e6) / 1e6)
            if i is not None and self.at.get(i) != at // 60:
                self.hub.put(0, i, at, 0, float(m["p"]), NAN, NAN)
            return i is not None
        return False


async def fill_gap(hub, insts):
    """after a break: the minutes missed → Delta's own candles (the perpetuals and indices followed), once the running minute has ended"""
    from .. import catchup
    await asyncio.sleep(62 - time.time() % 60)
    await asyncio.to_thread(catchup.fill, hub, None, insts, True)


async def run(hub, stop):
    import websockets
    from ..later import spawn
    state = lambda s, e="": hub.state("delta", s, e)             # noqa: E731
    line, backoff, lost = Line(hub), 1, None
    while not stop.is_set():
        opened = 0.0
        try:
            want = await asyncio.to_thread(wanted)
            if not want:
                state("off", "no Delta Exchange quant is running")
                lost = None
                await asyncio.sleep(5)
                continue
            state("connecting" if lost is None else "reconnecting")
            async with websockets.connect(URL, max_size=2 ** 24, open_timeout=15, close_timeout=3, ping_interval=20, ping_timeout=20) as ws:
                async def follow(w):
                    ch, insts = line.channels(w)
                    await ws.send(json.dumps({"type": "subscribe", "payload": {"channels": ch}}))
                    hub.follow("delta", insts)
                    return insts
                await ws.send(json.dumps({"type": "enable_heartbeat"}))
                insts = await follow(want)
                opened = heard = time.time()
                state("connected")
                keep = [i for i in insts if hub.inst[i]["kind"] != "OPT"]
                if lost is not None and opened - lost > 1:
                    spawn(fill_gap(hub, keep))
                lost, again, task = opened, opened + 20, None
                while not stop.is_set():
                    try:
                        m = await asyncio.wait_for(ws.recv(), 5)
                        heard = lost = time.time()
                        m = json.loads(m)
                        if not line.take(m) and m.get("type") == "subscriptions":
                            bad = [f"{x.get('name')}: {x['error']}" for x in m.get("channels") or [] if x.get("error")]
                            if bad:
                                print(f"Delta prices refused: {'; '.join(bad)}"[:300], flush=True)
                    except asyncio.TimeoutError:
                        if time.time() - heard > QUIET_S:
                            raise ConnectionError(f"nothing heard for {QUIET_S} s — connecting again") from None
                    except (KeyError, TypeError, ValueError) as e:      # one broken message never ends the line
                        print(f"Delta prices: a message could not be read ({type(e).__name__})", flush=True)
                    if time.time() - opened > 60:
                        backoff = 1
                    if task is None and time.time() > again:     # (asked beside the prices: a slow database never holds them up)
                        task = asyncio.create_task(asyncio.to_thread(wanted))
                    elif task is not None and task.done():
                        again = time.time() + 20
                        w, task = (task.result() if task.exception() is None else want), None
                        if not w:
                            break                                # the last quant ended
                        if w - want:
                            want |= w
                            await follow(want)
        except Exception as e:                                   # noqa: BLE001 — network: try again
            lost = lost or time.time()
            state("reconnecting", f"{type(e).__name__}: {e}")
            await asyncio.sleep(backoff)
            backoff = min(30, backoff * 2)                       # (at most 150 connections in 5 minutes an address)
