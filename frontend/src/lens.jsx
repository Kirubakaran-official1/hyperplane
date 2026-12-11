// Admin → Lens admin (owner 2026-11-21: "the Admin tab split into 2: Hyperplane admin and Lens admin"). Hyperplane LENS is a separate
// application (folder lens/, its own database and sign-in); this tab shows its data, asked from Lens's server by /api/admin/lens/* (main.py).
//   People    everyone who asked for Lens access: Approve / Block (requests waiting come first)
//   Sign-ins  every Lens sign-in attempt: who, when, result, device, address — filter by result, or one person's from People
//   Fyers Data Lab   connect Fyers, test what its API allows, the bulk download, data checks (fyerslab.jsx)
// Lens stopped = a plain "Lens is not running" here; nothing else in the dashboard depends on Lens.
import React, { useEffect, useState } from "react";
import { exportRows } from "./access.jsx";
import { fmtDay } from "./access/shared.jsx";
import { FyersLab, DhanAdmin, UpstoxAdmin, LiveFeeds } from "./fyerslab.jsx";

const CSS = `
.ln-adm{padding:14px 18px 40px;display:flex;flex-direction:column;gap:12px}
.ln-adm h2{margin:0;font-size:20px;color:var(--t1)}.ln-adm .sub{font-size:12.5px;color:var(--t2);margin-top:3px}
.ln-k{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px}
.ln-k>div{background:var(--s1);border:1px solid var(--b1);border-radius:12px;padding:12px 14px}
.ln-k>div.warn{border-color:var(--mixed);background:color-mix(in srgb,var(--mixed) 10%,var(--s1))}
.ln-k span{display:block;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--t3)}
.ln-k b{display:block;margin-top:4px;font-size:22px;color:var(--t1)}
.ln-tools{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.ln-chips{display:inline-flex;gap:4px;flex-wrap:wrap}
.ln-chips button{border:1px solid var(--b2);background:var(--s1);color:var(--t2);font-size:12px;font-weight:600;padding:6px 12px;border-radius:999px;cursor:pointer}
.ln-chips button.on{border-color:var(--acc);color:var(--acc);background:var(--adim)}
.ln-tw{background:var(--s1);border:1px solid var(--b1);border-radius:12px;overflow:auto}
.ln-t{width:100%;border-collapse:collapse;font-size:12.5px}
.ln-t th{padding:9px 12px;text-align:left;font-size:10.5px;letter-spacing:.05em;text-transform:uppercase;color:var(--t3);border-bottom:1px solid var(--b1);white-space:nowrap;background:var(--s2)}
.ln-t td{padding:10px 12px;border-bottom:1px solid var(--b1);color:var(--t1);vertical-align:middle;white-space:nowrap}
.ln-t tr:last-child td{border-bottom:0}.ln-t td small{display:block;font-size:11.5px;color:var(--t3)}.ln-t .num{text-align:right}
.ln-t tr[data-status=pending] td{background:color-mix(in srgb,var(--mixed) 8%,transparent)}
.ln-st{display:inline-flex;align-items:center;height:22px;padding:0 9px;border-radius:999px;font-size:11.5px;font-weight:700}
.ln-st.approved,.ln-st.ok{background:color-mix(in srgb,var(--long) 14%,transparent);color:var(--long)}
.ln-st.pending{background:color-mix(in srgb,var(--mixed) 16%,transparent);color:var(--mixed)}
.ln-st.blocked,.ln-st.failed{background:color-mix(in srgb,var(--short) 14%,transparent);color:var(--short)}
.ln-act{display:flex;gap:6px;justify-content:flex-end}
.ln-btn{height:28px;padding:0 12px;border-radius:7px;border:1px solid var(--b2);background:var(--s1);color:var(--t1);font-size:12px;font-weight:700;cursor:pointer}
.ln-btn.go{background:var(--acc);border-color:var(--acc);color:#fff}.ln-btn:disabled{opacity:.5;cursor:default}
.ln-link{border:0;background:none;color:var(--acc);font-weight:700;cursor:pointer;padding:0;font-size:12.5px}
.ln-empty{padding:30px;text-align:center;color:var(--t2)}
.ln-down{padding:18px;border:1px solid var(--b1);border-radius:12px;background:var(--s1);color:var(--t2);font-size:13px}
@media (max-width:1100px){.ln-k{grid-template-columns:repeat(3,minmax(0,1fr))}}
.ln-top{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.ln-top h2{font-size:18px;white-space:nowrap}
.ln-badge{font-style:normal;margin-left:6px;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:var(--mixed);color:#fff;font-size:11px;display:inline-grid;place-items:center}
.ln-corner{margin-left:auto;display:inline-flex;align-items:center;gap:8px;border:1px solid var(--b1);background:var(--s1);border-radius:999px;padding:5px 12px;font:600 12px inherit;color:var(--t1);cursor:pointer;white-space:nowrap}
.ln-corner i{width:8px;height:8px;border-radius:50%;background:var(--short)}.ln-corner i.on{background:var(--long)}
.ln-corner span{color:var(--t2);font-weight:500;padding-left:8px;border-left:1px solid var(--b1)}.ln-corner span.run{color:var(--acc);font-weight:700}
.ln-corner:hover{border-color:var(--acc)}
`;
const fmtDT = s => s ? new Date(s).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
const LABEL = { pending: "Waiting", approved: "Approved", blocked: "Blocked" };

function People({ api, notify, onShowLogins, onChanged }) {
  const [rows, setRows] = useState(null), [busy, setBusy] = useState(0), [st, setSt] = useState("all");
  const load = () => api("/api/admin/lens/users").then(setRows).catch(e => { setRows([]); notify(e.message, "err"); });
  useEffect(() => { load(); }, []);
  const change = async (u, status) => {
    setBusy(u.id);
    try { await api(`/api/admin/lens/users/${u.id}`, { method: "POST", json: { status } }); notify(`${u.name}: ${LABEL[status].toLowerCase()}`); await load(); onChanged(); }
    catch (e) { notify(e.message, "err"); }
    setBusy(0);
  };
  if (!rows) return <div className="ln-empty">Loading…</div>;
  const shown = rows.filter(u => st === "all" || u.status === st);
  return (<>
    <div className="ln-tools">
      <div className="ln-chips" id="ln-people-filter">{[["all", "Everyone"], ["pending", "Waiting"], ["approved", "Approved"], ["blocked", "Blocked"]].map(([k, l]) =>
        <button key={k} type="button" className={st === k ? "on" : ""} onClick={() => setSt(k)}>{l}</button>)}</div>
      <button type="button" className="ln-btn" onClick={() => exportRows("lens-people", ["Name", "Email", "Mobile", "Status", "Asked on", "Approved on", "Approved by", "Last sign-in", "Sign-ins"],
        shown.map(u => [u.name, u.email, u.phone, LABEL[u.status], fmtDay(u.created_at), u.approved_at ? fmtDay(u.approved_at) : "", u.approved_by || "", fmtDT(u.last_login_at), u.login_count]))}>⬇ Excel</button>
    </div>
    <div className="ln-tw"><table className="ln-t" id="ln-people">
      <thead><tr><th>Person</th><th>Mobile</th><th>Status</th><th>Asked on</th><th>Approved</th><th>Last sign-in</th><th className="num">Sign-ins</th><th title="Lens Live: live market values, paper and live trading">Live</th><th/></tr></thead>
      <tbody>{shown.map(u => (
        <tr key={u.id} data-status={u.status}>
          <td><b>{u.name}</b><small>{u.email}</small></td>
          <td>{u.phone || "—"}</td>
          <td><span className={`ln-st ${u.status}`}>{LABEL[u.status]}</span></td>
          <td>{fmtDT(u.created_at)}</td>
          <td>{u.approved_at ? <>{fmtDay(u.approved_at)}<small>by {u.approved_by}</small></> : "—"}</td>
          <td>{fmtDT(u.last_login_at)}</td>
          <td className="num">{u.login_count ? <button type="button" className="ln-link" onClick={() => onShowLogins(u)}>{u.login_count}</button> : 0}</td>
          <td><label className="ln-live" title="Lens Live for this person"><input type="checkbox" data-live={u.id} checked={!!u.live_on} disabled={busy === u.id || u.status !== "approved"}
            onChange={async e => { setBusy(u.id); try { await api(`/api/admin/lens/users/${u.id}`, { method: "POST", json: { live_on: e.target.checked } });
              notify(`${u.name}: Lens Live ${e.target.checked ? "on" : "off"}`); await load(); } catch (x) { notify(x.message, "err"); } setBusy(0); }}/> {u.live_on ? "On" : "Off"}</label></td>
          <td><div className="ln-act">
            {u.status !== "approved" && <button type="button" className="ln-btn go" disabled={busy === u.id} onClick={() => change(u, "approved")}>Approve</button>}
            {u.status !== "blocked" && <button type="button" className="ln-btn" disabled={busy === u.id} onClick={() => change(u, "blocked")}>Block</button>}
          </div></td>
        </tr>))}
        {!shown.length && <tr><td colSpan={9} className="ln-empty">{rows.length ? "No one in this list." : "No one has asked for Lens access yet."}</td></tr>}
      </tbody></table></div>
  </>);
}

function SignIns({ api, notify, who, onClear }) {
  const [rows, setRows] = useState(null), [result, setResult] = useState("all");
  useEffect(() => {
    setRows(null);
    api(`/api/admin/lens/logins?result=${result}${who ? `&user_id=${who.id}` : ""}`).then(setRows).catch(e => { setRows([]); notify(e.message, "err"); });
  }, [result, who && who.id]);
  return (<>
    <div className="ln-tools">
      {who && <span className="ln-st approved">{who.name} <button type="button" className="ln-link" aria-label="Show everyone" onClick={onClear}>✕</button></span>}
      <div className="ln-chips" id="ln-login-filter">{[["all", "All"], ["ok", "Signed in"], ["failed", "Failed"]].map(([k, l]) =>
        <button key={k} type="button" className={result === k ? "on" : ""} onClick={() => setResult(k)}>{l}</button>)}</div>
      {rows && <button type="button" className="ln-btn" onClick={() => exportRows("lens-sign-ins", ["When", "Name", "Email", "Result", "Device", "Address"],
        rows.map(l => [fmtDT(l.at), l.name || "", l.email, l.ok ? "Signed in" : `Failed: ${l.reason}`, l.device, l.ip]))}>⬇ Excel</button>}
    </div>
    {!rows ? <div className="ln-empty">Loading…</div> :
    <div className="ln-tw"><table className="ln-t" id="ln-logins">
      <thead><tr><th>When</th><th>Person</th><th>Result</th><th>Device</th><th>Address</th></tr></thead>
      <tbody>{rows.map(l => (
        <tr key={l.id} data-ok={l.ok ? "1" : "0"}>
          <td>{fmtDT(l.at)}</td>
          <td>{l.name ? <><b>{l.name}</b><small>{l.email}</small></> : l.email}</td>
          <td><span className={`ln-st ${l.ok ? "ok" : "failed"}`}>{l.ok ? "Signed in" : `Failed: ${l.reason}`}</span></td>
          <td>{l.device}</td><td style={{ fontFamily: "var(--mono)", fontSize: 11.5 }}>{l.ip}</td>
        </tr>))}
        {!rows.length && <tr><td colSpan={5} className="ln-empty">No sign-ins yet.</td></tr>}
      </tbody></table></div>}
  </>);
}

// the Lens mark (owner 2026-11-25: "change the Lens icon everywhere") — the same drawing as Lens's own logo and tab icon
// (lens/frontend/src/ui.jsx Logo, lens/frontend/public/favicon.svg): a small neural network rising over a bar chart
export function LensMark({ size = 18 }) {
  const id = "lnm" + size;
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" role="img" aria-label="Hyperplane LENS" style={{ flexShrink: 0, display: "inline-block", verticalAlign: "middle" }}>
      <defs><linearGradient id={`${id}b`} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#132447"/><stop offset="1" stopColor="#070d1a"/></linearGradient>
        <linearGradient id={`${id}l`} x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="#7c7ff0"/><stop offset="1" stopColor="#22d3ee"/></linearGradient></defs>
      <rect x="1" y="1" width="62" height="62" rx="15" fill={`url(#${id}b)`}/>
      <g fill="#34507f"><rect x="15" y="40" width="7" height="14" rx="2"/><rect x="28.5" y="31" width="7" height="23" rx="2"/><rect x="42" y="22" width="7" height="32" rx="2"/></g>
      <path d="M13 30L32 26M32 26L51 13M13 30L32 44" stroke="#5c7bd6" strokeWidth="2.6" strokeLinecap="round" opacity=".75"/>
      <path d="M13 46L32 38L51 13" fill="none" stroke={`url(#${id}l)`} strokeWidth="4.4" strokeLinecap="round" strokeLinejoin="round"/>
      <g stroke="#070d1a" strokeWidth="2"><circle cx="13" cy="30" r="5" fill="#7c7ff0"/><circle cx="13" cy="46" r="5.4" fill="#7c7ff0"/>
        <circle cx="32" cy="26" r="5" fill="#3fa9e8"/><circle cx="32" cy="38" r="5.4" fill="#3fa9e8"/><circle cx="51" cy="13" r="6.4" fill="#22d3ee"/></g>
      <circle cx="51" cy="13" r="2.4" fill="#e6f6ff"/>
    </svg>
  );
}

export function LensAdmin({ api, notify }) {
  const [sum, setSum] = useState(null), [down, setDown] = useState(""), [tab, setTab] = useState("data"), [who, setWho] = useState(null), [fst, setFst] = useState(null);
  const loadSum = () => api("/api/admin/lens/summary").then(s => { setSum(s); setDown(""); }).catch(e => setDown(e.message));
  useEffect(() => { loadSum(); }, []);
  const fs = fst && fst.settings, stored = fst ? fst.manifest.reduce((a, r) => a + (["done", "no_data"].includes(r.status) ? +r.bytes : 0), 0) : 0;
  const run = fst && fst.jobs.find(j => ["queued", "running"].includes(j.status) && ["bulk", "update", "nightly", "delete"].includes(j.kind));
  const tabs = [["data", "Data console"], ["update", "Up to date"], ["blocks", "Backtest data"], ["fyers", "Fyers & limits"], ["dhan", "Dhan"], ["upstox", "Upstox"], ["livefeeds", "Live feeds"], ["people", "People"], ["logins", "Sign-ins"]];
  return (
    <div className="ln-adm" id="adm-lens">
      <style>{CSS}</style>
      {/* one row (owner 2026-11-24): the title, the tabs, and the status in the corner — no intro, no tiles */}
      <div className="ln-top">
        <h2 style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><LensMark size={24}/>Lens admin</h2>
        <button type="button" className="px-btn" id="ln-open" title="Lens has no sign-in page: this opens it signed in, for you only"
          onClick={async () => { const w = window.open("", "_blank");
            try { const r = await api("/api/admin/lens/open"); if (w) w.location.href = r.url; else window.location.href = r.url; }
            catch (e) { if (w) w.close(); notify && notify(e.message); } }}>Open Lens ↗</button>
        {!down && <div className="ln-chips" role="tablist">{tabs.map(([k, l]) =>
          <button key={k} type="button" role="tab" aria-selected={tab === k} id={`ln-tab-${k}`} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}
            {k === "people" && sum && sum.pending > 0 && <em className="ln-badge" title="waiting for approval">{sum.pending}</em>}</button>)}</div>}
        {fs && <button type="button" className="ln-corner" id="ln-corner" title="Fyers & limits" onClick={() => setTab("fyers")}>
          <i className={fs.connected ? "on" : "off"}/>{fs.connected ? `Fyers · ${fs.profile || "connected"}` : fs.token_bad ? "Fyers sign-in expired" : "Fyers not connected"}
          <span>{fs.plan === "prime" ? "Prime" : "Standard"}</span><span>{fs.consent.on ? `consent ${fs.consent.on}` : "no consent"}</span>
          <span>{(stored / 1e9).toFixed(2)} GB</span>{run && <span className="run">{run.kind === "nightly" ? "evening update" : "loading"} …</span>}</button>}
      </div>
      {down ? <div className="ln-down" id="ln-down">{down}</div> : <>
        {tab === "livefeeds" && <LiveFeeds api={api} notify={notify}/>}
        {tab === "people" && <People api={api} notify={notify} onChanged={loadSum} onShowLogins={u => { setWho(u); setTab("logins"); }}/>}
        {tab === "dhan" && <DhanAdmin api={api} notify={notify}/>}
        {tab === "upstox" && <UpstoxAdmin api={api} notify={notify}/>}
        {tab === "logins" && <SignIns api={api} notify={notify} who={who} onClear={() => setWho(null)}/>}
        <FyersLab api={api} notify={notify} view={["data", "update", "blocks", "fyers"].includes(tab) ? tab : "none"} onStatus={setFst}/>
      </>}
    </div>);
}
