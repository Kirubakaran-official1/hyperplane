// The Lens app after sign-in (owner 2026-11-21): a side nav like Hyperplane's — Dashboard and Quants, folds to icons with « — a top bar
// with the account menu (Account details, change password, dark mode, sign out), and the pages. Addresses: / · /quants · /quants/new
// (?from=<id>: Copy and edit — a new quant starting from that one) · /quants/:id (its result) · /runs/:id (one run's result) ·
// /portfolio?q=<ids> (several quants as one) · /quants/:id/optimise (?job=<id>: one optimization — owner 2026-11-25: "a better name than sweep": the Optimizer).
import React, { useEffect, useState } from "react";
import { api, Logo, PwBox } from "./ui.jsx";
import { Dashboard } from "./dashboard.jsx";
import { Quants } from "./quants.jsx";
import { Builder, MKT_TAB, mktOf } from "./builder.jsx";
import { Result } from "./results.jsx";
import { Portfolio } from "./portfolio.jsx";
import { PortfolioManager } from "./pm.jsx";
import { Brokers } from "./brokers.jsx";
import { LivePage } from "./deploy.jsx";
import { Optimise } from "./optimise.jsx";
import { InboxPage, InboxBell, ControlCentre } from "./inbox.jsx";
import { PhonePush, MobileAppPop, INSTALLED, appInfo, appPushSync } from "./phone.jsx";
import { DataLogin } from "./datalogin.jsx";
import { PremiumApp } from "./pfapp.jsx";
import { QueuePage, QueueHost, QueueBadge } from "./queue.jsx";

const Ic = ({ d }) => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>;
const NAV = [
  ["/", "Dashboard", <Ic key="d" d={<><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></>}/>],
  ["/quants", "Quants", <Ic key="q" d={<><path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 6-7"/></>}/>],
  // round 58 (owner 2026-11-28: "another tab in Lens — Quant – Commodity"): gold, silver, crude oil … quants on MCX
  ["/commodity", "Commodity", <Ic key="c" d={<><path d="M6 3h12l3 6-9 12L3 9z"/><path d="M3 9h18"/><path d="m9 3 3 6 3-6"/><path d="m12 9 0 12"/></>}/>],
  // owner 2027-01-01: Delta Exchange — crypto, US stocks, metals and oil; "keep the mcx commodity and delta commodity as different"
  ["/delta", "Delta Exchange", <Ic key="dx" d={<><circle cx="12" cy="12" r="9"/><path d="M12 7.5 16.5 16h-9z"/></>}/>],
  // owner 2026-12-25: the Premium Finder — the best premium of every script with options (its own app, no longer per quant)
  ["/premium", "Premium Finder", <Ic key="pf" d={<><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/><path d="M11 8v6M8.5 9.5h3.5a1.5 1.5 0 0 1 0 3H9"/></>}/>],
  // owner 2026-12-02: the portfolio manager — sizes, diversification and scale for real capital
  ["/queue", "Queue", <Ic key="qu" d={<><path d="M4 6h11M4 12h11M4 18h7"/><path d="M17 12v8l5-4z"/></>}/>],
  ["/pm", "Portfolio manager", <Ic key="pm" d={<><path d="M21 12a9 9 0 1 1-9-9v9z"/><path d="M15 3.4A9 9 0 0 1 20.6 9H15z"/></>}/>],
  // owner 2026-12-09: broker accounts for live orders (Flattrade, Shoonya) and data (Dhan)
  ["/live", "Live", <Ic key="lv" d={<><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8a6 6 0 0 1 0 8.4M7.8 16.2a6 6 0 0 1 0-8.4M19 5a10 10 0 0 1 0 14M5 19A10 10 0 0 1 5 5"/></>}/>],
  ["/brokers", "Brokers", <Ic key="bk" d={<><path d="M9 7V3M15 7V3"/><path d="M6 7h12v4a6 6 0 0 1-12 0z"/><path d="M12 17v4"/></>}/>],
  // owner 2026-12-15: the Inbox — every trade, the broker / data sign-in reminders, finished optimizations
  ["/inbox", "Inbox", <Ic key="ib" d={<><path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></>}/>],
  // owner 2026-12-24: the Fyers / Dhan data sign-in inside Lens (the same connection as Hyperplane's Lens admin) — for whoever holds "Open Data login"
  ["/datalogin", "Data login", <Ic key="dl" d={<><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="M10 17l5-5-5-5"/><path d="M15 12H3"/></>}/>],
];
// each side-nav item's page in the access manager (Lens admin → Access manager): the menu shows only the pages the person holds (/api/me apps)
const NAV_KEY = { "/": "dashboard", "/quants": "quants", "/commodity": "commodity", "/delta": "delta", "/premium": "premium", "/queue": "queue", "/pm": "pm", "/live": "live", "/brokers": "brokers", "/inbox": "inbox", "/datalogin": "datalogin" };

export // the finder's answers from the address (results.jsx CorrAsk): the period and Math
function corrAsk() {
  const sp = new URLSearchParams(window.location.search);
  return sp.get("corr") === "1" ? { from: sp.get("pf") || null, to: sp.get("pt") || null, math: sp.get("math") === "1", sb: +sp.get("sb") || null } : null;
}

function route() {
  const p = window.location.pathname.replace(/\/+$/, "") || "/";
  let m;
  if (p === "/") return { page: "dash" };
  if (p === "/quants") return { page: "quants", market: "nse" };
  if (p === "/commodity") return { page: "quants", market: "mcx" };
  if (p === "/delta") return { page: "quants", market: "delta" };
  if ((m = p.match(/^\/live\/(\d+)\/edit$/))) return { page: "build", live: +m[1] };     // a live quant's strategy, edited (2026-12-21)
  if (p === "/quants/new") return { page: "build", from: +new URLSearchParams(window.location.search).get("from") || null, lv: +new URLSearchParams(window.location.search).get("live") || null, lver: +new URLSearchParams(window.location.search).get("v") || null, market: ["mcx", "delta"].find(x => x === new URLSearchParams(window.location.search).get("market")) || "nse" };
  if ((m = p.match(/^\/quants\/(\d+)\/edit$/))) return { page: "result", quant: +m[1] };          // an old address: a quant no longer changes
  if ((m = p.match(/^\/quants\/(\d+)$/))) return { page: "result", quant: +m[1] };
  if ((m = p.match(/^\/quants\/(\d+)\/optimise$/))) return { page: "opt", quant: +m[1], job: +new URLSearchParams(window.location.search).get("job") || null, from: +new URLSearchParams(window.location.search).get("from") || null, corr: corrAsk(), adj: new URLSearchParams(window.location.search).get("adj") || null };
  if ((m = p.match(/^\/runs\/(\d+)$/))) return { page: "result", run: +m[1] };
  if (p === "/pm") return { page: "pm" };
  if (p === "/queue") return { page: "queue" };
  if (p === "/premium") return { page: "premium" };
  if (p === "/brokers") return { page: "brokers" };
  if (p === "/datalogin") return { page: "datalogin" };
  if (p === "/inbox") return { page: "inbox", n: +new URLSearchParams(window.location.search).get("n") || null };
  if (p === "/notifications") return { page: "notif" };
  if (p === "/live") return { page: "live" };
  if (p === "/live/data") return { page: "live", tab: "data" };
  if (p === "/live/portfolios") return { page: "live", tab: "pf" };
  if ((m = p.match(/^\/live\/portfolios\/(\d+)$/))) return { page: "live", tab: "pf", pf: +m[1] };
  if ((m = p.match(/^\/live\/(\d+)$/))) return { page: "live", id: +m[1] };
  if (p === "/pm/new") return { page: "pm", id: "new" };
  if ((m = p.match(/^\/pm\/(\d+)$/))) return { page: "pm", id: +m[1] };
  if (p === "/portfolio") return { page: "portfolio", ids: [...new Set((new URLSearchParams(window.location.search).get("q") || "").split(",").map(Number).filter(Boolean))].slice(0, 20) };
  return { page: "dash" };
}

// a page that opens one quant tells the side nav its market (round 58: a commodity quant's result / optimizer lights "Commodity")
export const markNav = idx => window.dispatchEvent(new CustomEvent("lens-market", { detail: mktOf(null, idx) }));

export function go(path) {
  if (window.location.pathname + window.location.search !== path) window.history.pushState(null, "", path);
  window.dispatchEvent(new Event("lens-route"));
  window.scrollTo(0, 0);
}

// the account (owner 2026-12-15: the people, their passwords and sign-in codes are set in lens/.env by the administrator — no sign-up):
// the mobile number, and every device signed in now with Sign out (own sessions only)
// a new authenticator (owner 2026-12-25): password → QR / key → the first code from the new entry; the old entry works until that code is right
function TotpChange({ onDone, onCancel }) {
  const [pw, setPw] = useState(""), [n, setN] = useState(null), [qr, setQr] = useState(""), [code, setCode] = useState("");
  const [msg, setMsg] = useState(""), [busy, setBusy] = useState(false), [copied, setCopied] = useState(false);
  const start = async e => {
    e.preventDefault(); setBusy(true); setMsg("");
    try {
      const r = await api("/api/account/totp/start", { method: "POST", json: { password: pw } });
      setPw(""); setN(r);
      try {                                                       // (the picture is drawn here in the browser: the key goes to no other service)
        const q = (await import("qrcode-generator")).default(0, "M");
        q.addData(r.uri); q.make(); setQr(q.createDataURL(5, 20));
      } catch { /* no picture: the key below works the same */ }
    } catch (x) { setMsg(x.message); } finally { setBusy(false); }
  };
  const finish = async v => {
    setBusy(true); setMsg("");
    try { onDone(await api("/api/account/totp", { method: "POST", json: { ticket: n.ticket, code: v } })); }
    catch (x) { setMsg(x.message); setCode(""); if (/start again/i.test(x.message)) { setN(null); setQr(""); } setBusy(false); }
  };
  const onCode = e => { const v = e.target.value.replace(/\D/g, "").slice(0, 6); setCode(v); if (v.length === 6 && !busy) finish(v); };
  const copy = () => navigator.clipboard.writeText(n.key).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }).catch(() => setMsg("Copy did not work — type the key instead"));
  return (
    <div className="totp" id="ac-totp">
      {!n ? <form onSubmit={start} className="totp-pw">
        <label className="fld" htmlFor="totp-pw">Your Lens password<PwBox id="totp-pw" value={pw} onChange={e => setPw(e.target.value)} autoComplete="current-password" autoFocus/></label>
        <button className="primary sm" id="totp-start" disabled={busy || !pw}>{busy ? "Please wait…" : "Continue"}</button>
        <button type="button" className="ghost sm" onClick={onCancel}>Cancel</button>
      </form> : <div className="totp-new">
        {qr && <img src={qr} id="totp-qr" alt="QR code for your authenticator app" width="180" height="180"/>}
        <div className="totp-steps">
          <p><b>1.</b> In Google or Microsoft Authenticator press <b>+</b> and scan this picture.</p>
          <p className="muted small">On this phone, or no camera? <a href={n.uri} id="totp-open">Open in the authenticator app</a>, or choose “Enter a setup key”:</p>
          <div className="totp-key"><code id="totp-key">{n.key.match(/.{1,4}/g).join(" ")}</code>
            <button type="button" className="ghost sm" id="totp-copy" onClick={copy}>{copied ? "Copied" : "Copy"}</button></div>
          <label className="fld" htmlFor="totp-code"><span><b>2.</b> Enter the 6-digit code it shows</span>
            <input id="totp-code" className="code-in" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={onCode} maxLength={6} disabled={busy}/></label>
          <p className="muted small">Your old code keeps working until the new one is confirmed. Then delete the old Lens entry; your other devices are signed out.</p>
          <button type="button" className="ghost sm" onClick={onCancel}>Cancel</button>
        </div>
      </div>}
      {msg && <div className="err-box" role="alert" id="totp-err">{msg}</div>}
    </div>);
}

function AccountModal({ me, onClose, onSaved }) {
  const [totp, setTotp] = useState(false);
  const [phone, setPhone] = useState((me.phone || "").replace(/^\+91 /, ""));
  const [msg, setMsg] = useState(""), [ok, setOk] = useState(""), [busy, setBusy] = useState(false), [devs, setDevs] = useState(null);
  const loadDevs = () => api("/api/account/sessions").then(setDevs).catch(e => setMsg(e.message));
  useEffect(() => { loadDevs(); }, []);
  const save = async (path, json, done) => {
    setBusy(true); setMsg(""); setOk("");
    try { await api(path, { method: "POST", json }); setOk(done); onSaved && onSaved(); await loadDevs(); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const when = t => new Date(t).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  const others = (devs || []).filter(d => !d.current).length;
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-label="Account" id="acct-modal">
        <div className="modal-h"><h3>Account</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <div className="g2">
            <label className="fld">Full name<input id="ac-name" value={me.name} readOnly/></label>
            <label className="fld">Mobile number<input id="ac-phone" inputMode="numeric" value={phone} onChange={e => setPhone(e.target.value.replace(/\D/g, "").slice(0, 10))}/></label>
          </div>
          <div className="row"><span className="muted small">Email: <b>{me.email}</b> · member since {new Date(me.since).toLocaleDateString("en-IN", { month: "short", year: "numeric" })}</span>
            <button type="button" className="ghost sm" style={{ marginLeft: "auto" }} disabled={busy} id="ac-save"
              onClick={() => save("/api/account/profile", { phone: phone ? `+91 ${phone}` : "" }, "Details saved")}>Save</button></div>
          <p className="muted small" id="ac-managed" style={{ margin: 0 }}>Your name and password are set by your Lens administrator — ask them if you
            forgot the password.</p>
          <div className="row"><span><b style={{ fontSize: 14 }}>Authenticator app</b><br/><small className="muted">The 6-digit code you enter when you sign in</small></span>
            {!totp && <button type="button" className="ghost sm" style={{ marginLeft: "auto" }} id="ac-totp-btn"
              onClick={() => { setMsg(""); setOk(""); setTotp(true); }}>Change authenticator</button>}</div>
          {totp && <TotpChange onCancel={() => setTotp(false)} onDone={r => { setTotp(false); loadDevs();
            setOk(`Authenticator changed — use the new code from now on${r.ended ? `. Signed out ${r.ended} other device${r.ended > 1 ? "s" : ""}` : ""}`); }}/>}
          <PhonePush/>
          <h4 style={{ margin: "6px 0 0", fontSize: 14 }}>Signed-in devices</h4>
          <div className="dev-list" id="ac-devices">{devs === null ? <span className="muted small">Loading…</span>
            : devs.map(d => <div key={d.id} className="dev-row" data-dev={d.id}>
              <span><b>{d.device || "Unknown device"}</b>{d.current && <span className="chip sm" style={{ marginLeft: 6 }}>This device</span>}
                <small className="muted">Signed in {when(d.created_at)} · last used {when(d.last_seen)} · until {when(d.expires_at)}</small></span>
              {!d.current && <button type="button" className="ghost sm" disabled={busy} onClick={() => save("/api/account/sessions/end", { id: d.id }, "Signed out that device")}>Sign out</button>}
            </div>)}</div>
          {others > 0 && <div className="row"><button type="button" className="ghost sm" id="ac-out-others" disabled={busy} style={{ marginLeft: "auto" }}
            onClick={() => save("/api/account/sessions/end", { others: true }, `Signed out ${others} other device${others > 1 ? "s" : ""}`)}>Sign out all other devices</button></div>}
          {msg && <div className="err-box" role="alert">{msg}</div>}
          {ok && <div className="ok">{ok}</div>}
        </div>
      </div>
    </div>);
}

// the live prices light (owner 2026-12-15: "the streaming green signal in the lens top right corner … the data vendor is connected or not"):
// /api/live/health every 15 s (people with Live on) — green: every feed that should stream is streaming · amber: one is down · red: none ·
// grey: the market is closed (the feeds rest), or every vendor is switched off (2027-01-01: a vendor switched off or never set up is not "down"). A click lists each vendor with why it is off
export const VNAME = { fyers: "Fyers", dhan: "Dhan", upstox: "Upstox" };
const fState = f => f.status === "connected" ? "ok" : f.resting ? "idle" : f.status === "off" && !/not signed in|not set up|paused/i.test(f.error || "") ? "idle" : "down";
function FeedLight() {
  const [h, setH] = useState(null), [open, setOpen] = useState(false);
  useEffect(() => {
    let live = true;
    const load = () => {                                          // (one try a time, not api()'s three: the light turns red at once)
      if (document.hidden) return;
      fetch("/api/live/health", { credentials: "same-origin" }).then(r => r.json().catch(() => ({})).then(j => { if (!r.ok) throw new Error(j.detail || "Lens Live is not running"); return j; }))
        .then(x => live && setH(x)).catch(e => live && setH({ err: e.message || "Lens Live is not running" }));
    };
    load();
    const t = setInterval(load, 15000), vis = () => !document.hidden && load();
    document.addEventListener("visibilitychange", vis);
    return () => { live = false; clearInterval(t); document.removeEventListener("visibilitychange", vis); };
  }, []);
  useEffect(() => {
    if (!open) return;
    const close = e => { if (!e.target.closest(".feed")) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  if (!h) return null;
  const fs = Object.entries(h.feeds || {}), st = fs.map(([, f]) => fState(f));
  const ok = st.filter(x => x === "ok").length, down = st.filter(x => x === "down").length;
  const [cls, txt] = h.err ? ["fd-bad", "Live stopped"] : ok && !down ? ["fd-ok", "Live prices"] : ok ? ["fd-warn", `Live prices · ${down} down`]
    : down ? ["fd-bad", "No live prices"] : fs.length && fs.every(([, f]) => f.resting) ? ["fd-bad", "No live prices"] : ["fd-idle", "Market closed"];   // (own class names: the app has global .ok / .bad)
  const says = f => f.status === "connected" ? `Streaming${f.since ? ` since ${String(f.since).slice(11, 16)}` : ""}${f.delay_p50 != null ? ` · ${Math.round(f.delay_p50)} ms` : ""}`
    : f.status === "off" ? (f.error || "Off") : `${f.status[0].toUpperCase()}${f.status.slice(1)}${f.error ? ` — ${f.error}` : ""}`;
  return (
    <div className="feed">
      <button type="button" className={`feed-btn ${cls}`} id="feed-light" onClick={() => setOpen(v => !v)} aria-expanded={open}
        title={fs.map(([v, f]) => `${VNAME[v] || v}: ${says(f)}`).join("\n") || txt}><i className="feed-dot"/><span className="feed-t">{txt}</span></button>
      {open && <div className="acct-menu feed-menu" id="feed-menu">
        <div className="acct-who"><b>Live prices</b><span>{h.err ? h.err : "The market data feeds Lens Live trades on"}</span></div>
        {fs.map(([v, f], i) => <div key={v} className="feed-row" data-vendor={v}><i className={`feed-dot ${st[i] === "ok" ? "fd-ok" : st[i] === "idle" ? "fd-idle" : "fd-bad"}`}/>
          <span><b>{VNAME[v] || v}{h.primary === v && !f.resting ? " · main" : ""}</b><small>{says(f)}</small></span></div>)}
        {fs.some(([v, f]) => v === "fyers" && /not signed in/i.test(f.error || "")) && <small className="feed-hint" id="feed-fyers-hint">Fyers no longer allows
          the automatic morning sign-in (since 12 Dec 2026). Connect Fyers once each morning on the Data login page.</small>}
      </div>}
    </div>);
}

function AccountMenu({ me, onOut, onAccount, dark, setDark }) {
  const [open, setOpen] = useState(false), [mob, setMob] = useState(false);
  useEffect(() => {
    if (!open) return;
    const close = e => { if (!e.target.closest(".acct")) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  const initials = me.name.split(" ").map(x => x[0]).slice(0, 2).join("").toUpperCase();
  return (
    <div className="acct">
      <button type="button" className="acct-btn" id="acct-btn" onClick={() => setOpen(v => !v)} aria-haspopup="menu" aria-expanded={open}>
        <span className="acct-av">{initials}</span><span className="acct-name">{me.name.split(" ")[0]}</span>▾</button>
      {open && <div className="acct-menu" role="menu">
        <div className="acct-who"><b>{me.name}</b><span>{me.email}</span></div>
        <button type="button" role="menuitem" className="acct-it" id="acct-account" onClick={() => { setOpen(false); onAccount(); }}>Account</button>
        <button type="button" role="menuitem" className="acct-it" id="acct-notif" onClick={() => { setOpen(false); go("/notifications"); }}>Notification control centre</button>
        {!INSTALLED() && <button type="button" role="menuitem" className="acct-it" id="acct-mobile" onClick={() => { setOpen(false); setMob(true); }}>Mobile app<small className="muted"> · Android · iPhone</small></button>}
        <button type="button" role="menuitem" className="acct-it" onClick={() => setDark(!dark)}>{dark ? "Light mode" : "Dark mode"}</button>
        <button type="button" role="menuitem" className="acct-it" id="acct-out" onClick={onOut}>Sign out</button>
      </div>}
      {mob && <MobileAppPop onClose={() => setMob(false)}/>}
    </div>);
}

// a newer Lens put on while this tab was open (owner 2026-11-28: "I couldn't see the P&L graph" — the tab still ran the old page): the page
// looks every minute and when the tab comes back; a bar offers Reload, and the next move to another page loads the new one by itself
const BUILD_RE = /\/assets\/index-[\w-]+\.js/;
function useNewBuild() {
  const [upd, setUpd] = useState(false);
  useEffect(() => {
    const mine = [...document.scripts].map(x => (x.src.match(BUILD_RE) || [])[0]).find(Boolean);
    if (!mine) return undefined;                                  // (the development server: no built page)
    let busy = false;
    const look = async () => {
      if (busy || document.hidden) return;
      busy = true;
      try {
        const r = await fetch("/", { cache: "no-store" });
        const now = r.ok ? ((await r.text()).match(BUILD_RE) || [])[0] : null;
        if (now && now !== mine) setUpd(true);
      } catch { /* offline for a moment: the next look */ } finally { busy = false; }
    };
    const t = setInterval(look, 60000);
    document.addEventListener("visibilitychange", look); window.addEventListener("focus", look);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", look); window.removeEventListener("focus", look); };
  }, []);
  return upd;
}

export function App({ me, onOut, reload }) {
  const [r, setR] = useState(route()), [nav, setNav] = useState(false), [acct, setAcct] = useState(false), [navMkt, setNavMkt] = useState(null);
  useEffect(() => { const h = e => setNavMkt(e.detail); window.addEventListener("lens-market", h); return () => window.removeEventListener("lens-market", h); }, []);
  const [mini, setMiniRaw] = useState(() => { try { return localStorage.getItem("lens-nav-mini") === "1"; } catch { return false; } });
  const setMini = v => { setMiniRaw(v); try { localStorage.setItem("lens-nav-mini", v ? "1" : "0"); } catch { /* storage blocked */ } };
  const [dark, setDarkRaw] = useState(() => { try { return localStorage.getItem("lens-theme") === "dark"; } catch { return false; } });
  const setDark = v => { setDarkRaw(v); try { localStorage.setItem("lens-theme", v ? "dark" : "light"); } catch { /* storage blocked */ } };
  useEffect(() => { document.documentElement.dataset.theme = dark ? "dark" : "light"; }, [dark]);
  const upd = useNewBuild();
  useEffect(() => { appPushSync(); }, []);                         // the Lens Android app: its notifications for this person, once signed in
  useEffect(() => {                                                // a notice opened on its own page (a live failure → that deployment): read
    const n = +new URLSearchParams(window.location.search).get("n");
    if (n && r.page !== "inbox") api("/api/inbox/read", { method: "POST", json: { ids: [n] } }).then(() => window.dispatchEvent(new Event("lens-inbox"))).catch(() => {});
  }, [r]);
  useEffect(() => {
    const f = () => { if (upd) { window.location.reload(); return; } setR(route()); setNav(false); setNavMkt(null); };
    window.addEventListener("popstate", f); window.addEventListener("lens-route", f);
    return () => { window.removeEventListener("popstate", f); window.removeEventListener("lens-route", f); };
  }, [upd]);
  const title = { dash: "Dashboard", quants: "Quants", build: r.live ? `Edit live quant L${r.live}` : r.from ? "Copy and edit" : "Create quant", result: "Result", portfolio: "Portfolio", opt: "Optimizer", premium: "Premium Finder", queue: "Queue", pm: "Portfolio manager", brokers: "Brokers", live: "Live", inbox: "Inbox", datalogin: "Data login" }[r.page];
  const apps = Object.fromEntries((me.apps || []).map(a => [a.key, a.name])), can = k => k in apps;
  const active = r.page === "datalogin" ? "/datalogin" : r.page === "dash" ? "/" : r.page === "premium" ? "/premium" : r.page === "queue" ? "/queue" : r.page === "pm" ? "/pm" : r.page === "brokers" ? "/brokers" : r.page === "live" ? "/live" : r.page === "inbox" || r.page === "notif" ? "/inbox" : MKT_TAB[r.page === "build" && navMkt ? navMkt : r.market || navMkt] || "/quants";
  return (
    <div className={`shell ${mini ? "mini" : ""}`}>
      <aside className={`sn ${nav ? "open" : ""}`} aria-label="Main">
        <div className="sn-head"><Logo size={34}/><div className="sn-brand"><div className="brand-name">Hyperplane <b>LENS</b></div><div className="brand-by">by QuantFriday</div></div>
          <button type="button" className="sn-fold" id="nav-fold" onClick={() => setMini(!mini)} aria-label={mini ? "Open the side menu" : "Fold the side menu"} title={mini ? "Open the menu" : "Fold the menu"}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              {mini ? <path d="m9 6 6 6-6 6"/> : <path d="m15 6-6 6 6 6"/>}</svg></button></div>
        {NAV.filter(([p]) => can(NAV_KEY[p])).map(([p, l, ic]) => <button key={p} type="button" className={`sn-it ${active === p ? "on" : ""}`} id={`nav-${p === "/datalogin" ? "datalogin" : p === "/delta" ? "delta" : p === "/premium" ? "premium" : l.toLowerCase()}`} title={mini ? apps[NAV_KEY[p]] || l : undefined} onClick={() => go(p)}>{ic}<span>{apps[NAV_KEY[p]] || l}</span>{p === "/queue" && <QueueBadge/>}</button>)}
        <div className="sn-foot">Backtests on minute data. Past results do not promise future returns.</div>
      </aside>
      <div className={`sn-scrim ${nav ? "on" : ""}`} onClick={() => setNav(false)}/>
      <div className="shell-main">
        <header className="top">
          <button type="button" className="sn-burger" onClick={() => setNav(true)} aria-label="Open menu">☰</button>
          <h2 id="page-title">{title}</h2>
          {me.live_on && <FeedLight/>}
          {can("inbox") && <InboxBell go={go}/>}
          <AccountMenu me={me} onOut={onOut} onAccount={() => setAcct(true)} dark={dark} setDark={setDark}/>
        </header>
        <main className="page" id="page">
          {r.page === "dash" && <Dashboard/>}
          {r.page === "quants" && <Quants market={r.market} key={r.market}/>}
          {r.page === "build" && <Builder from={r.from} market={r.market} live={r.live} fromLive={r.lv ? { id: r.lv, v: r.lver } : null} key={`${r.live ? `L${r.live}` : r.lv ? `B${r.lv}v${r.lver || 0}` : r.from || "new"}-${r.market}`}/>}
          {r.page === "result" && <Result quant={r.quant} run={r.run} me={me} key={`${r.quant}-${r.run}`}/>}
          {r.page === "portfolio" && <Portfolio ids={r.ids} key={r.ids.join(",")}/>}
          {r.page === "premium" && (can("premium") ? <PremiumApp/> : <p className="muted" id="pfa-off">Your access does not include the Premium Finder — ask your Lens administrator.</p>)}
          {r.page === "queue" && (can("queue") ? <QueuePage/> : <p className="muted" id="queue-off">Your access does not include the Queue — ask your Lens administrator.</p>)}
          {r.page === "pm" && <PortfolioManager id={r.id} key={r.id || "list"}/>}
          {r.page === "brokers" && <Brokers/>}
          {r.page === "datalogin" && (can("datalogin") ? <DataLogin/> : <p className="muted" id="dl-off">Your access does not include the Data login — ask your Lens administrator.</p>)}
          {r.page === "inbox" && <InboxPage open={r.n} go={go} key={r.n || "inbox"}/>}
          {r.page === "notif" && <ControlCentre go={go}/>}
          {r.page === "live" && (me.live_on ? <LivePage id={r.id} tab={r.tab} pf={r.pf} key={`${r.id}-${r.tab}-${r.pf}`}/> : <p className="muted" id="live-off">Lens Live is not switched on for your account.</p>)}
          {r.page === "opt" && <Optimise id={r.quant} job={r.job} from={r.from} corr={r.corr} adj={r.adj} key={r.quant}/>}
        </main>
      </div>
      <QueueHost can={can("queue")}/>
      {upd && <div className="upd-bar" id="upd-bar" role="status"><span>Lens has been updated.</span>
        <button type="button" className="primary sm" id="upd-reload" onClick={() => window.location.reload()}>Reload</button></div>}
      {acct && <AccountModal me={me} onClose={() => setAcct(false)} onSaved={reload}/>}
    </div>);
}
