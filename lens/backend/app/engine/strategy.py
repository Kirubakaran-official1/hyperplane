"""A backtest strategy as data (what the builder screens will produce), checked before a run — every mistake named in plain words.

{ "name": "…", "index": "BANKNIFTY", "from": "2025-01-01", "to": "2025-12-31",
  "indicators": [ {"id": "rsi14", "type": "rsi", "source": "spot" | "fut" | "opt", "tf": 1|3|5|10|15|30|45|60, "chart": "candle" | "heikin_ashi",
                   "params": {"period": 14},
                   "option": {"expiry": "current_week", "cp": "CE", "strike": <a strike choice>}},   ← source "opt" only: the indicator
                                                runs on that option contract itself (owner 2026-11-22), chosen each day at 09:15
                  {"id": "gap", "type": "math", "expr": [<operand> | {"op": "+" | "-" | "*" | "/"} | {"paren": "(" | ")"}, …]},   ← a named
                                                formula with brackets (× ÷ before + −); the older {"left", "op", "right"} still works
                  {"id": "rsi_pv", "type": "prev", "of": "rsi14", "out": "value", "n": 1} ],   ← that output n candles back
                  (owner 2026-11-24: Math and Previous value as in the owner's list; each uses only the items above it)
  "cases": [ {"name": "Case 1",
              "entry": <condition>, "exit": <condition> | null,                  ← Exit When = the universal exit of the trade
              "legs": [ {"segment": "option" | "future", "expiry": "current_week" | "next_week" | "current_month" | "next_month",
                         "cp": "CE" | "PE", "strike": {"by": "atm"} | {"by": "itm" | "otm", "n": 1} |
                                                     {"by": "premium", "premium": 310, "side": "below" | "above" | "nearest"} |
                                                     {"by": "ind", "ind": "<an option indicator>"}  ← that indicator's contract of the day,
                         "lots": 1, "action": "buy" | "sell",
                         "sl": {"unit": "pct" | "pts" | "rs", "value": 18} | null, "tp": {…} | null } ] } ],
  "options": {"start": "09:15", "end": "15:15", "max_trades_per_day": 10, "slippage_pct": 0.5} }     ← slippage: on every entry and exit

<condition> = {"terms": [ {"left": <operand>, "op": "above" | "below" | "crosses_above" | "crosses_below" | "at_or_above" | "at_or_below",
                           "right": <operand>}, … ], "joins": ["AND" | "OR", …]}        (read left to right, as Quantman:
              "A OR B AND C" = "(A OR B) AND C" — owner 2026-11-25, "__Bn Ce New copy-38"'s adjustment)
<operand>   = {"ind": "rsi14", "out": "value"(, "ago": n candles back)} | {"num": 70}
              | {"leg": 2, "field": "profit_pct"}   ← a leg of the trade (owner 2026-11-24), in Exit when and adjustments only: LEG_FIELDS
a leg can re-enter (owner 2026-11-24): "reentry": {"after": "sl" | "tp" | "any", "mode": "asap" | "cost", "times": 1 – 10} — after its stop
loss / take profit the leg is opened again: "asap" at the next minute's open by its own strike rule (a fresh pick), "cost" the same contract
once a minute closes back at its entry price; each re-entry keeps the leg number and may re-enter again until the times are used up
a leg can trail its stop loss: "trail": {"x": 40, "y": 24(, "book": {"p1": 20, "p2": 10})} — every X % the price moves its way the stop moves
Y % (of the entry price) its way; with Book profit: at P1 % profit the stop locks P2 % profit once, then every X % more, Y % more
a case can have "targets": {"sl": <target>, "tp": <target>} — the whole trade's profit (pct of the money at entry · rs · pts, the legs' points
added) — and "adjustments": [{"name", "when": <condition>, "actions": [{"do": "open", "leg": <leg>} | {"do": "close", "leg": n}]}]: each at
most once a trade, its orders at the next minute's open; an opened leg gets the next leg number (base legs first, then in order)
"options": {…, "daily": {"sl": ₹, "tp": ₹}} — the day's profit (closed trades + the open one): reached → everything closed, no more trades that day | {"clock": "now"} (the time of day) | {"time": "15:10"} (a fixed time)
              | {"math": [<operand>, "+" | "-" | "*" | "/", <operand>]}

One case trades at a time: the first case whose entry is true opens its legs at the next minute's open; the trade ends when its exit
condition is true (all legs closed at the next minute's open), when every leg hit its stop loss / take profit, or at the end time.
Then the next entry is looked for. "options": {…, "positional": {"days_before": N}} — the trade is held overnight instead of closed at the
end time, and closed at the end time of the day N trading days before the nearest expiry of its open legs (owner 2026-11-24).
"""
import copy
import contextvars
import re
from datetime import date

from .. import fyers as fy
from .indicators import CATALOGUE, CHOICES, DAILY, TIMEFRAMES, TIMES, warmup_days

OPS = ("above", "below", "crosses_above", "crosses_below", "at_or_above", "at_or_below", "equal", "is_true", "is_false")
UNARY = ("is_true", "is_false")                                   # a true / false value (a Signal, CPR is wide): no right side
EXPIRIES = ("current_week", "next_week", "current_month", "next_month")
HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


from ..session import NSE as SESSION_NSE, at, of as session_of   # noqa: E402


class Invalid(ValueError):
    pass


# the market of the quant being checked (normalize sets it: a commodity's times run 09:00 – 23:55, round 58)
_SES = contextvars.ContextVar("lens_session", default=SESSION_NSE)



NO_QUANTMAN = ("direction",)                        # outputs Lens computes but Quantman does not have (owner 2026-12-06)
MAX_BACK = 5                                        # Quantman's Previous value: its Period list is 1 – 5 (owner 2026-12-20, from two Qubit fills;
                                                    # was 10 from 2026-12-06) — every new or edited quant, and everything the searches build
RUN_BACK = 10                                       # a quant saved before 2026-12-20 with 6 – 10 back still runs as it is (backtests, searches,
                                                    # live); saving it again asks for 5 or fewer (over_back, main.py)

def minute_of(hhmm, what, ses=None):
    ses = ses or _SES.get()
    m = HHMM.match(str(hhmm or ""))
    if not m:
        raise Invalid(f"{what}: use a time like {ses['open']}")
    v = at(int(m.group(1)) * 60 + int(m.group(2)), ses)
    if not 0 <= v <= ses["n"]:
        raise Invalid(f"{what}: the market is open {ses['open']} – {ses['close']}")
    return v


LEG_FIELDS = ("profit_pct", "loss_pct", "profit_amount", "loss_amount", "profit_pts", "loss_pts", "entry_price", "exit_price", "ltp", "entry_time",
              "exit_time", "since_entry", "since_exit", "entered", "exited", "exited_profit", "exited_loss", "moved_to_cost", "sl_trails")


def _operand(o, ids, where, derived=None, legs=None):
    if not isinstance(o, dict) or len(o) not in (1, 2, 3):
        raise Invalid(f"{where}: an operand is an indicator, a number, a time or a math step")
    if "leg" in o:
        if legs is None:
            raise Invalid(f"{where}: a leg's value can be used in Exit when and in adjustments only")
        if not isinstance(o["leg"], int) or not 1 <= o["leg"] <= legs:
            raise Invalid(f"{where}: no leg {o['leg']} in this case")
        if o.get("field") not in LEG_FIELDS:
            raise Invalid(f"{where}: a leg's value is one of {', '.join(LEG_FIELDS)}")
        return {"leg": o["leg"], "field": o["field"]}
    if "num" in o:
        if not isinstance(o["num"], (int, float)):
            raise Invalid(f"{where}: the number is not a number")
        return {"num": float(o["num"])}
    if "time" in o:
        return {"time": minute_of(o["time"], where)}
    if "clock" in o:
        return {"clock": "now"}
    if "ind" in o:
        if o["ind"] not in ids:
            raise Invalid(f"{where}: no indicator called '{o['ind']}'")
        if derived and o["ind"] in derived:                        # a Math or Previous value item: its own operand
            return copy.deepcopy(derived[o["ind"]])
        outs = ids[o["ind"]]
        out = (o.get("out") or outs[0]).rstrip("~^")             # (HELD: put back at the end of normalize)
        if out not in outs:
            raise Invalid(f"{where}: '{o['ind']}' gives {', '.join(outs)} — not '{out}'")
        # owner 2026-12-06: Quantman has no Direction output (Super Trend, Parabolic SAR, Half Trend, Chandelier) — Lens no longer reads it
        # (owner 2026-12-20: "I need all the quants back") a quant saved before 6 Dec that reads a Direction output runs as it is; saving a new
        # or edited quant refuses it (over_back → main._back_ok), so every new quant can still be built in Quantman
        ago = o.get("ago", 0) or 0
        # Quantman's Previous value goes back at most MAX_BACK candles; older saved quants up to RUN_BACK still run (over_back stops saving them)
        if not isinstance(ago, int) or isinstance(ago, bool) or not 0 <= ago <= RUN_BACK:
            raise Invalid(f"{where}: candles back is a whole number 0 – {MAX_BACK} (as Quantman)")
        return {"ind": o["ind"], "out": out, **({"ago": ago} if ago else {})}
    if "cond" in o:                                               # a Signal already written out (a checked strategy checked again)
        return {"cond": _condition(o["cond"], ids, where, derived=derived, legs=legs)}
    if "math" in o:
        m = o["math"]
        if not (isinstance(m, list) and len(m) == 3 and m[1] in ("+", "-", "*", "/")):
            raise Invalid(f"{where}: math is [operand, + - * /, operand]")
        return {"math": [_operand(m[0], ids, where, derived, legs), m[1], _operand(m[2], ids, where, derived, legs)]}
    raise Invalid(f"{where}: unknown operand {list(o)}")


SIGN = {"+": "+", "-": "−", "*": "×", "/": "÷"}


def _expr(tokens, ids, where, derived):
    """a formula — values, + − × ÷ and brackets in a row (owner 2026-11-24: "a math indicator with several steps and brackets") — into
    one math tree: brackets first, then × and ÷, then + and −, left to right"""
    if not isinstance(tokens, list) or not tokens or len(tokens) > 80:
        raise Invalid(f"{where}: write the formula (1 – 80 parts)")
    prec = {"+": 1, "-": 1, "*": 2, "/": 2}
    out, ops, want = [], [], True                                   # want = a value (or an opening bracket) comes next

    def fold():
        op = ops.pop()
        b, a = out.pop(), out.pop()
        out.append({"math": [a, op, b]})
    for t in tokens:
        if isinstance(t, dict) and "paren" in t:
            if t["paren"] == "(":
                if not want:
                    raise Invalid(f"{where}: put + − × or ÷ before a bracket")
                ops.append("(")
            elif t["paren"] == ")":
                if want:
                    raise Invalid(f"{where}: a value is missing before )")
                while ops and ops[-1] != "(":
                    fold()
                if not ops:
                    raise Invalid(f"{where}: a ) has no ( before it")
                ops.pop()
            else:
                raise Invalid(f"{where}: a bracket is ( or )")
        elif isinstance(t, dict) and "op" in t:
            if t["op"] not in prec:
                raise Invalid(f"{where}: the signs are + − × ÷")
            if want:
                raise Invalid(f"{where}: a value is missing before {SIGN[t['op']]}")
            while ops and ops[-1] != "(" and prec[ops[-1]] >= prec[t["op"]]:
                fold()
            ops.append(t["op"])
            want = True
        else:
            if not want:
                raise Invalid(f"{where}: put + − × or ÷ between two values")
            out.append(_operand(t, ids, where, derived))
            want = False
    if want:
        raise Invalid(f"{where}: the formula ends with a sign — add a value after it")
    while ops:
        if ops[-1] == "(":
            raise Invalid(f"{where}: a ( is not closed")
        fold()
    return out[0]


def _condition(c, ids, where, required=True, derived=None, legs=None):
    if c is None and not required:
        return None
    if not isinstance(c, dict) or not isinstance(c.get("terms"), list) or not c["terms"]:
        raise Invalid(f"{where}: add at least one condition")
    terms, joins = c["terms"], c.get("joins") or ["AND"] * (len(c["terms"]) - 1)
    if len(joins) != len(terms) - 1 or any(j not in ("AND", "OR") for j in joins):
        raise Invalid(f"{where}: put AND / OR between every two conditions")
    out = []
    for i, t in enumerate(terms, 1):
        if not isinstance(t, dict) or t.get("op") not in OPS:
            raise Invalid(f"{where} #{i}: the comparison must be one of {', '.join(OPS)}")
        out.append({"left": _operand(t.get("left"), ids, f"{where} #{i}", derived, legs), "op": t["op"],
                    "right": {"num": 0.0} if t["op"] in UNARY else _operand(t.get("right"), ids, f"{where} #{i}", derived, legs)})
    return {"terms": out, "joins": joins}


def _target(t, where):
    if t in (None, {}):
        return None
    if not isinstance(t, dict) or t.get("unit") not in ("pct", "pts", "rs") or not isinstance(t.get("value"), (int, float)) or t["value"] <= 0:
        raise Invalid(f"{where}: give a unit (pct, pts or rs) and a positive value")
    return {"unit": t["unit"], "value": float(t["value"])}


def _strike(s, where, ind_ok=None):
    """a strike choice: ATM, ITM / OTM n (1 – 20), a premium, or (a leg) the contract an option indicator watches"""
    s = s or {"by": "atm"}
    by = s.get("by")
    if by == "atm":
        return {"by": "atm"}
    if by in ("itm", "otm"):
        n = s.get("n", 1)
        if not isinstance(n, int) or not 1 <= n <= 20:
            raise Invalid(f"{where}: ITM / OTM is 1 – 20 strikes away")
        return {"by": by, "n": n}
    if by == "premium":
        pr = s.get("premium")
        if not isinstance(pr, (int, float)) or pr <= 0:
            raise Invalid(f"{where}: give the premium in rupees")
        side = s.get("side", "nearest")
        if side not in ("below", "above", "nearest"):
            raise Invalid(f"{where}: premium side is below, above or nearest")
        return {"by": "premium", "premium": float(pr), "side": side}
    if by == "ind" and ind_ok is not None:
        if s.get("ind") not in ind_ok:
            raise Invalid(f"{where}: '{s.get('ind')}' is not an indicator on an option")
        return {"by": "ind", "ind": s["ind"]}
    raise Invalid(f"{where}: the strike is by atm, itm, otm or premium")


def _leg(g, where, opt_inds=None):
    if not isinstance(g, dict) or g.get("segment") not in ("option", "future"):
        raise Invalid(f"{where}: the segment is option or future")
    exp = g.get("expiry") or ("current_week" if g["segment"] == "option" else "current_month")
    if exp not in EXPIRIES:
        raise Invalid(f"{where}: the expiry is one of {', '.join(EXPIRIES)}")
    lots = g.get("lots", 1)
    if not isinstance(lots, int) or not 1 <= lots <= 100:
        raise Invalid(f"{where}: lots is a whole number 1 – 100")
    if g.get("action") not in ("buy", "sell"):
        raise Invalid(f"{where}: the action is buy or sell")
    leg = {"segment": g["segment"], "expiry": exp, "lots": lots, "action": g["action"], "sl": _target(g.get("sl"), f"{where} stop loss"),
           "tp": _target(g.get("tp"), f"{where} take profit"), "trail": None}
    if g.get("script"):                                           # a pair quant's other script (owner 2026-11-25: "take a trade on one or both")
        if g["script"] not in fy.INDICES:
            raise Invalid(f"{where}: no script called '{g['script']}'")
        leg["script"] = g["script"]
    tr = g.get("trail")
    if tr:                                                        # the trailing stop loss (owner 2026-11-24, as Tradetron's X / Y and Book profit)
        num = lambda v, lo: isinstance(v, (int, float)) and not isinstance(v, bool) and v > lo         # noqa: E731
        if not isinstance(tr, dict) or not num(tr.get("x"), 0) or not num(tr.get("y"), 0):
            raise Invalid(f"{where} trailing stop loss: give X and Y above 0 (%)")
        t_ = {"x": float(tr["x"]), "y": float(tr["y"])}
        if t_["y"] > t_["x"]:                                     # owner 2026-11-26: the stop can never move further than the price did
            raise Invalid(f"{where} trailing stop loss: Y ({t_['y']:g} %) can't be more than X ({t_['x']:g} %) — the stop would jump past the price")
        b = tr.get("book")
        if b:
            if not isinstance(b, dict) or not num(b.get("p1"), 0) or not num(b.get("p2"), -1e-9) or b["p2"] > b["p1"]:
                # owner 2026-12-02: Quantman takes P2 = P1 ("BN CE 11 AM copy-91": TSL P1(45%), P2(45%) — it locks the 45 % it reached)
                raise Invalid(f"{where} book profit: P1 above 0, P2 from 0 up to P1 (%)")
            t_["book"] = {"p1": float(b["p1"]), "p2": float(b["p2"])}
        elif leg["sl"] is None:
            raise Invalid(f"{where}: set a stop loss to trail it (or switch Book profit on)")
        leg["trail"] = t_
    re_ = g.get("reentry")                                        # owner 2026-11-24: a quick re-entry after the leg's stop loss / take profit
    if re_:
        if not isinstance(re_, dict) or re_.get("after") not in ("sl", "tp", "any") or re_.get("mode", "asap") not in ("asap", "cost"):
            raise Invalid(f"{where} re-entry: after the stop loss, the take profit or either — straight away or back at cost")
        n = re_.get("times", 1)
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 10:
            raise Invalid(f"{where} re-entry: 1 – 10 times")
        leg["reentry"] = {"after": re_["after"], "mode": re_.get("mode", "asap"), "times": n}
    if g["segment"] == "option":
        opt_inds = opt_inds or {}
        strike = _strike(g.get("strike"), where, opt_inds)
        if strike["by"] == "ind":                                 # the indicator's contract: its expiry and CE / PE
            o = opt_inds[strike["ind"]]
            leg.update(expiry=o["expiry"], cp=o["cp"], strike=strike)
        else:
            if g.get("cp") not in ("CE", "PE"):
                raise Invalid(f"{where}: choose CE or PE")
            leg.update(cp=g["cp"], strike=strike)
    return leg


_SEC = {"above": "at_or_above", "at_or_below": "below"}           # clock + a moment, compared with a whole minute
_SEC_R = {"below": "at_or_below", "at_or_above": "above"}         # the same with the time on the left (T op clock)


def _open_candles(inds, cases):
    """a trade held overnight is read again at the new day's first price (sim.Run.manage_py, owner 2026-12-31): there today's candle is not closed,
    so a candle compared directly in Exit when / an adjustment has no value — it reads "close^" (indicators._compute: empty at a day's last
    minute, whose place that reading takes). A crossing keeps the plain value: the 09:15 close is compared with yesterday's last"""
    now = {x["id"]: x for x in inds if x["type"] == "candle" and not (x.get("params") or {}).get("shift")}

    def walk(c):
        for t in (c or {"terms": []})["terms"]:
            for o in (t["left"], t["right"]):
                if "cond" in o:
                    walk(o["cond"])
                elif o.get("ind") in now and not o.get("ago") and not t["op"].startswith("crosses"):
                    o["out"] += "^"
                    x = now[o["ind"]]
                    if [o["out"], 0] not in (x.get("agos") or []):
                        x["agos"] = sorted((x.get("agos") or []) + [[o["out"], 0]])
    for c in cases:
        for w in (c["exit"], *[a["when"] for a in c["adjustments"]]):
            walk(w)


def _clock_seconds(cond):
    """a condition's terms (Signals inside them too) comparing the clock with a fixed time, read to the second (see normalize)"""
    if not cond:
        return

    def inner(o):
        if isinstance(o, dict) and "cond" in o:
            _clock_seconds(o["cond"])
        if isinstance(o, dict) and "math" in o:
            inner(o["math"][0])
            inner(o["math"][2])
    for t in cond.get("terms") or []:
        l, r = t.get("left") or {}, t.get("right") or {}
        if "clock" in l and "time" in r and t["op"] in _SEC:
            t["op"] = _SEC[t["op"]]
        elif "time" in l and "clock" in r and t["op"] in _SEC_R:
            t["op"] = _SEC_R[t["op"]]
        inner(l)
        inner(r)


def _aroon_equal(cond, aroon):
    """a condition's terms (Signals inside them too) that compare an Aroon output directly: "Is Above" also passes on an equal value (see
    normalize) — an already rewritten term is left as it is"""
    if not cond:
        return

    def inner(o):
        if isinstance(o, dict) and "cond" in o:
            _aroon_equal(o["cond"], aroon)
        if isinstance(o, dict) and "math" in o:
            inner(o["math"][0])
            inner(o["math"][2])
    for t in cond.get("terms") or []:
        l, r = t.get("left") or {}, t.get("right") or {}
        if t["op"] == "above" and (l.get("ind") in aroon or r.get("ind") in aroon):
            t["op"] = "at_or_above"
        inner(l)
        inner(r)


def _days_back(x):
    try:
        return int((x.get("params") or {}).get("days") or 1)
    except (TypeError, ValueError):
        return 1


def over_back(s):
    """the items of a quant that read more than MAX_BACK candles back (a Previous value's n, or "n back" inside a Math / Signal / condition)
    → their names, for the save check (owner 2026-12-20: Quantman's Previous value goes to 5 — Lens keeps the same)"""
    out = []

    def far(o):
        if isinstance(o, dict):
            if isinstance(o.get("ago"), int) and not isinstance(o.get("ago"), bool) and o["ago"] > MAX_BACK:
                return True
            if o.get("ind") and o.get("out") in NO_QUANTMAN:              # a Direction output (Quantman has none — refused on saving)
                return True
            return any(far(v) for v in o.values())
        if isinstance(o, list):
            return any(far(v) for v in o)
        return False
    if not isinstance(s, dict):
        return out
    for x in s.get("indicators") or []:
        if not isinstance(x, dict):
            continue
        n = x.get("n")
        if x.get("type") == "yesterday" and _days_back(x) > 1:    # Quantman's Previous Day Candle has no Days back (GUIDE UPDATE 2026-12-21)
            out.append(str(x.get("name") or x.get("id") or "an item"))
            continue
        if (x.get("type") == "prev" and isinstance(n, int) and not isinstance(n, bool) and n > MAX_BACK) or far(x.get("expr")) or far(x.get("cond")) \
                or far(x.get("left")) or far(x.get("right")):
            out.append(str(x.get("name") or x.get("id") or "an item"))
    for c in s.get("cases") or []:
        if not isinstance(c, dict):
            continue
        for k in ("entry", "exit"):
            if far(c.get(k)):
                out.append(f"{c.get('name') or 'Case'} · {'Entry' if k == 'entry' else 'Exit'} when")
        for a in c.get("adjustments") or []:
            if isinstance(a, dict) and far(a.get("when")):
                out.append(f"{a.get('name') or 'Adjustment'}")
    return out


def normalize(s):
    """the quant checked and completed (_normalize) on its own market's hours (round 58: a commodity's day 09:00 – 23:55)"""
    tok = _SES.set(session_of((s or {}).get("index") if isinstance(s, dict) else None))
    try:
        return _normalize(s)
    finally:
        _SES.reset(tok)


def _normalize(s):
    """the checked strategy (raises Invalid with a plain message)"""
    if not isinstance(s, dict):
        raise Invalid("The strategy must be an object")
    idx = s.get("index")
    if idx not in fy.INDICES:
        raise Invalid(f"index: one of {', '.join(fy.INDICES)}")
    try:
        d_from, d_to = date.fromisoformat(str(s.get("from"))), date.fromisoformat(str(s.get("to")))
    except ValueError:
        raise Invalid("from / to: dates like 2025-01-31")
    if d_from > d_to:
        raise Invalid("from is after to")
    inds, ids, opt_inds, derived = [], {}, {}, {}
    for i, x in enumerate(s.get("indicators") or [], 1):
        where = f"indicator #{i}"
        if not isinstance(x, dict) or not re.match(r"^[A-Za-z][A-Za-z0-9_]{0,39}$", str(x.get("id", ""))):
            raise Invalid(f"{where}: give it a short id (letters, digits, _)")
        if x["id"] in ids:
            raise Invalid(f"{where}: the id '{x['id']}' is used twice")
        name = x.get("name") or x["id"]
        if x.get("type") == "math":                             # a named formula on the items above it
            if "expr" in x:
                derived[x["id"]] = _expr(x["expr"], ids, name, derived)
            else:                                               # the first version: left, sign, right
                if x.get("op") not in ("+", "-", "*", "/"):
                    raise Invalid(f"{name}: the math sign is + - * or /")
                derived[x["id"]] = {"math": [_operand(x.get("left"), ids, name, derived), x["op"], _operand(x.get("right"), ids, name, derived)]}
            ids[x["id"]] = ("value",)
            continue
        if x.get("type") == "signal":                           # a named condition (owner 2026-11-25, Quantman's Signal): true / false
            derived[x["id"]] = {"cond": _condition(x.get("cond"), ids, name, derived=derived)}
            ids[x["id"]] = ("value",)
            continue
        if x.get("type") == "prev":                             # an indicator's output some candles back
            of = x.get("of")
            if of not in ids or of in derived:
                raise Invalid(f"{name}: choose an indicator added above it")
            n = x.get("n", 1)
            if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= RUN_BACK:
                raise Invalid(f"{name}: candles back is a whole number 1 – {MAX_BACK} (Quantman's Previous value goes back at most {MAX_BACK})")
            derived[x["id"]] = _operand({"ind": of, "out": x.get("out") or ids[of][0], "ago": n}, ids, name)
            ids[x["id"]] = ("value",)
            continue
        if x.get("type") not in CATALOGUE:
            raise Invalid(f"{where}: type is one of {', '.join(CATALOGUE)}, math, prev or signal")
        tf = 1 if x["type"] in DAILY else x.get("tf", 1)
        if tf not in TIMEFRAMES:
            raise Invalid(f"{where}: the timeframe is one of {', '.join(map(str, TIMEFRAMES))} minutes")
        if x.get("source", "spot") not in ("spot", "fut", "opt"):
            raise Invalid(f"{where}: the source is spot (the index), fut (the futures) or opt (an option contract)")
        if x.get("chart", "candle") not in ("candle", "heikin_ashi"):
            raise Invalid(f"{where}: the chart is candle or heikin_ashi")
        defaults = CATALOGUE[x["type"]][0]
        params = {**defaults, **(x.get("params") or {})}
        choices, times = CHOICES.get(x["type"], {}), TIMES.get(x["type"], ())
        for k, v in params.items():
            if k in choices:
                if v not in choices[k]:
                    raise Invalid(f"{name}: '{k}' is one of {', '.join(choices[k])}")
            elif k in times:
                minute_of(v, f"{name} {k} time")
            elif k not in defaults or not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or v > 100_000:
                raise Invalid(f"{where}: the setting '{k}' is not right")
        ind = {"id": x["id"], "type": x["type"], "source": x.get("source", "spot"), "tf": tf, "chart": x.get("chart", "candle"), "params": params}
        script = x.get("script") or idx                         # a pair quant (owner 2026-11-25, "BN 3N - 1 live"): NIFTY read while trading BANKNIFTY
        if script not in fy.INDICES:
            raise Invalid(f"{where}: no script called '{script}'")
        if script != idx:
            if ind["source"] == "opt":
                raise Invalid(f"{where}: an option indicator reads the quant's own index")
            ind["script"] = script
        if ind["source"] == "opt":
            o = x.get("option") or {}
            if o.get("expiry") not in EXPIRIES:
                raise Invalid(f"{where}: the option's expiry is one of {', '.join(EXPIRIES)}")
            if o.get("cp") not in ("CE", "PE"):
                raise Invalid(f"{where}: choose CE or PE for the option")
            ind["option"] = {"expiry": o["expiry"], "cp": o["cp"], "strike": _strike(o.get("strike"), f"{where} option")}
            opt_inds[x["id"]] = ind["option"]
        inds.append(ind)
        ids[x["id"]] = CATALOGUE[x["type"]][1]
    cases = s.get("cases") or []
    if not cases or len(cases) > 10:
        raise Invalid("Add 1 – 10 cases")
    out_cases = []
    for ci, c in enumerate(cases, 1):
        legs = c.get("legs") or []
        if not legs or len(legs) > 10:
            raise Invalid(f"case {ci}: add 1 – 10 legs")
        base = [_leg(g, f"case {ci} leg {li}", opt_inds) for li, g in enumerate(legs, 1)]
        for k, g in enumerate(base, 1):
            g["no"] = k
        # adjustments (owner 2026-11-24: "any number of adjustments — if this condition is met, open a new leg or close an existing one"):
        # an opened leg gets the next number, so conditions and later adjustments can name it
        adjs, nxt = c.get("adjustments") or [], len(base) + 1
        if not isinstance(adjs, list) or len(adjs) > 20:
            raise Invalid(f"case {ci}: at most 20 adjustments")
        plan = []
        for ai, a in enumerate(adjs, 1):
            acts = (a or {}).get("actions") or []
            if not acts or len(acts) > 10:
                raise Invalid(f"case {ci} adjustment {ai}: add 1 – 10 actions (open a leg / close a leg)")
            out_a = []
            for xi, x in enumerate(acts, 1):
                if not isinstance(x, dict) or x.get("do") not in ("open", "close"):
                    raise Invalid(f"case {ci} adjustment {ai} action {xi}: open or close")
                if x["do"] == "open":
                    lg = _leg(x.get("leg"), f"case {ci} adjustment {ai} new leg", opt_inds)
                    if lg.get("strike", {}).get("by") == "ind":
                        raise Invalid(f"case {ci} adjustment {ai}: a new leg chooses its strike itself (ATM, ITM / OTM, premium)")
                    lg["no"] = nxt
                    out_a.append({"do": "open", "no": nxt, "leg": lg})
                    nxt += 1
                else:
                    out_a.append({"do": "close", "leg": x.get("leg")})
            plan.append((a, out_a))
        total = nxt - 1
        if total > 30:
            raise Invalid(f"case {ci}: at most 30 legs with the adjustments' ones")
        out_adj = []
        for ai, (a, out_a) in enumerate(plan, 1):
            for x in out_a:
                if x["do"] == "close" and (not isinstance(x["leg"], int) or not 1 <= x["leg"] <= total):
                    raise Invalid(f"case {ci} adjustment {ai}: close which leg? (1 – {total})")
            out_adj.append({"name": str(a.get("name") or f"Adjustment {ai}")[:60],
                            "when": _condition(a.get("when"), ids, f"case {ci} adjustment {ai}", derived=derived, legs=total), "actions": out_a})
        tg = c.get("targets") or {}
        targets = {k: _target(tg.get(k), f"case {ci} transaction {'stop loss' if k == 'sl' else 'take profit'}") for k in ("sl", "tp")}
        out_cases.append({"name": str(c.get("name") or f"Case {ci}")[:60], "entry": _condition(c.get("entry"), ids, f"case {ci} entry", derived=derived),
                          "exit": _condition(c.get("exit"), ids, f"case {ci} exit", required=False, derived=derived, legs=total),
                          "legs": base, "adjustments": out_adj, "targets": {k: v for k, v in targets.items() if v}})
    # the values some candles back the conditions read: worked out with their indicator
    agos = {}
    candles = {x["id"] for x in inds if x["type"] == "candle"}

    def walk(o, inside=False):
        if inside and o.get("ind") in candles:                    # HELD — a candle inside a formula: "close~" = its last completed value
            o["out"] += "~"
            agos.setdefault(o["ind"], set()).add((o["out"], o.get("ago") or 0))
        elif "ind" in o and o.get("ago"):
            agos.setdefault(o["ind"], set()).add((o["out"], o["ago"]))
        if "math" in o:
            walk(o["math"][0], True)
            walk(o["math"][2], True)
        if "cond" in o:
            for t in o["cond"]["terms"]:
                walk(t["left"])
                walk(t["right"])
    for c in out_cases:
        for cond in (c["entry"], c["exit"], *[a["when"] for a in c["adjustments"]]):
            for t in (cond or {"terms": []})["terms"]:
                walk(t["left"])
                walk(t["right"])
    for ind in inds:
        if ind["id"] in agos:
            ind["agos"] = sorted([list(a) for a in agos[ind["id"]]])
    o = s.get("options") or {}
    ses = _SES.get()
    start, end = minute_of(o.get("start", ses["start"]), "start time"), minute_of(o.get("end", ses["end"]), "end time")
    if ses["n"] == 1440 and end == 0:                           # Delta's day: an end at 17:30 is its last minute, not its first
        end = ses["n"]
    if end <= start:
        raise Invalid("The end time must be after the start time")
    if ses["n"] == 1440:
        # owner 2027-01-01: a perpetual is always a position (entry and exit by the quant's own rules, never squared off at a time of day); an
        # option closes by itself a few minutes before its expiry at 17:30
        opt = any(g["segment"] == "option" for c in out_cases for g in [*c["legs"], *[x["leg"] for a in c.get("adjustments") or [] for x in a["actions"] if x["do"] == "open"]])
        o = {**o, "positional": None} if opt else {**o, "positional": {"days_before": 0}}
        if opt:
            end = min(end, 1435)
        else:
            start, end = 0, ses["n"]
    end = min(end, ses["n"] - 1)                                # the last minute of the day (15:29 NSE · 23:54 MCX)
    # never on the 09:15 close (owner 2026-11-25): 09:15 counts as 09:16 — unless the quant acts on the 09:15 candle as Quantman does
    # (owner 2026-11-25, "__Bn Ce New copy-38": 41 of its 299 trades entered at 09:16:00, on the 09:15 candle's close)
    # owner 2026-12-09 ("Quantman starts at 09:16, on the 09:15:59 candle — Lens should work like that"): the default is Quantman's — "Trade from T" =
    # the first ENTRY at T, on the candle that closed just before it (09:16 → the 09:15 candle). signal_0915: false keeps the old rule (no signal on the
    # 09:15 close, Trade from = the signal candle)
    at_0915 = o.get("signal_0915", True) is not False
    start = max(start - 1, 0) if at_0915 else max(start, 1)
    fill = o.get("fill", "signal")                              # signal: at the signal's price (as Quantman) · next_open: the next minute's open
    if fill not in ("signal", "next_open"):
        raise Invalid("Fills: at the signal price, or at the next minute's open")
    # Quantman's Advanced option "Adjustment / ReEntry / OpenNewlegs": next — a leg an adjustment opens fills at the next minute's first price
    # (its default, "Next Minute Start") · immediate — at the signal's price, like an entry
    adj_at = o.get("adjust_at") or "next"
    if adj_at not in ("next", "immediate"):
        raise Invalid("Adjustments open their legs: at the next minute's start, or immediately")
    mt = o.get("max_trades_per_day", 10)
    if not isinstance(mt, int) or not 1 <= mt <= 100:
        raise Invalid("max_trades_per_day: 1 – 100")
    # owner 2026-12-20: how a quant's cases trade — "sequence" (the default: one trade at a time, the first case whose entry is true first) or
    # "parallel" (each case on its own, as if it were its own quant: trades may overlap; its own trades a day, daily targets and positional days)
    cmode = o.get("cases", "sequence") or "sequence"
    if cmode not in ("sequence", "parallel"):
        raise Invalid("Cases: in sequence (one trade at a time) or in parallel (each case on its own)")
    slip = o.get("slippage_pct", 0) or 0
    if not isinstance(slip, (int, float)) or not 0 <= slip <= 5:
        raise Invalid("Slippage: 0 – 5 %")
    if ses["n"] == 1440:                                        # Delta's fee and the price gap are always counted (owner 2027-01-01: "no fake profits")
        from ..delta import cost_pct
        slip = max(slip, cost_pct(idx, opt))
    daily = {}
    for k in ("sl", "tp"):                                      # the day's stop loss / take profit, in rupees
        v = (o.get("daily") or {}).get(k)
        if v not in (None, "", 0):
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
                raise Invalid(f"Daily {'stop loss' if k == 'sl' else 'take profit'}: rupees above 0")
            daily[k] = float(v)
    pos = o.get("positional")                                   # held overnight, closed N trading days before the nearest expiry
    if pos:
        n = pos.get("days_before", 0) if isinstance(pos, dict) else None
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 20:
            raise Invalid("Positional: close 0 – 20 trading days before the expiry")
        pos = {"days_before": n}
    for c in out_cases:                                           # a leg on the quant's own index needs no script; an option indicator's
        for g in c["legs"] + [x["leg"] for a in c["adjustments"] for x in a["actions"] if x["do"] == "open"]:   # contract is on the own index
            if g.get("script") == idx:
                g.pop("script")
            elif g.get("script") and (g.get("strike") or {}).get("by") == "ind":
                raise Invalid("A leg on the other script picks its strike itself (ATM, ITM / OTM, premium) — an option indicator watches the quant's own index")
    # Quantman reads the time of day to the second while a trade is open (owner 2026-11-27, "SX CE - Live copy-1": its "Time Of Day Is
    # Above 15:25:00" closes at 15:25:14 at the 15:25 minute's first price, 17 of 17) — in Exit when and the adjustments a time compared
    # with the clock is read just after the minute starts: above T acts from minute T, at or below T ends before it (entries: at a close)
    for c in out_cases:
        if c["exit"]:
            c["exit"] = copy.deepcopy(c["exit"])                  # (its own copy: a Signal may be shared with the entry)
            _clock_seconds(c["exit"])
        for a in c["adjustments"]:
            a["when"] = copy.deepcopy(a["when"])
            _clock_seconds(a["when"])
    if pos and at_0915:
        _open_candles(inds, out_cases)
    # Aroon moves in round steps (100 ÷ its period), and Quantman lets an Aroon value EQUAL to the other side pass "Is Above" (owner 2026-12-13,
    # Q550 "NIFTY CE Buy … RSI 7 5 Min": 14 of Quantman's entries had Lens's Aroon oscillator exactly 50 against "Is Above 50"; with = counted,
    # 12 of the 14 new entries are Quantman's). Only Aroon: for every other indicator an equal value stays NOT above (banknifty copy-1 / copy-2:
    # a close exactly on the Bollinger upper band — Quantman stayed out), and only "Is Above" ("Is Below" stays strict)
    aroon = {x["id"] for x in inds if x.get("type") == "aroon"}
    if aroon:
        for c in out_cases:
            _aroon_equal(c["entry"], aroon)
            _aroon_equal(c["exit"], aroon)
            for a in c["adjustments"]:
                _aroon_equal(a["when"], aroon)
    # the history the indicators need before the first trade (the longest one decides)
    warm = max([(warmup_days(x, ses["n"]), x["id"], x["tf"]) for x in inds] or [(1, "", 1)])
    return {"name": str(s.get("name") or "Backtest")[:80], "index": idx, "from": d_from.isoformat(), "to": d_to.isoformat(),
            "indicators": inds, "cases": out_cases, "options": {"start": start, "end": end, "max_trades_per_day": mt, "slippage_pct": float(slip), "daily": daily, "positional": pos or None, "fill": fill, "adjust_at": adj_at,
                                                                 "signal_0915": at_0915, "cases": cmode,
                                                                 "start_hhmm": o.get("start", "09:15"), "end_hhmm": o.get("end", "15:15")},
            "warmup": {"days": warm[0], "by": warm[1], "tf": warm[2]}}


SAMPLE = {
    "name": "RSI breakout — buy ATM call", "index": "BANKNIFTY", "from": "2026-01-01", "to": "2026-06-30",
    "indicators": [
        {"id": "rsi", "type": "rsi", "source": "spot", "tf": 5, "params": {"period": 14}},
        {"id": "st", "type": "supertrend", "source": "spot", "tf": 5, "params": {"period": 10, "multiplier": 3}},
        {"id": "c1", "type": "candle", "source": "spot", "tf": 1},
    ],
    "cases": [{
        "name": "Case 1",
        "entry": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "crosses_above", "right": {"num": 60}},
                            {"left": {"ind": "c1", "out": "close"}, "op": "above", "right": {"ind": "st", "out": "value"}},
                            {"left": {"clock": "now"}, "op": "below", "right": {"time": "15:00"}}], "joins": ["AND", "AND"]},
        "exit": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "below", "right": {"num": 45}}], "joins": []},
        "legs": [{"segment": "option", "expiry": "current_month", "cp": "CE", "strike": {"by": "atm"}, "lots": 1, "action": "buy",
                  "sl": {"unit": "pct", "value": 20}, "tp": {"unit": "pct", "value": 40}}],
    }],
    "options": {"start": "09:20", "end": "15:15", "max_trades_per_day": 3},
}
