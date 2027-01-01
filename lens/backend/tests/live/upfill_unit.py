"""Missing days from Upstox (2027-01-01): through the real planner, downloader and files, in an empty test database and folder, at a made-up clock —
python -m tests.live.upfill_unit a|b|c"""
import json
import os
import sys
import zlib
from datetime import date, datetime, timedelta

from .upstox_stand import Stand

S = Stand()
os.environ.update(UPSTOX_API_BASE=S.base, UPSTOX_FILES_BASE=S.base + "/files", UPSTOX_RETRY="0.01", UPSTOX_RATE_WAIT="0.1",
                  UPSTOX_PER_SEC="2000", UPSTOX_PER_MIN="100000", UPSTOX_PER_30MIN="1000000")
from app import db, fyers as fy, lab, upfill, upstox as up, vendors            # noqa: E402

db.pool.open()
db.init_db()
F = []
IST = fy.IST


def ok(c, t, x=""):
    print(("PASS " if c else "FAIL ") + t + (f"  [{str(x)[:500]}]" if not c else ""), flush=True)
    c or F.append(t)


# ── the clock ──
class DT(datetime):
    now_ = datetime(2026, 12, 31, 19, 0, tzinfo=IST)

    @classmethod
    def now(cls, tz=None):
        return DT.fromtimestamp(cls.now_.timestamp(), tz or IST)


for m in (lab, upfill):
    m.datetime = DT
# ── the market: NIFTY, its weekly options (Tuesdays), monthly futures ──
HOL = {date(2026, 12, 25)}
day = lambda d: d.weekday() < 5 and d not in HOL                          # noqa: E731
WEEKS = [date(2026, 12, 15) + timedelta(days=7 * k) for k in range(12)]
FUTS = [date(2026, 12, 29), date(2027, 1, 26), date(2027, 2, 23)]
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
NAME = {}                                                                 # Fyers' symbol → the contract; Upstox's key → the contract
live = {}


def names(today):
    """both vendors' lists of what still trades on a day"""
    live.clear()
    S.lists["NSE"] = [{"segment": "NSE_INDEX", "instrument_key": "NSE_INDEX|Nifty 50", "trading_symbol": "NIFTY", "instrument_type": "INDEX"}]
    for e in sorted(set(WEEKS) | set(FUTS)):
        slot = {"futures": [], "options": []}
        ms = int(datetime(e.year, e.month, e.day, 23, 59, 59, tzinfo=IST).timestamp() * 1000)
        if e in FUTS:
            s, k = f"NSE:NIFTY{e:%y}{MON[e.month - 1]}FUT", f"NSE_FO|{e.month * 1000 + 1}"
            NAME[s] = NAME[k] = ("fut", e, None, None)
            slot["futures"].append(s)
            up_row = [(k, "FUT", 0)]
        else:
            up_row = []
        for st in range(25000, 27001, 50):
            for cp in ("CE", "PE"):
                tag = f"{e:%y}{MON[e.month - 1]}" if e in FUTS else f"{e:%y}{'123456789OND'[e.month - 1]}{e:%d}"
                s, k = f"NSE:NIFTY{tag}{st}{cp}", f"NSE_FO|{zlib.crc32(f'{e}{st}{cp}'.encode())}"
                NAME[s] = NAME[k] = ("opt", e, st, cp)
                slot["options"].append(s)
                up_row.append((k, cp, st))
        if e >= today:
            live[e] = slot
            if e <= today + timedelta(days=60):
                S.lists["NSE"] += [{"segment": "NSE_FO", "instrument_key": k, "exchange_token": k[7:], "instrument_type": t, "underlying_symbol": "NIFTY", "expiry": ms,
                                    "strike_price": float(st), "trading_symbol": "x"} for k, t, st in up_row]


NAME["NSE:NIFTY50-INDEX"] = NAME["NSE_INDEX|Nifty 50"] = ("spot", None, None, None)
lab.live_contracts = lambda idx: live if idx == "NIFTY" else {}


def candles(what, d):
    """a contract's minutes of a day: [(epoch, o, h, l, c, v, oi)] — the same whoever is asked"""
    if not day(d) or (what[1] and d > what[1]):
        return []
    if len(what) == 5:                                                    # a commodity: 09:00 – 23:55
        a = int(datetime(d.year, d.month, d.day, 9, 0, tzinfo=IST).timestamp())
        b = 130000 if what[0] == "fut" else 900 + abs(what[2] - 130000) / 10
        seed = zlib.crc32(repr(what).encode())
        return [(a + 60 * k, x, x + 2, x - 2, x + 1, seed % 50 + k % 7 + 1, 5000 + k) for k in range(895) for x in (float(round(b + ((seed >> 3) + k + d.toordinal()) % 60)),)]
    a = int(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).timestamp())
    seed = zlib.crc32(repr(what).encode())
    base = 26000 if what[0] != "opt" else 60 + abs(what[2] - 26000) / 10
    out = []
    for k in range(375):
        x = round(base + ((seed >> 3) + k * 7 + d.toordinal()) % 40 * 0.05 * (20 if what[0] != "opt" else 1), 2)
        out.append((a + 60 * k, x, round(x + 1, 2), round(x - 1, 2), round(x + 0.5, 2), 0 if what[0] == "spot" else 75 * ((seed + k) % 90 + 1), 0 if what[0] == "spot" else 75000 + k * 75))
    return out


def span(what, frm, to):
    out, d = [], frm
    while d <= to:
        out += candles(what, d)
        d += timedelta(days=1)
    return out


class Fy:
    """Fyers, as it was while it was signed in"""
    plan_name = "prime"

    def __init__(self):
        self.asked = []

    def lane(self, c):
        return self

    def call(self, name, path, p=None, symbol="", expired=False):
        if name != "history":
            return {"s": "no_data", "data": {}}
        self.asked.append(symbol)
        frm, to, w = date.fromisoformat(p["range_from"]), date.fromisoformat(p["range_to"]), NAME[symbol]
        if p["resolution"] in ("D", "1D"):
            r = []
            while frm <= to:
                m = candles(w, frm)
                if m:
                    r.append([m[0][0], m[0][1], max(x[2] for x in m), min(x[3] for x in m), m[-1][4], 0])
                frm += timedelta(days=1)
            return {"s": "ok", "candles": r}
        r = [list(x) for x in span(w, frm, to)]
        return {"s": "ok" if r else "no_data", "candles": r}


class Mood:
    """what Upstox does wrong in a test"""
    price, volume, drop, none, bad, minutes, gone = 0.0, 1.0, set(), set(), set(), 375, None
    asked = []


def iso(t):
    return datetime.fromtimestamp(t, IST).isoformat()


def up_candles(key, unit, frm, to):
    Mood.asked.append((key, unit, frm, to))
    if Mood.gone and len(Mood.asked) > Mood.gone[0]:
        Mood.gone[1]()
    w = NAME.get(key)
    if w is None or w in Mood.bad:
        return None
    frm, to = date.fromisoformat(frm), min(date.fromisoformat(to), DT.now().date() - timedelta(days=1))     # (the history ends yesterday)
    if w[1] and w[1] < DT.now().date():
        return None                                                       # an ended contract: unknown
    if w in Mood.none or (w[0] == "opt" and w[1] in Mood.none):
        return []
    if unit == "days":
        return [[iso(m[0][0]), m[0][1], max(x[2] for x in m), min(x[3] for x in m), m[-1][4], 0, 0] for m in (candles(w, frm + timedelta(days=k)) for k in range((to - frm).days + 1)) if m]
    assert (to - frm).days <= 31, "more than a month in one request"
    return [[iso(x[0]), x[1], x[2], x[3], round(x[4] + Mood.price, 2), int(x[5] * Mood.volume), x[6]] for x in span(w, frm, to) if (x[0] // 60 + 330) % 1440 - 555 < Mood.minutes]


def up_today(key):
    Mood.asked.append((key, "today", "", ""))
    w = NAME[key]
    return [[iso(x[0]), x[1], x[2], x[3], x[4], x[5], x[6]] for x in candles(w, DT.now().date())] if w not in Mood.none and w[1] not in (Mood.none - {None}) else []


S.candles, S.intraday = up_candles, up_today


def setup(stored_to):
    """everything stored by Fyers up to a day"""
    import shutil
    shutil.rmtree(lab.MARKET, ignore_errors=True)
    Mood.price, Mood.volume, Mood.none, Mood.bad, Mood.minutes, Mood.gone = 0.0, 1.0, set(), set(), 375, None
    Mood.asked.clear()
    with db.pool.connection() as c:
        for t in ("fyers_manifest", "fyers_expiries", "fyers_spot_daily", "fyers_jobs"):
            c.execute(f"DELETE FROM {t}")
        c.execute("UPDATE upstox_settings SET overlap = NULL, bad = '{}', fill_on = false WHERE id = 1")
    keep = DT.now_
    f = Fy()
    for d in sorted({x for x in WEEKS if x < stored_to} | {stored_to}):      # week by week, as the evenings did it
        DT.now_ = datetime(d.year, d.month, d.day, 19, 0, tzinfo=IST)
        names(d)
        p = {"sets": {"NIFTY": {"spot": True, "futures": True, "weekly": True}}, "starts": {"NIFTY": {k: "2026-12-10" for k in ("spot", "fut", "weekly")}},
             "near_only": True, "widths": {"NIFTY": 5}, "strikes": 5, "live_only": True}
        job = put("bulk", p)
        with db.pool.connection() as c:
            lab.plan_bulk(c, f, job)
            lab.run_bulk(c, f, job)
            c.execute("UPDATE fyers_jobs SET status = 'done'")
    with db.pool.connection() as c:
        # Fyers has the contracts that ended since too (this is how the stored days look in truth)
        for e in [x for x in WEEKS if date(2026, 12, 15) <= x < stored_to]:
            c.execute("INSERT INTO fyers_expiries (idx, kind, expiry, contracts) VALUES ('NIFTY', 'opt', %s, %s) ON CONFLICT DO NOTHING", (e, json.dumps({"futures": [], "options": ["NSE:X"]})))
        c.execute("UPDATE fyers_jobs SET status = 'done'")
    DT.now_ = keep
    names(DT.now().date())


def put(kind, params=None):
    with db.pool.connection() as c:
        return c.execute("INSERT INTO fyers_jobs (kind, params, status, by_admin) VALUES (%s, %s, 'running', 't') RETURNING *", (kind, json.dumps(params or {}))).fetchone()


def sql(q, *a):
    with db.pool.connection() as c:
        return c.execute(q, a).fetchall()


def run(fn, **params):
    """a job as the worker does it → (its answer, None) or (None, the error)"""
    job = put("upstox_" + fn.__name__, params)
    with db.pool.connection() as c:
        try:
            return fn(c, None, job), None
        except Exception as e:                                            # noqa: BLE001
            c.rollback()
            return None, e
        finally:
            c.execute("UPDATE fyers_jobs SET status = 'done' WHERE id = %s", (job["id"],))


def rows(path, d, where=""):
    import duckdb
    a = int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())
    return duckdb.sql(f"SELECT * FROM read_parquet('{path}', union_by_name=true) WHERE ts >= {a} AND ts < {a + 86400} {where} ORDER BY ts").fetchall()


import base64, time                                                       # noqa: E402, E401
e_ = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")      # noqa: E731
TOK = f"{e_({'a': 1})}.{e_({'exp': int(time.time() + 9e6)})}.signature-of-a-token"
S.tokens[TOK] = {}
with db.pool.connection() as c_:
    up.save_year(c_, TOK, "t")
    c_.execute("UPDATE lens_limits SET dl_at_once = 4 WHERE id = 1")
T = date(2026, 12, 31)


def part_a():
    setup(date(2026, 12, 29))                                             # Tue: its weekly and the December future ended that evening
    k0 = sql("SELECT count(*) AS n, sum(rows)::bigint AS r, max(range_to) AS d FROM fyers_manifest WHERE status = 'done'")[0]
    ok(k0["n"] > 50 and k0["d"] == date(2026, 12, 29), "the stored days: everything to 29 Dec", k0)
    base = sql("SELECT id, symbol, range_from, range_to, rows, checksum, source FROM fyers_manifest ORDER BY id")
    exp0 = sql("SELECT idx, kind, expiry FROM fyers_expiries ORDER BY 1, 2, 3")
    _, e = run(upfill.fill)
    ok(isinstance(e, ValueError) and "Compare" in str(e), "filling before the comparison: refused", e)
    # the comparison, on a day whose contracts still trade
    setup(date(2026, 12, 30))
    got, e = run(upfill.check)
    ok(e is None and got["ok"] and got["scripts"]["NIFTY"]["day"] == "2026-12-30", "the same prices, volumes and OI: passed", (got, e))
    ok(len(got["scripts"]["NIFTY"]["parts"]) >= 5, "the index, a future and the busiest options were compared", got["scripts"])
    Mood.price = 5.0
    got, _ = run(upfill.check)
    ok(not got["ok"] and "Prices differ" in got["scripts"]["NIFTY"]["note"], "other prices: not passed", got)
    Mood.price, Mood.volume = 0.0, 1 / 75
    got, _ = run(upfill.check)
    ok(not got["ok"] and "Volume is counted differently" in got["scripts"]["NIFTY"]["note"], "volume in lots instead of shares: found", got)
    Mood.volume, Mood.minutes = 1.0, 200
    got, _ = run(upfill.check)
    ok(not got["ok"] and "Too few minutes" in got["scripts"]["NIFTY"]["note"], "half a day only: not passed", got)
    Mood.minutes = 375
    setup(date(2026, 12, 29))
    base = sql("SELECT id, symbol, range_from, range_to, rows, checksum, source FROM fyers_manifest ORDER BY id")
    exp0 = sql("SELECT idx, kind, expiry FROM fyers_expiries ORDER BY 1, 2, 3")
    got, e = run(upfill.check)
    ok(e is None and got["ok"], "the last stored day an expiry day: the index and the future are compared", (got, e))
    # the fill: 30 Dec and today, 31 Dec (after the close)
    with db.pool.connection() as c:
        go, no = upfill.todo(c)
    ok(go == {"NIFTY": date(2026, 12, 30)} and not no, "two days are missing", (go, no))
    stray = sql("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, strike, cp, range_from, range_to) VALUES ('opt', 'NIFTY', 'NSE:NIFTYOLD', "
                                      "'2024-01-25', 21000, 'CE', '2024-01-10', '2024-01-25') RETURNING id")[0]["id"]
    Mood.asked.clear()
    msg, e = run(upfill.fill)
    ok(e is None and "1 script filled" in msg and "wait" not in msg, "filled", (msg, e))
    new = sql("SELECT * FROM fyers_manifest WHERE id > %s AND id <> %s", base[-1]["id"], stray)
    ok(new and all(r["status"] == "done" and r["source"] == "upstox" and r["range_from"] == date(2026, 12, 30) and r["range_to"] == T for r in new), "every new piece done, marked Upstox",
       [r for r in new if r["status"] != "done"][:2])
    kinds = {(r["kind"], r["expiry"]) for r in new}
    ok(kinds == {("spot", None), ("fut", FUTS[1]), ("fut", FUTS[2]), ("opt", date(2027, 1, 5))}, "the index, both futures and this week's options — nothing ended, nothing far", kinds)
    ok(len([r for r in new if r["kind"] == "opt"]) >= 22, "the strikes around the money", len(new))
    new = [r for r in new if r["status"] == "done"]
    bad = 0
    for r in new:
        w = NAME[r["symbol"]]
        for d in (date(2026, 12, 30), T):
            wh = f"AND strike = {r['strike']} AND cp = '{r['cp']}'" if r["kind"] == "opt" else ""
            have = rows(r["path"], d, wh)
            bad += [(h[0], round(h[4], 2)) for h in have] != [(x[0], x[4]) for x in candles(w, d)]
    ok(not bad, "every minute's price in the files is right (yesterday from the history, today from today's own address)", bad)
    ok(any(a[1] == "today" for a in Mood.asked) and all(a[3] <= "2026-12-31" for a in Mood.asked), "today was asked from its own address")
    same = sql("SELECT id, symbol, range_from, range_to, rows, checksum, source FROM fyers_manifest WHERE id <= %s ORDER BY id", base[-1]["id"])
    ok(same == base, "everything stored before is untouched")
    ok([x for x in exp0 if x not in sql("SELECT idx, kind, expiry FROM fyers_expiries ORDER BY 1, 2, 3")] == [], "no expiry was dropped")
    ok(sql("SELECT status, attempts FROM fyers_manifest WHERE id = %s", stray)[0] == {"status": "pending", "attempts": 0}, "Fyers' own waiting piece of 2024 was left alone")
    fut = next(r["path"] for r in new if r["kind"] == "fut" and r["expiry"] == FUTS[1])
    ok(len(rows(fut, date(2026, 12, 29))) == 375 and len(rows(fut, T)) == 375, "the future's file has the old and the new days")
    Mood.asked.clear()
    msg, e = run(upfill.fill)
    ok(e is None and "up to date" in msg and not Mood.asked, "once more: nothing to do, nothing asked", (msg, e))
    # Fyers comes back for the same day: its rows win
    with db.pool.connection() as c:
        r = next(r for r in new if r["kind"] == "fut" and r["expiry"] == FUTS[1])
        f = Fy()
        keep = candles
        globals()["candles"] = lambda w, d: [(*x[:4], x[4] + 2, *x[5:]) for x in keep(w, d)]
        c.execute("UPDATE fyers_manifest SET status = 'pending', attempts = 0 WHERE id = %s", (r["id"],))
        c.commit()
        lab.run_bulk(c, f, put("nightly"))
        globals()["candles"] = keep
    a, b = rows(fut, T), keep(NAME[r["symbol"]], T)
    ok(len(a) == 375 and all(abs(x[4] - y[4] - 2) < 0.01 for x, y in zip(a, b)), "Fyers' own minutes replace Upstox's when they come", a[:1])
    # the evening job by itself
    with db.pool.connection() as c:
        for on, hour, expect, why in ((False, 19, False, "not switched on"), (True, 12, False, "too early"), (True, 19, False, "nothing missing")):
            c.execute("UPDATE upstox_settings SET fill_on = %s, mode = 'manual' WHERE id = 1", (on,))
            got = upfill.due(c, datetime(2026, 12, 31, hour, 0, tzinfo=IST))
            ok(bool(got) == expect, f"the evening fill: {why} → not started", got)
        c.execute("DELETE FROM fyers_jobs")
        c.execute("DELETE FROM fyers_manifest WHERE range_to = '2026-12-31'")
        t = datetime(2026, 12, 31, 19, 0, tzinfo=IST)
        c.execute("UPDATE upstox_settings SET mode = 'paused' WHERE id = 1")
        ok(upfill.due(c, t) is None, "… Upstox switched off → not started")
        c.execute("UPDATE upstox_settings SET mode = 'manual' WHERE id = 1")
        ok(upfill.due(c, t) is not None and upfill.due(c, t) is None, "… missing and allowed → started once a day")
        c.rollback()


def part_b():
    # blocked: a contract ended in between
    setup(date(2026, 12, 18))
    n0 = sql("SELECT count(*) AS n FROM fyers_manifest")[0]["n"]
    with db.pool.connection() as c:
        go, no = upfill.todo(c)
    ok(not go and "22 Dec have ended" in no.get("NIFTY", ""), "21 Dec on is missing, but that week's options have ended: not half filled, the reason said", (go, no))
    msg, e = run(upfill.fill, force=True)
    ok(e is None and "Nothing filled" in msg and sql("SELECT count(*) AS n FROM fyers_manifest")[0]["n"] == n0, "… and nothing was planned", (msg, e))
    # one contract unknown at Upstox, one expiry it answers nothing for, one refused
    setup(date(2026, 12, 29))
    S.lists["NSE"] = [x for x in S.lists["NSE"] if NAME.get(x["instrument_key"]) != ("opt", date(2027, 1, 5), 26000, "CE")]
    Mood.bad = {("opt", date(2027, 1, 5), 26050, "CE")}
    Mood.none = {("fut", FUTS[2], None, None), ("opt", date(2027, 1, 5), 26100, "PE")}
    msg, e = run(upfill.fill, force=True)
    st = {(r["kind"], r["expiry"], r["strike"], r["cp"]): (r["status"], r["attempts"]) for r in sql("SELECT * FROM fyers_manifest WHERE range_to = '2026-12-31'")}
    ok(e is None and "3 without an answer wait for Fyers" in msg, "what Upstox could not give is said", (msg, e))
    ok(all(st[k] == ("pending", 0) for k in (("opt", date(2027, 1, 5), 26000, "CE"), ("opt", date(2027, 1, 5), 26050, "CE"), ("fut", FUTS[2], None, None))),
       "… and waits for Fyers, never \"does not exist\"", [st[k] for k in st if st[k][0] != "done"])
    ok(st[("opt", date(2027, 1, 5), 26100, "PE")][0] == "no_data", "a strike without one trade among traded ones: truly no data")
    ok(sum(v[0] == "done" for v in st.values()) == len(st) - 4, "everything else is done")
    f2 = Fy()
    with db.pool.connection() as c:
        lab.run_bulk(c, f2, put("nightly"))
    ok(len(f2.asked) == 3 and not sql("SELECT 1 FROM fyers_manifest WHERE status IN ('pending', 'failed')"), "Fyers later: asks only those three", f2.asked)
    path = sql("SELECT path FROM fyers_manifest WHERE kind = 'opt' AND expiry = '2027-01-05' LIMIT 1")[0]["path"]
    ok(len(rows(path, T, "AND strike = 26000 AND cp = 'CE'")) == 375 and len(rows(path, T, "AND strike = 25950 AND cp = 'CE'")) == 375, "… and both vendors' strikes are in one file")
    # a whole expiry without an answer
    setup(date(2026, 12, 29))
    Mood.none = {date(2027, 1, 5)}
    msg, e = run(upfill.fill, force=True)
    k = sql("SELECT status, count(*) AS n FROM fyers_manifest WHERE kind = 'opt' AND range_to = '2026-12-31' GROUP BY 1")
    ok(e is None and [x["status"] for x in k] == ["pending"], "nothing at all for an expiry: all of it waits for Fyers", (k, msg, e))
    # Upstox goes away in the middle
    setup(date(2026, 12, 29))
    Mood.gone = (12, lambda: setattr(S, "http", (502, "gateway")))
    msg, e = run(upfill.fill, force=True)
    S.http, Mood.gone = None, None
    k = {x["status"]: x["n"] for x in sql("SELECT status, count(*) AS n FROM fyers_manifest WHERE range_to = '2026-12-31' GROUP BY 1")}
    ok(isinstance(e, upfill.Wait) and isinstance(e, fy.NotConnected) and k.get("pending") and not k.get("running") and not k.get("no_data"), "Upstox goes away: the job waits, nothing is marked wrong", (e, k))
    with db.pool.connection() as c:
        ok(upfill.leftover(c), "… what was not answered is remembered", upfill.todo(c))
    msg, e = run(upfill.fill, force=True)
    k = {x["status"]: x["n"] for x in sql("SELECT status, count(*) AS n FROM fyers_manifest WHERE range_to = '2026-12-31' GROUP BY 1")}
    ok(e is None and set(k) == {"done"}, "… and the second go completes it", (msg, e, k))
    # the token is withdrawn in the middle
    setup(date(2026, 12, 29))
    Mood.gone = (12, lambda: S.tokens.pop(TOK, None))
    msg, e = run(upfill.fill, force=True)
    k = {x["status"]: x["n"] for x in sql("SELECT status, count(*) AS n FROM fyers_manifest WHERE range_to = '2026-12-31' GROUP BY 1")}
    ok(isinstance(e, upfill.Gone) and not k.get("running") and not k.get("no_data"), "the token is withdrawn: the job ends with the reason", (e, k))
    ok("year" in sql("SELECT bad FROM upstox_settings")[0]["bad"], "… and is marked, so nothing tries it again")
    msg, e = run(upfill.fill, force=True)
    ok(isinstance(e, upfill.Gone), "a fill without a sign-in: refused", e)
    S.tokens[TOK], Mood.gone = {}, None
    with db.pool.connection() as c:
        up.check(c)
    # cancelled in the middle
    Mood.gone = (len(Mood.asked) + 12, lambda: sql("UPDATE fyers_jobs SET status = 'cancelled' WHERE kind = 'upstox_fill' AND status = 'running' RETURNING id"))
    msg, e = run(upfill.fill, force=True)
    Mood.gone = None
    k = {x["status"]: x["n"] for x in sql("SELECT status, count(*) AS n FROM fyers_manifest WHERE range_to = '2026-12-31' GROUP BY 1")}
    ok(not k.get("running"), "cancelled: nothing stays half taken", (e, k))
    msg, e = run(upfill.fill, force=True)
    k = {x["status"]: x["n"] for x in sql("SELECT status, count(*) AS n FROM fyers_manifest WHERE range_to = '2026-12-31' GROUP BY 1")}
    ok(e is None and set(k) == {"done"}, "… started again: complete", (e, k))
    # over the year's end and a weekend: Mon 4 Jan, stored to Thu 31 Dec; before the close
    DT.now_ = datetime(2027, 1, 4, 11, 0, tzinfo=IST)
    names(date(2027, 1, 4))
    with db.pool.connection() as c:
        go, no = upfill.todo(c)
    ok(go == {"NIFTY": date(2027, 1, 1)}, "Monday morning: Friday is missing (today is not over)", (go, no))
    msg, e = run(upfill.fill, force=True)
    ok(e is None and sql("SELECT max(range_to) AS d FROM fyers_manifest WHERE status = 'done'")[0]["d"] == date(2027, 1, 3) or
       sql("SELECT max(range_to) AS d FROM fyers_manifest WHERE status = 'done'")[0]["d"] == date(2027, 1, 1), "… filled to Friday", (msg, e))
    fut = sql("SELECT path FROM fyers_manifest WHERE kind = 'fut' AND expiry = '2027-01-26' LIMIT 1")[0]["path"]
    ok(len(rows(fut, date(2027, 1, 1))) == 375 and not rows(fut, date(2027, 1, 4)), "… without a part of today")


GF, GO = [date(2027, 1, 5), date(2027, 2, 5), date(2027, 3, 5)], [date(2026, 12, 28), date(2027, 1, 28), date(2027, 2, 25)]
gold = {}


def gold_names(today):
    gold.clear()
    S.lists["MCX"] = []
    for e in sorted(set(GF) | set(GO)):
        ms = int(datetime(e.year, e.month, e.day, 23, 59, 59, tzinfo=IST).timestamp() * 1000)
        slot = {"futures": [], "options": []}
        tag = f"{e:%y}{MON[e.month - 1]}"
        for st, t in [(0, "FUT")] if e in GF else [(st, cp) for st in range(125000, 135001, 500) for cp in ("CE", "PE")]:
            sy, k = f"MCX:GOLDM{tag}{st or ''}{t}", f"MCX_FO|{zlib.crc32(f'g{e}{st}{t}'.encode())}"
            NAME[sy] = NAME[k] = ("fut", e, None, None, "GOLDM") if t == "FUT" else ("opt", e, st, t, "GOLDM")
            slot["futures" if t == "FUT" else "options"].append(sy)
            if e >= today:
                S.lists["MCX"].append({"segment": "MCX_FO", "instrument_key": k, "exchange_token": k[7:], "instrument_type": t, "underlying_symbol": "GOLDM", "expiry": ms,
                                       "strike_price": float(st), "trading_symbol": "x"})
        if e >= today:
            gold[e] = slot


def both(stored_to):
    """NIFTY and Gold Mini stored by Fyers up to a day"""
    setup(stored_to)
    Mood.minutes = 1000
    keep = DT.now_
    DT.now_ = datetime(stored_to.year, stored_to.month, stored_to.day, 8, 0, tzinfo=IST) + timedelta(days=1)      # (an evening session is complete the next morning)
    gold_names(stored_to)
    job = put("bulk", {"sets": {"GOLDM": {"futures": True, "monthly": True}}, "starts": {"GOLDM": {k: "2026-12-10" for k in ("fut", "monthly")}}, "near_only": True,
                       "widths": {"GOLDM": 4}, "strikes": 4, "live_only": True, "end": stored_to.isoformat()})
    with db.pool.connection() as c:
        f = Fy()
        lab.plan_bulk(c, f, job)
        lab.run_bulk(c, f, job)
        c.execute("UPDATE fyers_jobs SET status = 'done'")
    DT.now_ = keep
    gold_names(DT.now().date())


def work(kind, **params):
    """a job through the worker's own loop → its row afterwards"""
    from app import worker
    j = put(kind, params)["id"]
    with db.pool.connection() as c:
        c.execute("UPDATE fyers_jobs SET status = 'queued' WHERE id = %s", (j,))
        c.commit()
        worker.run_one(c)
    return sql("SELECT status, message, progress, wait_until FROM fyers_jobs WHERE id = %s", j)[0]


def part_c():
    """a commodity beside an index, and everything through the worker"""
    with db.pool.connection() as c:
        fy.load_scripts(c, 0)
        c.execute("INSERT INTO lens_scripts (symbol, name, grp, spot, step, lot, options_on) VALUES ('GOLDM', 'Gold Mini', 'commodity', 'MCX:GOLDM27JANFUT', 500, 10, true)")
        c.commit()
        fy.load_scripts(c, 0)
    lab.live_contracts = lambda idx: {"NIFTY": live, "GOLDM": gold}.get(idx, {})
    both(date(2026, 12, 29))
    k = {(x["kind"], x["expiry"]): x["d"] for x in sql("SELECT kind, expiry, max(range_to) AS d FROM fyers_manifest WHERE idx = 'GOLDM' AND status = 'done' GROUP BY 1, 2")}
    ok(k.get(("fut", GF[0])) == date(2026, 12, 29) and k.get(("opt", GO[1])) == date(2026, 12, 29), "Gold Mini is stored to 29 Dec", k)
    with db.pool.connection() as c:
        go, no = upfill.todo(c)
    ok(go == {"NIFTY": date(2026, 12, 30), "GOLDM": date(2026, 12, 30)} and not no, "both are missing days", (go, no))
    j = work("upstox_fill")
    ok(j["status"] == "failed" and "Compare" in j["message"], "worker: loading before the comparison → refused with the reason", j)
    j = work("upstox_check")
    ok(j["status"] == "done" and sql("SELECT overlap FROM upstox_settings")[0]["overlap"]["ok"], "worker: the comparison runs and passes", j)
    sql("DELETE FROM bt_runs RETURNING id")
    j = work("upstox_fill")
    ok(j["status"] == "done" and "2 scripts filled" in str(j["progress"]), "worker: the load runs to its end", j)
    ok({"GOLDM", "NIFTY"} <= {i for r in sql("SELECT strategy FROM bt_runs WHERE kind = 'blocks'") for i in r["strategy"]["indices"]}, "… and the backtest data of both is rebuilt after it")
    new = sql("SELECT * FROM fyers_manifest WHERE idx = 'GOLDM' AND source = 'upstox'")
    ok(new and all(r["status"] == "done" and r["range_to"] == date(2026, 12, 30) for r in new), "Gold Mini: only to 30 Dec, today's evening session is still open", [(r["symbol"], r["status"], r["range_to"]) for r in new][:5])
    ok({(r["kind"], r["expiry"]) for r in new} == {*(("fut", e) for e in GF), ("opt", GO[1])}, "… its futures and the near options", {(r["kind"], r["expiry"]) for r in new})
    bad = []
    for r in new:
        for d in (date(2026, 12, 29), date(2026, 12, 30)):
            have = rows(r["path"], d, f"AND strike = {r['strike']} AND cp = '{r['cp']}'" if r["kind"] == "opt" else "")
            if [(h[0], h[4]) for h in have] != [(x[0], x[4]) for x in candles(NAME[r["symbol"]], d)]:
                if d == date(2026, 12, 30) or have:
                    bad.append((r["symbol"], d, len(have)))
    ok(not bad, "… all 895 minutes of the day, 09:00 to 23:54, every price right", bad[:5])
    ok(sql("SELECT max(range_to) AS d FROM fyers_manifest WHERE idx = 'NIFTY' AND status = 'done'")[0]["d"] == T, "NIFTY in the same job: today too")
    j = work("upstox_fill")
    ok(j["status"] == "done" and "up to date" in str(j["progress"]), "worker: once more, nothing to do", j)
    # the morning after: yesterday's evening session is complete
    DT.now_ = datetime(2027, 1, 1, 8, 0, tzinfo=IST)
    names(date(2027, 1, 1)), gold_names(date(2027, 1, 1))
    j = work("upstox_fill")
    ok(j["status"] == "done" and sql("SELECT max(range_to) AS d FROM fyers_manifest WHERE idx = 'GOLDM' AND status = 'done'")[0]["d"] == T, "the next morning: 31 Dec of Gold Mini comes", j)
    DT.now_ = datetime(2026, 12, 31, 19, 0, tzinfo=IST)
    # Upstox away, then back; the sign-in gone
    both(date(2026, 12, 29))
    S.http = (502, "gateway")
    j = work("upstox_fill", force=True)
    ok(j["status"] == "waiting" and j["wait_until"] and "2 minutes" in j["message"], "worker: Upstox away → waits and says so", j)
    S.http = None
    sql("UPDATE fyers_jobs SET wait_until = now() - interval '1 second' WHERE status = 'waiting' RETURNING id")
    from app import worker
    with db.pool.connection() as c:
        worker.run_one(c)
    k = {x["status"] for x in sql("SELECT status FROM fyers_manifest")}
    ok(k <= {"done", "no_data"} and not sql("SELECT 1 FROM fyers_jobs WHERE status <> 'done'"), "… goes on by itself and completes", (k, sql("SELECT status, message FROM fyers_jobs WHERE status <> 'done'")))
    both(date(2026, 12, 29))
    S.tokens.pop(TOK)
    j = work("upstox_fill", force=True)
    ok(j["status"] == "failed" and j["message"] and not sql("SELECT 1 FROM fyers_manifest WHERE status = 'running'"), "worker: the sign-in is gone → ends with the reason", j)


{"a": part_a, "b": part_b, "c": part_c}[sys.argv[1]]()
db.pool.close()
print("FAILED: " + ", ".join(F) if F else "all pass", flush=True)
os._exit(bool(F))
