// The Lens Inbox — Hyperplane's Inbox, exactly (owner 2026-12-15: "I want the exact UI and UX experience of the Hyperplane inbox").
// The same three panes and behaviour as frontend/app/src/inbox.jsx:
//   left    tabs Action · Updates · Done, search, the category filter + group-by (always on screen), collapsible groups with a coloured code;
//           each row: title · age, then **who it is from** · summary, then #id · code · status · date
//   middle  the notice: type chip, reference, title, category · raised · age · status, a fact strip, Overview (the words, what to open,
//           Mark done with a note / Reopen) and Activity (a timeline)
//   right   the status flow (Raised → Seen → Done; a sign-in reminder: Reminded → Signed in) and a help box
// Lens's notices are information (approvals come later, when colleagues have roles): Action = a notice that needs you (a broker not signed
// in, a refused order, prices down); Updates = everything else; Done = settled or marked done. Own notices only (/api/inbox, row-level security).
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./ui.jsx";
import { PhonePush } from "./phone.jsx";

const META = {
  live: { code: "LT", name: "Live trades", c: "var(--acc)" },
  paper: { code: "PT", name: "Paper trades", c: "#4c6ef5" },
  safety: { code: "OS", name: "Orders & safety", c: "#e03131" },
  broker: { code: "BL", name: "Broker login", c: "#e8590c" },
  data: { code: "DL", name: "Data login", c: "#ae3ec9" },
  research: { code: "RS", name: "Research", c: "#0f9f8f" },
  system: { code: "SY", name: "System", c: "#64748b" },
};
const ORDER = ["live", "paper", "safety", "broker", "data", "research", "system"];
const TABS = [["action", "Action"], ["info", "Updates"], ["done", "Done"]];
const KIND = { entry: "TRADE ENTRY", exit: "TRADE EXIT", day: "DAY SUMMARY", status: "DEPLOYMENT", not_placed: "NOT PLACED", by_hand: "CLOSED BY HAND",
  alert: "ALERT", halted: "ORDERS STOPPED", step: "STEP FAILED", exit_stopped: "EXIT WAITING", login: "SIGN-IN NEEDED", login_stop: "SIGN-IN NEEDED",
  fyers_15d: "SIGN-IN ENDING", optimise: "OPTIMIZATION", tpl: "TEMPLATES", agent: "LENS AGENT", portfolio: "PORTFOLIO ANALYSIS", backtest: "BACKTEST",
  feeds: "LIVE PRICES", disk: "DISK SPACE", test: "TEST", test_ring: "TEST RING" };
const tabOf = x => x.done_at ? "done" : x.sev !== "info" ? "action" : "info";
const age = iso => {
  const m = Math.max(0, (Date.now() - new Date(iso).getTime()) / 60000);
  return m < 60 ? `${Math.max(1, Math.round(m))}m` : m < 1440 ? `${Math.round(m / 60)}h` : m < 10080 ? `${Math.round(m / 1440)}d` : m < 43200 ? `${Math.round(m / 10080)}W` : `${Math.round(m / 43200)}M`;
};
const day = iso => iso ? new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const dt = iso => iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const rupee = v => `₹${Math.abs(+v).toLocaleString("en-IN", { minimumFractionDigits: +v % 1 ? 2 : 0, maximumFractionDigits: 2 })}`;
const money = v => v == null ? "—" : `${v < 0 ? "-" : v > 0 ? "+" : ""}${rupee(v)}`;
const refOf = x => `#${x.id}`;
const subjOf = x => (x.title.split(":")[0] || "").trim();            // the deployment / account a notice is about ("Live BN: exit …")
const fromOf = x => ({ live: subjOf(x), paper: subjOf(x), safety: subjOf(x), broker: "Broker sign-in", data: "Data sign-in", research: "Lens research", system: "Lens" })[x.cat] || "Lens";
const summary = x => { const b = x.body || {}; return b.text || (b.pnl != null ? `P&L ${money(b.pnl)}` : "Tap to open it"); };
const groupName = x => x.cat === "broker" || x.cat === "data" || x.cat === "research" || x.cat === "system" ? (META[x.cat] || {}).name : subjOf(x);

const Ic = ({ n, s = 14 }) => <svg width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{{
  check: <path d="M20 6 9 17l-5-5"/>, chevron: <path d="m9 18 6-6-6-6"/>, search: <><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></>,
  bell: <><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></>, list: <><path d="M8 6h13M8 12h13M8 18h13"/><path d="M3 6h.01M3 12h.01M3 18h.01"/></>,
}[n]}</svg>;

function openOf(x) {
  const r = x.ref || {};
  if (r.dep) return [`/live/${r.dep}`, "Open the deployment"];
  if (r.acc || x.cat === "broker") return ["/brokers", "Open Brokers"];
  if (r.run && r.quant && x.kind === "optimise") return [`/quants/${r.quant}/optimise?job=${r.run}`, "Open the optimization"];
  if (r.run && r.quant) return [`/quants/${r.quant}`, "Open the quant"];
  if (r.run) return [`/runs/${r.run}`, "Open the result"];
  return null;
}

function factsOf(x) {
  const b = x.body || {}, m = META[x.cat] || META.system, f = [];
  if (x.cat === "live" || x.cat === "paper" || x.cat === "safety") {
    f.push(["Deployment", subjOf(x) || "—"]);
    if (b.side && b.contract) f.push(["Trade", `${b.side} ${b.contract}`]); else if (b.contract) f.push(["Contract", b.contract]);
    if (b.qty != null) f.push(["Quantity", b.qty]);
    if (b.entry != null) f.push(["Entry", rupee(b.entry)]);
    if (b.price != null) f.push([x.kind === "exit" ? "Exit" : "Price", rupee(b.price)]);
    if (b.reason) f.push(["Why", b.reason]);
    if (b.pnl != null) f.push(["P&L", money(b.pnl)]);
    if (b.exits != null) f.push(["Closed legs", b.exits]);
  } else if (x.cat === "broker" || x.cat === "data") {
    f.push(["Application", m.name]);
    if (b.deps != null) f.push(["Live quants waiting", b.deps]);
    if ((b.reminded || []).length) f.push(["Reminded", `${b.reminded.length} time${b.reminded.length > 1 ? "s" : ""}`]);
  } else {
    f.push(["Application", m.name]);
    if (b.status) f.push(["Result", b.status === "done" ? "Finished" : "Failed"]);
  }
  f.push(["Raised on", day(x.created_at)]);
  return f;
}

function Flow({ x }) {
  const b = x.body || {}, login = x.cat === "broker" || x.cat === "data";
  const steps = login
    ? [["Reminder from Lens", dt(x.created_at), true], ["Reminded", (b.reminded || []).length ? b.reminded.join(" · ") : "Once", (b.reminded || []).length > 0 || !!x.done_at],
       ["Seen", x.read_at ? dt(x.read_at) : "Not yet", !!x.read_at], ["Signed in", x.done_at ? `${dt(x.done_at)}${b.done ? ` · ${b.done}` : ""}` : "Not yet", !!x.done_at]]
    : [["Raised by Lens", dt(x.created_at), true], ["Seen", x.read_at ? dt(x.read_at) : "Not yet", !!x.read_at],
       ["Done", x.done_at ? `${dt(x.done_at)}${b.note ? ` · ${b.note}` : b.done ? ` · ${b.done}` : ""}` : "Open", !!x.done_at]];
  const firstOpen = steps.findIndex(s => !s[2]);
  return <div className="ib-flow" id="ib-flow">{steps.map(([t, s, ok], i) => (
    <div key={t} className={`ib-step ${ok ? "fin" : i === firstOpen ? "now" : ""}`}><i>{ok ? <Ic n="check" s={13}/> : i + 1}</i><div><b>{t}</b><small>{s}</small></div></div>))}</div>;
}

function Activity({ x }) {
  const b = x.body || {}, ev = [[x.created_at, (META[x.cat] || META.system).name === "Broker login" ? "Reminder from Lens" : "Raised by Lens", x.title, "a"]];
  (b.reminded || []).slice(1).forEach(t => ev.push([`${(x.created_at || "").slice(0, 11)}${t}:00`, `Reminded again at ${t}`, "", ""]));
  if (x.updated_at && x.updated_at !== x.created_at && !(b.reminded || []).length) ev.push([x.updated_at, "Updated", "", ""]);
  if (x.read_at) ev.push([x.read_at, "Seen by you", "", ""]);
  if (x.done_at) ev.push([x.done_at, "Closed", b.note || b.done || "", "g"]);
  ev.sort((a, c) => String(a[0]).localeCompare(String(c[0])));
  return <ol className="ib-tl" id="ib-activity">{ev.map(([at, t, s, k], i) => (
    <li key={i} className={k}><i><Ic n={k === "g" ? "check" : k === "a" ? "bell" : "list"} s={12}/></i><div><b>{t}</b><small>{dt(at)}{s ? ` · ${s}` : ""}</small></div></li>))}</ol>;
}

// Remind me later (owner 2026-12-15: "a complete, easy reminder in the inbox"): the notice comes back unread and to the phone then
function RemindMe({ x, onChange }) {
  const [busy, setBusy] = useState(false);
  const set = async json => { setBusy(true); try { onChange(await api(`/api/inbox/${x.id}/remind`, { method: "POST", json })); } catch { /* stays */ } finally { setBusy(false); } };
  if (x.remind_at) return <div className="ib-remind on" id="ib-remind">⏰ Reminder at <b>{dt(x.remind_at)}</b>
    <button type="button" className="ghost sm" disabled={busy} onClick={() => set({ off: true })} id="ib-remind-off">Cancel</button></div>;
  return <div className="ib-remind" id="ib-remind"><span>Remind me</span>{[["15 min", { minutes: 15 }], ["1 hour", { minutes: 60 }], ["3 hours", { minutes: 180 }], ["Tomorrow 9:00", { tomorrow: true }]].map(([l, j]) =>
    <button key={l} type="button" className="ghost sm" disabled={busy} data-remind={l} onClick={() => set(j)}>{l}</button>)}</div>;
}

// Notification settings (owner 2026-12-15: "the proper notification management"): this phone, what rings like a call, what reaches the
// phone, and each deployment's notifications — in one centred window
export function NotifSettings({ onClose, go }) {
  const [p, setP] = useState(null), [deps, setDeps] = useState(null);
  useEffect(() => {
    api("/api/inbox/prefs").then(setP).catch(() => setP({ phone: [], ring: [] }));
    api("/api/live/deployments").then(r => setDeps(r.deployments)).catch(() => setDeps([]));
    const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k);
  }, []);
  const flip = async (key, v) => { setP(o => ({ ...o, ring: o.ring.map(x => x.key === key ? { ...x, on: v } : x) }));
    await api("/api/inbox/prefs", { method: "POST", json: { phone: { [key]: v } } }).catch(() => {}); };
  return <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal ns-modal" role="dialog" aria-label="Notification settings" id="ns-modal">
      <div className="modal-h"><h3>Notification settings</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">
        <section className="ns-sec"><PhonePush/></section>
        <section className="ns-sec" id="ns-ring"><h4>Ring like a call</h4>
          <p className="muted small">Rings with the alarm sound until you open it — only for live deployments with real orders.</p>
          {(p ? p.ring : []).map(r => <label key={r.key} className="ns-sw"><input type="checkbox" data-ring={r.key} checked={r.on} onChange={e => flip(r.key, e.target.checked)}/>
            <span>{r.label}</span></label>)}</section>
        <section className="ns-sec" id="ns-deps"><h4>Each deployment</h4>
          <p className="muted small">On: its trades come to your Inbox and phone. Off: only its failures. Live and Shadow start on, Paper off.</p>
          {deps === null ? <span className="muted small">Loading…</span> : !deps.length ? <span className="muted small">Nothing deployed yet.</span>
            : <div className="ns-deps">{deps.map(d => <div key={d.id} className="ns-dep" data-dep={d.id}>
              <span><b>{d.name}</b><small className="muted"> · {d.mode === "live" && !d.shadow ? "Live" : d.shadow ? "Shadow" : "Paper"} · {d.status}</small></span>
              <NotifyToggle d={d} label/></div>)}</div>}</section>
      </div>
    </div></div>;
}

function Detail({ x, go, onChange, onBack }) {
  const [tab, setTab] = useState("overview"), [note, setNote] = useState(""), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  useEffect(() => { setTab("overview"); setNote(""); setErr(""); }, [x.id]);
  const b = x.body || {}, m = META[x.cat] || META.system, t = tabOf(x), o = openOf(x);
  const set = async path => {
    setBusy(true); setErr("");
    try { onChange(await api(`/api/inbox/${x.id}/${path}`, { method: "POST", json: path === "done" ? { note } : undefined })); setNote(""); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const help = x.cat === "broker" ? ["The broker's session ends every day (SEBI's daily sign-in). Sign in on the Brokers page; Lens also tries by itself.", "/brokers", "Open Brokers"]
    : x.cat === "data" ? ["Fyers and Dhan are connected in Hyperplane ⚙ Admin → Lens admin → Fyers login / Dhan login.", null, null]
    : x.cat === "safety" ? ["The run page shows its orders, positions and the broker's own words.", (x.ref || {}).dep ? `/live/${x.ref.dep}` : "/live", "Open Live"]
    : ["Every live and paper trade, sign-in reminder and finished optimization comes here.", "/live", "Open Live"];
  return (<>
    <div className="ib-m" id="ib-detail" data-item={x.id}>
      <div className="ib-mh">
        <button type="button" className="ib-back" id="ib-back" onClick={onBack}><span aria-hidden="true">‹</span> All items</button>
        <div className="l1"><span className="ib-chip" style={{ background: `color-mix(in srgb,${m.c} 14%,transparent)`, color: m.c }}>{KIND[x.kind] || x.kind.toUpperCase()}</span><span>{refOf(x)}</span></div>
        <h2 id="ib-title">{x.title}</h2>
        <div className="l3"><span>{m.name}</span><span>·</span><span>Raised {day(x.created_at)}</span><span className="sp"/>
          <span title="Age">{age(x.updated_at)}</span><span className={`ib-st s-${t}`} id="ib-status"><i/>{t === "done" ? "Done" : t === "action" ? "Action" : "Update"}</span></div>
      </div>
      <div className="ib-facts" id="ib-facts">{factsOf(x).map(([k, v]) => <div key={k}><span>{k}</span><b className={k === "P&L" ? (b.pnl >= 0 ? "up" : "down") : ""}>{v}</b></div>)}</div>
      <div className="ib-dt" role="tablist">{[["overview", "Overview"], ["activity", "Activity"]].map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)} id={`ib-tab-${k}`}>{l}</button>)}</div>
      <div className="ib-body">
        {tab === "activity" ? <Activity x={x}/> : <>
          <div className="ib-msg" id="ib-text">{b.text || x.title}</div>
          {(b.reminded || []).length > 0 && <p className="ib-note" id="ib-reminded">Reminded at {b.reminded.join(" · ")}.{x.done_at ? "" : " The next reminder comes in 15 minutes, until 09:30."}</p>}
          <div className="ib-act">
            {o && <button type="button" className="primary sm" id="ib-open" onClick={() => go(o[0])}>{o[1]}</button>}
            {x.done_at ? <button type="button" className="ghost sm" onClick={() => set("reopen")} disabled={busy} id="ib-reopen">Reopen</button>
              : <><input value={note} onChange={e => setNote(e.target.value.slice(0, 200))} placeholder="Add a note (optional)" aria-label="Note" maxLength={200} id="ib-note"/>
                <button type="button" className="ghost sm" onClick={() => set("done")} disabled={busy} id="ib-done"><Ic n="check"/> Mark done</button></>}
          </div>
          <RemindMe x={x} onChange={onChange}/>
          {b.reminded_you && <p className="ib-note">⏰ You asked to be reminded — {b.reminded_you}.</p>}
          {err && <div className="err-box" role="alert">{err}</div>}
          {(x.cat === "live" || x.cat === "paper") && <p className="ib-note">Worked out from the deployment's own log{x.cat === "live" ? " and the broker's fills" : ""}. Past results do not promise future returns.</p>}
        </>}
      </div>
    </div>
    <aside className="ib-r" aria-label="Status">
      <div className="ib-rh">Status flow</div><Flow x={x}/>
      <div className="ib-help">{help[0]}{help[1] && <button type="button" className="ghost sm" onClick={() => go(help[1])}>{help[2]}</button>}</div>
    </aside>
  </>);
}

export function InboxPage({ open: openId, go }) {
  const [items, setItems] = useState(null), [err, setErr] = useState("");
  const [tab, setTab] = useState("action"), [q, setQ] = useState(""), [group, setGroup] = useState("cat"), [only, setOnly] = useState(null);
  const [shut, setShut] = useState(() => new Set()), [sel, setSel] = useState(null), [cats, setCats] = useState([]), [ns, setNs] = useState(false);
  const load = useCallback(() => api("/api/inbox?limit=500").then(r => { setItems(r.items); setCats(r.cats); setErr(""); }).catch(e => setErr(e.message)), []);
  useEffect(() => { load(); const t = setInterval(() => document.visibilityState === "visible" && load(), 30000); return () => clearInterval(t); }, [load]);
  const pick = x => {
    setSel(x.id);
    if (!x.read_at) { setItems(o => o.map(i => i.id === x.id ? { ...i, read_at: new Date().toISOString() } : i));
      api("/api/inbox/read", { method: "POST", json: { ids: [x.id] } }).then(() => window.dispatchEvent(new Event("lens-inbox"))).catch(() => {}); }
  };
  useEffect(() => {                                                    // opened from a phone notification / the bell: that notice, on its tab
    if (!openId || !items) return;
    const x = items.find(i => i.id === openId); if (x) { setTab(tabOf(x)); pick(x); }
  }, [openId, !!items]);
  useEffect(() => {                                                    // first visit: start where something is (Action, else Updates)
    if (!items || openId) return;
    if (!items.some(x => tabOf(x) === "action") && items.some(x => tabOf(x) === "info")) setTab("info");
  }, [!!items]);
  const ql = q.trim().toLowerCase();
  const base = useMemo(() => (items || []).filter(x => (!only || x.cat === only) && (!ql || `${x.title} ${summary(x)} ${refOf(x)} ${fromOf(x)}`.toLowerCase().includes(ql))), [items, only, ql]);
  const counts = Object.fromEntries(TABS.map(([k]) => [k, base.filter(x => tabOf(x) === k).length]));
  const shown = base.filter(x => tabOf(x) === tab);
  const groups = useMemo(() => {
    if (group === "none") return [{ k: "all", label: "All items", code: "ALL", c: "var(--t3)", list: shown }];
    const mp = new Map();
    shown.forEach(x => { const k = group === "cat" ? x.cat : `${x.cat}:${groupName(x)}`; if (!mp.has(k)) mp.set(k, []); mp.get(k).push(x); });
    return [...mp.entries()].map(([k, list]) => { const a = list[0].cat, me = META[a] || META.system;
      return { k, label: group === "cat" ? me.name : groupName(list[0]), code: me.code, c: me.c, list, o: ORDER.indexOf(a) }; })
      .sort((a, c) => a.o - c.o || a.label.localeCompare(c.label));
  }, [shown, group]);
  const cur = (items || []).find(x => x.id === sel);
  const changed = r => { if (r) setItems(o => o.map(i => i.id === r.id ? r : i)); load(); window.dispatchEvent(new Event("lens-inbox")); };
  const catsIn = ORDER.filter(a => (items || []).some(x => x.cat === a) || cats.some(c => c.key === a && c.n));
  const allRead = async () => { await api("/api/inbox/read", { method: "POST", json: { all: true } }).catch(() => {}); load(); window.dispatchEvent(new Event("lens-inbox")); };
  const unread = (items || []).filter(x => !x.read_at).length;
  return (
    <div className="ib-wrap"><div className={`ib ${cur ? "sel" : ""}`} id="inbox">
      <div className="ib-l">
        <div className="ib-tabs" role="tablist">{TABS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)} id={`ib-t-${k}`}>{l}{counts[k] > 0 && <em>({counts[k]})</em>}</button>)}</div>
        <div className="ib-tools">
          <div className="ib-srch"><label><Ic n="search" s={15}/><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search title, quant, #id" aria-label="Search inbox" id="ib-q"/></label>
            <button type="button" className="ghost sm" id="ib-allread" disabled={!unread} onClick={allRead} title="Mark every notice read">Read all</button>
            <button type="button" className="ghost sm ib-gear" id="ib-settings" onClick={() => setNs(true)} title="Notification settings" aria-label="Notification settings">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg></button></div>
          <div className="ib-sel">
            <select value={only || ""} onChange={e => setOnly(e.target.value || null)} aria-label="Category" id="ib-app">
              <option value="">All categories</option>
              {catsIn.map(a => <option key={a} value={a}>{META[a].name} ({(items || []).filter(x => x.cat === a && tabOf(x) === tab).length})</option>)}
            </select>
            <select value={group} onChange={e => setGroup(e.target.value)} aria-label="Group by" id="ib-group">
              <option value="cat">By category</option><option value="quant">By quant / account</option><option value="none">No grouping</option>
            </select>
          </div>
        </div>
        <div className="ib-list" id="ib-list">
          {!items ? <div className="ib-none">{err || "Loading…"}</div>
            : !shown.length ? <div className="ib-none" id="ib-none">{tab === "action" ? "Nothing needs you — every broker is signed in and no order was refused." : tab === "info" ? "No updates yet. Your trades, finished optimizations and daily summaries show here." : "Nothing completed yet."}</div>
            : groups.map(g => { const off = shut.has(g.k); return (
              <div key={g.k} data-group-of={g.k}>
                <button type="button" className={`ib-gh ${off ? "shut" : ""}`} onClick={() => setShut(s => { const n = new Set(s); n.has(g.k) ? n.delete(g.k) : n.add(g.k); return n; })} aria-expanded={!off}>
                  <span className="chev"><Ic n="chevron" s={13}/></span><span className="ib-badge" style={{ "--c": g.c }}>{g.code}</span><b>{g.label}</b><em>({g.list.length})</em></button>
                {!off && g.list.map(x => (
                  <button key={x.id} type="button" className={`ib-row ${sel === x.id ? "on" : ""} ${x.read_at ? "" : "un"}`} onClick={() => pick(x)} data-ib={x.id}>
                    <span className="ib-tt"><span>{x.title}</span></span><span className="ib-ag" title="Age">{age(x.updated_at)}</span>
                    <span className="ib-sm"><b>{fromOf(x)}</b> · {summary(x)}</span>
                    <span className="ib-mt"><span>{refOf(x)}</span><span className="ib-ap" style={{ color: (META[x.cat] || META.system).c }}>{(META[x.cat] || META.system).code}</span>
                      <span>{tabOf(x) === "done" ? "Done" : tabOf(x) === "action" ? "Action" : "Update"}</span><span className="ib-dd">{dt(x.updated_at)}</span></span>
                  </button>))}
              </div>); })}
        </div>
      </div>
      {cur ? <Detail x={cur} go={go} onChange={changed} onBack={() => setSel(null)}/>
        : <><div className="ib-m"><div className="ib-empty"><div><b>Select an item</b>Pick anything on the left to see the details and its history.</div></div></div>
          <aside className="ib-r"><div className="ib-rh">Status flow</div><div className="ib-empty">The steps of the item you pick show here.</div></aside></>}
    </div>{ns && <NotifSettings onClose={() => setNs(false)} go={go}/>}</div>);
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

// Hyperplane's Inbox CSS (frontend/app/src/inbox.jsx), copied as it is — the swap / helpdesk parts Lens has no use for left out
export const INBOX_CSS = `
.ib{display:grid;grid-template-columns:minmax(300px,360px) minmax(0,1fr) minmax(260px,320px);min-height:calc(100vh - 150px);border:1px solid var(--b1);border-radius:12px;background:var(--s1);overflow:hidden}
.ib-wrap{container-type:inline-size;min-width:0}
.ib-l{display:flex;flex-direction:column;min-width:0;border-right:1px solid var(--b1)}
.ib-tabs{display:flex;border-bottom:1px solid var(--b1)}
.ib-tabs button{flex:1;height:44px;white-space:nowrap;padding:0 6px;border:0;border-bottom:2px solid transparent;background:none;color:var(--t2);font:600 13px var(--sans);cursor:pointer}
.ib-tabs button.on{color:var(--acc);border-bottom-color:var(--acc)}.ib-tabs button em{font-style:normal;margin-left:4px;font-weight:700}
.ib-tools{display:flex;flex-direction:column;gap:8px;padding:10px 12px;border-bottom:1px solid var(--b1)}
.ib-srch{display:flex;gap:8px;align-items:center}
.ib-sel{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:8px}
.ib-sel select{width:100%;height:34px;padding:0 8px;border:1px solid var(--b2);border-radius:8px;background:var(--bg);color:var(--t1);font:500 12.5px var(--sans);cursor:pointer}
.ib-srch label{flex:1;display:flex;align-items:center;gap:6px;height:34px;padding:0 10px;border:1px solid var(--b2);border-radius:8px;background:var(--bg);color:var(--t3)}
.ib-srch input{flex:1;min-width:0;border:0;background:none;outline:0;color:var(--t1);font:400 13px var(--sans)}
.ib-list{flex:1;overflow-y:auto}
.ib-gh{display:flex;align-items:center;gap:10px;width:100%;padding:10px 12px;border:0;border-bottom:1px solid var(--b1);background:var(--s2);cursor:pointer;color:var(--t1);text-align:left}
.ib-gh .chev{color:var(--t3);transform:rotate(90deg);transition:transform .2s}.ib-gh.shut .chev{transform:none}
.ib-badge{flex:none;display:inline-grid;place-items:center;min-width:30px;height:22px;padding:0 6px;border-radius:6px;background:var(--c);color:#fff;font:700 11px var(--sans);letter-spacing:.03em}
.ib-gh b{flex:1;min-width:0;font:600 12.5px var(--sans);text-transform:uppercase;letter-spacing:.03em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ib-gh em{font-style:normal;color:var(--t3);font-weight:600}
.ib-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 10px;width:100%;padding:10px 12px 10px 14px;border:0;border-bottom:1px solid var(--b1);border-left:3px solid transparent;background:none;text-align:left;cursor:pointer;color:inherit;font:inherit}
.ib-row:hover{background:color-mix(in srgb,var(--acc) 4%,transparent)}.ib-row.on{background:var(--adim);border-left-color:var(--acc)}
.ib-row .ib-rf{font:500 11.5px var(--sans);color:var(--t3);font-feature-settings:"tnum"}.ib-row .ib-ag{display:inline-flex;align-items:center;gap:4px;font:500 11.5px var(--sans);color:var(--t3);justify-self:end}
.ib-row .ib-tt{grid-column:1;display:flex;align-items:center;gap:6px;font:500 13.5px/19px var(--sans);color:var(--t1);min-width:0}.ib-row .ib-tt span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ib-row.un .ib-tt{font-weight:700}.ib-row.un .ib-tt::before{content:"";flex:none;width:7px;height:7px;border-radius:50%;background:var(--acc)}
.ib-row .ib-sm{grid-column:1/-1;font-size:12.5px;color:var(--t3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ib-row .ib-sm b{font-weight:600;color:var(--t2)}
.ib-row .ib-mt{grid-column:1/-1;display:flex;align-items:center;gap:10px;font-size:11.5px;color:var(--t3)}.ib-row .ib-mt .ib-ap{font-weight:600}.ib-row .ib-mt .ib-proc{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}.ib-row .ib-mt .ib-dd{margin-left:auto}.ib-row .ib-dd{font-size:11.5px;color:var(--t3);justify-self:end;white-space:nowrap}
.ib-none{padding:28px 16px;text-align:center;font-size:13px;color:var(--t3)}
.ib-m{min-width:0;display:flex;flex-direction:column;overflow-y:auto}
.ib-mh{display:flex;flex-direction:column;gap:6px;padding:16px 20px;border-bottom:1px solid var(--b1)}
.ib-mh .l1{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--t3)}
.ib-chip{display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:5px;background:var(--adim);color:var(--acc);font:700 10.5px var(--sans);letter-spacing:.05em}
.ib-mh h2{margin:0;font:700 19px/26px var(--sans);color:var(--t1)}
.ib-mh .l3{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12.5px;color:var(--t2)}.ib-mh .l3 .sp{flex:1}
.ib-st{display:inline-flex;align-items:center;gap:6px;font:600 12.5px var(--sans)}.ib-st i{width:8px;height:8px;border-radius:50%;background:currentColor}
.ib-st.s-action{color:var(--mixed)}.ib-st.s-info{color:var(--acc)}.ib-st.s-done{color:var(--long)}
.ib-facts{display:flex;flex-wrap:wrap;border-bottom:1px solid var(--b1)}
.ib-facts div{padding:10px 20px;border-right:1px solid var(--b1);min-width:0}.ib-facts div:last-child{border-right:0}
.ib-facts span{display:block;font:600 10.5px var(--sans);letter-spacing:.05em;text-transform:uppercase;color:var(--t3)}.ib-facts b{display:block;margin-top:2px;font:600 13.5px var(--sans);color:var(--t1);font-feature-settings:"tnum"}
.ib-dt{display:flex;gap:4px;padding:0 20px;border-bottom:1px solid var(--b1)}
.ib-dt button{height:42px;padding:0 12px;border:0;border-bottom:2px solid transparent;background:none;color:var(--t2);font:600 13.5px var(--sans);cursor:pointer}.ib-dt button.on{color:var(--acc);border-bottom-color:var(--acc)}
.ib-body{padding:16px 20px;display:flex;flex-direction:column;gap:14px}
.ib-act{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.ib-act input{flex:1;min-width:180px;height:36px;border:1px solid var(--b2);border-radius:6px;background:var(--bg);color:var(--t1);padding:0 10px;font:13px var(--sans)}
.ib-msg{white-space:pre-wrap;font-size:14px;line-height:22px;color:var(--t1);padding:14px 16px;border:1px solid var(--b1);border-radius:10px;background:var(--bg)}
.ib-note{font-size:12px;color:var(--t3)}
.ib-tl{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.ib-tl li{position:relative;display:grid;grid-template-columns:22px minmax(0,1fr);gap:10px;padding-bottom:16px}
.ib-tl li::before{content:"";position:absolute;left:10px;top:20px;bottom:0;width:2px;background:var(--b1)}.ib-tl li:last-child::before{display:none}
.ib-tl li i{width:22px;height:22px;border-radius:50%;display:grid;place-items:center;background:var(--s3);color:var(--t2)}.ib-tl li.g i{background:var(--longd);color:var(--long)}.ib-tl li.a i{background:var(--adim);color:var(--acc)}
.ib-tl b{display:block;font:600 13px var(--sans);color:var(--t1)}.ib-tl small{display:block;font-size:12px;color:var(--t3)}
.ib-r{min-width:0;border-left:1px solid var(--b1);display:flex;flex-direction:column;overflow-y:auto;background:var(--s1)}
.ib-rh{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid var(--b1);font:700 12px var(--sans);letter-spacing:.05em;text-transform:uppercase;color:var(--t2)}
.ib-flow{padding:14px 16px;display:flex;flex-direction:column;gap:0}
.ib-step{display:grid;grid-template-columns:24px minmax(0,1fr);gap:10px;position:relative;padding-bottom:14px}
.ib-step::before{content:"";position:absolute;left:11px;top:24px;bottom:0;width:2px;background:var(--b1)}.ib-step:last-child::before{display:none}.ib-step.fin::before{background:var(--long)}
.ib-step i{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;border:2px solid var(--b2);background:var(--s1);color:var(--t3)}
.ib-step.fin i{border-color:var(--long);background:var(--long);color:#fff}.ib-step.now i{border-color:var(--mixed);color:var(--mixed)}
.ib-step b{display:block;font:600 13px var(--sans);color:var(--t1)}.ib-step small{display:block;font-size:12px;color:var(--t3)}
.ib-help{margin:4px 16px 16px;padding:12px;border-radius:10px;background:var(--s2);font-size:12.5px;color:var(--t2);display:flex;flex-direction:column;gap:8px;align-items:flex-start}
.ib-empty{flex:1;display:grid;place-items:center;padding:40px 20px;text-align:center;color:var(--t3);font-size:13px}.ib-empty b{display:block;font:600 15px var(--sans);color:var(--t1);margin-bottom:4px}
.ib-back{display:none}
@container (max-width:1180px){.ib{grid-template-columns:minmax(280px,330px) minmax(0,1fr)}.ib-r{grid-column:2;border-left:0;border-top:1px solid var(--b1)}.ib-m{grid-row:1}}
@container (max-width:760px){
  .ib{grid-template-columns:minmax(0,1fr)}.ib-l{border-right:0}.ib-r{grid-column:1}
  .ib.sel .ib-l{display:none}.ib:not(.sel) .ib-m,.ib:not(.sel) .ib-r{display:none}
  .ib-back{display:inline-flex;align-self:flex-start;align-items:center;gap:4px;height:30px;padding:0 10px;margin-bottom:4px;border:1px solid var(--b2);border-radius:999px;background:var(--s1);color:var(--t2);font:600 12px var(--sans);cursor:pointer}
  .ib-facts{display:grid;grid-template-columns:1fr 1fr}.ib-facts div{border-right:0;border-bottom:1px solid var(--b1);padding:8px 16px}
  .ib-hm{display:none}.ib-mh,.ib-body{padding-left:16px;padding-right:16px}.ib-dt{padding:0 12px}
}
.ib-gh .chev{display:inline-grid}.ib-act input{flex:1;min-width:180px;height:32px;border:1px solid var(--b2);border-radius:6px;background:var(--bg);color:var(--t1);padding:0 10px;font:13px var(--sans)}.ib-facts b.up{color:var(--long)}.ib-facts b.down{color:var(--short)}
.ib-srch .ghost{flex:none}
.ib-bell{position:relative;width:34px;height:34px;border-radius:8px;border:1px solid var(--b1);background:var(--s1);color:var(--t2);display:grid;place-items:center;cursor:pointer;flex:none}
.ib-bell:hover{color:var(--acc);border-color:var(--acc)}
.ib-bell em{position:absolute;top:-6px;right:-6px;min-width:18px;height:18px;padding:0 4px;border-radius:9px;background:var(--acc);color:#fff;font:700 10.5px/18px var(--sans);font-style:normal;text-align:center}
.ib-bell em.alert{background:var(--short)}
.dp-bell{display:inline-grid;place-items:center;width:30px;height:28px;border-radius:7px;border:1px solid var(--b1);background:var(--s1);color:var(--t3);cursor:pointer;padding:0}
.dp-bell.on{color:var(--acc);border-color:color-mix(in srgb,var(--acc) 40%,var(--b1))}
.ib-remind{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12.5px;color:var(--t2)}.ib-remind>span{margin-right:4px}.ib-remind.on{color:var(--t1)}
.ns-modal{max-width:620px}.ns-sec{display:flex;flex-direction:column;gap:8px;padding:12px 0;border-bottom:1px solid var(--b1)}.ns-sec:last-child{border-bottom:0}.ns-sec h4{margin:0;font-size:14px}.ns-sec p{margin:0}
.ns-sw{display:flex;gap:8px;align-items:center;font-size:13px}.ns-deps{display:flex;flex-direction:column;gap:6px;max-height:260px;overflow:auto}.ns-dep{display:flex;align-items:center;gap:10px;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--b1)}.ns-dep:last-child{border-bottom:0}.ns-dep span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ib-gear{flex:none;display:inline-grid;place-items:center;width:34px;padding:0}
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
