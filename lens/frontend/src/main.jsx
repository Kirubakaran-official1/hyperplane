// Hyperplane LENS web app: sign-in / request access, then the app (app.jsx: side nav — Dashboard, Quants — builder, results). Admin: Hyperplane ⚙ Admin → Lens admin.
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { COPIED_CSS } from "./copied.css.js";
import { LENS_CSS } from "./lens.css.js";
import { api } from "./ui.jsx";
import { AuthScreen } from "./auth.jsx";
import { App } from "./app.jsx";
import { APP_CSS } from "./app.css.js";
import { SLICER_CSS } from "./slicer.jsx";

const style = document.createElement("style");
style.textContent = COPIED_CSS + LENS_CSS + APP_CSS + SLICER_CSS;
document.head.appendChild(style);
try { document.documentElement.dataset.theme = localStorage.getItem("lens-theme") === "dark" ? "dark" : "light"; } catch { document.documentElement.dataset.theme = "light"; }

function Root() {
  const [me, setMe] = useState(undefined), [notice, setNotice] = useState(""), [sso, setSso] = useState(null);
  const load = () => api("/api/me").then(setMe).catch(() => setMe(null));
  useEffect(() => { load(); api("/api/public-config").then(c => setSso(!!c.sso_only)).catch(() => setSso(false)); }, []);
  const out = async () => { await api("/api/logout", { method: "POST" }).catch(() => {}); setMe(null); };
  if (me === undefined || (me === null && sso === null)) return <div className="loading muted">Loading…</div>;
  // the server (owner 2026-12-11): no sign-in page — Lens opens only from Hyperplane admin
  if (!me && sso) return <div className="sso-only" id="sso-only"><div className="card c-pad"><h3>Lens</h3>
    <p className="muted">Lens opens from Hyperplane: ⚙ Admin → Lens admin → <b>Open Lens</b>.</p></div></div>;
  if (!me) return <AuthScreen onIn={load} notice={notice}/>;
  return <App me={me} onOut={out} reload={load}/>;
}

createRoot(document.getElementById("root")).render(<Root/>);
