// Lens → Quantman with Claude — the "Copy for Claude" prompt.
// v1 (2026-12-13): a screen guide + a sheet in Qubit's words; the owner's fill of the BN 3N pair quant still took ~150 tool calls, ~55
// screenshots and ~40 zooms. v2 (2026-12-14, owner: "use the HTML or any best way … speed, quality, very very less token usage"): the prompt
// carries a small JavaScript program (qubit-qf.js, QF) and this quant as a plan (quantman.jsx qubitPlan); Claude installs it with one call and
// calls `await QF.next()` until ALL DONE — no screenshots; it works by hand only on a MANUAL / ERROR step, with the short help below.
// What Claude learned on a fill (its "GUIDE UPDATE:" lines) → Claude Code moves it into qubit-qf.js / qubitPlan (Q_IND …) and QM_GUIDE.
import LIB from "./qubit-qf.js?min";          // minified at build time (vite.config.js min-text)

export const QM_GUIDE = {
  version: 5,
  learned: "2026-12-20",
  // only for steps done by hand (the program does the rest)
  text: `- Dates (the last step): the Backtest Duration box shows start / To / end as separate pieces; JavaScript clicks on its menu failed — use
  your own clicks: box → menu Last week / Last month / Last 3 months / Last year / Custom → Custom → Start Date box (a calendar: month select
  "Jan"…"Dec", year select, then the day) → End Date box the same → Apply. The two boxes show DD-MM-YYYY; the main box then DD-Mon-YYYY.
  Picking the Start day leaves the Custom panel open; if the page scrolled, find the panel again before End Date (closing it resets the start).
  Day cells are named like "Choose Tuesday, January 18th, 2022"; the month / year selects take form_input ("Jan", "2022").
  After the Start day the page can scroll: find the End Date box by its text (DD-MM-YYYY, e.g. "18-11-2026"), never by screen position.
  Days after Qubit's latest day are greyed out (on 20 Dec 2026 the latest was 18-Nov-2026) — pick the latest one it allows.
- Closing an indicator dialog without saving asks "Are you sure to close without saving" — Yes / No (No keeps the work). A click to leave a
  box must land INSIDE the dialog (its title or a blank part of it); a click outside opens that question.
- Qubit puts a space before digits in names ("S1 And R1" shows as "S 1 And R 1"; CPR outputs "R 1", "S 1"); the plan already writes them so.
- Qubit numbers the adjustment legs by its own count (e.g. Leg 2, Leg 4, Leg 5, Leg 7): a Close row picks the leg the plan names, by its text.
- Act on the VISIBLE dialog only; refs change when a dialog opens or closes — find them again. Click options by their exact text.
- React boxes: a number / text box = focus, type with the keyboard, click a blank spot in the dialog (Tab can jump into a dropdown).
  Native selects = form_input(ref, VALUE). Searchable boxes = click, type a word, click the option with exactly that text.
- Never take a screenshot to read values: reading input values by JavaScript is blocked — read the cards / case text (await QF.check()).
- Indicator types not filled by the program: Indicator Type → the option named in the step; fields by their labels; Candle Interval values
  "1 minutes" … "1 hours"; Field "Equity Item 1" (default) / "Future Item 1" / "Equity Item 2" / "Future Item 2".
- Transaction Targets: Stop Loss / Take Profit each with a % ₹ Pts toggle and a value box. Daily Targets: Stop Loss / Take Profit in ₹.
- Leg row selects (values): Segment future / option · Expiry 1-weekly 2-weekly 1-monthly 2-monthly · Strike mode EquityBasedStrikeIndex- (Spot
  Based), PremiumBased-Nearest / -GreaterThan / -LesserThan (+ the "Strike Index" box = the premium), IndicatorValueBasedStrikeIndex- · Strike
  -30 … 30 (ITM negative, 0 = ATM) · Item 0 / 1 · SL / TP type Percent-self, Amount-self, Points-self (also Percent- / Points-underlyingSpot).
  Strike mode also offers FutureBasedStrikeIndex-, StrikePrice- and DeltaBased-Nearest / -GreaterThan / -LesserThan; an unlabeled select
  *10 … *500 (values 10 / 20 / 50 / 100 / 500). CE / PE and Buy / Sell are toggles.
- Trailing: tick Features → Trailing Stop Loss, then the leg's "Add" button (Trailing Stop Loss column) → X %, Y % (Book Profit for P1 /
  P2; Clear All) → that dialog's Submit. The leg then shows "X : n  Y : m".
- Fields: one instrument → "Equity" | "Future" | "INDIAVIX"; a pair → "Equity Item 1" / "Future Item 2" …
- PV (Previous Value): Name, "Indicator Name" (searchable; indicator names only, e.g. "Macd"), Period select "1"…"5" — never more than 5
  (the plan already caps and names it "… Prev 5"; NOTES say when Lens read further back). Choosing the type pre-fills Name with
  "previousValue": clear it before typing. Its outputs then appear as "<PV name> <output>", e.g. "PV MACD Macd Histogram".
- Parabolic SAR: Indicator Type "Parabolic SAR"; fields "Start", "Increment", "Max", Candle Interval, Field (default Equity); in conditions it
  is just its name (no output suffix).
- "Case 1 Leg N Duration After Entry" (and After Exit): the operator select (isAbove / isBelow only) comes first, then the right side is a
  number box plus a unit select (hours / minutes / seconds, default minutes).
- Filled by the program with no manual step (seen on fills): Keltner Channel (Length, Atr Length, Multiplier; outputs "Upper" …), Aroon
  ("Aroon Oscillator", "Aroon Up", "Aroon Down"), Williams R, FT ("Fisher", "Trigger"), Chandelier Exit ("Long Stop"), MRC ("R 1" …), EMA, SMA,
  Signal, Parabolic SAR, Don Chian Channel.
- Adjustment "Close": after choosing Close the row is drawn again — then pick the leg in its list ("Case 1 Leg 1"); an empty list = not closed.
- Adjustments: Add Adjustment → its "Edit signal" button → rows; "Add/Modify Leg" → action select OpenLeg / CloseLeg; Close → a select of
  "Case 1 Leg N" (value N). Every action row takes the next leg number.`,
};

export const QM_RULES = `RULES:
- Work only in the Qubit tab open at https://qubit.flattrade.in/runs/new. Never click Live, Deploy or Paper trade; never change account,
  broker or plan settings; never touch other runs.
- Do NOT press the main Submit (it runs the backtest and spends credits) unless the last line says "SUBMIT: yes".
- No screenshots, no zooms, no read_page of the whole page: the program reports what it did. Look at the screen only when a step fails and
  its message does not tell you why (at most one screenshot for that step).
- Unsure about anything, or the same error twice: STOP and ask me.`;

// the take-over prompt for one quant: rules → how to run → the program + this quant's plan → help for MANUAL steps → finish
// the plan without empty fields (fewer tokens to copy)
const planText = p => JSON.stringify(p, (k, v) => (Array.isArray(v) && !v.length) || (v && typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length) ? undefined : v);
export function buildPrompt(name, { plan, notes, pair, cut }, lens) {
  const nums = lens && lens.trades != null
    ? `\n- Only if you pressed Submit: Lens${cut ? ` (to ${cut}, past Qubit's end ${plan.to} — compare roughly)` : " for the same dates"} had ${lens.trades} trades, profit ₹${lens.profit}${lens.max_drawdown != null ? `, max drawdown ₹${lens.max_drawdown}` : ""} — put Qubit's beside them.`
    : "";
  return `Fill this quant in Qubit (Quantman by Flattrade): "${name}". A JavaScript program does the filling — be fast and use few words.

${QM_RULES}

HOW:
1. Run the code block below with the javascript tool, exactly as it is. It answers "QF ready: N steps".
2. Run \`await QF.next()\` again and again until it answers "ALL DONE". Each call works up to 20 s and answers a few short lines. Do not look
   at the page between calls. (If a call times out, use \`await QF.next(8000)\`.)
3. "MANUAL step …" → do just that step by hand (find the element by its label, use the HELP below), then \`await QF.done()\`.
   "ERROR step …" → the message names the field and what exists; fix that one thing by hand, then \`await QF.done()\`. To redo a step
   instead: \`await QF.go(step number)\`. If the page reloaded: run the code block again, then \`await QF.go(step number)\`.
4. \`await QF.check()\` → compare with the plan (names, rows, legs); fix only what differs.
5. Reply in a few lines: done / the steps you did by hand and how / anything left. Then "GUIDE UPDATE:" with only NEW facts (exact labels,
   option texts, select values you saw on MANUAL / ERROR steps).${nums}
${notes.length ? `\nNOTES (nothing to enter):\n${notes.map(n => `- ${n}`).join("\n")}\n` : ""}${pair ? "\nA pair: Required Credits become 10.\n" : ""}
\`\`\`js
${LIB}
QF.load(${planText(plan)});
\`\`\`

HELP for MANUAL steps (v${QM_GUIDE.version}, ${QM_GUIDE.learned}):
${QM_GUIDE.text}

SUBMIT: no   (change to "SUBMIT: yes" to let Claude press Submit after a clean check — 5 credits, 10 for a pair)`;
}
