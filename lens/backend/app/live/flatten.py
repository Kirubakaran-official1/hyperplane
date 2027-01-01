"""Close everything at the broker (owner 2026-12-14, after the runaway exit: "Square off on the broker also not working … it needs to check how
many are there, then ask me to close all"). Two steps, both on the broker's OWN books — not on what Lens thinks it holds:

  look(n)       what the account holds and has working at the broker now: every position with a quantity, every open / trigger-pending order.
  close_all(n)  1. every open order cancelled, read back (an order that cannot be cancelled → no closing order for that symbol: both could
                   fill and open a position the other way);
                2. each position closed with LIMIT orders only (marketable: the last price ∓ a buffer, on the tick, sliced at the freeze
                   quantity, the position's own product) — the positions are read again before EVERY round (flat → nothing sent; never more
                   than is held), at most ROUNDS rounds, each order waited for and its rest cancelled; two refusals for a symbol → it is left
                   to you; the session ending → stop at once;
                3. one more read → what is still open, in words.
Lens's own deployments on the account are stopped and the account is held (Stop all orders) by the API BEFORE this runs, so nothing else
sends orders for it meanwhile; it stays held until you press Resume orders."""
import time

from .brokers.base import BrokerError, Contract, Network, Rejected, SessionExpired, covers, round_tick

ROUNDS = 3                     # closing rounds at most
BUFFERS = (2.0, 3.0, 5.0)      # % beyond the last price, per round (a limit that crosses the spread, never a market order)
WAIT_S = 8.0                   # a round's orders: waited for this long, then what is left of them cancelled
CANCEL_WAIT_S = 5.0
MAX_OPS = 10                   # order actions a second at most, as the order manager (owner 2026-12-20: "10 orders a second")


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def positions(n):
    """the broker's positions with a quantity → [{exch, tsym, qty, prd, ltp, tick, pnl}]"""
    out = []
    for r in n.position_rows():
        try:
            q = int(float(r.get("netqty") or 0))
        except (TypeError, ValueError):
            continue
        if not q:
            continue
        out.append({"exch": r.get("exch") or "", "tsym": r.get("tsym") or "", "qty": q, "prd": r.get("prd") or "M", "ltp": _f(r.get("lp")),
                    "tick": _f(r.get("ti")) or 0.05, "pnl": _f(r.get("urmtom")), "booked": _f(r.get("rpnl"))})
    return out


def open_orders(n):
    return [{"oid": o.oid, "tsym": o.tsym, "side": o.side, "qty": o.qty, "filled": o.filled, "kind": o.kind, "price": o.price,
             "trigger": o.trigger, "tag": o.tag, "by_lens": bool(o.tag) and (o.tag[:1].isdigit() or o.tag.startswith("LENS"))}
            for o in n.orders() if o.status == "open"]


def look(n):
    return {"positions": positions(n), "orders": open_orders(n)}


def close_all(n, freeze_of=None, log=None, sleep=time.sleep, now=time.time):
    """→ {"steps": [{ok, text}], "positions": [...still open], "orders": [...still open], "ok": everything flat and nothing working}"""
    steps = []
    stamps = []
    ops = int(getattr(n, "max_ops", MAX_OPS) or MAX_OPS)

    def pace():
        """≤ ops cancels / orders in any second — close-all goes at the order manager's pace, never faster"""
        if stamps:
            stamps[-1] = now()                                    # the last one was answered only now: its second at the broker counts from here
        while True:
            t = now()
            stamps[:] = [x for x in stamps if t - x < 1.0]
            if len(stamps) < ops:
                stamps.append(t)
                return
            sleep(1.0 - (t - stamps[0]) + 0.01)

    def step(ok, text, **kw):
        steps.append({"ok": ok, "text": text})
        if log:
            log(ok, text, kw)

    try:
        # 1. every open order cancelled
        ords = open_orders(n)
        for o in ords:
            try:
                pace()
                n.cancel(o["oid"])
            except SessionExpired:
                raise
            except BrokerError as e:
                step(False, f"Cancel {o['tsym']} order {o['oid']}: {e}", oid=o["oid"])
        stuck = set()
        if ords:
            t0 = now()
            while True:
                left = {x["oid"] for x in open_orders(n)} & {o["oid"] for o in ords}
                if not left or now() - t0 > CANCEL_WAIT_S:
                    break
                sleep(0.5)
            for o in ords:
                if o["oid"] in left:
                    stuck.add(o["tsym"])
                    step(False, f"{o['tsym']}: order {o['oid']} could not be cancelled — no closing order is sent for {o['tsym']} beside it "
                                "(both could fill). Cancel it at the broker.")
            done = len(ords) - len(left)
            if done:
                step(True, f"Cancelled {done} open order{'s' if done != 1 else ''}")
        else:
            step(True, "No open orders at the broker")
        # 2. the positions, read again before every round
        refused, sent_any = {}, False
        for turn in range(2 * ROUNDS):
            # 2026-12-31: the sold ones first, the bought ones that cover them after that — sold back first, the broker wants the full margin of a naked
            # sold option and refuses. A bought one whose sold one cannot be closed stays (it limits its loss)
            rnd, every = turn // 2, positions(n)
            pos = [p for p in every if p["tsym"] not in stuck and refused.get(p["tsym"], 0) < 2 and (p["qty"] < 0) == (turn % 2 == 0)
                   and not (p["qty"] > 0 and any(x["qty"] < 0 and covers(p["tsym"], x["tsym"]) for x in every))]
            if not pos:
                if not every:
                    break
                continue
            placed = []
            for p in pos:
                side, q = ("S", p["qty"]) if p["qty"] > 0 else ("B", -p["qty"])
                if p["ltp"] is None or p["ltp"] <= 0:
                    step(False, f"{p['tsym']}: the broker gave no last price — not closed (close it at the broker)")
                    refused[p["tsym"]] = 2
                    continue
                b = BUFFERS[min(rnd, len(BUFFERS) - 1)] / 100
                px = round_tick(p["ltp"] * (1 - b) if side == "S" else p["ltp"] * (1 + b), p["tick"], up=side == "B")
                px = max(px, p["tick"])
                fz = (freeze_of(p["tsym"]) if freeze_of else None) or q
                c = Contract(exch=p["exch"], tsym=p["tsym"], tick=p["tick"])
                left_q = q
                while left_q > 0:
                    sl = min(left_q, int(fz))
                    try:
                        pace()
                        oid = n.place(c, side, sl, "LMT", px, product=p["prd"], tag=f"LENS-CLOSE-{int(now())}")
                        placed.append(oid)
                        sent_any = True
                        step(True, f"{'Sell' if side == 'S' else 'Buy'} {sl} {p['tsym']} at ₹{px:,.2f} (limit, {b * 100:g}% beyond the last price) — "
                                   f"order {oid}", oid=oid, tsym=p["tsym"], side=side, qty=sl, price=px)
                    except SessionExpired:
                        raise
                    except Rejected as e:
                        refused[p["tsym"]] = refused.get(p["tsym"], 0) + 1
                        step(False, f"{p['tsym']}: the broker refused the closing order — {e}", tsym=p["tsym"])
                        break
                    except (Network, BrokerError) as e:
                        step(False, f"{p['tsym']}: no answer for the closing order ({e}) — the next round reads the position again first")
                        break
                    left_q -= sl
            if not placed:
                continue
            t0 = now()
            while now() - t0 < WAIT_S:
                book = {o.oid: o for o in n.orders()}
                if all(book.get(x) is None or book[x].status != "open" for x in placed):
                    break
                sleep(0.5)
            book = {o.oid: o for o in n.orders()}
            for x in placed:
                o = book.get(x)
                if o is not None and o.status == "open":
                    try:
                        pace()
                        n.cancel(x)
                    except SessionExpired:
                        raise
                    except BrokerError:
                        pass
                elif o is not None and o.status == "rejected":
                    refused[o.tsym] = refused.get(o.tsym, 0) + 1
                    step(False, f"{o.tsym}: order {x} was rejected — {o.reason or 'no reason given'}")
            if any(book.get(x) is not None and book[x].status == "open" for x in placed):
                t1 = now()
                while now() - t1 < CANCEL_WAIT_S and any((o := {y.oid: y for y in n.orders()}.get(x)) is not None and o.status == "open" for x in placed):
                    sleep(0.5)
        if not sent_any and not positions(n):
            step(True, "No open positions at the broker")
    except SessionExpired as e:
        step(False, f"The broker's session ended ({e}) — sign in again (Brokers → Connect) and check the broker's positions")
    except BrokerError as e:
        step(False, f"The broker did not answer ({e}) — check its positions and orders yourself")
    # 3. what is still there
    try:
        left_p, left_o = positions(n), open_orders(n)
    except BrokerError as e:
        step(False, f"The broker's books could not be read at the end ({e}) — check them at the broker")
        return {"steps": steps, "positions": None, "orders": None, "ok": False}
    for p in left_p:
        sold = [x["tsym"] for x in left_p if x["qty"] < 0 and covers(p["tsym"], x["tsym"])] if p["qty"] > 0 else []
        if sold:
            step(False, f"{p['tsym']} is kept: it limits the loss of {sold[0]}, which is sold and could not be closed. Close that one at the broker first, then this one")
    if left_p:
        step(False, "Still open at the broker: " + ", ".join(f"{p['tsym']} {p['qty']:+d}" for p in left_p) + " — close it at the broker")
    else:
        step(True, "Every position at the broker is closed")
    if left_o:
        step(False, f"{len(left_o)} order{'s' if len(left_o) != 1 else ''} still working at the broker — cancel at the broker")
    return {"steps": steps, "positions": left_p, "orders": left_o, "ok": not left_p and not left_o}
