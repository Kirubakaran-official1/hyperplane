// Quants — the person's saved backtests in folders (one level). Create quant on top; each row shows its key numbers; a click opens its result.
// Tick two or more finished quants to see them together as one portfolio (owner 2026-11-21).
import React, { useEffect, useMemo, useState } from "react";
import { api, fmtDT, inr, QuantName, StatusChip } from "./ui.jsx";
import { mktName } from "./builder.jsx";
import { go } from "./app.jsx";
import { CopyStatus, ExportModal, ImportModal } from "./transfer.jsx";

function Ask({ title, label, value = "", onOk, onClose, options }) {
  const [v, setV] = useState(value), [err, setErr] = useState("");
  const ok = async () => { try { await onOk(v); onClose(); } catch (e) { setErr(e.message); } };
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ maxWidth: 420 }} role="dialog" aria-label={title}>
        <div className="modal-h"><h3>{title}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <label className="fld">{label}{options
            ? <select id="ask-v" value={v} onChange={e => setV(e.target.value)}>{options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
            : <input id="ask-v" value={v} onChange={e => setV(e.target.value)} maxLength={60} autoFocus onKeyDown={e => e.key === "Enter" && ok()}/>}</label>
          {err && <div className="err-box" role="alert">{err}</div>}
        </div>
        <div className="modal-f"><button type="button" className="ghost" onClick={onClose}>Cancel</button><button type="button" className="primary sm" id="ask-ok" onClick={ok}>OK</button></div>
      </div>
    </div>);
}

// Search: a quant id ("Q12", "12", or several: "Q12, Q45") finds those quants exactly; other words search name, script and folder.
function matchQ(x, q) {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  const parts = t.split(/[\s,]+/).filter(Boolean);
  if (parts.every(p => /^q?\d+$/.test(p))) return parts.some(p => Number(p.replace("q", "")) === x.id);
  return `q${x.id} ${x.name} ${x.idx} ${x.folder || ""}`.toLowerCase().includes(t);
}

export function Quants({ market = "nse" }) {
  const mcx = market === "mcx", delta = market === "delta";                                     // round 58: the Quant – Commodity tab lists the commodity quants
  const [qs, setQs] = useState(null), [fs, setFs] = useState([]), [f, setF] = useState("all"), [q, setQ] = useState(""), [msg, setMsg] = useState(""), [ask, setAsk] = useState(null);
  const [menu, setMenu] = useState(null), [pick, setPick] = useState([]), [tx, setTx] = useState(null), [kick, setKick] = useState(0);
  const toggle = id => setPick(p => (p.includes(id) ? p.filter(x => x !== id) : [...p, id].slice(0, 20)));
  useEffect(() => {
    if (menu == null) return;
    const close = e => { if (!e.target.closest(".more")) setMenu(null); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);
  const load = () => Promise.all([api("/api/quants"), api("/api/folders")]).then(([a, b]) => { setQs(a.filter(x => mktName(x) === market)); setFs(b); setMsg(m => m && m.startsWith("Lens could not be reached") ? "" : m); }).catch(e => setMsg(e.message));
  useEffect(() => { setQs(null); setF("all"); setPick([]); load(); }, [market]);
  const live = qs && qs.some(x => ["queued", "running"].includes(x.status));
  useEffect(() => { if (!live) return; const t = setInterval(load, 2500); return () => clearInterval(t); }, [live]);
  const post = async (path, json) => { setMsg(""); try { const r = await api(path, { method: "POST", json }); await load(); return r; } catch (e) { setMsg(e.message); } };
  const shown = useMemo(() => (qs || []).filter(x => (f === "all" || (f === "none" ? !x.folder_id : String(x.folder_id) === f))
    && matchQ(x, q)), [qs, f, q]);
  if (!qs) return <p className="muted">{msg || "Loading…"}</p>;
  const groups = f === "all" ? [...fs.map(x => [x, shown.filter(s => s.folder_id === x.id)]), [null, shown.filter(s => !s.folder_id)]] : [[fs.find(x => String(x.id) === f) || null, shown]];
  const row = x => { const m = x.metrics || {}, stop = e => e.stopPropagation();
    return <tr key={x.id} className={`click ${pick.includes(x.id) ? "picked" : ""}`} data-quant={x.id} onClick={() => go(`/quants/${x.id}`)}>
      <td style={{ width: 28 }} onClick={stop}><input type="checkbox" className="q-pick" aria-label={`Add ${x.name} to a portfolio`} title={x.status === "done" ? "Add to a portfolio" : "Only finished quants can join a portfolio"}
        disabled={x.status !== "done"} checked={pick.includes(x.id)} onChange={() => toggle(x.id)}/></td>
      <td style={{ width: 28 }}><button type="button" className={`star ${x.favourite ? "on" : ""}`} aria-label={x.favourite ? "Remove from favourites" : "Add to favourites"}
        onClick={e => { stop(e); post(`/api/quants/${x.id}`, { favourite: !x.favourite }); }}>{x.favourite ? "★" : "☆"}</button></td>
      <td><QuantName id={x.id} name={x.name} link/><small>Q{x.id} · {x.idx} · {x.d_from} → {x.d_to}</small></td>
      <td><StatusChip status={x.status} progress={x.progress}/></td>
      <td className={`num ${m.profit >= 0 ? "up" : "down"}`}>{m.profit != null ? inr(m.profit) : "—"}</td>
      <td className="num">{m.win_pct != null ? `${m.win_pct}%` : "—"}</td><td className="num">{m.trades ?? "—"}</td>
      <td className={`num ${m.risk_per_trade >= 1 ? "up" : m.risk_per_trade != null ? "down" : ""}`}>{m.risk_per_trade ?? "—"}</td>
      <td className="num">{m.max_drawdown != null ? inr(m.max_drawdown) : "—"}</td>
      <td className="num" data-opts={x.optimizations || 0} onClick={stop}>{x.optimizations ? <button type="button" className="ghost sm" title="Open its optimizations"
        onClick={() => go(`/quants/${x.id}/optimise`)}>{x.optimizations}{x.optimizations_starred ? <span className="opt-st"> ★{x.optimizations_starred}</span> : null}</button> : <span className="muted">0</span>}</td>
      <td>{fmtDT(x.ended_at || x.updated_at)}</td>
      <td onClick={stop}><div className="acts">
        {!x.run_id && (x.rerun_pending ? <span className="q-wait" title="Copied from another Lens — its backtest runs here by itself, two at a time">Runs here soon</span>
          : <button type="button" className="primary sm" onClick={() => post(`/api/quants/${x.id}`, { run: true })}>Run</button>)}
        <button type="button" className="ghost sm" onClick={() => go(`/quants/new?from=${x.id}`)}>Copy and edit</button>
        <span className="more"><button type="button" className="ghost sm" aria-label="More" aria-haspopup="menu" onClick={() => setMenu(menu === x.id ? null : x.id)}>⋯</button>
          {menu === x.id && <span className="more-m" role="menu">
            <button type="button" role="menuitem" onClick={() => { setMenu(null); setAsk({ title: "Move to folder", label: "Folder", value: x.folder_id ? String(x.folder_id) : "",
              options: [["", "No folder"], ...fs.map(y => [String(y.id), y.name])], onOk: v => api(`/api/quants/${x.id}`, { method: "POST", json: { move: true, folder_id: v ? +v : null } }).then(load) }); }}>Move to folder</button>
            <button type="button" role="menuitem" className="down" onClick={() => { setMenu(null); if (window.confirm(`Delete "${x.name}" and all its runs?`)) post(`/api/quants/${x.id}/delete`, {}); }}>Delete</button>
          </span>}</span>
      </div></td></tr>; };
  return (<>
    <div className="row">
      <button type="button" className="primary" id="q-create" onClick={() => go(market === "nse" ? "/quants/new" : `/quants/new?market=${market}`)}>{delta ? "+ Create Delta quant" : mcx ? "+ Create commodity quant" : "+ Create quant"}</button>
      <button type="button" className="ghost" id="q-folder" onClick={() => setAsk({ title: "New folder", label: "Folder name",
        onOk: v => api("/api/folders", { method: "POST", json: { name: v.trim() } }).then(load) })}>+ New folder</button>
      <button type="button" className="ghost" id="q-import" title="Bring quants, portfolios and optimizations from another Lens" onClick={() => setTx("import")}>Import</button>
      <button type="button" className="ghost" id="q-export" title="A file with all your quants and portfolios, for another Lens" onClick={() => setTx("export")}>Export</button>
      <input className="q-search" placeholder="Search quants — name or id (Q12, Q45)" value={q} onChange={e => setQ(e.target.value)} id="q-search"/>
    </div>
    <CopyStatus onChange={load} kick={kick}/>
    <div className="row" id="q-folders">
      {[["all", `All (${qs.length})`], ...fs.map(x => [String(x.id), `📁 ${x.name} (${x.quants})`]), ["none", `No folder (${qs.filter(x => !x.folder_id).length})`]].map(([k, l]) =>
        <button key={k} type="button" className={`fchip ${f === k ? "on" : ""}`} onClick={() => setF(k)}>{l}</button>)}
    </div>
    {msg && <div className="err-box" role="alert">{msg}</div>}
    {!qs.length ? (delta ? <div className="card empty" id="q-empty">No Delta Exchange quants yet. <a href="/quants/new?market=delta" onClick={e => { e.preventDefault(); go("/quants/new?market=delta"); }}>Create your first Delta quant</a> — Bitcoin, Ether, Solana, US stocks or gold: add indicators, set when to enter and exit, choose the perpetual future or the day's option, and run.</div>
      : mcx ? <div className="card empty" id="q-empty">No commodity quants yet. <a href="/quants/new?market=mcx" onClick={e => { e.preventDefault(); go("/quants/new?market=mcx"); }}>Create your first commodity quant</a> — gold, silver, crude oil …: pick a commodity, add indicators, set when to enter and exit, choose its futures or options, and run (MCX hours, 09:00 – 23:55).</div>
      : <div className="card empty" id="q-empty">No quants yet. <a href="/quants/new" onClick={e => { e.preventDefault(); go("/quants/new"); }}>Create your first quant</a> — pick an index, add indicators, set when to enter and exit, choose the legs, and run.</div>)
      : groups.map(([fo, list]) => (f === "all" && !list.length && (fo || fs.length)) ? null : (
        <div key={fo ? fo.id : "none"} className="card c-pad" data-folder={fo ? fo.name : "none"}>
          <div className="c-h"><h3>{fo ? `📁 ${fo.name}` : "No folder"}</h3>
            {fo && <><button type="button" className="ghost sm" onClick={() => setAsk({ title: "Rename folder", label: "Folder name", value: fo.name,
              onOk: v => api(`/api/folders/${fo.id}`, { method: "POST", json: { name: v.trim() } }).then(load) })}>Rename</button>
              <button type="button" className="ghost sm" onClick={() => window.confirm(`Delete the folder "${fo.name}"? Its quants stay, outside any folder.`) && post(`/api/folders/${fo.id}`, { delete: true })}>Delete folder</button></>}</div>
          <div className="tw"><table className="t q-t"><thead><tr><th/><th/><th>Quant</th><th>Last run</th><th className="num">Profit</th><th className="num">Win %</th><th className="num">Trades</th>
            <th className="num">Risk / 5</th><th className="num">Max drawdown</th><th className="num" title="Optimizer runs of this quant (★ starred)">Optimizations</th><th>Updated</th><th/></tr></thead>
            <tbody>{list.map(row)}{!list.length && <tr><td colSpan={12} className="empty">Empty folder.</td></tr>}</tbody></table></div>
        </div>))}
    {pick.length > 0 && <div className="pick-bar" id="q-pickbar" role="region" aria-label="Portfolio">
      <b>{pick.length} selected</b><span className="muted small">{pick.length < 2 ? "Tick one more finished quant to see them as one portfolio." : "Their trades together: one profit curve, one drawdown, one set of numbers."}</span>
      <button type="button" className="primary sm" id="q-portfolio" disabled={pick.length < 2} onClick={() => go(`/portfolio?q=${pick.join(",")}`)}>View as portfolio</button>
      <button type="button" className="ghost sm" onClick={() => setPick([])}>Clear</button></div>}
    {ask && <Ask {...ask} onClose={() => setAsk(null)}/>}
    {tx === "import" && <ImportModal onClose={() => setTx(null)} onDone={() => { load(); setKick(k => k + 1); }}/>}
    {tx === "export" && <ExportModal onClose={() => setTx(null)}/>}
  </>);
}
