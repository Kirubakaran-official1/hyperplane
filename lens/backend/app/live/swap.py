"""Change the broker account of live quants (owner 2026-12-27: "every quarter I change the account, I transfer the money by my own — the portfolio
or the individual quant must change simply, with the exact compound plan; it is just the account swap, don't restart anything; a position that
is running I close in the broker side — take the day's current / close price as the profit, start it new with the new broker, and an action
required in the Inbox").

The SAME deployment row goes on: its id, lots, settings, trades, days — so the auto-compounding, which replays the days of these rows, does not
notice anything. Only account_id changes (a new version says so). What it held at that moment:
  · nothing more is sent to the old broker for it — the owner closes it there. Its stop loss order stays and protects it until then (Desk.sweep
    cancels it once the position is gone);
  · its profit is booked at the price now; with the market closed: at the last price, on the day of that price;
  · an Inbox notice that needs action names every contract to close by hand.
move() is all of it in the database, in one transaction: called by the live service for a quant it runs (paper.run: move_account), by the API for a
stopped one, or when the live service is not running."""
import json
from datetime import datetime, timedelta

from .. import fyers as fy
from .. import inbox as ib
from .. import session


class No(Exception):
    """not possible, in words"""


def acc_name(a):
    return f"{(a.get('broker') or 'Account').title()} {a.get('client_id') or a.get('id')}" if a else "the old account"


def engine_open(st, today, traded):
    """the legs the quant itself counts as open → {(trade number, leg): {side, qty, entry, px, label}}. Before today's first price that is the
    last session's own list; a trade held over the night has number 0 from the next session on"""
    st, out = st or {}, {}
    if st.get("trades") and (st.get("day") == today.isoformat() or not traded):
        for tr in st["trades"]:
            for L in tr.get("legs") or []:
                if L.get("exit") is None and not L.get("failed") and L.get("entry") is not None:
                    out[(int(tr["no"]), int(L["leg"]))] = {"side": "B" if L.get("action") == "buy" else "S", "qty": L.get("qty"), "entry": L.get("entry"),
                                                          "px": L.get("ltp"), "label": L.get("instrument")}
        if out or st.get("day") == today.isoformat():
            return out
    c = st.get("carry") or st.get("carry_in") or {}
    for k, L in enumerate(c.get("legs") or []):
        if L.get("open"):
            out[(0 if traded else int(c.get("no") or 0), k)] = {"side": "B" if L.get("action") == "buy" else "S", "qty": L.get("qty"), "entry": L.get("entry"),
                                                               "px": L.get("last"), "label": L.get("desc")}
    return out


def logged(c, did, day, eng):
    """the list above, set right by the day's own log (it is up to the second, the state only to the last minute): a leg that went out since is not open
    any more, one that came in since is"""
    lost = {int((x["detail"] or {}).get("tno") or 0) for x in c.execute("SELECT detail FROM live_events WHERE dep_id = %s AND day = %s AND kind = 'live_failed'",
                                                                        (did, day)).fetchall()}
    was = {}
    for x in c.execute("SELECT kind, detail FROM live_events WHERE dep_id = %s AND day = %s AND kind IN ('paper_in', 'paper_out') ORDER BY id", (did, day)).fetchall():
        e = (x["detail"] or {}).get("e") or []
        if len(e) > 2:
            was[(int(e[1]), int(e[2]))] = (x["kind"], e)
    for at, (kind, e) in was.items():
        if kind == "paper_out":
            eng.pop(at, None)
        elif at not in eng and at[0] not in lost and len(e) > 7:
            eng[at] = {"side": "B" if e[5] == "buy" else "S", "qty": e[6], "entry": e[7], "px": None, "label": str(e[4])}
    return eng


def unsettled(c, did, day):
    """an entry / exit order sent on this day whose end is not in the log: the service stopped (or lost the broker) before it knew. What the quant holds is
    then only known once the order book has been read ("recover") → True = its account must not be changed yet"""
    return bool(c.execute("""SELECT 1 FROM live_orders p WHERE p.dep_id = %s AND p.day = %s AND p.kind = 'placed' AND split_part(p.detail->>'tag', ':', 4) ~ '^(in|out)'
        AND NOT EXISTS (SELECT 1 FROM live_orders q WHERE q.dep_id = p.dep_id AND q.id > p.id AND ((q.kind IN ('entry', 'exit', 'manual_close')
            AND starts_with(p.detail->>'tag', (q.detail->>'key') || ':')) OR (q.kind = 'recover' AND NOT q.detail ? 'unread'))) LIMIT 1""",
                          (did, day)).fetchone())


def _closed_state(st, px, why, at):
    """the run page's state with these legs closed (the next step writes its own)"""
    st = json.loads(json.dumps(st or {}, default=str))
    for tr in st.get("trades") or []:
        hit = False
        for L in tr.get("legs") or []:
            p = px.get((int(tr["no"]), int(L["leg"])))
            if p is not None and L.get("exit") is None and L.get("entry") is not None:
                hit = True
                sign = 1.0 if L.get("action") == "buy" else -1.0
                L.update(exit=p, exit_time=at, reason=why, mtm=None, ltp=None, pnl=round((p - float(L["entry"])) * float(L.get("qty") or 0) * sign, 2))
        if hit and all(L.get("exit") is not None or L.get("failed") for L in tr["legs"]):
            tr.update(open=False, exit_time=at, pnl=round(sum(float(L.get("pnl") or 0) for L in tr["legs"]), 2))
    if st.get("trades"):
        done = sum(float(L.get("pnl") or 0) for tr in st["trades"] for L in tr.get("legs") or [])
        left = sum(float(L.get("mtm") or 0) for tr in st["trades"] for L in tr.get("legs") or [])
        st.update(open=sum(1 for tr in st["trades"] if tr.get("open")), realized=round(done, 2), mtm=round(left, 2), pnl=round(done + left, 2))
    st["carry"] = None                                            # (carry_in stays for today's replay: its closing is in the day's log)
    return st


def move(c, did, uid, to, held=None, prices=None, priced=None, now=None):
    """one live quant → the account `to`, in the caller's transaction. held = what the live service counts at the old broker now (None: the
    stored record), prices = {broker symbol: its price now}, priced = has its market had a price today (None: read from the stored state)
    → {"words", "close": [what the owner closes by hand], "pnl": booked, "from", "to"}"""
    now = now or datetime.now(fy.IST)
    prices = prices or {}
    r = c.execute("SELECT * FROM live_deployments WHERE id = %s AND user_id = %s FOR UPDATE", (did, uid)).fetchone()
    if not r:
        raise No("This live quant no longer exists")
    if r["mode"] != "live":
        raise No("It runs on Paper — no broker account to change")
    new = c.execute("SELECT id, broker, client_id, label FROM live_accounts WHERE id = %s AND user_id = %s", (to, uid)).fetchone()
    if not new:
        raise No("The new broker account was not found")
    old = c.execute("SELECT id, broker, client_id, label FROM live_accounts WHERE id = %s", (r["account_id"],)).fetchone() if r["account_id"] else None
    name, to_name, from_name = r["name"] or f"Live quant {did}", acc_name(new), acc_name(old)
    if r["account_id"] == to:
        return {"words": f"It is on {to_name} already", "close": [], "pnl": 0.0, "from": from_name, "to": to_name}
    if r["status"] == "stopping":
        raise No("It is being stopped right now — wait until it is stopped")
    st, h, shadow = r["state"] or {}, r["held"] or {}, bool((r["settings"] or {}).get("shadow"))
    idx = (r["strategy"] or {}).get("index")
    ses = session.of(idx)
    dx, today = session.is_delta(idx), session.day_of(ses, now)     # (Delta Exchange: open every day, its day changes at 17:30)
    if dx != (new["broker"] == "delta"):
        raise No("This quant trades on Delta Exchange — it can only move to a Delta Exchange account" if dx else "A Delta Exchange account only trades Delta Exchange quants")
    u, last = session.at(now.hour * 60 + now.minute, ses), ses["n"] - 1
    if priced is None:
        priced = st.get("day") == today.isoformat() and bool(st.get("time"))
    if not priced:                                                # (its line had no price, but it decided something today: the market is open)
        priced = bool(c.execute("SELECT 1 FROM live_events WHERE dep_id = %s AND day = %s AND kind IN ('paper_in', 'paper_out', 'tick') LIMIT 1", (did, today)).fetchone())
    traded = bool(priced) and u >= 0 and (dx or today.weekday() < 5)
    # the day it is booked on: today, or — the market has not traded today — the day of the last price
    day = today
    if not traded:
        try:
            day = datetime.fromisoformat(str(st.get("day"))).date()
        except ValueError:
            pass
        while day >= today or (day.weekday() > 4 and not dx):
            day -= timedelta(days=1)
    u = min(max(u, 0), last) if traded else last
    at = session.hhmm(u, ses)
    if held is None and not shadow and unsettled(c, did, day):
        raise No(f"An order it sent to {from_name} is not checked yet — nothing was changed. Lens reads the broker's orders when it runs in market hours; try again then")
    eng = logged(c, did, day, engine_open(st, today, traded))
    legs = [dict(x) for x in (h.get("legs") or [] if held is None else held) if int(x.get("qty") or 0) > 0]
    if not traded:                                                # (number 0 = the last session's own trade)
        own = {k: no for no, k in eng}
        for x in legs:
            if int(x["tno"]) == 0:
                x["tno"] = own.get(int(x["k"]), 0)
    why = f"moved to {to_name}"
    px, rows, close, booked = {}, [], [], 0.0
    for x in legs:                                                # at the broker
        at_, e = (int(x["tno"]), int(x["k"])), eng.get((int(x["tno"]), int(x["k"]))) or {}
        p, known = prices.get(x["tsym"]) or e.get("px"), True
        if not p:
            p, known = float(x.get("avg") or e.get("entry") or 0), False
        p = float(p)
        px[at_] = p
        pnl = (p - float(x.get("avg") or p)) * int(x["qty"]) * (1 if x["side"] == "B" else -1) * ib.unit(c, idx, x["tsym"])
        booked += pnl
        close.append({"contract": x["tsym"], "qty": int(x["qty"]), "side": "Sell" if x["side"] == "B" else "Buy", "entry": x.get("avg"), "price": round(p, 6 if dx else 2), "idx": idx,
                      "pnl": round(pnl, 2), "stop": x.get("sl"), "target": x.get("tp"), "known": known})
        if not shadow:
            c.execute("INSERT INTO live_orders (account_id, dep_id, day, kind, tag, detail) VALUES (%s, %s, %s, 'exit', %s, %s::jsonb)",
                      (r["account_id"], did, day, None, json.dumps({"key": f"{did}:{at_[0]}:{at_[1]}", "closed": int(x["qty"]), "avg": p, "why": why, "left": 0,
                                                                   "moved": True, "tsym": x["tsym"], "side": x["side"]})))
    if h.get("unknown") and not legs and not shadow:              # a trade held over the night without a record of what the broker holds
        close += [{"contract": e["label"], "qty": e["qty"], "side": "Sell" if e["side"] == "B" else "Buy", "entry": e["entry"], "price": e["px"], "idx": idx, "pnl": None,
                   "stop": None, "target": None, "known": True, "unsure": True} for e in eng.values()]
    left = [f"{x['qty']} × {x['tsym']}" for x in h.get("left") or [] if x.get("qty")]
    for at_, e in eng.items():                                    # in the quant's own books
        p = px.setdefault(at_, float(e.get("px") or e.get("entry") or 0))
        if shadow and e.get("entry") is not None:
            booked += (p - float(e["entry"])) * float(e.get("qty") or 0) * (1 if e["side"] == "B" else -1)
        if traded:
            rows.append(("tick", {"tno": at_[0], "k": at_[1], "u": u, "kind": 5, "price": p, "sl": None, "best": 0.0, "trails": 0, "ts": int(now.timestamp())}))
        rows.append(("paper_out", {"e": ["out", at_[0], at_[1], u, round(p, 4), why], "tick": True, "by": "account"}))
    v = int(r.get("version") or 1) + 1
    rows.append(("version", {"version": v, "kind": "account", "from": None, "note": f"{from_name} → {to_name}"}))
    for kind, det in rows:
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, %s, %s::jsonb)", (did, today if kind == "version" else day, kind, json.dumps(det)))
    # nothing is held on the new account. It comes back to one it left today: what it left there is the owner's, never taken up again (execute.recover)
    cut = {}
    for x in c.execute("SELECT detail FROM live_orders WHERE account_id = %s AND dep_id = %s AND day = %s AND kind = 'exit' AND detail ? 'moved'",
                       (to, did, today)).fetchall():
        k = x["detail"]["key"].split(":", 1)[1]
        cut[k] = cut.get(k, 0) + int(x["detail"]["closed"])
    held1 = {"day": today.isoformat(), "start": [], "legs": [], "left": [], "acc": to, **({"cut": cut} if cut else {})}
    st1 = _closed_state(st, px, why, at)
    if not traded:
        st1["carry_in"] = None
    c.execute("UPDATE live_deployments SET account_id = %s, version = %s, held = %s::jsonb, state = %s::jsonb, ready_at = NULL, updated_at = clock_timestamp() WHERE id = %s",
              (to, v, json.dumps(held1), json.dumps(st1, default=str), did))
    c.execute("INSERT INTO live_versions (dep_id, version, kind, note, name, strategy, mode, account_id, lot_mult, settings) VALUES (%s, %s, 'account', %s, %s, %s, %s, %s, %s, %s)",
              (did, v, f"broker account: {from_name} → {to_name}", r["name"], json.dumps(r["strategy"]), r["mode"], to, r["lot_mult"], json.dumps(r["settings"] or {})))
    if px:                                                        # the day's stored profit is worked out again with it (compounding reads these)
        had = c.execute("SELECT lots FROM live_dep_days WHERE dep_id = %s AND day = %s", (did, day)).fetchone()
        if had or day < today:
            pnl, n = ib.day_pnl(c, {"dep": did, "mode": "live", "settings": r["settings"], "idx": idx}, day)
            c.execute("INSERT INTO live_dep_days (dep_id, day, pnl, trades, lots) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (dep_id, day) DO UPDATE SET pnl = EXCLUDED.pnl, "
                      "trades = EXCLUDED.trades", (did, day, round(pnl, 2), n, int((had or {}).get("lots") or r["lot_mult"] or 1)))
    if r.get("live_pf_id") and old:                              # the live portfolio's name ends with its account's: it follows when all are moved
        c.execute("SELECT 1 FROM live_portfolios WHERE id = %s FOR UPDATE", (r["live_pf_id"],))      # (its quants are moved side by side: the last one sees all)
        n = c.execute("SELECT count(DISTINCT account_id) AS n FROM live_deployments WHERE live_pf_id = %s AND pf_removed IS NULL", (r["live_pf_id"],)).fetchone()["n"]
        a, b = f" · {old.get('label')}", f" · {new.get('label')}"
        lp = c.execute("SELECT name FROM live_portfolios WHERE id = %s", (r["live_pf_id"],)).fetchone()
        if n == 1 and lp and old.get("label") and new.get("label") and lp["name"].endswith(a):
            c.execute("UPDATE live_portfolios SET name = %s WHERE id = %s", ((lp["name"][:-len(a)] + b)[:120], r["live_pf_id"]))
    close = [] if shadow else close
    if close or left and not shadow:
        _tell(c, uid, did, name, from_name, to_name, close, left, v)
    words = f"Now on {to_name}"
    if close:
        words += f" — close {' and '.join(str(x['qty']) + ' × ' + str(x['contract']) for x in close)} at {from_name} by hand (see the Inbox)"
    return {"words": words, "close": close, "pnl": round(booked, 2), "from": from_name, "to": to_name, "name": name}


def text_of(name, from_name, to_name, close, left):
    out = [f"{name} moved to {to_name} while it held a trade at {from_name}. Lens sends nothing for it there any more — please close it yourself:"]
    for x in close:
        a = f"{x['side']} {x['qty']} × {x['contract']}"
        if x.get("unsure"):
            out.append(f"• {a} — Lens has no record of what the broker really holds, check it first.")
        elif x["known"]:
            out.append(f"• {a} — booked in Lens at {ib.price(x['price'], x.get('idx'))}, profit {ib.rs(x['pnl'])}.")
        else:
            out.append(f"• {a} — no price was known, so Lens booked it at its entry price (profit ₹0).")
    out += [f"• {t} was also still counted there from an earlier day — check it." for t in left]
    if any(x.get("stop") is not None or x.get("target") is not None for x in close):
        out.append("Its stop loss order stays at the broker and protects you until then. Cancel that order first, then close — otherwise it can fill after you have "
                   "closed. If the stop loss was hit already, nothing is left to close.")
    return "\n".join(out)


def _tell(c, uid, did, name, from_name, to_name, close, left, v):
    one = close[0] if len(close) == 1 and not left else None
    what = f"close {one['qty']} × {one['contract']}" if one else f"close {len(close) + len(left)} positions"
    ib.post(c, uid, "safety", "swap", f"{name}: {what} at {from_name} by hand",
            {"text": text_of(name, from_name, to_name, close, left), **({k: one[k] for k in ("side", "contract", "qty", "entry", "price", "pnl")} if one else
             {"pnl": round(sum(x["pnl"] or 0 for x in close), 2)}), "detail": {"close": close, "from": from_name, "to": to_name}}, {"dep": did}, key=f"swap-{did}-{v}", sev="alert")
