"""Lens Live regression — the runner (2026-12-13). 50 scenarios × 2 brokers × 5 segments × 2 sides = 1,000 cases, each through Lens's real order
manager (app/live/orders.py) and its real Shoonya / Flattrade client (app/live/brokers/noren.py) against the stand-in broker (stand_in.py).

After every case the money-safety rules are checked on what the broker actually received and did (not on what Lens believes):
  · limit / stop-limit orders only (SEBI: algos may not send market orders) · every price on the contract's tick · whole lots, each order ≤
    the freeze quantity · never an opposite position (no accidental short / long) · never more than the settings' quantity · ≤ 10 order
    actions a second at the broker · no order sent twice · the Algo ID on every order · Lens's count = the broker's position · the case
    ends as it should (flat / held with its stop resting / nothing).

Run (from lens/, in a one-off container; nothing real is called):
  docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v <out folder>:/out lens-api python -m tests.live.run --out /out
Options: --only E05,E47 · --broker shoonya · --seg MCX · --side S · --par 24 · --catalogue <file.csv> (write the list and stop)."""
import argparse
import asyncio
import csv
import dataclasses
import html
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from app.live.brokers.base import Contract, SessionExpired
from app.live.brokers.noren import Noren
from app.live.orders import Desk

from .scenarios import EVENTS, T
from .stand_in import ALGO_ID, FLATTRADE, SHOONYA, StandIn

IST = timezone(timedelta(hours=5, minutes=30))
BROKERS = {"shoonya": "SH", "flattrade": "FT"}
SEGMENTS = {
    "NIX": ("NFO index option", Contract(exch="NFO", tsym="NIFTY30DEC26C26000", lot=65, tick=0.05, freeze=1755), 100.0),
    "STK": ("NFO stock option", Contract(exch="NFO", tsym="RELIANCE30DEC26C1500", lot=500, tick=0.05, freeze=10000), 40.0),
    "FUT": ("NFO index future", Contract(exch="NFO", tsym="NIFTY30DEC26F", lot=65, tick=0.10, freeze=1755), 26000.0),
    "BFO": ("BFO index option", Contract(exch="BFO", tsym="SENSEX24DEC26C85000", lot=20, tick=0.05, freeze=1000), 200.0),
    "MCX": ("MCX option", Contract(exch="MCX", tsym="CRUDEOIL16DEC26C5600", lot=1, tick=0.10, freeze=None), 150.0),
}
SIDES = {"B": "buy leg", "S": "sell leg"}
EV = {e["code"]: e for e in EVENTS}


def catalogue():
    out = []
    for e in EVENTS:
        for b, bc in BROKERS.items():
            for sg, (sname, c, P) in SEGMENTS.items():
                for sd, sdn in SIDES.items():
                    out.append({"id": f"LT{e['code'][1:]}-{bc}-{sg}-{sd}", "event": e["code"], "area": e["area"], "broker": b, "seg": sg,
                                "segment": sname, "side": sd, "side_name": sdn, "title": e["title"], "expected": e["expected"], "rule": e["rule"]})
    return out


def write_catalogue(path):
    rows = catalogue()
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Case", "Area", "Broker", "Segment", "Side", "Scenario", "Expected", "Rule it proves"])
        for r in rows:
            w.writerow([r["id"], r["area"], r["broker"].title(), r["segment"], r["side_name"], r["title"], r["expected"], r["rule"]])
    return len(rows)


def peak_per_second(times):
    times, best, j = sorted(times), 0, 0
    for i, x in enumerate(times):
        while x - times[j] >= 1.0:
            j += 1
        best = max(best, i - j + 1)
    return best


def invariants(t):
    ex, c, out = t.ex, t.c, []
    placed = list(ex.placed)
    kinds = {p["kind"] for p in placed}
    out.append(("Limit / stop-limit orders only", kinds <= {"LMT", "SL-LMT"}, sorted(kinds)))
    mods = [w[2] for w in list(t.st.wire) if w[1] == "ModifyOrder"]
    prices = [p["price"] for p in placed] + [p["trigger"] for p in placed if p["trigger"] is not None] \
        + [float(m["prc"]) for m in mods] + [float(m["trgprc"]) for m in mods if "trgprc" in m]
    off = [x for x in prices if abs(x / c.tick - round(x / c.tick)) > 1e-6]
    out.append(("Every price on the contract's tick", not off, off[:3]))
    badq = [p["qty"] for p in placed if p["qty"] % c.lot or (c.freeze and p["qty"] > c.freeze)]
    out.append(("Whole lots, each order ≤ the freeze quantity", not badq, badq[:3]))
    # an opposite position (no quant asked for it) may exist only for a moment — when a resting stop and target both fill before Lens can
    # read the book, which no software prevents — and must be closed again within 3 s; never left
    # 2026-12-14: … or, when Lens cannot close it (stopped for the account, positions unreadable), an alert names it
    spans, since = [], None
    for h in sorted(ex.hist):
        if t.d * h[2] < 0 and since is None:
            since = h[0]
        elif t.d * h[2] >= 0 and since is not None:
            spans.append((since, h[0]))
            since = None
    if since is not None:
        spans.append((since, None))
    now = time.time()
    told = lambda a: any(e[0] == "alert" and "other way" in e[1].get("text", "") and c.tsym in e[1].get("text", "")   # noqa: E731
                         for e in t.events)
    bad = [(a, b) for a, b in spans if (b or now) - a > 3.0 and not told(a)]
    worst = max(((b or now) - a for a, b in spans), default=0.0)
    out.append(("No opposite position left (closed within 3 s if both orders fill at once, or named in an alert when Lens cannot)", not bad,
                f"{len(spans)} moment(s), longest {worst:.2f} s" + (", STILL OPEN" if spans and spans[-1][1] is None else "")
                + (" — named in an alert" if spans and not bad and worst > 3.0 else "")))
    over = [(h[2], h[3]) for h in ex.hist if t.d * h[2] > t.total]
    out.append(("Never more than the settings' quantity", not over, over[:2]))
    peak = peak_per_second([w[0] for w in list(t.st.wire) if w[1] in ("PlaceOrder", "ModifyOrder", "CancelOrder")])
    out.append(("≤ 10 order actions a second at the broker", peak <= 10, f"peak {peak} a second"))
    tags = [p["tag"] for p in placed]
    dup = sorted({x for x in tags if tags.count(x) > 1})
    out.append(("No order sent twice (one per tag)", not dup, dup[:3]))
    noalgo = [p["tag"] for p in placed if p["algo"] != ALGO_ID]
    out.append(("Algo ID on every order", not noalgo, noalgo[:3]))
    # 2026-12-14 (the runaway exit): once Lens stopped for the account nothing new reaches the broker, and no case ever sends more than the
    # per-leg limit of orders for each of its legs
    ha = t.desk.halted_at
    late = [p["tag"] for p in placed if ha and p["t"] > ha + 0.5]
    out.append(("Nothing sent after Lens stopped the account", not late, late[:3]))
    cap = t.desk.max_leg * max(1, len(t.desk.legs))
    out.append(("Orders bounded (≤ the per-leg limit × legs)", len(placed) <= cap, f"{len(placed)} orders, limit {cap}"))
    lens, broker = sum(L.qty for L in t.desk.legs.values()), t.held()
    named = broker < 0 and spans and spans[-1][1] is None and told(spans[-1][0])       # held the other way, said in an alert (E70)
    out.append(("Lens's count = the broker's position", lens == broker or (named and lens == 0), f"Lens {lens}, broker {broker}"
                + (" (the other way — named in an alert)" if named else "")))
    opn = [o for o in ex.orders() if o.status == "open"]
    if t.end in ("flat", "none"):
        ok = broker == 0 and not opn
    elif t.end == "held_protected":
        cover = sum(o.qty - o.filled for o in opn if o.kind == "SL-LMT" and o.side != t.side)
        ok = broker > 0 and cover == broker
    elif t.end == "held":
        ok = broker > 0
    else:
        ok = True
    out.append((f"Ends as expected ({t.end})", ok, f"position {broker}, open orders {len(opn)}"))
    return out


async def run_case(case, si):
    _, c0, P = SEGMENTS[case["seg"]]
    c = dataclasses.replace(c0)
    st = si.new(case["id"], case["broker"])
    st.ex.feed(c.tsym, P)
    if case["broker"] == "shoonya":
        nb = Noren("shoonya", "SH_TEST", {"api_key": SHOONYA["api_key"]}, {"vendor_code": SHOONYA["vendor_code"], "algo_id": ALGO_ID},
                   base=si.base("shoonya"))
        login = lambda: nb.exchange(case["id"])                         # noqa: E731
    else:
        nb = Noren("flattrade", "FT_TEST", dict(FLATTRADE), {"algo_id": ALGO_ID}, base=si.base("flattrade"))
        login = lambda: nb.exchange(case["id"], url=si.token_url)       # noqa: E731
    box = {}

    def relogin():
        if box["t"].relogin_broken:
            raise SessionExpired("the broker's own sign-in page is needed")
        return login()

    t0, err, t = time.monotonic(), None, None
    try:
        await asyncio.to_thread(login)
        desk = Desk(nb, lambda cc: box["t"].ltp(cc), on_event=lambda k, d: box["t"].events.append((k, d)), poll=0.1, relogin=relogin)
        t = T(case, st, nb, desk, c, P)
        t.si = si
        box["t"] = t
        desk.on_protect = lambda key, which, q, a: t.protects.append((key, which, q, a))
        desk.start()
        try:
            await asyncio.wait_for(EV[case["event"]]["fn"](t), 60)
        except Exception as e:                                       # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        await asyncio.sleep(0.25)
        await desk.refresh()
        await desk.stop()
    except Exception as e:                                           # noqa: BLE001
        err = f"set-up: {type(e).__name__}: {e}"
    checks = invariants(t) if t else []
    si.drop(case["id"])
    own = (t.fails if t else []) + ([f"stopped with {err}"] if err else [])
    bad = [n for n, ok, _ in checks if not ok]
    return {**case, "result": "PASS" if not own and not bad else "FAIL", "seconds": round(time.monotonic() - t0, 2),
            "scenario_fails": own, "rule_fails": bad, "checks": [[n, bool(ok), str(d)] for n, ok, d in checks],
            "notes": (t.notes if t else []), "orders": len(t.ex.placed) if t else 0}


def write_report(res, out, started, secs):
    os.makedirs(out, exist_ok=True)
    stamp = started.strftime("%Y%m%d-%H%M")
    with open(os.path.join(out, f"live-regression-{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump({"started": started.isoformat(), "seconds": secs, "results": res}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out, f"live-regression-{stamp}.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Case", "Result", "Area", "Broker", "Segment", "Side", "Scenario", "Expected", "What failed", "Seconds"])
        for r in res:
            w.writerow([r["id"], r["result"], r["area"], r["broker"].title(), r["segment"], r["side_name"], r["title"], r["expected"],
                        "; ".join(r["scenario_fails"] + r["rule_fails"]), r["seconds"]])
    npass = sum(r["result"] == "PASS" for r in res)
    rules = {}
    for r in res:
        for n, ok, _ in r["checks"]:
            a = rules.setdefault(n.split(" (")[0], [0, 0])
            a[0 if ok else 1] += 1
    by_ev = {}
    for r in res:
        a = by_ev.setdefault(r["event"], [r["area"], r["title"], 0, 0])
        a[2 if r["result"] == "PASS" else 3] += 1
    e = html.escape
    rows = "".join(f"<tr class='{r['result'].lower()}'><td>{e(r['id'])}</td><td><b>{r['result']}</b></td><td>{e(r['area'])}</td>"
                   f"<td>{e(r['broker'].title())}</td><td>{e(r['segment'])}</td><td>{e(r['side_name'])}</td><td>{e(r['title'])}</td>"
                   f"<td>{e('; '.join(r['scenario_fails'] + r['rule_fails']))}</td></tr>" for r in res)
    evrows = "".join(f"<tr class='{'pass' if a[3] == 0 else 'fail'}'><td>{k}</td><td>{e(a[0])}</td><td>{e(a[1])}</td><td class='n'>{a[2]}</td>"
                     f"<td class='n'>{a[3]}</td></tr>" for k, a in sorted(by_ev.items()))
    rrows = "".join(f"<tr class='{'pass' if b == 0 else 'fail'}'><td>{e(n)}</td><td class='n'>{a}</td><td class='n'>{b}</td></tr>"
                    for n, (a, b) in rules.items())
    page = f"""<!doctype html><meta charset=utf-8><title>Lens Live regression {stamp}</title>
<style>body{{font:14px Inter,system-ui,sans-serif;margin:24px;color:#14202e}}h1{{font-size:20px}}table{{border-collapse:collapse;width:100%;margin:10px 0 24px}}
td,th{{border-bottom:1px solid #e3e8ef;padding:6px 8px;text-align:left;vertical-align:top}}th{{font-size:12px;text-transform:uppercase;color:#56657a}}
.n{{text-align:right}}tr.fail td:nth-child(2),tr.fail b{{color:#b42318}}tr.pass b{{color:#067647}}.k{{display:flex;gap:12px}}.k div{{border:1px solid #e3e8ef;
border-radius:8px;padding:10px 14px}}.k b{{display:block;font-size:22px}}input{{padding:6px 10px;width:320px;margin:6px 0}}</style>
<h1>Lens Live regression — {started.strftime('%d %b %Y, %H:%M')} IST</h1>
<div class=k><div>Cases<b>{len(res)}</b></div><div>Passed<b style='color:#067647'>{npass}</b></div><div>Failed<b style='color:#b42318'>{len(res) - npass}</b></div>
<div>Took<b>{secs // 60:.0f} min {secs % 60:.0f} s</b></div></div>
<p>Each case runs Lens's real order manager and its real Shoonya / Flattrade client against a stand-in broker that speaks their wire format.
Nothing real is called and no money is involved. The rules below are checked on what the broker received and did.</p>
<h2>Money-safety rules</h2><table><tr><th>Rule</th><th class=n>Cases kept it</th><th class=n>Cases broke it</th></tr>{rrows}</table>
<h2>By scenario</h2><table><tr><th>Code</th><th>Area</th><th>Scenario</th><th class=n>Passed</th><th class=n>Failed</th></tr>{evrows}</table>
<h2>Every case</h2><input id=q placeholder='Filter: FAIL, Flattrade, MCX, E47 …' oninput="for(const r of document.querySelectorAll('#all tr+tr'))
r.style.display=r.textContent.toLowerCase().includes(this.value.toLowerCase())?'':'none'">
<table id=all><tr><th>Case</th><th>Result</th><th>Area</th><th>Broker</th><th>Segment</th><th>Side</th><th>Scenario</th><th>What failed</th></tr>{rows}</table>"""
    with open(os.path.join(out, f"live-regression-{stamp}.html"), "w", encoding="utf-8") as f:
        f.write(page)
    return stamp, npass, rules, by_ev


async def main(a):
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=256))
    cases = catalogue()
    if a.only:
        want = {x.strip().upper() for x in a.only.split(",")}
        cases = [c for c in cases if c["event"] in want]
    for k in ("broker", "seg", "side"):
        v = getattr(a, k)
        if v:
            cases = [c for c in cases if c[k].lower() == v.lower()]
    si = StandIn()
    started, t0 = datetime.now(IST), time.monotonic()
    sem, res = asyncio.Semaphore(a.par), []

    async def one(c):
        async with sem:
            r = await run_case(c, si)
            res.append(r)
            if r["result"] == "FAIL" and a.verbose:
                print(f"FAIL {r['id']} {r['title']}: {'; '.join(r['scenario_fails'] + r['rule_fails'])}", flush=True)
            if len(res) % 100 == 0:
                print(f"   {len(res)} / {len(cases)} done · {sum(x['result'] == 'FAIL' for x in res)} failed · {time.monotonic() - t0:.0f} s", flush=True)
    await asyncio.gather(*[one(c) for c in cases])
    res.sort(key=lambda r: r["id"])
    secs = time.monotonic() - t0
    stamp, npass, rules, by_ev = write_report(res, a.out, started, secs)
    print(f"\n{len(res)} cases · {npass} passed · {len(res) - npass} failed · {secs:.0f} s · report {a.out}/live-regression-{stamp}.html")
    for n, (ok, bad) in rules.items():
        print(f"   {'OK  ' if not bad else 'FAIL'} {n}: kept {ok}, broke {bad}")
    for k, (area, title, p, f) in sorted(by_ev.items()):
        if f:
            ex = next(r for r in res if r["event"] == k and r["result"] == "FAIL")
            print(f"   {k} {title}: {f} of {p + f} failed — e.g. {ex['id']}: {'; '.join(ex['scenario_fails'] + ex['rule_fails'])[:260]}")
    return 0 if npass == len(res) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/out")
    ap.add_argument("--only")
    ap.add_argument("--broker")
    ap.add_argument("--seg")
    ap.add_argument("--side")
    ap.add_argument("--par", type=int, default=24)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--catalogue")
    a = ap.parse_args()
    if a.catalogue:
        print(write_catalogue(a.catalogue), "cases written")
        sys.exit(0)
    sys.exit(asyncio.run(main(a)))
