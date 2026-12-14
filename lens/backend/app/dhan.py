"""Dhan — an ADMIN data source beside Fyers (owner 2026-12-09: "if Fyers is in the admin, keep Dhan there as well … only the admin can load
the data … the data must be one set, not two: Dhan only fetches what is left, and any instruments Fyers lacks").
One account for the whole of Lens (like fyers_settings, id = 1); the token and keys are sealed with AES-256-GCM (HKDF from LENS_SECRET, salt
"lens-dhan"; the field name is the associated data) and never returned to the screen. `check` reads Dhan's profile to show the token's and the
Data API's validity.
The data engine (2026-12-10, owner: "two vendor engines, the same, no dependency on each other — Dhan the backup"): `Dhan` = its own pace
(80 % of Dhan's Data API: 4 a second, 80,000 a day — sliding windows), its own call log (`dhan_calls`), its own errors (805 too many → a 65 s
pause, twice in a day → until tomorrow; 806 not subscribed / a refused token → the job stops with the reason; a network drop → asked again,
never "no data"). `rolling` = Dhan's expired options (ATM ±10 near expiry, one day a call, 5 years back, the real strike per minute).
"""
import base64
import collections
import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

API = os.environ.get("DHAN_API_BASE", "https://api.dhan.co").rstrip("/")
UA = "Mozilla/5.0 (Lens data client)"
SECRETS = ("access_token", "api_key", "api_secret")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dhan_settings (
  id int PRIMARY KEY CHECK (id = 1),
  client_id text NOT NULL DEFAULT '',
  sealed jsonb NOT NULL DEFAULT '{}'::jsonb,
  token_at timestamptz,
  profile jsonb,
  checked_at timestamptz,
  check_ok boolean,
  check_note text NOT NULL DEFAULT '',
  updated_by text NOT NULL DEFAULT '',
  updated_at timestamptz NOT NULL DEFAULT now());
INSERT INTO dhan_settings (id) VALUES (1) ON CONFLICT DO NOTHING;
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS overlap jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'auto';
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS token_exp timestamptz;
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS renew_note text NOT NULL DEFAULT '';
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS renew_at timestamptz;
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS holes jsonb;
ALTER TABLE dhan_settings ADD COLUMN IF NOT EXISTS holes_at timestamptz;
CREATE TABLE IF NOT EXISTS dhan_calls (
  id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), path text NOT NULL, status int NOT NULL, ms int NOT NULL DEFAULT 0,
  job_id bigint, note text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS dhan_calls_at ON dhan_calls (at);
"""
IST = timezone(timedelta(hours=5, minutes=30))
PER_SEC = float(os.environ.get("DHAN_PER_SEC", "4"))            # Dhan Data APIs: 5 a second, 1,00,000 a day → 80 %
PER_DAY = int(os.environ.get("DHAN_PER_DAY", "80000"))
RATE_WAIT = int(os.environ.get("DHAN_RATE_WAIT", "65"))
# Dhan's own numbers for the indices (its scrip master, segment I; checked 2026-12-10) and the F&O segment their options trade in
UNDERLYING = {"NIFTY": (13, "NSE_FNO"), "BANKNIFTY": (25, "NSE_FNO"), "FINNIFTY": (27, "NSE_FNO"), "NIFTYNXT50": (38, "NSE_FNO"),
              "MIDCPNIFTY": (442, "NSE_FNO"), "SENSEX": (51, "BSE_FNO"), "BANKEX": (69, "BSE_FNO")}
OFFSETS = 10                                                     # ATM ±10 (Dhan: index options, near expiry)


def _key():
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"lens-dhan", info=b"lens-dhan-v1").derive(os.environ["LENS_SECRET"].encode())


def seal(field, text):
    n = os.urandom(12)
    return base64.b64encode(n + AESGCM(_key()).encrypt(n, text.encode(), field.encode())).decode()


def unseal(field, blob):
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], field.encode()).decode()


def row(c):
    return c.execute("SELECT * FROM dhan_settings WHERE id = 1").fetchone()


def token_exp(tok):
    """the expiry written inside Dhan's token (a JWT: its "exp") — None if it cannot be read"""
    try:
        part = tok.split(".")[1]
        exp = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"]
        return datetime.fromtimestamp(int(exp), IST)
    except (IndexError, KeyError, ValueError, TypeError):
        return None


def out(r):
    """for the admin page: never a secret — only whether each one is saved"""
    return {"client_id": r["client_id"], "set": {k: k in r["sealed"] for k in SECRETS}, "token_at": r["token_at"], "profile": r["profile"],
            "mode": r.get("mode", "auto"), "token_exp": r.get("token_exp"), "renew_note": r.get("renew_note", ""), "renew_at": r.get("renew_at"),
            "checked_at": r["checked_at"], "check_ok": r["check_ok"], "check_note": r["check_note"], "updated_by": r["updated_by"],
            "updated_at": r["updated_at"]}


def save(c, client_id, values, clear, who):
    r = row(c)
    sealed = dict(r["sealed"])
    for k in clear:
        sealed.pop(k, None)
    for k, v in values.items():
        if v:
            sealed[k] = seal(k, v)
    sets = {"sealed": json.dumps(sealed), "updated_by": who}
    if client_id is not None:
        sets["client_id"] = client_id
    if values.get("access_token") or "access_token" in clear or (client_id is not None and client_id != r["client_id"]):
        sets.update(token_at=None if "access_token" not in sealed else "now", profile=None, checked_at=None, check_ok=None, check_note="")
    cols = ", ".join(f"{k} = now()" if v == "now" else f"{k} = %s::jsonb" if k in ("sealed", "profile") else f"{k} = %s" for k, v in sets.items())
    c.execute(f"UPDATE dhan_settings SET {cols}, updated_at = now() WHERE id = 1", [v for v in sets.values() if v != "now"])
    if values.get("access_token"):
        c.execute("UPDATE dhan_settings SET token_exp = %s, renew_note = '' WHERE id = 1", (token_exp(values["access_token"]),))


def remove(c, who):
    c.execute("UPDATE dhan_settings SET client_id = '', sealed = '{}'::jsonb, token_at = NULL, profile = NULL, checked_at = NULL, check_ok = NULL, "
              "check_note = '', token_exp = NULL, renew_note = '', renew_at = NULL, updated_by = %s, updated_at = now() WHERE id = 1", (who,))


def _get(path, token, client_id):
    rq = urllib.request.Request(API + path, headers={"access-token": token, "client-id": client_id, "Accept": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(rq, timeout=15) as f:
        return json.loads(f.read().decode() or "{}")


def check(c):
    """reads Dhan's profile with the saved token: the token's validity and whether the Data API is active → stored for the page"""
    r = row(c)
    if not r["client_id"] or "access_token" not in r["sealed"]:
        raise ValueError("Save the client ID and the access token first")
    ok, note, prof = False, "", None
    try:
        p = _get("/v2/profile", unseal("access_token", r["sealed"]["access_token"]), r["client_id"])
        prof = {k: p.get(k) for k in ("dhanClientId", "tokenValidity", "activeSegment", "dataPlan", "dataValidity")}
        if prof["dhanClientId"] and str(prof["dhanClientId"]) != r["client_id"]:
            note = f"The token belongs to client {prof['dhanClientId']}, not {r['client_id']}"
        elif str(prof.get("dataPlan") or "").lower() != "active":
            ok, note = True, "Signed in, but the Data API is not active on this account (Dhan → DhanHQ APIs → Data API)"
        else:
            ok = True
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        try:
            j = json.loads(body)
            body = j.get("errorMessage") or j.get("message") or body
        except ValueError:
            pass
        note = f"Dhan refused the token ({e.code}): {body}" if e.code in (401, 403) else f"Dhan answered {e.code}: {body}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        note = f"Dhan could not be reached: {getattr(e, 'reason', e)}"
    c.execute("UPDATE dhan_settings SET profile = %s::jsonb, checked_at = now(), check_ok = %s, check_note = %s WHERE id = 1",
              (json.dumps(prof) if prof else None, ok, note))
    return out(row(c))


# ── the automatic renewal (2026-12-10: "both automatic, with an option to turn it to manual / pause") ──
RENEW_BEFORE_H = 3                      # Dhan renews only a token still active: done when under 3 hours are left
RENEW_RETRY_MIN = 15


def auto_renew(c, now=None):
    """worker, every loop: Automatic mode → GET /v2/RenewToken (headers access-token + dhanClientId) shortly before the token ends; the
    answer's accessToken replaces the old one (which Dhan expires). Manual and Paused never call; an ended token needs a new paste."""
    r = row(c)
    now = now or datetime.now(IST)
    if r.get("mode", "auto") != "auto" or not r["client_id"] or "access_token" not in r["sealed"]:
        return None
    tok = unseal("access_token", r["sealed"]["access_token"])
    exp = r.get("token_exp") or token_exp(tok)
    if not exp:
        return None
    if exp <= now:
        if (r.get("renew_note") or "").startswith("The token has ended"):
            return None                                          # said once already (was logged "failed" every 5 s)
        c.execute("UPDATE dhan_settings SET renew_note = %s, renew_at = now() WHERE id = 1",
                  ("The token has ended — generate a new one on web.dhan.co and paste it here",))
        c.commit()
        return False
    if (exp - now).total_seconds() > RENEW_BEFORE_H * 3600:
        return None
    if r.get("renew_at") and (now - r["renew_at"]).total_seconds() < RENEW_RETRY_MIN * 60:
        return None
    rq = urllib.request.Request(API + "/v2/RenewToken", method="GET", headers={"access-token": tok, "dhanClientId": r["client_id"],
                                                                              "Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(rq, timeout=20) as f:
            st, j = f.status, json.loads(f.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        st, j = e.code, {"errorMessage": e.read().decode(errors="replace")[:200]}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        st, j = 0, {"errorMessage": f"network: {getattr(e, 'reason', e)}"}
    _log("/v2/RenewToken", st, int((time.perf_counter() - t0) * 1000), None)
    new = (j.get("accessToken") or j.get("access_token") or j.get("token")) if isinstance(j, dict) and st == 200 else None
    if new:
        sealed = dict(r["sealed"])
        sealed["access_token"] = seal("access_token", new)
        ne = token_exp(new)
        if not ne and j.get("expiryTime"):
            try:
                ne = datetime.fromisoformat(str(j["expiryTime"])).replace(tzinfo=IST)
            except ValueError:
                ne = None
        c.execute("UPDATE dhan_settings SET sealed = %s::jsonb, token_at = now(), token_exp = %s, renew_note = %s, renew_at = now() WHERE id = 1",
                  (json.dumps(sealed), ne, f"Renewed by Lens at {now:%H:%M}"))
        c.commit()
        return True
    why = (j.get("errorMessage") or j.get("message") or f"HTTP {st}") if isinstance(j, dict) else f"HTTP {st}"
    c.execute("UPDATE dhan_settings SET renew_note = %s, renew_at = now() WHERE id = 1", (f"The automatic renewal failed: {why}"[:300],))
    c.commit()
    return False


# ── the data engine ──
class Stop(Exception):
    """the job cannot go on: Dhan refused the token, the Data API is not subscribed, or Dhan is not set up"""


class Wait(Exception):
    def __init__(self, msg, until):
        super().__init__(msg)
        self.until = until


class Offline(Exception):
    """Dhan could not be reached (asked again later — never counted as "no data")"""


class Bad(Exception):
    """Dhan refused this one request (a bad date, expiry or instrument): that request has no data"""


_LOCK = threading.Lock()
_SEC = collections.deque()
_HITS = {"day": None, "n": 0}


def _pace():
    with _LOCK:
        while True:
            now = time.monotonic()
            while _SEC and now - _SEC[0] > 1.05:
                _SEC.popleft()
            if len(_SEC) < PER_SEC:
                _SEC.append(now)
                return
            time.sleep(max(0.01, 1.05 - (now - _SEC[0]) + 0.01))


def _midnight():
    n = datetime.now(IST)
    return datetime.combine(n.date(), datetime.min.time(), IST)


def tomorrow():
    return _midnight() + timedelta(days=1, minutes=5)


def used_today(c):
    return c.execute("SELECT count(*) AS n FROM dhan_calls WHERE at >= %s", (_midnight(),)).fetchone()["n"]


def _log(path, status, ms, job_id, note=""):
    from .db import pool
    try:
        with pool.connection() as lc:
            lc.execute("INSERT INTO dhan_calls (path, status, ms, job_id, note) VALUES (%s, %s, %s, %s, %s)", (path, status, ms, job_id, note[:200]))
    except Exception:                                            # noqa: BLE001 — the log never stops a job
        pass


def _kind(st, j):
    """Dhan's answer → ok | rate | token | plan | bad | error (Data API codes 805 / 806 / 807 – 810 / 811 – 814, trading DH-90x)"""
    code = str(j.get("errorCode") or j.get("error_code") or j.get("code") or "")
    msg = str(j.get("errorMessage") or j.get("message") or j.get("remarks") or "")
    if st == 200 and not code:
        return "ok", ""
    text = f"{code} {msg}".strip()
    if st == 429 or "805" in code or "DH-904" in code:
        return "rate", text
    if "806" in code or "DH-902" in code or "not subscribed" in msg.lower():
        return "plan", text
    if st in (401, 403) or any(x in code for x in ("807", "808", "809", "810", "DH-901")):
        return "token", text
    if any(x in code for x in ("811", "812", "813", "814", "DH-905", "DH-906")) or st == 400:
        return "bad", text
    return "error", text or f"HTTP {st}"


class Dhan:
    """one job's Dhan client — the pace and the day's count are shared by every job of the process"""

    def __init__(self, c, job_id=None):
        r = row(c)
        if not r["client_id"] or "access_token" not in r["sealed"]:
            raise Stop("Dhan is not set up — save the client ID and the access token in the Dhan tab")
        self.token, self.client, self.job = unseal("access_token", r["sealed"]["access_token"]), r["client_id"], job_id
        self.used = used_today(c)

    def post(self, path, body):
        if self.used >= PER_DAY:
            raise Wait(f"Today's Dhan allowance ({PER_DAY:,} requests) is used up", tomorrow())
        for attempt in range(5):
            _pace()
            t0 = time.perf_counter()
            rq = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST",
                                        headers={"access-token": self.token, "client-id": self.client, "Content-Type": "application/json",
                                                 "Accept": "application/json", "User-Agent": UA})
            try:
                with urllib.request.urlopen(rq, timeout=30) as f:
                    st, raw = f.status, f.read()
            except urllib.error.HTTPError as e:
                st, raw = e.code, e.read()
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                _log(path, 0, int((time.perf_counter() - t0) * 1000), self.job, f"network: {getattr(e, 'reason', e)}")
                time.sleep(3 * (attempt + 1))
                continue
            ms = int((time.perf_counter() - t0) * 1000)
            self.used += 1
            try:
                j = json.loads(raw.decode() or "{}")
            except ValueError:
                j = {"errorMessage": raw.decode(errors="replace")[:200]}
            kind, why = _kind(st, j if isinstance(j, dict) else {})
            _log(path, st, ms, self.job, why)
            if kind == "ok":
                return j
            if kind == "rate":
                d = date.today()
                _HITS["n"] = _HITS["n"] + 1 if _HITS["day"] == d else 1
                _HITS["day"] = d
                if _HITS["n"] >= 2:
                    raise Wait("Dhan's request limit was hit twice today", tomorrow())
                time.sleep(RATE_WAIT)
                continue
            if kind == "token":
                raise Stop(f"Dhan refused the access token ({why}) — paste a new one in the Dhan tab")
            if kind == "plan":
                raise Stop(f"Dhan's Data API is not active on this account ({why})")
            if kind == "bad":
                raise Bad(why)
            time.sleep(3 * (attempt + 1))                        # a server error: asked again
        raise Offline("Dhan could not be reached")

    def rolling(self, idx, day, flag, off, cp, code=1):
        """one day of an expired (or past) option series, ATM + off, from Dhan's rolling-option data → [{ts, open … oi, iv, strike, spot}]"""
        sid, seg = UNDERLYING[idx]
        body = {"exchangeSegment": seg, "interval": "1", "securityId": str(sid), "instrument": "OPTIDX", "expiryFlag": flag, "expiryCode": code,
                "strike": "ATM" if off == 0 else f"ATM{off:+d}", "drvOptionType": "CALL" if cp == "CE" else "PUT",
                "requiredData": ["open", "high", "low", "close", "volume", "oi", "iv", "strike", "spot"],
                "fromDate": day.isoformat(), "toDate": (day + timedelta(days=1)).isoformat()}
        try:
            j = self.post("/v2/charts/rollingoption", body)
        except Bad:
            return []
        d = ((j.get("data") or {}).get("ce" if cp == "CE" else "pe")) or {}
        ts = d.get("timestamp") or []
        cols = ("open", "high", "low", "close", "volume", "oi", "iv", "strike", "spot")
        arr = {k: d.get(k) or [] for k in cols}
        out = []
        for i, x in enumerate(ts):
            r = {"ts": int(x)}
            for k in cols:
                r[k] = arr[k][i] if i < len(arr[k]) else None
            out.append(r)
        return out
