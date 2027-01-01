"""Upstox — the third data vendor beside Fyers and Dhan (owner 2027-01-01: "add the Upstox as the 3rd data vendor … a complete data system").
Free with an Upstox account. One account for the whole of Lens (id = 1); secrets sealed with AES-256-GCM (HKDF from LENS_SECRET, salt
"lens-upstox"; the field name is the associated data) and never returned to the screen.

Two ways to sign in, either is enough:
  · the 1-year token (Upstox "Analytics token": read-only, made once in Upstox's developer page) — no daily sign-in; the one to use;
  · the daily sign-in (OAuth): Connect → Upstox's page → the browser lands on the app's Redirect address with ?code=…&state=… → that address
    is pasted → the day's token (ends 03:30 IST the next morning, whenever it was made — Upstox's rule).
`current` picks the token in use: the year's while it is good, else the day's. A token Upstox refuses is marked (`bad`) and not tried again until
it is replaced or a check passes.
`Upstox` = one job's client: its own pace (80 % of 50 a second / 500 a minute / 2,000 per 30 minutes), its own call log (`upstox_calls`)."""
import base64
import collections
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

API = os.environ.get("UPSTOX_API_BASE", "https://api.upstox.com").rstrip("/")
FILES = os.environ.get("UPSTOX_FILES_BASE", "https://assets.upstox.com/market-quote/instruments/exchange").rstrip("/")
UA = "Mozilla/5.0 (Lens data client)"
SECRETS = ("api_secret", "access_token", "year_token")
TOKENS = {"year": "year_token", "day": "access_token"}
REDIRECT = "https://127.0.0.1/upstox"
IST = timezone(timedelta(hours=5, minutes=30))
LIMITS = ((1.05, int(os.environ.get("UPSTOX_PER_SEC", "40"))), (61, int(os.environ.get("UPSTOX_PER_MIN", "400"))),
          (1805, int(os.environ.get("UPSTOX_PER_30MIN", "1600"))))          # Upstox: 50 · 500 · 2,000 → 80 %
NIFTY = "NSE_INDEX|Nifty 50"

SCHEMA = """
CREATE TABLE IF NOT EXISTS upstox_settings (
  id int PRIMARY KEY CHECK (id = 1),
  api_key text NOT NULL DEFAULT '',
  redirect_uri text NOT NULL DEFAULT '',
  sealed jsonb NOT NULL DEFAULT '{}'::jsonb,
  token_at timestamptz,
  profile jsonb,
  expired jsonb,
  checked_at timestamptz,
  check_ok boolean,
  check_note text NOT NULL DEFAULT '',
  updated_by text NOT NULL DEFAULT '',
  updated_at timestamptz NOT NULL DEFAULT now());
INSERT INTO upstox_settings (id) VALUES (1) ON CONFLICT DO NOTHING;
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'paused';
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS day_exp timestamptz;
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS year_exp timestamptz;
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS bad jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS checks jsonb;
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS overlap jsonb;
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS fill_on boolean NOT NULL DEFAULT false;
-- the settings of December (the vendor removed on 15 Dec 2026) start switched off: signing in switches it on
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS feed_v int NOT NULL DEFAULT 0;
UPDATE upstox_settings SET mode = 'paused', feed_v = 1 WHERE feed_v = 0;
CREATE TABLE IF NOT EXISTS upstox_oauth (state text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS upstox_calls (
  id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), path text NOT NULL, status int NOT NULL, ms int NOT NULL DEFAULT 0,
  job_id bigint, note text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS upstox_calls_at ON upstox_calls (at);
"""


def _key():
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"lens-upstox", info=b"lens-upstox-v1").derive(os.environ["LENS_SECRET"].encode())


def seal(field, text):
    n = os.urandom(12)
    return base64.b64encode(n + AESGCM(_key()).encrypt(n, text.encode(), field.encode())).decode()


def unseal(field, blob):
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], field.encode()).decode()


def row(c):
    return c.execute("SELECT * FROM upstox_settings WHERE id = 1").fetchone()


def day_end(at):
    """a day token made at `at` ends at the next 03:30 IST (Upstox's rule)"""
    at = at.astimezone(IST)
    cut = at.replace(hour=3, minute=30, second=0, microsecond=0)
    return cut if at < cut else cut + timedelta(days=1)


def token_exp(tok):
    """the end written inside a token (a JWT's "exp") — None when it cannot be read"""
    try:
        part = tok.split(".")[1]
        return datetime.fromtimestamp(int(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"]), IST)
    except (IndexError, KeyError, ValueError, TypeError, AttributeError, OverflowError, OSError):
        return None


def current(r, now=None):
    """the token in use → ("year" | "day", when it ends) — None when neither is good now"""
    now = now or datetime.now(IST)
    for k, f in TOKENS.items():
        exp = r.get(f"{k}_exp")
        if f in r["sealed"] and not (r.get("bad") or {}).get(k) and exp and exp > now:
            return k, exp
    return None


def token(r, now=None):
    """(which, the token itself) for a call or the live feed — None when not signed in"""
    k = current(r, now)
    return (k[0], unseal(TOKENS[k[0]], r["sealed"][TOKENS[k[0]]])) if k else None


def set_up(r):
    """was anything of an Upstox account saved?"""
    return bool(r["api_key"] or r["sealed"])


def mark_bad(c, which, why):
    """Upstox refused this token: not used again until it is replaced (or a check passes)"""
    c.execute("UPDATE upstox_settings SET bad = bad || %s::jsonb WHERE id = 1", (json.dumps({which: why[:200]}),))


def out(r):
    """for the screens: never a secret — only whether each one is saved"""
    cur = current(r)
    return {"api_key": r["api_key"], "redirect_uri": r["redirect_uri"] or REDIRECT, "set": {k: k in r["sealed"] for k in SECRETS},
            "token_at": r["token_at"], "day_exp": r["day_exp"], "year_exp": r["year_exp"], "using": cur[0] if cur else None, "until": cur[1] if cur else None,
            "bad": r["bad"] or {}, "profile": r["profile"], "checks": r["checks"], "checked_at": r["checked_at"], "check_ok": r["check_ok"],
            "check_note": r["check_note"], "updated_by": r["updated_by"], "updated_at": r["updated_at"], "mode": r["mode"], "overlap": r["overlap"], "fill_on": r["fill_on"],
            "limits": {"per_sec": LIMITS[0][1], "per_min": LIMITS[1][1], "per_30min": LIMITS[2][1]}}


FRESH = "checked_at = NULL, check_ok = NULL, check_note = '', checks = NULL"


def save_app(c, api_key, api_secret, redirect_uri, who):
    """the app for the daily sign-in. Another app → the old app's day token is not its any more"""
    r = row(c)
    sealed = dict(r["sealed"])
    old = unseal("api_secret", sealed["api_secret"]) if "api_secret" in sealed else None
    changed = bool(api_key and api_key != r["api_key"]) or bool(api_secret and api_secret != old) \
        or bool(redirect_uri and redirect_uri != (r["redirect_uri"] or REDIRECT))
    if api_secret:
        sealed["api_secret"] = seal("api_secret", api_secret)
    if changed:
        sealed.pop("access_token", None)
    c.execute("UPDATE upstox_settings SET api_key = %s, redirect_uri = %s, sealed = %s::jsonb, updated_by = %s, updated_at = now()"
              + (f", token_at = NULL, day_exp = NULL, bad = bad - 'day', {FRESH}" if changed else "") + " WHERE id = 1",
              (api_key or r["api_key"], redirect_uri or r["redirect_uri"] or REDIRECT, json.dumps(sealed), who))


def save_year(c, tok, who):
    """the 1-year token. Its end is read from the token; a day token pasted here is refused (it would stop working tonight)"""
    tok = tok.strip()
    if tok.lower().startswith("bearer "):
        tok = tok[7:].strip()
    exp = token_exp(tok)
    now = datetime.now(IST)
    if len(tok) < 40 or any(x.isspace() for x in tok):
        raise ValueError("That does not look like a whole token — copy it again with Upstox's copy button")
    if exp and exp <= now:
        raise ValueError(f"This token ended on {exp:%d %b %Y} — make a new one on Upstox's page")
    if exp and exp - now < timedelta(days=2):
        raise ValueError("This is a one-day token, not the 1-year one. On Upstox's page open the Analytics tab and press Generate token")
    r = row(c)
    sealed = {**r["sealed"], "year_token": seal("year_token", tok)}
    c.execute(f"UPDATE upstox_settings SET sealed = %s::jsonb, year_exp = %s, bad = bad - 'year', {FRESH}, updated_by = %s, updated_at = now() WHERE id = 1",
              (json.dumps(sealed), exp or now + timedelta(days=365), who))


def drop_year(c, who):
    c.execute(f"UPDATE upstox_settings SET sealed = sealed - 'year_token', year_exp = NULL, bad = bad - 'year', {FRESH}, updated_by = %s, updated_at = now() "
              "WHERE id = 1", (who,))


def remove(c, who):
    c.execute("UPDATE upstox_settings SET api_key = '', redirect_uri = '', sealed = '{}'::jsonb, token_at = NULL, day_exp = NULL, year_exp = NULL, "
              f"bad = '{{}}'::jsonb, profile = NULL, expired = NULL, {FRESH}, mode = 'paused', mode_on = NULL, updated_by = %s, updated_at = now() WHERE id = 1", (who,))
    c.execute("DELETE FROM upstox_oauth")


def login_url(c):
    r = row(c)
    if not r["api_key"] or "api_secret" not in r["sealed"]:
        raise ValueError("Save the API key and the API secret first")
    st = secrets.token_urlsafe(16)
    c.execute("DELETE FROM upstox_oauth WHERE created_at < now() - interval '10 minutes'")
    c.execute("INSERT INTO upstox_oauth (state) VALUES (%s)", (st,))
    q = urllib.parse.urlencode({"response_type": "code", "client_id": r["api_key"], "redirect_uri": r["redirect_uri"] or REDIRECT, "state": st})
    return {"url": f"{API}/v2/login/authorization/dialog?{q}"}


def _req(method, path, tok=None, form=None, timeout=20):
    """→ (status, answer); status 0 = could not be reached"""
    h = {"Accept": "application/json", "User-Agent": UA}
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    data = None
    if form is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, method=method, headers=h, data=data), timeout=timeout) as f:
            st, raw = f.status, f.read()
    except urllib.error.HTTPError as e:
        st, raw = e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return 0, {"message": f"Upstox could not be reached: {getattr(e, 'reason', e)}"}
    try:
        j = json.loads(raw.decode(errors="replace") or "{}")
    except ValueError:
        j = {"message": raw.decode(errors="replace")[:200]}
    return st, j if isinstance(j, dict) else {"data": j}


def why(j):
    """Upstox's own words of an error answer, with its code"""
    er = (j.get("errors") or [{}])[0] if isinstance(j.get("errors"), list) else {}
    er = er if isinstance(er, dict) else {}
    code = er.get("errorCode") or er.get("error_code")
    return (str(er.get("message") or j.get("message") or "no answer") + (f" ({code})" if code else ""))[:300]


def finish_from_link(c, link, who=""):
    """the whole address the browser went to after Upstox's sign-in (…?code=…&state=…); the state must be a Connect click of the last 10 minutes"""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit((link or "").strip()).query)
    code, state = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
    if not code:
        raise ValueError("Paste the whole address from the browser bar after the Upstox sign-in (it has code= in it)")
    if not state or not c.execute("DELETE FROM upstox_oauth WHERE state = %s AND created_at > now() - interval '10 minutes' RETURNING state",
                                  (state,)).fetchone():
        raise ValueError("This sign-in is not from a Connect click of the last 10 minutes — click Connect Upstox again")
    c.commit()                                    # the Connect click is used up even if Upstox refuses the code
    r = row(c)
    if "api_secret" not in r["sealed"]:
        raise ValueError("Save the API key and the API secret first")
    st, t = _req("POST", "/v2/login/authorization/token", form={"code": code, "client_id": r["api_key"], "redirect_uri": r["redirect_uri"] or REDIRECT,
                                                               "client_secret": unseal("api_secret", r["sealed"]["api_secret"]), "grant_type": "authorization_code"})
    _log("/v2/login/authorization/token", st, 0, None, "" if st == 200 else why(t))
    if st != 200:
        raise ValueError(f"Upstox refused the sign-in ({st}): {why(t)}" if st else why(t))
    tok = t.get("access_token")
    if not tok:
        raise ValueError("Upstox did not return a token")
    now = datetime.now(IST)
    sealed = {**row(c)["sealed"], "access_token": seal("access_token", tok)}
    c.execute(f"UPDATE upstox_settings SET sealed = %s::jsonb, token_at = %s, day_exp = %s, bad = bad - 'day', profile = %s::jsonb, {FRESH}, updated_by = %s, "
              "updated_at = now() WHERE id = 1", (json.dumps(sealed), now, min(day_end(now), token_exp(tok) or day_end(now)),
                                                  json.dumps({"user_id": t.get("user_id"), "name": t.get("user_name")}), who))


def check(c):
    """does it really work: NIFTY's price, the right to open the live feed, the minute history, Upstox Plus — with the token in use (a token marked
    refused is tried once more; each answer stored in `checks`)"""
    r = row(c)
    now = datetime.now(IST)
    saved = [k for k, f in TOKENS.items() if f in r["sealed"] and r.get(f"{k}_exp") and r[f"{k}_exp"] > now]
    if not saved:
        raise ValueError("Upstox is not signed in — paste the 1-year token, or press Connect" if set_up(r) else "Set up Upstox first")
    checks, ok, note, bad = [], False, "", dict(r["bad"] or {})
    for k in saved:
        tok = unseal(TOKENS[k], r["sealed"][TOKENS[k]])
        st, j = _call("/v3/market-quote/ltp?" + urllib.parse.urlencode({"instrument_key": NIFTY}), tok)
        ltp = next((v.get("last_price") for v in (j.get("data") or {}).values() if isinstance(v, dict)), None) if st == 200 and isinstance(j.get("data"), dict) else None
        if st == 0:
            note = why(j)
            checks = [["Prices", False, note]]
            break                                                # not reached: says nothing about the token
        checks = [["Prices", st == 200, f"NIFTY {ltp:,.2f}" if isinstance(ltp, (int, float)) else ("answered" if st == 200 else why(j))]]
        sf, jf = _call("/v3/feed/market-data-feed/authorize", tok)
        live = sf == 200 and bool((jf.get("data") or {}).get("authorized_redirect_uri") or (jf.get("data") or {}).get("authorizedRedirectUri"))
        checks.append(["Live feed", live, "allowed" if live else why(jf)])
        d1 = now.date()
        sh, jh = _call(f"/v3/historical-candle/{urllib.parse.quote(NIFTY, safe='')}/minutes/1/{d1}/{d1 - timedelta(days=7)}", tok)
        n = len((jh.get("data") or {}).get("candles") or []) if sh == 200 else 0
        checks.append(["Minute history", n > 0, f"{n:,} minutes of the last week" if n else ("no minutes" if sh == 200 else why(jh))])
        ok = st == 200 and live
        if ok:
            bad.pop(k, None)
            break
        refused = [x for x in ((st, j), (sf, jf)) if x[0] == 401]
        note = f"Upstox refused the {'1-year token' if k == 'year' else 'daily sign-in'}: {why(refused[0][1])}" if refused else \
            f"Upstox answered {st if st != 200 else sf}: {why(j if st != 200 else jf)}"
        if refused:
            bad[k] = note
    if ok:
        note = ""
        sx, jx = _call("/v2/expired-instruments/expiries?" + urllib.parse.urlencode({"instrument_key": NIFTY}), tok)
        checks.append(["Upstox Plus", sx == 200, "expired contracts available" if sx == 200 else "not active — only needed for contracts that have ended"])
    c.execute("UPDATE upstox_settings SET checks = %s::jsonb, checked_at = now(), check_ok = %s, check_note = %s, bad = %s::jsonb WHERE id = 1",
              (json.dumps(checks), ok, note, json.dumps(bad)))
    return ok


# ── the client ──
class Stop(Exception):
    """the job cannot go on: not signed in, or Upstox refused the token"""


class Offline(Exception):
    """Upstox could not be reached (asked again later — never counted as "no data")"""


class Bad(Exception):
    """Upstox refused this one request (an unknown contract, a bad date)"""


_LOCK = threading.Lock()
_HITS = collections.deque()
_PAUSE = [0.0]


def _pace():
    """waits until one more request fits each of the three windows (and no limit answer is being waited out)"""
    while True:
        with _LOCK:
            now = time.monotonic()
            while _HITS and now - _HITS[0] > LIMITS[-1][0]:
                _HITS.popleft()
            wait = _PAUSE[0] - now
            for w, n in LIMITS:
                if len(_HITS) >= n and now - _HITS[-n] < w:
                    wait = max(wait, w - (now - _HITS[-n]))
            if wait <= 0:
                _HITS.append(now)
                return
        time.sleep(min(wait + 0.01, 5))


def _log(path, status, ms, job_id, note=""):
    from .db import pool
    try:
        with pool.connection() as lc:
            lc.execute("INSERT INTO upstox_calls (path, status, ms, job_id, note) VALUES (%s, %s, %s, %s, %s)", (path.split("?")[0][:200], status, ms, job_id, note[:200]))
    except Exception:                                            # noqa: BLE001 — the log never stops a job
        pass


def _call(path, tok, job_id=None, timeout=20):
    _pace()
    t0 = time.perf_counter()
    st, j = _req("GET", path, tok, timeout=timeout)
    _log(path, st, int((time.perf_counter() - t0) * 1000), job_id, "" if st == 200 else why(j))
    return st, j


def used_today(c):
    n = datetime.now(IST)
    return c.execute("SELECT count(*) AS n FROM upstox_calls WHERE at >= %s", (datetime.combine(n.date(), datetime.min.time(), IST),)).fetchone()["n"]


class Upstox:
    """one job's client (the pace is shared by every job of the process)"""

    def __init__(self, c, job_id=None):
        t = token(row(c))
        if not t:
            raise Stop("Upstox is not signed in — Data login → Upstox")
        self.c, (self.which, self.tok), self.job, self.n = c, t, job_id, 0

    def get(self, path, timeout=30):
        for k in range(5):
            st, j = _call(path, self.tok, self.job, timeout)
            self.n += 1
            if st == 200:
                return j.get("data") or {}
            if st in (401, 403):
                if st == 401:
                    mark_bad(self.c, self.which, f"Upstox refused it: {why(j)}")
                    self.c.commit()
                raise Stop(f"Upstox refused the sign-in ({why(j)}) — Data login → Upstox")
            if st == 429:
                _PAUSE[0] = time.monotonic() + float(os.environ.get("UPSTOX_RATE_WAIT", "65"))
                continue
            if 400 <= st < 500:
                raise Bad(why(j))
            time.sleep(float(os.environ.get("UPSTOX_RETRY", "3")) * (k + 1))   # not reached / a server error: asked again
        raise Offline("Upstox could not be reached")

    def candles(self, key, frm, to, unit="minutes"):
        """[[time, open, high, low, close, volume, oi], …] oldest first (minutes: at most a month a request)"""
        d = self.get(f"/v3/historical-candle/{urllib.parse.quote(key, safe='')}/{unit}/1/{to}/{frm}")
        return sorted((x for x in d.get("candles") or [] if len(x) >= 6), key=lambda x: str(x[0]))

    def today(self, key):
        d = self.get(f"/v3/historical-candle/intraday/{urllib.parse.quote(key, safe='')}/minutes/1")
        return sorted((x for x in d.get("candles") or [] if len(x) >= 6), key=lambda x: str(x[0]))


# ── the public contract lists (no sign-in) ──
def contracts(name):
    """one of Upstox's public lists (NSE · BSE · MCX) → its records, trimmed: {key, seg, token, type, under, expiry (ms), strike, symbol}; asked 3
    times, the last good copy kept on disk and used when Upstox cannot be reached ([] = neither)"""
    import gzip
    keep = os.path.join(os.environ.get("LIVE_DIR", "/data/live"), "lists", f"UPSTOX_{name}.json")
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{FILES}/{name}.json.gz", headers={"User-Agent": UA}), timeout=90) as r:
                raw = json.loads(gzip.decompress(r.read()))
            got = [{"key": x["instrument_key"], "seg": x.get("segment"), "token": str(x.get("exchange_token") or ""), "type": x.get("instrument_type"),
                    "under": x.get("underlying_symbol") or x.get("trading_symbol"), "expiry": x.get("expiry"), "strike": x.get("strike_price"),
                    "symbol": x.get("trading_symbol")} for x in raw
                   if x.get("instrument_key") and x.get("segment") in ("NSE_EQ", "NSE_FO", "NSE_INDEX", "BSE_FO", "BSE_INDEX", "MCX_FO")]
            if got:
                try:
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    with open(f"{keep}.{os.getpid()}.tmp", "w") as f:
                        json.dump(got, f)
                    os.replace(f"{keep}.{os.getpid()}.tmp", keep)
                except OSError:
                    pass
                return got
        except Exception as e:                                   # noqa: BLE001
            print(f"Upstox {name} list: {type(e).__name__}: {e} (try {k + 1} of 3)", flush=True)
            time.sleep(float(os.environ.get("UPSTOX_RETRY", "3")) * (k + 1))
    try:
        with open(keep) as f:
            print(f"Upstox {name} list: the last good copy is used", flush=True)
            return json.load(f)
    except (OSError, ValueError):
        return []


INDEX_KEYS = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank", "FINNIFTY": "NSE_INDEX|Nifty Fin Service",
              "NIFTYNXT50": "NSE_INDEX|Nifty Next 50", "MIDCPNIFTY": "NSE_INDEX|NIFTY MID SELECT", "SENSEX": "BSE_INDEX|SENSEX",
              "BANKEX": "BSE_INDEX|BANKEX"}                       # (Upstox's own lists, checked 2027-01-01)
SEG = {"NFO": "NSE_FO", "BFO": "BSE_FO", "MCX": "MCX_FO"}        # its key of a contract = segment|the exchange's token (all 58,852 on 2027-01-01)
