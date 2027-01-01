"""Lens Live — the complete REAL test of a broker account (owner 2026-12-31: "I need the complete test button broker wise for the real test … use minimal
capital … also mention how much capital I need"). It is pressed by the owner on Brokers → an account → Live test; nothing here ever runs by itself.

Beside brokercheck.LiveTest (the desk alone: one contract, buy only) this goes through the SAME order code a live quant uses — execute.Exec + orders.Desk — with
1 lot each and the cheapest contracts that trade right now:
  buys   — CE; PE whose stop loss really fills, then its re-entry; CE + PE entered together, Lens "restarted" while both are held, both out together;
           a position closed outside Lens (the exit must send nothing)
  cover  — a sold option with its bought cover: bought first, then sold; the sold leg out and in again; at the end the sold one out first
  condor — two sold and two bought legs at the same moment (CE and PE side)
  hold   — 1 lot bought and kept over the night (BTST); finish — the next day: found again, its stop placed again, sold
Every part says before it starts how much money it needs (needs): the broker's own margin calculator (Noren SpanCalc), else an estimate."""
import asyncio
import time
from datetime import date, datetime
from types import SimpleNamespace as NS

from .. import fyers as fy
from .brokercheck import S as S0
from .brokercheck import LiveTest, Stopped, money
from .brokers.base import BrokerError, Contract, round_tick
from .execute import Exec
from .orders import EXIT_ROOM

S = {**S0, "margin_seq": True, "squareoff_on_fail": True, "sl_at_broker": True, "sltp_basis": "traded", "product": "NRML"}
PARTS = ("buys", "cover", "condor", "hold", "finish")
ROOM = 1.12                 # the money asked for = what the part needs + 12 % (prices move while it runs)
# expo = the exposure margin of a sold option as a share of its contract's value (the estimate when the broker's calculator does not answer);
# typical = the money per part while no live price is there (the market closed), 31 Dec 2026's prices
MARKETS = {"NIFTY": {"mkt": "NSE", "kind": "OPT", "min": 3.0, "sold": 15.0, "step": 100.0, "inst": "OPTIDX", "name": "NIFTY", "expo": 0.022,
                     "typical": {"buys": 1500, "cover": 50000, "condor": 100000, "hold": 750}},
           "CRUDEOILM": {"mkt": "MCX", "kind": "MOPT", "min": 5.0, "sold": 25.0, "step": 50.0, "inst": "OPTFUT", "name": "Crude Oil Mini", "expo": 0.05,
                         "typical": {"buys": 1500, "cover": 5000, "condor": 10000, "hold": 750}}}
STOP_HIT_S = 90             # the stop is moved up to the price for at most this long until it fills


def rows_of(insts, snap, und, col, today):
    """today's instrument map + the live prices → the options of the nearest expiry after today (an option that expires today cannot be held over the night,
    and a sold one needs extra margin on that day)"""
    insts = [r for r in insts if r["ok"] and r.get(col) and r["expiry"] > today]
    if not insts:
        return []
    exp, mcx = min(r["expiry"] for r in insts), MARKETS[und]["mkt"] == "MCX"
    by = {(float(r["strike"]), r["cp"]): r for r in insts if r["expiry"] == exp}
    out = []
    for r in snap:
        parts, m = r["label"].split(" "), r.get("merged") or {}
        if len(parts) != 5 or parts[0] != und or " ".join(parts[1:3]) != exp.strftime("%d %b") or m.get("ltp") is None:
            continue
        x = by.get((float(parts[3]), parts[4]))
        if x:
            out.append({"cp": x["cp"], "strike": float(x["strike"]), "ltp": float(m["ltp"]), "age": 99 if m.get("age") is None else m["age"], "vol": (r.get("bar") or {}).get("vol"),
                        "lot": int(x["noren_lot"] or x["lot"]) if mcx else int(x["lot"]), "tick": float(x["tick"] or 0.05), "expiry": exp, "exch": x["exch"], "tsym": x[col],
                        "label": r["label"], "freeze": x.get("freeze_qty")})
    return out


def choose(rows, und):
    """[{cp, strike, ltp, age, vol, lot, expiry …}] of one expiry → {"ce", "pe", "ce_sold", "ce_cover", "pe_sold", "pe_cover"}: the cheapest one that trades, and a sold
    leg out of the money with the next one further out as its cover (the nearer the cover, the smaller the margin)"""
    m, out = MARKETS[und], {}
    for cp in ("CE", "PE"):
        side = sorted((r for r in rows if r["cp"] == cp), key=lambda r: r["strike"], reverse=cp == "PE")      # from the money outwards = falling prices
        live = [r for r in side if r["ltp"] >= m["min"] and r["age"] <= 5]
        if live:
            busy = [r for r in live if r.get("vol")] or live
            out[cp.lower()] = min(busy, key=lambda r: r["ltp"])
        whole = [r for r in side if abs(r["strike"] / m["step"] - round(r["strike"] / m["step"])) < 1e-9 and r["age"] <= 10]
        pairs = [(a, b) for a, b in zip(whole, whole[1:]) if a["ltp"] > b["ltp"] >= m["min"] / 2 and a["age"] <= 5]
        if pairs:
            a, b = min(pairs, key=lambda p: (round(abs(p[0]["strike"] - p[1]["strike"]), 2), abs(p[0]["ltp"] - m["sold"])))
            out[f"{cp.lower()}_sold"], out[f"{cp.lower()}_cover"] = a, b
    return out


def _pos(r, qty, und):
    return {"prd": "M", "exch": r["exch"], "instname": MARKETS[und]["inst"], "symname": und, "exd": r["expiry"].strftime("%d-%b-%Y").upper(), "optt": r["cp"],
            "strprc": f"{r['strike']:g}", "buyqty": "0", "sellqty": "0", "netqty": str(qty)}


def margin(n, und, pairs):
    """what the broker blocks for these (sold, cover) pairs, 1 lot each → (₹, "broker" | "estimate")"""
    try:
        v = n.span([_pos(r, d * r["lot"], und) for a, b in pairs for r, d in ((a, -1), (b, 1))])
        if v and v > 0:
            return v, "broker"
    except (BrokerError, AttributeError, KeyError, TypeError, ValueError):
        pass
    # the most the pair can lose + the exposure margin of the sold leg
    return sum((abs(a["strike"] - b["strike"]) + MARKETS[und]["expo"] * a["strike"]) * a["lot"] for a, b in pairs), "estimate"


def needs(n, und, pick):
    """{part: {"need": ₹ or None, "how", "legs": [names], "why"}} — the money each part needs at one moment"""
    out, prem = {}, lambda *k: sum(pick[x]["ltp"] * pick[x]["lot"] for x in k)      # noqa: E731
    name = lambda *k: [pick[x]["label"] for x in k]      # noqa: E731
    none = {"need": None, "how": None, "legs": [], "why": "No contract with a fresh price right now"}
    out["buys"] = {"need": round(prem("ce", "pe") * ROOM), "how": "price", "legs": name("ce", "pe")} if "ce" in pick and "pe" in pick else none
    out["hold"] = {"need": round(prem("ce") * ROOM), "how": "price", "legs": name("ce")} if "ce" in pick else none
    for part, sides in (("cover", ("ce",)), ("condor", ("ce", "pe"))):
        if all(f"{s}_sold" in pick for s in sides):
            v, how = margin(n, und, [(pick[f"{s}_sold"], pick[f"{s}_cover"]) for s in sides])
            out[part] = {"need": round((v + prem(*(f"{s}_cover" for s in sides))) * ROOM), "how": how, "legs": name(*(f"{s}_{x}" for s in sides for x in ("cover", "sold")))}
        else:
            out[part] = none
    return out


class _Dep:
    """what Exec needs of a deployment, without one: the test's trades are written into it by hand"""

    def __init__(self, id_, und, held=None):
        m = MARKETS[und]["mkt"]
        self.id, self.idx, self.mkt, self.open_min = id_, und, m, 540 if m == "MCX" else 555
        self.today = datetime.now(fy.IST).date()
        self.row = {"name": "Live test", "settings": dict(S), "user_id": None, **({"held": held} if held else {})}
        self.s, self.ticks, self.void_q, self.alerts, self.hub = {"options": {"positional": {}} if held else {}}, {}, [], [], None
        self.day_stop = self.day_stop_why = None
        self.carry_in = held
        self.last_run = NS(_trs={}, mk=NS(days=[0]), N=895 if m == "MCX" else 375)
        self.last_t = 0

    def now(self):
        n = datetime.now(fy.IST)
        self.last_t = n.hour * 60 + n.minute - self.open_min
        return self.last_t

    def leg_inst(self, ref, script=None):
        return None

    def leg_price(self, tno, k):
        return None

    def ever_priced(self):
        return True


class _Exec(Exec):
    """Exec as it is, but nothing written to a deployment (there is none) and its alerts shown as lines of the test"""

    def __init__(self, dep, desk, account, cons, tell):
        super().__init__(dep, desk, None, account)
        self.map, self.tell = cons, tell

    def later(self, fn, alt=None):
        pass

    def keep(self):
        pass

    def log(self, kind, detail, tag=None, oid=None):
        pass

    def event(self, kind, detail):
        pass

    def alert(self, text):
        self.tell(text)

    def _drop_carry(self, start):
        """2027-01-01: the held leg is the test's own trade 1 (no quant's trade 0) — "nothing left at the broker" was said though it is there"""

    def contract(self, ref, script=None):
        return self.map[(float(ref[2]), ref[3])], None

    def contract_of(self, tsym):
        return next(c for c in self.map.values() if c.tsym == tsym)


class FullTest(LiveTest):
    def __init__(self, n, account, und, pick, held=None, **kw):
        """pick = choose(…) · held = an earlier "hold" part's record (finish)"""
        super().__init__(n, **kw)
        self.contract = lambda hi=None: (self.con(self.pick["ce"]), self.pick["ce"]["label"])      # (the orders that cannot fill use the same cheap CE)
        if held:                                                 # (kept as JSON: its expiry is text there)
            held = {**held, "row": {**held["row"], "expiry": date.fromisoformat(held["row"]["expiry"])}}
        self.account, self.und, self.pick, self.hold, self.held_rec, self.desk = account, und, pick, None, held, None
        rows = list(pick.values()) + ([held["row"]] if held else [])
        self.cons = {(float(r["strike"]), r["cp"]): Contract(exch=r["exch"], tsym=r["tsym"], lot=r["lot"], tick=r["tick"], freeze=r.get("freeze"), label=r["label"]) for r in rows}

    # ── small things ──
    def con(self, r):
        return self.cons[(float(r["strike"]), r["cp"])]

    def _open_desk(self, id_, held=None):
        from .orders import Desk
        desk = Desk(self.n, self.ltp, on_event=lambda k, d: None, poll=0.5)
        desk.stamps = self.stamps = self.recent()                # one budget of 8 a second for the whole test: the desks and the test's own orders
        ex = _Exec(_Dep(id_, self.und, held), desk, self.account, self.cons, lambda text: self.step("·", None, f"Lens: {text}"))
        desk.on_protect, desk.on_adopted = ex.protect_filled, ex.adopted
        desk.start()
        self.desk, self.ex = desk, ex
        return ex

    def recent(self):
        """the order actions of the last second, whoever sent them"""
        now = time.monotonic()
        return sorted({x for x in [*self.stamps, *(self.desk.stamps if self.desk else [])] if now - x < 1.0})

    def act(self, fn, *a):
        self.stamps = self.recent()
        out = super().act(fn, *a)
        if self.desk:
            self.desk.stamps = self.recent()
        return out

    async def _net(self, tsym):
        return int((await asyncio.to_thread(self.n.positions)).get(tsym, 0))

    async def _until(self, fn, secs=15.0):
        """wait until await fn() is true → was it?"""
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            if await fn():
                return True
            await asyncio.sleep(0.5)
        return False

    async def room(self, k):
        """wait until k more new orders (each leg: in, stop, out) stay clear of Lens's own limit of new orders a minute"""
        most, told = self.desk.max_min * (1 - EXIT_ROOM) - 1, False
        while sum(time.monotonic() - x < 60 for x in self.desk.new_times) + k > most:
            if not told:
                self.step("·", None, "A short pause: Lens sends only a limited number of new orders a minute")
                told = True
            self.check_stop()
            await asyncio.sleep(0.5)

    async def enter(self, tno, legs, sl=30.0):
        """legs = [(row, "buy" | "sell")] of one trade, entered in one step, as the engine decides them"""
        await self.room(3 * len(legs))
        d, ex = self.ex.d, self.ex
        t = d.now()
        tr = d.last_run._trs.setdefault(tno, {"ci": 0, "legs": []})
        new = []
        for r, side in legs:
            k, di, c = len(tr["legs"]), 1 if side == "buy" else -1, self.con(r)
            self.used.setdefault(c.tsym, c)
            px = self.ltp(c) or r["ltp"]
            ref = ["opt", r["expiry"].isoformat(), float(r["strike"]), r["cp"]]
            tr["legs"].append({"ref": ref, "eg": t + 1, "xg": None, "dir": di, "spec": {"sl": {"unit": "pct", "value": sl}, "tp": None}, "tick": c.tick, "qty": c.lot, "sl": None,
                               "tp": None, "trails": 0, "no": k + 1, "desc": r["label"]})
            new.append(("in", tno, k, t + 1, repr(ref), side, c.lot, px))
        await ex.on_step({"new": new, "minute": t})
        return [ex.real.get((tno, e[2])) for e in new]

    async def out(self, tno, ks=None, why="live test"):
        """legs of a trade out in one step (all of them by default; the bought ones named first, on purpose)"""
        d, t = self.ex.d, self.ex.d.now()
        tr = d.last_run._trs[tno]
        ks = [k for k, L in enumerate(tr["legs"]) if L["xg"] is None] if ks is None else ks
        ks = sorted(ks, key=lambda k: -tr["legs"][k]["dir"])
        for k in ks:
            tr["legs"][k].update(xg=t + 1, reason=why)
        await self.ex.on_step({"new": [("out", tno, k, t, 0.0, why) for k in ks], "minute": t})
        await self._until(self._all_out(tno, ks), 40)
        for k in ks:
            r = self.ex.real.get((tno, k)) or {}
            L = self.desk.legs.get(r.get("key"))
            if L is not None and L.closed and r.get("avg") and r.get("exit"):
                self.pnl.append((float(r["exit"]) - float(r["avg"])) * L.closed * tr["legs"][k]["dir"])

    def _all_out(self, tno, ks):
        async def f():
            await self.ex.tend()                                 # (a bought leg waits for its sold one)
            return all((self.ex.real.get((tno, k)) or {}).get("state") in (None, "closed") for k in ks)
        return f

    async def flat(self, case, rows, what):
        """nothing held and nothing resting in these contracts"""
        names = {self.con(r).tsym for r in rows}

        async def f():
            pos = await asyncio.to_thread(self.n.positions)
            return not any(pos.get(x) for x in names)
        ok = await self._until(f, 20)
        book = await asyncio.to_thread(self.n.orders)
        rest = [o for o in book if o.status == "open" and o.tsym in names and (o.tag or "").startswith(self.ex.d.id)]
        self.step(case, ok and not rest, what if ok and not rest else "Still at the broker: " + ("a position" if not ok else "") + (f" {len(rest)} open order(s)" if rest else ""))
        return ok and not rest

    def first_oid(self, tno, k, role):
        ids = [int(o.oid) for o in self.desk.book.values() if (o.tag or "").startswith(f"{self.ex.key(tno, k)}:{role}") and o.filled and str(o.oid).isdigit()]
        return min(ids) if ids else None

    def stops(self, tno, ks):
        return sum(self.desk.protected(self.ex.key(tno, k))[0] for k in ks)

    async def fresh_or_stop(self, rows):
        for r in rows:
            c = self.con(r)
            if not await asyncio.to_thread(self.fresh, c):
                raise Stopped(f"No live price for {r['label']} — are the price feeds running?")
            if await self._net(c.tsym):
                raise Stopped(f"The account already holds {r['label']} — the test needs a contract it does not hold")

    # ── the parts ──
    async def p_buys(self):
        ce, pe = self.pick["ce"], self.pick["pe"]
        await self.fresh_or_stop([ce, pe])
        self.step("C0", True, f"Contracts: {ce['label']} (about {money(ce['ltp'] * ce['lot'])} a lot) and {pe['label']} (about {money(pe['ltp'] * pe['lot'])} a lot)")
        # 1. a CE
        a, = await self.enter(1, [(ce, "buy")])
        if not a:
            raise Stopped("The CE was not filled — the broker's words are above")
        self.step("C1", True, f"CE bought: {a['qty']} at {money(a['avg'])}")
        await asyncio.sleep(self.settle)
        await self.desk.refresh()
        self.step("C2", self.stops(1, [0]) == 1, "Its stop loss rests at the broker")
        await self.out(1)
        await self.flat("C3", [ce], "CE sold, its stop loss cancelled, nothing held")
        self.check_stop()
        # 2. a PE whose stop really fills, then the re-entry
        a, = await self.enter(2, [(pe, "buy")])
        if not a:
            raise Stopped("The PE was not filled — the broker's words are above")
        self.step("C4", True, f"PE bought: {a['qty']} at {money(a['avg'])}")
        hit = await self._stop_hit(2, 0)
        if not hit:
            self.step("C5", None, f"The stop was moved close to the price for {STOP_HIT_S} seconds, but the price did not touch it — sold the normal way")
            await self.out(2, [0])
        else:
            self.step("C5", True, "The stop loss filled at the broker by itself, and Lens counted the leg as closed (no second sell)")
            self.ex.d.last_run._trs[2]["legs"][0]["xg"] = self.ex.d.now()
        await self.flat("C6", [pe], "Nothing held after the stop")
        self.check_stop()
        a, = await self.enter(2, [(pe, "buy")])
        self.step("C7", bool(a), f"Re-entry of the PE: {a['qty']} at {money(a['avg'])}" if a else "The re-entry was not filled")
        await self.out(2)
        await self.flat("C8", [pe], "The re-entry is sold, nothing held")
        self.check_stop()
        # 3. both at the same moment, a restart in between
        got = await self.enter(3, [(ce, "buy"), (pe, "buy")])
        both = all(got)
        self.step("C9", both, "CE and PE bought in one go" if both else "One of the two was not filled — the other one was sold back")
        if both:
            await asyncio.sleep(self.settle)
            legs = self.ex.d.last_run._trs[3]
            old = self.ex
            await self.desk.stop()
            ex = self._open_desk(old.d.id)
            ex.d.last_run._trs.update(old.d.last_run._trs)
            await ex.recover()
            ok = all((ex.real.get((3, k)) or {}).get("state") == "open" for k in (0, 1)) and self.stops(3, [0, 1]) == 2 and len(legs["legs"]) == 2
            self.step("C10", ok, "Lens started again from nothing: both legs and both stop losses were found at the broker" if ok else "After the restart not everything was found")
            await self.out(3)
        await self.flat("C11", [ce, pe], "CE and PE sold together, nothing held, nothing resting")
        self.check_stop()
        # 4. closed outside Lens
        a, = await self.enter(4, [(ce, "buy")])
        if a:
            c = self.con(ce)
            px = max(c.tick, round_tick((self.ltp(c) or a["avg"]) * 0.97, c.tick, up=False))
            tg = self.tag("byhand")
            oid = await asyncio.to_thread(self.act, self.n.place, c, "S", a["qty"], "LMT", px, None, "M", tg)
            self.mine[oid] = c

            async def gone():
                return not await self._net(c.tsym)
            if await self._until(gone, 15):
                await self.out(4)
                await asyncio.sleep(self.settle)
                await self.desk.refresh()
                sent = [o for o in self.desk.book.values() if (o.tag or "").startswith(f"{self.ex.key(4, 0)}:out") and o.filled]
                self.step("C12", not sent, "Closed outside Lens (as you would in the broker's app): Lens noticed it and sent no second sell")
            else:
                await asyncio.to_thread(self.act, self.n.cancel, oid)
                await self.out(4)
                self.step("C12", None, "The sell outside Lens was not filled in time — Lens sold the lot itself")
            await self.flat("C13", [ce], "Nothing held, nothing resting")

    async def _stop_hit(self, tno, k):
        """the resting stop follows the price one step below it until the exchange fills it"""
        key, t0 = self.ex.key(tno, k), time.monotonic()
        L = self.desk.legs[key]
        while time.monotonic() - t0 < STOP_HIT_S and L.qty > 0:
            p = self.ltp(L.c)
            lvl = round_tick(p - L.c.tick, L.c.tick, up=False) if p else None
            if lvl and lvl > (L.sl_level or 0) + L.c.tick / 2 and self.desk.protected(key)[0]:
                await self.desk.move_sl(key, lvl, self.ex.s)
            await asyncio.sleep(1.5)
            if self.stopped():
                break
        return L.qty == 0

    async def p_sold(self, part):
        sides = ("ce",) if part == "cover" else ("ce", "pe")
        x, tno = "D" if part == "cover" else "E", 5 if part == "cover" else 6
        rows = [self.pick[f"{s}_sold"] for s in sides] + [self.pick[f"{s}_cover"] for s in sides]
        await self.fresh_or_stop(rows)
        m = len(sides)
        self.step(f"{x}0", True, "Sell " + " and ".join(r["label"] for r in rows[:m]) + " · covered by " + " and ".join(r["label"] for r in rows[m:]))
        before = await asyncio.to_thread(self.funds)
        got = await self.enter(tno, [(r, "sell") for r in rows[:m]] + [(r, "buy") for r in rows[m:]], sl=60.0)
        if not all(got):
            await self._until(self._all_out(tno, range(2 * m)), 30)
            self.step(f"{x}1", False, "Not every leg was filled — the ones that filled were closed again (the broker's words are above)")
            await self.flat(f"{x}9", rows, "Nothing held")
            return
        self.step(f"{x}1", True, " · ".join(f"{'sold' if k < m else 'bought'} {r['label']} at {money(got[k]['avg'])}" for k, r in enumerate(rows)))
        bought, sold = [self.first_oid(tno, k, "in") for k in range(m, 2 * m)], [self.first_oid(tno, k, "in") for k in range(m)]
        if None not in bought + sold:
            self.step(f"{x}2", max(bought) < min(sold), "The bought legs went in before the sold ones (they lower the margin)")
        await asyncio.sleep(self.settle)
        await self.desk.refresh()
        self.step(f"{x}3", self.stops(tno, range(m)) == m, "The stop loss of every sold leg rests at the broker")
        after = await asyncio.to_thread(self.funds)
        if before[1] - after[1] > 1:                             # (some brokers update it later)
            self.step(f"{x}4", True, f"The broker blocks about {money(before[1] - after[1])} for it", raw=after[0])
        if part == "cover" and not self.stopped():
            await self.out(tno, [0])
            a, = await self.enter(tno, [(rows[0], "sell")], sl=60.0)
            self.step(f"{x}5", bool(a), "The sold leg went out and in again while its cover stayed" if a else "The sold leg was not sold again")
        await self.out(tno)
        await self.desk.refresh()
        so, bo = [self.first_oid(tno, k, "out") for k, L in enumerate(self.ex.d.last_run._trs[tno]["legs"]) if L["dir"] < 0], [self.first_oid(tno, k, "out") for k in range(m, 2 * m)]
        if None not in so + bo:
            self.step(f"{x}6", max(so) < min(bo), "The sold legs went out before the bought ones")
        await self.flat(f"{x}7", rows, "All legs closed, nothing held, nothing resting")

    async def p_hold(self):
        ce = self.pick["ce"]
        await self.fresh_or_stop([ce])
        a, = await self.enter(9, [(ce, "buy")])                  # (its own trade: number 1 may be an earlier part's)
        if not a:
            raise Stopped("The buy was not filled — the broker's words are above")
        await asyncio.sleep(self.settle)
        self.hold = {"id": self.ex.d.id, "und": self.und, "legs": self.ex.snapshot(), "day": self.ex.d.today.isoformat(),
                     "row": {**ce, "expiry": ce["expiry"].isoformat()}, "tsym": self.con(ce).tsym}
        self.step("F1", True, f"Bought to keep over the night: {a['qty']} × {ce['label']} at {money(a['avg'])}, stop loss at the broker for today. "
                              "Tomorrow after the open press Complete test → Finish the overnight test")

    async def p_finish(self):
        h = self.held_rec
        r, leg = h["row"], {**next(x for x in h["legs"] if x["tsym"] == h["tsym"]), "tno": 1, "k": 0}
        c = self.con(r)
        self.used.setdefault(c.tsym, c)
        have = await self._net(c.tsym)
        self.step("G1", have >= leg["qty"], f"Still held at the broker: {have} × {r['label']}")
        if have <= 0:
            raise Stopped("The overnight position is not at the broker any more — nothing to sell")
        rec = {"day": datetime.now(fy.IST).date().isoformat(), "start": [leg], "legs": [leg], "acc": self.account["id"]}
        await self.desk.stop()
        ex = self._open_desk(h["id"], rec)
        ref = ["opt", r["expiry"].isoformat(), float(r["strike"]), r["cp"]]
        ex.d.last_run._trs[leg["tno"]] = {"ci": 0, "legs": [{"ref": ref, "eg": -1, "xg": None, "dir": 1, "spec": {"sl": {"unit": "pct", "value": 30.0}, "tp": None}, "tick": c.tick,
                                                             "qty": c.lot, "sl": leg["sl"], "tp": None, "trails": 0, "no": 1, "desc": r["label"], "carried": True}]}
        await ex.recover()

        async def ready():
            await ex.ensure()
            x = ex.real.get((leg["tno"], leg["k"])) or {}
            return x.get("state") == "closed" or not x.get("check") and self.stops(leg["tno"], [leg["k"]]) == 1
        ok = await self._until(ready, 30)
        gone = (ex.real.get((leg["tno"], leg["k"])) or {}).get("state") == "closed"
        self.step("G2", ok, "The price opened below the stop loss — Lens sold at once" if gone else "Lens found it again and placed its stop loss for today" if ok else
                  "The stop loss could not be placed again")
        if not gone:
            await self.out(leg["tno"])
        await self.flat("G3", [r], "The overnight position is sold, nothing held, nothing resting")

    async def _all(self, parts):
        self._open_desk(self.tag0)
        try:
            for p in parts:
                self.check_stop()
                if p == "buys":
                    await self.p_buys()
                elif p in ("cover", "condor"):
                    await self.p_sold(p)
                elif p == "finish":
                    await self.p_finish()
            if "hold" in parts:
                self.check_stop()
                if "finish" in parts:                            # (its desk belongs to yesterday's record)
                    await self.desk.stop()
                    self._open_desk(self.tag0 + "N")
                await self.p_hold()
        finally:
            await self._close_all()
            await self.desk.stop()

    async def _close_all(self):
        """whatever is still open goes out through the same code: the sold legs first"""
        left = [("out", tno, k, 0, 0, "the test ends") for (tno, k), r in self.ex.real.items() if r["state"] in ("open", "stuck") and not self.hold]
        if left:
            for _, tno, k, *_x in left:
                self.ex.d.last_run._trs[tno]["legs"][k]["xg"] = 0
            await self.ex.exit_legs(left)
            await self._until(self._all_out(left[0][1], [e[2] for e in left if e[1] == left[0][1]]), 60)

    # ── the whole test ──
    def run(self, parts, needs_=None):
        """needs_ = needs(…): a part whose money is not there is left out, said so"""
        out = "done"
        try:
            avail = self.part_read()
            self.check_stop()
            if "never" in parts and "ce" in self.pick:
                self.part_never(avail)
                self.check_stop()
                avail = self.funds()[1]
            todo = []
            for p in PARTS:
                if p not in parts:
                    continue
                need = ((needs_ or {}).get(p) or {}).get("need")
                if p != "finish" and need is None:
                    self.step("·", None, f"{NAMES[p]}: left out — no contract with a fresh price")
                elif p != "finish" and avail < need:
                    self.step("·", None, f"{NAMES[p]}: left out — it needs about {money(need)}, the account has {money(avail)}")
                else:
                    todo.append(p)
            if todo:
                asyncio.run(self._all(todo))
        except Stopped as e:
            self.step("END", None if str(e) == "Stopped by you" else False, f"The test stopped: {e}")
            out = "stopped"
        except BrokerError as e:
            self.step("END", False, f"The broker said: {e}")
            out = "failed"
        finally:
            self.cleanup()
        return out, {**self.summary(), **({"hold": self.hold} if self.hold else {})}

    def cleanup(self):
        """the last net, whatever happened: the test's own orders cancelled, a sold leg bought back first, then what was bought sold (never the overnight lot)"""
        keep = self.hold["tsym"] if self.hold else None
        try:
            for o in self.n.orders():
                if o.status == "open" and (o.oid in self.mine or (o.tag or "").startswith(self.tag0)) and o.tsym != keep:
                    try:
                        self.act(self.n.cancel, o.oid)
                        self.step("END", None, f"Order {o.oid} of the test was still open — cancelled")
                    except BrokerError:
                        pass
            for sign in (-1, 1):
                for tsym, c in self.used.items():
                    h = self.held(tsym)
                    if h * sign > 0 and tsym != keep:
                        self.step("END", False, f"{c.label}: {h:+d} still held at the end — closing it now")
                        self.close_net(c)
        except BrokerError as e:
            self.step("END", False, f"The final check could not read the broker ({e}) — look at its order book and positions")

    def close_net(self, c):
        for i in range(6):
            h = self.held(c.tsym)
            if not h:
                break
            p = self.fresh(c, 3) or next((float(r["lp"]) for r in self.n.position_rows() if r.get("tsym") == c.tsym and float(r.get("lp") or 0) > 0), None)
            if p:
                up = h < 0
                px = max(c.tick, round_tick(p * (1 + (0.03 + 0.01 * i) * (1 if up else -1)), c.tick, up=up))
                try:
                    oid = self.act(self.n.place, c, "B" if up else "S", abs(h), "LMT", px, None, "M", self.tag("close"))
                    time.sleep(3)
                    o = self.book(oid)
                    if o and o.status == "open":
                        self.act(self.n.cancel, oid)
                        time.sleep(1)
                except BrokerError as e:
                    self.step("END", False, f"The closing order was refused: {e}")
        h = self.held(c.tsym)
        self.step("END", h == 0, f"{c.label}: nothing held any more" if h == 0 else f"STILL HELD: {h:+d} × {c.label} — close it at the broker now")


NAMES = {"buys": "Bought options", "cover": "A sold option with its cover", "condor": "Four legs together", "hold": "Over the night", "finish": "Finish the overnight test"}
