// Lens Live deployments (2026-12-11, owner: "a Deploy button like Qubit's … paper or live as an option … the live run page with the
// conditions coloured, matched or not, not a list of indicator values"). DeployDialog = the result page's pop-up (Paper or a broker account,
// lot multiplier, Qubit-style order settings); Deployments = the Live list; RunPage = one deployment today: P&L, the checklist (each Entry /
// Exit term green = true now, red = false), open positions, today's trades and the log. Paper fills at the backtest's own prices.
import { LivePortfolios } from "./livepf.jsx";
import { SlicerBar, useSlicers } from "./slicer.jsx";
import { SwapBroker } from "./swapbroker.jsx";
import React, { useEffect, useState } from "react";
import { api, inr, Info } from "./ui.jsx";
import { go, VNAME } from "./app.jsx";
import { CHOICE_L, DAILY, EXP_TXT, exprOf, KINDS, LEG_FT, OPS, OUTS, SIGN, STRIKE_TXT, TF, UNARY, isDelta, opText } from "./builder.jsx";
import { LiveData } from "./live.jsx";
import { NotifyToggle } from "./inbox.jsx";
import { DrawdownChart, EquityChart, TradeChart } from "./charts.jsx";
import { QuantDetails } from "./details.jsx";

// owner 2026-12-11 ("keep this as the default") — the same defaults as the server's (paper.SETTINGS)
const DEFAULTS = { product: "NRML", entry_buffer_pct: 1, entry_cancel_s: 120, entry_retries: 3, entry_every_s: 3, exit_buffer_pct: 2, exit_retries: 5,
  exit_every_s: 3, sll_buffer_pct: 0, sl_at_broker: true, sltp_basis: "traded", margin_seq: true, squareoff_on_fail: true, day_max_loss: null, shadow: false, entry_at: "59" };   // (:59 the default, owner 2026-12-21)
const STATUS = { running: ["run", "Running"], paused: ["wait", "Paused"], stopping: ["wait", "Stopping…"], stopped: ["", "Stopped"], error: ["bad", "Error"] };
const cmp = op => (OPS.find(o => o[0] === op) || [0, op])[1];
const tm = s => s ? new Date(s).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const px = v => v == null ? "—" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: Math.abs(v) < 2 ? 6 : 2 });   // (a coin of a few cents)
const Yes = () => <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>;
const No = () => <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>;

function Num({ id, label, k, s, set, step = 1, min, max, unit, info }) {
  return <label className="fld dp-num"><span className="dp-lab">{label}{info && <Info label={`About ${label}`}>{info}</Info>}</span>
    <span className="dp-in"><input id={id} type="number" step={step} min={min} max={max} value={s[k] ?? ""} onChange={e => set({ ...s, [k]: e.target.value === "" ? null : +e.target.value })}/>{unit && <em>{unit}</em>}</span></label>;
}

// edit (2026-12-21) = a live quant (its deployment row): the same form filled with its own settings, saved as its next version; pfEdit = {lid, name, n}:
// a live portfolio's order settings for all its quants (each a new version) — Where / Size are not shown then
export function DeployDialog({ quant, name, idx, positional, onClose, edit, pfEdit, onDone }) {
  const dx = isDelta(idx);                                                // a Delta Exchange quant trades in a Delta Exchange account, every other one never there
  const [accs, setAccs] = useState(null), [mode, setMode] = useState(edit ? edit.mode : "paper"), [acc, setAcc] = useState(edit ? edit.account_id : null), [lot, setLot] = useState(edit ? edit.lot_mult : 1);
  const [s, setS] = useState({ ...DEFAULTS, ...((edit && edit.settings) || {}) }), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [dname, setDname] = useState(edit ? edit.name : "");
  const [note, setNote] = useState("");
  useEffect(() => { api("/api/brokers").then(d => setAccs((d.accounts || []).filter(a => a.role === "orders" && (!idx || (a.broker === "delta") === dx)))).catch(() => setAccs([])); }, []);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  const send = async () => {
    setBusy(true); setErr("");
    if (edit || pfEdit) {
      if (!edit || edit.mode !== "live" || s.shadow ? false : !window.confirm(`Save these settings for ${edit.name}? It sends REAL orders on its account when you start it.`)) { setBusy(false); return; }
      try {
        const r = edit ? await api(`/api/live/deployments/${edit.id}/edit`, { method: "POST", json: { name: dname.trim() || edit.name, mode, account_id: mode === "live" ? acc : null, lot_mult: lot, settings: s, note: note.trim() } })
          : await api(`/api/live/portfolios/${pfEdit.lid}/settings`, { method: "POST", json: { settings: s, note: note.trim() } });
        onDone && onDone(r);
      } catch (e) { setErr(e.message); setBusy(false); }
      return;
    }
    try {
      const r = await api("/api/live/deployments", { method: "POST", json: { quant_id: quant, name: dname.trim() || null, mode, account_id: mode === "live" ? acc : null, lot_mult: lot, settings: s } });
      go(`/live/${r.id}`);
    } catch (e) { setErr(e.message); setBusy(false); }
  };
  const seg = (k, opts, id) => <span className="seg sm" id={id}>{opts.map(([v, l]) => <button key={String(v)} type="button" className={s[k] === v ? "on" : ""} onClick={() => setS({ ...s, [k]: v })}>{l}</button>)}</span>;
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal dp-modal" role="dialog" aria-label="Deploy" id="dp-modal">
      <div className="modal-h"><h3>{edit ? <>Edit trading settings · L{edit.id} <small className="muted">version {edit.version} → {edit.version + 1}</small></>
        : pfEdit ? <>Order settings for every quant of {pfEdit.name}</> : <>Deploy {name}</>}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">
        {pfEdit && <p className="muted" id="dp-pf-note">The order settings below go to all {pfEdit.n} quants of this live portfolio — each saves a new version (a quant
          already holding them is left as it is). Lots, account and mode stay each quant's own (Edit on a quant).</p>}
        {!pfEdit && <div className="dp-sec"><h4>Where it trades</h4>
          <div className="dp-where">
            <button type="button" id="dp-paper" className={`dp-opt ${mode === "paper" ? "on" : ""}`} onClick={() => setMode("paper")}>
              <b>Paper</b><small>Follows the live market and takes every decision, without sending anything to a broker.</small></button>
            {(accs || []).map(a => <button key={a.id} type="button" className={`dp-opt ${mode === "live" && acc === a.id ? "on" : ""}`} data-acc={a.id}
              onClick={() => { setMode("live"); setAcc(a.id); }}><b>{a.name} · {a.client_id}</b>
              <small>{a.connected ? (a.label || "Real orders on this account") : dx ? "Not connected — Brokers → Connect first" : "Not signed in today — Brokers → Connect first"}</small></button>)}
            {accs && !accs.length && <div className="dp-opt off"><b>A broker account</b><small>Add {dx ? "Delta Exchange" : "Flattrade or Shoonya"} on the Brokers page for real orders.</small></div>}
          </div>
          {mode === "live" && <label className="chk dp-shadow" id="dp-shadow-l"><input type="checkbox" id="dp-shadow" checked={!!s.shadow}
            onChange={e => setS({ ...s, shadow: e.target.checked })}/> <b>Shadow</b> — work out every real order (symbols, prices, stop and target,
            trailing, exits) and fill it on live prices, but send <b>nothing</b> to the broker. For testing on a real account.</label>}
          {mode === "live" && !s.shadow && (() => { const a = (accs || []).find(x => x.id === acc);
            return a && !a.connected ? <p className="dp-warn" id="dp-live-note">{dx ? <>This account is not connected: Brokers → {a.name} → Connect.</> : <>This account is not signed in today: Brokers → {a.name} → Connect (its session ends every day — SEBI's daily sign-in).</>}</p>
              : <p className="dp-warn" id="dp-live-note">Real orders on {a ? `${a.name} ${a.client_id}` : "this account"}: entries as limit orders, the stop loss and target placed at the broker as soon as an entry fills, the trailing stop moving that stop order. {dx ? "Delta Exchange takes them only from the addresses allowed for the key." : "The broker accepts them only from the IP registered with it."}</p>; })()}
        </div>}
        {!pfEdit && <div className="dp-sec"><h4>Size</h4>
          <label className="fld inl">Name<Info label="About the name">Each Deploy is its own live copy of this quant (its own account, lots and orders) — deploy it as many times as you like. Empty = the quant's name (+ #2, #3 … for more copies).</Info>
            <input id="dp-name" maxLength={80} value={dname} placeholder={name || "The quant's name"} onChange={e => setDname(e.target.value)}/></label>
          <label className="fld inl">Lot multiplier<Info label="About the lot multiplier">Every leg's lots × this number. 1 = the quant's own lots.</Info>
            <input id="dp-lot" type="number" min={1} value={lot} onChange={e => setLot(Math.max(1, Math.round(+e.target.value || 1)))}/></label></div>}
        <div className="dp-sec"><h4>Entry timing</h4>
          <label className="fld inl"><span className="dp-lab">Place entry orders<Info label="About entry timing" wide>When the orders that open a position are sent: the trade's legs, an adjustment's new legs and time-of-day entries.
            <table className="info-t" id="dp-entryat-info"><thead><tr><th>Choice</th><th>Decided on</th><th>Order sent</th><th>Same as the backtest?</th></tr></thead>
              <tbody><tr><td>1 s before (:59)</td><td>The candle still forming; every earlier candle finished</td><td>hh:mm:59, before the candle closes</td><td>Mostly. Can differ when the last second changes the signal</td></tr>
                <tr><td>At the close (:00)</td><td>The finished candle</td><td>hh:mm:00, the moment it closes</td><td>Yes, exactly</td></tr>
                <tr><td>1 s after (:01)</td><td>The finished candle</td><td>hh:mm:01</td><td>Yes, sent a second later</td></tr></tbody></table>
            Exits, stop loss, target, trailing stop and adjustment exits always act on the finished candle or on the live price.</Info></span>
            {seg("entry_at", [["59", "1 s before (:59)"], ["00", "At the close (:00)"], ["01", "1 s after (:01)"]], "dp-entryat")}</label></div>
        <details className="dp-sec dp-adv" id="dp-adv"><summary><h4>Order settings</h4><small>used for real orders · Paper keeps them for later</small></summary>
          <div className="dp-grid">
            <label className="fld"><span className="dp-lab">Product<Info label="About the product">NRML (normal / carry forward, the default): the broker never squares a position off by itself — Lens closes it by the quant's own rules. MIS = intraday: the broker squares it off before the close. A positional quant (held overnight) is always NRML.</Info></span>
              <span className="seg sm" id="dp-product">{[["NRML", "NRML"], ["MIS", "MIS"]].map(([v, l]) => <button key={v} type="button" data-p={v} className={s.product === v ? "on" : ""}
                disabled={v === "MIS" && positional} title={v === "MIS" && positional ? "A positional quant holds overnight: NRML only" : ""} onClick={() => setS({ ...s, product: v })}>{l}</button>)}</span></label>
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
              <Info label="About squaring off on a failed entry">When one leg cannot be entered (not filled, or refused by the broker), the legs already filled are closed, so no half trade is left open. The quant then looks for its next entry from the next minute — only the day's max loss stops it for the day.</Info></label>
            <Num id="dp-maxloss" label="Stop for the day after a loss of" k="day_max_loss" s={s} set={setS} min={0} unit="₹" info="Optional. Once the day's loss reaches this, the deployment closes what is open and takes no new trades today."/>
          </div></details>
        {(edit || pfEdit) && <label className="fld inl">What did you change?<input id="dp-note" maxLength={200} value={note} placeholder="optional — the changes are listed by themselves" onChange={e => setNote(e.target.value)}/></label>}
        {err && <div className="err-box" role="alert" id="dp-err">{err}</div>}
      </div>
      {(edit || pfEdit) ? <div className="modal-f"><button type="button" className="ghost" onClick={onClose}>Cancel</button>
        <button type="button" className="primary" id="dp-save" disabled={busy || (!pfEdit && mode === "live" && !acc)} onClick={send}>{busy ? "Saving…" : edit ? `Save as version ${edit.version + 1}` : "Save for all"}</button></div>
      : <div className="modal-f"><button type="button" className="ghost" onClick={onClose}>Cancel</button>
        <button type="button" className="primary" id="dp-go" disabled={busy || (mode === "live" && !s.shadow && !((accs || []).find(x => x.id === acc) || {}).connected)} onClick={send}>{busy ? "Deploying…" : mode === "paper" ? "Deploy on Paper" : s.shadow ? "Deploy in Shadow" : "Deploy with real orders"}</button></div>}
    </div></div>);
}

// a live quant's versions (2026-12-21: "every change a version, go to any version … a backtest from the live"): each with what changed; View (read-only),
// Go to this version (a new version with its content — only while stopped), Backtest (a new quant from that version)
function Versions({ d, onClose, onChanged }) {
  const [v, setV] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [view, setView] = useState(null);
  const load = () => api(`/api/live/deployments/${d.id}/versions`).then(setV).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [d.id]);
  useEffect(() => { const k = e => e.key === "Escape" && !view && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [view]);
  const stopped = ["stopped", "error"].includes(d.status);
  const restore = async n => {
    if (!window.confirm(`Go back to version ${n}? Its whole content (strategy, lots, mode, account, order settings) becomes version ${v.current + 1}; the later versions stay in the list.`)) return;
    setBusy(true); setErr("");
    try { await api(`/api/live/deployments/${d.id}/restore`, { method: "POST", json: { version: n } }); await load(); onChanged(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const backtest = n => { const u_ = `/quants/new?live=${d.id}&v=${n}`; if (!window.open(u_, "_blank")) go(u_); };   // the builder with that version (owner 2026-12-23)
  const open = async n => { try { const x = await api(`/api/live/deployments/${d.id}/versions/${n}`); setView(x); } catch (e) { setErr(e.message); } };
  const KIND = { created: "Deployed", edit: "Edited", restore: "Went back", copy: "Copied" };
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal wide" role="dialog" aria-label="Versions" id="dp-versions">
      <div className="modal-h"><h3>Versions · L{d.id} {d.name}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">
        <p className="muted small">Every change is a version. Going back to one makes a new version with its content{stopped ? "" : " — stop the live quant first"}. Backtest opens any version in the quant builder — add to it or run it as it is, as a new quant (the live quant itself never changes).</p>
        {!v ? <p className="muted">{err || "Loading…"}</p> : <div className="tw dp-tall"><table className="t" id="dp-ver-t"><thead><tr><th>Version</th><th>When</th><th>What</th><th>Changes</th><th className="num">Lots ×</th><th>Mode</th><th>Product</th><th/></tr></thead>
          <tbody>{v.versions.map(x => <tr key={x.version} data-ver={x.version} className={x.version === v.current ? "dp-t1" : ""}>
            <td><b>v{x.version}</b>{x.version === v.current && <span className="chip run" style={{ marginLeft: 6 }}>now</span>}</td>
            <td className="mono">{hhmmss(x.at)}</td><td>{KIND[x.kind] || x.kind}</td><td className="dp-why" title={x.note}>{x.note}</td>
            <td className="num">{x.lot_mult}</td><td>{x.mode === "paper" ? "Paper" : x.shadow ? "Shadow" : "Live"}</td><td>{x.product}</td>
            <td><span className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
              <button type="button" className="ghost sm" onClick={() => open(x.version)}>View</button>
              <button type="button" className="ghost sm" disabled={busy} onClick={() => backtest(x.version)}>Backtest</button>
              {x.version !== v.current && <button type="button" className="ghost sm" disabled={busy || !stopped} title={stopped ? "" : "Stop it first"} onClick={() => restore(x.version)}>Go to this version</button>}</span></td></tr>)}</tbody></table></div>}
        {err && <div className="err-box" role="alert" id="dp-ver-err">{err}</div>}
      </div></div>
    {view && <QuantDetails strategy={view.strategy} name={view.name || d.name} live={{ ...d, ...view, id: d.id, version: view.version, status: null, account: view.account_id === d.account_id ? d.account : null }}
      onClose={() => setView(null)}/>}
  </div>);
}

function Chip({ st }) { const [c, l] = STATUS[st] || ["", st]; return <span className={`chip ${c}`} data-status={st}>{l}</span>; }
// owner 2026-12-12: "show the proper status — Starting, Running, Paused, Stopped, market not started"
const PHASE = { starting: ["wait", "Starting"], waiting: ["", "Waiting for the market"], closed: ["", "Market closed"], holiday: ["", "Market closed today"],
  noprice: ["wait", "Waiting for prices"], running: ["run", "Running"], paused: ["wait", "Paused"], stopping: ["wait", "Stopping…"], stopped: ["", "Stopped"], error: ["bad", "Needs a look"] };
function PhaseChip({ d }) { const [c, l] = PHASE[d.phase] || STATUS[d.status] || ["", d.status]; return <span className={`chip ${c}`} data-status={d.status} data-phase={d.phase} title={d.phase_text || ""}>{d.phase === "starting" && <i className="dp-spin" aria-hidden="true"/>}{l}</span>; }

export function LivePage({ id, tab, pf }) {
  return (<div className="dp" id="live-page">
    {id ? <RunPage id={id}/> : <>
      <div className="dp-tabs"><span className="seg" id="lv-tabs"><button type="button" className={!tab ? "on" : ""} onClick={() => go("/live")}>Deployments</button>
        <button type="button" id="lv-tab-pf" className={tab === "pf" ? "on" : ""} onClick={() => go("/live/portfolios")}>Portfolios</button>
        <button type="button" className={tab === "data" ? "on" : ""} onClick={() => go("/live/data")}>Market data</button></span></div>
      {tab === "data" ? <LiveData/> : tab === "pf" ? <LivePortfolios pf={pf}/> : <Deployments/>}</>}
  </div>);
}

// the Live page's slicers (owner 2026-12-11: "filter the live by NSE / MCX, the client, the broker — search, multi-select")
const STATUS_ORDER = ["running", "paused", "stopping", "error", "stopped"];
const LIVE_SLICERS = [
  { key: "market", title: "Market", get: r => r.market, order: ["NSE", "MCX", "DELTA"], label: v => (v === "DELTA" ? "Delta Exchange" : v) },
  { key: "broker", title: "Broker", get: r => r.broker, order: ["Paper", "Shoonya", "Flattrade", "Delta"] },
  { key: "client", title: "Client", get: r => r.client, order: ["Paper"] },
  { key: "idx", title: "Instrument", get: r => r.idx },
  { key: "mode", title: "Mode", get: r => r.kind, order: ["Live", "Shadow", "Paper"] },
  { key: "quant", title: "Quant name", get: r => r.quant_id ? `Q${r.quant_id} · ${r.name}` : r.name },
  { key: "status", title: "Status", get: r => r.status, order: STATUS_ORDER, label: v => v.charAt(0).toUpperCase() + v.slice(1) },
];

function Deployments() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [view, setView] = useState("running");   // owner 2026-12-14: the tiles filter, Running first
  // owner 2026-12-20: "the portfolio as a single live, inside it the quants" — a live portfolio is ONE row here, opened to show its quants
  const [lps, setLps] = useState({}), [openPf, setOpenPf] = useState(() => new Set()), [pfBusy, setPfBusy] = useState(0), [pfMsg, setPfMsg] = useState(""), [swap, setSwap] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let off = false;
    const load = () => Promise.all([api("/api/live/deployments"), api("/api/live/portfolios").catch(() => [])]).then(([x, lp]) => { if (!off) {
      setD(x); setLps(Object.fromEntries((lp || []).map(l => [l.id, l]))); setErr(""); } }).catch(e => { if (!off) setErr(e.message); });
    load(); const t = setInterval(load, 5000); return () => { off = true; clearInterval(t); };
  }, [tick]);
  const pfAct = async (lid, action, ask) => {
    if (ask && !window.confirm(ask)) return;
    setPfBusy(lid); setPfMsg("");
    try { const r = await api(`/api/live/portfolios/${lid}`, { method: "POST", json: { action } });
      if (r.skipped && r.skipped.length) setPfMsg(`Done on ${r.done} · not done: ${r.skipped.join("; ")}`); setTick(x => x + 1); }
    catch (e) { setPfMsg(e.message); } finally { setPfBusy(0); }
  };
  const all = d ? d.deployments || [] : null;
  const sl = useSlicers(all, LIVE_SLICERS, "live");                 // the shared slicer engine (slicer.jsx) — tiles and table follow it
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const on = sl.rows.filter(r => ["running", "paused", "stopping"].includes(r.status));
  // owner 2026-12-27: "if it is stopped don't show it in the main page, keep it in a separate tab" — Stopped is its own tile; one that needs a look stays in view
  const stopped = sl.rows.filter(r => r.status === "stopped"), main = sl.rows.filter(r => r.status !== "stopped");
  const rows = view === "stopped" ? stopped : view === "open" ? on.filter(r => r.open) : main;
  const tile = (k, label, val, sub, cls) => <button type="button" className={`tile pick${view === k ? " on" : ""}`} id={`dp-tile-${k}`} aria-pressed={view === k}
    onClick={() => setView(k)}><span>{label}</span><b className={cls}>{val}</b><small>{sub}</small></button>;
  const day = on.reduce((a, r) => a + (r.pnl || 0), 0);
  // the shown rows: single quants as they are; a live portfolio's quants under one row (in the place of its first quant)
  const groups = {}, items = [];
  rows.forEach(r => { if (r.live_pf_id) { if (!groups[r.live_pf_id]) { groups[r.live_pf_id] = []; items.push({ g: r.live_pf_id }); } groups[r.live_pf_id].push(r); } else items.push({ r }); });
  const depRow = (r, sub) => <tr key={r.id} data-dep={r.id} className={`dp-row${sub ? " dp-sub" : ""}`} onClick={() => go(`/live/${r.id}`)}>
        <td>{sub && <span className="dp-ind" aria-hidden="true">└</span>}<b>{r.name}</b><small className="muted"> · L{r.id} · v{r.version || 1} · from Q{r.quant_id}</small></td>
        <td>{r.mode === "paper" ? <span className="chip run">Paper</span> : <span className="chip" title={r.acc_label || ""}>{r.shadow ? "Shadow · " : ""}{r.broker || "Account"} {r.client || r.account_id}</span>}
          <small className="muted"> · {r.market === "DELTA" ? "Delta" : r.market || ""}{r.idx ? ` ${r.idx}` : ""}</small></td>
        <td><PhaseChip d={r}/>{r.error && <small className="dp-e" title={r.error}> needs a look</small>}</td>
        <td className="num">{r.lot_mult}</td>
        <td className={`num ${(r.pnl || 0) >= 0 ? "up" : "down"}`}>{r.today ? inr(r.pnl) : "—"}</td>
        <td className="num">{r.today ? r.count : 0}{r.open ? <small> · {r.open} open</small> : null}</td>
        <td>{r.today && r.time ? `${r.time}` : "—"}</td>
        <td><span className="row" style={{ gap: 6, flexWrap: "nowrap" }}><NotifyToggle d={r}/>
          <button type="button" className="ghost sm" onClick={e => { e.stopPropagation(); go(`/live/${r.id}`); }}>Open</button></span></td></tr>;
  const pfRows = lid => {
    const ds = groups[lid], lp = lps[lid] || {}, nOff = view === "stopped" ? 0 : (lp.deployments || []).filter(x => x.status === "stopped").length, isOpen = openPf.has(lid), pnl = ds.reduce((a, r) => a + (r.today ? r.pnl || 0 : 0), 0);
    const n = s => ds.filter(r => r.status === s).length, live = ds.some(r => r.mode === "live" && !r.shadow);
    const kinds = [...new Set(ds.map(r => r.mode === "paper" ? "Paper" : r.shadow ? "Shadow" : "Live"))].join(" + ");
    const stTxt = [["running", "running"], ["paused", "paused"], ["stopping", "stopping"], ["stopped", "stopped"], ["error", "need a look"]].filter(([s]) => n(s)).map(([s, w]) => `${n(s)} ${w}`).join(" · ");
    const toggle = () => setOpenPf(o => { const x = new Set(o); if (x.has(lid)) x.delete(lid); else x.add(lid); return x; });
    return [<tr key={`pf${lid}`} data-lpf-row={lid} className="dp-row dp-pf" onClick={toggle}>
      <td><button type="button" className="dp-caret" aria-expanded={isOpen} aria-label={isOpen ? "Hide its quants" : "Show its quants"} onClick={e => { e.stopPropagation(); toggle(); }}>{isOpen ? "▾" : "▸"}</button>
        <span className="chip">Portfolio</span> <b>{lp.name || `Live portfolio ${lid}`}</b><small className="muted"> · LP{lid} · {ds.length} quant{ds.length === 1 ? "" : "s"}{nOff > 0 && ` · ${nOff} stopped`}</small></td>
      <td><span className={`chip ${kinds === "Paper" ? "run" : ""}`}>{kinds}</span>{ds[0].client && ds[0].mode !== "paper" ? <small className="muted"> · {ds[0].broker} {ds[0].client}</small> : null}</td>
      <td>{stTxt}</td><td className="num">—</td>
      <td className={`num ${pnl >= 0 ? "up" : "down"}`}>{ds.some(r => r.today) ? inr(Math.round(pnl * 100) / 100) : "—"}</td>
      <td className="num">{ds.reduce((a, r) => a + (r.today ? r.count || 0 : 0), 0)}</td><td>—</td>
      <td onClick={e => e.stopPropagation()}><span className="row" style={{ gap: 6, flexWrap: "nowrap" }}>
        {n("running") > 0 && <button type="button" className="ghost sm" disabled={pfBusy === lid} onClick={() => pfAct(lid, "pause", live ? `Pause every quant of “${lp.name}”? No new trades today; open trades stay managed.` : "")}>Pause all</button>}
        {n("paused") > 0 && <button type="button" className="ghost sm" disabled={pfBusy === lid} onClick={() => pfAct(lid, "resume")}>Resume all</button>}
        {(n("running") + n("paused")) > 0 && <button type="button" className="ghost sm" disabled={pfBusy === lid} onClick={() => pfAct(lid, "stop", `Stop every quant of “${lp.name}”?${live ? " Their open positions are closed." : ""}`)}>Stop all</button>}
        <button type="button" className="ghost sm" onClick={() => go(`/live/portfolios/${lid}`)}>Open</button></span></td></tr>,
      ...(isOpen ? ds.map(r => depRow(r, true)) : [])];
  };
  return (<>
    {err && <div className="err-box" role="alert">{err}</div>}
    {all.length > 0 && <SlicerBar sl={sl} id="lv-slicers"/>}
    {pfMsg && <div className="err-box" role="alert">{pfMsg}</div>}
    <div className="tiles" id="dp-tiles">
      <div className="tile" id="dp-tile-day"><span>Today's P&L</span><b className={day >= 0 ? "up" : "down"}>{inr(Math.round(day * 100) / 100)}</b><small>every running quant together</small></div>
      {tile("running", "Running", on.length, `of ${d.max} at most`)}
      {tile("open", "Open positions", on.reduce((a, r) => a + (r.open || 0), 0), "trades open now")}
      {tile("stopped", "Stopped", stopped.length, "start again or look back")}
    </div>
    {swap && <SwapBroker title="Change broker" onClose={() => { setSwap(false); setTick(x => x + 1); }}/>}
    <div className="card">{all.some(r => r.mode === "live") && <div className="c-h dp-lh"><h3>{view === "stopped" ? "Stopped" : view === "open" ? "Open positions" : "Running"}</h3>
      <button type="button" className="ghost sm" id="dp-swap" onClick={() => setSwap(true)}>Change broker</button></div>}<div className="tw"><table className="t" id="dp-list">
      <thead><tr><th>Quant</th><th>Trades on</th><th>Status</th><th className="num">Lots ×</th><th className="num">Today's P&L</th><th className="num">Trades today</th><th>Last step</th><th/></tr></thead>
      <tbody>{items.map(it => it.r ? depRow(it.r, false) : pfRows(it.g))}
        {!rows.length && <tr><td colSpan={8} className="muted" id="dp-empty">{all.length ? (view === "stopped" ? "Nothing is stopped." : view === "open" ? "No open position now." : stopped.length ? "Nothing is running — the stopped ones are under Stopped above." : "Nothing matches the filters — clear them above.") : "Nothing deployed yet — open a quant's result and press Deploy."}</td></tr>}</tbody></table></div></div>
  </>);
}

function Term({ t, inds, ci }) {
  const side = o => o && "leg" in o ? `Case ${ci + 1} Leg ${o.leg} · ${(LEG_FT[o.field] || o.field).replace(" (1 / 0)", "")}` : opText(o, inds);
  return <span className="ck-t">{side(t.left)} <u>{UNARY.includes(t.op) ? "is" : cmp(t.op).toLowerCase()}</u> {UNARY.includes(t.op) ? (t.op === "is_true" ? "true" : "false") : side(t.right)}</span>;
}

const nfmt = v => v == null ? "–" : Math.abs(v) >= 1000 ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : (+v.toFixed(Math.abs(v) < 10 ? 3 : 2)).toString();
// the two sides' values on the latest minute, beside the tick / cross (owner 2026-12-11: "the respective data in the live board … indicator values live")
function Vals({ v, t, open }) {
  if (!v || !t) return null;
  const [l, r] = v, un = UNARY.includes(t.op);
  if (l == null && r == null) return null;
  const tm = o => o && ("clock" in o || "time" in o);
  const at = open ?? (v.some(x => x >= 375) ? 540 : 555), hm = x => { const m = (Math.round(x) + at) % 1440; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  const show = (x, o) => tm(o) && x != null ? hm(x) : nfmt(x);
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
          {v == null ? <small className="muted">read inside a trade</small> : <Vals v={(x.values || [])[k]} t={c.terms[k]} open={isDelta(s.index) ? 1050 : null}/>}</div>)}</div></div>;
  })}</div>;
}

const ORDER_WORD = { placed: "Placed", order: "Broker update", cancel: "Cancel sent", modify: "Stop moved", entry: "Entry done", exit: "Exit done",
  alert: "Alert", fill: "Stop / target filled", test: "Test" };
function orderText(o, cur = "₹") {
  const x = o.detail || {};
  if (o.kind === "placed") return `${x.side === "B" ? "Buy" : "Sell"} ${x.qty} ${x.tsym} · ${x.kind}${x.trigger ? ` trigger ${cur}${px(x.trigger)}` : ""} ${cur}${px(x.price)}`;
  if (o.kind === "order") return `${x.status}${x.filled ? ` · filled ${x.filled}${x.avg ? ` at ${cur}${px(x.avg)}` : ""}` : ""}${x.reason ? ` — ${x.reason}` : ""}`;
  if (o.kind === "modify") return `trigger ${cur}${px(x.trigger)} · limit ${cur}${px(x.price)}`;
  if (o.kind === "entry") return `${x.filled} of ${x.qty} filled${x.avg ? ` at ${cur}${px(x.avg)}` : ""}${x.why ? ` — ${x.why}` : ""}`;
  if (o.kind === "exit") return `${x.closed} closed${x.avg ? ` at ${cur}${px(x.avg)}` : ""} — ${x.why}${x.left ? ` (${x.left} still open)` : ""}`;
  if (o.kind === "fill") return `${x.which === "sl" ? "Stop loss" : "Target"} filled ${x.qty} at ${cur}${px(x.avg)}`;
  return x.text || x.why || "";
}

// ── one deployment (owner 2026-12-14: "the proper handling button on the quant's top itself … a square off button for each leg … no zombie
// triggers … show all the indicators even when the market is closed, with – … the log in 2 places: against each quant and each leg … the
// overall log in another tab inside the quant, a proper transaction number, very human readable, search by date … the live indicators
// calculation in a table … the transactions a proper table"). Header = the controls (Pause / Resume · Square off all · Start again / Delete);
// tabs Overview · Indicators · Transactions · Log · Orders (Live). A leg's Square off goes through live_commands: the live service closes it
// within ~2 s (Live: at the broker, bounded, the position read first) and the page shows its answer.
const TABS = [["overview", "Overview"], ["ind", "Indicators"], ["tx", "Transactions"], ["log", "Log"], ["orders", "Orders at the broker"]];
const tabOf = () => { const t = new URLSearchParams(window.location.search).get("tab"); return TABS.some(x => x[0] === t) ? t : "overview"; };
const sleep = ms => new Promise(r => setTimeout(r, ms));

function RunPage({ id }) {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [ask, setAsk] = useState(null), [busy, setBusy] = useState(false);
  const [tab, setTabS] = useState(tabOf), [sq, setSq] = useState(null), [sqRun, setSqRun] = useState({}), [sqMsg, setSqMsg] = useState(null), [legLog, setLegLog] = useState(null);
  const [details, setDetails] = useState(false);
  const [editSet, setEditSet] = useState(false), [verOpen, setVerOpen] = useState(false), [saved, setSaved] = useState(() => new URLSearchParams(window.location.search).get("saved") === "1");
  const alive = React.useRef(true);
  useEffect(() => { if (!saved) return; const u = new URL(window.location.href); u.searchParams.delete("saved"); window.history.replaceState(window.history.state, "", u); }, []);
  // owner 2026-12-15: "if any issues occurred, give the cross button to remove the warning" — hidden until its text changes (kept per deployment)
  const hideKey = `lens.dp.hide.${id}`;
  const [hid, setHid] = useState(() => { try { return JSON.parse(localStorage.getItem(`lens.dp.hide.${id}`) || "{}"); } catch { return {}; } });
  const hide = (k, v) => { const x = { ...hid, [k]: v }; setHid(x); try { localStorage.setItem(hideKey, JSON.stringify(x)); } catch { /* private mode */ } };
  const load = () => api(`/api/live/deployments/${id}`).then(x => { if (alive.current) { setD(x); setErr(""); } }).catch(e => { if (alive.current) setErr(e.message); });
  useEffect(() => { alive.current = true; load(); const t = setInterval(load, 3000); return () => { alive.current = false; clearInterval(t); }; }, [id]);
  const setTab = t => { setTabS(t); const u = new URL(window.location.href); if (t === "overview") u.searchParams.delete("tab"); else u.searchParams.set("tab", t); window.history.replaceState(window.history.state, "", u); };
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const trades = d.trades || [], open = trades.filter(t => t.open);
  const txnOf = no => (d.txn || {})[`${d.day}:${no}`];
  const legsOpen = open.flatMap(t => t.legs.filter(l => l.exit == null && !l.failed).map(l => ({ ...l, no: t.no, txn: txnOf(t.no) })));   // (a leg never placed at the broker is never open)
  const on = ["running", "paused"].includes(d.status), live = d.mode === "live" && !(d.settings || {}).shadow;
  const stoppedNow = ["stopped", "error"].includes(d.status) && !(d.state || {}).carry;
  // owner 2026-12-23: the builder with the whole strategy (indicators, conditions, legs …) — add more or run it as it is (a new tab; this page stays)
  const backtestNow = () => { if (!window.open(`/quants/new?live=${id}`, "_blank")) go(`/quants/new?live=${id}`); };
  const copyNow = async () => { const n = window.prompt("Name of the new live quant (a stopped copy of this one, its own version 1)", `${d.name} (copy)`); if (!n || !n.trim()) return;
    setBusy(true); setErr(""); try { const r = await api(`/api/live/deployments/${id}/copy`, { method: "POST", json: { name: n.trim().slice(0, 80) } }); go(`/live/${r.id}`); }
    catch (e) { setErr(e.message); } finally { setBusy(false); } };
  const act = async a => { setBusy(true); try { await api(`/api/live/deployments/${id}`, { method: "POST", json: a === "stop" && legsOpen.length ? { action: a, by: "square off all" } : { action: a } }); setAsk(null); if (a === "delete") go("/live"); else await load(); } catch (e) { setErr(e.message); } finally { setBusy(false); } };
  // a leg squared off: the request, then its answer (the live service acts within ~2 s; up to 90 s with a slow broker)
  const square = async l => {
    const k = `${l.no}:${l.leg}`; setSq(null); setSqMsg(null); setSqRun(r => ({ ...r, [k]: true }));
    let msg;
    try {
      const { id: cid } = await api(`/api/live/deployments/${id}/square-leg`, { method: "POST", json: { tno: l.no, k: l.leg } });
      for (let i = 0; i < 90 && !msg; i++) {
        await sleep(1000);
        const c = await api(`/api/live/deployments/${id}/commands/${cid}`).catch(() => null);
        if (c && (c.status === "done" || c.status === "failed")) msg = { ok: c.status === "done", text: c.result || (c.status === "done" ? "Done" : "Not done") };
      }
      msg = msg || { ok: false, text: "Lens Live did not answer within 90 seconds — check the Log tab and the broker" };
    } catch (e) { msg = { ok: false, text: e.message }; }
    if (!alive.current) return;
    setSqMsg({ ...msg, leg: l }); setSqRun(r => { const x = { ...r }; delete x[k]; return x; }); load();
  };
  const pending = new Set((d.commands || []).filter(c => c.kind === "square_leg" && ["pending", "working"].includes(c.status)).map(c => `${(c.detail || {}).tno}:${(c.detail || {}).k}`));
  const ASK = {
    stop: [legsOpen.length ? "Square off all and stop?" : "Stop this deployment?", legsOpen.length ? (live
      ? "Every open leg below is closed now at the broker with limit orders — Lens reads the broker's position first and never sells more than is held — its stop loss and target are cancelled, and the deployment stops: no new trades."
      : "Every open leg below is closed now at its live price, and the deployment stops: no new trades.") : "Nothing is open. It takes no new trades from now.",
      legsOpen.length ? "Square off all" : "Stop"],
    pause: ["Pause this deployment?", "No new trades today. A trade that is open now is still managed to its exit. After you resume, new trades start from the next trading day.", "Pause"],
    delete: ["Delete this deployment?", "Its log and trades are removed. The quant itself stays.", "Delete"] };
  return (<>
    <div className="card c-pad dp-head">
      <div className="c-h"><button type="button" className="ghost sm" onClick={() => go("/live")} aria-label="Back to Live">‹</button>
        <h3>{d.name}</h3><span className="chip run" id="dp-lid" title="This live quant's own id">L{d.id}</span><span className="chip" id="dp-ver" title="Its version — every change is a new version">v{d.version || 1}</span>
        <span className="chip" title="The backtest quant it was deployed from">from Q{d.quant_id}</span>{d.mode === "paper" ? <span className="chip run">Paper</span> : (d.settings || {}).shadow ? <span className="chip wait" title="Every order worked out, nothing sent">Shadow</span> : <span className="chip">Live</span>}<PhaseChip d={d}/>
        <span className="dp-acts" id="dp-acts">
          <NotifyToggle d={d} label/>
          <button type="button" className="ghost sm" id="dp-quant" title={`The backtest quant it was deployed from (Q${d.quant_id})`} onClick={() => go(`/quants/${d.quant_id}`)}>Parent quant</button>
          <button type="button" className="ghost sm" id="dp-details" title="The strategy and the live settings, read-only" onClick={() => setDetails(true)}>View details</button>
          <span className="dp-editg" id="dp-editg">
            <button type="button" className="ghost sm" id="dp-edit-set" disabled={!stoppedNow} title={stoppedNow ? "Lots, mode / account, NRML / MIS, buffers …" : "Stop it first — a live quant is edited only while stopped"} onClick={() => setEditSet(true)}>Edit settings</button>
            <button type="button" className="ghost sm" id="dp-edit-strat" disabled={!stoppedNow} title={stoppedNow ? "Indicators, conditions, legs, adjustments, times" : "Stop it first — a live quant is edited only while stopped"} onClick={() => go(`/live/${id}/edit`)}>Edit strategy</button>
            <button type="button" className="ghost sm" id="dp-versions-b" onClick={() => setVerOpen(true)}>Versions</button>
            <button type="button" className="ghost sm" id="dp-backtest" title="Opens the quant builder with this live quant's whole strategy — add to it or run the backtest as it is (a new quant; the live quant never changes)" onClick={backtestNow}>Backtest</button>
            <button type="button" className="ghost sm" id="dp-copy" disabled={busy} title="A new stopped live quant with this one's content" onClick={copyNow}>Copy</button></span>
          {d.status === "running" && <button type="button" className="ghost sm" id="dp-pause" disabled={busy} onClick={() => setAsk("pause")}>Pause</button>}
          {d.status === "paused" && <button type="button" className="ghost sm" id="dp-resume" disabled={busy} onClick={() => act("resume")}>Resume</button>}
          {on && <button type="button" className={`ghost sm ${legsOpen.length ? "bk-danger" : ""}`} id="dp-stop" disabled={busy} onClick={() => setAsk("stop")}
            title={legsOpen.length ? "Close every open leg now and stop the deployment" : "Stop: no new trades"}>{legsOpen.length ? `Square off all (${legsOpen.length})` : "Stop"}</button>}
          {d.status === "stopping" && <span className="chip wait" id="dp-stopping"><i className="dp-spin" aria-hidden="true"/>Closing what is open…</span>}
          {["stopped", "error"].includes(d.status) && <button type="button" className="primary sm" id="dp-start" disabled={busy} onClick={() => act("start")}>Start again</button>}
          {["stopped", "error"].includes(d.status) && <button type="button" className="ghost sm" id="dp-del" disabled={busy} onClick={() => setAsk("delete")}>Delete</button>}</span></div>
      {d.phase_text && <div className={`dp-phase ph-${d.phase}`} id="dp-phase">{d.phase === "starting" && <i className="dp-spin" aria-hidden="true"/>}{d.phase_text}</div>}
      <small className="muted">{d.mode === "paper" ? "Paper: entries, exits and adjustments on each minute's close, stop loss / target / trailing stop on every tick of the live market — nothing goes to a broker."
          : `Live on ${d.account ? `${d.account.broker} ${d.account.client_id}` : "the broker"}: real orders — entries as limits, the stop loss at the broker as soon as an entry fills, the trailing stop moving that stop.`}
        {d.held && d.status !== "stopped" ? " Paused for today: no new trades until the next trading day." : ""}</small>
    </div>
    {saved && <div className="note-box dp-msg" id="dp-saved"><span>Version {d.version} saved — Start again to trade it. Versions lists every change.</span>
      <button type="button" className="x" onClick={() => setSaved(false)} aria-label="Close">×</button></div>}
    {(err || d.error) && <div className={d.stale && !err ? "note-box" : "err-box"} role="alert" id="dp-error">{err || d.error}</div>}
    {d.day_stop && hid.day_stop !== d.day_stop && <div className="note-box dp-msg" id="dp-daystop"><span>{d.day_stop}</span>
      <button type="button" className="x" id="dp-daystop-x" onClick={() => hide("day_stop", d.day_stop)} aria-label="Hide this note">×</button></div>}
    {(d.alerts || []).length > 0 && hid.alerts !== d.alerts.slice(-5).join("\n") && <div className="err-box dp-msg" id="dp-alerts">
      <span>{d.alerts.slice(-5).map((a, i) => <div key={i}>{a}</div>)}</span>
      <button type="button" className="x" id="dp-alerts-x" onClick={() => hide("alerts", d.alerts.slice(-5).join("\n"))} aria-label="Hide these alerts">×</button></div>}
    {sqMsg && <div className={sqMsg.ok ? "note-box dp-msg" : "err-box dp-msg"} role="status" id="dp-sq-res" data-ok={String(sqMsg.ok)}>
      <span><b>{sqMsg.leg.instrument}</b> (Leg {sqMsg.leg.leg + 1}{sqMsg.leg.txn ? ` · #${sqMsg.leg.txn}` : ""}) — {sqMsg.ok ? "squared off" : "not squared off"}: {sqMsg.text}</span>
      <button type="button" className="x" onClick={() => setSqMsg(null)} aria-label="Close">×</button></div>}
    <div className="dp-tabbar" role="tablist" id="dp-tabs">{TABS.filter(t => t[0] !== "orders" || d.mode === "live").map(([k, l]) =>
      <button key={k} type="button" role="tab" id={`dp-tab-${k}`} aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
        {l}{k === "overview" && legsOpen.length ? <i className="dp-n">{legsOpen.length} open</i> : null}</button>)}</div>
    {tab === "overview" && <>
      {d.today && d.prices && <div className="dp-strip" id="dp-strip">
        <span><small>Index</small><b>{d.prices.spot != null ? nfmt(d.prices.spot) : "–"}</b></span>
        <span><small>Future</small><b>{d.prices.fut != null ? nfmt(d.prices.fut) : "–"}</b></span>
        <span title="The vendor whose prices Lens uses; the others take over by themselves when it goes quiet"><small>Prices from</small><b>{VNAME[d.prices.primary] || (d.prices.primary === "delta" ? "Delta Exchange" : "Fyers")}</b>
          <em>{Object.entries(d.prices.feeds || {}).map(([v, st]) => <i key={v} className={`dp-dot ${st === "connected" ? "on" : "off"}`} title={`${VNAME[v] || v}: ${st || "off"}`}>{(VNAME[v] || v)[0]}</i>)}</em></span>
        <span title="Stop loss, target and trailing stop are checked on every tick"><small>Stops watched on ticks</small><b>{d.watched || 0} {d.watched === 1 ? "leg" : "legs"}</b></span>
        {(d.unwatched || []).length > 0 && <span className="warn" title="These contracts are not streamed: their stops are checked at the minute's close only"><small>Not streamed</small><b>{d.unwatched.join(", ")}</b></span>}
      </div>}
      <div className="tiles" id="dp-run-tiles">
        <div className="tile" id="dp-pnl"><span>Today's P&L</span><b className={(d.pnl || 0) >= 0 ? "up" : "down"}>{d.today ? inr(d.pnl) : "—"}</b>
          <small>{d.today ? `booked ${inr(d.realized)} · open ${inr(d.mtm)}` : "no step today yet"}</small></div>
        <div className="tile"><span>Trades today</span><b>{d.today ? d.count : 0}</b><small>{open.length ? `${open.length} open now` : "none open"}{d.not_placed ? <span className="down" id="dp-notplaced"> · {d.not_placed} not placed (see Transactions)</span> : null}</small></div>
        <div className="tile"><span>Lots</span><b>{d.lot_mult}×</b><small>the quant's lots × {d.lot_mult}</small></div>
        <div className="tile" id="dp-entryat-tile"><span>Entry orders</span><b>{({ "59": "hh:mm:59", "00": "hh:mm:00", "01": "hh:mm:01" })[(d.settings || {}).entry_at || "59"]}</b>
          <small>{({ "59": "1 second before the candle closes", "00": "the moment the candle closes", "01": "1 second after the close" })[(d.settings || {}).entry_at || "59"]}</small></div>
        <div className="tile"><span>Last step</span><b className="dt">{d.today && d.time ? d.time : "—"}</b><small>{d.at ? `at ${tm(d.at)}` : "waiting for the session"}{d.stored_to ? ` · history to ${d.stored_to}` : ""}</small></div>
      </div>
      <div className="card c-pad" id="dp-open"><div className="c-h"><h3>Open positions</h3>{legsOpen.length > 0 && <span className="chip">{legsOpen.length}</span>}
        <Info label="About Square off">Square off closes that one leg now — {live ? "at the broker with limit orders, after reading what the account holds (never more than is held); its stop loss is cancelled first" : "at its live price"}. The leg is then closed in Lens too and is never entered again; the other legs carry on. Square off all (top) closes every leg and stops the deployment.</Info></div>
        {legsOpen.length ? <div className="tw"><table className="t" id="dp-open-t"><thead><tr><th>Txn</th><th>Leg</th><th>Instrument</th><th>Side</th><th className="num">Qty</th><th className="num">Entry</th><th>Since</th><th className="num">Last price</th>
          <th className="num" title="Checked on every tick; a trailing stop moves up (a sold leg: down) and never back">Stop now</th><th className="num">Target</th><th className="num">Open P&L</th><th/></tr></thead>
          <tbody>{legsOpen.map(l => { const k = `${l.no}:${l.leg}`, going = sqRun[k] || pending.has(k); return <tr key={k} data-leg={k}>
            <td>{l.txn ? <b>#{l.txn}</b> : <span className="muted" title="Held overnight from an earlier day">carried</span>}</td><td>Leg {l.leg + 1}</td><td><b>{l.instrument}</b></td>
            <td>{side(l.action)}</td><td className="num">{l.qty}</td><td className="num">{px(l.entry)}</td>
            <td>{l.entry_time}</td><td className="num">{px(l.ltp)}</td><td className="num">{l.sl != null ? px(l.sl) : "–"}{l.trails ? <small className="muted"> · trailed {l.trails}×</small> : null}</td>
            <td className="num">{l.tp != null ? px(l.tp) : "–"}</td><td className={`num ${(l.mtm || 0) >= 0 ? "up" : "down"}`}>{inr(l.mtm)}</td>
            <td className="dp-rowacts">{l.txn ? <button type="button" className="ghost sm" id={`dp-leglog-${k}`} onClick={() => setLegLog({ txn: l.txn, leg: l.leg + 1, name: l.instrument })}>Log</button> : null}
              {d.status !== "stopped" && <button type="button" className="ghost sm bk-danger" id={`dp-sq-${k}`} disabled={going || d.status === "stopping"} onClick={() => setSq(l)}>
                {going ? <><i className="dp-spin" aria-hidden="true"/>Squaring off…</> : "Square off"}</button>}</td></tr>; })}</tbody></table></div>
          : <p className="muted" id="dp-open-none">Nothing open.</p>}</div>
      <div className="card c-pad"><div className="c-h"><h3>Conditions now</h3><Info label="About the checklist">Each condition of the quant, worked out on the latest minute: green = true, red = false. Entry when all of them (with their AND / OR) are true; Exit when likewise while a trade is open. The Indicators tab has every indicator's value.</Info></div>
        <Checklist strategy={d.strategy || {}} checklist={d.today ? d.checklist : []} open={open.length > 0}/></div>
    </>}
    {tab === "ind" && <IndTable d={d}/>}
    {tab === "tx" && <LiveHistory id={id} d={d}/>}
    {tab === "log" && <div className="card c-pad" id="dp-log"><div className="c-h"><h3>Log</h3><Info label="About the log">Everything that happened to this deployment, newest first, in words: the quant's decisions, the stop watcher, your actions{d.mode === "live" ? ", every order sent and every answer of the broker" : ""}. # = the transaction number (the same as in Transactions). Search any words, an order number or #12; pick days and a kind.</Info></div>
      <LogView id={id}/></div>}
    {tab === "orders" && d.mode === "live" && <OrdersTab d={d}/>}
    {sq && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setSq(null)}><div className="modal" role="dialog" aria-label="Square off this leg" id="dp-sq-ask">
      <div className="modal-h"><h3>Square off {sq.instrument}?</h3><button type="button" className="x" onClick={() => setSq(null)} aria-label="Close">×</button></div>
      <div className="modal-b"><p>{sq.txn ? `Transaction #${sq.txn} · ` : ""}Leg {sq.leg + 1}: {(sq.action || "buy").toUpperCase()} {sq.qty} · open P&L {inr(sq.mtm)}</p>
        <p>{live ? "Lens reads what the account holds, cancels this leg's stop loss, then closes it with limit orders (a few bounded tries — never more than is held). If you already closed it at the broker, nothing is sent."
          : "It is closed at its live price now."} The leg is then closed in Lens too and is never entered again; the other legs carry on.</p></div>
      <div className="modal-f"><button type="button" className="ghost" onClick={() => setSq(null)}>Cancel</button>
        <button type="button" className="primary bk-danger" id="dp-sq-ok" onClick={() => square(sq)}>Square off this leg</button></div></div></div>}
    {details && <QuantDetails strategy={d.strategy} name={d.name} live={d} onClose={() => setDetails(false)}/>}
    {editSet && <DeployDialog edit={d} idx={(d.strategy || {}).index} positional={!!(((d.strategy || {}).options || {}).positional)} onClose={() => setEditSet(false)}
      onDone={() => { setEditSet(false); setSaved(true); load(); }}/>}
    {verOpen && <Versions d={d} onClose={() => setVerOpen(false)} onChanged={() => { load(); setSaved(true); }}/>}
    {legLog && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setLegLog(null)}><div className="modal wide" role="dialog" aria-label="The leg's log" id="dp-leglog">
      <div className="modal-h"><h3>Log · #{legLog.txn} Leg {legLog.leg}<small className="muted"> · {legLog.name}</small></h3><button type="button" className="x" onClick={() => setLegLog(null)} aria-label="Close">×</button></div>
      <div className="modal-b"><LogView id={id} txn={legLog.txn} leg={legLog.leg} compact/></div></div></div>}
    {ask && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setAsk(null)}><div className="modal" role="dialog" aria-label={ASK[ask][0]} id="dp-ask">
      <div className="modal-h"><h3>{ASK[ask][0]}</h3><button type="button" className="x" onClick={() => setAsk(null)} aria-label="Close">×</button></div>
      <div className="modal-b"><p>{ASK[ask][1]}</p>
        {ask === "stop" && legsOpen.length > 0 && <div className="tw"><table className="t" id="dp-ask-legs"><thead><tr><th>Txn</th><th>Leg</th><th>Instrument</th><th>Side</th><th className="num">Qty</th><th className="num">Open P&L</th></tr></thead>
          <tbody>{legsOpen.map(l => <tr key={`${l.no}:${l.leg}`}><td>{l.txn ? `#${l.txn}` : "carried"}</td><td>Leg {l.leg + 1}</td><td><b>{l.instrument}</b></td><td>{side(l.action)}</td><td className="num">{l.qty}</td>
            <td className={`num ${(l.mtm || 0) >= 0 ? "up" : "down"}`}>{inr(l.mtm)}</td></tr>)}</tbody></table></div>}
        {ask === "stop" && live && <p className="muted small">Only this deployment's own positions. For everything the account holds at the broker (also what you traded yourself): Brokers → Close everything at the broker.</p>}</div>
      <div className="modal-f"><button type="button" className="ghost" onClick={() => setAsk(null)}>Cancel</button>
        <button type="button" className={`primary ${ask === "stop" && legsOpen.length ? "bk-danger" : ""}`} id="dp-ask-ok" disabled={busy} onClick={() => act(ask)}>{ASK[ask][2]}</button></div></div></div>}
  </>);
}

// ── every indicator of the quant, with its settings and its value now and one candle before; "–" when there is none (market closed, warming up)
const TYPE_TXT = t => ({ math: "Math", prev: "Previous value", signal: "Signal" })[t] || (KINDS[t] ? KINDS[t][0].replace(/ \(.*\)$/, "") : t);
function indSettings(x, s) {
  const inds = s.indicators || [];
  if (x.type === "math") return exprOf(x).map(t => "op" in t ? SIGN[t.op] : "paren" in t ? t.paren : opText(t, inds)).join(" ");
  if (x.type === "prev") return `${opText({ ind: x.of, out: x.out }, inds)} · ${x.n} candle${x.n === 1 ? "" : "s"} back`;
  if (x.type === "signal") return "1 when its condition is true, else 0";
  const k = KINDS[x.type] || [0, 0, {}];
  const ps = Object.entries(x.params || {}).filter(([p]) => !(x.type === "stochastic" && p === "k_smooth"))
    .map(([p, v]) => `${k[2][p] || p} ${CHOICE_L[v] && typeof v === "string" && !/^\d/.test(v) ? CHOICE_L[v] : v}`);
  const src = x.source === "fut" ? "Future" : x.source === "opt" && x.option ? `Option ${EXP_TXT[x.option.expiry] || ""} ${STRIKE_TXT(x.option.strike)} ${x.option.cp}` : "Spot";
  const tf = DAILY.includes(x.type) ? "Day" : (TF.find(t => t[0] === x.tf) || [0, `${x.tf} min`])[1];
  return [...ps, src + (x.script && x.script !== s.index ? ` of ${x.script}` : ""), tf, x.chart === "heikin_ashi" ? "Heikin Ashi" : null].filter(Boolean).join(" · ");
}
function IndTable({ d }) {
  const s = d.strategy || {}, inds = s.indicators || [], vals = d.ind || {}, outs = d.ind_outs || {};
  const [q, setQ] = useState("");
  const rows = inds.flatMap((x, i) => (outs[x.id] || ["value"]).map((o, j) => ({ x, i, o, j, v: (vals[x.id] || {})[o] || [] })));
  const w = q.trim().toLowerCase();
  const shown = w ? rows.filter(r => `${r.x.name || r.x.id} ${TYPE_TXT(r.x.type)} ${OUTS[r.o] || r.o}`.toLowerCase().includes(w)) : rows;
  const has = rows.some(r => r.v[0] != null);
  const at = d.today && d.time;
  return (<div className="card c-pad" id="dp-ind"><div className="c-h"><h3>Indicators</h3><span className="chip">{inds.length}</span>
      <Info label="About the values">Every indicator of the quant, worked out by Lens on each minute's close from the live candles (the same maths as the backtest). Now = the latest close; Before = one candle earlier of the indicator's own interval (Math / Previous value / Signal: a minute earlier). – = no value: the market is closed, no step yet today, or the indicator is still warming up.</Info>
      <input type="search" className="dp-q" placeholder="Search indicators" value={q} onChange={e => setQ(e.target.value)} id="dp-ind-q" aria-label="Search indicators"/></div>
    <small className="muted" id="dp-ind-at">{at ? `Worked out on the ${d.time} close${d.at ? ` (at ${tm(d.at)})` : ""}.` : "No step yet today (market closed or not started) — the values appear with the first minute of the session."}
      {at && !has ? " No values yet — the indicators are warming up." : ""}</small>
    <div className="tw dp-tall"><table className="t dp-indt" id="dp-ind-t"><thead><tr><th>#</th><th>Indicator</th><th>Settings</th><th>Output</th><th className="num">Now</th><th className="num">Before</th><th className="num">Change</th></tr></thead>
      <tbody>{shown.map(r => { const [a, b] = r.v, ch = a != null && b != null ? a - b : null; return <tr key={`${r.x.id}:${r.o}`} data-ind={r.x.id} data-out={r.o} className={r.j === 0 ? "dp-t1" : ""}>
        <td className="muted">{r.j === 0 ? r.i + 1 : ""}</td>
        <td>{r.j === 0 ? <><b>{r.x.name || r.x.id}</b><small className="muted"> · {TYPE_TXT(r.x.type)}</small></> : ""}</td>
        <td className="dp-wrap">{r.j === 0 ? <small>{indSettings(r.x, s)}</small> : ""}</td>
        <td>{OUTS[r.o] || (r.o === "value" ? "Value" : r.o)}</td>
        <td className="num"><b>{nfmt(a)}</b></td><td className="num">{nfmt(b)}</td>
        <td className="num muted">{ch == null ? "–" : `${ch > 0 ? "+" : ch < 0 ? "−" : ""}${nfmt(Math.abs(ch))}`}</td></tr>; })}
        {!shown.length && <tr><td colSpan={7} className="muted">{inds.length ? "Nothing matches the search." : "This quant has no indicators."}</td></tr>}</tbody></table></div></div>);
}

// ── the log: the server's plain words (/log), searchable, by days and kind; the whole deployment (Log tab) or one leg (compact)
const CAT = { trade: ["run", "Trade"], order: ["", "Order"], alert: ["bad", "Alert"], control: ["wait", "Control"] };
const istT = a => new Date(a).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
const csvCell = v => { const s = v == null ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
function saveCsv(name, head, rows) {
  const blob = new Blob(["﻿" + [head, ...rows].map(r => r.map(csvCell).join(",")).join("\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function LogView({ id, txn, leg, compact }) {
  const [q, setQ] = useState(""), [qq, setQQ] = useState(""), [from, setFrom] = useState(""), [to, setTo] = useState(""), [cat, setCat] = useState(""), [lim, setLim] = useState(300);
  const [res, setRes] = useState(null), [err, setErr] = useState("");
  useEffect(() => { const t = setTimeout(() => setQQ(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    let off = false;
    const p = new URLSearchParams({ limit: String(lim) });
    if (qq) p.set("q", qq); if (from) p.set("day_from", from); if (to) p.set("day_to", to); if (cat) p.set("cat", cat);
    if (txn) p.set("txn", String(txn)); if (leg) p.set("leg", String(leg));
    const load = () => api(`/api/live/deployments/${id}/log?${p}`).then(x => { if (!off) { setRes(x); setErr(""); } }).catch(e => { if (!off) setErr(e.message); });
    load(); const t = setInterval(load, 10000); return () => { off = true; clearInterval(t); };
  }, [id, qq, from, to, cat, lim, txn, leg]);
  const rows = res ? res.rows : [], days = res ? res.days : [];
  const pre = compact ? "dp-ll" : "dp-lg";
  const csv = () => saveCsv(`lens-log-${id}${txn ? `-txn${txn}` : ""}${leg ? `-leg${leg}` : ""}.csv`, ["Day", "Time", "Txn", "Leg", "Kind", "What happened"],
    rows.map(r => [r.day, istT(r.at), r.txn ? `#${r.txn}` : "", r.leg || "", (CAT[r.cat] || ["", r.cat])[1], r.text]));
  return (<>
    <div className="dp-flt" id={`${pre}-flt`}>
      <input type="search" className="dp-q" placeholder={compact ? "Search this leg's log" : "Search: words, an order number, #12 …"} value={q} onChange={e => setQ(e.target.value)} id={`${pre}-q`} aria-label="Search the log"/>
      {!compact && <><label className="dp-fl">From<input type="date" value={from} min={days[0]} max={to || days[days.length - 1]} onChange={e => setFrom(e.target.value)} id={`${pre}-from`}/></label>
        <label className="dp-fl">To<input type="date" value={to} min={from || days[0]} max={days[days.length - 1]} onChange={e => setTo(e.target.value)} id={`${pre}-to`}/></label></>}
      <span className="seg" id={`${pre}-cat`}>{[["", "All"], ["trade", "Trades"], ["order", "Orders"], ["alert", "Alerts"], ["control", "Controls"]].map(([k, l]) =>
        <button key={k} type="button" className={cat === k ? "on" : ""} onClick={() => setCat(k)}>{l}</button>)}</span>
      {(q || from || to || cat) && <button type="button" className="ghost sm" onClick={() => { setQ(""); setFrom(""); setTo(""); setCat(""); }} id={`${pre}-clear`}>Clear</button>}
      <span className="dp-fr"><small className="muted" id={`${pre}-count`}>{res ? `${res.total.toLocaleString("en-IN")} of ${res.all.toLocaleString("en-IN")}` : ""}</small>
        <button type="button" className="ghost sm" onClick={csv} disabled={!rows.length} id={`${pre}-csv`}>CSV</button></span></div>
    {err && <div className="err-box">{err}</div>}
    {!res ? <p className="muted">Loading…</p> : rows.length ? <div className={`tw ${compact ? "" : "dp-tall"}`}><table className="t dp-logt" id={`${pre}-t`}>
      <thead><tr><th>Day</th><th>Time</th>{!compact && <><th>Txn</th><th>Leg</th></>}<th>Kind</th><th>What happened</th></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i} data-cat={r.cat} className={i > 0 && rows[i - 1].day !== r.day ? "dp-t1" : ""}>
        <td>{dayTxt(r.day)}</td><td className="mono">{istT(r.at)}</td>
        {!compact && <><td>{r.txn ? <b>#{r.txn}</b> : ""}</td><td>{r.leg ? `Leg ${r.leg}` : ""}</td></>}
        <td><span className={`chip ${(CAT[r.cat] || [""])[0]} dp-st`}>{(CAT[r.cat] || ["", r.cat])[1]}</span></td>
        <td className="dp-wrap">{r.text}</td></tr>)}</tbody></table></div>
      : <p className="muted" id={`${pre}-none`}>{res.all ? "Nothing matches — change the search or the days." : "Nothing yet."}</p>}
    {res && res.total > rows.length && <button type="button" className="ghost sm" onClick={() => setLim(l => Math.min(5000, l * 3))} id={`${pre}-more`}>Show more ({rows.length} of {res.total})</button>}
  </>);
}

function OrdersTab({ d }) {
  const [q, setQ] = useState("");
  const w = q.trim().toLowerCase(), all = d.orders || [], cur = d.market === "DELTA" || isDelta(d.idx) ? "$" : "₹";
  const rows = w ? all.filter(o => `${o.oid || ""} ${o.tag || ""} ${ORDER_WORD[o.kind] || o.kind} ${orderText(o, cur)}`.toLowerCase().includes(w)) : all;
  return (<div className="card c-pad" id="dp-orders"><div className="c-h"><h3>Orders at the broker</h3><span className="chip">{all.length}</span>
      <Info label="About the orders">Every order action of this deployment at the broker and every answer (the latest 300) — sent, filled, refused, cancelled, the stop moved. The Log tab has the same in sentences with the transaction numbers, and older ones.</Info>
      <input type="search" className="dp-q" placeholder="Search an order number, a contract …" value={q} onChange={e => setQ(e.target.value)} id="dp-ord-q" aria-label="Search orders"/></div>
    {rows.length ? <div className="tw dp-tall"><table className="t"><thead><tr><th>Day</th><th>Time</th><th>What</th><th>Order</th><th>Details</th></tr></thead>
      <tbody>{rows.map(o => <tr key={o.id} data-kind={o.kind}><td>{dayTxt(o.at)}</td><td className="mono">{istT(o.at)}</td><td>{ORDER_WORD[o.kind] || o.kind}</td><td className="mono">{o.oid || ""}</td>
        <td className="dp-wrap">{orderText(o, cur)}</td></tr>)}</tbody></table></div> : <p className="muted">{all.length ? "Nothing matches the search." : "No orders yet."}</p>}</div>);
}


// ── every trade of a deployment, every day, ONE ROW PER LEG (owner 2026-12-12: "enough details about the live trade … the overall P&L chart +
// drawdown chart"; 2026-12-14: "the transactions must be a proper table"): the curve and drawdown of the closed trades, then the table —
// transaction #, day, leg, instrument, side, quantity, entry / exit time and price, why it closed, profit, status, the transaction's profit and
// the running total — search, days, status, CSV. A row opens the leg: its orders at the broker (Live) and its own log
const STAT = { complete: ["run", "executed"], open: ["wait", "open"], rejected: ["bad", "rejected"], cancelled: ["", "cancelled"], placed: ["wait", "placed"] };
const ROLE = { entry: "Entry", stop: "Stop loss", target: "Target", exit: "Exit" };
const hhmmss = t => t ? new Date(t).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const dayTxt = d => d ? new Date(d.length === 10 ? `${d}T00:00:00` : d).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "";
const side = a => a === "B" || a === "buy" ? <span className="dp-side b">BUY</span> : <span className="dp-side s">SELL</span>;
function legSide(L, entry) { const buy = (L.action || "buy") === "buy"; return side(entry ? (buy ? "B" : "S") : (buy ? "S" : "B")); }
function Pill({ st }) { return st ? <span className={`chip ${st[0]} dp-st`}>{st[1]}</span> : null; }
function legState(L, live) {
  if (L.failed) return ["bad", "Not placed"];
  if (L.by_hand) return ["", "Closed at broker"];
  if (L.closed) return ["", "Closed"];
  if (live && !L.traded_in && (L.orders || []).some(o => o.role === "entry")) return ["bad", "Not filled"];
  return ["run", "Open"];
}

// src / multi (2026-12-21): a live portfolio's trades — every quant's, tagged with t.dep (its deployment: chart, log), t.quant, t.live, t.product
export function LiveHistory({ id, d, src, multi }) {
  const [h, setH] = useState(null), [err, setErr] = useState(""), [leg, setLeg] = useState(null), [chart, setChart] = useState(null);
  const [q, setQ] = useState(""), [from, setFrom] = useState(""), [to, setTo] = useState(""), [st, setSt] = useState(""), [order, setOrder] = useState("new"), [n, setN] = useState(50);
  useEffect(() => {
    let off = false;
    const load = () => api(src || `/api/live/deployments/${id}/trades`).then(x => { if (!off) { setH(x); setErr(""); } }).catch(e => { if (!off) setErr(e.message); });
    load(); const t = setInterval(load, 15000); return () => { off = true; clearInterval(t); };
  }, [id, src]);
  const live0 = d.mode === "live" && !(d.settings || {}).shadow;
  const liveOf = t => t && t.live != null ? t.live : live0, depOf = t => (t && t.dep) || id;
  if (!h) return <div className="card c-pad" id="dp-trades"><div className="c-h"><h3>Transactions</h3></div><p className="muted">{err || "Loading…"}</p></div>;
  const T = h.trades || [], S = h.summary || {};
  const openChart = async t => { setChart({ t, path: null, err: "" });
    try { setChart({ t, path: await api(`/api/live/deployments/${depOf(t)}/chart?day=${t.day}&no=${t.no}`), err: "" }); } catch (e) { setChart({ t, path: null, err: e.message }); } };
  const all = T.flatMap(t => t.legs.map((L, i) => {
    const si = L.traded_in || L.signal_in, so = L.failed ? null : L.traded_out || L.signal_out, stt = legState(L, liveOf(t));
    return { t, L, i, first: i === 0, txn: t.txn, day: t.day, ins: L.instrument || L.label || "", act: L.action || "buy", qty: (L.traded_in || {}).qty || L.qty,
      inT: (L.signal_in || {}).time, inP: si ? si.price : null, outT: L.failed ? null : (L.signal_out || {}).time, outP: so ? so.price : null,
      why: L.failed ? `Not placed — ${L.why || "the broker did not take it"}` : (L.signal_out || {}).reason || (L.by_hand ? "closed at the broker by hand" : ""), pnl: L.pnl, st: stt };
  }));
  const w = q.trim().toLowerCase();
  const keep = r => (!from || r.day >= from) && (!to || r.day <= to)
    && (!st || (st === "open" ? r.st[1] === "Open" : st === "closed" ? r.st[1] !== "Open" : st === "won" ? (r.pnl || 0) > 0 : (r.pnl || 0) < 0))
    && (!w || (w.startsWith("#") ? String(r.txn || "") === w.slice(1) : `${r.ins} ${r.why} ${r.day} ${r.st[1]} #${r.txn || ""} ${r.t.quant || ""}`.toLowerCase().includes(w)));
  const rows = all.filter(keep);
  if (order === "new") rows.sort((a, b) => (b.day.localeCompare(a.day)) || ((b.txn || 0) - (a.txn || 0)) || (b.t.no - a.t.no) || (a.i - b.i));
  const days = [...new Set(T.map(t => t.day))].sort();
  const csv = () => saveCsv(`lens-transactions-${multi ? "portfolio-" : ""}${id}.csv`, [...(multi ? ["Quant"] : []), "Txn", "Day", "Leg", "Instrument", "Side", "Qty", "Entry time", "Entry price", "Exit time", "Exit price", "Why closed", "Leg P&L", "Status", "Transaction P&L", "Cumulative"],
    rows.map(r => [...(multi ? [r.t.quant || ""] : []), r.txn ? `#${r.txn}` : "", r.day, r.L.k + 1, r.ins, r.act.toUpperCase(), r.qty, r.inT || "", r.inP, r.outT || "", r.outP, r.why, r.pnl, r.st[1], r.first ? r.t.pnl : "", r.first ? r.t.cum : ""]));
  const wr = S.closed ? Math.round((S.won || 0) / S.closed * 100) : null;
  return (<>
    <div className="tiles" id="dp-all-tiles">
      <div className="tile" id="dp-all-pnl"><span>Completed transactions P&L</span><b className={(S.pnl || 0) >= 0 ? "up" : "down"}>{inr(S.pnl || 0)}</b><small>since {multi ? "this live portfolio" : "this deployment"} started</small></div>
      <div className="tile"><span>Transactions</span><b>{S.closed || 0}</b><small>closed{T.some(t => t.open) ? " · one open now" : ""}</small></div>
      <div className="tile"><span>Won · lost</span><b>{S.won || 0} · {S.lost || 0}</b><small>{wr != null ? `${wr}% won` : "none closed yet"}</small></div>
      <div className="tile"><span>Worst fall</span><b className="down">{inr(S.max_dd || 0)}</b><small>from its best, closed trades</small></div>
    </div>
    {(h.equity || []).length > 0 && <div className="card c-pad" id="dp-curve"><div className="c-h"><h3>Profit and loss</h3><Info label="About the curve">The completed transactions' profit added up, day by day, since it started{multi ? " — every quant together" : ""}. Open trades are not in it until they close.</Info></div>
      <EquityChart series={h.equity}/><DrawdownChart drawdown={h.drawdown} daily={h.daily}/></div>}
    <div className="card c-pad" id="dp-trades"><div className="c-h"><h3>Transactions</h3><span className="chip">{new Set(T.map(t => t.txn || `${t.day}:${t.no}`)).size}</span>
      <Info label="About the table">One row per leg. # is the transaction number (1, 2, 3 … since {multi ? "each quant" : "the deployment"} started — the same in its Log). Entry / exit at {live0 || (multi && T.some(x => x.live)) ? "the prices the broker filled (Live)" : "the engine's prices"}; the transaction's profit and the running total are on its first leg. Click a row for the leg's orders and its log.</Info></div>
      <div className="dp-flt" id="dp-tx-flt">
        <input type="search" className="dp-q" placeholder="Search: a contract, a reason, #12 …" value={q} onChange={e => { setQ(e.target.value); setN(50); }} id="dp-tx-q" aria-label="Search the transactions"/>
        <label className="dp-fl">From<input type="date" value={from} min={days[0]} max={to || days[days.length - 1]} onChange={e => setFrom(e.target.value)} id="dp-tx-from"/></label>
        <label className="dp-fl">To<input type="date" value={to} min={from || days[0]} max={days[days.length - 1]} onChange={e => setTo(e.target.value)} id="dp-tx-to"/></label>
        <span className="seg" id="dp-tx-st">{[["", "All"], ["open", "Open"], ["closed", "Closed"], ["won", "Profit"], ["lost", "Loss"]].map(([k, l]) =>
          <button key={k} type="button" className={st === k ? "on" : ""} onClick={() => setSt(k)}>{l}</button>)}</span>
        <select value={order} onChange={e => setOrder(e.target.value)} id="dp-tx-order" aria-label="Order"><option value="new">Newest first</option><option value="old">Oldest first</option></select>
        {(q || from || to || st) && <button type="button" className="ghost sm" onClick={() => { setQ(""); setFrom(""); setTo(""); setSt(""); }} id="dp-tx-clear">Clear</button>}
        <span className="dp-fr"><small className="muted" id="dp-tx-count">{rows.length} of {all.length} legs</small><button type="button" className="ghost sm" onClick={csv} disabled={!rows.length} id="dp-tx-csv">CSV</button></span></div>
      {rows.length ? <div className="tw dp-tall"><table className="t dp-tx" id="dp-tx"><thead><tr><th>#</th><th>Day</th>{multi && <th>Quant</th>}<th>Leg</th><th>Instrument</th><th>Side</th><th className="num">Qty</th>
        <th>Entry</th><th className="num">Entry price</th><th>Exit</th><th className="num">Exit price</th><th>Why closed</th><th className="num">Leg P&L</th><th>Status</th>
        <th className="num" title="The transaction's profit (all its legs)">Txn P&L</th><th className="num" title="The running total of the closed transactions">Cumulative</th><th/></tr></thead>
        <tbody>{rows.slice(0, n).map(r => { const k = `${r.t.key || `${r.day}:${r.t.no}`}:${r.L.k}`; return (
          <tr key={k} className={`dp-txr ${r.first ? "dp-t1" : ""}`} data-leg={k} data-txn={r.txn || ""} data-failed={r.L.failed ? "1" : undefined} onClick={() => setLeg({ t: r.t, L: r.L })} title="The leg's orders and log">
            <td>{r.txn ? <b>#{r.txn}</b> : "–"}</td><td>{dayTxt(r.day)}</td>{multi && <td className="dp-why" title={r.t.quant}>{r.t.quant}</td>}<td>Leg {r.L.k + 1}</td><td><b>{r.ins}</b></td><td>{side(r.act)}</td><td className="num">{r.qty ?? "–"}</td>
            <td>{r.inT || "–"}</td><td className="num">{px(r.inP)}</td><td>{r.outT || "–"}</td><td className="num">{r.outP != null ? px(r.outP) : "–"}</td>
            <td className="dp-why" title={r.why}>{r.why || "–"}</td>
            <td className={`num ${(r.pnl || 0) >= 0 ? "up" : "down"}`}>{r.pnl != null ? inr(r.pnl) : "–"}</td><td><Pill st={r.st}/></td>
            <td className={`num ${(r.t.pnl || 0) >= 0 ? "up" : "down"}`}>{r.first && r.t.pnl != null ? <b>{inr(r.t.pnl)}</b> : ""}</td>
            <td className={`num ${(r.t.cum || 0) >= 0 ? "up" : "down"}`}>{r.first && r.t.cum != null ? inr(r.t.cum) : ""}</td>
            <td>{r.first && !r.t.failed ? <button type="button" className="ghost sm" onClick={e => { e.stopPropagation(); openChart(r.t); }} id={`dp-chart-${r.day}:${r.t.no}`}>Chart</button> : null}</td></tr>); })}</tbody></table></div>
        : <p className="muted" id="dp-tx-none">{all.length ? "Nothing matches — change the search or the days." : "No transactions yet."}</p>}
      {rows.length > n && <button type="button" className="ghost sm" onClick={() => setN(n + 200)} id="dp-tx-more">Show more ({n} of {rows.length})</button>}</div>
    {leg && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setLeg(null)}><div className="modal wide dp-legm" role="dialog" aria-label="The leg" id="dp-leg">
      <div className="modal-h"><h3>{leg.t.txn ? `#${leg.t.txn} · ` : ""}Leg {leg.L.k + 1} · {leg.L.instrument || leg.L.label}<small className="muted"> · {dayTxt(leg.t.day)} · Qty {(leg.L.traded_in || {}).qty || leg.L.qty} · P/L <span className={(leg.L.pnl || 0) >= 0 ? "up" : "down"}>{leg.L.pnl != null ? inr(leg.L.pnl) : "–"}</span></small></h3>
        <button type="button" className="x" onClick={() => setLeg(null)} aria-label="Close">×</button></div>
      <div className="modal-b"><div className="dp-cards">{liveOf(leg.t) ? ["entry", "stop", "target", "exit"].flatMap(role => leg.L.orders.filter(o => o.role === role).map(o => (
        <div className="dp-oc" key={o.id} data-role={role}><div className="dp-oh"><b>{ROLE[role]}</b> {side(o.side)} <Pill st={STAT[o.status] || STAT.placed}/></div>
          <small className="muted">ID {o.id}</small>
          <dl>
            <dt>Lens signal</dt><dd>{role === "entry" && leg.L.signal_in ? `${px(leg.L.signal_in.price)} · ${leg.L.signal_in.time}` : role !== "entry" && leg.L.signal_out ? `${px(leg.L.signal_out.price)} · ${leg.L.signal_out.time}` : "—"}</dd>
            <dt>Placed</dt><dd>{hhmmss(o.placed_at)}</dd>
            {o.status === "complete" && <><dt>Executed</dt><dd>{hhmmss(o.done_at)}</dd><dt>Traded price</dt><dd><b>{px(o.avg)}</b></dd></>}
            {o.cancelled_at && <><dt>Cancelled</dt><dd>{hhmmss(o.cancelled_at)}</dd></>}
            <dt>Product</dt><dd>NORMAL (NRML)</dd>
            <dt>Order type</dt><dd>{o.type === "SL-LMT" ? "SL L" : o.type === "LMT" ? "LIMIT" : o.type}{o.trigger ? ` · trigger ${px(o.trigger)}` : ""}{o.price ? ` · limit ${px(o.price)}` : ""}</dd>
            <dt>Quantity</dt><dd>{o.qty}</dd><dt>Traded quantity</dt><dd>{o.filled || 0}</dd>
            {o.moves > 0 && <><dt>Trailed</dt><dd>moved {o.moves}×</dd></>}
            {(o.reason || o.status === "cancelled") && <><dt>{o.status === "cancelled" ? "Cancelled because" : "Broker's note"}</dt><dd>{o.reason || (role === "stop" || role === "target"
              ? (leg.L.signal_out ? `${leg.L.signal_out.reason || "The exit"} — the ${role === "stop" ? "stop-loss" : "target"} order was cancelled` : "Cancelled with the exit")
              : "Not filled in time — Lens cancelled it")}</dd></>}
          </dl></div>))) : [["Entry", leg.L.signal_in, true], ["Exit", leg.L.signal_out, false]].map(([nm, sg, en]) => <div className="dp-oc" key={nm}>
            <div className="dp-oh"><b>{nm}</b> {legSide(leg.L, en)}</div>
            <dl><dt>Lens signal</dt><dd>{sg ? `${px(sg.price)} · ${sg.time}` : "—"}</dd>{!en && sg && sg.reason && <><dt>Why</dt><dd>{sg.reason}</dd></>}<dt>Quantity</dt><dd>{leg.L.qty}</dd></dl>
            <small className="muted">{(leg.t.paper != null ? leg.t.paper : d.mode === "paper") ? "Paper: filled at the engine's price, nothing sent to a broker." : "Shadow: worked out, nothing sent."}</small></div>)}
          {leg.L.by_hand && <div className="dp-oc"><div className="dp-oh"><b>Closed at the broker</b></div><small>Closed outside Lens (by hand). Lens cancelled its resting stop / target and sent no exit.</small></div>}
        </div>
        <h4 className="dp-h4">This leg's log</h4>
        {leg.t.txn ? <LogView id={depOf(leg.t)} txn={leg.t.txn} leg={leg.L.k + 1} compact/> : <p className="muted">No transaction number for this row (it has no entry in Lens) — see the Log tab.</p>}</div></div></div>}
    {chart && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setChart(null)}><div className="modal wide" role="dialog" aria-label="The trade's chart" id="dp-chartm">
      <div className="modal-h"><h3>{chart.t.txn ? `#${chart.t.txn} · ` : ""}Trade {chart.t.no} · {dayTxt(chart.t.day)}<small className="muted"> · {chart.t.legs.map(L => L.instrument).join(" + ")}</small></h3>
        <button type="button" className="x" onClick={() => setChart(null)} aria-label="Close">×</button></div>
      <div className="modal-b">{chart.path ? <TradeChart path={chart.path}/> : chart.err ? <div className="err-box">{chart.err}</div> : <p className="muted">Loading the minutes…</p>}</div></div></div>}
  </>);
}
