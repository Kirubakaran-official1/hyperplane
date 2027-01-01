// The portfolio manager — portfolio intelligence (owner 2026-12-17: "the current portfolio manager is the worst … the best suggestion by the
// filter first … remove the unwanted AI summaries … start with the capital, drawdown, overall profit stats, the graph, then the drawdown, then the
// basic stats … filters: the lots that bring the best Kelly, the steadiest, the best standard deviation, less drawdown along with the proper
// diversification … the data table like the quant's at the end"). Earlier rounds: 2026-12-02 (the loss of ~₹60 L from oversizing), 12-05, 12-06.
// /pm = saved portfolios · /pm/new · /pm/:id = the setup + the last analysis (engine/pf.py + core/src/pf.rs, bt_runs kind 'portfolio').
import React, { useEffect, useMemo, useState } from "react";
import { api, inrShort as rs, Info } from "./ui.jsx";
import { mktName } from "./builder.jsx";
import { go } from "./app.jsx";
import { EquityChart, DrawdownChart, MonthlyPnl } from "./charts.jsx";
import { Metrics, Trades } from "./results.jsx";
import { summarize, withSlippage } from "./stats.js";
import { CompChart } from "./charts.jsx";
import { copyPortfolio, ImportModal } from "./transfer.jsx";
import { AddQuants } from "./addquants.jsx";
import { startJob } from "./queue.jsx";

const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const n0 = v => v == null ? "—" : Math.round(v).toLocaleString("en-IN");
const pc = (v, d = 1) => `${(+v || 0).toFixed(d)} %`;
const DEF = { capital: 1e7, limitPct: 15, limitRs: null, fill_pct: 10, window: 3, goal: "balanced", slippage_pct: null, share: false };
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
  const [rows, setRows] = useState(null), [err, setErr] = useState(""), [imp, setImp] = useState(false);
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
      <button type="button" className="sm" id="pm-import" title="Paste a portfolio copied in another Lens (Copy portfolio)" onClick={() => setImp(true)}>Import</button>
      <button type="button" className="primary" id="pm-new" onClick={() => go("/pm/new")}>+ New portfolio</button>
    </div>
    {err && <div className="err">{err}</div>}
    {imp && <ImportModal onClose={() => setImp(false)} onDone={load}/>}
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
  const [copied, setCopied] = useState(""), [adding, setAdding] = useState(false);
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
    settings: { capital: +set_.capital, limit: Math.round(limit), fill_pct: set_.fill_pct, window: set_.window, goal: set_.goal || "balanced",
      slippage_pct: set_.slippage_pct === "" || set_.slippage_pct == null ? null : +set_.slippage_pct, share: !!set_.share,
      slippage_q: set_.slippage_q || {}, ...over } });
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
  // owner 2026-12-20: take a quant out of the portfolio (asked first) — saved, then a new analysis; the quant itself stays
  const removeQuant = async q => {
    if (picks.length <= 1) { setErr("A portfolio keeps at least one quant."); return; }
    if (!window.confirm(`Remove Q${q.id} "${q.name}" from this portfolio?\n\nThe portfolio is analysed again without it. The quant itself, its backtests and any live deployment stay as they are.`)) return;
    const np = picks.filter(x => x.id !== q.id);
    setErr(""); setBusy(true);
    try { await api(`/api/portfolios/${id}`, { method: "POST", json: body(np) }); setPicks(np); await api(`/api/portfolios/${id}/analyse`, { method: "POST", json: {} }); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  // the report's own switches (slippage, long and short on one capital): saved, then a new analysis — the engine sizes with them
  const reSettings = async over => {
    setErr(""); setBusy(true);
    try { setSet(s => ({ ...s, ...over })); await api(`/api/portfolios/${id}`, { method: "POST", json: body(picks, over) }); await api(`/api/portfolios/${id}/analyse`, { method: "POST", json: {} }); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  if (!isNew && !p) return <p className="muted">{err || "Loading…"}</p>;
  const res = p && p.run && p.run.status === "done" ? p.run.result : null;
  const fresh = res && JSON.stringify(res.quants.map(q => q.id).sort()) === JSON.stringify(picks.map(q => q.id).sort())
    && res.settings.capital === p.settings.capital && res.settings.limit === p.settings.limit;
  return (<div className="pm">
    <div className="pm-head">
      <a href="/pm" onClick={e => { e.preventDefault(); go("/pm"); }} className="muted">← Portfolios</a>
      <h3 id="pm-name">{name}</h3>
      {!isNew && !edit && <button type="button" className="sm" id="pm-add" disabled={busy || running} onClick={() => setAdding(true)}>+ Add quants</button>}
      {!isNew && !edit && <button type="button" className="sm" id="pm-edit" onClick={() => setEdit(true)}>Edit quants or settings</button>}
      {!isNew && !edit && <button type="button" className="sm" id="pm-copy" title="The portfolio and its quants as text — in the other Lens: Portfolios → Import, paste"
        onClick={async () => { try { const ok = await copyPortfolio(id); setErr(""); setCopied(ok ? "Copied — in the other Lens: Portfolios → Import, paste. Its quants run their backtest there, on its data." : "Copy did not work in this browser"); } catch (e) { setErr(e.message); } }}>Copy portfolio</button>}
      {!isNew && !edit && <button type="button" className="primary sm" id="pm-again" disabled={busy || running} onClick={() => save(true)}>{running ? "Analysing…" : "Analyse again"}</button>}
    </div>
    {adding && <AddQuants title={`Add quants to ${name}`} have={new Set(picks.map(x => x.id))} onClose={() => setAdding(false)} cta="Add"
      note="The portfolio is analysed again with them. A live copy of this portfolio does not change — add quants there under Live → Portfolios."
      onAdd={async list => { if (picks.length + list.length > 60) throw new Error("A portfolio holds 60 quants at most."); setAdding(false); await addQuants(list); }}/>}
    {err && <div className="err" id="pm-err">{err}</div>}
    {copied && <div className="note" id="pm-copied">{copied}</div>}
    {(edit || isNew) && <Setup quants={quants} name={name} setName={setName} picks={picks} setPicks={setPicks} set_={set_} setSet={setSet} limit={limit}
      busy={busy} onGo={() => save(true)} onCancel={isNew ? null : () => { setEdit(false); load(); }}/>}
    {running && <div className="card c-pad pm-run" id="pm-running"><b>Analysing…</b> <span className="muted">{p.run_message || "waiting for the engine"}</span>
      <div className="pm-prog"><i style={{ width: `${Math.round(100 * (p.run_progress || 0))}%` }}/></div></div>}
    {p && p.run_status === "failed" && <div className="err" id="pm-failed">The analysis stopped: {p.run_message}</div>}
    {res && !running && (res.version === 2
      ? <Report res={res} p={p} stale={!fresh} onSave={saveLots} onAdd={addQuants} onRemove={removeQuant} onSettings={reSettings} busy={busy} quants={quants} onReload={load}
          key={p.last_run_id}/>
      : <div className="card c-pad" id="pm-old">This analysis was made by the older engine — press <b>Analyse again</b> for the new one.</div>)}
  </div>);
}

// ── the setup ──
function Setup({ quants, name, setName, picks, setPicks, set_, setSet, limit, busy, onGo, onCancel }) {
  const [q, setQ] = useState(""), [mkt, setMkt] = useState("all");
  const ok = (quants || []).filter(x => x.status === "done");
  const Q = q.trim().toLowerCase();
  const list = ok.filter(x => (mkt === "all" || mktName(x) === mkt) && (!Q || `q${x.id} ${x.name} ${x.idx} ${x.folder || ""}`.toLowerCase().includes(Q)));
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
          <div className="pm-seg">{[["all", "All"], ["nse", "NSE"], ["mcx", "Commodity"], ["delta", "Delta"]].map(([k, l]) => <button key={k} type="button" className={mkt === k ? "on" : ""} onClick={() => setMkt(k)}>{l}</button>)}</div>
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
        <div className="pm-row"><div className="pm-seg">{[5, 10, 15, 20, 25].map(v => <button key={v} type="button" className={set_.limitRs == null && set_.limitPct === v ? "on" : ""}
          onClick={() => setSet({ ...set_, limitPct: v, limitRs: null })}>{v} %</button>)}</div>
          <span className="muted">=</span><input id="pm-limit" inputMode="numeric" className="pm-lim" value={Math.round(limit).toLocaleString("en-IN")}
            onChange={e => setSet({ ...set_, limitRs: +e.target.value.replace(/\D/g, "") || 0 })}/></div>
        <div className="pm-sub">Slippage and capital <Info><b>Slippage</b>: every fill moved by this % (a buy higher, a sell lower, at entry and exit) — empty =
          each backtest's own. <b>Long and short share the capital</b>: one side at a time — a quant does not enter while a quant of the other side is in a trade, so the
          same money serves both (the trades this leaves out leave the profit too).</Info></div>
        <div className="pm-row"><label className="fld inl">Slippage <input id="pm-slip" className="pm-lim" inputMode="decimal" placeholder="as backtested" value={set_.slippage_pct ?? ""}
          onChange={e => setSet({ ...set_, slippage_pct: e.target.value.replace(/[^\d.]/g, "") })}/> %</label>
          <label className="pm-sw" id="pm-share-l"><input type="checkbox" id="pm-share" checked={!!set_.share} onChange={e => setSet({ ...set_, share: e.target.checked })}/> <span>Long and short share the capital</span></label></div>
        <details className="pm-adv-set" id="pm-adv-set"><summary>Advanced — how big one order may be</summary>
          <p className="muted">Lens never lets a quant trade more lots than the market really traded at its entries and exits, so the backtest's fills stay believable. This sets
            how much of that traded quantity one order may take: <b>10 % over 3 minutes</b> (the usual) is right for most; 5 % / 1 min = smaller, safer lots; 20 % / 5 min =
            bigger lots, worse fills. It only matters once your lots are large.</p>
          <div className="pm-row"><div className="pm-seg" id="pm-fill">{[5, 10, 20].map(v => <button key={v} type="button" className={set_.fill_pct === v ? "on" : ""} onClick={() => setSet({ ...set_, fill_pct: v })}>{v} %</button>)}</div>
            <span className="muted">over</span><div className="pm-seg" id="pm-win">{[1, 3, 5].map(v => <button key={v} type="button" className={set_.window === v ? "on" : ""} onClick={() => setSet({ ...set_, window: v })}>{v} min</button>)}</div></div>
        </details>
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
function numbersOf(res, lots, risk, Pm = null, shareOn = null) {
  const M = { ...res.matrix, pnl: Pm || res.matrix.pnl }, D = M.days.length, Q = lots.length, sh = { ...(res.share || {}), ...(shareOn == null ? {} : { on: shareOn }) }, side = sh.sides || [];
  const s = new Float64Array(D);
  let money = 0;
  for (let t = 0; t < D; t++) {
    let a = 0, L = 0, S = 0, B = 0; const r = M.pnl[t], k = M.money[t];
    for (let i = 0; i < Q; i++) if (lots[i]) { a += lots[i] * r[i]; const v = lots[i] * k[i]; if (side[i] === 1) L += v; else if (side[i] === -1) S += v; else B += v; }
    const c = sh.on ? Math.max(L, S) + B : L + S + B;          // long and short on one capital: the larger side (engine/pf.py evaluate)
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
function Report({ res, p, stale, onSave, onAdd, onRemove, onSettings, busy: pageBusy, quants, onReload }) {
  const S = res.settings, cap = S.capital, lim = S.limit, Q = res.quants.length;
  const hasFree = !!res.goals_free;
  const [free, setFree] = useState(false);
  const goals = free && hasFree ? res.goals_free : res.goals;
  const [gk, setGk] = useState((p.settings && p.settings.goal) || "balanced");
  const [custom, setCustom] = useState(null), [saved, setSaved] = useState(""), [busy, setBusy] = useState(false);
  const g = gk === "now" ? null : goals.find(x => x.key === gk) || goals[0];
  // "Your lots" = the sizes saved on the portfolio (Save as my lots), even before the next analysis (owner 2026-12-20: they vanished on reload)
  const mine = res.quants.map((q, i) => { const s = ((p && p.quants) || []).find(x => x.id === q.id); return s && s.size != null ? +s.size : res.now.lots[i]; });
  const lots = custom || (g ? g.lots : mine);
  const lotsKey = lots.join(",");
  const risk = useRisk(res);
  const loaded = useQuantTrades(res);
  // the settings on the page (owner 2026-12-17: "slippage and the shared capital re-search every time — is it needed?"): changed here, every
  // number and chart follows at once in the browser (the same rules as the engine); finding the best lots again for them is one button
  const cfg0 = { slip: res.slippage_pct == null ? "" : String(res.slippage_pct), slipQ: Object.fromEntries(Object.entries(res.slippage_q || {}).map(([k, v]) => [k, String(v)])),
    share: !!(res.share && res.share.on) };
  const [cfg, setCfg] = useState(cfg0), [live, setLive] = useState(false);
  const cfgKey = JSON.stringify(cfg), changed = cfgKey !== JSON.stringify(cfg0);
  const book = useMemo(() => (loaded.map ? buildBook(res, loaded.map, cfg) : null), [loaded.map, cfgKey]);
  const Pm = useMemo(() => {                                       // the day × quant profit at these settings (the engine's matrix when unchanged)
    if (!changed || !book) return null;
    const D = res.matrix.days.length, Q = res.quants.length, M = Array.from({ length: D }, () => new Float64Array(Q));
    for (const e of book.kept) M[e.xd][e.i] += e.t.pnl;
    return M;
  }, [book, changed]);
  const resP = useMemo(() => (Pm ? { ...res, matrix: { ...res.matrix, pnl: Pm } } : res), [Pm]);
  const x = useMemo(() => numbersOf(res, lots, risk, Pm, cfg.share), [res, lotsKey, risk, Pm, cfg.share]);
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
        <span className="muted pm-eng">{n0(res.engine.evaluations)} combinations · {res.engine.seconds} s</span>
        <button type="button" className="primary sm" id="pm-deploy" disabled={!lots.some(v => v > 0)} title="Each deploy is its own live portfolio (Live → Portfolios) — deploy as many times as you like"
          onClick={() => setLive(true)}>Deploy · Paper or Live</button></div>
      <div className="pm-opts" id="pm-opts">
        <label className="pm-opt">Slippage <Info>Every fill moved by this % — a buy fills higher, a sell lower, at entry and at exit (the quant page's rule). It <b>replaces</b> each
          backtest's own slippage, it is never added on top: 1 % here is 1 %, whatever the backtest used. Empty = each backtest's own. A quant can have its own in the lots
          table. The numbers and charts follow at once.</Info><input id="pm-r-slip" inputMode="decimal" placeholder="as backtested" value={cfg.slip}
          onChange={e => setCfg({ ...cfg, slip: e.target.value.replace(/[^\d.]/g, "") })}/><span>%</span></label>
        <label className="pm-sw" id="pm-r-share"><input type="checkbox" checked={cfg.share} onChange={e => setCfg({ ...cfg, share: e.target.checked })}/><span>Long and short share the capital</span>
          <Info>One side at a time: a quant does not enter while a quant of the other side (CE bought / PE sold vs PE bought / CE sold) is in a trade — first come, first
          served, minute by minute — so the same money serves both sides; the money in trades counts only the larger side. The trades it leaves out leave the profit too.
          The numbers follow at once.</Info></label>
        {res.share && <span className="muted pm-sides" id="pm-share-say">{res.share.sides.filter(v => v > 0).length} long · {res.share.sides.filter(v => v < 0).length} short
          {res.share.sides.some(v => v === 0) ? ` · ${res.share.sides.filter(v => v === 0).length} both ways` : ""}</span>}
      </div>
      {changed && <div className="pm-preview" id="pm-preview"><span>These numbers are your lots at the new settings, worked out here. The best lots were searched at
        {res.slippage_pct == null ? " each backtest's slippage" : ` ${res.slippage_pct} % slippage`}{res.share && res.share.on ? ", long and short on one capital" : ""}.</span>
        <button type="button" className="lnk" onClick={() => setCfg(cfg0)}>Undo</button>
        <button type="button" className="primary sm" id="pm-research-lots" disabled={pageBusy} onClick={() => onSettings({ slippage_pct: cfg.slip === "" ? null : +cfg.slip, share: cfg.share,
          slippage_q: Object.fromEntries(Object.entries(cfg.slipQ).filter(([, v]) => v !== "").map(([k, v]) => [k, +v])) })}>Find the best lots for these settings</button></div>}
      <div className="pm-goals" id="pm-goals">
        {chip("now", "Your lots", res.now.m, "The lots you trade today (set in “Edit quants or settings”).")}
        {goals.map(gg => chip(gg.key, gg.name, gg.m, gg.info))}
      </div>
      {g && !custom && <p className="pm-say" id="pm-limited">{g.name}: the lots stop at <b>{LIMITED[g.limited_by] || g.limited_by}</b>.
        {g.limited_by === "market" && " More money here needs more quants or other markets — your capital is not the limit."}</p>}
    </div>

    {!!(res.advice && res.advice.length) && <Advice res={res} onGoal={k => { pick(k); document.getElementById("pm-head")?.scrollIntoView({ behavior: "smooth", block: "start" }); }}
      onAdd={onAdd} busy={pageBusy}/>}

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

    <LotsTable p={p} onReload={onReload} onRemove={onRemove} res={resP} g={g} cfg={cfg} setCfg={setCfg} lots={lots} setLots={v => { setCustom(v); setSaved(""); }} custom={!!custom} x={x} onReset={() => setCustom(null)}
      onLive={() => setLive(true)} saved={saved} busy={busy} onSave={async () => {
        setBusy(true);
        try { if (await onSave(Object.fromEntries(res.quants.map((q, i) => [q.id, lots[i]])), custom || !g ? "now" : g.key)) setSaved(`Saved: these are now your lots${g && !custom ? ` · ${g.name} opens first` : ""}.`); }
        finally { setBusy(false); } }}/>

    {live && <LiveDialog pid={p.id} lots={lots} label={label} res={res} hasMine={!!(p.settings && p.settings.compound_rules)} onClose={() => setLive(false)} onDone={lid => { setLive(false); go(lid ? `/live/portfolios/${lid}` : "/live/portfolios"); }}/>}

    <LoseMap res={resP} lots={lots} label={label}/>

    {(res.compound || res.scale) && <CardGuard id="pm-grow"><Grow res={res} pid={p.id} lots={lots} onSaved={onReload}/></CardGuard>}



    {res.auto && <AutoSearch res={res} onAdd={onAdd} busy={pageBusy}/>}
    <CardGuard id="pm-deep"><DeepResearch pid={p.id}/></CardGuard>

    <Research res={res} pid={p.id} lots={lots} label={label} quants={quants}/>

    <Unseen res={res} g={g} custom={!!custom}/>

    <details className="card c-pad" id="pm-corr"><summary><b>How the quants move together</b> <span className="muted">· {res.eff_bets} independent bets among {Q} quants</span></summary>
      <Matrix res={res}/></details>

    {combined && <Trades trades={combined} full={new Map()} name={p.name} showCase="quant"/>}
  </div>);
}

// ── each quant: its lots (editable), what it brings, and what Lens knows about it ──
// the bad 3 months of a day series (1 in 100 of 1,000 made-up 3-month stretches, blocks of 10 real days) — a fixed seed, so the page is steady
function bad3m(s) {
  const D = s.length; if (D < 20) return 0;
  let seed = 20261218; const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const falls = [];
  for (let k = 0; k < 1000; k++) {
    let cum = 0, peak = 0, dd = 0, n = 0;
    while (n < 63) { const st = Math.floor(rnd() * (D - 10)); for (let j = 0; j < 10 && n < 63; j++, n++) { cum += s[st + j]; if (cum > peak) peak = cum; if (peak - cum > dd) dd = peak - cum; } }
    falls.push(dd);
  }
  falls.sort((a, b) => a - b);
  return falls[Math.floor(0.99 * (falls.length - 1))];
}

function LotsTable({ res, g, lots, setLots, custom, x, onReset, onSave, saved, busy, onLive, cfg, setCfg, onRemove, p: pf, onReload }) {
  const P = res.matrix.pnl, Mn = res.matrix.money, nb = res.engine.histories ? (res.engine.histories - 2) / 2 : 0, capital = res.settings.capital;
  const [buf, setBuf] = useState("10");
  // owner 2026-12-22: "an option to bring the manual amount per lot (it includes the drawdown) — just multiply by the lots; keep the auto amount as the default"
  const st0 = (pf && pf.settings) || {};
  const [mm, setMm] = useState(st0.money_mode === "mine" ? "mine" : "auto");
  const [amt, setAmt] = useState(() => Object.fromEntries(Object.entries(st0.per_lot || {}).map(([k, v]) => [k, String(v)])));
  const [ms, setMs] = useState({ busy: false, msg: "", err: "" });
  const rows = res.quants.map((q, i) => {
    let p = 0, cum = 0, peak = 0, dd = 0, mon = 0, c1 = 0, pk1 = 0, dd1 = 0, m1 = 0;
    for (let t = 0; t < P.length; t++) { const v = P[t][i] * lots[i]; p += v; cum += v; if (cum > peak) peak = cum; if (peak - cum > dd) dd = peak - cum; mon = Math.max(mon, (Mn[t][i] || 0) * lots[i]);
      c1 += P[t][i]; if (c1 > pk1) pk1 = c1; if (pk1 - c1 > dd1) dd1 = pk1 - c1; m1 = Math.max(m1, Mn[t][i] || 0); }
    const auto1 = m1 + dd1, own = +(amt[q.id] || 0);                 // the automatic money for 1 lot = engine/pfcomp.auto_per_lot
    return { q, i, alone: p, dd, money: mon, auto1, per: own > 0 ? own : auto1, own: own > 0 };
  });
  const mineTot = rows.reduce((a, r) => a + (lots[r.i] ? r.per * lots[r.i] : 0), 0);
  const changed = mm !== (st0.money_mode === "mine" ? "mine" : "auto") || JSON.stringify(Object.fromEntries(Object.entries(amt).filter(([, v]) => +v > 0).map(([k, v]) => [k, +v])))
    !== JSON.stringify(Object.fromEntries(Object.entries(st0.per_lot || {}).map(([k, v]) => [k, +v])));
  const saveMoney = async () => {
    setMs({ busy: true, msg: "", err: "" });
    try {
      await api(`/api/portfolios/${pf.id}/money`, { method: "POST", json: { mode: mm, per_lot: Object.fromEntries(Object.entries(amt).filter(([, v]) => +v > 0).map(([k, v]) => [k, +v])) } });
      if (lots.some(v => v > 0)) await api(`/api/portfolios/${pf.id}/compound/lots`, { method: "POST", json: { lots: Object.fromEntries(res.quants.map((q, i) => [q.id, lots[i] || 0])) } });
      setMs({ busy: false, msg: mm === "mine" ? "Saved — compounding now uses your money per lot." : "Saved — back to the automatic money.", err: "" });
      onReload && onReload();
    } catch (e) { setMs({ busy: false, msg: "", err: e.message }); }
  };
  const need = useMemo(() => {
    const s = P.map(r => r.reduce((a, v, i) => a + v * (lots[i] || 0), 0));
    const b3 = bad3m(s), ddm = Math.max(x.dd, b3), bf = x.money * (+buf || 0) / 100, tot = x.money + ddm + bf;
    const alone = rows.reduce((a, r) => a + (lots[r.i] ? r.money : 0), 0);
    return { b3, ddm, bf, tot, alone, free: capital - tot };
  }, [P, lots.join(","), x.money, x.dd, buf]);
  return (<div className="card c-pad" id="pm-lots">
    <div className="pm-sh"><h4>Lots by quant</h4><Info>Change any number and every figure above follows at once. <b>Kept in</b>: in how many of the {nb} made-up histories this quant got lots —
      a quant kept in all of them is a solid part of the goal, one kept in few is a toss-up. <b>Luck check</b>: the chance its edge is real after all the quants you tried
      (the deflated Sharpe ratio — with many quants some look great by chance). <b>Fading</b>: its last 20 and 100 trades against all its earlier ones — a bad patch is
      only the short window, fading is both. <b>Earns in</b>: the market days it makes the most and loses the most on (its index trending up / down / sideways, calm or wild).</Info>
      <span className="pm-acts">{custom && <button type="button" className="lnk" id="pm-reset" onClick={onReset}>Back to {g ? g.name : "your lots"}</button>}
      <button type="button" className="sm" id="pm-save" disabled={busy} onClick={onSave}>Save as my lots</button>
      <button type="button" className="primary sm" id="pm-golive" disabled={!lots.some(v => v > 0)}
        onClick={onLive}>Deploy these lots</button></span></div>
    {saved && <p className="up" id="pm-saved">{saved}</p>}
    {pf && <div className="pm-money" id="pm-money"><span className="pm-lab">Money per lot</span>
      <div className="pm-seg sm" id="pm-money-mode" role="radiogroup">{[["auto", "Automatic"], ["mine", "My amount per lot"]].map(([k, l]) =>
        <button key={k} type="button" role="radio" aria-checked={mm === k} className={mm === k ? "on" : ""} data-mm={k} onClick={() => setMm(k)}>{l}</button>)}</div>
      <Info>Automatic: Lens works out the money from the backtest (in trades + drawdown money + buffer, below). My amount per lot: type the money you keep for 1 lot of each
        quant, drawdown included — Lens just multiplies it by the lots. An empty box uses the automatic amount for 1 lot (its busiest day's money + its own worst fall). Saved on
        the portfolio; Profit-funded and every compounding then grow only when the profit pays for your amount.</Info>
      {(changed || ms.busy) && <button type="button" className="primary sm" id="pm-money-save" disabled={ms.busy} onClick={saveMoney}>{ms.busy ? "Saving…" : "Save"}</button>}
      {ms.msg && <small className="up" id="pm-money-msg">{ms.msg}</small>}{ms.err && <small className="err">{ms.err}</small>}</div>}
    <div className="tw pm-tw"><table className="t pm-t" id="pm-lots-t"><thead><tr><th>Quant</th><th className="num">Lots</th>
      <th className="num">{mm === "mine" ? <>Your money per lot <Info>For 1 lot, drawdown included. × the lots = this quant's money. Empty = the automatic amount (its busiest day's
        money + its own worst fall, at 1 lot).</Info></> : <>Money · worst fall <Info>This quant alone at these lots: the premium and margin of its trades on its busiest day, and under it the deepest fall of its own
        profit curve in the history.</Info></>}</th>
      <th className="num">Slippage <Info>This quant's own slippage %; empty = the portfolio's ({cfg.slip === "" ? "each backtest's own" : `${cfg.slip} %`}). Its backtest's own is under it.
        It replaces, never adds.</Info></th><th className="num">Share of risk</th><th className="num">Profit at these lots</th>
      <th>What Lens knows <Info><b>Kept in</b>: in how many of the made-up histories it got lots. <b>Luck check</b>: the chance its edge is real after all the quants you tried.
        <b>Fading</b>: its last 20 / 100 trades against its earlier ones. <b>Earns most · loses most</b>: the market days (its index rising / falling / sideways, calm or wild).</Info></th></tr></thead>
      <tbody>{rows.map(({ q, i, alone, dd, money, auto1, per }) => { const [lc, lt] = luck(q.dsr), d = DECAY[q.decay.state] || DECAY.short, over = q.capacity_med != null && lots[i] > q.capacity_med;
        return <tr key={q.id} data-q={q.id} className={lots[i] ? "" : "pm-out"}>
          <td><a href={`/quants/${q.id}`} onClick={e => { e.preventDefault(); go(`/quants/${q.id}`); }}><b>Q{q.id}</b> {q.name}</a><span className="pm-what">{q.what}</span>
            {onRemove && res.quants.length > 1 && <button type="button" className="sm pm-rm" style={{ marginTop: 6 }} data-rm={q.id} disabled={busy} title="Take this quant out of the portfolio (asked first)" onClick={() => onRemove(q)}>Remove from portfolio</button>}</td>
          <td className="num"><input type="number" min="0" className="pm-try" value={lots[i]} aria-label={`Lots of Q${q.id}`}
            onChange={e => setLots(lots.map((v, k) => (k === i ? Math.max(0, Math.round(+e.target.value || 0)) : v)))}/>
            <small className={`pm-what ${over ? "down" : ""}`}>{Array.isArray(q.lots) && q.lots.length && lots[i] > 0 ? `${q.lots.map(l => n0(l * lots[i])).join(" + ")} lots` : ""}
              {q.capacity_med != null ? `${lots[i] > 0 ? " · " : ""}market ${n0(q.capacity_med)}` : ""}</small></td>
          <td className="num">{mm === "mine" ? <><input className="pm-slipq pm-perlot" inputMode="decimal" aria-label={`Money per lot of Q${q.id}`} data-perlot={q.id} value={amt[q.id] ?? ""}
              placeholder={String(Math.round(auto1))} onChange={e => setAmt({ ...amt, [q.id]: e.target.value.replace(/[^\d.]/g, "") })}/>
              <small className="pm-what">{lots[i] ? `× ${lots[i]} = ${rs(per * lots[i])}` : "not in the portfolio"}</small></>
            : lots[i] ? <>{rs(money)}<small className="pm-what down">fall {rs(dd)}</small></> : "—"}</td>
          <td className="num"><input className="pm-slipq" inputMode="decimal" aria-label={`Slippage of Q${q.id}`} data-slipq={q.id} value={cfg.slipQ[q.id] ?? ""}
            placeholder={cfg.slip === "" ? String((res.s0 || [])[i] ?? "") : cfg.slip} onChange={e => setCfg({ ...cfg, slipQ: { ...cfg.slipQ, [q.id]: e.target.value.replace(/[^\d.]/g, "") } })}/>
            <small className="pm-what">backtest {(res.s0 || [])[i] ?? 0} %</small></td>
          <td className="num">{lots[i] ? pc(100 * x.share[i], 0) : "—"}{g && !custom ? <small className="pm-what">kept in {Math.round(g.kept[i] * nb)} of {nb}</small> : null}</td>
          <td className={`num ${alone >= 0 ? "up" : "down"}`}>{lots[i] ? rs(alone) : "—"}</td>
          <td className="pm-know"><span className={lc}>{lt}{q.dsr != null ? ` · ${pc(100 * q.dsr, 0)}` : ""}</span>
            <span className={d[0]}>{d[1]}{q.decay.pace != null ? ` · pace ${Math.round(100 * q.decay.pace)} %` : ""}</span>
            {(q.best_cell || q.worst_cell) && <small>{q.best_cell ? <span className="up">{cellTxt(q.best_cell)}</span> : null}{q.worst_cell ? <> · <span className="down">{cellTxt(q.worst_cell)}</span></> : ""}</small>}</td></tr>; })}</tbody></table></div>
    {mm === "mine" ? <div className="pm-need" id="pm-need">
      <div><span>Your money per lot × lots <Info>Each quant: your amount for 1 lot (drawdown included) × its lots, added up. Nothing is added on top.</Info></span>
        <small>{rows.filter(r => lots[r.i]).map(r => `Q${r.q.id} ${rs(r.per)} × ${lots[r.i]}`).join(" · ")}</small></div>
      <span className="pm-op">=</span>
      <div className={capital - mineTot >= 0 ? "ok" : "no"}><span>Money you need</span><b>{rs(mineTot)}</b>
        <small>{capital - mineTot >= 0 ? `${rs(capital - mineTot)} of your ${rs(capital)} stays free` : `${rs(mineTot - capital)} more than your ${rs(capital)}`}</small></div>
    </div> : <div className="pm-need" id="pm-need">
      <div><span>In trades <Info>All the quants together on their busiest day — {cfg.share ? "long and short sharing one capital (the larger side)" : "every quant's money added up"}.
        Each quant alone adds up to {rs(need.alone)}; together they never needed more than this.</Info></span><b>{rs(x.money)}</b></div>
      <span className="pm-op">+</span>
      <div><span>Drawdown money <Info>Kept aside so a bad stretch never forces you to stop: the bigger of the worst fall that happened at these lots ({rs(x.dd)}) and a bad 3 months
        (1 in 100 of 1,000 made-up 3-month stretches built from the real days: {rs(need.b3)}).</Info></span><b>{rs(need.ddm)}</b></div>
      <span className="pm-op">+</span>
      <div><span>Buffer <Info>Extra for what the backtest can not see: margin that rises on a volatile day, a fill worse than expected, money held by the broker. A share of the
        money in trades.</Info></span><b>{rs(need.bf)}</b><label className="pm-buf"><input id="pm-buf" inputMode="decimal" value={buf} onChange={e => setBuf(e.target.value.replace(/[^\d.]/g, ""))}/> % of in trades</label></div>
      <span className="pm-op">=</span>
      <div className={need.free >= 0 ? "ok" : "no"}><span>Money you need</span><b>{rs(need.tot)}</b>
        <small>{need.free >= 0 ? `${rs(need.free)} of your ${rs(capital)} stays free` : `${rs(-need.free)} more than your ${rs(capital)}`}</small></div>
    </div>}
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
// ── the deep portfolio research (owner 2026-12-18: "the deepest way to bring the best portfolio … different combinations, even to 1 crore …
// with steady diversification"): engine/pfdeep.py — WHICH of all your finished quants and their lots, on the Rust engine, with its proof against
// your portfolio (and on the days it never saw, against your quants chosen the same way); "Make it a new portfolio" keeps yours as it is ──
const DEEP_SAY = { balanced: "Profit for each rupee of fall, a steady curve, few losing months and the risk spread — the analysis's Balanced.",
  steady: "The curve closest to a straight line going up, with the risk spread.", diverse: "The risk spread the widest (diversification ratio).",
  kelly: "The most edge for each rupee risked, with the risk spread.", months: "The fewest losing months, with the risk spread." };
function DeepResearch({ pid }) {
  const [list, setList] = useState(null), [cur, setCur] = useState(null), [aim, setAim] = useState("balanced"), [depth, setDepth] = useState(1000000), [hold, setHold] = useState(15);
  const DEPTHS = [[500000, "5 lakh"], [1000000, "10 lakh"], [2000000, "20 lakh"], [3000000, "30 lakh"], [5000000, "50 lakh"], [10000000, "1 crore"]];
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const load = () => api(`/api/portfolios/${pid}/deep`).then(r => { setList(r); return r; });
  const open_ = async rid => { try { setCur(await api(`/api/portfolios/${pid}/deep/${rid}`)); } catch (e) { setErr(e.message); } };
  useEffect(() => { load().then(r => { const d = r.items.find(x => x.status === "done"); if (d) open_(d.id); }).catch(e => setErr(e.message)); }, []);
  const running = list && list.items.find(x => ["queued", "running"].includes(x.status));
  useEffect(() => { if (!running) return; const t = setInterval(() => load().then(r => { const x = r.items.find(i => i.id === running.id); if (x && x.status === "done") open_(x.id); }).catch(() => {}), 2000);
    return () => clearInterval(t); }, [running && running.id]);
  const start = async () => { setErr(""); setBusy(true);
    try { await api(`/api/portfolios/${pid}/deep`, { method: "POST", json: { aim, budget: depth, max_quants: hold } }); await load(); } catch (e) { setErr(e.message); } finally { setBusy(false); } };
  const stop = async () => { try { await api(`/api/bt/runs/${running.id}`, { method: "POST", json: { action: "cancel" } }); await load(); } catch (e) { setErr(e.message); } };
  const adopt = async () => { if (!window.confirm("Make a NEW portfolio of these quants at these lots? Yours stays as it is.")) return; setBusy(true);
    try { const r = await api(`/api/portfolios/${pid}/deep/${cur.id}/adopt`, { method: "POST", json: {} }); go(`/pm/${r.id}`); } catch (e) { setErr(e.message); } finally { setBusy(false); } };
  if (!list) return err ? <div className="card c-pad" id="pm-deep"><div className="err">{err}</div></div> : null;
  const R = cur && cur.result, cur_item = cur && list.items.find(x => x.id === cur.id);
  const row = (k, lab, f = v => n0(v)) => R && <tr key={k}><td>{lab}</td><td className="num"><b>{f(R.m[k])}</b></td><td className="num">{f(R.now[k])}</td></tr>;
  return (<div className="card c-pad" id="pm-deep">
    <div className="pm-sh"><h4>Find the best portfolio — deep research</h4><Info>Which of ALL your finished quants, and their lots, make the best portfolio for the aim — searched on the Rust engine
      (up to 1 crore portfolios) with your drawdown limit, capital, the market's fill, no quant above a quarter of the risk and look-alike groups capped. Candidates: your other quants
      that cover most of these days, earned in each third of the first 70 % of them and are not a variant of a better one (they move together ≥ 0.85). It chooses on made-up
      histories and the first 70 %; the proof tests it against your portfolio, and on the last 30 % against your own quants chosen the same way.</Info></div>
    <div className="pm-ctl">
      <div className="pm-field"><span className="pm-lab">Aim <Info>{DEEP_SAY[aim]}</Info></span>
        <div className="pm-choices wide" id="pm-deep-aim" role="radiogroup">{[["balanced", "Steady and spread", "profit per fall, few losing months"], ["steady", "Steadiest", "the straightest curve up"],
          ["diverse", "Most diversified", "the risk spread the widest"], ["kelly", "Best Kelly", "the most edge per rupee risked"], ["months", "Fewest losing months", "with the risk spread"]].map(([k, l, sub]) =>
          <button key={k} type="button" role="radio" aria-checked={aim === k} className={`pm-choice ${aim === k ? "on" : ""}`} data-aim={k} onClick={() => setAim(k)}>{l}<small>{sub}</small></button>)}</div></div>
      <div className="pm-field"><span className="pm-lab">Depth <Info>How many portfolios it tests in all — the time is this machine's own pace.</Info></span>
        <div className="pm-choices" id="pm-deep-depth" role="radiogroup">{DEPTHS.map(([v, l]) => <button key={v} type="button" role="radio" aria-checked={depth === v}
          className={`pm-choice ${depth === v ? "on" : ""}`} data-depth={v} onClick={() => setDepth(v)}>{l}<small>{list.rate ? `about ${mins(v / list.rate * 1.2)}` : `${n0(v)} portfolios`}</small></button>)}</div></div>
      <div className="pm-ctl-go"><label className="pm-opt">At most <select id="pm-deep-hold" value={hold} onChange={e => setHold(+e.target.value)}>{[8, 12, 15, 20, 30].map(v => <option key={v} value={v}>{v} quants</option>)}</select></label>
        {running ? <button type="button" className="sm" id="pm-deep-stop" onClick={stop}>Stop</button>
          : <button type="button" className="primary sm" id="pm-deep-go" disabled={busy} onClick={start}>Find the best portfolio</button>}</div>
    </div>
    {running && <div className="pm-rprog" id="pm-deep-prog"><div className="pm-prog"><i style={{ width: `${Math.round(100 * (running.progress || 0))}%` }}/></div><small className="muted">{running.message || "Waiting for the engine…"}</small></div>}
    {err && <div className="err" id="pm-deep-err">{err}</div>}
    {list.items.length > 0 && <div className="pm-row"><label className="pm-opt">Research <select id="pm-deep-list" value={cur ? cur.id : ""} onChange={e => e.target.value && open_(+e.target.value)}>
      {list.items.map(x => <option key={x.id} value={x.id} disabled={x.status !== "done"}>{new Date(x.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })} · {x.aim} ·
        {" "}{x.status === "done" ? `${x.seconds} s` : x.status}{x.stale ? " · the portfolio changed since" : ""}</option>)}</select></label>
      {cur && !running && <button type="button" className="lnk danger" id="pm-deep-del" onClick={async () => { if (!window.confirm("Delete this deep research?")) return;
        try { await api(`/api/bt/runs/${cur.id}`, { method: "POST", json: { action: "delete" } }); setCur(null); await load(); } catch (e) { setErr(e.message); } }}>Delete this research</button>}</div>}
    {R && <div id="pm-deep-out">
      {cur_item && cur_item.stale && <p className="pm-say warn">Your portfolio (its quants, sizes or money) changed since this research — run it again.</p>}
      <p className="pm-say" id="pm-deep-verdict"><b>{R.verdict}</b></p>
      <small className="muted">{n0(R.evaluations)} portfolios in {mins(R.seconds)} on the {R.engine === "rust" ? "Rust" : "Python"} engine · {R.searched} quants searched ({R.candidates} of your other
        quants cover the period; {R.dropped.not_steady || 0} not steady, {R.dropped.copy} variants of a better one, {R.dropped.no_profit} without profit left out) · days {R.days[0]} → {R.days[1]}</small>
      <div className="pm-two-c">
        <Proof row={{ key: "deep", proof: R.proof }}/>
        <div className="tw"><table className="t" id="pm-deep-cmp"><thead><tr><th/><th className="num">Found</th><th className="num">Yours now</th></tr></thead><tbody>
          {row("profit", "Profit", v => rs(v))}{row("dd", "Worst fall", v => rs(v))}{row("steady", "Steady curve (R²)", v => v.toFixed(3))}{row("kelly", "Kelly (out of 5)", v => Math.max(0, 5 * v).toFixed(2))}
          {row("div_ratio", "Diversification ratio", v => v.toFixed(2))}{row("losing_months", "Losing months", v => n0(v))}{row("max_share", "Largest share of the risk", v => `${Math.round(100 * v)} %`)}</tbody></table></div>
      </div>
      <div className="tw"><table className="t" id="pm-deep-q"><thead><tr><th>Quant</th><th className="num">Your lots</th><th className="num">Found lots</th>
        <th className="num">Kept in made-up histories <Info>Of 24 made-up histories, the share whose best portfolio held this quant — high = it is there for a reason, not by luck.</Info></th><th/></tr></thead>
        <tbody>{R.quants.map(q => <tr key={q.id} data-q={q.id}><td>Q{q.id} <span className="muted">{q.name}</span></td><td className="num">{q.now || "—"}</td><td className="num"><b>{q.lots || "—"}</b></td>
          <td className="num">{Math.round(100 * q.kept)} %</td><td>{q.lots > 0 && !q.mine ? <span className="up">added</span> : q.lots === 0 ? <span className="down">left out</span> : <span className="muted">kept</span>}
            {q.at_cap ? <small className="pm-what">market limit</small> : null}</td></tr>)}</tbody></table></div>
      <div className="pm-row"><button type="button" className="sm" id="pm-deep-adopt" disabled={busy} onClick={adopt}>Make it a new portfolio</button>
        <small className="muted">A new portfolio with these quants and lots, analysed — yours stays as it is.</small></div>
    </div>}
  </div>);
}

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
          <td><button type="button" className="lnk" data-addq={x.id} disabled={busy} onClick={() => ask([{ id: x.id, lots: x.lots }])}>+ Add</button></td></tr>)}</tbody></table></div></>}
  </div>);
}

// ── a new quant for this portfolio (owner 2026-12-17: "create a quant that brings more value to the portfolio — a new quant"): the non-correlated
// finder from any of your quants, kept away from the WHOLE portfolio — its daily profit at the lots on the page, every instrument together ──
function Research({ res, pid, lots, label, quants }) {
  const done = (quants || []).filter(q => q.status === "done");
  const [lim, setLim] = useState(null), [start, setStart] = useState(res.quants[0].id), [budget, setBudget] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { api("/api/bt/info").then(i => setLim(i.opt_limits || null)).catch(() => setLim(null)); }, []);
  const max = lim ? lim.combos : 0, opts = [10000, 50000, 100000, 500000, 1000000].filter(v => v <= max);
  const b = budget || (opts.includes(100000) ? 100000 : opts[opts.length - 1]);
  const go_ = async () => {
    setErr(""); setBusy(true);
    try {
      const r = await startJob(`/api/portfolios/${pid}/build`, { quant_id: +start, budget: b, target: 0.3,
        lots: Object.fromEntries(res.quants.map((q, i) => [q.id, lots[i]])) });
      if (r && !r.queued) go(`/quants/${start}/optimise?job=${r.id}`);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="card c-pad" id="pm-research">
    <div className="pm-sh"><h4>Build a new quant for this portfolio</h4><Info>Lens's research engines make a quant whose daily profit does NOT move with this portfolio as a whole (all its
      quants at {label}, every instrument together; correlation at most 0.3) and that is better in every way than the quant it starts from. It runs the non-correlated
      finder: the genetic mutation (adds and removes indicators), then the genetic optimization where the result is weak, fading or trades too much. A quant like that
      earns on the days the portfolio loses — the losing months fill. When it finishes, run its result as a new quant; the next “Analyse again” sizes it in
      “Quants that would make it better”.</Info></div>
    <div className="pm-row" id="pm-res-row">
      <label className="fld inl">Start from <select id="pm-res-start" value={start} onChange={e => setStart(+e.target.value)}>
        <optgroup label="In this portfolio">{res.quants.map(q => <option key={q.id} value={q.id}>Q{q.id} {q.name}</option>)}</optgroup>
        <optgroup label="Your other quants">{done.filter(q => !res.quants.some(x => x.id === q.id)).map(q => <option key={q.id} value={q.id}>Q{q.id} {q.name} · {q.idx}</option>)}</optgroup>
      </select></label>
      <label className="fld inl">Settings to test <select id="pm-res-budget" value={b || ""} onChange={e => setBudget(+e.target.value)} disabled={!opts.length}>
        {opts.map(v => <option key={v} value={v}>{v.toLocaleString("en-IN")}</option>)}</select></label>
      <button type="button" className="primary sm" id="pm-res-go" disabled={busy || !opts.length || !lots.some(v => v > 0)} onClick={go_}>Build it</button></div>
    <small className="muted" id="pm-res-note">Kept away from the whole portfolio at {label}.{lim && !opts.length ? " Your search limit is under 10,000 settings — the admin can raise it." : ""}</small>
    {err && <div className="err">{err}</div>}
  </div>);
}

// ── Move to live (step 3): one deployment per quant with lots — the lots ON THE PAGE (owner 2026-12-17: "the live button takes only 1 lot — what
// setting I choose, send those lots") ──
function LiveDialog({ pid, lots, label, res, onClose, onDone, hasMine }) {
  const [comp, setComp] = useState(""), [acc, setAcc] = useState(null), [mode, setMode] = useState("paper"), [aid, setAid] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { api("/api/brokers").then(r => { setAcc(r.accounts); if (r.accounts.length) setAid(String(r.accounts[0].id)); }).catch(e => setErr(e.message)); }, []);
  const on = res.quants.map((q, i) => ({ q, n: lots[i] })).filter(x => x.n > 0), a = (acc || []).find(x => String(x.id) === aid);
  const start = async () => {
    setErr(""); setBusy(true);
    try {
      const r = await api(`/api/portfolios/${pid}/live`, { method: "POST", json: { mode: mode === "paper" ? "paper" : "live", account_id: mode === "paper" ? null : +aid,
        shadow: mode === "shadow", lots: Object.fromEntries(res.quants.map((q, i) => [q.id, lots[i]])), compound: comp || null } });
      onDone(r && r.live_portfolio);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, []);
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="modal pm-dep-modal" role="dialog" aria-modal="true" aria-label="Deploy" id="pm-live-modal">
    <div className="modal-h"><h3>Deploy this portfolio</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
    <div className="modal-b">
      <p className="muted">One live portfolio with every quant below at <b>{label}</b> — all start together, or none. It appears under Live → Portfolios, where you
        pause, stop or change it as one (or each quant alone). Deploy again for another account or mode.</p>
      <div className="pm-seg" id="pm-live-mode">{[["paper", "Paper"], ["shadow", "Shadow · no orders"], ["live", "Live · real orders"]].map(([k, l]) =>
        <button key={k} type="button" data-mode={k} className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>)}</div>
      {mode !== "paper" && <div className="pm-live-acc">
        {acc && !acc.length ? <p className="dp-warn">No broker account yet — add one on the Brokers page.</p> :
          <label className="fld inl">Broker account <select id="pm-live-acc" value={aid} onChange={e => setAid(e.target.value)}>
            {(acc || []).map(x => <option key={x.id} value={x.id}>{x.name} {x.client_id}{x.connected ? "" : " · not signed in today"}</option>)}</select></label>}
        {mode === "shadow" && <p className="muted">Shadow: live prices and this account's contracts, the orders worked out but never sent.</p>}
        {a && mode === "live" && <p className="dp-warn">REAL orders on {a.name} {a.client_id} for every quant below{a.connected ? "" : " — sign the account in first (Brokers → Connect)"}.</p>}</div>}
      <div className="tw"><table className="t" id="pm-live-t"><thead><tr><th>Quant</th><th className="num">Lots</th><th className="num">Its own lots × lots</th></tr></thead>
        <tbody>{on.map(({ q, n }) => <tr key={q.id} data-live={q.id}><td><b>Q{q.id}</b> {q.name}</td><td className="num">{n}</td>
          <td className="num">{Array.isArray(q.lots) && q.lots.length ? q.lots.map(l => n0(l * n)).join(" + ") : "—"}</td></tr>)}</tbody></table></div>
      <div className="pm-sub" style={{ marginTop: 10 }}>Auto-compound <Info>After each close Lens grows or cuts these lots by the tested rule — out of profit only, a brake after a
        fall, a protected floor for your money (see “Compounding” on the page for how each did). Lots change only on a deployment that holds nothing overnight, from the next
        session; every change and the floor come to your Inbox. Off = these lots stay.</Info></div>
      <div className="pm-seg" id="pm-live-comp">{[["", "Off"], ["safe", "Safe"], ["balanced", "Balanced"], ["aggressive", "Aggressive"], ...(res.compound && res.compound.modes.some(x => x.key === "funded") ? [["funded", "Profit-funded"]] : []), ...((res.compound && res.compound.custom) || hasMine ? [["custom", "My strategy"]] : [])].map(([k, l]) => {
        const mm = k && res.compound ? (k === "custom" ? res.compound.custom : res.compound.modes.find(x => x.key === k)) : null, no = !!(mm && !(mm.start_f > 0));
        return <button key={k || "off"} type="button" data-comp={k || "off"} disabled={no} title={no ? "Can't start at these lots — see Grow the size" : ""}
          className={comp === k ? "on" : ""} onClick={() => setComp(k)}>{l}</button>; })}</div>
      {comp && !res.compound && <p className="muted pm-comp-say">This analysis was made before compounding — it will run by the rule, but press “Analyse again” to see how it would have gone.</p>}
      {comp && res.compound && (() => { const m = comp === "custom" ? res.compound.custom : res.compound.modes.find(x => x.key === comp); return m ? <p className="muted pm-comp-say">{m.say} On your history: {rs(m.hist.profit)}
        ({m.hist.ret_pct} %), worst fall {m.hist.dd_pct} %; in 1,000 made-up years {m.boot.p_loss} % ended under the start, {m.boot.p_floor} % touched the floor.</p> : null; })()}
      {err && <div className="err" id="pm-live-err">{err}</div>}
      <div className="pm-foot"><button type="button" onClick={onClose}>Cancel</button>
        <button type="button" className="primary" id="pm-live-go" disabled={busy || !on.length || (mode !== "paper" && !aid)} onClick={start}>{busy ? "Starting…" : mode === "live" ? `Start with real orders (${on.length} quants)` : `Start ${on.length} quants`}</button></div>
    </div></div></div>);
}

// ── Lens recommends (owner 2026-12-17: "in which way can it help me make more profit"): the few actions that matter most, each with its number ──
const ADV_ICON = { lots: "↗", add: "+", lever: "⚙", trim: "!", share: "⇄", market: "◎", scale: "▲", trap: "!", safe: "!", timing: "⌁" };
function Advice({ res, onGoal, onAdd, busy }) {
  return (<div className="card c-pad" id="pm-advice">
    <div className="pm-sh"><h4>Lens recommends</h4><Info>The actions with the most effect for this portfolio, worked out from the goals, the auto search over your other quants, the playbook
      (each idea tested on days its settings never saw), each quant's luck and fading tests, and your capital. Backtest numbers, not a promise.</Info></div>
    <ol className="pm-adv" id="pm-adv">{res.advice.map((a, i) => <li key={i} data-adv={a.kind} className={`pm-adv-${a.kind}`}><i aria-hidden="true">{ADV_ICON[a.kind] || "•"}</i>
      <span>{a.text}</span>
      {a.kind === "lots" && <button type="button" className="lnk" onClick={() => onGoal(a.goal)}>Show these lots</button>}
      {a.kind === "add" && <button type="button" className="lnk" disabled={busy} onClick={() => window.confirm(`Add ${a.add.map(x => `Q${x.id} × ${x.lots}`).join(", ")} and analyse again?`) && onAdd(a.add)}>Add it</button>}
      {["scale", "timing", "trap", "safe"].includes(a.kind) && <button type="button" className="lnk" onClick={() => document.getElementById("pm-grow")?.scrollIntoView({ behavior: "smooth", block: "start" })}>Grow the size</button>}
      {a.kind === "market" && res.auto && <button type="button" className="lnk" onClick={() => document.getElementById("pm-auto")?.scrollIntoView({ behavior: "smooth", block: "start" })}>Quants that help</button>}
    </li>)}</ol>
  </div>);
}

// ── growing the size (owner 2026-12-17: "what is the difference between scaling and compounding — combine both"; "auto-compound … all must be safe,
// never wipe my investment"; 2026-12-18: "where to do the compounding strategy … any indicator that only needs the close price … the deep research,
// mutation and optimization for the compound itself … I want to see the result for compounding like the quant output, without compound and with
// compound, multiple compound comparisons in the chart itself … compound must follow the proper lot size of the quants"): ONE card with tabs —
// Compare (every way on one chart + the chosen way's result like a quant's), Research (engine/pfresearch.py on the Rust core), Build your own
// (engine/pfcomp.py Custom, any close-price indicator), Better moment? (engine/pfscale.py). The same rules run live. ──
const MODE_KEYS = { safe: 1, balanced: 1, aggressive: 1, funded: 1 };
class CardGuard extends React.Component {
  constructor(p) { super(p); this.state = { err: null }; }
  static getDerivedStateFromError(err) { return { err }; }
  componentDidCatch(err) { console.warn("card failed", err); }
  render() {
    return this.state.err ? <div className="card c-pad" id={this.props.id}><p className="pm-say warn">This part could not be shown ({String(this.state.err.message || this.state.err).slice(0, 120)}).
      The rest of the page is fine — press “Analyse again”, or tell us if it stays.</p></div> : this.props.children;
  }
}
const WAY_COL = { fixed: "var(--t2)", safe: "var(--c1)", balanced: "var(--c7)", aggressive: "var(--c2)", naive: "var(--c8)", funded: "var(--c3)", custom: "var(--c4)", r1: "var(--c5)", r2: "var(--c6)", r3: "var(--t3)" };
function Grow({ res: res0, pid, lots, onSaved }) {
  // the compounding is worked out on the Lots table's lots (owner 2026-12-18): changed lots → re-analyse it for them (the stored day profits, seconds)
  const [C2, setC2] = useState(null), [re, setRe] = useState({ busy: false, err: "" }), [win, setWin] = useState(false);
  useEffect(() => setC2(null), [res0]);
  const res = C2 ? { ...res0, compound: C2 } : res0;
  const C = res.compound, S = res.scale;
  const [tab, setTab] = useState("compare"), [mine, setMine] = useState(C && C.custom ? C.custom : null), [found, setFound] = useState(null), [load, setLoad] = useState(null);
  const differ = C && lots && C.lots1 && res.quants.some((q, i) => (lots[i] || 0) !== (C.lots1[i] || 0));
  const reanalyse = async () => {
    setRe({ busy: true, err: "" });
    try { const r = await api(`/api/portfolios/${pid}/compound/lots`, { method: "POST", json: { lots: Object.fromEntries(res.quants.map((q, i) => [q.id, lots[i] || 0])) } });
      setC2(r.compound); setMine(r.compound.custom || null); setFound(null); setRe({ busy: false, err: "" }); }
    catch (e) { setRe({ busy: false, err: e.message }); }
  };
  const tabs = [["compare", "Compare"], ["research", "Research"], ["build", "Build your own"], ...(S && S.states ? [["when", "Better moment?"]] : [])];
  // owner 2026-12-22: "the quant behind the default compound … an edit button to tamper it slightly — the original stays": a copy opens in Build your own
  const onEdit = key => { setLoad({ key, n: Date.now(), use: key === "funded" ? useOf(C.modes.find(x => x.key === "funded")) : null }); setTab("build"); };
  return (<div className="card c-pad" id="pm-grow">
    <div className="pm-sh"><h4>Grow the size — compounding</h4><Info>Scaling and compounding are one question — when and how much to add. Every way here grows the lots out of profit only,
      keeps a protected floor under your money (the size is capped so that a bad 3 months{C ? `, ${rs(C.U)} at 1×,` : ""} can not take the account below it, and at the floor it stops),
      never uses more money than the account. No top on the size in this backtest (live, one live quant holds at most the admin's limit, 1,000 lots by default). The size is always whole lots of each
      quant's own lot size — rounded down, at least 1 lot of each quant while it trades.{C && C.own1 ? ` One 1× costs your own money per lot × the lots: ${rs(C.own1)}.` : ""} The same rules run live (“Auto-compound” when you deploy).</Info>
      <span className="pm-seg" id="pm-grow-tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} data-tab={k}
        onClick={() => setTab(k)}>{l}</button>)}</span></div>
    {!C && <p className="muted" id="pm-grow-old">This analysis was made before compounding — press “Analyse again” to see how each way would have gone.</p>}
    {C && !(C.v >= 3) && <p className="pm-say warn" id="pm-grow-v">Made before compounding grew every quant the same way — in these numbers some quants grew past their
      market's fill while others were held back. Press “Analyse again” for today's numbers.</p>}
    {C && C.bound_by && <p className="pm-say warn" id="pm-comp-bound">Made when a quant's market fill held the size back (Q{C.bound_by.id} at {C.bound_by.cap} lots). The market fill
      no longer limits compounding — press “Re-analyse for these lots” below, or “Analyse again”, and every quant grows exactly with the size.</p>}
    {C && !C.bound_by && C.fmax < 20 && <p className="muted pm-say" id="pm-comp-room">Every quant grows exactly with the size, up to {C.fmax}× — there the largest quant reaches 1,000
      lots, the most one deployment can hold.</p>}
    {C && <div className={`pm-base ${differ ? "warn" : ""}`} id="pm-comp-base">
      <span>{differ ? <><b>The lots in the table changed.</b> The compounding below is for 1× = {res.quants.map((q, i) => C.lots1[i] > 0 ? `Q${q.id} ${C.lots1[i]}` : null).filter(Boolean).join(" · ")}.</>
        : <>Compounding from the table's lots: 1× = {res.quants.map((q, i) => C.lots1[i] > 0 ? `Q${q.id} ${C.lots1[i]}` : null).filter(Boolean).join(" · ")}.</>}</span>
      {(differ || C.bound_by) && <button type="button" className="primary sm" id="pm-comp-reanalyse" disabled={re.busy} onClick={reanalyse}>{re.busy ? "Re-analysing…" : "Re-analyse for these lots"}</button>}
      <button type="button" className="sm" id="pm-saved-open" onClick={() => setWin(true)}>My compound strategies</button>
      {re.err && <span className="err">{re.err}</span>}</div>}
    {win && <SavedWindow pid={pid} onClose={() => setWin(false)} onOpen={x => { setLoad({ s: x.strategy, sid: x.id, n: Date.now() }); setTab("build"); setWin(false); }}
      onActive={r => { setMine(r); onSaved && onSaved(); }}/>}
    {C && <div hidden={tab !== "compare"}><Compare res={res} mine={mine} found={found} onTab={setTab} onEdit={onEdit}
      onUse={async v => { const r = await api(`/api/portfolios/${pid}/compound/use`, { method: "POST", json: { use: v } }); setC2(r.compound); setMine(r.compound.custom || null); setFound(null); }}/></div>}
    {C && C.market_bound && C.bound_by && tab === "research" && <p className="pm-say warn" id="pm-cres-bound">This mix can not grow past 1× (see above), so every compound strategy ends the same as no
      compounding here — give it room first, then research.</p>}
    {C && <div hidden={tab !== "research"}><CompResearch res={res} pid={pid} active={tab === "research"} onFound={setFound} onUse={s => { setLoad({ s, n: Date.now() }); setTab("build"); }}
      onShow={() => setTab("compare")}/></div>}
    {C && <div hidden={tab !== "build"}><StrategyBuilder res={res} pid={pid} load={load} onRow={r => setMine(r)} onSaved={onSaved} onShow={() => setTab("compare")}/></div>}
    {S && S.states && <div hidden={tab !== "when"}><BetterMoment S={S}/></div>}
    <small className="muted">Safe = in 1,000 made-up years at most 2 % ended under the starting money and at most 1 % touched the floor (at most 5 % in a market where every loss is 1.5 × bigger).
      Backtest results, not a promise.</small>
  </div>);
}

// every way side by side: the table (click = choose), the chart with all of them, then the chosen way like a quant's result
// owner 2026-12-18 ("the UX is too complex … bring good UI / UX"): pick a way from cards; the chosen one = its key numbers, one chart (it against no
// compounding, ▲ / ▼ where it compounded / de-compounded) and tabs. The full table of every way stays one click away.
const WAY_NOTE = { fixed: "nothing reinvested", naive: "no protection", safe: "½ of the profit", balanced: "¾ of the profit", aggressive: "all the profit",
  funded: "conditions + the account pays", custom: "your strategy" };
const nTx = (x, a) => (x.tx ? x.tx.filter(t => (a === "up" ? t.act === "compound" : t.act !== "compound")).length : a === "up" ? (x.hist.ups || 0) : (x.hist.downs || 0));
// Profit-funded's share of the profit (owner 2026-12-23: "only bring the % of the profit use" — on the Compare screen)
const useOf = x => (x && (x.use ?? (x.fund && x.fund.use) ?? (x.strategy && x.strategy.use))) ?? 100;
const USE_CHIPS = [100, 90, 80, 70];
function UsePick({ w, onUse }) {
  const cur = useOf(w), [v, setV] = useState(String(cur)), [st, setSt] = useState({ busy: false, err: "" });
  useEffect(() => setV(String(cur)), [cur]);
  const go = async n => {
    if (!(n >= 10 && n <= 100) || n === cur) { setV(String(cur)); return; }
    setSt({ busy: true, err: "" });
    try { await onUse(Math.round(n)); setSt({ busy: false, err: "" }); } catch (e) { setSt({ busy: false, err: e.message }); setV(String(cur)); }
  };
  return (<div className="pm-use" id="pm-use"><span className="pm-lab">Profit-funded uses</span>
    <span className="pm-seg sm" id="pm-use-seg">{USE_CHIPS.map(n => <button key={n} type="button" data-use={n} className={cur === n ? "on" : ""} disabled={st.busy} onClick={() => go(n)}>{n} %</button>)}</span>
    <label className="pm-use-own">or <input className="pm-n2" id="pm-use-n" inputMode="numeric" value={v} disabled={st.busy} onChange={e => setV(e.target.value.replace(/\D/g, "").slice(0, 3))}
      onBlur={() => go(+v)} onKeyDown={e => e.key === "Enter" && go(+v)}/> % of the profit</label>
    <Info>How much of the profit Profit-funded may put back into trades. 100 = the whole profit. E.g. 80: it grows only to the size your capital + 80 % of the profit pays for —
      the other 20 % is never traded. Saved on this portfolio: the next analyses, Re-analyse for these lots and live auto-compound use it (10 – 100 %).</Info>
    {st.busy ? <small className="muted">Working it out again…</small> : st.err ? <span className="err" id="pm-use-err">{st.err}</span> : null}</div>);
}
function Compare({ res, mine, found, onTab, onEdit, onUse }) {
  const C = res.compound, S = res.scale;
  const ways = [...C.modes, ...(mine ? [{ ...mine, key: "custom", name: mine.name || "My strategy" }] : []), ...((found && found.v >= 3 && found.rows) || []).slice(0, 3)];
  const [sel, setSel] = useState(C.recommended), [view, setView] = useState("cards"), [det, setDet] = useState(null);
  useEffect(() => { if (mine) setSel("custom"); }, [mine]);
  useEffect(() => { if (found && found.rows && found.rows.length) setSel("r1"); }, [found]);
  const cant = x => MODE_KEYS[x.key] && !(x.start_f > 0);
  const w = ways.find(x => x.key === sel) || ways.find(x => x.key === C.recommended) || ways[0], fixed = C.modes.find(x => x.key === "fixed");
  const cards = ways.filter(x => x.key !== "naive");
  return (<>
    <div className="pm-ways-bar"><span className="pm-lab">Choose a way to grow</span>
      <div className="pm-seg sm" id="pm-cmp-view">{[["cards", "Result"], ["table", "Compare all in a table"]].map(([k, l]) => <button key={k} type="button" className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>)}</div></div>
    <div className="pm-ways" id="pm-ways" role="radiogroup">{cards.map(x => <button key={x.key} type="button" role="radio" aria-checked={w.key === x.key} data-way={x.key}
      className={`pm-wcard ${w.key === x.key ? "on" : ""} ${cant(x) ? "dim" : ""}`} onClick={() => setSel(x.key)}>
      <span className="pm-wc-t"><i className="pm-dot" style={{ background: WAY_COL[x.key] || "var(--t3)" }}/><b>{x.name}</b>{x.key === C.recommended && <span className="pm-best">★ best</span>}</span>
      {cant(x) ? <small className="down">can't start at these lots</small> : <>
        <span className="pm-wc-end">{rs(x.hist.end)}</span>
        <small className="muted">{(x.hist.end / C.C0).toFixed(1)}× your money · fall {x.hist.dd_pct} %</small>
        <span className="pm-wc-cd">{x.key === "fixed" ? <small className="muted">{WAY_NOTE.fixed}</small> : <><span className="up">▲ {nTx(x, "up")}</span><span className="down">▼ {nTx(x, "down")}</span></>}
          <span className={`pm-safe ${x.safe ? "ok" : "no"}`}>{x.safe ? "safe" : "not safe"}</span></span></>}
    </button>)}</div>
    {onUse && C.modes.some(x => x.key === "funded") && <UsePick w={C.modes.find(x => x.key === "funded")} onUse={onUse}/>}
    {view === "table" ? <CompareTable res={res} ways={ways} w={w} setSel={k => { setSel(k); setView("cards"); }} onDet={setDet}/>
      : (!cant(w) && <WayResult w={w} res={res} fixed={fixed} onEdit={onEdit}/>)}
    {det && <WayDetails w={det} res={res} onClose={() => setDet(null)}/>}
    {!mine && !found && <p className="muted pm-cmp-hint">Add your own rules in <button type="button" className="lnk" onClick={() => onTab("build")}>Build your own</button> or let Lens find them in
      {" "}<button type="button" className="lnk" onClick={() => onTab("research")}>Research</button> — they join these cards.</p>}
  </>);
}

// the chosen way: its key numbers, one chart against no compounding (▲ / ▼ = every compound / de-compound), then tabs
function WayResult({ w, res, fixed, onEdit }) {
  const C = res.compound, h = w.hist, b = w.boot, f0 = fixed.hist;
  const [tab, setTab] = useState("tx");
  useEffect(() => setTab(w.key === "fixed" ? "how" : "tx"), [w.key]);
  const days = fixed.curve.map(c => c[0]);
  const series = (w.key === "fixed" ? [fixed] : [fixed, w]).map(x => ({ key: x.key, name: x.name, color: WAY_COL[x.key] || "var(--t3)", dash: x.key === "fixed" ? "6 4" : "",
    pts: x.curve.map((c, i) => [i, c[1], c[2]]) }));
  const marks = (w.tx || []).map(t => { let i = days.findIndex(d => d >= t.d); if (i < 0) i = days.length - 1; return { i, to: t.to, up: t.act === "compound",
    text: `${fmtD(t.d)} · ${t.act === "compound" ? "compound" : "de-compound"} ${t.from}× → ${t.to}× · ${t.why}` }; });
  const dd = useMemo(() => { let hi = -Infinity; return w.curve.map(c => { hi = Math.max(hi, c[1]); return [c[0], c[1] - hi]; }); }, [w]);
  const months = (w.months || []).map(([k, v]) => ({ key: k, pnl: v }));
  const lotsAt = f => (C.lots1 || []).map(l => (l > 0 && f > 0 ? Math.max(1, Math.floor(f * l + 1e-9)) : 0));
  const L_ = w.lots || { start: { f: w.start_f, lots: lotsAt(w.start_f) }, max: { f: h.f_max, lots: lotsAt(h.f_max) }, end: { f: h.f_end, lots: lotsAt(h.f_end) } };
  const years = ((new Date(days[days.length - 1]) - new Date(days[0])) / (365.25 * 864e5)).toFixed(1);   // (the curve is thinned — not days ÷ 252)
  const tabs = [["tx", `Transactions · ${(w.tx || []).length}`], ["how", "How it works"], ["lots", "Lots of each quant"], ["months", "By month"], ["falls", "Falls"], ...(w.proof ? [["proof", `Proof ${w.proof.passed}/${w.proof.of}`]] : [])];
  return (<div className="pm-way" id="pm-way" data-way={w.key}>
    <div className="pm-hero" id="pm-way-kpis">
      <div className="pm-hero-main"><small>{w.name} · {fmtD(days[0])} → {fmtD(days[days.length - 1])} ({years} years)</small>
        <b>{rs(C.C0)} <span className="muted">→</span> <span className={h.profit >= 0 ? "up" : "down"}>{rs(h.end)}</span></b>
        <small>profit {rs(h.profit)} · {(h.end / C.C0).toFixed(1)}× your money{w.key !== "fixed" ? ` · ${h.end - f0.end >= 0 ? "+" : "−"}${rs(Math.abs(h.end - f0.end))} vs no compounding` : ""}</small></div>
      <div className="pm-hero-k"><small>No compounding</small><b>{rs(f0.end)}</b><small>{rs(C.C0)} + the quants' own profit {rs(f0.profit)} at the starting lots, nothing reinvested</small></div>
      <div className="pm-hero-k"><small>Compounded · de-compounded</small><b><span className="up">▲ {nTx(w, "up")}</span> · <span className="down">▼ {nTx(w, "down")}</span></b>
        <small>size {w.start_f}× → up to {h.f_max}× · ends {h.f_end}×{w.fund && w.fund.ceiling_at ? ` · at its largest size from ${fmtD(w.fund.ceiling_at)}` : ""}</small></div>
      <div className="pm-hero-k"><small>Worst fall</small><b className="down">{h.dd_pct} %</b><small>{rs(h.dd)} · no compounding {f0.dd_pct} %</small></div>
      <div className="pm-hero-k"><small>Safe?</small><b className={w.safe ? "up" : "down"}>{w.safe ? "✓ yes" : "✗ no"}</b><small>{b.p_loss} % of 1,000 made-up years end below the start · bad year −{b.dd95} %</small></div>
      {h.kelly != null && <div className="pm-hero-k"><small>Kelly (out of 5)</small><b>{h.kelly}</b><small>no compounding {f0.kelly != null ? f0.kelly : "—"}</small></div>}
    </div>
    {onEdit && MODE_KEYS[w.key] && <div className="pm-way-acts" id="pm-way-edit"><button type="button" className="sm" data-edit={w.key} onClick={() => onEdit(w.key)}>Edit a copy</button>
      <small className="muted">Opens its rules in “Build your own” with every number editable. The original {w.name} stays as it is; your copy is saved as your own compound strategy.</small></div>}
    <CompChart days={days} series={series} sel={w.key} onSel={() => {}} base={C.C0} marks={marks}/>
    <div className="pm-seg pm-way-tabs" id="pm-way-tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} data-tab={k} onClick={() => setTab(k)}>{l}</button>)}</div>
    <div className="pm-way-body">
      {tab === "tx" && (w.tx ? <TxTable w={w} res={res}/> : <p className="muted">Its size changes appear after “Re-analyse for these lots” or “Analyse again”.</p>)}
      {tab === "how" && <WayRules w={w} res={res}/>}
      {tab === "lots" && <div className="pm-lots" id="pm-way-lots"><div className="tw"><table className="t"><thead><tr><th>Quant</th>{[["start", "At the start"], ["max", "At the largest size"], ["end", "At the end"]].map(([k, l]) => <th key={k} className="num">{l} · {L_[k].f}×</th>)}</tr></thead>
        <tbody>{res.quants.map((q, i) => (C.lots1[i] > 0 ? <tr key={q.id}><td>Q{q.id} <span className="muted">{q.name}</span></td>
          {["start", "max", "end"].map(k => <td key={k} className="num">{L_[k].lots[i]} lot{L_[k].lots[i] === 1 ? "" : "s"}</td>)}</tr> : null))}</tbody></table></div></div>}
      {tab === "months" && (months.length ? <MonthlyPnl months={months} lite/> : <p className="muted">No months.</p>)}
      {tab === "falls" && <DrawdownChart drawdown={dd} daily={[]} noDaily/>}
      {tab === "proof" && w.proof && <Proof row={w}/>}
    </div>
  </div>);
}

function CompareTable({ res, ways, w, setSel, onDet }) {
  const C = res.compound, S = res.scale;
  const hot = S && S.rules.find(r => r.key === "hot"), full = S && S.rules.find(r => r.key === "full");
  const [vis, setVis] = useState(() => new Set(ways.map(x => x.key).filter(k => k !== "naive")));
  const setDet = onDet;
  const cant = x => MODE_KEYS[x.key] && !(x.start_f > 0);
  const fixed = C.modes.find(x => x.key === "fixed");
  const days = fixed.curve.map(c => c[0]);
  const series = ways.filter(x => vis.has(x.key) && x.curve && !cant(x)).map(x => ({ key: x.key, name: x.name, color: WAY_COL[x.key] || "var(--t3)",
    dash: x.key === "fixed" ? "6 4" : x.key === "naive" ? "2 3" : "", pts: x.curve.map((c, i) => [i, c[1], c[2]]) }));
  const toggle = k => setVis(v => { const n = new Set(v); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const vsFixed = x => x.hist && fixed.hist ? x.hist.end - fixed.hist.end : null;
  return (<>
    <div className="tw"><table className="t" id="pm-comp-t"><thead><tr><th>Way to grow</th><th className="num">End</th><th className="num">vs no compounding</th><th className="num">Worst fall</th>
      <th className="num">Lowest <Info>The return OF your investment: how far under the money you started with the account ever went.</Info></th>
      <th className="num">Years ending below start <Info>Of 1,000 made-up years (blocks of 10 real days in a new order), the share that ended with less than the starting money.</Info></th>
      <th className="num">Floor hit <Info>Of 1,000 made-up years, the share that reached the protected floor — normal · a rougher market (every loss 1.5 × bigger).</Info></th>
      <th className="num">Kelly <Info>As on the quant pages, out of 5: the Kelly fraction × 5 — winning probability − losing probability ÷ (average winning day ÷ average losing day), the days as the account's returns. Near 5 good, about 1 average, below 1 weak. A larger size alone does not change it; it rises when the bigger size lands on the better days.</Info></th><th>Safe?</th></tr></thead>
      <tbody>{ways.map(x => <tr key={x.key} data-mode={x.key} className={`click ${w.key === x.key ? "on" : ""} ${x.key === "naive" ? "pm-trap" : ""} ${cant(x) ? "pm-cant" : ""}`} onClick={() => setSel(x.key)}>
        <td><i className="pm-dot" style={{ background: WAY_COL[x.key] || "var(--t3)" }}/><b>{x.name}</b>{x.key === C.recommended ? <span className="chip tag">★</span> : null}
          {" "}<button type="button" className="lnk pm-det-btn" data-det={x.key} onClick={e => { e.stopPropagation(); setDet(x); }}>View details</button>
          {MODE_KEYS[x.key] && (cant(x)
            ? <span className="pm-what down">can't start: even one lot of each quant risks more than its cushion ({rs(C.C0 - (x.floor || 0))} above the floor) — lower the lots, raise the limit or use a bolder mode</span>
            : <span className="pm-what">{x.key === "funded" ? "conditions + the account pays · cuts after a fall · " : ""}starts at {x.start_f}× · floor {rs(x.floor)} · up to {x.hist.f_max}×</span>)}
          {(x.key === "custom" || /^r\d/.test(x.key)) && <span className="pm-what">{x.key === "custom" ? "your strategy" : "found by the research"} · up to {x.hist.f_max}× · floor {rs(x.floor)}</span>}</td>
        {cant(x) ? <td className="num muted" colSpan={7}>—</td> : <>
          <td className={`num ${x.hist.profit >= 0 ? "up" : "down"}`}>{rs(x.hist.end)}<small className="pm-what">{x.hist.ret_pct >= 0 ? "+" : ""}{x.hist.ret_pct} %</small></td>
          <td className={`num ${vsFixed(x) >= 0 ? "up" : "down"}`}>{x.key === "fixed" ? "—" : `${vsFixed(x) >= 0 ? "+" : "−"}${rs(Math.abs(vsFixed(x)))}`}</td>
          <td className="num down">{x.hist.dd_pct} %<small className="pm-what">{rs(x.hist.dd)}</small></td>
          <td className={`num ${x.hist.low_pct < 0 ? "down" : "up"}`}>{x.hist.low_pct} %</td>
          <td className={`num ${x.boot.p_loss > 2 ? "down" : ""}`}>{x.boot.p_loss} %</td>
          <td className={`num ${x.boot.p_floor > 1 || x.boot.rough_p_floor > 5 ? "down" : ""}`}>{x.boot.p_floor} % · {x.boot.rough_p_floor} %</td>
          <td className="num">{x.hist.kelly != null ? x.hist.kelly : "—"}{x.fade && x.fade.faded ? <small className="pm-what warn">fading lately</small> : null}</td></>}
        <td>{cant(x) ? <span className="muted">—</span> : x.safe ? <span className="up">✓ yes</span> : <span className="down">✗ no</span>}</td></tr>)}
        {hot && full && <tr className="pm-trap" data-mode="hot"><td><b>Full size after a hot streak</b> <Info>What most traders do: a quarter size, then full size after 10 winning days in a row or a
          month earning twice the average. Shown as a warning — the bigger lots tend to arrive just before the drawdown.</Info><span className="pm-what">the usual trap</span></td>
          <td className={`num ${hot.whole.profit >= 0 ? "up" : "down"}`}>{rs(C.C0 + hot.whole.profit)}<small className="pm-what">steady size {rs(C.C0 + full.whole.profit)}</small></td><td/>
          <td className="num down">{rs(hot.whole.dd)}<small className="pm-what">steady {rs(full.whole.dd)}</small></td><td className="num muted" colSpan={4}>(the target lots)</td>
          <td><span className="down">✗ avoid</span></td></tr>}</tbody></table></div>
    <div className="pm-legend" id="pm-cmp-legend">{ways.filter(x => x.curve && !cant(x)).map(x => <button key={x.key} type="button" data-leg={x.key}
      className={`pm-leg ${vis.has(x.key) ? "on" : ""} ${w.key === x.key ? "sel" : ""}`} onClick={() => toggle(x.key)} onDoubleClick={() => setSel(x.key)}>
      <svg width="22" height="10" aria-hidden="true"><line x1="1" x2="21" y1="5" y2="5" stroke={WAY_COL[x.key] || "var(--t3)"} strokeWidth="2.6" strokeDasharray={x.key === "fixed" ? "6 4" : x.key === "naive" ? "2 3" : ""}/></svg>
      {x.name}</button>)}<small className="muted">click a name to show or hide it · click a line or a row to open its result</small></div>
    <CompChart days={days} series={series} sel={w.key} onSel={setSel} base={C.C0}/>
  </>);
}

// a way to grow, in full (owner 2026-12-18: "a View details against every compound method — which indicators and Math are used"):
// how it compounds, how it de-compounds, every condition, the safety rails, and every size change it made
const MODE_RULE = { safe: ["½ of the profit", "30 %", "½ of your limit"], balanced: ["¾ of the profit", "40 %", "¾ of your limit"], aggressive: ["all the profit", "50 %", "your whole limit"] };
function WayDetails({ w, res, onClose }) {
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, []);
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="modal pm-det-modal" role="dialog" aria-modal="true" aria-label={w.name} id="pm-det">
    <div className="modal-h"><h3><i className="pm-dot" style={{ background: WAY_COL[w.key] || "var(--t3)" }}/>{w.name}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
    <div className="modal-b"><WayRules w={w} res={res} kpis/>{w.tx && <TxTable w={w} res={res}/>}</div></div></div>);
}
function WayRules({ w, res, kpis = false }) {
  const S = w.strategy, m = MODE_RULE[w.key];
  const Lines = ({ xs, join }) => (xs && xs.length ? <ol className="pm-det-lines">{xs.map((t, i) => <li key={i}>{i > 0 && <b className="pm-join">{join} </b>}{t}</li>)}</ol> : <p className="muted">None.</p>);
  return (<div className="pm-rules" id="pm-way-rules">
      {kpis && <div className="pm-det-kpis"><span><small>End</small><b>{rs(w.hist.end)}</b></span><span><small>Worst fall</small><b>{w.hist.dd_pct} %</b></span>
        <span><small>Size</small><b>{w.start_f}× → up to {w.hist.f_max}×</b></span><span><small>Compounded · de-compounded</small><b>{(w.tx || []).filter(t => t.act === "compound").length} · {(w.tx || []).filter(t => t.act !== "compound").length}</b></span>
        <span><small>Safe?</small><b className={w.safe ? "up" : "down"}>{w.safe ? "✓ yes" : "✗ no"}</b></span></div>}
      {w.key === "fixed" && <p>The starting lots all the way — the profit is never reinvested, nothing compounds or de-compounds.</p>}
      {w.key === "naive" && <p>The lots follow the account every day (account ÷ starting money, in ¼ steps) — no brake, no floor. Shown to see what compounding without protection does.</p>}
      {m && <><h5 className="pm-h5">How it compounds</h5><p>At a new high of the account it reinvests {m[0]}: the size goes up one ¼ step, at most every 5 trading days, never more than the cushion above the floor allows
        (a bad 3 months at the new size must not cross the floor) and never more money than the account.</p>
        <h5 className="pm-h5">How it de-compounds</h5><p>The brake: a fall from the high of {m[1]} of your limit halves the lots until a new high. The size also shrinks when the cushion above the floor gets
        smaller. The floor: it never lets the account go below the starting money less {m[2]} ({rs(w.floor)}) — there it stops. No indicators are used.</p></>}
      {S && S.kind === "share" && <><h5 className="pm-h5">How it compounds and de-compounds</h5><p>{w.words}</p>
        <p className="muted">The same rule as Safe / Balanced / Aggressive with your numbers. Floor {rs(w.floor)}.</p></>}
      {S && S.kind !== "share" && <>
        <p className="muted">{S.kind === "funded" ? "Profit-funded" : "By conditions"} · {S.src === "account" ? "the indicators read the compounded account" : "the indicators read your P&L at the starting lots"} · size {S.min}× – {S.max}× · floor {rs(w.floor)}</p>
        {S.kind === "funded" ? <FundedHow w={w} res={res}/> : <p>Each compound adds ×{S.up_by} to the size, each de-compound takes ×{S.down_by} away.</p>}
        <h5 className="pm-h5">Compound when — all of these</h5><Lines join="and" xs={[
          ...((w.lines || {}).up || []),
          ...(S.kind === "funded" && w.fund ? [`the account pays for a bigger size: ${S.use != null && S.use < 100 ? `(capital + ${S.use} % of the profit)` : "account"} ÷ ${rs(w.fund.N1)} reaches the next step`] : []),
          ...(S.every > 1 ? [`at least ${S.every} trading days since the last size change`] : []),
          `the size is below the largest it can be (${w.fund && w.fund.top != null ? w.fund.top : S.max}×)`, "the account is above its floor"]}/>
        <h5 className="pm-h5">De-compound when — any of these</h5><Lines join="or" xs={[
          ...(S.kind === "funded" && S.down_on !== false && w.fund ? [`the fall from the high reaches ${S.dd_at} % of your limit (${rs(S.dd_at / 100 * w.fund.L)}), then again every ${S.dd_more} % more (${rs(S.dd_more / 100 * w.fund.L)})`] : []),
          ...((w.lines || {}).down || []),
          `the safety rail: a bad 3 months at this size would cross the floor (${rs(w.floor)}), or the account can not hold the money in trades`]}/>
        <p className="muted">{S.kind === "funded" ? `Each de-compound cuts at least ${S.cut} % of the size, down to what the account pays for; a new high re-arms the fall rule.` : `Each step is ×${S.down_by}.`}
          {" "}At the floor it stops.</p>
        {!w.lines && w.words && <p className="muted">{w.words}</p>}</>}
    </div>);
}

// how a profit-funded way sizes (owner 2026-12-18: "how is this profit-funded calculated"): the money each 1× more needs, with this book's numbers
function FundedHow({ w, res }) {
  const F = w.fund, S = w.strategy || {};
  return (<div className="pm-how" id="pm-fund-how"><h5 className="pm-h5">How the size is worked out</h5>
    <ol>
      <li><b>One 1× of this book needs {rs(F.N1)}</b> — {F.own ? "your own money per lot × the lots (drawdown included, nothing added)" : <>the page's “Money you need”: in trades {rs(F.money1)} + drawdown money {rs(F.DM != null ? F.DM : F.U)} + buffer {rs(F.buffer)}{S.buffer != null ? ` (${S.buffer} % of in trades)` : ""}</>}.</li>
      {F.use != null && F.use < 100 ? <li><b>The size the money pays for = (your capital {rs(F.C0)} + {F.use} % of the profit) ÷ {rs(F.N1)}</b> — the other {100 - F.use} % of the profit is never put back into trades.
        E.g. a profit of {rs(F.N1)} adds {F.use} % of it: {((F.C0 + F.use / 100 * F.N1) / F.N1).toFixed(2)}×.</li>
        : <li><b>The size the account pays for = the account ÷ {rs(F.N1)}</b>. E.g. an account of {rs(F.N1 * 1.08)} pays for 1.08× — the extra {rs(F.N1 * 0.08)} adds 8 points, not a doubling.</li>}
      <li>On a day the compound conditions below hold, it checks the money there and moves to the size it pays for (whole lots of every quant, in steps of 0.05×), up to {F.top != null ? F.top : S.max}×{F.ceiling_at ? ` (reached on ${fmtD(F.ceiling_at)})` : ""}.</li>
    </ol></div>);
}

// every size change of a way on the real days (owner 2026-12-18: "the transaction table for the compounding")
function TxTable({ w, res }) {
  const [f, setF] = useState("all");
  const tx = (w.tx || []).filter(t => f === "all" || t.act === f);
  const nUp = (w.tx || []).filter(t => t.act === "compound").length, nDn = (w.tx || []).length - nUp;
  const names = res.quants.map(q => `Q${q.id}`);
  const lotsTxt = t => t.lots_to.map((l, i) => (l !== t.lots_from[i] ? `${names[i]} ${t.lots_from[i]}→${l}` : null)).filter(Boolean).join(" · ");
  const csv = () => {
    const head = ["Date", "Action", "Size from", "Size to", "Account", "Day's P&L", w.fund ? "Extra money" : "Profit so far", "The new size needs", "Why", ...names.map(n => `${n} lots`)];
    const rows = (w.tx || []).map(t => [t.d, t.act, t.from, t.to, t.eq, t.pnl, t.spare, t.need ?? "", t.why, ...t.lots_to]);
    const q = v => `"${String(v).replace(/"/g, '""')}"`;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([[head, ...rows].map(r => r.map(q).join(",")).join("\n")], { type: "text/csv" }));
    a.download = `${w.name} — compounding.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };
  return (<div id="pm-tx"><div className="pm-sh"><h5 className="pm-h5">Compounding transactions · {w.name}</h5>
    <div className="pm-seg sm" id="pm-tx-f">{[["all", `All ${(w.tx || []).length}`], ["compound", `Compound ${nUp}`], ["de-compound", `De-compound ${nDn}`]].map(([k, l]) =>
      <button key={k} type="button" className={f === k ? "on" : ""} onClick={() => setF(k)}>{l}</button>)}</div>
    <button type="button" className="sm" id="pm-tx-csv" onClick={csv} disabled={!(w.tx || []).length}>Download CSV</button></div>
    {!(w.tx || []).length ? <p className="muted">The size never changed on these days.</p> :
    <div className="tw pm-tx-tw"><table className="t" id="pm-tx-t"><thead><tr><th>Date</th><th>Action</th><th className="num">Size</th><th className="num">Account</th><th className="num">Day's P&L</th>
      <th className="num">{w.fund ? "Extra money" : "Profit so far"} <Info>{w.fund ? "The account minus what the size before needed (size × the money one 1× needs)." : "The account minus the money you started with."}</Info></th>{w.fund && <th className="num">The new size needs <Info>The new size × the money one 1× needs (in trades + drawdown money + buffer).</Info></th>}<th>Why · lots that changed</th></tr></thead>
      <tbody>{tx.map((t, i) => <tr key={i} data-act={t.act}><td>{fmtD(t.d)}</td>
        <td><span className={t.act === "compound" ? "up" : "down"}>{t.act === "compound" ? "▲ Compound" : t.act === "stopped" ? "■ Stopped" : "▼ De-compound"}</span></td>
        <td className="num">{t.from}× → <b>{t.to}×</b></td><td className="num">{rs(t.eq)}</td><td className={`num ${t.pnl >= 0 ? "up" : "down"}`}>{rs(t.pnl)}</td>
        <td className={`num ${t.spare >= 0 ? "" : "down"}`}>{rs(t.spare)}</td>{w.fund && <td className="num">{t.need != null ? rs(t.need) : "—"}</td>}
        <td className="pm-tx-why">{t.why}<small className="muted">{lotsTxt(t)}</small></td></tr>)}</tbody></table></div>}
  </div>);
}

// the compound research (engine/pfresearch.py): an aim, a depth up to 1 crore, Run (or Improve your saved one) — every research kept with the P&L it was
// made on; a changed P&L asks for a new one. Each pick carries its historical proof against no compounding
const AIM_SAY = { safest: "The smallest fall — while still ending higher than no compounding with a Kelly at least as high, on the real days, in 3 stretches of them and in the typical made-up year.",
  protect: "The best year-end in a bad year (1 in 20) — your money back first.", grow: "The best typical year-end.", steady: "The most growth for each % of a bad year's fall." };
const mins = s => (s < 90 ? `${Math.max(1, Math.round(s))} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
function Proof({ row }) {
  const pr = row.proof;
  if (!pr) return null;
  return (<div className="pm-proof" data-proof={row.key}>
    <ul>{pr.lines.map(x => <li key={x.text} className={x.ok ? "ok" : "no"}><i aria-hidden="true">{x.ok ? "✓" : "✗"}</i><span>{x.text}</span><small>{x.say}</small></li>)}</ul>
    {row.periods && row.periods.length > 0 && <div className="tw"><table className="t pm-periods"><thead><tr><th>Period (each from the start money)</th><th className="num">Profit</th>
      <th className="num">Worst fall</th><th className="num">Kelly</th><th/></tr></thead>
      <tbody>{row.periods.map(x => <tr key={x.from}><td>{x.from} → {x.to}</td><td className="num">{rs(x.profit)} <small className="muted">vs {rs(x.fixed_profit)}</small></td>
        <td className="num">{x.dd_pct} % <small className="muted">vs {x.fixed_dd_pct} %</small></td><td className="num">{x.kelly} <small className="muted">vs {x.fixed_kelly}</small></td>
        <td>{x.better ? <span className="up">✓ better</span> : <span className="down">✗</span>}</td></tr>)}</tbody></table></div>}
    {row.fade && row.fade.days > 0 && <p className={`pm-say ${row.fade.faded ? "warn" : ""}`} data-fade={row.fade.faded ? "1" : "0"}>{row.fade.faded
      ? `Fading lately: on the last ${row.fade.days} days (from ${row.fade.from}) compounding had a lower Kelly (${row.fade.kelly} vs ${row.fade.fixed_kelly}) and a deeper fall (${row.fade.dd_pct} % vs ${row.fade.fixed_dd_pct} %) than no compounding.`
      : `Not fading: on the last ${row.fade.days} days compounding still did as well or better than no compounding (Kelly ${row.fade.kelly} vs ${row.fade.fixed_kelly}).`}</p>}
  </div>);
}
function CompResearch({ res, pid, active, onFound, onUse, onShow }) {
  const [meta, setMeta] = useState(null), [list, setList] = useState(null), [aim, setAim] = useState("safest"), [depth, setDepth] = useState("1 lakh"), [cur, setCur] = useState(null);
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false), [msg, setMsg] = useState(""), [open, setOpen] = useState(null);
  const [kind, setKind] = useState("funded"), [saved, setSaved] = useState(null), [sid, setSid] = useState("");
  useEffect(() => { if (active) api(`/api/portfolios/${pid}/compound/saved`).then(r => { setSaved(r); setSid(r.active ? String(r.active) : ""); }).catch(() => {}); },
    [active, list && list.items.length]);                         // fresh each time the tab opens (a strategy saved in Build your own shows at once)
  const loadList = () => api(`/api/portfolios/${pid}/compound/research`).then(r => { setList(r); return r; });
  useEffect(() => { api("/api/portfolios/compound/meta").then(setMeta).catch(e => setErr(e.message)); loadList().then(r => { const d = r.items.find(x => x.status === "done" && !x.stale); if (d) open_(d.id, r); }).catch(e => setErr(e.message)); }, []);
  const running = list && list.items.find(x => ["queued", "running"].includes(x.status));
  useEffect(() => { if (!running) return; const t = setInterval(() => loadList().then(r => { const x = r.items.find(i => i.id === running.id); if (x && x.status === "done") open_(x.id, r); }).catch(() => {}), 2000);
    return () => clearInterval(t); }, [running && running.id]);
  const open_ = async (rid, L_ = list) => { try { const r = await api(`/api/portfolios/${pid}/compound/research/${rid}`); setCur(r); setOpen(null);
    if (r.result) { const old = L_ && L_.fp && r.job.fp !== L_.fp; onFound({ ...r.result, id: r.id, stale: old, rows: r.result.rows.map(x => ({ ...x, name: old ? `${x.name} (older P&L)` : x.name })) }); } } catch (e) { setErr(e.message); } };
  const start = async improve => {
    setErr(""); setBusy(true);
    try { await api(`/api/portfolios/${pid}/compound/research`, { method: "POST", json: { aim, kind, budget: meta.budgets[depth], improve: !!improve, ...(improve && sid ? { sid: +sid } : {}) } }); await loadList(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const stop = async () => { try { await api(`/api/bt/runs/${running.id}`, { method: "POST", json: { action: "cancel" } }); await loadList(); } catch (e) { setErr(e.message); } };
  const save = async (S, name) => {
    setMsg(""); setErr("");
    try { await api(`/api/portfolios/${pid}/compound/test`, { method: "POST", json: { strategy: { ...S, name }, save: true } }); setMsg(`Saved “${name}” as your compound strategy — choose “My strategy” when you deploy.`); }
    catch (e) { setErr(e.message); }
  };
  if (!meta || !list) return err ? <div className="err">{err}</div> : <p className="muted">Loading…</p>;
  const last = list.items.find(x => x.status === "done");
  const R = cur && cur.result, stale = cur && list.fp && cur.job.fp !== list.fp;
  const rowOf = (r, i, saved) => <React.Fragment key={r.key}><tr data-row={r.key} className={`click ${open === r.key ? "on" : ""} ${saved ? "pm-saved" : ""}`} onClick={() => r.proof && setOpen(open === r.key ? null : r.key)}>
    <td>{saved ? "yours" : i + 1}</td><td className="pm-words">{r.words}</td>
    <td className={`num ${r.hist.profit >= 0 ? "up" : "down"}`}>{rs(r.hist.end)}<small className="pm-what">{r.hist.ret_pct >= 0 ? "+" : ""}{r.hist.ret_pct} %</small></td>
    <td className="num">{r.hist.dd_pct} %<small className="pm-what">bad year {r.boot.dd95} %</small></td><td className="num">{r.hist.kelly != null ? r.hist.kelly : "—"}</td>
    <td className="num">{r.hist.chg_month != null ? r.hist.chg_month : "—"}</td>
    {r.proof ? <td className={`num ${r.proof.passed >= r.proof.of - 1 ? "up" : r.proof.passed >= r.proof.of / 2 ? "" : "down"}`}><b>{r.proof.passed}/{r.proof.of}</b>{r.fade && r.fade.faded ? <small className="pm-what warn">fading lately</small> : null}</td>
      : <td className="num muted" title="Made before the proof existed — run the research again">—</td>}
    <td>{r.safe ? <span className="up">✓</span> : <span className="down">✗</span>}</td>
    <td className="pm-acts" onClick={e => e.stopPropagation()}>{!saved && i < 3 && <button type="button" className="lnk" onClick={onShow}>On the chart</button>}
      {!saved && <button type="button" className="lnk" data-use={r.key} onClick={() => onUse(r.strategy)}>Edit it</button>}
      {!saved && r.safe && <button type="button" className="lnk" data-save={r.key} onClick={() => save(r.strategy, `Research #${i + 1}`)}>Save as mine</button>}</td></tr>
    {open === r.key && r.proof && <tr className="pm-proof-row"><td colSpan={9}><Proof row={r}/></td></tr>}</React.Fragment>;
  return (<div id="pm-cres">
    <p className="muted pm-res-say">Lens finds the compound strategy for your aim: research → mutation → optimization over ~3,000 conditions on your P&L and their combinations, on the Rust engine —
      then each pick's proof against no compounding.{" "}
      <Info>The library: the P&L curve against every moving average (SMA, EMA, WMA, Hull, DEMA, TEMA), one average against another of any kind, averages rising or falling (against
      themselves N days ago), RSI, Stochastic RSI, CMO, ROC, momentum, TRIX, Z-score, MACD and PPO (histogram, line vs signal, rising), Bollinger %B / middle / lower, highest / lowest
      close, ADX, and Math — (fast − slow average) ÷ the curve, (the curve − its average) ÷ ATR. A strategy combines up to 3 to step up, 2 to step down, one rule on the account itself
      each side, the step sizes, a decent pace (at most one step up every 3 – 20 trading days) and the floor. It chooses on the first 70 % of your days only; the proof uses the whole
      history, the last 30 % it never saw, 4 separate periods and 1,000 made-up years. The floor, the cushion and whole lots of each quant stay on for every strategy.</Info></p>
    {last && last.stale && <p className="pm-say warn" id="pm-cres-stale">Your portfolio's P&L has changed since the last research ({new Date(last.created_at).toLocaleDateString("en-IN")}) — run it again
      for the new P&L. The earlier research stays below.</p>}
    <div className="pm-ctl">
      <div className="pm-field"><span className="pm-lab">What to research <Info>Profit-funded: it compounds only when its conditions hold AND the account pays for the bigger size (account ÷ the money
        one 1× needs: in trades + drawdown money + a buffer) — a little extra money, a few points; it de-compounds after a fall. By conditions: it steps the size up or down by a fixed amount
        whenever its conditions hold (the profit is not checked, only the safety rails).</Info></span>
        <div className="pm-choices wide" id="pm-cres-kind" role="radiogroup">{[["funded", "Profit-funded compound", "conditions met + the account pays for it"],
          ["steps", "Compound by conditions", "a fixed step up / down when the conditions hold"]].map(([k, t, sub]) =>
          <button key={k} type="button" role="radio" aria-checked={kind === k} className={`pm-choice ${kind === k ? "on" : ""}`} data-kind={k} onClick={() => setKind(k)}>{t}<small>{sub}</small></button>)}</div></div>
      <div className="pm-field"><span className="pm-lab">Aim <Info>{AIM_SAY[aim]} Only strategies safe by the rule count.</Info></span>
        <div className="pm-choices wide" id="pm-cres-aim" role="radiogroup">{Object.entries(meta.aims).map(([k, l]) => { const [t, sub] = l.split(" — ");
          return <button key={k} type="button" role="radio" aria-checked={aim === k} className={`pm-choice ${aim === k ? "on" : ""}`} data-aim={k} onClick={() => setAim(k)}>{t}{sub && <small>{sub}</small>}</button>; })}</div></div>
      <div className="pm-field"><span className="pm-lab">Depth <Info>How many compound strategies it tests in all — the time is this machine's own pace.</Info></span>
        <div className="pm-choices" id="pm-cres-depth" role="radiogroup">{Object.entries(meta.budgets).map(([k, v]) => <button key={k} type="button" role="radio" aria-checked={depth === k}
          className={`pm-choice ${depth === k ? "on" : ""}`} data-depth={k} onClick={() => setDepth(k)}>{k[0].toUpperCase() + k.slice(1)}<small>{list.rate ? `about ${mins(v / list.rate)}` : `${n0(v)} strategies`}</small></button>)}</div></div>
      <div className="pm-ctl-go">{running ? <button type="button" className="sm" id="pm-cres-stop" onClick={stop}>Stop</button>
        : <><button type="button" className="primary sm" id="pm-cres-go" disabled={busy} onClick={() => start(false)}>{busy ? "Starting…" : "Run the research"}</button>
          {saved && saved.items.length > 0 && <span className="pm-improve"><span className="muted">or improve</span>
            <select id="pm-cres-sid" value={sid} onChange={e => setSid(e.target.value)}>{saved.items.map(x => <option key={x.id} value={x.id}>{x.name}{x.id === saved.active ? " (in use)" : ""}</option>)}</select>
            <button type="button" className="sm" id="pm-cres-improve" disabled={busy} onClick={() => start(true)}
              title="Starts from this saved strategy: its own conditions join the library, the search grows from it, and it is shown next to the picks">Improve this one</button></span>}</>}</div>
    </div>
    {running && <div className="pm-rprog" id="pm-cres-prog"><div className="pm-prog"><i style={{ width: `${Math.round(100 * (running.progress || 0))}%` }}/></div><small className="muted">{running.message || "Waiting for the engine…"}</small></div>}
    {err && <div className="err" id="pm-cres-err">{err}</div>}{msg && <p className="up" id="pm-cres-msg">{msg}</p>}
    {list.items.length > 0 && <div className="pm-row"><label className="pm-opt">Research <select id="pm-cres-list" value={cur ? cur.id : ""} onChange={e => e.target.value && open_(+e.target.value)}>
      <option value="">…</option>{list.items.map(x => <option key={x.id} value={x.id} disabled={x.status !== "done"}>{new Date(x.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })} ·
        {" "}{x.kind === "steps" ? "By conditions" : "Profit-funded"} · {meta.aims[x.aim] || x.aim}{x.improve ? ` · improving “${x.seed_name || "yours"}”` : ""} · {x.status === "done" ? `${n0(x.tested)} tested` : x.status}{x.stale ? " · older P&L" : ""}</option>)}</select></label>
      {cur && !running && <button type="button" className="lnk danger" id="pm-cres-del" onClick={async () => { if (!window.confirm("Delete this research? Its picks go with it; saved strategies stay.")) return;
        try { await api(`/api/bt/runs/${cur.id}`, { method: "POST", json: { action: "delete" } }); setCur(null); onFound(null); await loadList(); } catch (e) { setErr(e.message); } }}>Delete this research</button>}</div>}
    {R && <div id="pm-cres-out">
      {stale && <p className="pm-say warn" id="pm-cres-old">Made on an older P&L of this portfolio — kept for reference; run it again for today's.</p>}
      {!(R.v >= 3) && <p className="pm-say warn" id="pm-cres-v1">Made with an earlier version of the research — it let some quants grow past their market's fill while
        others were held back, and used an older Kelly. Not shown on the chart; run the research again for today's.</p>}
      <p className={`pm-say ${R.rows[0] && R.rows[0].safe ? "" : "down"}`} id="pm-cres-verdict"><b>{R.verdict}</b></p>
      <div className="pm-journey" id="pm-cres-journey">{R.journey.map((j, i) => <span key={i}><b>{{ research: "Research", mutation: "Mutation", optimize: "Optimize" }[j.step]}{j.round ? ` ${j.round === "final" ? "· final" : j.round}` : ""}</b>
        {n0(j.tested)} tested{j.generations ? ` · ${j.generations} generations` : ""}</span>)}<span><b>Proof</b>{R.rows.length} finalists against no compounding</span>
        <small className="muted">{n0(R.tested)} strategies in {mins(R.seconds)} on the {R.engine === "rust" ? "Rust" : "Python"} engine{R.library ? ` · a library of ${n0(R.library.up + R.library.down)} conditions` : ""}
          {R.fixed ? ` · no compounding: worst fall ${R.fixed.hist.dd_pct} %, Kelly ${R.fixed.hist.kelly}, bad year ${R.fixed.boot.dd95} %` : ""}</small></div>
      <div className="tw"><table className="t" id="pm-cres-t"><thead><tr><th>#</th><th>The strategy</th><th className="num">End</th><th className="num">Worst fall</th><th className="num">Kelly (out of 5)</th>
        <th className="num">Changes a month</th><th className="num">Proof <Info>Of 7 checks against no compounding: less fall, a higher Kelly and a higher end on the real history; held on the days
          the search never saw; better in most of 4 periods; a bad year's fall no deeper; safe in 1,000 made-up years. Click a row for each line.</Info></th><th>Safe?</th><th/></tr></thead>
        <tbody>{R.rows.map((r, i) => rowOf(r, i, false))}{R.saved && rowOf(R.saved, 0, true)}</tbody></table></div>
    </div>}
  </div>);
}

// your compound strategy (engine/pfcomp.py Custom): conditions on the account's own curve — any close-price indicator of the catalogue
const OP_TXT = { ">": "is above", "<": "is below", ">=": "is at least", "<=": "is at most", crosses_above: "crosses above", crosses_below: "crosses below" };
const IND_GROUPS = [["Moving averages", ["sma", "ema", "wma", "hma", "dema", "tema"]], ["Bands and channels", ["bb", "hh", "ll"]],
  ["Momentum", ["rsi", "stochrsi", "cmo", "roc", "mom", "trix", "zscore", "macd", "ppo"]], ["Use the day's loss too", ["atr", "adx"]]];
const MATH_TXT = { "+": "+", "-": "−", "*": "×", "/": "÷" };
const parseOp = (v, cat) => {
  if (typeof v === "number") return { k: "num", n: v };
  if (v && typeof v === "object" && v.math) return { k: "math" };
  const [h0, ago] = String(v).split("#"), [head, out] = h0.split("@"), [k, ...ps] = head.split(":");
  if (!cat[k]) return { k };
  return { k, ps: cat[k].p.map((d, i) => (ps[i] != null && ps[i] !== "" ? +ps[i] : d[4])), out: out || Object.keys(cat[k].outs)[0], ago: +(ago || 0) };
};
const textOp = (o, cat) => {
  if (o.k === "num") return o.n;
  if (!cat[o.k]) return o.k;
  const first = Object.keys(cat[o.k].outs)[0];
  return o.k + o.ps.map(p => `:${p}`).join("") + (o.out && o.out !== first ? `@${o.out}` : "") + (o.ago ? `#${o.ago}` : "");
};
// one value of a condition (owner 2026-12-18: "the combination of the indicators as well as Math"): the account's own values, any indicator with its
// settings, output and "days ago", a number, or Math — A + − × ÷ B, each side again any value (3 levels deep)
function Operand({ meta, v, onChange, allowNum, depth = 0 }) {
  const cat = meta.cat, o = parseOp(v, cat);
  const pick = t => onChange(t === "num" ? 0 : t === "math" ? { math: ["curve", "-", "ema:20"] } : cat[t] ? textOp({ k: t, ps: cat[t].p.map(d => d[4]), out: Object.keys(cat[t].outs)[0], ago: 0 }, cat) : t);
  const kind = <select value={o.k} onChange={e => pick(e.target.value)} data-opnd="kind">
    {allowNum && <option value="num">a number</option>}
    {depth < 3 && <option value="math">Math (A + − × ÷ B)…</option>}
    <optgroup label="The account">{Object.entries(meta.operands).map(([kk, l]) => <option key={kk} value={kk}>{l}</option>)}</optgroup>
    {IND_GROUPS.map(([g, ks]) => <optgroup key={g} label={g}>{ks.filter(k => cat[k]).map(k => <option key={k} value={k}>{cat[k].name}</option>)}</optgroup>)}</select>;
  if (o.k === "math") {
    const [A, op, B] = v.math;
    return (<span className="pm-opnd pm-math" data-depth={depth}>{kind}<span className="pm-paren">(</span>
      <Operand meta={meta} v={A} allowNum depth={depth + 1} onChange={x => onChange({ math: [x, op, B] })}/>
      <select value={op} data-opnd="mop" onChange={e => onChange({ math: [A, e.target.value, B] })}>{Object.entries(MATH_TXT).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      <Operand meta={meta} v={B} allowNum depth={depth + 1} onChange={x => onChange({ math: [A, op, x] })}/><span className="pm-paren">)</span></span>);
  }
  return (<span className="pm-opnd">{kind}
    {cat[o.k] && cat[o.k].p.map((d, i) => <input key={d[0]} className="pm-n" inputMode="decimal" value={o.ps[i]} title={`${d[1]} (${d[2]} – ${d[3]})`} aria-label={d[1]}
      onChange={e => { const ps = [...o.ps]; ps[i] = e.target.value.replace(/[^\d.]/g, ""); onChange(textOp({ ...o, ps }, cat)); }}/>)}
    {cat[o.k] && Object.keys(cat[o.k].outs).length > 1 && <select value={o.out} onChange={e => onChange(textOp({ ...o, out: e.target.value }, cat))} data-opnd="out">
      {Object.entries(cat[o.k].outs).map(([kk, l]) => <option key={kk} value={kk}>{l}</option>)}</select>}
    {cat[o.k] && <label className="pm-ago" title="Its value this many trading days ago (0 = today) — e.g. EMA 20 above EMA 20 five days ago = rising">
      <input className="pm-n" inputMode="numeric" value={o.ago || 0} data-opnd="ago" onChange={e => onChange(textOp({ ...o, ago: Math.min(60, +e.target.value.replace(/\D/g, "") || 0) }, cat))}/> days ago</label>}
    {o.k === "num" && <input className="pm-n2" inputMode="decimal" value={v} onChange={e => onChange(+e.target.value.replace(/[^\d.-]/g, "") || 0)}/>}
  </span>);
}
function StrategyBuilder({ res, pid, load, onRow, onSaved, onShow }) {
  const [meta, setMeta] = useState(null), [S, setS] = useState(null), [row, setRow] = useState(res.compound.custom || null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [saved, setSaved] = useState("");
  useEffect(() => { api("/api/portfolios/compound/meta").then(m => { setMeta(m); setS((res.compound.custom && res.compound.custom.strategy) || m.presets.trend); }).catch(e => setErr(e.message)); }, []);
  const [sid, setSid] = useState(null);
  useEffect(() => { if (load && load.s) { setS({ ...load.s, name: load.s.name && load.s.name.startsWith("Research") ? `My ${load.s.name.toLowerCase()}` : load.s.name }); setSid(load.sid || null); setRow(null); setSaved(""); setFrom(null); } }, [load && load.n]);
  // "Edit a copy" of a default way (owner 2026-12-23: "click edit on the default one → the manual one, and I want to see its exact plan"): its exact
  // rules (Profit-funded with this portfolio's use of the profit), tested at once so its numbers show — they equal the Compare card's
  const [from, setFrom] = useState(null);
  useEffect(() => { if (load && load.key && meta && meta.presets[load.key]) {
    const p0 = meta.presets[load.key], s0 = { ...p0, ...(load.key === "funded" && load.use != null ? { use: load.use } : {}), name: `My ${p0.name.split(" — ")[0]}` };
    setS(s0); setSid(null); setRow(null); setSaved(""); setFrom({ key: load.key, name: p0.name.split(" — ")[0], use: s0.use });
    document.getElementById("pm-strat")?.scrollIntoView({ block: "start", behavior: "smooth" });
    go_(false, s0); } }, [load && load.n, !!meta]);
  if (!meta || !S) return err ? <div className="err">{err}</div> : null;
  const setRule = (side, i, r) => setS({ ...S, [side]: S[side].map((x, k) => (k === i ? r : x)) });
  const rules = side => (<div className="pm-rules">{S[side].map((r, i) => <div key={i} className="pm-rule" data-rule={`${side}-${i}`}>
    {i > 0 && <span className="pm-join">{side === "up" ? "and" : "or"}</span>}
    <Operand meta={meta} v={r.left} onChange={v => setRule(side, i, { ...r, left: v })}/>
    <select value={r.op} onChange={e => setRule(side, i, { ...r, op: e.target.value })}>{meta.ops.map(o => <option key={o} value={o}>{OP_TXT[o]}</option>)}</select>
    <Operand meta={meta} v={r.right} allowNum onChange={v => setRule(side, i, { ...r, right: v })}/>
    <button type="button" className="lnk" aria-label="Remove" onClick={() => setS({ ...S, [side]: S[side].filter((_, k) => k !== i) })}>Remove</button></div>)}
    {S[side].length < 6 && <button type="button" className="lnk" onClick={() => setS({ ...S, [side]: [...S[side], { left: "equity", op: ">", right: "ema:20" }] })}>+ Add a condition</button>}</div>);
  const kind = S.kind === "funded" ? "funded" : S.kind === "share" ? "share" : "steps";
  const fnum = k => e => setS({ ...S, [k]: e.target.value.replace(/[^\d.]/g, "") });
  const num = (k, lab) => <label className="pm-opt">{lab}<input className="pm-n2" inputMode="decimal" value={S[k]} onChange={e => setS({ ...S, [k]: +e.target.value.replace(/[^\d.]/g, "") || 0 })}/></label>;
  async function go_(save, strat) {
    setErr(""); setBusy(true); setSaved("");
    try {
      const r = await api(`/api/portfolios/${pid}/compound/test`, { method: "POST", json: { strategy: strat || S, save: !!save, ...(save === "over" && sid ? { sid } : {}) } }); setRow(r); onRow(r);
      if (save) { setSid(r.sid || sid); setSaved(`Saved${save === "over" ? " over “" + S.name + "”" : " as a new strategy"} — it is now “My strategy” for the deploy dialog and the Live portfolio card. All of them: “My compound strategies”.`); onSaved && onSaved(); }
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  return (<div className="pm-strat" id="pm-strat">
    {from && <p className="pm-say" id="pm-strat-from">A copy of the default <b>{from.name}</b>{from.key === "funded" ? ` (uses ${from.use} % of the profit)` : ""}, exactly as the Compare
      tab runs it — every rule and number below{busy ? " — testing it now" : ", tested: its result is the default's"}. Change anything and Test; the original stays as it is.</p>}
    <p className="muted pm-res-say">Your own rules, like a quant on your P&L: any indicator, one indicator against another, Math, and values N days ago. Test it — it gets the same proof
      as the research's picks and joins the Compare tab.</p>
    <div className="pm-row"><label className="pm-opt">Start from <select id="pm-strat-preset" value="" onChange={e => e.target.value && setS({ ...meta.presets[e.target.value] })}>
      <option value="">a ready-made one…</option>{Object.entries(meta.presets).map(([k, v]) => <option key={k} value={k}>{v.name}</option>)}</select></label>
      <label className="pm-opt">Name <input value={S.name || ""} maxLength={60} onChange={e => setS({ ...S, name: e.target.value })}/></label>
      <label className="pm-opt">The indicators read <select id="pm-strat-src" value={S.src || "account"} onChange={e => setS({ ...S, src: e.target.value })}>
        {Object.entries(meta.sources).map(([k, l]) => <option key={k} value={k}>{l}{k === "pnl" ? " (recommended)" : ""}</option>)}</select>
        <Info>Your P&L at the starting lots: the quants' own form, the same whatever the compounding does — a rule never reacts to its own sizing (and the
          research can test it by the crore). The compounded account: the first version's way, kept for strategies saved before. “The curve” in a condition is
          the line the indicators read.</Info></label></div>
    <div className="pm-kind" id="pm-strat-kind" role="radiogroup">{[["steps", "Compound by conditions", "Compound or de-compound by a fixed step when your conditions hold."],
      ["funded", "Profit-funded", "Every quant grows equally to the size the account pays for — a little extra money, a few points. Cuts the size after a fall."],
      ["share", "Share of the profit", "Safe / Balanced / Aggressive's rule with your numbers: reinvest a share of the profit, a brake after a fall, a protected floor."]].map(([k, t, sub]) =>
      <button key={k} type="button" role="radio" aria-checked={kind === k} className={`pm-choice ${kind === k ? "on" : ""}`} data-kind={k}
        onClick={() => setS({ ...S, kind: k, ...(k === "funded" ? { buffer: S.buffer ?? 10, dd_at: S.dd_at ?? 20, dd_more: S.dd_more ?? 10, cut: S.cut ?? 50, down_on: S.down_on ?? true, use: S.use ?? 100 } : {}),
          ...(k === "share" ? { reinvest: S.reinvest ?? 75, brake: S.brake ?? 40, floor: S.floor ?? 75, up_by: 0.25, every: S.every || 5 } : {}) })}>{t}<small>{sub}</small></button>)}</div>
    {kind === "share" ? <div className="pm-fund" id="pm-strat-share">
        <label className="pm-field"><span className="pm-lab">Reinvest</span><span><input className="pm-n2" inputMode="decimal" data-f="reinvest" value={S.reinvest} onChange={fnum("reinvest")}/> % of the profit</span>
          <small>Safe 50 · Balanced 75 · Aggressive 100 (10 – 100 %).</small></label>
        <label className="pm-field"><span className="pm-lab">Step up</span><span><input className="pm-n2" inputMode="decimal" data-f="up_by" value={S.up_by} onChange={e => setS({ ...S, up_by: +e.target.value.replace(/[^\d.]/g, "") || 0 })}/> × at a new high</span>
          <small>One step each time (¼ to 2, in ¼s).</small></label>
        <label className="pm-field"><span className="pm-lab">At most every</span><span><input className="pm-n2" inputMode="numeric" value={S.every} onChange={e => setS({ ...S, every: +e.target.value.replace(/\D/g, "") || 1 })}/> trading days</span>
          <small>The defaults wait 5.</small></label>
        <label className="pm-field"><span className="pm-lab">Brake</span><span><input className="pm-n2" inputMode="decimal" data-f="brake" value={S.brake} onChange={fnum("brake")}/> % of your limit</span>
          <small>A fall this big from the high halves the size until a new high (Safe 30 · Balanced 40 · Aggressive 50).</small></label>
        <label className="pm-field"><span className="pm-lab">Protected floor</span><span><input className="pm-n2" inputMode="decimal" data-f="floor" value={S.floor} onChange={fnum("floor")}/> % of your limit</span>
          <small>Never below your capital less this share of your limit; at it the portfolio stops (Safe 50 · Balanced 75 · Aggressive 100).</small></label>
      </div>
    : kind === "funded" ? <>
      <div className="pm-fund" id="pm-strat-fund">
        <label className="pm-field"><span className="pm-lab">Use of the profit</span><span><input className="pm-n2" inputMode="decimal" data-f="use" value={S.use ?? 100} onChange={fnum("use")}/> %</span>
          <small>100 = the whole profit. E.g. 80: when the conditions hold it checks the money there and grows only by what your capital + 80 % of the profit pays for (10 – 100 %).</small></label>
        <label className="pm-field"><span className="pm-lab">Buffer</span><span><input className="pm-n2" inputMode="decimal" data-f="buffer" value={S.buffer} onChange={fnum("buffer")}/> %</span>
          <small>Kept aside on top of the money in trades and a bad 3 months before any profit counts as spare (0 – 50 %).</small></label>
        <label className="pm-field"><span className="pm-lab">Grow at most every</span><span><input className="pm-n2" inputMode="numeric" value={S.every} onChange={e => setS({ ...S, every: +e.target.value.replace(/\D/g, "") || 1 })}/> trading days</span>
          <small>More extra money → a bigger step; never faster than this.</small></label>
        <div className="pm-field"><span className="pm-lab">De-compounding</span><div className="pm-seg" id="pm-strat-down">{[[true, "On"], [false, "Off"]].map(([v, l]) =>
          <button key={l} type="button" className={!!S.down_on === v ? "on" : ""} onClick={() => setS({ ...S, down_on: v })}>{l}</button>)}</div>
          <small>{S.down_on ? "Cuts the size when a fall from the high passes the level below, and again after each further step." : "Never cuts the size by a fall — only the floor and the safety cap act."}</small></div>
        {S.down_on && <>
          <label className="pm-field"><span className="pm-lab">Starts at a fall of</span><span><input className="pm-n2" inputMode="decimal" data-f="dd_at" value={S.dd_at} onChange={fnum("dd_at")}/> % of your limit</span>
            <small>The first cut (10 – 100 %).</small></label>
          <label className="pm-field"><span className="pm-lab">Again after every</span><span><input className="pm-n2" inputMode="decimal" data-f="dd_more" value={S.dd_more} onChange={fnum("dd_more")}/> % more</span>
            <small>While the fall goes on (5 – 100 %). A new high re-arms it.</small></label>
          <label className="pm-field"><span className="pm-lab">Each cut at least</span><span><input className="pm-n2" inputMode="decimal" data-f="cut" value={S.cut} onChange={fnum("cut")}/> % of the size</span>
            <small>Or down to what the money pays for, whichever is lower (5 – 75 %).</small></label></>}
      </div>
      <div className="pm-strat-g">
        <div><h5 className="pm-h5">Compound only when — all of these (optional) <Info>Leave empty to compound whenever the account pays for a bigger size. With conditions it compounds only on days they all hold.</Info></h5>{rules("up")}</div>
        <div><h5 className="pm-h5">Also de-compound when — any of these (optional)</h5>{rules("down")}</div>
      </div></>
    : <div className="pm-strat-g">
      <div><h5 className="pm-h5">Compound when — all of these <Info>Checked after each day's close. Compounding is also never more than the safety allows, and at most every “every” days.</Info></h5>{rules("up")}
        <div className="pm-row">{num("up_by", "by ×")}<label className="pm-opt">at most every<input className="pm-n2" inputMode="numeric" value={S.every} onChange={e => setS({ ...S, every: +e.target.value.replace(/\D/g, "") || 1 })}/> days</label></div></div>
      <div><h5 className="pm-h5">De-compound when — any of these</h5>{rules("down")}<div className="pm-row">{num("down_by", "by ×")}</div></div>
    </div>}
    <div className="pm-row">{num("min", "Size from ×")}{num("max", "to ×")}
      {kind !== "share" && <label className="pm-opt">Protected floor <select value={S.protect} onChange={e => setS({ ...S, protect: e.target.value })}>{Object.entries(meta.modes).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <Info>Always on, whatever your rules say: at the floor it stops; the size is capped so a bad 3 months can not cross it; never more money than the account.</Info></label>}
      <button type="button" className="sm" id="pm-strat-test" disabled={busy} onClick={() => go_(false)}>{busy ? "Testing…" : "Test on the history"}</button>
      {sid ? <><button type="button" className="primary sm" id="pm-strat-save" disabled={busy} onClick={() => go_("over")}>Save changes</button>
        <button type="button" className="sm" id="pm-strat-savenew" disabled={busy} onClick={() => go_("new")}>Save as new</button></>
        : <button type="button" className="primary sm" id="pm-strat-save" disabled={busy} onClick={() => go_("new")}>Save as my strategy</button>}</div>
    {err && <div className="err" id="pm-strat-err">{err}</div>}{saved && <p className="up" id="pm-strat-saved">{saved}</p>}
    {row && <div className="pm-strat-res" id="pm-strat-res"><b>{row.name}</b>: {rs(row.hist.end)} at the end ({row.hist.ret_pct >= 0 ? "+" : ""}{row.hist.ret_pct} %), worst fall {row.hist.dd_pct} %,
      lowest {row.hist.low_pct} % vs the start, compounded {row.hist.ups}× · de-compounded {row.hist.downs}×, up to {row.hist.f_max}× · 1,000 years: {row.boot.p_loss} % ended under the start,
      {" "}{row.boot.p_floor} % touched the floor · {row.safe ? <span className="up">✓ safe</span> : <span className="down">✗ not safe by the rule</span>}
      {" "}<button type="button" className="lnk" id="pm-strat-show" onClick={onShow}>See it next to the other ways</button>
      {row.proof && <Proof row={row}/>}</div>}
  </div>);
}

// every saved compound strategy of the portfolio (owner 2026-12-18: "the complete CRUD … a proper window to access the saved compound quant"):
// open in the builder, use it for “My strategy”, rename, duplicate, delete
function SavedWindow({ pid, onClose, onOpen, onActive }) {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [ren, setRen] = useState(null), [busy, setBusy] = useState(false);
  const load = () => api(`/api/portfolios/${pid}/compound/saved`).then(setD).catch(e => setErr(e.message));
  useEffect(() => { load(); const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, []);
  const act = async (x, action, extra = {}) => {
    if (action === "delete" && !window.confirm(`Delete “${x.name}”?${d.live.on && d.live.mode === "custom" && d.live.name === x.name ? " Live keeps the copy it started with until you change it." : ""}`)) return;
    setBusy(true); setErr("");
    try { const r = await api(`/api/portfolios/${pid}/compound/saved/${x.id}`, { method: "POST", json: { action, ...extra } }); setD({ ...d, items: r.items, active: r.active }); setRen(null);
      if (action === "use" || (action === "delete" && x.id === d.active)) {
        const a = r.items.find(y => y.id === r.active);
        if (a) { const t = await api(`/api/portfolios/${pid}/compound/test`, { method: "POST", json: { strategy: a.strategy } }); onActive(t); } else onActive(null);
      } }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="modal pm-saved-modal" role="dialog" aria-modal="true" aria-label="My compound strategies" id="pm-saved">
    <div className="modal-h"><h3>My compound strategies</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
    <div className="modal-b">
      {!d ? (err ? <div className="err">{err}</div> : <p className="muted">Loading…</p>) : !d.items.length ? <p className="muted" id="pm-saved-none">None saved yet — build one in “Build your own”, or save a pick of the Research.</p> : <>
        <p className="muted">“In use” is the one “My strategy” runs in the deploy dialog and the Live portfolio card.{d.live.on && d.live.mode === "custom" ? ` Live now runs “${d.live.name}”.` : ""} {d.items.length} of {d.max}.</p>
        <div className="pm-saved-list">{d.items.map(x => <div key={x.id} className={`pm-saved-row ${x.id === d.active ? "on" : ""}`} data-sid={x.id}>
          <div className="pm-saved-main">
            {ren && ren.id === x.id ? <span className="pm-saved-ren"><input autoFocus value={ren.name} maxLength={60} onChange={e => setRen({ ...ren, name: e.target.value })}
              onKeyDown={e => { if (e.key === "Enter") act(x, "rename", { name: ren.name }); if (e.key === "Escape") setRen(null); }}/>
              <button type="button" className="primary sm" disabled={busy} onClick={() => act(x, "rename", { name: ren.name })}>Save</button><button type="button" className="sm" onClick={() => setRen(null)}>Cancel</button></span>
              : <b>{x.name}</b>}
            <span className="pm-saved-tags">{x.id === d.active && <span className="chip tag">In use</span>}<span className="chip">{x.strategy.kind === "funded" ? "Profit-funded" : "By conditions"}</span>
              {x.sum && <span className={x.sum.safe ? "up" : "down"}>{x.sum.safe ? "✓ safe" : "✗ not safe"}</span>}</span>
            <small className="muted">{x.sum ? `ends ${rs(x.sum.end)} · worst fall ${x.sum.dd_pct} % · Kelly ${x.sum.kelly ?? "—"}${x.sum.proof ? ` · proof ${x.sum.proof[0]}/${x.sum.proof[1]}` : ""} · ` : ""}{x.saved_at ? `saved ${new Date(x.saved_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}` : "saved earlier"}</small></div>
          <div className="pm-saved-acts">
            <button type="button" className="sm" data-act="open" onClick={() => onOpen(x)}>Open</button>
            {x.id !== d.active && <button type="button" className="sm" data-act="use" disabled={busy} onClick={() => act(x, "use")}>Use</button>}
            <button type="button" className="lnk" data-act="rename" onClick={() => setRen({ id: x.id, name: x.name })}>Rename</button>
            <button type="button" className="lnk" data-act="duplicate" disabled={busy} onClick={() => act(x, "duplicate")}>Duplicate</button>
            <button type="button" className="lnk danger" data-act="delete" disabled={busy} onClick={() => act(x, "delete")}>Delete</button></div></div>)}</div></>}
      {err && d && <div className="err" id="pm-saved-err">{err}</div>}
    </div></div></div>);
}

function BetterMoment({ S }) {
  const st = S.states, pctOf = x => (st && st.base ? Math.round(100 * (x.mean - st.base) / Math.abs(st.base)) : 0);
  const sure = st.states.filter(x => x.sure);
  return (<div className="pm-when" id="pm-when"><p className="muted"><b>Is there a better moment to add size?</b> {sure.length ? `${sure.length} pattern${sure.length > 1 ? "s" : ""} stronger than luck`
    : "No pattern stronger than luck — grow by the rule, not by feel."}</p>
    <div className="tw"><table className="t" id="pm-states"><thead><tr><th>State of the profit curve at a close</th><th className="num">Times</th><th className="num">Next {st.h} days</th>
      <th className="num">vs any {st.h} days</th><th>More than luck?</th></tr></thead>
      <tbody>{st.states.map(x => <tr key={x.key} data-state={x.key} className={x.sure ? (x.vs === "better" ? "pm-good" : "pm-weak") : ""}><td>{x.name}</td><td className="num">{n0(x.n)}</td>
        <td className="num">{x.mean == null ? "—" : rs(x.mean)}</td><td className={`num ${x.mean == null ? "" : x.vs === "better" ? "up" : "down"}`}>{x.mean == null ? "too few" : `${pctOf(x) > 0 ? "+" : ""}${pctOf(x)} %`}</td>
        <td>{x.mean == null ? "" : x.sure ? <b className={x.vs === "better" ? "up" : "down"}>Yes — {x.vs === "better" ? "a good time to step up" : "hold, don't step up"}</b> : <span className="muted">no</span>}</td></tr>)}</tbody></table></div>
    <small className="muted">What the next {st.h} trading days earned after each state (at full size), against any {st.h} days ({rs(st.base)}); “more than luck” = 2,000 random sets of the same size
      earned this differently less than 1 time in 20. A bad 3 months at full size: {rs(S.bad_3m)}.</small></div>);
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
        res.quants.forEach((q, i) => { const r = runs[i]; if (r && r.status === "done") map[q.id] = { trades: r.trades || [], rid: r.id, s0: +(((r.strategy || {}).options || {}).slippage_pct) || 0 }; });
        const miss = res.quants.filter(q => !map[q.id]);
        if (live) setSt({ map, err: miss.length ? `Not read: ${miss.map(q => "Q" + q.id).join(", ")} (no finished run) — the charts leave them out.` : "" });
      } catch (e) { if (live) setSt({ map: null, err: e.message }); }
    })();
    return () => { live = false; };
  }, [ids]);
  return st;
}

// each quant's counted trades on the analysis's common days (illiquid out, as on a quant's page; a trade held overnight counts on its exit day) — at the
// analysis's slippage and, with "long and short share the capital", one side at a time (engine/pf.py slip / share_capital: the same rules)
const sideOf = t => { let d = 0; for (const l of t.legs || []) { const r = l.ref || [], b = l.action === "sell" ? -1 : 1; d += r[0] === "fut" ? b : r[3] === "CE" ? b : r[3] === "PE" ? -b : 0; } return Math.sign(d); };
const keyOf = (dix, hhmm) => dix * 1440 + (+String(hhmm || "00:00").slice(0, 2)) * 60 + (+String(hhmm || "00:00").slice(3, 5));
function buildBook(res, map, cfg) {
  const M = res.matrix, di = new Map(M.days.map((d, k) => [d, k])), all = [], oneSide = cfg ? cfg.share : !!(res.share && res.share.on);
  res.quants.forEach((q, i) => {
    const L = map[q.id];
    if (!L) return;
    const own = cfg ? cfg.slipQ[q.id] : (res.slippage_q || {})[q.id], dflt = cfg ? cfg.slip : res.slippage_pct;
    const pct = own != null && own !== "" ? +own : dflt != null && dflt !== "" ? +dflt : null;   // its own, else the portfolio's, else its backtest's
    const tr = pct == null ? L.trades : withSlippage(L.trades, pct, L.s0);
    for (const t of tr) {
      if (t.illiquid) continue;
      const xd = di.get(t.exit_day || t.day);
      if (xd == null) continue;
      const ed = di.has(t.day) ? di.get(t.day) : xd, a = keyOf(ed, t.entry_time);
      all.push({ t, i, xd, rid: L.rid, a, b: Math.max(a, keyOf(xd, t.exit_time)), side: sideOf(t) });
    }
  });
  all.sort((x, y) => x.a - y.a || x.i - y.i);
  const kept = [], open = { 1: -1, "-1": -1 };
  for (const e of all) {
    if (oneSide && e.side && open[-e.side] > e.a) continue;
    if (e.side) open[e.side] = Math.max(open[e.side], e.b);
    kept.push(e);
  }
  kept.sort((x, y) => x.xd - y.xd || String(x.t.exit_time || "").localeCompare(String(y.t.exit_time || "")) || x.i - y.i);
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
      <div className="pm-seg sm" id="pm-mx-view">{[["corr", "Correlation"], ["co", "Losing on the same day"]].map(([k, l]) =>
        <button key={k} type="button" className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>)}</div></div>
    <div className="tw pm-mx-tw"><table className="t pm-mx"><thead><tr><th/>{ord.map(j => <th key={j} className="num" title={q(j).name}>Q{q(j).id}</th>)}</tr></thead>
      <tbody>{ord.map((ja, a) => <tr key={ja}><th title={q(ja).name}><b>Q{q(ja).id}</b> <small>{q(ja).name}</small></th>
        {ord.map((jb, b) => <td key={jb} className="num" style={{ background: a === b ? "var(--s2)" : bg(M[a][b]) }}>
          {a === b ? "—" : view === "corr" ? M[a][b].toFixed(2) : `${Math.round(100 * M[a][b])}%`}</td>)}</tr>)}</tbody></table></div>
  </div>);
}
