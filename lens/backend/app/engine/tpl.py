"""Quant templates (owner 2026-12-10: "I was too concentrated on building the app, not on the strategy … I need the template for CE, PE and
the bi-directions … 6 to 10 indicators for entry and 3 to 4 for the exit with the OR condition, to book the loss quickly or sometimes bigger
exits … high frequency, normal intraday, swing … the different timeframes and the correlation … a very intelligent template, not random").

This file is the block LIBRARY (the reference, Python): every condition idea a template can use, mirrored for a CE buy (the index rising),
a PE buy (falling) and Range selling (a short straddle / strangle: the index staying in a range), at each style's timeframes. A block =
indicator items + one or two terms (read together, AND). The template maker (tplmake.py → core/src/tpl.rs) measures every block on the
instrument's own minutes and composes the template from blocks that each add something new; the knowledge base (kb.py) learns from every
result which blocks work.

Owner's rules kept: entries compare above / below only ("crosses mostly don't work"); exits may be any; round levels; never change strike /
premium / expiry / lots once a quant exists (the template only proposes them); a realistic trail (Y ≤ 0.75 X).
"""
import copy
import json

KINDS = {"ce_buy": "CE buy", "pe_buy": "PE buy", "range_sell": "Range selling"}
KIND_ABOUT = {"ce_buy": "buys a call when the index is rising — gains on the move up",
              "pe_buy": "buys a put when the index is falling — gains on the move down",
              "range_sell": "sells a straddle / strangle when the index is quiet — gains while it stays in a range"}

# per style: the candle intervals of each role, how far ahead an entry is judged (minutes), how long a trade may run for the exits' check,
# how many entries a day are wanted, the period measured, the legs' risk and the trading hours (offsets from the session's open / close)
STYLES = {
    "hf": {"label": "High frequency", "about": "1-minute signals, quick trades, tight stops",
           "tf": {"trigger": [1], "trend": [3, 5], "regime": [15]}, "horizon": 10, "hold": 30, "cross": False,
           "eps_day": (0.6, 6.0), "months": 18, "unseen": 3, "max_day": 10, "sl": 10, "trail": (15, 8), "range_sl": 20,
           "open_after": 5, "cut_before": 30, "positional": None, "expiry": ["current_week", "current_month"]},
    "intraday": {"label": "Intraday", "about": "3 – 15 minute signals, one or two trades a day, closed by the day's end",
                 "tf": {"trigger": [3], "trend": [5, 15], "regime": [60]}, "horizon": 45, "hold": 150, "cross": False,
                 "eps_day": (0.12, 1.5), "months": 36, "unseen": 6, "max_day": 3, "sl": 18, "trail": (40, 24), "range_sl": 30,
                 "open_after": 5, "cut_before": 45, "positional": None, "expiry": ["current_week", "current_month"]},
    "swing": {"label": "Swing", "about": "15 – 60 minute signals with daily / weekly levels, held for days (closed a day before expiry)",
              "tf": {"trigger": [15], "trend": [60], "regime": []}, "horizon": 750, "hold": 1875, "cross": True,
              "eps_day": (0.02, 0.4), "months": 48, "unseen": 6, "max_day": 1, "sl": 30, "trail": (50, 30), "range_sl": 35,
              "open_after": 15, "cut_before": 30, "positional": 1, "expiry": ["current_month", "current_week"]},
}
SOURCES = {"default": "Default template", "agent": "Trained agent template"}
FAMILIES = ("momentum", "trend", "strength", "breakout", "level", "band", "volume")
ROLES = ("trigger", "trend", "regime", "level")                 # level = day-based (CPR, yesterday, the opening range)
EXIT_ROLES = ("quick", "fade", "trend")

# the owner's own favourites (memory "owner-quant-style": RSI 70 / CCI ±130 momentum, SuperTrend / ADX ±DI / VWAP agreement, Bollinger /
# Keltner / Donchian breakouts, CPR R1 / S1 levels; exits RSI back below 57 / 47, close against SuperTrend, MACD histogram) — the Default
# template's prior (0 … 1), and the start the knowledge base learns from
OWNER = {"rsi": 1.0, "cci": 0.8, "st": 1.0, "adx": 0.9, "vwap": 0.8, "bb_break": 0.9, "kelt_break": 0.7, "don_break": 0.7, "cpr_side": 0.8,
         "cpr_r1": 0.7, "cpr_notwide": 0.6, "ema_cross": 0.5, "macd": 0.5, "ichi": 0.5, "chand": 0.5, "mrc": 0.6,
         "x_rsi": 1.0, "x_st": 0.9, "x_macd": 0.8, "x_cci": 0.7, "x_ema": 0.5, "x_vwap": 0.5,
         "r_adx": 1.0, "r_rsi": 0.9, "r_bb": 0.9, "r_yday": 0.7, "r_cprwide": 0.8, "rx_adx": 1.0, "rx_rsi": 0.9, "rx_bb": 0.9, "rx_yday": 0.7}


def _osc_mirror(lv, lo, hi):
    return lo + hi - lv


class Lib:
    """the blocks of one kind × style on one instrument (src = where its prices come from: spot, or futures for volume on an index)"""

    def __init__(self, kind, style, ses, vol_src="spot", lines=("spot",)):
        self.kind, self.style, self.ses, self.vol_src = kind, STYLES[style], ses, vol_src
        self.lines, self.src = tuple(lines), lines[0]              # every check on each price line: the index, its future (engine/lines.py, 2026-12-31)
        self.sname = style
        self.d = 1 if kind == "ce_buy" else -1 if kind == "pe_buy" else 0
        self.items = {}                                          # canonical item → item (one id per distinct indicator)
        self.blocks = []

    # ── items ──
    def item(self, typ, tf, params, name, src=None):
        src = src or self.src
        key = json.dumps([typ, src, tf, params], sort_keys=True)
        if key not in self.items:
            i = len(self.items)
            self.items[key] = {"id": f"t{i}_{typ}", "name": name, "type": typ, "source": src, "tf": tf, "chart": "candle", "params": params}
        return self.items[key]

    def px(self, tf):
        return self.item("candle", tf, {"shift": 0}, f"Price ({tf} min)")

    def pv(self):
        """the price beside the VWAP: both on the line that has the volume (the future on an index, 2026-12-31)"""
        return self.px(1) if self.vol_src == self.src else self.item("candle", 1, {"shift": 0}, "Future price (1 min)", src=self.vol_src)

    @staticmethod
    def o(it, out):
        return {"ind": it["id"], "out": out}

    @staticmethod
    def T(left, op, right=None):
        t = {"left": left, "op": op}
        if right is not None:
            t["right"] = right
        return t

    # ── blocks ──
    def add(self, idea, family, role, tf, name, why, items, terms, side="entry", xrole=None, level=None):
        grp = f"{idea}|{tf}"
        self.blocks.append({"idea": idea, "group": grp, "family": family, "role": role, "tf": tf, "side": side, "xrole": xrole,
                            "name": name, "why": why, "items": items, "terms": terms, "level": level,
                            "prior": OWNER.get(idea, 0.3)})

    def build(self):
        S, d = self.style, self.d
        tfs = S["tf"]
        trig, trend, regime = tfs["trigger"], tfs["trend"], tfs["regime"]
        for self.src in self.lines:
            n0 = len(self.blocks)
            if self.kind == "range_sell":
                self._range(trig, trend, regime)
            else:
                self._dir(d, trig, trend, regime)
                self._exits(d, trig, trend)
            if self.src == "fut" and len(self.lines) > 1:          # (the same idea × interval group: a template takes the better line, never both)
                for b in self.blocks[n0:]:
                    b["name"] += " — on the future"
        for x in self.items.values():
            if x["source"] == "fut" and not x["name"].startswith("Future"):
                x["name"] = f"Future {x['name']}"
        ids, seen, out = self.items_by_id(), set(), []
        for b in self.blocks:
            b["key"] = " & ".join(canon_term(t, ids) for t in b["terms"])
            if (b["key"], b["side"]) in seen:                      # (the VWAP reads the future on both passes: once)
                continue
            seen.add((b["key"], b["side"]))
            b["i"] = len(out)
            out.append(b)
        self.blocks = out
        return self

    def items_by_id(self):
        return {x["id"]: x for x in self.items.values()}

    def _dir(self, d, trig, trend, regime):
        up = "above" if d > 0 else "below"
        w = "above" if d > 0 else "below"
        hl = "high" if d > 0 else "low"
        word = "rising" if d > 0 else "falling"
        o, T, num = self.o, self.T, (lambda v: {"num": v})
        rsi_l = (55, 60, 65, 70)
        # momentum
        for tf in trig + trend:
            R = self.item("rsi", tf, {"period": 14}, f"RSI 14 ({tf} min)")
            for lv in rsi_l:
                lv2 = lv if d > 0 else _osc_mirror(lv, 0, 100)
                self.add("rsi", "momentum", "trigger" if tf in trig else "trend", tf, f"RSI 14 ({tf} min) {up} {lv2}",
                         f"momentum is strong in the {word} direction", [R], [T(o(R, "value"), up, num(lv2))], level=lv2)
            C = self.item("cci", tf, {"period": 20}, f"CCI 20 ({tf} min)")
            for lv in (100, 130):
                lv2 = lv if d > 0 else -lv
                self.add("cci", "momentum", "trigger" if tf in trig else "trend", tf, f"CCI 20 ({tf} min) {up} {lv2}",
                         "price is stretched in the trade's direction — a momentum burst", [C], [T(o(C, "value"), up, num(lv2))], level=lv2)
        for tf in trig:
            K = self.item("stochastic", tf, {"k_period": 14, "k_smooth": 3, "d_period": 3}, f"Stochastic 14 3 3 ({tf} min)")   # (%K over 3: as Quantman's)
            for lv in (70, 80):
                lv2 = lv if d > 0 else _osc_mirror(lv, 0, 100)
                self.add("stoch", "momentum", "trigger", tf, f"Stochastic %K ({tf} min) {up} {lv2}", "the close sits near the top of the recent range"
                         if d > 0 else "the close sits near the bottom of the recent range", [K], [T(o(K, "k"), up, num(lv2))], level=lv2)
            W = self.item("williams_r", tf, {"period": 14}, f"Williams %R 14 ({tf} min)")
            for lv in (-30, -20):
                lv2 = lv if d > 0 else _osc_mirror(lv, -100, 0)
                self.add("willr", "momentum", "trigger", tf, f"Williams %R 14 ({tf} min) {up} {lv2}", "buyers are in control of the recent range"
                         if d > 0 else "sellers are in control of the recent range", [W], [T(o(W, "value"), up, num(lv2))], level=lv2)
            F = self.item("fisher", tf, {"period": 9}, f"Fisher 9 ({tf} min)")
            self.add("fisher", "momentum", "trigger", tf, f"Fisher 9 ({tf} min) {up} its trigger", "a fresh turn in the trade's direction",
                     [F], [T(o(F, "fisher"), up, o(F, "trigger"))])
        for tf in trend:
            TI = self.item("tii", tf, {"major": 60, "minor": 30}, f"TII 60 30 ({tf} min)")
            for lv in (60, 80):
                lv2 = lv if d > 0 else _osc_mirror(lv, 0, 100)
                self.add("tii", "momentum", "trend", tf, f"Trend intensity ({tf} min) {up} {lv2}", f"most recent closes are on the {word} side",
                         [TI], [T(o(TI, "value"), up, num(lv2))], level=lv2)
            RC = self.item("roc", tf, {"period": 9}, f"ROC 9 ({tf} min)")
            self.add("roc", "momentum", "trend", tf, f"ROC 9 ({tf} min) {up} 0", f"the price is {word} over the last 9 candles",
                     [RC], [T(o(RC, "value"), up, num(0))], level=0)
        # trend
        for tf in trig + trend + regime:
            role = "trigger" if tf in trig else "trend" if tf in trend else "regime"
            P, ST = self.px(tf), self.item("supertrend", tf, {"period": 10, "multiplier": 3}, f"Super Trend 10 3 ({tf} min)")
            self.add("st", "trend", role, tf, f"Price {w} the Super Trend 10 3 ({tf} min)", f"the {tf}-minute trend is {word}",
                     [P, ST], [T(o(P, "close"), up, o(ST, "value"))])
            E50 = self.item("ema", tf, {"period": 50}, f"EMA 50 ({tf} min)")
            if role != "trigger":
                self.add("ema50", "trend", role, tf, f"Price {w} EMA 50 ({tf} min)", "the bigger trend agrees", [P, E50], [T(o(P, "close"), up, o(E50, "value"))])
        for tf in trig + trend:
            role = "trigger" if tf in trig else "trend"
            P = self.px(tf)
            E9, E21 = self.item("ema", tf, {"period": 9}, f"EMA 9 ({tf} min)"), self.item("ema", tf, {"period": 21}, f"EMA 21 ({tf} min)")
            self.add("ema_cross", "trend", role, tf, f"EMA 9 {w} EMA 21 ({tf} min)", "the short trend agrees", [E9, E21], [T(o(E9, "value"), up, o(E21, "value"))])
            M = self.item("macd", tf, {"fast": 12, "slow": 26, "signal": 9}, f"MACD 12 26 9 ({tf} min)")
            self.add("macd", "trend", role, tf, f"MACD {w} its signal line ({tf} min)", "momentum is turning the trade's way", [M], [T(o(M, "macd"), up, o(M, "signal"))])
            PS = self.item("psar", tf, {"start": 0.02, "increment": 0.02, "maximum": 0.2}, f"Parabolic SAR ({tf} min)")
            self.add("psar", "trend", role, tf, f"Price {w} the Parabolic SAR ({tf} min)", "the trailing trend line is on the trade's side",
                     [P, PS], [T(o(P, "close"), up, o(PS, "value"))])
        for tf in trend:
            P = self.px(tf)
            A = self.item("adx", tf, {"di_length": 14, "adx_smoothing": 14}, f"ADX 14 ({tf} min)")
            di, dj = ("plus_di", "minus_di") if d > 0 else ("minus_di", "plus_di")
            for lv in (20, 25):
                self.add("adx", "strength", "trend", tf, f"ADX 14 ({tf} min) above {lv} and {'+DI above −DI' if d > 0 else '−DI above +DI'}",
                         "a real trend, in the trade's direction", [A], [T(o(A, "adx"), "above", num(lv)), T(o(A, di), "above", o(A, dj))], level=lv)
            AR = self.item("aroon", tf, {"period": 14}, f"Aroon 14 ({tf} min)")
            for lv in (0, 50):
                lv2 = lv if d > 0 else -lv
                self.add("aroon", "strength", "trend", tf, f"Aroon oscillator ({tf} min) {up} {lv2}", "recent highs are newer than recent lows"
                         if d > 0 else "recent lows are newer than recent highs", [AR], [T(o(AR, "oscillator"), up, num(lv2))], level=lv2)
            CH = self.item("chandelier", tf, {"period": 22, "multiplier": 3, "use_close": "yes"}, f"Chandelier exit ({tf} min)")
            self.add("chand", "trend", "trend", tf, f"Price {w} the Chandelier {'long' if d > 0 else 'short'} stop ({tf} min)",
                     "the trend's own stop is not hit", [P, CH], [T(o(P, "close"), up, o(CH, "long_stop" if d > 0 else "short_stop"))])
            HT = self.item("halftrend", tf, {"amplitude": 2, "deviation": 2}, f"Half Trend 2 2 ({tf} min)")
            self.add("half", "trend", "trend", tf, f"Price {w} the Half Trend ({tf} min)", f"the {tf}-minute swing is {word}",
                     [P, HT], [T(o(P, "close"), up, o(HT, "value"))])
            I = self.item("ichimoku", tf, {"conversion": 9, "base": 26, "span": 52, "displacement": 26}, f"Ichimoku ({tf} min)")
            self.add("ichi", "trend", "trend", tf, f"Price {w} the Ichimoku cloud's span B ({tf} min)", "price is on the trade's side of the cloud",
                     [P, I], [T(o(P, "close"), up, o(I, "span_b"))])
            MR = self.item("mrc", tf, {"period": 200, "filter": "rma", "inner": 1, "outer": 2.415}, f"Mean reversion channel ({tf} min)")
            self.add("mrc", "breakout", "trend", tf, f"Price {w} the MRC {'R1' if d > 0 else 'S1'} ({tf} min)", "price has left its usual channel",
                     [P, MR], [T(o(P, "close"), up, o(MR, "r1" if d > 0 else "s1"))])
        # breakouts / bands
        for tf in trig + trend:
            role = "trigger" if tf in trig else "trend"
            P = self.px(tf)
            BB = self.item("bollinger", tf, {"period": 20, "deviation": 2}, f"Bollinger 20 2 ({tf} min)")
            self.add("bb_break", "breakout", role, tf, f"Price {w} the {'upper' if d > 0 else 'lower'} Bollinger band ({tf} min)",
                     "a volatility breakout", [P, BB], [T(o(P, "close"), up, o(BB, "upper" if d > 0 else "lower"))])
            self.add("bb_mid", "band", role, tf, f"Price {w} the middle Bollinger band ({tf} min)", "price is on the trade's half of its range",
                     [P, BB], [T(o(P, "close"), up, o(BB, "middle"))])
            KC = self.item("keltner", tf, {"length": 20, "multiplier": 2, "atr_length": 10}, f"Keltner 20 2 ({tf} min)")
            self.add("kelt_break", "breakout", role, tf, f"Price {w} the {'upper' if d > 0 else 'lower'} Keltner band ({tf} min)",
                     "a breakout beyond the average range", [P, KC], [T(o(P, "close"), up, o(KC, "upper" if d > 0 else "lower"))])
            DC = self.item("donchian", tf, {"period": 20, "lag": "yes"}, f"Donchian 20 ({tf} min)")
            self.add("don_break", "breakout", role, tf, f"Price {w} the last 20 candles' {hl} ({tf} min)", f"a new {tf}-minute {hl}",
                     [P, DC], [T(o(P, "close"), up, o(DC, "upper" if d > 0 else "lower"))])
        # levels (day-based: read on the 1-minute price)
        P1 = self.px(1)
        CPR = self.item("cpr", 1, {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5}, "CPR (day)")
        self.add("cpr_side", "level", "level", 1, f"Price {w} today's CPR", "the day's pivot zone is behind the price",
                 [P1, CPR], [T(o(P1, "close"), up, o(CPR, "tc" if d > 0 else "bc"))])
        self.add("cpr_r1", "level", "level", 1, f"Price {w} today's CPR {'R1' if d > 0 else 'S1'}", "price has cleared the first daily level",
                 [P1, CPR], [T(o(P1, "close"), up, o(CPR, "r1" if d > 0 else "s1"))])
        self.add("cpr_notwide", "level", "level", 1, "Today's CPR is not wide", "a narrow / normal pivot zone — trend days come from these",
                 [CPR], [T(o(CPR, "wide"), "is_false")])
        CW = self.item("cpr", 1, {"basis": "week", "category": "classic", "narrow": 0.2, "wide": 0.5}, "CPR (week)")
        self.add("cpr_week", "level", "regime", 1, f"Price {w} this week's pivot", "the week's bias agrees", [P1, CW], [T(o(P1, "close"), up, o(CW, "pivot"))])
        Y = self.item("yesterday", 1, {"days": 1}, "Yesterday's candle")
        self.add("yday_hl", "level", "level", 1, f"Price {w} yesterday's {hl}", f"price has broken yesterday's {hl}", [P1, Y], [T(o(P1, "close"), up, o(Y, hl))])
        self.add("yday_close", "level", "level", 1, f"Price {w} yesterday's close", "the day is green so far" if d > 0 else "the day is red so far",
                 [P1, Y], [T(o(P1, "close"), up, o(Y, "close"))])
        if not self.style["cross"]:
            op_, op2 = self.ses["open"], _hhmm_add(self.ses["open"], 15)
            OR = self.item("candle_at", 1, {"start": op_, "end": op2}, f"Opening range ({op_} – {op2})")
            self.add("orb", "level", "level", 1, f"Price {w} the first 15 minutes' {hl}", "an opening-range breakout",
                     [P1, OR], [T(o(P1, "close"), up, o(OR, hl))])
            VW = self.item("vwap", 1, {"price": "typical"}, "VWAP", src=self.vol_src)
            self.add("vwap", "trend", "level", 1, f"Price {w} the VWAP", "the day's average price is behind the price",
                     [self.pv(), VW], [T(o(self.pv(), "close"), up, o(VW, "value"))])

    def _exits(self, d, trig, trend):
        dn = "below" if d > 0 else "above"
        word = "falls" if d > 0 else "rises"
        o, T, num = self.o, self.T, (lambda v: {"num": v})
        for tf in trig + trend[:1]:
            P = self.px(tf)
            R = self.item("rsi", tf, {"period": 14}, f"RSI 14 ({tf} min)")
            for lv in (57, 50, 45):
                lv2 = lv if d > 0 else _osc_mirror(lv, 0, 100)
                self.add("x_rsi", "momentum", "trigger" if tf in trig else "trend", tf, f"Exit: RSI 14 ({tf} min) {dn} {lv2}",
                         "momentum has faded", [R], [T(o(R, "value"), dn, num(lv2))], side="exit", xrole="fade", level=lv2)
            R7 = self.item("rsi", tf, {"period": 7}, f"RSI 7 ({tf} min)")
            for lv in (50, 40):
                lv2 = lv if d > 0 else _osc_mirror(lv, 0, 100)
                self.add("x_rsi7", "momentum", "trigger" if tf in trig else "trend", tf, f"Exit: RSI 7 ({tf} min) {dn} {lv2}",
                         "a quick momentum flip — book the loss early", [R7], [T(o(R7, "value"), dn, num(lv2))], side="exit", xrole="quick", level=lv2)
            ST = self.item("supertrend", tf, {"period": 10, "multiplier": 2}, f"Super Trend 10 2 ({tf} min)")
            self.add("x_st", "trend", "trigger" if tf in trig else "trend", tf, f"Exit: price {dn} the Super Trend 10 2 ({tf} min)",
                     "the trend has turned", [P, ST], [T(o(P, "close"), dn, o(ST, "value"))], side="exit", xrole="trend")
            E9 = self.item("ema", tf, {"period": 9}, f"EMA 9 ({tf} min)")
            self.add("x_ema", "trend", "trigger" if tf in trig else "trend", tf, f"Exit: price {dn} EMA 9 ({tf} min)",
                     "price slipped under its short average", [P, E9], [T(o(P, "close"), dn, o(E9, "value"))], side="exit", xrole="quick")
            M = self.item("macd", tf, {"fast": 12, "slow": 26, "signal": 9}, f"MACD 12 26 9 ({tf} min)")
            self.add("x_macd", "momentum", "trigger" if tf in trig else "trend", tf, f"Exit: MACD histogram ({tf} min) {dn} 0",
                     "momentum has turned against the trade", [M], [T(o(M, "histogram"), dn, num(0))], side="exit", xrole="fade", level=0)
            C = self.item("cci", tf, {"period": 20}, f"CCI 20 ({tf} min)")
            for lv in (50, 0):
                lv2 = lv if d > 0 else -lv
                self.add("x_cci", "momentum", "trigger" if tf in trig else "trend", tf, f"Exit: CCI 20 ({tf} min) {dn} {lv2}",
                         "the momentum burst is over", [C], [T(o(C, "value"), dn, num(lv2))], side="exit", xrole="fade", level=lv2)
            PS = self.item("psar", tf, {"start": 0.02, "increment": 0.02, "maximum": 0.2}, f"Parabolic SAR ({tf} min)")
            self.add("x_psar", "trend", "trigger" if tf in trig else "trend", tf, f"Exit: price {dn} the Parabolic SAR ({tf} min)",
                     "the trailing trend line flipped", [P, PS], [T(o(P, "close"), dn, o(PS, "value"))], side="exit", xrole="quick")
            BB = self.item("bollinger", tf, {"period": 20, "deviation": 2}, f"Bollinger 20 2 ({tf} min)")
            self.add("x_bbmid", "band", "trigger" if tf in trig else "trend", tf, f"Exit: price {dn} the middle Bollinger band ({tf} min)",
                     "price fell back into the lower half of its range" if d > 0 else "price rose back into the upper half of its range",
                     [P, BB], [T(o(P, "close"), dn, o(BB, "middle"))], side="exit", xrole="fade")
        P1 = self.px(1)
        if not self.style["cross"]:
            VW = self.item("vwap", 1, {"price": "typical"}, "VWAP", src=self.vol_src)
            self.add("x_vwap", "trend", "level", 1, f"Exit: price {dn} the VWAP", f"the price {word} back through the day's average",
                     [self.pv(), VW], [T(o(self.pv(), "close"), dn, o(VW, "value"))], side="exit", xrole="trend")
        for tf in trend:
            CH = self.item("chandelier", tf, {"period": 22, "multiplier": 3, "use_close": "yes"}, f"Chandelier exit ({tf} min)")
            Pt = self.px(tf)
            self.add("x_chand", "trend", "trend", tf, f"Exit: price {dn} the Chandelier stop ({tf} min)", "the trend's own stop is hit",
                     [Pt, CH], [T(o(Pt, "close"), dn, o(CH, "long_stop" if d > 0 else "short_stop"))], side="exit", xrole="trend")

    def _range(self, trig, trend, regime):
        o, T, num = self.o, self.T, (lambda v: {"num": v})
        for tf in trend:
            A = self.item("adx", tf, {"di_length": 14, "adx_smoothing": 14}, f"ADX 14 ({tf} min)")
            for lv in (15, 20, 25):
                self.add("r_adx", "strength", "trend", tf, f"ADX 14 ({tf} min) below {lv}", "no trend — a quiet market",
                         [A], [T(o(A, "adx"), "below", num(lv))], level=lv)
            for lv in (25, 30):
                self.add("rx_adx", "strength", "trend", tf, f"Exit: ADX 14 ({tf} min) above {lv}", "a trend has started",
                         [A], [T(o(A, "adx"), "above", num(lv))], side="exit", xrole="trend", level=lv)
            AR = self.item("aroon", tf, {"period": 14}, f"Aroon 14 ({tf} min)")
            self.add("r_aroon", "strength", "trend", tf, f"Aroon oscillator ({tf} min) between −50 and 50", "neither side is making new extremes",
                     [AR], [T(o(AR, "oscillator"), "above", num(-50)), T(o(AR, "oscillator"), "below", num(50))])
            C = self.item("cci", tf, {"period": 20}, f"CCI 20 ({tf} min)")
            self.add("r_cci", "momentum", "trend", tf, f"CCI 20 ({tf} min) between −100 and 100", "no momentum burst either way",
                     [C], [T(o(C, "value"), "above", num(-100)), T(o(C, "value"), "below", num(100))])
            KC = self.item("keltner", tf, {"length": 20, "multiplier": 2, "atr_length": 10}, f"Keltner 20 2 ({tf} min)")
            P = self.px(tf)
            self.add("r_kelt", "band", "trend", tf, f"Price inside the Keltner bands ({tf} min)", "price within its average range",
                     [P, KC], [T(o(P, "close"), "below", o(KC, "upper")), T(o(P, "close"), "above", o(KC, "lower"))])
        for tf in trig + trend:
            role = "trigger" if tf in trig else "trend"
            R = self.item("rsi", tf, {"period": 14}, f"RSI 14 ({tf} min)")
            for a, b in ((40, 60), (45, 55)):
                self.add("r_rsi", "momentum", role, tf, f"RSI 14 ({tf} min) between {a} and {b}", "no strong side",
                         [R], [T(o(R, "value"), "above", num(a)), T(o(R, "value"), "below", num(b))], level=a)
            for hi, lo in ((65, 35), (70, 30)):
                self.add("rx_rsi", "momentum", role, tf, f"Exit: RSI 14 ({tf} min) above {hi}", "a move up has started",
                         [R], [T(o(R, "value"), "above", num(hi))], side="exit", xrole="quick", level=hi)
                self.add("rx_rsi_dn", "momentum", role, tf, f"Exit: RSI 14 ({tf} min) below {lo}", "a move down has started",
                         [R], [T(o(R, "value"), "below", num(lo))], side="exit", xrole="quick", level=lo)
            P = self.px(tf)
            BB = self.item("bollinger", tf, {"period": 20, "deviation": 2}, f"Bollinger 20 2 ({tf} min)")
            self.add("r_bb", "band", role, tf, f"Price inside the Bollinger bands ({tf} min)", "price within its usual range",
                     [P, BB], [T(o(P, "close"), "below", o(BB, "upper")), T(o(P, "close"), "above", o(BB, "lower"))])
            self.add("rx_bb", "band", role, tf, f"Exit: price above the upper Bollinger band ({tf} min)", "a breakout up",
                     [P, BB], [T(o(P, "close"), "above", o(BB, "upper"))], side="exit", xrole="quick")
            self.add("rx_bb_dn", "band", role, tf, f"Exit: price below the lower Bollinger band ({tf} min)", "a breakdown",
                     [P, BB], [T(o(P, "close"), "below", o(BB, "lower"))], side="exit", xrole="quick")
        P1 = self.px(1)
        Y = self.item("yesterday", 1, {"days": 1}, "Yesterday's candle")
        self.add("r_yday", "level", "level", 1, "Price inside yesterday's range", "today is trading within yesterday's high and low",
                 [P1, Y], [T(o(P1, "close"), "below", o(Y, "high")), T(o(P1, "close"), "above", o(Y, "low"))])
        self.add("rx_yday", "level", "level", 1, "Exit: price above yesterday's high", "the range broke up",
                 [P1, Y], [T(o(P1, "close"), "above", o(Y, "high"))], side="exit", xrole="trend")
        self.add("rx_yday_dn", "level", "level", 1, "Exit: price below yesterday's low", "the range broke down",
                 [P1, Y], [T(o(P1, "close"), "below", o(Y, "low"))], side="exit", xrole="trend")
        CPR = self.item("cpr", 1, {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5}, "CPR (day)")
        self.add("r_cprwide", "level", "level", 1, "Today's CPR is wide", "wide pivot zones come with range days", [CPR], [T(o(CPR, "wide"), "is_true")])
        self.add("r_cprin", "level", "level", 1, "Price inside today's CPR", "price is at the day's balance point",
                 [P1, CPR], [T(o(P1, "close"), "above", o(CPR, "bc")), T(o(P1, "close"), "below", o(CPR, "tc"))])
        CW = self.item("cpr", 1, {"basis": "week", "category": "classic", "narrow": 0.2, "wide": 0.5}, "CPR (week)")
        self.add("r_wk", "level", "regime", 1, "Price between this week's R1 and S1", "the week is balanced",
                 [P1, CW], [T(o(P1, "close"), "below", o(CW, "r1")), T(o(P1, "close"), "above", o(CW, "s1"))])


def _hhmm_add(t, m):
    h, mm = map(int, t.split(":"))
    x = (h * 60 + mm + m) % 1440                                  # (Delta's day runs over midnight)
    return f"{x // 60:02d}:{x % 60:02d}"


# ── canonical names: the same condition always has the same key (learning, suggestions, "already there") ──
def canon_item(it):
    p = it.get("params") or {}
    ps = ",".join(f"{k}={p[k]}" for k in sorted(p))
    return f"{it['type']}({ps})@{it.get('tf', 1)}{'' if it.get('source', 'spot') == 'spot' else ':' + it['source']}"


def canon_operand(o, items):
    if "num" in o:
        v = o["num"]
        return str(int(v)) if float(v).is_integer() else f"{v:g}"
    if "time" in o:
        return f"t{o['time']}"
    if "clock" in o:
        return "clock"
    if "ind" in o:
        it = items.get(o["ind"])
        if it is None:
            return f"?{o['ind']}"
        if it.get("type") in ("math", "prev", "signal"):
            return f"{it['type']}:{json.dumps({k: v for k, v in it.items() if k not in ('id', 'name')}, sort_keys=True)}"
        return f"{canon_item(it)}.{o.get('out', 'value')}" + (f"@{o['ago']}" if o.get("ago") else "")
    if "leg" in o:
        return f"leg{o['leg']}.{o.get('field')}"
    return json.dumps(o, sort_keys=True)


def canon_term(t, items):
    r = t.get("right")
    return f"{canon_operand(t['left'], items)} {t['op']}" + (f" {canon_operand(r, items)}" if r is not None else "")


def atom(key):
    """the learning key of a term: its level taken out (a number on the right side) — evidence for RSI 14 above 60 also teaches about
    RSI 14 above 65; the level itself is kept as the atom's level"""
    parts = key.rsplit(" ", 1)
    if len(parts) == 2:
        try:
            float(parts[1])
            return parts[0] + " #", float(parts[1])
        except ValueError:
            pass
    return key, None


def decompose(s):
    """every condition of a quant as learning atoms: [(case index, 'entry' | 'exit', atom key, level)] — any quant, built by hand or by an
    optimizer"""
    items = {x["id"]: x for x in s.get("indicators") or []}
    out = []
    for ci, c in enumerate(s.get("cases") or []):
        for side in ("entry", "exit"):
            for t in ((c.get(side) or {}).get("terms") or []):
                k, lv = atom(canon_term(t, items))
                out.append((ci, side, k, lv))
    return out


# ── a quant from chosen blocks ──
def legs_for(kind, style, has_options, expiry, premium):
    S = STYLES[style]
    x, y = S["trail"]
    if kind == "range_sell":
        if not has_options:
            raise ValueError("Range selling needs option data for this instrument")
        strike = {"by": "atm"} if style != "swing" else {"by": "otm", "n": 2}
        return [{"segment": "option", "expiry": expiry, "cp": cp, "strike": dict(strike), "lots": 1, "action": "sell",
                 "sl": {"unit": "pct", "value": S["range_sl"]}} for cp in ("CE", "PE")]
    if not has_options:
        return [{"segment": "future", "expiry": "current_month", "lots": 1, "action": "buy" if kind == "ce_buy" else "sell",
                 "sl": {"unit": "pct", "value": max(1, S["sl"] // 10)}}]
    strike = {"by": "premium", "premium": premium, "side": "nearest"} if premium else {"by": "atm"}
    return [{"segment": "option", "expiry": expiry, "cp": "CE" if kind == "ce_buy" else "PE", "strike": strike, "lots": 1, "action": "buy",
             "sl": {"unit": "pct", "value": S["sl"]}, "trail": {"x": x, "y": y}}]


def options_for(style, ses):
    """the trading hours of a style on a market (NSE 09:15 – 15:30, MCX 09:00 – 23:30): start a few minutes after the open, no new entry
    near the close, square off before it (intraday) — swing holds overnight and closes a day before the expiry"""
    S = STYLES[style]
    o = {"start": _hhmm_add(ses["open"], S["open_after"]), "end": ses["end"], "max_trades_per_day": S["max_day"], "slippage_pct": 0, "fill": "signal"}
    if S["positional"] is not None:
        o["positional"] = {"days_before": S["positional"]}
    return o


def entry_cut(style, ses):
    """no new entry after this time (Intraday 45 minutes before the square-off, HF 30, Swing 30 before the day's end)"""
    return _hhmm_add(ses["end"], -STYLES[style]["cut_before"])


def assemble(base, entry_blocks, exit_blocks, cut=None):
    """the quant: base = {index, from, to, legs, options, name}; the blocks' items once each (ids kept), Entry = their terms AND-ed (plus
    "no new entry after" when cut), Exit = each block's terms (a two-term exit block is read as one group: A AND B) OR-ed"""
    items, have = [], set()
    for b in entry_blocks + exit_blocks:
        for it in b["items"]:
            if it["id"] not in have:
                have.add(it["id"])
                items.append(copy.deepcopy(it))
    et, ej = [], []
    for b in entry_blocks:
        for t in b["terms"]:
            if et:
                ej.append("AND")
            et.append(copy.deepcopy(t))
    if cut:
        if et:
            ej.append("AND")
        et.append({"left": {"clock": "now"}, "op": "below", "right": {"time": cut}})
    xt, xj = [], []
    for b in exit_blocks:                                         # exit blocks are one term each (read left to right, OR)
        assert len(b["terms"]) == 1, b["name"]
        if xt:
            xj.append("OR")
        xt.append(copy.deepcopy(b["terms"][0]))
    case = {"name": "Case 1", "entry": {"terms": et, "joins": ej}, "exit": {"terms": xt, "joins": xj} if xt else None, "legs": copy.deepcopy(base["legs"])}
    return {"index": base["index"], "from": base["from"], "to": base["to"], "indicators": items, "cases": [case], "options": copy.deepcopy(base["options"])}
