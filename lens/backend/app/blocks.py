"""Data blocks (backtest engine, step 1): the downloaded Parquet files → one ready-to-use block per index per trading day, so a backtest
opens a day without parsing anything.

    {BLOCKS}/{INDEX}/{YYYY}/{YYYY-MM-DD}/
        spot.npy           float32 (375, 5)        open, high, low, close, volume of the index, 09:15 … 15:29
        fut.npy            float32 (k, 375, 6)     the futures alive that day, nearest expiry first (o, h, l, c, volume, oi)
        opt_{EXPIRY}.zst   float32 (S, 2, 375, 6)  each option expiry alive that day: strikes × CE/PE × minute × (o, h, l, c, volume,
                                                   oi), only the strikes near that day's range (±width steps), byte-shuffled + zstd
                                                   (older blocks: 4 fields — the shape in meta.json says which)
        meta.json          the day's futures expiries, and per option expiry its strikes, monthly or weekly, shape
    {BLOCKS}/{INDEX}/summary.json   days, first, last, size, when built, and for each expiry choice of the builder (current / next week,
                                    current / next month) the days it can be traded
    {BLOCKS}/{INDEX}/_year/{YYYY}.npz + .json   the year's index and futures minutes and day metas in one file (owner 2026-11-24: a
                                    7-year backtest opened ~5,000 small files in 22 s; one file a year opens in well under a second)

A missing minute takes the previous minute's close (volume 0, open interest unchanged); before an option's first trade of the day its
prices stay empty (NaN), so the engine never trades a price that did not exist. Monthly = an expiry that is also a futures expiry. An index is rebuilt into {INDEX}.building and swapped in at the end — a half
build never replaces a good one.
"""
import json
import os
import shutil
import time
from datetime import date, timedelta

import numpy as np
import zstandard as zstd

from . import fyers as fy
from . import session
from .lab import MARKET, MINUTES_PER_DAY, duck

BLOCKS = os.environ.get("BLOCKS_DIR", "/data/blocks")
OPEN_S, IST_S, N = 9 * 3600 + 15 * 60, 19800, MINUTES_PER_DAY
EPOCH = date(1970, 1, 1)


def day_path(root, idx, day):
    return os.path.join(root, idx, str(day.year), day.isoformat())


# a rebuild never pulls the data from under a running backtest (owner 2026-11-24: a backtest failed with "No such file … opt_2026-11-17.zst"
# while the data was being brought up to date): the replaced copy is kept as <idx>.v<its build time> for KEEP_OLD seconds, and a backtest
# keeps reading the copy it started on (version_dir)
KEEP_OLD = 3 * 3600


def prune_old(roots=None):
    """round 59: every replaced copy (<idx>.v<build time>, <idx>.old) past KEEP_OLD is removed — in every root (the blocks, the fast copy).
    build() / mirror() removed them only when the same script was built again, so a stock built once kept its old copy for good (210 on the
    laptop, 29 Nov 2026) — on the server's small disk that matters. Returns how many were removed."""
    import re
    n = 0
    for root in roots or [r for r in (BLOCKS, FAST) if r]:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for name in names:
            if not (re.fullmatch(r".+\.v\d{8,14}", name) or name.endswith(".old")):
                continue
            q = os.path.join(root, name)
            try:
                if os.path.isdir(q) and time.time() - os.path.getmtime(q) > KEEP_OLD:
                    shutil.rmtree(q, ignore_errors=True)
                    n += not os.path.exists(q)
            except OSError:
                pass
    return n


def version_tag(built_at):
    return "".join(ch for ch in str(built_at or "") if ch.isdigit())[:14]


# the engine's fast copy of the index blocks (owner 2026-11-26, speed): on the laptop the blocks live on the Windows drive, which Docker
# reads through a slow link — an optimization spent ~28 s loading five years of BANKNIFTY's option chains from it, 4 s from the Linux disk.
# FAST_BLOCKS_DIR (a Docker volume of the engine, laptop only) holds a copy of NIFTY / BANKNIFTY / SENSEX, made after each build; a
# Market reads it only while it is the current build, else the blocks themselves
FAST = os.environ.get("FAST_BLOCKS_DIR", "")
FAST_IDX = ("NIFTY", "BANKNIFTY", "SENSEX", "GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM", "BTCUSD", "ETHUSD", "SOLUSD")   # (+ the owner's commodities, round 58)


def built_of(root, idx):
    """the build time in an index's summary (None when there is none)"""
    try:
        with open(os.path.join(root, idx, "summary.json")) as fh:
            return json.load(fh).get("built_at")
    except (OSError, ValueError):
        return None


def fast_root(idx):
    """FAST when it holds this index's current build, else None"""
    if not FAST or idx not in FAST_IDX:
        return None
    b = built_of(BLOCKS, idx)
    return FAST if b and built_of(FAST, idx) == b else None


def mirror(idx, log=print):
    """copy one index's current blocks to the fast disk — the same swap as build(): the copy it replaces is kept KEEP_OLD for the
    backtests reading it. True when a new copy is in place"""
    b = built_of(BLOCKS, idx)
    if not FAST or idx not in FAST_IDX or not b or built_of(FAST, idx) == b:
        return False
    os.makedirs(FAST, exist_ok=True)
    tmp, t0 = os.path.join(FAST, f"{idx}.copying"), time.monotonic()
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        shutil.copytree(os.path.join(BLOCKS, idx), tmp)
    except OSError as e:                                          # a rebuild swapped it meanwhile: the next turn copies the new one
        shutil.rmtree(tmp, ignore_errors=True)
        log(f"{idx}: fast copy not made ({e.__class__.__name__}) — tried again later")
        return False
    if built_of(FAST, f"{idx}.copying") != b:                      # (a rebuild finished during the copy: copied again next turn)
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    final, prev = os.path.join(FAST, idx), None
    if os.path.isdir(final):
        was = built_of(FAST, idx)
        prev = os.path.join(FAST, f"{idx}.v{version_tag(was) or int(time.time())}")
        shutil.rmtree(prev, ignore_errors=True)
        os.replace(final, prev)
        os.utime(prev)
    os.replace(tmp, final)
    for n in os.listdir(FAST):
        q = os.path.join(FAST, n)
        if n.startswith(f"{idx}.v") and q != prev and time.time() - os.path.getmtime(q) > KEEP_OLD:
            shutil.rmtree(q, ignore_errors=True)
    log(f"{idx}: fast copy of the {b} build ready ({time.monotonic() - t0:.0f} s)")
    return True


def version_dir(root, idx, built_at):
    """the folder of one build of an index: a replaced copy kept for the backtests that started on it, else the current one"""
    old = os.path.join(root, f"{idx}.v{version_tag(built_at)}")
    return old if built_at and os.path.isdir(old) else os.path.join(root, idx)


def pack(arr):
    """float32 → byte-shuffled (the 4 bytes of every number grouped) → zstd: prices change little minute to minute, so it shrinks well"""
    b = np.ascontiguousarray(arr, dtype=np.float32)
    return zstd.ZstdCompressor(level=3).compress(b.view(np.uint8).reshape(-1, 4).T.tobytes())


def unpack(blob, shape):
    raw = zstd.ZstdDecompressor().decompress(blob)
    return np.ascontiguousarray(np.frombuffer(raw, np.uint8).reshape(4, -1).T).view(np.float32).reshape(shape)


# Format 2 (2026-12-12, owner: "very limited space … the best optimized … no sacrifice on quality, not even 0.001 %"): the day folders no
# longer repeat the price line / futures / meta (the yearly file held them already — a stock was 128 MB, 74 MB of it those copies in ~6,600
# tiny files), and the yearly arrays are packed like the option chains (byte shuffle + zstd: bit-exact, 2.3 – 5.5× smaller, ~0.1 s to read a
# year). A day folder now exists only for its option chains. Format 1 builds stay readable everywhere; `compact` turns one into format 2.
FORMAT = 2


def write_year(path, days, spot, fut):
    np.savez(path, days=np.array(days), spot_z=np.frombuffer(pack(spot), np.uint8), fut_z=np.frombuffer(pack(fut), np.uint8),
             spot_shape=np.array(spot.shape, np.int64), fut_shape=np.array(fut.shape, np.int64))


def read_year(path):
    """(days, spot (n, N, 5), fut (n, 2, N, 6)) of one yearly file — format 2 (packed) or 1 (plain)"""
    with np.load(path) as z:                                      # closed at once (Windows cannot swap a folder a reader holds open)
        if "spot_z" in z.files:
            return (z["days"], unpack(z["spot_z"].tobytes(), tuple(int(x) for x in z["spot_shape"])),
                    unpack(z["fut_z"].tobytes(), tuple(int(x) for x in z["fut_shape"])))
        return z["days"], z["spot"], z["fut"]


def _slots(ts, open_s=OPEN_S):
    """epoch seconds → (IST day number, minute of the session 0 … 374) — open_s: the market's opening second (MCX: 09:00)"""
    local = ts.astype(np.int64) + IST_S
    if open_s == session.DELTA["open_min"] * 60:                  # Delta's 24 hours: 17:30 … 17:29 belong to the day they end on
        local = local - open_s + 86400
        return local // 86400, local % 86400 // 60
    return local // 86400, (local % 86400 - open_s) // 60


def ffill(grid, close_i, price_fields, vol_i=None, carry=()):
    """fill missing minutes (NaN close) along the minute axis (-2) from the previous minute's close; the leading ones stay NaN.
    carry = fields that keep their own last value (open interest)"""
    valid = ~np.isnan(grid[..., close_i])
    pos = np.where(valid, np.arange(grid.shape[-2]), 0)
    np.maximum.accumulate(pos, axis=-1, out=pos)
    src_close = np.take_along_axis(grid[..., close_i], pos, axis=-1)
    started = np.maximum.accumulate(valid, axis=-1)
    fill = started & ~valid
    for f in carry:
        grid[..., f] = np.where(fill, np.take_along_axis(grid[..., f], pos, axis=-1), grid[..., f])
    for f in (*price_fields, close_i):
        grid[..., f] = np.where(fill, src_close, grid[..., f])
    if vol_i is not None:
        grid[..., vol_i] = np.where(fill, 0, grid[..., vol_i])
    return grid


def _cols(con, path):
    return {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()}


KINDS = ("current_week", "next_week", "current_month", "next_month")


def day_kinds(m):
    """which expiry choices a day can trade (the engine's Market.expiry rule): any expiry for the weeks, monthly ones for the months"""
    exps = sorted(m["opt"])
    monthly = [e for e in exps if m["opt"][e]["monthly"]]
    return {"current_week": len(exps) > 0, "next_week": len(exps) > 1, "current_month": len(monthly) > 0, "next_month": len(monthly) > 1}


def _load(con, files, cols, where=""):
    q = f"SELECT {cols} FROM read_parquet({json.dumps(files)}, union_by_name=true) {where}"
    return con.execute(q).fetchnumpy()


# splits and bonuses (owner 2026-11-24: Fyers keeps old stock prices as they were — RELIANCE jumps at its 1:1 bonus of 28 Oct 2024): a
# stock's overnight gap to a standard ratio is taken as one — the price after ÷ before: ½ a 1:1 bonus or 1-for-2 split, ⅓, ¼, ⅕, ⅒, ⅔ a 1:2
# bonus, ⅖ … — when the whole day stays at that level too. Smaller ones (1:3 bonus ¾, 1:4 ⅘) are not told apart from a real fall: the
# admin adds them by hand (lens_corp_actions). Every price before an ex-date is multiplied by the ratios of the ex-dates after it, the volume
# and the open interest divided by them; an index is never adjusted.
SPLIT_RATIOS = (1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10, 2 / 3, 2 / 5, 1 / 20)


def detect_actions(days, spot, tol=0.035):
    """[(ex-date, ratio)] from the day blocks of a stock: the open against the day before's close, and the day's middle close against the
    day before's middle close, both within tol of one standard ratio"""
    out = []
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            mid = np.nanmedian(spot[..., 3], axis=1)
    for i in range(1, len(days)):
        c = spot[i - 1, :, 3]
        c = c[~np.isnan(c)]
        o = spot[i, :, 0]
        o = o[~np.isnan(o)]
        if not len(c) or not len(o) or not (mid[i] > 0 and mid[i - 1] > 0):
            continue
        g, m = float(o[0]) / float(c[-1]), float(mid[i]) / float(mid[i - 1])
        for r in SPLIT_RATIOS:
            if abs(g / r - 1) < tol and abs(m / r - 1) < 2 * tol:
                out.append((days[i], round(r, 6)))
                break
    return out


def _swap(src, dst, log=print, wait=3600):
    """rename a blocks folder; on Windows a folder cannot be renamed while a running backtest holds one of its files open (owner
    2026-11-25: NIFTY's rebuild failed "Permission denied" during an optimization) — tried again every 15 s, up to an hour"""
    t0 = time.monotonic()
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() - t0 > wait:
                raise
            log(f"{os.path.basename(src)}: a running backtest still reads it — trying again in 15 s")
            time.sleep(15)


def _prev_build(root, idx, width, step):
    """the current format-2 build of a script, for an incremental build: its build start time, each day's price line and meta (None: rebuild
    in full — no build, an older format, another strike band / step)"""
    base = os.path.join(root, idx)
    try:
        with open(os.path.join(base, "summary.json")) as fh:
            s = json.load(fh)
    except (OSError, ValueError):
        return None
    if s.get("format", 1) < FORMAT or not s.get("built_ts") or s.get("width") != width or s.get("step") != step:
        return None
    spot, meta = {}, {}
    yd = os.path.join(base, "_year")
    for f in sorted(x for x in os.listdir(yd) if x.endswith(".npz")) if os.path.isdir(yd) else []:
        ds, S, _ = read_year(os.path.join(yd, f))
        with open(os.path.join(yd, f[:-4] + ".json")) as fh:
            ms = json.load(fh)
        for j, d in enumerate(ds):
            spot[str(d)], meta[str(d)] = S[j], ms[j]
    return {"ts": float(s["built_ts"]), "base": base, "spot": spot, "meta": meta, "actions": s.get("corp_actions") or []}


def _reuse(src, dst):
    """a chain file of the previous build into the new one: a hard link (no copy, no space), else a copy"""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def build(idx, width=25, log=print, root=None, actions=None, keep_old=True, incremental=False):
    """rebuild every day block of one index from the downloaded files; returns a summary. actions = the admin's corporate actions of a
    stock ([{"ex_date", "ratio", "on"}]); detected ones not in it are applied too and reported (summary["detected"]).
    incremental (2026-12-12, the server's one core rebuilt every script in full each evening): the price line, futures, splits and the
    monthly / weekly labels are worked out in full (cheap); an option expiry whose market file has not changed since the last build and none
    of whose days' prices changed keeps that build's chain files as they are (linked, not copied) — the exact files a full build writes
    (incr_unit.py checks it bit for bit). A changed split / bonus, another band or an older format → a full build."""
    t0 = time.monotonic()
    t_start = time.time()
    root = root or BLOCKS
    step = fy.INDICES[idx]["step"]
    prev = _prev_build(root, idx, width, step) if incremental else None
    n_reused = n_redone = 0
    ses = session.of(idx)                                       # the market's day (round 58: a commodity 09:00 – 23:54, 895 minutes)
    N, open_s, mcx = ses["n"], ses["open_min"] * 60, ses is session.MCX
    src = os.path.join(MARKET, "futures" if mcx else "spot", idx)
    spot_files = sorted(os.path.join(src, f) for f in os.listdir(src) if f.endswith(".parquet")) if os.path.isdir(src) else []
    if not spot_files:                                          # nothing stored (or deleted in the data console): no blocks either
        shutil.rmtree(os.path.join(root, idx), ignore_errors=True)
        raise ValueError(f"No {'futures' if mcx else 'index minute'} data for {idx} — load it first (Fyers Data Lab → Data console)")
    tmp = os.path.join(root, f"{idx}.building")
    shutil.rmtree(tmp, ignore_errors=True)
    con = duck()
    try:
        if mcx:
            # ── a commodity has no index: its trading days and its price line come from its futures — each day the nearest contract
            # that traded (written from the farthest to the nearest, so the nearest stays) ──
            per = []
            for path in spot_files:
                try:
                    expiry = date.fromisoformat(os.path.basename(path)[:10])
                except ValueError:
                    continue
                b = _load(con, [path], "ts, open, high, low, close, coalesce(volume, 0) AS volume")
                fd, fm = _slots(b["ts"], open_s)
                ok_ = (fm >= 0) & (fm < N) & (fd <= (expiry - EPOCH).days)
                per.append((expiry, fd[ok_], fm[ok_], {k: b[k][ok_] for k in ("open", "high", "low", "close", "volume")}))
            days_n = np.unique(np.concatenate([x[1] for x in per])) if per else np.zeros(0, np.int64)
            D = len(days_n)
            if not D:
                raise ValueError(f"No futures minutes for {idx} in its trading hours")
            pos = {int(d): i for i, d in enumerate(days_n)}
            spot = np.full((D, N, 5), np.nan, np.float32)
            for expiry, fd, fm, vals in sorted(per, key=lambda x: x[0], reverse=True):
                for dn in np.unique(fd):
                    sel = fd == dn
                    g = np.full((N, 5), np.nan, np.float32)
                    for f, k in enumerate(("open", "high", "low", "close", "volume")):
                        g[fm[sel], f] = vals[k][sel]
                    ffill(g, 3, (0, 1, 2), 4)
                    spot[pos[int(dn)]] = g
            del per
        else:
            # ── the index: the trading days come from it ──
            a = _load(con, spot_files, "ts, open, high, low, close, coalesce(volume, 0) AS volume")
            dnum, mins = _slots(a["ts"], open_s)
            ok = (mins >= 0) & (mins < N)
            days_n = np.unique(dnum[ok])
            D = len(days_n)
            pos = {int(d): i for i, d in enumerate(days_n)}
            spot = np.full((D, N, 5), np.nan, np.float32)
            di = np.searchsorted(days_n, dnum[ok])
            for f, k in enumerate(("open", "high", "low", "close", "volume")):
                spot[di, mins[ok], f] = a[k][ok]
            ffill(spot, 3, (0, 1, 2), 4)
        lo, hi = np.nanmin(spot[..., 2], axis=1), np.nanmax(spot[..., 1], axis=1)
        days = [EPOCH + timedelta(days=int(x)) for x in days_n]
        meta = [{"day": d.isoformat(), "fut": [], "opt": {}} for d in days]
        futs = [[] for _ in days]
        log(f"{idx}: {D} trading days of index minutes")

        # ── futures: one file per contract, named by its expiry (older files: by symbol — their last trading day is the expiry) ──
        fdir = os.path.join(MARKET, "futures", idx)
        fut_exps = set()
        for name in sorted(os.listdir(fdir)) if os.path.isdir(fdir) else []:
            if not name.endswith(".parquet"):
                continue
            path = os.path.join(fdir, name)
            cols = _cols(con, path)
            b = _load(con, [path], "ts, open, high, low, close, coalesce(volume, 0) AS volume, " + ("oi" if "oi" in cols else "NULL::BIGINT AS oi"))
            fd, fm = _slots(b["ts"], open_s)
            okf = (fm >= 0) & (fm < N)
            if not okf.any():
                continue
            try:
                expiry = date.fromisoformat(name[:10])
            except ValueError:
                expiry = EPOCH + timedelta(days=int(fd[okf].max()))
            fut_exps.add(expiry)
            for dn in np.unique(fd[okf]):
                i = pos.get(int(dn))
                if i is None:
                    continue
                sel = okf & (fd == dn)
                g = np.full((N, 6), np.nan, np.float32)
                for f, k in enumerate(("open", "high", "low", "close", "volume", "oi")):
                    g[fm[sel], f] = b[k][sel]
                ffill(g, 3, (0, 1, 2), 4, carry=(5,))
                futs[i].append((expiry, g))
        # ── a stock: its splits and bonuses — prices before each ex-date × the ratios after it (an index never) ──
        detected, applied = [], []
        if fy.INDICES.get(idx, {}).get("grp") in ("fno", "spot"):
            known = {date.fromisoformat(str(a["ex_date"])[:10]): a for a in actions or []}
            detected = [(d, r) for d, r in detect_actions(days, spot) if d not in known]
            applied = sorted([(date.fromisoformat(str(a["ex_date"])[:10]), float(a["ratio"])) for a in actions or [] if a.get("on", True)] + detected)
            if applied:
                factor = np.ones(D)
                for d_, r in applied:
                    factor[[k for k, d in enumerate(days) if d < d_]] *= r
                adj = factor != 1
                spot[adj, :, :4] *= factor[adj, None, None]
                spot[adj, :, 4] /= factor[adj, None]
                for k in np.flatnonzero(adj):
                    for _, g in futs[k]:
                        g[:, :4] *= factor[k]
                        g[:, 4:] /= factor[k]
                lo, hi = np.nanmin(spot[..., 2], axis=1), np.nanmax(spot[..., 1], axis=1)
                log(f"{idx}: adjusted for {len(applied)} split / bonus ex-date(s): " + ", ".join(f"{d} ×{r:g}" for d, r in applied))
        if prev is not None and [[d.isoformat(), r] for d, r in applied] != prev["actions"]:
            prev = None                                           # the splits / bonuses changed: every earlier day moves — a full build
        redo = set()                                              # days whose chains must be worked out again (new, or their prices changed)
        if prev is not None:
            for i, d in enumerate(days):
                ps = prev["spot"].get(d.isoformat())
                if ps is None or ps.shape != spot[i].shape or not np.array_equal(ps.view(np.uint32), spot[i].view(np.uint32)):
                    redo.add(i)
        # ── options: one packed file per expiry; monthly = a futures expiry (or, for a month without futures data, its last expiry) ──
        odir = os.path.join(MARKET, "options", idx)
        exps = sorted(date.fromisoformat(f[:10]) for f in os.listdir(odir) if f.endswith(".parquet")) if os.path.isdir(odir) else []
        last_of_month = {}
        for e in exps:
            last_of_month[(e.year, e.month)] = max(e, last_of_month.get((e.year, e.month), e))
        fut_months, mflag = {(e.year, e.month) for e in fut_exps}, {}
        for n_e, e in enumerate(exps):
            path = os.path.join(odir, f"{e.isoformat()}.parquet")
            monthly = mflag[e] = True if mcx else False if ses is session.DELTA else e in fut_exps if (e.year, e.month) in fut_months else last_of_month[(e.year, e.month)] == e
            ocols = _cols(con, path)
            extra = ", " + ("coalesce(volume, 0) AS volume" if "volume" in ocols else "0::BIGINT AS volume") + ", " + ("oi" if "oi" in ocols else "NULL::BIGINT AS oi")
            first = con.execute(f"SELECT min(ts), max(ts) FROM read_parquet('{path}')").fetchone()
            if not first[0]:
                continue
            d_first, _ = _slots(np.array([first[0]]), open_s); d_last, _ = _slots(np.array([first[1]]), open_s)
            if prev is not None and os.stat(path).st_mtime < prev["ts"] \
                    and not any(int(d_first[0]) <= int(days_n[i]) <= int(d_last[0]) for i in redo):
                ek = e.isoformat()                                # unchanged since the last build: its chain files as they are
                for i in range(int(np.searchsorted(days_n, int(d_first[0]))), int(np.searchsorted(days_n, int(d_last[0]), "right"))):
                    pe = (prev["meta"].get(days[i].isoformat()) or {}).get("opt", {}).get(ek)
                    if pe is None:
                        continue
                    dp = os.path.join(tmp, str(days[i].year), days[i].isoformat())
                    os.makedirs(dp, exist_ok=True)
                    _reuse(os.path.join(prev["base"], str(days[i].year), days[i].isoformat(), f"opt_{ek}.zst"), os.path.join(dp, f"opt_{ek}.zst"))
                    meta[i]["opt"][ek] = {"strikes": pe["strikes"], "monthly": monthly, "shape": pe["shape"]}
                n_reused += 1
                continue
            n_redone += 1
            chunk = int(d_first[0])
            while chunk <= int(d_last[0]):                                         # 10 days at a time: little memory
                c_end = chunk + 10
                t_a, t_b = chunk * 86400 - IST_S, c_end * 86400 - IST_S
                o = _load(con, [path], "strike, (cp = 'CE')::TINYINT AS ce, ts, open, high, low, close" + extra, f"WHERE ts >= {t_a} AND ts < {t_b}")
                if len(o["ts"]):
                    od, om = _slots(o["ts"], open_s)
                    oko = (om >= 0) & (om < N)
                    for dn in np.unique(od[oko]):
                        i = pos.get(int(dn))
                        if i is None:
                            continue
                        sel = oko & (od == dn)
                        ks = o["strike"][sel]
                        band = (ks >= lo[i] - width * step) & (ks <= hi[i] + width * step)
                        strikes = np.unique(ks[band])
                        if not len(strikes):
                            continue
                        sel_idx = np.flatnonzero(sel)[band]
                        si = np.searchsorted(strikes, o["strike"][sel_idx])
                        ci = 1 - o["ce"][sel_idx].astype(np.int64)                 # 0 = CE, 1 = PE
                        g = np.full((len(strikes), 2, N, 6), np.nan, np.float32)
                        for f, k in enumerate(("open", "high", "low", "close", "volume", "oi")):
                            g[si, ci, om[sel_idx], f] = o[k][sel_idx]
                        ffill(g, 3, (0, 1, 2), 4, carry=(5,))
                        dp = os.path.join(tmp, str(days[i].year), days[i].isoformat())
                        os.makedirs(dp, exist_ok=True)
                        with open(os.path.join(dp, f"opt_{e.isoformat()}.zst"), "wb") as fh:
                            fh.write(pack(g))
                        meta[i]["opt"][e.isoformat()] = {"strikes": [int(x) if float(x).is_integer() else float(x) for x in strikes],
                                                         "monthly": monthly, "shape": list(g.shape)}
                chunk = c_end
            if n_e % 20 == 0:
                log(f"{idx}: options {n_e + 1}/{len(exps)} expiries")
        # ── write the days ──
        size = 0
        for i, d in enumerate(days):                              # format 2: the day's futures list goes into the yearly metas only
            fl = sorted((x for x in futs[i] if x[0] >= d), key=lambda x: x[0])
            meta[i]["fut"] = [x[0].isoformat() for x in fl]
        yd = os.path.join(tmp, "_year")
        os.makedirs(yd, exist_ok=True)
        for y in sorted({d.year for d in days}):
            ix = [i for i, d in enumerate(days) if d.year == y]
            fut2 = np.full((len(ix), 2, N, 6), np.nan, np.float32)
            for j, i in enumerate(ix):
                fl = sorted((x for x in futs[i] if x[0] >= days[i]), key=lambda x: x[0])
                for k in range(min(2, len(fl))):
                    fut2[j, k] = fl[k][1]
            write_year(os.path.join(yd, f"{y}.npz"), [days[i].isoformat() for i in ix], spot[ix], fut2)
            with open(os.path.join(yd, f"{y}.json"), "w") as fh:
                json.dump([meta[i] for i in ix], fh, separators=(",", ":"))
        for r, _, files in os.walk(tmp):
            size += sum(os.path.getsize(os.path.join(r, f)) for f in files)
        # the builder offers an expiry choice only where it exists: the days each one can be traded (no weekly expiries stored → none)
        n_weekly = sum(1 for v in mflag.values() if not v)
        kinds = {}
        for k in KINDS:
            ds = [days[i].isoformat() for i, m in enumerate(meta) if day_kinds(m)[k] and (n_weekly or not k.endswith("week"))]
            kinds[k] = {"days": len(ds), "first": ds[0] if ds else None, "last": ds[-1] if ds else None}
        opt_days = [days[i].isoformat() for i, m in enumerate(meta) if m["opt"]]
        summary = {"idx": idx, "days": D, "first": days[0].isoformat(), "last": days[-1].isoformat(), "bytes": size, "width": width,
                   "minutes": N, "open": ses["open"], "market": ses["kind"],
                   "dates": [d.isoformat() for d in days],
                   "with_options": sum(1 for m in meta if m["opt"]), "with_futures": sum(1 for m in meta if m["fut"]),
                   "weekly": n_weekly, "monthly": len(exps) - n_weekly, "kinds": kinds,
                   "opt_first": opt_days[0] if opt_days else None, "opt_last": opt_days[-1] if opt_days else None,
                   "built_at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.monotonic() - t0, 1), "format": FORMAT,
                   "built_ts": t_start, "step": step, "incremental": bool(prev is not None), "expiries_reused": n_reused, "expiries_built": n_redone,
                   "corp_actions": [[d.isoformat(), r] for d, r in applied], "detected": [[d.isoformat(), r] for d, r in detected]}
        with open(os.path.join(tmp, "summary.json"), "w") as fh:
            json.dump(summary, fh)
    finally:
        con.close()
    final, prev = os.path.join(root, idx), None
    if os.path.isdir(final):
        try:
            with open(os.path.join(final, "summary.json")) as fh:
                was = json.load(fh).get("built_at")
        except (OSError, ValueError):
            was = None
        prev = os.path.join(root, f"{idx}.v{version_tag(was) or int(time.time())}")
        shutil.rmtree(prev, ignore_errors=True)
        _swap(final, prev, log)
        os.utime(prev)                                            # kept from now: KEEP_OLD counts from the swap
    _swap(tmp, final, log)
    if prev and not keep_old:                                     # 2026-12-11 (the server's disk filled: every stock built twice, each old copy
        shutil.rmtree(prev, ignore_errors=True)                   # kept 3 h): no backtest is running → nothing can read it → gone at once
        prev = None
    for n in os.listdir(root):                                    # replaced copies no backtest can still be reading
        p = os.path.join(root, n)
        if (n.startswith(f"{idx}.v") or n == f"{idx}.old") and p != prev and time.time() - os.path.getmtime(p) > KEEP_OLD:
            shutil.rmtree(p, ignore_errors=True)
    log(f"{idx}: blocks ready — {summary['days']} days, {summary['bytes'] / 1e6:.1f} MB, {summary['seconds']} s"
        + (f" (incremental: {n_reused} expiries kept, {n_redone} built)" if summary.get("incremental") else ""))
    return summary


_DATES, _SUM = {}, {}


def _summary(idx, root=None):
    """(the script's summary without its list of days, that list) — read again only when summary.json changes (owner 2026-11-25: with
    ~225 scripts built, every script read all 225 summaries again — Lens's builder and dashboard waited ~2 minutes)"""
    p = os.path.join(root or BLOCKS, idx, "summary.json")
    try:
        mt = os.stat(p).st_mtime_ns
    except OSError:
        return None
    hit = _SUM.get(p)
    if not hit or hit[0] != mt:
        with open(p) as fh:
            s = json.load(fh)
        hit = _SUM[p] = (mt, {k: v for k, v in s.items() if k != "dates"}, s.get("dates"))
    return hit[1], hit[2]


def trading_days(idx, root=None):
    """the index's stored trading days (oldest first) — from its summary, or for blocks built before the list was kept, from the yearly files"""
    h = _summary(idx, root)
    if not h:
        return []
    if h[1]:
        return h[1]
    key = (root or BLOCKS, idx, h[0].get("built_at"))
    if key not in _DATES:
        d, yd = [], os.path.join(root or BLOCKS, idx, "_year")
        for f in sorted(os.listdir(yd)) if os.path.isdir(yd) else []:
            if f.endswith(".npz"):
                d += [str(x) for x in np.load(os.path.join(yd, f))["days"]]
        _DATES[key] = d
    return _DATES[key]


def summaries(root=None):
    """each built script's summary (its list of trading days left out — trading_days)"""
    out = {}
    for idx in fy.INDICES:
        h = _summary(idx, root)
        if h:
            out[idx] = dict(h[0])
    return out


def compact(idx, root=None, log=print):
    """a format-1 build → format 2 in place, without reading the market files again: each yearly file is checked against every day's own
    files (price line, the two nearest futures — the only ones the engine reads —, the meta) bit for bit, written packed, read back and
    checked again, swapped in; only then are the day copies deleted. Any difference → nothing changes for that script (it says why)."""
    base = os.path.join(root or BLOCKS, idx)
    sp = os.path.join(base, "summary.json")
    if os.path.isdir(base + ".building"):
        return "being built now — skipped"
    try:
        with open(sp) as fh:
            summ = json.load(fh)
    except (OSError, ValueError):
        return "no summary — skipped"
    if summ.get("format", 1) >= FORMAT:
        return "already compact"
    yd = os.path.join(base, "_year")
    for f in os.listdir(yd) if os.path.isdir(yd) else []:          # a run stopped half-way leaves its packed copy being written: away
        if f.endswith(".new.npz"):
            os.remove(os.path.join(yd, f))
    ys = sorted(f for f in os.listdir(yd) if f.endswith(".npz")) if os.path.isdir(yd) else []
    if not ys:
        return "no yearly files — rebuild it instead"
    same = lambda a, b: a.shape == b.shape and np.array_equal(a.view(np.uint32), b.view(np.uint32))
    seen, new = set(), {}
    for f in ys:
        with np.load(os.path.join(yd, f)) as z:
            packed = "spot_z" in z.files
        if packed:                                                # already swapped in by a run stopped later (its checks passed then)
            seen |= {str(x) for x in read_year(os.path.join(yd, f))[0]}
            continue
        days, S, F = read_year(os.path.join(yd, f))
        with open(os.path.join(yd, f[:-4] + ".json")) as fh:
            metas = json.load(fh)
        for j, ds in enumerate(days):
            p = os.path.join(base, str(ds)[:4], str(ds))
            try:
                if not same(np.load(os.path.join(p, "spot.npy")), S[j]):
                    return f"{ds}: the price line differs from the yearly file — left as it is"
                fd = np.load(os.path.join(p, "fut.npy"))
                for k in range(2):
                    if k < len(fd) and not same(fd[k], F[j, k]) or k >= len(fd) and not np.isnan(F[j, k]).all():
                        return f"{ds}: futures {k + 1} differ from the yearly file — left as it is"
                with open(os.path.join(p, "meta.json")) as fh:
                    if json.load(fh) != metas[j]:
                        return f"{ds}: the meta differs from the yearly file — left as it is"
            except OSError as e:
                return f"{ds}: {e.__class__.__name__} reading the day files — left as it is"
            seen.add(str(ds))
        tmpf = os.path.join(yd, f + ".new.npz")
        write_year(tmpf, [str(x) for x in days], S, F)
        d2, S2, F2 = read_year(tmpf)
        if list(map(str, d2)) != list(map(str, days)) or not same(S2, S) or not same(F2, F):
            os.remove(tmpf)
            return f"{f}: the packed copy did not read back the same — left as it is"
        new[f] = tmpf
    if set(summ.get("dates") or seen) != seen:
        for t in new.values():
            os.remove(t)
        return "the yearly files do not cover every stored day — left as it is"
    for f, t in new.items():                                      # every check passed: the packed yearly files in, the day copies out
        os.replace(t, os.path.join(yd, f))
    for y in sorted(n for n in os.listdir(base) if n.isdigit()):
        for d in os.listdir(os.path.join(base, y)):
            p = os.path.join(base, y, d)
            for n in ("spot.npy", "fut.npy", "meta.json"):
                try:
                    os.remove(os.path.join(p, n))
                except FileNotFoundError:
                    pass
            if not os.listdir(p):
                os.rmdir(p)
        if not os.listdir(os.path.join(base, y)):
            os.rmdir(os.path.join(base, y))
    was = summ.get("bytes")
    summ["format"] = FORMAT
    summ["bytes"] = sum(os.path.getsize(os.path.join(r, n)) for r, _, fs in os.walk(base) for n in fs if n != "summary.json")
    with open(sp + ".new", "w") as fh:
        json.dump(summ, fh)
    os.replace(sp + ".new", sp)
    _SUM.pop(sp, None)
    log(f"{idx}: compact — {(was or 0) / 1e6:.0f} MB → {summ['bytes'] / 1e6:.0f} MB")
    return f"{(was or 0) / 1e6:.0f} MB → {summ['bytes'] / 1e6:.0f} MB"


if __name__ == "__main__":                                        # docker compose exec lens-engine python -m app.blocks compact [SCRIPT …]
    import sys
    if len(sys.argv) >= 2 and sys.argv[1] == "compact":
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"]) as _c:
            from psycopg.rows import dict_row
            _c.row_factory = dict_row
            fy.load_scripts(_c)
        names = sys.argv[2:] or sorted(n for n in os.listdir(BLOCKS) if os.path.isfile(os.path.join(BLOCKS, n, "summary.json"))
                                       and ".v" not in n and not n.endswith((".building", ".old")))     # (old copies are deleted, not converted)
        for r_ in [BLOCKS] + ([FAST] if FAST and os.path.isdir(FAST) else []):
            for n in names:
                if os.path.isdir(os.path.join(r_, n)):
                    print(f"{r_}/{n}: {compact(n, r_, log=lambda m: None)}", flush=True)
