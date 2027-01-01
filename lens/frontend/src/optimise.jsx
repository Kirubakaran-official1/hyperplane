// Parameter Sweep — the optimiser (owner 2026-11-21: "the most important … I need the probability testing, or the repeater with different
// RSI values, like brute force, to get the best one"; 2026-11-24: "a better name like the top quant companies use", "sections for the
// indicators, the entry and the exit", "a sortable dashboard", "the graph of all the top tests", "a clickable Monte Carlo", "Run opens in
// the next page"). /quants/:id/optimise (?job=<id> shows one sweep, its id S<id>).
// Tick the numbers to vary and give each a range; the engine tests the settings (every combination, or a smart genetic search when there
// are many), ranks them on the first part of the period only and checks the winners on the unseen last part, walks forward through
// time, and re-draws the best one's trades at random (Monte Carlo). A winner becomes a new quant (opened in a new tab); the quant swept
// never changes. The method is in backend app/engine/optimise.py.
import React, { useEffect, useMemo, useState } from "react";
import { api, fmtDT, inr, Info, QuantName, StatusChip, TfRule } from "./ui.jsx";
import { go, markNav } from "./app.jsx";
import { EquityChart, Spark, VsChart, fmtDay } from "./charts.jsx";
import { FinderV2 } from "./finder.jsx";
import { QuantmanBadge } from "./quantman.jsx";
import { LinePick, SecondCard, SecondPick } from "./second.jsx";
import { startJob } from "./queue.jsx";
import { KINDS, mktOf } from "./builder.jsx";
import { AgentSteps } from "./tpl.jsx";
import { summarize, view, withSlippage } from "./stats.js";
import { PremReport } from "./premfind.jsx";              // older per-quant Premium Finder runs still open (the finder itself moved to its own app)

const TF = [1, 3, 5, 10, 15, 30, 45, 60];
const INT = ["period", "fast", "slow", "signal", "shift", "days", "di_length", "adx_smoothing", "length", "atr_length", "amplitude", "conversion", "base", "span",
  "displacement", "k_period", "k_smooth", "d_period", "rsi_period", "stoch_period"];
const PL = { period: "period", multiplier: "multiplier", fast: "fast period", slow: "slow period", signal: "signal period", deviation: "deviation", shift: "candles back",
  days: "days back", di_length: "DI length", adx_smoothing: "ADX smoothing", length: "length", atr_length: "ATR length", amplitude: "amplitude", conversion: "conversion period",
  base: "base period", span: "span B period", displacement: "displacement", k_period: "%K period", k_smooth: "%K smoothing", d_period: "%D period",
  rsi_period: "RSI period", stoch_period: "stochastic period", narrow: "narrow up to %", wide: "wide above %", start: "start", increment: "increment", maximum: "maximum" };
const lc1 = t => /^[A-Z][A-Z]/.test(t) ? t : t[0].toLowerCase() + t.slice(1);     // "No of candles" → "no of candles"; "DI length" stays
const NO_TF = ["cpr", "yesterday", "candle_at"];                        // worked out from the day: no candle interval to vary
const OPS = { above: "is above", below: "is below", crosses_above: "crosses above", crosses_below: "crosses below", at_or_above: "is at or above", at_or_below: "is at or below" };
const UNIT = { pct: "%", pts: "points", rs: "₹" };
export const TARGETS = [["smooth", "Smooth growth (a steady rise, not one big day)"], ["sharpe", "Sharpe ratio (steady profit)"], ["profit", "Profit"],
  ["ratio", "Profit ÷ max drawdown"], ["kelly", "Risk per trade (Kelly)"], ["win_pct", "Winning probability"]];
const MAXV = 10000;                                            // values one number can try (owner 2026-11-24: "no limit for the value")
const dur = m => m < 1 ? "under a minute" : m < 60 ? `about ${Math.round(m)} min` : `about ${Math.floor(m / 60)} h ${Math.round(m % 60)} min`;
const TNAME = { ...Object.fromEntries(TARGETS.map(([k, l]) => [k, l.split(" (")[0]])), score: "Score" };
const fmtT = (t, v) => v == null || !isFinite(v) ? "—" : t === "profit" ? inr(Math.round(v)) : t === "win_pct" ? `${v}%` : v;
// goals in priority order (owner 2026-11-24: "multi-select with priority — steady growth, less drawdown, more profit, good Kelly, good Sharpe,
// fewer trades"): one score out of 100 from each setting's standing on every goal, the 1st goal weighing the most (engine/optimise.py)
const GOALS = [["smooth", "Steady growth"], ["drawdown", "Less drawdown"], ["profit", "More profit"], ["kelly", "Good Kelly"], ["sharpe", "Good Sharpe ratio"],
  ["trades", "Fewer trades"], ["win", "Winning probability"], ["ratio", "Profit ÷ drawdown"]];
const GNAME = Object.fromEntries(GOALS);
const goalsText = g => (g || []).map((k, i) => `${i + 1}. ${GNAME[k]}`).join(" · ");

function GoalPicker({ goals, onChange }) {
  const move = (i, d) => { const g = [...goals]; [g[i], g[i + d]] = [g[i + d], g[i]]; onChange(g); };
  return (
    <div className="fld sw-goals" id="opt-goals"><span>Rank by — your goals, most important first <Info label="About the goals">What "best" means, in strict order (owner's choice). <b>Goal 1
      decides</b>: a setting near the best on goal 1 (within 5 %) always ranks above one that is not. <b>Goal 2</b> only tells apart the settings that are
      that close on goal 1 — again within 5 % of the best — and <b>goal 3</b> then picks the one with the most of it. Nothing else is mixed in; the
      Sharpe ratio only breaks an exact tie. <b>Steady growth</b>: the profit line rises evenly, not by one lucky day. <b>Less drawdown</b>: smaller
      falls from a high. <b>More profit</b>: the most money. <b>Good Kelly</b>: wins big and often enough against the losses. <b>Good Sharpe ratio</b>:
      profit compared with its ups and downs. <b>Fewer trades</b>. <b>Winning probability</b>: the share of trades that win.
      <b>Profit ÷ drawdown</b>: money made for each rupee of fall.</Info></span>
      <div className="goal-list">{goals.map((g, i) => <span key={g} className="goal" data-goal={g}><b>{i + 1}</b>{GNAME[g]}<em>{i === 0 ? "decides" : i === goals.length - 1 ? "then the most" : "within 5 %"}</em>
        <button type="button" aria-label="Higher" disabled={!i} onClick={() => move(i, -1)}>↑</button>
        <button type="button" aria-label="Lower" disabled={i === goals.length - 1} onClick={() => move(i, 1)}>↓</button>
        <button type="button" aria-label="Remove" disabled={goals.length < 2} onClick={() => onChange(goals.filter(x => x !== g))}>×</button></span>)}
        {GOALS.filter(([k]) => !goals.includes(k)).map(([k, l]) => <button key={k} type="button" className="fchip sm" data-add={k} onClick={() => onChange([...goals, k])}>+ {l}</button>)}</div>
    </div>);
}
// owner 2026-12-27 ("I choose more profit at the top and good Kelly, fewer trades, less drawdown at the bottom … more profit with the higher Kelly, with
// less trades and drawdown … interconnect both"): with one aim at the top, the list here = what must ALSO be better than the quant now (engine
// optimise.wins). What is on until the owner changes it, per aim:
const MUST0 = { profit: ["kelly", "trades", "drawdown"], drawdown: ["kelly"], kelly: ["drawdown"], trades: ["kelly"] };
const AIM_NAME = { profit: "More profit", drawdown: "Less drawdown", kelly: "Higher Kelly", trades: "Fewer trades" };
const andList = xs => xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
const mustSay = (k, tg) => k === "trades" && tg && tg.trades ? `around ${tg.trades} trades` : k === "kelly" && tg && tg.kelly != null ? `a Kelly of ${tg.kelly} or more`
  : { kelly: "a higher Kelly", trades: "fewer trades", drawdown: "a smaller worst fall", profit: "more profit", smooth: "steadier growth", sharpe: "a better Sharpe ratio", win: "more winning trades", ratio: "more profit for each rupee of fall" }[k];
const aimText = (f, must) => `${mustSay(f)}${must.length ? ` with ${andList(must.map(k => mustSay(k)))}` : ""}`;
function MustPicker({ focus, must, onChange }) {
  return (
    <div className="fld sw-goals" id="opt-must"><span>And these must be better too <Info label="About these conditions">Your aim at the top is what it improves the most. Every
      condition you tick here must <b>also be better than your quant now</b>: a setting with more profit but a lower Kelly, or with more trades, is refused when you tick
      Good Kelly and Fewer trades. The more you tick, the fewer settings pass. When none passes, the result says so and shows the closest one, with a ✓ or ✗ for each
      condition.</Info></span>
      <div className="goal-list"><span className="goal" data-aim-goal={focus}><b>1</b>{AIM_NAME[focus]}<em>your aim, chosen at the top</em></span>
        {GOALS.filter(([k]) => k !== focus).map(([k, l]) => { const on = must.includes(k);
          return <button key={k} type="button" className={`fchip sm ${on ? "on" : ""}`} aria-pressed={on} data-must={k} onClick={() => onChange(on ? must.filter(x => x !== k) : [...must, k])}>{on ? "✓ " : "+ "}{l}</button>; })}</div>
      <small className="muted" id="opt-must-say">{must.length ? <>It looks for <b>{mustSay(focus)}</b> with <b>{andList(must.map(k => mustSay(k)))}</b>, all compared with your quant now.</>
        : <>Nothing ticked: it looks for {mustSay(focus)} only, while profit, Kelly and the worst fall each stay within 2% of your quant now.</>}</small>
    </div>);
}
// owner 2026-12-15 ("if i choose the less trades … the option to bring the trades count … non mandatory … same for the kelly"): optional
// targets for two goals — empty = as before (engine/optimise.targets)
function GoalTargets({ trades, kelly, gt, onChange }) {
  if (!trades && !kelly) return null;
  const set = (k, v) => onChange({ ...gt, [k]: v });
  return (
    <div className="fld" id="opt-gtargets"><span>Goal targets (optional) <Info label="About the goal targets"><b>Trades around:</b> with Fewer trades, settings
      closest to this many trades in the whole period rank first (not simply the fewest). <b>Kelly at least:</b> with Good Kelly, settings below it are not ranked (0 – 5,
      as the Kelly shown on the results). Leave a box empty for "better than now".</Info></span>
      <div className="row gap">
        {trades && <label className="fld sm"><span>Trades around</span><input id="opt-gt-trades" type="number" min="1" step="1" placeholder="Any"
          value={gt.trades} onChange={e => set("trades", e.target.value)}/></label>}
        {kelly && <label className="fld sm"><span>Kelly at least</span><input id="opt-gt-kelly" type="number" min="0" max="5" step="0.05" placeholder="Any"
          value={gt.kelly} onChange={e => set("kelly", e.target.value)}/></label>}
      </div></div>);
}
const gtBody = (gt, on) => {
  const t = on.trades && +gt.trades >= 1 ? Math.round(+gt.trades) : null, k = on.kelly && gt.kelly !== "" && isFinite(+gt.kelly) ? Math.min(5, Math.max(0, +gt.kelly)) : null;
  return t == null && k == null ? {} : { goal_targets: { trades: t, kelly: k } };
};
const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" }) : "—";
const r4 = v => Math.round(v * 1e4) / 1e4;
const nice = x => { const m = 10 ** Math.floor(Math.log10(Math.max(x, 1e-9))); return [1, 2, 2.5, 5, 10].map(f => f * m).find(s => s >= x) || 10 * m; };

// a fixed time in a condition (owner 2026-11-28: "add the time of day in the manual optimization … from 09:15 to 3:30"): its values are the
// minutes of the session, 0 = 09:15 … 375 = 15:30 (optimise.hhmm on the engine), shown and typed as HH:MM
// round 58: the quant's market sets the day — NSE 09:15 + 375 minutes, MCX 09:00 + 895 (setDay, from the quant's instrument)
const DAY = { t0: 9 * 60 + 15, n: 375, open: "09:15", close: "15:30" };
export const setDay = mkt => Object.assign(DAY, mkt === "delta" ? { t0: 17 * 60 + 30, n: 1440, open: "17:30", close: "17:30" } : mkt === "mcx" ? { t0: 9 * 60, n: 895, open: "09:00", close: "23:55" } : { t0: 9 * 60 + 15, n: 375, open: "09:15", close: "15:30" });
export const hhmm = m => { const t = (DAY.t0 + Math.round(+m)) % 1440; return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
const minOf = x => { const m = /^(\d{1,2}):(\d{2})$/.exec(String(x || "")); const v = m ? +m[1] * 60 + +m[2] - DAY.t0 : NaN; return m ? DAY.n === 1440 ? (v + 1440) % 1440 : Math.min(DAY.n, Math.max(0, v)) : NaN; };
const isTime = k => k.path[k.path.length - 1] === "time";
// a CPR level a condition reads (owner 2026-11-28: "bring the CPR levels for the optimization"): the values are level names, low → high
// (optimise.CPR_LEVELS); Fibonacci has no R4 / S4
export const CPR_LV = ["s4", "s3", "s2", "s1", "bc", "pivot", "tc", "r1", "r2", "r3", "r4"];
export const lvName = v => ({ pivot: "Pivot", tc: "TC", bc: "BC" }[v] || String(v).toUpperCase());
const isLevel = k => k.path[k.path.length - 1] === "out";
// a knob's value as it reads: a candle interval in minutes, a time as HH:MM, a CPR level by name, else the number
const kv = (k, v) => v == null ? "—" : k.path[k.path.length - 1] === "tf" ? `${v}m` : isTime(k) ? hhmm(v) : isLevel(k) ? lvName(v) : v;

// the numbers of a quant that can vary, each with its section (indicators · entry levels · exit levels · legs) and group: indicator
// settings and candle intervals, the numbers in the conditions, stop loss / take profit, the ITM / OTM step and the premium
export function knobsOf(s) {
  setDay(mktOf(null, s.index));
  markNav(s.index);                           // (its times on its own market: NSE · MCX, round 58)
  const nm = id => { const x = s.indicators.find(i => i.id === id); return x ? (x.name || x.id) : id; };
  const opnd = o => !o ? "" : "ind" in o ? `${nm(o.ind)}${o.out && o.out !== "value" ? ` ${o.out}` : ""}` : "num" in o ? String(o.num) : "clock" in o ? "time of day" : o.time || "";
  const out = [], multi = s.cases.length > 1;
  s.indicators.forEach((x, i) => {
    if (x.type === "math" || x.type === "prev") return;                 // built from other items: nothing of their own to vary
    const g = { sec: "ind", grp: x.name || x.id, ind: x.id };
    Object.entries(x.params || {}).filter(([p]) => !(x.type === "stochastic" && p === "k_smooth")).forEach(([p, v]) => typeof v === "number" && out.push({ ...g, path: ["indicators", i, "params", p], label: `${x.name || x.id} · ${lc1((KINDS[x.type] || [0, 0, {}])[2][p] || PL[p] || p)}`, value: v, int: INT.includes(p) }));
    if (!NO_TF.includes(x.type)) out.push({ ...g, path: ["indicators", i, "tf"], label: `${x.name || x.id} · candle interval`, value: x.tf || 1, tf: true });
    const ost = x.source === "opt" && x.option && x.option.strike;                 // an indicator on an option: its strike can vary too
    if (ost && (ost.by === "itm" || ost.by === "otm")) out.push({ ...g, path: ["indicators", i, "option", "strike", "n"], label: `${x.name || x.id} · option ${ost.by.toUpperCase()} steps`, value: ost.n, int: true, n: true });
    if (ost && ost.by === "premium") out.push({ ...g, path: ["indicators", i, "option", "strike", "premium"], label: `${x.name || x.id} · option premium ₹`, value: ost.premium });
    // owner 2026-12-20 ("iteration inside the signal"): every number / time a Signal item compares
    if (x.type === "signal" && x.cond) x.cond.terms.forEach((t, ti) => ["left", "right"].forEach(side => {
      const lab = `${x.name || x.id} · ${side === "left" ? "…" : opnd(t.left)} ${OPS[t.op] || t.op} ${side === "right" ? "…" : opnd(t.right)}`;
      if (t[side] && typeof t[side].num === "number")
        out.push({ sec: "sig", grp: x.name || x.id, path: ["indicators", i, "cond", "terms", ti, side, "num"], value: t[side].num, label: lab });
      if (t[side] && typeof t[side].time === "string" && !isNaN(minOf(t[side].time)))
        out.push({ sec: "sig", grp: x.name || x.id, path: ["indicators", i, "cond", "terms", ti, side, "time"], value: minOf(t[side].time), time: true, int: true, label: lab });
    }));
  });
  s.cases.forEach((c, ci) => {
    const pre = multi ? `${c.name} · ` : "";
    ["entry", "exit"].forEach(w => c[w] && c[w].terms.forEach((t, ti) => ["left", "right"].forEach(side => {
      if (t[side] && typeof t[side].num === "number")
        out.push({ sec: w, grp: multi ? c.name : "", path: ["cases", ci, w, "terms", ti, side, "num"], value: t[side].num,
                   label: `${pre}${w === "entry" ? "Entry" : "Exit"} level: ${side === "left" ? "…" : opnd(t.left)} ${OPS[t.op]} ${side === "right" ? "…" : opnd(t.right)}` });
      if (t[side] && typeof t[side].time === "string" && !isNaN(minOf(t[side].time)))
        out.push({ sec: w, grp: multi ? c.name : "", path: ["cases", ci, w, "terms", ti, side, "time"], value: minOf(t[side].time), time: true, int: true,
                   label: `${pre}${w === "entry" ? "Entry" : "Exit"} time: ${side === "left" ? "…" : opnd(t.left)} ${OPS[t.op]} ${side === "right" ? "…" : opnd(t.right)}` });
      const cx = t[side] && t[side].ind && s.indicators.find(x => x.id === t[side].ind);
      if (cx && cx.type === "cpr" && CPR_LV.includes(t[side].out))
        out.push({ sec: w, grp: multi ? c.name : "", path: ["cases", ci, w, "terms", ti, side, "out"], value: t[side].out, level: true,
                   levels: CPR_LV.filter(l => !((cx.params || {}).category === "fibonacci" && /4$/.test(l))),
                   label: `${pre}${w === "entry" ? "Entry" : "Exit"} level: ${side === "left" ? "…" : opnd(t.left)} ${OPS[t.op]} ${side === "right" ? `CPR level …` : opnd(t.right)}` });
    })));
    c.legs.forEach((l, li) => {
      // a straddle / strangle (legs linked by `pair`): its numbers vary together — one row, the other leg takes the same value ("also")
      const peer = l.pair ? c.legs.findIndex((x, k) => k !== li && x.pair === l.pair) : -1;
      if (peer >= 0 && peer < li) return;
      const lp = peer >= 0 ? `${pre}Legs ${li + 1} + ${peer + 1}` : `${pre}Leg ${li + 1}`;
      const g = { sec: "legs", grp: peer >= 0 ? `${lp} · ${l.action === "sell" ? "Sell" : "Buy"} ${l.strike && l.strike.by === "otm" ? "strangle" : "straddle"} (varied together)`
        : `${lp}${l.segment === "option" ? ` · ${l.action === "sell" ? "Sell" : "Buy"} ${l.cp}` : " · Future"}` };
      const add = (sub, label, value, x = {}) => typeof value === "number" && out.push({ ...g, ...x, path: ["cases", ci, "legs", li, ...sub], label: `${lp} · ${label}`, value,
        ...(peer >= 0 ? { also: [["cases", ci, "legs", peer, ...sub]] } : {}) });
      ["sl", "tp"].forEach(k => l[k] && add([k, "value"], `${k === "sl" ? "stop loss" : "take profit"} (${UNIT[l[k].unit]})`, l[k].value));
      if (l.strike && (l.strike.by === "itm" || l.strike.by === "otm")) add(["strike", "n"], `${l.strike.by.toUpperCase()} steps`, l.strike.n, { int: true, n: true });
      if (l.strike && l.strike.by === "premium") add(["strike", "premium"], "premium ₹", l.strike.premium);
      if (l.reentry) add(["reentry", "times"], "re-entries (times)", l.reentry.times, { int: true, n: true });
      if (l.trail) {                                                    // the trailing stop loss: X, Y — and Book profit P1, P2
        add(["trail", "x"], "trailing: every X % move", l.trail.x);
        add(["trail", "y"], "trailing: stop moves Y %", l.trail.y);
        if (l.trail.book) { add(["trail", "book", "p1"], "book profit: at P1 % profit", l.trail.book.p1); add(["trail", "book", "p2"], "book profit: lock P2 %", l.trail.book.p2, { zero: true }); }
      }
      // owner 2026-12-24 ("bring all the legs … even if there is no value"): what the leg does not have yet — tried by adding it (the quant as it
      // is stays the "now"; optimise.add_missing on the server)
      const miss = (sub, label) => out.push({ ...g, path: ["cases", ci, "legs", li, ...sub], label: `${lp} · ${label}`, value: null, miss: true,
        ...(peer >= 0 ? { also: [["cases", ci, "legs", peer, ...sub]] } : {}) });
      ["sl", "tp"].forEach(k => !l[k] && miss([k, "value"], `${k === "sl" ? "stop loss" : "take profit"} (%)`));
      if (!l.trail) { miss(["trail", "x"], "trailing: every X % move"); miss(["trail", "y"], "trailing: stop moves Y %"); }
    });
    (c.adjustments || []).forEach((a, ai) => a.when && a.when.terms.forEach((t, ti) => ["left", "right"].forEach(side => {
      const lab = `${pre}${a.name || `Adjustment ${ai + 1}`} · ${side === "left" ? "…" : t.left && "leg" in t.left ? `leg ${t.left.leg} ${t.left.field.replace(/_/g, " ")}` : opnd(t.left)} ${OPS[t.op]} ${side === "right" ? "…" : opnd(t.right)}`;
      if (t[side] && typeof t[side].num === "number")
        out.push({ sec: "adj", grp: `${pre}${a.name || `Adjustment ${ai + 1}`}`, path: ["cases", ci, "adjustments", ai, "when", "terms", ti, side, "num"], value: t[side].num, label: lab });
      const ax = t[side] && t[side].ind && s.indicators.find(x => x.id === t[side].ind);
      if (ax && ax.type === "cpr" && CPR_LV.includes(t[side].out))
        out.push({ sec: "adj", grp: `${pre}${a.name || `Adjustment ${ai + 1}`}`, path: ["cases", ci, "adjustments", ai, "when", "terms", ti, side, "out"], value: t[side].out,
                   level: true, levels: CPR_LV.filter(l => !((ax.params || {}).category === "fibonacci" && /4$/.test(l))), label: lab });
      if (t[side] && typeof t[side].time === "string" && !isNaN(minOf(t[side].time)))
        out.push({ sec: "adj", grp: `${pre}${a.name || `Adjustment ${ai + 1}`}`, path: ["cases", ci, "adjustments", ai, "when", "terms", ti, side, "time"], value: minOf(t[side].time),
                   time: true, int: true, label: lab });
    })));
    (c.adjustments || []).forEach((a, ai) => (a.actions || []).forEach((x, xi) => {      // owner 2026-12-20: the legs an adjustment opens
      if (x.do !== "open" || !x.leg) return;
      const l = x.leg, an = `${pre}${a.name || `Adjustment ${ai + 1}`}`, P = ["cases", ci, "adjustments", ai, "actions", xi, "leg"];
      const add = (sub, label, value, ex = {}) => typeof value === "number" && out.push({ sec: "legs", grp: `${an} · new leg`, path: [...P, ...sub], label: `${an} · new leg · ${label}`, value, ...ex });
      ["sl", "tp"].forEach(k => l[k] && add([k, "value"], `${k === "sl" ? "stop loss" : "take profit"} (${UNIT[l[k].unit]})`, l[k].value));
      if (l.trail) {
        add(["trail", "x"], "trailing: every X % move", l.trail.x); add(["trail", "y"], "trailing: stop moves Y %", l.trail.y);
        if (l.trail.book) { add(["trail", "book", "p1"], "book profit: at P1 % profit", l.trail.book.p1); add(["trail", "book", "p2"], "book profit: lock P2 %", l.trail.book.p2, { zero: true }); }
      }
      const miss = (sub, label) => out.push({ sec: "legs", grp: `${an} · new leg`, path: [...P, ...sub], label: `${an} · new leg · ${label}`, value: null, miss: true });
      ["sl", "tp"].forEach(k => !l[k] && miss([k, "value"], `${k === "sl" ? "stop loss" : "take profit"} (%)`));
      if (!l.trail) { miss(["trail", "x"], "trailing: every X % move"); miss(["trail", "y"], "trailing: stop moves Y %"); }
    }));
    const tg = c.targets || {};                                          // the whole trade's stop loss / take profit
    ["sl", "tp"].forEach(k => tg[k] && typeof tg[k].value === "number" && out.push({ sec: "trade", grp: "", path: ["cases", ci, "targets", k, "value"], value: tg[k].value,
      label: `${pre}Trade ${k === "sl" ? "stop loss" : "take profit"} (${UNIT[tg[k].unit]})` }));
    ["sl", "tp"].forEach(k => !tg[k] && out.push({ sec: "trade", grp: "", path: ["cases", ci, "targets", k, "value"], value: null, miss: true, rs: true,
      label: `${pre}Trade ${k === "sl" ? "stop loss" : "take profit"} (₹)` }));
  });
  const o = s.options || {};
  ["sl", "tp"].forEach(k => o.daily && typeof o.daily[k] === "number" && out.push({ sec: "trade", grp: "", path: ["options", "daily", k], value: o.daily[k],
    label: `Daily ${k === "sl" ? "stop loss" : "take profit"} (₹)` }));
  ["sl", "tp"].forEach(k => !(o.daily && typeof o.daily[k] === "number") && out.push({ sec: "trade", grp: "", path: ["options", "daily", k], value: null, miss: true, rs: true, day: true,
    label: `Daily ${k === "sl" ? "stop loss" : "take profit"} (₹)` }));
  if (o.positional && typeof o.positional.days_before === "number")
    out.push({ sec: "trade", grp: "", path: ["options", "positional", "days_before"], value: o.positional.days_before, label: "Positional: days before expiry", int: true, days: true });
  return out;
}

// where an indicator is read directly by the conditions: { entry, exit } (owner 2026-11-24: "the same indicator may be set for the entry and
// not for the exit" — then a setting of it can vary for one side only; the engine gives that side its own copy, optimise.split_scope)
function usedIn(s, id) {
  const hit = o => !!o && (o.ind === id || (o.math && (hit(o.math[0]) || hit(o.math[2]))));
  const side = w => s.cases.some(c => c[w] && c[w].terms.some(t => hit(t.left) || hit(t.right)));
  return { entry: side("entry"), exit: side("exit") };
}

export function applyKnobs(base, knobs, combo) {
  const s = JSON.parse(JSON.stringify(base));
  knobs.forEach((k, j) => [k.path, ...(k.also || [])].forEach(path => { let n = s; path.slice(0, -1).forEach(p => { n = n[p]; }); n[path[path.length - 1]] = isTime(k) ? hhmm(k.values[combo[j]]) : k.values[combo[j]]; }));
  return s;
}

// a ticked knob's first range: around today's value
// what a number the quant does not have yet starts from (owner 2026-12-24): round, usual ranges
const MISS0 = { sl: { from: 10, to: 30, step: 5 }, tp: { from: 20, to: 100, step: 20 }, x: { from: 10, to: 40, step: 10 }, y: { from: 5, to: 20, step: 5 } };
function range0(k) {
  if (k.miss) { const last = k.path[k.path.length - 1], key = last === "value" ? k.path[k.path.length - 2] : last;
    return k.day ? { from: 1000, to: 5000, step: 1000 } : k.rs ? { from: 500, to: 3000, step: 500 } : { ...MISS0[key] }; }
  if (k.tf) { const i = TF.indexOf(k.value); return { tfs: TF.filter((_, j) => Math.abs(j - i) <= 1) }; }
  if (k.n) return { from: 1, to: Math.min(20, Math.max(5, k.value + 2)), step: 1 };
  if (k.time) return { from: Math.max(0, k.value - 30), to: Math.min(DAY.n, k.value + 30), step: 15 };
  if (k.level) { const i = k.levels.indexOf(k.value); return { lv: k.levels.filter((_, j) => Math.abs(j - i) <= 1) }; }     // half an hour either side, every 15 minutes
  if (k.days) return { from: Math.max(0, k.value - 2), to: Math.min(20, k.value + 3), step: 1 };
  // round numbers (owner 2026-11-27: "26, not 25.67 … a multiplier in steps of .2 or .5"): whole steps for periods, levels and % from 2 up,
  // 0.5 / 0.2 for an indicator's multiplier or deviation; from / to are whole steps away from today's value, so it is always tried
  const v = k.value, span = k.int ? Math.max(2, Math.round(v * 0.5)) : Math.max(Math.abs(v) * 0.25, 1);
  const nice2 = x => { const m = 10 ** Math.floor(Math.log10(Math.max(x, 1e-9))); return [1, 2, 5, 10].map(f => f * m).find(t => t >= x - 1e-9) || 10 * m; };
  let step = k.int ? Math.max(1, nice2(span / 5)) : nice2(span / 5);
  if (!k.int && k.sec === "ind") step = Math.abs(v) >= 2 ? Math.max(0.5, Math.round(step * 2) / 2) : Math.max(0.2, Math.round(step * 5) / 5);
  else if (!k.int && Math.abs(v) >= 2) step = Math.max(1, Math.round(step));
  const n = Math.max(1, Math.round(span / step)), lo = r4(v - n * step), hi = r4(v + n * step);
  const floor = k.int ? 1 : (k.sec === "legs" || k.sec === "trade") ? (k.zero ? 0 : step) : null;
  return { from: floor == null ? lo : r4(lo >= floor ? lo : v - Math.floor((v - floor) / step + 1e-9) * step), to: hi, step };
}
function valuesOf(k, r) {
  if (k.tf) return [...(r.tfs || [])].sort((a, b) => a - b);
  if (k.level) return k.levels.filter(l => (r.lv || []).includes(l));
  const out = [], f = +r.from, t = +r.to, st = +r.step;
  if (!(st > 0) || !isFinite(f) || !isFinite(t) || t < f) return out;
  for (let v = f; v <= t + 1e-9 && out.length <= MAXV; v += st) out.push(k.int ? Math.round(v) : r4(v));
  if (k.time) return [...new Set(out.filter(v => v >= 0 && v <= DAY.n))];
  return [...new Set(out)];
}
// owner 2026-12-27 ("most of the quants start to fade in the recent, unseen days … I only need to remove the unseen fade, with more profit and a good
// drawdown"): the search then also reads the unseen days — said plainly, they are no clean test any more
function UnseenFade({ on, set, oos, off }) {
  return <div className="fld uf-box" id="opt-nuf-box"><span>Fade on the unseen days <Info label="About removing the unseen fade">Many settings earn well on the days used to choose and then slow down on the last {oos}% of the
    period. With this on, a setting is kept only when it still earns at least 80% of its earlier pace on those days. Profit, Kelly, the worst fall and everything you ask for are judged over the whole period. An older slow
    stretch is not a reason to refuse a setting, so more profit is kept than with “Remove the fade”.</Info></span>
    <button type="button" id="opt-nuf" className={`fchip uf-b${on && !off ? " on" : ""}`} aria-pressed={on && !off} disabled={off} onClick={() => set(!on)}>{on && !off ? "✓ Remove the unseen fade" : "Remove the unseen fade"}</button>
    {off ? <small className="muted">Not needed with the aim “Remove the fade”: it already looks at every part of the period.</small>
      : on ? <small className="muted" id="opt-nuf-note">The last {oos}% is now used to choose as well, so it is <b>no longer a clean test</b>. Paper-trade the result before you use real money.</small>
      : <small className="muted">Keeps only settings that still earn on the last {oos}% of the period.</small>}</div>;
}
const FOCUS_TXT = { trades: "fewer trades", drawdown: "a smaller worst fall", profit: "more profit", kelly: "a higher Kelly" };
const Seg = ({ id, value, options, onChange }) => <span className="seg sm" id={id}>{options.map(([v, l]) =>
  <button key={v} type="button" data-v={v} className={value === v ? "on" : ""} onClick={() => onChange(v)}>{l}</button>)}</span>;
const PAUSABLE = ["grid", "smart", "genmut", "smartauto", "corrfind"];   // (every kind: each engine saves its place)
const SECS = [["ind", "Indicators"], ["sig", "Signal levels"], ["entry", "Entry levels"], ["exit", "Exit levels"], ["legs", "Legs"], ["adj", "Adjustment levels"], ["trade", "Trade & day"]];

// the Adjustment Research (owner 2026-12-15: "the money from the adjustment legs … all the research in my control"): the families it may add
const ADJ_FAMS = [["reverse", "Reverse trade", "The trade turns against you soon after the entry, or closes without a big profit and the trend turns: a small opposite trade with its own stop loss, target and time limit."],
  ["quick", "Quick exit", "The trade is still not working some minutes after the entry: close it."],
  ["scale", "Scaling", "The trade runs your way: a buyer adds 1 more lot (twice in the pyramid); a writer adds the trend-side buy. Never adds to a losing trade."],
  ["repair", "Straddle / strangle repair", "One side hits its stop loss: sell it again at the money, roll the other side in, close the other side too, or buy a wing while a side is tested."]];
const ADJ_PAIR = ["straddle_sell", "strangle_sell", "iron_condor"];

function Setup({ q, info, onStarted, lim, list, pre: preJob, corr, adj }) {
  const knobs = useMemo(() => knobsOf(q.strategy), [q]);
  const pre = useMemo(() => preJob ? prefillOf(preJob, q, knobs) : null, [preJob, q, knobs]);
  // the non-correlated finder (owner 2026-12-13: "a button to bring the non-correlated strategy against the quant … one more page … the same
  // budget … remove the unwanted indicator and add others by the mutation … a good steady strategy, the most non-correlated, in the same
  // segment and type"): the genetic mutation with the reference quants' daily P&L in its number — legs, strike and expiry never change, so the
  // type stays; the references are this instrument's quants only
  const finder = !!(corr || (pre && pre.corr));
  const [refs, setRefs] = useState(pre && pre.corr ? pre.corr.refs : [q.id]), [ct, setCt] = useState(pre && pre.corr ? pre.corr.target : 0.3);
  const [mine, setMine] = useState(null), [rs, setRs] = useState("");
  // the finder's questions (results.jsx CorrAsk → the address; Edit → the request): the period and Math (off unless asked)
  const ask = corr && typeof corr === "object" ? corr : (pre && pre.corr) || {};
  const [pf, setPf] = useState(ask.from || q.strategy.from), [pt, setPt] = useState(ask.to || q.strategy.to);
  useEffect(() => { if (finder) api("/api/quants").then(x => setMine(x.filter(y => y.idx === q.strategy.index))).catch(() => setMine([])); }, [finder]);
  const [on, setOn] = useState(pre ? pre.on : {}), [rg, setRg] = useState(pre ? pre.rg : {}), [scope, setScope] = useState(pre ? pre.scope : {});
  const [goals, setGoals] = useState(pre ? pre.goals : ["smooth", "drawdown", "profit"]), [slip, setSlip] = useState(pre ? pre.slip : String((q.strategy.options || {}).slippage_pct || 0));
  const [method, setMethod] = useState(pre && pre.method !== "premfind" ? pre.method : corr ? "genmut" : adj ? "adjres" : "auto"), [budget, setBudget] = useState(pre ? pre.budget : 300), [oos, setOos] = useState(pre ? pre.oos : 30), [minT, setMinT] = useState(pre ? pre.minT : 20);
  // "Only better than now" is ticked by default for every search type (owner 2026-11-27)
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false), [onlyBetter, setOnlyBetter] = useState(pre ? pre.onlyBetter : true), [recent, setRecent] = useState(pre ? pre.recent : 20);
  // the smart optimizer (owner 2026-11-27): how many settings it may test in all, and which of its steps may run
  const [sb, setSb] = useState(pre && pre.sbudget ? pre.sbudget : finder && ask.sb ? Math.min(ask.sb, lim.combos) : Math.min(100000, lim.combos)), [allow, setAllow] = useState({ remove: true, add: true, target: true, ind: true, math: true, focus: "both", ...(pre && pre.allow ? pre.allow : {}), ...(finder ? { math: !!ask.math } : {}) });
  const isGm = method === "genmut";                                         // the genetic mutation (owner 2026-11-29): it builds the quant
  const isSmart = method === "smartauto" || isGm;                           // (both choose the numbers themselves: the same budget, aim, checks)
  const isAr = method === "adjres";                                          // the Adjustment Research: the quant stays, ready-made adjustments are added
  const pairOk = ADJ_PAIR.includes(kindOf(q.strategy));
  const fitFams = ADJ_FAMS.map(f => f[0]).filter(f => f !== "repair" || pairOk);
  const [af, setAf] = useState(pre && pre.adjFocus ? pre.adjFocus : adj && adj !== "all" && fitFams.includes(adj) ? [adj] : fitFams);
  const [ab, setAb] = useState(pre && pre.abudget ? pre.abudget : Math.min(20000, lim.combos)), [ash, setAsh] = useState(pre && pre.adjShares ? pre.adjShares : {});
  // owner 2026-12-15: "under the adjustment, the option for the mutation or the optimization" — after the ready-made search, the Optimization removes
  // what the adjustments do not need and tunes every adjustment number; the Mutation adds indicator conditions (with or without Math) to the adjustment
  const [am, setAm] = useState(pre && pre.adjMode ? pre.adjMode : "ready");
  // owner 2026-12-15 (round 3): "a reversal only after the main trade closes — then I can re-use the same fund"; and the research reads the quant's
  // own adjustments first ("it must sense my existing reversal, not create a new one")
  const [aw, setAw] = useState(pre && pre.adjWhen ? pre.adjWhen : "after"), [own, setOwn] = useState(null);
  const [tfOn, setTfOn] = useState(!!(pre && pre.tfSame)), [tfPct, setTfPct] = useState(pre && pre.tfSame ? pre.tfSame : 80);   // the timeframe rule
  // a second script (owner 2026-12-16): another index / stock / commodity the research may read in a few conditions — not the manual optimizer
  const [sec, setSec] = useState(pre && pre.second ? pre.second : null), [secBad, setSecBad] = useState("");
  const secOn = !!sec && (isSmart || isAr), secAm = secOn && isAr && am !== "mutate";
  const [ln, setLn] = useState(pre && pre.lines ? pre.lines : "both");         // the price lines the search reads: the index, its future, or both (2026-12-31)
  const secBody = { ...(secOn ? { second: sec } : {}), lines: ln };
  const tfBody = tfOn ? { tf_same: tfPct } : {};
  useEffect(() => { if (isAr && own == null) api(`/api/quants/${q.id}/adjustments`).then(x => setOwn(x.units || [])).catch(() => setOwn([])); }, [isAr, q.id]);
  const shTot = af.reduce((a, f) => a + (ash[f] != null && ash[f] !== "" ? +ash[f] : 100 / Math.max(1, af.length)), 0) || 1;
  const shOf = f => Math.round(100 * (ash[f] != null && ash[f] !== "" ? +ash[f] : 100 / Math.max(1, af.length)) / shTot);
  // "Still strong lately" (owner 2026-11-27: "recent trades are not faded — give a better name"), ticked by default
  const [noFade, setNoFade] = useState(pre && pre.noFade != null ? pre.noFade : true);
  const [aim, setAim] = useState(pre && pre.aim ? pre.aim : "better");
  const [nuf, setNuf] = useState(!!(pre && pre.nuf));                        // remove the fade on the unseen days only (owner 2026-12-27)
  const [bySteps, setBySteps] = useState(!!(pre && pre.steps));             // step by step with both engines (owner 2026-12-26)
  const [gt, setGt] = useState(pre && pre.gt ? pre.gt : { trades: "", kelly: "" });
  // one aim at the top (fo) → the list below is what must also be better; "Remove the fade" has its own ranking
  const fo = (isSmart || (isAr && am !== "ready")) && aim.startsWith("f:") ? aim.slice(2) : null, fadeAim = !finder && (isSmart || (isAr && am !== "ready")) && aim === "fade";
  const [mustBy, setMustBy] = useState(pre && pre.must && pre.aim.startsWith("f:") ? { [pre.aim.slice(2)]: pre.must } : {});
  const must = fo ? mustBy[fo] || MUST0[fo] : [], setMust = v => setMustBy({ ...mustBy, [fo]: v });
  const gList = fo ? [fo, ...must] : fadeAim ? [] : goals, gOn = { trades: gList.includes("trades"), kelly: gList.includes("kelly") };
  const nufOn = nuf && !fadeAim, nufBody = nufOn ? { no_unseen_fade: true } : {};
  const nufBox = <UnseenFade on={nuf} set={setNuf} oos={+oos} off={fadeAim}/>;
  const aimBody = { aim: fadeAim ? "fade" : "better", ...(fo ? { focus: fo, must } : {}) };
  const foNote = fo && finder ? <small className="muted" data-focus-note>Among the quants that move on their own, it prefers {FOCUS_TXT[fo]}{must.length ? <> and asks for <b>{andList(must.map(k => mustSay(k)))}</b> than your quant now</> : ""}. Change this in “And these must be better too” below.</small>
    : fo && <small className="muted" data-focus-note>Improves this the most: {FOCUS_TXT[fo]}. {must.length ? <>It must also bring <b>{andList(must.map(k => mustSay(k)))}</b></> : "Nothing else must improve"} — change
    this in “And these must be better too” below. Profit, Kelly and the worst fall are never more than 2% worse than now.</small>;
  const both = useMemo(() => Object.fromEntries(q.strategy.indicators.map(x => { const u = usedIn(q.strategy, x.id); return [x.id, u.entry && u.exit]; })), [q]);
  const chosen = knobs.map((k, i) => on[i] ? { ...k, values: valuesOf(k, rg[i] || range0(k)), scope: (k.ind && both[k.ind] && scope[i]) || "both" } : null).filter(Boolean);
  const total = chosen.reduce((a, k) => a * Math.max(1, k.values.length), chosen.length ? 1 : 0);
  // the time: loading + testing + the report, each measured on this quant's earlier optimizations (timeModel; every combination runs on
  // the Rust sweep, the smart search on the Python engine). Auto: every combination when that fits the admin's limits, else the smart search
  const mg = timeModel(list, info, "grid"), ms = timeModel(list, info, "smart");
  const eg = estOf(mg, total), gridMins = eg.all / 60, autoGrid = !(total > lim.combos || gridMins > lim.hours * 60);
  const smart = method === "smart" || (method === "auto" && !autoGrid);
  const tests = smart ? Math.min(budget, total) : total, smartN = Math.min(+budget || 0, total), es = estOf(ms, smartN);
  const est = smart ? estOf(ms, tests) : eg, mins = est.all / 60, mUsed = smart ? ms : mg;
  const tooMany = !isSmart && !isAr && ((!smart && total > lim.combos) || (smart && budget > lim.combos)), tooLong = !isSmart && !isAr && chosen.some(k => k.values.length > MAXV);
  // the smart optimizer's time: the grids on the Rust sweep (its budget) + a few hundred quick tests + three reports
  const lastSmart = (list || []).find(x => x.status === "done" && x.summary && x.summary.auto_phases && (x.method === "genmut") === isGm);
  const esm = estOf(mg, sb), ap = lastSmart && lastSmart.summary.auto_phases;
  // the genetic mutation's search runs in Rust (round 66): preparing (every gene worked out once + its check) · the search (its share of
  // the budget at this quant's measured pace) · the final tuning and the report — from this quant's last such run, else a first estimate
  const lastGmR = isGm ? (list || []).find(x => x.status === "done" && x.method === "genmut" && x.summary && x.summary.auto_phases && x.summary.auto_phases.rust_search != null) : null;
  const gp = lastGmR && lastGmR.summary.auto_phases;
  const gmRate = gp ? Math.max(1, 0.85 * gp.budget / Math.max(0.1, gp.rust_search)) : 1000;
  const gmPrep = gp ? gp.load + (gp.rust_plan || 0) : esm.load + 30, gmSearch = 0.85 * (+sb || 0) / gmRate;
  const gmRest = gp ? Math.max(5, gp.total - gp.load - (gp.rust_plan || 0) - gp.rust_search) * Math.max(0.3, sb / (gp.budget || sb)) : 0.15 * esm.test + esm.report + 2 * mg.rb + 20;
  const smartAll = isGm ? gmPrep + gmSearch + gmRest : ap ? ap.load + (ap.total - ap.load) * Math.max(0.3, sb / (ap.budget || sb)) : esm.all + 30 + 2 * mg.rb;
  // (one grid a way: a report each; Optimization / Mutation: half the budget in quick tests on the cores — measured on Q193: optimization
  // ~600 a second, mutation ~250 — then the final grid)
  const lastAr = (list || []).find(x => x.status === "done" && x.method === "adjres" && x.summary && x.summary.adj_secs && (x.adj_mode || "ready") === am && x.budget);
  const ea = estOf(mg, +ab || 0), arAll = lastAr ? lastAr.summary.adj_secs * Math.max(0.3, (+ab || 0) / lastAr.budget)
    : ea.load + ea.test + 8 * ea.report + 10 + (am === "mutate" ? 0.5 * (+ab || 0) / 250 + 2 * mg.rb + 40 : am === "optimize" ? 0.5 * (+ab || 0) / 600 + 2 * mg.rb + 40 : 0);
  const overTime = (isAr ? arAll / 60 : isSmart ? smartAll / 60 : mins) > lim.hours * 60;
  const start = async () => {
    setBusy(true); setErr("");
    try {
      const r = await startJob(`/api/quants/${q.id}/optimise`, isAr
        ? { knobs: [], method: "adjres", budget: +ab, goals, slippage_pct: +slip || 0, oos_pct: +oos, min_trades: +minT, only_better: onlyBetter, recent_pct: +recent,
          no_fade: noFade, adj_focus: af, adj_shares: Object.fromEntries(af.filter(f => ash[f] != null && ash[f] !== "").map(f => [f, Math.round(+ash[f])])),
          adj_mode: am, adj_math: allow.math !== false, adj_when: aw, allow, ...aimBody, ...nufBody, ...gtBody(gt, gOn), ...tfBody, ...secBody }
        : isSmart
        ? { knobs: [], method: isGm ? "genmut" : "smartauto", budget: +sb, allow, goals, slippage_pct: +slip || 0, oos_pct: +oos, min_trades: +minT, only_better: onlyBetter, recent_pct: +recent, no_fade: noFade, ...aimBody, ...nufBody,
          ...(bySteps && !finder ? { steps: true } : {}), ...(finder ? { corr_refs: refs, corr_target: +ct, period_from: pf, period_to: pt } : {}), ...gtBody(gt, gOn), ...tfBody, ...secBody }
        : { knobs: chosen.map(k => ({ path: k.path, values: k.values, label: (k.label || "").slice(0, 300), scope: k.scope, also: k.also || [], ...(k.miss ? { create: true } : {}) })),
          method: method === "auto" ? (smart ? "smart" : "grid") : method, goals, slippage_pct: +slip || 0, budget: +budget, oos_pct: +oos, min_trades: +minT,
          only_better: onlyBetter, recent_pct: +recent, no_fade: noFade, ...nufBody, ...gtBody(gt, gOn) });
      if (r) onStarted(r.id, r.queued);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const tick = (i, v) => { setOn({ ...on, [i]: v }); if (v && !rg[i]) setRg({ ...rg, [i]: range0(knobs[i]) }); };
  const setR = (i, patch) => setRg({ ...rg, [i]: { ...(rg[i] || range0(knobs[i])), ...patch } });
  const row = (k, i) => { const r = rg[i] || range0(k), n = on[i] ? valuesOf(k, r).length : 0, short = k.sec === "ind" ? k.label.replace(/^.*· /, "") : k.label.replace(/^.*?· /, k.sec === "legs" || k.sec === "adj" ? "" : "$&").replace(/^(Entry|Exit) (level|time): /, "");
    return <div key={i} className={`sw-row ${on[i] ? "on" : ""}`} data-knob={k.path.join(".")}>
      <input type="checkbox" className="q-pick" aria-label={`Try different values of ${k.label}`} checked={!!on[i]} disabled={!on[i] && chosen.length >= 8} onChange={e => tick(i, e.target.checked)}/>
      <span className="sw-l" title={k.label}>{short}</span><span className="sw-now">{k.miss ? <i className="muted" title="Your quant has no such number now — ticked, every value is tried by adding it; your quant as it is stays the comparison">not set</i> : k.tf ? `${k.value} min` : k.time ? hhmm(k.value) : k.level ? lvName(k.value) : k.value}</span>
      <span className="sw-r">{on[i] ? (k.tf ? <span className="tf-pick">{TF.map(t => <button key={t} type="button" className={`fchip ${(r.tfs || []).includes(t) ? "on" : ""}`}
          onClick={() => setR(i, { tfs: (r.tfs || []).includes(t) ? r.tfs.filter(x => x !== t) : [...(r.tfs || []), t] })}>{t < 60 ? `${t}m` : "1h"}</button>)}</span>
        : k.level ? <span className="tf-pick lv-pick">{k.levels.map(l => <button key={l} type="button" data-lv={l} className={`fchip ${(r.lv || []).includes(l) ? "on" : ""}`}
            onClick={() => setR(i, { lv: (r.lv || []).includes(l) ? r.lv.filter(x => x !== l) : [...(r.lv || []), l] })}>{lvName(l)}</button>)}</span>
        : k.time ? <span className="rng rng-time"><input type="time" {...(DAY.n === 1440 ? {} : { min: DAY.open, max: DAY.close })} value={hhmm(r.from)} onChange={e => e.target.value && setR(i, { from: minOf(e.target.value) })} aria-label="From"/>→
          <input type="time" {...(DAY.n === 1440 ? {} : { min: DAY.open, max: DAY.close })} value={hhmm(r.to)} onChange={e => e.target.value && setR(i, { to: minOf(e.target.value) })} aria-label="To"/>every
          <input type="number" step="1" min="1" value={r.step} onChange={e => setR(i, { step: e.target.value })} aria-label="Step in minutes"/>min</span>
        : <span className="rng"><input type="number" step="any" value={r.from} onChange={e => setR(i, { from: e.target.value })} aria-label="From"/>→
          <input type="number" step="any" value={r.to} onChange={e => setR(i, { to: e.target.value })} aria-label="To"/>step
          <input type="number" step="any" min="0" value={r.step} onChange={e => setR(i, { step: e.target.value })} aria-label="Step"/></span>)
        : <span className="muted small">{k.miss ? "not added" : `stays ${k.tf ? `${k.value} min` : k.time ? hhmm(k.value) : k.level ? lvName(k.value) : k.value}`}</span>}</span>
      <span className="sw-scope">{on[i] && k.ind && both[k.ind] && <Seg value={scope[i] || "both"} onChange={v => setScope({ ...scope, [i]: v })}
        options={[["both", "Entry + exit"], ["entry", "Entry only"], ["exit", "Exit only"]]}/>}</span>
      <span className={`sw-n ${n > MAXV ? "down" : ""}`}>{on[i] ? `${n.toLocaleString("en-IN")} values` : ""}</span></div>; };
  const kindCard = (!finder && <div className="card c-pad opt-kind" id="opt-kind">
      <span className="muted small">How to optimize</span>
      <Seg id="opt-type" value={isAr ? "ar" : isGm ? "gm" : isSmart ? "smart" : "manual"} onChange={v => setMethod(v === "ar" ? "adjres" : v === "gm" ? "genmut" : v === "smart" ? "smartauto" : "auto")}
        options={[["smart", "Genetic optimization: it chooses"], ["gm", "Genetic mutation: the most powerful"], ["ar", "Adjustment research"], ["manual", "I choose the numbers"]]}/>
      <span className="muted small">{isAr ? "Your entry, exit and legs stay exactly as they are. It reads your own adjustments first and works on them, tries ready-made ones instead of yours or adds them (a reverse trade, a quick exit, scaling, a straddle repair), then — if you choose — the Optimization or the Mutation on the adjustments."
        : isGm ? "It builds the quant: adds, removes and replaces conditions and indicators (hundreds of ready-made formulas), AND / OR, levels, numbers, stop loss and trailing — lakhs of quants, then the best of the best."
        : isSmart ? "It removes the conditions that give little value, tunes your numbers in round values, and adds a filter or a target only when really needed."
        : "Tick the numbers to try and give each a range."}</span>
    </div>);
  return (<>
    {pre && <div className="note" id="opt-from">Filled in from <b>O{pre.id}</b> — change anything, then Optimize. O{pre.id} stays as it is; this runs as a new optimization.
      {pre.miss ? ` ${pre.miss} number${pre.miss > 1 ? "s" : ""} of O${pre.id} could not be found in the quant and ${pre.miss > 1 ? "are" : "is"} left out.` : ""}
      {pre.rebuilt ? ` ${pre.rebuilt} value list${pre.rebuilt > 1 ? "s were" : " was"} not evenly spaced and became a range — check from → to, step.` : ""}</div>}
    {finder && <div className="card c-pad" id="opt-corr-set">
      <div className="c-h"><h3>1 · Stay uncorrelated with</h3><span className="chip" id="opt-corr-n">{refs.length} of 10</span>
        <Info label="How the finder works">It looks for a good, steady quant that wins and loses on other days than the ones you tick here. "Correlation" is measured day by day and week by week, and the
          higher of the two counts. The strike, premium, expiry, lots and legs never change, so the new quant is the same instrument and the same type (for example a CE buy). Two
          quants with a low correlation rarely lose at the same time, so together they fall less.</Info></div>
      <small className="muted">Quants of {q.strategy.index} only (the same instrument). This quant is ticked; add your others on {q.strategy.index} to stay away from all of them.</small>
      <div className="row" style={{ gap: 8, margin: "8px 0", flexWrap: "wrap", alignItems: "center" }}>
        <input type="search" id="opt-corr-q" placeholder="Search your quants" value={rs} onChange={e => setRs(e.target.value)} style={{ maxWidth: 260 }}/>
        <span className="muted small">At most</span>
        <span className="seg sm" id="opt-corr-t">{[[0.2, "0.2 · very different"], [0.3, "0.3 · different"], [0.5, "0.5 · somewhat"]].map(([v, l]) =>
          <button key={v} type="button" data-ct={v} className={+ct === v ? "on" : ""} onClick={() => setCt(v)}>{l}</button>)}</span>
        <Info label="The correlation target">0 = no link between the two quants' days, 1 = they win and lose on the same days. 0.3 or less is a good mix; 0.2 is stricter
          (fewer quants reach it); 0.5 allows some link.</Info></div>
      <div className="corr-pick" id="opt-corr-list">{mine == null ? <span className="muted small">Getting your quants…</span>
        : mine.filter(y => !rs || `Q${y.id} ${y.name}`.toLowerCase().includes(rs.toLowerCase())).slice(0, 200).map(y => { const on = refs.includes(y.id);
          return <label key={y.id} className={`corr-q ${on ? "on" : ""}`} data-ref={y.id}><input type="checkbox" checked={on} disabled={!on && refs.length >= 10}
            onChange={e => setRefs(e.target.checked ? [...refs, y.id] : refs.filter(z => z !== y.id))}/><b>Q{y.id}</b><span>{y.name}</span>{y.id === q.id && <em className="chip">this quant</em>}</label>; })}</div>
      {!refs.length && <div className="err-box">Tick at least one quant to stay uncorrelated with.</div>}
      <div className="row cf-per" style={{ gap: 12, marginTop: 8, flexWrap: "wrap", alignItems: "center" }} id="opt-corr-period">
        <span className="muted small">Period</span>
        <input type="date" id="opt-corr-from" value={pf} onChange={e => setPf(e.target.value)} aria-label="From"/>→
        <input type="date" id="opt-corr-to" value={pt} onChange={e => setPt(e.target.value)} aria-label="To"/>
        <label className="chk"><input type="checkbox" id="opt-corr-math" checked={allow.math !== false} onChange={e => setAllow({ ...allow, math: e.target.checked })}/><span>Use Math formulas too</span></label></div>
      <p className="note" id="opt-corr-how" style={{ marginBottom: 0 }}><b>First it looks in different places:</b> each look starts from another idea on your quant's own legs (a trend, a breakout, a dip) and builds a whole quant
        from it. <b>Then it makes the best one better</b>, tuning and trying new ideas in turns. A step is kept only when the two quants together become better. You get the pick and up to 10 other
        quants, each moving on its own.</p>
    </div>}
    {kindCard}
    {(isSmart || isAr) && <div className="card c-pad"><LinePick id="ln" index={q.strategy.index} from={finder ? pf : q.strategy.from} to={finder ? pt : q.strategy.to} value={ln} onChange={setLn}/>
      <div className="row ln-pick" style={{ marginTop: 8 }}><span className="muted small">This quant</span><QuantmanBadge strategy={q.strategy} id="opt-qmok"/>
        <small className="muted">A part Quantman does not have stays in every result: fix it first with Copy and edit → Match Quantman.</small></div></div>}
    {(isSmart || isAr) && <SecondPick id="sec" index={q.strategy.index} quantId={q.id} from={finder ? pf : undefined} to={finder ? pt : undefined} value={sec} onBad={setSecBad}
      onChange={v => { setSec(v); if (v && isAr && am !== "mutate") setAm("mutate"); }}
      note={isAr ? (am === "mutate" ? "In the adjustment research the second script is used by the Mutation: it may add conditions on it to when your adjustments open and close (your entry, exit and legs stay as they are)."
        : "In the adjustment research the second script is used by the Mutation — choose “Mutation” below, or remove the second script.") : null}/>}
    {isGm && <div className="card c-pad" id="opt-gm">
      <div className="c-h"><h3>{finder ? "2 · The search" : "1 · The genetic mutation"}</h3>
        <Info label="How the genetic mutation works">Your budget plans the search, and it stops wherever the budget runs out. <b>1 · Explore (about 60%):</b> groups of quants evolve
          side by side — each new quant is a copy of a good one with random changes (a condition added, removed or replaced, AND or OR, above or below, a level, an
          indicator's numbers, the stop loss or trailing), or a mix of two good ones; the changes grow bigger while a group is stuck, new random quants keep arriving,
          and the best move between the groups. Conditions read your indicators, common ones and hundreds of ready-made formulas (gap, EMA width, Bollinger width,
          RSI ÷ %B …), always "above" or "below" a level taken from the ranked days. <b>2 · Refine (about 25%):</b> the most different best quants are walked step by step
          — a better neighbour: a step there; none: other neighbours, then a step back to try another way. <b>3 · Tune (the rest):</b> the winner's numbers on the fast
          engine, then re-run as an ordinary backtest. Every choice is made on the ranked days only; the unseen days check the finalists. It never changes the strike,
          premium, expiry, lots, legs, re-entries or adjustments.</Info></div>
      <div className="fld"><span>What to aim for <Info label="What to aim for"><b>Better in every way:</b> more profit, the same Kelly or better, no bigger fall, no recent
        fade. <b>Remove the fade:</b> a quant that earns at the same pace in every part of the period. <b>Fewer trades · Less drawdown · More profit · Higher Kelly:</b>
        improve that one the most; what else must be better is ticked under "And these must be better too" below.</Info></span>
        <span className="seg sm seg-wrap" id="opt-gm-aim">{[["better", "Better in every way"], ["f:trades", "Fewer trades"], ["f:drawdown", "Less drawdown"], ["f:profit", "More profit"], ["f:kelly", "Higher Kelly"], ["fade", "Remove the fade — steady in every part"]].filter(([v]) => !finder || v !== "fade").map(([v, l]) =>
          <button key={v} type="button" data-aim={v} className={aim === v ? "on" : ""} onClick={() => setAim(v)}>{finder && v === "better" ? "The best beside your quant" : l}</button>)}</span>
        {foNote}{fadeAim && <small className="muted">Ranked by steadiness over the whole period (60%), with profit and the worst fall (20% each).</small>}</div>
      {nufBox}
      <div className="fld"><span>Quants it may try in all <Info label="About the budget">Every quant tried is a full backtest. More lets it explore more ways; 1 lakh is a
        good start, 10 lakh and more go deeper. The time is shown below.</Info></span>
        <span className="row" style={{ gap: 6, flexWrap: "wrap" }} id="opt-gm-sb">{[[100000, "1 L"], [500000, "5 L"], [1000000, "10 L"], [2000000, "20 L"], [5000000, "50 L"], [10000000, "1 Cr"]]
          .filter(([v]) => v <= lim.combos).map(([v, l]) => <button key={v} type="button" data-sb={v} className={`fchip ${+sb === v ? "on" : ""}`} onClick={() => setSb(v)}>{l}</button>)}</span></div>
      {!finder && <StepsTick on={bySteps} set={v => { setBySteps(v); if (v && !(+slip > 0)) setSlip(String(slipFor(q.strategy))); }} small={+sb < 20000}/>}
      {/* owner 2026-12-05: "check boxes — add indicators and add indicators with Math; today it forcefully mutates with the Math" */}
      <div className="fld"><span>What it may change <Info label="What it may change"><b>Both</b> (the usual): the Entry and the Exit. <b>Exit only</b>: your Entry
        stays exactly as it is — it works only on the Exit's conditions, the stop loss, the trailing stop, the targets and the indicators only the
        Exit reads. <b>Entry only</b>: the Exit, stop loss, trailing and targets stay yours — it works only on the Entry's conditions and the
        indicators only the Entry reads.</Info></span>
        <span className="seg sm" id="opt-gm-focus">{[["both", "Both"], ["entry", "Entry only"], ["exit", "Exit only"]].map(([v, l]) =>
          <button key={v} type="button" data-focus={v} className={(allow.focus || "both") === v ? "on" : ""} onClick={() => setAllow({ ...allow, focus: v })}>{l}</button>)}</span></div>
      <div className="fld"><span>What it may add <Info label="What it may add"><b>Add indicators:</b> it adds, removes and replaces plain indicators (RSI, Super Trend,
        ADX, CPR …) in the Entry and the Exit. <b>Add indicators with Math:</b> also the ready-made formulas and new formulas it builds from the indicators' values
        (e.g. two Super Trend sides added together) — in the Entry, the Exit or both, as you choose. Untick it for plain indicators only. <b>More indicators:</b> the same indicators and
        formulas with many more settings (RSI 5 / 7 / 21 / 28, more average pairs, Super Trend, Bollinger and MACD settings …) on the 1, 3, 5 and 15-minute candles: about three times as many
        to build from. It needs a bigger budget to look through them all, so choose 10 lakh or more. Either way it also tries your stop loss and trailing numbers, more often
        when they help, and at the end it leaves out an indicator <b>only when the quant loses nothing without it</b>.</Info></span>
        <div className="sw-allow" id="opt-gm-allow">
          <label className="chk"><input type="checkbox" data-allow="ind" checked={allow.ind !== false} onChange={e => setAllow({ ...allow, ind: e.target.checked, math: e.target.checked && allow.math !== false })}/><span>Add indicators</span></label>
          <label className="chk"><input type="checkbox" data-allow="math" checked={allow.ind !== false && allow.math !== false} disabled={allow.ind === false} onChange={e => setAllow({ ...allow, math: e.target.checked })}/><span>Add indicators with Math</span></label>
          {allow.ind !== false && allow.math !== false && <span className="row" style={{ gap: 6, alignItems: "center" }}><span className="muted small">Math in</span>
            <span className="seg sm" id="opt-gm-mside">{[["entry", "the Entry"], ["exit", "the Exit"], ["both", "both"]].map(([v, l]) =>
              <button key={v} type="button" data-mside={v} className={(allow.math_side || "both") === v ? "on" : ""} onClick={() => setAllow({ ...allow, math_side: v })}>{l}</button>)}</span></span>}
          <label className="chk"><input type="checkbox" data-allow="more" id="opt-gm-moreind" checked={allow.ind !== false && !!allow.more} disabled={allow.ind === false} onChange={e => setAllow({ ...allow, more: e.target.checked })}/><span>More indicators</span></label>
        </div>
        <TfRule id="opt-gm-tf" on={tfOn} pct={tfPct} setOn={setTfOn} setPct={setTfPct}/>
        {allow.ind === false && <span className="note" id="opt-gm-noind">The genetic mutation builds the quant by adding indicators — tick “Add indicators”. To tune only your own numbers, choose the genetic optimization.</span>}</div>
    </div>}
    {isAr && <div className="card c-pad" id="opt-adj">
      <div className="c-h"><h3>1 · The adjustments to work on</h3><span className="chip" id="opt-adj-n">{af.length} of {fitFams.length}</span>
        <Info label="How the adjustment research works">Your quant's entry, exit and legs never change. <b>Your own adjustments come first:</b> it reads them (shown below)
          and, for each family you tick, searches your own adjustment's numbers as they are, then tries each ready-made one <i>instead of yours</i> — never a second
          one on top of yours. A family you have none of gets the ready-made ones added. Each way's numbers are searched on the fast engine (every combination,
          checked against the normal backtest) within its share of the budget; the best of each family, then all of them together. Then, if you choose, the
          <b> Optimization</b> or the <b>Mutation</b> works on the adjustments with every option of the real ones, and the result page is the optimizer's own: the
          ranking, your quant against the researched one, the checks against luck — plus what the adjustment legs did. Every stop loss is 10% or more.</Info></div>
      {own && own.length > 0 && <div className="adj-own" id="opt-adj-own"><b>Your quant's adjustments</b> <small className="muted">— what the research found in it</small>
        <ul>{own.map((u, i) => { const on = af.includes(u.fam);
          return <li key={i} data-fam={u.fam} className={on ? "on" : ""}><b>{u.name}</b> <span className="chip">{u.fam_name}</span>
            <span className="muted small">{u.fam === "exit" ? " · your exit — left as it is" : u.fam === "other" ? " · left as it is" : on ? " · worked on: its numbers, and the ready-made ones tried instead of it"
              : " · left as it is (tick its family to work on it)"}{u.fam === "reverse" ? (u.after ? " · opens after your trade closes" : " · opens while your trade is open") : ""}</span>
            <small className="muted" style={{ display: "block" }}>{u.words.join(" · ")}</small></li>; })}</ul></div>}
      {own && own.length === 0 && <p className="muted small" id="opt-adj-own-none">Your quant has no adjustments of its own — the ready-made ones are added.</p>}
      <div className="adj-fams" id="opt-adj-fams">{ADJ_FAMS.map(([f, name, txt]) => { const ok = fitFams.includes(f), on = af.includes(f), mine = (own || []).filter(u => u.fam === f);
        return <label key={f} className={`adj-fam ${on ? "on" : ""} ${ok ? "" : "off"}`} data-fam={f}>
          <input type="checkbox" checked={on} disabled={!ok} onChange={e => setAf(e.target.checked ? ADJ_FAMS.map(x => x[0]).filter(x => x === f || af.includes(x)) : af.filter(x => x !== f))}/>
          <span><b>{name}</b>{mine.length > 0 && <em className="chip" data-own={f}>yours: {mine.map(u => u.name).join(", ")}</em>}<small className="muted">{ok ? txt : "Needs a sold CE and PE (a straddle or strangle) — this quant has none."}</small></span>
          {on && af.length > 1 && <span className="adj-sh" title="Its share of the budget"><input type="number" min="0" max="100" step="5" aria-label={`${name} share`} data-share={f}
            value={ash[f] != null ? ash[f] : Math.round(100 / af.length)} onChange={e => setAsh({ ...ash, [f]: e.target.value })}/>%</span>}</label>; })}</div>
      {!af.length && <div className="err-box">Tick at least one adjustment to try.</div>}
      {af.includes("reverse") && <div className="fld"><span>When a reverse trade may open <Info label="When a reverse trade may open"><b>Only after your trade closes</b>: the reverse
        trade opens only once your own leg has closed — the money your trade used is free again, so no extra money is needed (the ready-made ways: close yours and take
        the opposite · after your leg closes in a loss · after it closes, once the trend turns). <b>Also while your trade is open</b>: it may also hedge while your trade
        still runs (keep yours and add the opposite) — both positions need money at the same time. Your own reverse trade is always tried as it is; with "only after",
        also opening only once your leg has closed, when it does not already.</Info></span>
        <Seg id="opt-adj-when" value={aw} onChange={setAw} options={[["after", "Only after your trade closes — the same money"], ["any", "Also while your trade is open — needs more money"]]}/></div>}
      <div className="fld"><span>Settings it may test in all <Info label="About the budget">One budget for the whole research. Each way's numbers are tested at every mix on the fast
        engine; a bigger budget tests more values of each number, closer together (a stop loss every 1% instead of every 5%) — up to 1 crore settings. With
        Optimization or Mutation: 30% for the ready-made step, 50% for that step, 20% for the final ranking.</Info></span>
        <span className="row" style={{ gap: 6, flexWrap: "wrap" }} id="opt-ab">{[[5000, "5 K"], [20000, "20 K"], [100000, "1 L"], [500000, "5 L"], [1000000, "10 L"], [2000000, "20 L"], [5000000, "50 L"], [10000000, "1 Cr"]]
          .filter(([v]) => v <= lim.combos).map(([v, l]) => <button key={v} type="button" data-ab={v} className={`fchip ${+ab === v ? "on" : ""}`} onClick={() => setAb(v)}>{l}</button>)}</span></div>
      <div className="fld"><span>Then <Info label="Optimization or Mutation"><b>Ready-made only:</b> the best of your own and the ready-made ways, its numbers finer in the final ranking.
        <b> Optimization</b> — the genetic optimization on the adjustments: it removes the adjustment conditions that give little value (and brings back any needed
        again), feels each number alone, tunes the ones that matter together and zooms in, round after round on two paths; only if still not better, a better exit for
        the adjustment legs, a filter on when they open and a target. <b>Mutation</b> — the genetic mutation on the adjustments: it adds any number of indicator
        conditions (and with Math, the ready-made formulas) to when an adjustment opens and as new exits for its legs, removes its conditions and moves its numbers,
        lakhs of ways, then the best ones step by step. Both start from the best ready-made result, keep your entry, exit and legs, and every stop loss 10% or more.</Info></span>
        <span className="seg sm" id="opt-adj-mode">{[["ready", "Ready-made only"], ["optimize", "Optimization"], ["mutate", "Mutation"]].map(([v, l]) =>
          <button key={v} type="button" data-amode={v} className={am === v ? "on" : ""} onClick={() => setAm(v)}>{l}</button>)}</span></div>
      {am !== "ready" && <div className="adj-mode-box" id={am === "optimize" ? "opt-adj-opt" : "opt-adj-mut"}>
        <div className="fld"><span>What to aim for <Info label="What to aim for"><b>Better in every way:</b> more profit, the same Kelly or better, no bigger fall, no recent fade.
          <b> Fewer trades · Less drawdown · More profit · Higher Kelly:</b> improve that one the most; what else must be better is ticked under "And these must be
          better too" below. <b>Remove the fade:</b> earning at the same pace in every part of the period.</Info></span>
          <span className="seg sm seg-wrap" id="opt-adj-aim">{[["better", "Better in every way"], ["f:trades", "Fewer trades"], ["f:drawdown", "Less drawdown"], ["f:profit", "More profit"], ["f:kelly", "Higher Kelly"], ["fade", "Remove the fade — steady in every part"]].map(([v, l]) =>
            <button key={v} type="button" data-aim={v} className={aim === v ? "on" : ""} onClick={() => setAim(v)}>{l}</button>)}</span>
          {foNote}</div>
        {nufBox}
        {am === "optimize" ? <div className="sw-allow" id="opt-adj-allow">{[["remove", "Remove adjustment conditions that give little value"], ["add", "Try a better exit for the adjustment legs, and a filter on when they open, only if really needed"],
          ["target", "Try a target on the adjustment legs, only if really needed"]].map(([k, l]) => <label key={k} className="chk"><input type="checkbox" data-allow={k} checked={allow[k] !== false}
            onChange={e => setAllow({ ...allow, [k]: e.target.checked })}/><span>{l}</span></label>)}</div>
          : <div className="sw-allow" id="opt-adj-mallow">
            <label className="chk"><input type="checkbox" data-allow="ind" checked={allow.ind !== false} onChange={e => setAllow({ ...allow, ind: e.target.checked, math: e.target.checked && allow.math !== false })}/><span>Add indicators</span></label>
            <label className="chk"><input type="checkbox" data-allow="math" id="opt-adj-math" checked={allow.ind !== false && allow.math !== false} disabled={allow.ind === false} onChange={e => setAllow({ ...allow, math: e.target.checked })}/><span>Add indicators with Math</span></label>
            {allow.ind !== false && allow.math !== false && <span className="row" style={{ gap: 6, alignItems: "center" }}><span className="muted small">Math in</span>
              <span className="seg sm" id="opt-adj-mside">{[["entry", "when it opens"], ["exit", "when its leg closes"], ["both", "both"]].map(([v, l]) =>
                <button key={v} type="button" data-mside={v} className={(allow.math_side || "both") === v ? "on" : ""} onClick={() => setAllow({ ...allow, math_side: v })}>{l}</button>)}</span></span>}
            {allow.ind === false && <span className="note" id="opt-adj-noind">The Mutation works by adding indicators — tick “Add indicators”, or choose the Optimization.</span>}</div>}
      </div>}
      <TfRule id="opt-adj-tf" on={tfOn} pct={tfPct} setOn={setTfOn} setPct={setTfPct}/>
      {af.length > 0 && <p className="note" id="opt-adj-plan" style={{ margin: 0 }}>The plan: {af.map(f => `${ADJ_FAMS.find(x => x[0] === f)[1]} ${shOf(f)}%`).join(" · ")}
        {af.length > 1 ? " — then the best of each, all together" : ""}{am === "optimize" ? " — then the Optimization" : am === "mutate" ? " — then the Mutation" : ""} — then the final ranking.</p>}
    </div>}
    {isSmart && !isGm && <div className="card c-pad" id="opt-smart">
      <div className="c-h"><h3>1 · The genetic optimization</h3>
        <Info label="How the genetic optimization works">Every decision is made on the first part of the period only and checked on the unseen days. <b>1 · Remove:</b> each
          condition is switched off in turn; one that gives little value (your quant does as well without it: every goal within 3%, the same Kelly or better, no
          bigger fall) is removed, then the next. Indicators nothing reads any more are left out. <b>2 · Feel:</b> every number alone, over round values. <b>3 · Tune:</b> the
          numbers that matter most together on the fast engine, then finer around the best: only settings better than your quant now in every way are taken.
          <b> 0 · A quant with few indicators (4 or fewer):</b> it first recognises the kind (CE / PE buy or sell, straddle, strangle,
          iron condor) and tries common setups for it one by one, keeping up to 3 that help. <b> 4 · Only if still not better:</b> one filter from a short list (trend strength, Super Trend, VWAP, RSI band, CPR), then a target. It never changes the
          strike, premium, expiry, lots, re-entries or adjustments.</Info></div>
      {/* owner 2026-11-27: "a specific option only to remove the fade — its ultimate goal to remove the current fade, a quant common for all the period" */}
      <div className="fld"><span>What to aim for <Info label="What to aim for"><b>Better in every way:</b> more profit, the same Kelly or better, no bigger fall, no
        recent fade — chosen on the first part of the period and checked on the unseen days. <b>Fewer trades · Less drawdown · More profit · Higher Kelly:</b> improve that one the most;
        what else must be better is ticked under "And these must be better too" below. <b>Remove the fade:</b> one goal only — a quant that earns in every part of
        the period, the recent part as well as the earlier. The period is cut in 5 equal pieces; it aims for every piece earning at the same pace, the recent part at
        least 80% of the earlier pace, and steady growth — never a deeper worst fall than your quant now, and keeping at least 90% of your quant's profit
        whenever a setting can. Because the fade is in the recent days, it looks at the whole
        period to fix it; the checks against luck (neighbouring settings, walk-forward) still apply.</Info></span>
        <span className="seg sm seg-wrap" id="opt-aim">{[["better", "Better in every way"], ["f:trades", "Fewer trades"], ["f:drawdown", "Less drawdown"], ["f:profit", "More profit"], ["f:kelly", "Higher Kelly"], ["fade", "Remove the fade — steady in every part"]].map(([v, l]) =>
          <button key={v} type="button" data-aim={v} className={aim === v ? "on" : ""} onClick={() => setAim(v)}>{l}</button>)}</span>
        {foNote}
        {aim === "fade" && <small className="muted" id="opt-aim-note">Ranked by steadiness over the whole period (60%), with profit and the worst fall (20% each). "Only better than
          now" and "Still strong lately" do not apply: the aim itself is the fade gone.</small>}</div>
      {nufBox}
      <div className="fld"><span>Settings it may test in all <Info label="About the budget">More settings let it try more values of more numbers together. 1 lakh is a good
        start; the time is shown below.</Info></span>
        <span className="row" style={{ gap: 6, flexWrap: "wrap" }} id="opt-sb">{[[100000, "1 L"], [500000, "5 L"], [1000000, "10 L"], [2000000, "20 L"], [5000000, "50 L"], [10000000, "1 Cr"]]
          .filter(([v]) => v <= lim.combos).map(([v, l]) => <button key={v} type="button" data-sb={v} className={`fchip ${+sb === v ? "on" : ""}`} onClick={() => setSb(v)}>{l}</button>)}</span></div>
      {!finder && <StepsTick on={bySteps} set={v => { setBySteps(v); if (v && !(+slip > 0)) setSlip(String(slipFor(q.strategy))); }} small={+sb < 20000}/>}
      <div className="fld"><span>What it may change <Info label="What it may change"><b>Both</b> (the usual): the Entry and the Exit. <b>Exit only</b>: your Entry
        stays exactly as it is — it works only on the Exit's conditions, the stop loss, the trailing stop, the targets and the indicators only the
        Exit reads. <b>Entry only</b>: the Exit, stop loss, trailing and targets stay yours — it works only on the Entry's conditions and the
        indicators only the Entry reads.</Info></span>
        <span className="seg sm" id="opt-sm-focus">{[["both", "Both"], ["entry", "Entry only"], ["exit", "Exit only"]].map(([v, l]) =>
          <button key={v} type="button" data-focus={v} className={(allow.focus || "both") === v ? "on" : ""} onClick={() => setAllow({ ...allow, focus: v })}>{l}</button>)}</span></div>
      <TfRule id="opt-sm-tf" on={tfOn} pct={tfPct} setOn={setTfOn} setPct={setTfPct}/>
      <div className="sw-allow" id="opt-allow">{[["remove", "Remove conditions that give little value"], ["add", "Try a better exit, and a filter only if really needed"], ["target", "Try a target, only if really needed"]]
        .map(([k, l]) => <label key={k} className="chk"><input type="checkbox" data-allow={k} checked={allow[k]} onChange={e => setAllow({ ...allow, [k]: e.target.checked })}/><span>{l}</span></label>)}</div>
      {(() => { const k = kindOf(q.strategy), n = usedCount(q.strategy);
        return <p className="note" id="opt-qkind" style={{ margin: 0 }}>Your quant looks like <b>{KIND_TXT[k] || k}</b> and its conditions read <b>{n} indicator{n === 1 ? "" : "s"}</b>.
          {n <= 4 ? (allow.add ? " With so few, it first tries proven setups for this kind of quant (trend, momentum, VWAP, CPR, time of day …) and keeps only the ones that help on both the ranked and the unseen days."
            : " Tick \"Try a better exit, and a filter\" to let it build the quant up with proven setups for this kind.") : ""}</p>; })()}
      <p className="muted small">It may change: indicator settings and candle intervals, the levels of the entry and exit conditions, each leg's stop loss and trailing X / Y — always
        in round numbers (26, not 25.67; a multiplier in steps of 0.5 or 0.2). Never the strike, premium, expiry or lots.</p>
    </div>}
    {!isSmart && !isAr && <div className="card c-pad" id="opt-setup">
      <div className="c-h"><h3>1 · The numbers to optimize</h3><span className="chip" id="opt-count">{chosen.length} of 8 chosen</span>
        <Info label="About choosing numbers">Tick a number to try other values of it (up to 8 numbers). <b>From → to, step</b>: 10 → 20 step 2 tries 10, 12, 14 … 20.
          For a candle interval, click the intervals to try. <b>Entry + exit / Entry only / Exit only</b>: an indicator used in both the entry and the exit can
          change in both, or in one only — the other keeps the quant's value. Every value of every ticked number is combined with the others; anything not
          ticked stays as it is.</Info>
        <span className="muted small">Everything not ticked stays as it is in the quant.</span></div>
      {SECS.map(([sec, title]) => { const list = knobs.map((k, i) => [k, i]).filter(([k]) => k.sec === sec);
        if (!list.length) return null;
        const groups = [...new Set(list.map(([k]) => k.grp))], n = list.filter(([, i]) => on[i]).length;
        return <details key={sec} className="sw-sec" open data-sec={sec}><summary><b>{title}</b><span className="muted small">{list.length} number{list.length > 1 ? "s" : ""}{n ? ` · ${n} chosen` : ""}</span></summary>
          {groups.map(g => { const u = sec === "ind" && list.find(([k]) => k.grp === g)[0].ind, used = u ? usedIn(q.strategy, u) : null;
            return <div key={g || "-"} className="sw-g">{g && <div className="sw-gh"><b>{g}</b>{used && <span className="muted small">{used.entry && used.exit ? "used in the entry and the exit"
              : used.entry ? "used in the entry" : used.exit ? "used in the exit" : "not used directly in a condition"}</span>}</div>}
              {list.filter(([k]) => k.grp === g).map(([k, i]) => row(k, i))}</div>; })}
        </details>; })}
    </div>}
    <div className="card c-pad" id="opt-how">
      <div className="c-h"><h3>{finder ? 3 : 2} · Rank and test</h3></div>
      <div className="sw-how">
        {fo ? <MustPicker focus={fo} must={must} onChange={setMust}/> : fadeAim ? <div className="fld sw-goals" id="opt-fade-goals"><span>Rank by</span><small className="muted">Your aim at the top is “Remove the fade”: settings are
          ranked by how evenly they earn in every part of the period. No other goal is used.</small></div> : <GoalPicker goals={goals} onChange={setGoals}/>}
        {<GoalTargets trades={gOn.trades} kelly={gOn.kelly} gt={gt} onChange={setGt}/>}
        {!isSmart && !isAr && <label className="fld"><span>Search <Info label="About the search types"><b>Every combination</b> backtests every mix of the values — sure to find the best,
          but slow when there are thousands. <b>Sampled</b> is approximate: it tests a sample — a few hundred mixes, keeping the best and combining them, round after round —
          usually nearly as good, much faster, but the very best mix can be missed. <b>Automatic</b> picks every combination whenever it fits the admin's
          limits (exact), else the sampled search. When there are fewer combinations
          than "Tests at most", the sampled search tests them all too — so the time is the same.</Info></span>
          <Seg id="opt-method" value={method} onChange={setMethod} options={[["auto", "Automatic"], ["grid", "Every combination"], ["smart", "Sampled (approximate)"]]}/></label>}
        {!isSmart && !isAr && smart && <label className="fld"><span>Tests at most <Info label="About tests at most">The sampled search only: how many settings it may try. More gives a better
          chance of the very best one, but takes longer.</Info></span><input id="opt-budget" type="number" min="20" max={lim.combos} value={budget} onChange={e => setBudget(e.target.value)}/></label>}
        <label className="fld"><span>Keep unseen for the check <Info label="About the unseen days">The last part of the period is hidden while the settings are ranked.
          Then the winner is tried on those unseen days — if it still makes money there, it is less likely to be luck.</Info></span>
          <Seg id="opt-oos" value={+oos} onChange={setOos} options={[[20, "Last 20%"], [30, "30%"], [40, "40%"]]}/></label>
        <label className="fld"><span>Fewest trades to count <Info label="About fewest trades">A setting with fewer trades than this in the ranked part is left out — a
          handful of lucky trades can look great and mean nothing.</Info></span><input id="opt-min" type="number" min="1" max="1000" value={minT} onChange={e => setMinT(e.target.value)}/></label>
        <label className="fld"><span>Slippage % <Info label="About slippage">A small cost on every buy and sell — the price you really get is a little worse than the
          screen. 0.5 % is a careful choice for options; 0 shows the plain result.</Info></span><input id="opt-slip" type="number" min="0" max="5" step="0.05" value={slip} onChange={e => setSlip(e.target.value)}/></label>
        <label className="fld"><span>Recent part <Info label="About the recent part">The last part of the period, to see if a setting is fading. A setting is marked
          <b> Recent fade</b> when it lost money there, or earned less than half its earlier profit a day. The result page shows each setting's earlier and
          recent profit side by side.</Info></span><Seg id="opt-recent" value={+recent} onChange={setRecent} options={[[10, "Last 10%"], [20, "20%"], [30, "30%"]]}/></label>
        <label className="fld chk-fld"><span>Only better than now <Info label="About only better than now">{fo ? "Keeps only the settings that improve your aim and every condition you ticked, on the days used to choose, with no recent fade." : "Keeps only the settings that beat the quant as it is now in every way on the days used to choose: more profit, a Kelly as good or better, a drawdown as small or smaller — and no recent fade."} The unseen days are
          never used to choose, so they stay an honest test of what comes next. If none does, the result says so.</Info></span><label className="chk"><input type="checkbox" id="opt-better" checked={onlyBetter} onChange={e => setOnlyBetter(e.target.checked)}/>
          <span>{fo ? "On your aim and every condition" : "In every way"}</span></label></label>
        <label className="fld chk-fld"><span>Still strong lately <Info label="About still strong lately">Keeps only the settings whose latest trades on the days used to choose
          (their last quarter) still earn at least half their earlier profit a day, and do not lose money there. A setting that worked well years ago but
          faded later is left out, even if its total looks good. The unseen days are not used for this: they stay an honest test.</Info></span><label className="chk"><input type="checkbox" id="opt-nofade" checked={noFade} onChange={e => setNoFade(e.target.checked)}/>
          <span>No recent fade</span></label></label>
        {!isSmart && !(isAr && am !== "ready") && nufBox}
      </div>
      {!isSmart && !isAr && chosen.length > 0 && total > 1 && <p className="note" id="opt-times"><b>Every combination</b>: {total.toLocaleString("en-IN")} tests · {durS(eg.all)}
        {" "}· <b>Sampled</b> (approximate): about {smartN.toLocaleString("en-IN")} tests · {durS(es.all)}{total <= +budget ? ` (only ${total.toLocaleString("en-IN")} combinations — it tests them all too)` : ""}
        {" "}· <b>Automatic</b> would use {autoGrid ? "every combination" : "the sampled search"}.</p>}
      {tooMany && <div className="err-box" id="opt-toomany">{(smart ? +budget : total).toLocaleString("en-IN")} {smart ? "tests" : "combinations"} is above the admin's limit of {lim.combos.toLocaleString("en-IN")} for one
        optimization — {smart ? "lower Tests at most" : "choose the sampled search, or fewer values"}; the admin can raise it (Lens admin → Backtest data → Search limits).</div>}
      {!tooMany && overTime && (isSmart || isAr || chosen.length > 0) && <div className="note" id="opt-overtime">This would take {dur(isAr ? arAll / 60 : isSmart ? smartAll / 60 : mins)} — longer than the admin's limit of {lim.hours} h. It stops then and
        shows the settings it tested; the sampled search or fewer values finish sooner.</div>}
      {tooLong && <div className="err-box">A number can try at most {MAXV.toLocaleString("en-IN")} values — make its step bigger.</div>}
      {chosen.some(k => k.path[k.path.length - 2] === "trail") && <p className="note" id="opt-trail-yx">Trailing stop loss: a mix where Y (how far the stop moves) is above
        X (how far the price must move) is skipped — the stop would jump past the price. Such mixes are not tested or ranked.</p>}
      {err && <div className="err-box" role="alert">{err}</div>}
    </div>
    <div className="row sw-foot">
      <span className="opt-total" id="opt-total">{isAr ? <><b>Adjustment research</b> · {af.length} famil{af.length === 1 ? "y" : "ies"} · up to <b>{(+ab).toLocaleString("en-IN")}</b> settings · <b id="opt-est">{durS(arAll)}</b>
        <small className="muted" id="opt-est-parts" style={{ display: "block" }}>{lastAr ? `measured on this quant's O${lastAr.id}` : "a first estimate — it is measured from this quant's first run on"}</small></>
        : isSmart ? <><b>{finder ? "Non-correlated finder" : isGm ? "Genetic mutation" : "Genetic optimization"}</b> · up to <b>{(+sb).toLocaleString("en-IN")}</b> settings · <b id="opt-est">{durS(smartAll)}</b>
        {isGm ? <small className="muted" id="opt-est-parts" style={{ display: "block" }}>preparing {durS(gmPrep).replace("about ", "")} · the search {durS(gmSearch).replace("about ", "")} ·
          the final tuning and report {durS(gmRest).replace("about ", "")} — {gp ? `measured on this quant's O${lastGmR.id}` : "a first estimate; it is measured from this quant's first run on"}</small>
        : <small className="muted" id="opt-est-parts" style={{ display: "block" }}>loading the data {durS(esm.load).replace("about ", "")} · testing {durS(esm.test + 30).replace("about ", "")} ·
          the reports {durS(esm.report + 2 * mg.rb).replace("about ", "")} — {ap ? `measured on this quant's O${lastSmart.id}` : mg.from ? `speed measured on this quant's O${mg.from}` : "a first estimate"}</small>}</>
        : chosen.length ? <><b>{total.toLocaleString("en-IN")}</b> combination{total === 1 ? "" : "s"}
        {smart ? <> · the sampled search tests about <b>{tests.toLocaleString("en-IN")}</b></> : <> · every one is tested</>} · <b id="opt-est">{durS(est.all)}</b>
        <small className="muted" id="opt-est-parts" style={{ display: "block" }}>loading the data {durS(est.load).replace("about ", "")} · testing {durS(est.test).replace("about ", "")} ·
          the report {durS(est.report).replace("about ", "")} — {mUsed.from ? `measured on this quant's O${mUsed.from}` : "a first estimate; it is measured from this quant's first optimization on"}</small></> : "Tick at least one number to optimize."}
        <small className="muted" style={{ display: "block" }}>Admin's limits for one search: {lim.combos.toLocaleString("en-IN")} combinations · {lim.hours} h.</small></span>
      <Info label="How the optimizer works">Every setting is backtested over the quant's whole period, but only the first {100 - oos}% of the days are used to rank
        them; the last {oos}% stay unseen and show whether the winner holds up or was luck. <b>Every combination</b> tests them all (up to the admin's
        limit). The <b>sampled search</b> breeds the best settings together, generation after generation, with small random changes — it usually finds the
        top settings with a fraction of the tests. An optimization stops at the admin's time limit and shows what it tested.</Info>
      <button type="button" className="primary" id="opt-start" disabled={busy || (isAr ? !af.length || (am === "mutate" && allow.ind === false) : !isSmart && (!chosen.length || total < 2)) || tooMany || (!isAr && tooLong) || (isGm && allow.ind === false) || (finder && !refs.length) || (secOn && (!!secBad || secAm))} onClick={start}>{isAr ? "Start the adjustment research" : finder ? "Find a non-correlated quant" : isGm ? "Start the genetic mutation" : isSmart ? "Start the genetic optimization" : "Optimize"}</button>
    </div>
  </>);
}

// ── the report ──
const Cell = ({ l, v, cls }) => <span>{l}<b className={cls || ""}>{v}</b></span>;
const settingsText = (knobs, combo) => knobs.map((k, j) => `${k.label.replace(/^.*· /, "")} ${kv(k, k.values[combo[j]])}`).join(" · ");

function HeatPair({ rep, knobs, target }) {
  const imp = rep.importance || [];
  const many = knobs.map((k, i) => i).filter(i => knobs[i].values.length > 1);
  const [x, setX] = useState(imp[0] ? imp[0].knob : many[0]), [y, setY] = useState(imp[1] ? imp[1].knob : many[1] ?? many[0]);
  const [hov, setHov] = useState(null);
  if (many.length < 2) return null;
  const K = knobs.length, cells = new Map();
  for (const a of rep.all) { if (!a[K + 3]) continue; const key = `${a[x]}|${a[y]}`, c = cells.get(key) || [0, 0]; c[0] += a[K]; c[1]++; cells.set(key, c); }
  const vals = [...cells.values()].map(c => c[0] / c[1]), lo = Math.min(...vals), hi = Math.max(...vals), mx = Math.max(Math.abs(lo), Math.abs(hi)) || 1;
  const color = v => v == null ? "var(--s2)" : lo < 0 && hi > 0 ? `color-mix(in srgb, ${v >= 0 ? "var(--long)" : "var(--short)"} ${Math.round(15 + 70 * Math.abs(v) / mx)}%, var(--s1))`
    : `color-mix(in srgb, var(--acc) ${Math.round(12 + 76 * (hi > lo ? (v - lo) / (hi - lo) : 1))}%, var(--s1))`;
  const X = knobs[x].values, Y = knobs[y].values;
  return (
    <div className="card c-pad" id="opt-heat">
      <div className="c-h"><h3>Two numbers together</h3>
        <label className="leg-pick">Across<select value={x} onChange={e => setX(+e.target.value)}>{many.map(i => <option key={i} value={i}>{knobs[i].label}</option>)}</select></label>
        <label className="leg-pick">Down<select value={y} onChange={e => setY(+e.target.value)}>{many.map(i => <option key={i} value={i}>{knobs[i].label}</option>)}</select></label>
        <Info label="About this grid">Each box is the average {TNAME[target]} (first part of the period) of the settings tested with those two values, over every
          value of the other numbers. A wide area of good colour is what you want — a single bright box next to poor ones is usually luck.</Info></div>
      {x === y ? <p className="muted small">Choose two different numbers.</p> : <div className="tw"><div className="oh-g" style={{ gridTemplateColumns: `minmax(60px, auto) repeat(${X.length}, minmax(34px, 1fr))` }}>
        <span className="oh-c0 muted small">{knobs[y].label.replace(/^.*· /, "")} ↓ · {knobs[x].label.replace(/^.*· /, "")} →</span><span/>{X.map(v => <span key={v} className="oh-ax">{kv(knobs[x], v)}</span>)}
        {Y.map((vy, j) => <React.Fragment key={vy}><span className="oh-ax">{kv(knobs[y], vy)}</span>{X.map((vx, i) => { const c = cells.get(`${i}|${j}`), v = c ? c[0] / c[1] : null;
          return <span key={vx} className="oh-c" style={{ background: color(v) }} onMouseEnter={() => setHov([vx, vy, v, c && c[1]])} onMouseLeave={() => setHov(null)}
            title={`${vx} · ${vy}: ${v == null ? "not tested" : fmtT(target, Math.round(v * 100) / 100)}`}/>; })}</React.Fragment>)}
      </div></div>}
      <small className="muted">{hov ? `${knobs[x].label.replace(/^.*· /, "")} ${hov[0]} · ${knobs[y].label.replace(/^.*· /, "")} ${hov[1]}: ${hov[2] == null ? "not tested" : `${fmtT(target, Math.round(hov[2] * 100) / 100)} on average over ${hov[3]} setting${hov[3] > 1 ? "s" : ""}`}` : "Point at a box for its number."}</small>
    </div>);
}

// the Monte Carlo spread — every bar a button (owner 2026-11-24: "Monte Carlo should be a clickable histogram"): its range, how many
// re-draws ended there, and the chance of doing worse / better
function McHist({ mc }) {
  const [sel, setSel] = useState(null);
  const max = Math.max(...mc.hist.map(h => h[2])) || 1, n = mc.samples;
  const below = i => mc.hist.slice(0, i).reduce((a, h) => a + h[2], 0), h = sel != null ? mc.hist[sel] : null;
  return <>
    <div className="mc-h" role="group" aria-label="How the profit spread over the random re-draws — choose a bar">{mc.hist.map((b, i) =>
      <button type="button" key={i} className={`mc-b${i === sel ? " on" : ""}`} aria-label={`${inr(Math.round(b[0]))} to ${inr(Math.round(b[1]))}: ${b[2]} of ${n}`} data-bar={i}
        onClick={() => setSel(i === sel ? null : i)} style={{ height: `${Math.max(2, 100 * b[2] / max)}%`, background: (b[0] + b[1]) / 2 >= 0 ? "var(--long)" : "var(--short)" }}/>)}</div>
    <div className="row mc-ax"><small className="muted">{inr(Math.round(mc.hist[0][0]))}</small><small className="muted">the period's profit across the re-draws — click a bar</small><small className="muted">{inr(Math.round(mc.hist[mc.hist.length - 1][1]))}</small></div>
    {h && <div className="mp-detail" id="mc-detail"><div className="c-h"><h4>{inr(Math.round(h[0]))} to {inr(Math.round(h[1]))}</h4><button type="button" className="x" onClick={() => setSel(null)} aria-label="Close">×</button></div>
      <div className="kvg"><Cell l="Re-draws that ended here" v={`${h[2].toLocaleString("en-IN")} of ${n.toLocaleString("en-IN")} (${(100 * h[2] / n).toFixed(1)}%)`}/>
        <Cell l="Ended lower than this" v={`${(100 * below(sel) / n).toFixed(1)}%`} cls="down"/><Cell l="Ended higher than this" v={`${(100 * (n - below(sel) - h[2]) / n).toFixed(1)}%`} cls="up"/>
        <Cell l="The actual result" v={`${inr(Math.round(mc.actual.profit))}${mc.actual.profit >= h[0] && mc.actual.profit < h[1] ? " — in this bar" : mc.actual.profit < h[0] ? " — below this bar" : " — above this bar"}`}/></div></div>}
  </>;
}

// the ranking: sortable by any column, more columns with Shift + click (owner 2026-11-24: "the table has no sort — multi-column sort")
// what a setting changes in the quant (owner 2026-11-27: "which indicator changes from which number to which")
const valAt = (base, path) => path.reduce((n, p) => (n == null ? undefined : n[p]), base);
const keyOf = combo => combo.join("-");
// a number's proper name from its place in the quant: [the part of the quant, what the number sets]
const cap = t => t ? t.charAt(0).toUpperCase() + t.slice(1) : t;
function nameOf(k) {
  const lab = String(k.label || ""), p = k.path, at = lab.indexOf(" · ");
  if (p[0] === "indicators") return [`Indicator · ${at < 0 ? lab : lab.slice(0, at)}`, cap(at < 0 ? "" : lab.slice(at + 3))];
  const lv = lab.match(/^(.*?)(Entry|Exit) (?:level|time): (.*)$/);
  if (lv) return [`${lv[1]}${lv[2]} condition`, cap(lv[3].replace("…", "this level"))];
  if (p[0] === "cases" && (p[2] === "legs" || p[2] === "adjustments") && at >= 0) {
    const what = lab.slice(at + 3);
    return [lab.slice(0, at), cap(p[2] === "adjustments" ? `when ${what.replace("…", "this level")}` : what)];
  }
  if (p[0] === "options" && p[1] === "positional") return ["Positional", "Close this many trading days before the expiry"];
  if (p[0] === "options") return ["The day", cap(lab)];
  return ["The trade", cap(lab)];
}
// the smart optimizer's earlier steps as rows of the changes table: conditions removed / added, a target, numbers an earlier grid fixed
// what the quant trades (the same rule as the engine's auto.kind_of) and how many indicators its conditions read (auto.used_ids)
const KIND_TXT = { ce_buy: "a CE buy", pe_buy: "a PE buy", ce_sell: "a CE sell", pe_sell: "a PE sell", straddle_sell: "a short straddle", strangle_sell: "a short strangle",
  iron_condor: "an iron condor", straddle_buy: "a long straddle", strangle_buy: "a long strangle", fut_long: "a futures buy", fut_short: "a futures sell", mixed: "a mix of legs" };
export function kindOf(st) {
  const legs = st.cases[0].legs, opts = legs.filter(g => g.segment === "option");
  if (!opts.length) { const a = new Set(legs.map(g => g.action)); return a.size === 1 ? (a.has("buy") ? "fut_long" : "fut_short") : "mixed"; }
  const cps = new Set(opts.map(g => g.cp)), acts = new Set(opts.map(g => g.action));
  if (cps.size === 1 && acts.size === 1) return `${[...cps][0].toLowerCase()}_${[...acts][0]}`;
  if (cps.size === 2) {
    if (acts.size === 1) return `${opts.every(g => (g.strike || {}).by === "atm") ? "straddle" : "strangle"}_${[...acts][0]}`;
    if (opts.length >= 4 && opts.filter(g => g.action === "sell").length === opts.filter(g => g.action === "buy").length) return "iron_condor";
  }
  return "mixed";
}
export function usedCount(st) {
  const used = new Set(), add = o => o && o.ind && used.add(o.ind), by = Object.fromEntries((st.indicators || []).map(x => [x.id, x]));
  for (const c of st.cases) {
    for (const cd of [c.entry, c.exit, ...(c.adjustments || []).map(a => a.when)]) for (const t of (cd && cd.terms) || []) { add(t.left); add(t.right); }
    for (const l of c.legs) if (l.strike && l.strike.by === "ind") used.add(l.strike.ind);
  }
  const refs = x => [...(x.expr || []), x.left, x.right, ...((x.cond || {}).terms || []).flatMap(t => [t.left, t.right])].filter(o => o && o.ind).map(o => o.ind).concat(x.of ? [x.of] : []);
  const todo = [...used];
  while (todo.length) { const x = by[todo.pop()]; if (x) for (const r of refs(x)) if (!used.has(r)) { used.add(r); todo.push(r); } }
  return used.size;
}

function smartRows(au) {
  const out = [];
  (au.built || []).forEach(t => out.push({ part: "Entry condition (built up)", what: t, now: "—", v: "in the quant", dir: 1, tag: "added" }));
  (au.exits || []).forEach(t => out.push({ part: "Exit condition", what: t, now: "—", v: "in the quant", dir: 1, tag: "added" }));
  (au.removed || []).forEach(t => { const [side, ...w] = t.split(": "); out.push({ part: `${side} condition`, what: w.join(": "), now: "in your quant", v: "—", dir: -1, tag: "removed" }); });
  if (au.added) out.push({ part: "Entry condition", what: au.added, now: "—", v: "in the quant", dir: 1, tag: "added" });
  if (au.target) out.push({ part: "Target", what: au.target, now: "—", v: "in the quant", dir: 1, tag: "added" });
  (au.adj_rows || []).forEach(r => out.push({ part: r.part, what: r.what, now: r.tag === "added" ? "—" : "in your quant", v: r.tag === "removed" ? "—" : "in the quant",
    dir: r.tag === "removed" ? -1 : 1, tag: r.tag }));
  (au.changes || []).forEach(c => { const [part, what] = nameOf(c), d = Math.round((c.new - c.old) * 10000) / 10000;
    out.push({ part, what, now: String(c.old), v: String(c.new), dir: Math.sign(d), diff: d === 0 ? "same" : `${d > 0 ? "+" : "−"}${Math.abs(d)}` }); });
  return out;
}

// the slippage a quant is judged at (engine/years.py slip_for): buying one side 1 %, else 0.5 %
const slipFor = s => { const l = s.cases.flatMap(c => c.legs || []); return l.length && l.every(g => g.action === "buy") && new Set(l.map(g => g.cp)).size === 1 ? 1 : 0.5; };

// step by step with both engines (engine/steps.py, owner 2026-12-26: "optimize, add one new idea, check it, repeat")
function StepsTick({ on, set, small }) {
  return <div className="fld"><span>How it searches <Info label="Step by step">Instead of one large search, the same budget is used in small steps from your own quant: one step tunes and simplifies it,
    the next tries new ideas on it, and so on. A step is kept only when the quant is better, still works on the days it never saw, and its worst year is no worse after slippage.
    When three steps in a row bring nothing, it stops and leaves the rest of the budget unused.</Info></span>
    <label className="chk"><input type="checkbox" id="opt-steps" checked={on} onChange={e => set(e.target.checked)}/><span>Step by step: tuning and new ideas in turns</span></label>
    {on && <small className="muted" id="opt-steps-slip">Every setting, and your quant now, is judged after slippage (see "Slippage %" below).</small>}
    {on && small && <span className="note">Step by step needs at least 20,000 settings.</span>}</div>;
}

// what each step did, and which ones were kept
function StepsCard({ x, added, slip, pl, own, at }) {
  // pl = the page's own-slippage numbers (engine/plain.py) while the page shows them; a run made before 26 Dec 2026 (night) kept only some steps' quants
  const S0 = pl && pl.stages ? x.stages.map(s => ({ ...s, profit: null, ...(pl.stages[s.step] || {}), miss: s.profit != null && !pl.stages[s.step] })) : x.stages;
  const st = S0, f = pl && pl.from ? pl.from : st[0] && st[0].from, n = v => v == null ? "—" : v, on = !!(pl && pl.from), miss = on && st.some(s => s.miss);
  const tr = (k, l, r, cls, chip) => <tr key={k} className={cls} data-step={k}><td>{l}</td><td className="num">{r ? money(r.profit) : "—"}</td><td className="num">{r ? money(r.oos) : "—"}</td>
    <td className={`num ${r && r.worst < 0 ? "down" : ""}`}>{r && r.worst != null ? money(r.worst) : "—"}</td><td className="num">{r ? money(r.max_dd) : "—"}</td><td className="num">{r ? n(r.kelly) : "—"}</td>
    <td className="num">{r ? n(r.trades) : "—"}</td><td>{chip}</td></tr>;
  return <div className="card c-pad" id="opt-steps-card">
    <div className="c-h"><h3>Step by step</h3>{(slip > 0 || on) && <span className="chip" id="opt-steps-at">{on ? slipTxt(own) : `after ${slip}% slippage`}</span>}<span className={`chip ${x.kept ? "ok" : ""}`} id="opt-steps-n">{x.kept} of {st.length} steps kept</span>
      <span className="chip">{Number(x.used).toLocaleString("en-IN")} settings tested</span>
      <Info label="About the steps">Each step starts from the best quant so far. It is kept only when it is better over the whole period, still works on the unseen days, and its worst year is no worse after slippage.</Info></div>
    {x.nothing && <p className="note" id="opt-steps-none">No step passed every check, so your quant stays the best one found. The numbers below are from the first step, for information.</p>}
    {x.early && !x.nothing && <p className="muted small">It stopped early: three steps in a row brought nothing better.</p>}
    <div className="tw"><table className="t"><thead><tr><th>Step</th><th className="num">Profit</th><th className="num">Unseen days</th><th className="num">Worst year</th><th className="num">Worst fall</th><th className="num">Kelly</th><th className="num">Trades</th><th/></tr></thead>
      <tbody>{f && tr(0, "Your quant now", f, "", <span className="muted">start</span>)}
        {st.map(s => tr(s.step, `${s.step} · ${s.what}`, s.profit != null ? s : null, s.kept ? "picked" : "", s.kept ? <span className="up">✓ Kept</span> : <span className="muted">{s.text}</span>))}</tbody></table></div>
    {miss && <p className="muted small" id="opt-steps-miss">A step showing — was measured only after {slip}% slippage in this run: choose “{slipTxt(slip)}” above the ranking or the comparison to see it.</p>}
    {added && added.length > 0 && <div className="gm-l"><b>New conditions in the final quant</b><ul>{added.map((a, i) => <li key={i}>{a}</li>)}</ul></div>}</div>;
}

// the worst-year test (engine/years.py, owner 2026-12-26: "a quant must survive its worst year")
function YearsCard({ y, name }) {
  const now = [...((y.now || {}).learned || []), ...((y.now || {}).unseen || [])], nl = y.learned.length;
  const rows = [...y.learned, ...y.unseen], good = y.worst > 0, split = new Set(rows.map(r => r[0])).size < rows.length;
  return <div className="card c-pad" id="opt-years" data-grade={y.grade}>
    <div className="c-h"><h3>Its worst year</h3><span className={`chip ${good ? "ok" : y.grade >= 1 ? "wait" : "bad"}`}>{y.up} of {y.of} {split ? "periods" : "years"} made money</span>
      <Info label="About the worst year">The profit of each year on its own, after {y.slip}% slippage on every buy and sell. A quant that earns in one good year and loses in the others is not one to trade.
        Years marked “unseen” were never used to choose the setting. A part of a year with under 60 trading days is counted with the year beside it.</Info></div>
    <p className="opt-say">{good ? <>Every year made money. The weakest one made <b className="up">{money(y.worst)}</b>.</> : <>In its worst year it lost <b className="down">{money(Math.abs(y.worst))}</b>{y.grade === 1 ? ", no more than your quant now loses in its worst year." : "."}</>}</p>
    <div className="tw"><table className="t yr-t"><thead><tr><th>Year</th><th className="num">Now</th><th className="num">{name}</th><th className="num">Trades</th></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}><td>{r[0]}{i >= nl && <small className="yr-u">unseen</small>}</td><td className={`num ${now[i] && now[i][1] < 0 ? "down" : ""}`}>{now[i] ? money(now[i][1]) : "—"}</td>
        <td className={`num ${r[1] < 0 ? "down" : "up"}`}><b>{money(r[1])}</b></td><td className="num">{r[2]}</td></tr>)}</tbody></table></div></div>;
}

// what the genetic mutation found (owner 2026-11-29): the search in numbers, the conditions it added / removed, the formulas it used, and its
// ten best different quants — each can be run as a quant of its own
function GenMutCard({ g: g0, run, slip, pl, own }) {
  const on = !!(pl && pl.hall && g0.hall && g0.hall.length), g = on ? { ...g0, hall: g0.hall.map((h, i) => ({ ...h, ...(pl.hall[i] || {}) })) } : g0;
  const [open, setOpen] = useState(false);
  const L = (t, xs) => xs && xs.length ? <div className="gm-l"><b>{t}</b><ul>{xs.map((x, i) => <li key={i}>{x}</li>)}</ul></div> : null;
  return <div className="card c-pad" id="opt-gm-found">
    <div className="c-h"><h3>{g.ar ? "What the mutation found in the adjustments" : "What the genetic mutation found"}</h3>{(slip > 0 || on) && <span className="chip" id="opt-gm-at">{on ? slipTxt(own) : `after ${slip}% slippage`}</span>}
      <span className="chip">{(g.tried || 0).toLocaleString("en-IN")} {g.ar ? "versions of the adjustments" : "different quants"}</span><span className="chip">{g.generations} generations</span>
      <span className="chip">{(g.genes || 0).toLocaleString("en-IN")} values to build from</span>
      {g.clean && <span className="chip" id="opt-gm-clean" title={`Your quant uses ${g.clean.start}`}>{g.clean.before === g.clean.after ? `${g.clean.after} indicators, each one adds something` : `Cleaned up: ${g.clean.before} → ${g.clean.after} indicators`}</span>}
      {g.formulas && g.formulas.made > 0 && <span className="chip" id="opt-gm-forms">{g.formulas.made.toLocaleString("en-IN")} new formulas tried</span>}</div>
    <div className="gm-cols">{L(g.ar ? "What it changed in the adjustments" : "Conditions added", g.added)}{L("Conditions removed", g.removed)}{L("Ready-made formulas and values it used", g.genes_used)}
      {L("New formulas it built and used", g.formulas_used)}</div>
    {g.hall && g.hall.length > 0 && <><div className="row" style={{ justifyContent: "space-between", marginTop: 10 }}><b>Its {g.hall.length} best different quants</b>
      <button type="button" className="ghost sm" id="opt-gm-more" onClick={() => setOpen(!open)}>{open ? "Hide the conditions" : "Show the conditions"}</button></div>
      <div className="tw"><table className="t" id="opt-gm-hall"><thead><tr><th>#</th><th className="num">Whole period</th><th className="num" title="Profit on the days used to choose">Ranked days</th>
        <th className="num" title="Profit on the days never used to choose">Unseen days</th><th className="num">Worst fall</th><th className="num">Kelly</th><th className="num">Trades</th>
        {g.hall.some(h => h.corr != null) && <th className="num" title="How much its days move with your reference quants (0 = not at all, 1 = exactly)">Correlation</th>}
        <th title={slip > 0 ? `Judged after ${slip}% slippage` : undefined}>{g.focus ? "Aim reached" : "Better than now"}</th><th/></tr></thead>
        <tbody>{g.hall.map((h, i) => <React.Fragment key={i}><tr><td>{i + 1}</td><td className="num"><b>{money(h.profit)}</b></td><td className="num">{money(h.is_profit)}</td>
          <td className={`num ${h.oos_ok ? "" : "down"}`}>{money(h.oos_profit)}</td><td className="num down">{money(h.max_dd)}</td><td className="num">{h.kelly}</td><td className="num">{h.trades}</td>
          {h.corr != null && <td className={`num ${h.corr > (g.corr_t != null ? g.corr_t : 0.3) ? "down" : "up"}`}>{h.corr.toFixed(2)}</td>}
          <td>{isBetter(h) ? <span className="up">{g.focus ? ((g.must || []).length ? "✓ all you asked" : `✓ ${FOCUS_TXT[g.focus]}`) : "✓ in every way"}</span> : h.beats ? <span className="muted" title="Better on the days used to choose, not over the whole period">first part only</span> : <span className="muted">{g.focus ? "not yet" : "not in every way"}</span>}</td>
          <td><button type="button" className="ghost sm" data-hall={i} onClick={() => run(h.quant, `mutation #${i + 1}`)}>Run as a quant ↗</button></td></tr>
          {open && <tr className="gm-cond"><td/><td colSpan={h.corr != null ? 9 : 8}>{h.adj ? h.adj.join(" · ") : <><span className="muted small">Entry: </span>{h.entry.join(" · ")}{h.exit.length ? <><span className="muted small"> · Exit: </span>{h.exit.join(" · ")}</> : null}</>}</td></tr>}
        </React.Fragment>)}</tbody></table></div></>}
  </div>;
}

// the non-correlated finder (owner 2026-12-13): the pick against the reference quants, and the two together
const c2 = v => v == null ? "—" : v.toFixed(2);
function CorrCard({ c }) {
  const ok = c.picked != null && c.picked <= c.target, R = c.refs || {}, P = c.pick || {}, T = c.together || {};
  const n = (c.names || []).length, who = n === 1 ? "your quant" : "your quants";
  const cv = c.curve || { days: [], refs: [], together: [] };
  const better = (T.sharpe || 0) > (R.sharpe || 0);
  return <div className="card c-pad" id="opt-corr">
    <div className="c-h"><h3>Non-correlated finder</h3>
      <span className={`chip ${ok ? "up" : "down"}`} id="opt-corr-verdict">{ok ? "✓ Found one that moves on its own" : "Closest it found — above your target"}</span>
      <Info label="How to read this">Correlation compares the daily profit and loss of two quants: 1 = they win and lose on the same days, 0 = no link, below 0 = they move
        opposite. It is measured on the ranked days only (the unseen days stay unseen). Two quants with a low correlation rarely lose on the same day, so together their
        worst fall is smaller than the two falls added up.</Info></div>
    <small className="muted">Against {(c.names || []).join(" · ")} · your target: {c2(c.target)} or less</small>
    <div className="tiles" style={{ marginTop: 10 }}>
      <div className="tile" id="opt-corr-val"><span>Correlation with {who}</span><b><em className={ok ? "up" : "down"}>{c2(c.picked)}</em></b><small className="muted">was {c2(c.base)} · whole period {c2(c.whole)}</small></div>
      <div className="tile"><span>Days both traded</span><b>{(c.both_days || 0).toLocaleString("en-IN")}</b><small className="muted">{who} {R.days || 0} days · the new one {P.days || 0}</small></div>
      <div className="tile"><span>Profit together</span><b>{money(T.profit)}</b><small className="muted">{who} alone {money(R.profit)}</small></div>
      <div className="tile"><span>Worst fall together</span><b><em className="down">{money(T.max_dd)}</em></b><small className="muted">alone {money(R.max_dd)} + new {money(P.max_dd)} if added up</small></div>
      <div className="tile"><span>Sharpe ratio together</span><b><em className={better ? "up" : ""}>{T.sharpe != null ? T.sharpe : "—"}</em></b><small className="muted">{who} alone {R.sharpe != null ? R.sharpe : "—"}</small></div>
    </div>
    {cv.days.length > 1 && <div style={{ marginTop: 10 }}><VsChart days={cv.days} now={cv.refs.map((v, i) => [i, v])} opt={cv.together.map((v, i) => [i, v])}
      nowName={n === 1 ? "Your quant alone" : "Your quants alone"} optName="Together"/></div>}
  </div>;
}

// what the smart optimizer did, step by step (owner 2026-11-27: "eliminate what is not good … add an indicator only if needed")
function SmartSteps({ au, orig, runSimple, gm, ar, slip }) {
  const n0 = (orig.indicators || []).length, n1 = (au.base.indicators || []).length, jr = au.journey || [];
  const e0 = ar ? (jr[0] || {}).conds || 0 : orig.cases.reduce((a, c) => a + c.entry.terms.length + ((c.exit || {}).terms || []).length, 0);
  const e1 = ar ? (jr[jr.length - 1] || {}).conds || 0 : au.base.cases.reduce((a, c) => a + c.entry.terms.length + ((c.exit || {}).terms || []).length, 0);
  return <div className="card c-pad" id="opt-smart-steps">
    <div className="c-h"><h3>{ar ? "What the adjustment research did" : gm ? "What the genetic mutation did" : "What the genetic optimization did"}</h3>{slip > 0 && <span className="chip">after {slip}% slippage</span>}
      {au.kind && <span className="chip" id="opt-kind-chip" title={au.kind_text}>{KIND_TXT[au.kind] || au.kind}</span>}
      {au.aim === "fade" && <span className="chip" id="opt-aim-chip">Aim: remove the fade</span>}
      {au.nuf && <span className="chip" id="opt-nuf-chip">Unseen fade removed</span>}
      {au.tf_rule && <span className="chip" id="opt-tf-chip" title="The timeframe rule: settings that mixed more intervals were not tested">Timeframes: at least {Math.round(au.tf_rule.pct)}% on one{au.tf_rule.main ? ` (${au.tf_rule.main} min)` : ""}</span>}
      {au.focus && <span className="chip" id="opt-focus-chip">Aim: {FOCUS_TXT[au.focus]}{(au.must || []).length ? ` with ${andList(au.must.map(k => mustSay(k)))}` : " · profit, Kelly, worst fall kept"}</span>}
      <span className="chip">{ar ? "adjustment conditions" : "conditions"} {e0} → {e1}</span><span className="chip">indicators {n0} → {n1}</span>
      <span className="chip">{(au.tested || 0).toLocaleString("en-IN")} settings tested · {(au.tested_alone || 0).toLocaleString("en-IN")} quick tests</span></div>
    {au.verified && <p className={`small ${au.verified.ok ? "up" : "down"}`} id="opt-verified">{au.verified.ok
      ? `✓ Checked: the recommended setting re-run as an ordinary backtest gives the same ${money(au.verified.profit)} and ${au.verified.trades} trades.`
      : `✗ The recommended setting re-run as an ordinary backtest gave ${money(au.verified.profit)} and ${au.verified.trades} trades — different from the optimizer's numbers. Please tell us.`}</p>}
    {au.simplified && <div className="note" id="opt-simplified">Nothing was better than your quant in every way — but the same quant with {au.removed.length} condition{au.removed.length === 1 ? "" : "s"} fewer
      gives {money(au.simplified.profit)} (worst fall {money(au.simplified.max_dd)}, Kelly {au.simplified.kelly}, {au.simplified.trades} trades): fewer moving parts, the same edge.
      {" "}<button type="button" className="primary sm" id="opt-run-simple" onClick={() => runSimple && runSimple(au.simplified.base)}>Run the simpler quant ↗</button></div>}
    {au.journey && au.journey.length > 1 && <div className="tw opt-journey"><table className="t" id="opt-journey"><thead><tr><th>How it got there</th><th className="num">Conditions</th>
      <th className="num" title="Profit on the days used to choose">Ranked days</th><th className="num" title="Profit on the days never used to choose">Unseen days</th>
      <th className="num">Whole period</th><th className="num">Worst fall</th><th className="num" title="Falls of at least a quarter of your quant's worst fall (on the ranked days' yardstick)">Drawdown cycles</th><th className="num">Kelly</th><th className="num">Trades</th>
      {au.journey[0].steady != null && <><th className="num" title="0 – 100: every part of the period earning at the same pace, the recent part as the earlier, steady growth">Steadiness</th>
        <th className="num" title="The recent part's profit a day as a share of the earlier part's — under 50% is a fade, 80% or more the fade gone">Recent ÷ earlier pace</th></>}
      <th>{au.aim === "fade" ? "Fade gone" : au.focus ? "Aim reached" : "Better than now"}</th></tr></thead>
      <tbody>{au.journey.map((j, i) => <tr key={i} className={i === au.journey.length - 1 ? "picked" : ""}><td>{j.label}</td><td className="num">{j.conds}</td>
        <td className="num">{money(j.is_profit)}</td><td className="num">{money(j.oos_profit)}</td><td className="num"><b>{money(j.profit)}</b></td>
        <td className="num down">{money(j.max_dd)}</td><td className="num">{j.cycles ?? "—"}</td><td className="num">{j.kelly}</td><td className="num">{j.trades}</td>
        {au.journey[0].steady != null && <><td className="num">{j.steady}</td><td className={`num ${j.pace == null ? "" : j.pace >= 80 ? "up" : j.pace < 50 ? "down" : ""}`}>{j.pace == null ? "—" : `${j.pace}%`}</td></>}
        <td>{au.aim === "fade" ? (j.fade_gone ? <span className="up">✓ gone</span> : <span className="down">still fading</span>)
          : i === 0 ? <span className="muted">—</span> : isBetter(j) ? <span className="up">{au.focus ? "✓ reached" : "✓ in every way"}</span> : <span className="muted" title={j.beats ? "Better on the days used to choose, not over the whole period" : undefined}>{j.beats ? "first part only" : "not yet"}</span>}</td></tr>)}</tbody></table></div>}
    <details className="opt-more"><summary>Every step it took ({au.steps.length}{au.rounds ? `, ${au.rounds} rounds` : ""})</summary>
    <ol className="smart-steps">{au.steps.map((x, i) => <li key={i} data-step={x.step}><span>{x.text}</span>
      {x.items && x.items.length > 0 && <details><summary>{x.items.length} item{x.items.length > 1 ? "s" : ""}</summary><ul>{x.items.map((t, j) => <li key={j}>{t}</li>)}</ul></details>}</li>)}</ol></details>
  </div>;
}

function Changes({ knobs, base, combo, id, extra }) {
  const rows = (extra || []).concat(knobs.map((k, j) => {
    const tm = isTime(k), raw = "orig" in k ? k.orig : valAt(base, k.path), now = tm && typeof raw === "string" ? minOf(raw) : raw;
    const v = k.values[combo[j]], tf = k.path[k.path.length - 1] === "tf";
    const [part, what] = nameOf(k);
    if (k.created) return { part, what, now: "not set", v: String(v), dir: 1, diff: "added", tag: "added" };
    const f = x => x == null || (tm && isNaN(x)) ? "—" : tf ? `${x} min` : tm ? hhmm(x) : isLevel(k) ? lvName(x) : String(x);
    if (isLevel(k)) return { part, what, now: f(now), v: f(v), dir: now === v ? 0 : 1, diff: "same", tag: now === v ? null : "changed" };
    const num = typeof now === "number" && !isNaN(now) && typeof v === "number";
    const d = num ? Math.round((v - now) * 10000) / 10000 : 0;
    return { part, what, now: f(now), v: f(v), dir: Math.sign(d), diff: d === 0 ? "same" : `${d > 0 ? "+" : "−"}${Math.abs(d)}${tf || tm ? " min" : ""}` };
  }));
  const n = rows.filter(r => r.dir !== 0).length;
  return (<div className="chg" id={id}>
    <div className="row opt-tbox-h"><b>What this setting changes in your quant</b>
      <span className="muted small">{n ? `${n} of the ${rows.length} numbers optimized are different` : "every number optimized stays as your quant has it"}</span></div>
    <div className="tw"><table className="t chg-t"><thead><tr>
      <th title="Which indicator, condition, leg or rule of the quant">Part of the quant</th>
      <th title="The number inside it">What it sets</th>
      <th className="num" title="The number in your quant as it is now (old)">Now (old)</th>
      <th className="num" title="This setting's number minus your quant's">Change</th>
      <th className="num" title="The number this optimization result uses (new)">New</th></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i} data-changed={r.dir !== 0 ? "1" : "0"}><td>{r.part}</td><td>{r.what}</td><td className="num">{r.now}</td>
        <td className="num">{r.tag ? <b className={r.tag === "removed" ? "down" : "up"}>{r.tag}</b> : r.dir > 0 ? <b className="up">↑ {r.diff}</b> : r.dir < 0 ? <b className="down">↓ {r.diff}</b> : <span className="muted">same</span>}</td>
        <td className="num">{r.dir !== 0 ? <b>{r.v}</b> : <span className="muted">{r.v}</span>}</td></tr>)}</tbody></table></div>
  </div>);
}

function Ranking({ rows, knobs, T, sel, onSel, onRun, busy, te, tl, mark, corrT, jt, only, un, nuf }) {   // un: the list chosen on the unseen days — their numbers first   // only: just the rows better than now — a row keeps its place in the ranking (#31 here = #31 in the comparison)
    // jt: "after 1% slippage" when the numbers shown are not the ones it was ranked by
  const [sorts, setSorts] = useState([]), [show, setShow] = useState(25);
  const W = r => r.all || r.is;                                   // the whole period (older optimizations without it: the ranked days)
  // owner 2026-11-28: "only the first page of the ranking has the P&L line — I found it while sorting": every ranking row has its line now
  // (rep.top_lines); older optimizations keep only the top ones' (te.curves)
  const lines = useMemo(() => new Map([...rows.filter(r => r.curve), ...(tl || []), ...((te && te.curves) || [])].map(c => [keyOf(c.combo), c.curve])), [te, tl, rows]);
  const nLines = lines.size;
  // the non-correlated finder (owner 2026-12-13: "add the correlation column in the existing table … sort and get the top 10 from there, and
  // the correlation rank"): each row's correlation with your quant(s) on the ranked days, from its P&L line (rep.top_lines[].corr)
  const cmap = useMemo(() => new Map([...(tl || []), ...rows].filter(c => c.corr != null).map(c => [keyOf(c.combo), c.corr])), [tl, rows]);
  const crank = useMemo(() => { const v = rows.map(r => cmap.get(keyOf(r.combo))).filter(x => x != null).sort((a, b) => a - b);
    return r => { const c = cmap.get(keyOf(r.combo)); return c == null ? null : v.indexOf(c) + 1; }; }, [rows, cmap]);
  const corrCols = cmap.size ? [{ k: "cr", label: "Correlation", title: "How much this setting's days move with your quant(s): 0 = not at all, 1 = the same days (the ranked days). Lower is better.",
      get: r => { const c = cmap.get(keyOf(r.combo)); return c == null ? 9 : c; }, fmt: v => v === 9 ? "—" : <b className={corrT != null && v <= corrT + 1e-9 ? "up" : "down"}>{v.toFixed(corrT != null && Math.abs(v - corrT) < 0.01 ? 3 : 2)}</b>, num: true, low: true },
    { k: "crk", label: "Corr. rank", title: "1 = the least correlated setting in this list", get: r => { const k = crank(r); return k == null ? 1e9 : k; }, fmt: v => v === 1e9 ? "—" : v, num: true, low: true }] : [];
  const unCols = [{ k: "op", label: "Unseen profit", title: "Profit on the unseen days (the last part of the period)", get: r => r.oos.profit, fmt: v => <b>{inr(Math.round(v))}</b>, sign: true, num: true },
    { k: "uk", label: "Unseen Kelly", title: "Kelly on the unseen days", get: r => r.oos.kelly, fmt: v => <b>{v}</b>, num: true },
    { k: "ud", label: "Unseen worst fall", title: "The worst fall inside the unseen days", get: r => r.oos.max_dd, fmt: v => inr(-Math.round(v)), cls: "down", num: true, low: true },
    { k: "ut", label: "Unseen trades", get: r => r.oos.trades, num: true }, { k: "os", label: "Unseen Sharpe", get: r => r.oos.sharpe, num: true }];
  const hasT = rows.some(r => r.is && r.is[T] != null);         // (a list of settings outside the requested ranking has no score: no empty column)
  const cols = [...knobs.map((k, j) => ({ k: `k${j}`, label: k.label.replace(/^.*· /, ""), title: k.label, get: r => k.values[r.combo[j]], num: true, ...(isTime(k) ? { fmt: v => hhmm(v) } : isLevel(k) ? { get: r => r.combo[j], fmt: v => lvName(k.values[v]) } : {}) })),
    ...(!hasT ? [] : [{ k: "t", label: TNAME[T], title: `The ranking number — worked out on the ranked days only (the days used to choose)${jt ? `, ${jt}` : ""}; every other number is the whole period`, get: r => r.is[T] == null ? -1 : r.is[T], fmt: v => v === -1 ? <span className="muted" title="Not in the requested ranking: it does not meet everything you asked for">—</span> : <b>{fmtT(T, v)}</b>, num: true }]),
    ...corrCols, ...(un ? unCols : []),
    ...(nLines ? [{ k: "pl", label: "P&L line", nosort: true, cls: "spark-td", title: "The profit over the whole period, each line on its own scale — the dashed line is where the unseen days begin",
      get: r => r, fmt: r => { const c = lines.get(keyOf(r.combo)), a = W(r);
        return c ? <span className="spark-w" title={`Profit ${inr(Math.round(a.profit))} · worst fall ${inr(-Math.round(a.max_dd))} · whole period`}><Spark curve={c} days={te.days} mark={mark}/></span>
          : <span className="muted small" title={`This optimization kept the line of its top ${nLines} settings only — click Run ↗ to see this one's`}>—</span>; } }] : []),
    ...(rows[0] && rows[0].recent ? [{ k: "tg", label: "Tags", title: "Better = better than your quant now over the whole period and on the days used to choose · First part only = better only on the days used to choose · Fade = weak in the recent part",
      get: r => (corrT != null ? 0 : isBetter(r) ? 4 : rankedOnly(r) ? 2 : 0) + (r.fade ? 0 : 1), fmt: v => <span className="opt-tags">{v >= 4 ? <i className="tg ok">Better</i> : v >= 2 ? <i className="tg wait">First part only</i> : null}{v % 2 === 0 && <i className="tg bad">Fade</i>}{v === 1 ? "—" : null}</span> }] : []),
    // owner 2026-11-27: "I chose #1 for its very small drawdown — after the test it shows 4 K, why?": these columns showed the RANKED days only
    // (₹1,836), the backtest the whole period (₹4,116 — the fall came on the unseen days). They are the whole period now: what a backtest shows.
    { k: "p", label: "Profit", title: "Whole period — the same as a backtest of this setting", get: r => W(r).profit, fmt: v => inr(Math.round(v)), sign: true, num: true },
    ...(rows[0] && rows[0].recent ? [{ k: "pv", label: "Earlier", title: "Profit in the earlier part of the whole period", get: r => r.prev.profit, fmt: v => inr(Math.round(v)), sign: true, num: true },
      { k: "rc", label: "Recent", title: "Profit in the recent part (the last days of the period)", get: r => r.recent.profit, fmt: v => inr(Math.round(v)), sign: true, num: true }] : []),
    { k: "sm", label: "Steady growth", title: "Whole period", get: r => W(r).smooth, num: true },
    // owner 2026-11-27: "the complete drawdown of the trade, not the earlier or unseen drawdown" — one drawdown column: the whole period
    { k: "dd", label: "Max drawdown (whole period)", title: "The worst fall over the whole period, from the first day to the last — the same as a backtest of this setting", get: r => W(r).max_dd, fmt: v => inr(-Math.round(v)), cls: "down", num: true, low: true },
    { k: "ke", label: "Kelly", title: "Whole period", get: r => W(r).kelly, num: true }, { k: "wp", label: "Win %", title: "Whole period", get: r => W(r).win_pct, num: true },
    { k: "sh", label: "Sharpe", title: "Whole period", get: r => W(r).sharpe, num: true },
    { k: "tr", label: "Trades", title: "Whole period", get: r => W(r).trades, num: true },
    ...(un ? [] : [{ k: "op", label: "Unseen profit", title: nuf ? "Profit on the last part of the period" : "Profit on the days never used to choose (the last part of the period)", get: r => r.oos.profit, fmt: v => inr(Math.round(v)), sign: true, num: true },
    { k: "os", label: "Unseen Sharpe", get: r => r.oos.sharpe, num: true }]), { k: "h", label: "Holds", get: r => r.holds ? 1 : 0, fmt: v => v ? <span className="up">✓</span> : <span className="down">✗</span> },

    { k: "rb", label: "Robust", title: "Robustness score out of 100: neighbours · walk-forward · deflated Sharpe · consistency", get: r => r.robust ? r.robust.score : -1,
      fmt: v => v < 0 ? "—" : <b className={v >= 60 ? "up" : v < 40 ? "down" : ""}>{v}</b>, num: true }];
  const sorted = useMemo(() => {
    const idx = rows.map((r, i) => i).filter(i => !only || isBetter(rows[i]));
    if (!sorts.length) return idx;
    return idx.sort((a, b) => { for (const [k, dir] of sorts) { const c = cols.find(x => x.k === k), va = c.get(rows[a]), vb = c.get(rows[b]); if (va !== vb) return (va < vb ? -1 : 1) * dir; } return a - b; });
  }, [rows, sorts, only]);   // eslint-disable-line react-hooks/exhaustive-deps
  const click = (e, c) => {
    if (c.nosort) return;
    const at = sorts.findIndex(x => x[0] === c.k), dir0 = c.low ? 1 : -1;
    if (e.shiftKey) setSorts(at < 0 ? [...sorts, [c.k, dir0]] : sorts.map((x, i) => i === at ? [x[0], -x[1]] : x));
    else setSorts(at === 0 && sorts.length === 1 ? [[c.k, -sorts[0][1]]] : [[c.k, dir0]]);
  };
  return (<>
    <div className="row" style={{ gap: 8 }}><span className="muted small" id="opt-rank-note">Every number is the <b>whole period</b> — what a backtest of that setting shows —
      except {!hasT ? "" : nuf ? `${TNAME[T]}${jt ? ` (${jt})` : ""}, and ` : `${TNAME[T]}, worked out on the ranked days${jt ? ` ${jt}` : ""}, and `}the Unseen columns.{nLines ? " The P&L line shows how the profit grew: smooth and rising is steady; long flat or falling stretches are drawdowns." : ""} Click a column to sort; <b>Shift + click</b> to sort by more columns.</span>
      {sorts.length > 0 && <button type="button" className="ghost sm" id="opt-unsort" onClick={() => setSorts([])}>Back to the ranking</button>}</div>
    <div className="tw"><table className="t sw-t"><thead><tr><th>#</th>{cols.map(c => { const at = sorts.findIndex(x => x[0] === c.k);
      return <th key={c.k} className={`${c.num ? "num" : ""}${c.nosort ? "" : " srt"}${at >= 0 ? " on" : ""}`} title={c.title || `Sort by ${c.label}`} data-col={c.k} onClick={e => click(e, c)}
        aria-sort={at >= 0 ? (sorts[at][1] > 0 ? "ascending" : "descending") : "none"}>{c.label}{at >= 0 && <i>{sorts[at][1] > 0 ? "▲" : "▼"}{sorts.length > 1 ? at + 1 : ""}</i>}</th>; })}<th/></tr></thead>
      <tbody>{sorted.slice(0, show).map(i => { const r = rows[i];
        return <tr key={r.combo.join("-")} data-rank={r.rk || i + 1} className={`click${keyOf(r.combo) === sel ? " picked" : ""}`} onClick={() => onSel(keyOf(r.combo))}>
          <td>{r.rk || i + 1}</td>{cols.map(c => { const v = c.get(r); return <td key={c.k} className={`${c.num ? "num" : ""} ${c.sign ? (v >= 0 ? "up" : "down") : c.cls || ""}`}>{c.fmt ? c.fmt(v) : v}</td>; })}
          <td><button type="button" className="ghost sm" disabled={busy} onClick={e => { e.stopPropagation(); onRun(r.combo); }}>Run ↗</button></td></tr>; })}</tbody></table></div>
    {sorted.length > show && <button type="button" className="ghost sm" style={{ alignSelf: "flex-start" }} onClick={() => setShow(show + 50)}>Show more ({sorted.length - show} left)</button>}
  </>);
}

// ── how long an optimization takes (owner 2026-11-27: "the proper estimation of the timing — it shows the wrong timing"): three phases,
// each measured on this quant's own earlier optimizations — loading the data (the quant's own run included), testing the settings (a
// speed), and the report (a base + a small time a setting: 1 crore took 9 min). Before the first measured run: a first estimate from the
// quant's backtest time, said so on the screen.
const RP = 54e-6;
export function timeModel(list, info, method) {
  const bt = info && info.seconds ? info.seconds : 8, want = method === "smart" ? "python" : "sweep";
  const done = (list || []).filter(x => x.status === "done" && x.summary && x.summary.tested > 20);
  const m = done.find(x => x.summary.phases && x.summary.phases.engine === want && x.summary.phases.tested > 20);
  if (m) { const p = m.summary.phases; return { load: p.load, rate: p.rate, rb: Math.max(2, p.report - p.tested * RP), from: m.id }; }
  const d = { load: 15 + 1.5 * bt, rb: 5 + bt, rate: want === "sweep" ? 8000 : 150, from: null };
  const o = done.find(x => (x.summary.engine || "python") === want && x.created_at >= "2026-11-26T14:15");
  if (o) { const t = o.summary.seconds - d.load - d.rb - o.summary.tested * RP; if (t > 1) { d.rate = o.summary.tested / t; d.from = o.id; } }
  return d;
}
export const estOf = (m, n) => { const e = { load: m.load, test: n / m.rate, report: m.rb + n * RP }; e.all = e.load + e.test + e.report; return e; };
export const durS = s => s == null || !isFinite(s) ? "—" : s < 50 ? `about ${Math.max(5, Math.round(s / 5) * 5)} s` : s < 3600 ? `about ${Math.max(1, Math.round(s / 60))} min`
  : `about ${Math.floor(s / 3600)} h ${Math.round(s % 3600 / 60)} min`;

// a running optimization (owner 2026-11-26: "show how many combinations are testing … and the timer reducing"): what it is doing now
// (waiting · loading the data · testing · preparing the report), combinations, tested, the speed over the last half minute, how long it
// has run, and the time left for ALL the phases, counting down every second
function Progress({ job, model }) {
  const msg = job.message || "", m = /([\d,]+) of ([\d,]+) settings tested/.exec(msg), rp = /([\d,]+) settings tested — preparing the report/.exec(msg);
  const total = m ? +m[2].replace(/,/g, "") : (job.strategy.budget || 0), done = rp ? +rp[1].replace(/,/g, "") : m ? +m[1].replace(/,/g, "") : 0;
  const seen = React.useRef([]), ph = React.useRef({}), first = React.useRef(null), [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  useEffect(() => { if (m && done > 0 && !first.current) first.current = [Date.now(), done]; if (m) { const a = seen.current; if (!a.length || a[a.length - 1][1] !== done) a.push([Date.now(), done]); while (a.length > 2 && a[a.length - 1][0] - a[0][0] > 30000) a.shift(); } }, [done]);   // eslint-disable-line react-hooks/exhaustive-deps
  const phase = job.status === "queued" ? "wait" : rp || (m && total > 0 && done >= total) ? "report" : m ? "test" : "load";
  if (!ph.current[phase]) ph.current[phase] = Date.now();
  const a = seen.current, rate = a.length > 1 ? (a[a.length - 1][1] - a[0][1]) / Math.max(1, (a[a.length - 1][0] - a[0][0]) / 1000) : 0;
  const est = estOf(model, total), began = job.started_at ? Date.parse(job.started_at) : null;
  const left = phase === "wait" ? null : phase === "load" ? Math.max(5, est.load - (now - (began || ph.current.load)) / 1000) + est.test + est.report
    : phase === "test" ? Math.max(0, (total - done) / (rate > 0 ? rate : model.rate) - (rate > 0 ? (now - a[a.length - 1][0]) / 1000 : 0)) + est.report
    : Math.max(3, est.report - (now - ph.current.report) / 1000);
  const clock = v => v == null ? "—" : v >= 3600 ? `${Math.floor(v / 3600)} h ${String(Math.floor(v % 3600 / 60)).padStart(2, "0")} min`
    : `${String(Math.floor(v / 60)).padStart(2, "0")}:${String(Math.floor(v % 60)).padStart(2, "0")}`;
  const cell = (l, v, id) => <div className="pg-c" id={id}><span>{l}</span><b>{v}</b></div>;
  // the smart optimizer: its step (and the time left of the whole job, from its budget)
  // the smart optimizer: its step — the message before " · N of M settings tested" (e.g. "Remove first · round 2 · tuning 8 numbers together")
  const smartJob = ["smartauto", "genmut", "corrfind", "agent", "adjres", "steps"].includes(job.strategy.method);
  const stepTxt = smartJob && msg && !/^[\d,]+ /.test(msg) && !/^Loading/.test(msg) ? msg.split(/ · [\d,]+ (?:of [\d,]+ )?settings tested/)[0].replace(/[ ·]+$/, "") : null;
  const word = stepTxt ? stepTxt : { wait: "Waiting its turn in the queue", load: "Loading the data", test: "Testing the settings", report: "Preparing the report" }[phase];
  // smart: the first guess from the budget, then — once a tenth of the budget is used — what the pace so far says (it may finish early)
  const ran = began ? (now - began) / 1000 : 0, frac = total ? done / total : 0;
  const guess = estOf(model, job.strategy.budget || 0).all + 30 + 2 * model.rb - ran;
  // the genetic mutation (owner 2026-11-29: "time left 00:05" while hours remained): every quant it tries is a whole backtest — its own pace
  // so far is the only true guide (the fast engine's speed is not). Owner 2026-12-04 ("why the 10 lakh mutation taking too much time": it
  // showed 3 h 57 min for about an hour): the pace is counted only while it tests — from the first count this page saw — never over the
  // minutes it spent preparing (every gene worked out, the check) before the first quant was tested
  const gmJob = job.strategy.method === "genmut";
  const f0 = first.current, last = a.length ? a[a.length - 1] : null;
  const pace = f0 && last && last[0] - f0[0] >= 20000 && last[1] > f0[1] ? (last[1] - f0[1]) / ((last[0] - f0[0]) / 1000) : null;
  // the genetic optimization the same (owner 2026-12-05: "Time left 00:05" at 4 % — the first guess came from the fast engine's speed): its own
  // pace while it tests; the budget is its most, so it may finish sooner
  const leftAll = smartJob ? (pace ? Math.max(0, (total - done) / pace - (now - last[0]) / 1000) + (gmJob ? 60 : 30 + 2 * model.rb) : null) : left;
  return <div className="opt-prog" id="opt-prog" data-phase={phase}>
    <div className="pg-row">{cell("Now", word, "pg-phase")}{cell(smartJob ? "Budget" : "Combinations", total.toLocaleString("en-IN"), "pg-total")}{cell("Tested", done.toLocaleString("en-IN"), "pg-done")}
      {cell("Speed", phase === "test" && rate > 0 ? `${Math.round(rate * 60).toLocaleString("en-IN")} a minute` : phase === "test" ? "measuring…" : "—", "pg-rate")}
      {cell("Running for", began ? clock(Math.max(0, (now - began) / 1000)) : "—", "pg-run")}
      {cell("Time left", smartJob && leftAll == null ? "measuring…" : clock(smartJob ? leftAll : left), "pg-time")}</div>
    <div className={`sbar${phase === "report" || phase === "load" ? " busy" : ""}`}><i className="hit" style={{ width: `${phase === "report" ? 100 : total ? Math.min(100, 100 * done / total) : 0}%` }}/></div>
    <small className="muted">{phase === "load" ? "The option data and your quant's own indicators are read once — then every setting reuses them." : phase === "report"
      ? "Every setting is tested — now the ranking, the checks against luck and the curves are worked out." : phase === "test" ? "The time left includes preparing the report." : ""}</small></div>;
}

// ── the result page (owner 2026-11-27: "the comparison of the real quant with the optimized output … a proper page that gives the real
// picture of the optimization … there is a graph below I don't know what it is … what is the use of the Monte Carlo"): a verdict with its
// checklist, your quant against the optimized setting (the numbers side by side, both profit lines on one chart, what changes), the ranking,
// and "Can you trust it?" in plain words — the expert views (walk-forward table, the Monte Carlo spread, which numbers matter) folded in.
const money = v => v == null || !isFinite(v) ? "—" : inr(Math.round(v));
const pctTxt = (a, b) => a > 0 ? ` (${b >= a ? "+" : "−"}${Math.abs(Math.round(100 * (b - a) / a))}%)` : "";

// ── what was asked (owner 2026-12-27, the two choosers together): the aim, every ticked condition, and what may never be given up — the same rule as the
// engine's (optimise.wins / beat). `whole` on a row = the rule over the whole period; `beats` = on the days used to choose. Better = both.
const GF = { smooth: ["smooth", 1], drawdown: ["max_dd", -1], profit: ["profit", 1], kelly: ["kelly", 1], sharpe: ["sharpe", 1], trades: ["trades", -1], win: ["win_pct", 1], ratio: ["ratio", 1] };
const GLABEL = { smooth: "Steady growth", drawdown: "Worst fall", profit: "Profit", kelly: "Kelly", sharpe: "Sharpe ratio", trades: "Trades", win: "Winning trades", ratio: "Profit ÷ worst fall" };
const isBetter = r => !!r.beats && r.whole !== false, rankedOnly = r => !!r.beats && r.whole === false;
const goalMet = (g, a, b, tg) => { const [f, sg] = GF[g], x = a[f], y = b[f];
  if (g === "trades" && tg && tg.trades != null) return Math.abs(x - tg.trades) <= 0.1 * tg.trades || Math.abs(x - tg.trades) < Math.abs(y - tg.trades);
  return g === "kelly" && tg && tg.kelly != null ? x >= tg.kelly : sg * x > sg * y; };
const askedOf = sm => { const must = sm.must || [];
  return [[sm.focus, "aim"], ...must.map(g => [g, "must"]), ...["profit", "kelly", "drawdown"].filter(g => g !== sm.focus && !must.includes(g)).map(g => [g, "keep"])]; };
function condRows(rep, s) {
  const nuf = nufOf(rep), sm = rep.summary, c = rep.current, share = rep.in_days / Math.max(1, rep.in_days + rep.out_days);
  const one = (g, how, a, b, tg) => { if (!a || !b) return null; const [f, sg] = GF[g]; return how === "keep" ? sg * a[f] >= sg * b[f] - 0.02 * Math.abs(b[f]) : goalMet(g, a, b, tg); };
  return askedOf(sm).map(([g, how]) => ({ g, how, now: c.all[GF[g][0]], v: s.all[GF[g][0]], whole: one(g, how, s.all, c.all, sm.tg),
    ranked: nuf ? one(g, how, s.all, c.all, sm.tg) : one(g, how, s.is, c.is, sm.tg && sm.tg.trades != null ? { ...sm.tg, trades: Math.max(1, sm.tg.trades * share) } : sm.tg) }));
}
const connected = rep => !!(rep.summary && rep.summary.focus && Array.isArray(rep.summary.must) && rep.current);
function CondCard({ rep, s, name, id = "opt-conds", title, chip, children }) {
  const rows = condRows(rep, s), asked = rows.filter(r => r.how !== "keep"), n = asked.filter(r => r.whole).length, tg = rep.summary.tg;
  const f = (g, v) => v == null || !isFinite(v) ? "—" : g === "profit" || g === "drawdown" ? money(v) : g === "win" ? `${v}%` : g === "trades" ? Number(v).toLocaleString("en-IN") : String(v);
  const ic = ok => ok == null ? <span className="muted">—</span> : ok ? <span className="up">✓</span> : <span className="down">✗</span>;
  const say = r => r.how === "keep" ? "not worse (2% allowed)" : mustSay(r.g, tg);
  return <div className="card c-pad" id={id}>
    <div className="c-h"><h3>{title || "What you asked for"}</h3><span className={`chip ${n === asked.length ? "ok" : "bad"}`} data-met={`${n}/${asked.length}`}>{n} of {asked.length} better over the whole period</span>{chip}
      <Info label="About what you asked for">Your aim and every condition you ticked, for {name}, against your quant now. <b>Whole period</b> is what a backtest of the setting shows. <b>Days used to
        choose</b> is the part the search could see{nufOf(rep) ? " (here the whole period, because you asked for no fade at the end)" : ""}. A setting counts as better only when both agree. The rows “not worse” were not ticked; they are only kept from getting worse.</Info></div>
    <div className="tw"><table className="t vs-t cond-t"><thead><tr><th>You asked for</th><th className="num">Now</th><th className="num">{name}</th><th>Whole period</th><th>Days used to choose</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.g} data-cond={r.g} data-how={r.how} data-ok={r.whole ? 1 : 0}><td>{r.how === "keep" ? <span className="muted">{GLABEL[r.g]} {say(r)}</span> : <><b>{GLABEL[r.g]}</b> <span className="muted small">{say(r)}{r.how === "aim" ? " · your aim" : ""}</span></>}</td>
        <td className="num">{f(r.g, r.now)}</td><td className="num"><b>{f(r.g, r.v)}</b></td><td>{ic(r.whole)}</td><td>{ic(r.ranked)}</td></tr>)}</tbody></table></div>
    {children}</div>;
}

function checklist(rep, b) {
  const c = rep.current, mc = rep.mc, mn = rep.mc_now, out = [];
  if (connected(rep)) {
    const money2 = g => g === "profit" || g === "drawdown", T = { profit: ["More profit", "Less profit"], kelly: ["Higher Kelly", "Kelly not higher"], drawdown: ["Smaller fall", "Fall not smaller"], trades: ["Fewer trades", "Not fewer trades"],
      smooth: ["Steadier", "Not steadier"], sharpe: ["Better Sharpe", "Sharpe not better"], win: ["Wins more often", "Wins less often"], ratio: ["Better profit ÷ fall", "Profit ÷ fall not better"] };
    condRows(rep, b).forEach(r => { const tt = r.g === "trades" && rep.summary.tg && rep.summary.tg.trades != null ? ["Near your trade count", "Far from your trade count"] : T[r.g], v = x => money2(r.g) ? money(x) : x;
      out.push([r.g === "drawdown" ? "dd" : r.g, !!r.whole, `${GLABEL[r.g]} over the whole period: ${v(r.now)} → ${v(r.v)}`, r.how === "keep" ? `${GLABEL[r.g]} ${r.whole ? "kept" : "worse"}` : tt[r.whole ? 0 : 1]]); });
  } else if (c) {
    const up = b.all.profit > c.all.profit;
    out.push(["profit", up, `${up ? "More profit over the whole period" : "No more profit than your quant now"}: ${money(c.all.profit)} → ${money(b.all.profit)}${pctTxt(c.all.profit, b.all.profit)}`, up ? "More profit" : "Less profit"]);
    out.push(["dd", b.all.max_dd <= c.all.max_dd, `${b.all.max_dd <= c.all.max_dd ? "A worst fall as small or smaller" : "A bigger worst fall"}: ${money(c.all.max_dd)} → ${money(b.all.max_dd)}`, b.all.max_dd <= c.all.max_dd ? "Smaller fall" : "Bigger fall"]);
    out.push(["kelly", b.all.kelly >= c.all.kelly, `Risk per trade (Kelly) ${b.all.kelly >= c.all.kelly ? "as good or better" : "worse"}: ${c.all.kelly} → ${b.all.kelly}`, b.all.kelly >= c.all.kelly ? "Kelly as good" : "Lower Kelly"]);
  }
  out.push(["holds", !!b.holds, b.holds ? `It made money on the unseen days: ${money(b.oos.profit)}${nufOf(rep) ? " (those days were used to refuse fading settings)" : " on days it never saw while it was chosen"}${c && c.oos ? ` (your quant now: ${money(c.oos.profit)})` : ""}`
    : `It did not hold up on the unseen days (${money(b.oos.profit)})${nufOf(rep) ? "" : ", the days it never saw while it was chosen"}`, b.holds ? "Holds on unseen days" : "Fails on unseen days"]);
  if (rep.years) { const y = rep.years; out.push(["years", y.grade === 2 && y.worst > 0, y.worst > 0 ? `Every year made money after ${y.slip}% slippage; the weakest made ${money(y.worst)}`
    : `${y.up} of ${y.of} years made money after ${y.slip}% slippage; the worst lost ${money(Math.abs(y.worst))}`, y.worst > 0 ? "Every year made money" : "A losing year"]); }
  if (b.recent) out.push(["fade", !b.fade, b.fade ? `It is fading: the recent part (last ${rep.recent_pct}%) earned only ${money(b.recent.profit)}`
    : `Still earning in the recent part (last ${rep.recent_pct}%): ${money(b.recent.profit)}`, b.fade ? "Fading lately" : "No recent fade"]);
  if (b.robust) out.push(["robust", b.robust.score >= 60, b.robust.score >= 60 ? `Not a lucky lone setting: the settings around it do well too (robustness ${b.robust.score} / 100)`
    : `It may be a lucky lone setting: robustness ${b.robust.score} / 100 (60 or more is wanted)`, b.robust.score >= 60 ? "Robust" : "May be a lucky spike"]);
  const pbo = rep.robustness && rep.robustness.pbo;
  if (pbo) out.push(["pbo", pbo.value < 50, `The chance that this optimization's winner is only luck: ${pbo.value}% (below 50% is wanted)`, pbo.value < 50 ? "Unlikely to be luck" : "Could be luck"]);
  if (mc) out.push(["mc", mc.prob_loss <= 10, `If luck had gone differently, the chance of ending with a loss: ${mc.prob_loss}%${mn ? ` (your quant now: ${mn.prob_loss}%)` : ""}; 10% or less is wanted`, mc.prob_loss <= 10 ? "Low loss chance" : "High loss chance"]);
  return out;
}

// owner 2026-12-26: "the actual P&L is 1,83,280 … on its mutation it shows a lesser value" — the search charges slippage, the quant's page did not, and
// nothing said so. The comparison starts at the slippage of the quant's own page (engine/plain.py works both quants out there too); the switch shows it as
// the search judged it. An optimization made before that: a plain note.
const slipOf = s => +((s && s.options) || {}).slippage_pct || 0;
export const slipTxt = v => v > 0 ? `${v}% slippage` : "no slippage";
export const SlipSeg = ({ id, own, judged, at, set }) => <Seg id={id} value={at} onChange={set} options={[["own", `As on your quant's page · ${slipTxt(own)}`], ["judged", `As judged · ${slipTxt(judged)}`]]}/>;
function SlipSwitch({ judged, own, pl, at, set, now, pick }) {
  if (Math.abs(judged - own) < 1e-9) return judged > 0 ? <p className="muted small" id="opt-slip-note">All numbers are after {judged}% slippage on every buy and sell, the same as on your quant's page.</p> : null;
  if (!pl) return <div className="note" id="opt-slip-note">These numbers are after <b>{slipTxt(judged)}</b>{judged > 0 ? " on every buy and sell" : ""}; your quant's own page shows {slipTxt(own)}, so its profit there is different. Edit and run again to see both here.</div>;
  const line = (k, a, b) => <button type="button" role="radio" aria-checked={at === k} data-at={k} className={`fchip ${at === k ? "on" : ""}`} onClick={() => set(k)}>
    {k === "own" ? `As on your quant's page · ${slipTxt(own)}` : `As this search judged it · ${slipTxt(judged)}`}</button>;
  const [a0, b0, a1, b1] = [pl.current.all.profit, pick.all.profit, now.all.profit, pick.judged.profit], flip = Math.sign(b0 - a0) !== Math.sign(b1 - a1);
  return <div id="opt-slip-sw" style={{ display: "grid", gap: 8, margin: "10px 0" }}><div className="row" role="radiogroup" aria-label="Slippage of this comparison" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>{line("own")}{line("judged")}
    <Info label="About slippage here">The search charges {slipTxt(judged)} on every buy and sell while it chooses, because a real order rarely gets the exact price on the screen. Your quant's page shows {slipTxt(own)}.
      The switch changes the numbers on the whole page: the steps, this comparison, the ranking and what follows. What was chosen does not change: the verdict, the order of the ranking and the checks against luck are always judged after {slipTxt(judged)}.</Info></div>
    {flip && <p className="note" id="opt-slip-flip">The answer depends on slippage: with {slipTxt(own)} the {b0 > a0 ? "researched" : "old"} quant earns more ({money(a0)} old, {money(b0)} researched); with {slipTxt(judged)} the {b1 > a1 ? "researched" : "old"} one
      does ({money(a1)} old, {money(b1)} researched).</p>}</div>;
}

// your quant now against one optimized setting, number by number: which is better, by how much
function CompareTable({ rep, s, withMc }) {
  const c = rep.current;
  const rows = [["Profit · whole period", c.all.profit, s.all.profit, "money", 1], ["Profit · unseen days", c.oos && c.oos.profit, s.oos.profit, "money", 1],
    ...(s.recent ? [[`Profit · recent ${rep.recent_pct}%`, c.recent.profit, s.recent.profit, "money", 1]] : []),
    ["Worst fall (max drawdown)", c.all.max_dd, s.all.max_dd, "money", -1], ["Trades", c.all.trades, s.all.trades, "num", 0],
    ["Winning trades", c.all.win_pct, s.all.win_pct, "pct", 1], ["Risk per trade (Kelly)", c.all.kelly, s.all.kelly, "num", 1],
    ["Sharpe ratio", c.all.sharpe, s.all.sharpe, "num", 1], ["Steady growth (out of 100)", c.all.smooth, s.all.smooth, "num", 1],
    ...(withMc && rep.mc ? [["Chance of a loss if luck changes", rep.mc_now && rep.mc_now.prob_loss, rep.mc.prob_loss, "pct", -1],
      ["A fall to be ready for (1 in 20)", rep.mc_now && rep.mc_now.dd.p95, rep.mc.dd.p95, "money", -1]] : [])];
  const f = (v, k) => v == null || !isFinite(v) ? "—" : k === "money" ? money(v) : k === "pct" ? `${v}%` : String(v);
  const diff = (a, b, k) => { if (a == null || b == null) return ["—", ""]; const d = Math.round((b - a) * 100) / 100;
    const t = d === 0 ? "same" : k === "money" ? `${d > 0 ? "+" : "−"}${money(Math.abs(d))}` : `${d > 0 ? "+" : "−"}${Math.abs(d)}${k === "pct" ? " pts" : ""}`; return [t, d]; };
  return <div className="tw"><table className="t vs-t" id="opt-vs"><thead><tr><th/><th className="num">Old quant</th><th className="num">Researched</th><th className="num">Difference</th><th/></tr></thead>
    <tbody>{rows.map(([l, a, b, k, better]) => { const [t, d] = diff(a, b, k), good = better && d !== "" && d !== 0 ? Math.sign(d) * better : 0;
      return <tr key={l} data-row={l}><td>{l}</td><td className="num">{f(a, k)}</td><td className="num"><b>{f(b, k)}</b></td>
        <td className={`num ${good > 0 ? "up" : good < 0 ? "down" : "muted"}`}>{t}</td>
        <td className="small">{good > 0 ? <span className="up">✓ better</span> : good < 0 ? <span className="down">✗ worse</span> : ""}</td></tr>; })}</tbody></table></div>;
}

// a folded view: its content (charts measure their width) is drawn only once opened
function Fold({ label, children }) {
  const [open, setOpen] = useState(false);
  return <details className="opt-more" onToggle={e => setOpen(e.currentTarget.open)}><summary>{label}</summary>{open && children}</details>;
}

// the pace of a part = its profit a day; the recent part's pace against the earlier part's (1 = the same pace)
const paceOf = (x, pct) => x && x.prev && x.recent && x.prev.profit > 0 ? (x.recent.profit / pct) / (x.prev.profit / (100 - pct)) : null;
// owner 2026-11-27: "some insights — is it really good, how much is it reliable, less fade"
function Insights({ rep, s, withMc }) {
  const c = rep.current, pbo = rep.robustness && rep.robustness.pbo, pct = rep.recent_pct;
  const tile = (id, h, tone, big, sub) => <div key={id} className={`ins t-${tone}`} id={id}><span>{h}</span><b>{big}</b><small>{sub}</small></div>;
  const out = [];
  if (c) {
    const d = s.all.profit - c.all.profit, ddb = s.all.max_dd <= c.all.max_dd;
    out.push(tile("ins-better", "Is it really better?", isBetter(s) ? "ok" : d > 0 || s.beats ? "wait" : "bad", isBetter(s) ? (connected(rep) ? "Yes, on all you asked" : "Yes, in every way") : d > 0 || s.beats ? "Partly" : "No",
      `${d >= 0 ? "+" : "−"}${money(Math.abs(d))}${pctTxt(c.all.profit, s.all.profit)} profit · ${ddb ? "a smaller" : "a bigger"} worst fall (${money(s.all.max_dd)} vs ${money(c.all.max_dd)})`));
  }
  const sc = s.robust ? s.robust.score : null;
  const grade = sc == null ? (s.holds ? "Medium" : "Low") : sc >= 60 && s.holds && (!pbo || pbo.value < 50) ? "High" : sc >= 40 && s.holds ? "Medium" : "Low";
  out.push(tile("ins-reliable", "How reliable?", grade === "High" ? "ok" : grade === "Medium" ? "wait" : "bad", grade,
    `${sc != null ? `robustness ${sc} / 100 · ` : ""}${s.holds ? "held up" : "did not hold up"} on unseen days (${money(s.oos.profit)})${pbo ? ` · ${pbo.value}% chance of luck` : ""}`));
  const p = paceOf(s, pct), p0 = paceOf(c, pct);
  out.push(tile("ins-fade", "Is it fading?", s.fade ? "bad" : p != null && p < 0.8 ? "wait" : "ok", s.fade ? "Yes, fading" : p != null && p < 0.8 ? "Slowing a little" : "No fade",
    p != null ? `the last ${pct}% earned at ${Math.round(100 * p)}% of its earlier pace${p0 != null ? ` (your quant now: ${Math.round(100 * p0)}%)` : ""}` : `recent part: ${money(s.recent && s.recent.profit)}`));
  if (withMc && rep.mc) out.push(tile("ins-luck", "If luck changes", rep.mc.prob_loss <= 10 ? "ok" : rep.mc.prob_loss <= 30 ? "wait" : "bad", `${rep.mc.prob_loss}% chance of a loss`,
    `be ready for a fall of ${money(rep.mc.dd.p95)} (1 in 20)${rep.mc_now ? ` · your quant now: ${rep.mc_now.prob_loss}%, ${money(rep.mc_now.dd.p95)}` : ""}`));
  else out.push(tile("ins-unseen", "On the unseen days", s.oos.profit > 0 ? "ok" : "bad", money(s.oos.profit), c && c.oos ? `your quant now: ${money(c.oos.profit)}` : "days never used to choose it"));
  return <div className="ins-row" id="opt-insights">{out}</div>;
}

// ── the non-correlated finder's result (owner 2026-12-13: "the correlation difference between the quant I gave and the one the system made … choose
// any row of the table → see it against the original in the top graph with the stats … remove the unwanted stats … remove the top-10 table …
// remove 'What the genetic mutation did'"). The stages the engine walked (engine/corrfind.py) in a compact list.
function togetherOf(refs, curve) {                       // refs: the reference quants' cumulative profit per day · curve: [[day, cum]] of traded days
  const n = refs.length, row = new Array(n).fill(0);
  let j = 0, last = 0;
  for (let i = 0; i < n; i++) { while (j < curve.length && curve[j][0] <= i) { last = curve[j][1]; j++; } row[i] = last; }
  const tog = refs.map((v, i) => v + row[i]);
  const fall = a => { let hi = 0, dd = 0; for (const v of a) { hi = Math.max(hi, v); dd = Math.min(dd, v - hi); } return dd; };
  return { row, tog, refs: { profit: refs[n - 1] || 0, dd: fall(refs) }, pick: { profit: row[n - 1] || 0, dd: fall(row) }, together: { profit: tog[n - 1] || 0, dd: fall(tog) } };
}

// the LENS Agent's result (engine/agent.py): its own quant against the template it started from — a new quant has no "quant now" (owner
// 2026-12-13: "I gave a new quant … how does it compare with my old strategy") — the trade count asked, every step, the saved quant
// the agent's quant with and without slippage, worked out in the browser from its own backtest's trades (owner 2026-12-13: "slippage
// profit, slippage DD … all that belongs to the slippage in the research's final table … the option to change the slippage in the table")
function AgentSlip({ qid, slip0 }) {
  const [run, setRun] = useState(null), [err, setErr] = useState(""), [slip, setSlip] = useState(String(slip0));
  useEffect(() => {
    let live = true, t = null;
    const load = async () => {
      try {
        const qq = await api(`/api/quants/${qid}`);
        const rr = qq.run_id ? await api(`/api/bt/runs/${qq.run_id}`) : null;
        if (!live) return;
        setRun(rr);
        if (!rr || !["done", "failed", "cancelled"].includes(rr.status)) t = setTimeout(load, 4000);
      } catch (e) { if (live) setErr(e.message); }
    };
    load();
    return () => { live = false; clearTimeout(t); };
  }, [qid]);
  const res = run && run.status === "done" ? run.result || {} : null;
  const z = res ? +(res.slippage_pct || 0) : 0;
  const S0 = useMemo(() => res ? summarize(view(withSlippage(run.trades || [], 0, z), null, false), res.run_days) : null, [run]);   // eslint-disable-line
  const S1 = useMemo(() => res ? summarize(view(withSlippage(run.trades || [], +slip || 0, z), null, false), res.run_days) : null, [run, slip]);   // eslint-disable-line
  const rows = S0 && S1 ? [["Profit", "profit", money, 1], ["Worst fall (max drawdown)", "max_drawdown", money, -1], ["Risk per trade (Kelly × 5)", "risk_per_trade", v => (+v).toFixed(2), 1],
    ["Win %", "win_pct", v => `${v}%`, 1], ["Average profit", "avg_profit", money, 1], ["Average loss", "avg_loss", money, -1], ["Trades", "trades", v => Number(v).toLocaleString("en-IN"), 0]] : [];
  const left = S1 && S0 && S0.profit ? Math.round(100 * S1.profit / S0.profit) : null;
  return <div id="agent-slip">
    <div className="row" style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}><b>After slippage</b>
      <label className="muted small">Slippage % <input type="number" id="agent-slip-n" min="0" max="5" step="0.1" value={slip} onChange={e => setSlip(e.target.value)} style={{ width: 80 }}/></label>
      <small className="muted">every buy fills that much higher and every sell lower, at entry and exit — the agent judged every step at {slip0}%</small>
      {left != null && <span className={`chip ${S1.profit > 0 ? "up" : "bad"}`} id="agent-slip-keep">{S1.profit > 0 ? `keeps ${left}% of the profit` : "loses money after slippage"}</span>}</div>
    {err ? <div className="err-box">{err}</div> : !run || run.status === "queued" || run.status === "running" ? <small className="muted" id="agent-slip-wait">The quant's backtest is running — the slippage numbers appear when it is done…</small>
      : !res ? <small className="muted">The quant's backtest did not finish — open the quant and run it again.</small>
      : <div className="tw"><table className="t vs-t" id="agent-slip-t"><thead><tr><th/><th className="num">No slippage</th><th className="num">After {+slip || 0}% slippage</th><th className="num">Change</th></tr></thead>
        <tbody>{rows.map(([l, k, f, dir]) => { const a = S0[k], b = S1[k], d = b - a;
          return <tr key={k} data-k={k}><td>{l}</td><td className="num">{f(a)}</td><td className="num">{f(b)}</td>
            <td className={`num ${dir && Math.abs(d) > 1e-9 ? (d * dir > 0 ? "up" : "down") : "muted"}`}>{dir ? (Math.abs(d) < 1e-9 ? "—" : `${d > 0 ? "+" : "−"}${k === "risk_per_trade" ? Math.abs(d).toFixed(2) : k === "win_pct" ? `${Math.abs(d).toFixed(2)}%` : money(Math.abs(d))}`) : "—"}</td></tr>; })}</tbody></table></div>}
  </div>;
}

function AgentReport({ ag, rep }) {
  const n = ag.max_trades ? +ag.max_trades : 0, S = ag.start, F = ag.final;
  const a = S && S.row && S.row.all, b = F && F.row && F.row.all;
  const rows = a && b ? [["Profit (whole period)", a.profit, b.profit, money, 1], ["Worst fall", a.max_dd, b.max_dd, money, -1], ["Kelly", a.kelly, b.kelly, v => v == null ? "—" : (+v).toFixed(2), 1],
    ["Trades", a.trades, b.trades, v => v == null ? "—" : Number(v).toLocaleString("en-IN"), 0], ["Win %", a.win_pct, b.win_pct, v => v == null ? "—" : `${v}%`, 1],
    ["Unseen days' profit", S.row.oos && S.row.oos.profit, F.row.oos && F.row.oos.profit, money, 1]] : [];
  const same = ag.nothing_better, sl = ag.slippage_pct ? ` · ${ag.slippage_pct}% slippage` : "";
  return <div className="card c-pad" id="opt-agent">
    <div className="c-h"><h3>What the LENS Agent made</h3>
      <span className="chip">{ag.priority_text}</span>
      {n ? <span className="chip">around {n.toLocaleString("en-IN")} trades</span> : null}
      <small className="muted">{Number(ag.used).toLocaleString("en-IN")} of {Number(ag.budget).toLocaleString("en-IN")} settings · {(ag.stages || []).filter(x => !x.restart && !x.skipped).length} steps · {Math.round(ag.seconds / 60)} min</small>
      <Info label="About the LENS Agent">It made {(ag.templates || []).length} starting quants from the templates, then took turns between the genetic
        mutation and the genetic optimization, each step starting from the best so far. A step was kept only when it was better over the whole period
        for what you chose{n ? ` and its trades stayed around ${n.toLocaleString("en-IN")} (±10% aimed for, never past ±20%)` : ""}; otherwise it went back to the best so far.
        Below, the quant it made is compared with the template it started from — this is a new quant, there is no earlier version of it.</Info></div>
    {n && b ? <p className={`note ${ag.trades_ok ? "" : "bad"}`} id="agent-trades" data-ok={ag.trades_ok ? 1 : 0}>{ag.trades_ok ? "✓ " : "✗ "}{ag.trades_text}
      {ag.trades_ok ? "" : " — the closest it found in this budget; try another style, a longer period or a bigger budget."}</p> : null}
    {rows.length ? <div className="tw"><table className="t vs-t" id="agent-vs"><thead><tr><th/><th className="num">Template{sl}</th><th className="num">Agent's quant{sl}</th></tr></thead>
      <tbody>{rows.map(([l, x, y, f, dir]) => <tr key={l}><td>{l}</td><td className="num">{f(x)}</td>
        <td className={`num ${!same && dir && x != null && y != null && y !== x ? ((y - x) * dir > 0 ? "up" : "down") : ""}`}>{f(y)}</td></tr>)}</tbody></table></div> : null}
    {!same && S && S.equity && F && F.equity && F.days ? <VsChart days={F.days} now={S.equity} opt={F.equity} mark={rep && rep.split_day} nowName="Template" optName="Agent's quant"/> : null}
    {ag.quant_id && <AgentSlip qid={ag.quant_id} slip0={ag.slippage_pct != null ? ag.slippage_pct : 0}/>}
    <SecondCard s={rep && rep.second}/>
    <AgentSteps ag={ag} table={rows.length > 0}/>
    {ag.quant_id && <div className="row" style={{ marginTop: 8 }}><button type="button" className="primary sm" id="opt-agent-quant" onClick={() => go(`/quants/${ag.quant_id}`)}>Open the quant it made (Q{ag.quant_id}) — its full backtest</button></div>}
  </div>;
}

// ── the Adjustment Research's result (owner 2026-12-15): your quant vs with the adjustment, what the adjustment itself did, each family tried ──
const ADJ_NAME = Object.fromEntries(ADJ_FAMS.map(f => [f[0], f[1]]));
const ADJ_ROWS = [      // (owner 2026-12-15: "how many trades scaled, how many made the profit, how many hit the loss, the max loss — for all 4 types")
  ["Trades it acted on", x => x.trades, "The trades where this adjustment opened a leg or closed one."],
  ["Legs it opened", x => x.legs, null, true], ["… of them in profit / in loss", x => `${x.legs_won} / ${x.legs_lost}`, null, true],
  ["Money made by those legs", x => inr(Math.round(x.legs_money)), null, true, x => x.legs_money],
  ["Biggest loss on one of its legs", x => x.legs_lost ? inr(Math.round(x.legs_max_loss)) : "none lost", null, true, x => x.legs_max_loss],
  ["Biggest profit on one of its legs", x => x.legs_won ? inr(Math.round(x.legs_max_profit)) : "—", null, true, x => x.legs_max_profit],
  ["Average leg win / loss", x => `${x.legs_won ? inr(Math.round(x.legs_avg_win)) : "—"} / ${x.legs_lost ? inr(Math.round(x.legs_avg_loss)) : "—"}`, null, true],
  ["Legs it closed", x => x.closed, null, false],
  ["Those trades in profit / in loss", x => `${x.trades_won} / ${x.trades_lost}`, "How the whole trades ended (every leg added up), on the trades it acted on."],
  ["Biggest loss on those trades", x => x.trades_lost ? inr(Math.round(x.trades_max_loss)) : "none lost", null, null, x => x.trades_max_loss],
  ["Helped / hurt against your quant", x => `${x.helped} / ${x.hurt}`, "Of those trades: how many ended better than in your quant as it is, and how many worse."],
  ["Against your quant on those trades", x => inr(Math.round(x.vs_quant)), null, null, x => x.vs_quant]];

// round 3 (owner 2026-12-15: "the research page exactly like the optimization or the mutation, along with the additional stats of the adjustment
// legs"): the optimizer's own page, plus what the research read in your quant and tried, and what the adjustment legs did
const adjStatSrc = a => [...(a.final && a.final.per_adj ? [["final", "The recommended setting", a.final.per_adj, "Every adjustment of the recommended setting, your own exit included."]] : []),
  ...(a.templates || []).filter(t => t.stats && t.stats.length).map(t => [`${t.fam}:${t.key}`, `${ADJ_NAME[t.fam]}'s best`, t.stats, `${ADJ_NAME[t.fam]}'s best ready-made step: ${t.label}${t.words ? " — " + t.words : ""}${t.beats ? "" : " (not better than now on its own)"}`])];

function AdjSense({ a, slip }) {
  const own = a.sensed || [], T = a.templates || [], cur = a.current;
  return <div className="card c-pad" id="adj-sense">
    <div className="c-h"><h3>Your adjustments, and every way tried</h3>{slip > 0 && <span className="chip">after {slip}% slippage</span>}
      {(a.focus || []).includes("reverse") && a.when && <span className="chip" id="adj-when-chip">{a.when === "after" ? "Reverse trade only after your trade closes — the same money" : "Reverse trade also while your trade is open"}</span>}
      <span className="chip">{(a.used || 0).toLocaleString("en-IN")} settings in all</span>
      <Info label="Your adjustments, and every way tried">First it read your quant's own adjustments: each family you ticked was worked on as it is (its numbers searched), and each
        ready-made adjustment was tried instead of yours — never a second one on top. A family you had none of got the ready-made ones added. Each line below is one way,
        with its best numbers on the days used to choose; ★ = its family's winner. The best of them (or all of them together) is where the next step started.</Info></div>
    {own.length ? <ul className="adj-words" id="adj-sensed">{own.map((u, i) => <li key={i} data-fam={u.fam}><b>{u.name}</b> <span className="chip">{u.fam_name}</span>{" "}
      <span className="muted small">{u.worked ? "worked on" : u.fam === "exit" ? "your exit — left as it is" : "left as it is"}</span>
      <small className="muted" style={{ display: "block" }}>{u.words.join(" · ")}</small></li>)}</ul>
      : <p className="muted small" id="adj-sensed-none">Your quant had no adjustments of its own — the ready-made ones were added.</p>}
    <p className="small" id="adj-start"><b>The next step started from:</b> {a.start}</p>
    {Object.keys(a.skipped || {}).length > 0 && <small className="muted" id="adj-skipped">Not tried: {Object.values(a.skipped).map(x => `${x.name} (${x.why})`).join(" · ")}</small>}
    <div className="opt-tbox"><div className="tw"><table className="t" id="adj-table"><thead><tr><th>Family</th><th>Way</th><th>Numbers tried</th><th className="num">Tested</th><th className="num">Profit (chosen days)</th>
      <th className="num">Max DD</th><th className="num">Unseen profit</th><th>Better than now</th></tr></thead>
      <tbody><tr className="muted"><td>—</td><td>Your quant as it is</td><td/><td className="num">—</td><td className="num">{inr(cur.ranked.profit)}</td><td className="num">{inr(cur.ranked.max_dd)}</td><td className="num">{inr(cur.unseen.profit)}</td><td>—</td></tr>
        {T.map(t => <tr key={t.fam + t.key} data-tpl={t.key} data-own={t.own ? "1" : undefined} title={t.words || t.why || ""}><td>{ADJ_NAME[t.fam]}</td>
          <td>{t.winner ? "★ " : ""}{t.label}{t.words ? <small className="muted" style={{ display: "block" }}>{t.words}{t.beats === false ? " · its best, not better than now" : ""}</small> : null}</td>
          <td className="adj-rng" data-ranges>{(t.ranges || []).map(r => <small key={r.label} style={{ display: "block" }}>{r.label.replace(" …", "")}: {r.lo === r.hi ? r.lo : `${r.lo} – ${r.hi}`} <span className="muted">({r.n})</span></small>)}</td>
          <td className="num">{(t.tested || 0).toLocaleString("en-IN")}</td><td className="num">{t.ranked ? inr(t.ranked.profit) : "—"}</td><td className="num">{t.ranked ? inr(t.ranked.max_dd) : "—"}</td>
          <td className="num">{t.unseen ? inr(t.unseen.profit) : "—"}</td><td>{t.ranked ? (t.beats ? "✓" : "✗") : t.why ? "not tried" : "none found"}</td></tr>)}</tbody></table></div></div>
  </div>;
}

function AdjLegs({ a, slip }) {
  const f = a.final;
  if (!f) return null;
  return <div className="card c-pad" id="adj-legs">
    <div className="c-h"><h3>What the adjustment legs did</h3>{slip > 0 && <span className="chip">after {slip}% slippage</span>}<Info label="What the adjustment legs did">The recommended setting, trade by trade, against your quant as it is (both ordinary
      backtests over the whole period): the money the adjustment legs made on their own, the trades it changed, the losing trades it turned into a profit, and the worst days.</Info></div>
    <div className="tiles adj-tiles" id="adj-tiles">
      <div className="tile" data-k="legs"><span>Made by the adjustment legs</span><b className={f.legs_money >= 0 ? "up" : "down"}>{inr(Math.round(f.legs_money))}</b><small className="muted">{f.legs_opened} legs opened</small></div>
      <div className="tile" data-k="rescued"><span>Rescued trades <Info label="Rescued trades">Trades that lost money in your quant and made money with the adjustment.</Info></span><b>{f.rescued}</b><small className="muted">loss saved {inr(Math.round(f.loss_saved))}</small></div>
      <div className="tile" data-k="hit"><span>Helped / hurt <Info label="Helped / hurt">Of the trades the adjustment changed: how many ended better and how many worse, and what the worse ones cost.</Info></span><b>{f.improved} / {f.worse}</b><small className="muted">{f.hit_rate != null ? `${f.hit_rate}% helped · cost ${inr(Math.round(f.cost))}` : "—"}</small></div>
      <div className="tile" data-k="cvar"><span>Worst days <Info label="Worst days">The average of the worst 5% of days (what a bad day costs, on average): your quant → with the adjustment.</Info></span><b>{inr(Math.round(f.cvar_before))} → {inr(Math.round(f.cvar_after))}</b></div>
    </div>
  </div>;
}

function AdjStats({ src, slip }) {               // what each adjustment did, for the final pick and for each family's best
  const [k, setK] = useState(src[0][0]);
  const cur = src.find(x => x[0] === k) || src[0], st = cur[2].filter(x => x.trades > 0 || x.legs > 0);
  const anyLegs = st.some(x => x.legs > 0), anyClosed = st.some(x => x.closed > 0);
  return <div className="card c-pad" id="adj-stats">
    <div className="c-h"><h3>What each adjustment did</h3>{slip > 0 && <span className="chip">after {slip}% slippage</span>}
      {src.length > 1 && <Seg id="adj-stats-pick" value={cur[0]} onChange={setK} options={src.map(x => [x[0], x[1]])}/>}
      <Info label="What each adjustment did">Every trade worked out as an ordinary backtest over the whole period. "Acted on" = the trades where the adjustment opened or
        closed a leg; its own legs are counted on their own, then the whole trades (every leg added up), and against the same trades in your quant as it is.</Info></div>
    {cur[3] && <small className="muted" data-stats-what>{cur[3]}</small>}
    {st.length ? <div className="opt-tbox"><div className="tw"><table className="t" id="adj-stats-t"><thead><tr><th></th>{st.map(x => <th key={x.name} className="num">{x.name}</th>)}</tr></thead>
      <tbody>{ADJ_ROWS.filter(r => r[3] == null || (r[3] ? anyLegs : anyClosed)).map(([l, fn, tip, , sign]) => <tr key={l}><td>{l}{tip && <> <Info label={l}>{tip}</Info></>}</td>
        {st.map(x => { const v = sign ? sign(x) : 0; const off = (l.includes("leg") && !x.legs) || (l === "Legs it closed" && !x.closed);
          return <td key={x.name} className={`num ${off ? "muted" : v > 0 ? "up" : v < 0 ? "down" : ""}`}>{off ? "—" : fn(x)}</td>; })}</tr>)}</tbody></table></div></div>
      : <p className="muted small">It never acted on a trade.</p>}
  </div>;
}

function AdjAlts({ a, run, slip }) {             // the other good choices (owner 2026-12-15: "a few best others, with the original, Kelly and everything")
  const cur = a.current, alts = a.alternatives || [];
  if (!alts.length) return null;
  const cells = r => <><td className="num">{inr(Math.round(r.profit))}</td><td className="num">{inr(Math.round(r.max_dd))}</td><td className="num">{r.kelly}</td>
    <td className="num">{r.win_pct}%</td><td className="num">{r.trades}</td></>;
  return <div className="card c-pad" id="adj-alts">
    <div className="c-h"><h3>Other good choices</h3>{slip > 0 && <span className="chip">after {slip}% slippage</span>}<span className="chip">{alts.length}</span>
      <Info label="Other good choices">The best settings of every ready-made adjustment tried, ranked together by your goals on the days used to choose. The numbers are the whole
        period; "Unseen" = the days kept aside. ✓ = better than your quant now in every way (more profit, a Kelly as good, no bigger fall, no fade). Run any of them as a new quant.</Info></div>
    <div className="opt-tbox"><div className="tw"><table className="t" id="adj-alts-t"><thead><tr><th>#</th><th>Adjustment</th><th className="num">Profit</th><th className="num">Max drawdown</th>
      <th className="num">Kelly</th><th className="num">Win %</th><th className="num">Trades</th><th className="num">Unseen profit</th><th className="num">Robust</th><th>Better than now</th><th/></tr></thead>
      <tbody><tr className="muted" data-alt="now"><td>—</td><td>Your quant as it is</td>{cells(cur.all)}<td className="num">{inr(Math.round(cur.unseen.profit))}</td><td className="num">—</td><td>—</td><td/></tr>
        {alts.map((x, i) => <tr key={i} data-alt={i} title={x.words}><td>{i + 1}</td><td><b>{x.name}</b> · {x.label}<small className="muted" style={{ display: "block" }}>{x.words}</small></td>
          {cells(x.all)}<td className={`num ${x.unseen.profit >= cur.unseen.profit ? "up" : "down"}`}>{inr(Math.round(x.unseen.profit))}</td>
          <td className="num">{x.robust != null ? Math.round(x.robust) : "—"}</td><td>{x.beats ? <span className="up">✓</span> : <span className="muted">✗{x.fade ? " fading" : ""}</span>}</td>
          <td><button type="button" className="sm" data-alt-run={i} onClick={() => run(x.quant, `${x.name.toLowerCase()} ${i + 1}`)}>Run ↗</button></td></tr>)}</tbody></table></div></div>
  </div>;
}

function AdjMode({ m, cur }) {             // what the Optimization / the Mutation did (owner 2026-12-15: "bring both under the adjustment")
  if (!m) return null;
  const ch = m.changes || [], rm = m.removed || [], ad = m.added || [];
  const none = !rm.length && !ad.length && !ch.length && !m.dropped_indicators;
  return <div className="card c-pad" id="adj-mode" data-mode={m.mode}>
    <div className="c-h"><h3>What the {m.name.toLowerCase()} did</h3>
      {m.tested != null && <span className="chip">{m.tested.toLocaleString("en-IN")} tested</span>}
      {m.picked ? <span className="chip ok" id="adj-mode-picked">✓ Chosen as the final pick</span> : m.why ? null : <span className="chip" id="adj-mode-picked">Not chosen{m.beats === false ? " — not better than now" : " — the ready-made pick stays better"}</span>}
      <Info label={`About the ${m.name.toLowerCase()}`}>{m.mode === "optimize" ? "It started from " + (m.start || "the best adjustment") + ", switched off each adjustment condition in turn and removed those your quant does as well without (never an \"already exited\" check, never an adjustment's last condition; your entry, exit and legs never change), left out the indicators nothing reads any more, then tuned every adjustment number together."
        : "It started from " + (m.start || "the best adjustment") + " and searched, by a genetic search, up to 3 indicator conditions" + " to add to the adjustment that opens a leg, then tuned the numbers."} Every decision is made on the days used to choose; the unseen days are shown as they are.</Info></div>
    {m.why ? <p className="muted small" id="adj-mode-why">Nothing to work on: {m.why}.</p>
      : none ? <p className="muted small" id="adj-mode-none">Nothing changed: no condition could go without a loss, and no number or {m.mode === "mutate" ? "added indicator" : "change"} did better.{m.generations ? ` ${m.tried} mixes tried over ${m.generations} rounds.` : ""}</p>
      : <ul className="adj-words" id="adj-mode-list">
        {rm.map((x, i) => <li key={"r" + i} data-ch="removed"><b className="down">Removed</b> — {x}</li>)}
        {m.dropped_indicators > 0 && <li data-ch="dropped"><b className="muted">Left out</b> — {m.dropped_indicators} indicator{m.dropped_indicators === 1 ? "" : "s"} nothing reads any more</li>}
        {ad.map((x, i) => <li key={"a" + i} data-ch="added"><b className="up">Added</b> — {x}</li>)}
        {ch.map((x, i) => <li key={"c" + i} data-ch="changed"><b>{x.label}</b> — {x.from} → {x.to}</li>)}</ul>}
    {m.ranked && <small className="muted" id="adj-mode-res">On the days used to choose: profit {inr(Math.round(m.ranked.profit))} (your quant {inr(Math.round(cur.ranked.profit))}), max drawdown {inr(Math.round(m.ranked.max_dd))}
      ({inr(Math.round(cur.ranked.max_dd))}) · unseen profit {inr(Math.round(m.unseen.profit))} ({inr(Math.round(cur.unseen.profit))}){m.fade ? " · fading lately" : ""}.</small>}
  </div>;
}

function AdjReport({ rep, run }) {
  const a = rep.adjres, f = a.final, cur = a.current, cv = a.curves;
  const statSrc = [...(f && f.per_adj ? [["final", "The final pick", f.per_adj, "Every adjustment of the final pick, your own ones included."]] : []),
    ...a.templates.filter(t => t.stats && t.stats.length).map(t => [`${t.fam}:${t.key}`, ADJ_NAME[t.fam], t.stats, `${ADJ_NAME[t.fam]}'s best: ${t.label}${t.words ? " — " + t.words : ""}${t.beats ? "" : " (not better than now on its own)"}`])];
  const delta = (x, y, lowGood) => { const d = y - x; return <b className={d === 0 ? "" : (d > 0) !== !!lowGood ? "up" : "down"}>{d > 0 ? "+" : ""}{inr(Math.round(d))}</b>; };
  const rows = [["Profit", "profit"], ["Max drawdown", "max_dd", true], ["Kelly", "kelly"], ["Win %", "win_pct"], ["Trades", "trades"]];
  const held = f && f.unseen.profit >= cur.unseen.profit, ddLess = f && f.dd_removed > 0;
  const pills = f ? [["beats", true, "Better than your quant on the days used to choose"], ["unseen", held, held ? "As good or better on the unseen days" : "Weaker on the unseen days"],
    ["dd", ddLess, ddLess ? "Less drawdown over the whole period" : "A deeper drawdown over the whole period"], ["rescued", f.rescued > 0, `${f.rescued} losing trade${f.rescued === 1 ? "" : "s"} turned into a profit`]] : [];
  const V = !f ? ["bad", "No adjustment beat your quant as it is", "Every family's adjustments were tried; none was better in every way on the days used to choose. Your quant stays as it is — or edit and run again without \"Only better than now\" to see the best ones anyway."]
    : held && ddLess ? ["ok", `${f.name}: better than your quant`, "Better on the days used to choose, and it held up on the unseen days with less drawdown. Run it as a new quant and look through its trades."]
      : ["wait", `${f.name}: better on the chosen days, with warnings`, "It beat your quant on the days used to choose, but not everything held up — read the checks before you trust it."];
  return (<>
    <div className={`card c-pad opt-verdict v-${V[0]}`} id="adj-verdict">
      <div className="opt-v1"><i className="opt-dot"/><b id="opt-verdict">{V[1]}</b>
        <Info label="About the verdict">{V[2]} {a.used.toLocaleString("en-IN")} settings tested over {a.templates.length} ready-made adjustments. Chosen on the first part
          of the period only; the unseen days are shown as they are.</Info>
        <ul className="opt-pills" id="adj-checks">{pills.map(([k, ok, t]) => <li key={k} data-check={k} className={ok ? "ok" : "no"}>{ok ? "✓" : "✗"} {t}</li>)}</ul>
        {f && <button type="button" className="primary sm" id="adj-run" onClick={() => run(f.quant, `with ${f.name.toLowerCase()}`)}>Run as a new quant ↗</button>}</div>
      {Object.keys(a.skipped || {}).length > 0 && <small className="muted" id="adj-skipped">Not tried: {Object.values(a.skipped).map(x => `${x.name} (${x.why})`).join(" · ")}</small>}
    </div>
    <AdjMode m={a.mode_res} cur={cur}/>
    {f && <div className="card c-pad" id="adj-final">
      <div className="c-h"><h3>Your quant vs with the adjustment</h3></div>
      <ul className="adj-words" id="adj-words">{f.words.map((w, i) => <li key={i}><b>{f.labels[i]}</b> — {w}</li>)}</ul>
      <VsChart days={cv.days} now={cv.base.map((v, i) => [i, v])} opt={cv.new.map((v, i) => [i, v])} mark={cv.days[cv.split]} nowName="Your quant" optName="With the adjustment"/>
      <div className="tiles adj-tiles" id="adj-tiles">
        <div className="tile" data-k="profit"><span>Profit added</span>{delta(0, f.profit_added)}</div>
        <div className="tile" data-k="dd"><span>{f.dd_removed < 0 ? "Drawdown added" : "Drawdown removed"}</span><b className={f.dd_removed > 0 ? "up" : f.dd_removed < 0 ? "down" : ""}>{inr(Math.abs(Math.round(f.dd_removed)))}{f.dd_removed_pct != null ? ` · ${Math.abs(f.dd_removed_pct)}%` : ""}</b></div>
        <div className="tile" data-k="rescued"><span>Rescued trades <Info label="Rescued trades">Trades that lost money in your quant and made money with the adjustment.</Info></span><b>{f.rescued}</b></div>
        <div className="tile" data-k="legs"><span>Made by the adjustment legs</span><b className={f.legs_money >= 0 ? "up" : "down"}>{inr(Math.round(f.legs_money))}</b><small className="muted">{f.legs_opened} legs opened</small></div>
        <div className="tile" data-k="hit"><span>Helped / hurt <Info label="Helped / hurt">Of the trades the adjustment changed: how many ended better and how many worse, and what the worse ones cost.</Info></span><b>{f.improved} / {f.worse}</b><small className="muted">{f.hit_rate != null ? `${f.hit_rate}% helped · cost ${inr(Math.round(f.cost))}` : "—"}</small></div>
        <div className="tile" data-k="cvar"><span>Worst days <Info label="Worst days">The average of the worst 5% of days (what a bad day costs, on average).</Info></span><b>{inr(Math.round(f.cvar_before))} → {inr(Math.round(f.cvar_after))}</b></div>
      </div>
      <div className="opt-tbox"><div className="tw"><table className="t" id="adj-side"><thead><tr><th></th><th className="num">Your quant</th><th className="num">With it</th><th className="num">Unseen: yours</th><th className="num">Unseen: with it</th></tr></thead>
        <tbody>{rows.map(([l, k, lo]) => <tr key={k}><td>{l}</td><td className="num">{k === "kelly" || k === "win_pct" || k === "trades" ? cur.all[k] : inr(cur.all[k])}</td>
          <td className="num">{k === "kelly" || k === "win_pct" || k === "trades" ? f.all[k] : inr(f.all[k])}</td>
          <td className="num">{k === "kelly" || k === "win_pct" || k === "trades" ? cur.unseen[k] : inr(cur.unseen[k])}</td>
          <td className={`num ${(f.unseen[k] > cur.unseen[k]) !== !!lo && f.unseen[k] !== cur.unseen[k] && k !== "trades" ? "up" : ""}`}>{k === "kelly" || k === "win_pct" || k === "trades" ? f.unseen[k] : inr(f.unseen[k])}</td></tr>)}</tbody></table></div></div>
    </div>}
    {statSrc.length > 0 && <AdjStats src={statSrc}/>}
    <AdjAlts a={a} run={run}/>
    <div className="card c-pad" id="adj-tried">
      <div className="c-h"><h3>What was tried</h3><Info label="What was tried">Each ready-made adjustment with its best numbers (by your goals, on the days used to choose). ★ = its family's
        winner; the final pick is the best of the winners and of the winners all together.</Info></div>
      <div className="opt-tbox"><div className="tw"><table className="t" id="adj-table"><thead><tr><th>Family</th><th>Adjustment</th><th>Numbers tried</th><th className="num">Tested</th><th className="num">Profit (chosen days)</th>
        <th className="num">Max DD</th><th className="num">Unseen profit</th><th>Better than now</th></tr></thead>
        <tbody><tr className="muted"><td>—</td><td>Your quant as it is</td><td/><td className="num">—</td><td className="num">{inr(cur.ranked.profit)}</td><td className="num">{inr(cur.ranked.max_dd)}</td><td className="num">{inr(cur.unseen.profit)}</td><td>—</td></tr>
          {a.templates.map(t => <tr key={t.fam + t.key} data-tpl={t.key} title={t.words || t.why || ""}><td>{ADJ_NAME[t.fam]}</td><td>{t.winner ? "★ " : ""}{t.label}{t.words ? <small className="muted" style={{ display: "block" }}>{t.words}{t.beats === false ? " · its best, not better than now" : ""}</small> : null}</td>
            <td className="adj-rng" data-ranges>{(t.ranges || []).map(r => <small key={r.label} style={{ display: "block" }}>{r.label}: {r.lo === r.hi ? r.lo : `${r.lo} – ${r.hi}`} <span className="muted">({r.n})</span></small>)}</td>
            <td className="num">{(t.tested || 0).toLocaleString("en-IN")}</td><td className="num">{t.ranked ? inr(t.ranked.profit) : "—"}</td><td className="num">{t.ranked ? inr(t.ranked.max_dd) : "—"}</td>
            <td className="num">{t.unseen ? inr(t.unseen.profit) : "—"}</td><td>{t.ranked ? (t.beats ? "✓" : "✗") : t.why ? "not tried" : "none found"}</td></tr>)}</tbody></table></div></div>
    </div>
  </>);
}

function FinderReport({ rep, st0, st, knobs, okTop, runAs, busy, err, own, judged }) {
  const sm = rep.summary, c = rep.corr || {}, cf = rep.corrfind, te = rep.top_equity, T = st0.target;
  const corrT = c.target != null ? c.target : (st0.corr || {}).target;
  const cmap = new Map((rep.top_lines || []).filter(x => x.corr != null).map(x => [keyOf(x.combo), x.corr]));
  const pick = sm.robust || sm.best, pickK = pick ? keyOf(pick.combo) : null;
  const [selK, setSel] = useState(null), [better, setBetter] = useState(false);
  const sel = selK || pickK;
  const s = okTop.find(r => keyOf(r.combo) === sel) || okTop[0];
  const names = (c.names && c.names.length ? c.names : (st0.corr || {}).names) || ["your quant"];
  const who = names.length > 1 ? `your ${names.length} quants` : names[0];
  if (!s) return <div className="card c-pad"><div className="err-box">No quant moving on its own with enough trades was found — Edit and run again with a bigger budget or a higher correlation target.</div></div>;
  const isPick = keyOf(s.combo) === pickK, rank = okTop.indexOf(s), name = isPick ? "★ The pick" : `#${rank + 1}`;
  const curve = (te && te.curves.find(x => keyOf(x.combo) === keyOf(s.combo))) || (rep.top_lines || []).find(x => keyOf(x.combo) === keyOf(s.combo));
  const g = curve ? togetherOf(rep.corr_refs, curve.curve) : null;
  const cr = cmap.get(keyOf(s.combo)), ok = cr != null && cr <= corrT + 1e-9;
  const days = te ? te.days : null;
  const showSel = k => { setSel(k); const el = document.getElementById("opt-compare"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); };
  const c2 = v => v == null ? "—" : (+v).toFixed(Math.abs(v - corrT) < 0.01 ? 3 : 2);   // (3 decimals near the target: 0.204 is above 0.2)
  const start = cf && cf.start_corr != null ? cf.start_corr : c.base;
  return (<>
    <div className={`card c-pad opt-verdict v-${ok ? "ok" : "wait"}`} id="opt-best">
      <div className="opt-v1"><i className="opt-dot"/><b id="opt-verdict">{ok ? `Found a quant whose days do not follow ${who}` : `The closest it found — correlation above your target of ${c2(corrT)}`}</b>
        <Info label="About the finder">It searched for a good, steady quant of {st0.base.index} with the same legs (the same type, strike and expiry) whose daily profit and loss
          does not move with {who}. Correlation is measured on the ranked days; 0 = no link, 1 = the same days. Lower correlation means the two rarely lose on the same day, so together they fall less.
          {" "}{(sm.tested_all || sm.tested).toLocaleString("en-IN")} quants tested.</Info>
        <span className={`chip ${ok ? "ok" : "bad"}`} id="opt-corr-diff">Correlation {start != null && start >= 0.999 ? "1.00 (your quant with itself)" : c2(start)} → <b>{c2(cr)}</b></span>
        <button type="button" className="primary sm" id="opt-run-best" disabled={busy || !pick} onClick={() => runAs(pick.combo)}>Run the pick ↗</button></div>
      {err && <div className="err-box" role="alert">{err}</div>}
      {Math.abs(own - judged) > 1e-9 && <p className="muted small" id="opt-slip-note">Every number here is after {slipTxt(judged)}; your quant's own page shows {slipTxt(own)}.</p>}
    </div>

    {cf && <div className="card c-pad" id="opt-stages">
      <div className="c-h"><h3>How it got there</h3><span className="chip">{cf.stages.filter(x => x.kept).length} of {cf.stages.length} steps kept{cf.extra ? ` · ${Math.round(100 * cf.extra / cf.budget)}% over the budget to finish` : ""}</span>
        <Info label="How the finder walks">Step by step, like headlights: each step is a whole search that starts from the step before. After each step it reads the result —
          still moving with your quant → the genetic mutation again; weak on the unseen days or fading lately → the genetic optimization removes the fade; far more trades
          or a lower Kelly than your quant → the genetic optimization cuts the trades or raises the Kelly; nothing wrong → it makes it better in every way. A step is kept
          only when it really fixed that and gave nothing else away.</Info></div>
      <ol className="cf-steps">{cf.stages.map(x => <li key={x.step} data-step={x.step} className={x.kept ? "ok" : "no"}>
        <b>{x.what}</b><span className="muted small"> · {x.why}</span>
        <span className={`chip ${x.kept ? "ok" : ""}`}>{x.text}</span>
        {x.profit != null && <span className="muted small cf-n">{inr(Math.round(x.profit))} · Kelly {x.kelly} · {x.trades} trades{x.corr != null ? ` · correlation ${c2(x.corr)}` : ""}</span>}</li>)}</ol>
    </div>}

    <div className="card c-pad" id="opt-compare">
      <div className="c-h"><h3>{who === "your quant" ? "Your quant" : who} vs {name}</h3>
        <Info label="About this comparison">The grey dashed line is {who} as {names.length > 1 ? "they are" : "it is"}; the coloured line is the selected setting; both over the same days.
          Click a row of the ranking to see it here.</Info>
        <button type="button" className="primary sm" id="opt-sel-run" disabled={busy} onClick={() => runAs(s.combo)}>Run {name} as a new quant ↗</button></div>
      <div className="row opt-sel-h" id="opt-sel"><b>{name}</b><span className="muted small">{settingsText(knobs, s.combo)}</span></div>
      <div className="tiles" id="opt-corr-tiles">
        <div className="tile" id="opt-corr-val"><span>Correlation with {who}</span><b><em className={ok ? "up" : "down"}>{c2(cr)}</em></b>
          <small className="muted">target {c2(corrT)} or less{isPick && c.whole != null ? ` · whole period ${c2(c.whole)}` : ""}</small></div>
        {g && <><div className="tile" id="opt-tog-profit"><span>Profit together</span><b>{inr(Math.round(g.together.profit))}</b>
          <small className="muted">{who === "your quant" ? "yours" : "theirs"} {inr(Math.round(g.refs.profit))} + this {inr(Math.round(g.pick.profit))}</small></div>
          <div className="tile" id="opt-tog-dd"><span>Worst fall together</span><b className="down">{inr(Math.round(g.together.dd))}</b>
            <small className="muted">{who === "your quant" ? "yours" : "theirs"} alone {inr(Math.round(g.refs.dd))} · this alone {inr(Math.round(g.pick.dd))}</small></div></>}
        {isPick && c.per && c.per.length > 1 && <div className="tile" id="opt-corr-per"><span>Each quant</span>
          <small>{c.per.map(p => <span key={p.name} style={{ display: "block" }}>{p.name}: <b>{c2(p.ranked)}</b></span>)}</small></div>}
      </div>
      {g && days ? <VsChart days={days} now={rep.corr_refs.map((v, i) => [i, v])} opt={g.row.map((v, i) => [i, v])} mark={rep.split_day} nowName="Yours" optName="This one"/>
        : <p className="muted small">This setting's line was not kept — Run it as a new quant to see it.</p>}
      {g && days && <><h4 className="sub-h">Together <span className="muted small">(both added up, day by day)</span></h4>
        <VsChart days={days} now={rep.corr_refs.map((v, i) => [i, v])} opt={g.tog.map((v, i) => [i, v])} mark={rep.split_day} nowName="Yours" optName="Together"/></>}
    </div>

    <div className="card c-pad" id="opt-top">
      <div className="c-h"><h3>Ranking</h3><span className="chip">{sm.valid.toLocaleString("en-IN")} with enough trades</span>
        {okTop[0] && okTop[0].recent && <Seg id="opt-better-f" value={better ? "b" : "a"} onChange={v => setBetter(v === "b")} options={[["a", "All"], ["b", "Better than the step before"]]}/>}
        <Info label="About the ranking">Ranked by {T === "score" ? "your goals" : TNAME[T]} on the first part of the period. Sort by Correlation (or Corr. rank) for the least
          correlated ones. Click a row to compare it with {who} above.</Info></div>
      <Ranking rows={better ? okTop.filter(r => r.beats) : okTop} knobs={knobs} T={T} sel={keyOf(s.combo)} onSel={showSel} onRun={runAs} busy={busy} te={te} tl={rep.top_lines} mark={rep.split_day} corrT={corrT}/>
    </div>
  </>);
}

function Report(props) {                                         // a Premium Finder run has its own page (premfind.jsx)
  return props.job.result && props.job.result.premfind ? <PremReport {...props}/> : <ReportMain {...props}/>;
}
// ── the lists above the ranking (owner 2026-12-27: "only 100 is visible … bring 1000 in the output page with the different categories, requested is the default …
// one better tab called unseen based output"): engine/views.py keeps up to 1,000 settings a list; a list is read when its tab is opened
const VIEWS = { req: ["Requested", () => "Everything you asked for, in the order you asked for it."],
  unseen: ["Best on unseen days", p => `The strongest on the last ${p}% of the period: a high Kelly and profit there, with a small fall.`],
  steady: ["No recent fade", p => `Still earning at least 80% of their earlier pace on the last ${p}% of the period, the most profit first.`],
  profit: ["More profit", () => "The most profit over the whole period."],
  kelly: ["Higher Kelly", () => "The highest Kelly, among settings that keep at least half of your quant's profit."],
  drawdown: ["Less drawdown", () => "The smallest worst fall, among settings that keep at least half of your quant's profit."] };
const nufOf = rep => !!(rep.summary && rep.summary.no_unseen_fade);
function RankTabs({ list, view, set, out }) {
  const v = list.find(x => x.k === view);
  return <div className="rk-tabs"><div className="rk-row" id="opt-views" role="tablist" aria-label="Lists of settings">{list.map(x => <button key={x.k} type="button" role="tab" aria-selected={view === x.k} data-view={x.k}
      className={`fchip${view === x.k ? " on" : ""}`} onClick={() => set(x.k)}>{VIEWS[x.k][0]} <b>{x.n.toLocaleString("en-IN")}</b></button>)}</div>
    {v && <p className="muted small" id="opt-view-say">{VIEWS[view][1](out)}{v.total > v.n ? ` The first ${v.n.toLocaleString("en-IN")} of ${v.total.toLocaleString("en-IN")}.` : ""}
      {view !== "req" && " They do not have to meet everything you asked for, so read the tags and the numbers before you run one."}</p>}</div>;
}

function ReportMain({ job, q }) {
  const rep = job.result, st0 = job.strategy, au = rep.auto, T = st0.target, sm = rep.summary;
  // the smart optimizer: the final ranking's numbers and the quant they apply to (conditions removed / added); the "now" of each is the
  // quant's own value (orig)
  const st = au ? { ...st0, base: au.base, knobs: au.knobs } : st0, knobs = st.knobs;
  const okTop = rep.top.filter(r => r.ok);
  const [busy, setBusy] = useState(false), [err, setErr] = useState(""), [selK, setSel] = useState(null);
  // the ranking shows only the settings better than your quant now when there are any (owner 2026-11-27: "should be the default selection")
  const [better, setBetter] = useState(() => !!rep.corrfind || okTop.some(isBetter));
  // which slippage the comparison shows · a new quant gets the slippage of the quant it came from (2026-12-26: at the search's 1 % its page showed another
  // profit than the old quant's page for the same trades)
  const vw = (rep.views || []).filter(v => v.n && VIEWS[v.k]), nuf = nufOf(rep), outPct = Math.round(100 * rep.out_days / Math.max(1, rep.in_days + rep.out_days)) || job.strategy.oos_pct;
  const [view, setView] = useState(vw.length && !okTop.length ? vw[0].k : "req"), [pool, setPool] = useState({}), [vErr, setVErr] = useState(""), [allV, setAllV] = useState("a");
  const needs = k => vw.some(v => v.k === k && (k !== "req" || v.n > okTop.length)) && !pool[k];
  const loadView = k => { setVErr(""); if (needs(k)) api(`/api/opt/${job.id}/rows?view=${k}`).then(x => setPool(p => ({ ...p, [k]: x }))).catch(e => setVErr(e.message)); };
  useEffect(() => { loadView(view); }, [view, job.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const listOf = useMemo(() => { const top = new Set(okTop.map(r => keyOf(r.combo))), o = { req: [...okTop, ...((pool.req && pool.req.rows) || []).filter(r => !top.has(keyOf(r.combo)))] };
    Object.keys(pool).forEach(k => { if (k !== "req") o[k] = pool[k].rows; }); Object.keys(o).forEach(k => { o[k] = o[k].map((r, i) => ({ ...r, rk: i + 1 })); }); return o; }, [pool, rep]);   // eslint-disable-line react-hooks/exhaustive-deps
  const found = k => { for (const v of [view, ...Object.keys(listOf)]) { const r = (listOf[v] || []).find(x => keyOf(x.combo) === k); if (r) return { r, v }; } return null; };
  const corrOf = r => r.corr != null ? r.corr : (((rep.top_lines || []).find(x => keyOf(x.combo) === keyOf(r.combo)) || {}).corr);
  const [fSel, setFSel] = useState(0);
  const [slipAt, setSlipAt] = useState("own"), own = slipOf(q.strategy), judged = slipOf(st0.base);
  const atOwn = x => ({ ...x, options: { ...(x.options || {}), slippage_pct: own } });
  const runQuant = async (strat, tag = "simpler") => {        // a whole quant (a simpler one, or one the genetic mutation found) as a new quant, in a new tab
    const w = window.open("", "_blank");
    try {
      const r = await api("/api/quants", { method: "POST", json: { name: `${q.name} · ${tag}`.slice(0, 80), folder_id: q.folder_id, strategy: atOwn(strat), run: true, fit_dates: true } });
      if (w) w.location.href = `/quants/${r.id}`; else go(`/quants/${r.id}`);
    } catch (e) { if (w) w.close(); setErr(e.message); }
  };
  const runAs = async combo => {            // a winner becomes a new quant, opened in a new tab so this page stays (owner 2026-11-24)
    setBusy(true); setErr("");
    const w = window.open("", "_blank");
    try {
      const r = await api("/api/quants", { method: "POST", json: { name: `${q.name} · ${settingsText(knobs, combo)}`.slice(0, 80), folder_id: q.folder_id, strategy: atOwn(applyKnobs(st.base, knobs, combo)), run: true, fit_dates: true } });
      if (w) w.location.href = `/quants/${r.id}`; else go(`/quants/${r.id}`);
    } catch (e) { if (w) w.close(); setErr(e.message); } finally { setBusy(false); }
  };
  if (rep.agent) return <AgentReport ag={rep.agent} rep={rep}/>;   // (the agent's own page: no "your quant now", no step internals)
  if (rep.adjres && !rep.adjres.sensed) return <AdjReport rep={rep} run={runQuant}/>;     // (an Adjustment Research before 15 Dec round 3: its own page)
  const ar = rep.adjres, arSrc = ar ? adjStatSrc(ar) : [];
  const fin = !!(rep.corrfind && rep.corrfind.v === 2 && rep.corr), finT = fin ? rep.corrfind.target : null;
  if (rep.corr_refs && st0.corr && !fin) return <FinderReport rep={rep} st0={st0} st={st} knobs={knobs} okTop={okTop} runAs={runAs} busy={busy} err={err} own={own} judged={judged}/>;
  const b = sm.robust || okTop[0], best = sm.best;
  const cn = connected(rep), near = cn && sm.closest, nearOk = near && near.fade && condRows(rep, near).every(r => r.ranked);   // (all it was asked for, but fading)
  const rankCard = (rowsOf, more) => { const raw = listOf[view], unt = view === "unseen", bt = view === "req" ? better : allV === "b", setBt = v => view === "req" ? setBetter(v === "b") : setAllV(v);
    const { rows: rows0, at, seg, days, tl, te: te_ } = rowsOf(raw || []), low = r => { const x = corrOf(r); return x != null && x <= finT + 0.02; }, rows = fin && bt && rows0.some(low) ? rows0.filter(low) : rows0, wait = !raw || (view === "req" && needs("req") && !vErr);
    return <div className="card c-pad" id="opt-top">
      <div className="c-h"><h3>{fin ? "Every setting of the last search" : "Ranking"}</h3>{seg || (at && <span className="chip" id="opt-rank-at">{at}</span>)}<span className="chip" id="opt-counts">{fin ? `${Math.max(sm.valid, ...vw.map(v => v.total)).toLocaleString("en-IN")} settings` : `${sm.tested.toLocaleString("en-IN")} tested · ${sm.valid.toLocaleString("en-IN")} ${sm.only_better ? "passed everything you asked" : "with enough trades"}`}{!fin && sm.better != null && !(sm.only_better && sm.better === sm.valid) ? ` · ${sm.better.toLocaleString("en-IN")} better than now${nuf ? "" : " on the days used to choose"}${more || ""}` : ""}</span>
        {(fin ? rows0.some(low) && !rows0.every(low) : rows[0] && rows[0].recent) && <Seg id="opt-better-f" value={bt ? "b" : "a"} onChange={setBt} options={[["b", fin ? "Under your target" : "Better than now"], ["a", "All"]]}/>}
        <Info label="About the ranking">{view === "req" ? <>Ranked by {T === "score" ? "your goals (and a quarter for a steady day-to-day edge)" : TNAME[T]} {nuf ? "over the whole period, the last part included (you asked for no fade there)." : `on the first part of the period only. "Unseen" is the same setting on the last part, never used to
          rank.`} ✓ = it also made money there with at least half its first-part Sharpe ratio.</> : <>{VIEWS[view][1](outPct)} Taken from every setting with enough trades; settings with the same result are shown once.</>} Click a row to compare it with your quant above.{seg ? ` The order is always the one judged ${jt || "by the search"}; the switch changes the numbers and the tags you see.` : ""}</Info></div>
      {vw.length > 0 && <RankTabs list={vw} view={view} set={setView} out={outPct}/>}
      {unt && !nuf && <p className="note" id="opt-unseen-note">Picking from this list uses the unseen days to choose, so they are no longer a clean test for that setting. Paper-trade it before you use real money.</p>}
      {vErr && <div className="err-box" role="alert">{vErr} <button type="button" className="ghost sm" onClick={() => loadView(view)}>Try again</button></div>}
      {wait && !vErr && <p className="muted small" id="opt-view-wait">Loading the list…</p>}
      {bt && !fin && rows.length > 0 && !rows.some(isBetter) && <p className="muted small">None of these settings is better than your quant now {connected(rep) ? "on everything you asked" : "in every way"} over the whole period. Choose All to see them.</p>}
      {rows.length > 0 && <Ranking key={view} rows={rows} only={bt && !fin} corrT={fin ? finT : undefined} knobs={knobs} T={T} sel={selK || (b && keyOf(b.combo))} onSel={showSel} onRun={runAs} busy={busy} te={te_ || (days ? { days, curves: [] } : null)} tl={tl} mark={rep.split_day} jt={seg && slipAt === "own" ? jt : ""} un={unt} nuf={nuf}/>}
    </div>; };
  const jt = judged > 0 ? `after ${judged}% slippage` : "", showSel = k => { setSel(k); const el = document.getElementById("opt-compare"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); };
  if (fin) { const some = own !== judged && (listOf[view] || []).some(r => r.own), on = some && slipAt === "own", hit = selK ? found(selK) : null, m = r => on && r.own ? { ...r, ...r.own } : r;
    const line = hit && ((rep.top_lines || []).find(x => keyOf(x.combo) === selK) || {}).curve;
    return <FinderV2 rep={rep} names={(rep.corr.names && rep.corr.names.length ? rep.corr.names : (st0.corr || {}).names) || ["your quant"]} own={own} judged={judged} runQuant={runQuant} slipAt={slipAt} setSlipAt={setSlipAt} busy={busy} err={err} days={rep.top_equity.days}
      sel={fSel} setSel={i => { setFSel(i); setSel(null); }} row={hit ? { r: { ...m(hit.r), corr: corrOf(hit.r) }, line, name: `${hit.v === "req" ? "" : `${VIEWS[hit.v][0]} `}#${hit.r.rk}`, text: settingsText(knobs, hit.r.combo), run: () => runAs(hit.r.combo) } : null}
      rankCard={rankCard(raw => ({ rows: on ? raw.filter(r => r.own).map(r => ({ ...m(r), is: { ...r.own.is, [T]: r.is[T] } })) : raw, at: jt, tl: on ? [] : rep.top_lines, te: rep.top_equity, days: pool[view] && pool[view].days,
        seg: some ? <SlipSeg id="opt-slip-rank" own={own} judged={judged} at={slipAt} set={setSlipAt}/> : null }))}/>; }
  if (!best || !b) return <>{near && <CondCard rep={rep} s={near} name="Closest one" id="opt-closest" title={nearOk ? "Better on what you asked, but fading" : "Nothing passed everything you asked"} chip={judged > 0 ? <span className="chip">after {judged}% slippage</span> : null}>
      <p className="note">{nearOk ? `Settings like this one were better on everything you asked, but ${nuf ? `on the last ${outPct}% of the period they earned under 80% of their earlier pace` : "their latest trades earned under half their earlier pace"}, so none was accepted and your quant stays the best. This is the one that came closest.`
        : `No setting was better on your aim and on every condition together, so your quant stays the best. This is the one that came closest${near.fade ? "; its latest trades are also fading" : ""}.`} You can run it to look at its trades, or run the
        search again with one condition less or a bigger budget.</p>
      {err && <div className="err-box" role="alert">{err}</div>}
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}><button type="button" className="primary sm" id="opt-run-closest" disabled={busy} onClick={() => runAs(near.combo)}>Run the closest one ↗</button>
        <button type="button" className="ghost sm" id="opt-closest-edit" onClick={() => go(`/quants/${q.id}/optimise?from=${job.id}`)}>Change the conditions</button></div>
      <Changes knobs={knobs} base={st.base} combo={near.combo} id="opt-closest-changes" extra={au ? smartRows(au) : null}/></CondCard>}{rep.steps && <StepsCard x={rep.steps} slip={judged}/>}{rep.corr && <CorrCard c={rep.corr}/>}<SecondCard s={rep.second}/>{rep.genmut && <GenMutCard g={{ ...rep.genmut, ar: !!ar, corr_t: rep.corr && rep.corr.target, focus: au && au.focus, must: au && au.must }} run={runQuant}/>}{au && <SmartSteps au={au} orig={st0.base} runSimple={runQuant} gm={!!rep.genmut && !ar} ar={!!ar}/>}{ar && <AdjSense a={ar}/>}{ar && arSrc.length > 0 && <AdjStats src={arSrc}/>}{!near && <div className="card c-pad"><div className="err-box">{ar && !au ? "This quant has no adjustment number to search (no adjustment of the families chosen, and no ready-made one fitted). Tick other families, or check the quant's legs." : !sm.only_better && sm.no_fade ? "Every setting with enough trades has faded lately (its recent trades earned under half its earlier pace). Edit and run again without \"Still strong lately\" to see them anyway."
    : sm.only_better && nuf ? `No setting was better on everything you asked and also kept its pace on the last ${outPct}% of the period, so your quant stays the best of what was tried. Edit and run again with fewer conditions, a bigger budget, or without “Remove the unseen fade”.`
    : sm.only_better && sm.focus ? "No setting was better on your aim and on every condition you ticked, with no recent fade, so your quant stays the best of what was tried. Edit and run again with fewer conditions or a bigger budget."
    : sm.only_better ? "No setting beat your quant as it is now in every way (more profit, a Kelly as good, a drawdown as small, no recent fade) — your quant is already the best of what was tried. Edit and run again without \"Only better than now\" to see the best ones anyway."
    : `No setting had at least ${st.min_trades} trades in the first part of the period — lower "Fewest trades to count", or widen the dates.`}</div></div>}
    {vw.length > 0 && rankCard(raw => { const some = own !== judged && raw.some(r => r.own), on = some && slipAt === "own";      // (the same switch as with a winner)
      return { rows: on ? raw.filter(r => r.own).map(r => ({ ...r, ...r.own, is: { ...r.own.is, [T]: r.is[T] } })) : raw, at: jt, days: pool[view] && pool[view].days,
        seg: some ? <SlipSeg id="opt-slip-rank" own={own} judged={judged} at={slipAt} set={setSlipAt}/> : null }; })}</>;
  const w = rep.walk, te = rep.top_equity, cur = rep.current;
  const recK = keyOf(b.combo), sel = selK || recK;
  const hit = selK ? found(sel) : null, s = okTop.find(r => keyOf(r.combo) === sel) || (keyOf(b.combo) === sel ? b : null) || (hit && hit.r) || b;
  // the page at the quant page's own slippage (owner 2026-12-26: "the bottom table is not yet resolved … check the complete output page"): every block follows
  // one switch. A result that has not every row there (time ran out) keeps its ranking as judged
  const pl = cur && rep.plain && rep.plain.current ? rep.plain : null, pmap = new Map((pl ? pl.rows : []).map(r => [keyOf(r.combo), r])), ownOn = !!pl && slipAt === "own";
  const ownRow = r => pmap.get(keyOf(r.combo)) || r.own || null, mergeOwn = r => { const p = ownRow(r); return p ? { ...r, ...p, is: { ...p.is, [T]: r.is[T] } } : r; };
  const fullOwn = !!pl && okTop.every(r => pmap.has(keyOf(r.combo))), rankOwn = ownOn && fullOwn, plOn = ownOn ? pl : null;
  const rank = okTop.indexOf(s), isRec = keyOf(s.combo) === recK && !!sm.robust;
  const name = isRec ? "★ Recommended" : rank >= 0 ? `#${rank + 1}` : hit ? (hit.v === "req" ? `#${hit.r.rk}` : `${VIEWS[hit.v][0]} #${hit.r.rk}`) : "This setting";
  const curve = te && (te.curves.find(c => keyOf(c.combo) === keyOf(s.combo)) || (rep.top_lines || []).find(c => keyOf(c.combo) === keyOf(s.combo)) || (s.curve ? s : null));
  // the comparison at the quant page's own slippage (pl), or as the search judged it
  const pr = pl && ownRow(s), asOwn = !!pr && ownOn;
  const vRep = asOwn ? { ...rep, current: pl.current, cur_equity: pl.cur_equity, ...(pl.mc ? { mc: pl.mc, mc_now: pl.mc_now } : {}) } : rep, vS = asOwn ? mergeOwn(s) : s, vCurve = asOwn && pr.curve ? pr : curve;
  const mcOwn = ownOn && !!pl.mc, mc = mcOwn ? pl.mc : rep.mc, mcNow = mcOwn ? pl.mc_now : rep.mc_now, adjSlip = Math.abs(own - judged) > 1e-9 ? judged : 0;
  const atChip = own_ => (judged > 0 || own_) && <span className="chip">{own_ ? slipTxt(own) : jt}</span>;
  const picks = te ? te.curves.map(c => ({ k: keyOf(c.combo), l: sm.robust && keyOf(c.combo) === recK ? "★ Recommended" : `#${okTop.findIndex(r => keyOf(r.combo) === keyOf(c.combo)) + 1}` }))
    .sort((x, y) => (y.l[0] === "★") - (x.l[0] === "★")) : [];
  const list = checklist(rep, b), fails = list.filter(x => !x[1]).length;
  // the two choosers together: judged on what was asked, over the whole period too (a setting better only on the days used to choose is not called better)
  const key = (cn ? isBetter(b) : !cur || b.all.profit > cur.all.profit) && b.holds && !b.fade;
  const lost = cn ? condRows(rep, b).filter(r => !r.whole).map(r => ["kelly", "sharpe"].includes(r.g) ? GLABEL[r.g] : GLABEL[r.g].toLowerCase()) : [];
  const alt = !key && cn ? okTop.find(r => isBetter(r) && r.holds && !r.fade) : null, altN = alt ? okTop.indexOf(alt) + 1 : 0;
  const V = cn ? (key && fails <= 1 ? ["ok", "Better than your quant now on everything you asked", "It is better on your aim and on every condition, over the whole period and on the days used to choose. Run it as a new quant, look through its trades, and start it small."]
    : key ? ["wait", "Better on everything you asked, with warnings", `${fails} of the ${list.length} checks below are not met. Read them before you trust it.`]
      : ["bad", lost.length ? `Keep your quant for now: over the whole period it did not hold on ${andList(lost)}` : "Keep your quant for now: it did not hold up on the days it never saw", "It was better on the days used to choose, but that did not carry over to the whole period. So it is not called better."])
    : key && fails <= 1 ? ["ok", "The optimized setting looks better than your quant now", "It passes the checks below. Run it as a new quant, look through its trades, and start it small."]
    : key ? ["wait", "Better on profit, with warnings: try it carefully", `${fails} of the ${list.length} checks below are not met. Read them before you trust it.`]
      : ["bad", "Keep your quant as it is for now", "The optimized setting is not clearly better: it does not earn more, did not hold up on the days it never saw, or is fading lately."];
  const pbo = rep.robustness && rep.robustness.pbo;
  return (<>
    <div className={`card c-pad opt-verdict v-${V[0]}`} id="opt-best">
      <div className="opt-v1"><i className="opt-dot"/><b id="opt-verdict">{V[1]}</b>
        <Info label="About the verdict">{V[2]} {sm.robust ? "The recommended setting is the most robust one among the top quarter by your goals, not simply the top score (that is often a lucky spike)." : ""}
          {sm.robust && !sm.robust.same_as_best ? ` The highest first-part score was ${settingsText(knobs, best.combo)}: it ranks #1 but is less robust.` : ""}
          {" "}{sm.tested.toLocaleString("en-IN")} settings tested, {sm.valid.toLocaleString("en-IN")} {sm.only_better ? "passed everything you asked" : "with enough trades"}{sm.better != null ? `, ${sm.better.toLocaleString("en-IN")} better than your quant now in every way` : ""}.
          {sm.stopped === "time" ? " The optimization reached its time limit: these are the settings it tested." : ""}{rep.late ? ` Traded from ${fmtDay(rep.days[0])}: the longest setting needed that much history first.` : ""}</Info>
        <ul className="opt-pills" id="opt-checks">{list.map(([k, ok, t, short]) => <li key={k} data-check={k} className={ok ? "ok" : "no"} title={t}>{ok ? "✓" : "✗"} {short}</li>)}</ul>
        {judged > 0 && <span className="chip" id="opt-judged">Judged after {judged}% slippage</span>}
        <button type="button" className="primary sm" id="opt-run-best" disabled={busy} onClick={() => runAs(b.combo)}>Run {sm.robust ? "the recommended" : "the best"} ↗</button></div>
      {err && <div className="err-box" role="alert">{err}</div>}
      {nuf && <p className="note" id="opt-nuf-say" style={{ marginBottom: 0 }}>You asked to remove the fade on the last {outPct}% of the period, so those days were used to choose as well. They are no longer a clean test: paper-trade the new quant before you use real money.</p>}
      {alt && <div className="note row" id="opt-alt" style={{ gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 0 }}><span>#{altN} in the ranking is better on everything you asked over the whole period too: {money(alt.all.profit)} profit, worst fall {money(alt.all.max_dd)}, Kelly {alt.all.kelly}, {alt.all.trades} trades.</span>
        <button type="button" className="sm" id="opt-alt-see" onClick={() => showSel(keyOf(alt.combo))}>See #{altN}</button></div>}
    </div>
    {cn && <CondCard rep={vRep} s={vS} name={name} chip={atChip(asOwn)}/>}

    {rep.steps && <StepsCard x={rep.steps} added={au && au.new} slip={judged} own={own} pl={plOn}/>}
    {rep.corr && <CorrCard c={rep.corr}/>}<SecondCard s={rep.second}/>{rep.genmut && <GenMutCard g={{ ...rep.genmut, ar: !!ar, corr_t: rep.corr && rep.corr.target, focus: au && au.focus, must: au && au.must }} run={runQuant} slip={judged} own={own} pl={plOn}/>}
    {au && !rep.agent && <SmartSteps au={au} orig={st0.base} runSimple={runQuant} gm={!!rep.genmut && !ar} ar={!!ar} slip={judged}/>}
    {ar && <AdjSense a={ar} slip={adjSlip}/>}
    <div className="card c-pad" id="opt-compare">
      <div className="c-h"><h3 id="opt-compare-h">Old quant vs researched</h3>
        <Info label="About this comparison">Your quant exactly as it is, and one optimized setting, both over the same days. "Unseen days" = the last {100 - Math.round(100 * rep.in_days / (rep.in_days + rep.out_days))}% of the
          period, {nuf ? "used here to refuse settings that fade" : "never used to choose the setting"}. Pick another setting with the buttons, or click a row of the ranking.</Info>
        <button type="button" className="primary sm" id="opt-sel-run" disabled={busy} onClick={() => runAs(s.combo)}>Run {name} as a new quant ↗</button></div>
      {picks.length > 1 && <div className="row sw-ranks" id="opt-picks">{picks.map(p => <button key={p.k} type="button" className={`fchip ${p.k === keyOf(s.combo) ? "on" : ""}`} data-pick={p.l}
        onClick={() => setSel(p.k)}>{p.l}</button>)}</div>}
      <div className="row opt-sel-h" id="opt-sel"><b>{name}</b><span className="muted small">{settingsText(knobs, s.combo)}</span>
        <span className={`chip ${s.holds ? "ok" : "bad"}`}>{s.holds ? "✓ holds up on unseen days" : "✗ did not hold up on unseen days"}</span>
        {s.recent && <span className={`chip ${isBetter(s) ? "ok" : "bad"}`} id="opt-sel-beats">{isBetter(s) ? (cn ? "✓ better on all you asked" : "✓ better than now in every way") : s.beats ? "✗ better on the first part only, not over the whole period" : cn ? "✗ not better on all you asked" : "✗ not better than now in every way"}{judged > 0 ? ` after ${judged}% slippage` : ""}</span>}
        {s.fade && <span className="chip bad">Recent fade</span>}</div>
      {cur && <SlipSwitch judged={judged} own={own} pl={pr ? pl : null} at={slipAt} set={setSlipAt} now={cur} pick={pr ? { ...pr, judged: s.all } : null}/>}
      <h4 className="sub-h">Profit over the whole period <span className="muted small">(the dashed line marks where the unseen days begin)</span></h4>
      {vCurve && vRep.cur_equity ? <VsChart days={te.days} now={vRep.cur_equity} opt={vCurve.curve} mark={rep.split_day}/>
        : curve ? <><EquityChart series={curve.curve.map(p => [te.days[p[0]], p[1]])} mark={rep.split_day}/>
          <p className="muted small">This optimization was made before your quant's own line was kept: Edit and run again to see both lines.</p></>
          : <p className="muted small">This optimization kept the line of its top {te ? te.curves.length : 25} settings and the recommended one. Run this one as a new quant to see its own.</p>}
      <div className="opt-vs">
        <div className="opt-tbox"><div className="row opt-tbox-h"><b>The numbers side by side</b><span className="muted small" id="opt-vs-slip">whole period unless named · {slipTxt(asOwn ? own : judged)}</span></div>
          {cur ? <CompareTable rep={vRep} s={vS} withMc={(!asOwn || mcOwn) && keyOf(s.combo) === keyOf(b.combo)}/> : <p className="muted small">This optimization was made before your quant's own numbers were kept.</p>}</div>
        <div className="opt-tbox"><Changes knobs={knobs} base={st.base} combo={s.combo} id="opt-sel-changes" extra={au ? smartRows(au) : null}/></div>
      </div>
    </div>

    {ar && <AdjLegs a={ar} slip={adjSlip}/>}{ar && arSrc.length > 0 && <AdjStats src={arSrc} slip={adjSlip}/>}
    {rankCard(raw => { const some = !!pl && raw.length > 0 && (view === "req" ? fullOwn : raw.some(ownRow)), on = ownOn && some;
      return { rows: on ? raw.filter(ownRow).map(mergeOwn) : raw, seg: some ? <SlipSeg id="opt-slip-rank" own={own} judged={judged} at={slipAt} set={setSlipAt}/> : null, at: jt,
        te: on && te ? { ...te, curves: [] } : te, days: pool[view] && pool[view].days, tl: on ? pl.rows : rep.top_lines }; }, rankOwn && jt ? ` ${jt}` : "")}
    {ar && <AdjAlts a={ar} run={runQuant} slip={adjSlip}/>}

    <h3 className="sw-h">Can you trust it?</h3>
    {/* owner 2026-11-28: "remove this part, put it somewhere else" — the four answers moved here from above the profit chart */}
    <div className="card c-pad" id="opt-ins"><div className="c-h"><h3>{name} at a glance</h3>{atChip(asOwn)}
      <Info label="About these answers">The selected setting ({name}) against your quant now: is it better, how reliable, is it fading lately, and what it made on the days
        {nuf ? "at the end of the period" : "never used to choose it"}. Pick another setting in the comparison above or the ranking to see its answers.</Info></div>
      <Insights rep={vRep} s={vS} withMc={keyOf(s.combo) === keyOf(b.combo)}/></div>
    <div className="opt-trust">
      {rep.years && <YearsCard y={rep.years} name={sm.robust ? "★ Recommended" : "Best setting"}/>}
      <div className="card c-pad" id="opt-pbo">
        <div className="c-h"><h3>Is it luck?</h3><Info label="About the chance of luck">With thousands of settings tried, one will look great by chance alone. The ranked days are cut into 8 stretches;
          for each of the 70 ways to pick 4 of them, the best setting on those 4 is looked up on the other 4. How often it falls into the bottom half there is the chance of luck
          (PBO): near 0% the ranking carries over, near 50% it is a coin flip.</Info></div>
        {pbo ? <p className="opt-say"><b className={pbo.value < 20 ? "up" : pbo.value > 50 ? "down" : ""}>{pbo.value}%</b> chance the winner is only luck —{" "}
          {pbo.value < 20 ? "low: the best settings stay good on days they were not chosen on." : pbo.value <= 50 ? "moderate: prefer the recommended (robust) setting over the top score." : "high: the ranking is mostly luck. Do not trust the top settings."}</p>
          : <p className="muted small">Too few days to cut the period into 8 stretches.</p>}
        {rep.robustness && <p className="muted small">{rep.robustness.trials.toLocaleString("en-IN")} settings had enough trades. The best of that many would reach a Sharpe ratio of {rep.robustness.sr0} by
          luck alone: a real edge has to clear it.</p>}
        {sm.robust && <ul className="opt-checks sm">{sm.robust.checks.map(([k, okk, txt]) => <li key={k} className={okk ? "ok" : "no"} data-check={`r-${k}`}><i>{okk ? "✓" : "✗"}</i>{txt}</li>)}</ul>}
      </div>
      {w && <div className="card c-pad" id="opt-walk">
        <div className="c-h"><h3>Choosing again as time went by</h3>{atChip(false)}<span className={`chip ${w.profitable >= 3 ? "ok" : w.profitable >= 2 ? "wait" : "bad"}`}>{w.profitable} of 4 made money</span>
          <Info label="About walk-forward">Called walk-forward. The period is cut into 5 pieces. For each of the last 4, the best setting on everything before it is chosen and traded on that
            piece: the way you would really have chosen the settings as time went by.</Info></div>
        <p className="opt-say">If you had run this optimization 4 times as the years went by, each time on the days before, and traded its winner on the next stretch, it would have made{" "}
          <b className={w.profit >= 0 ? "up" : "down"}>{money(w.profit)}</b>; {w.profitable} of the 4 stretches made money.{" "}
          {w.same ? "The same setting won every time: a steady choice." : "The winning setting changed between stretches: the best values move over time."}</p>
        <Fold label="Show the 4 stretches">
          <div className="tw"><table className="t"><thead><tr><th>Chosen on</th><th>Traded on</th><th>Settings chosen</th><th className="num">Trades</th><th className="num">Profit</th></tr></thead>
            <tbody>{w.windows.map((x, i) => <tr key={i}><td>{fmtD(x.train[0])} → {fmtD(x.train[1])}</td><td>{fmtD(x.test[0])} → {fmtD(x.test[1])}</td>
              <td>{x.combo ? settingsText(knobs, x.combo) : <span className="muted">no setting had enough trades</span>}</td>
              <td className="num">{x.combo ? x.result.trades : "—"}</td>
              <td className={`num ${x.combo && x.result.profit >= 0 ? "up" : "down"}`}>{x.combo ? money(x.result.profit) : "—"}</td></tr>)}</tbody></table></div>
          {w.equity.length > 0 && <><h4 className="sub-h">The 4 stretches joined: the profit you would have made</h4><EquityChart series={w.equity}/></>}
        </Fold>
      </div>}
      {mc && <div className="card c-pad" id="opt-mc">
        <div className="c-h"><h3>If luck had gone differently</h3>{atChip(mcOwn)}<Info label="About Monte Carlo">Called Monte Carlo. The {rep.mc_of === "recommended" ? "recommended" : "best"} setting's {mc.trades} trades are
          drawn again in a random order, {mc.samples.toLocaleString("en-IN")} times (some repeat, some drop out): the same edge with a different run of luck.</Info></div>
        <p className="opt-say">The real result is one lucky or unlucky order of the trades. Re-drawn {mc.samples.toLocaleString("en-IN")} times, the {rep.mc_of === "recommended" ? "recommended" : "best"} setting:</p>
        <ul className="opt-says">
          <li>ended with a loss in <b className={mc.prob_loss <= 10 ? "up" : mc.prob_loss > 30 ? "down" : ""} id="opt-ploss">{mc.prob_loss}%</b> of the re-draws{mcNow ? ` (your quant now: ${mcNow.prob_loss}%)` : ""};</li>
          <li>made <b>{money(mc.profit.p50)}</b> in a typical one; 9 in 10 ended between {money(mc.profit.p5)} and {money(mc.profit.p95)};</li>
          <li>fell by up to <b className="down">{money(mc.dd.p95)}</b> in 1 re-draw out of 20 (in the real order it fell {money(mc.actual.dd)}){mcNow ? `; your quant now: up to ${money(mcNow.dd.p95)}` : ""}.</li></ul>
        <p className="note"><b>What it means for you:</b> keep money aside for a fall of about {money(mc.dd.p95)} before you trade it. Then a bad run of luck does not force you to stop.</p>
        <Fold label="Show the spread of the re-draws"><McHist mc={mc}/></Fold>
      </div>}
    </div>
    {(rep.importance.length > 0 || knobs.length > 1) && <details className="card c-pad opt-more" id="opt-imp">
      <summary><b>For a closer look: which numbers matter</b> <span className="muted small">how much each number decides the result, and two numbers together{jt ? ` · ${jt}` : ""}</span></summary>
      {rep.importance.map(m => { const k = knobs[m.knob], mv = m.means.map(x => x[1]), lo = Math.min(...mv), hi = Math.max(...mv);
        return <div key={m.knob} className="imp-row">
          <div className="imp-h"><span>{k.label}</span><b>{m.eta}%</b></div>
          <div className="sbar"><i className="hit" style={{ width: `${Math.max(1, m.eta)}%` }}/></div>
          <div className="imp-v">{m.means.map(([v, mean, n]) => <span key={v} title={`${kv(k, v)}: ${fmtT(T, mean)} on average (${n} settings)`}
            style={{ background: `color-mix(in srgb, var(--acc) ${Math.round(10 + 75 * (hi > lo ? (mean - lo) / (hi - lo) : 1))}%, var(--s1))` }}>{kv(k, v)}</span>)}</div></div>; })}
      <p className="muted small">Near 100% a number decides the result, near 0% it hardly matters. Each box is the average {T === "score" ? "score" : TNAME[T]} for that value: a smooth hill is
        trustworthy, a lone spike is not.</p>
      <HeatPair rep={rep} knobs={knobs} target={T}/>
    </details>}
  </>);
}

// an optimization's setup as it was asked → the setup's state, for "Edit and run again" (owner 2026-11-27: "the option to edit the
// already run optimization"). New runs keep the request as sent (`request`); older ones are worked back from the engine's knobs (a side's
// own copy of an indicator → the indicator and its scope).
function prefillOf(job, q, knobs) {
  const st = job.strategy, rq = st.request;
  const src = rq ? rq.knobs : st.knobs.map(k => {
    const path = [...k.path], mm = /\((entry|exit) only\)$/.exec(k.label || "");
    let sc = "both";
    if (mm && path[0] === "indicators") {
      sc = mm[1];
      const cp = st.base.indicators[path[1]], oid = cp && String(cp.id).replace(new RegExp(`_${sc}\\d*$`), ""), oi = q.strategy.indicators.findIndex(x => x.id === oid);
      if (oi >= 0) path[1] = oi;
    }
    return { path, values: k.values, scope: sc };
  });
  const on = {}, rg = {}, scope = {};
  let miss = 0, rebuilt = 0;
  src.forEach(k => {
    const i = knobs.findIndex(x => x.path.join(".") === k.path.join("."));
    if (i < 0) { miss++; return; }
    const v = [...k.values].map(Number).sort((a, b) => a - b);
    on[i] = true; scope[i] = k.scope || "both";
    if (knobs[i].level) rg[i] = { lv: [...k.values] };
    else if (knobs[i].tf) rg[i] = { tfs: v };
    else {
      const gaps = v.slice(1).map((x, j) => r4(x - v[j])), step = gaps.length ? Math.min(...gaps) : (knobs[i].int ? 1 : 1);
      rg[i] = { from: v[0], to: v[v.length - 1], step };
      if (valuesOf(knobs[i], rg[i]).length !== v.length) rebuilt++;
    }
  });
  const o = rq || {};
  return { id: job.id, on, rg, scope, miss, rebuilt, nuf: !!((rq && rq.no_unseen_fade) || st.no_unseen_fade), noFade: rq && rq.no_fade != null ? rq.no_fade : (st.no_fade != null ? !!st.no_fade : null), sbudget: ["smartauto", "genmut", "corrfind", "agent", "adjres", "steps"].includes(st.method) ? st.budget : null, allow: st.allow || null, aim: (rq && rq.focus) || st.focus ? `f:${(rq && rq.focus) || st.focus}` : (rq && rq.aim) || st.aim || "better", must: rq && rq.must ? rq.must : st.must || null, goals: (o.goals || st.goals || []).length ? (o.goals || st.goals) : ["smooth", "drawdown", "profit"],
    gt: o.goal_targets ? { trades: o.goal_targets.trades != null ? String(o.goal_targets.trades) : "", kelly: o.goal_targets.kelly != null ? String(o.goal_targets.kelly) : "" } : null,
    method: o.method || st.method || "auto", budget: o.budget || st.budget || 300, oos: o.oos_pct || st.oos_pct || 30, minT: o.min_trades || st.min_trades || 20,
    slip: String(o.slippage_pct != null ? o.slippage_pct : ((st.base.options || {}).slippage_pct || 0)), onlyBetter: (rq ? o.only_better : st.only_better) !== false,
    adjFocus: o.adj_focus || st.adj_focus || null, adjShares: o.adj_shares || null, abudget: st.method === "adjres" ? st.budget : null,
    tfSame: o.tf_same || st.tf_same || null, adjMode: o.adj_mode || st.adj_mode || null, adjMath: o.adj_math != null ? o.adj_math : st.adj_math != null ? st.adj_math : null, adjWhen: o.adj_when || st.adj_when || null,
    second: (o.second || st.second) ? { script: (o.second || st.second).script, sources: (o.second || st.second).sources || [(o.second || st.second).source || "spot"],
      pct: (o.second || st.second).pct != null ? (o.second || st.second).pct : 20 } : null,
    lines: o.lines || null, steps: !!(o.steps || st.steps), recent: o.recent_pct || st.recent_pct || 20, corr: o.corr_refs && o.corr_refs.length ? { refs: o.corr_refs, target: o.corr_target != null ? o.corr_target : 0.3, from: o.period_from || null, to: o.period_to || null,
      math: !!(o.allow && o.allow.math) } : null };
}

export function Optimise({ id, job: jobId, from, corr, adj }) {
  const [q, setQ] = useState(null), [list, setList] = useState([]), [job, setJob] = useState(null), [run, setRun] = useState(null), [err, setErr] = useState("");
  // the admin's limits decide the budget chips: nothing of the setup is drawn until they are known (owner 2026-12-05: "at first only 1 L, other
  // options after a few minutes" — it drew with a 2-lakh default and never asked again when the first answer failed)
  const [lim, setLim] = useState(null), [limErr, setLimErr] = useState(false), [onlyStar, setOnlyStar] = useState(false), [pre, setPre] = useState(null), [net, setNet] = useState(false), [askStop, setAskStop] = useState(false);   // (askStop, 2026-12-27: Stop ended a long search on one click)
  // the live polling (every 1.5 s) never leaves a red error for a dropped request: a network blip is a small "reconnecting" note that goes
  // away by itself on the next answer (owner 2026-11-27: "most of the time it shows Failed to fetch")
  const soft = e => e && e.network ? setNet(true) : setErr(e.message);
  const loadLim = () => { setLimErr(false); api("/api/bt/info").then(i => i.opt_limits ? setLim(i.opt_limits) : setLimErr(true)).catch(() => setLimErr(true)); };
  useEffect(loadLim, []);
  useEffect(() => { if (!limErr) return; const t = setTimeout(loadLim, 4000); return () => clearTimeout(t); }, [limErr]);   // (asks again by itself)
  const loadList = () => api(`/api/quants/${id}/optimise`).then(x => { setList(x); setNet(false); }).catch(soft);
  useEffect(() => {
    api(`/api/quants/${id}`).then(async qq => { setQ(qq); if (qq.run_id) setRun(await api(`/api/bt/runs/${qq.run_id}`).catch(() => null)); }).catch(e => setErr(e.message));
    loadList();
  }, [id]);
  const loadJob = () => jobId && api(`/api/opt/${jobId}`).then(x => { setJob(x); setNet(false); }).catch(soft);
  useEffect(() => { setJob(null); setAskStop(false); loadJob(); }, [jobId]);
  useEffect(() => { setPre(null); if (from && !jobId) api(`/api/opt/${from}`).then(setPre).catch(e => setErr(e.message)); }, [from, jobId]);
  const live = job && ["queued", "running"].includes(job.status);
  // owner 2026-12-05 ("a pause button for all the optimizations, restart from the pause"): the methods whose engine saves its place; while the
  // engine is still saving ("Pausing…") the page keeps asking
  const canPause = job && PAUSABLE.includes(job.strategy.method), pausing = job && job.status === "paused" && job.message === "Pausing…";
  useEffect(() => { if (!live && !pausing) return; const t = setInterval(() => { loadJob(); loadList(); }, 1500); return () => clearInterval(t); }, [live, pausing]);
  if (!q) return <p className="muted">{err || "Loading…"}</p>;
  const open = rid => go(`/quants/${id}/optimise?job=${rid}`);
  const edit = (rid, e) => { if (e) e.stopPropagation(); go(`/quants/${id}/optimise?from=${rid}`); };
  const star = (x, e) => { e.stopPropagation(); api(`/api/opt/${x.id}`, { method: "POST", json: { starred: !x.starred } }).then(() => { loadList(); if (job && job.id === x.id) loadJob(); }).catch(er => setErr(er.message)); };
  const nStar = list.filter(x => x.starred).length, shown = onlyStar ? list.filter(x => x.starred) : list;
  const info = run && run.result;
  const finder = (!jobId && (corr || (pre && pre.strategy && pre.strategy.corr))) || (jobId && job && job.strategy.corr);
  return (<div className="res" id="optimise">
    <div className="card c-pad sw-head">
      <div className="c-h"><h3 className="res-name">{finder ? "Non-correlated finder" : "Optimizer"} · <QuantName id={q.id} name={q.name} big onSaved={n => setQ({ ...q, name: n })}/><span className="chip">ID Q{q.id}</span></h3>
        {(jobId || from || corr) && <button type="button" className="primary sm" id="opt-new" onClick={() => go(`/quants/${id}/optimise`)}>+ New optimization</button>}
        <button type="button" className="ghost sm" onClick={() => go(`/quants/${q.id}`)}>Back to the result</button></div>
      <small className="muted">{q.strategy.index} · {q.strategy.from} → {q.strategy.to}. The quant itself never changes — a winner becomes a new quant. Every optimization keeps its own id (O…) under this quant.</small>
    </div>
    {err && <div className="err-box" role="alert">{err}</div>}
    {net && <div className="note" id="opt-net" role="status">Reconnecting to Lens… the optimization keeps running on the server; this page catches up by itself.</div>}
    {list.length > 0 && <div className="card c-pad" id="opt-list">
      <div className="c-h"><h3>Optimizations of this quant</h3><span className="chip" id="opt-list-n">{list.length}{nStar ? ` · ★ ${nStar}` : ""}</span>
        <span className="seg sm" id="opt-list-f">{[[false, "All"], [true, "★ Starred"]].map(([v, l]) => <button key={l} type="button" className={onlyStar === v ? "on" : ""} onClick={() => setOnlyStar(v)}>{l}</button>)}</span></div>
      <div className="tw opt-list-tw"><table className="t"><thead><tr><th/><th>ID</th><th>Started</th><th>Numbers optimized</th><th>Ranked by</th><th className="num">Tested</th><th className="num">Took</th><th className="num">Best</th><th>Unseen days</th><th>Status</th><th/></tr></thead>
        <tbody>{shown.map(x => { const b = x.summary && x.summary.best;
          return <tr key={x.id} data-opt={x.id} className={`click ${+jobId === x.id ? "picked" : ""}`} onClick={() => open(x.id)}>
            <td><button type="button" className={`star-b${x.starred ? " on" : ""}`} aria-label={x.starred ? `Unstar O${x.id}` : `Star O${x.id}`} title={x.starred ? "Starred — click to unstar" : "Star this optimization"} onClick={e => star(x, e)}>{x.starred ? "★" : "☆"}</button></td>
            <td><b>O{x.id}</b></td><td>{fmtDT(x.created_at)}</td><td className="opt-knobs" title={(x.knobs || []).join(" · ")}>{x.corr ? <span><b>Non-correlated finder</b> · against {x.corr.join(", ")}</span> : x.method === "premfind" ? <span><b>Premium Finder</b> · the most liquid premium</span> : x.method === "adjres" ? <span><b>Adjustment research</b> · {x.adj_mode === "optimize" ? "+ optimization" : x.adj_mode === "mutate" ? "+ mutation" : "your adjustments and the ready-made ones"}</span> : x.method === "steps" ? <span><b>Step by step</b> · tuning and new ideas in turns</span> : x.method === "genmut" ? <span><b>Genetic mutation</b> · it built the quant</span> : x.method === "smartauto" ? <span><b>Genetic optimization</b> · it chose the numbers</span> : (x.knobs || []).join(" · ")}</td><td>{x.goals && x.goals.length ? goalsText(x.goals) : TNAME[x.target]}</td><td className="num">{x.summary ? (x.summary.tested_all || x.summary.tested).toLocaleString("en-IN") : "—"}</td>
            <td className="num">{x.ms ? clockS(x.ms / 1000) : "—"}</td>
            <td className="num">{b ? fmtT(x.target, b.is[x.target]) : "—"}</td><td>{b ? ((x.summary.pick_holds ?? b.holds) ? <span className="up">✓ held up</span> : <span className="down">✗ did not</span>) : "—"}</td>
            <td><StatusChip status={x.status} progress={x.progress}/></td>
            <td><button type="button" className="ghost sm" data-edit={x.id} title="Open this optimization's setup filled in — change it and run it as a new optimization" onClick={e => edit(x.id, e)}>Edit</button></td></tr>; })}
          {!shown.length && <tr><td colSpan={11} className="muted">No starred optimization yet — click ☆ on a row.</td></tr>}</tbody></table></div>
    </div>}
    {!jobId && (!from || pre) && (lim ? <Setup key={(from || "new") + (corr ? "c" : "")} q={q} info={info} lim={lim} list={list} pre={pre} corr={corr} adj={adj} onStarted={(rid, waits) => { loadList(); if (!waits) open(rid); }}/>
      : <div className="card c-pad row" id="opt-lim-wait" style={{ gap: 10, alignItems: "center" }}><span className="muted">{limErr ? "Lens could not be reached for your search limits — trying again…" : "Getting your search limits…"}</span>
        {limErr && <button type="button" className="ghost sm" onClick={loadLim}>Try again</button>}</div>)}
    {!jobId && from && !pre && !err && <p className="muted">Loading O{from}'s setup…</p>}
    {jobId && job && <div className="card c-pad" id="opt-job">
      <div className="c-h"><h3>Optimization O{job.id} · {fmtDT(job.created_at)}</h3><StatusChip status={job.status} progress={job.progress}/>
        <button type="button" className={`star-b${job.starred ? " on" : ""}`} id="opt-star" title={job.starred ? "Starred — click to unstar" : "Star this optimization"}
          onClick={e => star({ id: job.id, starred: job.starred }, e)}>{job.starred ? "★ Starred" : "☆ Star"}</button>
        {job.origin && <span className="chip tag opt-origin" id="opt-origin" title="Copied from another Lens (Import): its numbers are as they were tested there, on that Lens's data. Run as a new quant from it runs here, on this Lens's data.">
          Tested on the {job.origin === "server" ? "server" : "laptop"} · copied here</span>}
        {live && canPause && <button type="button" className="sm" id="opt-pause" title="Pause: it saves where it is within a few seconds and frees the computer — Resume carries on from there, with the same result as one run straight through"
          onClick={() => api(`/api/bt/runs/${job.id}`, { method: "POST", json: { action: "pause" } }).then(() => { loadJob(); loadList(); }).catch(e => setErr(e.message))}>Pause</button>}
        {live && <button type="button" className="ghost sm" id="opt-stop" onClick={() => setAskStop(true)}>Stop</button>}
        {live && askStop && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setAskStop(false)}>
          <div className="modal" style={{ maxWidth: 440 }} role="dialog" aria-label={`Stop O${job.id}?`} id="opt-stop-pop">
            <div className="modal-h"><h3>Stop O{job.id}?</h3><button type="button" className="x" onClick={() => setAskStop(false)} aria-label="Close">×</button></div>
            <div className="modal-b"><p>{canPause ? "It ends here without a result. To free the computer and carry on later, use Pause instead." : "It ends here without a result, and this type of search cannot carry on later: it would start again from the beginning."}</p></div>
            <div className="modal-f"><button type="button" className="ghost" onClick={() => setAskStop(false)}>Keep it running</button>
              <button type="button" className="primary sm" id="opt-stop-ok" onClick={() => { setAskStop(false); api(`/api/bt/runs/${job.id}`, { method: "POST", json: { action: "cancel" } })
                .then(() => { loadJob(); setTimeout(loadJob, 4000); }).catch(e => setErr(e.message)); }}>Stop it</button></div>
          </div></div>}
        {pausing && <span className="muted small" id="opt-pausing">Saving its place…</span>}
        {(["failed", "cancelled"].includes(job.status) || (job.status === "paused" && !pausing)) && <button type="button" className="primary sm" id="opt-resume"
          title="Carry on from the settings already tested — they are not tested again"
          onClick={() => startJob(`/api/bt/runs/${job.id}`, { action: "resume" }).then(() => { loadJob(); loadList(); }).catch(e => setErr(e.message))}>
          {job.resume_from ? `Resume · from ${Number(job.resume_from).toLocaleString("en-IN")} tested` : "Start again"}</button>}
        {!live && job.strategy.method !== "agent" && job.strategy.method !== "premfind" && <button type="button" className="ghost sm" id="opt-edit" title="Its setup filled in: change the numbers, ranges or goals and run it as a new optimization (this one stays as it is)"
          onClick={() => edit(job.id)}>Edit and run again</button>}</div>
      {live && <Progress job={job} model={timeModel(list, info, job.strategy.method)}/>}
      <small className="muted">{["smartauto", "genmut", "corrfind", "agent", "adjres", "steps"].includes(job.strategy.method) ? `${job.strategy.method === "agent" ? "LENS Agent (deep research)" : job.strategy.method === "adjres" ? `Adjustment research (${(job.strategy.adj_focus || []).map(f => ADJ_NAME[f]).join(", ")})${job.strategy.adj_mode === "optimize" ? " + Optimization" : job.strategy.adj_mode === "mutate" ? ` + Mutation${(job.strategy.allow && job.strategy.allow.math === false) || job.strategy.adj_math === false ? " (no Math)" : ""}` : ""}${job.strategy.adj_when === "after" && (job.strategy.adj_focus || []).includes("reverse") ? " · reverse trade only after your trade closes" : ""}` : job.strategy.method === "corrfind" ? "Non-correlated finder" : job.strategy.method === "steps" ? "Step by step" : job.strategy.method === "genmut" ? "Genetic mutation" : "Genetic optimization"} · up to ${Number(job.strategy.budget).toLocaleString("en-IN")} settings${job.strategy.method === "genmut" && job.strategy.allow && job.strategy.allow.math === false ? " · indicators only, no Math" : job.strategy.method === "genmut" && job.strategy.allow && ["entry", "exit"].includes(job.strategy.allow.math_side) ? ` · Math only in the ${job.strategy.allow.math_side === "entry" ? "Entry" : "Exit"}` : ""}${job.strategy.allow && ["entry", "exit"].includes(job.strategy.allow.focus) ? ` · changes only the ${job.strategy.allow.focus === "entry" ? "Entry" : "Exit"}` : ""}${job.strategy.second ? ` · second script ${job.strategy.second.script}${job.strategy.second.kind === "index" ? ` ${(job.strategy.second.sources || ["spot"]).map(x => x === "fut" ? "futures" : "spot").join(" + ")}` : ""} (up to ${job.strategy.second.pct != null ? job.strategy.second.pct : 20}% of the conditions)` : ""}` : job.strategy.knobs.map(k => k.label).join(" · ")} · {job.strategy.focus && job.strategy.must ? "aim: " : "ranked by "}{job.strategy.focus && job.strategy.must ? aimText(job.strategy.focus, job.strategy.must) : job.strategy.goals && job.strategy.goals.length ? goalsText(job.strategy.goals) : TNAME[job.strategy.target]}{job.strategy.base && job.strategy.base.options && job.strategy.base.options.slippage_pct ? ` · slippage ${job.strategy.base.options.slippage_pct}%` : ""} · {job.strategy.method === "grid" ? "every combination" : job.strategy.method === "adjres" ? (job.strategy.adj_mode && job.strategy.adj_mode !== "ready" ? "your adjustments and the ready-made ones, then the adjustments worked on — your entry, exit and legs unchanged" : "your adjustments and the ready-made ones — your entry, exit and legs unchanged") : job.strategy.method === "smartauto" ? "it chooses the numbers" : job.strategy.method === "genmut" ? "it builds the quant" : "sampled search"}
        {job.message && !live ? ` · ${job.message}` : ""}</small>
      {job.status === "failed" && <div className="err-box">{job.message}</div>}
    </div>}
    {job && job.status === "done" && job.result && <Report job={job} q={q}/>}
  </div>);
}
export const clockS = v => v >= 3600 ? `${Math.floor(v / 3600)} h ${Math.round(v % 3600 / 60)} min` : v >= 60 ? `${Math.floor(v / 60)} min ${Math.round(v % 60)} s` : `${Math.round(v)} s`;
