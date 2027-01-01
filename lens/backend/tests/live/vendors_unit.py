"""The data vendors' switches, sign-ins and routes (2027-01-01) — python -m tests.live.vendors_unit all|api (needs an empty test database)"""
import itertools
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from .upstox_stand import Stand

S = Stand()
KEY = "test-admin-key-0123456789-0123456789"
os.environ.update(UPSTOX_API_BASE=S.base, UPSTOX_FILES_BASE=S.base + "/files", UPSTOX_RETRY="0.01", UPSTOX_RATE_WAIT="0.2", LENS_ADMIN_KEY=KEY,
                  UPSTOX_PER_SEC="1000", UPSTOX_PER_MIN="100000", UPSTOX_PER_30MIN="1000000")
from app import db, dhan, fyers as fy, inbox, upstox as up, vendors            # noqa: E402

db.pool.open()
db.init_db()
F = []


def ok(c, t, x=""):
    print(("PASS " if c else "FAIL ") + t + (f"  [{str(x)[:400]}]" if not c else ""), flush=True)
    c or F.append(t)


def tok(name, secs=365 * 86400):
    import base64
    e = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")      # noqa: E731
    return f"{e({'alg': 'x'})}.{e({'sub': name, 'exp': int(time.time() + secs)})}.sig{name}"


STATES = ("none", "on", "on-out", "off", "off-out")                          # not set up · on, signed in · on, not signed in · off …


def put(c, v, st):
    """a vendor in one of the states"""
    mode, good = "paused" if st.startswith("off") else vendors.DEFAULT_ON[v], not st.endswith("out")
    if v == "fyers":
        c.execute("UPDATE fyers_settings SET app_id = %s, token_enc = %s, token_at = now(), token_bad = %s, mode = %s, mode_on = NULL WHERE id = 1",
                  ("" if st == "none" else "X-100", "" if st == "none" else "x", None if good else datetime.now(fy.IST), mode if st != "none" else "auto"))
    elif v == "dhan":
        c.execute("UPDATE dhan_settings SET client_id = %s, sealed = %s::jsonb, token_exp = %s, mode = %s, mode_on = NULL WHERE id = 1",
                  ("" if st == "none" else "11", "{}" if st == "none" else '{"access_token": "x"}', datetime.now(fy.IST) + timedelta(days=5 if good else -30),
                   mode if st != "none" else "auto"))
    else:
        c.execute("UPDATE upstox_settings SET api_key = '', sealed = %s::jsonb, year_exp = %s, bad = '{}', mode = %s, mode_on = NULL WHERE id = 1",
                  ("{}" if st == "none" else '{"year_token": "x"}', datetime.now(fy.IST) + timedelta(days=5 if good else -30), mode if st != "none" else "paused"))


def snap(c):
    return [c.execute(f"SELECT mode FROM {v}_settings").fetchone()["mode"] for v in vendors.ORDER] + [vendors.main_vendor(c)]


def combos(part, parts):
    """every state of the three vendors × the main one × each switch on / off × sure or not"""
    n, bad = 0, []
    with db.pool.connection() as c:
        for j, (sts, main, v, on, sure) in enumerate(itertools.product(itertools.product(STATES, repeat=3), vendors.ORDER, vendors.ORDER, (True, False), (False, True))):
            if j % parts != part:
                continue
            for v_, st in zip(vendors.ORDER, sts):
                put(c, v_, st)
            c.execute("UPDATE lens_limits SET live_primary = %s WHERE id = 1", (main,))
            was, mine = snap(c), sts[vendors.ORDER.index(v)]
            good = [x for x, st in zip(vendors.ORDER, sts) if st == "on"]
            others = [x for x in good if x != v]
            try:
                vendors.switch(c, v, on, "t", sure)
                res = "ok"
            except vendors.Confirm:
                res = "confirm"
            except ValueError:
                res = "no"
            now = snap(c)
            k = vendors.ORDER.index(v)
            isoff = mine.startswith("off") or (mine == "none" and v == "upstox")
            want, w_main = "ok", main
            if on and mine == "none":
                want = "no"
            elif on == (not isoff):
                pass
            elif not on and not others and not sure:
                want = "confirm"
            elif not on and main == v and others:
                w_main = others[0]
            elif on and mine == "off" and main != v and main not in others:
                w_main = v
            fine = res == want and now[3] == w_main
            if want != "ok":
                fine = fine and now == was
            else:
                fine = fine and (now[k] != "paused") == on and all(now[i] == was[i] for i in range(3) if i != k)
            if fine and want == "ok" and not on and mine != "none":                            # … and on again = as it was
                vendors.switch(c, v, True, "t")
                fine = snap(c)[k] == (was[k] if was[k] != "paused" else vendors.DEFAULT_ON[v])
            n += 1
            if not fine:
                bad.append((sts, main, v, on, sure, res, now))
        c.rollback()
    return n, bad


def http(path, body=None, key=None, cookie=None, method=None):
    h = {"Content-Type": "application/json", "X-Lens": "1"}
    if key:
        h["x-lens-admin-key"] = key
    if cookie:
        h["Cookie"] = cookie
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(), headers=h, method=method or ("POST" if body is not None else "GET")), timeout=30) as r:
            return r.status, json.loads(r.read() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or "{}")


if sys.argv[1] == "combos":
    n, bad = combos(int(sys.argv[2]), int(sys.argv[3]))
    ok(not bad, f"{n:,} switch cases: what changes, what stays, who becomes the main one, when it asks first", bad[:2])
else:
    import uvicorn
    from app import main as m
    with db.pool.connection() as c:
        for i, nm in ((1, "Admin One"), (2, "Trader Two")):
            c.execute("INSERT INTO lens_users (id, name, email, pw_hash, status, role) VALUES (%s, %s, %s, 'x', 'approved', 'user') ON CONFLICT DO NOTHING", (i, nm, f"u{i}@test.in"))
            c.execute("INSERT INTO lens_sessions (sid_hash, user_id, expires_at, ver) SELECT %s, id, now() + interval '1 day', session_ver FROM lens_users WHERE id = %s",
                      (m._sid_hash(f"sid{i}" * 10), i))
    m._people_sync = lambda *a: None
    m.init_db = lambda: None                                   # (done above)
    m._users.get = lambda e: {"role": "user", "name": e}
    from app import access
    access.effective = lambda c, uid: {"datalogin:view"} if uid == 1 else {"quants:view"}
    srv = uvicorn.Server(uvicorn.Config(m.app, host="127.0.0.1", port=8765, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.1)
        if not th.is_alive():
            sys.exit("the app did not start")
    BASE = "http://127.0.0.1:8765"
    A, T = (f"{m.COOKIE}={m._signer().dumps({'s': f"sid{i}" * 10})}" for i in (1, 2))
    # ── who may ──
    P = [("/api/datalogin", None), ("/api/datalogin/vendor/dhan", {"on": False}), ("/api/datalogin/upstox/token", {"year_token": "x" * 50}), ("/api/datalogin/upstox/remove", {})]
    ok(all(http(p, b)[0] == 401 for p, b in P), "not signed in: refused")
    ok(all(http(p, b, cookie=T)[0] == 403 for p, b in P), "signed in without the Data login permission: refused")
    I = [("/internal/admin/upstox", None), ("/internal/admin/vendors", None), ("/internal/admin/vendors/dhan", {"on": False}), ("/internal/admin/upstox/job/fill", {}),
         ("/internal/admin/upstox/token", {"year_token": "x" * 50})]
    ok(all(http(p, b, key=k, cookie=A)[0] == 403 for p, b in I for k in (None, "wrong" * 10)), "the admin's addresses without the key: refused")
    with db.pool.connection() as c:
        before = [c.execute(f"SELECT md5(t::text) AS h FROM {v}_settings t").fetchone()["h"] for v in vendors.ORDER]
    ok(http("/api/datalogin", cookie=A)[0] == 200, "with the permission: shown")
    # ── the 1-year token ──
    good, half = tok("YEAR"), tok("DAY", 20 * 3600)
    S.tokens = {good: {}}
    up_ = lambda b: http("/api/datalogin/upstox/token", b, cookie=A)          # noqa: E731
    s, j = up_({"year_token": "abc"})
    ok(s == 422 and "whole token" in j["detail"], "half a token: said in plain words", j)
    s, j = up_({"year_token": half})
    ok(s == 422 and "one-day token" in j["detail"], "a one-day token: said so", j)
    s, j = up_({"year_token": tok("OLD", -86400)})
    ok(s == 422 and "ended on" in j["detail"], "an ended token: said so", j)
    s, j = http("/api/datalogin/vendor/upstox", {"on": True}, cookie=A)
    ok(s == 422 and "Set up Upstox first" in j["detail"], "switching on a vendor never set up: refused", j)
    s, j = up_({"year_token": "Bearer " + good + "\n"})
    ok(s == 200 and j["using"] == "year" and j["check_ok"] and j["mode"] != "paused", "a good one (pasted with \"Bearer\"): checked at once and switched on", j)
    ok([x[:2] for x in j["checks"]] == [["Prices", True], ["Live feed", True], ["Minute history", False], ["Upstox Plus", False]], "each right shown", j["checks"])
    s, j = http("/api/datalogin", cookie=A)
    v = {x["key"]: x for x in j["vendors"]}
    ok(v["upstox"]["on"] and v["upstox"]["signed_in"] and v["upstox"]["until"] and not v["dhan"]["on"], "the vendors' list", v)
    ok(v["upstox"]["main"], "no other vendor is signed in: Upstox is the main one by itself", v)
    txt = json.dumps(j)
    ok("sigYEAR" not in txt and "sealed" not in txt, "no secret is ever sent back")
    with db.pool.connection() as c:
        ok("sigYEAR" not in json.dumps(dict(up.row(c)), default=str), "stored only sealed")
    # ── switching ──
    s, j = http("/api/datalogin/vendor/upstox", {"on": False}, cookie=A)
    ok(s == 409 and j["detail"]["code"] == "confirm" and "no live prices" in j["detail"]["message"], "the last vendor off: asks first", j)
    s, j = http("/api/datalogin/vendor/upstox", {"on": False, "sure": True}, cookie=A)
    ok(s == 200 and not {x["key"]: x for x in j["vendors"]}["upstox"]["on"], "… and goes off when sure", j)
    good2 = tok("YEAR2")
    S.tokens[good2] = {}
    s, j = up_({"year_token": good2})
    ok(s == 200 and j["mode"] == "paused" and j["check_ok"], "a new token for a vendor switched off by hand: saved, stays off", j)
    s, j = http("/api/datalogin/vendor/upstox", {"main": True}, cookie=A)
    ok(s == 422 and "Switch Upstox on first" in j["detail"], "a switched-off vendor cannot be the main one", j)
    http("/api/datalogin/vendor/upstox", {"on": True}, cookie=A)
    with db.pool.connection() as c:
        put(c, "dhan", "on")
    s, j = http("/api/datalogin/vendor/dhan", {"main": True}, cookie=A)
    ok(s == 200 and {x["key"]: x for x in j["vendors"]}["dhan"]["main"], "Dhan made the main one", j)
    s, j = http("/api/datalogin/vendor/dhan", {"on": False}, cookie=A)
    ok(s == 200 and "Upstox is the main vendor now" in j["said"], "Dhan's subscription ends, switched off: Upstox takes over by itself", j)
    with db.pool.connection() as c:
        r = dhan.row(c)
        ok("access_token" in r["sealed"] and r["client_id"] == "11", "… and Dhan's sign-in stays saved (for history by hand)")
    ok(http("/api/datalogin/vendor/zerodha", {"on": True}, cookie=A)[0] == 422 and http("/api/datalogin/vendor/dhan", {}, cookie=A)[0] == 422, "an unknown vendor / nothing to change: refused")
    ok(http("/api/datalogin/vendor/dhan", {"on": "'; drop"}, cookie=A)[0] == 422, "a wrong value: refused")
    # ── the daily sign-in ──
    s, j = http("/api/datalogin/upstox/connect", {}, cookie=A)
    ok(s == 422, "Connect without the app's key: said", j)
    s, j = http("/api/datalogin/upstox/settings", {"api_key": "bad key <x>", "api_secret": "sec"}, cookie=A)
    ok(s == 422 and "letters, digits" in str(j["detail"]) and "<x>" not in str(j), "a wrong API key: plain words, never repeated back", j)
    s, j = http("/api/datalogin/upstox/settings", {"api_key": "abcd-1234", "api_secret": "s3cr3t"}, cookie=A)
    ok(s == 200 and j["set"]["api_secret"] and "s3cr3t" not in json.dumps(j), "the app saved")
    s, j = http("/api/datalogin/upstox/connect", {}, cookie=A)
    st = urllib.parse.parse_qs(urllib.parse.urlsplit(j["url"]).query)
    ok(st["client_id"] == ["abcd-1234"] and st["redirect_uri"] == [up.REDIRECT], "Connect opens Upstox's own page", j)
    D = tok("DAYTOK", 15 * 3600)
    S.codes["c0de"], S.tokens[D] = D, {}
    L = lambda q: http("/api/datalogin/upstox/link", {"link": q}, cookie=A)     # noqa: E731
    ok(L("https://127.0.0.1/upstox")[0] == 422 and L("https://127.0.0.1/upstox?code=c0de&state=other")[0] == 422, "an address without the code, or not from this Connect: refused")
    s, j = L(f"https://127.0.0.1/upstox?code=c0de&state={st['state'][0]}")
    ok(s == 200 and j["day_exp"] and j["using"] == "year" and "DAYTOK" not in json.dumps(j), "the address pasted: signed in for the day too; the 1-year token stays in use", j)
    ok(L(f"https://127.0.0.1/upstox?code=c0de&state={st['state'][0]}")[0] == 422, "the same address twice: refused")
    ok(S.forms[-1].get("client_secret") == "s3cr3t", "the secret went only to Upstox")
    # ── refused tokens ──
    S.tokens.pop(good2)
    s, j = http("/api/datalogin/upstox/check", {}, cookie=A)
    ok(s == 200 and j["using"] == "day" and "year" in j["bad"] and j["check_ok"], "the 1-year token withdrawn: the check finds it, the day's sign-in is used", j)
    S.http = (500, "down")
    s, j = http("/api/datalogin/upstox/check", {}, cookie=A)
    ok(s == 200 and not j["check_ok"] and j["using"] == "day", "Upstox down during a check: the sign-in is not blamed", j)
    S.http = None
    ok(up.day_end(datetime(2027, 1, 2, 2, 0, tzinfo=up.IST)) == datetime(2027, 1, 2, 3, 30, tzinfo=up.IST) and up.day_end(datetime(2027, 1, 2, 9, 0, tzinfo=up.IST))
       == datetime(2027, 1, 3, 3, 30, tzinfo=up.IST), "the day's sign-in ends at 03:30")
    # ── jobs ──
    J = lambda k, b=None: http(f"/internal/admin/upstox/job/{k}", b or {}, key=KEY)      # noqa: E731
    s, j = J("fill")
    ok(s == 422 and "Compare" in j["detail"], "filling before the prices were compared: refused", j)
    ok(J("verify")[0] == 200 and J("verify")[0] == 409, "one data job at a time")
    ok(J("everything")[0] == 404, "an unknown job: refused")
    with db.pool.connection() as c:
        c.execute("DELETE FROM fyers_jobs")
    ok(J("fill", {"force": True})[0] == 200, "filling after the admin confirmed the warning")
    with db.pool.connection() as c:
        c.execute("DELETE FROM fyers_jobs")
    # ── remove ──
    s, j = http("/api/datalogin/upstox/remove", {}, cookie=A)
    ok(s == 409, "removing the last vendor in use: asks first", j)
    s, j = http("/api/datalogin/upstox/remove", {"sure": True}, cookie=A)
    ok(s == 200 and not any(j["set"].values()) and j["using"] is None and j["mode"] == "paused", "removed: nothing of it is left", j)
    S.tokens[good] = {}
    s, j = up_({"year_token": good})
    ok(s == 200 and j["mode"] != "paused", "set up again after removing: on by itself", j)
    s, j = http("/internal/admin/vendors", key=KEY)
    ok(s == 200 and len(j["vendors"]) == 3, "Hyperplane's admin sees the same list")
    # ── reminders ──
    with db.pool.connection() as c:
        c.execute("INSERT INTO lens_inbox_meta (k, v) VALUES ('x', 'y')") if False else None
        said = []
        inbox.post_admins, keep = (lambda c_, *a, **k: said.append(str(a) + str(k))), inbox.post_admins
        t = datetime.now(fy.IST)
        t = (t - timedelta(days=t.weekday() % 7)).replace(hour=8, minute=31)     # a Monday morning
        for sts, want in ((("on", "on", "on"), ()), (("on-out", "off-out", "on"), ("fyers",)), (("off-out", "off-out", "on-out"), ("upstox",)), (("on-out", "on-out", "none"), ("fyers", "dhan")),
                          (("none", "off", "on"), ())):
            for v_, st_ in zip(vendors.ORDER, sts):
                put(c, v_, st_)
            said.clear()
            try:
                inbox.data_reminders(c, t)
            except Exception as e:                                          # noqa: BLE001
                said.append(f"ERROR {type(e).__name__} {e}")
            got = tuple(v_ for v_ in vendors.ORDER if any(vendors.NAME[v_] in x and ("not signed in" in x or "sign in" in x.lower() or "connect" in x.lower()) for x in said))
            ok(got == want, f"morning reminders with {sts}: {want or 'none'}", said)
            c.rollback()
        inbox.post_admins = keep
db.pool.close()
print("FAILED: " + ", ".join(F) if F else "all pass", flush=True)
os._exit(bool(F))
