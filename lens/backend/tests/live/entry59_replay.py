"""Entries at :59 / :00 / :01 through the WHOLE live path (owner 2026-12-14) — a stored NIFTY day played into the hub as ticks, minute by
minute, three deployments of the same quant side by side:
  "00" — steps on the finished candle (the backtest's own): its decisions = the full-day backtest, decision for decision;
  "01" — the same, its entries held back at :00 and taken a second later: the same decisions as "00";
  "59" — at :59 (here: after the minute's first three ticks, so the running candle is NOT yet the finished one) the new entries on the
         running candle, then the minute closes and the :00 step: no entry ever at :00, no entry taken at :59 ever lost or changed, the
         exits on the finished candles, and the day's run with the :59 decisions = everything it logged.
Two quants: an indicator entry (RSI crossing, with an adjustment that opens a leg) and a time-of-day entry ("time at or above 10:00" — the
clock: 59 takes it at 09:59:59, 00 at 10:00:00, 01 at 10:00:01; the same entry minute for all three).

Run inside a Lens container with the stored blocks: python -m tests.live.entry59_replay"""
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np

FAIL = []
IST = timezone(timedelta(hours=5, minutes=30))


def check(ok, name, info=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        FAIL.append(name)


def leg(cp="CE", **kw):
    return {"segment": "option", "expiry": "current_week", "cp": cp, "strike": {"by": "atm"}, "lots": 1, "action": "buy", **kw}


def quants(day):
    rsi = {"name": "REPLAY RSI", "index": "NIFTY", "from": day, "to": day,
           "indicators": [{"id": "rsi", "type": "rsi", "source": "spot", "tf": 1, "params": {"period": 14}}],
           "cases": [{"name": "Case 1",
                      "entry": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "crosses_above", "right": {"num": 52}}], "joins": []},
                      "exit": {"terms": [{"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 5}}], "joins": []},
                      "legs": [leg(sl={"unit": "pct", "value": 15})],
                      "adjustments": [{"name": "add a put", "when": {"terms": [{"left": {"ind": "rsi", "out": "value"}, "op": "crosses_below",
                                                                                  "right": {"num": 50}}], "joins": []},
                                       "actions": [{"do": "open", "leg": leg("PE")}]}]}],
           "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 8}}
    clock = {"name": "REPLAY CLOCK", "index": "NIFTY", "from": day, "to": day,
             "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
             "cases": [{"name": "Case 1",
                        "entry": {"terms": [{"left": {"clock": "now"}, "op": "at_or_above", "right": {"time": "10:00"}}], "joins": []},
                        "exit": {"terms": [{"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 10}}], "joins": []},
                        "legs": [leg()]}],
             "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 3}}
    # 2026-12-31: a stop touched in the minute's LAST second (its re-entry) beside an adjustment's leg already sent at :59 — no leg may change its place
    back = json.loads(json.dumps(rsi))
    back["name"], back["cases"][0]["exit"]["terms"][0]["right"]["num"] = "REPLAY RE-ENTRY", 25
    back["cases"][0]["legs"] = [leg(sl={"unit": "pct", "value": 3}, reentry={"after": "sl", "mode": "asap", "times": 6})]
    return [rsi, clock, back]


def main():
    from app.db import pool
    from app import fyers as fy
    from app.blocks import trading_days
    from app.engine.runner import lot_sizes
    from app.live import engine, paper
    from app.live.hub import Hub
    pool.open(wait=True)
    days = trading_days("NIFTY")
    if not days:
        print("SKIP — no stored NIFTY days")
        return
    D = date.fromisoformat(str(days[-1])[:10])
    with pool.connection() as c:
        fy.load_scripts(c)
        lots = lot_sizes(c)
        todo = [(D, x) for x in quants(D.isoformat())] + [(d, quants(d.isoformat())[2]) for d in (date.fromisoformat(str(x)[:10]) for x in days[-9:-1])]
        met = 0
        for D, strat in todo:
            t0 = time.time()
            s_full = engine.normalize(strat)
            mk = engine.day_market(s_full, D)
            di, N = len(mk.days) - 1, mk.N
            meta = mk.meta[di]
            inst = [{"i": 0, "key": "IDX", "label": "NIFTY", "under": "NIFTY", "kind": "INDEX", "fyers": "S", "dhan_seg": None, "dhan_id": None}]
            fexp = (meta.get("fut") or [None])[0]
            inst.append({"i": 1, "key": "FUT", "label": "fut", "under": "NIFTY", "kind": "FUT", "expiry": fexp, "fyers": "F", "dhan_seg": None,
                         "dhan_id": None})
            src = {0: ("spot", None), 1: ("fut", None)}
            for e in meta["opt"]:
                strikes, ch = mk.chain(di, e)
                for j, k in enumerate(strikes):
                    for cp in (0, 1):
                        i = len(inst)
                        inst.append({"i": i, "key": f"O{i}", "label": f"{e} {k} {cp}", "under": "NIFTY", "kind": "OPT", "expiry": e,
                                     "strike": float(k), "cp": "CE" if cp == 0 else "PE", "fyers": f"O{i}", "dhan_seg": None, "dhan_id": None})
                        src[i] = ("opt", (ch, j, cp))
            hub = Hub(inst)
            deps = {}
            for k, at in enumerate(("59", "00", "01")):
                row = {"id": 900 + k, "strategy": strat, "lot_mult": 1, "updated_at": None, "settings": {"entry_at": at}}
                d = paper.Deployment(row, hub, c, today=D)
                d.monthly = {e: bool(meta["opt"][e]["monthly"]) for e in meta["opt"]}
                d.fut_exp, d.lots = fexp, lots
                d.fresh = lambda t: True                          # (a replay: the prices are "live" by construction)
                deps[at] = d
            check(all(d.why is None for d in deps.values()), f"{strat['name']} {D}: built, {len(inst)} instruments")
            start = datetime.combine(D, datetime.min.time(), IST) + timedelta(minutes=555)
            cum, log = {}, {at: {} for at in deps}                # log[at][event] = (minute, phase)

            low = 59.5 if strat["name"] == "REPLAY RE-ENTRY" else 30

            def ticks(u, m0, secs):
                for i, (kind, extra) in src.items():
                    if kind == "spot":
                        o, h, lo, cl, v = mk.spot[di, u, :5]
                        oi = np.nan
                    elif kind == "fut":
                        o, h, lo, cl, v, oi = mk.fut[0, di, u]
                    else:
                        ch, j, cp = extra
                        o, h, lo, cl, v, oi = ch[j, cp, u]
                    if np.isnan(cl):
                        continue
                    if 1 in secs:
                        cum[i] = cum.get(i, 0.0) + (0.0 if np.isnan(v) else float(v))
                    near = min(max(float(cl) * (1 + (3e-4 if u % 2 else -3e-4)), float(lo)), float(h))
                    for sec, p in ((1, o), (15, h), (low, lo), (58, near), (59.6, cl)):
                        if sec in secs:
                            hub.put(0, i, m0 + sec, m0 + sec, float(p), cum[i], float(oi))
                hub.flush()

            late_peek = 0
            for u in range(N - 1):
                m0 = int((start + timedelta(minutes=u)).timestamp())
                ticks(u, m0, (1, 15, 30, 58))                      # the running candle at :59: open, high, low, a price near (not at) its close
                st, rows = deps["59"].peek(u)                      # xx:59
                if st is not None:
                    deps["59"].pins_rows = getattr(deps["59"], "pins_rows", []) + rows
                    for e in st["new"]:
                        log["59"][tuple(e)] = (u, "peek")
                else:
                    late_peek += 1
                ticks(u, m0, (59.5, 59.6))                              # the minute's last price after the :59 decision
                hub.minute(m0 + 60.05)                             # :00 — minute u closed
                for at in ("59", "00", "01"):
                    st = deps[at].step(u, defer_in=(at == "01"))
                    for kd, x in st.get("rows") or []:             # a stop / target touched inside the minute: told at once by the watcher
                        if kd == "paper_out":
                            log[at][tuple(x["e"])] = (u, "tick")
                    for e in st.get("new") or []:
                        log[at][tuple(e)] = (u, "close")
                st = deps["01"].step(u)                            # :01 — its entries
                for e in st.get("new") or []:
                    log["01"].setdefault(tuple(e), (u, "late"))
            full = engine.events(engine.minute_run(s_full, mk, deps["00"].lot).run())
            name = strat["name"]
            kf, k0 = {paper.ekey(e) for e in full}, {paper.ekey(e) for e in log["00"]}   # identity (a clock-made fill's price is fixed a minute later)
            check(kf == k0, f"{name}: '00' = the full-day backtest ({len(full)} decisions)",
                  f"only backtest {sorted(kf - k0)[:2]} only live {sorted(k0 - kf)[:2]}")
            check(set(log["01"]) == set(log["00"]), f"{name}: '01' = '00' decision for decision")
            check(all(p == "late" for e, (u, p) in log["01"].items() if e[0] == "in"),
                  f"{name}: '01' entries only at :01", str([(e, p) for e, (u, p) in log["01"].items() if e[0] == "in" and p != "late"][:2]))
            check(all(p in ("close", "tick") for e, (u, p) in log["01"].items() if e[0] == "out"), f"{name}: '01' exits at :00")
            ins59 = {e: v for e, v in log["59"].items() if e[0] == "in"}
            again = {(tr["no"], k) for tr in deps["59"].last_run._trs.values() for k, L in enumerate(tr["legs"]) if L.get("re")}      # (a re-entry comes at :00)
            check(bool(ins59) and all(p == ("close" if (e[1], e[2]) in again else "peek") for e, (u, p) in ins59.items()), f"{name}: '59' every entry at :59 ({len(ins59)})",
                  str([(e, p) for e, (u, p) in ins59.items() if p != "peek"][:2]))
            check(all(p in ("close", "tick") for e, (u, p) in log["59"].items() if e[0] == "out"), f"{name}: '59' exits only at :00")
            check(all(u == e[3] - 1 for e, (u, p) in ins59.items()), f"{name}: '59' every entry decided on the minute before it is due")
            d59 = deps["59"]
            mk59 = d59.market(N - 2)
            run, trades = d59._run(N - 2, mk59)[:2]
            met += len(d59.order)
            places = [(e[1], e[2]) for e in ins59]
            check(len(places) == len(set(places)), f"{name} {D}: '59' no leg entered twice", str(sorted(x for x in places if places.count(x) > 1)[:3]))
            last = engine.events(trades)
            check({paper.ekey(e) for e in last} == {paper.ekey(e) for e in log["59"]},
                  f"{name}: '59' the day's run with its :59 decisions = everything it logged ({len(last)} vs {len(log['59'])})")
            check(late_peek == 0, f"{name}: the :59 step ran every minute", str(late_peek))
            if name == "REPLAY CLOCK":
                em = lambda lg: sorted(e[3] for e in lg if e[0] == "in")       # noqa: E731
                check(em(log["59"]) == em(log["00"]) == em(log["01"]) and len(em(log["00"])) >= 1,
                      f"{name}: the time-of-day entries on the same minutes for 59 / 00 / 01", str(em(log["59"])))
            else:
                diff = len(set(log["59"]) ^ set(log["00"]))
                print(f"   {name}: '59' and '00' differ on {diff} decisions (the running candle at :59 is not the finished one)")
            print(f"   ({time.time() - t0:.0f} s)", flush=True)
        check(met > 0, f"a re-entry in the last second beside a leg sent at :59 did come: {met} trades")


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
    print("ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
    sys.exit(1 if FAIL else 0)
