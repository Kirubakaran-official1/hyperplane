// Quant templates (owner 2026-12-10: "the template for CE, PE and the bi-directions … high frequency, normal intraday, swing … default
// template or trained agent template … add more similar indicators after the template, for entry and exit"). The engine does the work
// (bt_runs kind 'tpl' → engine/tplmake.py on the Rust template maker); these pieces only ask and show — every number is measured.
import React, { useEffect, useRef, useState } from "react";
import { api, Info } from "./ui.jsx";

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

export function TemplateCard({ index, onUse, mode = "template", setMode }) {
  const [opt, setOpt] = useState(null), [kind, setKind] = useState("ce_buy"), [style, setStyle] = useState("intraday"), [src, setSrc] = useState("default");
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState(""), [err, setErr] = useState(""), [res, setRes] = useState(null), [open, setOpen] = useState(0);
  const stop = useRef(false);
  useEffect(() => { api(`/api/tpl/options?index=${encodeURIComponent(index)}`).then(setOpt).catch(() => setOpt(null)); }, [index]);
  useEffect(() => () => { stop.current = true; }, []);
  useEffect(() => { setRes(null); setErr(""); }, [index, kind, style, src]);
  const make = async () => {
    setBusy(true); setErr(""); setRes(null); setMsg("Starting…");
    try {
      const r = await api("/api/tpl/make", { method: "POST", json: { index, kind, style, source: src } });
      const out = await poll(r.run_id, setMsg, stop);
      if (out) { setRes(out); setOpen(0); }
    } catch (e) { setErr(e.message); } finally { setBusy(false); setMsg(""); }
  };
  const ev = opt && opt.evidence ? opt.evidence[`${kind}|${style}`] : 0;
  const seg = (id, list, val, setV) => <span className="seg" id={id}>{list.map(([k, l, t]) =>
    <button key={k} type="button" data-k={k} className={val === k ? "on" : ""} title={t} onClick={() => setV(k)} disabled={busy}>{l}</button>)}</span>;
  const kinds = (opt ? opt.kinds.map(x => [x.key, x.label, x.about]) : [["ce_buy", "CE buy"], ["pe_buy", "PE buy"], ["range_sell", "Range selling"]]);
  const styles = (opt ? opt.styles.map(x => [x.key, x.label, x.about]) : [["hf", "High frequency"], ["intraday", "Intraday"], ["swing", "Swing"]]);
  const p = res && res.profile;
  return (<div className="card c-pad tpl-card" id="tpl-card">
    <div className="c-h"><h3>How to build</h3>
      {setMode && <span className="seg" id="b-start">{[["manual", "Manual"], ["template", "From a template"]].map(([k, l]) =>
        <button key={k} type="button" data-k={k} className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>)}</span>}
      {mode === "template" && <Info>Lens builds a quant in your style — 6 to 10 entry confirmations that must all be true, and 3 to 4 exits (any one closes the trade).
        Every condition is measured on {index}'s own minutes: it must add something the others do not say, the timeframes are mixed (a quick
        trigger, a trend and a bigger picture), and the best combinations are run as ordinary backtests. The most recent months are never used
        to choose — their result is shown as it is. The Trained agent template also uses what Lens has learned from every backtest and
        optimization so far.</Info>}</div>
    {mode === "template" && <>
    <div className="tpl-row"><span className="muted small">What</span>{seg("tpl-kind", kinds, kind, setKind)}</div>
    <div className="tpl-row"><span className="muted small">Style</span>{seg("tpl-style", styles, style, setStyle)}</div>
    <div className="tpl-row"><span className="muted small">Template</span>{seg("tpl-src", [["default", "Default template"], ["agent", "Trained agent template"]], src, setSrc)}
      {src === "agent" && <small className="muted" id="tpl-ev">{ev ? `learned from ${Math.round(ev)} results so far` : "nothing learned yet for this kind and style — it starts from the default"}</small>}</div>
    <div className="row"><button type="button" className="primary sm" id="tpl-make" disabled={busy} onClick={make}>{busy ? "Making…" : `Make ${index} template`}</button>
      {busy && <small className="muted" id="tpl-msg">{msg}</small>}</div>
    {err && <div className="err" id="tpl-err">{err}</div>}
    {res && <div id="tpl-res">
      <p className="note" id="tpl-note">Chosen on {p.from} → {p.split}; <b>{p.split} → {p.to} was never seen while choosing</b> — those numbers are what to expect.
        {p.expiry ? ` ${p.expiry.replace("_", " ")} options` : ""}{p.premium ? `, premium near ₹${p.premium}` : ""} · made in {p.seconds} s.</p>
      <div className="tpl-list" id="tpl-list">{res.templates.slice(0, 6).map((o, k) => {
        const r = o.backtest.ranked, u = o.backtest.unseen;
        return <div key={k} className={`tpl-t${k === open ? " on" : ""}`} data-tpl={k}>
          <div className="tpl-th" onClick={() => setOpen(k === open ? -1 : k)}>
            <b>#{k + 1}{k === 0 ? " · recommended" : ""}</b>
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
