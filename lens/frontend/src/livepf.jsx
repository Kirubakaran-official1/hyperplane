// Live portfolios (owner 2026-12-20: "a portfolio is different, a portfolio live is different … the portfolio as a proper tab … pause, mode change,
// another portfolio to another account … the complete live portfolio page like the live quant: each quant's performance as a filter, the overall
// P&L and drawdown with cycles"). Each Move to live makes a live portfolio (its own deployments, account, mode); one portfolio may run as several.
import React, { useEffect, useMemo, useState } from "react";
import { api, inr } from "./ui.jsx";
import { go } from "./app.jsx";
import { EquityChart, DrawdownChart } from "./charts.jsx";
import { LiveHistory, DeployDialog } from "./deploy.jsx";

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
  const [pfSet, setPfSet] = useState(false);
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
      <button type="button" className="ghost sm" id="lpf-setall" disabled={busy} onClick={() => setPfSet(true)}>Edit settings for all</button>
      <button type="button" className="sm lnk danger" disabled={busy} onClick={() => act("delete", {}, `Delete the live portfolio “${lp.name}” and its stopped deployments? The portfolio itself and its quants stay.`)}>Delete</button></span>}
    {msg && <small className="muted">{msg}</small>}
    {pfSet && <DeployDialog pfEdit={{ lid: lp.id, name: lp.name, n: ds.length }} onClose={() => setPfSet(false)}
      onDone={r => { setPfSet(false); setMsg(`Saved on ${r.changed} of ${r.of} quants (each a new version)`); reload(); }}/>}
  </div>);
}

// one quant of the live portfolio on its own (owner 2026-12-20: "stop the whole portfolio, or a single quant")
function QuantAct({ d, reload }) {
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState("");
  const live = kind(d) === "Live";
  const act = async (action, ask) => {
    if (ask && !window.confirm(ask)) return;
    setBusy(true); setMsg("");
    try { await api(`/api/live/deployments/${d.id}`, { method: "POST", json: { action } }); reload(); } catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  return (<span className="row" style={{ gap: 6, flexWrap: "nowrap" }} onClick={e => e.stopPropagation()}>
    {d.status === "running" && <button type="button" className="ghost sm" disabled={busy} onClick={() => act("pause")}>Pause</button>}
    {d.status === "paused" && <button type="button" className="ghost sm" disabled={busy} onClick={() => act("resume")}>Resume</button>}
    {(d.status === "running" || d.status === "paused") && <button type="button" className="ghost sm" disabled={busy}
      onClick={() => act("stop", `Stop ${d.name} only? The other quants of this live portfolio go on.${live ? " Its open position is closed." : ""}`)}>Stop</button>}
    {(d.status === "stopped" || d.status === "error") && <button type="button" className="ghost sm" disabled={busy}
      onClick={() => act("start", live ? `Start ${d.name} again with REAL orders?` : "")}>Start</button>}
    <button type="button" className="ghost sm" title="Open this live quant: View details, settings, strategy, versions" onClick={() => go(`/live/${d.id}`)}>{d.status === "stopped" || d.status === "error" ? "Edit" : "Open"}</button>
    {msg && <small className="down">{msg}</small>}</span>);
}

// auto-compound of this live portfolio (owner 2026-12-21: "the compound's live indicator data — what criteria, is it met — like the live quant;
// how many times it compounded / de-compounded and their transactions; on the overall portfolio profit; a warning when the type changes").
// GET /api/live/portfolios/<id>/compound replays the live step's own days (read only) → rules now, counts, every size change.
const fmtV = (v, u) => v == null ? "—" : u === "rs" ? inr(v) : u === "x" ? `${(+v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}×`
  : u === "days" ? `${v} days` : (+v).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const fmtDay = d => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
function Checks({ title, sub, rows, id }) {
  return (<div className="lpf-ck" id={id}><div className="c-h"><b>{title}</b><small className="muted">{sub}</small></div>
    {rows.length ? <table className="t"><thead><tr><th/><th>Rule</th><th className="num">Now</th><th className="num">Needs</th></tr></thead>
      <tbody>{rows.map((r, k) => <tr key={k} data-ok={String(r.ok)}><td><span className={`lpf-ok ${r.ok ? "y" : "n"}`} aria-label={r.ok ? "met" : "not met"}>{r.ok ? "✓" : "✗"}</span></td>
        <td>{r.name}</td><td className="num">{fmtV(r.now, r.unit)}</td><td className="num muted">{r.unit === "val" ? fmtV(r.need, "val") : r.need || "—"}</td></tr>)}</tbody></table>
      : <p className="muted">None for this rule.</p>}</div>);
}

function Compound({ lp }) {
  const [v, setV] = useState(null), [mode, setMode] = useState("safe"), [cap, setCap] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const load = () => api(`/api/live/portfolios/${lp.id}/compound`).then(x => { setV(x); setMode(x.mode || "safe"); setCap(String(Math.round(x.C0 || x.capital || 0))); setErr(""); })
    .catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [lp.id]);
  if (!v) return <div className="card c-pad" id="lpf-comp"><h3>Auto-compound</h3><p className="muted">{err || "Loading…"}</p></div>;
  if (v.gone) return null;
  const NAMES = { ...Object.fromEntries(Object.entries(v.modes).map(([k, m]) => [k, m.name])), funded: "Profit-funded", custom: "My strategy" };
  const SAY = { ...Object.fromEntries(Object.entries(v.modes).map(([k, m]) => [k, m.say])),
    funded: "Grows only when the spare profit pays for a bigger size, cuts after a fall from the high.", custom: "Your saved compound strategy's own conditions." };
  const modes = ["safe", "balanced", "aggressive", "funded", ...(v.has_rules ? ["custom"] : [])];
  const act = async on => {
    const nm = NAMES[mode];
    const ask = !on ? `Turn off auto-compound for “${lp.name}”?\n\nThe lots stay as they are now; nothing grows or shrinks any more.`
      : v.on && v.mode !== mode ? `Change auto-compound from ${NAMES[v.mode]} to ${nm}?\n\n${SAY[mode]}\n\nIt starts again from today with ${inr(+cap || 0)}: its count of compounds and its high begin afresh, and the lots may change after the next close.`
      : v.on ? `Restart ${nm} with ${inr(+cap || 0)}?\n\nIt starts again from today: its count and its high begin afresh.`
      : `Turn on auto-compound (${nm}) for “${lp.name}” with ${inr(+cap || 0)}?\n\n${SAY[mode]}\n\nIt reads the whole portfolio's profit after each close and changes every quant's lots together.`;
    if (!window.confirm(ask)) return;
    setErr(""); setBusy(true);
    try { await api(`/api/portfolios/${v.pid}/compound`, { method: "POST", json: { on, mode, capital: +String(cap).replace(/\D/g, "") || null } }); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="card c-pad" id="lpf-comp">
    <div className="c-h"><h3>Auto-compound</h3>
      <span className={`chip ${v.on ? (v.stopped ? "bad" : "run") : ""}`} id="lpf-comp-state">{v.on ? (v.stopped ? "Stopped at the floor" : `On · ${NAMES[v.mode] || v.mode}${v.strategy_name && v.mode === "custom" ? ` (${v.strategy_name})` : ""} · ${v.size}×`) : "Off"}</span>
      {v.other && <small className="muted">On for another live copy (LP{v.other}) of this portfolio — one copy compounds at a time.</small>}</div>
    {v.on && <p className="muted lpf-rule" id="lpf-comp-rule">{v.rule} It reads the profit of every quant of this live portfolio together and moves all their lots together.</p>}
    {v.on && <div className="tiles" id="lpf-comp-tiles">
      <div className="tile"><span>Size now</span><b>{v.size}×</b><small>of the starting lots · since {fmtDay(v.start)}</small></div>
      <div className="tile"><span>Compounded</span><b className="up">▲ {v.compounds}</b><small>times the lots grew</small></div>
      <div className="tile"><span>De-compounded</span><b className="down">▼ {v.decompounds}</b><small>times the lots were cut</small></div>
      <div className="tile"><span>Account</span><b>{inr(v.eq)}</b><small>high {inr(v.high)} · fall {inr(v.fall)}</small></div>
      <div className="tile"><span>Protected floor</span><b>{inr(v.floor)}</b><small>{v.days} trading days counted</small></div>
    </div>}
    {v.on && <div className="lpf-cks">
      <Checks id="lpf-ck-up" title="Compounds at the next close when all of these hold" sub="the values after the last close" rows={v.checks.up}/>
      <Checks id="lpf-ck-dn" title="De-compounds when any of these holds" sub="the floor pauses every quant" rows={v.checks.down}/></div>}
    {v.on && <div className="tw"><table className="t" id="lpf-comp-lots"><thead><tr><th>Quant</th><th className="num">Starting lots (1×)</th><th className="num">Lots now</th></tr></thead>
      <tbody>{v.lots.map(l => <tr key={l.q}><td>{l.name}<small className="muted"> · Q{l.q}</small></td><td className="num">{l.start}</td><td className="num"><b>{l.now}</b></td></tr>)}</tbody></table></div>}
    {v.on && <><h4 className="dp-h4">Compound and de-compound transactions</h4>
      {v.tx.length ? <div className="tw dp-tall"><table className="t" id="lpf-comp-tx"><thead><tr><th>Day</th><th>What</th><th className="num">Size</th><th className="num">Account</th>
        <th className="num">Day's P&L</th><th>Why</th><th>Lots</th></tr></thead>
        <tbody>{v.tx.map((x, k) => <tr key={k} data-act={x.act}><td>{fmtDay(x.day)}</td>
          <td><span className={`chip ${x.act === "compound" ? "run" : "bad"}`}>{x.act === "compound" ? "▲ Compound" : "▼ De-compound"}</span></td>
          <td className="num">{x.from}× → <b>{x.to}×</b></td><td className="num">{inr(x.eq)}</td><td className={`num ${x.pnl >= 0 ? "up" : "down"}`}>{inr(x.pnl)}</td>
          <td className="dp-why" title={x.why}>{x.why}</td><td className="dp-why">{x.lots.filter(l => l.from !== l.to).map(l => `Q${l.q} ${l.from} → ${l.to}`).join(" · ") || "no lot change yet"}</td></tr>)}</tbody></table></div>
        : <p className="muted" id="lpf-comp-notx">No compound or de-compound yet — the size is still {v.size}×.</p>}</>}
    {v.on && v.below_one && <p className="dp-warn" id="lpf-comp-below">The size ({v.size}×) is below one lot for some quants — Lens never trades less than 1 lot, so those
      quants keep trading 1 lot until the size grows back.</p>}
    {v.on && !v.same && <p className="muted">Note: this view and the live state differ — the next close brings them together.</p>}
    <div className="row lpf-comp-ctl" style={{ gap: 8, flexWrap: "wrap", alignItems: "center", marginTop: 10 }}>
      <span className="seg sm" id="lpf-comp-mode">{modes.map(k => <button key={k} type="button" data-mode={k} className={mode === k ? "on" : ""} onClick={() => setMode(k)} title={SAY[k]}>{NAMES[k]}</button>)}</span>
      <label className="row" style={{ gap: 6, alignItems: "center" }}><small className="muted">Money for it</small>
        <input id="lpf-comp-cap" inputMode="numeric" style={{ width: 120 }} value={Number(cap || 0).toLocaleString("en-IN")} onChange={e => setCap(e.target.value.replace(/\D/g, ""))}/></label>
      <button type="button" className="primary sm" id="lpf-comp-go" disabled={busy || !!v.other} onClick={() => act(true)}>{v.on ? (v.mode !== mode ? `Change to ${NAMES[mode]}` : "Restart") : "Turn on"}</button>
      {v.on && <button type="button" className="ghost sm" id="lpf-comp-off" disabled={busy} onClick={() => act(false)}>Turn off</button>}
    </div>
    {err && <div className="err-box" role="alert">{err}</div>}</div>);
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
    <div className="card c-pad"><h3>Each quant</h3><div className="tw"><table className="t"><thead><tr><th>On</th><th>Deployment</th><th>Mode</th><th className="num">Lots</th><th className="num">Live profit</th><th className="num">Days</th><th>Status</th><th></th></tr></thead>
      <tbody>{lp.deployments.map(d => { const p = d.days.reduce((a, x) => a + x[1], 0), live = !off.has(d.id);
        return <tr key={d.id} className="click" style={live ? undefined : { opacity: 0.45 }} onClick={() => go(`/live/${d.id}`)}>
          <td onClick={e => e.stopPropagation()}><input type="checkbox" checked={live} aria-label={`Include ${d.name}`} disabled={live && on.length <= 1}
            onChange={() => setOff(o => { const n = new Set(o); if (n.has(d.id)) n.delete(d.id); else n.add(d.id); return n; })}/></td>
          <td>{d.name}<small className="muted"> L{d.id} · v{d.version || 1} · from Q{d.quant_id}</small></td><td>{kind(d)}{d.account ? ` · ${d.account}` : ""}</td><td className="num">{d.lot_mult}</td>
          <td className={`num ${p >= 0 ? "up" : "down"}`}>{d.days.length ? inr(p) : "—"}</td><td className="num">{d.days.length}</td><td>{d.status}</td><td><QuantAct d={d} reload={reload}/></td></tr>; })}</tbody></table></div></div>
    <Compound lp={lp}/>
    <LiveHistory id={lp.id} d={{ mode: "paper", settings: {} }} src={`/api/live/portfolios/${lp.id}/trades`} multi/>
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
