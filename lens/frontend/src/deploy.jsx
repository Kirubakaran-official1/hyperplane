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
  const [s, setS] = useState({ ...DEFAULTS }), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { api("/api/brokers").then(d => setAccs((d.accounts || []).filter(a => a.role === "orders"))).catch(() => setAccs([])); }, []);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  const send = async () => {
    setBusy(true); setErr("");
    try {
      const r = await api("/api/live/deployments", { method: "POST", json: { quant_id: quant, mode, account_id: mode === "live" ? acc : null, lot_mult: lot, settings: s } });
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
              <small>{a.connected ? (a.label || "Real orders on this account") : "Not signed in — Brokers → Connect first"}</small></button>)}
            {accs && !accs.length && <div className="dp-opt off"><b>A broker account</b><small>Add Flattrade or Shoonya on the Brokers page for real orders.</small></div>}
          </div>
          {mode === "live" && <label className="chk dp-shadow" id="dp-shadow-l"><input type="checkbox" id="dp-shadow" checked={!!s.shadow}
            onChange={e => setS({ ...s, shadow: e.target.checked })}/> <b>Shadow</b> — work out every real order (symbols, prices, stop and target,
            trailing, exits) and fill it on live prices, but send <b>nothing</b> to the broker. For testing on a real account.</label>}
          {mode === "live" && !s.shadow && (() => { const a = (accs || []).find(x => x.id === acc);
            return a && !a.connected ? <p className="dp-warn" id="dp-live-note">Sign this account in first: Brokers → {a.name} → Connect. Lens then keeps it signed in.</p>
              : <p className="dp-warn" id="dp-live-note">Real orders on {a ? `${a.name} ${a.client_id}` : "this account"}: entries as limit orders, the stop loss and target placed at the broker as soon as an entry fills, the trailing stop moving that stop order. The broker accepts them only from the IP registered with it.</p>; })()}
        </div>
        <div className="dp-sec"><h4>Size</h4>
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
        <td><Chip st={r.status}/>{r.error && <small className="dp-e" title={r.error}> needs a look</small>}</td>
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
        <h3>{d.name}</h3><span className="chip" title="The quant's id">Q{d.quant_id}</span>{d.mode === "paper" ? <span className="chip run">Paper</span> : (d.settings || {}).shadow ? <span className="chip wait" title="Every order worked out, nothing sent">Shadow</span> : <span className="chip">Live</span>}<Chip st={d.status}/>
        <span className="dp-acts">
          <button type="button" className="ghost sm" id="dp-quant" onClick={() => go(`/quants/${d.quant_id}`)}>The quant</button>
          {d.status === "running" && <button type="button" className="ghost sm" id="dp-pause" disabled={busy} onClick={() => setAsk("pause")}>Pause</button>}
          {d.status === "paused" && <button type="button" className="ghost sm" id="dp-resume" disabled={busy} onClick={() => act("resume")}>Resume</button>}
          {on && <button type="button" className="ghost sm dp-stop" id="dp-stop" disabled={busy} onClick={() => setAsk("stop")}>Stop</button>}
          {["stopped", "error"].includes(d.status) && <button type="button" className="ghost sm" id="dp-del" disabled={busy} onClick={() => setAsk("delete")}>Delete</button>}</span></div>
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
    {d.mode === "live" && <div className="card c-pad" id="dp-orders"><div className="c-h"><h3>Orders at the broker</h3></div>
      {(d.orders || []).length ? <div className="tw" style={{ maxHeight: 320 }}><table className="t"><thead><tr><th>Time</th><th>What</th><th>Order</th><th>Details</th></tr></thead>
        <tbody>{d.orders.map(o => <tr key={o.id} data-kind={o.kind}><td>{tm(o.at)}</td><td>{ORDER_WORD[o.kind] || o.kind}</td><td className="mono">{o.oid || ""}</td>
          <td>{orderText(o)}</td></tr>)}</tbody></table></div> : <p className="muted">No orders yet.</p>}</div>}
    <div className="card c-pad" id="dp-trades"><div className="c-h"><h3>Today's trades</h3></div>
      {d.today && trades.length ? <div className="tw"><table className="t"><thead><tr><th>Trade</th><th>Leg</th><th>Instrument</th><th>Side</th><th className="num">Qty</th><th>Entry</th><th className="num">Price</th><th>Exit</th><th className="num">Price</th><th>Why</th><th className="num">P&L</th></tr></thead>
        <tbody>{trades.map(t => t.legs.map((l, i) => <tr key={`${t.no}-${i}`}><td>{i === 0 ? t.no : ""}</td><td>{l.leg + 1}</td><td>{l.instrument}</td><td>{l.action}</td><td className="num">{l.qty}</td>
          <td>{l.entry_time}</td><td className="num">{px(l.entry)}</td><td>{l.exit_time || <span className="chip run">open</span>}</td><td className="num">{l.exit != null ? px(l.exit) : px(l.ltp)}</td>
          <td><small>{l.reason || ""}</small></td><td className={`num ${((l.pnl ?? l.mtm) || 0) >= 0 ? "up" : "down"}`}>{inr(l.pnl ?? l.mtm)}</td></tr>))}</tbody></table></div>
        : <p className="muted">No trades today yet.</p>}</div>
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
