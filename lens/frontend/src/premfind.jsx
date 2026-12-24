// Premium Finder (owner 2026-12-24: "the most liquid premium finder — I give some nearest premium but I don't know if it was liquid or
// illiquid … one more engine like the optimization, mutation, adjustment … go through all the premiums and bring the best, most liquid premium
// for the recent regime"; chosen: the finder only, judged on the whole quant period AND the latest 6 months). Engine: backend/app/engine/premfind.py.
import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, inr, Info } from "./ui.jsx";
import { go } from "./app.jsx";

// the option legs it can work on (a straddle / strangle pair together) — the same as premfind.option_legs
export function optionLegs(s, split = false) {
  const out = [];
  (s.cases || []).forEach((c, ci) => (c.legs || []).forEach((l, li) => {
    if (l.segment !== "option" || (l.strike || {}).by === "ind") return;
    const peer = l.pair && !split ? c.legs.findIndex((x, k) => k !== li && x.pair === l.pair) : -1;
    if (peer >= 0 && peer < li) return;
    out.push({ ci, li, peer: peer >= 0 ? peer : null, label: `${s.cases.length > 1 ? `${c.name} · ` : ""}Leg ${li + 1}${peer >= 0 ? ` + ${peer + 1}` : ""} · ${l.action === "sell" ? "Sell" : "Buy"} ${l.cp}`, leg: l });
  }));
  return out;
}
// kind: the expiry the finder chose (the deep search) · split: a pair's CE and PE took their own premiums → the pair link goes (else the builder
// would copy one leg's change to the other)
export function withPremium(base, ci, li, peer, x, kind = null, split = false) {
  const s = JSON.parse(JSON.stringify(base)), legs = s.cases[ci].legs;
  [li, ...(peer != null ? [peer] : [])].forEach(k => {
    const leg = legs[k], st = leg.strike || {};
    leg.strike = { by: "premium", premium: +x, side: st.by === "premium" && ["nearest", "below", "above"].includes(st.side) ? st.side : "nearest" };
    if (kind) leg.expiry = kind;
  });
  if (split && legs[li].pair) { const id = legs[li].pair; legs.forEach(l => { if (l.pair === id) delete l.pair; }); }
  return s;
}
const EXP_SHORT = { current_week: "this week", next_week: "next week", current_month: "this month", next_month: "next month" };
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
  // owner 2026-12-24: "CE and PE work slightly differently — ask CE or PE before the run": the side first (only the sides the quant has; a pair's
  // two legs are searched apart), then the leg when the side has more than one
  const all = useMemo(() => optionLegs(q.strategy, true), [q]);
  const sides = ["CE", "PE"].filter(cp => all.some(l => l.leg.cp === cp));
  const [cp, setCp] = useState(sides.length === 1 ? sides[0] : null), [deep, setDeep] = useState(true);
  const legs = all.filter(l => l.leg.cp === cp);
  const [pick, setPick] = useState(0), [rg, setRg] = useState(() => (cp && legs.length ? range0(legs[0].leg) : { from: 20, to: 400, step: 20 }));
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const L = legs[pick];
  const chooseSide = x => { setCp(x); setPick(0); const l = all.find(y => y.leg.cp === x); if (l) setRg(range0(l.leg)); };
  const vals = []; for (let v = +rg.from; v <= +rg.to + 1e-9 && vals.length <= 41 && +rg.step > 0; v += +rg.step) vals.push(Math.round(v * 100) / 100);
  if (!all.length) return <div className="card c-pad" id="pf-none"><p className="muted" style={{ margin: 0 }}>This quant has no option leg — the Premium Finder works on option legs.</p></div>;
  const start = async () => {
    setBusy(true); setErr("");
    try { const r = await api(`/api/quants/${q.id}/optimise`, { method: "POST", json: { knobs: [], method: "premfind", slippage_pct: +slip || 0, premfind: { leg: [L.ci, L.li], from: +rg.from, to: +rg.to, step: +rg.step, split: true, deep } } }); onStarted(r.id); }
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
    <div className="fld"><span>Which side?</span><span className="row" style={{ gap: 8, alignItems: "center" }}><span className="seg" id="pf-side">{["CE", "PE"].map(x => <button key={x} type="button" data-v={x} className={cp === x ? "on" : ""}
      disabled={!sides.includes(x)} title={sides.includes(x) ? "" : `This quant has no ${x} leg`} onClick={() => chooseSide(x)}>{x}</button>)}</span>
      <Info label="Why CE and PE apart">Calls and puts of the same premium sit at different distances from the index and trade differently, so each side is
        searched on its own. A straddle or strangle's CE and PE get their own best premium — run the finder once for each side.</Info></span></div>
    {!cp && <p className="note" id="pf-side-ask" style={{ margin: 0 }}>Choose CE or PE to start.</p>}
    {cp && legs.length > 1 && <label className="fld"><span>{cp} leg</span><select id="pf-leg" value={pick} onChange={e => { const i = +e.target.value; setPick(i); setRg(range0(legs[i].leg)); }}>
      {legs.map((l, i) => <option key={i} value={i}>{l.label} · now {strikeTxt(l.leg.strike)}</option>)}</select></label>}
    {cp && legs.length === 1 && <p className="muted small" id="pf-leg1" style={{ margin: 0 }}>{L.label} · now {strikeTxt(L.leg.strike)} · expiry: {EXP_SHORT[L.leg.expiry] || L.leg.expiry}</p>}
    <label className="pf-deep" id="pf-deep-l"><input type="checkbox" id="pf-deep" checked={deep} onChange={e => setDeep(e.target.checked)}/>
      <span><b>Deep search</b> — every expiry stored for {q.strategy.index} (this week, next week, this month, next month), each over all its stored days,
        then one best premium. Off: only your quant's expiry and dates.</span></label>
    <div className="row pf-rng"><span className="muted small">Premiums to try</span>
      <span className="rng">₹<input id="pf-from" type="number" step="any" min="1" value={rg.from} onChange={e => setRg({ ...rg, from: e.target.value })} aria-label="From"/>→
        ₹<input id="pf-to" type="number" step="any" min="1" value={rg.to} onChange={e => setRg({ ...rg, to: e.target.value })} aria-label="To"/>step
        ₹<input id="pf-step" type="number" step="any" min="1" value={rg.step} onChange={e => setRg({ ...rg, step: e.target.value })} aria-label="Step"/></span>
      <b className={vals.length > 40 ? "down" : ""} id="pf-n">{vals.length} premiums</b></div>
    {L && L.leg.pair && <p className="muted small" id="pf-pairnote" style={{ margin: 0 }}>This {cp} leg is half of a pair: only it changes; the other leg keeps its own strike.</p>}
    <label className="fld"><span>Slippage %</span><input id="pf-slip" type="number" min="0" max="5" step="0.05" value={slip} onChange={e => setSlip(e.target.value)} style={{ width: 90 }}/></label>
    <p className="note" style={{ margin: 0 }}>It judges every premium on {deep ? "everything stored" : `the whole period (${q.strategy.from} → ${q.strategy.to})`}, year by year, and on the latest 6 months. Your quant keeps the
      ordinary "premium nearest ₹X" rule — the finder only tells you which ₹X trades well. Nothing changes in your quant: "Use this premium" makes a new one.</p>
    {err && <div className="err-box" role="alert">{err}</div>}
    <div className="row"><button type="button" className="primary" id="pf-start" disabled={busy || !L || vals.length < 2 || vals.length > 40} onClick={start}>{busy ? "Starting…" : `Find the best ${cp || ""} premium · ${vals.length} premiums`}</button></div>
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
// charts (owner 2026-12-24: "bring the mouse pointer hover to see the data … a better view to understand the data very easily … don't clutter it"):
// drawn at the page's real width; a pointer (or a finger) over a premium lights its column and shows its numbers in a card; a short stats line above.
function useWidth(ref) {
  const [w, setW] = useState(760);
  useEffect(() => {
    const el = ref.current; if (!el) return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.max(300, Math.round(e.contentRect.width))));
    ro.observe(el); return () => ro.disconnect();
  }, []);
  return w;
}
export const PAD = { l: 52, r: 16, t: 14, b: 32 };
export const colX = (i, n, W) => PAD.l + (W - PAD.l - PAD.r) * (i + 0.5) / n;
export function HoverChart({ id, label, n, H = 240, tip, draw }) {
  const ref = useRef(null), W = useWidth(ref), [hi, setHi] = useState(null);
  const step = (W - PAD.l - PAD.r) / Math.max(1, n);
  const move = e => {
    const b = e.currentTarget.getBoundingClientRect(), k = Math.floor((e.clientX - b.left - PAD.l) / step);
    setHi(k >= 0 && k < n ? k : null);
  };
  const t = hi != null ? tip(hi) : null, x = hi != null ? colX(hi, n, W) : 0, flip = x > W - 250;
  return (<div className="pf-plot" ref={ref}>
    <svg width={W} height={H} id={id} className="pf-chart" role="img" aria-label={label} onPointerMove={move} onPointerDown={move} onPointerLeave={() => setHi(null)}>
      {hi != null && <rect x={x - step / 2} y={PAD.t} width={step} height={H - PAD.t - PAD.b} rx="4" fill="var(--s2)"/>}
      {draw(W, H, hi)}
    </svg>
    {t && <div className="pf-tip" role="status" style={flip ? { right: W - x + step / 2 + 6 } : { left: x + step / 2 + 6 }}>
      <b>{t.title}</b>{t.rows.filter(Boolean).map(([l, v], k) => <div key={k}><span>{l}</span><em>{v}</em></div>)}</div>}
  </div>);
}
// the x labels: every k-th column so that labels stay ≥ 58 px apart
export const xLabels = (n, W, text, H) => { const k = Math.max(1, Math.ceil(58 / ((W - PAD.l - PAD.r) / n)));
  return Array.from({ length: n }, (_, i) => i).filter(i => i % k === 0).map(i => <text key={i} x={colX(i, n, W)} y={H - 10} textAnchor="middle" fontSize="12" fill="var(--t2)">{text(i)}</text>); };
export const yGrid = (ticks, Y, W, fmt) => ticks.map(v => <g key={v}><line x1={PAD.l} x2={W - PAD.r} y1={Y(v)} y2={Y(v)} stroke="var(--b1)" strokeDasharray="3 4"/>
  <text x={PAD.l - 8} y={Y(v) + 4} textAnchor="end" fontSize="12" fill="var(--t2)">{fmt(v)}</text></g>);
export const niceMax = v => { const m = 10 ** Math.floor(Math.log10(Math.max(v, 1e-9))); return [1, 2, 2.5, 5, 10].map(f => f * m).find(t => t >= v - 1e-9) || 10 * m; };
export const tickList = (y0, y1) => { const mant = y1 / 10 ** Math.floor(Math.log10(Math.max(y1, 1e-9))), parts = y0 === 0 && (Math.abs(mant - 2.5) < 1e-9 || Math.abs(mant - 5) < 1e-9) ? 5 : 4;
  return Array.from({ length: parts + 1 }, (_, k) => y0 + k / parts * (y1 - y0)); };
export const Legend = ({ items }) => <div className="pf-legend">{items.map((it, k) => <span key={k}><i style={{ background: it.dash ? "none" : it.color, borderTop: it.dash ? `2px dashed ${it.color}` : "none",
  height: it.bar ? 10 : it.dash ? 0 : 3, width: it.bar ? 10 : 18 }}/>{it.label}</span>)}</div>;

function ScoreChart({ rows, rec, now }) {
  if (rows.length < 2) return null;
  const n = rows.length, Y = H => v => PAD.t + (H - PAD.t - PAD.b) * (1 - v / 100);
  const tip = i => { const r = rows[i]; return { title: `₹${r.premium} premium${r.premium === rec ? " · recommended" : ""}${r.premium === now ? " · now" : ""}`, rows: [
    ["Liquidity, latest 6 months", `${r.recent.score} · ${r.recent.grade}`], ["Liquidity, whole period", `${r.whole.score} · ${r.whole.grade}`],
    ["Trades (6 months · whole)", `${r.recent.trades} · ${r.whole.trades}`], ["Profit after liquidity, 6 months", inr(r.recent.profit_after)]] }; };
  const draw = (W, H, hi) => { const X = i => colX(i, n, W), y = Y(H), line = k => rows.map((r, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${y(r[k].score).toFixed(1)}`).join(" ");
    const ri = rows.findIndex(r => r.premium === rec);
    return (<>{yGrid([0, 45, 65, 80, 100], y, W, v => v)}{xLabels(n, W, i => `₹${rows[i].premium}`, H)}
      {ri >= 0 && <line x1={X(ri)} x2={X(ri)} y1={PAD.t} y2={H - PAD.b} stroke="var(--long)" strokeWidth="2" strokeDasharray="4 3"/>}
      <path d={line("whole")} fill="none" stroke="var(--c2)" strokeWidth="2"/><path d={line("recent")} fill="none" stroke="var(--c1)" strokeWidth="2.4"/>
      {rows.map((r, i) => <circle key={i} cx={X(i)} cy={y(r.recent.score)} r={hi === i ? 5.5 : 3.5} fill="var(--c1)"/>)}</>); };
  return (<><HoverChart id="pf-chart" label="Liquidity score by premium" n={n} tip={tip} draw={draw}/>
    <Legend items={[{ label: "latest 6 months", color: "var(--c1)" }, { label: "whole period", color: "var(--c2)" }, ...(rec != null ? [{ label: "recommended", color: "var(--long)", dash: true }] : [])]}/></>);
}

// round 2 (owner 2026-12-24: "the premium that fills fastest … the premium that moves along with the spot … the SL hit ratio — a premium that
// lags when the spot goes my way but falls first and hits the SL … the current trending premium … a proper graphical representation")
const v2 = (r, per, a, b) => ((r[per] || {})[a] || {})[b];
export function LineChart({ id, rows, series, unit = "%", max, label, tip }) {
  const n = rows.length;
  const pts = series.map(sr => rows.map((r, i) => [i, sr.get(r)]).filter(([, y]) => y != null && isFinite(y)));
  const ys = pts.flat().map(p => p[1]);
  if (n < 2 || !ys.length) return <p className="muted small">Not enough trades to draw it.</p>;
  const y1 = max != null ? max : niceMax(Math.max(1, ...ys) * 1.05), y0 = Math.min(0, ...ys), ticks = tickList(y0, y1), nb = series.filter(s => s.bar).length;
  const draw = (W, H, hi) => { const X = i => colX(i, n, W), Y = v => PAD.t + (H - PAD.t - PAD.b) * (1 - (v - y0) / Math.max(1e-9, y1 - y0));
    const bw = Math.max(4, Math.min(24, (W - PAD.l - PAD.r) / n * 0.7 / Math.max(1, nb))); let b = -1;
    return (<>{yGrid(ticks, Y, W, v => `${Math.round(v * 10) / 10}${unit}`)}{xLabels(n, W, i => `₹${rows[i].premium}`, H)}
      {series.map((sr, k) => { if (sr.bar) b += 1; const bk = b;
        return (<g key={k}>{sr.bar ? pts[k].map(([i, y]) => <rect key={i} x={X(i) - nb * bw / 2 + bk * bw + 1} y={Math.min(Y(y), Y(0))} width={bw - 2} height={Math.max(1, Math.abs(Y(0) - Y(y)))} rx="3" fill={sr.color} opacity={hi == null || hi === i ? 1 : 0.55}/>)
          : <><path d={pts[k].map(([i, y], j) => `${j ? "L" : "M"}${X(i).toFixed(1)},${Y(y).toFixed(1)}`).join(" ")} fill="none" stroke={sr.color} strokeWidth="2.2" strokeDasharray={sr.dash ? "6 4" : undefined}/>
            {pts[k].map(([i, y]) => <circle key={i} cx={X(i)} cy={Y(y)} r={hi === i ? 5.5 : 3.5} fill={sr.color}/>)}</>}</g>); })}</>); };
  return (<><HoverChart id={id} label={label} n={n} tip={i => tip(rows[i])} draw={draw}/><Legend items={series}/></>);
}
const rowAt = (rows, v) => rows[String(v)] || rows[Number.isInteger(v) ? `${v}.0` : String(v)];
function Timeline({ P }) {
  const tl = P.timeline || [];
  if (tl.length < 2) return <p className="muted small">Not enough months.</p>;
  const vals = P.values, n = tl.length, pad = (Math.max(...vals) - Math.min(...vals)) * 0.06 || 1, y0 = Math.min(...vals) - pad, y1 = Math.max(...vals) + pad;
  // the 3-month best: the liquid premium (its months' average score ≥ 65) with the most profit after liquidity over this month and the two before
  const roll = tl.map((t, i) => { const win = tl.slice(Math.max(0, i - 2), i + 1); let best = null, bv = -Infinity;
    vals.forEach(v => { const xs = win.map(w => rowAt(w.rows, v)).filter(x => x && x[2] > 0); if (!xs.length) return;
      const pa = xs.reduce((a, x) => a + (x[0] || 0), 0), sc = xs.reduce((a, x) => a + (x[1] || 0), 0) / xs.length, m = xs.reduce((a, x) => a + x[2], 0);
      if (sc >= 65 && m >= 3 && pa > bv) { bv = pa; best = v; } }); return best; });
  const tip = i => { const t = tl[i], b = t.best != null ? rowAt(t.rows, t.best) || [] : [];
    return { title: t.m, rows: [["Best premium of the month", t.best != null ? `₹${t.best}` : "none (too few trades)"], t.best != null && ["Its trades", b[2]],
      t.best != null && ["Its profit after liquidity", inr(b[0])], ["3-month best", roll[i] != null ? `₹${roll[i]}` : "—"]] }; };
  const draw = (W, H, hi) => { const X = i => colX(i, n, W), Y = v => PAD.t + (H - PAD.t - PAD.b) * (1 - (v - y0) / Math.max(1e-9, y1 - y0));
    const path = a => a.map((v, i) => (v != null ? [i, v] : null)).filter(Boolean).map(([i, v], k) => `${k ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
    const shown = vals.filter((_, i) => vals.length <= 8 || i % Math.ceil(vals.length / 8) === 0);
    return (<>{yGrid(shown, Y, W, v => `₹${v}`)}{xLabels(n, W, i => tl[i].m.slice(2), H)}
      <path d={path(tl.map(t => t.best))} fill="none" stroke="var(--b2)" strokeWidth="1" strokeDasharray="3 3"/>
      <path d={path(roll)} fill="none" stroke="var(--c2)" strokeWidth="2.6" id="pf-roll"/>
      {tl.map((t, i) => t.best != null && <circle key={t.m} cx={X(i)} cy={Y(t.best)} r={hi === i ? 6 : 4.5} fill={i >= n - 3 ? "var(--long)" : "var(--c1)"}/>)}</>); };
  return (<><HoverChart id="pf-timeline" label="The best premium of each month" n={n} tip={tip} draw={draw}/>
    <Legend items={[{ label: "best premium of the month", color: "var(--c1)", bar: true }, { label: "the last three months", color: "var(--long)", bar: true },
      { label: "3-month best (steadier)", color: "var(--c2)" }]}/></>);
}
// the stats line above a chart: the best and the worst premium of that tab (ties: the first one, "+n tied")
const Stats = ({ id, items, info }) => <div className="pf-stats" id={id}>{items.filter(Boolean).map(([l, v, s], k) => <div key={k}><span>{l}</span><b>{v}</b>{s && <small>{s}</small>}</div>)}
  {info && <Info label="How to read it">{info}</Info>}</div>;
// the premium(s) with the highest / lowest value: one or two by name, more as "N premiums" with their range under it
const ext = (rows, f, hi, fmt) => {
  const ok = rows.filter(r => f(r) != null && isFinite(f(r))); if (!ok.length) return ["—", null];
  const v = ok.reduce((a, r) => (hi ? Math.max(a, f(r)) : Math.min(a, f(r))), f(ok[0])), same = ok.filter(r => f(r) === v);
  if (same.length <= 2) return [same.map(r => `₹${r.premium}`).join(" · "), fmt(v)];
  return [`${same.length} premiums`, `₹${same[0].premium} to ₹${same[same.length - 1].premium} · ${fmt(v)}`];
};
const secsTxt = v => (v < 1 ? "under 1 s" : `about ${v} s`);
const CHART_TABS = [["liq", "Liquidity"], ["speed", "Fill speed"], ["track", "Follows the index"], ["stop", "Stop loss"], ["trend", "Trend over time"]];

// round 4 (owner 2026-12-24: "the best high-liquid premium — fills lots of lots in very little time, tracks the index (spot and futures), does not hunt
// the stop loss … where the liquidity lies … keep the UI very simple, the graphs and data are still confusing"): the best card with four ✓ / ✗ lines,
// one comparison table, one liquidity chart; the earlier charts and the full table stay under "More detail".
const PARTS = [["fill", "Fills"], ["track", "Tracks"], ["hunt", "Stops"], ["earn", "Earns"]];
export const Checks = ({ items }) => <ul className="pf-checks" id="pf-checks">{(items || []).map(c => <li key={c.k} data-k={c.k} data-ok={c.ok ? 1 : 0} className={c.ok ? "pf-ck-y" : "pf-ck-n"}>
  <i aria-hidden="true">{c.ok ? "✓" : "✗"}</i><div><b>{c.label}</b><span>{c.text}</span></div></li>)}</ul>;
export const fmtN = v => (v == null ? "—" : v >= 100 ? Math.round(v).toLocaleString("en-IN") : v);
const rs = v => (v == null ? "—" : inr(Math.round(v)));            // whole rupees in the compact tables
function CmpTable({ P, nowP, busy, use }) {
  const rows = P.rows.filter(r => r.best);
  const rb = r => (r.best || {}).raw || {};
  return (<div className="tw pf-tw" id="pf-cmp"><table className="t"><thead><tr><th>Premium</th><th title="25 % each: fills · tracks · stop losses · earns">Score</th>
    <th className="num" title="median contracts (in lots) traded a minute at this premium, every stored strike — latest 6 months">Lots a minute</th>
    <th className="num" title="your lots, at that pace">Your order fills in</th>
    <th className="num" title="how closely the premium moved with the index · with the futures, minute by minute (100 % = always together)">Moves with index · futures</th>
    <th className="num" title="how fast it falls when the index turns against your leg ÷ how fast it rises when it helps: above 1 = it hunts stop losses">Falls ÷ rises</th>
    <th className="num" title="₹ earned after the cost of thin trading, per ₹100 of premium · latest 6 months / all history">₹ per ₹100 · 6 m / all</th>
    <th className="num" title="profit after the cost of thin trading · latest 6 months / all history">Profit · 6 m / all</th><th/></tr></thead>
    <tbody>{rows.map(r => { const b = rb(r), sc = r.best.score, pool = r.best.pool;
      return (<tr key={r.premium} data-p={r.premium} className={r.premium === P.recommended ? "pf-rec-row" : ""}>
        <td style={{ whiteSpace: "nowrap" }}><b>₹{r.premium}</b>{r.premium === P.recommended && <span className="chip pf-chip">best</span>}{r.premium === nowP && <span className="chip">now</span>}</td>
        <td title={pool ? PARTS.map(([k, l]) => `${l} ${r.best.parts[k]}`).join(" · ") : "did not pass the checks (profit after liquidity, enough trades, fills within a minute)"}>
          {pool ? <span className="pf-sbar"><i style={{ width: `${sc}%` }}/><em>{Math.round(sc)}</em></span> : <span className="muted small">not eligible</span>}</td>
        <td className="num">{fmtN(b.lpm)}</td><td className="num">{b.secs == null ? "—" : b.secs < 1 ? "under 1 s" : b.secs >= 60 ? `${Math.round(b.secs / 6) / 10} min` : `${b.secs} s`}</td>
        <td className="num">{b.corr != null ? `${b.corr}%` : "—"} · {b.corr_f != null ? `${b.corr_f}%` : "—"}</td>
        <td className={`num${b.ratio > 1.1 ? " down" : ""}`}>{b.ratio != null ? `${b.ratio}×` : "—"}</td>
        <td className="num">{b.rop != null ? `₹${b.rop}` : "—"} / {b.rop_whole != null ? `₹${b.rop_whole}` : "—"}</td>
        <td className="num" style={{ whiteSpace: "nowrap" }}><b className={r.recent.profit_after >= 0 ? "up" : "down"}>{rs(r.recent.profit_after)}</b> / {rs(r.whole.profit_after)}</td>
        <td><button type="button" className="ghost sm" disabled={busy} onClick={() => use(r.premium)}>Use</button></td></tr>); })}</tbody></table></div>);
}
function LiqChart({ P }) {
  const [by, setBy] = useState("premium");
  const m = P.market; if (!m) return null;
  const pick = P.recommended;
  const items = by === "premium" ? m.bands.map(b => ({ key: b.premium, label: `₹${b.premium}`, g: b.recent || b.whole, hi: b.premium === pick }))
    : m.places.filter(x => Math.abs(x.off) <= (P.off_max || 40)).map(x => ({ key: x.off, label: posTxt(x.off), g: x.recent || x.whole, hi: false, place: true }));
  const ok = items.filter(it => it.g);
  if (ok.length < 2) return <p className="muted small">Not enough market data to draw it.</p>;
  const n = ok.length, top = Math.max(1, ...ok.map(it => it.g.lpm || 0)), y1 = niceMax(top * 1.05);
  const peak = ok.reduce((a, it) => ((it.g.lpm || 0) > (a.g.lpm || 0) ? it : a), ok[0]);
  const tip = i => { const it = ok[i], g = it.g; return { title: it.place ? `${it.label} · premium about ₹${fmtN(g.premium)}` : `${it.label} premium${it.hi ? " · the best" : ""}`, rows: [
    ["Lots traded a minute (median)", fmtN(g.lpm)], ["A slow minute (1 in 4)", fmtN(g.lpm_lo)], ["Minutes with a trade", `${g.traded}%`],
    it.place ? null : ["Usually sits at", posTxt(Math.round(g.place))], ["Moves with index · futures", `${g.corr ?? "—"}% · ${g.corr_f ?? "—"}%`],
    ["Falls ÷ rises", g.ratio != null ? `${g.ratio}×` : "—"], g.oi != null ? ["Open interest (lots)", fmtN(g.oi)] : null] }; };
  const draw = (W, H, hi) => { const X = i => colX(i, n, W), Y = v => PAD.t + (H - PAD.t - PAD.b) * (1 - v / y1), bw = Math.max(3, Math.min(26, (W - PAD.l - PAD.r) / n * 0.72));
    return (<>{yGrid(tickList(0, y1), Y, W, v => fmtN(Math.round(v * 10) / 10))}{xLabels(n, W, i => ok[i].label, H)}
      {ok.map((it, i) => <rect key={it.key} x={X(i) - bw / 2} y={Y(it.g.lpm || 0)} width={bw} height={Math.max(1, Y(0) - Y(it.g.lpm || 0))} rx="3"
        fill={it.hi ? "var(--long)" : it.place && it.key === 0 ? "var(--c2)" : "var(--c1)"} opacity={hi == null || hi === i ? 1 : 0.55}/>)}
      {ok.map((it, i) => (n <= 16 || it.hi || it === peak) && <text key={`t${it.key}`} x={X(i)} y={Y(it.g.lpm || 0) - 6} textAnchor="middle" fontSize="11.5" fill="var(--t2)">{fmtN(it.g.lpm)}</text>)}</>); };
  return (<div className="pf-liq" id="pf-liq">
    <div className="row" style={{ justifyContent: "space-between", alignItems: "center", gap: 8 }}>
      <h4 style={{ margin: 0 }}>Where the liquidity lies</h4>
      <span className="seg sm" id="pf-liq-by">{[["premium", "By premium"], ["place", "By strike (ITM / ATM / OTM)"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={by === k ? "on" : ""} onClick={() => setBy(k)}>{l}</button>)}</span></div>
    <p className="muted small" id="pf-liq-say" style={{ margin: 0 }}>Every stored strike and every minute of {P.label ? P.label.toLowerCase() : "this expiry"} · latest 6 months ({fmtN(m.days)} days scanned in all).
      Most traded: <b>{peak.label}</b> with {fmtN(peak.g.lpm)} lots a minute.</p>
    <HoverChart id="pf-liq-c" label="Lots traded a minute" n={n} tip={tip} draw={draw}/>
    <Legend items={[{ label: "lots traded a minute (median)", color: "var(--c1)", bar: true }, ...(by === "premium" && pick != null ? [{ label: "the best premium", color: "var(--long)", bar: true }] : []),
      ...(by === "place" ? [{ label: "ATM", color: "var(--c2)", bar: true }] : [])]}/></div>);
}

export function PremReport({ job, q }) {
  const P0 = job.result.premfind, base = job.strategy.base, sets = P0.sets || null, B = P0.best;
  const [si, setSi] = useState(P0.best_set ?? 0);
  const P = sets ? { ...P0, ...sets[si] } : P0;                    // the expiry on screen (the deep search: one set per expiry)
  const [chart, setChart] = useState("liq"), [grid, setGrid] = useState(false), [per, setPer] = useState("recent"), [sort, setSort] = useState(["premium", 1]), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const rec = P.rows.find(r => r.premium === P.recommended), cur = P.current, v4 = P0.v === 4;
  const nowP = P.now && P.now.by === "premium" ? +P.now.premium : null;
  const SUB = { secs: "speed", corr: "track", per100: "track", stuck: "track", sl: "stop", early: "stop" };
  const val = (r, k) => (k === "premium" ? r.premium : k === "paid" ? r[per].premium : SUB[k] ? v2(r, per, SUB[k], k) : r[per][k]);
  const rows = [...P.rows].sort((a, b) => sort[1] * ((val(a, sort[0]) ?? -1e18) - (val(b, sort[0]) ?? -1e18)));
  const use = async (x, kind = P.kind) => {
    setBusy(true); setErr(""); const w = window.open("", "_blank");
    try {
      const [ci, li] = P.leg_at, peer = optionLegs(base, !!P0.split).find(l => l.ci === ci && l.li === li)?.peer ?? null, k2 = kind && kind !== P0.own_kind ? kind : null;
      const nm = `${q.name} · ${P0.cp ? P0.cp + " " : ""}premium ₹${x}${k2 ? ` · ${EXP_SHORT[k2] || k2}` : ""}`.slice(0, 80);
      const r = await api("/api/quants", { method: "POST", json: { name: nm, folder_id: q.folder_id, strategy: withPremium(base, ci, li, peer, x, k2, !!P0.split), run: true, fit_dates: true } });
      if (w) w.location.href = `/quants/${r.id}`; else go(`/quants/${r.id}`);
    } catch (e) { if (w) w.close(); setErr(e.message); } finally { setBusy(false); }
  };
  const th = (k, l, t) => <th className={k === "premium" ? "" : "num"} title={t} style={{ cursor: "pointer" }} onClick={() => setSort([k, sort[0] === k ? -sort[1] : -1])}>{l}{sort[0] === k ? (sort[1] > 0 ? " ↑" : " ↓") : ""}</th>;
  const G = g => <b className={GRADE_CLS[g] || ""}>{g}</b>;
  const nz = x => (x == null ? "—" : x);
  const extra = r => { const sp = v2(r, per, "speed", "secs"), tk = (r[per] || {}).track || {}, st = (r[per] || {}).stop || {};
    return <><td className="num">{sp == null ? "—" : sp < 1 ? "< 1" : sp}</td><td className="num">{nz(tk.corr)}</td>
      <td className="num" title={tk.with != null ? `with you ₹${tk.with} · against you ₹${tk.against} per 100 points` : ""}>{nz(tk.per100)}</td><td className="num">{nz(tk.stuck)}</td>
      <td className="num">{nz(st.sl)}</td><td className="num">{nz(st.early)}</td></>; };
  const oldBody = (<>
      <div className="pf-tiles">
        <div className="ok" id="pf-rec"><span>Recommended premium</span><b>{rec ? `₹${rec.premium}` : "—"}</b>
          <small>{rec ? <>latest 6 months {G(rec.recent.grade)} ({rec.recent.score}) · whole {G(rec.whole.grade)} ({rec.whole.score}) · usually <b id="pf-rec-where">{posTxt((rec.recent.where || rec.whole.where || {}).typical)}</b></> : "none"}</small></div>
        <div id="pf-now"><span>Your quant now</span><b>{nowP != null ? `₹${nowP}` : strikeTxt(P.now)}</b>
          <small>latest 6 months {G(cur.recent.grade)} ({cur.recent.score}) · whole {G(cur.whole.grade)} ({cur.whole.score}) · usually <b>{posTxt((cur.recent.where || cur.whole.where || {}).typical)}</b></small></div>
        <div><span>Filled in the minute · recommended / now</span><b>{rec ? pct(rec.recent.fill) : "—"} / {pct(cur.recent.fill)}</b><small>entry and exit minute both traded · latest 6 months</small></div>
        <div><span>Profit after liquidity · recommended / now</span><b>{rec ? inr(rec.recent.profit_after) : "—"} / {inr(cur.recent.profit_after)}</b><small>latest 6 months · whole {rec ? inr(rec.whole.profit_after) : "—"} / {inr(cur.whole.profit_after)}</small></div>
      </div>
      {P.trend && <div className="pf-trend" id="pf-trend"><span>Best premium now</span>
        {[["m1", "latest 1 month"], ["m3", "latest 3 months"], ["m6", "latest 6 months"]].map(([k, l]) => <b key={k} data-k={k}>{P.trend[k] != null ? `₹${P.trend[k]}` : "—"}<small>{l}</small></b>)}
        <Info label="About the best premium now">Over each window: among the liquid premiums (score 65 or more) that made money after liquidity with at least 3 trades, the one that earned the most per ₹100 of premium.
          A premium that was best years ago may not be the best today — the timeline under "Trend over time" shows each month's.</Info></div>}
      {P.years && P.years.length > 0 && <div className="pf-years" id="pf-years"><span>Best premium by year</span>
        {P.years.map(y => { const r = y.best != null ? rowAt(y.rows, y.best) || [] : [];
          return <b key={y.y} data-y={y.y} title={y.best != null ? `${y.y}: ₹${y.best} · ${r[2]} trades · profit after liquidity ${inr(r[0])}` : `${y.y}: too few trades`}>
            {y.best != null ? `₹${y.best}` : "—"}<small>{y.y}{y.best != null ? ` · ${r[2]} trades` : ""}</small></b>; })}
        {P.trend && P.trend.whole != null && <b className="all" data-y="all">₹{P.trend.whole}<small>all years</small></b>}</div>}
      <div className="seg sm pf-ctabs" id="pf-ctabs" role="tablist">{CHART_TABS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={chart === k} data-c={k}
        className={chart === k ? "on" : ""} onClick={() => setChart(k)}>{l}</button>)}</div>
      {chart === "liq" && <><Stats id="pf-s-liq" items={[["Most liquid", ...ext(P.rows, r => r[per].score, true, v => `score ${v}`)],
          ["Least liquid", ...ext(P.rows, r => r[per].score, false, v => `score ${v}`)]]}
          info="0 – 100 for each premium: did your entry and exit minutes have a trade, did it trade while you held it, how many contracts traded around you and the open interest. Very liquid 80+ · Liquid 65+ · Thin 45+."/>
        <ScoreChart rows={P.rows} rec={P.recommended} now={nowP}/></>}
      {chart === "speed" && <><Stats id="pf-s-speed" items={[["Fastest fill", ...ext(P.rows, r => v2(r, per, "speed", "secs"), false, secsTxt)],
          ["Slowest fill", ...ext(P.rows, r => v2(r, per, "speed", "secs"), true, secsTxt)]]}
          info="About how many seconds the market took to fill your quantity at your entry minute's pace (60 × your quantity ÷ the contracts traded in that minute). Lens has minute data, not every trade: an estimate, good for comparing premiums."/>
        <LineChart id="pf-c-speed" rows={P.rows} unit=" s" label="Estimated seconds to fill"
          series={[{ label: "seconds to fill your order (lower = faster)", color: "var(--c1)", bar: true, get: r => v2(r, per, "speed", "secs") }]}
          tip={r => ({ title: `₹${r.premium} premium`, rows: [["Time to fill your order", v2(r, per, "speed", "secs") != null ? secsTxt(v2(r, per, "speed", "secs")) : "—"],
            ["Filled within 5 seconds", pct(v2(r, per, "speed", "fast"))], ["Entry minute had no trade", pct(v2(r, per, "speed", "none"))], ["Trades", r[per].legs ?? r[per].trades]] })}/></>}
      {chart === "track" && <><Stats id="pf-s-track" items={[["Follows the index best", ...ext(P.rows, r => v2(r, per, "track", "corr"), true, v => `${v}%`)],
          ["Most stuck minutes", ...ext(P.rows, r => v2(r, per, "track", "stuck"), true, v => `${v}% of minutes`)]]}
          info="Minute by minute while each trade was held: how closely the premium moved with the index (100 % = always together), how many rupees it moved for 100 index points, the minutes the index moved but the premium did not change (stuck), and the part of its move that came a minute late."/>
        <LineChart id="pf-c-track" rows={P.rows} max={100} label="How the premium follows the index"
          series={[{ label: "moves with the index", color: "var(--c1)", get: r => v2(r, per, "track", "corr") },
                   { label: "stuck minutes", color: "var(--short)", get: r => v2(r, per, "track", "stuck") },
                   { label: "moves a minute late", color: "var(--t2)", dash: true, get: r => v2(r, per, "track", "late") }]}
          tip={r => { const t = (r[per] || {}).track || {}; return { title: `₹${r.premium} premium`, rows: [["Moves with the index", pct(t.corr)],
            ["For 100 index points", t.per100 != null ? `₹${t.per100}` : "—"], ["· index going your way", t.with != null ? `₹${t.with}` : "—"], ["· index going against you", t.against != null ? `₹${t.against}` : "—"],
            ["Stuck minutes", pct(t.stuck)], ["Moves a minute late", pct(t.late)]] }; }}/></>}
      {chart === "stop" && <><Stats id="pf-s-stop" items={[["Fewest stop losses", ...ext(P.rows, r => v2(r, per, "stop", "sl"), false, v => `${v}% of trades`)],
          ["Most stop losses", ...ext(P.rows, r => v2(r, per, "stop", "sl"), true, v => `${v}% of trades`)],
          P.rows.some(r => v2(r, per, "stop", "n_early") > 0) ? ["Most early stops", ...ext(P.rows, r => (v2(r, per, "stop", "n_early") > 0 ? v2(r, per, "stop", "early") : null), true, v => `${v}% of its stops`)]
            : ["Early stops", "none", "no premium was stopped before the index moved"]]}
          info="Red = the share of trades closed by the stop loss. Orange = of those stops, the share that came early: the premium fell to the stop while the index had moved less than half of what that loss would normally need — the premium ran ahead of the index against you. Avoid premiums with tall orange bars."/>
        <LineChart id="pf-c-stop" rows={P.rows} label="Stop loss"
          series={[{ label: "trades closed by the stop loss", color: "var(--short)", bar: true, get: r => v2(r, per, "stop", "sl") },
                   { label: "of those, early (the index barely moved)", color: "var(--mixed)", bar: true, get: r => v2(r, per, "stop", "early") }]}
          tip={r => { const t = (r[per] || {}).stop || {}, n = r[per].legs ?? r[per].trades;
            return { title: `₹${r.premium} premium`, rows: [["Trades", n], ["Stop loss hit", t.n_sl != null ? `${t.n_sl} of ${n} · ${t.sl}%` : "—"],
              ["Early stops", t.n_sl ? `${t.n_early} of ${t.n_sl}${t.early != null ? ` · ${t.early}%` : ""}` : "—"], ["Trailing stop hit", pct(t.tsl)]] }; }}/></>}
      {chart === "trend" && <><Stats id="pf-s-trend" items={[]}
          info="Each dot = the best premium of that month (liquid, profitable after liquidity, the most earned per ₹100 of premium, 2 trades or more); the last three months are green. One month alone jumps around — follow the orange 3-month line."/>
        <Timeline P={P}/></>}
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="seg sm" id="pf-per">{[["recent", "Latest 6 months"], ["whole", "Whole period"]].map(([k, l]) => <button key={k} type="button" data-v={k} className={per === k ? "on" : ""} onClick={() => setPer(k)}>{l}</button>)}</span>
        <Info label="How the liquidity score is made">0 – 100: 35 % filled in the minute (your entry minute and your exit minute both had a trade), 25 % alive while held (the share of minutes from
          entry to exit with a trade), 25 % depth (the median contracts traded a minute around your trade, full at 5 × your quantity), 15 % open interest (full at 50 × your
          quantity). Very liquid ≥ 80 · Liquid ≥ 65 · Thin ≥ 45 · Illiquid below. "Profit after liquidity" takes off what thin trading would have cost (an estimate: half the
          minute's high – low range at each fill, more for a big order against that minute's volume, three times when nothing traded) — the backtest's own slippage is in it too.</Info>
        {rec && <button type="button" className="primary sm" id="pf-use-rec" disabled={busy} onClick={() => use(rec.premium)}>Use ₹{rec.premium} as a new quant</button>}
      </div>
      <div className="tw pf-tw"><table className="t" id="pf-t"><thead><tr>
        {th("premium", "Premium")}<th title="Where its contracts sat from the ATM (the index at your signal, rounded to the strike step): the usual place, then the middle 80 % of your trades">Where it sits</th>{th("score", "Liquidity")}{th("fill", "Filled in the minute", "entry and exit minute both traded")}{th("alive", "Alive while held", "share of the held minutes with a trade")}
        {th("depth", "Depth × your qty", "median contracts traded a minute ÷ your quantity")}{th("oi", "OI × your qty")}{th("paid", "Paid (median)", "the median premium paid at the entry")}
        {th("secs", "Fill ~ s", "estimated seconds to fill your order at the entry minute's pace")}{th("corr", "Follows %", "how closely the premium moves with the index while held")}
        {th("per100", "₹ / 100 pts", "how much the premium moves per 100 index points (with you · against you)")}{th("stuck", "Stuck %", "minutes the index moved 0.04 % or more and the premium did not")}
        {th("sl", "SL hit %", "trades closed by the stop loss")}{th("early", "Early SL %", "of those, the index barely moved")}
        {th("trades", "Trades")}{th("illiquid", "Illiquid trades", "no price movement from entry to exit")}{th("profit", "Profit")}{th("profit_after", "Profit after liquidity")}{th("max_dd_after", "Worst fall after")}<th/></tr></thead>
        <tbody>
          <tr className="pf-now-row" data-p="now"><td><b>Now</b> <span className="muted small">{strikeTxt(P.now)}</span></td><td title={whereTip(cur[per].where)}>{whereTxt(cur[per].where)}</td><td className="num">{G(cur[per].grade)} {cur[per].score}</td>
            <td className="num">{pct(cur[per].fill)}</td><td className="num">{pct(cur[per].alive)}</td><td className="num">{cur[per].depth ?? "—"}</td><td className="num">{cur[per].oi ?? "—"}</td>
            <td className="num">{cur[per].premium != null ? `₹${cur[per].premium}` : "—"}</td>{extra(cur)}<td className="num">{cur[per].trades}</td><td className="num">{cur[per].illiquid ?? 0}</td>
            <td className="num">{inr(cur[per].profit)}</td><td className="num"><b>{inr(cur[per].profit_after)}</b></td><td className="num">{cur[per].max_dd_after != null ? inr(cur[per].max_dd_after) : "—"}</td><td/></tr>
          {rows.map(r => { const v = r[per]; return <tr key={r.premium} data-p={r.premium} className={r.premium === P.recommended ? "pf-rec-row" : ""}>
            <td><b>₹{r.premium}</b>{r.premium === P.recommended && <span className="chip pf-chip">recommended</span>}{r.premium === nowP && <span className="chip">now</span>}</td>
            <td className="pf-where-c" title={whereTip(v.where)}>{whereTxt(v.where)}</td>
            <td className="num">{G(v.grade)} {v.score}</td><td className="num">{pct(v.fill)}</td><td className="num">{pct(v.alive)}</td><td className="num">{v.depth ?? "—"}</td><td className="num">{v.oi ?? "—"}</td>
            <td className="num">{v.premium != null ? `₹${v.premium}` : "—"}</td>{extra(r)}<td className="num">{v.trades}</td><td className="num">{v.illiquid ?? 0}</td><td className="num">{inr(v.profit)}</td>
            <td className="num"><b className={v.profit_after >= 0 ? "up" : "down"}>{inr(v.profit_after)}</b></td><td className="num">{v.max_dd_after != null ? inr(v.max_dd_after) : "—"}</td>
            <td><button type="button" className="ghost sm" disabled={busy} onClick={() => use(r.premium)}>Use</button></td></tr>; })}
        </tbody></table></div>
      <div className="row"><button type="button" className="ghost sm" id="pf-where-btn" aria-expanded={grid} onClick={() => setGrid(!grid)}>{grid ? "Hide" : "Show"} where each premium sits (ITM / ATM / OTM)</button>
        <span className="muted small">The share of your trades whose contract sat at each place from the ATM — {per === "recent" ? "latest 6 months" : "whole period"}.</span></div>
      {grid && <WhereGrid rows={P.rows} cur={cur} per={per} rec={P.recommended}/>}
  </>);
  return (<>
    <div className="card c-pad" id="pf-rep">
      <div className="c-h"><h3>Premium Finder · {P.leg}{sets && sets.length > 1 ? ` · ${P.label}` : ""}</h3><span className="muted small">your quant now: {strikeTxt(P.now)} · whole period {P.from} → {P.to} · latest 6 months from {P.since}</span></div>
      {B && <div className={`pf-best${B.ok ? "" : " weak"}`} id="pf-best">
        <div className="pf-best-main"><span>The best {P0.cp || ""} premium</span><b id="pf-best-p">₹{B.premium}</b>
          {sets && sets.length > 1 && <em id="pf-best-k">{B.label}</em>}</div>
        {v4 ? <div className="pf-best-mid"><Checks items={B.checks}/>
          <p className="muted small" style={{ margin: 0 }} id="pf-best-more">Best over all of history: <b id="pf-best-hist">{B.whole != null ? `₹${B.whole}` : "—"}</b> ({B.from} → {B.to}) · your quant now: {strikeTxt(P0.now)}
            {B.parts && <> · score {Math.round(B.score)} ({PARTS.map(([k, l]) => `${l.toLowerCase()} ${B.parts[k]}`).join(", ")})</>}</p></div>
        : <div className="pf-best-facts">
          <div><span>Best now (latest 6 months)</span><b>{B.now != null ? `₹${B.now}` : "—"}</b></div>
          <div><span>Best over all of history</span><b id="pf-best-hist">{B.whole != null ? `₹${B.whole}` : "—"}</b><small>{B.from} → {B.to}</small></div>
          <div><span>Its profit after liquidity</span><b>{inr(B.recent_profit)}</b><small>latest 6 months · all {inr(B.whole_profit)}</small></div>
          <div><span>Liquidity now</span><b>{B.score}</b><small>{B.grade}</small></div>
        </div>}
        <div className="pf-best-go"><button type="button" className="primary" id="pf-use-best" disabled={busy} onClick={() => use(B.premium, B.kind)}>Use ₹{B.premium} as a new quant</button>
          {v4 ? <Info label="How the best premium is chosen">Every premium tried is backtested with your quant, and the market itself is scanned: every stored strike, every minute
            of each expiry. Each premium gets four marks (25 % each, on fixed scales): <b>fills</b> — lots traded a minute at that premium (full marks at 20 × your lots) and the
            minutes with a trade; <b>tracks</b> — how closely it moved with the index and the futures (50 % → 90 %), less the minutes it stayed stuck; <b>stop losses</b> — how
            much faster it falls when the index turns against you than it rises when it helps (0.9× = full, 1.3× = none), and the stop losses hit while the index had barely
            moved; <b>earns</b> — rupees after the cost of thin trading per ₹100 of premium (latest 6 months and all history) and profit ÷ worst fall, against the best premium
            tried. Never rupees alone — a dearer premium always makes more rupees a point. Only premiums that earn after liquidity in both periods, have enough trades and fill your lots
            within a minute can be the best. Between expiries the same four marks decide. {B.ok ? "" : "No premium met every condition — this is the best of the rest."}</Info>
          : <Info label="How the best premium is chosen">On every expiry: the premium that is liquid now (score 65+) and over all its stored history (55+), earns after
            liquidity over the whole history, and earns the most after liquidity in the latest 6 months. Then, between the expiries, the one that earns the most in
            the latest 6 months. {B.ok ? "" : "No premium met all of it — this is the most liquid one."}</Info>}</div>
      </div>}
      {sets && sets.length > 1 && <div className="tw" id="pf-sets"><table className="t"><thead><tr><th>Expiry</th><th>Stored</th>{v4 ? <><th className="num">Its pick</th>
        <th className="num">Checks met</th><th className="num">Lots a minute</th><th className="num">Moves with index</th><th className="num">₹ per ₹100 · 6 m</th></> : <><th className="num">Best now</th>
        <th className="num">Best over its history</th><th className="num">Its pick</th></>}<th className="num">{v4 ? "Profit · 6 m / all" : "Its profit after liquidity · 6 months / all"}</th></tr></thead>
        <tbody>{sets.map((x, k) => { const r = x.rows.find(y => y.premium === x.recommended), b = ((r || {}).best || {}).raw || {};
          return (<tr key={k} data-k={x.kind} className={`${k === si ? "on" : ""}${k === P0.best_set ? " pf-rec-row" : ""}`} style={{ cursor: "pointer" }} onClick={() => setSi(k)}>
            <td><b>{x.label}</b>{k === P0.best_set && <span className="chip pf-chip">best</span>}{x.kind === P0.own_kind && <span className="muted small"> · your quant's</span>}</td>
            <td className="muted small" style={{ whiteSpace: "nowrap" }}>{x.from.slice(0, 7)} → {x.to.slice(0, 7)}{x.ended && <b className="warn"> · data ended — not a choice for now</b>}</td>
            {v4 ? <><td className="num"><b>{x.recommended != null ? `₹${x.recommended}` : "—"}</b></td><td className="num">{x.checks ? `${x.checks.filter(c => c.ok).length} of 4` : "—"}</td>
              <td className="num">{fmtN(b.lpm)}</td><td className="num">{b.corr != null ? `${b.corr}%` : "—"}</td><td className="num">{b.rop != null ? `₹${b.rop}` : "—"}</td></>
            : <><td className="num">{x.trend.m6 != null ? `₹${x.trend.m6}` : "—"}</td><td className="num">{x.trend.whole != null ? `₹${x.trend.whole}` : "—"}</td>
            <td className="num"><b>{x.recommended != null ? `₹${x.recommended}` : "—"}</b></td></>}<td className="num" style={{ whiteSpace: "nowrap" }}>{r ? (v4 ? `${rs(r.recent.profit_after)} / ${rs(r.whole.profit_after)}` : `${inr(r.recent.profit_after)} / ${inr(r.whole.profit_after)}`) : "—"}</td></tr>); })}</tbody></table>
        <p className="muted small" style={{ margin: "4px 0 0" }}>Click an expiry to see its numbers below.</p></div>}
      <p className="note" id="pf-why" style={{ margin: 0 }}>{P.why}</p>
      {v4 && <><h4 style={{ margin: "4px 0 0" }}>How the premiums compare <span className="muted small">· {P.label || ""} · latest 6 months unless it says all</span></h4>
        <CmpTable P={P} nowP={nowP} busy={busy} use={use}/><LiqChart P={P}/></>}
      {err && <div className="err-box" role="alert">{err}</div>}
      {v4 ? <details className="pf-more" id="pf-more"><summary>More detail — every number per premium, the charts by trade, year by year</summary><div className="pf-more-in">{oldBody}</div></details> : oldBody}
    </div>
  </>);
}
