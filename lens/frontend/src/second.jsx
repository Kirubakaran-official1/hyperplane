// A second script for the research (owner 2026-12-16: "bring the parent index along with the research … a button before all the research —
// optimization, mutation, adjustment and the deep research … I choose the additional index, the stock or any script … only a few conditions,
// not entirely … for an index explain spot or future; for a stock only the spot … the research starts where the second script's data starts").
// SecondPick = the choice before a research starts (Optimizer: genetic optimization, genetic mutation, adjustment research's Mutation, the
// non-correlated finder; the LENS Agent's card); SecondCard = what the research did with it (result pages). The rules live in
// backend app/second.py; the engines add at most `max` conditions reading it, each kept only when it helps.
import React, { useEffect, useMemo, useState } from "react";
import { api, Info } from "./ui.jsx";
import { fmtDay } from "./charts.jsx";

const KIND = { index: "Index", stock: "Stock", commodity: "Commodity" };
const SRC = { spot: "Spot", fut: "Futures" };
const day = d => d ? fmtDay(d) : "—";

export function SecondPick({ index, quantId, from, to, value, onChange, onBad, note, id = "sec" }) {
  const [opts, setOpts] = useState(null), [open, setOpen] = useState(false), [q, setQ] = useState(""), [chk, setChk] = useState(null), [err, setErr] = useState("");
  useEffect(() => { let live = true; setOpts(null);
    api(`/api/second/options?index=${encodeURIComponent(index)}`).then(r => live && setOpts(r)).catch(e => live && setErr(e.message)); return () => { live = false; }; }, [index]);
  const row = opts && value ? opts.scripts.find(x => x.script === value.script) : null;
  const parent = opts ? opts.scripts.find(x => x.parent) : null;
  const srcs = value ? (value.sources || ["spot"]) : [], pmax = (opts && opts.pct_max) || 40;
  // the exact research period (the server's own rule: where the data of every ticked price line is complete + its indicators' history)
  useEffect(() => {
    if (!value) { setChk(null); setErr(""); onBad && onBad(""); return undefined; }
    let live = true; setChk(null); setErr("");
    api("/api/second/check", { method: "POST", json: { second: value, ...(quantId ? { quant_id: quantId } : { index }), ...(from ? { period_from: from } : {}), ...(to ? { period_to: to } : {}) } })
      .then(r => { if (live) { setChk(r); onBad && onBad(""); } }).catch(e => { if (live) { setErr(e.message); onBad && onBad(e.message); } });
    return () => { live = false; };
  }, [value && value.script, value && srcs.join(","), quantId, index, from, to]);
  const list = useMemo(() => !opts ? [] : opts.scripts.filter(x => !q || `${x.script} ${x.name}`.toLowerCase().includes(q.toLowerCase())).slice(0, 80), [opts, q]);
  // a new script: every price line it has ticked (an index: spot + futures; a stock / a commodity: its one line), the share kept
  const choose = x => { onChange({ script: x.script, sources: x.sources.map(s => s.key), pct: value && value.pct != null ? value.pct : ((opts && opts.pct) || 20) }); setOpen(false); setQ(""); };
  const tick = (k, on) => { const n = on ? [...new Set([...srcs, k])] : srcs.filter(x => x !== k); if (n.length) onChange({ ...value, sources: ["spot", "fut"].filter(x => n.includes(x)) }); };
  return <div className="card c-pad sec-card" id={`${id}-card`}>
    <div className="c-h"><h3>Second script <small className="muted">optional</small></h3>
      <Info label="What is a second script?">Another index, stock or commodity read alongside your quant to make it stronger — for example NIFTY for a BANKNIFTY quant
        (its parent index), or NIFTY for a stock. The research may add conditions that read it — in the entry, the exit or the adjustments — such as "NIFTY above its
        Super Trend" or "NIFTY up on the day", up to the share you set, each one only when it really helps on both the ranked and the unseen days. Your quant's own
        conditions stay its own, so the second script never takes over your quant. NSE / BSE quants read only NSE / BSE scripts and commodities only commodities. The
        research runs only on the days the second script's data covers.</Info>
      {value && <span className="row" style={{ gap: 6, marginLeft: "auto" }}>
        <button type="button" className="ghost sm" id={`${id}-change`} onClick={() => setOpen(!open)}>{open ? "Close the list" : "Change"}</button>
        <button type="button" className="ghost sm" id={`${id}-remove`} onClick={() => { onChange(null); setOpen(false); }}>Remove</button></span>}</div>
    {!value && !open && <div className="row sec-empty">
      <button type="button" className="sm" id={`${id}-add`} onClick={() => setOpen(true)}>+ Add a second script</button>
      {parent && <button type="button" className="fchip" id={`${id}-parent`} data-script={parent.script} onClick={() => choose(parent)}>
        {parent.script} <em>{opts && opts.kind === "stock" ? "its index" : "its parent"}</em></button>}
      <small className="muted">None: the research reads only {index}.</small></div>}
    {open && <div className="sec-pick">
      <input type="search" id={`${id}-q`} placeholder={`Search ${opts ? opts.scripts.length : ""} ${opts && opts.kind === "commodity" ? "commodities" : "NSE / BSE scripts — index or stock"}`} value={q} onChange={e => setQ(e.target.value)} autoFocus/>
      <div className="sec-list" id={`${id}-list`}>{!opts ? <span className="muted small">{err || "Getting the scripts…"}</span> : !list.length ? <span className="muted small">No script matches.</span>
        : list.map(x => <button key={x.script} type="button" className={`sec-opt ${value && value.script === x.script ? "on" : ""}`} data-script={x.script} onClick={() => choose(x)}>
          <b>{x.script}</b><span className="chip">{KIND[x.kind]}</span>{x.parent && <span className="chip sec-par">{opts.kind === "stock" ? "its index" : "parent"}</span>}
          <small className="muted">{x.sources.map(s => `${SRC[s.key]} ${day(s.from)} →`).join(" · ")}</small></button>)}</div></div>}
    {value && row && <div className="sec-set">
      <div className="sec-line"><span className="muted small">Script</span><b id={`${id}-name`}>{row.script}</b><span className="chip">{KIND[row.kind]}</span>
        {row.parent && <span className="chip sec-par">{opts.kind === "stock" ? "its index" : "parent"}</span>}</div>
      <div className="sec-line" id={`${id}-src`}><span className="muted small">Use</span>
        {[["spot", row.kind === "stock" ? "Spot" : row.kind === "commodity" ? "Its price (near-month future)" : "Spot"], ["fut", "Futures"]].map(([k, l]) => {
          const s = row.sources.find(x => x.key === k), only = row.sources.length === 1;
          return <label key={k} className={`chk sec-chk ${s ? "" : "off"}`} data-src={k} title={s ? s.why : `${row.script} has no ${l.toLowerCase()} data here`}>
            <input type="checkbox" checked={!!s && srcs.includes(k)} disabled={!s || only || (srcs.length === 1 && srcs[0] === k)} onChange={e => tick(k, e.target.checked)}/>
            <span>{l}{s ? <small className="muted"> · from {day(s.from)}</small> : <small className="muted"> · {row.kind === "stock" ? "a stock: spot only" : row.kind === "commodity" ? "no spot for a commodity" : "not stored"}</small>}</span></label>; })}</div>
      <p className="note sec-words" id={`${id}-words`}>{row.sources.filter(s => srcs.includes(s.key)).map(s => s.words + (s.missing ? ` ${s.why}.` : "")).join(" ")}
        {srcs.length === 2 ? " With both ticked, the research may read either — and it starts where both are stored." : ""}</p>
      <div className="sec-line"><span className="muted small">Share</span>
        <input type="range" className="sec-range" id={`${id}-pct`} min="0" max={pmax} step="5" value={value.pct != null ? value.pct : 20}
          onChange={e => onChange({ ...value, pct: +e.target.value })} aria-label={`Share of the conditions that may read ${row.script}`}/>
        <b className="sec-pct" id={`${id}-pct-v`}>{value.pct != null ? value.pct : 20}%</b>
        <small className="muted">of the quant's conditions (entry, exit, adjustments) may read {row.script}</small>
        <Info label="Why a share, not more?">The second script is there to confirm your quant, not to replace it: too many conditions from it would make it decide every trade.
          The research may add conditions on {row.script} until they are this share of all the quant's conditions — fewer, or none, when they do not help. Your quant's own
          conditions on {row.script} are not counted. 0% = it adds none.</Info></div>
      <p className={`note sec-period ${chk && chk.cut ? "warn" : ""}`} id={`${id}-period`}>{err ? <span className="down">{err}</span>
        : !chk ? "Working out the research period…"
          : chk.cut ? <>Research period <b>{day(chk.from)} → {day(chk.to)}</b> instead of {day(chk.was[0])} → {day(chk.was[1])}: {chk.why.replace(/^Research period [^:]+: /, "")}.</>
            : <>Research period <b>{day(chk.from)} → {day(chk.to)}</b> — inside {row.script}'s data, no change.</>}</p>
      {note && <p className="note" id={`${id}-note`}>{note}</p>}
    </div>}
  </div>;
}

// Which price line a search reads (owner 2026-12-31: "you always use only the spot … you can also use the future and combined, whichever brings the
// better output"): the index and its future together (the default) or one of them. A script with one line, or a future not stored for the whole
// period, shows why. value: "both" | "spot" | "fut" (backend engine/lines.py)
export function LinePick({ index, from, to, value, onChange, disabled, id = "ln" }) {
  const [r, setR] = useState(null);
  useEffect(() => { let live = true; setR(null); if (!index || !from || !to) return undefined;
    api(`/api/lines?index=${encodeURIComponent(index)}&from=${from}&to=${to}`).then(x => live && setR(x)).catch(() => live && setR(null)); return () => { live = false; }; }, [index, from, to]);
  const two = !r || r.lines.length > 1, nm = r && r.kind === "stock" ? "Stock" : "Index";
  useEffect(() => { if (r && r.lines.length < 2 && value !== "both") onChange("both"); }, [r]);
  return <div className="row ln-pick" id={`${id}-card`}><span className="muted small">Read prices from</span>
    {two ? <span className="seg">{[["both", `${nm} + future`], ["spot", `${nm} only`], ["fut", "Future only"]].map(([k, l]) =>
      <button key={k} type="button" id={`${id}-${k}`} disabled={disabled} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{l}</button>)}</span>
      : <b className="small" id={`${id}-one`}>{r.kind === "commodity" ? "Its near-month future" : `${nm} only`}</b>}
    <Info label="Read prices from">With both, every indicator the search tries is tried on the {nm.toLowerCase()} and on its future, and your own indicators are tried on the other one too. The one
      that gives the better result on the ranked and the unseen days stays. Volume (VWAP, MFI) is always read from the future, because an index has none. Only indicators that
      Quantman also has, with the same settings, are used.</Info>
    {r && r.why && <small className="muted" id={`${id}-why`}>{r.why}.</small>}</div>;
}

export function SecondCard({ s }) {
  if (!s) return null;
  const own = s.own || 0, conds = s.conds || [], added = conds.filter(c => !c.own), mine = conds.filter(c => c.own);
  const lines = (s.sources || (s.source ? [s.source] : ["spot"])).map(x => x === "fut" ? "futures" : "spot").join(" + ");
  return <div className="card c-pad sec-card" id="opt-second">
    <div className="c-h"><h3>Second script · {s.script} {s.kind === "index" ? lines : ""}</h3>
      {s.pct != null && <span className="chip">up to {s.pct}% of the conditions</span>}
      {s.n_all ? <span className="chip" id="opt-second-share">used {added.length} of {s.n_all} · {s.share}%</span> : null}
      <Info label="About the second script">The research could add conditions reading {s.script} up to {s.pct != null ? `${s.pct}%` : "the limit"} of all the quant's conditions
        (entry, exit, adjustments){own ? `, on top of the ${own} your quant already had` : ""}, each kept only when it helped on both the ranked and the unseen days. Everything
        was tested on the days {s.script}'s data covers.</Info></div>
    {s.cut && <p className="note warn" id="opt-second-period">Tested {fmtDay(s.from)} → {fmtDay(s.to)} instead of {fmtDay(s.was[0])} → {fmtDay(s.was[1])}: {String(s.why || "").replace(/^Research period [^:]+: /, "")}.</p>}
    {added.length ? <><p className="muted small" style={{ margin: "4px 0" }}>Added by the research — {added.length} of the quant's {s.n_all || "—"} conditions:</p>
      <ul className="sec-conds" id="opt-second-conds">{added.map((c, i) => <li key={i}><span className="chip">{c.where}</span>{c.text}</li>)}</ul></>
      : <p className="note" id="opt-second-none">{s.script} was tried, but none of its conditions helped on both the ranked and the unseen days — the research added none.</p>}
    {mine.length > 0 && <><p className="muted small" style={{ margin: "8px 0 4px" }}>Your quant's own conditions on {s.script} (not counted in the share):</p>
      <ul className="sec-conds mine" id="opt-second-own">{mine.map((c, i) => <li key={i}><span className="chip">{c.where}</span>{c.text}</li>)}</ul></>}
  </div>;
}

export const SEC_CSS = `
.sec-card .c-h h3 small{font-weight:500;font-size:12px;margin-left:6px}
.sec-empty{gap:10px;align-items:center;flex-wrap:wrap}.sec-empty .fchip em{font-style:normal;color:var(--t3);margin-left:4px;font-size:11.5px}
.ln-pick{gap:10px;align-items:center;flex-wrap:wrap}
.sec-pick{display:flex;flex-direction:column;gap:8px;margin-top:6px}.sec-pick input{max-width:420px}
.sec-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:6px;max-height:260px;overflow:auto;padding:2px}
.sec-opt{display:flex;flex-wrap:wrap;align-items:center;gap:6px;text-align:left;padding:8px 10px;border:1px solid var(--b1);border-radius:8px;background:var(--s1);color:var(--t1);cursor:pointer;font:inherit}
.sec-opt:hover,.sec-opt.on{border-color:var(--acc)}.sec-opt small{flex-basis:100%;font-size:11.5px}
.sec-par{background:var(--accd,rgba(14,116,144,.12));color:var(--acc)}
.sec-set{display:flex;flex-direction:column;gap:8px;margin-top:4px}.sec-line{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.sec-line>.muted{min-width:74px}
.sec-words,.sec-period{margin:0}.sec-period.warn{border-left:3px solid var(--mixed,#d97706)}
.sec-conds.mine li{color:var(--t2)}
.sec-chk{display:inline-flex;align-items:center;gap:6px;font-size:13px}.sec-chk.off{opacity:.55}.sec-range{width:220px;accent-color:var(--acc)}.sec-pct{min-width:40px;font-feature-settings:"tnum"}
.sec-conds{margin:4px 0 0;padding-left:0;list-style:none;display:flex;flex-direction:column;gap:6px}.sec-conds li{display:flex;gap:8px;align-items:center;font-size:13px}
@media (max-width:600px){.sec-line>.muted{min-width:0;flex-basis:100%}.sec-list{grid-template-columns:1fr}}
`;
