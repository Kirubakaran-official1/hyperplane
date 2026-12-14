"""Lens Live — the order manager (2026-12-11; owner: "the order manager for all my live … SL, TSL and TP added to the broker the next second
of the entry"). One Desk per broker account, shared by every deployment on it.

  · Pacing: every order action (place / modify / cancel) goes through one queue per account, at most broker.max_ops (8) a second; exits and
    cancels first, then stop changes, then entries. "Rate limited" → wait and try again; "session expired" → sign in again once and try again;
    a network drop → tried again (an order whose answer was lost is found again by its tag in the order book).
  · Entry: a LIMIT at the last price ± the entry buffer (on the contract's tick); not filled after `entry_cancel_s` → cancelled and placed
    again at the new last price, `entry_retries` times every `entry_every_s`. Larger than the freeze quantity → sliced.
  · Protection at the broker, right after the entry fills (the next second): the stop loss as a SL-LIMIT (trigger = the stop, limit = the
    stop ∓ the stop-loss limit buffer), for the filled quantity. The target is watched by Lens while the stop rests (2026-12-14: a second
    closing order for the same quantity is a new short / long sale to the broker — refused for margin, or with the margin, both could fill);
    the target goes to the broker as a LIMIT only when no stop rests (or `tp_with_sl`). The trailing stop MODIFIES the stop order. When
    one of them fills the other is cancelled (one-cancels-other, by Lens). If the stop is touched but its limit is not filled (a fast fall)
    Lens chases it out with exit limits (`ensure_out`).
  · Exit: the leg's stop / target orders are cancelled first, then a LIMIT at the last price ∓ the exit buffer, `exit_retries` times every
    `exit_every_s` — and after that it keeps trying (a position is never left open) and says so.
  · Every action and every status the broker reports goes to `on_event` (the deployment stores it in live_orders)."""
import asyncio
import itertools
import time

from .brokers.base import Network, RateLimited, Rejected, SessionExpired, round_tick

PRI_CANCEL, PRI_EXIT, PRI_STOP, PRI_ENTRY = 0, 1, 2, 3


def slices(qty, c):
    """a quantity in orders of at most the freeze quantity (whole lots)"""
    fz = c.freeze or 0
    if not fz or qty <= fz:
        return [qty]
    lot = c.lot or 1
    per = max(lot, (fz // lot) * lot)
    out = []
    while qty > 0:
        out.append(min(per, qty))
        qty -= out[-1]
    return out


class Leg:
    """one deployment leg's orders at this account"""

    def __init__(self, key, c, side, product):
        self.key, self.c, self.side, self.product = key, c, side, product      # side = the ENTRY side
        self.qty = 0                    # filled at entry, still open
        self.avg = None
        self.sl, self.tp = [], []       # resting protective order ids
        self.sl_level = self.tp_level = None
        self.closed = 0                 # quantity closed by any exit
        self.exit_avg = None
        self.why = None
        self.busy = False               # an exit is working
        self.entering = False           # an entry is working
        self.settled = {}               # protective order id → the fill already counted when the leg was settled
        self.gen = 0                    # the leg's entry number: a re-entry's orders get their own tags (".1", ".2" …)

    def tag(self, part):
        return f"{self.key}:{part}" + (f".r{self.gen}" if self.gen else "")

    @property
    def close_side(self):
        return "S" if self.side == "B" else "B"


class Desk:
    def __init__(self, broker, ltp, on_event=None, poll=1.0, relogin=None):
        """ltp(contract) → the last price now (the hub); on_event(kind, detail); relogin() → signs the broker in again"""
        self.b, self.ltp, self.on_event, self.poll, self.relogin = broker, ltp, on_event or (lambda k, d: None), poll, relogin
        self.q = asyncio.PriorityQueue()
        self.seq = itertools.count()
        self.book = {}                  # oid → OrderState (the broker's latest)
        self.legs = {}                  # key → Leg
        self.stamps = []                # the last second's actions (pacing)
        self.tasks = []
        self.on_protect = None          # (key, "sl" | "tp", qty, avg) — a protective order filled
        self.alive = True
        self.errors = []
        self.last_s = None              # the latest settings seen (the undo of an over-close uses its exit buffer)

    # ── start / stop ──
    def start(self):
        self.tasks = [asyncio.create_task(self._pacer()), asyncio.create_task(self._poller())]

    async def stop(self):
        self.alive = False
        for t in self.tasks:
            t.cancel()

    def ev(self, what, **d):
        try:
            self.on_event(what, d)
        except Exception:                                        # noqa: BLE001 — the log never stops trading
            pass

    # ── the pacer: every action through one queue, ≤ max_ops a second, exits first ──
    async def call(self, pri, fn, *args, again=True):
        """again = False for a new order: a lost answer is never sent again blindly (it may have reached the broker — _place looks for it by
        its tag first); cancels and modifies are safe to repeat"""
        fut = asyncio.get_running_loop().create_future()
        await self.q.put((pri, next(self.seq), fn, args, fut, again))
        return await fut

    async def _pacer(self):
        while self.alive:
            pri, _, fn, args, fut, again = await self.q.get()
            relogged = False
            for attempt in range(6):
                now = time.monotonic()
                self.stamps = [t for t in self.stamps if now - t < 1.0]
                if len(self.stamps) >= self.b.max_ops:
                    await asyncio.sleep(1.0 - (now - self.stamps[0]) + 0.01)
                self.stamps.append(time.monotonic())
                try:
                    res = await asyncio.to_thread(fn, *args)
                    if not fut.done():
                        fut.set_result(res)
                    break
                except RateLimited:
                    await asyncio.sleep(1.0 + attempt)
                except SessionExpired as e:
                    err = e
                    if self.relogin and not relogged:                # signed in again once, then the same action again
                        relogged = True
                        try:
                            await asyncio.to_thread(self.relogin)
                            continue
                        except Exception as e2:                  # noqa: BLE001
                            err = e2
                    if not fut.done():
                        fut.set_exception(err)
                    break
                except Network as e:
                    if attempt >= 2 or not again:
                        if not fut.done():
                            fut.set_exception(e)
                        break
                    await asyncio.sleep(0.5)
                except Exception as e:                           # noqa: BLE001 — Rejected and the rest: the caller decides
                    if not fut.done():
                        fut.set_exception(e)
                    break
            else:
                if not fut.done():
                    fut.set_exception(RateLimited("still rate limited after 6 tries"))

    # ── the order book: polled while anything is open ──
    async def _poller(self):
        while self.alive:
            await asyncio.sleep(self.poll)
            if not any(o.status == "open" for o in self.book.values()):
                continue
            await self.refresh()

    async def refresh(self):
        try:
            rows = await asyncio.to_thread(self.b.orders)
        except Exception as e:                                   # noqa: BLE001
            self.errors = (self.errors + [f"order book: {e}"])[-20:]
            return
        mine = {o.oid: o for o in rows}
        changed = []
        for oid, o in mine.items():                              # 2026-12-13 (regression E51): the whole book first, then the actions —
            old = self.book.get(oid)                             # a stop and a target that changed in the same reading see each other
            if old is None:
                continue
            if (old.status, old.filled) != (o.status, o.filled):
                self.book[oid] = o
                changed.append((oid, o))
        for oid, o in changed:
            self.ev("order", oid=oid, tag=o.tag, status=o.status, filled=o.filled, avg=o.avg, reason=o.reason)
            await self._protect_fill(oid, o)

    async def _protect_fill(self, oid, o):
        """a stop / target that filled: the other one is cancelled (one-cancels-other) and the deployment is told"""
        for L in self.legs.values():
            if oid in L.settled and o.filled > L.settled[oid]:   # a settled leg's protective order filled more afterwards: an over-close
                extra = o.filled - L.settled[oid]
                L.settled[oid] = o.filled
                L.closed += extra
                asyncio.create_task(self._undo(L, extra))
                continue
            which = "sl" if oid in L.sl else "tp" if oid in L.tp else None
            if not which or o.filled <= 0:
                continue
            if o.status != "complete":                           # 2026-12-13 (regression E47): a part filled — the other side may not
                await self._trim(L)                              # cover more than is still held, or it could open an opposite position
                continue
            other = L.tp if which == "sl" else L.sl
            for x in other:
                await self._cancel(x)
            mine = L.sl if which == "sl" else L.tp
            got = [self.book[x] for x in mine if x in self.book]
            if all(g.status == "complete" for g in got):
                every = [self.book[x] for x in L.sl + L.tp if x in self.book]       # the other side's earlier part fills count too
                n = sum(g.filled for g in every)
                avg = sum(g.filled * (g.avg or 0) for g in every) / n if n else None
                L.settled.update({g.oid: g.filled for g in every})   # watched on: a later fill of one of them is an over-close too
                if n > L.qty:                                    # 2026-12-13 (regression E47): both sides filled before Lens could trim
                    asyncio.create_task(self._undo(L, n - L.qty))    # — the extra opened an opposite position: closed at once
                L.closed += n
                L.qty = max(0, L.qty - n)
                L.exit_avg, L.why = avg, which
                L.sl, L.tp = [], []
                if self.on_protect:
                    self.on_protect(L.key, which, n, avg)

    async def _undo(self, L, extra):
        """the leg's stop and target together closed more than it held (a part fill on one side, then the other side, before Lens read the
        book): the account now holds `extra` the opposite way, which no quant asked for — bought / sold back at once with exit limits, said
        in an alert. Tags "<key>:fix<n>.<k>" (the restart recovery counts them)."""
        s = self.last_s or {"exit_buffer_pct": 2.0, "exit_every_s": 1.0, "exit_retries": 3}
        side, c = L.side, L.c
        self.ev("alert", key=L.key, text=f"{c.tsym}: the stop and the target together closed {extra} more than was held — Lens closes that "
                                         f"opposite position now")
        d = 1 if side == "B" else -1
        left, tries = extra, 0
        while left > 0 and tries < 60:
            ltp = self.ltp(c)
            if ltp:
                px = round_tick(ltp * (1 + d * s["exit_buffer_pct"] / 100), c.tick, up=side == "B")
                now = []
                try:
                    for k, part in enumerate(slices(left, c)):
                        now.append(await self._place(PRI_EXIT, L.tag(f"fix{tries}.{k}"), c, side, part, "LMT", px, None, L.product))
                except Rejected as e:
                    self.ev("alert", key=L.key, text=f"Closing the opposite position was refused ({e}) — trying again; check the broker")
                await self._wait(now, float(s["exit_every_s"]))
                for o in now:
                    await self._cancel(o)
                await self._wait(now, 10)
                left -= self._filled(now)[0]
            tries += 1
            if left > 0:
                await asyncio.sleep(float(s["exit_every_s"]) if ltp else 1.0)
        L.why = (L.why or "") + " · an opposite part closed again"
        self.ev("fix", key=L.key, qty=extra - left, left=left)
        if left > 0:
            self.ev("alert", key=L.key, text=f"{c.tsym}: {left} still held the opposite way after {tries} tries — close it at the broker")

    async def _trim(self, L):
        """a stop or target filled in part: the open protective orders on each side are cut down (the last slices first) so that neither side
        covers more than the leg still holds. Only orders with nothing filled are changed (their quantity is then the whole order)."""
        done = sum(self.book[x].filled for x in L.sl + L.tp if x in self.book)
        left = max(0, L.qty - done)
        for ids in (L.sl, L.tp):
            live = [self.book[x] for x in ids if x in self.book and self.book[x].status == "open"]
            excess = sum(o.qty - o.filled for o in live) - left
            for o in reversed(live):
                if excess <= 0:
                    break
                if o.filled:
                    continue
                cut = min(o.qty, excess)
                try:
                    if cut >= o.qty:
                        await self.call(PRI_STOP, self.b.cancel, o.oid)
                        self.ev("cancel", oid=o.oid, tag=o.tag, why="part of the position already closed")
                    else:
                        await self.call(PRI_STOP, self.b.modify, o.oid, L.c, o.qty - cut, o.kind, o.price, o.trigger)
                        self.ev("modify", oid=o.oid, tag=o.tag, qty=o.qty - cut, why="part of the position already closed")
                        o.qty -= cut
                    excess -= cut
                except Rejected as e:
                    self.ev("alert", key=L.key, text=f"Reducing a protective order after a part fill was refused ({e}) — check the broker")

    # ── small steps ──
    async def _place(self, pri, tag, c, side, qty, kind, price, trigger, product):
        try:
            oid = await self.call(pri, self.b.place, c, side, qty, kind, price, trigger, product, tag, again=False)
        except Network:
            await self.refresh_all()
            hit = next((o for o in self.book.values() if o.tag == tag), None)      # the answer was lost: found by its tag
            if hit is None:
                raise
            return hit.oid
        from .brokers.base import OrderState
        self.book[oid] = OrderState(oid=oid, tag=tag, status="open", qty=qty, price=price, trigger=trigger, kind=kind, side=side, tsym=c.tsym)
        self.ev("placed", oid=oid, tag=tag, side=side, qty=qty, kind=kind, price=price, trigger=trigger, tsym=c.tsym)
        return oid

    async def refresh_all(self):
        try:
            rows = await asyncio.to_thread(self.b.orders)
        except Exception:                                        # noqa: BLE001
            return
        for o in rows:
            if o.tag:
                self.book[o.oid] = o

    async def _cancel(self, oid):
        o = self.book.get(oid)
        if o is None or o.status != "open":
            return
        try:
            await self.call(PRI_CANCEL, self.b.cancel, oid)
            self.ev("cancel", oid=oid, tag=o.tag)
        except Rejected:                                         # already filled / cancelled: the book will say
            pass

    async def _wait(self, oids, secs):
        """until every order is finished, or secs passed"""
        end = time.monotonic() + secs
        while time.monotonic() < end:
            await self.refresh()
            if all(self.book[o].status != "open" for o in oids if o in self.book):
                return True
            await asyncio.sleep(min(self.poll, max(0.05, end - time.monotonic())))
        await self.refresh()
        return all(self.book[o].status != "open" for o in oids if o in self.book)

    def _filled(self, oids):
        n = sum(self.book[o].filled for o in oids if o in self.book)
        cost = sum(self.book[o].filled * (self.book[o].avg or 0) for o in oids if o in self.book)
        return n, (cost / n if n else None)

    # ── the deployment's calls ──
    async def enter(self, key, c, side, qty, s, product="M"):
        """→ (filled quantity, average price, why not when short) — limit entries with cancel-after and retries"""
        self.last_s = s
        L = self.legs.get(key)
        if L is not None and (L.qty > 0 or L.entering or L.busy):
            # 2026-12-13 (regression E50): the same leg's entry signal twice — never double the position
            why = "this leg already holds its position — the repeated entry signal was not sent"
            self.ev("alert", key=key, text=f"{c.tsym}: {why}")
            return L.qty, L.avg, why
        if L is None:
            L = self.legs[key] = Leg(key, c, side, product)
        else:                                                    # a re-entry of a closed leg: its own tags
            L.gen += 1
            L.c, L.side, L.product, L.sl, L.tp, L.sl_level, L.tp_level = c, side, product, [], [], None, None
        L.entering = True
        try:
            return await self._enter(L, key, c, side, qty, s, product)
        finally:
            L.entering = False

    async def _enter(self, L, key, c, side, qty, s, product):
        d = 1 if side == "B" else -1
        oids, why = [], ""
        for attempt in range(int(s["entry_retries"]) + 1):
            n, _ = self._filled(oids)
            rem = qty - n
            if rem <= 0:
                break
            ltp = self.ltp(c)
            if not ltp:
                why = "no live price for the contract"
                break
            px = round_tick(ltp * (1 + d * s["entry_buffer_pct"] / 100), c.tick, up=side == "B")
            now = []
            try:
                for k, part in enumerate(slices(rem, c)):
                    now.append(await self._place(PRI_ENTRY, L.tag(f"in{attempt}.{k}"), c, side, part, "LMT", px, None, product))
            except Rejected as e:
                why = f"rejected: {e}"
                oids += now
                break
            oids += now
            await self._wait(now, float(s["entry_cancel_s"]))
            for o in now:
                await self._cancel(o)
            await self._wait(now, 10)
            if self._filled(oids)[0] >= qty or attempt == int(s["entry_retries"]):
                break
            await asyncio.sleep(float(s["entry_every_s"]))
        n, avg = self._filled(oids)
        L.qty, L.avg = n, avg
        if n < qty and not why:
            why = f"only {n} of {qty} filled after {int(s['entry_retries']) + 1} tries"
        self.ev("entry", key=key, qty=qty, filled=n, avg=avg, why=why)
        return n, avg, why

    async def protect(self, key, sl, tp, s):
        """the stop loss (SL-LIMIT) and the target (LIMIT) at the broker for what the leg holds"""
        self.last_s = s
        L = self.legs.get(key)
        if not L or L.qty <= 0:
            return
        cs, c = L.close_side, L.c
        buf = s["sll_buffer_pct"] / 100
        live = lambda ids: [x for x in ids if self.book.get(x) is not None and self.book[x].status == "open"]   # noqa: E731
        if sl is not None and live(L.sl):                        # 2026-12-13: already resting — never a second stop for the same quantity
            sl = None
        if tp is not None and live(L.tp):
            tp = None
        if sl is not None:
            lim = round_tick(sl * (1 - buf), c.tick, up=False) if cs == "S" else round_tick(sl * (1 + buf), c.tick, up=True)
            for k, part in enumerate(slices(L.qty, c)):
                try:
                    L.sl.append(await self._place(PRI_STOP, L.tag(f"sl.{k}"), c, cs, part, "SL-LMT", lim, round_tick(sl, c.tick, up=cs == "B"), L.product))
                except Rejected as e:
                    self.ev("alert", key=key, text=f"The stop loss order was refused ({e}) — Lens watches the stop itself")
            L.sl_level = sl
        if tp is not None and live(L.sl) and not s.get("tp_with_sl", False):
            # 2026-12-14, the first real Flattrade round trip: a target SELL beside the resting stop SELL for the same quantity is a NEW
            # short sale to the broker ("RED:Margin Shortfall:INR 184936.49 Available:INR 881.70") — and with that margin there, a gap through
            # both could fill both (an accidental short). So the stop rests at the broker and Lens watches the target (execute.on_ticks: a
            # touched target with no target order → the leg is taken out at once). tp_with_sl = the old way (both resting; the regression)
            L.tp_level = tp
            tp = None
        if tp is not None:
            for k, part in enumerate(slices(L.qty, c)):
                try:
                    L.tp.append(await self._place(PRI_STOP, L.tag(f"tp.{k}"), c, cs, part, "LMT", round_tick(tp, c.tick, up=cs == "B"), None, L.product))
                except Rejected as e:
                    self.ev("alert", key=key, text=f"The target order was refused ({e}) — Lens watches the target itself")
            L.tp_level = tp

    def protected(self, key):
        """(stop at the broker?, target at the broker?)"""
        L = self.legs.get(key)
        if not L:
            return False, False
        live = lambda ids: bool(ids) and all(self.book.get(o) is not None and self.book[o].status == "open" for o in ids)   # noqa: E731
        return live(L.sl), live(L.tp)

    async def move_sl(self, key, sl, s):
        """the trailing stop moved: the stop order modified (never back)"""
        L = self.legs.get(key)
        if not L or not L.sl or L.sl_level is None:
            return
        cs, c = L.close_side, L.c
        if (cs == "S" and sl <= L.sl_level) or (cs == "B" and sl >= L.sl_level):
            return
        buf = s["sll_buffer_pct"] / 100
        lim = round_tick(sl * (1 - buf), c.tick, up=False) if cs == "S" else round_tick(sl * (1 + buf), c.tick, up=True)
        trig = round_tick(sl, c.tick, up=cs == "B")
        for oid in list(L.sl):
            o = self.book.get(oid)
            if not o or o.status != "open":
                continue
            try:
                await self.call(PRI_STOP, self.b.modify, oid, c, o.qty - o.filled, "SL-LMT", lim, trig)
                o.price, o.trigger = lim, trig
                self.ev("modify", oid=oid, tag=o.tag, price=lim, trigger=trig)
            except Rejected as e:
                self.ev("alert", key=key, text=f"Moving the stop to ₹{sl:,.2f} was refused ({e})")
        L.sl_level = sl

    async def exit(self, key, s, why, max_tries=None):
        """close what the leg holds: its stop / target cancelled first, then exit limits until it is out → (closed quantity, average)"""
        L = self.legs.get(key)
        if not L:
            return 0, None
        if L.busy:
            return 0, None
        L.busy = True
        try:
            for oid in L.sl + L.tp:
                await self._cancel(oid)
            await self._wait(L.sl + L.tp, 10)
            n_prot, avg_prot = self._filled(L.sl + L.tp)                # a protective order that filled meanwhile counts
            L.qty = max(0, L.qty - n_prot)
            L.sl, L.tp = [], []
            # 2026-12-12 (owner: "if I closed it by hand, do not place the exit again"): never more than the account holds in this contract
            # in the leg's direction — an exit can never turn into a new (short) position
            have = await self.held(L)
            if have is not None and have < L.qty:
                gone = L.qty - max(0, have)
                L.qty = max(0, have)
                self.ev("manual_close", key=key, qty=gone, text=f"{gone} of {L.c.tsym} already closed at the broker (by hand?) — not sold again")
            cs, c = L.close_side, L.c
            d = 1 if cs == "B" else -1
            oids, tries, warned = [], 0, False
            while L.qty > 0:
                ltp = self.ltp(c)
                if ltp:
                    px = round_tick(ltp * (1 + d * s["exit_buffer_pct"] / 100), c.tick, up=cs == "B")
                    now = []
                    try:
                        for k, part in enumerate(slices(L.qty, c)):
                            now.append(await self._place(PRI_EXIT, L.tag(f"out{tries}.{k}"), c, cs, part, "LMT", px, None, L.product))
                    except Rejected as e:
                        self.ev("alert", key=key, text=f"An exit order was refused ({e}) — trying again")
                    oids += now
                    await self._wait(now, float(s["exit_every_s"]))
                    for o in now:
                        await self._cancel(o)
                    await self._wait(now, 10)
                    n, _ = self._filled(now)
                    L.qty = max(0, L.qty - n)
                tries += 1
                if L.qty > 0 and tries > int(s["exit_retries"]) and not warned:
                    warned = True
                    self.ev("alert", key=key, text=f"The exit is not filled after {tries} tries — Lens keeps trying; check the broker")
                if max_tries is not None and tries >= max_tries:
                    break
                if L.qty > 0:
                    await asyncio.sleep(float(s["exit_every_s"]) if ltp else 1.0)
            n, avg = self._filled(oids)
            tot = n + n_prot
            avg_all = ((n * (avg or 0)) + n_prot * (avg_prot or 0)) / tot if tot else None
            L.closed += tot
            L.exit_avg, L.why = avg_all, why
            self.ev("exit", key=key, closed=tot, avg=avg_all, why=why, left=L.qty)
            return tot, avg_all
        finally:
            L.busy = False

    async def ensure_out(self, key, s, grace=3.0):
        """Lens saw the stop / target touched: if the broker's order has not filled within `grace` seconds (a stop-limit jumped over its
        limit), the leg is chased out with exit limits"""
        await asyncio.sleep(grace)
        await self.refresh()
        L = self.legs.get(key)
        if L and L.qty > 0 and not L.busy:
            self.ev("alert", key=key, text="The stop was touched but the broker's stop order is not filled — Lens exits the leg itself")
            await self.exit(key, s, "stop loss (chased)")

    async def held(self, L):
        """what the account holds now in L's contract, in L's direction (a buy leg: the long quantity; a sell leg: the short one) — None when
        the broker cannot be read (then nothing is capped: the old way)"""
        try:
            got = await asyncio.to_thread(self.b.positions)
        except Exception:                                        # noqa: BLE001
            return None
        net = int(got.get(L.c.tsym, 0))
        return net if L.side == "B" else -net

    async def reconcile(self, expected):
        """the broker's net positions vs what Lens holds ({tsym: net}) → the differences (and what was read, for sync_positions)"""
        try:
            got = await asyncio.to_thread(self.b.positions)
        except Exception as e:                                   # noqa: BLE001
            return {"error": str(e)}
        diff = {k: (expected.get(k, 0), got.get(k, 0)) for k in set(expected) | set(got) if expected.get(k, 0) != got.get(k, 0)}
        return {"diff": diff, "got": got}

    async def sync_positions(self, got):
        """2026-12-12: a contract Lens holds that the account no longer holds in that direction — closed by hand at the broker — on TWO checks
        in a row (a fill the position book has not shown yet is never taken for it): its resting stop / target are cancelled (left there they
        could open a short) and the legs count as closed; nothing is sent. Returns the keys closed so."""
        if not hasattr(self, "_gone"):
            self._gone = {}
        by = {}
        for k, L in self.legs.items():
            if L.qty > 0 and not L.busy:
                by.setdefault((L.c.tsym, L.side), []).append((k, L))
        out, seen = [], set()
        for (tsym, side), legs in by.items():
            net = int(got.get(tsym, 0))
            have = net if side == "B" else -net
            if have > 0:
                if have < sum(L.qty for _, L in legs):
                    self.ev("alert", key=legs[0][0], text=f"{tsym}: the account holds {have}, Lens's legs {sum(L.qty for _, L in legs)} — part was closed "
                                                       "outside Lens; Lens never sells more than the account holds")
                continue
            seen.add((tsym, side))
            if self._gone.get((tsym, side), 0) < 1:              # the first time: wait for the next check
                self._gone[(tsym, side)] = 1
                continue
            for k, L in legs:
                ids = L.sl + L.tp
                for oid in ids:
                    await self._cancel(oid)
                gone, L.qty = L.qty, 0
                L.sl, L.tp, L.why = [], [], "closed at the broker"
                L.closed += gone
                self.ev("manual_close", key=k, qty=gone, text=f"{gone} of {tsym} closed at the broker (not by Lens) — its stop / target cancelled, "
                                                             "nothing sent")
                out.append(k)
        self._gone = {x: v for x, v in self._gone.items() if x in seen}
        return out
