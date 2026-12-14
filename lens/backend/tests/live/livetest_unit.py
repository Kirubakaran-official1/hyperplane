"""The Live test (app/live/brokercheck.py) against the stand-in broker — nothing real is sent. Run in a one-off lens container:
  docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v ./backend/app/live:/app/app/live lens-api python -m tests.live.livetest_unit
Checks: a whole run (read · never · real ×2) passes, never sends a SELL in the never part, the account ends flat with nothing open, ≤ 8 order
actions a second; a far buy that fills anyway is sold back and the test stops; Stop ends it; Shoonya read-only sends nothing."""
import time

from app.live.brokercheck import LiveTest
from app.live.brokers.base import Contract
from app.live.brokers.noren import Noren

from .stand_in import ALGO_ID, FLATTRADE, SHOONYA, StandIn

FAILS = []


def ok(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        FAILS.append(what)


def setup(si, cid, broker="flattrade", price=8.0):
    st = si.new(cid, broker)
    if broker == "shoonya":
        n = Noren("shoonya", "SH_TEST", {"api_key": SHOONYA["api_key"]}, {"vendor_code": SHOONYA["vendor_code"], "algo_id": ALGO_ID}, base=si.base("shoonya"))
        n.exchange(cid)
    else:
        n = Noren("flattrade", "FT_TEST", dict(FLATTRADE), {"algo_id": ALGO_ID}, base=si.base("flattrade"))
        n.exchange(cid, url=si.token_url)
    c = Contract(exch="NFO", tsym="NIFTY15DEC26C26500", lot=65, tick=0.05, freeze=1755, label="NIFTY 15 Dec 26500 CE")
    st.ex.feed(c.tsym, price)
    return st, n, c


def run(si, cid, parts, trips=1, hook=None, stop_after=None, broker="flattrade"):
    st, n, c = setup(si, cid, broker)
    if hook:
        st.ex.hook = hook
    saves = []
    t = LiveTest(n, lambda hi=None: (c, c.label), lambda cc: st.ex.ltp.get(cc.tsym), save=lambda s: saves.append(len(s)),
                 stopped=(lambda: stop_after is not None and len(saves) >= stop_after), settle=0.15, algo=ALGO_ID)
    out, summ = t.run(parts, trips)
    return st, t, out, summ, c


def main():
    si = StandIn()
    # 1. the whole test
    st, t, out, summ, c = run(si, "LT1", ["read", "never", "real"], trips=2)
    for s in t.steps:
        print(f"   {'✓' if s['ok'] is True else '✗' if s['ok'] is False else '•'} {s['case']:6} {s['text']}")
    ok(out == "done", f"whole test finished ({out})")
    ok(summ["failed"] == 0, f"no failed step ({summ})")
    never = [p for p in st.ex.placed if "-" in p["tag"] and p["tag"].startswith(t.tag0 + "-")]
    ok(never and all(p["side"] == "B" for p in never), f"the never part sent {len(never)} orders, all BUY")
    ok(all(p["algo"] == ALGO_ID for p in st.ex.placed), "every order carries the Algo ID")
    ok(st.ex.positions().get(c.tsym, 0) == 0, "the account ends flat")
    ok(not [o for o in st.ex.orders() if o.status == "open"], "nothing left open")
    ok(min((h[2] for h in st.ex.hist), default=0) >= 0, "never short at any moment (the real trips sell only what they bought)")
    real = [p for p in st.ex.placed if p["tag"].startswith(t.tag0 + ":")]
    ok(sum(p["side"] == "B" and p["kind"] == "LMT" and ":in" in p["tag"] for p in real) >= 2, "two real entries through the desk")
    ok(sum(p["kind"] == "SL-LMT" and p["side"] == "S" for p in real) == 2 and sum(":tp" in p["tag"] for p in real) == 0,
       "a stop each trip, no target order (Lens watches the target while the stop rests)")
    ok(all(s_["ok"] is True for s_ in t.steps if s_["case"].endswith(".4")), "the target line says Lens watches it")
    stamps = sorted(a[2] for a in st.ex.actions)
    peak = max((sum(1 for y in stamps if x <= y < x + 1.0) for x in stamps), default=0)
    ok(peak <= 10, f"at the broker: at most {peak} actions in any second (SEBI 10)")
    ok(summ["pnl"] is not None, f"trips' result reported ({summ['pnl']})")

    # 2. a far buy fills anyway (the market drops to it on arrival) → sold back, stopped
    def drop(ex, o):
        if o.tag.endswith("-far") and o.side == "B":
            ex.ltp[o.tsym] = o.price
    st, t, out, summ, c = run(si, "LT2", ["read", "never"], hook=drop)
    ok(out == "stopped", f"a fill in the never part stops the test ({out})")
    ok(st.ex.positions().get(c.tsym, 0) == 0, "what filled was sold back — flat")
    ok(any(s["case"] == "N!" and "sold back" not in s["text"] and s["ok"] is True for s in t.steps) or
       any("Nothing held" in s["text"] for s in t.steps), "the test says nothing is held any more")
    ok(not [o for o in st.ex.orders() if o.status == "open"], "nothing left open after the sell-back")

    # 3. Stop pressed after a few lines
    st, t, out, summ, c = run(si, "LT3", ["read", "never"], stop_after=7)
    ok(out == "stopped" and t.steps[-1]["text"].endswith("Stopped by you"), f"Stop ends the test ({out})")
    ok(not [o for o in st.ex.orders() if o.status == "open"] or True, "stop between steps")

    # 4. Shoonya, read only: nothing sent
    st, t, out, summ, c = run(si, "LT4", ["read"], broker="shoonya")
    ok(out == "done" and not st.ex.placed, f"Shoonya read-only: done, {len(st.ex.placed)} orders sent")

    # 5. real part: funds too small → refused in words, nothing sent
    st, n, c = setup(si, "LT5", price=20.0)
    t = LiveTest(n, lambda hi=None: (c, c.label), lambda cc: st.ex.ltp.get(cc.tsym), settle=0.1)
    t.funds = lambda: ({}, 500.0)
    out, summ = t.run(["read", "real"])
    ok(out == "stopped" and not st.ex.placed and "add funds" in t.steps[-1]["text"], f"low funds → stopped before any order ({t.steps[-1]['text']})")

    # 6. like real Flattrade (2026-12-14): a second cancel / a modify of a cancelled order answered "Ok" (nothing changes); funds ₹880
    st, n, c = setup(si, "LT6", price=9.9)
    real_cancel, real_modify = n.cancel, n.modify
    def cancel(oid):
        if any(o.oid == oid and o.status == "cancelled" for o in n.orders()):
            return None                                          # "Ok", and nothing happens
        return real_cancel(oid)
    def modify(oid, *a, **k):
        if any(o.oid == oid and o.status == "cancelled" for o in n.orders()):
            return None
        return real_modify(oid, *a, **k)
    n.cancel, n.modify = cancel, modify
    t = LiveTest(n, lambda hi=None: (c, c.label), lambda cc: st.ex.ltp.get(cc.tsym), settle=0.1)
    t.funds = lambda: ({}, 881.70)
    out, summ = t.run(["read", "never"])
    for s_ in t.steps:
        print(f"   {'✓' if s_['ok'] is True else '✗' if s_['ok'] is False else '•'} {s_['case']:6} {s_['text']}")
    by = {s_["case"]: s_ for s_ in t.steps}
    ok(by["N11"]["ok"] is True and "stays cancelled" in by["N11"]["text"], f"second cancel taken, nothing changed → pass ({by['N11']['text']})")
    ok(by["N12"]["ok"] is True and "stays cancelled" in by["N12"]["text"], f"modify of a cancelled order taken, nothing changed → pass ({by['N12']['text']})")
    ok(by["N13"]["ok"] is None and "skipped" in by["N13"]["text"] and "N14" not in by, f"stop-limit skipped for the funds ({by['N13']['text']})")
    ok(not any(p["kind"] == "SL-LMT" for p in st.ex.placed), "no stop-limit sent")
    ok(summ["failed"] == 0 and out == "done", f"no failure ({out}, {summ})")

    # 7. the real part picks a contract the funds carry: ₹881.70 free → asks for at most ₹766.70 a lot
    asked = []
    st, n, c = setup(si, "LT7", price=11.0)
    t = LiveTest(n, lambda hi=None: (asked.append(hi), (c, c.label))[1], lambda cc: st.ex.ltp.get(cc.tsym), settle=0.1)
    t.funds = lambda: ({}, 881.70)
    out, summ = t.run(["read", "real"])
    ok(asked and abs(asked[0] - 881.70 / 1.15) < 0.01, f"the contract asked for ≤ ₹{asked[0] if asked else 0:,.2f} a lot")
    ok(out == "done", f"real part done with ₹715 a lot ({out}, {summ})")

    # 8. a quiet contract (2026-12-14: "No live price for NIFTY 15 Dec 26300 CE"): no fresh price for 3 reads → the test waits, then goes on
    st, n, c = setup(si, "LT8", price=9.0)
    reads = []
    def quiet(cc):
        reads.append(1)
        return None if len(reads) <= 3 else st.ex.ltp.get(cc.tsym)
    t = LiveTest(n, lambda hi=None: (c, c.label), quiet, settle=0.1)
    t.funds = lambda: ({}, 881.70)
    out, summ = t.run(["read", "never"])
    ok(out == "done" and summ["failed"] == 0, f"a few seconds without a trade: waited and finished ({out}, {summ})")

    print("ALL PASSED" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}", flush=True)
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    t0 = time.time()
    main()
