// Copy between Lenses (owner 2026-12-23: "copy and paste the whole portfolio with the quants and the saved data … like the quant's copy
// button … all the research of the local to the server"). Copy portfolio = its quants as text on the clipboard; Export = a file with every
// quant, folder and portfolio (+ the optimizations when ticked); Import = paste the text or choose the file → what comes across first (the
// server does the import and takes it back), then Import. Copied quants run their backtest again here; a copied portfolio is analysed here
// once its quants are done (main.py _tx_tick). backend: transfer.py.
import React, { useEffect, useRef, useState } from "react";
import { copyText } from "./ui.jsx";

const n0 = v => (+v || 0).toLocaleString("en-IN");

async function raw(path, { method = "GET", body } = {}) {      // like ui.api, but the body / answer may be text or a file
  let r;
  try {
    r = await fetch(path, { method, credentials: "same-origin", headers: method !== "GET" ? { "x-lens": "1", "content-type": "application/octet-stream" } : {}, body });
  } catch (x) { throw new Error("Lens could not be reached — check the internet connection and try again"); }
  if (!r.ok) {
    let d = null; try { d = (await r.json()).detail; } catch { /* not JSON */ }
    throw new Error(typeof d === "string" ? d : r.status === 413 ? "The package is too large" : r.status === 429 ? "Too many attempts — please wait a few minutes"
      : `Something went wrong (${r.status}) — please try again`);
  }
  return r;
}

export async function copyPortfolio(pid) {                       // → true when it is on the clipboard
  const t = await (await raw(`/api/export?pid=${pid}`)).text();
  return copyText(t);
}

// the package's text without the optimization reports (for the preview: the server needs only what comes across, not the reports)
async function packText(file, strip) {
  const head = new Uint8Array(await file.slice(0, 2).arrayBuffer());
  let st = file.stream();
  if (head[0] === 0x1f && head[1] === 0x8b) st = st.pipeThrough(new DecompressionStream("gzip"));
  const rd = st.pipeThrough(new TextDecoderStream()).getReader();
  const out = [];
  let buf = "";
  const take = ln => {
    if (!ln.trim()) return;
    if (strip && ln.startsWith('{"t":"run"')) { try { const d = JSON.parse(ln); delete d.result; ln = JSON.stringify(d); } catch { /* the server says */ } }
    out.push(ln);
  };
  for (;;) {
    const { done, value } = await rd.read();
    if (done) break;
    const parts = (buf + value).split("\n");
    buf = parts.pop();
    parts.forEach(take);
  }
  take(buf);
  return out.join("\n") + "\n";
}

function Summary({ s, dry }) {
  const q = s.quants_new, list = (t, xs) => xs.length > 0 && <details className="tx-l"><summary>{t} ({xs.length})</summary>
    <ul>{xs.slice(0, 40).map((x, i) => <li key={i}><b>{x.name}</b> — {x.why}</li>)}</ul></details>;
  return (<div className="tx-sum" id={dry ? "tx-preview" : "tx-done"}>
    <div className="tx-tiles">
      <div className="tx-t"><b id="tx-q">{n0(q)}</b><span>new quant{q === 1 ? "" : "s"}{s.quants_same ? ` · ${n0(s.quants_same)} already here` : ""}</span></div>
      <div className="tx-t"><b id="tx-p">{n0(s.portfolios_new)}</b><span>new portfolio{s.portfolios_new === 1 ? "" : "s"}{s.portfolios_same ? ` · ${n0(s.portfolios_same)} already here` : ""}</span></div>
      <div className="tx-t"><b id="tx-r">{n0(s.runs_new)}</b><span>optimization{s.runs_new === 1 ? "" : "s"}{s.runs_same ? ` · ${n0(s.runs_same)} already here` : ""}</span></div>
    </div>
    {q > 0 && <p className="muted small">{dry ? "After the import, each new quant's backtest runs again here, on this Lens's data — two at a time, in the queue."
      : "Each new quant's backtest now runs again here, on this Lens's data — two at a time. Its numbers come from this Lens."}
      {s.portfolios_new > 0 && " A portfolio is analysed here once its quants are done."}
      {s.runs_new > 0 && " Optimizations stay as they were tested, marked with where they came from."}</p>}
    {!q && !s.portfolios_new && !s.runs_new && <p className="muted" id="tx-nothing">Nothing new — everything in it is already here.</p>}
    {list("Dates moved to this Lens's data", s.quants_moved)}
    {list("Quants left out", s.quants_left)}
    {list("Portfolios left out", s.portfolios_left)}
  </div>);
}

export function ImportModal({ onClose, onDone }) {
  const [text, setText] = useState(""), [file, setFile] = useState(null), [pre, setPre] = useState(null), [done, setDone] = useState(null);
  const [err, setErr] = useState(""), [busy, setBusy] = useState(""), fileIn = useRef(null);
  const reset = () => { setPre(null); setErr(""); };
  const look = async () => {
    setErr(""); setBusy("Reading…");
    try {
      const body = file ? await packText(file, true) : text;
      setPre(await (await raw("/api/import?dry=1", { method: "POST", body })).json());
    } catch (e) { setErr(e.message); } finally { setBusy(""); }
  };
  const go = async () => {
    setErr(""); setBusy(file ? "Uploading and importing…" : "Importing…");
    try { const s = await (await raw("/api/import", { method: "POST", body: file || text })).json(); setDone(s); onDone && onDone(s); }
    catch (e) { setErr(e.message); } finally { setBusy(""); }
  };
  const can = (file || text.trim()) && !busy;
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && !busy && onClose()}>
      <div className="modal tx-modal" role="dialog" aria-label="Import" id="tx-import">
        <div className="modal-h"><h3>Import from another Lens</h3><button type="button" className="x" onClick={onClose} disabled={!!busy} aria-label="Close">×</button></div>
        <div className="modal-b">
          {done ? <Summary s={done} dry={false}/> : <>
            <p className="muted small">Paste the text from <b>Copy portfolio</b>, or choose the file from <b>Export</b> in the other Lens.</p>
            <textarea id="tx-text" rows={5} placeholder="Paste here" value={text} disabled={!!file} onChange={e => { setText(e.target.value); reset(); }}/>
            <div className="tx-file"><span className="muted small">or</span>
              <button type="button" className="ghost sm" id="tx-pick" disabled={!!busy} onClick={() => fileIn.current && fileIn.current.click()}>Choose a file</button>
              <input type="file" id="tx-file" ref={fileIn} accept=".gz,.lenspack,.txt,application/gzip" hidden
                onChange={e => { setFile(e.target.files[0] || null); setText(""); reset(); e.target.value = ""; }}/>
              {file && <span className="small" id="tx-fname">{file.name} · {(file.size / 1048576).toFixed(1)} MB <button type="button" className="lnk" onClick={() => { setFile(null); reset(); }}>remove</button></span>}</div>
            {pre && <Summary s={pre} dry/>}
          </>}
          {busy && <p className="muted" id="tx-busy">{busy}</p>}
          {err && <div className="err-box" role="alert" id="tx-err">{err}</div>}
        </div>
        <div className="modal-f">
          {done ? <button type="button" className="primary sm" id="tx-close" onClick={onClose}>Done</button> : <>
            <button type="button" className="ghost" onClick={onClose} disabled={!!busy}>Cancel</button>
            {!pre ? <button type="button" className="primary sm" id="tx-look" disabled={!can} onClick={look}>See what comes across</button>
              : <button type="button" className="primary sm" id="tx-go" disabled={!!busy || (!pre.quants_new && !pre.portfolios_new && !pre.runs_new)} onClick={go}>Import</button>}</>}
        </div>
      </div>
    </div>);
}

export function ExportModal({ onClose }) {
  const [runs, setRuns] = useState(true);
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal tx-modal" role="dialog" aria-label="Export" id="tx-export">
        <div className="modal-h"><h3>Export to another Lens</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <p className="muted small">One file with every quant (in its folder) and every portfolio. In the other Lens: Quants → <b>Import</b> → choose the file.
            Quants already there are not copied twice; the new ones run their backtest again there, on its data.</p>
          <label className="pm-sw"><input type="checkbox" id="tx-runs" checked={runs} onChange={e => setRuns(e.target.checked)}/>
            <span>Include the optimizations (the results as they were tested here — a larger file)</span></label>
          <p className="muted small">Never included: live trading, broker accounts and sign-in details.</p>
        </div>
        <div className="modal-f"><button type="button" className="ghost" onClick={onClose}>Cancel</button>
          <button type="button" className="primary sm" id="tx-download" onClick={() => { window.location.href = `/api/export?runs=${runs ? 1 : 0}`; setTimeout(onClose, 400); }}>Download the file</button></div>
      </div>
    </div>);
}

// "Re-running 120 copied quants here …" while copied quants wait for their backtest
export function CopyStatus({ onChange, kick = 0 }) {   // kick: bumped after an import on this page → look again
  const [s, setS] = useState(null);
  useEffect(() => {
    let t, live = true;
    const get = () => fetch("/api/import/status", { credentials: "same-origin" }).then(r => r.ok ? r.json() : null).then(v => {
      if (!live) return; setS(v); if (v && (v.waiting || v.portfolios)) { t = setTimeout(get, 10000); onChange && onChange(); }
    }).catch(() => { if (live) t = setTimeout(get, 20000); });
    get();
    return () => { live = false; clearTimeout(t); };
  }, [kick]);
  if (!s || (!s.waiting && !s.portfolios)) return null;
  return <div className="note" id="tx-status">Copied from another Lens: <b>{n0(s.waiting)}</b> quant{s.waiting === 1 ? "" : "s"} waiting to run their backtest here
    {s.running ? `, ${n0(s.running)} running now` : ""}{s.portfolios ? ` · ${n0(s.portfolios)} portfolio${s.portfolios === 1 ? "" : "s"} to analyse once their quants are done` : ""}.</div>;
}
