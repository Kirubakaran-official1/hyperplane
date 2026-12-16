// Admin → Lens admin (owner 2026-11-21: "the Admin tab split into 2: Hyperplane admin and Lens admin"). Hyperplane LENS is a separate
// application (folder lens/, its own database and sign-in); this tab shows its data, asked from Lens's server by /api/admin/lens/* (main.py).
//   People    who is in lens/.env (read-only — added with lens/deploy/user.sh; no sign-up, no approval)
//   Sign-ins  every Lens sign-in attempt: who, when, result, device, address — filter by result, or one person's from People
//   Fyers Data Lab   connect Fyers, test what its API allows, the bulk download, data checks (fyerslab.jsx)
// Lens stopped = a plain "Lens is not running" here; nothing else in the dashboard depends on Lens.
import React, { useEffect, useState } from "react";
import { exportRows } from "./access.jsx";
import { fmtDay } from "./access/shared.jsx";
import { FyersLab, DhanAdmin, LiveFeeds } from "./fyerslab.jsx";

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
      Add someone on the server: <code>bash lens/deploy/user.sh add &lt;email&gt; "&lt;Full name&gt;" trader</code> (admin · trader = Live · member =
      research only). <code>user.sh password</code> / <code>key</code> / <code>role</code> / <code>remove</code> change it; Lens follows within seconds.
      Each person sees only their own quants, results, brokers and trades.</div>
    {file && file.problems && file.problems.length > 0 && <div className="ln-warn" id="ln-people-problems"><b>lens/.env:</b> {file.problems.join(" · ")}</div>}
    <div className="ln-tools">
      <div className="ln-chips" id="ln-people-filter">{[["approved", "Active"], ["off", "Removed"], ["all", "Everyone"]].map(([k, l]) =>
        <button key={k} type="button" className={st === k ? "on" : ""} onClick={() => setSt(k)}>{l}</button>)}</div>
      <button type="button" className="ln-btn" onClick={() => exportRows("lens-people", ["Name", "Email", "Role", "Status", "Devices", "Last sign-in", "Sign-ins"],
        shown.map(u => [u.name, u.email, ROLE[u.role] || u.role, LABEL[u.status] || u.status, u.devices, fmtDT(u.last_login_at), u.login_count]))}>⬇ Excel</button>
    </div>
    <div className="ln-tw"><table className="ln-t" id="ln-people">
      <thead><tr><th>Person</th><th>Role</th><th>Status</th><th className="num">Devices signed in</th><th>Last sign-in</th><th className="num">Sign-ins</th></tr></thead>
      <tbody>{shown.map(u => (
        <tr key={u.id} data-status={u.status}>
          <td><b>{u.name}</b><small>{u.email}</small></td>
          <td>{ROLE[u.role] || u.role}</td>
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

export function LensAdmin({ api, notify }) {
  const [sum, setSum] = useState(null), [down, setDown] = useState(""), [tab, setTab] = useState("data"), [who, setWho] = useState(null), [fst, setFst] = useState(null);
  const loadSum = () => api("/api/admin/lens/summary").then(s => { setSum(s); setDown(""); }).catch(e => setDown(e.message));
  useEffect(() => { loadSum(); }, []);
  const fs = fst && fst.settings, stored = fst ? fst.manifest.reduce((a, r) => a + (["done", "no_data"].includes(r.status) ? +r.bytes : 0), 0) : 0;
  const run = fst && fst.jobs.find(j => ["queued", "running"].includes(j.status) && ["bulk", "update", "nightly", "delete"].includes(j.kind));
  const tabs = [["data", "Data console"], ["update", "Up to date"], ["blocks", "Backtest data"], ["fyers", "Fyers login"], ["dhan", "Dhan login"], ["livefeeds", "Live feeds"], ["people", "People"], ["logins", "Sign-ins"]];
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
        {tab === "dhan" && <DhanAdmin api={api} notify={notify}/>}
        {tab === "logins" && <SignIns api={api} notify={notify} who={who} onClear={() => setWho(null)}/>}
        <FyersLab api={api} notify={notify} view={["data", "update", "blocks", "fyers"].includes(tab) ? tab : "none"} onStatus={setFst}/>
      </>}
    </div>);
}
