// How the portfolio's quants move together (owner 2026-12-14: "in the view portfolio after selecting multiple quants … more stats for the
// correlation — correlation between the strategies chosen, identical trades count"). Worked out in the browser from the trades on screen
// (the page's filters apply). Correlation = Pearson of the daily profit and loss (a trade on the day it closed, 0 on a day without a trade)
// over the days BOTH quants were run — the same measure as the non-correlated finder.
import React from "react";
import { Info } from "./ui.jsx";

const dayOf = t => t.exit_day || t.day;
const legKey = t => (t.legs || []).map(l => `${l.instrument || (l.ref || []).join(" ")}:${l.action}`).sort().join("|");
// identical = the same day, entry minute, exit day and minute and the same contracts bought / sold (lots may differ)
export const sameKey = t => `${t.day} ${t.entry_time}`;
export const identKey = t => `${t.day} ${t.entry_time}>${dayOf(t)} ${t.exit_time}#${legKey(t)}`;
export function pearson(a, b) {
  const n = a.length; if (n < 3) return null;
  let ma = 0, mb = 0; for (let i = 0; i < n; i++) { ma += a[i]; mb += b[i]; } ma /= n; mb /= n;
  let saa = 0, sbb = 0, sab = 0;
  for (let i = 0; i < n; i++) { const x = a[i] - ma, y = b[i] - mb; saa += x * x; sbb += y * y; sab += x * y; }
  if (!(saa > 0 && sbb > 0)) return null;
  return Math.max(-1, Math.min(1, sab / Math.sqrt(saa) / Math.sqrt(sbb)));
}
const count = (ts, key) => { const m = new Map(); for (const t of ts) { const k = key(t); m.set(k, (m.get(k) || 0) + 1); } return m; };
const overlap = (A, B) => { let n = 0; for (const [k, v] of A) if (B.has(k)) n += Math.min(v, B.get(k)); return n; };
export const corrWord = r => r == null ? "not enough days" : r >= 0.7 ? "move almost as one" : r >= 0.4 ? "move together" : r >= 0.15 ? "slightly linked"
  : r > -0.15 ? "independent" : "move opposite";
const tone = r => r == null ? "" : r >= 0.4 ? "down" : r < 0.15 ? "up" : "";

// q = [{id, name, trades, runDays}] → the pairs and the totals
export function corrStats(q) {
  const per = q.map(x => {
    const pnl = new Map(); for (const t of x.trades) pnl.set(dayOf(t), (pnl.get(dayOf(t)) || 0) + t.pnl);
    const days = x.runDays && x.runDays.length ? x.runDays : [...pnl.keys()];
    return { ...x, pnl, days: new Set(days), same: count(x.trades, sameKey), ident: count(x.trades, identKey) };
  });
  const pairs = [];
  for (let i = 0; i < per.length; i++) for (let j = i + 1; j < per.length; j++) {
    const A = per[i], B = per[j], common = [...A.days].filter(d => B.days.has(d)).sort();
    const a = common.map(d => A.pnl.get(d) || 0), b = common.map(d => B.pnl.get(d) || 0);
    let both = 0, lostBoth = 0, lostA = 0;
    for (let k = 0; k < common.length; k++) { if (A.pnl.has(common[k]) && B.pnl.has(common[k])) both++; if (a[k] < 0) { lostA++; if (b[k] < 0) lostBoth++; } }
    const ident = overlap(A.ident, B.ident), small = Math.min(A.trades.length, B.trades.length);
    pairs.push({ i, j, a: A, b: B, r: pearson(a, b), days: common.length, both, lostBoth, lostA, same: overlap(A.same, B.same), ident, small });
  }
  // a trade that appears (identical) in two or more quants
  const seen = new Map(); per.forEach((x, k) => { for (const key of x.ident.keys()) { if (!seen.has(key)) seen.set(key, new Set()); seen.get(key).add(k); } });
  const dupKeys = new Set([...seen].filter(([, s]) => s.size > 1).map(([k]) => k));
  const dupTrades = per.reduce((n, x) => n + x.trades.filter(t => dupKeys.has(identKey(t))).length, 0);
  const rs = pairs.map(p => p.r).filter(r => r != null);
  return { per, pairs, avg: rs.length ? rs.reduce((s, r) => s + r, 0) / rs.length : null, dupKeys: dupKeys.size, dupTrades,
    total: per.reduce((n, x) => n + x.trades.length, 0) };
}

const f2 = r => r == null ? "—" : r.toFixed(2);
const cellBg = r => r == null ? "var(--s2)" : `color-mix(in srgb, ${r >= 0 ? "var(--c8)" : "var(--c1)"} ${Math.round(8 + 52 * Math.min(1, Math.abs(r)))}%, var(--s1))`;
const qn = x => `Q${x.id}`;

// the numbers read in plain words (beside the matrix)
function sayings(S) {
  const out = [], qn2 = x => `Q${x.id}`, pc = (a, b) => b ? Math.round(100 * a / b) : 0, done = new Set();
  for (const p of [...S.pairs].sort((x, y) => y.ident - x.ident)) if (p.small && p.ident >= 0.5 * p.small) {
    const s = p.a.trades.length <= p.b.trades.length ? p.a : p.b; done.add(`${p.i}-${p.j}`);
    out.push(<>{qn2(p.a)} and {qn2(p.b)} place the <b className="down">same trade {p.ident.toLocaleString("en-IN")} times</b> ({pc(p.ident, p.small)}% of {qn2(s)}'s trades) — together that bet is doubled.</>);
  }
  for (const p of S.pairs) if (p.r != null && p.r >= 0.7 && !done.has(`${p.i}-${p.j}`))
    out.push(<>{qn2(p.a)} and {qn2(p.b)} <b className="down">win and lose on the same days</b> ({p.r.toFixed(2)}) — holding both adds little balance.</>);
  const lost = S.pairs.filter(p => p.lostA >= 5 && p.r != null && p.r < 0.7).sort((x, y) => y.lostBoth / y.lostA - x.lostBoth / x.lostA)[0];
  if (lost && lost.lostBoth / lost.lostA >= 0.3) out.push(<>On {pc(lost.lostBoth, lost.lostA)}% of {qn2(lost.a)}'s losing days {qn2(lost.b)} lost too.</>);
  if (S.per.length > 2) {
    const own = S.per.map((x, k) => { const rs = S.pairs.filter(p => (p.i === k || p.j === k) && p.r != null).map(p => p.r); return [x, rs.length ? rs.reduce((a, r) => a + r, 0) / rs.length : null]; })
      .filter(x => x[1] != null).sort((x, y) => x[1] - y[1])[0];
    if (own) out.push(<>{qn2(own[0])} moves <b className="up">most on its own</b> (average {own[1].toFixed(2)} with the others) — it adds the most balance.</>);
  }
  if (S.avg != null) out.push(S.avg <= 0.3 ? <>On average the quants are <b className="up">a good mix</b> ({S.avg.toFixed(2)}): their bad days seldom fall together.</>
    : <>On average the quants <b className="down">move together</b> ({S.avg.toFixed(2)}): their falls can add up.</>);
  return out;
}

const CSS = `.pf-corr-row{display:flex;flex-wrap:wrap;align-items:flex-start;gap:12px 32px}.pf-corr-row .pm-mx-w{margin-top:0}
.pf-corr-say{flex:1;min-width:260px;margin:0;padding-left:18px;font-size:13px;line-height:1.6;display:flex;flex-direction:column;gap:4px}
.pf-corr-say .up{color:var(--long)}.pf-corr-say .down{color:var(--short)}#pf-corr-pairs .pf-corr-pair{white-space:normal;min-width:220px;max-width:420px}
#pf-corr-pairs small{display:block;white-space:normal}`;
export function CorrCard({ quants }) {
  const S = corrStats(quants), n = S.per.length;
  const most = S.pairs.filter(p => p.r != null).sort((x, y) => y.r - x.r)[0];
  const least = S.pairs.filter(p => p.r != null).sort((x, y) => x.r - y.r)[0];
  const pairsSorted = [...S.pairs].sort((x, y) => (y.r ?? -9) - (x.r ?? -9));
  const at = (i, j) => S.pairs.find(p => (p.i === i && p.j === j) || (p.i === j && p.j === i));
  return (<div className="card c-pad" id="pf-corr"><style>{CSS}</style>
    <div className="c-h"><h3>How the quants move together</h3>
      <Info label="How to read this">Correlation compares the quants' daily profit and loss over the days both were run (a day without a trade counts as 0):
        1 = they win and lose on the same days, 0 = no link, below 0 = one tends to win when the other loses. 0.3 or less is a good mix — together they fall less.
        Identical trades = the same day, entry and exit minute and the same contracts in both quants (lots may differ): the same bet placed twice.
        Same entry = only the day and entry minute agree. The page's filters (illiquid trades, legs) apply here too.</Info></div>
    <div className="pm-under-k">
      <span>Average correlation<b className={tone(S.avg)} id="pf-corr-avg">{f2(S.avg)}</b><small>{corrWord(S.avg)} · {S.pairs.length} pair{S.pairs.length > 1 ? "s" : ""}</small></span>
      {most && n > 2 && <span>Most alike<b className={tone(most.r)}>{f2(most.r)}</b><small>{qn(most.a)} · {qn(most.b)}</small></span>}
      {least && n > 2 && <span>Least alike<b className={tone(least.r)}>{f2(least.r)}</b><small>{qn(least.a)} · {qn(least.b)}</small></span>}
      <span>Identical trades<b className={S.dupTrades ? "down" : "up"} id="pf-corr-ident">{S.dupTrades.toLocaleString("en-IN")}</b>
        <small>{S.total ? `${Math.round(100 * S.dupTrades / S.total)}% of ${S.total.toLocaleString("en-IN")} trades · ${S.dupKeys} bet${S.dupKeys === 1 ? "" : "s"} placed more than once` : "no trades"}</small></span>
    </div>
    <div className="pf-corr-row">{n > 2 && <div className="pm-mx-w"><div className="pm-mx-tw"><table className="pm-mx" id="pf-corr-mx"><thead><tr><th></th>{S.per.map(x => <th key={x.id} title={x.name}>{qn(x)}</th>)}</tr></thead>
      <tbody>{S.per.map((x, i) => <tr key={x.id}><th title={x.name}>{qn(x)} <small>{x.name}</small></th>
        {S.per.map((y, j) => { const p = i === j ? null : at(i, j), r = i === j ? 1 : p && p.r;
          return <td key={y.id} style={{ background: i === j ? "var(--s2)" : cellBg(r) }} title={i === j ? x.name : `${qn(x)} · ${qn(y)}: ${f2(r)} (${corrWord(r)}) · ${p.ident} identical trades`}>{i === j ? "—" : f2(r)}</td>; })}</tr>)}</tbody></table></div>
      <div className="pm-ckey"><span><i style={{ background: cellBg(-0.8) }}/>opposite</span><span><i style={{ background: cellBg(0) }}/>no link</span><span><i style={{ background: cellBg(0.8) }}/>together</span></div></div>}
      <ul className="pf-corr-say" id="pf-corr-say">{sayings(S).map((x, k) => <li key={k}>{x}</li>)}</ul></div>
    <div className="tw" style={{ maxHeight: 360, overflow: "auto", marginTop: 8 }}><table className="t" id="pf-corr-pairs"><thead><tr><th>Pair</th><th className="num">Correlation</th>
      <th className="num" title="Days both quants were run">Days together</th><th className="num" title="Days both quants traded">Both traded</th>
      <th className="num" title="Of the first quant's losing days, how many the second lost too">Lost together</th>
      <th className="num" title="Trades entered on the same day and minute">Same entry</th><th className="num" title="The same day, entry and exit minute and the same contracts">Identical trades</th></tr></thead>
      <tbody>{pairsSorted.map(p => <tr key={`${p.i}-${p.j}`}>
        <td className="pf-corr-pair">{qn(p.a)} · {qn(p.b)}<small>{p.a.name} · {p.b.name}</small></td>
        <td className={`num ${tone(p.r)}`}>{f2(p.r)}<small>{corrWord(p.r)}</small></td>
        <td className="num">{p.days.toLocaleString("en-IN")}</td><td className="num">{p.both.toLocaleString("en-IN")}</td>
        <td className="num">{p.lostBoth} of {p.lostA}<small>{p.lostA ? `${Math.round(100 * p.lostBoth / p.lostA)}%` : "—"}</small></td>
        <td className="num">{p.same.toLocaleString("en-IN")}</td>
        <td className={`num ${p.ident ? "down" : ""}`}>{p.ident.toLocaleString("en-IN")}<small>{p.small && p.ident ? `${Math.round(100 * p.ident / p.small)}% of ${qn(p.a.trades.length <= p.b.trades.length ? p.a : p.b)}'s trades` : ""}</small></td></tr>)}</tbody></table></div>
  </div>);
}
