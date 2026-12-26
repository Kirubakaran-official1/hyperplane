// The Premium Finder app (owner 2026-12-25: "move the premium finder into its own app instead of per quant … a dashboard with every script that
// has options — index, stock, commodity — with filter buttons … the table shows the best premium directly: weekly CE / PE, monthly CE / PE (a
// script with only monthly shows monthly alone) … a Premium Finder button at the top: script, CE or PE, from / to premium with steps, more than
// 40 steps … graphs, not tables: filling the lots, deviation from the spot, liquidity upward and downward … a professional UI like Hyperplane …
// the same Rust engine"). Server: main.py /api/pf/*, engine/pfmarket.py, runner.pfmkt_job; the shared best premiums live in pf_best.
import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import { api, Info, fmtDT } from "./ui.jsx";
import { HoverChart, LineChart, Legend, xLabels, yGrid, niceMax, tickList, colX, PAD, fmtN, Checks, posTxt } from "./premfind.jsx";

const GRP = { index: "Index", stock: "Stock", commodity: "Commodity" };
const FILTERS = [["all", "All"], ["index", "Indices"], ["stock", "Stocks"], ["commodity", "Commodities"]];
const COLS = [["weekly", "CE"], ["weekly", "PE"], ["monthly", "CE"], ["monthly", "PE"]];
const KN = { weekly: "Weekly", monthly: "Monthly" };
const rupee = v => (v == null ? "—" : `₹${(+v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`);
const secsTxt = v => (v == null ? "—" : v < 1 ? "under a second" : v < 60 ? `${Math.round(v)} s` : v < 3600 ? `${Math.round(v / 60)} min` : "over an hour");
const monYr = d => (d ? new Date(d).toLocaleDateString("en-IN", { month: "short", year: "numeric" }) : "");
const day = d => (d ? new Date(d).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const countOf = (a, b, s) => (a > 0 && b > a && s > 0 ? Math.floor((b - a) / s + 1e-9) + 1 : 0);

const live = (s, k) => s[k] && !((s.cells[`${k}_CE`] || {}).stopped || (s.cells[`${k}_PE`] || {}).stopped);   // a stopped expiry = none now
const dur = x => x == null ? "—" : x < 1 ? "under 1 s" : x < 60 ? `${Math.round(x)} s` : x >= 3600 ? "over 1 h"
  : `${Math.floor(Math.round(x) / 60)} min${Math.round(x) % 60 ? ` ${Math.round(x) % 60} s` : ""}`;          // seconds in words (pfmarket.dur)

// your size (owner 2026-12-26: "your share of the market's volume"): the lots you trade and how much of the market's trading you can expect to get.
// Every premium's time grows by the same factor, so the best premium stays the best: only the times and the "fills fast" check follow.
// 100 % = every lot that trades is yours (how the engine measures it). Kept on this device.
const SHARES = [10, 25, 50, 100], SIZE_KEY = "lens_pf_size", SizeCtx = createContext({ lots: 10, share: 100, set: () => {} });
const sizeNow = () => { try { const v = JSON.parse(localStorage.getItem(SIZE_KEY) || "{}");
  return { lots: v.lots > 0 && v.lots <= 10000 ? v.lots : 10, share: SHARES.includes(v.share) ? v.share : 100 }; } catch (e) { return { lots: 10, share: 100 }; } };
const secsOf = (lpm, lots, share) => (lpm > 0 ? 6000 * lots / (lpm * share) : null);
const lotsTxt = n => `${n} lot${n === 1 ? "" : "s"}`;
const cellAt = (s, z) => {                                                                   // a table cell at your size: its time and its checks
  const secs = secsOf(s.lpm, z.lots, z.share), was = s.fill_ok != null ? s.fill_ok : s.tier === 1;
  return { secs, ok: s.ok - (was ? 1 : 0) + (secs != null && secs <= 60 && (s.traded != null ? s.traded >= 50 : was) ? 1 : 0) };
};
function repAt(rep, lots, share) {                                                           // a report's words at your size (pfmarket._why, checks, _fill_words)
  const row = (rep.rows || []).find(r => r.premium === rep.best), b = row && row.best && row.best.raw, ref = rep.ref_lots || 10;
  if (!b || b.secs == null || (lots === ref && share === 100)) return rep;
  const k = lots / ref * 100 / share, secs = secsOf(b.lpm, lots, share), f = row.best.fastest, g = row.best.gates;
  const why = `Fills your ${lotsTxt(lots)} in ${dur(secs)}` + (f && f[0] !== rep.best ? ` — the fastest premium, ₹${f[0]}, takes ${dur(f[1] * k)}, so paying more fills no faster`
    : f ? " — the fastest of all the premiums tried" : "") + (g === 2 ? ". It moves with the index and does not hunt the stop loss."
    : g === 1 ? ". It passes one of the two other checks — the others pass fewer." : ". No premium passes the other checks.") + (rep.tier === 3 ? " No premium moves with the index at least half the time." : "");
  const checks = (rep.checks || []).map(c => (c.k !== "fill" ? c : { ...c, ok: secs <= 60 && (b.traded || 0) >= 50,
    text: `${lotsTxt(lots)} fill in ${dur(secs)}${share < 100 ? ` when you get ${share}% of the trading` : ""} · ${fmtN(b.lpm)} lots trade a minute · a trade in ${b.traded}% of minutes` }));
  return { ...rep, why, checks, fill: `${lotsTxt(lots)} fill in ${dur(secs)}` };
}
function SizeBar({ lots }) {                                                                 // lots given = a search's own lots (fixed)
  const z = useContext(SizeCtx), [t, setT] = useState(String(z.lots));
  return (<div className="pfa-size">
    {lots ? <span className="pfa-szl">Your {lotsTxt(lots)}</span> : <label className="pfa-szl">Your lots <input id="pfa-lots" type="number" min="1" max="10000" step="1" value={t}
      onChange={e => { setT(e.target.value); const v = Math.floor(+e.target.value); if (v >= 1 && v <= 10000) z.set({ lots: v }); }} onBlur={() => setT(String(z.lots))}/></label>}
    <span className="pfa-szl">Your share of the market's volume</span>
    <div className="seg sm" id="pfa-share">{SHARES.map(v => <button key={v} type="button" data-v={v} className={z.share === v ? "on" : ""} aria-pressed={z.share === v} onClick={() => z.set({ share: v })}>{v}%</button>)}</div>
    <Info label="Your share of the market's volume">Other people trade too, so you rarely get every lot that trades. 100% counts every traded lot as yours — the quickest it could be.
      10% is a careful choice: one lot in ten is yours, so filling takes ten times as long. It changes the fill times and the "fills fast" check; the best premium stays the same,
      because every premium slows down alike.</Info></div>);
}
function Cell({ s, has, busy, onOpen, id }) {
  const z = useContext(SizeCtx);
  if (s && s.stopped) return <span className="pfa-na pfa-stop" id={id} title={s.why || ""}>No weekly now<small>stopped {monYr(s.stopped)}</small></span>;
  if (!has) return <span className="pfa-na">—</span>;
  if (!s) return <span className={`pfa-na ${busy ? "pfa-wait" : ""}`}>{busy ? "Working out…" : "Not worked out yet"}</span>;
  if (s.none || s.best == null) return <span className="pfa-na" title={s.why || ""}>No premium found</span>;
  const n = s.n || 3, at = cellAt(s, z), tip = `Best now ${rupee(s.best)} · best over all history ${rupee(s.best_whole)} · ${at.ok} of ${n} checks pass`;
  return (<button type="button" className="pfa-cell" id={id} onClick={onOpen} title={tip}>
    <b>{rupee(s.best)}</b>
    <span className="pfa-dots" aria-label={`${at.ok} of ${n} checks pass`}>{Array.from({ length: n }, (_, k) => <i key={k} className={k < at.ok ? "y" : ""}/>)}<small>{at.ok}/{n}</small></span>
    {at.secs != null && <small className="pfa-cfill">{lotsTxt(z.lots)} in {dur(at.secs)}</small>}
    {s.ended && <em>ended {monYr(s.to)}</em>}</button>);
}

export function PremiumApp() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [f, setF] = useState("all"), [q, setQ] = useState("");
  const [size, setSize] = useState(sizeNow), z = { ...size, set: x => setSize(o => { const v = { ...o, ...x }; try { localStorage.setItem(SIZE_KEY, JSON.stringify(v)); } catch (e) { /* private window */ } return v; }) };
  const [form, setForm] = useState(false), [open, setOpen] = useState(null), [run, setRun] = useState(null), [runs, setRuns] = useState([]);
  const load = () => Promise.all([api("/api/pf/list"), api("/api/pf/runs")]).then(([a, b]) => { setD(a); setRuns(b); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  const busy = d && d.job && ["queued", "running"].includes(d.job.status);
  const runBusy = runs.some(r => ["queued", "running"].includes(r.status));
  useEffect(() => { if (!busy && !runBusy) return undefined; const t = setInterval(load, 4000); return () => clearInterval(t); }, [busy, runBusy]);
  const refresh = () => api("/api/pf/refresh", { method: "POST" }).then(load).catch(e => setErr(e.message));
  if (!d) return err ? <p className="err" id="pfa-err">{err}</p> : <div className="card c-pad muted" id="pfa-loading">Getting the scripts ready…</div>;
  const all = d.scripts, cnt = k => (k === "all" ? all.length : all.filter(s => s.grp === k).length);
  const shown = all.filter(s => (f === "all" || s.grp === f) && (!q || `${s.idx} ${s.name}`.toLowerCase().includes(q.toLowerCase())));
  const cells = all.flatMap(s => COLS.filter(([k]) => live(s, k)).map(([k, cp]) => s.cells[`${k}_${cp}`]));
  const done = cells.filter(c => c && !c.none && c.best != null), pass = done.filter(c => cellAt(c, z).ok === (c.n || 3)).length;
  const last = all.flatMap(s => Object.values(s.cells).map(c => c.at)).filter(Boolean).sort().pop();
  return (<SizeCtx.Provider value={z}><div className="pfa" id="pfa">
    <header className="pfa-band">
      <div className="pfa-band-t"><span className="pfa-eyebrow">Options</span><h3>Premium Finder</h3>
        <span className="pfa-sub">The best premium to trade for every script with options — fills your lots fast, moves with the index, does not hunt the stop loss.</span></div>
      <div className="pfa-band-a">
        <button type="button" className="pfa-btn" id="pfa-refresh" onClick={refresh} disabled={busy} title="Work every script out again from the stored data">{busy ? "Updating…" : "Refresh"}</button>
        <button type="button" className="primary" id="pfa-open" onClick={() => setForm(true)}>Premium Finder</button></div>
    </header>
    {err && <p className="err">{err}</p>}
    <div className="pfa-kpis" id="pfa-kpis">
      <div className="pfa-k"><span>Scripts with options</span><b>{all.length}</b><small>{all.filter(s => live(s, "weekly") && live(s, "monthly")).length} with weekly and monthly</small></div>
      <div className="pfa-k"><span>Best premiums worked out</span><b>{done.length}<i> / {cells.length}</i></b><small>weekly and monthly · CE and PE</small></div>
      <div className="pfa-k ok"><span>Pass every check</span><b>{pass}</b><small>liquid · tracks the index · no stop-loss hunting</small></div>
      <div className="pfa-k"><span>Updated</span><b className="sm">{last ? fmtDT(last) : "—"}</b><small>{busy ? "updating now" : "after every data update"}</small></div>
    </div>
    {busy && <div className="pfa-job" id="pfa-job" role="status"><div><b>Working out the best premiums</b><span>{d.job.message || "waiting to start"}</span></div>
      <div className="pfa-bar"><i style={{ width: `${Math.round(100 * (d.job.progress || 0))}%` }}/></div></div>}
    <div className="card pfa-tcard">
      <div className="pfa-tools">
        <div className="seg" id="pfa-filter">{FILTERS.map(([k, l]) => <button key={k} type="button" data-v={k} className={f === k ? "on" : ""} onClick={() => setF(k)}>{l} <span className="pfa-n">{cnt(k)}</span></button>)}</div>
        <input type="search" id="pfa-q" placeholder="Search a script" value={q} onChange={e => setQ(e.target.value)} aria-label="Search a script"/>
        <Info label="How the best premium is chosen" wide>Every stored day and minute of each expiry is read. For each premium it measures how fast your lots fill,
          how closely it moves with the index and its futures, and whether it falls faster than it rises (stop-loss hunting). The best premium is the most
          liquid one that also follows the index and does not hunt the stop loss — profit plays no part. The latest six months decide; the best over all
          history is shown on hover. An expiry that has stopped (BANKNIFTY weekly since Nov 2024) gets no best premium.</Info>
      </div>
      <SizeBar/>
      <div className="tw"><table className="pfa-t" id="pfa-t">
        <colgroup><col className="pfa-c0"/>{COLS.map(([k, cp]) => <col key={k + cp}/>)}<col className="pfa-c5"/></colgroup>
        <thead><tr><th>Script</th>{COLS.map(([k, cp]) => <th key={k + cp} className="c">{KN[k]} {cp}</th>)}<th className="r">Data up to</th></tr></thead>
        <tbody>{shown.map(s => <tr key={s.idx} data-idx={s.idx}>
          <td><div className="pfa-sym"><b>{s.idx}</b><span className={`pfa-g g-${s.grp}`}>{GRP[s.grp]}</span></div>
            {s.name !== s.idx && <small className="muted">{s.name}</small>}{!live(s, "weekly") && <small className="muted">monthly only</small>}</td>
          {COLS.map(([k, cp]) => <td key={k + cp} className="c"><Cell s={s.cells[`${k}_${cp}`]} has={s[k]} busy={busy} id={`pfa-${s.idx}-${k}-${cp}`}
            onOpen={() => setOpen({ idx: s.idx, kname: k, cp })}/></td>)}
          <td className="muted small r">{day(s.opt_last)}{s.stale && !busy ? <div className="pfa-stale">newer data — Refresh</div> : null}</td></tr>)}
          {!shown.length && <tr><td colSpan={6} className="muted">{all.length ? "No script matches." : "No script has options stored yet."}</td></tr>}</tbody></table></div>
      <p className="pfa-key muted small"><span className="pfa-dots"><i className="y"/></span> a check passes · click a premium for its graphs · the best now comes from the latest six months</p>
    </div>
    <div className="card c-pad" id="pfa-runs">
      <div className="c-h"><h4 style={{ margin: 0 }}>Your searches</h4><span className="muted small">your own script, CE / PE, premiums and lots</span></div>
      {runs.length ? <div className="tw"><table className="pfa-rt"><thead><tr><th>Search</th><th>Script</th><th>Option</th><th>Premiums</th><th>Result</th><th/></tr></thead>
        <tbody>{runs.map(r => <tr key={r.id} data-id={r.id}><td className="muted">P{r.id} · {fmtDT(r.at)}</td><td><b>{r.script}</b></td><td>{r.cp === "both" ? "CE and PE" : r.cp}</td>
          <td>{r.range && r.range[0] ? `₹${r.range[0]} – ₹${r.range[1]} · step ${r.range[2]}` : "automatic"}</td>
          <td className="pfa-rmsg">{["queued", "running"].includes(r.status) ? <span className="chip run">{r.status === "queued" ? "Waiting" : `Running ${Math.round(100 * (r.progress || 0))}%`}</span>
            : r.status === "done" ? r.message : <span className="chip bad">{r.message || r.status}</span>}</td>
          <td className="pfa-ract"><button type="button" className="pfa-btn sm" onClick={() => setRun(r.id)} disabled={r.status === "failed" || r.status === "cancelled"}>Open</button>
            <button type="button" className="pfa-del" title="Delete this search" aria-label="Delete this search"
              onClick={() => api(`/api/pf/runs/${r.id}/delete`, { method: "POST" }).then(load)}>×</button></td></tr>)}</tbody></table></div>
        : <p className="muted small" style={{ margin: 0 }}>None yet — press <b>Premium Finder</b> to search a script with your own premiums.</p>}
    </div>
    {form && <FinderForm scripts={all} max={d.max_values} onClose={() => setForm(false)} onStarted={id => { setForm(false); setRun(id); load(); }}/>}
    {open && <BestModal o={open} onClose={() => setOpen(null)}/>}
    {run && <RunModal id={run} onClose={() => { setRun(null); load(); }}/>}
  </div></SizeCtx.Provider>);
}

function Modal({ title, sub, onClose, wide, full, children, foot, id }) {
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  useEffect(() => { if (!full) return undefined; const b = document.body.style.overflow; document.body.style.overflow = "hidden"; return () => { document.body.style.overflow = b; }; }, [full]);
  return (<div className={`modal-back ${full ? "pfa-fullb" : ""}`} onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className={`modal ${wide ? "wide" : ""} ${full ? "pfa-full" : ""}`} role="dialog" aria-modal="true" id={id}>
      <div className="modal-h"><h3>{title}{sub && <small className="pfa-msub">{sub}</small>}</h3><button type="button" className="pfa-x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">{children}</div>{foot && <div className="modal-f">{foot}</div>}</div></div>);
}

function FinderForm({ scripts, max, onClose, onStarted }) {
  const [idx, setIdx] = useState(scripts[0] ? scripts[0].idx : ""), [cp, setCp] = useState("both"), [kinds, setKinds] = useState(null);
  const [auto, setAuto] = useState(true), [a, setA] = useState(""), [b, setB] = useState(""), [st, setSt] = useState("");
  const [lots, setLots] = useState("10"), [side, setSide] = useState("buy"), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const sc = scripts.find(s => s.idx === idx) || {}, avail = sc.idx ? ["weekly", "monthly"].filter(k => live(sc, k)) : [];
  const ks = (kinds || avail).filter(k => avail.includes(k)), n = countOf(+a, +b, +st);
  const rangeErr = auto ? "" : !(+a > 0 && +b > 0 && +st > 0) ? "Give from, to and step" : +b <= +a ? "To must be above From" : n > max ? `${n} premiums — at most ${max}; make the step bigger` : n < 2 ? "At least 2 premiums" : "";
  const go = () => {
    setBusy(true); setErr("");
    api("/api/pf/run", { method: "POST", json: { script: idx, cp, kinds: ks, lots: +lots || 10, side, ...(auto ? {} : { from: +a, to: +b, step: +st }) } })
      .then(r => onStarted(r.id)).catch(e => { setErr(e.message); setBusy(false); });
  };
  const groups = Object.keys(GRP).map(g => [g, scripts.filter(s => s.grp === g)]).filter(([, l]) => l.length);
  return (<Modal title="Premium Finder" sub="Search one script with your own premiums" onClose={onClose} id="pfa-form"
    foot={<><button type="button" className="pfa-btn" onClick={onClose}>Cancel</button><button type="button" className="primary" id="pfa-go" onClick={go}
      disabled={busy || !idx || !ks.length || !!rangeErr || !(+lots > 0)}>{busy ? "Starting…" : "Find the best premium"}</button></>}>
    <div className="pfa-f">
      <label className="pfa-fl"><span><i>1</i>Script</span>
        <select id="pfa-f-script" value={idx} onChange={e => { setIdx(e.target.value); setKinds(null); }}>
          {groups.map(([g, l]) => <optgroup key={g} label={g === "index" ? "Indices" : g === "stock" ? "Stocks" : "Commodities"}>
            {l.map(s => <option key={s.idx} value={s.idx}>{s.idx}{s.name !== s.idx ? ` · ${s.name}` : ""}{!live(s, "weekly") ? " (monthly only)" : ""}</option>)}</optgroup>)}</select></label>
      <div className="pfa-fl"><span><i>2</i>Option</span>
        <div className="seg" id="pfa-f-cp">{[["CE", "CE"], ["PE", "PE"], ["both", "CE and PE"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={cp === k ? "on" : ""} onClick={() => setCp(k)}>{l}</button>)}</div></div>
      <div className="pfa-fl"><span><i>3</i>Expiry</span>
        <div className="seg" id="pfa-f-kind">{["weekly", "monthly"].map(k => <button key={k} type="button" data-v={k} disabled={!avail.includes(k)} className={ks.includes(k) ? "on" : ""}
          title={avail.includes(k) ? "" : `No ${k} options stored for ${idx}`}
          onClick={() => setKinds(ks.includes(k) ? ks.filter(x => x !== k) : [...ks, k])}>{KN[k]}</button>)}</div>
        {!avail.includes("weekly") && <small className="muted">{idx} has monthly options only{sc.weekly ? " now (its weekly options stopped)" : ""}.</small>}</div>
      <div className="pfa-fl"><span><i>4</i>Premiums to test</span>
        <div className="seg" id="pfa-f-auto">{[[true, "Automatic"], [false, "I choose"]].map(([k, l]) => <button key={l} type="button" data-v={String(k)} className={auto === k ? "on" : ""} onClick={() => setAuto(k)}>{l}</button>)}</div>
        {auto ? <small className="muted">About 30 round premiums from far out of the money up to just above the money — worked out for each expiry and side.</small>
          : <div className="pfa-rng"><label>From ₹<input id="pfa-f-from" type="number" min="0" value={a} onChange={e => setA(e.target.value)}/></label>
            <label>To ₹<input id="pfa-f-to" type="number" min="0" value={b} onChange={e => setB(e.target.value)}/></label>
            <label>Step ₹<input id="pfa-f-step" type="number" min="0" value={st} onChange={e => setSt(e.target.value)}/></label>
            <span className={rangeErr ? "pfa-bad" : "pfa-okn"} id="pfa-f-n">{rangeErr || `${n} premiums (up to ${max})`}</span></div>}</div>
      <div className="pfa-fl two"><label><span><i>5</i>Lots to fill</span><input id="pfa-f-lots" type="number" min="1" value={lots} onChange={e => setLots(e.target.value)}/></label>
        <div><span><i>6</i>You will</span><div className="seg" id="pfa-f-side">{[["buy", "Buy"], ["sell", "Sell"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={side === k ? "on" : ""} onClick={() => setSide(k)}>{l}</button>)}</div></div></div>
      {err && <p className="err" id="pfa-f-err">{err}</p>}
      <p className="muted small" style={{ margin: 0 }}>Every stored day and minute of {idx} is read by the fast engine — usually under a minute.</p>
    </div></Modal>);
}

function BestModal({ o, onClose }) {
  const [r, setR] = useState(null), [err, setErr] = useState("");
  useEffect(() => { api(`/api/pf/best/${o.idx}/${o.kname}/${o.cp}`).then(x => setR(x.report)).catch(e => setErr(e.message)); }, []);
  return (<Modal full title={`${o.idx} · ${KN[o.kname]} ${o.cp}`} sub="the best premium and why" onClose={onClose} id="pfa-best">
    {err ? <p className="err">{err}</p> : !r ? <p className="muted">Loading…</p> : <PfReport rep={r} mine/>}</Modal>);
}

function RunModal({ id, onClose }) {
  const [r, setR] = useState(null), [err, setErr] = useState(""), [tab, setTab] = useState(0);
  useEffect(() => {
    let t = null, live = true;
    const get = () => api(`/api/pf/runs/${id}`).then(x => { if (!live) return; setR(x); if (["queued", "running"].includes(x.status)) t = setTimeout(get, 1500); }).catch(e => setErr(e.message));
    get(); return () => { live = false; clearTimeout(t); };
  }, [id]);
  const reps = ((r && r.result && r.result.pfmkt) || []).filter(x => !x.none);
  const none = ((r && r.result && r.result.pfmkt) || []).filter(x => x.none);
  const p = r ? r.strategy || {} : {};
  return (<Modal full title={r ? `P${id} · ${p.script}` : `P${id}`} sub={r && r.status === "done" ? r.message : ""} onClose={onClose} id="pfa-run">
    {err ? <p className="err">{err}</p> : !r ? <p className="muted">Loading…</p>
      : ["queued", "running"].includes(r.status) ? <div className="pfa-job" id="pfa-run-job"><div><b>{r.status === "queued" ? "Waiting to start" : "Reading every stored day and minute"}</b>
          <span>{r.message || ""}</span></div><div className="pfa-bar"><i style={{ width: `${Math.round(100 * (r.progress || 0))}%` }}/></div></div>
      : r.status !== "done" ? <p className="err">{r.message || "This search did not finish."}</p>
      : !reps.length ? <p className="muted">No premium found. {none.map(x => x.why).join(" · ")}</p>
      : <>{reps.length > 1 && <div className="seg" id="pfa-run-tabs">{reps.map((x, k) => <button key={k} type="button" className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
          {x.label} <span className="pfa-n">{x.best != null ? rupee(x.best) : "—"}</span></button>)}</div>}
        {none.length > 0 && <p className="muted small" style={{ margin: 0 }}>{none.map(x => x.why).join(" · ")}</p>}
        <PfReport rep={reps[Math.min(tab, reps.length - 1)]} key={tab}/></>}
  </Modal>);
}

// ── one expiry and side: the best premium, the four checks, four graphs and the comparison table
const PARTS = [["fill", "Liquidity"], ["track", "Tracks index"], ["hunt", "Stop loss"]];
export function PfReport({ rep: rep0, mine }) {                                              // mine = the shared table's report: your lots, not the engine's 10
  const z = useContext(SizeCtx), lots = mine ? z.lots : rep0.ref_lots || 10, rep = repAt(rep0, lots, z.share);
  const [per, setPer] = useState("recent");
  const key = per === "recent" ? "best" : "best_whole", pick = per === "recent" ? rep.best : rep.best_whole;
  const rows = rep.rows.map(r => ({ premium: r.premium, g: r[per === "recent" ? "recent" : "whole"] || (per === "recent" ? r.whole : null), s: r[key] || {} })).filter(r => r.g);
  const bestRow = rep.rows.find(r => r.premium === rep.best), parts = rep.parts || {};
  return (<div className="pfa-rep" id="pfa-rep" data-best={rep.best ?? ""}>
    <div className="pfa-hero">
      <div className="pfa-hero-l">
        <span className="pfa-eyebrow">{rep.idx} · {rep.label} · {rep.side === "sell" ? "sell" : "buy"}</span>
        <b className="pfa-big" id="pfa-big">{rupee(rep.best)}</b>
        {rep.fill && <span className="pfa-fillt" id="pfa-fillt">{rep.fill}</span>}
        <span className="muted small">the best premium now · latest six months</span>
        <span className="pfa-hist">Over all history: <b id="pfa-whole">{rupee(rep.best_whole)}</b></span>
        {rep.ended && <span className="chip wait" id="pfa-ended">{rep.kname} options ended {monYr(rep.to)}</span>}</div>
      <div className="pfa-hero-m"><Checks items={rep.checks}/><p className="muted small" style={{ margin: 0 }}>{rep.why}</p></div>
      <div className="pfa-hero-r" id="pfa-parts">
        {PARTS.map(([k, l]) => <div key={k} className="pfa-pt" data-k={k}><span>{l}</span><i><em style={{ width: `${parts[k] || 0}%` }}/></i><b>{parts[k] ?? "—"}</b></div>)}</div>
    </div>
    <div className="pfa-rbar">
      <div className="seg sm" id="pfa-per">{[["recent", "Latest 6 months"], ["whole", "All history"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={per === k ? "on" : ""} onClick={() => setPer(k)}>{l}</button>)}</div>
      <span className="muted small">{day(per === "recent" ? rep.since : rep.from)} – {day(rep.to)} · {fmtN(rep.days)} stored days read in all · {rep.values.length} premiums ₹{rep.range.from} – ₹{rep.range.to}, step ₹{rep.range.step}
        {rep.range.atm ? ` · the at-the-money premium is about ₹${Math.round(rep.range.atm)}` : ""}</span></div>
    <SizeBar lots={mine ? 0 : lots}/>
    {rows.length < 2 ? <p className="muted">Not enough market data in this period to draw the graphs.</p> : <div className="pfa-grid">
      <FillChart rows={rows} pick={pick} lots={lots} share={z.share}/>
      <div className="card c-pad pfa-gc" id="pfa-g-track"><GHead t="Moves with the index" i="How closely the premium follows the index and its futures, minute by minute (100 % = always together). Higher is better."/>
        <LineChart id="pfa-c-track" rows={rows} unit="%" max={100} label="Moves with the index and futures by premium"
          series={[{ label: "with the index", color: "var(--c1)", get: r => r.g.corr }, { label: "with the futures", color: "var(--c2)", get: r => r.g.corr_f, dash: true }]}
          tip={r => ({ title: `₹${r.premium} premium${r.premium === pick ? " · the best" : ""}`, rows: [["Moves with the index", `${r.g.corr ?? "—"}%`],
            ["Moves with the futures", `${r.g.corr_f ?? "—"}%`], ["Minutes stuck while the index moved", r.g.stuck != null ? `${r.g.stuck}%` : "—"], ["One minute late", r.g.late != null ? `${r.g.late}%` : "—"]] })}/></div>
      <div className="card c-pad pfa-gc" id="pfa-g-updown"><GHead t="Up vs down for 100 index points" i={`Rupees the premium gains when the index moves ${rep.side === "sell" ? "against the option" : "its way"} by 100 points, against what it loses when the index turns. Losing much more than it gains = it hunts the stop loss.`}/>
        <LineChart id="pfa-c-updown" rows={rows} unit="" label="Rupees gained and lost for 100 index points by premium"
          series={[{ label: "gains when the index helps", color: "var(--long)", bar: true, get: r => r.g.with }, { label: "loses when it turns", color: "var(--short)", bar: true, get: r => r.g.against }]}
          tip={r => ({ title: `₹${r.premium} premium${r.premium === pick ? " · the best" : ""}`, rows: [["Gains when the index helps", r.g.with != null ? `₹${r.g.with}` : "—"],
            ["Loses when it turns", r.g.against != null ? `₹${r.g.against}` : "—"], ["Falls ÷ rises", r.g.ratio != null ? `${r.g.ratio}× ${r.g.ratio <= 1.1 ? "· fair" : "· hunts the stop loss"}` : "—"]] })}/></div>
      <PlaceChart rep={rep} per={per} rows={rows} pick={pick}/>
    </div>}
    <CmpTable rows={rows} pick={pick} lots={lots} share={z.share}/>
  </div>);
}
const GHead = ({ t, i }) => <div className="pfa-gh"><h4>{t}</h4><Info label={t}>{i}</Info></div>;

// time to fill your lots: seconds on a log scale (under a second … over 10 minutes), the minute line dashed
function FillChart({ rows, pick, lots, share }) {
  const n = rows.length, secs = r => secsOf(r.g.lpm, lots, share) ?? 3600, lo = 0.1, hi = 3600;
  const ticks = [[0.1, "0.1 s"], [1, "1 s"], [10, "10 s"], [60, "1 min"], [600, "10 min"], [3600, "1 h+"]];
  const draw = (W, H, hv) => { const X = i => colX(i, n, W), Y = v => PAD.t + (H - PAD.t - PAD.b) * (1 - (Math.log10(Math.min(hi, Math.max(lo, v))) + 1) / (Math.log10(hi) + 1));
    const bw = Math.max(3, Math.min(26, (W - PAD.l - PAD.r) / n * 0.72));
    return (<>{ticks.map(([v, l]) => <g key={v}><line x1={PAD.l} x2={W - PAD.r} y1={Y(v)} y2={Y(v)} stroke="var(--b1)" strokeDasharray={v === 60 ? "6 3" : "3 4"} strokeWidth={v === 60 ? 1.5 : 1}/>
      <text x={PAD.l - 8} y={Y(v) + 4} textAnchor="end" fontSize="12" fill="var(--t2)">{l}</text></g>)}{xLabels(n, W, i => `₹${rows[i].premium}`, H)}
      {rows.map((r, i) => { const y = Y(secs(r)); return <rect key={i} x={X(i) - bw / 2} y={y} width={bw} height={Math.max(1, Y(lo) - y)} rx="3"
        fill={r.premium === pick ? "var(--long)" : "var(--c1)"} opacity={hv == null || hv === i ? 1 : 0.55}/>; })}</>); };
  const tip = i => { const r = rows[i]; return { title: `₹${r.premium} premium${r.premium === pick ? " · the best" : ""}`, rows: [[`${lotsTxt(lots)} fill in`, secsTxt(secs(r))],
    ["Lots traded a minute (usual)", fmtN(r.g.lpm)], ["A slow minute (1 in 4)", fmtN(r.g.lpm_lo)], ["Minutes with a trade", `${r.g.traded}%`], r.g.oi != null ? ["Open interest (lots)", fmtN(r.g.oi)] : null] }; };
  return (<div className="card c-pad pfa-gc" id="pfa-g-fill"><GHead t={`How fast your ${lotsTxt(lots)} fill`} i={`From the lots traded each minute at that premium${share < 100 ? `, when ${share}% of them are yours` : ""}. Shorter is better; under the dashed line = within a minute.`}/>
    <HoverChart id="pfa-c-fill" label={`Time to fill ${lotsTxt(lots)} by premium`} n={n} tip={tip} draw={draw}/>
    <Legend items={[{ label: "time to fill", color: "var(--c1)", bar: true }, ...(pick != null ? [{ label: "the best premium", color: "var(--long)", bar: true }] : []), { label: "one minute", color: "var(--t3)", dash: true }]}/></div>);
}

// where the liquidity lies: lots a minute by strike place (ITM … ATM … OTM) or by premium
function PlaceChart({ rep, per, rows, pick }) {
  const [by, setBy] = useState("place");
  const pk = per === "recent" ? "recent" : "whole";
  const items = by === "premium" ? rows.map(r => ({ key: r.premium, label: `₹${r.premium}`, g: r.g, hi: r.premium === pick }))
    : (rep.places || []).map(x => ({ key: x.off, label: posTxt(x.off), g: x[pk] || (pk === "recent" ? x.whole : null), place: true })).filter(x => x.g && Math.abs(x.key) <= 20);
  const ok = items.filter(it => it.g);
  const head = <div className="pfa-gh"><h4>Where the liquidity lies</h4>
    <div className="seg sm" id="pfa-place-by">{[["place", "By strike"], ["premium", "By premium"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={by === k ? "on" : ""} onClick={() => setBy(k)}>{l}</button>)}</div>
    <Info label="Where the liquidity lies">Lots traded a minute at each strike (in the money, at the money, out of the money) or each premium. The tallest bars are where your orders fill best.</Info></div>;
  if (ok.length < 2) return <div className="card c-pad pfa-gc" id="pfa-g-place">{head}<p className="muted small">Not enough market data.</p></div>;
  const n = ok.length, y1 = niceMax(Math.max(1, ...ok.map(it => it.g.lpm || 0)) * 1.05);
  const peak = ok.reduce((a, it) => ((it.g.lpm || 0) > (a.g.lpm || 0) ? it : a), ok[0]);
  const draw = (W, H, hv) => { const X = i => colX(i, n, W), Y = v => PAD.t + (H - PAD.t - PAD.b) * (1 - v / y1), bw = Math.max(3, Math.min(26, (W - PAD.l - PAD.r) / n * 0.72));
    return (<>{yGrid(tickList(0, y1), Y, W, v => fmtN(Math.round(v * 10) / 10))}{xLabels(n, W, i => ok[i].label, H)}
      {ok.map((it, i) => <rect key={it.key} x={X(i) - bw / 2} y={Y(it.g.lpm || 0)} width={bw} height={Math.max(1, Y(0) - Y(it.g.lpm || 0))} rx="3"
        fill={it.hi ? "var(--long)" : it.place && it.key === 0 ? "var(--c2)" : "var(--c1)"} opacity={hv == null || hv === i ? 1 : 0.55}/>)}</>); };
  const tip = i => { const it = ok[i], g = it.g; return { title: it.place ? `${it.label} · premium about ₹${fmtN(g.premium)}` : `${it.label} premium${it.hi ? " · the best" : ""}`, rows: [
    ["Lots traded a minute (usual)", fmtN(g.lpm)], ["A slow minute (1 in 4)", fmtN(g.lpm_lo)], ["Minutes with a trade", `${g.traded}%`],
    it.place ? null : ["Usually sits at", posTxt(Math.round(g.place))], ["Moves with the index", g.corr != null ? `${g.corr}%` : "—"], g.oi != null ? ["Open interest (lots)", fmtN(g.oi)] : null] }; };
  return (<div className="card c-pad pfa-gc" id="pfa-g-place">{head}
    <HoverChart id="pfa-c-place" label="Lots traded a minute" n={n} tip={tip} draw={draw}/>
    <Legend items={[{ label: "lots traded a minute", color: "var(--c1)", bar: true }, ...(by === "place" ? [{ label: "at the money", color: "var(--c2)", bar: true }] : pick != null ? [{ label: "the best premium", color: "var(--long)", bar: true }] : [])]}/>
    <p className="muted small" style={{ margin: 0 }}>Most traded: <b>{peak.label}</b> · {fmtN(peak.g.lpm)} lots a minute.</p></div>);
}

function CmpTable({ rows, pick, lots, share }) {
  const ref = useRef(null);
  useEffect(() => { const box = ref.current, el = box && box.querySelector("tr.pfa-pick");     // inside the table only — the window stays put
    if (el) box.scrollTop = Math.max(0, el.offsetTop - box.clientHeight / 2); }, [pick]);
  return (<div className="card c-pad" id="pfa-cmp"><div className="pfa-gh"><h4>Every premium side by side</h4><span className="muted small">the best one highlighted · a dash = left out (fills too slowly or does not follow the index)</span></div>
    <div className="tw pfa-cmpw" ref={ref}><table className="pfa-ct"><thead><tr><th>Premium</th><th className="r" title="Lots in an average minute against the most liquid premium tried (100 = the most liquid)">Liquidity</th><th className="r">{lotsTxt(lots)} fill in</th><th className="r">Lots a minute</th>
      <th className="r">Minutes traded</th><th className="r">With index</th><th className="r">With futures</th><th className="r">Falls ÷ rises</th><th className="r">₹ for 100 points</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.premium} className={r.premium === pick ? "pfa-pick" : r.s.score == null ? "pfa-out" : ""} data-p={r.premium}>
        <td><b>₹{r.premium}</b>{r.premium === pick && <span className="chip ok pfa-tag">best</span>}</td><td className="r">{r.s.score != null ? Math.round(r.s.score) : "—"}</td>
        <td className="r">{secsTxt(secsOf(r.g.lpm, lots, share))}</td><td className="r">{fmtN(r.g.lpm)}</td><td className="r">{r.g.traded}%</td>
        <td className="r">{r.g.corr ?? "—"}%</td><td className="r">{r.g.corr_f ?? "—"}%</td><td className="r">{r.g.ratio != null ? `${r.g.ratio}×` : "—"}</td>
        <td className="r">{r.g.per100 != null ? `₹${r.g.per100}` : "—"}</td></tr>)}</tbody></table></div></div>);
}
