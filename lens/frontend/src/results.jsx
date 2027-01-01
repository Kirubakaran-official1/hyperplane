// The result page (owner 2026-11-21: "complete inspiration from the image I attached … sleek, easy, one page"): the quant's header (its
// id, Copy and edit — one quant = one id = one result), the headline numbers, the profit curve on the days that traded with the drawdown
// below it, the metric cards (explanations behind "i"), transactions analytics, profit and loss by month and the trades — each with its
// best and worst moment and a minute-by-minute chart. Above the curve: illiquid trades in or out, and the leg chooser for multi-leg
// quants. Every number is worked out again in the browser from the trades (stats.js), so those two switches change everything at once.
// /quants/:id shows the quant's result; /runs/:id one run.
import React, { useEffect, useMemo, useState } from "react";
import { api, copyText, fmtDT, inr, Info, QuantName, quantText, StatusChip } from "./ui.jsx";
import { go, markNav } from "./app.jsx";
import { DrawdownChart, EquityChart, fmtDay, MonthlyPnl, SplitRow, TradeChart } from "./charts.jsx";
import { legsOf, summarize, view, withSlippage } from "./stats.js";
import { QuantDetails } from "./details.jsx";
import { mktOf, sesOf } from "./builder.jsx";
import { QuantmanBadge, QuantmanGuide } from "./quantman.jsx";
import { DeployDialog } from "./deploy.jsx";

const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";

const dm = d => new Date(d).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });

function csv(name, header, rows) {
  const q = v => { const s = String(v ?? ""); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([[header, ...rows].map(r => r.map(q).join(",")).join("\n")], { type: "text/csv" }));
  a.download = `${name}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// the grade beside a number: [class, word]
const sharpeGrade = v => v < 0 ? ["bad", "Poor"] : v < 1 ? ["wait", "Weak"] : v < 2 ? ["ok", "Good"] : v < 3 ? ["ok", "Very good"] : ["ok", "Excellent"];
const kellyGrade = v => v < 1 ? ["bad", "Weak"] : v < 2.5 ? ["wait", "Average"] : v < 4 ? ["ok", "Good"] : ["ok", "Strong"];

function Metric({ id, label, info, children, grade, sub }) {
  return (
    <div className="mt" id={id}>
      <div className="mt-h"><span>{label}</span>{info && <Info label={`About ${label}`}>{info}</Info>}</div>
      <div className="mt-v">{children}{grade && <span className={`chip ${grade[0]}`}>{grade[1]}</span>}</div>
      {sub && <small>{sub}</small>}
    </div>);
}

export function Metrics({ m }) {
  const per = m.trades ? m.profit / m.trades : 0;
  return (
    <div className="mgrid" id="r-metrics">
      <Metric label="Winning probability" sub={`${m.wins} won · ${m.losses} lost`} info="The share of trades that made money: trades in profit ÷ all trades.">
        <b>{m.win_pct}%</b></Metric>
      <Metric label="Average per trade" sub={`${m.trades} trades`} info="The total profit ÷ the number of trades — what one trade made on average, after slippage.">
        <b className={per >= 0 ? "up" : "down"}>{inr(Math.round(per))}</b></Metric>
      <Metric id="r-sharpe" label="Sharpe ratio" grade={sharpeGrade(m.sharpe || 0)} sub="steadiness of the daily profit"
        info={<>How steady the profit is: the average daily profit ÷ how much the daily profit swings, scaled to a year (× √252). Every trading day
          of the period counts — a day without a trade as zero. <b>Below 0</b> poor · <b>0 – 1</b> weak · <b>1 – 2</b> good · <b>2 – 3</b> very good ·
          <b> 3 and above</b> excellent. It needs no capital figure and leaves out interest rates.</>}>
        <b className={(m.sharpe || 0) >= 1 ? "up" : (m.sharpe || 0) < 0 ? "down" : ""}>{m.sharpe ?? "—"}</b></Metric>
      <Metric id="r-kelly" label="Risk per trade" grade={kellyGrade(m.risk_per_trade)} sub="Kelly × 5, out of 5"
        info={<>How much of your capital the Kelly rule would risk on each trade, on a 0 – 5 scale (the Kelly fraction × 5).
          Kelly = winning probability − losing probability ÷ (average profit ÷ average loss). <b>Below 1</b> weak · <b>about 1</b> average ·
          <b> near 5</b> strong.</>}>
        <b className={m.risk_per_trade >= 1 ? "up" : "down"}>{m.risk_per_trade}<em> / 5</em></b></Metric>
      {/* owner 2026-11-28: "show the drawdown and the drawdown cycles like Average profit · loss" — both values side by side */}
      <Metric id="r-maxdd" label="Max drawdown · cycles" sub={`${m.open_drawdown > m.max_drawdown ? `with trades still open: ${inr(-m.open_drawdown)} · ` : "worst fall · "}${m.drawdown_days} trading days from the high to recovery`}
        info={<>The biggest fall of the profit curve from a high point to a later low. The days count the trading days from that high until the curve was
          back at it (or to the end of the period if it never was). <b>Drawdown cycles</b>: how many times the curve fell from a high by at least a quarter of
          this worst fall before making a new high — a few deep falls or many repeated ones. <b>With trades still open</b>: the same fall, but measured at
          the worst moment while a trade was still running, not only after trades closed.</>}>
        <b className="down">{inr(-m.max_drawdown)}</b>
        {m.drawdown_cycles != null && <b className="sm2 dd-cyc" id="r-ddcyc">{m.drawdown_cycles}<em> cycle{m.drawdown_cycles === 1 ? "" : "s"}</em></b>}</Metric>
      <Metric label="Average profit · loss" sub="of the winning · losing trades" info="The average profit of the trades that made money, and the average loss of the trades that lost.">
        <b className="up">{inr(m.avg_profit)}</b><b className="down sm2">{inr(-m.avg_loss)}</b></Metric>
      <Metric label="Best · worst trade" sub="one trade" info="The biggest profit and the biggest loss of a single trade.">
        <b className="up">{inr(m.max_profit)}</b><b className="down sm2">{inr(-m.max_loss)}</b></Metric>
      <Metric label="Win · loss streak" sub="trades in a row" info="The most winning trades in a row, and the most losing trades in a row.">
        <b>{m.win_streak}<em> · </em>{m.loss_streak}</b></Metric>
    </div>);
}

function TradeModal({ rid, t, onClose }) {
  const [p, setP] = useState(null), [err, setErr] = useState("");
  useEffect(() => { api(`/api/bt/runs/${rid}/trades/${t.no}`).then(setP).catch(e => setErr(e.message)); }, [rid, t.no]);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, []);
  return (
    <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal wide" role="dialog" aria-label={`Trade ${t.no}`} id="trade-modal">
        <div className="modal-h"><h3>Trade {t.no} · {fmtDay(t.day)} · {t.entry_time} → {t.exit_day ? `${fmtDay(t.exit_day)} · ` : ""}{t.exit_time}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
        <div className="modal-b">
          <div className="kvg">
            <span>Profit<b className={t.pnl >= 0 ? "up" : "down"}>{inr(t.pnl)}</b></span>
            {t.peak != null && <span>Peak (best moment)<b className={t.peak >= 0 ? "up" : "down"}>{inr(t.peak)}</b></span>}
            {t.low != null && <span>Low (worst moment)<b className={t.low >= 0 ? "up" : "down"}>{inr(t.low)}</b></span>}
            <span>Closed by<b>{t.reason}</b></span>
            {t.days ? <span>Held<b>{t.days.length} trading days</b></span> : t.xm != null && <span>Held<b>{t.xm - t.em} min</b></span>}
          </div>
          {p ? <TradeChart path={p}/> : err ? <div className="err-box" role="alert">{err}</div> : <p className="muted">Loading the minutes…</p>}
          <div className="tw"><table className="t"><thead><tr><th>Leg</th><th>Instrument</th><th>Opened</th><th className="num">Entry</th><th className="num">Exit</th><th>Closed</th><th className="num">Peak · low</th><th className="num">Profit</th></tr></thead>
            <tbody>{t.legs.map((l, i) => <tr key={i}><td>Leg {l.leg || i + 1}{l.illiquid && <span className="chip wait tag">{l.old ? "Old price" : "Illiquid"}</span>}</td>
              <td>{l.action === "buy" ? "Buy" : "Sell"} {l.instrument}<small>{l.lots} lot{l.lots > 1 ? "s" : ""} · {l.qty} qty</small></td>
              <td>{l.ed && l.ed !== t.day ? `${dm(l.ed)} ` : ""}{l.entry_time || t.entry_time}{l.adj && <small>by {l.adj}</small>}{l.re ? <small>re-entry {l.re}</small> : null}</td>
              <td className="num">{l.entry}</td><td className="num">{l.exit}</td><td>{l.xd && l.xd !== t.day ? `${dm(l.xd)} ` : ""}{l.exit_time}<small>{l.reason}{l.trails ? ` · stop trailed ${l.trails}×` : ""}</small></td>
              <td className="num">{l.peak != null ? <><span className="up">{inr(l.peak)}</span> · <span className="down">{inr(l.low)}</span></> : "—"}</td>
              <td className={`num ${l.pnl >= 0 ? "up" : "down"}`}>{inr(l.pnl)}</td></tr>)}</tbody></table></div>
          <p className="note">The line is the trade's profit at the close of each minute while it was open (after a leg closes, what that leg made).
            Peak and low are the best and worst moments.</p>
        </div>
      </div>
    </div>);
}

const ChartIcon = () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 3v18h18"/><path d="m7 14 3-3 3 3 5-6"/></svg>;

export function Trades({ trades, full, name, rid, showCase }) {
  const [per, setPer] = useState(10), [page, setPage] = useState(0), [open, setOpen] = useState(null);
  useEffect(() => setPage(0), [trades]);
  let cum = 0;
  const rows = trades.map(t => ({ ...t, cum: (cum += t.pnl) })).reverse();             // newest first, as in the reference
  const pages = Math.max(1, Math.ceil(rows.length / per)), shown = rows.slice(page * per, page * per + per);
  const key = t => `${t._rid || rid}:${t.no}`;
  return (
    <div className="card c-pad" id="r-trades">
      <div className="c-h"><h3>Transaction order details</h3>
        <span className="chip">{trades.length} transactions</span>
        <button type="button" className="primary sm" id="r-csv" onClick={() => csv(name, ["Quant", "Case", "T.Id", "Day", "Entry", "Exit", "Leg", "Instrument", "Action", "Lots", "Qty", "Entry price", "Exit price", "Leg exit", "Why", "Leg P&L", "Illiquid", "Trade P&L", "Peak", "Low"],
          trades.flatMap(t => t.legs.map((l, i) => [t._quant || name, t.case, t.no, t.day, t.entry_time, t.exit_day ? `${t.exit_day} ${t.exit_time}` : t.exit_time, l.leg || i + 1, l.instrument, l.action, l.lots, l.qty, l.entry, l.exit, l.exit_time, l.reason, l.pnl, l.illiquid ? "yes" : "", i === 0 ? t.pnl : "", i === 0 ? t.peak ?? "" : "", i === 0 ? t.low ?? "" : ""])))}>Download CSV</button>
        <label className="muted small">Show <select value={per} onChange={e => { setPer(+e.target.value); setPage(0); }}>{[10, 25, 50, 100].map(n => <option key={n}>{n}</option>)}</select> orders</label></div>
      <div className="tw"><table className="t"><thead><tr>{showCase && <th>{showCase === "quant" ? "Quant" : "Case"}</th>}<th>T.Id</th><th>Instrument</th><th>Entry</th><th>Exit</th>
        <th className="num">Peak · low</th><th className="num">Profit</th><th className="num">Cumulative profit</th></tr></thead>
        <tbody>{shown.map(t => <tr key={key(t)} data-trade={t.no} className={t.illiquid ? "illq" : ""}>{showCase && <td>{showCase === "quant" ? t._quant : t.case}</td>}<td>{t.no}{t.illiquid && <span className="chip wait tag">{t.legs.some(l => l.old) ? "Old price" : "Illiquid"}</span>}</td>
          <td>{t.legs.map((l, i) => <small key={i} className="leg-l">{l.action === "buy" ? "Buy" : "Sell"} {l.instrument} · {l.lots} lot{l.lots > 1 ? "s" : ""} · {l.entry} → {l.exit}
            {t.legs.length > 1 && <em className={l.pnl >= 0 ? "up" : "down"}> {inr(l.pnl)}</em>}{t.legs.length > 1 && l.illiquid && <span className="chip wait tag">{l.old ? "Old price" : "Illiquid"}</span>}</small>)}</td>
          <td>{t.day.split("-").reverse().join("-")} {t.entry_time}</td><td>{(t.exit_day || t.day).split("-").reverse().join("-")} {t.exit_time}<small>{t.reason}{t.days ? ` · held ${t.days.length} days` : ""}</small></td>
          <td className="num"><span className="pk">{t.peak != null ? <><span className="up">{inr(Math.round(t.peak))}</span><span className="down">{inr(Math.round(t.low))}</span></> : <span className="muted">—</span>}</span>
            <button type="button" className="ic-btn" aria-label={`Chart of trade ${t.no}`} title="See this trade minute by minute" onClick={() => setOpen(t)}><ChartIcon/></button></td>
          <td className={`num ${t.pnl >= 0 ? "up" : "down"}`}>{inr(t.pnl)}</td><td className={`num ${t.cum >= 0 ? "up" : "down"}`}>{inr(Math.round(t.cum * 100) / 100)}</td></tr>)}
          {!rows.length && <tr><td colSpan={8} className="empty">No trades in this period.</td></tr>}</tbody></table></div>
      {pages > 1 && <div className="row" style={{ justifyContent: "space-between" }}><small className="muted">Showing {page * per + 1} to {Math.min(rows.length, page * per + per)} of {rows.length} entries</small>
        <span className="row"><button type="button" className="ghost sm" disabled={!page} onClick={() => setPage(p => p - 1)}>‹</button><small>{page + 1} / {pages}</small>
          <button type="button" className="ghost sm" disabled={page + 1 >= pages} onClick={() => setPage(p => p + 1)}>›</button></span></div>}
      {open && <TradeModal rid={open._rid || rid} t={full.get(key(open)) || open} onClose={() => setOpen(null)}/>}
    </div>);
}

// everything below the headline: curve + drawdown, metrics, analytics, months, trades — for one run or a portfolio of several
export function Report({ trades: raw, runDays, strategy, rid, name, top, extraNote, showCase, legLabel = "Leg", slip0 = 0 }) {
  const [leg, setLeg] = useState(""), [withIll, setWithIll] = useState(false), [slip, setSlip] = useState(String(slip0 || 0));
  const trades = useMemo(() => withSlippage(raw, slip, slip0), [raw, slip, slip0]);              // the slippage typed on this page
  const legs = useMemo(() => legsOf(trades, strategy), [trades, strategy]);
  const illiquid = useMemo(() => view(trades, leg || null, true).filter(t => t.illiquid).length, [trades, leg]);
  const shown = useMemo(() => view(trades, leg || null, withIll), [trades, leg, withIll]);
  const S = useMemo(() => summarize(shown, runDays), [shown, runDays]);
  const full = useMemo(() => new Map(trades.map(t => [`${t._rid || rid}:${t.no}`, t])), [trades, rid]);
  const m = S.metrics;
  return (<>
    {top && top(m, shown)}
    <div className="card c-pad">
      <div className="c-h"><h3>Run summary</h3>
        <label className="leg-pick" id="r-slip-l">Slippage %<input id="r-slip" type="number" min="0" max="5" step="0.05" value={slip} style={{ width: 80 }}
          onChange={e => setSlip(e.target.value)}/>
          <Info label="About slippage">Every entry and exit filled this much worse than the price: a buy that much higher, a sell that much lower. Type a value and
            every number, chart and trade on this page is worked out again. The exits stay where the backtest made them.</Info></label>
        {illiquid > 0 && <label className="chk" id="r-ill"><input type="checkbox" checked={withIll} onChange={e => setWithIll(e.target.checked)}/>Include trades that could not be filled ({illiquid})
          <Info label="About trades that could not be filled">Two kinds. <b>Illiquid</b>: the option kept exactly one price from entry to exit — nothing traded in
            between. <b>Old price</b>: the option had not traded yet that day, so the entry is at an earlier day's price that was not there in the market.
            Both are left out of every number, so the profit and the drawdown are real. Qubit counts them: tick this to compare with Qubit.</Info></label>}
        {legs.length > 1 && <label className="leg-pick">{legLabel}<select id="r-leg" value={leg} onChange={e => setLeg(e.target.value)}>
          <option value="">{showCase === "quant" ? "Everything together" : "All legs together"}</option>{legs.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>}
      </div>
      <EquityChart series={S.equity}/>
      <DrawdownChart drawdown={S.drawdown} daily={S.daily}/>
    </div>
    <Metrics m={m}/>
    <p className="note">The past backtesting performance of a quant does not indicate its future performance. The backtest uses minute-by-minute data
      (open / high / low / close); orders fill at the next minute's open. Brokerage and taxes are not included.
      {+slip ? ` Slippage: ${+slip}% on every entry and exit.` : " No slippage added."}{extraNote}</p>
    <div className="card c-pad" id="r-analytics">
      <div className="c-h"><h3>Transactions analytics</h3><span className="legend"><i className="hit"/>Hit<i className="miss"/>Miss<i className="pro"/>Profit<i className="los"/>Loss</span></div>
      <div className="an-g">
        <div><h4>Day of week</h4>{S.by_weekday.map(([k, v]) => <SplitRow key={k} label={k} v={v}/>)}</div>
        <div><h4>Year</h4>{S.by_year.map(([k, v]) => <SplitRow key={k} label={k} v={v}/>)}
          {S.by_case.length > 1 && <><h4>{showCase === "quant" ? "Quant" : "Case"}</h4>{S.by_case.map(([k, v]) => <SplitRow key={k} label={k} v={v}/>)}</>}</div>
      </div>
    </div>
    <div className="card c-pad"><h3>Profit and loss by month</h3><MonthlyPnl months={S.months}/></div>
    <Trades trades={shown} full={full} rid={rid} name={name} showCase={showCase || (S.by_case.length > 1 ? "case" : "")}/>
  </>);
}

export function Result({ quant, run, me }) {
  const [dep, setDep] = useState(false), [q, setQ] = useState(null), [r, setR] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [det, setDet] = useState(false), [ask, setAsk] = useState(false), [qmg, setQmg] = useState(false), [copied, setCopied] = useState("");
  const load = async () => {
    try {
      let rid = run, qq = null;
      if (quant) { qq = await api(`/api/quants/${quant}`); setQ(qq); rid = qq.run_id; markNav(qq.strategy && qq.strategy.index); }
      const rr = rid ? await api(`/api/bt/runs/${rid}`) : null;
      if (!quant && rr && rr.quant_id) setQ(await api(`/api/quants/${rr.quant_id}`));
      setR(rr); setErr(e0 => e0 && e0.startsWith("Lens could not be reached") ? "" : e0);
    } catch (e) { setErr(e.message); }
  };
  useEffect(() => { load(); }, [quant, run]);
  const live = r && ["queued", "running"].includes(r.status);
  useEffect(() => { if (!live) return; const t = setInterval(load, 2000); return () => clearInterval(t); }, [live]);
  const act = async (path, json) => { setBusy(true); setErr(""); try { await api(path, { method: "POST", json }); await load(); } catch (e) { setErr(e.message); } finally { setBusy(false); } };
  if (!q && !r) return <p className="muted">{err || "Loading…"}</p>;
  const res = (r && r.result) || {}, st = (r && r.strategy) || (q && q.strategy) || {};
  const qid = q && q.id, o = st.options || {}, w = res.warmup;
  const tile = (l, v, cls, small, id) => <div className="tile" id={id}><span>{l}</span><b className={cls || ""}>{v}</b>{small && <small>{small}</small>}</div>;
  const note = <>
    {w && w.late ? ` Trading began on ${fmtD(w.first_day)} — the indicators needed ${w.days} trading days of history first (${w.by}, ${w.tf}-minute candles).` : ""}
    {Object.keys(res.skipped || {}).length > 0 && <> Entries skipped: {Object.entries(res.skipped).map(([k, v]) => `${k} (${v})`).join(" · ")}.</>}</>;
  return (<div className="res" id="result">
    <div className="card c-pad">
      <div className="c-h"><h3 className="res-name">{q && qid ? <QuantName id={qid} name={q.name} big/> : (r && r.name)}{qid && <span className="chip" id="r-qid" title="Every quant has its own id">ID Q{qid}</span>}{qid && st.cases && <QuantmanBadge strategy={st} id="r-qmok"/>}</h3>
        {qid && <>
          <button type="button" className={`star ${q.favourite ? "on" : ""}`} aria-label="Favourite" onClick={() => act(`/api/quants/${qid}`, { favourite: !q.favourite })}>{q.favourite ? "★" : "☆"}</button>
          {r && r.status === "done" && <button type="button" className="ghost sm" id="r-opt" onClick={() => go(`/quants/${qid}/optimise`)}>Optimizer{q.optimizations ? ` · ${q.optimizations} run${q.optimizations === 1 ? "" : "s"}${q.optimizations_starred ? ` · ★${q.optimizations_starred}` : ""}` : ""}</button>}
          {r && r.status === "done" && <button type="button" className="ghost sm" id="r-corr" title="Find a good, steady quant of the same instrument and type whose days do not move with this one — so the two together fall less"
            onClick={() => setAsk(true)}>Find a non-correlated quant</button>}
          {r && r.status === "done" && <button type="button" className="ghost sm" id="r-adj-rev" title="Keep this quant's entry and exit as they are, and search a small opposite trade for the trades that turn against you"
            onClick={() => go(`/quants/${qid}/optimise?adj=reverse`)}>Find a reverse trade</button>}
          {r && r.status === "done" && <button type="button" className="ghost sm" id="r-adj" title="Keep this quant's entry and exit as they are, and search ready-made adjustments: a reverse trade, a quick exit, scaling, a straddle repair"
            onClick={() => go(`/quants/${qid}/optimise?adj=all`)}>Find an adjustment</button>}
          <button type="button" className="ghost sm" id="r-details" onClick={() => setDet(true)}>View details</button>
          {mktOf(null, st.index) !== "delta" && <button type="button" className="ghost sm" id="r-qm" title="The quant as numbered steps to build it in Quantman — Math split one sign at a time, every step with Copy"
            onClick={() => setQmg(true)}>Build in Quantman</button>}
          <button type="button" className="ghost sm" id="r-copyjson" title="The whole quant as text — paste it with Import in the builder of any Lens (e.g. the server's)"
            onClick={async () => { const ok = await copyText(quantText(q.name, q.strategy)); setCopied(ok ? "Copied — open Create quant → Import in the other Lens and paste" : "Copy did not work in this browser"); setTimeout(() => setCopied(""), 3500); }}>{copied ? "Copied ✓" : "Copy settings"}</button>
          <button type="button" className="primary sm" id="r-copy" onClick={() => go(`/quants/new?from=${qid}`)}>Copy and edit</button>
          {me && me.live_on && r && r.status === "done" && <button type="button" className="ghost sm" id="r-deploy" title="Run this quant on the live market — Paper, or later a broker account" onClick={() => setDep(true)}>Deploy</button>}</>}</div>
      {dep && <DeployDialog quant={qid} idx={st.index} name={q.name} positional={!!(st.options || {}).positional} onClose={() => setDep(false)}/>}
      {ask && <CorrAsk st={st} qid={qid} onClose={() => setAsk(false)}/>}
      {det && st.cases && <QuantDetails strategy={st} name={(q && q.name) || (r && r.name)} folder={q && q.folder_name} onClose={() => setDet(false)}/>}
      {qmg && st.cases && <QuantmanGuide strategy={st} name={(q && q.name) || (r && r.name)} lens={res.metrics} onClose={() => setQmg(false)}/>}
      <small className="muted">{st.index} · {fmtD(st.from)} → {fmtD(st.to)} · trades {o.start || sesOf(null, st.index).open} – {o.end || sesOf(null, st.index).end} ·
        a quant keeps its one result; to change it, Copy and edit makes a new quant.</small>
    </div>
    {err && <div className="err-box" role="alert">{err}</div>}
    {!r ? <div className="card empty">This quant has not run yet. <button type="button" className="primary sm" disabled={busy} onClick={() => act(`/api/quants/${qid}`, { run: true })}>Run it now</button></div>
      : r.status !== "done" ? <div className="card c-pad" id="r-status"><div className="row"><StatusChip status={r.status} progress={r.progress}/>
          <span className="muted">{r.status === "queued" ? "Waiting for a free engine…" : r.status === "running" ? "Testing minute by minute…" : r.message}</span></div>
          {r.status === "failed" && <div className="row"><p className="err-box" style={{ flex: 1 }}>{r.message}</p>
            <button type="button" className="primary sm" id="r-rerun" onClick={() => api(`/api/quants/${qid}`, { method: "POST", json: { run: true } }).then(() => window.location.reload()).catch(e => alert(e.message))}>Run again</button></div>}</div>
      : <Report trades={r.trades || []} runDays={res.run_days} strategy={st} rid={r.id} extraNote={note} slip0={res.slippage_pct || 0}
          name={`lens-${((q && q.name) || "backtest").replace(/[^A-Za-z0-9]+/g, "-")}-Q${qid || ""}`}
          top={m => <div className="tiles">
            {tile("Profit", inr(m.profit), m.profit >= 0 ? "up" : "down", `${m.trades} trades on ${m.days_traded} of ${m.days} days`, "r-profit")}
            {tile("Run type", "Historic", "", `${st.index} · lot ${res.lot}`)}
            {tile("From → to", `${fmtD(st.from)} → ${fmtD(st.to)}`, "dt", `ran ${fmtDT(r.ended_at)}`)}
            {tile("Status", "Completed", "up", `in ${res.seconds} s`)}
          </div>}/>}
  </div>);
}


// the non-correlated finder's questions before its page (owner 2026-12-13: "after the button ask a few questions — the period, then a check
// box to use the Math or not, default off")
function CorrAsk({ st, qid, onClose }) {
  const [pf, setPf] = useState(st.from || ""), [pt, setPt] = useState(st.to || ""), [math, setMath] = useState(false), [same, setSame] = useState(true);
  // the budget (owner 2026-12-13: "bring the budget for the non correlate"): the chips wait for the admin's limit, 1 L picked
  const [cap, setCap] = useState(null), [sb, setSb] = useState(100000);
  useEffect(() => { api("/api/bt/info").then(i => setCap(i.opt_limits ? i.opt_limits.combos : 100000)).catch(() => setCap(100000)); }, []);
  const ok = same || (pf && pt && pf < pt);
  const goOn = () => go(`/quants/${qid}/optimise?corr=1&pf=${same ? st.from : pf}&pt=${same ? st.to : pt}&math=${math ? 1 : 0}&sb=${sb}`);
  return <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal" role="dialog" aria-modal="true" aria-label="Find a non-correlated quant" id="corr-ask">
      <div className="modal-h"><h3>Find a non-correlated quant</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">
        <p className="muted small" style={{ marginTop: 0 }}>A new quant of {st.index} of the same type (the same legs, strike and expiry) whose good and bad days
          do not follow this one — the two together fall less.</p>
        <div className="fld"><span>Period to search on <Info label="The period">The days the search uses. The last part stays unseen and checks the result. The same
          period as your quant is the default (the two are compared day by day); a shorter, recent period finishes sooner.</Info></span>
          <label className="chk"><input type="checkbox" id="corr-ask-same" checked={same} onChange={e => { setSame(e.target.checked); if (e.target.checked) { setPf(st.from || ""); setPt(st.to || ""); } }}/>
            <span>Same period as this quant <span className="muted">({st.from} → {st.to})</span></span></label>
          {!same && <span className="row" id="corr-ask-dates" style={{ gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 6 }}>
            <input type="date" id="corr-ask-from" value={pf} onChange={e => setPf(e.target.value)} aria-label="From" style={{ width: 170 }}/>→
            <input type="date" id="corr-ask-to" value={pt} onChange={e => setPt(e.target.value)} aria-label="To" style={{ width: 170 }}/></span>}</div>
        <div className="fld" style={{ marginTop: 10 }}><span>Budget <Info label="The budget">How many settings the search may test. More looks deeper and
          takes longer; it moves step by step and stops early when nothing better is left.</Info></span>
          <span className="row" id="corr-ask-sb" style={{ gap: 6, flexWrap: "wrap" }}>{cap == null ? <small className="muted">Getting your limit…</small> :
            [[100000, "1 L"], [500000, "5 L"], [1000000, "10 L"], [2000000, "20 L"], [5000000, "50 L"], [10000000, "1 Cr"]].filter(([v]) => v <= cap)
              .map(([v, l]) => <button key={v} type="button" data-sb={v} className={`fchip ${sb === v ? "on" : ""}`} onClick={() => setSb(v)}>{l}</button>)}</span></div>
        <label className="chk" style={{ marginTop: 10 }}><input type="checkbox" id="corr-ask-math" checked={math} onChange={e => setMath(e.target.checked)}/>
          <span>Use Math formulas too</span></label>
        <small className="muted" style={{ display: "block" }}>Off: plain indicators only (RSI, Super Trend, ADX, CPR …). On: also ready-made and new formulas built from them.</small>
        {!ok && <div className="err-box">The start must be before the end.</div>}
      </div>
      <div className="modal-f"><button type="button" className="ghost sm" onClick={onClose}>Cancel</button>
        <button type="button" className="primary sm" id="corr-ask-go" disabled={!ok || cap == null} onClick={goOn}>Continue</button></div>
    </div></div>;
}
