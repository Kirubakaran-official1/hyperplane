"""Lens phone notifications (Phase 3 of the owner's 2026-12-15 plan: "a Lens mobile app exactly like Hyperplane's … the same notifications
… the reminders … the broker / data vendor login"). Copied from Hyperplane's backend/app/push.py (Lens reuses Hyperplane code only by copying):
Web Push — RFC 8030 delivery, RFC 8291 message encryption (aes128gcm), RFC 8292 VAPID signing — verified there byte for byte against RFC
8291's example; and the Android app's own messages through Firebase Cloud Messaging (HTTP v1, a service account), AES-GCM sealed with a key
made on the phone, so neither Google, Apple nor Mozilla can read a message.

  lens_push_keys  Lens's own VAPID key pair (made once; never readable by the per-person login lens_web)
  lens_push_web   a phone / browser that allowed notifications (Web Push: iPhone added to the Home Screen, Android Chrome / the installed app)
  lens_push_app   an install of the Lens Android app (its FCM address + its own key) — Phase 3b, the APK
  from_inbox      every new or reminded Inbox notice (lens_inbox.pushed_at IS NULL), still unread and open, at most 30 minutes old, of a category
                  the person keeps on for the phone (lens_inbox_prefs.phone; all on by default) → one message to each of THAT person's phones;
                  a tap opens /inbox?n=<id>. Run by lens-worker every loop.
The FCM service account is Lens's own copy, mounted into lens-worker only (lens/secrets/firebase/service-account.json → /run/lens-firebase)."""
import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlsplit

from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SCHEMA = """
CREATE TABLE IF NOT EXISTS lens_push_keys (
  id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  private_pem text NOT NULL,
  public_b64 text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS lens_push_web (
  id bigserial PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
  endpoint text NOT NULL UNIQUE,
  p256dh text NOT NULL,
  auth text NOT NULL,
  device text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  last_ok timestamptz,
  fails int NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS lens_push_web_user ON lens_push_web (user_id);
CREATE TABLE IF NOT EXISTS lens_push_app (
  id bigserial PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
  token text NOT NULL UNIQUE,
  key text NOT NULL,
  device text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  last_ok timestamptz,
  fails int NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS lens_push_app_user ON lens_push_app (user_id);
CREATE INDEX IF NOT EXISTS lens_inbox_topush ON lens_inbox (id) WHERE pushed_at IS NULL;
"""

# the push services of Chrome / Android, Safari / iPhone, Firefox and Edge — a subscription pointing anywhere else is refused (the worker
# would otherwise be made to send requests to any address)
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", ".push.apple.com", "updates.push.services.mozilla.com",
              ".push.services.mozilla.com", ".notify.windows.com")
MAX_TEXT = 300
FCM_CREDENTIALS = os.environ.get("FCM_CREDENTIALS", "/run/lens-firebase/service-account.json")
# the Android channels the Lens app makes: which one a message rings in
CHANNELS = ("urgent", "trades", "safety", "login", "research", "system")


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def endpoint_ok(url):
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and not u.port and len(url) <= 1000 and any(host == h.lstrip(".") or host.endswith(h) for h in PUSH_HOSTS)


def keys_ok(p256dh, auth):
    try:
        k, a = unb64u(p256dh), unb64u(auth)
    except (ValueError, TypeError):
        return False
    return len(k) == 65 and k[0] == 4 and len(a) == 16


def ensure_keys(c):
    """made once (the owner login, at start-up) — lens_web can never read it (db.CLOSED)"""
    if c.execute("SELECT 1 FROM lens_push_keys WHERE id = 1").fetchone():
        return
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    c.execute("INSERT INTO lens_push_keys (id, private_pem, public_b64) VALUES (1, %s, %s) ON CONFLICT DO NOTHING", (pem, b64u(pub)))


def _hmac(key, data):
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def encrypt(p256dh, auth, plaintext, salt=None, server_key=None):
    """RFC 8291 (aes128gcm): the message for one phone. Returns the request body."""
    ua_pub = unb64u(p256dh)
    secret = unb64u(auth)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_pub = server_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = server_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hmac(_hmac(secret, shared), b"WebPush: info\x00" + ua_pub + as_pub + b"\x01")
    salt = salt or os.urandom(16)
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    body = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(as_pub)) + as_pub + body


def _vapid(endpoint, private_pem, public_b64):
    """RFC 8292: the signed note that says the message comes from this site"""
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    u = urlsplit(endpoint)
    dom = os.environ.get("LENS_DOMAIN", "")
    sub = f"https://{dom}" if dom and not dom.startswith(":") and "localhost" not in dom else "https://lens.quantfriday.in"
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": sub}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public_b64}"


def send_one(sub, payload, keys, ttl=3600, urgency="high"):
    """one phone; returns the push service's HTTP status (201 = accepted)"""
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    req = urllib.request.Request(sub["endpoint"], data=encrypt(sub["p256dh"], sub["auth"], data), method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": urgency,
        "Authorization": _vapid(sub["endpoint"], keys["private_pem"], keys["public_b64"])})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError):
        return 0


def token_ok(token, key):
    """an app install's FCM address and its own key (32 bytes)"""
    try:
        k = unb64u(key)
    except (ValueError, TypeError):
        return False
    return 20 <= len(token) <= 4096 and all(ch.isascii() and (ch.isalnum() or ch in "-_:.") for ch in token) and len(k) == 32


def seal(key_b64, payload):
    """AES-256-GCM for one app install: base64url(nonce ‖ ciphertext+tag). The app opens it with the key it made (HpMessaging.java)."""
    nonce = os.urandom(12)
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    return b64u(nonce + AESGCM(unb64u(key_b64)).encrypt(nonce, data, None))


_fcm = {"token": None, "exp": 0, "creds": None}


def fcm_creds():
    """the service account (project id, client email, private key) — None when the file is not there"""
    if _fcm["creds"] is None:
        try:
            with open(FCM_CREDENTIALS, encoding="utf-8") as f:
                j = json.load(f)
            _fcm["creds"] = j if all(j.get(k) for k in ("project_id", "client_email", "private_key", "token_uri")) else False
        except (OSError, ValueError):
            _fcm["creds"] = False
    return _fcm["creds"] or None


def fcm_jwt(creds, now=None):
    """the signed sign-in note Google exchanges for a 1-hour access token (RS256, OAuth 2.0 service account)"""
    now = int(now or time.time())
    head = b64u(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = b64u(json.dumps({"iss": creds["client_email"], "scope": "https://www.googleapis.com/auth/firebase.messaging",
                              "aud": creds["token_uri"], "iat": now, "exp": now + 3600}, separators=(",", ":")).encode())
    key = serialization.load_pem_private_key(creds["private_key"].encode(), password=None)
    return f"{head}.{claims}.{b64u(key.sign(f'{head}.{claims}'.encode(), padding.PKCS1v15(), hashes.SHA256()))}"


def _fcm_token(creds):
    if _fcm["token"] and time.time() < _fcm["exp"]:
        return _fcm["token"]
    req = urllib.request.Request(creds["token_uri"], method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"},
                                 data=urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": fcm_jwt(creds)}).encode())
    with urllib.request.urlopen(req, timeout=10) as r:
        j = json.load(r)
    _fcm.update(token=j["access_token"], exp=time.time() + min(int(j.get("expires_in", 3600)), 3600) - 300)
    return _fcm["token"]


def fcm_send(sub, payload, ttl=3600):
    """one app install; returns an HTTP-like status: 200 sent · 404 the install is gone · 0 not set up / no answer · other = try later"""
    creds = fcm_creds()
    if not creds:
        return 0
    try:
        tok = _fcm_token(creds)
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return 0
    msg = {"message": {"token": sub["token"], "data": {"e": seal(sub["key"], payload)}, "android": {"priority": "HIGH", "ttl": f"{ttl}s"}}}
    req = urllib.request.Request(f"https://fcm.googleapis.com/v1/projects/{creds['project_id']}/messages:send", method="POST",
                                 data=json.dumps(msg).encode(), headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        if e.code == 401:
            _fcm["token"] = None                                  # signed out early: a new token next time
        try:
            det = json.loads(e.read() or b"{}").get("error", {})
        except ValueError:
            det = {}
        codes = {d.get("errorCode") for d in det.get("details", []) if isinstance(d, dict)}
        return 404 if e.code == 404 or "UNREGISTERED" in codes else e.code
    except (urllib.error.URLError, OSError):
        return 0


# what rings like a call (owner 2026-12-15: "only the live trades failure, the broker failure, or any legs out of control — that is it"):
#   a LIVE trade failing      an entry not placed / refused by the broker, a live deployment that could not take its step
#   a broker failure          an account not signed in (the 08:00 – 09:30 reminders), the automatic sign-in stopped, orders stopped (halted)
#   a leg out of control      an exit that could not be sent / is waiting, a stop loss cancelled at the broker, a position Lens and the
#                             broker disagree on (the order-desk alerts)
# Never: Paper or Shadow deployments (no real money), trades, data / system notices, research. "test_ring" = the Test the ring button.
RING_SAFETY = ("not_placed", "alert", "halted", "exit_stopped", "step")
RING_BROKER = ("login", "login_stop")


def urgent(n):
    """does this notice ring like a call? (the Lens app's urgent channel: the alarm sound until it is opened; Web Push: stays on screen,
    a long vibration). n carries its deployment's mode (dep_mode / dep_shadow) when it is about a deployment"""
    if n.get("kind") == "test_ring":
        return True
    live = n.get("dep_mode") is None or (n.get("dep_mode") == "live" and not n.get("dep_shadow"))   # (no deployment: an account-level notice)
    if n.get("cat") == "safety" and n.get("kind") in RING_SAFETY:
        return live
    if n.get("cat") == "broker" and n.get("kind") in RING_BROKER:
        return n.get("sev") in ("warn", "alert")
    return False


def channel_of(cat):
    return {"live": "trades", "paper": "trades", "safety": "safety", "broker": "login", "data": "login", "research": "research"}.get(cat, "system")


def phone_text(n):
    """(bold line, text) of one notice for the phone — its words, plain"""
    b = n["body"] if isinstance(n["body"], dict) else {}
    text = " ".join(str(b.get("text") or "").split())[:MAX_TEXT] or "Tap to open it in your Inbox"
    return n["title"][:120], text


def subscribe(c, uid, endpoint, p256dh, auth, device):
    """(the owner login) a phone / browser for this person — one that was another person's moves (an endpoint is one phone); 10 at most"""
    c.execute("DELETE FROM lens_push_web WHERE endpoint = %s", (endpoint,))
    c.execute("INSERT INTO lens_push_web (user_id, endpoint, p256dh, auth, device) VALUES (%s, %s, %s, %s, %s)", (uid, endpoint, p256dh, auth, device[:80]))
    c.execute("DELETE FROM lens_push_web WHERE user_id = %s AND id NOT IN (SELECT id FROM lens_push_web WHERE user_id = %s ORDER BY created_at DESC LIMIT 10)",
              (uid, uid))


def subscribe_app(c, uid, token, key, device):
    c.execute("DELETE FROM lens_push_app WHERE token = %s", (token,))
    c.execute("INSERT INTO lens_push_app (user_id, token, key, device) VALUES (%s, %s, %s, %s)", (uid, token, key, device[:80]))
    c.execute("DELETE FROM lens_push_app WHERE user_id = %s AND id NOT IN (SELECT id FROM lens_push_app WHERE user_id = %s ORDER BY created_at DESC LIMIT 10)",
              (uid, uid))


def _settle(c, table, sid, st):
    """after one send: a good answer clears the failures; 404 / 410 removes the phone; 20 failures in a row too"""
    if 200 <= st < 300:
        c.execute(f"UPDATE {table} SET last_ok = now(), fails = 0 WHERE id = %s", (sid,))
        return "ok"
    if st in (404, 410):
        c.execute(f"DELETE FROM {table} WHERE id = %s", (sid,))
        return "gone"
    if st:                                                      # 0 = no answer / not set up: not the phone's fault
        c.execute(f"UPDATE {table} SET fails = fails + 1 WHERE id = %s", (sid,))
        c.execute(f"DELETE FROM {table} WHERE id = %s AND fails >= 20", (sid,))
    return "fail"


def from_inbox(c, limit=200, sender=send_one, app_sender=fcm_send):
    """lens-worker: every new / reminded notice, still unread and open, ≤ 30 minutes old → each of its owner's phones once (a test is
    always sent; other notices follow the person's phone categories). Everything else is only marked. → (notices sent, phones reached)"""
    c.execute("UPDATE lens_inbox n SET pushed_at = now() WHERE pushed_at IS NULL AND (read_at IS NOT NULL OR done_at IS NOT NULL "
              "OR updated_at < now() - interval '30 minutes' OR NOT (EXISTS (SELECT 1 FROM lens_push_web s WHERE s.user_id = n.user_id) "
              "OR EXISTS (SELECT 1 FROM lens_push_app a WHERE a.user_id = n.user_id)))")
    rows = c.execute("SELECT n.id, n.user_id, n.cat, n.kind, n.sev, n.title, n.body, n.ref, p.phone, d.mode AS dep_mode, "
                     "coalesce((d.settings->>'shadow')::boolean, false) AS dep_shadow FROM lens_inbox n "
                     "LEFT JOIN lens_inbox_prefs p ON p.user_id = n.user_id "
                     "LEFT JOIN live_deployments d ON d.id = CASE WHEN n.ref->>'dep' ~ '^[0-9]+$' THEN (n.ref->>'dep')::bigint END "
                     "WHERE n.pushed_at IS NULL ORDER BY n.id LIMIT %s FOR UPDATE OF n SKIP LOCKED", (limit,)).fetchall()
    if not rows:
        return 0, 0
    keys = c.execute("SELECT private_pem, public_b64 FROM lens_push_keys WHERE id = 1").fetchone()
    sent = reached = 0
    for r in rows:
        from . import inbox as _ib
        if r["kind"] not in ("test", "test_ring") and not _ib.wanted(r["phone"] or {}, r["cat"], r["kind"], r["sev"]):
            c.execute("UPDATE lens_inbox SET pushed_at = now() WHERE id = %s", (r["id"],))
            continue
        head, text = phone_text(r)
        # a tap opens where it happened (owner 2026-12-15: "if some live gone wrong, take me to the respective live itself")
        dep = ((r.get("ref") or {}) if isinstance(r.get("ref"), dict) else {}).get("dep")
        url = (f"/live/{int(dep)}?n={r['id']}" if dep and r["cat"] in ("live", "paper", "safety") else
               f"/brokers?n={r['id']}" if r["cat"] == "broker" else f"/inbox?n={r['id']}")
        payload = {"title": head, "body": text, "url": url, "tag": f"n{r['id']}", "cat": channel_of(r["cat"])}
        rk = _ib.rule_of(r["cat"], r["kind"], r["sev"])               # (the ring switch of its failure row; older prefs: the category's)
        rings = (r["phone"] or {}).get(f"ring:{rk}") if rk else None
        ring_ok = rings if rings is not None else (r["phone"] or {}).get(f"ring:{r['cat']}")
        if urgent(r) and (r["kind"] == "test_ring" or ring_ok is not False):
            payload.update(urgent=True, cat="urgent")                 # (the person may switch the ring off per kind: still a notification)
        subs = c.execute("SELECT id, endpoint, p256dh, auth FROM lens_push_web WHERE user_id = %s", (r["user_id"],)).fetchall() if keys else []
        apps = c.execute("SELECT id, token, key FROM lens_push_app WHERE user_id = %s", (r["user_id"],)).fetchall()
        res = [_settle(c, "lens_push_web", x["id"], sender(x, payload, keys)) for x in subs]
        res += [_settle(c, "lens_push_app", a["id"], app_sender(a, payload)) for a in apps]
        reached += res.count("ok")
        sent += 1
        c.execute("UPDATE lens_inbox SET pushed_at = now() WHERE id = %s", (r["id"],))
    return sent, reached
