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
