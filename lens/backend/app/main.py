"""Hyperplane LENS — the API (sign-up with approval, sign-in) + the admin data for Hyperplane's admin dashboard (Admin → Lens admin).

A separate entity from Hyperplane: its own database, its own secret, its own cookie (`lens_session`, host-only on the Lens address).
Hyperplane accounts and Hyperplane cookies mean nothing here. Security follows Hyperplane's customer service:
  · scrypt passwords (security.py) · the same answer for every failed sign-in · 5 failures → 15 minutes locked
  · sign-in / sign-up limits per address and per email · a session version that signs every device out (block, password change)
  · state-changing requests need the X-Lens header and a same-site Origin (no cross-site form can send one)
Lens has no admin page of its own (owner 2026-11-21): Hyperplane's admin dashboard shows "Lens admin". Its server calls /internal/admin/*
here over the private docker network with LENS_ADMIN_KEY; Lens's web server (lens-web) only passes /api/*, so /internal is never public.
"""
import urllib.parse
import copy
import hmac
import json
import math
import os
import re
import time
from datetime import date, datetime, timedelta
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Literal

from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response, Query
from fastapi.responses import HTMLResponse, JSONResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import inbox as _inbox
from . import fyers as fy
from . import dhanfill as _dhanfill                                              # Dhan fills what Fyers lacks (2026-12-10)
from . import dhan as _dhan                                                      # the admin's second data source (2026-12-09)
from . import upstox as _upstox, upfill as _upfill, vendors as _vendors           # the third one, and the switch of all three (2027-01-01)
from .db import init_db, pool, udb
from .security import hash_password, verify_password
from . import users as _users

SECRET = os.environ["LENS_SECRET"]
if len(SECRET) < 32:
    raise SystemExit("LENS_SECRET must be at least 32 characters (deploy/setup.sh makes one)")
COOKIE, SESSION_SECONDS, REMEMBER_SECONDS, TICKET_SECONDS = "lens_session", 7 * 24 * 3600, 30 * 24 * 3600, 300
ADMIN_KEY = os.environ.get("LENS_ADMIN_KEY", "")
DUMMY_HASH = hash_password("not-a-real-password-just-equal-timing")
LOCK_AFTER, LOCK_MINUTES = 5, 15


@asynccontextmanager
async def lifespan(_app):
    init_db()
    try:
        _people_sync()                        # lens_users follows lens/.env from the first request on
    except Exception as e:                    # noqa: BLE001 — a bad file is reported, never stops Lens
        print(f"lens/.env people: {e}", flush=True)

    def _warm():                              # 2026-12-09: the admin's data console answers at once after a restart (cold: ~14 s)
        try:
            with pool.connection() as c:
                fy.load_scripts(c, 0)
                _lab.coverage(c)
                _summaries60()
                _dl_rate(c)
        except Exception:                     # noqa: BLE001 — only a warm-up
            pass
    import threading
    threading.Thread(target=_warm, daemon=True).start()
    threading.Thread(target=lambda: _tx_loop(), daemon=True).start()     # copied quants re-run here (2026-12-23, transfer.py)
    try:                                      # the page's requests to the live service (2026-12-14: square off a leg) — lens-live makes it too
        from .live import paper as _p0
        with pool.connection() as c:
            c.execute(_p0.COMMANDS_SCHEMA)
    except Exception:                         # noqa: BLE001 — no live tables yet on a fresh database
        pass
    try:                                      # a Live test cut off by this restart (its thread lived in this process)
        with pool.connection() as c:
            c.execute("UPDATE live_checks SET status = 'stopped', ended_at = now(), steps = steps || %s::jsonb WHERE status = 'running'",
                      (json.dumps([{"case": "END", "ok": False, "at": "", "text": "Lens restarted during the test — look at the broker's order book "
                                    "for orders tagged LT… and positions it may hold"}]),))
    except Exception:                         # noqa: BLE001
        pass
    yield


app = FastAPI(title="Hyperplane LENS", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
from . import access as _rbac                                    # the access manager (2026-12-24): permissions per page, roles, direct grants
# answers compressed (owner 2026-11-25: the builder's data list carries ~225 scripts' trading days — 3.4 MB, ~10× smaller zipped)
app.add_middleware(GZipMiddleware, minimum_size=4096)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _load_scripts():
    with pool.connection() as c:
        fy.load_scripts(c)


@app.middleware("http")
async def scripts_mw(request: Request, call_next):
    """every request sees the current script list (read from the database at most every 30 seconds)"""
    if time.monotonic() - fy._SCRIPTS_AT[0] > 30:
        try:
            await run_in_threadpool(_load_scripts)
        except Exception:                                        # noqa: BLE001 — the list stays as it was
            pass
    return await call_next(request)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        origin = request.headers.get("origin")
        if request.headers.get("x-lens") != "1" or (origin and re.sub(r"^https?://", "", origin) != host):
            return JSONResponse({"detail": "This request is not allowed"}, status_code=403)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ── limits (per address / per email), as in Hyperplane ──
_hits = defaultdict(deque)


def _rate(bucket, key, limit, window):
    q, now = _hits[(bucket, key)], time.time()
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts — please wait a few minutes and try again")
    q.append(now)


def _ip(request: Request):
    return request.client.host if request.client else "?"


def device_of(ua):
    ua = ua or ""
    os_ = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("Mac OS", "Mac"),
                                ("Linux", "Linux")) if k in ua), "Unknown")
    br = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if k in ua), "")
    return f"{br} on {os_}" if br else os_


def _signer():
    return URLSafeTimedSerializer(SECRET, salt="lens-session")


def _log(c, request, user, email, ok, reason):
    c.execute("INSERT INTO lens_logins (user_id, email, ok, reason, ip, device) VALUES (%s, %s, %s, %s, %s, %s)",
              (user["id"] if user else None, (email or "")[:254], ok, reason, _ip(request), device_of(request.headers.get("user-agent"))))


# ── who is asking (2026-12-15, owner: "only a login page, no sign-up … the people in lens/.env … multi-tenant"): a session row per device
# (lens_sessions: only the sha256 of its random id is stored; the cookie carries the id, signed), valid while it has not ended or expired,
# its account version is the person's (a new password / being taken out of lens/.env raises it) and the person is in lens/.env now ──
def _sid_hash(sid):
    import hashlib
    return hashlib.sha256(sid.encode()).hexdigest()


def _people_sync():
    """lens_users follows lens/.env (users.py) — at start and whenever the file changed"""
    _users.load()
    if not _users._CACHE.get("synced"):
        with pool.connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(727102)")
            got = _users.sync(c)
        _users._CACHE["synced"] = True
        print(f"lens/.env people: {got['active']} active, {got['off']} switched off", flush=True)


def _sid(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        data = _signer().loads(token, max_age=REMEMBER_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
    sid = data.get("s") if isinstance(data, dict) else None
    return sid if isinstance(sid, str) and 30 <= len(sid) <= 100 else None


def current(request: Request):
    sid = _sid(request)
    if not sid:
        raise HTTPException(401, "Please sign in")
    _people_sync()
    h = _sid_hash(sid)
    with pool.connection() as c:
        u = c.execute("SELECT u.id, u.email, u.name, u.phone, u.role, u.status, u.session_ver, u.created_at, u.live_on, "
                      "s.last_seen < now() - interval '1 minute' AS stale FROM lens_sessions s JOIN lens_users u ON u.id = s.user_id "
                      "WHERE s.sid_hash = %s AND s.ended_at IS NULL AND s.expires_at > now() AND s.ver = u.session_ver", (h,)).fetchone()
        if u and u["stale"]:
            c.execute("UPDATE lens_sessions SET last_seen = now(), ip = %s WHERE sid_hash = %s", (_ip(request), h))
        perms = _rbac.effective(c, u["id"]) if u else set()
    p = _users.get(u["email"]) if u else None
    if not u or u["status"] != "approved" or not p:
        raise HTTPException(401, "Please sign in")
    # the access manager (2026-12-24): every signed-in request needs its page's permission (access.PATH_PERMS); Live follows "Open Live"
    u["role"], u["perms"], u["live_on"], u["sid_hash"] = p["role"], perms, "live:view" in perms, h
    u["queue"] = request.query_params.get("queue") == "1"          # a search asked for while another runs: "Add to queue" was chosen (jobqueue.gate)
    need = _rbac.need_for(request.url.path)
    if need and need not in perms:
        raise HTTPException(403, "Your access does not include this page — ask your Lens administrator")
    return u


def hp_admin(request: Request):
    """Hyperplane's admin server (Admin → Lens admin): the shared key, sent only over the private docker network. Returns the name of
    the Hyperplane admin who asked (for the record). It manages the shared market data — never a person's quants, and it cannot sign in."""
    key = request.headers.get("x-lens-admin-key") or ""
    if len(ADMIN_KEY) < 32 or not hmac.compare_digest(key.encode(), ADMIN_KEY.encode()):
        raise HTTPException(403, "Not allowed")
    return (request.headers.get("x-hp-admin") or "Hyperplane admin")[:120]


app.include_router(_rbac.build(hp_admin))                         # Hyperplane ⚙ Admin → Lens admin → Access manager (/internal/admin/acc/*)


# ── sign-in: password, then the authenticator's 6-digit code; no sign-up (the people are in lens/.env) ──
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,}$", re.I)
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,59}$")
PHONE_RE = re.compile(r"^\+\d{1,4} \d{6,13}$")
BAD_SIGNIN = "The email, password or code is not correct."
TOTP_BROKEN = "Your authenticator has to be set up again — ask your Lens administrator for a new key."


def _totp(c, uid, p):
    try:
        return _users.totp_of(c, uid, p)
    except _users.TotpUnreadable:
        raise HTTPException(403, TOTP_BROKEN)


class LoginIn(Model):
    email: str = Field("", max_length=254)
    password: str = Field("", max_length=200)
    remember: bool = False


class CodeIn(Model):
    ticket: str = Field(max_length=600)
    code: str = Field(pattern=r"^\d{6}$")
    remember: bool = False


def _field(field, message):
    return HTTPException(422, {"field": field, "message": message})


def _ticket():
    return URLSafeTimedSerializer(SECRET, salt="lens-2fa")


def _set_session(request, response, uid, ver, remember=False):
    """a new session row for this device + its cookie (7 days; 30 with "Remember this device")"""
    import secrets as _sec
    sid = _sec.token_urlsafe(32)
    life = REMEMBER_SECONDS if remember else SESSION_SECONDS
    with pool.connection() as c:
        c.execute("INSERT INTO lens_sessions (sid_hash, user_id, expires_at, remember, device, ip, ver) "
                  "VALUES (%s, %s, now() + make_interval(secs => %s), %s, %s, %s, %s)",
                  (_sid_hash(sid), uid, life, remember, device_of(request.headers.get("user-agent")), _ip(request), ver))
        c.execute("DELETE FROM lens_sessions WHERE user_id = %s AND (expires_at < now() - interval '30 days' OR ended_at < now() - interval '30 days')", (uid,))
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, _signer().dumps({"s": sid}), max_age=life, httponly=True, samesite="strict", secure=secure, path="/")


@app.get("/api/public-config")
def public_config():
    return {"signup": False}


def _bad(c, request, u, email, why):
    if u:
        c.execute("UPDATE lens_users SET failed_logins = failed_logins + 1, locked_until = CASE WHEN failed_logins + 1 >= %s "
                  "THEN now() + make_interval(mins => %s) END WHERE id = %s", (LOCK_AFTER, LOCK_MINUTES, u["id"]))
    _log(c, request, u, email, False, why)


@app.post("/api/login")
def login(body: LoginIn, request: Request, response: Response):
    email = body.email.lower()
    _rate("login", _ip(request), 10, 900)
    _rate("login-email", email, 10, 900)
    _people_sync()
    p = _users.get(email)
    fail, out = None, None                        # raised after the block, so the attempt and the lock-out counter are saved
    with pool.connection() as c:
        u = c.execute("SELECT id, email, name, role, status, session_ver, locked_until > now() AS locked FROM lens_users WHERE email = %s",
                      (email,)).fetchone() if p else None
        good = verify_password(body.password, p["hash"] if p else DUMMY_HASH)    # (an unknown email takes as long as a wrong password)
        if u and u["locked"]:
            _log(c, request, u, email, False, "locked")
            fail = HTTPException(401, f"Too many wrong tries. Please wait {LOCK_MINUTES} minutes and try again.")
        elif not p or not u or not good or u["status"] != "approved":
            _bad(c, request, u, email, "wrong password" if u else "not in lens/.env")
            fail = HTTPException(401, BAD_SIGNIN)
        elif _totp(c, u["id"], p):
            _log(c, request, u, email, False, "password right — authenticator code asked")
            out = {"code": True, "ticket": _ticket().dumps({"u": u["id"], "v": u["session_ver"]})}
        else:                                     # (only LENS_ALLOW_NO_TOTP=1 accounts — the laptop's test accounts)
            c.execute("UPDATE lens_users SET failed_logins = 0, locked_until = NULL, last_login_at = now(), login_count = login_count + 1 "
                      "WHERE id = %s", (u["id"],))
            _log(c, request, u, email, True, "signed in (no authenticator — test account)")
    if fail:
        raise fail
    if out:
        return out
    _set_session(request, response, u["id"], u["session_ver"], body.remember)
    return {"ok": True, "name": u["name"]}


@app.post("/api/login/code")
def login_code(body: CodeIn, request: Request, response: Response):
    _rate("code", _ip(request), 20, 900)
    try:
        t = _ticket().loads(body.ticket, max_age=TICKET_SECONDS)
    except (BadSignature, SignatureExpired):
        raise HTTPException(401, "The sign-in took too long — please enter your password again.")
    if not isinstance(t, dict) or not isinstance(t.get("u"), int):
        raise HTTPException(401, "Please enter your password again.")
    _rate("code-user", str(t["u"]), 8, 900)
    fail = None
    with pool.connection() as c:
        u = c.execute("SELECT id, email, name, status, session_ver, totp_last, locked_until > now() AS locked FROM lens_users WHERE id = %s "
                      "FOR UPDATE", (t["u"],)).fetchone()
        p = _users.get(u["email"]) if u else None
        key = _totp(c, u["id"], p) if p else ""
        if not u or not p or not key or u["status"] != "approved" or u["session_ver"] != t.get("v"):
            fail = HTTPException(401, "Please enter your password again.")
        elif u["locked"]:
            _log(c, request, u, u["email"], False, "locked")
            fail = HTTPException(401, f"Too many wrong tries. Please wait {LOCK_MINUTES} minutes and try again.")
        else:
            step = _users.totp_step(key, body.code, u["totp_last"])
            if not step:
                _bad(c, request, u, u["email"], "wrong or used authenticator code")
                fail = HTTPException(401, "The code is not correct — enter the newest 6-digit code from your authenticator app.")
            else:
                c.execute("UPDATE lens_users SET totp_last = %s, failed_logins = 0, locked_until = NULL, last_login_at = now(), "
                          "login_count = login_count + 1 WHERE id = %s", (step, u["id"]))
                _log(c, request, u, u["email"], True, "signed in")
    if fail:
        raise fail
    _set_session(request, response, u["id"], u["session_ver"], body.remember)
    return {"ok": True, "name": u["name"]}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    sid = _sid(request)
    if sid:
        with pool.connection() as c:
            c.execute("UPDATE lens_sessions SET ended_at = now(), ended_why = 'signed out' WHERE sid_hash = %s AND ended_at IS NULL", (_sid_hash(sid),))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/api/me")
def me(u=Depends(current)):
    with pool.connection() as c:
        apps = _rbac.apps_of(c, u["perms"])
    return {"id": u["id"], "name": u["name"], "email": u["email"], "phone": u["phone"], "since": u["created_at"], "live_on": bool(u.get("live_on")),
            "role": u["role"], "perms": sorted(u["perms"]), "apps": apps}


@app.get("/api/account/sessions")
def account_sessions(u=Depends(current)):
    """this person's signed-in devices (own rows only)"""
    with udb(u) as c:
        rows = c.execute("SELECT sid_hash, created_at, last_seen, expires_at, remember, device, ip FROM lens_sessions WHERE user_id = %s "
                         "AND ended_at IS NULL AND expires_at > now() ORDER BY last_seen DESC", (u["id"],)).fetchall()
    return [{"id": r["sid_hash"][:16], "created_at": r["created_at"], "last_seen": r["last_seen"], "expires_at": r["expires_at"],
             "remember": r["remember"], "device": r["device"], "ip": r["ip"], "current": r["sid_hash"] == u["sid_hash"]} for r in rows]


class SessionsEndIn(Model):
    id: str | None = Field(None, pattern=r"^[0-9a-f]{16}$")
    others: bool = False


@app.post("/api/account/sessions/end")
def account_sessions_end(body: SessionsEndIn, u=Depends(current)):
    """sign out one device (id) or every device but this one (others)"""
    if not body.id and not body.others:
        raise HTTPException(422, "Choose a device")
    with udb(u) as c:
        if body.others:
            n = c.execute("UPDATE lens_sessions SET ended_at = now(), ended_why = 'signed out from another device' WHERE user_id = %s "
                          "AND ended_at IS NULL AND sid_hash <> %s", (u["id"], u["sid_hash"])).rowcount
        else:
            n = c.execute("UPDATE lens_sessions SET ended_at = now(), ended_why = 'signed out from another device' WHERE user_id = %s "
                          "AND ended_at IS NULL AND left(sid_hash, 16) = %s", (u["id"], body.id)).rowcount
    return {"ended": n}


# ── change the authenticator (owner 2026-12-25): the password again → a new key (nothing changes yet) → the first code from it → it is the
# key, every other device is signed out. The old code is not asked: the usual reason is that the old phone or its entry is gone ──
TOTP_NEW_SECONDS = 600


class TotpStartIn(Model):
    password: str = Field(max_length=200)


class TotpSetIn(Model):
    ticket: str = Field(max_length=800)
    code: str = Field(pattern=r"^\d{6}$")


def _totp_ticket():
    return URLSafeTimedSerializer(SECRET, salt="lens-totp-new")


@app.post("/api/account/totp/start")
def account_totp_start(body: TotpStartIn, request: Request, response: Response, u=Depends(current)):
    _rate("totp-start", str(u["id"]), 5, 900)
    p, fail = _users.get(u["email"]), None
    with pool.connection() as c:
        r = c.execute("SELECT id, email, locked_until > now() AS locked FROM lens_users WHERE id = %s", (u["id"],)).fetchone()
        if r["locked"]:
            fail = HTTPException(403, f"Too many wrong tries. Please wait {LOCK_MINUTES} minutes and try again.")
        elif not p or not verify_password(body.password, p["hash"]):
            _bad(c, request, r, u["email"], "wrong password — change authenticator")
            fail = HTTPException(403, "The password is not correct.")
    if fail:                                      # (raised after the block, so the wrong try is counted)
        raise fail
    key = _users.new_key()
    response.headers["cache-control"] = "no-store"
    return {"key": key, "seconds": TOTP_NEW_SECONDS,
            "uri": f"otpauth://totp/{urllib.parse.quote('Lens:' + u['email'])}?secret={key}&issuer=Lens&digits=6&period=30",
            "ticket": _totp_ticket().dumps({"u": u["id"], "s": u["sid_hash"], "k": key})}


@app.post("/api/account/totp")
def account_totp_set(body: TotpSetIn, request: Request, u=Depends(current)):
    _rate("totp-set", str(u["id"]), 10, 900)
    try:
        t = _totp_ticket().loads(body.ticket, max_age=TOTP_NEW_SECONDS)
    except (BadSignature, SignatureExpired):
        raise HTTPException(422, "That took too long — please start again.")
    if t.get("u") != u["id"] or t.get("s") != u["sid_hash"]:
        raise HTTPException(422, "Please start again on this device.")
    step = _users.totp_step(t["k"], body.code, 0)
    if not step:
        raise HTTPException(422, "The code is not correct — enter the newest 6-digit code of the new Lens entry.")
    p = _users.get(u["email"])
    with pool.connection() as c:
        c.execute("SELECT 1 FROM lens_users WHERE id = %s FOR UPDATE", (u["id"],))
        _users.set_totp(c, u["id"], p, t["k"])
        c.execute("UPDATE lens_users SET totp_last = %s WHERE id = %s", (step, u["id"]))        # (this code cannot sign in as well)
        n = c.execute("UPDATE lens_sessions SET ended_at = now(), ended_why = 'authenticator changed' WHERE user_id = %s "
                      "AND ended_at IS NULL AND sid_hash <> %s", (u["id"], u["sid_hash"])).rowcount
        _log(c, request, u, u["email"], True, "authenticator changed")
    return {"ok": True, "ended": n}


# ── Lens Live (2026-12-10): the lens-live service's health and snapshot (inside the network only) — the admin sees the feeds, a person with
# Live access (lens_users.live_on, set by the admin) sees the market values side by side ──
LIVE_URL = os.environ.get("LENS_LIVE_URL", "http://lens-live:8010")
DELTA_LIVE_URL = os.environ.get("LENS_DELTA_LIVE_URL", "http://lens-delta:8010")      # Delta Exchange's quants run in a service of their own (2027-01-01)
ORDER_BROKERS = ("shoonya", "flattrade", "delta")


def _today(idx=None):
    """the trading day now of a script's market (Delta Exchange's day changes at 17:30)"""
    return _session.day_of(_session.of(idx) if idx else _session.NSE, datetime.now(fy.IST))


def _live(path, delta=False):
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen((DELTA_LIVE_URL if delta else LIVE_URL) + path, timeout=6) as f:
            return json.loads(f.read())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise HTTPException(503, "Lens Live is not running")


class PrimaryIn(Model):
    primary: str = Field(pattern="^(fyers|dhan|upstox)$")


@app.post("/internal/admin/live/primary")
def admin_live_primary(body: PrimaryIn, _=Depends(hp_admin)):
    """which vendor's prices Lens Live uses (the others are the backups, per instrument after 3 s of silence) — lens-live reads it each minute"""
    with pool.connection() as c:
        try:
            _vendors.set_main(c, body.primary)
        except ValueError as e:
            raise HTTPException(422, str(e))
    return {"primary": body.primary}


class LiveLimitsIn(Model):
    max_lots: int = Field(ge=1, le=1_000_000)


@app.get("/internal/admin/live/limits")
def admin_live_limits(_=Depends(hp_admin)):
    """owner 2026-12-22: the most lots one live quant may hold — 1,000 by default; the largest live quant now, to see how close it is"""
    with pool.connection() as c:
        r = c.execute("SELECT live_max_lots, updated_by, updated_at FROM lens_limits WHERE id = 1").fetchone() or {}
        top = c.execute("SELECT id, name, lot_mult FROM live_deployments WHERE status IN ('running', 'paused') ORDER BY lot_mult DESC LIMIT 1").fetchone()
    return {"max_lots": int(r.get("live_max_lots") or 1000), "updated_by": r.get("updated_by"), "updated_at": r.get("updated_at"), "largest": top}


@app.post("/internal/admin/live/limits")
def admin_live_limits_set(body: LiveLimitsIn, who=Depends(hp_admin)):
    with pool.connection() as c:
        c.execute("UPDATE lens_limits SET live_max_lots = %s, updated_by = %s, updated_at = now() WHERE id = 1", (body.max_lots, who))
    return {"max_lots": body.max_lots}


@app.get("/internal/admin/live/health")
def admin_live_health(_=Depends(hp_admin)):
    out = _live("/health")
    with pool.connection() as c:
        r = c.execute("SELECT live_primary FROM lens_limits WHERE id = 1").fetchone()
        out["primary_set"] = r["live_primary"] if r else "fyers"
        out["vendors"] = _vendors.view(c)
        out["days"] = c.execute("SELECT day, vendor, ticks, trades, delay_p50, delay_p99, seen, silent_max, reconnects, connected_s, subscribed "
                                "FROM live_feed_stats WHERE day > current_date - 30 ORDER BY day DESC, vendor").fetchall()
    return out


@app.get("/internal/admin/live/minutes")
def admin_live_minutes(day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), _=Depends(hp_admin)):
    """the feeds' reliability: one day minute by minute + the last 30 days (live/feedlog.py)"""
    from .live import feedlog
    with pool.connection() as c:
        return feedlog.load(c, day)


def _live_user(u):
    if not u.get("live_on"):
        raise HTTPException(403, "Lens Live is not switched on for your account")
    return u


@app.get("/api/live/snapshot")
def live_snapshot(kind: str | None = Query(None, pattern="^(INDEX|FUT|OPT|MCX|MOPT|STOCK|SFUT|SOPT)$"), q: str | None = Query(None, max_length=40), u=Depends(current)):
    _live_user(u)
    import urllib.parse
    qs = urllib.parse.urlencode({k: v for k, v in (("kind", kind), ("q", q)) if v})
    return _live(f"/snapshot?{qs}")


@app.get("/api/live/health")
def live_health(u=Depends(current)):
    _live_user(u)
    h = _live("/health")
    return {"ready": h.get("ready"), "instruments": h.get("instruments"), "kinds": h.get("kinds"), "primary": h.get("primary"),
            "feeds": {v: {**{k: s.get(k) for k in ("status", "since", "delay_p50", "delay_p99", "seen", "silent", "ticks", "subscribed", "resting")},
                          "error": str(s.get("error") or "")[:160]}   # (why it is off: market closed, not signed in … — the header light)
                      for v, s in (h.get("feeds") or {}).items()}}


# ── Lens Live deployments (Phase 4, 2026-12-11): one quant on Paper (or, later, one broker account), its own job in lens-live; own rows only ──
MAX_DEPLOY = 20
DEP_COLS = ("id, quant_id, name, mode, account_id, lot_mult, settings, status, note, live_pf_id, hold_day, hold_minute, state, created_at, started_at, stopped_at, "
            "updated_at, ready_at, version, pf_removed")


def _phase(r, idx):
    """what a deployment is doing now, in words (owner 2026-12-12: "Starting · Running · Paused · Stopped · market not started"): the status
    plus whether the live service has prepared it, the market's hours today, and whether prices come"""
    from .live import hours
    st, state = r["status"], r.get("state") or {}
    ses = _session.of(idx) if idx else _session.NSE
    mkt = _session.MKT[ses["kind"]]
    now = datetime.now(fy.IST)
    if st == "paused":
        return "paused", "Paused — no new trades; an open trade is still managed"
    if st == "stopping":
        return "stopping", "Stopping — squaring off what it holds"
    if st == "stopped":
        return "stopped", "Stopped"
    if st == "error":
        return "error", "Needs a look"
    if not r.get("ready_at"):
        return "starting", "Starting — loading its history and today's prices"
    if mkt == "DELTA":                                            # (open around the clock, every day)
        fresh = state.get("day") == _session.day_of(ses, now).isoformat()
        return ("noprice", "Waiting for live prices") if fresh and (state.get("stale") or state.get("closed")) else ("running", "Running")
    if now.weekday() >= 5:
        return "waiting", f"Market closed for the weekend — starts Monday {ses['open']}"
    m = now.hour * 60 + now.minute
    if m < ses["open_min"]:
        return "waiting", f"Waiting for the market — {mkt} opens at {ses['open']}"
    if not hours.in_session(mkt):
        return "closed", f"Market closed for today — starts again tomorrow {ses['open']}"
    if state.get("day") == now.date().isoformat() and state.get("closed"):
        return "holiday", f"No {mkt} prices today — the market looks closed (holiday / evening-only session)"
    if state.get("day") == now.date().isoformat() and state.get("stale"):
        return "noprice", "Waiting for live prices"
    return "running", "Running"


LOTS_HARD = 1_000_000                                            # a typing guard only — the real limit is the admin's live_max_lots


def live_max_lots(c):
    """the most lots (× the quant's own lots) one live quant may hold — the admin's setting (Hyperplane ⚙ Admin → Lens → Live), 1,000 by default"""
    try:
        r = c.execute("SELECT live_max_lots FROM lens_limits WHERE id = 1").fetchone()
        return int(r["live_max_lots"]) if r and r.get("live_max_lots") else 1000
    except Exception:                                            # noqa: BLE001 — before the column exists
        return 1000


def _lots_ok(c, n):
    mx = live_max_lots(c)
    if int(n or 1) > mx:
        raise HTTPException(422, f"At most {mx:,} lots for one live quant — the admin's limit (Hyperplane admin → Lens → Live). Lower the lots, or ask the admin to raise it.")


class DeployIn(Model):
    quant_id: int
    name: str | None = Field(None, max_length=80)               # 2026-12-12: one quant, many live copies — each its own name
    mode: str = Field("paper", pattern="^(paper|live)$")
    account_id: int | None = None
    lot_mult: int = Field(1, ge=1, le=LOTS_HARD)                # the admin's "most lots per live quant" is checked on top (live_max_lots, 1,000)
    settings: dict = Field(default_factory=dict)


class DeployAct(Model):
    action: str = Field(..., pattern="^(pause|resume|stop|start|delete)$")
    by: str = Field("", pattern="^(|square off all)$")          # the page's "Square off all" (said so in the log)


class LegSquareIn(Model):
    tno: int = Field(..., ge=0, le=100000)
    k: int = Field(..., ge=0, le=100)


def _dep_out(r, full=False):
    st = r.get("state") or {}
    today = _today(r.get("idx") or (r.get("strategy") or {}).get("index")).isoformat()
    on_day = st.get("day") == today
    out = {k: r[k] for k in ("id", "quant_id", "name", "mode", "account_id", "lot_mult", "status", "created_at", "started_at", "stopped_at")}
    out["live_pf_id"] = r.get("live_pf_id")                        # a live portfolio's deployment (2026-12-20): the Deployments tab leaves it out
    out["pf_removed"] = r.get("pf_removed")                        # taken out of its live portfolio (2026-12-27)
    out["version"] = r.get("version") or 1                         # the live quant's version (2026-12-21)
    out["phase"], out["phase_text"] = _phase(r, r.get("idx") or (r.get("strategy") or {}).get("index"))
    from .inbox import notify_on as _notify_on
    out["notify"] = _notify_on({"mode": r["mode"], "settings": r.get("settings") or {}})     # the Inbox switch (2026-12-15)
    out.update(day=st.get("day"), at=st.get("at"), time=st.get("time"), error=st.get("error"), today=on_day,
               pnl=st.get("pnl") if on_day else None, realized=st.get("realized") if on_day else None, mtm=st.get("mtm") if on_day else None,
               open=st.get("open") if on_day else 0, count=st.get("count") if on_day else 0, not_placed=st.get("not_placed") or 0 if on_day else 0,
               held=bool(r.get("hold_day") and str(r["hold_day"]) == today) or r["status"] == "paused")
    if full:
        out.update(alerts=st.get("alerts") or [] if on_day else [])
        # owner 2026-12-14: "show all the indicators even when the market is closed, with –" — every output of every indicator (from the
        # catalogue), the values of the latest step (today only)
        from .engine.indicators import CATALOGUE as _CAT
        outs = {}
        for x in (r.get("strategy") or {}).get("indicators") or []:
            t = x.get("type")
            outs[x.get("id")] = list(_CAT[t][1]) if t in _CAT else ["value"]
        out.update(ind_outs=outs, ind=st.get("ind") or {} if on_day else {})
        out.update(settings=r["settings"], strategy=r.get("strategy"), checklist=st.get("checklist") or [], trades=st.get("trades") or [],
                   stored_to=st.get("stored_to"), minute=st.get("minute"), prices=st.get("prices") if on_day else None,
                   watched=st.get("watched") if on_day else 0, unwatched=st.get("unwatched") or [] if on_day else [],
                   day_stop=st.get("day_stop") if on_day else None, stale=bool(st.get("stale")) and on_day)
    return out


@app.get("/api/live/deployments")
def deployments(u=Depends(current)):
    _live_user(u)
    with udb(u) as c:
        rows = c.execute(f"SELECT {', '.join('d.' + x.strip() for x in DEP_COLS.split(','))}, d.strategy->>'index' AS idx, a.broker, a.client_id, a.label AS acc_label, "
                         "CASE WHEN jsonb_typeof(d.held->'legs') = 'array' THEN jsonb_array_length(d.held->'legs') ELSE 0 END AS n_held FROM live_deployments d LEFT JOIN live_accounts a ON a.id = d.account_id WHERE d.user_id = %s "
                         "ORDER BY (d.status IN ('stopped', 'error')), d.id DESC LIMIT 200", (u["id"],)).fetchall()
    from . import session as _ses
    out = []
    for r in rows:                                                # the Live page's slicers (2026-12-11): market, instrument, broker, client, mode
        o = _dep_out(r)
        shadow = bool((r.get("settings") or {}).get("shadow"))
        o.update(idx=r["idx"], market=_ses.market(r["idx"]) if r["idx"] else "NSE",
                 broker=(r["broker"] or "").title() if r["mode"] == "live" else "Paper", client=r["client_id"] if r["mode"] == "live" else "Paper",
                 acc_label=r["acc_label"], shadow=shadow, holds=bool(o["open"] or r["n_held"] or ((r["state"] or {}).get("carry") and not o["today"])), kind="Shadow" if r["mode"] == "live" and shadow else r["mode"].title())
        out.append(o)
    return {"deployments": out, "max": MAX_DEPLOY}


# ── live quants (owner 2026-12-21: "edit the live quant — lots, conditions, anything … Qubit makes a separate quant for each live with its id; stop,
# edit, restart … every change a version, go to any version … a backtest from the live … NRML / MIS, buffers, every deploy setting on it"). Each
# deployment IS the live quant (L<id>): its own strategy copy, lots, mode / account, order settings; edited only while stopped and holding nothing;
# every save → live_versions (the full content + "what changed"), restore = a new version with an old one's content. ──
class LiveEditIn(Model):
    name: str | None = Field(None, min_length=1, max_length=80)
    strategy: dict | None = None
    mode: str | None = Field(None, pattern="^(paper|live)$")
    account_id: int | None = None
    lot_mult: int | None = Field(None, ge=1, le=LOTS_HARD)
    settings: dict | None = None
    note: str = Field("", max_length=200)


class LiveVerIn(Model):
    version: int = Field(..., ge=1)
    note: str = Field("", max_length=200)


class LiveCopyIn(Model):
    name: str | None = Field(None, min_length=1, max_length=80)


class LiveBtIn(Model):
    version: int | None = Field(None, ge=1)


LIVE_EDIT_COLS = f"{DEP_COLS}, strategy, user_id"


def _live_editable(c, did, uid, write=True):
    r = c.execute(f"SELECT {LIVE_EDIT_COLS} FROM live_deployments WHERE id = %s AND user_id = %s" + (" FOR UPDATE" if write else ""), (did, uid)).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    if write and r["status"] not in ("stopped", "error"):
        raise HTTPException(409, "Stop it first — a live quant is edited only while stopped (Stop → Edit → Start again)")
    if write and (r.get("state") or {}).get("carry"):
        raise HTTPException(409, "It still holds a position overnight — close it first, then edit")
    return r


def _pct_t(x):
    return "none" if not x else f"{x.get('value')}{'%' if x.get('unit') == 'pct' else ' ₹' if x.get('unit') == 'rs' else ' pts'}"


def _live_diff(old, new):
    """what changed between two live-quant contents, in short words (the version's note)"""
    out = []
    if old["name"] != new["name"]:
        out.append(f"name → {new['name']}")
    def where(r):
        return "Paper" if r["mode"] == "paper" else ("Shadow" if (r["settings"] or {}).get("shadow") else "Live") + (f" (account {r['account_id']})" if r.get("account_id") else "")
    if where(old) != where(new):
        out.append(f"{where(old)} → {where(new)}")
    if int(old["lot_mult"] or 1) != int(new["lot_mult"] or 1):
        out.append(f"lots × {old['lot_mult']} → {new['lot_mult']}")
    so, sn = old["settings"] or {}, new["settings"] or {}
    for k in sorted(set(so) | set(sn)):
        if k != "shadow" and so.get(k) != sn.get(k):
            out.append(f"{k.replace('_', ' ')} {so.get(k)} → {sn.get(k)}")
    a, b = old["strategy"] or {}, new["strategy"] or {}
    if a != b:
        ia = {x.get("id"): x for x in a.get("indicators") or []}
        ib_ = {x.get("id"): x for x in b.get("indicators") or []}
        for k in ib_:
            if k not in ia:
                out.append(f"indicator added: {ib_[k].get('name') or k}")
            elif ia[k] != ib_[k]:
                pa, pb = ia[k].get("params") or {}, ib_[k].get("params") or {}
                ch = [f"{p} {pa.get(p)} → {pb.get(p)}" for p in sorted(set(pa) | set(pb)) if pa.get(p) != pb.get(p)]
                if ia[k].get("tf") != ib_[k].get("tf"):
                    ch.append(f"interval {ia[k].get('tf')} → {ib_[k].get('tf')} min")
                out.append(f"{ib_[k].get('name') or k}: " + (", ".join(ch) if ch else "changed"))
        out += [f"indicator removed: {ia[k].get('name') or k}" for k in ia if k not in ib_]
        ca, cb = a.get("cases") or [], b.get("cases") or []
        if len(ca) != len(cb):
            out.append(f"cases {len(ca)} → {len(cb)}")
        for n, (x, y) in enumerate(zip(ca, cb), 1):
            for part, word in (("entry", "entry conditions"), ("exit", "exit conditions"), ("adjustments", "adjustments"), ("targets", "transaction targets")):
                if (x.get(part) or None) != (y.get(part) or None):
                    out.append(f"Case {n} {word} changed")
            la, lb = x.get("legs") or [], y.get("legs") or []
            if len(la) != len(lb):
                out.append(f"Case {n} legs {len(la)} → {len(lb)}")
            for m, (l1, l2) in enumerate(zip(la, lb), 1):
                for f_, w_ in (("sl", "stop loss"), ("tp", "take profit")):
                    if l1.get(f_) != l2.get(f_):
                        out.append(f"Case {n} Leg {m} {w_} {_pct_t(l1.get(f_))} → {_pct_t(l2.get(f_))}")
                if l1.get("trail") != l2.get("trail"):
                    out.append(f"Case {n} Leg {m} trailing changed")
                if l1.get("lots") != l2.get("lots"):
                    out.append(f"Case {n} Leg {m} lots {l1.get('lots')} → {l2.get('lots')}")
                rest = [f_ for f_ in set(l1) | set(l2) if f_ not in ("sl", "tp", "trail", "lots") and l1.get(f_) != l2.get(f_)]
                if rest:
                    out.append(f"Case {n} Leg {m} " + ", ".join(sorted(f_.replace("_", " ") for f_ in rest)) + " changed")
        oa, ob = a.get("options") or {}, b.get("options") or {}
        ch = [k for k in sorted(set(oa) | set(ob)) if oa.get(k) != ob.get(k)]
        if ch:
            out.append("trading options: " + ", ".join(f"{k.replace('_', ' ')} {oa.get(k)} → {ob.get(k)}" for k in ch if not isinstance(ob.get(k), (dict, list))
                                                       ) or "trading options changed")
        if a.get("index") != b.get("index"):
            out.append(f"instrument {a.get('index')} → {b.get('index')}")
        if not out:
            out.append("strategy changed")
    return out


def _live_check(c, u, new):
    """a live quant's content as it would be deployed: the strategy valid for live, the settings in range, the account the person's"""
    from .live import paper as _paper
    _lots_ok(c, new.get("lot_mult"))
    try:
        s = _strat.normalize(new["strategy"])
    except _strat.Invalid as e:
        raise HTTPException(422, f"The strategy: {e}")
    why = _paper.paper_ready(s)
    if why:
        raise HTTPException(422, why)
    try:
        new["settings"] = _paper.clean_settings(new["settings"], bool(s["options"].get("positional")))
    except _paper.Bad as e:
        raise HTTPException(422, str(e))
    if new["mode"] == "live":
        if not new.get("account_id"):
            raise HTTPException(422, "Choose the broker account for Live (or Shadow)")
        if not c.execute("SELECT 1 FROM live_accounts WHERE id = %s AND user_id = %s", (new["account_id"], u["id"])).fetchone():
            raise HTTPException(404, "No such account")
    else:
        new["account_id"] = None
        new["settings"]["shadow"] = False
    return new


def _live_save(c, u, r, new, kind, note="", src=None):
    """→ (version, changes): the deployment row = new; its version + 1 with the full content and what changed"""
    ch = _live_diff(r, new)
    if not ch and kind == "edit":
        raise HTTPException(409, "Nothing changed")
    v = int(r.get("version") or 1) + 1
    words = "; ".join(ch)[:900]
    c.execute("UPDATE live_deployments SET name = %s, strategy = %s, mode = %s, account_id = %s, lot_mult = %s, settings = %s, version = %s, updated_at = now() "
              "WHERE id = %s", (new["name"], json.dumps(new["strategy"]), new["mode"], new["account_id"], new["lot_mult"], json.dumps(new["settings"]), v, r["id"]))
    c.execute("INSERT INTO live_versions (dep_id, version, kind, note, name, strategy, mode, account_id, lot_mult, settings) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
              (r["id"], v, kind, (note.strip() + (" — " if note.strip() and words else "") + words)[:1000] or "no change", new["name"], json.dumps(new["strategy"]),
               new["mode"], new["account_id"], new["lot_mult"], json.dumps(new["settings"])))
    c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'version', %s::jsonb)",
              (r["id"], datetime.now(fy.IST).date(), json.dumps({"version": v, "kind": kind, "from": src, "note": (note.strip() or words)[:300]})))
    return v, ch


def _content(r):
    return {"name": r["name"], "strategy": r["strategy"], "mode": r["mode"], "account_id": r.get("account_id"), "lot_mult": int(r["lot_mult"] or 1),
            "settings": dict(r.get("settings") or {})}


@app.post("/api/live/deployments/{did}/edit")
def live_edit(did: int, body: LiveEditIn, u=Depends(current)):
    """edit a stopped live quant: any of name, strategy, mode / account, lots, order settings → a new version"""
    _live_user(u)
    _rate("live_edit", str(u["id"]), 200, 3600)
    with udb(u) as c:
        r = _live_editable(c, did, u["id"])
        new = _content(r)
        if body.name is not None:
            new["name"] = body.name
        if body.strategy is not None:
            new["strategy"] = body.strategy
        if body.mode is not None:
            new["mode"] = body.mode
            new["account_id"] = body.account_id
        elif body.account_id is not None:
            new["account_id"] = body.account_id
        if body.lot_mult is not None:
            new["lot_mult"] = body.lot_mult
        if body.settings is not None:
            new["settings"] = {**new["settings"], **body.settings}
        new = _live_check(c, u, new)
        v, ch = _live_save(c, u, r, new, "edit", body.note)
    return {"ok": True, "version": v, "changes": ch}


@app.get("/api/live/deployments/{did}/versions")
def live_versions(did: int, u=Depends(current)):
    _live_user(u)
    with udb(u) as c:
        r = _live_editable(c, did, u["id"], write=False)
        rows = c.execute("SELECT version, at, kind, note, name, mode, account_id, lot_mult, settings FROM live_versions WHERE dep_id = %s ORDER BY version DESC",
                         (did,)).fetchall()
    return {"current": int(r.get("version") or 1), "status": r["status"], "versions": [
        {**{k: x[k] for k in ("version", "at", "kind", "note", "name", "mode", "account_id", "lot_mult")},
         "shadow": bool((x["settings"] or {}).get("shadow")), "product": (x["settings"] or {}).get("product") or "NRML"} for x in rows]}


@app.get("/api/live/deployments/{did}/versions/{v}")
def live_version(did: int, v: int, u=Depends(current)):
    _live_user(u)
    with udb(u) as c:
        _live_editable(c, did, u["id"], write=False)
        x = c.execute("SELECT * FROM live_versions WHERE dep_id = %s AND version = %s", (did, v)).fetchone()
    if not x:
        raise HTTPException(404, "No such version")
    return x


@app.post("/api/live/deployments/{did}/restore")
def live_restore(did: int, body: LiveVerIn, u=Depends(current)):
    """go back to any version: a NEW version with that version's whole content (nothing is lost — the later ones stay listed)"""
    _live_user(u)
    with udb(u) as c:
        r = _live_editable(c, did, u["id"])
        x = c.execute("SELECT * FROM live_versions WHERE dep_id = %s AND version = %s", (did, body.version)).fetchone()
        if not x:
            raise HTTPException(404, "No such version")
        if body.version == int(r.get("version") or 1):
            raise HTTPException(409, f"Version {body.version} is the one it holds now")
        old = _content(x)
        if old["mode"] == "live" and r["mode"] == "live":        # 2026-12-27: its account now stays (a version from before a broker change never brings
            old["account_id"] = r.get("account_id")              # the old broker back)
        new = _live_check(c, u, old)
        v, ch = _live_save(c, u, r, new, "restore", body.note or f"back to version {body.version}", src=body.version)
    return {"ok": True, "version": v, "changes": ch}


@app.post("/api/live/deployments/{did}/copy")
def live_copy(did: int, body: LiveCopyIn, u=Depends(current)):
    """a new live quant with this one's content (stopped, its version 1) — e.g. to run it on another account"""
    _live_user(u)
    with udb(u) as c:
        r = _live_editable(c, did, u["id"], write=False)
        nm = (body.name or f"{r['name']} (copy)")[:80]
        n = c.execute("INSERT INTO live_deployments (user_id, quant_id, name, strategy, mode, account_id, lot_mult, settings, status) "
                      "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'stopped') RETURNING id",
                      (u["id"], r["quant_id"], nm, json.dumps(r["strategy"]), r["mode"], r.get("account_id"), r["lot_mult"], json.dumps(r.get("settings") or {}))).fetchone()["id"]
        c.execute("INSERT INTO live_versions (dep_id, version, kind, note, name, strategy, mode, account_id, lot_mult, settings) VALUES (%s, 1, 'copy', %s, %s, %s, %s, %s, %s, %s)",
                  (n, f"copy of L{did} version {r.get('version') or 1}", nm, json.dumps(r["strategy"]), r["mode"], r.get("account_id"), r["lot_mult"],
                   json.dumps(r.get("settings") or {})))
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'version', %s::jsonb)",
                  (n, datetime.now(fy.IST).date(), json.dumps({"version": 1, "kind": "copy", "note": f"copy of L{did} version {r.get('version') or 1}"})))
    return {"ok": True, "id": n}


@app.post("/api/live/deployments/{did}/backtest")
def live_backtest(did: int, body: LiveBtIn, u=Depends(current)):
    """a backtest of the live quant (its version now, or any version) — a NEW quant from its start date to the latest data; the live quant itself
    never changes"""
    _live_user(u)
    with udb(u) as c:
        r = _live_editable(c, did, u["id"], write=False)
        v = body.version or int(r.get("version") or 1)
        x = c.execute("SELECT strategy FROM live_versions WHERE dep_id = %s AND version = %s", (did, v)).fetchone()
        if not x:
            raise HTTPException(404, "No such version")
    s = dict(x["strategy"])
    s["to"] = "2099-12-31"                                       # (fit_dates keeps it inside the stored data — up to the latest day)
    res = quant_new(QuantIn(name=f"L{did} v{v} · {r['name']}"[:80], strategy=s, run=True, fit_dates=True), u)
    return {**res, "version": v}


class LivePfSet(Model):
    settings: dict
    lot_mult: int | None = Field(None, ge=1, le=LOTS_HARD)
    note: str = Field("", max_length=200)


@app.post("/api/live/portfolios/{lid}/settings")
def live_pf_settings(lid: int, body: LivePfSet, u=Depends(current)):
    """the same order settings (NRML / MIS, buffers …) for every live quant of a live portfolio — each a new version; all must be stopped"""
    _live_user(u)
    with udb(u) as c:
        _lpf(c, lid, u["id"])
        ids = [x["id"] for x in c.execute("SELECT id FROM live_deployments WHERE live_pf_id = %s AND user_id = %s AND pf_removed IS NULL ORDER BY id",
                                          (lid, u["id"])).fetchall()]
        rows = [_live_editable(c, i, u["id"]) for i in ids]
        done = []
        for r in rows:
            new = _content(r)
            new["settings"] = {**new["settings"], **body.settings}
            if body.lot_mult is not None:
                new["lot_mult"] = body.lot_mult
            new = _live_check(c, u, new)
            if not _live_diff(r, new):
                continue
            v, ch = _live_save(c, u, r, new, "edit", body.note)
            done.append({"id": r["id"], "version": v, "changes": ch})
    return {"ok": True, "changed": len(done), "of": len(ids), "items": done}


@app.get("/api/live/deployments/{did}")
def deployment(did: int, u=Depends(current)):
    _live_user(u)
    with udb(u) as c:
        r = c.execute(f"SELECT {DEP_COLS}, strategy FROM live_deployments WHERE id = %s AND user_id = %s", (did, u["id"])).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        ev = c.execute("SELECT id, at, day, kind, detail FROM live_events WHERE dep_id = %s ORDER BY id DESC LIMIT 300", (did,)).fetchall()
        orders = c.execute("SELECT id, at, kind, tag, oid, detail FROM live_orders WHERE dep_id = %s ORDER BY id DESC LIMIT 300", (did,)).fetchall() \
            if r["mode"] == "live" else []
        acc = c.execute("SELECT broker, client_id, label FROM live_accounts WHERE id = %s", (r["account_id"],)).fetchone() if r["account_id"] else None
        try:
            cmds = c.execute("SELECT id, kind, detail, status, result, at, done_at FROM live_commands WHERE dep_id = %s ORDER BY id DESC LIMIT 20",
                             (did,)).fetchall()
        except Exception:                                        # noqa: BLE001 — no commands table yet
            c.rollback()
            cmds = []
        txn = _txn_map(c, did)
    out = _dep_out(r, full=True)
    out["events"], out["orders"], out["account"], out["commands"] = ev, orders, acc, cmds
    out["txn"] = {f"{k[0]}:{k[1]}": v for k, v in txn.items()}
    return out


@app.post("/api/live/deployments")
def deploy(body: DeployIn, u=Depends(current)):
    _live_user(u)
    _rate("deploy", str(u["id"]), 60, 3600)
    with udb(u) as c:
        return {"ok": True, "id": _deploy_one(c, u, body)}


def _same_market(idx, broker):
    """a Delta Exchange quant trades in a Delta Exchange account, every other quant in an Indian broker's"""
    if _session.is_delta(idx) != (broker == "delta"):
        raise HTTPException(422, "This quant trades on Delta Exchange — choose a Delta Exchange account" if _session.is_delta(idx)
                            else "A Delta Exchange account only trades Delta Exchange quants — choose Shoonya or Flattrade")


def _deploy_one(c, u, body, portfolio_id=None, live_pf_id=None, joins=None):
    """one deployment (the Live page's Deploy, and each quant of a portfolio's Move to live) → its id; every check of the Deploy button.
    joins (2026-12-27) = it joins a live portfolio that is "running" / "paused" / "stopped" already and takes that state: like the quants beside
    it, it needs no new sign-in (running ones wait for it; a stopped one is asked when it starts)"""
    from .live import paper as _paper
    if True:
        q = c.execute("SELECT id, name, strategy FROM lens_quants WHERE id = %s AND user_id = %s", (body.quant_id, u["id"])).fetchone()
        if not q:
            raise HTTPException(404, "Quant not found")
        _lots_ok(c, body.lot_mult)
        try:
            s = _strat.normalize(q["strategy"])
        except _strat.Invalid as e:
            raise HTTPException(422, str(e))
        why = _paper.paper_ready(s)
        if why:
            raise HTTPException(422, why)
        if body.mode == "live":
            if body.account_id is None or not c.execute("SELECT 1 FROM live_accounts WHERE id = %s AND user_id = %s",
                                                        (body.account_id, u["id"])).fetchone():
                raise HTTPException(422, "Choose one of your broker accounts")
            acc = c.execute("SELECT broker, status, sealed, public FROM live_accounts WHERE id = %s", (body.account_id,)).fetchone()
            if acc["broker"] not in ORDER_BROKERS:
                raise HTTPException(422, "This account does not place orders")
            _same_market(s["index"], acc["broker"])
            if joins is None and not _acc.signed_today(acc) and not (body.settings or {}).get("shadow"):
                raise HTTPException(422, "This account is not signed in today — Brokers → Connect (the broker's sign-in is needed once each day)")
        try:
            settings = _paper.clean_settings(body.settings, bool(s["options"].get("positional")))
        except _paper.Bad as e:
            raise HTTPException(422, str(e))
        if joins != "stopped" and c.execute("SELECT count(*) AS n FROM live_deployments WHERE user_id = %s AND status IN ('running', 'paused', 'stopping')",
                                            (u["id"],)).fetchone()["n"] >= MAX_DEPLOY:
            raise HTTPException(429, f"{MAX_DEPLOY} deployments at once at most — stop one first")
        # 2026-12-12 (owner: "every live is its own quant — one backtest quant, 100 live copies"): each Deploy is an independent copy of the
        # quant's settings with its own name, account, lots and orders (tags carry the deployment's id)
        n_copies = c.execute("SELECT count(*) AS n FROM live_deployments WHERE quant_id = %s", (q["id"],)).fetchone()["n"]
        name = (body.name or "").strip() or (q["name"] if not n_copies else f"{q['name']} #{n_copies + 1}")
        r = c.execute("INSERT INTO live_deployments (user_id, quant_id, name, strategy, mode, account_id, lot_mult, settings, portfolio_id, live_pf_id) "
                      "VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb, %s, %s) RETURNING id",
                      (u["id"], q["id"], name[:80], json.dumps(q["strategy"]), body.mode, body.account_id if body.mode == "live" else None,
                       body.lot_mult, json.dumps(settings), portfolio_id, live_pf_id)).fetchone()
        if joins == "stopped":
            c.execute("UPDATE live_deployments SET status = 'stopped', stopped_at = now() WHERE id = %s", (r["id"],))
        elif joins == "paused":
            now = datetime.now(fy.IST)
            c.execute("UPDATE live_deployments SET status = 'paused', hold_day = %s, hold_minute = %s WHERE id = %s",
                      (_today(s["index"]), max(-1, _session.at(now.hour * 60 + now.minute, _session.of(s["index"]))), r["id"]))
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'deployed', %s::jsonb)",
                  (r["id"], _today(s["index"]), json.dumps({"mode": body.mode, "lot_mult": body.lot_mult, "portfolio_id": portfolio_id})))
        c.execute("INSERT INTO live_versions (dep_id, version, kind, note, name, strategy, mode, account_id, lot_mult, settings) "
                  "VALUES (%s, 1, 'created', %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",       # the live quant's version 1 (2026-12-21)
                  (r["id"], f"deployed from Q{q['id']}", name[:80], json.dumps(q["strategy"]), body.mode, body.account_id if body.mode == "live" else None,
                   body.lot_mult, json.dumps(settings)))
    return r["id"]


def _ist_day(ts):
    return ts.astimezone(fy.IST).date().isoformat() if ts else None


def _ref_label(idx, ref):
    """the engine's contract → words: BANKNIFTY 29 Dec 66400 CE · BANKNIFTY future 30 Dec"""
    from .live.execute import parse_ref
    r = parse_ref(ref) or []
    try:
        if r and r[0] == "opt":
            k = float(r[2])
            return f"{idx} {datetime.strptime(str(r[1])[:10], '%Y-%m-%d'):%d %b %y} {int(k) if k.is_integer() else k} {r[3]}"
        if r and r[0] == "fut":
            if len(r) > 2 and str(r[2]).startswith("2099"):       # (Delta Exchange's perpetual)
                return f"{idx} perpetual"
            return f"{idx} future {datetime.strptime(str(r[2])[:10], '%Y-%m-%d'):%d %b %y}" if len(r) > 2 else f"{idx} future"
    except (ValueError, IndexError, TypeError):
        pass
    return f"{idx} {ref}"


def _dep_history(c, did, idx, mode):
    """every trade of a deployment, every day (owner 2026-12-12: "enough details about the live trade", like Qubit): per leg the engine's
    signal (entry / exit price and time, the reason) and — Live — each broker order (entry, stop loss, target, exit: its id, status, placed /
    filled / cancelled times, the traded price, product, type, quantity, traded quantity, the broker's or Lens's reason)"""
    from .live.execute import parse_ref  # noqa: F401
    hm = lambda m: _session.hhmm(m, _session.of(idx)) if m is not None else None   # noqa: E731
    trades = {}
    # 2026-12-15 (owner: "keep the errored transaction on the live quant page"): a trade the broker did not take is kept, its legs "not placed"
    # with the broker's words — never open, no P&L. One the deployment waited past (live_failed "void") gave its number to the next trade: it
    # is kept apart under its own key, and an order up to that moment is its own.
    failed, voided = {}, {}

    def leg(day, tno, k, at=None):
        key = (day, int(tno))
        for v_at, vkey in voided.get(key, ()):
            if at is not None and at <= v_at:
                key = vkey
                break
        t = trades.setdefault(key, {"day": day, "no": int(tno), "legs": {}})
        return t["legs"].setdefault(int(k), {"k": int(k), "orders": [], "signal_in": None, "signal_out": None, "by_hand": False})
    for e in c.execute("SELECT day, kind, detail, at FROM live_events WHERE dep_id = %s AND kind IN ('paper_in', 'paper_out', 'paper_fix', 'closed_by_hand', "
                       "'live_failed') ORDER BY id", (did,)).fetchall():
        day, d = e["day"].isoformat(), e["detail"] or {}
        if e["kind"] == "live_failed":
            key = (day, int(d.get("tno") or 0))
            failed.setdefault(key, []).append(d)
            if d.get("void") and key in trades:
                vkey = (day, key[1], f"x{len(voided.get(key, []))}")
                trades[vkey] = {**trades.pop(key), "failed": True, "why": d.get("why")}
                voided.setdefault(key, []).append((e["at"], vkey))
            continue
        if e["kind"] == "closed_by_hand":
            leg(day, d["tno"], d["k"])["by_hand"] = True
            continue
        x = d.get("e") or []
        if len(x) < 5:
            continue
        L = leg(day, x[1], x[2])
        if x[0] == "in":
            L.update(ref=x[4], label=_ref_label(idx, x[4]), action=x[5], qty=x[6])
            L["signal_in"] = {"price": x[7], "time": hm(x[3])}
        else:
            L["signal_out"] = {"price": x[4], "time": hm(x[3]), "reason": x[5] if len(x) > 5 else None}
    if mode == "live":
        oids = {}
        for o in c.execute("SELECT at, kind, tag, oid, detail FROM live_orders WHERE dep_id = %s ORDER BY id", (did,)).fetchall():
            d, parts = o["detail"] or {}, (o["tag"] or "").split(":")
            if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
                continue
            day = _ist_day(o["at"])
            if o["kind"] == "manual_close":
                leg(day, parts[1], parts[2], o["at"])["by_hand"] = True
                continue
            if not o["oid"] or len(parts) < 4:
                continue
            role = parts[3]
            kind = "entry" if role.startswith("in") else "stop" if role.startswith("sl") else "target" if role.startswith("tp") else "exit"
            r = oids.get(o["oid"])
            if r is None:
                r = oids[o["oid"]] = {"id": o["oid"], "role": kind, "side": None, "qty": None, "type": None, "price": None, "trigger": None,
                                      "status": "placed", "filled": 0, "avg": None, "reason": None, "placed_at": None, "done_at": None,
                                      "cancelled_at": None, "moves": 0, "tsym": None, "product": None}
                leg(day, parts[1], parts[2], o["at"])["orders"].append(r)
            if o["kind"] == "placed":
                r.update(side=d.get("side"), qty=d.get("qty"), type=d.get("kind"), price=d.get("price"), trigger=d.get("trigger"), tsym=d.get("tsym"),
                         placed_at=o["at"].isoformat())
            elif o["kind"] == "order":
                r.update(status=d.get("status") or r["status"], filled=d.get("filled") or r["filled"], avg=d.get("avg") or r["avg"],
                         reason=d.get("reason") or r["reason"])
                if d.get("status") in ("complete", "rejected", "cancelled") and not r["done_at"]:
                    r["done_at"] = o["at"].isoformat()
            elif o["kind"] == "cancel":
                r["cancelled_at"] = o["at"].isoformat()
            elif o["kind"] == "modify":
                r.update(moves=r["moves"] + 1, price=d.get("price", r["price"]), trigger=d.get("trigger", r["trigger"]))
    out, units = [], {}
    dec = 8 if _session.is_delta(idx) else 2

    def rs_of(tsym):
        from .inbox import unit
        if tsym not in units:
            units[tsym] = unit(c, idx, tsym)
        return units[tsym]
    for key, t in sorted(trades.items()):
        day, no = t["day"], t["no"]
        why_t = t.get("why") or next((x.get("why") for x in failed.get(key, ()) if not x.get("void")), None)
        miss = bool(t.get("failed")) or any(not x.get("void") for x in failed.get(key, ()))
        legs, pnl, open_ = [], 0.0, False
        for k, L in sorted(t["legs"].items()):
            sign = 1 if (L.get("action") or "buy") == "buy" else -1
            ins = [o for o in L["orders"] if o["role"] == "entry" and o["filled"]]
            outs = [o for o in L["orders"] if o["role"] != "entry" and o["filled"]]
            wavg = lambda os_: (sum(o["filled"] * (o["avg"] or 0) for o in os_) / sum(o["filled"] for o in os_)) if os_ else None
            q_in, q_out = sum(o["filled"] for o in ins), sum(o["filled"] for o in outs)
            L["traded_in"] = {"price": round(wavg(ins), dec), "qty": q_in} if ins else None
            L["traded_out"] = {"price": round(wavg(outs), dec), "qty": q_out} if outs else None
            if mode == "live":
                L["closed"] = bool(ins) and (q_out >= q_in or L["by_hand"])
                L["instrument"] = next((o["tsym"] for o in L["orders"] if o["tsym"]), None) or L.get("label")
                # (the broker's quantity × its rupees a point: 1 on NSE; gold and Delta Exchange count in contracts — inbox.unit, as the day's summary)
                L["pnl"] = round((wavg(outs) - wavg(ins)) * min(q_in, q_out) * sign * rs_of(L["instrument"]), 2) if ins and outs else None
                if miss and not ins and not any(o["role"] == "entry" and o["status"] in ("placed", "open") for o in L["orders"]):
                    rej = [o["reason"] for o in L["orders"] if o["role"] == "entry" and o["reason"]]
                    L.update(failed=True, closed=True, pnl=None, why=rej[-1] if rej else (why_t or "not placed at the broker"))
            else:
                si, so = L["signal_in"], L["signal_out"]
                L["closed"] = so is not None
                L["pnl"] = round((so["price"] - si["price"]) * float(L.get("qty") or 0) * sign, 2) if si and so else None
                L["instrument"] = L.get("label")
            open_ |= not L["closed"]
            pnl += L["pnl"] or 0.0
            legs.append(L)
        times_in = [L["signal_in"]["time"] for L in legs if L.get("signal_in")]
        times_out = [L["signal_out"]["time"] for L in legs if L.get("signal_out")]
        nope = bool(legs) and all(L.get("failed") for L in legs)
        out.append({"day": day, "no": no, "key": ":".join(str(x) for x in key), "legs": legs, "open": open_,
                    "pnl": None if open_ or nope else round(pnl, 2), "entry_time": min(times_in) if times_in else None,
                    "exit_time": max(times_out) if times_out and not open_ and not nope else None,
                    **({"failed": True, "why": why_t} if nope else {}), **({"apart": True} if len(key) > 2 else {})})
    cum, peak, daily = 0.0, 0.0, {}
    for t in out:
        if t["pnl"] is not None:
            cum += t["pnl"]; t["cum"] = round(cum, 2)
            daily[t["day"]] = round(daily.get(t["day"], 0.0) + t["pnl"], 2)
    eq, dd, run_, pk = [], [], 0.0, 0.0
    for d_, v in sorted(daily.items()):
        run_ += v; pk = max(pk, run_)
        eq.append([d_, round(run_, 2)]); dd.append([d_, round(run_ - pk, 2)])
    done = [t for t in out if t["pnl"] is not None]
    txn = _txn_map(c, did)
    vers = [(x["at"].astimezone(fy.IST).strftime("%Y-%m-%d %H:%M:%S"), x["version"]) for x in
            c.execute("SELECT version, at FROM live_versions WHERE dep_id = %s ORDER BY version", (did,)).fetchall()]
    for t in out:
        t["txn"] = None if t.get("apart") else txn.get((t["day"], t["no"]))
        k_ = f"{t['day']} {t.get('entry_time') or '00:00'}"
        t["version"] = next((v_ for a_, v_ in reversed(vers) if a_[:len(k_)] <= k_), vers[0][1] if vers else 1)
    return {"trades": list(reversed(out)), "equity": eq, "drawdown": dd, "daily": [[d_, v] for d_, v in sorted(daily.items())],
            "summary": {"closed": len(done), "pnl": round(cum, 2), "won": sum(1 for t in done if t["pnl"] > 0), "lost": sum(1 for t in done if t["pnl"] < 0),
                        "max_dd": round(min([x[1] for x in dd] or [0.0]), 2)}}


def _txn_map(c, did):
    """(day, trade no.) → the deployment's transaction number 1, 2, 3 … in the order they were entered (owner 2026-12-14: "a proper transaction
    number" — the engine numbers trades per day; a trade held overnight (no. 0) keeps the number of the trade it came from)"""
    keys = []
    for e in c.execute("SELECT day, detail FROM live_events WHERE dep_id = %s AND kind = 'paper_in' ORDER BY day, id", (did,)).fetchall():
        x = (e["detail"] or {}).get("e") or []
        if len(x) > 2:
            k = (e["day"].isoformat(), int(x[1]))
            if k not in keys:
                keys.append(k)
    out, n, last_open = {}, 0, None
    for k in sorted(keys, key=lambda k: (k[0], k[1])):
        if k[1] == 0 and last_open is not None:
            out[k] = last_open
            continue
        n += 1
        out[k] = n
        last_open = n
    return out


_ROLE = {"in": "entry", "sl": "stop loss", "tp": "target", "out": "exit", "fix": "buy / sell back"}


def _px(v):
    try:
        return f"₹{float(v):,.2f}"
    except (TypeError, ValueError):
        return "–"


def _log_rows(c, did, idx, mode):
    """the deployment's whole story in plain words, oldest first (owner 2026-12-14: "the log must be very human readable … proper transaction
    number … search by the date"): the engine's decisions, the stop watcher, your actions and — Live — every order and the broker's answers"""
    hm = lambda m: _session.hhmm(m, _session.of(idx)) if m is not None else ""   # noqa: E731
    txn = _txn_map(c, did)
    rows = []

    def _px(v):
        try:
            return _inbox.price(float(v), idx)                     # (dollars on Delta Exchange)
        except (TypeError, ValueError):
            return "–"

    def add(at, day, cat, text, tno=None, k=None):
        t = txn.get((day, int(tno))) if tno is not None else None
        rows.append({"at": at.isoformat(), "day": day, "cat": cat, "txn": t, "tno": None if tno is None else int(tno),
                     "leg": None if k is None else int(k) + 1, "text": text})
    paper = mode == "paper"
    for e in c.execute("SELECT at, day, kind, detail FROM live_events WHERE dep_id = %s ORDER BY id", (did,)).fetchall():
        day, d, kd = e["day"].isoformat(), e["detail"] or {}, e["kind"]
        x = d.get("e") or []
        if kd == "paper_in" and len(x) >= 8:
            add(e["at"], day, "trade", f"{'Entered' if paper else 'Entry decided'} at the {hm(x[3])} signal — {str(x[5]).upper()} {_inbox.qty_txt(x[6], idx)} × "
                f"{_ref_label(idx, x[4])} at {_px(x[7])}" + ("" if paper else " (the order goes to the broker next)"), x[1], x[2])
        elif kd == "paper_out" and len(x) >= 5:
            why = x[5] if len(x) > 5 else "exit"
            add(e["at"], day, "trade", f"{'Closed' if paper else 'Exit decided'} at {_px(x[4])} — {why}" + (" (on the live tick)" if d.get("tick") and d.get("by") != "you" else ""),
                x[1], x[2])
        elif kd == "paper_fix" and len(x) >= 5:
            add(e["at"], day, "trade", f"Fill price set to {_px(x[7] if x[0] == 'in' else x[4])} — the minute's open (an order made by the clock fills there)",
                x[1], x[2])
        elif kd == "tick":
            if int(d.get("kind") or 0) == 1:
                add(e["at"], day, "trade", f"Trailing stop moved to {_px(d.get('sl'))}", d.get("tno"), d.get("k"))
        elif kd == "command":
            what = "Square off this leg" if d.get("kind") == "square_leg" else d.get("kind")
            add(e["at"], day, "control", f"You asked: {what} — {'done' if d.get('ok') else 'NOT done'}: {d.get('result') or ''}", d.get("tno"), d.get("k"))
        elif kd == "closed_by_hand":
            add(e["at"], day, "alert", "Closed at the broker by hand — Lens cancelled its stop / target and sends no exit", d.get("tno"), d.get("k"))
        elif kd == "exit_stopped":
            add(e["at"], day, "alert", f"Lens stopped trying to exit — {d.get('why') or ''}" + (f" ({d.get('left')} still held)" if d.get("left") else ""),
                d.get("tno"), d.get("k"))
        elif kd == "live_failed":
            add(e["at"], day, "alert", "A live entry failed — the trade was not taken; no new trades today", d.get("tno"))
        elif kd == "version":                                     # a live quant's new version (2026-12-21)
            add(e["at"], day, "control", {"edit": f"Version {d.get('version')} saved", "restore": f"Version {d.get('version')} saved — back to version {d.get('from')}",
                                          "copy": "Made as a copy"}.get(d.get("kind"), f"Version {d.get('version')}")
                + (f" — {d.get('note')}" if d.get("note") else ""))
        elif kd in ("deployed", "pause", "resume", "stop", "start"):
            lm = int(d.get("lot_mult") or 1)
            add(e["at"], day, "control", {"deployed": "Deployed" + (f" · {lm}× lots" if lm > 1 else ""),
                                          "pause": "Paused — no new trades today; an open trade is still managed",
                                          "resume": "Resumed", "start": "Started again",
                                          "stop": {"square off": "Stopped by Brokers → Square off — what was open is squared off",
                                                   "close all": "Stopped by Brokers → Close everything at the broker",
                                                   "square off all": "You pressed Square off all — everything open is closed, the deployment stopped"
                                                   }.get(d.get("by"), "Stopped by you — what was open is squared off")}[kd])
    if mode == "live":
        for o in c.execute("SELECT at, kind, tag, oid, detail FROM live_orders WHERE dep_id = %s ORDER BY id", (did,)).fetchall():
            d, kd = o["detail"] or {}, o["kind"]
            parts = (o["tag"] or "").split(":")
            tno = int(parts[1]) if len(parts) > 2 and parts[1].isdigit() else d.get("tno")
            k = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else d.get("k")
            role = _ROLE.get("".join(ch for ch in (parts[3] if len(parts) > 3 else "").split(".")[0] if ch.isalpha()), "order")
            day = _ist_day(o["at"])
            oid = f" (order {o['oid']})" if o["oid"] else ""
            if kd == "placed":
                txt = (f"Order sent — {role}: {'BUY' if d.get('side') == 'B' else 'SELL'} {d.get('qty')} {d.get('tsym')} · "
                       f"{'stop-limit, trigger ' + _px(d.get('trigger')) + ', limit ' if d.get('kind') == 'SL-LMT' else 'limit '}{_px(d.get('price'))}{oid}")
                cat = "order"
            elif kd == "order":
                st_ = d.get("status") or ""
                txt = (f"Broker: {role} order {st_}" + (f" · filled {d.get('filled')} at {_px(d.get('avg'))}" if d.get("filled") else "")
                       + (f" — {d.get('reason')}" if d.get("reason") else "") + oid)
                cat = "alert" if st_ == "rejected" else "order"
            elif kd == "cancel":
                txt, cat = f"Cancel sent for the {role} order{oid}", "order"
            elif kd == "modify":
                txt, cat = f"Stop moved at the broker — trigger {_px(d.get('trigger'))}, limit {_px(d.get('price'))}{oid}", "order"
            elif kd == "entry":
                txt = f"Entry done — {d.get('filled')} of {d.get('qty')} filled" + (f" at {_px(d.get('avg'))}" if d.get("avg") else "") + (f" — {d.get('why')}" if d.get("why") else "")
                cat = "trade"
            elif kd == "exit":
                txt = (f"Exit done — {d.get('closed')} closed" + (f" at {_px(d.get('avg'))}" if d.get("avg") else "") + f" — {d.get('why') or ''}"
                       + (f" ({d.get('left')} still open)" if d.get("left") else "") + (f" · Lens stopped: {d.get('stopped')}" if d.get("stopped") else ""))
                cat = "alert" if d.get("stopped") else "trade"
            elif kd == "fill":
                txt, cat = f"{'Stop loss' if d.get('which') == 'sl' else 'Target'} filled at the broker — {d.get('qty')} at {_px(d.get('avg'))}", "trade"
            elif kd == "squared":
                txt, cat = f"Squared off by you — closed at the broker at {_px(d.get('avg'))}", "control"
            elif kd == "alert":
                txt, cat = str(d.get("text") or ""), "alert"
            elif kd in ("halt", "resume", "connect", "squareoff", "closeall", "recover"):
                txt, cat = (f"{kd.title()}: " + ", ".join(f"{a} {b}" for a, b in d.items() if not isinstance(b, (dict, list))))[:300], "control"
            else:
                txt, cat = (d.get("text") or d.get("why") or kd), "order"
            add(o["at"], day, cat, txt, tno, k)
    rows.sort(key=lambda r: r["at"])
    return rows


@app.get("/api/live/deployments/{did}/log")
def deployment_log(did: int, q: str = Query("", max_length=80), day_from: str = Query("", pattern=r"^(\d{4}-\d{2}-\d{2})?$"),
                   day_to: str = Query("", pattern=r"^(\d{4}-\d{2}-\d{2})?$"), cat: str = Query("", pattern="^(|trade|order|alert|control)$"),
                   txn: int | None = Query(None, ge=1), leg: int | None = Query(None, ge=1), limit: int = Query(1000, ge=1, le=5000), u=Depends(current)):
    """the deployment's log, searchable (any words, a transaction #12, an order number), by date, by kind, by transaction / leg — newest first"""
    _live_user(u)
    with udb(u) as c:
        r = c.execute("SELECT id, mode, strategy->>'index' AS idx FROM live_deployments WHERE id = %s AND user_id = %s", (did, u["id"])).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        rows = _log_rows(c, did, r["idx"], r["mode"])
    days = sorted({x["day"] for x in rows})
    words = [w for w in q.lower().split() if w]

    def keep(x):
        if day_from and x["day"] < day_from or day_to and x["day"] > day_to or cat and x["cat"] != cat:
            return False
        if txn is not None and x["txn"] != txn or leg is not None and x["leg"] != leg:
            return False
        hay = f"{x['text']} #{x['txn'] or ''} leg {x['leg'] or ''} {x['day']}".lower()
        return all(w.lstrip("#") in hay if w.startswith("#") else w in hay for w in words)
    got = [x for x in rows if keep(x)]
    return {"rows": list(reversed(got))[:limit], "total": len(got), "all": len(rows), "days": days}


@app.post("/api/live/deployments/{did}/square-leg")
def deployment_square_leg(did: int, body: LegSquareIn, u=Depends(current)):
    """owner 2026-12-14 ("for each leg I need the square off button"): this one leg closed NOW by the live service (Live: at the broker, bounded,
    the position read first; Paper: at its live price), then counted closed by the engine — never re-entered. Done within ~2 s; the answer
    comes back in the request's row (status / result)."""
    _live_user(u)
    _rate("square_leg", str(u["id"]), 60, 3600)
    _live("/health")                                              # (Lens Live must be running to act — 503 in words otherwise)
    with udb(u) as c:
        r = c.execute("SELECT id, status, mode FROM live_deployments WHERE id = %s AND user_id = %s", (did, u["id"])).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        if r["status"] not in ("running", "paused", "stopping"):
            raise HTTPException(409, "This deployment is not running — nothing of it is open in Lens (check the broker: Brokers → Close everything)")
        if c.execute("SELECT 1 FROM live_commands WHERE dep_id = %s AND status IN ('pending', 'working') AND kind = 'square_leg' "
                     "AND (detail->>'tno')::int = %s AND (detail->>'k')::int = %s", (did, body.tno, body.k)).fetchone():
            raise HTTPException(409, "This leg is already being squared off")
        cid = c.execute("INSERT INTO live_commands (dep_id, kind, detail) VALUES (%s, 'square_leg', %s::jsonb) RETURNING id",
                        (did, json.dumps({"tno": body.tno, "k": body.k}))).fetchone()["id"]
    return {"ok": True, "id": cid}


class AccountSwapIn(Model):
    deps: list[int] = Field(min_length=1, max_length=100)
    account_id: int


@app.post("/api/live/account-swap")
def account_swap(body: AccountSwapIn, u=Depends(current)):
    """owner 2026-12-27 ("change the broker for the portfolio or any specific quant by multi-select … just the account swap, don't restart anything"):
    each quant goes on as it is — same row, lots, days, compounding — on the new account (live/swap.py). One that runs is moved by the live service
    (its orders on the way finish first): a request, its answer read like a leg's square off; a stopped one, or while the service is not running: here"""
    from .live import swap as _sw
    _live_user(u)
    _rate("account_swap", str(u["id"]), 60, 3600)
    ids = sorted(set(body.deps))
    with udb(u) as c:
        a = c.execute("SELECT * FROM live_accounts WHERE id = %s AND user_id = %s", (body.account_id, u["id"])).fetchone()
        if not a:
            raise HTTPException(404, "This broker account was not found")
        rows = {r["id"]: r for r in c.execute("SELECT id, name, mode, status, account_id, settings FROM live_deployments WHERE id = ANY(%s) AND user_id = %s",
                                              (ids, u["id"])).fetchall()}
        if len(rows) != len(ids):
            raise HTTPException(404, "A quant in the list was not found — load the page again")
        if any(r["mode"] != "live" for r in rows.values()):
            raise HTTPException(422, "Paper quants have no broker account — choose live ones only")
        busy = {r["dep_id"] for r in c.execute("SELECT dep_id FROM live_commands WHERE dep_id = ANY(%s) AND kind = 'swap_account' AND status IN ('pending', 'working') "
                                               "AND at > now() - interval '5 minutes'", (ids,)).fetchall()}
    runs = [r for r in rows.values() if r["status"] in ("running", "paused")]
    up = False
    for _ in range(2 if runs else 0):                            # (one slow answer is not "not running")
        try:
            _live("/health")
            up = True
            break
        except HTTPException:
            pass
    jobs = []
    for i in ids:
        r, x = rows[i], {"dep": i, "name": rows[i]["name"], "shadow": bool((rows[i]["settings"] or {}).get("shadow"))}
        if r["account_id"] == a["id"]:
            jobs.append({**x, "status": "done", "result": "Already on this account"})
        elif r["status"] == "stopping":
            jobs.append({**x, "status": "failed", "result": "It is being stopped right now — try again when it is stopped"})
        elif i in busy:
            jobs.append({**x, "status": "failed", "result": "Its account is being changed already"})
        elif up and r in runs:
            with udb(u) as c:
                n = c.execute("INSERT INTO live_commands (dep_id, kind, detail) VALUES (%s, 'swap_account', %s::jsonb) RETURNING id",
                              (i, json.dumps({"account_id": a["id"]}))).fetchone()["id"]
            jobs.append({**x, "status": "pending", "cmd": n})
        else:
            try:
                with pool.connection() as c:
                    got = _sw.move(c, i, u["id"], a["id"])
                jobs.append({**x, "status": "done", "result": got["words"], "close": len(got["close"])})
            except _sw.No as e:
                jobs.append({**x, "status": "failed", "result": str(e)})
    return {"ok": True, "jobs": jobs, "signed": _acc.signed_today(a)}


@app.get("/api/live/deployments/{did}/commands/{cid}")
def deployment_command(did: int, cid: int, u=Depends(current)):
    _live_user(u)
    with udb(u) as c:
        r = c.execute("SELECT m.id, m.kind, m.detail, m.status, m.result, m.at, m.done_at FROM live_commands m JOIN live_deployments d ON d.id = m.dep_id "
                      "WHERE m.id = %s AND m.dep_id = %s AND d.user_id = %s", (cid, did, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return r


@app.get("/api/live/deployments/{did}/trades")
def deployment_trades(did: int, u=Depends(current)):
    _live_user(u)
    with udb(u) as c:
        r = c.execute("SELECT id, mode, strategy->>'index' AS idx FROM live_deployments WHERE id = %s AND user_id = %s", (did, u["id"])).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        return _dep_history(c, did, r["idx"], r["mode"])


@app.get("/api/live/deployments/{did}/chart")
def deployment_chart(did: int, day: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), no: int = Query(..., ge=0), u=Depends(current)):
    """one trade's profit minute by minute (the result page's trade chart): today from the live stream, an earlier day from the day files"""
    _live_user(u)
    from urllib.parse import quote
    from .engine.market import instrument_minutes, NoData
    from .live.execute import parse_ref
    with udb(u) as c:
        r = c.execute("SELECT id, mode, strategy->>'index' AS idx FROM live_deployments WHERE id = %s AND user_id = %s", (did, u["id"])).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        h = _dep_history(c, did, r["idx"], r["mode"])
    t = next((x for x in h["trades"] if x["day"] == day and x["no"] == no), None)
    if not t:
        raise HTTPException(404, "No such trade")
    idx, ses = r["idx"], _session.of(r["idx"])
    today = _today(idx).isoformat()
    tm = lambda s_: _session.at(int(s_[:2]) * 60 + int(s_[3:5]), ses) if s_ else None      # noqa: E731
    legs = []
    for L in t["legs"]:
        if not L.get("signal_in") or not L.get("ref"):
            continue
        if day == today:
            closes = (_live(f"/leg_minutes?dep={did}&ref={quote(str(L['ref']))}", _session.is_delta(idx)) or {}).get("close")
        else:
            try:
                closes = [None if v != v else float(v) for v in instrument_minutes(idx, date.fromisoformat(day), parse_ref(L["ref"]))[:, 3]]
            except NoData:
                closes = None
        if not closes:
            continue
        entry = (L.get("traded_in") or {}).get("price") or L["signal_in"]["price"]
        exitp = (L.get("traded_out") or {}).get("price") or (L.get("signal_out") or {}).get("price")
        qty = float((L.get("traded_in") or {}).get("qty") or L.get("qty") or 0)
        legs.append({"name": L.get("instrument") or L.get("label"), "a": tm(L["signal_in"]["time"]), "b": tm((L.get("signal_out") or {}).get("time")),
                     "entry": entry, "exit": exitp, "qty": qty, "sign": 1 if L.get("action") == "buy" else -1, "close": closes})
    if not legs:
        raise HTTPException(404, "The minutes of this trade are not available (today's: the live service; earlier days: once the day files hold that day)")
    a = min(L["a"] for L in legs)
    b = max((L["b"] if L["b"] is not None else len(L["close"]) - 1) for L in legs)
    times, total, per = [], [], [[] for _ in legs]
    for m in range(a, b + 1):
        times.append(_session.hhmm(m, ses))
        tot = 0.0
        for j, L in enumerate(legs):
            if m < L["a"]:
                v = 0.0
            elif L["b"] is not None and m >= L["b"] and L["exit"] is not None:
                v = (L["exit"] - L["entry"]) * L["qty"] * L["sign"]
            else:
                px = next((L["close"][q] for q in range(min(m, len(L["close"]) - 1), -1, -1) if L["close"][q] is not None), None)
                v = (px - L["entry"]) * L["qty"] * L["sign"] if px is not None else 0.0
            per[j].append(round(v, 2)); tot += v
        total.append(round(tot, 2))
    return {"times": times, "total": total, "legs": [{"name": L["name"], "pnl": per[j]} for j, L in enumerate(legs)]}


class NotifyIn(Model):
    on: bool


@app.post("/api/live/deployments/{did}/notify")
def deployment_notify(did: int, body: NotifyIn, u=Depends(current)):
    """the deployment's Inbox notices on / off (owner 2026-12-15: "for all the live bring the button to turn on the notification … also for
    paper trade"); default on for Live / Shadow, off for Paper. Safety notices of a Live deployment are always sent."""
    _live_user(u)
    with udb(u) as c:
        r = c.execute("UPDATE live_deployments SET settings = coalesce(settings, '{}'::jsonb) || jsonb_build_object('notify', %s::boolean), "
                      "updated_at = now() WHERE id = %s AND user_id = %s RETURNING id", (body.on, did, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return {"notify": body.on}


# ── the Inbox (owner 2026-12-15; lens/backend/app/inbox.py): own notices only (udb + row-level security) ──
INBOX_COLS = "id, cat, kind, sev, title, body, ref, created_at, updated_at, read_at, done_at, remind_at, resolved_at"


@app.get("/api/inbox")
def inbox_list(cat: str = Query("", pattern=r"^(|live|paper|safety|broker|data|research|system|unread)$"), before: int | None = None,
               limit: int = Query(60, ge=1, le=500), u=Depends(current)):
    from . import inbox as _ib
    where, args = ["user_id = %s"], [u["id"]]
    if cat == "unread":
        where.append("read_at IS NULL")
    elif cat:
        where.append("cat = %s"); args.append(cat)
    if before:
        where.append("id < %s"); args.append(before)
    with udb(u) as c:
        items = c.execute(f"SELECT {INBOX_COLS} FROM lens_inbox WHERE {' AND '.join(where)} ORDER BY updated_at DESC, id DESC LIMIT %s",
                          (*args, limit)).fetchall()
        counts = c.execute("SELECT cat, count(*) AS n, count(*) FILTER (WHERE read_at IS NULL) AS unread FROM lens_inbox WHERE user_id = %s "
                           "GROUP BY cat", (u["id"],)).fetchall()
    cats = {k: v for k, v in _ib.CATS.items() if k not in _ib.ADMIN_CATS or "inbox:system" in u["perms"]}
    return {"items": items, "cats": [{"key": k, "label": v, **next(({"n": x["n"], "unread": x["unread"]} for x in counts if x["cat"] == k),
                                                                       {"n": 0, "unread": 0})} for k, v in cats.items()],
            "unread": sum(x["unread"] for x in counts)}


@app.get("/api/inbox/count")
def inbox_count(u=Depends(current)):
    with udb(u) as c:
        r = c.execute("SELECT count(*) FILTER (WHERE read_at IS NULL) AS unread, count(*) FILTER (WHERE read_at IS NULL AND sev = 'alert') AS alerts "
                      "FROM lens_inbox WHERE user_id = %s", (u["id"],)).fetchone()
    return {"unread": r["unread"], "alerts": r["alerts"]}


# ── phone notifications (2026-12-15, Phase 3; lens/backend/app/push.py): the phones are this person's own (a phone moving to another
# sign-in moves with it — written with the owner login after the checks); the worker sends ──
class PushSubIn(Model):
    endpoint: str = Field(max_length=1000)
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=60)
    device: str = Field("", max_length=80)


class PushOffIn(Model):
    endpoint: str | None = Field(None, max_length=1000)
    token: str | None = Field(None, max_length=4096)


class PushAppIn(Model):
    token: str = Field(max_length=4096)
    key: str = Field(max_length=60)
    device: str = Field("", max_length=80)


@app.get("/api/push/key")
def push_key(u=Depends(current)):
    with pool.connection() as c:
        r = c.execute("SELECT public_b64 FROM lens_push_keys WHERE id = 1").fetchone()
    return {"key": r["public_b64"] if r else None}


@app.post("/api/push/subscribe")
def push_subscribe(body: PushSubIn, request: Request, u=Depends(current)):
    from . import push as _push
    _rate("push", str(u["id"]), 30, 3600)
    if not _push.endpoint_ok(body.endpoint) or not _push.keys_ok(body.p256dh, body.auth):
        raise HTTPException(422, "This browser's notification address is not one Lens can use")
    with pool.connection() as c:
        _push.subscribe(c, u["id"], body.endpoint, body.p256dh, body.auth, body.device or device_of(request.headers.get("user-agent")))
    return {"ok": True}


@app.post("/api/push/app")
def push_app(body: PushAppIn, request: Request, u=Depends(current)):
    """the Lens Android app's own notifications (its FCM address + a key made on the phone)"""
    from . import push as _push
    _rate("push", str(u["id"]), 30, 3600)
    if not _push.token_ok(body.token, body.key):
        raise HTTPException(422, "Not a Lens app address")
    with pool.connection() as c:
        _push.subscribe_app(c, u["id"], body.token, body.key, body.device or device_of(request.headers.get("user-agent")))
    return {"ok": True}


@app.post("/api/push/off")
def push_off(body: PushOffIn, u=Depends(current)):
    with udb(u) as c:
        n = 0
        if body.endpoint:
            n += c.execute("DELETE FROM lens_push_web WHERE user_id = %s AND endpoint = %s", (u["id"], body.endpoint)).rowcount
        if body.token:
            n += c.execute("DELETE FROM lens_push_app WHERE user_id = %s AND token = %s", (u["id"], body.token)).rowcount
    return {"removed": n}


@app.post("/api/push/status")
def push_status(body: PushOffIn, u=Depends(current)):
    with udb(u) as c:
        web = bool(body.endpoint) and bool(c.execute("SELECT 1 FROM lens_push_web WHERE user_id = %s AND endpoint = %s", (u["id"], body.endpoint)).fetchone())
        app_ = bool(body.token) and bool(c.execute("SELECT 1 FROM lens_push_app WHERE user_id = %s AND token = %s", (u["id"], body.token)).fetchone())
        n = c.execute("SELECT (SELECT count(*) FROM lens_push_web WHERE user_id = %s) + (SELECT count(*) FROM lens_push_app WHERE user_id = %s) AS n",
                      (u["id"], u["id"])).fetchone()["n"]
    return {"this": web or app_, "phones": n}


class PushTestIn(Model):
    ring: bool = False


@app.post("/api/push/test")
def push_test(body: PushTestIn | None = None, u=Depends(current)):
    """a test notice → the worker sends it to every phone of this person within a few seconds (and it is in the Inbox); ring = the urgent
    ring (what a live trade / broker failure / a leg out of control sounds like)"""
    from . import inbox as _ib
    _rate("push-test", str(u["id"]), 5, 600)
    with udb(u) as c:
        if not c.execute("SELECT (SELECT count(*) FROM lens_push_web WHERE user_id = %s) + (SELECT count(*) FROM lens_push_app WHERE user_id = %s) AS n",
                         (u["id"], u["id"])).fetchone()["n"]:
            raise HTTPException(409, "Turn notifications on for this phone first")
        if body and body.ring:
            _ib.post(c, u["id"], "safety", "test_ring", "Test ring — this is how a failure sounds",
                     {"text": "A live trade failing, a broker not signed in or a leg out of control rings like this until you open it. Open it to stop."},
                     sev="alert")
        else:
            _ib.post(c, u["id"], "live", "test", "Test notification — your phone is set up ✓",
                     {"text": "Lens will tell you here about your trades, your broker sign-in each morning and finished optimizations."})
    return {"ok": True}


class PrefsIn(Model):
    phone: dict[str, bool] = Field(default_factory=dict)
    inbox: dict[str, bool] = Field(default_factory=dict)              # the control centre: a category comes to the Inbox at all (2026-12-16)


# the notification control centre (owner 2026-12-16: "the proper notification control centre … the clear meaning of each check box … and it
# must work properly"): per category, does it come to the Inbox at all, does it go to the phone, does it ring like a call
CAT_MEANING = {                                                      # (the everyday notices of each kind — its failures have their own rows)
    "live": "Every trade of your Live and Shadow deployments: entries, exits with their profit or loss, the day's summary, started / stopped.",
    "paper": "The same for your Paper deployments (practice — no real orders).",
    "safety": "A position you closed at the broker by hand, and other notes about your orders.",
    "data": "Fyers / Dhan / Upstox market data signed in for today ✓, live prices back after a break (admins).",
    "research": "Your research finished: an optimization, template search, LENS Agent run or portfolio analysis.",
}
EVERYDAY = ("live", "paper", "safety", "data", "research")             # (broker and system notices are all failures: their rows are below)


@app.get("/api/inbox/prefs")
def inbox_prefs(u=Depends(current)):
    from . import inbox as _ib
    with udb(u) as c:
        r = c.execute("SELECT phone, inbox FROM lens_inbox_prefs WHERE user_id = %s", (u["id"],)).fetchone()
    adm = "inbox:system" in u["perms"]
    have, box = (r or {}).get("phone") or {}, (r or {}).get("inbox") or {}
    cats = [k for k in EVERYDAY if k not in _ib.ADMIN_CATS or adm]
    fails = []
    for k, (grp, label, mean, ring, admin_only) in _ib.FAILS.items():
        if admin_only and not adm:
            continue
        fails.append({"key": k, "group": grp, "group_label": _ib.FAIL_GROUPS[grp], "label": label, "meaning": mean, "inbox": box.get(k) is not False,
                      "phone": have.get(k) is not False, **({"ring": have.get(f"ring:{k}", have.get(f"ring:{k.split(':')[0]}")) is not False} if ring else {})})
    return {"cats": [{"key": k, "label": _ib.CATS[k], "meaning": CAT_MEANING[k], "inbox": box.get(k) is not False, "phone": have.get(k) is not False} for k in cats],
            "fails": fails,
            "phone": [{"key": k, "label": v, "on": have.get(k, True)} for k, v in _ib.CATS.items() if k not in _ib.ADMIN_CATS or adm],
            "ring": [{"key": f"ring:{k}", "label": l, "on": have.get(f"ring:{k}", True)} for k, l in
                     (("safety", "A live trade fails or a leg is out of control"), ("broker", "A broker is not signed in or stops orders"))]}


@app.post("/api/inbox/prefs")
def inbox_prefs_set(body: PrefsIn, u=Depends(current)):
    from . import inbox as _ib
    ok_keys = set(_ib.CATS) | set(_ib.FAILS)
    phone = {k: bool(v) for k, v in body.phone.items() if k in ok_keys or (k.startswith("ring:") and (k[5:] in _ib.FAILS or k[5:] in ("safety", "broker")))}
    box = {k: bool(v) for k, v in body.inbox.items() if k in ok_keys}
    with udb(u) as c:
        c.execute("INSERT INTO lens_inbox_prefs (user_id, phone, inbox) VALUES (%s, %s::jsonb, %s::jsonb) ON CONFLICT (user_id) DO UPDATE SET "
                  "phone = lens_inbox_prefs.phone || EXCLUDED.phone, inbox = lens_inbox_prefs.inbox || EXCLUDED.inbox, updated_at = now()",
                  (u["id"], json.dumps(phone), json.dumps(box)))
    return {"ok": True}


class InboxReadIn(Model):
    ids: list[int] = Field(default_factory=list, max_length=500)
    all: bool = False
    cat: str | None = Field(None, pattern=r"^(live|paper|safety|broker|data|research|system)$")


class InboxDoneIn(Model):
    note: str = Field("", max_length=200)


@app.post("/api/inbox/{nid}/done")
def inbox_done(nid: int, body: InboxDoneIn, u=Depends(current)):
    """Mark done (with an optional note) — Hyperplane's Inbox, the owner's choice of look 2026-12-15"""
    with udb(u) as c:
        r = c.execute(f"UPDATE lens_inbox SET done_at = now(), read_at = coalesce(read_at, now()), body = body || %s::jsonb WHERE id = %s AND user_id = %s "
                      f"RETURNING {INBOX_COLS}", (json.dumps({"note": body.note} if body.note else {}), nid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return r


class RemindIn(Model):
    minutes: int | None = Field(None, ge=5, le=7 * 24 * 60)
    tomorrow: bool = False
    off: bool = False


@app.post("/api/inbox/{nid}/remind")
def inbox_remind(nid: int, body: RemindIn, u=Depends(current)):
    """Remind me later: the notice comes back unread (and to the phone) at that time — in N minutes, or tomorrow 09:00 IST; off = cancel"""
    if body.off:
        at = None
    elif body.tomorrow:
        t = datetime.now(fy.IST) + timedelta(days=1)
        at = t.replace(hour=9, minute=0, second=0, microsecond=0)
    elif body.minutes:
        at = datetime.now(fy.IST) + timedelta(minutes=body.minutes)
    else:
        raise HTTPException(422, "Choose when")
    with udb(u) as c:
        r = c.execute(f"UPDATE lens_inbox SET remind_at = %s, read_at = coalesce(read_at, now()) WHERE id = %s AND user_id = %s RETURNING {INBOX_COLS}",
                      (at, nid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return r


@app.post("/api/inbox/{nid}/reopen")
def inbox_reopen(nid: int, u=Depends(current)):
    with udb(u) as c:
        r = c.execute(f"UPDATE lens_inbox SET done_at = NULL, body = body - 'note' WHERE id = %s AND user_id = %s RETURNING {INBOX_COLS}",
                      (nid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return r


@app.post("/api/inbox/read")
def inbox_read(body: InboxReadIn, u=Depends(current)):
    with udb(u) as c:
        if body.all:
            n = c.execute("UPDATE lens_inbox SET read_at = now() WHERE user_id = %s AND read_at IS NULL" + (" AND cat = %s" if body.cat else ""),
                          (u["id"], body.cat) if body.cat else (u["id"],)).rowcount
        else:
            n = c.execute("UPDATE lens_inbox SET read_at = now() WHERE user_id = %s AND read_at IS NULL AND id = ANY(%s)",
                          (u["id"], body.ids)).rowcount
    return {"read": n}


@app.post("/api/live/deployments/{did}")
def deployment_act(did: int, body: DeployAct, u=Depends(current)):
    _live_user(u)
    _rate("deploy_act", str(u["id"]), 120, 3600)
    with udb(u) as c:
        r = c.execute("SELECT id, status, strategy->>'index' AS idx FROM live_deployments WHERE id = %s AND user_id = %s FOR UPDATE",
                      (did, u["id"])).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        st, a = r["status"], body.action
        now = datetime.now(fy.IST)
        if a == "pause":
            if st != "running":
                raise HTTPException(409, "Only a running deployment can be paused")
            t = _session.at(now.hour * 60 + now.minute, _session.of(r["idx"]))     # paused from this minute: no new trades today (an open one stays managed)
            c.execute("UPDATE live_deployments SET status = 'paused', hold_day = %s, hold_minute = %s, updated_at = now() WHERE id = %s",
                      (_today(r["idx"]), max(-1, t), did))
        elif a == "resume":
            if st != "paused":
                raise HTTPException(409, "Only a paused deployment can be resumed")
            c.execute("UPDATE live_deployments SET status = 'running', updated_at = now() WHERE id = %s", (did,))
        elif a == "stop":
            if st not in ("running", "paused"):
                raise HTTPException(409, "It is not running")
            c.execute("UPDATE live_deployments SET status = 'stopping', updated_at = now() WHERE id = %s", (did,))
        elif a == "start":                                        # a stopped deployment runs again (Live: its account must be signed in)
            if st not in ("stopped", "error"):
                raise HTTPException(409, "It is already running")
            d0 = c.execute("SELECT mode, account_id, settings, quant_id, live_pf_id, pf_removed FROM live_deployments WHERE id = %s", (did,)).fetchone()
            if d0["pf_removed"] and c.execute("SELECT 1 FROM live_deployments WHERE live_pf_id = %s AND quant_id = %s AND id <> %s AND pf_removed IS NULL",
                                              (d0["live_pf_id"], d0["quant_id"], did)).fetchone():       # (else it would trade twice)
                raise HTTPException(409, f"Q{d0['quant_id']} was added to this live portfolio again already — it would trade twice")
            if d0["mode"] == "live" and not (d0["settings"] or {}).get("shadow"):
                acc = c.execute("SELECT status, sealed, public FROM live_accounts WHERE id = %s", (d0["account_id"],)).fetchone()
                if not acc or not _acc.signed_today(acc):
                    raise HTTPException(422, "Sign its broker account in first — Brokers → Connect (once each day)")
            if c.execute("SELECT count(*) AS n FROM live_deployments WHERE user_id = %s AND status IN ('running', 'paused', 'stopping')",
                         (u["id"],)).fetchone()["n"] >= MAX_DEPLOY:
                raise HTTPException(429, f"{MAX_DEPLOY} deployments at once at most — stop one first")
            c.execute("UPDATE live_deployments SET status = 'running', stopped_at = NULL, ready_at = NULL, hold_day = NULL, hold_minute = NULL, pf_removed = NULL, "
                      "started_at = now(), updated_at = now() WHERE id = %s", (did,))
        else:
            if st not in ("stopped", "error"):
                raise HTTPException(409, "Stop it before deleting it")
            g = c.execute("DELETE FROM live_deployments WHERE id = %s AND user_id = %s RETURNING name, mode, settings, held", (did, u["id"])).fetchone()
            left = [f"{x['qty']} × {x['tsym']}" for x in (g["held"] or {}).get("legs") or [] if x.get("qty")]
            if left and g["mode"] == "live" and not (g["settings"] or {}).get("shadow"):   # said here: the live service may be restarting
                from .live import notify as _nt
                _nt.left_behind(did, g["name"], u["id"], left)
            return {"ok": True}
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, %s, %s::jsonb)",
                  (did, now.date(), a, json.dumps({"by": body.by} if a == "stop" and body.by else {})))
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True}


# ── for Hyperplane's admin dashboard (Admin → Lens admin) ──
@app.get("/internal/admin/summary")
def admin_summary(_=Depends(hp_admin)):
    with pool.connection() as c:
        return c.execute("SELECT count(*) FILTER (WHERE status = 'pending') AS pending, count(*) FILTER (WHERE status = 'approved') AS approved, "
                         "count(*) FILTER (WHERE status = 'blocked') AS blocked, "
                         "(SELECT count(*) FROM lens_logins WHERE ok AND at > now() - interval '1 day') AS signins_today, "
                         "(SELECT count(DISTINCT user_id) FROM lens_logins WHERE ok AND at > now() - interval '7 days') AS active_week "
                         "FROM lens_users").fetchone()


@app.get("/internal/admin/users")
def admin_users(_=Depends(hp_admin)):
    """the people (read-only: they are added, changed and removed in lens/.env — owner 2026-12-15) with their devices signed in now"""
    _people_sync()
    with pool.connection() as c:
        rows = c.execute("SELECT u.id, u.name, u.email, u.status, u.role, u.created_at, u.last_login_at, u.login_count, u.live_on, "
                         "ARRAY(SELECT r.name FROM lens_user_roles ur JOIN lens_roles r ON r.id = ur.role_id WHERE ur.user_id = u.id ORDER BY r.name) AS roles, "
                         "(SELECT count(*) FROM lens_sessions s WHERE s.user_id = u.id AND s.ended_at IS NULL AND s.expires_at > now()) AS devices "
                         "FROM lens_users u ORDER BY (u.status = 'approved') DESC, u.name").fetchall()
    for r in rows:
        r["in_file"] = bool(_users.get(r["email"]))
    return rows


@app.get("/internal/admin/users/file")
def admin_users_file(_=Depends(hp_admin)):
    """problems in lens/.env's LENS_USER_ lines, in words (the lines themselves never leave the server)"""
    return {"people": len(_users.load()), "problems": _users.problems()}


@app.post("/internal/admin/users/{uid}")
def admin_change(uid: int, _=Depends(hp_admin)):
    raise HTTPException(410, "People are added, changed and removed in lens/.env (bash lens/deploy/user.sh)")


@app.get("/internal/admin/logins")
def admin_logins(user_id: int | None = None, result: str = "all", limit: int = 300, _=Depends(hp_admin)):
    limit = max(1, min(limit, 1000))
    where, args = ["TRUE"], []
    if user_id:
        where.append("l.user_id = %s"); args.append(user_id)
    if result in ("ok", "failed"):
        where.append("l.ok" if result == "ok" else "NOT l.ok")
    with pool.connection() as c:
        return c.execute("SELECT l.id, l.at, l.email, l.ok, l.reason, l.ip, l.device, u.name FROM lens_logins l "
                         f"LEFT JOIN lens_users u ON u.id = l.user_id WHERE {' AND '.join(where)} ORDER BY l.at DESC LIMIT %s",
                         (*args, limit)).fetchall()


# ── Fyers Data Lab (Phase 3) — run from Hyperplane's admin (Admin → Lens admin → Fyers Data Lab) ──
# Fyers sends the admin back here after their sign-in (the redirect address registered in the Fyers API dashboard). The state must be
# one this server made for an admin in the last 10 minutes (used once); the code is exchanged for the day's token, stored sealed.
def _page(title, text, ok):
    color = "#059669" if ok else "#dc2626"
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fyers · Hyperplane LENS</title><style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f3f6fa;font:15px/1.5 Inter,system-ui,sans-serif;color:#0f1b2d}}
.c{{max-width:420px;margin:16px;padding:28px;background:#fff;border:1px solid #dfe6ef;border-radius:12px;text-align:center}}
h1{{font-size:20px;margin:0 0 8px;color:{color}}}p{{margin:0;color:#4b5f7a}}</style></head>
<body><div class="c"><h1>{title}</h1><p>{text}</p></div></body></html>""", headers={"Cache-Control": "no-store"})


@app.get("/api/fyers/callback")
def fyers_callback(request: Request, auth_code: str = "", state: str = "", s: str = ""):
    _rate("fyers-callback", _ip(request), 20, 600)
    if not auth_code or s == "error":
        return _page("Fyers sign-in stopped", "Fyers did not complete the sign-in. Close this tab and try again from Admin → Lens admin → Fyers Data Lab.", False)
    try:
        with pool.connection() as c:
            fy.finish_login(c, state[:100], auth_code[:2000])
    except ValueError as e:
        return _page("Fyers is not connected", str(e), False)
    return _page("Fyers connected ✓", "Close this tab and go back to the Hyperplane admin tab — it shows Connected by itself within a few seconds. "
                 "The sign-in lasts until 6:30 am tomorrow; in Automatic mode Lens signs in by itself each morning for the next 15 days.", True)


# ── the script list (owner 2026-11-24: "the data console for all the stocks"): indices + F&O stocks from Fyers' public lists ──
class ScriptIn(Model):
    options_on: bool | None = None
    active: bool | None = None


class ScriptAdd(Model):
    spot: str = Field(pattern=r"^NSE:[A-Z0-9&\-_]{1,30}-EQ$")                   # a stock outside F&O: spot only


@app.post("/internal/admin/scripts/refresh")
def scripts_refresh(_=Depends(hp_admin)):
    with pool.connection() as c:
        try:
            return fy.refresh_scripts(c)
        except (OSError, ValueError) as e:
            raise HTTPException(502, f"Fyers' symbol lists could not be read: {e}")


@app.post("/internal/admin/scripts/{symbol}")
def script_edit(symbol: str, body: ScriptIn, who=Depends(hp_admin)):
    with pool.connection() as c:
        fy.load_scripts(c, 0)
        if symbol in fy.BASE_INDICES:
            raise HTTPException(422, f"{symbol} is one of the three main indices — always on")
        if not c.execute("SELECT 1 FROM lens_scripts WHERE symbol = %s", (symbol,)).fetchone():
            raise HTTPException(404, "No such script")
        if body.options_on is not None:
            c.execute("UPDATE lens_scripts SET options_on = %s, updated_at = now() WHERE symbol = %s", (body.options_on, symbol))
        if body.active is not None:
            c.execute("UPDATE lens_scripts SET active = %s, updated_at = now() WHERE symbol = %s", (body.active, symbol))
        c.commit()
        fy.load_scripts(c, 0)
    return {"ok": True}


@app.post("/internal/admin/scripts")
def script_add(body: ScriptAdd, who=Depends(hp_admin)):
    sym = body.spot.split(":")[1][:-3]
    with pool.connection() as c:
        c.execute(fy.SCRIPTS_SCHEMA)
        if c.execute("SELECT 1 FROM lens_scripts WHERE symbol = %s", (sym,)).fetchone() or sym in fy.BASE_INDICES:
            raise HTTPException(409, f"{sym} is already in the list")
        c.execute("INSERT INTO lens_scripts (symbol, name, grp, spot, added_by) VALUES (%s, %s, 'spot', %s, %s)", (sym, sym, body.spot, who))
        c.commit()
        fy.load_scripts(c, 0)
    return {"ok": True, "symbol": sym}


class CorpIn(Model):
    symbol: str = Field(pattern=r"^[A-Z0-9&\-_]{1,30}$")
    ex_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    ratio: float | None = Field(None, gt=0, lt=1)                # the price after ÷ before (½ = a 1:1 bonus or a 1-for-2 split)
    on: bool = True
    delete: bool = False
    note: str = Field("", max_length=120)


@app.post("/internal/admin/corp")
def corp_edit(body: CorpIn, who=Depends(hp_admin)):
    """a stock's split / bonus: add, switch on / off, delete — then that stock's backtest data is rebuilt"""
    with pool.connection() as c:
        c.execute(fy.CORP_SCHEMA)
        m = fy.INDICES.get(body.symbol)
        if not m or m["grp"] == "index":
            raise HTTPException(422, "Splits and bonuses are for stocks only")
        if body.delete:
            c.execute("DELETE FROM lens_corp_actions WHERE symbol = %s AND ex_date = %s", (body.symbol, body.ex_date))
        elif body.ratio is None and not c.execute("SELECT 1 FROM lens_corp_actions WHERE symbol = %s AND ex_date = %s", (body.symbol, body.ex_date)).fetchone():
            raise HTTPException(422, "Give the ratio")
        else:
            c.execute("INSERT INTO lens_corp_actions (symbol, ex_date, ratio, source, on_, note) VALUES (%s, %s, %s, 'admin', %s, %s) "
                      "ON CONFLICT (symbol, ex_date) DO UPDATE SET ratio = coalesce(%s, lens_corp_actions.ratio), on_ = EXCLUDED.on_, note = EXCLUDED.note",
                      (body.symbol, body.ex_date, body.ratio or 0.5, body.on, body.note, body.ratio))
        c.execute("INSERT INTO bt_runs (kind, name, strategy, by_admin) VALUES ('blocks', 'Build data blocks', %s, %s)",
                  (json.dumps({"width": 25, "indices": [body.symbol]}), who))
    return {"ok": True}


_RATE = [0.0, None]
_SUMS = [0.0, None]


def _summaries60():
    """the backtest data summaries for the admin page, at most a minute old (reading ~250 of them over the drive link takes ~3.5 s)"""
    if _SUMS[1] is None or time.monotonic() - _SUMS[0] > 60:
        _SUMS[:] = [time.monotonic(), _blocks.summaries()]
    return _SUMS[1]


def _dl_rate(c):
    """the usual download speed a minute (the middle of the busy download minutes of the last 30 days, at most the limiter) — worked out
    at most every 10 minutes (the query reads the whole call log: ~4 s)"""
    if _RATE[1] is None or time.monotonic() - _RATE[0] > 600:
        _RATE[:] = [time.monotonic(), min(fy._CAP[0], float(c.execute("SELECT coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY n), %s) AS r FROM (SELECT count(*) AS n "
                              "FROM fyers_calls WHERE at > now() - interval '30 days' AND endpoint IN ('history', 'historical-data') "
                              "GROUP BY date_trunc('minute', at) HAVING count(*) >= 20) x", (int(fy._CAP[0] * 0.8),)).fetchone()["r"]))]
    return _RATE[1]


def _fut_holes_by(holes):
    by = {}
    for h in holes:
        by.setdefault(h["idx"], []).append(h["day"])
    return {k: {"days": len(v), "first": min(v), "last": max(v), "list": sorted(v)[:12]} for k, v in by.items()}


def _opt_holes_count(c):
    r = c.execute("SELECT holes, holes_at FROM dhan_settings WHERE id = 1").fetchone()
    return {"n": len((r or {}).get("holes") or []), "at": (r or {}).get("holes_at")}


@app.get("/internal/admin/fyers/status")
def fyers_status(_=Depends(hp_admin)):
    with pool.connection() as c:
        st = fy.settings(c)
        return {
            "settings": {"app_id": st["app_id"], "secret_set": bool(st["secret_enc"]), "redirect_uri": st["redirect_uri"], "plan": st["plan"],
                         "connected": fy.token_valid(st), "token_at": st["token_at"], "token_bad": st["token_bad"], "profile": st["profile"],
                         "nightly_on": st["nightly_on"], "mode": st["mode"], "pin_set": bool(st["pin_enc"]), "refresh_set": bool(st["refresh_enc"]),
                         "refresh_left": fy.refresh_left(st), "auto_note": st["auto_note"], "auto_at": st["auto_at"],
                         "fut_holes_by": _fut_holes_by(st.get("fut_holes") or []), "fut_holes_at": st.get("fut_holes_at"), "fut_result": st.get("fut_result"),
                         "opt_holes": _opt_holes_count(c),
                         "consent": {"on": st["consent_on"], "ref": st["consent_ref"], "note": st["consent_note"], "by": st["consent_by"]}},
            "limits": {**{k: (int(v * fy.SHARE) if v else None) for k, v in fy.PLANS[st["plan"]].items()}, "per_min": min(fy._CAP[0], int(fy.PLANS[st["plan"]]["per_min"] * fy.SHARE)),
                       "per_sec": min(fy._CAP[1], int(fy.PLANS[st["plan"]]["per_sec"] * fy.SHARE))},
            "usage": fy.usage(c, st["plan"]),
            "per_min": c.execute("SELECT to_char(date_trunc('minute', at) AT TIME ZONE 'Asia/Kolkata', 'HH24:MI') AS t, count(*) AS n, "
                                 "count(*) FILTER (WHERE code = -429 OR http = 429) AS limited FROM fyers_calls WHERE at > now() - interval '60 minutes' "
                                 "GROUP BY 1 ORDER BY 1").fetchall(),
            "calls": c.execute("SELECT at, endpoint, symbol, http, code, ok, ms, rows, note FROM fyers_calls ORDER BY id DESC LIMIT 40").fetchall(),
            "jobs": c.execute("SELECT id, kind, status, params, progress, message, by_admin, created_at, started_at, ended_at, wait_until "
                              "FROM fyers_jobs ORDER BY id DESC LIMIT 200").fetchall(),
            "manifest": c.execute("SELECT kind, status, count(*) AS n, coalesce(sum(rows), 0) AS rows, coalesce(sum(bytes), 0) AS bytes "
                                  "FROM fyers_manifest GROUP BY 1, 2 ORDER BY 1, 2").fetchall(),
            # what is waiting to be downloaded, per script and data set (owner 2026-12-09: "show what is pending and how much time"), and the
            # usual download speed (the middle of the busy download minutes of the last 30 days, at most the limiter) for the time left
            "waiting": c.execute("SELECT idx, kind, count(*) FILTER (WHERE status IN ('pending', 'running', 'recheck')) AS n, "
                                 "count(*) FILTER (WHERE status = 'failed') AS failed, min(range_from) AS first, max(range_to) AS last "
                                 "FROM fyers_manifest WHERE status IN ('pending', 'running', 'recheck', 'failed') GROUP BY 1, 2 ORDER BY 3 DESC").fetchall(),
            "rate": _dl_rate(c),
            "failures": c.execute("SELECT id, kind, symbol, range_from, range_to, attempts, last_error FROM fyers_manifest WHERE status = 'failed' "
                                  "ORDER BY updated_at DESC LIMIT 50").fetchall(),
            "depth": c.execute("SELECT idx, kind, earliest, note, checked_at FROM fyers_depth ORDER BY idx, kind").fetchall(),
            "coverage": c.execute("SELECT idx, expiry, weekly, strikes, futures, rows, missing_pct, has_oi, has_greeks, note FROM fyers_coverage "
                                  "ORDER BY idx, expiry").fetchall(),
            "quality": c.execute("SELECT path, kind, idx, rows, days, missing_pct, dup_ts, bad_ohlc, nonpos, zero_vol_pct, first_ts, last_ts, checked_at "
                                 "FROM fyers_quality ORDER BY path LIMIT 2000").fetchall(),
            "indices": {k: {"spot": v["spot"], "from": v["fno_from"], "spot_from": v["spot_from"]} for k, v in fy.INDICES.items() if v["grp"] != "delta"},
            "market": {**_lab.coverage(c), "blocks": _summaries60(), "defaults": {"opt_from": _lab.OPT_FROM, "strikes": _lab.WIDTH},
                       "corp": (c.execute(fy.CORP_SCHEMA), c.execute("SELECT symbol, ex_date, ratio, source, on_ AS active, note FROM lens_corp_actions ORDER BY symbol, ex_date").fetchall())[1]},
        }


class EstimateIn(Model):
    sets: dict[str, dict[str, bool]] = Field(default_factory=dict)
    starts: dict[str, dict[str, str]] | None = None
    spot_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    opt_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    strikes: int = Field(20, ge=1, le=60)
    near_only: bool = False
    update: bool = False                                         # true: everything stored, brought up to `end`
    pick: dict[str, list[str]] | None = None                    # with update: which scripts / groups / data (the "Up to date" tab)


@app.post("/internal/admin/fyers/estimate")
def fyers_estimate(body: EstimateIn, _=Depends(hp_admin)):
    with pool.connection() as c:
        p = _lab.update_params(c, body.end, body.pick) if body.update else body.model_dump(exclude={"update", "pick"})
        return {**_lab.estimate(c, p), "plan": p}


class PreviewIn(Model):
    idx: str = Field("all", pattern=r"^(all|[A-Z0-9&\-_]{1,30})$")
    dataset: str = Field("all", pattern="^(all|spot|fut|weekly|monthly)$")
    scope: str = Field("all", pattern="^(all|before|after)$")
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@app.post("/internal/admin/fyers/preview")
def fyers_preview(body: PreviewIn, _=Depends(hp_admin)):
    if body.scope != "all" and not body.date:
        raise HTTPException(422, "Give the date")
    with pool.connection() as c:
        return _lab.delete_preview(c, body.model_dump())


# Dhan (owner 2026-12-09): the admin's second data source, beside Fyers — one account for Lens; secrets sealed, never sent back
class DhanIn(Model):
    client_id: str | None = Field(None, pattern=r"^[0-9]{4,20}$")
    mode: str | None = Field(None, pattern="^(auto|manual|paused)$")
    access_token: str | None = Field(None, max_length=4000)
    api_key: str | None = Field(None, max_length=300)
    api_secret: str | None = Field(None, max_length=300)
    clear: list[str] = Field(default_factory=list, max_length=3)


def _dhan_view(c):
    """the Dhan tab: the account (never a secret), today's use against the limits, the price check per index, the gaps, the Dhan jobs"""
    r = _dhan.row(c)
    o = _dhan.out(r)
    holes = r["holes"] or []
    by = {}
    for h in holes:
        b = by.setdefault(h["idx"], {"days": set(), "holes": 0})
        b["days"].add(h["day"])
        b["holes"] += 1
    u = c.execute("SELECT count(*) AS calls, count(*) FILTER (WHERE status NOT IN (200, 429)) AS failed, count(*) FILTER (WHERE status = 429 OR note LIKE '805%%') "
                  "AS limited, COALESCE(round(avg(ms)), 0) AS avg_ms FROM dhan_calls WHERE at >= %s", (_dhan._midnight(),)).fetchone()
    o["usage"] = {**u, "per_min": c.execute("SELECT to_char(date_trunc('minute', at) AT TIME ZONE 'Asia/Kolkata', 'HH24:MI') AS t, count(*) AS n "
                                             "FROM dhan_calls WHERE at > now() - interval '60 minutes' GROUP BY 1 ORDER BY 1").fetchall()}
    o.update(used_today=_dhan.used_today(c), per_day=_dhan.PER_DAY, per_sec=_dhan.PER_SEC, overlap=r["overlap"] or {}, holes_at=r["holes_at"],
             holes=holes[:400], holes_by={k: {"days": sorted(v["days"]), "holes": v["holes"], "calls": v["holes"] * (2 * _dhan.OFFSETS + 1) * 2}
                                         for k, v in by.items()},
             passed=sorted(_dhanfill.gate(c, list(by))),
             jobs=c.execute("SELECT id, kind, status, message, progress, created_at, ended_at FROM fyers_jobs WHERE kind LIKE 'dhan_%%' "
                            "ORDER BY id DESC LIMIT 6").fetchall())
    return o


@app.get("/internal/admin/dhan")
def dhan_status(_=Depends(hp_admin)):
    with pool.connection() as c:
        return _dhan_view(c)


class DhanJobIn(Model):
    indices: list[str] | None = Field(None, max_length=10)
    force: bool = False                    # fill although the price check did not pass — the admin confirmed the warning (2026-12-10)


@app.post("/internal/admin/dhan/job/{kind}")
def dhan_job(kind: str, body: DhanJobIn, who=Depends(hp_admin)):
    """scan = find the gaps · verify = compare Dhan with Fyers on a recent day · fill = load the gaps that passed (one data job at a time)"""
    if kind not in ("scan", "verify", "fill"):
        raise HTTPException(404, "Not found")
    if body.indices and any(i not in _dhan.UNDERLYING for i in body.indices):
        raise HTTPException(422, "Dhan's expired options cover only the indices")
    with pool.connection() as c:
        r = _dhan.row(c)
        if kind != "scan" and (not r["client_id"] or "access_token" not in r["sealed"]):
            raise HTTPException(422, "Save the Dhan client ID and access token first")
        if kind == "fill":
            holes = [h for h in (r["holes"] or []) if not body.indices or h["idx"] in body.indices]
            if not holes:
                raise HTTPException(422, "No gaps to fill — find the gaps first")
            ov = r["overlap"] or {}
            if not _dhanfill.gate(c, {h["idx"] for h in holes}) and not (body.force and all(ov.get(h["idx"]) for h in holes)):
                raise HTTPException(422, "Compare the prices with Fyers first — then fill (with the warning) or after a passed check")
        if c.execute("SELECT 1 FROM fyers_jobs WHERE kind IN ('bulk', 'update', 'delete', 'speed', 'nightly', 'dhan_scan', 'dhan_check', 'dhan_fill', 'upstox_check', 'upstox_fill') "
                     "AND status IN ('queued', 'running', 'waiting', 'paused')").fetchone():
            raise HTTPException(409, "One data job at a time — let the running one finish, or cancel it first")
        jid = c.execute("INSERT INTO fyers_jobs (kind, params, by_admin) VALUES (%s, %s, %s) RETURNING id",
                        ({"scan": "dhan_scan", "verify": "dhan_check", "fill": "dhan_fill"}[kind], json.dumps(body.model_dump()), who)).fetchone()["id"]
        return {"ok": True, "id": jid, **_dhan_view(c)}


@app.post("/internal/admin/dhan/settings")
def dhan_settings(body: DhanIn, who=Depends(hp_admin)):
    if set(body.clear) - {"api_key", "api_secret"}:
        raise HTTPException(422, "Only the API key and secret can be removed on their own")
    vals = {k: (getattr(body, k) or "").strip() for k in _dhan.SECRETS}
    with pool.connection() as c:
        if body.mode and not any(vals.values()) and not body.client_id and not body.clear:     # only the sign-in switch
            c.execute("UPDATE dhan_settings SET mode = %s, renew_note = '', renew_at = NULL, updated_by = %s, updated_at = now() WHERE id = 1",
                      (body.mode, who))
            return _dhan_view(c)
        r = _dhan.row(c)
        if not (body.client_id or r["client_id"]):
            raise HTTPException(422, "Give the Dhan client ID")
        if not (vals["access_token"] or "access_token" in r["sealed"]):
            raise HTTPException(422, "Give the access token")
        _dhan.save(c, body.client_id, vals, body.clear, who)
        if body.mode:
            c.execute("UPDATE dhan_settings SET mode = %s WHERE id = 1", (body.mode,))
        return _dhan_view(c)


@app.post("/internal/admin/dhan/check")
def dhan_check(_=Depends(hp_admin)):
    with pool.connection() as c:
        try:
            _dhan.check(c)
            return _dhan_view(c)
        except ValueError as e:
            raise HTTPException(422, str(e))


@app.post("/internal/admin/dhan/remove")
def dhan_remove(who=Depends(hp_admin)):
    with pool.connection() as c:
        _dhan.remove(c, who)
        return _dhan_view(c)


class FyersSettingsIn(Model):
    app_id: str | None = Field(None, max_length=40, pattern=r"^[A-Za-z0-9-]{5,40}$")
    secret: str | None = Field(None, max_length=120)
    redirect_uri: str | None = Field(None, max_length=200)
    plan: str | None = Field(None, pattern="^(standard|prime)$")
    nightly_on: bool | None = None
    mode: str | None = Field(None, pattern="^(auto|manual|paused)$")      # the daily sign-in: by Lens · by hand · paused (no subscription)
    pin: str | None = Field(None, pattern=r"^\d{4,6}$")                     # the Fyers PIN for the automatic sign-in (sealed, never shown)
    clear_pin: bool = False


@app.post("/internal/admin/fyers/settings")
def fyers_settings(body: FyersSettingsIn, _=Depends(hp_admin)):
    lens_cb = r"^(https://[a-z0-9.-]+|http://(127\.0\.0\.1|localhost)(:\d+)?)/api/fyers/callback$"
    if body.redirect_uri is not None and body.redirect_uri != fy.FYERS_PAGE and not re.match(lens_cb, body.redirect_uri):
        raise HTTPException(422, f"The redirect address must be Fyers' page ({fy.FYERS_PAGE}) or https://<lens address>/api/fyers/callback")
    sets, args = [], []
    for k, v in (("app_id", body.app_id), ("redirect_uri", body.redirect_uri), ("plan", body.plan)):
        if v is not None:
            sets.append(f"{k} = %s"); args.append(v)
    if body.nightly_on is not None:
        sets.append("nightly_on = %s"); args.append(body.nightly_on)
    if body.secret:
        sets.append("secret_enc = %s"); args.append(fy.seal(body.secret))
    if body.mode is not None:
        sets += ["mode = %s", "auto_note = ''", "auto_at = NULL"]; args.append(body.mode)
    if body.pin:
        sets += ["pin_enc = %s", "auto_note = ''", "auto_at = NULL"]; args.append(fy.seal(body.pin))
    elif body.clear_pin:
        sets.append("pin_enc = ''")
    with pool.connection() as c:
        # another app (a new app ID, or a secret that differs from the saved one): the old app's day sign-in AND its 15-day sign-in no longer
        # belong to it (2026-12-14: the server kept the laptop app's 15-day sign-in after the production app was saved — the morning sign-in
        # failed). The same values saved again change nothing.
        cur = fy.settings(c)
        new_app = body.app_id is not None and body.app_id != cur["app_id"]
        new_secret = bool(body.secret) and (not cur["secret_enc"] or fy.unseal(cur["secret_enc"]) != body.secret)
        if new_app or new_secret:
            sets += ["token_enc = ''", "token_at = NULL", "token_bad = NULL", "refresh_enc = ''", "refresh_at = NULL", "profile = ''"]
            if not body.mode and not body.pin:
                sets += ["auto_note = ''", "auto_at = NULL"]
        if sets:
            c.execute(f"UPDATE fyers_settings SET {', '.join(sets)}, updated_at = now() WHERE id = 1", args)
    return {"ok": True, "new_app": bool(new_app or new_secret)}


@app.post("/internal/admin/fyers/check")
def fyers_check(_=Depends(hp_admin)):
    """Check connection (2026-12-14, owner: "need a validate button after login"): Fyers' profile (the sign-in) + one day candle of NIFTY
    (the data address) — 2 requests, logged like every call. Plain words back; a refused sign-in marks the token as expired."""
    with pool.connection() as c:
        s = fy.settings(c)
        if not s["token_enc"]:
            raise HTTPException(409, "Not connected — click Connect Fyers first")
        f = fy.Fyers(c)
        out = {"ok": False, "profile": "", "fyers_id": "", "data": False, "checked_at": datetime.now(fy.IST).isoformat()}
        try:
            prof = f.call("profile", "/api/v3/profile")
            d = (prof or {}).get("data") or {}
            if (prof or {}).get("s") != "ok" or not d:
                out["message"] = f"Fyers did not return the profile: {(prof or {}).get('message') or 'no answer'}"
                return out
            out["profile"], out["fyers_id"] = d.get("name") or "", d.get("fy_id") or ""
            c.execute("UPDATE fyers_settings SET profile = %s, token_bad = NULL WHERE id = 1", (out["profile"][:120],))
            today = datetime.now(fy.IST).date()
            j = f.call("history", "/data/history", {"symbol": "NSE:NIFTY50-INDEX", "resolution": "D", "date_format": 1, "cont_flag": 1,
                                                    "range_from": (today - timedelta(days=10)).isoformat(), "range_to": today.isoformat()}, symbol="NSE:NIFTY50-INDEX")
            rows = fy._candles(j)[1]
            out["data"] = bool(rows)
            out["ok"] = out["data"]
            out["message"] = (f"Working — signed in as {out['profile'] or out['fyers_id']}; market data answers ({len(rows)} day candles of NIFTY)"
                              if rows else f"Signed in as {out['profile'] or out['fyers_id']}, but the data address answered: {(j or {}).get('message') or 'no candles'}")
        except (fy.Offline, fy.QuotaWait) as e:                     # (Offline is a NotConnected: first)
            out["message"] = str(e)
        except fy.NotConnected as e:
            c.commit()
            out["message"] = f"Fyers refused the sign-in ({e}) — click Connect Fyers again"
        return out


@app.post("/internal/admin/fyers/connect")
def fyers_connect(who=Depends(hp_admin)):
    try:
        with pool.connection() as c:
            return {"url": fy.login_url(c, who)}
    except ValueError as e:
        raise HTTPException(409, str(e))


class LinkIn(Model):
    link: str = Field(max_length=6000)


@app.post("/internal/admin/fyers/code")
def fyers_code(body: LinkIn, _=Depends(hp_admin)):
    """the address pasted from Fyers' page after the sign-in (when the app's Redirect URL is Fyers' own page)"""
    try:
        with pool.connection() as c:
            fy.finish_from_link(c, body.link)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ok": True}


@app.post("/internal/admin/fyers/disconnect")
def fyers_disconnect(_=Depends(hp_admin)):
    with pool.connection() as c:
        c.execute("UPDATE fyers_settings SET token_enc = '', token_at = NULL, token_bad = NULL, updated_at = now() WHERE id = 1")
    return {"ok": True}


# Upstox (owner 2027-01-01): the third data vendor — one account for Lens; secrets sealed, never sent back
class UpstoxIn(Model):
    api_key: str | None = Field(None, max_length=100, pattern=r"^[A-Za-z0-9-]*$")
    api_secret: str | None = Field(None, max_length=200)
    redirect_uri: str | None = Field(None, max_length=300, pattern=r"^https?://[^\s]+$")
    year_token: str | None = Field(None, max_length=6000)
    fill_on: bool | None = None


def _upstox_view(c):
    """the Upstox tab: the account (never a secret), today's calls against the limits, the price check, its jobs"""
    o = _upstox.out(_upstox.row(c))
    o["usage"] = c.execute("SELECT count(*) AS calls, count(*) FILTER (WHERE status NOT IN (200, 429)) AS failed, count(*) FILTER (WHERE status = 429) AS limited, "
                           "COALESCE(round(avg(ms)), 0)::int AS avg_ms FROM upstox_calls WHERE at >= date_trunc('day', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE "
                           "'Asia/Kolkata'").fetchone()
    o["jobs"] = c.execute("SELECT id, kind, status, message, progress, created_at, ended_at FROM fyers_jobs WHERE kind LIKE 'upstox_%%' ORDER BY id DESC LIMIT 6").fetchall()
    return o


def _upstox_do(action, body, who):
    """settings · token (the 1-year one) · token-remove · connect (the daily sign-in's page) · link (the address pasted back) · check · remove"""
    with pool.connection() as c:
        try:
            if action == "settings":
                b = UpstoxIn(**body)
                if b.fill_on is not None:
                    c.execute("UPDATE upstox_settings SET fill_on = %s, updated_by = %s, updated_at = now() WHERE id = 1", (b.fill_on, who))
                if b.api_key or b.api_secret or b.redirect_uri:
                    if not (b.api_key or _upstox.row(c)["api_key"]):
                        raise ValueError("Give the API key")
                    _upstox.save_app(c, (b.api_key or "").strip(), (b.api_secret or "").strip(), (b.redirect_uri or "").strip(), who)
            elif action == "token":
                _upstox.save_year(c, UpstoxIn(**body).year_token or "", who)
                c.commit()
                _first_on(c, who)
            elif action == "token-remove":
                _upstox.drop_year(c, who)
            elif action == "connect":
                return _upstox.login_url(c)
            elif action == "link":
                _upstox.finish_from_link(c, LinkIn(**body).link, who)
                c.commit()
                _first_on(c, who)
            elif action == "check":
                _upstox.check(c)
            elif action == "remove":
                if _vendors.is_on(_upstox.row(c)):
                    _vendors.switch(c, "upstox", False, who, sure=bool(body.get("sure")))
                _upstox.remove(c, who)
            else:
                raise HTTPException(404, "Not found")
        except _vendors.Confirm as e:
            raise HTTPException(409, {"code": "confirm", "message": str(e)})
        except ValidationError as e:                             # (never its own text: it repeats what was typed)
            raise HTTPException(422, {"api_key": "The API key has letters, digits and - only", "redirect_uri": "The Redirect address must start with https://"}.get(
                str((e.errors()[0].get("loc") or ("",))[0]), "That value is not right — copy it again"))
        except ValueError as e:
            raise HTTPException(422, str(e))
        c.commit()
        return _upstox_view(c)


def _first_on(c, who):
    """a sign-in just given: checked at once (a token Upstox refuses is said now, not tomorrow morning); the first one switches the vendor on (one
    the admin switched off himself stays off)"""
    if _upstox.check(c) and not _vendors.is_on(_upstox.row(c)) and not _upstox.row(c)["mode_on"]:
        _vendors.switch(c, "upstox", True, who)


@app.get("/internal/admin/upstox")
def upstox_status(_=Depends(hp_admin)):
    with pool.connection() as c:
        return _upstox_view(c)


class UpstoxJobIn(Model):
    force: bool = False                                          # fill although the price check did not pass — the admin confirmed the warning


@app.post("/internal/admin/upstox/job/{kind}")
def upstox_job(kind: str, body: UpstoxJobIn, who=Depends(hp_admin)):
    """verify = compare with the stored prices · fill = the missing days (one data job at a time)"""
    if kind not in ("verify", "fill"):
        raise HTTPException(404, "Not found")
    with pool.connection() as c:
        if not _upstox.current(_upstox.row(c)):
            raise HTTPException(422, "Upstox is not signed in")
        if kind == "fill" and not body.force and not _upfill.passed(c):
            raise HTTPException(422, "Compare Upstox's prices with the stored ones first")
        if c.execute("SELECT 1 FROM fyers_jobs WHERE kind NOT IN ('depth', 'coverage', 'quality') AND status IN ('queued', 'running', 'waiting', 'paused')").fetchone():
            raise HTTPException(409, "One data job at a time — let the running one finish, or cancel it first")
        jid = c.execute("INSERT INTO fyers_jobs (kind, params, by_admin) VALUES (%s, %s, %s) RETURNING id",
                        ({"verify": "upstox_check", "fill": "upstox_fill"}[kind], json.dumps(body.model_dump()), who)).fetchone()["id"]
        return {"ok": True, "id": jid, **_upstox_view(c)}


@app.post("/internal/admin/upstox/{action}")
def upstox_admin(action: str, body: dict = Body(default={}), who=Depends(hp_admin)):
    return _upstox_do(action, body, who)


# the vendors together (owner 2027-01-01: "I need the switch for every data vendor in the Data login page")
class VendorIn(Model):
    on: bool | None = None
    main: bool | None = None
    sure: bool = False


def _vendor_do(vendor, b, who):
    with pool.connection() as c:
        try:
            if b.on is not None:
                said = _vendors.switch(c, vendor, b.on, who, b.sure)
            elif b.main:
                _vendors.set_main(c, vendor)
                said = f"{_vendors.NAME[vendor]} is the main vendor now"
            else:
                raise HTTPException(422, "Nothing to change")
        except _vendors.Confirm as e:
            raise HTTPException(409, {"code": "confirm", "message": str(e)})
        except ValueError as e:
            raise HTTPException(422, str(e))
        print(f"data vendors: {said} (by {who})", flush=True)
        return {"said": said, "vendors": _vendors.view(c)}


@app.get("/internal/admin/vendors")
def vendors_status(_=Depends(hp_admin)):
    with pool.connection() as c:
        return {"vendors": _vendors.view(c)}


@app.post("/internal/admin/vendors/{vendor}")
def vendors_admin(vendor: str, body: VendorIn, who=Depends(hp_admin)):
    return _vendor_do(vendor, body, who)


# ── Data login inside the Lens app (owner 2026-12-24: "the data login in the Lens app itself — in both places, admin and Lens … with the data of
# the admin … only the admin sees it in the side nav … I can give it to others"; the phone: Hyperplane's admin is not made for it). The SAME
# connection as Hyperplane's Lens admin (fyers_settings / dhan_settings): signing in at either place connects both. Permission "datalogin:view"
# (owner-level) — checked in current() for every /api/datalogin path. The record names the person: "<name> (Lens)".
def _fyers_login_view(c):
    st = fy.settings(c)
    return {"settings": {"app_id": st["app_id"], "secret_set": bool(st["secret_enc"]), "redirect_uri": st["redirect_uri"], "plan": st["plan"],
                         "connected": fy.token_valid(st), "token_at": st["token_at"], "token_bad": st["token_bad"], "profile": st["profile"],
                         "mode": st["mode"], "pin_set": bool(st["pin_enc"]), "refresh_set": bool(st["refresh_enc"]), "refresh_left": fy.refresh_left(st),
                         "auto_note": st["auto_note"], "auto_at": st["auto_at"]},
            "limits": {"per_sec": min(fy._CAP[1], int(fy.PLANS[st["plan"]]["per_sec"] * fy.SHARE))},
            "usage": fy.usage(c, st["plan"]), "fyers_page": fy.FYERS_PAGE}


def _dl_who(u):
    return f"{u['name']} (Lens)"[:120]


@app.get("/api/datalogin")
def datalogin(u=Depends(current)):
    with pool.connection() as c:
        return {"fyers": _fyers_login_view(c), "dhan": _dhan_view(c), "upstox": _upstox_view(c), "vendors": _vendors.view(c), "delta": _delta_view(c)}


# Delta Exchange (owner 2027-01-01): prices need no sign-in, so its card is the switch, the key check and what is stored; the console with the
# loads is Hyperplane ⚙ Admin → Lens admin → Delta Exchange
def _delta_view(c, full=False):
    v = _delta.console(c)
    if full:
        return v
    have = [x for x in v["scripts"] if x["sets"].get("fut")]
    return {"settings": v["settings"], "stored": len(have), "scripts": len(v["scripts"]), "upto": max((x["sets"]["fut"]["to"] for x in have), default=None),
            "job": next(({k: j[k] for k in ("id", "status", "progress", "message")} for j in v["jobs"] if j["status"] in ("queued", "running", "waiting", "paused")), None)}


class DeltaIn(Model):
    usd_inr: float | None = None
    on: bool | None = None
    daily_on: bool | None = None
    symbols: list[str] | None = Field(None, max_length=200)
    subs: list[str] | None = Field(None, max_length=3)
    data: list[str] | None = Field(None, max_length=2)


def _delta_do(action, body, who, full):
    with pool.connection() as c:
        try:
            _delta.act(c, action, body.model_dump(exclude_unset=True), who)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except LookupError:
            raise HTTPException(404, "Not found")
        c.commit()
        return _delta_view(c, full)


@app.get("/internal/admin/delta")
def delta_status(_=Depends(hp_admin)):
    with pool.connection() as c:
        return _delta_view(c, True)


@app.post("/internal/admin/delta/{action}")
def delta_admin(action: str, body: DeltaIn, who=Depends(hp_admin)):
    return _delta_do(action, body, who, True)


@app.post("/api/datalogin/delta/{action}")
def datalogin_delta(action: str, body: DeltaIn, u=Depends(current)):
    if action not in ("settings", "check"):
        raise HTTPException(404, "Not found")
    return _delta_do(action, body, _dl_who(u), False)


@app.post("/api/datalogin/vendor/{vendor}")
def datalogin_vendor(vendor: str, body: VendorIn, u=Depends(current)):
    """a vendor on / off, or the main one"""
    return _vendor_do(vendor, body, _dl_who(u))


@app.post("/api/datalogin/upstox/{action}")
def datalogin_upstox(action: str, body: dict = Body(default={}), u=Depends(current)):
    return _upstox_do(action, body, _dl_who(u))


@app.post("/api/datalogin/fyers/{action}")
def datalogin_fyers(action: str, body: dict = Body(default={}), u=Depends(current)):
    who = _dl_who(u)
    if action == "settings":
        fyers_settings(FyersSettingsIn(**body), who)
    elif action == "check":
        out = fyers_check(who)
        with pool.connection() as c:
            return {**_fyers_login_view(c), "check": out}
    elif action == "connect":
        return fyers_connect(who)
    elif action == "code":
        fyers_code(LinkIn(**body), who)
    elif action == "disconnect":
        fyers_disconnect(who)
    else:
        raise HTTPException(404, "Not found")
    with pool.connection() as c:
        return _fyers_login_view(c)


@app.post("/api/datalogin/dhan/{action}")
def datalogin_dhan(action: str, body: dict = Body(default={}), u=Depends(current)):
    who = _dl_who(u)
    if action == "settings":
        return dhan_settings(DhanIn(**body), who)
    if action == "check":
        return dhan_check(who)
    if action == "remove":
        return dhan_remove(who)
    raise HTTPException(404, "Not found")


class ConsentIn(Model):
    on: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    ref: str = Field("", max_length=200)
    note: str = Field("", max_length=1000)


@app.post("/internal/admin/fyers/consent")
def fyers_consent(body: ConsentIn, who=Depends(hp_admin)):
    if body.on and not body.ref.strip():
        raise HTTPException(422, "Give the reference of Fyers' written consent (email / letter)")
    with pool.connection() as c:
        c.execute("UPDATE fyers_settings SET consent_on = %s, consent_ref = %s, consent_note = %s, consent_by = %s, updated_at = now() WHERE id = 1",
                  (body.on, body.ref.strip(), body.note.strip(), who if body.on else ""))
    return {"ok": True}


class JobIn(Model):
    kind: str = Field(pattern="^(depth|coverage|quality|bulk|speed|update|delete|gap_scan|fut_fill)$")
    force: bool = False                                          # fut_fill: also a stretch the check could not confirm (the admin saw the warning)
    indices: list[str] = Field(default_factory=lambda: list(fy.BASE_INDICES), max_length=400)
    strikes: int = Field(20, ge=1, le=60)
    full_chain: bool = False
    spot: bool = True
    futures: bool = True
    options: bool = True
    minutes: int = Field(10, ge=1, le=30)
    start: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")       # download from this date (default: the first day Fyers has)
    sets: dict[str, dict[str, bool]] | None = None               # per index: spot / futures / weekly / monthly (the download table)
    spot_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")   # the index (and futures) from — default: the first day Fyers has
    opt_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")    # options from — default 1 Oct 2019
    end: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")         # up to this day — default: the last complete day
    starts: dict[str, dict[str, str]] | None = None             # per index {"spot" | "fut" | "weekly" | "monthly": date} (the console's "newer days")
    near_only: bool = False                                      # each option contract only while it is the nearest (no next week / month)
    # delete (the data console): which index ("all"), which data set ("all"), everything / before / after a date; "CLEAR" to clear everything
    idx: str | None = Field(None, pattern=r"^(all|[A-Z0-9&\-_]{1,30})$")
    pick: dict[str, list[str]] | None = None                    # "Up to date": {"symbols": [...]} or {"groups": [...]}, {"data": [...]}
    dataset: str | None = Field(None, pattern="^(all|spot|fut|weekly|monthly)$")
    scope: str | None = Field(None, pattern="^(all|before|after)$")
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    confirm: str = Field("", max_length=10)


@app.post("/internal/admin/fyers/jobs")
def fyers_job(body: JobIn, who=Depends(hp_admin)):
    if not body.indices or any(i not in fy.INDICES for i in body.indices):
        raise HTTPException(422, "Choose scripts from the list")
    if body.idx and body.idx != "all" and body.idx not in fy.INDICES:
        raise HTTPException(422, "No such script")
    if body.pick and (set(body.pick) - {"symbols", "groups", "data"} or any(x not in fy.INDICES for x in body.pick.get("symbols") or [])
                      or set(body.pick.get("groups") or []) - {"index", "fno", "spot"} or set(body.pick.get("data") or []) - {"spot", "futures", "options"}):
        raise HTTPException(422, "Wrong choice of scripts")
    today = datetime.now(fy.IST).date().isoformat()
    if any(v and v > today for v in (body.start, body.spot_from, body.opt_from)):
        raise HTTPException(422, "The start date is in the future")
    if body.end and (body.end > today or any(v and v > body.end for v in (body.spot_from, body.opt_from))):
        raise HTTPException(422, "The end date must be today or earlier, and after the start dates")
    if body.sets is not None and (any(i not in fy.INDICES or set(v) - {"spot", "futures", "weekly", "monthly"} for i, v in body.sets.items())
                                  or not any(any(v.values()) for v in body.sets.values())):
        raise HTTPException(422, "Tick at least one thing to download")
    if body.starts is not None and any(i not in fy.INDICES or set(v) - {"spot", "fut", "opt", "weekly", "monthly"} or any(not re.match(r"^\d{4}-\d{2}-\d{2}$", x) for x in v.values())
                                       for i, v in body.starts.items()):
        raise HTTPException(422, "Wrong start dates")
    if body.kind == "delete":
        if body.scope in ("before", "after") and not body.date:
            raise HTTPException(422, "Give the date")
        if (body.idx in (None, "all") and body.dataset in (None, "all") and (body.scope or "all") == "all") and body.confirm != "CLEAR":
            raise HTTPException(422, "Type CLEAR to clear everything")
    if body.kind == "depth" and "indices" not in body.model_fields_set:   # owner 2026-11-29: the depth of every script (stocks, futures, indices)
        body.indices = list(fy.INDICES)
    with pool.connection() as c:
        s = fy.settings(c)
        if body.kind == "fut_fill" and not (s.get("fut_holes") or []):
            raise HTTPException(422, "No missing futures days — check the gaps first")
        if body.kind in ("bulk", "speed", "update", "fut_fill") and not s["consent_on"]:
            raise HTTPException(409, "Record Fyers' written consent first (Compliance) — storing a copy of Fyers data needs it")
        if c.execute("SELECT 1 FROM fyers_jobs WHERE kind = %s AND status IN ('queued', 'running', 'waiting', 'paused')", (body.kind,)).fetchone():
            raise HTTPException(409, "This one is already queued or running — pause or cancel it first")
        if body.kind in ("bulk", "update", "delete", "speed", "gap_scan", "fut_fill") and c.execute(
                "SELECT 1 FROM fyers_jobs WHERE kind IN ('bulk', 'update', 'delete', 'speed', 'nightly', 'gap_scan', 'fut_fill', 'upstox_check', 'upstox_fill', 'dhan_scan', 'dhan_check', "
                "'dhan_fill') AND status IN ('queued', 'running', 'waiting', 'paused')").fetchone():
            raise HTTPException(409, "One data job at a time — let the running one finish, or cancel it first")
        jid = c.execute("INSERT INTO fyers_jobs (kind, params, by_admin) VALUES (%s, %s, %s) RETURNING id",
                        (body.kind, json.dumps(body.model_dump(exclude={"kind"})), who)).fetchone()["id"]
    return {"ok": True, "id": jid}


class JobAction(Model):
    action: str = Field(pattern="^(pause|resume|cancel|retry_failed)$")


@app.post("/internal/admin/fyers/jobs/{jid}")
def fyers_job_action(jid: int, body: JobAction, _=Depends(hp_admin)):
    err = None
    with pool.connection() as c:
        j = c.execute("SELECT status, kind FROM fyers_jobs WHERE id = %s FOR UPDATE", (jid,)).fetchone()
        if not j:
            err = HTTPException(404, "No such job")
        elif body.action == "pause" and j["status"] in ("queued", "running", "waiting"):
            c.execute("UPDATE fyers_jobs SET status = 'paused', message = 'Pausing…' WHERE id = %s", (jid,))
        elif body.action == "resume" and j["status"] in ("paused", "failed", "waiting"):
            c.execute("UPDATE fyers_jobs SET status = 'queued', message = '', wait_until = NULL WHERE id = %s", (jid,))
        elif body.action == "cancel" and j["status"] not in ("done", "cancelled"):
            c.execute("UPDATE fyers_jobs SET status = 'cancelled', message = 'Cancelled', ended_at = now() WHERE id = %s", (jid,))
        elif body.action == "retry_failed" and j["kind"] in ("bulk", "update", "nightly"):
            c.execute("UPDATE fyers_manifest SET status = 'pending', attempts = 0 WHERE status = 'failed'")
            if j["status"] in ("done", "failed"):
                c.execute("UPDATE fyers_jobs SET status = 'queued', message = '', ended_at = NULL WHERE id = %s", (jid,))
        else:
            err = HTTPException(409, f"Not possible while it is {j['status']}")
    if err:
        raise err
    return {"ok": True}


# ── Backtest engine — in the Lens app for every approved Lens user (owner 2026-11-21: "all the backtest features in the Lens app, not
# under the admin"; each person's runs and results are their own). Hyperplane's admin keeps only the control: building the data blocks.
from . import blocks as _blocks, lab as _lab                                 # noqa: E402
from .engine import indicators as _ind, lines as _lines, market as _market, optimise as _opt, sim as _sim, strategy as _strat, volsrc as _volsrc     # noqa: E402
from .engine import runner as _runner                                          # noqa: E402 (which machine: LENS_HOST)
from .engine import formulas as _fx                                            # noqa: E402 (the ready-made formulas, 2026-11-29)
from . import delta as _delta                                                  # noqa: E402 (Delta Exchange: data, costs, 2027-01-01)
from . import session as _session                                              # noqa: E402 (each market's hours: NSE · MCX, round 58)
from . import jobqueue as _jq                                                # noqa: E402 (the queue of searches, 2027-01-01)
from . import second as _second                                                # noqa: E402 (a second script for the research, 2026-12-16)

RUN_COLS = "id, name, status, message, progress, created_at, started_at, ended_at, ms, quant_id"
PER_USER_OPEN, ALL_OPEN = 3, 20


def _blocks_view(c=None):
    """what each index's backtest data holds — with its trading days (the builder's warm-up buffer) and whether newer downloads are still
    being added (owner 2026-11-24: "keep the Lens app and the data always in sync")"""
    sync = {}
    if c is not None:
        busy = c.execute("SELECT 1 FROM bt_runs WHERE kind = 'blocks' AND status IN ('queued', 'running')").fetchone()
        for r in c.execute("SELECT idx, max(updated_at) AS t FROM fyers_manifest WHERE status = 'done' GROUP BY idx").fetchall():
            sync[r["idx"]] = (r["t"], bool(busy))
    out = {}
    for k, v in _blocks.summaries().items():
        built = datetime.strptime(v["built_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=fy.IST) if v.get("built_at") else None
        newer, busy = sync.get(k, (None, False))
        ses = _session.of(k)                                      # round 58: each instrument's market and hours (NSE · MCX)
        out[k] = {"market": ses["kind"], "index": _volsrc.is_index(k), "name": (fy.INDICES.get(k) or {}).get("name", k), "open": ses["open"], "close": ses["close"],
                  "last_minute": ses["last"], "days": v["days"], "first": v["first"], "last": v["last"], "with_options": v["with_options"],
                  "with_futures": v.get("with_futures", 0),
                  "weekly": v.get("weekly", 0), "monthly": v.get("monthly", 0), "kinds": v.get("kinds"), "width": v.get("width", 25),
                  "opt_first": v.get("opt_first"), "opt_last": v.get("opt_last"), "dates": _blocks.trading_days(k),
                  **({"sub": (fy.INDICES.get(k) or {}).get("sub"), "unit": (fy.INDICES.get(k) or {}).get("unit"), "cost": _delta.cost_pct(k),
                      "cost_opt": _delta.cost_pct(k, True), "turnover": ((fy.INDICES.get(k) or {}).get("info") or {}).get("turnover"),
                      "margin": ((fy.INDICES.get(k) or {}).get("info") or {}).get("margin")} if ses is _session.DELTA else {}), "built_at": v.get("built_at"),
                  "behind": bool(newer and built and newer > built), "refreshing": busy}
        if _second.kind_of(k) == "index":                         # (2026-12-16: where its futures are complete — an indicator on its futures)
            fs = _second.span(k, "fut")
            if fs:
                out[k]["fut_first"], out[k]["fut_last"] = fs[0], fs[1]
    return out


@app.get("/api/bt/info")
def bt_info(u=Depends(current)):
    with udb(u) as c:
        lots = c.execute("SELECT idx, lot, unit FROM lot_sizes ORDER BY idx").fetchall()
        lim = _limits(c)
        view = _blocks_view(c)
    return {"data": view, "lots": lots, "sample": _strat.SAMPLE, "timeframes": list(_ind.TIMEFRAMES),
            "opt_limits": {"combos": lim["opt_max_combos"], "hours": lim["opt_max_hours"]},
            # (owner 2026-12-06: not Quantman's — never offered in the builder: strategy.NO_QUANTMAN)
            "catalogue": {k: {"params": v[0], "outputs": [o for o in v[1] if o not in _strat.NO_QUANTMAN], "choices": _ind.CHOICES.get(k, {}), "daily": k in _ind.DAILY}
                          for k, v in _ind.CATALOGUE.items()},
            # owner 2026-11-29: hundreds of ready-made formula indicators (engine/formulas.py) — the list only; POST /api/bt/formula builds one
            "formulas": [{k: f[k] for k in ("key", "name", "group", "about", "unit", "vol")} for f in _fx.library()]}


class FormulaIn(Model):
    key: str = Field(max_length=60)
    index: str = Field(max_length=30)
    taken: list[str] = Field(default_factory=list, max_length=2000)


@app.post("/api/bt/formula")
def bt_formula(body: FormulaIn, u=Depends(current)):
    """a ready-made formula as quant items for this script's market (its first minute: NSE 09:15 · MCX 09:00): its base indicators and the
    Math item, ids not in `taken`"""
    if body.index not in fy.INDICES:
        raise HTTPException(422, "No such script")
    f = _fx.by_key(_session.of(body.index)).get(body.key)
    if not f:
        raise HTTPException(404, "No such formula")
    pre = re.sub(r"[^A-Za-z0-9]+", "_", f["key"]).strip("_")[:24]
    items, math = _fx.build(f, f"fx_{pre}", body.taken, source="fut" if _session.is_delta(body.index) or (f["vol"] and _session.of(body.index) is _session.NSE
                            and fy.INDICES[body.index].get("grp") == "index") else "spot")
    return {"items": items + [math]}


# ── quant templates (owner 2026-12-10): CE buy / PE buy / Range selling × High frequency / Intraday / Swing, Default or Trained agent;
# "+ Add similar indicators" — worked out by the engine (bt_runs kind 'tpl', engine/tplmake.py on the Rust template maker) ──
class TplIn(Model):
    index: str = Field(pattern=r"^[A-Z0-9&\-_]{1,30}$")
    kind: str = Field(pattern="^(ce_buy|pe_buy|range_sell)$")
    style: str = Field(pattern="^(hf|intraday|swing)$")
    source: str = Field("default", pattern="^(default|agent)$")
    tf_same: int | None = Field(None, ge=50, le=100)                     # the timeframe rule (owner 2026-12-15): at least this % on one interval


class TplSuggestIn(Model):
    strategy: dict
    side: str = Field("entry", pattern="^(entry|exit)$")


def _tpl_start(c, u, job, name):
    _rate("tpl", u["id"], 60, 3600)
    if c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND " + _jq.OPEN_SQL, (u["id"],)).fetchone()["n"] >= PER_USER_OPEN:
        raise HTTPException(429, f"You already have {PER_USER_OPEN} jobs waiting or running — let one finish first")
    if c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"] >= ALL_OPEN:
        raise HTTPException(429, "Lens is busy right now — please try again in a minute")
    return c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('tpl', %s, %s, %s) RETURNING id",
                     (name, json.dumps(job), u["id"])).fetchone()["id"]


class SecondIn(Model):
    """a second script for the research (owner 2026-12-16): its symbol, its price lines (an index: spot, futures or both; a stock or a
    commodity: spot only) and the share of the quant's conditions (Entry, Exit, adjustments) that may read it, 0 – 40 %"""
    script: str = Field(pattern=r"^[A-Z0-9&\-_]{1,30}$")
    sources: list[str] = Field(["spot"], min_length=1, max_length=2)
    pct: int = Field(20, ge=0, le=40)


class AgentIn(Model):                                                # the LENS Agent (deep research, owner 2026-12-13)
    index: str = Field(pattern=r"^[A-Z0-9&\-_]{1,30}$")
    kind: str = Field(pattern="^(ce_buy|pe_buy|range_sell)$")
    style: str = Field(pattern="^(hf|intraday|swing)$")
    period_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    period_to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    priority: str = Field("better", pattern="^(better|trades|profit|drawdown|kelly|steady)$")
    max_trades: int | None = Field(None, ge=10, le=1_000_000)          # AROUND this many trades over the whole period (±10 %, at most ±20 %; blank = any)
    budget: int = Field(10_00_000, ge=1, le=50_00_00_000)
    math: bool = False                                                   # the genetic mutation may build Math formulas (default off)
    second: SecondIn | None = None                                       # a second script (owner 2026-12-16): a few conditions may read it
    lines: str = Field("both", pattern="^(both|spot|fut)$")             # the price lines it reads: the index, its future, or both (2026-12-31)


def _agent_limits(c):
    from .engine import agent as _ag
    lim = _limits(c)
    h = _runner.host()
    most, step = _ag.limits(h, lim["opt_max_combos"])
    return {"host": h, "min": _ag.MIN_TOTAL, "max": most, "step": step, "hours": float(lim["opt_max_hours"]),
            "disk_gb": (round(_ag.disk_free_gb(), 1) if _ag.disk_free_gb() is not None else None)}


@app.get("/api/agent/limits")
def agent_limits(u=Depends(current)):
    with udb(u) as c:
        return _agent_limits(c)


@app.post("/api/agent")
def agent_start(body: AgentIn, u=Depends(current)):
    """the LENS Agent: the template maker's starting quants, then the genetic mutation and optimization in steps (engine/agent.py)"""
    if body.index not in fy.INDICES:
        raise HTTPException(422, "No such script")
    if body.period_from >= body.period_to:
        raise HTTPException(422, "The period's start must be before its end")
    days = [str(d) for d in _blocks.trading_days(body.index)]
    if not days:
        raise HTTPException(422, f"No backtest data for {body.index}")
    if body.period_from < days[0] or body.period_to > days[-1]:
        raise HTTPException(422, f"Choose dates from {days[0]} to {days[-1]} (the stored data of {body.index})")
    if sum(1 for d in days if body.period_from <= d <= body.period_to) < 120:
        raise HTTPException(422, "Choose a longer period — the LENS Agent needs at least about 6 months of stored data")
    second, p_from, p_to = None, body.period_from, body.period_to
    if body.second:                                                 # the period cut to where the second script's data is complete
        try:
            second = _second.check(body.index, body.second.model_dump(), body.period_from, body.period_to)
        except _second.Bad as e:
            raise HTTPException(422, str(e))
        p_from, p_to = second["from"], second["to"]
    with udb(u) as c:
        L = _agent_limits(c)
        if not L["min"] <= body.budget <= L["max"]:
            where = "this server" if L["host"] == "server" else "this computer"
            raise HTTPException(422, f"The LENS Agent tests between {L['min']:,} and {L['max']:,} settings on {where} (the safety limit)")
        _rate("agent", str(u["id"]), 20, 3600)
        if c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"] >= ALL_OPEN:
            raise HTTPException(429, "Lens is busy right now — please try again in a minute")
        job = {"method": "agent", "index": body.index, "kind": body.kind, "style": body.style, "from": p_from, "to": p_to, **({"second": second} if second else {}),
               "priority": body.priority, "max_trades": body.max_trades, "budget": body.budget, "step_max": L["step"],
               "allow": {"remove": True, "add": True, "target": True, "ind": True, "math": body.math, "math_side": "both", "focus": "both"},
               "goals": ["smooth", "drawdown", "profit"], "target": "score", "knobs": [], "oos_pct": 30, "min_trades": 20, "only_better": True,
               "recent_pct": 20, "no_fade": True, "seconds": int(L["hours"] * 3600), "request": body.model_dump()}
        job["lines"] = _lines_of(body.lines, body.index, p_from, p_to)
        place = _jq.gate(c, u, PER_USER_OPEN)
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('optimise', %s, %s, %s) RETURNING id",
                        (f"LENS Agent: {body.index} {body.kind} {body.style}"[:80], json.dumps(job), u["id"])).fetchone()["id"]
    return {"ok": True, "id": rid, "queued": place}


@app.get("/api/tpl/options")
def tpl_options(index: str = Query("NIFTY", pattern=r"^[A-Z0-9&\-_]{1,30}$"), u=Depends(current)):
    from .engine import kb as _kb, tpl as _tp
    grp = (fy.INDICES.get(index) or {}).get("grp") or "index"
    with udb(u) as c:
        ev = {f"{k}|{st}": _kb.KB(c, u["id"], k, st, grp).evidence for k in _tp.KINDS for st in _tp.STYLES}
    return {"kinds": [{"key": k, "label": v, "about": _tp.KIND_ABOUT[k]} for k, v in _tp.KINDS.items()],
            "styles": [{"key": k, "label": v["label"], "about": v["about"]} for k, v in _tp.STYLES.items()],
            "sources": [{"key": k, "label": v} for k, v in _tp.SOURCES.items()], "evidence": ev}


@app.post("/api/tpl/make")
def tpl_make(body: TplIn, u=Depends(current)):
    if body.index not in fy.INDICES:
        raise HTTPException(422, "No such script")
    with udb(u) as c:
        # "different from my quants": the days this person's own quants on this instrument traded (their latest finished runs)
        days = c.execute("SELECT DISTINCT t ->> 'day' AS d FROM lens_quants q JOIN bt_runs r ON r.id = q.last_run_id AND r.status = 'done', "
                         "jsonb_array_elements(r.trades) t WHERE q.user_id = %s AND q.strategy ->> 'index' = %s", (u["id"], body.index)).fetchall()
        job = {"mode": "make", **body.model_dump(), "avoid_days": sorted(r["d"] for r in days if r["d"])}
        rid = _tpl_start(c, u, job, f"Template: {body.index} {body.kind} {body.style}")
    return {"run_id": rid}


@app.post("/api/tpl/suggest")
def tpl_suggest(body: TplSuggestIn, u=Depends(current)):
    s = body.strategy
    if len(json.dumps(s)) > 200_000:
        raise HTTPException(413, "The quant is too large")
    if (s.get("index") or "") not in fy.INDICES or not s.get("cases"):
        raise HTTPException(422, "Choose an instrument and add a case first")
    try:
        _strat.normalize(copy.deepcopy(s))
    except _strat.Invalid as e:
        raise HTTPException(422, str(e))
    with udb(u) as c:
        rid = _tpl_start(c, u, {"mode": "suggest", "index": s["index"], "strategy": s, "side": body.side}, f"Suggestions: {s['index']} {body.side}")
    return {"run_id": rid}


@app.get("/api/tpl/{rid}")
def tpl_get(rid: int, u=Depends(current)):
    with udb(u) as c:
        r = c.execute(f"SELECT {RUN_COLS}, result FROM bt_runs WHERE id = %s AND kind = 'tpl' AND user_id = %s", (rid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return r


@app.get("/api/bt/runs")
def bt_runs(u=Depends(current)):
    with udb(u) as c:
        return c.execute(f"SELECT {RUN_COLS}, result -> 'metrics' AS metrics, strategy ->> 'index' AS idx, strategy ->> 'from' AS d_from, "
                         "strategy ->> 'to' AS d_to FROM bt_runs WHERE kind = 'backtest' AND user_id = %s ORDER BY id DESC LIMIT 100", (u["id"],)).fetchall()


class BtRunIn(Model):
    name: str = Field("", max_length=80)
    strategy: dict


@app.post("/api/bt/runs")
def bt_new(body: BtRunIn, u=Depends(current)):
    _rate("bt-run", str(u["id"]), 60, 3600)
    if len(json.dumps(body.strategy)) > 200_000:
        raise HTTPException(422, "The strategy is too large")
    try:
        s = _strat.normalize(body.strategy)
    except _strat.Invalid as e:
        raise HTTPException(422, str(e))
    with udb(u) as c:
        mine = c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND " + _jq.OPEN_SQL, (u["id"],)).fetchone()["n"]
        if mine >= PER_USER_OPEN:
            raise HTTPException(429, f"You already have {PER_USER_OPEN} backtests waiting or running — let one finish first")
        if c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"] >= ALL_OPEN:
            raise HTTPException(429, "Lens is busy right now — please try again in a minute")
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('backtest', %s, %s, %s) RETURNING id",
                        (body.name or s["name"], json.dumps(body.strategy), u["id"])).fetchone()["id"]
    return {"ok": True, "id": rid}


@app.get("/api/bt/runs/{rid}")
def bt_run(rid: int, u=Depends(current)):
    with udb(u) as c:
        r = c.execute(f"SELECT {RUN_COLS}, strategy, result, trades FROM bt_runs WHERE id = %s AND kind = 'backtest' AND user_id = %s",
                      (rid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "No such backtest")
    return r


@app.get("/api/bt/runs/{rid}/trades/{no}")
def bt_trade_path(rid: int, no: int, u=Depends(current)):
    """one trade's profit minute by minute (the result page's trade chart), worked out again from the stored minutes"""
    with udb(u) as c:
        r = c.execute("SELECT strategy ->> 'index' AS idx, trades -> %s::int AS t FROM bt_runs WHERE id = %s AND kind = 'backtest' AND user_id = %s",
                      (no - 1, rid, u["id"])).fetchone()
    if not r or not r["t"] or r["t"].get("no") != no:
        raise HTTPException(404, "No such trade")
    if "xm" not in r["t"]:
        raise HTTPException(409, "This backtest is older than the trade charts — Copy and edit, then run it to see them")
    try:
        return _sim.trade_path(r["idx"], r["t"])
    except _market.NoData as e:
        raise HTTPException(409, str(e))


class BtAction(Model):
    action: str = Field(pattern="^(cancel|delete|resume|pause)$")


# owner 2026-12-05 ("a pause button for all the optimizations, restart from the pause"): the methods whose engine saves its place when paused
PAUSABLE = ("grid", "smart", "genmut", "smartauto", "corrfind")


@app.post("/api/bt/runs/{rid}")
def bt_action(rid: int, body: BtAction, u=Depends(current)):
    place = 0
    with udb(u) as c:
        if body.action == "cancel":
            n = c.execute("UPDATE bt_runs SET status = 'cancelled', message = CASE WHEN status = 'queued' AND started_at IS NULL THEN 'Removed from the queue before it started' "
                          "ELSE 'Cancelled' END, ended_at = now() WHERE id = %s AND user_id = %s "
                          "AND status IN ('queued', 'running', 'paused')", (rid, u["id"])).rowcount
        elif body.action == "pause":                              # the engine sees it within ~2 s, saves its place and ends as 'paused'
            n = c.execute("UPDATE bt_runs SET status = 'paused', message = CASE WHEN status = 'queued' THEN 'Paused while it waited' ELSE 'Pausing…' END WHERE id = %s AND user_id = %s AND kind = 'optimise' "
                          "AND status IN ('queued', 'running') AND strategy ->> 'method' = ANY(%s)", (rid, u["id"], list(PAUSABLE))).rowcount
        elif body.action == "resume":                             # owner 2026-11-26: an optimization stopped or failed carries on from where it was
            if not c.execute("SELECT 1 FROM bt_runs WHERE id = %s AND user_id = %s", (rid, u["id"])).fetchone():
                raise HTTPException(404, "Not found")           # ownership first, before reading anything of the run (2026-12-10)
            ck = c.execute("SELECT tested FROM opt_checkpoints WHERE run_id = %s", (rid,)).fetchone()
            if not c.execute("SELECT 1 FROM bt_runs WHERE id = %s AND user_id = %s AND kind = 'optimise' AND status IN ('failed', 'cancelled', 'paused')", (rid, u["id"])).fetchone():
                raise HTTPException(409, "Not possible now")
            place = _jq.gate(c, u, PER_USER_OPEN, skip=rid)
            pos = _jq.last_place(c, u["id"]) if place else None
            n = c.execute("UPDATE bt_runs SET status = 'queued', message = %s, started_at = NULL, ended_at = NULL, qpos = %s WHERE id = %s AND user_id = %s "
                          "AND kind = 'optimise' AND status IN ('failed', 'cancelled', 'paused')",
                          (f"Resuming from {ck['tested']:,} settings tested" if ck else "Starting again", pos, rid, u["id"])).rowcount
        else:
            n = c.execute("DELETE FROM bt_runs WHERE id = %s AND user_id = %s AND kind IN ('backtest', 'optimise', 'compres', 'pfdeep') "
                          "AND status NOT IN ('queued', 'running')",
                          (rid, u["id"])).rowcount
    if not n:
        raise HTTPException(409, "Not possible now")
    return {"ok": True, "queued": place}


# ── the queue of searches (owner 2027-01-01, app/jobqueue.py): one runs, the others wait and start by themselves ──
class QueueOrder(Model):
    ids: list[int] = Field(min_length=1, max_length=100)


@app.get("/api/queue")
def queue_view(u=Depends(current)):
    with udb(u) as c:
        return _jq.view(c, u["id"])


@app.get("/api/queue/count")
def queue_count(u=Depends(current)):
    with udb(u) as c:
        return _jq.counts(c, u["id"])


@app.get("/api/queue/done")
def queue_done(show: str = Query("all", pattern="^(all|better|none|stopped)$"), q: str = Query("", max_length=80), before: float | None = Query(None),
               limit: int = Query(20, ge=1, le=100), u=Depends(current)):
    with udb(u) as c:
        return _jq.done(c, u["id"], show, q.strip(), before, limit)


@app.post("/api/queue/order")
def queue_order(body: QueueOrder, u=Depends(current)):
    _rate("queue", str(u["id"]), 300, 3600)
    with udb(u) as c:
        _jq.order(c, u["id"], body.ids)
        return _jq.view(c, u["id"])


# ── the admin's control (Hyperplane ⚙ Admin → Lens admin → Fyers Data Lab → Backtest data): the data blocks and today's lot sizes ──
@app.get("/internal/admin/bt/info")
def bt_admin_info(_=Depends(hp_admin)):
    with pool.connection() as c:
        lots = c.execute("SELECT idx, lot, source, updated_at FROM lot_sizes ORDER BY idx").fetchall()
        builds = c.execute("SELECT id, status, message, progress, result, by_admin, created_at, ended_at, ms FROM bt_runs WHERE kind = 'blocks' "
                           "ORDER BY id DESC LIMIT 5").fetchall()
        usage = c.execute("SELECT count(*) AS runs, count(DISTINCT user_id) AS people, count(*) FILTER (WHERE status IN ('queued', 'running')) AS open "
                          "FROM bt_runs WHERE kind = 'backtest' AND created_at > now() - interval '7 days'").fetchone()
        limits = _limits(c)
        searches = c.execute("SELECT count(*) AS n, count(*) FILTER (WHERE status IN ('queued', 'running')) AS open FROM bt_runs WHERE kind = 'optimise' "
                             "AND created_at > now() - interval '7 days'").fetchone()
    return {"blocks": _blocks.summaries(), "lots": lots, "builds": builds, "usage": usage, "limits": limits, "searches": searches}


class LimitsIn(Model):
    opt_max_combos: int | None = Field(None, ge=100, le=_opt.GRID_MAX)
    opt_max_hours: float | None = Field(None, ge=0.25, le=72)
    dl_at_once: int | None = Field(None, ge=1, le=8)                      # Fyers pieces at once (shared limiter: never above 80 % of the plan)
    engine_workers: int | None = Field(None, ge=1, le=16)                 # backtests at once
    search_cores: int | None = Field(None, ge=1, le=32)                   # cores for one best-settings search
    profile: str | None = Field(None, pattern="^(server|local|custom)$")   # the admin's Local / Server switch


@app.post("/internal/admin/bt/limits")
def bt_limits(body: LimitsIn, who=Depends(hp_admin)):
    sets = {k: v for k, v in body.model_dump().items() if v is not None}
    if not sets:
        raise HTTPException(422, "Nothing to change")
    if _runner.host() != "server" and sets.get("profile") == "server":     # owner 2026-12-10: the laptop keeps Local (sized to itself)
        raise HTTPException(422, "This is a laptop / PC — it keeps Local. The server sets its own Server settings when Lens runs there.")
    if _runner.host() == "server":                            # owner 2026-11-26: production always runs the Server settings (the free server)
        if sets.get("profile") == "local":
            raise HTTPException(422, "This is the server — Local is for the laptop. The server keeps the Server settings.")
        words = {"dl_at_once": "downloads at once", "engine_workers": "backtests at once", "search_cores": "cores a search",
                 "opt_max_combos": "combinations", "opt_max_hours": "hours"}
        with pool.connection() as c:                           # (the Server settings follow the engine's own share: runner.server_limits)
            r = c.execute("SELECT machine FROM lens_limits WHERE id = 1").fetchone()
        lim = _runner.server_limits((r and r["machine"]) or {})
        over = [f"{sets[k]:g} {words[k]} (at most {v:g})" for k, v in lim.items() if k in sets and sets[k] > v]
        if over:
            raise HTTPException(422, f"This is the server — it keeps the Server settings: {', '.join(over)}")
    with pool.connection() as c:
        c.execute(f"UPDATE lens_limits SET {', '.join(f'{k} = %s' for k in sets)}, updated_by = %s, updated_at = now() WHERE id = 1", (*sets.values(), who))
    return {"ok": True}


class BlocksIn(Model):
    indices: list[str] = Field(default_factory=lambda: list(fy.INDICES), max_length=3)
    width: int = Field(25, ge=5, le=60)


@app.post("/internal/admin/bt/blocks")
def bt_blocks(body: BlocksIn, who=Depends(hp_admin)):
    if not body.indices or any(i not in fy.INDICES for i in body.indices):
        raise HTTPException(422, "Choose NIFTY, BANKNIFTY and / or SENSEX")
    with pool.connection() as c:
        if c.execute("SELECT 1 FROM bt_runs WHERE kind = 'blocks' AND status IN ('queued', 'running')").fetchone():
            raise HTTPException(409, "A data build is already running")
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, by_admin) VALUES ('blocks', 'Build data blocks', %s, %s) RETURNING id",
                        (body.model_dump_json(), who)).fetchone()["id"]
    return {"ok": True, "id": rid}


# ── Quants (saved backtest strategies) in folders, favourites, the dashboard, the account (owner 2026-11-21: "treat the app like Hyperplane —
# side nav with Dashboard and Quants; folders one level; create quant on top; the builder; the result page"). One quant = one id = one
# result (owner 2026-11-21): once it has run, its strategy never changes and it never runs again — "Copy and edit" makes a new quant. ──
QUANT_COLS = ("q.id, q.name, q.folder_id, f.name AS folder, q.favourite, q.rerun_pending, q.created_at, q.updated_at, q.strategy ->> 'index' AS idx, "
              "q.strategy ->> 'from' AS d_from, q.strategy ->> 'to' AS d_to, r.id AS run_id, r.status, r.progress, r.message, r.ended_at, "
              "r.result -> 'metrics' AS metrics, (SELECT count(*) FROM bt_runs o WHERE o.quant_id = q.id AND o.kind = 'optimise')::int AS optimizations, "
              "(SELECT count(*) FROM bt_runs o WHERE o.quant_id = q.id AND o.kind = 'optimise' AND o.starred)::int AS optimizations_starred, "
              # round 58: a commodity quant (its instrument an MCX commodity) — the Lens app's "Quant – Commodity" tab
              "coalesce((SELECT ls.grp = 'commodity' FROM lens_scripts ls WHERE ls.symbol = q.strategy ->> 'index'), false) AS commodity, "
              # 2027-01-01: a Delta Exchange quant — its own tab, never mixed with the MCX commodities (owner)
              "coalesce((SELECT ls.grp = 'delta' FROM lens_scripts ls WHERE ls.symbol = q.strategy ->> 'index'), false) AS delta")
QUANT_FROM = "FROM lens_quants q LEFT JOIN lens_folders f ON f.id = q.folder_id LEFT JOIN bt_runs r ON r.id = q.last_run_id"


def _quant(c, qid, uid):
    q = c.execute("SELECT * FROM lens_quants WHERE id = %s AND user_id = %s", (qid, uid)).fetchone()
    if not q:
        raise HTTPException(404, "No such quant")
    return q


def _folder_ok(c, fid, uid):
    if fid is not None and not c.execute("SELECT 1 FROM lens_folders WHERE id = %s AND user_id = %s", (fid, uid)).fetchone():
        raise HTTPException(422, "No such folder")


def _ratio(m):
    """profit ÷ worst fall — the risk-adjusted number the dashboard ranks by (a quant that made ₹1 L by risking ₹10 K beats one that
    made ₹2 L by risking ₹1 L)"""
    p, dd = float(m.get("profit") or 0), abs(float(m.get("max_drawdown") or 0))
    return round(p / max(dd, 1.0), 2)


def _grade(m):
    """strong · fair · fragile · losing — from the quant's own last run (owner 2026-12-15: "better intelligent stats", not raw counts)"""
    p, t, r = float(m.get("profit") or 0), int(m.get("trades") or 0), _ratio(m)
    if p <= 0:
        return "losing"
    if t < 30 or r < 1:
        return "fragile"                                   # too few trades to trust, or it risked more than it made
    return "strong" if r >= 3 and float(m.get("risk_per_trade") or 0) >= 1 else "fair"


def _thin(eq, n=60):
    if not eq:
        return []
    step = max(1, len(eq) // n)
    pts = [[k, float(v[1])] for k, v in enumerate(eq) if k % step == 0]
    if pts[-1][0] != len(eq) - 1:
        pts.append([len(eq) - 1, float(eq[-1][1])])
    return pts


@app.get("/api/dash")
def dash(u=Depends(current)):
    """the command centre (owner 2026-12-15: "the dashboard is just junk data — a proper dashboard with intelligent stats"): today's live
    P&L and what needs you, the quality of every quant (risk-adjusted), the best quants with their curves, research, the data in one line"""
    from . import inbox as _ib
    with udb(u) as c:
        q = c.execute("SELECT q.id, q.name, q.favourite, q.strategy->>'index' AS idx, r.result->'metrics' AS m, r.ended_at "
                      "FROM lens_quants q JOIN bt_runs r ON r.id = q.last_run_id AND r.status = 'done' WHERE q.user_id = %s", (u["id"],)).fetchall()
        total = c.execute("SELECT count(*) AS n FROM lens_quants WHERE user_id = %s", (u["id"],)).fetchone()["n"]
        running = c.execute("SELECT count(*) FILTER (WHERE kind = 'backtest') AS bt, count(*) FILTER (WHERE kind = 'optimise') AS opt FROM bt_runs "
                            "WHERE user_id = %s AND status IN ('queued', 'running')", (u["id"],)).fetchone()
        opts = c.execute("SELECT r.id, r.status, r.message, r.created_at, r.ended_at, r.quant_id, q.name, "
                         "coalesce((r.result->'summary'->>'tested_all')::numeric, (r.result->'summary'->>'tested')::numeric, 0)::bigint AS tested, "
                         "coalesce((r.result->'summary'->>'better')::numeric, 0)::bigint AS better "
                         "FROM bt_runs r LEFT JOIN lens_quants q ON q.id = r.quant_id WHERE r.user_id = %s AND r.kind = 'optimise' "
                         "AND r.created_at > now() - interval '30 days' ORDER BY r.id DESC", (u["id"],)).fetchall()
        act = c.execute("SELECT to_char(date_trunc('day', created_at AT TIME ZONE 'Asia/Kolkata'), 'YYYY-MM-DD') AS d, "
                        "count(*) FILTER (WHERE kind = 'backtest') AS bt, count(*) FILTER (WHERE kind = 'optimise') AS opt FROM bt_runs "
                        "WHERE user_id = %s AND created_at > now() - interval '30 days' GROUP BY 1 ORDER BY 1", (u["id"],)).fetchall()
        need = c.execute("SELECT id, cat, kind, sev, title, ref, updated_at FROM lens_inbox WHERE user_id = %s AND done_at IS NULL "
                         "AND sev IN ('warn', 'alert') ORDER BY (sev = 'alert') DESC, updated_at DESC LIMIT 6", (u["id"],)).fetchall()
        need_n = c.execute("SELECT count(*) AS n FROM lens_inbox WHERE user_id = %s AND done_at IS NULL AND sev IN ('warn', 'alert')",
                           (u["id"],)).fetchone()["n"]
        unread = c.execute("SELECT count(*) AS n FROM lens_inbox WHERE user_id = %s AND read_at IS NULL", (u["id"],)).fetchone()["n"]
        accs = c.execute("SELECT id, broker, client_id, label, status, sealed ? 'session' AS has_session, public FROM live_accounts WHERE user_id = %s",
                         (u["id"],)).fetchall()
        eq = {}
        rows = []
    for r in q:
        m = r["m"] or {}
        rows.append({"id": r["id"], "name": r["name"], "idx": r["idx"], "fav": r["favourite"], "profit": m.get("profit"), "dd": m.get("max_drawdown"),
                     "win": m.get("win_pct"), "kelly": m.get("risk_per_trade"), "sharpe": m.get("sharpe"), "trades": m.get("trades"),
                     "ratio": _ratio(m), "grade": _grade(m)})
    lead = sorted([x for x in rows if x["grade"] != "losing"], key=lambda x: (x["grade"] == "fragile", -x["ratio"]))[:6]   # strong / fair first
    if lead:
        with udb(u) as c:
            for r in c.execute("SELECT q.id, r.result->'equity' AS e FROM lens_quants q JOIN bt_runs r ON r.id = q.last_run_id WHERE q.id = ANY(%s)",
                               ([x["id"] for x in lead],)).fetchall():
                eq[r["id"]] = _thin(r["e"] or [])
    for x in lead:
        x["curve"] = eq.get(x["id"], [])
    grades = {g: sum(1 for x in rows if x["grade"] == g) for g in ("strong", "fair", "fragile", "losing")}
    from .live import accounts as _acm
    brokers = [{"id": a["id"], "name": f"{(a['broker'] or '').title()} {a['client_id'] or ''}".strip(), "signed": _acm.signed_today(dict(a, sealed={"session": 1} if a["has_session"] else {}))}
               for a in accs]
    live = None
    if u.get("live_on"):
        try:
            deps = deployments(u)["deployments"]
        except HTTPException:
            deps = []
        on = [d for d in deps if d["status"] in ("running", "paused", "stopping")]
        live = {"pnl": round(sum((d.get("pnl") or 0) for d in on), 2),
                "pnl_live": round(sum((d.get("pnl") or 0) for d in on if d["mode"] == "live" and not d.get("shadow")), 2),
                "pnl_paper": round(sum((d.get("pnl") or 0) for d in on if d["mode"] != "live" or d.get("shadow")), 2),
                "running": len(on), "open": sum((d.get("open") or 0) for d in on), "trades": sum((d.get("count") or 0) for d in on),
                "rows": [{k: d.get(k) for k in ("id", "name", "mode", "shadow", "status", "phase", "phase_text", "pnl", "open", "count", "idx", "broker", "error", "today")}
                         for d in sorted(on, key=lambda d: (d["mode"] != "live", -(abs(d.get("pnl") or 0))))][:8]}
    blocks = _blocks_view()
    main = [v.get("last") for k, v in blocks.items() if k in ("NIFTY", "BANKNIFTY", "SENSEX") and v.get("last")]
    return {"name": u["name"], "total": total, "run": len(rows), "grades": grades, "lead": lead,
            "profitable": sum(1 for x in rows if (x["profit"] or 0) > 0),
            "best_ratio": max((x["ratio"] for x in rows), default=None), "median_win": sorted(x["win"] or 0 for x in rows)[len(rows) // 2] if rows else None,
            "favourites": [x for x in sorted(rows, key=lambda x: -x["ratio"]) if x["fav"]][:6],
            "running": running, "need": need, "need_n": need_n, "unread": unread, "brokers": brokers, "live": live,
            "research": {"done": sum(1 for o in opts if o["status"] == "done"), "failed": sum(1 for o in opts if o["status"] == "failed"),
                         "running": running["opt"], "tested": sum(int(o["tested"] or 0) for o in opts),
                         "better": sum(1 for o in opts if (o["better"] or 0) > 0), "recent": opts[:6]},
            "activity": act, "data": {"scripts": len(blocks), "last": max(main) if main else None,
                                      "indices": {k: blocks[k].get("last") for k in ("NIFTY", "BANKNIFTY", "SENSEX") if k in blocks}}}


class FolderIn(Model):
    name: str = Field(min_length=1, max_length=60)


# ── Lens Live: broker accounts (owner 2026-12-09: "enter those details in Lens … not in the chat") — each person's own; secrets sealed and
# never sent back (live/accounts.py) ──
from .live import accounts as _acc                                             # noqa: E402


class BrokerIn(Model):
    broker: str = Field(..., max_length=20)
    label: str = Field("", max_length=60)
    values: dict[str, str | None] = Field(default_factory=dict)
    clear: list[str] = Field(default_factory=list, max_length=10)


class BrokerEdit(Model):
    label: str | None = Field(None, max_length=60)
    values: dict[str, str | None] = Field(default_factory=dict)
    clear: list[str] = Field(default_factory=list, max_length=10)
    delete: bool = False


@app.get("/api/brokers")
def brokers(u=Depends(current)):
    with udb(u) as c:
        rows = c.execute("SELECT * FROM live_accounts WHERE user_id = %s ORDER BY id", (u["id"],)).fetchall()
    return {"forms": _acc.forms(), "accounts": [_acc.out(r) for r in rows if r["broker"] in _acc.FORMS], "server_ip": os.environ.get("LENS_PUBLIC_IP") or None}


@app.post("/api/brokers")
def broker_new(body: BrokerIn, u=Depends(current)):
    _rate("broker", str(u["id"]), 30, 3600)
    try:
        cid, public, sealed = _acc.check(body.broker, body.values)
    except _acc.Bad as e:
        raise HTTPException(422, str(e))
    with udb(u) as c:
        if c.execute("SELECT count(*) AS n FROM live_accounts WHERE user_id = %s", (u["id"],)).fetchone()["n"] >= _acc.MAX_ACCOUNTS:
            raise HTTPException(429, f"{_acc.MAX_ACCOUNTS} broker accounts at most")
        r = c.execute("INSERT INTO live_accounts (user_id, broker, label, client_id, public, sealed) VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb) "
                      "ON CONFLICT (user_id, broker, client_id) DO NOTHING RETURNING *",
                      (u["id"], body.broker, body.label, cid, _acc.to_json(public), _acc.to_json(sealed))).fetchone()
    if not r:
        raise HTTPException(409, "This account is already saved — edit it instead")
    return _acc.out(r)


@app.post("/api/brokers/{aid}")
def broker_edit(aid: int, body: BrokerEdit, u=Depends(current)):
    _rate("broker", str(u["id"]), 30, 3600)
    with udb(u) as c:
        old = c.execute("SELECT * FROM live_accounts WHERE id = %s AND user_id = %s", (aid, u["id"])).fetchone()
        if not old:
            raise HTTPException(404, "Not found")
        if body.delete:
            # 2026-12-14: the account's live deployments stop with it, and its order log is kept (live_orders.account_id → NULL); the live
            # service sees the row gone within 2 s and sends nothing more for it (paper.guard_accounts)
            deps = [r["id"] for r in c.execute("UPDATE live_deployments SET status = 'stopped', stopped_at = now(), updated_at = now(), "
                                                "note = 'its broker account was removed' WHERE account_id = %s AND user_id = %s AND mode = 'live' "
                                                "AND status IN ('running', 'paused', 'stopping') RETURNING id", (aid, u["id"])).fetchall()]
            # 2026-12-27 (case 80097: the live service was down that moment, so nobody said it): what they still hold is named here
            for r in c.execute("SELECT id, name, held FROM live_deployments WHERE id = ANY(%s) AND NOT coalesce((settings->>'shadow')::boolean, false)", (deps,)).fetchall():
                from .live import notify as _nt
                left = [f"{x['qty']} × {x['tsym']}" for x in (r["held"] or {}).get("legs") or [] if int(x.get("qty") or 0) > 0]
                if not left and _nt.entered_open(c, r["id"], datetime.now(fy.IST).date()):
                    left = ["(maybe) the trade it entered today"]
                if left:
                    _nt.left_behind(r["id"], r["name"], u["id"], left)
            _order_log(c, aid, "removed", {"broker": old["broker"], "client_id": old["client_id"], "stopped_deployments": deps})
            c.execute("DELETE FROM live_accounts WHERE id = %s AND user_id = %s", (aid, u["id"]))
            return {"ok": True, "stopped": len(deps)}
        req = {f[0] for f in _acc.FORMS[old["broker"]]["fields"] if f[3]}
        old = dict(old, sealed={k: v for k, v in old["sealed"].items() if k not in body.clear or k in req})   # an optional secret can be removed
        try:
            cid, public, sealed = _acc.check(old["broker"], body.values, old)
        except _acc.Bad as e:
            raise HTTPException(422, str(e))
        if (old["public"] or {}).get("halted"):                  # 2026-12-14: an edit (a new secret …) never lifts "Stop all orders"
            public = {**public, "halted": old["public"]["halted"]}
        if cid != old["client_id"] and c.execute("SELECT 1 FROM live_accounts WHERE user_id = %s AND broker = %s AND client_id = %s AND id <> %s",
                                                 (u["id"], old["broker"], cid, aid)).fetchone():
            raise HTTPException(409, "Another saved account has this ID")
        r = c.execute("UPDATE live_accounts SET label = %s, client_id = %s, public = %s::jsonb, sealed = %s::jsonb, updated_at = now() "
                      "WHERE id = %s AND user_id = %s RETURNING *",
                      (old["label"] if body.label is None else body.label, cid, _acc.to_json(public), _acc.to_json(sealed), aid, u["id"])).fetchone()
    return _acc.out(r)


def _own_account(c, aid, u):
    r = c.execute("SELECT * FROM live_accounts WHERE id = %s AND user_id = %s", (aid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    if r["broker"] not in ORDER_BROKERS:
        raise HTTPException(422, "This account does not place orders")
    return r


def _not_halted(r):
    """2026-12-14: while "Stop all orders" is on (pressed, or set by a Lens safety limit) no route sends an order for this account."""
    h = (r.get("public") or {}).get("halted")
    if h:
        why = h.get("why") if isinstance(h, dict) else str(h)
        raise HTTPException(409, f"Orders are stopped for this account ({why}). Press Resume orders first.")


def _order_log(c, aid, kind, detail, tag=None, oid=None, dep=None):
    c.execute("INSERT INTO live_orders (day, account_id, dep_id, kind, tag, oid, detail) SELECT CASE WHEN (SELECT broker FROM live_accounts WHERE id = %s) = 'delta' "
              "THEN ((now() AT TIME ZONE 'Asia/Kolkata') + interval '390 minutes')::date ELSE (now() AT TIME ZONE 'Asia/Kolkata')::date END, %s, %s, %s, %s, %s, %s::jsonb",
              (aid, aid, dep, kind, tag, oid, json.dumps(detail, default=str)))


@app.post("/api/brokers/{aid}/connect")
def broker_connect(aid: int, u=Depends(current)):
    """sign in now (Shoonya: user id + password + the TOTP, no browser) and read the funds — nothing is ordered"""
    _rate("broker_login", str(aid), 6, 3600)                     # (a broker locks an account after a few wrong sign-ins)
    from .live.brokers.base import BrokerError
    with udb(u) as c:
        row = _own_account(c, aid, u)
        n = _acc.broker_of(row)
        if row["broker"] in ("flattrade", "shoonya"):             # their sign-in is the broker's own page: it comes back to the callback below
            if "api_key" not in (row["sealed"] or {}):
                raise HTTPException(422, "Save the API key / secret code first")
            return {"url": n.auth_url()}
        try:
            who = n.login()
            funds = n.funds()
        except BrokerError as e:
            n.token = None
            _acc.keep_session(c, aid, n, note=f"Sign-in failed: {e}"[:300])
            _order_log(c, aid, "connect", {"ok": False, "why": str(e)})
            c.commit()
            raise HTTPException(422, f"{row['broker'].title()} refused the sign-in: {e}")
        _acc.keep_session(c, aid, n, who, note="")
        _order_log(c, aid, "connect", {"ok": True, "name": who.get("name")})
        r = c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone()
    return {"account": _acc.out(r), "name": who.get("name"), "funds": funds}


class BrokerCodeIn(BaseModel):
    text: str = Field(min_length=4, max_length=2000)


@app.post("/api/brokers/{aid}/code")
def broker_code(aid: int, body: BrokerCodeIn, u=Depends(current)):
    """owner 2026-12-11 ("if the post back is refused, let me paste the token or the whole address there itself"): the address the broker's
    sign-in page ended on (…?code=…), or the code alone → the day's session, exactly as the callback does"""
    import re
    from .live.brokers.base import BrokerError
    _rate("broker_login", str(aid), 6, 3600)
    t = body.text.strip()
    m = re.search(r"[?&#](?:code|request_code|auth_code)=([^&#\s]+)", t)
    code = urllib.parse.unquote(m.group(1)) if m else t
    if not re.fullmatch(r"[A-Za-z0-9._~\-]{8,400}", code):
        raise HTTPException(422, "Paste the whole address the broker's page ended on (it holds code=…), or the code alone")
    with udb(u) as c:
        row = _own_account(c, aid, u)
        if row["broker"] not in ("flattrade", "shoonya"):
            raise HTTPException(422, "This broker signs in with Connect")
        n = _acc.broker_of(row)
        try:
            who = n.exchange(code)
        except BrokerError as e:
            _acc.keep_session(c, aid, n, note=f"Sign-in failed: {e}"[:300])
            _order_log(c, aid, "connect", {"ok": False, "why": str(e), "how": "pasted"})
            c.commit()
            raise HTTPException(422, f"{row['broker'].title()} refused the code: {e} (a code works once and only for a few minutes — Connect again)")
        _acc.keep_session(c, aid, n, who)
        _order_log(c, aid, "connect", {"ok": True, "name": who.get("name"), "how": "pasted"})
    return {"ok": True, "name": who.get("name")}


@app.get("/api/brokers/shoonya/postback")                         # the address the owner registered at Shoonya (11 Dec): the same
@app.get("/api/brokers/shoonya/callback")
def shoonya_callback(request: Request, code: str = Query("", max_length=400), client: str = Query("", max_length=40),
                     same: int = Query(0, ge=0, le=1)):
    """Shoonya's Redirect URL (OAuth since April 2026): https://<Lens>/api/brokers/shoonya/callback?code=… — the same way as Flattrade's"""
    return _broker_callback("shoonya", request, code, client, same)


@app.get("/api/brokers/flattrade/callback")
def flattrade_callback(request: Request, code: str = Query("", max_length=400), client: str = Query("", max_length=40),
                       same: int = Query(0, ge=0, le=1)):
    return _broker_callback("flattrade", request, code, client, same)


def _broker_callback(broker, request, code, client, same):
    """Flattrade's Redirect URL (owner 2026-12-11): https://<Lens>/api/brokers/flattrade/callback?code=…&client=… — the signed-in person's
    Flattrade account with that client id gets the day's token; then back to the Brokers page.
    The Lens cookie is SameSite=Strict, so the browser leaves it off the redirect coming from Flattrade's site ("Please sign in", 11 Dec):
    the first answer is a tiny Lens page that opens the same address again from Lens itself (same=1) — that request carries the cookie.
    (A meta refresh: the page's CSP allows no inline script.) The sign-in rule stays strict."""
    from fastapi.responses import HTMLResponse, RedirectResponse
    from html import escape
    from urllib.parse import urlencode
    from .live.brokers.base import BrokerError
    try:
        u = current(request)
    except HTTPException:
        if same:
            return HTMLResponse("<!doctype html><meta charset=utf-8><title>Lens</title><p style='font:15px system-ui;margin:40px'>Lens is not "
                                "signed in in this browser. Open Lens from Hyperplane (⚙ Admin → Lens admin → Open Lens), then press Connect "
                                "on Brokers again.</p>", 401)
        # the same address it came to (callback or postback)
        again = request.url.path + "?" + urlencode({"code": code, "client": client, "same": 1})
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta http-equiv=refresh content=\"0;url={escape(again)}\"><title>Lens</title>"
                            f"<p style='font:15px system-ui;margin:40px'>Finishing the broker sign-in … <a href=\"{escape(again)}\">continue</a></p>",
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    if not code:
        return RedirectResponse(f"/brokers?{broker}=no-code", 303)
    with pool.connection() as c:
        row = c.execute("SELECT * FROM live_accounts WHERE user_id = %s AND broker = %s AND (upper(client_id) = upper(%s) "
                        "OR upper(coalesce(public->>'vendor_code', '')) = upper(%s) OR %s = '') ORDER BY id LIMIT 1",
                        (u["id"], broker, client, client, client)).fetchone()
        if not row and broker == "shoonya":                       # Shoonya's return may name the client differently: the person's account
            row = c.execute("SELECT * FROM live_accounts WHERE user_id = %s AND broker = 'shoonya' ORDER BY id LIMIT 1", (u["id"],)).fetchone()
        if not row:
            return RedirectResponse(f"/brokers?{broker}=no-account", 303)
        n = _acc.broker_of(row)
        try:
            who = n.exchange(code)
        except BrokerError as e:
            _acc.keep_session(c, row["id"], n, note=f"Sign-in failed: {e}"[:300])
            _order_log(c, row["id"], "connect", {"ok": False, "why": str(e)})
            return RedirectResponse(f"/brokers?{broker}=failed", 303)
        _acc.keep_session(c, row["id"], n, who)
        _order_log(c, row["id"], "connect", {"ok": True, "name": who.get("name")})
    return RedirectResponse(f"/brokers?{broker}=ok", 303)


@app.post("/api/brokers/{aid}/test-order")
def broker_test_order(aid: int, u=Depends(current)):
    """owner 2026-12-11 ("I want to test placing the order in Shoonya"): a REAL order that cannot fill — buy 1 lot of a cheap NIFTY option (in the
    evening a Crude Oil option on MCX) of the nearest expiry at half its last price — read back from the order book, then cancelled at once. Every step is returned and logged."""
    _rate("broker_test", str(aid), 10, 3600)
    from .live.brokers.base import BrokerError, Contract, round_tick
    import time as _t
    steps = []

    def step(ok, text):
        steps.append({"ok": ok, "text": text})

    with udb(u) as c:
        row = _own_account(c, aid, u)
        _not_halted(row)
        n = _acc.broker_of(row)
        col = "shoonya" if row["broker"] == "shoonya" else "flattrade"
        if row["broker"] == "delta":                              # one Bitcoin contract far below the price, placed and cancelled
            t = _delta_test(c, n, lambda *a: None, lambda d, tag=None, oid=None: _order_log(c, aid, "test", d, tag, oid), lambda: False)
            out, _ = t.run(["never"])
            return {"ok": out == "done" and all(s_["ok"] is not False for s_ in t.steps), "steps": [{"ok": s_["ok"] is not False, "text": s_["text"]} for s_ in t.steps]}
        try:
            if not n.token:
                who = n.login()
                _acc.keep_session(c, aid, n, who)
                step(True, f"Signed in as {who.get('name') or row['client_id']}")
            else:
                step(True, "Using today's session")
            # NSE open → a NIFTY option; NSE closed but MCX open (the evening) → a Crude Oil option on MCX (2026-12-11, owner: "MCX is running —
            # test Shoonya now"); the cheapest one with a live price on MCX (its lot is 100 barrels), as before on NIFTY
            from .live import hours as _hours
            if _hours.in_session("NSE"):
                und, kind, lo, hi = "NIFTY", "OPT", 2.0, 30.0
            elif _hours.in_session("MCX"):
                und, kind, lo, hi = "CRUDEOIL", "MOPT", 1.0, 1e9
            else:
                raise HTTPException(422, "The markets are closed — the test order needs a live price (NSE 09:15 – 15:30, MCX 09:00 – 23:55)")
            snap = _live(f"/snapshot?kind={kind}&q={und}&limit=2000").get("rows") or []
            day = datetime.now(fy.IST).date()
            exp = min((r["label"].split(" ")[1:3] for r in snap if r["label"].startswith(und + " ")), default=None,
                      key=lambda x: datetime.strptime(" ".join(x) + f" {day.year}", "%d %b %Y"))
            cands = [r for r in snap if r["label"].startswith(und + " ") and exp and r["label"].split(" ")[1:3] == exp and r.get("merged")
                     and lo <= r["merged"]["ltp"] <= hi and r["label"].endswith(" CE")]
            if not cands:
                raise HTTPException(422, f"No {und} option with a live price right now — are the price feeds connected?")
            pick = max(cands, key=lambda r: r["merged"]["ltp"]) if und == "NIFTY" else min(cands, key=lambda r: r["merged"]["ltp"])
            _, dd, mon, strike, cp = pick["label"].split(" ")
            inst = c.execute("SELECT * FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) AND underlying = %s AND kind = 'OPT' "
                             "AND to_char(expiry, 'DD Mon') = %s AND abs(strike - %s) < 0.01 AND cp = %s", (und, f"{dd} {mon}", float(strike), cp)).fetchone()
            if not inst or not inst.get(col) or not inst["ok"]:
                raise HTTPException(422, f"{pick['label']} has no checked {row['broker'].title()} symbol in today's instrument map")
            ltp = float(pick["merged"]["ltp"])
            px = max(0.05, round_tick(ltp * 0.5, float(inst["tick"] or 0.05), up=False))
            con = Contract(exch=inst["exch"], tsym=inst[col], lot=int(inst["noren_lot"] or inst["lot"]) if inst["exch"] == "MCX" else int(inst["lot"]),
                           tick=float(inst["tick"] or 0.05))                # MCX: the broker's own lot, as the live orders use (execute.contract)
            tag = f"LENS-TEST-{int(_t.time())}"
            step(True, f"Chosen: {pick['label']} ({inst[col]}), last price ₹{ltp:,.2f} — a buy limit at ₹{px:,.2f} for 1 lot ({con.lot}), which cannot fill")
            oid = n.place(con, "B", con.lot, "LMT", px, product="M", tag=tag)     # NRML: brokers refuse a direct MIS option buy (Flattrade, MCX)
            _order_log(c, aid, "test", {"step": "placed", "tsym": con.tsym, "price": px, "qty": con.lot}, tag, oid)
            step(True, f"Order placed — {row['broker'].title()} order number {oid}")
            _t.sleep(1.0)
            st = next((o for o in n.orders() if o.oid == oid), None)
            step(st is not None, f"In the order book: {st.status if st else 'not found'}" + (f" — {st.reason}" if st and st.reason else "")
                 + (f" (filled {st.filled})" if st and st.filled else ""))
            if st and st.status == "open":
                n.cancel(oid)
                _t.sleep(1.0)
                st2 = next((o for o in n.orders() if o.oid == oid), None)
                step(bool(st2 and st2.status == "cancelled"), f"Cancelled: {st2.status if st2 else 'not found'}")
                _order_log(c, aid, "test", {"step": "cancelled", "status": st2.status if st2 else None}, tag, oid)
            _acc.keep_session(c, aid, n)
        except BrokerError as e:
            step(False, f"{row['broker'].title()} said: {e}")
            _order_log(c, aid, "test", {"step": "refused", "why": str(e)})
            _acc.keep_session(c, aid, n, note=str(e)[:300])
    return {"ok": all(s_["ok"] for s_ in steps), "steps": steps}


def _delta_test(c, n, save, log, stopped):
    from .live import deltatest as dt
    r = c.execute("SELECT tick_fut, unit FROM lens_scripts WHERE symbol = %s", (dt.SYM,)).fetchone() or {}
    return dt.DeltaTest(n, float(r.get("tick_fut") or 0.5), float(r.get("unit") or 0.085), save, log, stopped)


class LiveTestIn(Model):
    parts: list[str] = Field(default_factory=lambda: ["read"], max_length=7)
    trips: int = Field(1, ge=1, le=3)
    confirm: str = Field("", max_length=20)
    market: Literal["NIFTY", "CRUDEOILM"] = "NIFTY"              # the complete test only


def _ft_rows(c, row, und):
    """the option rows the complete test chooses from ([] = no live prices now)"""
    from .live import fulltest as ft
    insts = c.execute("SELECT * FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) AND underlying = %s AND kind = 'OPT' AND ok", (und,)).fetchall()
    try:
        snap = _live(f"/snapshot?kind={ft.MARKETS[und]['kind']}&q={und}&limit=6000").get("rows") or []
    except HTTPException:
        snap = []
    return ft.rows_of(insts, snap, und, "shoonya" if row["broker"] == "shoonya" else "flattrade", datetime.now(fy.IST).date())


def _ft_held(c, aid):
    """the lot the complete test bought to keep over the night and has not sold yet"""
    r = c.execute("SELECT id, summary->'hold' AS hold FROM live_checks WHERE account_id = %s AND summary ? 'hold' AND NOT summary ? 'hold_done' ORDER BY id DESC LIMIT 1", (aid,)).fetchone()
    return {**r["hold"], "check": r["id"]} if r else None


def _lt_contract(c, row, lo, hi):
    """the cheapest-to-risk busy contract for the Live test: a NIFTY option of the nearest expiry, price × lot within lo … hi, a fresh live
    price (≤ 10 s old), the broker's own symbol checked in today's instrument map; the busiest = the dearest within the cap (nearest the money)"""
    from .live.brokers.base import Contract
    from .live.brokercheck import MIN_PX
    col = "shoonya" if row["broker"] == "shoonya" else "flattrade"
    day = datetime.now(fy.IST).date()
    insts = c.execute("SELECT * FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) AND underlying = 'NIFTY' AND kind = 'OPT' "
                      "AND ok AND expiry >= %s", (day,)).fetchall()
    if not insts:
        raise RuntimeError("Today's instrument map has no NIFTY options — it is built each morning before 09:00")
    exp = min(r["expiry"] for r in insts)
    by = {(float(r["strike"]), r["cp"]): r for r in insts if r["expiry"] == exp and r.get(col)}
    snap = _live("/snapshot?kind=OPT&q=NIFTY&limit=6000").get("rows") or []
    tag = exp.strftime("%d %b")
    cands = []
    for r in snap:
        parts = r["label"].split(" ")
        if len(parts) != 5 or parts[0] != "NIFTY" or " ".join(parts[1:3]) != tag:
            continue
        m = r.get("merged") or {}
        inst = by.get((float(parts[3]), parts[4]))
        if not inst or m.get("ltp") is None or (m.get("age") or 99) > 10:
            continue
        lot = int(inst["lot"])
        if m["ltp"] >= MIN_PX and lo <= m["ltp"] * lot <= hi:
            cands.append((m["ltp"], r["label"], inst, (m.get("age") or 99) <= 3))
    if not cands:
        raise RuntimeError(f"No NIFTY {tag} option with a fresh live price between ₹{lo:,.0f} and ₹{hi:,.0f} a lot — are the price feeds running?")
    # a contract trading right now first (2026-12-14: NIFTY 26300 CE had a 9-second-old price when picked and none a moment later — "No
    # live price"), then the dearest within the cap (nearest the money)
    ltp, label, inst, _ = max(cands, key=lambda x: (x[3], x[0]))
    return Contract(exch=inst["exch"], tsym=inst[col], lot=int(inst["lot"]), tick=float(inst["tick"] or 0.05),
                    freeze=inst.get("freeze_qty"), label=label), label


def _lt_ltp(con, kind="OPT"):
    """the contract's live price now (lens-live's merged feed), None when older than 10 s or not streamed"""
    try:
        rows = _live(f"/snapshot?kind={kind}&q={urllib.parse.quote(con.label)}&limit=5").get("rows") or []
    except Exception:                                                # noqa: BLE001
        return None
    m = next(((r.get("merged") or {}) for r in rows if r["label"] == con.label), {})
    return m.get("ltp") if m.get("ltp") is not None and (m.get("age") or 99) <= 10 else None


@app.get("/api/brokers/{aid}/livetest/needs")
def broker_livetest_needs(aid: int, market: Literal["NIFTY", "CRUDEOILM"] = "NIFTY", u=Depends(current)):
    """owner 2026-12-31 ("mention how much capital I need to test"): the money every part of the complete test needs right now (the broker's own margin calculator),
    and what the account has. Only reads"""
    _rate("broker_needs", str(aid), 60, 3600)
    from .live import fulltest as ft
    from .live import hours as _hours
    from .live.brokercheck import LiveTest
    m = ft.MARKETS[market]
    with udb(u) as c:
        row = _own_account(c, aid, u)
        signed, held = _acc.signed_today(row), _ft_held(c, aid)
        opened = _hours.in_session(m["mkt"])
        rows = _ft_rows(c, row, market) if opened else []
        busy = c.execute("SELECT count(*) AS n FROM live_deployments WHERE account_id = %s AND mode = 'live' AND status IN ('running', 'paused')", (aid,)).fetchone()["n"]
    n = _acc.broker_of(row) if signed else None
    parts, have = {k: {"need": v, "how": "typical", "legs": []} for k, v in m["typical"].items()}, None
    if n:
        try:
            have = LiveTest(n).funds()[1]
        except Exception:                                            # noqa: BLE001 — said on the page as "not read"
            have = None
    if rows:
        parts = {k: v for k, v in ft.needs(n, market, ft.choose(rows, market)).items()}
    return {"market": market, "name": m["name"], "open": opened, "prices": bool(rows), "signed": bool(signed), "have": have, "parts": parts, "running": busy,
            "held": {"label": held["row"]["label"], "day": held["day"], "market": held["und"], "ready": held["day"] < datetime.now(fy.IST).date().isoformat()} if held else None}


def _ft_run(cid, aid, parts, und):
    """the complete test in the background; every line kept as it happens"""
    from .live import fulltest as ft
    save, stopped, log = _lt_tools(cid, aid)
    t = None
    try:
        with pool.connection() as c:
            row = c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone()
            held = _ft_held(c, aid) if "finish" in parts else None
            if held:
                und = held["und"]
            rows = _ft_rows(c, row, und)
        n, pick = _acc.broker_of(row), ft.choose(rows, und)
        kind = ft.MARKETS[und]["kind"]
        t = ft.FullTest(n, row, und, pick, held=held, ltp=lambda con: _lt_ltp(con, kind), save=save, log=log, stopped=stopped, algo=(row["public"] or {}).get("algo_id") or "")
        out, summ = t.run(parts, ft.needs(n, und, pick))
        if held and not t.held(held["tsym"]):                        # sold (by the test, or by hand before): not offered again
            with pool.connection() as c:
                c.execute("UPDATE live_checks SET summary = summary || '{\"hold_done\": true}'::jsonb WHERE id = %s", (held["check"],))
        save(t.steps, out, summ)
    except Exception as e:                                           # noqa: BLE001 — the page must always see the end
        steps = (t.steps if t else []) + [{"case": "END", "ok": False, "at": time.strftime("%H:%M:%S"), "text": f"The test broke off: {type(e).__name__}: {e}"}]
        hold = {"hold": t.hold} if t and t.hold else {}
        save(steps, "failed", {**(t.summary() if t else {"passed": 0, "failed": 1, "notes": 0}), **hold})


def _lt_tools(cid, aid):
    """→ (save, stopped, log) of a running test"""
    def save(steps, status=None, summary=None):
        with pool.connection() as c:
            c.execute("UPDATE live_checks SET steps = %s::jsonb, updated_at = now(), status = coalesce(%s, status), summary = coalesce(%s::jsonb, summary), "
                      "ended_at = CASE WHEN %s::text IS NULL THEN ended_at ELSE now() END WHERE id = %s",
                      (json.dumps(steps), status, json.dumps(summary) if summary else None, status, cid))

    def stopped():
        with pool.connection() as c:
            return bool(c.execute("SELECT stop FROM live_checks WHERE id = %s", (cid,)).fetchone()["stop"])

    def log(detail, tag=None, oid=None):
        with pool.connection() as c:
            _order_log(c, aid, "check", detail, tag, oid)
    return save, stopped, log


def _lt_run(cid, aid, parts, trips):
    from .live import brokercheck as bc
    from .live.brokercheck import CAP_RS

    save, stopped, log = _lt_tools(cid, aid)
    t = None
    try:
        with pool.connection() as c:
            row = c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone()
        n = _acc.broker_of(row)
        if row["broker"] == "delta":
            with pool.connection() as c:
                t = _delta_test(c, n, save, log, stopped)
            out, summ = t.run(parts, trips)
            return save(t.steps, out, summ)

        def contract(hi=CAP_RS):
            with pool.connection() as c:
                try:
                    return _lt_contract(c, row, 100.0, hi)
                except RuntimeError as e:
                    raise bc.Stopped(str(e))
        t = bc.LiveTest(n, contract, _lt_ltp, save, log, stopped, algo=(row["public"] or {}).get("algo_id") or "")
        out, summ = t.run(parts, trips)
        save(t.steps, out, summ)
    except Exception as e:                                           # noqa: BLE001 — the page must always see the end
        steps = (t.steps if t else []) + [{"case": "END", "ok": False, "at": time.strftime("%H:%M:%S"), "text": f"The test broke off: {type(e).__name__}: {e}"}]
        save(steps, "failed", t.summary() if t else {"passed": 0, "failed": 1, "notes": 0})


@app.post("/api/brokers/{aid}/livetest")
def broker_livetest(aid: int, body: LiveTestIn, u=Depends(current)):
    """owner 2026-12-13 ("bring this as the Live test button in the broker section … for every broker"): the complete live test of an account
    (live/brokercheck.py) — read · orders that cannot fill · real round trips — runs in the background; the page follows GET …/livetest"""
    _rate("broker_livetest", str(aid), 20, 3600)           # (refused tries count too, and an overnight lot must stay sellable)
    from .live import fulltest as ft
    from .live import hours as _hours
    full = [p for p in ft.PARTS if p in body.parts]
    parts = [p for p in ("read", "never") if p in body.parts] + full if full else [p for p in ("read", "never", "real") if p in body.parts]
    mkt = ft.MARKETS[body.market]["mkt"] if full else "NSE"
    import threading
    with udb(u) as c:
        row = _own_account(c, aid, u)
        if not _acc.signed_today(row):
            raise HTTPException(422, "Sign in first (Connect or Auto login) — the test uses today's session")
        if "never" in parts or "real" in parts:
            _not_halted(row)
        if ("real" in parts or full) and body.confirm.strip().upper() != "REAL":
            raise HTTPException(422, "Type REAL to allow the real buy-and-sell trips")
        if full and row["broker"] == "delta":
            raise HTTPException(422, "The complete test is for Shoonya and Flattrade — use Live test for Delta Exchange")
        if full:
            _not_halted(row)
            held = _ft_held(c, aid)
            if "finish" in full:
                if not held:
                    raise HTTPException(422, "No overnight test position is waiting")
                if held["day"] >= datetime.now(fy.IST).date().isoformat():
                    raise HTTPException(422, "Finish the overnight test on the next market day — it was bought today")
                mkt = ft.MARKETS[held["und"]]["mkt"]
                if len(full) > 1:
                    raise HTTPException(422, "Finish the overnight test first, then start the other parts")
            elif "hold" in full and held:
                raise HTTPException(409, "An overnight test position is still held — finish it first")
            left = _hours.left(mkt)
            if not left:
                raise HTTPException(422, "The market is closed — NIFTY 09:15 – 15:30, Crude Oil Mini 09:00 – 23:55")
            if left < (180 if full in (["hold"], ["finish"]) else 900):
                raise HTTPException(422, "Too close to the end of the session — these parts need about 15 minutes" if full not in (["hold"], ["finish"]) else
                                    "Too close to the end of the session — start at least 3 minutes before it")
        elif ("never" in parts or "real" in parts) and row["broker"] != "delta" and not _hours.in_session("NSE"):
            raise HTTPException(422, "The order parts need the market open (NSE 09:15 – 15:30) — the test uses a NIFTY option. Reading alone works any time.")
        if c.execute("SELECT 1 FROM live_checks WHERE account_id = %s AND status = 'running'", (aid,)).fetchone():
            raise HTTPException(409, "A Live test of this account is already running")
        cid = c.execute("INSERT INTO live_checks (account_id, parts, trips) VALUES (%s, %s, %s) RETURNING id", (aid, parts, body.trips)).fetchone()["id"]
    if full:
        threading.Thread(target=_ft_run, args=(cid, aid, parts, body.market), daemon=True).start()
    else:
        threading.Thread(target=_lt_run, args=(cid, aid, parts, body.trips), daemon=True).start()
    return {"id": cid}


@app.get("/api/brokers/{aid}/livetest")
def broker_livetest_get(aid: int, u=Depends(current)):
    """the newest Live test of the account (None before the first)"""
    with udb(u) as c:
        _own_account(c, aid, u)
        r = c.execute("SELECT id, parts, trips, status, steps, summary, started_at, ended_at FROM live_checks WHERE account_id = %s ORDER BY id DESC LIMIT 1",
                      (aid,)).fetchone()
    return {"test": r}


@app.post("/api/brokers/{aid}/livetest/stop")
def broker_livetest_stop(aid: int, u=Depends(current)):
    """Stop: the test ends after its current step (a real trip held at that moment is sold first)"""
    with udb(u) as c:
        _own_account(c, aid, u)
        n = c.execute("UPDATE live_checks SET stop = true WHERE account_id = %s AND status = 'running'", (aid,)).rowcount
    return {"stopping": bool(n)}


@app.post("/api/brokers/{aid}/autologin")
def broker_autologin(aid: int, u=Depends(current)):
    """owner 2026-12-12 ("one click login on the Brokers page — it just triggers the auto login"): lens-login signs the account in on the broker's
    own page with its saved password + TOTP key, now; every step comes back in words"""
    import urllib.error
    import urllib.request
    _rate("broker_login", str(aid), 6, 3600)
    with udb(u) as c:
        row = _own_account(c, aid, u)
        if row["broker"] not in ("shoonya", "flattrade"):
            raise HTTPException(422, "Automatic sign-in is for Shoonya and Flattrade")
        if "password" not in (row["sealed"] or {}) or "totp_secret" not in (row["sealed"] or {}):
            raise HTTPException(422, "Save the password and the TOTP key first (Edit) — Lens needs them to sign in by itself")
    try:
        rq = urllib.request.Request(os.environ.get("LENS_LOGIN_URL", "http://lens-login:8020") + f"/login/{aid}", data=b"", method="POST")
        with urllib.request.urlopen(rq, timeout=150) as f:
            return json.loads(f.read())
    except (urllib.error.URLError, TimeoutError, OSError):
        raise HTTPException(503, "The automatic sign-in service (lens-login) is not running — on the server: docker compose up -d lens-login")


def _funds_line(word, f):
    """the money a segment has → one line. 2026-12-15 (owner: "I added ₹500 two hours back, Lens still shows ₹500"): Shoonya / Flattrade
    (Noren) keep the money added today apart from the morning's cash — "payin" — until the next day; the line shows what can be used now:
    the opening cash + added today − the margin in use (as the live test reads it, brokercheck.funds)"""
    if f is None:
        return None
    if f.get("err"):
        return {"ok": True, "text": f"{word} funds: not available ({f['err'][:80]})"}
    if f.get("cash") is None:
        return {"ok": True, "text": f"{word} funds read"}

    def num(k):
        try:
            return float(f.get(k) or 0)
        except (TypeError, ValueError):
            return 0.0
    cash, pin, used = num("cash"), num("payin"), num("marginused")
    how = f"opening cash ₹{cash:,.2f}" + (f" + added today ₹{pin:,.2f}" if pin else "") + (f" − margin in use ₹{used:,.2f}" if used else "")
    return {"ok": True, "text": f"{word} funds: ₹{cash + pin - used:,.2f} available" + (f" ({how})" if pin or used else "")}


@app.post("/api/brokers/{aid}/validate")
def broker_validate(aid: int, u=Depends(current)):
    """owner 2026-12-12 ("a validate button — check the connection is properly established"): the saved session asked for the funds / limits
    (read-only, nothing ordered); refused → the account is marked not signed in"""
    from .live.brokers.base import BrokerError, SessionExpired
    _rate("broker_validate", str(aid), 30, 3600)
    with udb(u) as c:
        row = _own_account(c, aid, u)
        if "session" not in (row["sealed"] or {}) and row["broker"] != "delta":
            return {"ok": False, "steps": [{"ok": False, "text": "No session saved — press Connect or Auto login"}]}
        n = _acc.broker_of(row)
        t0 = time.time()
        try:
            funds = n.funds()
        except SessionExpired as e:
            _acc.keep_session(c, aid, n, note=f"The session no longer works: {e}"[:300])
            return {"ok": False, "steps": [{"ok": False, "text": f"The session no longer works ({e}) — press Connect or Auto login"}]}
        except BrokerError as e:
            return {"ok": False, "steps": [{"ok": False, "text": f"{row['broker'].title()} answered: {e}"}]}
        ms = int((time.time() - t0) * 1000)
        today = _acc.signed_today(row)
        if row["broker"] == "delta":                              # (the answer itself is the proof: its key has no daily end)
            _acc.keep_session(c, aid, n)
            _order_log(c, aid, "validate", {"ok": True, "ms": ms})
            return {"ok": True, "steps": [{"ok": True, "text": f"The key works — Delta Exchange answered in {ms} ms"}, _funds_line("Wallet", {"cash": funds["cash"]})]}
        try:                                                     # owner 2026-12-14: the NSE and the commodity money side by side
            com = n.funds(seg="COM")
        except TypeError:                                        # a broker without segments
            com = None
        except BrokerError as e:
            com = {"err": str(e)}

        steps = [{"ok": True, "text": f"The session works — {row['broker'].title()} answered in {ms} ms"},
                 _funds_line("NSE", funds)] + ([_funds_line("Commodity (MCX)", com)] if com is not None else []) + [
                 {"ok": today, "text": "Signed in today" if today else "Signed in on an earlier day — it may stop working any time today: sign in again"}]
        _order_log(c, aid, "validate", {"ok": True, "ms": ms})
    return {"ok": today, "steps": steps}


@app.post("/api/brokers/{aid}/logout")
def broker_logout(aid: int, u=Depends(current)):
    """the session ended at the broker and removed from Lens (its live deployments then cannot order until it signs in again)"""
    from .live.brokers.base import BrokerError
    _rate("broker_login", str(aid), 6, 3600)
    with udb(u) as c:
        row = _own_account(c, aid, u)
        n = _acc.broker_of(row)
        said = "Logged out at the broker" if n.token else "No session was open — nothing to end at the broker"
        if n.token:
            try:
                n.logout()
            except BrokerError as e:
                said = f"The broker answered: {e} — the session is removed from Lens anyway"
        n.token = None
        _acc.keep_session(c, aid, n, note="Logged out")
        c.execute("UPDATE live_accounts SET status = 'saved' WHERE id = %s", (aid,))
        live = c.execute("SELECT count(*) AS n FROM live_deployments WHERE account_id = %s AND mode = 'live' AND status IN ('running', 'paused')", (aid,)).fetchone()["n"]
        _order_log(c, aid, "logout", {})
    return {"ok": True, "steps": [{"ok": True, "text": said}] + ([{"ok": False, "text": f"{live} live deployment(s) on this account cannot order until it signs in again"}] if live else [])}


class HaltIn(BaseModel):
    on: bool
    confirm: str = Field("", max_length=20)


@app.post("/api/brokers/{aid}/halt")
def broker_halt(aid: int, body: HaltIn, u=Depends(current)):
    """2026-12-14 (owner: "need proper control on every workflow"): Stop all orders — the live service sends NO new order and no modify for
    this account within ~2 s (open entry orders cancelled; resting stop losses stay at the broker), kept through restarts and sign-ins, until
    Resume orders (type RESUME). Lens also sets it by itself on a safety limit (refusals in a row, orders a minute / day, the session ended)."""
    with udb(u) as c:
        acc = _own_account(c, aid, u)
        if body.on:
            c.execute("UPDATE live_accounts SET public = public || %s::jsonb WHERE id = %s",
                      (json.dumps({"halted": {"why": "you pressed Stop all orders", "at": datetime.now(fy.IST).isoformat(timespec="seconds")}}), aid))
            _order_log(c, aid, "halt", {"by": "owner"})
        else:
            if body.confirm.strip().upper() != "RESUME":
                raise HTTPException(422, "Type RESUME to confirm — Lens will send orders for this account again")
            c.execute("UPDATE live_accounts SET public = public - 'halted' WHERE id = %s", (aid,))
            _order_log(c, aid, "resume", {"by": "owner"})
    return {"ok": True, "halted": body.on, "broker": acc["broker"]}


class SquareOffIn(BaseModel):
    confirm: str = Field(max_length=20)


@app.post("/api/brokers/{aid}/squareoff")
def broker_squareoff(aid: int, body: SquareOffIn, u=Depends(current)):
    """owner 2026-12-12 ("broker-wise square off"): every running / paused live deployment on this account is stopped — the live service exits
    what each holds within ~2 s and cancels its resting stops. Only Lens's own positions; anything traded by hand stays the owner's."""
    if body.confirm.strip().upper() != "SQUARE OFF":
        raise HTTPException(422, "Type SQUARE OFF to confirm")
    _rate("squareoff", str(aid), 20, 3600)
    with udb(u) as c:
        acc = _own_account(c, aid, u)
        rows = c.execute("UPDATE live_deployments SET status = 'stopping', updated_at = now() WHERE account_id = %s AND user_id = %s "
                         "AND mode = 'live' AND status IN ('running', 'paused') RETURNING id", (aid, u["id"])).fetchall()
        day = _today("BTCUSD" if acc["broker"] == "delta" else None)
        for r in rows:
            c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'stop', %s::jsonb)", (r["id"], day, json.dumps({"by": "square off"})))
        _order_log(c, aid, "squareoff", {"deployments": [r["id"] for r in rows]})
    return {"ok": True, "stopped": len(rows), "broker": acc["broker"], "halted": bool((acc.get("public") or {}).get("halted"))}


def _signed_broker(c, row):
    n = _acc.broker_of(row)
    if not n.token:
        raise HTTPException(422, f"{row['broker'].title()} is not signed in in Lens — sign in (Brokers → Connect), or check the broker's own app")
    return n


@app.get("/api/brokers/{aid}/open")
def broker_open(aid: int, u=Depends(current)):
    """owner 2026-12-14 ("check how many are there, then ask me to close all"): what the account holds and has working at the BROKER now — read
    from the broker's own position and order books (also what Lens did not place), plus Lens's deployments still running on it"""
    _rate("broker_open", str(aid), 120, 3600)
    from .live import flatten
    from .live.brokers.base import BrokerError
    with udb(u) as c:
        row = _own_account(c, aid, u)
        n = _signed_broker(c, row)
        try:
            got = flatten.look(n)
        except BrokerError as e:
            raise HTTPException(502, f"{row['broker'].title()} could not be read: {e}")
        deps = c.execute("SELECT id, name, status FROM live_deployments WHERE account_id = %s AND user_id = %s AND mode = 'live' "
                         "AND status IN ('running', 'paused', 'stopping') ORDER BY id", (aid, u["id"])).fetchall()
    return {**got, "deployments": deps, "halted": bool((row.get("public") or {}).get("halted")), "broker": row["broker"],
            "client": row["client_id"], "at": datetime.now(fy.IST).isoformat(timespec="seconds")}


class CloseAllIn(Model):
    confirm: str = Field(max_length=20)


@app.post("/api/brokers/{aid}/closeall")
def broker_closeall(aid: int, body: CloseAllIn, u=Depends(current)):
    """Close everything at the broker (type CLOSE ALL): 1. every live deployment on the account is stopped and the account held (Stop all
    orders) so nothing else sends orders for it; 2. every open order at the broker cancelled and every position closed with limit orders,
    bounded, the positions read before every round (flatten.close_all); 3. what is still open, in words. The account STAYS held until Resume."""
    if body.confirm.strip().upper() != "CLOSE ALL":
        raise HTTPException(422, "Type CLOSE ALL to confirm")
    _rate("closeall", str(aid), 10, 3600)
    from .live import flatten
    import time as _t
    with udb(u) as c:
        row = _own_account(c, aid, u)
        n = _signed_broker(c, row)
        day = _today("BTCUSD" if row["broker"] == "delta" else None)
        deps = c.execute("UPDATE live_deployments SET status = 'stopping', updated_at = now() WHERE account_id = %s AND user_id = %s "
                         "AND mode = 'live' AND status IN ('running', 'paused') RETURNING id", (aid, u["id"])).fetchall()
        for r in deps:
            c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'stop', %s::jsonb)", (r["id"], day, json.dumps({"by": "close all"})))
        c.execute("UPDATE live_accounts SET public = public || %s::jsonb WHERE id = %s",
                  (json.dumps({"halted": {"why": "you pressed Close everything at the broker", "at": datetime.now(fy.IST).isoformat(timespec="seconds")}}), aid))
        _order_log(c, aid, "closeall", {"by": "owner", "deployments": [r["id"] for r in deps]})
    _t.sleep(3.0)                                                # the live service sees the hold within 2 s: from here only this sends orders

    def freeze_of(tsym):
        if row["broker"] == "delta":
            return None
        with udb(u) as c2:
            col = "shoonya" if row["broker"] == "shoonya" else "flattrade"
            x = c2.execute(f"SELECT exch, lot, noren_lot, freeze_qty FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) AND {col} = %s",
                           (tsym,)).fetchone()
        if not x:
            return None
        from .live.orders import per_order, freeze_units          # the most per order: whole lots below the freeze, in the broker's units
        return per_order(int(x["noren_lot"] or x["lot"] or 1) if x["exch"] == "MCX" else int(x["lot"] or 1), freeze_units(x))

    def log(ok, text, kw):
        try:
            with udb(u) as c3:
                _order_log(c3, aid, "closeall", {"ok": ok, "text": text, **{k: v for k, v in kw.items() if k != "oid"}}, None, kw.get("oid"))
        except Exception:                                        # noqa: BLE001 — the log never stops the closing
            pass
    res = flatten.close_all(n, freeze_of=freeze_of, log=log)
    with udb(u) as c:
        _acc.keep_session(c, aid, n)
    return {**res, "stopped": len(deps), "halted": True, "broker": row["broker"]}


@app.get("/api/brokers/{aid}/orders")
def broker_orders(aid: int, u=Depends(current)):
    with udb(u) as c:
        _own_account(c, aid, u)
        rows = c.execute("SELECT id, dep_id, at, kind, tag, oid, detail FROM live_orders WHERE account_id = %s ORDER BY id DESC LIMIT 300", (aid,)).fetchall()
    return {"orders": rows}


@app.get("/api/folders")
def folders(u=Depends(current)):
    with udb(u) as c:
        return c.execute("SELECT f.id, f.name, (SELECT count(*) FROM lens_quants q WHERE q.folder_id = f.id) AS quants FROM lens_folders f "
                         "WHERE f.user_id = %s ORDER BY f.name", (u["id"],)).fetchall()


@app.post("/api/folders")
def folder_new(body: FolderIn, u=Depends(current)):
    _rate("folder", str(u["id"]), 60, 3600)
    with udb(u) as c:
        if c.execute("SELECT count(*) AS n FROM lens_folders WHERE user_id = %s", (u["id"],)).fetchone()["n"] >= 100:
            raise HTTPException(429, "100 folders at most")
        r = c.execute("INSERT INTO lens_folders (user_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING id", (u["id"], body.name)).fetchone()
    if not r:
        raise HTTPException(409, "You already have a folder with that name")
    return {"ok": True, "id": r["id"]}


class FolderEdit(Model):
    name: str | None = Field(None, min_length=1, max_length=60)
    delete: bool = False


@app.post("/api/folders/{fid}")
def folder_edit(fid: int, body: FolderEdit, u=Depends(current)):
    with udb(u) as c:
        _folder_ok(c, fid, u["id"])
        if body.delete:                                           # its quants stay, outside any folder
            c.execute("DELETE FROM lens_folders WHERE id = %s AND user_id = %s", (fid, u["id"]))
        elif body.name:
            try:
                c.execute("UPDATE lens_folders SET name = %s WHERE id = %s AND user_id = %s", (body.name, fid, u["id"]))
            except Exception:                                     # noqa: BLE001 — the unique name
                raise HTTPException(409, "You already have a folder with that name")
    return {"ok": True}


@app.get("/api/quants")
def quants(u=Depends(current)):
    with udb(u) as c:
        return c.execute(f"SELECT {QUANT_COLS} {QUANT_FROM} WHERE q.user_id = %s ORDER BY q.updated_at DESC", (u["id"],)).fetchall()


class QuantIn(Model):
    name: str = Field(min_length=1, max_length=80)
    folder_id: int | None = None
    strategy: dict
    run: bool = False
    fit_dates: bool = False                                      # a sweep's winner: its start moved to the earliest day its warm-up allows


EXP_WORDS = {"current_week": "current-week options", "next_week": "next-week options", "current_month": "current-month options", "next_month": "next-month options"}


def date_window(s):
    """the dates a quant may use (owner 2026-11-24: "never a date range outside the data I have, and always keep a buffer for the
    indicators"): the index's stored days, narrowed to where every option choice it makes is stored, starting only after the indicators'
    warm-up days. → (earliest start, last day, the reason in words) or None when the index has no data"""
    d = _blocks.summaries().get(s["index"])
    if not d:
        return None
    lo, hi, why = d["first"], d["last"], [f"{s['index']} data from {d['first']}"]
    kinds = {x["option"]["expiry"] for x in s["indicators"] if x.get("source") == "opt"}
    for c in s["cases"]:
        for g in c["legs"]:
            if g["segment"] == "option":
                kinds.add(g["expiry"])
    for k in sorted(kinds):
        r = (d.get("kinds") or {}).get(k) or {}
        if not r.get("first"):
            raise HTTPException(422, f"No {EXP_WORDS.get(k, k)} are stored for {s['index']} — choose another expiry")
        if r["first"] > lo:
            lo, why = r["first"], [f"{EXP_WORDS.get(k, k)} from {r['first']}"]
        hi = min(hi, r["last"])
    days, warm = _blocks.trading_days(s["index"]), s["warmup"]["days"]
    i = next((j for j, x in enumerate(days) if x >= lo), len(days))
    start = days[min(i + warm, len(days) - 1)] if days else lo
    # 2026-12-16 (a second script in the research): an indicator on another script needs that script's data — from where it is complete
    # (second.span: an index's futures can start later than its spot), with the same warm-up on its own days
    for sc, src in sorted({(x["script"], x.get("source") or "spot") for x in s["indicators"]
                           if x.get("script") and x["script"] != s["index"] and x.get("source") in ("spot", "fut")}):
        sp = _second.span(sc, src)
        if not sp:
            raise HTTPException(422, f"There is no backtest data for {sc}{' futures' if src == 'fut' else ''} — the quant reads it")
        d2 = [str(d) for d in _blocks.trading_days(sc)]
        st2 = d2[min(d2.index(sp[0]) + warm, len(d2) - 1)]
        if st2 > start:
            start, why = st2, [sp[4]]
        hi = min(hi, sp[1])
    if warm:
        why.append(f"{warm} trading days for the indicators' warm-up ({s['warmup']['by']})")
    return start, hi, " + ".join(why)


def _back_ok(s):
    """a quant being saved reads at most strategy.MAX_BACK candles back (owner 2026-12-20: Quantman's Previous value goes to 5, so every
    Lens quant can be built there); older quants with 6 – 10 still run — only saving them asks for the change"""
    far = _strat.over_back(s)
    if far:
        raise HTTPException(422, f"{', '.join(dict.fromkeys(far))}: reads more than {_strat.MAX_BACK} candles back, a day candle older than yesterday, "
                                 f"or a Direction output — Quantman goes back at most {_strat.MAX_BACK} candles, its day candle is yesterday "
                                 f"only, and it has no Direction output, so Lens saves none of these. Use {_strat.MAX_BACK} or fewer, "
                                 f"yesterday's candle, and the close − the indicator's value instead of Direction.")


def _check_strategy(s):
    if len(json.dumps(s)) > 200_000:
        raise HTTPException(422, "The quant is too large")
    try:
        n = _strat.normalize(s)
    except _strat.Invalid as e:
        raise HTTPException(422, str(e))
    # round 58 (owner 2026-11-28: "a commodity quant picks only commodities for the other script"): every script a quant reads or trades is
    # of its own market — a commodity with commodities, an index or a stock with NSE / BSE scripts (their days and hours differ)
    mine = _session.of(n["index"])["kind"]
    # a "close" action names its leg by number (leg: n) — only an "open" action carries a leg of its own
    legs = [g for c in n["cases"] for g in c["legs"]] + [x.get("leg") for c in n["cases"] for a in c.get("adjustments") or []
                                                          for x in a.get("actions") or [] if isinstance(x, dict)]
    others = {x.get("script") for x in n.get("indicators") or [] if isinstance(x, dict)} | {g.get("script") for g in legs if isinstance(g, dict)}
    wrong = sorted(o for o in others if o and o != n["index"] and _session.of(o)["kind"] != mine)
    if wrong:
        what = {"mcx": ("an MCX commodity", "other MCX commodities"), "delta": ("a Delta Exchange script", "other Delta Exchange scripts")}
        a_, b_ = what.get(mine, ("an NSE / BSE script", "NSE / BSE scripts"))
        raise HTTPException(422, f"{n['index']} is {a_}: it can read and trade only {b_} — not {', '.join(wrong)}")
    w = date_window(n)
    if w is None:
        raise HTTPException(422, f"There is no backtest data for {n['index']} yet")
    start, last, why = w
    if n["from"] < start or n["to"] > last:
        raise HTTPException(422, f"Choose dates from {start} to {last} — {why}")
    return n


def _vol_ok(s):
    """a search never starts from a quant that reads an index's own volume (owner 2026-12-31, Q1888: no trades in Quantman): the quant itself
    never changes — its copy reads the future"""
    bad = _volsrc.reads(s)
    if bad:
        raise HTTPException(422, f"{_volsrc.words(bad)}, so this quant's result cannot be trusted. Use “Copy and edit” and run the copy — it reads "
                                 "the future instead — then start the search from the copy")


def _start_run(c, u, q):
    """a new run of a quant (its strategy as it is now)"""
    s = _check_strategy(q["strategy"])
    if c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND " + _jq.OPEN_SQL, (u["id"],)).fetchone()["n"] >= PER_USER_OPEN:
        raise HTTPException(429, f"You already have {PER_USER_OPEN} backtests waiting or running — let one finish first")
    if c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"] >= ALL_OPEN:
        raise HTTPException(429, "Lens is busy right now — please try again in a minute")
    rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('backtest', %s, %s, %s, %s) RETURNING id",
                    (q["name"], json.dumps(q["strategy"]), u["id"], q["id"])).fetchone()["id"]
    c.execute("UPDATE lens_quants SET last_run_id = %s, rerun_pending = false WHERE id = %s", (rid, q["id"]))
    return rid, s


@app.post("/api/quants")
def quant_new(body: QuantIn, u=Depends(current)):
    _rate("quant", str(u["id"]), 120, 3600)
    if "commodity:view" not in u["perms"] and _session.of(str((body.strategy or {}).get("index") or ""))["kind"] == "mcx":
        raise HTTPException(403, "Your access does not include commodity quants — ask your Lens administrator")
    if "delta:view" not in u["perms"] and _session.is_delta(str((body.strategy or {}).get("index") or "")):
        raise HTTPException(403, "Your access does not include Delta Exchange quants — ask your Lens administrator")
    moved = None
    if body.fit_dates:                                         # (a longer indicator setting needs more history than the quant swept)
        from .engine.genmut import relabel as _relabel         # (a search's winner: "RSI 21" whose period was tuned to 28 is saved as "RSI 28")
        body.strategy = _relabel(copy.deepcopy(body.strategy))
        try:
            w = date_window(_strat.normalize(body.strategy))
        except _strat.Invalid as e:
            raise HTTPException(422, str(e))
        if w and str(body.strategy.get("from", "")) < w[0]:
            moved = {"from": body.strategy.get("from"), "to": w[0], "why": w[2]}
            body.strategy = {**body.strategy, "from": w[0]}
        if w and str(body.strategy.get("to", "")) > w[1]:
            body.strategy = {**body.strategy, "to": w[1]}
    body.strategy, on_fut = _volsrc.fix(body.strategy)             # (volume on an index is read from its future, 2026-12-31)
    _back_ok(body.strategy)
    _check_strategy(body.strategy)
    with udb(u) as c:
        _folder_ok(c, body.folder_id, u["id"])
        if c.execute("SELECT count(*) AS n FROM lens_quants WHERE user_id = %s", (u["id"],)).fetchone()["n"] >= 500:
            raise HTTPException(429, "500 quants at most — delete some first")
        q = c.execute("INSERT INTO lens_quants (user_id, folder_id, name, strategy) VALUES (%s, %s, %s, %s) RETURNING *",
                      (u["id"], body.folder_id, body.name, json.dumps(body.strategy))).fetchone()
        rid = _start_run(c, u, q)[0] if body.run else None
    return {"ok": True, "id": q["id"], "run_id": rid, "moved": moved, **({"on_future": on_fut} if on_fut else {})}


@app.get("/api/quants/{qid}")
def quant_get(qid: int, u=Depends(current)):
    with udb(u) as c:
        q = c.execute(f"SELECT {QUANT_COLS}, q.strategy, (SELECT name FROM lens_folders f WHERE f.id = q.folder_id) AS folder_name {QUANT_FROM} "
                      "WHERE q.id = %s AND q.user_id = %s", (qid, u["id"])).fetchone()
    if not q:
        raise HTTPException(404, "No such quant")
    return q


class QuantEdit(Model):
    name: str | None = Field(None, min_length=1, max_length=80)
    folder_id: int | None = None
    move: bool = False                                            # true: set folder_id (None = no folder)
    strategy: dict | None = None
    favourite: bool | None = None
    run: bool = False


@app.post("/api/quants/{qid}")
def quant_edit(qid: int, body: QuantEdit, u=Depends(current)):
    _rate("quant", str(u["id"]), 300, 3600)
    if body.strategy is not None:
        body.strategy = _volsrc.fix(body.strategy)[0]
        _back_ok(body.strategy)
        _check_strategy(body.strategy)
    with udb(u) as c:
        q = _quant(c, qid, u["id"])
        failed = q["last_run_id"] and (c.execute("SELECT status FROM bt_runs WHERE id = %s", (q["last_run_id"],)).fetchone() or {}).get("status") == "failed"
        if (body.strategy is not None or (body.run and not failed)) and q["last_run_id"]:   # a failed run left no result: it may run again, unchanged
            raise HTTPException(409, "This quant has run — its result stays as it is. Use Copy and edit to change it.")
        if body.move:
            _folder_ok(c, body.folder_id, u["id"])
            c.execute("UPDATE lens_quants SET folder_id = %s WHERE id = %s", (body.folder_id, qid))
        if body.name:
            c.execute("UPDATE lens_quants SET name = %s, updated_at = now() WHERE id = %s", (body.name, qid))
        if body.strategy is not None:
            c.execute("UPDATE lens_quants SET strategy = %s, updated_at = now() WHERE id = %s", (json.dumps(body.strategy), qid))
        if body.favourite is not None:
            c.execute("UPDATE lens_quants SET favourite = %s WHERE id = %s", (body.favourite, qid))
        rid = _start_run(c, u, _quant(c, qid, u["id"]))[0] if body.run else None
    return {"ok": True, "run_id": rid}


@app.post("/api/quants/{qid}/delete")
def quant_delete(qid: int, u=Depends(current)):
    with udb(u) as c:
        _quant(c, qid, u["id"])
        if c.execute("SELECT 1 FROM bt_runs WHERE quant_id = %s AND status IN ('queued', 'running')", (qid,)).fetchone():
            raise HTTPException(409, "It is running — cancel the run first")
        c.execute("DELETE FROM lens_quants WHERE id = %s AND user_id = %s", (qid, u["id"]))
    return {"ok": True}


# ── the portfolio manager (owner 2026-12-02: "I lost ~₹60 L in a month … I need proper portfolio management: select the quants, give
# the capital, the system identifies the right sizes … save the portfolio … scalability up to ₹100 Cr … I need to sleep in peace"):
# saved portfolios and their analyses (engine/pm.py, bt_runs kind 'portfolio') ──
class PmQuant(Model):
    id: int
    size: int = Field(1, ge=0, le=1_000_000)                     # the owner's own size: a whole multiple of the quant as built


class PmSettings(Model):
    capital: float = Field(gt=0, le=1e13)
    limit: float = Field(gt=0, le=1e13)                          # the drawdown the owner can live with (₹)
    months: int = Field(2, ge=1, le=3)                           # (older analyses; the 2026-12-17 engine does not use them)
    sure: int = 100
    goal: str = "balanced"                                       # the goal shown first (engine/pf.py GOALS)
    slippage_pct: float | None = Field(None, ge=0, le=5)        # 2026-12-17 every fill moved by this % (None = each backtest's own)
    share: bool = False                                          # 2026-12-17 long and short share the capital (one side at a time)
    slippage_q: dict[int, float] = Field(default_factory=dict)  # 2026-12-17 a quant's own slippage % (else the portfolio's, else its backtest's)
    fill_pct: float = Field(10, ge=1, le=50)                     # the most of a minute's traded quantity we may take
    window: int = Field(3, ge=1, le=10)                          # an order spread over this many minutes
    funded_use: int | None = Field(None, ge=10, le=100)         # 2026-12-23 Profit-funded: the share of the profit it may use (None = keep / the whole)


class PmIn(Model):
    name: str = Field(min_length=1, max_length=80)
    quants: list[PmQuant] = Field(min_length=2, max_length=60)
    settings: PmSettings


PM_COLS = ("p.id, p.name, p.quants, p.settings, p.last_run_id, p.created_at, p.updated_at, r.status AS run_status, r.message AS run_message, "
           "r.progress AS run_progress, r.ended_at AS run_ended, r.result ->> 'verdict' AS verdict, (r.result ->> 'budget_used_pct')::float AS budget_used, "
           "(SELECT g -> 'm' FROM jsonb_array_elements(r.result -> 'goals') g WHERE g ->> 'key' = coalesce(p.settings ->> 'goal', 'balanced') LIMIT 1) AS goal_m")


def _pm_check(c, body, uid):
    if body.settings.sure not in (20, 100, 1000):
        raise HTTPException(422, "How sure: 1-in-20, 1-in-100 or 1-in-1000")
    if body.settings.goal not in ("now", "balanced", "kelly", "steady", "lowvol", "leastdd", "diverse", "months"):   # "now" = your saved lots open first (2026-12-20)
        raise HTTPException(422, "Unknown goal")
    if any(not 0 <= v <= 5 for v in body.settings.slippage_q.values()) or set(body.settings.slippage_q) - {q.id for q in body.quants}:
        raise HTTPException(422, "A quant's slippage is 0 – 5 %, for the portfolio's own quants")
    if body.settings.limit > body.settings.capital:
        raise HTTPException(422, "The loss you can live with can't be more than the capital")
    ids = [q.id for q in body.quants]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "A quant is in the list twice")
    have = {r["id"] for r in c.execute("SELECT id FROM lens_quants WHERE user_id = %s AND id = ANY(%s)", (uid, ids)).fetchall()}
    if have != set(ids):
        raise HTTPException(404, "One of these quants is not yours or no longer exists")


def _pm(c, pid, uid):
    r = c.execute(f"SELECT {PM_COLS} FROM lens_portfolios p LEFT JOIN bt_runs r ON r.id = p.last_run_id WHERE p.id = %s AND p.user_id = %s",
                  (pid, uid)).fetchone()
    if not r:
        raise HTTPException(404, "No such portfolio")
    return r


@app.get("/api/portfolios")
def pm_list(u=Depends(current)):
    with udb(u) as c:
        return c.execute(f"SELECT {PM_COLS} FROM lens_portfolios p LEFT JOIN bt_runs r ON r.id = p.last_run_id WHERE p.user_id = %s "
                         "ORDER BY p.updated_at DESC", (u["id"],)).fetchall()


@app.post("/api/portfolios")
def pm_create(body: PmIn, u=Depends(current)):
    with udb(u) as c:
        _pm_check(c, body, u["id"])
        if c.execute("SELECT count(*) AS n FROM lens_portfolios WHERE user_id = %s", (u["id"],)).fetchone()["n"] >= 100:
            raise HTTPException(429, "You have 100 portfolios — delete one first")
        pid = c.execute("INSERT INTO lens_portfolios (user_id, name, quants, settings) VALUES (%s, %s, %s, %s) RETURNING id",
                        (u["id"], body.name, json.dumps([q.model_dump() for q in body.quants]), body.settings.model_dump_json())).fetchone()["id"]
    return {"ok": True, "id": pid}


@app.get("/api/portfolios/{pid}")
def pm_get(pid: int, u=Depends(current)):
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        ids = [q["id"] for q in p["quants"]]
        p["quant_rows"] = c.execute("SELECT q.id, q.name, q.strategy ->> 'index' AS idx, q.last_run_id, r.status AS run_status FROM lens_quants q "
                                    "LEFT JOIN bt_runs r ON r.id = q.last_run_id WHERE q.user_id = %s AND q.id = ANY(%s)", (u["id"], ids)).fetchall()
        if p["last_run_id"]:
            p["run"] = c.execute(f"SELECT {RUN_COLS}, result FROM bt_runs WHERE id = %s AND user_id = %s", (p["last_run_id"], u["id"])).fetchone()
        p["deployments"] = c.execute("SELECT id, quant_id, name, mode, account_id, lot_mult, status, settings ->> 'shadow' AS shadow, started_at "
                                     "FROM live_deployments WHERE portfolio_id = %s AND user_id = %s ORDER BY id", (pid, u["id"])).fetchall()
        # the live portfolio (owner 2026-12-17: "it can hold the data, the P&L … track all my quants"): each deployment's closed P&L, by day
        ids_ = [d["id"] for d in p["deployments"]]
        rows_ = c.execute("SELECT dep_id, day, pnl, trades FROM live_dep_days WHERE dep_id = ANY(%s) ORDER BY day", (ids_,)).fetchall() if ids_ else []
        by_day, by_dep = {}, {}
        for r_ in rows_:
            by_day[str(r_["day"])] = round(by_day.get(str(r_["day"]), 0.0) + float(r_["pnl"]), 2)
            x = by_dep.setdefault(r_["dep_id"], {"pnl": 0.0, "days": 0, "last": None})
            x["pnl"] = round(x["pnl"] + float(r_["pnl"]), 2)
            x["days"] += 1
            x["last"] = str(r_["day"])
        p["live"] = {"days": sorted(by_day.items()), "by_dep": by_dep}
    return p


class PmLiveIn(Model):
    mode: str = Field("paper", pattern="^(paper|live)$")
    account_id: int | None = None
    shadow: bool = False                                         # live prices and the broker's checks, no real orders (as on the Live page)
    lots: dict[int, int] | None = None                           # 2026-12-17 the lots on the page (the goal chosen / edited) — else the saved sizes
    compound: str | None = Field(None, pattern="^(safe|balanced|aggressive|funded|custom)$")   # 2026-12-17 auto-compound from the start (custom = your strategy, funded = profit-funded)


@app.post("/api/portfolios/{pid}/live")
def pm_live(pid: int, body: PmLiveIn, u=Depends(current)):
    """owner 2026-12-17: "save the portfolio, edit, then move the portfolio to live" — one deployment per quant with lots, at its lots, named
    "<portfolio> · <quant>", carrying the portfolio's id (its alerts and its page read them). All or nothing: one refused quant → none made"""
    _live_user(u)
    _rate("deploy", str(u["id"]), 60, 3600)
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        # (owner 2026-12-20) a portfolio may run as several live portfolios (another account, another mode) — each Move to live is a new one;
        # auto-compound steps a portfolio's running deployments together, so it is on only while the portfolio runs as ONE live portfolio
        running_copies = c.execute("SELECT count(DISTINCT live_pf_id) AS n FROM live_deployments WHERE portfolio_id = %s AND user_id = %s "
                                   "AND status IN ('running', 'paused', 'stopping')", (pid, u["id"])).fetchone()["n"]
        if body.compound and running_copies:
            raise HTTPException(409, "This portfolio already runs live — auto-compound works on one live copy at a time; start this copy without it")
        if body.lots is not None:                                # (the owner 2026-12-17: "the live button takes only 1 lot — send the lots I chose")
            ids_ = {q["id"] for q in p["quants"]}
            if set(body.lots) - ids_ or any(v < 0 for v in body.lots.values()):
                raise HTTPException(422, "Lots only for the portfolio's own quants, never below 0")
            picks = [{"id": i, "size": int(v)} for i, v in body.lots.items() if v > 0]
        else:
            picks = [q for q in p["quants"] if int(q.get("size") or 0) > 0]
        if not picks:
            raise HTTPException(422, "No quant has lots — choose a goal and press “Make these my lots” first")
        if any(int(q["size"]) > 1000 for q in picks):
            raise HTTPException(422, "At most 1,000 lots a quant")
        names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM lens_quants WHERE id = ANY(%s) AND user_id = %s",
                                                        ([q["id"] for q in picks], u["id"])).fetchall()}
        made = []
        kind = "Live" if body.mode == "live" and not body.shadow else "Shadow" if body.mode == "live" else "Paper"
        acc = (c.execute("SELECT label FROM live_accounts WHERE id = %s AND user_id = %s", (body.account_id, u["id"])).fetchone() or {}).get("label") \
            if body.mode == "live" and body.account_id else None
        lpf = c.execute("INSERT INTO live_portfolios (user_id, portfolio_id, name) VALUES (%s, %s, %s) RETURNING id",
                        (u["id"], pid, f"{p['name']} · {kind}{f' · {acc}' if acc else ''}"[:120])).fetchone()["id"]
        for q in picks:
            if q["id"] not in names:
                raise HTTPException(404, f"Q{q['id']} no longer exists — take it out of the portfolio")
            body1 = DeployIn(quant_id=q["id"], name=f"{p['name']} · {names[q['id']]}"[:80], mode=body.mode, account_id=body.account_id,
                             lot_mult=int(q["size"]), settings={"shadow": True} if body.shadow and body.mode == "live" else {})
            try:
                made.append(_deploy_one(c, u, body1, portfolio_id=pid, live_pf_id=lpf))
            except HTTPException as e:
                raise HTTPException(e.status_code, f"Q{q['id']} {names[q['id']]}: {e.detail} — nothing was started")
        if body.compound:
            _pm_compound(c, pid, u["id"], body.compound, None)
    return {"ok": True, "ids": made, "live_portfolio": lpf}


# ── live portfolios (owner 2026-12-20: "the portfolio as a proper tab … pause, mode change, another portfolio to another account … the
# complete live portfolio page like the live quant") ──
@app.get("/api/live/portfolios")
def live_pfs(u=Depends(current)):
    with udb(u) as c:
        lps = c.execute("SELECT id, portfolio_id, name, created_at FROM live_portfolios WHERE user_id = %s ORDER BY id DESC", (u["id"],)).fetchall()
        deps = c.execute("SELECT id, live_pf_id, quant_id, name, mode, account_id, lot_mult, status, settings ->> 'shadow' AS shadow, started_at, stopped_at, version, "
                         "pf_removed FROM live_deployments WHERE user_id = %s AND live_pf_id IS NOT NULL ORDER BY id", (u["id"],)).fetchall()
        ids = [d["id"] for d in deps]
        rows = c.execute("SELECT dep_id, day, pnl, trades FROM live_dep_days WHERE dep_id = ANY(%s) ORDER BY day", (ids,)).fetchall() if ids else []
        accs = {r["id"]: r["label"] for r in c.execute("SELECT id, label FROM live_accounts WHERE user_id = %s", (u["id"],)).fetchall()}
    by = {}
    for r in rows:
        by.setdefault(r["dep_id"], []).append([str(r["day"]), round(float(r["pnl"]), 2), int(r["trades"] or 0)])
    out = []
    for lp in lps:
        ds = [{**d, "days": by.get(d["id"], []), "account": accs.get(d["account_id"])} for d in deps if d["live_pf_id"] == lp["id"]]
        if ds:
            out.append({**lp, "deployments": ds})
    return out


def _lpf(c, lid, uid):
    lp = c.execute("SELECT id, portfolio_id, name FROM live_portfolios WHERE id = %s AND user_id = %s", (lid, uid)).fetchone()
    if not lp:
        raise HTTPException(404, "Not found")
    return lp


@app.get("/api/live/portfolios/{lid}/compound")
def live_pf_compound(lid: int, u=Depends(current)):
    """the live portfolio's auto-compound: the rules with their values now, how many times it compounded / de-compounded, every size change"""
    from .live import pfwatch as _pw
    with udb(u) as c:
        lp = _lpf(c, lid, u["id"])
        p = c.execute("SELECT id, name, settings FROM lens_portfolios WHERE id = %s AND user_id = %s", (lp["portfolio_id"], u["id"])).fetchone()
        if not p:
            return {"on": False, "gone": True}
        return _pw.view(c, p, lid)


@app.get("/api/live/portfolios/{lid}/trades")
def live_pf_trades(lid: int, u=Depends(current)):
    """every trade of every quant of the live portfolio (owner 2026-12-21: "the complete transactions on the portfolio page, the same table as the
    backtest / live quant, with the chart"): each quant's own history, its trades tagged with the deployment and quant, the totals of all together"""
    _live_user(u)
    with udb(u) as c:
        _lpf(c, lid, u["id"])
        deps = c.execute("SELECT id, name, quant_id, mode, settings, strategy->>'index' AS idx FROM live_deployments WHERE live_pf_id = %s AND user_id = %s ORDER BY id",
                         (lid, u["id"])).fetchall()
        trades = []
        for d in deps:
            h = _dep_history(c, d["id"], d["idx"], d["mode"])
            live = d["mode"] == "live" and not (d["settings"] or {}).get("shadow")
            for x in h["trades"]:
                x.update(dep=d["id"], quant=f"Q{d['quant_id']} · {d['name']}", live=live, paper=d["mode"] == "paper", product="NRML",
                         key=f"{d['id']}:{x.get('key') or ''}")
                trades.append(x)
    trades.sort(key=lambda x: (x["day"], x.get("exit_time") or x.get("entry_time") or "", x["dep"], x["no"]))
    cum, daily = 0.0, {}
    for x in trades:
        if x["pnl"] is not None:
            cum += x["pnl"]; x["cum"] = round(cum, 2)
            daily[x["day"]] = round(daily.get(x["day"], 0.0) + x["pnl"], 2)
        else:
            x.pop("cum", None)
    eq, dd, run_, pk = [], [], 0.0, 0.0
    for d_, v in sorted(daily.items()):
        run_ += v; pk = max(pk, run_)
        eq.append([d_, round(run_, 2)]); dd.append([d_, round(run_ - pk, 2)])
    done = [x for x in trades if x["pnl"] is not None]
    return {"trades": list(reversed(trades)), "equity": eq, "drawdown": dd, "daily": [[d_, v] for d_, v in sorted(daily.items())],
            "summary": {"closed": len(done), "pnl": round(cum, 2), "won": sum(1 for x in done if x["pnl"] > 0), "lost": sum(1 for x in done if x["pnl"] < 0),
                        "max_dd": round(min([x[1] for x in dd] or [0.0]), 2)}}


class LivePfAct(Model):
    action: str = Field(pattern="^(pause|resume|stop|start|delete|mode)$")
    mode: str | None = Field(None, pattern="^(paper|shadow|live)$")   # action mode: paper · shadow (live prices, no orders) · live (real orders)
    account_id: int | None = None


@app.post("/api/live/portfolios/{lid}")
def live_pf_act(lid: int, body: LivePfAct, u=Depends(current)):
    """one action on every deployment of a live portfolio — each through the deployment's own checks (deployment_act); a mode change only
    while all of them are stopped (a running live order is never switched under it)"""
    _live_user(u)
    with udb(u) as c:
        lp = c.execute("SELECT id FROM live_portfolios WHERE id = %s AND user_id = %s", (lid, u["id"])).fetchone()
        if not lp:
            raise HTTPException(404, "Not found")
        deps = c.execute("SELECT id, status, pf_removed FROM live_deployments WHERE live_pf_id = %s AND user_id = %s ORDER BY id", (lid, u["id"])).fetchall()
        if body.action != "delete":                              # 2026-12-27: a quant taken out stays out (Start all, the mode) — only its own Start brings it back
            deps = [d for d in deps if not d["pf_removed"] or d["status"] not in ("stopped", "error")]
        if body.action in ("pause", "resume", "stop", "start"):  # …and an action goes to the quants it can change (one stopped quant is no "not done")
            able = {"pause": ("running",), "resume": ("paused",), "stop": ("running", "paused"), "start": ("stopped", "error")}[body.action]
            deps = [d for d in deps if d["status"] in able]
        if body.action == "mode":
            if any(d["status"] not in ("stopped", "error") for d in deps):
                raise HTTPException(409, "Stop the live portfolio first — the mode changes only while every deployment is stopped")
            if body.mode in ("live", "shadow") and not body.account_id:
                raise HTTPException(422, "Choose the broker account (Shadow works out that account's orders without sending them)")
            if body.mode != "paper" and body.account_id and not c.execute("SELECT 1 FROM live_accounts WHERE id = %s AND user_id = %s",
                                                                       (body.account_id, u["id"])).fetchone():
                raise HTTPException(404, "No such account")
            m = "paper" if body.mode == "paper" else "live"
            for d in deps:
                c.execute("UPDATE live_deployments SET mode = %s, account_id = %s, settings = jsonb_set(COALESCE(settings, '{}'::jsonb), '{shadow}', %s::jsonb), "
                          "updated_at = now() WHERE id = %s", (m, body.account_id if m == "live" else None, "true" if body.mode == "shadow" else "false", d["id"]))
            return {"ok": True, "changed": len(deps)}
    done, skipped = 0, []
    for d in deps:
        try:
            deployment_act(d["id"], DeployAct(action=body.action), u)
            done += 1
        except HTTPException as e:
            skipped.append(f"#{d['id']}: {e.detail}")
    if body.action == "delete" and not skipped:
        with udb(u) as c:
            c.execute("DELETE FROM live_portfolios WHERE id = %s AND user_id = %s", (lid, u["id"]))
    return {"ok": True, "done": done, "skipped": skipped}


class LivePfQuant(Model):
    id: int
    lots: int = Field(1, ge=1, le=LOTS_HARD)


class LivePfAdd(Model):
    quants: list[LivePfQuant] = Field(min_length=1, max_length=20)
    saved: bool = True                                           # also into the saved portfolio it came from (its next analysis counts them)


@app.post("/api/live/portfolios/{lid}/quants")
def live_pf_add(lid: int, body: LivePfAdd, u=Depends(current)):
    """owner 2026-12-27: "add new quants into the existing live portfolio" — each a deployment beside the others: the portfolio's mode, account and
    order settings; it runs / is paused / is stopped as the portfolio is now. All or nothing"""
    _live_user(u)
    _rate("deploy", str(u["id"]), 60, 3600)
    with udb(u) as c:
        lp = _lpf(c, lid, u["id"])
        c.execute("SELECT id FROM live_portfolios WHERE id = %s FOR UPDATE", (lid,))        # (two clicks at once: one after the other)
        ds = c.execute("SELECT id, quant_id, mode, account_id, status, settings FROM live_deployments WHERE live_pf_id = %s AND user_id = %s AND pf_removed IS NULL "
                       "ORDER BY id", (lid, u["id"])).fetchall()
        if not ds:
            raise HTTPException(409, "Every quant was taken out of this live portfolio — start one again (Stopped) first: a new quant takes its mode and account")
        ids = [q.id for q in body.quants]
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "A quant is in the list twice")
        for d in ds:
            if d["quant_id"] in ids:
                raise HTTPException(409, f"Q{d['quant_id']} is already in this live portfolio" + (" — it is stopped: start it again" if d["status"] == "stopped" else ""))
        on = [d for d in ds if d["status"] == "running"] or [d for d in ds if d["status"] == "paused"]
        t = (on or ds)[0]                                        # the quant it is set like
        if len({(d["mode"], d["account_id"], bool((d["settings"] or {}).get("shadow"))) for d in (on or ds)}) > 1:
            raise HTTPException(409, "The quants of this live portfolio do not all have the same mode and account — make them the same first")
        joins = t["status"] if on else "stopped"
        rows = {r["id"]: r for r in c.execute("SELECT id, name, strategy -> 'options' -> 'positional' AS pos FROM lens_quants WHERE id = ANY(%s) AND user_id = %s",
                                              (ids, u["id"])).fetchall()}
        p = c.execute("SELECT id, name, quants FROM lens_portfolios WHERE id = %s AND user_id = %s FOR UPDATE", (lp["portfolio_id"], u["id"])).fetchone()
        made = []
        for q in body.quants:
            if q.id not in rows:
                raise HTTPException(404, f"Q{q.id} was not found in your quants")
            st = {**(t["settings"] or {}), **({"product": "NRML"} if rows[q.id]["pos"] else {})}     # (a positional quant holds overnight)
            b = DeployIn(quant_id=q.id, name=f"{p['name'] if p else lp['name']} · {rows[q.id]['name']}"[:80], mode=t["mode"], account_id=t["account_id"], lot_mult=q.lots, settings=st)
            try:
                made.append(_deploy_one(c, u, b, portfolio_id=lp["portfolio_id"], live_pf_id=lid, joins=joins))
            except HTTPException as e:
                raise HTTPException(e.status_code, f"Q{q.id} {rows[q.id]['name']}: {e.detail} — nothing was added")
        saved = 0
        if body.saved and p:
            new = [{"id": q.id, "size": q.lots} for q in body.quants if q.id not in {x["id"] for x in p["quants"]}]
            if len(p["quants"]) + len(new) > 60:
                raise HTTPException(422, "The saved portfolio holds 60 quants at most — add them to the live portfolio only")
            if new:
                c.execute("UPDATE lens_portfolios SET quants = %s, updated_at = now() WHERE id = %s", (json.dumps([*p["quants"], *new]), p["id"]))
            saved = len(new)
        signed = True
        if t["mode"] == "live" and not (t["settings"] or {}).get("shadow"):
            signed = _acc.signed_today(c.execute("SELECT status, sealed, public FROM live_accounts WHERE id = %s", (t["account_id"],)).fetchone())
    return {"ok": True, "ids": made, "status": joins, "saved": saved, "signed": bool(signed)}


class LivePfRemove(Model):
    dep: int


@app.post("/api/live/portfolios/{lid}/remove")
def live_pf_remove(lid: int, body: LivePfRemove, u=Depends(current)):
    """owner 2026-12-27: "remove the existing quant from the portfolio" — stopped (Lens closes what it holds), kept with its trades under Stopped;
    Start all leaves it out"""
    _live_user(u)
    with udb(u) as c:
        _lpf(c, lid, u["id"])
        d = c.execute("SELECT id, status FROM live_deployments WHERE id = %s AND live_pf_id = %s AND user_id = %s", (body.dep, lid, u["id"])).fetchone()
        if not d:
            raise HTTPException(404, "This quant is not in the live portfolio")
    if d["status"] in ("running", "paused"):
        deployment_act(d["id"], DeployAct(action="stop"), u)
    with udb(u) as c:
        c.execute("UPDATE live_deployments SET pf_removed = coalesce(pf_removed, now()), updated_at = now() WHERE id = %s AND user_id = %s", (body.dep, u["id"]))
    return {"ok": True}


class PmCompIn(Model):
    on: bool
    mode: str = Field("safe", pattern="^(safe|balanced|aggressive|funded|custom)$")
    capital: float | None = Field(None, gt=0, le=1e13)          # the account's money for this portfolio (else the portfolio's capital)


def _pm_compound(c, pid, uid, mode, capital):
    """auto-compounding on for a running portfolio: 1× = the lots running now; the tested rule's parameters (engine/pfcomp.py) from the last
    analysis' day profits at those lots; the state at the start — written into the portfolio's settings (the live watch steps it each close)"""
    import numpy as _np
    from .engine import pfcomp as _pc
    p = _pm(c, pid, uid)
    deps = c.execute("SELECT quant_id, lot_mult, live_pf_id FROM live_deployments WHERE portfolio_id = %s AND user_id = %s AND status IN ('running', 'paused')",
                     (pid, uid)).fetchall()
    if not deps:
        raise HTTPException(409, "Deploy the portfolio first — the compounder sizes its running deployments")
    if c.execute("SELECT count(DISTINCT live_pf_id) AS n FROM live_deployments WHERE portfolio_id = %s AND user_id = %s AND status IN ('running', 'paused')",
                 (pid, uid)).fetchone()["n"] > 1:
        raise HTTPException(409, "This portfolio runs as more than one live portfolio — auto-compound works on one live copy at a time; stop the others first")
    run = c.execute("SELECT result FROM bt_runs WHERE id = %s AND user_id = %s", (p["last_run_id"], uid)).fetchone() if p["last_run_id"] else None
    res = (run or {}).get("result") or {}
    if res.get("version") != 2:
        raise HTTPException(409, "Analyse the portfolio first")
    ids = [q_["id"] for q_ in res["quants"]]
    lots1 = {int(d["quant_id"]): int(d["lot_mult"]) for d in deps if d["quant_id"] in ids}
    if not lots1:
        raise HTTPException(409, "None of the running deployments is in the last analysis — analyse again")
    vec = _np.array([lots1.get(i, 0) for i in ids], float)
    P = _np.array(res["matrix"]["pnl"], float)
    K = _np.array(res["matrix"]["money"], float)
    C0 = float(capital or p["settings"]["capital"])
    L = float(p["settings"]["limit"])
    U = _pc.unit_risk(P @ vec)
    capv_ = _pc.fill(_np.array([q_.get("capacity_med") if q_.get("capacity_med") is not None else 1e15 for q_ in res["quants"]], float), len(ids))
    own1 = _pc.own_money1(p["settings"], ids, P, K, vec)          # your money per lot (owner 2026-12-22), else the automatic money
    prm = _pc.params(mode if mode in _pc.MODES else "balanced", C0, L, U, _pc.fmax_of(vec, capv_, P), float(own1) if own1 else float((K @ vec).max()), vec)
    strat = None
    if mode in ("custom", "funded"):                             # your compound strategy (saved on this portfolio) / the profit-funded one
        strat = {**_pc.FUNDED_STD, "use": _pc.funded_use((p["settings"] or {}).get("funded_use", 100))} if mode == "funded" else (p["settings"] or {}).get("compound_rules")
        if not strat:
            raise HTTPException(409, "Save a compound strategy first (Grow the size → Your compound strategy)")
        strat = _pc.check_strategy(strat)
        lad, fmax_ = None, prm["fmax"]
        if strat.get("kind") == "funded":                        # along its ladder of lots (every quant grows equally), up to its top
            lad = _pc.ladder_of(vec, capv_, P)
            fmax_ = min(_pc.F_MAX, float(lad[0][-1]))
        prm = _pc.custom_params(strat, C0, L, U, fmax_, prm["money1"], vec, lad, _pc.dd_money(P, vec, U), own1)
        st = _pc.compounder(strat, prm, 1).st
    else:
        st = _pc.start(1, prm)
    if float(st["f"][0]) <= 0:
        raise HTTPException(422, "At these lots a bad 3 months could already cross the protected floor — lower the lots or raise the capital")
    cap = {str(q_["id"]): q_.get("capacity_med") for q_ in res["quants"] if q_.get("capacity_med") is not None} if _pc.MARKET_FILL else {}
    # what its test expects (the fade monitor's yardstick): the bad year's fall (1 in 20 of the made-up years) of this compounding
    try:
        if strat:
            days_ = res["matrix"]["days"]
            ym_ = [int(d_[:4]) * 12 + int(d_[5:7]) for d_ in days_]
            capv = _np.array([q_.get("capacity_med") if q_.get("capacity_med") is not None else 1e15 for q_ in res["quants"]], float)
            exp_ = _pc.run_custom(P, vec, days_, _np.array([m_ - ym_[0] for m_ in ym_]), C0, L, capv, K, strat, own1=own1)["boot"]["dd95"]
        else:
            exp_ = next((m_["boot"]["dd95"] for m_ in (res.get("compound") or {}).get("modes", []) if m_["key"] == mode), None)
    except Exception:                                            # noqa: BLE001 — the yardstick is a help, never a reason to refuse
        exp_ = None
    if prm.get("ladder") is not None:                            # stored as lists; the live watch turns them back (engine/pfcomp.Funded)
        prm = {**prm, "ladder": [_np.asarray(a_).tolist() for a_ in prm["ladder"]]}
    cmp_ = {"on": True, "mode": mode, "start": datetime.now(fy.IST).date().isoformat(), "C0": C0, "params": prm, "expect_dd95": exp_, "ids": ids,
            "state": {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in st.items()}, "lots1": {str(k): v for k, v in lots1.items()},
            "cap": cap, "last_day": None, "log": [], "analysis": p["last_run_id"], **({"strategy": strat} if strat else {}),
            "live_pf": next((d_["live_pf_id"] for d_ in deps if d_.get("live_pf_id")), None)}   # the one live copy it sizes (2026-12-21)
    c.execute("UPDATE lens_portfolios SET settings = jsonb_set(settings, '{compound}', %s::jsonb), updated_at = now() WHERE id = %s AND user_id = %s",
              (json.dumps(cmp_), pid, uid))
    return cmp_


class PmStratIn(Model):
    strategy: dict
    save: bool = False
    sid: int | None = Field(None, ge=1)                          # save over this saved strategy (else a new one)


SAVED_MAX = 30                                                   # saved compound strategies a portfolio keeps


def _saved_list(p):
    """the portfolio's saved compound strategies (owner 2026-12-18: "the complete CRUD for the compound quants … a proper window") — settings
    `compound_saved` [{id, name, strategy, saved_at, sum}], `compound_active` = the one "My strategy" uses (also kept as `compound_rules`).
    A portfolio saved before has only `compound_rules`: it becomes the first entry"""
    st = p["settings"] or {}
    lst = list(st.get("compound_saved") or [])
    act = st.get("compound_active")
    if not lst and st.get("compound_rules"):
        lst = [{"id": 1, "name": st["compound_rules"].get("name") or "My compound strategy", "strategy": st["compound_rules"], "saved_at": None, "sum": None}]
        act = 1
    return lst, act


def _saved_write(c, pid, uid, lst, act):
    rules = next((x["strategy"] for x in lst if x["id"] == act), None)
    c.execute("UPDATE lens_portfolios SET settings = (settings - 'compound_rules') || %s::jsonb, updated_at = now() WHERE id = %s AND user_id = %s",
              (json.dumps({"compound_saved": lst, "compound_active": act if rules else None, **({"compound_rules": rules} if rules else {})}), pid, uid))


@app.get("/api/portfolios/compound/meta")
def pm_comp_meta(u=Depends(current)):
    """what a compound strategy may use: the values, the comparisons, the ready-made strategies"""
    from .engine import pfcomp as _pc
    from .engine import pfresearch as _pr
    return {"operands": _pc.OPERANDS, "cat": _pc.CAT, "ind": list(_pc.IND), "ops": list(_pc.OPS), "presets": _pc.PRESETS, "sources": _pc.SOURCES,
            "modes": {k: v["name"] for k, v in _pc.MODES.items()}, "aims": _pr.AIMS, "budgets": _pr.BUDGETS}


class PmResIn(Model):
    aim: str = Field("safest", pattern="^(safest|protect|grow|steady)$")
    kind: str = Field("funded", pattern="^(funded|steps)$")       # profit-funded (conditions + spare profit) or by fixed steps
    sid: int | None = Field(None, ge=1)                          # improve THIS saved compound strategy (else the one in use)
    budget: int = Field(100_000, ge=1_000, le=1_00_00_000)                # up to 1 crore genomes (engine/pfresearch.py on the Rust core)
    improve: bool = False                                                # start from your saved compound strategy (its own conditions join)


def _pm_book(c, p, uid):
    """the last analysis of a portfolio and its compounder book — 409 in plain words when there is none"""
    from .engine import pfcomp as _pc
    run = c.execute("SELECT id, result FROM bt_runs WHERE id = %s AND user_id = %s AND status = 'done'", (p["last_run_id"], uid)).fetchone() if p["last_run_id"] else None
    res = (run or {}).get("result") or {}
    if res.get("version") != 2 or not res.get("compound"):
        raise HTTPException(409, "Analyse the portfolio again first")
    return run["id"], res, _pc.book_of(res)


class PmDeepIn(Model):
    aim: str = Field("balanced", pattern="^(steady|balanced|diverse|kelly|months)$")
    budget: int = Field(10_00_000, ge=1_00_000, le=1_00_00_000)
    max_quants: int = Field(15, ge=2, le=40)


def _pm_sig(p):
    """what a deep research was made on: the quants, their sizes, the capital and the limit (another = it asks to be run again)"""
    return json.dumps([sorted((q["id"], q.get("size", 1)) for q in p["quants"]), (p["settings"] or {}).get("capital"), (p["settings"] or {}).get("limit"),
                       (p["settings"] or {}).get("slippage_pct")], default=str)


@app.post("/api/portfolios/{pid}/deep")
def pm_deep(pid: int, body: PmDeepIn, u=Depends(current)):
    """owner 2026-12-18: "the deepest way to bring the best portfolio … different combinations, even to 1 crore … with steady diversification" —
    which of all your finished quants and their lots (engine/pfdeep.py on the Rust core); kept with what it was made on"""
    _rate("pfdeep", str(u["id"]), 20, 3600)
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        run = c.execute("SELECT id FROM bt_runs WHERE kind = 'pfdeep' AND user_id = %s AND (strategy ->> 'portfolio_id')::bigint = %s "
                        "AND status IN ('queued', 'running')", (u["id"], pid)).fetchone()
        if run:
            return {"ok": True, "id": run["id"], "running": True}
        ids = [q["id"] for q in p["quants"]]
        rows = {r["id"]: r for r in c.execute("SELECT q.id, q.name, q.last_run_id, r.status FROM lens_quants q LEFT JOIN bt_runs r ON r.id = q.last_run_id "
                                               "WHERE q.user_id = %s AND q.id = ANY(%s)", (u["id"], ids)).fetchall()}
        not_run = [f"Q{i}" for i in ids if i not in rows or rows[i]["status"] != "done"]
        if not_run:
            raise HTTPException(409, "Run these quants' backtests first: " + ", ".join(not_run[:4]))
        others = c.execute("SELECT q.id, q.name, q.last_run_id AS run_id FROM lens_quants q JOIN bt_runs r ON r.id = q.last_run_id "
                           "WHERE q.user_id = %s AND r.status = 'done' AND NOT (q.id = ANY(%s)) ORDER BY q.updated_at DESC LIMIT 500", (u["id"], ids)).fetchall()
        res = (c.execute("SELECT result FROM bt_runs WHERE id = %s AND user_id = %s AND status = 'done'", (p["last_run_id"], u["id"])).fetchone() or {}).get("result") \
            if p["last_run_id"] else None
        now_lots = {}
        if res and res.get("version") == 2:
            g0 = next((g for g in (res.get("goals") or []) if g["key"] == (p["settings"] or {}).get("goal", "balanced")), None)
            if g0:
                now_lots = {str(q_["id"]): l_ for q_, l_ in zip(res["quants"], g0["lots"])}
        if c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND " + _jq.OPEN_SQL, (u["id"],)).fetchone()["n"] >= PER_USER_OPEN:
            raise HTTPException(429, f"You already have {PER_USER_OPEN} backtests waiting or running — let one finish first")
        s_ = p["settings"] or {}
        job = {"portfolio_id": pid, "aim": body.aim, "budget": body.budget, "max_quants": body.max_quants, "sig": _pm_sig(p), "now_lots": now_lots,
               "quants": [{"id": i, "run_id": rows[i]["last_run_id"], "name": rows[i]["name"], "size": next((q["size"] for q in p["quants"] if q["id"] == i), 1)} for i in ids],
               "others": [dict(o) for o in others], **{k: s_[k] for k in ("capital", "limit", "fill_pct", "window", "slippage_pct", "slippage_q") if k in s_}}
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('pfdeep', %s, %s, %s) RETURNING id",
                        (f"{p['name']} · deep portfolio research", json.dumps(job), u["id"])).fetchone()["id"]
    return {"ok": True, "id": rid}


@app.get("/api/portfolios/{pid}/deep")
def pm_deeps(pid: int, u=Depends(current)):
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        rows = c.execute("SELECT id, status, progress, message, created_at, ms, strategy ->> 'aim' AS aim, (strategy ->> 'budget')::bigint AS budget, "
                         "strategy ->> 'sig' AS sig, result -> 'verdict' AS verdict, result -> 'seconds' AS seconds FROM bt_runs WHERE kind = 'pfdeep' "
                         "AND user_id = %s AND (strategy ->> 'portfolio_id')::bigint = %s ORDER BY id DESC LIMIT 30", (u["id"], pid)).fetchall()
        sp = c.execute("SELECT (result ->> 'evaluations')::float / greatest((result ->> 'seconds')::float, 0.1) AS rate FROM bt_runs WHERE kind = 'pfdeep' "
                       "AND status = 'done' ORDER BY id DESC LIMIT 3").fetchall()
    sig = _pm_sig(p)
    return {"rate": max([r["rate"] for r in sp], default=None),
            "items": [{**{k: r[k] for k in ("id", "status", "progress", "message", "created_at", "ms", "aim", "budget", "verdict", "seconds")}, "stale": r["sig"] != sig} for r in rows]}


@app.get("/api/portfolios/{pid}/deep/{rid}")
def pm_deep_one(pid: int, rid: int, u=Depends(current)):
    with udb(u) as c:
        _pm(c, pid, u["id"])
        r = c.execute("SELECT id, status, progress, message, created_at, strategy ->> 'aim' AS aim, result FROM bt_runs WHERE id = %s AND kind = 'pfdeep' AND user_id = %s "
                      "AND (strategy ->> 'portfolio_id')::bigint = %s", (rid, u["id"], pid)).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return dict(r)


@app.post("/api/portfolios/{pid}/deep/{rid}/adopt")
def pm_deep_adopt(pid: int, rid: int, u=Depends(current)):
    """the deep research's portfolio as a NEW portfolio (yours stays as it is): its quants at its lots, your settings, its aim as the goal — analysed"""
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        r = c.execute("SELECT result FROM bt_runs WHERE id = %s AND kind = 'pfdeep' AND user_id = %s AND status = 'done' AND (strategy ->> 'portfolio_id')::bigint = %s",
                      (rid, u["id"], pid)).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        qs = [{"id": q["id"], "size": int(q["lots"])} for q in r["result"]["quants"] if q["lots"] > 0]
        if len(qs) < 2:
            raise HTTPException(409, "It holds fewer than two quants — nothing to make a portfolio of")
        owned = {x["id"] for x in c.execute("SELECT id FROM lens_quants WHERE user_id = %s AND id = ANY(%s)", (u["id"], [q["id"] for q in qs])).fetchall()}
        if len(owned) != len(qs):
            raise HTTPException(409, "Some of its quants no longer exist — run the deep research again")
        s_ = {k: v for k, v in (p["settings"] or {}).items() if k not in ("compound", "compound_rules", "compound_saved", "compound_active")}
        s_["goal"] = r["result"]["aim"] if r["result"]["aim"] in ("steady", "balanced", "diverse", "kelly", "months") else "balanced"
        nid = c.execute("INSERT INTO lens_portfolios (user_id, name, quants, settings) VALUES (%s, %s, %s, %s) RETURNING id",
                        (u["id"], f"{p['name']} · deep {s_['goal']}"[:80], json.dumps(qs), json.dumps(s_))).fetchone()["id"]
    pm_analyse(nid, u)
    return {"ok": True, "id": nid}


@app.post("/api/portfolios/{pid}/compound/research")
def pm_comp_research(pid: int, body: PmResIn, u=Depends(current)):
    """owner 2026-12-18: "the deep research, mutation and optimization for the compound itself" — a job on the engine (engine/pfresearch.py) on
    the book of the last analysis; every research is kept with the P&L it was made on"""
    _rate("pfres", str(u["id"]), 30, 3600)
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        aid, res, b = _pm_book(c, p, u["id"])
        run = c.execute("SELECT id FROM bt_runs WHERE kind = 'compres' AND user_id = %s AND (strategy ->> 'portfolio_id')::bigint = %s "
                        "AND status IN ('queued', 'running')", (u["id"], pid)).fetchone()
        if run:
            return {"ok": True, "id": run["id"], "running": True}
        if c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND " + _jq.OPEN_SQL, (u["id"],)).fetchone()["n"] >= PER_USER_OPEN:
            raise HTTPException(429, f"You already have {PER_USER_OPEN} backtests waiting or running — let one finish first")
        if c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"] >= ALL_OPEN:
            raise HTTPException(429, "Lens is busy right now — please try again in a minute")
        job = {"portfolio_id": pid, "analysis": aid, "aim": body.aim, "budget": body.budget, "fp": b["fp"], "kind": body.kind}
        if body.improve:
            lst, act = _saved_list(p)
            hit = next((x for x in lst if x["id"] == (body.sid or act)), None)
            if not hit:
                raise HTTPException(409, "Save a compound strategy first — “Improve” starts from a saved one")
            if (hit["strategy"] or {}).get("kind") == "share":
                raise HTTPException(422, "The research improves condition and profit-funded strategies — an edited Safe / Balanced / Aggressive can be tested "
                                         "and used, not researched. Choose another saved strategy.")
            job["seed_strategy"], job["seed_name"] = hit["strategy"], hit["name"]
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('compres', %s, %s, %s) RETURNING id",
                        (f"{p['name']} · compound research", json.dumps(job), u["id"])).fetchone()["id"]
    return {"ok": True, "id": rid}


@app.get("/api/portfolios/{pid}/compound/research")
def pm_comp_researches(pid: int, u=Depends(current)):
    """every compound research of the portfolio, newest first — each marked when the P&L changed since (another fingerprint)"""
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        try:
            aid, res, b = _pm_book(c, p, u["id"])
            fp = b["fp"]
        except HTTPException:
            aid, fp = None, None
        rows = c.execute("SELECT id, status, progress, message, created_at, ended_at, ms, strategy, result -> 'verdict' AS verdict, "
                         "result -> 'tested' AS tested, result #> '{rows,0,words}' AS words, result #> '{rows,0,hist}' AS hist, "
                         "result #> '{rows,0,boot}' AS boot, result #> '{rows,0,safe}' AS safe FROM bt_runs WHERE kind = 'compres' AND user_id = %s "
                         "AND (strategy ->> 'portfolio_id')::bigint = %s ORDER BY id DESC LIMIT 40", (u["id"], pid)).fetchall()
        # the research speed of this machine (genomes a second, the newest finished ones) — the page's time estimate
        sp = c.execute("SELECT (result ->> 'tested')::float / greatest((result ->> 'seconds')::float, 0.1) AS rate FROM bt_runs WHERE kind = 'compres' "
                       "AND status = 'done' AND (result ->> 'tested')::float > 20000 ORDER BY id DESC LIMIT 3").fetchall()
    rate = max([r["rate"] for r in sp], default=None)
    return {"fp": fp, "analysis": aid, "rate": rate, "saved": bool((p["settings"] or {}).get("compound_rules")),
            "items": [{"id": r["id"], "status": r["status"], "progress": r["progress"], "message": r["message"],
                                                  "created_at": r["created_at"], "ended_at": r["ended_at"], "ms": r["ms"], "aim": r["strategy"].get("aim"),
                                                  "budget": r["strategy"].get("budget"), "fp": r["strategy"].get("fp"),
                                                  "improve": bool(r["strategy"].get("seed_strategy")), "seed_name": r["strategy"].get("seed_name"),
                                                  "kind": r["strategy"].get("kind", "funded"),
                                                  "stale": bool(fp and r["strategy"].get("fp") != fp), "verdict": r["verdict"], "tested": r["tested"],
                                                  "words": r["words"], "hist": r["hist"], "boot": r["boot"], "safe": r["safe"]} for r in rows]}


@app.get("/api/portfolios/{pid}/compound/research/{rid}")
def pm_comp_research_one(pid: int, rid: int, u=Depends(current)):
    with udb(u) as c:
        _pm(c, pid, u["id"])
        r = c.execute("SELECT id, status, progress, message, created_at, ended_at, strategy, result FROM bt_runs WHERE id = %s AND kind = 'compres' "
                      "AND user_id = %s AND (strategy ->> 'portfolio_id')::bigint = %s", (rid, u["id"], pid)).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return {**{k: r[k] for k in ("id", "status", "progress", "message", "created_at", "ended_at")}, "job": r["strategy"], "result": r["result"]}


@app.post("/api/portfolios/{pid}/compound/test")
def pm_comp_test(pid: int, body: PmStratIn, u=Depends(current)):
    """owner 2026-12-18: "the compounding itself as a strategy — indicators on the P&L": your rules tested on the last analysis' history (the goal's
    lots, the same 1×) and on 1,000 made-up years; save = kept on the portfolio (the next analysis shows it, live can use it)"""
    import numpy as _np
    from .engine import pfcomp as _pc
    _rate("pfcomp", str(u["id"]), 120, 3600)
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        run = c.execute("SELECT result FROM bt_runs WHERE id = %s AND user_id = %s", (p["last_run_id"], u["id"])).fetchone() if p["last_run_id"] else None
        res = (run or {}).get("result") or {}
        if res.get("version") != 2 or not res.get("compound"):
            raise HTTPException(409, "Analyse the portfolio again first")
        try:
            S = _pc.check_strategy(body.strategy)
        except _pc.Bad as e:
            raise HTTPException(422, str(e))
        b = _pc.book_of(res)
        own1 = _pc.own_money1(p["settings"], [q_["id"] for q_ in res["quants"]], b["P"], b["K"], b["lots1"])
        row = _pc.run_custom(b["P"], b["lots1"], b["days"], b["mon"], b["C0"], b["L"], b["cap"], b["K"], S, threads=2, own1=own1)
        from .engine import pfresearch as _pr
        _pr.assess(b["P"], b["lots1"], b["cap"], b["K"], b["C0"], b["L"], S, b["days"], row, threads=2, own1=own1)
        row["fp"] = b["fp"]
        if body.save:                                            # into the list, and the one "My strategy" uses
            lst, act = _saved_list(p)
            sm = {"end": row["hist"]["end"], "dd_pct": row["hist"]["dd_pct"], "kelly": row["hist"].get("kelly"), "safe": row["safe"],
                  "proof": [row["proof"]["passed"], row["proof"]["of"]] if row.get("proof") else None}
            now_ = datetime.now(fy.IST).isoformat(timespec="minutes")
            hit = next((x for x in lst if body.sid and x["id"] == body.sid), None)
            if hit:
                hit.update(name=S["name"], strategy=S, saved_at=now_, sum=sm)
                sid = hit["id"]
            else:
                if len(lst) >= SAVED_MAX:
                    raise HTTPException(409, f"At most {SAVED_MAX} saved compound strategies — delete one first")
                sid = max([x["id"] for x in lst], default=0) + 1
                lst.append({"id": sid, "name": S["name"], "strategy": S, "saved_at": now_, "sum": sm})
            _saved_write(c, pid, u["id"], lst, sid)
            row["sid"] = sid
    return row


class PmSavedIn(Model):
    action: str = Field(pattern="^(rename|use|delete|duplicate)$")
    name: str | None = Field(None, min_length=1, max_length=60)


@app.get("/api/portfolios/{pid}/compound/saved")
def pm_comp_saved(pid: int, u=Depends(current)):
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
    lst, act = _saved_list(p)
    live = ((p["settings"] or {}).get("compound") or {})
    return {"items": lst, "active": act, "max": SAVED_MAX, "live": {"on": bool(live.get("on")), "mode": live.get("mode"),
                                                                    "name": (live.get("strategy") or {}).get("name")}}


@app.post("/api/portfolios/{pid}/compound/saved/{sid}")
def pm_comp_saved_act(pid: int, sid: int, body: PmSavedIn, u=Depends(current)):
    """rename · use (for "My strategy" — the deploy dialog and the next analysis) · duplicate · delete. A running live compounder keeps its own
    copy of the strategy it started with, so deleting one never changes live lots"""
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        lst, act = _saved_list(p)
        hit = next((x for x in lst if x["id"] == sid), None)
        if not hit:
            raise HTTPException(404, "Not found")
        if body.action == "rename":
            if not body.name or not body.name.strip():
                raise HTTPException(422, "Give it a name")
            hit["name"] = body.name.strip()[:60]
            hit["strategy"] = {**hit["strategy"], "name": hit["name"]}
        elif body.action == "use":
            act = sid
        elif body.action == "duplicate":
            if len(lst) >= SAVED_MAX:
                raise HTTPException(409, f"At most {SAVED_MAX} saved compound strategies — delete one first")
            nid = max(x["id"] for x in lst) + 1
            nm = f"{hit['name']} (copy)"[:60]
            lst.append({**hit, "id": nid, "name": nm, "strategy": {**hit["strategy"], "name": nm},
                        "saved_at": datetime.now(fy.IST).isoformat(timespec="minutes")})
        else:
            lst = [x for x in lst if x["id"] != sid]
            if act == sid:
                act = lst[-1]["id"] if lst else None
        _saved_write(c, pid, u["id"], lst, act)
    return {"ok": True, "items": lst, "active": act if any(x["id"] == act for x in lst) else None}


class PmLotsIn(Model):
    lots: dict[str, int]


class PmMoneyIn(Model):
    mode: str = Field(pattern="^(auto|mine)$")
    per_lot: dict[str, float] = {}                               # quant id → your money for 1 lot (₹, drawdown included)


@app.post("/api/portfolios/{pid}/money")
def pm_money(pid: int, body: PmMoneyIn, u=Depends(current)):
    """owner 2026-12-22: "an option to bring the manual amount per lot — that amount includes the drawdown — just multiply by the lots; keep the
    automatic amount as the default". Saved on the portfolio; "Money you need" and every compounding (the ways, your strategy, live) use it"""
    if len(body.per_lot) > 200 or any((not k.isdigit()) or not (0 <= v <= 1e10) for k, v in body.per_lot.items()):
        raise HTTPException(422, "An amount per lot is ₹0 – ₹1,000 Cr for a quant of this portfolio")
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        ids = {str(q_["id"]) for q_ in (p["quants"] or [])}
        pl = {k: round(float(v), 2) for k, v in body.per_lot.items() if k in ids and v > 0}
        c.execute("UPDATE lens_portfolios SET settings = settings || %s::jsonb, updated_at = now() WHERE id = %s AND user_id = %s",
                  (json.dumps({"money_mode": body.mode, "per_lot": pl}), pid, u["id"]))
    return {"ok": True, "money_mode": body.mode, "per_lot": pl}


@app.post("/api/portfolios/{pid}/compound/lots")
def pm_comp_lots(pid: int, body: PmLotsIn, u=Depends(current)):
    """owner 2026-12-18: "the Lots by quant table … based on the base lot size do the compound … if I change the lot size, re-analyse the
    compound for the new lots" — the analysis's own compounding (engine/pf.compound_for) again with 1× = the table's lots, on the stored day
    profits (no backtest is run again); kept in the analysis, so the research, your strategy's test and the page all read these lots"""
    import numpy as _np
    from .engine import pf as _pf
    _rate("pfcomp", str(u["id"]), 120, 3600)
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        run = c.execute("SELECT result FROM bt_runs WHERE id = %s AND user_id = %s", (p["last_run_id"], u["id"])).fetchone() if p["last_run_id"] else None
        res = (run or {}).get("result") or {}
        if res.get("version") != 2 or "matrix" not in res:
            raise HTTPException(409, "Analyse the portfolio first")
        ids = [q_["id"] for q_ in res["quants"]]
        if set(body.lots) - {str(i) for i in ids}:
            raise HTTPException(422, "A quant that is not in this analysis — analyse again")
        lots = _np.array([int(body.lots.get(str(i), 0)) for i in ids], float)
        if (lots < 0).any() or (lots > 1000).any() or not (lots > 0).any():
            raise HTTPException(422, "Lots are 0 – 1,000 for each quant, at least one quant with lots")
        days = res["matrix"]["days"]
        ym = [int(d_[:4]) * 12 + int(d_[5:7]) for d_ in days]
        cap = _np.array([math.floor(q_["capacity_med"]) if q_.get("capacity_med") is not None else math.inf for q_ in res["quants"]], float)
        cap = _np.where(_np.isfinite(cap), _np.maximum(cap, 1.0), _pf.INF)
        st = res.get("settings") or p["settings"] or {}
        comp = _pf.compound_for(_np.array(res["matrix"]["pnl"], float), lots, days, _np.array([m_ - ym[0] for m_ in ym], _np.int32),
                                float(st["capital"]), float(st["limit"]), cap, _np.array(res["matrix"]["money"], float),
                                {"compound_rules": (p["settings"] or {}).get("compound_rules"), "money_mode": (p["settings"] or {}).get("money_mode"),
                                 "per_lot": (p["settings"] or {}).get("per_lot"), "funded_use": (p["settings"] or {}).get("funded_use", 100)}, res["quants"], 2, "table")
        if not comp:
            raise HTTPException(422, "No lots to compound")
        c.execute("UPDATE bt_runs SET result = jsonb_set(result, '{compound}', %s::jsonb) WHERE id = %s AND user_id = %s",
                  (json.dumps(comp), p["last_run_id"], u["id"]))
    return {"compound": comp}


class PmUseIn(Model):
    use: int = Field(ge=10, le=100)


@app.post("/api/portfolios/{pid}/compound/use")
def pm_comp_use(pid: int, body: PmUseIn, u=Depends(current)):
    """owner 2026-12-23: "in the main itself give the option … only use the 70 or 80 %" — Profit-funded's share of the profit, saved on the portfolio
    (`funded_use`: every later analysis, Re-analyse for these lots and live auto-compound read it); the compounding worked out again at once for the
    lots it is on now (the stored day profits, seconds)"""
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        run = c.execute("SELECT result -> 'compound' -> 'lots1' AS l, result -> 'quants' AS q FROM bt_runs WHERE id = %s AND user_id = %s",
                        (p["last_run_id"], u["id"])).fetchone() if p["last_run_id"] else None
        if not run or not run["l"]:
            raise HTTPException(409, "Analyse the portfolio first")
        c.execute("UPDATE lens_portfolios SET settings = settings || %s::jsonb, updated_at = now() WHERE id = %s AND user_id = %s",
                  (json.dumps({"funded_use": body.use}), pid, u["id"]))
        lots = {str(q_["id"]): int(round(float(l_ or 0))) for q_, l_ in zip(run["q"], run["l"])}
    return pm_comp_lots(pid, PmLotsIn(lots=lots), u)


@app.post("/api/portfolios/{pid}/compound")
def pm_compound(pid: int, body: PmCompIn, u=Depends(current)):
    """owner 2026-12-17: "auto-compound in live … safe, aggressive … never wipe my investment" — on (a mode, the account's money) or off"""
    _live_user(u)
    with udb(u) as c:
        if not body.on:
            c.execute("UPDATE lens_portfolios SET settings = jsonb_set(settings, '{compound,on}', 'false'::jsonb) WHERE id = %s AND user_id = %s "
                      "AND settings ? 'compound'", (pid, u["id"]))
            return {"ok": True, "on": False}
        cmp_ = _pm_compound(c, pid, u["id"], body.mode, body.capital)
    return {"ok": True, "on": True, "size": cmp_["state"]["f"][0]}


@app.post("/api/portfolios/{pid}")
def pm_update(pid: int, body: PmIn, u=Depends(current)):
    with udb(u) as c:
        _pm(c, pid, u["id"])
        _pm_check(c, body, u["id"])
        old = (c.execute("SELECT settings FROM lens_portfolios WHERE id = %s", (pid,)).fetchone() or {}).get("settings") or {}
        new = body.settings.model_dump()
        if new.get("funded_use") is None:                        # set on Grow the size → Compare (its own route); a page save keeps it
            new.pop("funded_use", None)
            if old.get("funded_use"):
                new["funded_use"] = old["funded_use"]
        for k_ in ("compound", "compound_rules", "compound_saved", "compound_active"):   # the live compounder's state and your saved compound strategies: the server's
            if old.get(k_):                                      # own (set by their routes) — never from this page save
                new[k_] = old[k_]
        c.execute("UPDATE lens_portfolios SET name = %s, quants = %s, settings = %s, updated_at = now() WHERE id = %s AND user_id = %s",
                  (body.name, json.dumps([q.model_dump() for q in body.quants]), json.dumps(new), pid, u["id"]))
    return {"ok": True, "id": pid}


@app.post("/api/portfolios/{pid}/delete")
def pm_delete(pid: int, u=Depends(current)):
    with udb(u) as c:
        _pm(c, pid, u["id"])
        if c.execute("SELECT 1 FROM bt_runs WHERE kind IN ('portfolio', 'compres', 'pfdeep') AND user_id = %s AND (strategy ->> 'portfolio_id')::bigint = %s "
                     "AND status IN ('queued', 'running')", (u["id"], pid)).fetchone():
            raise HTTPException(409, "It is being analysed — wait for it to finish")
        c.execute("DELETE FROM bt_runs WHERE kind IN ('portfolio', 'compres', 'pfdeep') AND user_id = %s AND (strategy ->> 'portfolio_id')::bigint = %s", (u["id"], pid))
        c.execute("DELETE FROM lens_portfolios WHERE id = %s AND user_id = %s", (pid, u["id"]))
    return {"ok": True}


@app.post("/api/portfolios/{pid}/analyse")
def pm_analyse(pid: int, u=Depends(current)):
    with udb(u) as c:
        return _pm_analyse_start(c, u, pid)


def _pm_analyse_start(c, u, pid):
    """start a portfolio's analysis (the route, and the copy's background loop once its quants' backtests are done)"""
    p = _pm(c, pid, u["id"])
    c.execute("UPDATE lens_portfolios SET analyse_pending = false WHERE id = %s AND user_id = %s", (pid, u["id"]))
    if p["run_status"] in ("queued", "running"):
        return {"ok": True, "id": p["last_run_id"]}
    ids = [q["id"] for q in p["quants"]]
    rows = {r["id"]: r for r in c.execute("SELECT q.id, q.name, q.last_run_id, r.status FROM lens_quants q LEFT JOIN bt_runs r ON r.id = q.last_run_id "
                                           "WHERE q.user_id = %s AND q.id = ANY(%s)", (u["id"], ids)).fetchall()}
    missing = ["Q" + str(i) for i in ids if i not in rows]
    if missing:
        raise HTTPException(404, "These quants no longer exist: " + ", ".join(missing) + " — take them out of the portfolio")
    not_run = [f"Q{i} {rows[i]['name']}" for i in ids if rows[i]["status"] != "done"]
    if not_run:
        raise HTTPException(409, "Run these quants' backtests first: " + ", ".join(not_run[:4]))
    size = {q["id"]: q.get("size", 1) for q in p["quants"]}
    others = c.execute("SELECT q.id, q.name, q.last_run_id AS run_id FROM lens_quants q JOIN bt_runs r ON r.id = q.last_run_id "
                       "WHERE q.user_id = %s AND r.status = 'done' AND NOT (q.id = ANY(%s)) ORDER BY q.updated_at DESC LIMIT 500",
                       (u["id"], ids)).fetchall()
    job = {"portfolio_id": pid, **p["settings"],
           "quants": [{"id": i, "run_id": rows[i]["last_run_id"], "name": rows[i]["name"], "size": size[i]} for i in ids],
           "others": [dict(o) for o in others],
           # the luck check counts every finished quant of the person (engine/pf.py dsr); the search's evaluations (1 crore; pf.BUDGET)
           "n_trials": c.execute("SELECT count(*) AS n FROM lens_quants q JOIN bt_runs r ON r.id = q.last_run_id WHERE q.user_id = %s "
                                 "AND r.status = 'done'", (u["id"],)).fetchone()["n"]}
    if c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND " + _jq.OPEN_SQL, (u["id"],)).fetchone()["n"] >= PER_USER_OPEN:
        raise HTTPException(429, f"You already have {PER_USER_OPEN} backtests waiting or running — let one finish first")
    if c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"] >= ALL_OPEN:
        raise HTTPException(429, "Lens is busy right now — please try again in a minute")
    rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('portfolio', %s, %s, %s) RETURNING id",
                    (p["name"], json.dumps(job), u["id"])).fetchone()["id"]
    c.execute("UPDATE lens_portfolios SET last_run_id = %s, updated_at = now() WHERE id = %s", (rid, pid))
    return {"ok": True, "id": rid}


# ── copy between Lenses (owner 2026-12-23: "copy and paste the whole portfolio with the quants and the saved data … all the research of the
# local to the server … every quant will rerun with the server data"): transfer.py has the package; here the routes, the checks and the
# loop that re-runs the copied quants' backtests here (two at a time) and analyses a copied portfolio once its quants are done ──
from . import transfer as _tx                                                    # noqa: E402
from fastapi.responses import PlainTextResponse, StreamingResponse              # noqa: E402

IMPORT_AT_ONCE = 2                       # copied quants' backtests waiting or running at a time (a person's own runs keep their room)


def _tx_check(st):
    """a copied quant, as this Lens would take it: dates fitted to this Lens's data → (strategy, moved words | None); ValueError = left out"""
    try:
        w = date_window(_strat.normalize(st))
    except _strat.Invalid as e:
        raise ValueError(f"this Lens cannot run it: {e}")
    except Exception as e:                                                       # noqa: BLE001 — never stops the whole import
        raise ValueError(f"this Lens cannot read it ({type(e).__name__})")
    if w is None:
        raise ValueError(f"there is no backtest data for {st.get('index')} here yet")
    st2, moved = dict(st), []
    if str(st2.get("from", "")) < w[0]:
        moved.append(f"starts {w[0]} (was {st2.get('from')})")
        st2["from"] = w[0]
    if str(st2.get("to", "")) > w[1]:
        moved.append(f"ends {w[1]} (was {st2.get('to')})")
        st2["to"] = w[1]
    if str(st2.get("from", "")) > str(st2.get("to", "")):
        raise ValueError(f"its dates are outside the data here ({w[0]} to {w[1]})")
    st2, on_fut = _volsrc.fix(st2)
    if on_fut:
        moved.append(f"{', '.join(on_fut)} now on the future (an index has no volume)")
    try:
        _check_strategy(st2)
    except HTTPException as e:
        raise ValueError(str(e.detail))
    return st2, ("; ".join(moved) + f" — {w[2]}" if moved else None)


def _tx_pm(s):
    """a copied portfolio's settings, checked like a saved one's → the settings to store; ValueError = left out.
    Kept beside the page's settings (each checked): the saved compound strategies (`compound_saved`, `compound_active`, `compound_rules`)
    and the money per lot (`money_mode`, `per_lot`). Never copied: `compound` = the live compounder's state (live trading stays here)"""
    from .engine import pfcomp as _pc
    s = dict(s or {})
    s.pop("compound", None)
    extra = {k: s.pop(k) for k in ("compound_saved", "compound_active", "compound_rules", "money_mode", "per_lot") if k in s}
    try:
        m = PmSettings(**s)
    except Exception as e:                                                       # noqa: BLE001 — pydantic's message is long; one line
        raise ValueError(f"its settings do not fit this Lens ({str(e).splitlines()[0][:120]})")
    if m.sure not in (20, 100, 1000) or m.goal not in ("now", "balanced", "kelly", "steady", "lowvol", "leastdd", "diverse", "months") \
            or m.limit > m.capital or any(not 0 <= v <= 5 for v in m.slippage_q.values()):
        raise ValueError("its settings do not fit this Lens")
    out = json.loads(m.model_dump_json())
    if out.get("funded_use") is None:
        out.pop("funded_use", None)
    try:
        if extra.get("compound_rules") is not None:
            out["compound_rules"] = _pc.check_strategy(extra["compound_rules"])
        lst = extra.get("compound_saved")
        if isinstance(lst, list) and lst:
            keep = []
            for x in lst[:SAVED_MAX]:
                if isinstance(x, dict) and isinstance(x.get("id"), int) and isinstance(x.get("strategy"), dict):
                    keep.append({"id": x["id"], "name": str(x.get("name") or "My compound strategy")[:80], "strategy": _pc.check_strategy(x["strategy"]),
                                 "saved_at": x.get("saved_at"), "sum": x.get("sum")})
            if keep:
                out["compound_saved"] = keep
                act = extra.get("compound_active")
                out["compound_active"] = act if any(x["id"] == act for x in keep) else None
    except Exception as e:                                                       # noqa: BLE001
        raise ValueError(f"its saved compound strategy does not fit this Lens ({str(e)[:120]})")
    if extra.get("money_mode") in ("auto", "mine"):
        out["money_mode"] = extra["money_mode"]
        pl = extra.get("per_lot") or {}
        if isinstance(pl, dict) and len(pl) <= 200:
            out["per_lot"] = {k: round(float(v), 2) for k, v in pl.items() if str(k).isdigit() and isinstance(v, (int, float)) and 0 < v <= 1e10}
    return out


@app.get("/api/export")
def tx_export(pid: int | None = None, runs: bool = False, u=Depends(current)):
    """pid = Copy portfolio (the portfolio + its quants, as text for the clipboard); none = Export (every quant, folder and portfolio, and the
    optimizations when runs=1) as a gzip file"""
    _rate("export", str(u["id"]), 30, 3600)
    by = "server" if _runner.host() == "server" else "local"
    if pid is not None:
        with udb(u) as c:
            _pm(c, pid, u["id"])
            return PlainTextResponse("".join(_tx.export_lines(c, u["id"], by, [pid], runs=False)))

    def gen():
        with udb(u) as c:
            yield from _tx.gzip_chunks(_tx.export_lines(c, u["id"], by, None, runs=runs))
    name = f"lens-{by}-{date.today().isoformat()}.lenspack.gz"
    return StreamingResponse(gen(), media_type="application/gzip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"', "Content-Encoding": "identity", "Cache-Control": "no-store"})


def _tx_run(u, path, dry):
    _load_scripts()                                               # the commodity / stock scripts this Lens has
    try:
        with udb(u) as c:
            out = _tx.apply(c, u["id"], _tx.open_lines(path), _tx_check, _tx_pm)
            if dry:
                c.rollback()
    except _tx.Bad as e:
        raise HTTPException(422, str(e))
    out["dry"] = dry
    return out


@app.post("/api/import")
async def tx_import(request: Request, dry: bool = False, u=Depends(current)):
    """a package (the pasted text or the exported file, as the body) → this person's Lens. dry=1: the same import, rolled back — what would
    come across (the page sends the package without the optimization reports for this)"""
    _rate("import", str(u["id"]), 30, 3600)
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".lenspack")
    size = 0
    try:
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > _tx.MAX_UPLOAD:
                    raise HTTPException(413, "The package is too large")
                f.write(chunk)
        if not size:
            raise HTTPException(422, "Paste the copied text or choose the exported file first")
        return await run_in_threadpool(_tx_run, u, path, dry)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


@app.get("/api/import/status")
def tx_status(u=Depends(current)):
    with udb(u) as c:
        w = c.execute("SELECT count(*) AS n FROM lens_quants WHERE user_id = %s AND rerun_pending", (u["id"],)).fetchone()["n"]
        r = c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND kind = 'backtest' AND status IN ('queued', 'running')", (u["id"],)).fetchone()["n"]
        p = c.execute("SELECT count(*) AS n FROM lens_portfolios WHERE user_id = %s AND analyse_pending", (u["id"],)).fetchone()["n"]
    return {"waiting": w, "running": r, "portfolios": p}


def _tx_tick():
    """start the copied quants' backtests (IMPORT_AT_ONCE a person at a time, leaving Lens room) and analyse a copied portfolio once all its
    quants' backtests are done (one that failed: the portfolio waits for the person — "Analyse again" says which)"""
    _load_scripts()
    with pool.connection() as c:
        if not c.execute("SELECT pg_try_advisory_xact_lock(727303) AS ok").fetchone()["ok"]:
            return
        users = [r["user_id"] for r in c.execute("SELECT user_id FROM lens_quants WHERE rerun_pending UNION SELECT user_id FROM lens_portfolios "
                                                  "WHERE analyse_pending").fetchall()]
        if not users:
            return
        allopen = c.execute("SELECT count(*) AS n FROM bt_runs WHERE " + _jq.OPEN_SQL).fetchone()["n"]
        for uid in users:
            mine = c.execute("SELECT count(*) AS n FROM bt_runs WHERE user_id = %s AND status IN ('queued', 'running')", (uid,)).fetchone()["n"]
            room = min(IMPORT_AT_ONCE - mine, ALL_OPEN - 4 - allopen)
            if room > 0:
                for q in c.execute("SELECT id, name, strategy FROM lens_quants WHERE user_id = %s AND rerun_pending ORDER BY id LIMIT %s",
                                   (uid, room)).fetchall():
                    rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('backtest', %s, %s, %s, %s) RETURNING id",
                                    (q["name"], json.dumps(q["strategy"]), uid, q["id"])).fetchone()["id"]
                    c.execute("UPDATE lens_quants SET last_run_id = %s, rerun_pending = false WHERE id = %s", (rid, q["id"]))
                    allopen += 1
            for p in c.execute("SELECT id, quants FROM lens_portfolios WHERE user_id = %s AND analyse_pending", (uid,)).fetchall():
                ids = [int(x["id"]) for x in p["quants"]]
                st = {r["id"]: r for r in c.execute("SELECT q.id, q.rerun_pending, r.status FROM lens_quants q LEFT JOIN bt_runs r ON r.id = q.last_run_id "
                                                     "WHERE q.user_id = %s AND q.id = ANY(%s)", (uid, ids)).fetchall()}
                if any(i in st and (st[i]["rerun_pending"] or st[i]["status"] in ("queued", "running")) for i in ids):
                    continue
                if not all(i in st and st[i]["status"] == "done" for i in ids):
                    c.execute("UPDATE lens_portfolios SET analyse_pending = false WHERE id = %s", (p["id"],))
                    continue
                try:
                    with c.transaction():
                        _pm_analyse_start(c, {"id": uid}, p["id"])
                except HTTPException as e:
                    if e.status_code != 429:                              # (429 = busy: the next turn tries again)
                        c.execute("UPDATE lens_portfolios SET analyse_pending = false WHERE id = %s", (p["id"],))


def _tx_loop():
    while True:
        try:
            _tx_tick()
        except Exception as e:                                                   # noqa: BLE001 — the loop never stops
            print(f"copy re-runs: {e}", flush=True)
        time.sleep(15)


# ── the optimiser (owner 2026-11-21: "probability testing … brute force … to get the best one"): search a quant's settings. The quant
# itself never changes; a winner becomes a new quant through the normal Run (engine/optimise.py has the method) ──
class KnobIn(Model):
    path: list[str | int] = Field(min_length=3, max_length=9)
    values: list[float | str] = Field(min_length=1, max_length=10_000)          # numbers — or CPR level names (a level knob, owner 2026-11-28)
    also: list[list[str | int]] = Field([], max_length=3)               # numbers that take the same value (a straddle's other leg)
    label: str = Field("", max_length=300)                          # display only; a condition's full text can be long (owner 2026-12-20)
    scope: str = Field("both", pattern="^(both|entry|exit)$")          # an indicator in both the entry and the exit: vary it for one only
    create: bool = False                                                # a number the quant does not have yet (a leg's stop loss …): added for the search


class SmartAllow(Model):                                              # the smart optimizer's steps (engine/auto.py)
    remove: bool = True                                                  # conditions that give little value may go
    add: bool = True                                                     # one filter from the short list, only when needed
    target: bool = True                                                  # a target on the legs, only when needed
    # the genetic mutation (owner 2026-12-05: "add indicators and add indicators with Math as check boxes — it forcefully mutates with the Math"):
    # ind = it may add indicators to the Entry and the Exit (always — it builds the quant from them); math = the ready-made formulas and the
    # formulas it builds from the indicators' values too (off: plain indicators only). Stop loss and trailing are tried either way.
    ind: bool = True
    math: bool = True
    math_side: str = Field("both", pattern="^(entry|exit|both)$")    # (owner 2026-12-05: Math in the Entry, the Exit or both)
    more: bool = False                                                   # "More indicators" (2026-12-25): about 1,000 values to build from (genmut.more_pool)
    # owner 2026-12-05 ("only for Entry, or Exit, or both — default both; Exit = only the SL, TSL, target and the exit conditions"): what the
    # genetic mutation / optimization may change
    focus: str = Field("both", pattern="^(entry|exit|both)$")


class GoalTargets(Model):
    """owner 2026-12-15: the optional targets of two goals — empty = as before"""
    trades: int | None = Field(None, ge=1, le=100000)                    # "trades around N" (with Fewer trades)
    kelly: float | None = Field(None, ge=0, le=5)                        # "Kelly at least K" (with Good Kelly), on the 0 – 5 scale of the row


class PremIn(Model):                                                  # the Premium Finder (2026-12-24)
    leg: list[int] = Field(min_length=2, max_length=2)                  # [case index, leg index] — an option leg (its pair goes with it)
    from_: float = Field(alias="from", gt=0, le=100_000)
    to: float = Field(gt=0, le=100_000)
    step: float = Field(gt=0, le=100_000)
    split: bool = False                                                 # a pair's CE and PE searched apart (owner: "CE and PE work differently")
    deep: bool = False                                                  # every stored expiry, each over its whole stored dates


class OptIn(Model):
    second: SecondIn | None = None
    premfind: PremIn | None = None                                       # the Premium Finder's leg and premiums (method premfind)                                      # a second script (genetic optimization, mutation, adjustment research)
    knobs: list[KnobIn] = Field([], max_length=8)
    method: str = Field("auto", pattern="^(auto|grid|smart|smartauto|genmut|adjres|premfind)$")   # smartauto: the smart optimizer (round 55) — it chooses the numbers · adjres: the Adjustment Research (2026-12-15)
    allow: SmartAllow = SmartAllow()
    target: str = Field("smooth", pattern="^(smooth|sharpe|profit|kelly|ratio|win_pct)$")
    goals: list[str] | None = Field(None, max_length=8)                   # several goals in priority order (then the target is their score)
    goal_targets: GoalTargets | None = None
    slippage_pct: float | None = Field(None, ge=0, le=5)                  # the search's slippage on every entry and exit
    budget: int = Field(300, ge=20, le=_opt.SMART_MAX)
    oos_pct: int = Field(30, ge=10, le=50)
    min_trades: int = Field(20, ge=1, le=1000)
    only_better: bool = True                                             # only settings better than the current quant in every way (the default, owner 2026-11-27)
    recent_pct: int = Field(20, ge=5, le=50)                             # the recent part for the fade tag: the last N % of the days
    no_fade: bool = True                                                 # "Still strong lately": only settings without a recent fade (owner 2026-11-27)
    no_unseen_fade: bool = False                                         # 2026-12-27 remove the fade on the unseen days (optimise.Search.nuf): judged on the whole period
    focus: str | None = Field(None, pattern="^(trades|drawdown|profit|kelly)$")   # 2026-12-13 improve one thing, keep the rest (optimise.beat)
    must: list[str] | None = Field(None, max_length=8)                   # 2026-12-27 with a focus: the goals that must improve too (optimise.wins)
    lines: str = Field("both", pattern="^(both|spot|fut)$")             # 2026-12-31 the price lines the search reads: the index, its future, or both (engine/lines.py)
    steps: bool = False                                                  # step by step with both engines (engine/steps.py, owner 2026-12-26)
    aim: str = Field("better", pattern="^(better|fade)$")               # the smart optimizer: better in every way · remove the fade (owner 2026-11-27)
    corr_refs: list[int] | None = Field(None, max_length=10)             # 2026-12-13 the non-correlated finder: the quants to stay uncorrelated with
    corr_target: float = Field(0.3, ge=0.0, le=0.9)                      # … at most this correlation of daily P&L (the ranked days)
    period_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")   # 2026-12-13 the finder's questions: the period to search on
    period_to: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    # 2026-12-15 the Adjustment Research (engine/adjres.py): which families to try and each one's share of the budget (empty = equal)
    adj_focus: list[str] | None = Field(None, max_length=4)
    adj_shares: dict[str, int] | None = None
    adj_mode: str = Field("ready", pattern="^(ready|optimize|mutate)$")   # ready-made numbers · + Optimization · + Mutation (owner 2026-12-15)
    adj_math: bool = True                                                # (older requests: the Mutation's Math — now allow.math)
    adj_when: str = Field("after", pattern="^(after|any)$")
    tf_same: int | None = Field(None, ge=50, le=100)                     # the timeframe rule (owner 2026-12-15): at least this % on one interval             # a reverse trade only after your trade closes (the same money) · any time (owner 2026-12-15)


class PmBuildIn(Model):
    quant_id: int                                                # the quant the search starts from (any of yours)
    budget: int = Field(100000, ge=10000, le=_opt.SMART_MAX)
    lots: dict[int, int]                                         # the portfolio's lots on the page (its daily P&L at these lots is the reference)
    target: float = Field(0.3, ge=0.0, le=0.9)


@app.post("/api/portfolios/{pid}/build")
def pm_build(pid: int, body: PmBuildIn, u=Depends(current)):
    """owner 2026-12-17: "create a quant that brings more value to the portfolio — a new quant": the non-correlated finder from one of your
    quants, kept away from the WHOLE portfolio (its daily P&L at the lots on the page, every instrument) — engine/auto.py Smart._refs series"""
    _rate("optimise", str(u["id"]), 30, 3600)
    with udb(u) as c:
        p = _pm(c, pid, u["id"])
        run = c.execute("SELECT result FROM bt_runs WHERE id = %s AND user_id = %s", (p["last_run_id"], u["id"])).fetchone() if p["last_run_id"] else None
        res = (run or {}).get("result") or {}
        if res.get("version") != 2:
            raise HTTPException(409, "Analyse the portfolio first")
        ids = [q_["id"] for q_ in res["quants"]]
        if set(body.lots) - set(ids):
            raise HTTPException(422, "Lots only for the portfolio's own quants")
        n = [max(0, int(body.lots.get(i, 0))) for i in ids]
        if not any(n):
            raise HTTPException(422, "The portfolio has no lots")
        pnl = [round(sum(v * k for v, k in zip(row, n)), 2) for row in res["matrix"]["pnl"]]
        q = _quant(c, body.quant_id, u["id"])
        _check_strategy(q["strategy"])
        _vol_ok(q["strategy"])
        return _smart_start(c, q, OptIn(method="genmut", budget=body.budget, corr_target=body.target), u,
                            series={"days": res["matrix"]["days"], "pnl": pnl, "name": f"Portfolio “{p['name']}”", "pid": pid})


@app.post("/api/quants/{qid}/optimise")
def quant_optimise(qid: int, body: OptIn, u=Depends(current)):
    _rate("optimise", str(u["id"]), 30, 3600)
    with udb(u) as c:
        q = _quant(c, qid, u["id"])
        _check_strategy(q["strategy"])
        _vol_ok(q["strategy"])
        if body.method in ("smartauto", "genmut"):
            return _smart_start(c, q, body, u)
        if body.method == "adjres":
            return _adjres_start(c, q, body, u)
        if body.method == "premfind":                                    # owner 2026-12-25: removed from the Optimizer — its own app now
            raise HTTPException(422, "The Premium Finder has its own app now — open Premium Finder in the side menu")
        if body.second:
            raise HTTPException(422, "A second script is used by the genetic optimization, the genetic mutation, the adjustment research's Mutation "
                                     "and the LENS Agent — the manual optimizer only tries the numbers you choose")
        if not body.knobs:
            raise HTTPException(422, "Tick at least one number to optimize")
        try:
            strat, raw = _opt.split_scope(q["strategy"], [k.model_dump() for k in body.knobs])
            now = strat                                                  # the quant as it is (the "now" every setting is compared with)
            strat, raw = _opt.add_missing(strat, raw)                   # numbers it does not have yet (2026-12-24): added in a copy
            knobs = _opt.check_knobs(strat, raw)
        except _strat.Invalid as e:
            raise HTTPException(422, str(e))
        total = 1
        for k in knobs:
            total *= len(k["values"])
        if total < 2:
            raise HTTPException(422, "Give at least one number two or more values to try")
        if body.goals is not None and (not body.goals or any(g not in _opt.GOALS for g in body.goals) or len(set(body.goals)) != len(body.goals)):
            raise HTTPException(422, f"Goals are one or more of {', '.join(_opt.GOALS)}, each once")
        lim = _limits(c)
        method = body.method if body.method != "auto" else ("grid" if total <= lim["opt_max_combos"] else "smart")
        if method == "grid" and total > lim["opt_max_combos"]:
            raise HTTPException(422, f"{total:,} combinations — the admin allows at most {lim['opt_max_combos']:,} in one search. Use the smart search, "
                                     "fewer values, or ask the admin to raise it (Lens admin → Backtest data → Search limits)")
        if method == "smart" and body.budget > lim["opt_max_combos"]:
            raise HTTPException(422, f"The admin allows at most {lim['opt_max_combos']:,} tests in one search")
        slip = (lambda x: x if body.slippage_pct is None else {**x, "options": {**(x.get("options") or {}), "slippage_pct": body.slippage_pct}})
        base = slip(strat)
        job = {"base": base, **({"cur_base": slip(now)} if strat is not now else {}), "knobs": knobs, "method": method, "target": "score" if body.goals else body.target, "goals": body.goals or [],
               "oos_pct": body.oos_pct, "min_trades": body.min_trades, "only_better": body.only_better, "recent_pct": body.recent_pct,
               "no_fade": body.no_fade, **({"no_unseen_fade": True} if body.no_unseen_fade else {}), "budget": total if method == "grid" else min(body.budget, total), "seconds": int(lim["opt_max_hours"] * 3600),
               "request": body.model_dump(), **({"goal_targets": body.goal_targets.model_dump()} if body.goal_targets else {})}                     # the setup as asked: "Edit and run again" opens it filled in (owner 2026-11-27)
        place = _jq.gate(c, u, PER_USER_OPEN)
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('optimise', %s, %s, %s, %s) RETURNING id",
                        (f"Search: {q['name']}"[:80], json.dumps(job), u["id"], qid)).fetchone()["id"]
    return {"ok": True, "id": rid, "queued": place}


def _lines_of(want, index, a, b):
    """which price lines a new search reads: both, unless its future is not stored for the whole period, or the person chose one"""
    try:
        return _lines.choose(want, index, a, b)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/lines")
def price_lines(index: str = Query(pattern=r"^[A-Z0-9&\-_]{1,30}$"), a: str = Query(alias="from", pattern=r"^\d{4}-\d{2}-\d{2}$"),
                b: str = Query(alias="to", pattern=r"^\d{4}-\d{2}-\d{2}$"), u=Depends(current)):
    """the price lines a search on this script and period can read, and why not the future"""
    if index not in fy.INDICES:
        raise HTTPException(404, "No such script")
    have = list(_lines.available(index, a, b))
    return {"lines": have, "kind": _second.kind_of(index), "why": None if "fut" in have else _lines.why_not_fut(index, a, b)}


def _connect_goals(body):
    """the two choosers together (owner 2026-12-27): the main goal at the top decides, the goals ticked at the bottom are conditions — each must
    be better than the quant now. → the request as asked (for "Edit and run again")"""
    asked = body.model_dump()
    if body.focus:
        must = body.must or []
        if any(g not in _opt.GOALS for g in must) or len(set(must)) != len(must) or body.focus in must:
            raise HTTPException(422, f"What must improve too: any of {', '.join(g for g in _opt.GOALS if g != body.focus)}, each once")
        body.must = must
        body.goals, body.aim = [body.focus, *must], "better"
    else:
        body.must = None
    return asked


def _smart_start(c, q, body, u, series=None):
    """the smart optimizer (owner 2026-11-27): it chooses the numbers itself — the budget is the settings it may test in all"""
    lim = _limits(c)
    if not 10_000 <= body.budget <= lim["opt_max_combos"]:
        raise HTTPException(422, f"The {'genetic mutation' if body.method == 'genmut' else 'genetic optimization'} tests between 10,000 and "
                                 f"{lim['opt_max_combos']:,} settings (the admin's limit)")
    if body.goals is not None and (not body.goals or any(g not in _opt.GOALS for g in body.goals) or len(set(body.goals)) != len(body.goals)):
        raise HTTPException(422, f"Goals are one or more of {', '.join(_opt.GOALS)}, each once")
    strat = q["strategy"]
    base = strat if body.slippage_pct is None else {**strat, "options": {**(strat.get("options") or {}), "slippage_pct": body.slippage_pct}}
    if body.period_from or body.period_to:                          # a period asked for (the finder's questions): inside the stored data
        f_, t_ = body.period_from or base["from"], body.period_to or base["to"]
        w = date_window(_strat.normalize({**base, "from": f_, "to": t_}))
        if w and (f_ < w[0] or t_ > w[1]):
            raise HTTPException(422, f"Choose dates from {w[0]} to {w[1]} ({w[2]})")
        if f_ >= t_:
            raise HTTPException(422, "The period's start must be before its end")
        base = {**base, "from": f_, "to": t_}
    base, second = _with_second(base, body.second)
    gm = body.method == "genmut"                                    # the genetic mutation optimizer (engine/genmut.py, owner 2026-11-29)
    if gm and not body.allow.ind:
        raise HTTPException(422, "Tick “Add indicators” — the genetic mutation builds the quant by adding indicators. To tune only your own "
                                 "numbers, use the genetic optimization")
    asked = _connect_goals(body)                                    # improve one thing (optimise.beat) + the ticked conditions
    job = {"base": base, "knobs": [], "method": "genmut" if gm else "smartauto", "target": "score", "goals": body.goals or ["smooth", "drawdown", "profit"],
           "oos_pct": body.oos_pct, "min_trades": body.min_trades, "only_better": body.only_better, "recent_pct": body.recent_pct,
           "no_fade": body.no_fade, **({"no_unseen_fade": True} if body.no_unseen_fade else {}), "budget": body.budget, "allow": body.allow.model_dump(), "seconds": int(lim["opt_max_hours"] * 3600), "request": asked,
           **({"tf_same": body.tf_same} if body.tf_same else {}),
           "aim": body.aim, **({"focus": body.focus, "must": body.must} if body.focus else {}), **({"second": second} if second else {}),
           **({"goal_targets": body.goal_targets.model_dump()} if body.goal_targets else {})}
    job["lines"] = _lines_of(body.lines, base["index"], base["from"], base["to"])
    if body.steps and not body.corr_refs and not series:            # small steps, the two engines in turns, from this quant
        if body.budget < 20_000:
            raise HTTPException(422, "Step by step needs at least 20,000 settings")
        job["method"], job["steps"] = "steps", True
    if body.corr_refs:                                              # owner 2026-12-13: "a non-correlated strategy against the quant … same segment and type"
        if not gm:
            raise HTTPException(422, "The non-correlated finder runs on the genetic mutation (it adds and removes indicators)")
        refs = c.execute("SELECT id, name, strategy FROM lens_quants WHERE id = ANY(%s) AND user_id = %s", (body.corr_refs, u["id"])).fetchall()
        if len(refs) != len(set(body.corr_refs)):
            raise HTTPException(404, "A reference quant was not found")
        bad = [r["name"] for r in refs if r["strategy"].get("index") != strat.get("index")]
        if bad:
            raise HTTPException(422, f"Only quants of the same instrument ({strat.get('index')}) can be references: {', '.join(bad)}")
        job["corr"] = {"refs": [r["strategy"] for r in refs], "names": [f"Q{r['id']} · {r['name']}" for r in refs], "target": body.corr_target}
        job["method"] = "corrfind"                                  # the whole finder: mutation + optimization in stages (engine/corrfind.py)
        job["aim"] = "better"                                       # (what matters most, the conditions, the targets and "no fade on the unseen days" stay: 2026-12-30)
    elif series:                                                    # 2026-12-17 the portfolio manager: away from the whole portfolio
        if not gm:
            raise HTTPException(422, "The finder runs on the genetic mutation")
        job["corr"] = {"refs": [], "series": {"days": series["days"], "pnl": series["pnl"]}, "names": [series["name"]], "target": body.corr_target,
                       "portfolio": series["pid"]}
        job["method"] = "corrfind"
        job.pop("focus", None)
        job["aim"] = "better"
    place = _jq.gate(c, u, PER_USER_OPEN)
    rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('optimise', %s, %s, %s, %s) RETURNING id",
                    (f"{'For the portfolio' if series else 'Non-correlated' if body.corr_refs else 'Step by step' if job['method'] == 'steps' else 'Genetic mutation' if gm else 'Genetic'}: {q['name']}"[:80], json.dumps(job), u["id"], q["id"])).fetchone()["id"]
    return {"ok": True, "id": rid, "queued": place}


def _with_second(base, sec):
    """a second script asked for → (the quant with its research period cut to where the second script's data is complete, the job's
    "second") — or (base, None). The quant's own dates are checked first, as before"""
    if not sec:
        return base, None
    try:
        n = _strat.normalize(base)
        out = _second.check(n["index"], sec.model_dump(), base["from"], base["to"], n["warmup"]["days"])
        from .engine import auto as _auto
        out["own"] = _auto.sec_count(base, out["script"])            # (conditions the quant already has on it: its own — never counted against the share)
    except _strat.Invalid as e:
        raise HTTPException(422, str(e))
    except _second.Bad as e:
        raise HTTPException(422, str(e))
    return {**base, "from": out["from"], "to": out["to"]}, out


@app.get("/api/second/options")
def second_options(index: str = Query(pattern=r"^[A-Z0-9&\-_]{1,30}$"), u=Depends(current)):
    """the scripts a quant on `index` may take as its second one in the research (its market's, the parent first), each with its price
    lines and where their data is complete"""
    if index not in fy.INDICES:
        raise HTTPException(404, "No such script")
    return {"index": index, "kind": _second.kind_of(index), "warm": _second.WARM, "min_days": _second.MIN_DAYS, "pct_max": _second.PCT_MAX, "pct": _second.PCT_DEFAULT,
            "scripts": _second.options(index)}


class SecondAsk(Model):
    """the picker asks before the research starts: the exact research period with this second script"""
    second: SecondIn
    quant_id: int | None = None                                         # a quant's research (its index, dates and warm-up) …
    index: str | None = Field(None, pattern=r"^[A-Z0-9&\-_]{1,30}$")   # … or the LENS Agent's script and period
    period_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    period_to: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@app.post("/api/second/check")
def second_check(body: SecondAsk, u=Depends(current)):
    """the research period with this second script (cut to where its data is complete) and why — the same rule the start uses"""
    _rate("second", str(u["id"]), 600, 3600)
    if body.quant_id is not None:
        with udb(u) as c:
            q = _quant(c, body.quant_id, u["id"])
        base = q["strategy"]
        if body.period_from or body.period_to:                      # (the finder's own period)
            base = {**base, "from": body.period_from or base["from"], "to": body.period_to or base["to"]}
        b2, out = _with_second(base, body.second)
        return out
    if not body.index or body.index not in fy.INDICES or not body.period_from or not body.period_to:
        raise HTTPException(422, "Choose the script and the period first")
    try:
        return _second.check(body.index, body.second.model_dump(), body.period_from, body.period_to)
    except _second.Bad as e:
        raise HTTPException(422, str(e))


def _premfind_start(c, q, body, u):
    """the Premium Finder (owner 2026-12-24: "the most liquid premium … one more engine that goes through all the premiums"): one option leg
    backtested at each premium; every trade's contract liquidity read (engine/premfind.py)"""
    from .engine import premfind as _pf
    p = body.premfind
    if p is None:
        raise HTTPException(422, "Pick the option leg and the premiums to try")
    legs = {(ci, li) for ci, li, _, _ in _pf.option_legs(q["strategy"], p.split)}
    if tuple(p.leg) not in legs:
        raise HTTPException(422, "Pick an option leg of this quant (a leg on an indicator's contract keeps it)")
    if p.to < p.from_:
        raise HTTPException(422, "The premiums run from a lower to a higher ₹")
    n = int((p.to - p.from_) / p.step + 1e-9) + 1
    if n < 2:
        raise HTTPException(422, "Give at least two premiums to try (from, to and a step)")
    if n > _pf.MAX_VALUES:
        raise HTTPException(422, f"{n} premiums — at most {_pf.MAX_VALUES} in one run (a larger step)")
    base = q["strategy"] if body.slippage_pct is None else {**q["strategy"], "options": {**(q["strategy"].get("options") or {}), "slippage_pct": body.slippage_pct}}
    sets = None
    if p.deep:                                                      # the deep search: every expiry stored for the index, each over its own dates
        ci, li = p.leg
        sets = []
        for kind in _pf.EXPIRIES:
            try:
                ns = _strat.normalize(_pf.set_dates(base, {"kind": kind, "from": base["from"], "to": base["to"]}, ci, li))
                w = date_window(ns)
            except (HTTPException, ValueError, _strat.Invalid):
                continue
            if not w:
                continue
            n_days = sum(1 for d in _blocks.trading_days(ns["index"]) if w[0] <= str(d) <= w[1])
            if n_days >= _pf.MIN_SET_DAYS:
                sets.append({"kind": kind, "from": w[0], "to": w[1], "days": n_days})
        if not sets:
            raise HTTPException(422, "No expiry of this index has enough stored option data for a deep search — switch the deep search off")
    job = {"base": base, "knobs": [], "method": "premfind", "premfind": {"leg": list(p.leg), "from": p.from_, "to": p.to, "step": p.step,
                                                                        "split": p.split, "sets": sets},
           "goals": [], "target": "score", "request": body.model_dump(by_alias=True)}
    place = _jq.gate(c, u, PER_USER_OPEN)
    rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('optimise', %s, %s, %s, %s) RETURNING id",
                    (f"Premium Finder: {q['name']}"[:80], json.dumps(job), u["id"], q["id"])).fetchone()["id"]
    return {"ok": True, "id": rid, "queued": place}


def _adjres_start(c, q, body, u):
    """the Adjustment Research (owner 2026-12-15: "the money from the adjustment legs … in my control rather than the random loops"): the
    quant's entry, exit and legs stay as they are; ready-made adjustments (reverse trade, quick exit, scaling, straddle / strangle repair) are
    added and only their numbers searched, each family within its share of the budget"""
    from .engine import adjres as _adj
    lim = _limits(c)
    if not 1_000 <= body.budget <= lim["opt_max_combos"]:
        raise HTTPException(422, f"The Adjustment Research tests between 1,000 and {lim['opt_max_combos']:,} settings (the admin's limit)")
    if body.goals is not None and (not body.goals or any(g not in _opt.GOALS for g in body.goals) or len(set(body.goals)) != len(body.goals)):
        raise HTTPException(422, f"Goals are one or more of {', '.join(_opt.GOALS)}, each once")
    focus = body.adj_focus or list(_adj.ORDER)
    asked = _connect_goals(body)                                    # improve one thing (optimise.beat) + the ticked conditions
    if any(f not in _adj.FAMS for f in focus) or len(set(focus)) != len(focus):
        raise HTTPException(422, f"Choose the adjustments from: {', '.join(_adj.FAMS.values())}")
    sh = body.adj_shares or {}
    if any(k not in focus or not 0 <= v <= 100 for k, v in sh.items()):
        raise HTTPException(422, "Each share is 0 – 100 % and belongs to a chosen adjustment")
    strat = q["strategy"]
    base = strat if body.slippage_pct is None else {**strat, "options": {**(strat.get("options") or {}), "slippage_pct": body.slippage_pct}}
    if body.second and body.adj_mode != "mutate":
        raise HTTPException(422, "In the adjustment research the second script is used by the Mutation (it adds conditions to the adjustments) "
                                 "— choose Mutation after the ready-made search")
    base, second = _with_second(base, body.second)
    s0 = _strat.normalize(base)
    why = {f: _adj.family_ways(base, s0, f, body.adj_when)[1] for f in focus}
    if all(why.values()):                                           # (none of the chosen ones fits this quant — said before it starts)
        raise HTTPException(422, "None of the chosen adjustments fits this quant: " + "; ".join(f"{_adj.FAMS[f]} — {w}" for f, w in why.items()))
    job = {"base": base, "knobs": [], "method": "adjres", "target": "score", "goals": body.goals or ["profit", "drawdown", "smooth"],
           "oos_pct": body.oos_pct, "min_trades": body.min_trades, "only_better": body.only_better, "recent_pct": body.recent_pct,
           "no_fade": body.no_fade, **({"no_unseen_fade": True} if body.no_unseen_fade else {}), "budget": body.budget, "seconds": int(lim["opt_max_hours"] * 3600), "request": asked,
           "adj_focus": focus, "adj_shares": sh, "adj_mode": body.adj_mode, "adj_when": body.adj_when, "aim": body.aim, "focus": body.focus, "must": body.must,
           **({"second": second} if second else {}),
           **({"tf_same": body.tf_same} if body.tf_same else {}),
           "allow": {**body.allow.model_dump(), **({"math": body.adj_math} if body.adj_mode == "mutate" and not body.adj_math else {})},
           **({"goal_targets": body.goal_targets.model_dump()} if body.goal_targets else {})}
    job["lines"] = _lines_of(body.lines, base["index"], base["from"], base["to"])
    place = _jq.gate(c, u, PER_USER_OPEN)
    rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id, quant_id) VALUES ('optimise', %s, %s, %s, %s) RETURNING id",
                    (f"Adjustment research: {q['name']}"[:80], json.dumps(job), u["id"], q["id"])).fetchone()["id"]
    return {"ok": True, "id": rid, "queued": place}


@app.get("/api/quants/{qid}/adjustments")
def quant_adjustments(qid: int, u=Depends(current)):
    """the quant's own adjustments as the Adjustment Research senses them (owner 2026-12-15: "it must sense my existing reversal"): each unit
    (an adjustment that opens a leg + the ones that close it, or one that only closes your legs) with its family and plain words"""
    from .engine import adjres as _adj
    with udb(u) as c:
        q = _quant(c, qid, u["id"])
    try:
        _strat.normalize(q["strategy"])
        us = _adj.units(q["strategy"])                           # (as saved: the indicators' and Signals' own names in the words)
    except _strat.Invalid:
        us = []
    return {"units": [{"fam": x["fam"], "fam_name": _adj.UNIT_FAMS.get(x["fam"], x["fam"]), "name": x["name"], "words": x["words"], "after": x["after"]}
                      for x in us]}


def _limits(c):
    return c.execute("SELECT opt_max_combos, opt_max_hours, dl_at_once, engine_workers, search_cores, machine, profile, updated_by, updated_at FROM lens_limits "
                     "WHERE id = 1").fetchone() or {"opt_max_combos": 200000, "opt_max_hours": 12}


@app.get("/api/quants/{qid}/optimise")
def quant_optimise_list(qid: int, u=Depends(current)):
    with udb(u) as c:
        _quant(c, qid, u["id"])
        return c.execute("SELECT id, status, progress, message, created_at, ended_at, ms, starred, origin, strategy -> 'target' AS target, strategy -> 'method' AS method, "
                         "(SELECT jsonb_agg(k -> 'label') FROM jsonb_array_elements(strategy -> 'knobs') k) AS knobs, strategy -> 'goals' AS goals, "
                         "strategy -> 'corr' -> 'names' AS corr, strategy -> 'adj_mode' AS adj_mode, strategy -> 'budget' AS budget, result -> 'summary' AS summary "
                         "FROM bt_runs WHERE quant_id = %s AND user_id = %s AND kind = 'optimise' ORDER BY id DESC LIMIT 200", (qid, u["id"])).fetchall()


@app.get("/api/opt/{rid}")
def optimise_get(rid: int, u=Depends(current)):
    with udb(u) as c:
        r = c.execute("SELECT id, status, progress, message, created_at, started_at, ended_at, ms, quant_id, starred, origin, strategy, result, "
                      "(SELECT tested FROM opt_checkpoints k WHERE k.run_id = bt_runs.id) AS resume_from FROM bt_runs "
                      "WHERE id = %s AND kind = 'optimise' AND user_id = %s", (rid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "No such search")
    return r


@app.get("/api/opt/{rid}/rows")
def optimise_rows(rid: int, request: Request, view: str = Query("req", pattern="^[a-z]{1,12}$"), u=Depends(current)):
    """one list of a finished optimization's settings, up to 1,000 (owner 2026-12-27, engine/views.py) — kept as gzip and sent as it is"""
    with udb(u) as c:
        r = c.execute("SELECT v.data FROM opt_views v JOIN bt_runs b ON b.id = v.run_id WHERE v.run_id = %s AND v.view = %s AND b.user_id = %s",
                      (rid, view, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "This list was not kept for this optimization")
    data = bytes(r["data"])
    if "gzip" not in (request.headers.get("accept-encoding") or ""):
        import gzip
        return Response(gzip.decompress(data), media_type="application/json")
    return Response(data, media_type="application/json", headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})


class OptEdit(Model):
    starred: bool


@app.post("/api/opt/{rid}")
def optimise_star(rid: int, body: OptEdit, u=Depends(current)):
    """keep an optimizer run as a favourite (owner 2026-11-25: "I can favourite / bookmark a run")"""
    _rate("quant", str(u["id"]), 300, 3600)
    with udb(u) as c:
        r = c.execute("UPDATE bt_runs SET starred = %s WHERE id = %s AND kind = 'optimise' AND user_id = %s RETURNING id", (body.starred, rid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "No such search")
    return {"ok": True, "starred": body.starred}


# ── account (as in Hyperplane: details + password) ──
class ProfileIn(Model):
    name: str | None = Field(None, max_length=60)               # (ignored: the name and the password are set in lens/.env)
    phone: str = Field("", max_length=24)


@app.post("/api/account/profile")
def account_profile(body: ProfileIn, u=Depends(current)):
    if body.phone and not PHONE_RE.match(body.phone):
        raise _field("phone", "Please enter a valid mobile number.")
    with udb(u) as c:
        c.execute("UPDATE lens_users SET phone = %s WHERE id = %s", (body.phone, u["id"]))
    return {"ok": True}


# ── the Premium Finder app (owner 2026-12-25: "move the premium finder into its own app … every script that has options, stock or commodity, with a
# filter … the table brings the best premium: weekly CE / PE, monthly CE / PE … a Premium Finder button: script, CE or PE, from / to with steps")
# engine/pfmarket.py; the best premiums of every script are shared (market data) in pf_best, refreshed by one "all" job whenever a script's
# backtest data is newer than what pf_best read; a person's own search is a bt_runs row of kind pfmkt (mode "one").
PF_MAX_VALUES = 200


class PfRunIn(Model):
    script: str = Field(min_length=1, max_length=40)
    cp: str = Field("both", pattern="^(CE|PE|both)$")
    from_: float | None = Field(None, alias="from", gt=0, le=1_000_000)
    to: float | None = Field(None, gt=0, le=1_000_000)
    step: float | None = Field(None, gt=0, le=1_000_000)
    lots: float = Field(10, gt=0, le=10_000)
    side: str = Field("buy", pattern="^(buy|sell)$")
    kinds: list[str] = Field(["weekly", "monthly"], min_length=1, max_length=2)


def _pf_scripts():
    """every script whose backtest data holds options: name, market, group, its kinds, built_at"""
    out = {}
    for k, v in _blocks.summaries().items():
        if not v.get("with_options"):
            continue
        g = (fy.INDICES.get(k) or {}).get("grp") or ""
        grp = "delta" if _session.is_delta(k) else "commodity" if _session.of(k)["kind"] == "mcx" else "index" if (k in fy.BASE_INDICES or g == "index") else "stock"
        out[k] = {"idx": k, "name": (fy.INDICES.get(k) or {}).get("name", k), "grp": grp, "weekly": bool(v.get("weekly")),
                  "monthly": bool(v.get("monthly")), "built_at": v.get("built_at"), "opt_first": v.get("opt_first"), "opt_last": v.get("opt_last")}
    return out


def _pf_queue_all(c, scripts):
    """one shared refresh job (no one's: queued through the owner login) unless one is waiting / running"""
    busy = c.execute("SELECT id FROM bt_runs WHERE kind = 'pfmkt' AND status IN ('queued', 'running') AND strategy ->> 'mode' = 'all' LIMIT 1").fetchone()
    if busy:
        return busy["id"]
    return c.execute("INSERT INTO bt_runs (kind, name, strategy) VALUES ('pfmkt', 'Premium Finder · every script', %s) RETURNING id",
                     (json.dumps({"mode": "all", "scripts": scripts}),)).fetchone()["id"]


@app.get("/api/pf/list")
def pf_list(u=Depends(current)):
    sc = _pf_scripts()
    with pool.connection() as c:                                 # pf_best is shared; the refresh job belongs to no one
        rows = c.execute("SELECT idx, kname, cp, summary, built_at, updated_at FROM pf_best").fetchall()
        have = {}
        for r in rows:
            have.setdefault(r["idx"], {})[f"{r['kname']}_{r['cp']}"] = {**r["summary"], "built_at": r["built_at"], "at": r["updated_at"].isoformat()}
        stale = [k for k, v in sc.items() if k not in have or any((x.get("built_at") or "") != (v["built_at"] or "") for x in have[k].values())]
        job = c.execute("SELECT id, status, progress, message, ended_at FROM bt_runs WHERE kind = 'pfmkt' AND strategy ->> 'mode' = 'all' ORDER BY id DESC LIMIT 1").fetchone()
        failed_lately = job and job["status"] == "failed" and job["ended_at"] and (datetime.now(fy.IST) - job["ended_at"]).total_seconds() < 3600
        if stale and not (job and job["status"] in ("queued", "running")) and not failed_lately:   # a failed refresh waits an hour (or Refresh)
            jid = _pf_queue_all(c, stale)
            job = {"id": jid, "status": "queued", "progress": 0, "message": ""}
    return {"scripts": [{**v, "cells": have.get(k, {}), "stale": k in stale} for k, v in sorted(sc.items(), key=lambda kv: (["index", "stock", "commodity", "delta"].index(kv[1]["grp"]), kv[0]))],
            "job": job and {k: job[k] for k in ("id", "status", "progress", "message")}, "max_values": PF_MAX_VALUES}


@app.post("/api/pf/refresh")
def pf_refresh(u=Depends(current)):
    with pool.connection() as c:
        return {"id": _pf_queue_all(c, list(_pf_scripts()))}


@app.get("/api/pf/best/{idx}/{kname}/{cp}")
def pf_best(idx: str, kname: str, cp: str, u=Depends(current)):
    if kname not in ("weekly", "monthly") or cp not in ("CE", "PE"):
        raise HTTPException(404, "Not found")
    with pool.connection() as c:
        r = c.execute("SELECT report, updated_at FROM pf_best WHERE idx = %s AND kname = %s AND cp = %s", (idx, kname, cp)).fetchone()
    if not r:
        raise HTTPException(404, "Not worked out yet — it is being prepared")
    return {"report": r["report"], "at": r["updated_at"].isoformat()}


@app.post("/api/pf/run")
def pf_run(body: PfRunIn, u=Depends(current)):
    sc = _pf_scripts()
    if body.script not in sc:
        raise HTTPException(422, "Pick a script whose options are stored")
    if any(k not in ("weekly", "monthly") for k in body.kinds):
        raise HTTPException(422, "Expiry: weekly or monthly")
    p = {"mode": "one", "script": body.script, "cp": body.cp, "lots": body.lots, "side": body.side, "kinds": body.kinds}
    if body.from_ is not None or body.to is not None or body.step is not None:
        if None in (body.from_, body.to, body.step):
            raise HTTPException(422, "Give from, to and step — or none of them for the automatic range")
        if body.to <= body.from_:
            raise HTTPException(422, "To must be above From")
        n = int((body.to - body.from_) / body.step + 1e-9) + 1
        if n < 2 or n > PF_MAX_VALUES:
            raise HTTPException(422, f"{n} premiums — between 2 and {PF_MAX_VALUES}; change the step")
        p.update({"from": body.from_, "to": body.to, "step": body.step})
    with udb(u) as c:
        if c.execute("SELECT count(*) AS n FROM bt_runs WHERE kind = 'pfmkt' AND user_id = %s AND status IN ('queued', 'running')", (u["id"],)).fetchone()["n"] >= 2:
            raise HTTPException(429, "Two searches are already running — wait for one to finish")
        rid = c.execute("INSERT INTO bt_runs (kind, name, strategy, user_id) VALUES ('pfmkt', %s, %s, %s) RETURNING id",
                        (f"Premium Finder · {body.script}", json.dumps(p), u["id"])).fetchone()["id"]
    return {"id": rid}


@app.get("/api/pf/runs")
def pf_runs(u=Depends(current)):
    with udb(u) as c:
        rows = c.execute("SELECT id, status, progress, message, strategy, created_at, ms FROM bt_runs WHERE kind = 'pfmkt' AND user_id = %s "
                         "ORDER BY id DESC LIMIT 30", (u["id"],)).fetchall()
    return [{"id": r["id"], "status": r["status"], "progress": r["progress"], "message": r["message"], "script": r["strategy"].get("script"),
             "cp": r["strategy"].get("cp"), "range": [r["strategy"].get(k) for k in ("from", "to", "step")], "at": r["created_at"].isoformat(), "ms": r["ms"]}
            for r in rows]


@app.get("/api/pf/runs/{rid}")
def pf_run_get(rid: int, u=Depends(current)):
    with udb(u) as c:
        r = c.execute("SELECT id, status, progress, message, strategy, result, created_at FROM bt_runs WHERE id = %s AND kind = 'pfmkt' AND user_id = %s",
                      (rid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return {k: (r[k].isoformat() if k == "created_at" else r[k]) for k in ("id", "status", "progress", "message", "strategy", "result", "created_at")}


@app.post("/api/pf/runs/{rid}/delete")
def pf_run_delete(rid: int, u=Depends(current)):
    with udb(u) as c:
        c.execute("UPDATE bt_runs SET status = 'cancelled' WHERE id = %s AND kind = 'pfmkt' AND user_id = %s AND status IN ('queued', 'running')", (rid, u["id"]))
        n = c.execute("DELETE FROM bt_runs WHERE id = %s AND kind = 'pfmkt' AND user_id = %s AND status NOT IN ('queued', 'running')", (rid, u["id"])).rowcount
    return {"ok": True, "deleted": n}

