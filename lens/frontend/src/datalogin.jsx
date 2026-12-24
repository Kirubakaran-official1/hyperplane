// Data login (owner 2026-12-24: "the data login in the Lens app itself — keep it in both places, admin and Lens … Fyers and Dhan, with the data of
// the admin … only the admin sees it in the side nav; I can give it to others … I can't sign in to Fyers on my phone — Hyperplane's admin is for
// the web"). The SAME connection as Hyperplane ⚙ Admin → Lens admin → Fyers login / Dhan login (Lens's fyers_settings / dhan_settings): signing
// in at either place connects both. Permission "Open Data login" (owner-level, Lens admin → Access manager). Laid out for a phone first.
import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";

const fmtDT = v => (v ? new Date(v).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "—");
const n0 = v => Number(v || 0).toLocaleString("en-IN");
const MODES = [["auto", "Automatic"], ["manual", "Manual"], ["paused", "Paused"]];
const MODE_TXT = { auto: "Lens signs in by itself every day.", manual: "You sign in yourself every day.", paused: "Nothing is renewed and nothing warns you — for a month without the subscription." };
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

export function DataLogin() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [tab, setTab] = useState(() => { try { return localStorage.getItem("lens-dl-tab") || "fyers"; } catch { return "fyers"; } });
  const load = () => api("/api/datalogin").then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  useEffect(() => {                                              // back from the Fyers tab / app: show the new state at once
    const back = () => { if (document.visibilityState === "visible") load(); };
    window.addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    const t = setInterval(load, 30000);
    return () => { window.removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); clearInterval(t); };
  }, []);
  const pick = t => { setTab(t); try { localStorage.setItem("lens-dl-tab", t); } catch { /* storage blocked */ } };
  if (!d) return err ? <div className="err-box" id="dl-err">{err}</div> : <p className="muted">Loading…</p>;
  const fs = d.fyers.settings, dh = d.dhan;
  const dhOk = dh.client_id && dh.set.access_token && dh.check_ok && !dh.check_note;
  return (<div className="dl" id="dl">
    <p className="note" id="dl-how">The market-data sign-in for the whole of Lens — every backtest download and every live price uses it. It is the same connection as
      Hyperplane's Lens admin: signing in here or there connects both.</p>
    <div className="seg dl-tabs" role="tablist" id="dl-tabs">
      {[["fyers", "Fyers", fs.connected], ["dhan", "Dhan", dhOk]].map(([k, l, ok]) => <button key={k} type="button" role="tab" aria-selected={tab === k} id={`dl-tab-${k}`}
        className={tab === k ? "on" : ""} onClick={() => pick(k)}><i className={`dl-dot ${ok ? "on" : "off"}`}/>{l}</button>)}</div>
    {err && <div className="err-box">{err}</div>}
    {tab === "fyers" ? <FyersLogin v={d.fyers} onView={v => setD(x => ({ ...x, fyers: v }))} reload={load}/> : <DhanLogin d={dh} onView={v => setD(x => ({ ...x, dhan: v }))}/>}
  </div>);
}

function FyersLogin({ v, onView, reload }) {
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
      ["Sign-in ends", s.connected ? "06:30 tomorrow" : "—", (s.mode || "auto") === "auto" ? (s.pin_set && s.refresh_set ? "Lens signs in by itself after 06:30" : "Automatic needs the PIN + one Connect") : s.mode === "manual" ? "you sign in each day" : "paused"],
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
        <Seg id="dl-fy-mode" mode={s.mode} busy={busy} onPick={m => post("settings", { mode: m }, "Saved")}/>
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

function DhanLogin({ d, onView }) {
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
      ["Sign-in ends", d.token_exp ? fmtDT(d.token_exp) : "—", mode === "auto" ? "renewed by Lens" : mode === "manual" ? "you paste a new one" : "paused"],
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
        <Seg id="dl-dh-mode" mode={mode} busy={busy} onPick={m => post("settings", { mode: m }, "Saved")}/>
        <p className="muted dl-p">{MODE_TXT[mode]}{mode === "auto" && " Lens renews Dhan's 24-hour token about 3 hours before it ends — you paste a token only once."}</p>
        <p className="muted dl-p" id="dl-dh-renew"><b>Last renewal:</b> {d.renew_note || "not yet"}{d.renew_at ? ` · ${fmtDT(d.renew_at)}` : ""}</p>
      </div>
    </div>
  </>);
}
