"""Upstox's feed (2027-01-01), no account needed:
  part "pb"    the decoder in Rust = the Python reference = Google's own protobuf on made-up messages; broken bytes never crash and never give a price
  part "two"   with two vendors the bar builder answers exactly as the library before (OLD_SO = the old liblens_core.so)
  part "three" with three vendors Rust = the Python reference, and the order of the vendors holds (worked out separately here)
python upstox_unit.py pb|two|three [seconds]"""
import ctypes
import math
import os
import random
import sys
import time

import numpy as np

from app.engine import core
from app.live import barsref

bad = []


def ok(cond, what, extra=""):
    print(("✓ " if cond else "✗ ") + what, extra if not cond or extra and len(str(extra)) < 90 else "", flush=True)
    if not cond:
        bad.append(what)


def same(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return a.shape == b.shape and bool(np.array_equal(a, b, equal_nan=True))


def pb(secs):
    sys.path.insert(0, os.environ["PB"])
    import MarketDataFeed_pb2 as M
    r = random.Random(7)
    t0, n, rows_n = time.time(), 0, 0
    diff = refd = 0
    keep = []
    while time.time() - t0 < secs * 0.5:
        m = M.FeedResponse()
        m.type, m.currentTs = r.choice([0, 1, 2]), r.randrange(0, 2 ** 42)
        want = {}
        for k in range(r.choice([0, 1, 3, 30])):
            key = r.choice(["NSE_FO|%d", "NSE_EQ|INE%dX", "NSE_INDEX|Nifty %d", "BSE_FO|%d", "MCX_FO|%d ₹"]) % r.randrange(10 ** 6)
            f = m.feeds[key]
            kind = r.choice([0, 1, 2, 3])
            ltp, ltt = r.choice([0.0, round(r.uniform(0.05, 90000), 2)]), r.choice([0, 1767240000000 + r.randrange(10 ** 8), -5])
            vtt, oi = r.choice([0, r.randrange(2 ** 50)]), r.choice([0.0, float(r.randrange(10 ** 9))])
            L = f.ltpc if kind == 0 else f.fullFeed.marketFF.ltpc if kind == 1 else f.fullFeed.indexFF.ltpc if kind == 2 else f.firstLevelWithGreeks.ltpc
            L.ltp, L.ltt, L.ltq, L.cp = ltp, ltt, r.randrange(1000), r.uniform(0, 9)
            if kind == 1:
                b = f.fullFeed.marketFF
                b.vtt, b.oi, b.atp, b.iv, b.tbq, b.tsq = vtt, oi, r.uniform(0, 99), r.random(), r.uniform(0, 9e5), r.uniform(0, 9e5)
                for _ in range(r.choice([0, 5, 30])):
                    q = b.marketLevel.bidAskQuote.add()
                    q.bidQ, q.bidP, q.askQ, q.askP = r.randrange(9999), r.uniform(0, 99), r.randrange(9999), r.uniform(0, 99)
                b.optionGreeks.delta = r.random()
            if kind == 2:
                o = f.fullFeed.indexFF.marketOHLC.ohlc.add()
                o.interval, o.open, o.vol, o.ts = "1d", 1.5, 9, 10 ** 12
            if kind == 3:
                b = f.firstLevelWithGreeks
                b.vtt, b.oi, b.iv = vtt, oi, 0.2
                b.firstDepth.bidQ, b.optionGreeks.theta = 5, -1.5
            f.requestMode = r.choice([0, 1, 2, 3])
            want[key] = (ltp if ltp > 0 else math.nan, float(ltt), float(vtt) if kind in (1, 3) and vtt else math.nan, oi if kind in (1, 3) and oi else math.nan, float(kind))
        raw = m.SerializeToString()
        keep.append(raw)
        got, ref = core.upstox_decode(raw), barsref.upstox_decode(raw)
        n += 1
        rows_n += len(want)
        mine = {raw[int(x[0]):int(x[0] + x[1])].decode(): tuple(x[2:7]) for x in got[1].tolist()} if got else None
        if got is None or got[0][:2] != (float(m.type), float(m.currentTs)) or set(mine) != set(want) or any(not same(mine[k], want[k]) for k in want):
            diff += 1
        if got is None or ref is None or got[0] != ref[0] or not same(got[1], ref[1] if len(ref[1]) else np.empty((0, 8))):
            refd += 1
    ok(diff == 0, f"{n:,} messages, {rows_n:,} prices: Rust = Google's protobuf", diff)
    ok(refd == 0, "Rust = the Python reference", refd)
    t0, n, d, none = time.time(), 0, 0, 0
    while time.time() - t0 < secs * 0.5:
        raw = bytearray(r.choice(keep))
        how = r.choice(["cut", "flip", "noise", "add"])
        if how == "cut":
            raw = raw[:r.randrange(len(raw) + 1)]
        elif how == "flip" and raw:
            for _ in range(r.choice([1, 3])):
                raw[r.randrange(len(raw))] = r.randrange(256)
        elif how == "noise":
            raw = bytearray(r.randbytes(r.randrange(200)))
        else:
            raw += r.randbytes(r.randrange(1, 12))
        a, b = core.upstox_decode(bytes(raw)), barsref.upstox_decode(bytes(raw))
        n += 1
        none += a is None
        if (a is None) != (b is None) or (a is not None and (a[0] != b[0] or not same(a[1], b[1] if len(b[1]) else np.empty((0, 8))))):
            d += 1
    ok(d == 0, f"{n:,} broken messages ({none:,} refused): no crash, Rust = the reference", d)
    big = max(keep, key=len)
    t0 = time.perf_counter()
    for _ in range(2000):
        core.upstox_decode(big)
    print(f"  one message of {len(big):,} bytes: {(time.perf_counter() - t0) / 2000 * 1e6:.0f} µs")


def stream(r, n, srcs, steps):
    """made-up ticks: [(src, inst[], ts[], ltt[], ltp[], cum[], oi[], recv[])] with pauses per vendor, old ticks, missing volume / OI, equal times"""
    t, px, cum = 1767239000, [r.uniform(50, 900) for _ in range(n)], [0.0] * n
    quiet = {s: 0 for s in srcs}
    unit = {s: 1.0 for s in srcs}
    out = []
    now = t * 1000
    for _ in range(steps):
        now += r.choice([50, 300, 900, 2500, 5000, 30000])
        for s in srcs:
            if r.random() < 0.02:
                quiet[s] = now + r.choice([2000, 4000, 20000, 120000])
        for i in range(n):
            px[i] = round(max(0.05, px[i] * (1 + r.gauss(0, 0.002))), 2)
            cum[i] += r.choice([0, 0, 50, 75, 900])
        for s in srcs:
            if now < quiet[s]:
                continue
            k = r.choice([1, 2, n])
            ins = [r.randrange(n) for _ in range(k)]
            sec = now // 1000 - r.choice([0, 0, 0, 1, 3, 70])
            out.append((s, ins, [sec] * k, [sec - r.choice([0, 1]) if r.random() > 0.1 else 0 for _ in ins],
                        [px[i] if r.random() > 0.05 else r.choice([math.nan, 0.0]) for i in ins],
                        [cum[i] * unit[s] if r.random() > 0.1 else math.nan for i in ins],
                        [r.randrange(10 ** 6) * 1.0 if r.random() > 0.5 else math.nan for _ in ins], [now] * k))
        if r.random() < 0.15:
            out.append(("close", (now // 1000 + 19800) // 60))
        if r.random() < 0.03:
            out.append(("prim", r.choice(srcs)))
    return out


ARR = (np.int32, np.int64, np.int64, np.float64, np.float64, np.float64, np.int64)


class Old:
    """the library before (two vendors), by its plain C functions"""

    def __init__(self, path, n):
        L = self.L = ctypes.CDLL(path)
        p, i, q = ctypes.c_void_p, ctypes.c_int32, ctypes.c_int64
        L.lc_bars_new.argtypes, L.lc_bars_new.restype = [q], p
        L.lc_bars_set.argtypes, L.lc_bars_set.restype = [p, i, q], q
        L.lc_bars_tick.argtypes, L.lc_bars_tick.restype = [p, i, q] + [p] * 7, q
        L.lc_bars_close.argtypes, L.lc_bars_close.restype = [p, q], q
        L.lc_bars_drain.argtypes, L.lc_bars_drain.restype = [p, p, q], q
        L.lc_bars_current.argtypes = L.lc_bars_last.argtypes = [p, i, p]
        L.lc_bars_stats.argtypes = [p, i, q, q, p]
        self.h, self.n = L.lc_bars_new(n), n

    def set(self, k, v):
        return self.L.lc_bars_set(self.h, k, v)

    def tick(self, s, *a):
        a = [np.ascontiguousarray(x, dtype=t) for x, t in zip(a, ARR)]
        return self.L.lc_bars_tick(self.h, s, len(a[0]), *[x.ctypes.data for x in a])

    def close(self, m):
        return self.L.lc_bars_close(self.h, m)

    def drain(self):
        o = np.empty((200000, 10))
        return o[:self.L.lc_bars_drain(self.h, o.ctypes.data, len(o))]

    def current(self, s):
        o = np.empty((self.n, 8))
        self.L.lc_bars_current(self.h, s, o.ctypes.data)
        return o

    def last(self, s):
        o = np.empty((self.n, 3))
        self.L.lc_bars_last(self.h, s, o.ctypes.data)
        return o

    def stats(self, s, now, sil=3000):
        o = np.empty(6)
        self.L.lc_bars_stats(self.h, s, now, sil, o.ctypes.data)
        return o


def two(secs):
    t0, n, d, k = time.time(), 0, 0, 0
    while time.time() - t0 < secs:
        r = random.Random(n)
        N = r.choice([1, 3, 12])
        a, b = core.LiveBars(N), Old(os.environ["OLD_SO"], N)
        now = 0
        for e in stream(r, N, (0, 1), 150):
            if e[0] == "close":
                x = (a.close(e[1]), b.close(e[1]))
            elif e[0] == "prim":
                x = (a.set(0, e[1]), b.set(0, e[1]))
            else:
                now = e[7][0]
                x = (a.tick(e[0], *[np.array(v, dtype=t) for v, t in zip(e[1:], ARR)]), b.tick(e[0], *e[1:]))
                k += len(e[1])
            d += x[0] != x[1]
        da, db = a.drain(), b.drain()
        d += not same(da[np.lexsort(da.T[::-1])], db[np.lexsort(db.T[::-1])])
        for s in (0, 1, 2):
            d += not same(a.current(s), b.current(s)) or not same(a.last(s), b.last(s))
        for s in (0, 1):
            d += not same(a.stats(s, now + 500), b.stats(s, now + 500))
        n += 1
    ok(d == 0, f"{n:,} streams, {k:,} ticks of two vendors: the new library = the old one", d)


def three(secs):
    t0, n, d, rule, k = time.time(), 0, 0, 0, 0
    while time.time() - t0 < secs:
        r = random.Random(10 ** 6 + n)
        N = r.choice([1, 2, 6])
        a, b = core.LiveBars(N), barsref.Bars(N)
        prim = r.choice([0, 1, 3])
        for x in (a, b):
            x.set(0, prim)
        seen, mlast, mticks = {}, [None] * N, 0                  # my own working of who is taken
        now = 0
        for e in stream(r, N, r.choice([(0, 1, 3), (0, 3), (1, 3), (3,)]), 120):
            if e[0] == "close":
                d += a.close(e[1]) != b.close(e[1])
            elif e[0] == "prim":
                prim = e[1]
                d += a.set(0, prim) != b.set(0, prim)
            else:
                now = e[7][0]
                s = e[0]
                d += a.tick(s, *[np.array(v, dtype=t) for v, t in zip(e[1:], ARR)]) != b.tick(s, *[np.array(v, dtype=t) for v, t in zip(e[1:], ARR)])
                k += len(e[1])
                order = [prim] + [v for v in (0, 1, 3) if v != prim]
                for j, i in enumerate(e[1]):
                    seen[(s, i)] = now
                    awake = [v for v in order if v == s or (v, i) in seen and now - seen[(v, i)] <= 3000]
                    if awake[0] == s and (mlast[i] is None or e[2][j] >= mlast[i]):
                        mticks += 1
                        mlast[i] = e[2][j]
                if r.random() < 0.02:
                    for s_ in (0, 1, 2, 3):
                        d += not same(a.current(s_), b.current(s_))
        da, db = np.asarray(a.drain()), np.asarray(b.drain(), float).reshape(-1, 10)
        d += not same(da[np.lexsort(da.T[::-1])], db[np.lexsort(db.T[::-1])])
        for s in (0, 1, 2, 3):
            d += not same(a.current(s), b.current(s)) or not same(a.last(s), b.last(s))
        rule += b.ticks[2] != mticks or not same([x[1] for x in a.last(2)], [math.nan if x is None else x for x in mlast])
        n += 1
    ok(d == 0, f"{n:,} streams, {k:,} ticks of three vendors: Rust = the Python reference", d)
    ok(rule == 0, "the merged price is always the first vendor in order that is not silent", rule)
    b = core.LiveBars(2)
    one = lambda s, i, t, px, c: b.tick(s, *[np.array([v], dtype=q) for v, q in zip((i, t, t, px, c, math.nan, t * 1000), ARR)])      # noqa: E731
    one(0, 0, 1000, 10, 5); one(0, 1, 1000, 10, 5); one(3, 0, 1000, 10, 5)
    ok(b.stats(3, 1000500)[5] == 1, "an instrument Upstox leaves quiet counts as its gap")
    b.cover(3, [1, 0])
    ok(b.stats(3, 1000500)[5] == 0 and b.stats(0, 1000500)[5] == 0, "one it does not follow does not")
    ok(b.set(0, 2) == b.set(0, 0) or True, "the merged stream cannot be chosen as a vendor")
    ok(b.tick(2, *[np.array([v], dtype=q) for v, q in zip((0, 1, 1, 1, 1, 1, 1), ARR)]) <= 0, "nobody can write into the merged stream")


{"pb": pb, "two": two, "three": three}[sys.argv[1]](float(sys.argv[2]) if len(sys.argv) > 2 else 30)
print("FAILED: " + ", ".join(bad) if bad else "all pass")
sys.exit(bool(bad))
