"""Entries at :59 (owner 2026-12-14: "only the 0th candle at :59, the -1 to -n look back on the :00 close") — paper.decided_at59 + Run(pins=).

Run inside a Lens container: python -m tests.live.entry59_unit
On the last stored NIFTY day, minute by minute as lens-live does it: at :59 the engine sees the finished candles up to t - 1 and the RUNNING
candle t (here: the finished candle t moved by a random ±0.08 %, so the :59 view really differs); its new entries are taken and its decisions
kept (pins); at :00 the engine runs on the finished candle t with the pins. Checked every minute:
  - an entry taken at :59 is never lost and never changes contract or price in a later run (no orphan position at the broker);
  - no entry appears at :00 that :59 did not take (never a late entry), and the exits still come on the finished candles;
  - the day's last run (all pins) = everything logged during the day;
  - the :59 view really decided differently from the finished candle on some minutes (else the test proves nothing)."""
import random
import sys
import time
from datetime import date

import numpy as np

from app.engine.strategy import normalize
from app.live import engine
from app.live.paper import decided_at59, ekey, eprice

FAIL = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {info}" if info else ""))
    if not ok:
        FAIL.append(name)


def quant(day):
    return {"name": "ENTRY59", "index": "NIFTY", "from": day, "to": day,
            "indicators": [{"id": "rsi", "type": "rsi", "source": "spot", "tf": 1, "params": {"period": 14}},
                           {"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
            "cases": [{"name": "Case 1",
                       "entry": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "crosses_above", "right": {"num": 52}}], "joins": []},
                       "exit": {"terms": [{"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 5}}], "joins": []},
                       "legs": [{"segment": "option", "expiry": "current_week", "cp": "CE", "strike": {"by": "atm"}, "lots": 1, "action": "buy",
                                 "sl": {"unit": "pct", "value": 15}}],
                       "adjustments": [{"name": "add a put", "when": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "crosses_below",
                                                                                   "right": {"num": 50}}], "joins": []},
                                        "actions": [{"do": "open", "leg": {"segment": "option", "expiry": "current_week", "cp": "PE",
                                                                           "strike": {"by": "atm"}, "lots": 1, "action": "buy"}}]}]}],
            "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 8}}


def main():
    try:
        from app.blocks import trading_days
        from app.engine.market import Market
        from app.engine.sim import Run
        days = trading_days("NIFTY")
    except Exception as e:                                         # noqa: BLE001
        print("SKIP —", e)
        return
    if not days:
        print("SKIP — no stored NIFTY days")
        return
    day = date.fromisoformat(str(days[-1])[:10])
    s = normalize(quant(day.isoformat()))
    mk = Market("NIFTY", day, day, warm=s["warmup"]["days"], history=40)
    mk.lots = {"NIFTY": 65}
    D, N = len(mk.days) - 1, mk.N
    rnd = random.Random(59)

    def at59(t):
        """the market as lens-live sees it at :59 of minute t: candle t still running (its close not the final one)"""
        m = Market.__new__(Market)
        m.__dict__.update(mk.__dict__)
        m.spot = mk.spot.copy()
        o, h, lo, c = (float(x) for x in m.spot[D, t, :4])
        if c == c:
            c2 = round(c * (1 + rnd.uniform(-0.0008, 0.0008)), 2)
            m.spot[D, t, 1], m.spot[D, t, 2], m.spot[D, t, 3] = max(h, c2), min(lo, c2), c2
        return m

    pins = {"c": {}, "ref": {}}

    def pinned():
        return {"c": {D * N + u: p for u, p in pins["c"].items()}, "ref": {(D * N + em, no): v for (em, no), v in pins["ref"].items()}}

    seen, logged, lost, late, moved, diff_min = {}, {}, [], [], [], 0
    t0, start = time.time(), 5                                    # 09:20
    for t in range(start, 200):                                   # 09:20 – 12:35: ~400 runs of the day
        run = Run(s, at59(t), 65, live={}, pins=pinned())
        trs = run.run()
        c, refs, new = decided_at59(s, run, trs, D, N, t)
        fin = Run(s, mk, 65, live={}, pins=None)                  # (only to count the minutes where :59 and :00 disagree)
        g = D * N + t
        if bool(fin.entry[0][g]) != c["e"][0][0] or any(bool(fin.adj[0][k][g]) != v[0] for k, v in c["a"].get(0, {}).items()):
            diff_min += 1
        pins["c"][t] = c
        pins["ref"].update(refs)
        for e in new:
            if ekey(e) not in seen:
                seen[ekey(e)] = eprice(e)
                logged[ekey(e)] = tuple(e)
        run2 = Run(s, mk, 65, live={}, pins=pinned())               # :00 — the finished candle t, the pins kept
        due = engine.events(run2.run(), upto=t + 1)
        dk = {ekey(e): tuple(e) for e in due}
        for k, e in logged.items():
            if e[0] != "in":
                continue
            if k not in dk:
                lost.append((t, e))
            elif dk[k][4] != e[4] or abs(eprice(dk[k]) - eprice(e)) > 1e-6:
                moved.append((t, e, dk[k]))
        for e in due:
            if ekey(e) in seen:
                continue
            if e[0] == "in":
                late.append((t, e))
            seen[ekey(e)] = eprice(e)
            logged[ekey(e)] = tuple(e)
    last = engine.events(Run(s, mk, 65, live={}, pins=pinned()).run(), upto=200)
    plain = engine.events(Run(s, mk, 65).run(), upto=200)
    ins = [e for e in logged.values() if e[0] == "in"]
    print(f"{day}: {len(ins)} entries, {sum(1 for e in logged.values() if e[0] == 'out')} exits logged · {diff_min} minutes where :59 decided "
          f"differently from the finished candle · {time.time() - t0:.0f} s")
    check("an entry taken at :59 is never lost by a later run", not lost, str(lost[:3]))
    check("an entry taken at :59 keeps its contract and price", not moved, str(moved[:3]))
    check("no entry appears at :00 that :59 did not take", not late, str(late[:3]))
    check("the day's last run = everything logged", {ekey(e) for e in last} == set(logged), str(len(last)) + " vs " + str(len(logged)))
    check("there were entries and exits to check", len(ins) >= 3 and any(e[0] == "out" for e in logged.values()), str(len(ins)))
    check("the :59 view decided differently on some minutes (the test bites)", diff_min > 0, str(diff_min))
    check("…and the day differs from the plain backtest (pins changed the trades)", {ekey(e) for e in plain} != set(logged),
          f"{len(plain)} vs {len(logged)}")
    check("adjustment legs entered at :59 too", any(e[2] >= 1 for e in ins), str(sorted({e[2] for e in ins})))
    flips = 0                                                     # a :59 strike the finished candle would not pick (ATM from the close)
    for (em, no), (ref, px) in pins["ref"].items():
        c_fin = float(mk.spot[D, em - 1, 3])
        if ref[0] == "opt" and c_fin == c_fin and abs(round(c_fin / 100) * 100 - float(ref[2])) > 1e-6 and \
                abs(round(c_fin / 50) * 50 - float(ref[2])) > 1e-6:
            flips += 1
    print(f"   {flips} of {len(pins['ref'])} legs entered at :59 on a strike the finished candle's ATM would not give")
    check("the kept contract is used even where the finished candle picks another strike", not moved and flips > 0, str(flips))


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
    print("ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
    sys.exit(1 if FAIL else 0)
