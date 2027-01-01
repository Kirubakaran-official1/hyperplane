// Hyperplane LENS web app: sign-in (people from lens/.env, no sign-up), then the app (app.jsx: side nav — Dashboard, Quants — builder, results). Admin: Hyperplane ⚙ Admin → Lens admin.
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { COPIED_CSS } from "./copied.css.js";
import { LENS_CSS } from "./lens.css.js";
import { api } from "./ui.jsx";
import { AuthScreen } from "./auth.jsx";
import { App } from "./app.jsx";
import { APP_CSS } from "./app.css.js";
import { SLICER_CSS } from "./slicer.jsx";
import { INBOX_CSS } from "./inbox.jsx";
import { PHONE_CSS } from "./phone.jsx";
import { DASH_CSS } from "./dashboard.jsx";
import { SEC_CSS } from "./second.jsx";
import { QUEUE_CSS } from "./queue.jsx";

const style = document.createElement("style");
style.textContent = COPIED_CSS + LENS_CSS + APP_CSS + SLICER_CSS + INBOX_CSS + PHONE_CSS + DASH_CSS + SEC_CSS + QUEUE_CSS;
document.head.appendChild(style);
try { document.documentElement.dataset.theme = localStorage.getItem("lens-theme") === "dark" ? "dark" : "light"; } catch { document.documentElement.dataset.theme = "light"; }

function Root() {
  const [me, setMe] = useState(undefined), [notice] = useState("");
  const load = () => api("/api/me").then(setMe).catch(() => setMe(null));
  useEffect(() => { load(); }, []);
  const out = async () => { await api("/api/logout", { method: "POST" }).catch(() => {}); setMe(null); };
  if (me === undefined) return <div className="loading muted">Loading…</div>;
  if (!me) return <AuthScreen onIn={load} notice={notice}/>;
  return <App me={me} onOut={out} reload={load}/>;
}

createRoot(document.getElementById("root")).render(<Root/>);
// the phone app (2026-12-15): the helper that makes Lens installable and shows its notifications — production builds only
if (import.meta.env.PROD && "serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
