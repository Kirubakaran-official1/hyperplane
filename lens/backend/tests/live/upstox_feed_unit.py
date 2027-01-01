"""Upstox's live feed against a stand-in Upstox (upstox_stand.py) — python -m tests.live.upstox_feed_unit (needs DATABASE_URL = an empty test database)"""
import asyncio
import base64
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

from .upstox_stand import Stand

S = Stand()
os.environ.update(UPSTOX_API_BASE=S.base, UPSTOX_FILES_BASE=S.base + "/files", UPSTOX_RETRY="0.01", UPSTOX_RATE_WAIT="0.2",
                  UPSTOX_PER_SEC="1000", UPSTOX_PER_MIN="100000", UPSTOX_PER_30MIN="1000000")
from app import db, upstox as up, vendors                                       # noqa: E402
from app.live import hours                                                       # noqa: E402
from app.live.feeds import signin, upstox_feed as uf                             # noqa: E402
from app.live.hub import Hub, resting                                            # noqa: E402

db.pool.open()
db.init_db()
F = []


def ok(c, t, x=""):
    print(("PASS " if c else "FAIL ") + t + (f"  [{str(x)[:300]}]" if not c else ""), flush=True)
    c or F.append(t)


def tok(name, days=365):
    e = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")      # noqa: E731
    return f"{e({'alg': 'x'})}.{e({'sub': name, 'exp': int(time.time() + days * 86400)})}.signature{name}"


def db_do(f, *a):
    with db.pool.connection() as c:
        return f(c, *a)


# the day's list: indices, futures, MCX, index options, MCX options, stocks, stock futures, 2,200 stock options
inst = []


def add(kind, under, key, strike=None, cp=None, exp=None):
    inst.append({"i": len(inst), "key": key, "label": key, "kind": kind, "under": under, "strike": strike, "cp": cp, "expiry": exp, "upstox": key})


for n in ("Nifty 50", "Nifty Bank"):
    add("INDEX", n, "NSE_INDEX|" + n)
for k in range(8):
    add("FUT", "NIFTY", f"NSE_FO|{100 + k}", exp="2027-01-26")
for k in range(6):
    add("MCX", "GOLD", f"MCX_FO|{200 + k}", exp="2027-02-05")
for k in range(900):
    add("OPT", "NIFTY", f"NSE_FO|{1000 + k}", 20000 + 50 * (k // 2), "CE" if k % 2 else "PE", "2027-01-05")
for k in range(300):
    add("MOPT", "GOLD", f"MCX_FO|{3000 + k}", 90000 + 500 * (k // 2), "CE" if k % 2 else "PE", "2027-01-28")
for k in range(220):
    add("STOCK", f"S{k}", f"NSE_EQ|INE{k}")
for k in range(220):
    add("SFUT", f"S{k}", f"NSE_FO|{5000 + k}", exp="2027-01-26")
for s in range(220):
    for k in range(12):
        add("SOPT", f"S{s}", f"NSE_FO|{10000 + s * 12 + k}", 100 + 10 * (k // 2), "CE" if k % 2 else "PE", "2027-01-26")
inst[7]["upstox"] = None                                          # one contract Upstox does not list
KEY = {x["upstox"]: x["i"] for x in inst if x["upstox"]}

# ── what is followed ──
c = uf.choose(inst, 1500, 2000)
n = {m: sum(v == m for v in c.values()) for m in ("full", "option_greeks")}
ok(n["full"] <= 1500 and n["option_greeks"] <= 2000, "the limits of one connection hold", n)
ok(all(x["i"] in c for x in inst if x["kind"] in ("INDEX", "FUT", "MCX", "OPT", "MOPT", "STOCK", "SFUT") and x["upstox"]) or n["full"] == 1500, "everything that matters first is followed")
ok(7 not in c, "a contract Upstox does not list is not asked for")
left = [x for x in inst if x["kind"] == "SOPT" and x["i"] not in c]
ok(len(left) > 0 and all(x["strike"] in (100, 110, 140, 150) for x in left), "the strikes left out are the far ones", sorted({x["strike"] for x in left}))
c2 = uf.choose(inst, 1500, 2000, {"S219"})
ok(all(x["i"] in c2 for x in inst if x["under"] == "S219"), "a running quant's stock keeps all its strikes")
for full, gr in uf.LADDER:
    c3 = uf.choose(inst, full, gr)
    k = list(c3.values())
    ok(k.count("full") <= full and k.count("option_greeks") <= gr and {0, 1} <= set(c3), f"a smaller plan: {full} + {gr}", (k.count("full"), k.count("option_greeks")))

# ── the line itself: waits shortened ──
real = asyncio.sleep
uf.asyncio = NS(**{k: getattr(asyncio, k) for k in ("to_thread", "wait_for", "TimeoutError")}, sleep=lambda s: real(min(s, 0.05)))
signin.asyncio = NS(**{k: getattr(asyncio, k) for k in ("to_thread", "create_task")}, sleep=lambda s: real(min(s, 0.05)))
hours.feeds_on = lambda *a: True
hours.in_session = lambda *a, **k: True
uf.QUIET_S, uf.EARLY_S = 2.5, 1.5
now = time.time()
for x in inst:
    if x["upstox"]:
        S.px[x["upstox"]] = (100.0 + x["i"] % 50, 1000, 5000)
S.old = {inst[20]["upstox"]}


async def until(f, secs=12):
    t = time.time()
    while time.time() - t < secs:
        if f():
            return True
        await real(0.05)
    return False


async def main():
    hub = Hub(inst)
    stop = asyncio.Event()
    said = []
    st0 = hub.state

    def state(v, s, e=""):
        said.append((s, e))
        st0(v, s, e)
    hub.state = state
    t = asyncio.create_task(uf.run(hub, stop))

    async def pump():
        while not stop.is_set():
            hub.flush()
            await real(0.1)
    p = asyncio.create_task(pump())
    f = hub.feed["upstox"]
    ok(await until(lambda: f["error"] == "Upstox is not set up"), "nothing saved: off, \"is not set up\"", f)
    ok(resting(f), "… and that is no trouble")
    A, B, C = tok("A"), tok("B"), tok("C")
    S.tokens = {A: {}, B: {}, C: {}}
    db_do(up.save_year, A, "t")
    ok(await until(lambda: f["error"] == "Switched off"), "a token saved, still switched off: \"Switched off\"", f)
    ok(not S.conns, "… and nothing was opened")
    db_do(vendors.switch, "upstox", True, "t")
    ok(await until(lambda: f["status"] == "connected" and f["subscribed"] > 3000), "switched on: connected within moments", f)
    want = uf.choose(inst, *uf.LADDER[0], uf.wanted())
    ok(f["subscribed"] == len(want) and S.live()[0]["sub"] == {inst[i]["upstox"]: m for i, m in want.items()}, "exactly the chosen instruments are followed")
    await real(0.6)
    cur = hub.bars.current(3)
    i, g = KEY["NSE_FO|1000"], KEY["NSE_INDEX|Nifty 50"]
    ok(cur[i][4] == S.px["NSE_FO|1000"][0] and cur[i][6] == 5000 and cur[g][4] == 100.0, "price and open interest arrive", cur[i])
    gk = next(i for i, m in want.items() if m == "option_greeks")
    ok(cur[gk][4] == S.px[inst[gk]["upstox"]][0] and cur[gk][6] == 5000, "the smaller messages (option greeks) too", cur[gk])
    ok(cur[20][4] != cur[20][4], "the last trade of an earlier day is not taken as today's", cur[20])
    S.px["NSE_FO|1000"] = (111.25, 1300, 5100)
    await real(0.5)
    cur = hub.bars.current(3)
    ok(cur[i][4] == 111.25 and cur[i][5] in (300, 0), "the minute's volume = the day's volume now − before", cur[i])
    m = hub.bars.current(2)
    ok(m[i][4] == 111.25, "with only Upstox speaking the merged price is Upstox's")
    st = hub.bars.stats(3, int(time.time() * 1000))
    out_ = next(x["i"] for x in inst if x["i"] not in want)
    now_ms = int(time.time() * 1000)
    import numpy as np
    hub.put(0, out_, now_ms // 1000, now_ms // 1000, 5.0, 10.0, float("nan"))
    await real(0.3)
    st = hub.bars.stats(3, int(time.time() * 1000))
    ok(st[5] == 0, "what Upstox does not follow is not counted as its gap", st)
    # bad messages
    S.live()[0]["junk"] = True
    await real(0.5)
    ok(f["status"] == "connected" and hub.bars.current(3)[i][4] == 111.25, "broken messages, text and unknown contracts change nothing")
    S.live()[0]["junk"] = False
    # a running quant's stock
    db_do(lambda c: c.execute("INSERT INTO lens_users (id, name, email, pw_hash, status) VALUES (1, 'a', 'a@a', 'x', 'approved') ON CONFLICT DO NOTHING"))
    uf.time = NS(time=lambda: time.time() + OFF[0])
    far = next(x for x in inst if x["kind"] == "SOPT" and x["i"] not in want)
    w0 = uf.wanted
    uf.wanted = lambda: {far["under"]}
    OFF[0] = 61
    ok(await until(lambda: far["upstox"] in S.live()[0]["sub"]), "a quant started on a stock: its strikes are followed within the minute")
    ok(f["status"] == "connected" and len([c for c in S.conns]) == 1, "… on the same connection")
    ok(f["subscribed"] == len(S.live()[0]["sub"]), "… and the count is right", (f["subscribed"], len(S.live()[0]["sub"])))
    uf.wanted = w0
    OFF[0] = 0
    # drops
    k = len(S.conns)
    S.live()[0]["drop"] = "hard"
    ok(await until(lambda: len(S.conns) == k + 1 and f["status"] == "connected"), "the line breaks: connected again by itself")
    k = len(S.conns)
    S.live()[0]["drop"] = "soft"
    ok(await until(lambda: len(S.conns) == k + 1 and f["status"] == "connected"), "Upstox restarts its side: connected again")
    await real(1.7)
    S.quiet = True
    k = len(S.conns)
    ok(await until(lambda: len(S.conns) > k, 20), "connected but silent: a new connection is made")
    S.quiet = False
    ok(await until(lambda: f["status"] == "connected" and len(S.live()) == 1), "… and prices flow again")
    # a new token
    await real(1.7)
    k = len(S.conns)
    db_do(up.save_year, B, "t")
    ok(await until(lambda: S.live() and S.live()[-1]["tok"] == B), "a new 1-year token: the feed changes to it at once")
    ok(await until(lambda: len(S.live()) == 1), "… and the old line is closed")
    # switched off and on
    db_do(vendors.switch, "upstox", False, "t", True)
    t0 = time.time()
    ok(await until(lambda: not S.live()), "switched off: the line is closed")
    k = len(S.conns)
    await real(0.7)
    ok(len(S.conns) == k and f["status"] == "off" and resting(f), "… and stays closed", f)
    db_do(vendors.switch, "upstox", True, "t")
    ok(await until(lambda: f["status"] == "connected"), "switched on again: back")
    # the settings cannot be read for a moment
    cr = uf.creds

    def broken(*a):
        raise RuntimeError("database away")
    uf.creds = broken
    await real(0.6)
    ok(f["status"] == "connected" and S.live(), "the database is away: the prices go on")
    uf.creds = cr
    # refused
    await real(0.5)
    db_do(lambda c: c.execute("UPDATE upstox_settings SET sealed = sealed || jsonb_build_object('access_token', %s::text), day_exp = now() + interval '5 hours' WHERE id = 1",
                              (up.seal("access_token", C),)))
    S.tokens.pop(B)
    S.live()[0]["drop"] = "soft"
    ok(await until(lambda: S.live() and S.live()[-1]["tok"] == C), "the 1-year token is withdrawn: the daily sign-in takes over")
    ok("year" in db_do(up.row)["bad"], "… and the refused one is marked")
    n401 = sum(x[1] == B for x in S.calls)
    await real(0.5)
    ok(sum(x[1] == B for x in S.calls) == n401, "… and never tried again")
    S.tokens.pop(C)
    S.live()[0]["drop"] = "soft"
    ok(await until(lambda: f["error"] == "Upstox is not signed in"), "both refused: \"not signed in\"", f)
    ok(not resting(f), "… that is a trouble, not a switched-off vendor")
    n_ = len(S.calls)
    await real(0.6)
    ok(len(S.calls) == n_, "… and Upstox is left alone")
    # no right for the feed with the 1-year token → the other one
    S.tokens = {A: {"feed": False}, C: {}}
    db_do(up.save_year, A, "t")
    db_do(lambda c: c.execute("UPDATE upstox_settings SET bad = '{}' WHERE id = 1"))
    ok(await until(lambda: S.live() and S.live()[-1]["tok"] == C), "a 1-year token without the right to the feed: the daily sign-in is used")
    ok("year" not in db_do(up.row)["bad"], "… it is not marked as ended (it still works for history)")
    # limits
    S.auth = (429, "Too many requests", "UDAPI10005")
    S.live()[0]["drop"] = "soft"
    ok(await until(lambda: "Too many" in f["error"]), "too many requests: said so", f)
    S.auth = (500, "Server error", "UDAPI500")
    ok(await until(lambda: "Server error" in f["error"]), "Upstox has a fault: said so", f)
    S.auth = None
    ok(await until(lambda: f["status"] == "connected"), "… and back by itself")
    S.http = (503, "maintenance")
    await real(1.7)
    S.live()[0]["drop"] = "soft"
    ok(await until(lambda: f["status"] == "reconnecting"), "maintenance: reconnecting")
    S.http = None
    ok(await until(lambda: f["status"] == "connected"), "… and back")
    # the subscription is refused: smaller plans
    await real(1.7)
    S.early, S.max_full = "big", 1200
    S.live()[0]["drop"] = "soft"
    ok(await until(lambda: S.live() and len(S.live()[-1]["sub"]) == 1000 and f["status"] == "connected", 30), "Upstox allows less than written: a smaller list is followed",
       (f, [len(c["sub"]) for c in S.conns[-5:]]))
    sub = S.live()[-1]["sub"]
    ok(all(x["upstox"] in sub for x in inst if x["kind"] in ("INDEX", "FUT", "MCX") and x["upstox"]), "… with what matters most in it")
    S.early = 0
    # outside the hours
    hours.feeds_on = lambda *a: False
    ok(await until(lambda: not S.live() and f["status"] == "off"), "the day's sessions are over: the line is closed", f)
    hours.feeds_on = lambda *a: True
    ok(await until(lambda: f["status"] == "connected"), "the next morning: connected")
    ok(await until(lambda: len(S.live()[-1]["sub"]) >= 1000), "… and following")
    stop.set()
    hub.state = st0
    await asyncio.wait_for(asyncio.gather(t, p), 15)
    ok(not S.live() or await until(lambda: not S.live()), "the service stops: the line is closed")
    ok(not S.problems, "never over a limit, never a text frame, never more than two lines", S.problems[:4])
    return hub

OFF = [0]
asyncio.run(main())
with db.pool.connection() as c:
    logged = json.dumps([dict(r) for r in c.execute("SELECT path, note FROM upstox_calls").fetchall()], default=str)
ok(not any(t in logged for t in ("signatureA", "signatureB", "signatureC")), "no token in the call log")
db.pool.close()
print("FAILED: " + ", ".join(F) if F else "all pass", flush=True)
os._exit(bool(F))
