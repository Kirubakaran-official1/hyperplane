"""A second script for the research (owner 2026-12-16: "bring the parent index along with the research … a button before all the research —
the optimization, the mutation, the adjustment and the deep research … I choose the additional index, the stock or any script … use it to
strengthen the quant, only a few conditions, not entirely: too many conditions from the parent would govern the original quant … for an index
explain whether it is the spot or the future; for a stock only the spot … the research starts where the second script's data starts: my quant
is tested over 5 years, SENSEX has data only from 2023 — the optimization's output is limited to SENSEX's period … accurate results, not
random ones").

What lives here: which scripts may be the second one for a quant (its own market only — NSE / BSE with NSE / BSE, a commodity with
commodities; never the quant's own script), what each offers (an index: spot or futures; a stock: spot only; a commodity: its price line,
which is its near-month future — commodities have no spot), where each one's data is complete, and the research period cut to it.
The engines (engine/genmut.py, auto.py, adjres.py, agent.py) read job["second"] = {script, source, max, …}: they may add at most `max`
conditions that read the second script, each kept only when it helps — the quant's own conditions stay its own."""
import json
import os
import time

from . import blocks as B, fyers as fy
from .session import of as session_of

WARM = 40            # trading days of the second script's data before the research starts (its indicators' history — the same 40 days a
                     # backtest always loads before its start, market.HISTORY: the search's numbers = a later backtest's)
MIN_DAYS = 120       # the research needs at least about 6 months
GAP_OK = 2           # a run of up to 2 missing days is normal (a holiday that differs, a special session); a longer one = not complete there yet
PCT_MAX, PCT_DEFAULT = 40, 20   # the share of the quant's conditions (Entry, Exit, adjustments) that may read the second script (owner: 0 – 40 %)

# the script a quant's own script follows ("the parent"), shown first in the picker; then the other indices
PARENT = {"GOLDM": "GOLD", "GOLDPETAL": "GOLD", "GOLDGUINEA": "GOLD", "GOLDTEN": "GOLD", "SILVERM": "SILVER", "SILVERMIC": "SILVER",
          "SILVER100": "SILVER", "CRUDEOILM": "CRUDEOIL", "NATGASMINI": "NATURALGAS", "ZINCMINI": "ZINC", "LEADMINI": "LEAD",
          "ALUMINI": "ALUMINIUM", "GOLD": "SILVER", "SILVER": "GOLD", "CRUDEOIL": "NATURALGAS", "NATURALGAS": "CRUDEOIL",
          "COPPER": "ZINC", "ZINC": "COPPER", "LEAD": "ZINC", "ALUMINIUM": "COPPER",
          "NIFTY": "BANKNIFTY", "BANKNIFTY": "NIFTY", "SENSEX": "NIFTY"}
INDEX_ORDER = ("NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "BANKEX")

SOURCE_WORDS = {
    "spot": "Spot — the index itself (its own price, minute by minute). It has no volume, so volume indicators are left out.",
    "fut": "Futures — the near-month future of the index (its price follows the index closely and it has volume). Its stored data can start later than the spot's.",
    "stock": "Spot — the stock's own price (the only choice for a stock).",
    "delta": "Futures — the perpetual you trade (it has volume); Spot — Delta's own index price of the coin, stock or metal (no volume).",
    "commodity": "Its price — the near-month future (commodities have no spot price; the builder reads the same line).",
}


def words(d):
    """2023-12-15 → 15 Dec 2023 (the words the pages show)"""
    try:
        y, m, dd = d.split("-")
        return f"{int(dd)} {('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')[int(m) - 1]} {y}"
    except (ValueError, IndexError, AttributeError):
        return d


class Bad(ValueError):
    """a second script that cannot be used — the message is for the person, in plain words"""


def kind_of(script):
    g = (fy.INDICES.get(script) or {}).get("grp")
    return "delta" if g == "delta" else "commodity" if g == "commodity" else "index" if g == "index" else "stock" if g in ("fno", "spot") else None


def sources_of(script):
    """the price lines a script offers as the second one (owner: a stock only its spot; an index its spot or futures)"""
    k = kind_of(script)
    return ("fut", "spot") if k == "delta" else ("spot", "fut") if k == "index" else ("spot",) if k in ("stock", "commodity") else ()


_FUT = {}


def _fut_days(script):
    """the days whose stored minutes have a near-month future (from the build's yearly day lists) — cached per build"""
    h = B._summary(script)
    key = (script, (h[0] if h else {}).get("built_at"))
    if key not in _FUT:
        out, yd = [], os.path.join(B.BLOCKS, script, "_year")
        for f in sorted(os.listdir(yd)) if os.path.isdir(yd) else []:
            if f.endswith(".json"):
                try:
                    with open(os.path.join(yd, f)) as fh:
                        out += [m["day"] for m in json.load(fh) if m.get("fut")]
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        for k in [k for k in _FUT if k[0] == script]:              # (an older build of this script let go)
            _FUT.pop(k)
        _FUT[key] = out
    return _FUT[key]


_SPAN, SPAN_TTL = {}, 120.0        # (each span read again at most every 2 minutes: the data folders sit on a slow drive link on the laptop)


def span(script, source):
    """_span, kept for SPAN_TTL seconds"""
    hit = _SPAN.get((script, source))
    if hit and time.monotonic() - hit[0] < SPAN_TTL:
        return hit[1]
    out = _span(script, source)
    _SPAN[(script, source)] = (time.monotonic(), out)
    return out


def _span(script, source):
    """(first, last, first stored day, missing days before the first, words) — where the second script's data is complete: the first day
    after the last run of more than GAP_OK missing days (SENSEX futures: stored from 11 Aug 2023, but 36 of its days missing until 14 Dec 2023 →
    complete from 15 Dec 2023). None when nothing is stored"""
    days = [str(d) for d in B.trading_days(script)]
    if not days:
        return None
    if source == "spot" or kind_of(script) == "commodity":
        return days[0], days[-1], days[0], 0, f"{script} data from {words(days[0])}"
    have = set(_fut_days(script))
    pos = [i for i, d in enumerate(days) if d in have]
    if not pos:
        return None
    i0, i1 = pos[0], pos[-1]
    start, miss, run = i0, 0, 0
    for i in range(i0, i1 + 1):
        if days[i] in have:
            if run > GAP_OK:
                start = i
            run = 0
        else:
            run += 1
    miss = sum(1 for i in range(i0, start) if days[i] not in have)
    why = f"{script} futures complete from {words(days[start])}"
    if start > i0:
        why += f" (stored from {words(days[i0])}, but {miss} days are missing before that)"
    return days[start], days[i1], days[i0], miss, why


def options(index):
    """the scripts the quant on `index` may take as its second one: its market's built scripts, the parent first, then the indices, then
    the rest by name — each with its kind, sources and where each source's data is complete"""
    mine = session_of(index)["kind"]
    built = B.summaries()
    parent = PARENT.get(index) or ("NIFTY" if kind_of(index) == "stock" else None)
    rows = []
    for k in built:
        if k == index or session_of(k)["kind"] != mine or not kind_of(k):
            continue
        srcs = []
        for src in sources_of(k):
            sp = span(k, src)
            if sp:
                srcs.append({"key": src, "from": sp[0], "to": sp[1], "stored_from": sp[2], "missing": sp[3], "why": sp[4],
                             "words": SOURCE_WORDS["stock" if kind_of(k) == "stock" else "commodity" if kind_of(k) == "commodity" else src]})
        if srcs:
            rows.append({"script": k, "name": (fy.INDICES.get(k) or {}).get("name") or k, "kind": kind_of(k), "parent": k == parent, "sources": srcs})
    io = {k: i for i, k in enumerate(INDEX_ORDER)}
    rows.sort(key=lambda r: (not r["parent"], r["kind"] != "index", io.get(r["script"], 99), r["script"]))
    return rows


def check(index, sec, d_from, d_to, warm_days=0):
    """a second script asked for {script, sources [spot / fut — one or both], pct 0 … PCT_MAX} on a quant of `index` over d_from … d_to → the
    job's "second" with the research period cut to where the data of EVERY ticked price line is complete (+ WARM days of history) — or Bad
    with the reason in words (owner 2026-12-16: "a check box to choose both futures and spot, or only one … if it only has the spot, restrict
    to that … no condition count: a slider 0 to 40 % to use the index in the entry, exit and adjustments")"""
    sc, pct = sec.get("script"), sec.get("pct", PCT_DEFAULT)
    srcs = list(dict.fromkeys(sec["sources"] if "sources" in sec else ["spot"]))
    if not sc or sc not in fy.INDICES:
        raise Bad("Choose a second script from the list")
    if sc == index:
        raise Bad(f"The second script must be another one than {index} itself")
    if session_of(sc)["kind"] != session_of(index)["kind"]:
        raise Bad(f"{index} is {'a commodity' if session_of(index)['kind'] == 'mcx' else 'an NSE / BSE script'}: its second script must be "
                  f"{'another commodity' if session_of(index)['kind'] == 'mcx' else 'an NSE / BSE index or stock'} — NSE and MCX data are never mixed "
                  f"(their days and hours differ)")
    bad = [x for x in srcs if x not in sources_of(sc)]
    if bad or not srcs:
        raise Bad(f"{sc} is a stock: only its spot price can be used" if kind_of(sc) == "stock"
                  else f"{sc} is a commodity: only its price line can be used" if kind_of(sc) == "commodity" else "Tick spot, futures or both")
    if not isinstance(pct, int) or not 0 <= pct <= PCT_MAX:
        raise Bad(f"The second script may make up 0 to {PCT_MAX} % of the quant's conditions")
    sps = {x: span(sc, x) for x in srcs}
    for x, sp in sps.items():
        if not sp:
            raise Bad(f"There is no backtest data for {sc}{' futures' if x == 'fut' else ''}")
    days = [str(d) for d in B.trading_days(sc)]
    w = max(WARM, int(warm_days or 0))
    starts = {x: days[min(len(days) - 1, days.index(sp[0]) + w)] for x, sp in sps.items()}
    lim = max(srcs, key=lambda x: starts[x])                   # (the ticked line whose data starts last decides the start)
    f, t = max(d_from, starts[lim]), min([d_to] + [sp[1] for sp in sps.values()])
    own = [str(d) for d in B.trading_days(index)]
    n = sum(1 for d in own if f <= d <= t)
    if n < MIN_DAYS:
        raise Bad(f"With {sc}{' futures' if lim == 'fut' else ''} the research would cover only {n} trading days ({words(f)} → {words(t)}): "
                  f"{sps[lim][4]}, and its indicators need {w} trading days of history first. Untick the futures (the spot usually goes back "
                  f"further), choose another script, or a longer period")
    cut = f != d_from or t != d_to
    why = ""
    if cut:
        why = (f"Research period {words(f)} → {words(t)} instead of {words(d_from)} → {words(d_to)}: {sps[lim][4]}"
               + (f", and its indicators need {w} trading days of history first" if f != d_from else ""))
    return {"script": sc, "sources": srcs, "pct": pct, "name": (fy.INDICES.get(sc) or {}).get("name") or sc, "kind": kind_of(sc),
            "span": {x: [sp[0], sp[1]] for x, sp in sps.items()}, "from": f, "to": t, "was": [d_from, d_to], "cut": cut, "why": why, "days": n}
