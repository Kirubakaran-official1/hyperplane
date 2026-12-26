"""Lens Live — what the feeds stream (Phase 1, 2026-12-10). Each instrument is one row: Lens's own number (its place in the bar builder),
the canonical contract (exchange + exchange token), Fyers' symbol and Dhan's (segment, security id). Dhan's security id IS the exchange token
(checked 10 Dec: NIFTY 15 Dec 25650 PE = 52794 at Dhan, Angel and NSE).

  · the indices (Fyers "-INDEX" symbols, Dhan IDX_I ids);
  · each index's near future (today's instrument map);
  · the options of NIFTY / BANKNIFTY / SENSEX: the two nearest expiries + this and next month's, ATM ± WIDTH strikes around the last close;
  · MCX: each commodity's near future (the commodity's price line in Lens), its token from Fyers' MCX list;
  · Phase 2 (map v2): every F&O stock's price (NSE_EQ; Dhan id = the NSE token from Fyers' NSE_CM list), its near future and its options of
    the near expiry ATM ± STOCK_WIDTH; the main commodities' options of the near expiry ATM ± MCX_WIDTH.
Fyers allows 5,000 symbols (Prime): the list is cut by priority (indices → index derivatives → MCX → stock futures → stock options) at CAP."""
import csv
import io
import urllib.request
from datetime import datetime

from .. import fyers as fy

WIDTH = 20
STOCK_WIDTH, MCX_WIDTH = 3, 5
MCX_OPTS = ("GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM")
CAP = 4900
OPT_UNDERLYINGS = ("NIFTY", "BANKNIFTY", "SENSEX")
INDEX_DHAN = {"NIFTY": "13", "BANKNIFTY": "25", "FINNIFTY": "27", "NIFTYNXT50": "38", "MIDCPNIFTY": "442", "SENSEX": "51", "BANKEX": "69"}
DHAN_SEG = {"NFO": "NSE_FNO", "BFO": "BSE_FNO", "MCX": "MCX_COMM", "IDX": "IDX_I"}
SEG_NUM = {"IDX_I": 0, "NSE_EQ": 1, "NSE_FNO": 2, "BSE_EQ": 4, "MCX_COMM": 5, "BSE_FNO": 8}     # Dhan's binary header


def _list(name):
    """one of Fyers' public symbol lists → {symbol: token}: asked 3 times (a network hiccup at 08:55 lost the stocks and MCX on 11 Dec 2026),
    the last good copy kept on disk and used when Fyers cannot be reached"""
    import json
    import os
    import time
    keep = os.path.join(os.environ.get("LIVE_DIR", "/data/live"), "lists", f"{name}.json")
    for k in range(3):
        try:
            req = urllib.request.Request(f"{fy.SYMBOLS}/{name}.csv", headers={"User-Agent": fy.UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                text = r.read().decode("utf-8", "replace")
            got = {p[9]: p[12] for p in csv.reader(io.StringIO(text)) if len(p) > 13}
            if got:
                try:
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    with open(keep + ".tmp", "w") as f:
                        json.dump(got, f)
                    os.replace(keep + ".tmp", keep)
                except OSError:
                    pass
                return got
        except Exception as e:                                   # noqa: BLE001
            print(f"{name} list: {e} (try {k + 1} of 3)", flush=True)
            time.sleep(5 * (k + 1))
    try:
        with open(keep) as f:
            print(f"{name} list: the last good copy is used", flush=True)
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _mcx_tokens():
    """Fyers' public MCX list → {symbol: token}"""
    return _list("MCX_COM")


def held_contracts(c):
    """the contracts the live quants hold over the night (positional) → [(script, ref)]. 2026-12-26: the list holds the strikes around the last
    close — after a big move a held contract fell out of it, and Lens had no price for its stop, its trail and its exit"""
    out = []
    for r in c.execute("SELECT strategy->>'index' AS idx, state->'carry' AS carry FROM live_deployments WHERE status IN ('running', 'paused', 'stopping') "
                       "AND jsonb_typeof(state->'carry') = 'object'").fetchall():
        for L in r["carry"].get("legs") or []:
            x = (L.get("script") or r["idx"], L.get("ref"))
            if L.get("open") and x[1] and x not in out:
                out.append(x)
    return out


def build(c, day=None):
    """→ list of instruments [{i, key, label, under, kind, expiry, strike, cp, fyers, dhan_seg, dhan_id}]"""
    day = day or datetime.now(fy.IST).date()
    mday = c.execute("SELECT max(day) AS d FROM live_instruments WHERE day <= %s", (day,)).fetchone()["d"]
    out = []

    have = set()

    def add(key, label, under, kind, fyers, seg, sid, expiry=None, strike=None, cp=None):
        if key in have:
            return
        have.add(key)
        out.append({"i": len(out), "key": key, "label": label, "under": under, "kind": kind, "expiry": expiry.isoformat() if expiry else None,
                    "strike": strike, "cp": cp, "fyers": fyers, "dhan_seg": seg, "dhan_id": sid})

    for k, sid in INDEX_DHAN.items():
        meta = fy.INDICES.get(k)
        if meta:
            add(f"IDX:{k}", k, k, "INDEX", meta["spot"], "IDX_I", sid)
    if mday:
        # each index's two nearest futures (this month's and next month's: a quant may trade either, and a held position rolls into the next)
        for r in c.execute("SELECT * FROM (SELECT *, row_number() OVER (PARTITION BY underlying ORDER BY expiry) AS k FROM live_instruments WHERE day = %s "
                           "AND kind = 'FUT' AND expiry >= %s AND underlying = ANY(%s) AND exch IN ('NFO', 'BFO')) x WHERE k <= 2 ORDER BY underlying, expiry",
                           (mday, day, list(INDEX_DHAN))).fetchall():
            add(f"{r['exch']}:{r['token']}", f"{r['underlying']} FUT {r['expiry']:%d %b}", r["underlying"], "FUT", r["fyers"], DHAN_SEG[r["exch"]], r["token"], r["expiry"])
        for u in OPT_UNDERLYINGS:
            last = c.execute("SELECT close FROM fyers_spot_daily WHERE idx = %s ORDER BY d DESC LIMIT 1", (u,)).fetchone()
            exps = [r["expiry"] for r in c.execute("SELECT DISTINCT expiry FROM live_instruments WHERE day = %s AND underlying = %s AND kind = 'OPT' "
                                                    "AND expiry >= %s ORDER BY expiry LIMIT 2", (mday, u, day)).fetchall()]
            # + the current and next month's contracts (= a futures expiry), so every expiry a quant can ask for is live
            mon = [r["expiry"] for r in c.execute("SELECT DISTINCT o.expiry FROM live_instruments o JOIN live_instruments f ON f.day = o.day "
                                                   "AND f.underlying = o.underlying AND f.kind = 'FUT' AND f.expiry = o.expiry WHERE o.day = %s "
                                                   "AND o.underlying = %s AND o.kind = 'OPT' AND o.expiry >= %s ORDER BY o.expiry LIMIT 2",
                                                   (mday, u, day)).fetchall()]
            exps = sorted(set(exps) | set(mon))
            if not last or not exps:
                continue
            for e in exps:
                rows = c.execute("SELECT * FROM live_instruments WHERE day = %s AND underlying = %s AND kind = 'OPT' AND expiry = %s AND ok ORDER BY strike",
                                 (mday, u, e)).fetchall()
                strikes = sorted({r["strike"] for r in rows})
                if not strikes:
                    continue
                atm = min(strikes, key=lambda s: abs(s - float(last["close"])))
                j = strikes.index(atm)
                keep = set(strikes[max(0, j - WIDTH): j + WIDTH + 1])
                for r in rows:
                    if r["strike"] in keep:
                        add(f"{r['exch']}:{r['token']}", f"{u} {r['expiry']:%d %b} {r['strike']:g} {r['cp']}", u, "OPT", r["fyers"],
                            DHAN_SEG[r["exch"]], r["token"], r["expiry"], r["strike"], r["cp"])
    def near_opts(under, width, exch=None):
        last = c.execute("SELECT close FROM fyers_spot_daily WHERE idx = %s ORDER BY d DESC LIMIT 1", (under,)).fetchone()
        e = c.execute("SELECT min(expiry) AS e FROM live_instruments WHERE day = %s AND underlying = %s AND kind = 'OPT' AND expiry >= %s AND ok"
                      + (" AND exch = %s" if exch else ""), (mday, under, day) + ((exch,) if exch else ())).fetchone()["e"]
        if not last or not e:
            return
        rows = c.execute("SELECT * FROM live_instruments WHERE day = %s AND underlying = %s AND kind = 'OPT' AND expiry = %s AND ok"
                         + (" AND exch = %s" if exch else "") + " ORDER BY strike", (mday, under, e) + ((exch,) if exch else ())).fetchall()
        strikes = sorted({r["strike"] for r in rows})
        if not strikes:
            return
        j = strikes.index(min(strikes, key=lambda s: abs(s - float(last["close"]))))
        keep = set(strikes[max(0, j - width): j + width + 1])
        for r in rows:
            if r["strike"] in keep:
                add(f"{r['exch']}:{r['token']}", f"{under} {r['expiry']:%d %b} {r['strike']:g} {r['cp']}", under, "SOPT" if r["exch"] != "MCX" else "MOPT",
                    r["fyers"], DHAN_SEG[r["exch"]], r["token"], r["expiry"], r["strike"], r["cp"])

    try:
        toks = _mcx_tokens()
    except Exception:                                            # noqa: BLE001 — MCX is optional for the feed to start
        toks = {}
    for k, meta in fy.INDICES.items():
        if meta.get("grp") == "commodity" and meta.get("spot") in toks:
            add(f"MCX:{toks[meta['spot']]}", f"{k} FUT", k, "MCX", meta["spot"], "MCX_COMM", toks[meta["spot"]])
    if mday:
        for k in MCX_OPTS:
            if k in fy.INDICES:
                near_opts(k, MCX_WIDTH, "MCX")
        for under, ref in held_contracts(c):                     # (before the stocks: never cut by the limit)
            opt = ref[0] == "opt"
            r = c.execute("SELECT * FROM live_instruments WHERE day = %s AND underlying = %s AND kind = %s AND expiry = %s"
                          + (" AND strike = %s AND cp = %s" if opt else "") + " LIMIT 1",
                          (mday, under, "OPT" if opt else "FUT", str(ref[1] if opt else ref[2])[:10]) + ((float(ref[2]), ref[3]) if opt else ())).fetchone()
            if r and r["fyers"]:
                mcx, idx = r["exch"] == "MCX", under in INDEX_DHAN
                add(f"{r['exch']}:{r['token']}", f"{under} {r['expiry']:%d %b} {r['strike']:g} {r['cp']}" if opt else f"{under} FUT {r['expiry']:%d %b}",
                    under, ("MOPT" if mcx else "OPT" if idx else "SOPT") if opt else ("MCX" if mcx else "FUT" if idx else "SFUT"), r["fyers"],
                    DHAN_SEG[r["exch"]], r["token"], r["expiry"], r["strike"] if opt else None, r["cp"] if opt else None)
        try:
            eq = _eq_tokens()
        except Exception:                                        # noqa: BLE001
            eq = {}
        stocks = sorted(k for k, m in fy.INDICES.items() if m.get("grp") == "fno")
        for k in stocks:                                         # the stock's price
            sym = fy.INDICES[k].get("spot")
            if sym in eq:
                add(f"NSE:{eq[sym]}", k, k, "STOCK", sym, "NSE_EQ", eq[sym])
        for r in c.execute("SELECT DISTINCT ON (underlying) * FROM live_instruments WHERE day = %s AND exch = 'NFO' AND kind = 'FUT' AND ok AND "
                           "underlying = ANY(%s) AND expiry >= %s ORDER BY underlying, expiry", (mday, stocks, day)).fetchall():
            add(f"NFO:{r['token']}", f"{r['underlying']} FUT {r['expiry']:%d %b}", r["underlying"], "SFUT", r["fyers"], "NSE_FNO", r["token"], r["expiry"])
        for k in stocks:
            if len(out) >= CAP:
                break
            near_opts(k, STOCK_WIDTH, "NFO")
    return out[:CAP]


def _eq_tokens():
    """Fyers' public NSE cash list → {symbol: token} (a stock's Dhan NSE_EQ id is the same NSE token)"""
    return _list("NSE_CM")
