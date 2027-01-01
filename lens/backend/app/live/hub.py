"""Lens Live — the hub (Phase 1, 2026-12-10). Ticks from every vendor are queued as plain tuples by the feeds (Fyers' SDK calls back from its
own thread; Dhan's and Upstox's sockets run in the event loop) and handed to the Rust bar builder (core.LiveBars: 0 Fyers, 1 Dhan, 2 merged,
3 Upstox — the third vendor, 2027-01-01) every
100 ms. Each :00 the minute is closed, its bars kept and written to data/live/{day}/bars.parquet every 5 minutes; every minute each vendor's
health (ticks, trades, delay p50 / p99, instruments seen, silent while the other ticked) is stored in live_feed_stats."""
import collections
import csv
import json
import math
import os
import tempfile
import threading
import time
from datetime import datetime

import numpy as np

from .. import fyers as fy
from ..engine import core

LIVE_DIR = os.environ.get("LIVE_DIR", "/data/live")
from .hours import DELTA, MINUTES, OPEN                          # noqa: E402 — each market's day: its opening minute (after midnight IST), its length

VENDORS = {"delta": 0} if DELTA else {"fyers": 0, "dhan": 1, "upstox": 3}        # (the bar builder's numbers; 2 = the merged stream)
SRC = {0: "delta" if DELTA else "fyers", 1: "dhan", 2: "merged", 3: "upstox", 4: "decision"}     # 4: the bar as the :59 decision saw it (frozen)
# when the deployments decide (2026-12-12, owner: "I want the exact output of the Lens / Quantman backtest, the same way in live"):
#   "close" (the default) — on the COMPLETED minute, at xx:00.4: every candle final, exactly the backtest's (its signal = the minute's close,
#            known at the next :00); decisions never change afterwards, so the day's re-run always finds the trades already taken
#   "59"    — at xx:59, the running minute as it is then (≈1 s earlier; every minute kept as it was at its :59, for the same reason)
DECIDE = os.environ.get("LENS_DECIDE", "close")

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_feed_stats (
  day date NOT NULL, vendor text NOT NULL, ticks bigint NOT NULL DEFAULT 0, trades bigint NOT NULL DEFAULT 0, delay_p50 double precision,
  delay_p99 double precision, seen int NOT NULL DEFAULT 0, silent_max int NOT NULL DEFAULT 0, reconnects int NOT NULL DEFAULT 0,
  connected_s int NOT NULL DEFAULT 0, subscribed int NOT NULL DEFAULT 0, updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (day, vendor));
-- the feeds' minute log (owner 2026-12-15: "every day a Fyers and Dhan chart to track the reliability of the streaming"): one row a vendor a
-- minute — seconds connected in it, its ticks, its own delay (half / worst 1 %), instruments silent while the other vendor ticked; 90 days
CREATE TABLE IF NOT EXISTS live_feed_minutes (
  day date NOT NULL, vendor text NOT NULL, m smallint NOT NULL, secs real NOT NULL, up_s real NOT NULL, status text NOT NULL,
  ticks int NOT NULL, seen int NOT NULL, silent int NOT NULL, subscribed int NOT NULL, d50 real, d99 real, PRIMARY KEY (day, vendor, m));
ALTER TABLE lens_users ADD COLUMN IF NOT EXISTS live_on boolean NOT NULL DEFAULT false;
ALTER TABLE lens_limits ADD COLUMN IF NOT EXISTS live_primary text NOT NULL DEFAULT 'fyers';
"""


def _pct(h, q):
    """the delay at share q of a histogram of 100 ms buckets — the Rust bar builder's own rule (live.rs pct); None when it is empty"""
    tot = float(h.sum())
    if tot <= 0:
        return None
    want = math.ceil(q * tot)
    k = int(np.searchsorted(np.cumsum(h), want - 1e-9))
    return (min(k, len(h)) + 0.5) * 100.0


def resting(f):
    """a vendor that is switched off or was never set up: no trouble, just not in use"""
    return f["status"] == "off" and (f["error"] == "Switched off" or f["error"].endswith("is not set up"))


class Hub:
    def __init__(self, instruments, day=None):
        self.inst = instruments
        self.bars = core.LiveBars(max(1, len(instruments)))
        self.q = {s: collections.deque() for s in VENDORS.values()}
        self.by_fyers = {x["fyers"]: x["i"] for x in instruments if x.get("fyers")}
        self.by_dhan = {(x["dhan_seg"], str(x["dhan_id"])): x["i"] for x in instruments if x.get("dhan_id")}
        self.cum = {s: np.zeros(max(1, len(instruments))) for s in VENDORS.values()}
        self.done = []                                            # finished bars not yet written
        self.feed = {v: {"status": "off", "since": None, "reconnects": 0, "error": "", "subscribed": 0, "up_s": 0.0, "up_at": None}
                     for v in VENDORS}
        self.health = {}
        self.mprev = {}                                           # the minute log: each vendor's totals at the last sample
        self.mrows = []
        self.mclean = None
        self.lock = threading.Lock()
        # today's minute bars (merged) per instrument, the stored blocks' layout: o, h, l, c, volume, oi — NSE 375 minutes from 09:15, MCX 895
        # from 09:00 (Phase 4: the deployments read "today so far" from here)
        self.mkt = {x["i"]: "DELTA" if DELTA else ("MCX" if x["kind"] in ("MCX", "MOPT") else "NSE") for x in instruments}
        self.markets = tuple(sorted(set(self.mkt.values()))) or ("NSE",)
        from . import hours
        day = day or hours.day()
        m0 = int(datetime(day.year, day.month, day.day, tzinfo=fy.IST).timestamp() + 19800) // 60       # today's 00:00, IST minute number
        self.first = {m: m0 + hours.START[m] for m in MINUTES}   # each market's opening minute today (IST minute number)
        self.bars.set_first([self.first[self.mkt[x["i"]]] for x in instruments])
        self.row = {}
        cnt = {"DELTA": 0} if DELTA else {"NSE": 0, "MCX": 0}
        for x in instruments:
            m = self.mkt[x["i"]]
            self.row[x["i"]] = cnt[m]
            cnt[m] += 1
        self.day_bars = {m: np.full((max(1, cnt[m]), MINUTES[m], 6), np.nan, np.float32) for m in cnt}
        # the decision bars (2026-12-11): each minute's bar as it was at :59, when the decisions were taken (the owner's rule: the running
        # minute's close = the last price then) — frozen, so every later replay of the day sees exactly what the earlier decisions saw; a
        # minute never frozen (the service started after its :59) takes its finished bar
        self.dec = {m: np.full((max(1, cnt[m]), MINUTES[m], 6), np.nan, np.float32) for m in cnt}
        self.snapped = set()                                      # IST minute numbers already frozen
        self.wq = collections.defaultdict(list)                  # the stop watcher's events per deployment, not taken yet
        self.primary = SRC[0]

    def at(self, mkt, m):
        """the place of an IST minute number in its market's day (outside 0 … its length: not today). Delta's day runs over midnight and the next one
        follows at once: counted from today's opening, so the new day's first prices never land on the old day's"""
        return int(m) - self.first[mkt] if mkt == "DELTA" else int(m) % 1440 - OPEN[mkt]

    # ── called by the feeds ──
    def put(self, src, inst, ts, ltt, ltp, cum, oi):
        self.q[src].append((inst, ts, ltt, ltp, cum, oi, int(time.time() * 1000)))

    def state(self, vendor, status, error=""):
        f = self.feed[vendor]
        now = time.time()
        if f["status"] == "connected" and f["up_at"]:
            f["up_s"] += now - f["up_at"]
            f["up_at"] = None
        if status == "connected":
            f["up_at"] = now
            if f["since"] is None or f["status"] != "connected":
                f["since"] = datetime.now(fy.IST).isoformat(timespec="seconds")
        if status in ("reconnecting",):
            f["reconnects"] += 1
        f["status"], f["error"] = status, error[:300]

    # ── the hub's own loop steps ──
    def set_primary(self, vendor):
        """the vendor whose ticks make the merged stream (the others are the backups, in order, taken per instrument after 3 s of silence)"""
        with self.lock:
            self.bars.set(0, VENDORS[vendor])
        self.primary = vendor

    def follow(self, vendor, which):
        """the instruments a vendor was asked for (its limits may be smaller than the day's list): the others never count as its gaps"""
        on = np.zeros(len(self.inst), np.uint8)
        on[list(which)] = 1
        with self.lock:
            self.bars.cover(VENDORS[vendor], on)
        self.feed[vendor]["subscribed"] = int(on.sum())

    def flush(self):
        """the queued ticks → the Rust bar builder (and the stop watcher inside it), its events → each deployment's queue"""
        for src in VENDORS.values():
            q = self.q[src]
            if not q:
                continue
            rows = []
            while q:
                rows.append(q.popleft())
            a = np.array(rows, dtype=np.float64)
            f = self.feed[SRC[src]]
            if f["status"] in ("connecting", "reconnecting"):        # ticks flowing = connected (the SDK's own callback can come late)
                self.state(SRC[src], "connected")
            k = ~np.isnan(a[:, 4])
            self.cum[src][a[k, 0].astype(np.int64)] = a[k, 4]        # (the day's volume as the vendor last said it: _agree)
            with self.lock:
                self.bars.tick(src, a[:, 0].astype(np.int32), a[:, 1].astype(np.int64), a[:, 2].astype(np.int64), a[:, 3], a[:, 4], a[:, 5],
                               a[:, 6].astype(np.int64))
        with self.lock:
            ev = self.bars.watch_drain()
        for r in ev:
            self.wq[int(r[0])].append(r)

    # ── the stop watcher (Rust, inside the bar builder) ──
    def watch_put(self, group, rows):
        with self.lock:
            n = self.bars.watch_put(group, rows)
            ev = self.bars.watch_drain()                          # (a leg already past its stop when armed fires at once)
        for r in ev:
            self.wq[int(r[0])].append(r)
        return n

    def watch_take(self, group):
        """a deployment's watched legs now ({key: (sl, best, trails, live)}) and its events not taken yet — and the legs stop being watched
        (its step re-arms them): nothing fires between the step reading the events and arming the new legs"""
        with self.lock:
            st = self.bars.watch_state()
            self.bars.watch_put(group, [])
            ev = self.bars.watch_drain()
        for r in ev:
            self.wq[int(r[0])].append(r)
        legs = {int(r[1]): (r[2], r[3], r[4], bool(r[5])) for r in st if int(r[0]) == group}
        return legs, self.wq.pop(group, [])

    def snap59(self, now_s):
        """the :59 freeze: every instrument's running minute (merged) → the decision bars, once a minute"""
        m = (int(now_s) + 19800) // 60
        if m in self.snapped:
            return 0
        with self.lock:
            cur = self.bars.current(2)
        rows = []
        for i, c in enumerate(cur):
            if int(c[0]) != m or np.isnan(c[1]):
                continue
            mkt = self.mkt.get(i)
            if mkt is None:
                continue
            u = self.at(mkt, m)
            if 0 <= u < MINUTES[mkt]:
                vol = 0.0 if np.isnan(c[5]) else c[5]
                self.dec[mkt][self.row[i], u] = (c[1], c[2], c[3], c[4], vol, c[6])
                rows.append((i, 4, m, c[1], c[2], c[3], c[4], vol, c[6], c[7]))
        self.snapped.add(m)
        if rows:
            self.done.append(np.array(rows, dtype=np.float64))
        return len(rows)

    def minute(self, now_s):
        """each :00 — close the minute that ended, keep its bars"""
        m = (int(now_s) + 19800) // 60
        with self.lock:
            self.bars.close(m)
            d = self.bars.drain()
            if len(d):
                self.keep_day(d)                                  # under the lock: a deployment's step reads day_bars from its thread
        if len(d):
            self.done.append(d)
        return len(d)

    def keep_day(self, d):
        """finished merged bars → today's arrays (the minute's place in its market's session)"""
        for r in d:
            if int(r[1]) != 2:
                continue
            i = int(r[0])
            mkt = self.mkt.get(i)
            if mkt is None:
                continue
            u = self.at(mkt, r[2])
            if 0 <= u < MINUTES[mkt]:
                bar = (r[3], r[4], r[5], r[6], 0.0 if np.isnan(r[7]) else r[7], r[8])
                self.day_bars[mkt][self.row[i], u] = bar
                if np.isnan(self.dec[mkt][self.row[i], u, 3]):    # never frozen at its :59: the finished bar
                    self.dec[mkt][self.row[i], u] = bar

    def today(self, insts, t, peek=False):
        """(len(insts), N, 6) of today up to session minute t — the running minute from the live bar (its close = the last price now, the
        owner's ":59" rule) — with the stored blocks' rules: a missing minute takes the previous close (volume 0, OI carried); an option stays
        NaN until its first trade (so does any instrument before its first bar); minutes after t are NaN"""
        if not insts:
            return np.full((0, 375, 6), np.nan, np.float32)
        mkt = self.mkt[insts[0]]
        rows = [self.row[i] for i in insts]
        if DECIDE == "close":                                     # the finished minutes only, up to t (the minute that just closed)
            with self.lock:
                a = self.day_bars[mkt][rows].copy()
                cur = self.bars.current(2) if peek else None
            a[:, t + 1:] = np.nan
            if peek:                                              # owner 2026-12-14, entries at :59: minute t is the RUNNING candle as it is now
                a[:, t] = np.nan                                  # (its close = the last price); every earlier minute the finished one
                for k, i in enumerate(insts):
                    c = cur[i]
                    if not np.isnan(c[1]) and self.at(mkt, c[0]) == t:
                        a[k, t] = (c[1], c[2], c[3], c[4], 0.0 if np.isnan(c[5]) else c[5], c[6])
            from ..blocks import ffill
            ffill(a[:, :t + 1], 3, (0, 1, 2), 4, carry=(5,))
            return a
        with self.lock:
            a = self.dec[mkt][rows].copy()                        # the decision bars (frozen at each :59)
            cur = self.bars.current(2)
        for k, i in enumerate(insts):
            c = cur[i]
            if not np.isnan(c[1]):
                u = self.at(mkt, c[0])
                if 0 <= u < a.shape[1] and u <= t and np.isnan(a[k, u, 3]):     # the running minute, when not frozen yet
                    a[k, u] = (c[1], c[2], c[3], c[4], 0.0 if np.isnan(c[5]) else c[5], c[6])
        a[:, t + 1:] = np.nan
        from ..blocks import ffill                                # the stored blocks' own rule, not a copy of it
        ffill(a[:, :t + 1], 3, (0, 1, 2), 4, carry=(5,))
        return a


    def reload(self, day):
        """after a restart: today's bars written so far (data/live/{day}/bars_*.parquet) → the finished and the decision bars"""
        d = os.path.join(LIVE_DIR, day)
        if not os.path.isdir(d) or not any(f.endswith(".parquet") for f in os.listdir(d)):
            return 0
        by_key = {x["key"]: x["i"] for x in self.inst}
        from .. import lab
        con = lab.duck()
        try:
            rows = con.execute(f"SELECT key, src, ts, open, high, low, close, volume, oi FROM read_parquet('{d}/bars_*.parquet') "
                               "WHERE src IN ('merged', 'decision') ORDER BY ts").fetchall()
        finally:
            con.close()
        n = 0
        for key, src, ts, o, h, l, c, vol, oi in rows:
            i = by_key.get(key)
            if i is None or c is None:
                continue
            mkt = self.mkt[i]
            m = (int(ts) + 19800) // 60
            u = self.at(mkt, m)
            if not 0 <= u < MINUTES[mkt]:
                continue
            bar = (o, h, l, c, float(vol or 0), np.nan if oi is None else oi)
            if src == "decision":
                self.dec[mkt][self.row[i], u] = bar
                self.snapped.add(m)
            else:
                self.day_bars[mkt][self.row[i], u] = bar
                if np.isnan(self.dec[mkt][self.row[i], u, 3]):
                    self.dec[mkt][self.row[i], u] = bar
            n += 1
        return n

    def write(self, day):
        """the kept bars → data/live/{day}/bars_{HHMMSS}.parquet (DuckDB, zstd); not written (a full disk) → kept for the next minute"""
        if not self.done:
            return 0
        mine, self.done = self.done, []
        try:
            return self._write(day, np.vstack(mine))
        except BaseException:
            self.done = mine + self.done
            raise

    def _write(self, day, rows):
        os.makedirs(os.path.join(LIVE_DIR, day), exist_ok=True)
        self.nfile = getattr(self, "nfile", 0) + 1                # (unique: two writes in one second must not overwrite each other)
        out = os.path.join(LIVE_DIR, day, f"bars_{datetime.now(fy.IST):%H%M%S}_{os.getpid()}_{self.nfile}.parquet")
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", dir="/tmp") as f:
            w = csv.writer(f)
            for r in rows:
                x = self.inst[int(r[0])]
                w.writerow([x["key"], x["label"], SRC[int(r[1])], int(r[2]) * 60 - 19800] + ["" if np.isnan(v) else v for v in r[3:]])
            tmp = f.name
        from .. import lab
        con = lab.duck()
        try:
            con.execute(f"COPY (SELECT c0 AS key, c1 AS label, c2 AS src, CAST(c3 AS INTEGER) AS ts, TRY_CAST(c4 AS FLOAT) AS open, TRY_CAST(c5 AS FLOAT) AS high, "
                        f"TRY_CAST(c6 AS FLOAT) AS low, TRY_CAST(c7 AS FLOAT) AS close, TRY_CAST(c8 AS BIGINT) AS volume, TRY_CAST(c9 AS BIGINT) AS oi, "
                        f"TRY_CAST(c10 AS INTEGER) AS ticks FROM read_csv('{tmp}', header=false, all_varchar=true, "
                        f"names={['c' + str(i) for i in range(11)]})) TO '{out}' (FORMAT parquet, COMPRESSION zstd)")
        finally:
            con.close()
            os.remove(tmp)
        return len(rows)

    def stats(self):
        now = int(time.time() * 1000)
        with self.lock:
            st = {SRC[s]: self.bars.stats(s, now, 3000) for s in VENDORS.values()}
            hs = {SRC[s]: self.bars.hist(s) for s in VENDORS.values()}
        out = {}
        for v, a in st.items():
            f = self.feed[v]
            up = f["up_s"] + ((time.time() - f["up_at"]) if f["up_at"] else 0.0)
            out[v] = {"ticks": int(a[0]), "trades": int(a[1]), "delay_p50": None if np.isnan(a[2]) else float(a[2]),
                      "delay_p99": None if np.isnan(a[3]) else float(a[3]), "seen": int(a[4]), "silent": int(a[5]),
                      "status": f["status"], "since": f["since"], "reconnects": f["reconnects"], "error": f["error"], "subscribed": f["subscribed"],
                      "connected_s": int(up), "resting": resting(f)}
        self._agree(out, now)
        self.health = out
        self._minute_rows(now / 1000.0, out, hs)
        return out

    def _agree(self, out, now):
        """do the vendors say the same? Each one against the main vendor, on the instruments both ticked in the last 10 s: how many prices are the
        same (within 0.1 % or one step of 5 paise), and the day's volume and OI as a share of the main one's (1 = the same unit). A vendor
        counting volume in lots, or a wrong contract behind a key, shows here at once"""
        main = VENDORS[self.primary]
        with self.lock:
            last = {s: self.bars.last(s) for s in VENDORS.values()}
            cur = {s: self.bars.current(s) for s in VENDORS.values()}
        a, ca = last[main], cur[main]
        for v, s in VENDORS.items():
            if s == main:
                continue
            b, cb = last[s], cur[s]
            both = (a[:, 2] > now - 10000) & (b[:, 2] > now - 10000) & np.isfinite(a[:, 0]) & np.isfinite(b[:, 0])
            n = int(both.sum())
            if n < 5:
                out[v]["agree"] = None
                continue
            d = np.abs(a[both, 0] - b[both, 0])
            ok = (d <= 0.0501) | (d <= 0.001 * a[both, 0])
            oi = both & (ca[:, 6] > 0) & (cb[:, 6] > 0)
            vol = both & (self.cum[main] > 0) & (self.cum[s] > 0)
            out[v]["agree"] = {"with": self.primary, "n": n, "same": int(ok.sum()),
                               "oi": round(float(np.median(cb[oi, 6] / ca[oi, 6])), 3) if oi.sum() >= 5 else None,
                               "volume": round(float(np.median(self.cum[s][vol] / self.cum[main][vol])), 3) if vol.sum() >= 5 else None}

    def _minute_rows(self, t, out, hs):
        """each vendor's numbers for the time since the last sample (about a minute) → self.mrows, labelled with the IST minute in its middle;
        the first sample after a start only sets the totals"""
        rows = []
        for v, s in out.items():
            p = self.mprev.get(v)
            self.mprev[v] = {"t": t, "up": self._up(v), "ticks": s["ticks"], "h": hs[v]}
            if not p:
                continue
            secs = t - p["t"]
            if secs <= 0 or secs > 600:
                continue
            mid = datetime.fromtimestamp(t - secs / 2, fy.IST)
            m = mid.hour * 60 + mid.minute
            if m < 9 * 60 and not DELTA:                          # (before the first session: nothing to watch)
                continue
            dh = hs[v] - p["h"]
            rows.append((v, m, round(secs, 1), round(max(0.0, min(secs, self.mprev[v]["up"] - p["up"])), 1), s["status"],
                         max(0, s["ticks"] - p["ticks"]), s["seen"], s["silent"], s["subscribed"], _pct(dh, 0.5), _pct(dh, 0.99)))
        self.mrows = rows

    def _up(self, v):
        f = self.feed[v]
        return f["up_s"] + ((time.time() - f["up_at"]) if f["up_at"] else 0.0)

    def store_stats(self, c, day):
        for v, s in self.health.items():
            c.execute("INSERT INTO live_feed_stats (day, vendor, ticks, trades, delay_p50, delay_p99, seen, silent_max, reconnects, connected_s, subscribed) "
                      "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (day, vendor) DO UPDATE SET ticks = EXCLUDED.ticks, "
                      "trades = EXCLUDED.trades, delay_p50 = EXCLUDED.delay_p50, delay_p99 = EXCLUDED.delay_p99, seen = EXCLUDED.seen, "
                      "silent_max = GREATEST(live_feed_stats.silent_max, EXCLUDED.silent_max), reconnects = EXCLUDED.reconnects, "
                      "connected_s = EXCLUDED.connected_s, subscribed = EXCLUDED.subscribed, updated_at = now()",
                      (day, v, s["ticks"], s["trades"], s["delay_p50"], s["delay_p99"], s["seen"], s["silent"], s["reconnects"], s["connected_s"],
                       s["subscribed"]))
        for r in self.mrows:
            c.execute("INSERT INTO live_feed_minutes (day, vendor, m, secs, up_s, status, ticks, seen, silent, subscribed, d50, d99) "
                      "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (day, vendor, m) DO UPDATE SET secs = EXCLUDED.secs, "
                      "up_s = EXCLUDED.up_s, status = EXCLUDED.status, ticks = EXCLUDED.ticks, seen = EXCLUDED.seen, silent = EXCLUDED.silent, "
                      "subscribed = EXCLUDED.subscribed, d50 = EXCLUDED.d50, d99 = EXCLUDED.d99", (day, *r))
        self.mrows = []
        if self.mclean != day:                                    # once a day: the minute log keeps 90 days
            c.execute("DELETE FROM live_feed_minutes WHERE day < %s::date - 90", (day,))
            self.mclean = day
        c.commit()

    def snapshot(self, kind=None, q=None, limit=600):
        """every instrument: each vendor's last price and age, the merged price, the running minute (merged)"""
        now, dec = time.time(), 8 if DELTA else 2
        with self.lock:
            last = {s: self.bars.last(s) for s in (0, 1, 2, 3)}
            cur = self.bars.current(2)
        rows = []
        for x in self.inst:
            if kind and x["kind"] != kind:
                continue
            if q and q.upper() not in x["label"].upper():
                continue
            i = x["i"]
            one = {}
            for s, name in ((0, "delta"), (2, "merged")) if DELTA else ((0, "fyers"), (1, "dhan"), (3, "upstox"), (2, "merged")):
                ltp, ts, recv = last[s][i]
                one[name] = None if np.isnan(ltp) else {"ltp": round(float(ltp), dec), "age": round(now - recv / 1000, 1) if recv else None}
            m = cur[i]
            rows.append({"key": x["key"], "label": x["label"], "kind": x["kind"], "under": x["under"], **one,
                         "bar": None if np.isnan(m[1]) else {"o": float(m[1]), "h": float(m[2]), "l": float(m[3]), "c": float(m[4]),
                                                            "vol": None if np.isnan(m[5]) else int(m[5]), "oi": None if np.isnan(m[6]) else int(m[6])}})
            if len(rows) >= limit:
                break
        return rows

    def to_json(self):
        return json.dumps(self.health)
