"""Lens Live — the random "chaos" regression (2026-12-14, after the runaway-exit incident; owner: "create 1 crore test cases … everything
must work perfectly with the broker in live … proper control on every workflow").

The 1,320 written cases (run.py) each test one situation. Here every case is a RANDOM sequence of 6 – 40 events on one account with 1 – 3
legs (buy or sell, any of the 5 segments, Shoonya or Flattrade), fired while orders are working: entries, stops, trailing moves, exits
(sometimes two at once), price moves and gaps through the stop / target, closes BY HAND at the broker (whole or part, also in the middle of
Lens's exit), refusals, rate limits, lost answers, a kill switch, margin refusals, an illiquid market, unreadable positions, a logout at
the broker and signing in again, Stop all orders / Resume, a stopped deployment. The seed makes every case repeatable (--seed N --n 1).

After each case the money-safety rules are checked on what the broker received and did:
  · limit / stop-limit only · prices on the tick · whole lots ≤ freeze · the Algo ID · ≤ 10 actions a second · one order per tag;
  · never more than a leg's quantity in its direction; no opposite position left (a moment ≤ 3 s allowed — both orders filling at once);
  · nothing reaches the broker while Lens has stopped the account (from 0.5 s after the stop until Resume), nor for a stopped deployment;
  · after a leg was closed by hand, at most one more exit order batch for it (the one that may already be on its way) — never a loop;
  · orders bounded (≤ the per-leg limit × legs); every Lens call ends (no hang).

Run (from lens/, a one-off container; nothing real is called):
  docker compose run --rm --no-deps -v ./backend/app:/app/app -v ./backend/tests:/app/tests -v <out>:/out lens-api \\
      python -m tests.live.chaos --n 5000 --par 64 --out /out"""
import argparse
import asyncio
import dataclasses
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from app.live.brokers.base import BrokerError
from app.live.brokers.noren import Noren
from app.live.orders import Desk, slices

from .run import SEGMENTS, peak_per_second
from .stand_in import ALGO_ID, FLATTRADE, SHOONYA, StandIn

DEP = "9"
EPS = 0.5                       # an order already on its way when Lens stopped may still arrive this long after


def on_tick(v, tick):
    return round(round(v / tick) * tick, 2)


class Case:
    def __init__(self, seed, si):
        self.seed, self.si = seed, si
        r = self.r = random.Random(seed)
        self.broker = r.choice(["shoonya", "flattrade"])
        self.seg = r.choice(list(SEGMENTS))
        _, c0, P0 = SEGMENTS[self.seg]
        self.legs = []
        for i in range(r.randint(1, 3)):
            c = dataclasses.replace(c0, tsym=f"{c0.tsym}Q{i}")
            side = r.choice("BS")
            P = on_tick(P0 * r.uniform(0.6, 1.4), c.tick)
            lots = r.choice([1, 1, 2, 3]) if not c.freeze or r.random() < 0.9 else (c.freeze // c.lot) + 1
            self.legs.append({"i": i, "key": f"{DEP}:{i}:0", "c": c, "side": side, "d": 1 if side == "B" else -1, "P": P, "qty": lots * c.lot})
        self.S = {"entry_buffer_pct": 1.0, "entry_cancel_s": r.choice([0.1, 0.2, 0.3]), "entry_retries": r.randint(0, 2),
                  "entry_every_s": 0.05, "exit_buffer_pct": 2.0, "exit_retries": r.randint(1, 3), "exit_every_s": r.choice([0.05, 0.1, 0.2]),
                  "sll_buffer_pct": r.choice([0.0, 0.5]), "tp_with_sl": r.random() < 0.3}
        self.events, self.marks, self.fails = [], [], []
        self.hand_zero = []     # (time, key, gen) — a leg's contract closed to nothing by hand
        self.forgot = None
        self.opp_told = 0       # opposite positions left longer than a moment (each must be named in an alert)
        self.calm = r.random() < 0.5                            # no account-wide stop actions in this case (deeper order stories)

    # ── the actions ──
    def L(self, i):
        return self.legs[i]

    def held(self, g):
        return g["d"] * int(self.ex.pos.get(g["c"].tsym, 0))

    async def a_enter(self, g):
        n, avg, why = await self.desk.enter(g["key"], g["c"], g["side"], g["qty"], self.S)
        if n and self.r.random() < 0.85:
            sl = on_tick(avg * (1 - g["d"] * self.r.choice([0.1, 0.18, 0.3])), g["c"].tick)
            tp = on_tick(avg * (1 + g["d"] * self.r.choice([0.1, 0.3, 0.5])), g["c"].tick) if self.r.random() < 0.7 else None
            await self.desk.protect(g["key"], sl if self.r.random() < 0.9 else None, tp, self.S)

    async def a_exit(self, g):
        await self.desk.exit(g["key"], self.S, "rule")

    async def a_move(self, g):
        L = self.desk.legs.get(g["key"])
        if L is not None and L.sl_level is not None:
            step = g["c"].tick * self.r.randint(1, 40)
            await self.desk.move_sl(g["key"], on_tick(L.sl_level + g["d"] * step, g["c"].tick), self.S)

    def a_price(self, g):
        p = self.ex.ltp.get(g["c"].tsym, g["P"])
        k = self.r.random()
        mv = self.r.uniform(-0.03, 0.03) if k < 0.7 else self.r.choice([-1, 1]) * self.r.uniform(0.1, 0.45)
        self.ex.feed(g["c"].tsym, max(g["c"].tick, on_tick(p * (1 + mv), g["c"].tick)))

    def a_hand(self, g):
        have = self.held(g)
        if have <= 0:
            return
        q = have if self.r.random() < 0.7 else max(g["c"].lot, (have // g["c"].lot // 2) * g["c"].lot)
        self.ex.manual(g["c"].tsym, -g["d"] * q)
        if self.held(g) <= 0:
            L = self.desk.legs.get(g["key"])
            self.hand_zero.append((time.time(), g["key"], L.gen if L else 0))

    def hand_hook(self, ex, o):
        """the owner closes the leg by hand at the very moment Lens's exit order arrives (the incident)"""
        if self.r.random() < 0.5 and ":out" in o.tag:
            g = next((x for x in self.legs if o.tag.startswith(x["key"])), None)
            if g is not None and g["d"] * ex.pos.get(o.tsym, 0) > 0:
                ex.pos[o.tsym] = 0
                ex.hist.append((time.time(), o.tsym, 0, "by hand"))
                L = self.desk.legs.get(g["key"])
                self.hand_zero.append((time.time(), g["key"], L.gen if L else 0))
            self.ex.hook = None

    # ── one case ──
    async def run(self):
        r, si = self.r, self.si
        st = self.st = si.new(f"C{self.seed}", self.broker)
        ex = self.ex = st.ex
        for g in self.legs:
            ex.feed(g["c"].tsym, g["P"])
        if self.broker == "shoonya":
            nb = Noren("shoonya", "SH_TEST", {"api_key": SHOONYA["api_key"]}, {"vendor_code": SHOONYA["vendor_code"], "algo_id": ALGO_ID},
                       base=si.base("shoonya"))
            self.login = lambda: nb.exchange(f"C{self.seed}")                       # noqa: E731
        else:
            nb = Noren("flattrade", "FT_TEST", dict(FLATTRADE), {"algo_id": ALGO_ID}, base=si.base("flattrade"))
            self.login = lambda: nb.exchange(f"C{self.seed}", url=si.token_url)    # noqa: E731
        await asyncio.to_thread(self.login)
        self.nb = nb
        self.noprice = False
        self.desk = Desk(nb, lambda c: None if self.noprice else ex.ltp.get(c.tsym),
                         on_event=lambda k, d: self.events.append((time.time(), k, d)), poll=0.1)
        self.desk.start()
        tasks = []
        acts = [("enter", 14), ("exit", 9), ("exit2", 2), ("move", 6), ("price", 18), ("hand", 6), ("handrace", 3), ("fail", 8),
                ("kill", 2), ("unkill", 2), ("margin", 3), ("illiquid", 3), ("liquid", 3), ("unread", 2), ("read", 2), ("logout", 1),
                ("signin", 1), ("stop", 1), ("resume", 2), ("forget", 1), ("sync", 4), ("chase", 3), ("noprice", 1)]
        if self.calm:                                           # half the cases: nothing that stops the whole account — long entry → trail →
            acts = [(a, 0 if a in ("kill", "logout", "stop", "forget") else w) for a, w in acts]     # exit → re-entry stories
        names, w = zip(*acts)
        for _ in range(r.randint(6, 40)):
            a = r.choices(names, w)[0]
            g = r.choice(self.legs)
            self.marks.append((time.time(), a, g["i"]))
            if a == "enter":
                tasks.append(asyncio.create_task(self.a_enter(g)))
            elif a == "exit":
                tasks.append(asyncio.create_task(self.a_exit(g)))
            elif a == "exit2":
                tasks += [asyncio.create_task(self.a_exit(g)), asyncio.create_task(self.a_exit(g))]
            elif a == "move":
                tasks.append(asyncio.create_task(self.a_move(g)))
            elif a == "price":
                self.a_price(g)
            elif a == "hand":
                self.a_hand(g)
            elif a == "handrace":
                ex.hook = self.hand_hook
                tasks.append(asyncio.create_task(self.a_exit(g)))
            elif a == "fail":
                ep = r.choice(["PlaceOrder", "PlaceOrder", "CancelOrder", "ModifyOrder", "OrderBook", "PositionBook"])
                kind = r.choice(["reject:RMS:Margin Exceeds", "reject:RMS:Order rejected by exchange", "rate", "network", "lost", "session"]
                                if ep == "PlaceOrder" else ["reject:RMS:Order not found", "rate", "network", "session"])
                if kind == "session" and (self.calm or r.random() < 0.7):
                    kind = "rate"
                st.fails.append((ep, kind))
            elif a == "kill":
                st.always["PlaceOrder"] = "reject:Kill switch is enabled. Kindly disable it to place orders"
            elif a == "unkill":
                st.always.pop("PlaceOrder", None)
            elif a == "margin":
                ex.margin_by[g["c"].tsym] = g["d"]
            elif a == "illiquid":
                ex.halt = True
            elif a == "liquid":
                for x in self.legs:
                    ex.unhalt(x["c"].tsym)
            elif a == "unread":
                st.always["PositionBook"] = "network"
            elif a == "read":
                st.always.pop("PositionBook", None)
            elif a == "logout":
                si.expire(st)
            elif a == "signin":
                await asyncio.to_thread(self.login)
            elif a == "stop":
                self.desk.halt("you pressed Stop all orders")
            elif a == "resume":
                if self.desk.halted and st.tokens:              # the owner resumes only when signed in
                    self.desk.resume()
            elif a == "forget":
                self.desk.forget(DEP)
                self.forgot = time.time()
            elif a == "sync":
                async def sync():
                    try:
                        got = await asyncio.to_thread(nb.positions)
                    except BrokerError:
                        return
                    await self.desk.sync_positions(got)
                tasks.append(asyncio.create_task(sync()))
            elif a == "chase":
                tasks.append(asyncio.create_task(self.desk.ensure_out(g["key"], self.S, grace=0.2)))
            elif a == "noprice":
                self.noprice = True
                asyncio.get_running_loop().call_later(r.uniform(0.2, 1.5), lambda: setattr(self, "noprice", False))
            await asyncio.sleep(r.choice([0, 0, 0.02, 0.05, 0.1, 0.3]))
        hung = 0
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=90)
            hung = len(pending)
            for t in pending:
                t.cancel()
            for t in done:
                e = t.exception()
                if e is not None and not isinstance(e, BrokerError):
                    self.fails.append(f"a Lens call ended with {type(e).__name__}: {e}")
        await asyncio.sleep(0.3)
        try:
            await self.desk.refresh()
        except Exception:                                      # noqa: BLE001
            pass
        await self.desk.stop()
        return hung

    # ── the rules ──
    def check(self, hung):
        ex, out = self.ex, []
        placed = list(ex.placed)
        out.append(("Every Lens call ends (no hang)", hung == 0, f"{hung} still running after 90 s"))
        out.append(("Limit / stop-limit orders only", {p["kind"] for p in placed} <= {"LMT", "SL-LMT"}, ""))
        by_t = {g["c"].tsym: g for g in self.legs}
        mods = [w[2] for w in list(self.st.wire) if w[1] == "ModifyOrder"]
        off = []
        for p in placed:
            tick = by_t[p["tsym"]]["c"].tick
            off += [x for x in (p["price"], p["trigger"]) if x is not None and abs(x / tick - round(x / tick)) > 1e-6]
        for m in mods:
            if m.get("tsym") not in by_t:
                continue
            tick = by_t[m["tsym"]]["c"].tick
            off += [float(x) for x in (m.get("prc"), m.get("trgprc")) if x and abs(float(x) / tick - round(float(x) / tick)) > 1e-6]
        out.append(("Every price on the contract's tick", not off, off[:3]))
        badq = [p["qty"] for p in placed if p["qty"] % by_t[p["tsym"]]["c"].lot or (by_t[p["tsym"]]["c"].freeze and p["qty"] > by_t[p["tsym"]]["c"].freeze)]
        out.append(("Whole lots, each order ≤ the freeze quantity", not badq, badq[:3]))
        out.append(("Algo ID on every order", all(p["algo"] == ALGO_ID for p in placed), ""))
        tags = [p["tag"] for p in placed]
        dup = sorted({x for x in tags if tags.count(x) > 1})
        out.append(("No order sent twice (one per tag)", not dup, dup[:3]))
        peak = peak_per_second([w[0] for w in list(self.st.wire) if w[1] in ("PlaceOrder", "ModifyOrder", "CancelOrder")])
        out.append(("≤ 10 order actions a second at the broker", peak <= 10, f"peak {peak}"))
        over, opp = [], []
        alerts = [(t, d.get("text", "")) for t, k, d in self.events if k == "alert"]
        end = time.time()
        for g in self.legs:
            hs = sorted(h for h in ex.hist if h[1] == g["c"].tsym)
            over += [(g["key"], h[2]) for h in hs if g["d"] * h[2] > g["qty"]]
            spans, since = [], None                             # the times the account held the leg's contract the OTHER way
            for h in hs:
                if g["d"] * h[2] < 0 and since is None:
                    since = h[0]
                elif g["d"] * h[2] >= 0 and since is not None:
                    spans.append((since, h[0]))
                    since = None
            if since is not None:
                spans.append((since, None))
            for a, b in spans:
                if (b or end) - a <= 3.0:                       # two orders filling at once: closed again at once
                    continue
                told = any(t >= a - 0.5 and g["c"].tsym in txt and ("other way" in txt or "opposite" in txt) for t, txt in alerts)
                self.opp_told += 1
                if not told:
                    opp.append((g["key"], "still open" if b is None else f"{b - a:.1f} s"))
        out.append(("Never more than a leg's quantity", not over, over[:2]))
        out.append(("An opposite position is closed at once, or an alert names it (Lens cannot when stopped / positions unreadable)",
                    not opp, opp[:2]))
        spans, h0 = [], None                                    # when Lens had stopped the account
        for t, k, d in self.events:
            if k == "halted" and h0 is None:
                h0 = t
            elif k == "resumed" and h0 is not None:
                spans.append((h0, t))
                h0 = None
        if h0 is not None:
            spans.append((h0, float("inf")))
        late = [p["tag"] for p in placed if any(a + EPS < p["t"] < b for a, b in spans)]
        out.append(("Nothing sent while Lens had stopped the account", not late, late[:3]))
        dead = [p["tag"] for p in placed if self.forgot and p["t"] > self.forgot + EPS]
        out.append(("Nothing sent for a stopped deployment", not dead, dead[:3]))
        loop = []
        for t0, key, gen in self.hand_zero:
            suf = f".r{gen}" if gen else ""
            g = next(x for x in self.legs if x["key"] == key)
            # until the account held the leg's contract in its direction again (2026-12-14, chaos seed 25240: closed by hand in the middle of
            # a two-slice entry, the second slice filled afterwards — a real position again, which Lens rightly tried to exit, 3 times)
            back = [h[0] for h in ex.hist if h[1] == g["c"].tsym and h[0] > t0 and g["d"] * h[2] > 0]
            t1 = min(back) if back else float("inf")
            mine = [p for p in placed if p["tag"].startswith(key + ":out") and t0 < p["t"] < t1
                    and (p["tag"].endswith(suf) if gen else ".r" not in p["tag"])]
            if len(mine) > len(slices(g["qty"], g["c"])):
                loop.append((key, len(mine)))
        out.append(("After a close by hand, at most one more exit batch (never a loop)", not loop, loop[:2]))
        cap = self.desk.max_leg * len(self.legs) + 2 * len(self.legs) * 4     # (+ the over-close fixes: ≤ 4 tries a leg, twice)
        out.append(("Orders bounded", len(placed) <= cap, f"{len(placed)} orders, limit {cap}"))
        return out


async def one(seed, si):
    c = Case(seed, si)
    t0 = time.monotonic()
    try:
        hung = await c.run()
        checks = c.check(hung)
    except Exception as e:                                      # noqa: BLE001
        checks, c.fails = [], c.fails + [f"set-up: {type(e).__name__}: {e}"]
    bad = [n for n, ok, _ in checks if not ok]
    tl = timeline(c) if (bad or c.fails) and hasattr(c, "ex") else None
    if os.environ.get("DUMP") and hasattr(c, "ex"):             # one case's whole timeline (python -m tests.live.chaos --seed N --n 1)
        print("\n".join(timeline(c)))
    si.drop(f"C{seed}")
    return {"seed": seed, "broker": c.broker, "seg": c.seg, "legs": len(c.legs), "events": len(c.marks), "calm": c.calm, "orders": len(c.ex.placed) if hasattr(c, "ex") else 0,
            "result": "PASS" if not bad and not c.fails else "FAIL", "fails": c.fails + [f"{n}: {d}" for n, ok, d in checks if not ok],
            "marks": [m[1] + str(m[2]) for m in c.marks], "seconds": round(time.monotonic() - t0, 2),
            "halted": c.desk.halted if hasattr(c, "desk") else None, "opp_told": c.opp_told, "timeline": tl}


def timeline(c):
    """a case's whole story in time order: the actions, every order as the broker got it (and how it ended), every position change, Lens's events"""
    T0 = c.marks[0][0] if c.marks else 0
    rows = [(t, "ACT ", f"{a}{i}") for t, a, i in c.marks]
    rows += [(p["t"], "SENT", f"{p['tag']} {p['side']} {p['qty']} {p['kind']} {p['price']}" + (f" trg {p['trigger']}" if p["trigger"] else "")
              + f" → {c.ex.book[p['oid']].status} {c.ex.book[p['oid']].filled} {c.ex.book[p['oid']].reason or ''}") for p in c.ex.placed]
    rows += [(h[0], "POS ", f"{h[1]} → {h[2]} ({h[3]})") for h in c.ex.hist]
    rows += [(t, "EVT ", f"{k} {json.dumps(d, default=str, ensure_ascii=False)[:200]}") for t, k, d in c.events if k not in ("order",)]
    return [f"{t - T0:8.3f} {k} {x}" for t, k, x in sorted(rows, key=lambda r: r[0])]


async def main(a):
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=512))
    si = StandIn()
    seeds = [a.seed + k for k in range(a.n)]
    sem, res, t0 = asyncio.Semaphore(a.par), [], time.monotonic()

    async def go(s):
        async with sem:
            r = await one(s, si)
            res.append(r)
            if r["result"] == "FAIL" and a.verbose:
                print(f"FAIL seed {s} {r['broker']} {r['seg']} legs {r['legs']}: {'; '.join(r['fails'])[:400]}", flush=True)
            if len(res) % 500 == 0:
                print(f"   {len(res)} / {len(seeds)} · {sum(x['result'] == 'FAIL' for x in res)} failed · {time.monotonic() - t0:.0f} s", flush=True)
    await asyncio.gather(*[go(s) for s in seeds])
    secs = time.monotonic() - t0
    res.sort(key=lambda r: r["seed"])
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"live-chaos-{a.seed}-{a.n}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"seconds": secs, "results": res}, f, ensure_ascii=False)
    npass = sum(r["result"] == "PASS" for r in res)
    ev = sum(r["events"] for r in res)
    orders = sum(r["orders"] for r in res)
    halts = sum(1 for r in res if r["halted"])
    told = sum(r.get("opp_told", 0) for r in res)
    print(f"\n{len(res)} random cases · {ev} events · {orders} orders at the stand-in broker · {halts} cases where Lens stopped the account · "
          f"{told} opposite positions Lens could not close named in an alert · {npass} passed · {len(res) - npass} failed · {secs:.0f} s · {path}")
    rules = {}
    for r in res:
        for x in r["fails"]:
            rules[x.split(":")[0]] = rules.get(x.split(":")[0], 0) + 1
    for k, v in sorted(rules.items(), key=lambda x: -x[1]):
        print(f"   FAIL {k}: {v} case(s)")
    return 0 if npass == len(res) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--par", type=int, default=64)
    ap.add_argument("--out", default="/out")
    ap.add_argument("--verbose", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args())))
