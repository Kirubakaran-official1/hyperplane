// Premium Finder (owner 2026-12-24: "the most liquid premium finder — I give some nearest premium but I don't know if it was liquid or
// illiquid … one more engine like the optimization, mutation, adjustment … go through all the premiums and bring the best, most liquid premium
// for the recent regime"; chosen: the finder only, judged on the whole quant period AND the latest 6 months). Engine: backend/app/engine/premfind.py.
import React, { useMemo, useState } from "react";
import { api, inr, Info } from "./ui.jsx";
import { go } from "./app.jsx";

// the option legs it can work on (a straddle / strangle pair together) — the same as premfind.option_legs
export function optionLegs(s) {
  const out = [];
  (s.cases || []).forEach((c, ci) => (c.legs || []).forEach((l, li) => {
    if (l.segment !== "option" || (l.strike || {}).by === "ind") return;
    const peer = l.pair ? c.legs.findIndex((x, k) => k !== li && x.pair === l.pair) : -1;
    if (peer >= 0 && peer < li) return;
    out.push({ ci, li, peer: peer >= 0 ? peer : null, label: `${s.cases.length > 1 ? `${c.name} · ` : ""}Leg ${li + 1}${peer >= 0 ? ` + ${peer + 1}` : ""} · ${l.action === "sell" ? "Sell" : "Buy"} ${l.cp}`, leg: l });
  }));
  return out;
}
export function withPremium(base, ci, li, peer, x) {
  const s = JSON.parse(JSON.stringify(base));
  [li, ...(peer != null ? [peer] : [])].forEach(k => {
    const leg = s.cases[ci].legs[k], st = leg.strike || {};
    leg.strike = { by: "premium", premium: +x, side: st.by === "premium" && ["nearest", "below", "above"].includes(st.side) ? st.side : "nearest" };
  });
  return s;
}
const strikeTxt = st => !st ? "—" : st.by === "premium" ? `premium ${st.side === "below" ? "at or below" : st.side === "above" ? "at or above" : "nearest"} ₹${st.premium}`
  : st.by === "atm" ? "ATM" : st.by === "itm" || st.by === "otm" ? `${st.by.toUpperCase()} ${st.n}` : st.by;
const nice = x => [1, 2, 5, 10, 20, 25, 50, 100].find(t => t >= x) || 100;
function range0(l) {
  const p = (l.strike || {}).by === "premium" ? +l.strike.premium : null;
  if (!p) return { from: 20, to: 400, step: 20 };
  const step = nice(Math.max(1, p * 1.6 / 16));
  const from = Math.max(step, Math.floor(p * 0.4 / step) * step), to = Math.ceil(p * 2 / step) * step;
  return { from, to, step };
}

export function PremSetup({ q, slip, setSlip, onStarted }) {
  const legs = useMemo(() => optionLegs(q.strategy), [q]);
  const [pick, setPick] = useState(0), [rg, setRg] = useState(() => legs.length ? range0(legs[0].leg) : { from: 20, to: 400, step: 20 });
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const L = legs[pick];
  const vals = []; for (let v = +rg.from; v <= +rg.to + 1e-9 && vals.length <= 41 && +rg.step > 0; v += +rg.step) vals.push(Math.round(v * 100) / 100);
  if (!legs.length) return <div className="card c-pad" id="pf-none"><p className="muted" style={{ margin: 0 }}>This quant has no option leg — the Premium Finder works on option legs.</p></div>;
  const start = async () => {
    setBusy(true); setErr("");
    try { const r = await api(`/api/quants/${q.id}/optimise`, { method: "POST", json: { knobs: [], method: "premfind", slippage_pct: +slip || 0, premfind: { leg: [L.ci, L.li], from: +rg.from, to: +rg.to, step: +rg.step } } }); onStarted(r.id); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="card c-pad" id="pf-setup">
    <div className="c-h"><h3>Premium Finder</h3>
      <Info label="How the Premium Finder works">For each premium, your quant is backtested exactly as it is with this leg on "premium nearest ₹X" — the very
        contracts Lens would trade. Then every trade's contract is read minute by minute: did it trade in your entry minute and your exit minute, in how many
        of the minutes you held it did it trade at all (the rest is a stale price), how much traded a minute against your quantity, and its open interest.
        Those make a liquidity score from 0 to 100. It also works out what thin trading would have cost you (half the minute's high – low range at each
        fill, more when your order is big against that minute's volume, three times when nothing traded) and shows the profit after it. It judges the
        whole period and the latest 6 months, and recommends the most liquid premium that still earns in both.</Info></div>
    <label className="fld"><span>Option leg</span><select id="pf-leg" value={pick} onChange={e => { const i = +e.target.value; setPick(i); setRg(range0(legs[i].leg)); }}>
      {legs.map((l, i) => <option key={i} value={i}>{l.label} · now {strikeTxt(l.leg.strike)}</option>)}</select></label>
    <div className="row pf-rng"><span className="muted small">Premiums to try</span>
      <span className="rng">₹<input id="pf-from" type="number" step="any" min="1" value={rg.from} onChange={e => setRg({ ...rg, from: e.target.value })} aria-label="From"/>→
        ₹<input id="pf-to" type="number" step="any" min="1" value={rg.to} onChange={e => setRg({ ...rg, to: e.target.value })} aria-label="To"/>step
        ₹<input id="pf-step" type="number" step="any" min="1" value={rg.step} onChange={e => setRg({ ...rg, step: e.target.value })} aria-label="Step"/></span>
      <b className={vals.length > 40 ? "down" : ""} id="pf-n">{vals.length} premiums</b></div>
    {L.peer != null && <p className="muted small" style={{ margin: 0 }}>Legs {L.li + 1} and {L.peer + 1} are a pair: both take the same premium.</p>}
    <label className="fld"><span>Slippage %</span><input id="pf-slip" type="number" min="0" max="5" step="0.05" value={slip} onChange={e => setSlip(e.target.value)} style={{ width: 90 }}/></label>
    <p className="note" style={{ margin: 0 }}>It judges every premium on the whole period ({q.strategy.from} → {q.strategy.to}) and on the latest 6 months. Your quant keeps the
      ordinary "premium nearest ₹X" rule — the finder only tells you which ₹X trades well. Nothing changes in your quant: "Use this premium" makes a new one.</p>
    {err && <div className="err-box" role="alert">{err}</div>}
    <div className="row"><button type="button" className="primary" id="pf-start" disabled={busy || vals.length < 2 || vals.length > 40} onClick={start}>{busy ? "Starting…" : `Find the best premium · ${vals.length} premiums`}</button></div>
  </div>);
}

// where a premium sat (owner 2026-12-24: "where each premium sits — ITM 1 or OTM 2"): steps from the ATM, negative = in the money
export const posTxt = n => (n == null ? "—" : n === 0 ? "ATM" : n < 0 ? `ITM ${-n}` : `OTM ${n}`);
const whereTxt = w => !w ? "—" : w.lo === w.hi ? posTxt(w.typical) : `${posTxt(w.typical)} · ${posTxt(w.lo)} – ${posTxt(w.hi)}`;
const whereTip = w => !w ? "" : "Where its contracts sat: " + Object.entries(w.share).sort((a, b) => +a[0] - +b[0]).map(([k, v]) => `${posTxt(+k)} ${v}%`).join(" · ");
function WhereGrid({ rows, cur, per, rec }) {
  const all = [cur, ...rows].map(r => r[per].where).filter(Boolean);
  if (!all.length) return <p className="muted small" id="pf-where-none">No position known for these trades.</p>;
  const keys = [...new Set(all.flatMap(w => Object.keys(w.share).map(Number)))].sort((a, b) => a - b);
  const cell = (w, k) => { const v = w ? w.share[String(k)] || 0 : 0;
    return <td key={k} className="num pf-wcell" style={{ background: v ? `color-mix(in srgb, var(--acc) ${Math.round(8 + v * 0.7)}%, transparent)` : undefined }}>{v ? `${Math.round(v)}%` : ""}</td>; };
  return (<div className="tw pf-tw" id="pf-where"><table className="t"><thead><tr><th>Premium</th>{keys.map(k => <th key={k} className="num">{posTxt(k)}</th>)}<th>Usually</th></tr></thead>
    <tbody>
      <tr className="pf-now-row"><td><b>Now</b></td>{keys.map(k => cell(cur[per].where, k))}<td>{whereTxt(cur[per].where)}</td></tr>
      {rows.map(r => <tr key={r.premium} className={r.premium === rec ? "pf-rec-row" : ""}><td><b>₹{r.premium}</b></td>{keys.map(k => cell(r[per].where, k))}<td>{whereTxt(r[per].where)}</td></tr>)}
    </tbody></table></div>);
}

const GRADE_CLS = { "Very liquid": "up", Liquid: "up", Thin: "warn", Illiquid: "down", "No data": "muted" };
const pct = v => (v == null ? "—" : `${v}%`);
function ScoreChart({ rows, rec, now }) {
  const W = 760, H = 220, P = { l: 40, r: 14, t: 14, b: 34 };
  if (rows.length < 2) return null;
  const xs = rows.map(r => r.premium), x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = v => P.l + (W - P.l - P.r) * (v - x0) / Math.max(1e-9, x1 - x0), Y = v => P.t + (H - P.t - P.b) * (1 - v / 100);
  const line = k => rows.map((r, i) => `${i ? "L" : "M"}${X(r.premium).toFixed(1)},${Y(r[k].score).toFixed(1)}`).join(" ");
  return (<svg viewBox={`0 0 ${W} ${H}`} className="pf-chart" id="pf-chart" role="img" aria-label="Liquidity score by premium">
    {[0, 45, 65, 80, 100].map(v => <g key={v}><line x1={P.l} x2={W - P.r} y1={Y(v)} y2={Y(v)} stroke="var(--b1)" strokeDasharray={v && v < 100 ? "3 4" : ""}/>
      <text x={P.l - 6} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="var(--t2)">{v}</text></g>)}
    {rows.filter((_, i) => rows.length <= 12 || i % Math.ceil(rows.length / 12) === 0).map(r => <text key={r.premium} x={X(r.premium)} y={H - 14} textAnchor="middle" fontSize="11" fill="var(--t2)">₹{r.premium}</text>)}
    {rec != null && <line x1={X(rec)} x2={X(rec)} y1={P.t} y2={H - P.b} stroke="var(--long)" strokeWidth="2" strokeDasharray="4 3"/>}
    <path d={line("whole")} fill="none" stroke="var(--c2)" strokeWidth="2"/>
    <path d={line("recent")} fill="none" stroke="var(--c1)" strokeWidth="2.4"/>
    {rows.map(r => <circle key={r.premium} cx={X(r.premium)} cy={Y(r.recent.score)} r="3.5" fill="var(--c1)"><title>₹{r.premium} · latest 6 months {r.recent.score} ({r.recent.grade}) · whole {r.whole.score} ({r.whole.grade})</title></circle>)}
    <text x={W - P.r} y={P.t + 10} textAnchor="end" fontSize="11.5" fill="var(--c1)" fontWeight="600">latest 6 months</text>
    <text x={W - P.r} y={P.t + 25} textAnchor="end" fontSize="11.5" fill="var(--c2)" fontWeight="600">whole period</text>
    {now != null && now >= x0 && now <= x1 && <text x={X(now)} y={P.t + 10} textAnchor="middle" fontSize="11" fill="var(--t2)">▼ now</text>}
  </svg>);
}

export function PremReport({ job, q }) {
  const P = job.result.premfind, base = job.strategy.base;
  const [grid, setGrid] = useState(false), [per, setPer] = useState("recent"), [sort, setSort] = useState(["premium", 1]), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const rec = P.rows.find(r => r.premium === P.recommended), cur = P.current;
  const nowP = P.now && P.now.by === "premium" ? +P.now.premium : null;
  const val = (r, k) => (k === "premium" ? r.premium : k === "paid" ? r[per].premium : r[per][k]);
  const rows = [...P.rows].sort((a, b) => sort[1] * ((val(a, sort[0]) ?? -1e18) - (val(b, sort[0]) ?? -1e18)));
  const use = async x => {
    setBusy(true); setErr(""); const w = window.open("", "_blank");
    try {
      const [ci, li] = P.leg_at, peer = optionLegs(base).find(l => l.ci === ci && l.li === li)?.peer ?? null;
      const r = await api("/api/quants", { method: "POST", json: { name: `${q.name} · premium ₹${x}`.slice(0, 80), folder_id: q.folder_id, strategy: withPremium(base, ci, li, peer, x), run: true, fit_dates: true } });
      if (w) w.location.href = `/quants/${r.id}`; else go(`/quants/${r.id}`);
    } catch (e) { if (w) w.close(); setErr(e.message); } finally { setBusy(false); }
  };
  const th = (k, l, t) => <th className={k === "premium" ? "" : "num"} title={t} style={{ cursor: "pointer" }} onClick={() => setSort([k, sort[0] === k ? -sort[1] : -1])}>{l}{sort[0] === k ? (sort[1] > 0 ? " ↑" : " ↓") : ""}</th>;
  const G = g => <b className={GRADE_CLS[g] || ""}>{g}</b>;
  return (<>
    <div className="card c-pad" id="pf-rep">
      <div className="c-h"><h3>Premium Finder · {P.leg}</h3><span className="muted small">your quant now: {strikeTxt(P.now)} · whole period {P.from} → {P.to} · latest 6 months from {P.since}</span></div>
      <div className="pf-tiles">
        <div className="ok" id="pf-rec"><span>Recommended premium</span><b>{rec ? `₹${rec.premium}` : "—"}</b>
          <small>{rec ? <>latest 6 months {G(rec.recent.grade)} ({rec.recent.score}) · whole {G(rec.whole.grade)} ({rec.whole.score}) · usually <b id="pf-rec-where">{posTxt((rec.recent.where || rec.whole.where || {}).typical)}</b></> : "none"}</small></div>
        <div id="pf-now"><span>Your quant now</span><b>{nowP != null ? `₹${nowP}` : strikeTxt(P.now)}</b>
          <small>latest 6 months {G(cur.recent.grade)} ({cur.recent.score}) · whole {G(cur.whole.grade)} ({cur.whole.score}) · usually <b>{posTxt((cur.recent.where || cur.whole.where || {}).typical)}</b></small></div>
        <div><span>Filled in the minute · recommended / now</span><b>{rec ? pct(rec.recent.fill) : "—"} / {pct(cur.recent.fill)}</b><small>entry and exit minute both traded · latest 6 months</small></div>
        <div><span>Profit after liquidity · recommended / now</span><b>{rec ? inr(rec.recent.profit_after) : "—"} / {inr(cur.recent.profit_after)}</b><small>latest 6 months · whole {rec ? inr(rec.whole.profit_after) : "—"} / {inr(cur.whole.profit_after)}</small></div>
      </div>
      <p className="note" id="pf-why" style={{ margin: 0 }}>{P.why}</p>
      <ScoreChart rows={P.rows} rec={P.recommended} now={nowP}/>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="seg sm" id="pf-per">{[["recent", "Latest 6 months"], ["whole", "Whole period"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={per === k ? "on" : ""} onClick={() => setPer(k)}>{l}</button>)}</span>
        <Info label="How the liquidity score is made">0 – 100: 35 % filled in the minute (your entry minute and your exit minute both had a trade), 25 % alive while held (the share of minutes from
          entry to exit with a trade), 25 % depth (the median contracts traded a minute around your trade, full at 5 × your quantity), 15 % open interest (full at 50 × your
          quantity). Very liquid ≥ 80 · Liquid ≥ 65 · Thin ≥ 45 · Illiquid below. "Profit after liquidity" takes off what thin trading would have cost (an estimate: half the
          minute's high – low range at each fill, more for a big order against that minute's volume, three times when nothing traded) — the backtest's own slippage is in it too.</Info>
        {rec && <button type="button" className="primary sm" id="pf-use-rec" disabled={busy} onClick={() => use(rec.premium)}>Use ₹{rec.premium} as a new quant</button>}
      </div>
      {err && <div className="err-box" role="alert">{err}</div>}
      <div className="tw pf-tw"><table className="t" id="pf-t"><thead><tr>
        {th("premium", "Premium")}<th title="Where its contracts sat from the ATM (the index at your signal, rounded to the strike step): the usual place, then the middle 80 % of your trades">Where it sits</th>{th("score", "Liquidity")}{th("fill", "Filled in the minute", "entry and exit minute both traded")}{th("alive", "Alive while held", "share of the held minutes with a trade")}
        {th("depth", "Depth × your qty", "median contracts traded a minute ÷ your quantity")}{th("oi", "OI × your qty")}{th("paid", "Paid (median)", "the median premium paid at the entry")}
        {th("trades", "Trades")}{th("illiquid", "Illiquid trades", "no price movement from entry to exit")}{th("profit", "Profit")}{th("profit_after", "Profit after liquidity")}{th("max_dd_after", "Worst fall after")}<th/></tr></thead>
        <tbody>
          <tr className="pf-now-row" data-p="now"><td><b>Now</b> <span className="muted small">{strikeTxt(P.now)}</span></td><td title={whereTip(cur[per].where)}>{whereTxt(cur[per].where)}</td><td className="num">{G(cur[per].grade)} {cur[per].score}</td>
            <td className="num">{pct(cur[per].fill)}</td><td className="num">{pct(cur[per].alive)}</td><td className="num">{cur[per].depth ?? "—"}</td><td className="num">{cur[per].oi ?? "—"}</td>
            <td className="num">{cur[per].premium != null ? `₹${cur[per].premium}` : "—"}</td><td className="num">{cur[per].trades}</td><td className="num">{cur[per].illiquid ?? 0}</td>
            <td className="num">{inr(cur[per].profit)}</td><td className="num"><b>{inr(cur[per].profit_after)}</b></td><td className="num">{cur[per].max_dd_after != null ? inr(cur[per].max_dd_after) : "—"}</td><td/></tr>
          {rows.map(r => { const v = r[per]; return <tr key={r.premium} data-p={r.premium} className={r.premium === P.recommended ? "pf-rec-row" : ""}>
            <td><b>₹{r.premium}</b>{r.premium === P.recommended && <span className="chip pf-chip">recommended</span>}{r.premium === nowP && <span className="chip">now</span>}</td>
            <td className="pf-where-c" title={whereTip(v.where)}>{whereTxt(v.where)}</td>
            <td className="num">{G(v.grade)} {v.score}</td><td className="num">{pct(v.fill)}</td><td className="num">{pct(v.alive)}</td><td className="num">{v.depth ?? "—"}</td><td className="num">{v.oi ?? "—"}</td>
            <td className="num">{v.premium != null ? `₹${v.premium}` : "—"}</td><td className="num">{v.trades}</td><td className="num">{v.illiquid ?? 0}</td><td className="num">{inr(v.profit)}</td>
            <td className="num"><b className={v.profit_after >= 0 ? "up" : "down"}>{inr(v.profit_after)}</b></td><td className="num">{v.max_dd_after != null ? inr(v.max_dd_after) : "—"}</td>
            <td><button type="button" className="ghost sm" disabled={busy} onClick={() => use(r.premium)}>Use</button></td></tr>; })}
        </tbody></table></div>
      <div className="row"><button type="button" className="ghost sm" id="pf-where-btn" aria-expanded={grid} onClick={() => setGrid(!grid)}>{grid ? "Hide" : "Show"} where each premium sits (ITM / ATM / OTM)</button>
        <span className="muted small">The share of your trades whose contract sat at each place from the ATM — {per === "recent" ? "latest 6 months" : "whole period"}.</span></div>
      {grid && <WhereGrid rows={P.rows} cur={cur} per={per} rec={P.recommended}/>}
    </div>
  </>);
}
