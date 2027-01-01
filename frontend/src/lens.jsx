// Admin → Lens admin (owner 2026-11-21: "the Admin tab split into 2: Hyperplane admin and Lens admin"). Hyperplane LENS is a separate
// application (folder lens/, its own database and sign-in); this tab shows its data, asked from Lens's server by /api/admin/lens/* (main.py).
//   People    who is in lens/.env (read-only — added with lens/deploy/user.sh; no sign-up, no approval)
//   Sign-ins  every Lens sign-in attempt: who, when, result, device, address — filter by result, or one person's from People
//   Fyers Data Lab   connect Fyers, test what its API allows, the bulk download, data checks (fyerslab.jsx)
// Lens stopped = a plain "Lens is not running" here; nothing else in the dashboard depends on Lens.
import React, { useCallback, useEffect, useState } from "react";
import { exportRows, AccessTab } from "./access.jsx";
import { fmtDay, LENS_WORDS } from "./access/shared.jsx";
import { FyersLab, DeltaAdmin, DhanAdmin, UpstoxAdmin, VendorBar, LiveFeeds } from "./fyerslab.jsx";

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
.ln-note{font-size:12.5px;line-height:1.6;color:var(--t2);background:var(--s1);border:1px solid var(--b1);border-radius:10px;padding:10px 14px}.ln-note code{font-size:11.5px;background:var(--s2);padding:1px 5px;border-radius:4px}
.ln-warn{font-size:12.5px;color:var(--short);background:color-mix(in srgb,var(--short) 8%,transparent);border:1px solid color-mix(in srgb,var(--short) 30%,transparent);border-radius:10px;padding:8px 12px}
`;
const fmtDT = s => s ? new Date(s).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
const LABEL = { approved: "Active", off: "Removed", pending: "Waiting", blocked: "Blocked" };
const ROLE = { admin: "Admin", trader: "Trader (Live)", member: "Member (research)", user: "—" };

// the people (owner 2026-12-15: "remove the login workflow linked with the admin … only a login page, no sign-up … I add the people in
// lens/.env"): read-only here — who is in the file, their role, devices signed in now and sign-ins; problems in the file in words
function People({ api, notify, onShowLogins }) {
  const [rows, setRows] = useState(null), [file, setFile] = useState(null), [st, setSt] = useState("approved");
  useEffect(() => {
    api("/api/admin/lens/users").then(setRows).catch(e => { setRows([]); notify(e.message, "err"); });
    api("/api/admin/lens/users/file").then(setFile).catch(() => setFile(null));
  }, []);
  if (!rows) return <div className="ln-empty">Loading…</div>;
  const shown = rows.filter(u => st === "all" || (st === "approved" ? u.status === "approved" : u.status !== "approved"));
  return (<>
    <div className="ln-note" id="ln-people-how">People sign in with their email, password and a code from an authenticator app — there is no sign-up.
      Add someone on the server: <code>bash lens/deploy/user.sh add &lt;email&gt; "&lt;Full name&gt;" trader</code> (its role — admin · trader · member — is only the <b>starting role</b>: given once; after that <b>Access manager</b> decides what each person can use).
      <code>user.sh password</code> / <code>key</code> / <code>remove</code> change it; Lens follows within seconds.
      Each person sees only their own quants, results, brokers and trades.</div>
    {file && file.problems && file.problems.length > 0 && <div className="ln-warn" id="ln-people-problems"><b>lens/.env:</b> {file.problems.join(" · ")}</div>}
    <div className="ln-tools">
      <div className="ln-chips" id="ln-people-filter">{[["approved", "Active"], ["off", "Removed"], ["all", "Everyone"]].map(([k, l]) =>
        <button key={k} type="button" className={st === k ? "on" : ""} onClick={() => setSt(k)}>{l}</button>)}</div>
      <button type="button" className="ln-btn" onClick={() => exportRows("lens-people", ["Name", "Email", "Roles", "Starting role", "Status", "Devices", "Last sign-in", "Sign-ins"],
        shown.map(u => [u.name, u.email, (u.roles || []).join(", "), ROLE[u.role] || u.role, LABEL[u.status] || u.status, u.devices, fmtDT(u.last_login_at), u.login_count]))}>⬇ Excel</button>
    </div>
    <div className="ln-tw"><table className="ln-t" id="ln-people">
      <thead><tr><th>Person</th><th>Roles</th><th>Status</th><th className="num">Devices signed in</th><th>Last sign-in</th><th className="num">Sign-ins</th></tr></thead>
      <tbody>{shown.map(u => (
        <tr key={u.id} data-status={u.status}>
          <td><b>{u.name}</b><small>{u.email}</small></td>
          <td>{(u.roles || []).join(", ") || "—"}<small>starting role: {ROLE[u.role] || u.role}</small></td>
          <td><span className={`ln-st ${u.status === "approved" ? "approved" : "blocked"}`}>{LABEL[u.status] || u.status}</span></td>
          <td className="num">{u.devices}</td>
          <td>{fmtDT(u.last_login_at)}</td>
          <td className="num">{u.login_count ? <button type="button" className="ln-link" onClick={() => onShowLogins(u)}>{u.login_count}</button> : 0}</td>
        </tr>))}
        {!shown.length && <tr><td colSpan={6} className="ln-empty">{rows.length ? "No one in this list." : "No one yet — add the first person with lens/deploy/user.sh."}</td></tr>}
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

// the Lens mark (owner 2026-12-16: "keep this as the official logo for the Lens alone … bring the exact image I have shared, don't alter
// anything"): his picture (lens/frontend/public/brand/lens-logo.png) resized to 64 px, inside the page
const LENS_MARK = 'data:image/png;base64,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';
export function LensMark({ size = 18 }) {
  return <img src={LENS_MARK} width={size} height={size} alt="Hyperplane LENS" draggable="false"
    style={{ flexShrink: 0, display: "inline-block", verticalAlign: "middle", }}/>;
}

// the Lens access manager (2026-12-24): Hyperplane's own screens, every /api/admin/… call sent to Lens (/api/admin/lens/acc/…)
const toLens = p => p.replace(/^\/api\/admin\/(access|roles|modules)(?=\/|$|\?)/, "/api/admin/lens/acc/$1");
export function LensAdmin({ api, notify }) {
  const lensAcc = useCallback((p, o) => api(toLens(p), o), [api]);
  const [sum, setSum] = useState(null), [down, setDown] = useState(""), [tab, setTab] = useState("data"), [who, setWho] = useState(null), [fst, setFst] = useState(null);
  const loadSum = () => api("/api/admin/lens/summary").then(s => { setSum(s); setDown(""); }).catch(e => setDown(e.message));
  useEffect(() => { loadSum(); }, []);
  const fs = fst && fst.settings, stored = fst ? fst.manifest.reduce((a, r) => a + (["done", "no_data"].includes(r.status) ? +r.bytes : 0), 0) : 0;
  const run = fst && fst.jobs.find(j => ["queued", "running"].includes(j.status) && ["bulk", "update", "nightly", "delete"].includes(j.kind));
  const tabs = [["data", "Data console"], ["update", "Up to date"], ["blocks", "Backtest data"], ["fyers", "Fyers login"], ["dhan", "Dhan login"], ["upstox", "Upstox login"], ["delta", "Delta Exchange"], ["livefeeds", "Live feeds"], ["people", "People"], ["access", "Access manager"], ["logins", "Sign-ins"]];
  return (
    <div className="ln-adm" id="adm-lens">
      <style>{CSS}</style>
      {/* one row (owner 2026-11-24): the title, the tabs, and the status in the corner — no intro, no tiles */}
      <div className="ln-top">
        <h2 style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><LensMark size={24}/>Lens admin</h2>
        {!down && <div className="ln-chips" role="tablist">{tabs.map(([k, l]) =>
          <button key={k} type="button" role="tab" aria-selected={tab === k} id={`ln-tab-${k}`} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}
</button>)}</div>}
        {fs && <button type="button" className="ln-corner" id="ln-corner" title="Fyers & limits" onClick={() => setTab("fyers")}>
          <i className={fs.connected ? "on" : "off"}/>{fs.connected ? `Fyers · ${fs.profile || "connected"}` : fs.token_bad ? "Fyers sign-in expired" : "Fyers not connected"}
          <span>{fs.plan === "prime" ? "Prime" : "Standard"}</span><span>{fs.consent.on ? `consent ${fs.consent.on}` : "no consent"}</span>
          <span>{(stored / 1e9).toFixed(2)} GB</span>{run && <span className="run">{run.kind === "nightly" ? "evening update" : "loading"} …</span>}</button>}
      </div>
      {down ? <div className="ln-down" id="ln-down">{down}</div> : <>
        {tab === "livefeeds" && <LiveFeeds api={api} notify={notify}/>}
        {tab === "people" && <People api={api} notify={notify} onShowLogins={u => { setWho(u); setTab("logins"); }}/>}
        {tab === "access" && <AccessTab api={lensAcc} notify={notify} words={LENS_WORDS}/>}
        {tab === "dhan" && <DhanAdmin api={api} notify={notify}/>}
        {tab === "delta" && <DeltaAdmin api={api} notify={notify}/>}
        {tab === "upstox" && <UpstoxAdmin api={api} notify={notify}/>}
        {tab === "fyers" && <VendorBar api={api} notify={notify} only="fyers"/>}
        {tab === "logins" && <SignIns api={api} notify={notify} who={who} onClear={() => setWho(null)}/>}
        <FyersLab api={api} notify={notify} view={["data", "update", "blocks", "fyers"].includes(tab) ? tab : "none"} onStatus={setFst}/>
      </>}
    </div>);
}
