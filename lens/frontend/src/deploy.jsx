// Lens Live deployments (2026-12-11, owner: "a Deploy button like Qubit's … paper or live as an option … the live run page with the
// conditions coloured, matched or not, not a list of indicator values"). DeployDialog = the result page's pop-up (Paper or a broker account,
// lot multiplier, Qubit-style order settings); Deployments = the Live list; RunPage = one deployment today: P&L, the checklist (each Entry /
// Exit term green = true now, red = false), open positions, today's trades and the log. Paper fills at the backtest's own prices.
import { SlicerBar, useSlicers } from "./slicer.jsx";
import React, { useEffect, useState } from "react";
import { api, inr, Info } from "./ui.jsx";
import { go } from "./app.jsx";
import { OPS, UNARY, opText, LEG_FT } from "./builder.jsx";
import { LiveData } from "./live.jsx";
import { DrawdownChart, EquityChart, TradeChart } from "./charts.jsx";

// owner 2026-12-11 ("keep this as the default") — the same defaults as the server's (paper.SETTINGS)
const DEFAULTS = { product: "NRML", entry_buffer_pct: 1, entry_cancel_s: 120, entry_retries: 3, entry_every_s: 3, exit_buffer_pct: 2, exit_retries: 5,
  exit_every_s: 3, sll_buffer_pct: 0, sl_at_broker: true, sltp_basis: "traded", margin_seq: true, squareoff_on_fail: true, day_max_loss: null, shadow: false };
const STATUS = { running: ["run", "Running"], paused: ["wait", "Paused"], stopping: ["wait", "Stopping…"], stopped: ["", "Stopped"], error: ["bad", "Error"] };
const cmp = op => (OPS.find(o => o[0] === op) || [0, op])[1];
const tm = s => s ? new Date(s).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const px = v => v == null ? "—" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const Yes = () => <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>;
const No = () => <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>;

function Num({ id, label, k, s, set, step = 1, min, max, unit, info }) {
  return <label className="fld dp-num"><span className="dp-lab">{label}{info && <Info label={`About ${label}`}>{info}</Info>}</span>
    <span className="dp-in"><input id={id} type="number" step={step} min={min} max={max} value={s[k] ?? ""} onChange={e => set({ ...s, [k]: e.target.value === "" ? null : +e.target.value })}/>{unit && <em>{unit}</em>}</span></label>;
}

export function DeployDialog({ quant, name, positional, onClose }) {
  const [accs, setAccs] = useState(null), [mode, setMode] = useState("paper"), [acc, setAcc] = useState(null), [lot, setLot] = useState(1);
  const [s, setS] = useState({ ...DEFAULTS }), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [dname, setDname] = useState("");
  useEffect(() => { api("/api/brokers").then(d => setAccs((d.accounts || []).filter(a => a.role === "orders"))).catch(() => setAccs([])); }, []);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  const send = async () => {
    setBusy(true); setErr("");
    try {
      const r = await api("/api/live/deployments", { method: "POST", json: { quant_id: quant, name: dname.trim() || null, mode, account_id: mode === "live" ? acc : null, lot_mult: lot, settings: s } });
      go(`/live/${r.id}`);
    } catch (e) { setErr(e.message); setBusy(false); }
  };
  const seg = (k, opts, id) => <span className="seg sm" id={id}>{opts.map(([v, l]) => <button key={String(v)} type="button" className={s[k] === v ? "on" : ""} onClick={() => setS({ ...s, [k]: v })}>{l}</button>)}</span>;
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal dp-modal" role="dialog" aria-label="Deploy" id="dp-modal">
      <div className="modal-h"><h3>Deploy {name}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">
        <div className="dp-sec"><h4>Where it trades</h4>
          <div className="dp-where">
            <button type="button" id="dp-paper" className={`dp-opt ${mode === "paper" ? "on" : ""}`} onClick={() => setMode("paper")}>
              <b>Paper</b><small>Follows the live market and takes every decision, without sending anything to a broker.</small></button>
            {(accs || []).map(a => <button key={a.id} type="button" className={`dp-opt ${mode === "live" && acc === a.id ? "on" : ""}`} data-acc={a.id}
              onClick={() => { setMode("live"); setAcc(a.id); }}><b>{a.name} · {a.client_id}</b>
              <small>{a.connected ? (a.label || "Real orders on this account") : "Not signed in today — Brokers → Connect first"}</small></button>)}
            {accs && !accs.length && <div className="dp-opt off"><b>A broker account</b><small>Add Flattrade or Shoonya on the Brokers page for real orders.</small></div>}
          </div>
          {mode === "live" && <label className="chk dp-shadow" id="dp-shadow-l"><input type="checkbox" id="dp-shadow" checked={!!s.shadow}
            onChange={e => setS({ ...s, shadow: e.target.checked })}/> <b>Shadow</b> — work out every real order (symbols, prices, stop and target,
            trailing, exits) and fill it on live prices, but send <b>nothing</b> to the broker. For testing on a real account.</label>}
          {mode === "live" && !s.shadow && (() => { const a = (accs || []).find(x => x.id === acc);
            return a && !a.connected ? <p className="dp-warn" id="dp-live-note">This account is not signed in today: Brokers → {a.name} → Connect (its session ends every day — SEBI's daily sign-in).</p>
              : <p className="dp-warn" id="dp-live-note">Real orders on {a ? `${a.name} ${a.client_id}` : "this account"}: entries as limit orders, the stop loss and target placed at the broker as soon as an entry fills, the trailing stop moving that stop order. The broker accepts them only from the IP registered with it.</p>; })()}
        </div>
        <div className="dp-sec"><h4>Size</h4>
          <label className="fld inl">Name<Info label="About the name">Each Deploy is its own live copy of this quant (its own account, lots and orders) — deploy it as many times as you like. Empty = the quant's name (+ #2, #3 … for more copies).</Info>
            <input id="dp-name" maxLength={80} value={dname} placeholder={name || "The quant's name"} onChange={e => setDname(e.target.value)}/></label>
          <label className="fld inl">Lot multiplier<Info label="About the lot multiplier">Every leg's lots × this number. 1 = the quant's own lots.</Info>
            <input id="dp-lot" type="number" min={1} max={100} value={lot} onChange={e => setLot(Math.max(1, Math.min(100, +e.target.value || 1)))}/></label></div>
        <details className="dp-sec dp-adv" id="dp-adv"><summary><h4>Order settings</h4><small>used for real orders · Paper keeps them for later</small></summary>
          <div className="dp-grid">
            <label className="fld"><span className="dp-lab">Product<Info label="About the product">MIS = intraday (squared off by the broker before the close). NRML = can be held overnight; a positional quant needs NRML.</Info></span>
              {seg("product", [["MIS", "MIS"], ["NRML", "NRML"]], "dp-product")}</label>
            <Num id="dp-ebuf" label="Entry limit buffer" k="entry_buffer_pct" s={s} set={setS} step={0.1} min={0} max={10} unit="%" info="Brokers take only limit orders from algos: an entry is a limit at the last price + this % (a sell: −), so it fills like a market order but never far away."/>
            <Num id="dp-ecancel" label="Cancel unfilled entry after" k="entry_cancel_s" s={s} set={setS} min={5} max={600} unit="s" info="An entry still open after this many seconds is cancelled and tried again (below)."/>
            <Num id="dp-eretry" label="Entry retries" k="entry_retries" s={s} set={setS} min={0} max={10} unit="times" info="How many times a cancelled entry is placed again at the new last price."/>
            <Num id="dp-eevery" label="Retry every" k="entry_every_s" s={s} set={setS} min={1} max={60} unit="s"/>
            <Num id="dp-xbuf" label="Exit limit buffer" k="exit_buffer_pct" s={s} set={setS} step={0.1} min={0} max={10} unit="%" info="An exit is a limit at the last price − this % (a buy leg being sold), placed again until it fills."/>
            <Num id="dp-xretry" label="Exit retries" k="exit_retries" s={s} set={setS} min={0} max={20} unit="times"/>
            <Num id="dp-xevery" label="Exit retry every" k="exit_every_s" s={s} set={setS} min={1} max={60} unit="s"/>
            <Num id="dp-sll" label="Stop loss limit buffer" k="sll_buffer_pct" s={s} set={setS} step={0.1} min={0} max={10} unit="%" info="A stop loss at the broker is an SL-Limit order: it triggers at the stop and its limit is this % beyond it, so it fills in a fast move."/>
            <label className="fld"><span className="dp-lab">Stop loss and target<Info label="About where the stop loss sits">At the broker: placed as soon as the entry fills, so they work even if Lens is unreachable; Lens cancels the other one when one fills. Lens watches: nothing rests at the broker; Lens sends the exit itself when the level is reached.</Info></span>
              {seg("sl_at_broker", [[true, "At the broker"], [false, "Lens watches"]], "dp-slwhere")}</label>
            <label className="fld"><span className="dp-lab">Worked out from<Info label="About the price the levels use">Signal price = the price the quant decided at, as in the backtest. Traded price = the price the order actually filled at.</Info></span>
              {seg("sltp_basis", [["signal", "Signal price"], ["traded", "Traded price"]], "dp-basis")}</label>
            <label className="chk"><input type="checkbox" id="dp-margin" checked={s.margin_seq} onChange={e => setS({ ...s, margin_seq: e.target.checked })}/>Buy legs first (margin benefit)
              <Info label="About buy legs first">With buy and sell legs, the buys are placed first and the sells after they fill — the broker then asks for less margin.</Info></label>
            <label className="chk"><input type="checkbox" id="dp-sqoff" checked={s.squareoff_on_fail} onChange={e => setS({ ...s, squareoff_on_fail: e.target.checked })}/>Square off if any leg's entry fails
              <Info label="About squaring off on a failed entry">When one leg cannot be entered after its retries, the legs already filled are closed, so no half trade is left open.</Info></label>
            <Num id="dp-maxloss" label="Stop for the day after a loss of" k="day_max_loss" s={s} set={setS} min={0} unit="₹" info="Optional. Once the day's loss reaches this, the deployment closes what is open and takes no new trades today."/>
          </div></details>
        {err && <div className="err-box" role="alert" id="dp-err">{err}</div>}
      </div>
      <div className="modal-f"><button type="button" className="ghost" onClick={onClose}>Cancel</button>
        <button type="button" className="primary" id="dp-go" disabled={busy || (mode === "live" && !s.shadow && !((accs || []).find(x => x.id === acc) || {}).connected)} onClick={send}>{busy ? "Deploying…" : mode === "paper" ? "Deploy on Paper" : s.shadow ? "Deploy in Shadow" : "Deploy with real orders"}</button></div>
    </div></div>);
}

function Chip({ st }) { const [c, l] = STATUS[st] || ["", st]; return <span className={`chip ${c}`} data-status={st}>{l}</span>; }
// owner 2026-12-12: "show the proper status — Starting, Running, Paused, Stopped, market not started"
const PHASE = { starting: ["wait", "Starting"], waiting: ["", "Waiting for the market"], closed: ["", "Market closed"], holiday: ["", "Market closed today"],
  noprice: ["wait", "Waiting for prices"], running: ["run", "Running"], paused: ["wait", "Paused"], stopping: ["wait", "Stopping…"], stopped: ["", "Stopped"], error: ["bad", "Needs a look"] };
function PhaseChip({ d }) { const [c, l] = PHASE[d.phase] || STATUS[d.status] || ["", d.status]; return <span className={`chip ${c}`} data-status={d.status} data-phase={d.phase} title={d.phase_text || ""}>{d.phase === "starting" && <i className="dp-spin" aria-hidden="true"/>}{l}</span>; }

export function LivePage({ id, tab }) {
  return (<div className="dp" id="live-page">
    {id ? <RunPage id={id}/> : <>
      <div className="dp-tabs"><span className="seg" id="lv-tabs"><button type="button" className={tab !== "data" ? "on" : ""} onClick={() => go("/live")}>Deployments</button>
        <button type="button" className={tab === "data" ? "on" : ""} onClick={() => go("/live/data")}>Market data</button></span></div>
      {tab === "data" ? <LiveData/> : <Deployments/>}</>}
  </div>);
}

// the Live page's slicers (owner 2026-12-11: "filter the live by NSE / MCX, the client, the broker — search, multi-select")
const STATUS_ORDER = ["running", "paused", "stopping", "error", "stopped"];
const LIVE_SLICERS = [
  { key: "market", title: "Market", get: r => r.market, order: ["NSE", "MCX"] },
  { key: "broker", title: "Broker", get: r => r.broker, order: ["Paper", "Shoonya", "Flattrade"] },
  { key: "client", title: "Client", get: r => r.client, order: ["Paper"] },
  { key: "mode", title: "Mode", get: r => r.kind, order: ["Live", "Shadow", "Paper"] },
  { key: "status", title: "Status", get: r => r.status, order: STATUS_ORDER, label: v => v.charAt(0).toUpperCase() + v.slice(1) },
  { key: "idx", title: "Instrument", get: r => r.idx },
  { key: "quant", title: "Quant", get: r => r.quant_id ? `Q${r.quant_id} · ${r.name}` : r.name },
];

function Deployments() {
  const [d, setD] = useState(null), [err, setErr] = useState("");
  useEffect(() => {
    let off = false;
    const load = () => api("/api/live/deployments").then(x => { if (!off) { setD(x); setErr(""); } }).catch(e => { if (!off) setErr(e.message); });
    load(); const t = setInterval(load, 5000); return () => { off = true; clearInterval(t); };
  }, []);
  const all = d ? d.deployments || [] : null;
  const sl = useSlicers(all, LIVE_SLICERS, "live");                 // the shared slicer engine (slicer.jsx) — tiles and table follow it
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const rows = sl.rows;
  const on = rows.filter(r => ["running", "paused", "stopping"].includes(r.status));
  const day = on.reduce((a, r) => a + (r.pnl || 0), 0);
  return (<>
    {err && <div className="err-box" role="alert">{err}</div>}
    {all.length > 0 && <SlicerBar sl={sl} id="lv-slicers"/>}
    <div className="tiles" id="dp-tiles">
      <div className="tile"><span>Today's P&L</span><b className={day >= 0 ? "up" : "down"}>{inr(Math.round(day * 100) / 100)}</b><small>all running deployments</small></div>
      <div className="tile"><span>Running</span><b>{on.length}</b><small>of {d.max} at most</small></div>
      <div className="tile"><span>Open positions</span><b>{on.reduce((a, r) => a + (r.open || 0), 0)}</b><small>trades open now</small></div>
    </div>
    <div className="card"><div className="tw"><table className="t" id="dp-list">
      <thead><tr><th>Quant</th><th>Trades on</th><th>Status</th><th className="num">Lots ×</th><th className="num">Today's P&L</th><th className="num">Trades today</th><th>Last step</th><th/></tr></thead>
      <tbody>{rows.map(r => <tr key={r.id} data-dep={r.id} className="dp-row" onClick={() => go(`/live/${r.id}`)}>
        <td><b>{r.name}</b><small className="muted"> · Q{r.quant_id}</small></td>
        <td>{r.mode === "paper" ? <span className="chip run">Paper</span> : <span className="chip" title={r.acc_label || ""}>{r.shadow ? "Shadow · " : ""}{r.broker || "Account"} {r.client || r.account_id}</span>}
          <small className="muted"> · {r.market || ""}{r.idx ? ` ${r.idx}` : ""}</small></td>
        <td><PhaseChip d={r}/>{r.error && <small className="dp-e" title={r.error}> needs a look</small>}</td>
        <td className="num">{r.lot_mult}</td>
        <td className={`num ${(r.pnl || 0) >= 0 ? "up" : "down"}`}>{r.today ? inr(r.pnl) : "—"}</td>
        <td className="num">{r.today ? r.count : 0}{r.open ? <small> · {r.open} open</small> : null}</td>
        <td>{r.today && r.time ? `${r.time}` : "—"}</td>
        <td><button type="button" className="ghost sm" onClick={e => { e.stopPropagation(); go(`/live/${r.id}`); }}>Open</button></td></tr>)}
        {!rows.length && <tr><td colSpan={8} className="muted" id="dp-empty">{all.length ? "Nothing matches the filters — clear them above." : "Nothing deployed yet — open a quant's result and press Deploy."}</td></tr>}</tbody></table></div></div>
  </>);
}

function Term({ t, inds, ci }) {
  const side = o => o && "leg" in o ? `Case ${ci + 1} Leg ${o.leg} · ${(LEG_FT[o.field] || o.field).replace(" (1 / 0)", "")}` : opText(o, inds);
  return <span className="ck-t">{side(t.left)} <u>{UNARY.includes(t.op) ? "is" : cmp(t.op).toLowerCase()}</u> {UNARY.includes(t.op) ? (t.op === "is_true" ? "true" : "false") : side(t.right)}</span>;
}

const nfmt = v => v == null ? "–" : Math.abs(v) >= 1000 ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : (+v.toFixed(Math.abs(v) < 10 ? 3 : 2)).toString();
// the two sides' values on the latest minute, beside the tick / cross (owner 2026-12-11: "the respective data in the live board … indicator values live")
function Vals({ v, t }) {
  if (!v || !t) return null;
  const [l, r] = v, un = UNARY.includes(t.op);
  if (l == null && r == null) return null;
  const tm = o => o && ("clock" in o || "time" in o);
  const show = (x, o) => tm(o) && x != null ? `${String(Math.floor((x + (x >= 375 ? 540 : 555)) / 60)).padStart(2, "0")}:${String(Math.round(x + (x >= 375 ? 540 : 555)) % 60).padStart(2, "0")}` : nfmt(x);
  return <span className="ck-v" title="The values on the latest minute">{show(l, t.left)}{un ? "" : <> <i>vs</i> {show(r, t.right)}</>}</span>;
}

function Checklist({ strategy: s, checklist, open }) {
  const inds = s.indicators || [];
  if (!checklist.length) return <p className="muted" id="ck-none">The checklist appears with the first minute of the session.</p>;
  return <div className="ck" id="ck">{checklist.map((x, i) => {
    const c = ((s.cases || [])[x.case] || {})[x.side] || { terms: [], joins: [] };
    const n = x.terms.filter(v => v === true).length, all = x.all;
    const say = x.side === "entry" ? (open ? "A trade is open — a new entry waits until it closes" : all ? "All true — the entry is taken on this minute's close"
      : `${n} of ${x.terms.length} true — an entry when the whole condition is true`) : (!open ? "Read while a trade is open" : all ? "True — the trade closes" : "Not true yet — the trade stays open");
    return <div className={`ck-c ${all ? "met" : ""} ${x.terms.length > 8 ? "wide" : ""}`} key={i} data-side={x.side} data-case={x.case}>
      <div className="ck-h"><b>{(s.cases || []).length > 1 ? `Case ${x.case + 1} · ` : ""}{x.side === "entry" ? "Entry when" : "Exit when"}</b>
        <span className={`chip ${all ? "ok" : "bad"}`}>{all ? "Met" : "Not met"}</span><small>{say}</small></div>
      <div className="ck-rows">{x.terms.map((v, k) => <div key={k} className={`ck-row ${v === true ? "yes" : v === false ? "no" : "na"}`} data-ok={String(v)}>
          <i className="ck-ic">{v === true ? <Yes/> : v === false ? <No/> : "–"}</i>
          <em className="ck-j">{k > 0 ? (x.joins || [])[k - 1] || (c.joins || [])[k - 1] : ""}</em>
          {c.terms[k] ? <Term t={c.terms[k]} inds={inds} ci={x.case}/> : <span className="ck-t">Condition {k + 1}</span>}
          {v == null ? <small className="muted">read inside a trade</small> : <Vals v={(x.values || [])[k]} t={c.terms[k]}/>}</div>)}</div></div>;
  })}</div>;
}

const refTxt = r => { const m = /'opt', '(\d{4}-\d{2}-\d{2})', ([\d.]+), '(CE|PE)'/.exec(r || ""); if (m) return `${new Date(m[1]).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })} ${+m[2]} ${m[3]}`;
  const f = /'fut', \d+, '(\d{4}-\d{2}-\d{2})'/.exec(r || ""); return f ? `Future ${new Date(f[1]).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}` : r; };
function evText(k, d) {
  const e = (d && d.e) || [];
  if (k === "paper_in") return `Trade ${e[1] || "carried"} · Leg ${e[2] + 1}: ${e[5]} ${e[6]} × ${refTxt(e[4])} at ₹${px(e[7])}`;
  if (k === "paper_out") return `Trade ${e[1] || "carried"} · Leg ${e[2] + 1}: closed at ₹${px(e[4])} — ${e[5]}${d && d.tick ? " (on the tick)" : ""}`;
  if (k === "tick") return d && d.kind === 1 ? `Trade ${d.tno || "carried"} · Leg ${d.k + 1}: trailing stop moved to ₹${px(d.sl)}` : null;
  if (k === "paper_fix") return `Trade ${e[1] || "carried"} · Leg ${e[2] + 1}: filled at ₹${px(e[0] === "in" ? e[7] : e[4])} — the minute's open (an order made by the clock fills there)`;
  return { deployed: `Deployed${d && d.lot_mult > 1 ? ` · ${d.lot_mult}× lots` : ""}`, pause: "Paused — no new trades today; an open trade is still managed",
    resume: "Resumed — new trades from the next trading day", stop: "Stopped" }[k] || k;
}

const ORDER_WORD = { placed: "Placed", order: "Broker update", cancel: "Cancel sent", modify: "Stop moved", entry: "Entry done", exit: "Exit done",
  alert: "Alert", fill: "Stop / target filled", test: "Test" };
function orderText(o) {
  const x = o.detail || {};
  if (o.kind === "placed") return `${x.side === "B" ? "Buy" : "Sell"} ${x.qty} ${x.tsym} · ${x.kind}${x.trigger ? ` trigger ₹${px(x.trigger)}` : ""} ₹${px(x.price)}`;
  if (o.kind === "order") return `${x.status}${x.filled ? ` · filled ${x.filled}${x.avg ? ` at ₹${px(x.avg)}` : ""}` : ""}${x.reason ? ` — ${x.reason}` : ""}`;
  if (o.kind === "modify") return `trigger ₹${px(x.trigger)} · limit ₹${px(x.price)}`;
  if (o.kind === "entry") return `${x.filled} of ${x.qty} filled${x.avg ? ` at ₹${px(x.avg)}` : ""}${x.why ? ` — ${x.why}` : ""}`;
  if (o.kind === "exit") return `${x.closed} closed${x.avg ? ` at ₹${px(x.avg)}` : ""} — ${x.why}${x.left ? ` (${x.left} still open)` : ""}`;
  if (o.kind === "fill") return `${x.which === "sl" ? "Stop loss" : "Target"} filled ${x.qty} at ₹${px(x.avg)}`;
  return x.text || x.why || "";
}

function RunPage({ id }) {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [ask, setAsk] = useState(null), [busy, setBusy] = useState(false);
  const load = () => api(`/api/live/deployments/${id}`).then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t); }, [id]);
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const act = async a => { setBusy(true); try { await api(`/api/live/deployments/${id}`, { method: "POST", json: { action: a } }); setAsk(null); if (a === "delete") go("/live"); else await load(); } catch (e) { setErr(e.message); } finally { setBusy(false); } };
  const trades = d.trades || [], open = trades.filter(t => t.open), legsOpen = open.flatMap(t => t.legs.filter(l => l.exit == null).map(l => ({ ...l, no: t.no })));
  const on = ["running", "paused"].includes(d.status);
  const ASK = { stop: ["Stop this deployment?", open.length ? "The open trade is closed at the last price now, and no new trades are taken." : "It takes no new trades from now.", "Stop"],
    pause: ["Pause this deployment?", "No new trades today. A trade that is open now is still managed to its exit. After you resume, new trades start from the next trading day.", "Pause"],
    delete: ["Delete this deployment?", "Its log and today's trades are removed. The quant itself stays.", "Delete"] };
  return (<>
    <div className="card c-pad dp-head">
      <div className="c-h"><button type="button" className="ghost sm" onClick={() => go("/live")} aria-label="Back to Live">‹</button>
        <h3>{d.name}</h3><span className="chip" title="The quant's id">Q{d.quant_id}</span>{d.mode === "paper" ? <span className="chip run">Paper</span> : (d.settings || {}).shadow ? <span className="chip wait" title="Every order worked out, nothing sent">Shadow</span> : <span className="chip">Live</span>}<PhaseChip d={d}/>
        <span className="dp-acts">
          <button type="button" className="ghost sm" id="dp-quant" onClick={() => go(`/quants/${d.quant_id}`)}>The quant</button>
          {d.status === "running" && <button type="button" className="ghost sm" id="dp-pause" disabled={busy} onClick={() => setAsk("pause")}>Pause</button>}
          {d.status === "paused" && <button type="button" className="ghost sm" id="dp-resume" disabled={busy} onClick={() => act("resume")}>Resume</button>}
          {on && <button type="button" className="ghost sm dp-stop" id="dp-stop" disabled={busy} onClick={() => setAsk("stop")}>Stop</button>}
          {["stopped", "error"].includes(d.status) && <button type="button" className="primary sm" id="dp-start" disabled={busy} onClick={() => act("start")}>Start again</button>}
          {["stopped", "error"].includes(d.status) && <button type="button" className="ghost sm" id="dp-del" disabled={busy} onClick={() => setAsk("delete")}>Delete</button>}</span></div>
      {d.phase_text && <div className={`dp-phase ph-${d.phase}`} id="dp-phase">{d.phase === "starting" && <i className="dp-spin" aria-hidden="true"/>}{d.phase_text}</div>}
      <small className="muted">{d.mode === "paper" ? "Paper: entries, exits and adjustments on each minute's close, stop loss / target / trailing stop on every tick of the live market — nothing goes to a broker."
          : `Live on ${d.account ? `${d.account.broker} ${d.account.client_id}` : "the broker"}: real orders — entries as limits, the stop loss and target at the broker as soon as an entry fills, the trailing stop moving that stop.`}
        {d.held && d.status !== "stopped" ? " Paused for today: no new trades until the next trading day." : ""}</small>
    </div>
    {(err || d.error) && <div className={d.stale && !err ? "note-box" : "err-box"} role="alert" id="dp-error">{err || d.error}</div>}
    {d.day_stop && <div className="note-box" id="dp-daystop">{d.day_stop}</div>}
    {(d.alerts || []).length > 0 && <div className="err-box" id="dp-alerts">{d.alerts.slice(-5).map((a, i) => <div key={i}>{a}</div>)}</div>}
    {d.today && d.prices && <div className="dp-strip" id="dp-strip">
      <span><small>Index</small><b>{d.prices.spot != null ? nfmt(d.prices.spot) : "–"}</b></span>
      <span><small>Future</small><b>{d.prices.fut != null ? nfmt(d.prices.fut) : "–"}</b></span>
      <span title="The vendor whose prices Lens uses; the other one takes over by itself when it goes quiet"><small>Prices from</small><b>{d.prices.primary === "dhan" ? "Dhan" : "Fyers"}</b>
        <em>{Object.entries(d.prices.feeds || {}).map(([v, st]) => <i key={v} className={`dp-dot ${st === "connected" ? "on" : "off"}`} title={`${v}: ${st || "off"}`}>{v === "fyers" ? "F" : "D"}</i>)}</em></span>
      <span title="Stop loss, target and trailing stop are checked on every tick"><small>Stops watched on ticks</small><b>{d.watched || 0} {d.watched === 1 ? "leg" : "legs"}</b></span>
      {(d.unwatched || []).length > 0 && <span className="warn" title="These contracts are not streamed: their stops are checked at the minute's close only"><small>Not streamed</small><b>{d.unwatched.join(", ")}</b></span>}
    </div>}
    <div className="tiles" id="dp-run-tiles">
      <div className="tile" id="dp-pnl"><span>Today's P&L</span><b className={(d.pnl || 0) >= 0 ? "up" : "down"}>{d.today ? inr(d.pnl) : "—"}</b>
        <small>{d.today ? `booked ${inr(d.realized)} · open ${inr(d.mtm)}` : "no step today yet"}</small></div>
      <div className="tile"><span>Trades today</span><b>{d.today ? d.count : 0}</b><small>{open.length ? `${open.length} open now` : "none open"}</small></div>
      <div className="tile"><span>Lots</span><b>{d.lot_mult}×</b><small>the quant's lots × {d.lot_mult}</small></div>
      <div className="tile"><span>Last step</span><b className="dt">{d.today && d.time ? d.time : "—"}</b><small>{d.at ? `at ${tm(d.at)}` : "waiting for the session"}{d.stored_to ? ` · history to ${d.stored_to}` : ""}</small></div>
    </div>
    <div className="card c-pad"><div className="c-h"><h3>Conditions now</h3><Info label="About the checklist">Each condition of the quant, worked out on the latest minute: green = true, red = false. Entry when all of them (with their AND / OR) are true; Exit when likewise while a trade is open.</Info></div>
      <Checklist strategy={d.strategy || {}} checklist={d.today ? d.checklist : []} open={open.length > 0}/></div>
    <div className="card c-pad" id="dp-open"><div className="c-h"><h3>Open positions</h3></div>
      {legsOpen.length ? <div className="tw"><table className="t"><thead><tr><th>Trade</th><th>Instrument</th><th>Side</th><th className="num">Qty</th><th className="num">Entry</th><th>Since</th><th className="num">Last price</th>
        <th className="num" title="Checked on every tick; a trailing stop moves up (a sold leg: down) and never back">Stop now</th><th className="num">Target</th><th className="num">Open P&L</th></tr></thead>
        <tbody>{legsOpen.map((l, i) => <tr key={i}><td>{l.no ? l.no : <span title="Held overnight from an earlier day">carried</span>} · Leg {l.leg + 1}</td><td><b>{l.instrument}</b></td><td>{l.action}</td><td className="num">{l.qty}</td><td className="num">{px(l.entry)}</td>
          <td>{l.entry_time}</td><td className="num">{px(l.ltp)}</td><td className="num">{l.sl != null ? px(l.sl) : "–"}{l.trails ? <small className="muted"> · trailed {l.trails}×</small> : null}</td>
          <td className="num">{l.tp != null ? px(l.tp) : "–"}</td><td className={`num ${(l.mtm || 0) >= 0 ? "up" : "down"}`}>{inr(l.mtm)}</td></tr>)}</tbody></table></div>
        : <p className="muted">Nothing open.</p>}</div>
    <LiveHistory id={id} d={d}/>
    {d.mode === "live" && <div className="card c-pad" id="dp-orders"><div className="c-h"><h3>Orders at the broker</h3></div>
      {(d.orders || []).length ? <div className="tw" style={{ maxHeight: 320 }}><table className="t"><thead><tr><th>Time</th><th>What</th><th>Order</th><th>Details</th></tr></thead>
        <tbody>{d.orders.map(o => <tr key={o.id} data-kind={o.kind}><td>{tm(o.at)}</td><td>{ORDER_WORD[o.kind] || o.kind}</td><td className="mono">{o.oid || ""}</td>
          <td>{orderText(o)}</td></tr>)}</tbody></table></div> : <p className="muted">No orders yet.</p>}</div>}
    <div className="card c-pad" id="dp-log"><div className="c-h"><h3>Log</h3></div>
      <div className="dp-ev">{(d.events || []).filter(e => evText(e.kind, e.detail) != null).slice(0, 100).map(e => <div key={e.id} className="dp-evr" data-kind={e.kind}><small>{new Date(e.at).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" })}</small>
        <span>{evText(e.kind, e.detail)}</span></div>)}{!(d.events || []).length && <p className="muted">Nothing yet.</p>}</div></div>
    {ask && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setAsk(null)}><div className="modal" role="dialog" aria-label={ASK[ask][0]} id="dp-ask">
      <div className="modal-h"><h3>{ASK[ask][0]}</h3><button type="button" className="x" onClick={() => setAsk(null)} aria-label="Close">×</button></div>
      <div className="modal-b"><p>{ASK[ask][1]}</p></div>
      <div className="modal-f"><button type="button" className="ghost" onClick={() => setAsk(null)}>Cancel</button>
        <button type="button" className="primary" id="dp-ask-ok" disabled={busy} onClick={() => act(ask)}>{ASK[ask][2]}</button></div></div></div>}
  </>);
}


// ── every trade of a deployment, every day (owner 2026-12-12: "enough details about the live trade … a live chart for each transaction … the
// overall P&L chart + drawdown chart", from the Qubit screenshots): the curve and drawdown of the closed trades, the transactions with their
// legs (instrument, quantity, entry / exit price, side, time, status, profit, cumulative), a leg's Entry · Stop loss · Target · Exit orders,
// and a trade's profit minute by minute
const STAT = { complete: ["run", "executed"], open: ["wait", "open"], rejected: ["bad", "rejected"], cancelled: ["", "cancelled"], placed: ["wait", "placed"] };
const ROLE = { entry: "Entry", stop: "Stop loss", target: "Target", exit: "Exit" };
const hhmmss = t => t ? new Date(t).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const dayTxt = d => d ? new Date(d).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "";
const side = a => a === "B" || a === "buy" ? <span className="dp-side b">BUY</span> : <span className="dp-side s">SELL</span>;
function legSide(L, entry) { const buy = (L.action || "buy") === "buy"; return side(entry ? (buy ? "B" : "S") : (buy ? "S" : "B")); }
function legStatus(L, which) {
  if (which === "in") { const o = L.orders.filter(x => x.role === "entry"); if (!o.length) return null; const last = o[o.length - 1];
    return o.some(x => x.filled) ? STAT.complete : STAT[last.status] || STAT.placed; }
  if (L.by_hand) return ["", "closed at broker"];
  const o = L.orders.filter(x => x.role !== "entry" && x.filled); return o.length ? STAT.complete : null;
}
function Pill({ st }) { return st ? <span className={`chip ${st[0]} dp-st`}>{st[1]}</span> : null; }

export function LiveHistory({ id, d }) {
  const [h, setH] = useState(null), [err, setErr] = useState(""), [open, setOpen] = useState({}), [leg, setLeg] = useState(null), [chart, setChart] = useState(null);
  const [n, setN] = useState(10);
  useEffect(() => {
    let off = false;
    const load = () => api(`/api/live/deployments/${id}/trades`).then(x => { if (!off) { setH(x); setErr(""); } }).catch(e => { if (!off) setErr(e.message); });
    load(); const t = setInterval(load, 15000); return () => { off = true; clearInterval(t); };
  }, [id]);
  const live = d.mode === "live" && !(d.settings || {}).shadow, product = ((d.settings || {}).product || "NRML").toUpperCase();
  if (!h) return <div className="card c-pad" id="dp-trades"><div className="c-h"><h3>Transactions</h3></div><p className="muted">{err || "Loading…"}</p></div>;
  const T = h.trades || [], S = h.summary || {};
  const openChart = async t => { setChart({ t, path: null, err: "" });
    try { setChart({ t, path: await api(`/api/live/deployments/${id}/chart?day=${t.day}&no=${t.no}`), err: "" }); } catch (e) { setChart({ t, path: null, err: e.message }); } };
  return (<>
    <div className="tiles" id="dp-all-tiles">
      <div className="tile" id="dp-all-pnl"><span>Completed transactions P&L</span><b className={(S.pnl || 0) >= 0 ? "up" : "down"}>{inr(S.pnl || 0)}</b><small>{S.closed || 0} closed · {S.won || 0} won · {S.lost || 0} lost</small></div>
      <div className="tile"><span>Run type</span><b className="dt">{d.mode === "paper" ? "Paper" : (d.settings || {}).shadow ? "Shadow" : "Live"}</b><small>{d.account ? `${d.account.broker} ${d.account.client_id}` : d.mode === "paper" ? "no broker" : ""}</small></div>
      <div className="tile"><span>Worst fall</span><b className="down">{inr(S.max_dd || 0)}</b><small>from its best, closed trades</small></div>
      <div className="tile"><span>Status</span><b className="dt">{(PHASE[d.phase] || [])[1] || d.status}</b><small>{d.phase_text || ""}</small></div>
    </div>
    {(h.equity || []).length > 0 && <div className="card c-pad" id="dp-curve"><div className="c-h"><h3>Profit and loss</h3><Info label="About the curve">The completed transactions' profit added up, day by day, since this deployment started. Open trades are not in it until they close.</Info></div>
      <EquityChart series={h.equity}/><DrawdownChart drawdown={h.drawdown} daily={h.daily}/></div>}
    <div className="card c-pad" id="dp-trades"><div className="c-h"><h3>Transactions</h3><span className="chip">{T.length}</span>
      <span className="muted small" style={{ marginLeft: "auto" }}>Show <select value={n} onChange={e => setN(+e.target.value)} id="dp-tn">{[10, 25, 50, 200].map(x => <option key={x} value={x}>{x}</option>)}</select></span></div>
      {T.length ? <div className="tw"><table className="t dp-tx" id="dp-tx"><thead><tr><th/><th>T.Id</th><th>Instrument</th><th>Entry</th><th>Exit</th><th className="num">Profit</th><th className="num">Cumulative</th><th>Chart</th></tr></thead>
        <tbody>{T.slice(0, n).map(t => { const k = `${t.day}:${t.no}`, ex = !!open[k]; return (<React.Fragment key={k}>
          <tr className="dp-txr" data-t={k} onClick={() => setOpen({ ...open, [k]: !ex })}>
            <td><button type="button" className="dp-x" aria-expanded={ex} aria-label={ex ? "Fold" : "Show the legs"}>{ex ? "▾" : "▸"}</button></td>
            <td>{t.no}<small className="muted"> · {dayTxt(t.day)}</small></td>
            <td><b>{(t.legs[0] || {}).instrument}</b>{t.legs.length > 1 ? <small className="muted"> + {t.legs.length - 1} leg{t.legs.length > 2 ? "s" : ""}</small> : null}</td>
            <td>{dayTxt(t.day)} {t.entry_time || ""}</td><td>{t.open ? <span className="chip run">open</span> : `${dayTxt(t.day)} ${t.exit_time || ""}`}</td>
            <td className={`num ${(t.pnl || 0) >= 0 ? "up" : "down"}`}>{t.pnl != null ? inr(t.pnl) : "–"}</td>
            <td className={`num ${(t.cum || 0) >= 0 ? "up" : "down"}`}>{t.cum != null ? inr(t.cum) : "–"}</td>
            <td><button type="button" className="ghost sm" onClick={e => { e.stopPropagation(); openChart(t); }} id={`dp-chart-${k}`}>Chart</button></td></tr>
          {ex && t.legs.map(L => { const si = L.traded_in || L.signal_in, so = L.traded_out || L.signal_out; return (
            <tr key={`${k}:${L.k}`} className="dp-legr" data-leg={`${k}:${L.k}`} onClick={() => setLeg({ t, L })} title="The leg's orders">
              <td/><td><small className="muted">Leg {L.k + 1}</small></td>
              <td><b>{L.instrument}</b><small className="muted"> · {(L.traded_in || {}).qty || L.qty} qty</small></td>
              <td><b>{si ? px(si.price) : "–"}</b> {legSide(L, true)} <small className="muted">{(L.signal_in || {}).time || ""}</small> <Pill st={legStatus(L, "in")}/></td>
              <td>{so ? <><b>{px(so.price)}</b> {legSide(L, false)} <small className="muted">{(L.signal_out || {}).time || ""}</small> <Pill st={legStatus(L, "out")}/></> : L.by_hand ? <Pill st={["", "closed at broker"]}/> : <span className="chip run">open</span>}</td>
              <td className={`num ${(L.pnl || 0) >= 0 ? "up" : "down"}`}>{L.pnl != null ? inr(L.pnl) : "–"}</td><td/><td/></tr>); })}
        </React.Fragment>); })}</tbody></table></div>
        : <p className="muted">No transactions yet.</p>}
      {T.length > n && <small className="muted">Showing {n} of {T.length}</small>}</div>
    {leg && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setLeg(null)}><div className="modal dp-legm" role="dialog" aria-label="The leg's orders" id="dp-leg">
      <div className="modal-h"><h3>{leg.L.instrument}<small className="muted"> · Qty {(leg.L.traded_in || {}).qty || leg.L.qty} · P/L <span className={(leg.L.pnl || 0) >= 0 ? "up" : "down"}>{leg.L.pnl != null ? inr(leg.L.pnl) : "–"}</span></small></h3>
        <button type="button" className="x" onClick={() => setLeg(null)} aria-label="Close">×</button></div>
      <div className="modal-b"><div className="dp-cards">{live ? ["entry", "stop", "target", "exit"].flatMap(role => leg.L.orders.filter(o => o.role === role).map(o => (
        <div className="dp-oc" key={o.id} data-role={role}><div className="dp-oh"><b>{ROLE[role]}</b> {side(o.side)} <Pill st={STAT[o.status] || STAT.placed}/></div>
          <small className="muted">ID {o.id}</small>
          <dl>
            <dt>Lens signal</dt><dd>{role === "entry" && leg.L.signal_in ? `${px(leg.L.signal_in.price)} · ${leg.L.signal_in.time}` : role !== "entry" && leg.L.signal_out ? `${px(leg.L.signal_out.price)} · ${leg.L.signal_out.time}` : "—"}</dd>
            <dt>Placed</dt><dd>{hhmmss(o.placed_at)}</dd>
            {o.status === "complete" && <><dt>Executed</dt><dd>{hhmmss(o.done_at)}</dd><dt>Traded price</dt><dd><b>{px(o.avg)}</b></dd></>}
            {o.cancelled_at && <><dt>Cancelled</dt><dd>{hhmmss(o.cancelled_at)}</dd></>}
            <dt>Product</dt><dd>{product === "MIS" ? "INTRADAY" : "NORMAL"}</dd>
            <dt>Order type</dt><dd>{o.type === "SL-LMT" ? "SL L" : o.type === "LMT" ? "LIMIT" : o.type}{o.trigger ? ` · trigger ${px(o.trigger)}` : ""}{o.price ? ` · limit ${px(o.price)}` : ""}</dd>
            <dt>Quantity</dt><dd>{o.qty}</dd><dt>Traded quantity</dt><dd>{o.filled || 0}</dd>
            {o.moves > 0 && <><dt>Trailed</dt><dd>moved {o.moves}×</dd></>}
            {(o.reason || o.status === "cancelled") && <><dt>{o.status === "cancelled" ? "Cancelled because" : "Broker's note"}</dt><dd>{o.reason || (role === "stop" || role === "target"
              ? (leg.L.signal_out ? `${leg.L.signal_out.reason || "The exit"} — the ${role === "stop" ? "stop-loss" : "target"} order was cancelled` : "Cancelled with the exit")
              : "Not filled in time — Lens cancelled it")}</dd></>}
          </dl></div>))) : [["Entry", leg.L.signal_in, true], ["Exit", leg.L.signal_out, false]].map(([nm, sg, en]) => <div className="dp-oc" key={nm}>
            <div className="dp-oh"><b>{nm}</b> {legSide(leg.L, en)}</div>
            <dl><dt>Lens signal</dt><dd>{sg ? `${px(sg.price)} · ${sg.time}` : "—"}</dd>{!en && sg && sg.reason && <><dt>Why</dt><dd>{sg.reason}</dd></>}<dt>Quantity</dt><dd>{leg.L.qty}</dd></dl>
            <small className="muted">{d.mode === "paper" ? "Paper: filled at the engine's price, nothing sent to a broker." : "Shadow: worked out, nothing sent."}</small></div>)}
          {leg.L.by_hand && <div className="dp-oc"><div className="dp-oh"><b>Closed at the broker</b></div><small>Closed outside Lens (by hand). Lens cancelled its resting stop / target and sent no exit.</small></div>}
        </div></div></div></div>}
    {chart && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setChart(null)}><div className="modal wide" role="dialog" aria-label="The trade's chart" id="dp-chartm">
      <div className="modal-h"><h3>Trade {chart.t.no} · {dayTxt(chart.t.day)}<small className="muted"> · {chart.t.legs.map(L => L.instrument).join(" + ")}</small></h3>
        <button type="button" className="x" onClick={() => setChart(null)} aria-label="Close">×</button></div>
      <div className="modal-b">{chart.path ? <TradeChart path={chart.path}/> : chart.err ? <div className="err-box">{chart.err}</div> : <p className="muted">Loading the minutes…</p>}</div></div></div>}
  </>);
}
