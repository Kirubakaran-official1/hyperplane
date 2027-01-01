"""Fyers connection for the Data Lab (Phase 3) — plain HTTPS calls (the addresses of the official fyers-apiv3 3.3.0 library), no SDK:
less to install, less memory, faster start.

  settings   one row: app ID, app secret (encrypted), redirect address, plan (standard / prime), access token (encrypted), consent
  calls      every call to Fyers is logged (fyers_calls: endpoint, symbol, status, code, milliseconds, rows) — usage and limits come from it
  limits     a limiter at 80% of the plan's published limits (per second / minute / day, and Standard's 10 expired-contract minute calls a
             day); -429 (limit hit) → wait and try again, doubling the wait
  secrets    the app secret and the daily access token are sealed with AES-256-GCM, the key derived from LENS_SECRET; they never leave
             the server (the admin screens see only "set" / "connected")
"""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

IST = timezone(timedelta(hours=5, minutes=30))
# Fyers' own sign-in landing page (the default Redirect URL of a Fyers app): it only shows the address with the code, so the admin
# copies that address from the browser bar and pastes it into the Data Lab (owner 2026-11-21: "this is my redirect URL … it works")
FYERS_PAGE = "https://trade.fyers.in/api-login/redirect-uri/index.html"
# Fyers sits behind Cloudflare, which refuses Python's default "Python-urllib" identity (error 1010, HTTP 403 — owner 2026-11-21:
# "Fyers did not accept the sign-in: 403"); every request names itself
UA = "Mozilla/5.0 (X11; Linux x86_64) HyperplaneLens/1.0"
API = os.environ.get("FYERS_API_BASE", "https://api-t1.fyers.in")
# Fyers' public symbol lists (no sign-in, not counted against the plan): today's contracts with their expiry dates and lot sizes
SYMBOLS = os.environ.get("FYERS_SYMBOLS_BASE", "https://public.fyers.in/sym_details")
# published plan limits (FYERS, Nov 2026) — the limiter uses 80% of them
PLANS = {
    "standard": {"per_sec": 5, "per_min": 50, "per_day": 5000, "expired_per_day": 10},
    "prime": {"per_sec": 10, "per_min": 500, "per_day": 500000, "expired_per_day": None},
}
SHARE = 0.8
# Fyers (API standards, Nov 2026): "if the per-minute rate limit is exceeded more than 3 times in a day, the user is blocked for the rest
# of the day" — so after a limit hit the next request waits a whole minute, and after 2 hits in a day the Data Lab stops until tomorrow
LIMIT_WAIT = int(os.environ.get("FYERS_LIMIT_WAIT", "65"))
MAX_LIMIT_HITS = 2
BASE_INDICES = {   # underlying (spot) symbol, option strike step, first day of expired F&O minute data, first day of 1-minute index data (Prime)
    "NIFTY": {"spot": "NSE:NIFTY50-INDEX", "step": 50, "fno_from": "2018-10-10", "spot_from": "2017-07-01"},
    "BANKNIFTY": {"spot": "NSE:NIFTYBANK-INDEX", "step": 100, "fno_from": "2018-10-10", "spot_from": "2017-07-01"},
    "SENSEX": {"spot": "BSE:SENSEX-INDEX", "step": 100, "fno_from": "2023-08-07", "spot_from": "2017-07-01"},
}

# every script Lens knows (owner 2026-11-24: "the data console for all the stocks — index, F&O, spot"): the indices above plus the rows of
# lens_scripts — the F&O stocks (spot + futures; their options only when switched on by hand) and the other F&O indices, from Fyers' public
# symbol lists (refresh_scripts). One dict, updated in place, so every module sees the same list (load_scripts).
INDICES = {k: {**v, "grp": "index", "name": k, "options": True, "lot": 0} for k, v in BASE_INDICES.items()}
SCRIPTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS lens_scripts (
    symbol      TEXT PRIMARY KEY,                      -- the underlying as Fyers names it: RELIANCE, M&M, FINNIFTY …
    name        TEXT NOT NULL DEFAULT '',
    grp         TEXT NOT NULL CHECK (grp IN ('index', 'fno', 'spot')),
    spot        TEXT NOT NULL,                         -- NSE:RELIANCE-EQ · NSE:FINNIFTY-INDEX
    step        DOUBLE PRECISION NOT NULL DEFAULT 1,   -- option strike step
    lot         INTEGER NOT NULL DEFAULT 1,
    options_on  BOOLEAN NOT NULL DEFAULT false,        -- a stock's options are loaded only when the admin switches them on
    active      BOOLEAN NOT NULL DEFAULT true,
    added_by    TEXT NOT NULL DEFAULT 'fyers list',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""
_SCRIPTS_AT = [0.0]
# round 58 (owner 2026-11-28: "bring the commodities — gold, silver and crude oil first, then the others"): MCX commodities are scripts of
# the group 'commodity' — spot = their nearest live futures contract (the name Fyers' expired-data calls take for MCX: MCX:GOLD26DECFUT;
# MCX:GOLD and MCX:GOLD-INDEX are refused), lot = qtyMultiplier (rupees a point a lot), their own price steps (tickSize)
SCRIPTS_MIGRATE = """
ALTER TABLE lens_scripts ADD COLUMN IF NOT EXISTS tick_opt DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE lens_scripts ADD COLUMN IF NOT EXISTS tick_fut DOUBLE PRECISION NOT NULL DEFAULT 0;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'lens_scripts_grp_check' AND pg_get_constraintdef(oid) NOT LIKE '%commodity%') THEN
    ALTER TABLE lens_scripts DROP CONSTRAINT lens_scripts_grp_check;
    ALTER TABLE lens_scripts ADD CONSTRAINT lens_scripts_grp_check CHECK (grp IN ('index', 'fno', 'spot', 'commodity'));
  END IF;
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'lens_scripts_grp_check' AND pg_get_constraintdef(oid) NOT LIKE '%delta%') THEN
    ALTER TABLE lens_scripts DROP CONSTRAINT lens_scripts_grp_check;
    ALTER TABLE lens_scripts ADD CONSTRAINT lens_scripts_grp_check CHECK (grp IN ('index', 'fno', 'spot', 'commodity', 'delta'));
  END IF;
END $$;
-- Delta Exchange (2027-01-01): sub = crypto · us · metal, unit = the rupees a point of one lot (its lots are small: 0.001 BTC), first_day
ALTER TABLE lens_scripts ADD COLUMN IF NOT EXISTS sub TEXT NOT NULL DEFAULT '';
ALTER TABLE lens_scripts ADD COLUMN IF NOT EXISTS unit DOUBLE PRECISION;
ALTER TABLE lens_scripts ADD COLUMN IF NOT EXISTS first_day DATE;
ALTER TABLE lens_scripts ADD COLUMN IF NOT EXISTS info JSONB NOT NULL DEFAULT '{}'::jsonb;
"""
_MIGRATED = [False]
MCX_FROM = "2018-10-11"                                          # Fyers' first day of expired MCX F&O data (its docs, Nov 2026)
COMMODITY_MAJOR = ("GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM")       # the owner's: options on from the start
COMMODITY_NAMES = {"GOLD": "Gold", "GOLDM": "Gold Mini", "SILVER": "Silver", "SILVERM": "Silver Mini", "CRUDEOIL": "Crude Oil",
                   "CRUDEOILM": "Crude Oil Mini", "NATURALGAS": "Natural Gas", "NATGASMINI": "Natural Gas Mini", "COPPER": "Copper", "ZINC": "Zinc",
                   "ZINCMINI": "Zinc Mini", "ALUMINIUM": "Aluminium", "ALUMINI": "Aluminium Mini", "LEAD": "Lead", "LEADMINI": "Lead Mini",
                   "NICKEL": "Nickel", "SILVERMIC": "Silver Micro", "SILVER100": "Silver 100 g", "GOLDPETAL": "Gold Petal", "GOLDGUINEA": "Gold Guinea",
                   "GOLDTEN": "Gold Ten", "MENTHAOIL": "Mentha Oil", "COTTON": "Cotton", "COTTONOIL": "Cotton Oil", "CARDAMOM": "Cardamom",
                   "KAPAS": "Kapas", "STEELREBAR": "Steel Rebar", "SUNOIL": "Sunflower Oil", "ELECDMBL": "Electricity"}
# a stock's splits and bonuses (blocks.detect_actions finds the plain ones; the admin adds or switches off others): ratio = price after ÷ before
CORP_SCHEMA = """
CREATE TABLE IF NOT EXISTS lens_corp_actions (
    symbol      TEXT NOT NULL,
    ex_date     DATE NOT NULL,
    ratio       DOUBLE PRECISION NOT NULL CHECK (ratio > 0 AND ratio < 1),
    source      TEXT NOT NULL DEFAULT 'admin',              -- detected · admin
    on_         BOOLEAN NOT NULL DEFAULT true,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, ex_date)
);
"""


def load_scripts(c, max_age=30):
    """the script list from lens_scripts (at most every max_age seconds) into INDICES — the three base indices always first"""
    if time.monotonic() - _SCRIPTS_AT[0] < max_age:
        return INDICES
    c.execute(SCRIPTS_SCHEMA)
    if not _MIGRATED[0]:
        c.execute("SELECT pg_advisory_xact_lock(58058)")             # (several processes start together)
        c.execute(SCRIPTS_MIGRATE)
        _MIGRATED[0] = True
    rows = c.execute("SELECT * FROM lens_scripts WHERE active ORDER BY grp, symbol").fetchall()
    c.commit()
    new = {k: {**v, "grp": "index", "name": k, "options": True, "lot": 0} for k, v in BASE_INDICES.items()}
    for r in rows:
        if r["symbol"] in new:
            continue
        mcx = r["grp"] == "commodity"
        new[r["symbol"]] = {"spot": r["spot"], "step": float(r["step"]) or 1.0, "fno_from": MCX_FROM if mcx else "2018-10-10",
                            "spot_from": MCX_FROM if mcx else "2017-07-01", "grp": r["grp"], "name": r["name"] or r["symbol"],
                            "options": bool(r["options_on"]), "lot": int(r["lot"]), "tick_opt": float(r.get("tick_opt") or 0),
                            "tick_fut": float(r.get("tick_fut") or 0)}
        if r["grp"] == "delta":
            fd = r["first_day"].isoformat() if r.get("first_day") else "2023-12-18"
            new[r["symbol"]].update(fno_from=fd, spot_from=fd, sub=r["sub"], unit=float(r["unit"] or 0), info=r.get("info") or {})
    INDICES.clear()
    INDICES.update(new)
    _SCRIPTS_AT[0] = time.monotonic()
    return INDICES


def refresh_scripts(c):
    """the F&O universe from Fyers' public symbol lists (no sign-in, not counted): every underlying with futures in NSE_FO — a stock when
    NSE_CM has its -EQ symbol, an index when it has a -INDEX one — with today's lot and the strike step of its nearest options.
    New ones are added; existing ones keep the admin's choices (options on, active); none is removed. → counts"""
    get = lambda name: urllib.request.urlopen(urllib.request.Request(f"{SYMBOLS}/{name}", headers={"User-Agent": UA}), timeout=120).read().decode("utf-8", "replace")
    fo = [l.split(",") for l in get("NSE_FO.csv").splitlines()]
    cm = {}
    for l in get("NSE_CM.csv").splitlines():
        p = l.split(",")
        if len(p) > 13 and (p[9].endswith("-EQ") or p[9].endswith("-INDEX")):
            cm.setdefault(p[13], (p[9], p[1]))
    lots, strikes = {}, {}
    for p in fo:
        if len(p) < 16:
            continue
        try:
            e = int(float(p[8]))
        except ValueError:
            continue
        if p[9].endswith("FUT"):
            if p[13] not in lots or e < lots[p[13]][0]:
                lots[p[13]] = (e, int(float(p[3] or 1)))
        elif p[9].endswith(("CE", "PE")):
            try:
                k = float(p[15])
            except ValueError:
                continue
            strikes.setdefault(p[13], {}).setdefault(e, set()).add(k)
    added = kept = 0
    for und, (_, lot) in sorted(lots.items()):
        if und in BASE_INDICES:
            continue
        spot = cm.get(und)
        if not spot:
            continue
        grp = "index" if spot[0].endswith("-INDEX") else "fno"
        ex = strikes.get(und) or {}
        step = 1.0
        if ex:
            ks = sorted(ex[min(ex)])
            diffs = [round(b - a, 4) for a, b in zip(ks, ks[1:]) if b > a]
            step = min(set(diffs), key=lambda x: (-diffs.count(x), x)) if diffs else 1.0      # the most common gap
        r = c.execute("INSERT INTO lens_scripts (symbol, name, grp, spot, step, lot) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (symbol) DO UPDATE SET "
                      "name = EXCLUDED.name, spot = EXCLUDED.spot, step = EXCLUDED.step, lot = EXCLUDED.lot, updated_at = now() RETURNING (xmax = 0) AS new",
                      (und, spot[1][:80], grp, spot[0], step, lot)).fetchone()
        added, kept = added + bool(r["new"]), kept + (not r["new"])
    c.commit()
    try:
        m = refresh_mcx(c, get)
        added, kept = added + m["added"], kept + m["updated"]
    except (OSError, ValueError) as e:                            # the MCX list is a bonus: the NSE one stands without it
        print(f"MCX list: {e}", flush=True)
    _SCRIPTS_AT[0] = 0.0
    load_scripts(c)
    return {"added": added, "updated": kept, "total": len(INDICES)}


def mcx_list(get=None):
    """Fyers' public MCX list (MCX_COM_sym_master.json, no sign-in, not counted) → {underlying: {"fut": [(expiry epoch, symbol, rupees a
    point, tick)], "opt": {expiry epoch: [(strike, tick)]}}} — commodity futures (exInstType 30) and their options (31); MCX's own
    indices left out"""
    get = get or (lambda name: urllib.request.urlopen(urllib.request.Request(f"{SYMBOLS}/{name}", headers={"User-Agent": UA}), timeout=120)
                  .read().decode("utf-8", "replace"))
    by = {}
    for sym, v in json.loads(get("MCX_COM_sym_master.json")).items():
        t, und = v.get("exInstType"), v.get("underSym") or v.get("exSymbol")
        if t not in (30, 31) or not und:
            continue
        try:
            e = int(float(v.get("expiryDate") or 0))
        except ValueError:
            continue
        b = by.setdefault(und, {"fut": [], "opt": {}})
        if t == 30:
            b["fut"].append((e, sym, float(v.get("qtyMultiplier") or 1), float(v.get("tickSize") or 0)))
        else:
            b["opt"].setdefault(e, []).append((float(v.get("strikePrice") or 0), float(v.get("tickSize") or 0)))
    return by


def refresh_mcx(c, get=None):
    """the commodities from Fyers' MCX list: spot = the nearest live future, lot = its rupees a point, the strike step (the commonest gap
    of the nearest options) and the price steps. New ones are added (options on for the owner's six); existing ones keep the admin's choices"""
    added = kept = 0
    for und, b in sorted(mcx_list(get).items()):
        if not b["fut"]:
            continue
        b["fut"].sort()
        _, spot, mult, tick_f = b["fut"][0]
        step, tick_o = 1.0, 0.0
        if b["opt"]:
            near = b["opt"][min(b["opt"])]
            ks = sorted({k for k, _ in near})
            diffs = [round(y - x, 4) for x, y in zip(ks, ks[1:]) if y > x]
            step = min(set(diffs), key=lambda x: (-diffs.count(x), x)) if diffs else 1.0
            ticks = [t for _, t in near if t > 0]
            tick_o = min(set(ticks), key=lambda x: (-ticks.count(x), x)) if ticks else 0.0
        r = c.execute("INSERT INTO lens_scripts (symbol, name, grp, spot, step, lot, tick_opt, tick_fut, options_on) VALUES "
                      "(%s, %s, 'commodity', %s, %s, %s, %s, %s, %s) ON CONFLICT (symbol) DO UPDATE SET name = EXCLUDED.name, spot = EXCLUDED.spot, "
                      "step = EXCLUDED.step, lot = EXCLUDED.lot, tick_opt = EXCLUDED.tick_opt, tick_fut = EXCLUDED.tick_fut, updated_at = now() "
                      "RETURNING (xmax = 0) AS new",
                      (und, COMMODITY_NAMES.get(und, und.title()), spot, step, int(round(mult)), tick_o, tick_f, und in COMMODITY_MAJOR)).fetchone()
        added, kept = added + bool(r["new"]), kept + (not r["new"])
    c.commit()
    return {"added": added, "updated": kept}

SCHEMA = """
CREATE TABLE IF NOT EXISTS fyers_settings (
    id            SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    app_id        TEXT NOT NULL DEFAULT '',
    secret_enc    TEXT NOT NULL DEFAULT '',
    redirect_uri  TEXT NOT NULL DEFAULT '',
    plan          TEXT NOT NULL DEFAULT 'standard' CHECK (plan IN ('standard', 'prime')),
    token_enc     TEXT NOT NULL DEFAULT '',
    token_at      TIMESTAMPTZ,
    token_bad     TEXT,
    profile       TEXT NOT NULL DEFAULT '',
    consent_on    DATE,
    consent_ref   TEXT NOT NULL DEFAULT '',
    consent_note  TEXT NOT NULL DEFAULT '',
    consent_by    TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO fyers_settings (id) VALUES (1) ON CONFLICT DO NOTHING;
-- the evening update (owner 2026-11-24: the data console — the admin can turn it off)
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS nightly_on BOOLEAN NOT NULL DEFAULT true;
-- the daily sign-in by itself (owner 2026-12-10: "both automatic, with an option to turn it to manual"): auto · manual · paused;
-- the 15-day refresh token (from the sign-in) and the account PIN, both sealed — each morning a new access token without a browser
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'auto';
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS refresh_enc TEXT NOT NULL DEFAULT '';
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS refresh_at TIMESTAMPTZ;
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS pin_enc TEXT NOT NULL DEFAULT '';
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS auto_note TEXT NOT NULL DEFAULT '';
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS auto_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS fyers_oauth (
    state       TEXT PRIMARY KEY,
    by_admin    TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS fyers_calls (
    id        BIGSERIAL PRIMARY KEY,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    endpoint  TEXT NOT NULL,
    symbol    TEXT NOT NULL DEFAULT '',
    params    JSONB NOT NULL DEFAULT '{}'::jsonb,
    expired   BOOLEAN NOT NULL DEFAULT false,
    http      INT NOT NULL DEFAULT 0,
    code      INT,
    ok        BOOLEAN NOT NULL DEFAULT false,
    ms        INT NOT NULL DEFAULT 0,
    rows      INT NOT NULL DEFAULT 0,
    note      TEXT NOT NULL DEFAULT '',
    job_id    BIGINT
);
CREATE INDEX IF NOT EXISTS fyers_calls_at ON fyers_calls (at DESC);
"""


# ── secrets at rest ──
def _key():
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"lens-fyers", info=b"lens-fyers-v1").derive(os.environ["LENS_SECRET"].encode())


def seal(text):
    if not text:
        return ""
    n = os.urandom(12)
    return base64.b64encode(n + AESGCM(_key()).encrypt(n, text.encode(), b"fyers")).decode()


def unseal(blob):
    if not blob:
        return ""
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], b"fyers").decode()


# ── settings / connection ──
def settings(c):
    return c.execute("SELECT * FROM fyers_settings WHERE id = 1").fetchone()


def token_valid(s, now=None):
    """an access token works until 06:30 IST the next morning (Fyers: "Access tokens expire daily at 6:30 AM") — or until Fyers refused it"""
    if not s["token_enc"] or not s["token_at"] or s["token_bad"]:
        return False
    now = now or datetime.now(IST)
    at = s["token_at"].astimezone(IST)
    after = (at.hour, at.minute) >= (6, 30)
    reset = datetime.combine(at.date() + timedelta(days=1 if after else 0), datetime.min.time(), IST).replace(hour=6, minute=30)
    return now < reset


def login_url(c, by_admin):
    s = settings(c)
    if not s["app_id"] or not s["secret_enc"] or not s["redirect_uri"]:
        raise ValueError("Save the Fyers app ID, secret and redirect address first")
    state = secrets.token_urlsafe(24)
    c.execute("DELETE FROM fyers_oauth WHERE created_at < now() - interval '15 minutes'")
    c.execute("INSERT INTO fyers_oauth (state, by_admin) VALUES (%s, %s)", (state, by_admin[:120]))
    q = urllib.parse.urlencode({"client_id": s["app_id"], "redirect_uri": s["redirect_uri"], "response_type": "code", "state": state})
    return f"{API}/api/v3/generate-authcode?{q}"


def finish_login(c, state, auth_code):
    """the callback: the state must be one we made in the last 10 minutes (used once); the code is exchanged for the day's token"""
    row = c.execute("DELETE FROM fyers_oauth WHERE state = %s AND created_at > now() - interval '10 minutes' RETURNING by_admin",
                    (state or "",)).fetchone()
    if not row:
        raise ValueError("This sign-in link has expired. Start again from Admin → Lens admin → Fyers Data Lab.")
    s = settings(c)
    app_hash = hashlib.sha256(f"{s['app_id']}:{unseal(s['secret_enc'])}".encode()).hexdigest()
    st, j, ms = _http("POST", f"{API}/api/v3/validate-authcode", body={"grant_type": "authorization_code", "appIdHash": app_hash, "code": auth_code})
    log_call(c, "validate-authcode", "", {}, st, j, ms)
    tok = j.get("access_token") if isinstance(j, dict) else None
    if not tok:
        why = (j or {}).get("message") or (j or {}).get("title") or f"HTTP {st}"
        raise ValueError(f"Fyers did not accept the sign-in: {why}")
    c.execute("UPDATE fyers_settings SET token_enc = %s, token_at = now(), token_bad = NULL, updated_at = now() WHERE id = 1", (seal(tok),))
    if isinstance(j, dict) and j.get("refresh_token"):            # kept for the automatic morning sign-in (15 days)
        c.execute("UPDATE fyers_settings SET refresh_enc = %s, refresh_at = now(), auto_note = '' WHERE id = 1", (seal(j["refresh_token"]),))
    try:
        prof = Fyers(c).call("profile", "/api/v3/profile")
    except Offline:
        prof = None
    name = ((prof or {}).get("data") or {}).get("name") or ""
    c.execute("UPDATE fyers_settings SET profile = %s WHERE id = 1", (name[:120],))
    return row["by_admin"]


def finish_from_link(c, link):
    """the address copied from Fyers' page after the sign-in (or just the code). Without a state in it, the newest Connect click of the
    last 10 minutes is used — a code alone is never enough without an admin's Connect just before."""
    link = (link or "").strip()
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query) if "auth_code=" in link else {}
    code = (q.get("auth_code") or [link if link and "=" not in link and " " not in link and "/" not in link else ""])[0]
    if not code:
        raise ValueError("Paste the whole address from the browser bar of Fyers' page (it has auth_code= in it)")
    if (q.get("s") or [""])[0] == "error":
        raise ValueError("Fyers' page says the sign-in did not complete — click Connect Fyers again")
    state = (q.get("state") or [""])[0]
    if not state:
        r = c.execute("SELECT state FROM fyers_oauth WHERE created_at > now() - interval '10 minutes' ORDER BY created_at DESC LIMIT 1").fetchone()
        if not r:
            raise ValueError("Click Connect Fyers first, then paste the address within 10 minutes")
        state = r["state"]
    return finish_login(c, state, code)


# ── HTTP ──
def _http(method, url, headers=None, body=None, timeout=30):
    t = time.perf_counter()
    req = urllib.request.Request(url, method=method, headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA,
                                                              **(headers or {})},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            st, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        st, raw = e.code, e.read()
    except (urllib.error.URLError, OSError) as e:
        return 0, {"s": "error", "message": f"no answer: {e.__class__.__name__}"}, int((time.perf_counter() - t) * 1000)
    try:
        j = json.loads(raw or b"{}")
    except ValueError:
        j = {"s": "error", "message": "not JSON"}
    return st, j, int((time.perf_counter() - t) * 1000)


def log_call(c, endpoint, symbol, params, http, j, ms, expired=False, rows=0, note="", job_id=None):
    code = j.get("code") if isinstance(j, dict) else None
    ok = 200 <= http < 300 and isinstance(j, dict) and j.get("s") in ("ok", "no_data")
    if not ok and not note:
        note = why(j)
    c.execute("INSERT INTO fyers_calls (endpoint, symbol, params, expired, http, code, ok, ms, rows, note, job_id) "
              "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
              (endpoint, symbol[:80], json.dumps(params)[:2000], expired, http, code if isinstance(code, int) else None, ok, ms, rows,
               note[:300] or ("" if ok else str((j or {}).get("message", ""))[:300]), job_id))


def why(j):
    """Fyers' reason for a refusal, with the field it names (422 / -50 "Invalid input" carries a data object saying which)"""
    if not isinstance(j, dict):
        return ""
    msg = str(j.get("message") or j.get("title") or j.get("s") or "")
    det = j.get("data")
    if det and not isinstance(det, list):
        msg += f" — {json.dumps(det, default=str)[:220]}"
    return msg


def usage(c, plan):
    """today's calls (IST day) against the plan's day limits"""
    u = c.execute("SELECT count(*) AS calls, count(*) FILTER (WHERE expired) AS expired, count(*) FILTER (WHERE code = -429 OR http = 429) AS limited, "
                  "count(*) FILTER (WHERE NOT ok) AS failed, coalesce(avg(ms), 0)::int AS avg_ms FROM fyers_calls "
                  "WHERE at >= date_trunc('day', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata' AND endpoint <> 'validate-authcode'").fetchone()
    p = PLANS[plan]
    cap_day = int(p["per_day"] * SHARE)
    cap_exp = int(p["expired_per_day"] * SHARE) if p["expired_per_day"] else None
    return {**u, "cap_day": cap_day, "cap_expired": cap_exp, "left_day": max(0, cap_day - u["calls"]),
            "left_expired": None if cap_exp is None else max(0, cap_exp - u["expired"])}


# one limiter for every download lane in the worker (owner 2026-11-24: several pieces at once on the laptop): the per-second and per-minute
# windows are shared, and a limit hit pauses every lane for a whole minute
_LIM = threading.Lock()
_SEC, _MIN = deque(), deque()
_PAUSE = [0.0]
# measured 2026-11-24 on Prime: about 390 history requests a minute got Fyers' limit twice although the plan says 500, and a steady 300 a
# minute in 6 lanes got it once more after 27 minutes — requests bunched up on the way can pass 10 in a second. So at most 250 a minute
# and 5 a second; after a limit hit 80 % of the rate that hit it and one a second fewer, for as long as the worker runs
_CAP = [int(os.environ.get("FYERS_MAX_PER_MIN", "250")), int(os.environ.get("FYERS_MAX_PER_SEC", "5"))]


class QuotaWait(Exception):
    """today's allowance is used up: the job waits for tomorrow (the screen says so)"""


class NotConnected(Exception):
    pass


class Offline(NotConnected):
    """no answer from Fyers after the retries (the internet or Fyers is down): the job waits a little and goes on — never taken as "no
    data" (2026-11-24: an outage while listing contracts left 77 NIFTY weekly expiries with no pieces, and pieces were marked no data)"""


class Fyers:
    """one connection (the worker). Every call goes through the limiter and is logged."""

    def __init__(self, c, job_id=None):
        self.c, self.job_id = c, job_id
        s = settings(c)
        self.plan = PLANS[s["plan"]]
        self.plan_name = s["plan"]
        self.header = f"{s['app_id']}:{unseal(s['token_enc'])}" if s["token_enc"] else ""
        self.connected = token_valid(s)

    def _wait_slot(self, expired):
        u = usage(self.c, self.plan_name)
        if u["left_day"] <= 0 or (expired and u["left_expired"] is not None and u["left_expired"] <= 0):
            raise QuotaWait("today's allowance is used up")
        per_sec, per_min = max(1, min(_CAP[1], int(self.plan["per_sec"] * SHARE))), max(1, min(_CAP[0], int(self.plan["per_min"] * SHARE)))
        while True:
            with _LIM:
                now = time.monotonic()
                if now < _PAUSE[0]:                                  # after a limit hit every lane waits out the minute
                    waits = [_PAUSE[0] - now]
                else:
                    while _SEC and _SEC[0] < now - 1.05:             # a small margin: network timing can bunch requests
                        _SEC.popleft()
                    while _MIN and _MIN[0] < now - 61:
                        _MIN.popleft()
                    if len(_SEC) < per_sec and len(_MIN) < per_min:
                        _SEC.append(now); _MIN.append(now)
                        return
                    waits = ([_SEC[0] + 1.05 - now] if len(_SEC) >= per_sec else []) + ([_MIN[0] + 61 - now] if len(_MIN) >= per_min else [])
            time.sleep(max(0.02, min(waits)))

    def call(self, name, path, params=None, symbol="", expired=False):
        """GET one data / account address. Returns the JSON (dict) or raises QuotaWait / NotConnected."""
        if not self.header:
            raise NotConnected("Fyers is not connected")
        backoff = 2
        for attempt in range(6):
            self._wait_slot(expired)
            url = f"{API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
            st, j, ms = _http("GET", url, headers={"Authorization": self.header, "version": "3"})
            rows = len(_candles(j)[1]) if isinstance(j, dict) else 0
            log_call(self.c, name, symbol, params or {}, st, j, ms, expired=expired, rows=rows, job_id=self.job_id)
            code = j.get("code") if isinstance(j, dict) else None
            if st == 429 or code == -429:
                self.c.commit()                                          # the hit is kept even if the job rolls back (2026-11-24: two were lost)
                hits = self.c.execute("SELECT count(*) AS n FROM fyers_calls WHERE (code = -429 OR http = 429) AND at >= date_trunc('day', now() "
                                      "AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata'").fetchone()["n"]
                if hits >= MAX_LIMIT_HITS:
                    raise QuotaWait(f"Fyers' limit was hit {hits} times today — stopped until tomorrow (a 4th time would block the account for the day)")
                with _LIM:                                               # a whole minute, for every lane: Fyers' window starts again
                    _PAUSE[0] = time.monotonic() + LIMIT_WAIT
                    _CAP[0] = max(30, min(_CAP[0], int(len(_MIN) * 0.8)))      # slower from now on
                    _CAP[1] = max(1, _CAP[1] - 1)
                    _SEC.clear(); _MIN.clear()
                continue
            # 2026-11-29: -300 is "Invalid symbol provided" (HTTP 422, the token fine — MCX:SILVERM26NOV117000CE): a refused symbol, never a
            # lost sign-in (it put the whole MCX load in "sign-in expired" every 2 minutes); only a 401 with it means the token
            if st == 401 or code in (-8, -15, -16, -17) or (code == -300 and st != 422):     # the day's token is no longer valid
                self.c.execute("UPDATE fyers_settings SET token_bad = %s WHERE id = 1", (str(j.get("message", "token refused"))[:200],))
                raise NotConnected("Fyers sign-in expired — reconnect")
            if st == 0:
                if attempt < 3:
                    time.sleep(backoff); backoff *= 2
                    continue
                raise Offline("No answer from Fyers — is the internet down?")
            return j
        return j


def _candles(j):
    """(column names, rows) from any of Fyers' candle answers — the history format [ts, o, h, l, c, v(, oi)] or a named `columns` list"""
    if not isinstance(j, dict):
        return [], []
    d = j.get("data") if isinstance(j.get("data"), dict) else j
    rows = d.get("candles") or d.get("data") if isinstance(d.get("candles") or d.get("data"), list) else []
    cols = d.get("columns") or j.get("columns")
    if not cols and rows and isinstance(rows[0], (list, tuple)):
        cols = ["timestamp", "open", "high", "low", "close", "volume", "oi"][:len(rows[0])]
    if rows and isinstance(rows[0], dict):
        cols = list(rows[0].keys())
        rows = [[r.get(k) for k in cols] for r in rows]
    return [str(x).lower() for x in (cols or [])], rows or []


# ── the automatic morning sign-in (2026-12-10) ──
REFRESH_DAYS = 15                       # Fyers' refresh token lasts 15 days; then one Connect by hand
RETRY_MIN = 15
OFF_NOTE = "Fyers has switched off the automatic sign-in"


def refresh_left(s, now=None):
    """days the refresh token has left (None = none stored)"""
    if not s.get("refresh_enc") or not s.get("refresh_at"):
        return None
    now = now or datetime.now(IST)
    return REFRESH_DAYS - (now - s["refresh_at"]).total_seconds() / 86400


def auto_refresh(c, now=None):
    """worker, every loop: in Automatic mode, after 06:30 IST with no working token, a new access token from the refresh token + PIN
    (tried again every 15 minutes on a failure; Manual and Paused never call)"""
    s = settings(c)
    now = now or datetime.now(IST)
    if s.get("mode", "auto") != "auto" or token_valid(s, now) or not s["app_id"] or not s["secret_enc"]:
        return None
    if not s["refresh_enc"] or not s["pin_enc"]:
        return None
    left = refresh_left(s, now)
    if left is not None and left <= 0:
        if s["auto_note"].startswith("The 15-day"):
            return None                                          # said once already
        c.execute("UPDATE fyers_settings SET auto_note = %s, auto_at = now() WHERE id = 1",
                  ("The 15-day sign-in has ended — click Connect once in the Fyers tab",))
        c.commit()
        return False
    if s["auto_at"] and (now - s["auto_at"]).total_seconds() < RETRY_MIN * 60:
        return None
    # Fyers itself refuses it (from 12 Dec 2026: "Refresh token API is currently disabled to comply with SEBI regulations", code -16):
    # asked once a day only (in case Fyers turns it back on), not every 15 minutes
    if s["auto_note"].startswith(OFF_NOTE) and s["auto_at"] and s["auto_at"].astimezone(IST).date() == now.date():
        return None
    app_hash = hashlib.sha256(f"{s['app_id']}:{unseal(s['secret_enc'])}".encode()).hexdigest()
    st, j, ms = _http("POST", f"{API}/api/v3/validate-refresh-token",
                      body={"grant_type": "refresh_token", "appIdHash": app_hash, "refresh_token": unseal(s["refresh_enc"]), "pin": unseal(s["pin_enc"])})
    log_call(c, "validate-refresh-token", "", {}, st, j, ms)
    tok = j.get("access_token") if isinstance(j, dict) else None
    if tok:
        c.execute("UPDATE fyers_settings SET token_enc = %s, token_at = now(), token_bad = NULL, auto_note = %s, auto_at = now(), updated_at = now() "
                  "WHERE id = 1", (seal(tok), f"Signed in by Lens at {now:%H:%M}"))
        c.commit()
        return True
    why = (j.get("message") if isinstance(j, dict) else None) or f"HTTP {st}"
    note = f"{OFF_NOTE}: \"{why}\" — click Connect Fyers each morning (tried again tomorrow)" if "disabled" in why.lower() else f"The automatic sign-in failed: {why}"
    c.execute("UPDATE fyers_settings SET auto_note = %s, auto_at = now() WHERE id = 1", (note[:300],))
    c.commit()
    return False
