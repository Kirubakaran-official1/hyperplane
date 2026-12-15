// The Lens Inbox (owner 2026-12-15: "a unified Inbox like Hyperplane's … every trade taken in live and paper … proper categories … broker
// login reminders 8:00 – 9:30 … Fyers and Dhan daily login"). Own notices only (lens-api /api/inbox, row-level security). Information only —
// approvals come later when colleagues have roles. The list on the left, the notice on the right (one column with Back on a phone);
// /inbox?n=<id> opens one notice (a phone notification's tap).
import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";

const SHORT = { live: "Live", paper: "Paper", safety: "Safety", broker: "Broker", data: "Data", research: "Research", system: "System" };
const when = t => {
  const d = new Date(t), now = new Date();
  return d.toDateString() === now.toDateString() ? d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
};
const full = t => new Date(t).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const rupee = v => `₹${Math.abs(+v).toLocaleString("en-IN", { minimumFractionDigits: +v % 1 ? 2 : 0, maximumFractionDigits: 2 })}`;
const money = v => v == null ? "—" : `${v < 0 ? "-" : v > 0 ? "+" : ""}${rupee(v)}`;

function openOf(n) {
  const r = n.ref || {};
  if (r.dep) return [`/live/${r.dep}`, "Open the deployment"];
  if (r.acc) return ["/brokers", "Open Brokers"];
  if (r.run && r.quant && n.kind === "optimise") return [`/quants/${r.quant}/optimise?job=${r.run}`, "Open the optimization"];
  if (r.run && r.quant) return [`/quants/${r.quant}`, "Open the quant"];
  if (r.run) return [`/runs/${r.run}`, "Open the result"];
  return null;
}

function Facts({ n }) {
  const b = n.body || {}, rows = [];
  if (b.side && b.contract) rows.push(["Trade", `${b.side} ${b.contract}`]);
  else if (b.contract) rows.push(["Contract", b.contract]);
  if (b.qty != null) rows.push(["Quantity", b.qty]);
  if (b.entry != null) rows.push(["Entry", rupee(b.entry)]);
  if (b.price != null) rows.push([n.kind === "exit" ? "Exit" : "Price", rupee(b.price)]);
  if (b.reason) rows.push(["Why", b.reason]);
  if (b.pnl != null) rows.push(["P&L", <b key="p" className={b.pnl >= 0 ? "up" : "down"}>{money(b.pnl)}</b>]);
  if (b.exits != null) rows.push(["Closed legs", b.exits]);
  if (b.deps != null) rows.push(["Live quants waiting", b.deps]);
  if (b.reminded && b.reminded.length) rows.push(["Reminded at", b.reminded.join(" · ")]);
  if (b.done) rows.push(["Now", b.done]);
  return rows.length ? <dl className="ib-facts">{rows.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl> : null;
}

export function InboxPage({ open: openId, go }) {
  const [d, setD] = useState(null), [cat, setCat] = useState(""), [sel, setSel] = useState(openId || null), [err, setErr] = useState("");
  const load = () => api(`/api/inbox${cat ? `?cat=${cat}` : ""}`).then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [cat]);
  const items = d ? d.items : [];
  const cur = items.find(n => n.id === sel) || null;
  useEffect(() => {                                               // reading a notice marks it read
    if (cur && !cur.read_at) api("/api/inbox/read", { method: "POST", json: { ids: [cur.id] } }).then(() => { load(); window.dispatchEvent(new Event("lens-inbox")); }).catch(() => {});
  }, [cur && cur.id]);
  useEffect(() => { if (openId && d && !items.find(n => n.id === openId) && cat) setCat(""); }, [d]);
  const allRead = async () => { await api("/api/inbox/read", { method: "POST", json: { all: true, ...(cat && cat !== "unread" ? { cat } : {}) } }).catch(() => {});
    load(); window.dispatchEvent(new Event("lens-inbox")); };
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const total = d.cats.reduce((a, c) => a + c.n, 0);
  const o = cur && openOf(cur);
  return (
    <div className={`ib ${cur ? "ib-reading" : ""}`} id="inbox">
      <div className="ib-bar">
        <div className="ib-chips" id="ib-cats" role="tablist">
          <button type="button" role="tab" className={cat === "" ? "on" : ""} onClick={() => { setCat(""); setSel(null); }}>All <em>{total}</em></button>
          <button type="button" role="tab" id="ib-cat-unread" className={cat === "unread" ? "on" : ""} onClick={() => { setCat("unread"); setSel(null); }}>Unread <em>{d.unread}</em></button>
          {d.cats.map(c => <button key={c.key} type="button" role="tab" id={`ib-cat-${c.key}`} className={cat === c.key ? "on" : ""} data-cat={c.key}
            onClick={() => { setCat(c.key); setSel(null); }}>{c.label}{c.unread > 0 ? <em className="ib-new">{c.unread}</em> : <em>{c.n}</em>}</button>)}
        </div>
        <button type="button" className="ghost sm" id="ib-allread" disabled={!d.unread} onClick={allRead}>Mark all read</button>
      </div>
      {err && <div className="err-box" role="alert">{err}</div>}
      <div className="ib-panes">
        <div className="ib-list card" id="ib-list">{items.length ? items.map(n => (
          <button type="button" key={n.id} className={`ib-it ${n.read_at ? "" : "unread"} ${sel === n.id ? "on" : ""} sev-${n.sev}`} data-n={n.id} onClick={() => setSel(n.id)}>
            <i className="ib-dot" aria-hidden="true"/>
            <span className="ib-it-b"><span className="ib-it-t">{n.done_at ? "✓ " : ""}{n.title}</span>
              <small><span className={`ib-cat c-${n.cat}`}>{SHORT[n.cat] || n.cat}</span>{(n.body || {}).text ? ` · ${(n.body.text || "").slice(0, 90)}` : ""}</small></span>
            <time>{when(n.updated_at)}</time></button>))
          : <p className="muted ib-empty" id="ib-empty">{cat ? "Nothing here." : "Nothing yet. Trades, broker sign-ins, reminders and finished optimizations will show here."}</p>}
        </div>
        <div className="ib-read card c-pad" id="ib-read">{cur ? <>
          <button type="button" className="ghost sm ib-back" id="ib-back" onClick={() => setSel(null)}>‹ Inbox</button>
          <div className="ib-r-h"><span className={`ib-cat c-${cur.cat}`}>{(d.cats.find(c => c.key === cur.cat) || {}).label || cur.cat}</span>
            {cur.sev !== "info" && !cur.done_at && <span className={`chip ${cur.sev === "alert" ? "bad" : "wait"}`}>{cur.sev === "alert" ? "Needs you now" : "Needs a look"}</span>}
            {cur.done_at && <span className="chip ok">Settled</span>}</div>
          <h3 id="ib-title">{cur.title}</h3>
          <small className="muted">{full(cur.created_at)}{cur.updated_at !== cur.created_at ? ` · updated ${full(cur.updated_at)}` : ""}</small>
          {(cur.body || {}).text && <p className="ib-text" id="ib-text">{cur.body.text}</p>}
          <Facts n={cur}/>
          {o && <div className="row"><button type="button" className="primary sm" id="ib-open" onClick={() => go(o[0])}>{o[1]}</button></div>}
        </> : <p className="muted ib-pick">Choose a notice to read it.</p>}</div>
      </div>
    </div>);
}

// the bell in the top bar: unread notices (red when one needs you now); it follows every reading
export function InboxBell({ go }) {
  const [c, setC] = useState({ unread: 0, alerts: 0 });
  useEffect(() => {
    let live = true;
    const load = () => { if (document.hidden) return; api("/api/inbox/count").then(x => live && setC(x)).catch(() => {}); };
    load();
    const t = setInterval(load, 30000), h = () => load();
    window.addEventListener("lens-inbox", h); document.addEventListener("visibilitychange", h);
    return () => { live = false; clearInterval(t); window.removeEventListener("lens-inbox", h); document.removeEventListener("visibilitychange", h); };
  }, []);
  return <button type="button" className="ib-bell" id="ib-bell" aria-label={`Inbox${c.unread ? ` — ${c.unread} unread` : ""}`} title="Inbox" onClick={() => go("/inbox")}>
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>
    {c.unread > 0 && <em className={c.alerts ? "alert" : ""} id="ib-badge">{c.unread > 99 ? "99+" : c.unread}</em>}</button>;
}

export const INBOX_CSS = `
.ib{display:flex;flex-direction:column;gap:12px}
.ib-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.ib-chips{display:flex;gap:6px;flex-wrap:wrap;flex:1;min-width:0}
.ib-chips button{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 12px;border-radius:999px;border:1px solid var(--b1);background:var(--s1);color:var(--t2);font:600 12.5px var(--sans);cursor:pointer}
.ib-chips button.on{border-color:var(--acc);color:var(--acc);background:var(--adim)}
.ib-chips em{font-style:normal;font-weight:600;font-size:11px;color:var(--t3)}.ib-chips em.ib-new{color:#fff;background:var(--acc);border-radius:9px;padding:0 6px;line-height:17px}
.ib-panes{display:grid;grid-template-columns:minmax(300px,420px) 1fr;gap:12px;min-height:420px}
.ib-list{display:flex;flex-direction:column;max-height:calc(100vh - 220px);overflow:auto;padding:4px}
.ib-it{display:grid;grid-template-columns:10px 1fr auto;gap:10px;align-items:start;text-align:left;padding:10px 12px;border:0;border-radius:8px;background:none;color:var(--t2);cursor:pointer;width:100%}
.ib-it:hover{background:var(--s2)}.ib-it.on{background:var(--adim)}
.ib-it .ib-dot{width:8px;height:8px;border-radius:50%;margin-top:6px;background:transparent}
.ib-it.unread .ib-dot{background:var(--acc)}.ib-it.unread.sev-warn .ib-dot{background:var(--mixed)}.ib-it.unread.sev-alert .ib-dot{background:var(--short)}
.ib-it-b{display:flex;flex-direction:column;gap:3px;min-width:0}
.ib-it-t{font:500 13px/1.35 var(--sans);color:var(--t1)}.ib-it.unread .ib-it-t{font-weight:700}
.ib-it small{font-size:11.5px;color:var(--t3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ib-it time{font-size:11px;color:var(--t3);white-space:nowrap;font-feature-settings:"tnum"}
.ib-cat{font:700 10px var(--sans);text-transform:uppercase;letter-spacing:.4px;color:var(--t2)}
.ib-cat.c-live{color:var(--acc)}.ib-cat.c-safety{color:var(--short)}.ib-cat.c-broker,.ib-cat.c-data{color:var(--mixed)}
.ib-read{display:flex;flex-direction:column;gap:10px}.ib-read h3{margin:0;font-size:17px;line-height:1.35}
.ib-r-h{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.ib-text{margin:0;font-size:13.5px;line-height:1.6;color:var(--t1);white-space:pre-wrap}
.ib-facts{display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;margin:4px 0;font-size:13px}.ib-facts dt{color:var(--t3)}.ib-facts dd{margin:0;color:var(--t1);font-feature-settings:"tnum"}
.ib-back{display:none;align-self:flex-start}.ib-pick,.ib-empty{padding:16px}
.ib-bell{position:relative;width:34px;height:34px;border-radius:8px;border:1px solid var(--b1);background:var(--s1);color:var(--t2);display:grid;place-items:center;cursor:pointer;flex:none}
.ib-bell:hover{color:var(--acc);border-color:var(--acc)}
.ib-bell em{position:absolute;top:-6px;right:-6px;min-width:18px;height:18px;padding:0 4px;border-radius:9px;background:var(--acc);color:#fff;font:700 10.5px/18px var(--sans);font-style:normal;text-align:center}
.ib-bell em.alert{background:var(--short)}
.dp-bell{display:inline-grid;place-items:center;width:30px;height:28px;border-radius:7px;border:1px solid var(--b1);background:var(--s1);color:var(--t3);cursor:pointer;padding:0}
.dp-bell.on{color:var(--acc);border-color:color-mix(in srgb,var(--acc) 40%,var(--b1))}
@media (max-width:860px){.ib-panes{grid-template-columns:1fr}.ib-list{max-height:none}.ib .ib-read{display:none}.ib.ib-reading .ib-read{display:flex}
  .ib.ib-reading .ib-list{display:none}.ib-back{display:inline-flex}}
`;

// the deployment's Inbox switch (the Live list's rows and the run page): a bell on / off — Live and Shadow on by default, Paper off
export function NotifyToggle({ d, onChanged, label = false }) {
  const [on, setOn] = useState(!!d.notify), [busy, setBusy] = useState(false);
  useEffect(() => setOn(!!d.notify), [d.notify]);
  const flip = async e => {
    e.stopPropagation(); setBusy(true);
    try { const r = await api(`/api/live/deployments/${d.id}/notify`, { method: "POST", json: { on: !on } }); setOn(r.notify); onChanged && onChanged(r.notify); }
    catch { /* stays as it was */ } finally { setBusy(false); }
  };
  const t = on ? "Notifications on: its trades come to your Inbox (and phone). Click to turn off." : "Notifications off. Click to get its trades in your Inbox.";
  return <button type="button" className={`dp-bell ${on ? "on" : ""}${label ? " ghost sm" : ""}`} id={`dp-notify-${d.id}`} aria-pressed={on} title={t} aria-label={t}
    disabled={busy} onClick={flip} style={label ? { width: "auto", padding: "0 10px", gap: 6, display: "inline-flex", alignItems: "center" } : undefined}>
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>{!on && <path d="m2 2 20 20"/>}</svg>
    {label && <span>{on ? "Notifications on" : "Notifications off"}</span>}</button>;
}
