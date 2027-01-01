// The quant builder (owner 2026-11-21: "user friendly like the page I shared, not numbers or structure code") — laid out like the owner's
// reference: duration, name, folder and instrument on top; indicators added through a pop-up; cases with Entry When / Exit When rows and
// their legs; the trading window and slippage. It produces the strategy the engine checks (backend app/engine/strategy.py) — the server
// has the last word. Run makes a new quant (one quant = one id = one result); Copy and edit (?from=<id>) starts from another quant.
// Owner 2026-11-22: the expiry choices, the ITM / OTM steps and the dates come from the stored data only; an indicator can run on an
// option contract itself (the day's contract, chosen at 09:15), and a leg can trade exactly that contract.
import React, { useContext, useEffect, useState } from "react";
import { api, copyText, Pick, quantText, readQuantText } from "./ui.jsx";
import { go } from "./app.jsx";
import { QuantmanBadge } from "./quantman.jsx";
import { TemplateCard, SuggestPop, addBlock, agentTabOwned, agentTabRid, claimAgentTab } from "./tpl.jsx";

// a pair quant (owner 2026-11-25, "BN 3N - 1 live": BANKNIFTY traded, NIFTY read): every script with data and the quant's own index, for
// the indicator's and the leg's script choice
const PairCtx = React.createContext({ all: {}, index: "" });
const MAIN = ["NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY", "BANKEX"];
// round 58 (owner 2026-11-28: "the commodities … a commodity quant picks only commodities for the other script"): each market's hours,
// from the data (/api/bt/info: data[idx].market) — NSE / BSE 09:15 – 15:30, MCX (commodities) 09:00 – 23:55, both sessions
export const SES = {
  nse: { open: "09:15", next: "09:16", close: "15:30", last: "15:29", lastEntry: "15:28", start: "09:20", end: "15:15", line: "Spot (index)" },
  mcx: { open: "09:00", next: "09:01", close: "23:55", last: "23:54", lastEntry: "23:53", start: "09:05", end: "23:15", line: "Price line (near future)" },
  // Delta Exchange (owner 2027-01-01): open day and night, every day; its day runs 17:30 → 17:30, when the daily options expire
  delta: { open: "17:30", next: "17:31", close: "17:30", last: "17:29", lastEntry: "17:24", start: "17:30", end: "17:25", line: "Spot (index price)" },
};
// the tab a market's quants live in, and the groups of the Delta scripts (never mixed with the MCX commodities — owner)
export const MKT_TAB = { nse: "/quants", mcx: "/commodity", delta: "/delta" };
export const DELTA_SUB = [["crypto", "Crypto"], ["us", "US stocks"], ["metal", "Metals & oil"]];
export const isDelta = idx => /^[A-Z0-9]{2,20}USD$/.test(idx || "");
export const mktName = x => x.delta ? "delta" : x.commodity ? "mcx" : "nse";
// (MCX's commodities — for a page that has only a quant's instrument name; the data's own market wins where it is known)
export const COMMODITY_HINT = new Set(["GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM", "NATURALGAS", "NATGASMINI", "COPPER", "ZINC", "ZINCMINI",
  "ALUMINIUM", "ALUMINI", "LEAD", "LEADMINI", "NICKEL", "SILVERMIC", "SILVER100", "GOLDPETAL", "GOLDGUINEA", "GOLDTEN", "MENTHAOIL", "COTTON", "COTTONOIL",
  "CARDAMOM", "KAPAS", "STEELREBAR", "SUNOIL", "ELECDMBL"]);
export const mktOf = (all, idx) => ((all || {})[idx] || {}).market || (COMMODITY_HINT.has(idx) ? "mcx" : isDelta(idx) ? "delta" : "nse");
// an index has no volume of its own (owner 2026-12-31, Q1888): VWAP, MFI and OBV on it read the future — the server does the same (engine/volsrc.py)
export const VOL_T = ["vwap", "mfi", "obv"];
// not in Quantman's list: no longer offered for a new indicator (2026-12-31; a quant that has one keeps it)
export const NOT_QM = ["momentum", "obv"];
export const noVol = (all, idx) => { const d = (all || {})[idx]; return d && "index" in d ? !!d.index : INDEX_HINT.has(idx); };
export const INDEX_HINT = new Set(["NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "BANKEX"]);
export const onFuture = (s, all) => {
  const bad = x => VOL_T.includes(x.type) && (x.source || "spot") === "spot" && noVol(all, x.script || s.index);
  return (s.indicators || []).some(bad) ? { ...s, indicators: s.indicators.map(x => bad(x) ? { ...x, source: "fut" } : x) } : s;
};
export const sesOf = (all, idx) => SES[mktOf(all, idx)] || SES.nse;
const scriptList = pc => [pc.index, ...MAIN.filter(k => k !== pc.index && pc.all[k]), ...Object.keys(pc.all).filter(k => k !== pc.index && !MAIN.includes(k)).sort()]
  .filter(k => mktOf(pc.all, k) === mktOf(pc.all, pc.index));       // a pair reads only scripts of its own market

// type → [name, group, {setting: label}] (owner 2026-11-24: "the indicator count is very less — ADX, Half Trend, Chandelier exit …"; the
// owner's own list: CPR day / week with categories, Keltner, Aroon, Fisher, Ichimoku, Last N candles, candle at a time, yesterday, Math,
// Previous value). "math" and "prev" are built from the items above them (engine/strategy.py).
// owner 2026-12-01: the same field names as Quantman ("keep all the indicators same")
export const KINDS = {
  candle: ["Candle (current or previous)", "Price", { shift: "Candles back (0 = current)" }],
  lastn: ["Last N candles", "Price", { period: "No of candles" }],
  yesterday: ["Yesterday's candle", "Price", { days: "Days back (1 = yesterday; Quantman has yesterday only)" }],
  candle_at: ["Candle at a time", "Price", { start: "From", end: "To (not included)" }],
  dte: ["Days to expiry", "Price", { expiry: "Expiry" }],                    // owner 2026-12-20: trading days to that expiry, 0 on the expiry day
  vwap: ["VWAP", "Price", { price: "Price" }],
  sma: ["Simple moving average", "Moving averages", { period: "No of candles" }],
  ema: ["Exponential moving average", "Moving averages", { period: "No of candles" }],
  wma: ["Weighted moving average", "Moving averages", { period: "No of candles" }],
  hma: ["Hull moving average", "Moving averages", { period: "No of candles" }],
  supertrend: ["Super Trend", "Trend", { period: "No of candles", multiplier: "Multiplier" }],
  halftrend: ["Half Trend", "Trend", { amplitude: "Amplitude", deviation: "Channel deviation" }],
  chandelier: ["Chandelier exit", "Trend", { period: "ATR period", multiplier: "ATR multiplier", use_close: "Use close price" }],
  psar: ["Parabolic SAR", "Trend", { start: "Start", increment: "Increment", maximum: "Maximum" }],
  adx: ["Average directional index (ADX)", "Trend", { di_length: "DI length", adx_smoothing: "ADX smoothing" }],
  aroon: ["Aroon", "Trend", { period: "No of candles" }],
  ichimoku: ["Ichimoku cloud", "Trend", { conversion: "Conversion period", base: "Base period", span: "Span period", displacement: "Displacement" }],
  macd: ["MACD", "Trend", { fast: "Fast period", slow: "Slow period", signal: "Signal period" }],
  rsi: ["Relative strength index (RSI)", "Momentum", { period: "No of candles" }],
  // owner 2026-11-29: the same fields as Quantman — No of candles and Signal period (%K is not smoothed: smoothing stays 1)
  stochastic: ["Stochastic Oscillator", "Momentum", { k_period: "No of candles", d_period: "Signal period" }],
  stoch_rsi: ["Stochastic RSI", "Momentum", { rsi_period: "RSI period", stoch_period: "Stochastic period", k_smooth: "K period", d_period: "D period" }],
  cci: ["Commodity channel index (CCI)", "Momentum", { period: "No of candles" }],
  williams_r: ["Williams %R", "Momentum", { period: "No of candles" }],
  fisher: ["Fisher transform", "Momentum", { period: "No of candles" }],
  roc: ["Rate of change (%)", "Momentum", { period: "Period" }],
  momentum: ["Momentum", "Momentum", { period: "Period" }],
  tii: ["Trend intensity index (TII)", "Momentum", { major: "Major length", minor: "Minor length" }],
  atr: ["Average true range (ATR)", "Volatility", { period: "No of candles", smoothing: "Smoothing" }],
  bollinger: ["Bollinger bands", "Volatility", { period: "No of candles", deviation: "Multiplier" }],
  keltner: ["Keltner channel", "Volatility", { length: "Length", multiplier: "Multiplier", atr_length: "ATR length" }],
  donchian: ["Donchian channel", "Volatility", { period: "Length", lag: "Lag (leave out the current candle)" }],
  mrc: ["Mean reversion channel (MRC)", "Volatility", { period: "Period", filter: "Filter", inner: "Inner multiplier", outer: "Outer multiplier" }],
  cpr: ["Central pivot range (CPR)", "Levels", { basis: "Time frame", category: "Category", narrow: "Narrow range", wide: "Wide range" }],
  mfi: ["Money flow index (MFI)", "Volume", { period: "Period" }],
  obv: ["On-balance volume (OBV)", "Volume", {}],
  math: ["Math", "Built from the items above", {}],
  prev: ["Previous value", "Built from the items above", {}],
  signal: ["Signal (a named condition, true / false)", "Built from the items above", {}],
};
const GROUPS = [...new Set(Object.values(KINDS).map(k => k[1]))];
export const DERIVED = ["math", "prev", "signal"], DAILY = ["cpr", "yesterday", "candle_at", "dte"];
export const CHOICE_L = { current_week: "Current week", next_week: "Next week", current_month: "Current month", next_month: "Next month", rma: "RMA (Wilder)", day: "Day", week: "Week", month: "Month", classic: "Traditional", fibonacci: "Fibonacci", camarilla: "Camarilla", woodie: "Woodie",
  typical: "Typical (H + L + C) / 3", close: "Close", hl2: "(H + L) / 2", ohlc4: "(O + H + L + C) / 4", wilder: "Wilder (RMA)", sma: "Simple moving average",
  ema: "Exponential moving average", yes: "Yes", no: "No" };
export const OUTS = { mean: "Mean", wide: "Is wide", narrow: "Is narrow", value: "", direction: "Direction (1 up, -1 down)", macd: "MACD line", signal: "Signal line", histogram: "Histogram", upper: "Upper", middle: "Middle",
  lower: "Lower", pivot: "Pivot", bc: "BC", tc: "TC", r1: "R1", r2: "R2", r3: "R3", r4: "R4", s1: "S1", s2: "S2", s3: "S3", s4: "S4", width: "Width %",
  range: "Range (1 narrow, 2 moderate, 3 wide)", open: "Open", high: "High", low: "Low", close: "Close", volume: "Volume", oi: "Open interest", adx: "ADX",
  plus_di: "+DI", minus_di: "−DI", up: "Up", down: "Down", oscillator: "Oscillator", fisher: "Fisher", trigger: "Trigger", conversion: "Conversion line",
  base: "Base line", span_a: "Cloud span A (now)", span_b: "Cloud span B (now)", lead_a: "Span A ahead", lead_b: "Span B ahead", long_stop: "Long stop",
  short_stop: "Short stop", k: "%K", d: "%D" };
export const SIGN = { "+": "+", "-": "−", "*": "×", "/": "÷" };
const outsOf = (x, cat) => (cat[x.type] || { outputs: ["value"] }).outputs;
// a leg's own numbers (owner 2026-11-24 — the Tradetron list), for Exit when and the adjustments
const LEG_F = [["profit_pct", "Profit %"], ["loss_pct", "Loss %"], ["profit_amount", "Profit ₹"], ["loss_amount", "Loss ₹"], ["profit_pts", "Profit points"],
  ["loss_pts", "Loss points"], ["ltp", "Last traded price"], ["entry_price", "Entry price"], ["exit_price", "Exit price"], ["entry_time", "Entry time"],
  ["exit_time", "Exit time"], ["since_entry", "Minutes since entry"], ["since_exit", "Minutes since exit"], ["entered", "Already entered (1 / 0)"],
  ["exited", "Already exited (1 / 0)"], ["exited_profit", "Exited in profit (1 / 0)"], ["exited_loss", "Exited in loss (1 / 0)"],
  ["moved_to_cost", "Stop moved to cost (1 / 0)"], ["sl_trails", "Number of stop loss trails"]];
export const LEG_FT = Object.fromEntries(LEG_F);
export const legDesc = l => !l ? "?" : `${l.action === "sell" ? "Sell" : "Buy"}${l.script ? ` ${l.script}` : ""} ${l.segment === "future" ? "future" : `${l.cp} ${STRIKE_TXT(l.strike)}`}`;
// every leg of a case with its number: its own legs 1 … n, then the legs its adjustments open, in order (the engine numbers them so)
export const caseLegs = c => {
  const out = c.legs.map((l, i) => ({ no: i + 1, desc: legDesc(l) }));
  let n = c.legs.length;
  (c.adjustments || []).forEach(a => (a.actions || []).forEach(x => { if (x.do === "open") out.push({ no: ++n, desc: `${legDesc(x.leg)} (${a.name || "adjustment"})` }); }));
  return out;
};
export const opText = (o, inds) => !o ? "?" : "leg" in o ? `Leg ${o.leg} · ${LEG_FT[o.field] || o.field}` : "num" in o ? String(o.num) : "time" in o ? o.time : "clock" in o ? "time of day"
  : (() => { const x = inds.find(i => i.id === o.ind); return `${x ? x.name || x.id : o.ind}${OUTS[o.out] ? ` · ${OUTS[o.out]}` : ""}`; })();
// a Math item's formula as parts (values, signs, brackets); the first version kept one left · sign · right
export const exprOf = x => x.expr || (x.left ? [x.left, { op: x.op }, x.right] : []);
export const fxText = (e, inds) => e.map(t => "op" in t ? SIGN[t.op] : "paren" in t ? t.paren : opText(t, inds)).join(" ").replace(/\( /g, "(").replace(/ \)/g, ")");
const refsOf = x => x.type === "math" ? exprOf(x).filter(o => o && o.ind).map(o => o.ind) : x.type === "prev" ? [x.of]
  : x.type === "signal" ? ((x.cond || {}).terms || []).flatMap(t => [t.left, t.right]).filter(o => o && o.ind).map(o => o.ind) : [];
// the indicators the quant reads — in a condition (entry, exit, adjustments), as a leg's strike ("Same as"), or through a Math / Previous
// value / Signal that is itself read (the same rule as the engine's auto.used_ids)
export function usedIds(s) {
  const used = new Set(), add = o => o && o.ind && used.add(o.ind);
  for (const c of s.cases) {
    for (const cd of [c.entry, c.exit, ...(c.adjustments || []).map(a => a.when)]) for (const t of (cd && cd.terms) || []) { add(t.left); add(t.right); }
    for (const l of [...c.legs, ...(c.adjustments || []).flatMap(a => (a.actions || []).filter(x => x.do === "open").map(x => x.leg))])
      if (l && l.strike && l.strike.by === "ind" && l.strike.ind) used.add(l.strike.ind);
  }
  const by = Object.fromEntries(s.indicators.map(x => [x.id, x])), todo = [...used];
  while (todo.length) { const x = by[todo.pop()]; if (!x) continue; for (const r of refsOf(x)) if (r && !used.has(r)) { used.add(r); todo.push(r); } }
  return used;
}
// what a condition or a formula can read: every output of the items, the time of day, a number, a time — for the search pickers
const valueOpts = (inds, cat, right, legs) => [
  ...(legs || []).flatMap(l => LEG_F.map(([f, t]) => ({ v: `leg|${l.no}|${f}`, label: `Leg ${l.no} · ${t}`, group: `Leg ${l.no} · ${l.desc}` }))),
  ...inds.flatMap(i => { const outs = outsOf(i, cat), many = outs.length > 1 || !!OUTS[outs[0]];
    return outs.map(o => ({ v: `ind|${i.id}|${o}`, label: many && OUTS[o] ? `${i.name || i.id} · ${OUTS[o]}` : (i.name || i.id),
                            group: DERIVED.includes(i.type) ? "Math & previous values" : "Indicators" })); }),
  { v: "clock", label: "Time of day", group: "Other" }, ...(right ? [{ v: "num", label: "Number…", group: "Other" }, { v: "time", label: "Time…", group: "Other" }] : [])];
export const TF = [[1, "1 minute"], [3, "3 minutes"], [5, "5 minutes"], [10, "10 minutes"], [15, "15 minutes"], [30, "30 minutes"], [45, "45 minutes"], [60, "1 hour"]];
export const OPS = [["above", "Is above"], ["below", "Is below"], ["crosses_above", "Crosses above"], ["crosses_below", "Crosses below"], ["at_or_above", "Is at or above"],
  ["at_or_below", "Is at or below"], ["equal", "Is equal to"], ["is_true", "Is true"], ["is_false", "Is false"]];
export const UNARY = ["is_true", "is_false"];                     // a true / false value (a Signal, CPR is wide): nothing on the right
const cmpTxt = op => (OPS.find(o => o[0] === op) || [0, op])[1];
// a condition in words, read left to right (as the engine and Quantman read it)
export const condText = (c, inds) => !c || !(c.terms || []).length ? "—" : c.terms.map((t, i) =>
  `${i ? ` ${c.joins[i - 1]} ` : ""}${opText(t.left, inds)} ${cmpTxt(t.op).toLowerCase()}${UNARY.includes(t.op) ? "" : ` ${opText(t.right, inds)}`}`).join("");
const EXP = [["current_week", "Current week"], ["next_week", "Next week"], ["current_month", "Current month"], ["next_month", "Next month"]];
const UNITS = [["pct", "%"], ["pts", "Pts"], ["rs", "₹"]];
// the trading days of history an indicator needs before the first trade — the same rule as the engine (indicators.warmup_days); back =
// the most candles back a Previous value reads of it
const warmBars = (x, cat) => { const p = { ...((cat[x.type] || {}).params || {}), ...(x.params || {}) }, n = +p.period || 0, g = k => +p[k] || 0;
  return ({ rsi: 5 * n, atr: 5 * n, supertrend: 5 * n, ema: 3 * n, macd: 3 * (+p.slow || 26) + 3 * (+p.signal || 9), sma: n, wma: n,
            hma: n + Math.floor(Math.sqrt(Math.max(n, 1))), bollinger: n, cci: n, donchian: n + 1, candle: g("shift") + 1, lastn: n + 1,
            adx: 5 * (g("di_length") + g("adx_smoothing")), aroon: n + 1, williams_r: n, fisher: n + 20, keltner: Math.max(3 * g("length"), 5 * g("atr_length")),
            ichimoku: g("span") + g("displacement"), halftrend: 500, chandelier: 5 * n, psar: 50, stochastic: g("k_period") + g("k_smooth") + g("d_period"),
            stoch_rsi: 5 * g("rsi_period") + g("stoch_period") + g("k_smooth") + g("d_period"), roc: n + 1, momentum: n + 1, mfi: n + 1,
            mrc: p.filter === "sma" ? n : 5 * n, tii: g("major") + g("minor"), cpr: ({ week: 9, month: 44 }[p.basis] || 0) * 375, yesterday: (Math.max(1, g("days")) - 1) * 375 }[x.type] || 0) + (x.chart === "heikin_ashi" ? 10 : 0); };
const warmDays = (x, cat, back = 0) => DERIVED.includes(x.type) ? 0
  : Math.ceil((warmBars(x, cat) + back) / Math.ceil(375 / (DAILY.includes(x.type) ? 1 : +x.tf || 1))) + 1;
const slug = s => (s.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "ind").replace(/^(\d)/, "i$1").slice(0, 38);

// what a leg can trade = what is in the data of the index (owner 2026-11-21: "what data I have, only show them in the leg"): an expiry
// choice is offered when it exists on at least 90% of the days that have options (the blocks' summary)
const kindOk = (d, k) => !!d && (d.kinds ? !!d.kinds[k] && d.kinds[k].days > 0 && d.kinds[k].days >= 0.9 * Math.max(1, d.with_options)
  : k.endsWith("week") ? d.weekly > 0 : d.monthly > 0);
const avail = d => ({ option: EXP.some(([k]) => kindOk(d, k)), future: !!d && d.with_futures > 0, weekly: kindOk(d, "current_week"), monthly: kindOk(d, "current_month"),
  kind: k => kindOk(d, k), some: k => !!d && !!d.kinds && !!d.kinds[k] && d.kinds[k].days > 0, maxN: Math.min(20, (d && d.width) || 20) });
// an expiry stored on part of the days only (owner 2026-11-24: "I can't see the monthly expiry"): offered, saying on how many days — a
// near-contract-only weekly load keeps a monthly contract for its last week; the admin's monthly load adds its earlier weeks
const kindTxt = (d, k) => { const a = avail(d); if (a.kind(k)) return ""; if (!a.some(k)) return " (no data)";
  return ` (stored on ${d.kinds[k].days.toLocaleString("en-IN")} of ${d.with_options.toLocaleString("en-IN")} days)`; };
// the dates a quant can use: the index's stored days, narrowed to the days its option choices (legs and option indicators) exist
const usedKinds = s => {
  const k = new Set();
  s.cases.forEach(c => c.legs.forEach(l => { if (l.segment !== "option") return;
    k.add(l.strike && l.strike.by === "ind" ? ((s.indicators.find(x => x.id === l.strike.ind) || {}).option || {}).expiry : l.expiry); }));
  s.indicators.forEach(x => x.source === "opt" && x.option && k.add(x.option.expiry));
  k.delete(undefined);
  return [...k];
};
// the warm-up the quant's indicators need: [trading days, by which indicator, its candle minutes] — the engine's rule (strategy.normalize)
const warmOf = (s, cat) => {
  const back = id => Math.max(0, ...s.indicators.filter(p => p.type === "prev" && p.of === id).map(p => +p.n || 0));
  return s.indicators.reduce((a, x) => { const d = warmDays(x, cat, back(x.id)); return d > a[0] ? [d, x.name || x.id, DAILY.includes(x.type) ? 1 : x.tf] : a; }, [1, "", 1]);
};
// the dates a quant may use (owner 2026-11-24: "never outside the data I have, and always keep a buffer for the indicators"): the stored
// days of what it trades, starting only once the indicators' warm-up days are behind — the server checks the same (main.date_window)
let ALL = {};                                     // every script's data (bt/info) — an indicator on another script narrows the dates too
const span = (d, s, cat) => {
  if (!d) return null;
  let lo = d.first, hi = d.last;
  for (const k of usedKinds(s)) { const r = d.kinds && d.kinds[k]; if (r && r.first) { if (r.first > lo) lo = r.first; if (r.last < hi) hi = r.last; } }
  const days = d.dates || [], data0 = lo;
  if (days.length && cat) { const i = days.findIndex(x => x >= lo), w = warmOf(s, cat)[0]; lo = days[Math.min((i < 0 ? days.length : i) + w, days.length - 1)]; }
  // 2026-12-16 (a second script): its data, from where it is complete (an index's futures: fut_first), with the same warm-up on its own days
  // — main.date_window checks the same
  const other = new Set((s.indicators || []).filter(x => x.script && x.script !== s.index && (x.source === "spot" || x.source === "fut")).map(x => `${x.script}|${x.source}`));
  for (const k of other) {
    const [sc, src] = k.split("|"), d2 = ALL[sc];
    if (!d2) continue;
    const f2 = src === "fut" ? (d2.fut_first || d2.first) : d2.first, l2 = src === "fut" ? (d2.fut_last || d2.last) : d2.last, ds = d2.dates || [];
    const j = ds.indexOf(f2), w = cat ? warmOf(s, cat)[0] : 0, st2 = j >= 0 ? ds[Math.min(j + w, ds.length - 1)] : f2;
    if (st2 > lo) lo = st2;
    if (l2 < hi) hi = l2;
  }
  return [lo, hi, data0];
};
const fit = (s, d, cat) => { const r = span(d, s, cat); if (!r) return s; const c = v => v < r[0] ? r[0] : v > r[1] ? r[1] : v; return { ...s, from: c(s.from), to: c(s.to) }; };
// a period preset (owner 2026-12-10: "the last 1 yr, 2 yr … 5 yr or the whole data — it must update based on the indicator calculation"): the
// last N years up to the newest stored day, never before the first day the quant's indicators and options allow (warm-up included)
const PERIODS = [[1, "1 yr"], [2, "2 yr"], [3, "3 yr"], [4, "4 yr"], [5, "5 yr"], ["all", "All data"]];
const withPeriod = (s, p, d, cat) => {
  const r = span(d, s, cat);
  if (!r || !p) return s;
  let from = r[0];
  if (p !== "all") { const t = new Date(r[1]); t.setFullYear(t.getFullYear() - p); const f = t.toISOString().slice(0, 10); if (f > from) from = f; }
  return { ...s, from, to: r[1] };
};
export const STRIKE_TXT = st => !st ? "ATM" : st.by === "atm" ? "ATM" : st.by === "premium" ? `premium ${{ nearest: "nearest", below: "at or below", above: "at or above" }[st.side]} ₹${st.premium}` : `${st.by.toUpperCase()} ${st.n}`;
export const EXP_TXT = Object.fromEntries([["current_week", "Current week"], ["next_week", "Next week"], ["current_month", "Current month"], ["next_month", "Next month"]]);
const newLeg = (d, opt = false) => {
  const a = avail(d);
  if ((!a.option || (d && d.market === "delta" && !opt)) && a.future) return { segment: "future", expiry: "current_month", lots: 1, action: "buy", sl: { unit: "pct", value: 1 }, tp: { unit: "pct", value: 2 } };
  return { segment: "option", expiry: a.weekly || !a.monthly ? "current_week" : "current_month", cp: "CE", strike: { by: "atm" }, lots: 1, action: "buy",
           sl: { unit: "pct", value: 20 }, tp: { unit: "pct", value: 40 } };
};
// a Delta quant starts on the perpetual (the price it trades, with volume), not on the index price
const starter = (idx, from, to, d, ses = SES.nse, src = ses === SES.delta ? "fut" : "spot") => ({
  index: idx, from, to,
  indicators: [{ id: "RSI_14", name: "RSI 14", type: "rsi", source: src, tf: 5, chart: "candle", params: { period: 14 } },
               { id: "Candle_1m", name: "Candle 1m", type: "candle", source: src, tf: 1, chart: "candle", params: { shift: 0 } }],
  cases: [{ name: "Case 1", entry: { terms: [{ left: { ind: "RSI_14", out: "value" }, op: "crosses_above", right: { num: 60 } }], joins: [] },
            exit: { terms: [{ left: { ind: "RSI_14", out: "value" }, op: "below", right: { num: 45 } }], joins: [] }, legs: [newLeg(d)] }],
  options: { start: ses.start, end: ses.end, max_trades_per_day: 3, slippage_pct: 0 },
});

// ── pickers ──
function opKey(o) {
  if (!o) return "";
  if ("leg" in o) return `leg|${o.leg}|${o.field}`;
  if ("ind" in o) return `ind|${o.ind}|${o.out || "value"}`;
  if ("clock" in o) return "clock";
  if ("time" in o) return "time";
  return "num";
}
// owner 2026-11-28: "if it is Time of day, automatically bring the time and only allow the time to enter" — the right side of a Time of day
// condition is a time box only (09:15 – 15:30); a fixed time is offered nowhere else (against an indicator or a number it means nothing)
export const TIME_DEF = "15:15";
function Operand({ value, onChange, inds, cat, side, legs, timeOnly }) {
  const k = opKey(value);
  const pcx = useContext(PairCtx), ses = sesOf(pcx && pcx.all, pcx && pcx.index);
  if (timeOnly)
    return (
      <span className="opnd">
        <input type="time" className={`op-time${value && "time" in value ? "" : " need"}`} {...(ses === SES.delta ? {} : { min: ses.open, max: ses.close })} required aria-label="Time"
          title="Time of day is compared with a time" value={(value && value.time) || ""} onChange={e => e.target.value && onChange({ time: e.target.value })}/>
      </span>);
  const set = v => {
    if (v.startsWith("leg|")) { const [, n, f] = v.split("|"); onChange({ leg: +n, field: f }); return; }
    if (v === "num") onChange({ num: 0 });
    else if (v === "time") onChange({ time: "15:15" });
    else if (v === "clock") onChange({ clock: "now" });
    else { const [, id, out] = v.split("|"); onChange({ ind: id, out }); }
  };
  return (
    <span className="opnd">
      <Pick value={k} options={valueOpts(inds, cat, side === "right", legs).filter(o => o.v !== "time" || k === "time")} onChange={set} label={side === "left" ? "Value" : "Compare with"}/>
      {k === "num" && <input type="number" step="any" value={value.num} onChange={e => onChange({ num: e.target.value === "" ? "" : +e.target.value })} style={{ width: 90 }}/>}
      {k === "time" && <input type="time" value={value.time} onChange={e => onChange({ time: e.target.value })} style={{ width: 110 }}/>}
    </span>);
}

// a new left side: Time of day → the right side becomes a time (kept if it already is one); away from Time of day → a fixed time becomes a number
const withLeft = (t, v) => {
  const r = t.right || {};
  if ("clock" in v) return { ...t, left: v, right: "time" in r ? r : { time: TIME_DEF } };
  return { ...t, left: v, right: "time" in r && t.left && "clock" in t.left ? { num: 0 } : t.right };
};

// copy / paste conditions (owner 2026-12-20: "copy the conditions from one quant and paste into another along with the indicators … from any
// condition place to any place … never the legs"): the clipboard (localStorage, so another quant's builder reads it) holds the terms, their
// joins and every indicator they read (Math / Previous value / Signal items and what those read). Pasting adds the terms (AND) and the
// indicators the quant lacks — one with the same settings is reused, a clash of ids gets a new id. Terms reading a leg go only where legs can.
const CLIP = "lens_cond_clip";
const opIds = (o, out) => { if (!o || typeof o !== "object") return; if (o.ind) out.add(o.ind); if (o.cond) (o.cond.terms || []).forEach(t => { opIds(t.left, out); opIds(t.right, out); });
  if (Array.isArray(o.math)) o.math.forEach(x => opIds(x, out)); };
function copyCond(c, inds) {
  const ids = new Set(); c.terms.forEach(t => { opIds(t.left, ids); opIds(t.right, ids); });
  const by = Object.fromEntries(inds.map(x => [x.id, x])), todo = [...ids];
  while (todo.length) { const x = by[todo.pop()]; if (!x) continue; for (const r of refsOf(x)) if (r && !ids.has(r)) { ids.add(r); todo.push(r); } }
  try { localStorage.setItem(CLIP, JSON.stringify({ terms: c.terms, joins: c.joins, inds: inds.filter(x => ids.has(x.id)) })); } catch (e) { return 0; }
  return c.terms.length;
}
const readClip = () => { try { return JSON.parse(localStorage.getItem(CLIP) || "null"); } catch (e) { return null; } };
const readsLeg = t => [t.left, t.right].some(o => o && typeof o === "object" && "leg" in o);
export function mergeClip(have, clip, legsOk) {
  const sig = x => JSON.stringify({ ...x, id: undefined, name: undefined }), map = {}, out = [...have], ids = new Set(have.map(x => x.id));
  const fix = o => JSON.parse(JSON.stringify(o), (k, v) => ((k === "ind" || k === "of") && typeof v === "string" && map[v] ? map[v] : v));
  for (const x0 of clip.inds || []) {
    const x = fix(x0), same = have.find(h => sig(h) === sig(x));
    if (same) { map[x0.id] = same.id; continue; }
    let id = x0.id, n = 2; while (ids.has(id)) id = `${x0.id}_${n++}`;
    ids.add(id); map[x0.id] = id; out.push({ ...x, id });
  }
  const kept = clip.terms.map((tm, i) => [i ? clip.joins[i - 1] : null, fix(tm)]).filter(([, tm]) => legsOk || !readsLeg(tm));
  return { inds: out, terms: kept.map(k => k[1]), joins: kept.slice(1).map(k => k[0] || "AND"), dropped: clip.terms.length - kept.length };
}
export const addTerms = (c, terms, joins) => { const b = c || { terms: [], joins: [] };
  return { terms: [...b.terms, ...terms], joins: b.terms.length && terms.length ? [...b.joins, "AND", ...joins] : b.terms.length ? b.joins : joins }; };

function Conditions({ title, cond, onChange, inds, cat, optional, legs, kind, onSuggest, sgId, onPaste }) {
  const [cp, setCp] = useState("");
  const c = cond || { terms: [], joins: [] };
  const upd = (terms, joins) => onChange(terms.length ? { terms, joins } : (optional ? null : { terms, joins }));
  const setTerm = (i, t) => upd(c.terms.map((x, k) => k === i ? t : x), c.joins);
  const first = inds[0];
  const add = () => upd([...c.terms, { left: first ? { ind: first.id, out: ((cat[first.type] || {}).outputs || ["value"])[0] } : { clock: "now" }, op: "above", right: first ? { num: 0 } : { time: TIME_DEF } }],
    c.terms.length ? [...c.joins, "AND"] : c.joins);
  const del = i => upd(c.terms.filter((_, k) => k !== i), c.joins.filter((_, k) => k !== (i ? i - 1 : 0)));
  const cmp = op => (OPS.find(o => o[0] === op) || [0, op])[1];
  return (
    <div className={`cond ${kind || (title.startsWith("Exit") ? "exit" : "entry")}`}>
      <div className="cond-h"><b>{title}</b>{optional && <small className="muted">optional · closes every leg at the next minute</small>}
        <span className="row" style={{ gap: 6, marginLeft: "auto" }}>{cp && <small className="muted">{cp}</small>}
          <button type="button" className="ghost sm cond-copy" disabled={!c.terms.length} title="Copy these conditions (and the indicators they read) — paste into any condition box, in this quant or another"
            onClick={() => setCp(copyCond(c, inds) ? `Copied ${c.terms.length}` : "Could not copy")}>Copy</button>
          <button type="button" className="ghost sm cond-paste" title="Add the copied conditions here (with AND); missing indicators are added"
            onClick={() => { const clip = readClip(); if (!clip || !clip.terms || !clip.terms.length) { setCp("Nothing copied yet"); return; }
              if (onPaste) { const n = onPaste(clip, !!legs); setCp(n ? `Pasted ${n}` : "Nothing pasted"); return; }
              const have = new Set(inds.map(x => x.id)), need = new Set(); clip.terms.forEach(tm => { opIds(tm.left, need); opIds(tm.right, need); });
              if ([...need].some(x => !have.has(x))) { setCp("Here only the items above can be read — paste into an Entry / Exit / Adjust box"); return; }
              const ok = clip.terms.map((tm, i) => [i ? clip.joins[i - 1] : null, tm]).filter(([, tm]) => legs || !readsLeg(tm));
              upd(addTerms(c, ok.map(k => k[1]), ok.slice(1).map(k => k[0] || "AND")).terms, addTerms(c, ok.map(k => k[1]), ok.slice(1).map(k => k[0] || "AND")).joins);
              setCp(`Pasted ${ok.length}`); }}>Paste</button></span></div>
      {c.terms.length > 0 && <div className="cond-say" aria-label={`${title} in words`}>{c.terms.map((t, i) => <React.Fragment key={i}>
        {i > 0 && <span className="j">{c.joins[i - 1]}</span>}<span className="w">{opText(t.left, inds)}</span><u>{cmp(t.op).toLowerCase()}</u>{!UNARY.includes(t.op) && <span className="w">{opText(t.right, inds)}</span>}
      </React.Fragment>)}</div>}
      {c.joins.includes("AND") && c.joins.includes("OR") && <small className="muted cond-order">Read left to right, as Quantman: A OR B AND C means (A OR B) AND C.</small>}
      {c.terms.map((t, i) => <React.Fragment key={i}>
        {i > 0 && <div className="join"><span className="seg">{["AND", "OR"].map(j => <button key={j} type="button" className={c.joins[i - 1] === j ? "on" : ""}
          onClick={() => upd(c.terms, c.joins.map((x, k) => k === i - 1 ? j : x))}>{j}</button>)}</span></div>}
        <div className="cond-row">
          <Operand value={t.left} onChange={v => setTerm(i, withLeft(t, v))} inds={inds} cat={cat} side="left" legs={legs}/>
          <select className="cmp" value={t.op} onChange={e => setTerm(i, { ...t, op: e.target.value })}>{OPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          {UNARY.includes(t.op) ? <span className="muted small">(true / false)</span>
            : <Operand value={t.right || { num: 0 }} onChange={v => setTerm(i, { ...t, right: v })} inds={inds} cat={cat} side="right" legs={legs} timeOnly={!!t.left && "clock" in t.left}/>}
          <button type="button" className="x" onClick={() => del(i)} aria-label="Remove this condition">×</button>
        </div>
      </React.Fragment>)}
      <div className="row" style={{ gap: 8 }}><button type="button" className="ghost sm" onClick={add}>+ Add condition</button>
        {onSuggest && <button type="button" className="ghost sm" id={sgId} onClick={onSuggest}
          title="Ideas measured next to the conditions you already have — none that repeats one of them">+ Add similar indicators</button>}</div>
    </div>);
}

// the option an indicator runs on: expiry (only those stored), CE / PE, and the strike — chosen each day at 09:15
function OptionPick({ o, data, onChange }) {
  const a = avail(data), st = o.strike || { by: "atm" };
  return (
    <div className="g2" id="ind-option">
      {data && data.market === "delta" ? <label className="fld">Expiry<span className="muted">The day's option, ends at 17:30</span></label> : <label className="fld">Expiry<select id="ind-exp" value={o.expiry} onChange={e => onChange({ ...o, expiry: e.target.value })}>
        {EXP.filter(([v]) => a.some(v) || v === o.expiry).map(([v, t]) => <option key={v} value={v}>{t}{kindTxt(data, v)}</option>)}</select></label>}
      <label className="fld">Type<span className="seg">{["CE", "PE"].map(c => <button key={c} type="button" className={o.cp === c ? "on" : ""} onClick={() => onChange({ ...o, cp: c })}>{c}</button>)}</span></label>
      <label className="fld" style={{ gridColumn: "1 / -1" }}>Strike<span className="opnd">
        <select id="ind-strike" value={st.by === "premium" ? "premium" : st.by} onChange={e => { const v = e.target.value;
          onChange({ ...o, strike: v === "premium" ? { by: "premium", side: "nearest", premium: 100 } : v === "atm" ? { by: "atm" } : { by: v, n: st.n || 1 } }); }}>
          <option value="atm">ATM</option><option value="itm">ITM</option><option value="otm">OTM</option><option value="premium">Premium nearest</option></select>
        {(st.by === "itm" || st.by === "otm") && <select id="ind-n" value={st.n} onChange={e => onChange({ ...o, strike: { ...st, n: +e.target.value } })}>
          {Array.from({ length: a.maxN }, (_, k) => k + 1).map(n => <option key={n} value={n}>{st.by.toUpperCase()} {n}</option>)}</select>}
        {st.by === "premium" && <input type="number" min="1" step="any" value={st.premium} style={{ width: 80 }} aria-label="Premium ₹" onChange={e => onChange({ ...o, strike: { ...st, premium: e.target.value === "" ? "" : +e.target.value } })}/>}
      </span></label>
    </div>);
}

// a formula (owner 2026-11-24: "a math indicator with several steps and brackets"): values from the items above, numbers, + − × ÷ and
// brackets, added left to right like a calculator; × and ÷ come before + and −, brackets first (engine/strategy.py _expr)
function fxState(e) {
  let depth = 0;
  for (const t of e) depth += "paren" in t ? (t.paren === "(" ? 1 : -1) : 0;
  const last = e[e.length - 1], wantValue = !last || "op" in last || (last.paren === "(");
  return { depth, wantValue, ok: e.length > 0 && !wantValue && depth === 0 };
}
function Formula({ expr, onChange, earlier, cat }) {
  const st = fxState(expr), add = t => onChange([...expr, t]);
  const setNum = (i, v) => onChange(expr.map((t, k) => k === i ? { num: v === "" ? "" : +v } : t));
  const pick = v => { if (v === "num") add({ num: 0 }); else if (v === "clock") add({ clock: "now" }); else { const [, id, out] = v.split("|"); add({ ind: id, out }); } };
  return (<div className="fld" id="ind-math" style={{ gridColumn: "1 / -1" }}>Formula
    <div className="fx" id="fx-parts">{expr.map((t, i) => "op" in t ? <span key={i} className="tk o">{SIGN[t.op]}</span>
      : "paren" in t ? <span key={i} className="tk p">{t.paren}</span>
      : "num" in t ? <input key={i} className="tk" type="number" step="any" value={t.num} aria-label="Number" onChange={e => setNum(i, e.target.value)}/>
      : <span key={i} className="tk v">{opText(t, earlier)}</span>)}
      {!expr.length && <span className="muted small">Add a value, a number or a bracket to start.</span>}</div>
    <div className="fx-keys" id="fx-keys">
      <Pick value="" options={valueOpts(earlier, cat, true).filter(o => o.v !== "time")} onChange={v => st.wantValue && pick(v)} placeholder="+ Value…" label="Add a value" id="fx-value"/>
      {[["(", { paren: "(" }, st.wantValue], [")", { paren: ")" }, !st.wantValue && st.depth > 0], ["+", { op: "+" }, !st.wantValue], ["−", { op: "-" }, !st.wantValue],
        ["×", { op: "*" }, !st.wantValue], ["÷", { op: "/" }, !st.wantValue]].map(([l, t, on]) =>
        <button key={l} type="button" className="ghost sm" disabled={!on} onClick={() => add(t)} aria-label={`Add ${l}`}>{l}</button>)}
      <button type="button" className="ghost sm" disabled={!expr.length} onClick={() => onChange(expr.slice(0, -1))} aria-label="Remove the last part">⌫</button>
      <button type="button" className="ghost sm" disabled={!expr.length} onClick={() => onChange([])}>Clear</button>
      <span className={`fx-ok ${st.ok ? "up" : "down"}`} id="fx-ok">{st.ok ? "✓ Complete" : !expr.length ? "" : st.wantValue ? "Add a value next" : `Close ${st.depth} bracket${st.depth > 1 ? "s" : ""}`}</span>
    </div>
    <p className="note" style={{ fontWeight: 400 }}>Uses the indicators and math items above this one. × and ÷ are worked out before + and −; brackets first — for example
      ( Range breakout · Open − Yesterday · Close ) ÷ Yesterday · Close × 100. A division by zero gives no value.</p>
  </div>);
}

// a Previous value: an indicator's output n candles back
function DerivedFields({ x, setX, earlier, cat }) {
  if (x.type === "signal") return <div id="ind-signal">
    <Conditions title="True when" kind="adj" cond={x.cond} inds={earlier} cat={cat} onChange={v => setX({ ...x, cond: v || { terms: [], joins: [] } })}/>
    <p className="note">A named condition built from the items above it — then "Signal Is true / Is false" in Entry when, Exit when or an adjustment (Quantman's Signal).</p></div>;
  if (x.type === "math") return <div className="g2"><Formula expr={exprOf(x)} onChange={e => { const { left, op, right, ...r } = x; setX({ ...r, expr: e }); }} earlier={earlier} cat={cat}/></div>;
  const reals = earlier.filter(i => !DERIVED.includes(i.type)), of = reals.find(i => i.id === x.of), outs = of ? outsOf(of, cat) : [];
  return (
    <div className="g2" id="ind-prev">
      {!reals.length ? <p className="note" style={{ gridColumn: "1 / -1" }}>Add an indicator above this one first.</p> : <>
        <label className="fld">Indicator<select id="ind-prev-of" value={x.of || ""} onChange={e => { const r = reals.find(i => i.id === e.target.value); setX({ ...x, of: r.id, out: outsOf(r, cat)[0] }); }}>
          {!of && <option value="">Choose…</option>}{reals.map(i => <option key={i.id} value={i.id}>{i.name || i.id}</option>)}</select></label>
        {outs.length > 1 && <label className="fld">Output<select value={x.out} onChange={e => setX({ ...x, out: e.target.value })}>{outs.map(o => <option key={o} value={o}>{OUTS[o] || o}</option>)}</select></label>}
        {/* owner 2026-12-20: Quantman's Previous value Period list is 1 – 5 — Lens offers the same (an older item at 6 – 10 shows its number until changed) */}
        <label className="fld">Candles back<select id="ind-prev-n" value={x.n} title="1 – 5 candles back (as Quantman)" onChange={e => setX({ ...x, n: +e.target.value })}>
          {[1, 2, 3, 4, 5].map(k => <option key={k} value={k}>{k}</option>)}
          {+x.n > 5 && <option value={x.n} disabled>{x.n} — Quantman goes to 5, choose 1 – 5</option>}</select></label>
        <p className="note" style={{ gridColumn: "1 / -1" }}>The value that many of its own candles back (1 = the candle before), for example RSI now − RSI one candle back.</p></>}
    </div>);
}

function IndicatorModal({ init, cat, onSave, onClose, taken, data, earlier, formulas, onAddMany }) {
  const pc = useContext(PairCtx), pses = sesOf(pc.all, pc.index);
  // owner 2026-11-29: hundreds of ready-made formulas (engine/formulas.py) — picking one adds its indicators and its Math item
  const [fx, setFx] = useState(null), [fxBusy, setFxBusy] = useState(false);
  const fxOf = fx && (formulas || []).find(f => f.key === fx);
  const [x, setX] = useState(init || { type: "rsi", name: "RSI 14", source: pses === SES.delta ? "fut" : "spot", tf: 5, chart: "candle", params: { ...cat.rsi.params } });
  const [err, setErr] = useState("");
  useEffect(() => setErr(""), [x]);                                       // a change clears the last message
  const a = avail(data);
  const firstKind = (EXP.find(([k]) => a.kind(k)) || ["current_week"])[0];
  const setSource = v => setX({ ...x, source: v, option: v === "opt" ? (x.option || { expiry: firstKind, cp: "CE", strike: { by: "atm" } }) : undefined });
  const nextName = base => { let k = 1; while (taken.includes(slug(`${base} ${k}`))) k++; return `${base} ${k}`; };
  const setType = t => {
    if (t.startsWith("fx:")) { setFx(t.slice(3)); return; }
    setFx(null);
    if (t === "math") { setX({ type: "math", name: nextName("Math"), expr: [] }); return; }
    if (t === "signal") { setX({ type: "signal", name: nextName("Signal"), cond: { terms: [], joins: [] } }); return; }
    if (t === "prev") { const f = earlier.filter(i => !DERIVED.includes(i.type)).slice(-1)[0];
      setX({ type: "prev", name: nextName("Previous"), of: f ? f.id : "", out: f ? outsOf(f, cat)[0] : "value", n: 1 }); return; }
    const was = DERIVED.includes(x.type) ? { chart: "candle" } : x;          // leaving Math / Previous value: none of its fields come along
    setX({ chart: "candle", ...was, type: t, params: { ...cat[t].params }, source: t === "vwap" || t === "mfi" || t === "obv" ? "fut" : (was.source || (pses === SES.delta ? "fut" : "spot")),
      tf: DAILY.includes(t) ? 1 : (was.tf || 5), name: `${KINDS[t][0].split(" (")[0]}${cat[t].params.period ? ` ${cat[t].params.period}` : ""}` });
  };
  const derived = DERIVED.includes(x.type), daily = DAILY.includes(x.type);
  const volFut = VOL_T.includes(x.type) && noVol(pc.all, x.script || pc.index);      // an index: its volume is the future's
  const save = async () => {
    if (fxOf) {
      setFxBusy(true);
      try { const r = await api("/api/bt/formula", { method: "POST", json: { key: fxOf.key, index: pc.index, taken } }); onAddMany(r.items); }
      catch (e) { setErr(e.message); } finally { setFxBusy(false); }
      return;
    }
    const id = slug(x.name || x.type);
    if (!x.name.trim()) { setErr("Give it a name"); return; }
    if (taken.includes(id)) { setErr("Another indicator already has this name"); return; }
    if (x.type === "prev" && !x.of) { setErr("Choose the indicator"); return; }
    if (x.type === "math" && !fxState(exprOf(x)).ok) { setErr("Finish the formula first (a value after every sign, every bracket closed)"); return; }
    if (x.type === "signal" && !((x.cond || {}).terms || []).length) { setErr("Add the signal's condition"); return; }
    const clean = derived ? (({ source, tf, chart, params, option, script, ...r }) => r)(x)
      : x.source === "opt" || !x.script || x.script === pc.index ? (({ script, ...r }) => r)(x) : x;
    if (volFut && clean.source === "spot") clean.source = "fut";
    onSave({ ...clean, id, name: x.name.trim() });
  };
  const setting = (p, l) => {
    const ch = ((cat[x.type] || {}).choices || {})[p];
    const upd = v => setX({ ...x, params: { ...x.params, [p]: v } });
    if (ch) return <label key={p} className="fld">{l}<select id={`ind-p-${p}`} value={x.params[p]} onChange={e => upd(e.target.value)}>{ch.map(v => <option key={v} value={v}>{CHOICE_L[v] || v}</option>)}</select></label>;
    if (x.type === "candle_at") return <label key={p} className="fld">{l}<input id={`ind-p-${p}`} type="time" {...(pses === SES.delta ? {} : { min: pses.open, max: pses.close })} value={x.params[p]} onChange={e => upd(e.target.value)}/></label>;
    return <label key={p} className="fld">{l}<input id={`ind-p-${p}`} type="number" step="any" min="0" value={x.params[p]} onChange={e => upd(e.target.value === "" ? "" : +e.target.value)}/></label>;
  };
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className={`modal${x.type === "math" ? " mid" : ""}`} role="dialog" aria-label="Indicator" id="ind-modal">
        <div className="modal-h"><h3>{init ? "Edit indicator" : "Add indicator"}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <div className="g2">
            <label className="fld">Indicator type<Pick id="ind-type" className="full" value={fxOf ? `fx:${fxOf.key}` : x.type} onChange={setType} label="Indicator type"
              options={[...GROUPS.flatMap(g => Object.keys(KINDS).filter(k => KINDS[k][1] === g && (cat[k] || DERIVED.includes(k)) && (!NOT_QM.includes(k) || x.type === k)).map(k => ({ v: k, label: `${KINDS[k][0]}${NOT_QM.includes(k) ? " (not in Quantman)" : ""}`, group: g }))),
                ...(init ? [] : (formulas || []).map(f => ({ v: `fx:${f.key}`, label: f.name, group: `Ready-made formula · ${f.group}` })))]}/></label>
            {!fxOf && <label className="fld">Name<input id="ind-name" value={x.name} onChange={e => setX({ ...x, name: e.target.value })} maxLength={30}/></label>}
          </div>
          {fxOf ? <div id="ind-fx"><p><b>{fxOf.name}</b> <span className="muted small">· {fxOf.group} · {fxOf.unit === "%" ? "in %" : fxOf.unit === "0-1" ? "0 to 1" : fxOf.unit === "×" ? "a ratio" : "points"}</span></p>
            <p className="note" style={{ fontWeight: 400 }}>{fxOf.about}</p>
            <p className="muted small">Adds its indicators and one Math item named "{fxOf.name}" — use it in Entry when or Exit when like any value; every part can be edited
              afterwards.{fxOf.vol && pses === SES.nse ? " It needs volume: on an index it reads the futures." : ""}</p></div>
          : derived ? <DerivedFields x={x} setX={setX} earlier={earlier} cat={cat}/> : <>
          <div className="g2">
            <label className="fld">Chart type<span className="seg">{[["candle", "Candle"], ["heikin_ashi", "Heikin Ashi"]].map(([v, l]) => <button key={v} type="button" className={x.chart === v ? "on" : ""} onClick={() => setX({ ...x, chart: v })}>{l}</button>)}</span></label>
            <label className="fld">Field<span className="seg" id="ind-field">{(pses === SES.delta ? [["fut", "Futures (perpetual)"], ["spot", pses.line], ["opt", "Option"]] : [["spot", pses.line], ["fut", "Futures"], ["opt", "Option"]]).filter(([v]) => (v !== "opt" || a.option || x.source === "opt") && !(v === "spot" && volFut))
              .map(([v, l]) => <button key={v} type="button" className={x.source === v || (volFut && v === "fut" && x.source === "spot") ? "on" : ""} onClick={() => setSource(v)}>{l}</button>)}</span></label>
            {x.source !== "opt" && Object.keys(pc.all).length > 1 && <label className="fld" title="A pair quant reads another script too (Quantman's Item 2) — for example NIFTY while trading BANKNIFTY">Script
              <select id="ind-script" value={x.script || pc.index} onChange={e => setX({ ...x, script: e.target.value === pc.index ? undefined : e.target.value })}>
                {scriptList(pc).map(k => <option key={k} value={k}>{k === pc.index ? `${k} (this quant)` : k}</option>)}</select></label>}
          </div>
          {x.source === "opt" && <><OptionPick o={x.option} data={data} onChange={o => setX({ ...x, option: o })}/>
            <p className="note">The indicator runs on the option contract itself: each day the contract is chosen at {pses.open} (by the {pses === SES.mcx ? "near future's" : "index's"} opening price, or
              the {pses.open} premiums), and its own minutes are used — with that contract's earlier days for the warm-up (a weekly contract is stored for its last
              16 days, a monthly one for its last 66). A leg can then trade exactly this contract (its strike: "Same as …").</p></>}
          <div className="g2">
            {!daily && <label className="fld">Candle interval<select id="ind-tf" value={x.tf} onChange={e => setX({ ...x, tf: +e.target.value })}>{TF.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>}
            {Object.entries(KINDS[x.type][2]).map(([p, l]) => setting(p, l))}
          </div>
          {x.type === "cpr" && <p className="note" id="ind-cpr-note">Worked out from the previous {({ day: "day's", week: "week's", month: "month's" })[x.params.basis] || "day's"} high,
            low and close — the candle interval does not matter. Width = (TC − BC) ÷ pivot × 100; the range is narrow up to {x.params.narrow}%, wide above {x.params.wide}%,
            moderate in between. Add another CPR for another time frame or category (for example a weekly Fibonacci CPR next to the daily classic one).</p>}
          {x.type === "candle_at" && <p className="note">The candle from the first time up to the second (not included) each day — 09:15 to 09:16 is the 09:15 minute's
            candle. It is known from the end of its last minute; before that it has no value.</p>}
          {volFut && <p className="note" id="ind-volfut">An index is not traded itself, so it has no volume: this reads the futures{a.option ? " (or an option)" : ""}.</p>}
          </>}
          {err && <div className="err-box" role="alert">{err}</div>}
        </div>
        <div className="modal-f"><button type="button" className="ghost" onClick={onClose}>Cancel</button><button type="button" className="primary sm" id="ind-save" disabled={fxBusy} onClick={save}>{fxOf ? "Add the formula" : "Save"}</button></div>
      </div>
    </div>);
}

// a straddle / strangle (owner 2026-11-24: "the builder should support the strangle or straddle pair in a better UI"): a CE and a PE leg
// linked by `pair` — a change to one is made to both (all but CE / PE); Unlink makes them two plain legs. The engine sees two legs.
const newPair = (d, kind) => {
  const base = newLeg(d, true);
  if (base.segment !== "option") return null;
  const l = { ...base, strike: kind === "strangle" ? { by: "otm", n: 2 } : { by: "atm" }, action: "sell", tp: null, pair: `p${Date.now().toString(36)}` };
  return [{ ...l, cp: "CE" }, { ...l, cp: "PE" }];
};
const pairName = l => !l.strike || l.strike.by === "atm" ? "Straddle" : l.strike.by === "otm" ? `Strangle · OTM ${l.strike.n}` : l.strike.by === "itm" ? `ITM ${l.strike.n} pair`
  : l.strike.by === "premium" ? "Premium pair" : "Pair";

// the trailing stop loss of a leg (owner 2026-11-24, as Tradetron's pop-up): every X % its way the stop moves Y %; or Book profit — at P1 %
// profit lock P2 % once, then every X % more, Y % more (all of the entry price)
function TrailModal({ value, hasSl, onSave, onClose }) {
  const [book, setBook] = useState(!!(value && value.book));
  const [v, setV] = useState({ x: value ? value.x : "", y: value ? value.y : "", p1: value && value.book ? value.book.p1 : "", p2: value && value.book ? value.book.p2 : "" });
  const ok = +v.x > 0 && +v.y > 0 && +v.y <= +v.x && (book ? +v.p1 > 0 && v.p2 !== "" && +v.p2 >= 0 && +v.p2 <= +v.p1 : hasSl);
  const num = (k, l) => <label className="fld" style={{ maxWidth: 150 }}>{l}<input id={`trail-${k}`} type="number" min="0" step="any" value={v[k]} onChange={e => setV({ ...v, [k]: e.target.value })}/></label>;
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-label="Trailing stop loss" id="trail-modal">
        <div className="modal-h"><h3>Trailing stop loss</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <label className="chk"><input type="checkbox" id="trail-book" checked={book} onChange={e => setBook(e.target.checked)}/>Book profit</label>
          {book && <div className="row">{num("p1", "When profit reaches P1 %")}{num("p2", "lock profit once at P2 %")}</div>}
          <div className="row">{num("x", book ? "After that, whenever profit grows X %" : "Every time the price moves X %")}{num("y", "move the stop loss Y %")}</div>
          <p className="note">{book ? "When the leg is P1 % up, its stop loss jumps to lock P2 % profit (once). After that, every X % more profit moves the stop Y % further. All in % of the entry price."
            : "Every time the price moves X % in the leg's favour (from the entry, its best so far), the stop loss moves Y % of the entry price the same way. It never moves back."}</p>
          {!book && !hasSl && <div className="err-box">Set a stop loss on this leg first — or use Book profit, which places the stop itself.</div>}
          {+v.y > +v.x && <div className="err-box" id="trail-yx">Y can't be more than X — the stop would move further than the price did and close the trade at once.</div>}
        </div>
        <div className="modal-f"><button type="button" className="ghost" onClick={() => onSave(null)}>Clear</button><button type="button" className="ghost" onClick={onClose}>Cancel</button>
          <button type="button" className="primary sm" id="trail-save" disabled={!ok} onClick={() => onSave({ x: +v.x, y: +v.y, ...(book ? { book: { p1: +v.p1, p2: +v.p2 } } : {}) })}>Save</button></div>
      </div></div>);
}
// a quick re-entry (owner 2026-11-24): after the stop loss / take profit — at once, or when the price is back at the entry
export const RE_OPTS = [["sl:asap", "After SL · at once"], ["sl:cost", "After SL · back at cost"], ["tp:asap", "After TP · at once"], ["tp:cost", "After TP · back at cost"],
  ["any:asap", "After SL or TP · at once"], ["any:cost", "After SL or TP · back at cost"]];
export const trailTxt = t => !t ? "" : t.book ? `at ${t.book.p1}% lock ${t.book.p2}% · then X ${t.x} · Y ${t.y}` : `X ${t.x} · Y ${t.y}`;

function Legs({ legs, onChange, data, inds, numbers, single }) {
  const a = avail(data), optInds = inds.filter(x => x.source === "opt" && x.option), pc = useContext(PairCtx);
  // the scripts a leg may trade: the quant's index, and in a pair quant the other scripts its indicators read
  const legScripts = [...new Set([pc.index, ...inds.map(x => x.script).filter(Boolean), ...legs.map(l => l.script).filter(Boolean)])].filter(k => pc.all[k] || k === pc.index);
  const [trailI, setTrailI] = useState(null);
  const peer = i => legs[i].pair ? legs.findIndex((x, k) => k !== i && x.pair === legs[i].pair) : -1;
  const set = (i, l) => {
    const p = peer(i), solo = l.segment !== "option" || (l.strike && l.strike.by === "ind");   // a future or a "same as" strike cannot stay paired
    onChange(legs.map((x, k) => k === i ? (solo ? (({ pair, ...r }) => r)(l) : l)
      : k === p ? (solo ? (({ pair, ...r }) => r)(x) : { ...l, cp: x.cp, pair: x.pair }) : x));
  };
  const unlink = i => { const p = peer(i); onChange(legs.map((x, k) => k === i || k === p ? (({ pair, ...r }) => r)(x) : x)); };
  const remove = i => { const p = peer(i); onChange(legs.filter((_, k) => k !== i).map(x => p >= 0 && x === legs[p] ? (({ pair, ...r }) => r)(x) : x)); };
  const tgt = (l, i, key, label) => <span className="opnd"><select value={(l[key] || {}).unit || "pct"} onChange={e => set(i, { ...l, [key]: { unit: e.target.value, value: (l[key] || {}).value || "" } })}>
    {UNITS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
    <input type="number" step="any" min="0" placeholder="none" aria-label={label} value={l[key] ? l[key].value : ""} style={{ width: 70 }}
      onChange={e => set(i, { ...l, [key]: e.target.value === "" ? null : { unit: (l[key] || {}).unit || "pct", value: +e.target.value } })}/></span>;
  return (
    <div className="tw"><table className="t legs" id={single ? undefined : "legs"}><thead><tr><th>Leg</th><th>Segment</th><th>Expiry</th><th>Strike</th><th>Type</th><th>Lots</th><th>Action</th><th>Stop loss</th><th>Take profit</th><th>Trailing SL</th><th>Re-entry</th><th/></tr></thead>
      <tbody>{legs.map((l, i) => { const opt = l.segment === "option", st = l.strike || { by: "atm" };
        const ld = l.script && pc.all[l.script] ? pc.all[l.script] : data, la = l.script && pc.all[l.script] ? avail(ld) : a;
        const viaInd = opt && st.by === "ind" ? optInds.find(x => x.id === st.ind) : null, p = peer(i), first = p > i;
        return <tr key={i} className={p >= 0 ? `pr ${first ? "p1" : "p2"}` : ""} data-pair={l.pair || undefined}>
          <td><span className="chip">Leg {numbers ? numbers[i] : i + 1}</span>{p >= 0 && <span className="pair-tag" title={`Linked with leg ${p + 1}: a change is made to both`}>⇄ {first ? pairName(l) : `with leg ${p + 1}`}</span>}</td>
          <td>{legScripts.length > 1 && <select className="leg-script" aria-label="Script" value={l.script || pc.index}
              onChange={e => { const v = e.target.value === pc.index ? undefined : e.target.value, n = { ...l, script: v };
                if (!v) delete n.script; if (st.by === "ind" && v) n.strike = { by: "atm" }; set(i, n); }}>
              {legScripts.map(k => <option key={k} value={k}>{k}</option>)}</select>}
            <select value={l.segment} onChange={e => set(i, e.target.value === "option" ? { ...newLeg(ld, true), lots: l.lots, action: l.action, ...(l.script ? { script: l.script } : {}) } : { ...l, segment: "future", expiry: "current_month" })}>
            {(la.option || opt) && <option value="option">Option{la.option ? "" : " (no data)"}</option>}{(la.future || !opt) && <option value="future">Future{la.future ? "" : " (no data)"}</option>}</select></td>
          <td>{ld && ld.market === "delta" ? <span className="muted">{opt ? "Today's, 17:30" : "Perpetual"}</span> : viaInd ? <span className="muted">{EXP_TXT[viaInd.option.expiry]}</span>
            : <select value={l.expiry} onChange={e => set(i, { ...l, expiry: e.target.value })}>{EXP.filter(([v]) => (opt ? la.some(v) : v.endsWith("month")) || v === l.expiry)
              .map(([v, t]) => <option key={v} value={v}>{t}{opt ? kindTxt(ld, v) : ""}</option>)}</select>}</td>
          <td>{opt ? <span className="opnd">
            <select value={st.by === "premium" ? `premium_${st.side}` : st.by === "ind" ? `ind:${st.ind}` : st.by} onChange={e => { const v = e.target.value;
              if (v.startsWith("ind:")) { const x = optInds.find(y => y.id === v.slice(4)); set(i, { ...l, strike: { by: "ind", ind: x.id }, cp: x.option.cp, expiry: x.option.expiry }); return; }
              set(i, { ...l, strike: v.startsWith("premium") ? { by: "premium", side: v.split("_")[1], premium: st.premium || 100 } : v === "atm" ? { by: "atm" } : { by: v, n: st.n || 1 } }); }}>
              <option value="atm">ATM</option><option value="itm">ITM</option><option value="otm">OTM</option>
              <option value="premium_nearest">Premium nearest</option><option value="premium_below">Premium at or below</option><option value="premium_above">Premium at or above</option>
              {p < 0 && !l.script && optInds.map(x => <option key={x.id} value={`ind:${x.id}`}>Same as {x.name || x.id} ({STRIKE_TXT(x.option.strike)} {x.option.cp})</option>)}
              {st.by === "ind" && !viaInd && <option value={`ind:${st.ind}`}>Same as {st.ind} (removed)</option>}</select>
            {(st.by === "itm" || st.by === "otm") && <select value={st.n} onChange={e => set(i, { ...l, strike: { ...st, n: +e.target.value } })}>{Array.from({ length: Math.max(la.maxN, st.n) }, (_, k) => k + 1).map(n => <option key={n} value={n}>{st.by.toUpperCase()} {n}</option>)}</select>}
            {st.by === "premium" && <input type="number" min="1" step="any" value={st.premium} style={{ width: 80 }} aria-label="Premium ₹" onChange={e => set(i, { ...l, strike: { ...st, premium: e.target.value === "" ? "" : +e.target.value } })}/>}
          </span> : <span className="muted">—</span>}</td>
          <td>{viaInd ? <span className="muted">{viaInd.option.cp}</span> : p >= 0 ? <span className="chip">{l.cp}</span>
            : opt ? <span className="seg">{["CE", "PE"].map(c => <button key={c} type="button" className={l.cp === c ? "on" : ""} onClick={() => set(i, { ...l, cp: c })}>{c}</button>)}</span> : "—"}</td>
          <td><input type="number" min="1" max="100" value={l.lots} style={{ width: 64 }} onChange={e => set(i, { ...l, lots: e.target.value === "" ? "" : Math.max(1, Math.round(+e.target.value)) })}/></td>
          <td><span className="seg">{[["buy", "Buy"], ["sell", "Sell"]].map(([v, t]) => <button key={v} type="button" className={l.action === v ? "on" : ""} onClick={() => set(i, { ...l, action: v })}>{t}</button>)}</span></td>
          <td>{tgt(l, i, "sl", "Stop loss")}</td><td>{tgt(l, i, "tp", "Take profit")}</td>
          <td><button type="button" className={`ghost sm trail-b${l.trail ? " on" : ""}`} data-trail={i} onClick={() => setTrailI(i)}>{l.trail ? `${trailTxt(l.trail)} ✎` : "+ Trail"}</button></td>
          <td><span className="opnd re-c" data-re={i}><select aria-label="Re-entry" value={l.reentry ? `${l.reentry.after}:${l.reentry.mode}` : ""}
              title="After this leg's stop loss / take profit, open it again — at once (a fresh strike by its rule) or when the price is back at the entry (the same contract)"
              onChange={e => { const v = e.target.value, n = { ...l }; if (v) { const [after, mode] = v.split(":"); n.reentry = { after, mode, times: (l.reentry || {}).times || 1 }; } else delete n.reentry; set(i, n); }}>
              <option value="">None</option>{RE_OPTS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
            {l.reentry && <select aria-label="How many times" value={l.reentry.times} onChange={e => set(i, { ...l, reentry: { ...l.reentry, times: +e.target.value } })}>
              {Array.from({ length: 10 }, (_, k) => k + 1).map(n => <option key={n} value={n}>{n}×</option>)}</select>}</span></td>
          <td>{!single && <span className="row" style={{ flexWrap: "nowrap", gap: 2 }}>{p >= 0 && <button type="button" className="ghost sm" onClick={() => unlink(i)} title="Make them two separate legs">Unlink</button>}
            <button type="button" className="x" disabled={legs.length < 2} onClick={() => remove(i)} aria-label="Remove leg">×</button></span>}</td>
        </tr>; })}</tbody></table>
      {trailI != null && legs[trailI] && <TrailModal value={legs[trailI].trail} hasSl={!!legs[trailI].sl} onClose={() => setTrailI(null)}
        onSave={t => { const l = { ...legs[trailI] }; if (t) l.trail = t; else delete l.trail; set(trailI, l); setTrailI(null); }}/>}</div>);
}

// a case's adjustments (owner 2026-11-24: "any number of adjustments — if this condition is met, open a new leg or close an existing leg"):
// "Adjust when" + its orders; each at most once a trade, at the next minute's open; a new leg gets the next leg number
function Adjustments({ c, onChange, inds, cat, data, onPasteAdj }) {
  const adjs = c.adjustments || [], all = caseLegs(c);
  let nx = c.legs.length;
  const nums = adjs.map(a => (a.actions || []).map(x => (x.do === "open" ? ++nx : null)));
  const setA = (k, a) => onChange(adjs.map((x, j) => (j === k ? a : x)));
  const setX = (k, xi, x) => setA(k, { ...adjs[k], actions: adjs[k].actions.map((y, j) => (j === xi ? x : y)) });
  return (
    <div className="adjs" id="b-adjs">
      <div className="c-h"><h3>Adjustments</h3><small className="muted">each runs at most once a trade · its orders fill at the next minute's open</small>
        <button type="button" className="ghost sm" id="b-add-adj" disabled={adjs.length >= 20}
          onClick={() => onChange([...adjs, { name: `Adjustment ${adjs.length + 1}`, when: { terms: [], joins: [] }, actions: [{ do: "close", leg: 1 }] }])}>+ Add adjustment</button></div>
      {adjs.map((a, k) => <div key={k} className="adj" data-adj={k}>
        <div className="row"><span className="chip">Adjustment {k + 1}</span>
          <input className="adj-name" value={a.name} maxLength={60} onChange={e => setA(k, { ...a, name: e.target.value })} aria-label="Adjustment name"/>
          <button type="button" className="ghost sm" style={{ marginLeft: "auto" }} onClick={() => onChange(adjs.filter((_, j) => j !== k))}>Remove</button></div>
        <Conditions title="Adjust when" kind="adj" cond={a.when} inds={inds} cat={cat} legs={all} onChange={v => setA(k, { ...a, when: v || { terms: [], joins: [] } })}
          onPaste={onPasteAdj ? (clip, lg) => onPasteAdj(k, clip, lg) : null}/>
        {(a.actions || []).map((x, xi) => <div key={xi} className="adj-act" data-act={xi}>
          <select value={x.do} aria-label="What to do" onChange={e => setX(k, xi, e.target.value === "open" ? { do: "open", leg: newLeg(data) } : { do: "close", leg: 1 })}>
            <option value="open">Open a new leg</option><option value="close">Close a leg</option></select>
          {x.do === "close" ? <select value={x.leg} aria-label="Which leg" onChange={e => setX(k, xi, { ...x, leg: +e.target.value })}>
              {all.map(l => <option key={l.no} value={l.no}>Leg {l.no} · {l.desc}</option>)}</select>
            : <Legs legs={[x.leg]} numbers={[nums[k][xi]]} single data={data} inds={inds} onChange={ls => setX(k, xi, { ...x, leg: ls[0] })}/>}
          <button type="button" className="x" disabled={a.actions.length < 2} onClick={() => setA(k, { ...a, actions: a.actions.filter((_, j) => j !== xi) })} aria-label="Remove this order">×</button>
        </div>)}
        <button type="button" className="ghost sm" style={{ alignSelf: "flex-start" }} disabled={(a.actions || []).length >= 10}
          onClick={() => setA(k, { ...a, actions: [...a.actions, { do: "close", leg: 1 }] })}>+ Add an order</button>
      </div>)}
    </div>);
}

// a target pair (stop loss / take profit) with its unit
function TargetPair({ v, onChange, units, id }) {
  const one = (k, label) => { const t = (v || {})[k];
    return <label className="fld" style={{ maxWidth: 230 }}>{label}<span className="opnd">
      {units.length > 1 && <select value={(t || {}).unit || units[0][0]} onChange={e => onChange({ ...v, [k]: { unit: e.target.value, value: (t || {}).value || "" } })} aria-label={`${label} unit`}>
        {units.map(([u, l]) => <option key={u} value={u}>{l}</option>)}</select>}
      <input id={`${id}-${k}`} type="number" min="0" step="any" placeholder="none" value={t ? t.value : ""} style={{ width: 110 }}
        onChange={e => onChange({ ...v, [k]: e.target.value === "" ? null : { unit: (t || {}).unit || units[0][0], value: +e.target.value } })}/></span></label>; };
  return <div className="row" id={id}>{one("sl", "Stop loss")}{one("tp", "Take profit")}</div>;
}

// live (2026-12-21): a live quant's own strategy — loaded from the deployment, saved as its next version (POST /api/live/deployments/<id>/edit);
// no new quant, no folder, no templates; Cancel goes back to the live quant
// fromLive (owner 2026-12-23: "Backtest should open the complete quant builder — every indicator, condition, legs … add more or directly hit Backtest"):
// a live quant's version copied into a NEW backtest quant, like Copy and edit; the live quant never changes
export function Builder({ from, market, live, fromLive }) {
  const [info, setInfo] = useState(null), [fs, setFs] = useState([]), [s, setS] = useState(null), [name, setName] = useState(""), [folder, setFolder] = useState("");
  const [sg, setSg] = useState(null), [period, setPeriod] = useState(from || live || fromLive ? null : 1), [tplMode, setTplMode] = useState(() => !from && !live && !fromLive && agentTabOwned() ? "agent" : "manual");
  // the tab that started the LENS Agent opens on it until the run ends (a reload takes the tab's lock back; a duplicated tab stays free)
  useEffect(() => { const r = agentTabRid(); if (!from && !live && !fromLive && r) claimAgentTab(r).then(ok => { if (ok) setTplMode("agent"); }); }, []);
  const [lv, setLv] = useState(null), [vnote, setVnote] = useState("");
  const [ci, setCi] = useState(0), [modal, setModal] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [toast, setToast] = useState(null), [prune, setPrune] = useState(null), [imp, setImp] = useState(null);
  useEffect(() => {
    Promise.all([api("/api/bt/info"), api("/api/folders"), from ? api(`/api/quants/${from}`) : null, live ? api(`/api/live/deployments/${live}`) : null,
      fromLive ? api(`/api/live/deployments/${fromLive.id}`) : null, fromLive && fromLive.v ? api(`/api/live/deployments/${fromLive.id}/versions/${fromLive.v}`) : null]).then(([i, f, q, d, ld, lvv]) => {
      setInfo(i); setFs(f); ALL = i.data || {};
      if (ld) {                                                  // a live quant's version → a new backtest quant, up to the latest data
        const st = (lvv || ld).strategy, dd = i.data[st.index];
        if (!dd) { setErr(`This Lens has no ${st.index} data — the live quant's strategy can't be shown in the builder`); return; }
        setS(fit(onFuture({ ...st, to: dd.last }, i.data), dd, i.catalogue)); setName(`L${ld.id} v${(lvv && lvv.version) || ld.version || 1} · ${ld.name}`.slice(0, 80));
      } else if (d) {
        setLv(d); setPeriod(null);
        if (!i.data[d.strategy.index]) { setErr(`This Lens has no ${d.strategy.index} data — the live quant's strategy can't be shown in the builder`); return; }
        setS(fit(d.strategy, i.data[d.strategy.index], i.catalogue)); setName(d.name);
      } else if (q) { setS(fit(onFuture(q.strategy, i.data), i.data[q.strategy.index], i.catalogue)); setName(`${q.name} (copy)`.slice(0, 80)); setFolder(q.folder_id ? String(q.folder_id) : ""); }
      else {
        // a new quant of the tab it was started from: an index / stock quant, or a commodity quant (the Quant – Commodity tab)
        const want = market === "mcx" || market === "delta" ? market : "nse";
        const pickOrder = want === "delta" ? ["BTCUSD", "ETHUSD", "SOLUSD"] : want === "mcx" ? ["CRUDEOIL", "GOLD", "SILVER", "CRUDEOILM", "GOLDM", "SILVERM"] : ["NIFTY", "BANKNIFTY", "SENSEX"];
        const mine = Object.entries(i.data).filter(([k]) => mktOf(i.data, k) === want);
        const hit = pickOrder.map(k => mine.find(([x]) => x === k)).find(Boolean) || mine[0];
        if (!hit) { setErr(want === "delta" ? "No Delta Exchange data yet — load it first (Hyperplane ⚙ Admin → Lens admin → Data console → Delta Exchange)." : want === "mcx" ? "No commodity data yet — load Gold, Silver or Crude Oil first (Hyperplane ⚙ Admin → Lens admin → Data console → Commodities)."
          : "No index data yet — load it first (Hyperplane ⚙ Admin → Lens admin → Data console)."); return; }
        const [idx, d] = hit;
        const from = new Date(new Date(d.last).getTime() - 180 * 864e5).toISOString().slice(0, 10);
        setS(withPeriod(fit(starter(idx, from < d.first ? d.first : from, d.last, d, sesOf(i.data, idx)), d, i.catalogue), 1, d, i.catalogue)); setName(want === "delta" ? "My Delta quant" : want === "mcx" ? "My commodity quant" : "My first quant");
      }
    }).catch(e => setErr(e.message));
  }, [from, market, live, fromLive && fromLive.id, fromLive && fromLive.v]);
  useEffect(() => { if (!toast) return; const h = setTimeout(() => setToast(null), 2400); return () => clearTimeout(h); }, [toast]);
  if (!s || !info) return <p className="muted">{err || "Loading…"}</p>;
  const cat = info.catalogue, data = info.data[s.index], mkt = mktOf(info.data, s.index), ses = SES[mkt];
  // the dates always stay inside the data; when an indicator (or an option choice) needs a later start, a pop-up says why (owner 2026-11-24)
  // the start date moves by itself when the indicators need more (or less) history; a short notice at the bottom says why (owner 2026-12-10)
  const note = (was, now) => {
    if (!now || now.from === was.from) return;
    const w = warmOf(now, cat), r = span(info.data[now.index], now, cat), tf = w[2] >= 60 ? `${w[2] / 60}-hour` : `${w[2]}-minute`;
    const why = now.from < was.from ? "less calculation history is needed now"
      : w[0] > 1 && r && now.from === r[0] ? `${w[1]} (${tf} candles) needs ${w[0]} trading days of calculation first` : "to stay inside the stored data";
    setToast({ k: Date.now(), text: <>Start date moved from <b>{was.from}</b> to <b>{now.from}</b> — {why}.</> });
  };
  const set = (patch, keepPeriod = true) => {
    let n = { ...s, ...patch };
    if (keepPeriod && period && !("from" in patch) && !("to" in patch)) n = withPeriod(n, period, info.data[n.index], cat);
    const f = fit(n, info.data[n.index], cat);
    if (!("from" in patch) && !("to" in patch)) note(s, f);
    else if (f.from > n.from) note(n, f);
    setS(f);
  };
  const rg = span(data, s, cat);
  const setCase = (k, c) => set({ cases: s.cases.map((x, j) => j === k ? c : x) });
  // a paste into case k: "entry" / "exit" or an adjustment's index — the indicators and the condition in ONE update (→ terms pasted)
  const pasteAt = (k, where, clip, legsOk) => {
    const m = mergeClip(s.indicators, clip, legsOk), c = s.cases[k];
    if (!m.terms.length) return 0;
    const nc = typeof where === "number" ? { ...c, adjustments: c.adjustments.map((a, j) => j === where ? { ...a, when: addTerms(a.when, m.terms, m.joins) } : a) }
      : { ...c, [where]: addTerms(c[where], m.terms, m.joins) };
    set({ indicators: m.inds, cases: s.cases.map((x, j) => j === k ? nc : x) });
    return m.terms.length;
  };
  const used = iid => s.cases.some(c => [c.entry, c.exit, ...(c.adjustments || []).map(a => a.when)].some(x => x && x.terms.some(t => [t.left, t.right].some(o => o && o.ind === iid))))
    || s.indicators.some(x => refsOf(x).includes(iid));
  const save = async () => {
    const conds = [...s.cases.flatMap(c => [c.entry, c.exit, ...(c.adjustments || []).map(a => a.when)]), ...s.indicators.map(x => x.cond)].filter(Boolean);
    if (conds.some(c => (c.terms || []).some(t => t.left && "clock" in t.left && !UNARY.includes(t.op) && !(t.right && "time" in t.right)))) {
      setErr("A Time of day condition needs a time: enter it in the box marked red."); return;
    }
    setBusy(true); setErr("");
    try {
      // a target with a unit but no number is left out (not an error)
      const clean = t => t && Object.fromEntries(Object.entries(t).filter(([, v]) => v && v.value !== "" && v.value != null));
      const strat = { ...s, name, cases: s.cases.map(c => c.targets ? { ...c, targets: clean(c.targets) } : c) };
      if (live) {                                                 // the live quant's next version (the server checks it is stopped and valid for live)
        await api(`/api/live/deployments/${live}/edit`, { method: "POST", json: { strategy: strat, name, note: vnote.trim() } });
        go(`/live/${live}?saved=1`); return;
      }
      const r = await api("/api/quants", { method: "POST", json: { name, strategy: strat, folder_id: folder === "" ? null : +folder, run: true } });
      go(`/quants/${r.id}`);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const dOpt = s.cases.some(x => [...x.legs, ...(x.adjustments || []).flatMap(a => (a.actions || []).filter(y => y.do === "open").map(y => y.leg))].some(l => l && l.segment === "option"));
  const usedSet = usedIds(s), unused = s.indicators.filter(x => !usedSet.has(x.id));
  const pos = s.options.positional;
  const c = s.cases[Math.min(ci, s.cases.length - 1)], cix = Math.min(ci, s.cases.length - 1);
  const canSuggest = c.legs.some(l => (l.segment === "option" && (l.action === "buy" || (c.legs.length >= 2 && l.action === "sell"))) || l.segment === "future");
  const useTpl = (o, prof) => {
    const t = o.strategy, kw = { ce_buy: "CE buy", pe_buy: "PE buy", range_sell: "Range selling" }[prof.kind], sw = { hf: "high frequency", intraday: "intraday", swing: "swing" }[prof.style];
    setPeriod(null); setS(fit({ ...t, options: { ...s.options, ...t.options } }, info.data[t.index], cat)); setCi(0);
    setName(`${t.index} ${kw} · ${sw} template`.slice(0, 80));
    setTimeout(() => { const el = document.getElementById("b-indicators"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); }, 50);
  };
  const doImport = () => {                        // owner 2026-12-11: a quant copied from any Lens (Copy settings) → this builder, to run here
    try {
      const { name: n, strategy: t } = readQuantText(imp.text);
      if (!info.data[t.index]) throw new Error(`This Lens has no ${t.index} data yet — load it first (Hyperplane ⚙ Admin → Lens admin → Data console)`);
      setPeriod(null); setS(fit(t, info.data[t.index], cat)); setCi(0); setName(n);
      setImp(null); setToast({ k: Date.now(), text: `Imported “${n}” — check it, then Run backtest` });
    } catch (e) { setImp({ ...imp, err: e.message }); }
  };
  const copyNow = async () => {
    const tidy = t => t && Object.fromEntries(Object.entries(t).filter(([, v]) => v && v.value !== "" && v.value != null));
    const strat = { ...s, name, cases: s.cases.map(c => c.targets ? { ...c, targets: tidy(c.targets) } : c) };
    const ok = await copyText(quantText(name, strat));
    setToast({ k: Date.now(), text: ok ? "Copied — in the other Lens: Create quant → Import, paste" : "Copy did not work in this browser" });
  };
  return (<PairCtx.Provider value={{ all: info.data, index: s.index }}><div className={`bld${tplMode === "agent" && !from && !live && !fromLive ? " b-agent" : ""}`} id="builder">
    <div className="card c-pad">
      {lv ? <div className="note-box" id="b-live-note">Editing live quant <b>L{lv.id}</b> (version {lv.version}{lv.quant_id ? `, from Q${lv.quant_id}` : ""}) — Save makes version {lv.version + 1};
        the backtest quant Q{lv.quant_id} stays as it is. {["stopped", "error"].includes(lv.status) ? "" : <b className="down">It is {lv.status} — stop it before saving.</b>}</div>
      : <div className="row b-io"><span className="muted small">Move a quant between Lens accounts (laptop ↔ server):</span>
        <button type="button" className="ghost sm" id="b-copyjson" onClick={copyNow}>Copy settings</button>
        <button type="button" className="ghost sm" id="b-import" onClick={() => setImp({ text: "", err: "" })}>Import</button></div>}
      {imp && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setImp(null)}><div className="modal" id="b-import-pop" role="dialog" aria-modal="true">
        <div className="modal-h"><h3>Import a quant</h3></div>
        <div className="modal-b"><p className="muted small">Paste the text from <b>Copy settings</b> (a quant's result page or this builder, in any Lens). It fills this builder;
          nothing runs until you press Run backtest, and it becomes a new quant here with its own id.</p>
          <textarea id="b-import-text" value={imp.text} onChange={e => setImp({ text: e.target.value, err: "" })} rows={10} spellCheck={false} autoFocus
            placeholder='{"lens_quant": 1, "name": …, "strategy": {…}}' style={{ width: "100%", fontFamily: "ui-monospace, monospace", fontSize: 12 }}/>
          {imp.err && <div className="err-box" id="b-import-err">{imp.err}</div>}</div>
        <div className="modal-f"><button type="button" onClick={() => setImp(null)}>Cancel</button>
          <button type="button" className="primary" id="b-import-ok" disabled={!imp.text.trim()} onClick={doImport}>Import</button></div>
      </div></div>}
      <div className="g2">
        <label className="fld">{live ? "Live quant name" : "Quant name"}<input id="b-name" value={name} onChange={e => setName(e.target.value)} maxLength={80}/></label>
        {!live && <label className="fld">Folder<select id="b-folder" value={folder} onChange={async e => {
          if (e.target.value === "__new") {
            const n = window.prompt("New folder name"); if (!n || !n.trim()) return;
            try { const r = await api("/api/folders", { method: "POST", json: { name: n.trim() } }); setFs(await api("/api/folders")); setFolder(String(r.id)); } catch (x) { setErr(x.message); }
          } else setFolder(e.target.value); }}>
          <option value="">No folder</option>{fs.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}<option value="__new">+ New folder…</option></select></label>}
        <label className="fld">{mkt === "mcx" ? "Commodity" : mkt === "delta" ? "Delta Exchange" : "Instrument"}<select id="b-index" value={s.index} onChange={e => {
            const v = e.target.value, ns = sesOf(info.data, v);           // (the trading hours follow the instrument's market)
            set({ index: v, ...(mktOf(info.data, v) !== mkt ? { options: { ...s.options, start: ns.start, end: ns.end } } : {}) }); }}>
          {mkt === "delta" ? DELTA_SUB.map(([g, l]) => { const ks = Object.keys(info.data).filter(k => mktOf(info.data, k) === "delta" && info.data[k].sub === g)
              .sort((x, y) => (info.data[y].turnover || 0) - (info.data[x].turnover || 0)); return !!ks.length && <optgroup key={g} label={l}>{ks.map(k =>
            <option key={k} value={k}>{info.data[k].name && info.data[k].name !== k ? `${info.data[k].name} (${k})` : k}</option>)}</optgroup>; })
          : (mkt === "mcx" ? Object.keys(info.data).filter(k => mktOf(info.data, k) === "mcx").sort()
            : [...new Set(["NIFTY", "BANKNIFTY", "SENSEX", ...Object.keys(info.data).filter(k => mktOf(info.data, k) === "nse").sort()])]).map(i =>
          <option key={i} value={i} disabled={!info.data[i]}>{info.data[i] && info.data[i].name && info.data[i].name !== i ? `${info.data[i].name} (${i})` : i}{info.data[i] ? "" : " (no data yet)"}</option>)}</select></label>
        <label className="fld">From<input id="b-from" type="date" value={s.from} min={rg && rg[0]} max={rg && rg[1]} onChange={e => { if (e.target.value) { setPeriod(null); set({ from: e.target.value }); } }}/></label>
        <label className="fld">To<input id="b-to" type="date" value={s.to} min={rg && rg[0]} max={rg && rg[1]} onChange={e => { if (e.target.value) { setPeriod(null); set({ to: e.target.value }); } }}/></label>
      </div>
      <div className="row b-period"><span className="muted small">Period</span><span className="seg" id="b-period">{PERIODS.map(([k, l]) =>
        <button key={k} type="button" data-p={k} className={period === k ? "on" : ""} onClick={() => { setPeriod(k); setS(fit(withPeriod(s, k, data, cat), data, cat)); }}>{l}</button>)}</span>
        <small className="muted">{period ? `${s.from} → ${s.to}` : "custom dates"}</small></div>
      <small className="muted" id="b-span">{data ? <>{s.index} data: {data.first} → {data.last} · {[avail(data).weekly && (mkt === "delta" ? "daily options" : "weekly options"), avail(data).monthly && "monthly options", avail(data).future && "futures"].filter(Boolean).join(", ") || "index only"}
        {rg && <> · <b>dates you can use: {rg[0]} → {rg[1]}</b> ({usedKinds(s).length ? `${usedKinds(s).map(k => EXP_TXT[k].toLowerCase()).join(", ")} options stored from ${rg[2]}` : `data from ${rg[2]}`})</>}
        {rg && (s.from > rg[0] || s.to < rg[1]) && <> · <button type="button" className="ghost sm" id="b-all-dates" onClick={() => { setPeriod("all"); set({ from: rg[0], to: rg[1] }, false); }}>Use all stored dates ({rg[0]} → {rg[1]})</button></>}</>
        : "No data for this index yet."} · {mkt === "delta" ? <span id="b-delta-lot">1 lot = {(data && data.unit) || "1 contract"} · every entry and exit pays Delta's fee and the price gap
          (at least {data ? data.cost : "—"}% on futures{avail(data).option ? `, ${data.cost_opt}% on options` : ""}). Funding, paid every 8 hours on an open future, is not counted.</span>
        : <>quantity = lots × today's lot size ({(info.lots.find(l => l.idx === s.index) || {}).lot || "—"}).</>}
        {data && data.built_at && <span id="b-sync" className={data.behind ? "down" : ""}> Backtest data as of {data.built_at.slice(0, 16)}{data.behind
          ? (data.refreshing ? " — newer downloads are being added now (a few minutes)" : " — newer downloads are added within 30 minutes") : " · in step with the downloads"}.</span>}</small>
    </div>

    {!from && !live && !fromLive && <TemplateCard index={s.index} onUse={useTpl} mode={tplMode} setMode={setTplMode} data={info && info.data[s.index]}/>}
    <div className="card c-pad" id="b-indicators">
      <div className="c-h"><h3>Indicators</h3>
        {/* owner 2026-11-27: "a button to remove the unused indicators, with a pop-up warning — okay from the user" */}
        {s.indicators.length > 0 && <button type="button" className="ghost sm" id="b-unused" style={{ marginLeft: "auto" }} disabled={!unused.length}
          title={unused.length ? "Remove the indicators nothing in the quant reads" : "Every indicator is read by a condition, a formula or a leg"}
          onClick={() => setPrune(unused)}>{unused.length ? `Remove unused indicators (${unused.length})` : "No unused indicators"}</button>}</div>
      {s.indicators.map((x, i) => <div key={x.id} className={`ind-row${usedSet.has(x.id) ? "" : " unused"}`} data-ind={x.id}>
        {!usedSet.has(x.id) && <span className="tg-unused" title="No condition, formula, signal or leg reads it">Not used</span>}
        <b>{KINDS[x.type] ? KINDS[x.type][0].split(" (")[0] : x.type}</b>
        <span className="kv">Name: <b>{x.name || x.id}</b></span>
        {x.type === "math" && <span className="kv">Formula: <b>{fxText(exprOf(x), s.indicators)}</b></span>}
        {x.type === "prev" && <span className="kv">Of: <b>{opText({ ind: x.of, out: x.out }, s.indicators)}</b>, {x.n} candle{+x.n === 1 ? "" : "s"} back</span>}
        {x.type === "signal" && <span className="kv">True when: <b>{condText(x.cond, s.indicators)}</b></span>}
        {!DERIVED.includes(x.type) && <>
        {!DAILY.includes(x.type) && <span className="kv">Interval: <b>{(TF.find(t => t[0] === x.tf) || [0, `${x.tf} min`])[1]}</b></span>}
        <span className="kv">Field: <b>{x.source === "fut" ? "Futures" : x.source === "opt" && x.option ? `Option · ${EXP_TXT[x.option.expiry]} · ${STRIKE_TXT(x.option.strike)} ${x.option.cp}` : mkt === "mcx" ? "Price line" : "Spot"}{x.script ? ` · ${x.script}` : ""}</b></span><span className="kv">Chart: <b>{x.chart === "heikin_ashi" ? "Heikin Ashi" : "Candle"}</b></span>
        {Object.entries(x.params || {}).filter(([p]) => !(x.type === "stochastic" && p === "k_smooth")).map(([p, v]) => <span key={p} className="kv">{(KINDS[x.type] || [0, {}, {}])[2][p] || p}: <b>{CHOICE_L[v] && typeof v === "string" && !/^\d/.test(v) ? CHOICE_L[v] : v}</b></span>)}</>}
        <span className="acts" style={{ marginLeft: "auto" }}>
          <button type="button" className="ghost sm" onClick={() => setModal({ init: x, i })}>Edit</button>
          <button type="button" className="ghost sm" onClick={() => used(x.id) ? setErr(`"${x.name || x.id}" is used in a condition or a Math / Previous value — remove it there first`)
            : s.cases.some(c => c.legs.some(l => l.strike && l.strike.ind === x.id)) ? setErr(`A leg trades "${x.name || x.id}"'s contract — change that leg's strike first`)
            : set({ indicators: s.indicators.filter((_, k) => k !== i) })}>Delete</button></span>
      </div>)}
      {!s.indicators.length && <p className="muted small">No indicators yet — add one to use it in the conditions.</p>}
      <button type="button" className="ghost sm" id="b-add-ind" style={{ alignSelf: "flex-start" }} onClick={() => setModal({ init: null })}>+ Add indicator</button>
    </div>

    <div className="card c-pad">
      <div className="row case-tabs">{s.cases.map((x, k) => <button key={k} type="button" className={`fchip ${k === cix ? "on" : ""}`} onClick={() => setCi(k)}>{x.name || `Case ${k + 1}`}</button>)}
        <button type="button" className="ghost sm" id="b-add-case" disabled={s.cases.length >= 10} onClick={() => { set({ cases: [...s.cases, { name: `Case ${s.cases.length + 1}`, entry: { terms: [], joins: [] }, exit: null, legs: [newLeg(data)] }] }); setCi(s.cases.length); }}>+ Add case</button>
        {s.cases.length > 1 && <button type="button" className="ghost sm" onClick={() => { set({ cases: s.cases.filter((_, k) => k !== cix) }); setCi(0); }}>Remove this case</button>}</div>
      <p className="muted small" style={{ margin: 0 }}>One case trades at a time: the first case whose entry is true opens its legs at the next minute; nothing else opens until that trade is closed.</p>
      <Conditions title="Entry when" cond={c.entry} inds={s.indicators} cat={cat} onChange={v => setCase(cix, { ...c, entry: v })} onPaste={(clip, lg) => pasteAt(cix, "entry", clip, lg)}
        onSuggest={canSuggest ? () => setSg("entry") : null} sgId="b-sg-entry"/>
      <Conditions title="Exit when" cond={c.exit} inds={s.indicators} cat={cat} optional legs={caseLegs(c)} onChange={v => setCase(cix, { ...c, exit: v })} onPaste={(clip, lg) => pasteAt(cix, "exit", clip, lg)}
        onSuggest={canSuggest ? () => setSg("exit") : null} sgId="b-sg-exit"/>
      <div className="c-h"><h3>Legs</h3>
        <button type="button" className="ghost sm" id="b-add-leg" disabled={c.legs.length >= 10} onClick={() => setCase(cix, { ...c, legs: [...c.legs, newLeg(data)] })}>+ Add leg</button>
        {avail(data).option && ["straddle", "strangle"].map(k => <button key={k} type="button" className="ghost sm" id={`b-add-${k}`} disabled={c.legs.length > 8}
          onClick={() => setCase(cix, { ...c, legs: [...c.legs, ...newPair(data, k)] })}>+ {k === "straddle" ? "Straddle" : "Strangle"}</button>)}</div>
      <Legs legs={c.legs} data={data} inds={s.indicators} onChange={legs => setCase(cix, { ...c, legs })}/>
      <div className="tx-tg"><b>Transaction targets</b><small className="muted">the whole trade: all its legs together — % of the money at entry, ₹, or the legs' points added</small>
        <TargetPair id="b-txn" v={c.targets} units={UNITS} onChange={t => setCase(cix, { ...c, targets: t })}/></div>
      <Adjustments c={c} inds={s.indicators} cat={cat} data={data} onChange={adjustments => setCase(cix, { ...c, adjustments })} onPasteAdj={(k, clip, lg) => pasteAt(cix, k, clip, lg)}/>
    </div>

    <div className="card c-pad"><h3>Trading</h3>
      {mkt === "delta" && <p className="note" id="b-delta-note">{dOpt ? <>Delta Exchange is open day and night. A day runs from 17:30 to 17:30, when the daily options expire, so this quant closes
        everything by {s.options.end > "17:25" && s.options.end < "17:30" ? "17:25" : s.options.end} and starts again at 17:30.</> : <>Delta Exchange is open day and night and a perpetual future never expires: a trade stays open until its stop loss, target or Exit when closes it.
        Nothing is closed at a time of day. CPR, yesterday and the week are worked out on days that run from 17:30 to 17:30.</>}</p>}
      <div className="g2">
        {!(mkt === "delta" && !dOpt) && <label className="fld" title={s.options.signal_0915 !== false ? `As Quantman: the first entry at this time, on the candle that closed just before it (${ses.next} → the ${ses.open} candle, closed at ${ses.open}:59)` : `The first signal is read at the ${ses.next} candle's close — never on the ${ses.open} close`}>Trade from<input id="b-start" type="time" {...(mkt === "delta" ? {} : { min: s.options.signal_0915 !== false ? ses.open : ses.next, max: ses.lastEntry })} value={s.options.start} onChange={e => set({ options: { ...s.options, start: e.target.value } })}/></label>}
        {!(mkt === "delta" && !dOpt) && <label className="fld">{pos ? "Close on the last day at" : "Close everything at"}<input id="b-end" type="time" {...(mkt === "delta" ? {} : { min: ses.next, max: ses.last })} value={s.options.end} onChange={e => set({ options: { ...s.options, end: e.target.value } })}/></label>}
        <label className="fld" title="At the signal: the last traded price when the signal's candle closes (as Quantman), a stop loss exactly at its level. Next minute's open: stricter — and a stop loss at the open when the price jumped past it">Fills
          <select id="b-fill" value={s.options.fill || "signal"} onChange={e => set({ options: { ...s.options, fill: e.target.value } })}>
            <option value="signal">At the signal price</option><option value="next_open">At the next minute's open (stricter)</option></select></label>
        {(s.cases || []).some(c => (c.adjustments || []).some(a => (a.actions || []).some(x => x.do === "open"))) &&
          <label className="fld" title="When an adjustment opens a new leg (Qubit: Advanced Options). Next minute start: at the next minute's first price. Immediately: at the signal's price">Adjustments open
            <select id="b-adjat" value={s.options.adjust_at || "next"} onChange={e => set({ options: { ...s.options, adjust_at: e.target.value } })}>
              <option value="next">At the next minute's start</option><option value="immediate">Immediately</option></select></label>}
        <label className="fld">Max trades per day<input id="b-max" type="number" min="1" max="100" value={s.options.max_trades_per_day} onChange={e => set({ options: { ...s.options, max_trades_per_day: e.target.value === "" ? "" : Math.round(+e.target.value) } })}/></label>
        {/* owner 2026-12-20: how the cases trade — in sequence (default: one trade at a time, Case 1 first) or in parallel (each case on its own) */}
        {(s.cases || []).length > 1 && <label className="fld" title={s.options.cases === "parallel"
            ? "Each case trades on its own, as if it were its own quant — trades can overlap; max trades a day and daily targets count per case. Backtests and optimizations; Lens Live runs cases one at a time for now"
            : "One trade at a time: at each minute the first case whose entry is true trades (Case 1 first); while a trade is open the other cases wait"}>Cases
          <select id="b-cases" value={s.options.cases || "sequence"} onChange={e => set({ options: { ...s.options, cases: e.target.value } })}>
            <option value="sequence">In sequence — one trade at a time</option><option value="parallel">In parallel — each case on its own</option></select></label>}
      </div>
      <div className="tx-tg"><b>Daily targets</b><small className="muted">the day's closed trades + the open one, in ₹ — when reached, everything closes and no more trades that day</small>
        <TargetPair id="b-daily" units={[["rs", "₹"]]} v={Object.fromEntries(Object.entries(s.options.daily || {}).map(([k, x]) => [k, x == null ? null : { unit: "rs", value: x }]))}
          onChange={t => set({ options: { ...s.options, daily: Object.fromEntries(Object.entries(t).filter(([, x]) => x && x.value !== "").map(([k, x]) => [k, x.value])) } })}/></div>
      {mkt !== "delta" && <div className="tx-tg" id="b-pos"><label className="chk"><input type="checkbox" id="b-pos-on" checked={!!pos}
          onChange={e => set({ options: { ...s.options, positional: e.target.checked ? { days_before: 0 } : null } })}/><b>Positional — hold overnight</b></label>
        {pos ? <label className="fld inl">Close<input id="b-pos-n" type="number" min="0" max="20" value={pos.days_before}
            onChange={e => set({ options: { ...s.options, positional: { days_before: e.target.value === "" ? "" : Math.round(+e.target.value) } } })}/>
            trading days before the expiry <small className="muted">(0 = on the expiry day) — the nearest expiry of the open legs; held to the last day of the test at most</small></label>
          : <small className="muted">Off: intraday — every position is closed at the end time each day.</small>}</div>}
      <label className="chk" id="b-0915"><input type="checkbox" checked={s.options.signal_0915 !== false}
          onChange={e => set({ options: { ...s.options, signal_0915: e.target.checked, ...(e.target.checked ? { start: ses.open } : {}) } })}/>
        <b>Act on the {ses.open} candle, as Quantman</b><small className="muted"> — its 1-minute quants enter at {ses.next}:00 on the {ses.open} candle's close</small></label>
      <small className="muted">{s.options.signal_0915 !== false ? `Signals are read from the ${ses.open} candle's close — the earliest entry is at ${ses.next} (a held positional trade's exits too;`
        : `No signal is read on the ${ses.open} candle's close — the earliest entry is on the ${ses.next} close (a held positional trade's exits too;`}
        {" "}its stop loss works from the open). Fills: at the signal price — the last traded price when the signal's candle closes, a stop loss exactly at its
        level (as Quantman) — or at the next minute's open (stricter). Slippage is set on the result page — type it there and every
        number is worked out again.</small>
    </div>

    {err && <div className="err-box" role="alert" id="b-err">{err}</div>}
    {live ? <div className="row bld-foot"><button type="button" className="ghost" onClick={() => go(`/live/${live}`)}>Cancel</button>
      <span style={{ flex: 1 }}/>
      <input id="b-vnote" placeholder="What did you change? (optional — the changes are listed by themselves)" value={vnote} maxLength={200} onChange={e => setVnote(e.target.value)} style={{ minWidth: 300 }}/>
      <button type="button" className="primary" id="b-save-live" disabled={busy || !data || !lv} onClick={save}>{busy ? "Saving…" : `Save as version ${lv ? lv.version + 1 : ""}`}</button></div>
    : <div className="row bld-foot"><button type="button" className="ghost" onClick={() => window.history.length > 1 ? window.history.back() : go("/quants")}>Cancel</button>
      <span style={{ flex: 1 }}/>
      <small className="muted">Runs as a new quant with its own id.</small>
      <QuantmanBadge strategy={s} id="b-qmok" onFix={n => setS(n)}/>
      <button type="button" className="primary" id="b-run" disabled={busy || !data} onClick={save}>Run backtest</button></div>}
    {toast && <div key={toast.k} className="b-toast" id="b-moved" role="status" aria-live="polite">{toast.text}</div>}
    {sg && <SuggestPop s={s} side={sg} ci={cix} onClose={() => setSg(null)} onAdd={b => { const n = addBlock(s, cix, sg, b), d0 = info.data[s.index], f = fit(period ? withPeriod(n, period, d0, cat) : n, d0, cat); note(s, f); setS(f); }}/>}
    {prune && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setPrune(null)}>
      <div className="modal" role="alertdialog" aria-label="Remove unused indicators" id="b-unused-pop">
        <div className="modal-h"><h3>Remove {prune.length} unused indicator{prune.length > 1 ? "s" : ""}?</h3><button type="button" className="x" onClick={() => setPrune(null)} aria-label="Close">×</button></div>
        <div className="modal-b">
          <p className="note" style={{ marginTop: 0 }}>No entry or exit condition, adjustment, formula, signal or leg reads {prune.length > 1 ? "these" : "this one"}, so the trades stay the same.
            {" "}They are taken out of this quant now; to keep one, close this and use Delete on the others one by one.</p>
          <ul className="unused-list" id="b-unused-list">{prune.map(x => <li key={x.id}><b>{x.name || x.id}</b>
            <span className="muted"> · {KINDS[x.type] ? KINDS[x.type][0].split(" (")[0] : x.type}</span></li>)}</ul></div>
        <div className="modal-f"><button type="button" className="ghost sm" id="b-unused-no" onClick={() => setPrune(null)}>Cancel</button>
          <button type="button" className="primary sm" id="b-unused-ok" onClick={() => { const gone = new Set(prune.map(x => x.id));
            set({ indicators: s.indicators.filter(x => !gone.has(x.id)) }); setPrune(null); }}>OK, remove {prune.length}</button></div>
      </div></div>}
    {modal && <IndicatorModal init={modal.init} cat={cat} data={data} taken={s.indicators.filter((_, k) => k !== modal.i).map(x => x.id)} onClose={() => setModal(null)}
      formulas={info.formulas} onAddMany={items => { set({ indicators: [...s.indicators, ...items] }); setModal(null); }}
      earlier={modal.init ? s.indicators.slice(0, modal.i) : s.indicators}
      onSave={x => { const list = modal.init ? s.indicators.map((y, k) => k === modal.i ? x : y) : [...s.indicators, x];
        // a renamed indicator keeps its conditions and the legs trading its contract: point them at the new id
        const ren = modal.init && modal.init.id !== x.id ? (o => o && o.ind === modal.init.id ? { ...o, ind: x.id } : o) : (o => o);
        const fix = cd => cd && { ...cd, terms: cd.terms.map(t => ({ ...t, left: ren(t.left), right: ren(t.right) })) };
        const fixAdj = as => as && as.map(a => ({ ...a, when: fix(a.when) }));
        const refs = y => y.type === "math" ? (y.expr ? { ...y, expr: y.expr.map(ren) } : { ...y, left: ren(y.left), right: ren(y.right) })
          : y.type === "prev" && modal.init && y.of === modal.init.id ? { ...y, of: x.id } : y.type === "signal" ? { ...y, cond: fix(y.cond) } : y;
        const legs = ls => ls.map(l => l.strike && l.strike.by === "ind" && modal.init && l.strike.ind === modal.init.id
          ? (x.source === "opt" ? { ...l, strike: { by: "ind", ind: x.id }, cp: x.option.cp, expiry: x.option.expiry } : { ...l, strike: { by: "atm" } }) : l);
        set({ indicators: list.map(refs), cases: s.cases.map(cs => ({ ...cs, entry: fix(cs.entry), exit: fix(cs.exit), legs: legs(cs.legs), ...(cs.adjustments ? { adjustments: fixAdj(cs.adjustments) } : {}) })) }); setModal(null); }}/>}
  </div></PairCtx.Provider>);
}
