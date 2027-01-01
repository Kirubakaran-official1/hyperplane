"""The feeds' reliability by day (owner 2026-12-15: "in the Lens admin, every day a Fyers and Dhan chart to track the reliability of the
streaming — whatever is connected"). Reads live_feed_minutes (one row a vendor a minute, written by the hub) and gives each market minute of
each vendor one state:
  ok    — connected the whole minute and its prices came in, no instrument left quiet while another vendor's prices came;
  gaps  — connected, but some instruments it follows were quiet ≥ 3 s while another vendor ticked them (more than GAP_MIN and more than GAP_SHARE of subscribed);
  down  — not connected for part of the minute (< UP_SHARE of it), or connected with no price at all;
  none  — no record: the live service itself was not running.
A market minute = any vendor had prices in it, or a weekday minute of the NSE session (09:15 – 15:29) on a day some vendor had prices (so a
holiday or a weekend is never counted, and a feed that stays down through the NSE session is). A vendor is shown for a day only when it was
connected at some point that day ("whatever is connected")."""
from datetime import date

from ..vendors import ORDER as VENDORS

UP_SHARE = 0.8
GAP_MIN, GAP_SHARE = 3, 0.15      # (measured on the server 2026-12-15: a healthy minute leaves 1 – 5 % of 4,488 instruments quiet on
                                  # one feed — thin options; healthy days peak at ~10 %; real trouble 50 – 87 % — 11 Dec 2,224 – 2,509, 13 Dec 3,901)
NSE = (9 * 60 + 15, 15 * 60 + 30)
STATES = ("ok", "gaps", "down", "none")


def state(r):
    """one row (dict) → its state"""
    if r["up_s"] < UP_SHARE * r["secs"] or r["ticks"] <= 0:
        return "down"
    if r["silent"] > max(GAP_MIN, GAP_SHARE * (r["subscribed"] or 0)):
        return "gaps"
    return "ok"


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return None if not n else (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0)


def day_view(day, rows, minutes=True):
    """rows of one day (dicts: vendor, m, secs, up_s, status, ticks, seen, silent, subscribed, d50, d99) → {vendors, summary, minutes}"""
    by = {}
    for r in rows:
        by.setdefault(r["vendor"], {})[r["m"]] = r
    vendors = [v for v in VENDORS if v in by and any(r["up_s"] > 0 for r in by[v].values())]
    live = {m for v in by.values() for m, r in v.items() if r["ticks"] > 0}
    if not live:                                                   # nobody had a price all day: a holiday / weekend / the service was off
        return {"day": str(day), "vendors": [], "summary": {}, "minutes": {}, "market": []}
    d = day if isinstance(day, date) else date.fromisoformat(str(day))
    market = set(live)
    if d.weekday() < 5:
        market |= set(range(*NSE))
    market = sorted(market)
    summary, mins = {}, {}
    for v in vendors:
        rs = by[v]
        cnt = dict.fromkeys(STATES, 0)
        run = longest = 0
        out = []
        for m in market:
            r = rs.get(m)
            st = state(r) if r else "none"
            cnt[st] += 1
            run = run + 1 if st == "down" else 0
            longest = max(longest, run)
            if minutes:
                out.append([m, st, None if not r or r["d50"] is None else round(r["d50"]), None if not r or r["d99"] is None else round(r["d99"]),
                            r["ticks"] if r else 0, r["silent"] if r else 0])
        good = [rs[m]["d50"] for m in market if m in rs and rs[m]["d50"] is not None and rs[m]["ticks"] > 0]
        worst = [rs[m]["d99"] for m in market if m in rs and rs[m]["d99"] is not None and rs[m]["ticks"] > 0]
        seen = len(market) - cnt["none"]
        summary[v] = {**cnt, "market": len(market), "recorded": seen,
                      "pct": round(100.0 * cnt["ok"] / seen, 1) if seen else None,           # of the minutes the service recorded
                      "delay": None if not good else round(_median(good)), "worst": None if not worst else round(max(worst)),
                      "longest_down": longest}
        if minutes:
            mins[v] = out
    return {"day": str(d), "vendors": vendors, "summary": summary, "minutes": mins, "market": [market[0], market[-1]]}


def load(c, day=None, trend_days=30):
    """the admin's view: the list of days with a record, one day minute by minute (default the newest), and the last trend_days' summaries"""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    days = [r["day"] for r in c.execute("SELECT DISTINCT day FROM live_feed_minutes ORDER BY day DESC LIMIT 90").fetchall()]
    if day is None and days:
        day = days[0]
    rows = c.execute("SELECT day, vendor, m, secs, up_s, status, ticks, seen, silent, subscribed, d50, d99 FROM live_feed_minutes "
                     "WHERE day > %s::date - %s ORDER BY day, vendor, m", (days[0] if days else date.today(), trend_days)).fetchall() if days else []
    per = {}
    for r in rows:
        per.setdefault(r["day"], []).append(r)
    trend = []
    for d in sorted(per):
        dv = day_view(d, per[d], minutes=False)
        for v in dv["vendors"]:
            trend.append({"day": str(d), "vendor": v, **dv["summary"][v]})
    rec = {r["vendor"]: r["reconnects"] for r in c.execute("SELECT vendor, reconnects FROM live_feed_stats WHERE day = %s", (day,)).fetchall()} if day else {}
    if day is not None and day not in per:
        per[day] = c.execute("SELECT day, vendor, m, secs, up_s, status, ticks, seen, silent, subscribed, d50, d99 FROM live_feed_minutes "
                             "WHERE day = %s ORDER BY vendor, m", (day,)).fetchall()
    view = day_view(day, per.get(day, [])) if day is not None else {"day": None, "vendors": [], "summary": {}, "minutes": {}, "market": []}
    for v in view["summary"]:
        view["summary"][v]["reconnects"] = rec.get(v)
    return {"days": [str(d) for d in days], **view, "trend": trend,
            "rules": {"up_share": UP_SHARE, "gap_min": GAP_MIN, "gap_share": GAP_SHARE}}
