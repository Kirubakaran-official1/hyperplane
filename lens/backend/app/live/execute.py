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
import json

from .brokers.base import Contract
from .orders import Desk, freeze_units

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
        self.real = {}          # (tno, k) → {"qty", "avg", "side", "key", "state": open | closed | failed}
        self.failed = set()     # trade numbers not taken
        self.voids = 0          # today's entries not taken that the deployment waited past (looking for its next entry: _wait_next)
        self.not_placed = 0     # today's trades not placed at the broker (shown on the run page; the Transactions tab keeps each one)
        self.col = "shoonya" if account["broker"] == "shoonya" else "flattrade"
        # the live quant's own product (owner 2026-12-21: NRML / MIS per live quant, default NRML; a positional quant is always NRML — clean_settings);
        # anything but a clear "MIS" goes NRML (a lower-case "nrml" once fell through to MIS)
        self.product = "I" if str(self.s.get("product") or "NRML").strip().upper() == "MIS" else "M"
        self.busy = set()
        self.pending = {}       # (tno, k) → an Event set when its entry is finished (an exit decided meanwhile waits for it)

    def key(self, tno, k):
        return f"{self.d.id}:{tno}:{k}"

    def alert(self, text):
        self.log("alert", {"text": text})
        from . import notify
        notify.send(f"{self.d.row.get('name') or 'Deployment'} #{self.d.id}{' (shadow)' if self.s.get('shadow') else ''}: {text}",
                    uid=self.d.row.get("user_id"))                # (the Inbox gets it from the order log — inbox.scan)
        self.d.alerts = (getattr(self.d, "alerts", []) + [text])[-20:]

    def log(self, kind, detail, tag=None, oid=None):
        try:
            with self.pool.connection() as c:
                c.execute("INSERT INTO live_orders (account_id, dep_id, kind, tag, oid, detail) VALUES (%s, %s, %s, %s, %s, %s::jsonb)",
                          (self.acc["id"], self.d.id, kind, tag, oid, json.dumps(detail, default=str)))
        except Exception:                                        # noqa: BLE001 — the log never stops an order
            pass

    def event(self, kind, detail):
        """a row of the deployment's own log (live_events) — what a restart reads back"""
        try:
            with self.pool.connection() as c:
                c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, %s, %s::jsonb)",
                          (self.d.id, self.d.today, kind, json.dumps(detail, default=str)))
        except Exception:                                        # noqa: BLE001
            pass

    def contract(self, ref, script=None):
        """the engine's contract → the broker's symbol from today's checked instrument map (None: not tradable — refused in words)"""
        from . import instruments
        und = script or self.d.idx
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
        with self.pool.connection() as c:
            r = c.execute(f"SELECT * FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) AND {self.col} = %s", (tsym,)).fetchone()
        if not r:
            return Contract(exch="NFO", tsym=tsym)
        hub = self.d.hub
        return Contract(exch=r["exch"], tsym=tsym, lot=int(r["noren_lot"] or r["lot"]) if r["exch"] == "MCX" else int(r["lot"]),
                        tick=float(r["tick"] or 0.05), freeze=freeze_units(r), inst=hub.by_fyers.get(r["fyers"]), label=r["fyers"] or tsym)

    async def recover(self, failed=()):
        """a restart (owner: "if the server restarts, every live quant must start again properly"): what this deployment holds at the broker,
        rebuilt from its own tagged orders in today's order book — the filled entries, the exits, the stop / target orders still resting
        (watched again); entry orders the restart interrupted are cancelled (the filled part is kept), an interrupted exit is finished"""
        from .orders import Leg
        self.failed |= set(failed)
        await self.desk.refresh_all()
        pre = f"{self.d.id}:"
        by = {}
        for o in list(self.desk.book.values()):
            parts = (o.tag or "").split(":")
            if not o.tag.startswith(pre) or len(parts) < 4 or not parts[1].isdigit() or not parts[2].isdigit():
                continue
            by.setdefault((int(parts[1]), int(parts[2])), []).append((parts[3], o))
        held, finish = [], []
        for (tno, k), xs in sorted(by.items()):
            ins = [o for r, o in xs if r.startswith("in")]
            fixes = [o for r, o in xs if r.startswith("fix")]          # 2026-12-13: an over-close bought / sold back (orders._undo)
            outs = [o for r, o in xs if not r.startswith("in") and not r.startswith("fix")]
            for o in ins + [o for r, o in xs if r.startswith("out")]:
                if o.status == "open":                           # interrupted entries / exits: cancelled; an exit is done again below
                    await self.desk._cancel(o.oid)
            await self.desk._wait([o.oid for o in ins + outs], 10)
            n_in = sum(self.desk.book[o.oid].filled for o in ins)
            if not n_in:
                continue
            n_out = sum(self.desk.book[o.oid].filled for o in outs) - sum(self.desk.book[o.oid].filled for o in fixes)
            avg = sum(self.desk.book[o.oid].filled * (self.desk.book[o.oid].avg or 0) for o in ins) / n_in
            key = self.key(tno, k)
            L = Leg(key, self.contract_of(ins[0].tsym), ins[0].side, self.product)
            L.qty, L.avg = max(0, n_in - n_out), avg
            L.gen = max([int(r.rsplit(".r", 1)[1]) for r, o in xs if ".r" in r and r.rsplit(".r", 1)[1].isdigit()] or [0])   # re-entries' tags
            L.prot_n = sum(1 for r, o in xs if r.startswith("sl") or r.startswith("tp"))   # a stop placed again gets new tags
            L.sl = [o.oid for r, o in xs if r.startswith("sl") and self.desk.book[o.oid].status == "open"]
            L.tp = [o.oid for r, o in xs if r.startswith("tp") and self.desk.book[o.oid].status == "open"]
            if L.sl:
                L.sl_level = self.desk.book[L.sl[0]].trigger
            if L.tp:
                L.tp_level = self.desk.book[L.tp[0]].price
            self.desk.legs[key] = L
            self.real[(tno, k)] = {"qty": n_in, "avg": avg, "key": key, "state": "open" if L.qty > 0 else "closed",
                                   "side": "buy" if ins[0].side == "B" else "sell"}
            if L.qty > 0:
                held.append(f"trade {tno} leg {k + 1}: {L.qty} × {L.c.tsym}" + (" (stop at the broker)" if L.sl else ""))
                if any(r.startswith("out") for r, o in xs):
                    finish.append((tno, k))
        self.recovered = True
        self.log("recover", {"held": held, "finish": [list(x) for x in finish]})
        if held:
            self.alert("After a restart Lens found at the broker: " + "; ".join(held))
        for tno, k in finish:
            asyncio.create_task(self.exit_leg(tno, k, "an exit interrupted by a restart"))

    async def settle(self, t):
        """the first step after a restart: the engine and the broker agree — a leg the engine has closed meanwhile goes out, a held leg
        without its stop order at the broker gets it again, a decided entry with no order at the broker is a trade not taken"""
        self.recovered = False
        run = getattr(self.d, "last_run", None)
        if run is None:
            return
        D = (len(run.mk.days) - 1) * run.N
        for tno, tr in list(run._trs.items()):                     # copies: the awaits below let a step add trades / legs
            for k, L in enumerate(list(tr["legs"])):
                if L["eg"] >= D + t + 1:                          # (decided in this very step: its order goes out right after)
                    continue
                r = self.real.get((tno, k))
                closed = L["xg"] is not None and L["xg"] <= D + t + 1
                if r is None:
                    if not closed and tno not in self.failed and L["eg"] >= D:
                        self.failed.add(tno)
                        self.alert(f"Trade {tno} leg {k + 1} was decided but has no order at the broker (a restart) — not taken")
                    continue
                if r["state"] != "open":
                    continue
                if closed:
                    await self.exit_leg(tno, k, L.get("reason") or "exit (after a restart)")
                elif self.s.get("sl_at_broker", True) and not any(self.desk.protected(r["key"])):
                    DL = self.desk.legs.get(r["key"])
                    have = await self.desk.held(DL) if DL else None
                    if DL and have is not None and have < DL.qty:          # closed (partly) by hand while Lens was down: never a stop for
                        DL.qty = max(0, have)                              # more than the account holds — it could open a short
                        if DL.qty == 0:
                            r["state"] = "closed"
                            self.alert(f"Trade {tno} leg {k + 1}: closed at the broker while Lens was restarting — not sent again")
                            continue
                    sl, tp = self.levels(L, r["avg"])
                    if any(e[1] == 1 for e in self.d.ticks.get((tno, k), ())):
                        sl = L["sl"]
                    await self.desk.protect(r["key"], sl, tp, self.s)

    async def on_step(self, st):
        """after a step: its new decisions → orders"""
        if getattr(self, "recovered", False):
            await self.settle(st.get("minute", 0))
        new = [tuple(e) for e in st.get("new") or []]
        ins = [e for e in new if e[0] == "in" and e[1] not in self.failed]
        outs = [e for e in new if e[0] == "out"]
        for tno in sorted({e[1] for e in ins}):
            legs = [e for e in ins if e[1] == tno]
            if self.s.get("margin_seq", True):                   # buy legs first: the sold legs then need less margin
                legs.sort(key=lambda e: 0 if e[5] == "buy" else 1)
            await self.enter_trade(tno, legs)
        for e in outs:
            await self.exit_leg(e[1], e[2], e[5])

    async def enter_trade(self, tno, legs):
        for e in legs:
            self.pending.setdefault((tno, e[2]), asyncio.Event())
        try:
            await self._enter_trade(tno, legs)
        finally:
            for e in legs:
                self.pending[(tno, e[2])].set()

    async def _enter_trade(self, tno, legs):
        done = []
        first = not any(t2 == tno for t2, _ in self.real)         # the trade's own entry (not an adjustment's new leg or a re-entry)
        for e in legs:
            _, _, k, _, ref_s, action, qty, _px = e[:8]
            ref = parse_ref(ref_s)
            L = self.leg(tno, k)
            c, why = self.contract(ref, (L or {}).get("script")) if ref else (None, "no contract")
            why2, by_desk = why, False
            if c is None:
                self.alert(f"Trade {tno} leg {k + 1}: {why}")
                n = 0
            elif abs(float(qty) * c.mult - round(float(qty) * c.mult)) > 1e-6 or round(float(qty) * c.mult) % max(1, c.lot):
                self.alert(f"Trade {tno} leg {k + 1}: {qty} at Lens is not whole lots of {c.tsym} at the broker (lot {c.lot}) — not sent")
                n = 0
            else:
                key = self.key(tno, k)
                bq = int(round(float(qty) * c.mult))                 # the broker's quantity (NSE: the same number)
                n, avg, why2 = await self.desk.enter(key, c, "B" if action == "buy" else "S", bq, self.s, self.product)
                by_desk = True
                if n:
                    self.real[(tno, k)] = {"qty": n, "avg": avg, "key": key, "state": "open", "side": action}
                    if n < bq:
                        self.alert(f"Trade {tno} leg {k + 1}: {why2} — Lens holds the {n} that filled")
                    if self.s.get("sl_at_broker", True) and L is not None:
                        sl, tp = self.levels(L, avg)
                        await self.desk.protect(key, sl, tp, self.s)
                    done.append((k, key))
                else:
                    self.alert(f"Trade {tno} leg {k + 1}: not filled — {why2}")
            if not n:
                self.failed.add(tno)
                self.not_placed = getattr(self, "not_placed", 0) + 1
                if self.s.get("squareoff_on_fail", True):
                    for k2, key2 in done:                        # the trade is not taken: what filled goes out again
                        await self.desk.exit(key2, self.s, "an entry leg failed")
                        L2 = self.desk.legs.get(key2)
                        self.real[(tno, k2)]["state"] = "stuck" if L2 is not None and L2.qty > 0 else "closed"
                        self.real[(tno, k2)]["unwound"] = True   # (the run page: squared off because the trade was not taken)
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

    def _void(self, tno, em, why):
        """the trade not taken is dropped from today's replay: its signal minute (em - 1) no longer enters its case (paper.apply_voids, at the
        next step) — the deployment looks for its next entry from the next minute. Its trade number is free again (the next trade gets it)."""
        from .hours import now_ist
        n = now_ist()
        upto = n.hour * 60 + n.minute - self.d.open_min
        ci = self.d.last_run._trs[tno].get("ci")
        self.voids += 1
        self.failed.discard(tno)
        for x in [x for x in self.real if x[0] == tno]:
            del self.real[x]
        if getattr(self.d, "void_q", None) is None:
            self.d.void_q = []
        self.d.void_q.append((em - 1, ci, tno, upto))
        self.event("live_failed", {"tno": tno, "t": em - 1, "void": True, "case": ci, "upto": upto, "why": why})

    async def exit_leg(self, tno, k, why):
        ev = self.pending.get((tno, k))
        if ev is not None and not ev.is_set():                    # its entry is still working: the exit follows it
            await ev.wait()
        r = self.real.get((tno, k))
        if not r or r["state"] != "open" or (tno, k) in self.busy:
            return
        self.busy.add((tno, k))
        try:
            n, avg = await self.desk.exit(r["key"], self.s, why)
            L = self.desk.legs.get(r["key"])
            if L is not None and L.qty > 0 and getattr(L, "waits", None):
                # the account is on hold / signed out: nothing was touched (the stop rests) — the exit is done again on Resume
                self.desk.waiting[r["key"]] = lambda: self.exit_leg(tno, k, why)
                self.event("exit_waits", {"tno": tno, "k": k, "key": r["key"], "why": why, "left": L.qty})
            elif L is not None and L.qty > 0:
                # 2026-12-14: Lens stopped trying (closed by hand, refused, a safety limit …) — never tried again by a later step or tick
                r["state"], r["exit"] = "stuck", avg
                self.event("exit_stopped", {"tno": tno, "k": k, "key": r["key"], "why": L.stuck, "left": L.qty})
            else:
                r["state"], r["exit"] = "closed", avg
        finally:
            self.busy.discard((tno, k))

    async def square_leg(self, tno, k):
        """owner 2026-12-14 ("a square off button for each leg"): this leg closed now at the broker (bounded, the position read first — Desk.exit),
        then in the engine at the traded price (never re-entered). A leg Lens had stopped trying for gets ONE more bounded try (you asked for it).
        → (done, words, the rows to store)"""
        r = self.real.get((tno, k))
        if r is None or r["state"] not in ("open", "stuck"):
            px = self.d.leg_price(tno, k)
            if px is None:
                return False, "Nothing is held at the broker for this leg, and it has no live price to close it at in Lens", []
            rows = self.d.square_leg(tno, k, px)
            return True, f"Nothing was held at the broker for this leg — closed in Lens only (at ₹{px:,.2f})", rows
        if (tno, k) in self.busy:
            return False, "An exit is already working for this leg — wait a few seconds", []
        DL = self.desk.legs.get(r["key"])
        if DL is not None and DL.dead:
            return False, "This deployment was stopped — its orders are not sent any more (Brokers → Close everything at the broker)", []
        if r["state"] == "stuck" and DL is not None:
            DL.stuck = None
            r["state"] = "open"
        await self.exit_leg(tno, k, "squared off by you")
        r = self.real.get((tno, k)) or {}
        DL = self.desk.legs.get(r.get("key"))
        if r.get("state") == "closed" and (DL is None or DL.qty == 0):
            px = r.get("exit") or (DL.exit_avg if DL is not None else None) or self.d.leg_price(tno, k)
            rows = self.d.square_leg(tno, k, float(px)) if px else []
            self.log("squared", {"tno": tno, "k": k, "avg": px, "by": "you"})
            return True, f"Closed at the broker{f' at ₹{float(px):,.2f}' if px else ''}", rows
        left = DL.qty if DL is not None else None
        if DL is not None and getattr(DL, "waits", None) and left:
            return False, (f"Not closed yet — Lens is not sending orders for this account now ({self.desk.blocked or 'on hold'}). Its stop "
                           "loss stays at the broker; the square off goes out when orders are resumed"), []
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
            elif det["kind"] in (2, 4):
                # the touched level's own order rests at the broker → give it a moment (chase); none → out at once (2026-12-14: the target is
                # watched by Lens while the stop rests — Desk.protect — so a touched target waited 3 s for an order that was never sent)
                if ps if det["kind"] == 2 else pt:
                    asyncio.create_task(self.chase(tno, k, r))
                else:
                    asyncio.create_task(self.exit_leg(tno, k, "stop loss" if det["kind"] == 2 else "take profit"))

    async def chase(self, tno, k, r):
        """the stop / target was touched: the broker's order should fill — if it does not (a stop-limit jumped over its limit), Lens takes
        the leg out; either way the leg is closed here once the broker holds nothing of it"""
        await self.desk.ensure_out(r["key"], self.s)
        L = self.desk.legs.get(r["key"])
        if L is not None and L.qty == 0 and r["state"] == "open":
            r["state"], r["exit"] = "closed", L.exit_avg

    def protect_filled(self, key, which, qty, avg):
        """the broker's stop / target filled (orders.Desk.on_protect) → the engine closes the leg there too"""
        for (tno, k), r in self.real.items():
            if r["key"] == key and r["state"] == "open":
                r["state"], r["exit"] = "closed", avg
                from .hours import now_ist
                n = now_ist()
                u = n.hour * 60 + n.minute - self.d.open_min
                kind = 2 if which == "sl" else 4
                self.d.ticks.setdefault((tno, k), []).append((u, kind, float(avg or 0), float("nan"), 0.0, 0))
                self.event("tick", {"tno": tno, "k": k, "u": u, "kind": kind, "price": float(avg or 0), "sl": None, "best": 0.0, "trails": 0,
                                    "ts": int(n.timestamp()), "broker": True})
                self.log("fill", {"tno": tno, "k": k, "which": which, "qty": qty, "avg": avg})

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
        if r is not None and r["state"] == "open":
            r["qty"] = qty
            return
        if qty <= 0:
            return
        self.real[(tno, k)] = {"qty": qty, "avg": L.avg, "key": key, "state": "open", "side": "buy" if L.side == "B" else "sell"}
        self.alert(f"Trade {tno} leg {k + 1}: a lost entry order DID fill at the broker ({qty} held)"
                   + (" — squared off, as the trade was not taken" if self.s.get("squareoff_on_fail", True) and tno in self.failed else ""))
        if self.s.get("squareoff_on_fail", True) and tno in self.failed:
            asyncio.get_running_loop().create_task(self.exit_leg(tno, k, "a lost entry order filled after the trade was not taken"))

    def closed_by_hand(self, keys):
        """the desk found these legs closed at the broker (not by Lens): the deployment counts them closed — the engine's own exit later sends
        nothing (the desk holds 0)"""
        for (tno, k), r in self.real.items():
            if r["key"] in keys and r["state"] == "open":
                r["state"] = "closed"
                self.event("closed_by_hand", {"tno": tno, "k": k, "key": r["key"]})
                self.alert(f"Trade {tno} leg {k + 1}: closed at the broker by hand — Lens cancelled its stop / target and sends no exit")

    def expected(self):
        """{broker symbol: net quantity} Lens holds on this account for this deployment"""
        out = {}
        for r in self.real.values():
            L = self.desk.legs.get(r["key"])
            if L and L.qty:
                out[L.c.tsym] = out.get(L.c.tsym, 0) + (L.qty if L.side == "B" else -L.qty)
        return out
