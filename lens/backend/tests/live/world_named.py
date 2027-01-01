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
        leg = {"i": k.get("i", i), "side": k.get("side", side), "sl": k.get("sl", sl), "tp": k.get("tp", tp), **({"re": k["re"]} if k.get("re") else {})}
        if k.get("trail", trail):
            leg["trail"] = k.get("trail", trail)
        d = {"name": f"Q{n + 1}", "acc": k.get("acc", 0), "mkt": mkt, "legs": [leg] + k.get("legs", []), "lots": k.get("lots", lots), "pos": False,
             "plan": {date: {"in": [m0 + x for x in k.get("ins", ins)], "out": [m0 + x for x in k.get("outs", outs)],
                               **({"adj": [[m0 + g, c, o] for g, c, o in k["adj"]]} if k.get("adj") else {})}},
             "settings": {"entry_at": "00", "sl_at_broker": True, "squareoff_on_fail": True, **(st or {}), **k.get("st", {})}}
        if end:
            d["end"] = end
        return d
    CASES.append({"name": f"{name} · {mkt} {side}", "seed": len(CASES) + 1, "days": [f"{date}T{start}"], "secs": [secs], "calm": [calm], "vol": 0.0003,
                  "accounts": [{"broker": b, "id": f"N{n}"} for n, b in enumerate(("shoonya", "flattrade")[:accounts])],
                  "deps": [dep(n, **k) for n, k in enumerate(deps or [{}])], "acts": [{"day": 0, **a} for a in acts],
                  "jumps": [[0, i, at, 1 + down * x] for at, x in jumps], "expect": {"flat": True} if expect is None else expect, **more})


def night(name, mkt, side, acts=(), jumps=(), outs=(5,), expect=None, sl=12, lots=1, dates=("2026-12-28", "2026-12-29"), accs=1, **more):
    """a positional trade: bought a few minutes before the close, held overnight, the exit on the 5th minute of the next day"""
    i, _, _, op = OPT[mkt]
    a, b, secs = ("15:19:20", "09:14:20", 760) if mkt == "NSE" else ("23:42:20", "08:59:20", 860)
    dn = 1 if side == "buy" else -1
    CASES.append({"name": f"{name} · {mkt} {side}", "seed": len(CASES) + 1, "days": [f"{dates[0]}T{a}"] + [f"{x}T{b}" for x in dates[1:]],
                  "secs": [secs] + [720] * (len(dates) - 1), "calm": [420] * len(dates), "vol": 0.0003,
                  "accounts": [{"broker": b, "id": f"N{n}"} for n, b in enumerate(("shoonya", "flattrade")[:accs])],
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
        case("Pause: a re-entry of the open trade keeps its target and trail", [A("pause", 215)], jumps=[(265, -0.13)], outs=(9,), tp=30, secs=860,
             trail={"x": 15, "y": 9}, deps=[{"re": 2}])
        case("Stop while it holds", [A("stop", 215)], outs=(9,))
        case("Stop in the entry's second", [A("stop", 170.3)], outs=(9,))
        case("Stop after it was closed by hand", [A("hand", 215), A("stop", 235)], outs=(9,), expect={"flat": True, "most": 2})
        case("Square off one leg", [A("square", 215, tno=1, k=0)], outs=(9,))
        case("Square off pressed twice", [A("square", 215, tno=1, k=0), A("square", 215.4, tno=1, k=0)], outs=(9,))
        case("Edit in the entry's second", [A("edit", 170.3)])
        case("Edit in the exit's second", [A("edit", 410.3)], calm=440, secs=700)
        case("deleted while it holds: said", [A("delete", 215)], expect={"alert": [SYM]})
        case("the account removed while it holds: said", [A("remove", 215)], expect={"alert": [SYM]})
        case("the account removed while Lens is down and a trade is held: said", [A("restart", 212, secs=25), A("remove", 222)], expect={"alert": [SYM]})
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
        # ── another broker account (swap.py, owner 2026-12-27) ──
        def SW(at, to=1, **k):
            return A("swap", at, to=to, dep=0, **k)
        two = {"accounts": 2, "ins": (2, 8), "outs": (6, 11), "secs": 900, "calm": 760}
        case("another account before it traded", [SW(60)], accounts=2, expect={"flat": True, "swap": {"inbox": 0, "to": 1, "closed": 1}})
        case("another account while it holds, closed by hand", [SW(240), A("hand", 300)], **two, expect={"flat": True, "swap": {"inbox": 1, "to": 1, "closed": 2}})
        case("another account in the second of its entry", [SW(171), A("hand", 420)], **two, expect={"flat": True, "swap": {"to": 1, "closed": 2}})
        case("another account in the second of its exit", [SW(409.5), A("hand", 520)], **two, expect={"flat": True, "swap": {"to": 1, "closed": 2}})
        case("another account as the stop is touched", [SW(251), A("hand", 340)], jumps=[(250, -.13), (251, .06)], **two, expect={"flat": True, "swap": {"to": 1, "closed": 2}})
        case("another account, the old one signed out", [A("signout", 200), SW(240), A("hand", 300)], **two, expect={"flat": True, "swap": {"inbox": 1, "to": 1, "closed": 2}})
        case("another account, the old one on hold", [A("halt", 200), SW(240), A("hand", 300)], **two, expect={"flat": True, "swap": {"inbox": 1, "to": 1, "closed": 2}})
        case("another account, then a restart", [SW(240), A("restart", 262, secs=15), A("hand", 330)], **two, expect={"flat": True, "swap": {"inbox": 1, "to": 1, "closed": 2}},
             norest=True)
        case("another account, closed by hand, the stop fills as well: said", [SW(240), A("hand", 246), A("hand", 268)], jumps=[(248, -.13), (249.5, .06)], **two,
             expect={"flat": True, "alert": ["the OTHER way"], "swap": {"to": 1, "closed": 2}})
        for s in (171.05, 171.15, 171.3, 409.6, 410.1, 410.3):   # (case 5001233: 20 left at the old broker without a word)
            case(f"another account, asked while Lens is down since the second of an order ({s})", [A("restart", s, secs=20), SW(s + 8), A("hand", s + 110)], **two,
                 expect={"flat": True, "swap": {"to": 1, "closed": 2}})
        case("another account and back the same day", [SW(240), A("hand", 280), SW(330, to=0)], **two, expect={"flat": True, "swap": {"moved": 2, "inbox": 1, "to": 1, "closed": 2}})
        case("another account and back, the trade still open there", [SW(240), SW(330, to=0), A("hand", 400)], **two,
             expect={"flat": True, "swap": {"moved": 2, "inbox": 1, "to": 1, "closed": 2}})
        case("another account while the database is away", [F("db", 238, 20), SW(240), A("hand", 330)], **two, expect={"flat": True, "swap": {"to": 1, "closed": 2}})
        case("another account, a second quant stays in the same contract", [SW(240), A("part", 300)], deps=[{}, {"ins": (2, 8), "outs": (6, 11)}], **two,
             expect={"flat": True, "swap": {"inbox": 1, "to": 1, "closed": 2}})
        case("another account while paused", [A("pause", 200, dep=0), SW(240), A("hand", 300), A("run", 330, dep=0)], **two, expect={"flat": True, "swap": {"inbox": 1, "to": 1, "closed": 2}})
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
        def NS(d, at, to=1):
            return {"day": d, "do": "swap", "at": at, "dep": 0, "to": to}
        def XP(day):
            return {"flat": True, "swap": {"inbox": 1, "closed": 1, "day": day}}
        night("another account while held, before the close", M, SD, [NS(0, 400), B(0, A("hand", 440))], expect=XP(0), accs=2)
        night("another account after the close, closed by hand in the morning", M, SD, [NS(0, 700 if M == "NSE" else 800), B(1, A("hand", 90))], expect=XP(0), accs=2)
        night("another account before the open, closed by hand", M, SD, [NS(1, 12), B(1, A("hand", 90))], expect=XP(0), accs=2)
        night("another account in the morning, held from yesterday", M, SD, [NS(1, 150), B(1, A("hand", 200))], expect=XP(1), accs=2)
        night("held overnight: the profit is in the day's total", M, SD, expect={"flat": True, "swap": {"moved": 0, "inbox": 0, "closed": 1}})
        # ── several exits in the same second (owner 2026-12-30: "which will place the exit order and which one get cancelled") ──
        # the exit signal is the close of minute 6 = 410 s. Whatever comes first owns the leg; the others find it busy or gone
        J2 = 3 if M == "NSE" else 7                                  # a second contract, for legs and adjustments
        SQ, ST = A("square", 410.1, tno=1, k=0), A("stop", 410.1)
        both = {"legs": [{"i": J2, "side": "sell" if SD == "buy" else "buy", "sl": 12, "tp": None}]}
        for at in (409.5, 409.95, 410.05, 410.3, 411.0):
            for w, st in (("", {}), (", Lens watches", {"sl_at_broker": False})):
                n = 3 if st else 4
                case(f"the exit signal + the stop loss ({at - 410:+.2f} s){w}", jumps=[(at, -0.13)], st=st, calm=440, secs=700, expect={"flat": True, "most": n})
                case(f"the exit signal + the target ({at - 410:+.2f} s){w}", jumps=[(at, 0.25)], tp=20, st=st, calm=440, secs=700, expect={"flat": True, "most": n})
                case(f"the exit signal + the trailing stop ({at - 410:+.2f} s){w}", jumps=[(300, 0.2), (at, -0.08)], trail={"x": 5, "y": 3}, st=st, calm=440, secs=700,
                     expect={"flat": True, "most": n})
        for w, st in (("", {}), (", Lens watches", {"sl_at_broker": False})):
            case(f"target, then stop loss within 0.3 s, and the exit signal{w}", jumps=[(409.8, 0.25), (410.1, -0.35)], tp=20, st=st, calm=440, secs=700, expect={"flat": True, "most": 4})
            case(f"the exit signal + Square off{w}", [SQ], st=st, calm=440, secs=700, expect={"flat": True, "most": 4})
            case(f"the exit signal + Stop{w}", [ST], st=st, calm=440, secs=700, expect={"flat": True, "most": 4})
            case(f"the stop loss + Square off{w}", [A("square", 265.1, tno=1, k=0)], jumps=[(265, -0.13)], st=st, expect={"flat": True, "most": 4})
            case(f"the stop loss + Stop{w}", [A("stop", 265.1)], jumps=[(265, -0.13)], st=st, expect={"flat": True, "most": 4})
            case(f"everything at once: stop loss, exit signal, Square off, Stop{w}", [SQ, ST], jumps=[(409.9, -0.13)], st=st, calm=440, secs=700, expect={"flat": True, "most": 4})
            case(f"everything at once, and closed by hand{w}", [SQ, ST, A("hand", 410.2)], jumps=[(409.9, -0.13)], st=st, calm=440, secs=700, expect={"flat": True, "most": 6})
            case(f"everything at once, few buyers{w}", [SQ, F("thin", 405, 20)], jumps=[(409.9, -0.13)], lots=6, st=st, calm=440, secs=700)
            case(f"everything at once, a restart in it{w}", [SQ, A("restart", 410.3, secs=5)], jumps=[(409.9, -0.13)], st=st, calm=450, secs=700)
            case(f"everything at once, no answer from the broker{w}", [SQ, F("lost", 409.5, 6)], jumps=[(409.9, -0.13)], st=st, calm=440, secs=700)
            case(f"everything at once, Stop all orders, then Resume{w}", [SQ, A("halt", 410.0), A("unhalt", 450)], jumps=[(409.9, -0.13)], st=st, calm=470, secs=800)
            case(f"everything at once, 200 lots{w}", [SQ], jumps=[(409.9, -0.13)], lots=200, st=st, calm=440, secs=700)
            case(f"the day's max loss + the stop loss + the exit signal{w}", jumps=[(409.7, -0.13)], st={**st, "day_max_loss": 50.0}, calm=440, secs=700, expect={"flat": True, "most": 4})
            case(f"two legs, one bought and one sold: everything at once{w}", [SQ], jumps=[(409.9, -0.13)], deps=[both], st=st, calm=440, secs=700, expect={"flat": True, "most": 8})
            case(f"an adjustment closes the leg + its stop loss{w}", jumps=[(409.95, -0.13)], outs=(9,), deps=[{"adj": [(6, 0, None)]}], st=st, calm=500, secs=760, expect={"flat": True, "most": 4})
            case(f"an adjustment closes one leg and opens another + the stop loss{w}", jumps=[(409.95, -0.13)], outs=(9,), st=st, calm=620, secs=860,
                 deps=[{"adj": [(6, 0, 1)], "legs": [{"i": J2, "side": SD, "sl": 12, "tp": None, "adj": True}]}], expect={"flat": True, "most": 7})
            case(f"stopped out, entered again, then the exit{w}", jumps=[(265, -0.13)], outs=(9,), deps=[{"re": 2}], st=st, calm=620, secs=860, expect={"flat": True, "most": 6, "least": 4})
            case(f"stopped out in the second of the re-entry minute's close{w}", jumps=[(289.9, -0.13), (290.2, -0.13)], outs=(9,), deps=[{"re": 2}], st=st, calm=620, secs=860)
            case(f"stopped out, a restart, entered again{w}", [A("restart", 270, secs=6)], jumps=[(265, -0.13)], outs=(9,), deps=[{"re": 2}], st=st, calm=620, secs=860,
                 expect={"flat": True, "least": 4})
            # (stopped out just before the close: nothing is open when the exit signal is read, so the leg enters again, as in the backtest; out at minute 9;
            # a jump well past the 12 % stop: at 13 % one made-up day touched it only at :00, together with the signal — rightly no re-entry)
            case(f"stopped out just before the exit signal, entered again{w}", jumps=[(409.9, -0.16)], outs=(6, 9), deps=[{"re": 1}], st=st, calm=620, secs=860,
                 expect={"flat": True, "least": 4})
        # (2026-12-30, found by the random cases)
        for g in (409.2, 409.6, 409.9, 410.05, 410.2, 410.5):       # some slices of the target fill while the exit cancels the others: counted once
            case(f"200 lots, the target's slices fill as the exit cancels them ({g - 410:+.2f} s)", [A("square", 409, tno=1, k=0)] if g < 410 else [], jumps=[(g, 0.6)], tp=40,
                 sl=None, lots=200, calm=440, secs=700)
            case(f"200 lots, the stop's slices fill as the exit cancels them ({g - 410:+.2f} s)", [A("square", 409, tno=1, k=0)] if g < 410 else [], jumps=[(g, -0.13)],
                 lots=200, calm=440, secs=700)
        case("200 lots, one slice of the stop cancelled at the broker, then the stop's price", [A("nostop", 215, n=1)], jumps=[(300, -0.13)], outs=(9,), lots=200, calm=620, secs=860)
        for f in ("empty", "refuse", "thin"):                       # the old leg cannot go out when the re-entry is due: never both held
            case(f"stopped out but still held when it enters again ({f})", [F(f, 264, 45)], jumps=[(265, -0.3)], st={"sll_buffer_pct": 0.0}, outs=(9,), lots=6, deps=[{"re": 2}],
                 calm=620, secs=900)
        t0, e1 = ("15:19:20", "15:25") if M == "NSE" else ("23:43:20", "23:50")
        z = 340 if M == "NSE" else 400                               # the end time's second
        case("the end time + the stop loss + Square off", [A("square", z + .1, tno=1, k=0)], jumps=[(z - .1, -0.13)], start=t0, outs=(), end=e1, calm=460,
             secs=640 if M == "NSE" else 700, expect={"flat": True, "most": 4})
        night("held overnight: the exit, the stop loss and Square off in one second", M, SD, [{"day": 1, **A("square", 400.1, tno=0, k=0)}], jumps=[(1, 399.9, -0.13)], outs=(5,),
              expect={"flat": True, "most": 6})
        case("a holiday: no prices, no order", closed=(M,), expect={"flat": True, "most": 0})
    if M == "MCX":                                                   # in US summer the commodity market shuts at 23:30, whatever the quant's end time says
        for SD in ("buy", "sell"):
            make("US summer: out before 23:30", M, SD, start="23:21:20", date="2026-07-06", outs=(), end="23:45", secs=640, calm=300, mcx_close=30)


def shapes():
    """owner 2026-12-31 ("CE, PE, bidirectional, legs, re-entry, buy before selling for less margin, several legs together, BTST, overnight — it must survive everything"):
    every option shape × every situation, on an account with just enough money for the legs WITH their covers (a wrong order of the legs is refused)"""
    from .world import SHAPES, STRIKES, cash_of
    for mkt in ("NSE", "MCX"):
        op = OPT[mkt][3]

        def build(name, what, legs, days, secs, calm, plan, acts=(), jumps=(), st=None, pos=False, lots=2, expect=None, **more):
            d = {"name": "Q1", "acc": 0, "mkt": mkt, "legs": legs, "lots": lots, "pos": pos, "plan": plan, "free": [n for n, g in enumerate(legs) if not g["cover"]], "shape": name,
                 "settings": {"entry_at": "00", "sl_at_broker": True, "squareoff_on_fail": True, **({"product": "NRML"} if pos else {}), **(st or {})}}
            s = {"name": f"{name}: {what} · {mkt}", "seed": len(CASES) + 1, "days": days, "secs": secs, "calm": calm, "vol": 0.0003, "accounts": [{"broker": "shoonya", "id": "N0"}],
                 "deps": [d], "acts": list(acts), "jumps": list(jumps), "expect": expect or {"flat": True}, **more}
            cash, naked = cash_of(s)
            s["margin"] = {"cash": cash, "naked": naked, "clean": True, "strict": False, "late": bool(len(CASES) % 2)}
            CASES.append(s)

        for name, shape in SHAPES.items():
            both = {k[0] for k, d in shape if d < 0} & {k[0] for k, d in shape if d > 0}

            def legs(**k):
                out = []
                for key, d in shape:                                 # (written down as a person does: the sold ones first)
                    cover = d > 0 and key[0] in both
                    out.append({"i": STRIKES[mkt][key], "side": "buy" if d > 0 else "sell", "sl": None if cover else 20, "tp": None, "cover": cover, **({} if cover else k)})
                return out
            n = len(shape)
            first = next(x for x in legs() if not x["cover"])
            i, w = first["i"], 1 if first["side"] == "buy" else -1    # the leg whose stop is hit, and which way
            hit = lambda at: [[0, i, at, 1 - w * 0.25]]      # noqa: E731
            kn = next(x for x, g in enumerate(legs()) if not g["cover"])
            day = {"2026-12-28": {"in": [op_m + 2 for op_m in (minutes("11:02") - op,)], "out": [minutes("11:02") - op + 6]}}
            late = {"2026-12-28": {"in": day["2026-12-28"]["in"], "out": [minutes("11:02") - op + 9]}}
            one = lambda what, acts=(), jumps=(), plan=day, L=None, secs=700, calm=440, **k: build(      # noqa: E731
                name, what, L or legs(), ["2026-12-28T11:02:10"], [secs], [calm], plan, [{"day": 0, **a} for a in acts], jumps, **k)
            stops = sum(not g["cover"] for g in legs())
            one("all legs in, all legs out", expect={"flat": True, "most": 2 * n + stops, "least": 2 * n + stops})
            one("a stop loss is hit", jumps=hit(265))
            one("the stop loss and the exit in one second", jumps=hit(409.9))
            one("stopped out, entered again", jumps=hit(265), L=legs(re=2), plan=late, calm=620, secs=860, expect={"flat": True, "least": 2 * n + 2})
            one("Stop pressed", [{"at": 300, "do": "stop", "dep": 0}])
            one("one leg squared off, the rest go on", [{"at": 300, "do": "square", "dep": 0, "tno": 1, "k": kn}])
            one("a restart while it is held", [{"at": 300, "do": "restart", "secs": 6}])
            one("a restart in the second of the exit", [{"at": 410.2, "do": "restart", "secs": 6}], calm=480, secs=760)
            one("a restart between the legs of the entry", [{"at": 170.6, "do": "restart", "secs": 6}])
            one("few buyers while it enters", [{"at": 169, "do": "fault", "kind": "thin", "secs": 8, "v": 2, "who": legs()[-1]["i"]}], lots=6)
            one("few buyers while it goes out", [{"at": 409, "do": "fault", "kind": "thin", "secs": 20, "v": 2, "who": i}], lots=6, calm=480, secs=760)
            one("the last leg is refused", [{"at": 170.3, "do": "fault", "kind": "refuse", "secs": 2, "who": 0}])
            one("no answer from the broker while it enters", [{"at": 170.0, "do": "fault", "kind": "lost", "secs": 3, "who": 0}])
            one("no answer from the broker while it goes out", [{"at": 409.8, "do": "fault", "kind": "lost", "secs": 4, "who": 0}], calm=480, secs=760)
            one("the day's max loss", jumps=[[0, i, 265, 1 - w * 0.12]], st={"day_max_loss": 60.0})
            one("Stop all orders, then Resume", [{"at": 300, "do": "halt", "acc": 0}, {"at": 440, "do": "unhalt", "acc": 0}], calm=480, secs=800)
            one("large size, sent in slices", lots=60)
            a, b, sec = ("15:19:20", "09:14:20", 760) if mkt == "NSE" else ("23:42:20", "08:59:20", 860)
            over = {"2026-12-28": {"in": [minutes(a) - op + 2], "out": []}, "2026-12-29": {"in": [], "out": [5]}}
            nt = lambda what, acts=(), jumps=(), **k: build(name, what, legs(), [f"2026-12-28T{a}", f"2026-12-29T{b}"], [sec, 720], [420, 420], over, acts, jumps, pos=True, **k)      # noqa: E731
            nt("held over the night")
            nt("held over the night, the price opens far beyond the stop", jumps=[[1, i, 30, 1 - w * 0.4]])
            nt("held over the night, a restart at the open", [{"day": 1, "at": 45, "do": "restart", "secs": 8}])
            nt("held over the night, Stop the next morning", [{"day": 1, "at": 200, "do": "stop", "dep": 0}])


shapes()


def linked():
    """owner 2027-01-01 ("if leg 1 closes, close the next leg on the next second; if I give minutes to wait, wait those minutes"): two legs, leg 2 follows leg 1 —
    the stop or the target of leg 1 is hit in the middle of a minute and leg 2 must be out within two seconds (or after exactly the minutes given)"""
    for mkt in ("NSE", "MCX"):
        op, (a, b) = OPT[mkt][3], ((2, 3) if mkt == "NSE" else (6, 7))
        m0 = minutes("11:02") - op
        for side in ("buy", "sell"):
            dn = 1 if side == "buy" else -1

            def one(what, acts=(), at=265, x=-0.2, wait=0, lots=1, secs=900, calm=620, hi=2.5, lo=0.0, expect=None, out=9, st=None, tp=None, free=()):
                CASES.append({"name": f"linked legs: {what} · {mkt} {side}", "seed": len(CASES) + 1, "days": ["2026-12-28T11:02:10"], "secs": [secs], "calm": [calm], "vol": 0.0003,
                              "accounts": [{"broker": "shoonya", "id": "N0"}], "acts": [{"day": 0, **k} for k in acts], "jumps": [[0, a, at, 1 + dn * x]],
                              "deps": [{"name": "Q1", "acc": 0, "mkt": mkt, "lots": lots, "pos": False, "links": [[0, wait, 1]],
                                        "legs": [{"i": a, "side": side, "sl": 12, "tp": tp}, {"i": b, "side": side, "sl": 60, "tp": None}],
                                        "plan": {"2026-12-28": {"in": [m0 + 2], "out": [m0 + out]}},
                                        "settings": {"entry_at": "00", "sl_at_broker": True, "squareoff_on_fail": True, **(st or {})}}],
                              "expect": expect or {"flat": True, "linked": [[0, 1, lo, hi]]}})
            F = lambda kind, at, secs, **k: {"at": at, "do": "fault", "kind": kind, "secs": secs, "who": b if kind == "thin" else 0, **k}      # noqa: E731
            one("the stop loss of leg 1 in the middle of a minute")
            one("the target of leg 1 in the middle of a minute", x=0.3, tp=20)
            one("the stop is watched by Lens", st={"sl_at_broker": False})
            one("just before the minute's close", at=289.3)
            one("large size", lots=40)
            one("leg 1 squared off by hand in Lens", [{"at": 265, "do": "square", "dep": 0, "tno": 1, "k": 0}], x=0.0)
            one("wait 2 minutes", wait=2, lo=119.0, hi=122.5)
            one("wait 2 minutes, a restart in between", [{"at": 300, "do": "restart", "secs": 20}], wait=2, lo=119.0, hi=124.0)
            one("wait 2 minutes, the exit for all comes first", wait=2, out=5, expect={"flat": True})
            one("a restart in that second", [{"at": 265.3, "do": "restart", "secs": 6}], expect={"flat": True, "linked": [[0, 1, 0.0, 75.0]]})
            one("leg 2's exit is refused at first", [F("refuse", 265, 4)], expect={"flat": True})
            one("leg 2's exit gets no answer", [F("lost", 265, 4)], expect={"flat": True})
            one("few buyers for leg 2", [F("thin", 264, 20, v=2)], lots=4, expect={"flat": True})
            one("Stop pressed in the same second", [{"at": 265.2, "do": "stop", "dep": 0}], expect={"flat": True})
            one("leg 2 closed outside Lens in the same second", [{"at": 265.2, "do": "hand", "acc": 0, "i": b}], expect={"flat": True})


linked()
