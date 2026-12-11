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
import { caseLegs, CHOICE_L, DAILY, EXP_TXT, exprOf, KINDS, LEG_FT, OPS, opText, RE_OPTS, SIGN, STRIKE_TXT, TF, UNARY } from "./builder.jsx";

const TYPE = t => KINDS[t] ? KINDS[t][0].replace(/ \(.*\)$/, "") : t;
const cmp = op => (OPS.find(o => o[0] === op) || [0, op])[1];
const pct = t => !t ? "" : t.unit === "pct" ? `${t.value}%` : t.unit === "rs" ? `₹${t.value}` : `${t.value} pts`;
const PREC = { "+": 1, "-": 1, "*": 2, "/": 2 };
const QSIGN = { "+": "+", "-": "-", "*": "*", "/": "/" };          // (Quantman's operator list: the plain signs)

// a name as Quantman keeps it: letters, digits and spaces, each word capitalised
export const qmName = raw => String(raw || "").replace(/[^A-Za-z0-9]+/g, " ").trim().split(" ").filter(Boolean)
  .map(w => w[0].toUpperCase() + w.slice(1)).join(" ") || "Item";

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
export function quantmanSteps(s) {
  const raw = s.indicators || [], o = s.options || {};
  const taken = new Set(), uniq = n => { let v = n, k = 2; while (taken.has(v.toLowerCase())) v = `${n} ${k++}`; taken.add(v.toLowerCase()); return v; };
  const nm = {};
  for (const x of raw) nm[x.id] = uniq(qmName(x.name || x.id));
  const inds = raw.map(x => ({ ...x, name: nm[x.id] }));            // (opText reads the Quantman names)
  const items = [s.index, ...new Set(inds.map(x => x.script).concat((s.cases || []).flatMap(c => c.legs.map(l => l.script))).filter(k => k && k !== s.index))];
  const item = k => Math.max(1, items.indexOf(k || s.index) + 1);
  const blocks = [];
  blocks.push({ title: "Create the quant", lines: [["Instruments", `${items.join(" - ")} (${items.length > 1 ? "Pair" : "Single"})`], ["Start date", s.from],
    ["End date", s.to], ["Candle type", "Minute"]] });
  const prevMade = {};
  const val = (t, ctx) => {                                        // an operand as Quantman reads it (a value n candles back: its Previous value item)
    if (t && t.ago) {
      const key = `${t.ind}|${t.out}|${t.ago}`;
      if (!prevMade[key]) {
        prevMade[key] = uniq(qmName(`${nm[t.ind] || t.ind} Prev ${t.ago}`));
        ctx.push({ title: `Previous value · ${prevMade[key]}`, lines: [["Type", "Previous Value"], ["Name", prevMade[key]],
          ["Indicator Name", opText({ ind: t.ind, out: t.out }, inds)], ["Period", String(t.ago)]] });
      }
      return prevMade[key];
    }
    return opText(t, inds);
  };
  for (const x of inds) {
    const ctx = [];
    if (x.type === "math") {
      const steps = mathSteps(exprOf(x));
      const sn = steps.map((_, k) => k === steps.length - 1 ? x.name : uniq(`${x.name} ${k + 1}`));
      const label = r => r.s != null ? sn[r.s] : val(r.o, ctx);
      const parts = steps.map(st => [label(st.a), label(st.b)]);
      blocks.push(...ctx);
      steps.forEach((st, k) => blocks.push({ title: `Math · ${sn[k]}${steps.length > 1 ? ` (step ${k + 1} of ${steps.length})` : ""}`,
        lines: [["Type", "Math"], ["Name", sn[k]], ["Math", [parts[k][0], QSIGN[st.op], parts[k][1]]]] }));
      continue;
    }
    if (x.type === "prev") {
      blocks.push({ title: `Previous value · ${x.name}`, lines: [["Type", "Previous Value"], ["Name", x.name], ["Indicator Name", opText({ ind: x.of, out: x.out }, inds)], ["Period", String(x.n)]] });
      continue;
    }
    if (x.type === "signal") {
      blocks.push({ title: `Signal · ${x.name}`, lines: [["Type", "Signal"], ["Name", x.name], ...condLines(x.cond, inds, 0)] });
      continue;
    }
    const fld = x.source === "fut" ? "Future" : x.source === "opt" ? "Option" : "Equity";
    const ps = Object.entries(x.params || {}).filter(([p]) => !(x.type === "stochastic" && p === "k_smooth"))
      .map(([p, v]) => [(KINDS[x.type] || [0, 0, {}])[2][p] || p, String(CHOICE_L[v] && typeof v === "string" ? CHOICE_L[v] : v)]);
    blocks.push({ title: `${TYPE(x.type)} · ${x.name}`, lines: [["Type", TYPE(x.type)], ["Name", x.name], ...ps,
      ["Fields", `${fld} ${x.source === "opt" && x.option ? `${EXP_TXT[x.option.expiry]} · ${STRIKE_TXT(x.option.strike)} ${x.option.cp}` : `Item ${item(x.script)}`}`],
      ...(DAILY.includes(x.type) ? [] : [["Candle Interval", (TF.find(t => t[0] === x.tf) || [0, `${x.tf} minutes`])[1]]]),
      ["Chart Type", x.chart === "heikin_ashi" ? "Heikin Ashi" : "Candle"]] });
  }
  (s.cases || []).forEach((c, ci) => {
    const cn = c.name || `Case ${ci + 1}`;
    blocks.push({ title: `${cn} · Entry When`, lines: condLines(c.entry, inds, ci), note: hasMix(c.entry) ? "AND / OR are read left to right (as Quantman)." : null });
    blocks.push({ title: `${cn} · Exit When`, lines: condLines(c.exit, inds, ci), note: hasMix(c.exit) ? "AND / OR are read left to right (as Quantman)." : null });
    blocks.push({ title: `${cn} · Legs`, lines: c.legs.flatMap((l, i) => legLines(l, i + 1)) });
    if (c.targets && (c.targets.sl || c.targets.tp)) blocks.push({ title: `${cn} · Transaction targets`, lines: [["StopLoss", pct(c.targets.sl) || "—"], ["StopGain", pct(c.targets.tp) || "—"]] });
    let nx = c.legs.length;
    const all = caseLegs(c);
    (c.adjustments || []).forEach((a, k) => blocks.push({ title: `${cn} · Adjustment ${k + 1}${a.name && a.name !== `Adjustment ${k + 1}` ? ` · ${a.name}` : ""}`,
      lines: [...condLines(a.when, inds, ci, "Adjust When"), ...(a.actions || []).flatMap(x => x.do === "close"
        ? [["Close Leg", `Leg ${x.leg}${all.find(m => m.no === x.leg) ? ` (${all.find(m => m.no === x.leg).desc})` : ""}`]] : legLines(x.leg, ++nx, "Open "))] }));
  });
  blocks.push({ title: "Advanced options", lines: [["Fills", o.fill === "next_open" ? "next minute's open" : "at the signal price"],
    ["Act on the 09:15 candle", o.signal_0915 ? "Yes" : "No"], ...(o.daily && (o.daily.sl || o.daily.tp) ? [["Daily StopLoss", `₹${o.daily.sl || "—"}`], ["Daily StopGain", `₹${o.daily.tp || "—"}`]] : [])] });
  blocks.push({ title: "Expiry", lines: [["Strategy Type", o.positional ? `Positional · close ${o.positional.days_before} day(s) before expiry` : "Intraday"],
    ["Trade During", `${o.start || "09:15"} - ${o.end || "15:15"}`], ["Max Transactions Per Day", String(o.max_trades_per_day ?? "—")]] });
  return blocks;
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

export function QuantmanGuide({ strategy, name, onClose }) {
  const blocks = useMemo(() => quantmanSteps(strategy), [strategy]);
  const [done, setDone] = useState({}), [copied, setCopied] = useState(null);
  const text = b => `${b.title}\n${b.lines.map(([l, v]) => `${l}: ${Array.isArray(v) ? v.join(" ") : v}`).join("\n")}`;
  const n = blocks.length, ticked = Object.values(done).filter(Boolean).length;
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal wide qm" role="dialog" aria-label="Build in Quantman" id="qm">
        <div className="modal-h"><h3>Build in Quantman · {name}</h3><span className="muted small">{ticked} of {n} steps done</span>
          <button type="button" className="sm" id="qm-copy-all" onClick={() => { copyText(blocks.map(text).join("\n\n")); setCopied("all"); }}>{copied === "all" ? "Copied" : "Copy all"}</button>
          <button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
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
