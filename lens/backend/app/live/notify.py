"""Lens Live — alerts to Telegram (2026-12-11, before production). Lens's own bot settings (lens/.env: LENS_TELEGRAM_TOKEN, LENS_TELEGRAM_CHAT
— never Hyperplane's config): an order refused, a position mismatch, a trade not taken, both feeds down in the session, a deployment that
cannot step. The same text is sent once in 10 minutes; at most 20 a minute; sending never blocks or breaks trading (a thread, errors kept)."""
import json
import os
import threading
import time
import urllib.request

_SENT = {}
_RECENT = []
_LOCK = threading.Lock()
errors = []


def on():
    return bool(os.environ.get("LENS_TELEGRAM_TOKEN") and os.environ.get("LENS_TELEGRAM_CHAT"))


def send(text, key=None, every=600):
    """queue one alert (deduplicated by key or text: the same one at most once in `every` seconds)"""
    if not on():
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


def send_photo(path, caption):
    """a picture to Telegram (the automatic sign-in's failure: what the broker's page showed) — in a thread, never blocking"""
    if not on() or not path or not os.path.exists(path):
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
