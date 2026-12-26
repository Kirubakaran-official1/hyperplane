"""A trade held overnight (positional) and Lens restarting — in market hours, after the close, over the weekend, over a holiday, before the open,
in the first minute (owner 2026-12-26: "check what happens if I restart with a positional trade holding, in market hours and out of the market
hours … I want to strengthen the live trading … create the proper test cases").

  docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v ./backend/app:/app/app lens-api python -m tests.live.positional_restart_unit

No stored data and no real broker. The clock is made up; the order desk (orders.Desk), the order layer (execute.Exec), the stop watcher (the
Rust one, through the hub) and the overnight hand-over (paper.rolled, Deployment.arm_carry / absorb / arm) are the real code; the broker is the
simulated exchange with what a real one does at night: a DAY order ends at the close, the next day's order book is empty, the position stays,
the sign-in ends. Every case checks the ACCOUNT: what is held, that one stop (never two) covers exactly that, and that nothing is ever sold twice.
Part D (the database: save / roll_day) runs in one transaction that is rolled back."""
import asyncio
import copy
import sys
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.engine.strategy import normalize
from app.live import hours, paper
from app.live.brokers.base import Contract, SessionExpired
from app.live.brokers.sim import Shadow, Sim
from app.live.execute import Exec
from app.live.hub import Hub
from app.live.orders import Desk

IST = timezone(timedelta(hours=5, minutes=30))
THU, FRI, SAT, SUN, MON = (date(2026, 12, d) for d in (24, 25, 26, 27, 28))     # (Friday 25 December = a holiday)
EXP = "2026-12-29"
FAIL = []
CLOCK = [datetime(2026, 12, 24, 9, 0, tzinfo=IST)]
hours.now_ist = lambda: CLOCK[0]
S = dict(paper.clean_settings({}), entry_cancel_s=1, exit_every_s=0.05, exit_retries=3)


def ok(cond, what, info=""):
    print(("PASS " if cond else "FAIL ") + what + (f"   [{info}]" if not cond and info != "" else ""), flush=True)
    if not cond:
        FAIL.append(what)


def quant(legs, mcx=False):
    return {"name": "HOLD", "index": "CRUDEOIL" if mcx else "NIFTY", "from": "2026-12-24", "to": "2026-12-24",
            "indicators": [{"id": "c1", "type": "candle", "source": "fut" if mcx else "spot", "tf": 1}],
            "cases": [{"name": "Case 1", "entry": {"terms": [{"left": {"ind": "c1", "out": "close"}, "op": "above", "right": {"num": 0}}], "joins": []},
                       "exit": {"terms": [{"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 90000}}], "joins": []},
                       "legs": legs}],
            "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 1, "positional": {"days_before": 0}}}


def leg(cp="CE", action="buy", sl=20, trail=None, tp=None):
    return {"segment": "option", "expiry": "current_week", "cp": cp, "strike": {"by": "atm"}, "lots": 1, "action": action,
            "sl": {"unit": "pct", "value": sl} if sl else None, "tp": {"unit": "pct", "value": tp} if tp else None, **({"trail": trail} if trail else {})}


class Exchange(Sim):
    """the simulated exchange over several days"""

    def __init__(self):
        super().__init__()
        self.signed, self.hide, self.dark = True, 0, 0        # signed in · the position book empty for the next n reads · the order book unreadable for n reads
        self.night_calls = 0

    def _in(self):
        if not self.signed:
            raise SessionExpired("Session Expired : Invalid Session Key")

    def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
        self._in()
        if not hours.in_session("MCX" if c.exch == "MCX" else "NSE"):
            self.night_calls += 1
        oid = super().place(c, side, qty, kind, price, trigger, product, tag)
        self.book[oid].raw["norentm"] = CLOCK[0].strftime("%H:%M:%S %d-%m-%Y")
        return oid

    def orders(self):
        self._in()
        if self.dark:
            self.dark -= 1
            raise OSError("no answer")
        return super().orders()

    def positions(self):
        self._in()
        if self.hide:
            self.hide -= 1
            return {}
        return super().positions()

    def close_day(self):
        for o in self.book.values():
            if o.status == "open":
                o.status = "cancelled"

    def new_day(self):
        self.book.clear()


class World:
    """one live quant on one account over several days; `db` = its row in the database (state, held)"""

    def __init__(self, legs, settings=None, mcx=False, shadow=False):
        self.strat, self.mcx, self.shadow = quant(legs, mcx), mcx, shadow
        self.s = {**S, **(settings or {}), **({"shadow": True} if shadow else {})}
        self.norm = normalize(copy.deepcopy(self.strat))
        self.x = Exchange()
        self.db = {"state": {}, "held": {}}
        self.legs, self.no, self.entry_day = [], 1, None       # the engine's trade
        self.alerts, self.events, self.dkevents = [], [], []
        self.exch, self.kinds = ("MCX", ("MCX", "MOPT")) if mcx else ("NFO", ("INDEX", "OPT"))
        self.und = "CRUDEOIL" if mcx else "NIFTY"
        self.desk = None

    # ── the parts ──
    def new_hub(self):
        inst = [{"i": 0, "key": "P", "label": "P", "under": self.und, "kind": self.kinds[0], "fyers": "P", "expiry": EXP if self.mcx else None}]
        for k, L in enumerate(self.strat["cases"][0]["legs"]):
            inst.append({"i": k + 1, "key": f"O{k}", "label": "", "under": self.und, "kind": self.kinds[1], "expiry": EXP, "strike": 25000.0, "cp": L["cp"], "fyers": f"O{k}"})
        self.hub = Hub(inst, day=CLOCK[0].date())

    def con(self, tsym):
        return Contract(exch=self.exch, tsym=tsym, lot=1, tick=0.05, inst=int(tsym[1:]) + 1)

    async def start(self, desk=True):
        """the service starts (or the day changes with desk=False): what paper.one_minute does for this deployment"""
        today = CLOCK[0].date()
        if desk or self.desk is None:
            self.new_hub()
            b = Shadow(lambda t: self.x.ltp.get(t)) if self.shadow else self.x
            self.b = b
            self.desk = Desk(b, lambda c: self.x.ltp.get(c.tsym), on_event=self.on_desk, poll=0.02)
            self.desk.aid, self.desk.shadow = 1, self.shadow
            if hasattr(self.desk, "trading"):
                self.desk.hours = lambda exch, grace=0: (hours.in_session("MCX" if exch == "MCX" else "NSE", CLOCK[0])
                                                         or hours.in_session("MCX" if exch == "MCX" else "NSE", CLOCK[0] - timedelta(minutes=grace))) and self.d.ever_priced()
            self.desk.start()
        r = {"id": 7, "name": "HOLD", "settings": self.s, "state": self.db["state"], "held": self.db["held"], "user_id": 1}
        if hasattr(paper, "rolled"):
            patch, h = paper.rolled(r["state"], r["held"], today)
            r["state"] = self.db["state"] = {**r["state"], **(patch or {})}
            r["held"] = self.db["held"] = h if h is not None else r["held"]
        d = paper.Deployment.__new__(paper.Deployment)
        st0 = r["state"]
        d.__dict__.update(id=7, row=r, hub=self.hub, today=today, s=self.norm, idx=self.und, mkt="MCX" if self.mcx else "NSE", open_min=540 if self.mcx else 555,
                          ticks={}, armed={}, unwatched=[], seen={}, last_run=None, others={}, slip=0.0, spot_i=0, day_stop=None, alerts=[], void_q=[],
                          inst_of={(EXP, 25000.0, L["cp"]): k + 1 for k, L in enumerate(self.strat["cases"][0]["legs"])}, fut_i=None, fut_exp=None,
                          carry_in=st0.get("carry_in") if (st0.get("carry_day") or st0.get("day")) == today.isoformat() else st0.get("carry"))
        for u_day, u_rows in self.events:                        # today's stored ticks, as a restart reads them back
            if u_day == today:
                d.load_ticks([{"detail": x} for k, x in u_rows if k == "tick"])
                for k, x in u_rows:
                    if k == "paper_out":
                        d.seen[paper.ekey(x["e"])] = paper.eprice(x["e"])
        self.d = d
        ex = Exec(d, self.desk, self.pool(), {"id": 1, "broker": "shoonya"})
        ex.contract = lambda ref, script=None: (self.con(f"O{d.leg_inst(ref) - 1}"), None)
        ex.contract_of = self.con
        ex.alert = self.alerts.append
        ex.log = lambda *a, **k: None
        ex.event = lambda kind, det: self.events.append((today, [(kind, det)]))
        self.desk.on_protect = lambda key, which, q, a: self.d.exec.protect_filled(key, which, q, a)
        self.ex = d.exec = ex
        await ex.recover()
        await asyncio.sleep(0.05)

    def pool(self):
        w = self

        class C:
            def execute(self, q, a=None):
                import json
                if "SET held" in q:
                    w.db["held"] = json.loads(a[0])
                elif '"carry": null' in q:
                    w.db["state"] = {**w.db["state"], "carry": None, "carry_in": None}
                return self

            def fetchone(self): return None
            def fetchall(self): return []
            def __enter__(self): return self
            def __exit__(self, *a): return False
        return NS(connection=lambda: C())

    def on_desk(self, kind, det):
        self.dkevents.append((kind, det))
        if kind == "alert":
            self.alerts.append(det.get("text") or "")

    async def kill(self):
        await self.desk.stop()
        self.desk = None

    async def restart(self):
        await self.kill()
        await self.start()

    # ── the market ──
    async def at(self, day, hms, *px, loop=True):
        """the clock moves to day hms; px = the legs' prices now (None = no trade)"""
        h = [int(x) for x in hms.split(":")] + [0]
        CLOCK[0] = datetime(day.year, day.month, day.day, h[0], h[1], h[2], tzinfo=IST)
        ts = int(CLOCK[0].timestamp())
        if px:
            self.hub.put(0, 0, ts, ts, 25000.0, float("nan"), float("nan"))
        for k, p in enumerate(px):
            if p is not None:
                self.hub.put(0, k + 1, ts, ts, float(p), float("nan"), float("nan"))
                self.x.feed(f"O{k}", float(p))
        self.hub.flush()
        await self.take(self.hub.wq.pop(7, None))
        if loop:
            await self.loop()
        await asyncio.sleep(0.08)

    async def take(self, evs):
        if evs:
            rows = self.d.absorb(evs)
            self.events.append((self.d.today, rows))
            for kind, x in rows:
                if kind == "tick":
                    L = self.legs[x["k"]]
                    if x["kind"] == 1:
                        L["sl"], L["best"], L["trails"] = x["sl"], x["best"], x["trails"]
                    else:
                        L.update(open=False, xg=0)
            await self.ex.on_ticks(rows)

    async def loop(self, n=1):
        """what paper.commands does every 2 s in the session"""
        for _ in range(n):
            if hasattr(self.d, "arm_carry") and self.d.today == CLOCK[0].date() and hours.in_session(self.d.mkt) and self.d.ever_priced():
                self.d.arm_carry()
                await self.take(self.hub.wq.pop(7, None))
                await self.ex.ensure()
            await asyncio.sleep(0.01)

    async def step(self, new=()):
        """a minute's step: the engine's trade as it stands, armed again, its orders"""
        d, N = self.d, 895 if self.mcx else 375
        now_state, evs = self.hub.watch_take(7)
        await self.take(evs)
        days = [x for x in (THU, MON) if x <= d.today]
        D = len(days) - 1
        t = CLOCK[0].hour * 60 + CLOCK[0].minute - d.open_min - 1
        held = d.today == self.entry_day or bool(d.carry_in)
        run = NS(mk=NS(days=days), N=N, _trs={(self.no if d.today == self.entry_day else 0): {"ci": 0, "legs": self.legs}} if held and self.legs else {})
        d.last_run, d.last_t = run, t
        d.arm(run, t, None, now_state)
        await self.take(self.hub.wq.pop(7, None))
        await self.ex.on_step({"new": list(new), "minute": t})
        self.db["state"] = {**self.db["state"], "day": d.today.isoformat(), "carry_day": d.today.isoformat(), "carry": self.carry(), "carry_in": d.carry_in}
        await asyncio.sleep(0.05)

    def carry(self):
        if not any(L["open"] for L in self.legs):
            return None
        return {"no": self.no if self.d.today == self.entry_day else 0, "ci": 0, "done": [], "base": 0.0, "mem": [],
                "legs": [{**{k: v for k, v in L.items() if k not in ("eg", "xg", "spec")}, "spec": ["leg", 0, k], "exp": EXP} for k, L in enumerate(self.legs)]}

    async def enter(self, *px, day=THU):
        """day 1, 10:00: the quant takes its trade and is filled at px"""
        await self.at(day, "9:59:30", *px)
        self.entry_day, em = day, 600 - self.d.open_min
        for k, p in enumerate(px):
            sp = self.norm["cases"][0]["legs"][k]
            dr = 1 if sp["action"] == "buy" else -1
            lvl = lambda tg, sg: None if not tg else round(p * (1 + sg * tg["value"] / 100), 2)
            self.legs.append({"desc": f"O{k}", "entry": float(p), "qty": 75, "dir": dr, "action": sp["action"], "lots": 1, "ref": ["opt", EXP, 25000.0, sp["cp"]],
                              "sl": lvl(sp.get("sl"), -dr), "sl0": lvl(sp.get("sl"), -dr), "tp": lvl(sp.get("tp"), dr), "trail": sp.get("trail"), "trails": 0, "best": 0.0,
                              "open": True, "tick": 0.05, "spec": sp, "eg": em, "xg": None, "no": k + 1})
        await self.at(day, "10:00:01", *px)
        await self.step([("in", self.no, k, em, str(L["ref"]), L["action"], 75, L["entry"]) for k, L in enumerate(self.legs)])
        await asyncio.sleep(0.1)

    async def night(self, close=True):
        """15:29 → the close: the last step, the DAY orders end at the exchange"""
        day = CLOCK[0].date()
        await self.at(day, "15:29:58")
        await self.step()
        self.x.close_day()
        await self.at(day, "15:31:00", loop=False)
        await asyncio.sleep(0.1)

    # ── what the account holds ──
    def pos(self):
        return {k: v for k, v in (self.b if self.shadow else self.x).pos.items() if v}

    def stops(self):
        return sorted((o.tsym, o.side, o.qty - o.filled, o.trigger) for o in (self.b if self.shadow else self.x).book.values() if o.status == "open" and o.kind == "SL-LMT")

    def sent(self, part):
        return [o for o in self.x.book.values() if f":{part}" in o.tag]


async def held_world(legs=None, px=(100,), **kw):
    w = World(legs or [leg(trail={"x": 20, "y": 10})], **kw)
    CLOCK[0] = datetime(2026, 12, 24, 8, 55, tzinfo=IST)
    await w.start()
    await w.enter(*px)
    return w


async def over_the_weekend(w, restarts=True):
    await w.night()
    if not restarts:
        for day, hm in ((FRI, "0:00:46"), (SAT, "0:00:46"), (SUN, "0:00:46"), (MON, "0:00:46")):
            await w.at(day, hm, loop=False)
            w.x.new_day()
            await w.start(desk=False)
        return
    for day, hm in ((THU, "20:00:00"), (FRI, "8:55:05"), (SAT, "8:55:05"), (SAT, "18:00:00"), (SUN, "8:55:05"), (MON, "8:55:05")):
        await w.at(day, hm, loop=False)
        if day != THU:
            w.x.new_day()
        await w.restart()


# ── the cases ──
async def a_in_hours():
    print("— A. restart in market hours —")
    w = await held_world()
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, 80.0)], "bought 75, one stop at 80", (w.pos(), w.stops()))
    await w.at(THU, "10:30:00", 125)                             # +25 %: trailed once (the stop 80 → 90)
    lvl = w.stops()[0][3]
    ok(lvl > 80, f"trailed: the stop order moved to {lvl}")
    await w.restart()
    await w.at(THU, "10:30:20", 126)
    await w.at(THU, "10:31:01", 124)
    await w.step()
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, lvl)] and len(w.sent("in")) == 1, "after the restart: the same position, the same ONE stop, no second entry",
       (w.pos(), w.stops()))
    await w.at(THU, "11:00:00", lvl)
    ok(not w.pos() and not w.stops(), "the stop closes it once: flat, nothing left resting", (w.pos(), w.stops()))
    await w.kill()


async def b_nights(restarts):
    how = "restarted at 20:00, on the holiday, twice on Saturday, on Sunday, on Monday 08:55" if restarts else "never restarted (the service lives through the midnights)"
    print(f"— B. held from Thursday to Monday, {how} —")
    w = await held_world()
    await w.at(THU, "10:30:00", 125)
    lvl = w.stops()[0][3]
    n0 = len(w.alerts)
    await over_the_weekend(w, restarts)
    ok(w.x.night_calls == 0, "nothing sent while the market is closed", w.x.night_calls)
    ok(not [a for a in w.alerts[n0:] if "cancelled at the broker" in a or "STOPPED" in a or "by hand" in a or "not at the broker" in a],
       "no false alarm in the nights (the stop's own end at the close, an empty order book)", w.alerts[n0:])
    ok((w.d.carry_in or {}).get("legs") and w.ex.real.get((0, 0), {}).get("state") == "open", "Monday 08:55: the trade is known, held 75", w.ex.real)
    await w.at(MON, "9:15:02", 118)
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, lvl)], f"Monday 09:15:02: ONE stop back at the trailed level {lvl} (not the first one, 80)", w.stops())
    ok(w.d.armed.get((0, 0)) and abs(w.d.armed[(0, 0)]["row"][4] - lvl) < 1e-6, "…and watched from the first price", w.d.armed)
    await w.at(MON, "9:15:20", 119)
    await w.at(MON, "9:16:01", 119)
    await w.step()
    await w.loop(3)
    ok(w.stops() == [("O0", "S", 75, lvl)], "after the first candle: still one stop", w.stops())
    if restarts:
        await w.restart()                                        # and a restart in Monday's session
        await w.at(MON, "9:20:00", 119)
        await w.at(MON, "9:21:01", 119)
        await w.step()
        ok(w.stops() == [("O0", "S", 75, lvl)] and not w.sent("in"), "a restart on Monday 09:20: one stop, no entry", w.stops())
    await w.at(MON, "10:00:00", 146)                             # trails again
    ok(w.stops() and w.stops()[0][3] > lvl, "it trails on from there", w.stops())
    await w.ex.exit_leg(0, 0, "exit condition")
    ok(not w.pos() and not w.stops() and sum(o.filled for o in w.sent("out")) == 75, "the quant's own exit closes it: 75 sold once, no stop left", (w.pos(), w.stops()))
    await w.kill()


async def c_gap():
    print("— C. the next open is past the stop —")
    for px, what in ((70, "a gap down to 70 (stop 80)"), (79.95, "a tick past it")):
        w = await held_world()
        await over_the_weekend(w)
        await w.at(MON, "9:15:01", px)
        await asyncio.sleep(0.4)
        await w.loop(2)
        ok(not w.pos() and not w.stops(), f"{what}: out in the first seconds, flat", (w.pos(), w.stops(), w.alerts[-3:]))
        ok(sum(o.filled for o in w.x.book.values() if o.side == "S") == 75, "sold exactly 75", [(o.tag, o.filled) for o in w.x.book.values()])
        n = sum(1 for e in w.d.ticks.get((0, 0), ()) if e[1] in (2, 4))
        ok(n == 1, "the engine is told once", w.d.ticks)
        await w.kill()
    w = await held_world()
    await over_the_weekend(w)
    await w.at(MON, "9:15:01", 95)
    await w.at(MON, "9:15:30", 78)                               # inside the first minute, a jump over the stop's limit: Lens takes it out
    ok(w.stops(), "(the stop order alone does not fill: its limit was jumped over)")
    await asyncio.sleep(3.6)
    ok(not w.pos() and not w.stops(), "a fall inside the first minute (before any candle has closed): the stop closes it", (w.pos(), w.stops()))
    await w.kill()


async def d_not_signed_in():
    print("— D. the account is not signed in at the open —")
    w = await held_world()
    await over_the_weekend(w)
    w.desk.paused = "the broker account is signed out in Lens"
    w.x.signed = False
    await w.at(MON, "9:15:02", 100)
    await w.loop(4)
    ok(any("NO stop" in a for a in w.alerts) and not w.stops() and not w.desk.halted, "said plainly: held, no stop yet; the account is not stopped", (w.alerts[-2:], w.desk.halted))
    ok(sum("NO stop" in a for a in w.alerts) == 1, "said once")
    w.x.signed, w.desk.paused = True, None
    await w.at(MON, "9:40:00", 101)
    ok(w.stops() == [("O0", "S", 75, 80.0)], "signed in at 09:40: the stop is placed at once", w.stops())
    await w.kill()

    w = await held_world()                                       # restarted while signed out: the order book cannot be read
    await w.night()
    w.x.signed = False
    for day in (SAT, MON):
        await w.at(day, "8:55:05", loop=False)
        w.x.new_day()
        await w.restart()
    ok(w.db["held"].get("legs") and w.db["held"]["legs"][0]["qty"] == 75, "restarts while signed out: what is held is not forgotten", w.db["held"])
    await w.at(MON, "9:15:02", 100)
    await w.at(MON, "9:16:01", 100)
    await w.step()
    ok(not w.x.book and not w.desk.halted, "09:16, still signed out: nothing sent, the account not stopped", (w.desk.halted, w.x.book))
    w.x.signed = True
    await w.at(MON, "9:30:00", 99)
    await w.loop(2)
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, 80.0)], "signed in at 09:30: found and protected", (w.pos(), w.stops()))
    await w.kill()


async def e_by_hand():
    print("— E. closed at the broker while Lens was not looking —")
    w = await held_world()
    await over_the_weekend(w)
    w.x.pos["O0"] = 0
    await w.at(MON, "9:15:02", 100)
    ok(not w.x.book, "nothing in the position book: nothing sent", w.x.book)
    await w.loop(6)
    ok(not w.x.book and not w.stops() and w.d.carry_in is None and w.db["state"]["carry"] is None, "closed by hand: counted closed, no order, the quant is free again",
       (w.x.book, w.d.carry_in))
    await w.ex.exit_leg(0, 0, "exit condition")
    ok(not w.pos() and not w.x.book, "a later exit sends nothing (never a new short)", w.pos())
    await w.kill()

    w = await held_world()
    await over_the_weekend(w)
    w.x.hide = 2                                                 # the position book is still being prepared
    await w.at(MON, "9:15:02", 100)
    await w.loop(4)
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, 80.0)] and w.d.carry_in, "a position book empty for the first two reads is not believed: protected", w.stops())
    await w.kill()

    w = await held_world()
    await over_the_weekend(w)
    w.x.pos["O0"] = 50
    await w.at(MON, "9:15:02", 100)
    ok(w.stops() == [("O0", "S", 50, 80.0)], "25 sold by hand: the stop covers the 50 left (more would open a short)", w.stops())
    await w.at(MON, "9:17:00", 80)
    await asyncio.sleep(0.1)
    ok(not w.pos(), "…and closes exactly them", w.pos())
    await w.kill()


async def f_unreadable():
    print("— F. the order book cannot be read after a restart in the session —")
    w = await held_world()
    await w.kill()
    w.x.dark = 8
    await w.start()
    await w.at(THU, "11:01:01", 100)
    n = len(w.x.book)
    await w.step([("in", 2, 0, 106, str(w.legs[0]["ref"]), "buy", 75, 100.0)])
    ok(len(w.x.book) == n and w.pos() == {"O0": 75} and len(w.stops()) == 1, "not read: no entry, nothing given up; the stop keeps resting", (w.pos(), w.stops()))
    await w.loop(8)
    ok(w.ex.real.get((1, 0), {}).get("state") == "open" and w.stops() == [("O0", "S", 75, 80.0)], "read again: the position is known, the same one stop", (w.ex.real, w.stops()))
    await w.kill()


async def g_stop_at_night():
    print("— G. the quant is stopped at night —")
    w = await held_world()
    await over_the_weekend(w)
    ok(w.ex.holding() and not w.ex.in_session(), "Monday 08:55, Stop pressed: it holds, and the market is closed → the exit waits for the open")
    await w.at(MON, "9:15:01", 100)
    ok(w.ex.in_session(), "09:15: the exit may go")
    await w.ex.exit_leg(0, 0, "stopped (square off)")
    ok(not w.pos() and not w.stops() and not w.ex.holding() and w.x.night_calls == 0, "sold at the open, once; no order was sent at night", (w.pos(), w.stops()))
    await w.kill()


async def h_settings():
    print("— H. other kinds of positions —")
    w = await held_world(settings={"sl_at_broker": False})       # "Lens watches": no order rests
    await w.at(THU, "10:30:00", 125)
    lvl = w.legs[0]["sl"]
    await over_the_weekend(w)
    await w.at(MON, "9:15:02", 110)
    ok(not w.x.book and w.d.armed.get((0, 0)) and abs(w.d.armed[(0, 0)]["row"][4] - lvl) < 1e-6, f"Lens watches the stop: no order, watched at the trailed {lvl} from the open", w.d.armed)
    await w.at(MON, "9:15:20", lvl - 0.5)
    await asyncio.sleep(0.3)
    ok(not w.pos(), "touched in the first minute: Lens sells it", w.pos())
    await w.kill()

    w = await held_world([leg("CE", "sell", 50), leg("PE", "sell", 50)], px=(100, 90))
    ok(w.stops() == [("O0", "B", 75, 150.0), ("O1", "B", 75, 135.0)], "a sold straddle: two buy stops", w.stops())
    await over_the_weekend(w)
    await w.at(MON, "9:15:02", 110, 85)
    ok(w.pos() == {"O0": -75, "O1": -75} and w.stops() == [("O0", "B", 75, 150.0), ("O1", "B", 75, 135.0)], "Monday: both legs held, both stops back", w.stops())
    await w.at(MON, "9:15:40", 150, 60)
    await asyncio.sleep(0.2)
    ok(w.pos() == {"O1": -75} and w.stops() == [("O1", "B", 75, 135.0)], "one stopped out: the other keeps its stop", (w.pos(), w.stops()))
    await w.restart()
    await w.at(MON, "9:17:00", 145, 61)
    await w.loop(3)
    ok(w.pos() == {"O1": -75} and w.stops() == [("O1", "B", 75, 135.0)], "a restart after that: the closed leg stays closed, one stop for the other", (w.pos(), w.stops()))
    await w.kill()

    w = await held_world([leg("CE", "buy", 20, tp=50)])          # a target too: watched by Lens beside the resting stop
    await over_the_weekend(w)
    await w.at(MON, "9:15:02", 120)
    await w.at(MON, "9:15:30", 151)
    await asyncio.sleep(0.3)
    ok(not w.pos() and not w.stops(), "the target reached in the first minute of the next day: sold, no stop left", (w.pos(), w.stops()))
    await w.kill()

    w = World([leg("CE", "buy", 20, tp=5)])                      # owner's rule: the target any time inside the minute — also the entry's own
    CLOCK[0] = datetime(2026, 12, 24, 8, 55, tzinfo=IST)
    await w.start()
    await w.enter(100)
    await w.at(THU, "10:00:20", 105.5)
    await asyncio.sleep(0.3)
    ok(not w.pos() and not w.stops(), "the target reached 20 seconds after the entry (before the next candle): sold", (w.pos(), w.stops()))
    await w.kill()

    w = await held_world(shadow=True)
    await over_the_weekend(w)
    await w.at(MON, "9:15:02", 100)
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, 80.0)] and not w.x.book, "shadow mode: its private book is rebuilt, nothing reaches the broker", (w.pos(), w.stops()))
    await w.kill()

    w = await held_world(mcx=True)
    await w.at(THU, "18:00:00", 104)
    await w.restart()
    await w.at(THU, "18:01:00", 104)
    ok(w.pos() == {"O0": 75} and w.stops() == [("O0", "S", 75, 80.0)], "a commodity in the evening session (NSE closed): a restart keeps its one stop", (w.pos(), w.stops()))
    CLOCK[0] = datetime(2026, 12, 24, 23, 54, 58, tzinfo=IST)
    await w.step()
    w.x.close_day()
    await w.at(THU, "23:56:00", loop=False)
    for day in (FRI, MON):
        await w.at(day, "8:55:05", loop=False)
        w.x.new_day()
        await w.restart()
    await w.at(MON, "9:00:02", 103)
    ok(w.stops() == [("O0", "S", 75, 80.0)], "…and has it again at 09:00 on Monday", w.stops())
    await w.kill()


async def i_records():
    print("— I. what the record says and what the quant thinks —")
    w = await held_world()                                       # the stop filled in the session's last seconds, after the last step
    await w.at(THU, "15:29:58", 100)
    await w.step()
    await w.at(THU, "15:29:59", 80)
    await asyncio.sleep(0.15)
    ok(not w.pos() and w.db["state"]["carry"], "the stop fills after the last step: flat, the quant still counts it held")
    w.x.close_day()
    await w.at(MON, "8:55:05", loop=False)
    w.x.new_day()
    await w.restart()
    ok(w.d.carry_in is None and w.db["state"]["carry"] is None, "the next day it is over: the quant looks for its next entry", w.d.carry_in)
    await w.kill()

    w = await held_world()                                       # a trade held since before this version: no record
    await w.night()
    w.db["held"] = {}
    await w.at(MON, "8:55:05", loop=False)
    w.x.new_day()
    await w.restart()
    await w.restart()
    await w.at(MON, "9:15:02", 100)
    await w.at(MON, "9:16:01", 100)
    await w.step()
    ok(any("no record" in a for a in w.alerts) and not w.x.book and w.d.carry_in, "no record at all: said plainly, nothing sent, not forgotten", w.alerts[-2:])
    await w.kill()

    w = await held_world()                                       # the broker still shows Thursday's orders on Monday morning
    await w.night()
    await w.at(MON, "8:55:05", loop=False)
    await w.restart()
    ok(set(w.ex.real) == {(0, 0)} and w.desk.legs["7:0:0"].qty == 75, "yesterday's orders still in the book: not counted a second time", w.ex.real)
    await w.at(MON, "9:15:02", 100)
    ok(w.stops() == [("O0", "S", 75, 80.0)], "one stop", w.stops())
    await w.kill()

    w = await held_world()                                       # an exit that did not work yesterday: no trade owns the leg any more
    await w.night()
    w.db["state"]["carry"] = None
    await w.at(MON, "8:55:05", loop=False)
    w.x.new_day()
    await w.restart()
    await w.at(MON, "9:15:02", 100)
    await w.loop(3)
    ok(sum("no open trade owns it" in a for a in w.alerts) == 1 and not w.x.book, "left over from an earlier day: said once, not touched", w.alerts[-2:])
    await w.kill()

    w = await held_world()
    w.desk.forget(7)
    w.desk.use(7)
    ok("7" not in w.desk.dead, "stopped, then started again: its orders may go again", w.desk.dead)
    await w.kill()


async def j_night_session():
    print("— J. the broker's sign-in ends overnight while the service runs —")
    w = await held_world()
    await w.night()
    w.x.signed = False
    await w.at(FRI, "0:00:46", loop=False)
    await w.start(desk=False)
    await asyncio.sleep(0.2)
    await w.at(FRI, "6:30:00", loop=False)
    await asyncio.sleep(0.2)
    ok(w.desk.halted is None, "the account is not stopped by it (the next day would have needed Resume)", w.desk.halted)
    await w.at(MON, "0:00:46", loop=False)
    w.x.signed = True
    w.x.new_day()
    await w.start(desk=False)
    await w.at(MON, "9:15:02", 100)
    await w.loop(2)
    ok(w.stops() == [("O0", "S", 75, 80.0)], "signed in on Monday: its stop is back at the open", w.stops())
    await w.kill()


def part_d():
    """the database: the trade held overnight survives a failed start, a minute without prices, a stored day still missing"""
    print("— K. the database —")
    import json
    try:
        from app.db import pool
        pool.open(wait=True, timeout=5)
        c = pool.getconn()
    except Exception as e:                                        # noqa: BLE001
        print("SKIP — no database:", type(e).__name__)
        return
    try:
        c.execute("ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS held jsonb NOT NULL DEFAULT '{}'::jsonb")
        uid = c.execute("SELECT id FROM lens_users ORDER BY id LIMIT 1").fetchone()["id"]
        carry = {"no": 3, "ci": 0, "legs": [{"open": True, "ref": ["opt", EXP, 25000.0, "CE"]}]}
        held = {"day": THU.isoformat(), "start": [], "left": [], "legs": [{"tno": 3, "k": 0, "tsym": "O0", "side": "B", "qty": 75, "avg": 100, "sl": 90, "tp": None}]}

        def fresh():
            return c.execute("INSERT INTO live_deployments (user_id, name, strategy, state, held, mode) VALUES (%s, 'unit', '{\"index\": \"NIFTY\"}', %s, %s, 'live') RETURNING id",
                             (uid, json.dumps({"day": THU.isoformat(), "carry": carry, "carry_in": None, "carry_day": THU.isoformat(), "checklist": [1]}), json.dumps(held))).fetchone()["id"]

        def row(k):
            return c.execute("SELECT * FROM live_deployments WHERE id = %s", (k,)).fetchone()
        for what, day1 in (("no prices in the first minute", {"error": "No live prices", "rows": []}), ("a stored day missing", {"error": "24 Dec is not stored yet", "rows": []})):
            k = fresh()
            paper.roll_day(c, row(k), FRI)
            c.execute("UPDATE live_deployments SET state = (state - 'error') || %s::jsonb WHERE id = %s", (json.dumps({"error": "x", "day": FRI.isoformat()}), k))
            paper.save(c, k, FRI, day1)
            for day in (SAT, MON):
                paper.roll_day(c, row(k), day)
                paper.save(c, k, day, day1)
                r = row(k)
                paper.roll_day(c, r, day)                          # (a second build of the same day changes nothing)
            ok(r["state"]["carry_in"]["legs"] == carry["legs"] and r["state"]["carry"] and r["held"]["start"][0]["tno"] == 0 and r["held"]["start"][0]["sl"] == 90,
               f"{what}, four days in a row: the trade and what is held are still there", (r["state"], r["held"]))
        k = fresh()
        r = row(k)
        paper.roll_day(c, r, MON)
        paper.save(c, k, MON, {"checklist": [], "new": [], "carry": None, "carry_in": r["state"]["carry_in"], "carry_day": MON.isoformat()})
        r = row(k)
        paper.roll_day(c, r, MON)
        ok(r["state"]["carry"] is None and r["state"]["carry_in"], "closed on Monday: a restart on Monday still replays it from the morning …")
        paper.roll_day(c, r, date(2026, 12, 29))
        ok(row(k)["state"]["carry_in"] is None, "… and on Tuesday it is gone")
        from app.live import universe
        k = fresh()
        ok(("NIFTY", ["opt", EXP, 25000.0, "CE"]) in universe.held_contracts(c), "a held contract is added to the live price list (it may be far from today's strikes)")
    finally:
        c.rollback()
        pool.putconn(c)


async def main():
    from app import fyers as fy
    fy.INDICES.setdefault("CRUDEOIL", {"grp": "commodity", "spot": "P", "step": 50, "tick_opt": 0.05, "tick_fut": 1.0})   # (the live list needs the database)
    for f in (a_in_hours, lambda: b_nights(True), lambda: b_nights(False), c_gap, d_not_signed_in, e_by_hand, f_unreadable, g_stop_at_night, h_settings, i_records, j_night_session):
        try:
            await asyncio.wait_for(f(), 60)
        except Exception as e:                                    # noqa: BLE001 — a case that breaks is a failed case, the rest still run
            import traceback
            traceback.print_exc()
            ok(False, f"a case broke: {type(e).__name__}: {e}")
    try:
        part_d()
    except Exception as e:                                        # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok(False, f"the database part broke: {type(e).__name__}: {e}")


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: " + " · ".join(FAIL))
    sys.exit(1 if FAIL else 0)
