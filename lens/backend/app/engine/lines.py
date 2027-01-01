"""Which price line a search reads: the index (or stock) itself, its near future, or both together (owner 2026-12-31: "you always utilize only
the spot … you can also use the future and combined, whichever brings the better output … add this to all the optimizations … if the stock
or commodity only have the future use future alone … if the MFI doesn't work for the spot, restrict that first").

  available(idx, a, b)      the lines whose data covers the whole period + the indicators' history: ("spot", "fut"), ("fut",) or ("spot",)
                            (a commodity's own line IS its near future: "spot" here, Quantman's Future — quantman.jsx fieldOf)
  why_not_fut(idx, a, b)    the reason in words when the future is left out
  job["lines"]              what a search uses. A search made before 31 Dec 2026 has none: it goes on exactly as it began (paused ones resume)
  quantman(genes)           only what Quantman has, with the same numbers: its list has no Momentum / OBV, its Stochastic always smooths %K over
                            3 candles (K_SMOOTH), its VWAP has no interval, its previous value goes up to 5 candles back
  each(fn, s, lines, …)     the ready-made checks (auto._filters …) on every line of the search"""
import re

HISTORY = 40                                                       # trading days of a line's data before the period (market.HISTORY)
WORD = "future"
TYPES = {"candle", "bollinger", "rsi", "cci", "supertrend", "adx", "atr", "cpr", "mrc", "ichimoku", "macd", "tii", "chandelier", "yesterday", "candle_at",
         "keltner", "aroon", "williams_r", "fisher", "ema", "sma", "wma", "hma", "vwap", "stochastic", "stoch_rsi", "psar", "halftrend", "donchian",
         "roc", "mfi", "lastn", "math", "prev", "signal"}
PV_MAX = 5
# Quantman's Stochastic smooths %K over 3 candles although its form has no field for it. Measured 2026-12-31 on the owner's real trade lists, the
# smoothing at 1 / 2 / 3 / 4 / 5, legs with the same entry: a hand-made NIFTY CE quant 70 · 73 · 77 · 74 · 73 of 79; BANKNIFTY PE 81 · 81 · 86 · 86 · 85
# of 91; a pair quant 217 · 222 · 228 · 225 · 225 of 308; an overnight CE identical 76 · 74 · 81 · 77 · 75 of 110 — 3 is best on every one
K_SMOOTH = 3


def why_not_fut(idx, a, b):
    from .. import blocks as B, second as S2
    kind = S2.kind_of(idx)
    if kind == "commodity":
        return f"{idx} has one price line: its near-month future"
    sp = S2.span(idx, "fut")
    if not sp:
        return f"no futures data is stored for {idx}"
    days = [str(d) for d in B.trading_days(idx)]
    first = days[min(len(days) - 1, days.index(sp[0]) + HISTORY)] if sp[0] in days else sp[0]
    if a < first:
        return f"{idx}'s futures data is complete from {S2.words(sp[0])} (+ {HISTORY} days of history) and this quant starts earlier"
    if sp[1] < min(b, days[-1]):
        return f"{idx}'s futures data ends on {S2.words(sp[1])}"
    return None


def available(idx, a, b):
    from .. import second as S2
    if S2.kind_of(idx) == "commodity":
        return ("spot",)
    return ("spot",) if why_not_fut(idx, a, b) else ("spot", "fut")


def choose(want, idx, a, b):
    """what the person asked for (both | spot | fut) → the lines the search uses, or a ValueError in plain words"""
    have = available(idx, a, b)
    if want == "fut" and "fut" not in have:
        why = why_not_fut(idx, a, b)
        if len(have) == 1 and why and "one price line" in why:
            return list(have)
        raise ValueError(f"The future cannot be used here: {why}")
    return list(have) if want == "both" or len(have) == 1 else [want]


def _back(o):
    return isinstance(o, dict) and (int(o.get("ago") or 0) > PV_MAX or ("math" in o and (_back(o["math"][0]) or _back(o["math"][2]))))


def fits(items):
    """Quantman has every item, with the same settings (the library holds the Stochastic with %K over 3 and the VWAP on 1 minute as well)"""
    for x in items:
        t, p = x.get("type"), x.get("params") or {}
        if t not in TYPES or (t == "prev" and int(x.get("n") or 1) > PV_MAX) or (t == "yesterday" and int(p.get("days") or 1) > 1) \
                or (t == "atr" and (p.get("smoothing") or "wilder") != "wilder") or (t == "vwap" and ((p.get("price") or "typical") not in ("typical", "close") or int(x.get("tf") or 1) != 1)) \
                or (t == "stochastic" and int(p.get("k_smooth") or 1) != K_SMOOTH):
            return False
        if any(_back(o) for o in x.get("expr") or []) or _back(x.get("left")) or _back(x.get("right")):
            return False
    return True


def quantman(genes, same):
    """a gene pool cut to what Quantman has (each value once: `same` = genmut._same_as), renumbered"""
    out, seen = [], set()
    for g in genes:
        if not fits(g.items):
            continue
        k = same(g)
        if k in seen:
            continue
        seen.add(k)
        g.i = len(out)
        out.append(g)
    return out


def tunable(ks, s, lines):
    """the numbers a search may tune, without the two Quantman has no box for: the VWAP's candle interval and the Stochastic's %K smoothing"""
    ind = s.get("indicators") or []
    no = lambda p: p[0] == "indicators" and ((p[-1] == "tf" and ind[p[1]].get("type") == "vwap")                # noqa: E731
                                             or (p[-1] == "k_smooth" and ind[p[1]].get("type") == "stochastic"))
    return [k for k in ks if not no(k["path"])] if lines else ks


def own(s):
    """the line the quant's own indicators mostly start from (as the searches did before)"""
    return next((x.get("source") for x in s.get("indicators") or [] if x.get("source") in ("spot", "fut")), "spot")


def each(fn, s, lines, *a):
    """fn's checks on every line of the search; without lines: on the quant's own line, as before"""
    if not lines:
        return fn(s, *a)
    out, had = [], set()
    for src in lines:
        for c in fn(s, *a, src=src):
            c = list(c)
            at = next((i for i, v in enumerate(c) if isinstance(v, list) and (not v or "type" in v[0])), None)      # its indicators
            nm = at - 1
            inds = c[at]
            if not inds or any(x.get("type") == "vwap" for x in inds):          # a time check, or volume (already on the future): once
                if c[nm] in had:
                    continue
                had.add(c[nm])
            elif src == "fut" and len(lines) > 1:
                c[nm] = f"{c[nm]} — on the {WORD}"
            for x in inds:
                if x.get("source") == "fut" and WORD not in (x.get("name") or "").lower():
                    x["name"] = f"Future {x['name']}"
            out.append(tuple(c))
    return out


def moves(s, idx_lines, focus="both"):
    """[(words, quant)] — the quant with its own indicators read on the other line: all of them, the entry's, the exit's, each alone. Only the
    quant's own script; volume stays on the future, an option's or a second script's indicator stays"""
    import copy

    from . import auto as A
    if len(idx_lines or ()) < 2:
        return []
    can = [x["id"] for x in s.get("indicators") or [] if x.get("source") in ("spot", "fut") and not x.get("script")
           and x.get("type") not in ("math", "prev", "signal", "dte", "vwap", "mfi", "obv")]
    vols = set()                                                   # (a candle whose volume or open interest is read stays where it is)

    def look(o):
        if isinstance(o, dict):
            if o.get("out") in ("volume", "oi"):
                vols.add(o.get("ind") or o.get("of"))
            for v in o.values():
                look(v)
        elif isinstance(o, list):
            for v in o:
                look(v)
    look([s.get("cases"), s.get("indicators")])
    can = [i for i in can if i not in vols]
    by = {x["id"]: x for x in s["indicators"]}
    sides = A.side_reads(s)
    if focus in ("entry", "exit"):                                 # only what that side alone reads may move
        rest = sides["other"] | sides["exit" if focus == "entry" else "entry"]
        can = [i for i in can if i in sides[focus] and i not in rest]
    out, seen = [], set()

    def add(words, ids, to):
        ids = tuple(i for i in ids if by[i]["source"] != to)
        if not ids or (ids, to) in seen:
            return
        seen.add((ids, to))
        q = copy.deepcopy(s)
        for x in q["indicators"]:
            if x["id"] in ids:
                x["source"] = to
                n = re.sub(r"^Future ", "", x.get("name") or x["id"])
                x["name"] = f"Future {n}"[:80] if to == "fut" else n
        out.append((words, q))
    for to, w in (("fut", "the future"), ("spot", "the index")):
        add(f"every indicator on {w}", can, to)
        add(f"the Entry on {w}", [i for i in can if i in sides["entry"]], to)
        add(f"the Exit on {w}", [i for i in can if i in sides["exit"]], to)
    for i in can:
        to = "spot" if by[i]["source"] == "fut" else "fut"
        add(f"{re.sub('^Future ', '', by[i].get('name') or i)} on {'the future' if to == 'fut' else 'the index'}", [i], to)
    return out
