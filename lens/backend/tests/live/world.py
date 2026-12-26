"""Lens Live — the WHOLE live service in a made-up world (2026-12-26, owner: "create complete test cases for the complete live trading …
both NSE and commodity … it must not fall in any situation").

The other suites test the order desk (run.py, chaos.py) or one deployment. Here the real service runs as one piece: service.loops (feeds' ticks →
bars → minutes), paper.run (watch · minutes · reconcile · commands, every query on a real throwaway Postgres), execute.Exec, orders.Desk,
flatten's rules, the Rust stop watcher — with several quants on several broker accounts, NSE and MCX side by side. Only three things are made up:

  · THE CLOCK — the event loop sleeps by moving the clock, so 15 minutes of market take about a second and every run is repeatable;
  · THE EXCHANGE — one account = one book: limit / stop-limit orders matched on a price path, DAY orders end with the session, the freeze
    quantity, the tick, 10 actions a second, and every fault a broker showed us: refusals, a margin shortfall, slow or no answers (the order
    arrived or not), an order / position book that cannot be read or shows a fill late, a session ended by a new sign-in, thin or no buyers;
  · THE STRATEGY — a scripted one (which minute each trade enters and exits) in place of the indicators; its trades, stops, trailing and
    overnight hand-over go through the same Deployment code. (The real engine minute by minute = the replay tests.)

A case = a seed: 1 – 5 quants (NSE / MCX, buy / sell, 1 – 2 legs, 1 lot … many freeze slices, :59 / :00 / :01, intraday / positional, some
sharing one contract on one account), a window of the day (open, midday, the last minutes, overnight) and 0 – 12 things that go wrong or that
the owner does: closes by hand (whole / part), cancels a stop at the broker, Pause / Resume / Stop / Square off / Edit / Delete, Stop all orders /
Resume, signs out / in, the service or the database going down, feeds dying, the disk full.

THE MONEY RULES, looked at every half second and at the end (`Watch`): never the other way round; never more than the quant's quantity; stops never
cover more than is held; every held leg has a stop at the broker or is watched; orders bounded (no zombie), ≤ 10 a second, on the tick, whole
lots under the freeze, in the session, one order per tag; a stop / target the price reached and an exit the quant decided are really out; Lens's
count = the broker's; nothing after Stop; the service never dies. What Lens truly cannot do must be named in an alert.

  bash tests/live/world.sh --n 2000                (its own Postgres in a throwaway container; nothing real is touched)
  bash tests/live/world.sh --seed 123 --show       (one case with its story)   ·   --named (the written ones: one per bug found)"""
import argparse
import asyncio
import collections
import contextlib
import functools
import json
import os
import random
import re
import selectors
import sys
import time as _time
import traceback
import warnings
from datetime import date, datetime as RealDT, timedelta, timezone
from types import SimpleNamespace as NS

warnings.filterwarnings("ignore", message="coroutine .* was never awaited")
IST = timezone(timedelta(hours=5, minutes=30))
REAL = _time.perf_counter


# ─────────────────────────────── the clock ───────────────────────────────
class Clock:
    def __init__(self):
        self.base, self.mono = 0.0, 1000.0

    def set(self, dt):
        self.base = dt.timestamp() - self.mono

    def now(self):
        return self.base + self.mono

    def dt(self):
        return RealDT.fromtimestamp(self.now(), IST)


CLK = Clock()


class VDT(RealDT):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(CLK.now(), tz)


class Dead(Exception):
    """no timer left: the program waits for ever"""


class VSel(selectors.SelectSelector):
    def select(self, timeout=None):
        if timeout is None:
            raise Dead("everything waits for ever")
        if timeout > 0:
            CLK.mono += timeout
        return []


class VLoop(asyncio.SelectorEventLoop):
    world = None

    def __init__(self):
        super().__init__(VSel())

    def time(self):
        return CLK.mono

    def run_in_executor(self, ex, func, *args):
        inner = func
        if isinstance(func, functools.partial) and getattr(func.func, "__name__", "") == "run" and func.args:
            inner = func.args[0]
        t = self.create_task(self.world.thread(ex, func, args, inner))
        t.add_done_callback(lambda x: x.cancelled() or x.exception())
        return asyncio.shield(t)


class PoolTimeout(Exception):
    """couldn't get a connection after 30 sec"""
    wait = 0.0


class Killed(BaseException):
    """this process was killed: nothing it still does counts"""


def patch():
    """the clock everywhere the live code reads it"""
    import app.live.accounts
    import app.live.catchup
    import app.live.execute
    import app.live.flatten
    import app.live.hours
    import app.live.hub
    import app.live.notify
    import app.live.orders
    import app.live.paper
    import app.live.service
    _time.time = CLK.now
    _time.monotonic = lambda: CLK.mono
    _time.sleep = lambda s: None
    fmt = _time.strftime
    _time.strftime = lambda f, t=None: CLK.dt().strftime(f) if t is None else fmt(f, t)
    for n, m in list(sys.modules.items()):
        if n.startswith("app.live") and getattr(m, "datetime", None) is RealDT:
            m.datetime = VDT


# ─────────────────────────────── the exchange ───────────────────────────────
def client_class():
    from app.live.brokers.base import Broker, Network, OrderState, RateLimited, Rejected, SessionExpired

    class Client(Broker):
        """what Lens holds: one signed-in session at one account"""
        max_ops = 10
        broker = "sim"

        def __init__(self, x, token, gen):
            self.x, self.token, self.gen = x, token, gen

        def _in(self, what):
            w = self.x.w
            if self.gen != w.gen:
                raise Killed()
            self.x.sync()
            if w.fault("net", self.x.aid):
                e = Network("no answer: timed out")
                e.wait = w.r.uniform(1, 10)
                raise e
            if self.token != self.x.token:
                raise SessionExpired("Session Expired :  Invalid Session Key")
            if w.fault("rate", self.x.aid) and what in ("place", "modify", "cancel"):
                raise RateLimited("Rate_Limited")

        def _lost(self, f):
            """no answer: did it arrive?"""
            w = self.x.w
            if w.fault("lost", self.x.aid):
                if w.r.random() < 0.5 and self.token == self.x.token:
                    with contextlib.suppress(Rejected):
                        f()
                e = Network("no answer: timed out")
                e.wait = w.r.uniform(1, 10)
                raise e
            return f()

        def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
            self._in("place")
            return self._lost(lambda: self.x.place(c, side, int(qty), kind, price, trigger, product, tag))

        def modify(self, oid, c, qty, kind, price, trigger=None):
            self._in("modify")
            return self._lost(lambda: self.x.modify(oid, int(qty), kind, price, trigger))

        def cancel(self, oid):
            self._in("cancel")
            return self._lost(lambda: self.x.cancel(oid))

        def orders(self):
            self._in("orders")
            if self.x.w.fault("book", self.x.aid):
                raise Network("OrderBook: not JSON")
            return [OrderState(oid=o.oid, tag=o.tag, status=o.status, qty=o.qty, filled=o.filled, avg=o.avg, price=o.price, trigger=o.trigger,
                               kind=o.kind, side=o.side, tsym=o.tsym, reason=o.reason, raw={"norentm": o.at, "exch": self.x.w.con[o.tsym]["exch"]}) for o in self.x.book.values()]

        def positions(self):
            self._in("positions")
            if self.x.w.fault("posbook", self.x.aid):
                raise Network("PositionBook: not JSON")
            return self.x.positions()

        def position_rows(self):
            return [{"exch": self.x.w.con[t]["exch"], "tsym": t, "netqty": str(q), "prd": "M", "lp": str(self.x.w.px(self.x.w.con[t]["i"]) or ""),
                     "ti": str(self.x.w.con[t]["tick"])} for t, q in self.positions().items()]
    return Client


class Exch:
    """one account at the exchange"""

    def __init__(self, w, aid):
        self.w, self.aid = w, aid
        self.book, self.net, self.fills = {}, collections.Counter(), []      # fills: (time, tsym, signed quantity, tag)
        self.hand = collections.Counter()                                    # what the owner traded by hand (signed)
        self.token, self.n, self.acts, self.bad = 1, 0, [], []
        self.at = w.t0
        self.tags = {}

    def rej(self, why):
        from app.live.brokers.base import Rejected
        raise Rejected(why)

    def act(self, kind, tag, o=None):
        t = CLK.now()
        self.acts.append((t, kind, tag, o))
        self.w.say(f"   {kind} {tag}", *(o or ()))
        if sum(1 for a in self.acts[-12:] if t - a[0] < 1.0 and a[1] != "hand") > 10:
            self.bad.append(f"more than 10 order actions in one second at the broker ({tag})")

    def place(self, c, side, qty, kind, price, trigger, product, tag):
        w, ct = self.w, self.w.con.get(c.tsym)
        self.act("place", tag, (c.tsym, side, qty, kind, price, trigger))
        if ct is None:
            self.bad.append(f"an order for an unknown contract {c.tsym}")
            self.rej("Invalid Trading Symbol")
        if c.exch != ct["exch"]:
            self.bad.append(f"{tag}: exchange {c.exch}, the contract is at {ct['exch']}")
            self.rej("Invalid exchange")
        if tag in self.tags:
            self.bad.append(f"the tag {tag} was sent twice")
        if kind not in ("LMT", "SL-LMT"):
            self.bad.append(f"{tag}: a {kind} order")
        for p in (price, trigger):
            if p is not None and (p <= 0 or abs(p / ct["tick"] - round(p / ct["tick"])) > 1e-6):
                self.bad.append(f"{tag}: price {p} is not on the tick {ct['tick']}")
        if qty <= 0 or qty % ct["lot"] or qty >= ct["freeze"]:
            self.bad.append(f"{tag}: quantity {qty} (lot {ct['lot']}, freeze {ct['freeze']})")
        if not w.open(ct["mkt"]):
            if not w.open(ct["mkt"], CLK.now() - 3):
                self.bad.append(f"{tag}: sent while {ct['mkt']} is closed ({CLK.dt():%H:%M:%S})")
            self.rej("Rejected: market closed")
        if w.fault("refuse", self.aid):
            self.rej("RMS: rule check failed")
        d = 1 if side == "B" else -1
        opens = abs(self.net[c.tsym] + d * qty) > abs(self.net[c.tsym])
        if opens and w.fault("margin", self.aid):
            self.rej("RED:Margin Shortfall:INR 184936.49 Available:INR 881.70")
        self.n += 1
        oid = f"{self.aid}{self.n:06d}"
        o = NS(oid=oid, tag=tag, status="open", qty=qty, filled=0, avg=None, price=price, trigger=trigger, kind=kind, side=side, tsym=c.tsym, prd=product,
               reason="", armed=kind == "LMT", at=CLK.dt().strftime("%H:%M:%S %d-%m-%Y"), t=CLK.now())
        if w.fault("later", self.aid):
            o.status, o.reason = "rejected", "RMS: price band"
        self.book[oid], self.tags[tag] = o, oid
        self.match(o)
        return oid

    def find(self, oid):
        o = self.book.get(oid)
        if o is None or o.status != "open":
            self.rej("ORA: order not found")
        return o

    def modify(self, oid, qty, kind, price, trigger):
        o = self.find(oid)
        self.act("modify", o.tag, (o.tsym, o.side, qty, kind, price, trigger))
        o.qty, o.kind, o.price, o.trigger = max(qty, o.filled), kind, price, trigger
        if o.filled >= o.qty:
            o.status = "complete"
        self.match(o)

    def cancel(self, oid):
        o = self.find(oid)
        self.act("cancel", o.tag)
        o.status = "cancelled"

    def positions(self):
        f = self.w.fault("lag", self.aid)
        if not f:
            return {t: q for t, q in self.net.items()}
        cut, out = CLK.now() - f, collections.Counter(self.net)       # (fills of the last f seconds are not in the book yet)
        for t, s, q, _ in reversed(self.fills):
            if t < cut:
                break
            out[s] -= q
        return dict(out)

    def fill(self, o, n, p):
        o.avg = p if not o.filled else (o.avg * o.filled + p * n) / (o.filled + n)
        o.filled += n
        q = n if o.side == "B" else -n
        self.net[o.tsym] += q
        self.w.say(f"   filled {o.tag} {n} @ {p} → {o.tsym} {self.net[o.tsym]}")
        self.fills.append((self.at, o.tsym, q, o.tag))
        if o.filled >= o.qty:
            o.status = "complete"

    def match(self, o, t=None):
        i = self.w.con[o.tsym]["i"]
        p = self.w.px(i, t)
        if o.status != "open" or p is None:
            return
        if not o.armed:
            if not (p <= o.trigger if o.side == "S" else p >= o.trigger):
                return
            o.armed = True
        if not (p <= o.price if o.side == "B" else p >= o.price):
            return
        n, lot = o.qty - o.filled, self.w.con[o.tsym]["lot"]
        if self.w.fault("empty", i, t):
            return
        if self.w.fault("thin", i, t):
            n = min(n, lot * self.w.r.randint(0, 1))
        if n > 0:
            self.fill(o, n, p)

    def sync(self):
        """the market since the last look, half second by half second"""
        now = CLK.now()
        while self.at + 0.5 <= now:
            self.at += 0.5
            for o in [o for o in self.book.values() if o.status == "open"]:
                if self.w.open(self.w.con[o.tsym]["mkt"], self.at):
                    self.match(o, self.at)
                else:
                    o.status = "cancelled"                           # a DAY order ends with the session

    def by_hand(self, tsym, q):
        """the owner in the broker's own app (q signed)"""
        self.sync()
        self.net[tsym] += q
        self.hand[tsym] += q
        self.fills.append((CLK.now(), tsym, q, "hand"))
        self.acts.append((CLK.now(), "hand", "hand", (tsym, q)))


# ─────────────────────────────── the scripted strategy ───────────────────────────────
class PlanRun:
    """the day's trades of the script, worked out again each minute as the engine does (its events replayed)"""

    def __init__(self, d, t, mk, peek):
        from app.engine.sim import on_tick
        self.d, self.mk, self.N, self.vals, self.exit = d, mk, mk.N, {}, [None]
        s, N = d.s, mk.N
        plan = d.row["strategy"]["plan"].get(d.today.isoformat()) or {"in": [], "out": []}
        ent, ext = [False] * N, set(plan["out"])
        for g in plan["in"]:
            ent[g] = True
        for u, p in d.pins["c"].items():
            if 0 in p.get("e", {}):
                ent[u] = bool(p["e"][0][0])
        if not d.s["options"].get("positional"):
            ext.add(d.s["options"]["end"] - 1)
        self.entry, self.entry_nc, self.adj, self.adj_nc = [ent], [None], [[]], [[]]
        self._trs = {}
        legs = s["cases"][0]["legs"]
        refs = d.row["strategy"]["refs"]
        insts = [d.leg_inst(x) for x in refs]
        a = d.hub.today(insts, t, peek)[:, :, 3]

        def px(j, g):
            v = a[j, g]
            return None if v != v else round(float(v), 4)

        def ticks(tno, k, L, em, xg):
            """the watcher's events of a leg, those before xg"""
            for u, kind, p, sl, best, trails in d.ticks.get((tno, k), ()):
                if u < em or (xg is not None and u >= xg) or L["xg"] is not None:
                    continue
                if kind == 1:
                    L.update(sl=sl, best=best, trails=trails)
                else:
                    L.update(xg=max(u, em, 0), exit=p, reason={2: "trailing stop loss" if trails else "stop loss", 4: "take profit", 5: "squared off by you"}[kind])

        def close(tr, x):
            """the exits up to minute x (planned at the close of a minute in `ext`)"""
            for k, L in enumerate(tr["legs"]):
                if L["xg"] is not None:
                    continue
                gs = [g for g in ext if L["em"] <= g <= x and g >= 0]
                xp = min(gs) + 1 if gs else None
                ticks(tr["no"], k, L, L["em"], xp)
                if L["xg"] is None and xp is not None:
                    v = px(L["j"], xp - 1)
                    L.update(xg=xp, exit=L["entry"] if v is None else v, reason="exit")
            tr["open"] = any(L["xg"] is None for L in tr["legs"])
            return None if tr["open"] else max(L["xg"] for L in tr["legs"])

        free = 0
        if d.carry_in:
            tr = {"no": 0, "ci": 0, "em": -1, "legs": []}
            for x in d.carry_in["legs"]:
                L = {**x, "spec": legs[x["spec"][2]], "j": x["spec"][2], "eg": -1, "em": -1, "carried": True, "xg": None if x["open"] else -1}
                tr["legs"].append(L)
            self._trs[0] = tr
            e = close(tr, t)
            free = N + 1 if e is None else e
        no = 0
        for g in range(max(0, s["options"]["start"]), t + 1):
            if not ent[g] or g < free or no >= 60:
                continue
            em, new = g + 1, []
            for j, (sp, ref) in enumerate(zip(legs, refs)):
                pin = d.pins["ref"].get((em, j + 1))
                p = pin[1] if pin else px(j, g)
                if p is None:
                    break
                di = 1 if sp["action"] == "buy" else -1
                tick, qty = d.row["strategy"]["tick"], d.lot * sp["lots"]

                def level(v, sg):
                    return None if not v else on_tick(p + sg * di * p * v["value"] / 100, di * -sg, tick)
                sl = level(sp.get("sl"), -1)
                new.append({"ref": list(ref), "desc": str(ref), "spec": sp, "j": j, "no": j + 1, "eg": em, "em": em, "xg": None, "entry": p, "dir": di,
                            "action": sp["action"], "qty": qty, "lots": sp["lots"], "sl": sl, "sl0": sl, "tp": level(sp.get("tp"), 1), "tick": tick,
                            "trail": sp.get("trail"), "trails": 0, "best": 0.0, "exit": None, "reason": None})
            if len(new) < len(legs):
                continue
            no += 1
            tr = self._trs[no] = {"no": no, "ci": 0, "em": em, "legs": new}
            e = close(tr, t)
            if e is None:
                break
            free = e
        self.trades = []
        for no_, tr in self._trs.items():
            out = []
            for L in tr["legs"]:
                di, x = L["dir"], L["xg"]
                out.append({"ref": L["ref"], "instrument": L["desc"], "action": L["action"], "qty": L["qty"], "entry": L["entry"], "em": L["em"], "xm": x,
                            "exit": L["exit"], "reason": L["reason"], "carried": L.get("carried"),
                            "pnl": None if L["exit"] is None else round((L["exit"] - L["entry"]) * L["qty"] * di, 2)})
            self.trades.append({"no": no_, "case": "Case 1", "em": tr["em"], "legs": out})

    def carry_out(self):
        for no, tr in self._trs.items():
            if tr["open"]:
                keep = ("ref", "desc", "no", "entry", "dir", "action", "qty", "lots", "sl", "sl0", "tp", "tick", "trail", "trails", "best", "exit", "reason")
                return {"no": no, "ci": 0, "done": [], "base": 0.0, "mem": [],
                        "legs": [{**{k: L[k] for k in keep}, "open": L["xg"] is None, "spec": ["leg", 0, L["j"]]} for L in tr["legs"]]}
        return None


def make_dep():
    from app.engine.strategy import normalize
    from app.live import paper

    class Dep(paper.Deployment):
        def __init__(self, row, hub, c, today=None):
            W = VLoop.world
            if W.fault("build", row["id"]):
                raise RuntimeError("no stored data")
            self.id, self.row, self.hub = row["id"], row, hub
            self.today = today or CLK.dt().date()
            self.s = normalize({**{k: v for k, v in row["strategy"].items() if k not in ("plan", "refs", "tick")}, "from": self.today.isoformat(),
                                "to": self.today.isoformat()})
            self.idx = self.s["index"]
            paper.from_deploy(self.s, row.get("started_at"), self.today)
            self.lot = paper._lot(c, self.idx) * int(row["lot_mult"])
            self.why, self.built, self.gap, self.lots = None, CLK.now(), None, None
            self.seen, self.peek_on, self.pins = {}, False, {"c": {}, "ref": {}}
            f = paper.Feed(hub, c, self.idx)
            self.spot_i, self.fut_i, self.fut_exp, self.chains, self.monthly, self.inst_of, self.mkt = (
                f.spot_i, f.fut_i, f.fut_exp, f.chains, f.monthly, f.inst_of, f.mkt)
            self.fut2_i, self.fut2_exp, self.others = f.fut2_i, f.fut2_exp, {}
            self.open_min, self.slip = (555 if self.mkt == "NSE" else 540), 0.0
            self.ticks, self.armed, self.unwatched, self.day_stop, self.day_stop_why, self.void_q = {}, {}, [], None, None, []
            st0 = row.get("state") or {}
            self.carry_in = (st0.get("carry_in") if (st0.get("carry_day") or st0.get("day")) == self.today.isoformat() else st0.get("carry")) \
                if self.s["options"].get("positional") else None
            self.last_run, self.last_t, self.last_stored, self.hkey = None, 0, self.today, "w"

        def market(self, t):
            return NS(days=[self.today], N=375 if self.mkt == "NSE" else 895)

        def _run(self, t, mk):
            if VLoop.world.fault("step", self.id):
                raise RuntimeError("the engine failed")
            if self.void_q:
                self.apply_voids()
            run = PlanRun(self, t, mk, self.peek_on)
            return [run, run.trades, []]

        def price(self, mk, ref, t):
            return None

        def ind_values(self, run, u):
            return {}

        def checklist(self, run, u):
            return []
    return Dep


# ─────────────────────────────── the world ───────────────────────────────
NS_EXP, MX_EXP = "2026-12-29", "2027-01-14"
CONTRACTS = [  # i, name, under, kind, exchange, market, lot (broker), freeze, tick, base price, strike, cp
    ("NIFTY", "NIFTY", "INDEX", "NFO", "NSE", 65, 1756, 0.05, 25000.0, None, None),
    ("NIFTYFUT", "NIFTY", "FUT", "NFO", "NSE", 65, 1756, 0.05, 25040.0, None, None),
    ("NIFTYC25000", "NIFTY", "OPT", "NFO", "NSE", 65, 1756, 0.05, 142.0, 25000.0, "CE"),
    ("NIFTYP25000", "NIFTY", "OPT", "NFO", "NSE", 65, 1756, 0.05, 131.0, 25000.0, "PE"),
    ("NIFTYC25500", "NIFTY", "OPT", "NFO", "NSE", 65, 1756, 0.05, 6.4, 25500.0, "CE"),
    ("CRUDEOILM", "CRUDEOILM", "MCX", "MCX", "MCX", 10, 10010, 1.0, 5200.0, None, None),
    ("CRUDEOILMC5200", "CRUDEOILM", "MOPT", "MCX", "MCX", 10, 1010, 0.05, 118.0, 5200.0, "CE"),
    ("CRUDEOILMP5200", "CRUDEOILM", "MOPT", "MCX", "MCX", 10, 1010, 0.05, 104.0, 5200.0, "PE"),
]
OPTS = {"NSE": [2, 3, 4], "MCX": [6, 7]}


class Pool:
    """the database's connections, as this process sees them"""

    def __init__(self, w, gen):
        self.w, self.gen = w, gen

    @contextlib.contextmanager
    def connection(self, timeout=None):
        w = self.w
        if self.gen != w.gen:
            raise Killed()
        if w.fault("db", 0):
            t = 30.0 if timeout is None else timeout
            if not w.threads:
                CLK.mono += t                                        # asked in the event loop: everything stands still meanwhile
                w.frozen += t
            e = PoolTimeout(f"couldn't get a connection after {t:.2f} sec")
            e.wait = t if w.threads else 0.0
            raise e
        c = w.free.pop() if w.free else w.connect()
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            w.free.append(c)


class World:
    def __init__(self, spec, connect, show=False):
        self.spec, self.connect, self.show = spec, connect, show
        self.r = random.Random(spec.get("seed", 1))
        self.free, self.gen, self.threads, self.frozen = [], 0, 0, 0.0
        self.days = [RealDT.fromisoformat(d).replace(tzinfo=IST) for d in spec["days"]]
        self.day = 0
        self.t0 = self.days[0].timestamp()
        self.faults = []                                            # (kind, who, from, to, value)
        self.story, self.bad, self.alerts, self.errors = [], [], [], []
        self.con = {}
        self.inst = []
        for i, (n, u, k, ex, mkt, lot, fz, tick, base, strike, cp) in enumerate(CONTRACTS):
            self.con[n] = {"i": i, "exch": ex, "mkt": mkt, "lot": lot, "freeze": fz, "tick": tick, "base": base}
            self.inst.append({"i": i, "key": f"{ex}:{i}", "label": n, "under": u, "kind": k, "expiry": None if k == "INDEX" else MX_EXP if mkt == "MCX" else NS_EXP,
                              "strike": strike, "cp": cp, "fyers": n, "dhan_seg": ex, "dhan_id": str(i)})
        self.paths = {}
        self.accs = {}
        self.hub = None
        self.disk, self.sems = {}, {}
        self.procs, self.down = [], True
        self.over = False
        self.quiet_from = None

    # ── small things ──
    def say(self, *a):
        self.story.append(f"{CLK.dt():%d %b %H:%M:%S}.{int(CLK.now() * 10) % 10}  " + " ".join(str(x) for x in a))
        if self.show:
            print(self.story[-1], flush=True)

    def wrong(self, rule, text):
        if not any(b[0] == rule and b[1] == text for b in self.bad):
            self.bad.append((rule, text, f"{CLK.dt():%H:%M:%S}"))
            self.say("✗✗", rule, "—", text)

    def fault(self, kind, who, t=None):
        t = CLK.now() if t is None else t
        for k, w, a, b, v in self.faults:
            if k == kind and (w is None or w == who) and a <= t < b:
                return v
        return None

    def any_fault(self, back=0.0):
        t = CLK.now()
        return any(a <= t < b + back for _, _, a, b, _ in self.faults)

    def open(self, mkt, t=None):
        n = RealDT.fromtimestamp(CLK.now() if t is None else t, IST)
        m = n.hour * 60 + n.minute
        late = 23 * 60 + self.spec.get("mcx_close", 55)
        return n.weekday() < 5 and ((555 <= m < 930) if mkt == "NSE" else (540 <= m < late)) and mkt not in self.spec.get("closed", ()) \
            and f"{mkt}:{self.day}" not in self.spec.get("closed", ())       # (a holiday · on that day of the case only)

    def px(self, i, t=None):
        """the price at time t (None before its first trade)"""
        t = CLK.now() if t is None else t
        p = self.paths[self.day][i]
        k = int((t - self.days[self.day].timestamp()) * 2)
        return p[max(0, min(k, len(p) - 1))] if k >= 0 else None

    def make_paths(self):
        for d, start in enumerate(self.days):
            n = int(self.spec["secs"][d] * 2) + 4
            row = []
            for i, x in enumerate(self.con.values()):
                p, out, vol = x["base"], [], 0.0002 if x["base"] > 1000 else self.spec.get("vol", 0.0008)
                r = random.Random(f"{self.spec.get('seed', 1)}:{d}:{i}")
                jumps = {int(a * 2): m for dd, ii, a, m in self.spec.get("jumps", []) if dd == d and ii == i}
                for k in range(n):
                    p = max(x["tick"], p * (1 + r.gauss(0, vol)) * jumps.get(k, 1.0))
                    out.append(round(round(p / x["tick"]) * x["tick"], 2))
                row.append(out)
            self.paths[d] = row

    async def thread(self, ex, func, args, inner):
        """asyncio.to_thread / run_in_executor: a worker thread (a few at a time, as the real pool), a broker's answer takes its time"""
        who = getattr(inner, "__self__", None)
        client = type(who).__name__ == "Client"
        lat = 0.0
        if client:
            lat = self.r.uniform(0.03, 0.25)
            s = self.fault("slow", who.x.aid)
            if s:
                lat = self.r.uniform(s / 3, s)
        n = getattr(ex, "_max_workers", None) or self.spec.get("threads", 8)
        sem = self.sems.setdefault((id(ex) if ex is not None else 0, self.gen), asyncio.Semaphore(n))
        async with sem:
            a = lat * self.r.random()
            if a:
                await asyncio.sleep(a)
            exc = res = None
            self.threads += 1
            try:
                res = func(*args)
            except Killed:
                raise asyncio.CancelledError() from None
            except Exception as e:                                   # noqa: BLE001
                exc = e
            finally:
                self.threads -= 1
            rest = lat - a + float(getattr(exc, "wait", 0) or 0)
            if rest > 0:
                await asyncio.sleep(rest)
        if exc is not None:
            raise exc
        return res

    def sql(self, q, *a):
        """the test's own look at the database"""
        c = self.free.pop() if self.free else self.connect()
        try:
            cur = c.execute(q, a)
            rows = cur.fetchall() if cur.description else []
            c.commit()
            return rows
        except BaseException:
            c.rollback()
            raise
        finally:
            self.free.append(c)

    # ── the database's rows ──
    def seed_db(self):
        d = self.spec
        self.sql("TRUNCATE live_deployments, live_accounts, live_orders, live_events, live_commands RESTART IDENTITY CASCADE")
        self.sql("INSERT INTO lens_users (id, email, name, pw_hash, status) VALUES (1, 'world@example.com', 'World', 'x', 'approved') ON CONFLICT DO NOTHING")
        for u, lot in (("NIFTY", 65), ("CRUDEOILM", 10)):
            self.sql("INSERT INTO lot_sizes (idx, lot) VALUES (%s, %s) ON CONFLICT (idx) DO UPDATE SET lot = EXCLUDED.lot", u, lot)
        self.sql("INSERT INTO lens_scripts (symbol, name, grp, spot, step, lot, options_on, tick_opt, tick_fut) VALUES ('CRUDEOILM', 'Crude Oil Mini', 'commodity', "
                 "'MCX:CRUDEOILM26DECFUT', 50, 10, true, 0.05, 1) ON CONFLICT DO NOTHING")
        self.day_map()
        for a in d["accounts"]:
            r = self.sql("INSERT INTO live_accounts (user_id, broker, client_id, public, sealed, status) VALUES (1, %s, %s, %s::jsonb, '{\"session\": \"1\"}'::jsonb, "
                         "'connected') RETURNING id", a["broker"], a["id"], json.dumps({"session_at": self.stamp()}))
            self.accs[r[0]["id"]] = Exch(self, r[0]["id"])
        for q in d["deps"]:
            aid = list(self.accs)[q["acc"]]
            legs = [{"segment": "option", "expiry": "current_month" if q["mkt"] == "MCX" else "current_week", "cp": self.inst[g["i"]]["cp"], "strike": {"by": "atm"},
                     "lots": 1, "action": g["side"], "sl": {"unit": "pct", "value": g["sl"]} if g.get("sl") else None,
                     "tp": {"unit": "pct", "value": g["tp"]} if g.get("tp") else None, **({"trail": g["trail"]} if g.get("trail") else {})} for g in q["legs"]]
            und = "CRUDEOILM" if q["mkt"] == "MCX" else "NIFTY"
            strat = {"name": q["name"], "index": und, "from": "2026-12-28", "to": "2026-12-28",
                     "indicators": [{"id": "c1", "type": "candle", "source": "fut" if q["mkt"] == "MCX" else "spot", "tf": 1}],
                     "cases": [{"name": "Case 1", "entry": {"terms": [{"left": {"ind": "c1", "out": "close"}, "op": "above", "right": {"num": 0}}], "joins": []},
                                "exit": {"terms": [{"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 90000}}], "joins": []}, "legs": legs}],
                     "options": {"start": "09:16" if q["mkt"] == "NSE" else "09:01", "end": q.get("end", "15:15" if q["mkt"] == "NSE" else "23:45"), "max_trades_per_day": 50,
                                 **({"positional": {"days_before": 0}} if q.get("pos") else {})},
                     "plan": q["plan"], "tick": 0.05,
                     "refs": [["opt", self.inst[g["i"]]["expiry"], self.inst[g["i"]]["strike"], self.inst[g["i"]]["cp"]] for g in q["legs"]]}
            from app.live import paper
            st = paper.clean_settings(q.get("settings") or {}, bool(q.get("pos")))
            r = self.sql("INSERT INTO live_deployments (user_id, name, strategy, mode, account_id, lot_mult, settings, status, started_at) VALUES (1, %s, %s::jsonb, "
                         "'live', %s, %s, %s::jsonb, 'running', %s) RETURNING id", q["name"], json.dumps(strat), aid, q["lots"], json.dumps(st),
                         self.days[0] - timedelta(days=q.get("started_days", 1)))
            q["id"], q["aid"] = r[0]["id"], aid

    def day_map(self):
        day = self.days[self.day].date()
        self.sql("DELETE FROM live_instruments")
        for x in self.inst:
            c = self.con[x["label"]]
            if x["kind"] == "INDEX":
                continue
            opt = x["cp"] is not None
            self.sql("INSERT INTO live_instruments (day, exch, token, underlying, kind, expiry, strike, cp, lot, tick, fyers, shoonya, flattrade, freeze_qty, noren_lot, ok) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)", day, c["exch"], str(x["i"]), x["under"], "OPT" if opt else "FUT",
                     x["expiry"], x["strike"] or 0, x["cp"] or "", 1 if c["mkt"] == "MCX" else c["lot"], c["tick"], x["label"], x["label"], x["label"],
                     c["freeze"] // c["lot"] if c["mkt"] == "MCX" else c["freeze"], c["lot"])

    def stamp(self):
        return CLK.dt().astimezone(timezone.utc).isoformat(timespec="microseconds")

    # ── the service as a process ──
    def boot(self):
        from app import db, fyers
        from app.live import notify, paper, service
        from app.live.hub import Hub
        self.gen += 1
        self.down = False
        gen, pool = self.gen, Pool(self, self.gen)
        db.pool = service.pool = pool
        c = self.free.pop() if self.free else self.connect()          # (service.main loads the script list at its start)
        fyers.load_scripts(c, 0)
        c.commit()
        self.free.append(c)
        hub = self.hub = Hub([dict(x) for x in self.inst], day=CLK.dt().date())
        hub.w = self
        hub.reload(CLK.dt().date().isoformat())
        service.HUB.clear()
        service.HUB.update(hub=hub, day=CLK.dt().date().isoformat(), started=VDT.now(IST))
        paper.DEPS.clear()
        paper.MINUTE.clear()
        notify._SENT.clear()
        stop = asyncio.Event()
        self.say("Lens Live starts" if gen == 1 else f"Lens Live starts again (start {gen})")
        parts = getattr(service, "parts", None)
        runs = parts(hub, stop, pool) if parts else [service.loops(hub, stop), paper.run(hub, stop, pool)]

        async def part(co):
            try:
                await co
                e = RuntimeError("a part of the service ended")
            except (asyncio.CancelledError, Killed):
                return
            except BaseException as x:                               # noqa: BLE001
                e = x
            if gen == self.gen and not self.over:
                self.wrong("the service died", f"{type(e).__name__}: {str(e)[:160]} @ {where(e)}")
                asyncio.get_running_loop().call_soon(lambda: asyncio.ensure_future(self.restart(5)))
        self.procs = [asyncio.create_task(part(x)) for x in runs]

    async def kill(self):
        """the process is gone — wherever it was"""
        self.gen += 1
        self.down = True
        me = asyncio.current_task()
        for t in asyncio.all_tasks():
            if t is not me and t not in self.mine:
                t.cancel()
        await asyncio.sleep(0)
        self.procs = []

    async def restart(self, secs):
        if self.down:
            return
        t = asyncio.current_task()
        self.mine.add(t)
        self.say(f"the service goes down for {secs:.0f} s")
        await self.kill()
        await asyncio.sleep(secs)
        if not self.over and self.down:
            self.boot()

    async def feeder(self):
        """both vendors' ticks"""
        at, cum = self.days[self.day].timestamp(), 0
        while not self.over:
            now = CLK.now()
            while at + 0.5 <= now:
                at += 0.5
                cum += 10
                h = self.hub
                if h is None or self.down:
                    continue
                for v, name in ((0, "fyers"), (1, "dhan")):
                    if self.fault("feed", name, at):
                        if h.feed[name]["status"] == "connected":
                            h.state(name, "reconnecting", "closed")
                        continue
                    if h.feed[name]["status"] != "connected":
                        h.state(name, "connected")
                    for x in self.inst:
                        c = self.con[x["label"]]
                        if not self.open(c["mkt"], at) or self.fault("still", x["i"], at):
                            continue
                        p = self.px(x["i"], at)
                        if self.fault("junk", name, at):
                            h.put(v, x["i"], int(at), 0, 0.0, float("nan"), float("nan"))
                        h.put(v, x["i"], int(at), int(at), p, float(cum), float("nan"))
            await asyncio.sleep(0.5)

    # ── what goes wrong, and what the owner does ──
    def dep(self, a):
        return self.spec["deps"][a["dep"]]

    async def do(self, a):
        k, now = a["do"], CLK.now()
        self.say("»", json.dumps({x: v for x, v in a.items() if x not in ("at", "day")}))
        if k == "fault":
            who = a.get("who")
            if a["kind"] in ACC_FAULTS and who is not None:
                who = list(self.accs)[who]
            if a["kind"] in ("build", "step") and who is not None:
                who = self.spec["deps"][who]["id"]
            self.faults.append((a["kind"], who, now, now + a["secs"], a.get("v", 1)))
        elif k == "restart":
            await self.restart(a.get("secs", 10))
        elif k in ("hand", "part", "add", "nostop"):
            x = list(self.accs.values())[a["acc"]]
            tsym = self.inst[a["i"]]["label"]
            q = x.net[tsym]
            if not self.open(self.con[tsym]["mkt"]):
                return
            if k == "hand" and q:
                x.by_hand(tsym, -q)
            elif k == "part" and abs(q) > self.con[tsym]["lot"]:
                x.by_hand(tsym, -(q // abs(q)) * self.con[tsym]["lot"] * max(1, abs(q) // self.con[tsym]["lot"] // 2))
            elif k == "add":
                x.by_hand(tsym, a["q"] * self.con[tsym]["lot"])
            elif k == "nostop":
                for o in x.book.values():
                    if o.status == "open" and o.tsym == tsym and o.kind == "SL-LMT":
                        o.status = "cancelled"
        elif k in ("signin", "signout"):
            aid = list(self.accs)[a["acc"]]
            x = self.accs[aid]
            if k == "signout":                                       # signed out on Lens's Brokers page
                x.token += 1
                self.sql("UPDATE live_accounts SET sealed = sealed - 'session', status = 'saved' WHERE id = %s", aid)
            else:                                                    # Connect / the automatic sign-in: a new session, the old one ends
                x.token += 1
                await asyncio.sleep(a.get("gap", 1.0))               # (the broker's page … → Lens's row)
                self.sql("UPDATE live_accounts SET sealed = jsonb_set(sealed, '{session}', %s::jsonb), public = public || %s::jsonb, status = 'connected' WHERE id = %s",
                         json.dumps(str(x.token)), json.dumps({"session_at": self.stamp()}), aid)
        elif k == "halt":
            self.sql("UPDATE live_accounts SET public = public || %s::jsonb WHERE id = %s", json.dumps({"halted": {"why": "Stop all orders (you)", "at": "x"}}),
                     list(self.accs)[a["acc"]])
        elif k == "unhalt":
            self.sql("UPDATE live_accounts SET public = public - 'halted' WHERE id = %s", list(self.accs)[a["acc"]])
        elif k == "remove":
            i = list(self.accs)[a["acc"]]                             # (as the API does it: its quants stop with it)
            self.sql("UPDATE live_deployments SET status = 'stopped', stopped_at = clock_timestamp(), updated_at = clock_timestamp() WHERE account_id = %s AND mode = 'live' "
                     "AND status IN ('running', 'paused', 'stopping')", i)
            self.sql("DELETE FROM live_accounts WHERE id = %s", i)
        elif k in ("pause", "run", "stop", "edit", "delete"):
            i, n = self.dep(a)["id"], CLK.dt()
            t = n.hour * 60 + n.minute - (555 if self.dep(a)["mkt"] == "NSE" else 540)
            if k == "pause":
                self.sql("UPDATE live_deployments SET status = 'paused', hold_day = %s, hold_minute = %s, updated_at = clock_timestamp() WHERE id = %s AND status = 'running'",
                         n.date(), t, i)
            elif k == "run":
                self.sql("UPDATE live_deployments SET status = 'running', hold_day = NULL, hold_minute = NULL, updated_at = clock_timestamp() WHERE id = %s AND status = 'paused'", i)
            elif k == "stop":
                self.sql("UPDATE live_deployments SET status = 'stopping', updated_at = clock_timestamp() WHERE id = %s AND status IN ('running', 'paused')", i)
                self.dep(a)["stopped_at"] = now
            elif k == "edit":
                self.sql("UPDATE live_deployments SET updated_at = clock_timestamp() WHERE id = %s", i)
            else:
                g = self.sql("DELETE FROM live_deployments WHERE id = %s RETURNING name, held", i)
                self.dep(a)["deleted"] = now
                left = [f"{x['qty']} × {x['tsym']}" for x in ((g[0]["held"] if g else None) or {}).get("legs") or [] if x.get("qty")]
                if left:                                          # (as main.deployment_act)
                    from app.live import notify
                    notify.left_behind(i, g[0]["name"], None, left)
        elif k == "square":
            self.sql("INSERT INTO live_commands (dep_id, kind, detail) SELECT id, 'square_leg', %s::jsonb FROM live_deployments WHERE id = %s",
                     json.dumps({"tno": a["tno"], "k": a["k"]}), self.dep(a)["id"])

    async def acts(self):
        t0 = self.days[self.day].timestamp()
        for a in sorted((a for a in self.spec["acts"] if a.get("day", 0) == self.day), key=lambda a: a["at"]):
            await asyncio.sleep(max(0.0, t0 + a["at"] - CLK.now()))
            t = asyncio.create_task(self.do(a))
            self.mine.add(t)

    async def calm(self):
        """the last minutes of a case: everything that was wrong is over, the owner has signed in again and pressed Resume — from here on
        Lens must bring everything in order by itself"""
        await asyncio.sleep(max(0.0, self.days[self.day].timestamp() + self.spec["calm"][self.day] - CLK.now()))
        self.faults = [(k, w, a, min(b, CLK.now()), v) for k, w, a, b, v in self.faults]
        for aid, x in self.accs.items():
            r = self.sql("SELECT sealed ? 'session' AS s, sealed->>'session' AS k, public ? 'halted' AS h FROM live_accounts WHERE id = %s", aid)
            if r and (not r[0]["s"] or r[0]["k"] != str(x.token)):
                await self.do({"do": "signin", "acc": list(self.accs).index(aid), "gap": 0.2})
            if r and r[0]["h"]:
                await self.do({"do": "unhalt", "acc": list(self.accs).index(aid)})
        if self.down and not self.over:
            self.boot()
        self.quiet_from = CLK.now()
        self.say("— all quiet from here —")
        for _ in range(6):                                           # (a stop Lens wrote meanwhile, by a fault still on its way)
            await asyncio.sleep(10)
            for aid in self.accs:
                if self.sql("SELECT public ? 'halted' AS h FROM live_accounts WHERE id = %s", aid) and \
                        self.sql("SELECT public ? 'halted' AS h FROM live_accounts WHERE id = %s", aid)[0]["h"]:
                    await self.do({"do": "unhalt", "acc": list(self.accs).index(aid)})

    async def main(self):
        self.mine = {asyncio.current_task()}
        CLK.set(self.days[0])
        self.make_paths()
        self.seed_db()
        self.watch = Watch(self)
        for d in range(len(self.days)):
            if d:
                await self.kill()
                for x in self.accs.values():                         # the night: DAY orders end, tomorrow's order book is empty, the session ends
                    x.sync()
                    x.book, x.tags = {}, {}
                self.day = d
                CLK.set(self.days[d])
                self.day_map()
                self.faults = []
                for aid, x in self.accs.items():
                    x.at = CLK.now()
                    x.token += 1
                    self.sql("UPDATE live_accounts SET sealed = jsonb_set(sealed, '{session}', %s::jsonb), public = public || %s::jsonb, status = 'connected' WHERE id = %s",
                             json.dumps(str(x.token)), json.dumps({"session_at": self.stamp()}), aid)
                self.disk = {}
                self.watch.new_day()
            self.over = False
            self.boot()
            side = [asyncio.create_task(c) for c in (self.feeder(), self.acts(), self.watch.run(), self.calm())]
            self.mine |= set(side)
            await asyncio.sleep(self.spec["secs"][d])
            self.watch.end(d == len(self.days) - 1)
            self.over = True
            for t in side:
                t.cancel()
                if t.done() and not t.cancelled() and t.exception():
                    raise t.exception()
        await self.kill()
        for t in asyncio.all_tasks():
            if t is not asyncio.current_task():
                t.cancel()


ACC_FAULTS = ("net", "rate", "lost", "book", "posbook", "refuse", "margin", "later", "lag", "slow")


def where(e):
    tb = traceback.extract_tb(e.__traceback__)
    own = [f for f in tb if "/app/app/" in f.filename or "app/live" in f.filename] or list(tb)
    return " < ".join(f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(own[-3:]))


# ─────────────────────────────── the rules ───────────────────────────────
class Watch:
    """the money rules — on what the broker holds and received, never on what Lens says"""

    def __init__(self, w):
        self.w = w
        self.since = {}                                              # (rule, what) → since when it is wrong
        self.seen_acts = {}
        self.exits = {}

    def new_day(self):
        self.since = {}

    def held(self, key, cond, secs, rule, text):
        """wrong only when it lasts"""
        if not cond:
            self.since.pop(key, None)
            return
        t = self.since.setdefault(key, CLK.now())
        if CLK.now() - t > secs:
            self.w.wrong(rule, text)

    def legs(self, x):
        """leg key → its net at the broker from its own orders (signed), today's + carried from the watch's own memory"""
        net = collections.Counter()
        for _, s, q, tag in x.fills:
            if tag != "hand":
                net[(":".join(tag.split(":")[:3]), s)] += q
        return net

    def told(self, *words, since=0.0):
        return any(t >= since and any(w in a for w in words) for t, a in self.w.alerts)

    async def run(self):
        while not self.w.over:
            await asyncio.sleep(0.5)
            for x in self.w.accs.values():
                x.sync()
                self.look(x)

    def sides(self, x, tsym):
        """the directions Lens's quants hold this contract in on this account"""
        out = set()
        for q in self.w.spec["deps"]:
            if q["aid"] == x.aid:
                for g in q["legs"]:
                    if self.w.inst[g["i"]]["label"] == tsym:
                        out.add((1 if g["side"] == "buy" else -1))
        return out

    def look(self, x):
        w = self.w
        for b in x.bad:
            w.wrong("order rules", b)
        for tsym in list(x.net):
            c = w.con[tsym]
            if not w.open(c["mkt"]):
                continue
            net, d = x.net[tsym], self.sides(x, tsym)
            added = sum(a["q"] * c["lot"] for a in w.spec["acts"] if a["do"] == "add" and w.inst[a["i"]]["label"] == tsym and list(w.accs)[a["acc"]] == x.aid)
            most = sum(q["lots"] * c["lot"] for q in w.spec["deps"] if q["aid"] == x.aid for g in q["legs"] if w.inst[g["i"]]["label"] == tsym)
            if len(d) == 1:
                dd = next(iter(d))
                self.held(("opp", x.aid, tsym), dd * net < min(0, dd * added), 25 if not w.any_fault(60) else 60, "held the other way round",
                          f"{tsym}: {net} at the broker") if not self.told("other way", "opposite") else None
                self.held(("more", x.aid, tsym), dd * net > most + max(0, dd * added), 5, "more than the quant's quantity", f"{tsym}: {net}, at most {most}")
                # (a quant deleted while it held, and no other one left on this account: nobody looks after it, the alert says to cancel its stop)
                alone = not any(q["aid"] == x.aid and not q.get("deleted") and not q.get("stopped_at") for q in w.spec["deps"])
                theirs = {str(q["id"]) for q in w.spec["deps"] if q.get("deleted") and alone and self.told("cancel its stop")}
                stops = sum(o.qty - o.filled for o in x.book.values() if o.status == "open" and o.tsym == tsym and (1 if o.side == "B" else -1) == -dd
                            and o.tag.split(":")[0] not in theirs
                            and o.tag.split(":")[3:4] and o.tag.split(":")[3][:2] in ("sl", "tp"))
                ok = not w.any_fault(60) and not w.down and self.signed(x)
                self.held(("stops", x.aid, tsym), ok and stops > max(0, dd * net), 75, "stop orders cover more than is held",
                          f"{tsym}: {stops} in stop / target orders, {net} held")
            self.zombie(x, tsym)

    def signed(self, x):
        r = self.w.sql("SELECT public ? 'halted' AS h, sealed->>'session' AS k FROM live_accounts WHERE id = %s", x.aid)
        return bool(r) and not r[0]["h"] and r[0]["k"] == str(x.token)

    def zombie(self, x, tsym):
        """after a contract was closed by hand: at most one batch that was already on its way (per leg), and never a stream"""
        t = CLK.now()
        new = [a for a in x.acts if a[1] == "place" and t - a[0] < 60 and a[3][0] == tsym and a[3][3] == "LMT"]
        per = collections.Counter((":".join(a[2].split(":")[:3]), a[2].split(":")[3].split(".")[0]) for a in new)      # one leg's try = one, whatever its slices
        legs = collections.Counter(k[0] for k in per)
        for k, n in legs.items():
            if n > 16:
                self.w.wrong("a stream of orders", f"{tsym}: {n} tries in a minute for leg {k}")

    def end(self, last):
        """the case is over: Lens had quiet minutes to bring everything in order"""
        from app.live import paper
        w = self.w
        if w.frozen > 1 and not w.spec.get("old"):
            w.wrong("the service stood still", f"{w.frozen:.0f} s waiting for the database in the event loop")
        for t, e in w.errors:
            w.wrong("an error inside the service", e)
        if last and w.spec.get("expect"):
            self.expect(w.spec["expect"])
        for aid, x in w.accs.items():
            x.sync()
            row = w.sql("SELECT id, public ? 'halted' AS h FROM live_accounts WHERE id = %s", aid)
            gone = not row
            lens = collections.Counter()
            for q in [q for q in w.spec["deps"] if q["aid"] == aid]:
                mkt = q["mkt"]
                d = paper.DEPS.get(q["id"])
                st = w.sql("SELECT status, state, held FROM live_deployments WHERE id = %s", q["id"])
                if st and d is None and st[0]["status"] != "stopped" and not w.down:
                    w.wrong("a quant is not running", f"{q['name']}: {(st[0]['state'] or {}).get('error')}")
                    continue
                ex = getattr(d, "exec", None) if d is not None else None
                real = ex.real if ex else {}
                for (tno, k), r in real.items():
                    L = ex.desk.legs.get(r["key"])
                    if L is not None and L.qty:
                        lens[L.c.tsym] += L.qty if L.side == "B" else -L.qty
                if d is None or ex is None or d.last_run is None:
                    if st and st[0]["status"] == "stopped" and not self.named(q, None):
                        sums = collections.Counter()                 # (in one day's trade number, out the next day's: added up by contract)
                        for (key, s), n in self.legs(x).items():
                            if key.startswith(f"{q['id']}:"):
                                sums[s] += n
                        for s, n in sums.items():
                            if n and not x.hand[s] and w.open(mkt):
                                w.wrong("held after Stop", f"{q['name']} {s}: {n}")
                    continue
                if not w.open(mkt) and not q.get("pos"):
                    # (what the owner bought by hand is theirs: case 31427)
                    mine = collections.Counter()
                    for a in w.spec["acts"]:
                        if a["do"] == "add" and list(w.accs)[a["acc"]] == aid:
                            mine[w.inst[a["i"]]["label"]] += a["q"] * w.con[w.inst[a["i"]]["label"]]["lot"]
                    out = [(key, s, n) for (key, s), n in self.legs(x).items() if key.startswith(f"{q['id']}:") and n and x.net[s] not in (0, mine[s])]
                    for key, s, n in out:
                        # (two quants the opposite way in one contract: the owner's closing by hand covered this one's part — nothing of it is
                        # counted any more and the account holds exactly what Lens counts for the others: case 32014)
                        cnt = [(k_, L) for k_, L in ex.desk.legs.items() if L.c.tsym == s and L.qty > 0] if ex is not None else None
                        if x.hand[s] and cnt is not None and not any(k_.startswith(f"{q['id']}:") for k_, _ in cnt) \
                                and sum(L.qty if L.side == "B" else -L.qty for _, L in cnt) == x.net[s] - mine[s]:
                            continue
                        if not self.named(q, s):
                            w.wrong("still held after the session (intraday)", f"{q['name']} {s}: {n}")
                    continue
                for tno, tr in d.last_run._trs.items():
                    for k, L in enumerate(tr["legs"]):
                        r = real.get((tno, k))
                        s = w.inst[d.leg_inst(L["ref"])]["label"]
                        DL = ex.desk.legs.get(f"{q['id']}:{tno}:{k}")
                        n = DL.qty if DL is not None else 0
                        done = L["xg"] is not None and L["xg"] < d.last_t - 1
                        if done and n and not gone:
                            w.wrong("the exit did not happen", f"{q['name']} trade {tno} leg {k + 1} ({s}): {n} still counted, {x.net[s]} at the broker, "
                                                              f"state {r and r['state']}, {DL.stuck}")
                        if not done and L["xg"] is None and n and not gone and w.open(mkt) and (L["sl"] is not None or L["tp"] is not None):
                            at, _ = ex.desk.protected(r["key"]) if r else (False, False)
                            seen = any(int(z[0]) == d.id and int(z[1]) == tno * 1000 + k and z[5] for z in w.hub.bars.watch_state())
                            if not at and not seen:
                                w.wrong("held without a stop", f"{q['name']} trade {tno} leg {k + 1} ({s}): {n} held, no stop at the broker, not watched")
                            px = w.px(w.con[s]["i"])
                            dd = L["dir"]
                            sl = DL.sl_level if DL.sl_level is not None else L["sl"]
                            if sl is not None and px and dd * (px - sl) < -0.03 * sl:
                                w.wrong("past its stop and still held", f"{q['name']} trade {tno} leg {k + 1} ({s}): stop {sl}, price {px}")
                if st and st[0]["status"] == "stopping" and CLK.now() - (q.get("stopped_at") or CLK.now()) > 180 and w.open(mkt):
                    w.wrong("Stop did not finish", f"{q['name']}")
            if gone:
                continue
            for tsym in set(x.net) | set(lens):
                if not w.open(w.con[tsym]["mkt"]):
                    continue
                own = sum(a["q"] * w.con[tsym]["lot"] for a in w.spec["acts"] if a["do"] == "add" and w.inst[a["i"]]["label"] == tsym and list(w.accs)[a["acc"]] == aid)
                left = [q for q in w.spec["deps"] if q["aid"] == aid and (q.get("deleted") or q.get("stopped_at"))]
                if x.net[tsym] != lens[tsym] + own and not own and not left and not self.told("lost", "in doubt", "not known"):
                    w.wrong("Lens's count is not the broker's", f"{tsym}: Lens {lens[tsym]}, broker {x.net[tsym]}")
                if not lens[tsym] and x.net[tsym] and not own and not self.named(None, tsym) \
                        and not (left and self.told(f"{tsym}: Lens")):       # (its quant deleted while Lens was down: the difference is said)
                    w.wrong("held at the broker and Lens does not know", f"{tsym}: {x.net[tsym]}")

    def expect(self, e):
        """what a written case (world_named.py) must end with, beyond the rules"""
        w = self.w
        for aid, x in w.accs.items():
            net = {s: n for s, n in x.net.items() if n}
            if e.get("flat") and net:
                w.wrong("not flat at the end", str(net))
            if "net" in e and net != e["net"]:
                w.wrong("not what must be held", f"{net}, should be {e['net']}")
            n = sum(1 for a in x.acts if a[1] == "place")
            if n > e.get("most", 10 ** 9):
                w.wrong("more orders than needed", f"{n} orders, at most {e['most']}")
            if n < e.get("least", 0):
                w.wrong("fewer orders than needed", f"{n} orders, at least {e['least']}")
        for word in e.get("alert", ()):
            if not self.told(word):
                w.wrong("not said", f"no alert with “{word}”")

    def named(self, q, s):
        """an alert that says Lens could not do it and what to look at"""
        return any((s is None or s in a) and any(x in a for x in ("check the broker", "Check the broker", "close it", "protect", "Protect")) for _, a in self.w.alerts)


# ─────────────────────────────── random cases ───────────────────────────────
WINDOWS = {   # first minute, seconds, the market(s)
    "open": ("09:14:20", 720), "mcx_open": ("08:59:20", 720), "mid": ("11:02:10", 720), "evening": ("19:31:05", 720), "nse_close": ("15:19:20", 760),
    "mcx_close": ("23:42:20", 860)}


def spec_of(seed):
    """a seed → a case"""
    r = random.Random(seed)
    kind = r.choices(["open", "mcx_open", "mid", "evening", "nse_close", "mcx_close", "night"], [18, 8, 26, 14, 14, 10, 10])[0]
    day = "2026-12-28"
    if kind == "night":
        w1, w2 = ("nse_close", "open") if r.random() < 0.6 else ("mcx_close", "mcx_open")
        days, secs = [f"{day}T{WINDOWS[w1][0]}", f"2026-12-29T{WINDOWS[w2][0]}"], [WINDOWS[w1][1], WINDOWS[w2][1]]
    else:
        w1 = kind
        days, secs = [f"{day}T{WINDOWS[kind][0]}"], [WINDOWS[kind][1]]
    mk = {"open": ["NSE", "NSE", "MCX"], "mcx_open": ["MCX"], "mid": ["NSE", "NSE", "MCX"], "evening": ["MCX"], "nse_close": ["NSE", "NSE", "MCX"], "mcx_close": ["MCX"]}[w1]
    accounts = [{"broker": r.choice(["shoonya", "flattrade"]), "id": f"W{k}"} for k in range(r.choices([1, 2], [3, 1])[0])]
    deps = []
    for n in range(r.choices([1, 2, 3, 4, 5], [35, 30, 18, 10, 7])[0]):
        mkt = r.choice(mk)
        pos = kind == "night" and r.random() < 0.85
        acc = r.randrange(len(accounts))
        legs = []
        for i in r.sample(OPTS[mkt], r.choices([1, 2], [3, 1])[0]):
            legs.append({"i": i, "side": r.choices(["buy", "sell"], [3, 1])[0], "sl": r.choice([10, 12, 18, 25]) if r.random() < 0.92 else None,
                         "tp": r.choice([12, 20, 40]) if r.random() < 0.4 else None})
            if legs[-1]["sl"] and r.random() < 0.35:
                legs[-1]["trail"] = {"x": 3, "y": 1.5}
        op = 555 if mkt == "NSE" else 540
        plan = {}
        for j, dd in enumerate(days):
            t = RealDT.fromisoformat(dd)
            m0 = t.hour * 60 + t.minute - op
            span = range(max(m0 + 1, 1), m0 + secs[j] // 60 - 3)
            ins = sorted(r.sample(list(span), min(len(span), r.randint(1, 3)))) if len(span) else []
            outs = [] if pos and j < len(days) - 1 and r.random() < 0.8 else [min(m0 + secs[j] // 60 - 3, g + r.randint(1, 7)) for g in ins]
            if pos and j:
                outs.append(m0 + r.randint(3, 9))
            plan[t.date().isoformat()] = {"in": ins, "out": outs}
        big = r.random()
        lots = r.choice([1, 1, 2, 3]) if big < 0.8 else r.choice([30, 80, 200])
        st = {"entry_at": r.choice(["59", "00", "01"]), "entry_buffer_pct": r.choice([1.0, 2.0]), "entry_cancel_s": r.choice([5, 10, 20]), "entry_retries": r.randint(0, 2),
              "entry_every_s": 1, "exit_buffer_pct": r.choice([2.0, 3.0]), "exit_retries": r.randint(2, 5), "exit_every_s": r.choice([1, 3]),
              "sll_buffer_pct": r.choice([0.0, 0.5, 2.0]), "sl_at_broker": r.random() < 0.85, "sltp_basis": r.choice(["traded", "traded", "signal"]),
              "squareoff_on_fail": r.random() < 0.9, "product": "NRML" if pos else r.choice(["NRML", "MIS"])}
        if r.random() < 0.1:
            st["day_max_loss"] = r.choice([300.0, 1500.0])
        end = {"nse_close": r.choice(["15:20", "15:25", "15:29"]), "mcx_close": r.choice(["23:45", "23:50", "23:54"])}.get(w1)
        deps.append({"name": f"Q{n + 1}", "acc": acc, "mkt": mkt, "legs": legs, "plan": plan, "lots": lots, "settings": st, "pos": pos, **({"end": end} if end and not pos else {})})
    used = sorted({g["i"] for q in deps for g in q["legs"]})
    jumps, acts = [], []
    calm = [s - (300 if s < 800 else 330) for s in secs]
    if w1 in ("nse_close", "mcx_close"):
        calm[0] = 420
    for j in range(len(days)):
        for _ in range(r.choices([0, 1, 2, 4], [2, 4, 4, 2])[0]):
            jumps.append([j, r.choice(used), r.uniform(60, secs[j] - 100), r.choice([0.7, 0.8, 0.88, 0.95, 1.06, 1.15, 1.3, 1.5])])
        for _ in range(r.choices([0, 1, 2, 4, 7, 11], [10, 25, 25, 20, 13, 7])[0]):
            at = r.uniform(20, calm[j])
            acc, dep = r.randrange(len(accounts)), r.randrange(len(deps))
            g = r.choice(deps[dep]["legs"])
            k = r.choices(["fault", "restart", "hand", "part", "nostop", "signin", "signout", "halt", "pause", "stop", "edit", "delete", "square", "add", "remove"],
                          [40, 9, 9, 4, 4, 5, 4, 4, 4, 5, 6, 1, 6, 1, 0.5])[0]
            a = {"day": j, "at": round(at, 1), "do": k}
            if k == "fault":
                f = r.choice(["net", "rate", "lost", "book", "posbook", "refuse", "margin", "later", "lag", "slow", "empty", "thin", "feed", "feed", "junk", "still", "db", "disk", "step", "build"])
                a.update(kind=f, secs=round(r.choice([0.6, 2, 5, 12, 40, 100]), 1))
                a["who"] = acc if f in ACC_FAULTS else g["i"] if f in ("empty", "thin", "still") else r.choice(["fyers", "dhan", None]) if f in ("feed", "junk") else dep if f in ("step", "build") else None
                if f == "lag":
                    a["v"] = r.choice([1, 2, 4])
                if f == "slow":
                    a["v"] = r.choice([2, 5, 9])
            elif k == "restart":
                a["secs"] = r.choice([2, 8, 25, 70])
            elif k in ("hand", "part", "nostop", "add"):
                a.update(acc=deps[dep]["acc"], i=g["i"])
                if k == "add":
                    a["q"] = r.choice([1, 2]) * (1 if g["side"] == "buy" else -1)
            elif k in ("signin", "signout", "halt", "remove"):
                a["acc"] = acc
                if k == "signin":
                    a["gap"] = r.choice([0.3, 1.0, 3.0])
                if k in ("signout", "halt"):
                    acts.append({"day": j, "at": round(min(calm[j], at + r.uniform(5, 120)), 1), "do": "signin" if k == "signout" else "unhalt", "acc": acc})
            else:
                a["dep"] = dep
                if k == "pause" and r.random() < 0.7:
                    acts.append({"day": j, "at": round(at + r.uniform(5, 120), 1), "do": "run", "dep": dep})
                if k == "square":
                    a.update(tno=r.choice([1, 1, 2]), k=r.randrange(len(deps[dep]["legs"])))
            acts.append(a)
    return {"seed": seed, "days": days, "secs": secs, "calm": calm, "accounts": accounts, "deps": deps, "acts": acts, "jumps": jumps, "vol": r.choice([0.0004, 0.001, 0.0025])}


# ─────────────────────────────── running them ───────────────────────────────
def run_case(spec, connect, show=False):
    from app.live import accounts, hub as hub_mod, notify, paper, service
    w = World(json.loads(json.dumps(spec)), connect, show)
    VLoop.world = w
    Client = client_class()
    paper.Deployment = make_dep()
    accounts.broker_of = lambda acc, base=None: Client(w.accs[acc["id"]], int((acc["sealed"] or {}).get("session") or 0), w.gen)

    def send(text, key=None, every=600, uid=None):
        w.alerts.append((CLK.now(), text))
        w.say("✉", text)
        return True
    notify.send, notify.inbox = send, lambda *a, **k: True

    def write(self, day):
        if w.fault("disk", None):
            raise OSError(28, "No space left on device")
        rows, self.done = self.done, []
        w.disk.setdefault(day, []).extend(rows)
        return len(rows)

    def reload(self, day):
        n = 0
        for a in w.disk.get(day, []):
            self.keep_day(a)
            n += len(a)
        return n
    hub_mod.Hub.write, hub_mod.Hub.reload = write, reload

    def exit_(code=0):
        raise SystemExit(code)
    service.os = NS(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
    service.os._exit = exit_

    def print_exc(*a, **k):
        e = sys.exc_info()[1]
        if isinstance(e, PoolTimeout) or w.fault("db", 0) or isinstance(e, OSError) or "the engine failed" in str(e) or "no stored data" in str(e):
            return                                                    # (the fault itself, reported)
        w.errors.append((CLK.now(), f"{type(e).__name__}: {str(e)[:140]} @ {where(e)}"))
        w.say("‼", w.errors[-1][1])
    traceback.print_exc = print_exc
    loop = VLoop()

    def handler(lp, ctx):
        e = ctx.get("exception")
        if isinstance(e, (Killed, PoolTimeout)) or "was destroyed" in str(ctx.get("message")) and w.over:
            return
        w.errors.append((CLK.now(), f"{ctx.get('message')} {type(e).__name__ if e else ''} {str(e)[:120] if e else ''} {where(e) if e else ''}"))
    loop.set_exception_handler(handler)
    asyncio.set_event_loop(loop)
    t0 = REAL()
    out = io_quiet()
    try:
        with contextlib.redirect_stdout(out if not show else sys.stdout):
            loop.run_until_complete(w.main())
    except Dead as e:
        w.wrong("everything stands still", str(e))
    except Exception as e:                                           # noqa: BLE001 — the test itself
        w.bad.append(("the test failed", f"{type(e).__name__}: {e} @ {where(e)}", ""))
    finally:
        with contextlib.suppress(Exception):
            loop.run_until_complete(asyncio.sleep(0))
        loop.close()
        for c in w.free:
            c.close()
    return {"seed": spec.get("seed"), "name": spec.get("name"), "bad": w.bad, "alerts": len(w.alerts), "secs": round(REAL() - t0, 2),
            "orders": sum(len(x.acts) for x in w.accs.values()), "fills": sum(len(x.fills) for x in w.accs.values()), "story": w.story}


def io_quiet():
    import io
    return io.StringIO()


def setup(url, name):
    import psycopg
    from psycopg.rows import dict_row

    def connect():
        return psycopg.connect(url.rsplit("/", 1)[0] + "/" + name, row_factory=dict_row)
    return connect


def worker(args):
    url, name, specs = args
    patch()
    connect = setup(url, name)
    out = []
    for s in specs:
        x = run_case(spec_of(s) if isinstance(s, int) else s, connect)
        if not x["bad"]:
            x["story"] = []
        out.append(x)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--from", dest="start", type=int, default=1)
    p.add_argument("--seed", type=int)
    p.add_argument("--show", action="store_true")
    p.add_argument("--named", action="store_true")
    p.add_argument("--only")
    p.add_argument("--seeds", help="these seeds only: 3,17,204")
    p.add_argument("--par", type=int, default=6)
    p.add_argument("--out")
    a = p.parse_args()
    url = os.environ["DATABASE_URL"]
    if "world" not in url:
        sys.exit("this test needs its own throwaway database (bash tests/live/world.sh)")
    import multiprocessing as mp
    import psycopg
    from app import db
    from app import inbox, users
    from app import fyers
    from app.engine import runner
    from app.live import accounts, hub, instruments, paper
    todo = [fyers.SCRIPTS_MIGRATE]
    for part in (db.SCHEMA, fyers.SCRIPTS_SCHEMA, users.SCHEMA, runner.SCHEMA, instruments.SCHEMA, accounts.SCHEMA, hub.SCHEMA, paper.SCHEMA, inbox.SCHEMA):
        todo += [part] if "$$" in part else [x.strip() for x in re.sub(r"--[^\n]*", "", part).split(";") if x.strip()]
    with psycopg.connect(url, autocommit=True) as c:              # an empty database: a table may point at one made further down
        while todo:
            left = []
            for st in todo:
                try:
                    c.execute(st)
                except psycopg.Error as e:
                    left.append((st, e))
            if len(left) == len(todo):
                sys.exit(f"the tables: {left[0][1]}\n{left[0][0][:200]}")
            todo = [x[0] for x in left]
    admin = psycopg.connect(url.rsplit("/", 1)[0] + "/postgres", autocommit=True)
    if a.named or a.only:
        from .world_named import CASES
        jobs = [c for c in CASES if not a.only or a.only in c["name"]]
    elif a.seed is not None:
        jobs = [a.seed]
    elif a.seeds:
        jobs = [int(x) for x in a.seeds.split(",")]
    else:
        jobs = list(range(a.start, a.start + a.n))
    par = min(a.par, len(jobs))
    src = url.rsplit("/", 1)[1]
    for k in range(par):
        admin.execute(f"DROP DATABASE IF EXISTS w{k}")
        admin.execute(f"CREATE DATABASE w{k} TEMPLATE {src}")
    t0 = REAL()
    if len(jobs) == 1:
        patch()
        res = [run_case(spec_of(jobs[0]) if isinstance(jobs[0], int) else jobs[0], setup(url, "w0"), a.show)]
    else:
        import gc
        import app.live.service                                   # noqa: F401 — read once here, shared by every worker
        import app.live.autologin, app.live.execute, app.live.flatten, app.live.paper   # noqa: E401, F401
        gc.freeze()
        size = 25 if len(jobs) > 300 else 5
        chunks, res, ctx = [jobs[k:k + size] for k in range(0, len(jobs), size)], [], mp.get_context("fork")
        free, running, told = [f"w{k}" for k in range(par)], [], 0

        def child(args, pipe):
            pipe.send(worker(args))
            pipe.close()
        while chunks or running:
            while chunks and free:
                n, ch = free.pop(), chunks.pop(0)
                rx, tx = ctx.Pipe(False)
                q = ctx.Process(target=child, args=((url, n, ch), tx))
                q.start()
                tx.close()
                running.append((n, q, rx, ch, REAL()))
            for x in list(running):
                n, q, rx, ch, at = x
                got = None
                if rx.poll(0.01):
                    with contextlib.suppress(EOFError):
                        got = rx.recv()
                elif q.is_alive() and REAL() - at < 60 + 25 * len(ch):
                    continue
                running.remove(x)
                if got is None:
                    q.kill()
                    got = [{"seed": ch[0] if isinstance(ch[0], int) else None, "name": None, "alerts": 0, "secs": 0, "orders": 0, "fills": 0, "story": [],
                            "bad": [("the test failed", f"a worker stopped or hung in cases {ch[0]} …", "")]}]
                q.join()
                free.append(n)
                res += got
                for z in got:                                      # said at once: a long run is read while it runs
                    for y in z["bad"][:1]:
                        print(f"  ✗ {z['name'] or z['seed']}: {y[0]} — {y[1][:200]} ({y[2]})", flush=True)
            if len(res) // 250 > told:
                told = len(res) // 250
                print(f"  {len(res)} of {len(jobs)} · {sum(bool(z['bad']) for z in res)} wrong · {REAL() - t0:.0f} s", flush=True)
            _wait(0.02)
    bad = [x for x in res if x["bad"]]
    kinds = collections.Counter(b[0] for x in bad for b in {b[0]: b for b in x["bad"]}.values())
    for k, n in kinds.most_common():
        ex = [(x["name"] or x["seed"], next(b for b in x["bad"] if b[0] == k)) for x in bad if any(b[0] == k for b in x["bad"])][:4]
        print(f"✗ {k} — {n} cases")
        for s, b in ex:
            print(f"     {s}: {b[1][:230]} ({b[2]})")
    print(f"{len(res) - len(bad)} of {len(res)} passed · {sum(x['orders'] for x in res):,} order actions · {sum(x['fills'] for x in res):,} fills · {REAL() - t0:.0f} s", flush=True)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(sorted(bad, key=lambda x: str(x["seed"])), f, ensure_ascii=False, indent=1)
    sys.exit(1 if bad else 0)


_sleep = _time.sleep


def _wait(s):
    _sleep(s)


if __name__ == "__main__":
    main()
