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

// the Lens Android app (lens/deploy/android): at every open it hands the page "#lna=<FCM address>.<the phone's key>.<allowed 1/0>.<version>"
// — a fragment, never sent to the server's logs. Read once at load and cleared at once; the key is kept for this visit only.
export const APP_LATEST = 2;                                      // raise with each new versionCode, so older apps are asked to update
const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* blocked */ } } };
const ss = { get: k => { try { return sessionStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { sessionStorage.setItem(k, v); } catch { /* blocked */ } } };
if (typeof window !== "undefined") {
  const m = /^#lna=([^&]*)/.exec(window.location.hash || "");
  if (m) {
    const [token, key, allowed, v] = m[1].split(".");
    ls.set("lens-app", JSON.stringify({ token: token || "", allowed: allowed === "1", v: +v || 0 }));
    if (key) ss.set("lens-app-key", key);
    history.replaceState(null, "", window.location.pathname + window.location.search);
  }
}
export const appInfo = () => { try { return JSON.parse(ls.get("lens-app") || "null"); } catch { return null; } };
const appDevice = () => "Lens Android app";
// after the sign-in: this phone's app registered for the signed-in person (once per address; not again after Turn off on this phone)
export async function appPushSync() {
  const a = appInfo(), key = ss.get("lens-app-key");
  if (!a || !a.token || !a.allowed || !key || ls.get("lens-app-off") === "1" || ls.get("lens-app-reg") === a.token) return;
  try { await api("/api/push/app", { method: "POST", json: { token: a.token, key, device: appDevice() } }); ls.set("lens-app-reg", a.token); } catch { /* next open */ }
}

async function reg() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return null;
  try { return await navigator.serviceWorker.ready; } catch { return null; }
}

export function PhonePush() {
  const [st, setSt] = useState("…"), [busy, setBusy] = useState(false), [msg, setMsg] = useState(""), [prefs, setPrefs] = useState(null);
  const check = async () => {
    const a = appInfo();
    if (a) {                                                      // inside the Lens Android app: its own notifications
      if (!a.allowed) return setSt("app-blocked");
      try { const s = await api("/api/push/status", { method: "POST", json: { token: a.token } }); return setSt(s.this ? "on" : ls.get("lens-app-off") === "1" ? "app-off" : "app-wait"); }
      catch { return setSt("app-off"); }
    }
    if (IOS() && !INSTALLED()) return setSt("ios");
    if (!("Notification" in window) || !("serviceWorker" in navigator) || !("PushManager" in window)) return setSt("no");
    if (Notification.permission === "denied") return setSt("blocked");
    const r = await reg(); const sub = r && await r.pushManager.getSubscription();
    if (!sub) return setSt("off");
    try { const s = await api("/api/push/status", { method: "POST", json: { endpoint: sub.endpoint } }); setSt(s.this ? "on" : "off"); } catch { setSt("off"); }
  };
  useEffect(() => { check(); api("/api/inbox/prefs").then(p => setPrefs(p.phone)).catch(() => {}); }, []);
  const appOn = async () => {
    setBusy(true); setMsg("");
    try { const a = appInfo(), key = ss.get("lens-app-key");
      if (!key) throw new Error("Close Lens and open it again from your apps, then press Turn on");
      ls.set("lens-app-off", null); await api("/api/push/app", { method: "POST", json: { token: a.token, key, device: appDevice() } });
      ls.set("lens-app-reg", a.token); setSt("on"); setMsg("Notifications are on for this phone."); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const on = async () => {
    if (appInfo()) return appOn();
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
    const a = appInfo();
    if (a) { try { await api("/api/push/off", { method: "POST", json: { token: a.token } }); ls.set("lens-app-off", "1"); ls.set("lens-app-reg", null); setSt("app-off"); setMsg("Notifications are off for this phone."); }
      catch (e) { setMsg(e.message); } finally { setBusy(false); } return; }
    try { const r = await reg(); const sub = r && await r.pushManager.getSubscription();
      if (sub) { await api("/api/push/off", { method: "POST", json: { endpoint: sub.endpoint } }); await sub.unsubscribe(); }
      setSt("off"); setMsg("Notifications are off for this phone."); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const test = async ring => { setBusy(true); setMsg("");
    try { await api("/api/push/test", { method: "POST", json: { ring: !!ring } });
      setMsg(ring ? "Ringing in a few seconds — open the notification to stop it." : "Sent — it arrives in a few seconds (and it is in your Inbox)."); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); } };
  const flip = async (k, v) => { setPrefs(p => p.map(x => x.key === k ? { ...x, on: v } : x));
    await api("/api/inbox/prefs", { method: "POST", json: { phone: { [k]: v } } }).catch(() => {}); };
  const say = { "…": "Checking…", no: "This browser cannot show notifications. On a phone use Chrome (Android) or add Lens to the Home Screen (iPhone).",
    ios: "On iPhone, Lens must be on your Home Screen first: in Safari tap Share → Add to Home Screen, then open Lens from the Home Screen and turn this on there.",
    blocked: "Notifications are blocked for Lens. Allow them in the phone's settings (Android: tap the lock next to the address → Notifications; iPhone: Settings → Notifications → Lens), then come back.",
    off: "Get your trades, broker sign-in reminders and finished optimizations on this phone, even when Lens is closed.", on: "On for this phone.",
    "app-wait": "Turning on…", "app-off": "Off for this phone. Urgent notices (a refused order, a broker not signed in) ring like a call when on.",
    "app-blocked": "Android has notifications switched off for Lens: phone Settings → Apps → Lens → Notifications → On, then open Lens again." }[st];
  return (<div className="ph-push" id="ph-push">
    <h4 style={{ margin: "6px 0 0", fontSize: 14 }}>Phone notifications</h4>
    <p className="muted small" id="ph-state" data-state={st} style={{ margin: 0 }}>{say}</p>
    <div className="row" style={{ gap: 8 }}>
      {(st === "off" || st === "app-off" || st === "app-wait") && <button type="button" className="primary sm" id="ph-on" disabled={busy} onClick={on}>Turn on</button>}
      {st === "on" && <><button type="button" className="ghost sm" id="ph-test" disabled={busy} onClick={() => test(false)}>Send a test</button>
        <button type="button" className="ghost sm" id="ph-ring" disabled={busy} onClick={() => test(true)}>Test the ring</button>
        <button type="button" className="ghost sm" id="ph-off" disabled={busy} onClick={off}>Turn off</button></>}</div>
    {msg && <div className="ok" id="ph-msg">{msg}</div>}
    <p className="muted small" id="ph-ringwhen" style={{ margin: 0 }}>Rings like a call (until you open it) only when a <b>live</b> trade fails, a broker is not
      signed in or stops orders, or a leg is out of control. Everything else is a normal notification.</p>
    {prefs && <div className="ph-cats" id="ph-cats"><small className="muted">Send to this phone:</small>{prefs.map(p =>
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
            <a className="primary mob-dl" id="mob-download" href="/download/lens.apk" download="Lens.apk">Download for Android</a>
            <ol><li>Open the downloaded <b>Lens.apk</b> (Downloads, or the notification).</li>
              <li>If Android asks, allow installing apps from this browser → <b>Install</b>.</li>
              <li>Open <b>Lens</b> from your apps, allow notifications, sign in. Urgent notices ring like a call.</li></ol>
            <small className="muted">Not from the Play Store: Android may warn once — it is QuantFriday's own app for lens.quantfriday.in.</small></div>}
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
.mob-dl{display:inline-flex;align-items:center;justify-content:center;height:40px;padding:0 18px;border-radius:8px;text-decoration:none;font-weight:600;margin:2px 0 8px}
.mob-step h4{margin:4px 0 6px;font-size:14px}.mob-step ol{margin:0;padding-left:20px;font-size:13px;line-height:1.7;color:var(--t1)}
`;
