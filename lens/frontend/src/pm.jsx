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
  // the auto search's Add (step 2): the quants join at their lots, then a new analysis
  const addQuants = async list => {
    const np = [...picks, ...list.filter(a => !picks.some(x => x.id === a.id)).map(a => ({ id: a.id, size: a.lots }))];
    setErr(""); setBusy(true);
    try { await api(`/api/portfolios/${id}`, { method: "POST", json: body(np) }); setPicks(np); await api(`/api/portfolios/${id}/analyse`, { method: "POST", json: {} }); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const [live, setLive] = useState(false);
  if (!isNew && !p) return <p className="muted">{err || "Loading…"}</p>;
  const deps = (p && p.deployments) || [], onLive = deps.filter(d => ["running", "paused", "stopping"].includes(d.status));
  const res = p && p.run && p.run.status === "done" ? p.run.result : null;
  const fresh = res && JSON.stringify(res.quants.map(q => q.id).sort()) === JSON.stringify(picks.map(q => q.id).sort())
    && res.settings.capital === p.settings.capital && res.settings.limit === p.settings.limit;
  return (<div className="pm">
    <div className="pm-head">
      <a href="/pm" onClick={e => { e.preventDefault(); go("/pm"); }} className="muted">← Portfolios</a>
      <h3 id="pm-name">{name}</h3>
      {!isNew && !edit && <button type="button" className="sm" id="pm-edit" onClick={() => setEdit(true)}>Edit quants or settings</button>}
      {!isNew && !edit && <button type="button" className="primary sm" id="pm-again" disabled={busy || running} onClick={() => save(true)}>{running ? "Analysing…" : "Analyse again"}</button>}
      {!isNew && !edit && <button type="button" className="sm" id="pm-golive" disabled={!!onLive.length || !picks.some(x => +x.size > 0)}
        title={onLive.length ? "Already running — see below" : ""} onClick={() => setLive(true)}>Move to live</button>}
    </div>
    {!!deps.length && <div className="card c-pad pm-deps" id="pm-deps"><div className="pm-sh"><h4>Running from this portfolio</h4><Info>The deployments made by
      “Move to live” — one per quant, at its lots. Stop or pause each on the Live page. Lens watches them at each close and writes to your Inbox when a quant
      fades, when it falls past its backtest's worst fall, and when the portfolio uses half (then all) of the drawdown you accept.</Info></div>
      <div className="pm-dep-l">{deps.map(d => <a key={d.id} href={`/live/${d.id}`} data-dep={d.id} className={`pm-dep ${d.status}`} onClick={e => { e.preventDefault(); go(`/live/${d.id}`); }}>
        <b>{d.name}</b><small>{d.mode === "live" ? (d.shadow ? "Shadow" : "Live") : "Paper"} · {d.lot_mult} lots · {d.status}</small></a>)}</div></div>}
    {live && <LiveDialog pid={id} picks={picks} quants={quants} onClose={() => setLive(false)} onDone={async () => { setLive(false); await load(); }}/>}
    {err && <div className="err" id="pm-err">{err}</div>}
    {(edit || isNew) && <Setup quants={quants} name={name} setName={setName} picks={picks} setPicks={setPicks} set_={set_} setSet={setSet} limit={limit}
      busy={busy} onGo={() => save(true)} onCancel={isNew ? null : () => { setEdit(false); load(); }}/>}
    {running && <div className="card c-pad pm-run" id="pm-running"><b>Analysing…</b> <span className="muted">{p.run_message || "waiting for the engine"}</span>
      <div className="pm-prog"><i style={{ width: `${Math.round(100 * (p.run_progress || 0))}%` }}/></div></div>}
    {p && p.run_status === "failed" && <div className="err" id="pm-failed">The analysis stopped: {p.run_message}</div>}
    {res && !running && (res.version === 2
      ? <Report res={res} p={p} stale={!fresh} onSave={saveLots} onAdd={addQuants} busy={busy} key={p.last_run_id}/>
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
function Report({ res, p, stale, onSave, onAdd, busy: pageBusy }) {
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

    <LoseMap res={res} lots={lots} label={label}/>

    {res.auto && <AutoSearch res={res} onAdd={onAdd} busy={pageBusy}/>}

    <Research res={res}/>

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

// ── where the portfolio loses (step 2): by the main index's market days, and the worst months with the quants that lost in them ──
function LoseMap({ res, lots, label }) {
  const M = res.matrix, cells = (res.cells && res.cells.days) || [], D = M.days.length, Q = lots.length;
  const x = useMemo(() => {
    const s = new Float64Array(D), by = {}, mon = new Map();
    for (let t = 0; t < D; t++) {
      let a = 0; const r = M.pnl[t], per = [];
      for (let i = 0; i < Q; i++) { const v = lots[i] ? lots[i] * r[i] : 0; a += v; per.push(v); }
      s[t] = a;
      const k = cells[t];
      if (k) { const o = by[k] || (by[k] = { days: 0, pnl: 0, lose: 0 }); o.days++; o.pnl += a; if (a < 0) o.lose++; }
      const m = M.days[t].slice(0, 7), mo = mon.get(m) || { pnl: 0, q: new Array(Q).fill(0), cells: {} };
      mo.pnl += a; per.forEach((v, i) => { mo.q[i] += v; }); if (k) mo.cells[k] = (mo.cells[k] || 0) + 1; mon.set(m, mo);
    }
    const rows = Object.entries(by).map(([k, o]) => ({ k, ...o, day: o.pnl / o.days })).sort((a, b) => a.day - b.day);
    const losing = [...mon.entries()].filter(([, o]) => o.pnl < 0).sort((a, b) => a[1].pnl - b[1].pnl).slice(0, 8).map(([m, o]) => ({
      m, pnl: o.pnl, who: o.q.map((v, i) => [v, i]).filter(([v]) => v < 0).sort((a, b) => a[0] - b[0]).slice(0, 3),
      cell: Object.entries(o.cells).sort((a, b) => b[1] - a[1])[0]?.[0] }));
    return { rows, losing, months: mon.size, nLose: [...mon.values()].filter(o => o.pnl < 0).length };
  }, [res, lots.join(",")]);
  const idx = res.cells && res.cells.index;
  return (<div className="card c-pad" id="pm-lose">
    <div className="pm-sh"><h4>Where it loses</h4><Info>At {label}: the portfolio's profit by the kind of market day of {idx} (its index rising / falling / sideways — the close
      against its 20-day average and that average's slope — and calm or wild — the day's range against the 60 days before), and the months that ended in a loss with
      the quants that lost most in them. A quant that earns on the weakest kind of day is what fills the losing months — the auto search below looks for it.</Info>
      <span className="muted">{x.nLose} of {x.months} months lost</span></div>
    <div className="pm-two-c">
      <div className="tw"><table className="t" id="pm-lose-cells"><thead><tr><th>{idx} days</th><th className="num">Days</th><th className="num">Profit</th><th className="num">A day</th><th className="num">Losing days</th></tr></thead>
        <tbody>{x.rows.map((r, i) => <tr key={r.k} data-cell={r.k} className={i === 0 && r.day < 0 ? "pm-weak" : ""}>
          <td>{cellTxt(r.k)}{i === 0 ? <small className="pm-what">weakest</small> : null}</td><td className="num">{n0(r.days)}</td>
          <td className={`num ${r.pnl >= 0 ? "up" : "down"}`}>{rs(r.pnl)}</td><td className={`num ${r.day >= 0 ? "up" : "down"}`}>{rs(r.day)}</td>
          <td className="num">{pc(100 * r.lose / r.days, 0)}</td></tr>)}
          {!x.rows.length && <tr><td colSpan={5} className="empty">No daily candles of {idx} for these days.</td></tr>}</tbody></table></div>
      <div className="tw"><table className="t" id="pm-lose-months"><thead><tr><th>Losing month</th><th className="num">Loss</th><th>Lost most</th></tr></thead>
        <tbody>{x.losing.map(r => <tr key={r.m} data-m={r.m}><td>{monTxt(r.m)}{r.cell ? <small className="pm-what">mostly {cellTxt(r.cell)} days</small> : null}</td>
          <td className="num down">{rs(r.pnl)}</td><td><small>{r.who.map(([v, i]) => `Q${res.quants[i].id} ${rs(v)}`).join(" · ")}</small></td></tr>)}
          {!x.losing.length && <tr><td colSpan={3} className="empty up">No losing month at these lots.</td></tr>}</tbody></table></div>
    </div>
  </div>);
}

// ── the global auto search (step 2): the person's other quants that make this portfolio better, each at its best lots ──
function AutoSearch({ res, onAdd, busy }) {
  const a = res.auto, goal = (res.goals.find(g => g.key === a.goal) || {}).name || a.goal, base = a.base;
  const ask = list => window.confirm(`Add ${list.map(x => `Q${x.id} (${x.lots} lots)`).join(", ")} to this portfolio and analyse again?`) && onAdd(list);
  const setIds = a.set ? a.set.add : [];
  return (<div className="card c-pad" id="pm-auto">
    <div className="pm-sh"><h4>Quants that would make it better</h4><Info>Lens read your other {a.scanned} finished quants; {a.eligible} cover most of this portfolio's days, make
      money and are not near-copies of a quant in it. Each was added to the {goal} lots at its own best number of lots (within what the market can fill) and kept only
      when it lifts the {goal} goal — the list shows what it changes. <b>Fills</b>: losing months it turns into profit. The best set adds them one at a time, each checked
      with the ones before.</Info><span className="muted">{a.scanned} quants scanned · on {goal}</span></div>
    {!a.list.length ? <p className="muted" id="pm-auto-none">{a.eligible ? `None of your other quants makes this portfolio better on ${goal}.` : `None of your other ${a.scanned} quants has a finished backtest over most of this portfolio's days (${fmtD(res.period.from)} → ${fmtD(res.period.to)}).`} New quants made by the research below are checked at the next analysis.</p> : <>
      {a.set && setIds.length > 1 && <div className="pm-autoset" id="pm-auto-set"><span>Best together: {setIds.map(x => <b key={x.id}>Q{x.id} × {x.lots}</b>)}</span>
        <span>profit <b className="up">{rs(base.profit)} → {rs(a.set.m.profit)}</b> · drawdown {rs(base.dd)} → {rs(a.set.m.dd)} · losing months {Math.round(base.losing_months)} → {Math.round(a.set.m.losing_months)}</span>
        <button type="button" className="primary sm" id="pm-auto-addset" disabled={busy} onClick={() => ask(setIds)}>Add all {setIds.length}</button></div>}
      <div className="tw"><table className="t pm-t" id="pm-auto-t"><thead><tr><th>Quant</th><th className="num">Lots</th><th className="num">Profit</th><th className="num">Drawdown</th>
        <th className="num">Losing months</th><th className="num">Fills</th><th className="num">Moves with it <Info>Correlation of its daily profit with the portfolio's at these lots: below 0 it tends to win when the portfolio loses.</Info></th><th>Earns most on</th><th/></tr></thead>
        <tbody>{a.list.map(x => <tr key={x.id} data-add={x.id}>
          <td><a href={`/quants/${x.id}`} onClick={e => { e.preventDefault(); go(`/quants/${x.id}`); }}><b>Q{x.id}</b> {x.name}</a><span className="pm-what">{x.what}</span></td>
          <td className="num">{x.lots}{x.capacity_med != null && <small className="pm-what">market {n0(x.capacity_med)}</small>}</td>
          <td className="num up">+{rs(x.gain.profit)}</td><td className={`num ${x.gain.dd <= 0 ? "up" : "down"}`}>{x.gain.dd <= 0 ? "−" : "+"}{rs(Math.abs(x.gain.dd))}</td>
          <td className={`num ${x.gain.losing_months <= 0 ? "up" : "down"}`}>{x.gain.losing_months > 0 ? "+" : ""}{x.gain.losing_months}</td>
          <td className="num">{x.fills}</td><td className="num">{x.corr.toFixed(2)}</td><td><small>{cellTxt(x.best_cell) || "—"}</small></td>
          <td><button type="button" className="sm" data-addq={x.id} disabled={busy} onClick={() => ask([{ id: x.id, lots: x.lots }])}>Add</button></td></tr>)}</tbody></table></div></>}
  </div>);
}

// ── research for the portfolio (step 4): the non-correlated finder, started from one of its quants against the portfolio's quants of the same
// instrument — its result is a new quant that the next analysis's auto search checks ──
function Research({ res }) {
  const [lim, setLim] = useState(null), [start, setStart] = useState(() => (res.quants.find(q => res.quants.some(o => o.id !== q.id && o.index === q.index)) || res.quants[0]).id), [budget, setBudget] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { api("/api/bt/info").then(i => setLim(i.opt_limits || null)).catch(() => setLim(null)); }, []);
  const q0 = res.quants.find(q => q.id === +start) || res.quants[0];
  const refs = res.quants.filter(q => q.id !== q0.id && q.index === q0.index).slice(0, 10);
  const max = lim ? lim.combos : 0, opts = [10000, 50000, 100000, 500000, 1000000].filter(v => v <= max);
  const b = budget || (opts.includes(100000) ? 100000 : opts[opts.length - 1]);
  const go_ = async () => {
    setErr(""); setBusy(true);
    try {
      const r = await api(`/api/quants/${q0.id}/optimise`, { method: "POST", json: { method: "genmut", budget: b, corr_refs: refs.map(q => q.id), corr_target: 0.3 } });
      go(`/quants/${q0.id}/optimise?job=${r.id}`);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="card c-pad" id="pm-research">
    <div className="pm-sh"><h4>Find a quant this portfolio needs</h4><Info>Starts the non-correlated finder (the genetic mutation and optimization in stages) from one of the portfolio's
      quants: it searches for a quant of the same kind (same instrument, same legs) whose daily profit does not move with the portfolio's other quants on that instrument
      (correlation at most 0.3) and that is better in every way than its start. A quant like that is what fills the losing months. When it finishes, run its result as a new
      quant — the next “Analyse again” checks it in “Quants that would make it better”.</Info></div>
    <div className="pm-row" id="pm-res-row">
      <label className="fld inl">Start from <select id="pm-res-start" value={q0.id} onChange={e => setStart(+e.target.value)}>
        {res.quants.map(q => <option key={q.id} value={q.id}>Q{q.id} {q.name}</option>)}</select></label>
      <label className="fld inl">Settings to test <select id="pm-res-budget" value={b || ""} onChange={e => setBudget(+e.target.value)} disabled={!opts.length}>
        {opts.map(v => <option key={v} value={v}>{v.toLocaleString("en-IN")}</option>)}</select></label>
      <button type="button" className="primary sm" id="pm-res-go" disabled={busy || !refs.length || !opts.length} onClick={go_}>Start the finder</button></div>
    <small className="muted" id="pm-res-note">{!refs.length ? `No other quant of ${q0.index} in this portfolio — the finder needs at least one to stay away from.`
      : `Stays away from ${refs.map(q => `Q${q.id}`).join(", ")} (${q0.index}).`}{lim && !opts.length ? " Your search limit is under 10,000 settings — the admin can raise it." : ""}</small>
    {err && <div className="err">{err}</div>}
  </div>);
}

// ── Move to live (step 3): one deployment per quant with lots, at its lots ──
function LiveDialog({ pid, picks, quants, onClose, onDone }) {
  const [acc, setAcc] = useState(null), [mode, setMode] = useState("paper"), [aid, setAid] = useState(""), [shadow, setShadow] = useState(false), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { api("/api/brokers").then(r => { setAcc(r.accounts); if (r.accounts.length) setAid(String(r.accounts[0].id)); }).catch(e => setErr(e.message)); }, []);
  const byId = Object.fromEntries((quants || []).map(x => [x.id, x]));
  const on = picks.filter(x => +x.size > 0), a = (acc || []).find(x => String(x.id) === aid);
  const start = async () => {
    setErr(""); setBusy(true);
    try { await api(`/api/portfolios/${pid}/live`, { method: "POST", json: { mode, account_id: mode === "live" ? +aid : null, shadow: mode === "live" && shadow } }); await onDone(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="modal-bg" onClick={onClose}><div className="modal" role="dialog" aria-label="Move to live" id="pm-live-modal" onClick={e => e.stopPropagation()}>
    <div className="modal-h"><h3>Move this portfolio to live</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
    <div className="c-pad">
      <p className="muted">One deployment per quant at the lots saved with the portfolio (“Make these my lots”). All start together, or none.</p>
      <div className="seg" id="pm-live-mode">{[["paper", "Paper"], ["live", "Live"]].map(([k, l]) => <button key={k} type="button" className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>)}</div>
      {mode === "live" && <div className="pm-live-acc">
        {acc && !acc.length ? <p className="dp-warn">No broker account yet — add one on the Brokers page.</p> :
          <label className="fld inl">Broker account <select id="pm-live-acc" value={aid} onChange={e => setAid(e.target.value)}>
            {(acc || []).map(x => <option key={x.id} value={x.id}>{x.name} {x.client_id}{x.connected ? "" : " · not signed in today"}</option>)}</select></label>}
        <label className="chk" id="pm-live-shadow-l"><input type="checkbox" id="pm-live-shadow" checked={shadow} onChange={e => setShadow(e.target.checked)}/> Shadow — live prices and the broker's checks, no real orders</label>
        {a && !shadow && <p className="dp-warn">Real orders on {a.name} {a.client_id} for every quant below.</p>}</div>}
      <div className="tw"><table className="t" id="pm-live-t"><thead><tr><th>Quant</th><th className="num">Lots</th></tr></thead>
        <tbody>{on.map(x => <tr key={x.id}><td><b>Q{x.id}</b> {byId[x.id] ? byId[x.id].name : ""}</td><td className="num">{x.size}</td></tr>)}</tbody></table></div>
      {err && <div className="err" id="pm-live-err">{err}</div>}
      <div className="pm-foot"><button type="button" onClick={onClose}>Cancel</button>
        <button type="button" className="primary" id="pm-live-go" disabled={busy || !on.length || (mode === "live" && !aid)} onClick={start}>{busy ? "Starting…" : `Start ${on.length} deployments`}</button></div>
    </div></div></div>);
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
