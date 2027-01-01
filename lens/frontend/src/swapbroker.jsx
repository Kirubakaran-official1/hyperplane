// "Change broker" (owner 2026-12-27: "change the broker for the portfolio or any specific quant by multi-select … it is just the account swap, don't
// restart anything"): one window for a live portfolio (all its quants ticked) and the Deployments page (tick any). POST /api/live/account-swap; a running
// quant is moved by the live service — its answer is read until it is there.
import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";
import { go } from "./app.jsx";

const accName = a => a.label || `${a.broker || ""} ${a.client_id || a.id}`;
const wait = ms => new Promise(r => setTimeout(r, ms));

export function SwapBroker({ title, pf, onClose }) {
  const [deps, setDeps] = useState(null), [accs, setAccs] = useState([]), [to, setTo] = useState(null), [on, setOn] = useState(() => new Set()), [q, setQ] = useState("");
  const [err, setErr] = useState(""), [jobs, setJobs] = useState(null), [signed, setSigned] = useState(true), [busy, setBusy] = useState(false);
  const alive = React.useRef(true);
  useEffect(() => {
    alive.current = true;
    Promise.all([api("/api/live/deployments"), api("/api/brokers"), pf ? api("/api/live/portfolios") : null]).then(([d, b, lps]) => {
      const lp = pf && (lps || []).find(l => l.id === pf), inPf = lp && new Set(lp.deployments.filter(x => !x.pf_removed).map(x => x.id));
      const list = (d.deployments || []).filter(x => x.mode === "live" && (!pf || inPf.has(x.id)));
      setDeps(list); setAccs(b.accounts || []);
      if (pf) setOn(new Set(list.map(x => x.id)));
      const used = new Set(list.map(x => x.account_id)), other = (b.accounts || []).filter(a => !used.has(a.id));
      if (pf && other.length === 1) setTo(other[0].id);
    }).catch(e => setErr(e.message));
    return () => { alive.current = false; };
  }, []);
  useEffect(() => { const k = e => e.key === "Escape" && !busy && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, [busy]);
  const Q = q.trim().toLowerCase();
  const list = (deps || []).filter(x => !Q || `l${x.id} q${x.quant_id} ${x.name} ${x.idx} ${x.broker} ${x.client} ${x.acc_label || ""}`.toLowerCase().includes(Q));
  const target = accs.find(a => a.id === to), can = x => x.account_id !== to && x.status !== "stopping";
  const go_ = (deps || []).filter(x => on.has(x.id) && can(x)), holds = go_.filter(x => x.holds && !x.shadow);
  const flip = id => setOn(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const able = list.filter(can), allOn = able.length > 0 && able.every(x => on.has(x.id));
  const move = async () => {
    setErr(""); setBusy(true);
    try {
      const r = await api("/api/live/account-swap", { method: "POST", json: { deps: go_.map(x => x.id), account_id: to } });
      let js = r.jobs; setSigned(r.signed); setJobs(js);
      for (let n = 0; n < 200 && js.some(j => j.status === "pending" || j.status === "working") && alive.current; n++) {
        await wait(1000);
        js = await Promise.all(js.map(j => !j.cmd || !["pending", "working"].includes(j.status) ? j
          : api(`/api/live/deployments/${j.dep}/commands/${j.cmd}`).then(c => ({ ...j, status: c.status, result: c.result })).catch(() => j)));
        if (alive.current) setJobs(js);
      }
    } catch (e) { setErr(e.message); } finally { if (alive.current) setBusy(false); }
  };
  const left = jobs && jobs.filter(j => /by hand/.test(j.result || "")).length, bad = jobs && jobs.filter(j => j.status === "failed").length;
  const waiting = jobs && jobs.filter(j => ["pending", "working"].includes(j.status)).length;
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && !busy && onClose()}><div className="modal aq swb" role="dialog" aria-modal="true" aria-label={title} id="swb">
    <div className="modal-h"><h3>{title}</h3><button type="button" className="x" onClick={onClose} aria-label="Close" disabled={busy}>×</button></div>
    {jobs ? <div className="modal-b" id="swb-res">
      <p className={`swb-sum ${waiting ? "" : bad ? "bad" : "ok"}`} role="status">{waiting ? `Moving… ${jobs.length - waiting} of ${jobs.length} done` : bad ? `${jobs.length - bad} of ${jobs.length} moved to ${accName(target)}` : `All moved to ${accName(target)}`}</p>
      <div className="pm-picklist">{jobs.map(j => <div key={j.dep} className="swb-job" data-job={j.dep} data-st={j.status}><b>{j.name}</b>
        <small className={j.status === "failed" ? "down" : ""}>{["pending", "working"].includes(j.status) ? "Moving… an order on its way is finished first" : j.result}</small></div>)}</div>
      {!waiting && left > 0 && <div className="err-box" id="swb-left">{left === 1 ? "1 quant held a trade" : `${left} quants held a trade`}: close {left === 1 ? "it" : "them"} at the old broker yourself. The contracts and quantities are in your Inbox, under Action.</div>}
      {!waiting && !signed && <div className="note" id="swb-sign">{accName(target)} is not signed in today. Sign in under Brokers, and the quants start trading there.</div>}
      {err && <div className="err-box" role="alert">{err}</div>}
    </div> : <div className="modal-b">
      <p className="muted" id="swb-note">Only the account changes. Lots, settings, history and auto-compounding go on exactly as they are, and nothing is restarted from zero.</p>
      <div className="dp-sec"><h4>Move to</h4><div className="dp-where" id="swb-accs">{accs.map(a => <button key={a.id} type="button" data-acc={a.id} aria-pressed={to === a.id} className={`dp-opt${to === a.id ? " on" : ""}`} onClick={() => setTo(a.id)}>
        <b>{accName(a)}</b><small>{a.name} {a.client_id} · {a.connected ? "signed in today" : "not signed in today"}</small></button>)}
        {deps && !accs.length && <small className="muted">No broker account yet — add one under Brokers.</small>}</div></div>
      <div className="pm-pickbar">{(deps || []).length > 6 && <input id="swb-q" placeholder="Search — name, L12, broker…" value={q} onChange={e => setQ(e.target.value)}/>}
        <label className="pm-sw" id="swb-all"><input type="checkbox" checked={allOn} disabled={!able.length} onChange={() => setOn(s => { const n = new Set(s); able.forEach(x => allOn ? n.delete(x.id) : n.add(x.id)); return n; })}/> <span>Select all</span></label></div>
      <div className="pm-picklist" id="swb-list">{deps == null ? <p className="muted aq-none">{err ? "" : "Loading…"}</p> : !list.length ? <p className="muted aq-none">{deps.length ? "No quant matches." : "No live quant yet — Paper quants have no broker account."}</p> :
        list.map(x => { const ok = can(x), t = ok && on.has(x.id); return <div key={x.id} className={`pm-pi ${t ? "on" : ""}${ok ? "" : " dim"}`} data-dep={x.id} onClick={() => ok && flip(x.id)}>
          <input type="checkbox" checked={t} disabled={!ok} aria-label={`Move ${x.name}`} onClick={e => e.stopPropagation()} onChange={() => flip(x.id)}/>
          <span title={x.name}>{x.name}{x.holds && <i className="chip wait swb-open">In a trade</i>}</span>
          <small>{x.account_id === to ? "Already there" : x.status === "stopping" ? "Stopping…" : `${x.shadow ? "Shadow · " : ""}${x.acc_label || (x.account_id ? `${x.broker} ${x.client}` : "No account")}${x.status === "stopped" ? " · stopped" : ""}`}</small></div>; })}</div>
      {holds.length > 0 && to && <div className="swb-warn" id="swb-warn"><b>{holds.length === 1 ? "1 quant is" : `${holds.length} quants are`} in a trade now.</b> Lens books {holds.length === 1 ? "its" : "their"} profit at the current price and sends nothing more to the old broker, so you close {holds.length === 1 ? "that position" : "those positions"} there yourself (cancel {holds.length === 1 ? "its" : "their"} stop loss order first). The Inbox will list what to close.</div>}
      {err && <div className="err-box" role="alert" id="swb-err">{err}</div>}
    </div>}
    <div className="modal-f">{jobs ? <>{left > 0 && !waiting && <button type="button" className="ghost" onClick={() => go("/inbox")}>Open Inbox</button>}<button type="button" className="primary" id="swb-done" disabled={busy} onClick={onClose}>Done</button></>
      : <><button type="button" className="ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="primary" id="swb-go" disabled={busy || !to || !go_.length} onClick={move}>{busy ? "Moving…" : go_.length ? `Move ${go_.length} quant${go_.length === 1 ? "" : "s"}` : "Move"}</button></>}</div>
  </div></div>);
}
