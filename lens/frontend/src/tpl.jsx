// Quant templates (owner 2026-12-10: "the template for CE, PE and the bi-directions … high frequency, normal intraday, swing … default
// template or trained agent template … add more similar indicators after the template, for entry and exit"). The engine does the work
// (bt_runs kind 'tpl' → engine/tplmake.py on the Rust template maker); these pieces only ask and show — every number is measured.
import React, { useEffect, useRef, useState } from "react";
import { api, Info, TfRule } from "./ui.jsx";
import { go } from "./app.jsx";
import { LinePick, SecondPick } from "./second.jsx";
import { startJob } from "./queue.jsx";

const inr = v => `₹${Math.round(v).toLocaleString("en-IN")}`;
const sign = v => (v >= 0 ? "+" : "−") + inr(Math.abs(v)).slice(1);

async function poll(rid, onMsg, stop) {
  for (let k = 0; k < 400; k++) {
    if (stop && stop.current) return null;
    const r = await api(`/api/tpl/${rid}`);
    if (r.status === "done") return r.result;
    if (r.status === "failed" || r.status === "cancelled") throw new Error(r.message || "The template could not be made");
    onMsg(r.message || (r.status === "queued" ? "Waiting for a free engine slot…" : "Working…"));
    await new Promise(res => setTimeout(res, 800));
  }
  throw new Error("This took too long — please try again");
}

// the same indicator (type, source, interval, settings) → one id; another indicator with a taken id → a new id
const canon = x => JSON.stringify([x.type, x.source || "spot", x.tf || 1, x.chart || "candle", Object.keys(x.params || {}).sort().map(k => [k, x.params[k]])]);
export function addBlock(s, ci, side, b) {
  const have = new Map(s.indicators.map(x => [x.id, x])), byCanon = new Map(s.indicators.map(x => [canon(x), x.id]));
  const ren = {}, add = [];
  for (const it of b.items) {
    const same = byCanon.get(canon(it));
    if (same) { ren[it.id] = same; continue; }
    let id = it.id, k = 2;
    while (have.has(id)) id = `${it.id}_${k++}`;
    ren[it.id] = id;
    const x = { ...it, id };
    have.set(id, x); byCanon.set(canon(x), id); add.push(x);
  }
  const fixO = o => o && o.ind && ren[o.ind] ? { ...o, ind: ren[o.ind] } : o;
  const terms = b.terms.map(t => ({ ...t, left: fixO(t.left), ...(t.right ? { right: fixO(t.right) } : {}) }));
  const c = s.cases[ci], cur = c[side] || { terms: [], joins: [] };
  const join = side === "entry" ? "AND" : "OR";
  const joins = [...cur.joins], tt = [...cur.terms];
  for (const t of terms) { if (tt.length) joins.push(side === "entry" ? "AND" : (t === terms[0] ? join : "AND")); tt.push(t); }
  return { ...s, indicators: [...s.indicators, ...add], cases: s.cases.map((x, k) => k === ci ? { ...x, [side]: { terms: tt, joins } } : x) };
}

// ── LENS Agent: the deep research mode (owner 2026-12-13: "I only give the script, from / to, number of trades, intraday / HF / swing, what
// matters … it runs the mutation and the optimization in steps to get the best algo … Math / without Math in the template page itself").
// The engine (engine/agent.py) does every step; this card asks and follows the job.
const PRIO = [["better", "Better in every way", "More profit, a smaller worst fall and a Kelly at least as good — together"],
  ["trades", "Fewer trades", "Fewer trades, keeping the profit and the worst fall"], ["profit", "More profit", "More profit, the rest kept"],
  ["drawdown", "Less drawdown", "A smaller worst fall, the rest kept"], ["kelly", "Higher Kelly", "A higher Kelly, the rest kept"],
  ["steady", "Steady — no fade", "Works over the whole period, no weak recent months"]];
const lakh = n => n >= 1e7 ? `${+(n / 1e7).toFixed(2)} Cr` : `${+(n / 1e5).toFixed(2)} L`;
const AGENT_KEY = "lens_agent_job";
const TAB_KEY = "lens_agent_tab";                              // this browser tab started the agent (sessionStorage: survives a reload)
const YEARS = [[1, "1 yr"], [2, "2 yr"], [3, "3 yr"], [4, "4 yr"], [5, "5 yr"], ["all", "All data"]];
const TRADES = [["", "Any"], ["100", "~100"], ["200", "~200"], ["300", "~300"], ["500", "~500"], ["1000", "~1,000"]];   // around (±10 %, at most ±20 %)
// owner 2026-12-13: "once the deep research started, don't allow to move between the template or normal in this tab … they can go to any
// other page … a duplicate new session can also do the template and the normal one". The tab that started the run holds a Web Lock for it
// (released when the run ends or the tab closes); a reload of that tab takes the lock back, a duplicated tab finds it taken and stays free.
let ownedRid = 0, release = null;
export function claimAgentTab(rid) {
  if (!rid) return Promise.resolve(false);
  if (ownedRid === rid) return Promise.resolve(true);
  if (!navigator.locks) { ownedRid = rid; return Promise.resolve(true); }
  return new Promise(ok => {
    navigator.locks.request(`lens-agent-${rid}`, { ifAvailable: true }, lock => {
      if (!lock) { ok(false); return undefined; }
      ownedRid = rid; ok(true);
      return new Promise(r => { release = r; });               // held until releaseAgentTab()
    });
  });
}
export function releaseAgentTab() {
  ownedRid = 0; sessionStorage.removeItem(TAB_KEY);
  if (release) { release(); release = null; }
}
export const agentTabRid = () => +sessionStorage.getItem(TAB_KEY) || 0;
export const agentTabOwned = () => ownedRid > 0 && ownedRid === agentTabRid();
function yearsFrom(first, last, y) { if (y === "all") return first; const f = shiftYears(last, -y); return first && f < first ? first : f; }
export function TradesPick({ id, value, onChange, disabled }) {
  return <><span className="seg" id={id}>{TRADES.map(([k, l]) => <button key={k} type="button" data-k={k} className={String(value || "") === k ? "on" : ""}
    disabled={disabled} onClick={() => onChange(k)}>{l}</button>)}</span>
    <input type="number" id={`${id}-n`} min="10" step="10" placeholder="any" value={value} onChange={e => onChange(e.target.value)} disabled={disabled} style={{ width: 96 }}/></>;
}
// the templates in their score order, those within the expected trade count first (each keeps its own trades over its whole period)
function tplOrder(list, maxT) {
  const m = +maxT || 0;
  const xs = list.map((o, k) => { const a = o.backtest.all || {}; const n = a.trades != null ? a.trades : (o.backtest.ranked.trades + (o.backtest.val ? o.backtest.val.trades : 0) + o.backtest.unseen.trades);
    return { o, k, n, over: m > 0 && Math.abs(n - m) > 0.2 * m }; });   // "over" = outside around m (±20 %)
  return m ? [...xs.filter(x => !x.over), ...xs.filter(x => x.over).sort((x, y) => Math.abs(x.n - m) - Math.abs(y.n - m))] : xs;
}
function shiftYears(d, y) { const t = new Date(d + "T00:00:00Z"); t.setUTCFullYear(t.getUTCFullYear() + y); return t.toISOString().slice(0, 10); }

export function AgentCard({ index, data, kinds, styles, seg, onRunning }) {
  const first = data && data.first, last = data && data.last;
  const [kind, setKind] = useState("ce_buy"), [style, setStyle] = useState("intraday"), [prio, setPrio] = useState("better");
  const [from, setFrom] = useState(""), [to, setTo] = useState(""), [maxT, setMaxT] = useState(""), [budget, setBudget] = useState(1000000), [math, setMath] = useState(false);
  const [lim, setLim] = useState(null), [job, setJob] = useState(null), [rid, setRid] = useState(() => +localStorage.getItem(AGENT_KEY) || 0), [err, setErr] = useState("");
  const [ln, setLn] = useState("both"), [sec, setSec] = useState(null), [secBad, setSecBad] = useState("");      // a second script (owner 2026-12-16)
  useEffect(() => { setSec(null); }, [index]);
  const stop = useRef(false);
  useEffect(() => { api("/api/agent/limits").then(setLim).catch(() => setLim(null)); }, []);
  useEffect(() => { if (last) { setTo(last); const f = shiftYears(last, -3); setFrom(first && f < first ? first : f); } }, [index, first, last]);
  useEffect(() => () => { stop.current = true; }, []);
  useEffect(() => {                                              // follow the running job (also after coming back to the page)
    if (!rid) return;
    let alive = true;
    const tick = async () => {
      while (alive && !stop.current) {
        try {
          const r = await api(`/api/opt/${rid}`);
          if (!alive) return;
          setJob(r);
          if (!["queued", "running"].includes(r.status)) { localStorage.removeItem(AGENT_KEY); return; }
        } catch (e) { if (e.status === 404) { localStorage.removeItem(AGENT_KEY); setRid(0); return; } }
        await new Promise(res => setTimeout(res, 2000));
      }
    };
    tick();
    return () => { alive = false; };
  }, [rid]);
  const running = job && ["queued", "running"].includes(job.status);
  useEffect(() => {
    if (onRunning) onRunning(!!running && ownedRid === rid);
    if (job && !running && ownedRid === rid) { releaseAgentTab(); if (onRunning) onRunning(false); }
  }, [running, rid, job && job.status]);
  const max = lim ? lim.max : 50000000;
  const chips = [100000, 1000000, 5000000, 10000000, 50000000].filter(n => n <= max);
  const start = async () => {
    setErr("");
    try {
      const r = await startJob("/api/agent", { index, kind, style, period_from: from, period_to: to, priority: prio,
        max_trades: maxT ? +maxT : null, budget: +budget, math, lines: ln, ...(sec ? { second: sec } : {}) });
      if (!r) return;
      localStorage.setItem(AGENT_KEY, String(r.id)); sessionStorage.setItem(TAB_KEY, String(r.id));
      await claimAgentTab(r.id); setJob(null); setRid(r.id);
    } catch (e) { setErr(e.message); }
  };
  const cancel = async () => { try { await api(`/api/bt/runs/${rid}`, { method: "POST", json: { action: "cancel" } }); } catch (e) { setErr(e.message); } };
  const ag = job && job.status === "done" && job.result && job.result.agent;
  const host = lim && lim.host === "server" ? "this server" : "this computer";
  return (<div id="agent-card">
    <p className="note" id="agent-how">For {index} (the instrument above). The LENS Agent builds a quant for you: it makes the starting quants from the templates, then the genetic mutation (adds and
      removes indicators) and the genetic optimization (tunes the numbers, removes the fade) take turns in steps. A step that does not help is
      dropped and it goes back to the best so far; when nothing helps for a while it starts again from another template. The best quant is
      saved in your folder “LENS Agent” and backtested.</p>
    <div className="tpl-row"><span className="muted small">What</span>{seg("agent-kind", kinds, kind, setKind, running)}</div>
    <div className="tpl-row"><span className="muted small">Style</span>{seg("agent-style", styles, style, setStyle, running)}</div>
    <div className="tpl-row"><span className="muted small">Period</span>
      <span className="seg" id="agent-years">{YEARS.map(([y, l]) => <button key={y} type="button" data-k={y} disabled={running || !last}
        className={from && to === last && from === yearsFrom(first, last, y) ? "on" : ""} onClick={() => { setTo(last); setFrom(yearsFrom(first, last, y)); }}>{l}</button>)}</span>
      <input type="date" id="agent-from" value={from} min={first} max={to || last} onChange={e => setFrom(e.target.value)} disabled={running}/>
      <span className="muted small">to</span>
      <input type="date" id="agent-to" value={to} min={from || first} max={last} onChange={e => setTo(e.target.value)} disabled={running}/>
      {first && <small className="muted">stored {first} → {last}</small>}</div>
    <div className="tpl-row"><span className="muted small">Matters most</span>{seg("agent-prio", PRIO, prio, setPrio, running)}</div>
    <div className="tpl-row"><span className="muted small">Trades</span>
      <TradesPick id="agent-maxt" value={maxT} onChange={setMaxT} disabled={running}/>
      <small className="muted">around this many over the whole period (±10%, never past ±20%)</small></div>
    <div className="tpl-row"><span className="muted small">Budget</span>
      <span className="seg" id="agent-budget">{chips.map(n => <button key={n} type="button" data-k={n} className={+budget === n ? "on" : ""} disabled={running} onClick={() => setBudget(n)}>{lakh(n)}</button>)}</span>
      <input type="number" id="agent-budget-n" min={lim ? lim.min : 100000} max={max} step="100000" value={budget} onChange={e => setBudget(e.target.value)} disabled={running} style={{ width: 130 }}/>
      <Info>The settings the agent may test in all, over every step. Each step tests at most {lim ? lakh(lim.step) : "50 L"} — its results
        (about 2 GB) are deleted and the memory given back before the next step. The safety limit on {host}: {lim ? `${lakh(lim.min)} to ${lakh(lim.max)}` : "…"}
        {lim && lim.host === "server" ? " (the free server stays safe for live trading)." : "."}</Info></div>
    <div className="tpl-row"><span className="muted small">Math</span>
      <label className="row" style={{ gap: 6 }}><input type="checkbox" id="agent-math" checked={math} onChange={e => setMath(e.target.checked)} disabled={running}/>
        <span className="small">Let it build Math formulas from the indicators' values</span></label></div>
    {!running && from && to && <LinePick id="agent-ln" index={index} from={from} to={to} value={ln} onChange={setLn}/>}
    {!running && from && to && <SecondPick id="agent-sec" index={index} from={from} to={to} value={sec} onChange={setSec} onBad={setSecBad}
      note="Over all the agent's steps together, the conditions it adds on the second script stay within this share."/>}
    <div className="row">
      {!running && <button type="button" className="primary sm" id="agent-go" disabled={!from || !to || !lim || (!!sec && !!secBad)} onClick={start}>Start the LENS Agent</button>}
      {running && <button type="button" className="sm" id="agent-stop" onClick={cancel}>Stop</button>}
      {lim && <small className="muted" id="agent-lim">{host}: {lakh(lim.min)} – {lakh(lim.max)} in all · each step ≤ {lakh(lim.step)}{lim.disk_gb != null ? ` · ${lim.disk_gb} GB free on the work disk` : ""}</small>}
    </div>
    {err && <div className="err" id="agent-err">{err}</div>}
    {job && running && <div id="agent-run"><div className="sbar busy"><i className="hit" style={{ width: `${Math.max(1, Math.round((job.progress || 0) * 100))}%` }}/></div>
      <small className="muted" id="agent-msg">{job.status === "queued" ? "Waiting for a free engine slot…" : job.message || "Working…"}</small></div>}
    {job && ["failed", "cancelled"].includes(job.status) && <div className="err" id="agent-fail">{job.message || "Stopped"}</div>}
    {ag && <div id="agent-res">
      <p className="note" id="agent-done"><b>{job.message}</b>{ag.quant_id ? <> — saved as <b>Q{ag.quant_id} · {ag.quant_name}</b> and backtested.</> : "."}</p>
      <AgentSteps ag={ag}/>
      {ag.quant_id && <div className="row">
        <button type="button" className="primary sm" id="agent-report" onClick={() => go(`/quants/${ag.quant_id}/optimise?job=${rid}`)}>Open the report</button>
        <button type="button" className="sm" id="agent-quant" onClick={() => go(`/quants/${ag.quant_id}`)}>Open the quant</button></div>}
    </div>}
  </div>);
}

export function AgentSteps({ ag, table }) {
  const num = (x, k) => x && x[k] != null ? x[k] : null;
  const w = (ag.walks || [])[Math.max(0, (ag.best_start || 1) - 1)] || {};
  return (<div>
    {ag.nothing_better && <p className="note" id="agent-nothing">No step beat the starting template in this budget — the template itself is saved.
      A bigger budget, another period or another “matters most” may find more.</p>}
    {!table && w.from && w.to && <p className="small" id="agent-gain">Starting template #{ag.best_start}: {sign(w.from.profit)} · worst fall {inr(w.from.max_dd)} · Kelly {(+w.from.kelly).toFixed(2)} · {w.from.trades} trades
      {" → "}<b>best found: {sign(w.to.profit)} · worst fall {inr(w.to.max_dd)} · Kelly {(+w.to.kelly).toFixed(2)} · {w.to.trades} trades</b></p>}
    <ol className="cf-steps" id="agent-steps">{(ag.stages || []).map((x, k) => x.restart
      ? <li key={k} className="no"><span className="chip">↺</span><span>{x.text}</span></li>
      : <li key={k} className={x.kept ? "" : "no"}><b>{x.what}{x.aim === "fade" ? " · remove the fade" : x.focus ? ` · ${(PRIO.find(p => p[0] === x.focus) || [, x.focus])[1].toLowerCase()}` : ""}</b>
        <span className="muted small">template #{x.start} · {x.tested ? `${x.tested.toLocaleString("en-IN")} tested` : x.skipped ? "" : "—"}</span>
        <span className={`chip ${x.kept ? "up" : ""}`}>{x.text}</span>
        {num(x, "profit") != null && <span className="cf-n muted small">{sign(x.profit)} · worst fall {inr(x.max_dd)} · Kelly {(+x.kelly).toFixed(2)} · {x.trades} trades{x.fade ? " · fades" : ""} — {x.why}</span>}
      </li>)}</ol>
  </div>);
}

export function TemplateCard({ index, onUse, mode = "template", setMode, data }) {
  const [locked, setLocked] = useState(() => agentTabOwned()), [maxT, setMaxT] = useState("");
  const [opt, setOpt] = useState(null), [kind, setKind] = useState("ce_buy"), [style, setStyle] = useState("intraday"), [src, setSrc] = useState("default");
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState(""), [err, setErr] = useState(""), [res, setRes] = useState(null), [open, setOpen] = useState(0);
  const [tfOn, setTfOn] = useState(false), [tfPct, setTfPct] = useState(80);
  const stop = useRef(false);
  useEffect(() => { api(`/api/tpl/options?index=${encodeURIComponent(index)}`).then(setOpt).catch(() => setOpt(null)); }, [index]);
  useEffect(() => () => { stop.current = true; }, []);
  useEffect(() => { setRes(null); setErr(""); }, [index, kind, style, src]);
  const make = async () => {
    setBusy(true); setErr(""); setRes(null); setMsg("Starting…");
    try {
      const r = await api("/api/tpl/make", { method: "POST", json: { index, kind, style, source: src, ...(tfOn ? { tf_same: tfPct } : {}) } });
      const out = await poll(r.run_id, setMsg, stop);
      if (out) { setRes(out); setOpen(0); }
    } catch (e) { setErr(e.message); } finally { setBusy(false); setMsg(""); }
  };
  const ev = opt && opt.evidence ? opt.evidence[`${kind}|${style}`] : 0;
  const seg = (id, list, val, setV, off = busy) => <span className="seg" id={id}>{list.map(([k, l, t]) =>
    <button key={k} type="button" data-k={k} className={val === k ? "on" : ""} title={t} onClick={() => setV(k)} disabled={off}>{l}</button>)}</span>;
  const kinds = (opt ? opt.kinds.map(x => [x.key, x.label, x.about]) : [["ce_buy", "CE buy"], ["pe_buy", "PE buy"], ["range_sell", "Range selling"]]);
  const styles = (opt ? opt.styles.map(x => [x.key, x.label, x.about]) : [["hf", "High frequency"], ["intraday", "Intraday"], ["swing", "Swing"]]);
  const p = res && res.profile;
  return (<div className="card c-pad tpl-card" id="tpl-card">
    <div className="c-h"><h3>How to build</h3>
      {setMode && <span className="seg" id="b-start">{[["manual", "Manual"], ["template", "From a template"], ["agent", "Deep research (LENS Agent)"]].map(([k, l]) =>
        <button key={k} type="button" data-k={k} className={mode === k ? "on" : ""} disabled={locked && k !== "agent"}
          title={locked && k !== "agent" ? "The LENS Agent is running in this tab — open a new tab for a manual or template quant" : undefined}
          onClick={() => setMode(k)}>{l}</button>)}</span>}
      {mode === "template" && <Info>Lens builds a quant in your style — 6 to 10 entry confirmations that must all be true, and 3 to 4 exits (any one closes the trade).
        Every condition is measured on {index}'s own minutes: it must add something the others do not say, the timeframes are mixed (a quick
        trigger, a trend and a bigger picture) unless you tick Timeframes below, and the best combinations are run as ordinary backtests. The most recent months are never used
        to choose — their result is shown as it is. The Trained agent template also uses what Lens has learned from every backtest and
        optimization so far.</Info>}</div>
    {mode === "agent" && <AgentCard index={index} data={data} kinds={kinds} styles={styles} seg={seg} onRunning={setLocked}/>}
    {locked && mode === "agent" && <small className="muted" id="agent-locked">The LENS Agent is running in this tab, so Manual and From a template wait until it
      finishes. You can use the other pages meanwhile, or open a new tab for a manual or template quant.</small>}
    {mode === "template" && <>
    <div className="tpl-row"><span className="muted small">What</span>{seg("tpl-kind", kinds, kind, setKind)}</div>
    <div className="tpl-row"><span className="muted small">Style</span>{seg("tpl-style", styles, style, setStyle)}</div>
    <div className="tpl-row"><span className="muted small">Template</span>{seg("tpl-src", [["default", "Default template"], ["agent", "Trained agent template"]], src, setSrc)}
      {src === "agent" && <small className="muted" id="tpl-ev">{ev ? `learned from ${Math.round(ev)} results so far` : "nothing learned yet for this kind and style — it starts from the default"}</small>}</div>
    <div className="tpl-row"><span className="muted small">Trades</span><TradesPick id="tpl-maxt" value={maxT} onChange={setMaxT} disabled={busy}/>
      <small className="muted">around this many over the template's period (±20%) — templates further off are listed last</small></div>
    <TfRule id="tpl-tf" on={tfOn} pct={tfPct} setOn={setTfOn} setPct={setTfPct} disabled={busy}/>
    <div className="row"><button type="button" className="primary sm" id="tpl-make" disabled={busy} onClick={make}>{busy ? "Making…" : `Make ${index} template`}</button>
      {busy && <small className="muted" id="tpl-msg">{msg}</small>}</div>
    {err && <div className="err" id="tpl-err">{err}</div>}
    {res && <div id="tpl-res">
      <p className="note" id="tpl-note">Chosen on {p.from} → {p.split}; <b>{p.split} → {p.to} was never seen while choosing</b> — those numbers are what to expect.
        {p.expiry ? ` ${p.expiry.replace("_", " ")} options` : ""}{p.premium ? `, premium near ₹${p.premium}` : ""} · made in {p.seconds} s.</p>
      <div className="tpl-list" id="tpl-list">{tplOrder(res.templates.slice(0, 6), maxT).map(({ o, k: k0, n, over }, k) => {
        const r = o.backtest.ranked, u = o.backtest.unseen;
        return <div key={k} className={`tpl-t${k === open ? " on" : ""}`} data-tpl={k}>
          <div className="tpl-th" onClick={() => setOpen(k === open ? -1 : k)}>
            <b>#{k + 1}{k === 0 && !over ? " · recommended" : ""}</b>
            {maxT ? <span className={`chip ${over ? "" : "up"}`} data-over={over ? 1 : 0}>{n.toLocaleString("en-IN")} trades{over ? ` · far from ~${(+maxT).toLocaleString("en-IN")}` : ""}</span> : null}
            <span className="muted small">{o.entry.length} entry · {o.exit.length} exit</span>
            <span className="tpl-n" title="The months used to choose">Chosen months: {r.trades} trades · {sign(r.profit)} · worst fall {inr(r.max_dd)}</span>
            <span className={`tpl-n ${u.profit >= 0 ? "up" : "down"}`} title="Never seen while choosing">Unseen months: {u.trades} trades · {sign(u.profit)} · worst fall {inr(u.max_dd)}</span>
            <button type="button" className="primary sm" data-use={k} onClick={e => { e.stopPropagation(); onUse(o, res.profile); }}>Use this</button>
          </div>
          {k === open && <div className="tpl-why">
            <div><small className="muted">Enter when all are true</small><ul>{o.entry.map((e, i) => <li key={i}><b>{e.name}</b> — {e.why}<br/><small className="muted">{e.measured}</small></li>)}</ul></div>
            <div><small className="muted">Exit when any is true</small><ul>{o.exit.map((e, i) => <li key={i}><b>{e.name.replace(/^Exit: /, "")}</b> — {e.why}</li>)}</ul></div>
          </div>}
        </div>; })}</div>
    </div>}
    </>}
  </div>);
}

export function SuggestPop({ s, side, ci, onAdd, onClose }) {
  const [busy, setBusy] = useState(true), [msg, setMsg] = useState("Starting…"), [err, setErr] = useState(""), [res, setRes] = useState(null), [q, setQ] = useState("");
  const [added, setAdded] = useState([]);
  const stop = useRef(false);
  useEffect(() => {
    (async () => {
      try {
        const one = { ...s, cases: [s.cases[ci]] };
        const r = await api("/api/tpl/suggest", { method: "POST", json: { strategy: one, side } });
        setRes(await poll(r.run_id, setMsg, stop));
      } catch (e) { setErr(e.message); } finally { setBusy(false); }
    })();
    return () => { stop.current = true; };
  }, []);
  const list = res ? res.blocks.filter(b => !q || b.name.toLowerCase().includes(q.toLowerCase())) : [];
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal sg-pop" role="dialog" aria-label="Add similar indicators" id="sg-pop">
      <div className="modal-h"><h3>Add similar indicators · {side === "entry" ? "Entry" : "Exit"}</h3><button type="button" className="x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="modal-b">
        {busy && <p className="muted" id="sg-msg">{msg}</p>}
        {err && <div className="err" id="sg-err">{err}</div>}
        {res && <>
          <p className="note" style={{ marginTop: 0 }}>Ranked by what each adds next to your {side === "entry" ? "entry" : "exits"} on {s.index}'s minutes
            ({res.from} → {res.split}){res.style ? ` · ${res.kind.replace("_", " ")} · ${res.style === "hf" ? "high frequency" : res.style}` : ""}. Ideas that
            repeat a condition you already have are left out.</p>
          <input className="sg-q" id="sg-q" placeholder="Search…" value={q} onChange={e => setQ(e.target.value)}/>
          <div className="sg-list" id="sg-list">{list.map(b => <div key={b.key} className="sg-row" data-sg={b.key}>
            <div className="sg-t"><b>{b.name.replace(/^Exit: /, "")}</b><small className="muted">{b.why}</small>
              <small>{side === "entry" ? `Entries ${b.n_now} → ${b.n_with}` : `Exits judged on ${b.n_with} entries`} · strength {b.gain >= 0 ? "+" : ""}{b.gain}
                {" "}· new information {Math.round(100 * b.new_info)} %</small></div>
            <button type="button" className={added.includes(b.key) ? "ghost sm" : "primary sm"} disabled={added.includes(b.key)}
              onClick={() => { onAdd(b); setAdded([...added, b.key]); }}>{added.includes(b.key) ? "Added" : "Add"}</button>
          </div>)}{!list.length && <p className="muted small">Nothing to suggest.</p>}</div>
        </>}
      </div>
      <div className="modal-f"><button type="button" className="primary sm" id="sg-done" onClick={onClose}>Done</button></div>
    </div></div>);
}
