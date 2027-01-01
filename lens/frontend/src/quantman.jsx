// Build in Quantman (owner 2026-12-06: "I can create a strategy with Lens but it takes most of the time to implement it in Quantman … Quantman
// doesn't support the full Math — we need to do the Math one by one, like my old strategies … a button on every quant page, copy and paste,
// to easily add the indicators, conditions and legs … keep the View details button, don't touch that"): the quant as numbered steps in
// Quantman's order. A Math item becomes one Math step per operation (Quantman's Math is one value · one sign · one value): the steps are named
// <name> 1, <name> 2 … and the last carries the item's own name, so every condition that reads it is unchanged. A value "n candles back"
// inside a Math is first made a Previous value item.
// Owner, the same day (pasting Quantman's own view of Q897): Quantman keeps only letters, digits and spaces in a name and capitalises each word
// ("MACD 12·26 line % · m" became "MACD 12 26 Line M") — so every name here is already written that way (qmName, unique), and is used the same
// in the Math steps and the conditions. Every value has its own copy icon (copy one at a time, no dragging).
import React, { useMemo, useState } from "react";
import { Info } from "./ui.jsx";
import { buildPrompt, QM_GUIDE } from "./quantman-guide.js";
import { caseLegs, CHOICE_L, COMMODITY_HINT, INDEX_HINT, isDelta, VOL_T, DAILY, DERIVED, EXP_TXT, exprOf, KINDS, LEG_FT, OPS, opText, OUTS, RE_OPTS, SIGN, STRIKE_TXT, TF, UNARY } from "./builder.jsx";

const TYPE = t => KINDS[t] ? KINDS[t][0].replace(/ \(.*\)$/, "") : t;
const cmp = op => (OPS.find(o => o[0] === op) || [0, op])[1];
const pct = t => !t ? "" : t.unit === "pct" ? `${t.value}%` : t.unit === "rs" ? `₹${t.value}` : `${t.value} pts`;
const PREC = { "+": 1, "-": 1, "*": 2, "/": 2 };
// Qubit's PV (Previous Value) Period list is 1 – 5 (GUIDE UPDATE 2026-12-20, both fills): a Lens value further back is planned at 5, named
// "… Prev 5" everywhere it is read, and said in NOTES (Lens itself now keeps 1 – 5; older quants may still read up to 10)
export const PV_MAX = 5;
const pvName = (name, n) => n > PV_MAX && /Prev\s*\d+/i.test(name || "") ? String(name).replace(/Prev\s*\d+/i, `Prev ${PV_MAX}`) : name;
const QSIGN = { "+": "+", "-": "-", "*": "*", "/": "/" };          // (Quantman's operator list: the plain signs)

// a name as Quantman keeps it: letters, digits and spaces, each word capitalised
// (2026-12-15, the extension's GUIDE UPDATE: Qubit puts a space before digits in a name — "S1 And R1" shows as "S 1 And R 1" — so the plan
// writes names that way, or the Math options and QF.check do not find them)
export const qmName = raw => String(raw || "").replace(/[^A-Za-z0-9]+/g, " ").replace(/([A-Za-z])(\d)/g, "$1 $2")
  .replace(/([a-z])([A-Z])/g, "$1 $2").replace(/([A-Z])([A-Z][a-z])/g, "$1 $2").trim().split(" ").filter(Boolean)
  .map(w => w[0].toUpperCase() + w.slice(1)).join(" ") || "Item";

// Short names (owner 2026-12-30, Q1888: names up to 154 letters → Quantman's "error code=[9999 < 9999]" on Submit; short ones ran): a name longer
// than NAME_MAX is replaced by a word for its kind + its main number ("Rsi 21", "Mix A"); a repeated one gets a letter (B, C …). Names that are
// short already stay as they are. `names` of qubitPlan = what each short name is in Lens (shown in the manual steps, not in the prompt).
export const NAME_MAX = 20;
const SHORT = { candle: "Px", yesterday: "Yest", candle_at: "First", lastn: "Last", rsi: "Rsi", cci: "Cci", williams_r: "Will", stochastic: "Stoch", stoch_rsi: "Srsi", tii: "Tii",
  adx: "Adx", atr: "Atr", supertrend: "Trend", ema: "Ema", sma: "Sma", wma: "Wma", hma: "Hma", macd: "Macd", bollinger: "Band", keltner: "Kelt", donchian: "Donch", mrc: "Mrc", cpr: "Cpr",
  ichimoku: "Ichi", chandelier: "Chand", halftrend: "Half", psar: "Sar", aroon: "Aroon", fisher: "Fish", roc: "Roc", momentum: "Mom", mfi: "Mfi", vwap: "Vwap", obv: "Obv", math: "Mix",
  signal: "Sig", prev: "Back" };
const SHORT_N = x => { const p = x.params || {}; return x.type === "prev" ? Math.min(x.n || 1, PV_MAX) : p.period ?? p.k_period ?? p.rsi_period ?? p.length ?? p.di_length ?? p.major ?? p.fast ?? null; };
const LETTER = k => (k >= 26 ? LETTER(Math.floor(k / 26) - 1) : "") + String.fromCharCode(65 + k % 26);
export function shortNames(raw) {
  const out = {}, taken = new Set(["current"]), long = [];
  for (const x of raw) {
    const n = qmName(x.type === "prev" ? pvName(x.name || x.id, x.n) : (x.name || x.id));
    if (n.length > NAME_MAX) { long.push(x); continue; }
    let v = n, k = 2; while (taken.has(v.toLowerCase())) v = `${n} ${k++}`;
    taken.add(v.toLowerCase()); out[x.id] = v;
  }
  for (const x of long) {
    const num = SHORT_N(x), w = SHORT[x.type] || "Item", base = num == null ? w : `${w} ${Math.trunc(num)}`;
    let k = num == null ? 0 : -1, v; do { v = k < 0 ? base : `${base} ${LETTER(k)}`; k = k < 0 ? 1 : k + 1; } while (taken.has(v.toLowerCase()));
    taken.add(v.toLowerCase()); out[x.id] = v;
  }
  return { names: out, taken, changed: long.map(x => [out[x.id], x.name || x.id]) };
}
// the settings Lens reads as whole numbers (engine: int()) — Quantman's boxes take whole numbers for them ("Minor Length" 52.5 → 52, the same test)
const WHOLE = new Set(["period", "fast", "slow", "signal", "di_length", "adx_smoothing", "length", "atr_length", "k_period", "k_smooth", "d_period", "rsi_period", "stoch_period",
  "major", "minor", "conversion", "base", "span", "displacement", "amplitude", "shift", "days"]);
const whole = p => Object.fromEntries(Object.entries(p || {}).map(([k, v]) => [k, WHOLE.has(k) && typeof v === "number" ? Math.trunc(v) : v]));

// a Math item's expression → one-operation steps. tokens: operands · {op} · {paren}; → [{a, op, b}] with a / b: {o} an operand · {s} a step
export function mathSteps(expr) {
  const out = [], ops = [];
  for (const t of expr) {
    if ("op" in t) {
      while (ops.length && ops[ops.length - 1] !== "(" && PREC[ops[ops.length - 1]] >= PREC[t.op]) out.push({ op: ops.pop() });
      ops.push(t.op);
    } else if ("paren" in t) {
      if (t.paren === "(") ops.push("(");
      else { while (ops.length && ops[ops.length - 1] !== "(") out.push({ op: ops.pop() }); ops.pop(); }
    } else out.push({ v: t });
  }
  while (ops.length) out.push({ op: ops.pop() });
  const st = [], steps = [];
  for (const x of out) {
    if (x.v) { st.push({ o: x.v }); continue; }
    const b = st.pop(), a = st.pop();
    steps.push({ a, op: x.op, b });
    st.push({ s: steps.length - 1 });
  }
  if (!steps.length && st.length) steps.push({ a: st[0], op: "*", b: { o: { num: 1 } } });   // (a Math of one value: × 1)
  return steps;
}

// a line: [label, value] or [label, [value, value …]] (several copyable parts in one row)
// owner 2026-12-21 ("in the manual steps why is it not fixed … don't use % or any other symbols in the name — Qubit eliminates those symbols"): the
// manual steps are written FROM THE SAME PLAN Claude fills (qubitPlan) — every fix there (a CPR width as Is Narrow, Time Of Day / durations ± 1 s,
// PV capped at 5, Stochastic, every case …) is here too, and every name is the one Qubit keeps (letters, digits, spaces). The leg numbers are the
// expected ones (Qubit counts per case: the legs, then each adjustment action row).
const OPW = { isAbove: "Is Above", isBelow: "Is Below", crossesAbove: "Crosses Above", crossesBelow: "Crosses Below", equalOrAbove: "Equal Or Above",
  equalOrBelow: "Equal Or Below", equalTo: "Equal To" };
const EXPW = { "1-weekly": "Current week", "2-weekly": "Next week", "1-monthly": "Current month", "2-monthly": "Next month" };
const UNITW = { "Percent-self": "%", "Amount-self": "₹", "Points-self": "Pts" };
export function quantmanSteps(s, name) {
  const { plan: P, notes, names } = qubitPlan(s, qmName(name || s.name || "Quant"));
  const L = v => String(v).replace(/\{L([\d.]+)\}/g, (m, n) => P.legest[n] || n);
  const rowLines = (rows, head) => !rows.length ? [[head, "Is Empty"]] : rows.flatMap((r, k) => [
    ...(k && r.j ? [["Join", r.j]] : []),
    r.manual ? [`${head} ${k + 1}`, `By hand: ${L(r.manual)}`]
      : [`${head} ${k + 1}`, [L(r.l), OPW[r.op] || r.op, r.dur ? `${r.dur[0]} ${r.dur[1]}` : r.t ? r.t : L(r.r)]]]);
  const legLines = (g, no, pre = "") => {
    if (g.manual) return [[`${pre}Leg ${no}`, `By hand: ${L(g.manual)}`]];
    const strike = g.seg === "future" ? [] : g.mode === "EquityBasedStrikeIndex-" ? [`Spot based · strike ${g.strike} (0 = ATM, minus = ITM)`]
      : g.mode ? [`${{ "PremiumBased-Nearest": "Premium nearest", "PremiumBased-GreaterThan": "Premium greater than", "PremiumBased-LesserThan": "Premium lesser than" }[g.mode] || g.mode} ${g.prem}`] : [];
    return [[`${pre}Leg ${no}`, [g.side, EXPW[g.exp] || g.exp, g.seg === "future" ? "Future" : `Option ${g.cp}`, `${g.lots} lot${+g.lots === 1 ? "" : "s"}`, ...strike, ...(g.item != null ? [`Item ${+g.item + 1}`] : [])]],
      ...(g.sl ? [[`Leg ${no} Stop Loss`, [UNITW[g.sl[0]] || g.sl[0], String(g.sl[1])]]] : []), ...(g.tp ? [[`Leg ${no} Take Profit`, [UNITW[g.tp[0]] || g.tp[0], String(g.tp[1])]]] : []),
      ...(g.trail ? [[`Leg ${no} Trailing Stop Loss`, [`X ${g.trail[0]}`, `Y ${g.trail[1]}`]]] : [])];
  };
  const blocks = [];
  blocks.push({ title: "Create the quant", lines: [["Run Name", P.name], ["Instruments", `${P.inst.join(" - ")} (${P.inst.length > 1 ? "Pair" : "Single"})`], ["Start date", P.from],
    ["End date", P.to === s.to ? P.to : `${P.to} (Qubit's data ends about a month back; Lens ran to ${s.to})`], ...(P.feat.length ? [["Features (tick)", P.feat]] : [])] });
  for (const x of P.inds) {
    if (x.manual) { blocks.push({ title: `By hand · ${x.name}`, lines: [["Do this", L(x.manual)]] }); continue; }
    if (x.math) { blocks.push({ title: `Math · ${x.name}`, lines: [["Type", "Math"], ["Name", x.name], ["Math", x.math.map(String)]] }); continue; }
    if (x.pv) { blocks.push({ title: `PV · ${x.name}`, lines: [["Type", "PV (Previous Value)"], ["Name", x.name], ["Indicator Name", x.pv[0]], ["Period", String(x.pv[1])]] }); continue; }
    if (x.sig) { blocks.push({ title: `Signal · ${x.name}`, lines: [["Type", "Signal"], ["Name", x.name], ...rowLines(x.sig, "Condition")] }); continue; }
    blocks.push({ title: `${x.opt} · ${x.name}`, lines: [["Type", x.opt], ["Name", x.name], ...Object.entries(x.fields || {}).map(([k, v]) => [k, String(v)]),
      ...(x.sels && x.sels.length ? [["Options (selects)", x.sels.map(String)]] : []), ...(x.iv ? [["Candle Interval", x.iv]] : []),
      ...(x.hhmm ? [["Start · End", [`${x.hhmm[0].join(":")}`, `${x.hhmm[1].join(":")}`]]] : []), ["Field", x.field || "Equity (default)"]] });
  }
  P.cases.forEach((c, ci) => {
    const cn = `Case ${ci + 1}`, C = ci + 1;
    blocks.push({ title: `${cn} · Entry When`, lines: rowLines(c.entry, "Condition"), note: ci ? `Add Case (not Copy Case), then select ${cn}.` : null });
    blocks.push({ title: `${cn} · Exit When`, lines: rowLines(c.exit, "Condition") });
    blocks.push({ title: `${cn} · Legs`, lines: c.legs.flatMap((g, k) => legLines(g, P.legest[`${C}.${k + 1}`] || k + 1)) });
    c.adj.forEach((a, k) => blocks.push({ title: `${cn} · Adjustment ${k + 1}`, lines: [...rowLines(a.when, "Adjust When"),
      ...a.acts.flatMap(x => x.close ? [["Close Leg", `${cn} Leg ${L(x.close)}`]] : legLines(x.open, P.legest[x.key] || x.no, "Open "))] }));
  });
  if (P.manual.length) blocks.push({ title: "Also set by hand", lines: P.manual.map((m, k) => [`${k + 1}`, L(m)]) });
  blocks.push({ title: "Expiry", lines: [...(P.exp.pos ? [["Strategy Type", "Positional"], ["Expiry Before (Day)", String(P.exp.days)], ["On Expiry Day Force Exit At", `${P.exp.eh}:${P.exp.em}`]]
    : [["Trade During", `${P.exp.sh}:${P.exp.sm} - ${P.exp.eh}:${P.exp.em}`]]), ["Max Transactions Per Day", String(P.exp.max)]] });
  if (names.length) blocks.push({ title: "Short names (nothing to enter)", lines: names.map(([a, b]) => [a, `in Lens: ${b}`]) });
  if (notes.length) blocks.push({ title: "Good to know (nothing to enter)", lines: notes.map((n, k) => [`${k + 1}`, n]) });
  return blocks;
}

// ── The Qubit fill plan (owner 2026-12-14: "the run took almost 100 screenshots … use the HTML … speed, quality, very less token usage").
// The quant as data for qubit-qf.js (QF): Qubit's exact option texts, field labels and select VALUES, learned when Claude filled the owner's
// BN 3N pair quant. What Qubit's screens were not seen for becomes a "MANUAL" step in plain words (QF stops there; Claude does it by hand).
const Q_IND = {       // Lens type → [option text, search word, fields(params) → {label: value}, select values(params), outputs, has interval]
  candle: ["Current Candle", "Current", () => ({}), () => [], { close: "Close", open: "Open", high: "High", low: "Low", volume: "Volume", oi: "Open Interest" }, true],
  bollinger: ["Bollinger Band", "Bollinger", p => ({ Period: p.period, Multiplier: p.deviation }), () => [], { upper: "Upper Bollinger Band", middle: "Middle Bollinger Band", lower: "Lower Bollinger Band" }, true],
  rsi: ["RSI (Relative Strength Index)", "RSI", p => ({ Period: p.period }), () => [], {}, true],
  cci: ["CCI (Commodity Channel Index)", "CCI", p => ({ Period: p.period }), () => [], {}, true],
  supertrend: ["Super Trend", "Super", p => ({ Period: p.period, Multiplier: p.multiplier }), () => [], { value: "" }, true],
  adx: ["ADX (Average Directional Index)", "ADX", p => ({ "DI Length": p.di_length, "ADX Smoothing": p.adx_smoothing }), () => [], { adx: "Adx", plus_di: "adx+dmi", minus_di: "adx-dmi" }, true],
  atr: ["ATR (Average True Range)", "ATR", p => ({ Period: p.period }), () => [], {}, true],
  cpr: ["CPR (Central Pivot Range)", "CPR", p => ({ "Narrow Range": p.narrow, "Wide Range": p.wide }), p => [p.basis || "day", p.category === "classic" || !p.category ? "traditional" : p.category],
    { pivot: "Pivot", bc: "BC", tc: "TC", r1: "R 1", r2: "R 2", r3: "R 3", r4: "R 4", s1: "S 1", s2: "S 2", s3: "S 3", s4: "S 4", wide: "Is Wide", narrow: "Is Narrow" }, false],
  mrc: ["MRC (Mean Reversion Channel)", "MRC", p => ({ Period: p.period, "Inner Multiplier": p.inner, "Outer Multiplier": p.outer }), p => [p.filter || "rma"], { mean: "Mean", r1: "R 1", s1: "S 1", r2: "R 2", s2: "S 2" }, true],
  ichimoku: ["Ichimoku Cloud", "Ichimoku", p => ({ "Conversion Period": p.conversion, "Base Period": p.base, "Span Period": p.span, Displacement: p.displacement }), () => [],
    { conversion: "Conversion Line", base: "Base Line", span_a: "Span A", span_b: "Span B" }, true],
  macd: ["MACD (Moving Average Convergence Divergence)", "MACD", p => ({ "Fast Period": p.fast, "Slow Period": p.slow, "Signal Period": p.signal }), () => [], { macd: "Macd", signal: "Signal", histogram: "Histogram" }, true],
  tii: ["Trend Intensity Index", "Trend", p => ({ "Major Length": p.major, "Minor Length": p.minor }), () => [], {}, true],
  chandelier: ["Chandelier Exit", "Chandelier", p => ({ "Atr Period": p.period, "Atr Multiplier": p.multiplier }), p => [p.use_close === "no" ? "false" : "true"], { long_stop: "Long Stop", short_stop: "Short Stop" }, true],
  yesterday: ["yesterday Candle", "yesterday", () => ({}), () => [], { close: "Close", open: "Open", high: "High", low: "Low" }, false],
  candle_at: ["CandleAt", "CandleAt", () => ({}), () => [], { close: "Close", open: "Open", high: "High", low: "Low" }, false],
  keltner: ["Keltner Channel", "Keltner", p => ({ Length: p.length, "Atr Length": p.atr_length, Multiplier: p.multiplier }), () => [], { upper: "Upper", middle: "Basis", lower: "Lower" }, true],
  aroon: ["Aroon Oscillator", "Aroon", p => ({ Period: p.period }), () => [], { up: "Aroon Up", down: "Aroon Down", oscillator: "Aroon Oscillator" }, true],
  williams_r: ["Williams R", "Williams", p => ({ Period: p.period }), () => [], {}, true],
  fisher: ["FT (Fisher Transform)", "FT", p => ({ Period: p.period }), () => [], { fisher: "Fisher", trigger: "Trigger" }, true],
  ema: ["EMA (Exponential Moving Average)", "EMA", p => ({ Period: p.period }), () => [], {}, true],
  sma: ["SMA (Simple Moving Average)", "SMA", p => ({ Period: p.period }), () => [], {}, true],
  wma: ["WMA (Weighted Moving Average)", "WMA", p => ({ Period: p.period }), () => [], {}, true],
  hma: ["HMA (Hull Moving Average)", "HMA", p => ({ Period: p.period }), () => [], {}, true],
  // 2026-12-20 (GUIDE UPDATE, two fills): fields Start, Increment, Max, Candle Interval, Field; in conditions just its name (no suffix)
  psar: ["Parabolic SAR", "Parabolic", p => ({ Start: p.start, Increment: p.increment, Max: p.maximum }), () => [], { value: "" }, true],
  // 2026-12-15 (the extension filled Q648): Name, Candle Interval, "Length", Field, "Lag" select true / false (default false); outputs Upper / Lower
  donchian: ["Don Chian Channel", "Don Chian", p => ({ Length: p.period }), p => [p.lag === "yes" ? "true" : "false"], { upper: "Upper", lower: "Lower", middle: "Basis" }, true],
  // 2026-12-21 (GUIDE UPDATE): "Period" = Lens's No of candles, "Signal Period"; no smoothing field (said in NOTES when Lens smooths); outputs "<name> K" / "D"
  stochastic: ["Stochastic Oscillator", "Stochastic", p => ({ Period: p.k_period, "Signal Period": p.d_period }), () => [], { k: "K", d: "D" }, true],
  // fields "Rsi Period", "Stochastic Period", "K Period", "D Period"; outputs "<name> K" / "D" (no "%"); Qubit can keep its defaults → QF checks the card
  stoch_rsi: ["Stochastic RSI", "Stochastic RSI", p => ({ "Rsi Period": p.rsi_period, "Stochastic Period": p.stoch_period, "K Period": p.k_smooth, "D Period": p.d_period }), () => [], { k: "K", d: "D" }, true],
  // 2026-12-26 (the owner's catalogue of Qubit's indicators, read from Qubit's own code): fields, defaults and outputs of the five below
  vwap: ["VWAP (Volume Weighted Average Price)", "VWAP", () => ({}), p => [p.price || "typical"], { value: "Current Day VWAP" }, false],
  halftrend: ["Half Trend", "Half", p => ({ Amplitude: p.amplitude, "Channel Deviation": p.deviation, Period: 100 }), () => [], { value: "Half Trend", upper: "Atr High", lower: "Atr Low" }, true],
  roc: ["ROC (Rate of Change)", "ROC", p => ({ Period: p.period }), () => [], {}, true],
  mfi: ["MFI (Money Flow Index)", "MFI", p => ({ Period: p.period }), () => [], {}, true],
  lastn: ["Last N Candles", "Last", p => ({ Period: p.period }), () => [], { high: "Highest High", low: "Lowest Low" }, true],
};
// the same indicator under another text in Qubit's list (its own code against what an earlier fill showed): QF tries it when the first is not there
const Q_ALT = { aroon: "Aroon", yesterday: "Previous Day Candle", candle_at: "Range Breakout" };
const Q_OP = { above: "isAbove", below: "isBelow", crosses_above: "crossesAbove", crosses_below: "crossesBelow", at_or_above: "equalOrAbove",
  at_or_below: "equalOrBelow", equal: "equalTo" };
const Q_LEG = { profit_pct: "Profit %", loss_pct: "Loss %", profit_amount: "Profit Amount", loss_amount: "Loss Amount", profit_pts: "Profit Points",
  loss_pts: "Loss Points", ltp: "Last Traded Price", entry_price: "Entry Price", exit_price: "Exit Price", entry_time: "Entry Time", exit_time: "Exit Time",
  since_entry: "Duration After Entry", since_exit: "Duration After Exit", entered: "Already Entered", exited: "Already Exited",
  exited_profit: "Already Exited In Profit", exited_loss: "Already Exited In Loss", moved_to_cost: "Already Moved To Cost", sl_trails: "Number Of Stop Loss Trails" };
const Q_BOOL_LEG = ["entered", "exited", "exited_profit", "exited_loss", "moved_to_cost"];
const Q_EXP = { current_week: "1-weekly", next_week: "2-weekly", current_month: "1-monthly", next_month: "2-monthly" };
const Q_UNIT = { pct: "Percent-self", rs: "Amount-self", pts: "Points-self" };
const Q_PREM = { nearest: "PremiumBased-Nearest", above: "PremiumBased-GreaterThan", below: "PremiumBased-LesserThan" };
const qTf = tf => tf === 60 ? "1 hours" : `${tf || 5} minutes`;
const QSIGN_V = { "+": "+", "-": "-", "*": "*", "/": "/" };

// What of a quant Quantman cannot do the same (owner 2026-12-31: "every time I am facing this issue … restrict that first"): the parts its plan
// leaves to "STOP and ask" + the notes that say a result can differ. Nothing in it = the quant works the same in both. → [text]
const K_SMOOTH = 3;                                         // Quantman's Stochastic smooths %K over 3 candles (measured on the owner's trade lists: engine/lines.py)
const Q_DIFF = /can differ|results differ|would not trade|does not show its formula|too few|set the rest by hand/;
export function quantmanDiffs(s) {
  if (!s || !(s.cases || []).length) return [];
  let r; try { r = qubitPlan(s, "Check"); } catch (e) { return []; }
  const out = [], vw = new Set((s.indicators || []).filter(x => x.type === "vwap" && (x.tf || 1) === 1).map(x => x.name));
  const walk = o => { if (Array.isArray(o)) o.forEach(walk); else if (o && typeof o === "object") { if (typeof o.manual === "string") out.push(o.manual.replace(/ — STOP and ask/g, "")); Object.values(o).forEach(walk); } };
  walk(r.plan.inds); walk(r.plan.cases);
  r.notes.forEach(n => { if (Q_DIFF.test(n) && !([...vw].some(v => n.startsWith(`"${v}"`)))) out.push(n); });
  return [...new Set(out)];
}

// the differences that have one right answer, put right (a copy; null = nothing to do): the Stochastic's smoothing, the VWAP's interval, an index's
// volume read from its future, the 09:15 candle
export function quantmanFix(s) {
  let n = 0; const idx = x => INDEX_HINT.has(x.script || s.index);
  const inds = (s.indicators || []).map(x => {
    const y = { ...x, params: { ...(x.params || {}) } };
    if (x.type === "stochastic" && +(y.params.k_smooth || 1) !== K_SMOOTH) { y.params.k_smooth = K_SMOOTH; n++; }
    if (x.type === "vwap" && (x.tf || 1) > 1) { y.tf = 1; n++; }
    if (VOL_T.includes(x.type) && (x.source || "spot") === "spot" && idx(x)) { y.source = "fut"; n++; }
    return y; });
  const o = { ...(s.options || {}) };
  if (o.signal_0915 === false && (o.start || "09:15") <= "09:15") { o.signal_0915 = true; n++; }
  return n ? { ...s, indicators: inds, options: o } : null;
}

export function QuantmanBadge({ strategy, id = "qm-ok", onFix }) {
  const d = React.useMemo(() => quantmanDiffs(strategy), [strategy]);
  if (!strategy || !(strategy.cases || []).length || isDelta(strategy.index)) return null;      // (not checked against Quantman for Delta Exchange)
  return <span className={`chip qm-badge ${d.length ? "bad" : "ok"}`} id={id}>{d.length ? `${d.length} part${d.length === 1 ? "" : "s"} differ in Quantman` : "Works in Quantman"}
    <Info label="Works in Quantman?">{d.length ? <>These parts are not the same in Quantman, so its result will not match Lens. Change them before you trust or use this quant there:
      <ul>{d.slice(0, 8).map((x, i) => <li key={i}>{x}</li>)}</ul>{d.length > 8 ? `… and ${d.length - 8} more.` : ""}</>
      : "Every indicator, condition and leg of this quant exists in Quantman with the same settings and the same price line (index or future). Prices can still differ a little, as the two use different data sources."}</Info>
    {d.length > 0 && onFix && quantmanFix(strategy) && <button type="button" className="ghost sm" id={`${id}-fix`} title="Sets the Stochastic, VWAP, volume and first-candle settings the way Quantman works"
      onClick={() => onFix(quantmanFix(strategy))}>Match Quantman</button>}</span>;
}

export function qubitPlan(s, name) {
  const raw = s.indicators || [], o = s.options || {}, cases = s.cases || [];
  const { names: shortOf, taken, changed } = shortNames(raw), uniq = n => { let v = n, k = 2; while (taken.has(v.toLowerCase())) v = `${n} ${k++}`; taken.add(v.toLowerCase()); return v; };
  const byId = {};
  for (const x of raw) byId[x.id] = { ...x, ...(x.params ? { params: whole(x.params) } : {}), name: shortOf[x.id] };
  const inst = [s.index, ...new Set(raw.map(x => x.script).concat(cases.flatMap(c => c.legs.map(l => l.script))).filter(k => k && k !== s.index))];
  const pair = inst.length > 1, notes = [], manual = [];
  if (inst.length > 2) notes.push(`This quant reads ${inst.length} instruments (${inst.join(", ")}); the plan sets only the first two — set the rest by hand.`);
  const itemOf = sc => (!sc || sc === s.index) ? 1 : inst.indexOf(sc) + 1;
  const inds = [], label = {}, bool = new Set();             // label[id|out] = the text the condition list shows; bool = true / false items
  // the CPR width (GUIDE UPDATE 2026-12-21, Q795: Qubit's Math offers a CPR's Pivot, BC, TC, R 1–R 5, S 1–S 5 only — no Width %, no Is Wide /
  // Is Narrow). A case row "width below / above a number" → a copy of that CPR with Narrow (Wide) Range = the number, read as its Is Narrow (Is Wide)
  // = True — the test Lens's own narrow / wide flags map to. A width read any other way → TC − BC, ÷ Pivot, × 100 (three Math items, a NOTES line:
  // Lens's TC is the upper edge, Qubit's may sit below BC). A Math that is just one CPR's width is an alias of it (left out when only such rows read it).
  const W_OPS = { below: "narrow", at_or_below: "narrow", above: "wide", at_or_above: "wide" };
  const isW = o => !!(o && !o.ago && o.ind && byId[o.ind] && byId[o.ind].type === "cpr" && o.out === "width");
  const wAlias = {};
  for (const x of raw) if (x.type === "math") { const e = exprOf(x); if (e.length === 1 && isW(e[0])) wAlias[x.id] = e[0].ind; }
  const wOf = o => !o || o.ago ? null : isW(o) ? o.ind : (o.ind && wAlias[o.ind]) || null;
  const wRow = t => !!(t && W_OPS[t.op] && wOf(t.left) && t.right && "num" in t.right && +t.right.num >= 0);
  const wNeed = new Set(), aliasNeed = new Set();           // CPRs whose width is read another way; aliases read another way
  const eachOp = (v, f) => { if (Array.isArray(v)) v.forEach(y => eachOp(y, f)); else if (v && typeof v === "object") { if ("ind" in v) f(v); Object.values(v).forEach(y => eachOp(y, f)); } };
  const seeOther = o => { if (isW(o)) wNeed.add(o.ind); if (o.ind && wAlias[o.ind]) aliasNeed.add(o.ind); };
  cases.flatMap(c => [c.entry, c.exit, ...(c.adjustments || []).map(a => a.when)]).flatMap(x => (x && x.terms) || [])
    .forEach(t => { if (!wRow(t)) eachOp([t.left, t.right], seeOther); });
  raw.forEach(x => { if (!wAlias[x.id]) eachOp([x.expr, x.left, x.right, x.cond, x.type === "prev" ? { ind: x.of, out: x.out } : null], seeOther); });
  cases.forEach(c => c.legs.concat((c.adjustments || []).flatMap(a => (a.actions || []).filter(y => y.do === "open").map(y => y.leg)))
    .forEach(l => l.strike && l.strike.ind && seeOther({ ind: l.strike.ind })));
  Object.keys(wAlias).forEach(a => { if (aliasNeed.has(a)) wNeed.add(wAlias[a]); });
  const wMade = {};
  const wCopy = (cid, side, k) => {
    const key = `${cid}|${side}|${k}`;
    if (!wMade[key]) {
      const x = byId[cid], q = Q_IND.cpr, nm = uniq(qmName(`${x.name} ${side === "narrow" ? "Narrow" : "Wide"} ${k}`));
      const it = { opt: q[0], search: q[1], name: nm, fields: q[2]({ ...(x.params || {}), [side]: k }), sels: q[3](x.params || {}).filter(Boolean) };
      const fl = fieldOf(x); if (fl) it.field = fl;
      inds.push(it); wMade[key] = nm;
      notes.push(`Lens tests the CPR width of "${x.name}" ${side === "narrow" ? "below" : "above"} ${k}; Qubit has no CPR width, so the plan adds "${nm}" (the same CPR with ${side === "narrow" ? "Narrow" : "Wide"} Range ${k}) and reads its Is ${side === "narrow" ? "Narrow" : "Wide"} — the same test as long as Qubit's ${side} rule is the width % ${side === "narrow" ? "below" : "above"} that range.`);
    }
    return wMade[key];
  };
  const lab = (id, out) => label[`${id}|${out}`];
  // an output Qubit does not offer for that indicator (Super Trend's direction, CPR's range, Last N's open …) → the row stops with the reason
  const lacks = t => { const q = t && t.ind && byId[t.ind] && Q_IND[byId[t.ind].type]; return !!(q && lab(t.ind, t.out) === undefined && lab(t.ind, "*") === undefined && q[4] && Object.keys(q[4]).length); };
  const fieldOf = x => {
    const it = itemOf(x.script);
    if (x.source === "opt") return null;
    // a commodity has one price line in Lens, its near-month future (2026-12-31: "if the commodity only has the future, use the future alone")
    if (COMMODITY_HINT.has(x.script || s.index)) return pair ? `Future Item ${it}` : "Future";
    if (!pair) return x.source === "fut" ? "Future" : null;  // one instrument: Equity | Future | INDIAVIX (owner's run 2026-12-14)
    if (x.source === "fut") return `Future Item ${it}`;
    return it > 1 ? `Equity Item ${it}` : null;              // (Equity Item 1 is the default)
  };
  const noVolume = x => (x.source || "spot") === "spot" && INDEX_HINT.has(x.script || s.index);
  if (raw.some(x => VOL_T.includes(x.type) && noVolume(x)))
    notes.push(`This quant reads the volume of an index (${raw.filter(x => VOL_T.includes(x.type) && noVolume(x)).map(x => byId[x.id].name).join(", ")}). Quantman has none, so it would not trade there: in Lens use Copy and edit, run the copy, and fill the copy instead.`);
  const pvMade = {}, pvCut = new Set(), misnamed = [];
  const pvSrc = (id, src) => (byId[id] ? byId[id].name : src);   // the PV's Indicator Name list: indicator names only ("Macd", not "Macd Histogram")
  const operand = (t, ci) => {                              // → the option text (+ whether it is a true / false item)
    if (!t) return ["?"];
    if ("num" in t) return [String(t.num)];
    if ("clock" in t) return ["Time Of Day"];
    if ("leg" in t) return [`Case ${(ci || 0) + 1} Leg {L${(ci || 0) + 1}.${t.leg}} ${Q_LEG[t.field] || t.field}`, Q_BOOL_LEG.includes(t.field)];
    if (t.ago) {                                            // a value n candles back → a PV (Previous Value) item first
      const n = Math.min(t.ago, PV_MAX), key = `${t.ind}|${t.out}|${n}`;
      if (!pvMade[key]) {
        const src = operand({ ind: t.ind, out: t.out })[0], nm = uniq(qmName(`${(byId[t.ind] || {}).name || t.ind} Prev ${n}`));
        pvMade[key] = `${nm} ${src}`;
        inds.push({ opt: "PV (Previous Value)", search: "PV", name: nm, pv: [pvSrc(t.ind, src), n] });
      }
      if (t.ago > PV_MAX && !pvCut.has(`${t.ind}|${t.out}|${t.ago}`)) {
        pvCut.add(`${t.ind}|${t.out}|${t.ago}`);
        notes.push(`Lens reads ${operand({ ind: t.ind, out: t.out })[0]} ${t.ago} candles back; Qubit's PV goes to ${PV_MAX}, so the plan uses "${pvMade[key]}" (${PV_MAX} back) — results can differ.`);
      }
      return [pvMade[key]];
    }
    const x = byId[t.ind]; if (!x) return [String(t.ind)];
    const l = lab(t.ind, t.out) ?? lab(t.ind, "*");
    return [l ?? `${x.name} ${OUTS[t.out] || t.out}`, bool.has(`${t.ind}|${t.out}`) || bool.has(`${t.ind}|*`)];
  };
  // a CPR's Is Narrow / Is Wide inside a Math (GUIDE UPDATE 2026-12-27, Q1827: Qubit's Math does not list them, its Signal does): "flag × value"
  // against a fixed number → a Signal. The product is 0 while a flag is off, so: 0 fails the test → every flag True AND the value's own test;
  // 0 passes it → any flag False OR the value's own test. flag × X ÷ Y → the value X ÷ Y as its own Math first. A Math holding a flag is never
  // written; what cannot be split this way (flag + value, value ÷ flag, a cross, a test against another indicator) stops with STOP and ask.
  // flagIn = reads a flag somewhere below; fold → {flags, v: the rest (null = 1)} or null when it is not a plain product
  const flagIn = o => { const x = o && o.ind && byId[o.ind]; if (!x) return false;
    return x.type === "cpr" ? ["narrow", "wide"].includes(o.out) : x.type === "math" ? exprOf(x).some(flagIn) : x.type === "prev" ? flagIn({ ind: x.of, out: x.out }) : false; };
  const flagMath = o => { const x = o && o.ind && byId[o.ind]; return !!x && (x.type === "math" ? flagIn(o) : x.type === "prev" && flagMath({ ind: x.of, out: x.out })); };
  const isNum = v => v == null || !!(v.o && "num" in v.o), numOf = v => v == null ? 1 : +v.o.num;
  const foldOp = (a, op, b) => {
    if (!a || !b) return null;
    if (!a.flags.length && !b.flags.length) return { flags: [], v: { a: a.v, op, b: b.v } };
    if (op === "*") {
      const one = v => v == null || (isNum(v) && numOf(v) === 1);
      return { flags: a.flags.concat(b.flags.filter(f => !a.flags.some(g => g.ind === f.ind && g.out === f.out))), v: one(a.v) ? b.v : one(b.v) ? a.v : { a: a.v, op, b: b.v } };
    }
    return op === "/" && !b.flags.length ? { flags: a.flags, v: { a: a.v || { o: { num: 1 } }, op, b: b.v } } : null;
  };
  const foldMath = id => {
    const leaf = o => !flagIn(o) ? { flags: [], v: { o } } : o.ago ? null : byId[o.ind].type === "cpr" ? { flags: [o], v: null } : byId[o.ind].type === "math" ? foldMath(o.ind) : null;
    const st = [];
    for (const z of mathSteps(exprOf(byId[id]))) { const g = r => r.s != null ? st[r.s] : leaf(r.o); st.push(foldOp(g(z.a), z.op, g(z.b))); }
    return st.length ? st[st.length - 1] : null;
  };
  const vMade = {}, sMade = {};
  const vLeaves = v => v.o ? ("num" in v.o ? [] : [operand(v.o)[0]]) : vLeaves(v.a).concat(vLeaves(v.b));
  const vLabel = (v, nm) => {                                // the value beside the flags → its text (its own Math items when it is a formula)
    if (v.o) return operand(v.o)[0];
    const key = JSON.stringify(v);
    if (!vMade[key]) {
      const all = qmName([...new Set(vLeaves(v))].join(" ")), top = nm || uniq(all.length > NAME_MAX ? "Value" : all);
      const side = x => x.o ? vLabel(x) : vLabel(x, uniq(`${top} 1`));
      const a = side(v.a), b = side(v.b);
      inds.push({ opt: "Math", search: "Math", name: top, math: [a, QSIGN_V[v.op], b] }); vMade[key] = top;
    }
    return vMade[key];
  };
  const TEST = { above: (a, b) => a > b, below: (a, b) => a < b, at_or_above: (a, b) => a >= b, at_or_below: (a, b) => a <= b, equal: (a, b) => a === b };
  const FLIP = { above: "below", below: "above", at_or_above: "at_or_below", at_or_below: "at_or_above", equal: "equal" };
  const flagRow = (t, j, ci) => {
    const said = `${opnd(t.left, raw, ci)} ${cmp(t.op)} ${t.right ? opnd(t.right, raw, ci) : ""}`.trim();
    const stop = why => {
      const n = `The row "${said}" reads a CPR's Is Narrow / Is Wide inside a formula; Qubit's Math has no such item and ${why}, so it cannot be written as a Signal — the plan stops there and asks.`;
      if (!notes.includes(n)) notes.push(n);
      return { manual: `Row "${said}": a CPR's Is Narrow / Is Wide inside a Math is not possible in Qubit and ${why} — STOP and ask`, ...(j ? { j } : {}) };
    };
    const lf = flagMath(t.left), o = lf ? t.left : t.right, n = lf ? t.right : t.left, op = lf ? t.op : FLIP[t.op];
    if (!TEST[op] || !TEST[t.op]) return stop("the row is not a plain above / below / equal test");
    if (!n || !("num" in n)) return stop("the row compares it with another indicator, not with a fixed number");
    if (o.ago || byId[o.ind].type !== "math") return stop("the row reads its value candles back");
    const f = foldMath(o.ind);
    if (!f) return stop("the formula is not flag × value");
    const k = +n.num, zero = TEST[op](0, k), con = isNum(f.v), c = con && TEST[op](numOf(f.v), k);
    if (con && c === zero) return stop(`the row is always ${zero ? "true" : "false"}`);
    const key = JSON.stringify([f, op, k]);
    if (!sMade[key]) {
      const val = con ? null : vLabel(f.v), join = zero ? "OR" : "AND";
      const sg = f.flags.map(x => ({ l: operand(x)[0], op: "equalTo", r: zero ? "False" : "True" })).concat(con ? [] : [{ l: val, op: Q_OP[op], r: String(k) }])
        .map((r, i) => i ? { l: r.l, j: join, op: r.op, r: r.r } : r);
      const nm = uniq(`${byId[o.ind].name} Signal`);
      inds.push({ opt: "Signal", search: "Signal", name: nm, sig: sg }); sMade[key] = nm;
      notes.push(`Lens's row "${said}" multiplies a CPR's Is Narrow / Is Wide with a value; Qubit's Math cannot, so the plan uses the Signal "${nm}" — the same test.`);
    }
    const r = { l: sMade[key] }; if (j) r.j = j; r.op = "equalTo"; r.r = "True"; return r;
  };
  const row = (t, j, ci, sig) => {
    if (flagMath(t.left) || flagMath(t.right)) return flagRow(t, j, ci);
    if (!sig && wRow(t)) {                                    // the CPR width against a number → a CPR copy's Is Narrow / Is Wide (above)
      const side = W_OPS[t.op], nm = wCopy(wOf(t.left), side, +t.right.num);
      const r0 = { l: `${nm} Is ${side === "narrow" ? "Narrow" : "Wide"}`, op: "equalTo", r: "True" }; if (j) r0.j = j; return r0;
    }
    const no = [t.left, t.right].find(lacks);
    if (no) return { manual: `Row "${opnd(t.left, raw, ci)} ${cmp(t.op)} ${t.right ? opnd(t.right, raw, ci) : ""}": Qubit's ${Q_IND[byId[no.ind].type][0]} has no "${OUTS[no.out] || no.out}" (it offers ${Object.values(Q_IND[byId[no.ind].type][4]).filter(Boolean).join(", ") || "its value only"}) — STOP and ask`, ...(j ? { j } : {}) };
    const [l, lb] = operand(t.left, ci);
    const r = { l }; if (j) r.j = j;
    if (UNARY.includes(t.op) || (lb && t.op === "equal" && t.right && "num" in t.right && [0, 1].includes(t.right.num))) {
      if (!lb) return { manual: `Row "${l} ${t.op === "is_true" ? "is true" : "is false"}": ${l} is not a true / false item in Qubit — STOP and ask`, j };
      r.op = "equalTo"; r.r = (t.op === "is_true" || (t.op === "equal" && t.right.num === 1)) ? "True" : "False"; return r;
    }
    if (t.left && "clock" in t.left && t.right && "time" in t.right) {
      // GUIDE UPDATE 2026-12-21: Time Of Day offers only equalTo / isAbove / isBelow — "≤ T" = isBelow T + 1 s, "≥ T" = isAbove T − 1 s
      const op = { equal: "equalTo", above: "isAbove", below: "isBelow", at_or_above: "isAbove", at_or_below: "isBelow" }[t.op];
      if (!op) return { manual: `Row "Time Of Day ${cmp(t.op)} ${t.right.time}": Qubit's Time Of Day takes only equal to / is above / is below — STOP and ask`, j };
      r.op = op; r.t = secShift(t.right.time, t.op === "at_or_below" ? 1 : t.op === "at_or_above" ? -1 : 0); return r;
    }
    r.op = Q_OP[t.op];
    if (!r.op) return { manual: `Row "${l} ${t.op} …": operator not known in Qubit — STOP and ask`, j };
    if (t.left && "leg" in t.left && (t.left.field === "since_entry" || t.left.field === "since_exit")) {
      // GUIDE UPDATE 2026-12-20: the right side is a number box + a unit select (hours / minutes / seconds); only isAbove / isBelow.
      // 2026-12-21 (Q795): "at or below N minutes" = isBelow N min + 1 s, "at or above N" = isAbove N min − 1 s — in seconds (as Time Of Day)
      const m = { above: ["isAbove", 0], below: ["isBelow", 0], at_or_above: ["isAbove", -1], at_or_below: ["isBelow", 1] }[t.op];
      // 2026-12-31 (Q1874's 465 days in Quantman): Lens's "1 minute after entry" is known at the close of the NEXT minute = 120 s on Quantman's
      // clock (it acted at 60 s: 74 of 186 first exits by the Quick exit the same minute, 85 when counted this way) → N minutes = N + 1 there
      if (m && t.left.field === "since_entry" && t.right && "num" in t.right) {
        const n = +t.right.num, up = m[0] === "isAbove", k = up ? (t.op === "above" ? Math.floor(n) + 1 : Math.ceil(n)) : (t.op === "below" ? Math.ceil(n) - 1 : Math.floor(n));
        r.op = m[0]; r.dur = [String(Math.max(0, (k + 1) * 60 + (up ? -1 : 1))), "seconds"]; return r;
      }
      if (!m || !t.right || !("num" in t.right))
        return { manual: `Row "${l} ${cmp(t.op)} ${opnd(t.right, raw, ci)}": Qubit's duration rows take only Is above / Is below a number — STOP and ask`, j };
      r.op = m[0];
      r.dur = m[1] ? [String(Math.max(0, Math.round(+t.right.num * 60) + m[1])), "seconds"] : [String(t.right.num), "minutes"];
      return r;
    }
    if (t.right && "time" in t.right) r.t = `${t.right.time}:00`;
    else r.r = operand(t.right, ci)[0];
    return r;
  };
  const rows = (c, ci, sig) => (c && c.terms || []).map((t, k) => row(t, k ? c.joins[k - 1] : null, ci, sig));
  // indicators, in order (a Math of several signs → one Math per sign, the last keeps the name)
  for (const r0 of raw) {
    const x = byId[r0.id], p = x.params || {};
    const field = fieldOf(x), iv = qTf(x.tf);
    const extra = [];
    if (x.source === "opt") extra.push("an option's prices (field: the option)");
    if (x.chart === "heikin_ashi") extra.push("Chart Type Heikin Ashi");
    if (wAlias[x.id] && !aliasNeed.has(x.id)) continue;           // only "width below / above a number" rows read it — they read a CPR copy
    if (flagMath({ ind: x.id, out: x.out })) { label[`${x.id}|*`] = x.name; continue; }      // a CPR flag inside: the rows reading it use a Signal (flagRow)
    if (x.type === "math") {
      const steps = mathSteps(exprOf(x)), sn = steps.map((_, k) => k === steps.length - 1 ? x.name : uniq(`${x.name} ${k + 1}`));
      const side = r => r.s != null ? sn[r.s] : operand(r.o)[0];
      steps.forEach((st, k) => inds.push({ opt: "Math", search: "Math", name: sn[k], math: [side(st.a), QSIGN_V[st.op], side(st.b)] }));
      label[`${x.id}|*`] = x.name; continue;
    }
    if (x.type === "prev") {
      const src = operand({ ind: x.of, out: x.out })[0];
      inds.push({ opt: "PV (Previous Value)", search: "PV", name: x.name, pv: [pvSrc(x.of, src), Math.min(x.n, PV_MAX)] });
      if (x.n > PV_MAX) notes.push(`"${x.name}" reads ${x.n} candles back in Lens; Qubit's PV goes to ${PV_MAX}, so the plan uses ${PV_MAX} — results can differ.`);
      label[`${x.id}|*`] = `${x.name} ${src}`; continue;
    }
    if (x.type === "signal") {
      const sr = rows(x.cond, 0, true);
      inds.push(sr.some(r => r.manual) ? { name: x.name, manual: `Add Indicator "Signal" named ${x.name}, true when: ${condText(x.cond, raw, 0)} — ${sr.filter(r => r.manual).map(r => r.manual).join("; ")}` }
        : { opt: "Signal", search: "Signal", name: x.name, sig: sr });
      label[`${x.id}|*`] = x.name; bool.add(`${x.id}|*`); continue;
    }
    let q = Q_IND[x.type], opt = q && q[0];
    if (x.type === "candle" && p.shift) opt = p.shift === 1 ? "Previous Candle" : "Previous Nth Candle";
    const search = opt === "Previous Candle" ? "Previous" : opt === "Previous Nth Candle" ? "Nth" : q && q[1];
    // an index has no volume in Quantman: no value, so no entries (owner's Q1888, 2026-12-31) — new Lens quants read the future
    if (VOL_T.includes(x.type) && x.type !== "vwap" && noVolume(x)) extra.push("it reads the index's own volume, which Quantman does not have: the quant would never trade — in Lens use Copy and edit, run the copy (it reads the future) and fill that one — STOP and ask");
    // VWAP: Qubit works it out on the future only, with one of five prices
    if (x.type === "vwap" && x.source !== "fut") extra.push("Lens reads it on the spot price, Qubit's VWAP takes a future only — STOP and ask");
    if (x.type === "vwap" && !["typical", "close"].includes(p.price || "typical")) extra.push("Qubit's Price select has open, high, low, close, typical only — STOP and ask");
    // GUIDE UPDATE 2026-12-21: Qubit's day candle ("yesterday Candle" / "Previous Day Candle") has no Days back, and "Previous Nth Candle"
    // stops at 1 hour — a Lens day candle older than yesterday is planned as yesterday's (no stop mid-fill), said in NOTES (Lens no longer saves one)
    if (x.type === "yesterday" && (p.days || 1) > 1)
      notes.push(`"${x.name}" reads the day candle ${p.days} days back in Lens; Qubit's day candle is yesterday only, so the plan uses yesterday's — every row reading it can differ (a change against it comes out 0).`);
    if (x.type === "atr" && p.smoothing && p.smoothing !== "wilder") opt = p.smoothing === "sma" ? "Moving Average For ATR" : null;
    if (x.type === "atr" && p.smoothing === "sma") notes.push(`"${x.name}" (ATR, simple average) is filled as Qubit's "Moving Average For ATR"; Qubit does not show its formula — compare its values once.`);
    const lensF = Object.entries(p).map(([a, b]) => `${(KINDS[x.type] || [0, 0, {}])[2][a] || a} ${CHOICE_L[b] && typeof b === "string" ? CHOICE_L[b] : b}`).join(", ");
    if (!opt || extra.length) {
      const what = opt;
      inds.push({ name: x.name, manual: what
        ? `Add Indicator "${what}" named ${x.name}${lensF ? ` — Lens settings: ${lensF}` : ""}${DAILY.includes(x.type) ? "" : `, Candle Interval ${iv}`}${field ? `, Field ${field}` : ""}${extra.length ? `, ${extra.join(", ")}` : ""}. Then note its field labels and its outputs (as the condition list shows them) for GUIDE UPDATE`
        : x.type === "atr" ? `"${x.name}": Qubit has no ATR with this smoothing (its ATR is Wilder's; "Moving Average For ATR" is the simple one) — STOP and ask`
        : x.type === "dte" ? `"${x.name}": Qubit has no such indicator, but its condition list has "Days To Expire" (Equal to / Is above / Is below, 0 – 30) — STOP and ask whether to use it (Lens counts trading days, 0 on the expiry day)`
        : `"${TYPE(x.type)}" (${x.name}) is not in Qubit's indicator list — STOP and ask` });
      for (const out of Object.keys(OUTS)) label[`${x.id}|${out}`] = `${x.name} ${OUTS[out]}`;
      label[`${x.id}|value`] = x.name;
      continue;
    }
    const why = nameCheck(r0, DAILY.includes(x.type) ? null : (x.tf || 5));
    if (why && qmName(r0.name).length <= NAME_MAX) misnamed.push(why);
    const it = { opt, search: opt === "Moving Average For ATR" ? opt : search, name: x.name, fields: opt === "Previous Nth Candle" ? { Period: p.shift } : q[2](p), sels: q[3](p).filter(Boolean) };
    if (Q_ALT[x.type]) it.alt = Q_ALT[x.type];
    if (q[5]) it.iv = iv;
    if (field) it.field = field;
    if (x.type === "candle_at") it.hhmm = [p.start || "09:15", p.end || "09:16"].map(h => h.split(":"));
    if (x.type === "stoch_rsi") it.verify = Object.values(it.fields).map(String);   // Qubit can keep its defaults: QF reads the card after Save
    if (x.type === "stochastic" && +(p.k_smooth || 1) !== K_SMOOTH) notes.push(+p.k_smooth > 1 ? `"${x.name}" smooths %K over ${p.k_smooth} candles in Lens; Qubit's Stochastic Oscillator always uses ${K_SMOOTH} — results can differ.`
      : `"${x.name}" does not smooth %K in Lens; Qubit's Stochastic Oscillator always smooths it over ${K_SMOOTH} candles — results can differ.`);
    if (x.type === "vwap") notes.push(`"${x.name}": Qubit's VWAP has no Candle Interval${(x.tf || 1) > 1 ? ` (Lens reads it on ${x.tf}-minute candles)` : ""} and the plan reads its Current Day VWAP — values can differ a little.`);
    if (x.type === "halftrend") notes.push(`"${x.name}": Lens's Half Trend always uses a 100-candle ATR, so the plan sets Period 100.`);
    inds.push(it);
    if (q[4]) for (const [out, l] of Object.entries(q[4])) label[`${x.id}|${out}`] = l ? `${x.name} ${l}` : x.name;
    if (!q[4] || !Object.keys(q[4]).length) label[`${x.id}|*`] = x.name;
    if (x.type === "cpr") { bool.add(`${x.id}|wide`); bool.add(`${x.id}|narrow`); }
    if (x.type === "cpr" && wNeed.has(x.id)) {                    // its width read another way: TC − BC, ÷ Pivot, × 100
      const a = uniq(`${x.name} TC BC`), b = uniq(`${x.name} TC BC P`), w = uniq(`${x.name} Width`);
      inds.push({ opt: "Math", search: "Math", name: a, math: [`${x.name} TC`, "-", `${x.name} BC`] },
        { opt: "Math", search: "Math", name: b, math: [a, "/", `${x.name} Pivot`] }, { opt: "Math", search: "Math", name: w, math: [b, "*", "100"] });
      label[`${x.id}|width`] = w;
      notes.push(`Qubit's Math has no CPR width: "${w}" is worked out as (TC − BC) ÷ Pivot × 100. Lens's TC is the upper edge (the width is never below 0); if Qubit's TC can sit below BC, "${w}" is negative on those days.`);
    }
  }
  if (misnamed.length) notes.push(`Names that differ from their settings (the plan keeps Lens's settings and the names as they are — the name only labels it): ${misnamed.join("; ")}.`);
  // every case (GUIDE UPDATE 2026-12-21: "never write 'add the other cases by hand'"): each its own Entry / Exit rows, legs and adjustments; the
  // indicators are one shared list (above). Qubit numbers the leg rows PER CASE (GUIDE UPDATE 2026-12-21, the first multi-case fill: Case 2's first
  // leg is "Case 2 Leg 1") — the case's legs, then each adjustment action row (a close too); gaps can happen. Every leg is written
  // {L<case>.<Lens leg number>} and QF puts in the number Qubit gives the row (QF.legmap); `legest` = the expected number if QF could not read it.
  const legOf = (l, ci) => {
    const L = { seg: l.segment === "future" ? "future" : "option", exp: Q_EXP[l.expiry], lots: l.lots, side: l.action === "sell" ? "Sell" : "Buy" };
    const why = [];
    if (L.seg === "option") {
      L.cp = l.cp; const st = l.strike || { by: "atm" };
      if (st.by === "premium") { L.mode = Q_PREM[st.side]; L.prem = st.premium; }
      else if (st.by === "atm" || st.by === "itm" || st.by === "otm") { L.mode = "EquityBasedStrikeIndex-"; L.strike = String(st.by === "atm" ? 0 : st.by === "itm" ? -st.n : st.n); }
      else why.push(`strike "same as ${(byId[st.ind] || {}).name || st.ind}" (Indicator Based)`);
    }
    if (pair) L.item = String(itemOf(l.script) - 1);
    if (l.sl) L.sl = [Q_UNIT[l.sl.unit], l.sl.value];
    if (l.tp) L.tp = [Q_UNIT[l.tp.unit], l.tp.value];
    if (l.trail) L.trail = [l.trail.x, l.trail.y];
    if (l.trail && l.trail.book) why.push(`Book Profit on in the trailing dialog: ${l.trail.book.p1} / ${l.trail.book.p2}`);
    if (l.reentry) why.push(`Re-Entry: ${(RE_OPTS.find(r => r[0] === `${l.reentry.after}:${l.reentry.mode}`) || [0, ""])[1]}, ${l.reentry.times} times (Features → Re-Entry; Qubit offers "Re-Entry" and "Re-Execute", 0 – 5 times, and the leg needs its Stop Loss first${l.reentry.times > 5 ? " — 5 is the most, results can differ" : ""})`);
    return [L, why];
  };
  const legest = {};
  // owner 2026-12-31 (Q1874: Quantman 3,767 trades all day, Lens 158 between 15:17 and 15:24): a POSITIONAL strategy has no "Trade During" in
  // Quantman, so the window goes into Entry When as Time Of Day rows, last (read left to right: "everything before" AND the time). Quantman acts
  // at :00 :14 :29 :44 — 15 s before the start / 1 s after the last entry minute hit exactly Lens's minutes
  const winS = o.start || "09:15", winE = o.end || "15:15", timed = o.positional ? [["isAbove", winS > "09:16" && secShift(winS, -15)], ["isBelow", winE < "15:30" && secShift(winE, -59)]].filter(x => x[1]) : [];
  const timeRows = n => timed.map(([op, t], k) => ({ l: "Time Of Day", op, t, ...(n || k ? { j: "AND" } : {}) }));
  const caseOut = cases.map((c, ci) => {
    const C = ci + 1;
    let qn = 0;
    c.legs.forEach((_, k) => { legest[`${C}.${k + 1}`] = String(++qn); });
    let ln = c.legs.length;
    const adjPlan = (c.adjustments || []).map(a => ({ a, acts: (a.actions || []).map(x => {
      const no = ++qn; let key = null;
      if (x.do === "open") { key = `${C}.${++ln}`; legest[key] = String(no); }
      return { x, no, key }; }) }));
    const legs = c.legs.map((l, k) => { const [L, why] = legOf(l); if (why.length) manual.push(`Case ${C} Leg {L${C}.${k + 1}}: ${why.join("; ")}`); return L; });
    const adj = adjPlan.map(({ a, acts }) => ({
      when: rows(a.when, ci),
      acts: acts.map(({ x, no, key }) => x.do === "close" ? { close: `{L${C}.${x.leg}}`, no }
        : (() => { const [L, why] = legOf(x.leg); if (why.length) manual.push(`Case ${C} Leg {L${key}}: ${why.join("; ")}`); return { open: L, no, key }; })()),
    }));
    if (c.targets && (c.targets.sl || c.targets.tp)) manual.push(`Case ${C} Transaction Targets: ${[c.targets.sl && `Stop Loss ${c.targets.sl.value} ${{ pct: "%", rs: "₹", pts: "Pts" }[c.targets.sl.unit]}`, c.targets.tp && `Take Profit ${c.targets.tp.value} ${{ pct: "%", rs: "₹", pts: "Pts" }[c.targets.tp.unit]}`].filter(Boolean).join(", ")}`);
    return { entry: [...rows(c.entry, ci), ...timeRows((c.entry && c.entry.terms || []).length)], exit: rows(c.exit, ci), legs, adj };
  });
  if (cases.length > 1) notes.push(`This quant has ${cases.length} cases — the plan fills every one (Add Case for each), each with its own Entry / Exit, legs and adjustments; the indicators are shared and entered once.`);
  if (cases.length > 1 && o.cases === "parallel") notes.push("In Lens these cases run in parallel (each on its own, trades can overlap) — set Qubit the same way if it offers it, else results differ.");
  const feat = [];
  const allLegs = cases.flatMap(c => c.legs.concat((c.adjustments || []).flatMap(a => (a.actions || []).filter(x => x.do === "open").map(x => x.leg))));
  if (allLegs.some(l => l.trail)) feat.push("Trailing Stop Loss");
  if (allLegs.some(l => l.reentry)) feat.push("Re-Entry");
  if (o.daily && (o.daily.sl || o.daily.tp)) manual.push(`Daily Targets: ${[o.daily.sl && `Stop Loss ₹${o.daily.sl}`, o.daily.tp && `Take Profit ₹${o.daily.tp}`].filter(Boolean).join(", ")}`);
  const [sh, sm] = (o.start || "09:15").split(":"), [eh, em] = (o.end || "15:15").split(":");
  if (o.positional) {
    manual.push(`Expiry: Strategy Type Positional · Expiry Before (Day) ${o.positional.days_before} · On Expiry Day Force Exit At ${pad2(eh)}:${pad2(em)} (type exactly this time, then read it back)`);
    if (timed.length) notes.push(`This quant enters only from ${winS} to ${winE}. A Positional strategy has no "Trade During" in Quantman, so ${timed.length > 1 ? "two Time Of Day rows at the end of Entry When do" : "a Time Of Day row at the end of Entry When does"} it: ${timed.map(([op, t]) => `${op === "isAbove" ? "Is Above" : "Is Below"} ${t}`).join(" AND ")}. Without ${timed.length > 1 ? "them" : "it"} Quantman trades all day and the result is a different quant.`);
  }
  if (o.adjust_at === "immediate") manual.push("Advanced Options: set Adjustment / ReEntry / ReExecute / OpenNewlegs to Immediate (read it back)");
  if (o.fill === "next_open") notes.push("Lens fills at the next minute's open; Qubit at the signal price — results can differ.");
  if (!o.signal_0915 && (o.start || "09:15") <= "09:15") notes.push("Lens waits for the 09:16 close before the first entry; Qubit can act on the 09:15 candle — results can differ.");
  if (+o.slippage_pct) notes.push(`Lens counts ${o.slippage_pct}% slippage; Qubit has no such field.`);
  // GUIDE UPDATE 2026-12-27: Qubit's calendar blocks Saturdays and Sundays ("Not available …") — a weekend start moves to the next Monday
  const from = qubitStart(s.from);
  if (from !== s.from) notes.push(`Start date ${s.from} → ${from}: Qubit's calendar has no Saturday / Sunday, so the plan starts on the next Monday.`);
  const to = qubitEnd(s.to);
  if (to !== s.to) notes.push(`End date ${s.to} → ${to}: Qubit's data ends about a month back (its latest day + one day of buffer).`);
  const plan = { from, to, name, inst, feat, inds, cases: caseOut, legest, manual,
    exp: { sh: pad2(sh), sm: pad2(sm), eh: pad2(eh), em: pad2(em), max: o.max_trades_per_day ?? 1, ...(o.positional ? { pos: 1, days: o.positional.days_before } : {}) } };
  return { plan, notes, pair, names: changed, cut: to !== s.to ? s.to : null };
}
const pad2 = v => String(+v).padStart(2, "0");
// "HH:MM" ± seconds → "HH:MM:SS" (Time Of Day's ≤ / ≥ in Qubit)
const secShift = (hm, d) => { const [h, m] = String(hm).split(":").map(Number); let s = h * 3600 + m * 60 + d; s = Math.max(0, s);
  return `${pad2(Math.floor(s / 3600))}:${pad2(Math.floor(s / 60) % 60)}:${pad2(s % 60)}`; };
// GUIDE UPDATE 2026-12-20: "check that each indicator's name (period / timeframe) matches its fields and Candle Interval, or say in NOTES that
// the mismatch is on purpose" — the name's interval ("5 min", "1 h") against the item's, its other numbers against the settings
// (a ready-made formula's inner items are named "<formula> · <letter>" after the formula, not after their own settings: not checked)
export function nameCheck(x, tf) {
  let name = String(x.name || "");
  if (/\s·\s[a-z]{1,3}$/.test(name)) return null;
  const said = [];
  const m = name.match(/(\d+)\s*(minutes?|mins?|m|hours?|hrs?|h)\b/i);
  if (m && tf != null) {
    const v = +m[1] * (/^h/i.test(m[2]) ? 60 : 1);
    if (v !== +tf) said.push(qTf(tf).replace(" minutes", " min").replace(" hours", " h"));
    name = name.replace(m[0], " ");
  }
  const vals = Object.values(x.params || {}).filter(v => typeof v === "number").map(Number);
  const nums = (name.match(/\d+(?:\.\d+)?/g) || []).map(Number).filter(n => !vals.includes(n));
  if (nums.length && vals.length) said.unshift(vals.join(" · "));
  return said.length ? `"${x.name}" is ${said.join(", ")}` : null;
}
// a start on a Saturday / Sunday → the next Monday
export function qubitStart(from) {
  const [y, m, d] = String(from || "").split("-").map(Number), t = new Date(y, m - 1, d), w = t.getDay();
  if (w !== 0 && w !== 6) return from;
  t.setDate(d + (w === 6 ? 2 : 1));
  return `${t.getFullYear()}-${pad2(t.getMonth() + 1)}-${pad2(t.getDate())}`;
}
// Qubit's data ends about a month before today (owner 2026-12-14: "always 1 month back … add 1 more for the buffer"). Seen on 14 Dec 2026:
// Qubit's latest allowed day = 12 Nov (today − 1 month − 2 days); + 1 day of buffer → the end is cut to today − 1 month − 3 days, off a weekend.
// The fill step still picks the latest day Qubit allows when that day is greyed out. (Seen on 27 Dec 2026: its latest day = 25 Nov 2026.)
export function qubitEnd(to, today = new Date()) {
  const y = today.getFullYear(), m = today.getMonth() - 1, last = new Date(y, m + 1, 0).getDate();
  const c = new Date(y, m, Math.min(today.getDate(), last) - 3);
  while (c.getDay() === 0 || c.getDay() === 6) c.setDate(c.getDate() - 1);
  const cap = `${c.getFullYear()}-${pad2(c.getMonth() + 1)}-${pad2(c.getDate())}`;
  return to && to < cap ? to : cap;
}

function opnd(t, inds, ci) {
  if (t && "leg" in t) return `Case ${(ci || 0) + 1} Leg ${t.leg} ${(LEG_FT[t.field] || t.field).replace(" (1 / 0)", "")}`;
  return opText(t, inds) + (t && t.ago ? ` (${t.ago} candle${t.ago > 1 ? "s" : ""} back)` : "");
}
// one row per condition: [label, [left, comparison, right]] and the join before it
function condLines(c, inds, ci, head = "Condition") {
  if (!c || !(c.terms || []).length) return [[head, "Is Empty"]];
  const out = [];
  c.terms.forEach((t, i) => {
    if (i) out.push(["Join", c.joins[i - 1]]);
    out.push([`${head} ${i + 1}`, [opnd(t.left, inds, ci), UNARY.includes(t.op) ? "Is" : cmp(t.op), UNARY.includes(t.op) ? (t.op === "is_true" ? "True" : "False") : opnd(t.right, inds, ci)]]);
  });
  return out;
}
export const condText = (c, inds, ci) => condLines(c, inds, ci).map(([l, v]) => Array.isArray(v) ? v.join(" ") : v).join(" ");
const hasMix = c => c && (c.joins || []).includes("AND") && (c.joins || []).includes("OR");
function legLines(l, no, pre = "") {
  return [[`${pre}Leg ${no}`, [l.action === "sell" ? "Sell" : "Buy", EXP_TXT[l.expiry], l.segment === "future" ? "Future" : `Option ${l.cp}`, `${l.lots} lot${l.lots === 1 ? "" : "s"}`,
    ...(l.segment === "option" ? [STRIKE_TXT(l.strike)] : []), ...(l.script ? [l.script] : [])]],
    ...(l.sl ? [[`Leg ${no} StopLoss`, pct(l.sl)]] : []), ...(l.tp ? [[`Leg ${no} StopGain`, pct(l.tp)]] : []),
    ...(l.trail ? [[`Leg ${no} Trailing SL`, l.trail.book ? [`book profit at ${l.trail.book.p1}%`, `lock ${l.trail.book.p2}%`, `X ${l.trail.x}%`, `Y ${l.trail.y}%`] : [`X ${l.trail.x}%`, `Y ${l.trail.y}%`]]] : []),
    ...(l.reentry ? [[`Leg ${no} Re-entry`, [(RE_OPTS.find(r => r[0] === `${l.reentry.after}:${l.reentry.mode}`) || [0, ""])[1], `${l.reentry.times} times`]]] : [])];
}

const copyText = t => { try { navigator.clipboard.writeText(t); } catch (e) { /* (no clipboard: nothing) */ } };
const CopyIco = () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
  <rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>;
function Val({ v, k, copied, setCopied }) {
  return <span className="qm-v"><b>{v}</b><button type="button" className={`qm-c${copied === k ? " on" : ""}`} aria-label={`Copy ${v}`} title={copied === k ? "Copied" : "Copy"}
    onClick={() => { copyText(v); setCopied(k); }}>{copied === k ? "✓" : <CopyIco/>}</button></span>;
}

// owner 2026-12-13 ("I click and get the quant information + the prompt that can take over the screen and create the quant in Qubit"): Copy for
// Claude = the rules + the learned screen guide (quantman-guide.js) + these steps (owner 2026-12-14: one button only — the "Teach Claude" button was removed)
export function QuantmanGuide({ strategy, name, lens, onClose }) {
  const blocks = useMemo(() => quantmanSteps(strategy, name), [strategy, name]);
  const [done, setDone] = useState({}), [copied, setCopied] = useState(null);
  const text = b => `${b.title}\n${b.lines.map(([l, v]) => `${l}: ${Array.isArray(v) ? v.join(" ") : v}`).join("\n")}`;
  const noVol = (strategy.indicators || []).filter(x => VOL_T.includes(x.type) && (x.source || "spot") === "spot" && INDEX_HINT.has(x.script || strategy.index));
  const qmn = qmName(name);
  const forClaude = () => buildPrompt(qmn, qubitPlan(strategy, qmn), lens);
  const n = blocks.length, ticked = Object.values(done).filter(Boolean).length;
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal wide qm" role="dialog" aria-label="Build in Quantman" id="qm">
        <div className="modal-h"><h3>Build in Quantman · {name}</h3><span className="muted small">{ticked} of {n} steps done</span>
          <button type="button" className="primary sm" id="qm-claude" title="The steps with the rules and Quantman's screen guide — paste into Claude for Chrome or Claude desktop with Quantman open"
            onClick={() => { copyText(forClaude()); setCopied("claude"); }}>{copied === "claude" ? "Copied ✓" : "Copy for Claude"}</button>
          <button type="button" className="sm" id="qm-copy-all" onClick={() => { copyText(blocks.map(text).join("\n\n")); setCopied("all"); }}>{copied === "all" ? "Copied" : "Copy all"}</button>
          <button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          {noVol.length > 0 && <div className="err-box" role="alert" id="qm-novol">This quant will not trade in Quantman: {noVol.map(x => x.name).join(", ")} read{noVol.length === 1 ? "s" : ""} the
            index's own volume, and an index has none there. Use <b>Copy and edit</b> and run the copy: it reads the future instead.</div>}
          <div className={`qm-ai ${QM_GUIDE.learned ? "" : "new"}`} id="qm-ai">
            <span><b>Let Claude enter it:</b> open Qubit's new run page, press <b>Copy for Claude</b> and paste into Claude for Chrome or Claude desktop.
              It only fills the form — never deploys or trades, and presses Submit (5 credits) only if you change the prompt's last line to
              "SUBMIT: yes" — and stops to ask when something does not match.{" "}
              <span id="qm-guide-on">Screen guide v{QM_GUIDE.version}, {QM_GUIDE.learned}.</span></span></div>
          <p className="muted small">Add them in this order — each item above the ones that read it. Every name is written the way Quantman keeps it (letters, digits,
            spaces), so the Math steps and conditions find it. A Math item is split into one step per sign; the last step keeps the item's name. Use the copy icon
            beside each value; tick a step when it is in Quantman.</p>
          <ol className="qm-steps" id="qm-steps">{blocks.map((b, k) => <li key={k} className={done[k] ? "qm-done" : ""} data-step={k}>
            <div className="qm-h"><label className="chk"><input type="checkbox" checked={!!done[k]} onChange={e => setDone({ ...done, [k]: e.target.checked })}/>
              <b>{k + 1} · {b.title}</b></label>
              <button type="button" className="ghost sm" onClick={() => { copyText(text(b)); setCopied(`b${k}`); }}>{copied === `b${k}` ? "Copied" : "Copy step"}</button></div>
            <div className="qm-lines">{b.lines.map(([l, v], j) => <div key={j} className="qm-l"><span className="qm-k">{l}</span>
              <span className="qm-vs">{(Array.isArray(v) ? v : [v]).map((p, q) => <Val key={q} v={p} k={`${k}.${j}.${q}`} copied={copied} setCopied={setCopied}/>)}</span></div>)}</div>
            {b.note && <small className="muted">{b.note}</small>}</li>)}</ol>
        </div>
      </div>
    </div>);
}
