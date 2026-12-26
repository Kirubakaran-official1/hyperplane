// Sign in — the same layout as Hyperplane's sign-in (hero on the left, the form card on the right), Lens's words. Owner 2026-12-15: "only a
// login page, no sign-up" — the people are added by the administrator in lens/.env. Two steps: email + password, then the 6-digit code from
// the authenticator app (/api/login → a short-lived ticket → /api/login/code). "Keep me signed in" = 30 days on this device (on by default
// inside the installed phone app).
import React, { useState } from "react";
import { api, Brand, PwBox } from "./ui.jsx";

function Hero() {
  const feats = [
    ["Test before you trade", "Run an idea over years of real market minutes and see how it would really have done."],
    ["Futures and options included", "Index futures and option chains, minute by minute, not just closing prices."],
    ["Honest results", "Every result shows its losing streaks and worst drops next to the gains."],
  ];
  return (
    <div className="hero">
      <div className="hero-grid"/>
      <Brand/>
      <div className="hero-k">Back-testing lab for Indian markets</div>
      <h2 className="hero-h">Test the idea<br/><span>before you risk the money.</span></h2>
      <p className="hero-p">Lens replays the market minute by minute, so you can see how a trading idea would have done on NIFTY, BANKNIFTY
        and SENSEX, before a single rupee goes in.</p>
      <ul className="feats">{feats.map(([h, t]) => <li key={h}><span className="tick">✓</span><div><b>{h}</b><span>{t}</span></div></li>)}</ul>
    </div>);
}

const INSTALLED = () => { try { return window.matchMedia("(display-mode: standalone)").matches || window.matchMedia("(display-mode: fullscreen)").matches; } catch { return false; } };

export function AuthScreen({ onIn, notice = "" }) {
  const [f, setF] = useState({ email: "", password: "", code: "" }), [remember, setRemember] = useState(INSTALLED());
  const [ticket, setTicket] = useState(null);
  const [msg, setMsg] = useState(notice), [busy, setBusy] = useState(false);
  const set = k => e => setF(p => ({ ...p, [k]: k === "code" ? e.target.value.replace(/\D/g, "").slice(0, 6) : e.target.value }));
  const sendCode = async code => {
    setBusy(true); setMsg("");
    try { await api("/api/login/code", { method: "POST", json: { ticket, code, remember } }); onIn(); }
    catch (x) { setMsg(x.message); setF(p => ({ ...p, code: "" })); if (/password again|too long/i.test(x.message || "")) setTicket(null); }
    finally { setBusy(false); }
  };
  const submit = async e => {
    e.preventDefault(); setMsg("");
    if (ticket) { if (f.code.length === 6) sendCode(f.code); return; }
    setBusy(true);
    try {
      const r = await api("/api/login", { method: "POST", json: { email: f.email.trim().toLowerCase(), password: f.password, remember } });
      if (r.code) { setTicket(r.ticket); setF(p => ({ ...p, password: "", code: "" })); } else onIn();
    } catch (x) { setMsg(x.message); } finally { setBusy(false); }
  };
  const onCode = e => { const v = e.target.value.replace(/\D/g, "").slice(0, 6); setF(p => ({ ...p, code: v })); if (v.length === 6 && !busy) sendCode(v); };
  return (
    <div className="auth-page">
      <Hero/>
      <div className="auth-side">
        <form className="auth" onSubmit={submit} noValidate id={ticket ? "auth-code" : "auth-login"}>
          <h1>{ticket ? "Enter your code" : "Welcome back"}</h1>
          <p className="muted">{ticket ? "Open your authenticator app (Google or Microsoft Authenticator) and enter the 6-digit code for Lens."
            : "Sign in to Hyperplane LENS."}</p>
          {!ticket ? <>
            <label className="field" htmlFor="f-email"><span>Email</span><input id="f-email" type="email" value={f.email} onChange={set("email")} maxLength={254} autoComplete="username" autoFocus/></label>
            <label className="field" htmlFor="f-password"><span>Password</span><PwBox id="f-password" value={f.password} onChange={set("password")} autoComplete="current-password"/></label>
          </> : <label className="field" htmlFor="f-code"><span>6-digit code</span>
            <input id="f-code" className="code-in" inputMode="numeric" autoComplete="one-time-code" value={f.code} onChange={onCode} maxLength={6} autoFocus disabled={busy}/></label>}
          <label className="remember" htmlFor="f-remember"><input id="f-remember" type="checkbox" checked={remember} onChange={e => setRemember(e.target.checked)}/>
            <span>Keep me signed in on this device for 30 days</span></label>
          {msg && <div className="err" role="alert" id="auth-err">{msg}</div>}
          <button className="primary" disabled={busy || (ticket && f.code.length !== 6)} id="auth-go">{busy ? "Please wait…" : ticket ? "Sign in" : "Continue"}</button>
          {ticket && <p className="fine" id="auth-lost">Lost your authenticator? On a device that is still signed in, open Account → Change
            authenticator. Otherwise ask your Lens administrator for a new key.</p>}
          {ticket && <div className="switch"><a href="#" id="auth-back" onClick={e => { e.preventDefault(); setTicket(null); setMsg(""); }}>Use another account</a></div>}
        </form>
        <p className="fine center">Accounts are created by your Lens administrator — there is no sign-up. Hyperplane LENS is a research tool by
          QuantFriday; a Hyperplane account does not sign in here.</p>
      </div>
    </div>);
}
