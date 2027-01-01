"""Ready-made formula indicators (owner 2026-11-29: "default math like the gap up and gap down, BB width and the EMA width between 2 EMAs …
I need 100s of math indicators by default that really help — RSI to BB ratio, create the most creative indicators").

Each formula is ordinary quant JSON the engine already runs (the Rust kernel and the sweep take math items): its base indicators (catalogue
types) + one Math item (+ − × ÷ and brackets). Nothing here adds a trading rule — a formula is a number the owner or the genetic mutation
optimizer can compare with a level.

    library(ses)                → every formula (dicts) for a market's session (the day's first minute differs: NSE 09:15, MCX 09:00)
    build(f, prefix, taken=…)   → ([indicator items], math item) with ids not in `taken`, ready to append to a quant's indicators
    by_key(ses)                 → {key: formula}

A formula's expression is written as text with spaces between the parts, e.g. "( o.open - y.close ) / y.close * 100": `id.out` reads an
output of the formula's own indicator `id` (`id.out@k` = k candles back), numbers are numbers, ( ) + - * / as usual."""
from ..session import NSE

PRICE = ("candle", {"shift": 0}, 1)               # the 1-minute candle (always 1 minute: a longer candle holds no value between its closes)


def _hm(m):
    m %= 1440                                                     # (Delta's day runs over midnight)
    return f"{m // 60:02d}:{m % 60:02d}"


def _f(key, name, group, about, unit, inds, expr, vol=False, tf=None):
    """inds: {local id: (type, params[, fixed tf])} — an indicator without a fixed tf takes the formula's tf"""
    return {"key": key, "name": name, "group": group, "about": about, "unit": unit, "inds": inds, "expr": expr, "vol": vol, "tf": tf or 1}


def _gaps(ses):
    o0 = ses["open_min"]
    first = ("candle_at", {"start": _hm(o0), "end": _hm(o0 + 1)})
    f15 = ("candle_at", {"start": _hm(o0), "end": _hm(o0 + 15)})
    f30 = ("candle_at", {"start": _hm(o0), "end": _hm(o0 + 30)})
    y, p = ("yesterday", {"days": 1}), PRICE
    G = "Gaps & the day"
    out = [
        _f("gap_pct", "Gap %", G, "Today's opening price against yesterday's close, in %. Above 0 = gap up, below 0 = gap down.", "%",
           {"o": first, "y": y}, "( o.open - y.close ) / y.close * 100"),
        _f("gap_range", "Gap in yesterday's ranges", G, "The gap measured in yesterday's high–low ranges (1 = a gap as big as yesterday's whole range).",
           "×", {"o": first, "y": y}, "( o.open - y.close ) / ( y.high - y.low )"),
        _f("open_vs_yhigh", "Open vs yesterday's high %", G, "Today's open against yesterday's high, in %. Above 0 = opened above yesterday's high.", "%",
           {"o": first, "y": y}, "( o.open - y.high ) / y.high * 100"),
        _f("open_vs_ylow", "Open vs yesterday's low %", G, "Today's open against yesterday's low, in %. Below 0 = opened below yesterday's low.", "%",
           {"o": first, "y": y}, "( o.open - y.low ) / y.low * 100"),
        _f("day_change", "Change from yesterday's close %", G, "The price now against yesterday's close, in %.", "%",
           {"c": p, "y": y}, "( c.close - y.close ) / y.close * 100"),
        _f("day_move", "Move since today's open %", G, "The price now against today's first price, in %.", "%",
           {"c": p, "o": first}, "( c.close - o.open ) / o.open * 100"),
        _f("gap_filled", "Gap left to fill %", G, "How much of today's gap is still open: (price − yesterday's close) ÷ (open − yesterday's close). "
           "1 = no part filled, 0 = filled.", "×", {"c": p, "o": first, "y": y}, "( c.close - y.close ) / ( o.open - y.close )"),
        _f("pos_yrange", "Position in yesterday's range", G, "Where the price is between yesterday's low (0) and high (1); above 1 = above "
           "yesterday's high.", "0-1", {"c": p, "y": y}, "( c.close - y.low ) / ( y.high - y.low )"),
        _f("yrange_pct", "Yesterday's range %", G, "Yesterday's high–low range as % of its close (a quiet or a wild day before).", "%",
           {"y": y}, "( y.high - y.low ) / y.close * 100"),
        _f("vs_ymid", "Price vs yesterday's middle %", G, "The price against the middle of yesterday's range, in %.", "%",
           {"c": p, "y": y}, "( c.close - ( y.high + y.low ) / 2 ) / c.close * 100"),
        _f("y_body", "Yesterday's body ÷ range", G, "Yesterday's close − open as a share of its range: near 1 = a strong up day, near −1 a strong down day.",
           "×", {"y": y}, "( y.close - y.open ) / ( y.high - y.low )"),
        # "Two-day change %" (yesterday vs the day before) removed 2026-12-21: Quantman's day candle is yesterday only
    ]
    for tag, nm, c in (("15", "first 15 min", f15), ("30", "first 30 min", f30)):
        out += [
            _f(f"or{tag}_pct", f"Opening range % ({nm})", G, f"The {nm}'s high–low range as % of the open.", "%", {"r": c},
               "( r.high - r.low ) / r.open * 100"),
            _f(f"or{tag}_pos", f"Position in the opening range ({nm})", G, f"Where the price is between the {nm}'s low (0) and high (1); above 1 = "
               "broke out above it.", "0-1", {"c": p, "r": c}, "( c.close - r.low ) / ( r.high - r.low )"),
            _f(f"or{tag}_vs_y", f"Opening range vs yesterday's ({nm})", G, f"The {nm}'s range ÷ yesterday's whole range.", "×",
               {"r": c, "y": y}, "( r.high - r.low ) / ( y.high - y.low )"),
        ]
    return out


def _trend():
    T, p = "Trend spread", PRICE
    out = []
    for kind, nm in (("ema", "EMA"), ("sma", "SMA")):
        for a, b in ((5, 20), (9, 21), (12, 26), (20, 50), (50, 100), (50, 200)):
            out.append(_f(f"{kind}{a}_{b}_spread", f"{nm} {a} − {nm} {b} %", T, f"The gap between the {nm} {a} and the {nm} {b}, as % of the price "
                          "(the width between two averages). Above 0 = the fast one is on top.", "%",
                          {"f": (kind, {"period": a}), "s": (kind, {"period": b}), "c": p}, "( f.value - s.value ) / c.close * 100"))
        for n in (9, 20, 50, 100, 200):
            out.append(_f(f"px_{kind}{n}", f"Price vs {nm} {n} %", T, f"The price against the {nm} {n}, in %.", "%",
                          {"m": (kind, {"period": n}), "c": p}, "( c.close - m.value ) / m.value * 100"))
    for a, b in ((9, 21), (20, 50)):
        out.append(_f(f"hma{a}_{b}_spread", f"HMA {a} − HMA {b} %", T, f"The gap between the Hull averages {a} and {b}, as % of the price.", "%",
                      {"f": ("hma", {"period": a}), "s": ("hma", {"period": b}), "c": p}, "( f.value - s.value ) / c.close * 100"))
    for n in (9, 20, 50):
        out.append(_f(f"px_hma{n}", f"Price vs HMA {n} %", T, f"The price against the Hull average {n}, in %.", "%",
                      {"m": ("hma", {"period": n}), "c": p}, "( c.close - m.value ) / m.value * 100"))
        out.append(_f(f"px_wma{n}", f"Price vs WMA {n} %", T, f"The price against the weighted average {n}, in %.", "%",
                      {"m": ("wma", {"period": n}), "c": p}, "( c.close - m.value ) / m.value * 100"))
    for n, k in ((9, 5), (20, 5), (50, 5)):                       # (at most 5 back: Quantman's Previous value, owner 2026-12-20 — the 10-candle slopes are gone)
        out.append(_f(f"ema{n}_slope{k}", f"EMA {n} slope ({k} candles) %", T, f"How much the EMA {n} rose or fell over the last {k} candles, in %.", "%",
                      {"m": ("ema", {"period": n})}, f"( m.value - m.value@{k} ) / m.value@{k} * 100"))
    out.append(_f("px_vwap", "Price vs VWAP %", T, "The price against the day's VWAP, in %. (Needs volume: a stock, futures or a commodity.)", "%",
                  {"v": ("vwap", {"price": "typical"}), "c": p}, "( c.close - v.value ) / v.value * 100", vol=True))
    out += [
        _f("px_kc_mid", "Price vs Keltner middle %", T, "The price against the Keltner channel's middle line, in %.", "%",
           {"k": ("keltner", {"length": 20, "multiplier": 2, "atr_length": 10}), "c": p}, "( c.close - k.middle ) / k.middle * 100"),
        _f("px_dc_mid20", "Price vs Donchian middle 20 %", T, "The price against the middle of the last 20 candles' high–low, in %.", "%",
           {"d": ("donchian", {"period": 20, "lag": "no"}), "c": p}, "( c.close - d.middle ) / d.middle * 100"),
        _f("ema9_21_atr", "EMA 9 − EMA 21 in ATRs", T, "The gap between the EMA 9 and the EMA 21, in ATRs.", "×",
           {"f": ("ema", {"period": 9}), "s": ("ema", {"period": 21}), "a": ("atr", {"period": 14, "smoothing": "wilder"})}, "( f.value - s.value ) / a.value"),
        _f("ret1", "Change over 1 candle %", T, "The close against the previous candle's close, in %.", "%", {"c": p}, "( c.close - c.close@1 ) / c.close@1 * 100"),
        _f("ret5", "Change over 5 candles %", T, "The close against the close 5 candles back, in %.", "%", {"c": p}, "( c.close - c.close@5 ) / c.close@5 * 100"),
    ]
    for per, mul in ((10, 3), (10, 2), (7, 3), (14, 3)):
        out.append(_f(f"px_st{per}_{str(mul)}", f"Price vs Super Trend {per}·{mul} %", T, "The price against the Super Trend line, in %. Above 0 = "
                      "above the line (up trend).", "%", {"s": ("supertrend", {"period": per, "multiplier": mul}), "c": p},
                      "( c.close - s.value ) / s.value * 100"))
    ich = ("ichimoku", {"conversion": 9, "base": 26, "span": 52, "displacement": 26})
    out += [
        _f("px_kijun", "Price vs Ichimoku base %", T, "The price against the Ichimoku base line, in %.", "%", {"i": ich, "c": p},
           "( c.close - i.base ) / i.base * 100"),
        _f("tenkan_kijun", "Ichimoku conversion − base %", T, "The conversion line against the base line, as % of the price.", "%", {"i": ich, "c": p},
           "( i.conversion - i.base ) / c.close * 100"),
        _f("px_cloud", "Price vs Ichimoku cloud (span A) %", T, "The price against span A of the cloud, in %.", "%", {"i": ich, "c": p},
           "( c.close - i.span_a ) / c.close * 100"),
        _f("cloud_width", "Ichimoku cloud width %", T, "Span A − span B as % of the price (above 0 = a rising cloud).", "%", {"i": ich, "c": p},
           "( i.span_a - i.span_b ) / c.close * 100"),
        _f("px_psar", "Price vs Parabolic SAR %", T, "The price against the Parabolic SAR, in %.", "%",
           {"s": ("psar", {"start": 0.02, "increment": 0.02, "maximum": 0.2}), "c": p}, "( c.close - s.value ) / c.close * 100"),
        _f("px_halftrend", "Price vs Half Trend %", T, "The price against the Half Trend line, in %.", "%",
           {"h": ("halftrend", {"amplitude": 2, "deviation": 2}), "c": p}, "( c.close - h.value ) / c.close * 100"),
    ]
    for f, s, g in ((12, 26, 9), (5, 35, 5), (8, 21, 5)):
        m = ("macd", {"fast": f, "slow": s, "signal": g})
        out += [
            _f(f"macd{f}_{s}_atr", f"MACD {f}·{s}·{g} histogram ÷ ATR", T, "The MACD histogram in ATRs (the same strength reads the same on any price).",
               "×", {"m": m, "a": ("atr", {"period": 14, "smoothing": "wilder"})}, "m.histogram / a.value"),
            _f(f"macd{f}_{s}_pct", f"MACD {f}·{s} line %", T, "The MACD line as % of the price.", "%", {"m": m, "c": p}, "m.macd / c.close * 100"),
        ]
    return out


def _vol():
    V, p = "Volatility", PRICE
    atr = lambda n: ("atr", {"period": n, "smoothing": "wilder"})       # noqa: E731
    out = []
    for n, d in ((20, 2), (20, 2.5), (50, 2), (10, 2), (20, 1.5)):
        out.append(_f(f"bbw{n}_{d}", f"Bollinger width {n}·{d} %", V, "The Bollinger band's width (upper − lower) as % of its middle: small = quiet, "
                      "big = a wild market.", "%", {"b": ("bollinger", {"period": n, "deviation": d})}, "( b.upper - b.lower ) / b.middle * 100"))
    for ln, mu, al in ((20, 2, 10), (20, 1.5, 10)):
        out.append(_f(f"kcw{ln}_{mu}", f"Keltner width {ln}·{mu} %", V, "The Keltner channel's width as % of its middle.", "%",
                      {"k": ("keltner", {"length": ln, "multiplier": mu, "atr_length": al})}, "( k.upper - k.lower ) / k.middle * 100"))
    for n in (10, 20, 50):
        out.append(_f(f"dcw{n}", f"Donchian width {n} %", V, f"The highest high − lowest low of {n} candles, as % of the price.", "%",
                      {"d": ("donchian", {"period": n, "lag": "no"}), "c": p}, "( d.upper - d.lower ) / c.close * 100"))
    for bd, kd in ((2, 1.5), (2, 2)):
        out.append(_f(f"squeeze_{bd}_{kd}", f"Squeeze: BB ÷ Keltner width ({bd}·{kd})", V, "The Bollinger width ÷ the Keltner width: under 1 = the "
                      "bands are inside the channel (a squeeze — a move often follows).", "×",
                      {"b": ("bollinger", {"period": 20, "deviation": bd}), "k": ("keltner", {"length": 20, "multiplier": kd, "atr_length": 10})},
                      "( b.upper - b.lower ) / ( k.upper - k.lower )"))
    for n in (7, 14, 21, 50):
        out.append(_f(f"atr{n}_pct", f"ATR {n} %", V, f"The average true range of {n} candles as % of the price.", "%", {"a": atr(n), "c": p},
                      "a.value / c.close * 100"))
    for a, b in ((5, 20), (7, 50), (14, 100)):
        out.append(_f(f"atr{a}_{b}", f"ATR {a} ÷ ATR {b}", V, "Short-term volatility against the longer one: above 1 = waking up.", "×",
                      {"f": atr(a), "s": atr(b)}, "f.value / s.value"))
    out += [
        _f("range_atr", "Candle range ÷ ATR", V, "This candle's high − low in ATRs (a big candle reads above 1).", "×", {"c": p, "a": atr(14)},
           "( c.high - c.low ) / a.value"),
        _f("body_range", "Candle body ÷ range", V, "Close − open as a share of the candle's range: near 1 a strong up candle, near −1 a strong down one.",
           "×", {"c": p}, "( c.close - c.open ) / ( c.high - c.low )"),
        _f("upper_wick", "Upper wick ÷ range", V, "The candle's upper wick as a share of its range (selling from above).", "0-1", {"c": p},
           "( c.high - c.close ) / ( c.high - c.low )"),
    ]
    for n in (15, 30, 60):
        out.append(_f(f"lastn{n}_pct", f"Range of the last {n} candles %", V, f"The high − low of the {n} candles before this one, as % of the price.", "%",
                      {"r": ("lastn", {"period": n}), "c": p}, "( r.high - r.low ) / c.close * 100"))
    return out


def _bands():
    B, p = "Position in a band", PRICE
    out = []
    for n, d in ((20, 2), (20, 2.5), (50, 2), (10, 2)):
        out.append(_f(f"pctb{n}_{d}", f"Bollinger %B {n}·{d}", B, "Where the price is in the Bollinger band: 0 = the lower band, 1 = the upper, "
                      "above 1 = outside it.", "0-1", {"b": ("bollinger", {"period": n, "deviation": d}), "c": p},
                      "( c.close - b.lower ) / ( b.upper - b.lower )"))
    for mu in (2, 1.5):
        out.append(_f(f"kcpos_{mu}", f"Keltner position {mu}", B, "Where the price is in the Keltner channel: 0 = lower, 1 = upper.", "0-1",
                      {"k": ("keltner", {"length": 20, "multiplier": mu, "atr_length": 10}), "c": p}, "( c.close - k.lower ) / ( k.upper - k.lower )"))
    for n in (10, 20, 50):
        out.append(_f(f"dcpos{n}", f"Donchian position {n}", B, f"Where the price is between the lowest low (0) and the highest high (1) of {n} candles.",
                      "0-1", {"d": ("donchian", {"period": n, "lag": "no"}), "c": p}, "( c.close - d.lower ) / ( d.upper - d.lower )"))
    for n in (15, 30, 60):
        out.append(_f(f"lastn{n}_pos", f"Position in the last {n} candles", B, f"Where the price is between the low (0) and the high (1) of the {n} "
                      "candles before this one; above 1 = a new high.", "0-1", {"r": ("lastn", {"period": n}), "c": p}, "( c.close - r.low ) / ( r.high - r.low )"))
    out.append(_f("mrc_pos", "Mean-reversion channel position", B, "The price against the channel's mean, in steps of its inner band (±1 = at the "
                  "inner band).", "×", {"m": ("mrc", {"period": 200, "filter": "rma", "inner": 1, "outer": 2.415}), "c": p},
                  "( c.close - m.mean ) / ( m.r1 - m.mean )"))
    for basis in ("day", "week"):
        cpr = ("cpr", {"basis": basis, "category": "classic", "narrow": 0.2, "wide": 0.5})
        w = "today's" if basis == "day" else "this week's"
        out += [
            _f(f"px_pivot_{basis}", f"Price vs pivot ({basis}) %", B, f"The price against {w} pivot, in %.", "%", {"r": cpr, "c": p},
               "( c.close - r.pivot ) / r.pivot * 100"),
            _f(f"cpr_pos_{basis}", f"Position in the CPR ({basis})", B, f"Where the price is in {w} central pivot range: 0 = BC, 1 = TC.", "0-1",
               {"r": cpr, "c": p}, "( c.close - r.bc ) / ( r.tc - r.bc )"),
            _f(f"to_r1_{basis}", f"Room to R1 ({basis}) %", B, f"How far {w} R1 is above the price, in %.", "%", {"r": cpr, "c": p},
               "( r.r1 - c.close ) / c.close * 100"),
            _f(f"to_s1_{basis}", f"Room to S1 ({basis}) %", B, f"How far the price is above {w} S1, in %.", "%", {"r": cpr, "c": p},
               "( c.close - r.s1 ) / c.close * 100"),
            _f(f"r1s1_pos_{basis}", f"Position between S1 and R1 ({basis})", B, f"Where the price is between {w} S1 (0) and R1 (1).", "0-1",
               {"r": cpr, "c": p}, "( c.close - r.s1 ) / ( r.r1 - r.s1 )"),
        ]
    out.append(_f("cpr_width_day", "CPR width (day) %", B, "Today's central pivot range width, % of the pivot: narrow often means a trending day.",
                  "%", {"r": ("cpr", {"basis": "day", "category": "classic", "narrow": 0.2, "wide": 0.5})}, "r.width"))
    return out


def _momentum():
    M, p = "Momentum mixes", PRICE
    rsi = lambda n: ("rsi", {"period": n})                              # noqa: E731
    atr14 = ("atr", {"period": 14, "smoothing": "wilder"})
    out = []
    for n in (7, 14, 21):
        out.append(_f(f"rsi{n}_c", f"RSI {n} − 50", M, f"RSI {n} centred on 0: above 0 = buyers stronger.", "pts", {"r": rsi(n)}, "r.value - 50"))
    for n, d in ((14, 2), (7, 2)):
        out.append(_f(f"rsi{n}_pctb", f"RSI {n} ÷ Bollinger %B", M, "RSI against where the price sits in its Bollinger band (both 0–100): above 1 = "
                      "momentum stronger than the price's place in the band.", "×",
                      {"r": rsi(n), "b": ("bollinger", {"period": 20, "deviation": d}), "c": p},
                      "r.value / ( ( c.close - b.lower ) / ( b.upper - b.lower ) * 100 )"))
        out.append(_f(f"rsi{n}_minus_pctb", f"RSI {n} − %B × 100", M, "RSI minus the price's place in its Bollinger band (both 0–100).", "pts",
                      {"r": rsi(n), "b": ("bollinger", {"period": 20, "deviation": d}), "c": p},
                      "r.value - ( c.close - b.lower ) / ( b.upper - b.lower ) * 100"))
    out += [
        _f("rsi7_21", "RSI 7 − RSI 21", M, "Fast RSI against slow RSI: above 0 = momentum picking up.", "pts", {"a": rsi(7), "b": rsi(21)},
           "a.value - b.value"),
        _f("rsi_1_5", "RSI 14: 1 min − 5 min", M, "The 1-minute RSI against the 5-minute RSI.", "pts", {"a": ("rsi", {"period": 14}, 1),
           "b": ("rsi", {"period": 14}, 5)}, "a.value - b.value"),
        _f("rsi_5_15", "RSI 14: 5 min − 15 min", M, "The 5-minute RSI against the 15-minute RSI.", "pts", {"a": ("rsi", {"period": 14}, 5),
           "b": ("rsi", {"period": 14}, 15)}, "a.value - b.value"),
        _f("rsi_15_60", "RSI 14: 15 min − 1 hour", M, "The 15-minute RSI against the hourly RSI.", "pts", {"a": ("rsi", {"period": 14}, 15),
           "b": ("rsi", {"period": 14}, 60)}, "a.value - b.value"),
    ]
    for n, k in ((14, 5), (7, 5)):                                 # (≤ 5 back, as Quantman — 2026-12-20)
        out.append(_f(f"rsi{n}_chg{k}", f"RSI {n} change over {k} candles", M, f"How much RSI {n} rose or fell over the last {k} candles.", "pts",
                      {"r": rsi(n)}, f"r.value - r.value@{k}"))
    for kp, ks, dp in ((14, 1, 3), (14, 3, 3), (5, 3, 3)):
        out.append(_f(f"stoch{kp}_{ks}_kd", f"Stochastic {kp}·{ks}·{dp}: K − D", M, "Stochastic %K against %D: above 0 = turning up.", "pts",
                      {"s": ("stochastic", {"k_period": kp, "k_smooth": ks, "d_period": dp})}, "s.k - s.d"))
        out.append(_f(f"stoch{kp}_{ks}_c", f"Stochastic {kp}·{ks} K − 50", M, "Stochastic %K centred on 0.", "pts",
                      {"s": ("stochastic", {"k_period": kp, "k_smooth": ks, "d_period": dp})}, "s.k - 50"))
    out += [
        _f("srsi_kd", "Stoch RSI: K − D", M, "Stochastic RSI %K against %D.", "pts",
           {"s": ("stoch_rsi", {"rsi_period": 14, "stoch_period": 14, "k_smooth": 3, "d_period": 3})}, "s.k - s.d"),
        _f("rsi_minus_stoch", "RSI 14 − Stochastic K", M, "RSI against the Stochastic %K (both 0–100).", "pts",
           {"r": rsi(14), "s": ("stochastic", {"k_period": 14, "k_smooth": 3, "d_period": 3})}, "r.value - s.k"),
    ]
    for n in (14, 20, 50):
        out.append(_f(f"cci{n}_n", f"CCI {n} ÷ 100", M, f"CCI {n} in hundreds: above 1 = strong up, below −1 strong down.", "×",
                      {"c": ("cci", {"period": n})}, "c.value / 100"))
    for n in (14, 21):
        out.append(_f(f"willr{n}_c", f"Williams %R {n} + 50", M, f"Williams %R {n} centred on 0: above 0 = near the top of its range.", "pts",
                      {"w": ("williams_r", {"period": n})}, "w.value + 50"))
    for n in (9, 14):
        out.append(_f(f"fisher{n}_ft", f"Fisher {n} − trigger", M, "The Fisher transform against its trigger: above 0 = turning up.", "×",
                      {"f": ("fisher", {"period": n})}, "f.fisher - f.trigger"))
    for n in (9, 14, 21):
        out.append(_f(f"roc{n}_atr", f"ROC {n} ÷ ATR %", M, f"The {n}-candle rate of change in units of the ATR % (a move against the usual noise).", "×",
                      {"r": ("roc", {"period": n}), "a": atr14, "c": p}, "r.value / ( a.value / c.close * 100 )"))
    for n in (10, 20):
        out.append(_f(f"mom{n}_atr", f"Momentum {n} ÷ ATR", M, f"The {n}-candle price change in ATRs.", "×", {"m": ("momentum", {"period": n}), "a": atr14},
                      "m.value / a.value"))
    out.append(_f("tii_c", "Trend intensity − 50", M, "The trend intensity index centred on 0.", "pts", {"t": ("tii", {"major": 60, "minor": 30})},
                  "t.value - 50"))
    return out


def _strength():
    S, p = "Trend strength", PRICE
    atr14 = ("atr", {"period": 14, "smoothing": "wilder"})
    out = []
    for n in (7, 14, 21):
        a = ("adx", {"di_length": n, "adx_smoothing": 14})
        out += [
            _f(f"di{n}_diff", f"+DI − −DI ({n})", S, "Buyers' push against sellers' push: above 0 = up moves stronger.", "pts", {"a": a},
               "a.plus_di - a.minus_di"),
            _f(f"di{n}_osc", f"DI oscillator ({n})", S, "(+DI − −DI) ÷ (+DI + −DI): from −1 (all down) to 1 (all up).", "×", {"a": a},
               "( a.plus_di - a.minus_di ) / ( a.plus_di + a.minus_di )"),
        ]
    for k in (5,):                                                 # (≤ 5 back, as Quantman — 2026-12-20)
        out.append(_f(f"adx_chg{k}", f"ADX change over {k} candles", S, "Is the trend strength rising (above 0) or fading?", "pts",
                      {"a": ("adx", {"di_length": 14, "adx_smoothing": 14})}, f"a.adx - a.adx@{k}"))
    out.append(_f("adx_x_di", "ADX × DI side", S, "Trend strength with its side: ADX × (+DI − −DI) ÷ (+DI + −DI).", "pts",
                  {"a": ("adx", {"di_length": 14, "adx_smoothing": 14})}, "a.adx * ( a.plus_di - a.minus_di ) / ( a.plus_di + a.minus_di )"))
    for n in (14, 25):
        out.append(_f(f"aroon{n}_n", f"Aroon oscillator {n} ÷ 100", S, "Aroon up − down in hundreds: from −1 to 1.", "×",
                      {"a": ("aroon", {"period": n})}, "( a.up - a.down ) / 100"))
    for per, mul in ((10, 3), (10, 2), (7, 3)):
        out.append(_f(f"st{per}_{mul}_atr", f"Price vs Super Trend {per}·{mul} in ATRs", S, "The distance from the Super Trend line in ATRs.", "×",
                      {"s": ("supertrend", {"period": per, "multiplier": mul}), "a": atr14, "c": p}, "( c.close - s.value ) / a.value"))
    out += [
        _f("chand_atr", "Price vs chandelier long stop in ATRs", S, "How far the price is above the chandelier long stop, in ATRs.", "×",
           {"h": ("chandelier", {"period": 22, "multiplier": 3, "use_close": "yes"}), "a": atr14, "c": p}, "( c.close - h.long_stop ) / a.value"),
        _f("psar_atr", "Price vs Parabolic SAR in ATRs", S, "The distance from the Parabolic SAR in ATRs.", "×",
           {"s": ("psar", {"start": 0.02, "increment": 0.02, "maximum": 0.2}), "a": atr14, "c": p}, "( c.close - s.value ) / a.value"),
        _f("ema_px_atr", "Price vs EMA 20 in ATRs", S, "The distance from the EMA 20 in ATRs (how stretched the price is).", "×",
           {"m": ("ema", {"period": 20}), "a": atr14, "c": p}, "( c.close - m.value ) / a.value"),
        _f("vwap_atr", "Price vs VWAP in ATRs", S, "The distance from the day's VWAP in ATRs. (Needs volume.)", "×",
           {"v": ("vwap", {"price": "typical"}), "a": atr14, "c": p}, "( c.close - v.value ) / a.value", vol=True),
    ]
    return out


def _volume():
    U = "Volume (futures)"
    return [
        _f("mfi14_c", "MFI 14 − 50", U, "The money flow index centred on 0 (needs volume: futures or a stock).", "pts", {"m": ("mfi", {"period": 14})},
           "m.value - 50", vol=True),
        _f("mfi_minus_rsi", "MFI 14 − RSI 14", U, "Money flow against price momentum: above 0 = volume backs the move more than price shows.", "pts",
           {"m": ("mfi", {"period": 14}), "r": ("rsi", {"period": 14})}, "m.value - r.value", vol=True),
        _f("vol_ratio", "Volume ÷ the previous candle's", U, "This candle's volume against the one before it (needs volume).", "×",
           {"c": PRICE, "n": ("candle", {"shift": 1}, 1)}, "c.volume / ( n.volume + 1 )", vol=True),
    ]


# the same few formulas on longer candles (multi-timeframe)
MTF = ("ema9_21_spread", "ema20_50_spread", "px_ema20", "pctb20_2", "kcpos_2", "macd12_26_atr", "di14_diff", "adx_x_di", "stoch14_3_kd",
       "rsi14_c", "willr14_c", "bbw20_2", "atr14_pct", "px_st10_3", "cci20_n", "fisher9_ft", "dcpos20", "squeeze_2_1.5", "aroon14_n", "roc14_atr")
MTF_TF = (3, 5, 15, 30, 60)


def library(ses=NSE):
    base = _gaps(ses) + _trend() + _vol() + _bands() + _momentum() + _strength() + _volume()
    by = {f["key"]: f for f in base}
    out = list(base)
    for k in MTF:
        f = by[k]
        for tf in MTF_TF:
            out.append({**f, "key": f"{k}_m{tf}", "name": f"{f['name']} · {tf if tf < 60 else '1 h'}{' min' if tf < 60 else ''}", "tf": tf,
                        "group": "Longer candles", "about": f"{f['about']} On {tf}-minute candles." if tf < 60 else f"{f['about']} On 1-hour candles."})
    return out


def _more():
    """2026-12-25 (owner: "more indicators with changed parameters … store the predefined math around 1000 as well"): the same kinds of formulas
    at more settings — what a trader would try next to the usual one, never every number (neighbours say the same thing twice)"""
    p, atr14 = PRICE, ("atr", {"period": 14, "smoothing": "wilder"})
    T, V, B, M, S = "Trend spread", "Volatility", "Position in a band", "Momentum mixes", "Trend strength"
    out = []
    for kind, nm in (("ema", "EMA"), ("sma", "SMA")):
        for a, b in ((3, 8), (5, 13), (8, 34), (10, 30), (13, 34), (20, 100), (21, 55)):
            out.append(_f(f"{kind}{a}_{b}_spread", f"{nm} {a} − {nm} {b} %", T, f"The gap between the {nm} {a} and the {nm} {b}, as % of the price.", "%",
                          {"f": (kind, {"period": a}), "s": (kind, {"period": b}), "c": p}, "( f.value - s.value ) / c.close * 100"))
        for n in (5, 13, 34, 75, 150):
            out.append(_f(f"px_{kind}{n}", f"Price vs {nm} {n} %", T, f"The price against the {nm} {n}, in %.", "%",
                          {"m": (kind, {"period": n}), "c": p}, "( c.close - m.value ) / m.value * 100"))
    for a, b in ((9, 21), (20, 50), (50, 100)):
        out.append(_f(f"ema{a}_{b}_atr2", f"EMA {a} − EMA {b} in ATRs (50)", T, f"The gap between the EMA {a} and the EMA {b}, in slow ATRs.", "×",
                      {"f": ("ema", {"period": a}), "s": ("ema", {"period": b}), "a": ("atr", {"period": 50, "smoothing": "wilder"})},
                      "( f.value - s.value ) / a.value"))
    for kind, nm, n, k in (("ema", "EMA", 9, 2), ("ema", "EMA", 20, 3), ("sma", "SMA", 20, 5), ("hma", "HMA", 20, 3), ("wma", "WMA", 20, 5), ("ema", "EMA", 100, 5)):
        out.append(_f(f"{kind}{n}_slope{k}", f"{nm} {n} slope ({k} candles) %", T, f"How much the {nm} {n} rose or fell over the last {k} candles, in %.", "%",
                      {"m": (kind, {"period": n})}, f"( m.value - m.value@{k} ) / m.value@{k} * 100"))
    for k in (2, 3):
        out.append(_f(f"ret{k}", f"Change over {k} candles %", T, f"The close against the close {k} candles back, in %.", "%", {"c": p},
                      f"( c.close - c.close@{k} ) / c.close@{k} * 100"))
    for per, mul in ((7, 2), (10, 1.5), (10, 4), (14, 2), (20, 3), (20, 5)):
        sp = {"s": ("supertrend", {"period": per, "multiplier": mul}), "c": p}
        out.append(_f(f"px_st{per}_{mul}", f"Price vs Super Trend {per}·{mul} %", T, "The price against the Super Trend line, in %. Above 0 = above the line.", "%",
                      sp, "( c.close - s.value ) / s.value * 100"))
    for f, s, g in ((3, 10, 16), (6, 13, 5), (19, 39, 9)):
        m = ("macd", {"fast": f, "slow": s, "signal": g})
        out += [_f(f"macd{f}_{s}_atr", f"MACD {f}·{s}·{g} histogram ÷ ATR", T, "The MACD histogram in ATRs.", "×", {"m": m, "a": atr14}, "m.histogram / a.value"),
                _f(f"macd{f}_{s}_pct", f"MACD {f}·{s} line %", T, "The MACD line as % of the price.", "%", {"m": m, "c": p}, "m.macd / c.close * 100")]
    for n, d in ((10, 1.5), (14, 2), (30, 2), (50, 2.5), (100, 2)):
        b = ("bollinger", {"period": n, "deviation": d})
        out += [_f(f"bbw{n}_{d}", f"Bollinger width {n}·{d} %", V, "The Bollinger band's width as % of its middle.", "%", {"b": b}, "( b.upper - b.lower ) / b.middle * 100"),
                _f(f"pctb{n}_{d}", f"Bollinger %B {n}·{d}", B, "Where the price is in the Bollinger band: 0 = the lower band, 1 = the upper.", "0-1", {"b": b, "c": p},
                   "( c.close - b.lower ) / ( b.upper - b.lower )")]
    for ln, mu, al in ((10, 1.5, 10), (50, 2, 14)):
        kc = ("keltner", {"length": ln, "multiplier": mu, "atr_length": al})
        out += [_f(f"kcw{ln}_{mu}b", f"Keltner width {ln}·{mu} %", V, "The Keltner channel's width as % of its middle.", "%", {"k": kc}, "( k.upper - k.lower ) / k.middle * 100"),
                _f(f"kcpos{ln}_{mu}", f"Keltner position {ln}·{mu}", B, "Where the price is in the Keltner channel: 0 = lower, 1 = upper.", "0-1", {"k": kc, "c": p},
                   "( c.close - k.lower ) / ( k.upper - k.lower )")]
    for n in (5, 14, 30, 100):
        d = ("donchian", {"period": n, "lag": "no"})
        out += [_f(f"dcw{n}", f"Donchian width {n} %", V, f"The highest high − lowest low of {n} candles, as % of the price.", "%", {"d": d, "c": p},
                   "( d.upper - d.lower ) / c.close * 100"),
                _f(f"dcpos{n}", f"Donchian position {n}", B, f"Where the price is between the lowest low (0) and the highest high (1) of {n} candles.", "0-1",
                   {"d": d, "c": p}, "( c.close - d.lower ) / ( d.upper - d.lower )")]
    for a, b in ((3, 14), (7, 21), (14, 50), (20, 100)):
        out.append(_f(f"atr{a}_{b}", f"ATR {a} ÷ ATR {b}", V, "Short-term volatility against the longer one: above 1 = waking up.", "×",
                      {"f": ("atr", {"period": a, "smoothing": "wilder"}), "s": ("atr", {"period": b, "smoothing": "wilder"})}, "f.value / s.value"))
    for n in (5, 9, 28):
        out.append(_f(f"rsi{n}_c", f"RSI {n} − 50", M, f"RSI {n} centred on 0.", "pts", {"r": ("rsi", {"period": n})}, "r.value - 50"))
    for a, b in ((5, 14), (14, 28)):
        out.append(_f(f"rsi{a}_{b}", f"RSI {a} − RSI {b}", M, "Fast RSI against slow RSI: above 0 = momentum picking up.", "pts",
                      {"a": ("rsi", {"period": a}), "b": ("rsi", {"period": b})}, "a.value - b.value"))
    for n, k in ((14, 2), (21, 5)):
        out.append(_f(f"rsi{n}_chg{k}", f"RSI {n} change over {k} candles", M, f"How much RSI {n} rose or fell over the last {k} candles.", "pts",
                      {"r": ("rsi", {"period": n})}, f"r.value - r.value@{k}"))
    for kp, ks, dp in ((9, 3, 3), (21, 3, 3), (21, 1, 3), (50, 3, 3)):
        st = ("stochastic", {"k_period": kp, "k_smooth": ks, "d_period": dp})
        out += [_f(f"stoch{kp}_{ks}_kd", f"Stochastic {kp}·{ks}·{dp}: K − D", M, "Stochastic %K against %D: above 0 = turning up.", "pts", {"s": st}, "s.k - s.d"),
                _f(f"stoch{kp}_{ks}_c", f"Stochastic {kp}·{ks} K − 50", M, "Stochastic %K centred on 0.", "pts", {"s": st}, "s.k - 50")]
    for n in (9, 30, 100):
        out.append(_f(f"cci{n}_n", f"CCI {n} ÷ 100", M, f"CCI {n} in hundreds.", "×", {"c": ("cci", {"period": n})}, "c.value / 100"))
    for n in (7, 50):
        out.append(_f(f"willr{n}_c", f"Williams %R {n} + 50", M, f"Williams %R {n} centred on 0.", "pts", {"w": ("williams_r", {"period": n})}, "w.value + 50"))
    for n in (5, 30):
        out.append(_f(f"roc{n}_atr", f"ROC {n} ÷ ATR %", M, f"The {n}-candle rate of change in units of the ATR %.", "×",
                      {"r": ("roc", {"period": n}), "a": atr14, "c": p}, "r.value / ( a.value / c.close * 100 )"))
    for mj, mn in ((30, 15), (20, 10)):
        out.append(_f(f"tii{mj}_c", f"Trend intensity {mj} − 50", M, "The trend intensity index centred on 0.", "pts", {"t": ("tii", {"major": mj, "minor": mn})}, "t.value - 50"))
    for n in (10, 28):
        a = ("adx", {"di_length": n, "adx_smoothing": 14})
        out += [_f(f"di{n}_osc", f"DI oscillator ({n})", S, "(+DI − −DI) ÷ (+DI + −DI): from −1 to 1.", "×", {"a": a}, "( a.plus_di - a.minus_di ) / ( a.plus_di + a.minus_di )"),
                _f(f"adx{n}_v", f"ADX {n} − 25", S, "The trend's strength against the usual 25.", "pts", {"a": a}, "a.adx - 25")]
    for n in (7, 50):
        out.append(_f(f"aroon{n}_n", f"Aroon oscillator {n} ÷ 100", S, "Aroon up − down in hundreds: from −1 to 1.", "×", {"a": ("aroon", {"period": n})}, "( a.up - a.down ) / 100"))
    out += [
        _f("lower_wick", "Lower wick ÷ range", V, "The close above the candle's low as a share of its range (buying from below).", "0-1", {"c": p},
           "( c.close - c.low ) / ( c.high - c.low )"),
        _f("body_atr", "Candle body ÷ ATR", V, "Close − open in ATRs: a strong candle against the usual noise.", "×", {"c": p, "a": atr14}, "( c.close - c.open ) / a.value"),
        _f("px_hh", "Close vs the previous high %", V, "The close against the candle before's high, in %.", "%", {"c": p}, "( c.close - c.high@1 ) / c.close * 100"),
        _f("px_ll", "Close vs the previous low %", V, "The close against the candle before's low, in %.", "%", {"c": p}, "( c.close - c.low@1 ) / c.close * 100"),
        _f("st_2lines", "Super Trend 10·2 − 10·3 %", T, "The gap between two Super Trend lines, as % of the price: 0 = both on one side and close.", "%",
           {"a": ("supertrend", {"period": 10, "multiplier": 2}), "b": ("supertrend", {"period": 10, "multiplier": 3}), "c": p}, "( a.value - b.value ) / c.close * 100"),
    ]
    return out


def library_tf(tf, ses=NSE):
    """2026-12-25: the whole library on ONE candle interval — every indicator and the price itself read on it, so a quant that keeps the
    timeframe rule ("80 % the same timeframe") has everything to build from (until then the rule left 2 – 32 of 311 values: the formulas read
    the price on the 1-minute candle). A candle's own numbers are known at its close, so these conditions act on closed candles. Formulas
    that mix intervals on purpose are left out"""
    out, seen = [], set()
    for f in _gaps(ses) + _trend() + _vol() + _bands() + _momentum() + _strength() + _volume() + _more():
        inds, ok = {}, True
        for k, sp in f["inds"].items():
            if len(sp) > 2:
                if sp[0] != "candle" or sp[2] != 1:
                    ok = False
                    break
                inds[k] = (sp[0], sp[1], tf)
            else:
                inds[k] = sp
        if not ok or f["key"] in seen:
            continue
        seen.add(f["key"])
        out.append({**f, "key": f"{f['key']}@{tf}", "name": f"{f['name']} · {_tf_name(tf)}" if any(sp[0] not in _DAY for sp in inds.values()) else f["name"],
                    "inds": inds, "tf": tf})
    return out


_DAY = ("cpr", "yesterday", "candle_at", "dte")


def _tf_name(tf):
    return f"{tf} min" if tf < 60 else "1 h"


def by_key(ses=NSE):
    return {f["key"]: f for f in library(ses)}


def tokens(text, ids):
    """the expression text → the Math item's expr tokens, local ids mapped to the quant's ids"""
    out = []
    for t in text.split():
        if t in ("(", ")"):
            out.append({"paren": t})
        elif t in ("+", "-", "*", "/"):
            out.append({"op": t})
        elif "." in t and not t.replace(".", "", 1).replace("-", "", 1).isdigit():
            ref, _, rest = t.partition(".")
            out_, _, ago = rest.partition("@")
            out.append({"ind": ids[ref], "out": out_, **({"ago": int(ago)} if ago else {})})
        else:
            out.append({"num": float(t)})
    return out


def build(f, prefix, taken=(), source="spot"):
    """the formula as quant items: its indicators (ids prefix_<local>, unique against `taken`) and its Math item (id = prefix). An indicator
    with a fixed timeframe keeps it; the others take the formula's"""
    taken = set(taken)

    def free(want):
        i, v = 2, want
        while v in taken:
            v, i = f"{want}{i}", i + 1
        taken.add(v)
        return v
    mid = free(prefix)
    ids, items = {}, []
    for local, spec in f["inds"].items():
        typ, params = spec[0], spec[1]
        tf = spec[2] if len(spec) > 2 else f["tf"]
        iid = free(f"{mid}_{local}")
        ids[local] = iid
        items.append({"id": iid, "name": f"{f['name']} · {local}", "type": typ, "tf": tf, "source": source, "params": dict(params)})
    math = {"id": mid, "name": f["name"], "type": "math", "expr": tokens(f["expr"], ids), "formula": f["key"]}
    return items, math
