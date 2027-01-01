"""The complete REAL test (app/live/fulltest.py) against the stand-in broker — nothing real is sent. As livetest_unit:
  … lens-api python -m tests.live.fulltest_unit [case …]"""
import random
import sys
import threading
import time
from datetime import timedelta

from app.live import fulltest as ft
from app.live.brokers.noren import Noren

from .stand_in import ALGO_ID, FLATTRADE, SHOONYA, StandIn

FAILS = []
TODAY = ft.datetime.now(ft.fy.IST).date()
ft_hours = __import__("app.live.hours", fromlist=["x"])          # the same result at any time of day: its market is open (2027-01-01)
ft_hours.in_session, ft_hours.left = (lambda mkt, now=None: True), (lambda mkt, now=None: 3600)


def ok(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


def chain(und="NIFTY"):
    nifty = und == "NIFTY"
    lot, step, spot, exch = (65, 50, 26000, "NFO") if nifty else (10, 50, 5200, "MCX")
    rows = []
    for k in range(-14, 15):
        for cp in ("CE", "PE"):
            d = k if cp == "CE" else -k
            ltp = round(max(1.0, (90 if nifty else 120) * 0.76 ** d if d > 0 else 100 - d * step) / 0.05) * 0.05
            s = spot + k * step
            rows.append({"cp": cp, "strike": float(s), "ltp": round(ltp, 2), "age": 1.0, "vol": 100, "lot": lot, "tick": 0.05, "expiry": TODAY + timedelta(days=5), "exch": exch,
                         "tsym": f"{und}05JAN27{cp[0]}{s}", "label": f"{und} 05 Jan {s} {cp}", "freeze": None})
    return rows, spot


def go(si, cid, parts, broker="flattrade", und="NIFTY", cash=200000.0, held=None, hook=None, stop_at=None, still=False, prep=None, needs=None, algo=ALGO_ID):
    st = si.new(cid, broker)
    if broker == "shoonya":
        n = Noren("shoonya", "SH_TEST", {"api_key": SHOONYA["api_key"]}, {"vendor_code": SHOONYA["vendor_code"], "algo_id": algo}, base=si.base("shoonya"))
        n.exchange(cid)
    else:
        n = Noren("flattrade", "FT_TEST", dict(FLATTRADE), {"algo_id": algo}, base=si.base("flattrade"))
        n.exchange(cid, url=si.token_url)
    rows, _spot = chain(und)
    by = {r["tsym"]: r for r in rows}
    for r in rows:
        st.ex.feed(r["tsym"], r["ltp"])
    st.cash = cash

    def need(pos):
        sold = {k: -q for k, q in pos.items() if q < 0}
        v = sum(by[k]["ltp"] * q for k, q in pos.items() if q > 0)
        for k, q in sold.items():
            cov = [c for c, x in pos.items() if x > 0 and by[c]["cp"] == by[k]["cp"]]
            v += min(abs(by[c]["strike"] - by[k]["strike"]) for c in cov) * q + 30000 if cov else 150000
        return v
    st.need = need
    pick = ft.choose(rows, und)
    if prep:
        prep(st, pick)
    if hook:
        st.ex.hook = hook
    end, r = threading.Event(), random.Random(7)

    def market():
        while not end.wait(0.2):
            for x in rows:
                if not still:
                    st.ex.feed(x["tsym"], max(0.05, round((st.ex.ltp[x["tsym"]] + r.choice([-0.05, 0, 0, 0.05])) / 0.05) * 0.05))
    th = threading.Thread(target=market, daemon=True)
    th.start()
    log = []
    t = ft.FullTest(n, {"id": 1, "broker": broker, "label": "T", "client_id": "X", "user_id": 1}, und, pick, held=held, ltp=lambda c: st.ex.ltp.get(c.tsym), save=lambda s: log.append(len(s)),
                    stopped=lambda: stop_at is not None and any(x["case"] == stop_at for x in t.steps), settle=0.2, algo=algo)
    nd = ft.needs(n, und, pick)
    t0 = time.time()
    out, summ = t.run(parts, needs or nd)
    end.set()
    th.join()
    print(f"── {cid}: {out} {({k: v for k, v in summ.items() if k != 'hold'})} · {time.time() - t0:.0f} s")
    return st, t, out, summ, nd, pick


def show(t):
    for s in t.steps:
        print(f"   {'✓' if s['ok'] is True else '✗' if s['ok'] is False else '•'} {s['case']:5} {s['text']}")


def clean(st, t, name, keep=None):
    pos = {k: v for k, v in st.ex.positions().items() if v and k != keep}
    ok(not pos, f"{name}: the account ends with nothing of the test ({pos})")
    ok(not [o for o in st.ex.orders() if o.status == "open" and o.tsym != keep], f"{name}: nothing left open")
    stamps = sorted(a[2] for a in st.ex.actions)
    peak = max((sum(1 for y in stamps if x <= y < x + 1.0) for x in stamps), default=0)
    ok(peak <= 10, f"{name}: at most {peak} order actions in any second")


def naked(st):
    """was a sold option ever held without its cover?"""
    net, bad = {}, False
    for _, tsym, pos, _how in st.ex.hist:
        net[tsym] = pos
        cp = lambda x: x.split("JAN27")[1][0]      # noqa: E731
        for k, q in net.items():
            if q < 0 and sum(v for c, v in net.items() if v > 0 and cp(c) == cp(k)) < -q:
                bad = True
    return bad


def c_buys(si):
    st, t, out, summ, nd, p = go(si, "F1", ["never", "buys"])
    show(t)
    ok(out == "done" and not summ["failed"], f"buys: passed ({summ})")
    ok(min((h[2] for h in st.ex.hist), default=0) >= 0, "buys: never short")
    ok(sum(s["case"].startswith("N") for s in t.steps) >= 20, "buys: the orders that cannot fill ran first")
    ok(any(s["case"] == "C5" for s in t.steps) and any(s["case"] == "C13" and s["ok"] for s in t.steps), "buys: every step ran")
    clean(st, t, "buys")


def c_sold(si):
    st, t, out, summ, nd, p = go(si, "F2", ["cover", "condor"])
    show(t)
    print("   needs", nd)
    ok(out == "done" and not summ["failed"], f"sold: passed ({summ})")
    ok(not naked(st), "sold: a sold leg was never without its cover")
    ok(nd["cover"]["how"] == "broker" and 30000 < nd["cover"]["need"] < nd["condor"]["need"] < 100000, "sold: the money needed comes from the broker's calculator")
    clean(st, t, "sold")


def c_hold2(si):
    c_hold(si, ["buys", "hold"])                                # (the earlier part used trade 1 too)


def c_hold(si, parts=("hold",)):
    st, t, out, summ, nd, p = go(si, "F3", parts)
    show(t)
    h = summ.get("hold")
    ok(out == "done" and h and st.ex.positions().get(h["tsym"]) == 65, "hold: 1 lot kept over the night")
    ok([o for o in st.ex.orders() if o.status == "open" and o.kind == "SL-LMT"], "hold: its stop rests")

    def next_day(st2, pick):
        st2.ex.pos[h["tsym"]] = 65
    import json
    h = json.loads(json.dumps(h))
    st, t, out, summ, nd, p = go(si, "F4", ["finish"], held=h, prep=next_day)
    show(t)
    ok(out == "done" and not summ["failed"], f"finish: passed ({summ})")
    ok(any(x["kind"] == "SL-LMT" for x in st.ex.placed), "finish: the stop was placed again")
    clean(st, t, "finish")
    st, t, out, summ, nd, p = go(si, "F5", ["finish"], held=h)
    ok(out == "stopped" and not st.ex.placed, f"finish: position gone → nothing sent ({t.steps[-1]['text']})")


def c_money(si):
    st, t, out, summ, nd, p = go(si, "F6", ["buys", "cover", "condor", "hold"], cash=150.0)
    show(t)
    ok(out == "done" and not st.ex.placed and sum("left out" in s["text"] for s in t.steps) == 4, "money: too little → every part left out, nothing sent")
    # the needs said too little money (prices moved): the broker refuses the sold leg → the bought one is sold back, never a naked sell
    st, t, out, summ, nd, p = go(si, "F7", ["cover"], prep=lambda s, p: setattr(s.ex, "margin_by", {p["ce_sold"]["tsym"]: 1}))
    show(t)
    ok(not naked(st) and summ["failed"], "money: the sold leg refused → no naked position, said as failed")
    clean(st, t, "money")


def c_stop(si):
    for at in ("C1", "C4", "C9"):
        st, t, out, summ, nd, p = go(si, f"S{at}", ["buys"], stop_at=at)
        ok(out == "stopped", f"stop at {at}: {t.steps[-1]['text']}")
        clean(st, t, f"stop at {at}")
    st, t, out, summ, nd, p = go(si, "SE1", ["condor"], stop_at="E1")
    ok(not naked(st), "stop in the four legs: never naked")
    clean(st, t, "stop at E1")


def c_mcx(si):
    st, t, out, summ, nd, p = go(si, "F8", ["buys", "cover"], broker="shoonya", und="CRUDEOILM")
    show(t)
    ok(out == "done" and not summ["failed"], f"mcx on Shoonya: passed ({summ})")
    ok(not naked(st), "mcx: never naked")
    clean(st, t, "mcx")


def c_quiet(si):
    old, ft.STOP_HIT_S = ft.STOP_HIT_S, 6
    st, t, out, summ, nd, p = go(si, "F9", ["buys"], still=True)
    ft.STOP_HIT_S = old
    ok(out == "done" and not summ["failed"], f"a market that does not move: the stop is not touched, sold the normal way ({summ})")
    clean(st, t, "quiet")


def c_net(si):
    # the broker goes away in the middle — at the 1st, 2nd … order: everything is closed when it answers again, never a naked sell, never two orders for one
    for k in range(1, 9):
        for f in ("network", "lost"):
            n = [0]

            def cut(s, _p):
                def hook(ex, o):
                    n[0] += 1
                    if n[0] == k:
                        s.fails.extend([("PlaceOrder", f), ("OrderBook", "network"), ("PositionBook", "network"), ("CancelOrder", "network")])
                s.ex.hook = hook
            st, t, out, summ, nd, p = go(si, f"N{k}{f}", ["cover"], prep=cut)
            ok(not naked(st), f"{f} after order {k}: never naked")
            clean(st, t, f"{f} after order {k}")


CASES = {"buys": c_buys, "sold": c_sold, "hold": c_hold, "hold2": c_hold2, "money": c_money, "stop": c_stop, "mcx": c_mcx, "quiet": c_quiet, "net": c_net}

if __name__ == "__main__":
    si = StandIn()
    for k in sys.argv[1:] or CASES:
        CASES[k](si)
    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}", flush=True)
    raise SystemExit(1 if FAILS else 0)
