"""Lens Live — deployments (Phase 4, 2026-12-11: Paper). A deployment = one quant (its strategy frozen when deployed) on one account — Paper
for now — with a lot multiplier. Each minute, at :59 (the owner's rule: the running minute's close = the last price now), the engine
(live/engine.py = the backtest's own code) runs on the stored history + today so far (the hub's decision bars, frozen at each :59) and the
decisions due now are taken: entries, Exit when, adjustments and targets on the minute's close.

Owner 2026-12-11: "TP, TSL and SL live, tick based". The legs' stop loss, take profit and trailing stop are watched on every tick by the
Rust watcher inside the hub (live.rs); its events are kept (live_events kind "tick") and replayed into the same engine (Run(live=…)), so the
state each minute = what really happened, and a restart loses nothing. An exit on a tick is logged the moment it fires."""
import json
import os
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import numpy as np

from .. import fyers as fy
from ..engine import market as mkt_mod
from ..engine.sim import Run
from ..engine.strategy import normalize
from ..inbox import price as _price
from . import deltaday, engine, hours
from ..vendors import NAME as VENDOR
from .hub import resting

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_deployments (
  id bigserial PRIMARY KEY, user_id bigint NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE, quant_id bigint, name text NOT NULL,
  strategy jsonb NOT NULL, mode text NOT NULL DEFAULT 'paper' CHECK (mode IN ('paper', 'live')), account_id bigint,
  lot_mult int NOT NULL DEFAULT 1 CHECK (lot_mult BETWEEN 1 AND 100), settings jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'paused', 'stopping', 'stopped', 'error')), note text NOT NULL DEFAULT '',
  hold_day date, hold_minute int,
  state jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz NOT NULL DEFAULT now(),
  stopped_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS live_deployments_user ON live_deployments (user_id, id DESC);
DROP INDEX IF EXISTS live_deployments_one;
ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS ready_at timestamptz;
-- 2026-12-17 the portfolio manager's Move to live: the deployments of one portfolio carry its id; lots up to 1,000 (orders are sliced at the freeze quantity)
ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS portfolio_id bigint;
DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'live_deployments_lot_mult_check' AND pg_get_constraintdef(oid) LIKE '%100)%') THEN
  ALTER TABLE live_deployments DROP CONSTRAINT live_deployments_lot_mult_check;
  ALTER TABLE live_deployments ADD CONSTRAINT live_deployments_lot_mult_check CHECK (lot_mult BETWEEN 1 AND 1000); END IF; END $$;
-- 2026-12-26 what a live quant holds at the broker (execute.Exec.keep): a position from an earlier day is known after a restart
ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS held jsonb NOT NULL DEFAULT '{}'::jsonb;
CREATE TABLE IF NOT EXISTS live_events (
  id bigserial PRIMARY KEY, dep_id bigint NOT NULL REFERENCES live_deployments(id) ON DELETE CASCADE, at timestamptz NOT NULL DEFAULT now(),
  day date NOT NULL, kind text NOT NULL, detail jsonb NOT NULL DEFAULT '{}'::jsonb);
CREATE INDEX IF NOT EXISTS live_events_dep ON live_events (dep_id, id DESC);
"""

# owner 2026-12-14 ("a square off button for each leg … no zombie triggers"): what the page asks the live service to do now — one row per
# request, done once by lens-live within ~2 s (commands()), its answer in words; a request not picked up in 2 minutes expires (never acted on late)
COMMANDS_SCHEMA = """
-- 2026-12-22 the limit is the admin's setting (lens_limits.live_max_lots, 1,000 by default) — the table only guards against nonsense
DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'live_deployments_lot_mult_check' AND pg_get_constraintdef(oid) NOT LIKE '%1000000)%') THEN
  ALTER TABLE live_deployments DROP CONSTRAINT live_deployments_lot_mult_check;
  ALTER TABLE live_deployments ADD CONSTRAINT live_deployments_lot_mult_check CHECK (lot_mult BETWEEN 1 AND 1000000); END IF; END $$;
CREATE TABLE IF NOT EXISTS live_commands (
  id bigserial PRIMARY KEY, dep_id bigint NOT NULL REFERENCES live_deployments(id) ON DELETE CASCADE, kind text NOT NULL,
  detail jsonb NOT NULL DEFAULT '{}'::jsonb, status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'working', 'done', 'failed')),
  result text NOT NULL DEFAULT '', at timestamptz NOT NULL DEFAULT now(), done_at timestamptz);
CREATE INDEX IF NOT EXISTS live_commands_dep ON live_commands (dep_id, id DESC);
CREATE INDEX IF NOT EXISTS live_commands_pending ON live_commands (id) WHERE status = 'pending';
"""

# owner 2026-12-20: a portfolio (research) and its LIVE copies are different things — each Move to live makes a live portfolio (its own
# deployments, account, mode); one portfolio may run as several live portfolios. The deployments of a live portfolio carry live_pf_id
COMMANDS_SCHEMA += """
CREATE TABLE IF NOT EXISTS live_portfolios (id bigserial PRIMARY KEY, user_id bigint NOT NULL, portfolio_id bigint, name text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS live_pf_id bigint;
INSERT INTO live_portfolios (user_id, portfolio_id, name)
  SELECT DISTINCT d.user_id, d.portfolio_id, COALESCE((SELECT p.name FROM lens_portfolios p WHERE p.id = d.portfolio_id), 'Portfolio')
  FROM live_deployments d WHERE d.portfolio_id IS NOT NULL AND d.live_pf_id IS NULL;
UPDATE live_deployments d SET live_pf_id = (SELECT max(lp.id) FROM live_portfolios lp WHERE lp.user_id = d.user_id AND lp.portfolio_id = d.portfolio_id)
  WHERE d.portfolio_id IS NOT NULL AND d.live_pf_id IS NULL;
"""
# owner 2026-12-21: a LIVE QUANT — each deployment is its own quant (id L<n>), edited while stopped; every change is a version (any version can be
# restored; trades carry the version they ran on). Version 1 of every deployment = what it holds now (an in-place conversion: nothing else moves)
COMMANDS_SCHEMA += """
ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS version int NOT NULL DEFAULT 1;
CREATE TABLE IF NOT EXISTS live_versions (dep_id bigint NOT NULL REFERENCES live_deployments(id) ON DELETE CASCADE, version int NOT NULL,
  at timestamptz NOT NULL DEFAULT now(), kind text NOT NULL, note text NOT NULL DEFAULT '', name text, strategy jsonb NOT NULL, mode text NOT NULL,
  account_id bigint, lot_mult int NOT NULL, settings jsonb NOT NULL, PRIMARY KEY (dep_id, version));
INSERT INTO live_versions (dep_id, version, at, kind, note, name, strategy, mode, account_id, lot_mult, settings)
  SELECT d.id, d.version, coalesce(d.created_at, now()), 'created', 'as deployed', d.name, d.strategy, d.mode, d.account_id, d.lot_mult, coalesce(d.settings, '{}'::jsonb)
  FROM live_deployments d WHERE NOT EXISTS (SELECT 1 FROM live_versions v WHERE v.dep_id = d.id);
"""
# owner 2026-12-27: a quant taken out of its live portfolio (main.live_pf_remove): stopped, its trades stay in the portfolio's history, "Start all"
# leaves it out; starting it alone puts it back
COMMANDS_SCHEMA += """
ALTER TABLE live_deployments ADD COLUMN IF NOT EXISTS pf_removed timestamptz;
"""
SCHEMA += COMMANDS_SCHEMA


def derived_ops(raw):
    """the quant's Math / Previous value / Signal items → the operands the engine reads (strategy._normalize's own conversion) — the live
    indicators table shows their values too; an item that cannot be read gives None (shown as –)"""
    from ..engine import strategy as S
    from ..engine.indicators import CATALOGUE
    tok = S._SES.set(S.session_of((raw or {}).get("index")))
    ids, der = {}, {}
    try:
        for x in (raw or {}).get("indicators") or []:
            i, t = x.get("id"), x.get("type")
            if not i:
                continue
            try:
                if t == "math":
                    der[i] = S._expr(x["expr"], ids, i, der) if "expr" in x else {"math": [S._operand(x.get("left"), ids, i, der), x.get("op"),
                                                                                          S._operand(x.get("right"), ids, i, der)]}
                elif t == "signal":
                    der[i] = {"cond": S._condition(x.get("cond"), ids, i, derived=der)}
                elif t == "prev":
                    der[i] = S._operand({"ind": x.get("of"), "out": x.get("out") or ids[x.get("of")][0], "ago": x.get("n", 1)}, ids, i)
                elif t in CATALOGUE:
                    ids[i] = tuple(CATALOGUE[t][1])
                    continue
                else:
                    continue
            except Exception:                                    # noqa: BLE001
                der[i] = None
            ids[i] = ("value",)
    finally:
        S._SES.reset(tok)
    return der


def _at(arr, i):
    try:
        if i < 0 or i >= len(arr):
            return None
        v = float(arr[i])
    except (TypeError, ValueError, IndexError):
        return None
    return None if v != v else round(v, hours.DEC)


# which deployments are this service's: Delta Exchange's quants run in lens-delta, every other one in lens-live (hours.DELTA) — a WHERE condition
MINE = ("coalesce((SELECT s.grp FROM lens_scripts s WHERE s.symbol = live_deployments.strategy->>'index'), '') " + ("=" if hours.DELTA else "<>") + " 'delta'")


# the execution settings (Qubit's "Deploy Strategy in Live" dialog) — Paper fills at the engine's own prices and keeps them for Live
SETTINGS = {
    # the defaults (owner 2026-12-11, "keep this as the default"): NRML · entry buffer 1 % · cancel after 120 s · 3 retries every 3 s · exit buffer
    # 2 % · 5 retries every 3 s · stop-loss limit buffer 0 % · stop and target at the broker · from the traded price · buy legs first · square off
    # if an entry fails · no day loss limit
    "product": ("NRML", ("MIS", "NRML")),
    "entry_buffer_pct": (1.0, (0.0, 10.0)), "entry_cancel_s": (120, (5, 600)), "entry_retries": (3, (0, 10)), "entry_every_s": (3, (1, 60)),
    "exit_buffer_pct": (2.0, (0.0, 10.0)), "exit_retries": (5, (0, 20)), "exit_every_s": (3, (1, 60)),
    "sll_buffer_pct": (0.0, (0.0, 10.0)),
    "sl_at_broker": (True, None), "sltp_basis": ("traded", ("signal", "traded")),
    "margin_seq": (True, None), "squareoff_on_fail": (True, None),
    "day_max_loss": (None, (0.0, 1e9)),
    "shadow": (False, None),                                       # Live: work out every order, send nothing (testing on a production account)
    # owner 2026-12-14: when the ENTRIES (the trade's legs and an adjustment's new legs) go — "59" at xx:59 on the running candle (every
    # earlier candle the finished one), "00" on the finished candle at once (the backtest's), "01" the same a second later. Exits, adjustment
    # exits, stop loss / target / trail: always on the finished candle (:00) or tick by tick
    "entry_at": ("59", ("59", "00", "01")),                      # owner 2026-12-21: 1 s before the close (:59) is the default for every quant
}


class Bad(ValueError):
    pass


# Shared work (owner 2026-12-11: "the Always-Free server must carry even 1000 strategies"): the stored history once per (index, warm-up, last
# stored day); today's market once per minute; each indicator once per minute for every deployment of that market (the same spec = the same
# numbers); a whole run once per minute for deployments of the same strategy, lots and tick events (copies on several accounts).
HIST = {}
MINUTE = {}                                                       # market → {"t": its session minute, "mk": …, "ind": …, "run": …}


class _IndCache(dict):
    """Run(cache=…)'s interface: `key in c`, c[key], c.put(key, value)"""
    def put(self, k, v):
        self[k] = v


def hist(key, build):
    """a stored history Market, shared; key = (script, …, last stored day) — a newer stored day drops that script's older ones"""
    if key not in HIST:
        for k in [k for k in HIST if k[0] == key[0] and k[-1] != key[-1]]:
            HIST.pop(k)
        HIST[key] = build()
    return HIST[key]


def trim():
    """the memory freed this minute goes back to the computer: the runs' reference cycles collected now (they waited for Python's rare full
    collection), then glibc's freed pages returned (+3 – 6 MB a minute per deployment otherwise)"""
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def new_minute(mkt, t, peek=False):
    """this market's shared work for its minute t (a new minute drops the last one's); peek = the :59 view (its own: minute t running)"""
    key = f"{mkt}:59" if peek else mkt
    b = MINUTE.get(key)
    if b is None or b["t"] != t:
        b = MINUTE[key] = {"t": t, "mk": {}, "ind": {}, "run": {}}
    return b


def feeds_say(hub):
    """the vendors in use and their state, for a notice"""
    return ", ".join(f"{VENDOR[v]}: {f['status']}" for v, f in hub.feed.items() if not resting(f)) or "every vendor is switched off"


def clean_settings(d, positional=False):
    """the dialog's settings → every key, each within its range (plain words otherwise)"""
    d = d or {}
    out = {}
    for k, (dflt, rule) in SETTINGS.items():
        v = d.get(k, dflt)
        if k == "product" and positional:
            dflt = "NRML"
            v = d.get(k, dflt)
        if v is None:
            if dflt is not None:
                raise Bad(f"{k} is needed")
            out[k] = None
            continue
        if rule is None:
            if not isinstance(v, bool):
                raise Bad(f"{k} must be yes or no")
        elif isinstance(rule[0], str):
            if v not in rule:
                raise Bad(f"{k} must be one of {', '.join(rule)}")
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise Bad(f"{k} must be a number")
            if not rule[0] <= v <= rule[1]:
                raise Bad(f"{k} must be between {rule[0]:g} and {rule[1]:g}")
            v = int(v) if isinstance(dflt, int) else float(v)
        out[k] = v
    if positional and out["product"] == "MIS":
        raise Bad("A positional quant holds overnight: choose NRML")
    return out


def from_deploy(s, started_at, today):
    """2026-12-14 (the owner's LIVE CHECK quant, found before its first live run): a deployment started — or started again — in the middle of
    today's session takes its first entry on the close of the minute it started in, never earlier. Before, its first step replayed the whole day
    and every decision of the day was "new": Live would have bought and sold the morning's finished trades and entered the open one late, and
    Paper counted the morning's trades against the day's maximum. Only today's entries move; a positional trade held from an earlier day is
    managed as before (its entry was on an earlier day). s = the normalized strategy (changed in place); returns the start minute used."""
    if started_at is None:
        return s["options"]["start"]
    try:
        from .. import session as _ses
        at = started_at.astimezone(fy.IST) if getattr(started_at, "tzinfo", None) else started_at
        if hours.day(at) != today:
            return s["options"]["start"]
        t0 = hours.place(_ses.market(s["index"]), at)
    except (AttributeError, TypeError, ValueError, KeyError):
        return s["options"]["start"]
    if t0 > s["options"]["start"]:
        s["options"]["start"] = t0
    return s["options"]["start"]


def paper_ready(s):
    """why a quant can't run in Paper yet (None = it can)"""
    if (s.get("options") or {}).get("cases") == "parallel" and len(s.get("cases") or []) > 1:
        # owner 2026-12-20: cases in parallel are backtested and optimized; Lens Live keeps one trade at a time per deployment for now
        return ("This quant's cases run in parallel — Lens Live runs a quant's cases one at a time for now. Deploy each case as its own quant, "
                "or set Cases to \"In sequence\".")
    return None


def ekey(e):
    """an event's identity — without the quantity (a lot change re-works the day, the decisions stay the same ones) and without the price: an
    order made by the clock fills at the next minute's open, known only a minute after the decision (11 Dec 2026, "BN 3N - 1 live": the 15:14
    exit was logged at the 15:13 close, then again at the 15:14 open) — a later price for the same decision is a correction, not a new one"""
    e = tuple(e)
    return e[:6] if e[0] == "in" else e[:4] + e[5:]


def eprice(e):
    return float(e[7]) if e[0] == "in" else float(e[4])



def _lot(c, idx):
    r = c.execute("SELECT lot, unit FROM lot_sizes WHERE idx = %s", (idx,)).fetchone()
    return 1 if not r else float(r["unit"]) if hours.DELTA and r["unit"] is not None else int(r["lot"])        # (Delta: the rupees a point of a lot, a fraction)


class Feed:
    """one index's instruments in today's live universe: its price line, near future, option chains (strike places) and monthly expiries"""

    def __init__(self, hub, c, u):
        self.spot_i = next((x["i"] for x in hub.inst if x["kind"] in ("INDEX", "STOCK") and x["under"] == u), None)
        if self.spot_i is None:                                  # a commodity: its price line is the near future
            self.spot_i = next((x["i"] for x in hub.inst if x["kind"] == "MCX" and x["under"] == u), None)
        futs = sorted((x for x in hub.inst if x["kind"] in ("FUT", "SFUT", "MCX") and x["under"] == u), key=lambda x: (x.get("expiry") or "", x["i"]))
        self.fut_i = futs[0]["i"] if futs else None
        self.fut_exp = futs[0].get("expiry") if futs else None
        self.fut2_i = futs[1]["i"] if len(futs) > 1 else None   # next month's future (when streamed)
        self.fut2_exp = futs[1].get("expiry") if len(futs) > 1 else None
        opts = {}
        for x in hub.inst:
            if x["kind"] in ("OPT", "SOPT", "MOPT") and x["under"] == u:
                opts.setdefault(x["expiry"], []).append(x)
        self.chains = {}
        for e, xs in opts.items():
            strikes = sorted({float(x["strike"]) for x in xs})
            pos = {k: j for j, k in enumerate(strikes)}
            self.chains[e] = (strikes, [(pos[float(x["strike"])], 0 if x["cp"] == "CE" else 1, x["i"]) for x in xs])
        mon = {r["expiry"].isoformat() for r in c.execute("SELECT DISTINCT expiry FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) "
                                                           "AND underlying = %s AND kind = 'FUT'", (u,)).fetchall()}
        self.monthly = {e: (e in mon or hub.mkt.get(xs[0]["i"]) == "MCX") for e, xs in opts.items()}
        self.inst_of = {(x["expiry"], float(x["strike"]), x["cp"]): x["i"] for x in hub.inst
                        if x["kind"] in ("OPT", "SOPT", "MOPT") and x["under"] == u}
        self.mkt = hub.mkt.get(self.spot_i, "NSE") if self.spot_i is not None else "NSE"


def today_market(h, f, hub, today, t, lots, peek=False):
    """a stored history Market h + today up to minute t from the hub (feed f) → one Market, today its last day and the only one traded;
    peek = minute t is the running candle (the :59 entries)"""
    m = mkt_mod.Market.__new__(mkt_mod.Market)
    m.__dict__.update(h.__dict__)
    N = h.N
    sp = hub.today([f.spot_i], t, peek)[0] if f.spot_i is not None else np.full((N, 6), np.nan, np.float32)
    fu = hub.today([f.fut_i], t, peek)[0] if f.fut_i is not None else np.full((N, 6), np.nan, np.float32)
    m.days = list(h.days) + [today]
    m.spot = np.concatenate([h.spot, sp[None, :N, :5]], axis=0)
    f2 = np.full((2, 1, N, 6), np.nan, np.float32)
    f2[0, 0] = fu[:N]
    if getattr(f, "fut2_i", None) is not None:                     # next month's future (blocks: the nearest two, nearest first)
        f2[1, 0] = hub.today([f.fut2_i], t, peek)[0][:N]
    m.fut = np.concatenate([h.fut, f2], axis=1)
    D = len(m.days) - 1
    meta = {"opt": {}, "fut": [x for x in (f.fut_exp, getattr(f, "fut2_exp", None)) if x]}
    # yesterday's chains and last prices are read through the shared history (not again every minute); today's chains are this minute's own
    m._kept, m._prev, m._chains, m._others = dict(h._kept), h._prev, h._chains, {}
    for e, (strikes, cells) in f.chains.items():
        a = hub.today([i for _, _, i in cells], t, peek)
        ch = np.full((len(strikes), 2, N, 6), np.nan, np.float32)
        for k, (j, cp, _) in enumerate(cells):
            ch[j, cp] = a[k][:N]
        meta["opt"][e] = {"strikes": strikes, "monthly": bool(f.monthly.get(e)), "shape": [len(strikes), 2, N, 6]}
        m._kept[(D, e)] = (np.array(strikes, dtype=np.float64), ch)
    meta["_exps"] = sorted(meta["opt"])
    m.meta = list(h.meta) + [meta]
    m.first = D
    m.wanted = today
    m.lots = lots
    return m


def pair_scripts(s):
    """the other scripts a pair quant reads or trades"""
    out = {i.get("script") for i in s["indicators"]}
    for cs in s["cases"]:
        out |= {L.get("script") for L in cs["legs"]}
        out |= {x["leg"].get("script") for a in cs.get("adjustments") or [] for x in a["actions"] if x["do"] == "open"}
    return sorted(x for x in out if x and x != s["index"])


LINKED = ("exited", "exited_profit", "exited_loss")


def links_of(s):
    """owner 2027-01-01 ("if leg 1 closes, close the next leg on the next second; if I give minutes to wait, wait those minutes"): the adjustments that
    only close legs and read nothing but whether (and how long ago) other legs went out → {case: [(its place, the adjustment)]}. They are
    acted on in the second (linked); one that also reads an indicator, a price or the time still waits for the minute's close"""
    def plain(t):
        x, op, r = t.get("left") or {}, t.get("op"), t.get("right") or {}
        if x.get("field") in LINKED:
            return op in ("is_true", "is_false")
        return x.get("field") == "since_exit" and op in ("above", "at_or_above") and isinstance(r.get("num"), (int, float))
    out = {}
    for ci, c in enumerate(s["cases"]):
        for n, a in enumerate(c.get("adjustments") or []):
            ts = (a.get("when") or {}).get("terms") or []
            if ts and all(plain(t) for t in ts) and any(t["op"] != "is_false" for t in ts) and all(x["do"] == "close" for x in a["actions"]):
                out.setdefault(ci, []).append((n, a))
    return out


class Deployment:
    """one running deployment for today: the stored history once, today's bars from the hub each minute"""

    def __init__(self, row, hub, c, today=None):
        self.id, self.row, self.hub = row["id"], row, hub
        self.today = today or hours.day()
        st = row["strategy"]
        self.s = normalize({**st, "from": self.today.isoformat(), "to": self.today.isoformat()})
        self.idx = self.s["index"]
        from_deploy(self.s, row.get("started_at"), self.today)
        self.lot = _lot(c, self.idx) * int(row["lot_mult"])
        self.why = paper_ready(self.s)
        self.hist = self._history()
        self.built, self.gap = time.time(), None
        # every trading day before today must be stored (yesterday's candle feeds CPR, "yesterday" and every indicator's history): a day the daily
        # candles know of but the blocks do not → no trading until it is stored (re-checked every 5 minutes)
        miss = [r["d"] for r in c.execute("SELECT d FROM fyers_spot_daily WHERE idx = %s AND d > %s AND d < %s ORDER BY d",
                                          (self.idx, self.last_stored, self.today)).fetchall()] if not hours.DELTA else \
            [self.last_stored + timedelta(days=k) for k in range(1, (self.today - self.last_stored).days)]           # (Delta trades every day)
        if miss and not self.why:
            self.gap = miss
            self.why = (f"{', '.join(f'{d:%d %b}' for d in miss)} is not stored yet — Lens is loading it from {'Delta Exchange' if hours.DELTA else 'Fyers'} by itself (a few minutes); "
                        f"trading starts as soon as it is stored (the indicators need every day before today)")
        self.lots = None
        self.seen = {}                                            # a decision's identity → the price it was logged at
        self.peek_on = False                                      # inside the :59 step (its own market: minute t running)
        self.pins = {"c": {}, "ref": {}}                          # the :59 entry decisions today: {minute: conditions}, {(entry minute, leg no): (ref, price)}
        # today's instruments of this index in the live universe (and of a pair's other scripts)
        f = Feed(hub, c, self.idx)
        self.spot_i, self.fut_i, self.fut_exp, self.chains, self.monthly, self.inst_of, self.mkt = (
            f.spot_i, f.fut_i, f.fut_exp, f.chains, f.monthly, f.inst_of, f.mkt)
        self.fut2_i, self.fut2_exp = f.fut2_i, f.fut2_exp
        self.others = {}
        for sc in pair_scripts(self.s):
            fo = Feed(hub, c, sc)
            if fo.spot_i is None and fo.fut_i is None and not self.why:
                self.why = f"{sc} is not in today's live prices — a pair quant needs both scripts streaming"
            self.others[sc] = fo
            if not self.why:
                ms = [r["d"] for r in c.execute("SELECT d FROM fyers_spot_daily WHERE idx = %s AND d > (SELECT max(d) FROM fyers_spot_daily WHERE "
                                                "idx = %s AND d <= %s) AND d < %s", (sc, sc, self.last_stored, self.today)).fetchall()]
                if self._stored_to(sc) < self.last_stored or ms:
                    self.why = f"{sc} (the pair's other script) is not stored up to {self.last_stored:%d %b} yet — Lens admin → Data console → Up to date"
        self.open_min = hours.START[self.mkt]                     # (Delta: the evening before → below 0)
        self.slip = self.s["options"].get("slippage_pct", 0) / 100
        self.ticks = {}                                           # (trade no, leg place) → [(minute, kind, price, sl, best, trails)]
        self.armed = {}                                           # (trade no, leg place) → what the watcher holds for it
        self.order = {}                                           # {trade no: the engine's place of each of our leg places} where they differ (keep_places)
        self.unwatched = []                                       # open legs whose contract is not streamed (their stops cannot be watched)
        self.day_stop = None                                      # the day's max loss reached: no new trades today
        self.day_stop_why = None                                  # … in words (the run page)
        self.void_q = []                                          # Live: entries not taken → their signal minute dropped (apply_voids)
        # a positional trade held overnight: the state it ended yesterday with (kept as "carry_in" all day, so a restart starts from it again)
        st0 = row.get("state") or {}
        # (carry_day = the day it was handed over: rolled())
        self.carry_in = (st0.get("carry_in") if (st0.get("carry_day") or st0.get("day")) == self.today.isoformat() else st0.get("carry")) \
            if self.s["options"].get("positional") else None
        self.last_run = None
        if not self.why and today is None:                       # started in the middle of a session: today's missed minutes, once (catchup.py)
            from . import catchup
            catchup.fill(hub, c, [self.spot_i, self.fut_i, self.fut2_i] + [x for fo in self.others.values() for x in (fo.spot_i, fo.fut_i)])

    def _history(self):
        """the stored Market up to the last stored day before today (warm-up + 40 days of history, as engine.day_market)"""
        from ..blocks import trading_days
        ds = [d if isinstance(d, date) else date.fromisoformat(str(d)) for d in trading_days(self.idx)]
        ds = [d for d in ds if d < self.today]
        if not ds:
            raise mkt_mod.NoData(f"No stored {self.idx} data before today")
        self.last_stored = ds[-1]
        if hours.DELTA and 1 < (self.today - ds[-1]).days <= deltaday.MOST + 1:        # (the day that ended at 17:30 is not in the files yet)
            self.last_stored = self.today - timedelta(days=1)
            key = (self.idx, self.s["warmup"]["days"], self.last_stored)
            self.hkey = key
            return hist(key, lambda: deltaday.market(self.idx, ds[-1], self.last_stored, ds[-1], warm=self.s["warmup"]["days"], history=engine.HISTORY))
        key = (self.idx, self.s["warmup"]["days"], ds[-1])
        self.hkey = key
        return hist(key, lambda: mkt_mod.Market(self.idx, ds[-1], ds[-1], warm=self.s["warmup"]["days"], history=engine.HISTORY))

    def market(self, t):
        """the stored history + today up to minute t (from the hub) as one Market — today is its last day and the only one traded (shared
        by every deployment of the same history in this minute)"""
        b = new_minute(self.mkt, t, self.peek_on)
        m = b["mk"].get(self.hkey)
        if m is None:
            m = b["mk"][self.hkey] = self._market(t)
        return m

    @staticmethod
    def _stored_to(idx):
        from ..blocks import trading_days
        ds = [d if isinstance(d, date) else date.fromisoformat(str(d)) for d in trading_days(idx)]
        if hours.DELTA and ds and max(ds) >= hours.day() - timedelta(days=deltaday.MOST + 1):       # (the days after it are added: _other)
            return max(max(ds), hours.day() - timedelta(days=1))
        return max(ds) if ds else date.min

    def _other(self, sc):
        """a pair's other script over this quant's history"""
        a, b = self.hist.days[0], self.last_stored
        if hours.DELTA:
            from ..blocks import trading_days
            s = max((d for d in (x if isinstance(x, date) else date.fromisoformat(str(x)) for x in trading_days(sc)) if d <= b), default=b)
            return deltaday.market(sc, a, b, s)
        return mkt_mod.Market(sc, a, b)

    def _market(self, t):
        m = today_market(self.hist, self, self.hub, self.today, t, self.lots, self.peek_on)
        for sc, f in self.others.items():                         # a pair: the other script's history + today, on this run's days
            key = (sc, "pair", self.hist.days[0], self.last_stored)
            om = today_market(hist(key, lambda: self._other(sc)), f, self.hub, self.today, t, self.lots,
                              self.peek_on)
            pos = {d: j for j, d in enumerate(om.days)}
            m._others[sc] = (om, np.array([pos.get(d, -1) for d in m.days]))
        return m

    def price(self, mk, ref, t):
        """a contract's last price at minute t of today (None before its first trade)"""
        D = len(mk.days) - 1
        try:
            if ref[0] == "opt":
                strikes, ch = mk._kept[(D, ref[1])]
                j = int(np.searchsorted(strikes, float(ref[2])))
                col = ch[j, 0 if ref[3] == "CE" else 1, :t + 1, 3]
            elif ref[0] == "fut":
                col = mk.fut[int(ref[1]), D, :t + 1, 3]
            else:
                return None
        except (KeyError, IndexError, TypeError, ValueError):
            return None
        ok = col[~np.isnan(col)]
        return float(ok[-1]) if len(ok) else None

    # ── the stop watcher's events ──
    def load_ticks(self, rows):
        """today's stored tick events (live_events kind "tick") → the replay's input"""
        for r in rows:
            d = r["detail"]
            if int(d["kind"]) != 1 and d.get("ts"):
                self._left_at((int(d["tno"]), int(d["k"])), d["ts"])
            self.ticks.setdefault((int(d["tno"]), int(d["k"])), []).append(
                (int(d["u"]), int(d["kind"]), float(d["price"]), float("nan") if d.get("sl") is None else float(d["sl"]), float(d["best"]),
                 int(d["trails"])))

    def absorb(self, evs):
        """the watcher's events → kept for the replay; → the rows to store (each tick event, and at once the exit it makes)"""
        out = []
        for r in evs:
            tno, k = divmod(int(r[1]), 1000)
            a = self.armed.get((tno, k))
            if a is None:
                continue
            kind, px, sl, best, trails = int(r[2]), float(r[4]), float(r[5]), float(r[6]), int(r[7])
            u = max(self.hub.at(self.mkt, r[8]), a["em"])
            self.ticks.setdefault((tno, k), []).append((u, kind, px, sl, best, trails))
            det = {"tno": tno, "k": k, "u": u, "kind": kind, "price": px, "sl": None if sl != sl else sl, "best": best, "trails": trails,
                   "ts": int(r[3])}
            out.append(("tick", det))
            if kind in (2, 4):
                self._left_at((tno, k), int(r[3]))
                a["live"] = False
                why = ("trailing stop loss" if trails else "stop loss") if kind == 2 else "take profit"
                e = ("out", tno, k, u, round(px * (1 - a["dir"] * self.slip), hours.DEC), why)
                self.seen[ekey(e)] = eprice(e)
                out.append(("paper_out", {"e": list(e), "tick": True}))
        return out

    def leg_inst(self, ref, script=None):
        if not ref:
            return None
        f = self.others.get(script) if script and script != self.idx else self
        if f is None:
            return None
        if ref[0] == "opt":
            return f.inst_of.get((str(ref[1])[:10], float(ref[2]), ref[3]))
        if ref[0] == "fut":                                       # by its expiry (a held contract's place moves when the nearer one expires)
            e = str(ref[2])[:10]
            return f.fut_i if e == f.fut_exp else getattr(f, "fut2_i", None) if e == getattr(f, "fut2_exp", None) else None
        return None

    def arm(self, run, t, hold, now_state):
        """the legs open after minute t (entered by t + 1, not closed by then) → the watcher (only those with a stop, target or trail)"""
        D, N = len(run.mk.days) - 1, run.N
        rows, armed, unw = [], {}, []
        for tno, tr in run._trs.items():
            # 2027-01-01 (world case 10100644): paused = no new TRADE (as in _step_on). A leg that came into an open trade after the pause (a re-entry, an
            # adjustment) was sent to the broker, but dropped here: its target and trailing stop were watched by nobody
            if hold is not None and bool(tr["legs"]) and min(L["eg"] for L in tr["legs"]) - D * N > hold + 1:
                continue
            for k, L in enumerate(tr["legs"]):
                em = L["eg"] - D * N                              # its entry minute today (negative: carried overnight)
                closed = L["xg"] is not None and L["xg"] <= D * N + t + 1
                if L["eg"] > D * N + t + 1 or closed:
                    continue
                tg = L.get("trail") or {}
                if L["sl"] is None and L["tp"] is None and not tg:
                    continue
                i = self.leg_inst(L.get("ref"), L.get("script"))
                if i is None:
                    unw.append(L.get("desc"))
                    continue
                key = tno * 1000 + k
                ex = getattr(self, "exec", None)
                real = ex.real.get((tno, k)) if ex else None
                if ex and not real:                               # Live: a leg that did not fill is not watched (nothing is held)
                    continue
                best = L["best"]
                st = now_state.get(key)
                if st is not None and st[1] == st[1]:
                    best = max(best, float(st[1]))
                tmin = max([self.open_min + e[0] + self.today_min0 for e in self.ticks.get((tno, k), ()) if e[1] == 1] or [-1])
                book = tg.get("book") or {}
                nan = float("nan")
                ent, slv, tpv, sl0v = L["entry"], L["sl"], L["tp"], L["sl0"]
                if real and real.get("avg") and ex.s.get("sltp_basis", "traded") == "traded":
                    ent = real["avg"]                             # Live: the stop / target / trail from the traded price (as the broker's orders)
                    s0, tpv = ex.levels(L, ent)
                    # (a trailed stop is already the traded one — trailed today, or on an earlier day)
                    slv = L["sl"] if L.get("trails") or any(e[1] == 1 for e in self.ticks.get((tno, k), ())) else s0
                    sl0v = None if sl0v is None else sl0v + (ent - L["entry"])
                row = [key, i, L["dir"], ent, nan if slv is None else slv, nan if tpv is None else tpv,
                       tg.get("x", nan) if tg else nan, tg.get("y", nan) if tg else nan, book.get("p1", nan), book.get("p2", nan),
                       nan if sl0v is None else sl0v, best, L["trails"], L.get("tick", 0.05), tmin]
                rows.append(row)
                armed[(tno, k)] = {"em": em, "dir": L["dir"], "live": True, "desc": L.get("desc"), "sl": L["sl"], "tp": L["tp"], "row": row}
        self.armed = armed
        self.unwatched = unw
        self.hub.watch_put(self.id, rows)
        self._arms = self.__dict__.get("_arms", 0) + 1
        return len(rows)

    def arm_carry(self):
        """2026-12-26: a trade held from an earlier day is watched from the first price of the session — its first step comes only when the
        first candle has closed, so a gap or a fall in that minute was seen a minute late. Also right after a restart in the day (its
        trailing moves of today applied). → the number of legs watched"""
        ci = self.carry_in
        if not ci or self.last_run is not None or self.armed or not self._lock().acquire(blocking=False):
            return 0                                             # (its first step is running: it arms them itself)
        try:
            return self._arm_carry(ci)
        finally:
            self._lock().release()

    def _lock(self):
        return self.__dict__.setdefault("_alock", threading.RLock())

    def arm_filled(self):
        """2026-12-26 (the owner's rule: stop loss and target any time inside the minute): Live, an entry just filled → its target, trail and
        stop are watched now, not from the next minute's step (that step runs before the order goes out, when nothing is held yet).
        → the watcher's events taken meanwhile (to store and act on), None = a step is running, ask again"""
        if self.last_run is None or not self._lock().acquire(blocking=False):
            return None
        try:
            now_state, evs = self.hub.watch_take(self.id)
            rows = self.absorb(evs)
            self.arm(self.last_run, self.last_t, None, now_state)
            return rows
        finally:
            self._lock().release()

    def _arm_carry(self, ci):
        out = {(e[1], e[2]) for e in self.seen if e[0] == "out"}
        ex, legs = getattr(self, "exec", None), []
        for k, x in enumerate(ci["legs"]):
            L = {**x, "spec": Run._spec_of(SimpleNamespace(s=self.s), x["spec"]), "eg": -1, "xg": None if x.get("open") else -1}
            L.setdefault("trails", 0)
            for e in self.ticks.get((0, k), ()):
                if e[1] == 1:
                    L["sl"], L["best"], L["trails"] = e[3], e[4], e[5]
                elif e[1] != 1:
                    L["xg"] = -1
            if (0, k) in out or (ex is not None and (ex.real.get((0, k)) or {}).get("state") != "open"):
                L["xg"] = -1
            legs.append(L)
        N = hours.MINUTES[self.mkt]
        return self.arm(SimpleNamespace(mk=SimpleNamespace(days=[self.today]), N=N, _trs={0: {"legs": legs}}), 0, None, {})

    def disarm(self):
        self.hub.watch_put(self.id, [])
        self.armed = {}

    @property
    def today_min0(self):
        """the IST minute number of today's 00:00"""
        return int(datetime(self.today.year, self.today.month, self.today.day, tzinfo=fy.IST).timestamp() + 19800) // 60

    def fresh(self, t):
        """are today's prices live? (the index / its price line had a tick in the last 2 minutes)"""
        if self.spot_i is None:
            return True
        with self.hub.lock:
            last = self.hub.bars.last(2)[self.spot_i]
        return bool(last[2] > 0 and time.time() - last[2] / 1000 < 120)

    def ever_priced(self):
        """has this deployment's price line had any tick today? (none = the market is closed today — not a feed failure)"""
        if self.spot_i is None:
            return True
        with self.hub.lock:
            return self.hub.bars.last(2)[self.spot_i][2] > 0

    def step(self, t, hold=None, stop=False, defer_in=False):
        with self._lock():
            return self._step(t, hold, stop, defer_in)

    def _step(self, t, hold=None, stop=False, defer_in=False):
        """minute t of today (its close known now): the watcher's events so far, the engine on the day, the decisions due at t + 1, the
        checklist with each side's value, the legs armed again. hold = paused at that minute: trades entered after it are not taken (an open
        one is still managed); stop = square off what is open"""
        now_state, evs = self.hub.watch_take(self.id)
        n0, rows = self.__dict__.get("_arms", 0), self.absorb(evs)
        try:
            return self._step_on(t, hold, stop, defer_in, now_state, rows)
        except Exception as e:
            # 2026-12-26: the engine failed in this step — the watcher had already let the open legs go (watch_take): their stop loss, target and
            # trail were watched by nobody until a step worked again. Watched on as they were; the events taken are not lost either
            if self.__dict__.get("_arms", 0) == n0:
                self.arm_again_only(now_state)
            e.rows = rows
            raise

    def _step_on(self, t, hold, stop, defer_in, now_state, rows):
        if self.why:
            self.arm_again_only(now_state)
            return {"error": self.why, "rows": rows}
        if not stop and not self.fresh(t):
            self.arm_again_only(now_state)
            if not self.ever_priced():                            # 2026-12-11: not one price today — the market is closed (a holiday, or MCX's
                return {"error": f"No {self.mkt} prices yet today — the market looks closed (a holiday"     # evening-only session): it starts
                        + (", or MCX opening only for its evening session" if self.mkt == "MCX" else "")    # by itself on the first price
                        + "). Lens starts by itself on the first price.", "rows": rows, "stale": True, "closed": True}
            return {"error": "No live prices for 2 minutes — waiting for the feeds (no decision is taken on old prices)", "rows": rows,
                    "stale": True}
        if self.day_stop is not None and hold is None:
            hold = self.day_stop
        mk = self.market(t)
        got = self._run(t, mk)
        run, trades = got[0], got[1]
        self.last_run, self.last_t = run, t                       # (Live: the legs' own numbers for the orders)
        if hold is not None:
            trades = [tr for tr in trades if tr.get("em", 0) <= hold + 1]
        if stop:                                                  # Stop: no trade is entered any more, only the ones already taken are squared off
            took = {e[1] for e in engine.events(trades, upto=t + 1) if e[0] == "in" and ekey(e) in self.seen}
            trades = [tr for tr in trades if tr["no"] in took or (tr["no"] == 0 and self.carry_in)]
        due = engine.events(trades, upto=t + 1)
        if self.carry_in:                                         # a carried trade's legs were entered (and logged) on an earlier day
            car, d0 = run._trs.get(0, {}).get("legs") or [], (len(mk.days) - 1) * mk.N
            due = [e for e in due if not (e[1] == 0 and e[2] < len(car) and car[e[2]].get("carried") and (
                e[0] == "in" or (car[e[2]].get("xg") is not None and car[e[2]]["xg"] < d0)))]
        new = [e for e in due if ekey(e) not in self.seen and not (defer_in and e[0] == "in")]     # "01": the entries a second later
        fix = [e for e in due if ekey(e) in self.seen and abs(self.seen[ekey(e)] - eprice(e)) > 1e-9]
        D, N = len(mk.days) - 1, mk.N
        u = D * N + t
        check = got[2] if got[2] is not None else self.checklist(run, u)
        got[2] = check
        self._post = None
        st = self._finish(t, hold, stop, mk, run, trades, new, check, rows, now_state)
        for e in fix:
            self.seen[ekey(e)] = eprice(e)
        st["fix"] = [list(e) for e in fix]
        try:                                                      # owner 2026-12-14: "the live indicators calculation in a table"
            st["ind"] = self.ind_values(run, u)
        except Exception:                                        # noqa: BLE001 — never stops a step
            traceback.print_exc()
        if self.s["options"].get("positional"):
            st["carry"], st["carry_in"] = (None if stop else run.carry_out()), self.carry_in     # (stopped: what was held is squared off)
            st["carry_day"] = self.today.isoformat()
        return st

    def keep_places(self, run, trades, mk, t):
        """2026-12-31 (world case 10060152): a leg is known by its place in the trade (the orders, the stops, the watcher's events). An adjustment's leg sent at
        :59 had place 2; when a stop was touched in that minute's last second, the finished candle's run had the re-entry at place 2 and the adjustment's
        leg at place 3 — the same leg was sold a second time. The legs decided at :59 therefore keep the first places among the legs of their minute, in
        the :59 run and in every later one. The run's lists are put in this order → {trade no: [the engine's place of our place 0, 1 …]} (only where changed)"""
        g0, soon, out, by = (len(mk.days) - 1) * mk.N, set(), {}, {tr["no"]: tr for tr in trades}
        if self.peek_on:
            soon = {L.get("no", 1) for tr in run._trs.values() for L in tr["legs"] if L.get("eg") == g0 + t + 1 and not L.get("re")} - own_reading(self.s)
        for tno, tr in run._trs.items():
            legs = tr["legs"]

            def later(k):
                L = legs[k]
                em = (L.get("eg") if L.get("eg") is not None else -1) - g0
                return bool(L.get("re")) or not ((em, L.get("no", 1)) in self.pins["ref"] or (em == t + 1 and L.get("no", 1) in soon))
            idx, k = [], 0
            while k < len(legs):
                e = k
                while e < len(legs) and legs[e].get("eg") == legs[k].get("eg"):
                    e += 1
                idx += sorted(range(k, e), key=later) if e - k > 1 and not legs[k].get("carried") else range(k, e)
                k = e
            if idx != list(range(len(legs))):
                out[tno] = idx
                legs[:] = [legs[x] for x in idx]
                rec = (by.get(tno) or {}).get("legs")
                if rec is not None and len(rec) == len(idx):
                    rec[:] = [rec[x] for x in idx]
        return out

    def ticks_of(self):
        """the watcher's events by the engine's own places"""
        return {(tno, self.order[tno][k] if tno in self.order and k < len(self.order[tno]) else k): list(v) for (tno, k), v in self.ticks.items()}

    def _run(self, t, mk):
        """run_once, with the watcher's events at the legs they belong to (a leg's place is known only from a run: after a restart once more)"""
        for _ in range(4):
            sent = self.ticks_of()
            got = self.run_once(t, mk, sent)
            self.order = got[3]
            if self.ticks_of() == sent:
                break
        return got

    def run_once(self, t, mk, live):
        """the engine on the day up to minute t (shared in the minute by deployments of the same strategy, lots, ticks and :59 decisions)
        → [run, trades, checklist, the legs' places]"""
        b = new_minute(self.mkt, t, self.peek_on)
        if self.void_q:
            self.apply_voids()
        if getattr(self, "skey", None) is None:
            self.skey = json.dumps([{k: v for k, v in self.s.items() if k != "name"}, self.lot, self.hkey], sort_keys=True, default=str)
        pins = None
        if self.pins["c"] or self.pins["ref"]:                    # the :59 decisions, on this run's minutes
            D, N = len(mk.days) - 1, mk.N
            pins = {"c": {D * N + u: p for u, p in self.pins["c"].items()},
                    "ref": {(D * N + em, no): v for (em, no), v in self.pins["ref"].items()}}
        rkey = (self.skey + (repr(sorted(live.items())) if live else "") + (json.dumps(self.carry_in, sort_keys=True) if self.carry_in else "")
                + (repr(sorted(self.pins["c"].items())) + repr(sorted(self.pins["ref"].items())) if pins else ""))
        got = b["run"].get(rkey)
        if got is None:
            try:
                cache = b["ind"].setdefault(self.hkey, _IndCache())
                run = Run(self.s, mk, self.lot, cache=cache, live=live, pins=pins)
                run._tc = None                                    # (the cache was for the indicators only: the trades keep their curves)
                trades = run.run(held0=self.carry_in)
            finally:
                from ..engine import indicators
                if hasattr(indicators, "clear_reuse"):            # its reuse keeps candles per source array — a new array every minute here
                    indicators.clear_reuse()
            got = b["run"][rkey] = [run, trades, None, self.keep_places(run, trades, mk, t)]
        return got

    def peek(self, t, hold=None):
        """owner 2026-12-14 ("entry at xx:59 — only the 0th candle at :59, the -1 to -n look back on the :00 close"): at :59 of minute t, the
        engine on the finished candles up to t - 1 and the RUNNING candle t → only the NEW ENTRIES due at t + 1 (a trade's legs, an
        adjustment's new legs; never an exit, a re-entry, a stop) — sent now. What it decided at t (each entry / adjustment condition, the
        contract and the price of each leg entered) is kept (self.pins → Run(pins=)): the re-run on the finished candle at :00 and every later
        one keep exactly these entries, so a trade sent at :59 is never lost (and one not taken at :59 is never taken late). → (st, rows)"""
        if self.why or hold is not None or self.day_stop is not None or not self.fresh(t):
            return None, []
        self.peek_on = True
        try:
            mk = self.market(t)
            run, trades = self._run(t, mk)[:2]
        finally:
            self.peek_on = False
        c, refs, new = decided_at59(self.s, run, trades, len(mk.days) - 1, mk.N, t)
        new = [e for e in new if ekey(e) not in self.seen]
        self.pins["c"][t] = c
        self.pins["ref"].update(refs)
        self.last_run, self.last_t = run, t                       # (Live: the new legs' own numbers for the orders)
        self.seen.update((ekey(e), eprice(e)) for e in new)
        pin = {"t": t, "c": {str(ci): v for ci, v in c["e"].items()},
               "a": {str(ci): {str(k): v for k, v in ks.items()} for ci, ks in c["a"].items()},
               "ref": [[em, no, ref, px] for (em, no), (ref, px) in refs.items()]}
        return {"minute": t, "new": [list(e) for e in new], "peek": True}, [("pin", pin)]

    def apply_voids(self):
        """Live, 2026-12-15 (owner: "if the live entry failed, don't stop for the day — wait for any entry condition from the next minutes"):
        an entry the broker refused (execute.Exec._void) — its signal minute no longer enters that case (a pin, like the :59 decisions), so
        today's replay drops the trade and the quant looks for its next entry from the next minute. Its trade number's ticks logged until
        then belonged to the trade not taken (the next trade gets the number)."""
        while self.void_q:
            t, ci, tno, upto = self.void_q.pop(0)
            p = self.pins["c"].get(t) or {}
            e = dict(p.get("e") or {})
            for c in ([int(ci)] if ci is not None else range(len(self.s["cases"]))):
                e[c] = [False, False]
            self.pins["c"][t] = {"e": e, "a": p.get("a") or {}}
            for key in [x for x in self.ticks if x[0] == tno]:
                self.ticks[key] = [x for x in self.ticks[key] if x[0] > upto]

    def load_pins(self, rows):
        """today's :59 decisions from the log (a restart / a rebuild keeps them)"""
        for p in rows:
            t = int(p["t"])
            self.pins["c"][t] = {"e": {int(ci): v for ci, v in (p.get("c") or {}).items()},
                                 "a": {int(ci): {int(k): v for k, v in ks.items()} for ci, ks in (p.get("a") or {}).items()}}
            for em, no, ref, px in p.get("ref") or []:
                self.pins["ref"][(int(em), int(no))] = (list(ref), float(px))

    def ind_values(self, run, u):
        """{indicator id: {output: [now, the candle before]}} at minute u — every output of every indicator, the Math / Previous value / Signal
        items too (as the engine reads them); None = no value (shown as –)"""
        out = {}
        tfs = {x["id"]: int(x.get("tf") or 1) for x in self.s.get("indicators") or []}
        for iid, vals in (getattr(run, "vals", None) or {}).items():
            o = {}
            for name, arr in (vals or {}).items():
                if "@" in str(name) or str(name).startswith("_"):
                    continue
                o[name] = [_at(arr, u), _at(arr, u - tfs.get(iid, 1))]
            out[iid] = o
        if getattr(self, "_derived", None) is None:
            self._derived = derived_ops(self.row.get("strategy"))
        for iid, op in self._derived.items():
            if op is None:
                continue
            try:
                arr = run.operand(op)
            except Exception:                                    # noqa: BLE001
                continue
            out[iid] = {"value": [_at(arr, u), _at(arr, u - 1)]}
        return out

    def square_leg(self, tno, k, px):
        """owner 2026-12-14 ("a square off button for each leg"): one leg closed now at px — the engine closes it there on its next step (live
        event kind 5, "squared off by you": never re-entered), its stop watcher row is dropped (nothing more fires for it) → the rows to store"""
        u = hours.place(self.mkt)
        det, d = self._closed_at(tno, k, u, px)
        e = ("out", tno, k, u, round(float(px) * (1 - d * self.slip), hours.DEC), "squared off by you")
        self.seen[ekey(e)] = eprice(e)
        rows = [("tick", det), ("paper_out", {"e": list(e), "tick": True, "by": "you"})]
        self.hub.watch_put(self.id, [x["row"] for x in self.armed.values() if x.get("live", True) and x.get("row")])
        return rows

    def _left_at(self, at, ts):
        """when a leg went out on a live price (seconds of the clock; the feed's own times are in ms)"""
        ts = float(ts)
        self.__dict__.setdefault("left", {}).setdefault(at, ts / 1000 if ts > 1e11 else ts)

    def _out_since(self, tno, k, L):
        """the second this leg of today went out, None = still held (or out on an earlier day: the minute's step reads that)"""
        N, D = self.last_run.N, len(self.last_run.mk.days) - 1
        day0 = self.today_min0 * 60 - 19800
        ev = [e for e in self.ticks.get((tno, k), ()) if e[1] != 1]
        if ev:
            return self.__dict__.get("left", {}).get((tno, k)) or float(day0 + (self.open_min + ev[0][0] + 1) * 60)
        g = None if L.get("xg") is None else L["xg"] - D * N
        if g is None or g < 0 or g > self.last_t + 1 or not any(e[0] == "out" and e[1] == tno and e[2] == k for e in self.seen):
            return None
        return float(day0 + (self.open_min + g) * 60)

    def linked(self, now=None):
        """links_of's adjustments, asked four times a second: another leg is out (and the minutes to wait are over) → their legs are closed now,
        at the live price. Before, they waited for the minute's close: up to 60 seconds with one leg alone. The engine is told by a tick event
        (kind 10 + the adjustment's place), so its later steps and a restart agree → the rows to store and act on"""
        if self.__dict__.get("links") is None:
            self.links = links_of(self.s)
        if not self.links or self.last_run is None or self.why or not self._lock().acquire(blocking=False):
            return []
        try:
            return self._linked(time.time() if now is None else now)
        finally:
            self._lock().release()

    def _linked(self, now):
        ex, out = getattr(self, "exec", None), []
        if ex is not None and getattr(ex, "unread", False):       # what is held is not known yet
            return out
        inn = {(e[1], e[2]) for e in self.seen if e[0] == "in"}
        for tno, tr in self.last_run._trs.items():
            rules, legs = self.links.get(tr["ci"]), tr["legs"]
            if not rules or len(legs) < 2:
                continue
            used = {e[1] - 10 for k in range(len(legs)) for e in self.ticks.get((tno, k), ()) if e[1] >= 10}
            mine = [k for k, L in enumerate(legs) if (tno, k) in inn or L.get("carried")]
            by = {legs[k].get("no", k + 1): k for k in mine}      # (a leg that entered again: its newest place)
            since = {k: self._out_since(tno, k, legs[k]) for k in mine}

            def true(t):
                k = by.get(t["left"]["leg"])
                if k is None:
                    return False
                at, f = since[k], t["left"]["field"]
                if f == "since_exit":
                    return at is not None and (now - at > t["right"]["num"] * 60 if t["op"] == "above" else now - at >= t["right"]["num"] * 60)
                v = at is not None
                if v and f != "exited":
                    won = self._won(tno, k, legs[k])
                    if won is None:                               # (not known: the minute's step decides)
                        return False
                    v = won > 0 if f == "exited_profit" else won < 0
                return v if t["op"] == "is_true" else not v
            for n, a in rules:
                if n in used or (n < len(tr.get("done") or ()) and tr["done"][n]):
                    continue
                v = False
                for j, t in enumerate(a["when"]["terms"]):        # left to right, as the engine
                    x = true(t)
                    v = x if j == 0 else (v and x) if a["when"]["joins"][j - 1] == "AND" else (v or x)
                if not v:
                    continue
                for x in a["actions"]:
                    k = by.get(x["leg"])
                    L = legs[k] if k is not None else None
                    if L is None or since[k] is not None or (L.get("xg") is not None and L["xg"] < (len(self.last_run.mk.days) - 1) * self.last_run.N):
                        continue
                    if ex is not None and (ex.real.get((tno, k)) or {}).get("state") != "open":
                        continue                                  # (its order is still on the way: asked again in a moment)
                    px = self.leg_price(tno, k)
                    if px is None:                                # (no live price: the minute's step closes it, as before)
                        continue
                    u = int(now - (self.today_min0 * 60 - 19800)) // 60 - self.open_min
                    det, d = self._closed_at(tno, k, u, px, 10 + n)
                    det["why"] = a["name"]
                    since[k] = now
                    e = ("out", tno, k, u, round(px * (1 - d * self.slip), hours.DEC), a["name"])
                    self.seen[ekey(e)] = eprice(e)
                    out += [("tick", det), ("paper_out", {"e": list(e), "tick": True})]
        if out:
            self.hub.watch_put(self.id, [x["row"] for x in self.armed.values() if x.get("live", True) and x.get("row")])
        return out

    def _won(self, tno, k, L):
        """a leg that is out: its profit's sign (> 0 profit, < 0 loss), None = not known"""
        px = next((e[2] for e in self.ticks.get((tno, k), ()) if e[1] != 1), None)
        px = L.get("exit") if px is None else px
        return None if px is None or px != px else (float(px) * (1 - L["dir"] * self.slip) - float(L["entry"])) * L["dir"]

    def _closed_at(self, tno, k, u, px, kind=5):
        """a leg closed by the owner (or by Stop / the day's max loss) in minute u at px: the engine's tick event 5 — without it the engine goes on
        with the trade → (the event to store, the leg's direction)"""
        a = self.armed.pop((tno, k), None)
        run = getattr(self, "last_run", None)
        L = run._trs[tno]["legs"][k] if run is not None and tno in run._trs and k < len(run._trs[tno]["legs"]) else {}
        best, trails = float(L.get("best") or 0.0), int(L.get("trails") or 0)
        if a is not None:
            best, trails = float(a["row"][11]), int(a["row"][12])
        d = int(L.get("dir") or (a or {}).get("dir") or 1)
        self.ticks.setdefault((tno, k), []).append((u, kind, float(px), float("nan"), best, trails))
        self._left_at((tno, k), time.time())
        det = {"tno": tno, "k": k, "u": u, "kind": kind, "price": float(px), "sl": None, "best": best, "trails": trails, "ts": int(time.time())}
        return det, d

    def leg_price(self, tno, k):
        """the open leg's last price now (the live feed), None when not streamed"""
        run = getattr(self, "last_run", None)
        if run is None or tno not in run._trs or k >= len(run._trs[tno]["legs"]):
            return None
        L = run._trs[tno]["legs"][k]
        i = self.leg_inst(L.get("ref"), L.get("script"))
        if i is None:
            return None
        with self.hub.lock:
            v = self.hub.bars.last(2)[i][0]
        return None if v != v else float(v)

    def checklist(self, run, u):
        check = []
        for ci, cs in enumerate(self.s["cases"]):
            for side in ("entry", "exit"):
                c = cs.get(side)
                if not c:
                    continue
                vals, nums = [], []
                for term in c["terms"]:
                    try:
                        vals.append(bool(run.term(term)[u]))
                    except Exception:                            # noqa: BLE001 — a leg-reading term: only inside a trade
                        vals.append(None)
                    nums.append([_num(run, term.get("left"), u), _num(run, term.get("right"), u)])
                whole = run.entry[ci][u] if side == "entry" else (run.exit[ci][u] if run.exit[ci] is not None else None)
                check.append({"case": ci, "side": side, "terms": vals, "values": nums, "joins": c.get("joins") or [],
                              "all": None if whole is None else bool(whole)})
        return check

    def _finish(self, t, hold, stop, mk, run, trades, new, check, rows, now_state):
        op = self.open_min
        now = f"{(t + op) // 60 % 24:02d}:{(t + op) % 60:02d}"
        with self.hub.lock:
            last = self.hub.bars.last(2)
        shown, realized, mtm = [], 0.0, 0.0
        ex = getattr(self, "exec", None)
        for tr in trades:
            if tr.get("em", 0) > t + 1:
                continue
            legs = []
            for k, L in enumerate(tr["legs"]):
                if L.get("em", tr.get("em", 0)) > t + 1:
                    continue
                if L.get("closed_before"):
                    continue
                if ex is not None and tr["no"] in ex.failed:
                    # 2026-12-15 (owner: "why the square off for a leg whose order was never placed?"): Live, a trade not taken — a leg with
                    # no order filled at the broker is shown "not placed" (never open: no Square off, no P&L); one filled and squared off
                    # because the trade was not taken says so. A leg really held (stuck) stays open.
                    r = ex.real.get((tr["no"], k))
                    if r is None or (r.get("unwound") and r.get("state") == "closed"):
                        legs.append({"leg": k, "instrument": L.get("instrument"), "action": L.get("action"), "qty": L.get("qty"), "entry": None,
                                     "entry_time": L.get("entry_time"), "exit": None, "exit_time": None, "pnl": None, "ltp": None, "mtm": None,
                                     "reason": "not placed at the broker" if r is None else "squared off — the trade was not taken",
                                     "failed": True})
                        continue
                done = L.get("xm") is not None and L["xm"] <= t + 1 and L.get("exit") == L.get("exit")
                x = {"leg": k, "instrument": L.get("instrument"), "action": L.get("action"), "qty": L.get("qty"), "entry": L.get("entry"),
                     "entry_time": L.get("entry_time") or ("earlier day" if L.get("carried") else None), "exit": L.get("exit") if done else None, "exit_time": L.get("exit_time") if done else None,
                     "reason": L.get("reason") if done else None, "pnl": L.get("pnl") if done else None, "ltp": None, "mtm": None}
                if done:
                    realized += float(L.get("pnl") or 0.0)
                else:
                    sign = 1.0 if L.get("action") == "buy" else -1.0
                    i = self.leg_inst(L.get("ref"), L.get("script"))
                    p = float(last[i][0]) if i is not None and last[i][0] == last[i][0] else self.price(mk, L.get("ref") or [], t)
                    x["ltp"] = p
                    lv = run._trs[tr["no"]]["legs"][k] if tr["no"] in run._trs and k < len(run._trs[tr["no"]]["legs"]) else None
                    if lv is not None:
                        x.update(sl=lv["sl"], tp=lv["tp"], trails=lv["trails"])
                    if p is not None:
                        x["mtm"] = round((p - float(L["entry"])) * float(L.get("qty") or 0) * sign, 2)
                        if stop:                                 # Stop: square off at the last price now
                            # 2026-12-26 (the written cases): told to the engine as well (event 5). Before, its trade stayed open: "stopped" was
                            # decided again every minute and a Stop ended only when the quant's own exit came; after the day's max loss the
                            # squared-off trade came back on the run page when the price recovered
                            x.update(exit=p, exit_time=now, reason="squared off by you", pnl=x["mtm"], ltp=None)
                            rows.append(("tick", self._closed_at(tr["no"], k, t + 1, p)[0]))
                            new.append(("out", tr["no"], k, t + 1, round(p, hours.DEC), "squared off by you"))
                            realized += x["mtm"]
                            x["mtm"] = None
                        else:
                            mtm += x["mtm"]
                legs.append(x)
            closed = all(x["exit"] is not None or x.get("failed") for x in legs)
            nope = bool(legs) and all(x.get("failed") for x in legs)
            shown.append({"no": tr["no"], "case": tr.get("case"), "entry_time": tr.get("entry_time"),
                          "exit_time": (tr.get("exit_time") if not stop else now) if closed and not nope else None,
                          "pnl": round(sum(float(x["pnl"] or 0) for x in legs), 2) if closed and not nope else None, "open": not closed,
                          "legs": legs, **({"failed": True} if nope else {})})
        # the day's max loss (the deployment's setting): square off now, no new trades today
        ml = (self.row.get("settings") or {}).get("day_max_loss")
        if not stop and ml and realized + mtm <= -float(ml) and any(x["open"] for x in shown):
            self.day_stop = t
            self.day_stop_why = f"The day's max loss (₹{float(ml):,.0f}) was reached — squared off, no new trades today"
            return {**self.step(t, hold=t, stop=True), "day_stop": self.day_stop_why}
        if stop:
            self.disarm()
        else:
            self.arm(run, t, hold, now_state)
        self.seen.update((ekey(e), eprice(e)) for e in new)
        feeds = {v: f["status"] for v, f in self.hub.feed.items() if not resting(f)}
        sp = None
        if self.spot_i is not None and last[self.spot_i][0] == last[self.spot_i][0]:
            sp = round(float(last[self.spot_i][0]), 8 if hours.DELTA else 2)
        fu = round(float(last[self.fut_i][0]), 8 if hours.DELTA else 2) if self.fut_i is not None and last[self.fut_i][0] == last[self.fut_i][0] else None
        return {"minute": t, "time": now, "stored_to": self.last_stored.isoformat(), "held": hold is not None,
                "new": [list(e) for e in new], "trades": shown, "checklist": check, "realized": round(realized, 2), "mtm": round(mtm, 2),
                "pnl": round(realized + mtm, 2), "open": sum(1 for x in shown if x["open"]), "count": sum(1 for x in shown if not x.get("failed")),
                "not_placed": getattr(ex, "not_placed", 0), "rows": rows,
                "prices": {"spot": sp, "fut": fu, "primary": self.hub.primary, "feeds": feeds},
                "watched": len(self.armed), "unwatched": self.unwatched, "alerts": getattr(self, "alerts", []),
                **({"day_stop": self.day_stop_why or "No new trades today"} if self.day_stop is not None else {})}

    def arm_again_only(self, now_state):
        """no step this minute (stale prices): the legs the watcher held stay watched as they were"""
        rows = []
        for (tno, k), a in self.armed.items():
            if not a.get("live", True):
                continue
            r, st = a.get("row"), (now_state or {}).get(tno * 1000 + k)
            if r and st is not None:                              # (as far as the watcher had come: a trailed stop never goes back)
                if not st[3]:
                    continue
                r = list(r)
                r[4], r[11], r[12] = st[0], st[1], st[2]
                a["row"] = r
            rows.append(r)
        rows = [r for r in rows if r]
        if rows:
            self.hub.watch_put(self.id, rows)


def own_reading(s):
    """the numbers of the legs opened by an adjustment that reads a leg's own numbers (its P&L, its price …)"""
    from ..engine.sim import reads_legs
    return {x["no"] for c in s["cases"] for a in c.get("adjustments") or [] if reads_legs(a["when"]) for x in a["actions"] if x["do"] == "open"}


def decided_at59(s, run, trades, D, N, t):
    """the :59 run (minute t running) → what it decided at t: (the entry / opening-adjustment conditions {"e": {case: [v, v_nc]}, "a": {case:
    {adj: [v, v_nc]}}}, the legs entered at t + 1 {(t + 1, leg no): (ref, price)}, their "in" events) — a re-entry, an exit, a stop: not here"""
    g = D * N + t
    c = {"e": {}, "a": {}}
    for ci in range(len(run.entry)):
        v = bool(run.entry[ci][g])
        c["e"][ci] = [v, bool(run.entry_nc[ci][g]) if run.entry_nc[ci] is not None else v]
    for ci, case in enumerate(s["cases"]):
        for k, a in enumerate(case.get("adjustments") or []):
            if run.adj[ci][k] is not None and any(x["do"] == "open" for x in a["actions"]):
                v = bool(run.adj[ci][k][g])
                c["a"].setdefault(ci, {})[k] = [v, bool(run.adj_nc[ci][k][g]) if run.adj_nc[ci][k] is not None else v]
    # 2026-12-31: an adjustment that reads a leg's own numbers waits for the finished candle — its answer at :59 can change in the last second, and then
    # the leg sent was in no later run (nobody would have closed it)
    refs, take, own = {}, set(), own_reading(s)
    for tno, tr in run._trs.items():
        for k, L in enumerate(tr["legs"]):
            if L.get("eg") == g + 1 and not L.get("re") and L.get("no", 1) not in own and L.get("ref") is not None:
                refs[(t + 1, L.get("no", 1))] = (list(L["ref"]), float(L["entry"]))
                take.add((tno, k))
    new = [e for e in engine.events(trades, upto=t + 1) if e[0] == "in" and e[3] == t + 1 and (e[1], e[2]) in take]
    return c, refs, new


def _num(run, o, u):
    """an operand's value at minute u (None for a leg's number or when there is none) — the live board shows it beside the tick / cross"""
    if not o or "leg" in o:
        return None
    try:
        v = float(run.operand(o)[u])
    except Exception:                                            # noqa: BLE001
        return None
    return None if v != v else round(v, hours.DEC)


def session_minute(mkt, now=None):
    return hours.place(mkt, now)


DEPS = {}        # the running deployments of this process (the live service) — read by its /leg_minutes (a trade's chart today)


def rolled(st, held, today):
    """a deployment's first build of a day → (what its state becomes, what its held record becomes; None = unchanged). 2026-12-26 — both are
    handed over once, by their own day (state.day also moves when a build fails or a minute has no prices: the trade held over the night was
    then lost). The trade becomes number 0 (today's own are 1, 2 …), its legs keep their places; a held leg no open trade owns goes to "left"."""
    st, held, day = st or {}, held or {}, today.isoformat()
    carry, patch, h = st.get("carry"), None, None
    if st.get("carry_day") != day and (carry or st.get("carry_in") or st.get("carry_day")):
        if st.get("carry_day") is None and st.get("day") == day:  # (a state from before this rule, already in its day)
            patch = {"carry_day": day}
        else:
            patch = {"carry_day": day, "carry_in": {**carry, "no": 0} if carry else None, "carry": {**carry, "no": 0} if carry else None}
    if held.get("day") and held["day"] < day:
        no = carry.get("no") if carry else None
        legs = held.get("legs") or []
        own = [x for x in legs if no is not None and x["tno"] == no]
        if no is None:                                            # no trade held over the night, but an exit that waits (decided on the session's
            own = list({x["k"]: x for x in reversed(legs) if x.get("due")}.values())          # last close, or the account on hold): out at the open
        start = [{**x, "tno": 0} for x in own]
        h = {"day": day, "start": start, "legs": start, "left": (held.get("left") or []) + [x for x in legs if x not in own],
             **({"acc": held["acc"]} if held.get("acc") else {})}
        if held.get("unknown") and carry:
            h["unknown"] = True
    return patch, h


def roll_day(c, r, today):
    """rolled() for a deployment's row, written at once"""
    patch, h = rolled(r.get("state"), r.get("held"), today)
    if patch is not None or h is not None:
        r["state"], r["held"] = {**(r.get("state") or {}), **(patch or {})}, h if h is not None else r.get("held")
        c.execute("UPDATE live_deployments SET state = state || %s::jsonb, held = coalesce(%s::jsonb, held) WHERE id = %s",
                  (json.dumps(patch or {}, default=str), None if h is None else json.dumps(h, default=str), r["id"]))


KEEP_CARRY = "coalesce((SELECT jsonb_object_agg(key, value) FROM jsonb_each(state) WHERE key IN ('carry', 'carry_in', 'carry_day')), '{}'::jsonb)"


def save(c, k, day, st, stopping=False):
    """one step's result → the deployment's state, its new decisions and the watcher's events → the log; Stop → stopped"""
    keep = {x: v for x, v in st.items() if x not in ("rows", "fix")}
    at = datetime.now(fy.IST).isoformat(timespec="seconds")
    if "checklist" not in keep:
        # a minute that could not step (no live prices, a day not stored …): today's trades, positions and checklist stay on the run page with
        # the reason beside them — never wiped (a feed dropping mid-day must not hide what is open)
        # (a new day's first minute starts a clean state — except the trade held over the night: 2026-12-26)
        c.execute(f"UPDATE live_deployments SET state = CASE WHEN state->>'day' = %s THEN state || %s::jsonb ELSE {KEEP_CARRY} || %s::jsonb END WHERE id = %s",
                  (day.isoformat(), json.dumps({**keep, "at": at}, default=str), json.dumps({**keep, "day": day.isoformat(), "at": at}, default=str), k))
    else:
        c.execute("UPDATE live_deployments SET state = %s::jsonb WHERE id = %s",
                  (json.dumps({**keep, "day": day.isoformat(), "at": at, "error": keep.get("error")}, default=str), k))
    save_rows(c, k, day, st.get("rows") or [])
    for e in st.get("new") or []:
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, %s, %s::jsonb)",
                  (k, day, "paper_" + e[0], json.dumps({"e": e}, default=str)))
    for e in st.get("fix") or []:                                 # the fill price known a minute later (an order made by the clock)
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'paper_fix', %s::jsonb)", (k, day, json.dumps({"e": e}, default=str)))
    if stopping:
        c.execute("UPDATE live_deployments SET status = 'stopped', stopped_at = now(), updated_at = now() WHERE id = %s", (k,))


def save_rows(c, k, day, rows):
    for kind, det in rows:
        c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, %s, %s::jsonb)", (k, day, kind, json.dumps(det, default=str)))


async def run(hub, stop, pool):
    """lens-live's loop for the deployments: each minute (hub.DECIDE: at :00.4 on the completed minute — the default —, or at :59) every running
    (or paused / stopping) deployment of a market in session takes a step; between steps the stop watcher's events are logged (every 250 ms)"""
    from . import hub as hub_mod
    import asyncio
    from ..engine.runner import lot_sizes
    from . import hours
    from .later import forever, spawn, writer
    deps, failed, db = DEPS, {}, writer(pool)
    moving, inside = set(), set()                                 # quants changing their broker account now (move_account) · built or stepping this moment
    known = {"rows": []}                                          # the deployments as last read: the minutes go on with them while the database is away

    async def ask(fn, secs=8.0):
        """fn(connection) on a thread → its answer (an error when the database gives none within `secs`: a minute never waits for it)"""
        def go():
            with pool.connection() as c:
                return fn(c)
        return await asyncio.wait_for(asyncio.to_thread(go), secs)

    def boot(c):
        c.execute("UPDATE live_commands SET status = 'failed', done_at = now(), result = 'Lens Live was restarted while it worked on this — look at it again, "
                  f"then ask again if it was not done' WHERE status = 'working' AND dep_id IN (SELECT id FROM live_deployments WHERE {MINE})")
    db.put(lambda c: c.execute(SCHEMA))
    db.put(boot)
    db.put(lambda c: c.execute(f"UPDATE live_deployments SET ready_at = NULL WHERE ready_at IS NOT NULL AND {MINE}"))   # a fresh start: "Starting" until built again

    async def watch():
        """the watcher's exits → the log at once (and kept for the next step's replay)"""
        while not stop.is_set():
            await asyncio.sleep(0.25)
            try:
                hub.flush()
                todo = []
                for k, d in list(deps.items()):
                    evs = hub.wq.pop(k, None)
                    if evs:
                        rows = d.absorb(evs)
                        if rows:
                            todo.append((k, d.today, rows))
                            if getattr(d, "exec", None) is not None:
                                d.exec.go(d.exec.on_ticks(rows))
                    rows = d.linked()                             # "when leg 1 is out, close leg 2": this second, not at the minute's close
                    if rows:
                        todo.append((k, d.today, rows))
                        if getattr(d, "exec", None) is not None:
                            d.exec.go(d.exec.on_ticks(rows))
                for x in todo:                                    # (written behind: a slow database never keeps a touched stop waiting)
                    db.put(lambda c, x=x: save_rows(c, *x))
            except Exception:                                    # noqa: BLE001
                traceback.print_exc()

    async def sleep_to(ts):
        while not stop.is_set() and time.time() < ts:
            await asyncio.sleep(min(1.0, max(0.001, ts - time.time())))

    def entry_at(d):
        return str((d.row.get("settings") or {}).get("entry_at") or "59")

    async def phase(name, m0):
        try:
            await one_minute(name, m0)
        except Exception:                                        # noqa: BLE001
            traceback.print_exc()

    async def minutes():
        """owner 2026-12-14 ("exact backtest and fast · entries at :59, :00 or :01"): each minute — :45 the deployments made ready (built,
        their orders' desks started), :59 the entries of the "59" deployments (the running candle), :00 + LENS_CLOSE_MS (50 ms) every
        deployment on the finished candle (exits always; the "00" entries), :01 the "01" entries. The orders go before anything is written"""
        if hub_mod.DECIDE != "close":                             # the old way (LENS_DECIDE=59: every candle frozen at its :59)
            while not stop.is_set():
                await asyncio.sleep(max(0.05, 59.0 - (time.time() % 60)))
                await phase("old59", (time.time() // 60) * 60)
                await asyncio.sleep(1.2)
            return
        close_s = float(os.environ.get("LENS_CLOSE_MS", "50")) / 1000
        while not stop.is_set():
            m0 = (time.time() // 60) * 60                         # this minute's start (its candle closes at m0 + 60)
            if time.time() - m0 < 45:
                await sleep_to(m0 + 45)
                await phase("prep", m0)
            if any(entry_at(d) == "59" for d in deps.values()):
                await sleep_to(m0 + 59)
                await phase("peek", m0)
            await sleep_to(m0 + 60 + close_s)
            await phase("close", m0)
            if any(entry_at(d) == "01" for d in deps.values()):
                await sleep_to(m0 + 61)
                await phase("late", m0)
            await sleep_to(m0 + 61.2)

    async def one_minute(ph="close", m0=None):
        """one phase of minute m0 (see minutes)"""
        t0 = time.time()
        when = datetime.fromtimestamp(m0 + 30, fy.IST)              # the minute deciding (closing at m0 + 60)
        today = hours.day(when)
        if ph == "peek":
            await peek_all(when, today, t0)
            return
        if ph == "late":
            await step_all(when, today, t0, ph, None)
            return
        if ph == "close":
            hub.flush()
            hub.minute(time.time())                               # the ended minute closed and kept (the service's own :00.3 close may come later)
        elif ph == "old59":
            hub.flush()
            hub.snap59(time.time())                               # the :59 freeze — every deployment decides on the same bars
        if ph == "prep":                                          # what was decided so far is stored before a deployment is built from it
            await db.flush(5)
        try:
            rows = known["rows"] = await ask(lambda c: c.execute("SELECT * FROM live_deployments WHERE status IN ('running', 'paused', 'stopping') AND mode IN "
                                                                 "('paper', 'live') AND " + MINE).fetchall(), 8.0 if ph == "prep" else 2.0)
        except Exception as e:                                    # noqa: BLE001 — the database is away: this minute with what is known
            print(f"deployments not read ({type(e).__name__}) — going on with the last ones known", flush=True)
            rows = known["rows"]
        want = {r["id"]: r for r in rows}
        handed = {}
        for k in list(deps):
            if k in moving:
                continue
            if (k not in want or deps[k].row["updated_at"] != want[k]["updated_at"] or deps[k].today != today
                    or (deps[k].gap and time.time() - deps[k].built > 300)):
                ex = getattr(deps[k], "exec", None)
                if k in want and ex is not None and ex.working():
                    # 2026-12-26: paused / edited while its entry or exit was on its way — built again only when that is done (the new one cancelled
                    # the old one's orders and both went on working for the same leg). Its pause / Stop counts at once all the same (step_all)
                    since = deps[k].__dict__.setdefault("rebuild_since", time.time())
                    if time.time() - since < 900:
                        continue
                d = deps.pop(k)
                if k in want and ex is not None and d.row["mode"] == "live" and want[k]["account_id"] != d.row["account_id"]:
                    ex.release()                                  # its account was changed in the database (the API while this service did not answer)
                rows_ = d.absorb(hub.wq.pop(k, None) or [])       # its events not taken yet are logged by it (it knows the legs)
                if rows_:
                    db.put(lambda c, x=(k, d.today, rows_): save_rows(c, *x))
                if k not in want or want[k]["status"] not in ("running", "paused", "stopping"):
                    d.disarm()
                    ex = getattr(d, "exec", None)
                    if ex is not None:                            # 2026-12-14: stopped / deleted → its running exits end, nothing more sent
                        left = [f"{L.qty} × {L.c.tsym}" for x, L in ex.desk.legs.items() if x.startswith(f"{k}:") and L.qty > 0]
                        if left:                                  # 2026-12-26: said — before, a position could stay behind without a word
                            from . import notify
                            notify.left_behind(k, d.row.get("name"), d.row.get("user_id"), left)
                        ex.desk.forget(k)
                elif d.today == today:
                    handed[k] = d.armed                           # rebuilt in the day (a pause …): the new one knows the watched legs
        for k, r in want.items():
            # (one that holds a position is tried again every minute, the others every two)
            if k not in deps and k not in moving and failed.get(k, 0) < time.time() - (25 if (r.get("held") or {}).get("legs") else 110):
                if handed.get(k):                                 # its stop watcher goes on until the new one has taken over
                    hub.watch_put(k, [a["row"] for a in handed[k].values() if a.get("live", True) and a.get("row")])
                inside.add(k)
                try:
                    if not await db.flush(10):
                        raise RuntimeError("the database does not answer")

                    def build(r=r, k=k):
                        with pool.connection() as c:              # (its row as it is NOW: what was just stored is in it)
                            r.update(c.execute("SELECT * FROM live_deployments WHERE id = %s", (k,)).fetchone() or {})      # (its account too)
                            roll_day(c, r, today)
                        with pool.connection() as c:
                            d = Deployment(r, hub, c)
                            d.lots = lot_sizes(c)
                            ev = c.execute("SELECT kind, detail FROM live_events WHERE dep_id = %s AND day = %s AND (kind LIKE 'paper_%%' OR kind IN "
                                           "('tick', 'pin')) ORDER BY id", (k, today)).fetchall()
                            lost = [x["detail"] for x in c.execute("SELECT detail FROM live_events WHERE dep_id = %s AND day = %s AND kind = 'live_failed' "
                                                                   "ORDER BY id", (k, today)).fetchall()]
                        return d, ev, lost
                    d, ev, lost = await asyncio.to_thread(build)
                    d.seen = {ekey(x["detail"]["e"]): eprice(x["detail"]["e"]) for x in ev if x["kind"] in ("paper_in", "paper_out", "paper_fix")}
                    d.load_pins([x["detail"] for x in ev if x["kind"] == "pin"])
                    d.load_ticks([x for x in ev if x["kind"] == "tick"])
                    d.armed = handed.get(k, d.armed)
                    # Live: the account's desk and this deployment's orders (a held position is protected also while it cannot trade)
                    if r["mode"] == "live" and (not d.why or (r.get("held") or {}).get("legs")):
                        d.exec = await live_exec(d, r)
                    if getattr(d, "exec", None) is not None:
                        hard = [x for x in lost if not x.get("void")]
                        d.exec.not_placed = len(lost)
                        await d.exec.recover([int(x["tno"]) for x in hard])   # what it holds at the broker (after a restart, or a rebuild)
                        for x in lost:                            # 2026-12-15: entries not taken that it waited past — dropped again
                            if x.get("void"):
                                d.exec.voids += 1
                                d.void_q.append((int(x["t"]), x.get("case"), int(x["tno"]), int(x.get("upto", int(x["t"]) + 1))))
                        if hard and d.day_stop is None:           # a trade not taken earlier today that stopped the day: still no new trades
                            d.day_stop = min(int(x.get("t") or 0) for x in hard)
                            d.day_stop_why = (f"No new trades today: trade {hard[0]['tno']} was not taken ({hard[0]['why']})" if hard[0].get("why")
                                              else "No new trades today: a trade was not taken earlier today")
                    deps[k] = d
                    failed.pop(k, None)
                    # shown on the run page at once (not only from 09:15): why it cannot trade, or nothing
                    x = (json.dumps({"error": d.why, "day": today.isoformat()} if d.why else {}), k)
                    db.put(lambda c, x=x: c.execute("UPDATE live_deployments SET state = (state - 'error') || %s::jsonb, ready_at = now() WHERE id = %s", x))
                except Exception as e:                           # noqa: BLE001
                    failed[k] = time.time()
                    x = (json.dumps({"error": f"{type(e).__name__}: {e}"[:300], "day": today.isoformat()}), k)
                    db.put(lambda c, x=x: c.execute("UPDATE live_deployments SET state = state || %s::jsonb WHERE id = %s", x))
                    traceback.print_exc()
                    if r["mode"] == "live" and (r.get("held") or {}).get("legs"):
                        from . import notify
                        notify.send(f"{r['name']} #{k} could not start and HOLDS a position ({', '.join(x['tsym'] for x in r['held']['legs'])}) — Lens tries "
                                    f"again every minute; until then watch it at the broker: {type(e).__name__}: {e}"[:400], key=f"build:{k}", uid=r.get("user_id"))
                finally:
                    inside.discard(k)
        for dk in desks.values():                                 # every quant's legs are known: the account's positions may be compared with them
            dk.ready = True
        if ph == "prep":
            return
        await step_all(when, today, t0, ph, want)

    async def step_all(when, today, t0, ph, want):
        """every deployment's step on the finished candle (late: only the "01" ones, their entries) — the orders sent first, then saved"""
        if want is None:                                          # (a second after the minute's own reading)
            want = {r["id"]: r for r in known["rows"] if r["status"] == "running"}
        for k, d in list(deps.items()):
            if k not in want or (ph == "late" and entry_at(d) != "01") or k in moving or deps.get(k) is not d:
                continue
            r = want[k]
            t = session_minute(d.mkt, when)
            N = hours.MINUTES[d.mkt]
            stopping = r["status"] == "stopping"
            if not hours.in_session(d.mkt, when) or not 0 <= t < N:
                held = bool((r.get("state") or {}).get("carry")) and d.s["options"].get("positional")
                if stopping and not held:                        # outside the session nothing is open (intraday): stopped at once; a
                    # positional trade held overnight is squared off at the next session's first step instead
                    ex = getattr(d, "exec", None)
                    if ex is not None and ex.holding():
                        ex.alert("Stopped, but the session ended before everything was closed: "
                                 + (", ".join(f"{q} × {s}" for s, q in ex.expected().items()) or "what is held is not known")
                                 + " — check the broker and close it there")
                    d.disarm()
                    db.put(lambda c, k=k: c.execute("UPDATE live_deployments SET status = 'stopped', stopped_at = now(), updated_at = now() WHERE id = %s "
                                                    "AND status = 'stopping'", (k,)))
                continue
            hold = r["hold_minute"] if r["hold_day"] == today else (-1 if r["status"] == "paused" else None)
            inside.add(k)
            try:
                st = await asyncio.to_thread(d.step, t, hold, stopping, ph == "close" and entry_at(d) == "01")
            except Exception as e:                               # noqa: BLE001
                traceback.print_exc()
                st = {"error": f"{type(e).__name__}: {e}"[:300], "rows": getattr(e, "rows", None) or []}
                from . import notify
                notify.send(f"{r['name']} #{k} could not take its step: {st['error']}", key=f"step:{k}", uid=r.get("user_id"))
                notify.inbox(r.get("user_id"), "safety", "step", f"{r['name']}: could not take its step", {"text": st["error"]}, {"dep": k},
                             key=f"step-{k}-{today}", sev="warn")
            finally:
                inside.discard(k)                                 # (its orders and its saving below start in the same moment: no await in between)
            ex = getattr(d, "exec", None)
            # Stop is finished when nothing is held any more (an exit still working or waiting is not forgotten: 2026-12-26) — asked before this step's
            # own orders start (they count as working), and never in a step that has some
            over = stopping and not st.get("stale") and not st.get("new") and not (ex is not None and (ex.holding() or ex.working())) and not (d.why and d.carry_in)
            if ex is not None and not st.get("error"):
                ex.go(ex.on_step(st))                             # the orders first (they run beside the next steps; an entry may wait 2 minutes)
            st["ms"] = {"phase": ph, "decided": round((time.time() - t0) * 1000), "at": round((time.time() % 60) * 1000)}
            db.put(lambda c, x=(k, today, st, over): save(c, *x))    # (written behind, in order: later.py)
        if deps:
            for b in MINUTE.values():                             # the minute's shared work is done: let it go, and give the memory back
                b.update(mk={}, ind={}, run={})
            await asyncio.to_thread(trim)

    async def peek_all(when, today, t0):
        """xx:59: the "59" deployments' new entries on the running candle — sent at once, then their :59 decisions written"""
        try:                                                      # (paused a moment ago = no entry; the database away = as known at :45)
            want = {r["id"]: r for r in await ask(lambda c: c.execute("SELECT id, status, hold_day, hold_minute FROM live_deployments WHERE status = 'running' "
                                                                      "AND mode IN ('paper', 'live') AND " + MINE).fetchall(), 0.7)}
        except Exception:                                        # noqa: BLE001
            want = {r["id"]: r for r in known["rows"] if r["status"] == "running"}
        for k, d in list(deps.items()):
            if k not in want or entry_at(d) != "59" or d.today != today or k in moving or deps.get(k) is not d:
                continue
            r = want[k]
            t = session_minute(d.mkt, when)
            if not hours.in_session(d.mkt, when) or not 0 <= t < hours.MINUTES[d.mkt] - 1:
                continue
            hold = r["hold_minute"] if r["hold_day"] == today else None
            inside.add(k)
            try:
                st, rows = await asyncio.to_thread(d.peek, t, hold)
            except Exception:                                    # noqa: BLE001 — the entry then comes at :00 on the finished candle
                traceback.print_exc()
                continue
            finally:
                inside.discard(k)
            if st is None:
                continue
            ex = getattr(d, "exec", None)
            if ex is not None and st["new"]:
                ex.go(ex.on_step(st))
            st["ms"] = {"phase": "peek", "decided": round((time.time() - t0) * 1000), "at": round((time.time() % 60) * 1000)}
            db.put(lambda c, x=(k, today, rows + [("paper_in", {"e": e, "at59": True}) for e in st["new"]]): save_rows(c, *x))

    desks = {}
    priced = {}

    def trading(exch, grace=0):
        """is this exchange trading now (or closed less than `grace` minutes ago)? A weekday without one price today = a holiday"""
        m = hours.of_exch(exch)
        n = hours.now_ist()
        if not hours.in_session(m, n) and not hours.in_session(m, n - timedelta(minutes=grace)):
            return False
        at, yes = priced.get(m, (0.0, False))
        if time.time() - at > 5:
            idx = [i for i, mm in hub.mkt.items() if mm == m]
            with hub.lock:
                yes = bool(idx) and bool((hub.bars.last(2)[idx, 2] > 0).any())
            priced[m] = (time.time(), yes)
        return yes

    def open_desk(acc, shadow, dkey):
        """the order desk of an account (or a shadow quant's private one), started"""
        from . import accounts
        from .orders import Desk
        aid = acc["id"]
        if shadow:
            from .brokers.sim import Shadow

            def tsym_ltp(tsym):
                if hours.DELTA:
                    i = next((x["i"] for x in hub.inst if x.get("symbol") == tsym and x["kind"] != "INDEX"), None)
                    with hub.lock:
                        v = hub.bars.last(2)[i][0] if i is not None else float("nan")
                    return None if v != v else float(v)
                with pool.connection() as c4:
                    row = c4.execute(f"SELECT fyers FROM live_instruments WHERE day = (SELECT max(day) FROM live_instruments) AND "
                                     f"{'shoonya' if acc['broker'] == 'shoonya' else 'flattrade'} = %s", (tsym,)).fetchone()
                i = hub.by_fyers.get(row["fyers"]) if row else None
                if i is None:
                    return None
                with hub.lock:
                    v = hub.bars.last(2)[i][0]
                return None if v != v else float(v)
            n = Shadow(tsym_ltp)
        else:
            n = accounts.broker_of(acc)

        def ltp(con):
            if con.inst is None:
                return None
            with hub.lock:
                v = hub.bars.last(2)[con.inst][0]
            return None if v != v else float(v)

        def age(con):
            if con.inst is None:
                return None
            with hub.lock:
                at = hub.bars.last(2)[con.inst][2]
            return time.time() - at / 1000 if at > 0 else None

        def on_event(kind, det):
            tag = str(det.get("key") or det.get("tag") or "")
            if kind == "alert":
                from . import notify
                notify.send(f"{acc['broker'].title()} {acc['client_id']}{' (shadow)' if shadow else ''}: {det.get('text')}", uid=acc.get("user_id"))
            dep = int(tag.split(":")[0]) if tag.split(":")[0].isdigit() else None
            row = (dep, kind, tag or None, det.get("oid"), json.dumps(det, default=str))
            q = f"INSERT INTO live_orders (day, account_id, dep_id, kind, tag, oid, detail) VALUES ('{hours.day()}', %s, %s, %s, %s, %s, %s::jsonb)"
            # (2026-12-14: the account removed → still logged, without its id)
            db.put(lambda c: c.execute(q, (aid,) + row), lambda c: c.execute(q, (None,) + row))

        desk = Desk(n, ltp, on_event=on_event, relogin=None)   # 2026-12-14: never signs in again by itself
        desk.aid, desk.shadow, desk.hours, desk.age = aid, shadow, trading, age
        desk.clock = lambda exch: hours.in_session(hours.of_exch(exch))
        desk.session_at = (acc.get("public") or {}).get("session_at")
        if not shadow:
            def on_halt(why, aid=aid, desk=desk):
                x = (json.dumps({"halted": {"why": why, "at": datetime.now(fy.IST).isoformat(timespec="seconds")}}), aid)
                desk.flag_seen = False                       # (guard_accounts: resumed only after this stop was seen in the database)
                db.put(lambda c: c.execute("UPDATE live_accounts SET public = public || %s::jsonb WHERE id = %s", x))
            desk.on_halt = on_halt

            async def renew(old, aid=aid, desk=desk):
                """the client's session has ended: did somebody sign in again (Lens's row has a newer one)? The page writes it a moment after
                the broker made it — looked at for 4 seconds"""
                for _ in range(9):
                    if desk.b is not old:
                        return True
                    r = await ask(lambda c: c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone(), 3.0)
                    pub = (r or {}).get("public") or {}
                    if r and pub.get("session_at") != desk.session_at and "session" in (r.get("sealed") or {}) and r.get("status") == "connected":
                        desk.b, desk.session_at = await asyncio.to_thread(accounts.broker_of, r), pub.get("session_at")
                        return True
                    await asyncio.sleep(0.5)
                return False
            desk.renew = renew
            h = (acc.get("public") or {}).get("halted")
            if h:
                desk.halted = (h.get("why") if isinstance(h, dict) else str(h)) or "stopped"
                desk.flag_seen = True

        def on_protect(key, which, q, avg):
            dd = deps.get(int(key.split(":")[0]))
            if dd is not None and getattr(dd, "exec", None) is not None:
                dd.exec.protect_filled(key, which, q, avg)
        desk.on_protect = on_protect

        def on_adopted(key, q):
            dd = deps.get(int(key.split(":")[0]))
            if dd is not None and getattr(dd, "exec", None) is not None:
                dd.exec.adopted(key, q)
        desk.on_adopted = on_adopted
        desk.ready = False                                    # (until the other quants of this account are built too: minute())
        desk.start()
        desks[dkey] = desk

    async def left_desks():
        """after a restart: an account a quant moved away from today (swap.py) while it held a trade there has no quant any more, but the stop it left
        there must still go once the owner has closed the position → its desk again, only to look after that"""
        rows = await ask(lambda c: c.execute("SELECT DISTINCT ON (o.account_id, o.detail->>'key') o.account_id, o.detail, a.broker FROM live_orders o JOIN "
                                             "live_accounts a ON a.id = o.account_id WHERE o.day = %s AND o.kind = 'exit' AND o.detail ? 'moved' AND a.broker "
                                             + ("=" if hours.DELTA else "<>") + " 'delta'", (hours.day(),)).fetchall(), 10.0)
        for r in rows:
            aid, m = r["account_id"], r["detail"]
            if aid not in desks:
                acc = await ask(lambda c: c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone(), 10.0)
                if acc is None or aid in desks:
                    continue
                open_desk(acc, False, aid)
                if not await desks[aid].refresh_all():           # (its orders of before the restart: the whole book)
                    desks[aid].__dict__["unread"] = True
                desks[aid].ready = True
            rel = desks[aid].__dict__.setdefault("released", {})
            rel[m["tsym"]] = rel.get(m["tsym"], 0) + (int(m["closed"]) if m["side"] == "B" else -int(m["closed"]))

    async def live_exec(d, r):
        """the account's desk (one per account, started once) and the deployment's order layer"""
        from .execute import Exec
        aid = r["account_id"]
        acc = await ask(lambda c: c.execute("SELECT * FROM live_accounts WHERE id = %s", (aid,)).fetchone(), 35.0)
        if acc is None:                                          # 2026-12-26: the account removed under a running quant — said, not a crash
            if aid in desks:
                desks[aid].halt("the broker account was removed from Lens", persist=False)
            d.gap = d.gap or ["account"]                         # (looked at again every 5 minutes)
            d.why = "Its broker account was removed from Lens — connect the account again (Brokers) and choose it in this quant's settings"
            legs = ", ".join(x["tsym"] for x in (r.get("held") or {}).get("legs") or [])
            if legs:
                from . import notify
                notify.send(f"{r['name']} #{d.id}: its broker account was removed from Lens while {legs} was still held — Lens cannot send anything for it: check "
                            "the broker and close it there", key=f"gone:{d.id}", every=6 * 3600, uid=r.get("user_id"))
            elif {e[1:3] for e in d.seen if e[0] == "in"} - {e[1:3] for e in d.seen if e[0] == "out"}:              # 2026-12-31 (world case 30010427): bought in the second before a restart, the account removed meanwhile —
                from . import notify                             # no record of what is held, and nothing was said
                notify.send(f"{r['name']} #{d.id}: its broker account was removed from Lens after it entered a trade today — Lens cannot see whether something is still held: "
                            "check the broker and close it there", key=f"gone:{d.id}", every=6 * 3600, uid=r.get("user_id"))
            return None
        shadow = bool((r.get("settings") or {}).get("shadow"))
        dkey = f"shadow:{r['id']}" if shadow else aid              # a shadow deployment has its own private book
        if dkey not in desks:
            open_desk(acc, shadow, dkey)
        desks[dkey].use(d.id)                                    # 2026-12-17: the account's caps grow with the deployments on it
        return Exec(d, desks[dkey], pool, acc)

    async def reconcile():
        """every 15 s: each account's positions at the broker vs what Lens holds there (only the symbols Lens trades) → an alert; and both
        feeds silent in the session → an alert"""
        from . import hours, notify
        last, left = {}, False
        quiet = [0.0, 0]                                         # [since when no prices, told the Inbox]
        while not stop.is_set():
            await asyncio.sleep(15)
            if not left:
                try:
                    await left_desks()
                    left = True
                except Exception:                                # noqa: BLE001 — the database is away: at the next check
                    traceback.print_exc()
            # 2026-12-11 (owner: "MCX is sometimes closed in the morning and opens only in the evening — handle it automatically"): per market
            # with deployments, in its session: not one price today since its open (15 min) = closed today (a holiday / MCX evening-only) →
            # ONE message a day, no alarm; prices that came and then stopped for 2 minutes = the feeds → the alert, every 10 minutes
            with hub.lock:
                rec = hub.bars.last(2)[:, 2].copy()
            used = {getattr(d, "mkt", "NSE") for d in deps.values()}
            for m in sorted(used):
                if not hours.in_session(m):
                    continue
                idx = [i for i, mm in hub.mkt.items() if mm == m]
                newest = float(np.nanmax(rec[idx])) / 1000 if idx else 0.0
                nowm = hours.now_ist()
                since_open = hours.place(m, nowm)
                if not newest:
                    if since_open >= 15:
                        notify.send(f"No {m} prices since the open ({since_open} min) — {m} looks closed today (a holiday"
                                    + (", or MCX opening only for its evening session" if m == "MCX" else "")
                                    + "). Lens starts by itself on the first price. If it is NOT a holiday, check the feeds in Lens admin.",
                                    key=f"closed-{m}-{nowm.date()}", every=86400)
                        notify.inbox("admins", "system", "feeds", f"No {m} prices since the open", {"text": f"No {m} prices for {since_open} "
                                     "minutes since the open — a holiday? If not, check the feeds in Lens admin."}, key=f"closed-{m}-{nowm.date()}", sev="warn")
                elif time.time() - newest > 120:
                    if not quiet[0]:
                        quiet[0] = time.time()
                    notify.send(f"No live {m} prices for {int(time.time() - newest) // 60} min from any vendor — no decisions are being taken "
                                f"({feeds_say(hub)})", key=f"feeds-down-{m}")
                    if not quiet[1]:
                        quiet[1] = 1
                        notify.inbox("admins", "system", "feeds", f"No live {m} prices from any vendor", {"text": "No decisions are being taken "
                                     f"until prices come back ({feeds_say(hub)})."}, key=f"feeds-down-{m}-{nowm.date()}", sev="alert")
                elif quiet[0]:
                    quiet[0] = 0.0
                    notify.send("Live prices are back", key="feeds-back")
                    if quiet[1]:
                        quiet[1] = 0
                        from .. import inbox as _ib
                        x = (f"feeds-down-{m}-{nowm.date()}", f"Live {m} prices are back ✓", "back")
                        db.put(lambda c, x=x: _ib.resolve_admins(c, *x))
            for dk, desk in list(desks.items()):
                if desk.__dict__.get("unread") and await desk.refresh_all():
                    desk.unread = False
                live = {L.c.exch for L in desk.legs.values() if desk.trading(L.c.exch)}
                if not live:                                     # out of the session the position book says nothing (reset at night)
                    last.pop(dk, None)
                    if desk.ready and (desk._resting() or desk.__dict__.get("released") or desk.__dict__.get("after")):      # (no leg here, but a stop of a deleted / moved quant: case 46612)
                        await desk.refresh()                      # (nobody else reads this book now: it may have been filled meanwhile)
                        got, _ = await desk.read_positions()
                        if got is not None:
                            await desk.sweep(got)
                    continue
                want = {}
                for d in deps.values():
                    ex = getattr(d, "exec", None)
                    if ex is not None and (f"shadow:{d.id}" == dk if ex.s.get("shadow") else ex.acc["id"] == dk):
                        for t, q in ex.expected().items():
                            want[t] = want.get(t, 0) + q
                syms = {L.c.tsym for L in desk.legs.values() if L.c.exch in live}
                res = await desk.reconcile(want)
                if res.get("got") is not None:                   # closed by hand at the broker → those legs closed, their stops cancelled
                    gone = await desk.sync_positions(res["got"])
                    await desk.sweep(res["got"])
                    for d in deps.values():                      # (a part closed by hand is kept at once too)
                        if getattr(getattr(d, "exec", None), "desk", None) is desk:
                            d.exec.keep()
                    if gone:
                        for d in deps.values():
                            ex = getattr(d, "exec", None)
                            if ex is not None:
                                ex.closed_by_hand(gone)
                        res = await desk.reconcile({t: v for t, v in want.items()})
                diff = {t: v for t, v in (res.get("diff") or {}).items() if t in syms}
                rel = desk.__dict__.get("released") or {}         # (left there by a quant that moved to another account: the owner closes it)
                diff = {t: v for t, v in diff.items() if not rel.get(t) or v[1] - v[0] != rel[t]}
                if any(L.busy or L.entering for L in desk.legs.values()):
                    continue                                     # (orders on their way: compared at the next check)
                if diff and diff != last.get(dk):
                    for d in deps.values():
                        ex = getattr(d, "exec", None)
                        if ex is not None and (f"shadow:{d.id}" == dk if ex.s.get("shadow") else ex.acc["id"] == dk):
                            ex.alert("The broker's positions differ from Lens's: " + ", ".join(f"{t}: Lens {a}, broker {b}" for t, (a, b) in diff.items()))
                last[dk] = diff

    async def guard_accounts(_accs):
        """2026-12-14 (the owner removed the account, signed out, stopped and deleted the quant — and orders still went out): each real
        account's order desk follows its row every 2 s — removed → stopped for good; signed out in Lens → stopped; "Stop all orders" →
        stopped; "Resume orders" (the flag cleared) → sending again with the current session; a new sign-in → the new session used"""
        real = {k: dk for k, dk in desks.items() if not getattr(dk, "shadow", False)}
        if not real:
            return
        rows = {r["id"]: r for r in await ask(lambda c: c.execute("SELECT id, broker, client_id, status, sealed, public FROM live_accounts WHERE id = ANY(%s)",
                                                                  (list(real),)).fetchall())}
        for aid, dk in real.items():
            r = rows.get(aid)
            if r is None:
                dk.halt("the broker account was removed from Lens", persist=False)
                continue
            pub = r.get("public") or {}
            if pub.get("halted"):
                h = pub["halted"]
                dk.halt((h.get("why") if isinstance(h, dict) else str(h)) or "Stop all orders", persist=False)
                dk.flag_seen = True
                continue
            if dk.halted and not getattr(dk, "flag_seen", False):  # stopped here but not yet in the database: written now (never resumed
                if dk.on_halt and time.time() - getattr(dk, "told_db", 0) > 5:     # by a failed write)
                    dk.told_db = time.time()
                    dk.on_halt(dk.halted)
                continue
            signed = "session" in (r.get("sealed") or {}) and r.get("status") == "connected"
            if not signed:                                        # no session in Lens: orders wait (nothing could go out anyway) and go
                if not dk.paused:                                 # out again after the next sign-in — a pause, not a stop
                    dk.paused = "the broker account is signed out in Lens"
                    dk.ev("alert", text="Orders wait — the broker account is signed out in Lens. They can go out again after the next sign-in.")
                continue
            if dk.paused:                                         # signed in again: the new session
                dk.paused = None
                dk.b = await asyncio.to_thread(_accs.broker_of, r)
                dk.session_at = pub.get("session_at")
                dk.ev("alert", text="Signed in again — Lens can send orders for this account again.")
                dk.kick_waiting()
            if dk.halted:                                         # the owner cleared the flag (Resume orders): sending again, a fresh session
                dk.resume(await asyncio.to_thread(_accs.broker_of, r))
                dk.flag_seen = False
                dk.session_at = pub.get("session_at")
                continue
            if pub.get("session_at") != getattr(dk, "session_at", None):   # signed in again (Connect): the new session
                dk.b = await asyncio.to_thread(_accs.broker_of, r)
                dk.session_at = pub.get("session_at")

    async def do_commands():
        """the page's requests (live_commands, owner 2026-12-14): each done ONCE, now — a request older than 2 minutes is never acted on (it
        expires with a note), one for a deployment this service is not running fails in words"""
        def take(c):
            c.execute("UPDATE live_commands SET status = 'failed', done_at = now(), result = 'Not picked up within 2 minutes — nothing was done' "
                      f"WHERE status = 'pending' AND at < now() - interval '2 minutes' AND dep_id IN (SELECT id FROM live_deployments WHERE {MINE})")
            return c.execute("UPDATE live_commands SET status = 'working' WHERE id IN (SELECT id FROM live_commands WHERE status = 'pending' "
                             f"AND dep_id IN (SELECT id FROM live_deployments WHERE {MINE}) ORDER BY id LIMIT 20) RETURNING id, dep_id, kind, detail").fetchall()
        for cmd in await ask(take, 35.0):                         # (each on its own: a square off takes seconds, the account's Stop must not wait for it)
            spawn(one_command(cmd))

    async def move_account(k, to):
        """owner 2026-12-27 ("it is just the account swap"): a quant → another broker account, without a stop and a start (swap.py). Its orders on the
        way are finished first; from then on it takes no step here until it is built again on the new account (the next minute)"""
        from .. import session
        from . import hours, swap
        end = time.monotonic() + 150
        # 2026-12-27 (case 5001233: 20 left at the old broker without a word): just started, or the broker's order book not read yet → what it holds is not
        # known. It is built and read first; only what cannot be read in time goes on (swap.move then refuses it while an order's end is unknown)
        wait = time.monotonic() + 100
        row = await ask(lambda c: c.execute("SELECT status, strategy->>'index' AS idx FROM live_deployments WHERE id = %s", (k,)).fetchone(), 10.0) or {}
        mkt = session.market(row["idx"]) if row.get("idx") else "NSE"
        while row.get("status") in ("running", "paused") and time.monotonic() < wait and hours.in_session(mkt):
            d = deps.get(k)
            ex = getattr(d, "exec", None)
            if d is not None and (ex is None or not ex.unread or ex.desk.blocked):       # (blocked = not signed in: nothing will read it now)
                break
            await asyncio.sleep(0.5)
        moving.add(k)
        try:
            while True:
                d = deps.get(k)
                ex = getattr(d, "exec", None)
                if d is not None and k not in inside:
                    rows = d.absorb(hub.wq.pop(k, None) or [])    # (a stop touched this moment: its exit goes out first)
                    if rows:
                        db.put(lambda c, x=(k, d.today, rows): save_rows(c, *x))
                        if ex is not None:
                            ex.go(ex.on_ticks(rows))
                if k not in inside and not (ex is not None and ex.working()):
                    if not await db.flush(10):
                        return False, "The database did not answer — nothing was changed, try again in a minute"
                    if deps.get(k) is d and k not in inside and not hub.wq.get(k) and not (ex is not None and ex.working()):
                        break                                     # (nothing changed while the last writes were finished)
                if time.monotonic() > end:
                    return False, "An order of this quant is still on its way at the old broker — nothing was changed, try again in a minute"
                await asyncio.sleep(0.2)
            held, px = ex.held_now() if ex is not None else (None, {})
            armed = d.armed if d is not None else {}
            if d is not None:
                del deps[k]
                d.disarm()
            priced = d.ever_priced() if d is not None else None

            def write(c):
                uid = c.execute("SELECT user_id FROM live_deployments WHERE id = %s", (k,)).fetchone()
                return swap.move(c, k, uid["user_id"] if uid else None, to, held, px, priced, now=datetime.now(fy.IST))
            try:
                got = await ask(write, 30.0)
            except Exception as e:                               # noqa: BLE001
                at = None
                if not isinstance(e, swap.No):
                    traceback.print_exc()
                    try:                                         # (an answer that came too late: was it written?)
                        at = await ask(lambda c: c.execute("SELECT account_id FROM live_deployments WHERE id = %s", (k,)).fetchone(), 10.0)
                    except Exception:                            # noqa: BLE001
                        pass
                if not at or at["account_id"] != to:
                    if d is not None:                            # everything stays as it was, watched at once
                        d.armed = armed
                        deps[k] = d
                        hub.watch_put(k, [a["row"] for a in armed.values() if a.get("live", True) and a.get("row")])
                    return False, str(e) if isinstance(e, swap.No) else "The database did not answer — nothing was changed, try again in a minute"
                got = {"words": "Moved to the new account", "close": []}
            if ex is not None:
                ex.release()
                if ex.s.get("shadow"):                           # (its own private book, made for the old broker's symbols)
                    dk = desks.pop(f"shadow:{k}", None)
                    if dk is not None:
                        await dk.stop()
            failed.pop(k, None)
            if got["close"]:
                from . import notify
                notify.send(swap.text_of(got["name"], got["from"], got["to"], got["close"], []), key=f"swap:{k}:{to}", uid=(d.row if d is not None else {}).get("user_id"))
            return True, got["words"]
        finally:
            moving.discard(k)

    async def one_command(cmd):
        if cmd["kind"] == "swap_account":
            try:
                ok, words = await move_account(cmd["dep_id"], int(cmd["detail"]["account_id"]))
            except Exception as e:                               # noqa: BLE001
                traceback.print_exc()
                ok, words = False, f"Failed: {type(e).__name__}: {e}"[:300]
            db.put(lambda c: c.execute("UPDATE live_commands SET status = %s, result = %s, done_at = now() WHERE id = %s", ("done" if ok else "failed", words, cmd["id"])))
            return
        ok, words, rows = False, "", []
        d = deps.get(cmd["dep_id"])
        try:
            if d is None:
                words = "This deployment is not running in Lens Live now — nothing was done"
            elif cmd["kind"] == "square_leg":
                tno, k = int(cmd["detail"]["tno"]), int(cmd["detail"]["k"])
                ex = getattr(d, "exec", None)
                if ex is not None:
                    ok, words, rows = await ex.square_leg(tno, k)
                else:
                    px = d.leg_price(tno, k)
                    if px is None:
                        words = "No live price for this leg's contract right now — try again in a moment"
                    else:
                        rows = d.square_leg(tno, k, px)
                        ok, words = True, f"Closed in Paper at {_price(px, d.idx)}"
            else:
                words = f"Unknown request '{cmd['kind']}'"
        except Exception as e:                               # noqa: BLE001
            traceback.print_exc()
            words = f"Failed: {type(e).__name__}: {e}"[:300]
        def store(c):
            if rows and d is not None:
                save_rows(c, d.id, d.today, rows)
            c.execute("UPDATE live_commands SET status = %s, result = %s, done_at = now() WHERE id = %s",
                      ("done" if ok else "failed", words, cmd["id"]))
            c.execute("INSERT INTO live_events (dep_id, day, kind, detail) VALUES (%s, %s, 'command', %s::jsonb)",
                      (cmd["dep_id"], hours.day(), json.dumps({"kind": cmd["kind"], **(cmd["detail"] or {}), "ok": ok, "result": words})))
        db.put(store)

    async def commands():
        """every 2 s (2026-12-12): a deployment set to Stop — one by one, or every one of an account by "Square off" — exits what it holds NOW,
        not at the next minute's step (that step still finishes the stop: nothing is sent twice); and from 08:50, while a market is open, a
        live deployment whose broker is not signed in today → a Telegram reminder (Shoonya / Flattrade sign in on their own page each day)"""
        from . import accounts as _accs
        from . import hours, notify
        async def every2(name, fn, *args):
            """its own turn every 2 s: a slow one never holds up the others"""
            while not stop.is_set():
                await asyncio.sleep(2)
                try:
                    await fn(*args)
                except (asyncio.TimeoutError, TimeoutError) as e:
                    print(f"{name}: the database did not answer ({type(e).__name__})", flush=True)
                except Exception:                                # noqa: BLE001
                    traceback.print_exc()
        for name, fn, args in (("accounts", guard_accounts, (_accs,)), ("requests", do_commands, ())):
            spawn(every2(name, fn, *args))
        n = 0
        while not stop.is_set():
            await asyncio.sleep(2)
            n += 1
            for d in list(deps.values()):                        # 2026-12-26: a trade held from an earlier day — watched and protected from the
                try:                                             # first price of the session, not from the first closed candle
                    if d.today == hours.day() and hours.in_session(d.mkt) and d.ever_priced():
                        d.arm_carry()
                        if getattr(d, "exec", None) is not None:
                            spawn(d.exec.ensure())
                            spawn(d.exec.tend())
                except Exception:                                # noqa: BLE001
                    traceback.print_exc()
            try:
                rows = await ask(lambda c: c.execute("SELECT id FROM live_deployments WHERE status = 'stopping' AND mode = 'live' AND " + MINE).fetchall())
                for r in rows:
                    d = deps.get(r["id"])
                    ex = getattr(d, "exec", None) if d else None
                    if ex is None or getattr(ex, "_squaring", False) or ex.unread or not ex.in_session():
                        continue                                 # (outside the session: at the next open — an order now would only be refused)
                    ex._squaring = True
                    # 2026-12-31 (world case 20140449): + the legs whose entry is on its way this moment (each exit waits for its entry). Before, a sold leg
                    # that filled in the very second of the Stop was not among them: its cover was sold first and it stayed open until the next step
                    for tno, k in [at for at, x in ex.real.items() if x["state"] == "open"] + [at for at, e in ex.pending.items() if not e.is_set() and at not in ex.real]:
                        ex.go(ex.exit_leg(tno, k, "stopped (square off)"))
                if n % 150 == 1:                                 # every 5 minutes: who is not signed in today
                    now = datetime.now(fy.IST)
                    if not hours.DELTA and now.weekday() < 5 and (8 * 60 + 50 <= now.hour * 60 + now.minute < 9 * 60 or hours.in_session("NSE") or hours.in_session("MCX")):
                        acc = await ask(lambda c: c.execute("SELECT a.id, a.broker, a.client_id, a.public->>'session_at' AS at, a.user_id, count(*) AS n FROM live_deployments d "
                                            "JOIN live_accounts a ON a.id = d.account_id WHERE a.broker <> 'delta' AND d.mode = 'live' AND d.status IN ('running', 'paused') "
                                            "AND NOT coalesce((d.settings->>'shadow')::boolean, false) GROUP BY 1, 2, 3, 4, 5").fetchall())
                        for a in acc:
                            try:                                 # (saved in UTC: compared as an IST day)
                                signed = a["at"] and datetime.fromisoformat(str(a["at"])).astimezone(fy.IST).date() == now.date()
                            except ValueError:
                                signed = False
                            if not signed:
                                notify.send(f"{a['broker'].title()} {a['client_id']} is not signed in today — {a['n']} live deployment(s) on it cannot trade. "
                                            "Lens → Brokers → Connect.", key=f"signin-{a['id']}-{now.date()}", every=7200, uid=a["user_id"])
            except (asyncio.TimeoutError, TimeoutError) as e:
                print(f"commands: the database did not answer ({type(e).__name__})", flush=True)
            except Exception:                                    # noqa: BLE001
                traceback.print_exc()

    await asyncio.gather(*(forever(name, fn, stop) for name, fn in (("stop watcher", watch), ("minutes", minutes), ("positions check", reconcile),
                                                                    ("requests", commands))))
