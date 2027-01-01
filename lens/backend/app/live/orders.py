"""Lens Live — the order manager (2026-12-11; owner: "the order manager for all my live … SL, TSL and TP added to the broker the next second
of the entry"). One Desk per broker account, shared by every deployment on it.

  · Pacing: every order action (place / modify / cancel) goes through one queue per account, at most broker.max_ops (10) a second; exits and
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
  · Exit: the leg's stop / target orders are cancelled first, then a LIMIT at the last price ∓ the exit buffer, at most `exit_retries` + 1
    times every `exit_every_s`. Before EVERY try the broker's position is read again: nothing held (closed by hand) → no order; positions
    that cannot be read → Lens stops. Two refusals, or the tries used up → Lens STOPS for that leg, says so, and (not filled only) puts the
    stop back at the broker. It never keeps trying for ever.
  · SAFETY LIMITS (2026-12-14, after an exit loop sent ~1,000 refused orders to Flattrade for a position the owner had closed by hand): Lens
    STOPS sending new orders for the whole account (`halt`) — and never starts again by itself (Lens → Brokers → Resume orders) — when the
    broker refuses `MAX_REFUSED_IN_ROW` orders in a row, when more than `MAX_NEW_PER_MIN` new orders a minute or `MAX_NEW_PER_DAY` a day would
    go out, when the broker's session ends (signed out at the broker: Lens never signs in again by itself), when the account is removed /
    signed out / stopped in Lens. A leg sends at most `MAX_NEW_PER_LEG` new orders. A stopped / deleted deployment's legs send nothing more
    (`forget`). Cancels still go out (they only take risk away); resting stop losses stay at the broker.
  · A LOST ANSWER (2026-12-14, the random regression): a new order whose answer never came is looked for in the order book by its tag (never
    sent again blindly). Book read twice without it → it never reached the broker (treated as not sent). Book unreadable → Lens does not
    know whether it is live: it STOPS for the account (`halt`) and the leg is "in doubt" (no new entry for it) until the book shows the order
    (adopted: tracked, an entry's fill counted, an open entry cancelled) or shows it never arrived. Every order an entry / exit placed is
    waited for and cancelled before the call returns, also when a later slice failed — no order is left working that Lens does not count.
  · Lens's own closing order (exit, stop, target) that filled after the owner closed the position by hand leaves the account holding the
    other way: only what Lens itself closed is bought / sold back at once (bounded) — or, when Lens cannot (stopped, positions unreadable),
    an alert names it.
  · Every action and every status the broker reports goes to `on_event` (the deployment stores it in live_orders)."""
import asyncio
import itertools
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .brokers.base import BrokerError, Network, RateLimited, Rejected, SessionExpired, covers, round_tick

PRI_CANCEL, PRI_EXIT, PRI_STOP, PRI_ENTRY = 0, 1, 2, 3
SHORT = re.compile("margin|shortfall|insufficient|fund", re.I)      # the broker's words for "not enough money"
MAX_REFUSED_IN_ROW = 3          # refusals in a row at one account → no more orders for it
MAX_NEW_PER_MIN = 30            # new orders a minute at one account (a normal trade needs a handful)
MAX_NEW_PER_DAY = 300           # … a day
MAX_NEW_PER_LEG = 40            # … for one leg (entries + stop + exits of one entry; a re-entry starts again)
# 2026-12-17 (owner: "even 100 portfolios and 1,000 quants — all through the Lens order manager, 10 orders a second"): the account caps above are
# for ONE deployment; an account serving n deployments allows 10 new orders a minute and 60 a day for each (never under the caps above, never
# over what the pace itself allows: max_ops × 60 a minute). A runaway loop is still caught per leg (MAX_NEW_PER_LEG) and by refusals in a row
PER_DEP_MIN, PER_DEP_DAY = 10, 60
MAX_EXIT_REFUSALS = 2           # an exit refused twice → Lens stops trying that leg
# 2026-12-26 (the full audit): a large order goes out in slices below the freeze quantity — the caps count DECISIONS, so its first slice only
# (NIFTY 100 lots = 4 slices: two such quants reached "30 a minute" on an ordinary entry and the whole account stopped); every slice still
# counts against this hard ceiling. And the last fifth of the minute / day caps is for exits and stops: entries are refused before it
MAX_SLICES = 10                 # slices a decision, on average
EXIT_ROOM = 0.2
UNSURE_S = 60.0                 # an entry whose end the order book does not tell: asked this long before the entry gives up (no second order)
STALE_S = 20.0                  # an exit's price: the live price older than this → the broker's own last price is asked too


class Shared:
    """one read of the broker at a time, shared by everyone who asked before it began (2026-12-26: several reads at once came back in any
    order — an older order book after a newer one opened a finished order again — and ten legs leaving together asked ten times)"""

    def __init__(self, fn):
        self.fn, self.lock, self.asked, self.got, self.res = fn, None, 0, 0, None

    async def __call__(self):
        self.asked += 1
        mine = self.asked
        if self.lock is None:
            self.lock = asyncio.Lock()
        async with self.lock:
            if self.got < mine:
                upto = self.asked
                self.res = await self.fn()
                self.got = upto
            return self.res


class Stopped(Rejected):
    """Lens itself did not send the order — a safety limit, a stopped deployment (nothing reached the broker)"""


CLOSED = "the market is closed"


class Halted(Stopped):
    """Lens stopped sending orders for the whole account (a safety limit, the owner's Stop, the account removed / signed out)"""


def per_order(lot, fz):
    """the most one order may carry (owner 2026-12-20: "all the trades through the order manager — 10 orders a second + the freeze quantity
    per order"): whole lots, STRICTLY below the freeze quantity — the exchange's lists give the first quantity it refuses (BANKNIFTY 601 →
    600, NIFTY 1756 → 1755 = 27 lots of 65). `lot` and `fz` in the broker's own units (see freeze_units). None = no freeze known."""
    lot = int(lot or 1)
    if not fz:
        return None
    return max(lot, ((int(fz) - 1) // lot) * lot)


def freeze_units(r):
    """a live_instruments row → its freeze quantity in the broker's units: Dhan's list counts MCX in lots (SILVER 20), Shoonya / Flattrade
    order MCX in units (SILVER 30 a lot) — so an MCX freeze is × the Noren lot; NFO / BFO are already in units"""
    fz = r.get("freeze_qty")
    if not fz:
        return None
    return int(fz) * int(r.get("noren_lot") or 1) if r.get("exch") == "MCX" else int(fz)


def slices(qty, c):
    """a quantity in orders of at most per_order (whole lots, below the freeze quantity)"""
    per = per_order(c.lot, c.freeze)
    if not per or qty <= per:
        return [qty]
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
        self.cut = 0                    # of it today, closed NOT by Lens (by hand at the broker): no order of Lens's shows it — kept with what is held
        #                                 (execute.keep) and taken off again after a rebuild / restart (2026-12-26, case 22065)
        self.exit_avg = None
        self.why = None
        self.busy = False               # an exit is working
        self.entering = False           # an entry is working
        self.settled = {}               # protective order id → the fill already counted when the leg was settled
        self.gen = 0                    # the leg's entry number: a re-entry's orders get their own tags (".1", ".2" …)
        self.sent = 0                   # new orders sent for this entry of the leg (MAX_NEW_PER_LEG)
        self.stuck = None               # why Lens stopped working this leg (it sends nothing more for it)
        self.dead = False               # its deployment was stopped / deleted
        self.prot_n = 0                 # stop / target sets placed for this entry: each set gets its own tags (sl.0, sl1.0 …) — a tag is one order
        self.doubt = None               # why Lens is not sure what the account holds for this leg (a lost order): no new ENTRY until cleared
        self.found_in = []              # entry orders whose lost answer turned up while the entry was still working (counted by _enter)
        self.doubt_found = False        # a lost order of this leg DID reach the broker (the doubt is cleared only by the owner's Resume)
        self.waits = None               # an exit decided while the account was on hold: its stop kept, the exit sent on Resume
        self.fix_n = 0                  # close-back tries so far (each has its own tag: fix0.0, fix1.0 …)
        self.out_n = 0                  # exit tries so far (each has its own tag, also after a restart: out0.0, out1.0 …)
        self.kind = None                # what kind of reason `stuck` is (execute.Exec tries again by itself for those that pass)
        self.work = {"in": [], "out": []}      # the orders working now, their fills not counted in qty yet (_now)
        self.filled_at = 0.0            # when its entry filled (the position book shows it a moment later)
        self.fix_lock = None            # one close-back at a time for this leg (asyncio.Lock, made when first needed)
        self.prot_lock = None           # one stop / target placing at a time for this leg (2026-12-14, chaos seed 24456: two protect calls
        #                                 at once each saw no target resting yet and each placed one — three targets for one position)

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
        self.ex = ThreadPoolExecutor(6, thread_name_prefix="desk")     # its own threads: a broker that does not answer holds up nobody else
        self.renew = None               # async fn(client) → True when Lens has a newer sign-in than that client's (paper.live_exec)
        self.ready = True               # False: just started, not every quant's legs are known yet (paper.minute sets it)
        self.age = None                 # fn(contract) → how old its live price is (seconds)
        self.refresh = Shared(self._refresh)
        self.read_positions = Shared(self._positions)
        self.bg = set()                 # background checks / close-backs (kept referenced: asyncio keeps only weak references to tasks)
        self.on_protect = None          # (key, "sl" | "tp", qty, avg) — a protective order filled
        self.on_adopted = None          # (key, qty held) — a lost / uncancelled order's later fill counted into its leg
        self.alive = True
        self.errors = []
        self.last_s = None              # the latest settings seen (the undo of an over-close uses its exit buffer)
        self.halted = None              # why Lens stopped sending orders for this account (None = sending)
        self.on_halt = None             # fn(why) — kept in the database, so a restart does not start sending again
        self.new_times = []             # the last minute's new orders
        self.day_n = ["", 0]            # [day, new orders that day]
        self.slice_n = 0                # further slices of the same orders that day (MAX_SLICES)
        self.refused_row = 0            # the broker's refusals in a row
        self.dead = set()               # deployment ids stopped / deleted: their legs send nothing
        self.paused = None              # why orders wait (the account signed out in Lens) — lifted by itself on the next sign-in
        self.halted_at = None
        self.lost = {}                  # tag → [leg key, successful book reads without it] — new orders whose answer was lost, fate unknown
        self.waiting = {}               # leg key → a coroutine factory: exits that wait for Resume / the next sign-in (kick_waiting)
        self.cx = set()                 # oids Lens itself asked the broker to cancel — any other cancel of a stop / target = done at the broker
        self.adopt = {}                 # oid → [leg key, filled already counted]: an order Lens no longer waits for (a lost one found in the book,
        #                                 one that could not be cancelled) — the rest of its fill is counted into its leg once it is finished
        self.max_row, self.max_min, self.max_day, self.max_leg = MAX_REFUSED_IN_ROW, MAX_NEW_PER_MIN, MAX_NEW_PER_DAY, MAX_NEW_PER_LEG
        self.users = set()              # the deployments this account's desk serves (their number sets the caps — `use`)
        self.clock = None               # fn(exchange) → its session by the clock (None = always: the tests)
        self.hours = None               # fn(exchange, minutes of grace) → is that market trading now? (None = always: the tests). 2026-12-26, a
        #                                 position held overnight: its DAY stop ends with the session, the position book is reset at night and
        #                                 the session ends early in the morning — none of that is "closed by hand" or a reason to stop the account

    # ── start / stop ──
    def start(self):
        self.tasks = [asyncio.create_task(self._always(self._pacer)), asyncio.create_task(self._always(self._poller))]

    async def _always(self, fn):
        """the pacer / the poller, started again if it ever fails (without the pacer no order of the account would leave any more)"""
        while self.alive:
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception as e:                               # noqa: BLE001
                self.errors = (self.errors + [f"{fn.__name__}: {type(e).__name__}: {e}"])[-20:]
                await asyncio.sleep(0.2)

    # ── talking to the broker ──
    async def _io(self, name, *args):
        """one call of the broker's client on the desk's own threads. "Session expired" may only mean that somebody just signed in again (each new
        sign-in ends the one before): the newer session is taken and the call made once more"""
        loop, b = asyncio.get_running_loop(), self.b
        try:
            return await loop.run_in_executor(self.ex, getattr(b, name), *args)
        except SessionExpired:
            if not await self._renewed(b):
                raise
            return await loop.run_in_executor(self.ex, getattr(self.b, name), *args)

    async def _renewed(self, b):
        """is there a newer session than client b's? (never signs in by itself: it only takes a sign-in the owner / the 08:00 sign-in made)"""
        if self.b is not b:
            return True
        if self.renew is None:
            return False
        try:
            return bool(await self.renew(b))
        except Exception as e:                                   # noqa: BLE001
            self.errors = (self.errors + [f"renew: {type(e).__name__}: {e}"])[-20:]
            return False

    async def _positions(self):
        """→ ({symbol: net}, None) or (None, the error)"""
        try:
            return await self._io("positions"), None
        except SessionExpired as e:
            return None, e
        except Exception as e:                                   # noqa: BLE001
            return None, e

    def _now(self, L):
        """what the leg holds this moment: counted + what its working orders filled and nobody counted yet"""
        n = L.qty + self._filled(L.work["in"])[0] - self._filled(L.work["out"])[0]
        return max(0, n - sum(self.book[x].filled for x in L.sl + L.tp if x in self.book))

    def _mine(self, got, L):
        """the account's net in L's contract → what of it is L's side. Another quant of this account holding the same contract the OTHER way
        nets it out at the broker (one bought 65, the other sold 65: net 0) — that is not "closed by hand" (2026-12-26)"""
        net = int(got.get(L.c.tsym, 0))
        have = net if L.side == "B" else -net
        rel = self.__dict__.get("released", {}).get(L.c.tsym, 0)  # (left here by a quant that moved to another account, not closed by hand yet)
        other = abs(rel) if rel and (rel > 0) != (L.side == "B") else 0
        return have + other + sum(self._now(o) for o in self.legs.values() if o is not L and o.c.tsym == L.c.tsym and o.side != L.side)

    async def price(self, c):
        """the price an exit goes by: the live one; missing or old (the feeds away, a contract without trades) → the broker's own last price"""
        p = self.ltp(c)
        old = self.age(c) if self.age is not None and p else 0.0
        if p and (old is None or old < STALE_S):
            return p
        try:
            for r in await self._io("position_rows"):
                if r.get("tsym") == c.tsym and float(r.get("lp") or 0) > 0:
                    return float(r["lp"])
        except Exception as e:                                   # noqa: BLE001 — then the last live price
            self.errors = (self.errors + [f"last price: {type(e).__name__}: {e}"])[-20:]
        return p

    async def stop(self):
        self.alive = False
        for t in self.tasks + list(self.bg):
            t.cancel()
        self.ex.shutdown(wait=False)

    def trading(self, exch, grace=0):
        return True if self.hours is None else bool(self.hours(exch, grace))

    def takes(self, exch):
        """does the exchange take orders now? By the CLOCK alone — no price yet (a restart, the feeds away) never holds an exit back"""
        return True if self.clock is None else bool(self.clock(exch))

    def _exch_of(self, o):
        L = self._leg_of(o.tag)
        return L.c.exch if L is not None else None

    def _spawn(self, coro):
        """a background step (an opposite-position check, a close-back, cancels after a halt): kept referenced until it ends — a task
        only weakly referenced can be collected while it waits (2026-12-14: "Task was destroyed but it is pending" in the random test)"""
        try:
            t = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return None
        self.bg.add(t)
        t.add_done_callback(self.bg.discard)
        return t

    # ── the safety stops ──
    @property
    def blocked(self):
        """why no new order may leave now (None = sending)"""
        return self.halted or self.paused

    def halt(self, why, persist=True):
        """no new order (or modify) leaves for this account from now on; open ENTRY orders are cancelled; resting stop losses stay"""
        if self.halted:
            return False
        self.halted, self.halted_at = why, time.time()
        self.ev("halted", why=why)
        self.ev("alert", text=f"Lens STOPPED sending orders for this account — {why}. Resting stop losses stay at the broker. Check the "
                              "broker; Lens → Brokers → Resume orders only when it is safe.")
        if persist and self.on_halt:
            try:
                self.on_halt(why)
            except Exception:                                    # noqa: BLE001
                pass
        self._spawn(self._cancel_entries())
        return True

    async def _cancel_entries(self):
        try:
            for o in list(self.book.values()):
                if o.status == "open" and ":in" in (o.tag or ""):
                    await self._cancel(o.oid)
        except Exception as e:                                   # noqa: BLE001 — a background task: never an unhandled error
            self.errors = (self.errors + [f"cancel entries: {e}"])[-20:]

    def resume(self, broker=None):
        """the owner's Resume orders (Lens → Brokers): sending again, with the account's current session. A leg in doubt (a lost order the
        order book has not shown yet) stays in doubt — no new entry for it — until the book answers"""
        if broker is not None:
            self.b = broker
        self.halted, self.halted_at, self.refused_row, self.new_times = None, None, 0, []
        self.resumes = getattr(self, "resumes", 0) + 1            # (the exits Lens had given up are tried again: execute.tend, case 53800)
        waiting = {k for k, _ in self.lost.values()}
        for k, L in self.legs.items():
            if L.doubt and k not in waiting:
                L.doubt, L.doubt_found = None, False
        self.ev("resumed")
        self.kick_waiting()

    def kick_waiting(self):
        """2026-12-14 (live test on Flattrade, deployment 63): the exits decided while the account was on hold (Stop all orders) or signed
        out go out now — each reads the position first, as every exit does (closed by hand meanwhile → nothing is sent)"""
        if self.blocked:
            return
        w, self.waiting = self.waiting, {}
        self._spawn(self._sweep_signed())
        for k, fn in w.items():
            L = self.legs.get(k)
            if L is not None and not L.dead and L.qty > 0:
                self._spawn(fn())

    def forget(self, dep_id):
        """a deployment stopped / deleted: its legs send nothing more (a running exit loop ends at its next try)"""
        dep = str(dep_id)
        self.dead.add(dep)
        for k, L in self.legs.items():
            if k.split(":")[0] == dep:
                L.dead = True

    def _leg_of(self, tag):
        return self.legs.get(":".join(str(tag).split(":")[:3]))

    def _may_send(self, tag):
        """before a NEW order: every safety limit (raises Stopped / Halted — nothing is sent)"""
        if self.blocked:
            raise Halted(self.blocked)
        dep = str(tag).split(":")[0]
        L = self._leg_of(tag)
        if dep in self.dead or (L is not None and L.dead):
            raise Stopped("its deployment was stopped or deleted — nothing more is sent for it")
        if L is not None and not self.takes(L.c.exch):
            raise Stopped(CLOSED)
        if L is not None and L.stuck:
            raise Stopped(f"Lens stopped working this leg ({L.stuck})")
        if L is not None and L.doubt and str(tag).split(":")[3:4] and str(tag).split(":")[3].startswith("in"):
            raise Stopped(f"no new entry for this leg — {L.doubt}")
        now = time.monotonic()
        self.new_times = [x for x in self.new_times if now - x < 60]
        part = str(tag).split(":")[3] if len(str(tag).split(":")) > 3 else ""
        more = part.split(".")[1:2] not in ([], ["0"])           # a further slice of the same decision
        if more:
            self.slice_n += 1
            if self.slice_n < self.max_day * MAX_SLICES:
                return
        if part.startswith("in") and self.max_min >= 10 and (len(self.new_times) >= self.max_min * (1 - EXIT_ROOM)
                                                             or self.day_n[0] == time.strftime("%Y-%m-%d") and self.day_n[1] >= self.max_day * (1 - EXIT_ROOM)
                                                             and self.max_day >= 10):
            raise Stopped("too many new orders at this account now (a safety limit) — what is left of it is kept for exits and stops")
        if len(self.new_times) >= self.max_min:
            self.halt(f"more than {self.max_min} new orders in one minute (a safety limit)")
            raise Halted(self.halted)
        day = time.strftime("%Y-%m-%d")
        if self.day_n[0] != day:
            self.day_n, self.slice_n = [day, 0], 0
        if self.day_n[1] >= self.max_day:
            self.halt(f"{self.max_day} new orders today (a safety limit)")
            raise Halted(self.halted)
        if L is not None and L.sent >= self.max_leg:
            L.stuck = f"{self.max_leg} orders for one leg (a safety limit)"
            self.ev("alert", key=L.key, text=f"{L.c.tsym}: Lens stopped working this leg — {L.stuck}. Check the broker.")
            raise Stopped(L.stuck)
        self.new_times.append(now)
        self.day_n[1] += 1
        if L is not None:
            L.sent += 1

    def covered(self, L):
        """is something sold on this account that this bought leg covers?"""
        return any(x.side == "S" and x.qty > 0 and covers(L.c.tsym, x.c.tsym) for x in self.legs.values())

    def _refused(self, tag, reason):
        """the broker refused an order (at once, or in the order book after taking it). 2026-12-15 (owner's live CRUDEOILM at Shoonya: three
        entries refused for margin stopped the whole account until Resume): a refused ENTRY is not counted — it is never sent again
        (Desk._enter) and the deployment waits for its next entry signal (execute.Exec._wait_next). Stops, targets, exits and fixes still
        count: refusals of those in a row stop the account (the 14 Dec runaway exit)"""
        parts = str(tag).split(":")
        if len(parts) > 3 and parts[3].startswith("in"):
            return
        L = self._leg_of(tag)
        if L is not None and not self.trading(L.c.exch):         # (it reached the broker a moment after the close: no reason to stop the account)
            return
        if L is not None and L.side == "B" and parts[3:] and parts[3].startswith("out") and SHORT.search(reason or "") and self.covered(L):
            return                                               # 2026-12-31: the margin of the sold leg it covers — not a fault of the account (execute.exit_leg)
        self.refused_row += 1
        if self.refused_row >= self.max_row:
            self.halt(f"the broker refused {self.refused_row} orders in a row (last: {reason or 'no reason given'})")

    def ev(self, what, **d):
        try:
            self.on_event(what, d)
        except Exception:                                        # noqa: BLE001 — the log never stops trading
            pass

    def use(self, dep_id):
        """a deployment trades through this desk: the account's minute / day caps grow with the deployments it serves"""
        self.users.add(dep_id)
        self.dead.discard(str(dep_id))                           # stopped, then started again (2026-12-26): its orders may go again
        n = max(1, len(self.users))
        self.max_min = min(int(self.b.max_ops) * 60, max(MAX_NEW_PER_MIN, PER_DEP_MIN * n))
        self.max_day = max(MAX_NEW_PER_DAY, PER_DEP_DAY * n)

    # ── the pacer: every action through one queue, ≤ max_ops a second, exits first ──
    async def call(self, pri, fn, *args, again=True, gate=None):
        """again = False for a new order: a lost answer is never sent again blindly (it may have reached the broker — _place looks for it by
        its tag first); cancels and modifies are safe to repeat. gate() → an exception (nothing sent) or None — asked right before EVERY
        attempt, also after a rate-limit wait (2026-12-14: an entry waiting out "too many requests" went out after Stop / a stopped deployment)"""
        fut = asyncio.get_running_loop().create_future()
        await self.q.put((pri, next(self.seq), fn, args, fut, again, gate))
        return await fut

    async def _pacer(self):
        while self.alive:
            pri, _, fn, args, fut, again, gate = await self.q.get()
            if self.blocked and getattr(fn, "__name__", "") == "place":
                # 2026-12-14: new orders queued before the stop never leave after it (cancels, and the trim of a part-filled stop, go on —
                # they only take risk away; a trailing move checks the stop itself)
                if not fut.done():
                    fut.set_exception(Halted(self.blocked))
                continue
            for attempt in range(6):
                own = getattr(fn, "__self__", None)
                if own is not None and own is not self.b and callable(getattr(self.b, getattr(fn, "__name__", ""), None)):
                    fn = getattr(self.b, fn.__name__)            # signed in again while it waited: the new session's client
                now = time.monotonic()
                self.stamps = [t for t in self.stamps if now - t < 1.0]
                if len(self.stamps) >= self.b.max_ops:
                    await asyncio.sleep(1.0 - (now - self.stamps[0]) + 0.01)
                try:
                    no = gate() if gate is not None else None
                except Exception as e:                           # noqa: BLE001 — its caller must never wait for ever
                    no = e
                if no is not None:                               # stopped / no longer wanted while it waited: never sent
                    if not fut.done():
                        fut.set_exception(no)
                    break
                try:
                    try:
                        res = await asyncio.get_running_loop().run_in_executor(self.ex, fn, *args)
                    finally:                                     # 2026-12-26 (regression E37): its second counts from the broker's ANSWER — it
                        self.stamps.append(time.monotonic())     # arrived before that, so a slow first order never makes 11 in one second there
                    if not fut.done():
                        fut.set_result(res)
                    break
                except RateLimited:
                    await asyncio.sleep(1.0 + attempt)
                except SessionExpired as e:
                    # 2026-12-14: the owner signed out at the broker to stop a runaway exit, and Lens signed in again by itself and went on.
                    # A session that ended = Lens stops sending orders for the account (never signs in again by itself); a cancel still
                    # may go after the owner signs in again in Lens (Resume orders). 2026-12-26: a newer sign-in made in Lens (each one ends the
                    # one before) is not "signed out": its session is taken and the action goes on
                    if attempt < 3 and await self._renewed(getattr(fn, "__self__", self.b)):
                        continue
                    self.halt(f"the broker's session ended ({e}) — signed out at the broker?")
                    if not fut.done():
                        fut.set_exception(e)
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
            await asyncio.sleep(self.poll if not self.halted else max(self.poll, 10.0))   # stopped: the book is read every 10 s only
            # (an order of a market that closed over 3 minutes ago is not asked for again: it ended with the day)
            if not any(o.status == "open" and (self._exch_of(o) is None or self.trading(self._exch_of(o), 3)) for o in list(self.book.values())) \
                    and not self.lost:
                continue
            await self.refresh()

    async def _refresh(self):
        """the order book read once (Desk.refresh = the shared one) → True when it was read"""
        try:
            rows = await self._io("orders")
        except SessionExpired as e:
            self.halt(f"the broker's session ended ({e}) — signed out at the broker?")
            return False
        except Exception as e:                                   # noqa: BLE001
            self.errors = (self.errors + [f"order book: {e}"])[-20:]
            return False
        if self.lost:
            await self._resolve_lost(rows)
        await self._apply(rows)
        return True

    async def _apply(self, rows):
        """a reading of the order book → Lens's book, and what follows from each change. Never backwards (2026-12-26): a finished order stays
        finished and a fill is never taken back, whatever an older answer says"""
        mine = {o.oid: o for o in rows}
        changed = []
        for oid, o in mine.items():                              # 2026-12-13 (regression E51): the whole book first, then the actions —
            old = self.book.get(oid)                             # a stop and a target that changed in the same reading see each other
            if old is None or old.status != "open" and o.status == "open" or o.filled < old.filled:
                continue
            if (old.status, old.filled) != (o.status, o.filled):
                self.book[oid] = o
                changed.append((oid, o))
        for oid, o in changed:
            self.ev("order", oid=oid, tag=o.tag, status=o.status, filled=o.filled, avg=o.avg, reason=o.reason)
            if o.status == "rejected":
                self._refused(o.tag, o.reason)
            elif o.status == "cancelled" and oid not in self.cx and not o.filled:
                self._cancelled_outside(oid, o)
            elif o.filled > 0:
                self.refused_row = 0
            await self._protect_fill(oid, o)
        for oid in [x for x in self.adopt if x in self.book and self.book[x].status != "open"]:
            self._count_adopted(oid)

    async def _resolve_lost(self, rows):
        """a successful read of the order book: each lost order is either in it (it reached the broker — adopted, so Lens counts and tracks
        it) or, on two reads without it, it never arrived (forgotten). A leg whose lost orders are all resolved is no longer in doubt only if
        none reached the broker (one that did: the owner checks, then Resume orders)."""
        by_tag = {o.tag: o for o in rows if o.tag}
        for tag, v in list(self.lost.items()):
            key = v[0]
            L = self.legs.get(key)
            o = by_tag.get(tag)
            if o is None:
                v[1] += 1
                if v[1] >= 2:
                    del self.lost[tag]
                    self.ev("lost_order", tag=tag, found=False, text=f"{tag}: the order whose answer was lost is not in the broker's order "
                                                                    "book — it never reached the broker")
                    if L is not None and L.doubt and not any(k == key for k, _ in self.lost.values()) and not L.found_in \
                            and not any(v[0] == key for v in self.adopt.values()) and not L.doubt_found:
                        L.doubt = None
                continue
            del self.lost[tag]
            self.book[o.oid] = self._as_placed(o)                # this refresh then reports its fills as changes
            part = tag.split(":")[3] if len(tag.split(":")) > 3 else ""
            self.ev("lost_order", tag=tag, found=True, oid=o.oid, status=o.status, filled=o.filled)
            self.ev("alert", key=key, text=f"{o.tsym or tag}: the order whose answer was lost DID reach the broker ({o.status}, {o.filled} of "
                                           f"{o.qty} filled) — Lens now tracks it" + (" and cancels it" if o.status == "open" and not
                                                                                      part.startswith(("sl", "tp")) else "")
                                           + ". Check the broker before Resume orders.")
            if L is None:
                continue
            L.doubt_found = True                                 # it reached the broker: only the owner's Resume clears the doubt
            if part.startswith("sl"):
                L.sl.append(o.oid)                               # a stop that rests: tracked as the leg's stop (an exit cancels it first)
            elif part.startswith("tp"):
                L.tp.append(o.oid)
            else:                                                # an entry / exit / fix: cancelled if still working, counted when finished
                self.adopt[o.oid] = [key, 0]
                if o.status == "open":
                    self._spawn(self._cancel(o.oid))
                if part.startswith("in") and L.entering:
                    L.found_in.append(o.oid)                     # the entry is still working: it counts this order itself
                    del self.adopt[o.oid]

    def _count_adopted(self, oid):
        """a lost order that reached the broker has finished: its fill is counted into its leg (an entry adds, an exit / fix closes)"""
        key, counted = self.adopt.pop(oid)
        L, o = self.legs.get(key), self.book[oid]
        if L is not None and L.doubt and not L.doubt_found and not any(v[0] == key for v in self.adopt.values()) \
                and not any(k == key for k, _ in self.lost.values()):
            L.doubt = None                                       # every such order finished and counted: Lens knows again what is held
        more = o.filled - counted                                # what filled after Lens stopped waiting for it
        if L is None or more <= 0:
            return
        part = o.tag.split(":")[3] if len(o.tag.split(":")) > 3 else ""
        if part.startswith("in"):
            tot = L.qty + more
            L.avg = ((L.qty * (L.avg or 0)) + more * (o.avg or 0)) / tot if tot else None
            L.qty = tot
        elif part.startswith("out"):
            L.qty = max(0, L.qty - more)
            L.closed += more
            if L.qty == 0:                                       # 2026-12-14 (chaos): closed by hand meanwhile → the account may hold it
                self._spawn(self._check_other_way(L, more, "an exit order that finished after Lens stopped waiting for it"))   # the other way
        self.ev("adopted", key=key, tag=o.tag, filled=more, qty=L.qty,
                text=f"{o.tsym}: {more} more filled on {o.tag} after Lens stopped waiting for it — Lens now counts {L.qty} held for this leg")
        if self.on_adopted:
            try:
                self.on_adopted(key, L.qty)
            except Exception as e:                               # noqa: BLE001
                self.errors = (self.errors + [f"adopted {key}: {e}"])[-20:]

    def _cancelled_outside(self, oid, o):
        """owner 2026-12-14 (live test, deployment 69): a resting stop loss / target cancelled at the broker, not by Lens — said plainly. The leg
        is still watched: with no stop at the broker (`protected`) a touched stop / target makes Lens send the exit itself"""
        for L in self.legs.values():
            which = "stop loss" if oid in L.sl else "target" if oid in L.tp else None
            if which and L.qty > 0 and not self.trading(L.c.exch):
                self.ev("day_end", key=L.key, text=f"{o.tsym or L.c.tsym}: its {which} order ended with the session — placed again at the next open")
                return
            if which and L.qty > 0:
                self.ev("alert", key=L.key, text=f"{o.tsym or L.c.tsym}: its {which} order was cancelled at the broker (not by Lens). "
                        f"Lens now watches the {which} on live prices and sends the exit itself when it is reached.")
                return

    async def _protect_fill(self, oid, o):
        """a stop / target that filled: the other one is cancelled (one-cancels-other) and the deployment is told"""
        for L in list(self.legs.values()):                       # a copy: the awaits below let a new entry add a leg (2026-12-14, chaos
                                                                 # seed 20715: "dictionary changed size during iteration")
            if oid in L.settled and o.filled > L.settled[oid]:   # a settled leg's protective order filled more afterwards: an over-close
                extra = o.filled - L.settled[oid]
                L.settled[oid] = o.filled
                L.closed += extra
                self._spawn(self._undo(L, extra))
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
            if not got:                                          # (2026-12-30: an exit counted them while the other side was being cancelled)
                continue
            # finished = none of this side's orders still open (2026-12-14, chaos seed 24456: an older target of the same side, cancelled,
            # kept "all complete" false — the fill was never settled and the opposite position it made never checked)
            if not any(g.status == "open" for g in got):
                every = [self.book[x] for x in L.sl + L.tp if x in self.book]       # the other side's earlier part fills count too
                n = sum(g.filled for g in every)
                avg = sum(g.filled * (g.avg or 0) for g in every) / n if n else None
                L.settled.update({g.oid: g.filled for g in every})   # watched on: a later fill of one of them is an over-close too
                if n > L.qty:                                    # 2026-12-13 (regression E47): both sides filled before Lens could trim
                    self._spawn(self._undo(L, n - L.qty))        # — the extra opened an opposite position: closed at once
                else:                                            # 2026-12-14: closed by hand at the broker, then this stop / target filled
                    self._spawn(self._check_other_way(L, n, "its stop loss" if which == "sl" else "its target"))
                L.closed += n
                L.qty = max(0, L.qty - n)
                L.exit_avg, L.why = avg, which
                L.sl, L.tp = [], []
                if self.on_protect:
                    self.on_protect(L.key, which, n, avg)

    async def _undo(self, L, extra, why=None):
        """the leg's stop and target together closed more than it held (a part fill on one side, then the other side, before Lens read the
        book): the account now holds `extra` the opposite way, which no quant asked for — bought / sold back at once with exit limits, said
        in an alert. Tags "<key>:fix<n>.<k>" (the restart recovery counts them). One at a time per leg (2026-12-14, the random regression: the
        target's check and the exit's check each started one, both bought back 500 with the same tag, and the account ended LONG 500) — the
        second one reads the position again and finds nothing left to do."""
        if L.fix_lock is None:
            L.fix_lock = asyncio.Lock()
        async with L.fix_lock:
            await self._undo_one(L, extra, why)

    async def _undo_one(self, L, extra, why=None):
        s = self.last_s or {"exit_buffer_pct": 2.0, "exit_every_s": 1.0, "exit_retries": 3}
        side, c = L.side, L.c
        have = await self.held(L)                                # done already (another close-back, a fill) → nothing to do, nothing said
        if have is not None and have >= 0:
            return
        if have is not None:
            extra = min(extra, -have)
        if self.blocked or L.dead:
            self.ev("alert", key=L.key, text=f"{c.tsym}: {why or 'the stop and the target together closed'} {extra} more than was held — the "
                                             f"account now holds {extra} the other way, and Lens cannot send orders now "
                                             f"({self.blocked or 'its deployment was stopped'}): close it at the broker")
            self.ev("fix", key=L.key, qty=0, left=extra)
            return
        self.ev("alert", key=L.key, text=f"{c.tsym}: {why or 'the stop and the target together closed'} {extra} more than was held — the "
                                         f"account holds it the other way; Lens closes that now")
        d = 1 if side == "B" else -1
        left, tries, refused, why_left, done_n = extra, 0, 0, None, 0
        while left > 0 and tries < int(s.get("exit_retries", 3)) + 1:
            if self.blocked or L.dead:
                why_left = f"Lens stopped sending orders ({self.blocked or 'its deployment was stopped'})"
                break
            have = await self.held(L)                            # the leg's direction: the opposite position is negative
            if have is None:
                why_left = "the broker's positions could not be read"
                break
            left = min(left, max(0, -have))
            if left <= 0:
                break
            ltp = self.ltp(c)
            if ltp:
                px = round_tick(ltp * (1 + d * s["exit_buffer_pct"] / 100), c.tick, up=side == "B")
                now, err = [], None
                try:
                    for k, part in enumerate(slices(left, c)):
                        now.append(await self._place(PRI_EXIT, L.tag(f"fix{L.fix_n}.{k}"), c, side, part, "LMT", px, None, L.product))
                except Stopped as e:
                    err = ("stop", str(e))
                except BrokerError as e:                         # refused, or no answer (it did not reach the broker)
                    err = ("refused", str(e))
                L.fix_n += 1
                if now:
                    await self._wait(now, float(s["exit_every_s"]))
                    for o in now:
                        await self._cancel(o)
                    await self._wait(now, 10)
                    got = self._filled(now)[0]
                    left -= got
                    done_n += got
                if err and err[0] == "stop":
                    why_left = err[1]
                    break
                if err:
                    refused += 1
                    self.ev("alert", key=L.key, text=f"{c.tsym}: closing the position held the other way was refused ({err[1]}) — check the broker")
                    if refused >= MAX_EXIT_REFUSALS:
                        why_left = f"refused {refused} times"
                        break
            tries += 1
            if left > 0:
                await asyncio.sleep(float(s["exit_every_s"]) if ltp else 1.0)
        L.why = (L.why or "") + " · an opposite part closed again"
        self.ev("fix", key=L.key, qty=done_n, left=left)
        if left > 0:
            self.ev("alert", key=L.key, text=f"{c.tsym}: {left} may still be held the other way after {tries} tries"
                                             + (f" ({why_left})" if why_left else "") + " — close it at the broker")

    async def _check_other_way(self, L, n, what):
        """2026-12-14: Lens's own closing order(s) for L filled `n` — if the owner had closed the position by hand meanwhile, the account now
        holds the contract the OTHER way (no quant asked for it): only what Lens itself closed is bought / sold back (_undo, bounded). A
        contract another of Lens's legs also holds is left alone (the account's net is theirs too). Positions unreadable → said in an alert."""
        # 2026-12-30 (world case 10010069): three quants in one contract, all out in the same second, one of them straight in again: its first fills
        # stood in the broker's positions a moment before the order book told Lens — read as "the other way", 195 of the new trade were sold. A leg on
        # its way in or out in this contract: its orders finish first, then the account is read — and read again when one began meanwhile
        asks = self.__dict__.setdefault("_asks", [])              # (legs that are only waiting here: never two waiting for each other)
        asks.append(L)
        try:
            have = await self._other_way(L, n, what)
        finally:
            asks.remove(L)
        if have == "later":
            return
        if have is None:
            self.ev("alert", key=L.key, text=f"{L.c.tsym}: {what} filled and the broker's positions could not be read — check that the account "
                                             "does not now hold it the other way (if it was closed by hand meanwhile)")
            return
        if have < 0:
            await self._undo(L, min(-have, n), why=f"{what} filled after the position was closed at the broker (by hand?) — together they closed")

    def _moving(self, L):
        """another leg of the same contract has orders working (in or out)"""
        return any(o is not L and o.c.tsym == L.c.tsym and (o.entering or o.busy) and o not in self.__dict__.get("_asks", ()) for o in self.legs.values())

    async def _other_way(self, L, n, what):
        """the account's net in L's contract as L sees it, read while no other leg of this contract is at work ("later": another leg holds it too)"""
        have = None
        for _ in range(4):
            for _ in range(120):
                if not self._moving(L) or self.blocked:
                    break
                await asyncio.sleep(0.5)
            same = [o for o in self.legs.values() if o is not L and o.c.tsym == L.c.tsym]
            if any(o.qty > 0 for o in same):
                if n > 0:                                        # (asked again when that other leg turns out closed by hand too: sync_positions)
                    self.__dict__.setdefault("_later", {})[(L.c.tsym, L.side)] = (time.monotonic(), L, n, what)
                return "later"
            have = await self.held(L)
            if have is None and not self.blocked:
                await asyncio.sleep(1.0)
                have = await self.held(L)
            if have is None or have >= 0 or self.blocked:
                break
            if not self._moving(L) and not any(o is not L and o.c.tsym == L.c.tsym and o.qty > 0 for o in self.legs.values()):
                break
        else:                                                    # (the others never came to rest: nothing is sent on a moving count)
            return "later"
        return have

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
                        self.cx.add(o.oid)
                        await self.call(PRI_STOP, self.b.cancel, o.oid)
                        self.ev("cancel", oid=o.oid, tag=o.tag, why="part of the position already closed")
                    else:
                        await self.call(PRI_STOP, self.b.modify, o.oid, L.c, o.qty - cut, o.kind, o.price, o.trigger)
                        self.ev("modify", oid=o.oid, tag=o.tag, qty=o.qty - cut, why="part of the position already closed")
                        o.qty -= cut
                    excess -= cut
                except BrokerError as e:
                    self.ev("alert", key=L.key, text=f"Reducing a protective order after a part fill was refused or not answered ({e}) — check the broker")

    # ── small steps ──
    def _gate(self, tag, guard=None):
        """asked right before a new order leaves (also after a rate-limit wait): an exception (nothing is sent), or None"""
        if self.blocked:
            return Halted(self.blocked)
        L = self._leg_of(tag)
        if str(tag).split(":")[0] in self.dead or (L is not None and L.dead):
            return Stopped("its deployment was stopped or deleted — nothing more is sent for it")
        return guard() if guard is not None else None

    async def _place(self, pri, tag, c, side, qty, kind, price, trigger, product, guard=None):
        self._may_send(tag)
        try:
            oid = await self.call(pri, self.b.place, c, side, qty, kind, price, trigger, product, tag, again=False,
                                  gate=lambda: self._gate(tag, guard))
        except Stopped:
            raise
        except Rejected as e:
            self._refused(tag, str(e))
            raise
        except Network as e:
            # the answer was lost: the order may or may not be at the broker — looked for by its tag, never sent again blindly (2026-12-14:
            # before, a lost answer with the book unreadable raised out of the entry, which then forgot what it had already filled)
            seen, hit = 0, None
            for _ in range(3):
                ok, hit = await self._find_tag(tag)
                if ok:
                    seen += 1
                    if hit is not None or seen >= 2:
                        break
                await asyncio.sleep(0.4)
            if hit is not None:
                self.ev("placed", oid=hit.oid, tag=tag, side=side, qty=qty, kind=kind, price=price, trigger=trigger, tsym=c.tsym, found=True)
                return hit.oid
            if seen >= 2:                                        # the book was read twice without it: it never reached the broker
                raise Network(f"{e} — not in the broker's order book: the order did not reach the broker")
            L = self._leg_of(tag)
            self.lost[tag] = [L.key if L is not None else "", 0]
            if L is not None:
                L.doubt = L.doubt or f"an order's answer was lost and the order book could not be read ({tag})"
            self.halt(f"an order's answer was lost and the broker's order book could not be read — Lens does not know whether {tag} "
                      "reached the broker")
            raise Halted(self.halted or "an order's answer was lost")
        from .brokers.base import OrderState
        self.book[oid] = OrderState(oid=oid, tag=tag, status="open", qty=qty, price=price, trigger=trigger, kind=kind, side=side, tsym=c.tsym,
                                    raw={"exch": c.exch})     # (its exchange: a stop whose leg is gone is found again by it - _resting)
        self.ev("placed", oid=oid, tag=tag, side=side, qty=qty, kind=kind, price=price, trigger=trigger, tsym=c.tsym)
        return oid

    async def _find_tag(self, tag):
        """the broker's order book read for ONE tag (a lost answer) → (book read?, the order or None). Only that order is added to Lens's
        book: the others keep their last known state, so the next refresh still sees their changes (a stop that filled meanwhile)"""
        try:
            rows = await self._io("orders")
        except SessionExpired as e:
            self.halt(f"the broker's session ended ({e}) — signed out at the broker?")
            return False, None
        except Exception:                                        # noqa: BLE001
            return False, None
        hit = next((o for o in rows if o.tag == tag), None)
        if hit is not None and hit.oid not in self.book:
            self.book[hit.oid] = self._as_placed(hit)            # the next refresh sees its fills / status as changes (a stop that filled)
        return True, (self.book[hit.oid] if hit is not None else None)

    @staticmethod
    def _as_placed(o):
        """a found order as it was when placed (open, nothing filled): the refresh that follows reports what happened to it since"""
        from .brokers.base import OrderState
        return OrderState(oid=o.oid, tag=o.tag, status="open", qty=o.qty, price=o.price, trigger=o.trigger, kind=o.kind, side=o.side,
                          tsym=o.tsym)

    async def refresh_all(self):
        """every tagged order in the broker's book into Lens's (a lost answer looked for) → True when the book was read"""
        try:
            rows = await self._io("orders")
        except Exception:                                        # noqa: BLE001
            return False
        # 2026-12-26: the orders Lens already follows go the ordinary way (_apply). Before, they were simply overwritten: a stop of ANOTHER quant
        # on this account that had just filled was never noticed as a change — its quant went on as if it still held
        for o in rows:
            if o.tag and o.oid not in self.book:
                self.book[o.oid] = o
        await self._apply(rows)
        return True

    def new_day(self, dep_id):
        """the desk lived through midnight: a deployment's orders and legs of the day before are over (its trade numbers start again at 1, and a
        DAY order that was resting would be asked for all night) — what is still held comes back from the database (execute.Exec.recover)"""
        pre = f"{dep_id}:"
        for x in [x for x in self.legs if x.startswith(pre)]:
            del self.legs[x]
            self.waiting.pop(x, None)
        for oid in [oid for oid, o in self.book.items() if (o.tag or "").startswith(pre)]:
            del self.book[oid]
            self.adopt.pop(oid, None)
        self.lost = {t: v for t, v in self.lost.items() if not t.startswith(pre)}

    async def _cancel(self, oid):
        o = self.book.get(oid)
        if o is None or o.status != "open":
            return
        self.cx.add(oid)
        try:
            await self.call(PRI_CANCEL, self.b.cancel, oid)
            self.ev("cancel", oid=oid, tag=o.tag)
        except Rejected:                                         # already filled / cancelled: the book will say
            pass
        except BrokerError as e:                                 # no answer / the session ended: the order's status comes from the book
            self.errors = (self.errors + [f"cancel {oid}: {e}"])[-20:]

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

    async def _settled(self, oids, secs):
        """orders whose end is not known yet: the book asked, the cancel sent again every few seconds, until it is known or secs passed"""
        end = time.monotonic() + secs
        while time.monotonic() < end:
            if await self._wait(oids, 5):
                return True
            for o in oids:
                await self._cancel(o)
        return False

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
        if L is not None and L.doubt:
            # 2026-12-14: a lost order of this leg may be live at the broker — a new entry could double the position
            why = f"not sent: Lens is not sure what the account holds for this leg ({L.doubt}) — check the broker, then Resume orders"
            self.ev("alert", key=key, text=f"{c.tsym}: {why}")
            return 0, None, why
        if L is not None and L.fix_lock is not None and L.fix_lock.locked():
            why = "not sent: Lens is closing a position held the other way for this leg right now"
            self.ev("alert", key=key, text=f"{c.tsym}: {why}")
            return 0, None, why
        if L is None:
            L = self.legs[key] = Leg(key, c, side, product)
            fresh = True
        else:
            fresh = False
        L.entering = True
        try:
            if not fresh:                                        # a re-entry of a closed leg: its own tags
                # 2026-12-14 (the random regression): a stop / target of the earlier entry still resting at the broker was forgotten here —
                # it then filled beside the new entry's own stop (two stops for one position: the account ended the other way). Cancelled
                # first; one that cannot be cancelled → no re-entry
                old = [x for x in L.sl + L.tp if self.book.get(x) is not None and self.book[x].status == "open"]
                if old:
                    for x in old:
                        await self._cancel(x)
                    await self._wait(old, 10)
                    gone = sum(self.book[x].filled for x in old)
                    if gone:                                     # it filled before the cancel: the account moved the other way
                        await self._check_other_way(L, gone, "a stop / target left from the earlier entry")
                    if any(self.book[x].status == "open" for x in old):
                        why = "not sent: a stop / target of this leg's earlier entry is still at the broker and could not be cancelled"
                        self.ev("alert", key=key, text=f"{c.tsym}: {why} — check the broker")
                        return 0, None, why
                L.gen += 1
                L.c, L.side, L.product, L.sl, L.tp, L.sl_level, L.tp_level = c, side, product, [], [], None, None
                L.sent, L.stuck, L.kind, L.waits, L.prot_n, L.found_in, L.out_n = 0, None, None, None, 0, [], 0
            return await self._enter(L, key, c, side, qty, s, product)
        finally:
            L.entering, L.work["in"] = False, []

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
            now, err = [], None
            try:
                for k, part in enumerate(slices(rem, c)):
                    now.append(await self._place(PRI_ENTRY, L.tag(f"in{attempt}.{k}"), c, side, part, "LMT", px, None, product))
            except Stopped as e:
                err = f"not sent: {e}"
            except Rejected as e:
                err = f"rejected: {e}"
            except BrokerError as e:                             # 2026-12-14: no answer (it did not reach the broker) / still rate limited
                err = f"not sent: {e}"
            oids += now
            L.work["in"] = oids
            if now:                                              # the slices already placed: their time, then cancelled — counted below
                await self._wait(now, float(s["entry_cancel_s"]))
                for o in now:
                    await self._cancel(o)
                if not await self._wait(now, 10):
                    # 2026-12-26 (the audit, cases 540 / 814): the order book could not be read — this order may have filled long ago. Another try was
                    # sent all the same and both filled: twice the quantity. Never again before the book has said how this one ended
                    await self._settled(now, UNSURE_S)
                rej = [self.book[o] for o in now if o in self.book and self.book[o].status == "rejected"]
                if rej and not err:                              # 2026-12-15: taken, then refused by the broker (margin, price band …) —
                    err = f"the broker refused the order: {rej[-1].reason or 'no reason given'}"     # never sent again
            if err:
                why = err
                break
            if self._filled(oids)[0] >= qty or attempt == int(s["entry_retries"]):
                break
            if any(self.book[o].status == "open" for o in oids if o in self.book):
                why = "the broker's order book does not say how the order ended — no second one is sent"
                break
            await asyncio.sleep(float(s["entry_every_s"]))
        if L.found_in:                                           # a lost entry order that turned up meanwhile (cancelled when found)
            await self._wait(L.found_in, 10)
            oids += L.found_in
            L.found_in = []
        n, avg = self._filled(oids)
        L.qty, L.avg, L.work["in"], L.filled_at = n, avg, [], time.monotonic()
        still = [o for o in oids if o in self.book and self.book[o].status == "open"]
        if still:                                                # an entry order that could not be cancelled may still fill
            L.doubt = L.doubt or f"{len(still)} entry order(s) at the broker could not be cancelled"
            self.ev("alert", key=key, text=f"{c.tsym}: {len(still)} entry order(s) at the broker could not be cancelled — they may still fill. "
                                           "Lens sends no new entry for this leg; check the broker's order book.")
            for o in still:
                self.adopt[o] = [key, self.book[o].filled]       # what fills later is counted into the leg
        if n < qty and not why:
            why = f"only {n} of {qty} filled after {int(s['entry_retries']) + 1} tries"
            # 2026-12-14 (owner's LIVE CHECK, "0 of 65 filled after 4 tries"): an order the broker took and then refused (funds, price band …)
            # only counted as "not filled" — the broker's own reason is named now
            rej = [self.book[o] for o in oids if o in self.book and self.book[o].status == "rejected"]
            if rej:
                why += f" — the broker refused {len(rej)} of {len(oids)} order(s): {rej[-1].reason or 'no reason given'}"
        self.ev("entry", key=key, qty=qty, filled=n, avg=avg, why=why)
        return n, avg, why

    async def protect(self, key, sl, tp, s, put_back=False):
        """the stop loss (SL-LIMIT) and the target (LIMIT) at the broker for what the leg holds. Never while the leg's exit works (2026-12-14,
        the random regression: a repeated entry signal during an exit placed a new stop + target beside the exit — the target filled too and
        the account went short), except the exit's own put-back (put_back=True); each order is checked again right before it leaves"""
        self.last_s = s
        L = self.legs.get(key)
        if not L or L.qty <= 0 or (L.busy and not put_back):
            return
        if L.prot_lock is None:
            L.prot_lock = asyncio.Lock()
        async with L.prot_lock:                                  # a second call waits, then sees the first one's orders resting
            await self._protect(L, key, sl, tp, s, put_back)

    async def _protect(self, L, key, sl, tp, s, put_back):
        if L.qty <= 0 or (L.busy and not put_back):
            return
        if not self.takes(L.c.exch):                             # (placed at the next open: execute.ensure)
            L.sl_level, L.tp_level = sl if sl is not None else L.sl_level, tp if tp is not None else L.tp_level
            return
        guard = lambda: (Stopped("the leg is being closed or holds nothing now — no stop / target for it")      # noqa: E731
                         if L.qty <= 0 or (L.busy and not put_back) else None)
        cs, c = L.close_side, L.c
        buf = s["sll_buffer_pct"] / 100
        n = L.prot_n or ""                                       # a stop put back after an exit stopped: new tags (never the same tag twice)
        live = lambda ids: [x for x in ids if self.book.get(x) is not None and self.book[x].status == "open"]   # noqa: E731
        if sl is not None and live(L.sl):                        # 2026-12-13: already resting — never a second stop for the same quantity
            sl = None
        if tp is not None and live(L.tp):
            tp = None
        if sl is not None or tp is not None:
            L.prot_n += 1
        if sl is not None:
            lim = round_tick(sl * (1 - buf), c.tick, up=False) if cs == "S" else round_tick(sl * (1 + buf), c.tick, up=True)
            for k, part in enumerate(slices(L.qty, c)):
                try:
                    # (the number first, THEN the list: "L.sl.append(await …)" takes the list before the wait — an exit that put a new list there
                    # meanwhile lost the order: a stop resting at the broker that no leg knew of. Found by chaos.py seeds 827 / 1046, 2026-12-26)
                    oid = await self._place(PRI_STOP, L.tag(f"sl{n}.{k}"), c, cs, part, "SL-LMT", lim, round_tick(sl, c.tick, up=cs == "B"),
                                            L.product, guard=guard)
                    L.sl.append(oid)
                    if guard() is not None:                      # the leg went out while this order was on its way: never left at the broker
                        await self._cancel(oid)
                        break
                except Stopped as e:
                    if L.qty <= 0 or L.busy:                     # (it is going out: no stop needed)
                        break
                    self.ev("alert", key=key, text=f"{c.tsym}: the stop loss order was NOT placed — {e}. Protect the position at the broker.")
                    break
                except Rejected as e:
                    self.ev("alert", key=key, text=f"The stop loss order was refused ({e}) — Lens watches the stop itself")
                except BrokerError as e:                         # no answer (it did not reach the broker) / still rate limited
                    self.ev("alert", key=key, text=f"{c.tsym}: the stop loss order could not be placed ({e}) — Lens watches the stop itself")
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
                    oid = await self._place(PRI_STOP, L.tag(f"tp{n}.{k}"), c, cs, part, "LMT", round_tick(tp, c.tick, up=cs == "B"), None,
                                            L.product, guard=guard)
                    L.tp.append(oid)
                    if guard() is not None:
                        await self._cancel(oid)
                        break
                except Stopped:
                    break
                except Rejected as e:
                    self.ev("alert", key=key, text=f"The target order was refused ({e}) — Lens watches the target itself")
                except BrokerError as e:
                    self.ev("alert", key=key, text=f"{c.tsym}: the target order could not be placed ({e}) — Lens watches the target itself")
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
        if not L or not L.sl or L.sl_level is None or self.blocked or L.dead or L.stuck:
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
            except BrokerError as e:                             # refused / no answer: the stop rests where it was
                self.ev("alert", key=key, text=f"Moving the stop to ₹{sl:,.2f} was refused or not answered ({e})")
        L.sl_level = sl

    async def exit(self, key, s, why, max_tries=None, again=0, more=False, wide=None):
        """close what the leg holds → (closed quantity, average). Never loops for ever (2026-12-14, after an exit loop sent ~1,000 refused
        orders for a position the owner had closed by hand):
          1. the broker's position is read FIRST — unreadable twice → nothing is touched (the stop keeps resting), Lens stops for this leg;
          2. its stop / target are cancelled; one that cannot be cancelled → no exit order is sent beside it (both could fill);
          3. exit limits, at most exit_retries + 1 tries, the position read again before EVERY try — nothing held (closed by hand) → no
             order; two refusals (at once, or in the book after being taken) → stop; Lens stopped for the account / the deployment → stop;
             the tries used up / no price for a minute → stop and the stop loss is put back for what is still held (read again first).
        2026-12-26: again = how many such rounds were made before (the buffer widens with each: execute.Exec tries again by itself, a bounded
        number of times; wide = how many of them sent orders); more = Lens will try again (said in the alert). The account on hold / signed out in the middle of an exit → the
        exit waits (L.waits), it is not given up."""
        L = self.legs.get(key)
        if not L:
            return 0, None
        if L.busy:
            return 0, None
        if L.stuck or L.dead:                                    # Lens already stopped for this leg: nothing is touched again (its stop
            self.ev("exit", key=key, closed=0, avg=None, why=why, left=L.qty, stopped=L.stuck or "its deployment was stopped or deleted")
            return 0, None                                       # stays at the broker)
        if L.qty > 0 and not self.takes(L.c.exch):
            # 2026-12-26 (world cases 41264 / 41333 / 47107): an exit condition met on the session's LAST candle is decided when no order is taken any
            # more. It was sent all the same, refused three times — and that stopped the whole account, still so the next morning. Now nothing is
            # sent: the exit waits for the next open (execute.tend; kept over the night: snapshot "due")
            L.waits = why
            self.ev("alert", key=key, text=f"{L.c.tsym}: the exit ({why}) was decided when the market was already closed — {L.qty} still held. It goes out "
                                           "at the next open. Check the broker — closing it there yourself is safe: Lens reads the position first.")
            self.ev("exit", key=key, closed=0, avg=None, why=why, left=L.qty, stopped=f"waits for the next open ({CLOSED})")
            return 0, None
        L.busy = True
        try:
            cs, c = L.close_side, L.c
            gave_up, put_back, oids, n_prot, avg_prot, wait_, L.kind, sure, twice = None, False, [], 0, None, False, None, False, 0
            base = float(s["exit_buffer_pct"])
            buf = max(base, min(10.0, base * (1 + (again if wide is None else wide))))
            if L.qty > 0:                                        # 1. what the account holds, before anything is touched
                have = await self.held(L)
                if have is None and not self.blocked:
                    await asyncio.sleep(1.0)
                    have = await self.held(L)
                if have is None and not self.blocked:
                    gave_up = "the broker's positions could not be read, so Lens does not know what is still held (its stop stays at the broker)"
                    L.kind = "unread"
            L.waits = None
            if gave_up is None and L.qty > 0 and self.blocked:
                # 2026-12-14 (live test on Flattrade, deployment 63): on hold the exit used to cancel the resting stop first (a cancel is
                # allowed on hold), then found it could not send the exit — the position stayed at the broker with NO stop, and after Resume
                # nothing finished the exit. Now nothing is touched: the stop keeps resting and the exit waits for Resume (kick_waiting)
                L.waits = why
                self.ev("alert", key=key, text=f"{c.tsym}: the exit ({why}) waits — Lens is not sending orders for this account "
                                               f"({self.blocked}). Its stop loss stays at the broker; the exit goes out when orders are resumed.")
                self.ev("exit", key=key, closed=0, avg=None, why=why, left=L.qty, stopped=f"waits for Resume ({self.blocked})")
                return 0, None
            if gave_up is None:
                # an exit order of an earlier round still at the broker (its cancel was not answered): never a second one beside it (2026-12-26)
                old = [x for x, o in self.book.items() if o.status == "open" and (o.tag or "").startswith(f"{key}:out")]
                for x in old:
                    if x not in self.adopt:
                        self.adopt[x] = [key, self.book[x].filled]
                    await self._cancel(x)
                if old:
                    await self._wait(old, 10)
                    if any(self.book[x].status == "open" for x in old) and L.qty > 0:
                        gave_up, L.kind = "an exit order at the broker could not be cancelled, so no second exit order is sent beside it", "cancel"
            for _ in range(50):                                  # a stop on its way to the broker right now: its number first, then cancelled with the others
                if L.prot_lock is None or not L.prot_lock.locked():      # (2026-12-26, case 21803: it came to rest after the exit and stayed there)
                    break
                await asyncio.sleep(0.1)
            if gave_up is None:
                # 2. its stop / target cancelled (a cancel only takes risk away). 2026-12-14 (chaos seed 24456): a target whose placing had
                # already passed its last check when the exit began arrived a moment later — it was dropped from the leg uncancelled, then
                # filled with the position closed by hand: the account went the other way. Whatever appears meanwhile is cancelled too
                ids = []
                for _ in range(3):
                    new = [x for x in L.sl + L.tp if x not in ids]
                    if not new:
                        break
                    ids += new
                    for oid in new:
                        try:
                            await self._cancel(oid)
                        except Exception as e:                   # noqa: BLE001 — the session ended / no answer: checked below
                            self.errors = (self.errors + [f"cancel {oid}: {e}"])[-20:]
                    await self._wait(ids, 10)
                n_prot, avg_prot = self._filled(ids)             # a protective order that filled meanwhile counts
                # 2026-12-30 (world case 10000714, 200 lots in 8 slices: two slices of the target filled in the second of the exit): those _protect_fill
                # has counted already are not taken off again — Lens counted 8,060 while the broker held 10,530, and the rest was left there
                twice = min(n_prot, sum(L.settled.get(x, 0) for x in ids))
                L.qty = max(0, L.qty - (n_prot - twice))
                still = [x for x in ids if self.book.get(x) is not None and self.book[x].status == "open"]
                L.sl = [x for x in L.sl if x in still or x not in ids]
                L.tp = [x for x in L.tp if x in still or x not in ids]
                if (still or [x for x in L.sl + L.tp if x not in ids]) and L.qty > 0:
                    gave_up, L.kind = "its stop / target order at the broker could not be cancelled, so no exit order is sent beside it", "cancel"
            d = 1 if cs == "B" else -1
            limit = int(s["exit_retries"]) + 1 if max_tries is None else int(max_tries)
            tries, unread, refused, noprice = 0, 0, 0, 0
            while L.qty > 0 and gave_up is None:                 # 3. exit limits
                if self.blocked:                                 # 2026-12-26: on hold in the middle of an exit → it waits, never forgotten
                    wait_ = True
                    break
                if L.dead or L.stuck:
                    gave_up = "its deployment was stopped or deleted" if L.dead else L.stuck
                    break
                # never more than the account holds in this contract in the leg's direction — read again before every try (the owner may close
                # it by hand at any moment; an exit with nothing held is a NEW short / long sale)
                have = await self.held(L)
                if have is None:
                    unread += 1
                    if unread >= 2 and not self.blocked:
                        gave_up, put_back, L.kind = "the broker's positions could not be read, so Lens does not know what is still held", True, "unread"
                        break
                    await asyncio.sleep(1.0)
                    continue
                unread = 0
                if have < L.qty and not sure:
                    # 2026-12-26: less than Lens counts — read again before it is believed (a fill reaches the position book a moment after the
                    # order book: an exit right after the entry saw "0 held", counted it as closed by hand and left the position there alone)
                    for _ in range(6 if time.monotonic() - L.filled_at < 30 else 2):
                        await asyncio.sleep(1.0)
                        h2 = await self.held(L)
                        have = have if h2 is None else h2
                        if have >= L.qty or self.blocked:
                            break
                    sure = have < L.qty
                    if self.blocked:
                        continue
                if have < L.qty:
                    gone, sure = L.qty - max(0, have), False
                    L.qty = max(0, have)
                    L.cut += gone
                    self.ev("manual_close", key=key, qty=gone, text=f"{gone} of {c.tsym} already closed at the broker (by hand?) — not sold again")
                    if L.qty <= 0:
                        break
                if tries >= limit:
                    gave_up, put_back, L.kind = f"the exit was not filled after {tries} tries", True, "unfilled"
                    break
                ltp = await self.price(c)
                if not ltp:
                    noprice += 1
                    if noprice > 60:
                        gave_up, put_back, L.kind = "no live price for the contract for a minute", True, "noprice"
                        break
                    await asyncio.sleep(1.0)
                    continue
                if L.qty <= 0:                                   # (found closed meanwhile: never an order for nothing)
                    break
                px = max(c.tick, round_tick(ltp * (1 + d * buf / 100), c.tick, up=cs == "B"))
                now, err, nth = [], None, L.out_n
                L.out_n, L.work["out"] = L.out_n + 1, now        # (each try its own tag, also after a restart: one tag is one order)
                try:
                    for k, part in enumerate(slices(L.qty, c)):
                        now.append(await self._place(PRI_EXIT, L.tag(f"out{nth}.{k}"), c, cs, part, "LMT", px, None, L.product))
                except Stopped as e:
                    err = ("stop", str(e))
                except Rejected as e:
                    err = ("refused", str(e))
                except BrokerError as e:                         # 2026-12-14: no answer (it did not reach the broker) / still rate limited
                    err = ("failed", str(e))
                oids += now
                if now:                                          # the slices placed (also when a later one failed): their time, then cancelled
                    await self._wait(now, float(s["exit_every_s"]))
                    for o in now:
                        await self._cancel(o)
                    await self._wait(now, 10)
                    n, _ = self._filled(now)
                    L.qty, L.work["out"] = max(0, L.qty - n), []
                    left_open = [o for o in now if o in self.book and self.book[o].status == "open"]
                    if left_open and L.qty > 0:                  # an exit order that could not be cancelled: never a second one beside it
                        for o in left_open:
                            self.adopt[o] = [key, self.book[o].filled]   # what fills later is counted into the leg
                        if self.blocked:
                            wait_ = True
                            break
                        gave_up, L.kind = "an exit order at the broker could not be cancelled, so no second exit order is sent beside it", "cancel"
                        break
                L.work["out"] = []
                if err and err[0] == "stop":
                    if self.blocked or not self.takes(c.exch):
                        wait_ = True
                        break
                    gave_up, L.kind = err[1], "limit"
                    break
                if err:
                    refused += 1
                    self.ev("alert", key=key, text=f"An exit order was {'refused' if err[0] == 'refused' else 'not sent'} ({err[1]})")
                    if refused >= MAX_EXIT_REFUSALS:
                        gave_up, put_back = f"the broker refused the exit {refused} times (last: {err[1]})", True
                        L.kind = "refused" if err[0] == "refused" else "failed"
                        break
                else:
                    rej = [self.book[o] for o in now if o in self.book and self.book[o].status == "rejected"]
                    if rej and L.qty > 0:                        # taken by the broker, then refused (margin, price band …)
                        refused += 1
                        self.ev("alert", key=key, text=f"An exit order was refused by the broker ({rej[-1].reason or 'no reason given'})")
                        if refused >= MAX_EXIT_REFUSALS:
                            gave_up, put_back, L.kind = f"the broker refused the exit {refused} times (last: {rej[-1].reason or 'no reason given'})", True, "refused"
                            break
                tries += 1
                if L.qty > 0:
                    await asyncio.sleep(float(s["exit_every_s"]))
            n_lens = self._filled(oids)[0]
            if wait_ and L.qty > 0:
                L.waits, L.kind = why, None
                rest = any(self.protected(key))
                self.ev("alert", key=key, text=f"{c.tsym}: the exit ({why}) waits — Lens is not sending orders for this account ({self.blocked or CLOSED}). {L.qty} still held"
                                               + (", its stop loss is at the broker" if rest else ", with NO stop at the broker") + "; the exit goes out when "
                                               "orders are resumed. Check the broker — closing it there yourself is safe: Lens reads the position first."
                        + ("" if not any(self.book[o].status == "open" for o in oids if o in self.book) else
                           " Its exit order may still be at the broker or may have filled: cancel it there BEFORE closing by hand, and check the account "
                           "does not now hold it the other way (opposite)."))
            if L.qty == 0 and n_lens + n_prot > 0:
                # the owner closed by hand at the very moment Lens's exit (or its stop / target, while the exit worked — chaos seed 24456)
                # filled (a race no software prevents): the account now holds the other way — only what Lens itself sold / bought is closed
                # again (bounded, _undo); when Lens cannot, an alert says so
                ask = self._check_other_way(L, n_lens + n_prot, "the exit" if n_lens else "its stop / target (during the exit)")
                if self._moving(L):                              # (it waits for the other leg's orders: this exit is not held up by them)
                    self._spawn(ask)
                else:
                    await ask
            if gave_up and L.qty > 0:
                L.stuck = gave_up
                unsure = [o for o in oids if o in self.book and self.book[o].status == "open"]
                # 2026-12-14 (chaos seeds 15608, 17565, 19113): the session ended with an exit order out — Lens cannot see whether it filled.
                # Closed by hand as well, the account would hold it the other way: said in the alert
                extra = (f" Lens's exit order ({', '.join(self.book[o].tag for o in unsure)}) may still be at the broker or may have filled: "
                         "cancel it there BEFORE closing by hand, and check the account does not now hold it the other way (opposite)."
                         if unsure else "")
                # 2026-12-14 (chaos seed 20697): closed by hand while the positions could not be read, then the stop loss filled while the
                # session had ended — Lens saw neither, its cancel of that (already filled) stop "failed", and the account held it the other
                # way. A stop / target Lens still counts as resting may have filled unseen: said in the alert
                prot = [o for o in L.sl + L.tp if o in self.book and self.book[o].status == "open"]
                extra += (f" Its stop / target order ({', '.join(self.book[o].tag for o in prot)}) is still at the broker as far as Lens knows, "
                          "and may already have filled: cancel it there BEFORE closing by hand, and check the account does not now hold it the "
                          "other way (opposite)." if prot else "")
                if not again or not more:
                    self.ev("alert", key=key, text=f"{c.tsym}: Lens STOPPED trying to exit — {gave_up}. Lens still counts {L.qty} held: check the "
                                                   f"broker and close it there if it is still open." + (" Lens tries again by itself in a moment."
                                                                                                       if more and L.kind not in (None, "limit") else "") + extra)
                if put_back and L.sl_level is not None and not L.sl and not self.blocked and not L.dead:
                    have = await self.held(L)                    # the stop goes back only for what the account still holds
                    if have is not None and have < L.qty:
                        L.cut += L.qty - max(0, have)
                        L.qty = max(0, have)
                    if have is not None and L.qty > 0:
                        L.stuck = None                           # (only to place the stop back — then stuck again)
                        try:
                            await self.protect(key, L.sl_level, None, s, put_back=True)
                        finally:
                            L.stuck = gave_up
                    elif have is None:
                        self.ev("alert", key=key, text=f"{c.tsym}: the stop loss was NOT put back (the positions could not be read) — protect "
                                                       "the position at the broker.")
            n, avg = self._filled(oids)
            tot = n + n_prot
            avg_all = ((n * (avg or 0)) + n_prot * (avg_prot or 0)) / tot if tot else None
            L.closed += tot - twice
            L.exit_avg, L.why = avg_all, why
            self.ev("exit", key=key, closed=tot, avg=avg_all, why=why, left=L.qty, stopped=gave_up or (f"waits for Resume ({self.blocked})" if L.waits else None))
            return tot, avg_all
        finally:
            L.busy, L.work["out"] = False, []

    async def ensure_out(self, key, s, grace=3.0):
        """Lens saw the stop / target touched: if the broker's order has not filled within `grace` seconds (a stop-limit jumped over its
        limit), the leg is chased out with exit limits"""
        if await self.not_out(key, grace):
            await self.exit(key, s, "stop loss (chased)")

    async def not_out(self, key, grace=3.0):
        """`grace` seconds after a stop / target was touched: is the leg still held, and nobody closing it? (said in an alert)"""
        await asyncio.sleep(grace)
        await self.refresh()
        L = self.legs.get(key)
        if L and L.qty > 0 and not L.busy and not L.dead:
            self.ev("alert", key=key, text="The stop was touched but the broker's stop order is not filled — Lens exits the leg itself")
            return True
        return False

    async def held(self, L):
        """what the account holds now in L's contract, in L's direction (a buy leg: the long quantity; a sell leg: the short one) — None when
        the broker cannot be read (the exit then stops after two such reads: Lens never sells what it cannot see)"""
        for _ in range(120):                                     # (just after a start: until every quant's legs are known — ready)
            if self.ready:
                break
            await asyncio.sleep(0.25)
        got, e = await self.read_positions()
        if isinstance(e, SessionExpired):
            self.halt(f"the broker's session ended ({e}) — signed out at the broker?")
        return None if got is None else self._mine(got, L)

    async def reconcile(self, expected):
        """the broker's net positions vs what Lens holds ({tsym: net}) → the differences (and what was read, for sync_positions)"""
        got, e = await self.read_positions()
        if got is None:
            return {"error": str(e)}
        diff = {k: (expected.get(k, 0), got.get(k, 0)) for k in set(expected) | set(got) if expected.get(k, 0) != got.get(k, 0)}
        return {"diff": diff, "got": got}

    def _resting(self):
        """Lens's stop / target orders resting at the broker, in their market's session: [(its leg or None, the order)]"""
        ex = {L.c.tsym: L.c.exch for L in self.legs.values()}
        out = []
        for o in list(self.book.values()):
            p = str(o.tag or "").split(":")
            if o.status != "open" or len(p) < 4 or not p[3].startswith(("sl", "tp")):
                continue
            e = ex.get(o.tsym) or (o.raw or {}).get("exch")
            if e and self.trading(e):
                out.append((self._leg_of(o.tag), o))
        return out

    def _over(self, L):
        """is the leg over for sure (nothing held, nothing on its way)?"""
        return L.qty <= 0 and not (L.busy or L.entering or L.doubt)       # (an exit that waits has nothing left to close)

    async def sweep(self, got):
        """2026-12-26 (world cases 31606 / 31838): a position closed by hand while the account was signed out — the cancel of its stop was
        refused for the missing session and the order forgotten. It went on resting at the broker, where a touch opens a NEW position the other
        way. On two checks in a row: a stop / target whose leg is over is cancelled, again and again until the broker says it is gone; one whose
        leg nobody knows any more (its quant deleted, then a restart) only as far as it covers more than the account holds."""
        was, self._idle = getattr(self, "_idle", set()), set()
        rel = self.__dict__.get("released") or {}                # (what a quant that moved to another account left here: closed by hand → over)
        own = lambda t: sum(self._now(L) * (1 if L.side == "B" else -1) for L in self.legs.values() if L.c.tsym == t)      # noqa: E731
        # 2026-12-27 (cases 5001622 / 5001692): closed by hand while the stop was still resting, and the price touched it before Lens could cancel it → the
        # account now holds the OTHER way and no quant is left here to notice. Said once; what it is, is the owner's to close
        after = self.__dict__.setdefault("after", {})
        for t, q in rel.items():
            after[t] = 1 if q > 0 else -1
        for t in list(after):
            rest = int(got.get(t, 0)) - own(t)
            if any(L.c.tsym == t and (L.busy or L.entering) for L in self.legs.values()):
                continue
            if rest * after[t] < 0 and int(got.get(t, 0)) * after[t] < 0:      # (flat, while a quant back here counts its own: closed by hand, said there)
                rel.pop(t, None)
                del after[t]
                self.ev("alert", text=f"{t}: the account now holds {abs(rest)} the OTHER way. Its quant had moved to another account, you closed the position, "
                                      f"and its stop loss order filled as well. {'Buy' if rest < 0 else 'Sell'} {abs(rest)} at the broker to be flat again")
            elif not rest and not any(o.tsym == t for L, o in self._resting() if L is None):
                del after[t]
        for t in [t for t in rel if int(got.get(t, 0)) == own(t)]:
            del rel[t]
        if not self.ready or self.blocked:
            return []
        rest = [(None if L is not None and self._over(L) and rel.get(o.tsym) else L, o) for L, o in self._resting()]    # (back on an account where the
        idle, lost = [o for L, o in rest if L is not None and self._over(L)], {}          # position it left is still open: its stop protects it until then)
        for L, o in rest:
            if L is None:
                lost.setdefault((o.tsym, o.side), {}).setdefault(tuple(o.tag.split(":")[:3]), []).append(o)
        for (tsym, side), legs in lost.items():
            if any(L.c.tsym == tsym and (L.busy or L.entering) for L in self.legs.values()):
                continue
            net = int(got.get(tsym, 0))
            room = (net if side == "S" else -net) - sum(self._now(L) * (1 if (L.side == "B") == (side == "S") else -1) for L in self.legs.values() if L.c.tsym == tsym)
            for os_ in legs.values():                            # (a leg's stop and its target cover the same quantity)
                used = 0
                for kind in ("sl", "tp"):
                    n = 0
                    for o in (o for o in os_ if o.tag.split(":")[3].startswith(kind)):
                        q = o.qty - o.filled
                        if n + q > max(0, room):
                            idle.append(o)
                        else:
                            n += q
                    used = max(used, n)
                room -= used
        self._idle = {o.oid for o in idle}
        now = [o for o in idle if o.oid in was]
        for o in now:
            await self._cancel(o.oid)
        if now:
            self.ev("sweep", oids=[o.oid for o in now], text="stop / target orders resting without a position — cancelled: "
                                                              + ", ".join(sorted({o.tsym for o in now})))
        return [o.oid for o in now]

    async def _sweep_signed(self):
        """signed in again: what could not be cancelled meanwhile is cancelled at once, not at the next check"""
        if self.ready and await self.refresh():
            for L, o in self._resting():
                if L is not None and self._over(L) and not self.blocked:
                    await self._cancel(o.oid)

    async def sync_positions(self, got):
        """2026-12-12: a contract Lens holds that the account no longer holds in that direction — closed by hand at the broker — on TWO checks
        in a row (a fill the position book has not shown yet is never taken for it): its resting stop / target are cancelled (left there they
        could open a short) and the legs count as closed; nothing is sent. Returns the keys closed so."""
        if not hasattr(self, "_gone"):
            self._gone, self._less = {}, {}
        by, moving = {}, set()
        for k, L in self.legs.items():
            if L.busy or L.entering:                             # (its fills are still being counted: this contract at the next check)
                moving.add(L.c.tsym)
            if L.qty > 0 and self.trading(L.c.exch):             # (outside its session the position book says nothing about it)
                by.setdefault((L.c.tsym, L.side), []).append((k, L))
        out, seen, less = [], set(), {}
        for (tsym, side), legs in by.items():
            if tsym in moving:
                continue
            have, lens = self._mine(got, legs[0][1]), sum(self._now(L) for _, L in legs)
            if have > 0:
                if have < lens:                                  # part of it closed by hand: on two checks in a row counted, said ONCE (2026-12-26:
                    less[(tsym, side)] = have                    # it was said every 15 s and the stop went on covering the whole quantity)
                    if self._less.get((tsym, side)) == have:
                        del less[(tsym, side)]
                        gone = lens - have
                        self.ev("alert", key=legs[0][0], text=f"{tsym}: the account holds {have}, Lens's legs {lens} — part was closed "
                                                           f"outside Lens; Lens counts {have} from now (its stop too) and never sells more than the account holds")
                        # (the leg entered first is cut first: one that filled only now cannot be the one closed before — case 20771)
                        for _, L in sorted(legs, key=lambda x: x[1].filled_at):
                            cut = min(gone, self._now(L))
                            if cut > 0:
                                L.qty, gone = L.qty - cut, gone - cut
                                L.closed += cut
                                L.cut += cut
                                await self._trim(L)
                            if gone <= 0:
                                break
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
                L.other = max(0, -have)                          # (the account holds it the other way: said in the alert, case 51512)
                L.closed += gone
                L.cut += gone
                self.ev("manual_close", key=k, qty=gone, text=f"{gone} of {tsym} closed at the broker (not by Lens) — its stop / target cancelled, "
                                                             "nothing sent")
                out.append(k)
            # 2026-12-26 (world case 31838): one quant's exit and the owner's closing by hand in the same moment, another quant in the same
            # contract: everything was closed by hand AND Lens sold its part once more — the account holds it the other way
            z = self.__dict__.get("_later", {}).pop((tsym, side), None)
            if z and have < 0 and time.monotonic() - z[0] < 180:
                self._spawn(self._check_other_way(*z[1:]))
        self._gone, self._less = {x: v for x, v in self._gone.items() if x in seen}, less
        return out
