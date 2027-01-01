"""The market-data vendors together (owner 2027-01-01: "I need the switch for every data vendor in the Data login page … once the Dhan
subscription is closed I can turn off Dhan … I can reuse Dhan for any historical data if needed").

  · On / off = the settings' own `mode`: 'paused' is off; `mode_on` remembers what it was, so switching on brings it back.
    Off = no live prices, no renewals, no reminders. What is stored stays, and a history job can still be started by hand with a good sign-in.
  · The main vendor = lens_limits.live_primary: its prices are used; the others step in per instrument after 3 s of silence, in this order.
  · Switching the main vendor off hands the main place to the next one that is on and signed in. Without any other, the admin must confirm."""
from datetime import datetime

from . import dhan, fyers, upstox

ORDER = ("fyers", "dhan", "upstox")
NAME = {"fyers": "Fyers", "dhan": "Dhan", "upstox": "Upstox"}
SETTINGS = {"fyers": fyers.settings, "dhan": dhan.row, "upstox": upstox.row}
DEFAULT_ON = {"fyers": "auto", "dhan": "auto", "upstox": "manual"}
SCHEMA = "".join(f"ALTER TABLE {v}_settings ADD COLUMN IF NOT EXISTS mode_on text;\n" for v in ORDER)


class Confirm(Exception):
    """the change leaves Lens without live prices: the admin must say yes"""


def is_on(r):
    return r.get("mode") != "paused"


def set_up(v, r):
    return bool((r.get("app_id") or r.get("token_enc")) if v == "fyers" else r["client_id"] if v == "dhan" else upstox.set_up(r))


def signed_in(v, r, now=None):
    now = now or datetime.now(fyers.IST)
    if v == "fyers":
        return fyers.token_valid(r, now)
    if v == "dhan":
        return bool(r["client_id"] and "access_token" in r["sealed"] and not (r.get("token_exp") and r["token_exp"] <= now))
    return upstox.current(r, now) is not None


def off_why(v, r, now=None):
    """why a vendor gives no live prices by its settings — None when it can"""
    if not set_up(v, r):
        return f"{NAME[v]} is not set up"
    if not is_on(r):
        return "Switched off"
    return None if signed_in(v, r, now) else f"{NAME[v]} is not signed in"


def main_vendor(c):
    r = c.execute("SELECT live_primary FROM lens_limits WHERE id = 1").fetchone()
    return r["live_primary"] if r and r["live_primary"] in ORDER else "fyers"


def view(c):
    now = datetime.now(fyers.IST)
    main = main_vendor(c)
    out = []
    for v in ORDER:
        r = SETTINGS[v](c)
        out.append({"key": v, "name": NAME[v], "on": is_on(r) and set_up(v, r), "set_up": set_up(v, r), "signed_in": signed_in(v, r, now), "main": v == main,
                    "until": None if not signed_in(v, r, now) else r.get("token_exp") if v == "dhan" else upstox.current(r, now)[1] if v == "upstox" else None})
    return out


def usable(c, besides=None):
    """the vendors that are on and signed in"""
    return [x["key"] for x in view(c) if x["on"] and x["signed_in"] and x["key"] != besides]


def set_main(c, v):
    if v not in ORDER:
        raise ValueError("No such vendor")
    why = off_why(v, SETTINGS[v](c))
    if why:
        raise ValueError(f"Switch {NAME[v]} on first" if why == "Switched off" else f"{why} — sign in first")
    c.execute("UPDATE lens_limits SET live_primary = %s WHERE id = 1", (v,))


def switch(c, v, on, who, sure=False):
    """→ a line that says what changed"""
    if v not in ORDER:
        raise ValueError("No such vendor")
    r = SETTINGS[v](c)
    if on and not set_up(v, r):
        raise ValueError(f"Set up {NAME[v]} first")
    if on == is_on(r):
        return f"{NAME[v]} is already {'on' if on else 'off'}"
    main = main_vendor(c)
    others = usable(c, v)
    if not on:
        if not others and not sure:
            n = c.execute("SELECT count(*) AS n FROM live_deployments WHERE status IN ('running', 'paused', 'stopping')").fetchone()["n"]
            raise Confirm(f"No other vendor is signed in. With {NAME[v]} off, Lens has no live prices"
                          + (f" — {n} live quant{'s' if n != 1 else ''} would stop trading, and no stop loss would be watched." if n else "."))
        c.execute(f"UPDATE {v}_settings SET mode_on = mode, mode = 'paused', updated_at = now() WHERE id = 1")
        if main == v and others:
            c.execute("UPDATE lens_limits SET live_primary = %s WHERE id = 1", (others[0],))
            return f"{NAME[v]} is off. {NAME[others[0]]} is the main vendor now"
        return f"{NAME[v]} is off"
    c.execute(f"UPDATE {v}_settings SET mode = COALESCE(NULLIF(mode_on, 'paused'), %s), updated_at = now() WHERE id = 1", (DEFAULT_ON[v],))
    if not signed_in(v, r):
        return f"{NAME[v]} is on. Sign in to get its prices"
    if main != v and main not in others:                        # the main vendor is off or not signed in: this one takes its place
        c.execute("UPDATE lens_limits SET live_primary = %s WHERE id = 1", (v,))
        return f"{NAME[v]} is on, and the main vendor now"
    return f"{NAME[v]} is on"
