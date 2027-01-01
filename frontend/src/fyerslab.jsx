// Admin → Lens admin → 📊 Fyers Data Lab (Lens Phase 3). Everything runs in Lens's own worker; this screen only shows and steers it
// through /api/admin/lens/fyers/* (main.py → lens-api /internal/admin/fyers/*). The Fyers app secret and the daily token never come here.
//   Connection · Data console (what is stored, load, delete, upkeep, the log) · Usage & limits · Tests · Data checks · Depth & coverage ·
//   Backtest data · Compliance
import React, { useEffect, useRef, useState } from "react";
import { exportRows } from "./access.jsx";

const CSS = `
.dx-bar{height:8px;border-radius:999px;background:var(--b1);overflow:hidden}.dx-bar i{display:block;height:100%;border-radius:999px;background:var(--acc);transition:width .4s}@media (prefers-reduced-motion:reduce){.dx-bar i{transition:none}}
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
.dc-gapline{font-size:12px;color:var(--t2)}
.fl-pill.warn{background:color-mix(in srgb,var(--mixed) 14%,transparent);color:var(--mixed)}
.fl-modal-back{position:fixed;inset:0;z-index:1500;background:rgba(10,15,25,.45);display:flex;align-items:center;justify-content:center;padding:16px}
.fl-modal{background:var(--s1);border:1px solid var(--b1);border-radius:12px;box-shadow:0 20px 50px -12px rgba(0,0,0,.35);max-width:560px;width:100%;padding:18px 20px;display:flex;flex-direction:column;gap:10px}
.fl-modal h3{margin:0;font-size:16px;color:var(--t1)}.fl-modal p,.fl-modal li{margin:0;font-size:13px;color:var(--t2);line-height:1.55}.fl-modal ul{margin:0;padding-left:18px}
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
.vb{display:flex;flex-wrap:wrap;gap:10px}.vb-i{flex:1 1 300px;display:flex;align-items:center;gap:12px;padding:10px 14px;border:1px solid var(--b1);border-radius:12px;background:var(--s1)}.vb-i>span{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}.vb-i b{font-size:13.5px;color:var(--t1)}.vb-i small{font-size:12px;color:var(--t2)}
.vb-sw{position:relative;flex:none;width:42px;height:24px;padding:0;border:0;border-radius:999px;background:var(--b2);cursor:pointer;transition:background .18s}.vb-sw i{position:absolute;top:3px;left:3px;width:18px;height:18px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25);transition:transform .18s}.vb-sw[aria-checked=true]{background:var(--acc)}.vb-sw[aria-checked=true] i{transform:translateX(18px)}.vb-sw:disabled{opacity:.45;cursor:not-allowed}
@media (prefers-reduced-motion:reduce){.vb-sw,.vb-sw i{transition:none}}
.dh-strip b{font-size:18px}.dh-strip .dh-ok{color:var(--long)}.dh-strip .dh-bad{color:var(--short)}
#dh{display:flex;flex-direction:column;gap:10px}.dh-two{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:10px}
@media (max-width:900px){.dh-two{grid-template-columns:1fr}}.dh-fields{align-items:flex-end}.dh-fields .fl-f>span{display:flex;align-items:center;gap:6px;min-height:22px}.dh-fields .fl-f{justify-content:flex-end}
.fl-seg{flex-wrap:nowrap}.fl-grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;align-items:start}
@media (max-width:1100px){.fl-grid3{grid-template-columns:repeat(2,minmax(0,1fr))}}@media (max-width:700px){.fl-grid3{grid-template-columns:1fr}}
#up{display:flex;flex-direction:column;gap:10px}.fl-seg button{white-space:nowrap}
.fl-warn{font-size:12.5px;color:var(--mixed);background:color-mix(in srgb,var(--mixed) 10%,transparent);border-radius:8px;padding:8px 10px}
.fl-ok{font-size:12.5px;color:var(--long);background:color-mix(in srgb,var(--long) 10%,transparent);border-radius:8px;padding:8px 10px}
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
const KIND = { gap_scan: "Gap check", fut_fill: "Futures fill", dhan_scan: "Gap check (options)", dhan_check: "Compare with Fyers", dhan_fill: "Dhan fill", upstox_check: "Compare Upstox", upstox_fill: "Upstox fill", depth: "History depth", coverage: "Coverage", speed: "Speed test", bulk: "Load", quality: "Data check", nightly: "Evening update", update: "Update",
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
  local: { label: "Local", note: "this laptop, at full power", dl: 8, w: s => s.workers || 4, sc: s => s.search_cores || 10, c: () => 10000000, h: 12 },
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
  // owner 2026-12-10 ("the setting is not properly changed based on the laptop or server size"): each machine only its own preset — the
  // laptop Local, the server Server (each found by the engine itself); the other button is shown but locked, as Local already was on the server
  const onLaptop = m.host === "local";
  const over = [safe.workers && +f.w > safe.workers && `${safe.workers} backtests at once`, safe.search_cores && +f.sc > safe.search_cores && `${safe.search_cores} cores a search`].filter(Boolean);
  const warn = f.p === "local" && cores < 4 ? `This computer gives Lens only ${cores} core${cores === 1 ? "" : "s"} — Local is meant for a big computer (raise ENGINE_CPUS in lens/.env).`
    : over.length ? `Lens runs at most ${over.join(" and ")} here — more would not fit in its ${m.mem_gb} GB and ${cores} cores, so the engine stays at that.` : "";
  const num = (id, label, k, min, max, step, note) => <label className="fl-f" style={{ maxWidth: 230 }}>{label}
    <input id={id} type="number" min={min} max={max} step={step} value={f[k]} onChange={e => edit(k, e.target.value)}/>{note && <small style={{ fontWeight: 500, color: "var(--t3)" }}>{note}</small>}</label>;
  return (<div className="fl-card" id="fl-limits">
    <div className="fl-row"><h3 style={{ flex: 1 }}>Machine & speed</h3>
      <div className="dc-seg" id="fl-profile" role="radiogroup" aria-label="This computer">{Object.entries(PROFILES).map(([k, P]) =>
        <button key={k} type="button" role="radio" aria-checked={f.p === k} className={f.p === k ? "on" : ""} disabled={busy || (onServer && k === "local") || (onLaptop && k === "server")}
          title={onServer && k === "local" ? "This is the server — Local is for the laptop" : onLaptop && k === "server" ? "This is a laptop / PC — the Server settings are set by the server itself when Lens runs there" : undefined} onClick={() => pick(k)}>{P.label}</button>)}</div></div>
    {onServer && <p id="fl-server"><b>This is the server</b> — it keeps the Server settings by itself (Local is for the laptop, and a larger number is refused here).</p>}
    {onLaptop && <p id="fl-laptop"><b>This is a laptop / PC</b> — it uses Local, sized to this computer, by itself. The server sets its own Server settings when Lens runs there.</p>}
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
      {onLaptop ? <>{" "}<b>Local</b> here: {PROFILES.local.dl} downloads · {PROFILES.local.w(safe)} backtests · {PROFILES.local.sc(safe)} cores a search · 1,00,00,000 combinations · 12 h.
        {" "}<b>On the server</b> (set there by itself, from its own share — 1 core on the free Oracle server): 1 download · 2 backtests · 1 core a search · 2,00,000 combinations a core · 4 h.</>
      : <>{" "}<b>Server</b>: 1 download · {PROFILES.server.w(safe)} backtests · {PROFILES.server.sc(safe)} core{PROFILES.server.sc(safe) === 1 ? "" : "s"} a search · {PROFILES.server.c(safe).toLocaleString("en-IN")} combinations · 4 h.</>} Fine-tune below if you like — more cores than "safe at most" are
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
const STATE_TXT = { ok: ["on", "Complete"], gaps: ["wait", "Has gaps"], loading: ["wait", "Loading"], waiting: ["wait", "Not downloaded"], empty: ["off", "Not loaded"] };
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
  return (<div className="dc-tl" title={`Fyers has ${fmtD(r.avail_from)} → ${fmtD(end)} · stored ${r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : "nothing"}`}>
    <div className="dc-tl-bar"><i className={r.state} style={{ left: `${100 * l}%`, width: `${100 * Math.min(w, 1 - l)}%` }}/></div>
    <div className="dc-tl-ax"><span>{fmtD(r.avail_from)}</span><span>{fmtD(end)}</span></div></div>);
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
const GRP_LOAD = { data: "with data", index: "indices", commodity: "commodities", fno: "F&O", spot: "spot stocks", all: "scripts" };   // the Load all button, by tab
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

// every script of the selected tab at once (owner 2026-11-25: "for F&O — load all the F&O spot and futures: a button"; 2026-12-02: "load all
// only the scripts under the selected tab — currently commodity"): spot / futures / options of each script where it has them, a stock's or
// commodity's options only where switched on; what is stored already is skipped (only the missing days are fetched) — sized before it starts
function GroupDialog({ scripts, what, api, onClose, onStart }) {
  const has = k => scripts.filter(x => setsOf(x).includes(k)).length;
  const nSpot = has("spot"), nFut = has("fut"), nOpt = scripts.filter(x => setsOf(x).some(k => k === "weekly" || k === "monthly")).length;
  const [data, setData] = useState({ spot: nSpot > 0, futures: nFut > 0, options: false }), [est, setEst] = useState(null), [err, setErr] = useState("");
  const sets = Object.fromEntries(scripts.map(x => { const a = setsOf(x);
    return [x.k, { spot: data.spot && a.includes("spot"), futures: data.futures && a.includes("fut"), weekly: data.options && a.includes("weekly"),
      monthly: data.options && a.includes("monthly") }]; }).filter(([, v]) => v.spot || v.futures || v.weekly || v.monthly));
  const body = { sets, end: null, near_only: true, strikes: 20 };
  const ready = Object.keys(sets).length > 0;
  useEffect(() => {
    setEst(null); setErr("");
    if (!ready) return;
    const t = setTimeout(() => api("/api/admin/lens/fyers/estimate", { method: "POST", json: body }).then(setEst).catch(e => setErr(e.message)), 350);
    return () => clearTimeout(t);
  }, [JSON.stringify(data), scripts.length]);
  const kinds = [["spot", `Spot / index (1 minute) — ${nSpot} script${nSpot === 1 ? "" : "s"}`, nSpot], ["futures", `Futures — ${nFut} script${nFut === 1 ? "" : "s"}`, nFut],
    ["options", `Options — the ${nOpt} script${nOpt === 1 ? "" : "s"} that have them switched on`, nOpt]].filter(k => k[2] > 0);
  return (<Modal id="dc-fno" title={`Load all ${what} (${scripts.length})`} onClose={onClose} foot={<>
    <button type="button" className="ln-btn" onClick={onClose}>Cancel</button>
    <button type="button" className="ln-btn go" id="dc-fno-start" disabled={!ready || !est || !est.requests} onClick={() => onStart(body)}>Start loading</button></>}>
    <div className="fl-row" id="dc-fno-data">{kinds.map(([k, l]) =>
      <label key={k} className="hp-switch"><input type="checkbox" data-d={k} checked={data[k]} onChange={e => setData({ ...data, [k]: e.target.checked })}/>{l}</label>)}</div>
    <p className="fl-note">Everything Fyers has, up to the latest day, for each script listed under this tab{scripts.some(x => x.grp === "commodity") ? " (commodities: MCX from 11 Oct 2018)" : ""}.
      Days already stored are skipped. Options load only where switched on in the row, ±20 strikes around the money, the nearest expiry.</p>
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
  return <span className="dc-cell" title={`Fyers has ${fmtD(r.avail_from)} → ${fmtD(end)} · stored ${r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : "nothing yet"}`}>
    {label && <b className="dc-lbl">{label}</b>}<span className={`fl-pill ${STATE_TXT[r.state][0]}`}>{STATE_TXT[r.state][1]}{r.state === "waiting" && r.waiting ? ` · ${r.waiting.toLocaleString("en-IN")} waiting` : ""}</span>
    <span className="dc-mini"><i className={r.state} style={{ left: `${100 * l}%`, width: `${100 * Math.min(w, 1 - l)}%` }}/></span>
    <small>{r.first ? `${fmtD(r.first)} → ${fmtD(r.last)}` : `Fyers from ${fmtD(r.avail_from)}`}</small></span>;
}

// the running data job: four numbers (owner 2026-11-25: "the 4 stats while collecting — bring them back"), the bar, pause / resume / cancel
const dm = m => dur(Math.max(1, Math.round(m))).replace("about ", "");
const KIND_W = { spot: "Index / price minutes", fut: "Futures", opt: "Options" };
function Running({ active, act, st }) {
  const [all, setAll] = useState(false);
  if (!active) return null;
  const p = active.progress || {}, pct = p.total ? Math.round(100 * (p.done || 0) / p.total) : null;
  const wait = (st && st.waiting) || [], rate = (st && +st.rate) || p.per_min || 0, left = wait.reduce((a, w) => a + w.n, 0);
  const fail = wait.reduce((a, w) => a + w.failed, 0);
  const dlMin = rate > 0 ? left / rate : null, listing = p.phase === "listing contracts" || (!p.total && p.script_i);
  const totalMin = listing ? (p.list_eta_min ?? null) != null && dlMin != null ? p.list_eta_min + dlMin : null : p.eta_min ?? dlMin;
  const rows = all ? wait : wait.slice(0, 8);
  return <div className="fl-card dc-run" id="dc-run">
    {!p.total && <div className="fl-k" id="dc-run-plan">
      <div><span>Step</span><b>{listing ? "1 of 2" : "Starting"}</b><small>{listing ? "listing what is missing, then downloading it" : "getting ready"}</small></div>
      <div><span>Scripts checked</span><b>{p.script_i ? `${n(p.script_i)} of ${n(p.scripts)}` : "—"}</b><small>{p.step ? `now: ${p.step}` : ""}{p.list_eta_min != null ? ` · about ${dm(p.list_eta_min)} more` : ""}</small></div>
      <div><span>Waiting to download</span><b>{n(left)}</b><small>requests found so far{fail ? ` · ${n(fail)} failed earlier` : ""}</small></div>
      <div><span>Time left</span><b>{totalMin != null ? dm(totalMin) : dlMin != null ? `${dm(dlMin)} +` : "—"}</b>
        <small>{dlMin != null ? `download ~${dm(dlMin)} at ${Math.round(rate)} a minute` : "measuring the speed"}{listing && p.list_eta_min == null ? " · + the listing" : ""}</small></div>
    </div>}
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
    {wait.length > 0 && <div id="dc-wait"><b style={{ fontSize: 12.5 }}>What is waiting</b>
      <div className="ln-tw" style={{ maxHeight: all ? 320 : "none", overflow: "auto" }}><table className="ln-t"><thead><tr><th>Script</th><th>Data</th><th>Days</th>
        <th className="num">Requests left</th><th className="num">Failed</th><th className="num">Time</th></tr></thead>
        <tbody>{rows.map(w => <tr key={w.idx + w.kind} data-wait={`${w.idx}-${w.kind}`}><td><b>{w.idx}</b></td><td>{KIND_W[w.kind] || w.kind}</td>
          <td>{fmtD(w.first)} → {fmtD(w.last)}</td><td className="num">{n(w.n)}</td><td className="num">{w.failed ? n(w.failed) : "—"}</td>
          <td className="num">{rate > 0 && w.n ? "~" + dm(w.n / rate) : "—"}</td></tr>)}</tbody></table></div>
      {wait.length > 8 && <button type="button" className="ln-btn" id="dc-wait-all" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${wait.length}`}</button>}</div>}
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
    updated: rs.map(r => r.updated).filter(Boolean).sort().pop(), gaps: rs.some(r => r.state === "gaps"), loading: rs.some(r => r.state === "loading"), waiting: rs.some(r => r.state === "waiting") }; });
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
    <Running active={active} act={act} st={st}/>
    <div className="dc-bar">
      <input className="dc-q" id="dc-search" placeholder="Search — RELIANCE, NIFTY, TATA…" value={q} onChange={e => { setQ(e.target.value); setShow(60); }} aria-label="Search the scripts"/>
      <div className="dc-seg" id="dc-groups">{[["data", "With data"], ["index", "Indices"], ["commodity", "Commodities"], ["fno", "F&O stocks"], ["spot", "Spot"], ["all", "All"]].map(([k, l]) =>
        <button key={k} type="button" data-grp={k} className={grp === k ? "on" : ""} onClick={() => { setGrp(k); setShow(60); }}>{l} <em>{count(k)}</em></button>)}</div>
      <span className="dc-sum">{size(t.bytes)} · {n(t.candles)} candles{spotLast ? ` · up to ${fmtD(spotLast)}` : ""}{t.failed ? ` · ${n(t.failed)} failed` : ""}</span>
      <button type="button" className="ln-btn sm" id="dc-gaps" disabled={busy} title="Finds days Fyers was asked for and has nothing: index options (Dhan fills them) and futures (Fyers' continuous series fills them)"
        onClick={() => run("gap_scan")}>Check the gaps</button>
      {(st.settings.fut_holes_at || (st.settings.opt_holes || {}).at) && <small className="dc-gapline" id="dc-gapline">Gaps: <b>{(st.settings.opt_holes || {}).n || 0}</b> option days (Dhan tab) ·
        {" "}<b>{Object.values(st.settings.fut_holes_by || {}).reduce((a, v) => a + v.days, 0)}</b> futures days (Fyers → Fill the gaps)</small>}
      <button type="button" className="ln-btn sm" id="dc-refresh" onClick={refresh} title="Fyers' public symbol lists: new F&O stocks, today's lots and strike steps — no Fyers requests used">Refresh list</button>
      <button type="button" className="ln-btn sm go" id="dc-fno-btn" disabled={!canLoad || !list.length} title={why} onClick={() => setDlg({ kind: "group" })}>Load all {GRP_LOAD[grp]}{Q ? " found" : ""}…</button>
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
          <table className="ln-t dc-t"><thead><tr><th>Data</th><th>State</th><th>From → to</th><th style={{ minWidth: 190 }}>Stored, of what Fyers has</th>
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
    {dlg && dlg.kind === "group" && <GroupDialog scripts={list} what={`${GRP_LOAD[grp]}${Q ? ` matching “${q.trim()}”` : ""}`} api={api} onClose={() => setDlg(null)} onStart={start}/>}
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
    <Running active={active} act={act} st={st}/>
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
  // after Connect (2026-12-14, owner: "after the credentials it does not move back to the admin page — it still shows not connected until I
  // refresh"): watch for the new sign-in every 3 s for 10 minutes and whenever this tab comes back into view; once it lands → check it
  const [wait, setWait] = useState(null), [chk, setChk] = useState(null);
  useEffect(() => {
    if (!wait) return;
    const t = setInterval(() => { if (Date.now() > wait.until) setWait(null); else load(); }, 3000);
    return () => clearInterval(t);
  }, [wait]);
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") load(); };
    window.addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    return () => { window.removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); };
  }, []);
  const check = async () => {
    setChk({ busy: true });
    try { const r = await api("/api/admin/lens/fyers/check", { method: "POST", json: {} }); setChk(r); await load(); }
    catch (e) { setChk({ ok: false, message: e.message, checked_at: new Date().toISOString() }); }
  };
  useEffect(() => {
    if (wait && st && st.settings.connected && st.settings.token_at && st.settings.token_at !== wait.from) {
      setWait(null); notify("Fyers connected"); check();
    }
  }, [st, wait]);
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
      {view === "fyers" && <VendorStrip id="fl-strip" tiles={[
        ["Connection", s.connected ? "Working" : s.token_bad ? "Sign-in expired" : "Not connected", s.profile || "Connect below", s.connected ? "dh-ok" : "dh-bad"],
        ["Sign-in ends", s.connected ? "06:30 tomorrow" : "—", (s.mode || "auto") === "auto" ? (s.pin_set && s.refresh_set ? "Lens signs in by itself after 06:30" : "Automatic needs the PIN + one Connect") : s.mode === "manual" ? "you sign in each day" : "paused"],
        ["Plan", s.plan === "prime" ? "Prime" : "Standard", s.plan === "prime" ? "minute history from Jul 2017" : "minute history: last 1 year"],
        ["Requests today", n(u.calls), `of ${n(u.cap_day)} · ${st.limits.per_sec} a second`]]}/>}
      {view === "fyers" && <div className="ln-chips fl-sub" role="tablist">{[["connect", "Connection"], ["usage", "Usage & limits"], ["gaps", "Fill the gaps"], ["tests", "Tests"],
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
            const r = await post("settings", json, null);
            if (r) { setForm(f => ({ ...f, secret: "" })); setChk(null); notify(r.new_app ? "Saved — a new app: the old app's sign-ins were removed. Click Connect Fyers once." : "Saved"); }
          }}>Save</button></div>
        </div>
        <div className="fl-card"><h3>Connection</h3>
          <div className="fl-row">{conn}{s.token_at && <small style={{ color: "var(--t3)" }}>signed in {fmtDT(s.token_at)}</small>}</div>
          <p>Fyers' sign-in lasts one day (until 6:30 am).</p>
          {s.token_bad && <div className="fl-warn">Fyers refused the last sign-in: {s.token_bad}</div>}
          <div className="fl-row">
            <button type="button" className="ln-btn go" id="fl-connect" disabled={busy || !s.app_id || !s.secret_set} onClick={async () => {
              const r = await post("connect", {}); if (r && r.url) { setChk(null); setWait({ from: s.token_at || null, until: Date.now() + 600000 }); window.open(r.url, "_blank", "noopener"); }
            }}>{s.connected ? "Reconnect Fyers" : "Connect Fyers"}</button>
            {s.connected && <button type="button" className="ln-btn" id="fl-check" disabled={busy || (chk && chk.busy)} onClick={check}>{chk && chk.busy ? "Checking…" : "Check connection"}</button>}
            {s.connected && <button type="button" className="ln-btn" onClick={() => post("disconnect", {}, "Disconnected")}>Disconnect</button>}
          </div>
          {wait && <div className="fl-note" id="fl-wait">Waiting for the Fyers sign-in in the other tab… this page updates by itself.
            <button type="button" className="ln-btn" style={{ marginLeft: 8 }} onClick={() => setWait(null)}>Stop waiting</button></div>}
          {chk && !chk.busy && <div className={chk.ok ? "fl-ok" : "fl-warn"} id="fl-check-res">{chk.ok ? "✓ " : "✗ "}{chk.message}
            {chk.checked_at && <small style={{ color: "var(--t3)", marginLeft: 6 }}>· {fmtDT(chk.checked_at)}</small>}</div>}
          {s.redirect_uri === FYERS_PAGE ? <>
            <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, color: "var(--t2)", lineHeight: 1.7 }}>
              <li><b>Connect Fyers</b> opens Fyers in a new tab: sign in there.</li>
              <li>Fyers then shows its own page. Copy the <b>whole address</b> from that tab's address bar.</li>
              <li>Paste it here and press <b>Finish connecting</b> (within 10 minutes).</li></ol>
            <label className="fl-f">Address from Fyers' page<input id="fl-link" value={link} onChange={e => setLink(e.target.value)} placeholder="https://trade.fyers.in/api-login/redirect-uri/index.html?s=ok&code=200&auth_code=…" autoComplete="off"/></label>
            <div className="fl-row"><button type="button" className="ln-btn go" id="fl-finish" disabled={busy || !link.trim()} onClick={async () => {
              if (await post("code", { link: link.trim() }, "Fyers connected")) setLink("");
            }}>Finish connecting</button></div>
          </> : <p>After you sign in on Fyers, it returns to Lens by itself and shows "Fyers connected"; close that tab — this page turns Connected by itself and checks the connection.</p>}
        </div>
        <FyersAuto s={s} busy={busy} post={post}/>
      </div>}

      {tab === "gaps" && <FyersFill st={st} busy={busy} run={run}/>}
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
          {[["depth", "History depth", "How far back 1-minute data really goes for every script: indices and stocks, expired futures and expired options. About 15 requests a script — downloads nothing."],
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

// Dhan (owner 2026-12-09: "if Fyers is in the admin, keep Dhan there as well … only the admin can load the data … one data set, not two").
// One account for the whole of Lens; the token and keys are saved encrypted and never come back to this page.
// ── one pattern for every data vendor (owner 2026-12-10: "Fyers, Dhan … the same in UX, content and tabs"; Upstox removed 2026-12-15): a status strip
// (Connection · Sign-in ends · Plan · Requests today), then the sub-tabs Connection · Usage & limits · Fill the gaps (Fyers keeps its extras) ──
export function VendorStrip({ id, tiles }) {
  return <div className="fl-k dh-strip" id={id}>{tiles.map(([label, value, small, cls]) =>
    <div key={label}><span>{label}</span><b className={cls || ""}>{value}</b><small>{small}</small></div>)}</div>;
}
export const VTABS = [["connect", "Connection"], ["usage", "Usage & limits"], ["gaps", "Fill the gaps"]];
function VendorTabs({ id, tab, setTab, tabs }) {
  return <div className="ln-chips fl-sub" role="tablist" id={id}>{tabs.map(([k, l]) =>
    <button key={k} type="button" id={`${id}-${k}`} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}</div>;
}
const inr = v => (v || 0).toLocaleString("en-IN");
function UsageTiles({ id, tiles }) {
  return <div className="fl-k" id={id}>{tiles.map(([l, v, s]) => <div key={l}><span>{l}</span><b>{v}</b><small>{s}</small></div>)}</div>;
}

const DHAN_KEYS = [["access_token", "Access token", true, "web.dhan.co → My Profile → Access DhanHQ APIs → Access Token (valid 24 hours)."],
  ["api_key", "API key", false, "Optional — web.dhan.co → Access DhanHQ APIs → API key (valid 12 months)."],
  ["api_secret", "API secret", false, "Optional — shown with the API key."]];
export function DhanAdmin({ api, notify }) {
  const [d, setD] = useState(null), [f, setF] = useState({ client_id: "", access_token: "", api_key: "", api_secret: "" }), [busy, setBusy] = useState(false);
  const [tab, setTab] = useState("connect");
  const load = () => api("/api/admin/lens/dhan").then(r => { setD(r); setF(x => ({ ...x, client_id: x.client_id || r.client_id })); }).catch(e => notify(e.message, "err"));
  useEffect(() => { load(); }, []);
  const busyJob = d && (d.jobs || []).some(j => ["queued", "running", "waiting"].includes(j.status));
  useEffect(() => { const h = setInterval(load, busyJob ? 3000 : 15000); return () => clearInterval(h); }, [busyJob]);   // never a stale screen
  const post = async (path, json, ok) => {
    setBusy(true);
    try { const r = await api(`/api/admin/lens/dhan/${path}`, { method: "POST", json }); setD(r); if (ok) notify(ok); return r; }
    catch (e) { notify(e.message, "err"); } finally { setBusy(false); }
  };
  if (!d) return <div className="ln-empty">Loading…</div>;
  const p = d.profile || {}, saved = d.client_id && d.set.access_token, mode = d.mode || "auto", u = d.usage || {};
  const ok = saved && d.check_ok && !d.check_note;
  const stateTxt = !saved ? "Not set up" : d.check_ok == null ? "Saved · not checked" : ok ? "Working" : d.check_ok ? "Signed in · see the note" : "Not working";
  const renewAt = d.token_exp ? new Date(new Date(d.token_exp).getTime() - 3 * 3600e3) : null;
  const peak = Math.max(0, ...(u.per_min || []).map(m => m.n));
  return (
    <div className="fl" id="dh">
      <style>{CSS}</style>
      <VendorBar api={api} notify={notify} only="dhan" onChange={load}/>
      <VendorStrip id="dh-strip" tiles={[
        ["Connection", stateTxt, (d.client_id ? `Client ${d.client_id}` : "Add the account") + (d.checked_at ? ` · checked ${fmtDT(d.checked_at)}` : ""), ok ? "dh-ok" : "dh-bad"],
        ["Sign-in ends", d.token_exp ? fmtDT(d.token_exp) : "—", mode === "auto" ? (renewAt ? `Lens renews it ≈ ${fmtDT(renewAt)}` : "renewed by Lens") : mode === "manual" ? "you paste a new one" : "switched off"],
        ["Plan", p.dataPlan ? `Data API · ${p.dataPlan}` : "Data API", p.dataValidity ? `until ${String(p.dataValidity).slice(0, 10)}` : "₹499 a month"],
        ["Requests today", inr(d.used_today), `of ${inr(d.per_day)} · ${d.per_sec} a second`]]}/>
      <VendorTabs id="dh-tab" tab={tab} setTab={setTab} tabs={VTABS}/>
      {d.check_note && <div className="fl-warn" id="dh-note">{d.check_note}</div>}
      {tab === "connect" && <div className="fl-grid3">
        <div className="fl-card" id="dh-acc"><h3>Dhan account</h3>
          <p>One account for the whole of Lens.</p>
          <label className="fl-f"><span>Client ID</span><input id="dh-client" inputMode="numeric" value={f.client_id} onChange={e => setF({ ...f, client_id: e.target.value.replace(/\D/g, "") })} placeholder="e.g. 1100012345" autoComplete="off"/></label>
          {DHAN_KEYS.map(([k, l, req, help]) => <label key={k} className="fl-f"><span style={{ display: "flex", alignItems: "center", gap: 6 }}>{l}{!req && <span style={{ fontWeight: 500, color: "var(--t3)" }}>(optional)</span>}
            {d.set[k] && <span className="fl-pill on">saved</span>}</span>
            <input id={`dh-${k}`} type="password" value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} autoComplete="new-password"
              placeholder={d.set[k] ? "Saved — type a new value to replace it" : req ? "Paste the token" : "Optional"}/>
            <small style={{ fontWeight: 500, color: "var(--t3)" }}>{help}</small>
            {d.set[k] && !req && <button type="button" className="ln-btn" style={{ alignSelf: "flex-start" }} data-clear={k} disabled={busy}
              onClick={() => post("settings", { clear: [k] }, `${l} removed`)}>Remove</button>}</label>)}
          <div className="fl-row">
            <button type="button" className="ln-btn go" id="dh-save" disabled={busy || !f.client_id} onClick={async () => {
              const json = { client_id: f.client_id, ...Object.fromEntries(DHAN_KEYS.filter(([k]) => f[k].trim()).map(([k]) => [k, f[k].trim()])) };
              if (await post("settings", json, "Saved")) setF(x => ({ ...x, access_token: "", api_key: "", api_secret: "" }));
            }}>Save</button>
            {saved && <button type="button" className="ln-btn" id="dh-remove" disabled={busy} onClick={() => {
              if (window.confirm("Remove the Dhan account from Lens? The saved token and keys are deleted.")) post("remove", {}, "Dhan removed").then(() => setF({ client_id: "", access_token: "", api_key: "", api_secret: "" }));
            }}>Remove Dhan</button>}
          </div>
        </div>
        <div className="fl-card" id="dh-conn"><h3>Connection</h3>
          <div className="fl-row"><span className={`fl-pill ${ok ? "on" : "off"}`} id="dh-state">{stateTxt}</span></div>
          <table className="ln-t" id="dh-prof"><tbody>
            <tr><td>Token valid until</td><td>{p.tokenValidity || "—"}</td></tr>
            <tr><td>Data API</td><td>{p.dataPlan || "—"}{p.dataValidity ? ` · until ${String(p.dataValidity).slice(0, 10)}` : ""}</td></tr>
            <tr><td>Segments</td><td>{p.activeSegment || "—"}</td></tr></tbody></table>
          <div className="fl-row"><button type="button" className="ln-btn go" id="dh-check" disabled={busy || !saved} onClick={() => post("check", {}, "Checked with Dhan")}>Check with Dhan</button></div>
        </div>
        <DhanAuto d={d} busy={busy} post={post}/>
      </div>}
      {tab === "usage" && <UsageTiles id="dh-usage" tiles={[
        ["Requests today", inr(u.calls), `${inr(Math.max(0, d.per_day - (u.calls || 0)))} left of ${inr(d.per_day)} (80% of the plan)`],
        ["Per second", d.per_sec, "Dhan allows 5 for the Data APIs"],
        ["Limit hits", inr(u.limited), "a hit pauses 65 s; after 2 in a day the job stops until tomorrow"],
        ["Failed requests", inr(u.failed), "today"],
        ["Average answer time", `${u.avg_ms || 0} ms`, "today"],
        ["Last 60 minutes", `${peak}/min peak`, `${(u.per_min || []).length} busy minutes`]]}/>}
      {tab === "gaps" && <DhanFill d={d} busy={busy || busyJob} post={post}/>}
    </div>);
}

// the switch of every data vendor (owner 2027-01-01: "I need the switch for every data vendor … once the Dhan subscription is closed I can turn off Dhan"),
// main or backup; the same as Lens → Data login. Lens asks back (`confirm`) when nothing would be left to give live prices
export const VNAME = { fyers: "Fyers", dhan: "Dhan", upstox: "Upstox" };
export function VendorBar({ api, notify, only, onChange, main }) {      // main = the main vendor as the page knows it: changed there → asked again at once
  const [vs, setVs] = useState(null), [busy, setBusy] = useState(false), [ask, setAsk] = useState(null);
  const load = () => api("/api/admin/lens/vendors").then(r => setVs(r.vendors)).catch(() => {});
  useEffect(() => { load(); const h = setInterval(load, 15000); return () => clearInterval(h); }, [main]);
  if (!vs) return null;
  const send = async (v, json) => {
    setBusy(true); setAsk(null);
    try { const r = await api(`/api/admin/lens/vendors/${v.key}`, { method: "POST", json });
      if (r.confirm) setAsk({ title: `Switch ${v.name} off?`, text: r.confirm, yes: `Switch ${v.name} off`, go: () => send(v, { ...json, sure: true }) });
      else { setVs(r.vendors); notify(r.said); onChange && onChange(); } }
    catch (e) { notify(e.message, "err"); } finally { setBusy(false); }
  };
  const flip = v => { const next = v.on && v.main && vs.find(x => x !== v && x.on && x.signed_in);
    if (next) setAsk({ title: `Switch ${v.name} off?`, text: `${v.name} is the main vendor. ${next.name} takes its place from the next minute, for every live quant.`, yes: `Switch ${v.name} off`, go: () => send(v, { on: false }) });
    else send(v, { on: !v.on }); };
  return <div className="vb" id={`vb${only ? `-${only}` : ""}`}>{vs.filter(v => !only || v.key === only).map(v => <div key={v.key} className="vb-i" data-vendor={v.key} data-on={String(v.on)}>
    <button type="button" className="vb-sw" role="switch" aria-checked={v.on} aria-label={`${v.name} on or off`} id={`vb-sw-${v.key}`} disabled={busy || !v.set_up} title={v.set_up ? "" : `Set up ${v.name} first`} onClick={() => flip(v)}><i/></button>
    <span><b>{v.name} is {v.on ? "on" : v.set_up ? "off" : "not set up"}</b><small>{!v.on ? (v.set_up ? "No live prices and no reminders. What is stored stays, and past data can still be loaded." : "Sign in first.")
      : !v.signed_in ? "Sign-in needed: no prices come from it now." : v.main ? "Main vendor: its prices are used." : "Backup: takes over when the main vendor goes quiet."}</small></span>
    {v.on && v.signed_in && !v.main && <button type="button" className="ln-btn" id={`vb-main-${v.key}`} disabled={busy} onClick={() => setAsk({ title: `Use ${v.name}'s prices?`, yes: `Make ${v.name} the main vendor`,
      text: `From the next minute every live quant uses ${v.name}'s prices. The others stay as the backup.`, go: () => send(v, { main: true }) })}>Make main</button>}</div>)}
    {ask && <Modal id="vb-ask" title={ask.title} onClose={() => setAsk(null)} foot={<div className="fl-row" style={{ justifyContent: "flex-end" }}>
      <button type="button" className="ln-btn" id="vb-ask-no" onClick={() => setAsk(null)}>Cancel</button><button type="button" className="ln-btn go" id="vb-ask-yes" disabled={busy} onClick={ask.go}>{ask.yes}</button></div>}><p>{ask.text}</p></Modal>}
  </div>;
}

// Upstox, the third data vendor (owner 2027-01-01): free live prices + the minutes of contracts that still trade
const UP_KIND = { upstox_check: "Compare the prices", upstox_fill: "Load the missing days" };
export function UpstoxAdmin({ api, notify }) {
  const [d, setD] = useState(null), [f, setF] = useState({ token: "", api_key: "", api_secret: "", redirect_uri: "", link: "" }), [busy, setBusy] = useState(false), [tab, setTab] = useState("connect"), [ask, setAsk] = useState(null), [n, setN] = useState(0);
  const load = () => api("/api/admin/lens/upstox").then(r => { setD(r); setF(x => ({ ...x, api_key: x.api_key || r.api_key, redirect_uri: x.redirect_uri || r.redirect_uri })); }).catch(e => notify(e.message, "err"));
  useEffect(() => { load(); }, []);
  const busyJob = d && (d.jobs || []).some(j => ["queued", "running", "waiting"].includes(j.status));
  useEffect(() => { const h = setInterval(load, busyJob ? 3000 : 15000); return () => clearInterval(h); }, [busyJob]);
  const post = async (path, json, ok) => {
    setBusy(true); setAsk(null);
    try { const r = await api(`/api/admin/lens/upstox/${path}`, { method: "POST", json });
      if (r.confirm) { setAsk({ title: "Remove Upstox?", text: r.confirm, yes: "Remove Upstox", go: () => post(path, { ...json, sure: true }, ok) }); return null; }
      if (r.set) setD(r); setN(x => x + 1); if (ok) notify(ok); return r; }
    catch (e) { notify(e.message, "err"); return null; } finally { setBusy(false); }
  };
  const signed = r => { if (r) notify(r.check_ok ? "Upstox is signed in and answers" : r.check_note || "Saved, but Upstox did not answer as expected", r.check_ok ? undefined : "err"); return r; };
  if (!d) return <div className="ln-empty">Loading…</div>;
  const any = d.api_key || Object.values(d.set).some(Boolean), year = d.using === "year", ok = d.using && d.check_ok, u = d.usage || {}, ov = d.overlap;
  const stateTxt = !d.using ? (any ? "Not signed in" : "Not set up") : d.check_ok == null ? "Saved · not checked" : d.check_ok ? "Working" : "Not working";
  const inp = (k, id, l, type, ph, saved) => <label className="fl-f"><span style={{ display: "flex", alignItems: "center", gap: 6 }}>{l}{saved && <span className="fl-pill on">saved</span>}</span>
    <input id={id} type={type} value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} autoComplete={type === "password" ? "new-password" : "off"} placeholder={ph}/></label>;
  return (<div className="fl" id="up">
    <style>{CSS}</style>
    <VendorBar key={n} api={api} notify={notify} only="upstox" onChange={load}/>
    <VendorStrip id="up-strip" tiles={[
      ["Connection", stateTxt, d.checked_at ? `checked ${fmtDT(d.checked_at)}` : "Sign in below", ok ? "dh-ok" : "dh-bad"],
      ["Sign-in ends", d.until ? (year ? fmtD : fmtDT)(d.until) : "—", year ? "the 1-year token" : d.using === "day" ? "sign in again each day" : "—"],
      ["Plan", "Free", "with an Upstox account"],
      ["Requests today", inr(u.calls), `${d.limits.per_sec} a second · ${d.limits.per_min} a minute`]]}/>
    <VendorTabs id="up-tab" tab={tab} setTab={setTab} tabs={VTABS}/>
    {d.check_note && <div className="fl-warn" id="up-note">{d.check_note}</div>}
    {tab === "connect" && <div className="fl-grid3">
      <div className="fl-card" id="up-year"><h3>1-year sign-in (recommended)</h3>
        <p>On <a href="https://account.upstox.com/developer/apps" target="_blank" rel="noreferrer">Upstox's developer page</a> open the Analytics tab, press Generate Token, copy it and paste it here. It can only read prices; it cannot place orders.</p>
        {inp("token", "up-token", "1-year token", "password", d.set.year_token ? "Saved — paste a new one to replace it" : "Paste the token", d.set.year_token)}
        <div className="fl-row"><button type="button" className="ln-btn go" id="up-save" disabled={busy || !f.token.trim()} onClick={async () => { if (signed(await post("token", { year_token: f.token.trim() }))) setF(x => ({ ...x, token: "" })); }}>Save and check</button>
          {d.set.year_token && <button type="button" className="ln-btn" disabled={busy} onClick={() => post("token-remove", {}, "1-year token removed")}>Remove token</button>}</div></div>
      <div className="fl-card" id="up-conn"><h3>What works</h3>
        {(d.checks || []).length ? <table className="ln-t" id="up-checks"><tbody>{d.checks.map(([k, y, t]) => <tr key={k}><td>{y ? "✓" : k === "Upstox Plus" ? "–" : "✗"} {k}</td><td style={{ whiteSpace: "normal" }}>{t}</td></tr>)}</tbody></table> : <p>Nothing checked yet.</p>}
        <div className="fl-row"><button type="button" className="ln-btn go" id="up-check" disabled={busy || (!d.using && !Object.keys(d.bad).length)} onClick={async () => signed(await post("check", {}))}>Check with Upstox</button>
          {any && <button type="button" className="ln-btn" id="up-remove" disabled={busy} onClick={() => setAsk({ title: "Remove Upstox?", text: "The saved token and keys are deleted from Lens. To stop using it for a while, switch it off instead.", yes: "Remove Upstox", go: () => post("remove", {}, "Upstox removed") })}>Remove Upstox</button>}</div></div>
      <div className="fl-card" id="up-day"><h3>Daily sign-in</h3><p>Only when the 1-year token does not work for live prices. It ends every night at 3:30 am.</p>
        {inp("api_key", "up-key", "API key", "text", "")}{inp("api_secret", "up-secret", "API secret", "password", d.set.api_secret ? "Leave empty to keep the saved one" : "Paste the secret", d.set.api_secret)}{inp("redirect_uri", "up-redirect", "Redirect address (the same as in your Upstox app)", "text", "")}
        <div className="fl-row"><button type="button" className="ln-btn" id="up-app-save" disabled={busy || !f.api_key} onClick={async () => { if (await post("settings", { api_key: f.api_key.trim(), redirect_uri: f.redirect_uri.trim() || null, ...(f.api_secret ? { api_secret: f.api_secret } : {}) }, "Saved")) setF(x => ({ ...x, api_secret: "" })); }}>Save</button>
          <button type="button" className="ln-btn go" id="up-connect" disabled={busy || !d.api_key || !d.set.api_secret} onClick={async () => { const w = window.open("", "_blank"); setF(x => ({ ...x, link: "" })); const r = await post("connect", {}); if (r && r.url) { if (w) w.location = r.url; else window.location.href = r.url; } else if (w) w.close(); }}>Connect Upstox</button></div>
        {inp("link", "up-link", "Address from the Upstox tab after the sign-in", "text", "https://127.0.0.1/upstox?code=…&state=…")}
        <div className="fl-row"><button type="button" className="ln-btn go" id="up-finish" disabled={busy || !f.link.trim()} onClick={async () => { if (signed(await post("link", { link: f.link.trim() }))) setF(x => ({ ...x, link: "" })); }}>Finish</button></div></div>
    </div>}
    {tab === "usage" && <UsageTiles id="up-usage" tiles={[["Requests today", inr(u.calls), "the history and the checks; live prices are not counted"], ["Per second", d.limits.per_sec, "Upstox allows 50"], ["Per minute", d.limits.per_min, "Upstox allows 500"],
      ["Per 30 minutes", inr(d.limits.per_30min), "Upstox allows 2,000"], ["Limit hits", inr(u.limited), "a hit waits, then goes on slower"], ["Failed requests", inr(u.failed), `today · ${u.avg_ms || 0} ms an answer`]]}/>}
    {tab === "gaps" && <div className="fl-card" id="up-fill"><h3>Load the missing days from Upstox</h3>
      <p>Upstox keeps the minutes of contracts that still trade. A script is loaded only when Upstox can complete every missing day; days whose contracts have ended stay open for Fyers. A minute already stored is never replaced.</p>
      <div className="fl-row"><button type="button" className="ln-btn" id="up-verify" disabled={busy || busyJob || !d.using} onClick={() => post("verify", {}, "Comparing…")}>1 · Compare with the stored prices</button>
        <button type="button" className="ln-btn go" id="up-go" disabled={busy || busyJob || !d.using || !ov} title={ov ? "" : "Compare first"} onClick={() => ov.ok ? post("fill", {}, "Loading…") : setAsk({ title: "The prices were not the same", text: "The comparison did not pass. Loading anyway puts prices into the backtest data that differ from Fyers'.", yes: "Load anyway", go: () => post("fill", { force: true }, "Loading…") })}>2 · Load the missing days</button></div>
      <label className="fl-row" style={{ fontSize: 13 }}><input type="checkbox" id="up-auto" checked={!!d.fill_on} disabled={busy} onChange={e => post("settings", { fill_on: e.target.checked }, "Saved")}/>Every evening by itself when Fyers is not signed in (after the comparison passed)</label>
      {ov && <table className="ln-t" id="up-ov"><thead><tr><th>Script</th><th>Day</th><th>Result</th><th>Same prices</th></tr></thead><tbody>{Object.entries(ov.scripts || {}).map(([k, v]) => <tr key={k}><td><b>{k}</b></td><td>{v.day || "—"}</td>
        <td><span className={`fl-pill ${v.ok ? "on" : "warn"}`}>{v.ok ? "✓ the same" : "⚠ not the same"}</span> {v.note}</td><td>{(v.parts || []).map(x => `${x[0]} ${x[2]}%`).join(" · ")}</td></tr>)}</tbody></table>}
      {(d.jobs || []).length > 0 && <table className="ln-t" id="up-jobs"><thead><tr><th>Job</th><th>Status</th><th>Now / result</th><th>Started</th></tr></thead><tbody>{d.jobs.map(j => <tr key={j.id}><td>{UP_KIND[j.kind] || j.kind}</td><td>{j.status}</td>
        <td>{(j.progress || {}).summary || (j.status === "running" ? (j.progress || {}).step : "") || j.message}</td><td>{fmtDT(j.created_at)}</td></tr>)}</tbody></table>}</div>}
    {ask && <Modal id="up-ask" title={ask.title} onClose={() => setAsk(null)} foot={<div className="fl-row" style={{ justifyContent: "flex-end" }}><button type="button" className="ln-btn" id="up-ask-no" onClick={() => setAsk(null)}>Cancel</button>
      <button type="button" className="ln-btn go" id="up-ask-yes" disabled={busy} onClick={ask.go}>{ask.yes}</button></div>}><p>{ask.text}</p></Modal>}
  </div>);
}

// Delta Exchange (owner 2027-01-01): its own console — crypto, US stocks, metals and oil as perpetual futures with their index price, and the daily
// options of Bitcoin and Ether. Prices need no sign-in; the key is only checked here (it trades from the Brokers page in Lens).
const DX_SUB = [["all", "All"], ["crypto", "Crypto"], ["us", "US stocks"], ["metal", "Metals & oil"]];
const DX_ACT = ["queued", "running", "waiting", "paused"];
const usd = v => v == null ? "—" : v >= 1e9 ? `$${(v / 1e9).toFixed(1)} bn` : v >= 1e6 ? `$${(v / 1e6).toFixed(1)} m` : `$${Math.round(v / 1e3)} k`;
export function DeltaAdmin({ api, notify }) {
  const [d, setD] = useState(null), [busy, setBusy] = useState(false), [sub, setSub] = useState("all"), [q, setQ] = useState(""), [rate, setRate] = useState(""), [dlg, setDlg] = useState(null), [err, setErr] = useState("");
  const load = () => api("/api/admin/lens/delta").then(r => { setD(r); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  const run = d && d.jobs.find(j => DX_ACT.includes(j.status));
  useEffect(() => { const h = setInterval(load, run ? 3000 : 20000); return () => clearInterval(h); }, [!!run]);
  const post = async (a, json, ok) => { setBusy(true); try { const r = await api(`/api/admin/lens/delta/${a}`, { method: "POST", json }); setD(r); if (ok) notify(ok); return r; } catch (e) { notify(e.message, "err"); return null; } finally { setBusy(false); } };
  const job = async (id, action) => { try { await api(`/api/admin/lens/fyers/jobs/${id}`, { method: "POST", json: { action } }); load(); } catch (e) { notify(e.message, "err"); } };
  if (!d) return <div className="ln-empty">{err || "Loading…"}</div>;
  const s = d.settings, k = s.checked.key || {}, have = d.scripts.filter(x => x.sets.fut), Q = q.trim().toUpperCase();
  const bytes = d.scripts.reduce((a, x) => a + Object.values(x.sets).reduce((b, v) => b + v.bytes, 0), 0);
  const list = d.scripts.filter(x => (sub === "all" || x.sub === sub) && (!Q || x.k.includes(Q) || x.name.toUpperCase().includes(Q)));
  const cell = v => v ? <span><b>{fmtD(v.from)}</b> → {fmtD(v.to)}<small style={{ display: "block", color: "var(--t3)" }}>{n(v.rows)} candles</small></span> : <span style={{ color: "var(--t3)" }}>not loaded</span>;
  const p = (run && run.progress) || {}, pct = p.total ? Math.round(100 * (p.done || 0) / p.total) : 0;
  return (<div className="fl" id="dx">
    <style>{CSS}</style>
    <VendorStrip id="dx-strip" tiles={[
      ["Prices", s.checked.prices ? (s.checked.prices_ok ? "Working" : "Not working") : "Not checked", s.checked.prices_ok === false ? s.checked.prices : "no sign-in needed", s.checked.prices_ok ? "dh-ok" : s.checked.prices ? "dh-bad" : ""],
      ["Your key", !s.key_set ? "Not set" : k.ok ? "Working" : k.ok === false ? "Refused here" : "Not checked", k.ok ? `free money ₹${inr(k.wallet)}` : s.checked_at ? `checked ${fmtDT(s.checked_at)}` : "only needed for trading", k.ok ? "dh-ok" : k.ok === false ? "dh-bad" : ""],
      ["Stored", `${have.length} of ${d.scripts.length} scripts`, size(bytes)],
      ["Up to", have.length ? fmtD(have.map(x => x.sets.fut.to).sort().pop()) : "—", `last finished day ${fmtD(d.last_day)}`]]}/>
    {s.key_set && k.ok === false && <div className="fl-warn" id="dx-note">{k.note}</div>}
    {run && <div className="fl-card" id="dx-run"><div className="fl-row"><h3 style={{ flex: 1 }}>{run.status === "paused" ? "Paused" : run.status === "queued" ? "Waiting to start" : "Loading"}</h3>
        {run.status === "paused" ? <button type="button" className="ln-btn go" onClick={() => job(run.id, "resume")}>Resume</button> : <button type="button" className="ln-btn" id="dx-pause" onClick={() => job(run.id, "pause")}>Pause</button>}
        <button type="button" className="ln-btn" onClick={() => job(run.id, "cancel")}>Cancel</button></div>
      <div className="dx-bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${Math.max(2, pct)}%` }}/></div>
      <small style={{ color: "var(--t2)" }}>{p.step || run.message || "Starting"}{p.total ? ` · ${p.done || 0} of ${p.total} parts done` : ""}{p.rows ? ` · ${n(p.rows)} candles` : ""}</small></div>}
    <div className="fl-grid3">
      <div className="fl-card"><h3>Load</h3><p>Every script from its first day on Delta Exchange. Days already stored are skipped, so this also brings everything up to date.</p>
        <div className="fl-row"><button type="button" className="ln-btn go" id="dx-load" disabled={busy || !!run} onClick={() => setDlg({ subs: { crypto: true, us: true, metal: true }, fut: true, opt: true })}>Load or update…</button></div>
        <label className="fl-row" style={{ fontSize: 13 }}><input type="checkbox" id="dx-daily" checked={s.daily_on} disabled={busy} onChange={e => post("settings", { daily_on: e.target.checked }, "Saved")}/>Every evening by itself, after 17:30</label></div>
      <div className="fl-card"><h3>Your key</h3><p>Checks the prices and the key. Nothing is ordered. To trade with it, add Delta Exchange on the Brokers page in Lens.</p>
        <div className="fl-row"><button type="button" className="ln-btn" id="dx-check" disabled={busy} onClick={() => post("check", {}, "Checked")}>Check now</button>
          <button type="button" className={`ln-btn${s.on ? "" : " go"}`} id="dx-switch" disabled={busy} onClick={() => post("settings", { on: !s.on }, s.on ? "Delta Exchange is off" : "Delta Exchange is on")}>{s.on ? "Switch off" : "Switch on"}</button></div></div>
      <div className="fl-card"><h3>Rupees for one dollar</h3><p>Profits are shown in rupees at this rate. Use the rate on your Delta Exchange statement.</p>
        <div className="fl-row"><input id="dx-rate" className="dc-q" style={{ maxWidth: 110 }} inputMode="decimal" value={rate} placeholder={String(s.usd_inr)} onChange={e => setRate(e.target.value.replace(/[^0-9.]/g, ""))} aria-label="Rupees for one dollar"/>
          <button type="button" className="ln-btn" id="dx-rate-save" disabled={busy || !+rate} onClick={async () => { if (await post("settings", { usd_inr: +rate }, "Saved")) setRate(""); }}>Save</button></div></div>
    </div>
    <div className="dc-bar"><input className="dc-q" id="dx-q" placeholder="Search: Bitcoin, Tesla, Gold…" value={q} onChange={e => setQ(e.target.value)} aria-label="Search the scripts"/>
      <div className="dc-seg" id="dx-subs">{DX_SUB.map(([g, l]) => <button key={g} type="button" className={sub === g ? "on" : ""} onClick={() => setSub(g)}>{l} <em>{g === "all" ? d.scripts.length : d.scripts.filter(x => x.sub === g).length}</em></button>)}</div></div>
    <div className="ln-tw"><table className="ln-t" id="dx-list"><thead><tr><th>Script</th><th>Futures (perpetual)</th><th>Index price</th><th>Daily options</th><th className="num">Traded a day</th><th className="num">Fee each side</th><th/></tr></thead>
      <tbody>{list.map(x => <tr key={x.k} data-script={x.k}><td><b>{x.name}</b><small style={{ display: "block", color: "var(--t3)" }}>{x.k}</small></td><td>{cell(x.sets.fut)}</td><td>{cell(x.sets.spot)}</td>
        <td>{x.options ? x.sets.opt ? <span><b>{fmtD(x.sets.opt.from)}</b> → {fmtD(x.sets.opt.to)}<small style={{ display: "block", color: "var(--t3)" }}>{n(x.sets.opt.days)} days</small></span> : <span style={{ color: "var(--t3)" }}>not loaded</span> : "—"}</td>
        <td className="num">{usd(x.turnover)}</td><td className="num">{x.fee} %</td>
        <td><button type="button" className="ln-btn sm" disabled={busy || !!run} onClick={() => post("load", { symbols: [x.k] }, `${x.name}: loading`)}>{x.sets.fut ? "Update" : "Load"}</button></td></tr>)}
        {!list.length && <tr><td colSpan={7} className="ln-empty">{d.scripts.length ? "No script matches." : "Nothing here yet. Press Load or update: Lens reads Delta Exchange's list first."}</td></tr>}</tbody></table></div>
    {d.jobs.length > 0 && <div className="fl-card"><h3>Activity</h3><div className="ln-tw"><table className="ln-t" id="dx-jobs"><thead><tr><th>When</th><th>What</th><th>Result</th><th>Status</th></tr></thead><tbody>{d.jobs.map(j => <tr key={j.id}><td>{fmtDT(j.created_at)}</td>
      <td>{j.kind === "delta_daily" ? "Evening update" : `Load${j.params.symbols ? ` ${j.params.symbols.slice(0, 4).join(", ")}${j.params.symbols.length > 4 ? "…" : ""}` : ""}`}</td><td style={{ whiteSpace: "normal" }}>{(j.progress || {}).rows ? `${n(j.progress.rows)} candles` : j.message || "—"}</td>
      <td><span className={`fl-pill ${(STATUS[j.status] || ["wait"])[0]}`}>{(STATUS[j.status] || [0, j.status])[1]}</span></td></tr>)}</tbody></table></div></div>}
    {dlg && <Modal id="dx-dlg" title="Load or update" onClose={() => setDlg(null)} foot={<div className="fl-row" style={{ justifyContent: "flex-end" }}><button type="button" className="ln-btn" onClick={() => setDlg(null)}>Cancel</button>
      <button type="button" className="ln-btn go" id="dx-go" disabled={busy || !(dlg.fut || dlg.opt) || !Object.values(dlg.subs).some(Boolean)} onClick={async () => {
        if (await post("load", { subs: Object.keys(dlg.subs).filter(g => dlg.subs[g]), data: [...(dlg.fut ? ["futures"] : []), ...(dlg.opt ? ["options"] : [])] }, "Loading started")) setDlg(null); }}>Start</button></div>}>
      <p>Futures take a few minutes a group. The daily options of Bitcoin and Ether take about two to three hours the first time.</p>
      <div className="fl-row">{DX_SUB.slice(1).map(([g, l]) => <label key={g} className="fl-row" style={{ fontSize: 14 }}><input type="checkbox" checked={dlg.subs[g]} onChange={e => setDlg({ ...dlg, subs: { ...dlg.subs, [g]: e.target.checked } })}/>{l}</label>)}</div>
      <div className="fl-row"><label className="fl-row" style={{ fontSize: 14 }}><input type="checkbox" checked={dlg.fut} onChange={e => setDlg({ ...dlg, fut: e.target.checked })}/>Futures and index price</label>
        <label className="fl-row" style={{ fontSize: 14 }}><input type="checkbox" checked={dlg.opt} onChange={e => setDlg({ ...dlg, opt: e.target.checked })}/>Daily options (Bitcoin, Ether)</label></div></Modal>}
  </div>);
}

// Dhan fills the gaps Fyers has (2026-12-10): 1 find the gaps · 2 compare Dhan with Fyers on a recent day (the gate) · 3 fill
const KIND_TXT = { dhan_scan: "Find the gaps", dhan_check: "Compare with Fyers", dhan_fill: "Fill the gaps" };
function DhanFill({ d, busy, post }) {
  const by = d.holes_by || {}, idxs = Object.keys(by), ov = d.overlap || {}, passed = new Set(d.passed || []);
  const compared = idxs.filter(i => ov[i] && ov[i].day);
  const saved = d.client_id && d.set.access_token;
  const [warn, setWarn] = useState(false);
  const pill = i => { const o = ov[i]; if (!o) return <span style={{ color: "var(--t3)" }}>not compared yet</span>;
    return <span className={`fl-pill ${passed.has(i) ? "on" : "warn"}`} title={o.note || ""}>{passed.has(i) ? "✓ close to Fyers" : "⚠ differs by paise"}
      {o.day ? ` · ${o.day}: ${o.near_pct != null ? `${o.near_pct}% within 1% · ` : ""}${o.close_eq_pct}% exactly equal` : ""}</span>; };
  return (<div className="fl-card" id="dh-fill"><h3>Fill the gaps from Dhan</h3>
    <p>One data set: Dhan fills only days Fyers was asked for and has nothing; Fyers wins any minute both have. Dhan gives ATM ±10 strikes of the near
      expiry — strikes further out and expired futures stay missing.</p>
    <div className="fl-row">
      <button type="button" className="ln-btn" id="dh-scan" disabled={busy} onClick={() => post("scan", {}, "Looking for gaps…")}>1 · Find the gaps</button>
      <button type="button" className="ln-btn" id="dh-verify" disabled={busy || !saved || !idxs.length} onClick={() => post("verify", { indices: idxs }, "Comparing with Fyers…")}>2 · Compare with Fyers</button>
      <button type="button" className="ln-btn go" id="dh-go" disabled={busy || !saved || !compared.length} title={compared.length ? "" : "Compare with Fyers first"}
        onClick={() => setWarn(true)}>3 · Fill the gaps</button>
      {d.holes_at && <small style={{ color: "var(--t3)" }}>gaps found {fmtDT(d.holes_at)}</small>}</div>
    {d.holes_at && <table className="ln-t" id="dh-holes"><thead><tr><th>Index</th><th>Days Fyers lacks</th><th>Requests</th><th>Prices vs Fyers</th></tr></thead><tbody>
      {idxs.length ? idxs.map(i => <tr key={i} data-idx={i}><td><b>{i}</b></td><td>{by[i].days.join(", ")}</td><td>{by[i].calls.toLocaleString("en-IN")}</td><td>{pill(i)}</td></tr>)
        : <tr><td colSpan={4}>No gaps — Fyers (or an earlier fill) has every asked day.</td></tr>}</tbody></table>}
    {(d.jobs || []).length > 0 && <table className="ln-t" id="dh-jobs"><thead><tr><th>Job</th><th>Status</th><th>Now / result</th><th>Started</th></tr></thead><tbody>
      {d.jobs.map(j => <tr key={j.id}><td>{KIND_TXT[j.kind] || j.kind}</td><td>{j.status}</td>
        <td>{(j.progress || {}).summary || (j.status === "running" ? (j.progress || {}).step : "") || j.message}</td><td>{fmtDT(j.created_at)}</td></tr>)}</tbody></table>}
    {warn && <div className="fl-modal-back" onMouseDown={e => e.target === e.currentTarget && setWarn(false)}>
      <div className="fl-modal" role="alertdialog" aria-label="Fill the gaps from Dhan" id="dh-warn">
        <h3>Fill {compared.reduce((a, i) => a + by[i].holes, 0)} gaps from Dhan?</h3>
        <p>Dhan builds its minute candles from its own feed, so its prices are not always the same as Fyers' (or Quantman's) — usually a few paise.
          On the day both have:</p>
        <ul>{compared.map(i => <li key={i}><b>{i}</b>: {ov[i].near_pct != null ? `${ov[i].near_pct}% of minutes within 1%, ` : ""}{ov[i].close_eq_pct}% exactly equal
          ({by[i].days.length} day{by[i].days.length === 1 ? "" : "s"} to fill)</li>)}</ul>
        <p>Backtests on these days will use Dhan's prices; a trade there can differ from Quantman by a few paise. Fyers' own minutes are never replaced.</p>
        <div className="fl-row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="ln-btn" id="dh-warn-no" onClick={() => setWarn(false)}>Cancel</button>
          <button type="button" className="ln-btn go" id="dh-warn-yes" disabled={busy} onClick={async () => {
            setWarn(false); await post("fill", { indices: compared, force: compared.some(i => !passed.has(i)) }, "Filling…"); }}>Fill with Dhan's prices</button></div>
      </div></div>}
  </div>);
}


// the daily sign-in by itself (2026-12-10: "both automatic, with the option to turn it to manual — sometimes I take a break and don't pay")
const MODES = [["auto", "Automatic"], ["manual", "Manual"]];      // (on / off = the vendor's switch, VendorBar)
const MODE_TXT = { auto: "Lens signs in by itself every day.", manual: "You sign in yourself every day.", paused: "Switched off: no live prices, no renewals, no reminders. The sign-in and what is stored stay." };
function ModeSeg({ id, mode, busy, onPick, off = [] }) {
  if (mode === "paused") return null;
  return <span className="ln-chips fl-seg" id={id} role="radiogroup">{MODES.map(([k, l]) =>
    <button key={k} type="button" data-mode={k} className={(mode || "auto") === k ? "on" : ""} disabled={busy || off.includes(k)}
      title={off.includes(k) ? "Not possible for this vendor" : ""} onClick={() => onPick(k)}>{l}</button>)}</span>;
}
function FyersAuto({ s, busy, post }) {
  const [pin, setPin] = useState("");
  const left = s.refresh_left;
  return (<div className="fl-card" id="fl-auto"><h3>Daily sign-in</h3>
    <ModeSeg id="fl-mode" mode={s.mode} busy={busy} onPick={m => post("settings", { mode: m }, "Saved")}/>
    <p>{MODE_TXT[s.mode || "auto"]}{(s.mode || "auto") === "auto" && " After 6:30 am it uses the 15-day sign-in from your last Connect and your Fyers PIN — then once every 15 days you click Connect."}</p>
    {(s.mode || "auto") === "auto" && <>
      <label className="fl-f"><span style={{ display: "flex", alignItems: "center", gap: 6 }}>Fyers PIN {s.pin_set && <span className="fl-pill on">saved</span>}</span>
        <input id="fl-pin" type="password" inputMode="numeric" maxLength={6} value={pin} onChange={e => setPin(e.target.value.replace(/\D/g, ""))} autoComplete="new-password"
          placeholder={s.pin_set ? "Saved — type a new one to replace it" : "The 4-digit PIN you sign in to Fyers with"}/>
        <small style={{ fontWeight: 500, color: "var(--t3)" }}>Sealed like the app secret; never shown again.</small></label>
      <div className="fl-row"><button type="button" className="ln-btn go" id="fl-pin-save" disabled={busy || pin.length < 4} onClick={async () => { if (await post("settings", { pin }, "PIN saved")) setPin(""); }}>Save PIN</button>
        {s.pin_set && <button type="button" className="ln-btn" onClick={() => post("settings", { clear_pin: true }, "PIN removed")}>Remove PIN</button>}</div>
      <table className="ln-t" id="fl-auto-t"><tbody>
        <tr><td>15-day sign-in</td><td>{!s.refresh_set ? "Not yet — click Connect once" : left > 0 ? `${Math.floor(left)} day${Math.floor(left) === 1 ? "" : "s"} left` : "Ended — click Connect once"}</td></tr>
        <tr><td>Last automatic sign-in</td><td>{s.auto_note || "—"}{s.auto_at ? ` · ${fmtDT(s.auto_at)}` : ""}</td></tr></tbody></table>
      {left != null && left <= 2 && <div className="fl-warn" id="fl-auto-warn">The 15-day sign-in ends {left > 0 ? "soon" : "now"} — click Connect Fyers once to start the next 15 days.</div>}</>}
  </div>);
}
function DhanAuto({ d, busy, post }) {
  const mode = d.mode || "auto";
  return (<div className="fl-card" id="dh-auto"><h3>Daily sign-in</h3>
    <ModeSeg id="dh-mode" mode={mode} busy={busy} onPick={m => post("settings", { mode: m }, "Saved")}/>
    <p>{MODE_TXT[mode]}{mode === "auto" && " Lens renews Dhan's 24-hour token about 3 hours before it ends — you paste a token only once."}</p>
    <p id="dh-auto-t"><b>Last renewal:</b> {d.renew_note || "not yet"}{d.renew_at ? ` · ${fmtDT(d.renew_at)}` : ""}</p>
  </div>);
}


// missing futures days from Fyers' own continuous series (2026-12-10: "most of my quants use the futures for the entry")
function FyersFill({ st, busy, run }) {
  const s = st.settings, by = s.fut_holes_by || {}, ks = Object.keys(by).sort((a, b) => by[b].days - by[a].days), res = s.fut_result;
  const total = ks.reduce((a, k) => a + by[k].days, 0);
  const [warn, setWarn] = useState(false), [force, setForce] = useState(false);
  const running = (st.jobs || []).some(j => ["gap_scan", "fut_fill"].includes(j.kind) && ["queued", "running"].includes(j.status));
  return (<div className="fl-card" id="fl-fill"><h3>Fill the missing futures days</h3>
    <p>From Fyers' own continuous futures — the near-month contract, the same source as the rest of your futures. Each stretch is first compared with the
      days around it that are stored; only days with no futures at all are filled, and a minute already stored is never replaced. Index options are
      filled in the Dhan tab.</p>
    <div className="fl-row">
      <button type="button" className="ln-btn" id="fl-gscan" disabled={busy || running} onClick={() => run("gap_scan")}>1 · Find the gaps</button>
      <button type="button" className="ln-btn go" id="fl-gfill" disabled={busy || running || !total} onClick={() => setWarn(true)}>2 · Fill the futures</button>
      {s.fut_holes_at && <small style={{ color: "var(--t3)" }}>gaps found {fmtDT(s.fut_holes_at)}{running ? " · working…" : ""}</small>}</div>
    {s.fut_holes_at && <table className="ln-t" id="fl-gtab"><thead><tr><th>Script</th><th>Missing futures days</th><th>From</th><th>To</th><th>Days</th></tr></thead><tbody>
      {ks.length ? ks.slice(0, 60).map(k => <tr key={k} data-idx={k}><td><b>{k}</b></td><td>{by[k].list.join(", ")}{by[k].days > by[k].list.length ? " …" : ""}</td>
        <td>{by[k].first}</td><td>{by[k].last}</td><td>{by[k].days}</td></tr>) : <tr><td colSpan={5}>No missing futures days.</td></tr>}</tbody></table>}
    {res && <div id="fl-gres"><p><b>Last fill:</b> {res.summary} · {fmtDT(res.at)}</p>
      {Object.entries(res.scripts || {}).some(([, v]) => v.skipped) && <table className="ln-t"><thead><tr><th>Script</th><th>Filled</th><th>Not filled</th><th>Why</th></tr></thead><tbody>
        {Object.entries(res.scripts).filter(([, v]) => v.skipped).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v.filled}</td><td>{v.skipped}</td><td>{v.why}</td></tr>)}</tbody></table>}</div>}
    {warn && <div className="fl-modal-back" onMouseDown={e => e.target === e.currentTarget && setWarn(false)}>
      <div className="fl-modal" role="alertdialog" aria-label="Fill the missing futures days" id="fl-gwarn">
        <h3>Fill {total.toLocaleString("en-IN")} missing futures days?</h3>
        <p>The days come from Fyers' continuous futures series, asked through today's contract. Before writing, each stretch is compared with the stored
          contract on the days around it: at least 98% of the closes must be within 0.05% (a few points), and on an expiry day the series must still be the expiring contract.
          A stretch that fails the comparison is left out and listed with the reason.</p>
        <label className="fl-row" style={{ fontSize: 13 }}><input type="checkbox" id="fl-gforce" checked={force} onChange={e => setForce(e.target.checked)}/>
          Also fill stretches with no stored day around to compare with (e.g. a script's first months)</label>
        <div className="fl-row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="ln-btn" id="fl-gwarn-no" onClick={() => setWarn(false)}>Cancel</button>
          <button type="button" className="ln-btn go" id="fl-gwarn-yes" onClick={() => { setWarn(false); run("fut_fill", { force, indices: ks }); }}>Fill the futures</button></div>
      </div></div>}
  </div>);
}


// Lens Live — the vendors' live feeds side by side (2026-12-10, owner: "two data sources is most trustable … compare the reliability,
// trust and speed"): today's state of each feed and the last 30 days, with a plain verdict.
// owner 2026-12-22: "the 1,000 lots could be a setting in the admin app — 1,000 by default, I can extend it": the most lots ONE live quant may hold
// (× the quant's own lots in each leg), checked on deploy / edit and by live auto-compound. Not per portfolio, not per broker.
function LiveLimits({ api, notify }) {
  const [d, setD] = useState(null), [v, setV] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const load = () => api("/api/admin/lens/live/limits").then(r => { setD(r); setV(String(r.max_lots)); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  const save = async () => { setBusy(true); setErr("");
    try { await api("/api/admin/lens/live/limits", { method: "POST", json: { max_lots: +v } }); notify && notify(`Live quants may now hold up to ${(+v).toLocaleString("en-IN")} lots`); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); } };
  const n = +v, changed = d && n !== d.max_lots;
  return (<div className="fl-card" id="lf-limits"><h3>Most lots per live quant</h3>
    <div className="fl-row"><input id="lf-maxlots" inputMode="numeric" value={v} onChange={e => setV(e.target.value.replace(/\D/g, ""))} style={{ width: 120 }} aria-label="Most lots per live quant"/>
      <span>lots</span>
      <button type="button" className="ln-btn go" id="lf-maxlots-save" disabled={busy || !changed || !(n >= 1 && n <= 1000000)} onClick={save}>Save</button></div>
    <p>The largest “Lots” one live quant may run with — it multiplies each leg's own lots (a leg of 2 lots at 1,000 trades 2,000 lots). It is per live
      quant — not per portfolio and not for the whole broker account: a portfolio of 5 quants can run 5 quants each up to this. Deploying or editing
      above it is refused, and auto-compound stops growing a quant at it. Every order is still split below the exchange's freeze quantity and sent at
      most 10 a second. Default 1,000.</p>
    {d && <p style={{ color: "var(--t3)" }} id="lf-maxlots-now">Largest live quant now: {d.largest ? `L${d.largest.id} ${d.largest.name} · ${d.largest.lot_mult.toLocaleString("en-IN")} lots` : "none running"}
</p>}
    {err && <div className="fl-warn">{err}</div>}</div>);
}

export function LiveFeeds({ api, notify }) {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [ask, setAsk] = useState(null);
  const setPrim = async v => { setAsk(null); setBusy(true); try { await api("/api/admin/lens/live/primary", { method: "POST", json: { primary: v } });
    notify && notify(`Prices now from ${VNAME[v]} (within a minute)`); await load(); } catch (e) { setErr(e.message); } finally { setBusy(false); } };
  const load = () => api("/api/admin/lens/live/health").then(r => { setD(r); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); const h = setInterval(load, 5000); return () => clearInterval(h); }, []);
  if (err && !d) return <div className="fl"><style>{CSS}</style><div className="ln-empty" id="lf-err">{err}</div>
    <LiveLimits api={api} notify={notify}/><FeedReliability api={api}/></div>;                                    // (the record stays readable while the live service is down)
  if (!d) return <div className="ln-empty">Loading…</div>;
  const f = d.feeds || {}, ms = v => v == null ? "—" : v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(1)} s`;
  const tile = v => { const s = f[v] || {}; const ok = s.status === "connected";
    return [VNAME[v], ok ? "Connected" : (s.status || "off"), `${inr(s.subscribed)} subscribed · ${inr(s.seen)} ticking · delay ${ms(s.delay_p50)}`, ok ? "dh-ok" : "dh-bad"]; };
  const days = d.days || [], byDay = {};
  days.forEach(r => { (byDay[r.day] = byDay[r.day] || {})[r.vendor] = r; });
  const use = Object.keys(VNAME).filter(v => f[v] && !f[v].resting), had = Object.keys(VNAME).filter(v => days.some(r => r.vendor === v));   // in use now · had a day
  const ready = (d.vendors || []).filter(v => v.on && v.signed_in).map(v => v.key), prim = d.primary_set || "fyers", picks = Object.keys(VNAME).filter(v => v === prim || ready.includes(v));
  const verdict = o => {                                         // the day's best of each measure, when it is clearly the best
    const vs = Object.entries(o); if (vs.length < 2) return "—";
    const words = [], best = (k, gap, say) => { const xs = vs.filter(([, r]) => r[k] != null).sort((a, b) => a[1][k] - b[1][k]); if (xs.length > 1 && xs[1][1][k] - xs[0][1][k] >= gap) words.push(`${VNAME[xs[0][0]]} ${say}`); };
    best("delay_p50", 50, "was the fastest"); best("silent_max", 1, "had the fewest gaps"); best("reconnects", 1, "dropped the least");
    return words.join(" · ") || "About the same";
  };
  return (<div className="fl" id="lf">
    <style>{CSS}</style>
    <VendorBar api={api} notify={notify} onChange={load} main={d.primary_set}/>
    <VendorStrip id="lf-strip" tiles={[...use.map(tile), ["Instruments", inr(d.instruments), Object.entries(d.kinds || {}).map(([k, v]) => `${k} ${v}`).join(" · ")],
      ["Today", d.day || "—", "values refresh every 5 s"]]}/>
    {err && <div className="fl-warn">{err}</div>}
    <div className="fl-grid3">{use.map(v => { const s = f[v] || {}; return <div key={v} className="fl-card" id={`lf-${v}`}><h3>{VNAME[v]} now</h3>
      <table className="ln-t"><tbody>
        <tr><td>Status</td><td>{s.status || "off"}{s.since ? ` · since ${s.since.slice(11, 16)}` : ""}</td></tr>
        <tr><td>Ticks · trades</td><td>{inr(s.ticks)} · {inr(s.trades)}</td></tr>
        <tr><td>Delay (half / worst 1%)</td><td>{ms(s.delay_p50)} / {ms(s.delay_p99)}</td></tr>
        <tr><td>Silent while another ticked</td><td>{inr(s.silent)}</td></tr>
        <tr><td>Reconnects today</td><td>{inr(s.reconnects)}</td></tr>
        {s.error && <tr><td>Last message</td><td style={{ color: "var(--t3)" }}>{s.error}</td></tr>}</tbody></table></div>; })}
      <div className="fl-card" id="lf-primary"><h3>Prices from</h3>
        <span className="ln-chips fl-seg" role="radiogroup" aria-label="The vendor whose prices Lens uses">{picks.map(v =>
          <button key={v} type="button" id={`lf-prim-${v}`} className={prim === v ? "on" : ""} disabled={busy}
            onClick={() => v !== prim && setAsk(v)}>{VNAME[v]}</button>)}</span>
        <p>Lens uses this vendor's prices for every bar, indicator and stop. The others are the backup: if this one goes quiet on an
          instrument for 3 seconds, a backup's prices carry on for it until this one is back. With only one connected, Lens still works.
          {d.primary && d.primary !== (d.primary_set || "fyers") ? " (Switching — the live service picks it up within a minute.)" : ""}</p></div></div>
    {ask && (() => { const nm = x => VNAME[x], from = d.primary_set || "fyers", to = ask, st = (f[to] || {}).status;
      const up = st === "connected", other = (f[from] || {}).status === "connected";
      return <Modal id="lf-prim-pop" title={`Switch prices to ${nm(to)}?`} onClose={() => setAsk(null)}
        foot={<div className="fl-row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="ln-btn" id="lf-prim-no" onClick={() => setAsk(null)}>Cancel</button>
          <button type="button" className="ln-btn go" id="lf-prim-yes" disabled={busy} onClick={() => setPrim(to)}>Switch to {nm(to)}</button></div>}>
        <p>Every bar, indicator and stop of every running quant will use <b>{nm(to)}</b>'s prices from the next minute (within a minute).
          {other ? <> {nm(from)} becomes the backup: if {nm(to)} goes quiet on an instrument for 3 seconds, {nm(from)}'s prices carry on for it.</> : ""}</p>
        <p id="lf-prim-state">{nm(to)} now: <b style={{ color: up ? "var(--long)" : "var(--short)" }}>{up ? "Connected" : (st || "not connected")}</b>
          {up ? ` · ${inr((f[to] || {}).seen)} instruments ticking · delay ${ms((f[to] || {}).delay_p50)}` : ""}
          {" · "}{nm(from)} now: {other ? "Connected" : ((f[from] || {}).status || "not connected")}</p>
        {!up && <div className="fl-warn" id="lf-prim-warn">{nm(to)} is not connected right now. Until it is, Lens keeps going on {other ? `${nm(from)}'s prices (the backup)` : "no live prices"} — switch only if you are sure.</div>}
        <p style={{ color: "var(--t3)" }}>Bars already closed today stay as they were; only the minutes from the switch on use the new prices.</p>
      </Modal>; })()}
    <LiveLimits api={api} notify={notify}/>
    <FeedReliability api={api}/>
    <div className="fl-card" id="lf-days"><h3>Reliability by day</h3>
      <table className="ln-t"><thead><tr><th>Day</th>{had.map(v => <th key={v}>{VNAME[v]} delay</th>)}{had.map(v => <th key={v}>{VNAME[v]} gaps</th>)}<th>Reconnects {had.map(v => VNAME[v][0]).join(" · ")}</th><th>Verdict</th></tr></thead><tbody>
        {Object.keys(byDay).length ? Object.entries(byDay).map(([day, v]) => <tr key={day}><td>{day}</td>{had.map(x => <td key={x}>{ms((v[x] || {}).delay_p50)}</td>)}
          {had.map(x => <td key={x}>{(v[x] || {}).silent_max ?? "—"}</td>)}<td>{had.map(x => (v[x] || {}).reconnects ?? "—").join(" · ")}</td>
          <td>{verdict(v)}</td></tr>) : <tr><td colSpan={3 + 2 * had.length}>The first day is written after a minute of live data.</td></tr>}</tbody></table></div>
  </div>);
}


// Streaming reliability by day (owner 2026-12-15: "every day a Fyers and Dhan chart to track the reliability of the streaming — whatever is
// connected"): lens-live writes one row a vendor a minute (live_feed_minutes); lens-api live/feedlog.py gives each market minute a state.
// The 30-day line = the share of recorded market minutes that streamed without trouble; the day view = every minute of each vendor + its
// delay, and the list of the stretches that were not fine. Colours: the feeds = --lf-f / --lf-d (validated, dataviz); states = the status set.
const LF_CSS = `
.app-shell.theme-dark .lfr{--lf-f:#0e93ad;--lf-d:#a259ff;--lf-u:#c2410c}.app-shell.theme-light .lfr{--lf-f:#0891b2;--lf-d:#7c3aed;--lf-u:#c2410c}
.lfr{--lf-f:#0891b2;--lf-d:#7c3aed;--lf-u:#c2410c}
.lfr .lfr-h{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.lfr .lfr-h h3{margin-right:auto}
.lfr .lfr-i{width:20px;height:20px;border-radius:50%;border:1px solid var(--b2);background:transparent;color:var(--t2);font-size:11px;cursor:pointer;padding:0}
.lfr .lfr-day{display:flex;align-items:center;gap:4px}.lfr .lfr-day select{height:30px;border-radius:6px;border:1px solid var(--b1);background:var(--s2);color:var(--t1);padding:0 8px}
.lfr .lfr-day button{height:30px;min-width:30px;border-radius:6px;border:1px solid var(--b1);background:var(--s2);color:var(--t1);cursor:pointer}
.lfr .lfr-day button:disabled{opacity:.4;cursor:default}
.lfr .lfr-leg{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--t2);align-items:center}
.lfr .lfr-leg i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.lfr .lfr-leg .ln{width:16px;height:2px;border-radius:1px;vertical-align:3px}
.lfr .lfr-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px}
.lfr .lfr-tile{border:1px solid var(--b1);border-left:3px solid var(--c);border-radius:8px;padding:10px 12px;display:grid;grid-template-columns:repeat(3,1fr);gap:6px 12px}
.lfr .lfr-tile h4{grid-column:1/-1;margin:0;font-size:13px;color:var(--t1)}
.lfr .lfr-tile span{font-size:10.5px;color:var(--t3);text-transform:uppercase;letter-spacing:.4px;display:block}.lfr .lfr-tile b{font-size:15px;color:var(--t1);font-feature-settings:"tnum"}
.lfr .lfr-chart{position:relative}.lfr svg{display:block;overflow:visible}
.lfr svg text{fill:var(--t3);font-size:10.5px;font-feature-settings:"tnum"}
.lfr .lfr-tip{position:absolute;pointer-events:none;background:var(--s2);border:1px solid var(--b2);border-radius:8px;padding:7px 10px;font-size:12px;color:var(--t1);
  box-shadow:0 4px 14px rgba(0,0,0,.18);white-space:nowrap;z-index:2;transform:translate(-50%,-100%)}
.lfr .lfr-tip div{display:flex;align-items:center;gap:6px}.lfr .lfr-tip i{width:8px;height:8px;border-radius:2px;display:inline-block}
.lfr .lfr-out{max-height:220px;overflow:auto}
.lfr .lfr-empty{font-size:12.5px;color:var(--t2)}
`;
const LF_V = { fyers: ["Fyers", "var(--lf-f)"], dhan: ["Dhan", "var(--lf-d)"], upstox: ["Upstox", "var(--lf-u)"] };
const LF_ST = { ok: ["Streaming", "var(--long)", "✓"], gaps: ["Gaps — some prices missing", "var(--mixed)", "!"], down: ["Down", "var(--short)", "✕"],
  none: ["No record — the live service was off", "var(--b2)", "–"] };
const hm = m => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const lfMs = v => v == null ? "—" : v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(1)} s`;
const dayTxt = d => d ? new Date(d + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short" }) : "—";

function useWidth() {
  const ref = useRef(null), [w, setW] = useState(800);
  useEffect(() => { if (!ref.current) return; const ro = new ResizeObserver(e => setW(Math.max(280, Math.floor(e[0].contentRect.width))));
    ro.observe(ref.current); return () => ro.disconnect(); }, []);
  return [ref, w];
}

// the last 30 days: one line a vendor, share of the recorded market minutes that streamed fine (click a day = open it)
function LfTrend({ trend, day, onPick }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null);
  const days = [...new Set(trend.map(r => r.day))].sort(), vs = Object.keys(LF_V).filter(v => trend.some(r => r.vendor === v));
  if (!days.length) return null;
  const H = 170, L = 40, R = 56, T = 10, B = 24, iw = W - L - R, ih = H - T - B;
  const lo = Math.min(90, Math.floor(Math.min(...trend.map(r => r.pct ?? 100)) / 10) * 10), x = i => L + (days.length === 1 ? iw / 2 : i * iw / (days.length - 1));
  const y = p => T + ih - (p - lo) / (100 - lo) * ih, at = (d, v) => trend.find(r => r.day === d && r.vendor === v);
  const ticks = [lo, (lo + 100) / 2, 100], step = Math.max(1, Math.ceil(days.length / Math.max(2, Math.floor(iw / 70))));
  const move = e => { const b = e.currentTarget.getBoundingClientRect(), px = e.clientX - b.left;
    const i = Math.max(0, Math.min(days.length - 1, Math.round(days.length === 1 ? 0 : (px - L) / iw * (days.length - 1)))); setHov(i); };
  return <div className="lfr-chart" ref={ref} id="lfr-trend">
    <svg width={W} height={H} role="img" aria-label="Streaming without trouble, share of market minutes, by day" onMouseMove={move} onMouseLeave={() => setHov(null)}
      onClick={() => hov != null && onPick(days[hov])} style={{ cursor: "pointer" }}>
      {ticks.map(t => <g key={t}><line x1={L} x2={L + iw} y1={y(t)} y2={y(t)} stroke="var(--b1)"/><text x={L - 6} y={y(t) + 3.5} textAnchor="end">{Math.round(t)}%</text></g>)}
      {days.map((d, i) => i % step === 0 || i === days.length - 1 ? <text key={d} x={x(i)} y={H - 6} textAnchor="middle">{d.slice(8)}/{d.slice(5, 7)}</text> : null)}
      {day && days.includes(day) && <line x1={x(days.indexOf(day))} x2={x(days.indexOf(day))} y1={T} y2={T + ih} stroke="var(--t3)" strokeDasharray="3 3"/>}
      {hov != null && <line x1={x(hov)} x2={x(hov)} y1={T} y2={T + ih} stroke="var(--b2)"/>}
      {vs.map(v => { const pts = days.map((d, i) => [i, at(d, v)]).filter(([, r]) => r && r.pct != null);
        const last = pts[pts.length - 1];
        // the names at the lines' ends, 12 px apart when the lines end together
        const ends = vs.map(k => [k, at(days[days.length - 1], k)]).filter(([, r]) => r && r.pct != null).map(([k, r]) => [k, y(r.pct)]).sort((a, b) => a[1] - b[1]);
        ends.forEach((e, i) => { if (i && e[1] - ends[i - 1][1] < 12) e[1] = ends[i - 1][1] + 12; });
        const ly = last && last[0] === days.length - 1 ? (ends.find(e => e[0] === v) || [0, y(last[1].pct)])[1] : last && y(last[1].pct);
        return <g key={v}>
          <polyline fill="none" stroke={LF_V[v][1]} strokeWidth="2" strokeLinejoin="round" points={pts.map(([i, r]) => `${x(i)},${y(r.pct)}`).join(" ")}/>
          {pts.map(([i, r]) => <circle key={i} cx={x(i)} cy={y(r.pct)} r={hov === i ? 5 : 4} fill={LF_V[v][1]} stroke="var(--s1)" strokeWidth="2"/>)}
          {last && <text x={x(last[0]) + 8} y={ly + 3.5}
            style={{ fill: "var(--t2)" }}>{LF_V[v][0]}</text>}</g>; })}
    </svg>
    {hov != null && <div className="lfr-tip" style={{ left: Math.min(W - 90, Math.max(90, x(hov))), top: T + 4 }}>
      <b>{dayTxt(days[hov])}</b>
      {vs.map(v => { const r = at(days[hov], v); return <div key={v}><i style={{ background: LF_V[v][1] }}/>{LF_V[v][0]}: {r ? `${r.pct ?? "—"}% fine · ${r.down} min down · ${r.gaps} min gaps · ${lfMs(r.delay)}` : "not connected"}</div>; })}
      <div style={{ color: "var(--t3)" }}>Click to open this day</div></div>}
  </div>;
}

// one day: a strip a vendor (every market minute in its state) + each vendor's delay that minute, one crosshair
function LfDay({ v: view }) {
  const [ref, W] = useWidth(), [hov, setHov] = useState(null);
  const vs = view.vendors, [m0, m1] = view.market || [0, 0];
  if (!vs.length) return null;
  const L = 48, R = 12, SH = 16, GAP = 6, DH = 110, T = 4, iw = W - L - R, span = Math.max(1, m1 + 1 - m0);
  const x = m => L + (m - m0) / span * iw, cw = Math.max(1, iw / span);
  const top = T + vs.length * (SH + GAP) + 10, H = top + DH + 22;
  const by = {}; vs.forEach(v => { by[v] = {}; (view.minutes[v] || []).forEach(r => { by[v][r[0]] = r; }); });
  const all = vs.flatMap(v => (view.minutes[v] || []).map(r => r[2]).filter(d => d != null)).sort((a, b) => a - b);
  const ymax = Math.max(500, all.length ? all[Math.min(all.length - 1, Math.floor(all.length * 0.98))] * 1.15 : 500);
  const y = d => top + DH - Math.min(d, ymax) / ymax * DH;
  const hours = []; for (let h = Math.ceil(m0 / 60) * 60; h <= m1; h += 60) hours.push(h);
  const hstep = Math.max(1, Math.ceil(hours.length / Math.max(2, Math.floor(iw / 56))));
  const runs = v => { const out = []; (view.minutes[v] || []).forEach(([m, st]) => { const l = out[out.length - 1];
    if (l && l.st === st && l.b === m) l.b = m + 1; else out.push({ st, a: m, b: m + 1 }); }); return out; };
  const lines = v => { const segs = []; let cur = []; (view.minutes[v] || []).forEach(r => { if (r[2] == null || (cur.length && r[0] !== cur[cur.length - 1][0] + 1)) { if (cur.length) segs.push(cur); cur = []; }
    if (r[2] != null) cur.push(r); }); if (cur.length) segs.push(cur); return segs; };
  const move = e => { const b = e.currentTarget.getBoundingClientRect(); const m = Math.floor(m0 + (e.clientX - b.left - L) / iw * span);
    setHov(m >= m0 && m <= m1 ? m : null); };
  return <div className="lfr-chart" ref={ref} id="lfr-daychart">
    <svg width={W} height={H} role="img" aria-label={`Each minute of ${view.day}: streaming state and delay`} onMouseMove={move} onMouseLeave={() => setHov(null)}>
      {vs.map((v, k) => <g key={v} id={`lfr-strip-${v}`}><text x={L - 6} y={T + k * (SH + GAP) + SH - 4} textAnchor="end" style={{ fill: "var(--t2)" }}>{LF_V[v][0]}</text>
        {runs(v).map((r, i) => <rect key={i} x={x(r.a)} y={T + k * (SH + GAP)} width={Math.max(1, x(r.b) - x(r.a) - (r.st === "ok" ? 0 : 0))} height={SH}
          rx="2" fill={LF_ST[r.st][1]} data-st={r.st}/>)}</g>)}
      {[0, ymax / 2, ymax].map(t => <g key={t}><line x1={L} x2={L + iw} y1={y(t)} y2={y(t)} stroke="var(--b1)"/><text x={L - 6} y={y(t) + 3.5} textAnchor="end">{lfMs(t)}</text></g>)}
      {hours.map((h, i) => i % hstep === 0 ? <text key={h} x={x(h)} y={H - 6} textAnchor="middle">{hm(h)}</text> : null)}
      {vs.map(v => lines(v).map((sg, i) => <polyline key={v + i} fill="none" stroke={LF_V[v][1]} strokeWidth="2" strokeLinejoin="round"
        points={sg.map(r => `${x(r[0]) + cw / 2},${y(r[2])}`).join(" ")}/>))}
      {hov != null && <line x1={x(hov) + cw / 2} x2={x(hov) + cw / 2} y1={T} y2={top + DH} stroke="var(--t3)" strokeDasharray="2 3"/>}
    </svg>
    {hov != null && <div className="lfr-tip" style={{ left: Math.min(W - 130, Math.max(130, x(hov))), top: T + 2 }}>
      <b>{hm(hov)}</b>
      {vs.map(v => { const r = by[v][hov]; const st = r ? r[1] : null;
        return <div key={v}><i style={{ background: LF_V[v][1] }}/>{LF_V[v][0]}: {st ? `${LF_ST[st][0].split(" — ")[0]} · delay ${lfMs(r[2])}${r[5] ? ` · ${r[5]} quiet` : ""}` : "not a market minute"}</div>; })}</div>}
  </div>;
}

export function FeedReliability({ api }) {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [day, setDay] = useState(null), [help, setHelp] = useState(false);
  const load = k => api("/api/admin/lens/live/minutes" + (k ? `?day=${k}` : "")).then(r => { setD(r); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(day); const h = setInterval(() => load(day), 60000); return () => clearInterval(h); }, [day]);   // (each minute: today's strip grows)
  const days = d ? d.days : [], i = d ? days.indexOf(d.day) : -1;
  const outs = !d ? [] : d.vendors.flatMap(v => { const o = []; (d.minutes[v] || []).forEach(([m, st]) => { if (st === "ok") return; const l = o[o.length - 1];
    if (l && l.st === st && l.b === m) l.b = m + 1; else o.push({ v, st, a: m, b: m + 1 }); }); return o; }).sort((a, b) => a.a - b.a);
  return <div className="fl-card lfr" id="lfr"><style>{LF_CSS}</style>
    <div className="lfr-h"><h3>Streaming reliability</h3>
      <button type="button" className="lfr-i" id="lfr-help" aria-label="How it is measured" onClick={() => setHelp(true)}>i</button>
      {days.length > 0 && <span className="lfr-day">
        <button type="button" id="lfr-prev" aria-label="Day before" disabled={i < 0 || i >= days.length - 1} onClick={() => setDay(days[i + 1])}>‹</button>
        <select id="lfr-day" value={d.day || ""} onChange={e => setDay(e.target.value)}>{days.map(k => <option key={k} value={k}>{dayTxt(k)}</option>)}</select>
        <button type="button" id="lfr-next" aria-label="Day after" disabled={i <= 0} onClick={() => setDay(days[i - 1])}>›</button></span>}</div>
    {err && <div className="fl-warn">{err}</div>}
    {!d ? !err && <div className="lfr-empty">Loading…</div>
      : !days.length ? <div className="lfr-empty" id="lfr-none">Nothing recorded yet. The live service records every minute of each connected feed from its next start
        (the evening update, or after the market closes) — the first chart appears after a few minutes of market data.</div>
      : <>
        <div className="lfr-leg">{Object.keys(LF_V).filter(v => d.trend.some(r => r.vendor === v)).map(v => <span key={v}><i className="ln" style={{ background: LF_V[v][1] }}/>{LF_V[v][0]}</span>)}
          <span style={{ color: "var(--t3)" }}>Share of market minutes that streamed without trouble · last 30 days · click a day to open it</span></div>
        <LfTrend trend={d.trend} day={d.day} onPick={setDay}/>
        {!d.vendors.length ? <div className="lfr-empty">{dayTxt(d.day)}: no feed had prices that day (a holiday, or the feeds were not connected).</div> : <>
          <div className="lfr-tiles" id="lfr-tiles">{d.vendors.map(v => { const s = d.summary[v];
            return <div key={v} className="lfr-tile" id={`lfr-t-${v}`} style={{ "--c": LF_V[v][1] }}><h4>{LF_V[v][0]} · {dayTxt(d.day)}</h4>
              <div><span>Streamed fine</span><b>{s.pct == null ? "—" : `${s.pct}%`}</b></div>
              <div><span>Down</span><b>{s.down} min</b></div>
              <div><span>Gaps</span><b>{s.gaps} min</b></div>
              <div><span>Delay (typical)</span><b>{lfMs(s.delay)}</b></div>
              <div><span>Delay (worst 1%)</span><b>{lfMs(s.worst)}</b></div>
              <div><span>Longest down · drops</span><b>{s.longest_down} min · {s.reconnects ?? "—"}</b></div></div>; })}</div>
          <div className="lfr-leg">{Object.entries(LF_ST).map(([k, [t, c, ic]]) => <span key={k}><i style={{ background: c }}/>{ic} {t}</span>)}
            <span><i className="ln" style={{ background: "var(--t2)" }}/>Lines: each feed's delay that minute</span></div>
          <LfDay v={d}/>
          <details id="lfr-outs"><summary className="lfr-empty">Times not fine that day ({outs.length})</summary>
            <div className="lfr-out"><table className="ln-t"><thead><tr><th>Feed</th><th>From</th><th>To</th><th>Minutes</th><th>What</th></tr></thead><tbody>
              {outs.length ? outs.map((o, k) => <tr key={k}><td>{LF_V[o.v][0]}</td><td>{hm(o.a)}</td><td>{hm(o.b - 1)}</td><td>{o.b - o.a}</td><td>{LF_ST[o.st][2]} {LF_ST[o.st][0]}</td></tr>)
                : <tr><td colSpan={5}>Every market minute streamed fine.</td></tr>}</tbody></table></div></details>
        </>}
      </>}
    {help && <Modal id="lfr-help-pop" title="How streaming reliability is measured" onClose={() => setHelp(false)}>
      <p>Every minute the live service writes down, for each connected feed: how long it was connected, how many prices came in, how late they
        came (the typical delay and the worst 1%), and how many instruments went quiet for 3 seconds or more while another feed still had prices
        for them.</p>
      <p><b>Streaming</b>: connected the whole minute, prices came in, nothing missing. <b>Gaps</b>: connected, but more than 15% of the subscribed
        instruments were quiet while another feed had their prices (a few quiet ones are normal — thin options; a healthy minute has 1 – 5%). <b>Down</b>: not connected for more than a fifth of the minute, or no price
        at all. <b>No record</b>: the live service itself was not running (a restart or an update) — left out of the percentage.</p>
      <p>Market minutes: every minute any feed had prices, plus the NSE session (09:15 – 15:29) on weekdays — so a holiday never counts, and a
        feed that stays down through the session does. A feed is shown for a day only if it was connected at some point that day. Kept for 90 days.</p>
    </Modal>}
  </div>;
}
