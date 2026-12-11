// Lens Live — the market from both vendors side by side (2026-12-10, owner: "in the live page I need the value of Fyers and Dhan
// simultaneously"). Polls /api/live/snapshot every second; the person needs Live switched on by the admin.
import { useEffect, useState } from "react";
import { api } from "./ui.jsx";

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
  const feed = v => { const s = f[v] || {}; const ok = s.status === "connected";
    return <div className={`lv-feed ${ok ? "ok" : "bad"}`} id={`lv-${v}`}><b>{v === "fyers" ? "Fyers" : "Dhan"}</b><span>{ok ? "Connected" : (s.status || "off")}</span>
      <small>{s.seen || 0} ticking · delay {s.delay_p50 == null ? "—" : `${Math.round(s.delay_p50)} ms`}</small></div>; };
  return (<div className="lv" id="live">
    <div className="lv-top">{feed("fyers")}{feed("dhan")}
      <div className="lv-tools"><span className="seg" id="lv-kind">{KINDS.map(([k, l]) => <button key={k} type="button" className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{l}</button>)}</span>
        <input id="lv-q" className="lv-q" value={q} onChange={e => setQ(e.target.value)} placeholder="Search — NIFTY 25650 CE, GOLD…"/></div></div>
    {err && <div className="err" id="lv-err">{err}</div>}
    <div className="card lv-card"><div className="tw"><table className="t" id="lv-table">
      <thead><tr><th>Instrument</th><th className="num">Fyers</th><th className="num">Dhan</th><th className="num">Difference</th><th className="num">Fyers age</th><th className="num">Dhan age</th>
        <th className="num">This minute (merged)</th><th className="num">Volume</th><th className="num">OI</th></tr></thead>
      <tbody>{(d && d.rows || []).map(r => { const a = r.fyers && r.fyers.ltp, b = r.dhan && r.dhan.ltp, diff = a != null && b != null ? b - a : null;
        return <tr key={r.key} data-key={r.key}><td><b>{r.label}</b></td><td className="num">{px(a)}</td><td className="num">{px(b)}</td>
          <td className={`num ${diff == null ? "" : Math.abs(diff) < 0.001 ? "lv-same" : "lv-diff"}`}>{diff == null ? "—" : Math.abs(diff) < 0.001 ? "same" : (diff > 0 ? "+" : "") + diff.toFixed(2)}</td>
          <td className="num">{age(r.fyers && r.fyers.age)}</td><td className="num">{age(r.dhan && r.dhan.age)}</td>
          <td className="num">{r.bar ? `${px(r.bar.o)} → ${px(r.bar.c)}` : "—"}</td><td className="num">{r.bar && r.bar.vol != null ? r.bar.vol.toLocaleString("en-IN") : "—"}</td>
          <td className="num">{r.bar && r.bar.oi != null ? r.bar.oi.toLocaleString("en-IN") : "—"}</td></tr>; })}
        {d && !(d.rows || []).length && <tr><td colSpan={9} className="muted">{d.ready ? "Nothing matches." : "Lens Live is starting…"}</td></tr>}</tbody></table></div></div>
  </div>);
}
