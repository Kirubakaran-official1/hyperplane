# Lens — progress (read at the start of every session, update at the end of every change)

CLAUDE.md = how Lens works (every feature, rule and test). This file = where the work stands now: what is done, what is running,
what is pending, what the owner still has to do. Keep it short: replace old lines, don't pile up history (history lives in CLAUDE.md).

_Last updated: 2027-01-01_

## Where things run
- **Laptop** (development, research): Docker Desktop, Lens at http://127.0.0.1:8081, `lens/.env` has `LENS_HOST=local`,
  `LENS_AUTOLOGIN_AT=off` (Shoonya / Flattrade auto sign-in is production only).
- **Server** (production, live trading): Oracle Always Free, `ubuntu@130.210.46.117`, `~/hyperplane`, https://lens.quantfriday.in.
  Deploy: owner pushes from his PC → on the server `cd ~/hyperplane && git pull && bash lens/deploy/deploy.sh`.
  Before any restart / deploy: no optimization running (Lens → Quants), and not during a market session (lens-live).


## NEXT (owner 2026-12-20: "mutation everywhere at full speed … convert everything to Rust")
- Kernel next steps (each ~9 % now): leg opening (pick memo misses), the row stats, `price` / `leg_value`, the formula maths.

## NEXT (owner 2026-12-15 — plan approved: `C:\Users\Kirubakaran S\.claude\plans\jazzy-chasing-wave.md`, 8 phases; phases 1 + 3–5 (first version) done)
- **Portfolio intelligence — next ideas** (not asked yet): a portfolio-wide fitness inside the genetic mutation (today the finder works pair by
  pair against each reference); automatic pod rules (halve / pause a quant on its own) only if the owner wants them — today alerts only.
- **Adjustment research — next steps** (plan phases 3–5 first version DONE on the laptop, see Done): the playbook items (profit lock / partial
  booking, delta-neutral re-centre on an index move, volatility gate, time stop, hedge on gap — plan §3), the hedge-fund / prop-firm metrics
  (phase 2), the "Work on: Adjustments" switch inside the other searches (phase 7), the new metrics as goals (phase 8). Engine pieces not
  built yet (not needed so far): strike "same as / opposite of leg n", an adjustment running K times, a leg's max hold, a partial-close action.
- **Q550 (laptop) with the corrected Aroon**: the owner likes Q550's result, found with the old (wrong) Aroon. Wanted: a new quant on the
  corrected Aroon that gives the same output as Q550. First find what the Aroon fix changed (CLAUDE.md "aroon"), then re-tune / rebuild.

## Done recently (newest first)
- 2027-01-01 (last) **Delta Exchange India: data, backtests, live trading · linked legs in live close at the next second** (CLAUDE.md, last section). All of this week's work (26 Dec – 1 Jan, every line below marked "NOT on the server") is ON THE SERVER since 19:10 IST, live service restarted too; real one-contract test on Delta passed (15 / 15, ₹0.09); Delta data loads on the server as job 101. OPEN: funding payments are not in the results; the ₹85 rate is the owner's to confirm; SPYBUSD / QQQBUSD weekend minutes not checked; feed quality page shows only the Indian vendors.
- 2027-01-01 (night) **More Qubit rules (second leg, "Immediate" adjustments), old-price trades left out, the fall with trades open** (CLAUDE.md, last section; core 46). Installed on the LAPTOP (back: `lens-api:before48`, `lens-web:before48`), NOT committed, NOT on the server. Folder "Like Qubit · 1 Jan 2027" = fresh copies of the overnight quants + Q352 – 355, Q193. OPEN: old results of quants that buy at 09:16 – 09:17 by premium may hold old-price trades: Copy and edit → run. `adjust_at` and the second-leg rule are backtest / search only (`self.ticks` is off in Lens Live).
- 2027-01-01 (evening) **Q1940 against Qubit: the strike on gap mornings and "Last N candles"** (CLAUDE.md, last section; core 45). Installed on the LAPTOP (back: `lens-api:before47`, `lens-web:before47`). ₹6,79,203 → ₹4,27,154 (Qubit ₹3,94,178) in the copy Q1942. Open: 24 Feb 2022; the owner's other quants that buy by premium at 09:16 or hold "Last N candles" need a fresh copy to get the new numbers.
- 2027-01-01 (later) **Upstox = the third data vendor; an on / off switch for Fyers, Dhan and Upstox on Data login** (CLAUDE.md, last section; core 44). Installed on the LAPTOP (back: `lens-api:before46`, `lens-web:before46`, `hyperplane-backend:before46`, `hyperplane-web:before46`), NOT committed, NOT on the server. Tested with a pretend Upstox only. OPEN, owner: make the 1-year token and paste it on Data login; then confirm the live right of that token and the volume unit on a market day. Live use needs a server deploy AND a live restart. Free Upstox cannot fill 12 – 31 Dec 2026: still Fyers.
- 2027-01-01 **The Queue: "Add to queue?" when a search is running, and the Queue page** (CLAUDE.md, last section; `app/jobqueue.py`, `queue.jsx`). Installed on the LAPTOP (its rollback images are removed), NOT committed, NOT on the server. With it live fault 14 (a paused quant's re-entry watched by nobody) is fixed. Live tests: last night 8,012 of 8,488 (1 fault, 475 not run to the end), those 475 repeated + 1,100 new + all written: all pass (CLAUDE.md).
- 2026-12-31 (night) **Live trading tested in every trade shape; the "Complete test" of a broker account** (CLAUDE.md, last section; `live/fulltest.py`). Thirteen live faults fixed (cover sold back before the sold leg, the same leg sold twice at :59, Stop pressed while the legs go in, the same exit sent twice after a sign-in, a restart that sent out an open trade's bought legs, …). Installed on the LAPTOP (lens-api, lens-web; back: `before44`), NOT committed, NOT on the server: the fixes need a deploy AND a live restart. Results: 8,988 cases with 12 fixes (2 not passed: one real = fault 13, fixed; one the test's own sum); with all 13: 1,500 cases, 11 older sets, 9 Complete test cases pass; the full repeat waits for the charger. Next: owner presses Complete test on the server after the deploy.
- 2026-12-31 (evening) **Searches use only what Quantman has, and read the index, its future or both** (CLAUDE.md, last section; core 43; `engine/lines.py`). Quantman's Stochastic smooths %K over 3 (measured, 5 quants); a held overnight trade is read at 09:15:14; badge "Works in Quantman" + Match Quantman in the builder. Installed on the LAPTOP 31 Dec 11:00 (back: `lens-api:before43`, `lens-web:before43`), not committed, not on the server. Page builds now fail on a missing import (`frontend/check-names.cjs`). OPEN: corrected copies (Match Quantman) of the owner's quants that differ — asked; the 30-minute ADX test in Quantman (owner).
- 2026-12-31 (later) **The backtest and every search work through a minute in Quantman's four steps** (CLAUDE.md, last section; core 42). Installed on the LAPTOP only, not committed, not on the server; live rules unchanged. 22 Quantman exports: 2,597 → 2,983 of 3,874 legs exactly the same; Q1893 46 → 315 of 468. New copies Q1904, Q1905. (Image `before42` removed; one rollback is kept: `before43`.) On the next live deploy: quants with a 3-minute-or-longer candle inside a formula change (tell the owner first).
- 2026-12-31 **An index has no volume: MFI / OBV / VWAP read the future · overnight quants take their time window to Quantman** (CLAUDE.md, last section; core 41, guide v13). Installed on the laptop 31 Dec 00:58 (its rollback images are removed). Corrected copies in the owner's account: Q1889 (of 1874), 1890 (1888), 1891 (1873), 1892 – 1897 (1863 – 1868), 1899 (1885), 1900 (1886 = 1887); 536 cannot be saved (Two-day change % needs an older day candle than Quantman has). NOT committed, NOT on the server. OPEN (asked): trades bought at an earlier day's price at 09:16 (Q1873: ₹3.6 L of ₹6.4 L; CLAUDE.md last section, 4) left out like illiquid ones? · Quantman sells at once when Exit when is already true at the entry; Lens a minute later.
- 2026-12-30 **Mutation of quants like Q1843 on the fast engine · Lens Live: exits in the same second, four faults fixed · the non-correlated finder v2** (CLAUDE.md, last section; core 40). Installed on the laptop; NOT committed, NOT on the server (the live fixes matter there: they need a deploy AND a live restart). Live tests: 858 / 858 written, 300 / 300 account swaps, 500 / 500 plain days, 699 / 700 mixed (the one = a person closing by hand while signed out, the test's rule corrected, replay passes), chaos 3,000 / 3,000, every older suite. Real broker orders are still proven only for buying one option lot. Rollback: images `lens-api:before30`, `lens-web:before28`.
- 2026-12-30 **Drive C of the laptop cleaned (31 → 111 GB free) and kept clean by a daily task** (Hyperplane CLAUDE.md, last section; `deploy/clean-laptop.ps1`). Test images removed; to go back: `lens-api:before28`, `lens-web:before28`. OPEN: shrinking Docker's own file (needs Docker stopped) — asked.
- 2026-12-27 **"Sudden stops" of searches (O3289, O3291, O3237): found and fixed** (CLAUDE.md, last section; core 38): no crash — BTST quants (a Signal beside "minutes from entry") ran on the slow engine, O3237 froze on the "same timeframe" rule; Stop now asks first. O3289's setup 46 s, O3291's 48 s (40,000 settings, live laptop). Installed on the laptop 23:37; NOT committed, NOT on the server. Rollback: images `lens-api:before28`, `lens-web:before28`.
- 2026-12-27 **Folder BTST with two overnight quants from Qubit (laptop, owner)**: Q1839 CE copy-111 — all 68 Qubit trades identical (₹1,95,186), plus 2 only Lens takes (₹1,93,612.50 in all); Q1840 PE copy-27 — 58 of 58 days, 51 identical (₹1,32,999 vs ₹1,27,851). No code changed; how Qubit's clock was written with Lens's settings: CLAUDE.md, last section.
- 2026-12-27 **Index data checked minute by minute (laptop, read-only; scratchpad `gap/chk.py`)**: stored to 11 Dec 2026 — the laptop's Fyers (15-day sign-in) and Dhan (token of 12 Dec) sign-ins have ended. Holes: BANKNIFTY near future 28 Mar – 24 Apr 2024 (17 days; Fyers' continuous series with the force tick, Dhan has no expired futures); SENSEX futures 40 days Aug 2023 – Feb 2024 (first BSE months); SENSEX 10 Dec 2026 options (the expiry day). Never loaded: SENSEX monthly options before 23 Jan 2026 (only each contract's last days), BANKNIFTY weekly options outside Apr – Nov 2024. 27 Dec evening (new Dhan token on the laptop, to 28 Dec 10:28): SENSEX 10 Dec 2026 options filled from Dhan (job 96, 62 contracts ±10, price check 99.92 %; SENSEX blocks rebuilt). Asked Dhan directly: continuous futures at 1 minute = 0 rows (Apr 2024, Sep 2023), SENSEX index 2019 = 0 rows, BANKNIFTY index 7 Mar 2022 = the same 325 minutes as Fyers (not a gap). Dhan does have index minutes and near options for 14 – 24 Dec 2026, but Lens has no loader for new days from Dhan (Fyers Connect does it, ±20). Never import the laptop's market pack on the server while the laptop is behind it (it REPLACES data/market) — use the same buttons on the server.
- 2026-12-27 **Qubit export: CPR Is Narrow / Is Wide × value → a Signal; weekend start → Monday; QF.check() in short texts** (CLAUDE.md, last section; guide v11). lens-web rebuilt on the laptop, not committed / deployed. Q1827 vs Quantman explained there; OPEN: the missing April 2024 BANKNIFTY future (Fyers "Fill the gaps" with the force tick) — asked.
- 2026-12-27 **Up to 1,000 settings in the output, in lists (Requested · Best on unseen days · No recent fade · More profit · Higher Kelly · Less drawdown), and "Remove the unseen fade"** in the setup of every search (CLAUDE.md, last section; core 37). Checked: engine suites, Rust = Python with the option on, option off = every report as before, browser 165 / 165, a list row run as a quant = the same numbers (O3246 row 1 = Q1815). Real searches, 1 lakh, after 1 % slippage (test copies): Q737 now ₹2,73,157 · Kelly 1.70 · fall ₹7,398 · unseen ₹35,267 → with the option (O3246) ₹3,04,889 · 2.23 · ₹4,016 · ₹65,842 (pace 35 → 64 %); Q1795 ₹4,90,457 · 3.10 · ₹9,051 · ₹45,082 → (O3244) ₹5,00,941 · 3.41 · ₹6,350 · ₹72,583 (24 → 40 %). None reached the 80 % rule AND beat the quant in everything, so nothing is "Requested": the owner may want the 80 % lower. On the laptop (images before = lens-api:before27, lens-web:before27), NOT committed, NOT on the server (goes with Change broker + the choosers when the owner says so).
- 2026-12-27 **The two choosers connected** (CLAUDE.md, last section): top = the aim, bottom = conditions that must improve too; "better" only when it holds over the whole period; nothing passes → the closest one with ✓ / ✗. Also: quants with two identical indicators no longer fall back to the slow engine (Q1797 smart search 102 → 56 s, same result). On the laptop, NOT committed, NOT on the server (goes together with Change broker when the owner says so).
- 2026-12-27 **Change broker** for a live portfolio or any chosen quants (CLAUDE.md, last section): only the account changes, compounding goes on; a trade held is booked at the price now and listed in the Inbox to close by hand. Same change fixes the day's profit of overnight trades and of gold / gold mini / zinc. On the laptop, NOT on the server yet; when it goes there, look whether stored `live_dep_days` rows of overnight trades need working out again.
  - Final checks (code as committed next): written cases 506 / 506, random account changes 500 / 500, ordinary days 1,000 / 1,000, chaos 3,000 / 3,000, API + browser tests pass. OPEN: `live_exec_unit.py` (RESTARTS=auto) missed one re-entry ONCE (re_asap, 7 Dec 2026, trade 3 leg 3: never filled, account flat, no wrong order) while many tests ran together; the reason was not printed. 77 repeats on this code and 70+ on the server's code did not show it again (slow / late orders, late order book, frozen program, full processors). Not explained. If a live re-entry is ever missed: look at the account's alerts of that minute first.
- 2026-12-27 **Add / remove quants in a portfolio, saved and live; stopped ones in their own tab** (CLAUDE.md "2026-12-27"): + Add quants on the live portfolio and on the saved one, Remove (stops it, keeps its history), Active / Stopped tabs on the live portfolio, the portfolio list and the Deployments page. On the server since 2026-12-26 23:38 IST.
- 2026-12-26 23:38 IST **Deployed to the server** (owner: "move the code to the production"): 3a4dad0 — the live audit, add / remove quants, the Optimizer's slippage switch; the live service restarted (Saturday). The 5 live quants #84 – #88 (portfolio 216, LP3, Flattrade): 129 trades of 6 months identical on old and new code, rows unchanged, both accounts connected, nothing held. Rollback: images `lens-api:before27dec`, `lens-web:before27dec`, `~/liveold/live_tables_27dec.dump`.
- 2026-12-26 (night) **Lens Live: the full audit** (CLAUDE.md "night, the full audit"): the whole live service tested in a made-up world (NSE + MCX; broker, feed, database, restarts, closing by hand); zombie orders, forgotten stops, lost alerts, a database pause holding up orders and more fixed. old code 1,265 of 1,500 random cases (84 %) → now 402 / 402 written, chaos 3,000 / 3,000, every older suite (only `lfeat` adjust differs = the owner's quick-exit rule); random 50001–60000: 9,996 of 10,000, the 4 failures looked at (two fixed, two = the owner's own opposite position); random 60001–70000 on the final code: 9,998 of 10,000 — 64226 = the owner's own opposite hand position (the known limit), 64592 = the checker's mistake (hand trades that add up to nothing; fixed in world.py), nothing to change in Lens. Laptop only, not committed; lens-live on the server is still the 20 Dec build.
- 2026-12-26 (night) **The Optimizer's comparison shows the quant page's own numbers** (CLAUDE.md "2026-12-26 (night)"): one slippage switch for the whole page (comparison, steps, ranking of 100 rows, Monte Carlo), a winner run as a new quant keeps the old quant's slippage. Laptop only, not committed.
- 2026-12-26 (evening) **Lens Live strengthened for positional trades held over a restart** (CLAUDE.md "2026-12-26 (evening)"): the held position is kept in the database, one stop is back at the trailed level at the next open, gaps / first-minute falls / late sign-in / closing by hand handled; quick exits in live read the minute's close. Two older bugs fixed: a two-leg trade with one leg closed the day before failed every minute; 11 order actions in one second on very large exits. New tests: `positional_restart_unit`, `positional_replay`, `quick_exit_unit`. **Laptop only, not committed: server deploy + lens-live restart wait for the owner's yes** (next session Mon 28 Dec).
- 2026-12-26 12:55 IST **Deployed to the server** (owner: "finally move to the production"): 0920cc9 — Hyperplane + Lens api, web, engine, worker (core 35 on ARM, checked against Python there); everything marked "Laptop only" on 24 – 25 Dec went with it. **lens-live NOT restarted** (still its 20 Dec build): `bash lens/deploy/deploy.sh --live`, only when the owner asks and no trade is open. On a Saturday / Sunday a plain `deploy.sh` restarts lens-live by itself: to leave it alone run its steps without `lens-live`.
- 2026-12-26 **The "not built yet" list** (core v35; CLAUDE.md "2026-12-26"): indicator work of a grid in Rust (MACD grids ~4 × faster, about 8 minutes of testing a crore, scaled from a slice) · slow mutations explained and fixed (trade limit, 3.4 × on the slow case) · worst-year test on every automatic pick · **Step by step** tick box (tuning and new ideas in turn; off by default) · Premium Finder "Your share of the market's volume" · Copy for Claude follows Qubit's own indicator list. Hidden-years exam from fresh quants (10 cases, then 8 more): all ways lose far less than the start, none makes money in total; step by step = more years up and fewer indicators, not more profit.
- 2026-12-25 (late) **Account → Change authenticator** (password → QR / key → first code; other devices signed out; `user.sh key` still wins as the rescue). Laptop only: the server gets it with the next deploy.
- 2026-12-25 (late) **"I choose the numbers" 3 – 17× faster, results identical** (core v34): most stored grids now 30,000 – 1,50,000 settings a second (1 crore in ~1 – 6 minutes, scaled from slices; no 1-crore run made). MACD-type grids ~11,000 a second (~15 minutes a crore): next = working out indicator variants in Rust. Trailing X × Y grids no longer fall back to the slow engine; runs start at once after an engine restart (the lot-size download has its own process). Installed on the laptop, NOT committed, not on the server.
- 2026-12-25 (night) **Deep research's 1-crore error fixed; "More indicators" tick box; the mutation's clean-up** — a condition is removed only when the quant loses nothing without it (owner's rule), so the indicator count can stay above the quant's own (BANKNIFTY 45 → 44 at a 40,000 budget, quant now 32). No 1-crore run was made (owner's wish). Safety suites pass (outdated as before: better_unit 2, opt_unit 1). Laptop only, NOT committed.
- 2026-12-25 (later) **Genetic mutation faster, the same results** (phase 1 of `stepped-fast-search.md`): idle helpers' memory, quick tests on Rust, a stored library of indicators and formulas, the adjustment research back on Rust. Laptop: mutation 10 L 11 min 47 s → ~2 min, 1 Cr 9 min 7 s; genetic optimization 10 L 8 min 4 s → 2 min 53 s, 1 Cr 6 min 30 s. Every safety suite passes (outdated as before: better_unit 2, opt_unit 1; genmut_unit's message check when the search is too quick). NOT committed, not on the server. The new "pass-all" search (phases 3 – 4) was built and tested but is NOT switched on: good on unseen days for BANKNIFTY, a loss on NIFTY, about even or worse on CRUDEOIL (CLAUDE.md, same date). Deep research judged on two hidden years: 3 of 12 quants made money as it is, 5 of 12 with the pass-all search (it won 2026, not 2025) → not added; one hidden year does not predict the next (CLAUDE.md). Still open: better quants on every script; Deep research and adjustments at 1 Cr.
- 2026-12-25 **Premium Finder app** (side menu, `/premium`): every script with options (indices, stocks, commodities; filters + search) with its best premium for weekly CE / PE and monthly CE / PE (monthly only where that is all there is; ended expiries marked), refreshed by one shared job after every data update; a Premium Finder form (script, CE / PE / both, weekly / monthly, automatic or from / to / step up to 200 premiums, lots, buy / sell); a report with four hover graphs (lots filling · moves with index and futures · up vs down per 100 points · where the liquidity lies) and every premium side by side. Same Rust scan; balanced (geometric) score; MCX volume read as lots. Laptop only. Open questions: remove the per-quant finder from the Optimizer? deploy?
- 2026-12-25 (later) **Premium Finder: the most liquid premium is the best** — profit / value removed from both finders (the app and the Optimizer's per-quant one); the best = the most liquid premium that tracks the index and does not hunt the stop loss (lots in an average minute, straight scale); BANKNIFTY weekly shows "No weekly now · stopped Nov 2024" (no best premium); table padding fixed; reports open full page. Laptop only.
- 2026-12-25 (later) **Per-quant Premium Finder removed from the Optimizer** (owner: yes) — the Premium Finder app is the one place; new per-quant runs refused, older ones still open. Laptop only. Still open: deploy + live restart (owner: later).
- 2026-12-25 (later) **Premium Finder: the best point** — the cheapest premium that fills your lots within 10 % of the fastest fill time (BANKNIFTY monthly 100 lots: CE ₹525 in 2 min 3 s, PE ₹500 in 2 min 4 s, was ₹750); fill time shown on every cell and in the report. Laptop only.
- 2026-12-24 **Premium Finder round 4**: the pick no longer favours the dearest premium (O2923 BANKNIFTY ₹600 – 700 → ₹320). Rust core v33 scans every stored strike and minute of each expiry (lots a minute, minutes traded, tracking vs index AND futures, falls ÷ rises = stop hunting, OI, by premium and by ITM / ATM / OTM); four marks on fixed scales (fills · tracks · stop hunting · ₹ per ₹100 of premium + profit ÷ worst fall). Page: best card with ✓ / ✗ checklist, one comparison table, one "where the liquidity lies" chart, the rest folded. Laptop only.
- 2026-12-24 **Premium Finder round 3**: CE or PE chosen first (a straddle's legs searched apart); deep search on every stored expiry over all its stored days; one best premium + expiry at the top, best now vs best over all history, best premium by year. Laptop only (not on the server yet).
- 2026-12-24 22:20 IST **Deployed to the server** (owner: "move all the code to production"): 8690900 — Hyperplane + Lens (api, web, engine, worker; Rust core 32 on ARM; access manager tables seeded; route audits 0 without a check). **lens-live still on its old version** (market-hours rule) — `bash lens/deploy/deploy.sh --live` outside the sessions.
- 2026-12-24 **Premium Finder round 2**: per premium the fill speed (seconds to fill your quantity), how closely it follows the index (correlation, ₹ per 100 points with / against, late %, stuck minutes), stop-loss hits and early stops (premium ran ahead of the index), the best premium of each month + the latest 1 / 3 / 6 months; five chart tabs; hover a premium for its numbers, a best / worst stats line above each chart. Laptop only.
- 2026-12-24 **Adjustments read a leg's profit inside the minute, like Qubit** (the minute's low for "profit % ≤", its high for "≥", exit at that price; indicators of the last closed minute): Q795 ₹5,09,001 → ₹4,63,698 vs Qubit ₹4,54,371, quick exits identical. Rust core v32 = Python; Quantman comparisons unchanged. Premium Finder NaN fix (MCX). Open: Qubit's 15-second close of the added PE leg (needs Qubit's CPR value for 13 Dec 2021). Laptop only.
- 2026-12-24 **Premium Finder** (Optimizer → How to optimize): backtests one option leg at every premium you give, reads each trade's contract minute by minute (filled in your minute, traded while held, depth, OI) → a liquidity score, the profit after a thin-trading cost, on the whole period and the latest 6 months → the recommended premium, "Use ₹X as a new quant". Laptop only.
- 2026-12-24 **Manual optimizer: numbers a leg does not have yet** — every leg's (and adjustment leg's) stop loss / take profit / trailing X·Y, the trade's and the day's targets are offered even when the quant has none ("not set"); the search adds them in a copy, your quant as it is stays the comparison. Laptop only.
- 2026-12-24 **Lens access manager + Data login in Lens**: Hyperplane ⚙ Admin → Lens admin → **Access manager** (Permission manager · Permissions ↔ Roles · Roles ↔ Users, the same screens as Hyperplane's) over Lens's own pages; roles Admin / Trader / Member seeded from each person's lens/.env role (starting role only); every Lens API checks the page's permission. **Data login** page in Lens (Fyers + Dhan, the admin's connection, phone friendly) only for holders of "Open Data login" (Admin). Laptop only.
- 2026-12-23 **Live quant page**: "Backtest quant" → **Parent quant**; **Backtest** (and each version's Backtest) opens the full quant builder with the live strategy — add to it or Run backtest as it is (a new quant). Laptop only.
- 2026-12-23 **Profit-funded uses 100 / 90 / 80 / 70 % or your own % of the profit** right on the Compare screen — saved on the portfolio, used by later analyses, Re-analyse and live auto-compound; **Edit a copy** opens Build your own with the default's exact plan (its %) and tests it at once (= the card). Rules stay in How it works. Laptop only.
- 2026-12-23 **Copy between Lenses** (laptop → server): Copy portfolio (text) and Export / Import (a file with every quant, portfolio and the optimizations); the importing Lens re-runs every copied quant's backtest by itself (two at a time) and then analyses the portfolio; optimizations come as they are, marked "Tested on the laptop · copied here"; compound strategies + money per lot kept, nothing live copied. Laptop only, not on the server yet.
- 2026-12-22 "Most lots per live quant" is an admin setting (Hyperplane admin → Lens → Live feeds), default 1,000, per live quant.
- 2026-12-22 Compounding: no lot ceiling in the backtest, Profit-funded "Use of the profit" %, Edit a copy of Safe / Balanced / Aggressive /
  Profit-funded, "My amount per lot" in the Lots table (used by every compounding). Live still 1,000 lots a deployment.
- 2026-12-21 Day candle = yesterday only (Quantman parity): Lens no longer saves a day candle older than yesterday, "Two-day change %" removed,
  the Qubit plan uses yesterday's with a NOTES line instead of stopping. Running quants / live unchanged.
- 2026-12-21 **Stuck-job guard**: a search with no CPU for 20 minutes ends itself (failed, plain message); O2080 (Q804) was stuck on memory and stopped by hand; the Rust refusal now names its value.
- 2026-12-21 **Build in Quantman manual steps** written from the same plan Claude fills: every fix in both, names without symbols.
- 2026-12-21 **Copy for Claude v8**: CPR width rows → a CPR copy's Is Narrow / Is Wide (Qubit's Math has no width); at-or duration rows in seconds ± 1.
- 2026-12-21 **View details on every live quant**: the backtest quant's window + a Live settings card (mode, account, lots, NRML / MIS, entry timing, buffers …); versions show their own settings.
- 2026-12-21 **Entry timing :59** is the default for every quant; all existing live quants (running ones too) set to :59, each as a version.
- 2026-12-21 **Live quants**: each deployment its own quant L<id> with versions — edit settings (lots, mode, NRML / MIS, buffers) and the strategy (the builder) while stopped, every change a version, go to any version, backtest any version, copy; live portfolio settings for all. Existing deployments converted in place.
- 2026-12-21 **Copy for Claude v7**: leg numbers per case, leg / close rows counted apart in QF.check, one QF call at a time (BUSY), 15 s a call.
- 2026-12-22 **Adjustment research quality + wider mutation, Qubit-only genes**: a change must act on ≥ max(8, 5 %) ranked trades (ready-made, mutation and the final pick), ≤ 3 added conditions each earning its place, genes screened by how they split the trades your adjustment helped / hurt, a pool of 369 incl. more RSI / ADX / CCI settings × 1 – 60 min and Fibonacci / Camarilla CPR, only genes Qubit fills by itself. Q794 scaling ₹3.95 L → ₹4.05 L; every pick 0 STOP / 0 manual in Qubit. Laptop only.
- 2026-12-22 **Adjustment research senses your own second exit**: an adjustment closing your legs on indicators / Signals while the case has its own Exit when = your quick / second exit (tuned, or a ready-made one tried INSTEAD of it) — Q736 → Q737 had a "Quick exit" stacked beside "Adjustment 1". 99 of the owner's adjustments re-filed; square-offs and linked closes stay your exit.
- 2026-12-21 **Copy for Claude (Qubit) — every case**: the plan and QF fill every case with its own legs and adjustments (Add Case, Qubit's own leg numbers), guide v6 (Stochastic / Stochastic RSI filled, Time Of Day ± 1 s, dates the simple way, row recovery).
- 2026-12-21 **Live portfolio round 3**: auto-compound on the live page with its rules ✓/✗ and values, compound / de-compound counts and transactions, warnings on type changes, compounding tied to one live copy (its total profit only); every quant's transactions + charts on the page; every live order NRML. Open question to the owner: 1-lot quants and the size going to 0× after one brake.
- 2026-12-21 **Live portfolios round 2**: portfolio page without live info, deploy many times (Paper / Shadow / Live real orders), each live portfolio one row in Live → Deployments (opens to its quants, Pause / Resume / Stop all), single-quant Pause / Stop, auto-compound on the live page.
- 2026-12-20 **Live portfolios** (Live → Portfolios): every Move to live is its own live copy (mode, account) — several copies of one portfolio; group pause / resume / stop / start, mode change when stopped, delete; detail page with P&L, drawdown cycles, per-quant filter. **Order manager**: ≤ 10 orders a second on every path incl. Close everything; orders above the freeze quantity split into whole-lot orders below it (MCX freeze fixed to the broker's units). Old orders/noren/manual/shadow unit tests to update (pre-existing).
- 2026-12-19 **Adjustment Research mutation on Rust** (adjplan.py, core 31: adjustment gates + switched-off terms): 10 lakh 40 min → ~6 min;
  40 random candidates must equal the Python engine before Rust is used. 1 crore ≈ 1 h — the kernel per backtest is the next step.
- 2026-12-18 **Portfolio manager round 11**: profit-funded compounding with de-compounding (Python + Rust bit for bit, research genomes, live with
  its ladder of lots), the analysis's Profit-funded row, compounding from the Lots table (Re-analyse for these lots), saved compound strategies
  (open / use / rename / duplicate / delete), old research deletable, research depths 1 L – 1 Cr, compound / de-compound wording, modern controls.
  Then: the market fill removed from compounding (every quant × the size), the research only profit-funded with conditions, and the deep
  search in rounds (fresh + mutate again + optimize, many concepts kept) — portfolio 60: ₹3.91 Cr vs ₹2.52 Cr, a smaller worst fall, safe.
  Then: the compounding transaction table, View details / How it works, research kind + Improve which one, Compare rebuilt as cards + one chart + tabs.
  Then: profit-funded size = account ÷ the page's “Money you need”; no 20× top (1,000 lots a deployment is the limit); every rule listed with ₹.
- 2026-12-18 **Portfolio manager round 10**: the deep portfolio research (which of all your quants + lots, to 1 crore on Rust, with a fair unseen-days
  proof); compounding grows every quant the same way (the mix never bends); the live compounder counts every trading day; the account Kelly that
  does not move with size; a 3-year forward stress test with fades (42 checks) and a live forward on the simulated broker.
- 2026-12-18 **Portfolio manager round 9**: the compound strategy as a quant on the P&L — any indicator against any other, Math, days ago; the research
  on Rust to 1 crore (a library of ~3,000 conditions worked out once, genomes combined), aim Safest (less fall, Kelly not lower, ends higher), the
  7-line historical proof, Improve my strategy, and the compounding fade monitor (backtest + live Inbox alerts; runs in lens-worker).
- 2026-12-18 **Portfolio manager round 8**: the compound strategy on Rust (comp.rs, bit for bit = Python, ~140× faster) with any close-price
  indicator (20 kinds); the compound research (research → mutation → optimize → checked on unseen days), kept against the P&L it was made on
  (a changed P&L asks for a new one); Compare tab — every way on one chart and each way's result like a quant's, lots of each quant in whole lots.
- 2026-12-18 **Portfolio manager round 7**: the order manager 10 orders a second per broker account (one queue each, multi-tenant); "Money you
  need" (in trades + drawdown money + buffer, each quant's money and fall); your compound STRATEGY — EMA / SMA / RSI / ATR / ADX and more on the
  account's own curve decide the steps, the floor and cushion always on; tested, saved, "My strategy" live. Needs `deploy.sh --live`.
- 2026-12-18 **Portfolio manager round 6**: one "Grow the size" card (compounding + scaling + the trap + the evidence), "Safe can't start" said
  plainly, the playbook card gone (winners in Lens recommends), the deploy pop-up fixed, market share per order under Advanced, the order
  manager's account caps grow with the deployments (8 orders a second, one queue per account). Needs `deploy.sh --live` for lens-live.
- 2026-12-17 **Portfolio manager round 5 — auto-compounding**: Deploy at the top (Paper / Live, the lots on the page, Auto-compound Safe /
  Balanced / Aggressive); the compounder = one tested rule (profit only, a brake, a protected floor, up only at a new high) for the history,
  1,000 made-up years and live; the live portfolio card (P&L, lots, the compounder's state). Tests: pfcomp_unit 29, pfcomp_live_unit 10.
- 2026-12-17 **Portfolio manager round 4 — When to scale up**: what came after each state of the profit curve (more than luck or not), scaling
  rules tested on unseen days (earn your way up, the curve's trend, compounding, the hot-streak trap), today's step + the next, live steps in the
  Inbox only when live matches the backtest; slippage / shared capital follow at once (one "Find the best lots" button), a quant's own slippage,
  cleaner buttons. Tests: pf_ui 44, pfscale_watch_unit 4.
- 2026-12-17 **Portfolio manager round 3**: "Lens recommends" (the actions with their ₹), the playbook (volatility sizing, drawdown brake,
  equity-curve switch, lots by market, risk budgeting, compounding — each tested on days it never saw, only winners suggested), long + short on
  one capital, slippage, "Build a new quant for this portfolio" (the finder away from the whole portfolio), Move to live at the lots on the
  page, faster (Rust batches, cached market limits; core 26). Tests: pf_unit 43, pf_ui 37.
- 2026-12-17 **Portfolio intelligence steps 2 – 4**: the auto search over every other finished quant (best lots each, the best set, Add); where it
  loses (kind of market day, worst months and who lost); Move to live (one deployment per quant at its lots, Paper / Live / Shadow; lots up to
  1,000); the live watch in the Inbox at each close (a quant past its backtest's fall, fading, the portfolio at 50 % / 100 % of its drawdown);
  "Find a quant this portfolio needs" (the non-correlated finder against the portfolio's quants). Tests: pf_unit 37, pfwatch_unit 14, pf_ui 42.
- 2026-12-17 **Portfolio manager rebuilt — portfolio intelligence, step 1**: a Rust lot search (1 crore combinations in ~7 s per mode, core
  VERSION 25) for 7 goals (Balanced, Best Kelly, Steadiest, Lowest volatility, Least drawdown, Most diversified, Fewest losing months) on the
  real history + 48 made-up ones, the lots blended across them, tested on days they never saw; within / without the market's fill; each
  quant's luck check, fading test and market. New page: goals → headline → charts → months → statistics → lots (editable, Make these my
  lots) → unseen days → correlation → transactions; the AI summaries and the old optimizer gone. Tests: pf_unit 32, pf_ui 30.
- 2026-12-16 **Notification control centre** (Account menu): everyday kinds + every failure on its own row (Inbox / phone / ring), switches that really stop the notice; nothing moves to Reviewed by itself (resolved notices wait for you); tabs Action · Trades · Updates (research) · Reviewed; swipe / next on a phone (Lens + Hyperplane).
- 2026-12-16 **Second script for every research** (genetic optimization, mutation, adjustment research's Mutation, the finder, the LENS Agent): "+ Add a second script" — the parent index first, any index (spot / futures, explained), stock (spot only) or commodity; spot / futures as tick boxes (a stock: spot only), a 0 – 40 % share of the conditions (entry, exit, adjustments) instead of a count, each kept only when it helps; NSE and MCX never mixed; the research period cut to where its data is complete (SENSEX futures: from 15 Dec 2023 + 40 days). Core VERSION 24. Every result run as a new quant = the report.
- 2026-12-16 **New official Lens logo** = the owner's own picture (`frontend/public/brand/lens-logo.png`, unchanged; icons only resized): side menu, sign-in, tab icon, app icons, Hyperplane's Lens admin mark, the Android app 1.0.1 (install the update from Mobile app). Only the status-bar notification icon stays a white outline (Android's rule).
- 2026-12-15 **New Dashboard** (risk-adjusted best quants, quality grades, needs-you, brokers, live today, research activity), Inbox **Remind me**, a phone tap opens **that deployment**, **Notification settings** (which failures ring, per-deployment switches). NEXT: the app-wide institutional UI pass, screen by screen with screenshots.
- 2026-12-15 **Ring only for** live trade failures, broker failures and legs out of control (never Paper / Shadow / data / system); Account → Phone notifications → **Test the ring**. Test 18.
- 2026-12-15 **Lens Android app (APK)**: a real app like Hyperplane's — `bash lens/deploy/android/build-apk.sh`; Download for Android in Mobile app; urgent notices ring until opened. Owner: BACK UP secrets/android/lens.keystore + lens-keystore.pass.
- 2026-12-15 **Failures ring like a call**: urgent notices (safety / broker / data / system) stay on screen and vibrate like a call; the APK (waiting for the owner's Firebase file) will ring until opened.
- 2026-12-15 **Lens Inbox = Hyperplane's Inbox** (three panes, Action · Updates · Done, groups, status flow, Mark done / Reopen). Test 27.
- 2026-12-15 **Lens on the phone (Phase 3a)**: installable (Android Install app / iPhone Add to Home Screen), phone notifications for every Inbox notice (Web Push, per category), Account → Phone notifications, Mobile app pop-up. Tests: push 16, browser 19. **3b (APK like Hyperplane's) waits for the owner's Firebase file** for `in.quantfriday.lens`.
- 2026-12-15 **Lens Inbox (Phase 2)**: every Live / Paper trade with P&L, orders & safety, broker sign-in reminders 08:00 – 09:30 every 15 min (until signed in), Fyers / Dhan data sign-in (admins), research and system notices; a Notifications bell on each deployment; Telegram only for the admin's own and system alerts. Tests: unit 22, browser 23.
- 2026-12-15 **Lens sign-in + privacy (Phase 1 of the Inbox / phone-app plan)**: people only from lens/.env (`bash lens/deploy/user.sh add …`), password + authenticator code, no sign-up, no Open Lens; devices with Sign out; template knowledge per person; row-level security for every signed-in request. Tests: sign-in 37, privacy 14, smoke 25, browser 13. NEXT: Phase 2 Inbox + reminders, Phase 3 phone app.
- 2026-12-15 **Lens admin**: switching prices Fyers ↔ Dhan now asks in a pop-up first; Upstox removed (tab, routes, code); tabs renamed **Fyers login** / **Dhan login**.
- 2026-12-15 **Streaming reliability charts** (Hyperplane ⚙ Admin → Lens admin → Live feeds): every minute of each connected feed (Fyers, Dhan) is recorded — connected, prices, delay, gaps; a 30-day line per feed and a day view (minute strip + delay + the times not fine). Fills from the next lens-live start (`deploy.sh --live` after the close). Tests: feedlog 11, hub 11, browser 26.
- 2026-12-15 **Timeframe rule**: a check box "Keep most indicators on one timeframe" + a slider (80 % default) in the template card, the genetic optimization, the genetic mutation and the adjustment research — every quant handed back keeps at least that share on one interval (or the starting quant's own share if it mixes more); the template maker composes per interval. Unticked = as before. Tests: tf_unit (all modes), tf_ui 35/35.
- 2026-12-15 **Aroon = Quantman's** (the last n candles ÷ n − 1): found from Qubit's export of Q648 (the reverse CE's 30-min Aroon exit 30 min late in Lens, 12 of 12 fixed); Q550 vs Quantman identical 110 → 114, Lens-only 15 → 6. Aroon quants: Copy and edit → run for new numbers.
- 2026-12-15 **Qubit fill**: Donchian Channel filled by itself, names spaced as Qubit shows them ("S 1 And R 1"), the guide updated from the extension's Q648 fill (0 hand steps on Q648 now).
- 2026-12-15 **Brokers → Validate**: the funds line adds the money added today (Shoonya's pay-in) — "₹1,000.00 available (opening cash ₹500.00 + added today ₹500.00)".
- 2026-12-15 **Adjustment research, round 3**: it reads your own adjustments (Q193: Adjustment 1 = your exit, left alone; 2 + 3 = your
  reverse trade) and works on them — tunes them, tries each ready-made one INSTEAD of yours, never a second on top; "a reverse trade only after
  your trade closes — the same money" (default) or also while open; Optimization = the real genetic optimization on the adjustments (all its
  options), Mutation = any number of indicator / Math conditions on when an adjustment opens and new exits for its legs; one budget; the
  result is the optimizer's own page + what the adjustment legs did. Tests: struct 45, unit 97, Qubit 138 / 0 STOP / 0 manual, browser 43.
- 2026-12-15 **Live: a refused entry no longer stops the day** (laptop, not deployed — lens-live + lens-web): the broker refusing a trade's
  entry (e.g. margin) drops that signal minute — no phantom "leg entered", P&L or Square off — and the quant looks for its next entry from the
  next minute — the trade stays in Transactions as **Not placed** with the broker's words (never open, no P&L, no Square off); the day stops only for a stuck leg, an adjustment leg, a halted account, an order in doubt, or 5 refused entries a day (reason
  in words). Entry refusals are not retried and no longer stop the account (no Resume). × on the run page's alerts / day-stop note. Tests:
  entryfail_unit, regression 1,500 / 1,500 (E74 / E75 new), chaos 5,000 / 5,000, live units, dismiss_ui.
- 2026-12-15 **Adjustment research, round 2** (laptop only, not deployed): budget up to **1 crore** (more values of each number, closer
  together); **After the ready-made search: Optimization** (removes adjustment conditions that do not help + unused indicators, tunes every
  adjustment number) or **Mutation** (adds up to 3 indicator conditions, with or without Math, by a genetic search); report cards **What the
  optimization / mutation did**, **What each adjustment did** (trades acted on, legs won / lost, biggest loss … for the final and each family),
  **Other good choices** (your quant + 10, Kelly, Win %, unseen, Run ↗), numbers tried. Engine = the Optimizer's Rust sweep. Qubit: every
  output plans (332 checked, 0 stops; Mutation leaves out the 6 genes Qubit cannot take). Tests: fit, unit py + core, recover, Qubit, browser 30.
- 2026-12-15 **Adjustment research** (laptop only, not deployed): Optimizer → How to optimize → **Adjustment research**; result page buttons
  **Find a reverse trade** / **Find an adjustment**. The quant stays as it is; ready-made adjustments are added and only their numbers searched
  on the Rust sweep (each family's share of the budget; then the winners all together). Families: reverse trade (keep + hedge ATM / OTM 1,
  flip, after the stop loss, after the leg closes when the trend turns — the owner's own idea), quick exit, scaling (add / pyramid; a
  writer's trend-side buy), straddle / strangle repair (re-centre, roll, close the other side, wing). Report: verdict, both curves, profit
  added, drawdown removed, rescued trades, money by the adjustment legs, helped / hurt, worst days, every template tried. Checks: Rust =
  Python on all 19 templates trade for trade, a minute-by-minute hand replay of the reverse trade, the sweep's own check, recovery test on
  Q193 without its reverse leg (found ₹2,85,410 vs the owner's ₹2,64,447; deeper drawdown on the unseen days), browser 21/21 (+ expected
  laptop 503 of the live light).
- 2026-12-15 **Live prices light** top right (green / amber / red / grey, click = each vendor) — laptop only, not deployed. **Fyers
  auto sign-in**: Fyers disabled the refresh-token API on 12 Dec (SEBI) → Connect Fyers each morning until they turn it back on.
- 2026-12-15 **Goal targets** (plan phase 1, laptop only, not deployed): with Fewer trades → optional "Trades around N" (closest to N ranks
  first); with Good Kelly → optional "Kelly at least K" (0 – 5; below it not ranked). Optimizer, genetic optimization, genetic mutation
  (Rust `lc_gm_targets`). Empty = as before. Checks: scoring (Rust = numpy), genmut Rust check with targets 5 sets ✓, browser 7/7.
- 2026-12-14 **Live list**: the tiles are filters (Today's P&L = all · Running = default · Open positions); slicer order Market, Broker,
  Client, Instrument, Mode, Quant name, Status; smaller slicers on that page (`#lv-slicers`).
- 2026-12-14 **Brokers → Validate shows NSE and Commodity (MCX) funds** (`noren.funds(seg="COM")`, `broker_validate`; fbbd312, lens-api only).
  Flattrade: NSE ₹131.70, Commodity ₹1,750 ✓. Shoonya: NSE ₹0.00 (the ₹500 not credited yet), the COM read timed out — Shoonya has one
  ledger; to check if it answers seg COM at all (else drop the line for Shoonya).
- 2026-12-14 23:31 **Shoonya :59 crude check** (Q594 OTM 5: no live price for 7450 CE → no trade, silently — to look at; Q595 OTM 2,
  SL 3 %, exit 8 min, deployment 72): order sent 23:30:59.035, Shoonya refused "Margin Shortfall ₹767, available ₹0" (the ₹500 not in
  the commodity segment / not enough) → 3 refusals → no trade, alert, nothing left open ✓. Broker-SL fill on Shoonya still untested.
- 2026-12-14 (night) **Entry orders at :59 / :00 / :01** — per deployment (Deploy → Entry timing; run page tile). Only entries (trade legs,
  adjustment new legs, time-of-day entries too); exits always at :00 / ticks. :59 = the running candle for that minute only, decisions
  pinned so later :00 runs never lose / move them; :00 = the backtest, sent at :00.05; :01 a second later. Tests: entry59_unit, entry59_replay
  (whole live path, RSI + clock quants) ALL PASSED. DEPLOYED + tested live on crude: :59 accepted at :59.045, :01 at :01.088, :00 at
  :00.140 (was 0.66 s); hold → exit waits → Resume ✓; hand close ✓; new alert for a stop cancelled at the broker by hand (E73). Regression
  1,460 / 1,460, chaos 5,000 / 5,000. CLAUDE.md "entry orders at :59 / :00 / :01".
- 2026-12-14 (night) **Crude live test at Flattrade + the "exit on hold" fix** — stop filled at the broker ✓, Square off per leg ✓,
  Close everything ✓; bug: Stop all orders + the quant's exit cancelled the stop and left the position unprotected. Now the exit waits
  (stop kept) and goes out on Resume / sign-in. Tests: regression 1,440 / 1,440 (E71, E72 new), units, chaos 5,000 / 5,000. CLAUDE.md
  "the crude live test at Flattrade".
- 2026-12-14 (evening) **Every live trade under control** — Square off per leg and Square off all on the live page (lens-api →
  `live_commands` → lens-live; the leg's stop cancelled first, bounded exit; the backtest of the day shows "squared off by you", core v22);
  Brokers → **Close everything…** (reads positions + open orders, type CLOSE ALL → stops the account's deployments, holds the account,
  cancels every order, closes with limit orders, shows what is left). Live page rebuilt: Overview / Indicators table ("–" when closed) /
  Transactions table / Log with transaction numbers, dates, CSV / Orders at the broker; a log per leg. Two more chaos bugs fixed (20715,
  20697). Tests: control_unit 27, written regression 1,400 / 1,400, livetest / exec_ticks / deploy_start units, kind-5 Rust = Python,
  random regression 20,000 / 20,000 (seed 30001, 0 failed).
- 2026-12-14 (evening) **Genetic search back on Rust (O1195)** — Python 3.12 `sum()` compensates plain floats only; `auto.J` adds in order
  like Rust; the check now 0 of 300 different. Laptop engine restarted (core v22, Rust loaded).
- 2026-12-14 (evening) **LIVE CHECK - Crude oil, 1 trade a day** (`deploy/live_check_crude.py`): CRUDEOILM call 2 strikes OTM (inside
  the 5 strikes live streams), 1 trade a day, SL 10 % / TP 10 % / trail 5·3, out after 6 min, day SL ₹300.
- 2026-12-14 **The runaway exit at Flattrade (~1,000 orders, 12:08 – 13:38) — fixed, not yet deployed.** Lens kept re-sending an exit for
  a position the owner had closed by hand; nothing (kill switch, logout, removing the broker / quant, new secret) stopped it. New safety
  layer in `live/orders.py`: account halt (3 refusals in a row, 30 orders a minute, 300 a day, session ended — never signs in again by
  itself, account removed, Stop all orders), bounded exits that read the position first, lost answers looked up (never re-sent), the
  "other way" check, every order checked again just before it leaves. Brokers page: Stop all orders / Resume orders…. Tests: written
  regression 1,400 / 1,400; random (chaos) regression — see CLAUDE.md "the runaway exit". Details in CLAUDE.md (same title).
- 2026-12-14 **Mid-session deployments start from their own minute** (`paper.from_deploy`): a fresh deployment replayed the whole day —
  Live would have sent orders for the morning's finished signals. `deploy_start_unit` + live regression 1,040 / 1,040 pass. Needs push +
  `lens/deploy/deploy.sh --live`. **LIVE CHECK quants** (`deploy/live_check_quants.py`): one buy-only quant for Paper + Live (₹6 cap, fits
  ₹875) and a sell-legs one for Paper; every exit path fires in the 1 – 11 Dec backtest.
- 2026-12-14 **Live test: a quiet contract no longer stops it** — picks contracts trading in the last 3 s, waits ~10 s for a fresh price.
- 2026-12-14 **Target watched by Lens while the stop rests** — Flattrade refused the target SELL as a short sale ("Margin Shortfall ₹1,84,936");
  now only the stop goes to the broker, a touched target is sold at once by Lens. Live regression 1,040 / 1,040, livetest_unit, exec_ticks_unit
  pass. Needs deploy incl. `lens/deploy/deploy.sh --live`.
- 2026-12-14 **Flattrade Live test, first real run** — 4 ✗ + a stop explained and fixed in `live/brokercheck.py`: Flattrade takes a
  second cancel with "Ok" (now judged by the book: stays cancelled = ✓); the stop-limit needed ₹1,352 against ₹881.70 free (now skipped with
  a note, broker's reason shown); the real part's contract now fits the free money. `livetest_unit` ALL PASSED (+2 cases). Needs a deploy.
- 2026-12-14 **Genetic mutation back on Rust (O1187 slow)** — a flipped Exit "time of day" term skipped the to-the-second rule, so
  the Rust check differed from Python on 1 of 40 samples and Q636's whole search fell back to Python (~800/min). Fixed in `gmplan.py`;
  240 / 240 samples now identical. Also: Q636's own "built" Math items were charged by Python's score but not by Rust's (the
  real O1187 failure, aim fade — `genmut.built_ops` now skips the quant's own) and Rust's trailing rule was the pre-13-Dec one (core v21). O1187 cancelled at the owner's request; rerun on Rust (see CLAUDE.md 2026-12-14 genetic mutation).
- 2026-12-14 **Copy for Claude: the owner's third Qubit run** — adjustment Close now picks the leg (Qubit redraws the row; it was left empty),
  one-instrument Fields "Future" / "Equity", PV's Indicator Name = the indicator ("Macd"), the trailing button "Add", the dates menu in the help;
  QF.check reports legs to close not chosen. Stand-in page reproduces each; BN 3N / Q550 / Q185 fill; `qm_claude_ui2.py` pass; lens-web rebuilt.
- 2026-12-14 **Copy for Claude: Qubit's dialogs are position:fixed** — the owner's second run stopped at step 4 ("Add Indicator dialog did not
  open" while open). The filler's visibility check now also counts fixed elements; the stand-in page reproduces it (old check fails at step 4,
  new passes BN 3N + Q550); `qm_claude_ui2.py` all pass; lens-web rebuilt on the laptop. Next run: new code block, then `await QF.go(4)`.
- 2026-12-14 **Fyers sign-in fixes** — saving a new App ID / secret removes the old app's sign-ins; after Connect the admin page turns
  Connected by itself (reads every 3 s) and checks once; new **Check connection** button (profile + one NIFTY data call). Found: Fyers itself
  answers "Refresh token API is currently disabled to comply with SEBI regulations" to every automatic sign-in since 12 Dec → a daily Connect is
  needed; Lens now asks once a day instead of every 15 min. Tests pass; laptop lens-api, lens-worker, Hyperplane api + web rebuilt.
  **Owner, after deploy:** on the server save the production app once, then Connect Fyers; Connect again each morning until Fyers reopens it.
- 2026-12-14 **Portfolio page: how the quants move together** (`#pf-corr`) — correlation of the daily P&L per pair + a matrix, identical trades
  (same day, entry / exit minute, contracts), same-entry count, days lost together, plain-words lines. `pf_corr_ui.py` all pass; lens-web rebuilt.
- 2026-12-14 **Copy for Claude v2: a fill program, no screenshots** — the prompt carries `qubit-qf.js` (`window.QF`, minified at build) +
  the quant as a plan (`qubitPlan`); Claude runs it once, then `await QF.next()` until "ALL DONE", acting by hand only on MANUAL / ERROR steps.
  Built from the owner's BN 3N fill report; opened-leg numbers read from the page. Checked on a stand-in Qubit page (BN 3N 0 differences in
  106 s, Q550 31 s) + `qm_claude_ui2.py` all pass; lens-web rebuilt. Not yet run on the real Qubit.
  First real run stopped at the dates (3-piece box, the menu broke JavaScript clicks) → the end date is cut to Qubit's limit (today − 1 month
  − 3 days, owner: "1 month back + 1 buffer") and the dates are now the last step, done by the extension's own clicks. Tests pass, lens-web rebuilt.
- 2026-12-14 **Quantman pop-up: one button + the Qubit knowledge-base prompt** — "Teach Claude" removed. `docs/qubit-kb-prompt.md` = a one-time
  prompt for Claude in Chrome: read Qubit's HTML, write + test a JavaScript filler `window.QF`, catalogue every indicator. lens-web rebuilt;
  `qm_claude_ui2.py` all pass.
- 2026-12-13 **Copy for Claude → the Qubit fill sheet (guide v1)**: from the owner's Qubit screen guide. The prompt now carries the guide (work
  fast: refs + exact option text, form_input values, Tab after numbers, dates by selects, JS checks instead of screenshots) and a sheet in Qubit's
  own words (search word + option row, field names, `isAbove`, `1 hours`, "R 1", leg line, expiry) with `SUBMIT: no` (Submit = 5 credits; the
  owner changes it to yes to allow). Unknown items marked "(not in the guide yet)" → Claude stops and asks. "Teach Claude new screens" learns
  what is missing. lens-web rebuilt on the laptop; checks pass (184 quants, `qm_claude_ui2.py` 24). **Next: merge the owner's GUIDE UPDATE lines.**
- 2026-12-13 **Q550 vs Quantman (owner's "NIFTY CE Buy … RSI 7 5 Min")**: no code changed. Settings identical; 98 of Lens's 124 trades identical
  to Quantman's (same entry, strike, prices, exit). Why the rest differ: Aroon oscillator exactly 50 passes Quantman's "Is Above 50" (14 trades),
  Quantman's 1-hour MRC 200 still warming up Dec 2021 – Mar 2022 (9), data differences right at a threshold (the rest). See CLAUDE.md
  "Q550 vs Quantman". Equal-counts is not a general rule; built for Aroon "Is Above" only (owner's choice) — Q550 identical 98 → 110, the six older comparisons unchanged; laptop lens-api + lens-engine rebuilt, lens-live with the next deploy.
- 2026-12-13 **Lens → Quantman with Claude**: the result page's "Build in Quantman" pop-up has **Copy for Claude** (rules: never deploy / trade /
  touch other quants, stop and ask on any mismatch · the learned screen guide · the numbered steps · Lens's trades / profit / drawdown to compare ·
  asks for a "GUIDE UPDATE:") and **Teach Claude the screens** (first-time prompt: explore Quantman, save nothing, reply "QUANTMAN SCREEN GUIDE").
  Guide = `frontend/src/quantman-guide.js` `QM_GUIDE` (empty until learned). **When the owner pastes a QUANTMAN SCREEN GUIDE or a GUIDE UPDATE:
  merge it into `QM_GUIDE.text`, version + 1, `learned` = the date, rebuild lens-web.** Test: scratchpad `qm_claude_ui.py` (all pass).
- 2026-12-13 **Live test button on every broker account** (Brokers → account → Live test; `app/live/brokercheck.py`, routes `/api/brokers/{id}/livetest`
  (+ GET, `/stop`), table `live_checks`): parts Read (always) · Orders that cannot fill (~20 checks, never a sell) · Real trips through Lens's own order
  desk (1 lot, ≤ ₹800, stop + target at the broker, trail once, exit; type REAL; 1 – 3 trips). Steps show live in a centred pop-up; Stop; a safety net
  at the end cancels anything of the test still open and sells back anything it holds. Shoonya opens with Read only ticked (₹5 an order). Tests:
  `backend/tests/live/livetest_unit.py` (stand-in: all pass), scratchpad `lt_ui.py` (page: all pass). Built on the laptop (lens-api + lens-web
  rebuilt; lens-live NOT restarted). **Owner: push + deploy before 08:55 tomorrow, then run it on Flattrade after 09:15.**
- 2026-12-13 **Live trading regression, 1,020 cases** (`backend/tests/live/`, list `docs/LIVE_TEST_CASES.csv`, report `docs/live-regression-latest.html`): 51 scenarios × Shoonya / Flattrade × 5 segments × buy / sell legs, through Lens's real order desk and Noren client against a stand-in broker; 10 money-safety rules checked per case. Found and fixed in `live/orders.py`: a repeated entry signal doubled the position (E50); a part-filled target then the stop left an accidental short (E47 trim, E51 undo); the book is now read whole before acting. 1,020 / 1,020 pass (3 runs, ~20–40 s). Laptop only — the live container still runs the old desk until lens-live is rebuilt; not pushed.
- 2026-12-13 **Comparison chart legend:** every "old vs new" chart has a simple two-item legend at its top right — dotted = Old quant, blue = Researched (agent: Template / Agent's quant). No names in the legend, no labels at the line ends. `vs_legend_ui.py` all pass; lens-web rebuilt (laptop only, not pushed).
- **LENS Agent — deep research mode** (2026-12-13, latest): builder → How to build → "Deep research (LENS Agent)": script, kind, style,
  period, what matters most, most trades, budget 1 L – 5 Cr, Math (off by default). `engine/agent.py`: templates → genetic mutation ↔
  genetic optimization in steps (≤ 50 L a step, results deleted and memory given back between steps), keep only what is better, go back
  otherwise, 3 misses → the next template; best quant saved in folder "LENS Agent" and backtested. Safety limits: laptop 1 L – 5 Cr; server
  ≤ 10 × its per-search limit and ≤ 50 L (free server: 20 L, 2 L a step); a step shrinks to the free work disk. No Rust change.
  Tests: `agent_unit.py` 26 / 26, `agent_try.py` pass, `agent_ui.py` 39 / 39 with a real job (O1124) — see CLAUDE.md "The LENS Agent". Live on the laptop
  (lens-api, lens-engine, lens-web rebuilt 13 Dec, engine restarted while idle). **Not yet pushed / deployed to the server.**
- **LENS Agent round 3 + live-trading rules** (2026-12-13, latest; lens-api, lens-engine, lens-web rebuilt): trades "around N" (±10 %, never
  past ±20 %) inside every step's search; the agent's result page = its quant vs the starting template + after-slippage table (editable %)
  — no "your quant now"; every step judged after 1 % slippage (0.5 % range selling); every automatic search (smart / mutation / agent): SL
  ≥ 10 %, TP ≥ 10 %, trail X ≥ 15, Y 5 … 0.6 X, no ₹ / points amounts tuned. See CLAUDE.md "The LENS Agent, round 3". Owner's job 1132 was
  restarted by the deploy (ran again from the start). Rust: the searches already backtest on Rust; the agent's own Python parts (template
  ideas, mutation / optimization bookkeeping) are not ported — owner asked for "all in Rust": to plan. Not pushed / deployed to the server.
- **Agent round 2 + finder pop-up** (2026-12-13, latest, lens-web only): agent period chips 1 – 5 yr / All, trade-count picker in the agent and
  template modes (templates within it first), the tab lock (Web Locks: the starting tab stays on the agent, a duplicate tab is free) —
  `agent_ui2.py` 23 / 23; the finder pop-up's "Same period as this quant" tick box (default on) and Budget chips 1 L … 1 Cr (the admin's
  limit) carried to the finder page — `cf_ask.py`. Not yet pushed / deployed to the server.
- **The whole non-correlated finder engine** (2026-12-13, later): `engine/corrfind.py` — headlight stages (genetic mutation → read the
  result → genetic optimization for the fade / fewer trades / Kelly / better in every way), each stage kept only when really better and
  never more correlated; questions pop-up (period, Math off by default); finder report (stages, correlation change, top graph + together for
  any ranking row, Correlation + Corr. rank columns; hall and "What the genetic mutation did" removed). No Rust change (core VERSION 20).
  Engine test `cf_try.py` passes; browser test `cf_ui.py` 23 / 23 PASS (O1120) — see CLAUDE.md "The whole non-correlated finder engine". Live on the laptop
  (lens-api, lens-engine, lens-web rebuilt 13 Dec). **Not yet pushed / deployed to the server.**
- **Improve one thing** (2026-12-13): optimizer aim Fewer trades / Less drawdown / More profit / Higher Kelly, the rest kept within 2 %.
  Tests `focus_try.py`, `focus_ui.py` (15) pass. Live on the laptop (API, web, engine — engine updated 14:00 after O1097 finished).
  **Not yet pushed / deployed to the server** (push together with the finder).
- **Non-correlated finder** (2026-12-13): result page button → finder page → genetic mutation with the reference quants' correlation.
  Rust core VERSION 20. Tests `corr_try.py`, `corr_ui.py` (33) pass. Running on the laptop. **Not yet pushed / deployed to the server.**
- Automatic broker sign-in (Flattrade, Shoonya) with the retry schedule 08:01 · 08:30 · 09:02 · 09:14 · 09:20 + Telegram; Validate / Log out.
- Live trading: decisions on closed candles (= backtest), manual-close detection, square off, status lifecycle, multi-deploy, live page.
- Storage format 2 (yearly packed files, bit-exact), incremental evening builds, disk alerts, housekeeping.

## Running now
- **Server (deployed 14 Dec 20:30 IST, commit 4c0a702):** every Lens container up incl. lens-live and lens-login (core v22, Rust loaded in
  engine and live); no deployment running. Q593 "LIVE CHECK - Crude oil, 1 trade a day" added to the owner's account (folder LIVE CHECK,
  backtest run 1316: 8 trades 2 – 11 Dec, = the laptop's). The Flattrade account is NOT on the server (removed during the incident).
- **Laptop:** O1195 (Q639) re-run on Rust (~1.2 lakh settings a minute; it had fallen back to Python at ~800 a minute). lens-live stopped.

## Pending
- **Owner, today (15 Dec):** Shoonya was stopped by the 3 refused CRUDEOILM entries at 10:05 — press Brokers → Shoonya → **Resume orders**
  once (after the fix a refused entry never stops the account). Deploy lens-live + lens-web for the "refused entry" fix only with the account
  flat and no deployment running (`lens/deploy/deploy.sh --live`); the Adjustment research (lens-api, lens-engine, lens-web) waits for the
  owner's go too.
0. **Owner, to test the crude oil quant (server):** Brokers → add Flattrade again and sign in → Brokers → Flattrade → **Close everything…**
   (it only reads first: check 0 positions / 0 orders) → Lens → LIVE CHECK → Q593 → Deploy, Paper first if wanted, then **Live on
   Flattrade, 1×** (MCX is open to 23:55; the NSE F&O kill switch at Flattrade does not block MCX). The first real MCX order through Lens.
   Watch: entry → the stop rests at Flattrade, the target is watched by Lens, out after 6 minutes; try Square off on the leg, Stop all orders /
   Resume on the Brokers page. Stop the deployment after the trip. Also confirm at Flattrade that no order came after 13:38 IST.
1. **Flattrade Live test PASSED 14 Dec 11:39** (server, after the quiet-contract deploy): 45 ✓ · 0 ✗ · 3 notes (no Algo ID — not
   needed; stop-limit skipped — ₹875 free; trips −₹9.75). 3 real NIFTY CE buy trips: fill, broker position, stop resting, target watched by
   Lens, trail modified at the broker, exit, cleanup. Proves the wire for a 1-lot option BUY only. Not yet proven live: sell legs (margin),
   multi-leg / straddles, positional overnight, MCX / BFO / stock options, a stop actually triggered at the broker, a restart mid-trade.
   Advised: paper mode on the chosen quant first, then 1 lot live with enough funds; Shoonya Read only still to run.
   **After item 0 only:** "LIVE CHECK - all exits" in Paper + Live (Flattrade, 1 lot, day max loss ₹300), the sell one in Paper ONLY
   (on 14 Dec it ran Live — that is where the runaway exit started); compare Paper vs Live trades; stop them afterwards.
2. Owner: push the finder (both versions), improve one thing, the finder engine and the LENS Agent + deploy on the server (steps above).
3. Owner follow-ups: real auto-login results on the server after the latest fixes; Telegram bot settings in the server's `lens/.env`.
4. Aroon "equal = above" (strategy._aroon_equal): goes to the server with the owner's next push + deploy (lens-live too). Q550's run 1064 keeps
   its old result — Copy and edit to see the new one.
5. Qubit: the owner's first fill with Copy for Claude v2 → paste Claude's reply (its "GUIDE UPDATE:") → merge into `Q_IND` / `qubit-qf.js` /
   `QM_GUIDE`, rebuild lens-web. Unconfirmed: Ichimoku outputs, Keltner / Aroon / Williams / FT / EMA-SMA-WMA-HMA option texts and field
   labels, Re-Entry, Positional, Transaction / Daily targets, Book Profit, the MANUAL indicator types.
6. Offered, not accepted yet: a configurable deployment cap (MAX_DEPLOY = 20); a server speed test.

## Standing rules (short — details in CLAUDE.md and memory)
- Never print / commit secrets (`.env`, `lens/.env`, config.ini, broker keys, LENS_SECRET, LENS_ADMIN_KEY); edit `lens/.env` only by appending.
- Commit / push only when asked; the owner pushes from his own terminal.
- Restart guard: bt_runs / fyers_jobs idle before restarting lens-engine; test containers ≤ 5 – 6 GB beside a live job.
- Lens = Quantman exactly; never invent trading rules. Rust first, Python the gated backup; output quality never traded for speed.
- Tests never place real orders or call real Fyers beyond minimal diagnostics.
- Every change: its section in CLAUDE.md + this file updated.

- 2026-12-19: Quants page search finds a quant by its id (Q12 / 12 / "Q12, Q45"); lens-web rebuilt on the laptop. Not committed / deployed.
- 2026-12-19: Q447 rebuilt as Q757 without the SAR direction output (same 89 trades / profit / DD). 10 more old quants read `direction` (436, 438–444, 446, 454) — offered to rebuild.
- 2026-12-20: Optimizer refused long number names ("knobs › 2 › label … at most 80 characters") — KnobIn.label limit 80 → 300, page cuts at 300; lens-api + lens-web rebuilt (laptop, not deployed).
- 2026-12-20: Adjustment Research mutation starved Rust (O2014 ~3 new versions a generation, 2.7 of 16 cores) — generations bred until full of new versions, pipelined with Rust on a thread, Python random for breeding, hall kept at 400; 10 lakh job 2014 request: mutation ~1,960/s, whole run 8.4 min. Live engine restarted (laptop, not deployed).
- 2026-12-20: Rust kernel 1.5 – 2× faster, results identical (perf-profiled): adjustment research 2 lakh 112.6 → 56.4 s, genetic mutation 3 lakh 138.9 → 100.9 s; every gate passes; laptop engine rebuilt (not deployed). Genetic optimization's Python quick tests = next.
- 2026-12-20: Previous value at most 5 candles back in Lens (as Quantman): saving a quant reading further is refused (older ones still run — Q447 / Q757 read 10); builder 1 – 5; 10-candle ready-made formulas removed; Qubit plan caps PV at 5 ("… Prev 5" + NOTES), fills Parabolic SAR and duration rows, name check; guide v5. Laptop rebuilt, not deployed. Server quants not checked for > 5 back.
- 2026-12-20: Q739 vs Qubit analysed (no engine change): same dates Lens 134 / ₹1.62 L vs Qubit 150 / ₹1.54 L, 98 of 112 shared days identical; the gap = Qubit's indicators starting at its own start date (no value = 0: its first ~3 months) + index-data differences at thresholds. Owner: don't overfit — only general rules.
- 2026-12-20: look-back confirmed (warm-up moves the start date; no change). Q781 built = Q757 NIFTY till 11:00 + Q779 BANKNIFTY from 11:00 (254 trades, ₹2.73 L, DD ₹2,460); open: a case rule "only if the cases above did not trade today" (22 BN trades affected) — asked.
- 2026-12-20: Cases in sequence (default) / in parallel — backtests, optimizer, searches; Lens Live refuses parallel for now. Q782 = Q758 NIFTY till 11:00 + Q778 BANKNIFTY from 11:00 (209 trades, ₹2.93 L, DD ₹2,877). Laptop rebuilt, not deployed.
- 2026-12-20: manual optimizer: Signal levels + adjustment legs' SL/TP/trail; Q783 (Q757+Q779) and Q784 (Q758+Q778) replace Q781/Q782 (deleted). Open: multi-case in the genetic searches.
- 2026-12-20: Q785 = Q757 (NIFTY) + Q778 (BANKNIFTY), same build as Q783 / Q784 (combo_build.py A_ID=757 B_ID=778).
- 2026-12-20: Q786 = Q758 (NIFTY) + Q779 (BANKNIFTY), same build (240 trades, ₹2.57 L, DD ₹3,143).
- 2026-12-20: Portfolio page: an "On" tick box per quant (portfolio.jsx `off` set) — a quant ticked off is left out of the curve, tiles, table totals and the moves-together card; at least one stays on. lens-web rebuilt.
- 2026-12-20: Q787 = Qubit "BN CE OVERNIGHT copy-1" (BTST, 1 lot, scratchpad bn_btst.py): 68 trades ₹2,03,560 vs Qubit 67 ₹2,02,311 (÷10 lots); 66 same days, same entry minute + strike on nearly all. Qubit's Case 1 ("Days To Expire = 0" → next month) is not in Lens: its 3 expiry-day trades differ (Lens buys the current month and closes at 15:24). Offered: a Days-to-expiry condition.
- 2026-12-20: Days to expiry condition (indicator "dte") + Copy / Paste on every condition box (indicators come along). BANKNIFTY next-month options not stored → load in the data console for Q787's Case 1. Laptop rebuilt.
- 2026-12-20: O2050 failed (KeyError) — adjres.vals_of looked a knob up by its full label, but optimise.check_knobs cuts labels at 80 characters (a long own-adjustment condition text). Now matched on the cut label, each number once; O2050's request runs (test 20,000). Engine rebuilt.
- 2026-12-20: Portfolio intelligence → Lots by quant: "Remove from portfolio" per quant (pm.jsx removeQuant: asked first, saved, analysed again; the quant / backtests / live deployments stay; at least one quant). "can't start at these lots" on the compounding cards = capital below the money the lots need (₹1 L vs ₹2.81 L) — explained, no change.
- 2026-12-20: Portfolio money in trades: pm.quant_days counted every leg of a trade added up; now the most its legs hold at the same moment (legs' entry / exit day + minute; a leg closing frees its money before one opening that minute). Q794 PE 3N ₹46,713 → ₹32,613, Q737 reverse trade ₹38,697 → ₹29,610; one-leg quants unchanged. Re-analyse a portfolio to see it. lens-api / engine rebuilt.
- 2026-12-20: Portfolio lots: Save as my lots now also sets the portfolio's opening choice to "now" (Your lots; main.py accepts goal "now"), and Your lots read the saved sizes (lens_portfolios.quants) even before the next analysis — they looked lost on reload because the table opened on Balanced. Portfolio 216 set to open on Your lots. Remove from portfolio is now a visible button.
- 2026-12-20: SERVER: code 6cab586 deployed (deploy.sh --live); the owner's (user 38) folders 13 / quants 265 / portfolios 5 replaced with the laptop's in one transaction (same ids; their old server results deleted, a fresh backtest queued for every quant on the server's candles); candles, settings, deployments untouched; Hyperplane restarted. User 286 (test) does not exist on the server — not moved.
- 2026-12-20: quants saved before 6 Dec that read a Direction output (Q436, 438–444, 446, 447, 454) run again (strategy._operand no longer refuses it); saving a new / edited quant still refuses it (over_back → _back_ok). Q447 = 89 trades ₹1,83,072.50 as before. Deployed; their server backtests re-queued.
- 2026-12-20: laptop + server: the 10 unused Direction quants (436, 438–444, 446, 454) deleted; in "My portfolio" (id 9) Q447 replaced by its rebuilt twin Q757 (same lots), Q447 deleted. Re-analyse portfolio 9.
