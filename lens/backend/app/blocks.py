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
FAST_IDX = ("NIFTY", "BANKNIFTY", "SENSEX", "GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM")   # (+ the owner's commodities, round 58)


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


def _slots(ts, open_s=OPEN_S):
    """epoch seconds → (IST day number, minute of the session 0 … 374) — open_s: the market's opening second (MCX: 09:00)"""
    local = ts.astype(np.int64) + IST_S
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


def build(idx, width=25, log=print, root=None, actions=None):
    """rebuild every day block of one index from the downloaded files; returns a summary. actions = the admin's corporate actions of a
    stock ([{"ex_date", "ratio", "on"}]); detected ones not in it are applied too and reported (summary["detected"])"""
    t0 = time.monotonic()
    root = root or BLOCKS
    step = fy.INDICES[idx]["step"]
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
        # ── options: one packed file per expiry; monthly = a futures expiry (or, for a month without futures data, its last expiry) ──
        odir = os.path.join(MARKET, "options", idx)
        exps = sorted(date.fromisoformat(f[:10]) for f in os.listdir(odir) if f.endswith(".parquet")) if os.path.isdir(odir) else []
        last_of_month = {}
        for e in exps:
            last_of_month[(e.year, e.month)] = max(e, last_of_month.get((e.year, e.month), e))
        fut_months, mflag = {(e.year, e.month) for e in fut_exps}, {}
        for n_e, e in enumerate(exps):
            path = os.path.join(odir, f"{e.isoformat()}.parquet")
            monthly = mflag[e] = True if mcx else e in fut_exps if (e.year, e.month) in fut_months else last_of_month[(e.year, e.month)] == e
            ocols = _cols(con, path)
            extra = ", " + ("coalesce(volume, 0) AS volume" if "volume" in ocols else "0::BIGINT AS volume") + ", " + ("oi" if "oi" in ocols else "NULL::BIGINT AS oi")
            first = con.execute(f"SELECT min(ts), max(ts) FROM read_parquet('{path}')").fetchone()
            if not first[0]:
                continue
            d_first, _ = _slots(np.array([first[0]]), open_s); d_last, _ = _slots(np.array([first[1]]), open_s)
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
        for i, d in enumerate(days):
            dp = os.path.join(tmp, str(d.year), d.isoformat())
            os.makedirs(dp, exist_ok=True)
            np.save(os.path.join(dp, "spot.npy"), spot[i])
            fl = sorted((x for x in futs[i] if x[0] >= d), key=lambda x: x[0])
            meta[i]["fut"] = [x[0].isoformat() for x in fl]
            np.save(os.path.join(dp, "fut.npy"), np.stack([x[1] for x in fl]) if fl else np.zeros((0, N, 6), np.float32))
            with open(os.path.join(dp, "meta.json"), "w") as fh:
                json.dump(meta[i], fh, separators=(",", ":"))
        yd = os.path.join(tmp, "_year")
        os.makedirs(yd, exist_ok=True)
        for y in sorted({d.year for d in days}):
            ix = [i for i, d in enumerate(days) if d.year == y]
            fut2 = np.full((len(ix), 2, N, 6), np.nan, np.float32)
            for j, i in enumerate(ix):
                fl = sorted((x for x in futs[i] if x[0] >= days[i]), key=lambda x: x[0])
                for k in range(min(2, len(fl))):
                    fut2[j, k] = fl[k][1]
            np.savez(os.path.join(yd, f"{y}.npz"), days=np.array([days[i].isoformat() for i in ix]), spot=spot[ix], fut=fut2)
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
                   "built_at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.monotonic() - t0, 1),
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
    for n in os.listdir(root):                                    # replaced copies no backtest can still be reading
        p = os.path.join(root, n)
        if (n.startswith(f"{idx}.v") or n == f"{idx}.old") and p != prev and time.time() - os.path.getmtime(p) > KEEP_OLD:
            shutil.rmtree(p, ignore_errors=True)
    log(f"{idx}: blocks ready — {summary['days']} days, {summary['bytes'] / 1e6:.1f} MB, {summary['seconds']} s")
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
