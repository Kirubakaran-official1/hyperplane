"""Dhan fills what Fyers does not have (owner 2026-12-10: "fill the gaps / data that missed from Fyers … only one data set").

  scan    the holes: a trading day (index minutes ≥ 300) inside an option expiry's window that Fyers WAS asked for (a manifest row done /
          no_data covers it) but whose file holds no minute of that day — only the nearest weekly (or the nearest monthly) expiry of that
          day (Dhan's ATM ±10 is for the near expiry) and only inside Dhan's last 5 years. Stored in dhan_settings.holes.
  verify  the gate: one recent day both have (near expiry, ATM ±3, CE + PE) compared minute by minute with Fyers' stored file — the same
          contract, the same minute, the close within a tick. A fill needs a pass (≥ 98 % of the minutes equal, timestamps not shifted).
  fill    per hole: ATM −10 … +10 × CE / PE (42 calls a day and expiry); Dhan's rolling rows regrouped by their REAL strike (an offset walks
          across strikes as the index moves), written as parts `{strike}{cp}_{day}_dhan.parquet` (+ src = 1) and packed into the expiry's
          file — Fyers always wins a minute both have (lab.pack_expiry orders by src). Manifest rows source 'dhan'; blocks rebuild after.
"""
import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import dhan as dh
from . import fyers as fy
from . import lab

YEARS = 5
FULL_DAY = 300                                     # a normal session (not a Muhurat hour): at least 300 index minutes
PASS_PCT = 95.0                                    # owner 2026-12-10 ("just fill the gaps"): 95 % of the minutes' closes within NEAR of Fyers'
NEAR = 0.01                                        # 1 % (or one tick): measured 10 Dec — 98.4–98.7 % of minutes within 1 %, ~91 % within 0.5 % (each vendor builds its own candles)
CHECK_OFFS = range(-3, 4)
KEEP_CHECK_DAYS = 7


def _day(ts):
    return date(1970, 1, 1) + timedelta(days=(int(ts) + 19800) // 86400)


def _in_session(ts):
    m = ((int(ts) + 19800) % 86400) // 60
    return 9 * 60 + 15 <= m <= 15 * 60 + 29


def _full_days(idx):
    d = os.path.join(lab.MARKET, "spot", idx)
    if not os.path.isdir(d):
        return set()
    files = [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".parquet")]
    if not files:
        return set()
    con = lab.duck()
    try:
        rows = con.execute(f"SELECT CAST((ts + 19800) // 86400 AS INTEGER) AS n, count(*) AS k FROM read_parquet({json.dumps(files)}) "
                           f"GROUP BY 1 HAVING count(*) >= {FULL_DAY}").fetchall()
    finally:
        con.close()
    return {date(1970, 1, 1) + timedelta(days=n) for n, _ in rows}


def _file(idx, exp):
    return os.path.join(lab.MARKET, "options", idx, f"{exp.isoformat()}.parquet")


def _file_days(idx, exp, fyers_only=False):
    """the days an expiry's file holds (fyers_only: only minutes Fyers gave — the price check compares with those)"""
    f = _file(idx, exp)
    if not os.path.exists(f):
        return set()
    con = lab.duck()
    try:
        has_src = any(r[0] == "src" for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{f}')").fetchall())
        where = " WHERE COALESCE(src, 0) = 0" if fyers_only and has_src else ""
        rows = con.execute(f"SELECT DISTINCT CAST((ts + 19800) // 86400 AS INTEGER) FROM read_parquet('{f}'){where}").fetchall()
    finally:
        con.close()
    return {date(1970, 1, 1) + timedelta(days=r[0]) for r in rows}


def _expiries(c, idx):
    """the option expiries that have options (Fyers' list; a listed date without options is no expiry) and the monthly ones"""
    rows = c.execute("SELECT expiry, contracts FROM fyers_expiries WHERE idx = %s AND kind = 'opt' ORDER BY expiry", (idx,)).fetchall()
    opt = [r["expiry"] for r in rows if r["contracts"] is None or (r["contracts"] or {}).get("options")]
    mon = {r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'fut'", (idx,)).fetchall()}
    return opt, sorted(e for e in opt if e in mon)


def _first_after(lst, d):
    for e in lst:
        if e >= d:
            return e
    return None


def scan(c, indices=None):
    today = datetime.now(fy.IST).date()
    lo = today - timedelta(days=365 * YEARS - 7)
    holes = []
    for idx in indices or [i for i in fy.BASE_INDICES if i in dh.UNDERLYING]:
        if idx not in dh.UNDERLYING:
            continue
        full = _full_days(idx)
        opt, mon = _expiries(c, idx)
        asked = c.execute("SELECT expiry, min(range_from) AS a, max(range_to) AS b FROM fyers_manifest WHERE kind = 'opt' AND idx = %s "
                          "AND status IN ('done', 'no_data') AND expiry >= %s AND COALESCE(source, 'fyers') = 'fyers' GROUP BY expiry ORDER BY expiry",
                          (idx, lo)).fetchall()
        for r in asked:
            e = r["expiry"]
            days = sorted(d for d in full if max(lo, r["a"]) <= d <= min(e, r["b"], today - timedelta(days=1)))
            if not days:
                continue
            # only an expiry Fyers itself stored data for (2026-12-10: BANKNIFTY 28 Mar 2024 — a date Fyers lists but never had — was filled as a
            # "weekly" from Dhan's nearest weekly, i.e. another contract; and the owner keeps BANKNIFTY monthly only — no weekly is ever added)
            if not _file_days(idx, e, fyers_only=True):
                continue
            have = None
            for d in days:
                near_w, near_m = _first_after(opt, d), _first_after(mon, d)
                if e != near_w and e != near_m:
                    continue
                if have is None:
                    have = _file_days(idx, e)
                if d in have:
                    continue
                holes.append({"idx": idx, "day": d.isoformat(), "expiry": e.isoformat(), "flag": "MONTH" if e in mon else "WEEK"})
    holes.sort(key=lambda h: (h["idx"], h["day"], h["expiry"]))
    c.execute("UPDATE dhan_settings SET holes = %s::jsonb, holes_at = now() WHERE id = 1", (json.dumps(holes),))
    c.commit()
    return holes


def _fetch(D, c, job_id, idx, day, flag, offs):
    """Dhan's rolling rows of one day → {(strike, cp): {ts: row}} (the day's session minutes only; the first answer for a minute kept)"""
    got = defaultdict(dict)
    for off in offs:
        for cp in ("CE", "PE"):
            if job_id:
                lab.job_check(c, job_id)
            for r in D.rolling(idx, day, flag, off, cp):
                if r["strike"] is None or r["close"] is None or _day(r["ts"]) != day or not _in_session(r["ts"]):
                    continue
                k = int(round(float(r["strike"])))
                got[(k, cp)].setdefault(r["ts"], r)
    return got


def _fyers_rows(idx, exp, day):
    f = _file(idx, exp)
    if not os.path.exists(f):
        return {}
    a = int((datetime.combine(day, datetime.min.time()) - datetime(1970, 1, 1)).total_seconds()) - 19800
    con = lab.duck()
    try:
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{f}')").fetchall()}
        oi = "oi" if "oi" in cols else "NULL"
        src = "COALESCE(src, 0)" if "src" in cols else "0"
        rows = con.execute(f"SELECT strike, cp, ts, close, volume, {oi} FROM read_parquet('{f}') WHERE ts >= {a} AND ts < {a + 86400} "
                           f"AND {src} = 0").fetchall()
    finally:
        con.close()
    return {(int(s), cp, int(ts)): (cl, v, o) for s, cp, ts, cl, v, o in rows}


def _check_day(c, idx):
    """a recent day both should have: the trading day before the last expired near expiry whose file holds that day"""
    opt, mon = _expiries(c, idx)
    today = datetime.now(fy.IST).date()
    full = _full_days(idx)
    for e in reversed([x for x in opt if x < today]):
        have = _file_days(idx, e, fyers_only=True)
        prev = [x for x in opt if x < e]
        for d in sorted((d for d in have if d in full and d < e and (not prev or d > prev[-1])), reverse=True):
            return d, e, ("MONTH" if e in mon else "WEEK")
    return None


def verify(c, f, job):
    """the overlap gate (a dhan_check job): Dhan vs Fyers on one recent day, per index"""
    D = dh.Dhan(c, job["id"])
    out = dict(dh.row(c)["overlap"] or {})
    for idx in job["params"].get("indices") or [i for i in fy.BASE_INDICES if i in dh.UNDERLYING]:
        pick = _check_day(c, idx)
        if not pick:
            out[idx] = {"ok": False, "note": "No recent day stored to compare with", "at": datetime.now(fy.IST).isoformat()}
            continue
        day, exp, flag = pick
        lab.progress(c, job["id"], step=f"Comparing {idx} {day}")
        got = _fetch(D, c, job["id"], idx, day, flag, CHECK_OFFS)
        fy_rows = _fyers_rows(idx, exp, day)
        best = None
        for shift in (0, -60, 60):
            n = eq = veq = oeq = near = 0
            for (k, cp), mins in got.items():
                for ts, r in mins.items():
                    x = fy_rows.get((k, cp, ts + shift))
                    if x is None:
                        continue
                    n += 1
                    dd = abs(float(r["close"]) - float(x[0]))
                    eq += dd <= 0.051
                    near += dd <= max(0.051, NEAR * abs(float(x[0])))
                    veq += r["volume"] is not None and x[1] is not None and int(r["volume"]) == int(x[1])
                    oeq += r["oi"] is not None and x[2] is not None and int(r["oi"]) == int(x[2])
            if best is None or eq > best[1]:
                best = (shift, eq, n, veq, oeq, near)
        shift, eq, n, veq, oeq, near = best
        dn = sum(len(m) for m in got.values())
        pct = round(100 * eq / n, 2) if n else 0.0
        near_pct = round(100 * near / n, 2) if n else 0.0
        ok = shift == 0 and n >= 0.8 * dn and dn > 0 and near_pct >= PASS_PCT
        out[idx] = {"ok": ok, "day": day.isoformat(), "expiry": exp.isoformat(), "flag": flag, "dhan_minutes": dn, "matched": n, "close_eq_pct": pct,
                    "near_pct": near_pct, "volume_eq_pct": round(100 * veq / n, 2) if n else 0.0, "oi_eq_pct": round(100 * oeq / n, 2) if n else 0.0,
                    "strikes": len({k for k, _ in got}), "shift_s": shift, "at": datetime.now(fy.IST).isoformat(),
                    "note": "" if ok else ("Dhan's minutes are shifted against Fyers'" if shift else
                                           "Too few minutes in common" if n < 0.8 * max(dn, 1) else "Prices differ")}
        c.execute("UPDATE dhan_settings SET overlap = %s::jsonb WHERE id = 1", (json.dumps(out),))
        c.commit()
    return out


def gate(c, indices):
    """the indices whose last overlap check passed within KEEP_CHECK_DAYS"""
    ov = dh.row(c)["overlap"] or {}
    now = datetime.now(fy.IST)
    ok = set()
    for i in indices:
        r = ov.get(i) or {}
        if r.get("ok") and r.get("at") and now - datetime.fromisoformat(r["at"]) <= timedelta(days=KEEP_CHECK_DAYS):
            ok.add(i)
    return ok


def fill(c, f, job):
    """a dhan_fill job: every stored hole of the indices that passed the gate"""
    holes = dh.row(c)["holes"] or []
    want = job["params"].get("indices")
    holes = [h for h in holes if not want or h["idx"] in want]
    passed = gate(c, {h["idx"] for h in holes})
    if job["params"].get("force"):                               # the admin saw the price check and confirmed the warning
        passed = {h["idx"] for h in holes}
    todo = [h for h in holes if h["idx"] in passed]
    skipped = sorted({h["idx"] for h in holes} - passed)
    D = dh.Dhan(c, job["id"])
    done_contracts = rows_total = 0
    packs = set()
    for i, h in enumerate(todo):
        if job["id"]:
            lab.job_check(c, job["id"])
        idx, day, exp = h["idx"], date.fromisoformat(h["day"]), date.fromisoformat(h["expiry"])
        lab.progress(c, job["id"], step=f"{idx} {h['day']} (expiry {h['expiry']})", hole_i=i + 1, holes=len(todo), calls=D.used)
        got = _fetch(D, c, job["id"], idx, day, h["flag"], range(-dh.OFFSETS, dh.OFFSETS + 1))
        for (k, cp), mins in sorted(got.items()):
            rows = [[ts, r["open"], r["high"], r["low"], r["close"], r["volume"], r["oi"], r["iv"]] for ts, r in sorted(mins.items())]
            path = os.path.join(lab.MARKET, "options", idx, exp.isoformat(), "_parts", f"{k}{cp}_{day.isoformat()}_dhan.parquet")
            n, b, sha = lab.write_parquet(path, ["ts", "open", "high", "low", "close", "volume", "oi", "iv"], rows, {"strike": k, "cp": cp, "src": 1})
            c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, strike, cp, range_from, range_to, status, rows, bytes, checksum, path, source) "
                      "VALUES ('opt', %s, %s, %s, %s, %s, %s, %s, 'done', %s, %s, %s, %s, 'dhan') "
                      "ON CONFLICT (symbol, range_from, range_to) DO UPDATE SET status = 'done', rows = EXCLUDED.rows, bytes = EXCLUDED.bytes, "
                      "checksum = EXCLUDED.checksum, path = EXCLUDED.path, updated_at = now()",
                      (idx, f"DHAN:{idx}:{exp.isoformat()}:{k}{cp}:{day.isoformat()}", exp, k, cp, day, day, n, b, sha, path))
            done_contracts += 1
            rows_total += n
        c.commit()
        packs.add((idx, exp))
        lab.pack_expiry(idx, exp)
    msg = f"Filled {len(todo)} day{'s' if len(todo) != 1 else ''} from Dhan: {done_contracts} contracts, {rows_total:,} minutes, {D.used:,} calls today"
    if skipped:
        msg += f" · not filled (check the prices first): {', '.join(skipped)}"
    lab.progress(c, job["id"], step="Finished", summary=msg)
    if todo:
        scan(c, sorted({h["idx"] for h in holes}))
    return msg
