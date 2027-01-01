"""The Python reference of core/src/live.rs (the bar builder, Dhan's decoder, the primary / backup merged stream and the stop watcher) —
used only by the tests, as the backtest core's own references are (the Rust must give the same numbers, bit for bit)."""
import math
import struct

import numpy as np

from ..engine.sim import on_tick

NAN = float("nan")
KNOWN = {2: 16, 4: 50, 5: 12, 6: 16, 8: 162, 50: 10}


def dhan_decode(b):
    out, p = [], 0
    while p + 8 <= len(b):
        code = b[p]
        mlen = max(0, struct.unpack_from("<h", b, p + 1)[0])
        size = KNOWN.get(code, mlen)
        if size < 8 or p + size > len(b):
            break
        seg, sid = float(b[p + 3]), float(struct.unpack_from("<i", b, p + 4)[0])
        f32 = lambda q: float(struct.unpack_from("<f", b, p + q)[0])
        i32 = lambda q: float(struct.unpack_from("<i", b, p + q)[0])
        i16 = lambda q: float(struct.unpack_from("<h", b, p + q)[0])
        if code == 2:
            v = (f32(8), i32(12), NAN, NAN, NAN)
        elif code == 4:
            v = (f32(8), i32(14), i32(22), NAN, NAN)
        elif code == 5:
            v = (NAN, NAN, NAN, i32(8), NAN)
        elif code == 6:
            v = (NAN, NAN, NAN, i32(12), f32(8))
        elif code == 8:
            v = (f32(8), i32(14), i32(22), i32(34), NAN)
        elif code == 50:
            v = (NAN, NAN, NAN, NAN, i16(8))
        elif code == 1 and size >= 16:
            v = (f32(8), i32(12), NAN, NAN, NAN)
        else:
            v = (NAN,) * 5
        out.append((float(code), seg, sid) + v)
        p += size
    return out


def _pb(b):
    """one protobuf message → [(number, wire type, value, where it starts)]; ValueError when broken"""
    out, p = [], 0

    def varint():
        nonlocal p
        v = sh = 0
        while True:
            if p >= len(b) or sh >= 64:
                raise ValueError("varint")
            c = b[p]
            p += 1
            v |= (c & 0x7f) << sh
            if not c & 0x80:
                return v & (2 ** 64 - 1)
            sh += 7
    while p < len(b):
        k = varint()
        no, wt = k >> 3, k & 7
        if not no:
            raise ValueError("field 0")
        at = p
        if wt == 0:
            v = varint()
        elif wt in (1, 5):
            n = 8 if wt == 1 else 4
            if p + n > len(b):
                raise ValueError("short")
            v = struct.unpack_from("<d", b, p)[0] if wt == 1 else None
            p += n
        elif wt == 2:
            n = varint()
            if p + n > len(b):
                raise ValueError("short")
            at, v = p, b[p:p + n]
            p += n
        else:
            raise ValueError("wire type")
        out.append((no, wt, v, at))
    return out


def _i64(v):
    return float(v - 2 ** 64 if v >= 2 ** 63 else v)


def _up_ltpc(b):
    ltp, ltt = NAN, 0.0
    for no, wt, v, _ in _pb(b):
        if (no, wt) == (1, 1):
            ltp = v if v > 0 else NAN
        elif (no, wt) == (2, 0):
            ltt = _i64(v)
    return ltp, ltt


def _up_body(b, vno, ono):
    o = [NAN, 0.0, NAN, NAN]
    for no, wt, v, _ in _pb(b):
        if (no, wt) == (1, 2):
            o[:2] = _up_ltpc(v)
        elif (no, wt) == (vno, 0):
            o[2] = _i64(v)
        elif (no, wt) == (ono, 1):
            o[3] = v
    return o


def upstox_decode(b):
    """live.rs lc_upstox_decode: (head, rows) or None for a broken message"""
    typ = now = 0.0
    rows = []
    try:
        for no, wt, v, at in _pb(b):
            if (no, wt) == (1, 0):
                typ = float(v)
            elif (no, wt) == (3, 0):
                now = _i64(v)
            elif (no, wt) == (2, 2):
                key, f = (0, 0), [NAN, 0.0, NAN, NAN, -1.0]
                for n2, w2, v2, a2 in _pb(v):
                    if (n2, w2) == (1, 2):
                        key = (at + a2, len(v2))
                    elif (n2, w2) == (2, 2):
                        f = [NAN, 0.0, NAN, NAN, -1.0]
                        for n3, w3, v3, _ in _pb(v2):
                            if (n3, w3) == (1, 2):
                                f = [*_up_ltpc(v3), NAN, NAN, 0.0]
                            elif (n3, w3) == (2, 2):
                                for n4, w4, v4, _ in _pb(v3):
                                    if (n4, w4) == (1, 2):
                                        f = [*_up_body(v4, 6, 7), 1.0]
                                    elif (n4, w4) == (2, 2):
                                        f = [*_up_body(v4, -1, -1)[:2], NAN, NAN, 2.0]
                            elif (n3, w3) == (3, 2):
                                f = [*_up_body(v3, 4, 5), 3.0]
                if len(rows) + 1 >= len(b) // 8 + 2:
                    return None
                rows.append((float(key[0]), float(key[1]), *f, 0.0))
    except ValueError:
        return None
    return (typ, now, float(len(rows))), rows


VENDORS = (0, 1, 3)                                          # Fyers, Dhan, Upstox (2 = the merged stream)


class Cur:
    __slots__ = ("minute", "o", "h", "l", "c", "cum_start", "cum_last", "oi", "ticks", "vadd")

    def __init__(self):
        self.minute, self.o, self.h, self.l, self.c, self.cum_start, self.cum_last, self.oi, self.ticks = -1, NAN, NAN, NAN, NAN, NAN, NAN, NAN, 0.0
        self.vadd = 0.0

    def vol(self):
        v = NAN if math.isnan(self.cum_last) or math.isnan(self.cum_start) else max(self.cum_last - self.cum_start, 0.0)
        if self.vadd > 0.0:
            return self.vadd if math.isnan(v) else v + self.vadd
        return v


class WLeg:
    """a watched leg (live.rs WLeg)"""
    def __init__(self, group, x):
        self.group, self.key, self.inst = group, x[0], int(x[1])
        self.d = -1 if x[2] < 0 else 1
        self.e, self.sl, self.tp, self.tx, self.ty, self.p1, self.p2, self.sl0, self.best, self.trails, self.tick = (float(v) for v in x[3:14])
        self.tmin, self.live = int(x[14]), True

    def trail(self, p):
        """sim.Run.trail with the tick's price as the favourable extreme → moved?"""
        if math.isnan(self.tx) or not self.e > 0:
            return False
        d, e = self.d, self.e
        self.best = b = max(self.best, d * (p - e) / e * 100)
        if not math.isnan(self.p1):
            if b < self.p1:
                return False
            new = e * (1 + d * self.p2 / 100) + d * int((b - self.p1) // self.tx) * self.ty / 100 * e
        else:
            steps = int(b // self.tx)
            if steps <= 0 or math.isnan(self.sl0):
                return False
            new = self.sl0 + d * steps * self.ty / 100 * e
        new = on_tick(new, d, self.tick if self.tick > 0 else 0.05)
        if math.isnan(self.sl) or d * (new - self.sl) > 1e-9:
            self.sl = new
            return True
        return False

    def hit(self, p):
        """in float32, as the backtest (numpy 2: a float32 price against a Python float) → 0, 2 stop, 4 take profit"""
        p32 = np.float32(p)
        if not math.isnan(self.sl) and (p32 <= np.float32(self.sl) if self.d == 1 else p32 >= np.float32(self.sl)):
            return 2
        if not math.isnan(self.tp) and (p32 >= np.float32(self.tp) if self.d == 1 else p32 <= np.float32(self.tp)):
            return 4
        return 0


class Bars:
    HIST = 600

    def __init__(self, n):
        self.n = n
        self.cur = [Cur() for _ in range(4 * n)]
        self.last_ts = [None] * (4 * n)
        self.last_ltt = [None] * (4 * n)
        self.last_ltp = [NAN] * (4 * n)
        self.last_recv = [0] * (4 * n)
        self.done = []
        self.ticks, self.trades = [0] * 4, [0] * 4
        self.hist = [[0] * self.HIST for _ in range(4)]
        self.primary, self.failover_ms = 0, 3000
        self.msrc = [None] * n
        self.first = [-1] * n
        self.wl, self.wev = [], []

    def set_first(self, mins):
        self.first[:len(mins)] = [int(x) for x in mins[:self.n]]
        return min(len(mins), self.n)

    def set(self, key, val):
        if key == 0 and val in VENDORS:
            self.primary = int(val)
        elif key == 1 and val >= 0:
            self.failover_ms = int(val)
        return self.primary if key == 0 else self.failover_ms

    # ── the stop watcher ──
    def _event(self, L, kind, ts, price, recv):
        self.wev.append((L.group, L.key, float(kind), float(ts), price, L.sl, L.best, L.trails, float((ts + 19800) // 60), float(recv)))

    def watch_put(self, group, rows):
        self.wl = [L for L in self.wl if L.group != group]
        new = []
        for x in rows:
            if not x[1] >= 0 or int(x[1]) >= self.n:
                continue
            L = WLeg(group, x)
            self.wl.append(L)
            new.append(L)
        for L in new:
            km = 2 * self.n + L.inst
            p = self.last_ltp[km]
            if not math.isnan(p) and p > 0:
                h = L.hit(p)
                if h:
                    L.live = False
                    self._event(L, h, self.last_ts[km], p, self.last_recv[km])
        return len(self.wl)

    def _watch_tick(self, i, ts, p, recv):
        if math.isnan(p) or p <= 0:
            return
        m = (ts + 19800) // 60
        for L in self.wl:
            if L.inst != i or not L.live:
                continue
            if L.trail(p):
                if m > L.tmin:
                    L.trails += 1.0
                    L.tmin = m
                self._event(L, 1, ts, L.sl, recv)
            h = L.hit(p)
            if h:
                L.live = False
                self._event(L, h, ts, p, recv)

    def watch_drain(self):
        d, self.wev = self.wev, []
        return d

    def _finish(self, k, src, inst):
        c = self.cur[k]
        if c.minute < 0 or c.ticks == 0.0:
            return
        self.done.append((float(inst), float(src), float(c.minute), c.o, c.h, c.l, c.c, c.vol(), c.oi, c.ticks))

    def _feed(self, src, inst, ts, ltp, cum, oi):
        k = src * self.n + inst
        m = (ts + 19800) // 60
        c = self.cur[k]
        if c.minute >= 0 and m > c.minute:
            self._finish(k, src, inst)
            carry = c.cum_start if math.isnan(c.cum_last) else c.cum_last
            coi = c.oi
            c = Cur()
            c.cum_start, c.oi = carry, coi
        if c.minute < 0 or m > c.minute:
            c.minute = m
        if m < c.minute:
            if not math.isnan(oi):
                c.oi = oi
            self.cur[k] = c
            return
        if not math.isnan(ltp) and ltp > 0.0:
            if math.isnan(c.o):
                c.o = c.h = c.l = ltp
            if ltp > c.h:
                c.h = ltp
            if ltp < c.l:
                c.l = ltp
            c.c = ltp
            c.ticks += 1.0
        if not math.isnan(cum):
            if math.isnan(c.cum_start):
                c.cum_start = 0.0 if inst < len(self.first) and m == self.first[inst] else cum
            if math.isnan(c.cum_last) or cum >= c.cum_last:
                c.cum_last = cum
        if not math.isnan(oi):
            c.oi = oi
        self.cur[k] = c

    def tick(self, src, inst, ts, ltt, ltp, cum, oi, recv):
        took = 0
        for j in range(len(inst)):
            i = int(inst[j])
            if i < 0 or i >= self.n:
                continue
            k = src * self.n + i
            self.ticks[src] += 1
            if ltt[j] > 0 and ltt[j] != self.last_ltt[k]:
                if self.last_ltt[k] is not None:
                    self.trades[src] += 1
                    d = int(recv[j]) - int(ltt[j]) * 1000
                    self.hist[src][min(max(d, 0) // 100, self.HIST - 1)] += 1
                self.last_ltt[k] = int(ltt[j])
            pc = self.cur[k]
            prev_cum = pc.cum_start if math.isnan(pc.cum_last) else pc.cum_last
            self._feed(src, i, int(ts[j]), float(ltp[j]), float(cum[j]), float(oi[j]))
            if self.last_ts[k] is None or ts[j] >= self.last_ts[k]:
                self.last_ts[k] = int(ts[j])
            if not math.isnan(ltp[j]) and ltp[j] > 0:
                self.last_ltp[k] = float(ltp[j])
            self.last_recv[k] = int(recv[j])
            km = 2 * self.n + i
            before = [v for v in (self.primary, *[x for x in VENDORS if x != self.primary])]
            before = before[:before.index(src)]
            if (self.last_ts[km] is None or ts[j] >= self.last_ts[km]) and (
                    all(self.last_recv[v * self.n + i] == 0 or int(recv[j]) - self.last_recv[v * self.n + i] > self.failover_ms for v in before)):
                if self.msrc[i] != src:
                    c = self.cur[km]
                    if self.msrc[i] is not None:
                        c.vadd += 0.0 if math.isnan(c.cum_last) or math.isnan(c.cum_start) else max(c.cum_last - c.cum_start, 0.0)
                    c.cum_start, c.cum_last = prev_cum, NAN
                    self.msrc[i] = src
                self.ticks[2] += 1
                self._feed(2, i, int(ts[j]), float(ltp[j]), float(cum[j]), float(oi[j]))
                self.last_ts[km] = int(ts[j])
                if not math.isnan(ltp[j]) and ltp[j] > 0:
                    self.last_ltp[km] = float(ltp[j])
                    self._watch_tick(i, int(ts[j]), float(ltp[j]), int(recv[j]))
                self.last_recv[km] = int(recv[j])
            took += 1
        return took

    def close(self, minute):
        n = 0
        for src in range(4):
            for i in range(self.n):
                k = src * self.n + i
                c = self.cur[k]
                if 0 <= c.minute < minute:
                    if c.ticks > 0:
                        self._finish(k, src, i)
                        n += 1
                    e = Cur()
                    e.cum_start = c.cum_start if math.isnan(c.cum_last) else c.cum_last
                    e.oi, e.minute = c.oi, minute
                    self.cur[k] = e
        return n

    def drain(self):
        d, self.done = self.done, []
        return d

    def current(self, src):
        out = []
        for i in range(self.n):
            c = self.cur[src * self.n + i]
            out.append((float(c.minute), c.o, c.h, c.l, c.c, c.vol(), c.oi, c.ticks))
        return out

    def last(self, src):
        return [(self.last_ltp[src * self.n + i], NAN if self.last_ts[src * self.n + i] is None else float(self.last_ts[src * self.n + i]),
                 float(self.last_recv[src * self.n + i])) for i in range(self.n)]
