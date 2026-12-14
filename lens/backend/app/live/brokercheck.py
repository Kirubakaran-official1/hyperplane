"""Lens Live — the complete live test of a broker account (owner 2026-12-13: "you can test tomorrow after the market open … I'll load ₹1,000
in Flattrade (0 brokerage) … Shoonya costs ₹5 an order"; chosen: "Both, small" and the server's IP; then "bring this as the Live test button
in the broker section … if I click the button it starts the test … for every broker").

Three parts, each ticked on the page (Brokers → an account → Live test):
  read  — signed in today, funds, order book, positions, Algo ID saved. Nothing is sent.
  never — real orders that cannot fill: a 1-lot BUY limit far under the price (read back, price and quantity modified, cancelled; a second
          cancel and a modify of the cancelled order must be refused), a BUY stop-limit with its trigger far above (read back, trigger moved,
          cancelled), refusals on purpose (part of a lot, off the price step, an unknown contract), a burst at Lens's pace (≤ 8 a second).
          Never a SELL. If anything fills anyway: every order of the test is cancelled, the position sold back at once, and the test stops.
  real  — REAL round trips through Lens's own order desk (orders.Desk — the code that trades live): buy 1 lot of a cheap option
          (price × lot ≤ ₹800), stop loss + target resting at the broker, the stop trailed once, then the exit; at the end the account holds
          nothing in that contract. Buy only — a sell only closes what this test bought (Desk.exit never sells more than the account holds).
Each step → a line on the page (live_checks.steps) and the order log (live_orders, kind "check"; the broker's own answers kept, ids blanked)."""
import asyncio
import time

from .brokers.base import BrokerError, Contract, Rejected, round_tick

CAP_RS = 800.0             # the real part: price × lot at most (owner: ₹1,000 in the account)
MIN_PX = 3.0               # the real part: a premium of at least ₹3 (room for the stop and the target on the price step)
OPS = 8                    # order actions a second at most (SEBI allows 10; Lens keeps 2 spare — base.Broker.max_ops)
HIDE = {"uid", "actid", "token", "susertoken", "jkey", "client", "accountid", "uname", "email", "pan", "mobile"}
S = {"entry_buffer_pct": 1.0, "entry_cancel_s": 10, "entry_retries": 2, "entry_every_s": 2,     # the live defaults (paper.SETTINGS),
     "exit_buffer_pct": 2.0, "exit_retries": 5, "exit_every_s": 3, "sll_buffer_pct": 0.0}       # entry cancel after 10 s instead of 120


class _Skip(Exception):
    """a part of the test left out (a note on the page, or nothing more to say)"""


class Stopped(Exception):
    """the owner pressed Stop, or something filled in the part that must never fill"""


def redact(x):
    if isinstance(x, dict):
        return {k: ("…" if str(k).lower() in HIDE else redact(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [redact(v) for v in x]
    return x


def money(v):
    return f"₹{v:,.2f}"


class LiveTest:
    def __init__(self, n, contract=None, ltp=None, save=None, log=None, stopped=None, settle=1.0, algo=""):
        """n = the signed-in broker client · contract() → (Contract, label) for the order parts · ltp(Contract) → the live price or None ·
        save(steps) after every line · log(detail, tag, oid) → the order log · stopped() → True once Stop was pressed"""
        self.n, self.contract, self.ltp = n, contract, ltp
        self.save, self.log = save or (lambda steps: None), log or (lambda d, tag=None, oid=None: None)
        self.stopped, self.settle, self.algo = stopped or (lambda: False), settle, algo
        self.steps, self.stamps, self.mine, self.peak = [], [], {}, 0
        self.tag0 = f"LT{int(time.time()) % 100000000}"
        self.k = 0
        self.pnl = []
        self.used = {}                                           # tsym → Contract: what the test traded (the safety net at the end)

    # ── the lines on the page ──
    def step(self, case, ok, text, raw=None, oid=None, tag=None):
        """ok: True ✓ · False ✗ · None a note (not a failure)"""
        self.steps.append({"case": case, "ok": ok, "text": text, "at": time.strftime("%H:%M:%S")})
        self.save(self.steps)
        self.log({"case": case, "ok": ok, "text": text, **({"raw": redact(raw)} if raw else {})}, tag, oid)

    def check_stop(self):
        if self.stopped():
            raise Stopped("Stopped by you")

    # ── broker calls: every order action at Lens's pace ──
    def act(self, fn, *a):
        while True:
            now = time.monotonic()
            self.stamps = [t for t in self.stamps if now - t < 1.0]
            if len(self.stamps) < OPS:
                break
            time.sleep(1.0 - (now - self.stamps[0]) + 0.01)
        self.stamps.append(time.monotonic())
        self.peak = max(self.peak, len(self.stamps))
        return fn(*a)

    def tag(self, what):
        self.k += 1
        return f"{self.tag0}-{self.k}-{what}"[:60]

    def place(self, c, qty, kind, price, trigger=None, what="buy"):
        """a BUY only (this file never sends a sell outside the desk's exit and the safety sell-back)"""
        tg = self.tag(what)
        self.used.setdefault(c.tsym, c)
        oid = self.act(self.n.place, c, "B", qty, kind, price, trigger, "M", tg)
        self.mine[oid] = c
        return oid, tg

    def book(self, oid):
        return next((o for o in self.n.orders() if o.oid == oid), None)

    def held(self, tsym):
        return int(self.n.positions().get(tsym, 0))

    def funds(self):
        f = self.n.funds()
        num = lambda k: float(f[k]) if f.get(k) not in (None, "") else 0.0      # noqa: E731
        return f, num("cash") + num("payin") - num("marginused")

    # ── part 1: read ──
    def part_read(self):
        self.step("R1", bool(self.n.token), "Signed in with today's session" if self.n.token else "No session — sign in first (Connect or Auto login)")
        if not self.n.token:
            raise Stopped("Not signed in")
        f, avail = self.funds()
        self.step("R2", True, f"Funds read — about {money(avail)} free to use", raw=f)
        rows = self.n.orders()
        self.step("R3", True, f"Order book read — {len(rows)} order(s) today, {sum(o.status == 'open' for o in rows)} open")
        pos = {k: v for k, v in self.n.positions().items() if v}
        self.step("R4", True, f"Positions read — {len(pos)} open position(s)" + (f": {', '.join(f'{k} {v:+d}' for k, v in pos.items())}" if pos else ""))
        self.step("R5", True if self.algo else None, f"Algo ID saved ({self.algo})" if self.algo else
                  "No Algo ID saved — not needed: Lens sends at most 8 orders a second, under SEBI's 10 a second for a registered algo; the broker tags API orders itself")
        return avail

    # ── part 2: orders that cannot fill ──
    def guard(self, c):
        """after every step of this part: anything held in the test's contract = something filled → cancel, sell back, stop"""
        h = self.held(c.tsym)
        if h:
            self.step("N!", False, f"{c.tsym}: {h:+d} filled although the price was far away — cancelling the test's orders and selling it back now")
            self.flatten(c, h)
            raise Stopped("An order filled in the part that must never fill")

    def flatten(self, c, h):
        for oid in list(self.mine):
            try:
                self.act(self.n.cancel, oid)
            except BrokerError:
                pass
        tries = 0
        while h > 0 and tries < 6:
            p = self.ltp(c) if self.ltp else None
            if p:
                px = round_tick(p * 0.97, c.tick, up=False)
                tg = self.tag("sellback")
                try:
                    oid = self.act(self.n.place, c, "S", h, "LMT", px, None, "M", tg)
                    self.step("N!", None, f"Sell-back of {h} at {money(px)} placed (order {oid})", oid=oid, tag=tg)
                    time.sleep(3)
                    o = self.book(oid)
                    if o and o.status == "open":
                        self.act(self.n.cancel, oid)
                except BrokerError as e:
                    self.step("N!", False, f"The sell-back was refused: {e}")
            tries += 1
            time.sleep(1)
            h = self.held(c.tsym)
        self.step("N!", h == 0, "Nothing held any more" if h == 0 else f"STILL HELD: {h} of {c.tsym} — close it at the broker now")

    def refused(self, case, what, fn):
        """an order that must be refused: by the broker's answer, or rejected in its order book"""
        try:
            oid, tg = fn()
        except Rejected as e:
            self.step(case, True, f"{what} — refused as it should be: {e}")
            return
        time.sleep(self.settle)
        o = self.book(oid)
        if o and o.status == "rejected":
            self.step(case, True, f"{what} — rejected as it should be: {o.reason or 'no reason given'}", raw=o.raw, oid=oid)
            return
        if o and o.status == "open":
            try:
                self.act(self.n.cancel, oid)
            except BrokerError:
                pass
        self.step(case, None, f"{what} — the broker accepted it ({o.status if o else 'not in the book'}); cancelled at once. Lens itself never "
                              "sends such an order (whole lots, prices on the step)", oid=oid)

    def fresh(self, c, tries=10):
        """the contract's live price, waiting up to ~10 s for a fresh one (a quiet contract can go 10 s without a trade)"""
        for k in range(tries):
            p = self.ltp(c)
            if p or k == tries - 1:
                return p
            time.sleep(1.0)

    def part_never(self, avail):
        c, label = self.contract()
        p = self.fresh(c)
        if not p:
            raise Stopped(f"No live price for {label} — are the price feeds running?")
        if self.held(c.tsym):
            raise Stopped(f"The account already holds {c.tsym} — the test needs a contract it does not hold")
        self.step("N1", True, f"Contract: {label} ({c.tsym}) · lot {c.lot} · last price {money(p)} · price step {c.tick}")
        px0 = max(c.tick, round_tick(p * 0.5, c.tick, up=False))
        if avail is not None and avail < px0 * c.lot:
            raise Stopped(f"Funds {money(avail)} are less than one far order ({money(px0 * c.lot)}) — add funds")
        # the far buy: placed, read back, modified, cancelled
        try:
            oid, tg = self.place(c, c.lot, "LMT", px0, what="far")
        except Rejected as e:
            self.step("N2", False, f"BUY limit 1 lot at {money(px0)} (half the price) was refused: {e}")
            raise Stopped("The first order was refused — the broker's words are above")
        self.step("N2", True, f"BUY limit 1 lot at {money(px0)} (half the price) placed — order {oid}", oid=oid, tag=tg)
        time.sleep(self.settle)
        o = self.book(oid)
        self.step("N3", bool(o and o.status == "open"), f"In the order book: {o.status if o else 'not found'}" + (f" — {o.reason}" if o and o.reason else ""),
                  raw=o.raw if o else None, oid=oid)
        if not o or o.status != "open":
            self.guard(c)                                        # filled at once → sold back here
            raise Stopped("The order is not open at the broker")
        self.step("N4", o.qty == c.lot and abs((o.price or 0) - px0) < 1e-6 and o.side == "B" and o.kind == "LMT",
                  f"As sent: BUY {o.qty} LMT at {money(o.price or 0)}")
        self.step("N5", o.tag == tg, "Lens's tag came back in the order book" if o.tag == tg else f"The tag came back as “{o.tag}” (sent “{tg}”)")
        algo_seen = any("algo" in str(k).lower() for k in (o.raw or {}))
        self.step("N6", True if algo_seen else None, "The order book shows the Algo ID field" if algo_seen else
                  "The order book does not show an Algo ID field (it is sent with every order; the broker keeps it)")
        self.guard(c)
        px1 = max(c.tick, round_tick(p * 0.45, c.tick, up=False))
        if px1 == px0:
            px1 = max(c.tick, round(px0 - c.tick, 2))
        self.act(self.n.modify, oid, c, c.lot, "LMT", px1)
        time.sleep(self.settle)
        o = self.book(oid)
        self.step("N7", bool(o and abs((o.price or 0) - px1) < 1e-6), f"Price modified to {money(px1)} — the book shows {money(o.price or 0) if o else '—'}")
        self.guard(c)
        if avail is None or avail >= 2 * px1 * c.lot * 1.05:
            self.act(self.n.modify, oid, c, 2 * c.lot, "LMT", px1)
            time.sleep(self.settle)
            o = self.book(oid)
            self.step("N8", bool(o and o.qty == 2 * c.lot), f"Quantity modified to 2 lots — the book shows {o.qty if o else '—'}")
            self.act(self.n.modify, oid, c, c.lot, "LMT", px1)
            time.sleep(self.settle)
            o = self.book(oid)
            self.step("N9", bool(o and o.qty == c.lot), f"Quantity back to 1 lot — the book shows {o.qty if o else '—'}")
        else:
            self.step("N8", None, f"Quantity change skipped — 2 lots need {money(2 * px1 * c.lot)} free")
        self.guard(c)
        self.act(self.n.cancel, oid)
        time.sleep(self.settle)
        o = self.book(oid)
        self.step("N10", bool(o and o.status == "cancelled"), f"Cancelled — the book shows {o.status if o else 'not found'}", oid=oid)
        # a second cancel / a modify of the cancelled order: some brokers refuse it at once, others (real Flattrade, 2026-12-14) answer
        # "Ok" to the request and refuse it afterwards — what matters is that the order stays cancelled, unchanged (read back)
        q0, pr0 = (o.qty, o.price) if o else (c.lot, px1)
        for case, what, call in (("N11", "A second cancel of the same order", lambda: self.act(self.n.cancel, oid)),
                                 ("N12", "A modify of the cancelled order", lambda: self.act(self.n.modify, oid, c, c.lot, "LMT", px0))):
            try:
                call()
            except Rejected as e:
                self.step(case, True, f"{what} is refused: {e}")
                continue
            time.sleep(self.settle)
            o = self.book(oid)
            same = bool(o and o.status == "cancelled" and o.qty == q0 and abs((o.price or 0) - (pr0 or 0)) < 1e-6)
            self.step(case, same, f"{what} was taken by the broker, but nothing changed — the order stays cancelled" if same else
                      f"{what} was taken and the order changed — the book shows {o.status if o else 'not found'} · {o.qty if o else '—'} at {money(o.price or 0) if o else '—'}", oid=oid)
            if not same:
                self.guard(c)
        self.check_stop()
        # the stop-limit: a BUY whose trigger is twice the price (the protective orders are stop-limits too)
        trg = round_tick(p * 2.0, c.tick, up=True)
        lim = round_tick(trg * 1.05, c.tick, up=True)
        need = lim * c.lot
        try:
            if avail is not None and avail < need * 1.02:
                # the broker blocks a BUY's limit × quantity when it is placed (2026-12-14: ₹20.80 × 65 = ₹1,352 against ₹881.70 free →
                # REJECTED) — skipped, said so, not a failure
                raise _Skip(f"Stop-limit skipped — its limit {money(lim)} × {c.lot} needs about {money(need)} free, the account has {money(avail)}")
            sid, tg = self.place(c, c.lot, "SL-LMT", lim, trg, what="stop")
            self.step("N13", True, f"BUY stop-limit trigger {money(trg)} / limit {money(lim)} placed — order {sid}", oid=sid, tag=tg)
            time.sleep(self.settle)
            o = self.book(sid)
            waiting = bool(o and o.status == "open" and abs((o.trigger or 0) - trg) < 1e-6)
            self.step("N14", waiting,
                      f"Waiting for its trigger: {(o.raw or {}).get('status') or o.status if o else 'not found'} · trigger {money(o.trigger or 0) if o else '—'}"
                      + (f" — the broker's reason: {o.reason}" if o and o.reason else ""), raw=o.raw if o else None, oid=sid)
            self.guard(c)
            if not waiting:
                if o and o.status == "open":                     # open with another trigger: never left resting
                    self.act(self.n.cancel, sid)
                raise _Skip("")
            trg2 = round_tick(p * 2.2, c.tick, up=True)
            lim2 = round_tick(trg2 * 1.05, c.tick, up=True)
            self.act(self.n.modify, sid, c, c.lot, "SL-LMT", lim2, trg2)
            time.sleep(self.settle)
            o = self.book(sid)
            self.step("N15", bool(o and abs((o.trigger or 0) - trg2) < 1e-6), f"Trigger moved to {money(trg2)} (how a trailing stop moves) — the book shows "
                                                                                f"{money(o.trigger or 0) if o else '—'}")
            self.act(self.n.cancel, sid)
            time.sleep(self.settle)
            o = self.book(sid)
            self.step("N16", bool(o and o.status == "cancelled"), f"Stop-limit cancelled — the book shows {o.status if o else 'not found'}")
        except Rejected as e:
            self.step("N13", False, f"The stop-limit order was refused: {e}")
        except _Skip as e:
            if str(e):
                self.step("N13", None, str(e))
        self.guard(c)
        self.check_stop()
        # refusals on purpose
        if c.lot > 1:
            self.refused("N17", f"BUY {c.lot + 1} (not a whole lot)", lambda: self.place(c, c.lot + 1, "LMT", px1, what="partlot"))
        off = round(px1 + c.tick * 0.4, 2)
        if abs(round(off / c.tick) * c.tick - off) > 1e-6:
            self.refused("N18", f"BUY at {money(off)} (off the {c.tick} price step)", lambda: self.place(c, c.lot, "LMT", off, what="offtick"))
        bad = Contract(exch=c.exch, tsym=c.tsym[:5] + "01JAN00C1", lot=c.lot, tick=c.tick)
        self.refused("N19", f"BUY of an unknown contract ({bad.tsym})", lambda: self.place(bad, c.lot, "LMT", px1, what="unknown"))
        self.guard(c)
        self.check_stop()
        # a burst at Lens's pace
        pb = max(c.tick, round_tick(p * 0.3, c.tick, up=False))
        k = 5 if avail is None else int(min(5, (avail * 0.9) // (pb * c.lot)))
        if k >= 2:
            t0, ids, why = time.monotonic(), [], ""
            for _ in range(k):
                try:
                    ids.append(self.place(c, c.lot, "LMT", pb, what="burst")[0])
                except BrokerError as e:
                    why = str(e)
                    break
            secs = time.monotonic() - t0
            self.step("N20", len(ids) == k, f"{len(ids)} of {k} orders placed back to back in {secs:.1f} s (at most {OPS} a second)" + (f" — refused: {why}" if why else ""))
            for oid in ids:
                try:
                    self.act(self.n.cancel, oid)
                except BrokerError:
                    pass
            time.sleep(self.settle)
            left = [o for o in self.n.orders() if o.oid in ids and o.status == "open"]
            self.step("N21", not left, "All of them cancelled" if not left else f"{len(left)} still open — cancel them at the broker")
        else:
            self.step("N20", None, f"Burst skipped — {money(avail or 0)} free covers fewer than 2 far orders")
        self.guard(c)
        # the end: nothing of the test open, nothing held
        left = [o for o in self.n.orders() if o.oid in self.mine and o.status == "open"]
        for o in left:
            try:
                self.act(self.n.cancel, o.oid)
            except BrokerError:
                pass
        self.step("N22", not left and not self.held(c.tsym), "Nothing of the test is open at the broker and nothing is held")
        self.step("N23", self.peak <= OPS, f"Busiest second: {self.peak} order actions (Lens's limit {OPS}, SEBI's 10)")

    # ── part 3: real round trips through Lens's own order desk ──
    async def _trip(self, i, desk, c, events):
        key = f"{self.tag0}:{i}:0"
        p = self.ltp(c)
        n, avg, why = await desk.enter(key, c, "B", c.lot, S)
        if n <= 0:
            self.step(f"B{i}.1", False, f"Trip {i}: the buy was not filled — {why or 'no fill'}")
            return False
        self.step(f"B{i}.1", n == c.lot or None, f"Trip {i}: bought {n} of {c.lot} at {money(avg)} (price then {money(p or 0)})" + (f" — {why}" if why else ""))
        h = await desk.held(desk.legs[key])
        self.step(f"B{i}.2", h == n, f"The broker's position: {h:+d}")
        try:
            sl, tp = avg * 0.7, avg * 1.6
            await desk.protect(key, sl, tp, S)
            await asyncio.sleep(self.settle)
            await desk.refresh()
            ps, pt = desk.protected(key)
            alerts = [d.get("text") for k_, d in events if k_ == "alert" and d.get("key") == key]
            self.step(f"B{i}.3", ps, f"Stop loss resting at the broker (trigger {money(round_tick(sl, c.tick, up=False))})" if ps else
                      "The stop loss is NOT resting at the broker" + (f": {alerts[-1]}" if alerts else ""))
            tpo = [desk.book.get(x) for x in desk.legs[key].tp]       # (a refusal can come after the order was taken: its status + reason)
            why_tp = "; ".join(f"{o.status}" + (f" — {o.reason}" if o.reason else "") for o in tpo if o is not None and o.status != "open")
            Lt = desk.legs[key]
            if not pt and not Lt.tp and Lt.tp_level is not None and ps:          # the default: the stop rests, Lens watches the target
                self.step(f"B{i}.4", True, f"Target {money(round_tick(tp, c.tick, up=False))} watched by Lens while the stop rests (a second SELL "
                                           "would be a new short sale to the broker) — sold at once when touched")
            else:
                self.step(f"B{i}.4", pt, f"Target resting at the broker ({money(round_tick(tp, c.tick, up=False))})" if pt else
                      "The target is NOT resting at the broker" + (f": {alerts[-1]}" if alerts else "") + (f" · the broker's book: {why_tp}" if why_tp else ""))
            L = desk.legs[key]
            if L.sl:
                new = avg * 0.8
                await desk.move_sl(key, new, S)
                await asyncio.sleep(self.settle)
                await desk.refresh()
                o = desk.book.get(L.sl[0])
                want = round_tick(new, c.tick, up=False)
                self.step(f"B{i}.5", bool(o and abs((o.trigger or 0) - want) < 1e-6), f"Stop trailed to {money(want)} — the broker shows "
                                                                                       f"{money(o.trigger or 0) if o else '—'}")
        finally:
            tot, xavg = await desk.exit(key, S, "live test")
            await asyncio.sleep(self.settle)
            await desk.refresh()
            L = desk.legs[key]
            left = await desk.held(L)
            if tot:
                self.pnl.append((xavg - avg) * tot)
            self.step(f"B{i}.6", left == 0, f"Exit: sold {tot} at {money(xavg or 0)} — the account holds {left if left is not None else '?'}"
                      + (f" · this trip {money((xavg - avg) * tot)} before charges" if tot else ""))
            rest = [o for o in desk.book.values() if o.tag.startswith(key) and o.status == "open"]
            self.step(f"B{i}.7", not rest, "Its stop loss and target are cancelled" if not rest else f"{len(rest)} order(s) still open — cancel at the broker")
        return True

    async def _real(self, trips, avail):
        from .orders import Desk
        # a contract the free money carries with room (2026-12-14: the dearest under ₹800 was ₹799.50 against ₹881.70 free → stopped)
        c, label = self.contract(hi=min(CAP_RS, avail / 1.15) if avail is not None else CAP_RS)
        p = self.fresh(c)
        if not p:
            raise Stopped(f"No live price for {label} — are the price feeds running?")
        cost = p * c.lot
        self.step("B0", True, f"Contract: {label} ({c.tsym}) · 1 lot = {c.lot} · about {money(cost)} a trip")
        if avail is not None and avail < cost * 1.15:
            raise Stopped(f"Funds {money(avail)} are less than one lot with room ({money(cost * 1.15)}) — add funds")
        if self.held(c.tsym):
            raise Stopped(f"The account already holds {c.tsym} — the test needs a contract it does not hold")
        events = []
        self.used.setdefault(c.tsym, c)
        desk = Desk(self.n, self.ltp, on_event=lambda k, d: events.append((k, d)), poll=0.5)
        desk.stamps = list(self.stamps)                          # one budget of 8 a second for the whole test, not one per part
        desk.start()
        try:
            for i in range(1, trips + 1):
                self.check_stop()
                if not await self._trip(i, desk, c, events):
                    break
                await asyncio.sleep(2)
        finally:
            await desk.stop()
        if self.pnl:
            self.step("B9", None, f"All trips together: {money(sum(self.pnl))} before charges (STT, exchange fees, stamp duty, GST — a few rupees a trip)")

    # ── the whole test ──
    def run(self, parts, trips=1):
        avail, out = None, "done"
        try:
            avail = self.part_read()                            # always first: the session and the funds are needed
            self.check_stop()
            if "never" in parts:
                self.part_never(avail)
                self.check_stop()
                avail = self.funds()[1]
            if "real" in parts:
                asyncio.run(self._real(max(1, min(3, int(trips))), avail))
        except Stopped as e:
            self.step("END", None if str(e) == "Stopped by you" else False, f"The test stopped: {e}")
            out = "stopped"
        except BrokerError as e:
            self.step("END", False, f"The broker said: {e}")
            out = "failed"
        finally:
            self.cleanup()
        return out, self.summary()

    def cleanup(self):
        """however the test ended: nothing of it left open at the broker, nothing of it held (the never part only ever buys, and the
        real part's desk exits in its own finally — this is the last net)"""
        try:
            for o in self.n.orders():
                if o.status == "open" and (o.oid in self.mine or (o.tag or "").startswith(self.tag0)):
                    try:
                        self.act(self.n.cancel, o.oid)
                        self.step("END", None, f"Order {o.oid} of the test was still open — cancelled")
                    except BrokerError:
                        pass
            for tsym, c in self.used.items():
                h = self.held(tsym)
                if h > 0:
                    self.step("END", False, f"{tsym}: {h} still held at the end — selling it back now")
                    self.flatten(c, h)
                elif h < 0:
                    self.step("END", False, f"{tsym}: {h} (short) at the end — close it at the broker now")
        except BrokerError as e:
            self.step("END", False, f"The final check could not read the broker ({e}) — look at its order book and positions")

    def summary(self):
        ok = sum(s["ok"] is True for s in self.steps)
        bad = sum(s["ok"] is False for s in self.steps)
        notes = sum(s["ok"] is None for s in self.steps)
        return {"passed": ok, "failed": bad, "notes": notes, "pnl": round(sum(self.pnl), 2) if self.pnl else None, "tag": self.tag0}
