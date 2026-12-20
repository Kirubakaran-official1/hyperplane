// QF — fills Qubit's new-run form from a plan (owner 2026-12-14: "the run took almost 100 screenshots … use the HTML … speed, quality, very
// less token usage"). Pasted into Claude in Chrome by the "Copy for Claude" prompt (imported raw by quantman-guide.js, never run inside Lens).
// Built on what Claude learned filling the owner's BN 3N pair quant: React inputs take the native value setter + an input event; selects the
// setter + change; searchable boxes = open, (type,) click the option whose text matches exactly; act on the VISIBLE dialog only; wait for a
// closing dialog before opening the next; never return input values (the extension blocks them) — only short texts.
(() => {
  const D = document, W = window;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  // offsetParent is null for a position:fixed element even when shown — Qubit's dialogs are fixed (owner's run 2026-12-14: "the Add
  // Indicator dialog did not open" while it was open) — so a box on the page also counts
  const vis = e => !!e && (e.offsetParent !== null || e.getClientRects().length > 0);
  const txt = e => ((e && e.innerText) || "").replace(/\s+/g, " ").trim();
  const until = async (f, ms = 5000) => { const t = Date.now(); while (Date.now() - t < ms) { const v = f(); if (v) return v; await sleep(50); } return null; };
  const dlg = () => [...D.querySelectorAll("[role=dialog],.modal")].filter(d => vis(d) && d.querySelector("input,select,button")).pop() || null;
  const lab = i => {
    const a = [i.getAttribute("aria-label"), i.placeholder];
    if (i.labels) [...i.labels].forEach(l => a.push(txt(l)));
    (i.getAttribute("aria-labelledby") || "").split(" ").forEach(x => { const e = x && D.getElementById(x); if (e) a.push(txt(e)); });
    const l = i.closest("label"); if (l) a.push(txt(l));
    return a.filter(Boolean);
  };
  const inps = (sc, l) => { const all = [...sc.querySelectorAll("input,textarea")].filter(i => lab(i).includes(l)); const v = all.filter(vis); return v.length ? v : all; };
  const inp = (sc, l, n = 0) => inps(sc, l)[n];
  const labels = sc => [...new Set([...sc.querySelectorAll("input,textarea")].filter(vis).map(i => lab(i)[0]).filter(Boolean))].join(" | ");
  const proto = el => el.tagName === "SELECT" ? HTMLSelectElement : el.tagName === "TEXTAREA" ? HTMLTextAreaElement : HTMLInputElement;
  const setv = (el, v) => { Object.getOwnPropertyDescriptor(proto(el).prototype, "value").set.call(el, v); el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true })); };
  const typ = async (el, v, what) => {
    if (!el) throw Error("no field " + what);
    el.focus(); setv(el, String(v)); el.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); el.blur(); await sleep(30);
    if (el.value !== String(v)) await until(() => el.value === String(v), 400);
    if (el.value !== String(v)) throw Error(what + ": the value was not taken — focus that box, type " + v + " with the keyboard, click a blank spot, then QF.done()");
  };
  const selBy = (sc, v) => [...sc.querySelectorAll("select")].find(s => [...s.options].some(o => o.value === String(v)));
  const pickSel = async (s, v, what) => {
    if (!s) throw Error("no select offering " + v + " (" + what + ")");
    setv(s, String(v)); await sleep(40);
    if (s.value !== String(v)) await until(() => s.value === String(v), 500);
    if (s.value !== String(v)) throw Error(what + ": select did not take " + v);
  };
  const opts = () => [...D.querySelectorAll("[role=option]")].filter(vis);
  const near = w => { const k = String(w || "").toLowerCase().split(" ")[0]; return opts().map(txt).filter(t => !k || t.toLowerCase().includes(k)).slice(0, 10).join(" | ") || "(menu shows nothing)"; };
  const pick = t => { const o = opts().find(e => txt(e) === t); if (o) o.click(); return !!o; };
  const open = async el => { el.focus(); el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); el.click(); await until(() => opts().length, 600); };
  // a searchable box: the option whose text is exactly t (typing `word` first if the list needs it)
  const choose = async (el, t, word) => {
    if (!el) throw Error("no box for " + t);
    await open(el); if (pick(t)) { await sleep(90); return; }
    for (const w of [word, t]) { if (!w) continue; setv(el, String(w)); if (await until(() => pick(t), 900)) { await sleep(90); return; } }
    if (word) { setv(el, String(word)); await until(() => opts().length, 900); }   // show what the list offers for the first word, for the fix
    throw Error('option "' + t + '" not found. Options seen: ' + near(word || t));
  };
  const SAFE = /^(submit|deploy|live|paper trade|delete|delete all)$/i;
  const clk = (e, what) => {
    if (!e) throw Error("not found: " + what);
    const d = dlg(); if (SAFE.test(txt(e)) && !(d && d.contains(e) && /trailing/i.test(txt(d)))) throw Error("refused to click " + txt(e));
    e.click();
  };
  const btnIn = (sc, t) => [...sc.querySelectorAll("button")].filter(vis).find(b => txt(b) === t);
  const pageBtns = t => [...D.querySelectorAll("button")].filter(b => vis(b) && txt(b) === t);
  const leaf = (sc, t) => [...sc.querySelectorAll("*")].filter(e => vis(e) && !e.children.length && txt(e) === t);
  const blank = async () => { const d = dlg(); const h = d && (d.querySelector("h1,h2,h3,h4,h5,[class*=itle]") || d); if (h) { h.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); h.click(); } await sleep(80); };
  const closeSels = () => [...D.querySelectorAll("select")].filter(x => [...x.options].some(o => /\bLeg \d+$/.test(txt(o))) && ![...x.options].some(o => o.value === "CloseLeg"));
  const boxes = sc => [...sc.querySelectorAll("input")].filter(i => i.placeholder === "Select an option...");
  const closed = async (g, what) => { if (!await until(() => !dlg() || dlg() !== g, 5000)) throw Error(what + ": the dialog did not close — " + txt(g).slice(0, 160)); await sleep(150); };
  const numeric = v => /^-?[0-9.]+$/.test(String(v));
  const pad = n => String(n).padStart(2, "0");
  const MON = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const short = d => pad(d.getDate()) + "-" + MON[d.getMonth()].slice(0, 3) + "-" + d.getFullYear();
  const parse = s => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };

  const QF = W.QF = { steps: [], i: 0, plan: null, legmap: {} };
  const L = s => String(s).replace(/\{L(\d+)\}/g, (m, n) => QF.legmap[n] || n);   // an opened leg's number, as Qubit gave it

  // ── pieces ──
  // the dates are a hand step (the duration menu broke the javascript tool on the owner's run): the box shows start / To / end as pieces
  const DRE = /^\d{2}-[A-Z][a-z]{2}-\d{4}$/;
  const shown = () => [...[...D.querySelectorAll("input")].filter(i => vis(i) && DRE.test(i.value)).map(i => i.value),
    ...[...D.querySelectorAll("*")].filter(e => vis(e) && !e.children.length && DRE.test(txt(e))).map(txt)].slice(0, 2).join(" To ") || "(not found)";
  QF.dates = (from, to) => {
    const want = short(parse(from)) + " To " + short(parse(to));
    if (shown() === want) return "ok dates " + want;
    return "Backtest Duration (use the extension's own clicks, not JavaScript): click the duration box → Custom → Start Date " + short(parse(from)) +
      " → End Date " + short(parse(to)) + " (greyed out = pick the latest day it allows; after the start day the page can scroll — find the End Date box by" +
      " its DD-MM-YYYY text, not by where it was) → Apply. The box shows now: " + shown();
  };
  QF.name = async n => { await typ([...D.querySelectorAll("input")].find(i => i.placeholder === "Enter Run Name"), n, "Run Name"); return "ok name"; };
  QF.instrument = async list => {
    await pickSel(selBy(D, "equity"), "equity", "segment");
    if (list.length > 1) {
      const adv = [...D.querySelectorAll("input[type=checkbox]")].find(c => lab(c).some(l => l === "Advanced") || txt(c.parentElement) === "Advanced");
      if (!adv) throw Error("Advanced checkbox not found");
      if (!adv.checked) { adv.click(); await sleep(400); }
      const cnt = [...D.querySelectorAll("select")].find(s => { const v = [...s.options].map(o => o.value).filter(Boolean); return v.length === 3 && v.join() === "1,2,3"; });
      await pickSel(cnt, String(list.length), "instrument count"); await sleep(300);
    }
    const bx = [...D.querySelectorAll("input")].filter(i => vis(i) && i.placeholder === "Search...");
    if (bx.length < list.length) throw Error("instrument search boxes found: " + bx.length);
    for (let k = 0; k < list.length; k++) await choose(bx[k], list[k], list[k]);
    return "ok instrument " + list.join(" + ");
  };
  QF.feature = async (t, on = true) => {
    const c = [...D.querySelectorAll("input[type=checkbox]")].find(x => lab(x).includes(t) || txt(x.parentElement) === t || txt(x.closest("label")) === t);
    if (!c) throw Error("feature checkbox " + t + " not found");
    if (c.checked !== on) { c.click(); await sleep(250); }
    if (c.checked !== on) throw Error("feature " + t + " did not change");
    return "ok feature " + t;
  };
  // the condition rows of the open dialog: r = {j: "AND"|"OR", l, op, r, t: "hh:mm:ss"}; first = fill the row that is already there
  QF.row = async (r, first) => {
    let g = dlg(); if (!g) throw Error("no dialog open");
    if (!first || boxes(g).length < 2) {
      clk(btnIn(g, "Add Condition"), "Add Condition"); await sleep(400); g = dlg();
      if (r.j === "OR") { const p = leaf(g, "OR").pop(); clk(p, "OR pill"); await sleep(200); }
    }
    let a = boxes(g);
    const left = L(r.l); await choose(a[a.length - 2], left, left.split(" ")[0]);
    // the operator select = the last one OFFERING the operator (GUIDE UPDATE 2026-12-20: a duration row has a unit select after it)
    if (r.op) { const s = [...dlg().querySelectorAll("select")].filter(x => [...x.options].some(o => o.value === r.op)).pop(); await pickSel(s, r.op, "operator for " + r.l); }
    if (r.dur) {                                                   // "Case 1 Leg N Duration After Entry": a number box + a unit select
      const g = dlg(), box = [...g.querySelectorAll("input")].filter(i => vis(i) && i.type !== "checkbox" && i.placeholder !== "Select an option...").pop();
      await typ(box, r.dur[0], "duration");
      const us = [...g.querySelectorAll("select")].filter(x => [...x.options].some(o => /^minutes?$/i.test(txt(o)) || /^minutes?$/i.test(o.value))).pop();
      const o = us && [...us.options].find(o => new RegExp("^" + r.dur[1] + "$", "i").test(txt(o)) || new RegExp("^" + r.dur[1] + "$", "i").test(o.value));
      if (!o) throw Error("the duration's unit select (hours / minutes / seconds) was not found — set " + r.dur[1] + " by hand");
      await pickSel(us, o.value, "duration unit");
    } else if (r.t) {
      const [h, m, s] = r.t.split(":"), last = re => [...dlg().querySelectorAll("input")].filter(i => lab(i).some(x => re.test(x))).pop();
      await typ(last(/^(hour|hh)$/i), h, "time hour"); await typ(last(/^(minute|mm)$/i), m, "time minute"); await typ(last(/^(second|ss)$/i), s, "time second");
    } else if (r.r != null) {
      a = boxes(dlg()); const R = L(r.r);
      await choose(a[a.length - 1], R, numeric(R) ? R : R.split(" ")[0]);
    }
    return "ok";
  };
  QF.ind = async x => {
    if (dlg()) await closed(dlg(), "previous dialog");
    clk(pageBtns("Add Indicator")[0], "Add Indicator");
    const g = await until(() => { const d = dlg(); return d && inp(d, "Indicator Type") && d; });
    if (!g) throw Error("the Add Indicator dialog did not open");
    const cb = g.querySelector('button[aria-label="Clear indicator type"]'); if (cb) { cb.click(); await sleep(200); }
    await choose(inp(g, "Indicator Type"), x.opt, x.search); await until(() => inp(g, "Name"), 1500); await sleep(120);
    // GUIDE UPDATE 2026-12-20: choosing PV fills Name with "previousValue" a moment later — wait for it, then the name replaces it
    if (x.pv) { await until(() => (inp(g, "Name") || {}).value, 1000); await sleep(80); }
    if (x.chart) clk(btnIn(g, x.chart), "chart " + x.chart);
    await typ(inp(g, "Name"), x.name, "Name");
    for (const [l, v] of Object.entries(x.fields || {})) { const e = inp(g, l); if (!e) throw Error(x.name + ': no field "' + l + '". Fields here: ' + labels(g)); await typ(e, v, l); }
    for (const v of x.sels || []) await pickSel(selBy(g, v), v, x.name);
    if (x.iv) await pickSel(selBy(g, x.iv), x.iv, "Candle Interval");
    if (x.hhmm) {
      const H = inps(g, "Hour"), M = inps(g, "Minute");
      for (let k = 0; k < 2; k++) { await typ(H[k], x.hhmm[k][0], "hour " + (k + 1)); await typ(M[k], x.hhmm[k][1], "minute " + (k + 1)); }
    }
    if (x.pv) { await choose(inp(g, "Indicator Name"), x.pv[0], x.pv[0].split(" ")[0]); await pickSel([...g.querySelectorAll("select")].pop(), String(x.pv[1]), "PV period"); }
    if (x.math) {
      let a = boxes(g); await choose(a[a.length - 2], x.math[0], numeric(x.math[0]) ? x.math[0] : x.math[0].split(" ")[0]);
      await pickSel(selBy(g, "+"), x.math[1], "Math sign");
      a = boxes(g); await choose(a[a.length - 1], x.math[2], numeric(x.math[2]) ? x.math[2] : x.math[2].split(" ")[0]);
    }
    if (x.sig) for (let k = 0; k < x.sig.length; k++) await QF.row(x.sig[k], k === 0);
    if (x.field) {
      await blank(); const c = g.querySelector('button[aria-label="Clear Field"]'); if (c) { c.click(); await sleep(200); }
      await choose(inp(g, "Field"), x.field, x.field.split(" ")[0]);
    }
    await blank();
    if (inp(g, "Name") && inp(g, "Name").value !== x.name) await typ(inp(g, "Name"), x.name, "Name (again — the dialog changed it)");
    clk(btnIn(g, "Save"), "Save"); await closed(g, x.name);
    return "ok " + x.name;
  };
  const legRow = n => {
    const b = D.querySelector('button[aria-label="Delete Leg ' + n + '"]'); let e = b;
    while (e && e.querySelectorAll("select").length < 5) e = e.parentElement;
    return e;
  };
  const toggle = async (row, want, pair) => {
    const els = pair.flatMap(t => leaf(row, t));
    if (els.length !== 1) throw Error("the " + pair.join(" / ") + " toggle shows " + els.length + " labels — set it to " + want + " by hand");
    if (txt(els[0]) !== want) { els[0].click(); await sleep(250); }
    const now = pair.flatMap(t => leaf(row, t)); if (now.length !== 1 || txt(now[0]) !== want) throw Error(pair.join(" / ") + " did not change to " + want);
  };
  QF.fillLeg = async (row, L) => {
    if (!row) throw Error("leg row not found");
    if (L.seg) await pickSel(selBy(row, "future"), L.seg, "segment");
    if (L.exp) await pickSel(selBy(row, "1-weekly"), L.exp, "expiry");
    if (L.mode) { await pickSel(selBy(row, "EquityBasedStrikeIndex-"), L.mode, "strike mode"); await sleep(250); }
    if (L.strike != null) await pickSel(selBy(row, "-30"), L.strike, "strike");
    if (L.prem != null) { const e = inp(row, "Strike Index"); if (!e) throw Error("no Strike Index box after the premium mode. Boxes here: " + labels(row)); await typ(e, L.prem, "premium (Strike Index)"); }
    if (L.item != null) { const s = [...row.querySelectorAll("select")].find(x => { const v = [...x.options].map(o => o.value).filter(Boolean); return v.join() === "0,1"; }); await pickSel(s, L.item, "Item"); }
    if (L.cp) await toggle(row, L.cp, ["CE", "PE"]);
    if (L.side) await toggle(row, L.side, ["Buy", "Sell"]);
    if (L.lots != null) await typ(inp(row, "Lot"), L.lots, "Lot");
    const types = [...row.querySelectorAll("select")].filter(s => [...s.options].some(o => o.value === "Percent-self"));
    if (L.sl) { await pickSel(types[0], L.sl[0], "SL type"); await typ(inp(row, "Stop Loss"), L.sl[1], "Stop Loss"); }
    if (L.tp) { await pickSel(types[1], L.tp[0], "TP type"); await typ(inp(row, "Take Profit"), L.tp[1], "Take Profit"); }
    if (L.trail) {
      const tb = [...row.querySelectorAll("button,[role=button]")].filter(vis).find(b => /^\+?\s*Add$/.test(txt(b))) || leaf(row, "Add")[0] || leaf(row, "+ Add")[0]
        || row.querySelector(".tsl-result");
      clk(tb, "the leg's trailing Add button");
      const g = await until(() => { const d = dlg(); return d && /trailing/i.test(txt(d)) && d; });
      if (!g) throw Error("the Trailing Stop Loss dialog did not open");
      const n = [...g.querySelectorAll("input")].filter(i => vis(i) && i.type !== "checkbox");
      await typ(n[0], L.trail[0], "trailing X"); await typ(n[1], L.trail[1], "trailing Y");
      clk(btnIn(g, "Submit"), "trailing Submit"); await closed(g, "trailing");
      if (!txt(row).includes("X : " + L.trail[0])) throw Error("trailing not shown on the leg");
    }
    return "ok";
  };
  QF.leg = async (n, L) => {
    if (!legRow(n)) { clk(pageBtns("Add Leg")[0], "Add Leg"); await until(() => legRow(n)); }
    await QF.fillLeg(legRow(n), L); return "ok leg " + n;
  };
  const editSignal = async (k, what) => {
    if (dlg()) await closed(dlg(), "previous dialog");
    const b = [...D.querySelectorAll('button[aria-label="Edit signal"]')][k]; clk(b, what + " Edit");
    if (!await until(() => { const d = dlg(); return d && boxes(d).length >= 1; })) throw Error(what + ": the signal dialog did not open");
    return "ok open " + what;
  };
  const saveSignal = async what => { const g = dlg(); await blank(); clk(btnIn(g, "Save"), "Save"); await closed(g, what); return "ok saved " + what; };
  QF.adjAdd = async k => {
    clk(pageBtns("Add Adjustment")[0], "Add Adjustment");
    if (!await until(() => D.querySelectorAll('button[aria-label="Edit signal"]').length >= 3 + k)) throw Error("Adjustment " + (k + 1) + " was not added");
    return "ok adjustment " + (k + 1);
  };
  QF.action = async (k, a) => {
    const actSel = () => [...D.querySelectorAll("select")].filter(s => [...s.options].some(o => o.value === "CloseLeg"));
    const before = new Set(actSel()), dels = () => [...D.querySelectorAll('button[aria-label^="Delete Leg"]')], had = new Set(dels());
    clk(pageBtns("Add/Modify Leg")[k], "Add/Modify Leg of adjustment " + (k + 1));
    const s = await until(() => actSel().find(x => !before.has(x)));
    if (!s) throw Error("no new action row");
    if (a.close) {
      const old = new Set(closeSels());
      await pickSel(s, "CloseLeg", "action");
      const t = await until(() => closeSels().find(x => !old.has(x)), 3000);
      if (!t) throw Error("after Close no leg list appeared — choose the leg to close by hand");
      const n = L(a.close), o = [...t.options].find(x => new RegExp("\\bLeg " + n + "$").test(txt(x))) || [...t.options].find(x => x.value === n && x.value);
      if (!o) throw Error("leg " + n + " is not in the list to close: " + [...t.options].map(txt).filter(Boolean).join(" | "));
      await pickSel(t, o.value, "leg to close"); await sleep(250);
      if (!closeSels().filter(x => !old.has(x)).some(x => x.value === o.value)) throw Error("the leg to close did not stay chosen — choose " + txt(o) + " by hand");
      return "ok close " + txt(o);
    }
    await pickSel(s, "OpenLeg", "action"); await sleep(250);
    const up = x => { while (x && x.querySelectorAll("select").length < 5) x = x.parentElement; return x; };
    // the row may be drawn again after the choice: take the new "Delete Leg n" row, else walk up from the select
    let e = await until(() => { const b = dels().find(x => !had.has(x)); return b ? up(b) : (s.isConnected && up(s)); }, 4000);
    if (!e) throw Error("the opened leg's row was not found");
    const seen = [...((e && txt(e)) || "").matchAll(/Leg\s*(\d+)/g), ...[...((e && e.querySelectorAll("[aria-label]")) || [])].map(b => (b.getAttribute("aria-label") || "").match(/Leg\s*(\d+)/)).filter(Boolean)];
    const no = seen.length ? String(Math.max(...seen.map(m => +m[1]))) : String(a.no);
    if (a.lens) QF.legmap[a.lens] = no;
    await QF.fillLeg(e, a.open); return "ok open Leg " + no + (seen.length ? "" : " (number assumed — check the row's leg number)");
  };
  QF.expiry = async x => {
    const f = [["Trade During Start Hour", x.sh], ["Trade During Start Minute", x.sm], ["Trade During End Hour", x.eh], ["Trade During End Minute", x.em], ["Max Transactions Per Day", x.max]];
    for (const [l, v] of f) await typ(inp(D, l), v, l);
    return "ok expiry";
  };
  QF.check = async () => {
    const t = D.body.innerText, i = t.indexOf("Indicators"), j = t.indexOf("Add Indicator", i);
    const cards = t.slice(i, j), miss = (QF.plan.inds || []).filter(x => x.name && !cards.includes(x.name)).map(x => x.name);
    const k = t.indexOf("Case 1"), e = t.indexOf("Advanced Options", k);
    const noLeg = closeSels().filter(x => !x.value).length;
    return "DATES shown: " + shown() + " (plan " + short(parse(QF.plan.from)) + " To " + short(parse(QF.plan.to)) + ")\nINDICATORS missing: " + (miss.join(", ") || "none") +
      "\nADJUSTMENT legs to close not chosen: " + (noLeg || "none") + "\nCASE:\n" + t.slice(k, e > k ? e : k + 4000).replace(/\n+/g, " · ").slice(0, 5000);
  };

  // ── the plan → steps; QF.next() runs as many as fit in ms and answers short lines ──
  QF.load = p => {
    QF.plan = p; QF.i = 0; const S = QF.steps = [], add = (d, f) => S.push({ d, f });
        add("name", () => QF.name(p.name));
    add("instrument", () => QF.instrument(p.inst));
    (p.feat || []).forEach(f => add("feature " + f, () => QF.feature(f, true)));
    (p.inds || []).forEach((x, k) => add("indicator " + (k + 1) + " " + x.name, () => x.manual ? x.manual : QF.ind(x)));
    (p.legs || []).forEach((L, k) => add("leg " + (k + 1), () => L.manual ? L.manual : QF.leg(k + 1, L)));
    const cond = (k, rows, what) => {
      add(what + " open", () => editSignal(k, what));
      rows.forEach((r, n) => add(what + " row " + (n + 1), () => r.manual ? r.manual : QF.row(r, n === 0)));
      add(what + " save", () => saveSignal(what));
    };
    if ((p.entry || []).length) cond(0, p.entry, "Entry When");
    (p.adj || []).forEach((a, k) => {
      add("adjustment " + (k + 1) + " add", () => QF.adjAdd(k));
      a.acts.forEach(x => add("adjustment " + (k + 1) + " Leg " + x.no, () => x.manual ? x.manual : QF.action(k, x)));
      if (a.when.length) cond(2 + k, a.when, "Adjust When " + (k + 1));
    });
    if ((p.exit || []).length) cond(1, p.exit, "Exit When");
    (p.manual || []).forEach(m => add("by hand", () => m));
    add("expiry", () => QF.expiry(p.exp));
    add("dates", () => QF.dates(p.from, p.to));
    return "QF ready: " + S.length + " steps";
  };
  QF.next = async (ms = 20000) => {
    const t0 = Date.now(), out = [];
    while (QF.i < QF.steps.length && Date.now() - t0 < ms) {
      const s = QF.steps[QF.i];
      try {
        const r = await s.f();
        if (typeof r === "string" && !r.startsWith("ok")) { out.push("MANUAL step " + (QF.i + 1) + " (" + s.d + "): " + L(r) + "  → do it, then await QF.done()"); return out.join("\n"); }
        out.push((QF.i + 1) + " " + r); QF.i++;
      } catch (e) { out.push("ERROR step " + (QF.i + 1) + " (" + s.d + "): " + e.message + "  → fix it, then await QF.done()"); return out.join("\n"); }
    }
    return out.join("\n") + (QF.i >= QF.steps.length ? "\nALL DONE — now await QF.check()" : "\n… " + (QF.steps.length - QF.i) + " steps left: await QF.next()");
  };
  QF.done = () => { QF.i++; return QF.next(); };
  QF.go = n => { QF.i = n - 1; return QF.next(); };
  QF.at = () => (QF.i + 1) + " / " + QF.steps.length + ": " + (QF.steps[QF.i] || {}).d;
})();
