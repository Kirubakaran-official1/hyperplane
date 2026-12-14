"""Adds the two LIVE CHECK quants to the Lens account that owns the Flattrade broker account (2026-12-14, owner: "one strategy that covers
all the scenarios … both in paper and live … entry, exit quickly, legs, TP, SL, TSL").

Run on the server (once):  cd ~/hyperplane/lens && docker compose exec -T lens-api python - < deploy/live_check_quants.py

1. "LIVE CHECK - all exits" (Paper AND Live): NIFTY, the nearest weekly expiry, BUY only (fits a small account):
   - entry: always true → a trade at once, a new one the minute after the last ends; at most 5 trades a day, 09:20 – 15:10
   - leg 1 CE at or below ₹6: SL 10 % (rests at the broker), TP 10 % (watched by Lens), trailing X 5 / Y 3, re-entry once after its SL
   - leg 2 PE at or below ₹6: SL 12 %, trailing X 4 / Y 2
   - adjustment "Leg 2 up 6 % -> close it" (Lens closes a leg), adjustment "Leg 2 out -> open leg 3" (a new PE ≤ ₹6, SL 10 %, TP 10 %)
   - Exit when: 6 minutes after leg 2 opened (Lens's own exit) · trade stop loss ₹60 · day stop loss ₹300
   At most two legs open at once: ≤ 2 × 65 × ₹6 ≈ ₹780 (+1 % entry buffer). No option at or below ₹6 → no trade (nothing sent).
2. "LIVE CHECK - sell legs (paper only)": the same with SOLD legs (≤ ₹20, SL 20 %, TP 20 %, re-entry at cost) — Paper only: a sold
   option needs ~₹1 – 2 lakh margin a lot.
Backtested 1 – 11 Dec 2026 (laptop): every exit path fires — SL, TP, trailing moved and hit, re-entry, both adjustments, Exit when, trade SL."""
import json

from app.db import pool
from app.engine.strategy import normalize


def leg(cp, prem, action="buy", **kw):
    return {"segment": "option", "expiry": "current_week", "cp": cp, "strike": {"by": "premium", "premium": prem, "side": "below"},
            "lots": 1, "action": action, **kw}


def make(prem, sell=False):
    pct = lambda v: {"unit": "pct", "value": v}
    act = "sell" if sell else "buy"
    if sell:
        legs = [leg("CE", prem, act, sl=pct(20), tp=pct(20), trail={"x": 10, "y": 5}, reentry={"after": "sl", "mode": "cost", "times": 1}),
                leg("PE", prem, act, sl=pct(20), trail={"x": 8, "y": 4})]
    else:
        legs = [leg("CE", prem, act, sl=pct(10), tp=pct(10), trail={"x": 5, "y": 3}, reentry={"after": "sl", "mode": "asap", "times": 1}),
                leg("PE", prem, act, sl=pct(12), trail={"x": 4, "y": 2})]
    third = leg("PE", prem, act, sl=pct(20 if sell else 10), tp=pct(20 if sell else 10))
    when = lambda term: {"terms": [term], "joins": []}
    return {
        "name": "LIVE CHECK - sell legs (paper only)" if sell else "LIVE CHECK - all exits",
        "index": "NIFTY", "from": "2026-12-01", "to": "2026-12-11",
        "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
        "cases": [{
            "name": "Case 1",
            "entry": when({"left": {"ind": "c1", "out": "close"}, "op": "above", "right": {"num": 0}}),
            "exit": when({"left": {"leg": 2, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 6}}),
            "legs": legs,
            "targets": {"sl": {"unit": "rs", "value": 400 if sell else 60}},
            "adjustments": [
                {"name": "Leg 2 up 6 % -> close it",
                 "when": when({"left": {"leg": 2, "field": "profit_pct"}, "op": "at_or_above", "right": {"num": 6}}),
                 "actions": [{"do": "close", "leg": 2}]},
                {"name": "Leg 2 out -> open leg 3", "when": when({"left": {"leg": 2, "field": "exited"}, "op": "is_true"}),
                 "actions": [{"do": "open", "leg": third}]},
            ],
        }],
        "options": {"start": "09:20", "end": "15:10", "max_trades_per_day": 5, "daily": {"sl": 1500 if sell else 300}},
    }


pool.open()
with pool.connection() as c:
    users = [r["user_id"] for r in c.execute("SELECT DISTINCT user_id FROM live_accounts WHERE broker = 'flattrade'").fetchall()]
    if len(users) != 1:
        raise SystemExit(f"Expected one Lens account with a Flattrade broker account, found {len(users)} — nothing added")
    uid = users[0]
    f = c.execute("SELECT id FROM lens_folders WHERE user_id = %s AND name = 'LIVE CHECK'", (uid,)).fetchone() \
        or c.execute("INSERT INTO lens_folders (user_id, name) VALUES (%s, 'LIVE CHECK') RETURNING id", (uid,)).fetchone()
    for q in (make(6.0), make(20.0, sell=True)):
        normalize(q)                                              # the builder's own check
        old = c.execute("SELECT id FROM lens_quants WHERE user_id = %s AND name = %s", (uid, q["name"])).fetchone()
        if old:
            print(f"Already there: Q{old['id']} {q['name']}")
            continue
        r = c.execute("INSERT INTO lens_quants (user_id, folder_id, name, strategy) VALUES (%s, %s, %s, %s) RETURNING id",
                      (uid, f["id"], q["name"], json.dumps(q))).fetchone()
        print(f"Added: Q{r['id']} {q['name']} (folder LIVE CHECK)")
