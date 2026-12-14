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
  const [sq, setSq] = useState(null);                                     // the square-off pop-up: {text}
  const [out, setOut] = useState(false);                                  // the log-out pop-up
  const [lt, setLt] = useState(false);                                    // the Live test pop-up (2026-12-13)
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
  const squareOff = async () => {                                         // owner 2026-12-12: "broker-wise square off"
    setBusy("sq");
    try { const r = await api(`/api/brokers/${a.id}/squareoff`, { method: "POST", json: { confirm: sq.text } }); setSq(null);
      setMsg({ ok: true, lines: [r.stopped ? `${r.stopped} live deployment(s) on this account are being squared off now — their positions exit and resting stops are cancelled.` : "No live deployment is running on this account."] }); reload(); }
    catch (e) { setSq({ ...sq, err: e.message }); } finally { setBusy(""); }
  };
  const p = a.public || {};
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
      <span>{a.connected ? <>Signed in today{p.name ? <> as <b>{p.name}</b></> : null} · {fmt(p.session_at)}{auto ? <small className="muted"> · signs in by itself at 08:30</small> : null}</>
        : a.expired ? <span className="bk-bad" id={`bk-expired-${a.id}`}>Not signed in today — the last sign-in was {fmt(p.session_at)}. {a.broker === "shoonya" || a.broker === "flattrade" ? "Its session ends each day: press Connect." : ""}</span>
        : p.note ? <span className="bk-bad">{p.note}</span> : <span className="bk-bad">Not signed in today — press Connect</span>}</span>
      <span className="bk-conn-acts">
        {web && <button type="button" className={`sm ${auto && !a.connected ? "primary" : ""}`} id={`bk-auto-${a.id}`} disabled={!!busy || !auto} onClick={autoLogin}
          title={auto ? "Sign in now on the broker's page with the saved password + TOTP key (Lens also does it at 08:30 each weekday)" : "Save the password and the TOTP key (Edit) to sign in by itself"}>
          {busy === "auto" ? "Signing in…" : "Auto login"}</button>}
        <button type="button" className="sm" id={`bk-connect-${a.id}`} disabled={!!busy} onClick={connect}>{busy === "connect" ? "Signing in…" : a.connected ? "Sign in again" : "Connect"}</button>
        <button type="button" className="sm" id={`bk-validate-${a.id}`} disabled={!!busy} title="Ask the broker for the funds with the saved session — read-only, nothing is ordered"
          onClick={() => steps("validate", "validate")}>{busy === "validate" ? "Checking…" : "Validate"}</button>
        {(a.connected || a.expired) && <button type="button" className="sm" id={`bk-logout-${a.id}`} disabled={!!busy} onClick={() => setOut(true)}>{busy === "logout" ? "Logging out…" : "Log out"}</button>}
        <button type="button" className="sm" id={`bk-test-${a.id}`} disabled={!!busy} onClick={() => setAsk(true)}>{busy === "test" ? "Testing…" : "Test order"}</button>
        <button type="button" className="sm" id={`bk-lt-${a.id}`} disabled={!!busy} onClick={() => setLt(true)}
          title="The complete live test of this account: reads, orders that cannot fill, and (if you allow) small real trips">Live test</button>
        <button type="button" className="sm bk-danger" id={`bk-sq-${a.id}`} disabled={!!busy} onClick={() => setSq({ text: "" })}>Square off all</button></span>
    </div>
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
    {sq && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setSq(null)}><div className="modal" id="bk-sq-ask" role="dialog" aria-modal="true">
      <div className="modal-h"><h3>Square off everything on {a.name} {a.client_id}?</h3></div>
      <div className="modal-b"><p>Every <b>live deployment</b> on this account stops now: Lens exits what each one holds (limit orders, retried until out) and cancels
        their resting stop-loss and target orders. Positions you traded yourself are not touched.</p>
        <label className="fld">Type SQUARE OFF to confirm<input id="bk-sq-text" value={sq.text} autoFocus onChange={e => setSq({ text: e.target.value })}/></label>
        {sq.err && <div className="err-box">{sq.err}</div>}</div>
      <div className="modal-f"><button type="button" onClick={() => setSq(null)}>Cancel</button>
        <button type="button" className="primary bk-danger" id="bk-sq-ok" disabled={sq.text.trim().toUpperCase() !== "SQUARE OFF" || busy === "sq"} onClick={squareOff}>
          {busy === "sq" ? "Squaring off…" : "Square off now"}</button></div>
    </div></div>}
    {lt && <LiveTest a={a} onClose={() => { setLt(false); reload(); }}/>}
    {ask && <div className="modal-back" onMouseDown={e => e.target === e.currentTarget && setAsk(false)}><div className="modal" id="bk-test-ask" role="dialog" aria-modal="true">
      <div className="modal-h"><h3>Place a real test order?</h3></div>
      <div className="modal-b"><p>Lens places a <b>real order</b> on {a.name} {a.client_id}: buy 1 lot of a cheap NIFTY option (after 15:30: a Crude Oil option on MCX) of the nearest expiry at <b>half its last price</b>,
        so it cannot fill, reads it back from the order book, and cancels it at once. It shows whether sign-in, your IP, the Algo ID and the order path work.</p>
        <p className="muted">The broker accepts API orders only from the IP registered with it — from any other place it is refused, and Lens shows the broker's words.</p></div>
      <div className="modal-f"><button type="button" onClick={() => setAsk(false)}>Cancel</button><button type="button" className="primary" id="bk-test-ok" onClick={test}>Place and cancel</button></div>
    </div></div>}
  </div>);
}

// owner 2026-12-13 ("bring this as the Live test button in the broker section … if I click the button it starts the test … for every broker"):
// the complete live test of one account (backend live/brokercheck.py) — the parts are ticked here, every step shows as it happens
const PARTS = [
  ["read", "Read the account", "Signed in today, funds, order book, positions, Algo ID. Nothing is sent."],
  ["never", "Orders that cannot fill", "About 20 checks with real orders far from the price: placed, read back, modified, cancelled; wrong orders refused on purpose; a burst at Lens's pace. Never a sell. If anything fills anyway, it is sold back at once and the test stops."],
  ["real", "Real buy-and-sell trips", "Lens's own order desk buys 1 lot of a cheap NIFTY option (at most ₹800 a lot), rests a stop loss and a target at the broker, trails the stop once, then sells. Buy only — a sell only closes what the test bought."],
];
function LiveTest({ a, onClose }) {
  const sh = a.broker === "shoonya";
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
  const sm = t && t.summary || {};
  const WORD = { running: "Running…", done: "Finished", stopped: "Stopped", failed: "Broke off" };
  return (<div className="modal-back" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="modal lt-modal" id="bk-lt-pop" role="dialog" aria-modal="true">
    <div className="modal-h"><h3>Live test — {a.name} {a.client_id}</h3></div>
    <div className="modal-b">
      {t === undefined ? <p className="muted">Loading…</p> : show ? <>
        <div className="lt-head" id="lt-head" data-status={t.status}>
          <span className={`lt-state ${t.status}`}>{WORD[t.status] || t.status}</span>
          <span className="muted">{(t.parts || []).map(p => PARTS.find(x => x[0] === p)?.[1]).filter(Boolean).join(" · ")}{(t.parts || []).includes("real") ? ` · ${t.trips} trip${t.trips > 1 ? "s" : ""}` : ""}</span>
          {!running && <span className="lt-sum" id="lt-sum"><b className="ok">{sm.passed || 0} passed</b> · <b className={sm.failed ? "bad" : ""}>{sm.failed || 0} failed</b> · {sm.notes || 0} notes
            {sm.pnl != null ? <> · trips {sm.pnl >= 0 ? "+" : "−"}₹{Math.abs(sm.pnl).toLocaleString("en-IN", { maximumFractionDigits: 2 })} before charges</> : null}</span>}
        </div>
        <ol className="lt-steps" id="lt-steps">{(t.steps || []).map((s, i) => <li key={i} className={s.ok === true ? "ok" : s.ok === false ? "bad" : "note"}>
          <span className="lt-mark" aria-label={s.ok === true ? "passed" : s.ok === false ? "failed" : "note"}>{s.ok === true ? "✓" : s.ok === false ? "✗" : "•"}</span>
          <span className="lt-text">{s.text}</span><small className="muted">{s.at}</small></li>)}
          {running && <li className="note lt-wait"><span className="lt-mark">…</span><span className="lt-text muted">working</span></li>}</ol>
      </> : <>
        <p className="muted">Runs on the broker from the Lens server (the IP registered with the broker). Sign in first; the order parts need the market open (NSE 09:15 – 15:30).</p>
        <div className="lt-parts">{PARTS.map(([k, name, about]) => <label key={k} className={`lt-part ${pick.includes(k) ? "on" : ""}`} data-part={k}>
          <input type="checkbox" checked={pick.includes(k)} disabled={k === "read"} onChange={() => toggle(k)}/>
          <span><b>{name}</b>{k === "read" && <small className="muted"> · always</small>}<small>{about}</small></span></label>)}</div>
        <p className="lt-cost" id="lt-cost">{sh ? "Shoonya charges about ₹5 an executed order, so each real trip costs about ₹10 plus taxes. Ask Shoonya whether orders that do not fill are charged."
          : "Flattrade charges no brokerage. Real trips still pay STT, exchange fees, stamp duty and GST — a few rupees a trip — plus the price moving while the test holds."}</p>
        {real && <div className="lt-real">
          <span>Trips <span className="seg">{[1, 2, 3].map(n => <button key={n} type="button" className={trips === n ? "on" : ""} onClick={() => setTrips(n)}>{n}</button>)}</span></span>
          <label className="fld">Type REAL to allow real buying and selling<input id="lt-word" value={word} onChange={e => setWord(e.target.value)} autoComplete="off"/></label></div>}
      </>}
      {err && <div className="err-box" id="lt-err">{err}</div>}
    </div>
    <div className="modal-f">
      <button type="button" onClick={onClose}>Close</button>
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
