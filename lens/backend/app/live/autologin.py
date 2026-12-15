"""lens-login — the brokers' daily sign-in by itself (2026-12-12, owner: "auto login for Flattrade and Shoonya like my Quantman auto login with
Selenium … the result on Telegram … one click on the Brokers page").

Both brokers sign in only on their own web page each day (SEBI's daily 2-factor rule; Shoonya since April 2026). A headless browser opens that
page with the account's saved user ID, password and the 6-digit TOTP (made from the saved TOTP key), and the page sends the browser back to
Lens's Redirect URL with a one-time code — Lens reads the code from the address bar and finishes the sign-in itself (Noren.exchange), so it
does not depend on the redirect reaching Lens.
  · Flattrade (auth.flattrade.in — the selectors of the owner's working Quantman script): inputs by placeholder "User ID", "Password",
    "OTP / TOTP"; the "Log In" button (button.shine-button).
  · Shoonya (api.shoonya.com/OAuthlogin — read from its own page, 12 Dec 2026): #lgnusrid, #lgnpwd, #lgnotp, the submit button; then, when it
    asks, "Authorize" (button.lgnBtnClss).
Runs at LENS_AUTOLOGIN_AT (08:30 IST) each weekday for every Shoonya / Flattrade account with its password and TOTP key saved (3 tries, 2 min
apart), and on POST /login/{account id} (the Brokers page's button, through lens-api). Never more than one browser at a time.
Fyers needs none of this: its refresh token + PIN sign it in each morning (worker); its own page has a bot check, which Lens does not touch."""
import os
import threading
import time
import traceback
from datetime import datetime
from urllib.parse import parse_qs, urlparse

from .. import fyers as fy
from ..db import pool
from . import accounts as acc_mod
from . import notify
from .brokers.base import BrokerError
from .brokers.noren import totp

# the morning tries (owner 2026-12-12: "08:01, if not 08:30, 09:02, 09:14, last 09:20 — only when the problem is the connection or Lens;
# a new page design, a password reset or a refusal → Telegram once, no more tries"); "off" = none (the laptop)
AT = os.environ.get("LENS_AUTOLOGIN_AT", "08:01,08:30,09:02,09:14,09:20")
SLOTS = [] if AT.strip().lower() in ("off", "no", "0", "") else [tuple(int(x) for x in t.strip().split(":")) for t in AT.split(",") if t.strip()]


class Stop(BrokerError):
    """a failure trying again will not fix — the broker refused the credentials, the account is locked / needs a new password, or its page's
    design changed (a field or button Lens looks for is gone): Telegram once, no more tries today"""


STOP_WORDS = ("invalid", "incorrect", "wrong", "locked", "blocked", "expired", "reset", "not allowed", "disabled", "suspended", "deactivated",
              "change your password", "change password", "not registered", "does not exist")
SHOTS = os.path.join(os.environ.get("LIVE_DIR", "/data/live"), "login")
LOCK = threading.Lock()
WAIT = 40


def browser():
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    o = webdriver.ChromeOptions()
    # the owner's working Quantman script's browser (12 Dec: the brokers' pages stayed on the form with a plain headless Chrome): a normal Chrome
    # identity (not "HeadlessChrome") — the owner's own account, signed in with the owner's own credentials
    for a in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--window-size=1920,1080", "--log-level=3",
              "--disable-blink-features=AutomationControlled",
              "--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"):
        o.add_argument(a)
    o.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
    o.set_capability("goog:loggingPrefs", {"performance": "ALL"})          # the page's calls after Log In (for the message on a failure)
    o.binary_location = os.environ.get("CHROME_BIN", "/usr/bin/chromium")
    d = webdriver.Chrome(service=Service(os.environ.get("CHROMEDRIVER", "/usr/bin/chromedriver")), options=o)
    d.set_page_load_timeout(40)
    return d


def _click(d, el):
    """a real click first (as the owner's script), the scripted one when something covers the button"""
    try:
        d.execute_script("arguments[0].scrollIntoView({block: 'center'})", el)
        time.sleep(0.3)
        el.click()
    except Exception:                                            # noqa: BLE001
        d.execute_script("arguments[0].click()", el)


def _page_says(d):
    """what the page shows now, in short — the broker's message when it refused (a toast, an error line), else its visible text"""
    from selenium.webdriver.common.by import By
    sel = ".errTxt, .toast-text, .toastContent, .toastcontent, .toast, .v-snack__content, .v-messages__message, .error--text, .v-alert, [role=alert]"
    msg = " · ".join(e.text.strip() for e in d.find_elements(By.CSS_SELECTOR, sel) if e.is_displayed() and e.text.strip())
    if msg:
        return msg[:240]
    try:
        return " ".join((d.execute_script("return document.body ? document.body.innerText : ''") or "").split())[:240]
    except Exception:                                            # noqa: BLE001
        return ""


def _calls(d):
    """the page's own calls to its broker since the last read (URL path + HTTP status) — no bodies, no secrets"""
    import json
    out = []
    try:
        for e in d.get_log("performance"):
            m = json.loads(e["message"])["message"]
            if m.get("method") == "Network.responseReceived":
                r = m["params"]["response"]
                u = urlparse(r.get("url", ""))
                if m["params"].get("type") in ("XHR", "Fetch", "Document") and u.scheme.startswith("http"):
                    out.append(f"{u.netloc}{u.path} → {r.get('status')}")
    except Exception:                                            # noqa: BLE001
        pass
    return out


def _filled(d, sels):
    """each field's length now (never its value) and whether the form says it is complete"""
    from selenium.webdriver.common.by import By
    parts = []
    for name, by, sel in sels:
        try:
            v = d.find_element(by, sel).get_attribute("value") or ""
            parts.append(f"{name} {len(v)} characters")
        except Exception:                                        # noqa: BLE001
            parts.append(f"{name} not found")
    try:
        ok = d.execute_script("var f = document.querySelector('form'); return f ? f.checkValidity() : null")
    except Exception:                                            # noqa: BLE001
        ok = None
    return ", ".join(parts) + ("" if ok is None else f"; the form says it is {'complete' if ok else 'NOT complete'}")


def _code(url):
    q = parse_qs(urlparse(url).query)
    for k in ("code", "request_code", "auth_code"):
        if q.get(k):
            return q[k][0]
    return None


def login(aid, steps=None):
    """one account's sign-in through its broker's page → (ok, steps, kind): kind "ok" · "retry" (the connection, a page too slow, the browser —
    trying again may work) · "stop" (the broker refused, the account needs you, or the page's design changed). Never raises."""
    steps = [] if steps is None else steps
    say = lambda ok, text: steps.append({"ok": ok, "text": text})
    if not LOCK.acquire(timeout=180):
        say(False, "Another sign-in is running — try again in a minute")
        return False, steps, "retry"
    d = None
    step = "reading the account"
    try:
        with pool.connection() as c:
            row = c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone()
            if not row or row["broker"] not in ("shoonya", "flattrade"):
                raise Stop("Not a Shoonya / Flattrade account")
            n = acc_mod.broker_of(row)
            sec = n.sec
            if not sec.get("password") or not sec.get("totp_secret"):
                raise Stop("Save the password and the TOTP key in Brokers → Edit first (they are needed to sign in by itself)")
            from selenium.webdriver.common.by import By
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.support.ui import WebDriverWait
            step = "opening the browser"
            d = browser()
            url = n.auth_url()
            step = f"opening {urlparse(url).netloc}"
            d.get(url)
            w = WebDriverWait(d, WAIT)
            uid = row["client_id"]
            if row["broker"] == "flattrade":
                step = "the Flattrade sign-in form"
                w.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "form.v-form, input[placeholder='User ID']")))
                time.sleep(2.0)                                   # (the owner's script: Vuetify draws its inputs a moment later)
                for ph, val in (("User ID", uid), ("Password", sec["password"]), ("OTP / TOTP", totp(sec["totp_secret"]))):
                    step = f"filling {ph}"
                    found = d.find_elements(By.CSS_SELECTOR, f"input[placeholder='{ph}']")
                    if not found:
                        raise Stop(f"the field \"{ph}\" is not on Flattrade's page any more — its design changed")
                    el = found[0]
                    d.execute_script("arguments[0].scrollIntoView(true)", el); time.sleep(0.4)
                    el.clear(); el.send_keys(val); time.sleep(0.4)
                say(True, "Filled: " + _filled(d, [("user ID", By.CSS_SELECTOR, "input[placeholder='User ID']"),
                                                   ("password", By.CSS_SELECTOR, "input[placeholder='Password']"),
                                                   ("TOTP", By.CSS_SELECTOR, "input[placeholder='OTP / TOTP']")]))
                step = "pressing Log In"
                btn = None
                for by_, sel_ in ((By.CSS_SELECTOR, "button.shine-button"), (By.XPATH, "//button[normalize-space(.)='Log In']"),
                                  (By.XPATH, "//button[.//span[normalize-space(text())='Log In']]")):
                    found = [b for b in d.find_elements(by_, sel_) if b.is_displayed()]
                    if found:
                        btn = found[0]
                        break
                if btn is None:
                    raise Stop("the Log In button is not on Flattrade's page any more — its design changed")
                time.sleep(0.8)
                _calls(d)                                         # (what came before the press is not reported)
                _click(d, btn)
            else:
                step = "the Shoonya sign-in form"
                w.until(EC.visibility_of_element_located((By.ID, "lgnusrid")))
                time.sleep(1.5)
                for el_id, val in (("lgnusrid", uid), ("lgnpwd", sec["password"]), ("lgnotp", totp(sec["totp_secret"]))):
                    step = f"filling {el_id}"
                    found = d.find_elements(By.ID, el_id)
                    if not found:
                        raise Stop(f"the field #{el_id} is not on Shoonya's page any more — its design changed")
                    el = found[0]
                    el.clear(); el.send_keys(val); time.sleep(0.4)
                say(True, "Filled: " + _filled(d, [("user ID", By.ID, "lgnusrid"), ("password", By.ID, "lgnpwd"), ("TOTP", By.ID, "lgnotp")]))
                step = "pressing Login"
                _calls(d)
                btn = next((b for sel_ in ("form.formView button[type='submit']", "button.lgnBtnClss[type='submit']", "button[type='submit']")
                            for b in d.find_elements(By.CSS_SELECTOR, sel_) if b.is_displayed()), None)
                if btn is None:
                    raise Stop("the LOGIN button is not on Shoonya's page any more — its design changed")
                time.sleep(0.8)
                _click(d, btn)
            say(True, f"{row['broker'].title()} {uid}: user ID, password and TOTP sent on {urlparse(url).netloc}")
            step = "waiting for the broker to send the code back"
            t_end = time.time() + WAIT
            code = None
            from selenium.common.exceptions import WebDriverException
            authorized = False
            while time.time() < t_end and not code:
                try:                                              # 12 Dec: the page moving on (to the code) while Lens reads it is not a failure
                    code = _code(d.current_url)
                    if not code and row["broker"] == "shoonya" and not authorized:      # Shoonya may ask to authorize Lens's app first
                        auth = d.find_elements(By.CSS_SELECTOR, "button.lgnBtnClss")
                        if auth and auth[0].is_displayed() and "uthoriz" in (auth[0].text or ""):
                            _click(d, auth[0])
                            authorized = True
                            say(True, "Authorized Lens's app")
                            time.sleep(1.5)
                    if not code:
                        err = d.find_elements(By.CSS_SELECTOR, ".errTxt, .toast-text, .toastContent, .toastcontent, .v-snack__content, "
                                                               ".v-messages__message, .error--text, .v-alert, [role=alert]")
                        msg = " · ".join(e.text.strip() for e in err if e.is_displayed() and e.text.strip())[:200]
                        if msg and any(w_ in msg.lower() for w_ in STOP_WORDS):
                            say(False, f"The broker's page says: {msg}")
                            raise Stop(msg)
                except WebDriverException:
                    pass
                if not code:
                    time.sleep(0.5)
            if not code:
                calls = _calls(d)
                raise BrokerError(f"no code came back — the page is at {urlparse(d.current_url).netloc}{urlparse(d.current_url).path}; after the "
                                  f"press it called: {'; '.join(calls[-6:]) if calls else 'nothing (the press did not send the form)'}; it shows: "
                                  f"{_page_says(d) or '(nothing)'}")
            step = "finishing the sign-in"
            who = n.exchange(code)
            acc_mod.keep_session(c, aid, n, who)
            c.execute("INSERT INTO live_orders (account_id, kind, detail) VALUES (%s, 'connect', %s::jsonb)",
                      (aid, '{"ok": true, "how": "auto"}'))
            c.commit()
            say(True, f"Signed in for today{(' as ' + who.get('name')) if who and who.get('name') else ''}")
            return True, steps, "ok"
    except Exception as e:                                       # noqa: BLE001 — the reason, in words, and a picture of the page
        shot = None
        try:
            if d is not None:
                os.makedirs(SHOTS, exist_ok=True)
                shot = os.path.join(SHOTS, f"{aid}_{datetime.now(fy.IST):%Y%m%d_%H%M%S}.png")
                d.save_screenshot(shot)
        except Exception:                                        # noqa: BLE001
            shot = None
        kind = "stop" if isinstance(e, Stop) else "retry"
        say(False, (f"Needs you — {e}" if isinstance(e, Stop) else f"Stopped at {step}: {type(e).__name__}: {str(e)[:200]}")
            + (f" (a picture of the page: {shot})" if shot else ""))
        steps.append({"ok": False, "text": "", "shot": shot}) if shot else None
        try:
            with pool.connection() as c2:
                c2.execute("UPDATE live_accounts SET public = public || %s::jsonb WHERE id = %s",
                           (f'{{"note": "Automatic sign-in failed at {step}"}}', aid))
        except Exception:                                        # noqa: BLE001
            pass
        return False, steps, kind
    finally:
        if d is not None:
            try:
                d.quit()
            except Exception:                                    # noqa: BLE001
                pass
        LOCK.release()


def run_one(aid, next_at=None):
    """one try for one account, told on Telegram (a failure with the page's picture) → (ok, steps, kind)"""
    with pool.connection() as c:
        row = c.execute("SELECT broker, client_id, user_id FROM live_accounts WHERE id = %s", (aid,)).fetchone()
    name = f"{row['broker'].title()} {row['client_id']}" if row else f"account {aid}"
    uid = row["user_id"] if row else None
    ok, steps, kind = login(aid)
    if ok:
        notify.send(f"✓ {name} signed in by itself at {datetime.now(fy.IST):%H:%M}", key=f"autologin-{aid}-{time.time()}", every=0, uid=uid)
        return True, steps, kind                              # (the Inbox's morning reminder closes itself — inbox.broker_reminders)
    shot = next((x.get("shot") for x in reversed(steps) if x.get("shot")), None)
    why = next((x["text"] for x in reversed(steps) if x.get("text") and not x["ok"]), "unknown")
    steps = [x for x in steps if x.get("text")]
    if kind == "stop":
        text = f"✗ {name} needs you — {why}. No more automatic tries today: Lens → Brokers → Connect (and update the saved password / TOTP if they changed)."
    elif next_at:
        text = f"… {name} could not sign in yet ({why}) — Lens tries again at {next_at}."
    else:
        text = f"✗ {name} could not sign in by itself — {why}. Lens → Brokers → Connect."
    if not notify.send_photo(shot, text, uid=uid):
        notify.send(text, key=f"autologin-{aid}-{time.time()}", every=0, uid=uid)
    if kind == "stop":                                          # (the Inbox: the broker needs the person — no more automatic tries today)
        notify.inbox(uid, "broker", "login_stop", f"{name} needs you to sign in", {"text": text}, {"acc": aid},
                     key=f"broker-stop-{aid}-{datetime.now(fy.IST).date()}", sev="alert")
    return False, steps, kind


def due_accounts(c):
    """every broker with an automatic sign-in saved (password + TOTP key) and not signed in today — Shoonya and Flattrade now, the same for
    any broker added later with its page's steps in login()"""
    rows = c.execute("SELECT * FROM live_accounts WHERE broker IN ('shoonya', 'flattrade')").fetchall()
    return [r["id"] for r in rows if "password" in (r["sealed"] or {}) and "totp_secret" in (r["sealed"] or {}) and not acc_mod.signed_today(r)]


def scheduler(stop):
    """the morning tries at SLOTS (08:01 · 08:30 · 09:02 · 09:14 · 09:20 IST, weekdays): at each one every account not signed in today and not
    stopped today gets one try; a "stop" failure ends that account's tries for the day; a service started late runs the latest passed slot once"""
    if not SLOTS:
        print("lens-login: the morning sign-in is off (LENS_AUTOLOGIN_AT=off) — the Auto login button still works", flush=True)
        return
    day, done, stopped = None, set(), {}
    while not stop.is_set():
        now = datetime.now(fy.IST)
        if now.date() != day:
            day, done, stopped = now.date(), set(), {}
        m = now.hour * 60 + now.minute
        passed = [k for k, (h, mm) in enumerate(SLOTS) if h * 60 + mm <= m and k not in done]
        if now.weekday() < 5 and passed:
            done |= set(passed)
            later = [f"{h:02d}:{mm:02d}" for k, (h, mm) in enumerate(SLOTS) if h * 60 + mm > m]
            try:
                with pool.connection() as c:
                    ids = [a for a in due_accounts(c) if a not in stopped]
                for aid in ids:
                    ok, steps, kind = run_one(aid, next_at=later[0] if later else None)
                    if kind == "stop":
                        stopped[aid] = steps[-1]["text"] if steps else "stopped"
            except Exception:                                    # noqa: BLE001
                traceback.print_exc()
        stop.wait(20)


def main():
    import uvicorn
    from fastapi import FastAPI
    api = FastAPI()

    @api.get("/health")
    def health():
        return {"ok": True, "at": AT}

    @api.post("/login/{aid}")
    def login_now(aid: int):
        ok, steps, kind = run_one(aid)
        return {"ok": ok, "steps": steps, "kind": kind}

    pool.open(wait=True, timeout=60)
    stop = threading.Event()
    threading.Thread(target=scheduler, args=(stop,), daemon=True).start()
    print("lens-login ready — the brokers sign in by themselves on weekdays at " + ", ".join(f"{h:02d}:{m:02d}" for h, m in SLOTS) + " IST"
          if SLOTS else "lens-login ready", flush=True)
    uvicorn.run(api, host="0.0.0.0", port=8020, log_level="warning")


if __name__ == "__main__":
    main()
