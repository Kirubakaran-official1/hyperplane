"""A leg keeps its place in the trade (paper.Deployment.keep_places, 2026-12-31, world case 10060152): an adjustment's leg sent at :59 and a re-entry that comes
in the same minute's last second never change places — else the same leg is ordered twice. python -m tests.live.places_unit"""
import sys
from types import SimpleNamespace as NS

from app.live import paper

F = []


def ok(c, t, x=""):
    print(("PASS " if c else "FAIL ") + t + (f" [{x}]" if not c else ""))
    c or F.append(t)


def leg(no, eg, name, **k):
    return {"no": no, "eg": eg, "name": name, "re": 0, "xg": None, "ref": ["opt", name], "entry": 1.0, **k}


ADJ = {"when": {"terms": [{"left": {"ind": "a"}, "right": {"num": 1}}]}, "actions": [{"do": "open", "no": 3, "leg": {}}]}
OWN = {"when": {"terms": [{"left": {"leg": 1, "field": "pnl_pct"}, "right": {"num": 1}}]}, "actions": [{"do": "open", "no": 4, "leg": {}}]}


def dep(peek=False, adjs=(ADJ,)):
    d = paper.Deployment.__new__(paper.Deployment)
    d.s, d.peek_on, d.pins, d.order, d.ticks = {"cases": [{"adjustments": list(adjs)}]}, peek, {"c": {}, "ref": {}}, {}, {}
    return d


mk = NS(days=[0, 1], N=375)          # today = day 1
G = 375


def go(d, legs, t):
    run, trades = NS(_trs={1: {"legs": legs}}), [{"no": 1, "legs": [dict(x) for x in legs]}]
    o = d.keep_places(run, trades, mk, t)
    return o, [x["name"] for x in run._trs[1]["legs"]], [x["name"] for x in trades[0]["legs"]]


a, b, r = leg(1, G + 5, "A"), leg(3, G + 9, "ADJ"), leg(1, G + 9, "A again", re=1)
d = dep(True)
o, x, y = go(d, [a, b], 8)
ok(o == {} and x == ["A", "ADJ"], "the :59 run: the adjustment's leg is number 2", (o, x))
d = dep()
d.pins["ref"][(9, 3)] = (["opt", "ADJ"], 1.0)
o, x, y = go(d, [a, r, b], 8)
ok(o == {1: [0, 2, 1]} and x == y == ["A", "ADJ", "A again"], "the finished candle: it stays number 2, the re-entry is number 3", (o, x, y))
o, x, _ = go(dep(True), [a, r, b], 8)
ok(x == ["A", "ADJ", "A again"], "a re-entry already in the :59 run (it may be gone at :00): the leg that is sent comes first", x)
own = leg(4, G + 9, "OWN")
o, x, _ = go(dep(True, (OWN, ADJ)), [a, own, b], 8)
ok(x == ["A", "ADJ", "OWN"], "an adjustment reading a leg's own numbers waits for :00 → after the one sent at :59", x)
o, x, _ = go(dep(), [a, r, b], 8)
ok(o == {} and x == ["A", "A again", "ADJ"], "nothing sent at :59 (entries at :00): the engine's own order", x)
c1, c2 = leg(1, -4, "old A", carried=True), leg(1, -4, "old B", carried=True, re=1)
o, x, _ = go(dep(), [c1, c2, leg(3, G + 2, "ADJ")], 4)
ok(o == {}, "a trade held over the night keeps its order", x)
# the watcher's events go to the leg they belong to
d = dep()
d.ticks = {(1, 1): [(20, 2, 5.0, 0, 0, 0)], (1, 0): [(8, 2, 4.0, 0, 0, 0)]}
seen = []


def once(t, mk_, ticks):
    seen.append(ticks)
    return [None, [], None, {1: [0, 2, 1]}]


d.run_once = once
d._run(30, mk)
ok(len(seen) == 2 and seen[-1] == {(1, 2): d.ticks[(1, 1)], (1, 0): d.ticks[(1, 0)]}, "after a restart: worked out once more with the events at the right leg", seen)
d._run(31, mk)
ok(len(seen) == 3, "and from then on in one go", len(seen))
print("ALL PASSED" if not F else f"FAILED: {F}")
sys.exit(bool(F))
