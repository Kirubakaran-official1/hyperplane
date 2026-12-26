"""Two real stored days through the whole live path, a trade held over the night, Lens restarted at the worst moments (owner 2026-12-26).

  docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v ./backend/app:/app/app lens-api python -m tests.live.positional_replay
  (needs the stored NIFTY days and the database, both only read; NAMES=a|b, PAIR=day1:day2)

Each day is played as ticks into the hub and into the simulated exchange; the REAL engine decides every minute, execute.Exec sends the orders. The
same two days are played twice: never restarted, and restarted — in the session with the trade open, after the close, before the next open, inside
the next day's first minute, and later that day. Both must end with the same trades at the broker (contract, side, quantity, the minute of each
exit), nothing entered twice, nothing sold twice, one stop at most, and what the broker holds at the end = what the quant thinks it holds."""
import asyncio
import copy
import json
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import numpy as np

from app import fyers as fy
from app.blocks import trading_days
from app.db import pool
from app.engine.runner import lot_sizes
from app.live import engine, hours, paper
from app.live.brokers.base import Contract
from app.live.brokers.sim import Sim
from app.live.execute import Exec
from app.live.hub import Hub
from app.live.orders import Desk

IST = timezone(timedelta(hours=5, minutes=30))
CLOCK = [None]
hours.now_ist = lambda: CLOCK[0]
FAIL = []
S = dict(paper.clean_settings({}), entry_cancel_s=2, exit_every_s=0.05, sll_buffer_pct=1.0)


def ok(cond, what, info=""):
    print(("PASS " if cond else "FAIL ") + what + (f"   [{info}]" if not cond and info != "" else ""), flush=True)
    if not cond:
        FAIL.append(what)


def quant(legs, exit_after=100000, adj=None, entry="11:00"):
    pct = lambda n: {"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": n}}
    return {"name": "HOLD", "index": "NIFTY", "from": "2026-01-01", "to": "2026-01-01", "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
            "cases": [{"name": "Case 1", "entry": {"terms": [{"left": {"clock": "now"}, "op": "at_or_above", "right": {"time": entry}}], "joins": []},
                       "exit": {"terms": [pct(exit_after)], "joins": []}, "legs": legs, **({"adjustments": adj} if adj else {})}],
            "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 1, "positional": {"days_before": 0}}}


def leg(cp="CE", action="buy", sl=30, trail=None, tp=None):
    return {"segment": "option", "expiry": "current_month", "cp": cp, "strike": {"by": "atm"}, "lots": 1, "action": action, "sl": {"unit": "pct", "value": sl},
            "tp": {"unit": "pct", "value": tp} if tp else None, **({"trail": trail} if trail else {})}


NAMES = {"a bought CE with a trail": quant([leg(sl=30, trail={"x": 5, "y": 3})]),
         "a bought PE, a close stop": quant([leg("PE", sl=14)], entry="14:30"),
         "a sold straddle": quant([leg("CE", "sell", 40), leg("PE", "sell", 40)]),
         "a sold straddle, one leg out on the first day": quant([leg("CE", "sell", 40), leg("PE", "sell", 3)]),
         "a CE sold the next morning": quant([leg(sl=60)], exit_after=1100, entry="14:45")}


def walk(pts, tick=0.05):
    out = []
    for a, b in zip(pts[:-1], pts[1:]):
        out.append(a)
        lo, hi = min(a, b), max(a, b)
        ks = range(math.ceil(lo / tick - 1e-9), math.floor(hi / tick + 1e-9) + 1)
        out += [round(k * tick, 2) for k in (ks if a < b else reversed(ks)) if lo < round(k * tick, 2) < hi]
    return out + [pts[-1]]


class Play:
    def __init__(self, strat, c, lots, restarts):
        self.strat, self.c, self.lots, self.restarts = strat, c, lots, restarts
        self.x, self.db, self.alerts, self.log, self.most, self.bad = Sim(), {"state": {}, "held": {}}, [], [], 0, []
        self.done = []                                            # the filled orders of the finished days
        self.desk = None

    def con(self, tsym):
        return Contract(exch="NFO", tsym=tsym, lot=1, tick=0.05, inst=self.by[tsym])

    def pool(self):
        w = self

        class C:
            def execute(self, q, a=None):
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

    async def start(self):
        """the service (re)starts: everything Lens knows comes from the database row, today's stored events and the broker"""
        if self.desk is not None:
            await self.desk.stop()
        D = self.D
        patch, h = paper.rolled(self.db["state"], self.db["held"], D)
        self.db["state"] = json.loads(json.dumps({**self.db["state"], **(patch or {})}, default=str))
        self.db["held"] = h if h is not None else self.db["held"]
        row = {"id": 7, "name": "HOLD", "strategy": self.strat, "lot_mult": 1, "updated_at": None, "settings": S, "state": self.db["state"], "held": self.db["held"], "user_id": 1}
        d = paper.Deployment(row, self.hub, self.c, today=D)
        d.monthly, d.fut_exp, d.lots = {e: bool(self.meta["opt"][e]["monthly"]) for e in self.meta["opt"]}, (self.meta.get("fut") or [None])[0], self.lots
        d.seen = {paper.ekey(x["e"]): paper.eprice(x["e"]) for k, x in self.log if k in ("paper_in", "paper_out")}
        d.load_ticks([{"detail": x} for k, x in self.log if k == "tick"])
        self.desk = Desk(self.x, lambda c: self.x.ltp.get(c.tsym), on_event=lambda k, x: self.alerts.append(x.get("text")) if k == "alert" else None, poll=0.03)
        self.desk.hours = lambda exch, grace=0: hours.in_session("NSE", CLOCK[0]) or hours.in_session("NSE", CLOCK[0] - timedelta(minutes=grace))
        self.d = d
        ex = Exec(d, self.desk, self.pool(), {"id": 1, "broker": "shoonya"})
        ex.contract = lambda ref, script=None: (self.con(f"{ref[1]}|{float(ref[2]):g}|{ref[3]}"), None)
        ex.contract_of, ex.alert = self.con, self.alerts.append
        ex.log = lambda *a, **k: None
        ex.event = lambda kind, det: self.log.append((kind, json.loads(json.dumps(det, default=str))))
        self.desk.on_protect = lambda key, which, q, a: self.d.exec.protect_filled(key, which, q, a)
        self.desk.start()
        self.ex = d.exec = ex
        await ex.recover()

    async def events(self, rows):
        self.log += [(k, json.loads(json.dumps(x, default=str))) for k, x in rows]
        await self.ex.on_ticks(rows)

    async def second(self):
        """the 2-second loop (paper.commands) and the desk's own work"""
        if hours.in_session("NSE") and self.d.ever_priced():
            self.d.arm_carry()
            await self.ex.ensure()
        evs = self.hub.wq.pop(7, None)
        if evs:
            await self.events(self.d.absorb(evs))

    def look(self):
        """the account's safety, at any moment: never more stops than held"""
        for t in {o.tsym for o in self.x.book.values()}:
            rest = sum((1 if o.side == "B" else -1) * (o.qty - o.filled) for o in self.x.book.values() if o.tsym == t and o.status == "open" and o.kind == "SL-LMT")
            p = self.x.pos.get(t, 0)
            if rest and abs(rest) > abs(p) and p * rest <= 0:
                self.bad.append((str(CLOCK[0])[:19], t, p, rest))

    async def day(self, D, first):
        self.D, self.log = D, []
        strat = {**self.strat, "from": D.isoformat(), "to": D.isoformat()}
        s = engine.normalize(strat)
        mk = engine.day_market(s, D)
        di = len(mk.days) - 1
        self.meta = meta = mk.meta[di]
        inst = [{"i": 0, "key": "IDX", "label": "NIFTY", "under": "NIFTY", "kind": "INDEX", "fyers": "S"},
                {"i": 1, "key": "FUT", "label": "fut", "under": "NIFTY", "kind": "FUT", "expiry": (meta.get("fut") or [None])[0], "fyers": "F"}]
        src, self.by = {0: ("spot", None, 0), 1: ("fut", None, 0)}, {}
        for e in meta["opt"]:
            strikes, ch = mk.chain(di, e)
            for j, k in enumerate(strikes):
                for cp in (0, 1):
                    i, sym = len(inst), f"{e}|{float(k):g}|{'PE' if cp else 'CE'}"
                    inst.append({"i": i, "key": sym, "label": "", "under": "NIFTY", "kind": "OPT", "expiry": e, "strike": float(k), "cp": "PE" if cp else "CE", "fyers": sym})
                    src[i], self.by[sym] = ("opt", (ch, j, cp), cp), i
        syms = {i: k for k, i in self.by.items()}
        open_ = datetime.combine(D, datetime.min.time(), IST) + timedelta(hours=9, minutes=15)
        CLOCK[0] = open_ - timedelta(minutes=20)
        self.hub = Hub(inst, day=D)
        await self.start()
        restarts = self.restarts[0 if first else 1]
        self.steps = []
        for u in range(375):
            m0 = int((open_ + timedelta(minutes=u)).timestamp())
            CLOCK[0] = open_ + timedelta(minutes=u, seconds=1)
            self.hub.minute(m0 + 0.3)
            seen = {a["row"][1] for a in self.d.armed.values()} | {self.by[t] for t, q in self.x.pos.items() if q}
            ticks = []
            for i, (kind, extra, pe) in src.items():
                if kind == "spot":
                    o, hi, lo, cl, v = mk.spot[di, u, :5]
                    oi = np.nan
                elif kind == "fut":
                    o, hi, lo, cl, v, oi = mk.fut[0, di, u]
                else:
                    ch, j, cp = extra
                    o, hi, lo, cl, v, oi = ch[j, cp, u]
                if np.isnan(cl):
                    continue
                way = [float(o), float(lo), float(hi), float(cl)] if pe else [float(o), float(hi), float(lo), float(cl)]
                pts = walk(way) if i in seen else way
                ticks += [(1 + int(57 * q / max(1, len(pts) - 1)), i, p, float(oi)) for q, p in enumerate(pts)]
            ticks.sort(key=lambda x: x[0])
            half = [x for x in ticks if x[0] <= 30], [x for x in ticks if x[0] > 30]
            for part, xs in enumerate(half):
                for sec, i, p, oi in xs:
                    self.hub.put(0, i, m0 + sec, m0 + sec, p, float("nan"), oi)
                    if i in seen:                                 # a held contract: tick by tick, the hub and the exchange together
                        self.hub.flush()
                        self.x.feed(syms.get(i, "x"), p)
                        if self.hub.wq.get(7):
                            await self.second()
                            await asyncio.sleep(0.05)
                    elif i in syms:
                        self.x.ltp[syms[i]] = p
                self.hub.flush()
                CLOCK[0] = open_ + timedelta(minutes=u, seconds=2 if part == 0 else 31)
                await self.second()
                await asyncio.sleep(0.004 if not self.x.pos else 0.04)
                self.look()
                if part == 0 and (u, "mid") in restarts:
                    await self.start()                            # inside the running minute
                    await self.second()
            self.hub.minute(m0 + 60.3)
            CLOCK[0] = open_ + timedelta(minutes=u + 1)
            if (u, "end") in restarts:
                await self.start()
            st = self.d.step(u)
            for b in paper.MINUTE.values():
                b.update(mk={}, ind={}, run={})
            self.db["state"] = json.loads(json.dumps({**{k: v for k, v in st.items() if k in ("carry", "carry_in", "carry_day")}, "day": D.isoformat()}, default=str))
            await self.events(st.get("rows") or [])
            self.log += [("paper_" + e[0], {"e": list(e)}) for e in st.get("new") or []]
            await self.ex.on_step(st)
            if st.get("error"):
                self.bad.append(("step", u, st["error"]))
            await asyncio.sleep(0.005 if not self.x.pos else 0.03)
            self.look()
        CLOCK[0] = open_ + timedelta(minutes=376)
        await asyncio.sleep(0.2)
        if "close" in restarts:
            CLOCK[0] = open_ + timedelta(hours=9)
            await self.start()
        for o in self.x.book.values():                           # the DAY orders end; the next day's order book is empty
            if o.status == "open":
                o.status = "cancelled"
        await asyncio.sleep(0.1)
        self.done += [(D.isoformat(), o.tsym, o.side, o.filled, o.tag.split(":")[3][:2], o.avg) for o in self.x.book.values() if o.filled]
        for k, x in self.log:
            if k in ("paper_in", "paper_out"):
                e = x["e"]
                self.done.append((D.isoformat(), "quant", e[0], 0 if e[1] == 0 or not first else 1, e[2], e[3]))
        self.x.book.clear()

    async def run(self, d1, d2):
        await self.day(d1, True)
        self.held_night = {k: v for k, v in self.x.pos.items() if v}
        await self.day(d2, False)
        await self.desk.stop()
        return self


async def main():
    pool.open(wait=True)
    with pool.connection() as c:
        fy.load_scripts(c)
        lots = lot_sizes(c)
        c.commit()
        c.execute("SET default_transaction_read_only = on")
        c.commit()
        ds = [date.fromisoformat(str(x)[:10]) for x in trading_days("NIFTY")]
        d1, d2 = [date.fromisoformat(x) for x in os.environ["PAIR"].split(":")] if os.environ.get("PAIR") else ds[-3:-1]
        want = os.environ.get("NAMES", "").split("|") if os.environ.get("NAMES") else list(NAMES)
        for name in want:
            strat = NAMES[name]
            a = await Play(copy.deepcopy(strat), c, lots, ((), ())).run(d1, d2)
            b = await Play(copy.deepcopy(strat), c, lots, ({(200, "mid"), (345, "end"), "close"}, {(0, "mid"), (3, "end"), (60, "mid"), (200, "end")})).run(d1, d2)
            print(f"— {name}, {d1} → {d2}: held over the night {a.held_night or 'nothing'}")
            for w, how in ((a, "never restarted"), (b, "restarted 7 times")):
                now = {k: v for k, v in w.x.pos.items() if v}
                carry = w.db["state"].get("carry")
                think = {}
                for L in (carry or {}).get("legs") or []:
                    if L["open"]:
                        t = f"{L['ref'][1]}|{float(L['ref'][2]):g}|{L['ref'][3]}"
                        think[t] = think.get(t, 0) + L["qty"] * L["dir"]
                ok(now == think and not w.bad, f"{how}: at the end the broker holds what the quant thinks ({now or 'nothing'}), never a stop for more than is held", (now, think, w.bad[:3]))
            real = lambda w: sorted((x[:5] for x in w.done if x[1] != "quant"), key=str)
            think = lambda w: sorted((x for x in w.done if x[1] == "quant"), key=str)
            ok(think(a) == think(b), f"the same decisions, minute by minute ({len(think(a))})", (think(a), think(b)))
            net = lambda w: sorted({(x[1], x[2], sum(y[3] for y in w.done if y[1:3] == x[1:3])) for x in w.done if x[1] != "quant"})
            ok(net(a) == net(b), f"the same contracts and quantities bought and sold at the broker: {net(a)}", (net(a), net(b)))
            ok(bool(a.held_night) and a.held_night == b.held_night, "held over the night in both", (a.held_night, b.held_night))
            print("     fills:", [(x[0][5:], x[2], x[3], x[4], round(x[5], 2)) for x in b.done if x[1] != "quant"])
            odd = [x for x in b.alerts if x and "found at the broker" not in x]
            print("     alerts:", odd[:6])


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: " + " · ".join(FAIL))
    sys.exit(1 if FAIL else 0)
