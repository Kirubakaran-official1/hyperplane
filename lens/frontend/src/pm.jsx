// The portfolio manager — portfolio intelligence (owner 2026-12-17: "the current portfolio manager is the worst … the best suggestion by the
// filter first … remove the unwanted AI summaries … start with the capital, drawdown, overall profit stats, the graph, then the drawdown, then the
// basic stats … filters: the lots that bring the best Kelly, the steadiest, the best standard deviation, less drawdown along with the proper
// diversification … the data table like the quant's at the end"). Earlier rounds: 2026-12-02 (the loss of ~₹60 L from oversizing), 12-05, 12-06.
// /pm = saved portfolios · /pm/new · /pm/:id = the setup + the last analysis (engine/pf.py + core/src/pf.rs, bt_runs kind 'portfolio').
import React, { useEffect, useMemo, useState } from "react";
import { api, inrShort as rs, Info } from "./ui.jsx";
import { go } from "./app.jsx";
import { EquityChart, DrawdownChart, MonthlyPnl } from "./charts.jsx";
import { Metrics, Trades } from "./results.jsx";
import { summarize } from "./stats.js";

const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const n0 = v => v == null ? "—" : Math.round(v).toLocaleString("en-IN");
const pc = (v, d = 1) => `${(+v || 0).toFixed(d)} %`;
const DEF = { capital: 1e7, limitPct: 15, limitRs: null, fill_pct: 10, window: 3, goal: "balanced" };
const LIMITED = {
  drawdown: "your maximum drawdown", capital: "your capital (the money in trades + the drawdown kept aside)", market: "what the market can fill",
  floor: "its profit floor — 60 % of the Balanced portfolio's profit", spread: "keeping the risk spread over the quants",
};
const DECAY = { ok: ["up", "Holding up"], patch: ["warn", "Bad patch"], fading: ["down", "Fading"], short: ["muted", "Too few trades"] };
const CELL = { up: "rising", down: "falling", side: "sideways", calm: "calm", wild: "wild" };
const cellTxt = k => { if (!k) return ""; const [a, b] = k.split("-"); return `${CELL[a]}, ${CELL[b]}`; };
const monTxt = m => new Date(m + "-01").toLocaleDateString("en-IN", { month: "short", year: "numeric" });
const luck = v => v == null ? ["muted", "—"] : v >= 0.95 ? ["up", "Real edge"] : v >= 0.8 ? ["warn", "Probably real"] : ["down", "Could be luck"];

export function PortfolioManager({ id }) {
  return id ? <PmPage id={id} key={id}/> : <PmList/>;
}

// ── saved portfolios ──
function PmList() {
  const [rows, setRows] = useState(null), [err, setErr] = useState("");
  const load = () => api("/api/portfolios").then(setRows).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  const del = async p => {
    if (!window.confirm(`Delete the portfolio "${p.name}" and its analyses?`)) return;
    try { await api(`/api/portfolios/${p.id}/delete`, { method: "POST", json: {} }); load(); } catch (e) { setErr(e.message); }
  };
  return (<div className="pm">
    <div className="card c-pad pm-hero">
      <div><h3>Portfolio manager</h3>
        <p className="muted">Pick your quants, your capital and the drawdown you accept. Lens searches 1 crore lot combinations for the goal you choose — best Kelly,
          steadiest, least drawdown, fewest losing months … — and checks the answer on days it never saw.</p></div>
      <button type="button" className="primary" id="pm-new" onClick={() => go("/pm/new")}>+ New portfolio</button>
    </div>
    {err && <div className="err">{err}</div>}
    {!rows ? <p className="muted">Loading…</p> : !rows.length ? <div className="card empty" id="pm-empty">No portfolios yet — start one with “New portfolio”.</div> :
      <div className="card"><div className="tw"><table className="t" id="pm-list"><thead><tr><th>Portfolio</th><th className="num">Quants</th><th className="num">Capital</th>
        <th className="num">Drawdown you accept</th><th className="num">Profit</th><th className="num">Max drawdown</th><th>Last analysis</th><th>Updated</th><th/></tr></thead>
        <tbody>{rows.map(p => { const m = p.goal_m; return <tr key={p.id} data-pm={p.id} className="click" onClick={() => go(`/pm/${p.id}`)}>
          <td><a href={`/pm/${p.id}`} onClick={e => { e.preventDefault(); e.stopPropagation(); go(`/pm/${p.id}`); }}><b>{p.name}</b></a></td>
          <td className="num">{p.quants.length}</td><td className="num">{rs(p.settings.capital)}</td><td className="num">{rs(p.settings.limit)}</td>
          <td className={`num ${m && m.profit >= 0 ? "up" : "down"}`}>{m ? rs(m.profit) : "—"}</td><td className="num down">{m ? rs(-m.dd) : "—"}</td>
          <td>{p.run_status === "done" ? (m ? <span className="muted">done</span> : <span className="muted">older engine — analyse again</span>) : p.run_status ? <span className="muted">{p.run_status}</span> : <span className="muted">not analysed</span>}</td>
          <td>{fmtD(p.updated_at)}</td>
          <td><button type="button" className="sm" onClick={e => { e.stopPropagation(); del(p); }}>Delete</button></td></tr>; })}</tbody></table></div></div>}
  </div>);
}

// ── one portfolio: the setup, then the analysis ──
function PmPage({ id }) {
  const isNew = id === "new";
  const [quants, setQuants] = useState(null), [p, setP] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const [name, setName] = useState("My portfolio"), [picks, setPicks] = useState([]), [set_, setSet] = useState(DEF), [edit, setEdit] = useState(isNew);
  useEffect(() => { api("/api/quants").then(setQuants).catch(e => setErr(e.message)); }, []);
  const load = () => api(`/api/portfolios/${id}`).then(r => {
    setP(r); setName(r.name); setPicks(r.quants);
    const s = r.settings; setSet({ ...DEF, ...s, limitPct: Math.round(1000 * s.limit / s.capital) / 10, limitRs: null });
    return r;
  });
  useEffect(() => { if (!isNew) load().catch(e => setErr(e.message)); }, [id]);
  const running = p && ["queued", "running"].includes(p.run_status);
  useEffect(() => { if (!running) return; const t = setInterval(() => load().catch(() => {}), 2000); return () => clearInterval(t); }, [running]);
  const limit = set_.limitRs != null ? set_.limitRs : set_.capital * set_.limitPct / 100;
  const body = (np = picks, over = {}) => ({ name: name.trim() || "My portfolio", quants: np.map(x => ({ id: x.id, size: Math.max(0, Math.round(+x.size || 0)) })),
    settings: { capital: +set_.capital, limit: Math.round(limit), fill_pct: set_.fill_pct, window: set_.window, goal: set_.goal || "balanced", ...over } });
  const save = async (analyse = true) => {
    setErr(""); setBusy(true);
    try {
      let pid = id;
      if (isNew) pid = (await api("/api/portfolios", { method: "POST", json: body() })).id;
      else await api(`/api/portfolios/${id}`, { method: "POST", json: body() });
      if (analyse) await api(`/api/portfolios/${pid}/analyse`, { method: "POST", json: {} });
      if (isNew) { go(`/pm/${pid}`); return; }
      await load(); setEdit(false);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  // the lots shown become the portfolio's own sizes (and the goal its default view)
  const saveLots = async (byId, goal) => {
    const np = picks.map(x => ({ ...x, size: byId[x.id] != null ? byId[x.id] : x.size }));
    try {
      await api(`/api/portfolios/${id}`, { method: "POST", json: body(np, goal ? { goal } : {}) });
      setPicks(np); if (goal) setSet(s => ({ ...s, goal })); await load(); return true;
    } catch (e) { setErr(e.message); return false; }
  };
  if (!isNew && !p) return <p className="muted">{err || "Loading…"}</p>;
  const res = p && p.run && p.run.status === "done" ? p.run.result : null;
  const fresh = res && JSON.stringify(res.quants.map(q => q.id).sort()) === JSON.stringify(picks.map(q => q.id).sort())
    && res.settings.capital === p.settings.capital && res.settings.limit === p.settings.limit;
  return (<div className="pm">
    <div className="pm-head">
      <a href="/pm" onClick={e => { e.preventDefault(); go("/pm"); }} className="muted">← Portfolios</a>
      <h3 id="pm-name">{name}</h3>
      {!isNew && !edit && <button type="button" className="sm" id="pm-edit" onClick={() => setEdit(true)}>Edit quants or settings</button>}
      {!isNew && !edit && <button type="button" className="primary sm" id="pm-again" disabled={busy || running} onClick={() => save(true)}>{running ? "Analysing…" : "Analyse again"}</button>}
    </div>
    {err && <div className="err" id="pm-err">{err}</div>}
    {(edit || isNew) && <Setup quants={quants} name={name} setName={setName} picks={picks} setPicks={setPicks} set_={set_} setSet={setSet} limit={limit}
      busy={busy} onGo={() => save(true)} onCancel={isNew ? null : () => { setEdit(false); load(); }}/>}
    {running && <div className="card c-pad pm-run" id="pm-running"><b>Analysing…</b> <span className="muted">{p.run_message || "waiting for the engine"}</span>
      <div className="pm-prog"><i style={{ width: `${Math.round(100 * (p.run_progress || 0))}%` }}/></div></div>}
    {p && p.run_status === "failed" && <div className="err" id="pm-failed">The analysis stopped: {p.run_message}</div>}
    {res && !running && (res.version === 2
      ? <Report res={res} p={p} stale={!fresh} onSave={saveLots} key={p.last_run_id}/>
      : <div className="card c-pad" id="pm-old">This analysis was made by the older engine — press <b>Analyse again</b> for the new one.</div>)}
  </div>);
}

// ── the setup ──
function Setup({ quants, name, setName, picks, setPicks, set_, setSet, limit, busy, onGo, onCancel }) {
  const [q, setQ] = useState(""), [mkt, setMkt] = useState("all");
  const ok = (quants || []).filter(x => x.status === "done");
  const Q = q.trim().toLowerCase();
  const list = ok.filter(x => (mkt === "all" || (mkt === "mcx") === !!x.commodity) && (!Q || `q${x.id} ${x.name} ${x.idx} ${x.folder || ""}`.toLowerCase().includes(Q)));
  const has = new Set(picks.map(x => x.id));
  const byId = Object.fromEntries((quants || []).map(x => [x.id, x]));
  const toggle = x => setPicks(has.has(x.id) ? picks.filter(y => y.id !== x.id) : [...picks, { id: x.id, size: 1 }]);
  const can = picks.length >= 2 && set_.capital > 0 && limit > 0 && limit <= set_.capital;
  const capTxt = set_.capital ? Math.round(set_.capital).toLocaleString("en-IN") : "";
  return (<div className="card c-pad pm-setup" id="pm-setup">
    <div className="pm-cols">
      <div className="pm-step"><b className="pm-n">1</b><div>
        <label className="fld"><span>Name</span><input id="pm-f-name" value={name} maxLength={80} onChange={e => setName(e.target.value)}/></label>
        <div className="pm-sub">Quants <small className="muted">· {picks.length} chosen · only quants with a finished backtest</small></div>
        <div className="pm-pickbar"><input id="pm-q" placeholder="Search quants — name, Q12, NIFTY, folder…" value={q} onChange={e => setQ(e.target.value)}/>
          <div className="seg">{[["all", "All"], ["nse", "NSE"], ["mcx", "Commodity"]].map(([k, l]) => <button key={k} type="button" className={mkt === k ? "on" : ""} onClick={() => setMkt(k)}>{l}</button>)}</div>
          <button type="button" className="sm" id="pm-all" onClick={() => setPicks([...picks, ...list.filter(x => !has.has(x.id)).map(x => ({ id: x.id, size: 1 }))].slice(0, 60))}>Add all shown</button></div>
        <div className="pm-picklist" id="pm-picklist">{quants == null ? <p className="muted">Loading…</p> : !list.length ? <p className="muted">No finished quants match.</p> :
          list.map(x => <label key={x.id} className={`pm-pi ${has.has(x.id) ? "on" : ""}`} data-q={x.id}><input type="checkbox" checked={has.has(x.id)} onChange={() => toggle(x)}/>
            <span><b>Q{x.id}</b> {x.name}</span><small>{x.idx}{x.folder ? ` · ${x.folder}` : ""}</small></label>)}</div>
      </div></div>
      <div className="pm-step"><b className="pm-n">2</b><div className="pm-chosen">
        <div className="pm-sub">Your lots now <Info>How many times each quant's own lots you trade today: 1 = the quant as built, 3 = three times its lots. The analysis
          shows your lots next to the ones it finds.</Info></div>
        {!picks.length ? <p className="muted">Tick at least two quants.</p> : <div className="pm-chosen-l" id="pm-chosen">{picks.map(x => <div key={x.id} className="pm-ci" data-c={x.id}>
          <span><b>Q{x.id}</b> {byId[x.id] ? byId[x.id].name : ""}</span>
          <input type="number" min="0" max="1000000" value={x.size} aria-label={`Lots of Q${x.id}`} onChange={e => setPicks(picks.map(y => y.id === x.id ? { ...y, size: e.target.value } : y))}/>
          <button type="button" className="x" aria-label="Remove" onClick={() => setPicks(picks.filter(y => y.id !== x.id))}>×</button></div>)}</div>}
      </div></div>
      <div className="pm-step"><b className="pm-n">3</b><div className="pm-money">
        <label className="fld"><span>Capital</span><input id="pm-cap" inputMode="numeric" value={capTxt} onChange={e => setSet({ ...set_, capital: +e.target.value.replace(/\D/g, "") || 0 })}/></label>
        <div className="pm-chips">{[[1e6, "10 L"], [2.5e6, "25 L"], [5e6, "50 L"], [1e7, "1 Cr"], [5e7, "5 Cr"], [1e8, "10 Cr"], [1e9, "100 Cr"]].map(([v, l]) =>
          <button key={l} type="button" className={`chip ${set_.capital === v ? "on" : ""}`} onClick={() => setSet({ ...set_, capital: v })}>₹{l}</button>)}</div>
        <div className="pm-sub">Maximum drawdown you accept <Info>The biggest fall from your highest point you can take without changing your plan. Example: ₹15 L on ₹1 Cr
          means you accept seeing the account at ₹85 L after its best. No portfolio Lens suggests falls more than this in the history — counting the lowest point inside a day —
          and the money in trades plus this amount always fits your capital.</Info></div>
        <div className="pm-row"><div className="seg">{[5, 10, 15, 20, 25].map(v => <button key={v} type="button" className={set_.limitRs == null && set_.limitPct === v ? "on" : ""}
          onClick={() => setSet({ ...set_, limitPct: v, limitRs: null })}>{v} %</button>)}</div>
          <span className="muted">=</span><input id="pm-limit" inputMode="numeric" className="pm-lim" value={Math.round(limit).toLocaleString("en-IN")}
            onChange={e => setSet({ ...set_, limitRs: +e.target.value.replace(/\D/g, "") || 0 })}/></div>
        <div className="pm-sub">Market share per order <Info>The most of the market's traded quantity one order may take, spread over a few minutes. More than ~10 %
          moves the price against you. Lens reads the real traded quantity at every entry and exit of every trade and keeps the lots within it (you can switch that
          off on the result).</Info></div>
        <div className="pm-row"><div className="seg" id="pm-fill">{[5, 10, 20].map(v => <button key={v} type="button" className={set_.fill_pct === v ? "on" : ""} onClick={() => setSet({ ...set_, fill_pct: v })}>{v} %</button>)}</div>
          <span className="muted">over</span><div className="seg" id="pm-win">{[1, 3, 5].map(v => <button key={v} type="button" className={set_.window === v ? "on" : ""} onClick={() => setSet({ ...set_, window: v })}>{v} min</button>)}</div></div>
      </div></div>
    </div>
    <div className="pm-foot">{!can && <small className="muted">{picks.length < 2 ? "Choose at least two quants." : limit > set_.capital ? "The drawdown can't be above the capital." : "Set the capital and the drawdown."}</small>}
      {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
      <button type="button" className="primary" id="pm-go" disabled={!can || busy} onClick={onGo}>{busy ? "Saving…" : "Save and analyse"}</button></div>
  </div>);
}

// ── the numbers of any lots, in the browser from the report's day × quant profit (the engine's evaluate, engine/pf.py) ──
function useRisk(res) {
  return useMemo(() => {
    const P = res.matrix.pnl, D = P.length, Q = res.quants.length, sd = new Float64Array(Q), C = Array.from({ length: Q }, () => new Float64Array(Q));
    for (let i = 0; i < Q; i++) { let m = 0; for (let t = 0; t < D; t++) m += P[t][i]; m /= D || 1; let v = 0; for (let t = 0; t < D; t++) v += (P[t][i] - m) ** 2; sd[i] = Math.sqrt(v / (D || 1)); }
    res.order.forEach((a, x) => res.order.forEach((b, y) => { C[a][b] = res.corr[x][y] * sd[a] * sd[b]; }));
    return { sd, C };
  }, [res]);
}
function numbersOf(res, lots, risk) {
  const M = res.matrix, D = M.days.length, Q = lots.length;
  const s = new Float64Array(D);
  let money = 0;
  for (let t = 0; t < D; t++) {
    let a = 0, c = 0; const r = M.pnl[t], k = M.money[t];
    for (let i = 0; i < Q; i++) if (lots[i]) { a += lots[i] * r[i]; c += lots[i] * k[i]; }
    s[t] = a; if (c > money) money = c;
  }
  let cum = 0, peak = 0, dd = 0; const cumA = new Float64Array(D), mon = new Map();
  for (let t = 0; t < D; t++) { cum += s[t]; cumA[t] = cum; if (cum > peak) peak = cum; if (peak - cum > dd) dd = peak - cum; const m = M.days[t].slice(0, 7); mon.set(m, (mon.get(m) || 0) + s[t]); }
  const tm = (D + 1) / 2; let cm = 0; for (let t = 0; t < D; t++) cm += cumA[t]; cm /= D || 1;
  let tc = 0, tt = 0, cc = 0; for (let t = 0; t < D; t++) { const a = t + 1 - tm, c = cumA[t] - cm; tc += a * c; tt += a * a; cc += c * c; }
  const steady = cum > 0 && tt > 0 && cc > 0 && tc > 0 ? tc * tc / (tt * cc) : 0;
  const ms = [...mon.entries()], lose = ms.filter(x => x[1] < 0), wm = ms.reduce((a, b) => (b[1] < a[1] ? b : a), ["", 0]);
  const cn = lots.map((_, i) => { let v = 0; for (let j = 0; j < Q; j++) v += risk.C[i][j] * (lots[j] || 0); return v; });
  const v = lots.reduce((a, n, i) => a + (n || 0) * cn[i], 0), sn = lots.reduce((a, n, i) => a + (n || 0) * risk.sd[i], 0);
  const share = lots.map((n, i) => (v > 0 ? (n || 0) * cn[i] / v : 0));
  const years = Math.max(1 / 252, D / 252);
  return { profit: cum, year: cum / years, dd, money, steady, months: ms.length, losing: lose.length, worstMonth: Math.min(0, wm[1]), worstAt: wm[0],
    dr: v > 0 ? sn / Math.sqrt(v) : 0, share, maxShare: Math.max(0, ...share) };
}

// ── the report ──
function Report({ res, p, stale, onSave }) {
  const S = res.settings, cap = S.capital, lim = S.limit, Q = res.quants.length;
  const hasFree = !!res.goals_free;
  const [free, setFree] = useState(false);
  const goals = free && hasFree ? res.goals_free : res.goals;
  const [gk, setGk] = useState((p.settings && p.settings.goal) || "balanced");
  const [custom, setCustom] = useState(null), [saved, setSaved] = useState(""), [busy, setBusy] = useState(false);
  const g = gk === "now" ? null : goals.find(x => x.key === gk) || goals[0];
  const lots = custom || (g ? g.lots : res.now.lots);
  const lotsKey = lots.join(",");
  const risk = useRisk(res);
  const x = useMemo(() => numbersOf(res, lots, risk), [res, lotsKey, risk]);
  const loaded = useQuantTrades(res);
  const book = useMemo(() => (loaded.map ? buildBook(res, loaded.map) : null), [loaded.map]);
  const combined = useMemo(() => (book ? scaledTrades(book, lots) : null), [book, lotsKey]);
  const S2 = useMemo(() => (combined ? summarize(combined, res.matrix.days) : null), [combined]);
  const pick = k => { setGk(k); setCustom(null); setSaved(""); };
  const label = custom ? "your edited lots" : g ? g.name : "your lots";
  const free_ = cap - x.money - lim;
  const chip = (key, name, m, info, extra) => (<button key={key} type="button" data-goal={key} className={`pm-gc ${gk === key && !custom ? "on" : ""}`} onClick={() => pick(key)}>
    <span className="pm-gc-h"><b>{name}</b>{info && <Info>{info}</Info>}</span>
    <span className={m.profit >= 0 ? "up" : "down"}>{rs(m.profit)}</span>
    <small>drawdown {rs(m.dd)} · {Math.round(m.losing_months)} of {Math.round(m.months)} months lost</small>{extra}</button>);
  return (<div className="pm-rep" id="pm-report">
    {stale && <div className="note" id="pm-stale">The quants or the capital changed since this analysis — press “Analyse again”.</div>}

    <div className="card c-pad" id="pm-goal-card">
      <div className="pm-sh"><h4>Best lots for your goal</h4><Info>Each goal is a different idea of “best”. For each one Lens searched about {n0(res.engine.evaluations / (hasFree ? 14 : 7))} lot
        combinations on your real history and on {res.engine.histories - 2} made-up histories built from its days (blocks of 10 real days in a new order), then took
        the lots that win across the histories — not the lots that fit one past exactly. Every portfolio here keeps your drawdown ({rs(lim)}) and your capital
        ({rs(cap)}), and spreads the risk (no quant above a quarter of it, no group of look-alike quants above 40 %).</Info>
        {hasFree && <label className="pm-sw" id="pm-free"><input type="checkbox" checked={!free} onChange={e => { setFree(!e.target.checked); setCustom(null); }}/>
          <span>Within what the market can fill</span> <Info>On: no quant trades more lots than the market's traded quantity can fill on a typical trade, at your
          market share per order ({S.fill_pct} % over {S.window} min). Off: only your drawdown and capital limit the lots — the profit shown is then likely too rosy
          for the quants above their market limit, because real fills would be worse.</Info></label>}
        <span className="muted pm-eng">{n0(res.engine.evaluations)} combinations · {res.engine.seconds} s</span></div>
      <div className="pm-goals" id="pm-goals">
        {chip("now", "Your lots", res.now.m, "The lots you trade today (set in “Edit quants or settings”).")}
        {goals.map(gg => chip(gg.key, gg.name, gg.m, gg.info))}
      </div>
      {g && !custom && <p className="pm-say" id="pm-limited">{g.name}: the lots stop at <b>{LIMITED[g.limited_by] || g.limited_by}</b>.
        {g.limited_by === "market" && " More money here needs more quants or other markets — your capital is not the limit."}</p>}
    </div>

    <div className="ins-row" id="pm-head">
      <div className="ins t-ok"><span>Profit <Info>All the days added up at these lots ({fmtD(res.period.from)} → {fmtD(res.period.to)}), before tax and charges.</Info></span>
        <b className={x.profit >= 0 ? "up" : "down"}>{rs(x.profit)}</b><small>{rs(x.year)} a year · {pc(100 * x.year / cap)} a year on your capital</small></div>
      <div className={`ins ${x.dd > lim ? "t-bad" : "t-wait"}`}><span>Max drawdown <Info>The deepest fall from a high on the days' closes, in the real history. Your limit: {rs(lim)}.</Info></span>
        <b className="down">{rs(-x.dd)}</b><small>{pc(100 * x.dd / lim, 0)} of the {rs(lim)} you accept</small></div>
      <div className={`ins ${free_ < 0 ? "t-bad" : ""}`} id="pm-c-use"><span>In trades <Info>The premium and margin of all the quants' trades on the busiest day, added up. Kept aside: the
        drawdown you accept, so a bad stretch never forces you to stop. Free: what is left of your capital.</Info></span><b>{rs(x.money)}</b>
        <small>{rs(lim)} kept aside · {free_ >= 0 ? `${rs(free_)} free` : <span className="down">{rs(-free_)} short</span>} of {rs(cap)}</small></div>
      <div className="ins"><span>Losing months <Info>Calendar months that ended in a loss, all the quants together at these lots.</Info></span>
        <b>{x.losing} <small>of {x.months}</small></b><small>worst month {rs(x.worstMonth)}{x.worstAt ? ` · ${monTxt(x.worstAt)}` : ""}</small></div>
      <div className="ins"><span>Kelly <Info>The quant page's Kelly number for all the trades together (risk per trade, 0 – 5): the edge for each rupee risked on a trade.</Info></span>
        <b>{S2 ? S2.metrics.risk_per_trade : "…"}</b><small>Sharpe {S2 ? S2.metrics.sharpe : "…"}</small></div>
      <div className="ins"><span>Steadiness <Info>How close the profit curve is to a straight line going up (R², 0 – 100 %). 0 when it lost money.</Info></span>
        <b>{pc(100 * x.steady)}</b><small>a straight rising line = 100 %</small></div>
      <div className="ins"><span>Diversification <Info>The diversification ratio: each quant's own day-to-day swing added up ÷ the portfolio's swing. 1 = no spreading (they all move
        together); higher = their bad days cancel out. The largest share of the risk any one quant carries is under it.</Info></span>
        <b>{x.dr.toFixed(2)}×</b><small>largest quant {pc(100 * x.maxShare, 0)} of the risk · {res.eff_bets} independent bets in all</small></div>
      <div className="ins"><span>Lots <Info>The lots of every quant together, as multiples of each quant as built (its own lots), and how many quants are in.</Info></span>
        <b>{n0(lots.reduce((a, b) => a + b, 0))}</b><small>{lots.filter(v => v > 0).length} of {Q} quants in · {label}</small></div>
    </div>

    <div className="card c-pad" id="pm-pnl">
      <div className="pm-sh"><h4>Profit and drawdown</h4><Info>All the quants' trades together at {label} — the same charts as a quant's own page: the cumulative profit, and under it how
        far it stood below its best (the drawdown cycles shaded) or each day's profit. Illiquid trades left out, as on a quant's page.</Info><span className="chip tag" id="pm-pnl-at">{label}</span></div>
      {S2 ? <><EquityChart series={S2.equity}/><DrawdownChart drawdown={S2.drawdown} daily={S2.daily}/></> : <p className="muted" id="pm-pnl-wait">{loaded.err || "Loading the quants' trades…"}</p>}
      {S2 && loaded.err && <small className="muted">{loaded.err}</small>}
    </div>

    {S2 && <div className="card c-pad" id="pm-month-card"><div className="pm-sh"><h4>Profit and loss by month</h4><Info>Each month's profit at {label} — green for profit, red for loss,
      deeper = bigger. Click a month for its details.</Info></div><MonthlyPnl months={S2.months}/></div>}

    {S2 && <div className="card c-pad" id="pm-stats"><div className="pm-sh"><h4>Statistics</h4><Info>The quant page's numbers for all the trades together at {label}.</Info></div>
      <Metrics m={S2.metrics}/></div>}

    <LotsTable res={res} g={g} lots={lots} setLots={v => { setCustom(v); setSaved(""); }} custom={!!custom} x={x} onReset={() => setCustom(null)}
      saved={saved} busy={busy} onSave={async () => {
        setBusy(true);
        try { if (await onSave(Object.fromEntries(res.quants.map((q, i) => [q.id, lots[i]])), custom || !g ? null : g.key)) setSaved(`Saved: these are now your lots${g && !custom ? ` · ${g.name} opens first` : ""}.`); }
        finally { setBusy(false); } }}/>

    <Unseen res={res} g={g} custom={!!custom}/>

    <details className="card c-pad" id="pm-corr"><summary><b>How the quants move together</b> <span className="muted">· {res.eff_bets} independent bets among {Q} quants</span></summary>
      <Matrix res={res}/></details>

    {combined && <Trades trades={combined} full={new Map()} name={p.name} showCase="quant"/>}
  </div>);
}

// ── each quant: its lots (editable), what it brings, and what Lens knows about it ──
function LotsTable({ res, g, lots, setLots, custom, x, onReset, onSave, saved, busy }) {
  const P = res.matrix.pnl, nb = res.engine.histories ? (res.engine.histories - 2) / 2 : 0;
  const rows = res.quants.map((q, i) => { let p = 0; for (const r of P) p += r[i]; return { q, i, alone: p * lots[i] }; });
  return (<div className="card c-pad" id="pm-lots">
    <div className="pm-sh"><h4>Lots by quant</h4><Info>Change any number and every figure above follows at once. <b>Kept in</b>: in how many of the {nb} made-up histories this quant got lots —
      a quant kept in all of them is a solid part of the goal, one kept in few is a toss-up. <b>Luck check</b>: the chance its edge is real after all the quants you tried
      (the deflated Sharpe ratio — with many quants some look great by chance). <b>Fading</b>: its last 20 and 100 trades against all its earlier ones — a bad patch is
      only the short window, fading is both. <b>Earns in</b>: the market days it makes the most and loses the most on (its index trending up / down / sideways, calm or wild).</Info>
      {custom && <button type="button" className="sm" id="pm-reset" onClick={onReset}>Back to {g ? g.name : "your lots"}</button>}
      <button type="button" className="primary sm" id="pm-save" disabled={busy} onClick={onSave}>Make these my lots</button></div>
    {saved && <p className="up" id="pm-saved">{saved}</p>}
    <div className="tw pm-tw"><table className="t pm-t" id="pm-lots-t"><thead><tr><th>Quant</th><th className="num">Lots</th><th className="num">Market fills <Info>The lots the market's traded
      quantity can fill on a typical trade at your market share per order.</Info></th><th className="num">Share of risk</th><th className="num">Kept in</th><th className="num">Profit at these lots</th>
      <th>Luck check</th><th>Fading</th><th>Earns most · loses most</th></tr></thead>
      <tbody>{rows.map(({ q, i, alone }) => { const [lc, lt] = luck(q.dsr), d = DECAY[q.decay.state] || DECAY.short, over = q.capacity_med != null && lots[i] > q.capacity_med;
        return <tr key={q.id} data-q={q.id} className={lots[i] ? "" : "pm-out"}>
          <td><a href={`/quants/${q.id}`} onClick={e => { e.preventDefault(); go(`/quants/${q.id}`); }}><b>Q{q.id}</b> {q.name}</a><span className="pm-what">{q.what}</span></td>
          <td className="num"><input type="number" min="0" className="pm-try" value={lots[i]} aria-label={`Lots of Q${q.id}`}
            onChange={e => setLots(lots.map((v, k) => (k === i ? Math.max(0, Math.round(+e.target.value || 0)) : v)))}/>
            {Array.isArray(q.lots) && q.lots.length > 0 && lots[i] > 0 && <small className="pm-what">{q.lots.map(l => n0(l * lots[i])).join(" + ")} lots</small>}</td>
          <td className={`num ${over ? "down" : ""}`}>{q.capacity_med == null ? "—" : n0(q.capacity_med)}</td>
          <td className="num">{lots[i] ? pc(100 * x.share[i], 0) : "—"}</td>
          <td className="num">{g && !custom ? `${Math.round(g.kept[i] * nb)} of ${nb}` : "—"}</td>
          <td className={`num ${alone >= 0 ? "up" : "down"}`}>{lots[i] ? rs(alone) : "—"}</td>
          <td><span className={lc}>{lt}</span>{q.dsr != null && <small className="pm-what">{pc(100 * q.dsr, 0)} sure</small>}</td>
          <td><span className={d[0]}>{d[1]}</span>{q.decay.pace != null && <small className="pm-what">recent pace {Math.round(100 * q.decay.pace)} % of before</small>}</td>
          <td><small>{q.best_cell ? <span className="up">{cellTxt(q.best_cell)}</span> : "—"}{q.worst_cell ? <> · <span className="down">{cellTxt(q.worst_cell)}</span></> : ""}</small></td></tr>; })}</tbody></table></div>
  </div>);
}

// ── tested on days it never saw: the goal's method run on the first 70 % only, then the last 30 % ──
function Unseen({ res, g, custom }) {
  const R = res.period, now = res.now.unseen;
  const row = (name, m, id) => <tr key={id} data-u={id}><td><b>{name}</b></td><td className={`num ${m.profit >= 0 ? "up" : "down"}`}>{rs(m.profit)}</td>
    <td className="num down">{rs(-m.dd)}</td><td className="num">{Math.round(m.losing_months)} of {Math.round(m.months)}</td><td className="num">{(+m.sharpe).toFixed(2)}</td></tr>;
  return (<div className="card c-pad" id="pm-unseen">
    <div className="pm-sh"><h4>Tested on days it never saw</h4><Info>The same search run again on the first 70 % of the days only ({fmtD(R.from)} → {fmtD(R.first_to)}); its lots then traded the last 30 %
      ({fmtD(R.unseen_from)} → {fmtD(R.to)}), which it never saw. A goal that only fits the past shows it here. Your own lots on the same days for comparison.</Info></div>
    <div className="tw"><table className="t" id="pm-unseen-t"><thead><tr><th>Lots</th><th className="num">Profit</th><th className="num">Max drawdown</th><th className="num">Losing months</th><th className="num">Sharpe</th></tr></thead>
      <tbody>{g && !custom && row(`${g.name} — chosen without these days`, g.unseen.m, "goal")}{row("Your lots", now, "now")}</tbody></table></div>
  </div>);
}

// ── each quant's trades from its own finished run (the same run the analysis read: a quant keeps its one result) ──
function useQuantTrades(res) {
  const [st, setSt] = useState({ map: null, err: "" });
  const ids = res.quants.map(q => q.id).join(",");
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const qs = await Promise.all(res.quants.map(q => api(`/api/quants/${q.id}`).catch(() => null)));
        const runs = await Promise.all(qs.map(q => (q && q.run_id ? api(`/api/bt/runs/${q.run_id}`).catch(() => null) : null)));
        const map = {};
        res.quants.forEach((q, i) => { const r = runs[i]; if (r && r.status === "done") map[q.id] = { trades: r.trades || [], rid: r.id }; });
        const miss = res.quants.filter(q => !map[q.id]);
        if (live) setSt({ map, err: miss.length ? `Not read: ${miss.map(q => "Q" + q.id).join(", ")} (no finished run) — the charts leave them out.` : "" });
      } catch (e) { if (live) setSt({ map: null, err: e.message }); }
    })();
    return () => { live = false; };
  }, [ids]);
  return st;
}

// each quant's counted trades on the analysis's common days (illiquid out, as on a quant's page; a trade held overnight counts on its exit day)
function buildBook(res, map) {
  const M = res.matrix, di = new Map(M.days.map((d, k) => [d, k])), kept = [];
  res.quants.forEach((q, i) => {
    const L = map[q.id];
    if (!L) return;
    for (const t of L.trades) {
      if (t.illiquid) continue;
      const xd = di.get(t.exit_day || t.day);
      if (xd == null) continue;
      kept.push({ t, i, xd, rid: L.rid, k: `${t.exit_day || t.day} ${t.exit_time || ""} ${i}` });
    }
  });
  kept.sort((a, b) => (a.k > b.k ? 1 : a.k < b.k ? -1 : 0));
  return { kept, quants: res.quants };
}
// the trades at their lots: n lots multiply each trade's profit, peak and low, and its legs' quantities
function scaledTrades(book, sizes) {
  const out = [];
  for (const e of book.kept) {
    const m = Math.max(0, Math.round(+sizes[e.i] || 0));
    if (!m) continue;
    const t = e.t, q = book.quants[e.i], tag = `Q${q.id} ${q.name}`, k = v => (v == null ? v : Math.round(v * m * 100) / 100);
    out.push({ ...t, pnl: k(t.pnl), peak: k(t.peak), low: k(t.low), case: tag, _quant: tag, _case: t.case, _rid: e.rid,
      legs: m === 1 ? t.legs : (t.legs || []).map(l => ({ ...l, pnl: k(l.pnl), peak: k(l.peak), low: k(l.low), qty: (l.qty || 0) * m, lots: (l.lots || 1) * m })) });
  }
  return out;
}

// ── how the quants move together: the engine's (shrunk) correlation, and the share of losing days they share ──
function Matrix({ res }) {
  const [view, setView] = useState("corr");
  const ord = res.order, P = res.matrix.pnl, D = P.length;
  const co = useMemo(() => ord.map(ja => ord.map(jb => {
    let both = 0, any = 0;
    for (let t = 0; t < D; t++) { const a = P[t][ja] < 0, b = P[t][jb] < 0; if (a || b) any++; if (a && b) both++; }
    return any ? both / any : 0;
  })), [res]);
  const M = view === "corr" ? res.corr : co, q = j => res.quants[j];
  const bg = v => v >= 0 ? `color-mix(in srgb, var(--short) ${Math.round(75 * Math.min(1, v))}%, transparent)` : `color-mix(in srgb, var(--c1) ${Math.round(75 * Math.min(1, -v))}%, transparent)`;
  return (<div className="pm-mx-w" id="pm-matrix">
    <div className="pm-sh"><h4>{view === "corr" ? "Correlation" : "Losing on the same day"}</h4>
      <Info>{view === "corr" ? <>How alike two quants' daily profits are, from −1 to 1, shrunk towards 0 where the history is too short to be sure (Ledoit-Wolf). <b>Near 1</b> (red): they
        win and lose together — almost one bigger bet. <b>Near 0</b>: unrelated. <b>Below 0</b> (blue): one tends to win when the other loses. Ordered by group of look-alike quants.</>
        : <>Of the days either quant lost money, the share on which <b>both</b> lost. The worst months come from quants that lose together.</>}</Info>
      <div className="seg sm" id="pm-mx-view">{[["corr", "Correlation"], ["co", "Losing on the same day"]].map(([k, l]) =>
        <button key={k} type="button" className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>)}</div></div>
    <div className="tw pm-mx-tw"><table className="t pm-mx"><thead><tr><th/>{ord.map(j => <th key={j} className="num" title={q(j).name}>Q{q(j).id}</th>)}</tr></thead>
      <tbody>{ord.map((ja, a) => <tr key={ja}><th title={q(ja).name}><b>Q{q(ja).id}</b> <small>{q(ja).name}</small></th>
        {ord.map((jb, b) => <td key={jb} className="num" style={{ background: a === b ? "var(--s2)" : bg(M[a][b]) }}>
          {a === b ? "—" : view === "corr" ? M[a][b].toFixed(2) : `${Math.round(100 * M[a][b])}%`}</td>)}</tr>)}</tbody></table></div>
  </div>);
}
