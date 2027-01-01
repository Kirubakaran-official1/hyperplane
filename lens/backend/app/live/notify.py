"""Lens Live — alerts to Telegram (2026-12-11, before production). Lens's own bot settings (lens/.env: LENS_TELEGRAM_TOKEN, LENS_TELEGRAM_CHAT
— never Hyperplane's config): an order refused, a position mismatch, a trade not taken, both feeds down in the session, a deployment that
cannot step. The same text is sent once in 10 minutes; at most 20 a minute; sending never blocks or breaks trading (a thread, errors kept)."""
import asyncio
import json
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

_SENT = {}
_RECENT = []
_LOCK = threading.Lock()
errors = []


def on():
    return bool(os.environ.get("LENS_TELEGRAM_TOKEN") and os.environ.get("LENS_TELEGRAM_CHAT"))


_ADMIN = {}
_BG = ThreadPoolExecutor(1, thread_name_prefix="notify")          # asked from the event loop (orders, stops): done here, never waited for (2026-12-26)


def _behind(fn, *a, **k):
    """in the event loop → on the notify thread (→ True), else not (→ False: the caller does it itself)"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    if _BG._work_queue.qsize() < 500:
        _BG.submit(fn, *a, **k)
    return True


def for_admin(uid):
    """multi-tenant (2026-12-15): Lens's Telegram chat is the admin's — a person's own alert goes there only when that person is an admin
    (their Inbox always gets it); uid None = a system alert (feeds, disk, data sign-in)"""
    if uid is None:
        return True
    hit = _ADMIN.get(uid)
    if hit and time.time() - hit[1] < 60:
        return hit[0]
    try:
        from ..db import pool
        with pool.connection() as c:
            v = bool(c.execute("SELECT 1 FROM lens_effective_permissions WHERE user_id = %s AND key = 'inbox:system'", (uid,)).fetchone())
    except Exception:                                            # noqa: BLE001 — unknown: not sent
        v = False
    _ADMIN[uid] = (v, time.time())
    return v


def inbox(uid, cat, kind, title, body=None, ref=None, key=None, sev="info"):
    """a notice in the Inbox (lens/backend/app/inbox.py) — uid "admins" = every admin; never raises, never blocks trading"""
    if _behind(inbox, uid, cat, kind, title, body, ref, key, sev):
        return True
    try:
        from .. import inbox as ib
        from ..db import pool
        with pool.connection() as c:
            if uid == "admins":
                ib.post_admins(c, cat, kind, title, body, ref, key, sev)
            elif uid is not None:
                ib.post(c, uid, cat, kind, title, body, ref, key, sev)
        return True
    except Exception as e:                                       # noqa: BLE001
        errors.append(f"{time.strftime('%H:%M:%S')} inbox {type(e).__name__}: {str(e)[:80]}")
        del errors[:-20]
        return False


def left_behind(dep, name, uid, left):
    """a quant stopped or deleted while it still held something (left = ["65 × NIFTY…"]): said to its owner — by the service, and by the delete
    itself (main.deployment_act), so that a restart in between never swallows it (2026-12-26)"""
    text = (f"{name} #{dep} was stopped or deleted while it still held {', '.join(left)} — Lens does not look after it any more: check the "
            "broker and close it there, and cancel its stop / target order there too")
    inbox(uid, "safety", "left", f"{name}: still held at the broker", {"text": text}, {"dep": dep}, key=f"left-{dep}", sev="alert")
    send(text, key=f"left:{dep}", every=3600, uid=uid)


def entered_open(c, dep, day):
    """does this quant's log of the day show a leg entered and not closed? Its record of what is held may be a moment behind (2026-12-31, world case 30010427:
    bought, 0.2 s later the service went down, the account was removed meanwhile — nothing was said)"""
    at = {}
    for x in c.execute("SELECT kind, detail->'e' AS e FROM live_events WHERE dep_id = %s AND day = %s AND kind IN ('paper_in', 'paper_out') ORDER BY id", (dep, day)).fetchall():
        at[(x["e"][1], x["e"][2])] = x["kind"]
    return "paper_in" in at.values()


def send(text, key=None, every=600, uid=None):
    """queue one alert (deduplicated by key or text: the same one at most once in `every` seconds); uid = whose alert it is (see for_admin)"""
    if not on():
        return False
    if uid is not None and _behind(send, text, key, every, uid):  # (whose alert it is: asked from the database)
        return True
    if not for_admin(uid):
        return False
    now = time.time()
    k = key or text
    with _LOCK:
        if now - _SENT.get(k, 0) < every:
            return False
        global _RECENT
        _RECENT = [t for t in _RECENT if now - t < 60]
        if len(_RECENT) >= 20:
            return False
        _SENT[k] = now
        _RECENT.append(now)
    threading.Thread(target=_post, args=(f"Lens · {text}"[:3500],), daemon=True).start()
    return True


def _post(text):
    url = f"https://api.telegram.org/bot{os.environ['LENS_TELEGRAM_TOKEN']}/sendMessage"
    body = json.dumps({"chat_id": os.environ["LENS_TELEGRAM_CHAT"], "text": text, "disable_web_page_preview": True}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}), timeout=10).read()
    except Exception as e:                                       # noqa: BLE001 — an alert that fails never touches trading
        errors.append(f"{time.strftime('%H:%M:%S')} {type(e).__name__}")
        del errors[:-20]


def send_photo(path, caption, uid=None):
    """a picture to Telegram (the automatic sign-in's failure: what the broker's page showed) — in a thread, never blocking"""
    if not on() or not path or not os.path.exists(path) or not for_admin(uid):
        return False

    def post():
        try:
            import uuid
            b = uuid.uuid4().hex
            with open(path, "rb") as fh:
                img = fh.read()
            body = (f"--{b}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{os.environ['LENS_TELEGRAM_CHAT']}\r\n"
                    f"--{b}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\nLens · {caption[:900]}\r\n"
                    f"--{b}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"page.png\"\r\nContent-Type: image/png\r\n\r\n").encode() + img + f"\r\n--{b}--\r\n".encode()
            rq = urllib.request.Request(f"https://api.telegram.org/bot{os.environ['LENS_TELEGRAM_TOKEN']}/sendPhoto", data=body, method="POST",
                                        headers={"Content-Type": f"multipart/form-data; boundary={b}"})
            urllib.request.urlopen(rq, timeout=30).read()
        except Exception as e:                                   # noqa: BLE001
            errors.append(str(e)[:200])
    threading.Thread(target=post, daemon=True).start()
    return True
