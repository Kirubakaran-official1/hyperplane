// Dashboard — the first page after sign-in: the person's backtest numbers, the best quant, favourites, recent runs, the data available.
import React, { useEffect, useState } from "react";
import { api, fmtDT, inr, inrShort, QuantName, StatusChip } from "./ui.jsx";
import { go } from "./app.jsx";

function QuantCard({ q }) {
  const m = q.metrics || {};
  return (
    <div role="link" tabIndex={0} className="card qc" onClick={() => go(`/quants/${q.id}`)} onKeyDown={e => { if (e.key === "Enter") go(`/quants/${q.id}`); }}>
      <div className="qc-h"><QuantName id={q.id} name={q.name}/><span className="chip">{q.idx}</span></div>
      <small className="muted">{q.folder || "No folder"} · {q.d_from} → {q.d_to}</small>
      {q.status === "done" ? <div className="qc-m">
        <div><span>Profit</span><b className={m.profit >= 0 ? "up" : "down"}>{inrShort(m.profit)}</b></div>
        <div><span>Win</span><b>{m.win_pct}%</b></div>
        <div><span>Risk / 5</span><b className={m.risk_per_trade >= 1 ? "up" : "down"}>{m.risk_per_trade}</b></div>
        <div><span>Max DD</span><b className="down">{inrShort(m.max_drawdown)}</b></div>
      </div> : <div><StatusChip status={q.status} progress={q.progress}/></div>}
    </div>);
}

export function Dashboard() {
  const [d, setD] = useState(null), [err, setErr] = useState("");
  const load = () => api("/api/dash").then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  useEffect(() => { if (!d || !d.counts.running) return; const t = setInterval(load, 3000); return () => clearInterval(t); }, [d && d.counts.running]);
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const k = d.counts, data = Object.entries(d.data), b = d.best;
  return (<>
    <div className="row"><div style={{ flex: 1, minWidth: 0 }}>
      <h1 className="h1">Your backtests</h1>
      <p className="muted small" id="dash-data">{data.length ? <>Data ready: {data.map(([i, v]) => `${i} ${v.first} → ${v.last}`).join(" · ")}</> : "The market data is being prepared — backtests open once it's ready."}</p></div>
      <button type="button" className="primary" id="dash-create" onClick={() => go("/quants/new")}>+ Create quant</button></div>
    <div className="tiles" id="dash-tiles">
      <div className="tile"><span>Total runs</span><b>{k.runs}</b><small>{k.done} finished{k.running ? ` · ${k.running} running` : ""}</small></div>
      <div className="tile"><span>Quants</span><b>{k.quants}</b><small>in {k.folders} folder{k.folders === 1 ? "" : "s"}</small></div>
      <div className="tile"><span>Runs this month</span><b>{k.runs_month}</b></div>
      <div className="tile"><span>Best quant</span>{b ? <><b className={(b.metrics || {}).profit >= 0 ? "up" : "down"}>{inrShort((b.metrics || {}).profit)}</b>
        <small><QuantName id={b.id} name={b.name} onOpen={() => go(`/quants/${b.id}`)}/></small></> : <><b>—</b><small>run a quant to see it here</small></>}</div>
    </div>
    <div className="c-h"><h3>★ Favourites</h3></div>
    {d.favourites.length ? <div className="qgrid" id="dash-favs">{d.favourites.map(q => <QuantCard key={q.id} q={q}/>)}</div>
      : <div className="card empty">Star a quant (☆ in Quants) to keep it here.</div>}
    <div className="card c-pad"><div className="c-h"><h3>Recent runs</h3><button type="button" className="ghost sm" onClick={() => go("/quants")}>All quants</button></div>
      <div className="tw"><table className="t" id="dash-recent"><thead><tr><th>Quant</th><th>Status</th><th className="num">Profit</th><th className="num">Win %</th><th className="num">Risk / 5</th><th>Run</th></tr></thead>
        <tbody>{d.recent.map(r => { const m = r.metrics || {};
          return <tr key={r.id} className="click" onClick={() => go(`/runs/${r.id}`)}><td><b>{r.name || "Backtest"}</b></td><td><StatusChip status={r.status} progress={r.progress}/></td>
            <td className={`num ${m.profit >= 0 ? "up" : "down"}`}>{m.profit != null ? inr(m.profit) : "—"}</td><td className="num">{m.win_pct ?? "—"}</td>
            <td className="num">{m.risk_per_trade ?? "—"}</td><td>{fmtDT(r.created_at)}</td></tr>; })}
          {!d.recent.length && <tr><td colSpan={6} className="empty">No runs yet — create your first quant.</td></tr>}</tbody></table></div></div>
  </>);
}
