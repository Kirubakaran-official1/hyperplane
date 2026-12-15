// The Lens app after sign-in (owner 2026-11-21): a side nav like Hyperplane's — Dashboard and Quants, folds to icons with « — a top bar
// with the account menu (Account details, change password, dark mode, sign out), and the pages. Addresses: / · /quants · /quants/new
// (?from=<id>: Copy and edit — a new quant starting from that one) · /quants/:id (its result) · /runs/:id (one run's result) ·
// /portfolio?q=<ids> (several quants as one) · /quants/:id/optimise (?job=<id>: one optimization — owner 2026-11-25: "a better name than sweep": the Optimizer).
import React, { useEffect, useState } from "react";
import { api, Logo } from "./ui.jsx";
import { Dashboard } from "./dashboard.jsx";
import { Quants } from "./quants.jsx";
import { Builder, COMMODITY_HINT } from "./builder.jsx";
import { Result } from "./results.jsx";
import { Portfolio } from "./portfolio.jsx";
import { PortfolioManager } from "./pm.jsx";
import { Brokers } from "./brokers.jsx";
import { LivePage } from "./deploy.jsx";
import { Optimise } from "./optimise.jsx";

const Ic = ({ d }) => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>;
const NAV = [
  ["/", "Dashboard", <Ic key="d" d={<><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></>}/>],
  ["/quants", "Quants", <Ic key="q" d={<><path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 6-7"/></>}/>],
  // round 58 (owner 2026-11-28: "another tab in Lens — Quant – Commodity"): gold, silver, crude oil … quants on MCX
  ["/commodity", "Commodity", <Ic key="c" d={<><path d="M6 3h12l3 6-9 12L3 9z"/><path d="M3 9h18"/><path d="m9 3 3 6 3-6"/><path d="m12 9 0 12"/></>}/>],
  // owner 2026-12-02: the portfolio manager — sizes, diversification and scale for real capital
  ["/pm", "Portfolio manager", <Ic key="pm" d={<><path d="M21 12a9 9 0 1 1-9-9v9z"/><path d="M15 3.4A9 9 0 0 1 20.6 9H15z"/></>}/>],
  // owner 2026-12-09: broker accounts for live orders (Flattrade, Shoonya) and data (Dhan)
  ["/live", "Live", <Ic key="lv" d={<><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8a6 6 0 0 1 0 8.4M7.8 16.2a6 6 0 0 1 0-8.4M19 5a10 10 0 0 1 0 14M5 19A10 10 0 0 1 5 5"/></>}/>],
  ["/brokers", "Brokers", <Ic key="bk" d={<><path d="M9 7V3M15 7V3"/><path d="M6 7h12v4a6 6 0 0 1-12 0z"/><path d="M12 17v4"/></>}/>],
];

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
  if (p === "/quants/new") return { page: "build", from: +new URLSearchParams(window.location.search).get("from") || null, market: new URLSearchParams(window.location.search).get("market") === "mcx" ? "mcx" : "nse" };
  if ((m = p.match(/^\/quants\/(\d+)\/edit$/))) return { page: "result", quant: +m[1] };          // an old address: a quant no longer changes
  if ((m = p.match(/^\/quants\/(\d+)$/))) return { page: "result", quant: +m[1] };
  if ((m = p.match(/^\/quants\/(\d+)\/optimise$/))) return { page: "opt", quant: +m[1], job: +new URLSearchParams(window.location.search).get("job") || null, from: +new URLSearchParams(window.location.search).get("from") || null, corr: corrAsk(), adj: new URLSearchParams(window.location.search).get("adj") || null };
  if ((m = p.match(/^\/runs\/(\d+)$/))) return { page: "result", run: +m[1] };
  if (p === "/pm") return { page: "pm" };
  if (p === "/brokers") return { page: "brokers" };
  if (p === "/live") return { page: "live" };
  if (p === "/live/data") return { page: "live", tab: "data" };
  if ((m = p.match(/^\/live\/(\d+)$/))) return { page: "live", id: +m[1] };
  if (p === "/pm/new") return { page: "pm", id: "new" };
  if ((m = p.match(/^\/pm\/(\d+)$/))) return { page: "pm", id: +m[1] };
  if (p === "/portfolio") return { page: "portfolio", ids: [...new Set((new URLSearchParams(window.location.search).get("q") || "").split(",").map(Number).filter(Boolean))].slice(0, 20) };
  return { page: "dash" };
}

// a page that opens one quant tells the side nav its market (round 58: a commodity quant's result / optimizer lights "Commodity")
export const markNav = idx => window.dispatchEvent(new CustomEvent("lens-market", { detail: COMMODITY_HINT.has(idx) ? "mcx" : "nse" }));

export function go(path) {
  if (window.location.pathname + window.location.search !== path) window.history.pushState(null, "", path);
  window.dispatchEvent(new Event("lens-route"));
  window.scrollTo(0, 0);
}

function AccountModal({ me, onClose, onSaved }) {
  const [f, setF] = useState({ name: me.name, phone: (me.phone || "").replace(/^\+91 /, ""), current: "", next: "" });
  const [msg, setMsg] = useState(""), [ok, setOk] = useState(""), [busy, setBusy] = useState(false);
  const save = async (path, json, done) => {
    setBusy(true); setMsg(""); setOk("");
    try { await api(path, { method: "POST", json }); setOk(done); onSaved(); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-label="Account" id="acct-modal">
        <div className="modal-h"><h3>Account</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <div className="g2">
            <label className="fld">Full name<input id="ac-name" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} maxLength={60}/></label>
            <label className="fld">Mobile number<input id="ac-phone" inputMode="numeric" value={f.phone} onChange={e => setF({ ...f, phone: e.target.value.replace(/\D/g, "").slice(0, 10) })}/></label>
          </div>
          <div className="row"><span className="muted small">Email: <b>{me.email}</b> · member since {new Date(me.since).toLocaleDateString("en-IN", { month: "short", year: "numeric" })}</span>
            <button type="button" className="ghost sm" style={{ marginLeft: "auto" }} disabled={busy} onClick={() => save("/api/account/profile", { name: f.name.trim(), phone: f.phone ? `+91 ${f.phone}` : "" }, "Details saved")}>Save details</button></div>
          <h4 style={{ margin: "6px 0 0", fontSize: 14 }}>Change password</h4>
          <div className="g2">
            <label className="fld">Current password<input id="ac-cur" type="password" value={f.current} onChange={e => setF({ ...f, current: e.target.value })} autoComplete="current-password"/></label>
            <label className="fld">New password<input id="ac-new" type="password" value={f.next} onChange={e => setF({ ...f, next: e.target.value })} autoComplete="new-password"/></label>
          </div>
          <div className="row"><span className="muted small">8+ characters with letters and numbers. Other devices are signed out.</span>
            <button type="button" className="ghost sm" style={{ marginLeft: "auto" }} disabled={busy || !f.current || !f.next} id="ac-pw"
              onClick={() => save("/api/account/password", { current: f.current, new: f.next }, "Password changed")}>Change password</button></div>
          {msg && <div className="err-box" role="alert">{msg}</div>}
          {ok && <div className="ok">{ok}</div>}
        </div>
      </div>
    </div>);
}

// the live prices light (owner 2026-12-15: "the streaming green signal in the lens top right corner … the data vendor is connected or not"):
// /api/live/health every 15 s (people with Live on) — green: every feed that should stream is streaming · amber: one is down · red: none ·
// grey: the market is closed (the feeds rest). A click lists each vendor with why it is off
const VNAME = { fyers: "Fyers", dhan: "Dhan" };
const fState = f => f.status === "connected" ? "ok" : f.status === "off" && !/not signed in|not set up|paused/i.test(f.error || "") ? "idle" : "down";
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
    : down ? ["fd-bad", "No live prices"] : ["fd-idle", "Market closed"];   // (own class names: the app has global .ok / .bad)
  const says = f => f.status === "connected" ? `Streaming${f.since ? ` since ${String(f.since).slice(11, 16)}` : ""}${f.delay_p50 != null ? ` · ${Math.round(f.delay_p50)} ms` : ""}`
    : f.status === "off" ? (f.error || "Off") : `${f.status[0].toUpperCase()}${f.status.slice(1)}${f.error ? ` — ${f.error}` : ""}`;
  return (
    <div className="feed">
      <button type="button" className={`feed-btn ${cls}`} id="feed-light" onClick={() => setOpen(v => !v)} aria-expanded={open}
        title={fs.map(([v, f]) => `${VNAME[v] || v}: ${says(f)}`).join("\n") || txt}><i className="feed-dot"/><span className="feed-t">{txt}</span></button>
      {open && <div className="acct-menu feed-menu" id="feed-menu">
        <div className="acct-who"><b>Live prices</b><span>{h.err ? h.err : "The market data feeds Lens Live trades on"}</span></div>
        {fs.map(([v, f], i) => <div key={v} className="feed-row" data-vendor={v}><i className={`feed-dot ${st[i] === "ok" ? "fd-ok" : st[i] === "idle" ? "fd-idle" : "fd-bad"}`}/>
          <span><b>{VNAME[v] || v}</b><small>{says(f)}</small></span></div>)}
        {fs.some(([v, f]) => v === "fyers" && /not signed in/i.test(f.error || "")) && <small className="feed-hint" id="feed-fyers-hint">Fyers no longer allows
          the automatic morning sign-in (since 12 Dec 2026). Connect Fyers once each morning: Hyperplane ⚙ Admin → Lens admin → Fyers &amp; limits → Connection.</small>}
      </div>}
    </div>);
}

function AccountMenu({ me, onOut, onAccount, dark, setDark }) {
  const [open, setOpen] = useState(false);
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
        <button type="button" role="menuitem" className="acct-it" onClick={() => setDark(!dark)}>{dark ? "Light mode" : "Dark mode"}</button>
        <button type="button" role="menuitem" className="acct-it" id="acct-out" onClick={onOut}>Sign out</button>
      </div>}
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
  useEffect(() => {
    const f = () => { if (upd) { window.location.reload(); return; } setR(route()); setNav(false); setNavMkt(null); };
    window.addEventListener("popstate", f); window.addEventListener("lens-route", f);
    return () => { window.removeEventListener("popstate", f); window.removeEventListener("lens-route", f); };
  }, [upd]);
  const title = { dash: "Dashboard", quants: "Quants", build: r.from ? "Copy and edit" : "Create quant", result: "Result", portfolio: "Portfolio", opt: "Optimizer", pm: "Portfolio manager", brokers: "Brokers", live: "Live" }[r.page];
  const active = r.page === "dash" ? "/" : r.page === "pm" ? "/pm" : r.page === "brokers" ? "/brokers" : r.page === "live" ? "/live" : (r.market || navMkt) === "mcx" ? "/commodity" : "/quants";
  return (
    <div className={`shell ${mini ? "mini" : ""}`}>
      <aside className={`sn ${nav ? "open" : ""}`} aria-label="Main">
        <div className="sn-head"><Logo size={34}/><div className="sn-brand"><div className="brand-name">Hyperplane <b>LENS</b></div><div className="brand-by">by QuantFriday</div></div>
          <button type="button" className="sn-fold" id="nav-fold" onClick={() => setMini(!mini)} aria-label={mini ? "Open the side menu" : "Fold the side menu"} title={mini ? "Open the menu" : "Fold the menu"}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              {mini ? <path d="m9 6 6 6-6 6"/> : <path d="m15 6-6 6 6 6"/>}</svg></button></div>
        {NAV.filter(([p]) => p !== "/live" || me.live_on).map(([p, l, ic]) => <button key={p} type="button" className={`sn-it ${active === p ? "on" : ""}`} id={`nav-${l.toLowerCase()}`} title={mini ? l : undefined} onClick={() => go(p)}>{ic}<span>{l}</span></button>)}
        <div className="sn-foot">Backtests on minute data. Past results do not promise future returns.</div>
      </aside>
      <div className={`sn-scrim ${nav ? "on" : ""}`} onClick={() => setNav(false)}/>
      <div className="shell-main">
        <header className="top">
          <button type="button" className="sn-burger" onClick={() => setNav(true)} aria-label="Open menu">☰</button>
          <h2 id="page-title">{title}</h2>
          {me.live_on && <FeedLight/>}
          <AccountMenu me={me} onOut={onOut} onAccount={() => setAcct(true)} dark={dark} setDark={setDark}/>
        </header>
        <main className="page" id="page">
          {r.page === "dash" && <Dashboard/>}
          {r.page === "quants" && <Quants market={r.market} key={r.market}/>}
          {r.page === "build" && <Builder from={r.from} market={r.market} key={`${r.from || "new"}-${r.market}`}/>}
          {r.page === "result" && <Result quant={r.quant} run={r.run} me={me} key={`${r.quant}-${r.run}`}/>}
          {r.page === "portfolio" && <Portfolio ids={r.ids} key={r.ids.join(",")}/>}
          {r.page === "pm" && <PortfolioManager id={r.id} key={r.id || "list"}/>}
          {r.page === "brokers" && <Brokers/>}
          {r.page === "live" && (me.live_on ? <LivePage id={r.id} tab={r.tab} key={`${r.id}-${r.tab}`}/> : <p className="muted" id="live-off">Lens Live is not switched on for your account.</p>)}
          {r.page === "opt" && <Optimise id={r.quant} job={r.job} from={r.from} corr={r.corr} adj={r.adj} key={r.quant}/>}
        </main>
      </div>
      {upd && <div className="upd-bar" id="upd-bar" role="status"><span>Lens has been updated.</span>
        <button type="button" className="primary sm" id="upd-reload" onClick={() => window.location.reload()}>Reload</button></div>}
      {acct && <AccountModal me={me} onClose={() => setAcct(false)} onSaved={reload}/>}
    </div>);
}
