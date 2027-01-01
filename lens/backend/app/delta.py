"""Delta Exchange India (owner 2027-01-01): its perpetual futures (crypto, US stocks, metals / oil) and the daily options of Bitcoin and Ether —
the data side. Live trading uses live/feeds/delta_feed.py and live/brokers/delta.py; the engine is the same one as for NSE / MCX.

  the day     17:30 … 17:29 IST, named by the date it ends on (session.DELTA) — the life of a daily option
  a script    grp 'delta' in lens_scripts: BTCUSD … , sub crypto · us · metal. Price line = the spot index, futures = the perpetual (one
              contract that never expires, stored as expiry 2099-12-31), options = the one that expires at the day's end (never weekly / monthly)
  a lot       contract value × the fixed rupee rate of a dollar (delta_settings.usd_inr) = the rupees a point of one lot (0.001 BTC → ₹0.085)
  the data    public REST candles, no sign-in: 20,000 units / 5 minutes an address, a candle request 3 → PACE requests a second here
  options     a minute without a trade takes Delta's own mark price (volume 0) instead of an hours-old last trade: no stale price, no fake profit
"""
import csv
import gzip
import hashlib
import hmac
import json
import math
import os
import shutil
import statistics
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from . import fyers as fy
from . import lab
from .session import DELTA, day_of

API = os.environ.get("DELTA_API_BASE", "https://api.india.delta.exchange").rstrip("/")
UA = "python-client"
PERP = date(2099, 12, 31)                                        # a perpetual never expires
PACE = float(os.environ.get("DELTA_PACE", "18"))                 # requests a second (3 units each: 16,200 of the 20,000 in 5 minutes)
THREADS = int(os.environ.get("DELTA_THREADS", "12"))
OPT_FROM = date(2025, 1, 1)                                      # 2024's daily options traded a few minutes a day: not a market to test on
OPT_STEP = {"BTCUSD": 200, "ETHUSD": 20}                         # the strikes around the money (measured 2024 – 2026)
OPT_WIDTH = 8                                                    # strikes below the day's low and above its high
GST = 1.18
CANDLES = 3900                                                   # minutes a request (Delta gives up to 4,000)

SCHEMA = """
CREATE TABLE IF NOT EXISTS delta_settings (
    id          SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    usd_inr     DOUBLE PRECISION NOT NULL DEFAULT 85,            -- Delta India's fixed rupees a dollar (its wallet is in rupees)
    on_         BOOLEAN NOT NULL DEFAULT true,                   -- the data switch of the Data login page
    daily_on    BOOLEAN NOT NULL DEFAULT true,                   -- the day's data each evening after 17:30
    checked_at  TIMESTAMPTZ,
    checked     JSONB NOT NULL DEFAULT '{}'::jsonb
);
INSERT INTO delta_settings (id) VALUES (1) ON CONFLICT DO NOTHING;
"""


class Offline(Exception):
    """Delta could not be reached: the job tries again later"""


class Refused(Exception):
    """Delta answered no — code = its own word (insufficient_margin, ip_not_whitelisted_for_api_key …)"""

    def __init__(self, code, context=None, http=0):
        self.code, self.context, self.http = str(code or "error"), context, http
        super().__init__(say(self.code, context))


SAY = {"invalid_api_key": "The API key is wrong or was deleted on Delta Exchange",
       "ip_not_whitelisted_for_api_key": "This computer's internet address is not on the key's allowed list (Delta Exchange → API Management)",
       "UnauthorizedApiAccess": "The key may only read — switch on Trading for it in Delta Exchange → API Management",
       "SignatureExpired": "This computer's clock is wrong (Delta Exchange accepts 5 seconds)", "expired_signature": "This computer's clock is wrong (Delta Exchange accepts 5 seconds)",
       "Signature Mismatch": "The API secret does not belong to this key", "insufficient_margin": "Not enough money in the Delta Exchange wallet",
       "order_size_exceed_available": "Not enough buyers or sellers for this size", "risk_limits_breached": "Larger than Delta Exchange allows at this leverage",
       "market_disrupted_cancel_only_mode": "Delta Exchange has paused this market (only cancelling is possible)",
       "market_disrupted_post_only_mode": "Delta Exchange is re-opening this market (orders that wait only)",
       "order_exceed_margin": "Not enough money in the Delta Exchange wallet", "immediate_liquidation": "This order would be liquidated at once",
       "open_order_not_found": "The order is no longer open", "rate_limit_exceeded": "Too many requests to Delta Exchange — waiting a moment"}


def say(code, context=None):
    return SAY.get(code) or f"Delta Exchange: {str(code).replace('_', ' ')}"


# ── requests ──
_LOCK, _NEXT, _HOLD = threading.Lock(), [0.0], [0.0]


def _pace():
    """every thread's requests evenly over time; after a "too many requests" all of them wait until Delta's own reset time"""
    with _LOCK:
        now = time.monotonic()
        at = max(now, _NEXT[0], _HOLD[0])
        _NEXT[0] = at + 1 / PACE
    if at > now:
        time.sleep(at - now)


def sign(secret, method, path, query="", body="", at=None):
    """(timestamp, signature) — HMAC-SHA256 of method + timestamp + path + ?query + body, in hex (docs: Signing a Message)"""
    ts = str(int(at if at is not None else time.time()))
    return ts, hmac.new(secret.encode(), (method + ts + path + query + body).encode(), hashlib.sha256).hexdigest()


def call(path, query=None, method="GET", body=None, key=None, secret=None, timeout=25, tries=4, base=None):
    """one request → its "result" (or the whole answer with full=…). Reading is asked again after a network drop; an order NEVER is (tries=1)"""
    q = ("?" + urllib.parse.urlencode(query)) if query else ""
    data = json.dumps(body, separators=(",", ":")) if body is not None else ""
    last = None
    for k in range(tries):
        if not key:
            _pace()
        h = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
        if data:
            h["Content-Type"] = "application/json"
        if key:
            ts, sg = sign(secret, method, path, q, data)
            h.update({"api-key": key, "timestamp": ts, "signature": sg})
        try:
            with urllib.request.urlopen(urllib.request.Request((base or API) + path + q, data=data.encode() or None, headers=h, method=method), timeout=timeout) as r:
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                if (e.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                j = json.loads(raw)
            except (ValueError, OSError):
                j = {}
            if e.code == 429 and method == "GET":
                try:
                    wait = min(300.0, float(e.headers.get("X-RATE-LIMIT-RESET") or 5000) / 1000) + 0.5
                except ValueError:
                    wait = 5.5
                _HOLD[0] = max(_HOLD[0], time.monotonic() + wait)
                last = Refused("rate_limit_exceeded", http=429)
                if key:
                    raise last from None
                continue
            er = j.get("error")
            code, ctx = (er.get("code"), er.get("context")) if isinstance(er, dict) else (er, j.get("message"))
            if e.code >= 500 and method == "GET":
                last = Offline(f"Delta Exchange answered {e.code}")
                time.sleep(1 + k)
                continue
            raise Refused(code or ("rate_limit_exceeded" if e.code == 429 else f"HTTP {e.code}"), ctx, e.code) from None
        except (OSError, ValueError, EOFError) as e:               # (also timeouts, cut answers)
            last = Offline(f"Delta Exchange could not be reached ({e.__class__.__name__})")
            if method != "GET":
                break
            time.sleep(1 + 2 * k)
    raise last


def candles(symbol, t0, t1, res="1m"):
    """[(ts, open, high, low, close, volume | None)] oldest first, t0 ≤ ts < t1"""
    r = call("/v2/history/candles", {"symbol": symbol, "resolution": res, "start": int(t0), "end": int(t1) - 1}).get("result") or []
    return sorted({x["time"]: (x["time"], x["open"], x["high"], x["low"], x["close"], x.get("volume")) for x in r
                   if t0 <= x["time"] < t1 and x.get("close") is not None}.values())


# ── the days ──
def day_start(d):
    """epoch second of 17:30 IST that begins the day `d` (the evening before)"""
    return int(datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp()) - 86400


def last_done(now=None):
    """the last day that is over (its 17:30 has passed)"""
    return day_of(DELTA, now or datetime.now(fy.IST)) - timedelta(days=1)


# ── the scripts ──
STOCK_TAG, METAL_TAG = "xStock", "metal"


def settings(c):
    c.execute(SCHEMA)
    return c.execute("SELECT * FROM delta_settings WHERE id = 1").fetchone()


def worth(r):
    """a crypto worth trading (owner: "I don't want the unwanted cryptos"): half a year of history, $1 lakh traded on a normal day, a trade in
    every fifth minute, moves ≥ 3 % a day, the gap between buyer and seller ≤ 0.2 %"""
    return r["days"] >= 180 and r["turnover"] >= 100_000 and r["live"] >= 20 and r["range"] >= 3 and r["spread"] <= 0.2


def _measure(p, t, now):
    s, cv = p["symbol"], float(p["contract_value"])
    ds = candles(s, now - 86400 * 1900, now, "1d")[:-1]
    mi = candles(s, now - 2 * 86400, now)
    last = ds[-60:]
    q = t.get("quotes") or {}
    b, a = float(q.get("best_bid") or 0), float(q.get("best_ask") or 0)
    return {"days": len(ds), "first": ds[0][0] if ds else None, "turnover": statistics.median([(x[5] or 0) * cv * x[4] for x in last]) if last else 0,
            "range": statistics.median([(x[2] - x[3]) / x[4] * 100 for x in last if x[4]]) if last else 0,
            "live": 100 * sum(1 for x in mi if x[5]) / max(1, len(mi)), "spread": (a - b) / a * 100 if a else 99.0}


def refresh(c, log=print):
    """the perpetuals from Delta's own list → lens_scripts: every US stock, every metal / oil, the cryptos worth trading. One once loaded stays;
    the fee, tick, lot and limits follow the list"""
    st = settings(c)
    ps = [p for p in call("/v2/products", {"contract_types": "perpetual_futures", "page_size": 1000})["result"] if p.get("state", "live") == "live"]
    ts = {t["symbol"]: t for t in call("/v2/tickers", {"contract_types": "perpetual_futures"})["result"]}
    now = int(time.time())
    with ThreadPoolExecutor(THREADS) as ex:
        ms = list(ex.map(lambda p: _measure(p, ts.get(p["symbol"]) or {}, now), ps))
    have = {r["symbol"]: r for r in c.execute("SELECT symbol, active FROM lens_scripts WHERE grp = 'delta'").fetchall()}
    taken = {r["symbol"] for r in c.execute("SELECT symbol FROM lens_scripts WHERE grp <> 'delta'").fetchall()}
    opts = call("/v2/products", {"contract_types": "call_options", "page_size": 1000})["result"]
    otick, ofee = {}, {}
    for o in opts:
        u = (o.get("underlying_asset") or {}).get("symbol", "") + "USD"
        otick[u] = float(o["tick_size"])
        ofee[u] = {"rate": float(o["taker_commission_rate"]), "cap": float((o.get("product_specs") or {}).get("premium_commission_rate") or 0)}
    n = {"crypto": 0, "us": 0, "metal": 0}
    for p, m in zip(ps, ms):
        s, tags = p["symbol"], (ts.get(p["symbol"]) or {}).get("tags") or []
        sub = "us" if STOCK_TAG in tags else "metal" if METAL_TAG in tags or s in ("SILVERUSD", "OILUSD", "XAUTUSD", "SLVONUSD", "PAXGUSD") else "crypto"
        if s in taken or not m["first"] or (sub == "crypto" and s not in have and not worth(m)):
            continue
        n[sub] += 1
        cv = float(p["contract_value"])
        first = day_of(DELTA, datetime.fromtimestamp(m["first"], fy.IST)) + timedelta(days=2)       # its first whole day
        info = {"id": p["id"], "cv": cv, "index": (p.get("spot_index") or {}).get("symbol"), "taker": float(p["taker_commission_rate"]),
                "maker": float(p["maker_commission_rate"]), "margin": float(p.get("initial_margin") or 0), "leverage": float(p.get("default_leverage") or 1),
                "max_size": p.get("position_size_limit"), "turnover": round(m["turnover"]), "range": round(m["range"], 2), "spread": round(m["spread"], 4),
                "funding_h": round(int((p.get("product_specs") or {}).get("rate_exchange_interval") or 28800) / 3600), "opt": ofee.get(s) if s in OPT_STEP else None}
        name = (p.get("underlying_asset") or {}).get("name") or s
        c.execute("INSERT INTO lens_scripts (symbol, name, grp, sub, spot, step, lot, unit, tick_opt, tick_fut, options_on, first_day, info, added_by) VALUES "
                  "(%s, %s, 'delta', %s, %s, %s, 1, %s, %s, %s, %s, %s, %s::jsonb, 'delta list') ON CONFLICT (symbol) DO UPDATE SET name = EXCLUDED.name, "
                  "sub = EXCLUDED.sub, spot = EXCLUDED.spot, step = EXCLUDED.step, unit = EXCLUDED.unit, tick_opt = EXCLUDED.tick_opt, tick_fut = EXCLUDED.tick_fut, "
                  "first_day = LEAST(lens_scripts.first_day, EXCLUDED.first_day), info = EXCLUDED.info, updated_at = now()",
                  (s, name.replace(" xStock", "").replace(" bStocks Token", ""), sub, f"DELTA:{s}", OPT_STEP.get(s, 1), cv * st["usd_inr"], otick.get(s, 0) if s in OPT_STEP else 0, float(p["tick_size"]),
                   s in OPT_STEP, first, json.dumps(info)))
        c.execute("INSERT INTO lot_sizes (idx, lot, unit, source, updated_at) VALUES (%s, 1, %s, %s, now()) ON CONFLICT (idx) DO UPDATE SET lot = 1, "
                  "unit = EXCLUDED.unit, source = EXCLUDED.source, updated_at = now()", (s, cv * st["usd_inr"], f"Delta Exchange ({cv:g} a lot, ₹{st['usd_inr']:g} a dollar)"))
    c.commit()
    fy._SCRIPTS_AT[0] = 0.0
    fy.load_scripts(c)
    log(f"Delta Exchange: {n['crypto']} cryptos, {n['us']} US stocks, {n['metal']} metals / oil")
    return n


def set_rate(c, rate):
    """another rupee rate → every lot follows"""
    c.execute("UPDATE delta_settings SET usd_inr = %s WHERE id = 1", (rate,))
    for r in c.execute("SELECT symbol, info FROM lens_scripts WHERE grp = 'delta'").fetchall():
        u = float(r["info"]["cv"]) * rate
        c.execute("UPDATE lens_scripts SET unit = %s WHERE symbol = %s", (u, r["symbol"]))
        c.execute("UPDATE lot_sizes SET unit = %s, source = %s, updated_at = now() WHERE idx = %s", (u, f"Delta Exchange ({r['info']['cv']:g} a lot, ₹{rate:g} a dollar)", r["symbol"]))
    c.commit()
    fy._SCRIPTS_AT[0] = 0.0


def cost_pct(idx, option=False):
    """what every entry and every exit of a Delta quant pays at least, in % of the price: Delta's fee with GST and, on a perpetual, half the gap
    between its buy and its sell price (owner: "no fake profits") — engine/strategy.py never lets a backtest or a search count less"""
    i = (fy.INDICES.get(idx) or {}).get("info") or {}
    return fee_pct(idx, option) if option else round(fee_pct(idx) + float(i.get("spread") or 0) / 2, 3)


def fee_pct(idx, option=False, price=None, spot=None):
    """Delta's fee with GST in % of the traded price, one side — what a backtest must pay. An option's is on the coin's price, at most a part
    of the premium (without prices: a normal at-the-money daily option ≈ 1 % of the coin)"""
    i = (fy.INDICES.get(idx) or {}).get("info") or {}
    if not option:
        return round(100 * float(i.get("taker") or 0.0005) * GST, 3)
    o = i.get("opt") or {"rate": 0.0001, "cap": 0.035}
    x = o["rate"] * (spot / price if price and spot else 100)
    return round(100 * (min(x, o["cap"]) if o["cap"] else x) * GST, 2)


# ── the files ──
def _write(path, rows, head):
    """rows → one Parquet file (atomic); head = [(name, type)], ts first"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", dir="/tmp") as f:
        csv.writer(f).writerows(rows)
        tmp = f.name
    con = lab.duck()
    try:
        cols = ", ".join(f"TRY_CAST(c{i} AS {t}) AS {n}" for i, (n, t) in enumerate(head))
        by = ", ".join(n for n, _ in head if n in ("strike", "cp", "ts"))
        con.execute(f"COPY (SELECT {cols} FROM read_csv('{tmp}', header=false, all_varchar=true, names={[f'c{i}' for i in range(len(head))]}) ORDER BY {by}) "
                    f"TO '{path}.part' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)")
    finally:
        con.close()
        os.remove(tmp)
    os.replace(path + ".part", path)
    return len(rows), os.path.getsize(path)


BAR = [("ts", "INTEGER"), ("open", "FLOAT"), ("high", "FLOAT"), ("low", "FLOAT"), ("close", "FLOAT"), ("volume", "BIGINT")]
OPT = [("ts", "INTEGER"), ("strike", "INTEGER"), ("cp", "VARCHAR"), *BAR[1:]]


def _mark(c, kind, idx, symbol, frm, to, rows, size, path, expiry=None):
    """the piece in the data console's list: one row per script and data set (an option: per day)"""
    r = c.execute("SELECT id, range_from, range_to, rows FROM fyers_manifest WHERE symbol = %s AND kind = %s ORDER BY id LIMIT 1", (symbol, kind)).fetchone()
    if r and kind != "opt":
        c.execute("UPDATE fyers_manifest SET range_from = %s, range_to = %s, rows = rows + %s, bytes = %s, status = 'done', path = %s, updated_at = now() WHERE id = %s",
                  (min(frm, r["range_from"]), max(to, r["range_to"]), rows, size, path, r["id"]))
    else:
        c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, range_from, range_to, status, rows, bytes, path, source) VALUES (%s, %s, %s, %s, %s, %s, 'done', %s, %s, %s, 'delta') "
                  "ON CONFLICT (symbol, range_from, range_to) DO UPDATE SET rows = EXCLUDED.rows, bytes = EXCLUDED.bytes, status = 'done', updated_at = now()",
                  (kind, idx, symbol, expiry, frm, to, rows, size, path))
    c.commit()


def _minutes(symbol, t0, t1, ex):
    spans = [(t, min(t + CANDLES * 60, t1)) for t in range(t0, t1, CANDLES * 60)]
    return [r for part in ex.map(lambda s: candles(symbol, *s), spans) for r in part]


def _stored_to(c, symbol):
    r = c.execute("SELECT range_to AS d FROM fyers_manifest WHERE symbol = %s AND status = 'done' ORDER BY range_to DESC LIMIT 1", (symbol,)).fetchone()
    return r["d"] if r else None


def load_script(c, idx, ex, step=lambda m: None, upto=None, chunk=60):
    """the perpetual's and the spot index's minutes of every whole day not stored yet, oldest first — stopped anywhere, it goes on from there"""
    m = fy.INDICES[idx]
    upto = upto or last_done()
    have = _stored_to(c, f"PERP:{idx}")
    d0 = have + timedelta(days=1) if have else date.fromisoformat(m["fno_from"])
    n = 0
    while d0 <= upto:
        d1 = min(d0 + timedelta(days=chunk - 1), upto)
        step(f"{idx}: {d0:%d %b %Y} – {d1:%d %b %Y}")
        t0, t1 = day_start(d0), day_start(d1) + 86400
        fut = _minutes(idx, t0, t1, ex)
        if fut:
            spot = _minutes(m["info"]["index"], t0, t1, ex) if m["info"].get("index") else []
            # a day whose index has less than half its minutes takes the perpetual's own prices as its price line (a US stock's index, old days)
            per = {}
            for r in spot:
                per.setdefault((r[0] - t0) // 86400, []).append(r)
            fd = {}
            for r in fut:
                fd.setdefault((r[0] - t0) // 86400, []).append(r)
            line = [(*r[:5], 0) for k in sorted(fd) for r in (per[k] if len(per.get(k, ())) >= 720 else fd[k])]
            p = os.path.join(lab.MARKET, "futures", idx, f"{PERP.isoformat()}.parquet")
            new = p if not os.path.exists(p) else p + ".new.parquet"
            if new != p:
                _write(os.path.join(tempfile.gettempdir(), f"{idx}.new.parquet"), [(*r[:5], int(r[5] or 0)) for r in fut], BAR)
                lab.merge_into(p, os.path.join(tempfile.gettempdir(), f"{idx}.new.parquet"))
            else:
                _write(p, [(*r[:5], int(r[5] or 0)) for r in fut], BAR)
            sp = os.path.join(lab.MARKET, "spot", idx, f"{d0.isoformat()}_{d1.isoformat()}.parquet")
            _, size = _write(sp, line, BAR)
            sdir = os.path.dirname(sp)
            _mark(c, "spot", idx, f"INDEX:{idx}", d0, d1, len(line), sum(os.path.getsize(os.path.join(sdir, f)) for f in os.listdir(sdir)), sdir)
            _mark(c, "fut", idx, f"PERP:{idx}", d0, d1, len(fut), os.path.getsize(p), p, PERP)
            n += len(fut)
        d0 = d1 + timedelta(days=1)
    return n


def _ranges(idx, d0, d1):
    """{day: (low, high)} of the stored price line"""
    sdir = os.path.join(lab.MARKET, "spot", idx)
    fs = [os.path.join(sdir, f) for f in sorted(os.listdir(sdir)) if f.endswith(".parquet") and f[11:21] >= d0.isoformat() and f[:10] <= d1.isoformat()] if os.path.isdir(sdir) else []
    if not fs:
        return {}
    con = lab.duck()
    try:
        t0 = day_start(d0)
        q = con.execute(f"SELECT (ts - {t0}) // 86400 AS k, min(low), max(high) FROM read_parquet({json.dumps(fs)}) WHERE ts >= {t0} AND ts < {day_start(d1) + 86400} GROUP BY 1").fetchall()
    finally:
        con.close()
    return {d0 + timedelta(days=int(k)): (lo, hi) for k, lo, hi in q}


def option_symbol(idx, cp, strike, d):
    return f"{'C' if cp in ('CE', 'C') else 'P'}-{idx[:-3]}-{int(strike) if float(strike).is_integer() else strike}-{d:%d%m%y}"


def option_day(idx, d, lo, hi, ex):
    """one day's daily options: [(ts, strike, CE | PE, open, high, low, close, volume)] — the strikes around the day's range"""
    st = OPT_STEP[idx]
    ks = [k * st for k in range(math.floor(lo / st) - OPT_WIDTH, math.ceil(hi / st) + OPT_WIDTH + 1)]
    t0, t1 = day_start(d), day_start(d) + 86400

    def one(x):
        k, cp = x
        s = option_symbol(idx, cp, k, d)
        tr = {r[0]: r for r in candles(s, t0, t1)}
        if not any(r[5] for r in tr.values()):                    # never listed, or nobody traded it that day: no market to test on
            return []
        out = {r[0]: (r[0], k, cp, *r[1:5], 0) for r in candles("MARK:" + s, t0, t1)}
        for t, r in tr.items():
            if r[5] or t not in out:
                out[t] = (t, k, cp, *r[1:5], int(r[5] or 0))
        return [out[t] for t in sorted(out)]
    return [r for part in ex.map(one, [(k, cp) for k in ks for cp in ("CE", "PE")]) for r in part]


def load_options(c, idx, ex, step=lambda m: None, upto=None, frm=None):
    upto = upto or last_done()
    have = {r["expiry"] for r in c.execute("SELECT expiry FROM fyers_manifest WHERE idx = %s AND kind = 'opt' AND status IN ('done', 'no_data')", (idx,)).fetchall()}
    d0 = max(frm or OPT_FROM, date.fromisoformat(fy.INDICES[idx]["fno_from"]))
    want = [d for d in (upto - timedelta(days=k) for k in range((upto - d0).days + 1)) if d not in have]      # newest first: soon useful
    if not want:
        return 0
    rng, n = _ranges(idx, want[-1], want[0]), 0
    for i, d in enumerate(want):
        if d not in rng:
            continue
        step(f"{idx} daily options: {d:%d %b %Y} ({i + 1} of {len(want)})")
        rows = option_day(idx, d, *rng[d], ex)
        p = os.path.join(lab.MARKET, "options", idx, f"{d.isoformat()}.parquet")
        size = _write(p, rows, OPT)[1] if rows else 0
        _mark(c, "opt", idx, f"DAILY:{idx}:{d.isoformat()}", d, d, len(rows), size, p, d)
        n += len(rows)
    return n


def job(c, f, j):
    """worker kinds delta_load (the scripts picked, or all) and delta_daily (each evening): the list, then the perpetuals, then the options"""
    p = j.get("params") or {}
    if p.get("refresh", True):
        lab.progress(c, j["id"], step="reading Delta Exchange's list")
        refresh(c)
    pick = [s for s in (p.get("symbols") or [k for k, v in fy.INDICES.items() if v.get("grp") == "delta" and (not p.get("subs") or v.get("sub") in p["subs"])]) if s in fy.INDICES]
    first = ["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]
    pick.sort(key=lambda s: (first.index(s) if s in first else 9, {"metal": 0, "us": 1}.get(fy.INDICES[s]["sub"], 2), s))
    what = p.get("data") or ["futures", "options"]
    total = (len(pick) if "futures" in what else 0) + (len([s for s in pick if s in OPT_STEP]) if "options" in what else 0)
    done = [0]
    rows = 0

    def step(m):
        lab.job_check(c, j["id"])
        lab.progress(c, j["id"], step=m, done=done[0], total=total, rows=rows)
    with ThreadPoolExecutor(THREADS) as ex:
        if "futures" in what:
            for s in pick:
                rows += load_script(c, s, ex, step)
                done[0] += 1
        if rows:
            lab.blocks_sync(c, after=j["kind"])                   # the futures are usable while the options still load
        if "options" in what:
            for s in [x for x in OPT_STEP if x in pick]:
                rows += load_options(c, s, ex, step)
                done[0] += 1
    lab.progress(c, j["id"], step="finished", done=total, total=total, rows=rows)


def due(c):
    """each evening from 17:40 IST: the day that just ended — once anything of Delta is stored"""
    n = datetime.now(fy.IST)
    if (n.hour, n.minute) < (17, 40):
        return
    st = settings(c)
    if not st["on_"] or not st["daily_on"] or not c.execute("SELECT 1 FROM fyers_manifest WHERE source = 'delta' LIMIT 1").fetchone() \
            or c.execute("SELECT 1 FROM fyers_jobs WHERE kind IN ('delta_daily', 'delta_load') AND (status IN ('queued', 'running', 'waiting') OR (kind = 'delta_daily' "
                         "AND created_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Kolkata') + interval '17 hours 40 minutes') AT TIME ZONE 'Asia/Kolkata'))").fetchone():
        c.commit()
        return
    syms = [r["idx"] for r in c.execute("SELECT DISTINCT idx FROM fyers_manifest WHERE source = 'delta'").fetchall()]
    c.execute("INSERT INTO fyers_jobs (kind, params, by_admin) VALUES ('delta_daily', %s::jsonb, 'schedule')", (json.dumps({"symbols": syms}),))
    c.commit()


def drop(c, idx):
    """one script's stored data (the console's Delete)"""
    for k in ("spot", "futures", "options"):
        shutil.rmtree(os.path.join(lab.MARKET, k, idx), ignore_errors=True)
    c.execute("DELETE FROM fyers_manifest WHERE idx = %s AND source = 'delta'", (idx,))
    c.commit()


# ── the console (Hyperplane ⚙ Admin → Lens admin → Delta Exchange, and the Data login page) ──
def env_key():
    """(key, secret) of the owner's own key from lens/.env — only the api service gets it; the second name is the owner's spelling of the secret"""
    return (os.environ.get("DELTA_API_KEY") or "").strip(), (os.environ.get("DELTA_API_SECRET") or os.environ.get("DELAT_API_SECRET") or "").strip()


def key_check(key, secret, rate=85.0, base=None):
    """does the key answer, and the free money: {ok, note, wallet in rupees, ip} — reading only, nothing is placed"""
    out = {"ok": False, "note": "", "wallet": None}
    try:
        r = call("/v2/wallet/balances", key=key, secret=secret, tries=2, base=base)
    except Refused as e:
        out["note"] = str(e)
        ctx = e.context if isinstance(e.context, dict) else {}
        if e.code == "ip_not_whitelisted_for_api_key":
            out["ip"] = ctx.get("client_ip")
            if out["ip"]:
                out["note"] = f"Delta Exchange sees this computer as {out['ip']}, which is not on the key's allowed list (Delta Exchange → API Management)"
        return out
    except Offline as e:
        out["note"] = str(e)
        return out
    rows = r.get("result") or []
    rupees = sum(float(w.get("available_balance_inr") or 0) for w in rows)
    if not rupees:
        rupees = sum(float(w.get("available_balance") or 0) * (1 if w.get("asset_symbol") == "INR" else rate) for w in rows if w.get("asset_symbol") in ("INR", "USD", "USDT"))
    out.update(ok=True, wallet=round(rupees, 2), note="Working")
    return out


def console(c):
    """everything the console shows: the settings, each script with what is stored, the totals, the jobs"""
    st = settings(c)
    rows = c.execute("SELECT idx, kind, min(range_from) AS a, max(range_to) AS b, sum(rows)::bigint AS n, sum(bytes)::bigint AS bytes, count(*) AS days FROM fyers_manifest "
                     "WHERE source = 'delta' AND status = 'done' GROUP BY 1, 2").fetchall()
    by = {}
    for r in rows:
        by.setdefault(r["idx"], {})[r["kind"]] = {"from": r["a"], "to": r["b"], "rows": r["n"] or 0, "bytes": r["bytes"] or 0, "days": r["days"]}
    out = []
    for k, v in fy.INDICES.items():
        if v.get("grp") == "delta":
            i = v.get("info") or {}
            out.append({"k": k, "name": v.get("name", k), "sub": v.get("sub"), "from": v.get("fno_from"), "unit": v.get("unit"), "options": k in OPT_STEP, "turnover": i.get("turnover"),
                        "fee": round(fee_pct(k), 4), "sets": by.get(k) or {}})
    out.sort(key=lambda x: ({"crypto": 0, "us": 1, "metal": 2}.get(x["sub"], 3), -(x["turnover"] or 0)))
    jobs = c.execute("SELECT id, kind, params, status, message, progress, by_admin, created_at, started_at, ended_at FROM fyers_jobs WHERE kind LIKE 'delta_%%' ORDER BY id DESC LIMIT 12").fetchall()
    return {"settings": {"usd_inr": st["usd_inr"], "on": st["on_"], "daily_on": st["daily_on"], "checked_at": st["checked_at"], "checked": st["checked"] or {}, "key_set": all(env_key())},
            "scripts": out, "jobs": jobs, "last_day": last_done(), "opt_from": OPT_FROM}


OPEN = "('queued', 'running', 'waiting', 'paused')"


def act(c, action, b, who):
    """settings · check · load — ValueError = the sentence for the admin"""
    settings(c)
    if action == "settings":
        if b.get("usd_inr") is not None:
            v = float(b["usd_inr"])
            if not 50 <= v <= 200:
                raise ValueError("Give the rupees for one dollar, between 50 and 200")
            set_rate(c, round(v, 4))
        if b.get("on") is not None:
            c.execute("UPDATE delta_settings SET on_ = %s WHERE id = 1", (bool(b["on"]),))
        if b.get("daily_on") is not None:
            c.execute("UPDATE delta_settings SET daily_on = %s WHERE id = 1", (bool(b["daily_on"]),))
    elif action == "check":
        key, secret = env_key()
        try:
            call("/v2/products/BTCUSD", tries=2)
            prices = "Working"
        except (Refused, Offline) as e:
            prices = str(e)
        r = key_check(key, secret, settings(c)["usd_inr"]) if key and secret else {"ok": None, "note": "No key in the settings file"}
        c.execute("UPDATE delta_settings SET checked_at = now(), checked = %s WHERE id = 1", (json.dumps({"prices": prices, "prices_ok": prices == "Working", "key": r}),))
    elif action == "load":
        if c.execute(f"SELECT 1 FROM fyers_jobs WHERE kind LIKE 'delta_%%' AND status IN {OPEN}").fetchone():
            raise ValueError("A Delta Exchange load is already running — let it finish, or cancel it first")
        syms = [s for s in (b.get("symbols") or []) if (fy.INDICES.get(s) or {}).get("grp") == "delta"]
        subs = [s for s in (b.get("subs") or []) if s in ("crypto", "us", "metal")]
        data = [d for d in (b.get("data") or ["futures", "options"]) if d in ("futures", "options")]
        if b.get("symbols") and not syms or not data:
            raise ValueError("Choose what to load")
        if not settings(c)["on_"]:
            raise ValueError("Delta Exchange is switched off")
        c.execute("INSERT INTO fyers_jobs (kind, params, by_admin) VALUES ('delta_load', %s, %s)", (json.dumps({"symbols": syms or None, "subs": subs or None, "data": data, "refresh": True}), who))
    else:
        raise LookupError(action)
