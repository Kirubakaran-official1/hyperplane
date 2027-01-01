// Lens Live — the market from every vendor in use side by side (2026-12-10, owner: "in the live page I need the value of Fyers and Dhan
// simultaneously"). Polls /api/live/snapshot every second; the person needs Live switched on by the admin.
import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";

const VENDORS = [["fyers", "Fyers"], ["dhan", "Dhan"], ["upstox", "Upstox"]];     // (2027-01-01: a vendor switched off has no column)

const KINDS = [["", "All"], ["INDEX", "Indices"], ["FUT", "Index futures"], ["OPT", "Index options"], ["STOCK", "Stocks"], ["SFUT", "Stock futures"],
  ["SOPT", "Stock options"], ["MCX", "MCX futures"], ["MOPT", "MCX options"]];
const age = a => a == null ? "—" : a < 1 ? "now" : a < 60 ? `${Math.round(a)} s` : `${Math.round(a / 60)} min`;
const px = v => v == null ? "—" : v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function LiveData() {
  const [kind, setKind] = useState(""), [q, setQ] = useState(""), [d, setD] = useState(null), [h, setH] = useState(null), [err, setErr] = useState("");
  useEffect(() => {
    let off = false;
    const load = () => Promise.all([api(`/api/live/snapshot?${new URLSearchParams({ ...(kind ? { kind } : {}), ...(q.trim() ? { q: q.trim() } : {}) })}`), api("/api/live/health")])
      .then(([s, hh]) => { if (!off) { setD(s); setH(hh); setErr(""); } }).catch(e => { if (!off) setErr(e.message); });
    load();
    const t = setInterval(load, 1000);
    return () => { off = true; clearInterval(t); };
  }, [kind, q]);
  const f = (h && h.feeds) || {};
  const vs = VENDORS.filter(([v]) => f[v] && !f[v].resting), main = h && h.primary;
  const ord = [...vs.filter(([v]) => v === main), ...vs.filter(([v]) => v !== main)];
  const feed = ([v, name]) => { const s = f[v] || {}; const ok = s.status === "connected";
    return <div className={`lv-feed ${ok ? "ok" : "bad"}`} id={`lv-${v}`}><b>{name}{v === main ? " · main" : ""}</b><span>{ok ? "Connected" : (s.status || "off")}</span>
      <small>{s.seen || 0} ticking · delay {s.delay_p50 == null ? "—" : `${Math.round(s.delay_p50)} ms`}</small></div>; };
  return (<div className="lv" id="live">
    <div className="lv-top">{ord.map(x => <React.Fragment key={x[0]}>{feed(x)}</React.Fragment>)}{h && !ord.length && <div className="lv-feed bad" id="lv-none"><b>Data vendors</b><span>All off</span><small>Switch one on in Data login</small></div>}
      <div className="lv-tools"><span className="seg" id="lv-kind">{KINDS.map(([k, l]) => <button key={k} type="button" className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{l}</button>)}</span>
        <input id="lv-q" className="lv-q" value={q} onChange={e => setQ(e.target.value)} placeholder="Search — NIFTY 25650 CE, GOLD…"/></div></div>
    {err && <div className="err" id="lv-err">{err}</div>}
    <div className="card lv-card"><div className="tw"><table className="t" id="lv-table">
      <thead><tr><th>Instrument</th>{ord.map(([v, n]) => <th key={v} className="num">{n}</th>)}{ord.length > 1 && <th className="num">Widest difference</th>}{ord.map(([v, n]) => <th key={v} className="num">{n} age</th>)}
        <th className="num">This minute (merged)</th><th className="num">Volume</th><th className="num">OI</th></tr></thead>
      <tbody>{(d && d.rows || []).map(r => { const ps = ord.map(([v]) => r[v] && r[v].ltp).filter(x => x != null), diff = ps.length > 1 ? Math.max(...ps) - Math.min(...ps) : null;
        return <tr key={r.key} data-key={r.key}><td><b>{r.label}</b></td>{ord.map(([v]) => <td key={v} className="num">{px(r[v] && r[v].ltp)}</td>)}
          {ord.length > 1 && <td className={`num ${diff == null ? "" : diff < 0.001 ? "lv-same" : "lv-diff"}`}>{diff == null ? "—" : diff < 0.001 ? "same" : diff.toFixed(2)}</td>}
          {ord.map(([v]) => <td key={v} className="num">{age(r[v] && r[v].age)}</td>)}
          <td className="num">{r.bar ? `${px(r.bar.o)} → ${px(r.bar.c)}` : "—"}</td><td className="num">{r.bar && r.bar.vol != null ? r.bar.vol.toLocaleString("en-IN") : "—"}</td>
          <td className="num">{r.bar && r.bar.oi != null ? r.bar.oi.toLocaleString("en-IN") : "—"}</td></tr>; })}
        {d && !(d.rows || []).length && <tr><td colSpan={4 + 2 * ord.length + (ord.length > 1 ? 1 : 0)} className="muted">{d.ready ? "Nothing matches." : "Lens Live is starting…"}</td></tr>}</tbody></table></div></div>
  </div>);
}
