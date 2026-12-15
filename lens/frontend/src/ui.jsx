// Shared bits: the request helper, the logo, the "i" explanation, the brand line and the password box (as Hyperplane's).
import React, { useEffect, useRef, useState } from "react";

// every change request carries X-Lens: 1 — the server refuses changes without it (no other site can send it)
// owner 2026-11-27: "most of the time it shows Failed to fetch": a reading request (GET) that never reached the server (a network blip, the
// server restarting) is asked again — 3 more times over ~6 s — and then says so in plain words, never the browser's "Failed to fetch".
// Changes (POST) are never repeated by themselves.
export async function api(path, { method = "GET", json } = {}) {
  let r;
  for (let n = 0; ; n++) {
    try {
      r = await fetch(path, { method, credentials: "same-origin",
        headers: { ...(json ? { "content-type": "application/json" } : {}), ...(method !== "GET" ? { "x-lens": "1" } : {}) },
        body: json ? JSON.stringify(json) : undefined });
      if (method === "GET" && (r.status === 502 || r.status === 503 || r.status === 504) && n < 3) throw new TypeError("gateway");
      break;
    } catch (x) {
      if (!(x instanceof TypeError)) throw x;
      if (method !== "GET" || n >= 3) {
        const e = new Error("Lens could not be reached — check the internet connection; it is tried again by itself");
        e.network = true; throw e;
      }
      await new Promise(ok => setTimeout(ok, 700 * (n + 1)));
    }
  }
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const d = data && data.detail;
    // a check the server's form made (a list of {loc, msg}): say which field and why, never just "something went wrong"
    const listed = Array.isArray(d) && d.length ? d.map(x => `${(x.loc || []).filter(v => v !== "body").join(" › ")}: ${x.msg}`).join("; ") : "";
    const e = new Error(typeof d === "string" ? d : listed || (d && d.message) || (r.status === 429 ? "Too many attempts — please wait a few minutes"
      : r.status === 413 ? "That is too large to send — use fewer values" : `Something went wrong (${r.status}) — please try again`));
    e.status = r.status; e.field = d && d.field;
    throw e;
  }
  return data;
}

// the Lens mark (owner 2026-11-25: "something related to deep learning or quant — change it everywhere"): a small neural network whose
// path rises over a bar chart, in the Hyperplane cyan-to-indigo on the dark tile — the same drawing as the tab icon (public/favicon.svg)
// and Hyperplane's Lens admin (frontend/src/lens.jsx LensMark)
export function Logo({ size = 32 }) {
  const id = "lnl" + size;
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" role="img" aria-label="Hyperplane LENS logo" style={{ flexShrink: 0, display: "block" }}>
      <defs><linearGradient id={`${id}b`} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#132447"/><stop offset="1" stopColor="#070d1a"/></linearGradient>
        <linearGradient id={`${id}l`} x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="#7c7ff0"/><stop offset="1" stopColor="#22d3ee"/></linearGradient></defs>
      <rect x="1" y="1" width="62" height="62" rx="15" fill={`url(#${id}b)`}/>
      <g fill="#34507f"><rect x="15" y="40" width="7" height="14" rx="2"/><rect x="28.5" y="31" width="7" height="23" rx="2"/><rect x="42" y="22" width="7" height="32" rx="2"/></g>
      <path d="M13 30L32 26M32 26L51 13M13 30L32 44" stroke="#5c7bd6" strokeWidth="2.6" strokeLinecap="round" opacity=".75"/>
      <path d="M13 46L32 38L51 13" fill="none" stroke={`url(#${id}l)`} strokeWidth="4.4" strokeLinecap="round" strokeLinejoin="round"/>
      <g stroke="#070d1a" strokeWidth="2"><circle cx="13" cy="30" r="5" fill="#7c7ff0"/><circle cx="13" cy="46" r="5.4" fill="#7c7ff0"/>
        <circle cx="32" cy="26" r="5" fill="#3fa9e8"/><circle cx="32" cy="38" r="5.4" fill="#3fa9e8"/><circle cx="51" cy="13" r="6.4" fill="#22d3ee"/></g>
      <circle cx="51" cy="13" r="2.4" fill="#e6f6ff"/>
    </svg>
  );
}

// a small "i" that opens a short explanation (owner 2026-11-21: "Kelly and other explanations behind an i button, not inside the card")
export function Info({ children, label = "What does this mean?", wide = false }) {
  const ref = useRef(null), [pos, setPos] = useState(null);
  useEffect(() => {
    if (!pos) return;
    const close = e => { if (!ref.current || !ref.current.contains(e.target)) setPos(null); };
    const key = e => e.key === "Escape" && setPos(null);
    const gone = () => setPos(null);
    document.addEventListener("mousedown", close); document.addEventListener("keydown", key); window.addEventListener("scroll", gone, true);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", key); window.removeEventListener("scroll", gone, true); };
  }, [pos]);
  const open = () => {
    if (pos) { setPos(null); return; }
    const r = ref.current.getBoundingClientRect(), w = Math.min(wide ? 480 : 300, window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8)), below = window.innerHeight - r.bottom - 16, above = r.top - 16;
    // never past the screen's edge: below the (i) when it fits, else on the side with more room, scrolling inside if still too long
    setPos(below >= 240 || below >= above ? { left, top: r.bottom + 8, width: w, maxHeight: below, overflowY: "auto" }
      : { left, bottom: window.innerHeight - r.top + 8, width: w, maxHeight: above, overflowY: "auto" });
  };
  return (
    <span className="info" ref={ref}>
      <button type="button" className="info-b" aria-label={label} aria-expanded={!!pos} onClick={open}>i</button>
      {pos && <span className="info-pop" role="note" style={pos}>{children}</span>}
    </span>);
}

// a picker with a search (owner 2026-11-24: "a search for the fields in the conditions, also for choosing the indicator"): the chosen item on
// a button; open it → type to narrow the list, ↑ ↓ and Enter to choose, Esc to close. options: [{ v, label, group? }]
export function Pick({ value, options, onChange, id, placeholder = "Choose…", label, className = "" }) {
  const ref = useRef(null), pop = useRef(null), inp = useRef(null), list = useRef(null);
  const [pos, setPos] = useState(null), [q, setQ] = useState(""), [hi, setHi] = useState(0);
  const cur = options.find(o => o.v === value);
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = options.filter(o => words.every(w => `${o.label} ${o.group || ""}`.toLowerCase().includes(w)));
  useEffect(() => {
    if (!pos) return;
    const close = e => { if (!ref.current || !ref.current.contains(e.target)) setPos(null); };
    const gone = e => { if (!pop.current || !pop.current.contains(e.target)) setPos(null); };
    document.addEventListener("mousedown", close); window.addEventListener("scroll", gone, true); window.addEventListener("resize", gone);
    if (inp.current) inp.current.focus();
    return () => { document.removeEventListener("mousedown", close); window.removeEventListener("scroll", gone, true); window.removeEventListener("resize", gone); };
  }, [pos]);
  useEffect(() => { const el = list.current && list.current.querySelector(".pick-o.hi"); if (el) el.scrollIntoView({ block: "nearest" }); }, [hi]);
  const open = () => {
    if (pos) { setPos(null); return; }
    const r = ref.current.getBoundingClientRect(), w = Math.min(Math.max(r.width, 280), window.innerWidth - 16);
    const below = window.innerHeight - r.bottom - 12, above = r.top - 12, up = below < 220 && above > below;
    setPos({ left: Math.max(8, Math.min(r.left, window.innerWidth - w - 8)), width: w, maxHeight: Math.min(360, up ? above : below),
             ...(up ? { bottom: window.innerHeight - r.top + 4 } : { top: r.bottom + 4 }) });
    setQ(""); setHi(Math.max(0, options.findIndex(o => o.v === value)));
  };
  const choose = o => { setPos(null); onChange(o.v); };
  const key = e => {
    if (e.key === "ArrowDown") { e.preventDefault(); setHi(Math.min(hi + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi(Math.max(hi - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (shown[hi]) choose(shown[hi]); }
    else if (e.key === "Escape") setPos(null);
  };
  let last = null;
  return (
    <span className={`pick ${className}`} ref={ref} id={id} data-value={value ?? ""}>
      <button type="button" className="pick-b" aria-haspopup="listbox" aria-expanded={!!pos} aria-label={label} onClick={open}>
        <span>{cur ? cur.label : placeholder}</span>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>
      {pos && <div className="pick-pop" style={pos} ref={pop}>
        <input ref={inp} className="pick-q" placeholder="Search…" value={q} onChange={e => { setQ(e.target.value); setHi(0); }} onKeyDown={key} aria-label="Search"/>
        <div className="pick-l" role="listbox" ref={list}>{shown.map((o, i) => {
          const head = o.group && o.group !== last ? <div className="pick-g" key={`g${i}`}>{o.group}</div> : null;
          last = o.group;
          return <React.Fragment key={`${o.v}`}>{head}<div role="option" aria-selected={o.v === value} className={`pick-o${i === hi ? " hi" : ""}${o.v === value ? " on" : ""}`} data-v={o.v}
            onMouseDown={e => { e.preventDefault(); choose(o); }} onMouseEnter={() => setHi(i)}>{o.label}</div></React.Fragment>;
        })}{!shown.length && <div className="pick-none">Nothing matches "{q}"</div>}</div>
      </div>}
    </span>);
}

export function Brand() {
  return (
    <div className="brand"><Logo size={40}/>
      <div><div className="brand-name">Hyperplane <b>LENS</b></div><div className="brand-by">by QuantFriday</div></div>
    </div>);
}

export function PwBox({ value, onChange, id, autoComplete, placeholder, autoFocus, invalid }) {
  const [show, setShow] = useState(false);
  return (
    <span className="pw">
      <input id={id} type={show ? "text" : "password"} value={value} onChange={onChange} maxLength={128} autoComplete={autoComplete} placeholder={placeholder}
        autoFocus={autoFocus} aria-invalid={invalid ? "true" : undefined} spellCheck={false} autoCapitalize="off"/>
      <button type="button" className="pw-eye" onClick={() => setShow(v => !v)} aria-label={show ? "Hide password" : "Show password"} tabIndex={-1}>
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          {show ? <><path d="M17.9 17.9A10.9 10.9 0 0 1 12 20C5 20 1 12 1 12a18.7 18.7 0 0 1 5.1-5.9M9.9 4.2A9.1 9.1 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.2 3.2M14.1 14.1a3 3 0 1 1-4.2-4.2"/><path d="m1 1 22 22"/></>
            : <><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></>}
        </svg></button>
    </span>);
}

export const fmtDT = s => s ? new Date(s).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";

export const inr = v => v == null ? "—" : `${v < 0 ? "-" : ""}₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
export const inrShort = v => {
  if (v == null) return "—";
  const a = Math.abs(v), s = v < 0 ? "-" : "";
  return a >= 1e7 ? `${s}₹${(a / 1e7).toFixed(2)} Cr` : a >= 1e5 ? `${s}₹${(a / 1e5).toFixed(2)} L` : `${s}₹${Math.round(a).toLocaleString("en-IN")}`;
};
const STATUS = { queued: ["wait", "Waiting"], running: ["run", "Running"], done: ["ok", "Done"], failed: ["bad", "Failed"], cancelled: ["bad", "Cancelled"], paused: ["wait", "Paused"] };
export function StatusChip({ status, progress }) {
  if (!status) return <span className="chip">Not run</span>;
  const [c, l] = STATUS[status] || ["wait", status];
  return <><span className={`chip ${c}`}>{l}{status === "running" && progress ? ` ${Math.round(progress * 100)}%` : ""}</span>
    {status === "running" && <div className="bar"><i style={{ width: `${Math.round(100 * (progress || 0))}%` }}/></div>}</>;
}


// a quant's name with a pencil to rename it in place (owner 2026-11-27: "the edit pencil for the quant's name — on the dashboard, the quant
// list, inside the quant, everywhere"): ✎ → a box; Enter or leaving it saves, Esc cancels. Clicks never reach a clickable row or card around it.
export function QuantName({ id, name, onSaved, onOpen, className = "", big, link }) {
  const [edit, setEdit] = useState(false), [cur, setCur] = useState(name), [v, setV] = useState(name), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  useEffect(() => { setCur(name); setV(name); }, [name]);
  const stop = e => { e.stopPropagation(); };
  const save = async () => {
    const t = (v || "").trim().replace(/\s+/g, " ");
    if (!t || t === cur) { setEdit(false); setV(cur); setErr(""); return; }
    setBusy(true); setErr("");
    try { await api(`/api/quants/${id}`, { method: "POST", json: { name: t.slice(0, 80) } }); setCur(t.slice(0, 80)); setEdit(false); onSaved && onSaved(t.slice(0, 80)); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  if (edit) return <span className={`qn qn-on ${big ? "big" : ""}`} onClick={stop} onMouseDown={stop}>
    <input autoFocus maxLength={80} value={v} disabled={busy} aria-label="The quant's name" data-qname={id}
      onChange={e => setV(e.target.value)} onBlur={save} onKeyDown={e => { e.stopPropagation(); if (e.key === "Enter") save(); if (e.key === "Escape") { setV(cur); setEdit(false); setErr(""); } }}/>
    {err && <small className="down">{err}</small>}</span>;
  return <span className={`qn ${big ? "big" : ""}`}>
    {onOpen ? <a href={`/quants/${id}`} className={className} onClick={e => { e.preventDefault(); onOpen(); }}>{cur}</a>
      // a real link inside a clickable row (owner 2026-11-29: "right click to open in a new page"): right-click / Ctrl / middle click = a new
      // tab; a plain click is left to the row (the same page)
      : link ? <a href={`/quants/${id}`} className={className} style={{ color: "inherit", textDecoration: "none", fontWeight: 600 }}
          onClick={e => { if (e.ctrlKey || e.metaKey || e.shiftKey) e.stopPropagation(); else e.preventDefault(); }}>{cur}</a>
      : <b className={className}>{cur}</b>}
    <button type="button" className="qn-pen" aria-label={`Rename ${cur}`} title="Rename" data-rename={id}
      onClick={e => { e.stopPropagation(); e.preventDefault(); setEdit(true); }} onKeyDown={stop}>
      <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg></button></span>;
}


// owner 2026-12-11 ("copy the whole quant as JSON in the local Lens and import it into any Lens account — the server"): the quant as text
export const quantText = (name, strategy) => JSON.stringify({ lens_quant: 1, name, strategy }, null, 1);
export function readQuantText(t) {                // → {name, strategy} or throws a plain message
  let j;
  try { j = JSON.parse(String(t || "").trim()); } catch (e) { throw new Error("That is not a copied quant — paste the whole text from Copy settings"); }
  const st = j && j.strategy ? j.strategy : j;
  if (!st || typeof st !== "object" || !Array.isArray(st.cases) || !Array.isArray(st.indicators) || !st.index)
    throw new Error("That is not a copied quant — it has no instrument, indicators or cases");
  return { name: String((j && j.name) || st.name || "Imported quant").slice(0, 80), strategy: st };
}
export async function copyText(t) {               // the clipboard, or a hidden text box where the clipboard is not allowed
  try { await navigator.clipboard.writeText(t); return true; } catch (e) {
    const a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.opacity = "0"; document.body.appendChild(a); a.select();
    let ok = false; try { ok = document.execCommand("copy"); } catch (x) { ok = false; } a.remove(); return ok;
  }
}

// the timeframe rule (owner 2026-12-15: "80 % the same timeframe, 20 % different — today every indicator has a different timeframe, it becomes
// curve fitting … the most different timeframes can lose the validity of the alpha"): a check box; ticked, a slider (80 % by default)
export function TfRule({ on, pct, setOn, setPct, id, disabled }) {
  return <div className="fld tf-rule" id={id}><span>Timeframes <Info label="Keep the timeframes together">Mixing many candle intervals (1, 3, 5, 15, 30 minutes …) lets a search fit the past by chance — the more different timeframes, the less an edge can be trusted. Ticked, at least this share of the indicators the conditions read sit on ONE interval; the rest may differ. 80% means 4 of 5 on the same interval. Day-based ones (CPR, yesterday) and Math / Previous / Signal items do not count. A quant that already mixes more is never made to mix more than it does now.</Info></span>
    <span className="row" style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <label className="chk"><input type="checkbox" data-tf="on" checked={!!on} disabled={disabled} onChange={e => setOn(e.target.checked)}/><span>Keep most indicators on one timeframe</span></label>
      {on && <span className="row tf-slide" style={{ gap: 8, alignItems: "center" }}><input type="range" min="50" max="100" step="5" value={pct} disabled={disabled}
        onChange={e => setPct(+e.target.value)} aria-label="Share on the same timeframe" data-tf="pct"/>
        <b data-tf="val">{pct}%</b><span className="muted small">on one timeframe · {100 - pct}% may differ</span></span>}</span></div>;
}
