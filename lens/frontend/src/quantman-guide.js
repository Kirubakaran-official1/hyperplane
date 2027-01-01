// Lens → Quantman with Claude — the "Copy for Claude" prompt.
// v1 (2026-12-13): a screen guide + a sheet in Qubit's words; the owner's fill of the BN 3N pair quant still took ~150 tool calls, ~55
// screenshots and ~40 zooms. v2 (2026-12-14, owner: "use the HTML or any best way … speed, quality, very very less token usage"): the prompt
// carries a small JavaScript program (qubit-qf.js, QF) and this quant as a plan (quantman.jsx qubitPlan); Claude installs it with one call and
// calls `await QF.next()` until ALL DONE — no screenshots; it works by hand only on a MANUAL / ERROR step, with the short help below.
// What Claude learned on a fill (its "GUIDE UPDATE:" lines) → Claude Code moves it into qubit-qf.js / qubitPlan (Q_IND …) and QM_GUIDE.
import LIB from "./qubit-qf.js?min";          // minified at build time (vite.config.js min-text)

export const QM_GUIDE = {
  version: 13,
  learned: "2026-12-31",
  // only for steps done by hand (the program does the rest)
  text: `- Positional (overnight) quants: Expiry shows Strategy Type, Expiry Before (Day), On Expiry Day Force Exit At and Max Transactions Per Day — there
  is NO "Trade During". The entry window is the Time Of Day rows at the end of Entry When; if QF.check() says STOP, never press Submit.
- Several cases: the program fills EVERY case. Qubit shows "Case 1 · add · Add Case" and a "Copy Case 1" button — a new case is Add Case
  (never Copy Case), wait for "Case N", select it. Each case has its own Entry When / Exit When, legs and adjustments; the indicators are one list
  for all cases. Edit signal, Add Leg, Delete Leg N, Add Adjustment and Add/Modify Leg belong to the SELECTED case's visible panel.
- Leg numbers are Qubit's own count PER CASE (Case 2's first leg is "Case 2 Leg 1"; the case's legs, then its adjustment action rows; gaps can
  happen). The program reads each leg's number as it makes the row and uses it for Close actions and "Case N Leg M …" conditions;
  \`await QF.check()\` lists them ("LEG NUMBERS") and counts leg rows and Close rows apart (a Close row has a "Delete Leg" button too).
- Leg conditions ("Case 2 Leg 1 Profit %", "Case 2 Leg 1 Already Exited", "Case N Leg M Duration After Entry") take every operator, Crosses
  Above / Below and Equal Or Above / Below included; only Time Of Day is limited to Equal To / Is Above / Is Below.
- Dates (the last step, your own clicks): duration box → menu Last week / Last month / Last 3 months / Last year / Custom → Last year (its To =
  Qubit's latest day, about a month back: normal) → box again → Custom → Start Date only. form_input works on both selects: YEAR first
  (2017–2026), then month (values 0–11, Nov = 10), then the day cell "Choose Friday, November 1st, 2019" → Apply. After picking a day the
  page can scroll: find the date boxes by their DD-MM-YYYY text, never by screen position.
- A new run starts with one default indicator "Current": one more card than the plan is right. Leave it.
- Qubit adds spaces inside names ("ATRs" → "AT Rs"): compare names without spaces. The plan's names are short on purpose (long ones gave "error
  code=[9999 < 9999]" on Submit) — never lengthen them; if that error still comes: STOP and tell me.
- Volume (MFI, VWAP) needs the future: an index has none in Qubit — keep Field "Future" where the plan says it.
- A condition row that failed partway: the program reuses it on the retry. If Save still does nothing, close the dialog without saving (Yes),
  then \`await QF.go(<that dialog's "open" step>)\`.
- Closing a dialog without saving asks "Are you sure to close without saving" — Yes / No (No keeps the work). A click to leave a box must land
  INSIDE the dialog (its title or a blank part); a click outside opens that question.
- Qubit puts a space before digits in names ("S1" shows as "S 1"; CPR outputs "R 1", "S 1"); the plan already writes them so.
- Time Of Day offers only equalTo / isAbove / isBelow: "at or below T" = isBelow T + 1 second, "at or above T" = isAbove T − 1 second (the plan
  already does it).
- "Case N Leg M Duration After Entry" (and After Exit): the operator select (isAbove / isBelow) comes first, then a number box and a unit select
  (hours / minutes / seconds). "At or below N minutes" is planned as isBelow N × 60 + 1 seconds, "at or above N" as isAbove N × 60 − 1 seconds.
- In a Math item a CPR offers only Pivot, BC, TC, R 1–R 5 and S 1–S 5 (no Width %, no Is Wide / Is Narrow). The plan turns "CPR width below /
  above a number" into a copy of that CPR with Narrow / Wide Range = the number and its "Is Narrow" / "Is Wide" = True in the row (Is Wide /
  Is Narrow exist in the condition list); any other use of the width is built as (TC − BC) ÷ Pivot × 100 in three Math items.
- Signal lists "<CPR> Is Narrow" / "<CPR> Is Wide", Math does not: a flag × value test is planned as a Signal (flag equalTo True AND the value's
  own test, or flag equalTo False OR it). A Signal's output is just its name; a row reads it as equalTo True.
- The calendar shows Saturdays and Sundays as "Not available …"; a weekend start is already moved to the next Monday in the plan.
- Act on the VISIBLE dialog only; refs change when a dialog opens or closes — find them again. Click options by their exact text.
- React boxes: a number / text box = focus, type with the keyboard, click a blank spot in the dialog (Tab can jump into a dropdown).
  Native selects = form_input(ref, VALUE). Searchable boxes = click, type a word, click the option with exactly that text.
- Never take a screenshot to read values: reading input values by JavaScript is blocked — read the cards / case text (await QF.check()).
- Indicator types not filled by the program: Indicator Type → the option named in the step; fields by their labels; Candle Interval values
  "1 minutes" … "1 hours"; Field "Equity Item 1" (default) / "Future Item 1" / "Equity Item 2" / "Future Item 2".
- Filled by the program with no manual step: every indicator Lens and Qubit share, VWAP, Half Trend, ROC, MFI, Last N Candles, Ichimoku Cloud,
  Previous Nth Candle and Moving Average For ATR included.
- Outputs as the condition list shows them ("<name> " + …): Ichimoku Cloud Conversion Line, Base Line, Span A, Span B · Half Trend: Half Trend,
  Atr High, Atr Low, Arrow Up, Arrow Down (no direction) · Last N Candles Highest High, Lowest Low · VWAP Current Day VWAP, Previous Day VWAP
  (a future only, a Price select, no Candle Interval) · Keltner Upper, Basis, Lower · Don Chian Upper, Lower, Basis · Aroon Oscillator (the
  option's text) Aroon Up, Aroon Down, Aroon Oscillator · Super Trend, ROC, MFI, RSI and the averages: just the name.
- Qubit starts with its own defaults (EMA / SMA / WMA / HMA 9, Super Trend 10 · 2, Last N 7, MRC Filter Type superSmoother …): the program always
  types the quant's own numbers.
- Candle patterns (Hammer, Engulfing, Doji …) are in Qubit's list, but Lens has none: never add one, their formulas are not known.
- PV (Previous Value): Period select "1"…"5" only (the plan caps at 5, names it "… Prev 5" and says so in NOTES); choosing PV pre-fills Name
  with "previousValue" — clear it before typing.
- Day candles: Indicator Type has "Previous Day Candle", "Today Candle", "Previous Nth Candle", "Last N Candles", "Entry Candle", "Signal
  Candle". "Previous Day Candle": Name, Chart Type (Candle / Heikin Ashi / Open Interest / Volume), Field — no Days back. "Previous Nth Candle":
  Name, Chart Type, Period, Candle Interval ("1 minutes" … "1 hours", no day), Field. A day candle older than yesterday cannot be made — the plan
  already uses yesterday's and says so in NOTES; never stop to ask about it.
- Stochastic Oscillator: "Period" (Lens's No of candles), "Signal Period", Candle Interval; no smoothing field (Qubit always smooths %K over 3 candles); outputs "<name> K", "<name> D".
- Stochastic RSI: "Rsi Period", "Stochastic Period", "K Period", "D Period", Candle Interval; outputs "<name> K", "<name> D" (no "%"). Qubit can
  keep its defaults (14/14/3/3, 5 minutes) — the program reads the card after Save and asks you to fix it when the numbers differ.
- Parabolic SAR: "Start", "Increment", "Max"; its output is just its name. Don Chian Channel: "Length", "Lag" select (true / false); outputs
  "<name> Upper", "<name> Lower".
- Transaction Targets (per case): Stop Loss / Take Profit each with a % ₹ Pts toggle and a value box. Daily Targets: Stop Loss / Take Profit in ₹.
- Leg row selects (values): Segment future / option · Expiry 1-weekly 2-weekly 1-monthly 2-monthly · Strike mode EquityBasedStrikeIndex- (Spot
  Based), PremiumBased-Nearest / -GreaterThan / -LesserThan (+ the "Strike Index" box = the premium), IndicatorValueBasedStrikeIndex- · Strike
  -30 … 30 (ITM negative, 0 = ATM) · Item 0 / 1 · SL / TP type Percent-self, Amount-self, Points-self. CE / PE and Buy / Sell are toggles.
- Trailing: tick Features → Trailing Stop Loss, then the leg's "Add" button (Trailing Stop Loss column) → X %, Y % → that dialog's Submit. The
  leg then shows "X : n  Y : m".
- Adjustments: Add Adjustment → its "Edit signal" → rows; "Add/Modify Leg" → action select OpenLeg / CloseLeg. Close → the row is drawn
  again, then pick the leg in its list ("Case N Leg M"); an Open action is a full leg (stop loss included).`,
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
2. Run \`await QF.next()\` again and again until it answers "ALL DONE". Each call works up to 15 s and answers a few short lines. Do not look
   at the page between calls. A call that timed out on your side keeps running in the page: wait about 15 s and call again — it answers
   "BUSY" while the first is still running (never two at once).
3. "MANUAL step …" → do just that step by hand (find the element by its label, use the HELP below), then \`await QF.done()\`.
   "ERROR step …" → the message names the field and what exists; fix that one thing by hand, then \`await QF.done()\`. To redo a step
   instead: \`await QF.go(step number)\`. If the page reloaded: run the code block again, then \`await QF.go(step number)\`.
4. \`await QF.check()\` → a list of short texts: every case (legs, adjustments, rows) and the leg numbers; compare with the plan, fix only what differs.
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
