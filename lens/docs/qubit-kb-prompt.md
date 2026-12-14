# Qubit knowledge-base prompt (one time, for Claude in Chrome)

Owner 2026-12-14: "it was taking multiple pictures again and again … the run took almost 100 screenshots just to fill the data … is it possible to
know the location from the HTML?" — Yes: Claude in Chrome can run JavaScript in the page. This prompt makes it study Qubit's HTML once and
write a tested JavaScript filler (`window.QF`). The owner gives its answer to Claude Code, which stores it in `frontend/src/quantman-guide.js`;
from then on every "Copy for Claude" prompt = that filler + the quant as a few `QF` calls (no screenshots, no searching the screen).

Paste everything below the line into Claude in Chrome, with https://qubit.flattrade.in/runs/new open and signed in.

---

You are going to study the Qubit "new run" page (https://qubit.flattrade.in/runs/new, open in this tab) ONCE, through its HTML, and write a
tested JavaScript library that fills the whole form in a few calls. Later prompts will paste your library and call it, so a quant is filled
in seconds with NO screenshots.

SAFETY (always):
- Never press the main "Submit" button (it runs a backtest and spends credits). Never click Live / Deploy / Paper trade, never change
  account, broker or plan settings, never touch other runs.
- At the end reload the page so nothing you typed stays.

HOW TO WORK (this is the point of the exercise):
- Do NOT take screenshots to find things. Use the javascript tool to read the DOM: for each control return a SHORT text (tag, type, id,
  name, placeholder, aria-label, role, the label text near it, class prefixes such as react-select). Return small strings, not innerHTML
  (big or sensitive-looking results get blocked).
- Take a screenshot only if a JavaScript action did not work and you cannot tell why from the DOM — and say so in the report.
- The page is a React app: setting `.value` alone is ignored. Find what works and use it everywhere, e.g.
  - text / number inputs: the native value setter + an `input` event (bubbles), then blur (`focusout` / Tab);
  - native selects: the native setter + a `change` event;
  - searchable dropdowns (react-select or similar): open the control (mousedown on it), set its inner input + `input` event, wait for the
    menu, click the option whose text matches EXACTLY (mousedown + click on the option element);
  - toggles, checkboxes, AND / OR pills, date-picker days: `click()` on the element found by its text / attribute.
  Check that each value really stays in React's state: re-open the dialog or read the summary card after Save.
- Wait for things with a small helper (poll for a selector / text every 100 ms, max 5 s), never fixed long sleeps.

BUILD `window.QF` with exactly these functions (async; each returns a short "ok …" text with what the page now shows, or throws an Error
naming the field and the reason):
- `QF.dates("2021-12-10", "2026-11-12")` — Backtest Duration, Custom, both dates, Apply. If the end is not allowed, throw and say the latest
  day allowed.
- `QF.name("Run name text")`
- `QF.instrument("Equity & Index", "NIFTY")` — single instrument. Also find out how a pair (two instruments, Item 1 / Item 2) is set and
  give `QF.instruments([...])` if possible.
- `QF.feature("Trailing Stop Loss", true)` (and "Re-Entry", "Re-Execute")
- `QF.indicator({ search: "Aroon", option: "Aroon", name: "Aroon 14 15 Min", fields: { "Period": 30 }, interval: "15 minutes",
  field: "Equity", chart: "Candle" })` — opens Add Indicator, picks the type, sets the name, every field by its LABEL (numbers, selects,
  true / false), the interval, Save; returns the new card's text. Unknown field label → throw with the labels that exist.
- `QF.conditions("entry", [ { left: "Price 15 Min Close", op: "isAbove", right: "Keltner 20 2 15 Min Upper" },
  { join: "AND", left: "Time Of Day", op: "isBelow", right: "14:30:00" } ])` — and `"exit"`; opens Edit, replaces the rows, sets joins,
  Save; returns the case card's text. `left` / `right` are the option texts exactly as the dropdown lists them; a number is typed.
- `QF.leg(1, { expiry: "Current Week", strikeMode: "Premium near", strike: "ATM" | value: 165, cp: "CE", lots: 1, side: "Buy",
  sl: { type: "%", value: 13 }, tp: null, trail: { x: 80, y: 20, bookProfit: null } })` — leg 1 exists; leg 2+ is added.
- `QF.targets({ sl: { type: "%", value: 10 }, tp: null })` (transaction) and `QF.daily({ sl: 5000, tp: null })`
- `QF.expiry({ type: "Intraday", start: "09:20", end: "15:15", maxTx: 3 })`
- `QF.adjustment({ when: [ …rows as in conditions… ], open: [ …leg objects… ], close: [1] })` — if you can.
- `QF.read()` — ONE short text of the whole form: dates, name, instrument, features, every indicator card, entry / exit rows, legs,
  targets, expiry. This is the final check.
Keep the library compact (one block, under ~12 KB) and self-contained.

TEST IT on this sample (then reload the page, do not submit): dates 2022-01-03 → the latest allowed; name "KB Test"; NIFTY; feature
Trailing Stop Loss; indicators RSI 14 (5 minutes), Aroon 30 (15 minutes), CPR (Traditional, Day, narrow 0.2, wide 0.5), MRC (200, 1.2,
2.415, rma, 1 hour), Super Trend 10 / 3 (5 minutes); entry: RSI > 60 AND Aroon oscillator > 50 AND close > CPR R1 AND time < 14:30;
exit: RSI < 40 OR close < Super Trend; leg 1 Current Week, Premium near 165, CE, 1 lot, Buy, SL 13 %, trailing X 80 Y 20; Intraday
09:20 – 15:15, max 3. Run every function, then `QF.read()`, and fix the library until the read-back equals the sample.

ALSO CATALOGUE (by reading the DOM, not screenshots): for EVERY indicator type in Qubit's list — at least Current Candle (and a previous
candle), Keltner, Aroon, Williams R, CPR, CCI, MRC, Fisher, RSI, Chandelier, Super Trend, EMA, SMA, WMA, Hull, MACD, Bollinger, ADX, VWAP,
Stochastic, Stochastic RSI, Parabolic SAR, Half Trend, Ichimoku, Donchian, ATR, ROC, Momentum, TII, MFI, OBV, Yesterday's candle, Candle at
a time, Last N candles, Math, Previous Value, Signal — give: the search word, the exact option text (and which one when several match),
every field label in order with its default and choices, whether it has Candle Interval, and its outputs exactly as the condition dropdown
lists them (e.g. "<Name> Aroon Oscillator", "<Name> R 1"). Also: every operator value, the leg's strike-mode options (what "Premium
lesser" / "Premium greater" mean), Book Profit's fields, Re-Entry's fields, Positional's fields, and how leg values ("Case 1 Leg 1 …") and
true / false items appear in the condition dropdown.

REPLY with ONE block, starting with the line `QUBIT KNOWLEDGE BASE`, containing:
1. PAGE FACTS — the controls you found and how each is set (selectors / attributes / events that work), anything that needs a real click.
2. LIBRARY — the full tested `window.QF` code in one JavaScript code block.
3. CATALOGUE — one line per indicator type: `type | search word | option text | fields (label=default, …) | interval yes/no | outputs`.
4. OTHER — operators, strike modes, Book Profit, Re-Entry, Positional, pairs, adjustments, leg values, true / false items.
5. TEST — the sample's `QF.read()` result, how many tool calls and screenshots the test fill took, and the seconds it took.
6. LIMITS — anything that could not be done by JavaScript, and what to do instead.
