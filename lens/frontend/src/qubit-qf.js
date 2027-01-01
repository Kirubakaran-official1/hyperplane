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
  // the same words written another way ("Number Of StopLoss Trails" / "Number Of Stop Loss Trails"): case and spaces aside, never between two digits
  const flat = s => String(s).toLowerCase().replace(/(\d)\s+(?=\d)/g, "$1_").replace(/\s+/g, "");
  const pickNear = t => { const o = opts().filter(e => flat(txt(e)) === flat(t)); if (o.length !== 1) return false; o[0].click(); return true; };
  const open = async el => { el.focus(); el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); el.click(); await until(() => opts().length, 600); };
  // a searchable box: the option whose text is exactly t (typing `word` first if the list needs it)
  const choose = async (el, t, word) => {
    if (!el) throw Error("no box for " + t);
    await open(el); if (pick(t)) { await sleep(90); return; }
    for (const w of [word, t]) { if (!w) continue; setv(el, String(w)); if (await until(() => pick(t), 900)) { await sleep(90); return; } }
    if (word) { setv(el, String(word)); await until(() => opts().length, 900); if (pickNear(t)) { await sleep(90); return; } }   // else show what the list offers for the first word, for the fix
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
  // GUIDE UPDATE 2026-12-21 (several cases): every page-wide lookup is scoped to the selected case's VISIBLE panel (hidden cases are skipped)
  const closeSels = () => [...D.querySelectorAll("select")].filter(x => vis(x) && [...x.options].some(o => /\bLeg \d+$/.test(txt(o))) && ![...x.options].some(o => o.value === "CloseLeg"));
  const edits = () => [...D.querySelectorAll('button[aria-label="Edit signal"]')].filter(vis);
  const legDels = () => [...D.querySelectorAll('button[aria-label^="Delete Leg"]')].filter(vis);
  // GUIDE UPDATE 2026-12-21: a Close action row has a "Delete Leg" button too — a real leg row is one that is not a Close row
  // (walks up only while the block holds this one "Delete Leg" button — past that it is another row's)
  const isClose = b => { for (let e = b.parentElement; e && e.querySelectorAll('button[aria-label^="Delete Leg"]').length === 1; e = e.parentElement) {
    const s = [...e.querySelectorAll("select")].find(x => [...x.options].some(o => o.value === "CloseLeg")); if (s) return s.value === "CloseLeg"; } return false; };
  const boxes = sc => [...sc.querySelectorAll("input")].filter(i => i.placeholder === "Select an option...");
  const closed = async (g, what) => { if (!await until(() => !dlg() || dlg() !== g, 5000)) throw Error(what + ": the dialog did not close — " + txt(g).slice(0, 160)); await sleep(150); };
  const numeric = v => /^-?[0-9.]+$/.test(String(v));
  const pad = n => String(n).padStart(2, "0");
  const MON = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const short = d => pad(d.getDate()) + "-" + MON[d.getMonth()].slice(0, 3) + "-" + d.getFullYear();
  const parse = s => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };

  const QF = W.QF = { steps: [], i: 0, plan: null, legmap: {} };
  // {L<case>.<Lens leg>} → the leg number Qubit gave that row (read when QF made it), else the plan's expected number
  const L = s => String(s).replace(/\{L([\d.]+)\}/g, (m, n) => QF.legmap[n] || ((QF.plan || {}).legest || {})[n] || n);

  // ── pieces ──
  // the dates are a hand step (the duration menu broke the javascript tool on the owner's run): the box shows start / To / end as pieces
  const DRE = /^\d{2}-[A-Z][a-z]{2}-\d{4}$/;
  const shown = () => [...[...D.querySelectorAll("input")].filter(i => vis(i) && DRE.test(i.value)).map(i => i.value),
    ...[...D.querySelectorAll("*")].filter(e => vis(e) && !e.children.length && DRE.test(txt(e))).map(txt)].slice(0, 2).join(" To ") || "(not found)";
  // GUIDE UPDATE 2026-12-21 (the simple way): Last year sets To = Qubit's latest day; then Custom changes the Start Date only — so only the start is checked
  QF.dates = from => {
    const want = short(parse(from)), now = shown();
    if (now.startsWith(want)) return "ok dates " + now;
    const d = parse(from), dd = pad(d.getDate()) + "-" + pad(d.getMonth() + 1) + "-" + d.getFullYear();
    return "Backtest Duration (your own clicks, not JavaScript): click the duration box → Last year (To becomes Qubit's latest day) → click the box again → Custom → " +
      "change the Start Date only to " + dd + " (year select " + d.getFullYear() + " first, then month select value " + d.getMonth() + " (" + MON[d.getMonth()].slice(0, 3) + "), then the day) → Apply. " +
      "After picking the day the page can scroll: find the date boxes by their DD-MM-YYYY text, never by screen position. The box shows now: " + now;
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
  // GUIDE UPDATE 2026-12-21: a row that failed partway is REUSED on the retry (a second, empty row left behind silently blocks Save): the last row
  // when its left box is empty, or the row this same step added before it failed
  QF.row = async (r, first) => {
    let g = dlg(); if (!g) throw Error("no dialog open");
    let a = boxes(g), li;
    const lastEmpty = !first && a.length >= 2 && !a[a.length - 2].value;
    const mine = !first && QF._row && QF._row.i === QF.i && a[QF._row.k];
    if (first ? a.length >= 2 : (lastEmpty || mine)) li = first ? a.length - 2 : lastEmpty ? a.length - 2 : QF._row.k;
    else {
      clk(btnIn(g, "Add Condition"), "Add Condition"); await sleep(400); g = dlg();
      if (r.j === "OR") { const p = leaf(g, "OR").pop(); clk(p, "OR pill"); await sleep(200); }
      a = boxes(g); li = a.length - 2;
    }
    QF._row = { i: QF.i, k: li };
    const left = L(r.l); await choose(boxes(dlg())[li], left, left.split(" ")[0]);
    // the operator select = the last one OFFERING the operator (GUIDE UPDATE 2026-12-20: a duration row has a unit select after it)
    if (r.op) { const s = [...dlg().querySelectorAll("select")].filter(x => [...x.options].some(o => o.value === r.op)).pop(); await pickSel(s, r.op, "operator for " + r.l); }
    if (r.dur) {                                                   // "Case 1 Leg N Duration After Entry": a number box + a unit select
      const g = dlg(), box = [...g.querySelectorAll("input")].filter(i => vis(i) && i.type !== "checkbox" && i.placeholder !== "Select an option...").pop();
      await typ(box, r.dur[0], "duration");
      const us = [...g.querySelectorAll("select")].filter(x => [...x.options].some(o => /^minutes?$/i.test(txt(o)) || /^minutes?$/i.test(o.value))).pop();
      const ure = new RegExp("^" + r.dur[1].replace(/s$/, "") + "s?$", "i");          // "seconds" / "second", "minutes" / "minute"
      const o = us && [...us.options].find(o => ure.test(txt(o)) || ure.test(o.value));
      if (!o) throw Error("the duration's unit select (hours / minutes / seconds) was not found — set " + r.dur[1] + " by hand");
      await pickSel(us, o.value, "duration unit");
    } else if (r.t) {
      const [h, m, s] = r.t.split(":"), last = re => [...dlg().querySelectorAll("input")].filter(i => lab(i).some(x => re.test(x))).pop();
      await typ(last(/^(hour|hh)$/i), h, "time hour"); await typ(last(/^(minute|mm)$/i), m, "time minute"); await typ(last(/^(second|ss)$/i), s, "time second");
    } else if (r.r != null) {
      a = boxes(dlg()); const R = L(r.r);
      await choose(a[a.length - 1], R, numeric(R) ? R : R.split(" ")[0]);
    }
    QF._row = null;
    return "ok";
  };
  QF.ind = async x => {
    if (dlg()) await closed(dlg(), "previous dialog");
    clk(pageBtns("Add Indicator")[0], "Add Indicator");
    const g = await until(() => { const d = dlg(); return d && inp(d, "Indicator Type") && d; });
    if (!g) throw Error("the Add Indicator dialog did not open");
    const cb = g.querySelector('button[aria-label="Clear indicator type"]'); if (cb) { cb.click(); await sleep(200); }
    try { await choose(inp(g, "Indicator Type"), x.opt, x.search); }
    catch (e) { if (!x.alt) throw e; await choose(inp(g, "Indicator Type"), x.alt, x.search); }          // the other text Qubit uses for it
    await until(() => inp(g, "Name"), 1500); await sleep(120);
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
    if (x.verify) {                                                // GUIDE UPDATE 2026-12-21: Stochastic RSI can keep 14 / 14 / 3 / 3, 5 minutes
      const card = [...D.querySelectorAll("*")].filter(e => vis(e) && !dlg()?.contains(e) && txt(e).includes(x.name) && txt(e).length < 300)
        .sort((a, b) => txt(a).length - txt(b).length).map(txt).find(s => /\d/.test(s.replace(x.name, "")));
      const miss = card ? x.verify.filter(v => !new RegExp("(^|\\D)" + v.replace(".", "\\.") + "(\\D|$)").test(card.replace(x.name, ""))) : [];
      if (miss.length) return x.name + ": the card shows \"" + card + "\" — Qubit may have kept its defaults. Open it, set " +
        Object.entries(x.fields).map(([k, v]) => k + " " + v).join(", ") + (x.iv ? ", Candle Interval " + x.iv : "") + ", Save";
    }
    return "ok " + x.name;
  };
  const rowOf = b => { let e = b; while (e && e.querySelectorAll("select").length < 5) e = e.parentElement; return e; };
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
  // the k-th leg of the selected case (its legs come before its adjustments' rows); Qubit's own number (one count across the run) → legmap[key]
  QF.leg = async (k, Lg, key) => {
    if (dlg()) await closed(dlg(), "previous dialog");
    let b = legDels();
    if (b.length <= k) {
      const had = new Set(b); clk(pageBtns("Add Leg")[0], "Add Leg");
      if (!await until(() => legDels().some(x => !had.has(x)))) throw Error("Add Leg did not add a leg row to this case");
      b = legDels();
    }
    const btn = b[k]; if (!btn) throw Error("leg " + (k + 1) + " of this case not found (" + b.length + " leg rows shown)");
    const no = ((btn.getAttribute("aria-label") || "").match(/(\d+)\s*$/) || [])[1];
    if (key && no) QF.legmap[key] = no;
    await QF.fillLeg(rowOf(btn), Lg); return "ok leg " + (no || k + 1);
  };
  // a case: Case 1 is there; Case N = "Add Case" (never "Copy Case"), wait for its tab, select it
  const caseTab = n => { const e = leaf(D, "Case " + n)[0]; return e && (e.closest("button,[role=tab],[role=button]") || e); };
  QF.case = async n => {
    if (dlg()) await closed(dlg(), "previous dialog");
    let t = caseTab(n);
    if (!t && n > 1) {
      const a = leaf(D, "Add Case")[0] || [...D.querySelectorAll("button,[role=button]")].filter(b => vis(b) && /(^|\s)Add Case$/.test(txt(b)))[0];
      clk(a && (a.closest("button,[role=button]") || a), "Add Case");
      t = await until(() => caseTab(n), 5000);
    }
    if (!t) throw Error("Case " + n + " not found" + (n > 1 ? " after Add Case" : ""));
    t.click(); await sleep(500);
    if (!await until(() => edits().length >= 2, 3000)) throw Error("Case " + n + " was selected but its Entry / Exit boxes are not shown");
    QF.cur = n; return "ok case " + n;
  };
  const editSignal = async (k, what) => {
    if (dlg()) await closed(dlg(), "previous dialog");
    const b = edits()[k]; clk(b, what + " Edit");
    if (!await until(() => { const d = dlg(); return d && boxes(d).length >= 1; })) throw Error(what + ": the signal dialog did not open");
    return "ok open " + what;
  };
  const saveSignal = async what => { const g = dlg(); await blank(); clk(btnIn(g, "Save"), "Save"); await closed(g, what); return "ok saved " + what; };
  QF.adjAdd = async k => {
    clk(pageBtns("Add Adjustment")[0], "Add Adjustment");
    if (!await until(() => edits().length >= 3 + k)) throw Error("Adjustment " + (k + 1) + " was not added");
    return "ok adjustment " + (k + 1);
  };
  QF.action = async (k, a) => {
    const actSel = () => [...D.querySelectorAll("select")].filter(s => vis(s) && [...s.options].some(o => o.value === "CloseLeg"));
    const before = new Set(actSel()), dels = legDels, had = new Set(dels());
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
    if (a.key) QF.legmap[a.key] = no;
    await QF.fillLeg(e, a.open); return "ok open Leg " + no + (seen.length ? "" : " (number assumed — check the row's leg number)");
  };
  QF.expiry = async x => {
    if (x.pos) {                                                   // Positional has no Trade During: the window is in Entry When (Time Of Day rows)
      await typ(inp(D, "Max Transactions Per Day"), x.max, "Max Transactions Per Day");
      return "ok expiry (positional)";
    }
    const f = [["Trade During Start Hour", x.sh], ["Trade During Start Minute", x.sm], ["Trade During End Hour", x.eh], ["Trade During End Minute", x.em], ["Max Transactions Per Day", x.max]];
    for (const [l, v] of f) await typ(inp(D, l), v, l);
    return "ok expiry";
  };
  // GUIDE UPDATE 2026-12-27: the Chrome tool can hold back a long answer as "Cookie/query string data" — so = & ? are left out and the answer is
  // a list of short texts (under 900 characters each), cut at a " · " where there is one
  const parts = a => a.flatMap(s => { const o = []; let r = String(s).replace(/[=&?]/g, " ");
    while (r.length > 880) { const k = r.lastIndexOf(" · ", 880), n = k > 400 ? k : 880; o.push(r.slice(0, n)); r = r.slice(n); }
    return o.concat(r); });
  // owner 2026-12-31: a positional quant without its time rows trades all day — say STOP before anyone presses Submit
  const posCheck = () => {
    const x = QF.plan.exp || {}; if (!x.pos) return [];
    const t = D.body.innerText.replace(/\s+/g, " "), bad = [], want = cases(QF.plan).flatMap(c => (c.entry || []).filter(r => r.l === "Time Of Day" && r.t));
    if (!/Positional/i.test(t)) bad.push("Strategy Type is not Positional");
    for (const w of want) if (!t.includes(w.t)) bad.push("Entry When has no Time Of Day " + (w.op === "isAbove" ? "Is Above " : "Is Below ") + w.t);
    return [bad.length ? "STOP — do NOT submit: " + bad.join("; ") + ". Fix it by hand first." : "TIME WINDOW ok (positional) · read back: On Expiry Day Force Exit At must be " + x.eh + ":" + x.em];
  };
  QF.check = async () => {
    if (QF.busy) return [BUSY()];
    const t0 = D.body.innerText, i = t0.indexOf("Indicators"), j = t0.indexOf("Add Indicator", i);
    const cards = t0.slice(i, j), miss = (QF.plan.inds || []).filter(x => x.name && !cards.replace(/\s+/g, "").includes(x.name.replace(/\s+/g, ""))).map(x => x.name);
    const cs = cases(QF.plan), n = cs.length, out = ["DATES shown: " + shown() + " (plan start " + short(parse(QF.plan.from)) + "; To = Qubit's latest day)",
      "INDICATORS missing: " + (miss.join(", ") || "none"), ...posCheck(), "LEG NUMBERS (case.Lens leg → Qubit): " + (Object.entries(QF.legmap).map(([a, b]) => a + "→" + b).join(" ") || "none read")];
    for (let c = 1; c <= n; c++) {                                 // GUIDE UPDATE 2026-12-21: every case
      if (n > 1) await QF.case(c);
      const t = D.body.innerText, m = t.search(/Copy Case \d+/), k = m >= 0 ? m : t.indexOf("Case " + c), e = t.indexOf("Advanced Options", k);
      const want = cs[c - 1];
      const dl = legDels(), nClose = dl.filter(isClose).length;
      out.push("CASE " + c + ": leg rows " + (dl.length - nClose) + " (plan " + (want.legs || []).length + " + " + (want.adj || []).reduce((s, a) => s + a.acts.filter(x => x.open).length, 0) +
        " opened by adjustments) · close rows " + nClose + " (plan " + (want.adj || []).reduce((s, a) => s + a.acts.filter(x => x.close).length, 0) + ") · adjustments " + Math.max(0, edits().length - 2) + " (plan " + (want.adj || []).length + ") · legs to close not chosen " +
        (closeSels().filter(x => !x.value).length || "none") + "\n" + t.slice(k, e > k ? e : k + 4000).replace(/\n+/g, " · ").slice(0, n > 1 ? 3500 : 5000));
    }
    return parts(out);
  };

  // ── the plan → steps; QF.next() runs as many as fit in ms and answers short lines ──
  const cases = p => p.cases && p.cases.length ? p.cases : [{ entry: p.entry, exit: p.exit, legs: p.legs, adj: p.adj }];
  QF.load = p => {
    QF.plan = p; QF.i = 0; const S = QF.steps = [], add = (d, f) => S.push({ d, f });
        add("name", () => QF.name(p.name));
    add("instrument", () => QF.instrument(p.inst));
    (p.feat || []).forEach(f => add("feature " + f, () => QF.feature(f, true)));
    (p.inds || []).forEach((x, k) => add("indicator " + (k + 1) + " " + x.name, () => x.manual ? x.manual : QF.ind(x)));
    const cond = (k, rows, what) => {
      add(what + " open", () => editSignal(k, what));
      rows.forEach((r, n) => add(what + " row " + (n + 1), () => r.manual ? r.manual : QF.row(r, n === 0)));
      add(what + " save", () => saveSignal(what));
    };
    const cs = cases(p);
    cs.forEach((c, ci) => {                                         // each case: select it → its legs → Entry When → its adjustments → Exit When
      const n = ci + 1, P = cs.length > 1 ? "Case " + n + " " : "";
      if (cs.length > 1) add("case " + n, () => QF.case(n));
      (c.legs || []).forEach((Lg, k) => add(P + "leg " + (k + 1), () => Lg.manual ? Lg.manual : QF.leg(k, Lg, n + "." + (k + 1))));
      if ((c.entry || []).length) cond(0, c.entry, P + "Entry When");
      (c.adj || []).forEach((a, k) => {
        add(P + "adjustment " + (k + 1) + " add", () => QF.adjAdd(k));
        a.acts.forEach(x => add(P + "adjustment " + (k + 1) + " action (Leg " + (x.key ? "{L" + x.key + "}" : x.close ? "close " + x.close : x.no) + ")", () => x.manual ? x.manual : QF.action(k, x)));
        if (a.when.length) cond(2 + k, a.when, P + "Adjust When " + (k + 1));
      });
      if ((c.exit || []).length) cond(1, c.exit, P + "Exit When");
    });
    (p.manual || []).forEach(m => add("by hand", () => m));
    add("expiry", () => QF.expiry(p.exp));
    add("dates", () => QF.dates(p.from));
    return "QF ready: " + S.length + " steps";
  };
  // GUIDE UPDATE 2026-12-21: a call that timed out on Claude's side keeps running in the page — a second call would fill at the same time.
  // So: 15 s a call, and a call refuses to start while another one runs (QF.busy).
  const BUSY = () => "BUSY: a QF call is still running in the page (step " + (QF.i + 1) + ": " + L((QF.steps[QF.i] || {}).d || "") + ") — wait about 15 s, then call the same again";
  QF.next = async (ms = 15000) => {
    if (QF.busy) return BUSY();
    QF.busy = true;
    try { return await run(ms); } finally { QF.busy = false; }
  };
  const run = async ms => {
    const t0 = Date.now(), out = [];
    while (QF.i < QF.steps.length && Date.now() - t0 < ms) {
      const s = QF.steps[QF.i];
      try {
        const r = await s.f();
        if (typeof r === "string" && !r.startsWith("ok")) { out.push("MANUAL step " + (QF.i + 1) + " (" + L(s.d) + "): " + L(r) + "  → do it, then await QF.done()"); return out.join("\n"); }
        out.push((QF.i + 1) + " " + r); QF.i++;
      } catch (e) { out.push("ERROR step " + (QF.i + 1) + " (" + L(s.d) + "): " + e.message + "  → fix it, then await QF.done()"); return out.join("\n"); }
    }
    return out.join("\n") + (QF.i >= QF.steps.length ? "\nALL DONE — now await QF.check()" : "\n… " + (QF.steps.length - QF.i) + " steps left: await QF.next()");
  };
  QF.done = () => { if (QF.busy) return BUSY(); QF.i++; return QF.next(); };
  QF.go = n => { if (QF.busy) return BUSY(); QF.i = n - 1; return QF.next(); };
  QF.at = () => (QF.i + 1) + " / " + QF.steps.length + ": " + L((QF.steps[QF.i] || {}).d || "");
})();
