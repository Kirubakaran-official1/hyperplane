"""Upstox — an ADMIN data source beside Fyers (owner 2026-12-10: "I have the Upstox account already, how to connect"). Fyers stays the one
data set; Upstox's expired-contract minutes (Upstox Plus) are only for what Fyers does not have (whole days missing at Fyers, e.g. NIFTY /
BANKNIFTY options 12 – 13 Sep 2023). One account for the whole of Lens (id = 1). The API secret and the access token are sealed with
AES-256-GCM (HKDF from LENS_SECRET, salt "lens-upstox"; the field name is the associated data) and never returned to the screen.
Sign-in = OAuth like Fyers: Connect → Upstox's page → it sends the browser to the app's Redirect URL with ?code=…&state=… → the admin pastes
that whole address (the page itself need not load) → the code is exchanged for the day's token. `check` reads the profile and asks the
expired-instruments list (Upstox Plus) how far back NIFTY / BANKNIFTY expiries go — the answer to "does Upstox have the days we miss".
"""
import base64
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

API = os.environ.get("UPSTOX_API_BASE", "https://api.upstox.com").rstrip("/")
UA = "Mozilla/5.0 (Lens data client)"
SECRETS = ("api_secret", "access_token")
REDIRECT = "https://127.0.0.1/upstox"
PROBE = (("NIFTY", "NSE_INDEX|Nifty 50"), ("BANKNIFTY", "NSE_INDEX|Nifty Bank"), ("SENSEX", "BSE_INDEX|SENSEX"))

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
ALTER TABLE upstox_settings ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'manual';
CREATE TABLE IF NOT EXISTS upstox_oauth (state text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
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


def out(r):
    """for the admin page: never a secret — only whether each one is saved"""
    return {"api_key": r["api_key"], "redirect_uri": r["redirect_uri"] or REDIRECT, "set": {k: k in r["sealed"] for k in SECRETS},
            "token_at": r["token_at"], "profile": r["profile"], "expired": r["expired"], "checked_at": r["checked_at"], "check_ok": r["check_ok"],
            "check_note": r["check_note"], "updated_by": r["updated_by"], "updated_at": r["updated_at"], "mode": r.get("mode", "manual"),
            # Upstox's token ends at 03:30 IST the next morning (its docs); a new one needs the browser sign-in
            "limits": {"per_sec": 50, "per_min": 500, "per_30min": 2000}}


def save(c, api_key, api_secret, redirect_uri, who):
    r = row(c)
    sealed = dict(r["sealed"])
    changed = (api_key and api_key != r["api_key"]) or bool(api_secret) or (redirect_uri and redirect_uri != (r["redirect_uri"] or REDIRECT))
    if api_secret:
        sealed["api_secret"] = seal("api_secret", api_secret)
    if changed:                                   # another app → the old day's token is not this app's any more
        sealed.pop("access_token", None)
    c.execute("UPDATE upstox_settings SET api_key = %s, redirect_uri = %s, sealed = %s::jsonb, updated_by = %s, updated_at = now()"
              + (", token_at = NULL, profile = NULL, expired = NULL, checked_at = NULL, check_ok = NULL, check_note = ''" if changed else "")
              + " WHERE id = 1", (api_key or r["api_key"], redirect_uri or r["redirect_uri"] or REDIRECT, json.dumps(sealed), who))


def remove(c, who):
    c.execute("UPDATE upstox_settings SET api_key = '', redirect_uri = '', sealed = '{}'::jsonb, token_at = NULL, profile = NULL, expired = NULL, "
              "checked_at = NULL, check_ok = NULL, check_note = '', updated_by = %s, updated_at = now() WHERE id = 1", (who,))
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


def _req(method, path, token=None, form=None, timeout=20):
    h = {"Accept": "application/json", "User-Agent": UA}
    if token:
        h["Authorization"] = f"Bearer {token}"
    data = None
    if form is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode()
    rq = urllib.request.Request(API + path, method=method, headers=h, data=data)
    with urllib.request.urlopen(rq, timeout=timeout) as f:
        return json.loads(f.read().decode() or "{}")


def _why(e):
    body = e.read().decode(errors="replace")[:400]
    try:
        j = json.loads(body)
        er = (j.get("errors") or [{}])[0]
        body = f"{er.get('message') or j.get('message') or body}" + (f" ({er.get('errorCode')})" if er.get("errorCode") else "")
    except (ValueError, AttributeError, IndexError):
        pass
    return body


def finish_from_link(c, link):
    """the whole address the browser went to after Upstox's sign-in (…?code=…&state=…). The state must be a Connect click of the last 10
    minutes (single use)."""
    link = (link or "").strip()
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
    code, state = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
    if not code:
        raise ValueError("Paste the whole address from the browser bar after the Upstox sign-in (it has code= in it)")
    if not state or not c.execute("DELETE FROM upstox_oauth WHERE state = %s AND created_at > now() - interval '10 minutes' RETURNING state",
                                  (state,)).fetchone():
        raise ValueError("This sign-in is not from a Connect click of the last 10 minutes — click Connect Upstox again")
    c.commit()                                    # the Connect click is used up even if Upstox refuses the code
    r = row(c)
    try:
        t = _req("POST", "/v2/login/authorization/token", form={"code": code, "client_id": r["api_key"], "redirect_uri": r["redirect_uri"] or REDIRECT,
                                                                "client_secret": unseal("api_secret", r["sealed"]["api_secret"]),
                                                                "grant_type": "authorization_code"})
    except urllib.error.HTTPError as e:
        raise ValueError(f"Upstox refused the sign-in ({e.code}): {_why(e)}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ValueError(f"Upstox could not be reached: {getattr(e, 'reason', e)}")
    tok = t.get("access_token")
    if not tok:
        raise ValueError("Upstox did not return a token")
    sealed = dict(r["sealed"])
    sealed["access_token"] = seal("access_token", tok)
    c.execute("UPDATE upstox_settings SET sealed = %s::jsonb, token_at = now(), profile = NULL, expired = NULL, checked_at = NULL, check_ok = NULL, "
              "check_note = '' WHERE id = 1", (json.dumps(sealed),))
    return check(c)


def check(c):
    """the profile (the token works) + the expired-contract expiries of NIFTY / BANKNIFTY / SENSEX (Upstox Plus: how far back they go)"""
    r = row(c)
    if "access_token" not in r["sealed"]:
        raise ValueError("Connect Upstox first")
    tok = unseal("access_token", r["sealed"]["access_token"])
    ok, note, prof, exp = False, "", None, None
    try:
        p = (_req("GET", "/v2/user/profile", tok).get("data") or {})
        prof = {"user_id": p.get("user_id"), "exchanges": p.get("exchanges"), "active": p.get("is_active")}
        ok, exp, notes = True, {}, []
        for name, key in PROBE:
            try:
                d = _req("GET", "/v2/expired-instruments/expiries?" + urllib.parse.urlencode({"instrument_key": key}), tok).get("data") or []
                d = sorted(d)
                exp[name] = {"n": len(d), "first": d[0] if d else None, "last": d[-1] if d else None}
            except urllib.error.HTTPError as e:
                w = _why(e)
                exp[name] = {"error": w}
                notes.append("Expired contracts need Upstox Plus — activate it in the Upstox app (Get Plus), then click Connect again"
                             if "1149" in w or e.code in (401, 403) else f"{name}: Upstox answered {e.code}: {w}")
        note = "; ".join(dict.fromkeys(notes))
    except urllib.error.HTTPError as e:
        note = f"Upstox refused the token ({e.code}): {_why(e)} — click Connect Upstox again" if e.code in (401, 403) else f"Upstox answered {e.code}: {_why(e)}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        note = f"Upstox could not be reached: {getattr(e, 'reason', e)}"
    c.execute("UPDATE upstox_settings SET profile = %s::jsonb, expired = %s::jsonb, checked_at = now(), check_ok = %s, check_note = %s WHERE id = 1",
              (json.dumps(prof) if prof else None, json.dumps(exp) if exp is not None else None, ok, note))
    return out(row(c))
