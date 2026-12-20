// Result charts (dataviz rules: one axis, thin marks, recessive grid, hover readouts, labels so colour is never alone; palette checked with
// the validator — hit #0891b2 / miss #d97706, profit / loss --long / --short, leg lines = the reference categorical order --c1 … --c8).
import React, { useEffect, useRef, useState } from "react";
import { inr, inrShort } from "./ui.jsx";

function useWidth() {
  const ref = useRef(null), [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(e => setW(Math.max(260, Math.round(e[0].contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}
let uidN = 0;
const useUid = p => useState(() => `${p}${++uidN}`)[0];

const niceTicks = (lo, hi, n = 5) => {
  const span = hi - lo || 1, step0 = span / n, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map(f => f * mag).find(s => s >= step0) || mag * 10;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 100) / 100);
  return out;
};
export const fmtDay = d => new Date(d).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
const fmtMon = (m, long) => new Date(`${m}-01`).toLocaleDateString("en-IN", long ? { month: "long", year: "numeric" } : { month: "short", year: "2-digit" });

// the shared frame of the day charts: x = the traded days in order (so the profit curve and the drawdown below it line up)
const L = 64, R = 12;
const xOf = (n, W) => i => L + (W - L - R) * (n === 1 ? 0.5 : i / (n - 1));
const idxAt = (e, n, W) => { const r = e.currentTarget.getBoundingClientRect(); return Math.max(0, Math.min(n - 1, Math.round((e.clientX - r.left - L) / ((W - L - R) || 1) * (n - 1)))); };
function MonthAxis({ series, x, W, H }) {
  const months = [];
  series.forEach((s, i) => { const m = s[0].slice(0, 7); if (!months.length || months[months.length - 1][0] !== m) months.push([m, i]); });
  const every = Math.max(1, Math.ceil(months.length / Math.max(2, Math.floor((W - L) / 70))));
  let last = -1e9;                                           // a label never crowds the one before it (a month that starts late)
  return months.filter((_, k) => k % every === 0).filter(([, i]) => (x(i) - last >= 56 ? ((last = x(i)), true) : false))
    .map(([m, i]) => <text key={m} x={x(i)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--t2)">{fmtMon(m)}</text>);
}
function YGrid({ ticks, y, W, fmt = inrShort }) {
  return ticks.map(t => <g key={t}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--b1)" strokeDasharray={t === 0 ? "" : "3 4"}/>
    <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--t2)">{fmt(t)}</text></g>);
}
const Tip = ({ x, W, children }) => <div className="tip" style={{ left: Math.min(W - 170, Math.max(0, x + 10)), top: 8 }}>{children}</div>;

// a smooth line through the points that never overshoots them (monotone cubic — Fritsch–Carlson): owner 2026-11-26, "the chart as in
// the image" (Quantman's run summary: a smooth green line over a green fill fading to the axis)
function smooth(pts) {
  const n = pts.length;
  if (n < 3) return pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
  const dx = [], s = [], m = new Array(n);
  for (let i = 0; i < n - 1; i++) { dx.push(pts[i + 1][0] - pts[i][0]); s.push(dx[i] ? (pts[i + 1][1] - pts[i][1]) / dx[i] : 0); }
  m[0] = s[0]; m[n - 1] = s[n - 2];
  for (let i = 1; i < n - 1; i++) m[i] = s[i - 1] * s[i] <= 0 ? 0 : (s[i - 1] + s[i]) / 2;
  for (let i = 0; i < n - 1; i++) {
    if (!s[i]) { m[i] = m[i + 1] = 0; continue; }
    const a = m[i] / s[i], b = m[i + 1] / s[i], h = a * a + b * b;
    if (h > 9) { const t = 3 / Math.sqrt(h); m[i] = t * a * s[i]; m[i + 1] = t * b * s[i]; }
  }
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) {
    const [x0, y0] = pts[i], [x1, y1] = pts[i + 1], k = dx[i] / 3;
    d += `C${(x0 + k).toFixed(1)},${(y0 + m[i] * k).toFixed(1)} ${(x1 - k).toFixed(1)},${(y1 - m[i + 1] * k).toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`;
  }
  return d;
}

// the profit curve on the days that traded — green above zero, red below (owner 2026-11-21)
export function EquityChart({ series, mark }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null), id = useUid("eq");
  const H = 320, T = 12, B = 28;                             // the cumulative P&L a little taller (owner 2026-11-24)
  if (!series || !series.length) return <div ref={ref} className="empty">No trades in this period.</div>;
  const vals = series.map(s => s[1]), lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const ticks = niceTicks(lo, hi, 10), y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const x = xOf(series.length, W), y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0 || 1)), zy = y(0);
  const line = smooth(series.map((s, i) => [x(i), y(s[1])]));
  const area = `M${x(0).toFixed(1)},${zy.toFixed(1)}${line.replace(/^M/, "L")}L${x(series.length - 1).toFixed(1)},${zy.toFixed(1)}Z`;
  const h = hov != null ? series[hov] : null;
  const mi = mark ? series.findIndex(s => s[0] >= mark) : -1, mx = mi > 0 ? (x(mi - 1) + x(mi)) / 2 : null;      // where the unseen days begin
  return (
    <div ref={ref} className="chart" style={{ position: "relative" }}>
      <svg width={W} height={H} role="img" aria-label="Cumulative profit on the days that traded" onMouseMove={e => setHov(idxAt(e, series.length, W))} onMouseLeave={() => setHov(null)} style={{ display: "block" }}>
        <defs><clipPath id={`${id}u`}><rect x="0" y="0" width={W} height={zy}/></clipPath><clipPath id={`${id}d`}><rect x="0" y={zy} width={W} height={Math.max(0, H - zy)}/></clipPath>
          <linearGradient id={`${id}gu`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--long)" stopOpacity=".32"/><stop offset="1" stopColor="var(--long)" stopOpacity=".03"/></linearGradient>
          <linearGradient id={`${id}gd`} x1="0" y1="1" x2="0" y2="0"><stop offset="0" stopColor="var(--short)" stopOpacity=".32"/><stop offset="1" stopColor="var(--short)" stopOpacity=".03"/></linearGradient></defs>
        <YGrid ticks={ticks} y={y} W={W}/><MonthAxis series={series} x={x} W={W} H={H}/>
        <path d={area} fill={`url(#${id}gu)`} clipPath={`url(#${id}u)`}/><path d={area} fill={`url(#${id}gd)`} clipPath={`url(#${id}d)`}/>
        <path d={line} fill="none" stroke="var(--long)" strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" clipPath={`url(#${id}u)`}/>
        <path d={line} fill="none" stroke="var(--short)" strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" clipPath={`url(#${id}d)`}/>
        {mx != null && <g><line x1={mx} x2={mx} y1={T} y2={H - B} stroke="var(--t2)" strokeDasharray="5 4"/>
          <text x={mx + 6} y={T + 12} fontSize="11" fontWeight="600" fill="var(--t2)">unseen days →</text></g>}
        {h && <g><line x1={x(hov)} x2={x(hov)} y1={T} y2={H - B} stroke="var(--t3)" strokeDasharray="2 3"/>
          <circle cx={x(hov)} cy={y(h[1])} r="4.5" fill={h[1] >= 0 ? "var(--long)" : "var(--short)"} stroke="var(--s1)" strokeWidth="2"/></g>}
      </svg>
      {h && <Tip x={x(hov)} W={W}><b>{fmtDay(h[0])}</b><span className={h[1] >= 0 ? "up" : "down"}>{inr(h[1])}</span></Tip>}
    </div>);
}

// a ranking row's profit over the whole period, small (owner 2026-11-28: "the ranking data to also form the P&L line to see the structure"):
// every calendar step of the period (the last value carried over days without trades), its own scale with zero always in view, green above
// zero / red below as the big chart, the dashed line where the unseen days begin, a dot at the end
export function Spark({ curve, days, mark, w = 132, h = 26 }) {
  const id = useUid("sp");
  const N = days.length, nb = Math.max(2, Math.min(w, N));
  const v = new Array(nb);
  let j = 0, last = 0;
  for (let b = 0; b < nb; b++) {
    const e = Math.floor(((b + 1) * N) / nb) - 1;
    while (j < curve.length && curve[j][0] <= e) last = curve[j++][1];
    v[b] = last;
  }
  const lo = Math.min(0, ...v), hi = Math.max(0, ...v), P = 2;
  const x = i => P + (i * (w - 2 * P)) / (nb - 1), y = q => P + (h - 2 * P) * (1 - (q - lo) / (hi - lo || 1)), zy = y(0);
  const line = v.map((q, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(q).toFixed(1)}`).join("");
  const area = `M${x(0).toFixed(1)},${zy.toFixed(1)}${line.replace(/^M/, "L")}L${x(nb - 1).toFixed(1)},${zy.toFixed(1)}Z`;
  const mi = mark ? days.findIndex(d => d >= mark) : -1, mx = mi > 0 ? P + (mi / N) * (w - 2 * P) : null;
  const end = v[nb - 1];
  return (
    <svg className="spark" width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      <defs><clipPath id={`${id}u`}><rect x="0" y="0" width={w} height={zy}/></clipPath><clipPath id={`${id}d`}><rect x="0" y={zy} width={w} height={Math.max(0, h - zy)}/></clipPath></defs>
      <line x1={P} x2={w - P} y1={zy} y2={zy} stroke="var(--b1)" strokeWidth="1"/>
      {mx != null && <line x1={mx} x2={mx} y1="0" y2={h} stroke="var(--t3)" strokeWidth="1" strokeDasharray="2 2"/>}
      <path d={area} fill="var(--long)" fillOpacity=".14" clipPath={`url(#${id}u)`}/><path d={area} fill="var(--short)" fillOpacity=".14" clipPath={`url(#${id}d)`}/>
      <path d={line} fill="none" stroke="var(--long)" strokeWidth="1.6" strokeLinejoin="round" clipPath={`url(#${id}u)`}/>
      <path d={line} fill="none" stroke="var(--short)" strokeWidth="1.6" strokeLinejoin="round" clipPath={`url(#${id}d)`}/>
      <circle cx={x(nb - 1)} cy={y(end)} r="2.4" fill={end >= 0 ? "var(--long)" : "var(--short)"}/>
    </svg>);
}

// the drawdown cycles of a drawdown series ([day, value ≤ 0]) — metrics.dd_cycles' rule (owner 2026-11-28: "properly highlight the drawdown
// cycles"): a fall from a high by at least a quarter of the worst fall counts once, from the day after the high to the day back at it
export function ddCycles(series) {
  const d = series.map(p => -p[1]), mx = Math.max(0, ...d), t = 0.25 * mx, out = [];
  if (!(t > 0)) return out;
  let armed = true, last = -1, cur = null;
  d.forEach((x, i) => {
    if (x <= 1e-9) {
      if (cur) { cur.b = i; out.push(cur); cur = null; }
      armed = true; last = i;
    } else {
      if (armed && x >= t) { cur = { a: last + 1, deep: x, at: i }; armed = false; }
      if (cur && x > cur.deep) { cur.deep = x; cur.at = i; }
    }
  });
  if (cur) { cur.b = d.length - 1; cur.open = true; out.push(cur); }
  const w = out.reduce((k, c, i) => (c.deep > out[k].deep ? i : k), 0);
  if (out.length) out[w].worst = true;
  return out;
}

// below the curve: how far it fell from its best (cumulative, the default) or each traded day's profit as bars (owner 2026-11-21)
export function DrawdownChart({ drawdown, daily, noDaily }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null), [mode, setMode] = useState("cum"), id = useUid("dd");
  const H = 170, T = 10, B = 26;
  const series = mode === "cum" ? drawdown : daily;
  const head = <div className="c-h sub"><h4>{mode === "cum" ? "Drawdown — how far below its best" : "Profit and loss by day"}</h4>
    {!noDaily && <span className="seg" id="r-dd-mode">{[["cum", "Cumulative"], ["day", "Daily"]].map(([k, l]) => <button key={k} type="button" className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>)}</span>}</div>;
  if (!series || !series.length) return <div ref={ref}>{head}</div>;
  const vals = series.map(s => s[1]), lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const ticks = niceTicks(lo, hi, 3), y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const n = series.length, x = xOf(n, W), y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0 || 1)), zy = y(0);
  const bw = Math.max(1, Math.min(14, (W - L - R) / n - 2));
  const line = series.map((s, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(s[1]).toFixed(1)}`).join("");
  const h = hov != null ? series[hov] : null;
  const cyc = mode === "cum" ? ddCycles(series) : [], hc = h ? cyc.findIndex(c => hov >= c.a && hov <= c.b) : -1;
  const half = n > 1 ? (x(1) - x(0)) / 2 : 4;
  return (
    <div ref={ref} className="chart" style={{ position: "relative" }} id="r-dd">
      {head}
      {cyc.length > 0 && <p className="dd-note" id="r-dd-note"><i className="dd-sw"/><b>{cyc.length}</b> drawdown cycle{cyc.length > 1 ? "s" : ""} shaded — each a fall of at
        least {inr(Math.round(0.25 * Math.max(...cyc.map(c => c.deep))))} (a quarter of the worst) before a new high{cyc.some(c => c.open) ? "; the last one has not recovered yet" : ""}.</p>}
      <svg width={W} height={H} role="img" aria-label={mode === "cum" ? "Drawdown by day" : "Profit and loss by day"} onMouseMove={e => setHov(idxAt(e, n, W))} onMouseLeave={() => setHov(null)} style={{ display: "block" }}>
        <defs><clipPath id={id}><rect x={L} y="0" width={W - L - R} height={H}/></clipPath></defs>
        <YGrid ticks={ticks} y={y} W={W}/><MonthAxis series={series} x={x} W={W} H={H}/>
        {cyc.map((c, i) => { const x0 = Math.max(L, x(c.a) - half), x1 = Math.min(W - R, x(c.b) + half), wd = Math.max(2, x1 - x0);
          return <g key={i} className="dd-cyc-b" data-cycle={i + 1}><rect x={x0} y={T} width={wd} height={H - T - B} fill="var(--mixed,#d97706)"
            opacity={hc === i ? .26 : c.worst ? .2 : .11} rx="3"/>
            {wd >= 14 && <text x={x0 + wd / 2} y={T + 11} textAnchor="middle" fontSize="10" fontWeight="700" fill="var(--mixed,#d97706)">{c.worst && wd >= 44 ? `${i + 1} · worst` : i + 1}</text>}</g>; })}
        {mode === "cum" ? <><path d={`M${x(0)},${zy}${line.replace(/^M/, "L")}L${x(n - 1)},${zy}Z`} fill="var(--short)" opacity=".16"/>
          <path d={line} fill="none" stroke="var(--short)" strokeWidth="1.6" strokeLinejoin="round"/></>
          : <g clipPath={`url(#${id})`}>{series.map((s, i) => { const top = y(Math.max(0, s[1])), ht = Math.max(1, Math.abs(y(s[1]) - zy));
            return <rect key={i} x={x(i) - bw / 2} y={top} width={bw} height={ht} rx={bw > 4 ? 2 : 0} fill={s[1] >= 0 ? "var(--long)" : "var(--short)"} opacity={hov == null || hov === i ? 1 : .55}/>; })}</g>}
        {h && <line x1={x(hov)} x2={x(hov)} y1={T} y2={H - B} stroke="var(--t3)" strokeDasharray="2 3"/>}
      </svg>
      {h && <Tip x={x(hov)} W={W}><b>{fmtDay(h[0])}</b><span className={h[1] >= 0 ? "up" : "down"}>{mode === "cum" ? (h[1] < 0 ? `${inr(h[1])} below the best` : "At its best") : inr(h[1])}</span>
        {hc >= 0 && <span className="dd-tip">Cycle {hc + 1} of {cyc.length}{cyc[hc].worst ? " (the worst)" : ""} · deepest {inr(-Math.round(cyc[hc].deep))} · {cyc[hc].b - cyc[hc].a + 1} trading days{cyc[hc].open ? ", not recovered yet" : ""}</span>}</Tip>}
    </div>);
}

// one breakdown row like the owner's reference: hits vs misses, and the profit of the winners vs the loss of the losers
export function SplitRow({ label, v }) {
  const n = v.hit + v.miss || 1, money = v.profit + v.loss || 1;
  return (
    <div className="split">
      <span className="split-l">{label}</span>
      <div className="split-b">
        <div className="split-n"><span>Hit {v.hit}</span><span>Miss {v.miss}</span></div>
        <div className="sbar" title={`Hit ${v.hit} · Miss ${v.miss}`}><i className="hit" style={{ width: `${100 * v.hit / n}%` }}/><i className="miss" style={{ width: `${100 * v.miss / n}%` }}/></div>
      </div>
      <div className="split-b">
        <div className="split-n"><span className="up">{inr(Math.round(v.profit))}</span><span className="down">{inr(-Math.round(v.loss))}</span></div>
        <div className="sbar" title={`Profit ${inr(v.profit)} · Loss ${inr(-v.loss)}`}><i className="pro" style={{ width: `${100 * v.profit / money}%` }}/><i className="los" style={{ width: `${100 * v.loss / money}%` }}/></div>
      </div>
    </div>);
}

// profit and loss by month (owner 2026-11-21: "in the heat grid like the previous one … use the whole space"): rows = years, columns =
// months, green for profit and red for loss, deeper = bigger (diverging, neutral at zero). Pointing at a month shows its profit only; a
// click opens its details under the grid.
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function MonthlyPnl({ months, lite }) {
  const [sel, setSel] = useState(null), [hov, setHov] = useState(null);
  if (!months.length) return <div className="empty">No trades.</div>;
  const by = new Map(months.map(m => [m.key, m])), max = Math.max(...months.map(m => Math.abs(m.pnl))) || 1;
  const years = [...new Set(months.map(m => m.key.slice(0, 4)))].sort();
  const color = m => !m ? "var(--s2)" : `color-mix(in srgb, ${m.pnl >= 0 ? "var(--long)" : "var(--short)"} ${Math.round(18 + 70 * Math.abs(m.pnl) / max)}%, var(--s1))`;
  const s = by.get(sel);
  return (
    <div className="heat" id="r-months">
      <div className="heat-g" style={{ gridTemplateColumns: "48px repeat(12, minmax(0, 1fr))" }}>
        {years.map(y => <React.Fragment key={y}><span className="heat-y">{y}</span>
          {MON.map((mn, k) => { const key = `${y}-${String(k + 1).padStart(2, "0")}`, m = by.get(key);
            return <button key={key} type="button" className={`heat-c ${sel === key ? "on" : ""}`} data-month={key} disabled={!m} style={{ background: color(m) }}
              aria-label={`${mn} ${y}: ${m ? inr(m.pnl) : "no trades"}`} onMouseEnter={() => setHov(m ? key : null)} onMouseLeave={() => setHov(null)}
              onClick={() => !lite && setSel(sel === key ? null : key)}>
              {hov === key && <span className="heat-tip"><b>{fmtMon(key, true)}</b><span className={m.pnl >= 0 ? "up" : "down"}>{inr(m.pnl)}</span></span>}</button>; })}
        </React.Fragment>)}
        <span/>{MON.map(m => <span key={m} className="heat-m">{m}</span>)}
      </div>
      <div className="heat-k"><span className="down">Loss</span><i style={{ background: "linear-gradient(90deg, var(--short), var(--s2), var(--long))" }}/><span className="up">Profit</span>
        <span className="muted">Point at a month for its profit{lite ? "" : " · click it for the details"}</span></div>
      {s && <div className="mp-detail" id="r-month-detail">
        <div className="c-h"><h4>{fmtMon(s.key, true)}</h4><button type="button" className="x" aria-label="Close" onClick={() => setSel(null)}>×</button></div>
        <div className="kvg">
          <span>Profit<b className={s.pnl >= 0 ? "up" : "down"}>{inr(s.pnl)}</b></span>
          <span>Trades<b>{s.trades} · {s.wins} won · {s.losses} lost</b></span>
          <span>Winning probability<b>{s.win_pct}%</b></span>
          <span>Average per trade<b className={s.pnl >= 0 ? "up" : "down"}>{inr(Math.round(s.pnl / s.trades))}</b></span>
          <span>Best trade<b className={s.best >= 0 ? "up" : "down"}>{inr(s.best)}</b></span>
          <span>Worst trade<b className={s.worst >= 0 ? "up" : "down"}>{inr(s.worst)}</b></span>
          <span>Best day<b className={s.best_day[1] >= 0 ? "up" : "down"}>{fmtDay(s.best_day[0])} · {inr(s.best_day[1])}</b></span>
          <span>Worst day<b className={s.worst_day[1] >= 0 ? "up" : "down"}>{fmtDay(s.worst_day[0])} · {inr(s.worst_day[1])}</b></span>
          <span>Days traded<b>{s.days}</b></span>
        </div></div>}
    </div>);
}

// one trade, minute by minute (owner 2026-11-21: "a big chart of that trade's P&L path, its peak and low"): the total in ink, each leg
// in its own colour when there are several, the best and worst moments marked
export function TradeChart({ path }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null);
  const H = 300, T = 14, B = 28, Lt = 64, Rt = 14;
  const n = path.total.length, multi = path.legs.length > 1;
  const all = [0, ...path.total, ...(multi ? path.legs.flatMap(l => l.pnl) : [])];
  const ticks = niceTicks(Math.min(...all), Math.max(...all)), y0 = Math.min(...all, ticks[0]), y1 = Math.max(...all, ticks[ticks.length - 1]);
  const x = i => Lt + (W - Lt - Rt) * (n === 1 ? 0.5 : i / (n - 1)), y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0 || 1));
  const pathOf = vs => vs.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const pk = path.total.indexOf(Math.max(...path.total)), lw = path.total.indexOf(Math.min(...path.total));
  const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((W - Lt) / Math.max(60, path.times[0].length * 6.5 + 18)))));   // a held trade's labels carry the day
  const onMove = e => { const r = e.currentTarget.getBoundingClientRect(); setHov(Math.max(0, Math.min(n - 1, Math.round((e.clientX - r.left - Lt) / ((W - Lt - Rt) || 1) * (n - 1))))); };
  const mark = (i, label, cls) => <g><line x1={Lt} x2={W - Rt} y1={y(path.total[i])} y2={y(path.total[i])} stroke={`var(--${cls})`} strokeDasharray="4 4" opacity=".7"/>
    <circle cx={x(i)} cy={y(path.total[i])} r="5" fill={`var(--${cls})`} stroke="var(--s1)" strokeWidth="2"/>
    <text x={Math.min(W - Rt - 70, Math.max(Lt + 70, x(i)))} y={labelY(y(path.total[i]), cls === "long")} textAnchor="middle" fontSize="11.5" fontWeight="600" fill="var(--t1)">{label} {inr(path.total[i])} · {path.times[i]}</text></g>;
  // a label sits above its point (peak) or below it (low), and flips inside when it would leave the chart
  const labelY = (py, above) => above ? (py - 9 < T + 4 ? py + 18 : py - 9) : (py + 17 > H - B - 2 ? py - 9 : py + 17);
  if (n === 1) return <div ref={ref} className="empty" id="trade-chart">This trade opened and closed within the same minute ({path.times[0]}) — there is no path to draw.</div>;
  return (
    <div ref={ref} className="chart" style={{ position: "relative" }} id="trade-chart">
      <svg width={W} height={H} role="img" aria-label="The trade's profit minute by minute" onMouseMove={onMove} onMouseLeave={() => setHov(null)} style={{ display: "block" }}>
        {ticks.map(t => <g key={t}><line x1={Lt} x2={W - Rt} y1={y(t)} y2={y(t)} stroke="var(--b1)" strokeDasharray={t === 0 ? "" : "3 4"}/>
          <text x={Lt - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--t2)">{inrShort(t)}</text></g>)}
        {path.times.map((t, i) => i % every === 0 ? <text key={t} x={x(i)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--t2)">{t}</text> : null)}
        {multi && path.legs.map((l, k) => <path key={k} d={pathOf(l.pnl)} fill="none" stroke={`var(--c${(k % 8) + 1})`} strokeWidth="1.5" strokeLinejoin="round"/>)}
        <path d={pathOf(path.total)} fill="none" stroke="var(--t1)" strokeWidth="2.4" strokeLinejoin="round"/>
        {mark(pk, "Peak", "long")}{lw !== pk && mark(lw, "Low", "short")}
        {hov != null && <line x1={x(hov)} x2={x(hov)} y1={T} y2={H - B} stroke="var(--t3)" strokeDasharray="2 3"/>}
      </svg>
      {hov != null && <Tip x={x(hov)} W={W}><b>{path.times[hov]}</b>
        <span className={path.total[hov] >= 0 ? "up" : "down"}>{multi ? "Total " : ""}{inr(path.total[hov])}</span>
        {multi && path.legs.map((l, k) => <span key={k} className="tip-leg"><i style={{ background: `var(--c${(k % 8) + 1})` }}/>Leg {k + 1}: {inr(l.pnl[hov])}</span>)}</Tip>}
      {multi && <div className="legend tl">{path.legs.map((l, k) => <span key={k}><i style={{ background: `var(--c${(k % 8) + 1})` }}/>{l.name}</span>)}<span><i style={{ background: "var(--t1)" }}/>Total</span></div>}
    </div>);
}

// the top settings of a sweep together (owner 2026-11-24: "the graph of all the top tests — click one to see its details"): every curve
// thin and grey, #1 in the first series colour, the chosen one in the second and on top; a wide invisible line under each takes the click
export function TopCurves({ days, curves, sel, onSel, mark, names }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null);
  const H = 280, T = 12, B = 28, D = days.length;
  if (!curves || !curves.length) return <div ref={ref} className="empty">No curves to draw.</div>;
  const vals = curves.flatMap(c => c.curve.map(p => p[1])), lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const ticks = niceTicks(lo, hi), y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const x = xOf(D, W), y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0 || 1));
  const path = c => `M${x(0).toFixed(1)},${y(0).toFixed(1)}` + c.curve.map(p => `L${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const mi = mark ? days.findIndex(d => d >= mark) : -1, mx = mi > 0 ? x(mi) : null;
  const order = curves.map((_, i) => i).sort((a, b) => (a === sel) - (b === sel) || (a === 0) - (b === 0));   // the chosen one drawn last
  const h = hov != null ? curves[hov] : null;
  return (
    <div ref={ref} className="chart" style={{ position: "relative" }} id="top-curves">
      <svg width={W} height={H} role="img" aria-label="The profit curves of the top settings">
        <YGrid ticks={ticks} y={y} W={W}/>
        <MonthAxis series={days.map(d => [d])} x={x} W={W} H={H}/>
        {mx != null && <g><line x1={mx} x2={mx} y1={T} y2={H - B} stroke="var(--t2)" strokeDasharray="4 4"/>
          <text x={mx + 6} y={T + 10} fontSize="11" fill="var(--t2)">unseen days →</text></g>}
        {order.map(i => <path key={i} d={path(curves[i])} fill="none" strokeLinejoin="round"
          stroke={i === sel ? "var(--c2)" : i === 0 ? "var(--c1)" : "var(--t3)"} strokeWidth={i === sel ? 2.6 : i === 0 ? 2 : 1.2} opacity={i === sel || i === 0 || i === hov ? 1 : 0.55}/>)}
        {curves.map((c, i) => <path key={`h${i}`} d={path(c)} fill="none" stroke="transparent" strokeWidth="12" style={{ cursor: "pointer" }} data-rank={i + 1}
          onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)} onClick={() => onSel(i)}/>)}
      </svg>
      {h && <Tip x={x(h.curve.length ? h.curve[h.curve.length - 1][0] : 0) - 180} W={W}><b>#{hov + 1}</b><span>{names(hov)}</span>
        <span>ends at {inr(Math.round(h.curve.length ? h.curve[h.curve.length - 1][1] : 0))}</span><small className="muted">click for its details</small></Tip>}
    </div>);
}

// the quant as it is now against an optimized setting, both over the whole period on one axis (owner 2026-11-27: "the comparison of the
// real quant with the optimized output"): the quant now in grey, the optimized setting in --c1, a name at each line's end (colour never
// alone), one crosshair reading both and the difference, the unseen days marked. Points are [run-day index, cumulative profit] on traded days.
// Owner 2026-12-13 ("bring the dotted and blue line label at the right top … just 2 legends … keep the legend simple"): a two-item legend at
// the chart's top right — the dotted grey sample = nowName ("Old quant"), the solid blue sample = optName ("Researched"); no other names.
export function VsChart({ days, now, opt, mark, optName = "Researched", nowName = "Old quant" }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null);
  const H = 300, T = 14, B = 28, D = days.length, RL = 0;             // the names are in the legend above
  if (!D || (!now.length && !opt.length)) return <div ref={ref} className="empty">No trades to draw.</div>;
  const vals = [...now, ...opt].map(p => p[1]), lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const ticks = niceTicks(lo, hi), y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const Wp = Math.max(200, W - RL + R), x = xOf(D, Wp), y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0 || 1));
  const path = c => `M${x(0).toFixed(1)},${y(0).toFixed(1)}` + c.map(p => `L${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const at = (c, i) => { let v = 0; for (const p of c) { if (p[0] > i) break; v = p[1]; } return v; };   // the curve's value on day i
  const mi = mark ? days.findIndex(d => d >= mark) : -1, mx = mi > 0 ? x(mi) : null;
  const move = e => { const r = e.currentTarget.getBoundingClientRect(), px = e.clientX - r.left;
    setHov(px < L || px > Wp - R + 4 ? null : Math.max(0, Math.min(D - 1, Math.round((px - L) / ((Wp - L - R) || 1) * (D - 1))))); };
  const hv = hov != null ? [at(now, hov), at(opt, hov)] : null;
  return (
    <div className="vs-wrap">
    <div className="vs-legend" id="vs-legend">
      <span data-leg="now"><svg width="26" height="10" aria-hidden="true"><line x1="1" x2="25" y1="5" y2="5" stroke="var(--t2)" strokeWidth="2" strokeDasharray="6 4"/></svg>
{nowName}</span>
      <span data-leg="opt"><svg width="26" height="10" aria-hidden="true"><line x1="1" x2="25" y1="5" y2="5" stroke="var(--c1)" strokeWidth="2.6"/></svg>
{optName}</span>
    </div>
    <div ref={ref} className="chart" style={{ position: "relative" }} id="vs-chart">
      <svg width={W} height={H} role="img" aria-label={`Cumulative profit: ${nowName} (dotted) against ${optName} (blue)`} onMouseMove={move} onMouseLeave={() => setHov(null)} style={{ display: "block" }}>
        <YGrid ticks={ticks} y={y} W={Wp}/>
        <MonthAxis series={days.map(d => [d])} x={x} W={Wp} H={H}/>
        {mx != null && <g><line x1={mx} x2={mx} y1={T} y2={H - B} stroke="var(--t2)" strokeDasharray="5 4"/>
          <text x={mx + 6} y={T + 10} fontSize="11" fontWeight="600" fill="var(--t2)">unseen days →</text></g>}
        <path d={path(now)} fill="none" stroke="var(--t2)" strokeWidth="2" strokeLinejoin="round" strokeDasharray="6 4" data-line="now"/>
        <path d={path(opt)} fill="none" stroke="var(--c1)" strokeWidth="2.4" strokeLinejoin="round" data-line="opt"/>
        {hv && <g><line x1={x(hov)} x2={x(hov)} y1={T} y2={H - B} stroke="var(--t3)" strokeDasharray="2 3"/>
          <circle cx={x(hov)} cy={y(hv[0])} r="4" fill="var(--t2)" stroke="var(--s1)" strokeWidth="2"/>
          <circle cx={x(hov)} cy={y(hv[1])} r="4.5" fill="var(--c1)" stroke="var(--s1)" strokeWidth="2"/></g>}
      </svg>
      {hv && <Tip x={x(hov)} W={W}><b>{fmtDay(days[hov])}</b><span>{nowName} <b>{inr(Math.round(hv[0]))}</b></span>
        <span>{optName} <b>{inr(Math.round(hv[1]))}</b></span>
        <span className={hv[1] - hv[0] >= 0 ? "up" : "down"}>{optName} {hv[1] - hv[0] >= 0 ? "ahead by " : "behind by "}{inr(Math.abs(Math.round(hv[1] - hv[0])))}</span></Tip>}
    </div></div>);
}

// every way to grow the size on one chart (owner 2026-12-18: "I need to see without compound and with compound … multiple compound comparisons
// in the chart itself"): the account over the real history for each way (no compounding = the grey dashed line), the starting money dashed,
// one crosshair reading every line; below it the size (× the starting lots) of the chosen way. A click on a line chooses it. Points are
// [i, account, size] — every way's curve is thinned the same way, so the i line up.
export function CompChart({ days, series, sel, onSel, base, marks = [] }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null);
  const H = 320, HS = 96, T = 14, B = 26, D = days.length;
  if (!D || !series.length) return <div ref={ref} className="empty">Nothing to draw.</div>;
  const vals = series.flatMap(s => s.pts.map(p => p[1])).concat([base]), lo = Math.min(...vals), hi = Math.max(...vals);
  const ticks = niceTicks(lo, hi), y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const x = xOf(D, W), y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0 || 1));
  const path = s => s.pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const S = series.find(s => s.key === sel) || series[0];
  const fmax = Math.max(1, ...S.pts.map(p => p[2] || 0)), fy = v => 8 + (HS - 8 - 20) * (1 - v / (fmax || 1));
  const fstep = S.pts.map((p, i) => `${i ? `L${x(p[0]).toFixed(1)},${fy(S.pts[i - 1][2] || 0).toFixed(1)}L` : "M"}${x(p[0]).toFixed(1)},${fy(p[2] || 0).toFixed(1)}`).join("");
  const order = series.map((_, i) => i).sort((a, b) => (series[a].key === S.key) - (series[b].key === S.key));
  const move = e => setHov(idxAt(e, D, W));
  const at = (s, i) => s.pts[Math.min(i, s.pts.length - 1)] || [i, base, 0];
  return (
    <div ref={ref} className="chart" style={{ position: "relative" }} id="cmp-chart">
      <svg width={W} height={H} role="img" aria-label="The account over the history for each way to grow the size" onMouseMove={move} onMouseLeave={() => setHov(null)} style={{ display: "block" }}>
        <YGrid ticks={ticks} y={y} W={W}/>
        <MonthAxis series={days.map(d => [d])} x={x} W={W} H={H}/>
        <line x1={L} x2={W - R} y1={y(base)} y2={y(base)} stroke="var(--t3)" strokeDasharray="2 4"/>
        <text x={W - R - 4} y={y(base) - 5} textAnchor="end" fontSize="10.5" fill="var(--t2)">the money you start with</text>
        {order.map(i => { const s = series[i], on = s.key === S.key;
          return <path key={s.key} d={path(s)} fill="none" stroke={s.color} strokeWidth={on ? 2.8 : 1.6} strokeDasharray={s.dash || ""} strokeLinejoin="round"
            opacity={on || hov != null ? 1 : 0.78} data-line={s.key}/>; })}
        {series.map(s => <path key={`h${s.key}`} d={path(s)} fill="none" stroke="transparent" strokeWidth="12" style={{ cursor: "pointer" }} onClick={() => onSel(s.key)}/>)}
        {hov != null && <g><line x1={x(hov)} x2={x(hov)} y1={T} y2={H - B} stroke="var(--t3)" strokeDasharray="2 3"/>
          {series.map(s => <circle key={s.key} cx={x(hov)} cy={y(at(s, hov)[1])} r={s.key === S.key ? 4.5 : 3.2} fill={s.color} stroke="var(--s1)" strokeWidth="1.5"/>)}</g>}
      </svg>
      <div className="cmp-size"><small className="muted">Size of <b>{S.name}</b> — × the starting lots (whole lots of each quant)</small>
        <svg width={W} height={HS} role="img" aria-label={`The size of ${S.name} over the history`} onMouseMove={move} onMouseLeave={() => setHov(null)} style={{ display: "block" }}>
          {[0, fmax / 2, fmax].map(v => <g key={v}><line x1={L} x2={W - R} y1={fy(v)} y2={fy(v)} stroke="var(--b1)" strokeDasharray={v ? "3 4" : ""}/>
            <text x={L - 8} y={fy(v) + 4} textAnchor="end" fontSize="11" fill="var(--t2)">{Math.round(v * 100) / 100}×</text></g>)}
          <path d={fstep} fill="none" stroke={S.color} strokeWidth="2" data-line="size"/>
          {marks.map((m, k) => { const cx = x(m.i), cy = fy(m.to); return <g key={k} className="cmp-mark" data-act={m.up ? "up" : "down"}>
            <path d={m.up ? `M${cx - 5},${cy + 4}L${cx + 5},${cy + 4}L${cx},${cy - 5}Z` : `M${cx - 5},${cy - 4}L${cx + 5},${cy - 4}L${cx},${cy + 5}Z`}
              fill={m.up ? "var(--long)" : "var(--short)"} stroke="var(--s1)" strokeWidth="1"><title>{m.text}</title></path></g>; })}
          {hov != null && <line x1={x(hov)} x2={x(hov)} y1={4} y2={HS - 20} stroke="var(--t3)" strokeDasharray="2 3"/>}
        </svg></div>
      {hov != null && <Tip x={x(hov)} W={W}><b>{fmtDay(days[hov])}</b>
        {[...series].sort((a, b) => at(b, hov)[1] - at(a, hov)[1]).map(s => <span key={s.key} className="cmp-tip"><i style={{ background: s.color }}/>{s.name} <b>{inr(Math.round(at(s, hov)[1]))}</b>
          {s.key === S.key ? <small className="muted"> · {at(s, hov)[2]}×</small> : null}</span>)}</Tip>}
    </div>);
}
