// Dashboard — the command centre (owner 2026-12-15: "the Lens dashboard is just junk data — make it a proper, better dashboard with
// intelligent stats"). Top to bottom: five tiles (today's P&L · what needs you · brokers signed in · the quality of your quants · research),
// Live now beside Needs you, the best quants RISK-ADJUSTED (profit ÷ worst fall) with their curves beside the quality spread, research
// activity beside the recent optimizations, and the market data in one line. Every tile and row opens its page. Data: /api/dash.
import React, { useEffect, useState } from "react";
import { api, fmtDT, inr, inrShort, QuantName, Info } from "./ui.jsx";
import { Spark } from "./charts.jsx";
import { go } from "./app.jsx";

const GRADE = {
  strong: ["Strong", "var(--long)", "Made at least 3× its worst fall, 30+ trades and a healthy Kelly — the ones to trust most."],
  fair: ["Fair", "var(--acc)", "Profitable and tested enough, but it risks a fair share of what it makes."],
  fragile: ["Fragile", "var(--mixed)", "Profitable, but on fewer than 30 trades or it fell further than it made — not proven yet."],
  losing: ["Losing", "var(--short)", "Lost money over its test period."],
};
const greet = () => { const h = new Date().getHours(); return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };   // (= Hyperplane's AI Mode)
const day = d => d ? new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const ago = t => { const m = Math.max(0, (Date.now() - new Date(t).getTime()) / 60000); return m < 60 ? `${Math.max(1, Math.round(m))}m` : m < 1440 ? `${Math.round(m / 60)}h` : `${Math.round(m / 1440)}d`; };
const short = n => n >= 1e7 ? `${(n / 1e7).toFixed(1)} Cr` : n >= 1e5 ? `${(n / 1e5).toFixed(1)} L` : n >= 1e3 ? `${(n / 1e3).toFixed(1)} K` : `${n || 0}`;

function Tile({ id, label, value, sub, tone, to, info }) {
  return <button type="button" className={`db-tile ${tone || ""}`} id={id} onClick={() => to && go(to)}>
    <span className="db-tl">{label}{info && <Info label={label}>{info}</Info>}</span><b>{value}</b><small>{sub}</small></button>;
}

function Activity({ rows }) {
  const [hov, setHov] = useState(null);
  const days = [...Array(30)].map((_, i) => { const d = new Date(); d.setDate(d.getDate() - 29 + i); return d.toISOString().slice(0, 10); });
  const by = Object.fromEntries(rows.map(r => [r.d, r]));
  const vals = days.map(d => ({ d, bt: +(by[d] || {}).bt || 0, opt: +(by[d] || {}).opt || 0 }));
  const hi = Math.max(1, ...vals.map(v => v.bt + v.opt)), W = 100 / 30;
  const h = hov != null ? vals[hov] : null;
  return <div className="db-act" id="db-activity">
    <svg viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="Backtests and optimizations a day, last 30 days" onMouseLeave={() => setHov(null)}>
      {vals.map((v, i) => { const t = v.bt + v.opt, ht = (t / hi) * 36, ho = (v.opt / hi) * 36;
        return <g key={v.d} onMouseEnter={() => setHov(i)}><rect x={i * W} y="0" width={W} height="40" fill="transparent"/>
          {t > 0 && <rect x={i * W + W * 0.18} y={40 - ht} width={W * 0.64} height={ht} rx="0.6" fill="var(--acc)" opacity={hov === i ? 1 : 0.75}/>}
          {v.opt > 0 && <rect x={i * W + W * 0.18} y={40 - ho} width={W * 0.64} height={ho} rx="0.6" fill="var(--ret,#7c3aed)"/>}</g>; })}
    </svg>
    <div className="db-act-x"><span>{day(days[0]).slice(0, 6)}</span><span>today</span></div>
    <div className="db-act-l"><span><i style={{ background: "var(--acc)" }}/>Backtests</span><span><i style={{ background: "var(--ret,#7c3aed)" }}/>Optimizations</span>
      {h && <b>{day(h.d)}: {h.bt} backtest{h.bt === 1 ? "" : "s"} · {h.opt} optimization{h.opt === 1 ? "" : "s"}</b>}</div>
  </div>;
}

export function Dashboard() {
  const [d, setD] = useState(null), [err, setErr] = useState("");
  const load = () => api("/api/dash").then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(() => !document.hidden && load(), 20000); return () => clearInterval(t); }, []);
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const L = d.live, g = d.grades, run = d.run || 0, signedN = d.brokers.filter(b => b.signed).length, rs = d.research;
  const notSigned = d.brokers.filter(b => !b.signed);
  return (<div className="db" id="dashboard">
    <div className="db-head">
      <div><h1 className="h1" id="db-hello">{greet()}, {(d.name || "").split(" ")[0]}</h1>
        <p className="muted small">{new Date().toLocaleDateString("en-IN", { weekday: "long", day: "2-digit", month: "long", year: "numeric" })}
          {d.running.bt + d.running.opt > 0 && <> · <span className="db-run">{d.running.bt + d.running.opt} running now</span></>}</p></div>
      <button type="button" className="primary" id="dash-create" onClick={() => go("/quants/new")}>+ Create quant</button>
    </div>

    <div className="db-tiles" id="dash-tiles">
      {L ? <Tile id="db-t-pnl" label="Today's P&L" value={<span className={L.pnl >= 0 ? "up" : "down"}>{inr(L.pnl)}</span>} to="/live"
        sub={`Live ${inr(L.pnl_live)} · Paper ${inr(L.pnl_paper)} · ${L.running} running`}/>
        : <Tile id="db-t-pnl" label="Best quant (risk-adjusted)" value={d.best_ratio != null ? `${d.best_ratio}×` : "—"} sub="profit ÷ its worst fall" to="/quants"/>}
      <Tile id="db-t-need" label="Needs you" value={d.need_n} tone={d.need_n ? "bad" : "good"} to="/inbox"
        sub={d.need_n ? `${d.unread} unread in the Inbox` : "Nothing needs you"} info="Failures and reminders still open: an order refused, a broker not signed in, a leg out of control."/>
      <Tile id="db-t-brokers" label="Brokers signed in" value={d.brokers.length ? `${signedN} of ${d.brokers.length}` : "—"} to="/brokers"
        tone={!d.brokers.length ? "" : notSigned.length ? "bad" : "good"} sub={!d.brokers.length ? "No broker account yet" : notSigned.length ? `${notSigned.map(b => b.name).join(", ")} not signed in` : "All ready to trade today"}/>
      <Tile id="db-t-quality" label="Profitable quants" value={`${d.profitable} of ${run}`} to="/quants"
        sub={`${g.strong} strong · ${g.fragile} fragile · ${g.losing} losing`} info="From each quant's latest backtest. Strong = made at least 3× its worst fall over 30+ trades."/>
      <Tile id="db-t-research" label="Research · 30 days" value={short(rs.tested)} to="/quants"
        sub={`settings tested · ${rs.done} optimization${rs.done === 1 ? "" : "s"}${rs.better ? ` · ${rs.better} found better` : ""}`}/>
    </div>

    <div className="db-row">
      <div className="card c-pad db-span2" id="db-live">
        <div className="c-h"><h3>{L ? "Live now" : "Your favourites"}</h3>
          <button type="button" className="ghost sm" onClick={() => go(L ? "/live" : "/quants")}>{L ? "Open Live" : "All quants"}</button></div>
        {L ? (L.rows.length ? <div className="tw"><table className="t db-t"><thead><tr><th>Deployment</th><th>Mode</th><th>Status</th><th className="num">Today's P&L</th><th className="num">Trades</th><th className="num">Open</th></tr></thead>
          <tbody>{L.rows.map(r => <tr key={r.id} className="click" data-dep={r.id} onClick={() => go(`/live/${r.id}`)}>
            <td><b>{r.name}</b><small className="muted"> · {r.idx}</small>{r.error && <small className="db-err"> · needs a look</small>}</td>
            <td>{r.mode === "live" && !r.shadow ? <span className="chip">Live{r.broker ? ` · ${r.broker}` : ""}</span> : <span className="chip run">{r.shadow ? "Shadow" : "Paper"}</span>}</td>
            <td><span className={`db-ph ph-${r.phase || r.status}`}><i/>{r.phase_text ? r.phase_text.split(" — ")[0].slice(0, 40) : r.status}</span></td>
            <td className={`num ${(r.pnl || 0) >= 0 ? "up" : "down"}`}>{r.today ? inr(r.pnl) : "—"}</td>
            <td className="num">{r.today ? r.count : 0}</td><td className="num">{r.open || 0}</td></tr>)}</tbody></table></div>
          : <div className="db-empty">Nothing is running. Deploy a quant from its result page (Deploy → Paper or Live).</div>)
          : (d.favourites.length ? <div className="db-favs">{d.favourites.map(x => <button type="button" key={x.id} className="db-fav" onClick={() => go(`/quants/${x.id}`)}>
              <b>{x.name}</b><small>{x.idx} · {x.ratio}× · {inrShort(x.profit)}</small></button>)}</div>
            : <div className="db-empty">Star a quant (☆ in Quants) to keep it here.</div>)}
      </div>
      <div className="card c-pad" id="db-need">
        <div className="c-h"><h3>Needs you</h3><button type="button" className="ghost sm" onClick={() => go("/inbox")}>Inbox{d.unread ? ` (${d.unread})` : ""}</button></div>
        {d.need.length ? <div className="db-list">{d.need.map(n => <button type="button" key={n.id} className={`db-li sev-${n.sev}`} data-n={n.id}
            onClick={() => go((n.ref || {}).dep ? `/live/${n.ref.dep}?n=${n.id}` : n.cat === "broker" ? `/brokers?n=${n.id}` : `/inbox?n=${n.id}`)}>
            <i/><span>{n.title}</span><time>{ago(n.updated_at)}</time></button>)}</div>
          : <div className="db-ok"><b>✓ All clear</b><span>No refused orders, every broker signed in, no leg out of control.</span></div>}
      </div>
    </div>

    <div className="db-row">
      <div className="card c-pad db-span2" id="db-lead">
        <div className="c-h"><h3>Best quants, risk-adjusted <Info label="Risk-adjusted">Ranked by profit ÷ worst fall (max drawdown) of each quant's
          latest backtest — a quant that made ₹1 L while never falling more than ₹10 K (10×) ranks above one that made ₹2 L but fell ₹1 L (2×).</Info></h3>
          <button type="button" className="ghost sm" onClick={() => go("/quants")}>All quants</button></div>
        {d.lead.length ? <div className="tw"><table className="t db-t"><thead><tr><th>Quant</th><th>Curve</th><th className="num">Profit</th><th className="num">Worst fall</th>
          <th className="num">Profit ÷ fall</th><th className="num">Win %</th><th className="num">Trades</th></tr></thead>
          <tbody>{d.lead.map(x => <tr key={x.id} className="click" data-q={x.id} onClick={() => go(`/quants/${x.id}`)}>
            <td><b><QuantName id={x.id} name={x.name}/></b><small className="muted"> · {x.idx}</small>
              <span className="db-grade" style={{ color: GRADE[x.grade][1] }} title={GRADE[x.grade][2]}>{GRADE[x.grade][0]}</span></td>
            <td>{x.curve.length > 1 && <Spark curve={x.curve} days={x.curve.map(p => p[0])} w={96} h={26}/>}</td>
            <td className="num up">{inrShort(x.profit)}</td><td className="num down">{inrShort(x.dd)}</td>
            <td className="num"><b>{x.ratio}×</b></td><td className="num">{x.win ?? "—"}</td><td className="num">{x.trades ?? "—"}</td></tr>)}</tbody></table></div>
          : <div className="db-empty">Run a quant: the ones that make the most for the least risk show here.</div>}
      </div>
      <div className="card c-pad" id="db-quality">
        <div className="c-h"><h3>Quality of your quants</h3><small className="muted">{run} of {d.total} backtested</small></div>
        {run ? <><div className="db-qbar" role="img" aria-label="Strong, fair, fragile and losing quants">{Object.entries(GRADE).map(([k, [l, c]]) => g[k] > 0 &&
            <span key={k} style={{ flex: g[k], background: c }} title={`${l}: ${g[k]}`}/>)}</div>
          <div className="db-qleg">{Object.entries(GRADE).map(([k, [l, c, why]]) => <div key={k} className="db-qrow" data-grade={k}>
            <i style={{ background: c }}/><b>{l}</b><span className="muted">{why}</span><em>{g[k]}</em></div>)}</div>
          {d.median_win != null && <p className="muted small" style={{ margin: 0 }}>Half your quants win at least <b>{d.median_win}%</b> of their trades.</p>}</>
          : <div className="db-empty">No backtests yet.</div>}
      </div>
    </div>

    <div className="db-row db-row2">
      <div className="card c-pad" id="db-research"><div className="c-h"><h3>Research activity</h3><small className="muted">last 30 days</small></div>
        <Activity rows={d.activity}/></div>
      <div className="card c-pad" id="db-opts"><div className="c-h"><h3>Recent optimizations</h3></div>
        {rs.recent.length ? <div className="db-list">{rs.recent.map(o => <button type="button" key={o.id} className="db-li" onClick={() => go(`/quants/${o.quant_id}/optimise?job=${o.id}`)}>
          <i className={`st-${o.status}`}/><span><b>{o.name || `O${o.id}`}</b><small className="muted"> · {o.status === "done" ? (o.message || "").slice(0, 70) : o.status}</small></span>
          <time>{ago(o.created_at)}</time></button>)}</div> : <div className="db-empty">No optimization in the last 30 days.</div>}</div>
    </div>

    <p className="muted small db-data" id="dash-data">Market data up to <b>{day(d.data.last)}</b> · {Object.keys(d.data.indices).join(" · ")} and {Math.max(0, d.data.scripts - Object.keys(d.data.indices).length)} more scripts
      <Info label="Market data">{Object.entries(d.data.indices).map(([k, v]) => `${k} to ${day(v)}`).join(" · ")}. The full list is in Create quant → Instrument.</Info></p>
  </div>);
}

export const DASH_CSS = `
.db{display:flex;flex-direction:column;gap:14px}
.db-head{display:flex;align-items:flex-end;gap:12px;flex-wrap:wrap}.db-head>div{flex:1;min-width:0}.db-head .h1{margin:0 0 2px}
.db-run{color:var(--acc);font-weight:600}
.db-tiles{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px}
.db-tile{display:flex;flex-direction:column;gap:4px;text-align:left;padding:14px 16px;border:1px solid var(--b1);border-left:3px solid var(--acc);border-radius:10px;background:var(--s1);cursor:pointer;color:inherit;font:inherit;min-width:0}
.db-tile:hover{border-color:var(--acc)}.db-tile.bad{border-left-color:var(--short)}.db-tile.good{border-left-color:var(--long)}
.db-tl{display:flex;align-items:center;gap:6px;font:600 11px var(--sans);letter-spacing:.05em;text-transform:uppercase;color:var(--t3)}
.db-tile b{font:700 22px/1.2 var(--sans);color:var(--t1);font-feature-settings:"tnum"}.db-tile small{font-size:12px;color:var(--t2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.db-row{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:14px}.db-row2{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
.db-row>.card{min-width:0;display:flex;flex-direction:column;gap:10px}
.db-t td,.db-t th{white-space:nowrap}.db-t td:first-child{white-space:normal;min-width:150px}.db-t td:first-child b{display:block;line-height:1.35}.db-t td,.db-t th{padding-left:8px;padding-right:8px}.db-grade{margin-left:8px;font:700 10.5px var(--sans);letter-spacing:.04em;text-transform:uppercase}.db-t .spark{display:block}.db-err{color:var(--short)}
.db-ph{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--t2)}.db-ph i{width:7px;height:7px;border-radius:50%;background:var(--t3)}
.db-ph.ph-trading i,.db-ph.ph-running i,.db-ph.ph-live i{background:var(--long)}.db-ph.ph-waiting i,.db-ph.ph-starting i{background:var(--mixed)}.db-ph.ph-error i{background:var(--short)}
.db-list{display:flex;flex-direction:column}
.db-li{display:grid;grid-template-columns:10px minmax(0,1fr) auto;gap:10px;align-items:center;padding:9px 6px;border:0;border-bottom:1px solid var(--b1);background:none;text-align:left;cursor:pointer;color:var(--t1);font:inherit}
.db-li:last-child{border-bottom:0}.db-li:hover{background:var(--s2)}.db-li span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.db-li time{font-size:11.5px;color:var(--t3)}.db-li i{width:8px;height:8px;border-radius:50%;background:var(--acc)}
.db-li.sev-alert i,.db-li i.st-failed{background:var(--short)}.db-li.sev-warn i,.db-li i.st-running,.db-li i.st-queued{background:var(--mixed)}.db-li i.st-done{background:var(--long)}
.db-ok{display:flex;flex-direction:column;gap:4px;padding:14px;border-radius:10px;background:var(--longd);color:var(--t1)}.db-ok b{color:var(--long)}.db-ok span{font-size:12.5px;color:var(--t2)}
.db-empty{padding:16px;color:var(--t3);font-size:13px}
.db-qbar{display:flex;gap:2px;height:14px;border-radius:7px;overflow:hidden}.db-qbar span{min-width:4px}
.db-qleg{display:flex;flex-direction:column;gap:8px}.db-qrow{display:grid;grid-template-columns:10px 64px minmax(0,1fr) auto;gap:10px;align-items:start;font-size:12.5px}
.db-qrow i{width:10px;height:10px;border-radius:3px;margin-top:3px}.db-qrow span{font-size:12px;line-height:1.4}.db-qrow em{font-style:normal;font-weight:700;font-feature-settings:"tnum"}
.db-favs{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px}.db-fav{display:flex;flex-direction:column;gap:2px;text-align:left;padding:10px 12px;border:1px solid var(--b1);border-radius:8px;background:none;cursor:pointer;color:var(--t1);font:inherit}
.db-fav:hover{border-color:var(--acc)}.db-fav small{color:var(--t3)}
.db-act svg{width:100%;height:120px;display:block}.db-act-x{display:flex;justify-content:space-between;font-size:11px;color:var(--t3);margin-top:4px}
.db-act-l{display:flex;gap:14px;flex-wrap:wrap;align-items:center;font-size:12px;color:var(--t2);margin-top:6px}.db-act-l i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}.db-act-l b{margin-left:auto;font-weight:600;color:var(--t1)}
.db-data{margin:0;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
@media (max-width:1250px){.db-tiles{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:980px){.db-row,.db-row2{grid-template-columns:minmax(0,1fr)}.db-tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.db-tile:last-child:nth-child(odd){grid-column:1/-1}}
@media (max-width:520px){.db-tiles{grid-template-columns:minmax(0,1fr)}}
`;
