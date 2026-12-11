"""Missing futures days from Fyers' own continuous futures (owner 2026-12-10: "most of my quants use the futures for the entry … check the
continuous futures"). Fyers' history call with cont_flag = 1 on today's futures contract returns past days stitched from the old contracts —
the near-month contract until its expiry (checked 10 Dec on Sep / Oct 2023: 99 – 100 % of closes equal to the stored contracts).

  scan  per script (indices + F&O stocks, not MCX): a full trading day (NIFTY ≥ 300 minutes) inside a futures contract's window Fyers WAS asked
        for (manifest fut rows done / no_data), the contract being that day's nearest expiry, whose file has no minute of the day. A stock
        outside F&O has no contracts then, so nothing is asked and nothing counts as a gap. → fyers_settings.fut_holes
  fill  per script, the holes grouped into ≤ 80-day stretches: one continuous request around each stretch (± 7 days, so stored neighbour days
        come with it). The check: on the neighbour days the near contract has stored, ≥ 98 % of the closes must be within 0.05 % of the continuous ones —
        otherwise that stretch is skipped (unless the admin confirmed filling without it). On a contract's expiry day the continuous open
        must be nearer the expiring contract's last close than the next contract's (no early roll). The day's minutes are merged into the
        contract's file with src = 2; a minute the file already has is kept (lab.merge_into orders by src).
"""
import json
import os
from datetime import date, datetime, timedelta

from . import dhanfill
from . import fyers as fy
from . import lab

PASS_PCT = 98.0
NEAR = 0.0005            # 0.05 %: Fyers' two services record a few minutes slightly differently (≤ 5.5 pts on a 20,000 NIFTY future, 10 Dec);
                         # the next month's contract is ~0.5 % away, so the contract is still told apart
MIN_COMPARE = 300
STRETCH = 80
PAD = 7

SCHEMA = """
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS fut_holes jsonb;
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS fut_holes_at timestamptz;
ALTER TABLE fyers_settings ADD COLUMN IF NOT EXISTS fut_result jsonb;
"""


def _scripts(c):
    out = []
    for k, v in fy.INDICES.items():
        if v.get("grp") in ("commodity", "spot"):
            continue
        if os.path.isdir(os.path.join(lab.MARKET, "futures", k)):
            out.append(k)
    return sorted(out)


def _fut_expiries(c, idx):
    return sorted(r["expiry"] for r in c.execute("SELECT expiry FROM fyers_expiries WHERE idx = %s AND kind = 'fut'", (idx,)).fetchall())


def _file(idx, e):
    return os.path.join(lab.MARKET, "futures", idx, f"{e.isoformat()}.parquet")


def _days_by_file(idx):
    """{expiry: set(days)} for every stored futures file of a script (one query)"""
    d = os.path.join(lab.MARKET, "futures", idx)
    files = [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".parquet") and len(f) == 18]
    if not files:
        return {}
    con = lab.duck()
    try:
        rows = con.execute(f"SELECT DISTINCT filename, CAST((ts + 19800) // 86400 AS INTEGER) FROM read_parquet({json.dumps(files)}, filename = true)").fetchall()
    finally:
        con.close()
    out = {}
    for fn, n in rows:
        try:
            e = date.fromisoformat(os.path.basename(fn)[:10])
        except ValueError:
            continue
        out.setdefault(e, set()).add(date(1970, 1, 1) + timedelta(days=n))
    return out


def scan(c, scripts=None):
    today = datetime.now(fy.IST).date()
    full = dhanfill._full_days("NIFTY")
    holes = []
    for idx in scripts or _scripts(c):
        exps = _fut_expiries(c, idx)
        if not exps:
            continue
        asked = c.execute("SELECT expiry, min(range_from) AS a, max(range_to) AS b FROM fyers_manifest WHERE kind = 'fut' AND idx = %s "
                          "AND status IN ('done', 'no_data') AND COALESCE(source, 'fyers') = 'fyers' GROUP BY expiry", (idx,)).fetchall()
        if not asked:
            continue
        have = _days_by_file(idx)
        for r in asked:
            e = r["expiry"]
            for d in sorted(x for x in full if r["a"] <= x <= min(e, r["b"], today - timedelta(days=1))):
                if dhanfill._first_after(exps, d) != e or d in have.get(e, set()):
                    continue
                holes.append({"idx": idx, "day": d.isoformat(), "expiry": e.isoformat()})
    holes.sort(key=lambda h: (h["idx"], h["day"]))
    c.execute("UPDATE fyers_settings SET fut_holes = %s::jsonb, fut_holes_at = now() WHERE id = 1", (json.dumps(holes),))
    c.commit()
    return holes


def _live_symbol(idx):
    """today's nearest futures contract (Fyers' public list) — the continuous series is asked through it"""
    live = lab.live_contracts(idx)
    for e in sorted(live):
        if live[e]["futures"]:
            return live[e]["futures"][0]
    return None


def _stretches(days):
    out, cur = [], []
    for d in days:
        if cur and ((d - cur[0]).days > STRETCH or (d - cur[-1]).days > 10):
            out.append(cur)
            cur = []
        cur.append(d)
    if cur:
        out.append(cur)
    return out


def _stored(idx, e):
    f = _file(idx, e)
    if not os.path.exists(f):
        return {}
    con = lab.duck()
    try:
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{f}')").fetchall()}
        where = " WHERE COALESCE(src, 0) = 0" if "src" in cols else ""
        rows = con.execute(f"SELECT ts, open, close FROM read_parquet('{f}'){where}").fetchall()
    finally:
        con.close()
    return {int(t): (o, cl) for t, o, cl in rows}


def fill(c, f, job):
    holes = [h for h in (fy.settings(c).get("fut_holes") or []) if not job["params"].get("indices") or h["idx"] in job["params"]["indices"]]
    force = bool(job["params"].get("force"))
    by = {}
    for h in holes:
        by.setdefault(h["idx"], []).append(h)
    result, filled_days, minutes = {}, 0, 0
    full = sorted(dhanfill._full_days("NIFTY"))
    for si, (idx, hs) in enumerate(sorted(by.items())):
        lab.job_check(c, job["id"])
        lab.progress(c, job["id"], step=f"{idx}", script_i=si + 1, scripts=len(by))
        sym = _live_symbol(idx)
        if not sym:
            result[idx] = {"filled": 0, "skipped": len(hs), "why": "no live futures contract to ask the continuous series through"}
            continue
        exp_of = {date.fromisoformat(h["day"]): date.fromisoformat(h["expiry"]) for h in hs}
        exps = _fut_expiries(c, idx)
        r = {"filled": 0, "skipped": 0, "checked": [], "why": ""}
        for st in _stretches(sorted(exp_of)):
            frm, to = st[0] - timedelta(days=PAD), st[-1] + timedelta(days=PAD)
            cols, rows = lab.candles(f, "fut", sym, frm, to, False)
            cont = {int(lab._ts(x[0])): x for x in rows}
            # the check: the near contract's stored neighbour days against the continuous series
            n = eq = 0
            for e in sorted(set(exp_of[d] for d in st)):
                S = _stored(idx, e)
                for ts, x in cont.items():
                    d = dhanfill._day(ts)
                    if d in exp_of or dhanfill._first_after(exps, d) != e or ts not in S:
                        continue
                    n += 1
                    eq += abs(float(x[4]) - float(S[ts][1])) <= max(0.051, NEAR * abs(float(S[ts][1])))
            pct = round(100 * eq / n, 2) if n else 0.0
            ok = n >= MIN_COMPARE and pct >= PASS_PCT
            r["checked"].append({"from": st[0].isoformat(), "to": st[-1].isoformat(), "compared": n, "equal_pct": pct, "ok": ok})
            if not ok and not force:
                r["skipped"] += len(st)
                r["why"] = "the continuous series differs from the stored contract on the days around" if n >= MIN_COMPARE else "no stored day around to compare with"
                continue
            for d in st:
                e = exp_of[d]
                day_rows = [x for ts, x in sorted(cont.items()) if dhanfill._day(ts) == d and dhanfill._in_session(ts)]
                if len(day_rows) < dhanfill.FULL_DAY // 2:
                    r["skipped"] += 1
                    continue
                if d == e:                                        # the expiry day: no early roll to the next contract
                    nxt = dhanfill._first_after([x for x in exps if x > e], e)
                    prev = max((x for x in full if x < d), default=None)
                    if nxt and prev:
                        Se, Sn = _stored(idx, e), _stored(idx, nxt)
                        le = [v[1] for t, v in sorted(Se.items()) if dhanfill._day(t) == prev]
                        ln = [v[1] for t, v in sorted(Sn.items()) if dhanfill._day(t) == prev]
                        o = float(day_rows[0][1])
                        if le and ln and abs(o - float(ln[-1])) < abs(o - float(le[-1])):
                            r["skipped"] += 1
                            r["why"] = "on its expiry day the continuous series had already moved to the next contract"
                            continue
                tmp = os.path.join(lab.MARKET, "futures", idx, "_fill", f"{e.isoformat()}_{d.isoformat()}.parquet")
                k, b, sha = lab.write_parquet(tmp, cols[:len(day_rows[0])], day_rows, {"src": 2})
                target = _file(idx, e)
                if os.path.exists(target):
                    lab.merge_into(target, tmp)
                else:
                    os.replace(tmp, target)
                c.execute("INSERT INTO fyers_manifest (kind, idx, symbol, expiry, range_from, range_to, status, rows, bytes, checksum, path, source) "
                          "VALUES ('fut', %s, %s, %s, %s, %s, 'done', %s, %s, %s, %s, 'fyers_cont') ON CONFLICT (symbol, range_from, range_to) "
                          "DO UPDATE SET status = 'done', rows = EXCLUDED.rows, updated_at = now()",
                          (idx, f"FYC:{idx}:{e.isoformat()}:{d.isoformat()}", e, d, d, k, b, sha, target))
                c.commit()
                r["filled"] += 1
                filled_days += 1
                minutes += k
        result[idx] = r
    summary = f"Filled {filled_days} futures day{'s' if filled_days != 1 else ''} from Fyers' continuous series ({minutes:,} minutes)"
    skipped = sum(v["skipped"] for v in result.values())
    if skipped:
        summary += f" · {skipped} not filled (see each script)"
    c.execute("UPDATE fyers_settings SET fut_result = %s::jsonb WHERE id = 1", (json.dumps({"at": datetime.now(fy.IST).isoformat(), "summary": summary, "scripts": result}),))
    c.commit()
    lab.progress(c, job["id"], step="Finished", summary=summary)
    if filled_days:
        scan(c, sorted(by))
    return summary
