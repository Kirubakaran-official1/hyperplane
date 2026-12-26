"""The written cases of world.py: one per bug found in live trading, or per situation the owner named — each on NSE and MCX, bought and sold.

A case = a spec as world.spec_of makes, plus "expect": flat (nothing left at the broker), net (exactly this), most / least (orders placed on an
account), alert (words that must have been said). The money rules (world.Watch) hold in every one of them as well.

  bash tests/live/world.sh --named        ·   --only "closed by hand" --par 1 --show"""
OPT = {"NSE": (2, "NIFTYC25000", 65, 555), "MCX": (6, "CRUDEOILMC5200", 10, 540)}
CASES = []


def minutes(t):
    return int(t[:2]) * 60 + int(t[3:5])


def make(name, mkt, side, acts=(), jumps=(), ins=(2,), outs=(6,), start="11:02:10", secs=600, calm=330, lots=1, sl=12, tp=None, trail=None, st=None, deps=None,
         expect=None, date="2026-12-28", accounts=1, end=None, **more):
    """one day: the entry on the close of minute `ins` after `start` (minute 2 = 170 s into the case), the exit on the close of `outs` (6 = 410 s)"""
    i, _, _, op = OPT[mkt]
    m0 = minutes(start) - op
    down = 1 if side == "buy" else -1                                # (a jump of −20 % for a bought leg = +20 % for a sold one)

    def dep(n, **k):
        leg = {"i": k.get("i", i), "side": k.get("side", side), "sl": k.get("sl", sl), "tp": k.get("tp", tp)}
        if k.get("trail", trail):
            leg["trail"] = k.get("trail", trail)
        d = {"name": f"Q{n + 1}", "acc": k.get("acc", 0), "mkt": mkt, "legs": [leg] + k.get("legs", []), "lots": k.get("lots", lots), "pos": False,
             "plan": {date: {"in": [m0 + x for x in k.get("ins", ins)], "out": [m0 + x for x in k.get("outs", outs)]}},
             "settings": {"entry_at": "00", "sl_at_broker": True, "squareoff_on_fail": True, **(st or {}), **k.get("st", {})}}
        if end:
            d["end"] = end
        return d
    CASES.append({"name": f"{name} · {mkt} {side}", "seed": len(CASES) + 1, "days": [f"{date}T{start}"], "secs": [secs], "calm": [calm], "vol": 0.0003,
                  "accounts": [{"broker": b, "id": f"N{n}"} for n, b in enumerate(("shoonya", "flattrade")[:accounts])],
                  "deps": [dep(n, **k) for n, k in enumerate(deps or [{}])], "acts": [{"day": 0, **a} for a in acts],
                  "jumps": [[0, i, at, 1 + down * x] for at, x in jumps], "expect": {"flat": True} if expect is None else expect, **more})


def night(name, mkt, side, acts=(), jumps=(), outs=(5,), expect=None, sl=12, lots=1, dates=("2026-12-28", "2026-12-29"), **more):
    """a positional trade: bought a few minutes before the close, held overnight, the exit on the 5th minute of the next day"""
    i, _, _, op = OPT[mkt]
    a, b, secs = ("15:19:20", "09:14:20", 760) if mkt == "NSE" else ("23:42:20", "08:59:20", 860)
    dn = 1 if side == "buy" else -1
    CASES.append({"name": f"{name} · {mkt} {side}", "seed": len(CASES) + 1, "days": [f"{dates[0]}T{a}"] + [f"{x}T{b}" for x in dates[1:]],
                  "secs": [secs] + [720] * (len(dates) - 1), "calm": [420] * len(dates), "vol": 0.0003,
                  "accounts": [{"broker": "shoonya", "id": "N0"}],
                  "deps": [{"name": "Q1", "acc": 0, "mkt": mkt, "legs": [{"i": i, "side": side, "sl": sl, "tp": None}], "lots": lots, "pos": True,
                            "plan": {dates[0]: {"in": [minutes(a) - op + 2], "out": []}, dates[-1]: {"in": [], "out": list(outs)}},
                            "settings": {"entry_at": "00", "product": "NRML", "sl_at_broker": True, "squareoff_on_fail": True}}],
                  "acts": list(acts), "jumps": [[d, i, at, 1 + dn * x] for d, at, x in jumps], "expect": {"flat": True} if expect is None else expect, **more})


for M in ("NSE", "MCX"):
    IX, SYM, LOT, _ = OPT[M]
    for SD in ("buy", "sell"):
        D = 1 if SD == "buy" else -1

        def case(name, *a, **k):
            make(name, M, SD, *a, **k)

        def F(kind, at, secs, **k):
            return {"at": at, "do": "fault", "kind": kind, "secs": secs, "who": IX if kind in ("empty", "thin", "still") else 0, **k}

        def A(do, at, **k):
            return {"at": at, "do": do, **({"acc": 0, "i": IX} if do in ("hand", "part", "nostop", "add") else {"acc": 0} if do in ("signin", "signout", "halt", "unhalt", "remove")
                                           else {} if do == "restart" else {"dep": 0}), **k}
        # ── plain ──
        case("a plain trade", expect={"flat": True, "most": 3, "least": 3})
        case("the stop loss is hit inside the minute", jumps=[(265, -0.2)], expect={"flat": True, "most": 3})
        case("the target is hit inside the minute", jumps=[(265, 0.3)], tp=20)
        case("a trailing stop: up, then back", jumps=[(235, 0.2), (295, -0.12)], trail={"x": 5, "y": 3})
        case("the stop is not kept at the broker (Lens watches)", jumps=[(265, -0.2)], st={"sl_at_broker": False}, expect={"flat": True, "most": 2})
        case("the price jumps through the stop's limit", jumps=[(265, -0.4)], st={"sll_buffer_pct": 0.0})
        for at in ("59", "01"):
            case(f"entry at :{at}", st={"entry_at": at}, expect={"flat": True, "most": 3, "least": 3})
        # ── the owner in the broker's own app (the "zombie" of December) ──
        case("closed by hand, then the exit signal", [A("hand", 215)], expect={"flat": True, "most": 2})
        case("closed by hand, then the stop's price", [A("hand", 215)], jumps=[(265, -0.2)], expect={"flat": True, "most": 2})
        case("closed by hand, the stop only watched by Lens", [A("hand", 215)], jumps=[(265, -0.2)], st={"sl_at_broker": False}, expect={"flat": True, "most": 1})
        case("closed by hand while Lens is down", [A("restart", 200, secs=40), A("hand", 215)], expect={"flat": True, "most": 2})
        case("closed by hand in the exit's own second", [A("hand", 410.1)], expect={"flat": True, "most": 4})
        case("closed by hand while the position book cannot be read", [F("posbook", 210, 100), A("hand", 215)], expect={"flat": True, "most": 3})
        case("a part closed by hand, then the exit", [A("part", 215)], lots=4)
        case("a part closed by hand, then the stop's price", [A("part", 215)], lots=4, jumps=[(265, -0.2)])
        case("the stop cancelled at the broker", [A("nostop", 215)], jumps=[(300, -0.2)])
        case("bought more by hand: Lens closes only its own", [A("add", 215, q=2 * D)], expect={"net": {SYM: 2 * D * LOT}})
        # ── Lens restarts ──
        for s in (3, 45):
            case(f"a restart of {s} s while it holds", [A("restart", 215, secs=s)], expect={"flat": True, "most": 4})
        case("the stop's price comes while Lens is down", [A("restart", 215, secs=45)], jumps=[(235, -0.2)], expect={"flat": True, "most": 3})
        case("the same with the stop not at the broker", [A("restart", 215, secs=45)], jumps=[(235, -0.2)], st={"sl_at_broker": False})
        for s in (170.15, 170.6, 171.5):
            case(f"a restart in the entry ({s - 170:.2f} s in)", [A("restart", s, secs=8)])
        for s in (410.15, 410.6):
            case(f"a restart in the exit ({s - 410:.2f} s in)", [A("restart", s, secs=8)], calm=450, secs=700)
        case("the exit signal comes while Lens is down", [A("restart", 395, secs=40)], calm=450, secs=700)
        case("three restarts in a row", [A("restart", 200, secs=5), A("restart", 225, secs=5), A("restart", 250, secs=5)])
        # ── the broker ──
        case("the order book cannot be read in the entry", [F("book", 165, 45)], st={"entry_retries": 2, "entry_cancel_s": 5}, expect={"flat": True, "most": 4})
        case("the order book cannot be read in the exit", [F("book", 405, 45)], calm=460, secs=700)
        case("the position book cannot be read in the exit", [F("posbook", 405, 45)], calm=460, secs=700)
        case("the position book is late", [F("lag", 160, 150, v=4)])
        case("no answer to the entry", [F("lost", 169, 6)])
        case("no answer to the exit", [F("lost", 409, 12)], calm=440, secs=700)
        case("the broker's internet is down in the exit", [F("net", 405, 50)], calm=470, secs=700)
        case("a margin shortfall: no trade, no stream of orders", [F("margin", 160, 100)], expect={"flat": True, "most": 2})
        case("orders refused in the entry", [F("refuse", 160, 100)], expect={"flat": True, "most": 2})
        case("orders refused in the exit", [F("refuse", 405, 50)], calm=470, secs=900)
        # case 53800: refused round after round, the account stopped and resumed each time → Lens gave the exit up; the last Resume must close it
        case("the exit refused until Lens gave up, then Resume orders", [F("refuse", 405, 330)] + [A("unhalt", t, acc=0) for t in (440, 520, 600, 760)],
             calm=770, secs=1100)
        # cases 51512, 57070: the owner already holds the contract the other way by hand — the broker nets the two; Lens says so and sends no exit
        case("held by hand the other way before the entry", [A("add", 60, acc=0, i=IX, q=-2 * D)],
             expect={"net": {SYM: -D * LOT}, "most": 3, "alert": ["the OTHER way"]})
        case("taken, then refused (price band) in the exit", [F("later", 405, 30)], calm=470, secs=900)
        case("too many requests, says the broker, in the exit", [F("rate", 405, 30)], calm=460, secs=700)
        case("slow answers all through", [F("slow", 160, 160, v=5)])
        case("no buyer in the exit", [F("empty", 405, 60)], calm=480, secs=900)
        case("few buyers in the exit", [F("thin", 405, 60)], calm=480, secs=900, lots=10)
        case("few sellers in the entry", [F("thin", 165, 60)], lots=10)
        case("many freeze slices", lots=200, secs=700)
        case("many freeze slices, the stop's price", lots=200, jumps=[(300, -0.2)], secs=700)
        # ── the session at the broker ──
        case("signed in elsewhere while it holds, then again in Lens", [A("signin", 215, gap=3.0)])
        case("signed out over the exit, then signed in", [A("signout", 380), A("signin", 450)], calm=460, secs=800)
        case("signed out, the stop's price, signed in", [A("signout", 215), A("signin", 320)], jumps=[(265, -0.2)])
        case("Stop all orders over the exit, then Resume", [A("halt", 380), A("unhalt", 450)], calm=460, secs=800)
        # ── the owner in Lens ──
        case("Pause and Run while it holds", [A("pause", 215), A("run", 260)])
        case("Pause: the open trade still ends", [A("pause", 215)])
        case("Stop while it holds", [A("stop", 215)], outs=(9,))
        case("Stop in the entry's second", [A("stop", 170.3)], outs=(9,))
        case("Stop after it was closed by hand", [A("hand", 215), A("stop", 235)], outs=(9,), expect={"flat": True, "most": 2})
        case("Square off one leg", [A("square", 215, tno=1, k=0)], outs=(9,))
        case("Square off pressed twice", [A("square", 215, tno=1, k=0), A("square", 215.4, tno=1, k=0)], outs=(9,))
        case("Edit in the entry's second", [A("edit", 170.3)])
        case("Edit in the exit's second", [A("edit", 410.3)], calm=440, secs=700)
        case("deleted while it holds: said", [A("delete", 215)], expect={"alert": [SYM]})
        case("the account removed while it holds: said", [A("remove", 215)], expect={"alert": [SYM]})
        # ── Lens's own parts ──
        case("the database is away at the entry", [F("db", 165, 40)], expect={})
        case("the database is away at the exit", [F("db", 400, 60)], calm=480, secs=700)
        case("the database is away, the stop's price", [F("db", 215, 100)], jumps=[(265, -0.2)])
        case("both feeds are away over the exit", [{"at": 380, "do": "fault", "kind": "feed", "secs": 60, "who": None}], calm=460, secs=800)
        case("one feed is away", [{"at": 100, "do": "fault", "kind": "feed", "secs": 200, "who": "fyers"}], jumps=[(265, -0.2)])
        case("the contract does not trade for a while", [F("still", 200, 100)])
        case("junk ticks", [{"at": 100, "do": "fault", "kind": "junk", "secs": 200, "who": None}], expect={"flat": True, "most": 3})
        case("the disk is full", [F("disk", 100, 200)])
        case("the engine fails for a minute while it holds", [F("step", 215, 100)])
        case("the quant cannot be built after a restart", [F("build", 200, 90), A("restart", 210, secs=5)])
        # ── several quants ──
        case("two quants hold the same contract, one is stopped out", deps=[{"sl": 8}, {"sl": 40}], jumps=[(265, -0.15)])
        case("two quants hold the same contract, closed by hand", [A("hand", 215)], deps=[{}, {"outs": (7,)}], secs=700)
        case("one buys what the other sells, a restart", [A("restart", 215, secs=8)], deps=[{"lots": 3}, {"side": "sell" if SD == "buy" else "buy", "outs": (7,)}], secs=700)
        case("two accounts, one signed out", [A("signout", 215), A("signin", 320)], deps=[{}, {"acc": 1}], accounts=2)
        case("four quants enter in one second", deps=[{}, {}, {}, {}], secs=700)
        # ── the end of the session ──
        t0, e1 = ("15:19:20", "15:25") if M == "NSE" else ("23:43:20", "23:50")
        for w, x in (("", []), (", orders refused", [F("refuse", 335, 50)]), (", a restart", [A("restart", 335, secs=25)]), (", no buyer", [F("empty", 335, 60)])):
            case(f"the day's end{w}", x, start=t0, outs=(), end=e1, calm=400, secs=640 if M == "NSE" else 700)
        t0, e1 = ("15:23:20", "15:29") if M == "NSE" else ("23:48:20", "23:54")
        case("the exit in the last minute", start=t0, outs=(), end=e1, calm=250, secs=400)
        case("the exit in the last minute, 200 lots", start=t0, outs=(), end=e1, calm=250, secs=400, lots=200)
        # ── overnight ──
        def B(d, a):
            return {"day": d, **a}
        night("held overnight", M, SD)
        night("held overnight, a restart before the close", M, SD, [B(0, A("restart", 300, secs=20))])
        night("held overnight, a restart just after the open", M, SD, [B(1, A("restart", 80, secs=20))])
        night("held overnight, the gap is past the stop", M, SD, jumps=[(1, 2, -0.3)])
        night("held overnight, closed by hand before the close", M, SD, [B(0, A("hand", 400))])
        night("held overnight, closed by hand in the morning", M, SD, [B(1, A("hand", 150))])
        night("held overnight, signed out in the morning", M, SD, [B(1, A("signout", 20)), B(1, A("signin", 120))])
        night("held overnight, orders refused at the open", M, SD, [B(1, F("refuse", 30, 90))], jumps=[(1, 2, -0.3)])
        night("held overnight, the position book not readable at the open", M, SD, [B(1, F("posbook", 20, 100))])
        # case 54987: … until after its exit was due → the leg was neither compared nor tried again, for ever
        night("held overnight, the position book not readable until after the exit", M, SD, [B(1, F("posbook", 20, 440))], calm=[420, 470])
        night("held overnight, 200 lots", M, SD, lots=200)
        night("held over the weekend", M, SD, dates=("2026-12-25", "2026-12-28"))
        night("held over a holiday", M, SD, dates=("2026-12-24", "2026-12-25", "2026-12-28"), closed=(f"{M}:1",))
        night("held over a holiday, the gap is past the stop", M, SD, dates=("2026-12-24", "2026-12-25", "2026-12-28"), closed=(f"{M}:1",), jumps=[(2, 2, -0.3)])
        case("a holiday: no prices, no order", closed=(M,), expect={"flat": True, "most": 0})
    if M == "MCX":                                                   # in US summer the commodity market shuts at 23:30, whatever the quant's end time says
        for SD in ("buy", "sell"):
            make("US summer: out before 23:30", M, SD, start="23:21:20", date="2026-07-06", outs=(), end="23:45", secs=640, calm=300, mcx_close=30)
