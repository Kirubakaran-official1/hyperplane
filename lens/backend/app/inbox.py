"""Lens Inbox (owner 2026-12-15: "a unified Inbox for Lens like Hyperplane's — every trade taken in live (and paper) … a notification switch
on each live / paper quant … proper categories … information only (approvals later, when colleagues get roles) … broker login problems: the
engine retries, the Inbox reminds me many times from 8:00 to 9:30 … Fyers and Dhan daily login notifications").

One row a notice, per person (`lens_inbox`, row-level security like every per-person table). A `key` makes a repeating notice ONE item that
is updated and marked unread again (a reminder), never a pile. `action` stays empty: it is kept for a later "approve this quant for live" when
colleagues have roles (not built). Categories:
  live     Live trades      entries, exits with the reason and P&L, stops / targets filled at the broker, squared off, the day's summary
  paper    Paper trades     the same for Paper deployments (Shadow counts as Live — it is a live quant without orders)
  safety   Orders & safety  not placed / refused, a position closed by hand, alerts, an account halted, a step that failed
  broker   Broker login     a broker account not signed in — 08:00 to 09:30 every 15 minutes until it is; signed in → closed
  data     Data login       (admins) Fyers / Dhan / Upstox data: signed in each morning, or reminders until connected; the 15-day end; Dhan's token
  research Research         optimizations, templates, the LENS Agent, portfolio analyses finished / failed; a backtest that failed
  system   System           (admins) live prices down / back, disk low, a data job failed

Who gets what: a trade / order / broker notice goes to the deployment's or the account's owner only; data and system notices to every admin
(role admin in lens/.env). The scanner (`scan`) runs in lens-worker every loop: new rows of live_events / live_orders (a watermark each in
lens_meta, so nothing is told twice and history is never replayed) → notices. A deployment's switch `settings.notify` (default on for Live and
Shadow, off for Paper) turns its trade notices off; safety notices of a Live deployment are always sent."""
import json
import re
from datetime import datetime, timedelta

from . import fyers as fy
from . import session

SCHEMA = """
CREATE TABLE IF NOT EXISTS lens_inbox (
  id bigserial PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
  cat text NOT NULL,
  kind text NOT NULL,
  sev text NOT NULL DEFAULT 'info',
  title text NOT NULL,
  body jsonb NOT NULL DEFAULT '{}'::jsonb,
  ref jsonb NOT NULL DEFAULT '{}'::jsonb,
  key text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  read_at timestamptz,
  done_at timestamptz,
  pushed_at timestamptz,
  action jsonb);
CREATE UNIQUE INDEX IF NOT EXISTS lens_inbox_key ON lens_inbox (user_id, key) WHERE key IS NOT NULL;
CREATE INDEX IF NOT EXISTS lens_inbox_user ON lens_inbox (user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS lens_inbox_prefs (
  user_id bigint PRIMARY KEY REFERENCES lens_users(id) ON DELETE CASCADE,
  phone jsonb NOT NULL DEFAULT '{}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS lens_meta (key text PRIMARY KEY, val text NOT NULL);
ALTER TABLE lens_inbox ADD COLUMN IF NOT EXISTS remind_at timestamptz;
ALTER TABLE lens_inbox ADD COLUMN IF NOT EXISTS resolved_at timestamptz;
ALTER TABLE lens_inbox_prefs ADD COLUMN IF NOT EXISTS inbox jsonb NOT NULL DEFAULT '{}'::jsonb;
CREATE INDEX IF NOT EXISTS lens_inbox_remind ON lens_inbox (remind_at) WHERE remind_at IS NOT NULL;
"""
CATS = {"live": "Live trades", "paper": "Paper trades", "safety": "Orders & safety", "broker": "Broker login", "data": "Data login",
        "research": "Research", "system": "System"}
ADMIN_CATS = ("data", "system")
KEEP_DAYS = 180
SLOT_FROM, SLOT_TO, SLOT_EVERY = 8 * 60, 9 * 60 + 30, 15             # the morning reminders: 08:00 … 09:30 every 15 minutes
IST = fy.IST


# every failure Lens tells about, each with its own switches in the control centre (owner 2026-12-16: "the kinds are the normal situation —
# bring another section in detail: the list of the notifications for a live failure, an optimization failure, a data failure"). A failure
# follows ITS row (on by default), never its category's: Research off for finished runs still lets "Optimization failed" through.
# key → (group, label, what it is, rings like a call, admins only)
FAILS = {
    "safety:not_placed": ("live", "An order was not placed", "The broker refused an entry or exit, or it could not be sent — with the broker's own words.", True, False),
    "safety:step": ("live", "A trade could not take its step", "A live deployment failed while taking an entry, exit or adjustment.", True, False),
    "safety:exit_stopped": ("live", "An exit is waiting — a leg is out of control", "An exit order is on hold, so a leg is still open at the broker.", True, False),
    "safety:alert": ("live", "A position needs a look", "Your broker's positions do not match Lens, or a stop loss was cancelled at the broker.", True, False),
    "safety:swap": ("live", "A trade to close by hand after a broker change", "A live quant moved to another broker account while it held a trade: close it at the old broker.", True, False),
    "safety:halted": ("live", "Orders stopped for an account", "Lens stopped sending orders for a broker account for safety.", True, False),
    "safety:pf_floor": ("live", "A compounding portfolio reached its protected floor", "Auto-compounding paused the portfolio: the account reached the floor that protects your money.", True, False),
    "safety:pf_dd": ("live", "A live portfolio is near its drawdown limit", "All the live quants of a portfolio together fell half of the drawdown you accept — again at all of it.", True, False),
    "safety:pf_qdd": ("live", "A portfolio's quant fell past its backtest", "A live quant of a portfolio fell more than its backtest ever did at its lots — again at 1.5 ×.", False, False),
    "safety:pf_fade": ("live", "A portfolio's quant is fading", "A live quant of a portfolio earned well under its backtest's pace over its last 20 traded days.", False, False),
    "safety:pf_cfade": ("live", "Compounding is not helping lately", "On the live days the compounded account has a lower Kelly and a deeper fall than the same quants at the starting lots.", False, False),
    "safety:pf_cdd": ("live", "A compounding portfolio fell past its tested bad year", "The compounded live account fell more than a bad year (1 in 20) of its compounding test.", False, False),
    "broker:login": ("live", "A broker is not signed in", "Reminders every 15 minutes, 08:00 – 09:30, until the account is signed in.", True, False),
    "broker:login_stop": ("live", "The automatic sign-in gave up", "Lens could not sign a broker in by itself — you need to sign in.", True, False),
    "research:optimise:failed": ("research", "An optimization failed", "An optimization, genetic search, adjustment research or finder stopped with an error.", False, False),
    "research:agent:failed": ("research", "The LENS Agent failed", "A deep-research run stopped with an error.", False, False),
    "research:tpl:failed": ("research", "A template search failed", "Making quants from the templates stopped with an error.", False, False),
    "research:backtest:failed": ("research", "A backtest failed", "A backtest could not run (for example missing data or a wrong setting).", False, False),
    "research:portfolio:failed": ("research", "A portfolio analysis failed", "A portfolio analysis stopped with an error.", False, False),
    "data:login": ("data", "Market data not signed in", "A data vendor (Fyers, Dhan or Upstox) is not signed in for today — its live prices wait for it (08:00 – 09:30).", False, True),
    "data:fyers_15d": ("data", "Fyers' sign-in is ending", "Fyers' 15-day sign-in ends soon — reconnect it.", False, True),
    "system:feeds": ("data", "Live prices are down", "No prices from a feed since the open, or from either feed.", False, True),
    "system:disk": ("data", "Disk space is low", "The server's disk is filling up; day-file builds stop below 6 GB.", False, True),
}
FAIL_GROUPS = {"live": "Live trading failures", "research": "Research failures", "data": "Data & system failures (admins)"}


def rule_of(cat, kind, sev="info"):
    """the failure row a notice belongs to (None: an everyday notice — its category decides). A research or data-login notice is a failure
    only when it is not plain information (finished ✓ / signed in ✓ are everyday)"""
    if cat == "research":
        return f"research:{kind}:failed" if sev != "info" and f"research:{kind}:failed" in FAILS else None
    if cat == "data" and kind == "login" and sev == "info":
        return None
    k = f"{cat}:{kind}"
    return k if k in FAILS else None


def wanted(prefs, cat, kind, sev="info"):
    """the switch that decides for this notice in a prefs dict (inbox or phone): its failure row, else its category"""
    k = rule_of(cat, kind, sev) or cat
    return (prefs or {}).get(k) is not False


def inbox_on(c, uid, cat, kind=None, sev="info"):
    """the person's control centre: does this notice come to the Inbox at all? (lens_inbox_prefs.inbox; everything on by default)"""
    r = c.execute("SELECT inbox FROM lens_inbox_prefs WHERE user_id = %s", (int(uid),)).fetchone()
    return wanted((r or {}).get("inbox") or {}, cat, kind, sev)


def post(c, uid, cat, kind, title, body=None, ref=None, key=None, sev="info"):
    """a notice for one person; with a key the same notice is updated and marked unread again (sent to the phone again) → its id.
    A category the person switched off in the control centre (owner 2026-12-16: "I turned off Research and still got it in the Inbox") is
    not posted at all — so it reaches neither the Inbox nor the phone (None). The tests (kind test / test_ring) always come"""
    if kind not in ("test", "test_ring") and not inbox_on(c, uid, cat, kind, sev):
        return None
    args = (int(uid), cat, kind, sev, title[:240], json.dumps(body or {}, default=str), json.dumps(ref or {}, default=str))
    if key:
        r = c.execute("INSERT INTO lens_inbox (user_id, cat, kind, sev, title, body, ref, key) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s) "
                      "ON CONFLICT (user_id, key) WHERE key IS NOT NULL DO UPDATE SET cat = EXCLUDED.cat, kind = EXCLUDED.kind, sev = EXCLUDED.sev, "
                      "title = EXCLUDED.title, body = EXCLUDED.body, ref = EXCLUDED.ref, updated_at = now(), read_at = NULL, done_at = NULL, "
                      "resolved_at = NULL, pushed_at = NULL RETURNING id", (*args, key[:200])).fetchone()
    else:
        r = c.execute("INSERT INTO lens_inbox (user_id, cat, kind, sev, title, body, ref) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb) "
                      "RETURNING id", args).fetchone()
    return r["id"] if r else None


def resolve(c, uid, key, title=None, note=None):
    """a keyed notice that settled by itself (e.g. "Signed in at 08:16 ✓"): marked RESOLVED, a new title tells what happened — it stays
    where it is until the person reviews it (owner 2026-12-16: "don't move any notification to Done without me — once I review it, then it
    moves to Reviewed")"""
    return c.execute("UPDATE lens_inbox SET resolved_at = now(), updated_at = now(), sev = 'info', title = coalesce(%s, title), "
                     "body = body || %s::jsonb WHERE user_id = %s AND key = %s AND resolved_at IS NULL AND done_at IS NULL",
                     (title, json.dumps({"resolved": note} if note else {}), int(uid), key)).rowcount


def admins(c):
    """the people holding "System and data sign-in notices" (access manager, 2026-12-24; was the lens/.env role admin)"""
    from . import access
    return access.holders(c, "inbox:system")


def post_admins(c, cat, kind, title, body=None, ref=None, key=None, sev="info"):
    return [post(c, a, cat, kind, title, body, ref, key, sev) for a in admins(c)]


def resolve_admins(c, key, title=None, note=None):
    return sum(resolve(c, a, key, title, note) for a in admins(c))


def is_admin(c, uid):
    return bool(c.execute("SELECT 1 FROM lens_effective_permissions WHERE user_id = %s AND key = 'inbox:system'", (uid,)).fetchone())


# ── words ──
def rs(v):
    """₹ with its sign, Indian grouping: +₹1,23,456.50"""
    if v is None:
        return "—"
    sign = "-" if v < 0 else "+" if v > 0 else ""
    paise = int(round(abs(float(v)) * 100))
    whole, frac = divmod(paise, 100)
    t = str(whole)
    if len(t) > 3:
        head, tail, parts = t[:-3], t[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        t = ",".join(([head] if head else []) + parts) + "," + tail
    return f"{sign}₹{t}" + (f".{frac:02d}" if frac else "")


def price(v, idx):
    """a contract's price in words: dollars on Delta Exchange (a coin of a few cents with its decimals), rupees everywhere else"""
    if (fy.INDICES.get(idx) or {}).get("grp") != "delta":
        return f"₹{float(v or 0):,.2f}"
    v = float(v or 0)
    return f"${v:,.2f}" if abs(v) >= 100 else f"${v:,.6f}".rstrip("0").rstrip(".")


def qty_txt(q, idx):
    """the engine's quantity in words: Delta Exchange counts contracts (the engine's number is their rupees a dollar)"""
    m = fy.INDICES.get(idx) or {}
    if m.get("grp") != "delta":
        return f"{q}"
    n = round(float(q) / float(m.get("unit") or 1.0), 4)
    return f"{n:g} contract{'' if n == 1 else 's'}"


def contract_txt(ref, idx):
    """the engine's contract repr "['opt', '2026-12-29', 64300.0, 'CE']" → "NIFTY 29 Dec 64300 CE" """
    try:
        x = ref if isinstance(ref, list) else json.loads(str(ref).replace("'", '"'))
    except ValueError:
        return str(ref)
    try:
        if x[0] == "opt":
            d = datetime.strptime(str(x[1])[:10], "%Y-%m-%d")
            k = float(x[2])
            return f"{idx} {d:%d %b} {int(k) if k.is_integer() else k:g} {x[3]}"
        if x[0] == "fut":
            exp = x[2] if len(x) > 2 else ""
            if str(exp).startswith("2099"):
                return f"{idx} perpetual"
            return f"{idx} futures{(' ' + datetime.strptime(str(exp)[:10], '%Y-%m-%d').strftime('%d %b')) if exp else ''}"
    except (ValueError, IndexError, TypeError):
        pass
    return str(ref)


REASON = {"stop loss": "stop loss", "sl": "stop loss", "take profit": "target", "tp": "target", "target": "target", "trail": "trailing stop",
          "exit rule": "exit rule", "exit": "exit rule", "end": "end of the day", "end time": "end of the day", "square off": "squared off"}


def reason_txt(r):
    r = (r or "").strip()
    return REASON.get(r.lower(), r) or "exit"


def notify_on(d):
    """the deployment's switch: default on for Live / Shadow, off for Paper"""
    st = d.get("settings") or {}
    if isinstance(st, str):
        try:
            st = json.loads(st)
        except ValueError:
            st = {}
    if "notify" in st:
        return bool(st["notify"])
    return d.get("mode") == "live"


def trade_cat(d):
    st = d.get("settings") or {}
    return "live" if d.get("mode") == "live" or (isinstance(st, dict) and st.get("shadow")) else "paper"


def _meta(c, key, default=None):
    r = c.execute("SELECT val FROM lens_meta WHERE key = %s", (key,)).fetchone()
    return r["val"] if r else default


def _set_meta(c, key, val):
    c.execute("INSERT INTO lens_meta (key, val) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET val = EXCLUDED.val", (key, str(val)))


# ── trades: live_events (Paper / Shadow decisions, not placed, by hand, start / stop) and live_orders (Live fills at the broker) ──
DEP_COLS = "d.id AS dep, d.user_id, d.name, d.mode, d.settings, d.strategy ->> 'index' AS idx, d.lot_mult, d.quant_id, d.portfolio_id, d.state, d.live_pf_id"


def scan(c, limit=500):
    """new live_events / live_orders rows → notices (each told once; the first run only sets the watermarks)"""
    n = 0
    wm_e, wm_o = _meta(c, "inbox_ev"), _meta(c, "inbox_ord")
    if wm_e is None or wm_o is None:
        _set_meta(c, "inbox_ev", c.execute("SELECT coalesce(max(id), 0) AS m FROM live_events").fetchone()["m"])
        _set_meta(c, "inbox_ord", c.execute("SELECT coalesce(max(id), 0) AS m FROM live_orders").fetchone()["m"])
        return 0
    rows = c.execute(f"SELECT e.id, e.kind, e.detail, e.at, e.day, {DEP_COLS} FROM live_events e JOIN live_deployments d ON d.id = e.dep_id "
                     "WHERE e.id > %s ORDER BY e.id LIMIT %s", (int(wm_e), limit)).fetchall()
    for r in rows:
        n += _event(c, r)
        wm_e = r["id"]
    _set_meta(c, "inbox_ev", wm_e)
    rows = c.execute(f"SELECT o.id, o.kind, o.detail, o.at, o.day, o.account_id, o.dep_id, a.user_id AS acc_user, a.broker, a.client_id, "
                     f"{DEP_COLS} FROM live_orders o LEFT JOIN live_accounts a ON a.id = o.account_id LEFT JOIN live_deployments d ON d.id = o.dep_id "
                     "WHERE o.id > %s ORDER BY o.id LIMIT %s", (int(wm_o), limit)).fetchall()
    for r in rows:
        n += _order(c, r)
        wm_o = r["id"]
    _set_meta(c, "inbox_ord", wm_o)
    return n


BIG = 9223372036854775807


def _paper_entry(c, dep, tno, k, before=None):
    """the entry of a leg that went out in row `before`. 2026-12-27: a trade held over the night goes out as number 0 — its entry has the number
    of its own day: the last entry of that leg before (before this, its profit was missing in the day's total and in the compounding)"""
    r = c.execute("SELECT detail FROM live_events WHERE dep_id = %s AND kind = 'paper_in' AND ((detail->'e'->>1)::int = %s OR %s = 0) "
                  "AND (detail->'e'->>2)::int = %s AND id < %s ORDER BY id DESC LIMIT 1", (dep, int(tno), int(tno), k, before or BIG)).fetchone()
    return r["detail"]["e"] if r else None


def _event(c, r):
    d, kind, det = r, r["kind"], r["detail"] or {}
    cat, on, name, ref = trade_cat(d), notify_on(d), d["name"] or f"Deployment {d['dep']}", {"dep": d["dep"]}
    live_orders = d["mode"] == "live" and not (d.get("settings") or {}).get("shadow")
    if kind in ("paper_in", "paper_out") and on and not live_orders:        # (a Live deployment's trades come from its broker fills)
        e = det.get("e") or []
        if kind == "paper_in" and len(e) >= 8:
            side = "Bought" if str(e[5]).lower() in ("buy", "b") else "Sold"
            post(c, d["user_id"], cat, "entry", f"{name}: {side.lower()} {contract_txt(e[4], d['idx'])}",
                 {"side": side, "contract": contract_txt(e[4], d["idx"]), "qty": e[6], "price": e[7], "trade": e[1], "leg": e[2] + 1,
                  "text": f"{side} {qty_txt(e[6], d['idx'])} × {contract_txt(e[4], d['idx'])} at {price(e[7], d['idx'])}"}, ref)
            return 1
        if kind == "paper_out" and len(e) >= 6:
            ent = _paper_entry(c, d["dep"], e[1], e[2], r["id"])
            pnl = None
            if ent and len(ent) >= 8:
                sgn = 1 if str(ent[5]).lower() in ("buy", "b") else -1
                pnl = round((float(e[4]) - float(ent[7])) * float(ent[6]) * sgn, 2)
            what = reason_txt(e[5])
            post(c, d["user_id"], cat, "exit", f"{name}: exit — {what}" + (f" · {rs(pnl)}" if pnl is not None else ""),
                 {"reason": what, "price": e[4], "pnl": pnl, "trade": e[1], "leg": e[2] + 1,
                  "contract": contract_txt(ent[4], d["idx"]) if ent else None, "entry": ent[7] if ent else None, "qty": ent[6] if ent else None,
                  "text": f"Closed at {price(e[4], d['idx'])} ({what})" + (f" · P&L {rs(pnl)}" if pnl is not None else "")}, ref,
                 sev="info")
            return 1
        return 0
    if kind == "live_failed":
        post(c, d["user_id"], "safety", "not_placed", f"{name}: an entry was not placed",
             {"text": det.get("why") or det.get("text") or det.get("reason") or "The broker did not take the order", "detail": det}, ref, sev="warn")
        return 1
    if kind == "closed_by_hand":
        post(c, d["user_id"], "safety", "by_hand", f"{name}: a position was closed at the broker by hand",
             {"text": det.get("text") or "Lens saw the position closed at the broker and closed the leg (no exit order sent again)", "detail": det}, ref)
        return 1
    if kind in ("start", "stop", "pause", "resume") and on:
        word = {"start": "started", "stop": "stopped", "pause": "paused", "resume": "resumed"}[kind]
        post(c, d["user_id"], cat, "status", f"{name}: {word}", {"text": f"The deployment {word}" + (f" — {det.get('why')}" if det.get("why") else "")}, ref)
        return 1
    if kind == "exit_stopped":
        post(c, d["user_id"], "safety", "exit_stopped", f"{name}: an exit is waiting", {"text": det.get("text") or json.dumps(det)[:300]}, ref, sev="warn")
        return 1
    return 0


def _any(key):
    """a leg's key as a pattern: a trade held over the night (number 0) → its leg of any trade number (its entry was made on an earlier day)"""
    d, tno, k = (str(key).split(":") + ["", ""])[:3]
    return f"^{d}:{'[0-9]+' if tno == '0' else tno}:{k}"


def _placed(c, dep, key, before=None):
    """the entry order of a leg: the last one before row `before` (trade numbers start again every day: the first one ever was another day's)"""
    r = c.execute("SELECT detail FROM live_orders WHERE dep_id = %s AND kind = 'placed' AND detail->>'tag' ~ %s AND id < %s ORDER BY id DESC LIMIT 1",
                  (dep, _any(key) + ":in", before or BIG)).fetchone() or \
        c.execute("SELECT detail FROM live_orders WHERE dep_id = %s AND kind = 'placed' AND detail->>'tag' LIKE %s AND id < %s ORDER BY id LIMIT 1",
                  (dep, f"{key}:%", before or BIG)).fetchone()
    return (r or {}).get("detail") or {}


def _entry_avg(c, dep, key, before=None):
    r = c.execute("SELECT detail FROM live_orders WHERE dep_id = %s AND kind = 'entry' AND detail->>'key' ~ %s AND id < %s "
                  "AND (coalesce((detail->>'filled')::numeric, 0) > 0 OR detail->>'key' = %s) ORDER BY id DESC LIMIT 1",
                  (dep, _any(key) + "$", before or BIG, key)).fetchone()
    return (r or {}).get("detail") or {}


def unit(c, idx, tsym):
    """rupees a point of ONE unit of the broker's quantity: 1 on NSE / BSE; on MCX the brokers count some contracts in their own units (gold: 1 for a
    lot of ₹100 a point, gold mini: 100 for ₹10) — the lot's rupees a point ÷ the broker's units a lot (2026-12-27)"""
    if (fy.INDICES.get(idx) or {}).get("grp") == "delta":         # a contract's rupees a point
        return float((fy.INDICES[idx]).get("unit") or 1.0)
    if (fy.INDICES.get(idx) or {}).get("grp") != "commodity":
        return 1.0
    r = c.execute("SELECT i.noren_lot, l.lot FROM live_instruments i JOIN lot_sizes l ON l.idx = i.underlying WHERE i.exch = 'MCX' AND "
                  "(i.shoonya = %s OR i.flattrade = %s OR i.underlying = %s) ORDER BY (i.shoonya = %s OR i.flattrade = %s) DESC, i.day DESC LIMIT 1",
                  (tsym, tsym, idx, tsym, tsym)).fetchone()
    return float(r["lot"]) / float(r["noren_lot"]) if r and r["lot"] and r["noren_lot"] else 1.0


def _order(c, r):
    kind, det = r["kind"], r["detail"] or {}
    uid = r["user_id"] or r["acc_user"]
    if not uid:
        return 0
    acc = f"{(r['broker'] or '').title()} {r['client_id'] or ''}".strip()
    if r["dep"] is None:                                            # account-level: a halt, a broker alert
        if kind == "halted":
            post(c, uid, "safety", "halted", f"{acc}: orders stopped", {"text": det.get("why") or "The account was halted",
                 "detail": det}, {"acc": r["account_id"]}, sev="alert")
            return 1
        if kind == "alert":
            post(c, uid, "safety", "alert", f"{acc}: needs a look", {"text": det.get("text") or ""}, {"acc": r["account_id"]}, sev="warn")
            return 1
        return 0
    d = r
    name, ref, on = d["name"] or f"Deployment {d['dep']}", {"dep": d["dep"]}, notify_on(d)
    shadow = bool((d.get("settings") or {}).get("shadow"))
    if shadow:
        return 0                                                    # (a Shadow deployment's trades come from its decisions above)
    key = det.get("key") or (f"{d['dep']}:{det.get('tno')}:{det.get('k')}" if det.get("tno") is not None else None)
    if kind == "entry" and on and key and det.get("filled"):
        p = _placed(c, d["dep"], key, r["id"])
        side = "Bought" if p.get("side") == "B" else "Sold" if p.get("side") == "S" else "Entered"
        sym = p.get("tsym") or ""
        post(c, uid, "live", "entry", f"{name}: {side.lower()} {sym}".strip(),
             {"side": side, "contract": sym, "qty": det.get("filled"), "price": det.get("avg"),
              "text": f"{side} {det.get('filled')} × {sym} at {price(det.get('avg'), d['idx'])} (filled at the broker)"}, ref)
        return 1
    if kind in ("exit", "fill", "squared") and on and key:
        ent, p = _entry_avg(c, d["dep"], key, r["id"]), _placed(c, d["dep"], key, r["id"])
        qty = det.get("closed") or det.get("qty") or ent.get("filled")
        avg = det.get("avg")
        pnl = None
        if ent.get("avg") is not None and avg is not None and qty:
            sgn = 1 if p.get("side") == "B" else -1 if p.get("side") == "S" else 1
            pnl = round((float(avg) - float(ent["avg"])) * float(qty) * sgn * unit(c, d["idx"], p.get("tsym")), 2)
        what = ("squared off by you" if kind == "squared" else
                ("stop loss filled at the broker" if det.get("which") == "sl" else "target filled at the broker") if kind == "fill" else reason_txt(det.get("why")))
        post(c, uid, "live", "exit", f"{name}: exit — {what}" + (f" · {rs(pnl)}" if pnl is not None else ""),
             {"reason": what, "price": avg, "qty": qty, "pnl": pnl, "contract": p.get("tsym"), "entry": ent.get("avg"),
              "text": f"Closed {qty} × {p.get('tsym') or ''} at {price(avg, d['idx'])} ({what})" + (f" · P&L {rs(pnl)}" if pnl is not None else "")}, ref)
        return 1
    if kind == "manual_close":
        post(c, uid, "safety", "by_hand", f"{name}: closed at the broker by hand", {"text": det.get("text") or ""}, ref)
        return 1
    if kind == "alert":
        post(c, uid, "safety", "alert", f"{name}: needs a look", {"text": det.get("text") or ""}, ref, sev="warn")
        return 1
    return 0


def day_pnl(c, d, day):
    """a deployment's closed P&L on a day → (₹, closed legs): Live = the broker's fills (exit average − entry average × quantity),
    Paper / Shadow = the engine's paper fills (the day summary and the portfolio watch, live/pfwatch.py)"""
    pnl, trades = 0.0, 0
    live_orders = d["mode"] == "live" and not (d.get("settings") or {}).get("shadow")
    if live_orders:
        for o in c.execute("SELECT id, detail FROM live_orders WHERE dep_id = %s AND day = %s AND kind IN ('exit', 'fill', 'squared') ORDER BY id",
                           (d["dep"], day)).fetchall():
            det = o["detail"] or {}
            key = det.get("key") or f"{d['dep']}:{det.get('tno')}:{det.get('k')}"
            ent, p = _entry_avg(c, d["dep"], key, o["id"]), _placed(c, d["dep"], key, o["id"])
            q = det.get("closed") or det.get("qty")
            if ent.get("avg") is not None and det.get("avg") is not None and q:
                pnl += (float(det["avg"]) - float(ent["avg"])) * float(q) * (1 if p.get("side") != "S" else -1) * unit(c, d.get("idx"), p.get("tsym"))
                trades += 1
    else:
        for o in c.execute("SELECT id, detail FROM live_events WHERE dep_id = %s AND day = %s AND kind = 'paper_out' ORDER BY id", (d["dep"], day)).fetchall():
            e = o["detail"].get("e") or []
            ent = _paper_entry(c, d["dep"], e[1], e[2], o["id"]) if len(e) >= 6 else None
            if ent and len(ent) >= 8:
                pnl += (float(e[4]) - float(ent[7])) * float(ent[6]) * (1 if str(ent[5]).lower() in ("buy", "b") else -1)
                trades += 1
    return pnl, trades


def day_summary(c, market, day):
    """at the market's close: each deployment of that market with notices on that traded today → one summary (trades, P&L by its legs)"""
    n = 0
    deps = c.execute(f"SELECT {DEP_COLS} FROM live_deployments d WHERE "
                     "(EXISTS (SELECT 1 FROM live_events e WHERE e.dep_id = d.id AND e.day = %s AND e.kind = 'paper_out') "
                     "OR EXISTS (SELECT 1 FROM live_orders o WHERE o.dep_id = d.id AND o.day = %s AND o.kind IN ('exit', 'fill', 'squared')))",
                     (day, day)).fetchall()
    for d in deps:
        mk = session.market(d["idx"])
        if mk != market or not notify_on(d):
            continue
        pnl, trades = day_pnl(c, d, day)
        name = d["name"] or f"Deployment {d['dep']}"
        post(c, d["user_id"], trade_cat(d), "day", f"{name}: today {rs(round(pnl, 2))} · {trades} exit{'s' if trades != 1 else ''}",
             {"pnl": round(pnl, 2), "exits": trades, "day": str(day), "text": f"Today's closed legs: {trades} · P&L {rs(round(pnl, 2))}"},
             {"dep": d["dep"]}, key=f"day-{d['dep']}-{day}")
        n += 1
    return n


# ── the morning reminders (08:00 – 09:30, every 15 minutes) ──
def slot_now(now):
    """the reminder slot just reached (minutes after midnight) on a weekday, else None"""
    if now.weekday() >= 5:
        return None
    m = now.hour * 60 + now.minute
    if m < SLOT_FROM or m > SLOT_TO + 5:
        return None
    return SLOT_FROM + ((min(m, SLOT_TO) - SLOT_FROM) // SLOT_EVERY) * SLOT_EVERY


def broker_reminders(c, now=None):
    """each broker account that should trade today (a Live deployment running / paused on it, or an automatic sign-in saved) and is not
    signed in: one notice, updated + unread again at every slot 08:00 … 09:30; once signed in it is closed ("Signed in at 08:16 ✓")"""
    from .live import accounts as acc_mod
    now = now or datetime.now(IST)
    day = now.date().isoformat()
    rows = c.execute("SELECT a.*, (SELECT count(*) FROM live_deployments d WHERE d.account_id = a.id AND d.mode = 'live' AND d.status IN "
                     "('running', 'paused') AND NOT coalesce((d.settings->>'shadow')::boolean, false)) AS deps FROM live_accounts a "
                     "JOIN lens_users u ON u.id = a.user_id AND u.status = 'approved'").fetchall()
    slot = slot_now(now)
    told = 0
    for a in rows:
        name = f"{(a['broker'] or '').title()} {a['client_id'] or ''}".strip()
        key = f"broker-{a['id']}-{day}"
        if acc_mod.signed_today(a):
            at = (a.get("public") or {}).get("session_at")
            try:
                at = datetime.fromisoformat(str(at)).astimezone(IST).strftime("%H:%M")
            except (TypeError, ValueError):
                at = None
            resolve(c, a["user_id"], key, f"{name}: signed in{f' at {at}' if at else ''} ✓", f"signed in{f' at {at}' if at else ''}")
            continue
        auto = "password" in (a.get("sealed") or {}) and "totp_secret" in (a.get("sealed") or {})
        if slot is None or not (a["deps"] or auto):
            continue
        sk = f"broker_slot:{a['id']}"
        if _meta(c, sk) == f"{day} {slot}":
            continue
        _set_meta(c, sk, f"{day} {slot}")
        prev = c.execute("SELECT body FROM lens_inbox WHERE user_id = %s AND key = %s", (a["user_id"], key)).fetchone()
        times = ((prev or {}).get("body") or {}).get("reminded") or []
        times = (times + [f"{slot // 60:02d}:{slot % 60:02d}"])[-8:]
        waits = (f"{a['deps']} live quant{'s wait' if a['deps'] != 1 else ' waits'}") if a["deps"] else "no live quant on it yet"
        post(c, a["user_id"], "broker", "login", f"{name} is not signed in — {waits}",
             {"text": (f"Lens is also trying to sign in by itself (08:01, 08:30, 09:02, 09:14, 09:20). " if auto else "")
                      + "Sign in: Lens → Brokers → Connect.", "reminded": times, "deps": a["deps"], "auto": auto},
             {"acc": a["id"]}, key=key, sev="alert" if slot >= 9 * 60 + 15 else "warn")
        told += 1
    return told


def data_reminders(c, now=None):
    """(admins) the data vendors' sign-in (each one that is switched on): a reminder at every slot 08:00 … 09:30 until connected; connected → closed with the time"""
    from . import dhan as dh, upstox as up, vendors
    now = now or datetime.now(IST)
    day = now.date().isoformat()
    slot = slot_now(now)
    told = 0
    try:
        s = fy.settings(c)
    except Exception:                                               # noqa: BLE001
        s = None
    try:
        d = dh.row(c)
    except Exception:                                               # noqa: BLE001
        d = None
    try:
        u = up.row(c)
    except Exception:                                               # noqa: BLE001
        u = None
    checks = []
    if s and vendors.is_on(s) and (s.get("app_id") or s.get("token_enc")):
        ok = fy.token_valid(s, now)
        at = s["token_at"].astimezone(IST).strftime("%H:%M") if ok and s.get("token_at") else None
        checks.append(("fyers", "Fyers", ok, at, "Hyperplane ⚙ Admin → Lens admin → Fyers login → Connect (Fyers' own page, about a minute)"))
    if d and vendors.is_on(d) and d.get("client_id") and "access_token" in (d.get("sealed") or {}):
        exp = d.get("token_exp")
        ok = bool(exp and exp > now)
        checks.append(("dhan", "Dhan", ok, None, "Hyperplane ⚙ Admin → Lens admin → Dhan login → paste a new token from web.dhan.co"))
    if u and vendors.is_on(u) and up.set_up(u):
        cur = up.current(u, now)
        checks.append(("upstox", "Upstox", bool(cur), None, "Lens → Data login → Upstox → paste the 1-year token (no daily sign-in then), or Connect"))
        if cur and cur[0] == "year" and (cur[1] - now).days < 14 and slot is not None and _meta(c, "upstox_year") != day:
            _set_meta(c, "upstox_year", day)
            post_admins(c, "data", "login", f"Upstox's 1-year token ends on {cur[1].astimezone(IST):%d %b}", {"text": "Make a new one on Upstox's developer page and "
                        "paste it in Lens → Data login → Upstox."}, key=f"data-upstox-year-{day}", sev="warn")
    for k, nm, ok, at, how in checks:
        key = f"data-{k}-{day}"
        if ok:
            title_ok = f"{nm} data: signed in for today{f' at {at}' if at else ''} ✓"
            if _meta(c, f"data_ok:{k}") == day:
                continue
            if c.execute("SELECT 1 FROM lens_inbox WHERE key = %s AND resolved_at IS NULL AND done_at IS NULL LIMIT 1", (key,)).fetchone():
                resolve_admins(c, key, title_ok, "signed in")       # (the morning's reminder, resolved — the person reviews it)
                _set_meta(c, f"data_ok:{k}", day)
            elif slot is not None:
                post_admins(c, "data", "login", title_ok, {"text": f"{nm}'s live prices and data are ready for today."}, key=key)
                resolve_admins(c, key)
                _set_meta(c, f"data_ok:{k}", day)
            continue
        if slot is None:
            continue
        sk = f"data_slot:{k}"
        if _meta(c, sk) == f"{day} {slot}":
            continue
        _set_meta(c, sk, f"{day} {slot}")
        post_admins(c, "data", "login", f"{nm} data is not signed in today", {"text": f"Live prices from {nm} wait for it. {how}.",
                    "slot": f"{slot // 60:02d}:{slot % 60:02d}"}, key=key, sev="alert" if slot >= 9 * 60 + 15 else "warn")
        told += 1
    return told


def research_done(c, run):
    """an optimization / template / LENS Agent / portfolio analysis finished or failed; a plain backtest only when it failed"""
    kind, st = run.get("kind"), run.get("status")
    if st not in ("done", "failed") or (kind == "backtest" and st != "failed") or kind == "blocks":
        return 0
    words = {"optimise": "Optimization", "tpl": "Templates", "agent": "LENS Agent", "portfolio": "Portfolio analysis", "compres": "Compound research", "pfdeep": "Deep portfolio research", "backtest": "Backtest"}
    nm = words.get(kind, kind.title())
    title = f"{nm} {'finished' if st == 'done' else 'failed'}: {run.get('name') or ''}".strip().rstrip(":")
    post(c, run["user_id"], "research", kind, title, {"text": run.get("message") or "", "status": st}, {"run": run["id"], "quant": run.get("quant_id"), **({"pm": int(run["pm"])} if run.get("pm") else {})},
         sev="info" if st == "done" else "warn")
    return 1


def reminders_due(c):
    """Remind me later (owner 2026-12-15: "a complete, easy reminder in the inbox"): a notice whose time came is unread again, back on top
    and sent to the phone again (and out of Done)"""
    return c.execute("UPDATE lens_inbox SET remind_at = NULL, read_at = NULL, done_at = NULL, pushed_at = NULL, updated_at = now(), "
                     "body = body || jsonb_build_object('reminded_you', to_char(now() AT TIME ZONE 'Asia/Kolkata', 'DD Mon HH24:MI')) "
                     "WHERE remind_at IS NOT NULL AND remind_at <= now()").rowcount


def cleanup(c):
    return c.execute("DELETE FROM lens_inbox WHERE updated_at < now() - make_interval(days => %s)", (KEEP_DAYS,)).rowcount


def tick(c, now=None):
    """lens-worker, every loop: new trades / orders, the morning reminders, the day's summary at each market's close (once a day)"""
    now = now or datetime.now(IST)
    n = scan(c)
    n += reminders_due(c)
    n += broker_reminders(c, now)
    n += data_reminders(c, now)
    day = now.date()
    for mk, at in (("NSE", 15 * 60 + 40), ("MCX", 23 * 60 + 58)):
        if now.weekday() < 5 and now.hour * 60 + now.minute >= at and _meta(c, f"day_summary:{mk}") != str(day):
            _set_meta(c, f"day_summary:{mk}", str(day))
            n += day_summary(c, mk, day)
            from .live import pfwatch                    # the live portfolios' watch: fading, past the backtest's fall, near the limit (2026-12-17)
            n += pfwatch.check(c, mk, day)
    dd = session.day_of(session.DELTA, now) - timedelta(days=1)   # Delta Exchange: every day of the year, its day ends at 17:30
    at = now.hour * 60 + now.minute
    if 17 * 60 + 40 <= at and _meta(c, "day_summary:DELTA") != str(dd):
        _set_meta(c, "day_summary:DELTA", str(dd))
        from .live import pfwatch
        n += day_summary(c, "DELTA", dd) + pfwatch.check(c, "DELTA", dd)
    if _meta(c, "inbox_cleanup") != str(day):
        _set_meta(c, "inbox_cleanup", str(day))
        cleanup(c)
    return n
