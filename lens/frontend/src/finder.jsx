// The non-correlated finder's result (owner 2026-12-30: "the output is not up to the mark … I want the non-correlation as well, top-notch quality output").
// One question a card: did it find one (the verdict and its checks) · how the two do side by side and in one account · the other quants that move on their
// own · the settings of the search · how it got there. The numbers come ready from engine/corrfind.py (`corrfind.found`, `corr`), at the slippage of the
// quant's own page and as the search judged them. Runs from before keep their old page (optimise.jsx FinderReport).
import React, { useMemo, useState } from "react";
import { inr, Info } from "./ui.jsx";
import { Spark, VsChart } from "./charts.jsx";
import { SlipSeg, slipTxt, clockS } from "./optimise.jsx";

const rs = v => v == null || !isFinite(v) ? "—" : inr(Math.round(v));
const c2 = v => v == null ? "—" : (Math.abs(v) < 0.005 ? 0 : +v).toFixed(2);
// a quant's traded days [[day, running profit]] on the page's (thinned) days, and beside yours
function lineOf(curve, n, step) { const row = new Array(n).fill(0); let j = 0, last = 0;
  for (let i = 0; i < n; i++) { while (j < curve.length && curve[j][0] <= i * step) last = curve[j++][1]; row[i] = last; } return row; }
const pts = a => a.map((v, i) => [i, v]);
const fallOf = a => { let hi = 0, dd = 0; for (const v of a) { hi = Math.max(hi, v); dd = Math.min(dd, v - hi); } return dd; };

export function FinderV2({ rep, names, own, judged, runQuant, slipAt, setSlipAt, sel, setSel, row, rankCard, busy, err, days }) {
  const cf = rep.corrfind, c0 = rep.corr, hasOwn = !!c0.own && Math.abs(own - judged) > 1e-9, on = hasOwn && slipAt === "own", c = on ? { ...c0, ...c0.own } : c0;
  const [both, setBoth] = useState("side"), [open, setOpen] = useState(null);
  const F = useMemo(() => cf.found.map(f => on && f.own ? { ...f, ...f.own } : f), [cf, on]);
  const T = cf.target, many = names.length > 1, who = many ? `your ${names.length} quants` : "your quant", Who = many ? `Your ${names.length} quants` : "Your quant", yours = many ? "theirs" : "yours", they = many ? "they" : "it";
  const now = on ? c.now : cf.original, refs = c.refs, cv = c.curve, step = cv.step || Math.max(1, Math.floor(days.length / 400));
  const pick = F[0], cur = row ? null : F[sel] || pick, isPick = cur === pick;
  const name = row ? row.name : isPick ? "★ The pick" : `#${sel + 1}`;
  // what the comparison shows: one of the quants found, or a row of the ranking (its line added to yours here)
  const R = row && row.r, src = row ? R.curve || row.line : cur.curve, own_ = src ? lineOf(src, cv.refs.length, step) : null, tog = own_ && own_.map((v, i) => v + cv.refs[i]);
  const D = row ? { profit: R.all.profit, kelly: R.all.kelly, trades: R.all.trades, max_dd: R.all.max_dd, oos: R.oos.profit, corr: R.corr, fade: R.fade, sharpe: R.all.sharpe,
    together: tog ? { profit: tog[tog.length - 1], max_dd: fallOf(tog) } : null } : { ...cur, sharpe: cur.pick && cur.pick.sharpe };
  const G = D.together, P = !row && cur.pick, W = !row && cur.weeks;
  const far = cf.checks ? !cf.checks.find(x => x[0] === "corr")[1] : !cf.ok, warn = (cf.checks || []).filter(x => !x[1]).length;
  const tone = far ? "bad" : warn ? "wait" : "ok";
  const V = far ? `The closest it found still moves with ${who} more than you allowed` : warn ? `Found one that moves on its own, with ${warn} warning${warn > 1 ? "s" : ""}` : "Found a good quant that moves on its own";
  const line = (l, a, b, t, f = rs, good) => <tr key={l} data-row={l}><td>{l}</td><td className="num">{f(a)}</td><td className="num"><b>{f(b)}</b></td>
    <td className={`num ${good === 1 ? "up" : good === -1 ? "down" : ""}`}>{t === undefined ? "" : f(t)}</td></tr>;
  const num = v => v == null || !isFinite(v) ? "—" : String(v), better = (t, a, s = 1) => t == null || a == null || t === a ? 0 : (t - a) * s > 0 ? 1 : -1;
  const Y = useMemo(() => { const y = rep.years, n = y && y.now; if (!y || !y.learned || !n) return null; const z = k => (y[k] || []).map((x, i) => [x[0], ((n[k] || [])[i] || [])[1], x[1], k === "unseen"]);
    return { slip: y.slip || 0, rows: [...z("learned"), ...z("unseen")] }; }, [rep]);
  const show = i => { setSel(i); const el = document.getElementById("opt-compare"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); };
  const says = f => <>{f.entry.length > 0 && <><span className="muted small">Entry: </span>{f.entry.join(" · ")}</>}{f.exit.length > 0 && <><span className="muted small"> &nbsp;Exit: </span>{f.exit.join(" · ")}</>}</>;
  return (<>
    <div className={`card c-pad opt-verdict v-${tone}`} id="opt-best">
      <div className="opt-v1"><i className="opt-dot"/><b id="opt-verdict">{V}</b>
        <Info label="About the finder">It looked for a good, steady quant with the same legs as yours (the same type, strike and expiry) that wins and loses on other days. "Moves on its own" is checked day by day and week by week, and the higher of the
          two counts: 0 = no link, 1 = the same days. Two quants that move on their own rarely lose at the same time, so together they fall less.</Info>
        <ul className="opt-pills" id="opt-checks">{(cf.checks || []).map(([k, ok, t]) => <li key={k} data-check={k} className={ok ? "ok" : "no"}>{ok ? "✓" : "✗"} {t}</li>)}</ul>
        <button type="button" className="primary sm" id="opt-run-best" disabled={busy} onClick={() => runQuant(pick.quant, "moves on its own")}>Run the pick as a quant ↗</button></div>
      {err && <div className="err-box" role="alert">{err}</div>}
      <p className="muted small" style={{ margin: "6px 0 0" }} id="cf-say">{cf.used.toLocaleString("en-IN")} settings tested in {clockS(cf.seconds)} · {F.length} different quant{F.length > 1 ? "s" : ""} kept{judged > 0 ? ` · chosen after ${slipTxt(judged)}` : ""}.
        {rep.summary.no_unseen_fade ? " The last part of the period was used to choose as well, as you asked: paper-trade it before you use real money." : ""}</p>
    </div>

    <div className="card c-pad" id="opt-compare">
      <div className="c-h"><h3>{Who}, the new one, and both together</h3>
        <Info label="About this comparison">{Who} exactly as {many ? "they are" : "it is"}, the selected new quant, and the two traded in one account, all over the same days. Click another quant or a row of the ranking to see it here.</Info>
        {hasOwn && <SlipSeg id="opt-slip-sw" own={own} judged={judged} at={slipAt} set={setSlipAt}/>}
        {(row || !isPick) && <button type="button" className="ghost sm" id="opt-sel-run" disabled={busy} onClick={() => row ? row.run() : runQuant(cur.quant, isPick ? "moves on its own" : `moves on its own #${sel + 1}`)}>Run {name} as a quant ↗</button>}</div>
      {(F.length > 1 || row) && <div className="row sw-ranks" id="opt-picks">{F.map((f, i) => <button key={i} type="button" data-pick={i} className={`fchip ${!row && i === (F[sel] ? sel : 0) ? "on" : ""}`} onClick={() => setSel(i)}>{i ? `#${i + 1}` : "★ The pick"}</button>)}
        {row && <span className="fchip on">{row.name}</span>}</div>}
      <div className="tiles" id="opt-corr-tiles">
        <div className="tile" id="opt-corr-val"><span>Moves with {who}</span><b className={D.corr <= T + 0.02 ? "up" : "down"}>{c2(D.corr)}</b><small>0 = not at all, 1 = the same days · you asked for {T} or less</small></div>
        {W && W.lost > 0 ? <div className="tile" id="cf-weeks"><span>In the {W.lost} weeks {who} lost</span><b>{W.earned + W.idle} not hurt</b>
          <small>{[W.earned && `it earned in ${W.earned}`, W.idle && `did not trade in ${W.idle}`, W.also && `lost too in ${W.also}`].filter(Boolean).join(" · ")}</small><i className="cf-wk" aria-hidden="true">{[["earned", "e"], ["idle", "i"], ["also", "a"]].map(([k, l]) => W[k] > 0 && <em key={k} className={l} style={{ flex: W[k] }}/>)}</i></div>
          : <div className="tile"><span>On the unseen days</span><b className={D.oos >= 0 ? "up" : "down"}>{rs(D.oos)}</b><small>{rep.summary.no_unseen_fade ? "used to choose it as well, as you asked" : "days never used to choose it"}</small></div>}
        {G && <><div className="tile" id="opt-tog-profit"><span>Profit together</span><b>{rs(G.profit)}</b><small>{yours} {rs(refs.profit)} + the new one {rs(D.profit)}</small></div>
          <div className="tile" id="opt-tog-dd"><span>Worst fall together</span><b className="down">{rs(G.max_dd)}</b><small>{yours} alone {rs(refs.max_dd)} · the new one alone {rs(-Math.abs(D.max_dd))}</small></div></>}
      </div>
      {own_ ? <><div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}><h4 className="sub-h">Profit over the whole period</h4>
          <span className="seg sm" id="cf-both">{[["side", "Side by side"], ["both", "Both in one account"]].map(([v, l]) => <button key={v} type="button" className={both === v ? "on" : ""} onClick={() => setBoth(v)}>{l}</button>)}</span>
          <span className="muted small">the dashed line marks where the unseen days begin</span></div>
        <VsChart key={both} days={cv.days} now={pts(cv.refs)} opt={pts(both === "both" ? tog : own_)} mark={rep.split_day} nowName={Who} optName={both === "both" ? "Both together" : "The new one"}/></>
        : <p className="muted small">The line of this setting was not kept. Run it as a quant to see it.</p>}
      <div className="opt-vs cf-two">
        <div className="opt-tbox"><div className="row opt-tbox-h"><b>The numbers side by side</b><span className="muted small">whole period unless named · {slipTxt(on ? own : judged)}</span></div>
          <div className="tw"><table className="t vs-t" id="opt-vs"><thead><tr><th/><th className="num">{Who}</th><th className="num">The new one</th><th className="num">Both together</th></tr></thead><tbody>
            {line("Profit", refs.profit, D.profit, G && G.profit, rs, G && better(G.profit, refs.profit))}
            {line("Worst fall", refs.max_dd, -Math.abs(D.max_dd), G && G.max_dd, rs, G && better(G.max_dd, refs.max_dd))}
            {line("Sharpe ratio", refs.sharpe, D.sharpe, G ? G.sharpe : undefined, num, G && better(G.sharpe, refs.sharpe))}
            {P && line("Losing months", refs.bad_months, P.bad_months, G.bad_months, v => v == null ? "—" : `${v} of ${refs.months}`, better(G.bad_months, refs.bad_months, -1))}
            {P && line("Worst month", refs.worst_month, P.worst_month, G.worst_month, rs, better(G.worst_month, refs.worst_month))}
            {P && line("Days with a trade", refs.days, P.days, G.days, num)}
            {!many && line("Trades", now && now.trades, D.trades, undefined, num)}{!many && line("Kelly", now && now.kelly, D.kelly, undefined, num)}
            {line("Profit on the unseen days", rep.current && !many ? (on && c.now_oos != null ? c.now_oos : !on && rep.current.oos ? rep.current.oos.profit : null) : null, D.oos)}</tbody></table></div></div>
        <div className="opt-tbox"><div className="row opt-tbox-h"><b>When the new one trades</b>{!row && <span className="muted small">the legs are the same as yours</span>}</div>
          {row ? <p className="muted small" style={{ margin: 0 }}>{row.text}</p> : <div className="gm-cols" id="cf-says" style={{ marginTop: 0 }}>{[["Entry when", cur.entry], ["Exit when", cur.exit]].map(([t, xs]) => xs.length > 0 && <div className="gm-l" key={t}><b>{t}</b><ul>{xs.map((x, i) => <li key={i}>{x}</li>)}</ul></div>)}</div>}
          {!row && isPick && Y && <><div className="row opt-tbox-h" style={{ marginTop: 12 }}><b>Year by year</b><span className="muted small">{slipTxt(Y.slip)}</span></div>
            <div className="tw"><table className="t vs-t" id="cf-years"><thead><tr><th/><th className="num">{Who}</th><th className="num">The new one</th></tr></thead><tbody>{Y.rows.map(([y, a, b, u]) => <tr key={y}><td>{y}{u ? <span className="muted small"> · unseen</span> : ""}</td>
              <td className={`num ${a < 0 ? "down" : ""}`}>{rs(a)}</td><td className={`num ${b < 0 ? "down" : ""}`}><b>{rs(b)}</b></td></tr>)}</tbody></table></div></>}</div>
      </div>
    </div>

    {F.length > 1 && <div className="card c-pad" id="cf-found">
      <div className="c-h"><h3>Other quants that move on their own</h3><span className="chip">{F.length} found</span>
        <Info label="About this list">Every one stays under your target with {who}, makes money, and moves differently from the ones above it too. The first is the pick. Click a row to compare it above.</Info></div>
      <div className="tw"><table className="t sw-t"><thead><tr><th>#</th><th>P&amp;L line</th><th className="num" title="0 = not at all, 1 = the same days">Moves with yours</th><th className="num">Profit</th><th className="num">Worst fall</th><th className="num">Kelly</th><th className="num">Trades</th>
        <th className="num">Unseen profit</th><th className="num">Profit together</th><th className="num">Worst fall together</th><th>Warnings</th><th/></tr></thead>
        <tbody>{F.map((f, i) => <React.Fragment key={i}><tr className={`click${!row && i === (F[sel] ? sel : 0) ? " picked" : ""}`} data-found={i} onClick={() => show(i)}><td>{i ? i + 1 : "★"}</td>
          <td className="spark-td"><span className="spark-w"><Spark curve={f.curve} days={days} mark={rep.split_day}/></span></td><td className={`num ${f.corr <= T + 0.02 ? "up" : "down"}`}><b>{c2(f.corr)}</b></td>
          <td className={`num ${f.profit >= 0 ? "up" : "down"}`}>{rs(f.profit)}</td><td className="num down">{rs(-Math.abs(f.max_dd))}</td><td className="num">{f.kelly}</td><td className="num">{f.trades}</td>
          <td className={`num ${f.oos >= 0 ? "up" : "down"}`}>{rs(f.oos)}</td><td className="num">{rs(f.together.profit)}</td><td className="num down">{rs(f.together.max_dd)}</td>
          <td className="cf-bad">{f.bad.length ? f.bad.join(" · ") : <span className="up">✓ none</span>}</td>
          <td><span className="row" style={{ gap: 6, flexWrap: "nowrap" }}><button type="button" className="ghost sm" data-say={i} aria-expanded={open === i} onClick={e => { e.stopPropagation(); setOpen(open === i ? null : i); }}>{open === i ? "Hide" : "Conditions"}</button>
            <button type="button" className="ghost sm" data-run={i} disabled={busy} onClick={e => { e.stopPropagation(); runQuant(f.quant, i ? `moves on its own #${i + 1}` : "moves on its own"); }}>Run ↗</button></span></td></tr>
          {open === i && <tr className="gm-cond"><td/><td colSpan={11}><div className="cf-cond">{says(f)}</div></td></tr>}</React.Fragment>)}</tbody></table></div>
    </div>}

    {rankCard}

    <details className="card c-pad opt-more" id="opt-stages"><summary><b>How it got there</b> <span className="muted small">{cf.stages.length} steps · {cf.looks} place{cf.looks > 1 ? "s" : ""} looked at first, then the best one made better</span></summary>
      <ol className="cf-steps">{cf.stages.map(x => <li key={x.step} data-step={x.step} className={x.kept ? "" : "no"}><b>{x.what}</b><span className="muted small">{x.why}</span>
        <span className={`chip ${x.best ? "ok" : ""}`}>{x.best ? "★ The pick came from here" : x.text}</span>
        {x.profit != null && <span className="muted small cf-n">{rs(x.profit)} · worst fall {rs(-Math.abs(x.max_dd))} · Kelly {x.kelly} · {x.trades} trades · unseen {rs(x.oos)} · moves with yours {c2(x.corr)}</span>}</li>)}</ol></details>
  </>);
}
