"""Lens's people come only from lens/.env (owner 2026-12-15: "remove the current login workflow linked with the admin … only a login page,
no sign-up … lens has its separate .env, I add the people there … multi-tenant: all the data in my name never visible to another person").

One line a person, in lens/.env (mounted read-only into lens-api at LENS_USERS_FILE; read again whenever the file changes — no restart):
    LENS_USER_<anything>=email|Name|role|scrypt:N:r:p:salt:hash|TOTPKEY
role: admin (everything, plus the data-login and system notices) · trader (Live allowed) · member (research only, no Live).
The password is never stored, only its scrypt hash (":" instead of "$", which docker compose would read as a variable). TOTPKEY = the
authenticator key (base32); a line without one is refused unless LENS_ALLOW_NO_TOTP=1 (the laptop's test accounts only).
Make the lines with `bash lens/deploy/user.sh add <email> "<Name>" <role>` (it asks for the password and shows the authenticator key).

The file is the truth: a person in it is active (lens_users follows: name, role, Live, the password hash); a person taken out of it can no
longer sign in — every session ends at once, the data stays (never deleted). `current()` also asks the file, so a row added to the database
by any other way never signs in."""
import base64
import hashlib
import hmac
import os
import re
import struct
import threading
import time

ENV_FILE = os.environ.get("LENS_USERS_FILE", "/run/lens.env")
LINE = re.compile(r"^\s*(?:export\s+)?LENS_USER_[A-Za-z0-9_]+\s*=\s*(.*?)\s*$")
EMAIL_RE = re.compile(r"^[^@\s|]{1,64}@[^@\s|]{1,190}\.[A-Za-z]{2,}$")
ROLES = ("admin", "trader", "member")
B32 = re.compile(r"^[A-Z2-7]{16,64}$")
_LOCK = threading.Lock()
_CACHE = {"mtime": None, "users": {}, "problems": []}


def allow_no_totp():
    return os.environ.get("LENS_ALLOW_NO_TOTP") == "1"


def parse(text):
    """the file's text → ({email: person}, [problems in words]) — a bad line is left out (and named), never half-used"""
    users, problems = {}, []
    for n, raw in enumerate(text.splitlines(), 1):
        m = LINE.match(raw)
        if not m:
            continue
        v = m.group(1)
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        parts = [p.strip() for p in v.split("|")]
        if len(parts) not in (4, 5):
            problems.append(f"line {n}: needs email|Name|role|hash|authenticator key")
            continue
        email, name, role, h = parts[0].lower(), parts[1], parts[2].lower(), parts[3]
        totp = parts[4].replace(" ", "").upper() if len(parts) == 5 else ""
        if not EMAIL_RE.match(email):
            problems.append(f"line {n}: the email is not valid")
            continue
        if not name or len(name) > 60:
            problems.append(f"line {n} ({email}): the name is missing or too long")
            continue
        if role not in ROLES:
            problems.append(f"line {n} ({email}): role must be one of {', '.join(ROLES)}")
            continue
        hp = h.split(":")
        if len(hp) != 6 or hp[0] != "scrypt":
            problems.append(f"line {n} ({email}): the password hash is not a Lens scrypt hash — make the line with lens/deploy/user.sh")
            continue
        if totp and not B32.match(totp):
            problems.append(f"line {n} ({email}): the authenticator key is not valid")
            continue
        if not totp and not allow_no_totp():
            problems.append(f"line {n} ({email}): no authenticator key — every person needs one (lens/deploy/user.sh makes it)")
            continue
        if email in users:
            problems.append(f"line {n} ({email}): the same email twice — the first line is used")
            continue
        users[email] = {"email": email, "name": name, "role": role, "hash": "$".join(hp), "totp": totp, "live": role in ("admin", "trader")}
    return users, problems


def load():
    """the people now (re-read when the file changed)"""
    try:
        mt = os.stat(ENV_FILE).st_mtime_ns
    except OSError:
        mt = -1
    with _LOCK:
        if mt != _CACHE["mtime"]:
            try:
                with open(ENV_FILE, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                text = ""
            _CACHE["users"], _CACHE["problems"] = parse(text)
            _CACHE["mtime"] = mt
            _CACHE["synced"] = False
            for p in _CACHE["problems"]:
                print(f"lens/.env people: {p}", flush=True)
        return _CACHE["users"]


def get(email):
    return load().get((email or "").lower())


def problems():
    load()
    return list(_CACHE["problems"])


SCHEMA = """
ALTER TABLE lens_users DROP CONSTRAINT IF EXISTS lens_users_role_check;
ALTER TABLE lens_users DROP CONSTRAINT IF EXISTS lens_users_status_check;
ALTER TABLE lens_users ADD COLUMN IF NOT EXISTS totp_last bigint NOT NULL DEFAULT 0;
DROP TABLE IF EXISTS lens_sso;
CREATE TABLE IF NOT EXISTS lens_sessions (
  sid_hash text PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_seen timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  remember boolean NOT NULL DEFAULT false,
  device text NOT NULL DEFAULT '',
  ip text NOT NULL DEFAULT '',
  ver int NOT NULL DEFAULT 1,
  ended_at timestamptz,
  ended_why text NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS lens_sessions_user ON lens_sessions (user_id, created_at DESC);
CREATE TABLE IF NOT EXISTS lens_totp (
  user_id bigint PRIMARY KEY REFERENCES lens_users(id) ON DELETE CASCADE,
  sealed text NOT NULL,
  file_fp text NOT NULL,
  changed_at timestamptz NOT NULL DEFAULT now());
"""


def sync(c):
    """lens_users follows the file: each person in it active with the file's name / role / Live / password hash (a new hash = a new
    password → every session ends); everyone else switched off with every session ended. An empty or unreadable file changes nobody (a
    mistake must never switch everyone off) — nobody can sign in then either, `current()` asks the file. A session carries the person's
    session_ver from when it began (lens_sessions.ver); a new password or being switched off raises it, so those sessions stop at once."""
    people = load()
    if not people:
        return {"active": 0, "off": 0}
    for p in people.values():
        c.execute("""
            INSERT INTO lens_users (email, name, pw_hash, role, status, live_on, approved_at, approved_by)
            VALUES (%(email)s, %(name)s, %(hash)s, %(role)s, 'approved', false, now(), 'lens/.env')
            ON CONFLICT (email) DO UPDATE SET name = EXCLUDED.name, role = EXCLUDED.role, status = 'approved',
              pw_hash = EXCLUDED.pw_hash,
              session_ver = lens_users.session_ver + (CASE WHEN lens_users.pw_hash <> EXCLUDED.pw_hash OR lens_users.status <> 'approved'
                                                         THEN 1 ELSE 0 END),
              approved_at = coalesce(lens_users.approved_at, now()), approved_by = coalesce(lens_users.approved_by, 'lens/.env')""", p)
    gone = c.execute("UPDATE lens_users SET status = 'off', session_ver = session_ver + 1 WHERE status <> 'off' AND NOT (email = ANY(%s)) "
                     "RETURNING id", (list(people),)).fetchall()
    if gone:
        c.execute("UPDATE lens_sessions SET ended_at = now(), ended_why = 'removed from lens/.env' WHERE ended_at IS NULL AND user_id = ANY(%s)",
                  ([r["id"] for r in gone],))
    # the role on the line is the STARTING role only (2026-12-24): given once, to a person with no role yet; after that the access manager
    # (Hyperplane ⚙ Admin → Lens admin → Access manager) decides — and Live follows the "Open Live" permission, not the line
    from . import access
    access.starting_roles(c)
    return {"active": len(people), "off": len(gone)}


def totp_at(secret, n, digits=6):
    """RFC 6238 (SHA-1, 30 s steps, 6 digits) for step n — what Google / Microsoft Authenticator show"""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    h = hmac.new(key, struct.pack(">Q", n), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def totp_step(secret, code, last, now=None):
    """the step a right code belongs to (the one before / now / after, for a phone a few seconds off), never one already used
    (last = the newest step used) → 0 when wrong or used"""
    n0 = int((now if now is not None else time.time()) // 30)
    for n in (n0 - 1, n0, n0 + 1):
        if n > int(last or 0) and hmac.compare_digest(totp_at(secret, n), code):
            return n
    return 0


# ── the authenticator key changed on the page (owner 2026-12-25: "bring the option in the frontend for the TOTP change"). lens/.env stays
# read-only for the web app, so the new key is kept in lens_totp, sealed (AES-256-GCM, HKDF from LENS_SECRET). It counts only while the
# person's key in lens/.env is the one it replaced (file_fp): `user.sh key <email>` — the lost-phone rescue — always wins over it ──
def _seal_key():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"lens-totp", info=b"lens-totp-v1").derive(os.environ["LENS_SECRET"].encode())


def _file_fp(p):
    return hashlib.sha256(b"lens-totp-file:" + p["totp"].encode()).hexdigest()


def new_key():
    return base64.b32encode(os.urandom(20)).decode()


def set_totp(c, uid, p, key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    n = os.urandom(12)
    blob = base64.b64encode(n + AESGCM(_seal_key()).encrypt(n, key.encode(), str(uid).encode())).decode()
    c.execute("INSERT INTO lens_totp (user_id, sealed, file_fp) VALUES (%s, %s, %s) ON CONFLICT (user_id) DO UPDATE SET "
              "sealed = EXCLUDED.sealed, file_fp = EXCLUDED.file_fp, changed_at = now()", (uid, blob, _file_fp(p)))


def totp_of(c, uid, p):
    """the person's authenticator key now ("" = none: only the laptop's test accounts). A changed key that cannot be opened (another
    LENS_SECRET) raises: the replaced key never quietly works again — `user.sh key` makes a new one"""
    r = c.execute("SELECT sealed, file_fp FROM lens_totp WHERE user_id = %s", (uid,)).fetchone()
    if not r or not hmac.compare_digest(r["file_fp"], _file_fp(p)):
        return p["totp"]
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(r["sealed"])
    try:
        return AESGCM(_seal_key()).decrypt(raw[:12], raw[12:], str(uid).encode()).decode()
    except InvalidTag:
        raise TotpUnreadable from None


class TotpUnreadable(Exception):
    pass


def role_of(u):
    p = get(u.get("email"))
    return p["role"] if p else None
