"""The instrument map (owner 2026-12-09: "the security id of Fyers might be different from Flattrade and Shoonya — plan this before").

Every provider carries the exchange's own instrument number (the NSE / BSE token): Fyers in column 13 of its public symbol list, Shoonya and
Flattrade (both Noren OMS) as `Token` in their scrip masters. The map joins on it and keeps a contract only when every provider agrees on its
expiry, strike, CE / PE and lot — any disagreement or a missing provider marks it `ok = false` and it is never traded (the note says why).
Lens's own strike pick decides the contract; this map only translates it into each provider's name. Checked 2026-12-09: 9,694 NFO and 4,260
BFO index options in all three, 0 disagreements. Built each trading morning by the worker (`due`), kept 7 days.
"""
import csv
import io
import os
import urllib.request
import zipfile
from datetime import datetime

from .. import fyers as fy

UNDERLYINGS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX")          # (v1's list — kept for callers)
# v2 (2026-12-10, Lens Live Phase 2): every index, F&O stock and MCX contract; Dhan joins too (its security id = the exchange token) and gives
# each contract's freeze quantity. MCX lots: Fyers and Dhan count 1 a lot, Shoonya / Flattrade the contract's units (SILVER 30) — so on MCX
# the Noren lot is kept apart (`noren_lot`, the order size later) and not compared.
SEGMENTS = {"NFO": ("NSE", "NSE_FO.csv"), "BFO": ("BSE", "BSE_FO.csv"), "MCX": ("MCX", "MCX_COM.csv")}   # Noren exchange → (Fyers exchange, file)
SHOONYA = os.environ.get("SHOONYA_MASTER_BASE", "https://api.shoonya.com")
FLATTRADE = os.environ.get("FLATTRADE_MASTER_BASE", "https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster")
FLAT_FILES = {"NFO": ("Nfo_Index_Derivatives.csv", "Nfo_Equity_Derivatives.csv"), "BFO": ("Bfo_Index_Derivatives.csv", "Bfo_Equity_Derivatives.csv"),
              "MCX": ("Commodity.csv",)}
DHAN_MASTER = os.environ.get("DHAN_MASTER_URL", "https://images.dhan.co/api-data/api-scrip-master-detailed.csv")
DHAN_SEG = {"NFO": ("NSE", "D"), "BFO": ("BSE", "D"), "MCX": ("MCX", "M")}
INSTR = ("OPTIDX", "FUTIDX", "OPTSTK", "FUTSTK", "FUTCOM", "OPTFUT")
LOCAL = os.environ.get("LIVE_MASTER_DIR")                          # tests: read the files from a folder instead of the internet
BUILD_AT = (8, 30)                                                 # IST, trading days
KEEP_DAYS = 3                                     # (2026-12-12: 7 → 3 — today's map is read; 2 earlier days as a margin)

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_instruments (
  day date NOT NULL, exch text NOT NULL, token text NOT NULL,
  underlying text NOT NULL, kind text NOT NULL, expiry date NOT NULL, strike double precision NOT NULL DEFAULT 0, cp text NOT NULL DEFAULT '',
  lot integer NOT NULL, tick double precision,
  fyers text, shoonya text, flattrade text, dhan text,
  ok boolean NOT NULL, note text,
  PRIMARY KEY (day, exch, token));
CREATE INDEX IF NOT EXISTS live_instruments_k ON live_instruments (day, underlying, expiry, cp, strike);
CREATE INDEX IF NOT EXISTS live_instruments_fy ON live_instruments (day, fyers);
CREATE TABLE IF NOT EXISTS live_instrument_runs (day date PRIMARY KEY, built_at timestamptz NOT NULL DEFAULT now(), counts jsonb NOT NULL);
ALTER TABLE live_instruments ADD COLUMN IF NOT EXISTS freeze_qty integer;
ALTER TABLE live_instruments ADD COLUMN IF NOT EXISTS noren_lot integer;
"""


def _get(url, name):
    if LOCAL:
        return open(os.path.join(LOCAL, name), "rb").read()
    req = urllib.request.Request(url, headers={"User-Agent": fy.UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def _date(s):
    return datetime.strptime(s.strip(), "%d-%b-%Y").date()


def fyers_rows(exch):
    """Fyers' public list → {token: row} for every future and option of that exchange (Fyers is the base: its underlying column is exact)"""
    fx, fname = SEGMENTS[exch]
    out = {}
    for p in csv.reader(io.StringIO(_get(f"{fy.SYMBOLS}/{fname}", fname).decode("utf-8", "replace"))):
        if len(p) < 16 or not p[8].strip().lstrip("-").isdigit():
            continue
        sym = p[9]
        kind = "FUT" if sym.endswith("FUT") else "OPT" if sym[-2:] in ("CE", "PE") else None
        if not kind:
            continue
        try:
            strike = float(p[15]) if kind == "OPT" else 0.0
            lot = int(float(p[3]))
        except ValueError:
            continue
        out[p[12]] = {"exch": exch, "token": p[12], "underlying": p[13], "kind": kind, "expiry": datetime.fromtimestamp(int(p[8]), fy.IST).date(),
                      "strike": strike, "cp": sym[-2:] if kind == "OPT" else "", "lot": lot, "tick": float(p[4]) if p[4] else None, "fyers": sym}
    return out


def noren_rows(exch, broker):
    """Shoonya's / Flattrade's scrip master → {token: (tsym, expiry, strike, cp, lot, tick)}"""
    if broker == "shoonya":
        z = zipfile.ZipFile(io.BytesIO(_get(f"{SHOONYA}/{exch}_symbols.txt.zip", f"{exch}_symbols.txt.zip")))
        sources = [csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8", "replace")))]
        f = dict(tok="Token", tsym="TradingSymbol", exp="Expiry", inst="Instrument", strike="StrikePrice", cp="OptionType", lot="LotSize", tick="TickSize")
    else:
        sources = [csv.DictReader(io.StringIO(_get(f"{FLATTRADE}/{n}", n).decode("utf-8", "replace"))) for n in FLAT_FILES[exch]]
        f = dict(tok="Token", tsym="Tradingsymbol", exp="Expiry", inst="Instrument", strike="Strike", cp="Optiontype", lot="Lotsize", tick=None)
    out = {}
    for rows in sources:
        for r in rows:
            if r.get(f["inst"]) not in INSTR or not (r.get(f["exp"]) or "").strip():
                continue
            opt = r[f["inst"]].startswith("OPT")
            try:
                out[r[f["tok"]].strip()] = (r[f["tsym"]].strip(), _date(r[f["exp"]]), float(r[f["strike"]] or 0) if opt else 0.0,
                                            r[f["cp"]].strip() if opt else "", int(float(r[f["lot"]] or 0)),
                                            float(r[f["tick"]]) if f["tick"] and r.get(f["tick"]) else None)
            except ValueError:
                continue
    return out


_DHAN = {}


def dhan_rows(exch):
    """Dhan's detailed master → {security id: (display name, expiry, strike, cp, lot, tick, freeze)} — the file is downloaded once per build
    and streamed row by row (as a list of dicts it took over 1 GB)"""
    if "raw" not in _DHAN:
        _DHAN["raw"] = _get(DHAN_MASTER, "api-scrip-master-detailed.csv")
    ex, seg = DHAN_SEG[exch]
    rd = csv.reader(io.StringIO(_DHAN["raw"].decode("utf-8", "replace")))
    head = next(rd)
    ix = {k: head.index(k) for k in ("EXCH_ID", "SEGMENT", "SECURITY_ID", "INSTRUMENT", "DISPLAY_NAME", "SM_EXPIRY_DATE", "STRIKE_PRICE", "OPTION_TYPE",
                                       "LOT_SIZE", "SM_FREEZE_QTY")}
    out = {}
    for r in rd:
        if len(r) <= ix["SM_FREEZE_QTY"] or r[ix["EXCH_ID"]] != ex or r[ix["SEGMENT"]] != seg or r[ix["INSTRUMENT"]] not in INSTR:
            continue
        try:
            opt = r[ix["INSTRUMENT"]].startswith("OPT")
            out[r[ix["SECURITY_ID"]].strip()] = (r[ix["DISPLAY_NAME"]].strip(), datetime.strptime(r[ix["SM_EXPIRY_DATE"]][:10], "%Y-%m-%d").date(),
                                                float(r[ix["STRIKE_PRICE"]] or 0) if opt else 0.0, r[ix["OPTION_TYPE"]].strip() if opt else "",
                                                int(float(r[ix["LOT_SIZE"]] or 0)), None, int(float(r[ix["SM_FREEZE_QTY"]] or 0)) or None)
        except ValueError:
            continue
    return out


def join(base, providers, exch=None):
    """base (Fyers) + {provider: rows} → rows with each provider's name, ok and the reason when not. On MCX the Noren lot is the contract's
    units (kept as noren_lot), not compared."""
    out = []
    for tok, b in base.items():
        r, why = dict(b), []
        for name, rows in providers.items():
            n = rows.get(tok)
            if not n:
                why.append(f"not at {name}")
                r[name] = None
                continue
            tsym, exp, strike, cp, lot, tick = n[:6]
            r[name] = tok if name == "dhan" else tsym
            if name == "dhan" and len(n) > 6:
                r["freeze"] = n[6]
            if exp != b["expiry"]:
                why.append(f"{name} expiry {exp}")
            if abs(strike - b["strike"]) > 1e-6:
                why.append(f"{name} strike {strike:g}")
            if cp != b["cp"]:
                why.append(f"{name} {cp or 'no CE/PE'}")
            if exch == "MCX" and name in ("shoonya", "flattrade"):
                r["noren_lot"] = r.get("noren_lot") or lot
            elif lot != b["lot"]:
                why.append(f"{name} lot {lot}")
            if tick and not r.get("tick"):
                r["tick"] = tick
        r["ok"], r["note"] = not why, "; ".join(why) or None
        out.append(r)
    return out


def build(c, day=None):
    """download every provider's list, join, store today's map → counts"""
    day = day or datetime.now(fy.IST).date()
    rows, counts = [], {}
    _DHAN.clear()
    for exch in SEGMENTS:
        base = fyers_rows(exch)
        got = join(base, {"shoonya": noren_rows(exch, "shoonya"), "flattrade": noren_rows(exch, "flattrade"), "dhan": dhan_rows(exch)}, exch)
        rows += got
        counts[exch] = {"contracts": len(got), "ok": sum(r["ok"] for r in got), "blocked": sum(not r["ok"] for r in got)}
    _DHAN.clear()
    with c.transaction():
        c.execute("DELETE FROM live_instruments WHERE day = %s OR day < %s::date - %s", (day, day, KEEP_DAYS))
        with c.cursor().copy("COPY live_instruments (day, exch, token, underlying, kind, expiry, strike, cp, lot, tick, fyers, shoonya, flattrade, dhan, "
                             "freeze_qty, noren_lot, ok, note) FROM STDIN") as cp:
            for r in rows:
                cp.write_row((day, r["exch"], r["token"], r["underlying"], r["kind"], r["expiry"], r["strike"], r["cp"], r["lot"], r["tick"],
                              r["fyers"], r.get("shoonya"), r.get("flattrade"), r.get("dhan"), r.get("freeze"), r.get("noren_lot"), r["ok"], r["note"]))
        c.execute("INSERT INTO live_instrument_runs (day, counts) VALUES (%s, %s::jsonb) ON CONFLICT (day) DO UPDATE SET built_at = now(), counts = EXCLUDED.counts",
                  (day, __import__("json").dumps(counts)))
    # inside the worker's loop the connection is already in a transaction, so c.transaction() above is only a savepoint: commit here, or a
    # later rollback in the same loop turn throws the map away and it is built again and again (11 Dec 2026: every ~36 s from 09:20)
    c.commit()
    return counts


def due(c):
    """the worker's turn: build today's map once, from 08:30 IST on trading days (Mon–Fri)"""
    n = datetime.now(fy.IST)
    if n.weekday() >= 5 or (n.hour, n.minute) < BUILD_AT:
        return None
    if c.execute("SELECT 1 FROM live_instrument_runs WHERE day = %s", (n.date(),)).fetchone():
        return None
    return build(c, n.date())


def lookup(c, underlying, expiry, cp, strike=0.0, day=None):
    """the contract Lens picked → its row (None = not in today's map). A row with ok = false must not be traded"""
    day = day or datetime.now(fy.IST).date()
    kind = "FUT" if cp in ("", "FUT", None) else "OPT"
    return c.execute("SELECT * FROM live_instruments WHERE day = %s AND underlying = %s AND kind = %s AND expiry = %s AND cp = %s AND abs(strike - %s) < 1e-6",
                     (day, underlying, kind, expiry, "" if kind == "FUT" else cp, float(strike or 0))).fetchone()


def by_fyers(c, sym, day=None):
    day = day or datetime.now(fy.IST).date()
    return c.execute("SELECT * FROM live_instruments WHERE day = %s AND fyers = %s", (day, sym)).fetchone()


if __name__ == "__main__":                                         # python -m app.live.instruments → build today's map now
    from ..db import pool
    pool.open(wait=True)
    with pool.connection() as conn:
        conn.execute(SCHEMA)
        print(build(conn), flush=True)
