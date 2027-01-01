// "+ Add quants" (owner 2026-12-27: "add new quants into the existing portfolio and the live portfolio as well"): one centred window for both —
// the live portfolio (POST /api/live/portfolios/<id>/quants) and the saved one (pm.jsx addQuants). Only quants with a finished backtest.
import React, { useEffect, useState } from "react";
import { api, inrShort as rs } from "./ui.jsx";
import { mktName } from "./builder.jsx";

export function AddQuants({ title, note, have, onAdd, onClose, askSaved, confirm, cta = "Add" }) {
  const [quants, setQuants] = useState(null), [q, setQ] = useState(""), [mkt, setMkt] = useState("all"), [picks, setPicks] = useState({});
  const [saved, setSaved] = useState(true), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { api("/api/quants").then(r => setQuants(r.filter(x => x.status === "done"))).catch(e => setErr(e.message)); }, []);
  useEffect(() => { const k = e => e.key === "Escape" && !busy && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, [busy]);
  const Q = q.trim().toLowerCase(), left = (quants || []).filter(x => !have.has(x.id));
  const list = left.filter(x => (mkt === "all" || mktName(x) === mkt) && (!Q || `q${x.id} ${x.name} ${x.idx} ${x.folder || ""}`.toLowerCase().includes(Q)));
  const ids = Object.keys(picks).map(Number), bad = ids.some(id => !(+picks[id] >= 1));
  const toggle = id => setPicks(p => { const n = { ...p }; if (n[id] != null) delete n[id]; else n[id] = "1"; return n; });
  const add = async () => {
    if (confirm && !window.confirm(confirm(ids.length))) return;
    setErr(""); setBusy(true);
    try { await onAdd(ids.map(id => ({ id, lots: +picks[id] })), saved); } catch (e) { setErr(e.message); setBusy(false); }
  };
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && !busy && onClose()}><div className="modal aq" role="dialog" aria-modal="true" aria-label={title} id="aq">
    <div className="modal-h"><h3>{title}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
    <div className="modal-b">
      {note && <p className="muted" id="aq-note">{note}</p>}
      <div className="pm-pickbar"><input id="aq-q" autoFocus placeholder="Search — name, Q12, NIFTY, folder…" value={q} onChange={e => setQ(e.target.value)}/>
        <div className="pm-seg">{[["all", "All"], ["nse", "NSE"], ["mcx", "Commodity"], ["delta", "Delta"]].map(([k, l]) => <button key={k} type="button" className={mkt === k ? "on" : ""} onClick={() => setMkt(k)}>{l}</button>)}</div></div>
      <div className="pm-picklist" id="aq-list">{quants == null ? <p className="muted aq-none">{err ? "" : "Loading…"}</p> : !list.length ? <p className="muted aq-none">{left.length ? "No quant matches." : "Every quant with a finished backtest is already in it."}</p> :
        list.map(x => <div key={x.id} className={`pm-pi ${picks[x.id] != null ? "on" : ""}`} data-q={x.id} onClick={() => toggle(x.id)}>
          <input type="checkbox" checked={picks[x.id] != null} aria-label={`Add Q${x.id}`} onClick={e => e.stopPropagation()} onChange={() => toggle(x.id)}/>
          <span title={x.name}><b>Q{x.id}</b> {x.name}</span>
          {picks[x.id] != null ? <label className="aq-lots" onClick={e => e.stopPropagation()}>Lots × <input type="number" min="1" step="1" value={picks[x.id]} aria-label={`Lots of Q${x.id}`}
              onChange={e => setPicks(p => ({ ...p, [x.id]: e.target.value.replace(/\D/g, "") }))}/></label>
            : <small>{x.idx}{x.metrics && x.metrics.profit != null ? ` · ${rs(x.metrics.profit)}` : ""}</small>}</div>)}</div>
      {askSaved && <label className="pm-sw" id="aq-saved"><input type="checkbox" checked={saved} onChange={e => setSaved(e.target.checked)}/> <span>{askSaved}</span></label>}
      {err && <div className="err-box" role="alert" id="aq-err">{err}</div>}
    </div>
    <div className="modal-f"><button type="button" className="ghost" onClick={onClose} disabled={busy}>Cancel</button>
      <button type="button" className="primary" id="aq-go" disabled={busy || !ids.length || bad} onClick={add}>{busy ? "Adding…" : ids.length > 1 ? `${cta} ${ids.length} quants` : `${cta} quant`}</button></div>
  </div></div>);
}
