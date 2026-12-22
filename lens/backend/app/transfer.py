"""Copy Lens work from one Lens to another (owner 2026-12-23: "copy and paste the whole portfolio with the quants and the saved data … like the
quant's copy button … all the research of the local to the server"; "every quant will rerun with the server data").

A package is JSON lines, one item a line, in this order (an import reads it top to bottom, a line at a time — lens-api has 256 MB):
  {"lens_pack": 1, "made": …, "by": "local" | "server", "counts": {…}}
  {"t": "folder", "key": <old id>, "name": …}
  {"t": "quant", "key": <old id>, "name": …, "folder": <folder key | null>, "favourite": bool, "strategy": {…}}
  {"t": "portfolio", "key": <old id>, "name": …, "settings": {…}, "quants": [{"key": <quant key>, "size": n}]}
  {"t": "run", "quant": <quant key>, "kind": "optimise", "name": …, "strategy": {…}, "result": {…}, "starred": bool, "message": …,
   "created_at": …, "started_at": …, "ended_at": …, "ms": n}
Keys are the old Lens's ids, used only to link the lines; the importing Lens gives every item a new id. Copy portfolio = the portfolio + its
quants + their folders (clipboard text); Export = a gzip file of the chosen parts, optimizations included when ticked.

Import (one transaction — a broken package changes nothing; the preview runs the same import and rolls it back):
- a quant already here with the same settings (strategy) is reused, not copied again; else checked by this Lens's engine (`check`: its dates
  are fitted to this Lens's data, a quant it cannot run is left out with the reason) and saved with `rerun_pending` — its backtest runs again
  here, on this Lens's data (`tick` in main.py starts them two at a time);
- a portfolio: its quants mapped to the new ids (≥ 2 left), `analyse_pending` — analysed here once its quants' backtests are done;
- an optimization: kept as it was (origin 'local' / 'server' = where it was tested), linked to its quant; one already here (same quant, same
  start time) is skipped. Optimizations are not re-run (the server's one core would take hours); Run as a new quant from one runs here.
Never copied: live deployments, broker accounts, sessions, secrets, people.
"""
import datetime as _dt
import gzip
import hashlib
import json
import zlib

FORMAT = 1
MAX_UPLOAD = 400 << 20          # a compressed package (the owner's whole laptop research: ~60 MB)
MAX_RAW = 3 << 30               # its text once unpacked
MAX_LINE = 64 << 20             # one line (the largest optimization report seen: ~5 MB)
RUN_KINDS = ("optimise",)
MAX_QUANTS = 500                # = main.py's limit per person


class Bad(Exception):
    """a package that cannot be read — a plain message for the page"""


def canon(strategy):
    """the same settings → the same fingerprint (key order does not matter)"""
    return hashlib.sha256(json.dumps(strategy, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _iso(v):
    return v.isoformat() if isinstance(v, (_dt.datetime, _dt.date)) else v


def _line(d):
    return json.dumps(d, separators=(",", ":"), ensure_ascii=False, default=str) + "\n"


# ── export ──
def export_lines(c, uid, by, portfolio_ids=None, runs=False):
    """the package's lines (str). portfolio_ids None = every quant and portfolio of the person, else those portfolios and their quants.
    runs: also the finished optimizations of those quants (each report read on its own, as text — never all at once)"""
    if portfolio_ids is None:
        pfs = c.execute("SELECT id, name, quants, settings FROM lens_portfolios WHERE user_id = %s ORDER BY id", (uid,)).fetchall()
        qs = c.execute("SELECT id, name, folder_id, favourite, strategy FROM lens_quants WHERE user_id = %s ORDER BY id", (uid,)).fetchall()
    else:
        pfs = c.execute("SELECT id, name, quants, settings FROM lens_portfolios WHERE user_id = %s AND id = ANY(%s) ORDER BY id",
                        (uid, list(portfolio_ids))).fetchall()
        ids = sorted({int(q["id"]) for p in pfs for q in p["quants"]})
        qs = c.execute("SELECT id, name, folder_id, favourite, strategy FROM lens_quants WHERE user_id = %s AND id = ANY(%s) ORDER BY id",
                       (uid, ids)).fetchall()
    have = {q["id"] for q in qs}
    fids = sorted({q["folder_id"] for q in qs if q["folder_id"]})
    fs = c.execute("SELECT id, name FROM lens_folders WHERE user_id = %s AND id = ANY(%s) ORDER BY id", (uid, fids)).fetchall() if fids else []
    rids = [r["id"] for r in c.execute("SELECT id FROM bt_runs WHERE user_id = %s AND kind = ANY(%s) AND status = 'done' AND quant_id = ANY(%s) "
                                       "AND result IS NOT NULL ORDER BY id", (uid, list(RUN_KINDS), sorted(have))).fetchall()] if runs and have else []
    yield _line({"lens_pack": FORMAT, "made": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"), "by": by,
                 "counts": {"folders": len(fs), "quants": len(qs), "portfolios": len(pfs), "runs": len(rids)}})
    for f in fs:
        yield _line({"t": "folder", "key": f["id"], "name": f["name"]})
    for q in qs:
        yield _line({"t": "quant", "key": q["id"], "name": q["name"], "folder": q["folder_id"], "favourite": bool(q["favourite"]),
                     "strategy": q["strategy"]})
    for p in pfs:
        yield _line({"t": "portfolio", "key": p["id"], "name": p["name"], "settings": p["settings"],
                     "quants": [{"key": int(x["id"]), "size": int(x.get("size", 1))} for x in p["quants"] if int(x["id"]) in have]})
    for rid in rids:
        r = c.execute("SELECT quant_id, kind, name, strategy::text AS s, result::text AS res, starred, message, created_at, started_at, ended_at, ms "
                      "FROM bt_runs WHERE id = %s AND user_id = %s", (rid, uid)).fetchone()
        if not r:
            continue
        head = {"t": "run", "quant": r["quant_id"], "kind": r["kind"], "name": r["name"], "starred": bool(r["starred"]), "message": r["message"],
                "created_at": _iso(r["created_at"]), "started_at": _iso(r["started_at"]), "ended_at": _iso(r["ended_at"]), "ms": r["ms"]}
        yield _line(head)[:-2] + ',"strategy":' + r["s"] + ',"result":' + r["res"] + "}\n"     # the stored JSON as it is (no parse)


def gzip_chunks(lines):
    z = zlib.compressobj(6, zlib.DEFLATED, 31)          # 31 = the gzip wrapper
    buf = []
    size = 0
    for ln in lines:
        b = ln.encode()
        buf.append(b)
        size += len(b)
        if size >= 1 << 20:
            out = z.compress(b"".join(buf))
            buf, size = [], 0
            if out:
                yield out
    out = z.compress(b"".join(buf)) + z.flush()
    if out:
        yield out


# ── reading a package ──
def open_lines(path):
    """the lines of a package file (plain text or gzip), each a dict — read a line at a time, with the size limits"""
    with open(path, "rb") as f:
        gz = f.read(2) == b"\x1f\x8b"
    f = gzip.open(path, "rb") if gz else open(path, "rb")
    raw = 0
    try:
        while True:
            try:
                b = f.readline(MAX_LINE + 1)
            except (OSError, EOFError, zlib.error):
                raise Bad("The file is damaged — export it again")
            if not b:
                return
            raw += len(b)
            if len(b) > MAX_LINE or raw > MAX_RAW:
                raise Bad("The package is too large")
            if not b.strip():
                continue
            try:
                d = json.loads(b)
            except ValueError:
                raise Bad("This is not a Lens package — paste the whole text from Copy portfolio, or choose the exported file")
            if not isinstance(d, dict):
                raise Bad("This is not a Lens package")
            yield d
    finally:
        f.close()


# ── import ──
def apply(c, uid, lines, check, pm_settings, origin_default="local"):
    """bring a package's items into this person's Lens on connection c (the caller commits or rolls back). check(strategy) → (strategy, moved
    words | None) or raises ValueError(reason); pm_settings(dict) → the checked portfolio settings or raises ValueError. → the summary"""
    out = {"quants_new": 0, "quants_same": 0, "quants_moved": [], "quants_left": [], "portfolios_new": 0, "portfolios_same": 0, "portfolios_left": [],
           "runs_new": 0, "runs_same": 0, "runs_left": 0, "folders_new": 0, "made": None, "by": None, "names": []}
    it = iter(lines)
    try:
        head = next(it)
    except StopIteration:
        raise Bad("The package is empty")
    if head.get("lens_pack") != FORMAT:
        raise Bad("This is not a Lens package" if "lens_pack" not in head else "This package comes from a newer Lens — update this Lens first")
    out["made"], out["by"] = head.get("made"), head.get("by")
    origin = head.get("by") if head.get("by") in ("local", "server") else origin_default
    folders, qmap, seen_kind = {}, {}, set()
    mine = {}                                            # fingerprint → this person's quant id
    for r in c.execute("SELECT id, strategy FROM lens_quants WHERE user_id = %s", (uid,)).fetchall():
        mine.setdefault(canon(r["strategy"]), r["id"])
    count = c.execute("SELECT count(*) AS n FROM lens_quants WHERE user_id = %s", (uid,)).fetchone()["n"]
    order = {"folder": 0, "quant": 1, "portfolio": 2, "run": 3}
    last = 0
    for d in it:
        t = d.get("t")
        if t not in order:
            raise Bad("This package has an item this Lens does not know — update this Lens first")
        if order[t] < last:
            raise Bad("The package is out of order — export it again")
        last = order[t]
        if t == "folder":
            nm = str(d.get("name") or "")[:60].strip()
            if not nm:
                continue
            r = c.execute("SELECT id FROM lens_folders WHERE user_id = %s AND name = %s", (uid, nm)).fetchone()
            if not r:
                r = c.execute("INSERT INTO lens_folders (user_id, name) VALUES (%s, %s) RETURNING id", (uid, nm)).fetchone()
                out["folders_new"] += 1
            folders[d.get("key")] = r["id"]
        elif t == "quant":
            st, name = d.get("strategy"), str(d.get("name") or "Imported quant")[:80].strip() or "Imported quant"
            if not isinstance(st, dict):
                raise Bad("A quant in the package has no settings")
            fp = canon(st)
            if fp in mine:
                qmap[d.get("key")] = mine[fp]
                out["quants_same"] += 1
                continue
            try:
                st2, moved = check(st)
            except ValueError as e:
                out["quants_left"].append({"name": name, "why": str(e)})
                continue
            fp2 = canon(st2)
            if fp2 in mine:
                qmap[d.get("key")] = mine[fp2]
                out["quants_same"] += 1
                continue
            if count >= MAX_QUANTS:
                out["quants_left"].append({"name": name, "why": f"{MAX_QUANTS} quants at most — delete some here first"})
                continue
            q = c.execute("INSERT INTO lens_quants (user_id, folder_id, name, strategy, favourite, rerun_pending) VALUES (%s, %s, %s, %s, %s, true) "
                          "RETURNING id", (uid, folders.get(d.get("folder")), name, json.dumps(st2), bool(d.get("favourite")))).fetchone()
            count += 1
            mine[fp] = mine[fp2] = q["id"]
            qmap[d.get("key")] = q["id"]
            seen_kind.add(q["id"])
            out["quants_new"] += 1
            if len(out["names"]) < 8:
                out["names"].append(name)
            if moved:
                out["quants_moved"].append({"name": name, "why": moved})
        elif t == "portfolio":
            name = str(d.get("name") or "Imported portfolio")[:80].strip() or "Imported portfolio"
            ids, size = [], {}
            for x in d.get("quants") or []:
                qid = qmap.get(x.get("key")) if isinstance(x, dict) else None
                if qid and qid not in size:
                    ids.append(qid)
                    size[qid] = max(0, min(1_000_000, int(x.get("size", 1) or 0)))
            if len(ids) < 2:
                out["portfolios_left"].append({"name": name, "why": "fewer than two of its quants could come across"})
                continue
            s = dict(d.get("settings") or {})
            old = {str(x.get("key")): qmap.get(x.get("key")) for x in d.get("quants") or [] if isinstance(x, dict)}
            s["slippage_q"] = {str(old[k]): v for k, v in (s.get("slippage_q") or {}).items() if old.get(str(k)) in size}
            if isinstance(s.get("per_lot"), dict):                     # your money for 1 lot, per quant (money_mode "mine")
                s["per_lot"] = {str(old[k]): v for k, v in s["per_lot"].items() if old.get(str(k)) in size}
            try:
                s = pm_settings(s)
            except ValueError as e:
                out["portfolios_left"].append({"name": name, "why": str(e)})
                continue
            qs = [{"id": i, "size": size[i]} for i in ids]
            same = c.execute("SELECT id FROM lens_portfolios WHERE user_id = %s AND name = %s AND quants = %s::jsonb", (uid, name, json.dumps(qs))).fetchone()
            if same:
                out["portfolios_same"] += 1
                continue
            if c.execute("SELECT count(*) AS n FROM lens_portfolios WHERE user_id = %s", (uid,)).fetchone()["n"] >= 100:
                out["portfolios_left"].append({"name": name, "why": "100 portfolios at most — delete one here first"})
                continue
            c.execute("INSERT INTO lens_portfolios (user_id, name, quants, settings, analyse_pending) VALUES (%s, %s, %s, %s, true)",
                      (uid, name, json.dumps(qs), json.dumps(s)))
            out["portfolios_new"] += 1
        else:                                            # run
            qid = qmap.get(d.get("quant"))
            if not qid or d.get("kind") not in RUN_KINDS or not isinstance(d.get("strategy"), dict):
                out["runs_left"] += 1
                continue
            if qid not in seen_kind and c.execute("SELECT 1 FROM bt_runs WHERE user_id = %s AND quant_id = %s AND kind = %s AND created_at = %s",
                                                  (uid, qid, d["kind"], d.get("created_at"))).fetchone():
                out["runs_same"] += 1
                continue
            res = d.get("result")
            c.execute("INSERT INTO bt_runs (kind, name, strategy, status, message, progress, result, user_id, quant_id, starred, created_at, started_at, "
                      "ended_at, ms, origin) VALUES (%s, %s, %s, 'done', %s, 1, %s, %s, %s, %s, coalesce(%s::timestamptz, now()), %s, %s, %s, %s)",
                      (d["kind"], str(d.get("name") or "")[:200], json.dumps(d["strategy"]), str(d.get("message") or "")[:2000],
                       json.dumps(res) if res is not None else None, uid, qid, bool(d.get("starred")), d.get("created_at"), d.get("started_at"),
                       d.get("ended_at"), d.get("ms") if isinstance(d.get("ms"), int) else None, origin))
            out["runs_new"] += 1
    return out
