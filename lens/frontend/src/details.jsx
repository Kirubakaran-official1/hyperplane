// View details (owner 2026-11-25 / 26: "a view details page … in read mode, as a pop-up", then "not good — like the sample I attached"):
// the whole quant read-only, laid out as Quantman's View Details — run card, Instrument Details, one line per indicator (Type · Name ·
// settings · Fields [Future / Equity] Item n · Candle Interval · Chart Type), Conditions per case (Entry / Exit When as flowing text with
// the joins in bold, the legs as pills, each adjustment's Adjust When and Adjustment Legs), Advanced Options and Expiry.
import React from "react";
import { caseLegs, CHOICE_L, DAILY, EXP_TXT, exprOf, KINDS, LEG_FT, OPS, opText, RE_OPTS, sesOf, SIGN, STRIKE_TXT, TF, UNARY } from "./builder.jsx";

const fmtD = d => d ? new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const cmp = op => (OPS.find(o => o[0] === op) || [0, op])[1];
const pct = t => !t ? "" : t.unit === "pct" ? `${t.value}%` : t.unit === "rs" ? `₹${t.value}` : `${t.value} pts`;
const TYPE = t => KINDS[t] ? KINDS[t][0].replace(/ \(.*\)$/, "") : t;

function Opnd({ o, inds, ci }) {
  if (o && "leg" in o) return <><span className="qd-tag">Case {ci + 1} Leg {o.leg}</span> {(LEG_FT[o.field] || o.field).replace(" (1 / 0)", "")}</>;
  return <>{opText(o, inds)}</>;
}
function Cond({ c, inds, ci, id }) {
  if (!c || !(c.terms || []).length) return <div className="qd-box" id={id}>Is Empty</div>;
  return <div className="qd-box" id={id}>{c.terms.map((t, i) => <span key={i} className="qd-t">
    {i > 0 && <b className="qd-j">{c.joins[i - 1]}</b>}
    <Opnd o={t.left} inds={inds} ci={ci}/> <u>{UNARY.includes(t.op) ? "Is" : cmp(t.op)}</u>{" "}
    {UNARY.includes(t.op) ? (t.op === "is_true" ? "True" : "False") : <Opnd o={t.right} inds={inds} ci={ci}/>}</span>)}</div>;
}
const legText = (l, no) => <span className="qd-pill"><b>Leg{no}</b> {l.action === "sell" ? "Sell" : "Buy"} {EXP_TXT[l.expiry]} {l.segment === "future" ? "Future" : `Option ${l.cp}`}
  {" "}{l.lots} lot{l.lots === 1 ? "" : "s"}{l.segment === "option" ? ` ${STRIKE_TXT(l.strike)}` : ""}{l.script ? ` · ${l.script}` : ""}
  {l.sl && <small className="qd-sub">with StopLoss {pct(l.sl)}</small>}{l.tp && <small className="qd-sub">with StopGain {pct(l.tp)}</small>}
  {l.trail && (l.trail.book ? ` and TSL at ${l.trail.book.p1}% lock ${l.trail.book.p2}%, then X(${l.trail.x}%), Y(${l.trail.y}%)` : ` and TSL X(${l.trail.x}%), Y(${l.trail.y}%)`)}
  {l.reentry && ` · re-entry ${(RE_OPTS.find(r => r[0] === `${l.reentry.after}:${l.reentry.mode}`) || [0, ""])[1]} × ${l.reentry.times}`}</span>;

function IndLine({ x, inds, item }) {
  const kv = (k, v) => <span className="qd-kv">{k} : <b>{v}</b></span>;
  const head = <><b className="qd-type">{TYPE(x.type)}</b>{kv("Name", x.name || x.id)}</>;
  if (x.type === "math") return <div className="qd-ind">{head}{kv("Math", exprOf(x).map(t => "op" in t ? SIGN[t.op] : "paren" in t ? t.paren : opText(t, inds)).join(" "))}</div>;
  if (x.type === "prev") return <div className="qd-ind">{head}{kv("Indicator Name", opText({ ind: x.of, out: x.out }, inds))}{kv("Period", x.n)}</div>;
  if (x.type === "signal") return <div className="qd-ind">{head}<span className="qd-kv">Signal : <Cond c={x.cond} inds={inds} ci={0}/></span></div>;
  const fld = x.source === "fut" ? "Future" : x.source === "opt" ? "Option" : "Equity";
  return <div className="qd-ind">{head}
    {Object.entries(x.params || {}).filter(([p]) => !(x.type === "stochastic" && p === "k_smooth")).map(([p, v]) => <React.Fragment key={p}>{kv((KINDS[x.type] || [0, 0, {}])[2][p] || p, CHOICE_L[v] && typeof v === "string" ? CHOICE_L[v] : v)}</React.Fragment>)}
    <span className="qd-kv">Fields : <i className={`qd-badge ${fld.toLowerCase()}`}>{fld}</i> <b>{x.source === "opt" && x.option
      ? `${EXP_TXT[x.option.expiry]} · ${STRIKE_TXT(x.option.strike)} ${x.option.cp}` : `Item ${item(x.script)}`}</b></span>
    {!DAILY.includes(x.type) && kv("Candle Interval", (TF.find(t => t[0] === x.tf) || [0, `${x.tf} minutes`])[1].replace(/^\w/, c => c.toUpperCase()))}
    {kv("Chart Type", x.chart === "heikin_ashi" ? "Heikin Ashi" : "Candle")}</div>;
}

// live (2026-12-21, owner: "for every live quant the View details like the quant's, in the same UI, + the live settings I chose"): {id, version,
// quant_id, mode, account (or account_id), lot_mult, settings, status, started_at} → the run card says Live / Paper / Shadow and a Live settings card
const LIVE_ROWS = [["product", "Product", v => v === "MIS" ? "MIS (intraday)" : "NRML (carry forward)"],
  ["entry_at", "Entry orders", v => ({ "59": "1 s before the close (:59)", "00": "At the close (:00)", "01": "1 s after the close (:01)" })[v || "59"]],
  ["entry_buffer_pct", "Entry limit buffer", v => `${v} %`], ["entry_cancel_s", "Cancel unfilled entry after", v => `${v} s`], ["entry_retries", "Entry retries", v => `${v} times`],
  ["entry_every_s", "Entry retry every", v => `${v} s`], ["exit_buffer_pct", "Exit limit buffer", v => `${v} %`], ["exit_retries", "Exit retries", v => `${v} times`],
  ["exit_every_s", "Exit retry every", v => `${v} s`], ["sll_buffer_pct", "Stop loss limit buffer", v => `${v} %`],
  ["sl_at_broker", "Stop loss and target", v => v === false ? "Lens watches" : "At the broker"], ["sltp_basis", "Worked out from", v => v === "signal" ? "Signal price" : "Traded price"],
  ["margin_seq", "Buy legs first (margin)", v => v === false ? "No" : "Yes"], ["squareoff_on_fail", "Square off if a leg's entry fails", v => v === false ? "No" : "Yes"],
  ["day_max_loss", "Stop for the day after a loss of", v => v ? `₹${Number(v).toLocaleString("en-IN")}` : "Not set"]];
export function QuantDetails({ strategy: s, name, folder, onClose, live }) {
  const inds = s.indicators || [], o = s.options || {}, ses = sesOf(null, s.index);
  const items = [s.index, ...new Set(inds.map(x => x.script).concat((s.cases || []).flatMap(c => c.legs.map(l => l.script))).filter(k => k && k !== s.index))];
  const item = k => Math.max(1, items.indexOf(k || s.index) + 1);
  const f = (k, v) => <div className="qd-f"><span>{k}</span><b>{v}</b></div>;
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal wide qd" role="dialog" aria-label="View details" id="qd">
        <div className="modal-h"><h3>View Details</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          {live ? <section className="qd-card qd-row" id="qd-run">{f("Quant Run Type", live.mode === "paper" ? "Paper" : (live.settings || {}).shadow ? "Shadow (no orders)" : "Live (real orders)")}
            {f("Live Quant", `L${live.id} · version ${live.version || 1}`)}{f("From Backtest Quant", `Q${live.quant_id}`)}{f("Quant Run Name", name || s.name)}
            {live.status ? f("Status", live.status) : null}{live.started_at ? f("Live Since", fmtD(String(live.started_at).slice(0, 10))) : null}{f("Candle Type", "Minute")}</section>
          : <section className="qd-card qd-row" id="qd-run">{f("Quant Run Type", "Historic")}{f("Start Date", fmtD(s.from))}{f("End Date", fmtD(s.to))}
            {f("Quant Run Name", name || s.name)}{folder ? f("Quant Folder Name", folder) : null}{f("Candle Type", "Minute")}</section>}
          <section className="qd-card"><h4>Instrument Details</h4><div className="qd-row">{f("Group Type", items.length > 1 ? "Pair" : "Single")}{f("Instruments", items.join("-"))}</div></section>
          <section className="qd-card" id="qd-inds"><h4>Indicators</h4>{inds.map(x => <IndLine key={x.id} x={x} inds={inds} item={item}/>)}</section>
          <section className="qd-card"><h4>Conditions</h4>
            {(s.cases || []).map((c, ci) => { const all = caseLegs(c); let nx = c.legs.length;
              return <div key={ci} className="qd-case" data-case={ci}><h5>{c.name || `Case ${ci + 1}`}</h5>
                <div className="qd-g"><span>Entry When</span><Cond c={c.entry} inds={inds} ci={ci} id={`qd-entry-${ci}`}/></div>
                <div className="qd-g"><span>Exit When</span><Cond c={c.exit} inds={inds} ci={ci} id={`qd-exit-${ci}`}/></div>
                <div className="qd-g"><span>Legs</span><div className="qd-pills">{c.legs.map((l, i) => <React.Fragment key={i}>{legText(l, i + 1)}</React.Fragment>)}</div></div>
                {c.targets && (c.targets.sl || c.targets.tp) && <div className="qd-g"><span>Transaction targets</span><div>StopLoss {pct(c.targets.sl) || "—"} · StopGain {pct(c.targets.tp) || "—"}</div></div>}
                {(c.adjustments || []).map((a, k) => <div key={k} className="qd-adj" data-adj={k}><h5>Adjustment {k + 1}{a.name && a.name !== `Adjustment ${k + 1}` ? ` · ${a.name}` : ""}</h5>
                  <div className="qd-g"><span>Adjust When</span><Cond c={a.when} inds={inds} ci={ci} id={`qd-adj-${ci}-${k}`}/></div>
                  <div className="qd-g"><span>Adjustment Legs</span><div className="qd-pills">{(a.actions || []).map((x, xi) => <React.Fragment key={xi}>{x.do === "close"
                    ? <span className="qd-pill">CloseLeg Leg {x.leg}{all.find(m => m.no === x.leg) ? ` · ${all.find(m => m.no === x.leg).desc}` : ""}</span>
                    : legText(x.leg, ++nx)}</React.Fragment>)}</div></div></div>)}
              </div>; })}</section>
          <section className="qd-card"><h4>Advanced Options</h4><div className="qd-row">{f("Fills", o.fill === "next_open" ? "Next minute's open" : "At the signal price (as Quantman)")}
            {f(`Acts on the ${ses.open} candle`, o.signal_0915 ? "Yes" : `No — from ${ses.next}`)}{o.daily && (o.daily.sl || o.daily.tp) ? f("Daily targets", `StopLoss ${o.daily.sl ? `₹${o.daily.sl}` : "—"} · StopGain ${o.daily.tp ? `₹${o.daily.tp}` : "—"}`) : null}</div></section>
          <section className="qd-card"><h4>Expiry</h4><div className="qd-row">{f("Strategy Type", o.positional ? `Positional · closes ${o.positional.days_before} day${o.positional.days_before === 1 ? "" : "s"} before expiry` : "Intraday")}
            {f("Trade During", `${o.start || ses.open} - ${o.end || ses.end}`)}{f("Max Transactions Per Day", o.max_trades_per_day ?? "—")}
            {o.adjust_at === "immediate" && f("Adjustment / OpenNewlegs", "Immediate")}
            {(s.cases || []).length > 1 && f("Cases", o.cases === "parallel" ? "In parallel — each case on its own" : "In sequence — one trade at a time")}</div></section>
          {live && <section className="qd-card" id="qd-live"><h4>Live Settings</h4><div className="qd-row">
            {f("Where it trades", live.mode === "paper" ? "Paper — nothing sent to a broker" : `${live.account ? `${live.account.broker} ${live.account.client_id}` : `Account ${live.account_id || "—"}`}${(live.settings || {}).shadow ? " · Shadow (orders worked out, never sent)" : " · real orders"}`)}
            {f("Lot Multiplier", `× ${live.lot_mult || 1} (every leg's lots × ${live.lot_mult || 1})`)}
            {LIVE_ROWS.map(([k, l, w]) => <React.Fragment key={k}>{f(l, w((live.settings || {})[k]))}</React.Fragment>)}</div></section>}
        </div>
      </div>
    </div>);
}
