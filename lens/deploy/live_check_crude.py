"""Adds "LIVE CHECK - Crude oil, 1 trade a day" to the owner's Lens account and runs its backtest (2026-12-14, owner: "I hit the kill switch
only for the NSE F&O — create one more live run for the crude oil to test now, with the per day 1 trade condition").

Run on the server (once):  cd ~/hyperplane/lens && docker compose exec -T lens-api python - < deploy/live_check_crude.py

The quant (MCX, BUY only, one round trip a day — every exit path of one leg):
  - Crude Oil Mini (CRUDEOILM, 10 barrels a lot)
  - entry: always true → the trade starts the minute after you deploy (a mid-session deployment starts from its own minute); 09:05 – 23:15
  - ONE trade a day (max_trades_per_day 1), no re-entry
  - 1 lot of the near-expiry CALL 2 strikes out of the money (₹100 above the price). Live Lens streams crude options only 5 strikes
    either side of the money, so a pick by premium (e.g. "at or below ₹60" = 7 – 21 strikes out in December 2026) would find nothing
    live. Cost (backtest, Dec 2026 contract): ₹264 a barrel 15 days before the expiry → ₹121 six days before (₹2,640 → ₹1,210 a lot);
    less in the expiry's last days; the next month's contract costs ~₹250 – 300 again (₹2,500 – 3,000 a lot)
  - stop loss 10 % (rests at the broker as soon as the entry fills), target 10 % (watched by Lens), trailing X 5 / Y 3 (the stop order moved)
  - Exit when: 6 minutes after the entry (Lens's own exit) · day stop loss ₹300
Deploy it from its result page: Paper first if you like, then Live on Flattrade (1×). Stop the deployment after the trip.
DRY=1 (docker compose exec -T -e DRY=1 …) checks it and adds nothing.
"""
import json
import os

from app.db import pool
from app.engine.strategy import normalize
from app import main as M
from app import fyers as fy

pct = lambda v: {"unit": "pct", "value": v}
when = lambda term: {"terms": [term], "joins": []}


def make(idx):
    return {
        "name": "LIVE CHECK - Crude oil, 1 trade a day", "index": idx, "from": "2026-12-01", "to": "2026-12-11",
        "indicators": [{"id": "c1", "type": "candle", "source": "spot", "tf": 1}],
        "cases": [{
            "name": "Case 1",
            "entry": when({"left": {"ind": "c1", "out": "close"}, "op": "above", "right": {"num": 0}}),
            "exit": when({"left": {"leg": 1, "field": "since_entry"}, "op": "at_or_above", "right": {"num": 6}}),
            "legs": [{"segment": "option", "expiry": "current_month", "cp": "CE", "strike": {"by": "otm", "n": 2},
                      "lots": 1, "action": "buy", "sl": pct(10), "tp": pct(10), "trail": {"x": 5, "y": 3}}],
        }],
        "options": {"start": "09:05", "end": "23:15", "max_trades_per_day": 1, "daily": {"sl": 300}},
    }


pool.open()
with pool.connection() as c:
    fy.load_scripts(c, 0)                                         # the commodities into the script list
    # the owner: who holds the other LIVE CHECK quants, else the Flattrade account, else the live deployments (the server's Flattrade
    # account was removed after the 14 Dec incident)
    users = [r["user_id"] for r in c.execute("SELECT DISTINCT user_id FROM lens_quants WHERE name LIKE 'LIVE CHECK -%%'").fetchall()] \
        or [r["user_id"] for r in c.execute("SELECT DISTINCT user_id FROM live_accounts WHERE broker = 'flattrade'").fetchall()] \
        or [r["user_id"] for r in c.execute("SELECT DISTINCT user_id FROM live_deployments WHERE mode = 'live'").fetchall()]
    if len(users) != 1:
        raise SystemExit(f"Expected one Lens account with the LIVE CHECK quants, a Flattrade account or a live deployment, found {len(users)} — nothing added")
    u = c.execute("SELECT * FROM lens_users WHERE id = %s", (users[0],)).fetchone()
    f = c.execute("SELECT id FROM lens_folders WHERE user_id = %s AND name = 'LIVE CHECK'", (u["id"],)).fetchone() \
        or c.execute("INSERT INTO lens_folders (user_id, name) VALUES (%s, 'LIVE CHECK') RETURNING id", (u["id"],)).fetchone()
    old = c.execute("SELECT id, last_run_id FROM lens_quants WHERE user_id = %s AND name = %s", (u["id"], "LIVE CHECK - Crude oil, 1 trade a day")).fetchone()
    if old:
        raise SystemExit(f"Already there: Q{old['id']} (its backtest: run {old['last_run_id']}) — nothing added")
    q = None
    for idx in ("CRUDEOILM",):
        cand = make(idx)
        try:
            w = M.date_window(normalize(cand))
        except Exception as e:                                    # noqa: BLE001 — no near-expiry options stored for it: the next one
            print(f"{idx}: {e}")
            continue
        if not w:
            print(f"{idx}: no backtest data stored")
            continue
        days = [d for d in M._blocks.trading_days(idx) if w[0] <= d <= w[1]]
        if len(days) < 3:
            print(f"{idx}: only {len(days)} days of data")
            continue
        cand["from"], cand["to"] = days[max(0, len(days) - 8)], days[-1]
        q = cand
        break
    if q is None:
        raise SystemExit("Crude Oil Mini has no backtest data with near-expiry options stored — load it in the data console first")
    M._check_strategy(q)
    if os.environ.get("DRY"):                                     # docker compose exec -T -e DRY=1 …: check only, nothing added
        print(f"DRY: would add {q['name']} · {q['index']} · {q['from']} → {q['to']} for {u['email'][:2]}…")
        raise SystemExit(0)
    row = c.execute("INSERT INTO lens_quants (user_id, folder_id, name, strategy) VALUES (%s, %s, %s, %s) RETURNING *",
                    (u["id"], f["id"], q["name"], json.dumps(q))).fetchone()
    rid = M._start_run(c, u, row)[0]
    print(f"Added: Q{row['id']} {q['name']} · {q['index']} · call 2 strikes out of the money · backtest {q['from']} → "
          f"{q['to']} queued (run {rid}) · folder LIVE CHECK")
