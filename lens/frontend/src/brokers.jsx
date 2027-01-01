// Brokers (owner 2026-12-09: "a frontend to enter those details in Lens as the broker integration … not in the chat … proper placeholders
// based on the broker I choose"). Each person's own accounts; the server seals every key and never sends it back — a saved key shows as "saved".
import React, { useEffect, useState } from "react";
import { api, Info } from "./ui.jsx";

const fmt = s => (s ? new Date(s).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "");

export function Brokers() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [edit, setEdit] = useState(null);       // edit: {broker} new · {acc} existing
  const load = () => api("/api/brokers").then(setD).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  const qs = new URLSearchParams(window.location.search);                          // back from the broker's own sign-in page (Flattrade, Shoonya)
  const who = ["flattrade", "shoonya"].find(b => qs.get(b)), back = who && qs.get(who), Name = who === "shoonya" ? "Shoonya" : "Flattrade";
  const BACK = { ok: `${Name} is signed in for today.`, failed: `${Name} refused the sign-in — see the account's note.`, "no-account": `No ${Name} account here has that client ID — add it first.`, "no-code": `${Name} sent no code back.` };
  if (!d) return <p className="muted">{err || "Loading…"}</p>;
  const del = async a => {
    if (!window.confirm(`Remove ${a.name} ${a.client_id}? Its saved keys are deleted.`)) return;
    try { await api(`/api/brokers/${a.id}`, { method: "POST", json: { delete: true } }); load(); } catch (e) { setErr(e.message); }
  };
  return (<div className="bk" id="brokers">
    <div className="card c-pad bk-hero">
      <div><h3>Brokers</h3>
        <p className="muted">Connect the brokers Lens places orders with. Your keys are encrypted on the server and never shown
          again — not even to you; type a new value to replace one.</p></div>
      {!edit && <button type="button" className="primary" id="bk-add" onClick={() => setEdit({})}>+ Add a broker</button>}
    </div>
    {err && <div className="err" id="bk-err">{err}</div>}
    {back && BACK[back] && <div className={back === "ok" ? "note-box" : "err-box"} id="bk-back">{BACK[back]}</div>}
    {edit && <BrokerForm d={d} edit={edit} onDone={() => { setEdit(null); setErr(""); load(); }} onCancel={() => setEdit(null)}/>}
    {!d.accounts.length && !edit ? <div className="card empty" id="bk-empty">No broker yet — “Add a broker” to start.</div> :
      <div className="bk-list" id="bk-list">{d.accounts.map(a => <div key={a.id} className="card c-pad bk-acc" data-acc={a.id} data-broker={a.broker}>
        <div className="bk-acc-h"><b>{a.name}</b><span className={`chip tag ${a.role === "orders" ? "run" : ""}`}>{a.role === "orders" ? "Orders" : "Data"}</span>
          {a.label && <span className="muted">{a.label}</span>}</div>
        <div className="bk-kv"><span>ID <b>{a.client_id}</b></span>
          {Object.entries(a.public).filter(([k]) => d.forms[a.broker].fields.some(f => f.key === k)).map(([k, v]) => <span key={k}>{d.forms[a.broker].fields.find(f => f.key === k).label} <b>{v}</b></span>)}
          {Object.entries(a.set).map(([k, on]) => <span key={k} className={on ? "" : "muted"}>{d.forms[a.broker].fields.find(f => f.key === k).label} <b>{on ? "saved" : "—"}</b></span>)}</div>
        {a.role === "orders" && <Orders a={a} reload={load}/>}
        <div className="bk-acc-f"><small className="muted">Saved {fmt(a.updated_at)}</small>
          <button type="button" className="sm" data-edit={a.id} onClick={() => setEdit({ acc: a })}>Edit</button>
          <button type="button" className="sm" data-del={a.id} onClick={() => del(a)}>Remove</button></div>
      </div>)}</div>}
    <div className="card c-pad bk-note" id="bk-note"><h4>Before real orders</h4>
      <ul>
        <li>SEBI: API orders are accepted only from a <b>static IP registered with the broker</b>. Register the Lens server's IP with each broker
          {d.server_ip ? <>: <b id="bk-ip">{d.server_ip}</b></> : " (shown here once Lens runs on the server)"}.</li>
        <li>Ask each broker for an <b>Algo ID</b> and add it here — every API order must carry it.</li>
        <li>Flattrade's API key needs a Redirect URL: <code id="bk-redirect">{`${window.location.origin}/api/brokers/flattrade/callback`}</code>. Then Connect opens Flattrade's sign-in each morning.</li>
        <li>Shoonya's API key (Profile → API Key) needs the Redirect URL <code id="bk-redirect-sh">{`${window.location.origin}/api/brokers/shoonya/callback`}</code>. Then Connect opens Shoonya's sign-in each morning (SEBI's daily 2-factor rule).</li>
      </ul></div>
  </div>);
}

// owner 2026-12-11 ("I want to test placing the order in Shoonya"): sign in (read-only) and a real test order that cannot fill, cancelled at once
function Orders({ a, reload }) {
  const [busy, setBusy] = useState(""), [msg, setMsg] = useState(null), [ask, setAsk] = useState(false), [paste, setPaste] = useState("");
  const [ca, setCa] = useState(false);                                    // Close everything at the broker (2026-12-14)
  const [out, setOut] = useState(false);                                  // the log-out pop-up
  const [ft, setFt] = useState(false);                                    // the Complete test pop-up (2026-12-31)
  const [lt, setLt] = useState(false);                                    // the Live test pop-up (2026-12-13)
  const [res, setRes] = useState(null);                                   // the Resume orders pop-up: {text, err}
  const stopAll = async () => {                                           // 2026-12-14 incident: one click, no question — stops every order at once
    setBusy("halt"); setMsg(null);
    try { await api(`/api/brokers/${a.id}/halt`, { method: "POST", json: { on: true } });
      setMsg({ ok: true, lines: ["Stopped. Lens sends no new order and no change for this account within 2 seconds — until you press Resume orders.",
        "Stop losses already resting at the broker stay there. Check your positions at the broker."] }); reload(); }
    catch (e) { setMsg({ ok: false, lines: [e.message] }); } finally { setBusy(""); }
  };
  const resume = async () => {
    setBusy("resume");
    try { await api(`/api/brokers/${a.id}/halt`, { method: "POST", json: { on: false, confirm: res.text } }); setRes(null);
      setMsg({ ok: true, lines: ["Orders resumed for this account."] }); reload(); }
    catch (e) { setRes({ ...res, err: e.message }); } finally { setBusy(""); }
  };
  const steps = async (path, word) => {                                   // Validate / Log out (owner 2026-12-12): every step in words
    setBusy(word); setMsg(null);
    try { const r = await api(`/api/brokers/${a.id}/${path}`, { method: "POST" }); setMsg({ ok: r.ok, lines: r.steps.map(x => `${x.ok ? "✓" : "✗"} ${x.text}`) }); reload(); }
    catch (e) { setMsg({ ok: false, lines: [e.message] }); reload(); } finally { setBusy(""); setOut(false); }
  };
  const auto = a.set && a.set.password && a.set.totp_secret;              // the password + TOTP key saved: Lens can sign in by itself
  const autoLogin = async () => {                                         // owner 2026-12-12: "one click — it just triggers the auto login"
    setBusy("auto"); setMsg({ ok: true, lines: ["Signing in on the broker's own page… (about 20 seconds)"] });
    try { const r = await api(`/api/brokers/${a.id}/autologin`, { method: "POST" }); setMsg({ ok: r.ok, lines: r.steps.map(x => `${x.ok ? "✓" : "✗"} ${x.text}`) }); reload(); }
    catch (e) { setMsg({ ok: false, lines: [e.message] }); reload(); } finally { setBusy(""); }
  };
  const p = a.public || {}, dx = a.broker === "delta";                     // Delta Exchange: its key is the sign-in, nothing ends daily
  const web = a.broker === "flattrade" || a.broker === "shoonya";         // their sign-in is the broker's own page
  const finish = async () => {                                            // owner: if the return to Lens fails, paste the address (or the code) here
    setBusy("code"); setMsg(null);
    try { const r = await api(`/api/brokers/${a.id}/code`, { method: "POST", json: { text: paste } }); setPaste("");
      setMsg({ ok: true, lines: [`Signed in${r.name ? ` as ${r.name}` : ""} for today`] }); reload(); }
    catch (e) { setMsg({ ok: false, lines: [e.message] }); reload(); } finally { setBusy(""); }
  };
  const connect = async () => {
    setBusy("connect"); setMsg(null);
    try { const r = await api(`/api/brokers/${a.id}/connect`, { method: "POST" });
      if (r.url) { window.location.href = r.url; return; }             // Flattrade: its own sign-in page, then back here through the callback
      setMsg({ ok: true, lines: [`Signed in as ${r.name || a.client_id}`, ...Object.entries(r.funds || {}).map(([k, v]) => `${k}: ${v}`)] }); reload(); }
    catch (e) { setMsg({ ok: false, lines: [e.message] }); reload(); } finally { setBusy(""); }
  };
  const test = async () => {
    setAsk(false); setBusy("test"); setMsg(null);
    try { const r = await api(`/api/brokers/${a.id}/test-order`, { method: "POST" }); setMsg({ ok: r.ok, lines: r.steps.map(s => `${s.ok ? "✓" : "✗"} ${s.text}`) }); reload(); }
    catch (e) { setMsg({ ok: false, lines: [e.message] }); } finally { setBusy(""); }
  };
  useEffect(() => { if (!ask) return; const k = e => e.key === "Escape" && setAsk(false); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [ask]);
  return (<div className="bk-conn" data-conn={a.id}>
    <div className="bk-conn-row">
      <span className={`dp-dot ${a.connected ? "on" : "off"}`} aria-hidden="true">{a.connected ? "✓" : "–"}</span>
      <span>{dx ? (a.connected ? <>Connected with its API key · {fmt(p.session_at)}<small className="muted"> · no daily sign-in</small></>
          : <span className="bk-bad">{p.note || "Not connected yet: press Connect"}</span>)
        : a.connected ? <>Signed in today{p.name ? <> as <b>{p.name}</b></> : null} · {fmt(p.session_at)}{auto ? <small className="muted"> · signs in by itself at 08:30</small> : null}</>
        : a.expired ? <span className="bk-bad" id={`bk-expired-${a.id}`}>Not signed in today — the last sign-in was {fmt(p.session_at)}. {a.broker === "shoonya" || a.broker === "flattrade" ? "Its session ends each day: press Connect." : ""}</span>
        : p.note ? <span className="bk-bad">{p.note}</span> : <span className="bk-bad">Not signed in today — press Connect</span>}</span>
      <span className="bk-conn-acts">
        {web && <button type="button" className={`sm ${auto && !a.connected ? "primary" : ""}`} id={`bk-auto-${a.id}`} disabled={!!busy || !auto} onClick={autoLogin}
          title={auto ? "Sign in now on the broker's page with the saved password + TOTP key (Lens also does it at 08:30 each weekday)" : "Save the password and the TOTP key (Edit) to sign in by itself"}>
          {busy === "auto" ? "Signing in…" : "Auto login"}</button>}
        <button type="button" className="sm" id={`bk-connect-${a.id}`} disabled={!!busy} onClick={connect}>{busy === "connect" ? "Signing in…" : a.connected ? (dx ? "Connect again" : "Sign in again") : "Connect"}</button>
        <button type="button" className="sm" id={`bk-validate-${a.id}`} disabled={!!busy} title="Ask the broker for the funds with the saved session — read-only, nothing is ordered"
          onClick={() => steps("validate", "validate")}>{busy === "validate" ? "Checking…" : "Validate"}</button>
        {!dx && (a.connected || a.expired) && <button type="button" className="sm" id={`bk-logout-${a.id}`} disabled={!!busy} onClick={() => setOut(true)}>{busy === "logout" ? "Logging out…" : "Log out"}</button>}
        <button type="button" className="sm" id={`bk-test-${a.id}`} disabled={!!busy} onClick={() => setAsk(true)}>{busy === "test" ? "Testing…" : "Test order"}</button>
        <button type="button" className="sm" id={`bk-lt-${a.id}`} disabled={!!busy} onClick={() => setLt(true)}
          title="The complete live test of this account: reads, orders that cannot fill, and (if you allow) small real trips">Live test</button>
        {!dx && <button type="button" className="sm" id={`bk-ft-${a.id}`} disabled={!!busy} onClick={() => setFt(true)}
          title="A real test of every kind of trade Lens can place, with 1 lot each — it shows the money it needs before it starts">Complete test</button>}
        <button type="button" className="sm bk-danger" id={`bk-ca-${a.id}`} disabled={!!busy} onClick={() => setCa(true)}
          title="See every position and open order at the broker, then close them all">Close everything…</button>
        {!p.halted && <button type="button" className="sm primary bk-danger" id={`bk-halt-${a.id}`} disabled={busy === "halt"} onClick={stopAll}
          title="Stop every order Lens sends for this account — at once, no question asked">{busy === "halt" ? "Stopping…" : "Stop all orders"}</button>}</span>
    </div>
    {p.halted && <div className="err-box bk-halted" id={`bk-halted-${a.id}`}>
      <div><b>Lens is not sending orders for this account.</b> Why: {typeof p.halted === "object" ? p.halted.why : String(p.halted)}{p.halted.at ? ` · since ${fmt(p.halted.at)}` : ""}.</div>
      <div>No entry, exit or stop change leaves Lens until you resume (Close everything at the broker still works). Stop losses already resting at the broker stay there — check your positions at the broker.</div>
      <button type="button" className="sm" id={`bk-resume-${a.id}`} disabled={!!busy} onClick={() => setRes({ text: "" })}>Resume orders…</button>
    </div>}
    {web && !a.connected && <div className="bk-paste">
      <input id={`bk-paste-${a.id}`} value={paste} onChange={e => setPaste(e.target.value)} placeholder="Back from the sign-in but not signed in? Paste the whole address here (or the code)"
        aria-label="The address the broker's sign-in page ended on" autoComplete="off" spellCheck={false} maxLength={2000}/>
      <button type="button" className="sm" id={`bk-paste-go-${a.id}`} disabled={!!busy || paste.trim().length < 8} onClick={finish}>{busy === "code" ? "Finishing…" : "Finish sign-in"}</button>
    </div>}
    {msg && <div className={msg.ok ? "note-box" : "err-box"} id={`bk-msg-${a.id}`}>{msg.lines.map((l, i) => <div key={i}>{l}</div>)}</div>}
    {out && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setOut(false)}><div className="modal" id="bk-out-ask" role="dialog" aria-modal="true">
      <div className="modal-h"><h3>Log out of {a.name} {a.client_id}?</h3></div>
      <div className="modal-b"><p>The session ends at the broker and is removed from Lens. <b>Live deployments on this account cannot place or exit orders</b> until it signs in
        again (Connect or Auto login). Orders already resting at the broker (stop loss, target) stay there.</p></div>
      <div className="modal-f"><button type="button" onClick={() => setOut(false)}>Cancel</button>
        <button type="button" className="primary bk-danger" id="bk-out-ok" disabled={busy === "logout"} onClick={() => steps("logout", "logout")}>Log out</button></div>
    </div></div>}
    {res && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setRes(null)}><div className="modal" id="bk-res-ask" role="dialog" aria-modal="true">
      <div className="modal-h"><h3>Resume orders on {a.name} {a.client_id}?</h3></div>
      <div className="modal-b"><p>Lens will place, exit and change orders for this account again. Before you resume, check at the broker that the positions and
        open orders are what you expect — Lens re-reads them and only exits what it still holds.</p>
        <label className="fld">Type RESUME to confirm<input id="bk-res-text" value={res.text} autoFocus onChange={e => setRes({ text: e.target.value })}/></label>
        {res.err && <div className="err-box">{res.err}</div>}</div>
      <div className="modal-f"><button type="button" onClick={() => setRes(null)}>Cancel</button>
        <button type="button" className="primary" id="bk-res-ok" disabled={res.text.trim().toUpperCase() !== "RESUME" || busy === "resume"} onClick={resume}>
          {busy === "resume" ? "Resuming…" : "Resume orders"}</button></div>
    </div></div>}
    {lt && <LiveTest a={a} onClose={() => { setLt(false); reload(); }}/>}
    {ft && <FullTest a={a} onClose={() => { setFt(false); reload(); }}/>}
    {ca && <CloseAll a={a} onClose={() => { setCa(false); reload(); }}/>}
    {ask && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setAsk(false)}><div className="modal" id="bk-test-ask" role="dialog" aria-modal="true">
      <div className="modal-h"><h3>Place a real test order?</h3></div>
      <div className="modal-b"><p>{dx ? <>Lens places a <b>real order</b> on {a.name} {a.client_id}: buy 1 Bitcoin contract <b>3 % below the price</b>, so it cannot fill. It reads the
        order back, changes it once and cancels it.</> : <>Lens places a <b>real order</b> on {a.name} {a.client_id}: buy 1 lot of a cheap NIFTY option (after 15:30: a Crude Oil option on MCX) of the nearest expiry at <b>half its last price</b>,
        so it cannot fill, reads it back from the order book, and cancels it at once. It shows whether sign-in, your IP, the Algo ID and the order path work.</>}</p>
        <p className="muted">{dx ? "Delta Exchange takes orders only from the addresses allowed for its key" : "The broker accepts API orders only from the IP registered with it"} — from any other place it is refused, and Lens shows the broker's words.</p></div>
      <div className="modal-f"><button type="button" onClick={() => setAsk(false)}>Cancel</button><button type="button" className="primary" id="bk-test-ok" onClick={test}>Place and cancel</button></div>
    </div></div>}
  </div>);
}

// owner 2026-12-14 ("Square off on the broker also not working … it needs to check how many are there, then ask me to close all"): Close
// everything at the broker. 1. reads the broker's own position and order books (also what Lens did not place) and the live deployments on the
// account, and shows them; 2. typing CLOSE ALL stops those deployments, holds the account (Stop all orders) and closes every position with
// limit orders after cancelling every open order (bounded, the positions read before every round); 3. shows each step and what is still open.
const nf = v => v == null ? "–" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 });
const rs = v => v == null ? "–" : `${v < 0 ? "−" : ""}₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
function PosTable({ rows, id }) {
  return <div className="tw"><table className="t" id={id}><thead><tr><th>Exchange</th><th>Contract</th><th className="num">Holds</th><th className="num">Last price</th><th className="num">Open P&L</th></tr></thead>
    <tbody>{rows.map((p, i) => <tr key={i}><td>{p.exch}</td><td><b>{p.tsym}</b></td>
      <td className="num"><span className={`dp-side ${p.qty > 0 ? "b" : "s"}`}>{p.qty > 0 ? "LONG" : "SHORT"}</span> {Math.abs(p.qty)}</td>
      <td className="num">{nf(p.ltp)}</td><td className={`num ${(p.pnl || 0) >= 0 ? "up" : "down"}`}>{rs(p.pnl)}</td></tr>)}</tbody></table></div>;
}
function OrdTable({ rows, id }) {
  return <div className="tw"><table className="t" id={id}><thead><tr><th>Contract</th><th>Side</th><th className="num">Qty</th><th className="num">Filled</th><th>Type</th><th className="num">Price</th><th className="num">Trigger</th><th>Placed by</th></tr></thead>
    <tbody>{rows.map(o => <tr key={o.oid}><td><b>{o.tsym}</b><small className="muted"> · {o.oid}</small></td><td><span className={`dp-side ${o.side === "B" ? "b" : "s"}`}>{o.side === "B" ? "BUY" : "SELL"}</span></td>
      <td className="num">{o.qty}</td><td className="num">{o.filled || 0}</td><td>{o.kind}</td><td className="num">{nf(o.price)}</td><td className="num">{o.trigger ? nf(o.trigger) : "–"}</td>
      <td>{o.by_lens ? "Lens" : "You / another app"}</td></tr>)}</tbody></table></div>;
}
function CloseAll({ a, onClose }) {
  const [look, setLook] = useState(null), [err, setErr] = useState(""), [text, setText] = useState(""), [busy, setBusy] = useState(false), [done, setDone] = useState(null);
  const read = () => { setErr(""); setLook(null); api(`/api/brokers/${a.id}/open`).then(setLook).catch(e => setErr(e.message)); };
  useEffect(read, [a.id]);
  useEffect(() => { const k = e => e.key === "Escape" && !busy && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [busy]);
  const go = async () => {
    setBusy(true); setErr("");
    try { setDone(await api(`/api/brokers/${a.id}/closeall`, { method: "POST", json: { confirm: text } })); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const np = look ? look.positions.length : 0, no = look ? look.orders.length : 0, nd = look ? look.deployments.length : 0;
  const any = np + no + nd > 0;
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && !busy && onClose()}><div className="modal wide" id="bk-ca" role="dialog" aria-modal="true" aria-label="Close everything at the broker">
    <div className="modal-h"><h3>Close everything at the broker · {a.name} {a.client_id}</h3>{!busy && <button type="button" className="x" onClick={onClose} aria-label="Close">×</button>}</div>
    <div className="modal-b">
      {done ? <>
        <div className={done.ok ? "note-box" : "err-box"} id="bk-ca-done" data-ok={String(!!done.ok)}>
          <b>{done.ok ? "Everything is closed at the broker — no position, no open order." : "Not everything could be closed — see what is still open below and finish it at the broker."}</b>
          {done.stopped ? <div>{done.stopped} live deployment{done.stopped === 1 ? "" : "s"} on this account stopped.</div> : null}
          <div>Lens sends no order for this account until you press <b>Resume orders</b>.</div></div>
        {(done.steps || []).length > 0 && <div className="bk-ca-steps" id="bk-ca-steps">{done.steps.map((s, i) => <div key={i} className={s.ok ? "" : "bk-bad"}>{s.ok ? "✓" : "✗"} {s.text}</div>)}</div>}
        {(done.positions || []).length > 0 && <><h4 className="dp-h4">Still open at the broker</h4><PosTable rows={done.positions} id="bk-ca-left-p"/></>}
        {(done.orders || []).length > 0 && <><h4 className="dp-h4">Orders still working</h4><OrdTable rows={done.orders} id="bk-ca-left-o"/></>}
      </> : err && !look ? <div className="err-box" id="bk-ca-err">{err}</div>
        : !look ? <p className="muted" id="bk-ca-reading"><i className="dp-spin" aria-hidden="true"/>Reading the broker's positions and orders…</p> : <>
        <div className="tiles bk-ca-tiles" id="bk-ca-count">
          <div className="tile"><span>Open positions</span><b>{np}</b><small>at the broker now</small></div>
          <div className="tile"><span>Open orders</span><b>{no}</b><small>waiting at the broker</small></div>
          <div className="tile"><span>Live deployments</span><b>{nd}</b><small>running on this account</small></div></div>
        {!any && <div className="note-box" id="bk-ca-none">Nothing is open on this account at the broker and no live deployment is running — nothing to close.</div>}
        {np > 0 && <><h4 className="dp-h4">Positions — each is closed with limit orders</h4><PosTable rows={look.positions} id="bk-ca-pos"/></>}
        {no > 0 && <><h4 className="dp-h4">Open orders — each is cancelled first (also stop losses and targets)</h4><OrdTable rows={look.orders} id="bk-ca-ord"/></>}
        {nd > 0 && <><h4 className="dp-h4">Live deployments — stopped, they send nothing more</h4>
          <ul className="bk-ca-deps" id="bk-ca-deps">{look.deployments.map(d => <li key={d.id}><b>{d.name}</b> <small className="muted">· {d.status}</small></li>)}</ul></>}
        <small className="muted">Read from the broker at {fmt(look.at)} — positions and orders you placed yourself are included. <button type="button" className="ghost sm" onClick={read} id="bk-ca-reread" disabled={busy}>Read again</button></small>
        {any && <>
          <p>Lens first stops every order it sends for this account, cancels every open order, then closes every position with limit orders — it reads the
            position before every try, never sends more than is held, and gives up after a few rounds, telling you what is left. The account stays stopped until you press Resume orders.</p>
          <label className="fld">Type CLOSE ALL to confirm<input id="bk-ca-text" value={text} autoFocus disabled={busy} onChange={e => setText(e.target.value)} autoComplete="off"/></label></>}
        {err && <div className="err-box" id="bk-ca-err">{err}</div>}
        {busy && <p className="muted" id="bk-ca-busy"><i className="dp-spin" aria-hidden="true"/>Closing at the broker… this can take up to a minute. Keep this window open.</p>}
      </>}
    </div>
    <div className="modal-f">{done || !any || !look ? <button type="button" className="primary" onClick={onClose} id="bk-ca-close">Close</button> : <>
      <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
      <button type="button" className="primary bk-danger" id="bk-ca-ok" disabled={text.trim().toUpperCase() !== "CLOSE ALL" || busy} onClick={go}>
        {busy ? "Closing…" : `Close everything (${np + no})`}</button></>}</div>
  </div></div>);
}

// owner 2026-12-13 ("bring this as the Live test button in the broker section … if I click the button it starts the test … for every broker"):
// the complete live test of one account (backend live/brokercheck.py) — the parts are ticked here, every step shows as it happens
const PARTS = [
  ["read", "Read the account", "Signed in today, funds, order book, positions, Algo ID. Nothing is sent."],
  ["never", "Orders that cannot fill", "About 20 checks with real orders far from the price: placed, read back, modified, cancelled; wrong orders refused on purpose; a burst at Lens's pace. Never a sell. If anything fills anyway, it is sold back at once and the test stops."],
  ["real", "Real buy-and-sell trips", "Lens's own order desk buys 1 lot of a cheap NIFTY option (at most ₹800 a lot), rests a stop loss and a target at the broker, trails the stop once, then sells. Buy only — a sell only closes what the test bought."],
];
const rs0 = v => `₹${Math.round(v).toLocaleString("en-IN")}`;
const WORD = { running: "Running…", done: "Finished", stopped: "Stopped", failed: "Broke off" };
function TestSteps({ t }) {
  const sm = t.summary || {}, running = t.status === "running", names = (t.parts || []).map(p => [...PARTS, ...FULL].find(x => x[0] === p)?.[1]).filter(Boolean);
  return (<>
    <div className="lt-head" id="lt-head" data-status={t.status}>
      <span className={`lt-state ${t.status}`}>{WORD[t.status] || t.status}</span>
      <span className="muted">{names.join(" · ")}{(t.parts || []).includes("real") ? ` · ${t.trips} trip${t.trips > 1 ? "s" : ""}` : ""}</span>
      {!running && <span className="lt-sum" id="lt-sum"><b className="ok">{sm.passed || 0} passed</b> · <b className={sm.failed ? "bad" : ""}>{sm.failed || 0} failed</b> · {sm.notes || 0} notes
        {sm.pnl != null ? <> · result {sm.pnl >= 0 ? "+" : "−"}₹{Math.abs(sm.pnl).toLocaleString("en-IN", { maximumFractionDigits: 2 })} before charges</> : null}</span>}
    </div>
    <ol className="lt-steps" id="lt-steps">{(t.steps || []).map((s, i) => <li key={i} className={s.ok === true ? "ok" : s.ok === false ? "bad" : "note"}>
      <span className="lt-mark" aria-label={s.ok === true ? "passed" : s.ok === false ? "failed" : "note"}>{s.ok === true ? "✓" : s.ok === false ? "✗" : "•"}</span>
      <span className="lt-text">{s.text}</span><small className="muted">{s.at}</small></li>)}
      {running && <li className="note lt-wait"><span className="lt-mark">…</span><span className="lt-text muted">working</span></li>}</ol>
  </>);
}

// owner 2026-12-31 ("I need the complete test button broker wise for the real test … minimal capital … mention how much capital I need"): every kind of trade, 1 lot
// each, through the same order code the live quants use (backend live/fulltest.py). The money each part needs comes from GET …/livetest/needs
const FULL = [
  ["buys", "Bought options", "A CE · a PE whose stop loss really fills, then its re-entry · CE and PE together with a restart of Lens in between · a position closed outside Lens."],
  ["cover", "A sold option with its cover", "Buys the far option first (less margin), then sells the near one. Stop loss at the broker, sold leg out and in again, then the sold leg closes first."],
  ["condor", "Four legs together", "Sells a CE and a PE and buys a cover for each, all in one go. Checks the order of the legs, the stops and the exit."],
  ["hold", "Over the night (BTST)", "Buys 1 lot and keeps it. The next market day you press Finish: Lens finds it, places its stop loss again and sells it."],
];
function FullTest({ a, onClose }) {
  const sh = a.broker === "shoonya";
  const [mkt, setMkt] = useState("NIFTY"), [pick, setPick] = useState(["never", "buys"]), [word, setWord] = useState("");
  const [q, setQ] = useState(null), [t, setT] = useState(undefined), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [fresh, setFresh] = useState(true);
  const load = () => api(`/api/brokers/${a.id}/livetest`).then(r => { setT(r.test); if (r.test && r.test.status === "running") setFresh(false); }).catch(e => setErr(e.message));
  const money = () => { setQ(null); return api(`/api/brokers/${a.id}/livetest/needs?market=${mkt}`).then(r => { setQ(r); setErr(""); }).catch(e => { setQ({}); setErr(e.message); }); };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (fresh) money(); }, [mkt, fresh]);
  const running = t && t.status === "running";
  useEffect(() => { if (!running) return; const id = setInterval(load, 1500); return () => clearInterval(id); }, [running]);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  const send = async parts => {
    setBusy(true); setErr("");
    try { await api(`/api/brokers/${a.id}/livetest`, { method: "POST", json: { parts, confirm: word, market: mkt } }); await load(); setFresh(false); setWord(""); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const stop = async () => { try { await api(`/api/brokers/${a.id}/livetest/stop`, { method: "POST" }); } catch (e) { setErr(e.message); } };
  const P = q && q.parts || {}, real = pick.filter(k => k !== "never");
  const total = Math.max(0, ...real.map(k => (P[k] || {}).need || 0)), short = q && q.have != null && q.have < total;
  const word_ok = word.trim().toUpperCase() === "REAL", show = t && !fresh, held = q && q.held;
  const toggle = k => setPick(pick.includes(k) ? pick.filter(x => x !== k) : [...pick, k]);
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="modal lt-modal" id="bk-ft-pop" role="dialog" aria-modal="true">
    <div className="modal-h"><h3>Complete test — {a.name} {a.client_id}</h3></div>
    <div className="modal-b">
      {t === undefined ? <p className="muted">Loading…</p> : show ? <TestSteps t={t}/> : <>
        <p className="muted">Real orders, 1 lot each, in the cheapest options trading now. The parts run one after another, so the money is needed once, not added up. At the end nothing is held (except the overnight lot).</p>
        {held && <div className="ft-held" id="ft-held"><span><b>Overnight lot waiting:</b> {held.label}, bought {held.day}.{held.ready ? " Type REAL below, then finish it." : " Finish it on the next market day."}</span>
          <button type="button" className="sm" id="ft-finish" disabled={!held.ready || busy || !word_ok} onClick={() => send(["read", "finish"])}>Finish the overnight test</button></div>}
        <div className="ft-mkt"><span className="seg" id="ft-mkt">{[["NIFTY", "NIFTY options"], ["CRUDEOILM", "Crude Oil Mini options"]].map(([k, n]) =>
          <button key={k} type="button" data-m={k} className={mkt === k ? "on" : ""} onClick={() => setMkt(k)}>{n}</button>)}</span>
          <small className="muted">{mkt === "NIFTY" ? "09:15 – 15:30" : "09:00 – 23:55, needs the commodity segment at the broker"}</small></div>
        <div className="lt-parts">
          <label className={`lt-part ${pick.includes("never") ? "on" : ""}`} data-part="never"><input type="checkbox" checked={pick.includes("never")} onChange={() => toggle("never")}/>
            <span><b>Orders that cannot fill</b><small>Placed far from the price, changed, cancelled, refused on purpose.</small></span><span className="ft-need">uses the same money</span></label>
          {FULL.map(([k, name, about]) => { const x = P[k] || {}; return <label key={k} className={`lt-part ${pick.includes(k) ? "on" : ""}`} data-part={k}>
            <input type="checkbox" checked={pick.includes(k)} onChange={() => toggle(k)}/>
            <span><b>{name}</b><small>{about}</small></span>
            <span className={`ft-need ${q && q.have != null && x.need > q.have ? "bad" : ""}`}>{!q ? "…" : x.need != null ? <>about <b>{rs0(x.need)}</b></> : "no price now"}</span></label>; })}</div>
        <div className={`ft-total ${short ? "bad" : ""}`} id="ft-total">
          <span>Money needed<b>{q ? rs0(total) : "…"}</b></span><span>In the account<b>{!q ? "…" : q.have != null ? rs0(q.have) : "—"}</b></span>
          <span className="ft-say">{!q ? "Asking the broker…" : !q.signed ? "Sign in first to see the account's money." : short ? "Not enough for every ticked part. Parts without enough money are left out." : q.have != null ? "Enough for the ticked parts." : ""}
            {q && !q.prices ? " The market is closed or has no live price, so these are typical amounts." : ""}</span></div>
        <p className="lt-cost" id="lt-cost">{sh ? "Shoonya charges about ₹5 an executed order: about ₹60 for bought options, ₹30 for the covered one, ₹40 for four legs, plus taxes."
          : "Flattrade charges no brokerage. Taxes and exchange fees are a few rupees a trade."} The price can also move a little while a lot is held.{q && q.running ? ` ${q.running} live quant${q.running > 1 ? "s" : ""} on this account keep trading meanwhile.` : ""}</p>
        <label className="fld ft-word">Type REAL to allow real buying and selling<input id="ft-word" value={word} onChange={e => setWord(e.target.value)} autoComplete="off"/></label>
      </>}
      {err && <div className="err-box" id="lt-err">{err}</div>}
    </div>
    <div className="modal-f">
      <button type="button" className="ghost" onClick={onClose}>Close</button>
      {running ? <button type="button" className="bk-danger" id="lt-stop" onClick={stop}>Stop and close everything</button>
        : show ? <button type="button" className="primary" id="lt-again" onClick={() => setFresh(true)}>New test</button>
        : <button type="button" className="primary" id="ft-start" disabled={busy || !word_ok || !real.length || !q?.signed} onClick={() => send(["read", ...pick])}>{busy ? "Starting…" : "Start the complete test"}</button>}
    </div>
  </div></div>);
}

const PARTS_DX = [
  ["read", "Read the account", "The key, the money, today's orders and the positions. Nothing is sent."],
  ["never", "An order that cannot fill", "Buys 1 Bitcoin contract 3 % below the price: placed, read back, changed, cancelled."],
  ["real", "One real buy and sell", "Buys 1 Bitcoin contract (about ₹8,000 of Bitcoin, held with a small part of it), rests its stop loss at Delta Exchange, moves it, cancels it, then sells."],
];
function LiveTest({ a, onClose }) {
  const sh = a.broker === "shoonya", dx = a.broker === "delta";
  const [pick, setPick] = useState(sh ? ["read"] : ["read", "never", "real"]), [trips, setTrips] = useState(1), [word, setWord] = useState("");
  const [t, setT] = useState(undefined), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const load = () => api(`/api/brokers/${a.id}/livetest`).then(r => { setT(r.test); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  const running = t && t.status === "running";
  useEffect(() => { if (!running) return; const id = setInterval(load, 1500); return () => clearInterval(id); }, [running]);
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  const [fresh, setFresh] = useState(false);                              // after a finished test: the form again
  const start = async () => {
    setBusy(true); setErr("");
    try { await api(`/api/brokers/${a.id}/livetest`, { method: "POST", json: { parts: pick, trips, confirm: word } }); setFresh(false); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const stop = async () => { try { await api(`/api/brokers/${a.id}/livetest/stop`, { method: "POST" }); } catch (e) { setErr(e.message); } };
  const toggle = k => k !== "read" && setPick(pick.includes(k) ? pick.filter(x => x !== k) : [...pick, k]);
  const real = pick.includes("real"), ready = !real || word.trim().toUpperCase() === "REAL";
  const show = t && (running || !fresh);
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="modal lt-modal" id="bk-lt-pop" role="dialog" aria-modal="true">
    <div className="modal-h"><h3>Live test — {a.name} {a.client_id}</h3></div>
    <div className="modal-b">
      {t === undefined ? <p className="muted">Loading…</p> : show ? <>
        <TestSteps t={t}/>
      </> : <>
        <p className="muted">{dx ? "Runs from the address allowed for the key. Delta Exchange is open all day." : "Runs on the broker from the Lens server (the IP registered with the broker). Sign in first; the order parts need the market open (NSE 09:15 – 15:30)."}</p>
        <div className="lt-parts">{(dx ? PARTS_DX : PARTS).map(([k, name, about]) => <label key={k} className={`lt-part ${pick.includes(k) ? "on" : ""}`} data-part={k}>
          <input type="checkbox" checked={pick.includes(k)} disabled={k === "read"} onChange={() => toggle(k)}/>
          <span><b>{name}</b>{k === "read" && <small className="muted"> · always</small>}<small>{about}</small></span></label>)}</div>
        <p className="lt-cost" id="lt-cost">{dx ? "A buy and a sell of 1 Bitcoin contract cost about ₹10 in fees, plus the price moving while the test holds." : sh ? "Shoonya charges about ₹5 an executed order, so each real trip costs about ₹10 plus taxes. Ask Shoonya whether orders that do not fill are charged."
          : "Flattrade charges no brokerage. Real trips still pay STT, exchange fees, stamp duty and GST — a few rupees a trip — plus the price moving while the test holds."}</p>
        {real && <div className="lt-real">
          <span hidden={dx}>Trips <span className="seg">{[1, 2, 3].map(n => <button key={n} type="button" className={trips === n ? "on" : ""} onClick={() => setTrips(n)}>{n}</button>)}</span></span>
          <label className="fld">Type REAL to allow real buying and selling<input id="lt-word" value={word} onChange={e => setWord(e.target.value)} autoComplete="off"/></label></div>}
      </>}
      {err && <div className="err-box" id="lt-err">{err}</div>}
    </div>
    <div className="modal-f">
      <button type="button" className="ghost" onClick={onClose}>Close</button>
      {running ? <button type="button" className="bk-danger" id="lt-stop" onClick={stop}>Stop</button>
        : show ? <button type="button" className="primary" id="lt-again" onClick={() => setFresh(true)}>New test</button>
        : <button type="button" className="primary" id="lt-start" disabled={busy || !ready} onClick={start}>{busy ? "Starting…" : "Start the test"}</button>}
    </div>
  </div></div>);
}

function BrokerForm({ d, edit, onDone, onCancel }) {
  const acc = edit.acc;
  const [broker, setBroker] = useState(acc ? acc.broker : null), [label, setLabel] = useState(acc ? acc.label : "");
  const [vals, setVals] = useState(() => (acc ? { client_id: acc.client_id, ...acc.public } : {})), [show, setShow] = useState({}), [clear, setClear] = useState([]);
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const f = broker && d.forms[broker];
  const save = async () => {
    setBusy(true); setErr("");
    try {
      const values = Object.fromEntries(f.fields.map(x => [x.key, vals[x.key] ?? (x.secret ? null : "")]).filter(([k, v]) => v !== null && !(acc && f.fields.find(x => x.key === k).secret && v === "")));
      if (acc) await api(`/api/brokers/${acc.id}`, { method: "POST", json: { label, values, clear } });
      else await api("/api/brokers", { method: "POST", json: { broker, label, values } });
      onDone();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (<div className="card c-pad bk-form" id="bk-form">
    <div className="bk-sh"><h4>{acc ? `Edit ${acc.name}` : "Add a broker"}</h4></div>
    {!acc && <div className="bk-pick" id="bk-pick">{Object.entries(d.forms).map(([k, x]) => <button key={k} type="button" data-broker={k}
      className={`bk-card ${broker === k ? "on" : ""}`} onClick={() => { setBroker(k); setVals({}); setShow({}); }}>
      <b>{x.name}</b><span className={`chip tag ${x.role === "orders" ? "run" : ""}`}>{x.role === "orders" ? "Orders" : "Data"}</span><small>{x.about}</small></button>)}</div>}
    {f && <>
      <div className="bk-fields" id="bk-fields">
        <label className="fld"><span>Name for this account <small className="muted">(optional)</small></span>
          <input id="bk-f-label" value={label} maxLength={60} placeholder={`e.g. My ${f.name}`} onChange={e => setLabel(e.target.value)}/></label>
        {f.fields.map(x => { const saved = acc && x.secret && acc.set[x.key] && !clear.includes(x.key);
          return <label key={x.key} className="fld" data-field={x.key}><span>{x.label}{x.required ? <em className="bk-req"> *</em> : <small className="muted"> (optional)</small>} <Info>{x.help}</Info></span>
            <span className="bk-in"><input id={`bk-f-${x.key}`} type={x.secret && !show[x.key] ? "password" : "text"} autoComplete="off" spellCheck={false} maxLength={300}
              value={vals[x.key] ?? ""} placeholder={saved ? "Saved — type a new value to replace it" : x.placeholder}
              onChange={e => setVals({ ...vals, [x.key]: e.target.value })}/>
              {x.secret && <button type="button" className="sm bk-eye" aria-label={show[x.key] ? "Hide" : "Show"} onClick={() => setShow({ ...show, [x.key]: !show[x.key] })}>{show[x.key] ? "Hide" : "Show"}</button>}
              {saved && !x.required && <button type="button" className="sm" data-clear={x.key} onClick={() => setClear([...clear, x.key])}>Remove</button>}</span></label>; })}
      </div>
      {err && <div className="err" id="bk-form-err">{err}</div>}
      <div className="pm-foot"><small className="muted">Encrypted on the server — never shown again.</small>
        <button type="button" onClick={onCancel}>Cancel</button>
        <button type="button" className="primary" id="bk-save" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save"}</button></div></>}
    {!f && <div className="pm-foot"><button type="button" onClick={onCancel}>Cancel</button></div>}
  </div>);
}
