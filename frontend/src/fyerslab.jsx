// Admin → Lens admin → 📊 Fyers Data Lab (Lens Phase 3). Everything runs in Lens's own worker; this screen only shows and steers it
// through /api/admin/lens/fyers/* (main.py → lens-api /internal/admin/fyers/*). The Fyers app secret and the daily token never come here.
//   Connection · Data console (what is stored, load, delete, upkeep, the log) · Usage & limits · Tests · Data checks · Depth & coverage ·
//   Backtest data · Compliance
import React, { useEffect, useState } from "react";
import { exportRows } from "./access.jsx";

const CSS = `
.fl{display:flex;flex-direction:column;gap:12px}
.fl-sub{display:flex;gap:4px;flex-wrap:wrap}
.fl-card{background:var(--s1);border:1px solid var(--b1);border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:10px}
.fl-card h3{margin:0;font-size:14px;color:var(--t1)}.fl-card p{margin:0;font-size:12.5px;color:var(--t2);line-height:1.5}
.fl-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.fl-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.fl-f{display:flex;flex-direction:column;gap:4px;font-size:11.5px;font-weight:700;color:var(--t2);min-width:200px;flex:1}
.fl-f input,.fl-f select,.fl-f textarea{height:34px;border:1px solid var(--b2);border-radius:8px;background:var(--bg);color:var(--t1);padding:0 10px;font:inherit;font-weight:500;font-size:13px}
.fl-f textarea{height:60px;padding:8px 10px;resize:vertical}
.fl-pill{display:inline-flex;align-items:center;gap:6px;height:24px;padding:0 10px;border-radius:999px;font-size:12px;font-weight:700}
.fl-pill.on{background:color-mix(in srgb,var(--long) 14%,transparent);color:var(--long)}
.fl-pill.off{background:color-mix(in srgb,var(--short) 12%,transparent);color:var(--short)}
.fl-pill.wait{background:color-mix(in srgb,var(--mixed) 16%,transparent);color:var(--mixed)}
.fl-k{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.fl-k>div{background:var(--s1);border:1px solid var(--b1);border-radius:12px;padding:10px 12px}
.fl-k span{display:block;font-size:10.5px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--t3)}
.fl-k b{display:block;margin-top:3px;font-size:20px;color:var(--t1)}.fl-k small{font-size:11.5px;color:var(--t2)}
.fl-bar{height:8px;border-radius:999px;background:var(--s2);overflow:hidden}.fl-bar i{display:block;height:100%;background:var(--acc);border-radius:999px}
.fl-note{font-size:12px;color:var(--t2);background:var(--s2);border-radius:8px;padding:8px 10px}
.fl-f>.fl-pill{align-self:flex-start;height:20px;font-size:11px}
.fl label.hp-switch{display:inline-flex;align-items:center;gap:6px;margin-right:14px;font-size:13px;font-weight:600;color:var(--t1);cursor:pointer}
.fl-warn{font-size:12.5px;color:var(--mixed);background:color-mix(in srgb,var(--mixed) 10%,transparent);border-radius:8px;padding:8px 10px}
/* the data console */
.fl .ln-btn.sm{height:28px;padding:0 10px;font-size:12px}
.fl .ln-btn.danger{color:var(--short);border-color:color-mix(in srgb,var(--short) 45%,transparent)}
.fl .ln-btn.danger:not(:disabled):hover{background:color-mix(in srgb,var(--short) 10%,transparent)}
.dc-run{border-color:color-mix(in srgb,var(--acc) 45%,var(--b1))}
.dc-t td{vertical-align:middle}.dc-f{display:block;color:var(--short);font-size:11px}
.dc-tl{min-width:150px}.dc-tl-bar{position:relative;height:10px;border-radius:999px;background:var(--s2);overflow:hidden}
.dc-tl-bar i{position:absolute;top:0;bottom:0;border-radius:999px;background:var(--long)}.dc-tl-bar i.gaps,.dc-tl-bar i.loading{background:var(--mixed)}
.dc-tl-ax{display:flex;justify-content:space-between;font-size:10px;color:var(--t3);margin-top:2px}
.dc-seg{display:inline-flex;flex-wrap:wrap;border:1px solid var(--b2);border-radius:999px;overflow:hidden;align-self:flex-start}
.dc-seg button{border:0;background:var(--s1);color:var(--t2);font:600 12.5px inherit;padding:7px 14px;cursor:pointer}.dc-seg button.on{background:var(--acc);color:#fff}
.dc-est{display:flex;flex-direction:column;gap:3px;border:1px solid color-mix(in srgb,var(--acc) 35%,var(--b1));background:color-mix(in srgb,var(--acc) 6%,var(--s1));border-radius:10px;padding:10px 12px}
.dc-est b{font-size:14px;color:var(--t1)}.dc-est small{font-size:12px;color:var(--t2)}
.dc-est.danger{border-color:color-mix(in srgb,var(--short) 40%,var(--b1));background:color-mix(in srgb,var(--short) 6%,var(--s1))}
.dc-back{position:fixed;inset:0;z-index:80;background:rgba(6,11,20,.5);display:grid;place-items:center;padding:16px}
.dc-modal{width:100%;max-width:720px;max-height:calc(100vh - 32px);overflow:auto;background:var(--s1);border-radius:14px;box-shadow:0 30px 70px -20px rgba(0,0,0,.5)}
.dc-mh{display:flex;align-items:center;padding:14px 18px;border-bottom:1px solid var(--b1)}.dc-mh h3{margin:0;flex:1;font-size:16px;color:var(--t1)}
.dc-x{width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--t2);font-size:20px;cursor:pointer}.dc-x:hover{background:var(--s2)}
.dc-mb{padding:16px 18px;display:flex;flex-direction:column;gap:12px}.dc-mf{display:flex;justify-content:flex-end;gap:8px;padding:12px 18px;border-top:1px solid var(--b1)}
.dc-mb .fl-f>span{font-size:11.5px;font-weight:700;color:var(--t2)}
/* the script list (owner 2026-11-24: every stock — search, filters, no wasted rows) */
.dc-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dc-q{height:34px;border:1px solid var(--b2);border-radius:8px;background:var(--bg);color:var(--t1);padding:0 10px;font:inherit;font-size:13px;min-width:220px}
.dc-bar .dc-q{flex:1;max-width:340px}
.dc-seg button em{font-style:normal;opacity:.7;font-size:11.5px;margin-left:2px}
.dc-sum{font-size:12px;color:var(--t2);margin-left:auto}
.dc-grp{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;background:var(--s2);color:var(--t2)}
.dc-grp.index{background:color-mix(in srgb,var(--acc) 14%,transparent);color:var(--acc)}.dc-grp.commodity{background:color-mix(in srgb,var(--mixed,#d97706) 14%,transparent);color:var(--mixed,#d97706)}.dc-grp.fno{background:color-mix(in srgb,var(--long) 12%,transparent);color:var(--long)}
.dc-cell{display:flex;flex-direction:column;gap:3px;width:176px}.dc-cell small{font-size:11px;color:var(--t3);white-space:nowrap}.dc-cell .fl-pill{align-self:flex-start;height:20px;font-size:11px}
.dc-cell.none{color:var(--t3);font-size:12px;justify-content:center;min-height:20px}
.dc-mini{position:relative;height:6px;border-radius:999px;background:var(--s2);overflow:hidden;width:100%}
.dc-mini i{position:absolute;top:0;bottom:0;border-radius:999px;background:var(--long)}.dc-mini i.gaps,.dc-mini i.loading{background:var(--mixed)}.dc-mini i.empty{display:none}
.dc-two{display:grid;grid-template-columns:176px 176px;gap:18px;align-items:start}
.dc-opt-x{align-self:flex-start;border:0;background:none;color:var(--t3);font:600 11px inherit;padding:0;cursor:pointer;text-decoration:underline}.dc-opt-x:hover{color:var(--short)}
.dc-run .fl-k b{font-size:18px}.dc-corp{display:flex;flex-direction:column;gap:6px;margin-top:10px;padding:10px 12px;border:1px solid var(--b1);border-radius:10px;font-size:12.5px}.dc-lbl{font-size:10.5px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--t3)}
.dc-list tr.click{cursor:pointer}.dc-list tr.click:hover td,.dc-list tr.on td{background:var(--s2)}
.dc-list td small{display:block;font-size:11px;color:var(--t3);max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dc-open>td{background:color-mix(in srgb,var(--acc) 4%,var(--s1));padding:10px 12px}
.dc-x.sm{width:20px;height:20px;font-size:14px;line-height:1;margin-left:4px;color:inherit}
/* Up to date */
.ud-grid{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-end}.ud-grid>.fl-f{flex:0 1 auto;min-width:0}
.ud-pick{display:flex;flex-direction:column;gap:8px}.ud-chips{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.ud-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:6px;max-height:240px;overflow:auto}
.ud-opt{display:flex;flex-direction:column;align-items:flex-start;gap:1px;text-align:left;padding:6px 10px;border:1px solid var(--b1);border-radius:8px;background:var(--s1);color:var(--t1);cursor:pointer;font:inherit}
.ud-opt:hover{border-color:var(--acc)}.ud-opt b{font-size:12.5px}.ud-opt small{font-size:11px;color:var(--t3);max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
`;
const FYERS_PAGE = "https://trade.fyers.in/api-login/redirect-uri/index.html";     // a Fyers app's default Redirect URL
const fmtDT = s => s ? new Date(s).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const n = v => v == null ? "—" : Number(v).toLocaleString("en-IN");
const KIND = { depth: "History depth", coverage: "Coverage", speed: "Speed test", bulk: "Load", quality: "Data check", nightly: "Evening update", update: "Update",
  delete: "Delete" };
const STATUS = { queued: ["wait", "Queued"], running: ["on", "Running"], waiting: ["wait", "Waiting"], paused: ["wait", "Paused"], done: ["on", "Done"],
  failed: ["off", "Failed"], cancelled: ["off", "Cancelled"] };

function Jobs({ jobs, act, kinds }) {
  const list = jobs.filter(j => !kinds || kinds.includes(j.kind));
  if (!list.length) return <p className="fl-note">Nothing has run yet.</p>;
  return (
    <div className="ln-tw"><table className="ln-t" id="fl-jobs">
      <thead><tr><th>What</th><th>Status</th><th>Progress</th><th>Started</th><th/></tr></thead>
      <tbody>{list.map(j => {
        const p = j.progress || {}, [c, l] = STATUS[j.status] || ["wait", j.status];
        return (
          <tr key={j.id} data-job={j.kind} data-status={j.status}>
            <td><b>{KIND[j.kind] || j.kind}</b><small>by {j.by_admin || "—"}</small></td>
            <td><span className={`fl-pill ${c}`}>{l}</span>{j.message && <small style={{ whiteSpace: "normal", maxWidth: 320 }}>{j.message}</small>}</td>
            <td style={{ whiteSpace: "normal", minWidth: 220 }}>
              {p.total ? <><div className="fl-bar"><i style={{ width: `${Math.min(100, 100 * (p.done || 0) / p.total)}%` }}/></div>
                <small>{n(p.done)} of {n(p.total)} · {p.gb ?? 0} GB{p.per_min ? ` · ${p.per_min}/min` : ""}{p.eta_min != null ? ` · about ${p.eta_min > 2880 ? `${Math.round(p.eta_min / 1440)} days` : p.eta_min > 120 ? `${Math.round(p.eta_min / 60)} h` : `${p.eta_min} min`} left` : ""}{p.failed ? ` · ${p.failed} failed` : ""}</small></>
                : <small>{p.step || p.phase || "—"}</small>}
              {p.result && <small>{p.result.calls_per_min}/min · {p.result.error_pct}% errors · {p.result.avg_ms} ms · {p.result.mb} MB · full download ≈ {p.result.eta_hours} h</small>}
              {p.rss_mb && <small>worker memory peak {p.rss_mb} MB</small>}
            </td>
            <td>{fmtDT(j.started_at || j.created_at)}{j.wait_until && j.status === "waiting" ? <small>continues {fmtDT(j.wait_until)}</small> : null}</td>
            <td><div className="ln-act">
              {["queued", "running", "waiting"].includes(j.status) && <button type="button" className="ln-btn" onClick={() => act(j.id, "pause")}>Pause</button>}
              {["paused", "failed", "waiting"].includes(j.status) && <button type="button" className="ln-btn go" onClick={() => act(j.id, "resume")}>Resume</button>}
              {!["done", "cancelled"].includes(j.status) && <button type="button" className="ln-btn" onClick={() => act(j.id, "cancel")}>Cancel</button>}
            </div></td>
          </tr>);
      })}</tbody></table></div>);
}

// Machine & speed + search limits (owner 2026-11-24: "the admin console manages the cores"; "a toggle — local vs server: the server is
// free and small, the laptop is for research"). Docker gives each Lens container its share of the computer (lens/.env: ENGINE_CPUS /
// ENGINE_MEM, WORKER_CPUS / WORKER_MEM); the switch fills in how that share is used, and the numbers can still be fine-tuned.
// Owner 2026-11-25 ("local: the laptop's full power; the server — Oracle's free 2 OCPU — without hitting its peak"): the presets follow
// what the engine reports it can safely take (machine.safe, from its Docker share) — Local takes all of it, Server stays at one core.
// Round 57 (owner 2026-11-28: "the free server works on one core … if I increase the server limit, it should scale"): Server too follows the
// engine's share — its cores (one on the free server today) and 2 lakh combinations a core (the Rust engine: ~2 – 3 minutes a core).
const PROFILES = {
  server: { label: "Server", note: "the server, shared with Hyperplane — Lens takes the cores its share allows (lens/.env) and gives way to Hyperplane", dl: 1,
            w: s => Math.min(2, s.workers || 2), sc: s => s.search_cores || 1, c: s => Math.min(10000000, 200000 * (s.search_cores || 1)), h: 4 },
  local: { label: "Local", note: "this laptop, at full power", dl: 6, w: s => s.workers || 4, sc: s => s.search_cores || 10, c: () => 10000000, h: 12 },
};
function SearchLimits({ d, api, notify, onSaved }) {
  const L = d.limits, m = L.machine || {}, safe = m.safe || {};
  const [f, setF] = useState({ c: L.opt_max_combos, h: L.opt_max_hours, dl: L.dl_at_once ?? 1, w: L.engine_workers ?? 2, sc: L.search_cores ?? 1, p: L.profile || "server" });
  const [busy, setBusy] = useState(false);
  const send = async (v, msg) => {
    setBusy(true);
    try {
      await api("/api/admin/lens/bt/limits", { method: "POST", json: { opt_max_combos: +v.c, opt_max_hours: +v.h, dl_at_once: +v.dl, engine_workers: +v.w, search_cores: +v.sc, profile: v.p } });
      notify(msg); onSaved();
    } catch (e) { notify(e.message, "err"); } finally { setBusy(false); }
  };
  const pick = k => { const P = PROFILES[k], v = { ...f, p: k, dl: P.dl, w: P.w(safe), sc: P.sc(safe), c: P.c(safe), h: P.h }; setF(v); send(v, `${P.label} settings saved`); };
  const edit = (k, v) => setF({ ...f, [k]: v, p: "custom" });
  const cores = m.cores || 1;
  const onServer = m.host === "server";                     // LENS_HOST (owner 2026-11-26): production keeps the Server settings by itself
  const over = [safe.workers && +f.w > safe.workers && `${safe.workers} backtests at once`, safe.search_cores && +f.sc > safe.search_cores && `${safe.search_cores} cores a search`].filter(Boolean);
  const warn = f.p === "local" && cores < 4 ? `This computer gives Lens only ${cores} core${cores === 1 ? "" : "s"} — Local is meant for a big computer (raise ENGINE_CPUS in lens/.env).`
    : over.length ? `Lens runs at most ${over.join(" and ")} here — more would not fit in its ${m.mem_gb} GB and ${cores} cores, so the engine stays at that.` : "";
  const num = (id, label, k, min, max, step, note) => <label className="fl-f" style={{ maxWidth: 230 }}>{label}
    <input id={id} type="number" min={min} max={max} step={step} value={f[k]} onChange={e => edit(k, e.target.value)}/>{note && <small style={{ fontWeight: 500, color: "var(--t3)" }}>{note}</small>}</label>;
  return (<div className="fl-card" id="fl-limits">
    <div className="fl-row"><h3 style={{ flex: 1 }}>Machine & speed</h3>
      <div className="dc-seg" id="fl-profile" role="radiogroup" aria-label="This computer">{Object.entries(PROFILES).map(([k, P]) =>
        <button key={k} type="button" role="radio" aria-checked={f.p === k} className={f.p === k ? "on" : ""} disabled={busy || (onServer && k === "local")}
          title={onServer && k === "local" ? "This is the server — Local is for the laptop" : undefined} onClick={() => pick(k)}>{P.label}</button>)}</div></div>
    {onServer && <p id="fl-server"><b>This is the server</b> — it keeps the Server settings by itself (Local is for the laptop, and a larger number is refused here).</p>}
    {/* owner 2026-11-28: "in the admin itself identify the cores" — the processor the engine runs on and its share of it */}
    <div className="fl-row" id="fl-machine" style={{ gap: 18, flexWrap: "wrap" }}>
      {/* round 59 (owner 2026-11-29: "Lens must understand the CPU, cores and RAM and change the type itself"): what the engine found */}
      <span><small style={{ color: "var(--t3)" }}>Found</small><br/><b id="fl-found">{m.host === "local" ? "Laptop / PC" : m.host === "server" ? "Server" : "—"}</b>{m.host_why ? <small style={{ color: "var(--t3)" }}> · {m.host_why}</small> : null}</span>
      <span><small style={{ color: "var(--t3)" }}>Processor</small><br/><b id="fl-cpu">{m.cpu || "—"}</b>{m.arch ? ` · ${m.arch}` : ""}</span>
      <span><small style={{ color: "var(--t3)" }}>Computer</small><br/><b>{m.computer_cores ?? "—"} cores</b></span>
      <span><small style={{ color: "var(--t3)" }}>Lens engine's share</small><br/><b id="fl-share">{m.cores ?? "—"} cores · {m.mem_gb ?? "—"} GB</b></span>
      <span><small style={{ color: "var(--t3)" }}>Safe at most</small><br/><b id="fl-safe">{safe.search_cores ?? "—"} cores a search · {safe.workers ?? "—"} backtests</b></span>
    </div>
    <p>{f.p === "custom" ? "Custom settings." : <>This is <b>{PROFILES[f.p].label}</b> — {PROFILES[f.p].note}.</>} It gives the Lens engine <b>{m.cores ?? "—"} cores</b> and <b>{m.mem_gb ?? "—"} GB</b>
      {" "}(of the computer's {m.computer_cores ?? "—"} cores; set in lens/.env){safe.workers ? <>; the most it can safely run is <b>{safe.workers} backtests at once</b> and <b>{safe.search_cores} cores a search</b></> : null}.
      {" "}<b>Server</b>: 1 download · {PROFILES.server.w(safe)} backtests · {PROFILES.server.sc(safe)} core{PROFILES.server.sc(safe) === 1 ? "" : "s"} a search · {PROFILES.server.c(safe).toLocaleString("en-IN")} combinations · 4 h.
      {" "}<b>Local</b>: 6 · {PROFILES.local.w(safe)} · {PROFILES.local.sc(safe)} · 1,00,00,000 · 12 h. Fine-tune below if you like — more cores than "safe at most" are
      {" "}not used (the engine stays at the safe number, so a search never runs the computer out of memory).</p>
    {warn && <div className="fl-warn">{warn}</div>}
    <div className="fl-row">
      {num("fl-dl", "Download pieces at once", "dl", 1, 8, 1, "Fyers requests in parallel — always within 80% of the plan")}
      {num("fl-w", "Backtests at once", "w", 1, 16, 1, "Lens users' backtests side by side; one is kept free while a search runs")}
      {num("fl-sc", "Cores for one search", "sc", 1, 32, 1, `Settings tested at once, and the report's steps — safe at most ${safe.search_cores ?? "—"} here`)}</div>
    <h3 style={{ marginTop: 4 }}>Search limits (Lens · Find the best settings)</h3>
    <p>How big one search may be. Above the combinations limit, Lens users must use the smart search or fewer values; a search that reaches the time
      limit stops and shows what it tested. Lens shows the expected time before it starts.</p>
    <div className="fl-row">
      {num("fl-lim-c", "Combinations at most", "c", 100, 10000000, 1000)}
      {num("fl-lim-h", "Hours at most", "h", 0.25, 72, 0.25)}
      <button type="button" className="ln-btn go" id="fl-lim-save" disabled={busy} onClick={() => send(f, "Saved — used from the next step")}>Save</button></div>
    <small style={{ color: "var(--t3)" }}>Now: {L.profile === "local" ? "Local" : L.profile === "custom" ? "Custom" : "Server"} · downloads {L.dl_at_once ?? 1} at once · {L.engine_workers ?? 2} backtests at once{safe.workers && L.engine_workers > safe.workers ? ` (runs ${safe.workers})` : ""} ·
      {" "}{L.search_cores ?? 1} cores a search{safe.search_cores && L.search_cores > safe.search_cores ? ` (runs ${safe.search_cores})` : ""} · {Number(L.opt_max_combos).toLocaleString("en-IN")} combinations · {L.opt_max_hours} h{L.updated_by ? ` · set by ${L.updated_by}` : ""}</small>
  </div>);
}

// Backtest data (the admin's control; backtests themselves run in the Lens app): the day blocks the engine reads, built from the downloads
function BacktestData({ api, notify }) {
  const [d, setD] = useState(null), [width, setWidth] = useState(25), [busy, setBusy] = useState(false);
  const load = () => api("/api/admin/lens/bt/info").then(setD).catch(e => notify(e.message, "err"));
  const live = d && d.builds.some(b => ["queued", "running"].includes(b.status));
  useEffect(() => { load(); }, []);
  useEffect(() => { const t = setInterval(load, live ? 3000 : 30000); return () => clearInterval(t); }, [live]);
  if (!d) return <div className="ln-empty">Loading…</div>;
  const build = async () => {
    setBusy(true);
    try { await api("/api/admin/lens/bt/blocks", { method: "POST", json: { width } }); notify("Building the backtest data"); await load(); }
    catch (e) { notify(e.message, "err"); } finally { setBusy(false); }
  };
  return (<>
    <div className="fl-card"><h3>Data for the Lens backtests</h3>
      <p>Lens users' backtests read ready-made day blocks built from the downloads above. Build again after new downloads. Quantity uses today's lot size (refreshed daily from Fyers' symbol list).</p>
      <div className="ln-tw"><table className="ln-t" id="fl-blocks"><thead><tr><th>Index</th><th>Days</th><th>From → to</th><th>With options</th><th>With futures</th><th className="num">Size</th><th>Built</th><th>Lot today</th></tr></thead>
        <tbody>{["NIFTY", "BANKNIFTY", "SENSEX"].map(i => { const b = d.blocks[i], l = d.lots.find(x => x.idx === i);
          return <tr key={i}><td><b>{i}</b></td><td>{b ? b.days : "—"}</td><td>{b ? `${b.first} → ${b.last}` : "not built"}</td><td>{b ? b.with_options : "—"}</td><td>{b ? b.with_futures : "—"}</td>
            <td className="num">{b ? `${(b.bytes / 1e6).toFixed(1)} MB` : "—"}</td><td>{b ? b.built_at : "—"}</td><td title={l && l.source}>{l ? l.lot : "—"}</td></tr>; })}</tbody></table></div>
      <div className="fl-row"><label className="fl-f" style={{ maxWidth: 220 }}>Strikes kept around each day's range ±{width}
        <input type="range" min="5" max="60" step="5" value={width} onChange={e => setWidth(+e.target.value)}/></label>
        <button type="button" className="ln-btn go" id="fl-build" disabled={busy || live} onClick={build}>{live ? "Building…" : "Build backtest data"}</button></div>
      {d.builds.length > 0 && <small style={{ color: "var(--t3)" }}>Last build: {d.builds[0].status}{d.builds[0].message ? ` · ${d.builds[0].message}` : ""} · by {d.builds[0].by_admin}</small>}
    </div>
    <div className="fl-k"><div><span>Backtests in 7 days</span><b>{d.usage.runs}</b><small>by {d.usage.people} people · {d.usage.open} running now</small></div>
      {d.searches && <div><span>Best-settings searches in 7 days</span><b>{d.searches.n}</b><small>{d.searches.open} running now</small></div>}</div>
    {d.limits && <SearchLimits d={d} api={api} notify={notify} onSaved={load}/>}
  </>);
}

// The data console (owner 2026-11-24: "a better data management console in the admin — what data I have, from and to; load specific data
// before and after what I have; load one index alone; very user friendly; for governance and maintenance"). Everything in plain words:
// what is stored per index and data set (with how far back Fyers goes), Load (newer / older / a range / everything — sized before it
// starts), Delete (shown before it happens), upkeep, and a log of who did what.
const SET_TXT = { spot: "Index (1 minute)", fut: "Futures", weekly: "Weekly options", monthly: "Monthly options" };
const SET_KEY = { spot: "spot", fut: "futures", weekly: "weekly", monthly: "monthly" };
const STATE_TXT = { ok: ["on", "Complete"], gaps: ["wait", "Has gaps"], loading: ["wait", "Loading"], empty: ["off", "Not loaded"] };
const DEFAULT_SETS = { NIFTY: { spot: true, futures: true, weekly: true, monthly: true }, BANKNIFTY: { spot: true, futures: true, weekly: false, monthly: true },
  SENSEX: { spot: true, futures: true, weekly: true, monthly: false } };
const DATA_JOBS = ["bulk", "update", "delete", "nightly", "speed"];
const fmtD = s => s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
const addDays = (s, k) => new Date(new Date(s).getTime() + k * 864e5).toISOString().slice(0, 10);
const size = b => b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${(b / 1e6).toFixed(1)} MB`;
const dur = m => m == null ? "—" : m < 60 ? `about ${Math.max(1, m)} min` : `about ${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}`;
const setsTxt = sets => Object.entries(sets || {}).filter(([, v]) => Object.values(v).some(Boolean))
  .map(([i, v]) => `${i} (${Object.keys(SET_KEY).filter(k => v[SET_KEY[k]]).map(k => SET_TXT[k].toLowerCase()).join(", ")})`).join(" · ");

// a job in one plain sentence (the log and the running bar)
function describe(j) {
  const p = j.params || {};
  if (j.kind === "bulk") return `Load ${setsTxt(p.sets) || (p.indices || []).join(", ")} · ${p.starts ? "newer days" : `from ${fmtD(p.spot_from || p.start)}${p.opt_from ? ` (options ${fmtD(p.opt_from)})` : ""}`} → ${p.end ? fmtD(p.end) : "the latest day"} · ±${p.strikes} strikes${p.near_only ? " · near contract only" : ""}`;
  if (j.kind === "update") return `Bring everything up to ${p.end ? fmtD(p.end) : "the latest day"}`;
  if (j.kind === "nightly") return "Evening update (automatic)";
  if (j.kind === "delete") return (p.idx === "all" && p.dataset === "all" && p.scope === "all") ? "Clear everything"
    : `Delete ${p.idx === "all" ? "every index" : p.idx} · ${p.dataset === "all" ? "all data" : SET_TXT[p.dataset].toLowerCase()}${p.scope === "before" ? ` before ${fmtD(p.date)}` : p.scope === "after" ? ` after ${fmtD(p.date)}` : ""}`;
  return KIND[j.kind] || j.kind;
}
function result(j) {
  const p = j.progress || {};
  if (j.kind === "delete") return p.removed_pieces != null ? `${n(p.removed_pieces)} pieces · ${n(p.freed_mb)} MB removed` : j.message;
  if (["bulk", "update", "nightly", "speed"].includes(j.kind) && p.total != null) return `${n(p.done)} of ${n(p.total)} pieces · ${p.gb ?? 0} GB${p.failed ? ` · ${n(p.failed)} failed` : ""}${p.skipped ? ` · skipped ${p.skipped}` : ""}`;
  return j.message || (p.step || "");
}

function Timeline({ r, end }) {
  const a = +new Date(r.avail_from), b = +new Date(end), span = Math.max(1, b - a);
  const l = r.first ? Math.max(0, (+new Date(r.first) - a) / span) : 0, w = r.first ? Math.max(0.006, (+new Date(r.last) - +new Date(r.first)) / span) : 0;
  return (<div className="dc-tl" title={`Fyers has it from ${fmtD(r.avail_from)} · stored ${r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : "nothing"}`}>
    <div className="dc-tl-bar"><i className={r.state} style={{ left: `${100 * l}%`, width: `${100 * Math.min(w, 1 - l)}%` }}/></div>
    <div className="dc-tl-ax"><span>{new Date(r.avail_from).getFullYear()}</span><span>today</span></div></div>);
}

function Modal({ title, onClose, children, foot, id }) {
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k); }, []);
  return <div className="dc-back" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="dc-modal" role="dialog" aria-label={title} id={id}>
      <div className="dc-mh"><h3>{title}</h3><button type="button" className="dc-x" onClick={onClose} aria-label="Close">×</button></div>
      <div className="dc-mb">{children}</div><div className="dc-mf">{foot}</div></div></div>;
}

// the scripts (owner 2026-11-24: "the list for all the stocks — index, F&O, spot — with a search and filters"): the three main indices,
// the other F&O indices and the F&O stocks (spot + futures; a stock's options only when switched on), and spot-only stocks added by hand
// round 58 (owner 2026-11-28: "the commodities — gold, silver, crude oil first"): MCX commodities — their futures (the near one is the price line)
// and options of the near expiry; no spot
const GRP_TXT = { index: "Index", fno: "F&O stock", spot: "Spot", commodity: "Commodity" },
  GRP_MANY = { index: "Indices", fno: "F&O stocks", spot: "Spot stocks", commodity: "Commodities" };
const BASE = ["NIFTY", "BANKNIFTY", "SENSEX"];
const setTxt = (k, grp) => k === "spot" ? (grp === "index" ? "Index (1 minute)" : "Spot (1 minute)") : SET_TXT[k];
const setsOf = meta => !meta ? [] : meta.grp === "index" ? (BASE.includes(meta.k) ? ["spot", "fut", "weekly", "monthly"] : ["spot", "fut"])
  : meta.grp === "fno" ? ["spot", "fut", ...(meta.options ? ["monthly"] : [])] : meta.grp === "commodity" ? ["fut", ...(meta.options ? ["monthly"] : [])] : ["spot"];
const defaultSets = (i, meta) => DEFAULT_SETS[i] || { spot: !meta || meta.grp !== "commodity", futures: !!meta && meta.grp !== "spot", weekly: false,
  monthly: !!meta && (meta.grp === "fno" || meta.grp === "commodity") && !!meta.options };
const scriptList = m => Object.entries(m.scripts || {}).map(([k, v]) => ({ k, ...v }));

// a script chooser: a filter box over a list grouped by kind (225 scripts)
function ScriptSelect({ m, value, onChange, id, all }) {
  const [q, setQ] = useState("");
  const list = scriptList(m).filter(x => !q || x.k.includes(q.toUpperCase()) || (x.name || "").toUpperCase().includes(q.toUpperCase()) || x.k === value);
  return <div className="fl-row" style={{ gap: 6, flexWrap: "nowrap" }}>
    <input className="dc-q" placeholder="Filter…" value={q} onChange={e => setQ(e.target.value)} style={{ width: 110 }} aria-label="Filter the scripts"/>
    <select id={id} value={value} onChange={e => onChange(e.target.value)}>{all && <option value="all">Every script</option>}
      {["index", "fno", "commodity", "spot"].map(g => { const xs = list.filter(x => x.grp === g); return xs.length ? <optgroup key={g} label={GRP_MANY[g]}>
        {xs.map(x => <option key={x.k} value={x.k}>{x.k}{x.name && x.name !== x.k ? ` — ${x.name}` : ""}</option>)}</optgroup> : null; })}</select></div>;
}

// Load: what (script + data sets) and when (newer / older / a range / everything) — sized before it starts
function LoadDialog({ st, api, init, onClose, onStart }) {
  const m = st.market, row = (i, k) => m.sets.find(r => r.idx === i && r.set === k) || {};
  const meta0 = i => ({ k: i, ...(m.scripts[i] || { grp: "index" }) });
  const [idx, setIdx] = useState(init.idx), [sets, setSets] = useState(init.set ? { spot: false, futures: false, weekly: false, monthly: false, [SET_KEY[init.set]]: true } : defaultSets(init.idx, meta0(init.idx)));
  const meta = meta0(idx), allowed = setsOf(meta);
  const has = allowed.some(k => row(idx, k).first);
  const stored = (m.scripts[init.idx] || {}).width || 0;          // the strike band already loaded (±N)
  const [mode, setMode] = useState(init.mode || (has ? "later" : "all")), [from, setFrom] = useState(init.from || ""), [to, setTo] = useState(init.to || m.data_end), [strikes, setStrikes] = useState(init.strikes || stored || 20);
  const [near, setNear] = useState(true);
  const [est, setEst] = useState(null), [err, setErr] = useState("");
  const chosen = allowed.filter(k => sets[SET_KEY[k]]);
  const firsts = chosen.map(k => row(idx, k).first).filter(Boolean).sort();
  const av = row(idx, "spot").avail_from;
  const optFirst = ["weekly", "monthly"].map(k => row(idx, k).first).filter(Boolean).sort()[0];
  const mcxFrom = meta.grp === "commodity" ? row(idx, "fut").avail_from : null;   // a commodity: everything Fyers has (MCX from 11 Oct 2018)
  const params = mode === "all" ? { spot_from: av, opt_from: mcxFrom || m.defaults.opt_from, end: null }
    : mode === "later" ? { starts: { [idx]: { spot: row(idx, "spot").first || av, fut: row(idx, "fut").first || row(idx, "fut").avail_from || av,
        weekly: row(idx, "weekly").first || optFirst || m.defaults.opt_from, monthly: row(idx, "monthly").first || optFirst || m.defaults.opt_from } }, end: to }
    : mode === "earlier" ? { spot_from: from, opt_from: from, end: firsts.length ? addDays(firsts[firsts.length - 1], -1) : null }
    : { spot_from: from, opt_from: from, end: to };
  const ready = chosen.length && (mode === "all" || mode === "later" ? true : !!from) && (mode !== "range" || (to && to >= from)) && (mode !== "earlier" || firsts.length);
  const clean = Object.fromEntries(Object.entries(sets).map(([k, v]) => [k, v && allowed.includes(k === "futures" ? "fut" : k)]));
  const body = { sets: { [idx]: clean }, strikes, near_only: !!(near && (clean.weekly || clean.monthly)), ...params };
  useEffect(() => {
    if (!ready) { setEst(null); return; }
    const t = setTimeout(() => api("/api/admin/lens/fyers/estimate", { method: "POST", json: body }).then(setEst).catch(e => setErr(e.message)), 350);
    return () => clearTimeout(t);
  }, [JSON.stringify(body), ready]);
  const sentence = mode === "all" ? (meta.grp === "commodity" ? `Everything Fyers has: futures from ${fmtD(row(idx, "fut").avail_from)}${allowed.includes("monthly") ? `, near-expiry options from ${fmtD(mcxFrom)}` : ""} — up to the latest day (MCX, 09:00 – 23:55).`
    : `Everything Fyers has: the ${meta.grp === "index" ? "index" : "spot"} from ${fmtD(av)}${allowed.includes("fut") ? `, futures from ${fmtD(row(idx, "fut").avail_from)}` : ""}${allowed.some(k => k === "weekly" || k === "monthly") ? `, options from ${fmtD(m.defaults.opt_from)}` : ""} — up to the latest day.`)
    : mode === "later" ? `Newer days: from the day after what is stored, up to ${fmtD(to)}. Empty data sets start from their first day.`
    : mode === "earlier" ? (firsts.length ? `Older days: from ${from ? fmtD(from) : "the date you choose"} up to ${fmtD(addDays(firsts[firsts.length - 1], -1))} (the day before what is stored).` : "Nothing of this is stored yet — use Everything or A date range.")
    : `A date range: ${from ? fmtD(from) : "…"} → ${to ? fmtD(to) : "…"}.`;
  return (<Modal id="dc-load" title={`Load ${idx} data`} onClose={onClose} foot={<>
    <button type="button" className="ln-btn" onClick={onClose}>Cancel</button>
    <button type="button" className="ln-btn go" id="dc-load-start" disabled={!ready || !est} onClick={() => onStart(body)}>Start loading</button></>}>
    <div className="fl-row"><div className="fl-f" style={{ maxWidth: 380 }}><span>Script</span><ScriptSelect m={m} id="dc-load-idx" value={idx} onChange={v => { setIdx(v); setSets(defaultSets(v, meta0(v))); }}/></div>
      <div className="fl-f"><span>Data</span><div className="fl-row">{allowed.map(k => <label key={k} className="hp-switch"><input type="checkbox" data-set={k} checked={!!sets[SET_KEY[k]]}
        onChange={e => setSets({ ...sets, [SET_KEY[k]]: e.target.checked })}/>{setTxt(k, meta.grp)}</label>)}
        {meta.grp === "fno" && !meta.options && <small style={{ color: "var(--t3)" }}>Options off for this stock — switch them on in its row first.</small>}</div></div></div>
    <div className="fl-f"><span>Which days</span><div className="dc-seg" id="dc-load-mode">{[["later", "Newer days"], ["earlier", "Older days"], ["range", "A date range"], ["all", "Everything Fyers has"]].map(([k, l]) =>
      <button key={k} type="button" className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>)}</div></div>
    <div className="fl-row">
      {(mode === "earlier" || mode === "range") && <label className="fl-f" style={{ maxWidth: 200 }}>From<input id="dc-load-from" type="date" value={from} min={av} max={m.data_end} onChange={e => setFrom(e.target.value)}/></label>}
      {(mode === "later" || mode === "range") && <label className="fl-f" style={{ maxWidth: 200 }}>Up to<input id="dc-load-to" type="date" value={to} max={m.data_end} onChange={e => setTo(e.target.value)}/></label>}
      {(clean.weekly || clean.monthly) && <label className="fl-f" style={{ maxWidth: 260 }}>Option strikes around the money: ±{strikes}
        <input type="range" id="dc-load-strikes" min="5" max="60" step="5" value={strikes} onChange={e => setStrikes(+e.target.value)}/>
        {stored ? <small style={{ fontWeight: 500, color: strikes > stored ? "var(--long)" : "var(--t3)" }}>{strikes > stored
          ? `±${stored} is stored — only the strikes from ±${stored + 1} to ±${strikes} are fetched, nothing stored is downloaded again`
          : `±${stored} is stored`}</small> : null}</label>}</div>
    {(clean.weekly || clean.monthly) && <label className="hp-switch" style={{ alignItems: "flex-start" }}><input type="checkbox" id="dc-near" checked={near} onChange={e => setNear(e.target.checked)}/>
      <span><b>Near contract only</b> — each weekly contract only while it is the nearest (from the day after the previous expiry, as Fyers lists them, so moved
        expiry days are followed); each monthly contract only in its own month. About half the size. Without it, each contract also keeps the week (month) before:
        "next week / next month" legs, and history for indicators on the option from the first minute.</span></label>}
    <p className="fl-note" id="dc-load-what">{sentence} Only days not stored yet are fetched.</p>
    {est ? <div className="dc-est" id="dc-load-est"><b>{n(est.requests)} requests · {dur(est.minutes)} · about {size(est.bytes)}</b>
      <small>{est.lines.map(l => `${setTxt(l.set === "futures" ? "fut" : l.set, meta.grp)}: ${n(l.requests)}`).join(" · ") || "Everything asked for is stored already."} — {est.lanes || 1} at once, within Fyers' limit; a rough guide.</small>
      {est.lines.filter(l => l.reused).map(l => <small key={l.set} className="dc-reuse">{SET_TXT[l.set === "futures" ? "fut" : l.set]}: {n(l.reused)} contracts already have days stored
        {l.set === "monthly" ? " (their last week came with the weekly options — a monthly expiry is also that week's weekly one)" : ""} — those days are skipped; only the days still missing are fetched.</small>)}</div>
      : ready ? <small style={{ color: "var(--t3)" }}>Working out the size…</small> : null}
    {err && <div className="fl-warn">{err}</div>}
  </Modal>);
}

// Delete: which script, which data, everything / before / after a date — what goes is shown first
function DeleteDialog({ st, api, init, onClose, onDelete }) {
  const [p, setP] = useState({ idx: init.idx || "all", dataset: init.set || "all", scope: init.scope || "all", date: "" });
  const [pv, setPv] = useState(null), [ok, setOk] = useState(false), [word, setWord] = useState("");
  const clear = p.idx === "all" && p.dataset === "all" && p.scope === "all";
  const ready = p.scope === "all" || !!p.date;
  useEffect(() => { setPv(null); if (!ready) return; api("/api/admin/lens/fyers/preview", { method: "POST", json: { ...p, date: p.date || null } }).then(setPv).catch(() => setPv(null)); }, [JSON.stringify(p)]);
  return (<Modal id="dc-delete" title={clear ? "Clear everything" : "Delete data"} onClose={onClose} foot={<>
    <button type="button" className="ln-btn" onClick={onClose}>Cancel</button>
    <button type="button" className="ln-btn danger" id="dc-delete-go" disabled={!ready || !pv || !pv.pieces || !ok || (clear && word !== "CLEAR")}
      onClick={() => onDelete({ ...p, date: p.date || null, confirm: clear ? word : "" })}>{clear ? "Clear everything" : "Delete"}</button></>}>
    <div className="fl-row">
      <div className="fl-f" style={{ maxWidth: 380 }}><span>Script</span><ScriptSelect m={st.market} id="dc-del-idx" value={p.idx} all onChange={v => setP({ ...p, idx: v })}/></div>
      <label className="fl-f" style={{ maxWidth: 200 }}>Data<select id="dc-del-set" value={p.dataset} onChange={e => setP({ ...p, dataset: e.target.value })}><option value="all">All data</option>
        {Object.keys(SET_TXT).map(k => <option key={k} value={k}>{SET_TXT[k]}</option>)}</select></label>
      <label className="fl-f" style={{ maxWidth: 200 }}>Which<select id="dc-del-scope" value={p.scope} onChange={e => setP({ ...p, scope: e.target.value })}>
        <option value="all">Everything of it</option><option value="before">Before a date</option><option value="after">After a date</option></select></label>
      {p.scope !== "all" && <label className="fl-f" style={{ maxWidth: 180 }}>Date<input id="dc-del-date" type="date" value={p.date} onChange={e => setP({ ...p, date: e.target.value })}/></label>}</div>
    <p className="fl-note">Whole pieces are removed: index minutes in their pieces (up to 100 days), futures and options by expiry. Index levels and expiry lists stay, so a
      later load needs fewer requests. The backtest data is rebuilt afterwards.</p>
    {pv && <div className="dc-est danger" id="dc-delete-what">{pv.pieces ? <><b>Removes {n(pv.pieces)} pieces · {n(pv.candles)} candles · {size(pv.bytes)}</b>
      <small>{fmtD(pv.from)} → {fmtD(pv.to)}</small></> : <b>Nothing stored matches.</b>}</div>}
    <label className="hp-switch"><input type="checkbox" id="dc-del-ok" checked={ok} onChange={e => setOk(e.target.checked)}/>I understand this cannot be undone</label>
    {clear && <label className="fl-f" style={{ maxWidth: 220 }}>Type CLEAR to confirm<input id="dc-del-word" value={word} onChange={e => setWord(e.target.value.trim())} autoComplete="off"/></label>}
  </Modal>);
}

// every F&O stock at once (owner 2026-11-25: "for F&O — load all the F&O spot and futures: a button"): spot and futures of all of them,
// a stock's options only where switched on; what is stored already is skipped (only the missing days are fetched) — sized before it starts
function FnoDialog({ st, api, onClose, onStart }) {
  const fno = scriptList(st.market).filter(x => x.grp === "fno");
  const [data, setData] = useState({ spot: true, futures: true, options: false }), [est, setEst] = useState(null), [err, setErr] = useState("");
  const withOpt = fno.filter(x => x.options).length;
  const sets = Object.fromEntries(fno.map(x => [x.k, { spot: data.spot, futures: data.futures, weekly: false, monthly: data.options && !!x.options }])
    .filter(([, v]) => v.spot || v.futures || v.monthly));
  const body = { sets, end: null, near_only: true, strikes: 20 };
  const ready = Object.keys(sets).length > 0;
  useEffect(() => {
    setEst(null); setErr("");
    if (!ready) return;
    const t = setTimeout(() => api("/api/admin/lens/fyers/estimate", { method: "POST", json: body }).then(setEst).catch(e => setErr(e.message)), 350);
    return () => clearTimeout(t);
  }, [JSON.stringify(data)]);
  return (<Modal id="dc-fno" title={`Load all F&O stocks (${fno.length})`} onClose={onClose} foot={<>
    <button type="button" className="ln-btn" onClick={onClose}>Cancel</button>
    <button type="button" className="ln-btn go" id="dc-fno-start" disabled={!ready || !est || !est.requests} onClick={() => onStart(body)}>Start loading</button></>}>
    <div className="fl-row" id="dc-fno-data">{[["spot", "Spot (1 minute) — from 2017"], ["futures", "Futures — from 2018"], ["options", `Monthly options — the ${withOpt} stock${withOpt === 1 ? "" : "s"} switched on`]].map(([k, l]) =>
      <label key={k} className="hp-switch"><input type="checkbox" data-d={k} checked={data[k]} disabled={k === "options" && !withOpt} onChange={e => setData({ ...data, [k]: e.target.checked })}/>{l}</label>)}</div>
    <p className="fl-note">Everything Fyers has, up to the latest day, for every F&O stock. Days already stored are skipped. A stock's options load only when switched
      on in its row. Stocks are adjusted for splits and bonuses when the backtest data is built.</p>
    {est ? <div className="dc-est" id="dc-fno-est"><b>{est.requests ? `${n(est.requests)} requests · ${dur(est.minutes)} · about ${size(est.bytes)}` : "Nothing to fetch — already stored."}</b>
      <small>{(() => { const a = {}; est.lines.forEach(l => { a[l.set] = (a[l.set] || 0) + l.requests; }); return Object.entries(a).map(([k, v]) => `${SET_TXT[k === "futures" ? "fut" : k] || k}: ${n(v)}`).join(" · "); })()}
        {" "}— {est.lanes || 1} at once, within Fyers' limit; it can be paused and resumed.</small></div>
      : ready ? <small style={{ color: "var(--t3)" }}>Working out the size…</small> : <small style={{ color: "var(--t3)" }}>Choose at least one kind of data.</small>}
    {err && <div className="fl-warn">{err}</div>}
  </Modal>);
}

// a stock's splits and bonuses (owner 2026-11-24): Lens finds the plain ones in the prices (½, ⅓, ¼, ⅕, ⅒, ⅔ …) and lists them here;
// the admin switches one off, or adds one by hand (a 1:3 or 1:4 bonus is too small to tell from a real fall). A change rebuilds the stock.
const RATIOS = [[0.5, "½ — 1:1 bonus, or 1-for-2 split"], [1 / 3, "⅓ — 1-for-3 split / 2:1 bonus"], [0.25, "¼ — 1-for-4 split"], [0.2, "⅕ — 1-for-5 split"],
  [0.1, "⅒ — 1-for-10 split"], [2 / 3, "⅔ — 1:2 bonus"], [0.75, "¾ — 1:3 bonus"], [0.8, "⅘ — 1:4 bonus"], [0.4, "⅖ — 2-for-5 split"]];
const ratioTxt = r => { const m = RATIOS.find(([v]) => Math.abs(v - r) < 1e-4); return m ? m[1] : `× ${(+r).toFixed(4)}`; };
function CorpActions({ sym, rows, api, notify, reload }) {
  const [add, setAdd] = useState({ ex_date: "", ratio: 0.5 });
  const send = async (body, msg) => {
    try { await api("/api/admin/lens/corp", { method: "POST", json: { symbol: sym, ...body } }); notify(`${msg} — ${sym}'s backtest data is being rebuilt`); reload(); }
    catch (e) { notify(e.message, "err"); }
  };
  return <div className="dc-corp" data-corp={sym}><b>Splits & bonuses</b>
    <small style={{ color: "var(--t3)" }}>Prices before each ex-date are adjusted (× the ratio), volumes the other way — found in the prices, or added here.</small>
    {rows.map(r => <div key={r.ex_date} className="fl-row" data-ex={String(r.ex_date).slice(0, 10)}><span>{fmtD(r.ex_date)}</span><span>{ratioTxt(r.ratio)}</span>
      <span className={`fl-pill ${r.source === "detected" ? "wait" : "on"}`}>{r.source === "detected" ? "found in the prices" : "added by hand"}</span>
      <label className="hp-switch"><input type="checkbox" checked={r.active} onChange={e => send({ ex_date: String(r.ex_date).slice(0, 10), on: e.target.checked }, e.target.checked ? "Switched on" : "Switched off")}/>applied</label>
      <button type="button" className="ln-btn sm" onClick={() => send({ ex_date: String(r.ex_date).slice(0, 10), delete: true }, "Removed")}>Remove</button></div>)}
    {!rows.length && <small style={{ color: "var(--t3)" }}>None found or added.</small>}
    <div className="fl-row"><input type="date" value={add.ex_date} onChange={e => setAdd({ ...add, ex_date: e.target.value })} aria-label="Ex-date"/>
      <select value={add.ratio} onChange={e => setAdd({ ...add, ratio: +e.target.value })} aria-label="Ratio">{RATIOS.map(([v, l]) => <option key={l} value={v}>{l}</option>)}</select>
      <button type="button" className="ln-btn sm go" disabled={!add.ex_date} onClick={() => send({ ex_date: add.ex_date, ratio: add.ratio, on: true }, "Added")}>Add</button></div>
  </div>;
}

// one data set in a list cell: its state, a bar of what is stored (from Fyers' first day to today) and its dates — every cell the same
// width so the columns line up row under row (owner 2026-11-25: "the bar for the data I have, for all the scripts")
function SetCell({ r, label, end, none = "—" }) {
  if (!r) return <span className="dc-cell none">{label && <b className="dc-lbl">{label}</b>}{none}</span>;
  const a = +new Date(r.avail_from), b = +new Date(end || Date.now()), span = Math.max(1, b - a);
  const l = r.first ? Math.max(0, (+new Date(r.first) - a) / span) : 0, w = r.first ? Math.max(0.02, (+new Date(r.last) - +new Date(r.first)) / span) : 0;
  return <span className="dc-cell" title={`Fyers has it from ${fmtD(r.avail_from)} · stored ${r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : "nothing yet"}`}>
    {label && <b className="dc-lbl">{label}</b>}<span className={`fl-pill ${STATE_TXT[r.state][0]}`}>{STATE_TXT[r.state][1]}</span>
    <span className="dc-mini"><i className={r.state} style={{ left: `${100 * l}%`, width: `${100 * Math.min(w, 1 - l)}%` }}/></span>
    <small>{r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : `Fyers from ${new Date(r.avail_from).getFullYear()}`}</small></span>;
}

// the running data job: four numbers (owner 2026-11-25: "the 4 stats while collecting — bring them back"), the bar, pause / resume / cancel
function Running({ active, act }) {
  if (!active) return null;
  const p = active.progress || {}, pct = p.total ? Math.round(100 * (p.done || 0) / p.total) : null;
  return <div className="fl-card dc-run" id="dc-run">
    {p.total ? <div className="fl-k" id="dc-run-k">
      <div><span>Pieces</span><b>{pct}%</b><small>{n(p.done)} of {n(p.total)}</small></div>
      <div><span>Speed</span><b>{p.per_min ?? "—"}<small> a minute</small></b><small>{p.lanes > 1 ? `${p.lanes} at once` : "one at a time"} · within Fyers' limit</small></div>
      <div><span>Time left</span><b>{p.eta_min != null ? dur(p.eta_min).replace("about ", "") : "—"}</b><small>{p.phase === "downloading" ? "downloading" : p.phase || "starting"}</small></div>
      <div><span>Stored</span><b>{p.gb ?? 0} GB</b><small className={p.failed ? "dc-f" : ""} style={{ display: "inline" }}>{p.failed ? `${n(p.failed)} failed` : "none failed"}</small></div>
    </div> : null}
    <div className="fl-row"><span className={`fl-pill ${(STATUS[active.status] || ["wait"])[0]}`}>{(STATUS[active.status] || [0, active.status])[1]}</span><b style={{ flex: 1 }}>{describe(active)}</b>
      {active.status === "running" && <button type="button" className="ln-btn" onClick={() => act(active.id, "pause")}>Pause</button>}
      {["paused", "waiting", "failed"].includes(active.status) && <button type="button" className="ln-btn go" onClick={() => act(active.id, "resume")}>Resume</button>}
      <button type="button" className="ln-btn" onClick={() => window.confirm("Cancel this job? What is stored so far stays.") && act(active.id, "cancel")}>Cancel</button></div>
    {pct != null && <div className="fl-bar"><i style={{ width: `${pct}%` }}/></div>}
    <small style={{ color: "var(--t2)" }}>{pct != null ? "" : p.phase || "starting…"}
      {p.step ? `${pct != null ? "" : " · "}now: ${p.step}` : ""}{p.skipped ? ` · skipped ${p.skipped}` : ""}{active.message ? ` · ${active.message}` : ""}</small>
  </div>;
}

function DataConsole({ st, api, post, act, run, busy, notify, reload }) {
  const m = st.market, s = st.settings;
  const [dlg, setDlg] = useState(null), [logKind, setLogKind] = useState("all"), [q, setQ] = useState(""), [grp, setGrp] = useState("data"), [open, setOpen] = useState(null);
  const [show, setShow] = useState(60), [adding, setAdding] = useState(null);
  const active = st.jobs.find(j => DATA_JOBS.includes(j.kind) && ["queued", "running", "waiting", "paused"].includes(j.status));
  const lastData = st.jobs.find(j => ["bulk", "update", "nightly"].includes(j.kind));
  const t = m.sets.reduce((a, r) => ({ candles: a.candles + +r.candles, bytes: a.bytes + +r.bytes, waiting: a.waiting + r.waiting, failed: a.failed + r.failed }), { candles: 0, bytes: 0, waiting: 0, failed: 0 });
  const spotLast = m.sets.filter(r => r.set === "spot" && r.last).map(r => r.last).sort()[0];
  const stored = m.sets.some(r => r.first);
  const canLoad = s.connected && s.consent.on && !active;
  const why = !s.consent.on ? "Record Fyers' consent first (Fyers & limits → Compliance)." : !s.connected ? "Connect Fyers first (Fyers & limits → Connection)." : active ? "A data job is running — one at a time." : "";
  const start = async body => { if (await post("jobs", { kind: "bulk", ...body }, "Loading started")) setDlg(null); };
  const del = async body => { if (await post("jobs", { kind: "delete", ...body }, "Deleting")) setDlg(null); };
  const by = {};
  m.sets.forEach(r => { (by[r.idx] = by[r.idx] || {})[r.set] = r; });
  const all = scriptList(m).map(x => { const rs = Object.values(by[x.k] || {}); return { ...x, sets: by[x.k] || {}, has: rs.some(r => r.first), bytes: rs.reduce((a, r) => a + +r.bytes, 0),
    updated: rs.map(r => r.updated).filter(Boolean).sort().pop(), gaps: rs.some(r => r.state === "gaps"), loading: rs.some(r => r.state === "loading") }; });
  const order = { index: 0, commodity: 1, fno: 2, spot: 3 };
  const count = g => all.filter(x => g === "all" ? true : g === "data" ? x.has : x.grp === g).length;
  const Q = q.trim().toUpperCase();
  const list = all.filter(x => (grp === "all" || (grp === "data" ? x.has : x.grp === grp)) && (!Q || x.k.includes(Q) || (x.name || "").toUpperCase().includes(Q)))
    .sort((a, b) => (b.has - a.has) || (BASE.includes(b.k) - BASE.includes(a.k)) || (order[a.grp] - order[b.grp]) || a.k.localeCompare(b.k));
  const toggleOpt = async x => {
    try { await api(`/api/admin/lens/scripts/${encodeURIComponent(x.k)}`, { method: "POST", json: { options_on: !x.options } }); notify(`${x.k}: options ${x.options ? "off" : "on"}`); reload(); }
    catch (e) { notify(e.message, "err"); }
  };
  // switching a stock's options off stops loading them; what is stored stays unless deleted too (asked)
  const removeOpt = async x => {
    const stored = x.sets.monthly && x.sets.monthly.first;
    if (!window.confirm(`Remove ${x.k}'s options? They will not be loaded or kept up to date any more.${stored ? "\n\nThe options already stored stay — Delete them from the row if not needed." : ""}`)) return;
    await toggleOpt(x);
  };
  const refresh = async () => {
    try { const r = await api("/api/admin/lens/scripts/refresh", { method: "POST", json: {} }); notify(`Script list: ${r.added} new, ${r.updated} brought up to date`); reload(); }
    catch (e) { notify(e.message, "err"); }
  };
  // the options column: always a Weekly and a Monthly slot, so the cells line up; a stock has monthly options only, added or removed here
  const optCell = x => { const E = m.data_end;
    if (x.grp === "index") return <span className="dc-two"><SetCell r={BASE.includes(x.k) ? x.sets.weekly : null} label="Weekly" end={E}/><SetCell r={BASE.includes(x.k) ? x.sets.monthly : null} label="Monthly" end={E}/></span>;
    if (x.grp === "commodity") return <span className="dc-two"><SetCell label="Weekly" none="none on MCX"/>
      {x.options ? <SetCell r={x.sets.monthly} label="Monthly" end={E} none="switched on — not loaded yet"/> : <SetCell label="Monthly" none="off — Add options"/>}</span>;
    if (x.grp !== "fno") return <span className="dc-two"><SetCell label="Weekly"/><SetCell label="Monthly"/></span>;
    return <span className="dc-two"><SetCell label="Weekly" none="none for stocks"/>
      {x.options ? <span className="dc-cell"><SetCell r={x.sets.monthly} label="Monthly" end={E} none="switched on — not loaded yet"/>
          <button type="button" className="dc-opt-x" data-opt-off={x.k} onClick={e => { e.stopPropagation(); removeOpt(x); }}>Remove options</button></span>
        : <span className="dc-cell"><b className="dc-lbl">Monthly</b><button type="button" className="ln-btn sm" style={{ alignSelf: "flex-start" }} data-opt-on={x.k}
          onClick={e => { e.stopPropagation(); toggleOpt(x); }}>Add options</button></span>}</span>; };
  const log = st.jobs.filter(j => logKind === "all" || (logKind === "load" ? ["bulk", "update", "nightly"].includes(j.kind) : logKind === "delete" ? j.kind === "delete" : ["quality", "depth", "coverage", "speed"].includes(j.kind)));
  const issues = st.quality.filter(x => x.bad_ohlc > 0 || x.dup_ts > 0 || x.nonpos > 0).length;
  return (<>
    <Running active={active} act={act}/>
    <div className="dc-bar">
      <input className="dc-q" id="dc-search" placeholder="Search — RELIANCE, NIFTY, TATA…" value={q} onChange={e => { setQ(e.target.value); setShow(60); }} aria-label="Search the scripts"/>
      <div className="dc-seg" id="dc-groups">{[["data", "With data"], ["index", "Indices"], ["commodity", "Commodities"], ["fno", "F&O stocks"], ["spot", "Spot"], ["all", "All"]].map(([k, l]) =>
        <button key={k} type="button" data-grp={k} className={grp === k ? "on" : ""} onClick={() => { setGrp(k); setShow(60); }}>{l} <em>{count(k)}</em></button>)}</div>
      <span className="dc-sum">{size(t.bytes)} · {n(t.candles)} candles{spotLast ? ` · up to ${fmtD(spotLast)}` : ""}{t.failed ? ` · ${n(t.failed)} failed` : ""}</span>
      <button type="button" className="ln-btn sm" id="dc-refresh" onClick={refresh} title="Fyers' public symbol lists: new F&O stocks, today's lots and strike steps — no Fyers requests used">Refresh list</button>
      <button type="button" className="ln-btn sm go" id="dc-fno-btn" disabled={!canLoad} title={why} onClick={() => setDlg({ kind: "fno" })}>Load all F&O…</button>
      <button type="button" className="ln-btn sm" id="dc-add" onClick={() => setAdding("")}>+ Add a stock</button>
    </div>
    {why && <div className="fl-note">{why}</div>}
    <div className="ln-tw"><table className="ln-t dc-t dc-list" id="dc-list"><thead><tr><th>Script</th><th>Group</th><th>Spot / index (1 min)</th><th>Futures</th><th>Options</th><th className="num">Size</th><th>Updated</th><th/></tr></thead>
      <tbody>{list.slice(0, show).map(x => <React.Fragment key={x.k}>
        <tr className={`click${open === x.k ? " on" : ""}`} data-script={x.k} onClick={() => setOpen(open === x.k ? null : x.k)}>
          <td><b>{x.k}</b>{x.name && x.name !== x.k && <small>{x.name}</small>}</td><td><span className={`dc-grp ${x.grp}`}>{GRP_TXT[x.grp]}</span></td>
          <td>{x.grp === "commodity" ? <SetCell label="Spot" none="none — the near future is its price line"/> : <SetCell r={x.sets.spot} end={m.data_end}/>}</td><td><SetCell r={x.grp === "spot" ? null : x.sets.fut} end={m.data_end}/></td><td>{optCell(x)}</td>
          <td className="num">{x.bytes ? size(x.bytes) : "—"}</td><td>{x.updated ? fmtDT(x.updated) : "—"}</td>
          <td><div className="fl-row" style={{ flexWrap: "nowrap" }}>
            {x.gaps && <span className="fl-pill wait" title="Open the row: Fill gaps loads only what is missing">gaps</span>}
            <button type="button" className="ln-btn sm go" disabled={!canLoad} title={why} onClick={e => { e.stopPropagation(); setDlg({ kind: "load", idx: x.k }); }}>Load…</button></div></td></tr>
        {open === x.k && <tr className="dc-open"><td colSpan={8}>
          <div className="fl-row" style={{ marginBottom: 6 }}><b style={{ flex: 1 }}>{x.k}{x.lot ? <small style={{ display: "inline", marginLeft: 8 }}>lot {n(x.lot)}</small> : null}</b>
            <small style={{ color: "var(--t3)" }}>{m.blocks[x.k] ? `Backtest data: ${n(m.blocks[x.k].days)} days, ${m.blocks[x.k].first} → ${m.blocks[x.k].last}` : "Backtest data: not built"}</small>
            {(x.grp === "fno" || x.grp === "commodity") && <button type="button" className="ln-btn sm" onClick={() => x.options ? removeOpt(x) : toggleOpt(x)}>{x.options ? "Remove options" : "Add options"}</button>}
            <button type="button" className="ln-btn sm" disabled={!!active || !x.has} onClick={() => setDlg({ kind: "delete", idx: x.k, set: "all" })}>Delete…</button></div>
          <table className="ln-t dc-t"><thead><tr><th>Data</th><th>State</th><th>From → to</th><th style={{ minWidth: 160 }}>Since Fyers' first day</th>
            <th className="num">Contracts</th><th className="num">Strikes</th><th className="num">Missing</th><th className="num">Candles</th><th className="num">Size</th><th>Updated</th><th/></tr></thead>
            <tbody>{setsOf(x).map(k => x.sets[k]).filter(Boolean).map(r => <tr key={r.set} data-set={r.set}>
              <td><b>{setTxt(r.set, x.grp)}</b></td><td><span className={`fl-pill ${STATE_TXT[r.state][0]}`}>{STATE_TXT[r.state][1]}</span></td>
              <td>{r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : <span style={{ color: "var(--t3)" }}>Fyers has it from {fmtD(r.avail_from)}</span>}</td>
              <td><Timeline r={r} end={m.data_end}/></td>
              <td className="num">{r.set === "spot" ? "—" : n(r.expiries)}</td><td className="num">{r.set === "weekly" || r.set === "monthly" ? (r.strikes ? <>{r.strikes}{x.width ? <small>±{x.width} around the money</small> : null}</> : "—") : "—"}</td>
              <td className="num" title={r.set === "spot" ? "trading days without minutes" : "expiries between the first and last stored one that are not stored (expiry dates on market holidays are not counted)"}>
                {r.first ? (r.missing ? `${n(r.missing)} ${r.set === "spot" ? "days" : "expiries"}` : "none") : "—"}{r.failed ? <small className="dc-f">{n(r.failed)} failed</small> : null}
                {r.fyers_none ? <small style={{ display: "block", color: "var(--t3)" }} title="Fyers answered 'no data' for every contract of these expiries — nothing to download">{n(r.fyers_none)} with no data at Fyers</small> : null}</td>
              <td className="num">{n(r.candles)}</td><td className="num">{size(+r.bytes)}</td><td>{r.updated ? fmtDT(r.updated) : "—"}</td>
              <td><div className="fl-row" style={{ flexWrap: "nowrap" }}>
                {(r.set === "weekly" || r.set === "monthly") && r.first && <button type="button" className="ln-btn sm" disabled={!canLoad} data-wider={r.set}
                  title="Add strikes further from the money for the same dates — only the strikes not stored yet are fetched"
                  onClick={() => setDlg({ kind: "load", idx: x.k, set: r.set, mode: "range", from: r.first, to: r.last, strikes: Math.min(60, (x.width || 20) + 20) })}>More strikes…</button>}
                {r.state === "gaps" && <button type="button" className="ln-btn sm go" disabled={!canLoad} data-fill={r.set} title="Loads only what is missing between its first and last day — stored contracts are skipped, failed pieces tried again"
                  onClick={() => setDlg({ kind: "load", idx: x.k, set: r.set, mode: "range", from: r.first, to: r.last })}>Fill gaps</button>}
                <button type="button" className="ln-btn sm" disabled={!canLoad} onClick={() => setDlg({ kind: "load", idx: x.k, set: r.set })}>Load</button>
                {r.first && <button type="button" className="ln-btn sm" disabled={!!active} onClick={() => setDlg({ kind: "delete", idx: x.k, set: r.set })}>Delete</button>}</div></td></tr>)}</tbody></table>
          {x.grp !== "index" && x.grp !== "commodity" && <CorpActions sym={x.k} rows={(m.corp || []).filter(r => r.symbol === x.k)} api={api} notify={notify} reload={reload}/>}
        </td></tr>}
      </React.Fragment>)}
      {!list.length && <tr><td colSpan={8} className="ln-empty">No script matches.</td></tr>}</tbody></table></div>
    {list.length > show && <button type="button" className="ln-btn" style={{ alignSelf: "flex-start" }} onClick={() => setShow(show + 100)}>Show {Math.min(100, list.length - show)} more of {list.length - show}</button>}
    <div className="fl-grid">
      <div className="fl-card" id="dc-upkeep"><h3>Upkeep</h3>
        <div className="fl-row"><button type="button" className="ln-btn" id="dc-check" disabled={busy} onClick={() => run("quality")}>Check the data</button>
          <small style={{ color: "var(--t2)" }}>{st.quality.length ? `${n(st.quality.length)} files checked · ${issues ? `${issues} with problems (Fyers & limits → Data checks)` : "no problems"}` : "Not checked yet"}</small></div>
        <small style={{ color: "var(--t3)" }}>Reads every stored file (no Fyers requests): repeated minutes, a high below the low, zero or negative prices, missing days.</small>
        <div className="fl-row"><button type="button" className="ln-btn" id="dc-retry" disabled={!t.failed || !lastData || !!active} onClick={() => act(lastData.id, "retry_failed")}>Try failed pieces again ({n(t.failed)})</button></div>
        <small style={{ color: "var(--t3)" }}>A piece fails when Fyers refused or errored after 4 tries; this asks for those pieces again. An empty answer is asked twice by itself.</small>
        <div className="fl-row"><button type="button" className="ln-btn danger" id="dc-clear" disabled={!!active || !stored} onClick={() => setDlg({ kind: "delete", idx: "all", set: "all", scope: "all" })}>Clear everything…</button></div>
        <small style={{ color: "var(--t3)" }}>Deletes all downloaded data and the backtest data built from it (asks to type CLEAR). For a fresh start only.</small></div>
    </div>
    <div className="fl-card" id="dc-log"><div className="fl-row"><h3 style={{ flex: 1 }}>Activity log</h3>
      <div className="dc-seg">{[["all", "All"], ["load", "Loads"], ["delete", "Deletes"], ["check", "Checks & tests"]].map(([k, l]) => <button key={k} type="button" className={logKind === k ? "on" : ""} onClick={() => setLogKind(k)}>{l}</button>)}</div>
      <button type="button" className="ln-btn" onClick={() => exportRows("lens-data-log", ["When", "Who", "What", "Result", "Status", "Finished"],
        log.map(j => [fmtDT(j.created_at), j.by_admin, describe(j), result(j), j.status, fmtDT(j.ended_at)]))}>⬇ Excel</button></div>
      <div className="ln-tw"><table className="ln-t"><thead><tr><th>When</th><th>Who</th><th>What</th><th>Result</th><th>Status</th></tr></thead>
        <tbody>{log.slice(0, 60).map(j => <tr key={j.id}><td>{fmtDT(j.created_at)}</td><td>{j.by_admin || "—"}</td><td style={{ whiteSpace: "normal" }}>{describe(j)}</td>
          <td style={{ whiteSpace: "normal" }}>{result(j)}</td><td><span className={`fl-pill ${(STATUS[j.status] || ["wait"])[0]}`}>{(STATUS[j.status] || [0, j.status])[1]}</span></td></tr>)}
          {!log.length && <tr><td colSpan={5} className="ln-empty">Nothing yet.</td></tr>}</tbody></table></div></div>
    {dlg && dlg.kind === "load" && <LoadDialog st={st} api={api} init={dlg} onClose={() => setDlg(null)} onStart={start}/>}
    {dlg && dlg.kind === "fno" && <FnoDialog st={st} api={api} onClose={() => setDlg(null)} onStart={start}/>}
    {dlg && dlg.kind === "delete" && <DeleteDialog st={st} api={api} init={dlg} onClose={() => setDlg(null)} onDelete={del}/>}
    {adding != null && <Modal id="dc-addstock" title="Add a stock (spot only)" onClose={() => setAdding(null)} foot={<>
      <button type="button" className="ln-btn" onClick={() => setAdding(null)}>Cancel</button>
      <button type="button" className="ln-btn go" id="dc-add-go" disabled={!/^[A-Z0-9&\-_]{1,30}$/.test(adding)} onClick={async () => {
        try { await api("/api/admin/lens/scripts", { method: "POST", json: { spot: `NSE:${adding}-EQ` } }); notify(`${adding} added (spot only)`); setAdding(null); reload(); }
        catch (e) { notify(e.message, "err"); } }}>Add</button></>}>
      <p className="fl-note">F&O stocks are in the list already (Refresh list keeps it current). Add a stock outside F&O here — its 1-minute spot data can then be loaded.</p>
      <label className="fl-f" style={{ maxWidth: 260 }}>NSE symbol<input id="dc-add-sym" value={adding} onChange={e => setAdding(e.target.value.toUpperCase().trim())} placeholder="e.g. IRCTC"/></label>
    </Modal>}
  </>);
}

// Up to date (owner 2026-11-24: "a separate tab: all the scripts, specific scripts or groups — indices, F&O stocks, spot; F&O stocks without
// options unless asked"): bring stored data up to a date, or load scripts not loaded yet — chosen by all / group / script, and by data
function UpToDate({ st, api, post, run, act, notify }) {
  const m = st.market, s = st.settings;
  const [what, setWhat] = useState("stored"), [who, setWho] = useState("all"), [groups, setGroups] = useState({ index: true, fno: true, spot: true, commodity: true });
  const [picked, setPicked] = useState([]), [q, setQ] = useState(""), [data, setData] = useState({ spot: true, futures: true, options: true });
  const [end, setEnd] = useState(m.data_end), [est, setEst] = useState(null), [err, setErr] = useState("");
  const active = st.jobs.find(j => DATA_JOBS.includes(j.kind) && ["queued", "running", "waiting", "paused"].includes(j.status));
  const canLoad = s.connected && s.consent.on && !active;
  const by = {};
  m.sets.forEach(r => { if (r.first) by[r.idx] = true; });
  const scripts = scriptList(m).map(x => ({ ...x, has: !!by[x.k] }));
  const pool = scripts.filter(x => what === "stored" ? x.has : !x.has);
  const chosen = pool.filter(x => who === "all" || (who === "groups" ? groups[x.grp] : picked.includes(x.k)));
  const dataList = Object.keys(data).filter(k => data[k]);
  const pick = { ...(who === "pick" ? { symbols: picked } : who === "groups" ? { groups: Object.keys(groups).filter(g => groups[g]) } : {}), data: dataList };
  // a first load: everything Fyers has of the chosen data — a stock's options only when switched on for it
  const newSets = Object.fromEntries(chosen.map(x => [x.k, { spot: !!data.spot && x.grp !== "commodity", futures: !!data.futures && x.grp !== "spot",
    weekly: !!data.options && x.grp === "index" && !!(DEFAULT_SETS[x.k] || {}).weekly,
    monthly: !!data.options && (((x.grp === "fno" || x.grp === "commodity") && !!x.options) || (x.grp === "index" && !!(DEFAULT_SETS[x.k] || {}).monthly)) }]));
  const body = what === "stored" ? { update: true, end, pick } : { sets: newSets, end: null, near_only: true, strikes: 20 };
  const ready = chosen.length > 0 && dataList.length > 0;
  useEffect(() => {
    setEst(null); setErr("");
    if (!ready) return;
    const t = setTimeout(() => api("/api/admin/lens/fyers/estimate", { method: "POST", json: body }).then(setEst).catch(e => setErr(e.message)), 400);
    return () => clearTimeout(t);
  }, [JSON.stringify(body), ready]);
  const go = () => what === "stored" ? run("update", { end, pick }) : post("jobs", { kind: "bulk", ...body }, "Loading started");
  const Q = q.trim().toUpperCase();
  return (<>
    <Running active={active} act={act}/>
    <div className="fl-card" id="ud-card">
      <div className="ud-grid">
        <div className="fl-f"><span>What</span><div className="dc-seg" id="ud-what">{[["stored", "Bring stored data up to date"], ["new", "First load of scripts not loaded yet"]].map(([k, l]) =>
          <button key={k} type="button" className={what === k ? "on" : ""} onClick={() => { setWhat(k); setPicked([]); }}>{l}</button>)}</div></div>
        <div className="fl-f"><span>Which scripts</span><div className="dc-seg" id="ud-who">{[["all", `All (${pool.length})`], ["groups", "Groups"], ["pick", "Choose scripts"]].map(([k, l]) =>
          <button key={k} type="button" className={who === k ? "on" : ""} onClick={() => setWho(k)}>{l}</button>)}</div></div>
        <div className="fl-f"><span>Data</span><div className="fl-row" id="ud-data">{[["spot", "Spot / index"], ["futures", "Futures"], ["options", "Options"]].map(([k, l]) =>
          <label key={k} className="hp-switch"><input type="checkbox" data-d={k} checked={data[k]} onChange={e => setData({ ...data, [k]: e.target.checked })}/>{l}</label>)}</div></div>
        {what === "stored" && <label className="fl-f" style={{ maxWidth: 170 }}>Up to<input id="ud-end" type="date" value={end} max={m.data_end} onChange={e => setEnd(e.target.value)}/></label>}
      </div>
      {who === "groups" && <div className="fl-row" id="ud-groups">{["index", "commodity", "fno", "spot"].map(g => { const k = pool.filter(x => x.grp === g).length;
        return <label key={g} className="hp-switch"><input type="checkbox" data-g={g} checked={groups[g]} onChange={e => setGroups({ ...groups, [g]: e.target.checked })}/>{GRP_MANY[g]} ({k})</label>; })}</div>}
      {who === "pick" && <div className="ud-pick">
        <input className="dc-q" id="ud-q" placeholder="Search a script…" value={q} onChange={e => setQ(e.target.value)} aria-label="Search the scripts"/>
        <div className="ud-chips">{picked.map(k => <span key={k} className="fl-pill on" data-picked={k}>{k}<button type="button" className="dc-x sm" aria-label={`Remove ${k}`} onClick={() => setPicked(picked.filter(x => x !== k))}>×</button></span>)}
          {!picked.length && <small style={{ color: "var(--t3)" }}>None chosen yet.</small>}</div>
        <div className="ud-list">{pool.filter(x => !picked.includes(x.k) && (!Q || x.k.includes(Q) || (x.name || "").toUpperCase().includes(Q))).slice(0, 40).map(x =>
          <button key={x.k} type="button" className="ud-opt" data-add={x.k} onClick={() => setPicked([...picked, x.k])}><b>{x.k}</b><small>{GRP_TXT[x.grp]}{x.name && x.name !== x.k ? ` · ${x.name}` : ""}</small></button>)}</div></div>}
      <p className="fl-note" id="ud-what-note">{what === "stored" ? `Each chosen script gets the newer days of the data it already has, up to ${fmtD(end)} — nothing older is fetched.`
        : "Everything Fyers has of the chosen data: spot / index from Jul 2017, futures from Oct 2018. Weekly / monthly index options as set for each index; a stock's options only when switched on in its row (Data console)."}
        {data.options ? " Options: only for indices and the stocks whose options are switched on." : " No options."} {chosen.length} script{chosen.length === 1 ? "" : "s"} chosen.</p>
      {est ? <div className="dc-est" id="ud-est"><b>{est.requests ? `${n(est.requests)} requests · ${dur(est.minutes)} · about ${size(est.bytes)}` : "Nothing to fetch — already up to date."}</b>
        {est.lines && est.lines.length > 0 && <small>{(() => { const a = {}; est.lines.forEach(l => { a[l.set] = (a[l.set] || 0) + l.requests; }); return Object.entries(a).map(([k, v]) => `${SET_TXT[k === "futures" ? "fut" : k] || k}: ${n(v)}`).join(" · "); })()}</small>}</div>
        : ready ? <small style={{ color: "var(--t3)" }}>Working out the size…</small> : <small style={{ color: "var(--t3)" }}>Choose at least one script and one kind of data.</small>}
      {err && <div className="fl-warn">{err}</div>}
      <div className="fl-row"><button type="button" className="ln-btn go" id="ud-go" disabled={!canLoad || !ready || !est || !est.requests} onClick={go}>{what === "stored" ? "Bring up to date" : "Start the first load"}</button>
        {!canLoad && <small style={{ color: "var(--t3)" }}>{active ? "A data job is running — one at a time." : "Connect Fyers and record the consent first."}</small>}</div>
    </div>
    <div className="fl-card" id="ud-evening"><h3>Every evening</h3>
      <label className="hp-switch"><input type="checkbox" id="dc-nightly" checked={s.nightly_on !== false} onChange={e => post("settings", { nightly_on: e.target.checked }, e.target.checked ? "Evening update on" : "Evening update off")}/>
        Every weekday at 18:45, bring everything stored up to the day by itself (only the new day — a few hundred requests)</label></div>
    <Jobs jobs={st.jobs} act={act} kinds={["update", "nightly", "bulk"]}/>
  </>);
}

// view = the Lens admin tab: data (the console) · update (Up to date) · blocks (Backtest data) · fyers (connection, usage, tests, checks,
// depth, compliance) · none (another tab: the status keeps coming for the corner, onStatus)
export function FyersLab({ api, notify, view = "data", onStatus }) {
  const [st, setSt] = useState(null), [sub, setSub] = useState("connect"), [busy, setBusy] = useState(false);
  const [form, setForm] = useState(null), [consent, setConsent] = useState(null), [link, setLink] = useState("");
  // what to download, per index (owner 2026-11-21: NIFTY weekly + monthly, SENSEX weekly, BANKNIFTY monthly — "download only what I need")
  const load = () => api("/api/admin/lens/fyers/status").then(s => {
    setSt(s);
    if (onStatus) onStatus(s);
    setForm(f => f || { app_id: s.settings.app_id, secret: "", redirect_uri: s.settings.redirect_uri || FYERS_PAGE, plan: s.settings.plan });
    setConsent(c => c || { on: s.settings.consent.on || "", ref: s.settings.consent.ref || "", note: s.settings.consent.note || "" });
  }).catch(e => notify(e.message, "err"));
  const live = st && st.jobs.some(j => ["queued", "running"].includes(j.status));
  useEffect(() => { load(); }, []);
  useEffect(() => { const t = setInterval(load, live ? 4000 : 30000); return () => clearInterval(t); }, [live]);
  const post = async (path, json, ok) => {
    setBusy(true);
    try { const r = await api(`/api/admin/lens/fyers/${path}`, { method: "POST", json }); if (ok) notify(ok); await load(); return r; }
    catch (e) { notify(e.message, "err"); } finally { setBusy(false); }
  };
  const act = (id, action) => post(`jobs/${id}`, { action }, { pause: "Pausing", resume: "Resumed", cancel: "Cancelled", retry_failed: "Failed items queued again" }[action]);
  const run = (kind, extra = {}) => post("jobs", { kind, ...extra }, `${KIND[kind]} queued`);
  if (!st || !form) return view === "none" ? null : <div className="ln-empty">Loading…</div>;
  const tab = view === "fyers" ? sub : view;
  const s = st.settings, u = st.usage, standard = s.plan === "standard";
  const man = st.manifest.reduce((a, r) => { a.total += r.n; a.bytes += r.bytes; a.rows += r.rows; if (["done", "no_data"].includes(r.status)) a.done += r.n; return a; }, { total: 0, done: 0, bytes: 0, rows: 0 });
  const conn = s.connected ? <span className="fl-pill on" id="fl-conn">Connected{s.profile ? ` · ${s.profile}` : ""}</span>
    : <span className="fl-pill off" id="fl-conn">{s.token_bad ? "Sign-in expired" : "Not connected"}</span>;
  const peak = Math.max(0, ...st.per_min.map(m => m.n)), avg = st.per_min.length ? (st.per_min.reduce((a, m) => a + m.n, 0) / st.per_min.length).toFixed(1) : 0;
  return (
    <div className="fl" id="fl">
      <style>{CSS}</style>
      {view === "fyers" && <div className="ln-chips fl-sub" role="tablist">{[["connect", "Connection"], ["usage", "Usage & limits"], ["tests", "Tests"],
        ["quality", "Data checks"], ["results", "Depth & coverage"], ["compliance", "Compliance"]].map(([k, l]) =>
        <button key={k} type="button" id={`fl-tab-${k}`} className={sub === k ? "on" : ""} onClick={() => setSub(k)}>{l}</button>)}</div>}

      {tab === "connect" && <div className="fl-grid">
        <div className="fl-card"><h3>Fyers app</h3>
          <p>From your Fyers API dashboard (myapi.fyers.in). The redirect address must be exactly the app's Redirect URL. Best: your own, https://lens.quantfriday.in/api/fyers/callback (the sign-in then finishes by itself). With Fyers' own page you paste the address once after signing in. Only the app's creator can sign in with it.</p>
          <label className="fl-f">App ID<input id="fl-app" value={form.app_id} onChange={e => setForm({ ...form, app_id: e.target.value.trim() })} placeholder="e.g. XB12345-100"/></label>
          <label className="fl-f">App secret {s.secret_set && <span className="fl-pill on">saved</span>}<input id="fl-secret" type="password" value={form.secret}
            onChange={e => setForm({ ...form, secret: e.target.value })} placeholder={s.secret_set ? "Leave empty to keep the saved one" : "Paste the secret"} autoComplete="off"/></label>
          <label className="fl-f">Redirect address<input id="fl-redirect" value={form.redirect_uri} onChange={e => setForm({ ...form, redirect_uri: e.target.value.trim() })}/></label>
          <label className="fl-f">Plan<select id="fl-plan" value={form.plan} onChange={e => setForm({ ...form, plan: e.target.value })}>
            <option value="standard">Standard (free): 50 a minute, 5,000 a day · minute history: last 1 year · expired F&O minutes: 10 requests a day</option>
            <option value="prime">Prime: 500 a minute, 5,00,000 a day · minute history from Jul 2017 · expired F&O from Oct 2018</option></select></label>
          <div className="fl-row"><button type="button" className="ln-btn go" id="fl-save" disabled={busy} onClick={async () => {
            const json = { app_id: form.app_id, redirect_uri: form.redirect_uri, plan: form.plan, ...(form.secret ? { secret: form.secret } : {}) };
            if (await post("settings", json, "Saved")) setForm(f => ({ ...f, secret: "" }));
          }}>Save</button></div>
        </div>
        <div className="fl-card"><h3>Connection</h3>
          <div className="fl-row">{conn}{s.token_at && <small style={{ color: "var(--t3)" }}>signed in {fmtDT(s.token_at)}</small>}</div>
          <p>Fyers' sign-in lasts one day (until 6:30 am).</p>
          {s.token_bad && <div className="fl-warn">Fyers refused the last sign-in: {s.token_bad}</div>}
          <div className="fl-row">
            <button type="button" className="ln-btn go" id="fl-connect" disabled={busy || !s.app_id || !s.secret_set} onClick={async () => {
              const r = await post("connect", {}); if (r && r.url) window.open(r.url, "_blank", "noopener");
            }}>{s.connected ? "Reconnect Fyers" : "Connect Fyers"}</button>
            {s.connected && <button type="button" className="ln-btn" onClick={() => post("disconnect", {}, "Disconnected")}>Disconnect</button>}
          </div>
          {s.redirect_uri === FYERS_PAGE ? <>
            <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, color: "var(--t2)", lineHeight: 1.7 }}>
              <li><b>Connect Fyers</b> opens Fyers in a new tab: sign in there.</li>
              <li>Fyers then shows its own page. Copy the <b>whole address</b> from that tab's address bar.</li>
              <li>Paste it here and press <b>Finish connecting</b> (within 10 minutes).</li></ol>
            <label className="fl-f">Address from Fyers' page<input id="fl-link" value={link} onChange={e => setLink(e.target.value)} placeholder="https://trade.fyers.in/api-login/redirect-uri/index.html?s=ok&code=200&auth_code=…" autoComplete="off"/></label>
            <div className="fl-row"><button type="button" className="ln-btn go" id="fl-finish" disabled={busy || !link.trim()} onClick={async () => {
              if (await post("code", { link: link.trim() }, "Fyers connected")) setLink("");
            }}>Finish connecting</button></div>
          </> : <p>After you sign in on Fyers, it returns to Lens by itself and shows "Fyers connected"; then come back here.</p>}
        </div>
      </div>}

      {tab === "data" && (st.market ? <DataConsole st={st} api={api} post={post} act={act} run={run} busy={busy} notify={notify} reload={load}/> : <div className="ln-empty">Update Lens to see the data console.</div>)}
      {tab === "update" && st.market && <UpToDate st={st} api={api} post={post} run={run} act={act} notify={notify}/>}

      {tab === "usage" && <>
        <div className="fl-k" id="fl-usage">
          <div><span>Requests today</span><b>{n(u.calls)}</b><small>{n(u.left_day)} left of {n(u.cap_day)} (80% of the plan)</small></div>
          {u.cap_expired != null && <div><span>Expired-contract minute requests</span><b>{u.expired} / {u.cap_expired}</b><small>{u.left_expired} left today</small></div>}
          <div><span>Limit hits (-429)</span><b>{n(u.limited)}</b><small>after 2 in a day the Lab stops until tomorrow (Fyers blocks after 3)</small></div>
          <div><span>Failed requests</span><b>{n(u.failed)}</b><small>today</small></div>
          <div><span>Average answer time</span><b>{u.avg_ms} ms</b><small>today</small></div>
          <div><span>Last 60 minutes</span><b>{peak}/min peak</b><small>{avg}/min on average · limit {st.limits.per_min}/min</small></div>
        </div>
        <div className="ln-tw"><table className="ln-t" id="fl-calls"><thead><tr><th>When</th><th>Request</th><th>Symbol</th><th>Result</th><th className="num">Rows</th><th className="num">ms</th></tr></thead>
          <tbody>{st.calls.map((c, i) => <tr key={i}><td>{fmtDT(c.at)}</td><td>{c.endpoint}</td><td>{c.symbol}</td>
            <td><span className={`ln-st ${c.ok ? "ok" : "failed"}`}>{c.ok ? "OK" : `${c.code ?? c.http}${c.note ? `: ${c.note}` : ""}`}</span></td>
            <td className="num">{n(c.rows)}</td><td className="num">{c.ms}</td></tr>)}
            {!st.calls.length && <tr><td colSpan={6} className="ln-empty">No requests yet.</td></tr>}</tbody></table></div>
      </>}

      {tab === "tests" && <>
        <div className="fl-grid">
          {[["depth", "History depth", "How far back 1-minute data really goes: the index, expired futures and expired options of each index. A few requests per index."],
            ["coverage", "Coverage", "For every year, two expiries per index: how many strikes are listed, and how complete the at-the-money option's last week is (missing minutes, open interest, Greeks)."],
            ["speed", "Speed test (Prime)", "Runs the real download for 10 minutes at 80% of the limits: requests a minute, errors, answer time, MB → how long the full download takes."]].map(([k, h, t]) =>
            <div key={k} className="fl-card"><h3>{h}</h3><p>{t}</p>
              {k === "speed" && standard ? <div className="fl-note">Needs the Prime plan.</div>
                : k === "speed" && !s.consent.on ? <div className="fl-note">Needs the consent recorded (it stores data).</div>
                : <div className="fl-row"><button type="button" className="ln-btn go" id={`fl-run-${k}`} disabled={busy || !s.connected} onClick={() => run(k)}>Run</button>
                  {!s.connected && <small style={{ color: "var(--t3)" }}>Connect Fyers first</small>}</div>}
              {standard && k !== "speed" && <small style={{ color: "var(--t3)" }}>Standard plan: at most {u.cap_expired} expired-contract requests a day — it waits for the next day when they run out.</small>}
            </div>)}
        </div>
        <Jobs jobs={st.jobs} act={act} kinds={["depth", "coverage", "speed"]}/>
      </>}

      {tab === "quality" && <>
        <div className="fl-row"><button type="button" className="ln-btn go" id="fl-run-quality" disabled={busy} onClick={() => run("quality")}>Check the stored data</button>
          {st.quality.length > 0 && <button type="button" className="ln-btn" onClick={() => exportRows("lens-data-checks", ["File", "Kind", "Index", "Candles", "Days", "Missing minutes %", "Duplicate times", "Bad candles", "Zero / negative prices", "Zero volume %", "From", "To"],
            st.quality.map(q => [q.path, q.kind, q.idx, q.rows, q.days, q.missing_pct, q.dup_ts, q.bad_ohlc, q.nonpos, q.zero_vol_pct, fmtDT(q.first_ts), fmtDT(q.last_ts)]))}>⬇ Excel</button>}</div>
        <p className="fl-note">Per file: candles, trading days, missing minutes (375 a day, 09:15–15:29), duplicate times, impossible candles (high below open/close or low above), zero or negative prices, and zero-volume minutes. No Fyers requests.</p>
        <Jobs jobs={st.jobs} act={act} kinds={["quality"]}/>
        <div className="ln-tw"><table className="ln-t" id="fl-quality"><thead><tr><th>File</th><th className="num">Candles</th><th className="num">Days</th><th className="num">Missing %</th><th className="num">Duplicates</th><th className="num">Bad candles</th><th className="num">≤ 0 prices</th><th className="num">Zero volume %</th></tr></thead>
          <tbody>{st.quality.map(q => <tr key={q.path}><td>{q.path}</td><td className="num">{n(q.rows)}</td><td className="num">{q.days}</td><td className="num">{q.missing_pct}</td>
            <td className="num">{n(q.dup_ts)}</td><td className="num">{n(q.bad_ohlc)}</td><td className="num">{n(q.nonpos)}</td><td className="num">{q.zero_vol_pct ?? "—"}</td></tr>)}
            {!st.quality.length && <tr><td colSpan={8} className="ln-empty">No data checked yet.</td></tr>}</tbody></table></div>
      </>}

      {tab === "results" && <>
        <div className="fl-card"><h3>History depth: earliest 1-minute data found</h3>
          <div className="ln-tw"><table className="ln-t" id="fl-depth"><thead><tr><th>Index</th><th>Index (spot)</th><th>Expired futures</th><th>Expired options</th></tr></thead>
            <tbody>{BASE.map(i => <tr key={i}><td><b>{i}</b></td>{["spot", "fut", "opt"].map(k => {
              const r = st.depth.find(x => x.idx === i && x.kind === k);
              return <td key={k} style={{ whiteSpace: "normal" }}>{r ? <>{r.earliest || "none found"}<small>{r.note}</small></> : "—"}</td>;
            })}</tr>)}</tbody></table></div></div>
        <div className="fl-card"><h3>Coverage by expiry</h3>
          <div className="ln-tw"><table className="ln-t" id="fl-coverage"><thead><tr><th>Index</th><th>Expiry</th><th>Type</th><th className="num">Strikes</th><th className="num">Futures</th><th className="num">ATM candles</th><th className="num">Missing %</th><th>OI</th><th>Greeks</th></tr></thead>
            <tbody>{st.coverage.map(r => <tr key={r.idx + r.expiry}><td>{r.idx}</td><td>{r.expiry}</td><td>{r.weekly ? "Weekly" : "Monthly"}</td><td className="num">{r.strikes}</td><td className="num">{r.futures}</td>
              <td className="num">{r.rows ?? "waiting"}</td><td className="num">{r.missing_pct ?? "—"}</td><td>{r.has_oi == null ? "—" : r.has_oi ? "Yes" : "No"}</td><td>{r.has_greeks == null ? "—" : r.has_greeks ? "Yes" : "No"}</td></tr>)}
              {!st.coverage.length && <tr><td colSpan={9} className="ln-empty">Run the Coverage test first.</td></tr>}</tbody></table></div></div>
      </>}

      {tab === "blocks" && <BacktestData api={api} notify={notify}/>}

      {tab === "compliance" && <div className="fl-card" style={{ maxWidth: 640 }}><h3>Fyers' written consent</h3>
        <p>Fyers' API terms (§12) need their written consent before a database or copy of API data is built. The data is for QuantFriday's internal research only: no redistribution. Record the consent here once received; the bulk download unlocks.</p>
        <div className="fl-row">
          <label className="fl-f" style={{ maxWidth: 180 }}>Received on<input id="fl-consent-on" type="date" value={consent.on} onChange={e => setConsent({ ...consent, on: e.target.value })}/></label>
          <label className="fl-f">Reference (email / letter)<input id="fl-consent-ref" value={consent.ref} onChange={e => setConsent({ ...consent, ref: e.target.value })}/></label>
        </div>
        <label className="fl-f">Notes<textarea value={consent.note} onChange={e => setConsent({ ...consent, note: e.target.value })}/></label>
        <div className="fl-row"><button type="button" className="ln-btn go" id="fl-consent-save" disabled={busy} onClick={() => post("consent", { on: consent.on || null, ref: consent.ref, note: consent.note }, "Saved")}>Save</button>
          {s.consent.on && <button type="button" className="ln-btn" onClick={() => { setConsent({ on: "", ref: "", note: "" }); post("consent", { on: null, ref: "", note: "" }, "Consent removed — the download is locked"); }}>Remove</button>}
          {s.consent.by && <small style={{ color: "var(--t3)" }}>recorded by {s.consent.by}</small>}</div>
      </div>}
    </div>);
}
