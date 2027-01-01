// Data login (owner 2026-12-24: "the data login in the Lens app itself — keep it in both places, admin and Lens … Fyers and Dhan, with the data of
// the admin … only the admin sees it in the side nav; I can give it to others … I can't sign in to Fyers on my phone — Hyperplane's admin is for
// the web"). The SAME connection as Hyperplane ⚙ Admin → Lens admin → Fyers login / Dhan login (Lens's fyers_settings / dhan_settings): signing
// in at either place connects both. Permission "Open Data login" (owner-level, Lens admin → Access manager). Laid out for a phone first.
// 2027-01-01: three vendors (Upstox the third, free) and "the switch for every data vendor in the Data login page": off = no live prices, no renewals,
// no reminders; the sign-in and what is stored stay. The server hands the main place over and asks back when Lens would have no live prices (409 confirm).
import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";

const fmtDT = v => (v ? new Date(v).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "—");
const n0 = v => Number(v || 0).toLocaleString("en-IN");
const fmtDay = v => (v ? new Date(v).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—");
const MODES = [["auto", "Automatic"], ["manual", "Manual"]];               // (on / off is the vendor's own switch at the top)
const MODE_TXT = { auto: "Lens signs in by itself every day.", manual: "You sign in yourself every day." };
const WHAT = { fyers: "Live prices and the full history", dhan: "Live prices and recent history", upstox: "Live prices, free with an account", delta: "Crypto, US stocks, metals and oil" };
const DHAN_KEYS = [["access_token", "Access token", true, "From web.dhan.co → My profile → DhanHQ Trading APIs → Generate access token (valid 24 hours)."],
  ["api_key", "API key", false, "Only for the automatic renewal of the token."], ["api_secret", "API secret", false, "With the API key."]];

function Seg({ id, mode, busy, onPick }) {
  return <span className="seg dl-seg" id={id} role="radiogroup">{MODES.map(([k, l]) =>
    <button key={k} type="button" role="radio" aria-checked={(mode || "auto") === k} data-mode={k} className={(mode || "auto") === k ? "on" : ""} disabled={busy}
      onClick={() => onPick(k)}>{l}</button>)}</span>;
}
function Tiles({ id, tiles }) {
  return <div className="dl-tiles" id={id}>{tiles.map(([k, v, sub, cls]) => <div key={k} className={cls || ""}><span>{k}</span><b>{v}</b><small>{sub}</small></div>)}</div>;
}

function Ask({ q, busy, onNo, onYes }) {
  return <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onNo()}><div className="modal dl-ask" id="dl-ask" role="alertdialog" aria-modal="true" aria-label={q.title}>
    <div className="modal-h"><h3>{q.title}</h3></div>
    <div className="modal-b"><p className="dl-p">{q.text}</p></div>
    <div className="modal-f"><button type="button" className="ghost" id="dl-ask-no" autoFocus onClick={onNo}>Cancel</button>
      <button type="button" className="primary" id="dl-ask-yes" disabled={busy} onClick={onYes}>{q.yes}</button></div></div></div>;
}

// Delta Exchange: another market, so never the main or a backup of the others; its prices need no sign-in
function DeltaCard({ d, open, busy, onOpen, onSwitch }) {
  const on = d.settings.on, bad = d.settings.checked.prices_ok === false, cls = !on ? "is-idle" : bad ? "is-bad" : "is-ok";
  return <div className={`dl-v ${open ? "on" : ""} ${on ? "" : "off"}`} id="dl-v-delta" data-on={String(on)}>
    <button type="button" className="dl-v-b" role="tab" aria-selected={open} id="dl-tab-delta" onClick={onOpen}>
      <span className="dl-v-n"><b>Delta Exchange</b></span><small>{WHAT.delta}</small>
      <span className={`dl-v-s ${cls}`}><i className={`dl-dot ${cls}`}/>{!on ? "Off" : bad ? "Not answering" : "No sign-in needed"}</span></button>
    <div className="dl-v-a"><button type="button" className="dl-sw" role="switch" aria-checked={on} aria-label="Delta Exchange on or off" id="dl-sw-delta" disabled={busy} onClick={onSwitch}><i/></button></div></div>;
}
function DeltaLogin({ d, onView }) {
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState(null);
  const s = d.settings, c = s.checked, k = c.key || {};
  const check = async () => { setBusy(true); setMsg(null); try { onView(await api("/api/datalogin/delta/check", { method: "POST", json: {} })); setMsg({ ok: true, t: "Checked with Delta Exchange" }); } catch (e) { setMsg({ ok: false, t: e.message }); } finally { setBusy(false); } };
  return (<>
    <Tiles id="dl-dx-tiles" tiles={[
      ["Prices", c.prices ? (c.prices_ok ? "Working" : "Not working") : "Not checked", c.prices_ok === false ? c.prices : "no sign-in needed", c.prices_ok === false ? "bad" : c.prices_ok ? "ok" : ""],
      ["Your key", !s.key_set ? "Not set" : k.ok ? "Working" : k.ok === false ? "Refused here" : "Not checked", k.ok ? `free money ₹${n0(k.wallet)}` : s.checked_at ? `checked ${fmtDT(s.checked_at)}` : "needed only to trade", k.ok ? "ok" : k.ok === false ? "bad" : ""],
      ["Stored", `${d.stored} of ${d.scripts}`, "scripts with past data"], ["Up to", d.upto ? fmtDay(d.upto) : "—", s.daily_on ? "updated every evening" : "evening update is off"]]}/>
    {msg && <div className={msg.ok ? "dl-ok" : "err-box"} id="dl-dx-msg" role="status">{msg.t}</div>}
    {s.key_set && k.ok === false && <div className="err-box" id="dl-dx-note">{k.note}</div>}
    <div className="dl-grid">
      <div className="card c-pad"><h3>Check</h3><p className="muted dl-p">Asks Delta Exchange for a price and checks the saved key. Nothing is ordered.</p>
        <div className="dl-row"><button type="button" className="primary" id="dl-dx-check" disabled={busy} onClick={check}>{busy ? "Checking…" : "Check with Delta Exchange"}</button></div></div>
      <div className="card c-pad"><h3>Trading</h3><p className="muted dl-p">A Delta Exchange key works until you delete it, so there is no daily sign-in. Add your key on the Brokers page to trade with it.</p>
        <div className="dl-row"><a className="ghost" href="/brokers" id="dl-dx-brokers">Open Brokers</a></div></div>
      <div className="card c-pad"><h3>Past data</h3><p className="muted dl-p">{d.job ? `Loading now: ${(d.job.progress || {}).step || d.job.message || "starting"}` : d.stored ? `${d.stored} scripts are ready for backtests.` : "Nothing is stored yet. An admin loads it in Hyperplane, Lens admin, Delta Exchange."}</p></div>
    </div></>);
}

// one card a vendor: what it is now, its switch, main or backup; a click opens its sign-in below
function VendorCard({ v, open, busy, onOpen, onSwitch, onMain }) {
  const [cls, txt] = !v.set_up ? ["is-idle", "Not set up"] : !v.on ? ["is-idle", v.signed_in ? "Off · still signed in" : "Off"] : v.signed_in ? ["is-ok", "Signed in"] : ["is-bad", "Sign-in needed"];
  return <div className={`dl-v ${open ? "on" : ""} ${v.on ? "" : "off"}`} id={`dl-v-${v.key}`} data-on={String(v.on)} data-main={String(v.main)}>
    <button type="button" className="dl-v-b" role="tab" aria-selected={open} id={`dl-tab-${v.key}`} onClick={onOpen}>
      <span className="dl-v-n"><b>{v.name}</b>{v.on && v.signed_in && <em className={v.main ? "main" : ""}>{v.main ? "Main" : "Backup"}</em>}</span>
      <small>{WHAT[v.key]}</small>
      <span className={`dl-v-s ${cls}`}><i className={`dl-dot ${cls}`}/>{txt}{v.on && v.until ? ` · until ${v.key === "upstox" && new Date(v.until) - Date.now() > 2 * 864e5 ? fmtDay(v.until) : fmtDT(v.until)}` : ""}</span>
    </button>
    <div className="dl-v-a">
      <button type="button" className="dl-sw" role="switch" aria-checked={v.on} aria-label={`${v.name} on or off`} id={`dl-sw-${v.key}`} disabled={busy || !v.set_up}
        title={v.set_up ? "" : `Set up ${v.name} below first`} onClick={onSwitch}><i/></button>
      {v.on && v.signed_in && !v.main && <button type="button" className="ghost sm" id={`dl-main-${v.key}`} disabled={busy} onClick={onMain}>Make main</button>}
    </div></div>;
}

export function DataLogin() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [tab, setTab] = useState(() => { try { return localStorage.getItem("lens-dl-tab") || "fyers"; } catch { return "fyers"; } });
  const [busy, setBusy] = useState(false), [said, setSaid] = useState(null), [ask, setAsk] = useState(null);
  const load = () => api("/api/datalogin").then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  useEffect(() => {                                              // back from the vendor's tab / app: show the new state at once
    const back = () => { if (document.visibilityState === "visible") load(); };
    window.addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    const t = setInterval(load, 30000);
    return () => { window.removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); clearInterval(t); };
  }, []);
  const pick = t => { setTab(t); try { localStorage.setItem("lens-dl-tab", t); } catch { /* storage blocked */ } };
  if (!d) return err ? <div className="err-box" id="dl-err">{err}</div> : <p className="muted">Loading…</p>;
  const vs = d.vendors, at = tab === "delta" || vs.some(v => v.key === tab) ? tab : "fyers", cur = vs.find(v => v.key === at), main = vs.find(v => v.main);
  const send = async (v, json) => {
    setBusy(true); setSaid(null); setAsk(null);
    try { const r = await api(`/api/datalogin/vendor/${v.key}`, { method: "POST", json }); setSaid({ ok: true, t: r.said }); await load(); }
    catch (e) {
      if (e.status === 409 && e.data && e.data.code === "confirm")
        setAsk({ title: `Switch ${v.name} off?`, text: e.message, yes: `Switch ${v.name} off`, go: () => send(v, { ...json, sure: true }) });
      else setSaid({ ok: false, t: e.message });
    } finally { setBusy(false); }
  };
  const flip = v => {
    const next = v.on && v.main && vs.find(x => x !== v && x.on && x.signed_in);
    if (next) setAsk({ title: `Switch ${v.name} off?`, text: `${v.name} is the main vendor. ${next.name} takes its place from the next minute, for every live quant.`, yes: `Switch ${v.name} off`,
      go: () => send(v, { on: false }) });
    else send(v, { on: !v.on });
  };
  const toMain = v => setAsk({ title: `Use ${v.name}'s prices?`, yes: `Make ${v.name} the main vendor`, go: () => send(v, { main: true }),
    text: `From the next minute every live quant uses ${v.name}'s prices.${main && main.on && main.signed_in ? ` ${main.name} stays as the backup and takes over when ${v.name} goes quiet.` : ""}` });
  const up = (k, v) => { setD(x => ({ ...x, [k]: v })); load(); };   // (a sign-in also changes its card)
  return (<div className="dl" id="dl">
    <p className="note" id="dl-how">The market-data sign-in for the whole of Lens. The main vendor's prices are used; the others take over by themselves when it goes quiet.
      Switched off, a vendor gives no live prices and sends no reminders. Its sign-in and everything already stored stay.</p>
    <div className="dl-vs" role="tablist" id="dl-tabs">{vs.map(v => <VendorCard key={v.key} v={v} open={at === v.key} busy={busy} onOpen={() => pick(v.key)} onSwitch={() => flip(v)} onMain={() => toMain(v)}/>)}
      <DeltaCard d={d.delta} open={at === "delta"} busy={busy} onOpen={() => pick("delta")} onSwitch={async () => {
        setBusy(true); setSaid(null); const on = d.delta.settings.on;
        try { up("delta", await api("/api/datalogin/delta/settings", { method: "POST", json: { on: !on } })); setSaid({ ok: true, t: `Delta Exchange is switched ${on ? "off" : "on"}` }); } catch (e) { setSaid({ ok: false, t: e.message }); } finally { setBusy(false); } }}/></div>
    {said && <div className={said.ok ? "dl-ok" : "err-box"} id="dl-said" role="status">{said.t}</div>}
    {err && <div className="err-box">{err}</div>}
    {at === "delta" ? <DeltaLogin d={d.delta} onView={v => up("delta", v)}/> : at === "fyers" ? <FyersLogin v={d.fyers} on={cur.on} onView={v => up("fyers", v)} reload={load}/>
      : at === "dhan" ? <DhanLogin d={d.dhan} on={cur.on} onView={v => up("dhan", v)}/> : <UpstoxLogin d={d.upstox} on={cur.on} onView={v => up("upstox", v)} setAsk={setAsk}/>}
    {ask && <Ask q={ask} busy={busy} onNo={() => setAsk(null)} onYes={() => { const go = ask.go; setAsk(null); go(); }}/>}
  </div>);
}

function FyersLogin({ v, on, onView, reload }) {
  const s = v.settings, u = v.usage || {};
  const [form, setForm] = useState({ app_id: s.app_id || "", secret: "", redirect_uri: s.redirect_uri || v.fyers_page, plan: s.plan });
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState(null), [link, setLink] = useState(""), [chk, setChk] = useState(null), [wait, setWait] = useState(null), [pin, setPin] = useState("");
  const post = async (path, json, ok) => {
    setBusy(true); setMsg(null);
    try { const r = await api(`/api/datalogin/fyers/${path}`, { method: "POST", json }); if (r && r.settings) onView(r); if (ok) setMsg({ ok: true, t: ok }); return r; }
    catch (e) { setMsg({ ok: false, t: e.message }); return null; } finally { setBusy(false); }
  };
  const check = async () => { setChk({ busy: true }); const r = await post("check", {}); setChk(r ? r.check : null); };
  useEffect(() => {                                              // after Connect: watch for the new sign-in (the callback address finishes it by itself)
    if (!wait) return;
    const t = setInterval(() => { if (Date.now() > wait.until) setWait(null); else reload(); }, 3000);
    return () => clearInterval(t);
  }, [wait]);
  useEffect(() => { if (wait && s.connected && s.token_at && s.token_at !== wait.from) { setWait(null); setMsg({ ok: true, t: "Fyers connected" }); check(); } }, [s.token_at, wait]);
  const fyPage = s.redirect_uri === v.fyers_page;
  const paste = async () => { try { const t = await navigator.clipboard.readText(); if (t) setLink(t.trim()); } catch { setMsg({ ok: false, t: "The phone did not allow reading the clipboard — long-press the box and paste" }); } };
  const left = s.refresh_left;
  return (<>
    <Tiles id="dl-fy-tiles" tiles={[
      ["Connection", s.connected ? "Working" : s.token_bad ? "Sign-in expired" : "Not connected", s.profile || "Connect below", s.connected ? "ok" : "bad"],
      ["Sign-in ends", s.connected ? "06:30 tomorrow" : "—", (s.mode || "auto") === "auto" ? (s.pin_set && s.refresh_set ? "Lens signs in by itself after 06:30" : "Automatic needs the PIN + one Connect") : s.mode === "manual" ? "you sign in each day" : "switched off"],
      ["Plan", s.plan === "prime" ? "Prime" : "Standard", s.plan === "prime" ? "minute history from Jul 2017" : "minute history: last 1 year"],
      ["Requests today", n0(u.calls), `of ${n0(u.cap_day)} · ${v.limits.per_sec} a second`]]}/>
    {msg && <div className={msg.ok ? "dl-ok" : "err-box"} id="dl-msg" role="status">{msg.t}</div>}
    <div className="dl-grid">
      <div className="card c-pad" id="dl-fy-conn"><h3>Connection</h3>
        <div className="dl-row"><span className={`chip ${s.connected ? "dl-on" : "dl-off"}`} id="dl-fy-state">{s.connected ? `Connected${s.profile ? ` · ${s.profile}` : ""}` : s.token_bad ? "Sign-in expired" : "Not connected"}</span>
          {s.token_at && <small className="muted">signed in {fmtDT(s.token_at)}</small>}</div>
        <p className="muted dl-p">Fyers' sign-in lasts one day (until 6:30 am).</p>
        {s.token_bad && <div className="err-box">Fyers refused the last sign-in: {s.token_bad}</div>}
        <div className="dl-row">
          <button type="button" className="primary" id="dl-fy-connect" disabled={busy || !s.app_id || !s.secret_set} onClick={async () => {
            const w = window.open("", "_blank");                      // opened at the click: a phone blocks a tab opened after a wait
            const r = await post("connect", {});
            if (r && r.url) { setChk(null); setWait({ from: s.token_at || null, until: Date.now() + 600000 }); if (w) w.location = r.url; else window.location.href = r.url; }
            else if (w) w.close();
          }}>{s.connected ? "Reconnect Fyers" : "Connect Fyers"}</button>
          {s.connected && <button type="button" className="ghost" id="dl-fy-check" disabled={busy || (chk && chk.busy)} onClick={check}>{chk && chk.busy ? "Checking…" : "Check connection"}</button>}
          {s.connected && <button type="button" className="ghost" id="dl-fy-disc" disabled={busy} onClick={() => { if (window.confirm("Disconnect Fyers for the whole of Lens? Downloads and live prices stop until someone connects again.")) post("disconnect", {}, "Disconnected"); }}>Disconnect</button>}
        </div>
        {(!s.app_id || !s.secret_set) && <p className="muted dl-p">Save the Fyers app below first.</p>}
        {wait && <div className="note" id="dl-fy-wait">Waiting for the Fyers sign-in in the other tab… this page updates by itself. <button type="button" className="lnk" onClick={() => setWait(null)}>Stop waiting</button></div>}
        {chk && !chk.busy && <div className={chk.ok ? "dl-ok" : "err-box"} id="dl-fy-check-res">{chk.ok ? "✓ " : "✗ "}{chk.message}</div>}
        {fyPage ? <>
          <ol className="dl-steps">
            <li><b>Connect Fyers</b> opens Fyers in a new tab: sign in there.</li>
            <li>Fyers then shows its own page. Copy the <b>whole address</b> from that tab's address bar.</li>
            <li>Come back here, paste it and press <b>Finish connecting</b> (within 10 minutes).</li></ol>
          <label className="dl-f"><span>Address from Fyers' page</span>
            <input id="dl-fy-link" value={link} onChange={e => setLink(e.target.value)} placeholder="https://trade.fyers.in/api-login/redirect-uri/index.html?s=ok&code=200&auth_code=…" autoComplete="off" inputMode="url"/></label>
          <div className="dl-row">
            {navigator.clipboard && navigator.clipboard.readText && <button type="button" className="ghost" id="dl-fy-paste" onClick={paste}>Paste from clipboard</button>}
            <button type="button" className="primary" id="dl-fy-finish" disabled={busy || !link.trim()} onClick={async () => { if (await post("code", { link: link.trim() }, "Fyers connected")) { setLink(""); check(); } }}>Finish connecting</button></div>
        </> : <p className="muted dl-p">After you sign in on Fyers it returns to Lens by itself; close that tab — this page turns Connected by itself.</p>}
      </div>
      <div className="card c-pad" id="dl-fy-auto"><h3>Daily sign-in</h3>
        {!on && <p className="muted dl-p" id="dl-fy-isoff">Fyers is switched off. Switch it on at the top to choose how it signs in.</p>}
        {on && <Seg id="dl-fy-mode" mode={s.mode} busy={busy} onPick={m => post("settings", { mode: m }, "Saved")}/>}
        <p className="muted dl-p">{MODE_TXT[s.mode || "auto"]}{(s.mode || "auto") === "auto" && " After 6:30 am it uses the 15-day sign-in from your last Connect and your Fyers PIN — then once every 15 days you click Connect."}</p>
        {(s.mode || "auto") === "auto" && <>
          <label className="dl-f"><span>Fyers PIN {s.pin_set && <span className="chip dl-on">saved</span>}</span>
            <input id="dl-fy-pin" type="password" inputMode="numeric" maxLength={6} value={pin} onChange={e => setPin(e.target.value.replace(/\D/g, ""))} autoComplete="new-password"
              placeholder={s.pin_set ? "Saved — type a new one to replace it" : "The PIN you sign in to Fyers with"}/></label>
          <div className="dl-row"><button type="button" className="primary" id="dl-fy-pin-save" disabled={busy || pin.length < 4} onClick={async () => { if (await post("settings", { pin }, "PIN saved")) setPin(""); }}>Save PIN</button>
            {s.pin_set && <button type="button" className="ghost" onClick={() => post("settings", { clear_pin: true }, "PIN removed")}>Remove PIN</button>}</div>
          <dl className="dl-kv"><dt>15-day sign-in</dt><dd>{!s.refresh_set ? "Not yet — click Connect once" : left > 0 ? `${Math.floor(left)} day${Math.floor(left) === 1 ? "" : "s"} left` : "Ended — click Connect once"}</dd>
            <dt>Last automatic sign-in</dt><dd>{s.auto_note || "—"}{s.auto_at ? ` · ${fmtDT(s.auto_at)}` : ""}</dd></dl>
          {left != null && left <= 2 && <div className="err-box" id="dl-fy-auto-warn">The 15-day sign-in ends {left > 0 ? "soon" : "now"} — click Connect Fyers once to start the next 15 days.</div>}</>}
      </div>
      <div className="card c-pad" id="dl-fy-app"><h3>Fyers app</h3>
        <p className="muted dl-p">From your Fyers API dashboard (myapi.fyers.in). The redirect address must be exactly the app's Redirect URL. Only the app's creator can sign in with it.</p>
        <label className="dl-f"><span>App ID</span><input id="dl-fy-appid" value={form.app_id} onChange={e => setForm({ ...form, app_id: e.target.value.trim() })} placeholder="e.g. XB12345-100" autoComplete="off"/></label>
        <label className="dl-f"><span>App secret {s.secret_set && <span className="chip dl-on">saved</span>}</span><input id="dl-fy-secret" type="password" value={form.secret}
          onChange={e => setForm({ ...form, secret: e.target.value })} placeholder={s.secret_set ? "Leave empty to keep the saved one" : "Paste the secret"} autoComplete="new-password"/></label>
        <label className="dl-f"><span>Redirect address</span><input id="dl-fy-redirect" value={form.redirect_uri} onChange={e => setForm({ ...form, redirect_uri: e.target.value.trim() })} inputMode="url"/></label>
        <label className="dl-f"><span>Plan</span><select id="dl-fy-plan" value={form.plan} onChange={e => setForm({ ...form, plan: e.target.value })}>
          <option value="standard">Standard (free) · minute history: last 1 year</option><option value="prime">Prime · minute history from Jul 2017</option></select></label>
        <div className="dl-row"><button type="button" className="primary" id="dl-fy-save" disabled={busy || !form.app_id} onClick={async () => {
          const r = await post("settings", { app_id: form.app_id, redirect_uri: form.redirect_uri, plan: form.plan, ...(form.secret ? { secret: form.secret } : {}) }, "Saved");
          if (r) setForm(f => ({ ...f, secret: "" }));
        }}>Save</button></div>
      </div>
    </div>
  </>);
}

function DhanLogin({ d, on, onView }) {
  const [f, setF] = useState({ client_id: d.client_id || "", access_token: "", api_key: "", api_secret: "" }), [busy, setBusy] = useState(false), [msg, setMsg] = useState(null);
  const post = async (path, json, ok) => {
    setBusy(true); setMsg(null);
    try { const r = await api(`/api/datalogin/dhan/${path}`, { method: "POST", json }); onView(r); if (ok) setMsg({ ok: true, t: ok }); return r; }
    catch (e) { setMsg({ ok: false, t: e.message }); return null; } finally { setBusy(false); }
  };
  const p = d.profile || {}, saved = d.client_id && d.set.access_token, mode = d.mode || "auto";
  const ok = saved && d.check_ok && !d.check_note;
  const stateTxt = !saved ? "Not set up" : d.check_ok == null ? "Saved · not checked" : ok ? "Working" : d.check_ok ? "Signed in · see the note" : "Not working";
  return (<>
    <Tiles id="dl-dh-tiles" tiles={[
      ["Connection", stateTxt, (d.client_id ? `Client ${d.client_id}` : "Add the account") + (d.checked_at ? ` · checked ${fmtDT(d.checked_at)}` : ""), ok ? "ok" : "bad"],
      ["Sign-in ends", d.token_exp ? fmtDT(d.token_exp) : "—", mode === "auto" ? "renewed by Lens" : mode === "manual" ? "you paste a new one" : "switched off"],
      ["Plan", p.dataPlan ? `Data API · ${p.dataPlan}` : "Data API", p.dataValidity ? `until ${String(p.dataValidity).slice(0, 10)}` : "₹499 a month"],
      ["Requests today", n0(d.used_today), `of ${n0(d.per_day)} · ${d.per_sec} a second`]]}/>
    {msg && <div className={msg.ok ? "dl-ok" : "err-box"} id="dl-dh-msg" role="status">{msg.t}</div>}
    {d.check_note && <div className="err-box" id="dl-dh-note">{d.check_note}</div>}
    <div className="dl-grid">
      <div className="card c-pad" id="dl-dh-conn"><h3>Connection</h3>
        <div className="dl-row"><span className={`chip ${ok ? "dl-on" : "dl-off"}`} id="dl-dh-state">{stateTxt}</span></div>
        <dl className="dl-kv"><dt>Token valid until</dt><dd>{p.tokenValidity || "—"}</dd><dt>Data API</dt><dd>{p.dataPlan || "—"}{p.dataValidity ? ` · until ${String(p.dataValidity).slice(0, 10)}` : ""}</dd>
          <dt>Segments</dt><dd>{p.activeSegment || "—"}</dd></dl>
        <div className="dl-row"><button type="button" className="primary" id="dl-dh-check" disabled={busy || !saved} onClick={() => post("check", {}, "Checked with Dhan")}>Check with Dhan</button></div>
      </div>
      <div className="card c-pad" id="dl-dh-acc"><h3>Dhan account</h3>
        <p className="muted dl-p">One account for the whole of Lens.</p>
        <label className="dl-f"><span>Client ID</span><input id="dl-dh-client" inputMode="numeric" value={f.client_id} onChange={e => setF({ ...f, client_id: e.target.value.replace(/\D/g, "") })} placeholder="e.g. 1100012345" autoComplete="off"/></label>
        {DHAN_KEYS.map(([k, l, req, help]) => <label key={k} className="dl-f"><span>{l}{!req && <em> (optional)</em>} {d.set[k] && <span className="chip dl-on">saved</span>}</span>
          <input id={`dl-dh-${k}`} type="password" value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} autoComplete="new-password"
            placeholder={d.set[k] ? "Saved — type a new value to replace it" : req ? "Paste the token" : "Optional"}/><small className="muted">{help}</small></label>)}
        <div className="dl-row">
          <button type="button" className="primary" id="dl-dh-save" disabled={busy || !f.client_id} onClick={async () => {
            const json = { client_id: f.client_id, ...Object.fromEntries(DHAN_KEYS.filter(([k]) => f[k].trim()).map(([k]) => [k, f[k].trim()])) };
            if (await post("settings", json, "Saved")) setF(x => ({ ...x, access_token: "", api_key: "", api_secret: "" }));
          }}>Save</button>
          {saved && <button type="button" className="ghost" id="dl-dh-remove" disabled={busy} onClick={() => {
            if (window.confirm("Remove the Dhan account from Lens? The saved token and keys are deleted.")) post("remove", {}, "Dhan removed").then(r => r && setF({ client_id: "", access_token: "", api_key: "", api_secret: "" }));
          }}>Remove Dhan</button>}
        </div>
      </div>
      <div className="card c-pad" id="dl-dh-auto"><h3>Daily sign-in</h3>
        {!on && <p className="muted dl-p" id="dl-dh-isoff">Dhan is switched off. Its account stays saved, and past data can still be loaded from it while the subscription runs.</p>}
        {on && <Seg id="dl-dh-mode" mode={mode} busy={busy} onPick={m => post("settings", { mode: m }, "Saved")}/>}
        <p className="muted dl-p">{MODE_TXT[mode]}{mode === "auto" && " Lens renews Dhan's 24-hour token about 3 hours before it ends — you paste a token only once."}</p>
        <p className="muted dl-p" id="dl-dh-renew"><b>Last renewal:</b> {d.renew_note || "not yet"}{d.renew_at ? ` · ${fmtDT(d.renew_at)}` : ""}</p>
      </div>
    </div>
  </>);
}

const UP_TOKENS = "https://account.upstox.com/developer/apps";
function UpstoxLogin({ d, on, onView, setAsk }) {
  const [tok, setTok] = useState(""), [link, setLink] = useState(""), [f, setF] = useState({ api_key: d.api_key || "", api_secret: "", redirect_uri: d.redirect_uri || "" });
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState(null), [daily, setDaily] = useState(d.using === "day");
  const post = async (path, json, ok) => {
    setBusy(true); setMsg(null);
    try { const r = await api(`/api/datalogin/upstox/${path}`, { method: "POST", json }); if (r && r.set) onView(r); if (ok) setMsg({ ok: true, t: ok }); return r; }
    catch (e) {
      if (e.status === 409 && path === "remove") setAsk({ title: "Remove Upstox?", text: e.message, yes: "Remove Upstox", go: () => post("remove", { sure: true }, "Upstox removed") });
      else setMsg({ ok: false, t: e.message });
      return null;
    } finally { setBusy(false); }
  };
  const signed = r => { if (r) setMsg(r.check_ok ? { ok: true, t: "Upstox is signed in and answers" } : { ok: false, t: r.check_note || "Saved, but Upstox did not answer as expected" }); return r; };
  const u = d.usage || {}, any = d.api_key || Object.values(d.set).some(Boolean), good = d.using && d.check_ok;
  const state = !d.using ? (any ? "Not signed in" : "Not set up") : d.check_ok == null ? "Saved · not checked" : d.check_ok ? "Working" : "Not working";
  const year = d.using === "year";
  return (<>
    <Tiles id="dl-up-tiles" tiles={[
      ["Connection", state, (d.profile && d.profile.name ? `${d.profile.name} · ` : "") + (d.checked_at ? `checked ${fmtDT(d.checked_at)}` : "Sign in below"), good ? "ok" : d.using && d.check_ok == null ? "" : "bad"],
      ["Sign-in ends", d.until ? (year ? fmtDay(d.until) : fmtDT(d.until)) : "—", year ? "the 1-year token" : d.using === "day" ? "sign in again each day" : "—"],
      ["Plan", "Free", "with an Upstox account"],
      ["Requests today", n0(u.calls), `${d.limits.per_min} a minute at most`]]}/>
    {msg && <div className={msg.ok ? "dl-ok" : "err-box"} id="dl-up-msg" role="status">{msg.t}</div>}
    {Object.entries(d.bad).map(([k, t]) => <div key={k} className="err-box" data-bad={k}>{t}</div>)}
    {d.check_note && !Object.values(d.bad).includes(d.check_note) && !(msg && msg.t === d.check_note) && <div className="err-box" id="dl-up-note">{d.check_note}</div>}
    <div className="dl-grid">
      <div className="card c-pad" id="dl-up-year"><h3>1-year sign-in <span className="chip dl-on">recommended</span></h3>
        <p className="muted dl-p">Do this once and Lens stays signed in for a year. The token can only read prices; it cannot place orders.</p>
        <ol className="dl-steps">
          <li>Open <a href={UP_TOKENS} target="_blank" rel="noreferrer">Upstox's developer page</a> and sign in.</li>
          <li>Go to the <b>Analytics</b> tab and press <b>Generate Token</b>.</li>
          <li>Copy the token, paste it here and press <b>Save and check</b>.</li></ol>
        <label className="dl-f"><span>1-year token {d.set.year_token && <span className="chip dl-on">saved</span>}</span>
          <input id="dl-up-token" type="password" value={tok} onChange={e => setTok(e.target.value)} autoComplete="new-password" placeholder={d.set.year_token ? "Saved — paste a new one to replace it" : "Paste the token"}/></label>
        <div className="dl-row"><button type="button" className="primary" id="dl-up-save" disabled={busy || !tok.trim()} onClick={async () => { if (signed(await post("token", { year_token: tok.trim() }))) setTok(""); }}>{busy ? "Checking…" : "Save and check"}</button>
          {d.set.year_token && <button type="button" className="ghost" id="dl-up-token-rm" disabled={busy} onClick={() => post("token-remove", {}, "1-year token removed")}>Remove token</button>}</div>
      </div>
      <div className="card c-pad" id="dl-up-conn"><h3>What works</h3>
        {(d.checks || []).length ? <ul className="dl-chk" id="dl-up-checks">{d.checks.map(([k, ok, t]) => { const opt = k === "Upstox Plus" && !ok;
          return <li key={k} className={ok ? "y" : opt ? "" : "n"}><i>{ok ? "✓" : opt ? "–" : "✗"}</i><span><b>{k}</b><small>{t}</small></span></li>; })}</ul>
          : <p className="muted dl-p">Lens asks Upstox for a price, the live feed and the minute history as soon as you sign in.</p>}
        <div className="dl-row"><button type="button" className="ghost" id="dl-up-check" disabled={busy || !d.using && !Object.keys(d.bad).length} onClick={async () => signed(await post("check", {}))}>{busy ? "Checking…" : "Check now"}</button>
          {any && <button type="button" className="ghost" id="dl-up-remove" disabled={busy} onClick={() => setAsk({ title: "Remove Upstox?", text: "The saved token and keys are deleted from Lens. To stop using Upstox for a while, switch it off instead.", yes: "Remove Upstox",
            go: () => post("remove", {}, "Upstox removed") })}>Remove Upstox</button>}</div>
        {d.using && !on && <p className="muted dl-p" id="dl-up-isoff">Upstox is switched off: its prices are not used. Switch it on at the top.</p>}
        <p className="muted dl-p">Upstox keeps the minutes of contracts that still trade. Contracts that have ended come from Fyers.</p>
      </div>
      <div className="card c-pad" id="dl-up-day"><h3>Daily sign-in</h3>
        <p className="muted dl-p">Only when the 1-year token does not work for live prices. It ends every night at 3:30 am.</p>
        {!daily ? <div className="dl-row"><button type="button" className="ghost" id="dl-up-day-open" onClick={() => setDaily(true)}>Use the daily sign-in</button></div> : <>
          <label className="dl-f"><span>API key</span><input id="dl-up-key" value={f.api_key} onChange={e => setF({ ...f, api_key: e.target.value.trim() })} placeholder="From your app on Upstox's developer page" autoComplete="off"/></label>
          <label className="dl-f"><span>API secret {d.set.api_secret && <span className="chip dl-on">saved</span>}</span><input id="dl-up-secret" type="password" value={f.api_secret} onChange={e => setF({ ...f, api_secret: e.target.value })}
            autoComplete="new-password" placeholder={d.set.api_secret ? "Leave empty to keep the saved one" : "Paste the secret"}/></label>
          <label className="dl-f"><span>Redirect address</span><input id="dl-up-redirect" value={f.redirect_uri} onChange={e => setF({ ...f, redirect_uri: e.target.value.trim() })} inputMode="url"/>
            <small className="muted">Exactly the same as the Redirect URL of your app on Upstox.</small></label>
          <div className="dl-row"><button type="button" className={d.set.api_secret ? "ghost" : "primary"} id="dl-up-app-save" disabled={busy || !f.api_key} onClick={async () => {
            if (await post("settings", { api_key: f.api_key, redirect_uri: f.redirect_uri || null, ...(f.api_secret ? { api_secret: f.api_secret } : {}) }, "Saved")) setF(x => ({ ...x, api_secret: "" })); }}>Save</button>
            <button type="button" className={d.set.api_secret ? "primary" : "ghost"} id="dl-up-connect" disabled={busy || !d.api_key || !d.set.api_secret} onClick={async () => {
              const w = window.open("", "_blank");                      // opened at the click: a phone blocks a tab opened after a wait
              setLink("");                                              // (an old address left in the box would join the new one)
              const r = await post("connect", {});
              if (r && r.url) { if (w) w.location = r.url; else window.location.href = r.url; } else if (w) w.close(); }}>Connect Upstox</button></div>
          <ol className="dl-steps"><li><b>Connect Upstox</b> opens Upstox in a new tab: sign in there.</li>
            <li>The tab then shows a page that does not load. That is normal: copy the <b>whole address</b> from its address bar.</li>
            <li>Paste it here and press <b>Finish</b> (within 10 minutes).</li></ol>
          <label className="dl-f"><span>Address from the Upstox tab</span><input id="dl-up-link" value={link} onChange={e => setLink(e.target.value)} autoComplete="off" inputMode="url" placeholder="https://127.0.0.1/upstox?code=…&state=…"/></label>
          <div className="dl-row"><button type="button" className="primary" id="dl-up-finish" disabled={busy || !link.trim()} onClick={async () => { if (signed(await post("link", { link: link.trim() }))) setLink(""); }}>Finish</button></div></>}
      </div>
    </div>
  </>);
}
