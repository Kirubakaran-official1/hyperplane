"""Lens Live — a Live deployment's orders (2026-12-11). The engine (paper.Deployment: the backtest's own code on the live day) decides; this
turns its decisions into orders through the account's Desk (orders.py), and the broker's fills back into the engine:

  · an entry decision → limit entries (buy legs first when "margin benefit" is on); a leg that fills → its stop loss (SL-LIMIT) and target
    (LIMIT) at the broker straight away, from the TRADED price (or the signal's, by the setting); a leg that does not fill → the trade is
    not taken: its filled legs are squared off ("square off if any entry fails") and the deployment holds new trades for the day;
  · the trailing stop the tick watcher moves → the stop order modified; the watcher sees the stop / target touched → at the broker: the
    broker's order does it (Lens chases it out if a stop-limit jumped over its limit); "Lens watches": an exit order now;
  · an exit decision (Exit when, an adjustment, a target, the end time, Stop) → the leg's stop / target cancelled, exit limits until out;
  · the broker's stop / target fill → the engine's tick events (the leg closes there in the replay), and the other order cancelled.
Quantities are the engine's (lots × the multiplier); the real quantity is what filled. Every order and status → live_orders."""
import ast
import asyncio
import itertools
import json
import time

from ..inbox import price as _price
from .brokers.base import Contract, covers
from .later import spawn, writer
from .orders import SHORT, Desk, freeze_units

# 2026-12-26 (the full audit): an exit Lens could not finish used to be given up for good — the broker's position book unreadable for two
# seconds, and the position stayed there until somebody looked. Now it is tried again by itself: {the kind of reason: (seconds between two
# rounds, the most rounds; None = as long as the session lasts — those rounds send no order, they only look)}. Each round reads the broker's
# position first and ends after exit_retries + 1 orders, so it can never become a stream; what is not here (a safety limit) is not repeated
AGAIN = {"unread": (15, None), "noprice": (20, None), "cancel": (20, None), "unfilled": (30, 6), "failed": (30, 6), "refused": (60, 3)}
SHORT_S = 300                   # a bought leg refused for margin is tried again after this long (or as soon as the sold leg it covers is out)
ENDING_S = 45                   # an intraday leg still held this long before the market closes goes out now (later no order is taken any more)
MAX_FAILED_ENTRIES = 5          # entries the broker refused in a day after which the deployment stops taking new trades for the day


def parse_ref(s):
    try:
        r = ast.literal_eval(s) if isinstance(s, str) else s
        return list(r) if r else None
    except (ValueError, SyntaxError):
        return None


class Exec:
    def __init__(self, dep, desk: Desk, pool, account):
        self.d, self.desk, self.pool, self.acc = dep, desk, pool, account
        self.s = dep.row.get("settings") or {}
        self.behind = set()     # bought legs whose exit waits right now for the sold leg they cover (_after_sold)
        self.real = {}          # (tno, k) → {"qty", "avg", "side", "key", "state": open | closed | failed}
        self.failed = set()     # trade numbers not taken
        self.voids = 0          # today's entries not taken that the deployment waited past (looking for its next entry: _wait_next)
        self.not_placed = 0     # today's trades not placed at the broker (shown on the run page; the Transactions tab keeps each one)
        self.col = "shoonya" if account["broker"] == "shoonya" else "flattrade"
        # the live quant's own product (owner 2026-12-21: NRML / MIS per live quant, default NRML; a positional quant is always NRML — clean_settings);
        # anything but a clear "MIS" goes NRML (a lower-case "nrml" once fell through to MIS)
        self.product = "I" if str(self.s.get("product") or "NRML").strip().upper() == "MIS" else "M"
        self.busy = set()
        self.w = writer(pool)   # everything stored goes in order, in the background (later.py)
        self.jobs = set()       # the order steps working now: the deployment is not rebuilt under them (working)
        self.cons = {}          # today's contracts looked up already
        self.pending = {}       # (tno, k) → an Event set when its entry is finished (an exit decided meanwhile waits for it)
        # 2026-12-26 (owner: "strengthen the live trading … what happens if I restart with a positional holding"): what is held at the broker is
        # kept in the database (live_deployments.held) at every change. The broker's order book holds TODAY's orders only — a position from an
        # earlier day is known from here
        h = dep.row.get("held") or {}
        if h.get("acc") not in (None, account["id"]):             # 2026-12-27: a record of ANOTHER account (its broker was changed: swap.py) says nothing
            h = {}                                                # about this one — never an exit here for what is held there
        self.held0 = h if h.get("day") == dep.today.isoformat() else {}
        self.unknown = bool(getattr(dep, "carry_in", None)) and (not self.held0 or bool(self.held0.get("unknown")))
        #                         (a trade held over the night with no record of what the broker holds: said once, never dropped)
        self._kept = None
        self.unread = False     # the broker's order book could not be read after a restart: nothing is decided until it is (ensure)
        self._first_failed = set()
        self._reading = False   # recover is at work this moment (on_step waits for it, ensure starts no second one)
        self._said_unread = False

    def key(self, tno, k):
        return f"{self.d.id}:{tno}:{k}"

    def go(self, coro):
        """an order step of its own (kept referenced, its error printed, counted in working())"""
        t = spawn(coro)
        jobs = self.__dict__.setdefault("jobs", set())
        jobs.add(t)
        t.add_done_callback(jobs.discard)
        return t

    def working(self):
        """is an entry / exit of this deployment on its way right now?"""
        return bool(self.__dict__.get("jobs")) or bool(self.busy) or any(not e.is_set() for e in self.pending.values()) or bool(getattr(self, "_ensuring", False))
        #      (_ensuring: a stop on its way for a leg held overnight — rebuilt under it, the new one placed a second stop: case 22051)

    def later(self, fn, alt=None):
        w = getattr(self, "w", None) or writer(self.pool)
        w.put(fn, alt)

    def alert(self, text):
        self.log("alert", {"text": text})
        from . import notify
        notify.send(f"{self.d.row.get('name') or 'Deployment'} #{self.d.id}{' (shadow)' if self.s.get('shadow') else ''}: {text}",
                    uid=self.d.row.get("user_id"))                # (the Inbox gets it from the order log — inbox.scan)
        self.d.alerts = (getattr(self.d, "alerts", []) + [text])[-20:]

    def log(self, kind, detail, tag=None, oid=None):
        row = (self.d.id, kind, tag, oid, json.dumps(detail, default=str))
        from . import hours
        q = f"INSERT INTO live_orders (day, account_id, dep_id, kind, tag, oid, detail) VALUES ('{hours.day()}', %s, %s, %s, %s, %s, %s::jsonb)"
        self.later(lambda c: c.execute(q, (self.acc["id"],) + row), lambda c: c.execute(q, (None,) + row))     # (the account removed: logged all the same)

    def event(self, kind, detail):
        """a row of the deployment's own log (live_events) — what a restart reads back"""
        row = (self.d.id, self.d.today, kind, json.dumps(detail, default=str))
        self.later(lambda c: c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, %s, %s::jsonb)", row))

    async def contract_now(self, ref, script=None):
        """contract() on a thread, kept for the day; the database asked three times"""
        at = (script, tuple(ref))
        cons = self.__dict__.setdefault("cons", {})
        for n in range(3):
            if at in cons:
                return cons[at], None
            try:
                got, why = await asyncio.to_thread(self.contract, ref, script)
                if got is not None:
                    cons[at] = got
                return got, why
            except Exception as e:                               # noqa: BLE001
                why = f"its contract could not be looked up ({type(e).__name__})"
                await asyncio.sleep(0.5 * (n + 1))
        return None, why

    def contract(self, ref, script=None):
        """the engine's contract → the broker's symbol from today's checked instrument map (None: not tradable — refused in words)"""
        from . import hours, instruments
        und = script or self.d.idx
        if hours.DELTA:
            return self._delta_contract(self.d.leg_inst(ref, script), f"{und} {ref}")
        with self.pool.connection() as c:
            if ref[0] == "opt":
                r = instruments.lookup(c, und, ref[1][:10], ref[3], float(ref[2]))
            else:
                r = instruments.lookup(c, und, str(ref[2])[:10], "FUT")
        if not r or not r.get(self.col):
            return None, f"{und} {ref} is not in today's instrument map for {self.acc['broker'].title()}"
        if not r["ok"]:
            return None, f"{und} {ref}: the brokers' lists disagree ({r['note']}) — not traded"
        # 2026-12-11 (owner: "the execution engine must work properly on all the segments"): Lens counts in its own lot (lot_sizes: one per
        # script — NFO / BFO the exchange lot, MCX rupees a point = Fyers' qtyMultiplier); the broker counts in the CONTRACT's lot (NFO / BFO:
        # the contract's own, which differs between expiries after a lot revision — SENSEX 20 / 25; MCX: Shoonya / Flattrade units — GOLD 1,
        # GOLDM 100). The order = the number of lots × the contract's broker lot, never Lens's quantity as it is (GOLD 1 lot would have been 100)
        blot = int(r["noren_lot"] or 0) if r["exch"] == "MCX" else int(r["lot"] or 0)
        with self.pool.connection() as c:
            e = c.execute("SELECT lot FROM lot_sizes WHERE idx = %s", (und,)).fetchone()
        if not e or not e["lot"] or not blot:
            return None, f"{und}: the lot size at Lens or at {self.acc['broker'].title()} is not known — not traded"
        mult = blot / int(e["lot"])
        return Contract(exch=r["exch"], tsym=r[self.col], lot=int(r["noren_lot"] or r["lot"]) if r["exch"] == "MCX" else int(r["lot"]),
                        tick=float(r["tick"] or 0.05), freeze=freeze_units(r), inst=self.d.leg_inst(ref, script), label=str(ref), mult=mult), None

    def _delta_contract(self, i, label):
        """Delta Exchange: a contract is a row of today's price list itself; Lens counts a lot in rupees a point, Delta in whole contracts"""
        x = self.d.hub.inst[i] if i is not None and self.acc["broker"] in ("delta", "paper") else None
        if x is None:
            return None, f"{label} cannot be traded on {self.acc['broker'].title()} now"
        return Contract(exch="DELTA", tsym=x["symbol"], lot=1, tick=float(x["tick"]), freeze=x.get("max"), inst=i, label=x["label"],
                        mult=1 / float(x["unit"])), None

    def leg(self, tno, k):
        run = getattr(self.d, "last_run", None)
        if run is None or tno not in run._trs or k >= len(run._trs[tno]["legs"]):
            return None
        return run._trs[tno]["legs"][k]

    def levels(self, L, fill):
        """the stop / target for the broker: from the traded price (the setting), on the contract's tick"""
        from ..engine.sim import on_tick
        if self.s.get("sltp_basis", "traded") != "traded" or not fill:
            return L["sl"], L["tp"]
        d, spec, tick = L["dir"], L["spec"], L.get("tick", 0.05)

        def dist(tg):
            if not tg:
                return None
            v = tg["value"]
            return fill * v / 100 if tg["unit"] == "pct" else v if tg["unit"] == "pts" else v / L["qty"]
        sl, tp = dist(spec.get("sl")), dist(spec.get("tp"))
        return (None if sl is None else on_tick(fill - d * sl, d, tick)), (None if tp is None else on_tick(fill + d * tp, -d, tick))

    # ── after a restart ──
    def contract_of(self, tsym):
        """a broker symbol → its contract (today's instrument map) and the hub's instrument for its live price"""
        from . import hours
        if hours.DELTA:
            i = next((x["i"] for x in self.d.hub.inst if x["symbol"] == tsym and x["kind"] != "INDEX"), None)
            return self._delta_contract(i, tsym)[0] or Contract(exch="DELTA", tsym=tsym, tick=0.0001)
        with self.pool.connection() as c:
            r = c.execute(f"SELECT * FROM live_instruments WHERE {self.col} = %s ORDER BY day DESC LIMIT 1", (tsym,)).fetchone()
        if not r:                                                # (in no list: its exchange by the quant's own market, never "NFO" for a commodity)
            return Contract(exch="MCX" if getattr(self.d, "mkt", "NSE") == "MCX" else "BFO" if self.d.idx in ("SENSEX", "BANKEX") else "NFO", tsym=tsym)
        hub = self.d.hub
        return Contract(exch=r["exch"], tsym=tsym, lot=int(r["noren_lot"] or r["lot"]) if r["exch"] == "MCX" else int(r["lot"]),
                        tick=float(r["tick"] or 0.05), freeze=freeze_units(r), inst=hub.by_fyers.get(r["fyers"]), label=r["fyers"] or tsym)

    def snapshot(self):
        """what this deployment holds at the broker now, as plain numbers"""
        out = []
        for (tno, k), r in sorted(self.real.items()):
            L = self.desk.legs.get(r["key"])
            if L is None or L.qty <= 0:
                continue
            out.append({"tno": tno, "k": k, "tsym": L.c.tsym, "side": L.side, "qty": int(L.qty), "avg": L.avg, "sl": L.sl_level, "tp": L.tp_level,
                        **({"unwound": True} if r.get("unwound") else {}), **({"want": r["want"]} if r.get("want") else {}),
                        **({"due": self._due(r, L)} if self._due(r, L) else {})})
        return out

    def _due(self, r, L):
        """why this leg is on its way out (its exit waits, works, or is tried again in a moment); None = it is not. 2026-12-31 (world case 30002494): only a
        waiting exit was kept — after a restart the bought legs went out at once, the sold ones they cover (their exit to be tried again) after them"""
        if getattr(L, "waits", None) or r.get("after"):
            return L.waits if getattr(L, "waits", None) else r["after"]
        if r["key"] in self.desk.waiting:
            return "exit"
        if r["state"] == "stuck" and r.get("again"):
            return r["again"]["why"]
        return r["going"] if r["state"] == "open" and r.get("going") else None

    def keep(self):
        """the snapshot → the database, when it changed (never while the order book is unread: an empty list would forget what is held)"""
        if not hasattr(self, "held0") or self.unread:
            return
        h = {"day": self.d.today.isoformat(), "start": self.held0.get("start") or [], "left": self.held0.get("left") or [], "legs": self.snapshot()}
        cut = {x.split(":", 1)[1]: L.cut for x, L in sorted(self.desk.legs.items()) if x.startswith(f"{self.d.id}:") and getattr(L, "cut", 0)}
        if cut:                                                   # closed by hand today (no order of Lens's shows it)
            h["cut"] = cut
        if self.unknown:
            h["unknown"] = True
        h["acc"] = self.acc["id"]
        s = json.dumps(h, default=str, sort_keys=True)
        if s == self._kept:
            return
        self._kept = s
        self.later(lambda c: c.execute("UPDATE live_deployments SET held = %s::jsonb WHERE id = %s AND coalesce(held->>'day', '') <= %s", (s, self.d.id, h["day"])))

    def held_now(self):
        """what this quant holds at its broker by Lens's count, for a change of the account (paper.move_account) → (the legs, {symbol: price now})"""
        if self.unread:                                           # (the order book not read since the restart: the stored record)
            return None, {}
        legs = self.snapshot()
        px = {}
        for x in legs:
            v = self.desk.ltp(self.desk.legs[self.key(x["tno"], x["k"])].c)
            if v:
                px[x["tsym"]] = float(v)
        return legs, px

    def release(self):
        """2026-12-27: the quant has moved to another account. Nothing is sent here for it any more; what it still holds here is the owner's to close.
        Its legs are forgotten but its stop / target go on resting and protect the position — Desk.sweep cancels them once it is gone"""
        pre = f"{self.d.id}:"
        out = self.desk.__dict__.setdefault("released", {})
        for key in [x for x in self.desk.legs if x.startswith(pre)]:
            L = self.desk.legs.pop(key)
            self.desk.waiting.pop(key, None)
            if L.qty > 0:
                out[L.c.tsym] = out.get(L.c.tsym, 0) + (L.qty if L.side == "B" else -L.qty)
        self.desk.forget(self.d.id)
        self.desk.users.discard(self.d.id)
        self.real, self.pending = {}, {}
        self.keep = lambda: None                                  # (its row belongs to the new account now)

    @staticmethod
    def _of_day(o, day):
        """is this order of `day`? (Noren's norentm "HH:MM:SS DD-MM-YYYY"; no time given → yes) — around midnight and before the broker's
        morning reset the order book still shows the day before, whose trade numbers mean other trades today"""
        t = str((getattr(o, "raw", None) or {}).get("norentm") or "")
        d = t.split(" ")[-1]
        return not (len(d) == 10 and d[2] == "-") or d == day.strftime("%d-%m-%Y")

    async def recover(self, failed=()):
        """what is held, read from the broker's order book (_recover). 2026-12-31 (world cases 30021770, 30021916, 20120586, 30010902): until the LAST leg is
        read, nothing is known. It was marked as read before the first one: a Stop in that half second sent the bought legs out before the sold ones,
        a new trade went in on top of one still held, a pair decided before the restart was sold without its bought leg"""
        self._reading = self.unread = True                        # (an error on the way leaves unread: ensure reads again)
        try:
            await self._recover(failed)
        finally:
            self._reading = False

    async def _recover(self, failed):
        """a restart (owner: "if the server restarts, every live quant must start again properly"): what this deployment holds at the broker,
        rebuilt from its own tagged orders in today's order book — the filled entries, the exits, the stop / target orders still resting
        (watched again); entry orders the restart interrupted are cancelled (the filled part is kept), an interrupted exit is finished.
        2026-12-26: + what it held when the day began (live_deployments.held: a position from an earlier day has no entry order today) less
        what today's orders closed; each such leg is checked against the broker's positions before anything is sent for it (ensure). An order
        book that cannot be read is NOT "nothing held": nothing is decided until it is read"""
        from .orders import Leg
        self.failed |= set(failed)
        self._first_failed |= set(failed)
        pre = f"{self.d.id}:"
        days = self.desk.__dict__.setdefault("dep_day", {})
        if days.get(self.d.id, self.d.today) != self.d.today:
            self.desk.new_day(self.d.id)
        days[self.d.id] = self.d.today
        # 2026-12-31 (world case 20102822): an exit that waited (signed out / on hold) for the copy of this quant before the rebuild woke up at the sign-in
        # beside this one's own: the same exit was sent twice. It is dropped here (its "due" is in the record: done again below); one that
        # already works is let finish first — the order book is read after it
        for key in [x for x in self.desk.waiting if x.startswith(pre)]:
            self.desk.waiting.pop(key)
        for _ in range(20):
            if not (at_work := any(L.busy for x, L in self.desk.legs.items() if x.startswith(pre))):
                break
            await asyncio.sleep(0.25)
        if at_work:
            return                                                # (still unread — looked at again in 2 seconds: ensure)
        read = await self.desk.refresh_all()
        for _ in range(2):
            if read or self.desk.blocked or not self.in_session():
                break
            await asyncio.sleep(1.0)
            read = await self.desk.refresh_all()
        if not read:
            if not self._said_unread:
                self._said_unread = True
                self.log("recover", {"unread": True})
                if self.in_session():
                    self.alert("After a restart the broker's order book could not be read — Lens does not know yet what is held and takes no "
                               "decision for this quant until it can (it keeps trying). Resting stop losses stay at the broker")
            return
        start = {(int(x["tno"]), int(x["k"])): x for x in self.held0.get("start") or []}
        last = {(int(x["tno"]), int(x["k"])): x for x in self.held0.get("legs") or []}      # (the latest levels known: a trailed stop)
        by = {}
        for o in list(self.desk.book.values()):
            if not self._of_day(o, self.d.today):
                continue
            parts = (o.tag or "").split(":")
            if not o.tag.startswith(pre) or len(parts) < 4 or not parts[1].isdigit() or not parts[2].isdigit():
                continue
            by.setdefault((int(parts[1]), int(parts[2])), []).append((parts[3], o))
        held, finish = [], []
        # a leg the database says is held whose orders the book does not show (a shadow account's private book is gone after a restart)
        for x in self.held0.get("legs") or []:
            at = (int(x["tno"]), int(x["k"]))
            if at not in start and not any(r.startswith("in") for r, _ in by.get(at, ())):
                start[at] = x
        if getattr(self.desk, "shadow", False) and not self.desk.b.pos:
            for x in start.values():
                self.desk.b.pos[x["tsym"]] = self.desk.b.pos.get(x["tsym"], 0) + (int(x["qty"]) if x["side"] == "B" else -int(x["qty"]))
        for at in start:
            by.setdefault(at, [])
        for (tno, k), xs in sorted(by.items()):
            x0 = start.get((tno, k))
            ins = [o for r, o in xs if r.startswith("in")]
            fixes = [o for r, o in xs if r.startswith("fix")]          # 2026-12-13: an over-close bought / sold back (orders._undo)
            outs = [o for r, o in xs if not r.startswith("in") and not r.startswith("fix")]
            for o in ins + [o for r, o in xs if r.startswith("out")]:
                if o.status == "open":                           # interrupted entries / exits: cancelled; an exit is done again below
                    await self.desk._cancel(o.oid)
            await self.desk._wait([o.oid for o in ins + outs if o.status == "open" and not o.tag.split(":")[3].startswith(("sl", "tp"))], 10)
            n_in = sum(self.desk.book[o.oid].filled for o in ins) + (int(x0["qty"]) if x0 else 0)
            gen = lambda r: int(r.rsplit(".r", 1)[1]) if ".r" in r and r.rsplit(".r", 1)[1].isdigit() else 0           # noqa: E731
            num = lambda r, w: int("".join(itertools.takewhile(str.isdigit, r[len(w):])) or 0)                         # noqa: E731
            top = max([gen(r) for r, _ in xs] or [0])
            if not n_in:
                if xs:                                           # nothing of it filled: its tags are used all the same (one tag is one order)
                    L = Leg(self.key(tno, k), await asyncio.to_thread(self.contract_of, xs[0][1].tsym), ins[0].side if ins else "B", self.product)
                    L.gen = top
                    self.desk.legs[L.key] = L
                continue
            n_out = sum(self.desk.book[o.oid].filled for o in outs) - sum(self.desk.book[o.oid].filled for o in fixes)
            # the price it was entered at: the LAST entry of this leg (a re-entry, a trade number used again) — not the average with the
            # finished ones before it, whose stop loss would then be a wrong one (2026-12-26)
            got = [(gen(r), self.desk.book[o.oid]) for r, o in xs if r.startswith("in") and self.desk.book[o.oid].filled]
            last_in = [o for g, o in got if g == max(x for x, _ in got)]
            avg = sum(o.filled * (o.avg or 0) for o in last_in) / sum(o.filled for o in last_in) if last_in else float(x0.get("avg") or 0)
            key = self.key(tno, k)
            tsym, side = (ins[0].tsym, ins[0].side) if ins else (x0["tsym"], x0["side"])
            L = Leg(key, await asyncio.to_thread(self.contract_of, tsym), side, self.product)
            L.cut = int((self.held0.get("cut") or {}).get(f"{tno}:{k}") or 0)
            L.qty, L.avg = max(0, n_in - n_out - L.cut), avg
            L.gen = top                                          # re-entries' tags
            L.prot_n = sum(1 for r, o in xs if r.startswith("sl") or r.startswith("tp"))   # a stop placed again gets new tags
            L.out_n = max([num(r, "out") + 1 for r, o in xs if r.startswith("out")] or [0])       # … and so does an exit, a close-back
            L.fix_n = max([num(r, "fix") + 1 for r, o in xs if r.startswith("fix")] or [0])
            L.sl = [o.oid for r, o in xs if r.startswith("sl") and self.desk.book[o.oid].status == "open"]
            L.tp = [o.oid for r, o in xs if r.startswith("tp") and self.desk.book[o.oid].status == "open"]
            if L.sl:
                L.sl_level = self.desk.book[L.sl[0]].trigger
            if L.tp:
                L.tp_level = self.desk.book[L.tp[0]].price
            for x in (last.get((tno, k)), x0):                   # its orders ended with the session: the last levels, not the first ones
                if x:
                    L.sl_level = L.sl_level if L.sl_level is not None else x.get("sl")
                    L.tp_level = L.tp_level if L.tp_level is not None else x.get("tp")
            self.desk.legs[key] = L
            self.desk.waiting.pop(key, None)                     # (an exit that waited for the deployment before this one: decided again)
            if L.qty <= 0 and outs and (tno, k) not in self.d_out():
                self.closed_meanwhile(tno, k, [self.desk.book[o.oid] for o in outs])
            self.real[(tno, k)] = {"qty": n_in, "avg": avg, "key": key, "state": "open" if L.qty > 0 else "closed",
                                   "side": "buy" if side == "B" else "sell", **({"check": True} if x0 and L.qty > 0 else {})}
            if (last.get((tno, k)) or {}).get("want"):
                self.real[(tno, k)]["want"] = last[(tno, k)]["want"]
            back = bool((last.get((tno, k)) or {}).get("unwound"))        # it was going out because its trade was not taken: finished now
            if back:
                self.real[(tno, k)]["unwound"] = True
            due = (last.get((tno, k)) or {}).get("due")          # its exit waited (the market closed / the account on hold): done now
            if due:
                self.real[(tno, k)]["due"] = due
            if L.qty > 0:
                held.append((f"trade {tno} leg {k + 1}: " if tno else "from an earlier day: ") + f"{L.qty} × {L.c.tsym}"
                            + (" (stop at the broker)" if L.sl else ""))
                # 2026-12-31 (world case 30010332): only an exit order of THIS entry is an interrupted one — the trade before it with the same number (not taken:
                # its number is used again) had its own, and after a restart the bought legs of the open trade were sent out
                if back or due or any(r.startswith("out") and gen(r) == top for r, o in xs):
                    finish.append((tno, k))
        self.recovered, self.unread, self._said_unread = True, False, False
        self.log("recover", {"held": held, "finish": [list(x) for x in finish]})
        self._drop_carry(start)
        self.keep()
        if held:
            self.alert("After a restart Lens found at the broker: " + "; ".join(held))
        for tno, k in finish:
            self.go(self.exit_leg(tno, k, self.real[(tno, k)].get("due") or "an exit interrupted by a restart"))

    def d_out(self):
        """the legs the engine already knows to be out (its log, the watcher's events)"""
        return ({(e[1], e[2]) for e in getattr(self.d, "seen", ()) if e[0] == "out"}
                | {at for at, v in getattr(self.d, "ticks", {}).items() if any(e[1] != 1 for e in v)})

    def closed_meanwhile(self, tno, k, outs):
        """2026-12-26: its stop loss / target filled at the broker while Lens was not running — the engine is told, with the time and the price it
        really went out at (before, the quant went on as if it still held: no new entry until its own exit, a wrong profit)"""
        last = max((o for o in outs if o.filled), key=lambda o: str((o.raw or {}).get("at") or (o.raw or {}).get("norentm") or ""), default=None)
        what = last.tag.split(":")[3][:2] if last is not None else ""
        if what not in ("sl", "tp"):
            return
        try:
            h, m = str((last.raw or {}).get("norentm") or "").split(" ")[0].split(":")[:2]
            from . import hours
            u = hours.place(self.d.mkt, int(h) * 60 + int(m)) if hours.DELTA else int(h) * 60 + int(m) - self.d.open_min
        except (ValueError, IndexError):
            u = None
        self.engine_out(tno, k, 2 if what == "sl" else 4, last.avg, u)

    def _drop_carry(self, start):
        """the engine still holds a trade over the night of which nothing was left at the broker (its stop filled in the session's last
        seconds, or its entry never filled): the quant is free for its next entry — kept, it would block it until the engine's own exit"""
        ci = getattr(self.d, "carry_in", None)
        if not ci or self.unknown or not self.held0 or any(at[0] == 0 for at in start) or any(e[1] == 0 for e in getattr(self.d, "seen", ())):
            return
        self.d.carry_in = None
        self.later(lambda c: c.execute("UPDATE live_deployments SET state = state || '{\"carry\": null, \"carry_in\": null}'::jsonb WHERE id = %s", (self.d.id,)))
        self.alert("The trade the quant held from an earlier day has nothing left at the broker (it was closed there, or never filled) — "
                   "it is over; the quant looks for its next entry")

    def in_session(self):
        """is its market trading now? (not one price today = a holiday: the position book then says nothing)"""
        from .hours import in_session
        return in_session(getattr(self.d, "mkt", "NSE")) and getattr(self.d, "ever_priced", lambda: True)()

    def holding(self):
        """does it still hold — or possibly hold — anything at the broker that Lens is still working on?"""
        return bool(getattr(self, "unread", False)) or any((r["state"] == "open" or r["state"] == "stuck" and r.get("again"))
                                                          and getattr(self.desk.legs.get(r["key"]), "qty", 0) > 0 for r in self.real.values())

    def engine_closed(self, tno, k):
        """has the engine closed this leg (by the end of the last minute it stepped)?"""
        run = getattr(self.d, "last_run", None)
        L = self.leg(tno, k)
        return L is not None and L.get("xg") is not None and L["xg"] <= (len(run.mk.days) - 1) * run.N + getattr(self.d, "last_t", 0) + 1

    async def tend(self):
        """every 2 s in the session (paper.commands), 2026-12-26 — what is held at the broker and what the quant wants are brought together again,
        whatever went wrong on the way:
          · an exit that could not be finished is tried again (AGAIN: bounded; the broker's position is read before every order);
          · a leg the quant closed more than 10 s ago that nobody is closing goes out (its exit was lost: an error, a restart, a rebuild);
          · a leg the desk counts as closed is closed here too;
          · an intraday leg still held 45 s before the market closes goes out while orders are still taken."""
        if self.unread or getattr(self, "recovered", False) or not self.in_session() or self.desk.blocked:
            return
        now = time.monotonic()
        ending = self.ending()
        for (tno, k), r in list(self.real.items()):
            L, ev = self.desk.legs.get(r["key"]), self.pending.get((tno, k))
            if L is not None and L.qty > 0 and r["key"] in self.desk.waiting and not L.busy and self.desk.takes(L.c.exch):
                self.go(self.desk.waiting.pop(r["key"])())       # it waited for the open: out now
                continue
            if L is None or L.dead or L.busy or L.entering or (tno, k) in self.busy or r.get("check") or r["state"] == "closed" \
                    or r["key"] in self.desk.waiting or ev is not None and not ev.is_set():
                continue
            if L.qty <= 0:
                r["state"], r["exit"] = "closed", r.get("exit") or L.exit_avg
                self.keep()
                continue
            if r.get("after"):                                   # a bought leg that waited for the sold leg it covers: out as soon as that one is
                if (tno, k) not in self.behind and not self._sold_first(tno, k) and (not r.get("short") or now >= r["short"] or not self.desk.covered(L)):
                    self.go(self.exit_leg(tno, k, r["after"]))
                continue
            if r["state"] == "stuck":
                a = r.get("again")
                g = r.get("gave_up")
                if not a and g and getattr(self.desk, "resumes", 0) > g["resumes"]:
                    # 2026-12-26 (case 53800): the exit was refused until Lens stopped the account; the owner pressed Resume orders — and the
                    # position stayed there, nobody closing it. Resume = try again (the position is read first, the rounds are bounded)
                    r["gave_up"], r["rounds"] = None, {}
                    a = r["again"] = {"at": now, "n": 1, "why": g["why"]}
                if a and now >= a["at"]:
                    r["state"], L.stuck = "open", None
                    self.go(self.exit_leg(tno, k, a["why"], a["n"]))
                continue
            if ending and not r.get("ended") and (not self.d.s["options"].get("positional") or self.last_day(tno, k)):
                r["ended"] = True
                self.go(self.exit_leg(tno, k, "the market is about to close"))
            elif self.engine_closed(tno, k):
                if now - r.setdefault("late", now) > 10:
                    r.pop("late")
                    self.go(self.exit_leg(tno, k, (self.leg(tno, k) or {}).get("reason") or "exit"))

    def ending(self):
        """is this the last moment of the session (ENDING_S)?"""
        from . import hours
        return 0 < hours.left(getattr(self.d, "mkt", "NSE")) <= ENDING_S

    def last_day(self, tno, k):
        """does this leg's contract expire today? (an option held over its expiry cannot be sold any more)"""
        ref = (self.leg(tno, k) or {}).get("ref") or []
        e = str(ref[1])[:10] if ref and ref[0] == "opt" else str(ref[2])[:10] if len(ref) > 2 else ""
        return bool(e) and e <= self.d.today.isoformat()

    async def ensure(self):
        """every 2 s in the session (paper.commands), 2026-12-26: a leg known from the database — held from an earlier day — is compared with
        the broker's positions; what is really held gets its stop again (DAY orders ended with yesterday's session) or, with the price already
        past the stop (a gap), goes out at once. Waits while the account is signed out / on hold, and does it as soon as orders may go"""
        if getattr(self, "_ensuring", False) or getattr(self, "_reading", False) or not self.in_session() or not getattr(self.desk, "ready", True):
            return
        self._ensuring = True
        try:
            if self.unread:
                await self.recover(self._first_failed)
                if self.unread:
                    return
            for x in self.held0.pop("left", None) or []:           # yesterday's legs no trade of the quant owns any more (an exit that failed)
                self.alert(f"{x['qty']} × {x['tsym']} was still counted as held at the end of an earlier day, and no open trade owns it — Lens "
                           "does nothing with it: check the broker and close it there if it is still open")
            for (tno, k), r in list(self.real.items()):
                if not r.get("check") or r["state"] != "open" or (tno, k) in self.busy or r["key"] in self.desk.waiting:
                    continue
                L = self.desk.legs.get(r["key"])
                if L is None or L.qty <= 0:
                    r.pop("check", None)
                    continue
                if self.desk.blocked:
                    if not r.get("told"):
                        r["told"] = True
                        self.alert(f"{L.c.tsym} is held from an earlier day and has NO stop at the broker yet — {self.desk.blocked}. Lens places "
                                   "it as soon as orders can go out")
                    continue
                got = (await self.desk.reconcile({})).get("got")     # (read without Desk.held: a session not renewed yet is no reason to
                # (stop the account) · 2026-12-26 (case 302): with the other quants' legs the other way added back — one that sold the same contract
                # made the account's net smaller, and this quant went on with a part of its position, or counted it as closed
                mine = getattr(self.desk, "_mine", None)
                have = None if got is None else mine(got, L) if mine else int(got.get(L.c.tsym, 0)) * (1 if L.side == "B" else -1)
                if not r.get("check") or r["state"] != "open" or (tno, k) in self.busy:
                    continue                                     # (its exit took over while the positions were read: no stop beside it)
                if have is None:
                    r["unread"] = r.get("unread", 0) + 1
                    if r["unread"] == 5:
                        self.alert(f"{L.c.tsym} is held from an earlier day, but the broker's positions cannot be read — no stop is placed "
                                   "until they can. Check the broker")
                    continue
                if have <= 0:                                    # read again before it is believed (a position book still being prepared)
                    r["zero"] = r.get("zero", 0) + 1
                    if r["zero"] < 5:
                        continue
                    for oid in list(L.sl + L.tp):                 # its stop placed earlier today would open a new position (cases 21745, 22207)
                        await self.desk._cancel(oid)
                    L.cut, L.sl, L.tp = getattr(L, "cut", 0) + L.qty, [], []
                    L.qty, r["state"] = 0, "closed"
                    r.pop("check", None)
                    self.event("closed_by_hand", {"tno": tno, "k": k, "key": r["key"]})
                    self.alert(f"{L.c.tsym}, held from an earlier day, is not at the broker any more — counted as closed, nothing is sent")
                    if not any(t == 0 and x["state"] == "open" for (t, _), x in self.real.items()):
                        self._drop_carry(())
                    continue
                if have < L.qty:
                    self.alert(f"{L.c.tsym}: {L.qty} were held from an earlier day, the broker has {have} — Lens goes on with {have}")
                    L.cut = getattr(L, "cut", 0) + L.qty - have
                    L.qty = have
                    if L.sl or L.tp:
                        await self.desk._trim(L)
                r.pop("check", None)
                if r.get("due"):                                  # (its exit goes out now: no stop on top)
                    continue
                sl, tp = L.sl_level, L.tp_level
                px, d = self.desk.ltp(L.c), 1 if L.side == "B" else -1
                if sl is not None and px and d * (px - sl) <= 0 and not self.desk.protected(r["key"])[0]:
                    # opened past the stop: a stop order would be refused — out now
                    await self.exit_leg(tno, k, "stop loss (the price opened past it)")
                    if r["state"] == "closed" and r.get("exit") and not any(e[1] in (2, 4) for e in self.d.ticks.get((tno, k), ())):
                        self.engine_out(tno, k, 2, r["exit"])
                elif self.s.get("sl_at_broker", True) and (sl is not None or tp is not None):
                    await self.desk.protect(r["key"], sl, tp, self.s)
            self.keep()
        finally:
            self._ensuring = False

    async def settle(self, t):
        """the first step after a restart: the engine and the broker agree — a leg the engine has closed meanwhile goes out, a held leg
        without its stop order at the broker gets it again, a decided entry with no order at the broker is a trade not taken"""
        self.recovered = False
        run = getattr(self.d, "last_run", None)
        if run is None:
            return
        D, outs = (len(run.mk.days) - 1) * run.N, []
        for tno, tr in list(run._trs.items()):                     # copies: the awaits below let a step add trades / legs
            for k, L in enumerate(list(tr["legs"])):
                if L["eg"] >= D + t + 1:                          # (decided in this very step: its order goes out right after)
                    continue
                r = self.real.get((tno, k))
                closed = L["xg"] is not None and L["xg"] <= D + t + 1
                if r is None:
                    if L["eg"] < D and any(t == tno for t, _ in self.real):
                        continue                                  # (another leg of it is held: this one was closed there, or never filled)
                    if not closed and L["eg"] < D and tno not in self.failed:
                        self.failed.add(tno)
                        self.alert(f"The quant holds a trade from an earlier day ({L.get('desc')}), but Lens has no record of it at the broker — "
                                   "nothing is sent for it: check the broker")
                    if not closed and tno not in self.failed and L["eg"] >= D:
                        self.failed.add(tno)
                        self.alert(f"Trade {tno} leg {k + 1} was decided but has no order at the broker (a restart) — not taken")
                    continue
                if r["state"] != "open" or (tno, k) in self.busy:
                    continue
                if closed:                                        # (all together below: the sold legs first)
                    outs.append(("out", tno, k, 0, 0, L.get("reason") or "exit (after a restart)"))
                elif r.get("check"):                              # held from an earlier day: ensure compares it with the broker first
                    continue
                elif self.s.get("sl_at_broker", True) and not any(self.desk.protected(r["key"])):
                    DL = self.desk.legs.get(r["key"])
                    have = await self.desk.held(DL) if DL else None
                    if DL and have is not None and have < DL.qty and not DL.busy:          # closed (partly) by hand while Lens was down: never a stop for
                        DL.cut = getattr(DL, "cut", 0) + DL.qty - max(0, have)
                        DL.qty = max(0, have)                              # more than the account holds — it could open a short
                        if DL.qty == 0:
                            r["state"] = "closed"
                            self.alert(f"Trade {tno} leg {k + 1}: closed at the broker while Lens was restarting — not sent again")
                            continue
                    sl, tp = self.levels(L, r["avg"])
                    if L.get("trails") or any(e[1] == 1 for e in self.d.ticks.get((tno, k), ())):     # (trailed today, or on an earlier day)
                        sl = L["sl"]
                    await self.desk.protect(r["key"], sl, tp, self.s)
        await self.exit_legs(outs)

    async def on_step(self, st):
        """after a step: its new decisions → orders"""
        for _ in range(20):                                       # (being read this moment: a second or two — then settle, then this step's own orders)
            if not getattr(self, "_reading", False):
                break
            await asyncio.sleep(0.25)
        if getattr(self, "unread", False):                        # what is held is not known yet: settle does it all once the book is read
            return
        if getattr(self, "recovered", False):
            await self.settle(st.get("minute", 0))
        new = [tuple(e) for e in st.get("new") or []]
        ins = [e for e in new if e[0] == "in" and e[1] not in self.failed]
        outs = [e for e in new if e[0] == "out"]
        # 2026-12-31 (world case 20000163): the day's max loss (or Stop) closed the whole trade in the very step a stopped-out leg entered again — the bought
        # legs went out, then the sold one was sold once more, alone. A leg whose exit is decided in the same step is never entered
        # … nor one the engine has closed already (world case 30010902: a pair decided just before a restart, its sold leg closed by you in Lens meanwhile —
        # that exit was logged before, so only the entry was new: the sold leg went out alone)
        gone = {(e[1], e[2]) for e in ins} & ({(e[1], e[2]) for e in outs} | {(e[1], e[2]) for e in ins if self.engine_closed(e[1], e[2])})
        if gone:
            ins, outs = [e for e in ins if (e[1], e[2]) not in gone], [e for e in outs if (e[1], e[2]) not in gone]
            for tno in {t for t, _ in gone}:
                if not any(e[1] == tno for e in ins) and not any(t2 == tno for t2, _ in self.real):
                    self.failed.add(tno)
                    self.alert(f"Trade {tno} was not taken: its exit was decided before its orders could go out")
        for e in ins:                                            # (an exit of the same step waits for its own entry)
            self.pending[(e[1], e[2])] = asyncio.Event()
        # 2026-12-26: the exits first, the legs of a trade together (the sold ones before the bought ones: their margin). Before, an exit waited until
        # the entries of the same step were done (up to minutes), and the second leg until the first was out
        out = self.go(self.exit_legs(outs)) if outs else None
        if out is not None and ins:
            await asyncio.wait({out}, timeout=3.0)
        try:
            for tno in sorted({e[1] for e in ins}):
                legs = [e for e in ins if e[1] == tno]
                if self.s.get("margin_seq", True):               # buy legs first: the sold legs then need less margin
                    legs.sort(key=lambda e: 0 if e[5] == "buy" else 1)
                await self.enter_trade(tno, legs)
        finally:
            for e in ins:
                self.pending[(e[1], e[2])].set()
        if out is not None:
            await asyncio.wait({out})
        self.keep()

    def _sold_first(self, tno, k):
        """the sold legs of this trade that are on their way out (or could not be closed yet) and need this bought leg as their cover"""
        me, out = self.desk.legs.get(self.real[(tno, k)]["key"]) if (tno, k) in self.real else None, []
        if me is None or getattr(me, "side", None) != "B":
            return out
        # 2026-12-31 (world case 30102788): between a restart and the first step the engine has not run yet — the day's log says which legs are out for it (a
        # sold leg whose stop was touched just before the restart: its cover was sent out first)
        logged = self.d_out() if getattr(self, "recovered", False) else ()
        for (t2, k2), r in self.real.items():
            L = self.desk.legs.get(r["key"])
            if t2 == tno and L is not None and L.side == "S" and L.qty > 0 and not L.dead and r["state"] != "closed" and covers(me.c.tsym, L.c.tsym) \
                    and (r.get("going") or r["state"] == "stuck" or (t2, k2) in self.busy or L.waits or self.engine_closed(t2, k2) or (t2, k2) in logged):
                out.append(L)
        return out

    async def _after_sold(self, tno, k, why):
        """owner 2026-12-31 ("buy after selling to reduce the margin"; world cases 20000046, 20000086, 20000099): sold back before the sold leg it covers is out,
        a bought leg leaves that one naked — the broker then wants several times the money and refuses the order, and with the money there the account
        carries an uncovered sold option. Whatever sends the legs out (Stop, square off, the close, a restart, an entry that failed), the bought one goes
        after the sold one. → True: not now (tend sends it as soon as the sold leg is out)"""
        if (tno, k) in self.behind:
            return True
        self.behind.add((tno, k))
        try:
            await asyncio.sleep(0)                                 # (the legs sent out in the same moment have all said so)
            for _ in range(80):
                if not self._sold_first(tno, k):
                    for x in ("after", "short"):
                        self.real.get((tno, k), {}).pop(x, None)
                    return False
                await asyncio.sleep(0.25)
        finally:
            self.behind.discard((tno, k))
        r, left = self.real.get((tno, k)), self._sold_first(tno, k)
        if r is None or not left:
            return False
        if not r.get("after"):
            self.alert(f"Trade {tno} leg {k + 1}: the bought leg stays for now — it covers {left[0].qty} × {left[0].c.tsym}, which is sold and not closed yet. Lens closes it "
                       "right after that one. Check the broker if the sold leg stays open")
        r["after"] = why
        self.keep()
        return True

    def _cover_part(self, tno, tsym):
        """the bought legs that cover this sold one filled only partly → the part of it that is covered (1 = all)"""
        part = 1.0
        for (t2, _), r in self.real.items():
            L = self.desk.legs.get(r["key"])
            if t2 == tno and r.get("want") and L is not None and L.side == "B" and L.qty > 0 and covers(L.c.tsym, tsym):
                part = min(part, r["qty"] / r["want"])
        return part

    async def exit_legs(self, outs):
        sold = [e for e in outs if (self.real.get((e[1], e[2])) or {}).get("side") == "sell"]
        for es in (sold, [e for e in outs if e not in sold]):
            if es:
                await asyncio.gather(*(self.exit_leg(e[1], e[2], e[5]) for e in es))

    async def enter_trade(self, tno, legs):
        for e in legs:
            if (tno, e[2]) not in self.pending or self.pending[(tno, e[2])].is_set():      # (a trade number used again: its own new wait)
                self.pending[(tno, e[2])] = asyncio.Event()
        try:
            await self._enter_trade(tno, legs)
        finally:
            for e in legs:
                self.pending[(tno, e[2])].set()

    async def _enter_trade(self, tno, legs):
        done = []
        first = not any(t2 == tno for t2, _ in self.real)         # the trade's own entry (not an adjustment's new leg or a re-entry)
        if first and await self._still_held(tno, int(legs[0][3])):
            return
        for e in legs:
            _, _, k, _, ref_s, action, qty, _px = e[:8]
            if getattr(self, "_squaring", False):                 # 2026-12-31: Stop was pressed while the legs were going out — the others are not sent
                self.failed.add(tno)
                self.alert(f"Trade {tno}: Stop was pressed while its legs were going out — {len(legs) - legs.index(e)} of {len(legs)} not sent"
                           + (", the ones that filled are closed" if done else ""))
                return
            ref = parse_ref(ref_s)
            L = self.leg(tno, k)
            c, why = await self.contract_now(ref, (L or {}).get("script")) if ref else (None, "no contract")
            why2, by_desk = why, False
            if c is None:
                self.alert(f"Trade {tno} leg {k + 1}: {why}")
                n = 0
            elif abs(float(qty) * c.mult - round(float(qty) * c.mult)) > 1e-6 or round(float(qty) * c.mult) % max(1, c.lot):
                self.alert(f"Trade {tno} leg {k + 1}: {qty} at Lens is not whole lots of {c.tsym} at the broker (lot {c.lot}) — not sent")
                n = 0
            elif not first and (old := await self._old_leg(tno, k, c.tsym)):
                why2, n = f"{old} of the leg it follows is still held at the broker, and Lens never opens a second position on top", 0
                self.alert(f"Trade {tno} leg {k + 1}: not sent — {why2}")
            else:
                key = self.key(tno, k)
                bq = int(round(float(qty) * c.mult))                 # the broker's quantity (NSE: the same number)
                by_desk, part = True, 1.0 if action == "buy" else self._cover_part(tno, c.tsym)
                if part < 1:                                      # 2026-12-31: the bought leg filled only partly — never more sold than it covers
                    full, bq = bq, int(bq * part / max(1, c.lot) + 1e-9) * max(1, c.lot)
                    self.alert(f"Trade {tno} leg {k + 1}: only {bq} of {full} × {c.tsym} are sold — the bought leg that covers it did not fill completely")
                n, avg, why2 = await self.desk.enter(key, c, "B" if action == "buy" else "S", bq, self.s, self.product) if bq > 0 else \
                    (0, None, "the bought leg that covers it filled less than one lot")
                if n:
                    self.real[(tno, k)] = {"qty": n, "avg": avg, "key": key, "state": "open", "side": action}
                    if n < bq:
                        self.real[(tno, k)]["want"] = bq
                        self.alert(f"Trade {tno} leg {k + 1}: {why2} — Lens holds the {n} that filled")
                    self.keep()
                    if self.s.get("sl_at_broker", True) and L is not None:
                        sl, tp = self.levels(L, avg)
                        await self.desk.protect(key, sl, tp, self.s)
                        self.keep()
                    await self._watch_now()
                    done.append((k, key))
                else:
                    self.alert(f"Trade {tno} leg {k + 1}: not filled — {why2}")
            if not n:
                self.failed.add(tno)
                self.not_placed = getattr(self, "not_placed", 0) + 1
                if self.s.get("squareoff_on_fail", True):
                    done.sort(key=lambda x: self.real[(tno, x[0])]["side"] != "sell")        # (the sold ones first: the bought ones cover them)
                    for k2, _ in done:                           # the trade is not taken: what filled goes out again — like any exit (2026-12-26,
                        self.real[(tno, k2)]["unwound"] = True   # cases 20239, 21371: refused / on hold it was given up for good). unwound: the
                        self.keep()                              # run page says why it went out, and a restart finishes it
                        await self.exit_leg(tno, k2, "an entry leg failed", inside=True)
                no = self._wait_next(tno, int(e[3]), first, by_desk, done)
                if no is None:                                   # 2026-12-15 (owner): not stopped for the day — the next entry from the next minute
                    self._void(tno, int(e[3]), why2)
                    self.alert(f"Trade {tno} was not taken" + (" — the legs that filled were squared off" if done else "")
                               + ". Lens looks for the next entry from the next minute")
                    return
                self.event("live_failed", {"tno": tno, "t": getattr(self.d, "last_t", 0), "why": no})
                if self.s.get("squareoff_on_fail", True):
                    self.alert(f"Trade {tno} was not taken" + (" — the legs that filled were squared off" if done else "")
                               + f"; no new trades today ({no})")
                else:
                    self.alert(f"Trade {tno}: a leg failed — the others are kept (the setting); no new trades today")
                if self.d.day_stop is None:                      # no new trades today (from this minute)
                    self.d.day_stop = getattr(self.d, "last_t", 0)
                    self.d.day_stop_why = f"No new trades today: trade {tno} was not taken ({no})"
                return

    async def _old_leg(self, tno, k, tsym):
        """2026-12-30 (world cases 10000300, 10000460, 10000714): a leg stopped out enters again (or an adjustment buys the same contract) while the old one is
        still going out at the broker — the price jumped past its stop's limit, few buyers, a refusal: the account held twice the quant's quantity. As for a
        new trade (_still_held): the old one gets 20 seconds. → what is still held of it ("" = nothing: enter)"""
        no = (self.leg(tno, k) or {}).get("no")

        def left():
            for (t2, k2), r in self.real.items():
                L = self.desk.legs.get(r["key"])
                if t2 == tno and k2 != k and L is not None and L.qty > 0 and (L.c.tsym == tsym or no is not None and (self.leg(t2, k2) or {}).get("no") == no) \
                        and (r["state"] == "stuck" or (t2, k2) in self.busy or L.waits or self.engine_closed(t2, k2)):
                    return f"{L.qty} × {L.c.tsym}"
            return ""
        for _ in range(80):
            if not left():
                return ""
            await asyncio.sleep(0.25)
        return left()

    async def _still_held(self, tno, em):
        """2026-12-26 (the audit, case 46): an earlier trade of this quant is over for the engine but not at the broker (its exit still works, waits
        for a sign-in, was refused …) — a new trade on top would hold twice what the quant asks for. Its exit gets 20 seconds; still held → this
        entry is not taken, the quant looks for its next one (→ True)"""
        def left():
            out = []
            for (t2, k2), r in self.real.items():
                L = self.desk.legs.get(r["key"])
                if t2 != tno and L is not None and L.qty > 0 and (r["state"] == "stuck" or (t2, k2) in self.busy or L.waits or r.get("due") or r.get("after") or self.engine_closed(t2, k2)):
                    out.append(f"{L.qty} × {L.c.tsym}")
            return out
        for _ in range(40):
            if not left():
                return False
            await asyncio.sleep(0.5)
        what = ", ".join(left())
        if not what:
            return False
        if getattr(self, "_told_held", None) != what:
            self._told_held = what
            over = any(r["state"] == "stuck" and not r.get("again") and getattr(self.desk.legs.get(r["key"]), "qty", 0) > 0
                       for (t2, _), r in self.real.items() if t2 != tno)
            self.alert(f"Trade {tno} was not taken: {what} of an earlier trade is still held at the broker, and Lens never opens a second position on top. "
                       + ("Lens could not close the earlier one and is not trying any more: check the broker and close it there"
                          if over else "Lens goes on closing the earlier one") + "; the quant looks for its next entry after that")
        run = getattr(self.d, "last_run", None)
        if run is not None and tno in run._trs:
            self._void(tno, em, f"{what} of an earlier trade is still held", count=False)
        else:
            self.failed.add(tno)
        return True

    async def _watch_now(self):
        """the leg that just filled is watched from now (paper.Deployment.arm_filled)"""
        arm = getattr(self.d, "arm_filled", None)
        for _ in range(20 if arm else 0):
            rows = arm()
            if rows is not None:
                for kind, det in rows:
                    self.event(kind, det)
                await self.on_ticks(rows)
                return
            await asyncio.sleep(0.25)

    def _wait_next(self, tno, em, first, by_desk, done):
        """2026-12-15 (owner, his live CRUDEOILM at Shoonya: three entries refused for margin, then "no new trades today"): "if the live entry
        failed, don't stop the trade for the day — wait for any entry condition from the next minutes". → None when the deployment just looks
        for its next entry (the signal minute is dropped: _void), else why it takes no new trades today. Waits only when nothing of the trade
        is held or in doubt at the broker, the failed legs were the trade's own entry, no later trade exists, and fewer than
        MAX_FAILED_ENTRIES entries failed today. A day's max loss still stops the day (paper._finish)."""
        if not self.s.get("squareoff_on_fail", True):
            return "its other legs are kept (the setting)"
        if any((self.real.get((tno, k2)) or {}).get("state") == "stuck" for k2, _ in done):
            return "a leg of it is still held at the broker — check the broker"
        if not first:
            return "an adjustment or re-entry leg of it was not filled"
        if not by_desk:
            return "its contract could not be sent"
        if self.desk.blocked:
            return "Lens stopped sending orders for this account"
        if self.voids >= MAX_FAILED_ENTRIES:
            return f"{MAX_FAILED_ENTRIES} entries were not taken today"
        run = getattr(self.d, "last_run", None)
        tr = run._trs.get(tno) if run is not None else None
        if tr is None or any(L.get("carried") for L in tr["legs"]) or any(x > tno for x in run._trs):
            return "another trade is open beside it"
        if min(L["eg"] for L in tr["legs"]) != (len(run.mk.days) - 1) * run.N + em:
            return "an adjustment or re-entry leg of it was not filled"
        keys = {self.key(tno, k) for k in range(len(tr["legs"]))}
        lost = {k for k, _ in self.desk.lost.values()} | {v[0] for v in self.desk.adopt.values()}
        if keys & lost or any((self.desk.legs.get(x) is not None and (self.desk.legs[x].qty > 0 or self.desk.legs[x].doubt)) for x in keys):
            return "Lens is not sure what the account holds for it — check the broker"
        return None

    def _void(self, tno, em, why, count=True):
        """the trade not taken is dropped from today's replay: its signal minute (em - 1) no longer enters its case (paper.apply_voids, at the
        next step) — the deployment looks for its next entry from the next minute. Its trade number is free again (the next trade gets it)."""
        from .hours import DELTA, now_ist
        n = now_ist()
        upto = n.hour * 60 + n.minute - self.d.open_min
        upto = upto % 1440 if DELTA else upto
        ci = self.d.last_run._trs[tno].get("ci")
        self.voids += int(count)
        self.failed.discard(tno)
        for x in [x for x in self.real if x[0] == tno]:
            del self.real[x]
        if getattr(self.d, "void_q", None) is None:
            self.d.void_q = []
        self.d.void_q.append((em - 1, ci, tno, upto))
        self.event("live_failed", {"tno": tno, "t": em - 1, "void": True, "case": ci, "upto": upto, "why": why})

    async def exit_leg(self, tno, k, why, again=0, inside=False):
        """one leg out at the broker (again = the rounds made before: tend; inside = called by its own trade's entry: nothing to wait for)"""
        ev = None if inside else self.pending.get((tno, k))
        if ev is not None and not ev.is_set():                    # its entry is still working: the exit follows it
            try:
                await asyncio.wait_for(ev.wait(), 600)
            except asyncio.TimeoutError:                         # (never for ever: what is held goes out all the same)
                pass
        r = self.real.get((tno, k))
        if r and r["state"] == "open":
            r["going"] = why
            self.keep()
            if r.get("side") == "buy" and await self._after_sold(tno, k, why):
                return
        for _ in range(24):                                       # held from an earlier day: first compared with the broker (ensure, ≤ 12 s)
            if not r or not r.get("check") or r["state"] != "open" or self.desk.blocked or not self.in_session():
                break
            await asyncio.sleep(0.5)
        if not r or r["state"] != "open" or (tno, k) in self.busy:
            return
        self.busy.add((tno, k))
        try:
            if not again:
                r["rounds"] = {}
            rounds = r.setdefault("rounds", {})                   # {the kind of reason: how many rounds ended with it}
            n, avg = await self.desk.exit(r["key"], self.s, why, again=again, more=True,
                                          wide=sum(x for q, x in rounds.items() if AGAIN[q][1] is not None))
            L = self.desk.legs.get(r["key"])
            if L is not None and L.qty > 0 and getattr(L, "waits", None):
                # the account is on hold / signed out: nothing was touched (the stop rests) — the exit is done again on Resume
                self.desk.waiting[r["key"]] = lambda: self.exit_leg(tno, k, why)
                self.event("exit_waits", {"tno": tno, "k": k, "key": r["key"], "why": why, "left": L.qty})
            elif L is not None and L.qty > 0 and not L.dead and L.kind == "refused" and L.side == "B" and SHORT.search(L.stuck or "") and self.desk.covered(L):
                # 2026-12-31 (world cases 20000066, 20000193): the quant itself closes the bought leg while the sold one it covers stays — the broker refuses it
                # for margin. That was tried three times, stopped the whole account (3 refusals in a row), and nobody closed the leg afterwards. Now it
                # waits until the sold one is out (or five minutes: money added meanwhile)
                if not r.get("after"):
                    self.alert(f"Trade {tno} leg {k + 1}: the broker does not take the exit of {L.qty} × {L.c.tsym} for margin while the leg it covers is sold — "
                               "Lens closes it as soon as that one is out")
                L.stuck, r["after"], r["short"] = None, why, time.monotonic() + SHORT_S
            elif L is not None and L.qty > 0:
                # 2026-12-14: Lens stopped trying (closed by hand, refused, a safety limit …) — never tried again by a later step or tick
                # 2026-12-26: … unless the reason is one that passes (AGAIN): then tend tries again, a bounded number of times
                # (case 53800: each kind has its own count — two rounds waiting for a cancel used up the three of a refused exit)
                kind = getattr(L, "kind", None)
                wait, most = AGAIN.get(kind) or (0, 0)
                n2 = again + 1
                if wait:
                    rounds[kind] = rounds.get(kind, 0) + 1
                r["state"], r["exit"] = "stuck", avg
                r.pop("check", None)                             # (case 54987: ensure looks after open legs only, tend skipped one still to be compared —
                # nobody closed it. The exit reads the position itself before every order)
                r["again"] = {"at": time.monotonic() + wait, "n": n2, "why": why} if wait and (most is None or rounds[kind] < most) and not L.dead else None
                # given up: the owner's Resume orders gives it a fresh, equally bounded set of rounds (tend)
                r["gave_up"] = {"resumes": getattr(self.desk, "resumes", 0), "why": why} if wait and not r["again"] and not L.dead else None
                self.event("exit_stopped", {"tno": tno, "k": k, "key": r["key"], "why": L.stuck, "left": L.qty, "again": bool(r["again"])})
                if again and not r["again"]:
                    self.alert(f"Trade {tno} leg {k + 1}: {L.qty} × {L.c.tsym} could not be closed after {n2} rounds ({L.stuck}) — Lens stops trying now. "
                               "Check the broker and close it there")
            else:
                r["state"], r["exit"] = "closed", avg
                r.pop("again", None)
        finally:
            self.busy.discard((tno, k))
            self.keep()

    async def square_leg(self, tno, k):
        """owner 2026-12-14 ("a square off button for each leg"): this leg closed now at the broker (bounded, the position read first — Desk.exit),
        then in the engine at the traded price (never re-entered). A leg Lens had stopped trying for gets ONE more bounded try (you asked for it).
        → (done, words, the rows to store)"""
        if getattr(self, "unread", False):                        # 2026-12-31: "nothing is held" is not known yet
            return False, "Lens is still reading the broker's order book after a restart — try again in a few seconds", []
        r = self.real.get((tno, k))
        if r is None or r["state"] not in ("open", "stuck"):
            px = self.d.leg_price(tno, k)
            if px is None:
                return False, "Nothing is held at the broker for this leg, and it has no live price to close it at in Lens", []
            rows = self.d.square_leg(tno, k, px)
            return True, f"Nothing was held at the broker for this leg — closed in Lens only (at {_price(px, self.d.idx)})", rows
        if (tno, k) in self.busy:
            return False, "An exit is already working for this leg — wait a few seconds", []
        DL = self.desk.legs.get(r["key"])
        if DL is not None and DL.dead:
            return False, "This deployment was stopped — its orders are not sent any more (Brokers → Close everything at the broker)", []
        if r["state"] == "stuck" and DL is not None:
            DL.stuck = None
            r["state"] = "open"
            r.pop("again", None)
        await self.exit_leg(tno, k, "squared off by you")
        r = self.real.get((tno, k)) or {}
        DL = self.desk.legs.get(r.get("key"))
        if r.get("state") == "closed" and (DL is None or DL.qty == 0):
            px = r.get("exit") or (DL.exit_avg if DL is not None else None) or self.d.leg_price(tno, k)
            rows = self.d.square_leg(tno, k, float(px)) if px else []
            self.log("squared", {"tno": tno, "k": k, "avg": px, "by": "you"})
            return True, f"Closed at the broker{f' at {_price(px, self.d.idx)}' if px else ''}", rows
        left = DL.qty if DL is not None else None
        if DL is not None and getattr(DL, "waits", None) and left:
            return False, (f"Not closed yet — Lens is not sending orders for this account now ({self.desk.blocked or 'on hold'}). Its stop "
                           "loss stays at the broker; the square off goes out when orders are resumed"), []
        if r.get("after") or (tno, k) in self.behind:
            return False, "Not closed yet — it covers a sold leg that is still going out; Lens closes it right after that one", []
        why = (DL.stuck if DL is not None else None) or "the exit did not complete"
        return False, f"Not closed — {why}" + (f" ({left} still held — close it at the broker)" if left else ""), []

    async def on_ticks(self, rows):
        """the watcher's events (absorbed) → the stop order moved, or the leg taken out"""
        for kind, det in rows:
            if kind != "tick":
                continue
            tno, k = int(det["tno"]), int(det["k"])
            r = self.real.get((tno, k))
            if not r or r["state"] != "open":
                continue
            ps, pt = self.desk.protected(r["key"]) if self.s.get("sl_at_broker", True) else (False, False)
            if det["kind"] == 1 and ps and det.get("sl") is not None:
                await self.desk.move_sl(r["key"], det["sl"], self.s)  # (the watcher holds the traded levels: its stop is the broker's)
                self.keep()
            elif det["kind"] in (2, 4):
                # the touched level's own order rests at the broker → give it a moment (chase); none → out at once (2026-12-14: the target is
                # watched by Lens while the stop rests — Desk.protect — so a touched target waited 3 s for an order that was never sent)
                if ps if det["kind"] == 2 else pt:
                    self.go(self.chase(tno, k, r))
                else:
                    self.go(self.exit_leg(tno, k, "stop loss" if det["kind"] == 2 else "take profit"))
            elif det["kind"] >= 10:                               # an adjustment closes this leg as soon as another one is out (paper.linked)
                self.go(self.exit_leg(tno, k, det.get("why") or "adjustment"))

    async def chase(self, tno, k, r):
        """the stop / target was touched: the broker's order should fill — if it does not (a stop-limit jumped over its limit), Lens takes
        the leg out; either way the leg is closed here once the broker holds nothing of it"""
        if await self.desk.not_out(r["key"]):
            await self.exit_leg(tno, k, "stop loss (chased)")
            return
        L = self.desk.legs.get(r["key"])
        if L is not None and L.qty == 0 and r["state"] == "open":
            r["state"], r["exit"] = "closed", L.exit_avg
            self.keep()

    def engine_out(self, tno, k, kind, avg, u=None):
        """a leg that went out at the broker → the engine closes it there too (2 = stop, 4 = target). In the session's last seconds no step
        follows any more: its exit is logged here"""
        from .hours import DELTA, now_ist
        n = now_ist()
        u = n.hour * 60 + n.minute - self.d.open_min if u is None else u
        u = u % 1440 if DELTA else u
        if any(e[1] != 1 for e in self.d.ticks.get((tno, k), ())):
            # 2026-12-30 (the re-entry missed once in a test): the engine closed this leg already (the watcher saw the price first). A second closing with
            # an earlier minute made the re-entry look like a decision from before a restart — "not taken". The first one stands
            return
        self.d.ticks.setdefault((tno, k), []).append((u, kind, float(avg or 0), float("nan"), 0.0, 0))
        self.event("tick", {"tno": tno, "k": k, "u": u, "kind": kind, "price": float(avg or 0), "sl": None, "best": 0.0, "trails": 0,
                            "ts": int(n.timestamp()), "broker": True})
        last = {"NSE": 375, "MCX": 895, "DELTA": 1440}.get(getattr(self.d, "mkt", "NSE"), 375)
        if u >= last:
            self.event("paper_out", {"e": ["out", tno, k, last - 1, round(float(avg or 0), 8 if DELTA else 4), "stop loss" if kind == 2 else "take profit"], "tick": True})

    def protect_filled(self, key, which, qty, avg):
        """the broker's stop / target filled (orders.Desk.on_protect) → the engine closes the leg there too"""
        for (tno, k), r in self.real.items():
            if r["key"] == key and r["state"] in ("open", "stuck"):
                L = self.desk.legs.get(key)
                if L is None or L.qty <= 0:
                    r["state"], r["exit"] = "closed", avg
                elif r["state"] == "open" and (tno, k) not in self.busy and not L.busy:
                    # 2026-12-30: only some of its slices were still at the broker (one cancelled there by hand): the rest goes out now. It was counted as
                    # closed, and nobody closed what was left
                    self.go(self.exit_leg(tno, k, "stop loss" if which == "sl" else "take profit"))
                self.engine_out(tno, k, 2 if which == "sl" else 4, avg)
                self.log("fill", {"tno": tno, "k": k, "which": which, "qty": qty, "avg": avg})
        self.keep()

    def adopted(self, key, qty):
        """2026-12-14: an order of this deployment whose answer was lost turned up at the broker and filled (orders.Desk.on_adopted) — the
        desk now counts `qty` held for the leg. An entry the deployment had given up on (the trade not taken) is squared off like any leg of
        a failed trade (bounded, reads the broker's position first); an open leg just follows the new count."""
        L = self.desk.legs.get(key)
        try:
            dep, tno, k = key.split(":")[:3]
            tno, k = int(tno), int(k)
        except ValueError:
            return
        if str(dep) != str(self.d.id) or L is None:
            return
        r = self.real.get((tno, k))
        if r is not None and r["state"] in ("open", "stuck"):
            r["qty"] = qty
            if qty <= 0 and (tno, k) not in self.busy:           # the rest of its exit filled
                r["state"], r["exit"] = "closed", L.exit_avg or r.get("exit")
            self.keep()
            return
        if qty <= 0:
            return
        self.real[(tno, k)] = {"qty": qty, "avg": L.avg, "key": key, "state": "open", "side": "buy" if L.side == "B" else "sell"}
        self.keep()
        self.alert(f"Trade {tno} leg {k + 1}: a lost entry order DID fill at the broker ({qty} held)"
                   + (" — squared off, as the trade was not taken" if self.s.get("squareoff_on_fail", True) and tno in self.failed else ""))
        if self.s.get("squareoff_on_fail", True) and tno in self.failed:
            self.go(self.exit_leg(tno, k, "a lost entry order filled after the trade was not taken"))

    def closed_by_hand(self, keys):
        """the desk found these legs closed at the broker (not by Lens): the deployment counts them closed — the engine's own exit later sends
        nothing (the desk holds 0)"""
        for (tno, k), r in self.real.items():
            if r["key"] in keys and r["state"] in ("open", "stuck"):
                r["state"] = "closed"
                self.event("closed_by_hand", {"tno": tno, "k": k, "key": r["key"]})
                L = self.desk.legs.get(r["key"])
                n = getattr(L, "other", 0) if L is not None else 0
                self.alert(f"Trade {tno} leg {k + 1}: closed at the broker by hand — Lens cancelled its stop / target and sends no exit" if not n else
                           f"Trade {tno} leg {k + 1}: the account now holds {n} × {L.c.tsym} the OTHER way — closed by hand, or you hold this contract "
                           "yourself in the opposite direction (the broker nets the two). Lens counts its leg as closed, cancelled its stop / target and "
                           f"sends no exit. Check the broker: what is left there is yours to manage")
        self.keep()

    def expected(self):
        """{broker symbol: net quantity} Lens holds on this account for this deployment"""
        out = {}
        for r in self.real.values():
            L = self.desk.legs.get(r["key"])
            if L and L.qty:
                out[L.c.tsym] = out.get(L.c.tsym, 0) + (L.qty if L.side == "B" else -L.qty)
        return out
