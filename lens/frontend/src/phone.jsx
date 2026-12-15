// Lens on the phone (owner 2026-12-15: "a mobile app for Lens exactly like Hyperplane's … the same notifications … the reminders").
// PhonePush — Account → Phone notifications: turn on / off on this phone (Web Push: Android Chrome / the installed app, iPhone once added to the
// Home Screen), a test, and which kinds of notice ring the phone. MobileAppPop — the account menu's "Mobile app": install it (Android: the
// browser's own install, iPhone: Share → Add to Home Screen). The server keeps each phone under its own person only.
import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./ui.jsx";

export const INSTALLED = () => { try { return matchMedia("(display-mode: standalone)").matches || matchMedia("(display-mode: fullscreen)").matches || navigator.standalone === true; } catch { return false; } };
const IOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const ANDROID = () => /Android/.test(navigator.userAgent);
const b64 = s => { const p = "=".repeat((4 - (s.length % 4)) % 4); const raw = atob((s + p).replace(/-/g, "+").replace(/_/g, "/")); return Uint8Array.from([...raw].map(ch => ch.charCodeAt(0))); };

// the browser's install offer (Android Chrome / Edge / desktop Chrome): kept from page load for the Install button
let installEvt = null;
if (typeof window !== "undefined") window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); installEvt = e; window.dispatchEvent(new Event("lens-installable")); });

async function reg() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return null;
  try { return await navigator.serviceWorker.ready; } catch { return null; }
}

export function PhonePush() {
  const [st, setSt] = useState("…"), [busy, setBusy] = useState(false), [msg, setMsg] = useState(""), [prefs, setPrefs] = useState(null);
  const check = async () => {
    if (IOS() && !INSTALLED()) return setSt("ios");
    if (!("Notification" in window) || !("serviceWorker" in navigator) || !("PushManager" in window)) return setSt("no");
    if (Notification.permission === "denied") return setSt("blocked");
    const r = await reg(); const sub = r && await r.pushManager.getSubscription();
    if (!sub) return setSt("off");
    try { const s = await api("/api/push/status", { method: "POST", json: { endpoint: sub.endpoint } }); setSt(s.this ? "on" : "off"); } catch { setSt("off"); }
  };
  useEffect(() => { check(); api("/api/inbox/prefs").then(p => setPrefs(p.phone)).catch(() => {}); }, []);
  const on = async () => {
    setBusy(true); setMsg("");
    try {
      if ((await Notification.requestPermission()) !== "granted") { setSt(Notification.permission === "denied" ? "blocked" : "off"); return; }
      const r = await reg(); if (!r) throw new Error("This browser cannot show Lens notifications");
      const { key } = await api("/api/push/key");
      const late = new Promise((_, no) => setTimeout(() => no(new Error("This phone's notification service did not answer — check the internet and try again")), 10000));
      const sub = (await r.pushManager.getSubscription()) || await Promise.race([r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(key) }), late]);
      const j = sub.toJSON();
      await api("/api/push/subscribe", { method: "POST", json: { endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth } });
      setSt("on"); setMsg("Notifications are on for this phone.");
    } catch (e) { setMsg(e.message || "Could not turn them on"); } finally { setBusy(false); }
  };
  const off = async () => {
    setBusy(true); setMsg("");
    try { const r = await reg(); const sub = r && await r.pushManager.getSubscription();
      if (sub) { await api("/api/push/off", { method: "POST", json: { endpoint: sub.endpoint } }); await sub.unsubscribe(); }
      setSt("off"); setMsg("Notifications are off for this phone."); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const test = async () => { setBusy(true); setMsg(""); try { await api("/api/push/test", { method: "POST" }); setMsg("Sent — it arrives in a few seconds (and it is in your Inbox)."); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); } };
  const flip = async (k, v) => { setPrefs(p => p.map(x => x.key === k ? { ...x, on: v } : x));
    await api("/api/inbox/prefs", { method: "POST", json: { phone: { [k]: v } } }).catch(() => {}); };
  const say = { "…": "Checking…", no: "This browser cannot show notifications. On a phone use Chrome (Android) or add Lens to the Home Screen (iPhone).",
    ios: "On iPhone, Lens must be on your Home Screen first: in Safari tap Share → Add to Home Screen, then open Lens from the Home Screen and turn this on there.",
    blocked: "Notifications are blocked for Lens. Allow them in the phone's settings (Android: tap the lock next to the address → Notifications; iPhone: Settings → Notifications → Lens), then come back.",
    off: "Get your trades, broker sign-in reminders and finished optimizations on this phone, even when Lens is closed.", on: "On for this phone." }[st];
  return (<div className="ph-push" id="ph-push">
    <h4 style={{ margin: "6px 0 0", fontSize: 14 }}>Phone notifications</h4>
    <p className="muted small" id="ph-state" data-state={st} style={{ margin: 0 }}>{say}</p>
    <div className="row" style={{ gap: 8 }}>
      {st === "off" && <button type="button" className="primary sm" id="ph-on" disabled={busy} onClick={on}>Turn on</button>}
      {st === "on" && <><button type="button" className="ghost sm" id="ph-test" disabled={busy} onClick={test}>Send a test</button>
        <button type="button" className="ghost sm" id="ph-off" disabled={busy} onClick={off}>Turn off</button></>}</div>
    {msg && <div className="ok" id="ph-msg">{msg}</div>}
    {prefs && <div className="ph-cats" id="ph-cats"><small className="muted">Ring the phone for:</small>{prefs.map(p =>
      <label key={p.key} className="ph-cat"><input type="checkbox" data-cat={p.key} checked={p.on} onChange={e => flip(p.key, e.target.checked)}/><span>{p.label}</span></label>)}</div>}
  </div>);
}

export function MobileAppPop({ onClose }) {
  const [can, setCan] = useState(!!installEvt), [done, setDone] = useState("");
  useEffect(() => { const h = () => setCan(true); window.addEventListener("lens-installable", h); return () => window.removeEventListener("lens-installable", h); }, []);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, []);
  const install = async () => { if (!installEvt) return; installEvt.prompt(); const r = await installEvt.userChoice.catch(() => ({})); installEvt = null; setCan(false);
    setDone(r.outcome === "accepted" ? "Lens is being installed — open it from your phone's apps." : ""); };
  const ios = IOS(), android = ANDROID();
  return createPortal(
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal mob-pop" role="dialog" aria-label="Mobile app" id="mob-pop">
        <div className="modal-h"><h3>Lens on your phone</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <div className="mob-hero"><img src="/icons/icon-192.png" alt="" width="64" height="64"/>
            <div><b>Your quants, live trades and alerts — in your pocket.</b><span className="muted small">Install it in a few seconds. It opens full screen like any app and
              rings for your trades and the morning broker sign-in.</span></div></div>
          {!ios && <div className="mob-step" id="mob-android"><h4>Android</h4>
            {can ? <button type="button" className="primary" id="mob-install" onClick={install}>Install Lens</button>
              : <ol><li>Open <b>{location.host}</b> in <b>Chrome</b>.</li><li>Tap <b>⋮</b> (top right) → <b>Install app</b> (or <b>Add to Home screen</b>).</li>
                <li>Open Lens from your apps, sign in, then Account → <b>Phone notifications</b> → Turn on.</li></ol>}</div>}
          {!android && <div className="mob-step" id="mob-ios"><h4>iPhone</h4><ol><li>Open <b>{location.host}</b> in <b>Safari</b>.</li>
            <li>Tap <b>Share</b> (the square with an arrow) → <b>Add to Home Screen</b> → Add.</li>
            <li>Open Lens from the Home Screen, sign in, then Account → <b>Phone notifications</b> → Turn on (iOS 16.4 or newer).</li></ol></div>}
          {done && <div className="ok" id="mob-done">{done}</div>}
          <p className="muted small" style={{ margin: 0 }}>Sign in with your email, password and the authenticator code. Tick "Keep me signed in on this device"
            to stay signed in for 30 days.</p>
        </div>
      </div>
    </div>, document.body);                                       // (at the page's level: the top bar would hold it off-centre)
}

export const PHONE_CSS = `
.ph-push{display:flex;flex-direction:column;gap:8px}
.ph-cats{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center}.ph-cat{display:inline-flex;gap:6px;align-items:center;font-size:12.5px;color:var(--t2)}
.mob-pop{max-width:520px}.mob-hero{display:flex;gap:14px;align-items:center}.mob-hero img{border-radius:14px;flex:none}.mob-hero div{display:flex;flex-direction:column;gap:4px}
.mob-step h4{margin:4px 0 6px;font-size:14px}.mob-step ol{margin:0;padding-left:20px;font-size:13px;line-height:1.7;color:var(--t1)}
`;
