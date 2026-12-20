// Live portfolios (owner 2026-12-20: "a portfolio is different, a portfolio live is different … the portfolio as a proper tab … pause, mode change,
// another portfolio to another account … the complete live portfolio page like the live quant: each quant's performance as a filter, the overall
// P&L and drawdown with cycles"). Each Move to live makes a live portfolio (its own deployments, account, mode); one portfolio may run as several.
import React, { useEffect, useMemo, useState } from "react";
import { api, inr } from "./ui.jsx";
import { go } from "./app.jsx";
import { EquityChart, DrawdownChart } from "./charts.jsx";

const kind = d => d.mode === "paper" ? "Paper" : d.shadow === "true" ? "Shadow" : "Live";
const modeOf = ds => [...new Set(ds.map(kind))].join(" + ");
const accOf = ds => [...new Set(ds.map(d => d.account).filter(Boolean))].join(", ") || "—";
const stOf = ds => { const n = s => ds.filter(d => d.status === s).length; return [["running", "running"], ["paused", "paused"], ["stopping", "stopping"], ["stopped", "stopped"], ["error", "error"]]
  .filter(([s]) => n(s)).map(([s, w]) => `${n(s)} ${w}`).join(" · "); };
const pnlOf = ds => ds.reduce((a, d) => a + d.days.reduce((b, x) => b + x[1], 0), 0);

// the day-by-day series of the chosen deployments → equity, drawdown (≤ 0), daily
function series(ds) {
  const by = new Map();
  ds.forEach(d => d.days.forEach(([day, p]) => by.set(day, (by.get(day) || 0) + p)));
  const days = [...by.keys()].sort();
  let cum = 0, peak = 0, worst = 0;
  const equity = [], drawdown = [], daily = [];
  days.forEach(day => { const p = by.get(day); cum += p; peak = Math.max(peak, cum); worst = Math.min(worst, cum - peak);
    equity.push([day, Math.round(cum * 100) / 100]); drawdown.push([day, Math.round((cum - peak) * 100) / 100]); daily.push([day, Math.round(p * 100) / 100]); });
  return { equity, drawdown, daily, profit: cum, worst, days: days.length };
}

function Actions({ lp, reload }) {
  const [msg, setMsg] = useState(""), [busy, setBusy] = useState(false), [mode, setMode] = useState(""), [acc, setAcc] = useState(""), [accs, setAccs] = useState([]);
  const ds = lp.deployments, allStopped = ds.every(d => d.status === "stopped" || d.status === "error");
  useEffect(() => { api("/api/brokers").then(r => setAccs((r && (r.accounts || r)) || [])).catch(() => {}); }, []);
  const act = async (action, extra = {}, ask = "") => {
    if (ask && !window.confirm(ask)) return;
    setBusy(true); setMsg("");
    try { const r = await api(`/api/live/portfolios/${lp.id}`, { method: "POST", json: { action, ...extra } });
      setMsg(r.skipped && r.skipped.length ? `Done ${r.done} · not done: ${r.skipped.join("; ")}` : r.changed != null ? `Mode changed on ${r.changed}` : `Done on ${r.done}`); reload(); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const live = ds.some(d => kind(d) === "Live");
  return (<div className="row lpf-act" style={{ gap: 6, flexWrap: "wrap", alignItems: "center" }}>
    <button type="button" className="ghost sm" disabled={busy} onClick={() => act("pause", {}, live ? "Pause every deployment of this live portfolio? No new trades today; open trades stay managed." : "")}>Pause all</button>
    <button type="button" className="ghost sm" disabled={busy} onClick={() => act("resume")}>Resume all</button>
    <button type="button" className="ghost sm" disabled={busy} onClick={() => act("stop", {}, `Stop every deployment of “${lp.name}”?${live ? " Live orders: their open positions are closed by the stop." : ""}`)}>Stop all</button>
    <button type="button" className="ghost sm" disabled={busy || !allStopped} onClick={() => act("start", {}, live ? "Start every deployment again? Live sends REAL orders (the account must be signed in today)." : "")}>Start all</button>
    {allStopped && <span className="row" style={{ gap: 6 }}>
      <select value={mode} onChange={e => setMode(e.target.value)} aria-label="New mode"><option value="">Change mode…</option><option value="paper">Paper</option><option value="shadow">Shadow (live prices, no orders)</option><option value="live">Live (real orders)</option></select>
      {mode && mode !== "paper" && <select value={acc} onChange={e => setAcc(e.target.value)} aria-label="Account"><option value="">Account…</option>
        {accs.map(a => <option key={a.id} value={a.id}>{a.label || `${a.broker || ""} ${a.client_id || a.id}`}</option>)}</select>}
      {mode && <button type="button" className="primary sm" disabled={busy || (mode === "live" && !acc)}
        onClick={() => act("mode", { mode, account_id: acc ? +acc : null }, mode === "live" ? "Switch this live portfolio to LIVE — real orders at the broker when you start it?" : "")}>Apply</button>}
      <button type="button" className="sm lnk danger" disabled={busy} onClick={() => act("delete", {}, `Delete the live portfolio “${lp.name}” and its stopped deployments? The portfolio itself and its quants stay.`)}>Delete</button></span>}
    {msg && <small className="muted">{msg}</small>}
  </div>);
}

function Detail({ lp, reload }) {
  const [off, setOff] = useState(() => new Set());
  const on = lp.deployments.filter(d => !off.has(d.id));
  const S = useMemo(() => series(on), [lp, off]);
  return (<div id="lpf-detail">
    <div className="c-h"><button type="button" className="lnk" onClick={() => go("/live/portfolios")}>← Live portfolios</button></div>
    <div className="card c-pad"><div className="c-h"><h3>{lp.name}</h3><small className="muted">LP{lp.id} · {modeOf(lp.deployments)} · {accOf(lp.deployments)} · {stOf(lp.deployments)}</small></div>
      <Actions lp={lp} reload={reload}/></div>
    <div className="tiles">
      <div className="tile"><span>Live profit</span><b className={S.profit >= 0 ? "up" : "down"}>{inr(S.profit)}</b><small>closed trades · the quants ticked</small></div>
      <div className="tile"><span>Live drawdown</span><b className="down">{inr(S.worst)}</b><small>deepest fall from a high</small></div>
      <div className="tile"><span>Live days</span><b>{S.days}</b><small>days with a closed trade</small></div>
      <div className="tile"><span>Quants</span><b>{on.length}<small> of {lp.deployments.length}</small></b><small>tick off to see without one</small></div>
    </div>
    {S.days ? <div className="card c-pad"><EquityChart series={S.equity}/><DrawdownChart drawdown={S.drawdown} daily={S.daily}/></div>
      : <div className="card c-pad muted">No closed live trade yet — the curve, drawdown and its cycles appear after the first one.</div>}
    <div className="card c-pad"><h3>Each quant</h3><div className="tw"><table className="t"><thead><tr><th>On</th><th>Deployment</th><th>Mode</th><th className="num">Lots</th><th className="num">Live profit</th><th className="num">Days</th><th>Status</th></tr></thead>
      <tbody>{lp.deployments.map(d => { const p = d.days.reduce((a, x) => a + x[1], 0), live = !off.has(d.id);
        return <tr key={d.id} className="click" style={live ? undefined : { opacity: 0.45 }} onClick={() => go(`/live/${d.id}`)}>
          <td onClick={e => e.stopPropagation()}><input type="checkbox" checked={live} aria-label={`Include ${d.name}`} disabled={live && on.length <= 1}
            onChange={() => setOff(o => { const n = new Set(o); if (n.has(d.id)) n.delete(d.id); else n.add(d.id); return n; })}/></td>
          <td>{d.name}<small className="muted">Q{d.quant_id}</small></td><td>{kind(d)}{d.account ? ` · ${d.account}` : ""}</td><td className="num">{d.lot_mult}</td>
          <td className={`num ${p >= 0 ? "up" : "down"}`}>{d.days.length ? inr(p) : "—"}</td><td className="num">{d.days.length}</td><td>{d.status}</td></tr>; })}</tbody></table></div></div>
  </div>);
}

export function LivePortfolios({ pf }) {
  const [list, setList] = useState(null), [err, setErr] = useState("");
  const load = () => api("/api/live/portfolios").then(x => { setList(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, []);
  if (!list) return <p className="muted">{err || "Loading…"}</p>;
  if (pf) { const lp = list.find(x => x.id === pf); return lp ? <Detail lp={lp} reload={load}/> : <p className="muted">This live portfolio no longer exists. <a href="/live/portfolios" onClick={e => { e.preventDefault(); go("/live/portfolios"); }}>All live portfolios</a></p>; }
  if (!list.length) return <div className="card c-pad muted" id="lpf-empty">No live portfolio yet — open a portfolio (Portfolios) and press “Move to live”. Each Move to live makes its own live portfolio, so one portfolio can run on several accounts or modes.</div>;
  return (<div className="card c-pad" id="lpf-list"><div className="tw"><table className="t"><thead><tr><th>Live portfolio</th><th>Mode</th><th>Account</th><th className="num">Quants</th><th className="num">Live profit</th><th>Status</th><th></th></tr></thead>
    <tbody>{list.map(lp => { const p = pnlOf(lp.deployments);
      return <tr key={lp.id} data-lpf={lp.id}><td><a href={`/live/portfolios/${lp.id}`} onClick={e => { e.preventDefault(); go(`/live/portfolios/${lp.id}`); }}><b>{lp.name}</b></a>
          <small className="muted">LP{lp.id} · from portfolio {lp.portfolio_id} · since {String(lp.created_at).slice(0, 10)}</small></td>
        <td>{modeOf(lp.deployments)}</td><td>{accOf(lp.deployments)}</td><td className="num">{lp.deployments.length}</td>
        <td className={`num ${p >= 0 ? "up" : "down"}`}>{inr(p)}</td><td>{stOf(lp.deployments)}</td><td><Actions lp={lp} reload={load}/></td></tr>; })}</tbody></table></div></div>);
}
