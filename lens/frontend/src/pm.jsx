// The portfolio manager (owner 2026-12-02: "I had ~₹1 Cr … the huge lot quantity … within a fraction of a month I lost ~₹60 L … I was poor
// on diversification — all the money on 10 – 15 quants … I need an advanced portfolio manager, the best quant manager / research analyst:
// position size and scalability, even at ₹10 Cr or ₹100 Cr … I need to sleep in peace with your tool").
// /pm = saved portfolios · /pm/new · /pm/:id = the builder + the last analysis (engine/pm.py, bt_runs kind 'portfolio').
import React, { useEffect, useMemo, useState } from "react";
import { api, inrShort as rs, Info } from "./ui.jsx";
import { go } from "./app.jsx";
import { EquityChart, DrawdownChart, MonthlyPnl, SplitRow } from "./charts.jsx";
import { Metrics } from "./results.jsx";
import { summarize } from "./stats.js";

const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const n0 = v => v == null ? "—" : Math.round(v).toLocaleString("en-IN");
const DEF = { capital: 1e7, limitPct: 15, limitRs: null, months: 2, sure: 100, fill_pct: 10, window: 3 };
const STOP = { limit: "the loss limit", capital: "your capital", volume: "market volume", spread: "spreading the risk", impact: "price impact", losing: "lost money — no size" };
const VERDICT = {
  too_big: ["v-bad", "Your sizes can fall more than your maximum drawdown", "Bring them down to the recommended sizes before the next trade."],
  concentrated: ["v-wait", "Within your limit — but the quants win and lose together", "Spread the money over more independent quants; the list below shows which help."],
  ok: ["v-ok", "Your sizes stay within your maximum drawdown", "Keep to the rules at the end, and analyse again every month."],
  rethink: ["v-bad", "This portfolio did not make money over the common period", "Look again at the quants before trading them."],
};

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
        <p className="muted">Pick your quants and your capital. Lens sizes each quant so that a bad stretch stays within the maximum drawdown you can handle —
          and checks how many independent bets they really are, how much the market can fill, and what changes as the money grows.</p></div>
      <button type="button" className="primary" id="pm-new" onClick={() => go("/pm/new")}>+ New portfolio</button>
    </div>
    {err && <div className="err">{err}</div>}
    {!rows ? <p className="muted">Loading…</p> : !rows.length ? <div className="card empty" id="pm-empty">No portfolios yet — start one with “New portfolio”.</div> :
      <div className="card"><div className="tw"><table className="t" id="pm-list"><thead><tr><th>Portfolio</th><th className="num">Quants</th><th className="num">Capital</th>
        <th className="num">Maximum drawdown you can handle</th><th>Last analysis</th><th className="num">Loss limit used</th><th>Updated</th><th/></tr></thead>
        <tbody>{rows.map(p => { const v = VERDICT[p.verdict]; return <tr key={p.id} data-pm={p.id} className="click" onClick={() => go(`/pm/${p.id}`)}>
          <td><a href={`/pm/${p.id}`} onClick={e => { e.preventDefault(); e.stopPropagation(); go(`/pm/${p.id}`); }}><b>{p.name}</b></a></td>
          <td className="num">{p.quants.length}</td><td className="num">{rs(p.settings.capital)}</td>
          <td className="num">{rs(p.settings.limit)} · {p.settings.months} mo</td>
          <td>{p.run_status === "done" && v ? <span className={`pm-vchip ${v[0]}`}><i/>{v[1]}</span> : p.run_status ? <span className="muted">{p.run_status}</span> : <span className="muted">not analysed</span>}</td>
          <td className="num">{p.budget_used != null ? `${Math.round(p.budget_used)} %` : "—"}</td><td>{fmtD(p.updated_at)}</td>
          <td><button type="button" className="sm" onClick={e => { e.stopPropagation(); del(p); }}>Delete</button></td></tr>; })}</tbody></table></div></div>}
  </div>);
}

// ── one portfolio: the builder, then the analysis ──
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
  const body = () => ({ name: name.trim() || "My portfolio", quants: picks.map(x => ({ id: x.id, size: Math.max(0, Math.round(+x.size || 0)) })),
    settings: { capital: +set_.capital, limit: Math.round(limit), months: set_.months, sure: set_.sure, fill_pct: set_.fill_pct, window: set_.window } });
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
  // sizes = {quant id: units} (a quant not in it keeps its size); over = {capital, limit} typed in the sizing card
  const saveSizes = async (sizes, over) => {
    const np = picks.map(x => ({ ...x, size: sizes[x.id] != null ? sizes[x.id] : x.size }));
    setPicks(np);
    const b = body();
    if (over) { b.settings = { ...b.settings, capital: Math.round(over.capital), limit: Math.round(over.limit) }; setSet({ ...set_, capital: over.capital, limitRs: over.limit }); }
    try { await api(`/api/portfolios/${id}`, { method: "POST", json: { ...b, quants: np.map(x => ({ id: x.id, size: Math.max(0, Math.round(+x.size || 0)) })) } }); await load(); return true; }
    catch (e) { setErr(e.message); return false; }
  };
  // owner 2026-12-06 ("bring the option to eliminate some"): the unticked quants out of the portfolio, then a new analysis
  const removeQuants = async ids => {
    const np = picks.filter(x => !ids.includes(x.id));
    if (np.length < 2) { setErr("A portfolio needs at least two quants."); return; }
    setErr(""); setBusy(true); setPicks(np);
    try {
      await api(`/api/portfolios/${id}`, { method: "POST", json: { ...body(), quants: np.map(x => ({ id: x.id, size: Math.max(0, Math.round(+x.size || 0)) })) } });
      await api(`/api/portfolios/${id}/analyse`, { method: "POST", json: {} });
      await load();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  if (!isNew && !p) return <p className="muted">{err || "Loading…"}</p>;
  const res = p && p.run && p.run.status === "done" ? p.run.result : null;
  const fresh = res && JSON.stringify(res.quants.map(q => q.id).sort()) === JSON.stringify(picks.map(q => q.id).sort());
  return (<div className="pm">
    <div className="pm-head">
      <a href="/pm" onClick={e => { e.preventDefault(); go("/pm"); }} className="muted">← Portfolios</a>
      <h3 id="pm-name">{name}</h3>
      {!isNew && !edit && <button type="button" className="sm" id="pm-edit" onClick={() => setEdit(true)}>Change quants or settings</button>}
      {!isNew && !edit && <button type="button" className="primary sm" id="pm-again" disabled={busy || running} onClick={() => save(true)}>{running ? "Analysing…" : "Analyse again"}</button>}
    </div>
    {err && <div className="err" id="pm-err">{err}</div>}
    {(edit || isNew) && <Setup quants={quants} name={name} setName={setName} picks={picks} setPicks={setPicks} set_={set_} setSet={setSet} limit={limit}
      busy={busy} onGo={() => save(true)} onCancel={isNew ? null : () => { setEdit(false); load(); }}/>}
    {running && <div className="card c-pad pm-run" id="pm-running"><b>Analysing…</b> <span className="muted">{p.run_message || "waiting for the engine"}</span>
      <div className="pm-prog"><i style={{ width: `${Math.round(100 * (p.run_progress || 0))}%` }}/></div></div>}
    {p && p.run_status === "failed" && <div className="err" id="pm-failed">The analysis stopped: {p.run_message}</div>}
    {res && !running && <Report res={res} stale={!fresh} onSaveSizes={saveSizes} onRemove={removeQuants} busy={busy} picks={picks}/>}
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
        <div className="pm-sub">Your sizes now <Info>The size you trade each quant at today, as a multiple of the quant as built: 1 = its own lots, 3 = three times
          its lots. Lens compares your sizes with the ones it recommends.</Info></div>
        {!picks.length ? <p className="muted">Tick at least two quants.</p> : <div className="pm-chosen-l" id="pm-chosen">{picks.map(x => <div key={x.id} className="pm-ci" data-c={x.id}>
          <span><b>Q{x.id}</b> {byId[x.id] ? byId[x.id].name : ""}</span>
          <input type="number" min="0" max="1000000" value={x.size} aria-label={`Size of Q${x.id}`} onChange={e => setPicks(picks.map(y => y.id === x.id ? { ...y, size: e.target.value } : y))}/>
          <button type="button" className="x" aria-label="Remove" onClick={() => setPicks(picks.filter(y => y.id !== x.id))}>×</button></div>)}</div>}
      </div></div>
      <div className="pm-step"><b className="pm-n">3</b><div className="pm-money">
        <label className="fld"><span>Capital</span><input id="pm-cap" inputMode="numeric" value={capTxt} onChange={e => setSet({ ...set_, capital: +e.target.value.replace(/\D/g, "") || 0 })}/></label>
        <div className="pm-chips">{[[1e6, "10 L"], [2.5e6, "25 L"], [5e6, "50 L"], [1e7, "1 Cr"], [5e7, "5 Cr"], [1e8, "10 Cr"], [1e9, "100 Cr"]].map(([v, l]) =>
          <button key={l} type="button" className={`chip ${set_.capital === v ? "on" : ""}`} onClick={() => setSet({ ...set_, capital: v })}>₹{l}</button>)}</div>
        <div className="pm-sub">Maximum drawdown you can handle <Info>The biggest fall from your highest point that you could take — over the months chosen
          below — without panicking or changing your plan. Example: ₹15 L on ₹1 Cr means you accept seeing the account fall to ₹85 L from its best.
          Lens chooses the sizes so that a bad stretch stays within it — also in a rougher market, and with every quant's worst month at once.</Info></div>
        <div className="pm-row"><div className="seg">{[5, 10, 15, 20, 25].map(v => <button key={v} type="button" className={set_.limitRs == null && set_.limitPct === v ? "on" : ""}
          onClick={() => setSet({ ...set_, limitPct: v, limitRs: null })}>{v} %</button>)}</div>
          <span className="muted">=</span><input id="pm-limit" inputMode="numeric" className="pm-lim" value={Math.round(limit).toLocaleString("en-IN")}
            onChange={e => setSet({ ...set_, limitRs: +e.target.value.replace(/\D/g, "") || 0 })}/></div>
        <div className="pm-sub">Over</div>
        <div className="seg" id="pm-months">{[1, 2, 3].map(v => <button key={v} type="button" className={set_.months === v ? "on" : ""} onClick={() => setSet({ ...set_, months: v })}>{v} month{v > 1 ? "s" : ""}</button>)}</div>
        <div className="pm-sub">Safety level <Info>How rare a bad stretch your drawdown limit must still survive. Lens makes 10,000 possible futures from your
          quants' real days and checks the sizes against the worst ones. <b>Normal</b>: the limit holds in 19 of 20 bad stretches — the biggest sizes,
          and about once in 20 bad stretches it can be broken. <b>Careful</b> (recommended): 99 of 100. <b>Very careful</b>: 999 of 1,000 — the smallest
          sizes, for money you cannot afford to lose.</Info></div>
        <div className="seg" id="pm-sure">{[[20, "Normal (19 of 20)"], [100, "Careful (99 of 100)"], [1000, "Very careful (999 of 1,000)"]].map(([v, l]) => <button key={v} type="button" className={set_.sure === v ? "on" : ""} onClick={() => setSet({ ...set_, sure: v })}>{l}</button>)}</div>
        <div className="pm-sub">Market share per order <Info>The most of the market's traded quantity one order may take, spread over a few minutes. More than ~10 %
          moves the price against you. Lens reads the real traded quantity at every entry and exit of every trade.</Info></div>
        <div className="pm-row"><div className="seg" id="pm-fill">{[5, 10, 20].map(v => <button key={v} type="button" className={set_.fill_pct === v ? "on" : ""} onClick={() => setSet({ ...set_, fill_pct: v })}>{v} %</button>)}</div>
          <span className="muted">over</span><div className="seg" id="pm-win">{[1, 3, 5].map(v => <button key={v} type="button" className={set_.window === v ? "on" : ""} onClick={() => setSet({ ...set_, window: v })}>{v} min</button>)}</div></div>
      </div></div>
    </div>
    <div className="pm-foot">{!can && <small className="muted">{picks.length < 2 ? "Choose at least two quants." : limit > set_.capital ? "The loss limit can't be above the capital." : "Set the capital and the loss limit."}</small>}
      {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
      <button type="button" className="primary" id="pm-go" disabled={!can || busy} onClick={onGo}>{busy ? "Saving…" : "Save and analyse"}</button></div>
  </div>);
}

// ── the risk of any set of sizes, in the browser, from the stored matrix (the same rules and the same 10,000 made-up futures as engine/pm.py) ──
function riskOf(res, m, lim = res.settings.limit) {
  const M = res.matrix, D = M.days.length, Q = m.length, H = res.settings.days_in, sure = res.settings.sure;
  const s = new Float64Array(D), lo = new Float64Array(D);
  let money = 0;
  for (let t = 0; t < D; t++) {
    let a = 0, b = 0, c = 0;
    for (let i = 0; i < Q; i++) { if (!m[i]) continue; a += m[i] * M.pnl[t][i]; b += m[i] * M.low[t][i]; c += m[i] * M.money[t][i]; }
    s[t] = a; lo[t] = b; if (c > money) money = c;
  }
  const drop = idx => { let eq = 0, peak = 0, dd = 0; for (const t of idx) { const prev = eq; if (prev > peak) peak = prev; const tr = prev + lo[t]; if (peak - tr > dd) dd = peak - tr; eq += s[t]; } return dd; };
  const dds = M.starts.map(st => { const idx = []; for (const b of st) for (let k = 0; k < M.block && idx.length < H; k++) idx.push(Math.min(D - 1, b + k)); return drop(idx); });
  const q = (arr, p) => { const a = [...arr].sort((x, y) => x - y), pos = (a.length - 1) * p, f = Math.floor(pos), c = Math.min(a.length - 1, f + 1); return a[f] + (a[c] - a[f]) * (pos - f); };
  let worst = 0;
  for (let st = 0; st + H <= D; st++) { const idx = []; for (let k = 0; k < H; k++) idx.push(st + k); const d = drop(idx); if (d > worst) worst = d; }
  let profit = 0;
  for (let i = 0; i < Q; i++) profit += M.mu[i] * m[i] - M.impact[i] * Math.pow(Math.max(0, m[i]), 1.5);
  return { tail: q(dds, 1 - 1 / sure), chance: 100 * dds.filter(d => d >= lim).length / dds.length, worst, profit, money };
}

// ── the report ──
function Report({ res, stale, onSaveSizes, onRemove, busy, picks }) {
  const S = res.settings, lim = S.limit, Q = res.quants.length;
  const [tr, setTr] = useState(() => res.quants.map(q => q.size_rec)), [saved, setSaved] = useState(false), [sort, setSort] = useState("rec");
  // the top of the report (owner 2026-12-06: "my capital is ₹1 Cr — how much is used, how much is the buffer for the drawdown, first … the quant
  // graphs"): the ticked quants (inc) at the chosen sizes (view) — your capital, then the quant page's own charts and numbers
  const [inc, setInc] = useState(() => res.quants.map(() => true));
  const [cap, setCap] = useState(S.capital), [lim2, setLim2] = useState(S.limit);
  // owner 2026-12-06: "the same capital for both long and short … when a CE is in, no short trade enters — as a button"; "not the same quantity for
  // every quant — the lots in the best optimized way"
  const [share, setShare] = useState(false), [fillOn, setFillOn] = useState(true);
  const incKey = inc.join(",");
  const loaded = useQuantTrades(res);
  const bookAll = useMemo(() => (loaded.map ? buildBook(res, loaded.map, inc, share) : null), [loaded.map, incKey, share]);
  const resAll = useMemo(() => withPnl(res, bookAll), [bookAll]);
  const useAll = useMemo(() => useFnOf(res, bookAll, share), [bookAll, share]);
  const opt = useMemo(() => optSizes(resAll, inc, cap, lim2, useAll.peak, fillOn), [resAll, incKey, cap, lim2, fillOn, useAll]);
  const [view, setView] = useState(() => ({ key: "mine", label: "your sizes", sizes: res.quants.map(q => q.size_now) }));
  const eff = view.key === "opt" ? opt.sizes : view.sizes;
  const label = view.key === "opt" ? "optimized sizes" : view.label;
  const effKey = eff.join(",");
  const active = inc.map((x, i) => x && (+eff[i] || 0) > 0), actKey = active.join(",");
  const book = useMemo(() => (loaded.map ? buildBook(res, loaded.map, active, share) : null), [loaded.map, actKey, share]);
  const resX = useMemo(() => withPnl(res, book), [book]);
  const useX = useMemo(() => useFnOf(res, book, share), [book, share]);
  const combined = useMemo(() => (book ? scaledTrades(book, eff) : null), [book, effKey]);
  const S2 = useMemo(() => (combined ? summarize(combined, res.matrix.days) : null), [combined]);
  const byIdOf = arr => Object.fromEntries(res.quants.map((q, i) => [q.id, Math.max(0, Math.round(+arr[i] || 0))]));
  const live = useMemo(() => riskOf(res, tr.map(x => Math.max(0, +x || 0))), [res, tr.join(",")]);
  const v = VERDICT[res.verdict] || VERDICT.ok;
  const per = `1-in-${S.sure} ${S.months}-month`;
  const rows = res.quants.map((q, i) => ({ ...q, i })).sort((a, b) => sort === "rec" ? b.size_rec - a.size_rec || b.share_rec - a.share_rec
    : sort === "share" ? b.share_now - a.share_now : sort === "profit" ? b.profit_unit_year - a.profit_unit_year : a.id - b.id);
  const ladder = res.ladder || [];
  const firstFull = ladder.find(l => l.at_capacity.length);
  const out = res.quants.filter((q, i) => !inc[i]);
  return (<div className="pm-rep" id="pm-report">
    {stale && <div className="note" id="pm-stale">The quants changed since this analysis — press “Analyse again”.</div>}

    <CapitalPlan res={resX} inc={inc} sizes={eff} label={label} view={view} setView={setView} opt={opt} cap={cap} setCap={setCap} lim={lim2} setLim={setLim2}
      use={useX} book={book} bookAll={bookAll} share={share} setShare={setShare} fillOn={fillOn} setFillOn={setFillOn} loading={!loaded.map && !loaded.err}
      onSave={() => onSaveSizes(byIdOf(eff.map((x, i) => inc[i] ? x : 0)), { capital: cap, limit: lim2 })}/>

    <div className="card c-pad" id="pm-pnl">
      <div className="pm-sh"><h4>Profit and drawdown</h4><Info>The ticked quants' trades together, {label} — the same charts as a quant's own page: the cumulative
        profit on the days that traded, and below it how far it stood under its best (the drawdown cycles shaded) or each day's profit. Over the common period
        of the analysis, {fmtD(res.period.from)} → {fmtD(res.period.to)}; illiquid trades left out, as on a quant's page.</Info>
        <span className="chip tag" id="pm-pnl-at">{label}</span></div>
      <div className="pm-inc" id="pm-inc"><span className="muted">Quants in the portfolio <Info>Untick a quant to see the portfolio without it — your capital, the
        charts, the numbers, the correlation matrix and the sizing all follow at once. Nothing is saved until “Remove the unticked from this portfolio”.</Info></span>
        <button type="button" className="sm" id="pm-inc-all" onClick={() => setInc(res.quants.map(() => true))}>All</button>
        <button type="button" className="sm" id="pm-inc-none" onClick={() => setInc(res.quants.map(() => false))}>None</button>
        {!!out.length && <button type="button" className="sm" id="pm-inc-drop" disabled={busy || res.quants.length - out.length < 2}
          onClick={() => window.confirm(`Remove ${out.map(q => "Q" + q.id).join(", ")} from this portfolio and analyse again?`) && onRemove(out.map(q => q.id))}>
          Remove the unticked from this portfolio ({out.length})</button>}</div>
      <div className="pm-chips pm-inc-l">{res.quants.map((q, i) => <button key={q.id} type="button" data-inc={q.id} className={`chip ${inc[i] ? "on" : "off"}`} title={q.name}
        onClick={() => setInc(inc.map((x, k) => k === i ? !x : x))}><input type="checkbox" readOnly checked={inc[i]} tabIndex={-1}/> Q{q.id} <small>{q.name}</small></button>)}</div>
      {S2 ? <><EquityChart series={S2.equity}/><DrawdownChart drawdown={S2.drawdown} daily={S2.daily}/></>
        : <p className="muted" id="pm-pnl-wait">{loaded.err || "Loading the quants' trades…"}</p>}
      {S2 && loaded.err && <small className="muted">{loaded.err}</small>}
    </div>

    <StatsCard res={resX} inc={inc} sizes={eff} label={label} S2={S2}/>

    <PmQuants res={resX} inc={inc} setInc={setInc} sizes={eff} S2={S2} sides={bookAll ? bookAll.side : null}/>

    <div className="card c-pad"><Matrix res={resX} inc={inc}/></div>

    <Sizing res={resX} inc={inc} cap={cap} lim={lim2} opt={opt} use={useX} view={view} setView={setView}/>

    {S2 && <div className="card c-pad" id="pm-month-card"><div className="pm-sh"><h4>Profit and loss by month</h4><Info>All the ticked quants together, {label}: each month's
      profit — green for profit, red for loss, deeper = bigger. Click a month for its details.</Info></div><MonthlyPnl months={S2.months}/></div>}

    {S2 && <div className="card c-pad" id="pm-an"><div className="pm-sh"><h4>Transactions analytics</h4><Info>Hits and misses, and the profit of the winners against the
      loss of the losers — by quant, by year and by day of the week.</Info>
      <span className="legend"><i className="hit"/>Hit<i className="miss"/>Miss<i className="pro"/>Profit<i className="los"/>Loss</span></div>
      <div className="an-g">
        <div><h4>Quant</h4>{S2.by_case.map(([k, v]) => <SplitRow key={k} label={k} v={v}/>)}</div>
        <div><h4>Year</h4>{S2.by_year.map(([k, v]) => <SplitRow key={k} label={k} v={v}/>)}<h4>Day of week</h4>{S2.by_weekday.map(([k, v]) => <SplitRow key={k} label={k} v={v}/>)}</div>
      </div></div>}

    <h3 className="pm-deeper" id="pm-deeper">Deeper checks <Info>The bad-stretch risk from 10,000 made-up futures, other ways of sizing, stress tests,
      rules and growth — for all the quants of the analysis, whatever is unticked above.</Info></h3>
    <div className={`card c-pad opt-verdict ${v[0]}`} id="pm-verdict" data-verdict={res.verdict}>
      <div className="opt-v1"><span className="opt-dot"/><b>{v[1]}</b><span className="muted">{v[2]}</span></div>
      <ul className="opt-checks" id="pm-checks">{res.checks.map((c, k) => <li key={k} className={c.ok ? "ok" : "no"}><i>{c.ok ? "✓" : "✗"}</i><span>{c.text}</span></li>)}</ul>
      <small className="muted">{res.period.days} common trading days, {fmtD(res.period.from)} → {fmtD(res.period.to)} · backtest results are not a promise of future returns.</small>
    </div>
    <div className="ins-row" id="pm-tiles">
      <div className="ins"><span>Maximum drawdown you can handle <Info>The biggest fall from your highest point you accept over the months you chose, as you set it. Every size below is chosen so that this is not passed — in the made-up futures, in a rougher market and in the worst months together.</Info></span><b>{rs(lim)}</b><small>over {S.months} month{S.months > 1 ? "s" : ""} · safety: {S.sure === 100 ? "careful (99 of 100)" : S.sure === 20 ? "normal (19 of 20)" : "very careful (999 of 1,000)"}</small></div>
      <div className={`ins ${res.now.tail > lim || (res.now.rough || 0) > lim ? "t-bad" : "t-ok"}`}><span>At your sizes <Info>The loss of a bad stretch (1 in N, the months you chose) at the sizes you trade now, and the profit a year they made. Red when it is above your limit.</Info></span><b>{rs(res.now.tail)}</b>
        <small>{per} loss · {rs(res.now.profit_year)} a year</small></div>
      <div className="ins t-ok"><span>At the recommended sizes <Info>The same loss and profit at the sizes this analysis recommends — the most profit it found within your limit, capital and what the market can fill.</Info></span><b>{rs(res.rec.tail)}</b><small>{per} loss · {rs(res.rec.profit_year)} a year</small></div>
      <div className={`ins ${res.eff_bets >= Math.min(6, 0.6 * Q) ? "t-ok" : "t-wait"}`}><span>Independent bets <Info>How many unrelated quants your portfolio really behaves like. 10 quants that win and lose on the same days are close to 1 bet — sizing all of them up multiplies one risk.</Info></span><b>{res.eff_bets.toFixed(1)} <small>of {Q}</small></b>
        <small>{res.groups.length} groups that win and lose together</small></div>
    </div>

    <div className="card c-pad" id="pm-sizes">
      <div className="pm-sh"><h4>Sizes</h4><Info>Recommended = the most profit for each unit of added risk, within your loss limit (also in a rougher market and with every
        quant's worst month at once), your capital, what the market can fill, and with no quant above 20 % and no group above 35 % of the risk. Change
        “Try” to see the risk at once.</Info>
        <div className="seg sm">{[["rec", "Recommended first"], ["share", "Most risk now"], ["profit", "Most profit"], ["id", "Q id"]].map(([k, l]) => <button key={k} type="button" className={sort === k ? "on" : ""} onClick={() => setSort(k)}>{l}</button>)}</div></div>
      <div className="pm-live" id="pm-live"><span>With the sizes in “Try”: <Info>Worked out in your browser from the same 10,000 made-up futures: the bad-stretch loss (1 in N over your months), the chance a stretch costs your limit or more, the worst such stretch that really happened, the profit a year, and the most premium tied up on one day.</Info></span><b className={live.tail > lim ? "bad" : ""}>{per} loss {rs(live.tail)}</b>
        <span>chance of losing {rs(lim)}: {live.chance.toFixed(1)} %</span><span>worst {S.months} months in history {rs(live.worst)}</span><span>{rs(live.profit)} a year</span><span>busiest day ties up {rs(live.money)}</span>
        <span className="pm-live-b"><button type="button" className="sm" id="pm-try-rec" onClick={() => setTr(res.quants.map(q => q.size_rec))}>Recommended</button>
          <button type="button" className="sm" id="pm-try-now" onClick={() => setTr(res.quants.map(q => q.size_now))}>Mine</button>
          <button type="button" className="sm" onClick={() => setTr(res.quants.map(q => Math.floor(q.size_rec / 2)))}>Half</button>
          <button type="button" className="primary sm" id="pm-save-sizes" onClick={async () => { if (await onSaveSizes(byIdOf(tr))) setSaved(true); }}>Make these my sizes</button>
          {saved && <small className="muted">Saved — analyse again to see the full report for them.</small>}</span></div>
      <div className="tw pm-tw"><table className="t pm-t"><thead><tr><th>Quant</th><th className="num">Yours <Info>Your size now, in units: 1 unit = the quant exactly as built (its own lots).</Info></th><th className="num">Recommended <Info>The size this analysis recommends for each quant.</Info></th><th className="num">Try <Info>Type any sizes: the risk line above, the profit and drawdown chart and nothing else change at once — nothing is saved until “Make these my sizes”.</Info></th>
        <th className="num">Market can fill <Info>Units that fit the market's traded quantity on 9 of 10 trades, at your market share per order. 1 unit = the quant as built.</Info></th>
        <th>Stops at <Info>What stopped the recommended size from going higher: your loss limit, your capital, what the market can fill, spreading the risk, the price impact of bigger orders, or the quant lost money.</Info></th><th className="num">Risk share yours → rec. <Info>Each quant's share of the portfolio's bad-stretch loss, at your sizes → at the recommended sizes. One quant above 20 % means the portfolio leans on it.</Info></th><th className="num">Profit a year (1 unit) <Info>What one unit of the quant made a year on average over the common period.</Info></th><th className="num">Worst month (1 unit) <Info>The deepest fall of one unit within one month in the history — at 5 units, five times this.</Info></th></tr></thead>
        <tbody>{rows.map(q => <tr key={q.id} data-q={q.id} className={q.faded ? "pm-faded" : ""}>
          <td><a href={`/quants/${q.id}`} onClick={e => { e.preventDefault(); go(`/quants/${q.id}`); }}><b>Q{q.id}</b> {q.name}</a><small className="pm-what">{q.what}{q.faded ? " · faded lately" : ""}</small></td>
          <td className="num">{q.size_now}</td><td className="num"><b>{q.size_rec}</b></td>
          <td className="num"><input className="pm-try" type="number" min="0" value={tr[q.i]} aria-label={`Try size for Q${q.id}`} onChange={e => setTr(tr.map((x, k) => k === q.i ? e.target.value : x))}/></td>
          <td className="num">{q.capacity == null ? "—" : n0(q.capacity)}{q.capacity != null && q.capacity < 1 ? <small className="pm-bad"> thin</small> : null}</td>
          <td><small>{STOP[q.stops_at] || q.stops_at}</small></td>
          <td className="num">{q.share_now.toFixed(1)} → {q.share_rec.toFixed(1)} %</td><td className="num">{rs(q.profit_unit_year)}</td><td className="num">{rs(q.worst_month_unit)}</td></tr>)}</tbody></table></div>
    </div>

    <Optimizer res={res} setTr={setTr}/>

    <div className="pm-two">
      <div className="card c-pad" id="pm-risk"><div className="pm-sh"><h4>How bad can it get</h4><Info>The deepest fall from a high within 1, 2 and 3 months: in 10,000 made-up futures
        built from your quants' real days (blocks of 10 days, all quants together), and the worst that really happened.</Info></div>
        <div className="tw"><table className="t"><thead><tr><th>Within</th><th className="num">1 in 20</th><th className="num">1 in 100</th><th className="num">1 in 1000</th><th className="num">Worst in history</th></tr></thead>
          <tbody>{["1", "2", "3"].map(k => { const a = res.now.by_months[k], b = res.rec.by_months[k]; return <React.Fragment key={k}>
            <tr><td><b>{k} month{k > 1 ? "s" : ""}</b> · yours</td><td className="num">{rs(a["1in20"])}</td><td className="num">{rs(a["1in100"])}</td><td className="num">{rs(a["1in1000"])}</td>
              <td className="num">{rs(a.worst_history)}{a.worst_when ? <small className="muted"> {fmtD(a.worst_when[0])}</small> : null}</td></tr>
            <tr className="pm-rec-r"><td>recommended</td><td className="num">{rs(b["1in20"])}</td><td className="num">{rs(b["1in100"])}</td><td className="num">{rs(b["1in1000"])}</td>
              <td className="num">{rs(b.worst_history)}{b.worst_when ? <small className="muted"> {fmtD(b.worst_when[0])}</small> : null}</td></tr></React.Fragment>; })}</tbody></table></div>
      </div>
      <div className="card c-pad" id="pm-curve"><div className="pm-sh"><h4>More size, more risk</h4><Info>The recommended sizes × 0.25 … × 4: the profit a year (after the price impact of
        bigger orders) and the {per} loss. Past a point the loss grows faster than the profit — that is where lot size stops helping.</Info></div>
        <CurveChart curve={res.curve} limit={lim}/></div>
    </div>

    <div className="card c-pad" id="pm-div"><div className="pm-sh"><h4>Diversification</h4><Info>How alike the quants' daily profits are (correlation, −1 … 1). Groups = quants that win and lose
      on the same days. Independent bets = how many unrelated quants they behave like.</Info></div>
      <div className="pm-div">
        <div className="pm-groups">{res.groups.map((g, k) => <div key={k} className="pm-g" data-g={k}><b>{g.label}</b>
          <small>{g.members.length} quant{g.members.length > 1 ? "s" : ""}{g.members.length > 1 ? ` · move together ${Math.round(100 * g.avg_corr)} %` : ""}</small>
          <div className="pm-gbar" title={`risk share: yours ${g.share_now} % · recommended ${g.share_rec} %`}><i style={{ width: `${Math.max(0, Math.min(100, g.share_now))}%` }}/><em style={{ left: `${Math.max(0, Math.min(100, g.share_rec))}%` }}/></div>
          <small className="muted">risk share: yours {g.share_now} % · recommended {g.share_rec} %</small>
          <details><summary>Quants</summary><ul>{g.names.map((n, j) => <li key={j}>Q{g.members[j]} {n}</li>)}</ul></details></div>)}</div>
      </div>
    </div>

    <div className="pm-two">
      <div className="card c-pad" id="pm-stress"><div className="pm-sh"><h4>Stress tests at the recommended sizes</h4><Info>The recommended sizes in bad conditions: every quant's worst month at once, a rougher market (every loss 1.5× bigger), fills 0.5 % worse, and the last 6 months only. ✓ = still within your limit.</Info></div>
        {res.stress.map(s => <div key={s.key} className={`pm-st ${s.ok ? "ok" : "no"}`} data-st={s.key}><div><b>{s.name}</b>
          <small>{s.key === "together" ? "the loss" : `${per} loss`} {rs(s.loss)}{s.profit_year != null ? ` · ${rs(s.profit_year)} a year` : ""}</small></div>
          <div className="pm-sbar"><i style={{ width: `${Math.min(100, 100 * s.loss / lim / 1.5)}%` }}/><em style={{ left: `${100 / 1.5}%` }} title="your limit"/></div>
          <span>{s.ok ? "✓ within" : "✗ above"}</span></div>)}
      </div>
      <div className="card c-pad" id="pm-rules"><div className="pm-sh"><h4>Rules to sleep with</h4><Info>Simple rules worked out from these numbers that keep a bad stretch from becoming a disaster — the lesson of sizing up too fast.</Info></div>
        <ol className="pm-rules">
          <li><b>The monthly brake:</b> if the portfolio is down {rs(res.rules.brake)} in a month, halve every size until it makes a new high.</li>
          <li><b>Each quant's stop:</b> pause a quant when its fall from its own high passes the amount below — far beyond what its history says is normal.
            <details><summary>Show the amounts</summary><ul className="pm-pause">{res.rules.quants.map(r => { const q = res.quants.find(x => x.id === r.id);
              return <li key={r.id}>Q{r.id} {q ? q.name : ""}: <b>{rs(r.pause_at)}</b></li>; })}</ul></details></li>
          <li><b>Analyse again</b> every month, after a quant changes, and before adding money.</li>
          <li><b>Size up slowly:</b> never more than the recommended sizes; after a new high, at most a quarter more at a time.</li>
        </ol></div>
    </div>

    <div className="card c-pad" id="pm-scale"><div className="pm-sh"><h4>As the money grows</h4><Info>The same rules at ₹1 Cr … ₹100 Cr (your loss limit as the same share of the capital).
      When quants reach what the market can fill, more money only waits idle.</Info></div>
      <div className="tw"><table className="t" id="pm-ladder"><thead><tr><th>Capital</th><th className="num">Profit a year <Info>The profit a year at this capital, after the extra price paid by bigger orders.</Info></th><th className="num">Return <Info>Profit a year ÷ the capital.</Info></th><th className="num">Price impact <Info>The part of the profit lost because bigger orders move the price — it grows faster than the size.</Info></th>
        <th className="num">Busiest day uses <Info>The share of the capital tied up in premiums on the busiest day of the history.</Info></th><th className="num">{per} loss</th><th>At the market's limit <Info>Quants already trading as much as the market can fill at this capital — more money for them only waits idle.</Info></th></tr></thead>
        <tbody>{ladder.map(l => <tr key={l.capital}><td><b>{rs(l.capital)}</b></td><td className="num">{rs(l.profit_year)}</td><td className="num">{l.return_pct} %</td>
          <td className="num">{l.impact_pct} % of profit</td><td className="num">{l.money_peak_pct} %</td><td className="num">{rs(l.tail)}</td>
          <td><small>{l.at_capacity.length ? `${l.at_capacity.length} quant${l.at_capacity.length > 1 ? "s" : ""}` : "none"}</small></td></tr>)}</tbody></table></div>
      <ul className="pm-scale-say">
        {firstFull && <li>From <b>{rs(firstFull.capital)}</b>, {firstFull.at_capacity.length} quant{firstFull.at_capacity.length > 1 ? "s" : ""} trade as much as the market can take — more money
          there only moves the price.</li>}
        {ladder.length > 1 && ladder[ladder.length - 1].return_pct < ladder[0].return_pct / 3 && <li>The return falls from {ladder[0].return_pct} % to {ladder[ladder.length - 1].return_pct} % as the
          money grows: these quants cannot use it. To scale, add quants on other markets — FINNIFTY, MIDCPNIFTY, SENSEX, stock options, MCX commodities.</li>}
        <li>Split each big order over a few minutes and two or three strikes near the one the quant picks; a quant that holds overnight is easier to size than one
          that exits at a stop in a thin minute.</li>
      </ul>
    </div>

    {!!res.add.length && <div className="card c-pad" id="pm-add"><div className="pm-sh"><h4>Quants worth adding</h4><Info>Your other finished quants that would lower the risk for each ₹ of
      profit the most, added at about a tenth of the risk. A quant that moves with the portfolio (correlation near 1) adds little.</Info></div>
      <div className="tw"><table className="t"><thead><tr><th>Quant</th><th className="num">Profit per unit of risk <Info>How much better the portfolio's profit for each rupee of bad-stretch loss gets with this quant added.</Info></th><th className="num">Moves with the portfolio <Info>Its correlation with the portfolio's daily profit: low = it adds a different kind of profit.</Info></th><th className="num">Adds a year <Info>The profit a year it would add at the size suggested.</Info></th></tr></thead>
        <tbody>{res.add.map(a => <tr key={a.id}><td><a href={`/quants/${a.id}`} onClick={e => { e.preventDefault(); go(`/quants/${a.id}`); }}><b>Q{a.id}</b> {a.name}</a><small className="pm-what">{a.what}</small></td>
          <td className="num">+{a.better_pct} %</td><td className="num">{Math.round(100 * a.corr)} %</td><td className="num">{rs(a.profit_year)}</td></tr>)}</tbody></table></div></div>}
  </div>);
}

// ── owner 2026-12-05 ("no correlation matrix … no cumulative drawdown graph … an (i) on every metric"): the matrix with names and numbers,
// "lose on the same day", and the profit + drawdown under water — from the report's day-by-day P&L, at the sizes in "Try" (they follow it) ──
function Matrix({ res, inc }) {
  const [view, setView] = useState("corr");
  const incKey = (inc || []).join(",");
  const all = !inc || inc.every(Boolean);
  const ord = all ? res.order : res.order.filter(j => inc[j]), P = res.matrix.pnl, D = P.length;
  const co = useMemo(() => ord.map(ja => ord.map(jb => {             // of the days either lost money, the share on which both did
    let both = 0, any = 0;
    for (let t = 0; t < D; t++) { const x = P[t][ja] < 0, y = P[t][jb] < 0; if (x || y) any++; if (x && y) both++; }
    return any ? both / any : 0;
  })), [res, incKey]);
  // the engine's matrix for all the quants; for a ticked subset the same correlation (pm.correlation = numpy's corrcoef) worked out here
  const corr = useMemo(() => all ? res.corr : ord.map(ja => ord.map(jb => ja === jb ? 1 : pearson(P, ja, jb))), [res, incKey]);
  const M = view === "corr" ? corr : co, q = j => res.quants[j];
  if (ord.length < 2) return <div id="pm-matrix"><div className="pm-sh"><h4>Correlation matrix</h4></div><p className="muted">Tick at least two quants.</p></div>;
  const bg = v => v >= 0 ? `color-mix(in srgb, var(--short) ${Math.round(75 * Math.min(1, v))}%, transparent)` : `color-mix(in srgb, var(--c1) ${Math.round(75 * Math.min(1, -v))}%, transparent)`;
  return (<div className="pm-mx-w" id="pm-matrix">
    <div className="pm-sh"><h4>{view === "corr" ? "Correlation matrix" : "Losing on the same day"}</h4>
      <Info>{view === "corr" ? <>How alike two quants' daily profits are, from −1 to 1. <b>Near 1</b> (red): they win and lose on the same days, so together they
        are almost one bigger bet — sizing both up multiplies the same risk. <b>Near 0</b>: unrelated, the falls of one are often covered by the other. <b>Below 0</b>
        (blue): one tends to win when the other loses. Ordered by group.</> : <>Of the days on which either quant lost money, the share on which <b>both</b> lost.
        The worst months come from quants that lose together, even when their overall correlation looks low. Above 50 % (dark red) is a warning.</>}</Info>
      <div className="seg sm" id="pm-mx-view">{[["corr", "Correlation"], ["co", "Losing on the same day"]].map(([k, l]) =>
        <button key={k} type="button" className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>)}</div></div>
    <div className="tw pm-mx-tw"><table className="t pm-mx"><thead><tr><th/>{ord.map(j => <th key={j} className="num" title={q(j).name}>Q{q(j).id}</th>)}</tr></thead>
      <tbody>{ord.map((ja, a) => <tr key={ja}><th title={q(ja).name}><b>Q{q(ja).id}</b> <small>{q(ja).name}</small></th>
        {ord.map((jb, b) => <td key={jb} className="num" style={{ background: a === b ? "var(--s2)" : bg(M[a][b]) }}
          title={a === b ? q(ja).name : `Q${q(ja).id} and Q${q(jb).id}: ${view === "corr" ? M[a][b].toFixed(2) : Math.round(100 * M[a][b]) + " % of losing days together"}`}>
          {a === b ? "—" : view === "corr" ? M[a][b].toFixed(2) : `${Math.round(100 * M[a][b])}%`}</td>)}</tr>)}</tbody></table></div>
    <small className="muted">{view === "corr" ? "Red = win and lose together · white = unrelated · blue = opposite" : "Darker = more of their losing days fall together"}</small>
  </div>);
}

// ── the portfolio optimizer (owner 2026-12-05: "less investment for better results … what the top quant companies use") — every way of sizing
// under the same rules, side by side; "Try these" puts its sizes in the Try column (the risk line, the chart and the drawdown follow) ──
const METHOD_INFO = {
  rupee: "The next unit goes to the quant that adds the most profit for each rupee it needs — the premium tied up on the busiest day plus the bad-stretch loss you must be able to sit through. Your aim: less money for more profit.",
  rec: "The sizes recommended above: the most profit for each unit of added risk.",
  equal: "The same number of units of every quant — the plain baseline every method should beat.",
  parity: "Risk parity (Maillard, Roncalli & Teïletche, 2010): each quant sized by the inverse of its day-to-day swing, so each brings about the same risk. Used by large funds to stop one strategy dominating.",
  hrp: "Hierarchical risk parity (López de Prado, 2016): quants that move together are grouped first, the risk is shared between the groups and then inside them. It does not trust the past correlations as much, so it tends to hold up better on new days.",
};
function Optimizer({ res, setTr }) {
  const o = res.optimizer, S = res.settings, lim = S.limit;
  if (!o) return null;
  const per = `1-in-${S.sure} ${S.months}-month`;
  return (<div className="card c-pad" id="pm-opt">
    <div className="pm-sh"><h4>Portfolio optimizer — less money for more profit</h4>
      <Info>Five ways of choosing the sizes, all held to the same rules as the recommended sizes: the {per} loss within your limit even in a rougher market,
        every quant's worst month together within it, the busiest day within 70 % of your capital, and what the market can fill. <b>Capital needed</b> = the
        premium tied up on the busiest day + the bad-stretch loss you must be able to sit through. <b>Later days</b>: each method was also chosen on the first
        part of the period only and then run on the last {o.split_days ? o.split_days[1] : "—"} days it never saw — a method that only fits the past shows it there.</Info></div>
    <div className="tw"><table className="t" id="pm-opt-t"><thead><tr><th>Method</th>
      <th className="num">Units · quants <Info>Total units (1 unit = a quant as built) and how many quants get a size.</Info></th>
      <th className="num">Capital needed <Info>Premium tied up on the busiest day + the {per} loss: the money this way of sizing really needs.</Info></th>
      <th className="num">Profit a year <Info>The average profit a year at these sizes over the whole period, after the price impact of bigger orders.</Info></th>
      <th className="num">Return on capital <Info>Profit a year ÷ capital needed. Higher = more profit for each rupee you put in.</Info></th>
      <th className="num">{per} loss <Info>The loss of a bad stretch at these sizes (1 in {S.sure}). Your limit: {rs(lim)}.</Info></th>
      <th className="num">Worst fall <Info>The deepest fall from a high that really happened in the period at these sizes.</Info></th>
      <th className="num">Later days <Info>Chosen on the first part only, run on the later days: the profit a year there and the worst fall there.</Info></th><th/></tr></thead>
      <tbody>{o.methods.map(m => { const u = m.unseen; return <tr key={m.key} data-m={m.key} className={m.key === o.best ? "pm-opt-best" : ""}>
        <td><b>{m.name}</b>{m.key === o.best ? <small className="pm-opt-tag">best return on capital</small> : null} <Info>{METHOD_INFO[m.key]}</Info></td>
        <td className="num">{n0(m.units)} · {m.quants}</td><td className="num">{rs(m.capital_needed)}</td>
        <td className={`num ${m.profit_year >= 0 ? "up" : "down"}`}>{rs(m.profit_year)}</td><td className="num"><b>{m.return_pct} %</b></td>
        <td className={`num ${m.tail > lim ? "down" : ""}`}>{rs(m.tail)}</td><td className="num down">{rs(-m.max_drawdown)}</td>
        <td className="num">{u ? <><span className={u.profit_year >= 0 ? "up" : "down"}>{rs(u.profit_year)}</span><small className="muted"> · fall {rs(u.worst_fall)}</small></> : "—"}</td>
        <td><button type="button" className="sm" data-try={m.key} onClick={() => { setTr(m.sizes); const el = document.getElementById("pm-sizes"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); }}>Try these</button></td></tr>; })}</tbody></table></div>
    <small className="muted">Backtest numbers, not a promise. The method with the best return on capital is marked; check its later-days line before trusting it.</small>
  </div>);
}

// ── owner 2026-12-06: "the cumulative P&L first … the option to eliminate some … the cumulative stats of all the quants … the correlation matrix …
// how much I increase the sizing, how the P&L gets affected … the sizing automatic, based on the input I provide". Worked out here from the report's
// day-by-day P&L of one unit of each quant (1 unit = the quant exactly as built). Drawdowns on the days' closes — the same way as each quant's own
// page (metrics.py) and Quantman; the deeper checks also count the lowest point inside a day ──
const yearsOf = days => Math.max(1 / 365.25, (new Date(days[days.length - 1]) - new Date(days[0])) / 864e5 / 365.25);
function pearson(P, a, b) {
  const D = P.length; let sa = 0, sb = 0;
  for (let t = 0; t < D; t++) { sa += P[t][a]; sb += P[t][b]; }
  const ma = sa / D, mb = sb / D; let xy = 0, xx = 0, yy = 0;
  for (let t = 0; t < D; t++) { const x = P[t][a] - ma, y = P[t][b] - mb; xy += x * y; xx += x * x; yy += y * y; }
  return xx > 0 && yy > 0 ? xy / Math.sqrt(xx * yy) : 0;
}
function seriesOf(M, sizes, inc, only = -1) {
  const D = M.days.length, Q = sizes.length, s = new Float64Array(D);
  for (let t = 0; t < D; t++) { let a = 0; const r = M.pnl[t]; for (let i = 0; i < Q; i++) if ((only < 0 ? inc[i] : i === only) && sizes[i]) a += sizes[i] * r[i]; s[t] = a; }
  return s;
}
function statsOf(days, s) {
  const D = s.length, mon = {};
  let e = 0, peak = 0, dd = 0, ddAt = 0, under = 0, longest = 0, lFrom = 0, start = 0, win = 0, act = 0, best = 0, worst = 0, sum = 0, sq = 0;
  for (let t = 0; t < D; t++) {
    const v = s[t]; e += v; sum += v; sq += v * v;
    if (v !== 0) { act++; if (v > 0) win++; if (v > best) best = v; if (v < worst) worst = v; }
    if (e >= peak) { peak = e; under = 0; } else { if (!under) start = t; under++; if (under > longest) { longest = under; lFrom = start; } }
    if (peak - e > dd) { dd = peak - e; ddAt = t; }
    const m = days[t].slice(0, 7); mon[m] = (mon[m] || 0) + v;
  }
  const ms = Object.entries(mon), wm = ms.reduce((a, b) => b[1] < a[1] ? b : a, ["", Infinity]);
  const mean = D ? sum / D : 0, sd = D ? Math.sqrt(Math.max(0, sq / D - mean * mean)) : 0;
  return { profit: e, year: e / yearsOf(days), dd, ddAt, longest, lFrom, win: act ? 100 * win / act : 0, act, best, worst,
    worstMonth: wm[1] === Infinity ? 0 : Math.min(0, wm[1]), worstMonthAt: wm[0], upMonths: ms.filter(x => x[1] > 0).length, months: ms.length,
    sharpe: sd > 0 ? mean / sd * Math.sqrt(252) : 0, pdd: dd > 0 ? e / dd : null };
}
const monTxt = m => m ? new Date(m + "-01").toLocaleDateString("en-IN", { month: "short", year: "numeric" }) : "";

// each quant's trades from its own finished run (the same run the analysis read: a quant keeps its one result)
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

// a trade's side: + long (CE bought, PE sold, a future bought), − short (PE bought, CE sold, a future sold), 0 = both ways (a straddle …)
const sideOf = t => { let d = 0; for (const l of t.legs || []) { const r = l.ref || [], b = l.action === "sell" ? -1 : 1; d += r[0] === "fut" ? b : r[3] === "CE" ? b : r[3] === "PE" ? -b : 0; } return Math.sign(d); };
const keyOf = (dix, hhmm) => dix * 1440 + (+String(hhmm).slice(0, 2)) * 60 + (+String(hhmm).slice(3, 5));
// the book of the quants in play (on): each quant's trades as 1 unit on the common days of the analysis, illiquid trades out (as on a quant's page).
// oneSide (owner 2026-12-06, "when a CE is in, no short trade enters"): a trade does not enter while a quant of the other side is in a trade —
// first come, first served, minute by minute; the clashes are listed either way. Out: P (day × quant profit of 1 unit, the matrix's layout),
// the premium paid in and out minute by minute (ev), each quant's side, the trades kept and the ones left out
function buildBook(res, map, on, oneSide) {
  const M = res.matrix, D = M.days.length, Q = res.quants.length, di = new Map(M.days.map((d, k) => [d, k]));
  const all = [], votes = new Array(Q).fill(0);
  res.quants.forEach((q, i) => {
    const L = map[q.id];
    if (!L || !on[i]) return;
    for (const t of L.trades) {
      if (t.illiquid) continue;
      const xd = di.get(t.exit_day || t.day);
      if (xd == null) continue;
      const ed = di.has(t.day) ? di.get(t.day) : xd, a = keyOf(ed, t.entry_time), b = Math.max(a, keyOf(xd, t.exit_time));
      const prem = (t.legs || []).reduce((x, l) => x + (l.action === "sell" ? 0 : (+l.entry || 0) * (+l.qty || 0)), 0), side = sideOf(t);
      votes[i] += side;
      all.push({ t, i, a, b, side, prem, xd, rid: L.rid });
    }
  });
  all.sort((x, y) => x.a - y.a || x.i - y.i);
  const kept = [], clash = [], open = { 1: -1, "-1": -1 };
  for (const e of all) {
    if (e.side && open[-e.side] > e.a) { clash.push(e); if (oneSide) continue; }
    if (e.side) open[e.side] = Math.max(open[e.side], e.b);
    kept.push(e);
  }
  const P = Array.from({ length: D }, () => new Float64Array(Q)), ev = [];
  for (const e of kept) {
    P[e.xd][e.i] += e.t.pnl;
    if (e.prem > 0) { ev.push([e.a, 1, e.i, e.prem]); ev.push([e.b, 0, e.i, -e.prem]); }
  }
  ev.sort((x, y) => x[0] - y[0] || x[1] - y[1]);                     // (a trade closing in a minute frees its money before one opening in it)
  return { P, ev, kept, clash, oneSide, side: votes.map(Math.sign), quants: res.quants };
}
const withPnl = (res, book) => (book ? { ...res, matrix: { ...res.matrix, pnl: book.P } } : res);
// the premium in trades at given sizes: with the shared capital, the most really open at the same minute (and a typical day's most); without it,
// every quant's premium of the day added up — as if all were open at once (the analysis's own, careful figure)
function useFnOf(res, book, share) {
  const Mn = res.matrix.money, Q = res.quants.length;
  const daySum = m => { const per = []; let pk = 0; for (let t = 0; t < Mn.length; t++) { let c = 0; for (let i = 0; i < Q; i++) if (m[i]) c += m[i] * Mn[t][i]; if (c > pk) pk = c; if (c > 0) per.push(c); } return { peak: pk, per }; };
  const minute = m => {
    const ev = book.ev, per = [];
    let cur = 0, pk = 0, day = -1, dmax = 0;
    for (const [k, , i, w] of ev) {
      if (!m[i]) continue;
      const d = Math.floor(k / 1440);
      if (d !== day) { if (dmax > 0) per.push(dmax); day = d; dmax = 0; }
      cur += m[i] * w; if (cur > pk) pk = cur; if (cur > dmax) dmax = cur;
    }
    if (dmax > 0) per.push(dmax);
    return { peak: pk, per };
  };
  const f = share && book ? minute : daySum;
  return { peak: m => f(m).peak, stats: m => { const r = f(m), per = r.per.sort((a, b) => a - b); return { peak: r.peak, typical: per.length ? per[Math.floor(per.length / 2)] : 0 }; } };
}
// the trades kept at their sizes (for the quant page's charts): a size of n multiplies each trade's profit, peak and low, and its legs' quantities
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

// ── your capital (owner 2026-12-06: "my capital is ₹1 Cr — how much is utilised, how much is the buffer for the drawdown — bring those details
// first"): at the chosen sizes, the premium tied up (the busiest day of the history, and a typical traded day), the money to keep aside for a
// drawdown (the bigger of the worst fall that happened and the bad stretch of the analysis's 10,000 made-up futures), and what stays free ──
function CapitalPlan({ res, inc, sizes, label, view, setView, opt, cap, setCap, lim, setLim, use, book, bookAll, share, setShare, fillOn, setFillOn, loading, onSave }) {
  const M = res.matrix, S = res.settings, Q = res.quants.length;
  const [saved, setSaved] = useState(""), [busy, setBusy] = useState(false);
  const m = sizes.map((x, i) => (inc[i] ? Math.max(0, Math.round(+x || 0)) : 0)), mKey = m.join(",");
  const x = useMemo(() => {
    const r = riskOf(res, m, lim), st = statsOf(M.days, seriesOf(M, m, inc)), u = use.stats(m), buffer = Math.max(r.tail, st.dd);
    return { r, st, typical: u.typical, buffer, inUse: u.peak, need: u.peak + buffer, free: cap - u.peak - buffer };
  }, [res, mKey, lim, cap, use]);
  // the long / short clashes: with the shared capital, the trades left out; without it, how often both sides were in a trade at once
  const cl = useMemo(() => {
    const bk = share ? book : bookAll;
    if (!bk) return null;
    const list = bk.clash.filter(e => m[e.i] > 0);
    return { n: list.length, pnl: list.reduce((a, e) => a + m[e.i] * e.t.pnl, 0), days: new Set(list.map(e => e.xd)).size };
  }, [book, bookAll, share, mKey]);
  const sides = bookAll ? bookAll.side : null, nL = sides ? sides.filter((v, i) => inc[i] && v > 0).length : 0, nS = sides ? sides.filter((v, i) => inc[i] && v < 0).length : 0;
  const per = `1-in-${S.sure} ${S.months}-month`, pc = v => (cap > 0 ? `${(100 * v / cap).toFixed(1)} %` : "—");
  const den = Math.max(cap, x.need) || 1, w = v => `${Math.max(0, 100 * v / den)}%`;
  const num = v => +String(v).replace(/[^\d]/g, "") || 0;
  const units = m.reduce((a, b) => a + b, 0), held = m.filter(v => v > 0).length;
  const atFill = res.quants.filter((q, i) => m[i] > 0 && fillOf(q) != null && m[i] >= Math.max(1, Math.floor(fillOf(q)))).length;
  const seg = [["mine", "Your sizes", () => setView({ key: "mine", label: "your sizes", sizes: res.quants.map(q => q.size_now) })],
    ["opt", "Optimized ★", () => setView({ key: "opt" })],
    ["built", "As built (1 each)", () => setView({ key: "built", label: "as built (1 unit each)", sizes: res.quants.map(() => 1) })]];
  const other = !seg.some(([k]) => k === view.key);
  const sw = (id, on, set, text, info) => <label className="pm-sw" id={id}><input type="checkbox" checked={on} onChange={e => set(e.target.checked)}/><span>{text}</span> <Info>{info}</Info></label>;
  return (<div className="card c-pad" id="pm-capital">
    <div className="pm-sh"><h4>Your capital</h4><Info>How your capital is used at the chosen sizes. <b>In trades</b>: the premium paid for the positions open at once — on the
      busiest moment of the history (the most it ever needed) and on a typical traded day. <b>Keep aside for drawdowns</b>: the money to hold back so a bad stretch never
      forces you to stop — the bigger of the worst fall that really happened and the {per} bad-stretch loss from 10,000 made-up futures built from the real days.
      <b> Free</b>: what is left. Change the capital, the drawdown you can handle, the switches or the sizes and everything on the page follows.</Info>
      <span className="chip tag" id="pm-cap-at">{label}</span></div>
    <div className="pm-sz-in">
      <label className="fld"><span>Capital</span><input id="pm-sz-cap" inputMode="numeric" value={Math.round(cap).toLocaleString("en-IN")} onChange={e => setCap(num(e.target.value))}/></label>
      <label className="fld"><span>Maximum drawdown you can handle</span><input id="pm-sz-lim" inputMode="numeric" value={Math.round(lim).toLocaleString("en-IN")} onChange={e => setLim(num(e.target.value))}/></label>
      <div className="pm-chips" id="pm-lim-pct">{[5, 10, 15, 20, 25].map(p => <button key={p} type="button" className={`chip ${Math.round(cap * p / 100) === Math.round(lim) ? "on" : ""}`} onClick={() => setLim(Math.round(cap * p / 100))}>{p} %</button>)}</div>
      <div className="seg" id="pm-cap-sizes">{seg.map(([k, l, f]) => <button key={k} type="button" data-k={k} className={view.key === k ? "on" : ""} onClick={f}>{l}</button>)}
        {other && <button type="button" className="on" data-k={view.key}>{label}</button>}</div>
    </div>
    <div className="pm-sws">
      {sw("pm-share", share, setShare, "Long and short share the capital", <>Your long quants (CE bought, PE sold) and short quants (PE bought, CE sold) seldom trade at the same
        time. <b>On</b>: one side at a time — a quant does not enter while a quant of the other side is in a trade (first come, first served, minute by minute), so the
        same money serves both sides: the capital in trades is the most really open at the same minute. The trades this rule leaves out leave the P&L too — trade
        it the same way live. <b>Off</b>: every quant's premium of the day added up, as if all were open at once.</>)}
      {sw("pm-fillcap", fillOn, setFillOn, "Optimized sizes within what the market can fill", <>The optimized sizes keep each quant within what the market's traded quantity can fill
        on a typical trade, at your market share per order (the portfolio's settings). Off: only your drawdown and capital limit them.</>)}
      {sides && <span className="muted" id="pm-sides">{nL} long · {nS} short{inc.filter(Boolean).length - nL - nS ? ` · ${inc.filter(Boolean).length - nL - nS} both ways` : ""}</span>}
    </div>
    {cl && cl.n > 0 && <p className={`pm-clash ${share ? "on" : ""}`} id="pm-clash">{share
      ? <>One side at a time: <b>{cl.n} trade{cl.n > 1 ? "s" : ""}</b> on {cl.days} day{cl.days > 1 ? "s" : ""} left out — the other side was in a trade. Their profit together:
        {" "}<b className={cl.pnl >= 0 ? "up" : "down"}>{rs(cl.pnl)}</b> (not in the P&L below).</>
      : <>In the history, <b>{cl.n} trade{cl.n > 1 ? "s" : ""}</b> on {cl.days} day{cl.days > 1 ? "s" : ""} entered while the other side was in a trade (their profit {rs(cl.pnl)}).
        Turn on “Long and short share the capital” to see the portfolio with one side at a time.</>}</p>}
    {cl && cl.n === 0 && share && <p className="pm-clash on" id="pm-clash">One side at a time: no trade had to be left out — long and short never overlapped in the history.</p>}
    {loading && share && <p className="muted">Loading the quants' trades…</p>}
    <div className="pm-cbar" id="pm-cbar" role="img" aria-label={`In trades ${rs(x.inUse)}, keep aside ${rs(x.buffer)}, free ${rs(Math.max(0, x.free))} of ${rs(cap)}`}>
      <i className="c-use" style={{ width: w(x.inUse) }} title={`In trades at the busiest moment: ${rs(x.inUse)}`}/>
      <i className="c-buf" style={{ width: w(x.buffer) }} title={`Keep aside for drawdowns: ${rs(x.buffer)}`}/>
      {x.free > 0 && <i className="c-free" style={{ width: w(x.free) }} title={`Free: ${rs(x.free)}`}/>}
      {x.free < 0 && <em style={{ left: w(cap) }} title="your capital"/>}
    </div>
    <div className="pm-ckey"><span><i className="c-use"/>In trades</span><span><i className="c-buf"/>Keep aside for drawdowns</span><span><i className="c-free"/>Free</span>
      {x.free < 0 && <span className="down">the dashed line = your capital</span>}</div>
    <div className="ins-row" id="pm-cap-tiles">
      <div className="ins" id="pm-c-use"><span>In trades <Info>The premium paid for the positions open at once at these sizes: the most at any moment of the history, and on a typical
        traded day (half the traded days needed less). {share ? "One side at a time, measured minute by minute." : "Every quant's premium of the day added up."}</Info></span><b>{rs(x.inUse)}</b>
        <small>{pc(x.inUse)} of your capital at the busiest · a typical day {rs(x.typical)}</small></div>
      <div className={`ins ${x.buffer > lim ? "t-bad" : "t-wait"}`} id="pm-c-buf"><span>Keep aside for drawdowns <Info>Hold this back and a fall as bad as the worst one that
        happened — or the {per} bad stretch, whichever is bigger — never forces you to stop. Compare it with the drawdown you can handle.</Info></span><b>{rs(x.buffer)}</b>
        <small>worst fall in the history {rs(x.st.dd)} · {per} loss {rs(x.r.tail)}</small></div>
      <div className={`ins ${x.free < 0 ? "t-bad" : "t-ok"}`} id="pm-c-free"><span>{x.free < 0 ? "Short by" : "Free"} <Info>Your capital − in trades at the busiest moment − kept aside
        for drawdowns. Short = these sizes need more than your capital.</Info></span><b className={x.free < 0 ? "down" : ""}>{rs(Math.abs(x.free))}</b>
        <small>{x.free < 0 ? `these sizes need ${rs(x.need)}` : `${pc(x.free)} of your capital not needed by these sizes`}</small></div>
      <div className={`ins ${x.st.profit >= 0 ? "t-ok" : "t-bad"}`} id="pm-c-ret"><span>Profit a year <Info>The average profit a year at these sizes over the common period (before
        tax and charges), as a share of your capital and of the money these sizes really need (in trades + kept aside).</Info></span><b className={x.st.year >= 0 ? "up" : "down"}>{rs(x.st.year)}</b>
        <small>{pc(x.st.year)} on your capital · {x.need > 0 ? `${(100 * x.st.year / x.need).toFixed(1)} %` : "—"} on the money used</small></div>
    </div>
    <p className="pm-say" id="pm-cap-say">Of your <b>{rs(cap)}</b>, about <b>{rs(x.inUse)}</b> is in trades at the busiest moment ({rs(x.typical)} on a typical day) and <b>{rs(x.buffer)}</b>{" "}
      should stay aside for drawdowns{x.free >= 0 ? <> — <b>{rs(x.free)}</b> is free.</> : <> — <b className="down">{rs(-x.free)} more than you have</b>.</>}{" "}
      {x.buffer <= lim ? <span className="up">✓ The buffer is within the {rs(lim)} drawdown you can handle.</span>
        : <span className="down">✗ The buffer is above the {rs(lim)} drawdown you can handle — take smaller sizes.</span>}{" "}
      <span className="muted">{units} unit{units === 1 ? "" : "s"} over {held} quant{held === 1 ? "" : "s"}.</span>
      {view.key === "opt" && fillOn && atFill > 0 && x.free > 0.2 * cap && <span className="pm-bound" id="pm-bound"> {atFill === held ? "Every quant stops" : `${atFill} of the ${held} quants stop`} at what the market can fill — the market's traded quantity limits these sizes, not your capital. More money needs more quants, other indices or
        stock options; or a bigger market share per order in the portfolio's settings (worse fills).</span>}</p>
    {view.key === "opt" && <details className="pm-sz-d" id="pm-opt-list" open><summary>The optimized lots, quant by quant</summary>
      <div className="tw"><table className="t" id="pm-sz-q"><thead><tr><th>Quant</th><th className="num">Your size</th><th className="num">Optimized</th><th className="num">Lots</th>
        <th className="num">Market can fill (typical trade)</th></tr></thead>
        <tbody>{res.quants.map((q, i) => inc[i] ? <tr key={q.id} data-q={q.id}><td><b>Q{q.id}</b> {q.name}</td><td className="num">{q.size_now}</td><td className="num"><b>{m[i]}</b></td>
          <td className="num">{Array.isArray(q.lots) && q.lots.length ? q.lots.map(l => n0(l * m[i])).join(" + ") : "—"}</td>
          <td className={`num ${fillOf(q) != null && m[i] > fillOf(q) ? "down" : ""}`}>{fillOf(q) == null ? "—" : n0(fillOf(q))}</td></tr> : null)}</tbody></table></div>
      <small className="muted">1 unit = the quant as built (its own lots). Quants at 0: they lost money over the period, or every unit more would break a limit.</small></details>}
    <div className="pm-foot"><small className="muted">{saved || "Unticked quants are saved at size 0. Analyse again afterwards for the deeper checks at these sizes."}</small>
      <button type="button" className="primary sm" id="pm-cap-save" disabled={busy || !units} onClick={async () => { setBusy(true); try { if (await onSave()) setSaved("Saved: these sizes, this capital and this drawdown."); } finally { setBusy(false); } }}>
        Make these my sizes</button></div>
  </div>);
}

// ── the portfolio's numbers: the quant page's metric cards from the ticked quants' trades, then what a portfolio adds ──
function StatsCard({ res, inc, sizes, label, S2 }) {
  const M = res.matrix, incKey = inc.join(","), szKey = sizes.join(",");
  const tot = useMemo(() => statsOf(M.days, seriesOf(M, sizes, inc)), [res, incKey, szKey]);
  const nIn = inc.filter(Boolean).length;
  const T = (id, name, info, val, sub, cls = "") => <div className={`ins ${cls}`} id={id}><span>{name} <Info>{info}</Info></span><b>{val}</b>{sub ? <small>{sub}</small> : null}</div>;
  return (<div className="card c-pad" id="pm-stats">
    <div className="pm-sh"><h4>Numbers of the portfolio</h4><Info>All the ticked quants together, {label}, over the {M.days.length} common trading days ({fmtD(M.days[0])} →
      {" "}{fmtD(M.days[M.days.length - 1])}). The cards are the ones on a quant's own page; the row under them is what a portfolio adds.</Info>
      <span className="muted">{nIn} of {res.quants.length} quants · {label}</span></div>
    {!nIn ? <p className="muted">Tick at least one quant.</p> : <>
      {S2 ? <Metrics m={S2.metrics}/> : <p className="muted">Loading the quants' trades…</p>}
      <div className="ins-row pm-x6" id="pm-stats-tiles">
        {T("pm-s-profit", "Profit", "All the days added up (before tax and charges).", <span className={tot.profit >= 0 ? "up" : "down"}>{rs(tot.profit)}</span>, `${rs(tot.year)} a year`, tot.profit >= 0 ? "t-ok" : "t-bad")}
        {T("pm-s-pdd", "Profit ÷ max drawdown", "How many times the worst fall the portfolio earned. Higher is better; under 3 means one fall can wipe out a big share of the profit.", tot.pdd == null ? "—" : `${tot.pdd.toFixed(1)}×`, `${(tot.year / Math.max(1, tot.dd)).toFixed(1)}× a year`)}
        {T("pm-s-month", "Worst month", "The month with the biggest loss, all the ticked quants together.", <span className="down">{rs(tot.worstMonth)}</span>, `${monTxt(tot.worstMonthAt)} · ${tot.upMonths} of ${tot.months} months up`)}
        {T("pm-s-under", "Longest under water", "The most trading days in a row below the last high — how long you would have waited for a new high.", `${tot.longest} days`, tot.longest ? `from ${fmtD(M.days[tot.lFrom])}` : "")}
        {T("pm-s-day", "Best · worst day", "The biggest gain and the biggest loss in one day, all the quants together.", <><span className="up">{rs(tot.best)}</span> · <span className="down">{rs(tot.worst)}</span></>, "")}
        {T("pm-s-win", "Winning days", "Of the days the portfolio traded, the share that made money — a winning trade and a losing one on the same day count as one day.", `${tot.win.toFixed(1)} %`, `${tot.act} days traded`)}
      </div></>}
  </div>);
}

// ── each quant at its size: tick to keep it in, untick to leave it out of everything ──
const SIDE = { 1: ["up", "Long"], "-1": ["down", "Short"], 0: ["muted", "Both ways"] };
function PmQuants({ res, inc, setInc, sizes, S2, sides }) {
  const M = res.matrix, incKey = inc.join(","), szKey = sizes.join(",");
  const [sort, setSort] = useState("profit");
  const byQ = useMemo(() => new Map((S2 ? S2.by_case : []).map(([k, v]) => [k, v])), [S2]);
  const rows = useMemo(() => {
    const all = seriesOf(M, sizes, inc);
    return res.quants.map((q, i) => {
      const own = seriesOf(M, sizes, inc, i), st = statsOf(M.days, own);
      let rho = null;
      if (inc[i] && inc.filter(Boolean).length > 1) {                 // its correlation with the other ticked quants together
        const rest = all.map((v, t) => v - own[t]), D = rest.length;
        const ma = own.reduce((a, b) => a + b, 0) / D, mb = rest.reduce((a, b) => a + b, 0) / D;
        let xy = 0, xx = 0, yy = 0;
        for (let t = 0; t < D; t++) { const x = own[t] - ma, y = rest[t] - mb; xy += x * y; xx += x * x; yy += y * y; }
        rho = xx > 0 && yy > 0 ? xy / Math.sqrt(xx * yy) : 0;
      }
      return { q, i, st, rho, size: inc[i] ? Math.max(0, Math.round(+sizes[i] || 0)) : 0 };
    });
  }, [res, incKey, szKey]);
  const tot = rows.reduce((a, r) => a + (inc[r.i] ? r.st.profit : 0), 0);
  const sorted = [...rows].sort((a, b) => sort === "profit" ? b.st.profit - a.st.profit : sort === "dd" ? a.st.dd - b.st.dd
    : sort === "pdd" ? (b.st.pdd || -1e9) - (a.st.pdd || -1e9) : (a.rho == null ? 9 : a.rho) - (b.rho == null ? 9 : b.rho));
  return (<div className="card c-pad" id="pm-quants">
    <div className="pm-sh"><h4>Each quant</h4><Info>Each quant alone at its size here, over the common period. Untick one to leave it out of everything on the page. <b>Share</b>:
      its part of the portfolio's profit. <b>Moves with the rest</b>: its correlation with the other ticked quants together — near 1 it adds the same risk again,
      near 0 or below it smooths the portfolio.</Info>
      <div className="seg sm" id="pm-stats-sort">{[["profit", "Most profit"], ["dd", "Smallest drawdown"], ["pdd", "Best profit ÷ drawdown"], ["rho", "Least alike"]].map(([k, l]) =>
        <button key={k} type="button" className={sort === k ? "on" : ""} onClick={() => setSort(k)}>{l}</button>)}</div></div>
    <div className="tw pm-tw"><table className="t pm-t" id="pm-stats-t"><thead><tr><th>In</th><th>Quant</th><th>Side <Info>Long: it gains when the market rises (CE bought, PE sold). Short: when it falls (PE bought, CE sold). Read from its trades.</Info></th><th className="num">Size</th><th className="num">Trades</th><th className="num">Win %</th>
      <th className="num">Profit</th><th className="num">Share</th><th className="num">Max drawdown</th><th className="num">Profit ÷ drawdown</th><th className="num">Worst month</th><th className="num">Moves with the rest</th></tr></thead>
      <tbody>{sorted.map(({ q, i, st, rho, size }) => { const c = byQ.get(`Q${q.id} ${q.name}`), n = c ? c.hit + c.miss : null;
        return <tr key={q.id} data-q={q.id} className={inc[i] ? "" : "pm-out"}>
        <td><input type="checkbox" checked={inc[i]} aria-label={`Include Q${q.id}`} onChange={() => setInc(inc.map((x, k) => k === i ? !x : x))}/></td>
        <td><a href={`/quants/${q.id}`} onClick={e => { e.preventDefault(); go(`/quants/${q.id}`); }}><b>Q{q.id}</b> {q.name}</a></td>
        <td>{sides ? <span className={SIDE[sides[i]][0]}>{SIDE[sides[i]][1]}</span> : "—"}</td>
        <td className="num">{size}</td><td className="num">{n == null ? "—" : n}</td><td className="num">{n ? `${Math.round(100 * c.hit / n)} %` : "—"}</td>
        <td className={`num ${st.profit >= 0 ? "up" : "down"}`}>{rs(st.profit)}</td><td className="num">{inc[i] && tot ? `${Math.round(100 * st.profit / tot)} %` : "—"}</td>
        <td className="num down">{rs(-st.dd)}</td><td className="num">{st.pdd == null ? "—" : `${st.pdd.toFixed(1)}×`}</td>
        <td className="num down">{rs(st.worstMonth)}</td>
        <td className="num">{rho == null ? "—" : <span className={rho >= 0.5 ? "down" : rho <= 0.1 ? "up" : ""}>{rho.toFixed(2)}</span>}</td></tr>; })}</tbody></table></div>
  </div>);
}

// the optimized sizes (owner 2026-12-06: "not the same quantity for every quant — the lots in the best optimized way"): one unit at a time (a few
// at a time once a quant holds many) goes to the quant that adds the most profit for the fall it adds to the whole portfolio — a quant that falls
// on other days adds little fall, so it is preferred — while the worst fall in the history stays within your drawdown, each quant's own worst fall
// within its share of it (no single quant carries the portfolio), the money in trades + the worst fall within your capital, and (switch) each quant
// within what the market can fill on a typical trade. Then the analysis's bad stretch (10,000 made-up futures) must fit too: all sizes come down
// together until it does. A quant that lost money gets nothing
const fillOf = q => q.capacity_med != null ? q.capacity_med : q.capacity;
function optSizes(res, inc, cap, lim, usePeak, fillOn) {
  const M = res.matrix, D = M.days.length, Q = res.quants.length, nIn = inc.filter(Boolean).length;
  const cols = res.quants.map((q, i) => { if (!inc[i]) return null; const c = new Float64Array(D); for (let t = 0; t < D; t++) c[t] = M.pnl[t][i]; return c; });
  const ddOf = s => { let e = 0, p = 0, dd = 0; for (let t = 0; t < D; t++) { e += s[t]; if (e > p) p = e; else if (p - e > dd) dd = p - e; } return dd; };
  const prof = cols.map(c => (c ? c.reduce((a, b) => a + b, 0) : 0)), own = cols.map(c => (c ? ddOf(c) : 0));
  const ownMax = lim * Math.max(0.35, Math.min(1, 1.5 / Math.max(1, nIn)));
  const capQ = res.quants.map((q, i) => (!cols[i] || prof[i] <= 0 ? 0 : fillOn && fillOf(q) != null ? Math.max(1, Math.floor(fillOf(q))) : Infinity));
  const m = new Array(Q).fill(0), s = new Float64Array(D);
  let dd = 0;
  for (let step = 0; step < 4000; step++) {
    let best = -1, bs = 0, bk = 0, bdd = 0;
    for (let i = 0; i < Q; i++) {
      if (m[i] >= capQ[i]) continue;
      const k = Math.min(capQ[i] - m[i], Math.max(1, Math.floor(m[i] / 8)));
      if (own[i] * (m[i] + k) > ownMax) continue;
      const c = cols[i];
      let e = 0, p = 0, d2 = 0;
      for (let t = 0; t < D; t++) { e += s[t] + k * c[t]; if (e > p) p = e; else if (p - e > d2) d2 = p - e; }
      if (d2 > lim) continue;
      const sc = (k * prof[i]) / (Math.max(0, d2 - dd) + 0.05 * k * own[i] + 1e-6);
      if (sc > bs) { bs = sc; best = i; bk = k; bdd = d2; }
    }
    if (best < 0) break;
    const mm = m.slice(); mm[best] += bk;
    if (usePeak(mm) + bdd > cap) { capQ[best] = m[best]; continue; }          // no more money for this quant
    m[best] += bk; dd = bdd;
    const c = cols[best]; for (let t = 0; t < D; t++) s[t] += bk * c[t];
  }
  for (let n = 0; n < 80 && m.some(x => x > 0); n++) {                          // the bad stretch and the capital, together
    const r = riskOf(res, m, lim), st = statsOf(M.days, seriesOf(M, m, inc));
    if (r.tail <= lim && r.worst <= lim && usePeak(m) + Math.max(r.tail, st.dd) <= cap) break;
    for (let i = 0; i < Q; i++) m[i] = Math.floor(m[i] * 0.94);
  }
  return { sizes: m };
}

function Sizing({ res, inc, cap, lim, opt, use, view, setView }) {
  const S = res.settings, M = res.matrix;
  const incKey = inc.join(",");
  const per = `1-in-${S.sure} ${S.months}-month`;
  const rowOf = (key, label, sizes, f) => {
    const m = sizes.map((x, i) => inc[i] ? Math.max(0, Math.round(+x || 0)) : 0);
    const st = statsOf(M.days, seriesOf(M, m, inc)), r = riskOf(res, m, lim), u = use.peak(m);
    const ok = st.dd <= lim && r.tail <= lim && r.worst <= lim && u + Math.max(r.tail, st.dd) <= cap;
    const over = res.quants.filter((q, i) => m[i] > 0 && fillOf(q) != null && m[i] > fillOf(q)).length;
    return { key, label, f, sizes: m, units: m.reduce((a, b) => a + b, 0), st, r, u, ok, over, ret: cap > 0 ? 100 * st.year / cap : 0 };
  };
  const optKey = opt.sizes.join(",");
  const rows = useMemo(() => {
    const out = [rowOf("built", "As built (1 unit each)", res.quants.map(() => 1), null)];
    if (res.quants.some(q => q.size_now !== 1)) out.push(rowOf("mine", "Your sizes", res.quants.map(q => q.size_now), null));
    if (opt.sizes.some(v => v > 0)) for (const f of [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3]) {
      const m = opt.sizes.map(v => Math.round(v * f));
      if (m.some(v => v > 0)) out.push(rowOf(f === 1 ? "opt" : `o${f}`, f === 1 ? "Optimized ★" : `Optimized × ${f}`, m, f));
    }
    return out;
  }, [res, incKey, cap, lim, optKey, use]);
  const pick = r => setView(r.key === "opt" ? { key: "opt" } : { key: r.key, label: r.key === "built" ? "as built (1 unit each)" : r.key === "mine" ? "your sizes" : `optimized × ${r.f}`, sizes: r.sizes });
  return (<div className="card c-pad" id="pm-sizing">
    <div className="pm-sh"><h4>Sizing — how the P&L changes as the size grows</h4><Info>The optimized lots (each quant its own number of units — 1 unit = the quant as built)
      smaller and bigger. The profit grows in step with the size, and so does the drawdown — and past what the market can fill, real fills get worse than the backtest.
      ★ = the optimized sizes for your capital and drawdown (set in “Your capital”). Click a row to see its capital use, charts and numbers above.</Info></div>
    <div className="tw"><table className="t pm-sz" id="pm-sz-t"><thead><tr><th>Sizes</th><th className="num">Units</th><th className="num">Profit</th><th className="num">Profit a year</th>
      <th className="num">Return on capital <Info>Profit a year ÷ your capital.</Info></th><th className="num">Max drawdown <Info>The deepest fall from a high on the days' closes, in the real history.</Info></th>
      <th className="num">{per} loss <Info>The bad-stretch loss from 10,000 made-up futures built from the real days (1 in {S.sure}, over {S.months} month{S.months > 1 ? "s" : ""}) — it also counts the lowest point inside a day.</Info></th>
      <th className="num">In trades <Info>The most premium in trades at once at these sizes (as in “Your capital”).</Info></th><th>Within your limits <Info>The drawdown in the history and
        the bad stretch within your maximum drawdown, and in trades + kept aside within your capital.</Info></th><th>Market can fill <Info>Quants whose size is above what
        the market's traded quantity can fill on a typical trade (half their trades had less) at your market share per order, set in the portfolio's settings.
        Their real fills would be worse than the backtest — the profit shown is then too rosy.</Info></th><th/></tr></thead>
      <tbody>{rows.map(r => <tr key={r.key} data-sz={r.key} className={`click ${view.key === r.key ? "on" : ""} ${r.key === "opt" ? "pm-opt-best" : ""}`} onClick={() => pick(r)}>
        <td><b>{r.label}</b></td><td className="num">{r.units}</td><td className={`num ${r.st.profit >= 0 ? "up" : "down"}`}>{rs(r.st.profit)}</td>
        <td className="num">{rs(r.st.year)}</td><td className="num">{r.ret.toFixed(1)} %</td><td className="num down">{rs(-r.st.dd)}</td>
        <td className={`num ${r.r.tail > lim ? "down" : ""}`}>{rs(r.r.tail)}</td><td className="num">{rs(r.u)}</td>
        <td><span className={r.ok ? "up" : "down"}>{r.ok ? "✓ yes" : "✗ no"}</span></td>
        <td><span className={r.over ? "down" : "up"}>{r.over ? `✗ ${r.over} above` : "✓ yes"}</span></td>
        <td><button type="button" className="sm" data-see={r.key} onClick={e => { e.stopPropagation(); pick(r); document.getElementById("pm-capital")?.scrollIntoView({ behavior: "smooth", block: "start" }); }}>See it</button></td></tr>)}</tbody></table></div>
  </div>);
}

// ── charts ──
function CurveChart({ curve, limit }) {
  const [hov, setHov] = useState(null);
  const W = 560, H = 240, L = 64, R = 16, T = 14, B = 30;
  const vals = curve.flatMap(c => [c.profit_year, c.tail]).concat([limit, 0]);
  const hi = Math.max(...vals) * 1.05, lo = Math.min(0, ...vals);
  const x = i => L + (W - L - R) * i / Math.max(1, curve.length - 1), y = v => T + (H - T - B) * (1 - (v - lo) / ((hi - lo) || 1));
  const line = k => curve.map((c, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(c[k]).toFixed(1)}`).join("");
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => lo + (hi - lo) * f);
  const h = hov != null ? curve[hov] : null;
  return (<div className="pm-chart"><svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Profit a year and the loss limit at bigger and smaller sizes"
    onMouseLeave={() => setHov(null)}>
    {ticks.map((v, k) => <g key={k}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="var(--b1)"/><text x={L - 6} y={y(v) + 4} fontSize="10.5" textAnchor="end" fill="var(--t2)">{rs(v)}</text></g>)}
    {curve.map((c, i) => <text key={i} x={x(i)} y={H - 10} fontSize="10.5" textAnchor="middle" fill={c.times === 1 ? "var(--t1)" : "var(--t2)"} fontWeight={c.times === 1 ? 700 : 400}>×{c.times}</text>)}
    <line x1={L} x2={W - R} y1={y(limit)} y2={y(limit)} stroke="var(--t2)" strokeDasharray="5 4"/><text x={W - R} y={y(limit) - 5} fontSize="10.5" textAnchor="end" fill="var(--t2)">your limit</text>
    <path d={line("profit_year")} fill="none" stroke="var(--c1)" strokeWidth="2"/><path d={line("tail")} fill="none" stroke="var(--short)" strokeWidth="2"/>
    {curve.map((c, i) => <g key={i}><circle cx={x(i)} cy={y(c.profit_year)} r="4" fill="var(--c1)" stroke="var(--s1)" strokeWidth="1.5"/>
      <circle cx={x(i)} cy={y(c.tail)} r="4" fill="var(--short)" stroke="var(--s1)" strokeWidth="1.5"/>
      <rect x={x(i) - 18} y={T} width="36" height={H - T - B} fill="transparent" onMouseEnter={() => setHov(i)}/></g>)}
    {h && <line x1={x(hov)} x2={x(hov)} y1={T} y2={H - B} stroke="var(--t3)" strokeDasharray="2 3"/>}
  </svg>
    <div className="legend"><span><i style={{ background: "var(--c1)" }}/>Profit a year</span><span><i style={{ background: "var(--short)" }}/>Loss (1 in N, the period)</span>
      {h && <span className="pm-tip">×{h.times}: {rs(h.profit_year)} a year · loss {rs(h.tail)} · chance of your limit {h.chance_limit} % · impact {rs(h.impact_year)}</span>}</div></div>);
}
