// A portfolio (owner 2026-11-21: "checkboxes in the Quants tab to combine several quants — one P&L, one portfolio view"): the finished
// quants ticked in Quants, their trades put together day by day and shown with the same result page — one profit curve, drawdown,
// metrics, months and trades — plus what each quant brought. /portfolio?q=12,15,17. Nothing is stored: it is worked out from the quants'
// own results each time.
import React, { useEffect, useMemo, useState } from "react";
import { api, inr, QuantName } from "./ui.jsx";
import { go } from "./app.jsx";
import { Report } from "./results.jsx";
import { summarize } from "./stats.js";
import { CorrCard } from "./portfolio-corr.jsx";

const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";

export function Portfolio({ ids }) {
  const [data, setData] = useState(null), [err, setErr] = useState("");
  const [off, setOff] = useState(() => new Set());                        // owner 2026-12-20: tick a quant off / on — every number follows
  useEffect(() => {
    (async () => {
      try {
        const qs = await Promise.all(ids.map(id => api(`/api/quants/${id}`)));
        const runs = await Promise.all(qs.map(q => (q.run_id && q.status === "done" ? api(`/api/bt/runs/${q.run_id}`) : null)));
        setData(qs.map((q, i) => ({ q, r: runs[i] })));
      } catch (e) { setErr(e.message); }
    })();
  }, [ids.join(",")]);
  const ready = useMemo(() => (data || []).filter(x => x.r && x.r.status === "done"), [data]);
  const on = useMemo(() => ready.filter(x => !off.has(x.q.id)), [ready, off]);
  const flip = id => setOff(o => { const n = new Set(o); if (n.has(id)) n.delete(id); else if (ready.length - n.size > 1) n.add(id); return n; });
  const trades = useMemo(() => on.flatMap(({ q, r }) => (r.trades || []).map(t => ({ ...t, case: `Q${q.id} ${q.name}`, _quant: `Q${q.id} ${q.name}`, _case: t.case,
    _rid: r.id, _strategy: r.strategy, _slip0: (r.result && r.result.slippage_pct) || 0 })))
    .sort((a, b) => (a.day !== b.day ? (a.day < b.day ? -1 : 1) : a.entry_time < b.entry_time ? -1 : a.entry_time > b.entry_time ? 1 : 0)), [on]);
  const runDays = useMemo(() => [...new Set(on.flatMap(x => (x.r.result && x.r.result.run_days) || []))].sort(), [on]);
  if (!data) return <p className="muted">{err || "Loading…"}</p>;
  const skipped = data.filter(x => !x.r || x.r.status !== "done");
  if (ready.length < 2) return <div className="card empty">A portfolio needs at least two finished quants. <a href="/quants" onClick={e => { e.preventDefault(); go("/quants"); }}>Back to Quants</a></div>;
  const from = on.map(x => x.r.strategy.from).sort()[0], to = on.map(x => x.r.strategy.to).sort().slice(-1)[0];
  const top = (m, shown) => {
    // what each quant brought (with the same filters as the rest of the page), and what combining did to the worst fall
    const rows = ready.map(({ q, r }) => {
      const mine = shown.filter(t => t._rid === r.id), s = summarize(mine, (r.result && r.result.run_days) || []).metrics;
      return { q, r, s, live: !off.has(q.id) };
    });
    const alone = rows.filter(x => x.live).reduce((a, x) => a + x.s.max_drawdown, 0);
    return (<>
      <div className="tiles">
        <div className="tile" id="r-profit"><span>Portfolio profit</span><b className={m.profit >= 0 ? "up" : "down"}>{inr(m.profit)}</b><small>{m.trades} trades on {m.days_traded} of {m.days} days</small></div>
        <div className="tile"><span>Quants</span><b>{on.length}{off.size ? <small> of {ready.length}</small> : null}</b><small>{[...new Set(on.map(x => x.r.strategy.index))].join(" · ")}</small></div>
        <div className="tile"><span>From → to</span><b className="dt">{fmtD(from)} → {fmtD(to)}</b><small>each quant over its own dates</small></div>
        <div className="tile" id="pf-dd"><span>Worst fall, together</span><b className="down">{inr(-m.max_drawdown)}</b>
          <small>{alone > m.max_drawdown ? `${Math.round(100 * (1 - m.max_drawdown / alone))}% less than the quants' falls added up (${inr(-alone)})` : "about the quants' falls added up"}</small></div>
      </div>
      <div className="card c-pad" id="pf-quants">
        <h3>What each quant brought</h3>
        <div className="tw"><table className="t"><thead><tr><th title="Tick off to leave a quant out of the portfolio — every number follows">On</th><th>Quant</th><th>Index · period</th><th className="num">Trades</th><th className="num">Profit</th><th className="num">Share</th>
          <th className="num">Win %</th><th className="num">Sharpe</th><th className="num">Max drawdown</th></tr></thead>
          <tbody>{rows.map(({ q, r, s, live }) => <tr key={q.id} className="click" style={live ? undefined : { opacity: 0.45 }} data-on={live ? 1 : 0} onClick={() => go(`/quants/${q.id}`)}>
            <td onClick={e => e.stopPropagation()}><input type="checkbox" className="pf-on" aria-label={`Include Q${q.id} in the portfolio`} checked={live}
              disabled={live && on.length <= 1} onChange={() => flip(q.id)}/></td>
            <td><QuantName id={q.id} name={q.name}/><small>Q{q.id}</small></td><td>{r.strategy.index}<small>{r.strategy.from} → {r.strategy.to}</small></td>
            {live ? <><td className="num">{s.trades}</td><td className={`num ${s.profit >= 0 ? "up" : "down"}`}>{inr(s.profit)}</td>
            <td className="num">{m.profit ? `${Math.round(100 * s.profit / m.profit)}%` : "—"}</td><td className="num">{s.win_pct}%</td>
            <td className="num">{s.sharpe}</td><td className="num down">{inr(-s.max_drawdown)}</td></>
              : <td colSpan={6} className="muted">Off — left out of the portfolio</td>}</tr>)}</tbody></table></div>
        {skipped.length > 0 && <small className="muted">Left out (not finished): {skipped.map(x => x.q.name).join(", ")}.</small>}
      </div>
      <CorrCard quants={on.map(({ q, r }) => ({ id: q.id, name: q.name, trades: shown.filter(t => t._rid === r.id), runDays: (r.result && r.result.run_days) || [] }))}/>
    </>);
  };
  return (<div className="res" id="portfolio">
    <div className="card c-pad">
      <div className="c-h"><h3>Portfolio of {ready.length} quants</h3><button type="button" className="ghost sm" onClick={() => go("/quants")}>Change the quants</button></div>
      <small className="muted">{ready.map(x => `Q${x.q.id} ${x.q.name}`).join(" · ")} — their trades together, day by day. Each quant keeps its own lots, dates and rules.</small>
    </div>
    <Report trades={trades} runDays={runDays} strategy={null} rid={null} top={top} showCase="quant" legLabel="Show"
      name={`lens-portfolio-${ready.map(x => `Q${x.q.id}`).join("-")}`}
      extraNote={" Illiquid trades follow each quant's own run."}/>
  </div>);
}
