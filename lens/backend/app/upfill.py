"""Days loaded from Upstox (2027-01-01): what Fyers could not bring (not signed in, switched off, its subscription ended) — through the SAME plan,
pieces, merge and packing as Fyers' downloads (lab.plan_bulk / run_bulk), with Upstox answering the candle requests.

  · Free Upstox has minutes of indices, stocks and contracts STILL TRADING only. A day whose near contract has ended since cannot be completed:
    that script is left alone (never a day with its index and without its options) and the job says so.
  · Files of futures / options carry src = 2: where Fyers has the same minute, Fyers' is kept. manifest.source = 'upstox'.
  · The gate: `check` compares Upstox with what Fyers stored for the last day — prices, volume and OI — before anything is filled.
  · What Upstox does not answer goes back to waiting for Fyers, never marked as "does not exist"."""
import json
import os
from datetime import date, datetime, timedelta

from . import fyers as fy
from . import lab, vendors
from . import upstox as up

SRC = 2


def near(c):
    """two vendors' closes are the same within: one 5-paise step · 0.1 % of an option's price · an index or a future of 26,000: 3.6 points"""
    c = abs(c)
    return max(0.051, min(0.001 * c, 1 + 0.0001 * c))


PASS_PCT = 98.0
KEEP_CHECK_DAYS = 30
BACK_DAYS = 31


class Wait(fy.NotConnected):
    """Upstox could not be reached: the job goes on in two minutes"""


class Gone(fy.NotConnected):
    """not signed in any more: the job ends with the reason"""


def _exp(ms):
    return datetime.fromtimestamp(ms / 1000, fy.IST).date() if ms else None


def key_map(c, scripts):
    """{Fyers' symbol: Upstox's key}: the scripts' price lines, and every live contract of the plan by (script, expiry, strike, CE / PE)"""
    lists, by, eq = {}, {}, {}
    for idx in scripts:
        ex = (fy.INDICES[idx]["spot"] or "NSE:").split(":")[0]
        if ex not in lists:
            lists[ex] = up.contracts(ex)
            for x in lists[ex]:
                if x["type"] in ("FUT", "CE", "PE"):
                    by[(x["under"], _exp(x["expiry"]), None if x["type"] == "FUT" else float(x["strike"]), None if x["type"] == "FUT" else x["type"])] = x["key"]
                elif x["seg"] == "NSE_EQ":
                    eq[x["symbol"]] = x["key"]
    out = {}
    for idx in scripts:
        s = fy.INDICES[idx]["spot"]
        k = up.INDEX_KEYS.get(idx) or eq.get(s.split(":")[-1].removesuffix("-EQ"))
        if k:
            out[s] = k
    today = datetime.now(fy.IST).date()
    for idx in scripts:
        for e, con_ in lab.live_contracts(idx).items():
            for s in con_["futures"]:
                out[s] = by.get((idx, e, None, None))
    for r in c.execute("SELECT DISTINCT symbol, idx, kind, expiry, strike, cp FROM fyers_manifest WHERE idx = ANY(%s) AND kind <> 'spot' AND expiry >= %s",
                       (list(scripts), today)).fetchall():
        out[r["symbol"]] = by.get((r["idx"], r["expiry"], None, None) if r["kind"] == "fut" else (r["idx"], r["expiry"], float(r["strike"]), r["cp"]))
    return {k: v for k, v in out.items() if v}


def _epoch(t):
    return int(datetime.fromisoformat(str(t)).timestamp())


class Source:
    """Upstox in the place of fyers.Fyers for the downloader: only candles of what still trades"""
    source, extra, plan_name = "upstox", {"src": SRC}, "prime"

    def __init__(self, c, job_id, keys=None, claim=""):
        self.c, self.job_id, self.keys, self.claim = c, job_id, keys if keys is not None else {}, claim
        try:
            self.u = up.Upstox(c, job_id)
        except up.Stop as e:
            raise Gone(str(e)) from None

    def lane(self, c):
        return Source(c, self.job_id, self.keys, self.claim)

    def call(self, name, path, p=None, symbol="", expired=False):
        if name != "history" or expired:
            return {"s": "no_data", "candles": [], "data": {}}
        key = self.keys.get(symbol)
        if not key:
            raise lab.Refused(f"Upstox does not list {symbol}")
        try:
            rows = (self.days if p["resolution"] in ("D", "1D") else self.minutes)(key, date.fromisoformat(p["range_from"]), date.fromisoformat(p["range_to"]))
        except up.Offline as e:
            raise Wait(str(e)) from None
        except up.Stop as e:
            raise Gone(str(e)) from None
        except up.Bad as e:
            raise lab.Refused(f"Upstox refused {symbol}: {e}".replace("Invalid symbol", "unknown symbol")) from None
        return {"s": "ok" if rows else "no_data", "candles": rows}

    def minutes(self, key, frm, to):
        today = datetime.now(fy.IST).date()
        rows, cur = [], frm
        while cur <= min(to, today - timedelta(days=1)):
            end = min(cur + timedelta(days=27), to, today - timedelta(days=1))
            rows += self.u.candles(key, cur, end)
            cur = end + timedelta(days=1)
        if frm <= today <= to:                                   # (the history starts yesterday; today has its own address)
            rows += [r for r in self.u.today(key) if str(r[0])[:10] == today.isoformat()]
        return [[_epoch(r[0]), r[1], r[2], r[3], r[4], r[5], r[6] if len(r) > 6 else None] for r in rows]

    def days(self, key, frm, to):
        today = datetime.now(fy.IST).date()
        rows = self.u.candles(key, frm, to, "days") if frm <= to else []
        if frm <= today <= to and not any(str(r[0])[:10] == today.isoformat() for r in rows):
            m = [r for r in self.u.today(key) if str(r[0])[:10] == today.isoformat()]
            if m:                                                # (without today's level the planner takes today for a holiday)
                rows = [*rows, [m[0][0], m[0][1], max(r[2] for r in m), min(r[3] for r in m), m[-1][4], 0, 0]]
        return [[_epoch(r[0]), *r[1:6]] for r in rows]


def last_days(c, scripts=None):
    """{script: {set: the last day stored}}"""
    out = {}
    for r in c.execute("SELECT idx, kind, max(range_to) AS d FROM fyers_manifest WHERE status IN ('done', 'no_data') GROUP BY 1, 2").fetchall():
        if r["idx"] in fy.INDICES and (not scripts or r["idx"] in scripts):
            out.setdefault(r["idx"], {})[r["kind"]] = r["d"]
    return out


def day_end(idx, now=None):
    """the last complete day: a commodity's only after midnight"""
    now = now or datetime.now(fy.IST)
    return now.date() - timedelta(days=1) if lab.is_mcx(idx) else lab.data_end(now)


def todo(c, scripts=None, now=None):
    """→ ({script: first missing day}, {script: why it cannot be completed from Upstox})"""
    now = now or datetime.now(fy.IST)
    today = now.date()
    sets = lab.update_params(c)["sets"]
    have = last_days(c, scripts)
    go, no = {}, {}
    for idx, h in have.items():
        want = sets.get(idx) or {}
        kinds = [k for k, on in (("spot", want.get("spot")), ("fut", want.get("futures")), ("opt", want.get("weekly") or want.get("monthly"))) if on and k in h]
        if not kinds:
            continue
        frm = min(h[k] for k in kinds) + timedelta(days=1)
        end = day_end(idx, now)
        while frm <= end and frm.weekday() >= 5:
            frm += timedelta(days=1)
        if frm > end:
            continue
        if (today - frm).days > BACK_DAYS:
            no[idx] = f"missing since {frm:%d %b} — too long for Upstox, load it from Fyers"
            continue
        gone = [r["expiry"] for r in c.execute("SELECT DISTINCT expiry FROM fyers_expiries WHERE idx = %s AND expiry >= %s AND expiry < %s AND kind = ANY(%s) "
                                               "AND NOT (kind = 'opt' AND contracts IS NOT NULL AND jsonb_array_length(coalesce(contracts -> 'options', '[]'::jsonb)) = 0) "
                                               "ORDER BY expiry", (idx, frm, today, [k for k in kinds if k != "spot"])).fetchall()]
        if gone:
            no[idx] = f"{frm:%d %b} on: the contracts of {gone[0]:%d %b} have ended — only Fyers still has them"
            continue
        go[idx] = frm
    return go, no


def leftover(c, now=None):
    """pieces planned but never answered (a fill that stopped in the middle: Upstox away, cancelled, a restart) → {id: script}. Their day counts as
    begun, so `todo` no longer names it. Not the ones Upstox itself refused or answered empty (`back`): those wait for Fyers"""
    today = (now or datetime.now(fy.IST)).date()
    return {r["id"]: r["idx"] for r in c.execute("SELECT id, idx FROM fyers_manifest WHERE status IN ('pending', 'failed', 'recheck') AND last_error NOT LIKE 'Upstox%%' "
                                                 "AND range_from >= %s AND (kind = 'spot' OR expiry >= %s)", (today - timedelta(days=BACK_DAYS), today)).fetchall()
            if r["idx"] in fy.INDICES}


def passed(c):
    """did the last price check pass, and is it fresh?"""
    o = up.row(c)["overlap"] or {}
    return bool(o.get("ok") and o.get("at") and datetime.now(fy.IST) - datetime.fromisoformat(o["at"]) <= timedelta(days=KEEP_CHECK_DAYS))


def fill(c, f, job):
    """an upstox_fill job: every stored script brought up to the last complete day, where Upstox can complete it"""
    jp = job.get("params") or {}
    if not passed(c) and not jp.get("force"):
        raise ValueError("Compare Upstox's prices with the stored ones first")
    go, no = todo(c, set(jp["pick"]) if jp.get("pick") else None)
    old = {i: x for i, x in leftover(c).items() if not jp.get("pick") or x in jp["pick"]}
    if not go and not old:
        msg = "Nothing filled. " + ("; ".join(f"{k}: {v}" for k, v in sorted(no.items())[:4]) if no else "Everything is up to date")
        lab.progress(c, job["id"], step="Finished", summary=msg)
        return msg
    since = datetime.now(fy.IST)
    S = Source(c, job["id"], key_map(c, list({*go, *old.values()})))
    base = lab.update_params(c, None, {"symbols": list(go)})
    for mcx in (False, True):
        part = {i: v for i, v in base["sets"].items() if i in go and lab.is_mcx(i) == mcx}
        if part:
            lab.plan_bulk(c, S, {**job, "params": {**base, "sets": part, "live_only": True, "end": day_end(next(iter(part))).isoformat(),
                                                   "starts": {i: {k: go[i].isoformat() for k in ("spot", "fut", "weekly", "monthly")} for i in part}}})
    S.keys.update(key_map(c, list(go)))                         # the contracts planned just now
    today = since.date()
    ids = [r["id"] for r in c.execute("SELECT id, idx, kind, expiry, range_from FROM fyers_manifest WHERE idx = ANY(%s) AND status IN ('pending', 'failed', 'recheck')",
                                      (list(go),)).fetchall() if r["range_from"] >= go[r["idx"]] and (r["kind"] == "spot" or r["expiry"] >= today)]
    ids = sorted({*ids, *old})
    if ids:
        c.execute("UPDATE fyers_manifest SET attempts = 0 WHERE id = ANY(%s)", (ids,))
        c.commit()
        S.claim = f" AND id = ANY(ARRAY[{','.join(str(int(i)) for i in ids)}]::bigint[])"
        try:
            lab.run_bulk(c, S, job)
        finally:
            c.rollback()
            back(c, ids)
    k = c.execute("SELECT count(*) FILTER (WHERE status = 'done') AS done, count(*) FILTER (WHERE status = 'pending') AS left, coalesce(sum(rows) FILTER "
                  "(WHERE status = 'done'), 0)::bigint AS rows FROM fyers_manifest WHERE id = ANY(%s)", (ids,)).fetchone()
    n = len({*go, *old.values()})
    msg = f"{n} script{'s' if n != 1 else ''} filled from Upstox: {k['done']:,} pieces, {k['rows']:,} minutes"
    if k["left"]:
        msg += f" · {k['left']:,} without an answer wait for Fyers"
    if no:
        msg += f" · {len(no)} not filled ({next(iter(sorted(no.items())))[0]}: {no[sorted(no)[0]]})"
    lab.progress(c, job["id"], step="Finished", summary=msg)
    return msg


def back(c, ids):
    """after the run: refused or unfinished pieces wait for Fyers; an expiry Upstox gave nothing at all for too (it dropped an ended contract
    early); the rest is packed"""
    c.execute("UPDATE fyers_manifest SET status = 'pending', attempts = 0, last_error = CASE WHEN last_error LIKE 'Upstox%%' THEN last_error ELSE '' END "
              "WHERE id = ANY(%s) AND status NOT IN ('done', 'no_data')", (ids,))
    c.execute("UPDATE fyers_manifest SET status = 'pending', attempts = 0, last_error = 'Upstox gave no minutes' WHERE id = ANY(%s) AND status = 'no_data' AND (kind <> 'opt' "
              "OR (idx, expiry) IN (SELECT idx, expiry FROM fyers_manifest WHERE id = ANY(%s) AND kind = 'opt' GROUP BY 1, 2 HAVING bool_and(status = 'no_data')))",
              (ids, ids))
    c.commit()
    for r in c.execute("SELECT DISTINCT idx, expiry FROM fyers_manifest WHERE id = ANY(%s) AND kind = 'opt' AND status = 'done'", (ids,)).fetchall():
        out = lab.pack_expiry(r["idx"], r["expiry"])
        if out:
            c.execute("UPDATE fyers_manifest SET path = %s, bytes = 0 WHERE idx = %s AND kind = 'opt' AND expiry = %s AND status = 'done'", (out, r["idx"], r["expiry"]))
            c.execute("UPDATE fyers_manifest SET bytes = %s WHERE id = (SELECT min(id) FROM fyers_manifest WHERE path = %s)", (os.path.getsize(out), out))
    c.commit()


# ── the price check ──
def _stored(files, day, where=""):
    """{key: {minute: (close, volume, oi)}} of one day from Fyers' rows of the stored files"""
    a = int(datetime(day.year, day.month, day.day, tzinfo=fy.IST).timestamp())
    con = lab.duck()
    try:
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({json.dumps(files)}, union_by_name=true)").fetchall()}
        g = lambda k: k if k in cols else f"NULL AS {k}"         # noqa: E731
        rows = con.execute(f"SELECT ts, close, {g('volume')}, {g('oi')}, {g('strike')}, {g('cp')} FROM read_parquet({json.dumps(files)}, union_by_name=true) "
                           f"WHERE ts >= {a} AND ts < {a + 86400} {'AND COALESCE(src, 0) = 0' if 'src' in cols else ''} {where}").fetchall()
    finally:
        con.close()
    out = {}
    for ts, cl, v, o, k, cp in rows:
        out.setdefault((k, cp), {})[int(ts)] = (cl, v, o)
    return out


def compare(mine, theirs):
    """(minutes in common, % of closes the same, volume ratio, OI ratio) — ratios of the sums; None without numbers"""
    n = eq = 0
    s = [0.0, 0.0, 0.0, 0.0]
    for ts, (cl, v, o) in mine.items():
        x = theirs.get(ts)
        if x is None or cl is None or x[0] is None:
            continue
        n += 1
        eq += abs(float(cl) - float(x[0])) <= near(float(cl))
        for i, (p, q) in enumerate(((v, x[1]), (o, x[2]))):
            if p and q:
                s[2 * i] += float(p)
                s[2 * i + 1] += float(q)
    return n, round(100.0 * eq / n, 2) if n else 0.0, round(s[1] / s[0], 3) if s[0] else None, round(s[3] / s[2], 3) if s[2] else None


def check(c, f, job):
    """an upstox_check job: NIFTY, BANKNIFTY and SENSEX on the last stored day — the index, a future and the busiest options still trading"""
    today = datetime.now(fy.IST).date()
    scripts = [i for i in fy.BASE_INDICES if i in last_days(c)]
    S = Source(c, job["id"], key_map(c, scripts))
    out = {}
    for n_, idx in enumerate(scripts):
        lab.job_check(c, job["id"])
        lab.progress(c, job["id"], step=f"Comparing {idx}", done=n_, total=len(scripts))
        parts = []
        rs = c.execute("SELECT kind, expiry, symbol, path, max(range_to) AS d FROM fyers_manifest WHERE idx = %s AND status = 'done' AND path <> '' AND "
                       "COALESCE(source, 'fyers') = 'fyers' AND (kind = 'spot' OR expiry >= %s) GROUP BY 1, 2, 3, 4 ORDER BY d DESC, expiry", (idx, today)).fetchall()
        spot = next((r for r in rs if r["kind"] == "spot" and os.path.exists(r["path"])), None)
        day = spot["d"] if spot else None
        while day and spot and not (mine := _stored([spot["path"]], day)) and (spot["d"] - day).days < 7:
            day -= timedelta(days=1)                             # (the last days of the piece were holidays)
        if not spot or not mine:
            out[idx] = {"ok": False, "note": "No stored day to compare with"}
            continue

        def theirs(sym):
            try:
                return {r[0]: (r[4], r[5], r[6]) for r in S.minutes(S.keys[sym], day, day)} if sym in S.keys else None
            except up.Bad:
                return None
            except up.Offline as e:
                raise Wait(str(e)) from None
            except up.Stop as e:
                raise Gone(str(e)) from None
        t = theirs(fy.INDICES[idx]["spot"])
        parts.append(("index", *compare(mine[(None, None)], t or {})))
        for r in [x for x in rs if x["kind"] == "fut" and os.path.exists(x["path"])][:1]:
            m, t = _stored([r["path"]], day), theirs(r["symbol"])
            if m and t is not None:
                parts.append(("future", *compare(m[(None, None)], t)))
        for path in list(dict.fromkeys(x["path"] for x in rs if x["kind"] == "opt" and os.path.exists(x["path"])))[:1]:
            m = _stored([path], day)
            sym = {(x["strike"], x["cp"]): x["symbol"] for x in c.execute("SELECT strike, cp, symbol FROM fyers_manifest WHERE path = %s", (path,)).fetchall()}
            for k in sorted(m, key=lambda k: -sum(x[1] or 0 for x in m[k].values()))[:4]:
                t = theirs(sym.get((int(k[0]), k[1]), ""))
                if t is not None:
                    parts.append((f"{int(k[0])} {k[1]}", *compare(m[k], t)))
        bad = [p[0] for p in parts if p[1] < 0.9 * len(mine[(None, None)]) and p[0] in ("index", "future") or p[1] == 0]
        off = [p[0] for p in parts if p[2] < PASS_PCT]
        vol = [p for p in parts if p[0] != "index" and p[3] is not None and not 0.98 <= p[3] <= 1.02]
        opts = len(parts) > 1
        out[idx] = {"ok": not bad and not off and not vol and opts, "day": day.isoformat(), "parts": [list(p) for p in parts],
                    "note": f"Too few minutes: {', '.join(bad)}" if bad else f"Prices differ: {', '.join(off)}" if off else
                            f"Volume is counted differently ({vol[0][3]}× of the stored one)" if vol else "" if opts else
                            "Only the index could be compared (the stored contracts have ended) — load a recent day from Fyers first"}
    res = {"ok": bool(out) and all(x["ok"] for x in out.values()), "at": datetime.now(fy.IST).isoformat(), "scripts": out}
    c.execute("UPDATE upstox_settings SET overlap = %s::jsonb WHERE id = 1", (json.dumps(res),))
    c.commit()
    lab.progress(c, job["id"], step="Finished", summary="Upstox gives the same prices and volumes" if res["ok"] else
                 "; ".join(f"{k}: {v['note']}" for k, v in out.items() if v["note"]) or "Nothing to compare")
    return res


def due(c, now=None):
    """the evening (from 18:50) when Fyers cannot bring the day: one fill from Upstox — only when the admin switched it on and its check passed"""
    now = now or datetime.now(fy.IST)
    if now.weekday() >= 5 or now.hour * 60 + now.minute < 18 * 60 + 50:
        return None
    r = up.row(c)
    if not r["fill_on"] or vendors.off_why("upstox", r, now) or fy.token_valid(fy.settings(c), now) or not passed(c):
        return None
    if c.execute("SELECT 1 FROM fyers_jobs WHERE (kind = 'upstox_fill' AND created_at >= %s) OR status IN ('queued', 'running') LIMIT 1",
                 (datetime.combine(now.date(), datetime.min.time(), fy.IST),)).fetchone():
        return None
    if not todo(c, None, now)[0] and not leftover(c, now):
        return None
    return c.execute("INSERT INTO fyers_jobs (kind, by_admin) VALUES ('upstox_fill', 'schedule') RETURNING id").fetchone()["id"]
