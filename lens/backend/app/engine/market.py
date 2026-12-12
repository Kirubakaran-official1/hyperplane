"""The data of one backtest run, from the day blocks (blocks.py): the index and the futures as (days, 375, fields) arrays for the whole
run (plus the warm-up days before it that its indicators need — strategy.py works the number out), and each day's option chains opened
only when a trade needs them (kept in a small cache while the trade lasts). When the data does not reach far enough back, trading starts
once the indicators have their history (the result says so).

warm = the trading days the indicators need before the first trade; history = the days loaded before the start (at least warm). Every
backtest and every optimiser search loads HISTORY days (or more when an indicator needs more), so an indicator starts from the same day
whichever way it is run — a setting found by a search gives exactly the same trades when it is run as a quant."""
import errno
import json
import os
import time
from collections import OrderedDict
from datetime import date

import numpy as np

from ..blocks import BLOCKS, N, day_path, fast_root, read_year, unpack, version_dir

HISTORY = 40


def _read(path):
    """a file's bytes, asked again after a passing "Cannot allocate memory": Docker Desktop's link to the Windows drive (9p) gives it under
    many reads at once although memory is free (the owner's laptop, 2026-11-25)"""
    for i in range(4):
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except OSError as e:
            if e.errno != errno.ENOMEM or i == 3:
                raise
            time.sleep(0.5 * (i + 1))


class NoData(Exception):
    pass


class Market:
    def __init__(self, idx, d_from, d_to, root=None, warm=0, chains=24, history=0):
        self._root = root                                          # (a pair's other script picks its own fast copy too)
        self.idx, self.root = idx, root or fast_root(idx) or BLOCKS
        if not os.path.isdir(os.path.join(self.root, idx)):
            raise NoData(f"No data blocks for {idx} — build them first (Backtest → Data)")
        try:
            with open(os.path.join(self.root, idx, "summary.json")) as fh:
                sm = json.load(fh)
            self.built = sm.get("built_at")                         # this backtest reads this build to its end, even if a newer one comes
            self.N = int(sm.get("minutes") or N)                    # minutes in its day (round 58: NSE 375 · MCX 895)
        except (OSError, ValueError):
            self.built, self.N = None, N
        try:
            self._load(idx, d_from, d_to, warm, history)
        except FileNotFoundError:                                  # swapped while loading: read the kept copy it started on
            self._load(idx, d_from, d_to, warm, history)
        self._chains, self._max_chains = OrderedDict(), chains
        self._kept, self._keep, self._prev, self._others = {}, 0, {}, {}

    def keep(self, nbytes):
        """the optimiser: the chains read from now on stay in memory (up to nbytes in all) — its settings replay the same days, and its
        cores (forked copies) share them. Owner 2026-11-25 ("why does the optimization take so long, and now it fails"): through a
        400-chain cache, six years of BANKNIFTY (~1,000 chains) were read from disk again for every setting (23 s a test), and each
        of 10 cores held its own 400 — out of memory. Kept once: ~1 GB in all, 2 s a test."""
        self._keep = nbytes

    def keep_all(self):
        """every option chain of the period (and of the day before it) read now and kept — when they all fit in what keep() allows
        (six years of BANKNIFTY or NIFTY: ~1.5 GB). False: they do not, nothing is read"""
        want = [(di, e) for di in range(max(0, self.first - 1), len(self.days)) for e in ((self.meta[di] or {}).get("opt") or {})]
        if sum(int(np.prod(self.meta[di]["opt"][e]["shape"])) * 4 for di, e in want) > self._keep:      # float32
            return False
        for di, e in want:
            self.chain(di, e)
        return True

    def base(self):
        return version_dir(self.root, self.idx, self.built)

    def _load(self, idx, d_from, d_to, warm, history):
        base = self.base()
        all_days = None
        try:                                                      # the build's own list of days (format 2 keeps a day folder only for options)
            with open(os.path.join(base, "summary.json")) as fh:
                ds = json.load(fh).get("dates")
            if ds:
                all_days = [date.fromisoformat(x) for x in ds]
        except (OSError, ValueError):
            pass
        if all_days is None:                                      # older builds: their day folders
            all_days = []
            for y in sorted(os.listdir(base)):
                if y.isdigit():
                    all_days += [date.fromisoformat(x) for x in sorted(os.listdir(os.path.join(base, y)))]
        run = [i for i, d in enumerate(all_days) if d_from <= d <= d_to]
        if not run:
            raise NoData(f"No {idx} data between {d_from} and {d_to}")
        lo = max(0, run[0] - max(warm, history))
        self.days = all_days[lo:run[-1] + 1]
        self.wanted = all_days[run[0]]                             # the first trading day asked for
        self.first = max(run[0], warm) - lo                       # index of the first day the run trades (later when the history is short)
        if self.first >= len(self.days):
            raise NoData(f"Not enough {idx} data: the indicators need {warm} trading days of history before the first trade, and the data "
                         f"starts on {all_days[0]:%d %b %Y} — choose a later end date")
        D = len(self.days)
        self.spot = np.empty((D, self.N, 5), np.float32)
        self.fut = np.full((2, D, self.N, 6), np.nan, np.float32)   # near month, next month
        self.meta = [None] * D
        pos = {d: i for i, d in enumerate(self.days)}
        for y in sorted({d.year for d in self.days}):               # one file a year (blocks.py) …
            bp = os.path.join(base, "_year", f"{y}.npz")
            if not os.path.exists(bp):
                continue
            ds, S, F = read_year(bp)                                # format 2 packed, or 1 plain (blocks.read_year closes it at once)
            with open(bp[:-4] + ".json") as fh:
                metas = json.load(fh)
            for j, ds_ in enumerate(ds):
                i = pos.get(date.fromisoformat(str(ds_)))
                if i is not None:
                    self.spot[i], self.fut[:, i] = S[j], F[j]
                    metas[j]["_exps"] = sorted(metas[j]["opt"])
                    self.meta[i] = metas[j]
        for i, d in enumerate(self.days):                           # … or, for older blocks, its day files
            if self.meta[i] is not None:
                continue
            p = os.path.join(base, str(d.year), d.isoformat())
            self.spot[i] = np.load(os.path.join(p, "spot.npy"))
            f = np.load(os.path.join(p, "fut.npy"))
            for k in range(min(2, len(f))):
                self.fut[k, i] = f[k]
            with open(os.path.join(p, "meta.json")) as fh:
                m = json.load(fh)
            m["_exps"] = sorted(m["opt"])
            self.meta[i] = m

    def series(self, source, script=None):
        """(days, 375, fields) of the index ('spot') or the near-month futures ('fut') — of another script when given (a pair quant)"""
        if script and script != self.idx:
            o, dmap = self.other(script)
            spot = np.full(self.spot.shape, np.nan, np.float32)
            fut = np.full(self.fut[0].shape, np.nan, np.float32)
            for i, j in enumerate(dmap):
                if j >= 0:
                    spot[i], fut[i] = o.spot[j], o.fut[0, j]
            return spot if source == "spot" else fut
        return self.spot if source == "spot" else self.fut[0]

    def other(self, script):
        """(another script's Market over this run's days, its day index for each of this run's days — -1 where it has none): a pair quant
        reads its indicators and may trade its options (owner 2026-11-25, "BN 3N - 1 live": NIFTY read while trading BANKNIFTY)"""
        if script not in self._others:
            o = Market(script, self.days[0], self.days[-1], root=self._root, chains=self._max_chains)
            if o.N != self.N:                                      # a pair reads only scripts of its own market (NSE with NSE, MCX with MCX)
                raise NoData(f"{script} trades other hours than {self.idx} — a pair needs scripts of the same market")
            pos = {d: j for j, d in enumerate(o.days)}
            self._others[script] = (o, np.array([pos.get(d, -1) for d in self.days]))
        return self._others[script]

    def expiry(self, di, which):
        """the option expiry a leg means on day di: current_week / next_week (all expiries) or current_month / next_month (monthly ones)"""
        m = self.meta[di]
        exps = m["_exps"]
        if which in ("current_week", "next_week"):
            k = 0 if which == "current_week" else 1
            return exps[k] if len(exps) > k else None
        monthly = [e for e in exps if m["opt"][e]["monthly"]]
        k = 0 if which == "current_month" else 1
        return monthly[k] if len(monthly) > k else None

    def chain(self, di, expiry):
        """(strikes, prices (S, 2, 375, 4)) of one option expiry on day di — 0 = CE, 1 = PE; fields open, high, low, close"""
        key = (di, expiry)
        if key in self._kept:
            return self._kept[key]
        if key in self._chains:
            self._chains.move_to_end(key)
            return self._chains[key]
        info = self.meta[di]["opt"].get(expiry)
        if not info:
            raise NoData(f"No option data for the {expiry} expiry on {self.days[di]}")
        d = self.days[di]
        arr = unpack(_read(os.path.join(self.base(), str(d.year), d.isoformat(), f"opt_{expiry}.zst")), tuple(info["shape"]))
        val = (np.array(info["strikes"], dtype=np.float64), arr)
        if arr.nbytes <= self._keep:
            self._kept[key] = val
            self._keep -= arr.nbytes
            return val
        self._chains[key] = val
        if len(self._chains) > self._max_chains:
            self._chains.popitem(last=False)
        return val

    def prev_last(self, di, expiry, strikes):
        """each of today's strikes' last traded price the day before ((S, 2): CE, PE; NaN where it did not trade or is not stored) — a
        contract with no trade yet today is priced at it (owner 2026-11-25: Quantman's entries on such contracts are at yesterday's last)"""
        key = (di, expiry)
        if key in self._prev:
            return self._prev[key]
        out = None
        if di > 0 and expiry in (self.meta[di - 1] or {}).get("opt", {}):
            ps, pch = self.chain(di - 1, expiry)
            c = pch[..., 3].astype(np.float64)                         # (S', 2, 375)
            ok = ~np.isnan(c)
            last = np.where(ok, np.arange(c.shape[2]), -1).max(axis=2)
            v = np.take_along_axis(c, np.maximum(last, 0)[..., None], axis=2)[..., 0]
            v[last < 0] = np.nan
            where = {float(k): i for i, k in enumerate(ps)}
            out = np.full((len(strikes), 2), np.nan)
            for j, k in enumerate(strikes):
                i = where.get(float(k))
                if i is not None:
                    out[j] = v[i]
        self._prev[key] = out                                          # a few numbers a day: kept, outside the chains' cache
        return out

    def fut_leg(self, which):
        return self.fut[0 if which in ("current_month", "current_week") else 1]


def instrument_minutes(idx, day, ref, root=None):
    """the minutes (375 × open, high, low, close) of one traded instrument on one day — ref = a trade leg's ["fut", k] or
    ["opt", expiry, strike, "CE" | "PE"] (the per-trade chart of the result page)"""
    p = day_path(root or BLOCKS, idx, day)
    yb = os.path.join(root or BLOCKS, idx, "_year", f"{day.year}")

    def year_meta():                                              # format 2: the day's futures and meta live in its yearly file only
        ds, _, F = read_year(yb + ".npz")
        j = [str(x) for x in ds].index(day.isoformat())
        with open(yb + ".json") as fh:
            return F[j], json.load(fh)[j]
    try:
        if ref[0] == "fut":
            if os.path.exists(os.path.join(p, "fut.npy")):
                return np.load(os.path.join(p, "fut.npy"))[int(ref[1]), :, :4]
            return year_meta()[0][int(ref[1]), :, :4]
        _, exp, strike, cp = ref
        if os.path.exists(os.path.join(p, "meta.json")):
            with open(os.path.join(p, "meta.json")) as fh:
                info = json.load(fh)["opt"][exp]
        else:
            info = year_meta()[1]["opt"][exp]
        with open(os.path.join(p, f"opt_{exp}.zst"), "rb") as fh:
            arr = unpack(fh.read(), tuple(info["shape"]))
    except (OSError, KeyError, IndexError, ValueError):
        raise NoData(f"The minutes of {day} are not in the data any more")
    k = int(np.argmin(np.abs(np.asarray(info["strikes"], dtype=np.float64) - float(strike))))
    return arr[k, 0 if cp == "CE" else 1]
