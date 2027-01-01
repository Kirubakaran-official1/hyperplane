// The Queue app (owner 2027-01-01: "if something is already running and I add another one, ask: cancel or add to the queue … a sub-app to monitor
// the whole queue — how things are now, what is completed, a link to each result page … with the best user interface, not an old-school one").
// Server: main.py /api/queue*, app/jobqueue.py. One search runs at a time; the next one starts by itself.
//   startJob(path, json)  every start of a search goes through it: nothing running → starts; else the pop-up asks (Cancel / Add to queue)
//   <QueueHost/>          the pop-up and the "Added to the queue" note, once in the app shell · <QueueBadge/> the numbers in the side menu
import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./ui.jsx";
import { go } from "./app.jsx";

const P = { fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, viewBox: "0 0 24 24" };
const Svg = ({ d, s = 16 }) => <svg width={s} height={s} {...P}>{d}</svg>;
const I = {
  pause: <><path d="M9 5v14M15 5v14"/></>, stop: <rect x="6" y="6" width="12" height="12" rx="2"/>, open: <><path d="M7 17 17 7"/><path d="M8 7h9v9"/></>,
  up: <path d="m6 15 6-6 6 6"/>, down: <path d="m6 9 6 6 6-6"/>, x: <path d="M18 6 6 18M6 6l12 12"/>, check: <path d="m5 12 5 5L20 7"/>, minus: <path d="M6 12h12"/>,
  first: <><path d="M5 4h14"/><path d="M12 20V9"/><path d="m7 13 5-5 5 5"/></>, play: <path d="M7 5v14l11-7z"/>, search: <><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></>,
  grip: <><path d="M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01" strokeWidth="3"/></>, clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  list: <><path d="M4 6h10M4 12h10M4 18h7"/><path d="M17 11v8l5-4z"/></>,
};
const num = v => Number(v || 0).toLocaleString("en-IN");
const span = s => s == null ? null : s < 60 ? `${Math.max(1, Math.round(s))} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.round(s % 3600 / 60)} min`;
const clock = ms => new Date(ms).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
const run = (s) => { const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = Math.floor(s % 60); return `${h ? `${h}:` : ""}${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}`; };
const size = b => !b ? "" : b >= 1e7 ? `${+(b / 1e7).toFixed(1)} Cr settings` : b >= 1e5 ? `${+(b / 1e5).toFixed(1)} lakh settings` : `${num(b)} settings`;
const pageOf = x => x.quant_id ? `/quants/${x.quant_id}/optimise?job=${x.id}` : null;
const changed = () => window.dispatchEvent(new Event("lens-queue"));

// a link that opens in a new tab with Ctrl / middle click, like every link
const Link = ({ to, className, children, ...p }) => <a href={to} className={className} {...p} onClick={e => { if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return; e.preventDefault(); go(to); }}>{children}</a>;

function Ring({ p, s = 92, w = 8, idle }) {
  const r = (s - w) / 2, c = 2 * Math.PI * r, v = Math.max(0, Math.min(1, p || 0));
  return <span className={`q-ring${idle ? " idle" : ""}`} style={{ width: s, height: s }} role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(v * 100)}>
    <svg width={s} height={s} aria-hidden="true"><circle cx={s / 2} cy={s / 2} r={r} strokeWidth={w} className="t"/>
      <circle cx={s / 2} cy={s / 2} r={r} strokeWidth={w} className="v" strokeDasharray={c} strokeDashoffset={c * (1 - v)} transform={`rotate(-90 ${s / 2} ${s / 2})`}/></svg>
    <b style={{ fontSize: s * 0.24 }}>{Math.round(v * 100)}<i>%</i></b></span>;
}

// ── asking, and the note afterwards ──
let host = null;
export async function startJob(path, json) {
  try { return await api(path, { method: "POST", json }); } catch (e) {
    if (e.status !== 409 || !e.data || e.data.code !== "queue" || !host) throw e;
    if (!await host.ask(e.data)) return null;                      // (Cancel: nothing was started or stored)
    const r = await api(`${path}?queue=1`, { method: "POST", json });     // (finished meanwhile → it starts at once: queued = 0)
    changed();
    if (r.queued) host.note(r.queued);
    return r;
  }
}
export function QueueHost({ can }) {
  const [q, setQ] = useState(null), [n, setN] = useState(0), t = useRef(null), ok = useRef(null);
  useEffect(() => {
    host = { ask: d => new Promise(done => setQ({ ...d, done })), note: place => { setN(place); clearTimeout(t.current); t.current = setTimeout(() => setN(0), 8000); } };
    return () => { host = null; clearTimeout(t.current); };
  }, []);
  const end = v => { if (q) q.done(v); setQ(null); };
  useEffect(() => {
    if (!q) return;
    if (ok.current) ok.current.focus();
    const k = e => e.key === "Escape" && end(false);
    document.addEventListener("keydown", k); return () => document.removeEventListener("keydown", k);
  }, [q]);
  const x = q && q.now;
  return (<>
    {q && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && end(false)}>
      <div className="modal q-ask" role="dialog" aria-modal="true" aria-label="Add to the queue?" id="q-ask">
        <div className="modal-b">
          <div className="q-ask-ic"><Svg d={I.list} s={24}/></div>
          <h3>Something is already running</h3>
          <p>Only one runs at a time. Add this one to the queue and it starts by itself{q.waiting ? <> after the {q.waiting === 1 ? "one" : q.waiting} already waiting</> : " as soon as the other one ends"}.</p>
          <div className="q-ask-now"><Ring p={x.progress} s={46} w={5}/>
            <span><small>{x.status === "running" ? "Running now" : "Starting next"} · {x.kind}</small><b>{x.name}</b>
              <small>{x.left != null ? `about ${span(x.left)} left` : x.status === "running" ? "time left not known yet" : "waiting to start"}</small></span></div>
        </div>
        <div className="modal-f"><button type="button" className="ghost" id="q-ask-no" onClick={() => end(false)}>Cancel</button>
          <button type="button" className="primary" id="q-ask-yes" ref={ok} onClick={() => end(true)}>Add to queue · number {q.place}</button></div>
      </div></div>}
    {n > 0 && <div className="q-note" id="q-note" role="status"><i><Svg d={I.check} s={14}/></i><span>Added to the queue — <b>number {n}</b></span>
      {can && <button type="button" id="q-note-open" onClick={() => { setN(0); go("/queue"); }}>Open queue</button>}
      <button type="button" className="x" aria-label="Close" onClick={() => setN(0)}><Svg d={I.x} s={14}/></button></div>}
  </>);
}

// the side menu: how many run + wait, with a small live dot
export function QueueBadge() {
  const [c, setC] = useState(null);
  useEffect(() => {
    let live = true;
    const load = () => { if (!document.hidden) api("/api/queue/count").then(x => live && setC(x)).catch(() => {}); };
    load();
    const t = setInterval(load, 10000), set = e => setC(e.detail);          // (the open Queue page knows it first)
    window.addEventListener("lens-queue-n", set);
    window.addEventListener("lens-queue", load); document.addEventListener("visibilitychange", load);
    return () => { live = false; clearInterval(t); window.removeEventListener("lens-queue-n", set); window.removeEventListener("lens-queue", load); document.removeEventListener("visibilitychange", load); };
  }, []);
  const n = c ? c.running + c.waiting : 0;
  return n ? <em className={`q-badge${c.running ? " live" : ""}`} id="q-badge" title={`${c.running} running · ${c.waiting} waiting`}>{n}</em> : null;
}

// ── the page ──
const SHOW = [["all", "All results"], ["better", "Found something"], ["none", "Nothing better"], ["stopped", "Stopped"]];
const dayOf = s => { const d = new Date(s), t = new Date(), y = new Date(Date.now() - 864e5); return d.toDateString() === t.toDateString() ? "Today" : d.toDateString() === y.toDateString() ? "Yesterday"
  : d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: d.getFullYear() === t.getFullYear() ? undefined : "numeric" }); };

export function QueuePage() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [got, setGot] = useState(0), [now, setNow] = useState(Date.now()), [stop, setStop] = useState(null), [busy, setBusy] = useState(0);
  const [hold, setHold] = useState(null);                          // the order while a row is dragged
  const lock = useRef(0);
  const put = x => { setD(x); setGot(Date.now()); setErr(""); window.dispatchEvent(new CustomEvent("lens-queue-n", { detail: { running: x.running.length, waiting: x.waiting.length } })); };
  const load = useCallback(() => { if (document.hidden || lock.current) return; const at = lock.current; return api("/api/queue").then(x => at === lock.current && put(x)).catch(e => setErr(e.message)); }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 2500), c = setInterval(() => setNow(Date.now()), 1000);
    window.addEventListener("lens-queue", load); document.addEventListener("visibilitychange", load);
    return () => { clearInterval(t); clearInterval(c); window.removeEventListener("lens-queue", load); document.removeEventListener("visibilitychange", load); };
  }, [load]);
  const act = async (x, action) => {
    setBusy(x.id);
    try { const r = action === "resume" ? await startJob(`/api/bt/runs/${x.id}`, { action }) : await api(`/api/bt/runs/${x.id}`, { method: "POST", json: { action } }); if (r) { await load(); changed(); } }
    catch (e) { setErr(e.message); } finally { setBusy(0); }
  };
  const order = async ids => {
    lock.current++;
    setD(v => v && ({ ...v, waiting: ids.map(i => v.waiting.find(x => x.id === i)).filter(Boolean) }));
    try { const x = await api("/api/queue/order", { method: "POST", json: { ids } }); put(x); } catch (e) { setErr(e.message); } finally { lock.current = 0; load(); }
  };
  if (!d) return <div className="q-page" id="queue">{err ? <div className="err-box">{err}</div> : <div className="q-skel" aria-label="Loading"/>}</div>;
  const since = Math.max(0, (now - got) / 1000), wait = hold ? hold.map(i => d.waiting.find(x => x.id === i)).filter(Boolean) : d.waiting, x = d.running[0];
  const after = s => s == null ? null : Math.max(0, s - since);
  return (<div className="q-page" id="queue">
    {err && <div className="err-box" id="q-err">{err}</div>}
    <section className={`q-now${x ? "" : " empty"}`} id="q-now">
      {x ? <>
        <Ring p={x.progress} s={112} w={9}/>
        <div className="q-now-m">
          <div className="q-eyebrow"><i/>Running now</div>
          <h3 title={x.name}>{x.name}</h3>
          <div className="q-tags"><span className="k">{x.kind}</span>{x.idx && <span>{x.idx}</span>}{x.budget > 0 && <span>{size(x.budget)}</span>}<span>O{x.id}</span></div>
          <p className="q-msg" id="q-msg" aria-live="off">{x.message || "Getting the market data ready…"}</p>
        </div>
        <dl className="q-times"><div><dt>Running for</dt><dd>{run((x.secs || 0) + since)}</dd></div>
          <div><dt>About left</dt><dd>{x.left == null ? "—" : span(after(x.left))}</dd></div>
          <div><dt>Ends about</dt><dd>{x.left == null ? "—" : clock(now + after(x.left) * 1000)}</dd></div></dl>
        <div className="q-acts">{pageOf(x) && <Link to={pageOf(x)} className="q-btn main" id="q-open">Open</Link>}
          {x.can_pause && <button type="button" className="q-btn" id="q-pause" disabled={busy === x.id} title="It saves its place; the next one starts" onClick={() => act(x, "pause")}><Svg d={I.pause}/>Pause</button>}
          <button type="button" className="q-btn" id="q-stop" disabled={busy === x.id} onClick={() => setStop(x)}><Svg d={I.stop}/>Stop</button></div>
      </> : <>
        <span className="q-rest"><Svg d={I.list} s={28}/></span>
        <div className="q-now-m"><h3>{d.waiting.length ? "The next one starts in a moment" : "Nothing is running"}</h3>
          <p className="q-msg">{d.waiting.length ? (d.waiting[0].message || "Lens is getting it ready.") : "Start an optimization or a mutation from any quant. Start another one while it runs, and it waits here for its turn."}</p></div>
        {!d.waiting.length && <div className="q-acts"><Link to="/quants" className="q-btn main">Open Quants</Link></div>}
      </>}
    </section>

    <div className="q-cols">
      <div className="q-side">
        <section className="q-card" id="q-wait">
          <header><h4>Up next</h4><em>{d.waiting.length}</em>{d.ends != null && d.waiting.length > 0 && <small>all done about {clock(now + after(d.ends) * 1000)}</small>}</header>
          {!d.waiting.length ? <p className="q-none">No one is waiting. The queue takes up to {d.max}.</p>
            : <WaitList rows={wait} busy={busy} now={now} after={after} setHold={setHold} order={order} remove={r => act(r, "cancel")}/>}
        </section>
        {d.paused.length > 0 && <section className="q-card" id="q-paused"><header><h4>Paused</h4><em>{d.paused.length}</em></header>
          <ul className="q-list">{d.paused.map(r => <li key={r.id} className="q-row" data-paused={r.id}><span className="q-no p"><Svg d={I.pause} s={13}/></span>
            <div className="q-t">{pageOf(r) ? <Link to={pageOf(r)}>{r.name}</Link> : <b>{r.name}</b>}<small>{r.kind} · {Math.round((r.progress || 0) * 100)}% done</small></div>
            <button type="button" className="q-btn sm" data-resume={r.id} disabled={busy === r.id} onClick={() => act(r, "resume")}><Svg d={I.play} s={13}/>Resume</button></li>)}</ul></section>}
      </div>
      <Done last={d.last}/>
    </div>
    {stop && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setStop(null)}>
      <div className="modal q-ask" role="dialog" aria-modal="true" aria-label={`Stop O${stop.id}?`} id="q-stop-pop"><div className="modal-b">
        <div className="q-ask-ic bad"><Svg d={I.stop} s={22}/></div><h3>Stop this one?</h3>
        <p><b>{stop.name}</b> ends here without a result{d.waiting.length ? ", and the next in the queue starts" : ""}. {stop.can_pause ? "To carry on later, use Pause instead." : "It can't carry on later from where it was."}</p></div>
        <div className="modal-f"><button type="button" className="ghost" onClick={() => setStop(null)}>Keep it running</button>
          <button type="button" className="primary" id="q-stop-ok" onClick={() => { const r = stop; setStop(null); act(r, "cancel"); }}>Stop it</button></div></div></div>}
  </div>);
}

// the waiting ones: dragged by the handle (mouse or finger), or moved with the arrows
function WaitList({ rows, busy, now, after, setHold, order, remove }) {
  const ul = useRef(null), ids = rows.map(r => r.id), [drag, setDrag] = useState(null);
  const move = (i, to) => { const a = [...ids]; a.splice(to, 0, a.splice(i, 1)[0]); return a; };
  const down = (e, id) => {
    if (e.button) return;
    e.preventDefault();
    const start = ids.join(); let cur = [...ids];
    setDrag(id);
    const on = ev => {
      const li = [...ul.current.children], y = ev.clientY;
      let to = li.findIndex(n => { const b = n.getBoundingClientRect(); return y < b.top + b.height / 2; });
      if (to < 0) to = li.length;
      const i = cur.indexOf(id);
      if (to > i) to -= 1;
      if (i >= 0 && to !== i) { cur = [...cur]; cur.splice(to, 0, cur.splice(i, 1)[0]); setHold(cur); }
    };
    const end = ev => { window.removeEventListener("pointermove", on); window.removeEventListener("pointerup", end); window.removeEventListener("pointercancel", end);
      setDrag(null); if (ev.type === "pointerup" && cur.join() !== start) order(cur); setHold(null); };
    window.addEventListener("pointermove", on); window.addEventListener("pointerup", end); window.addEventListener("pointercancel", end);
  };
  return <ol className={`q-list${drag ? " dragging" : ""}`} id="q-order" ref={ul}>{rows.map((r, i) => <li key={r.id} className={`q-row${drag === r.id ? " held" : ""}`} data-wait={r.id}>
    <span className="q-grip" onPointerDown={e => down(e, r.id)} title="Drag to change the order" aria-hidden="true"><Svg d={I.grip}/></span>
    <span className="q-no">{i + 1}</span>
    <div className="q-t">{pageOf(r) ? <Link to={pageOf(r)}>{r.name}</Link> : <b>{r.name}</b>}
      <small>{r.kind}{r.budget > 0 ? ` · ${size(r.budget)}` : ""}</small>
      <small className="when"><Svg d={I.clock} s={12}/>{r.starts != null && !drag ? `starts about ${clock(now + after(r.starts) * 1000)}` : "starts after the one before it"}{r.takes ? ` · takes about ${span(r.takes)}` : ""}</small></div>
    <span className="q-mv">{i > 1 && <button type="button" title="Run next" aria-label={`Run ${r.name} next`} data-first={r.id} onClick={() => order(move(i, 0))}><Svg d={I.first}/></button>}
      <button type="button" title="Earlier" aria-label={`Move ${r.name} earlier`} data-up={r.id} disabled={!i} onClick={() => order(move(i, i - 1))}><Svg d={I.up}/></button>
      <button type="button" title="Later" aria-label={`Move ${r.name} later`} data-down={r.id} disabled={i === rows.length - 1} onClick={() => order(move(i, i + 1))}><Svg d={I.down}/></button>
      <button type="button" title="Remove from the queue" aria-label={`Remove ${r.name} from the queue`} data-remove={r.id} disabled={busy === r.id} onClick={() => remove(r)}><Svg d={I.x}/></button></span></li>)}</ol>;
}

// what a finished one found: its best setting against the quant as it is
const pct = (a, b) => a == null || b == null || !a ? null : Math.round((b - a) / Math.abs(a) * 100);
function Found({ x }) {
  const b = x.brief || {};
  if (x.status !== "done") return <span className="q-say">{x.status === "failed" ? "Failed" : x.message || "Stopped"}</span>;
  if (b.what === "quant") return <span className="q-say good">Made a new quant · Q{b.quant}</span>;
  if (b.what === "none") return <span className="q-say">Nothing better than your quant</span>;
  if (!b.new) return <span className="q-say">{x.message}</span>;
  const p = pct(b.now[0], b.new[0]), f = pct(b.now[1], b.new[1]), k = b.new[2] != null && b.now[2] != null ? b.new[2] - b.now[2] : null;
  const V = ({ l, v, good, t }) => <span className={`q-v${good == null ? "" : good ? " up" : " down"}`}><small>{l}</small><b>{t || v}</b></span>;
  return <span className="q-vs" title="The best setting against your quant as it is, over the whole period, after the search's slippage">
    {p != null && <V l="Profit" t={`${p > 0 ? "+" : ""}${p}%`} good={p === 0 ? null : p > 0}/>}
    {f != null && <V l="Worst fall" t={f === 0 ? "same" : `${Math.abs(f)}% ${f < 0 ? "smaller" : "deeper"}`} good={f === 0 ? null : f < 0}/>}
    {k != null && <V l="Kelly" t={`${b.now[2].toFixed(2)} → ${b.new[2].toFixed(2)}`} good={Math.abs(k) < 0.005 ? null : k > 0}/>}</span>;
}
function Done({ last }) {
  const [show, setShow] = useState("all"), [text, setText] = useState(""), [q, setQ] = useState(""), [r, setR] = useState(null), [err, setErr] = useState(""), [more, setMore] = useState(false), ask = useRef(0);
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const url = before => `/api/queue/done?show=${show}&q=${encodeURIComponent(q)}${before ? `&before=${before}` : ""}`;
  useEffect(() => {
    const n = ++ask.current; let t;
    const get = () => api(url()).then(x => { if (n !== ask.current) return; setR(x); setErr(""); if (x.filling) t = setTimeout(get, 400); }).catch(e => n === ask.current && setErr(e.message));
    get();
    return () => clearTimeout(t);
  }, [last, show, q]);
  const next = async () => { const n = ask.current; setMore(true);
    try { const x = await api(url(r.rows[r.rows.length - 1].at)); if (n === ask.current) setR(v => ({ ...x, rows: [...v.rows, ...x.rows] })); } catch (e) { setErr(e.message); } finally { setMore(false); } };
  let day = "";
  return <section className="q-card" id="q-done">
    <header><h4>Completed</h4>{r && <em>{r.counts.all}</em>}
      <label className="q-find"><Svg d={I.search} s={14}/><input id="q-find" value={text} placeholder="Name, O or Q number" aria-label="Find a completed one" onChange={e => setText(e.target.value)}/></label></header>
    <div className="q-pills" role="tablist">{SHOW.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={show === k} className={show === k ? "on" : ""} data-show={k} onClick={() => setShow(k)}>{l}{r && !r.filling && <i>{r.counts[k]}</i>}</button>)}</div>
    {err && <div className="err">{err}</div>}
    {!r ? <div className="q-skel sm" aria-label="Loading"/> : !r.rows.length ? <p className="q-none">{q ? `Nothing found for “${q}”.` : r.filling ? "Reading your earlier results…" : "Nothing here yet."}</p> : <ul className="q-list done">{r.rows.map(x => {
      const dd = dayOf(x.ended_at || x.created_at), head = dd !== day; day = dd;
      const ok = x.status === "done", good = ok && x.brief && ["better", "found", "quant"].includes(x.brief.what), to = pageOf(x);
      const Body = <><span className={`q-ic ${good ? "good" : ok || x.status === "cancelled" ? "mid" : "bad"}`}><Svg d={good ? I.check : ok ? I.minus : I.x} s={14}/></span>
        <div className="q-t"><b>{x.name}</b><small>{x.kind} · O{x.id} · {clock(new Date(x.ended_at || x.created_at))}{x.ms ? ` · took ${span(x.ms / 1000)}` : ""}</small></div>
        <Found x={x}/>{to && <span className="q-go">{ok ? "Result" : "Open"}<Svg d={I.open} s={14}/></span>}</>;
      return <React.Fragment key={x.id}>{head && <li className="q-day">{dd}</li>}<li data-done={x.id}>{to ? <Link to={to} className="q-row">{Body}</Link> : <div className="q-row">{Body}</div>}</li></React.Fragment>; })}</ul>}
    {r && r.more && <button type="button" className="q-more" id="q-more" disabled={more} onClick={next}>{more ? "Loading…" : "Show more"}</button>}
  </section>;
}

export const QUEUE_CSS = `
.q-page{display:flex;flex-direction:column;gap:12px}
.q-now{position:relative;display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;align-items:center;gap:22px;padding:22px 24px;border-radius:18px;background:var(--s1);border:1px solid var(--b1);overflow:hidden;box-shadow:0 1px 2px rgba(15,27,45,.04),0 12px 32px -20px rgba(15,27,45,.25)}
.q-now:not(.empty)::before{content:"";position:absolute;inset:0;background:radial-gradient(520px 220px at 0 0,var(--adim),transparent 70%),radial-gradient(420px 200px at 100% 100%,var(--retd),transparent 70%);pointer-events:none}
.q-now>*{position:relative}.q-now.empty{grid-template-columns:auto minmax(0,1fr) auto}
.q-now-m{min-width:0}.q-now-m h3{margin:3px 0 8px;font:650 19px/25px var(--sans);color:var(--t1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.q-now.empty h3{margin-top:0;margin-bottom:4px;white-space:normal}
.q-eyebrow{display:flex;align-items:center;gap:7px;font:600 12px var(--sans);color:var(--acc)}.q-eyebrow i{width:8px;height:8px;border-radius:50%;background:var(--acc);animation:q-pulse 1.8s ease-out infinite}
@keyframes q-pulse{0%{box-shadow:0 0 0 0 var(--accb)}80%,100%{box-shadow:0 0 0 9px transparent}}
.q-tags{display:flex;flex-wrap:wrap;gap:6px}.q-tags span{padding:3px 9px;border-radius:999px;background:var(--s2);color:var(--t2);font:500 12px/17px var(--sans)}.q-tags .k{background:var(--adim);color:var(--acc);font-weight:600}
.q-msg{margin:10px 0 0;font:400 13px/19px var(--sans);color:var(--t2);font-variant-numeric:tabular-nums;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.q-now.empty .q-msg{margin:0;max-width:640px}
.q-ring{position:relative;display:grid;place-items:center;flex:none}.q-ring svg{position:absolute;inset:0}.q-ring circle{fill:none}.q-ring .t{stroke:var(--s3)}.q-ring .v{stroke:var(--acc);stroke-linecap:round;transition:stroke-dashoffset .8s ease}
.q-ring b{font-family:var(--sans);font-weight:700;color:var(--t1);font-variant-numeric:tabular-nums}.q-ring b i{font-style:normal;font-size:.6em;font-weight:600;color:var(--t3);margin-left:1px}
.q-times{display:flex;gap:26px;margin:0}.q-times dt{font:500 12px var(--sans);color:var(--t3)}.q-times dd{margin:3px 0 0;font:650 18px var(--sans);color:var(--t1);font-variant-numeric:tabular-nums;white-space:nowrap}
.q-acts{display:flex;gap:8px;flex-wrap:wrap}
.q-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:36px;padding:0 14px;border:1px solid var(--b2);border-radius:10px;background:var(--s1);color:var(--t1);font:600 13px var(--sans);cursor:pointer;text-decoration:none;white-space:nowrap;transition:background .15s,border-color .15s}
.q-btn:hover{background:var(--s2);border-color:var(--t3)}.q-btn:disabled{opacity:.5;cursor:default}.q-btn.main{background:var(--ds-action-bg,var(--acc));border-color:transparent;color:#fff}:root[data-theme="dark"] .q-btn.main{color:var(--on-acc)}.q-btn.main:hover{filter:brightness(1.08)}.q-btn.sm{height:30px;padding:0 11px;font-size:12px;border-radius:8px}
.q-rest{display:grid;place-items:center;width:64px;height:64px;border-radius:18px;background:var(--adim);color:var(--acc)}
.q-cols{display:grid;grid-template-columns:minmax(330px,5fr) minmax(0,8fr);gap:12px;align-items:start}.q-side{display:flex;flex-direction:column;gap:12px;min-width:0}@media (min-width:901px){.q-side{position:sticky;top:72px;max-height:calc(100vh - 84px);overflow-y:auto;scrollbar-width:thin}}
.q-card{background:var(--s1);border:1px solid var(--b1);border-radius:16px;padding:16px;min-width:0}
.q-card>header{display:flex;align-items:center;gap:8px;min-height:32px;margin-bottom:8px}.q-card h4{margin:0;font:650 15px var(--sans);color:var(--t1)}.q-card header em{font:600 12px/20px var(--sans);font-style:normal;padding:0 8px;border-radius:999px;background:var(--s2);color:var(--t2);font-variant-numeric:tabular-nums}
.q-card header small{margin-left:auto;font:500 12px var(--sans);color:var(--t3);text-align:right}
.q-none{margin:6px 2px 4px;font:400 13px/20px var(--sans);color:var(--t3)}
.q-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}.q-list.done{gap:2px}
.q-row{display:flex;align-items:center;gap:10px;padding:10px;border-radius:12px;background:var(--s2);min-width:0;transition:box-shadow .15s,background .15s}
.q-row.held{background:var(--s1);box-shadow:0 0 0 2px var(--acc),0 14px 30px -12px rgba(15,27,45,.45);position:relative;z-index:2}.q-list.dragging{user-select:none}
.q-grip{display:grid;place-items:center;width:20px;align-self:stretch;margin:-10px 0 -10px -6px;color:var(--t3);cursor:grab;touch-action:none}.q-list.dragging .q-grip{cursor:grabbing}
.q-no{flex:none;display:grid;place-items:center;width:28px;height:28px;border-radius:9px;background:var(--adim);color:var(--acc);font:700 13px var(--sans);font-variant-numeric:tabular-nums}.q-no.p{background:var(--mixedd);color:var(--mixed)}
.q-t{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}.q-t a,.q-t b{font:600 13.5px/19px var(--sans);color:var(--t1);text-decoration:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.q-t a:hover{color:var(--acc)}
.q-t small{font:400 12px/17px var(--sans);color:var(--t3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.q-t .when{display:flex;align-items:flex-start;gap:5px;color:var(--t2);white-space:normal}.q-t .when svg{margin-top:2.5px}.q-t .when svg{flex:none}
.q-mv{display:flex;flex:none}.q-mv button{display:grid;place-items:center;width:28px;height:30px;padding:0;border:0;border-radius:8px;background:none;color:var(--t3);cursor:pointer}.q-mv button:hover:not(:disabled){background:var(--s3);color:var(--t1)}.q-mv button:disabled{opacity:.3;cursor:default}
.q-find{margin-left:auto;display:flex;align-items:center;gap:7px;width:min(230px,50%);height:32px;padding:0 10px;border-radius:10px;background:var(--s2);color:var(--t3)}.q-find:focus-within{box-shadow:0 0 0 2px var(--accb)}.q-find input{flex:1;min-width:0;border:0;padding:0;background:none;outline:0;color:var(--t1);font:400 13px var(--sans);height:auto;box-shadow:none}
.q-pills{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;margin-bottom:6px}.q-pills button{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 12px;border:0;border-radius:999px;background:none;color:var(--t2);font:600 12.5px var(--sans);cursor:pointer;white-space:nowrap}.q-pills button:hover{background:var(--s2)}.q-pills button.on{background:var(--adim);color:var(--acc)}.q-pills i{font-style:normal;font-weight:500;opacity:.75;font-variant-numeric:tabular-nums}
.q-day{padding:12px 10px 4px;font:600 12px var(--sans);color:var(--t3)}
.q-list.done .q-row{background:none;text-decoration:none;color:inherit;gap:12px}.q-list.done a.q-row:hover{background:var(--s2)}
.q-row:focus-visible,.q-btn:focus-visible,.q-mv button:focus-visible,.q-pills button:focus-visible,.q-t a:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.q-ic{flex:none;display:grid;place-items:center;width:30px;height:30px;border-radius:10px;background:var(--s2);color:var(--t3)}.q-ic.good{background:var(--longd);color:var(--long)}.q-ic.bad{background:var(--shortd);color:var(--short)}
.q-vs{display:grid;grid-template-columns:60px 88px 92px;gap:14px;flex:none}.q-v{display:flex;flex-direction:column;text-align:right}.q-v small{font:400 11.5px/16px var(--sans);color:var(--t3)}.q-v b{font:600 13px/18px var(--sans);color:var(--t1);font-variant-numeric:tabular-nums;white-space:nowrap}.q-v.up b{color:var(--long)}.q-v.down b{color:var(--short)}
.q-say{flex:none;max-width:260px;font:500 12.5px/17px var(--sans);color:var(--t3);text-align:right}.q-say.good{color:var(--long)}
.q-go{flex:none;min-width:58px;justify-content:flex-end;display:inline-flex;align-items:center;gap:3px;font:600 12.5px var(--sans);color:var(--acc)}
.q-more{display:block;width:100%;height:36px;margin-top:8px;border:0;border-radius:10px;background:var(--s2);color:var(--t2);font:600 13px var(--sans);cursor:pointer}.q-more:hover{background:var(--s3)}
.q-skel{height:156px;border-radius:18px;background:linear-gradient(90deg,var(--s2),var(--s3),var(--s2));background-size:200% 100%;animation:q-sk 1.4s linear infinite}.q-skel.sm{height:120px;border-radius:12px}@keyframes q-sk{to{background-position:-200% 0}}
.q-ask{max-width:420px;border-radius:18px;animation:q-in .18s ease-out}.q-ask .modal-b{align-items:center;text-align:center;padding:24px 24px 18px;gap:8px}.q-ask h3{margin:4px 0 0;font:650 18px var(--sans);color:var(--t1)}.q-ask p{margin:0;font:400 13.5px/20px var(--sans);color:var(--t2)}.q-ask .modal-f{justify-content:stretch}.q-ask .modal-f button{flex:1;white-space:nowrap}.q-ask .modal-f .primary{flex:1.5}
.q-ask-ic{display:grid;place-items:center;width:52px;height:52px;border-radius:16px;background:var(--adim);color:var(--acc)}.q-ask-ic.bad{background:var(--shortd);color:var(--short)}
.q-ask-now{display:flex;align-items:center;gap:12px;width:100%;margin-top:8px;padding:12px;border-radius:14px;background:var(--s2);text-align:left}.q-ask-now>span:last-child{min-width:0;display:flex;flex-direction:column}.q-ask-now b{font-family:var(--sans)}.q-ask-now span>b{font:600 13.5px/19px var(--sans);color:var(--t1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.q-ask-now small{font:400 12px/17px var(--sans);color:var(--t3)}
@keyframes q-in{from{opacity:0;transform:translateY(8px) scale(.98)}}
.q-note{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:70;display:flex;align-items:center;gap:10px;max-width:calc(100vw - 24px);padding:10px 10px 10px 14px;border-radius:14px;background:#15202f;color:#fff;font:500 13.5px var(--sans);box-shadow:0 18px 44px -12px rgba(0,0,0,.5);animation:q-up .22s ease-out}:root[data-theme="dark"] .q-note{background:#22324a}
.q-note i{display:grid;place-items:center;width:22px;height:22px;border-radius:50%;background:#0fae7c;color:#fff;flex:none}.q-note button{height:30px;padding:0 12px;border:0;border-radius:9px;background:rgba(255,255,255,.14);color:#fff;font:600 12.5px var(--sans);cursor:pointer;white-space:nowrap}.q-note button:hover{background:rgba(255,255,255,.24)}.q-note .x{display:grid;place-items:center;width:30px;padding:0;background:none}
@keyframes q-up{from{opacity:0;transform:translate(-50%,14px)}}
.q-badge{margin-left:auto;flex:none;min-width:20px;height:20px;padding:0 6px;border-radius:999px;background:rgba(255,255,255,.14);color:#fff;font:700 11px/20px var(--sans);font-style:normal;text-align:center;font-variant-numeric:tabular-nums}.q-badge.live{background:var(--rail-acc);color:#06222b}
@media (min-width:901px){.shell.mini .q-badge{position:absolute;top:2px;right:2px;min-width:16px;height:16px;padding:0 4px;font-size:10px;line-height:16px}}
@media (max-width:1250px){.q-now:not(.empty){grid-template-columns:auto minmax(0,1fr) auto}.q-now:not(.empty) .q-acts{grid-column:1/-1}.q-list.done .q-row{flex-wrap:wrap}.q-list.done .q-t{flex:1 1 60%}.q-list.done .q-go{margin-left:auto}.q-list.done .q-vs,.q-list.done .q-say{margin-left:42px;text-align:left}.q-v{text-align:left}}
@media (max-width:900px){.q-cols{grid-template-columns:minmax(0,1fr)}}
@media (max-width:640px){.q-now,.q-now:not(.empty),.q-now.empty{grid-template-columns:auto minmax(0,1fr);gap:14px;padding:16px}.q-now .q-ring{width:72px!important;height:72px!important}.q-now .q-ring svg{width:72px;height:72px;transform:scale(.643);transform-origin:0 0;overflow:visible}.q-now .q-ring b{font-size:18px!important}.q-now-m h3{white-space:normal;font-size:16px;line-height:21px}.q-times,.q-acts{grid-column:1/-1}.q-times{justify-content:space-between;gap:10px}.q-times dd{font-size:16px}.q-acts .q-btn{flex:1}
  .q-card{padding:12px}.q-row{padding:9px 8px}.q-t a,.q-t b{white-space:normal}.q-t small{white-space:normal}.q-list:not(.done) .q-row{flex-wrap:wrap}.q-list:not(.done) .q-t{flex:1 1 calc(100% - 80px)}.q-mv{margin-left:auto}.q-find{width:min(190px,55%)}.q-list.done .q-row{position:relative}.q-list.done .q-t{flex:1 1 calc(100% - 50px);padding-right:58px}.q-list.done .q-go{position:absolute;top:12px;right:8px}.q-vs{grid-template-columns:52px 86px 90px}}
@media (prefers-reduced-motion:reduce){.q-eyebrow i,.q-skel,.q-ask,.q-note{animation:none}.q-ring .v{transition:none}}
`;
