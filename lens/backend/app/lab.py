"""Fyers Data Lab (Phase 3): the probes (what the API really gives), the resumable bulk download and the data checks.

Storage — market data is never put in PostgreSQL. Candles go to Parquet files (zstd, 4-byte prices, epoch-second int32 timestamps),
written and read by DuckDB (embedded, memory_limit 256 MB, 1 thread): small files, fast scans, little RAM.
    {MARKET}/spot/{INDEX}/{from}_{to}.parquet          index minute candles, ≤100-day pieces
    {MARKET}/futures/{INDEX}/{EXPIRY}.parquet          one file per futures contract (its last ~95 days); a later piece is merged in
    {MARKET}/options/{INDEX}/{EXPIRY}.parquet          one file per expiry: every downloaded strike, CE and PE, sorted
                                                       (pieces first land in {EXPIRY}/_parts; the expiry is packed — merged with what it
                                                       already had — once its pieces are finished)
PostgreSQL keeps only the small things: jobs, the manifest (one row per contract + date range — the download is resumable and never
fetches a finished row again), daily index levels (for "at the money"), expiry lists, probe results and the data checks.

What is planned (owner 2026-11-22): the index from July 2017 (Fyers' first 1-minute data), its futures from the first expired contract
Fyers keeps (Oct 2018; SENSEX Aug 2023), options from 1 Oct 2019 (1 Jan 2020 + 3 months of history), ±20 strikes around the index's range.
A weekly contract is kept for its last 16 days (its own week and the week before, when it is "next week"), a monthly one for its last 66
— so an indicator on the option itself has that contract's earlier minutes. Contracts still trading come from Fyers' public symbol list.
Planning only ever adds the days a series does not have yet, so "bring the data up to a date" (and the nightly update) is the same plan
with a later end date.
"""
import copy
import csv
import hashlib
import json
import os
import re
import resource
import shutil
import tempfile
import threading
import time
import traceback
import urllib.request
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta

import duckdb
import psycopg
from psycopg.rows import dict_row

from . import fyers as fy

MARKET = os.environ.get("MARKET_DIR", "/data/market")
MINUTES_PER_DAY = 375                      # 09:15 – 15:29 IST
CHUNK_DAYS = 100                           # Fyers: at most 100 days of minute candles per request
OPT_FROM = "2019-10-01"                    # owner 2026-11-22: options from 1 Jan 2020, plus 3 months before it as history
WIDTH = 20                                 # owner 2026-11-22: ±20 strikes around the index's range
WINDOW = {"weekly": 16, "monthly": 66}     # days of a contract kept: its own near period and the one before it
FUT_DAYS = 95                              # a futures contract: its last ~3 months (current, next and far month)

SCHEMA = """
CREATE TABLE IF NOT EXISTS fyers_jobs (
    id          BIGSERIAL PRIMARY KEY,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    params      JSONB NOT NULL DEFAULT '{}'::jsonb,
    progress    JSONB NOT NULL DEFAULT '{}'::jsonb,
    message     TEXT NOT NULL DEFAULT '',
    by_admin    TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at  TIMESTAMPTZ,
    ended_at    TIMESTAMPTZ,
    wait_until  TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS fyers_spot_daily (
    idx TEXT NOT NULL, d DATE NOT NULL, open REAL, high REAL, low REAL, close REAL, PRIMARY KEY (idx, d)
);
CREATE TABLE IF NOT EXISTS fyers_expiries (
    idx TEXT NOT NULL, kind TEXT NOT NULL, expiry DATE NOT NULL, contracts JSONB, PRIMARY KEY (idx, kind, expiry)
);
CREATE TABLE IF NOT EXISTS fyers_manifest (
    id          BIGSERIAL PRIMARY KEY,
    kind        TEXT NOT NULL,              -- spot · fut · opt
    idx         TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    expiry      DATE,
    strike      INT,
    cp          TEXT,
    range_from  DATE NOT NULL,
    range_to    DATE NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',   -- pending · running · done · failed · recheck · no_data
    rows        INT NOT NULL DEFAULT 0,
    bytes       BIGINT NOT NULL DEFAULT 0,
    checksum    TEXT NOT NULL DEFAULT '',
    attempts    INT NOT NULL DEFAULT 0,
    last_error  TEXT NOT NULL DEFAULT '',
    path        TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (symbol, range_from, range_to)
);
CREATE INDEX IF NOT EXISTS fyers_manifest_todo ON fyers_manifest (status, kind);
ALTER TABLE fyers_manifest ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'fyers';   -- fyers · dhan · upstox (the others fill only what Fyers lacks)
CREATE TABLE IF NOT EXISTS fyers_depth (
    idx TEXT NOT NULL, kind TEXT NOT NULL, earliest DATE, note TEXT NOT NULL DEFAULT '', checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (idx, kind)
);
CREATE TABLE IF NOT EXISTS fyers_coverage (
    idx TEXT NOT NULL, expiry DATE NOT NULL, weekly BOOLEAN, strikes INT, futures INT, rows INT, missing_pct REAL,
    has_oi BOOLEAN, has_greeks BOOLEAN, note TEXT NOT NULL DEFAULT '', checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (idx, expiry)
);
CREATE TABLE IF NOT EXISTS fyers_quality (
    path TEXT PRIMARY KEY, kind TEXT NOT NULL, idx TEXT NOT NULL, rows BIGINT, days INT, missing_pct REAL, dup_ts BIGINT, bad_ohlc BIGINT,
    nonpos BIGINT, zero_vol_pct REAL, first_ts TIMESTAMPTZ, last_ts TIMESTAMPTZ, checked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


class Stop(Exception):
    """the admin paused or cancelled the job"""


class Refused(RuntimeError):
    """Fyers refused one request (e.g. a date outside the plan's history): that sample is noted, the test goes on"""


def rss_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)       # Linux: KB


def duck():
    con = duckdb.connect(":memory:")
    con.execute("SET memory_limit='256MB'; SET threads=1; SET preserve_insertion_order=false; SET enable_progress_bar=false")
    return con


def d(s):
    return s if isinstance(s, date) else date.fromisoformat(str(s)[:10])


def _date_of(v):
    """an expiry from Fyers: 'YYYY-MM-DD', 'DD-MM-YYYY' or epoch seconds"""
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        return datetime.fromtimestamp(int(v), fy.IST).date()
    s = str(v)[:10]
    if re.match(r"^\d{2}-\d{2}-\d{4}$", s):
        return date(int(s[6:]), int(s[3:5]), int(s[:2]))
    return date.fromisoformat(s)


MON3 = "JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC"


def parse_option(symbol, name):
    """Fyers' option symbols (symbol master, Nov 2026): monthly NSE:BANKNIFTY26NOV74800PE = name · YY · MON · strike · CE/PE;
    weekly NSE:NIFTY26D0824800CE = name · YY · month (1–9, O, N, D) · DD · strike · CE/PE. Returns (strike, cp, monthly) or None."""
    s = symbol.split(":")[-1]
    if not s.startswith(name):
        return None
    rest = s[len(name):]
    m = re.match(rf"^\d{{2}}(?:{MON3})(\d+(?:\.\d+)?)(CE|PE)$", rest)
    if m:
        k = float(m.group(1))
        return (int(k) if k.is_integer() else k), m.group(2), True
    m = re.match(r"^\d{2}[1-9OND]\d{2}(\d+(?:\.\d+)?)(CE|PE)$", rest)
    if m:
        k = float(m.group(1))
        return (int(k) if k.is_integer() else k), m.group(2), False
    return None


def parse_strike(symbol, step, spot, name=None):
    """the strike inside an option symbol: the exact formats first (parse_option); else, of the digits just before CE / PE, the
    trailing part that is a multiple of the strike step and within ±30% of the index level (the date digits come first)"""
    if name:
        o = parse_option(symbol, name)
        if o:
            return o[0], o[1]
    m = re.search(r"(\d+)(CE|PE)$", symbol)
    if not m:
        return None, None
    digits, cp = m.group(1), m.group(2)
    best = None
    for n in range(min(len(digits), 6), 2, -1):
        v = int(digits[-n:])
        if v and v % step == 0 and (not spot or abs(v - spot) <= 0.3 * spot):
            best = v
            break
    return best, cp


# ── writing Parquet (CSV in /tmp → DuckDB → zstd Parquet; never more than one contract in memory) ──
TS_NAMES, NAMES = ("timestamp", "ts", "time", "epoch", "date", "datetime"), {
    "open": ("open", "o"), "high": ("high", "h"), "low": ("low", "l"), "close": ("close", "c"), "volume": ("volume", "v", "vol"),
    "oi": ("oi", "open_interest", "openinterest"), "iv": ("iv", "implied_volatility"), "delta": ("delta",), "gamma": ("gamma",),
    "theta": ("theta",), "vega": ("vega",)}


def _ts(v):
    if isinstance(v, (int, float)):
        return int(v if v < 1e11 else v / 1000)
    return int(datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp())


def write_parquet(path, cols, rows, extra=None):
    """Fyers candles → one Parquet file (atomic). extra = constant columns (strike, cp). Returns (rows, bytes, sha256)."""
    pos = {}
    for i, c in enumerate(cols):
        if c in TS_NAMES and "ts" not in pos:
            pos["ts"] = i
        for k, al in NAMES.items():
            if c in al and k not in pos:
                pos[k] = i
    if "ts" not in pos or "close" not in pos:
        raise ValueError(f"unexpected columns: {cols[:12]}")
    keep = [k for k in ("open", "high", "low", "close", "volume", "oi", "iv", "delta", "gamma", "theta", "vega") if k in pos]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", dir="/tmp") as f:
        w = csv.writer(f)
        for r in rows:
            w.writerow([_ts(r[pos["ts"]])] + [r[pos[k]] if pos[k] < len(r) else "" for k in keep])
        tmp = f.name
    casts = ["CAST(c0 AS INTEGER) AS ts"]
    for i, k in enumerate(keep, 1):
        typ = "BIGINT" if k in ("volume", "oi") else "FLOAT"
        casts.append(f"TRY_CAST(c{i} AS {typ}) AS {k}")
    names = [f"c{i}" for i in range(len(keep) + 1)]
    for k, v in (extra or {}).items():
        casts.append(f"{int(v)}::INTEGER AS {k}" if isinstance(v, int) else f"'{v}'::VARCHAR AS {k}")
    part = path + ".part"
    con = duck()
    try:
        con.execute(f"COPY (SELECT DISTINCT ON (ts) {', '.join(casts)} FROM read_csv('{tmp}', header=false, all_varchar=true, names={names}) ORDER BY ts) "
                    f"TO '{part}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)")
        n = con.execute(f"SELECT count(*) FROM read_parquet('{part}')").fetchone()[0]
    finally:
        con.close()
        os.remove(tmp)
    os.replace(part, path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return n, os.path.getsize(path), h.hexdigest()[:16]


def pack_expiry(idx, expiry):
    """all of one expiry's option contracts → one sorted file (better compression, far fewer files), together with what the expiry's file
    already had (a contract still trading gets new days); the parts are removed"""
    parts = os.path.join(MARKET, "options", idx, expiry.isoformat(), "_parts")
    files = sorted(os.path.join(parts, f) for f in os.listdir(parts) if f.endswith(".parquet")) if os.path.isdir(parts) else []
    if not files:
        return None
    out = os.path.join(MARKET, "options", idx, f"{expiry.isoformat()}.parquet")
    con = duck()
    try:
        src = json.dumps(([out] if os.path.exists(out) else []) + files)
        # a minute both vendors have: Fyers' is kept (Dhan's parts carry src = 1, Fyers' rows none — 2026-12-10, "one data set")
        has_src = any(r[0] == "src" for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({src}, union_by_name=true)").fetchall())
        order = "strike, cp, ts, COALESCE(src, 0)" if has_src else "strike, cp, ts"
        con.execute(f"COPY (SELECT DISTINCT ON (strike, cp, ts) * FROM read_parquet({src}, union_by_name=true) ORDER BY {order}) "
                    f"TO '{out}.part' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)")
    finally:
        con.close()
    os.replace(out + ".part", out)
    shutil.rmtree(os.path.dirname(parts), ignore_errors=True)
    return out


def merge_into(path, new):
    """a later piece of the same contract → added to its file (one row per minute); the piece file is removed"""
    con = duck()
    try:
        has_src = any(r[0] == "src" for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({json.dumps([path, new])}, union_by_name=true)").fetchall())
        con.execute(f"COPY (SELECT DISTINCT ON (ts) * FROM read_parquet({json.dumps([path, new])}, union_by_name=true) "
                    f"ORDER BY ts{', COALESCE(src, 0)' if has_src else ''}) "
                    f"TO '{path}.part' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)")
        n = con.execute(f"SELECT count(*) FROM read_parquet('{path}.part')").fetchone()[0]
    finally:
        con.close()
    os.replace(path + ".part", path)
    os.remove(new)
    return n


# ── jobs ──
SYNC_EVERY = 30 * 60


def blocks_sync(c, after=None):
    """the backtest data follows the downloads by itself (owner 2026-11-24: "make the Lens app and my data always in sync"): when files of an
    index changed after its last build, a build of that index is queued — after every data job, and every 30 minutes while a long download
    runs. The engine builds into a new folder and swaps it in, so backtests keep running meanwhile."""
    try:
        c.rollback()
        if c.execute("SELECT 1 FROM bt_runs WHERE kind = 'blocks' AND status IN ('queued', 'running')").fetchone():
            return
        last = c.execute("SELECT max(created_at) AS t FROM bt_runs WHERE kind = 'blocks' AND status = 'done'").fetchone()["t"]
        if after is None and last and (datetime.now(fy.IST) - last).total_seconds() < SYNC_EVERY:
            return
        rows = c.execute("SELECT DISTINCT idx FROM fyers_manifest WHERE status = 'done' AND (%s::timestamptz IS NULL OR updated_at > %s)", (last, last)).fetchall()
        idxs = sorted(r["idx"] for r in rows)
        if after == "delete":
            idxs = list(fy.INDICES)
        if idxs:
            c.execute("INSERT INTO bt_runs (kind, name, strategy, by_admin) VALUES ('blocks', 'Build data blocks', %s, %s)",
                      (json.dumps({"width": 25, "indices": idxs}), f"after the {after}" if after else "kept in sync"))
        c.commit()
    except Exception:                                            # noqa: BLE001
        traceback.print_exc()
        c.rollback()


def job_check(c, job_id):
    st = c.execute("SELECT status FROM fyers_jobs WHERE id = %s", (job_id,)).fetchone()
    if not st or st["status"] in ("paused", "cancelled"):
        raise Stop(st["status"] if st else "cancelled")


def progress(c, job_id, **kw):
    kw["rss_mb"] = rss_mb()
    c.execute("UPDATE fyers_jobs SET progress = progress || %s::jsonb WHERE id = %s", (json.dumps(kw, default=str), job_id))
    c.commit()


# ── metadata: daily index levels, expiry lists, contract lists ──
def spot_daily(c, f, idx, start, end):
    """daily index candles (normal calls, ≤366 days each) for "at the money" and the strike range — kept in fyers_spot_daily. Older days
    are filled in too (owner 2026-11-24: a load from 2019 after a load from 2026 had no levels before 2026, so its contracts were skipped)."""
    r = c.execute("SELECT min(d) AS lo, max(d) AS hi FROM fyers_spot_daily WHERE idx = %s", (idx,)).fetchone()
    spans = [(start, end)] if not r["lo"] else [(start, min(end, r["lo"] - timedelta(days=1))), (max(start, r["hi"] + timedelta(days=1)), end)]
    for cur, stop in spans:
        while cur <= stop:
            to = min(cur + timedelta(days=365), stop)
            j = f.call("history", "/data/history", {"symbol": fy.INDICES[idx]["spot"], "resolution": "D", "date_format": 1,
                                                    "range_from": cur.isoformat(), "range_to": to.isoformat(), "cont_flag": 1}, symbol=fy.INDICES[idx]["spot"])
            cols, rows = fy._candles(j)
            for row in rows:
                day = datetime.fromtimestamp(_ts(row[0]), fy.IST).date()
                c.execute("INSERT INTO fyers_spot_daily (idx, d, open, high, low, close) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                          (idx, day, row[1], row[2], row[3], row[4]))
            c.commit()
            cur = to + timedelta(days=1)


def is_mcx(idx):
    """a commodity (round 58): no index — its near-month future stands in for it"""
    return (fy.INDICES.get(idx) or {}).get("grp") == "commodity"


def und(idx):
    """the symbol Fyers' expired-data calls take as the underlying: an index's or a stock's spot — a commodity's nearest live future
    (MCX:GOLD26DECFUT; the probe of 2026-11-28: MCX:GOLD and MCX:GOLD-INDEX are refused)"""
    m = fy.INDICES[idx]
    if not is_mcx(idx):
        return m["spot"]
    today = datetime.now(fy.IST).date()
    try:
        futs = sorted((e, s) for e, v in live_contracts(idx).items() for s in v["futures"] if e >= today)
    except OSError:
        futs = []
    return futs[0][1] if futs else m["spot"]


def fut_daily(c, f, idx, start, end):
    """a commodity's daily levels — its near-month future's daily candles (each contract from ~3 months before its expiry; the nearest
    expiry first, so a day keeps its near contract) into fyers_spot_daily: "at the money", the strike range and the trading days come from
    them, as an index's do (round 58)"""
    r = c.execute("SELECT min(d) AS lo, max(d) AS hi FROM fyers_spot_daily WHERE idx = %s", (idx,)).fetchone()
    lo_, hi_ = r["lo"], r["hi"]
    today = datetime.now(fy.IST).date()
    for e in [x["expiry"] for x in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'fut' AND expiry >= %s ORDER BY expiry",
                                               (idx, start)).fetchall()]:
        frm, to = max(start, e - timedelta(days=FUT_DAYS)), min(e, end, today - timedelta(days=1))
        if frm > to or (lo_ and hi_ and lo_ <= frm and to <= hi_):
            continue                                              # its days are known already
        sym = (contracts(c, f, idx, e)["futures"] or [f"MCX:{idx}{e:%y}{e:%b}FUT".upper()])[0]
        expired = e < today
        p = {"symbol": sym, "resolution": "1D" if expired else "D", "date_format": 1, "range_from": frm.isoformat(), "range_to": to.isoformat()}
        j = f.call("historical-data", "/data/history/fno/expired/historical-data", p, symbol=sym, expired=True) if expired else \
            f.call("history", "/data/history", {**p, "cont_flag": 1}, symbol=sym)
        _, rows = fy._candles(j)
        for row in rows:
            day = datetime.fromtimestamp(_ts(row[0]), fy.IST).date()
            if day <= e:
                c.execute("INSERT INTO fyers_spot_daily (idx, d, open, high, low, close) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                          (idx, day, row[1], row[2], row[3], row[4]))
        c.commit()


def expiries(c, f, idx, start, end):
    """the futures and options expiry dates of an index (the expiry-dates address, ≤366 days per request). Fyers refuses an end date of
    today or later ("range_to cannot be current date or a future date", 422 / -50), so the range stops at yesterday."""
    end = min(end, datetime.now(fy.IST).date() - timedelta(days=1))
    cur = start
    while cur <= end:
        to = min(cur + timedelta(days=365), end)
        u = und(idx)
        j = f.call("expiry-dates", "/data/history/fno/expired/expiry-dates", {"symbol": u, "range_from": cur.isoformat(),
                                                                              "range_to": to.isoformat(), "date_format": 1}, symbol=u)
        data = (j or {}).get("data") or {}
        ex = data.get("expiry_dates") or data.get("expiryDates") or data
        for kind, key in (("fut", "futures"), ("opt", "options")):
            for v in (ex.get(key) if isinstance(ex, dict) else None) or []:
                try:
                    c.execute("INSERT INTO fyers_expiries (idx, kind, expiry) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (idx, kind, _date_of(v)))
                except (ValueError, TypeError):
                    pass
        c.commit()
        cur = to + timedelta(days=1)


def repair_list(c, idx, expiry, con_):
    """a contract list Fyers answers short (owner 2026-11-25: "I need 100 % proper data"): SENSEX 24 Sep 2026 lists 12 options and no
    future, yet BSE:SENSEX26SEP75100CE and BSE:SENSEX26SEPFUT have their minutes. When a list has under half the options of the expiries
    around it, the strikes those expiries list are added under this expiry's own name (the prefix of a listed symbol); a month-named list on
    the month's last expiry without a future gets its future (…26SEPFUT). Returns the list (marked "repaired") or the same list."""
    opts = con_.get("options") or []
    if con_.get("repaired") or not opts or idx not in fy.BASE_INDICES:
        return con_
    near = c.execute("SELECT expiry, contracts FROM fyers_expiries WHERE idx = %s AND kind = 'opt' AND contracts IS NOT NULL AND expiry <> %s "
                     "AND expiry BETWEEN %s AND %s ORDER BY abs(expiry - %s::date) LIMIT 6",
                     (idx, expiry, expiry - timedelta(days=45), expiry + timedelta(days=45), expiry)).fetchall()
    counts = sorted(len((r["contracts"] or {}).get("options") or []) for r in near)
    if not counts or len(opts) >= 0.5 * counts[len(counts) // 2]:
        return con_
    name = fy.INDICES[idx]["spot"].split(":")[1].split("-")[0]
    o = parse_option(opts[0], name)
    if not o:
        return con_
    prefix = opts[0][:len(opts[0]) - len(str(o[0])) - 2]
    strikes = {o[0]}
    for r in near[:2]:                                            # the strikes of the two nearest expiries
        for x in (r["contracts"] or {}).get("options") or []:
            p = parse_option(x, name)
            if p:
                strikes.add(p[0])
    have = set(opts)
    out = {**con_, "options": opts + [f"{prefix}{k}{cp}" for k in sorted(strikes) for cp in ("CE", "PE") if f"{prefix}{k}{cp}" not in have],
           "repaired": True}
    if not con_.get("futures") and re.search(rf"\d{{2}}(?:{MON3})$", prefix):
        same_month = [r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'opt' AND date_trunc('month', expiry) = "
                                                       "date_trunc('month', %s::date)", (idx, expiry)).fetchall()]
        if expiry == max(same_month + [expiry]):
            out["futures"] = [f"{prefix}FUT"]
    c.execute("UPDATE fyers_expiries SET contracts = %s WHERE idx = %s AND kind = 'opt' AND expiry = %s", (json.dumps(out), idx, expiry))
    if out.get("futures"):
        c.execute("INSERT INTO fyers_expiries (idx, kind, expiry) VALUES (%s, 'fut', %s) ON CONFLICT DO NOTHING", (idx, expiry))
    c.commit()
    return out


def contracts(c, f, idx, expiry):
    """the contract symbols that expired on a date (futures + options), cached in fyers_expiries.contracts (a short list repaired)"""
    row = c.execute("SELECT contracts FROM fyers_expiries WHERE idx = %s AND kind = 'opt' AND expiry = %s", (idx, expiry)).fetchone()
    if row and row["contracts"] and (row["contracts"].get("options") or row["contracts"].get("futures")):
        return row["contracts"] if is_mcx(idx) else repair_list(c, idx, expiry, row["contracts"])
    u = und(idx)
    j = f.call("underlying-symbols", "/data/history/fno/expired/underlying-symbols", {"symbol": u, "expiry_date": expiry.isoformat()}, symbol=u)
    data = (j or {}).get("data") or {}
    con_ = data.get("contracts") or data
    sym = lambda x: x.get("symbol") if isinstance(x, dict) else str(x)
    out = {"futures": [sym(x) for x in (con_.get("futures") if isinstance(con_, dict) else None) or []],
           "options": [sym(x) for x in (con_.get("options") if isinstance(con_, dict) else None) or []]}
    if out["options"] or out["futures"]:                          # an empty list is asked again next time, never kept
        c.execute("INSERT INTO fyers_expiries (idx, kind, expiry, contracts) VALUES (%s, 'opt', %s, %s) "
                  "ON CONFLICT (idx, kind, expiry) DO UPDATE SET contracts = EXCLUDED.contracts", (idx, expiry, json.dumps(out)))
        c.commit()
        if not is_mcx(idx):
            out = repair_list(c, idx, expiry, out)
    return out


def data_end(now=None):
    """the last day whose minutes are complete: today after 15:45 IST, else yesterday"""
    now = now or datetime.now(fy.IST)
    return now.date() if (now.hour, now.minute) >= (15, 45) else now.date() - timedelta(days=1)


_LIVE, _LIVE_LOCK = {}, threading.Lock()


def live_contracts(idx):
    """the contracts of an index still trading, from Fyers' public symbol list (no sign-in, not counted against the plan):
    {expiry: {"futures": [...], "options": [...]}} — column 8 = expiry (epoch), 9 = the symbol, 13 = the underlying"""
    ex = fy.INDICES[idx]['spot'].split(':')[0]
    key = "MCX_COM" if ex == "MCX" else ex + "_FO"
    with _LIVE_LOCK:
        if key not in _LIVE or time.monotonic() - _LIVE[key][0] > 1800:    # one download for every script of an exchange (2027-01-01: it was one a script)
            with urllib.request.urlopen(urllib.request.Request(f"{fy.SYMBOLS}/{key}.csv", headers={"User-Agent": fy.UA}), timeout=90) as r:
                text = r.read().decode("utf-8", "replace")
            out = {}
            for line in text.splitlines():
                p = line.split(",")
                if len(p) < 14:
                    continue
                try:
                    e = datetime.fromtimestamp(int(float(p[8])), fy.IST).date()
                except ValueError:
                    continue
                slot = out.setdefault(p[13], {}).setdefault(e, {"futures": [], "options": []})
                if p[9].endswith("FUT"):
                    slot["futures"].append(p[9])
                elif parse_option(p[9], p[13]):
                    slot["options"].append(p[9])
            _LIVE[key] = (time.monotonic(), out)
        return _LIVE[key][1].get(idx, {})


def _gaps(rows, frm, to):
    """the parts of [frm, to] that no planned piece covers (rows: range_from / range_to, sorted)"""
    out, cur = [], frm
    for r in rows:
        if r["range_to"] < cur:
            continue
        if r["range_from"] > to:
            break
        if r["range_from"] > cur:
            out.append((cur, min(to, r["range_from"] - timedelta(days=1))))
        cur = max(cur, r["range_to"] + timedelta(days=1))
        if cur > to:
            break
    if cur <= to:
        out.append((cur, to))
    return out


def spot_between(c, idx, frm, to):
    """lowest low, highest high and last close of the index between two dates"""
    r = c.execute("SELECT min(low) AS lo, max(high) AS hi, (array_agg(close ORDER BY d DESC))[1] AS last FROM fyers_spot_daily "
                  "WHERE idx = %s AND d BETWEEN %s AND %s", (idx, frm, to)).fetchone()
    return r if r and r["lo"] else None


def spot_range(c, idx, expiry, days=7):
    """lowest low and highest high of the index in the last `days` trading days up to the expiry"""
    r = c.execute("SELECT min(low) AS lo, max(high) AS hi, (array_agg(close ORDER BY d DESC))[1] AS last FROM "
                  "(SELECT * FROM fyers_spot_daily WHERE idx = %s AND d <= %s ORDER BY d DESC LIMIT %s) x", (idx, expiry, days)).fetchone()
    return r if r and r["lo"] else None


def candles(f, kind, symbol, frm, to, expired):
    """one request: minute candles of one symbol between two dates"""
    if kind == "spot" or not expired:
        p = {"symbol": symbol, "resolution": "1", "date_format": 1, "range_from": frm.isoformat(), "range_to": to.isoformat(), "cont_flag": 1}
        if kind != "spot":
            p["oi_flag"] = 1                          # open interest only for futures / options (an index has none)
        j = f.call("history", "/data/history", p, symbol=symbol)
    else:
        p = {"symbol": symbol, "resolution": "1", "date_format": 1, "range_from": frm.isoformat(), "range_to": to.isoformat(), "include_oi": 1}
        if kind == "opt" and not symbol.startswith("MCX:"):            # (Fyers: no Greeks for MCX)
            p["include_greeks"] = 1
        j = f.call("historical-data", "/data/history/fno/expired/historical-data", p, symbol=symbol, expired=True)
    if isinstance(j, dict) and j.get("s") not in ("ok", "no_data") and j.get("code") not in (None, 200):
        raise Refused(f"{fy.why(j)[:200]} ({symbol} {frm} → {to})")
    return fy._candles(j)


# ── P2 · history depth ──
def _first_day(rows):
    """the day of the first candle (Fyers' epoch seconds, or a date text)"""
    ts = rows[0][0]
    try:
        return datetime.fromtimestamp(int(ts), fy.IST).date()
    except (TypeError, ValueError):
        return d(str(ts)[:10])


def probe_depth(c, f, job):
    """how far back Fyers' 1-minute data goes, per script and data set (owner 2026-11-29: "do the depth check for all the stocks, futures
    and indexes … show the right bar — the start and end of the data available"): the spot by a binary search (±7 days); futures / options
    by the first expiries Fyers lists from its F&O start — the first of them (up to 4 tried) with minutes gives the first day it has"""
    today = datetime.now(fy.IST).date()
    scripts = [i for i in (job["params"].get("indices") or list(fy.BASE_INDICES)) if i in fy.INDICES]
    for n_, idx in enumerate(scripts):
        meta = fy.INDICES[idx]
        sets = GROUP_SETS.get(meta["grp"], SETS)
        job_check(c, job["id"])
        progress(c, job["id"], done=n_, total=len(scripts))
        if "spot" in sets:
            _depth_spot(c, f, job, idx, meta, today)
        kinds = [k for k in ("fut", "opt") if (k == "fut" and "fut" in sets) or (k == "opt" and ({"weekly", "monthly"} & set(sets)))]
        if not kinds:
            continue
        start = d(meta["fno_from"]) - timedelta(days=60)
        expiries(c, f, idx, start, min(start + timedelta(days=365), today))
        if idx in fy.BASE_INDICES:
            spot_daily(c, f, idx, start, min(start + timedelta(days=400), today))
        for kind in kinds:
            job_check(c, job["id"])
            note, earliest = "no expiries listed", None
            for e in [r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = %s AND expiry >= %s ORDER BY expiry LIMIT 4",
                                                     (idx, kind, start)).fetchall()]:
                con_ = contracts(c, f, idx, e)
                lst = con_.get("futures") if kind == "fut" else con_.get("options")
                if not lst:
                    note = f"{e}: no {'futures' if kind == 'fut' else 'options'} listed"
                    continue
                sym = lst[0]
                if kind == "opt":                                 # the at-the-money option (an index's level), else the middle of the list
                    rng = spot_range(c, idx, e) if idx in fy.BASE_INDICES else None
                    atm = round(rng["last"] / meta["step"]) * meta["step"] if rng else None
                    sym = min(lst, key=lambda s: abs((parse_strike(s, meta["step"], atm)[0] or 1e9) - atm)) if atm else lst[len(lst) // 2]
                try:
                    _, rows = candles(f, kind, sym, max(e - timedelta(days=95), start), e, True)
                except Refused as ex:
                    note = f"Fyers refused: {str(ex)[:160]}"
                    continue
                if rows:
                    earliest = _first_day(rows)
                    note = f"{sym}: minutes from {earliest} (the first expiry Fyers lists with data)"
                    break
                note = f"{sym}: listed, but no minute candles"
            c.execute("INSERT INTO fyers_depth (idx, kind, earliest, note) VALUES (%s, %s, %s, %s) "
                      "ON CONFLICT (idx, kind) DO UPDATE SET earliest = EXCLUDED.earliest, note = EXCLUDED.note, checked_at = now()", (idx, kind, earliest, note))
            c.commit()
            progress(c, job["id"], step=f"{idx} {kind}: {note}")
    progress(c, job["id"], done=len(scripts), total=len(scripts))


def _depth_spot(c, f, job, idx, meta, today):
    """the first day of the script's own 1-minute candles (index / stock): a binary search on "a 5-day window has minute candles" (±7 days)"""
    lo, hi = date(2005, 1, 1), today - timedelta(days=5)
    refusals = []

    def has(day):
        try:
            return bool(candles(f, "spot", meta["spot"], day, day + timedelta(days=5), False)[1])
        except Refused as e:                           # outside the plan's history (Standard: the last year only)
            refusals.append(str(e))
            return False
    if has(lo):
        hi = lo
    else:
        while (hi - lo).days > 7:
            mid = lo + (hi - lo) / 2
            if has(mid):
                hi = mid
            else:
                lo = mid
    found = has(hi)
    note = "binary search, ±7 days" + (f"; Fyers refused older dates: {refusals[-1][:120]}" if refusals else "")
    c.execute("INSERT INTO fyers_depth (idx, kind, earliest, note) VALUES (%s, 'spot', %s, %s) "
              "ON CONFLICT (idx, kind) DO UPDATE SET earliest = EXCLUDED.earliest, note = EXCLUDED.note, checked_at = now()",
              (idx, hi if found else None, note if found else f"no minute data found; {refusals[-1][:160] if refusals else ''}"))
    c.commit()
    progress(c, job["id"], step=f"{idx}: minute data from {hi if found else '—'}")


# ── P3 · coverage ──
def probe_coverage(c, f, job):
    today = datetime.now(fy.IST).date()
    for idx, meta in fy.BASE_INDICES.items():
        start = d(meta["fno_from"])
        expiries(c, f, idx, start, today)
        spot_daily(c, f, idx, start - timedelta(days=30), today)
        all_e = [r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'opt' AND expiry < %s ORDER BY expiry",
                                                 (idx, today)).fetchall()]
        for year in sorted({e.year for e in all_e}):
            ys = [e for e in all_e if e.year == year]
            for e in (ys[0], ys[len(ys) // 2]) if len(ys) > 1 else ys:
                if c.execute("SELECT 1 FROM fyers_coverage WHERE idx = %s AND expiry = %s AND (rows IS NOT NULL OR note LIKE 'Fyers refused%%')",
                             (idx, e)).fetchone():
                    continue
                job_check(c, job["id"])
                i = all_e.index(e)
                weekly = i > 0 and (e - all_e[i - 1]).days <= 8
                con_ = contracts(c, f, idx, e)
                rng = spot_range(c, idx, e)
                atm = round(rng["last"] / meta["step"]) * meta["step"] if rng else None
                strikes = {parse_strike(s, meta["step"], atm)[0] for s in con_["options"]} - {None}
                ce = [s for s in con_["options"] if s.endswith("CE") and parse_strike(s, meta["step"], atm)[0] == atm]
                c.execute("INSERT INTO fyers_coverage (idx, expiry, weekly, strikes, futures, note) VALUES (%s, %s, %s, %s, %s, %s) "
                          "ON CONFLICT (idx, expiry) DO UPDATE SET strikes = EXCLUDED.strikes, futures = EXCLUDED.futures, weekly = EXCLUDED.weekly",
                          (idx, e, weekly, len(strikes), len(con_["futures"]), "no ATM CE listed" if not ce else ""))
                c.commit()
                if ce:
                    try:
                        cols, rows = candles(f, "opt", ce[0], e - timedelta(days=6), e, True)
                    except Refused as ex:
                        c.execute("UPDATE fyers_coverage SET note = %s, checked_at = now() WHERE idx = %s AND expiry = %s", (f"Fyers refused: {ex}"[:300], idx, e))
                        c.commit()
                        progress(c, job["id"], step=f"{idx} {e}: refused")
                        continue
                    days_ = len({datetime.fromtimestamp(_ts(r[0]), fy.IST).date() for r in rows}) if rows else 0
                    missing = 100.0 * (1 - len(rows) / (days_ * MINUTES_PER_DAY)) if days_ else 100.0
                    has_oi, has_g = "oi" in cols or "open_interest" in cols, any(g in cols for g in ("iv", "delta"))
                    c.execute("UPDATE fyers_coverage SET rows = %s, missing_pct = %s, has_oi = %s, has_greeks = %s, note = %s, checked_at = now() "
                              "WHERE idx = %s AND expiry = %s", (len(rows), round(max(0.0, missing), 2), has_oi, has_g, ce[0], idx, e))
                    c.commit()
                progress(c, job["id"], step=f"{idx} {e}: {len(strikes)} strikes")


# ── the bulk download ──
def plan_bulk(c, f, job):
    """metadata first: daily index levels, expiry lists, contract lists → one manifest row per (contract, date range) for every day a
    series does not have yet, up to the job's end date (default: the last complete day)"""
    p = job["params"]
    today = datetime.now(fy.IST).date()
    end = min(d(p["end"]), data_end()) if p.get("end") else data_end()
    width = int(p.get("strikes", WIDTH))
    _rename_old_futures(c)
    # what to fetch, per index (owner 2026-11-21: "download only what I need" — e.g. NIFTY weekly + monthly, SENSEX weekly, BANKNIFTY
    # monthly): {"NIFTY": {"spot", "futures", "weekly", "monthly"}}; older jobs: indices + spot / futures / options for all
    sets = p.get("sets") or {i: {"spot": p.get("spot", True), "futures": p.get("futures", True), "weekly": p.get("options", True),
                                 "monthly": p.get("options", True)} for i in (p.get("indices") or list(fy.INDICES))}
    # owner 2026-12-09 ("nothing in detail — show what is pending and how much time it takes"): which script of how many, and the time
    # this listing step still needs at its pace so far
    t_plan, n_sc = time.monotonic(), len(sets)
    for i_sc, (idx, want) in enumerate(sets.items()):
        if idx not in fy.INDICES or not any(want.values()) or fy.INDICES[idx]["grp"] == "delta":      # (Delta Exchange: app/delta.py)
            continue
        el = time.monotonic() - t_plan
        progress(c, job["id"], phase="listing contracts", step=idx, script_i=i_sc + 1, scripts=n_sc,
                 list_eta_min=round(el / i_sc * (n_sc - i_sc) / 60, 1) if i_sc and el > 5 else None)
        meta = fy.INDICES[idx]
        width = int((p.get("widths") or {}).get(idx) or p.get("strikes", WIDTH))
        ov = (p.get("starts") or {}).get(idx) or {}                   # per-index starts (bringing stored data up to a date)
        s_spot = max(d(meta["spot_from"]), d(ov.get("spot") or p.get("spot_from") or p.get("start") or meta["spot_from"]))
        s_fut = max(d(meta["fno_from"]), d(ov.get("fut") or p.get("spot_from") or p.get("start") or meta["fno_from"]))
        mcx = is_mcx(idx)
        s_opt = max(d(meta["fno_from"]), d(ov.get("opt") or p.get("opt_from") or p.get("start") or (meta["fno_from"] if mcx else OPT_FROM)))
        s_set = {k: max(d(meta["fno_from"]), d(ov[k])) if ov.get(k) else s_opt for k in ("weekly", "monthly")}   # own starts ("newer days")
        s_opt = min(s_set.values())
        job_check(c, job["id"])
        if not mcx:
            spot_daily(c, f, idx, min(s_spot, s_fut, s_opt) - timedelta(days=30), end)
        # contracts alive on the end date expire after it: their days up to the end date are wanted too
        horizon = end + timedelta(days=FUT_DAYS)
        live_only = bool(p.get("live_only"))                          # Upstox (upfill.py): it has no lists of ended contracts — nothing is asked, and
        if not live_only:                                             # nothing judged or dropped by an empty answer
            expiries(c, f, idx, min(s_fut, s_opt), horizon)
        if horizon >= today:                                          # contracts still trading (the expired lists stop at yesterday)
            for e, con_ in live_contracts(idx).items():
                if e < today:
                    continue
                c.execute("INSERT INTO fyers_expiries (idx, kind, expiry, contracts) VALUES (%s, 'opt', %s, %s) ON CONFLICT (idx, kind, expiry) "
                          "DO UPDATE SET contracts = EXCLUDED.contracts", (idx, e, json.dumps(con_)))
                if con_["futures"]:
                    c.execute("INSERT INTO fyers_expiries (idx, kind, expiry) VALUES (%s, 'fut', %s) ON CONFLICT DO NOTHING", (idx, e))
            c.commit()
        if mcx:                                                       # a commodity's levels: its near-month futures' daily candles
            fut_daily(c, f, idx, min(s_fut, s_opt) - timedelta(days=30), end)
        if want.get("spot") and not mcx:                              # index minutes, 100-day pieces — only the days not planned yet
            have = c.execute("SELECT range_from, range_to FROM fyers_manifest WHERE kind = 'spot' AND idx = %s ORDER BY range_from", (idx,)).fetchall()
            for a, b in _gaps(have, s_spot, end):
                cur = a
                while cur <= b:
                    to = min(cur + timedelta(days=CHUNK_DAYS - 1), b)
                    c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, range_from, range_to) VALUES ('spot', %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                              (idx, meta["spot"], cur, to))
                    cur = to + timedelta(days=1)
            c.commit()
        if idx in fy.BASE_INDICES and not live_only:
            monthly_futures(c, f, idx, today)
        fut_e = sorted(r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'fut'", (idx,)).fetchall())
        if want.get("futures"):                                       # each contract's last ~3 months
            for e in fut_e:
                frm, to = max(s_fut, e - timedelta(days=FUT_DAYS)), min(e, end)
                if e < s_fut or frm > to or (live_only and e < today):
                    continue
                have = c.execute("SELECT range_from, range_to FROM fyers_manifest WHERE kind = 'fut' AND idx = %s AND expiry = %s ORDER BY range_from",
                                 (idx, e)).fetchall()
                gaps = _gaps(have, frm, to)
                if not gaps:
                    continue
                # a stock's futures are named the same way every month (NSE:RELIANCE24JANFUT) — no contract-list request needed
                fsyms = [f"NSE:{idx}{e:%y}{e:%b}FUT".upper()] if idx not in fy.BASE_INDICES and meta["spot"].startswith("NSE:") else \
                    (contracts(c, f, idx, e)["futures"][:1] or ([f"MCX:{idx}{e:%y}{e:%b}FUT".upper()] if mcx else []))
                for s in fsyms:
                    for a, b in gaps:
                        c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, range_from, range_to) VALUES ('fut', %s, %s, %s, %s, %s) "
                                  "ON CONFLICT DO NOTHING", (idx, s, e, a, b))
            c.commit()
        if not (want.get("weekly") or want.get("monthly")):
            continue
        fut_set = set(fut_e)
        tdays, known_to = known_days(c, idx)
        known_to = max(known_to or end, end)                      # spot_daily above asked Fyers' daily candles up to the end date
        all_rows = c.execute("SELECT expiry, contracts FROM fyers_expiries WHERE idx = %s AND kind = 'opt' ORDER BY expiry", (idx,)).fetchall()
        if mcx:
            # 2026-11-29: Fyers' MCX expiry list also holds the FUTURES' dates (SILVERM futures 30 Nov, its options 23 Nov) with a future and
            # no options — never an option expiry (named by pattern they were "Invalid symbol"): left out, also as a near window's start
            all_rows = [r for r in all_rows if not (r["expiry"] in fut_set and not ((r["contracts"] or {}).get("options")))]
        # 2026-12-09 (owner: "check again which days are missed"): any listed date whose contract list holds no options is no option expiry
        # either — SENSEX 10 / 31 Jan 2025 (weekly-futures dates) started the next contracts' near windows on 11 Jan / 1 Feb, so 8 – 10 Jan
        # and 29 – 31 Jan 2025 were never asked
        all_rows = [r for r in all_rows if r["contracts"] is None or (r["contracts"] or {}).get("options")]
        all_e = [r["expiry"] for r in all_rows]
        opt_e = [e for e in all_e if e >= s_opt and not (live_only and e < today)]
        fut_sorted = sorted(fut_set)
        # near contract only (owner 2026-11-24: "the expiry days may change — I need the near weekly contract"): each contract only while it
        # is the nearest — from the day after the previous expiry (from Fyers' own list, so moved expiry days are followed) to its own
        near = bool(p.get("near_only"))
        skipped = []
        for i, e in enumerate(opt_e):
            job_check(c, job["id"])
            monthly = e in fut_set or mcx                             # a monthly expiry is also a futures expiry (MCX: one expiry a month)
            # weekly wanted → every expiry (the month's last weekly IS the monthly); monthly only → the monthly ones
            if not (want.get("weekly") or (monthly and want.get("monthly"))):
                continue
            st_ = "monthly" if monthly and want.get("monthly") else "weekly"
            if e < s_set[st_]:
                continue
            if near:
                prev = [x for x in (fut_sorted if st_ == "monthly" and not mcx else all_e) if x < e]
                start_e = prev[-1] + timedelta(days=1) if prev else e - timedelta(days=35 if st_ == "monthly" else 7)
            else:
                start_e = e - timedelta(days=WINDOW[st_])
            frm, to = max(s_set[st_], start_e), min(e, end)
            if frm > to:
                continue                                              # its window has not started yet
            span = trading_span(tdays, frm, to, known_to)
            if span is None:
                continue                                              # only holidays in its window: nothing traded
            frm, to = span
            rng = spot_between(c, idx, frm, to)
            if not rng:                                               # no index levels for its days: noted on the job, never silently
                skipped.append(e.isoformat())
                continue
            lo = (int(rng["lo"]) // meta["step"] - width) * meta["step"]
            hi = (int(rng["hi"]) // meta["step"] + width + 1) * meta["step"]
            have = {}
            for r in c.execute("SELECT strike, cp, range_from, range_to FROM fyers_manifest WHERE kind = 'opt' AND idx = %s AND expiry = %s "
                               "ORDER BY range_from", (idx, e)).fetchall():
                have.setdefault((r["strike"], r["cp"]), []).append(r)
            osyms = contracts(c, f, idx, e)["options"]
            if mcx and not osyms:                                     # no list from Fyers: the names by MCX's own pattern (GOLD26DEC98500CE)
                step_ = meta["step"]
                osyms = [f"MCX:{idx}{e:%y}{e:%b}".upper() + f"{(int(k_) if float(k_).is_integer() else k_)}{cp_}"
                         for k_ in (lo + i_ * step_ for i_ in range(int(round((hi - lo) / step_)) + 1)) for cp_ in ("CE", "PE")]
            for s in osyms:
                k, cp = parse_strike(s, meta["step"], rng["last"], idx)
                if k is None or not (p.get("full_chain") or lo <= k <= hi):
                    continue
                if mcx and not p.get("full_chain") and k % meta["step"]:
                    # 2026-11-29 (owner: "±20 is fine"): Fyers lists finer strikes for older commodity contracts (GOLD ₹100 apart, today ₹500)
                    # — the engine's ATM / ITM / OTM and premium walk move in today's step, so only those strikes are fetched (±20 of them)
                    continue
                for a, b in _gaps(have.get((int(k), cp), []), frm, to):
                    # 2026-11-29: a window longer than Fyers' 100 days (GOLDM May 2022 — Fyers lists no GOLDM options Dec 2021 … Apr 2022, so
                    # its near window ran from 4 Nov 2021) is asked in ≤100-day pieces, like the index minutes; each lands in its own part file
                    while a <= b:
                        z = min(a + timedelta(days=CHUNK_DAYS - 1), b)
                        c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, strike, cp, range_from, range_to) "
                                  "VALUES ('opt', %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", (idx, s, e, k, cp, a, z))
                        a = z + timedelta(days=1)
            c.commit()
            if i % 10 == 0:
                progress(c, job["id"], phase="listing contracts", step=f"{idx} {e}", listed=_counts(c)["total"])
        if skipped:
            progress(c, job["id"], skipped=f"{idx}: {len(skipped)} expiries without index levels ({skipped[0]} … {skipped[-1]})")


def known_days(c, idx):
    """(the index's trading days, the last day they are known up to): the daily candles, and the index minutes stored — a day up to there
    without a daily candle was a holiday (24 Nov 2026, Guru Nanak Jayanti: the "one day pending" was a holiday)"""
    days = [r["d"] for r in c.execute("SELECT d FROM fyers_spot_daily WHERE idx = %s ORDER BY d", (idx,)).fetchall()]
    r = c.execute("SELECT max(range_to) AS m FROM fyers_manifest WHERE idx = %s AND kind = 'spot' AND status IN ('done', 'no_data')", (idx,)).fetchone()
    return days, max([x for x in (days[-1] if days else None, r["m"]) if x] or [None])


def trading_span(days, frm, to, known_to=None):
    """frm … to narrowed to its trading days (owner 2026-11-25: "why so many waiting — just one day is pending"): a window that starts or
    ends on a holiday (29 Jun 2023, 28 Mar 2024, 24 Nov 2026) has nothing stored for that day, and was asked again for every contract.
    days = the index's trading days (sorted), known up to known_to; None when the window holds none of them; days after known_to are kept
    (not known yet)."""
    if not days:
        return frm, to
    horizon = max(days[-1], known_to or days[-1])
    if frm > horizon or to < days[0]:
        return frm, to
    i, j = bisect_left(days, frm), bisect_right(days, min(to, horizon)) - 1
    if to > horizon:                                              # the window runs past what is known: its unknown days stay
        return (days[i] if i <= j else horizon + timedelta(days=1)), to
    return None if i > j else (days[i], days[j])


MONTH_FUT = re.compile(r"\d{2}(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)FUT$")


def monthly_futures(c, f, idx, today=None):
    """only real monthly futures stay futures expiries (owner 2026-11-25: "lots of contracts failing"). Fyers lists a futures contract for
    every SENSEX weekly expiry too (BSE:SENSEX23908FUT — no minutes at Fyers; the few that answer hold other days), and one monthly contract
    under two dates (BSE:SENSEX25JANFUT on 28 and 31 Jan 2025; it stopped on the 28th). A futures expiry stays when its contract is named by
    month (…25JANFUT) and is that contract's first date; the others are dropped with their pieces and files — they also made every SENSEX
    expiry count as "monthly". Expiries whose contract list is not known yet (still trading) stay."""
    today = today or datetime.now(fy.IST).date()
    seen, dropped = set(), []
    for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'fut' ORDER BY expiry", (idx,)).fetchall():
        e = r["expiry"]
        row = c.execute("SELECT contracts FROM fyers_expiries WHERE idx = %s AND kind = 'opt' AND expiry = %s", (idx, e)).fetchone()
        cached = bool(row and row["contracts"] and (row["contracts"].get("options") or row["contracts"].get("futures")))
        con_ = contracts(c, f, idx, e) if cached or (f is not None and e < today) else None
        if not con_:
            continue
        name = (con_.get("futures") or [None])[0]
        if name and MONTH_FUT.search(name) and name not in seen:
            seen.add(name)
            continue
        dropped.append(e)
        for m in c.execute("SELECT DISTINCT path FROM fyers_manifest WHERE idx = %s AND kind = 'fut' AND expiry = %s AND path <> ''", (idx, e)).fetchall():
            if not c.execute("SELECT 1 FROM fyers_manifest WHERE path = %s AND NOT (idx = %s AND kind = 'fut' AND expiry = %s) LIMIT 1",
                             (m["path"], idx, e)).fetchone():
                folder, base = os.path.dirname(m["path"]), os.path.basename(m["path"])
                extra = [os.path.join(folder, x) for x in os.listdir(folder) if x.startswith(base + ".")] if os.path.isdir(folder) else []
                for p in [m["path"], *extra]:                      # the file and any half-merged piece of it
                    if os.path.exists(p):
                        os.remove(p)
        c.execute("DELETE FROM fyers_manifest WHERE idx = %s AND kind = 'fut' AND expiry = %s", (idx, e))
        c.execute("DELETE FROM fyers_expiries WHERE idx = %s AND kind = 'fut' AND expiry = %s", (idx, e))
    c.commit()
    return dropped


def _rename_old_futures(c):
    """futures files used to be named by symbol; now by expiry (a contract still trading has no last day to read its expiry from)"""
    for r in c.execute("SELECT DISTINCT idx, expiry, path FROM fyers_manifest WHERE kind = 'fut' AND status = 'done' AND path <> '' "
                       "AND path NOT LIKE '%%/' || expiry::text || '.parquet'").fetchall():
        new = os.path.join(MARKET, "futures", r["idx"], f"{r['expiry'].isoformat()}.parquet")
        if os.path.exists(r["path"]) and not os.path.exists(new):
            os.replace(r["path"], new)
        if os.path.exists(new):
            c.execute("UPDATE fyers_manifest SET path = %s WHERE path = %s", (new, r["path"]))
    c.commit()


def pack_finished(c):
    """every expiry whose option pieces are all finished but whose parts are still there (e.g. the worker stopped while packing) → packed"""
    for r in c.execute("SELECT idx, expiry FROM fyers_manifest WHERE kind = 'opt' GROUP BY idx, expiry "
                       "HAVING bool_and(status IN ('done', 'no_data')) AND bool_or(status = 'done')").fetchall():
        if os.path.isdir(os.path.join(MARKET, "options", r["idx"], r["expiry"].isoformat(), "_parts")):
            out = pack_expiry(r["idx"], r["expiry"])
            if out:
                c.execute("UPDATE fyers_manifest SET path = %s, bytes = 0 WHERE idx = %s AND kind = 'opt' AND expiry = %s AND status = 'done'",
                          (out, r["idx"], r["expiry"]))
                c.execute("UPDATE fyers_manifest SET bytes = %s WHERE id = (SELECT min(id) FROM fyers_manifest WHERE path = %s)", (os.path.getsize(out), out))
                c.commit()


def _counts(c):
    return c.execute("SELECT count(*) AS total, count(*) FILTER (WHERE status IN ('done', 'no_data')) AS finished, "
                     "count(*) FILTER (WHERE status = 'failed') AS failed, coalesce(sum(bytes), 0)::bigint AS bytes FROM fyers_manifest").fetchone()


_LOCKS, _LOCKS_GUARD = {}, threading.Lock()


def _lock(key):
    """one lock per expiry / futures file: two lanes never pack or merge the same file at once"""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def at_once(c):
    """download pieces at once — set in Hyperplane's admin (Lens admin → Backtest data → Machine & speed); 1 on the server by default"""
    r = c.execute("SELECT dl_at_once FROM lens_limits WHERE id = 1").fetchone()
    return max(1, min(8, int(r["dl_at_once"]))) if r else 1


def _claim(c, only=""):
    """the next piece to fetch (index first, then futures, then options newest → oldest), taken by one lane only"""
    r = c.execute("UPDATE fyers_manifest SET status = 'running', attempts = attempts + 1, updated_at = now() WHERE id = (SELECT id FROM fyers_manifest "
                  "WHERE status IN ('pending', 'failed', 'recheck') AND attempts < 4" + only + " ORDER BY status = 'recheck', "
                  "CASE kind WHEN 'spot' THEN 0 WHEN 'fut' THEN 1 ELSE 2 END, "
                  "expiry DESC NULLS LAST, id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *").fetchone()
    c.commit()
    return r


def _piece(c, f, r, today):
    """fetch one piece and store it; returns the bytes written (0 for no data). A refused / failed piece is marked and the lane goes on;
    a quota wait, a lost sign-in or a pause puts the piece back and stops the lane."""
    size, extra = 0, getattr(f, "extra", None) or {}              # (Upstox's rows carry src: Fyers' win a shared minute)
    try:
        expired = r["kind"] != "spot" and r["expiry"] is not None and r["expiry"] < today
        cols, rows = candles(f, r["kind"], r["symbol"], r["range_from"], r["range_to"], expired)
        if not rows:
            # owner 2026-11-25: Fyers sometimes answers "no data" for contracts it has (BANKNIFTY24MAR47000CE, NIFTY23JUN18800CE) — an
            # empty answer is asked once more at the end of the job (recheck); only a second empty answer counts as not at Fyers
            again = r["attempts"] < 2                              # the first answer for this piece
            c.execute("UPDATE fyers_manifest SET status = %s, last_error = %s, updated_at = now() WHERE id = %s",
                      ("recheck" if again else "no_data", "empty answer — asked again at the end" if again else "", r["id"]))
        else:
            if r["kind"] == "spot":
                path = os.path.join(MARKET, "spot", r["idx"], f"{r['range_from']}_{r['range_to']}.parquet")
                n, size, chk = write_parquet(path, cols, rows)
            elif r["kind"] == "fut":
                path = os.path.join(MARKET, "futures", r["idx"], f"{r['expiry'].isoformat()}.parquet")
                with _lock(path):
                    if os.path.exists(path):                      # a later piece of a contract already stored: added to its file
                        n, size, chk = write_parquet(path + f".{r['id']}.add", cols, rows, extra)
                        merge_into(path, path + f".{r['id']}.add")
                    else:
                        n, size, chk = write_parquet(path, cols, rows, extra)
                    size = os.path.getsize(path)                  # the file's size is counted once, on the contract's first piece
            else:
                path = os.path.join(MARKET, "options", r["idx"], r["expiry"].isoformat(), "_parts", f"{r['strike']}{r['cp']}_{r['range_from']}.parquet")
                n, size, chk = write_parquet(path, cols, rows, {"strike": int(r["strike"]), "cp": r["cp"], **extra})
            c.execute("UPDATE fyers_manifest SET status = 'done', rows = %s, bytes = %s, checksum = %s, path = %s, last_error = '', source = %s, updated_at = now() "
                      "WHERE id = %s", (n, size, chk, path, getattr(f, "source", "fyers"), r["id"]))
            if r["kind"] == "fut":
                c.execute("UPDATE fyers_manifest SET bytes = CASE WHEN id = (SELECT min(id) FROM fyers_manifest WHERE path = %s) THEN %s ELSE 0 END "
                          "WHERE path = %s", (path, size, path))
        c.commit()
        if r["kind"] == "opt":
            with _lock(("opt", r["idx"], r["expiry"])):              # the expiry's last piece: pack it (one lane only)
                if not c.execute("SELECT 1 FROM fyers_manifest WHERE idx = %s AND kind = 'opt' AND expiry = %s AND status NOT IN ('done', 'no_data') LIMIT 1",
                                 (r["idx"], r["expiry"])).fetchone():
                    out = pack_expiry(r["idx"], r["expiry"])
                    if out:
                        c.execute("UPDATE fyers_manifest SET path = %s, bytes = 0 WHERE idx = %s AND kind = 'opt' AND expiry = %s AND status = 'done'",
                                  (out, r["idx"], r["expiry"]))
                        c.execute("UPDATE fyers_manifest SET bytes = %s WHERE id = (SELECT min(id) FROM fyers_manifest WHERE path = %s)", (os.path.getsize(out), out))
                c.commit()
    except (fy.QuotaWait, fy.NotConnected, Stop):
        c.rollback()
        c.execute("UPDATE fyers_manifest SET status = 'pending', attempts = attempts - 1 WHERE id = %s", (r["id"],))
        c.commit()
        raise
    except Exception as e:                                        # noqa: BLE001 — one bad contract never stops the rest
        c.rollback()
        if "Invalid symbol" in str(e):                                # Fyers has no such contract (2026-11-29): no data, never asked again
            c.execute("UPDATE fyers_manifest SET status = 'no_data', last_error = 'Fyers: invalid symbol', updated_at = now() WHERE id = %s", (r["id"],))
        elif "outside the available historical data" in str(e):    # before Fyers' minute history starts (SENSEX index: Feb 2019) — never there
            c.execute("UPDATE fyers_manifest SET status = 'no_data', last_error = 'before Fyers'' minute history', updated_at = now() WHERE id = %s",
                      (r["id"],))
        elif "Something went wrong" in str(e) and r["attempts"] >= 2:
            # owner 2026-11-25: IDEA's futures after Apr 2024 always answer "Something went wrong", though a few days at a time come back —
            # one bad day in a range breaks the whole answer. Split the range and ask for each half; a single day that still errors is
            # Fyers' own hole (kept as no data, with the reason)
            a, b = r["range_from"], r["range_to"]
            if (b - a).days >= 1:
                mid = a + timedelta(days=(b - a).days // 2)
                for lo_, hi_ in ((a, mid), (mid + timedelta(days=1), b)):
                    c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, strike, cp, range_from, range_to) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                              "ON CONFLICT DO NOTHING", (r["kind"], r["idx"], r["symbol"], r["expiry"], r["strike"], r["cp"], lo_, hi_))
                c.execute("DELETE FROM fyers_manifest WHERE id = %s", (r["id"],))
            else:
                c.execute("UPDATE fyers_manifest SET status = 'no_data', last_error = 'Fyers errors on this day (asked twice)', updated_at = now() "
                          "WHERE id = %s", (r["id"],))
        else:
            c.execute("UPDATE fyers_manifest SET status = 'failed', last_error = %s, updated_at = now() WHERE id = %s", (str(e)[:300], r["id"]))
        c.commit()
    return size


def run_bulk(c, f, job, minutes=None):
    """download every pending manifest row: index first, then futures, then options newest → oldest — in `at_once` lanes, each with its own
    connection, all sharing the Fyers limiter (80 % of the plan). A finished expiry's options are packed into one file. minutes = stop after
    that long (the P4 speed test)."""
    t0 = time.monotonic()
    today = datetime.now(fy.IST).date()
    pack_finished(c)
    lanes = at_once(c)
    stop, errs, guard = threading.Event(), [], threading.Lock()
    tally = {"n": 0, "b": 0, "step": ""}

    def lane():
        conn = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
        try:
            ff = f.lane(conn) if hasattr(f, "lane") else fy.Fyers(conn, job["id"])
            while not stop.is_set():
                r = _claim(conn, getattr(f, "claim", ""))
                if not r:
                    return
                b = _piece(conn, ff, r, today)
                with guard:
                    tally["n"] += 1; tally["b"] += b; tally["step"] = r["symbol"]
        except Exception as e:                                    # noqa: BLE001 — a quota wait, a lost sign-in … stops every lane
            errs.append(e)
            stop.set()
        finally:
            conn.close()

    threads = [threading.Thread(target=lane, daemon=True) for _ in range(lanes)]
    for t in threads:
        t.start()
    last = 0.0
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.5)
            try:
                job_check(c, job["id"])
            except Stop as e:
                errs.insert(0, e)
                break
            if minutes and time.monotonic() - t0 > minutes * 60:
                break
            if time.monotonic() - last >= 2:
                last = time.monotonic()
                k = _counts(c)
                rate = tally["n"] / max(1.0, last - t0) * 60
                eta = round((k["total"] - k["finished"]) / rate) if rate > 0 else None
                cap = fy.usage(c, f.plan_name)["cap_expired"]
                if cap:                                           # Standard: the expired-contract requests a day set the pace, not the speed
                    left_exp = c.execute("SELECT count(*) AS n FROM fyers_manifest WHERE kind <> 'spot' AND expiry < %s AND status IN ('pending', 'failed', 'recheck')",
                                         (today,)).fetchone()["n"]
                    eta = max(eta or 0, round(left_exp / cap * 1440))
                progress(c, job["id"], phase="downloading", done=k["finished"], total=k["total"], failed=k["failed"], gb=round(k["bytes"] / 1e9, 3),
                         per_min=round(rate, 1), eta_min=eta, step=tally["step"], lanes=lanes)
                if time.monotonic() - t0 > 120:                  # a long download: what it has stored reaches the backtests every 30 minutes
                    blocks_sync(c)
    finally:
        stop.set()
        for t in threads:
            t.join()
    if errs:
        raise errs[0]
    k = _counts(c)
    progress(c, job["id"], phase="downloading", done=k["finished"], total=k["total"], failed=k["failed"], gb=round(k["bytes"] / 1e9, 3), lanes=lanes)
    pack_finished(c)
    return tally["n"], tally["b"], time.monotonic() - t0


def probe_speed(c, f, job):
    """P4 · Prime only: the real downloader for 10 minutes at 80% of the limits → calls a minute, errors, latency, MB → time to finish"""
    if f.plan_name != "prime":
        raise ValueError("The speed test needs the Prime plan (Standard allows only 10 expired-contract minute requests a day)")
    if not c.execute("SELECT 1 FROM fyers_manifest LIMIT 1").fetchone():
        plan_bulk(c, f, job)
    since = datetime.now(fy.IST)
    n, b, secs = run_bulk(c, f, job, minutes=int(job["params"].get("minutes", 10)))
    s = c.execute("SELECT count(*) AS calls, count(*) FILTER (WHERE NOT ok) AS errors, coalesce(avg(ms), 0)::int AS ms FROM fyers_calls WHERE at >= %s",
                  (since,)).fetchone()
    k = _counts(c)
    per_min = s["calls"] / max(1, secs / 60)
    progress(c, job["id"], result={"calls_per_min": round(per_min, 1), "error_pct": round(100 * s["errors"] / max(1, s["calls"]), 2),
                                   "avg_ms": s["ms"], "mb": round(b / 1e6, 1), "remaining": k["total"] - k["finished"],
                                   "eta_hours": round((k["total"] - k["finished"]) / max(per_min, 0.1) / 60, 1)})


SETS = ("spot", "fut", "weekly", "monthly")
GROUP_SETS = {"index": SETS, "fno": ("spot", "fut", "monthly"), "spot": ("spot",), "delta": ("spot", "fut", "weekly"),       # a stock has monthly options only
              "commodity": ("fut", "monthly")}                   # a commodity: its futures (the near one stands in for an index) and options
LEVEL = {"NIFTY": 24000, "BANKNIFTY": 52000, "SENSEX": 80000}         # for estimates before any index level is stored


def avail_from(c, idx):
    """the first day Fyers has, per data set: the History depth test's finding for the index, else the published starts"""
    m = fy.INDICES[idx]
    dep = {r["kind"]: r["earliest"] for r in c.execute("SELECT kind, earliest FROM fyers_depth WHERE idx = %s AND earliest IS NOT NULL", (idx,)).fetchall()}
    fno = d(m["fno_from"])
    return {"spot": dep.get("spot") or d(m["spot_from"]), "fut": dep.get("fut") or fno, "weekly": dep.get("opt") or fno, "monthly": dep.get("opt") or fno}


def coverage(c):
    """what is stored, per index and data set (index minutes, futures, weekly and monthly options): from → to, contracts / expiries,
    strikes per expiry, candles, size, what is waiting or failed, what is missing between from and to, how far back Fyers goes, last
    update — the data console (owner 2026-11-24: "what data I have, from and to — very user friendly — for governance")"""
    # owner 2026-11-25 ("Lens admin is loading for a long time"): the summary of ~100,000 pieces takes ~2 s — kept until the pieces, the
    # expiry lists or the daily index candles change (a cheap check), so the admin page answers at once while nothing downloads
    sig = c.execute("SELECT (SELECT count(*) FROM fyers_manifest) AS n, (SELECT max(updated_at) FROM fyers_manifest) AS u, "
                    "(SELECT count(*) FROM fyers_expiries) AS e, (SELECT count(*) FROM fyers_spot_daily) AS sd, "
                    "(SELECT count(*) FROM fyers_jobs WHERE kind = 'bulk') AS j, (SELECT max(checked_at) FROM fyers_depth) AS dp").fetchone()
    key = (sig["n"], sig["u"], sig["e"], sig["sd"], sig["j"], sig["dp"], tuple(sorted(fy.INDICES)))
    # 2026-12-09: while a job adds pieces every second the key changes on every look (7 s a rebuild, past Hyperplane's 8 s wait) — a
    # summary under a minute old is shown then
    if _COV.get("key") != key and not (_COV.get("at") and time.monotonic() - _COV["at"] < 60 and _COV["key"][-1] == key[-1]):
        _COV.update(key=key, sets=_coverage_sets(c), widths=stored_widths(c), at=time.monotonic())
    widths_ = _COV["widths"]
    return {"sets": copy.deepcopy(_COV["sets"]), "data_end": data_end().isoformat(),
            "scripts": {k: {"grp": v["grp"], "name": v.get("name", k), "options": v.get("options", False), "lot": v.get("lot", 0), "spot": v["spot"],
                            **({"width": widths_[k]} if k in widths_ else {})} for k, v in fy.INDICES.items() if v["grp"] != "delta"}}


_COV = {}


def _coverage_sets(c):
    """the per script and data set rows of coverage()"""
    rows = c.execute("""
        SELECT m.idx, CASE WHEN m.kind <> 'opt' THEN m.kind WHEN x.expiry IS NULL AND NOT (m.idx = ANY(%(mcx)s)) THEN 'weekly' ELSE 'monthly' END AS set,
               min(m.range_from) FILTER (WHERE m.status = 'done') AS first, max(m.range_to) FILTER (WHERE m.status = 'done') AS last,
               count(DISTINCT m.expiry) FILTER (WHERE m.status = 'done') AS expiries,
               count(DISTINCT (m.expiry, m.strike)) FILTER (WHERE m.status = 'done') AS strike_rows,
               count(*) FILTER (WHERE m.status = 'done') AS pieces, count(*) FILTER (WHERE m.status IN ('pending', 'running', 'recheck')) AS waiting,
               count(*) FILTER (WHERE m.status = 'failed') AS failed, count(*) FILTER (WHERE m.status = 'no_data') AS no_data,
               coalesce(sum(m.rows), 0)::bigint AS candles, coalesce(sum(m.bytes), 0)::bigint AS bytes,
               max(m.updated_at) FILTER (WHERE m.status = 'done') AS updated
        FROM fyers_manifest m LEFT JOIN fyers_expiries x ON m.kind = 'opt' AND x.idx = m.idx AND x.kind = 'fut' AND x.expiry = m.expiry
        GROUP BY 1, 2 ORDER BY 1, 2""", {"mcx": [k for k in fy.INDICES if is_mcx(k)]}).fetchall()
    by = {(r["idx"], r["set"]): r for r in rows}
    stored = {r["idx"] for r in rows}
    # owner 2026-11-25 ("Lens admin is loading for a long time"): with 220 scripts stored, eight queries a script took 8 s — past
    # Hyperplane's wait. Each fact is now read once for every script.
    from collections import defaultdict
    # owner 2026-11-29 ("show the right bar — the start and end of the data available"): each data set's own first day from the History
    # depth check (spot · fut · opt), else Fyers' published start
    depth = {(r["idx"], r["kind"]): r["earliest"] for r in c.execute("SELECT idx, kind, earliest FROM fyers_depth WHERE earliest IS NOT NULL").fetchall()}
    futs, allx_, no_opts_ = defaultdict(set), defaultdict(list), defaultdict(set)
    for r in c.execute("SELECT idx, expiry FROM fyers_expiries WHERE kind = 'fut'").fetchall():
        futs[r["idx"]].add(r["expiry"])
    for r in c.execute("SELECT idx, expiry, (contracts IS NOT NULL AND jsonb_array_length(coalesce(contracts -> 'options', '[]'::jsonb)) = 0) AS empty "
                       "FROM fyers_expiries WHERE kind = 'opt' ORDER BY expiry").fetchall():
        if r["empty"]:
            no_opts_[r["idx"]].add(r["expiry"])
        else:
            allx_[r["idx"]].append(r["expiry"])
    none_at_ = defaultdict(set)
    for r in c.execute("SELECT idx, expiry FROM fyers_manifest WHERE kind = 'opt' GROUP BY idx, expiry HAVING bool_and(status = 'no_data')").fetchall():
        none_at_[r["idx"]].add(r["expiry"])
    have_ = defaultdict(set)
    for r in c.execute("SELECT DISTINCT idx, kind, expiry FROM fyers_manifest WHERE kind IN ('fut', 'opt') AND status IN ('done', 'no_data')").fetchall():
        have_[(r["idx"], r["kind"])].add(r["expiry"])
    # market holidays are the same for every script: the trading days of the indices (an expiry dated on a holiday is not a gap)
    tdays = {r["d"] for r in c.execute("SELECT DISTINCT d FROM fyers_spot_daily WHERE idx = ANY(%s)", (list(fy.BASE_INDICES),)).fetchall()}
    holiday = (lambda e: min(tdays) <= e <= max(tdays) and e not in tdays) if tdays else (lambda e: False)
    # trading days between a script's first and last index minute without minutes — one query for every script
    spot_missing = {r["idx"]: r["n"] for r in c.execute("""
        WITH have AS (SELECT idx, range_from, range_to FROM fyers_manifest WHERE kind = 'spot' AND status IN ('done', 'no_data')),
             span AS (SELECT idx, min(range_from) AS f, max(range_to) AS l FROM fyers_manifest WHERE kind = 'spot' AND status = 'done' GROUP BY idx)
        SELECT sd.idx, count(*) AS n FROM fyers_spot_daily sd JOIN span ON span.idx = sd.idx AND sd.d BETWEEN span.f AND span.l
        WHERE NOT EXISTS (SELECT 1 FROM have h WHERE h.idx = sd.idx AND sd.d BETWEEN h.range_from AND h.range_to) GROUP BY sd.idx""").fetchall()}
    busy_job = bool(c.execute("SELECT 1 FROM fyers_jobs WHERE status = 'running' AND kind IN ('bulk', 'update', 'nightly', 'speed') LIMIT 1").fetchone())
    out = []
    for idx, meta in fy.INDICES.items():
        if meta["grp"] == "delta":                                # (Delta Exchange: app/delta.py console)
            continue
        fno = d(meta["fno_from"])
        if idx not in stored:                                     # nothing stored: one quick empty row per data set
            for st in GROUP_SETS[meta["grp"]]:
                out.append({"idx": idx, "set": st, "first": None, "last": None, "expiries": 0, "strikes": 0, "pieces": 0, "waiting": 0, "failed": 0,
                            "no_data": 0, "candles": 0, "bytes": 0, "updated": None, "missing": 0, "fyers_none": 0, "state": "empty",
                            "avail_from": depth.get((idx, "spot")) or d(meta["spot_from"]) if st == "spot"
                            else depth.get((idx, "fut" if st == "fut" else "opt")) or fno})
            continue
        av = {"spot": depth.get((idx, "spot")) or d(meta["spot_from"]), "fut": depth.get((idx, "fut")) or fno,
              "weekly": depth.get((idx, "opt")) or fno, "monthly": depth.get((idx, "opt")) or fno}
        mcx = is_mcx(idx)
        fut, no_opts, none_at = futs[idx], no_opts_[idx], none_at_[idx]
        # a date Fyers lists as an expiry but whose contract list holds no options (owner 2026-11-25: "SENSEX shows gaps and Fill gaps does
        # nothing" — 1 Nov 2024, 10 / 31 Jan 2025 came with the weekly-futures dates) is no option expiry: nothing to fetch, not a gap
        allx = [e for e in allx_[idx] if e not in no_opts]
        for st in GROUP_SETS[meta["grp"]]:
            r = by.get((idx, st)) or {"idx": idx, "set": st, "first": None, "last": None, "expiries": 0, "strike_rows": 0, "pieces": 0, "waiting": 0,
                                      "failed": 0, "no_data": 0, "candles": 0, "bytes": 0, "updated": None}
            r["strikes"] = round(r.pop("strike_rows") / r["expiries"]) if r["expiries"] else 0
            r["avail_from"] = min(av[st], r["first"]) if r["first"] else av[st]     # what is stored proves Fyers has it (GOLD options: stored from
            #                                                                    7 Dec 2018, while the depth check's middle strike first traded on 2 Jan 2019)
            missing, r["fyers_none"] = 0, 0
            if r["first"] and st == "spot":
                missing = spot_missing.get(idx, 0)
            elif r["first"]:                                      # expiries between the first and last stored one that are not stored
                have = have_[(idx, "fut" if st == "fut" else "opt")]
                mine = sorted(e for e in have if (e in fut or mcx) == (st != "weekly")) if st != "fut" else sorted(have)
                if mine:
                    want = [e for e in (sorted(fut) if st == "fut" else allx) if mine[0] <= e <= mine[-1] and (st == "fut" or (e in fut or mcx) == (st == "monthly"))]
                    missing = len([e for e in want if e not in have and not holiday(e)])
                    if st != "fut":
                        r["fyers_none"] = len([e for e in mine if e in none_at])
            r["missing"] = missing
            # "loading" only while a data job really runs (2026-12-10, owner: "why does every script show loading?" — a cancelled evening
            # update had left today's pieces planned); otherwise planned pieces are "waiting" = not downloaded yet
            r["state"] = (("loading" if busy_job else "waiting") if r["waiting"] else "empty" if not r["first"] else "gaps" if r["failed"] or missing else "ok")
            out.append(r)
    return out


def estimate(c, p):
    """a rough size of a load before it starts: requests, time (at the speed Fyers answered lately) and disk — days already stored are left
    out, like the plan does"""
    end = min(d(p["end"]), data_end()) if p.get("end") else data_end()
    width = int(p.get("strikes", WIDTH))
    ms = lambda ep, dflt: float(c.execute("SELECT coalesce(avg(ms), %s) AS v FROM fyers_calls WHERE endpoint = %s AND ok AND at > now() - interval '7 days'",
                                          (dflt, ep)).fetchone()["v"])
    ms_exp, ms_hist = ms("historical-data", 1800), ms("history", 300)
    lines, total_req, secs, size = [], 0, 0.0, 0
    have_w = stored_widths(c)
    for idx, want in (p.get("sets") or {}).items():
        if idx not in fy.INDICES or not any(want.values()) or fy.INDICES[idx]["grp"] == "delta":
            continue
        meta = fy.INDICES[idx]
        width = int((p.get("widths") or {}).get(idx) or p.get("strikes", WIDTH))
        extra = 4 * max(0, width - (have_w.get(idx) or WIDTH))       # a wider band: per stored expiry, the new strikes on both sides, CE + PE
        ov = (p.get("starts") or {}).get(idx) or {}
        s_spot = max(d(meta["spot_from"]), d(ov.get("spot") or p.get("spot_from") or meta["spot_from"]))
        s_fut = max(d(meta["fno_from"]), d(ov.get("fut") or p.get("spot_from") or meta["fno_from"]))
        s_opt = max(d(meta["fno_from"]), d(ov.get("opt") or p.get("opt_from") or OPT_FROM))
        s_set = {k: max(d(meta["fno_from"]), d(ov[k])) if ov.get(k) else s_opt for k in ("weekly", "monthly")}
        lv = c.execute("SELECT close FROM fyers_spot_daily WHERE idx = %s ORDER BY d DESC LIMIT 1", (idx,)).fetchone()
        level = float(lv["close"]) if lv else LEVEL.get(idx, meta["step"] * 100)     # a stock not loaded yet: about 100 strike steps

        def add(st, n, b, s_, frm, reused=0):
            nonlocal total_req, secs, size
            if n > 0:
                lines.append({"idx": idx, "set": st, "requests": int(n), "bytes": int(b), "from": frm.isoformat(), "to": end.isoformat(), "reused": int(reused)})
                total_req += int(n); secs += n * s_ / 1000; size += int(b)
        if want.get("spot") and s_spot <= end:
            have = c.execute("SELECT range_from, range_to FROM fyers_manifest WHERE kind = 'spot' AND idx = %s ORDER BY range_from", (idx,)).fetchall()
            gaps = _gaps(have, s_spot, end)
            days = sum((b - a).days + 1 for a, b in gaps)
            add("spot", sum(-(-((b - a).days + 1) // CHUNK_DAYS) for a, b in gaps), days * 5 / 7 * 375 * 14, ms_hist, s_spot)
        # futures and options: the expiry lists Fyers already gave (exact), a calendar count for stretches not listed yet
        known = {k: sorted(r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = %s", (idx, k)).fetchall()) for k in ("fut", "opt")}
        futs = set(known["fut"])
        cover = {(r["kind"], r["expiry"]): r for r in c.execute(
            "SELECT kind, expiry, min(range_from) AS lo, max(range_to) AS hi, count(DISTINCT (strike, cp)) AS k FROM fyers_manifest WHERE idx = %s "
            "AND kind IN ('fut', 'opt') GROUP BY 1, 2", (idx,)).fetchall()}

        tdays, known_to = known_days(c, idx)
        no_opts = {r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'opt' AND contracts IS NOT NULL AND "
                                                  "jsonb_array_length(coalesce(contracts -> 'options', '[]'::jsonb)) = 0", (idx,)).fetchall()}

        def need(kind, e, frm, to, fresh, rows_day):
            """requests and bytes for one expiry: nothing when its window is stored; one request per stored contract for the older or
            newer days it lacks; `fresh` contracts when nothing of it is stored"""
            r = cover.get((kind, e))
            if not r:
                return fresh, fresh * ((to - frm).days * 5 / 7) * rows_day
            per = r["k"] if kind == "opt" else 1
            n, days = 0, 0
            if r["lo"] > frm:
                n, days = n + per, days + (r["lo"] - frm).days
            if r["hi"] < to:
                n, days = n + per, days + (to - r["hi"]).days
            more = extra if kind == "opt" else 0                     # the strikes beyond the stored band, over the contract's whole window
            return n + more, (per * days + more * (to - frm).days) * 5 / 7 * rows_day

        def tally(kind, s_, window, fresh, rows_day, pick, every, prev_of=None):
            lo_e, hi_e = s_, end + timedelta(days=window)
            exps = [e for e in known[kind] if lo_e <= e <= hi_e and pick(e) and not (kind == "opt" and e in no_opts)]   # listed without options
            n = b = 0
            tally.reused = sum(1 for e in exps if (kind, e) in cover)         # contracts with days already stored: only the rest is fetched
            for e in exps:
                pv = prev_of(e) if prev_of else None                      # near contract only: from the day after the previous expiry
                frm, to = max(s_, pv + timedelta(days=1) if pv else e - timedelta(days=window)), min(e, end)
                span = trading_span(tdays, frm, to, known_to) if frm <= to else None
                if span:
                    frm, to = span
                    x, y = need(kind, e, frm, to, fresh, rows_day)
                    n, b = n + x, b + y
            gap_to = exps[0] - timedelta(days=window) if exps else hi_e      # before the first listed expiry's window: a calendar count
            if (gap_to - lo_e).days > every:
                k = (gap_to - lo_e).days // every
                n, b = n + k * fresh, b + k * fresh * window * 5 / 7 * rows_day
            return n, b

        if want.get("futures") and s_fut <= end:
            n, b = tally("fut", s_fut, FUT_DAYS, 1, 375 * 14, lambda e: True, 30)
            add("fut", n, b, ms_exp, s_fut)
        for st, span in (("weekly", 0.035), ("monthly", 0.09)):
            if not want.get(st) or s_set[st] > end:
                continue
            monthly = st == "monthly"
            pick = (lambda e: e in futs) if monthly else (lambda e: e not in futs) if want.get("monthly") else (lambda e: True)
            fresh = round(2 * (2 * width + level * span / meta["step"]))
            win = (35 if monthly else 7) if p.get("near_only") else WINDOW[st]
            src = sorted(futs) if monthly else known["opt"]
            prev_of = (lambda e, src=src: max([x for x in src if x < e], default=None)) if p.get("near_only") else None
            n, b = tally("opt", s_set[st], win, fresh, 300 * 10, pick, 30 if monthly else 7, prev_of)
            add(st, n, b, ms_exp, s_set[st], tally.reused)
    # the time: requests in `at_once` lanes, never faster than the Fyers limiter allows (fyers._CAP a minute)
    lanes = at_once(c)
    minutes = max(secs / 60 / lanes, total_req / max(1, min(fy._CAP[0], fy._CAP[1] * 60)))
    return {"requests": total_req, "minutes": round(minutes), "bytes": size, "lines": lines, "ms": round(ms_exp), "lanes": lanes}


def _delete_rows(c, p):
    """the manifest rows a deletion takes: an index (or all), a data set (or all), everything / before / after a date. Whole pieces only:
    index minutes by their pieces (≤100 days), futures and options by expiry."""
    idxs = [k for k, v in fy.INDICES.items() if v["grp"] != "delta"] if p.get("idx") in (None, "all") else [p["idx"]]      # (Delta Exchange has its own console)
    sets = SETS if p.get("dataset") in (None, "all") else (p["dataset"],)
    scope, D = p.get("scope") or "all", d(p["date"]) if p.get("date") else None
    out = []
    for idx in idxs:
        fut = {r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'fut'", (idx,)).fetchall()}
        for st in sets:
            kind = "opt" if st in ("weekly", "monthly") else st
            for r in c.execute("SELECT id, kind, idx, expiry, range_from, range_to, rows, bytes, path FROM fyers_manifest WHERE idx = %s AND kind = %s",
                               (idx, kind)).fetchall():
                if kind == "opt" and (r["expiry"] in fut) != (st == "monthly"):
                    continue
                key_lo, key_hi = (r["range_from"], r["range_to"]) if kind == "spot" else (r["expiry"], r["expiry"])
                if (scope == "before" and not key_hi < D) or (scope == "after" and not key_lo > D):
                    continue
                out.append(r)
    return out


def delete_preview(c, p):
    rows = _delete_rows(c, p)
    return {"pieces": len(rows), "candles": sum(r["rows"] for r in rows), "bytes": sum(r["bytes"] for r in rows),
            "from": min((r["range_from"] for r in rows), default=None), "to": max((r["range_to"] for r in rows), default=None)}


def delete_data(c, f, job):
    """the data console's Delete / Clear everything: the files and their manifest rows go; the index levels and expiry lists stay (they
    save requests next time). The backtest data is rebuilt afterwards."""
    p = job["params"]
    rows = _delete_rows(c, p)
    files, dirs = set(), set()
    for r in rows:
        if r["path"]:
            files.add(r["path"])
        if r["kind"] == "fut":
            files.add(os.path.join(MARKET, "futures", r["idx"], f"{r['expiry'].isoformat()}.parquet"))
        if r["kind"] == "opt":
            files.add(os.path.join(MARKET, "options", r["idx"], f"{r['expiry'].isoformat()}.parquet"))
            dirs.add(os.path.join(MARKET, "options", r["idx"], r["expiry"].isoformat()))
    freed = 0
    for fp in files:
        if os.path.isfile(fp):
            freed += os.path.getsize(fp)
            os.remove(fp)
    for dp in dirs:
        shutil.rmtree(dp, ignore_errors=True)
    if p.get("idx") in (None, "all") and p.get("dataset") in (None, "all") and (p.get("scope") or "all") == "all":
        for name in os.listdir(MARKET) if os.path.isdir(MARKET) else []:        # clear everything: nothing of the old data may stay
            shutil.rmtree(os.path.join(MARKET, name), ignore_errors=True)
    ids = [r["id"] for r in rows]
    for i in range(0, len(ids), 5000):
        c.execute("DELETE FROM fyers_manifest WHERE id = ANY(%s)", (ids[i:i + 5000],))
    c.execute("DELETE FROM fyers_quality WHERE NOT EXISTS (SELECT 1 FROM fyers_manifest m WHERE m.path LIKE '%%' || fyers_quality.path)")
    c.commit()
    progress(c, job["id"], removed_pieces=len(rows), removed_files=len(files), freed_mb=round(freed / 1e6, 1),
             candles=sum(r["rows"] for r in rows))


# ── P5 · data checks (no API calls) ──
def quality(c, job=None):
    files = []
    for root, _, names in os.walk(MARKET):
        if "_parts" in root:
            continue
        files += [os.path.join(root, n) for n in names if n.endswith(".parquet")]
    files = [p for p in files if (fy.INDICES.get(os.path.relpath(p, MARKET).split(os.sep)[1]) or {}).get("grp") != "delta"]      # (its day runs over midnight)
    con = duck()
    try:
        for i, path in enumerate(sorted(files)):
            if job and i % 20 == 0:
                job_check(c, job["id"])
            rel = os.path.relpath(path, MARKET).replace(os.sep, "/")
            kind, idx = rel.split("/")[0], rel.split("/")[1]
            grp = "strike, cp, " if kind == "options" else ""
            q = con.execute(f"""
                WITH t AS (SELECT * FROM read_parquet('{path}')),
                     k AS (SELECT {grp} CAST(epoch_ms((ts + 19800) * 1000::BIGINT) AS DATE) AS day, count(*) AS n FROM t GROUP BY ALL)
                SELECT (SELECT count(*) FROM t),
                       (SELECT count(DISTINCT day) FROM k),
                       (SELECT 100.0 * (1 - sum(least(n, {MINUTES_PER_DAY})) / (count(*) * {MINUTES_PER_DAY})) FROM k),
                       (SELECT count(*) - count(DISTINCT ({grp} ts)) FROM t),
                       (SELECT count(*) FROM t WHERE high < greatest(open, close) OR low > least(open, close) OR high < low),
                       (SELECT count(*) FROM t WHERE open <= 0 OR high <= 0 OR low <= 0 OR close <= 0),
                       (SELECT 100.0 * count(*) FILTER (WHERE volume = 0) / greatest(count(*), 1) FROM t),
                       (SELECT min(ts) FROM t), (SELECT max(ts) FROM t)
            """ if "volume" in [x[0] for x in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()] else f"""
                WITH t AS (SELECT * FROM read_parquet('{path}')),
                     k AS (SELECT {grp} CAST(epoch_ms((ts + 19800) * 1000::BIGINT) AS DATE) AS day, count(*) AS n FROM t GROUP BY ALL)
                SELECT (SELECT count(*) FROM t), (SELECT count(DISTINCT day) FROM k),
                       (SELECT 100.0 * (1 - sum(least(n, {MINUTES_PER_DAY})) / (count(*) * {MINUTES_PER_DAY})) FROM k),
                       (SELECT count(*) - count(DISTINCT ({grp} ts)) FROM t),
                       (SELECT count(*) FROM t WHERE high < greatest(open, close) OR low > least(open, close) OR high < low),
                       (SELECT count(*) FROM t WHERE open <= 0 OR high <= 0 OR low <= 0 OR close <= 0), NULL, (SELECT min(ts) FROM t), (SELECT max(ts) FROM t)
            """).fetchone()
            c.execute("INSERT INTO fyers_quality (path, kind, idx, rows, days, missing_pct, dup_ts, bad_ohlc, nonpos, zero_vol_pct, first_ts, last_ts) "
                      "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, to_timestamp(%s), to_timestamp(%s)) ON CONFLICT (path) DO UPDATE SET "
                      "rows = EXCLUDED.rows, days = EXCLUDED.days, missing_pct = EXCLUDED.missing_pct, dup_ts = EXCLUDED.dup_ts, bad_ohlc = EXCLUDED.bad_ohlc, "
                      "nonpos = EXCLUDED.nonpos, zero_vol_pct = EXCLUDED.zero_vol_pct, first_ts = EXCLUDED.first_ts, last_ts = EXCLUDED.last_ts, checked_at = now()",
                      (rel, kind, idx, q[0], q[1], round(q[2] or 0, 2), q[3], q[4], q[5], None if q[6] is None else round(q[6], 2), q[7], q[8]))
            c.commit()
        c.execute("DELETE FROM fyers_quality WHERE NOT (path = ANY(%s))", ([os.path.relpath(p, MARKET).replace(os.sep, "/") for p in files],))
        c.commit()
    finally:
        con.close()
    if job:
        progress(c, job["id"], step=f"{len(files)} file(s) checked")


def stored_widths(c):
    """{script: the widest option strike band (±N steps) any of its loads asked for} — its later updates keep that width (owner 2026-11-25:
    BANKNIFTY widened to ±40 for premium-based quants must not widen NIFTY / SENSEX on the evening update)"""
    out = {}
    for r in c.execute("SELECT params FROM fyers_jobs WHERE kind = 'bulk' AND status <> 'cancelled'").fetchall():
        p = r["params"] or {}
        w = int(p.get("strikes", WIDTH))
        if p.get("sets"):
            for i, v in p["sets"].items():
                if v.get("weekly") or v.get("monthly"):
                    out[i] = max(out.get(i, 0), w)
        elif p.get("options", True):
            for i in p.get("indices") or []:
                out[i] = max(out.get(i, 0), w)
    return out


def update_params(c, end=None, scope=None):
    """the plan that brings everything stored up to a date: every index and data set that has data, each from its own first day (so
    nothing older is fetched), with the strikes of the last load. scope (owner 2026-11-24, the "Up to date" tab): {"symbols": [...]} or
    {"groups": ["index", "fno", "spot"]} and {"data": ["spot", "futures", "options"]} — a stock's options only when switched on"""
    rows = c.execute("""
        SELECT m.idx, CASE WHEN m.kind <> 'opt' THEN m.kind WHEN x.expiry IS NULL AND NOT (m.idx = ANY(%(mcx)s)) THEN 'weekly' ELSE 'monthly' END AS set,
               min(m.range_from) AS first
        FROM fyers_manifest m LEFT JOIN fyers_expiries x ON m.kind = 'opt' AND x.idx = m.idx AND x.kind = 'fut' AND x.expiry = m.expiry
        WHERE m.status = 'done' AND m.source <> 'delta' GROUP BY 1, 2""", {"mcx": [k for k in fy.INDICES if is_mcx(k)]}).fetchall()      # (Delta Exchange has its own evening job)
    last = c.execute("SELECT params FROM fyers_jobs WHERE kind = 'bulk' ORDER BY id DESC LIMIT 1").fetchone()
    full_month = {r["idx"] for r in c.execute(
        "SELECT m.idx FROM fyers_manifest m JOIN fyers_expiries x ON x.idx = m.idx AND x.kind = 'fut' AND x.expiry = m.expiry WHERE m.kind = 'opt' "
        "AND m.status = 'done' GROUP BY m.idx, m.expiry HAVING min(m.range_from) < m.expiry - %s", (WINDOW["weekly"] + 4,)).fetchall()}
    sets, starts = {}, {}
    for r in rows:
        if r["set"] == "monthly" and r["idx"] not in full_month and any(x["idx"] == r["idx"] and x["set"] == "weekly" for x in rows):
            continue                                              # the month's last weekly contract, stored by the weekly load
        sets.setdefault(r["idx"], {})["futures" if r["set"] == "fut" else r["set"]] = True
        starts.setdefault(r["idx"], {})[r["set"]] = r["first"].isoformat()
    if scope:
        syms, groups = set(scope.get("symbols") or []), set(scope.get("groups") or [])
        data = set(scope.get("data") or ["spot", "futures", "options"])
        keep = {}
        for i, v in sets.items():
            m = fy.INDICES.get(i)
            if not m or (syms and i not in syms) or (groups and m["grp"] not in groups):
                continue
            w = {k: on for k, on in v.items() if (k == "spot" and "spot" in data) or (k == "futures" and "futures" in data)
                 or (k in ("weekly", "monthly") and "options" in data and m.get("options"))}
            if w:
                keep[i] = w
        sets = keep
    lp = (last or {}).get("params") or {}
    sw = stored_widths(c)
    return {"sets": sets, "starts": starts, "strikes": WIDTH, "widths": {i: sw.get(i, WIDTH) for i in sets}, "near_only": bool(lp.get("near_only")),
            "end": end}


def update(c, f, job):
    """bring everything stored up to the job's date (the data console) — only the missing days"""
    jp = job.get("params") or {}
    p = update_params(c, jp.get("end"), jp.get("pick"))
    if not p["sets"]:
        progress(c, job["id"], step="nothing stored yet — load something first")
        return
    # options of the last 30 days' expiries that Fyers answered empty are asked again, at most once a day — its archive of an expiry can
    # come late (owner 2026-11-25: SENSEX 12 / 19 Nov 2026 strikes above 81,700 empty a week after expiry, though at the money)
    c.execute("UPDATE fyers_manifest SET status = 'recheck', attempts = 1, last_error = 'empty answer — asked again (recent expiry)' WHERE kind = 'opt' "
              "AND status = 'no_data' AND expiry >= current_date - 30 AND updated_at < now() - interval '20 hours' AND idx = ANY(%s)", (list(p["sets"]),))
    c.commit()
    plan_bulk(c, f, {**job, "params": p})
    run_bulk(c, f, job)


def day_fill(c, f, job):
    """Lens Live (owner 2026-12-11: "I only have the data till the day before yesterday — how does a 2 pm entry work today?"): the trading days
    live trading is missing (params from / to), for the scripts it trades only — every stored set planned from that first missing day, so
    no older piece is asked again (a full "Up to date" also re-asks old empty pieces: 30 minutes; this: a few hundred requests)"""
    jp = job.get("params") or {}
    frm, to = jp["from"], jp.get("to") or jp["from"]
    p = update_params(c, to, jp.get("pick"))
    if not p["sets"]:
        progress(c, job["id"], step="nothing stored for these scripts yet")
        return
    p["starts"] = {i: {k: frm for k in ("spot", "fut", "weekly", "monthly")} for i in p["sets"]}
    plan_bulk(c, f, {**job, "params": p})
    run_bulk(c, f, job)


def nightly(c, f, job):
    """after the market: everything stored brought up to today — only the missing days (a few hundred requests: fits the Standard plan).
    Before anything is stored: the index minutes only."""
    if c.execute("SELECT 1 FROM fyers_manifest WHERE status = 'done' AND kind <> 'spot' LIMIT 1").fetchone():
        update(c, f, {**job, "params": {}})
        return
    today = datetime.now(fy.IST).date()
    for idx, meta in fy.INDICES.items():
        if meta["grp"] == "delta":
            continue
        last = c.execute("SELECT max(range_to) AS m FROM fyers_manifest WHERE kind = 'spot' AND idx = %s AND status IN ('done', 'no_data')", (idx,)).fetchone()["m"]
        if not last:
            continue
        frm = last + timedelta(days=1)
        if frm <= today:
            c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, range_from, range_to) VALUES ('spot', %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                      (idx, meta["spot"], frm, today))
    c.commit()
    run_bulk(c, f, job)
