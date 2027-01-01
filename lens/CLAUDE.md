# Hyperplane LENS: notes for Claude

> **Read `docs/PROGRESS.md` first** (where the work stands: done, running, pending, the owner's to-dos). Owner 2026-12-13: every change and every important fact goes into this file (its own section) AND `docs/PROGRESS.md` is updated — sessions now have a 400k context, so these two files are the memory between sessions.

## What it is
- QuantFriday's back-testing lab, a **separate application** living in the `lens/` folder of the Hyperplane repo (owner 2026-11-21: "use
  the same Hyperplane git, but different docker … if Lens stops it must not affect Hyperplane").
- It has its own docker stack, database, secrets and sign-in. Never read Hyperplane's database or secrets. Reuse Hyperplane code by
  **copying** it here.
- **Admin:** there is no Lens admin page. Hyperplane's dashboard has **⚙ Admin → 🔭 Lens admin** (`frontend/src/lens.jsx`), split from
  "Hyperplane admin" in `server.jsx` AdminArea.
  - Hyperplane's `api` (`main.py` `/api/admin/lens/*`, `admin_user`) calls `lens-api:8000/internal/admin/*` over `qf-edge` with
    `LENS_ADMIN_KEY` (in both `.env` files, made by `lens/deploy/setup.sh`).
  - lens-web passes only `/api/*`, so `/internal` is never public.
  - Lens down → 503 "Lens is not running" in that tab only.
- The owner, the plain-words rules and the UI rules are the same as Hyperplane's. See that repo's `CLAUDE.md` §2 / §2a.

## Stack
| Part | What it is |
|---|---|
| `lens-api` | FastAPI, `backend/app/main.py` |
| `lens-db` | Postgres 16, Lens's own |
| `lens-web` | Caddy: Vite + React pages in `frontend/src`, plus `/api` → lens-api |
| `lens-backup` | Nightly `pg_dump` into `./backups` |

- Compose project name `lens`. `lens-web` joins the external network `qf-edge`.
- Hyperplane's Caddy has `{$LENS_DOMAIN} { reverse_proxy lens-web:80 }`.
- `lens-web` trusts private ranges for X-Forwarded-*, so the visitor's address and https come through.
- Locally, Lens is published only on `127.0.0.1:${LENS_LOCAL_PORT:-8081}`.
- Hyperplane's `deploy/deploy.sh` updates Lens after Hyperplane when `lens/.env` exists. A Lens failure only warns.

## Sign-in (Phase 2, 2026-11-21)
**Security, the same as Hyperplane's customer service:**
- scrypt passwords (`security.py`, copied);
- the same answer for a wrong email or a wrong password, with a dummy hash for equal timing;
- 5 failures → locked for 15 minutes;
- 10 tries per 15 min per address and per email;
- 5 sign-ups per hour per address;
- `session_ver` signs a person out on every device when they are blocked or their role changes.

**Cookie:** `lens_session`, signed with `LENS_SECRET` (salt `lens-session`), 7 days, HttpOnly, SameSite=Strict, Path=/. Host-only: never
`Domain=`.

**Request guard:** every non-GET needs the header `X-Lens: 1`, and an Origin header (if present) must match the host. Otherwise 403.

**Accounts:** sign up → `pending` → a Hyperplane admin approves in ⚙ Admin → Lens admin (`approved_by` = that admin's name) → the person
can sign in. Then `blocked` / `approved` as needed. Lens users have no roles; the `role` column is unused.

**Tables:**
- `lens_users`;
- `lens_logins`: every attempt, with result, device and address. Shown in ⚙ Admin → Lens admin → Sign-ins;
- `lens_admin_log`.

**Pages:**
- `/`: sign in / request access (Hyperplane's layout: `copied.css.js` = Hyperplane's tokens + sign-in styles);
- the Lens home.

**Tests:** Hyperplane scratchpad `lens_test.py`, 46 checks. They cover:
- the brief's 5 acceptance tests;
- approval through Hyperplane's admin;
- `/internal` never public, with no key or a wrong key → 403;
- the cookie flags, the request guard, block and lock-out;
- the front door;
- Lens stopped → Hyperplane fine;
- the Admin-tab split.

## Phase 3: Fyers Data Lab (2026-11-21)
**Fyers documentation facts (read 2026-11-21, fyers.in/api-docs/v3):**
- Data limits:
  - Standard: 5/s, 50/min, 5,000/day; expired F&O minute data 10 requests/day; index minute history the last 1 year; daily the last 5
    years; expired F&O daily the last 2 years.
  - Prime: 10/s, 500/min, 5,00,000/day; minute history from 3 Jul 2017; expired F&O from 10 Oct 2018 (NSE), 7 Aug 2023 (BSE).
- Minute candles: 100 days per request. Day candles: 366 days. `expiry-dates`: ≤366 days per request.
- Expired data answers have `columns` + `candles`; Greeks can be null; `s` = ok / no_data / error; bad input → 422, code -50.
- Tokens expire at 06:30 IST. Token errors are -8, -15, -16, -17. The login endpoint allows 10 requests per 2 minutes per IP.
- `redirect_uri` must equal the app's Redirect URL. Fyers recommends a URL you control. The default is Fyers' page.
- Fyers is behind Cloudflare: Python's default "Python-urllib" identity gets error 1010 (HTTP 403), so every request sends `UA`.

**Screen:** Hyperplane ⚙ Admin → 🔭 Lens admin → 📊 Fyers Data Lab (`frontend/src/fyerslab.jsx`). The admin server passes
`/api/admin/lens/fyers/*` to `lens-api /internal/admin/fyers/*`. Sub-tabs: Connection, Usage & limits, Tests, Bulk download, Data checks,
Depth & coverage, Compliance.

**Fyers calls (`backend/app/fyers.py`):** plain HTTPS. The addresses come from fyers-apiv3 3.3.0; there is no SDK.
- Sign-in: `api/v3/generate-authcode` → `/api/fyers/callback` → `validate-authcode` with appIdHash = sha256(app_id:secret).
- Data: `/data/history`; `/data/history/fno/expired/{expiry-dates, underlying-symbols, historical-data}`.
- Authorization header: `APPID:TOKEN`.

**The sign-in:**
- The admin clicks Connect → `login_url` stores a one-time `state` (10 min).
- Fyers redirects to `https://lens.quantfriday.in/api/fyers/callback` (public Lens route) → `finish_login` checks the state (single
  use), exchanges the code and stores the token.
- **Owner's flow:** the owner's Fyers app keeps Fyers' own page (`FYERS_PAGE`, `https://trade.fyers.in/api-login/redirect-uri/index.html`)
  as its Redirect URL. After Connect, the admin copies the whole address from that page and pastes it into "Finish connecting".
  `POST /internal/admin/fyers/code` → `finish_from_link`.
- Without a `state` in the pasted text, the newest Connect click of the last 10 minutes is used. A code alone, with no Connect just
  before, is refused.
- `token_valid`: the token works until 06:30 IST the next morning (Fyers docs), or until Fyers refuses it (`token_bad`).
- The app secret and the token are sealed with AES-256-GCM (HKDF from LENS_SECRET). They are never returned to the screen.

**Limits:**
- 80% of the plan (`PLANS`): Standard 4/s, 40/min, 4000/day and 8 expired-contract minute requests/day; Prime 8/s, 400/min.
- Sliding windows of 1.05 s and 61 s.
- -429 → wait `LIMIT_WAIT` (65 s, a full window). After **2** hits in a day → `QuotaWait` until tomorrow. Fyers blocks a user for the
  day after the per-minute limit is exceeded more than 3 times.
- Every call is logged in `fyers_calls`, and the day's counts come from there (`usage`).
- Day allowance used up → `QuotaWait` → the job is `waiting` until 00:05 IST.

**Worker (`lens-worker`, `app/worker.py`, 768 MB, 1 CPU):**
- Runs one job at a time from `fyers_jobs`: queued / running / waiting / paused / cancelled / done / failed.
- A restart re-queues the job, and the manifest rows that were `running` go back to `pending`.
- Kinds: depth (P2), coverage (P3), speed (P4, Prime only), bulk, quality (P5), nightly (18:45 IST weekdays, the index top-up).

**Consent gate:** bulk, speed and nightly need `consent_on` (Compliance: date + reference). This is checked both in the route and in the
worker.

**Storage (`app/lab.py`):** market candles are never stored in Postgres.
- Parquet, zstd: ts INT32 epoch seconds, prices FLOAT, volume/oi BIGINT, Greeks FLOAT.
- Written as a CSV in /tmp → DuckDB COPY (memory_limit 256MB, 1 thread, named columns c0…). `DISTINCT ON ts` drops duplicate minutes.
- Layout:
  - `data/market/spot/{IDX}/{from}_{to}.parquet` (100-day pieces);
  - `futures/{IDX}/{CONTRACT}.parquet`;
  - `options/{IDX}/{EXPIRY}.parquet`: one per expiry, packed from `{EXPIRY}/_parts` once all of its contracts are finished.
- About 14 bytes a candle on the stand-in's data.

**Manifest (`fyers_manifest`):** one row per (symbol, range).
- The plan runs first: daily index levels → expiry lists → contract lists. Options: ATM ±N around the index's last-7-day range, from the
  previous expiry until this one. Futures: the last 95 days of each contract. Index: 100-day pieces.
- Then the download: index, then futures, then options newest → oldest.
- Status per row: pending / running / done / no_data / failed (up to 4 tries). It never fetches a finished row again.

**`parse_strike`:** the trailing digits before CE/PE that are a multiple of the step and within ±30% of the index level.

**Tests (Hyperplane scratchpad):**
- `fyers_mock/fyers_mock.py`: a stand-in Fyers, test only. It answers -429 every 9th request and puts in impossible candles.
- `lab_test.py`: the end-to-end test. It covers the sign-in, sealed secrets, the consent gate, depth, the limits, a bulk download with
  pause / resume / worker restart, packing, RSS < 500 MB, the data checks, Standard's day allowance, an expired sign-in, and the screens.
- `lab_test.py` points Lens at the stand-in through `FYERS_API_BASE` in `lens/.env` and removes that line afterwards.
- **Real Fyers is never called by the tests.**

## Backtest engine, step 1: data blocks + engine core (2026-11-21)
**Owner decisions:**
- superseded the same day (see "The Lens app" below): backtests live in the Lens app for every approved Lens user;
- strikes by premium (nearest / at or below / at or above ₹X) or ATM / ITM n / OTM n, mirrored for CE and PE;
- **today's lot size always** (`lot_sizes`, refreshed daily from Fyers' public NSE_FO / BSE_FO symbol lists: column 4 = lot,
  column 14 = underlying, futures rows);
- build order: blocks + engine core first; then the full indicator set, legs / adjustments / options, the builder screens, and the
  results page (equity curve, heatmap). Probability testing comes later.

**Download plan (lab.py):**
- `parse_option` reads the exact Fyers formats: monthly `NAME YY MON strike CE`, weekly `NAME YY [1-9OND] DD strike CE`.
- Option windows cover each expiry's whole life: weekly 14 days, monthly 60, with strikes ± width around the index range of that window.

**Data blocks (`app/blocks.py`):**
- `{BLOCKS}/{IDX}/{YYYY}/{date}/`:
  - `spot.npy` (375, 5);
  - `fut.npy` (k, 375, 6), nearest expiry first;
  - `opt_{expiry}.zst`: (S, 2, 375, 4) float32, byte-shuffled + zstd, with only the strikes within ± width of that day's range;
  - `meta.json`.
- Built from the Parquet **files only** (no database): a futures contract's expiry = its last trading day; monthly = the last option
  expiry of its month.
- Missing minutes take the previous close (volume 0). Before the first trade an option stays NaN.
- Built into `{IDX}.building`, then swapped in.

**Engine (`app/engine/`):**
- `indicators.py`: catalogue `candle` (shift = previous candle), `sma`, `ema`, `rsi`, `atr`, `supertrend`, `macd`, `bollinger`, `vwap`,
  `cpr`, `cci`, `donchian`.
  - Timeframes 1 / 3 / 5 / 10 / 15 / 30 / 45 / 60 minutes; source spot or fut; candle or heikin_ashi.
  - A bar's value is visible from its last minute (no look-ahead). Warm-up: 40 trading days.
- `strategy.py`: the strategy as data (documented in the file), validated by `normalize` with plain messages; `SAMPLE`.
- `sim.py`:
  - conditions are whole-array maths; the minute loop runs only while looking for an entry or while a trade is open;
  - signal at minute t, fill at the open of t + 1; one trade at a time; the first case whose entry is true trades;
  - exit when the case's exit condition is true (next minute's open), when all legs hit SL / TP (SL first in the same minute), or at the
    end time;
  - intraday only in this version.
- `metrics.py`: the owner's results numbers.
  - Risk per trade = Kelly × 5 (matches the owner's 2.45).
  - Drawdown days = trading days from the peak until the curve is back at that peak.
  - Breakdowns are stored as lists, because JSONB re-sorts object keys.
- `runner.py` (container **lens-engine**, ENGINE_WORKERS = 2 by default): a process pool working the `bt_runs` queue (kinds backtest and
  blocks), with at most 20 waiting.

**Routes:** Lens `/internal/admin/bt/{info, runs, runs/{id}, blocks}` ← Hyperplane `/api/admin/lens/bt/*` (path allow-list, admin_user).

**Tests (Hyperplane scratchpad):**
- `engine_unit.py`, in a one-off lens container with MARKET_DIR / BLOCKS_DIR in /tmp:
  - a made-up NIFTY market (Black-Scholes chains) written via `lab.write_parquet` + `pack_expiry`, cached in the docker volume
    `lens_test_market`;
  - checks the blocks against the source, the indicators against plain step-by-step calculations, no look-ahead, every trade's
    strike / times / P&L re-computed from the source prices, ITM / OTM / premium, SL, TP, max trades, today's lot, and speed.
- `engine_e2e.py`: `LENS_MARKET_DIR` / `LENS_BLOCKS_DIR` in `lens/.env` point at `data/blocks/_t`. It covers the build button,
  4 parallel runs, the limits, cancel, delete, the screens, and the clean-up.

## The Lens app (2026-11-21): backtests for every approved Lens user; the admin keeps only the control
**Owner:**
- "all the backtest features in the Lens app, not under the admin"; "the admin app only for the major control";
- "a side nav like Hyperplane — Dashboard, Quants"; "folders one level"; "create quant on top"; "the builder user-friendly, not code";
- "the result page like the image".

**Admin (Hyperplane):**
- People, Sign-ins and the Fyers Data Lab, including **Backtest data**: build the day blocks, lot sizes and a 7-day usage count, from
  `GET /api/admin/lens/bt/info` and `POST …/blocks`.
- The admin never sees strategies or results.

**Data (`db.py`):**
- `lens_folders` (one level, unique name per person);
- `lens_quants`: name, folder, strategy (the builder's own JSON, with display names), favourite, `last_run_id`;
- `bt_runs.user_id` + `quant_id`; deleting a quant deletes its runs.

**API (`main.py`, all `Depends(current)`, own rows only):**
- `/api/dash`;
- `/api/folders` (+ `/{id}` rename / delete; the quants stay);
- `/api/quants` (+ `/{id}` GET; POST rename / move / favourite, run only a never-run quant; `/{id}/delete`; `/{id}/optimise` GET / POST);
- `/api/bt/info`;
- `/api/bt/runs/{id}` (one run's result), plus cancel / delete; `/api/bt/runs/{id}/trades/{no}` (one trade minute by minute); `/api/opt/{id}`;
- `/api/account/profile`, `/api/account/password` (bumps `session_ver`, re-issues this device's cookie).

**Limits:** 3 open runs per person, 20 overall.

**Screens (`frontend/src`):**
- `app.jsx`: shell; side rail copied from Hyperplane's `.sn`; account menu (Account, dark mode, sign out); routes `/`, `/quants`,
  `/quants/new` (`?from=<id>` = Copy and edit), `/quants/:id`, `/quants/:id/optimise` (`?job=<id>`), `/portfolio?q=<ids>`, `/runs/:id`.
- `dashboard.jsx`; `quants.jsx` (folder sections, row numbers, tick boxes for a portfolio, Copy and edit, ⋯ menu: Move / Delete).
- `builder.jsx` (form; an indicator pop-up; Entry / Exit rows with AND/OR; the legs table; trading window).
- `results.jsx` + `charts.jsx`:
  - the profit curve with crosshair;
  - hit/miss and profit/loss bars, colours validated with the dataviz validator;
  - the year × month heat grid (full width; hover = profit only, click = the month's details);
  - transactions with CSV, each with peak · low and a minute-by-minute chart.
- Styles in `app.css.js`.

**Tests:**
- `lens_app_test.py` (Selenium click-through, 30+ checks, phone widths);
- `engine_e2e.py` (API, privacy, limits, admin);
- `engine_unit.py`.

## Round 30 (2026-11-21): the owner's 21 points
**Quants:**
- One quant = one id (shown as `Q12`) = one result. Once run, its strategy never changes and it never runs again (the API answers 409).
- Edit and Run again are gone; **Copy and edit** (`/quants/new?from=<id>`) builds a new quant. The builder's only action is
  **Run backtest**.
- Name, folder and star can still change.

**Engine (`engine/`):**
- Premium strikes: `sim.by_premium` walks out from the ATM and stops at the first crossing of ₹X. Far strikes with stale prices are never
  reached.
- Slippage: `options.slippage_pct`, 0 – 5. A buy fills higher, a sell lower, at entry and at exit. SL / TP are measured from the filled
  entry.
- Illiquid: a leg whose open, high, low and close stayed one price from entry to exit; a trade with such a leg is `illiquid`.
  - Left out of the stored metrics and, by default, of the result page.
  - The page has a tick box to include them.
- Each trade stores `em` / `xm`, its legs' `ref` / `xm`, and `peak` / `low`, marked at each minute's close. `sim.trade_path` rebuilds
  the minute path from the blocks.
- Warm-up:
  - `indicators.warmup_bars` / `warmup_days`: Wilder 5×, EMA 3×, windows 1× the period; days = bars ÷ bars per day + 1.
  - `strategy.normalize` adds `warmup`.
  - `Market(warm, history)` always loads at least `HISTORY` = 40 days before the start, and trading starts at `max(start, warm)`.
  - The result says when trading began later.
- Metrics:
  - Sharpe = mean ÷ sd of the daily profit × √252, over every run day (0 on days without a trade).
  - The equity series covers traded days only.
  - Results also keep `run_days`, `illiquid`, `slippage_pct` and `warmup`.

**Result page:**
- `stats.js` recomputes every number in the browser (the tests check it equals `metrics.py`), so these filters change everything at once:
  - the illiquid tick box;
  - the leg chooser (multi-leg);
  - a portfolio.
- The curve: green above zero, red below.
- The drawdown chart: Cumulative / Daily.
- 8 metric cards, each explanation behind an "i" (`ui.Info`).
- Per-trade chart pop-up.

**Shell:**
- The side nav folds to icons («, remembered in localStorage).
- New aperture logo, also used as `public/favicon.svg`.

**Portfolio** (`portfolio.jsx`, nothing stored):
- The ticked quants' trades together.
- What each quant brought.
- The worst fall together vs added up.

**Optimiser** (`engine/optimise.py`, `optimise.jsx`, bt_runs kind `optimise`):
- Knobs (≤ 6):
  - indicator params and tf;
  - condition numbers;
  - SL / TP values;
  - ITM / OTM steps;
  - premium.
- Search:
  - every combination (≤ 2,000);
  - or a genetic search (budget ≤ 1,000; population ≤ 24, tournament of 3, uniform crossover, mutation ±1 – 2 steps, one newcomer a
    generation, stops after 8 generations without a better setting).
- Each setting runs once over the whole period:
  - ranked on the first part only (in-sample);
  - the last 20 / 30 / 40 % stays unseen;
  - "holds up" = an unseen profit > 0 with at least half the in-sample Sharpe.
- Also reported:
  - anchored walk-forward in 5 pieces;
  - Monte Carlo (the best setting's trades bootstrapped 2,000 times: chance of a loss, profit and drawdown ranges);
  - η² per knob;
  - a two-knob grid.
- Runs and limits:
  - computed indicators are shared between tests (`Run(cache=)`, ≤ 300 MB);
  - `Market(chains=400)`;
  - at most `ENGINE_WORKERS − 1` searches at once, so one worker always stays free for backtests;
  - one search per person;
  - `OPT_SECONDS` = 1,800.
- **Run as a new quant** creates and runs a quant with those settings; with 40+ days of history it gives exactly the search's numbers.

**Tests:**
- `engine_unit.py`: 60 checks;
- `opt_unit.py`: the optimiser, re-computed from ordinary backtests;
- `engine_e2e.py`: the trade chart, privacy, and the browser numbers equal the engine's;
- `lens_app_test.py`: the whole app, including the optimiser and the portfolio.

## Round 31 (2026-11-22): the market data plan, indicators on an option, the move to production
**Download plan** (`lab.plan_bulk`; owner: "options from 1 Jan 2020, 3 months before as buffer; ±20 strikes; spot and futures from 2017"):
- **Start dates:**
  - the index from `spot_from`, default `INDICES.spot_from` = 2017-07-01 (Fyers' first 1-minute data);
  - futures from `fno_from` (Fyers keeps expired contracts from Oct 2018; BSE from Aug 2023);
  - options from `opt_from`, default `OPT_FROM` = 2019-10-01.
- **Strikes:** ±`WIDTH` = 20 around the index's range over each contract's window.
- **Windows** (`WINDOW`):
  - weekly contracts: their last 16 days (their own week + the week before, as history for indicators on the option);
  - monthly contracts: their last 66 days;
  - futures: their last 95 days.
- **Weekly or monthly:**
  - "weekly" takes every expiry (the month's last weekly is that week's contract);
  - "monthly" only = futures-expiry dates.
- **Expiries** are listed up to end + 95 days, so contracts alive on the end date are included up to it. Running contracts come from
  Fyers' public symbol list (`fy.SYMBOLS`, `live_contracts`; column 8 = expiry, 9 = symbol, 13 = underlying).
- **Only missing days are planned** (`_gaps`: anything planned counts, keyed by index / kind / expiry / strike / CE-PE, not by symbol).
  - "Bring the data up to a date" = the last bulk job's params with a new `end`.
  - `nightly` = the same up to `data_end()` (today after 15:45 IST).
- **Files:**
  - futures are named `{expiry}.parquet`; a later piece is merged in (`merge_into`); older symbol-named files are renamed
    (`_rename_old_futures`);
  - option pieces land in `_parts/{strike}{cp}_{from}.parquet`;
  - `pack_expiry` merges them with the expiry's file (`DISTINCT ON strike, cp, ts`).
- **Dashboard:** `lab.coverage()` feeds Market data (in `/internal/admin/fyers/status` → `market`).

**Blocks** (`blocks.py`):
- Options are `(S, 2, 375, 6)` with volume and OI.
- OI carries forward over missing minutes (`ffill(carry=)`), and the futures' OI does too.
- Monthly = a futures expiry.
- `summary.kinds` = for current / next week and month, the days, first and last; plus `opt_first` / `opt_last`.

**Engine:**
- `engine/optind.py`: indicators with `source: "opt"` and `option: {expiry, cp, strike}`.
  - Each day the contract is fixed at 09:15: ATM / ITM n / OTM n by the index's open, premium by the 09:15 opens.
  - The indicator runs on that contract's own minutes, with its earlier stored days as warm-up.
  - It keeps `_exp` / `_k` per day.
- A leg with `strike: {"by": "ind", "ind": id}` trades that contract; `normalize` copies the indicator's expiry and CE / PE to the leg.
- `optind.pick` is shared with `sim.open_leg`.
- The optimiser can vary an option indicator's strike `n` / premium.

**Builder:**
- Expiry choices are offered when they exist on ≥ 90% of the option days (`kindOk`).
- ITM / OTM go 1 – 20.
- Field: Option opens `OptionPick`.
- Strike "Same as <indicator>".
- From / to are limited and clamped to the days the quant's option choices exist (`span`, `fit`).
- Trading times 09:15 – 15:29.

**Move to production:**
- `deploy/export-market.ps1` (local) packs:
  - `market.tar` (data/market + data/blocks);
  - `catalogue.sql` (the market tables only: manifest, expiries, spot_daily, depth, quality, jobs — loaded as one transaction);
  - SHA-256 files.
- `deploy/import-market.sh` (server):
  1. checks the checksums;
  2. pauses the downloader and the engine;
  3. loads the list (`psql -1`; a failure changes nothing);
  4. replaces the data folders;
  5. restarts.

**Tests:**
- `data_test.py` runs in a throwaway stack (`dt/compose.yml`, own DB + folders, the stand-in Fyers with a symbol list). It covers:
  - the plan, the download and the update to today;
  - merges, nightly, blocks and coverage.
- `engine_unit.py` §6: option blocks, option indicators recomputed independently, legs on the indicator's contract.
- `lens_app_test.py`: the option indicator and "Same as" in the builder.
- `admin_market_check.py`: a read-only check of Market data and Bulk download.
- Export/import tried end to end on a throwaway "server" stack (a broken list changes nothing; a good one gives identical counts).

## Round 32 (2026-11-24): the data console (Hyperplane ⚙ Admin → Lens admin → Fyers Data Lab → Data console)
Owner: "a better data management console in the admin — what data I have, from and to; load specific data before and after what I have;
one index alone; very user friendly; for governance and maintenance". It replaces the Market data and Bulk download tabs.

**What the console shows:**
- One card per index, with a row per data set (index minutes, futures, weekly options, monthly options).
- Each row (`lab.coverage`):
  - its state (Complete / Has gaps / Loading / Not loaded), from → to;
  - a time line since Fyers' first day (`avail_from`: the History depth finding for the index, else `fno_from`);
  - contracts, strikes per expiry, size;
  - missing: trading days without index minutes, or unstored expiries between the first and last stored one.

**Load pop-up** (a `bulk` job):
- Which days:
  - Newer days: `starts` per index = the data sets' own first days, up to a date;
  - Older days: from a date to the day before the newest first day;
  - A date range;
  - Everything Fyers has.
- Before it starts, `POST /internal/admin/fyers/estimate` shows requests, time (Fyers' recent ms per request) and size.
  - It uses the known expiry lists and what is stored, and a calendar count for stretches not listed yet.

**Delete pop-up** (a `delete` job, run by the worker):
- Index (or all), data set (or all), everything / before / after a date. Whole pieces only (index pieces; futures and options by expiry).
- `POST /preview` shows what goes first.
- "Clear everything" needs `confirm: "CLEAR"`. It keeps the index levels and expiry lists.
- If an index has no minutes left, the block build removes its blocks.

**Bring everything up to a date** (an `update` job):
- `lab.update_params` = every index and data set that has data, from its own first day.
- Monthly counts only when monthly contracts were loaded over their full window; a weekly load also stores the month's last contract for 16 days.
- The evening `nightly` job uses it too; the admin can switch it off (`fyers_settings.nightly_on`).

**Rules and record:**
- One data job at a time (bulk / update / delete / speed / nightly).
- Activity log = `fyers_jobs` (the last 200: who, what in words, result), with Excel export.
- Hyperplane proxy allowlist: `estimate`, `preview`.

**Tests:**
- `data_test.py` §6 (throwaway stack): the console's coverage, the estimate against what is planned, older days, update, delete before / after, clear everything.
- `console_test.py` (real local, read-only except the owner's requested Clear everything).

## Round 33 (2026-11-24): futures from 2019 in the builder, faster loading, smooth growth, search limits from the admin
**Builder:** with an option leg or option indicator, the dates stop at the option data. The hint says the index and futures go further back;
**Use all stored dates** sets the widest range.

**Loading:** `blocks.build` also writes `{INDEX}/_year/{YYYY}.npz` + `.json` (index and futures minutes plus day metas). `Market` reads them,
and falls back to the day files for older blocks. A 7-year load took 22 s from about 5,000 small files.

**Search (`engine/optimise.py`):**
- Each tested setting keeps one compact row (`FIELDS` for first part / unseen part / whole period / the 4 walk-forward pieces), not its
  trades, so lakhs fit. The best setting and the walk-forward choices are re-run at the end for their curves and Monte Carlo.
- New target **smooth** (default): the R² of the cumulative daily profit × 100, cut by (⅓ ÷ the best day's share of the profit) when one
  day made more than a third. `best_day` is shown too.
- Values per number up to 10,000; up to 8 numbers; indicator settings 0 – 1,00,000.

**Limits:**
- `lens_limits` holds `opt_max_combos` (default 2,00,000) and `opt_max_hours` (default 12).
- Set in Hyperplane ⚙ Admin → Lens admin → Fyers Data Lab → Backtest data → Search limits (`POST /internal/admin/bt/limits`).
- Lens enforces them, and shows the expected time from the quant's measured seconds per test.

**The api() error** names the field and the reason (no bare "Something went wrong").

## Round 34 (2026-11-24): machine & speed from the admin (the laptop uses 12 cores; the server stays small)
**Docker shares** come from `lens/.env`:
- `ENGINE_CPUS` / `ENGINE_MEM` and `WORKER_CPUS` / `WORKER_MEM`;
- server defaults are 1.5 / 1536m and 1.0 / 768m;
- the owner's laptop (Ultra 9, 32 GB; Docker on Windows has 16 GB) uses 12 / 12g and 2 / 2g.

**Admin settings** live in `lens_limits`: `dl_at_once`, `engine_workers`, `search_cores`. The engine reports what its container may use in
`machine` (cgroup cpu.max / memory.max). They are set in Hyperplane ⚙ Admin → Lens admin → Fyers Data Lab → Backtest data → **Machine & speed**:
- the server: 1 · 2 · 1;
- the laptop: 6 · 4 · 10.

**Downloads** (`lab.run_bulk`):
- `at_once` lanes, each with its own DB connection, each claiming pieces with `FOR UPDATE SKIP LOCKED` (`_claim`).
- Per-file locks guard the futures merges and the option packing.
- One shared limiter in `fyers.py` (`_SEC` / `_MIN` / `_PAUSE`): 80 % of the plan for all lanes together, and a limit hit pauses every lane.
- A job reads `at_once` when it starts (pause and resume to change it).
- Measured on the laptop: 43 → ~310 requests a minute, 0 failures.

**Engine:**
- The pool is 16; "backtests at once" is read every turn; one worker stays free while a search runs.
- A search uses `min(search_cores, the container's cores)` forked processes (`optimise._eval`, the market data shared copy-on-write), and
  gives the same result as one core (`opt_unit.py`).

The Intel Arc graphics chip is not used (numpy on the CPU).


## Round 35 (2026-11-24): goals with priority, slippage on the result page, Local / Server switch, a safer Fyers rate
**Goals** (optimiser), in `engine/optimise.py` `GOALS`:
- Steady growth `smooth`, Less drawdown `max_dd`↓, More profit, Good Kelly, Good Sharpe ratio, Fewer trades↓, Winning probability, Profit ÷ drawdown.
- They are picked in order on the search page (`GoalPicker`, ↑ ↓ ×). The n goals weigh n, n−1 … (3 goals: 50 · 33 · 17 %).
- The score (0 – 100) = the weighted percentile of each setting among the settings with enough trades (`score`, `pct`; ties share their place).
- The smart search rescoring runs every generation (`rescore`); walk-forward picks by the score on its training days.
- The job stores `goals` and `target: "score"`. Old jobs with one target still show.

**Slippage** is no longer in the builder:
- On the result page (`#r-slip`), `stats.withSlippage` takes the run's own slippage out of every fill and puts the typed one in.
- The exits stay where the run made them. It is exact for exits by rule or end time (the engine at 0.5 % vs the page: within ₹0.01 a trade). With
  a stop loss or take profit in %, the engine's levels would move with the fill, so the result there is close, not exact.
- Portfolio trades carry `_slip0` from their own run. The search page has its own slippage (`OptIn.slippage_pct` → `base.options`).

**Machine & speed** has a Local / Server switch (`lens_limits.profile`: server / local / custom):
- Server: 1 · 2 · 1 · 20,000 · 4 h;
- Local: 6 · 4 · 10 · 2,00,000 · 12 h;
- editing a number makes it "custom". The laptop is set to Local.

**Fyers rate:**
- At ~390 requests a minute Prime returned 429 twice (18:16 and 18:29 IST), although the plan says 500.
- `fyers._CAP` now holds every lane to ≤ 300 a minute (`FYERS_MAX_PER_MIN`), and after a hit to 80 % of the rate that hit.
- Job 43 (NIFTY weekly) is waiting until 00:05 because of the 2-hits-a-day stop.

Tests: `opt_unit.py` (goals), `lens_app_test.py` (goal picker, result-page slippage, `slip_check.mjs` vs the engine) pass.

**Internet drops are never "no data"** (found the same evening):
- When the laptop's internet dropped (15:21–15:39 and 17:00–17:20), `fyers.call` used to give back the failed answer.
  - 77 NIFTY weekly expiries (Nov 2020 – Nov 2022) were cached with empty contract lists, so none of their pieces were planned.
  - 214 pieces were marked `no_data`.
- Now, after 4 tries, `call` raises `fy.Offline` (a `NotConnected`). The piece goes back to pending and the job waits 2 minutes, then goes on.
  - `lab.contracts` never keeps or trusts an empty list.
- Repaired: the empty lists were cleared, every `no_data` / `failed` piece was reset to pending, and job 43 was resumed (it re-plans). All 374 real
  expiries 2019-10 → 2026-11 now have pieces.
- 2023-03-30 and 2023-06-29 are holiday dates: those contracts expired the day before and are included.
- Test: `offline_unit.py`.

## Round 36 (2026-11-24): many more indicators, CPR by day / week / month and category, Math and Previous value
**The owner's request:** "CPR works only on the daily — and I need the weekly CPR; Fibonacci CPR, classic as default, other CPRs as well"; "the
indicator count is very less — ADX, Half Trend, Chandelier exit"; plus the list of indicators they use.

**`engine/indicators.py`** has 32 types:
- **Price:** candle (shift), last N candles, yesterday's candle (days back), candle at a time (start–end, end not included; known from its last
  minute), VWAP (price typical / close / hl2 / ohlc4).
- **Moving averages:** SMA, EMA, WMA, HMA.
- **Trend:** Super Trend, Half Trend (everget), Chandelier exit (everget, use_close), Parabolic SAR (TradingView's ta.sar), ADX (+DI / −DI),
  Aroon, Ichimoku (the cloud now = span shifted displacement − 1, plus the spans ahead), MACD.
- **Momentum:** RSI, Stochastic, Stochastic RSI, CCI, Williams %R, Fisher, ROC, Momentum.
- **Volatility:** ATR (smoothing Wilder / SMA / EMA; SMA is our reading of the owner's "Moving Average For ATR" — to confirm), Bollinger,
  Keltner (EMA ± k × ATR, TradingView), Donchian (lag = the N candles before).
- **Levels:** CPR — basis day / week / month, category classic (default) / Fibonacci / Camarilla / Woodie.
  - Outputs: pivot, BC, TC (TC the upper edge), R1–R4, S1–S4, width % = (TC − BC) ÷ pivot × 100, and range 1 narrow (≤ narrow) / 2 moderate /
    3 wide (> wide).
- **Volume:** MFI, OBV (futures / options only).

**Day-based types** (`DAILY`: cpr, yesterday, candle_at) ignore the candle interval: tf is forced to 1. `compute(spec, base, days)` now gets the
dates (week = ISO week, month = calendar month).

**Choice settings** are strings (`CHOICES`); the candle-at times are `TIMES`. The `/api/bt/info` catalogue sends `choices` and `daily`.

**Strategy** (`strategy.py`):
- `{"type": "math", "left", "op", "right"}` and `{"type": "prev", "of", "out", "n"}` are items in the indicators list. Each may use only the
  items above it (prev only of a real indicator).
- `normalize` turns them into operand trees: math → `{"math": …}`, prev → `{"ind", "out", "ago": n}`. The engine sees only real indicators.
- Each real indicator gets `agos` ([output, k] pairs). `compute` returns `"<out>@<k>"` (k of its own candles back, at bar level), and
  `sim.operand` reads it. Option indicators do the same per contract: at 09:15 "1 back" is that contract's previous day.
- Warm-up adds the candles back. Weekly CPR = 10 days, monthly = 45.

**Builder:**
- The type list is grouped (optgroups).
- Math shows left [+ − × ÷] right from the items above. Previous value: indicator / output / candles back.
- Choice settings are selects; the candle-at times are time inputs. No interval for CPR / yesterday / candle at; there is a CPR note.
- An item a Math / Previous value uses cannot be deleted, and renames carry over.

**Optimiser:** `knobsOf` skips math / prev and the interval of the day-based types. More whole-number settings were added to `INT_PARAMS` / `INT`.

**Checked:**
- `ind_ref.py` (pandas-ta + TA-Lib in a throwaway python:3.12 container): ADX / ±DI, Williams %R, CCI, MFI, OBV equal TA-Lib to 1e-9. Keltner,
  Aroon, Fisher, Ichimoku, Stochastic, Stoch RSI, WMA, HMA, ROC, Momentum, RSI, ATR and Donchian lag also match.
  - Parabolic SAR = TA-Lib on > 90 % of candles and the same side on > 97 %. TradingView tests the reversal before the two-candle limit, so a
    flip can be one candle apart.
  - Half Trend and Chandelier are checked by their rules. CPR is checked by hand for every kind and basis; candle at, yesterday and last N too.
  - pandas-ta 0.4.71b0's own CCI is wrong, so the test uses TA-Lib.
- `ind_engine.py` (on the made-up market): Gap % via three math steps, RSI − previous value, weekly Fibonacci CPR = the previous week, all 32
  types with "2 back", an option RSI one candle back, and the checker's refusals.
- `engine_unit`, `opt_unit` and `lens_app_test` (+ the new builder section) pass.

**Fyers, the same evening:**
- A third limit hit came at a steady 300 a minute after 27 minutes. Two of the three hits were lost from the count: the 429's log row was rolled
  back with the piece.
- Now a 429 is committed at once. The limiter is ≤ 5 a second (`FYERS_MAX_PER_SEC`) and ≤ 250 a minute; after a hit, one a second fewer.
- The two lost hits were written into `fyers_calls`. Jobs 43 and 45 wait until 00:05 / 00:10.

## Round 37 (2026-11-24): builder Phase 1 and the Parameter Sweep page
**The owner's list, built phase by phase** (owner's choice):
1. The UI: full width, legs, search, brackets, pairs — done this round.
2. Trailing stop loss (+ book profit P1 / P2, then X / Y) and transaction / daily targets.
3. Leg-performance conditions (Case 1 Leg 1 Profit %, Already exited …) and adjustments ("Adjust when …" → open / close legs).
4. Positional trades.

**The owner's answers:**
- Transaction SL / TP in % = combined P&L ÷ (Σ entry price × qty) × 100; ₹ = rupees; Pts = the legs' points added.
- Each adjustment runs at most **once per trade**.
- A positional trade closes **N trading days before expiry** (0 = on expiry day) at the close time.

**Phase 1:**
- **Page width:** `.page` has no max-width.
- **Search picker:** `ui.jsx Pick` — type to narrow, ↑ ↓ Enter, Esc; fixed-position pop-up. It is used for the condition values and the indicator type.
- **Conditions:** each block reads as a sentence (`.cond-say`).
- **Legs:** one line each (`.legs .opnd` nowrap).
- **Straddle / strangle:** + Straddle (ATM CE + PE, sell) and + Strangle (OTM 2) add two legs linked by `pair`.
  - A change to one leg is made to both, except CE / PE. Choosing OTM n names it a strangle.
  - Unlink; removing one leg unlinks the other. A future or "same as" strike unpairs. The engine ignores `pair`.
- **Math formula:** `{"type": "math", "expr": [operand | {"op"} | {"paren"}]}`. `strategy._expr` parses it with shunting-yard: brackets, then × ÷, then + −, left to right.
  - Plain refusals: an unclosed bracket, a sign with no value, two values side by side. The old left / op / right still works.
  - UI `Formula`: chips, + Value… picker, ( ) + − × ÷ ⌫ Clear, and "✓ Complete / Close n brackets".

**Parameter Sweep** (the optimiser renamed — owner: "a name the top quant companies use"). Each run is "Sweep S<id>" under its quant.
- **Setup:** sections Indicators (grouped per indicator, with "used in the entry / the exit") · Entry levels · Exit levels · Legs; one compact
  grid row per number.
  - An indicator read directly by both the entry and the exit gets "Entry + exit / Entry only / Exit only". `optimise.split_scope` gives
    that side its own copy (`<id>_exit`, "RSI 14 (exit)"), repoints that side's conditions and moves the knob.
  - Math / prev keep the original.
  - "Rank and test" is compact (segmented Search / Unseen). A sticky bar holds the total, the time and Start.
- **Report:**
  - The top 10 settings' curves (`top_equity`, `TopCurves`): #1 in --c1, the chosen one in --c2, the rest grey. Click a line or #n → the
    setting's details and Run.
  - Sortable ranking: click a column; Shift + click adds the next sort; "Back to the ranking".
  - Monte Carlo bars are buttons: range, share, % lower / higher, where the actual result falls.
  - "Robustness" heading over importance, grid, walk-forward and Monte Carlo.
  - **Run as a new quant opens a new tab** (`window.open` before the API call); the dashboard stays.

**Checked:** `ind_engine` (formula order / refusals), `opt_unit` (split_scope, top curves), `lens_app_test` (135 checks: pickers, sentence,
formula with brackets, straddle → strangle linked edits, sections, scope control, curves pick, multi-column sort, MC bar, Run in a new tab).

## Round 38 (2026-11-24): the data and Lens always in step; dates inside the data; safe rebuilds
**Always in step:**
- The backtest data had been built at 15:11, before the NIFTY weekly load, so Lens saw options only from Jul 2026.
- `lab.blocks_sync` now queues a build of every index whose manifest changed since the last build:
  - after every data job, however it ended;
  - every 30 minutes inside a long download (`run_bulk`'s progress loop);
  - from the worker loop.
- `/api/bt/info` gives each index `dates`, `built_at`, `behind` and `refreshing`. The builder says "Backtest data as of …".

**Dates:**
- `main.date_window(s)`: the index's days ∩ every option kind the quant uses (legs + option indicators). The start is moved past the warm-up
  (`blocks.trading_days`).
- `_check_strategy` refuses dates outside it in plain words; the builder clamps From / To the same way (`span` / `fit` with `warmOf`).

**Safe rebuilds:**
- A run started before a swap read files of the new build ("No such file … opt_2026-11-17.zst").
- `blocks.build` now keeps the replaced copy as `<idx>.v<built_at digits>` for `KEEP_OLD` (3 h). `Market` remembers `built_at` and reads via
  `version_dir`, so a running backtest finishes on the copy it started on. Test: `swap_unit.py`.

**Console:**
- An expiry date on a market holiday (Fyers lists both, e.g. 30 Mar / 29 Jun 2023) is not "missing".
- Expiries Fyers answers "no data" for are shown as "n with no data at Fyers".
  - NIFTY Jun-2023 monthly options (23–28 Jun 2023) are not at Fyers: checked with the normal name, a month's range and the weekly-style
    names (refused).
- "Fill gaps" loads the range of that row (only what is missing).
- The load estimate says how many contracts already have days stored (a monthly contract's last week came with the weekly load) and uses
  the lanes and the limiter for its time.
- A quant whose run failed may run again unchanged (`Run again`).

## Round 39 (2026-11-24): NIFTY checked end to end on the real data
**Expiries:** every one of 1,761 option days' current-week and current-month expiry equals Fyers' list (holiday dates removed): 0 wrong.
Thursday until mid-2025 (Wednesday before a Thursday holiday), Tuesday from Sep 2025 (Monday before a holiday).

**Monthly in the builder:** a near-contract-only weekly load keeps a monthly contract only for its last week (424 of 1,761 days). Partly
stored expiries are now offered with "(stored on n of m days)" (`kindTxt`, `avail.some`) instead of hidden. The admin's monthly load adds
the earlier weeks (~9,239 requests).

**Strikes** (`optind.pick(…, step)`):
- ATM = the index close of the signal minute rounded to the index's strike step; ITM / OTM n = exactly n steps from it.
- A strike not stored that day → the trade is skipped ("the chosen strike is not stored that day"), never a neighbour counted along the
  list. Fyers has no NIFTY 23-Mar-2023 17000 CE / PE, so the old index counting picked 50 points off there.
- Checked on the real data: 14,970 ATM / ITM / OTM picks, 0 wrong (4 skips, those days). The premium "nearest / at or below / at or above"
  equals a brute force on 825 picks of steadily falling chains.

**Start date:** when an indicator or an option choice needs a later start, the builder moves From and shows "The start date moved" — which
indicator, how many trading days, from when the data is stored (`#b-moved`).

Tests: `engine_unit`, `ind_engine`, `opt_unit`, `swap_unit` and `lens_app_test` (139 checks) pass.

## Round 40 (2026-11-24): the Lens admin redesigned; every F&O stock in the data console
**The script list:**
- `fy.INDICES` is now the live list of every script. `BASE_INDICES` (NIFTY, BANKNIFTY, SENSEX) is always first, then the rows of
  `lens_scripts` (`load_scripts`, every ≤ 30 s: the API middleware, the worker loop, each engine job).
- `refresh_scripts` reads Fyers' public NSE_FO / NSE_CM lists (no sign-in, not counted): 222 underlyings with futures. The F&O stocks get
  their -EQ spot symbol, today's lot and the strike step (the commonest gap of the nearest options); the other F&O indices get their -INDEX one.
- A stock's options are off until the admin switches them on (`options_on`). A spot-only stock can be added by hand (`grp = 'spot'`).
- `optind.STEP` reads the live list.

**Stocks work through the same paths:**
- Checked with RELIANCE: Fyers' expiry-dates / underlying-symbols / historical-data accept `NSE:RELIANCE-EQ`.
- A stock's futures are named directly (`NSE:<SYM><YY><MON>FUT`), so no contract-list request is needed.
- `GROUP_SETS`: an index has spot · futures · weekly · monthly; an F&O stock spot · futures · monthly; a spot stock spot only.
- Probes (depth / coverage) stay on the three base indices.
- The coverage summary gives scripts with nothing stored a quick empty row (no queries).
- Fyers renames old stock option contracts for corporate actions (RELIANCE Jan-2024 strikes ~1,240 while the future traded ~2,600) but
  does not adjust prices. Spot / futures across a split or bonus jump — to handle before stock backtests are trusted.
- **Size:** a first load of all 218 F&O stocks (spot from Jul 2017 + futures from Oct 2018) ≈ 29,900 requests, ~2 h, ~11 GB.

**Admin** (Hyperplane `lens.jsx` / `fyerslab.jsx`):
- **Header:** one row — the title, the tabs Data console · Up to date · Backtest data · Fyers & limits · People (badge = waiting) ·
  Sign-ins, and the status in the corner (Fyers · name · plan · consent · GB · "loading …"). The intro line and the five tiles are gone.
- **Data console:** search; groups With data · Indices · F&O stocks · Spot · All (with counts); one row per script (spot / futures /
  options state and dates, size, updated, Load…).
  - "Add options" on a stock; a row opens its data sets (Timeline, Missing, Fill gaps / Load / Delete, the backtest data).
  - Refresh list, + Add a stock (spot), Upkeep, Activity log.
- **Up to date:** bring stored data up to a date, or the first load of scripts not loaded yet. Choose all / groups / scripts (search +
  chips) and the data (spot · futures · options — options only where switched on), sized before it starts (`estimate` with `pick`; the
  update job reads `params.pick`). The evening-update switch and the jobs list are there too.
- The Load / Delete dialogs choose any script (a filter + a grouped list).

**Lens builder:** the instrument list = the three indices + every script with backtest data. The cumulative P&L chart is taller (320 px).

**Checked:** `admin_ui_check.py` (read-only: header, corner, tabs, groups, search, options on → off, a row opened, Up to date sized for
picked scripts and for groups, Fyers & limits, nothing started).

## Round 41 (2026-11-24): the Parameter Sweep's robust pick
**The owner's ask:** "not more charts — a really meaningful way to identify the best one"; chosen: all four checks. In `engine/optimise.py`:
- **FIELDS** gains `skew` and `kurt` (of the daily returns). Each row also carries Σ and Σ² of daily profit in `BLOCKS` = 8 equal
  stretches of the ranked part (the last 16 numbers).
- **`Search.robustness`** — each check 0 – 1:
  - **plateau:** the mean standing (percentile of the ranking number) of the setting and its tested ±1 neighbours on every knob, × (0.5 +
    0.5 × the share of neighbours tested). Vectorised with mixed-radix keys.
  - **walk-forward:** ½ × the profit rate on the unseen days ÷ the rate on the ranked days (0 – 1) + ½ × the later walk-forward pieces it
    made money in (of 4).
  - **deflated Sharpe (Bailey & López de Prado 2014):** Φ((SR − SR₀)·√(T−1) / √(1 − γ₃SR + (γ₄−1)/4·SR²)), with the daily SR,
    SR₀ = √Var(SR)·((1−γ)Φ⁻¹(1−1/N) + γΦ⁻¹(1−1/(Ne))) and N = the settings with enough trades. Normal quantile by Acklam.
  - **consistency:** ½ × the profitable stretches + ½ × the mean standing per stretch.
  - **score** = 100 × the average of the four.
- **PBO (CSCV):** for the 70 ways to take 4 of the 8 stretches, the best Sharpe on those 4 is ranked on the other 4; λ = logit(rank);
  PBO = share of λ ≤ 0.
- **The recommended setting** = the most robust among the top quarter by the ranking (`summary.robust`, with `checks` ✓ / ✗ and
  `same_as_best`). `summary.best` stays the raw top. Monte Carlo is of the recommended setting (`mc_of`); the top curves include it
  (`robust: true`).
- **The smart search** also tests the ±1 neighbours of its 10 best (`probe`).

**Screen:**
- "Recommended settings" with "Robustness n / 100" and the checklist, incl. the sweep's PBO.
- When the raw top differs, a note names it, says it is less robust, and that it stays #1 in the ranking.
- The ranking gets a sortable Robust column; "★ Recommended" among the top curves.
- A Robustness card: PBO with a verdict, settings tried, the luck bar (SR₀ annualised), recommended vs the top score.

**Run as a new quant** sends `fit_dates`: a winner needing a longer warm-up gets its start moved to the earliest allowed day (`moved` in
the answer) instead of a refusal.

**Checked:**
- `opt_unit.py` on made-up numbers with known answers: a broad hill + a lone spike that ranks first → the plateau favours the hill top and
  the recommended setting comes from the hill; steady blocks beat one good block; a standout Sharpe > 0.95 deflated, the crowd < 0.35;
  PBO of pure noise ≈ 50 %, of one truly better setting ≈ 0 %.
- On the market: Monte Carlo = the recommended setting's trades; the checklist; PBO present.
- `lens_app_test` (140) passes.

## Round 42 (2026-11-25): inside a trade — trailing stop loss, transaction / daily targets, adjustments, leg numbers in conditions
**The owner's ask (with the Tradetron screenshots):** trailing SL (X / Y, Book profit P1 / P2), transaction and daily SL / TP, any number of
adjustments (open a new leg / close a leg) with the legs' own performance in the conditions. Rules chosen by the owner: transaction % = of
the money at entry; each adjustment runs once a trade. Positional trades are still to come.

**Strategy** (`strategy.py`):
- **Leg:** `trail: {x, y(, book: {p1, p2})}`. Without Book profit a stop loss is needed; P2 must be below P1.
- **Case:**
  - `targets: {sl, tp}` (unit pct / rs / pts);
  - `adjustments: [{name, when, actions: [{do: "open", leg} | {do: "close", leg: n}]}]` — ≤ 20, ≤ 10 actions each;
  - legs are numbered 1 … n, then the opened legs in order (≤ 30 in all).
- **Options:** `daily: {sl, tp}` in ₹.
- **Operand:** `{"leg": n, "field": f}` — `LEG_FIELDS`: profit / loss %, ₹ and points, LTP, entry / exit price and time, minutes since
  entry / exit, entered, exited, exited in profit / loss, moved to cost, stop-loss trails. Only in Exit when and adjustments.

**Simulation** (`sim.py`, `manage`), each minute:
1. The legs' SL / TP inside the minute, then `trail`: the best profit % so far (the minute's high for a buy, low for a sell) moves the stop,
   never back.
2. Only while a leg is open: transaction targets on the trade's profit at the minute's close (`mtm`: profit, points added, money at entry),
   then the daily ones (the day's closed trades + this one → closes and stops the day).
3. Exit when.
4. The adjustments not yet run: their orders at the next minute's open; an opened leg chooses its strike then.

A condition that reads a leg is worked out minute by minute (`reads_legs`, `cond_at`, `sval`, `leg_value`); the others stay whole-array.
- A trade whose legs are all closed stays open only while an adjustment that opens legs has not run (until the end time).
- Leg records carry `em`, `entry_time`, `adj`, `trails`. `leg_curve` takes the leg's own entry minute (zeros before).

**Builder:**
- A Trailing SL column (a pop-up like Tradetron's: Book profit, P1 / P2, X / Y, Clear).
- Transaction targets per case and Daily targets in Trading (`TargetPair`).
- Adjustments: "Adjust when" + orders — Open a new leg (the legs row, numbered) / Close a leg (a list of every leg with its number).
- The search picker offers each leg's numbers in Exit when and the adjustments. Empty targets are left out on saving.

**Result:** the trade's legs show when each opened ("by Adjustment …") and "stop trailed n×". The leg chooser names adjustment legs.

**Checked:**
- `adj_unit.py` — each feature against a separate minute-by-minute working of the raw prices:
  - trailing plain (82 trades, 48 trailed exits) and Book profit (65 locked, each kept ≥ the lock);
  - transaction SL ₹900 on a straddle; transaction TP 8 %; daily SL ₹600 (65 days stopped);
  - leg 1 exits in loss → leg 2 opens next minute, once; leg 1 20 % up → leg 2 closes; exit after 30 minutes in;
  - the checker's refusals.
- `engine_unit`, `opt_unit`, `swap_unit` and `lens_app_test` (144) pass.

## Round 43 (2026-11-25): stock splits and bonuses
**Why:** Fyers keeps a stock's old prices as they were. RELIANCE, for example, halves at its 1:1 bonus of 28 Oct 2024, so an indicator or
a backtest across that day sees a fake crash. Indices are never adjusted.

**Blocks** (`blocks.py`):
- `detect_actions(days, spot)`: the day's open against the day before's close, and the day's middle close against the day before's, both
  within 3.5 % of one standard ratio (`SPLIT_RATIOS` — ½, ⅓, ¼, ⅕, ⅒, ⅔, ⅖, 1/20).
  Small ratios (a 1:3 bonus = ¾, 1:4 = ⅘) look like real falls, so the admin adds them by hand.
- `build(idx, …, actions)`: every price before an ex-date × the ratios of the ex-dates after it; volume and OI ÷ the same.
  Spot and futures, for `grp` fno / spot only. The summary keeps `corp_actions` and `detected`.

**Table `lens_corp_actions`** (`fyers.CORP_SCHEMA`): symbol, ex_date, ratio (0 – 1 = price after ÷ before), source detected / admin, `on_`,
note. The blocks job passes a stock's rows to `build` and stores newly detected ones. Rows switched off are neither applied nor found again.

**Admin:** `/internal/admin/corp` (add / switch on-off / remove → queues that stock's blocks rebuild); status `market.corp`; Hyperplane
`/api/admin/lens/corp`. In the data console, an expanded stock row has a Splits & bonuses panel (list, applied switch, add by hand). An index
row has none.

**Checked:** `corp_unit.py` (8):
- a 1-for-2 split is found and applied, with no jump left;
- volume × 2 before it;
- switched off → the raw jump stays;
- a ⅘ bonus added by hand is applied;
- no false alarm on index data, and an index is never adjusted.

`admin_ui_check` (17) covers the panel and the ratio refusal. Still to do with real data: compare RELIANCE around 28 Oct 2024 once the
stock data is loaded.

## Round 44 (2026-11-25): positional trades, sweep over the newer settings, quick re-entry
**Positional** (owner: "based on the expiry it needs to close"; rule chosen: close N trading days before the expiry):
- **Option:** `options.positional = {days_before: 0 – 20}`.
- **Holding overnight:** a trade isn't closed at the end time. It is watched to 15:29, and the next day continues from 09:15; stop losses
  are checked at the open as usual, so a gap fills at the open.
- **Closing:** at the end time of the trading day N before the nearest expiry of its open legs (`close_plan`). If that day is already past
  at entry, it closes the same day. At the latest it closes on the last day of the test ("end of the test").
- **Contracts:** a held leg keeps its contract (`roll`: the same expiry and strike, a futures leg by its expiry string, ref
  `["fut", k, expiry]`). Missing minutes keep the last price (`L["last"]`).
- **State across days:** the trade's state (`tr`: legs, done adjustments, cross memory, leg numbers, `segs`) carries over. Legs keep
  `eg` / `xg` (day index × 375 + minute), so `since_entry` counts across days.
- **Daily targets:** count only the held trade's change since the previous close (`base`).
- **Records:**
  - the trade gets `exit_day` and `days`; its legs get `ed` / `xd`;
  - `trade_curves` draws every day, and `trade_path` labels the times with the day;
  - metrics, the optimiser and `stats.js` count a held trade on the day it closed.

**Re-entry** per leg: `reentry: {after: sl | tp | any, mode: asap | cost, times: 1 – 10}`.
- **asap:** at the next minute's open, by the leg's own strike rule (a fresh pick).
- **cost:** the same contract, the minute after a minute closes back at the entry price; the trade stays open meanwhile.
- **Leg number:** a re-entered leg keeps it (conditions read the newest one), has its own SL / TP and records `re`.
- **What does not re-enter:** a leg closed by the exit condition, a target or an adjustment.

**Sweep** (`knob_path`): these can also vary:
- the trailing X / Y and Book profit P1 / P2;
- the re-entry times;
- the trade's SL / TP and the daily SL / TP;
- the positional days;
- the adjustments' levels.

A knob's `also` gives other numbers the same value. The setup screen makes a straddle / strangle one row per number, "varied together".
New sections: Adjustment levels, Trade & day.

**Builder:** a Positional switch with "close N trading days before the expiry" ("Close on the last day at"), and a Re-entry column (6 choices
+ times; a pair changes together). **Result:** exit day, "held N days", the leg's day, "re-entry n"; the trade chart over the days.

**Checked:**
- `pos_unit.py` (14) against a separate day-by-day working of the raw minutes:
  - held to expiry, 0 / 1 / 2 days before;
  - a stop loss on a later day;
  - futures;
  - the chart of a 5-day trade;
  - the daily SL counting only the day's change.
- `re_unit.py` (11): asap (a fresh ATM pick), cost (the same contract), after a TP, none after the exit, positional with cost re-entry.
- `knob2_unit.py` (10).
- `ui_new_test.py` (16, browser).
- No regressions: `adj_unit`, `opt_unit`, `engine_unit`, `ind_engine`, `swap_unit`, `offline_unit`, `corp_unit` and `lens_app_test` (144)
  all pass.

## Round 45 (2026-11-25): 100 % data — the SENSEX futures failures, wrong "no data", short contract lists; console polish; tab icon
**What failed:** 77 SENSEX futures pieces, plus 2 SENSEX index pieces.
- **Futures:** Fyers' expiry list gives a futures contract for every SENSEX weekly (`BSE:SENSEX23908FUT`). These have no minutes at Fyers;
  the few that answered hold other days (`24N01FUT` ends a month before its date). It also lists one monthly contract under two dates
  (`25JANFUT` on 28 and 31 Jan 2025; it stopped on the 28th).
- **Knock-on effect:** that list also decided "monthly" for options, so every SENSEX expiry looked monthly.
- **Index pieces:** the 2 SENSEX index pieces lie before Fyers' minute history (Feb 2019).

**Fixes** (`lab.py`):
- **`monthly_futures`:** a futures expiry stays only when its contract is month-named (`MONTH_FUT`) and this is the contract's first date.
  The others are dropped with their pieces and files. It runs in `plan_bulk` for the 3 base indices.
  Result: SENSEX 129 → 43 futures expiries; BANKNIFTY drops its 2 holiday / rule-moved duplicates (29 Jun 2023, 28 Mar 2024); NIFTY is
  unchanged.
- **Before-history refusals:** "outside the available historical data" → `no_data` ("before Fyers' minute history").
- **Wrong "no data":** `BANKNIFTY24MAR47000CE` and `NIFTY23JUN18800CE` returned 1,875 / 2,625 rows when asked again, though their pieces
  had all come back empty.
  - New status `recheck`: a first empty answer is asked once more at the end of the job (`_claim` orders rechecks last); only a second
    empty answer is `no_data`.
  - Every earlier `no_data` was set to `recheck` once (1,541 pieces).
- **Short contract lists:** `repair_list` runs inside `contracts()`. Fyers listed 12 options and no future for SENSEX 24 Sep 2026, though
  `SENSEX26SEP75100CE` and `SENSEX26SEPFUT` have minutes.
  - When a list has under half the options of the expiries around it, the strikes of the two nearest expiries are added under this
    expiry's own name.
  - A month-named list on the month's last expiry gets its future. The list is marked `repaired`.
  - Sept 2026: 414 contracts and the future (22,147 rows).

**Console** (`fyerslab.jsx`):
- **List cells:** every list cell is one width (176 px) with a coverage bar (Fyers' first day → today). The options column always has a
  Weekly and a Monthly slot, so rows line up.
- **Running card:** four tiles are back (pieces %, speed, time left, stored GB / failed).
- **Stock options:** a stock has Remove options in its row (asks; stored options stay unless deleted).
- **Upkeep:** each button says what it does.

**Tab icon:** the Lens web image never copied `public/` (Dockerfile), so `/favicon.svg` answered with the page. Fixed, and drew a new icon:
a small neural network whose path rises over a bar chart.

**Checked:**
- `fut_fix_unit.py` (9), on a scratch copy of the tables, never the real database.
- The probes: 13 single Fyers calls in all.
- `dc_shots.py` (read-only screenshots).
- **"SENSEX shows a huge gap / Fill gaps does nothing":**
  - The 3 SENSEX "missing" expiries (1 Nov 2024, 10 Jan 2025, 31 Jan 2025) are dates whose Fyers contract list has no options; they came
    with the weekly-futures dates. Nothing can be fetched, which is why Fill gaps planned nothing.
  - `coverage` now leaves such dates out (`no_opts`).
  - After the fixes every set of NIFTY / BANKNIFTY / SENSEX is ok: 0 missing, 0 failed.
  - The earlier mix of SENSEX weekly / monthly came from the futures list.
- **Late archives:**
  - SENSEX 12 / 19 Nov 2026 strikes above 81,700 (at the money) answered empty three times. Fyers' archive of a recent expiry can come late.
  - `update` / `nightly` now re-ask the empty option pieces of the last 30 days' expiries, at most once a day.
- **Recovered by the re-ask:** NIFTY 99 contracts (June 2023 monthly), BANKNIFTY 130 (March 2024 monthly).
- **"Why so many waiting for Up to date — just one day is pending"** (1,349 requests):
  - The day was 24 Nov 2026, a market holiday (Guru Nanak Jayanti), and some contract windows started on holidays (29 Jun 2023, 28 Mar
    2024). Each such day was counted as a gap: one request per contract for nothing.
  - `known_days` gives the daily candles plus the stored index minutes; a day up to there without a daily candle is a holiday.
    `trading_span` narrows each contract window to its trading days, in both the planner and `estimate`. The estimate also skips listed
    expiries without options.
  - Now 134 requests: the one real gap, BANKNIFTY's April 2024 contracts on 28 Mar 2024 (lost to the old duplicate-date mix-up). A normal
    new day is one request per option contract: about 120–140 per index expiry.
- **Load all F&O… (data console bar):** spot + futures for all 218 F&O stocks (a stock's options only where switched on), sized first —
  29,866 requests, about 2 h, about 10.7 GB. Stored days are skipped.
  2026-12-02 (owner: "load all only the scripts under the selected tab"): the button follows the tab and the search — "Load all commodities…",
  "Load all indices…" … (`GroupDialog`, `GRP_LOAD`); each script's own sets (`setsOf`), options only where switched on, ±20 strikes, nearest expiry.
- **The Optimizer** (owner: "a better name than sweep"): page title "Optimizer", runs "optimizations" with ids O…, the button "Optimize".
  - **The page:** a quant's optimizations are listed at the top (scrolls inside, All / ★ Starred), with ☆ / ★ on each row and on the open
    run (`bt_runs.starred`, POST `/api/opt/{id}` {starred}).
  - **Counts:** the quant list has an Optimizations column (count, ★ starred) that opens them; the result page's button reads
    "Optimizer · n runs · ★k" (`QUANT_COLS` optimizations / optimizations_starred).
  - **Checked:** `ui_new_test` (21).

## Round 46 (2026-11-25): no signal on the 09:15 close; fills like Quantman, checked against its BANKNIFTY trade list
**09:15:** "no entry on the 09:15 close — trades start from the 09:16 close, intraday and positional".
- `sim.FIRST = 1`: entries are searched from the 09:16 close, filled at 09:17. A "Trade from 09:15" quant counts as 09:16
  (`strategy` clamps `start`; the builder's minimum is 09:16).
- A held positional trade's 09:15 minute: Exit when, adjustments, transaction / daily targets and re-entries are not read on it. Its stop
  loss / take profit act from the open.
- `first_unit.py` (6).

**Fills** (owner: "the same simulation on Lens as Quantman — make it equal"), from the owner's Quantman export (`banknifty copy-1`, 628
trades, 1 Jan 2020 – 25 Oct 2026). The quant:
- 3-min candle close above SuperTrend 10/2, above the Bollinger 20/2 upper band and above CPR R1 (daily, traditional), with RSI 14 > 70;
- exit RSI < 59;
- buy the current-month ATM CE, 1 lot, SL 18 %;
- 09:15 – 15:14, 1 trade a day.

What Quantman does, measured on 2020:
- entries at the last traded price at the signal (hh:mm:00 = the close of the minute before): 85 / 94;
- exit-condition exits the same way: 88 / 88;
- the stop loss exactly at entry × 0.82: 6 / 6.

`options.fill` implements it:
- **`"signal"` (the default):** entries, exit condition, adjustments and the end time fill at `ltp` of minute t; a stop loss / take profit
  fills at its exact level. A premium-based strike reads each strike's last traded price at the signal (`ltp_rows`).
- **`"next_open"`:** the earlier fills — the next minute's open, a gap through the stop at the open.
- **Either way:** a held positional trade's 09:15 minute fills a gap at the open.
- **Builder:** Trading → Fills.

**Result over 2020 – 2026** (`qm_compare.py`, read-only on the real blocks):

| | Same days | Identical (times, strike, both prices) | Profit |
|---|---|---|---|
| Quantman | 628 trades | — | ₹2,49,792 |
| Lens, next_open (before) | 617 | 48 | ₹1,88,973 |
| Lens, signal (now) | 617 | 517 | ₹2,35,254 |

**What remains is the data, not the rules:**
- **ATM:** rounding the index close at the signal = Quantman's strike on 619 / 628.
- **Indicators:** RSI is the same Wilder RSI — history length changes nothing (`qm_rsi.py`).
- **Threshold flips:** the other entry / exit times are decisions right at a threshold — RSI 69.9 vs 70, the close 0.1 – 3 points from
  R1 / the band. Quantman's index data differs by a few paise.
- **Option prints:** some 2020 option prints Quantman has do not exist in Fyers' minutes (e.g. 7 Apr 2020 18300 CE: no trade until after
  09:19, Quantman ₹815 at 09:18).
- **Official daily candle:** tried — CPR from the official daily candle (exchange close = weighted average of the last 30 minutes)
  matched fewer (450). Quantman builds CPR from its minutes' 15:29 close, as Lens does. Reverted.

**Tests:**
- The older engine suites assume next-open fills and now set `"fill": "next_open"`.
- `fill_unit.py` (7) checks the signal fills against the raw minutes.

**Later the same day — pushing towards 99 %** (owner: "identify the pattern and make it happen"; a second export, premium nearest ₹300):
- **Yesterday's price.** In 11 of the 14 trades where Quantman's contract had not traded yet that day in Fyers' minutes, its entry =
  that contract's last price the day before. `Market.prev_last(di, expiry, strikes)` gives it, and the chosen contract fills at it when
  it has no trade yet today.
  - This fixed 7 / 15 Apr 2020 (Quantman 18300 CE ₹815 at 09:18 = the day before's last).
  - **ATM quant:** 2020 – 2026 Lens ₹2,48,457 vs Quantman ₹2,49,792 (99.5 %), 519 / 617 identical; 2021 on ₹1,70,275 vs ₹1,73,696
    (98 %), 433 / 523.
- **Strike choice uses today's trades only.** With yesterday's prices in the premium pick, a gap morning's stale quotes win: 4 Oct
  2022 40100 CE ₹265.85 from the day before, trading at ₹420. Quantman picked 40500 at today's ₹309.80.
  - Lens's walk from the ATM is kept: Quantman's picks fit it (478 / 523) no better than the overall nearest (473).
  - **Premium quant:** 2021 on 417 / 523 identical, strikes 471 / 523; profit ₹1,43,595 vs ₹1,66,908 — thin far-OTM contracts, one
    pick can swing ₹10,000.
- **What does not match, measured:**
  - **Indicators:** SuperTrend ATR by SMA / EMA changes nothing (the close is far above it whenever the other three hold). Bollinger
    with the sample std matches fewer (423 vs 433).
  - **Threshold flips:** RSI ±1 point around 70 / 59, R1 / the band within a few points — index data differences.
  - **Tick prices:** same-minute entries differ by ₹0.3 – 2 (the price is not in Fyers' minute bars at all in 18 of 20 cases).
  - **Reading time:** reading the chain 1 – 3 minutes earlier matches far fewer (368 / 287 / 174 of 531).
- **Fyers' own holes:** BANKNIFTY / NIFTY options on 12 – 13 Sep 2023 and BANKNIFTY on 28 Sep 2023 (asked again: Fyers returns
  none). Quantman traded those days.
- **Ours:**
  - 28 Mar 2024 (BANKNIFTY April contracts) was never asked;
  - premium-₹300 strikes sit 20 – 25 steps out, beyond the ±20 loaded (7 of Quantman's picks).
  - A BANKNIFTY monthly load at ±40 strikes is queued after the F&O load.
- **Windows swap:** a blocks rebuild failed "Permission denied" while a backtest held NIFTY's files (Windows cannot rename a folder with an
  open file). `blocks._swap` now tries every 15 s for up to an hour; `Market` closes the yearly files at once (`with np.load`).
- **Tests:** `fill_unit` (8, + yesterday's price).
- **More strikes, added to what is stored** (owner: "add ±20 → ±40 directly instead of a new download"). A load at a wider band was
  already additive: the planner fetches only strikes without pieces. Job 53 left BANKNIFTY's 13,338 stored pieces untouched and added
  ~6,200 for strikes 21 – 40 (Dec 2023 expiry: 83 → 123 strikes).
  - **`stored_widths(c)`:** each script's widest band from its loads.
  - **`update_params` → `widths`:** "Up to date" / the evening update keep each script at its own band. Before, they took the last load's
    `strikes`, so BANKNIFTY's ±40 would have widened NIFTY / SENSEX that evening.
  - **`estimate`:** counts a wider band's new strikes, `4 × (new − stored)` per stored expiry. NIFTY weekly ±20 → ±40 ≈ 29,920 requests;
    before, it showed almost nothing.
  - **Console:** the Strikes column shows "±N around the money", and each options row has **More strikes…** (the same dates, the band
    +20). The load dialog starts from the stored band and says "±20 is stored — only ±21 to ±40 are fetched".
- **Fyers "Something went wrong"** (IDEA futures Apr 2024 – Nov 2026, 31 pieces; short ranges answer). One broken day breaks a whole
  range, so after two such answers a piece is split in halves. A single day that still errors becomes no data: "Fyers errors on this day".
  `split_unit.py` (4, scratch DB, fake Fyers).
- **"Don't show less drawdown and more profit — it gives false hope":** after the fills, the differences go both ways. Every differing
  day, by cause (`qm_bias.py`):
  - ATM: Lens better 45 days (+₹36,153), worse 85 (−₹32,762), net +1.4 %.
  - Premium: better 60 (+₹42,695), worse 98 (−₹59,052).
  - The drawdowns differ by where a few such days fall. ATM: 21 Dec 2023 alone is ₹4,948 — Lens entered one candle earlier (a threshold
    flip) and held to the close; Quantman was stopped out.
  - The one leaning part was the days Fyers has no options: a losing Quantman day is simply missing in Lens. The skip now says "no
    option data at Fyers that day — a live trade would have happened", is counted once a day, and that day is not retried every minute.
- **The missing days are missing at Fyers itself, not missed by Lens:** BANKNIFTY / NIFTY options on 12 – 13 Sep 2023, BANKNIFTY on 28 Sep
  2023. The month's pieces came back without them, and asking for only 11 – 14 Sep / 26 – 28 Sep returns the days around them and none
  of these (2 contracts, both indices).


## Round 47 (2026-11-25): the Optimizer 10× faster and no more "Cannot allocate memory"; machine & speed tied to the machine
**Why it was slow and failed** (owner: "why does the optimization take so long, and now it fails"):
- Every setting replays every day. Through a 400-chain cache, six years of BANKNIFTY (~1,000 – 1,700 option chains) were read from disk
  and unpacked again for every setting: 23 – 25 s a test. O398 (5 knobs, 28,350 combinations) was a quarter done after 8½ hours.
- Each of the 10 search cores held its own 400 chains. O408 (Q183) failed after 45 s with `OSError: [Errno 12] Cannot allocate memory`:
  Docker Desktop's link to the Windows drive (9p) refuses reads under many parallel reads (it happened once more with memory at 2.5 of
  12 GB — the drive link, not the container limit).

**Fix** (`engine/market.py`, `optimise.py`):
- `Market.keep(nbytes)` / `keep_all()`: before the cores split, the search reads every option chain of the period once (~1.65 GB
  BANKNIFTY, ~1.44 GB NIFTY for six years), shared by the forked cores. If they do not fit the budget, the quant itself is run once and
  the chains it reads are kept; the rest go through the small 24-chain cache.
- `prev_last` has its own small dict (it no longer pushes chains out of the cache).
- `_read` asks again (up to 4 times) after a passing ENOMEM; other read errors still fail.
- Measured: 1.5 s (BANKNIFTY) and 0.7 s (NIFTY) a setting a core, against 25 s. O408's 192 settings take ~70 s on 12 cores; the memory
  peak is 3.9 – 5.4 GB. Results are identical to the old way (`opt_mem.py` cmpA = cmpC; `speed_unit.py` §4).

**Machine & speed** (owner: "local — the laptop's full power; the server — Oracle's free 2 OCPU — never hit its peak or go down"):
- The engine works out what its Docker share can safely take: `runner.safe(machine)` → `machine.safe` {workers, search_cores, keep_gb}.
  Three quarters of the memory are planned: one search (a quarter for its chains + 0.5 GB + 0.3 GB a core) and 0.5 GB per other backtest.
- `speed()` uses min(the admin's numbers, safe). One search runs at a time (it takes the search cores). The admin page shows the limit,
  warns above it ("runs N"), and the presets follow it: **Local** = all of it (laptop: 6 · 3 · 16 · 2,00,000 · 12 h), **Server** =
  1 · ≤2 · 1 · 20,000 · 4 h.
- `docker-compose.yml`: the server defaults are `ENGINE_CPUS=1.0`, `ENGINE_MEM=3g` (was 1.5 / 1536m), so Hyperplane always keeps one
  OCPU. lens-engine and lens-worker have `cpu_shares: 256` (Hyperplane first when the CPU is busy) and `oom_score_adj: 500` (Lens stops
  first when memory runs short). The laptop's `lens/.env` is `ENGINE_CPUS=16` (all of Docker's cores) and `ENGINE_MEM=12g`.
- Lens Optimizer, Automatic: the full grid only when it fits the admin's combinations **and** hours, else the smart search.

Tests: `speed_unit.py` (18), `opt_unit.py`, `engine_unit.py` (73), first / fill / pos / re / adj / knob2 units, `speed_ui.py` (the panel,
the warning, Local saved). Blocks job 405 was trimmed to the 129 stocks not yet built before the engine restart.


## Round 48 (2026-11-25): the owner's "__Bn Ce New copy-38" — Quantman's rules learned from its 299 trades
**The quant** (Quantman: folder LIVE TRADE Backtest, 11 Oct 2021 – 9 Oct 2026, BANKNIFTY 1-minute futures, 46 indicators incl. Math / Previous
value / Candle At / Yesterday, 24 entry terms, 4 exit terms OR'd, a CE premium below ₹310 with SL 18 % and TSL X 40 / Y 24, an adjustment
closing leg 1, 10 trades a day) is Q185 in the owner's Lens account, folder "LIVE TRADE Backtest" (scratchpad `qm38.py` builds it).
Lens: 296 trades · ₹2,63,876 · max drawdown ₹4,116 · max loss ₹1,600.5 — Quantman: 299 · ₹2,65,218 · ₹4,116 · ₹1,600.5; 260 of 287
trades starting the same minute are identical in strike, prices and exit (`qm38_cmp.py`).

**What the trades showed, now in the engine:**
- **The 09:15 candle:** 41 entries at 09:16:00 — Quantman acts on the 09:15 candle's close. Lens keeps the owner's rule as the default (first
  signal on the 09:16 close) and a quant can switch it: `options.signal_0915` (builder: "Act on the 09:15 candle, as Quantman", `#b-0915`;
  Trade from may then be 09:15). Q185 has it on.
- **AND / OR read left to right:** the adjustment "A OR B AND C" is (A OR B) AND C in Quantman — read with AND first it closed 32 trades early
  (194 → 210 identical). `Run.cond` / `cond_at` now read every condition in order; no saved quant mixed AND and OR (0 of 22). The builder
  shows "Read left to right, as Quantman" under a mixed condition.
- **Yesterday's price for a strike not traded yet today** (`sim.with_carry`): Quantman picks and fills at the last traded price — e.g.
  5 Jul 2022 09:17 35200 CE at ₹307.05, its close the day before. Always in the first two minutes (signals on the 09:15 / 09:16 close);
  later only where that price fits between the strikes traded today — Fyers' minutes miss some early trades Quantman's feed has (4 Oct 2022
  09:18, the ₹300 quant: 40100 CE ₹265.85 yesterday, ~₹420 that morning). Tested on all three quants: copy-38 99.5 % of Quantman's profit
  (was 88 %), the ₹300 quant 95 % (was 93 %), ATM unchanged.
- **Stop loss on the 5-paise tick, towards the entry** (`sim.on_tick`): all 12 stop exits are 18 % below the entry rounded up (₹287.75 →
  ₹236.00); a trailed stop too (₹267.385 → ₹267.40). A sold leg's stop rounds down. Levels are rounded to 4 decimals first (float32 minutes).
- **How the exits work** (for the owner): SL / TSL inside the minute at their level (Quantman stamps them hh:mm:44); Exit when and the
  adjustment at the minute's close, filled at that close (stamped the next minute :00); after any exit the quant waits for a fresh entry
  (the shortest gap in the 299 trades is 11 minutes; at most 4 trades a day).
- What remains different is the data feed: on some mornings Quantman's feed has a 09:15 trade in a strike Fyers' minutes do not (or the
  other way), so the "below ₹310" pick lands a strike apart; a few prices differ by paise.

**Also fixed:** `/api/bt/info` (the builder) and the Lens dashboard took ~110 s — `_blocks_view` re-read all ~225 summaries for every script
(`trading_days` → `summaries`) over the Windows drive link. `blocks._summary` reads each summary.json once until it changes (the day lists kept
apart); `summaries()` leaves the lists out. 110.9 s → 1.1 s. The API now answers gzip-compressed (GZipMiddleware, ≥ 4 KB).

Tests: `qm_rules_unit.py` (19), `qm38_ui.py` (the quant through the API and the builder, 16), engine_unit 73, first / fill / pos / re / adj /
knob2 / opt / speed units (their own stop-loss workings now on the tick). Blocks job 405 trimmed again before the engine restart (99 left).


## Round 49 (2026-11-26): pair quants, MRC / TII / Signal, View details — the owner's "BN 3N - 1 live"
**The quant** (Quantman: folder LIVE TRADE, 18 Jan 2022 – 18 Jun 2026, a pair — BANKNIFTY item 1, NIFTY item 2; 41 indicators, 28 entry
terms, a PE premium ≥ ₹460 with SL 18 % / TSL 10·10, three adjustments: close on "Signal Ex is true OR time = 15:14", a reversal CE ~₹300
SL 12 % / TP 12 % after the PE closed under 20 % profit, close that CE under SuperTrend). Scratchpad `qm3n.py` builds it, `qm3n_cmp.py`
compares leg by leg. Lens: 179 transactions · ₹2,64,447 · max DD ₹5,014 · max profit / loss ₹29,461.5 / ₹2,740.5 — Quantman: 174 ·
₹2,63,950 · ₹5,014 · same. PE legs: 166 of 172 identical; CE legs: 73 of 74.

**New in the engine:**
- **A pair:** an indicator's `script` (another index's spot / futures, `Market.series(source, script)` via `Market.other` — that script's
  Market over the run's days, NaN where it has no day); a leg's `script` (`Run.day_of`: its expiry, chain, strike, lot and later days from that
  script; `mk.lots` = every script's lot, set by the runner). An option indicator / "same as" strike stays on the own index.
- **Indicators:** `mrc` (Mean Reversion Channel: RMA / SMA / EMA of (H + L + C) / 3 and of the true range, bands ± π × inner / outer;
  outputs mean, r1, s1, r2, s2), `tii` (Trend Intensity Index, major / minor), CPR outputs `wide` / `narrow` (1 / 0), `signal` (a named
  condition, `{"cond": …}`, 1 / 0 — inlined like Math).
- **Comparisons:** `equal`, `is_true`, `is_false` (no right side).
- **Quantman's timing, proved on the trades (each rule switched off loses matches):**
  - a k-minute candle is known only at its close (indicators.compute, type candle) — all 174 entries sit on a 3-minute close although
    the entry reads 1-minute RSIs (off: 22 Lens-only PE legs instead of 7);
  - the time of day is the candle's close (`Run.clock` = u + 1): "time = 15:14" fires on the 15:13 close;
  - an order made only by the clock (the condition read with the clock a minute earlier is false — `by_clock`) fills at the next
    minute's open: the 15:14 exits are the 15:14 open (17 of 20); entries / adjustments the same;
  - a closed trade that only waits for an opening adjustment does not block a new entry (`manage(…, more=)`): off, 16 Quantman-only PE legs.
- **A take profit on the tick, towards the entry** (CE TP 12 %: 297.1 → 332.75, rounded down).

**Known difference:** 4 Lens-only entries sit just under MRC R1 (z 2.71 – 2.88 range-widths above the mean; Quantman's entries ≤ 2.46).
Quantman's R1 is ~20 % nearer the mean than the standard formula (π); no smoothing variant explains it — the standard formula is kept.

**Builder:** Script choice on an indicator (spot / futures) and on a leg (offered when the quant reads another script); MRC, TII and Signal
(its "True when" editor); Is equal to / Is true / Is false. **View details** (`details.jsx`, result page `#r-details`): the quant
read-only like Quantman's — run, group Pair / Single, instruments, every indicator (fields with Item 1 · BANKNIFTY / Item 2 · NIFTY,
interval, settings, Math formulas, Signal conditions), each case's Entry / Exit when (numbered, joins shown), legs, adjustments, options.

Tests: `pair49_unit.py` (14), `pair_real_test.py` (8, real blocks read-only: NIFTY indicator and NIFTY leg worked out from NIFTY's own
Market), `qm3n_ui.py` (15), engine_unit 73 and the other units updated to the new clock / candle / tick rules (their own workings).


## Round 50 (2026-11-26): an optimization carries on from where it stopped
Owner: "if the optimization stopped or failed in the middle, give the restart button to start from where it stopped".
- `opt_checkpoints` (run_id, data, tested, elapsed): while a search runs, its tested settings are saved every minute and when it stops
  or fails (`Search.checkpoint`; numpy bytes, no pickle — `optimise.pack_done` / `unpack_done`).
- `runner.optimise_job` loads the checkpoint: **Resume** (`POST /api/bt/runs/{id}` `{"action": "resume"}` on a failed / cancelled
  optimization, `#opt-resume` "Resume · from N tested") and an **engine restart** (running → queued) both carry on from it. The time limit
  counts the time already spent. Done: the checkpoint is deleted; the message says "(carried on from N)".
- The resumed results are handed out as the search asks for each setting again (`Search.resumed`), so it takes exactly the path of one run
  straight through — the smart search avoids tested settings, and a pre-filled list made it draw others. Tested: `resume_unit.py`
  (grid and smart: the same result as straight through, the settings tested before not run again), `resume_ui.py` (the button, end to end).


## Round 51 (2026-11-26): the Optimizer ~25× faster — the quant's own indicators pinned
Owner: "why does O422 take so long". Profiled one O422 setting (copy-38, RSI exit-only period / interval + two exit levels): 9 s, of which
~8.5 s re-computed ~31 of the quant's 46 indicators — the 300 MB indicator cache (`optimise._Cache`) was smaller than the quant's own
indicators over five years of minutes, and it evicted the oldest first: the quant's own. Now the quant itself runs once before the cores
split (always, not only when chains are kept), its indicators are pinned (`_Cache.pin`) and shared by the forked cores; only the settings'
new indicators are kept up to 300 MB. One setting: 0.2 – 0.3 s. O422 (4,800 settings, 16 cores): 358 s instead of ~2½ h; the engine's
memory 2.4 GB instead of 9.9 GB. Also: a new search keeps its exact time limit (a resumed one at least a minute), the first checkpoint
is a minute after the data is ready, and Stop re-reads the optimization after 4 s (the Resume count is the engine's last save).
Still slow, left as they are: the first run of a 46-indicator quant (~8 s: SuperTrend, Fisher, CCI, EMA / RMA are Python loops) and
reading the blocks from the Windows drive (Docker Desktop 9p, ~16 – 27 s to load a run's option chains).


## Round 52 (2026-11-26): better than now, recent fade, Y ≤ X, the progress panel, (i) everywhere
- **Recent part** (`recent_pct`, 10 / 20 / 30 %, default 20): every row carries the earlier and the recent part's numbers (at `Search.ro`, before
  the PBO blocks, which are read from the row's end). **Recent fade** = the recent part lost money, or earned under half its earlier profit a
  day. **Better than now** = over the whole period more profit than the quant as it is, Kelly ≥, max drawdown ≤, and no recent fade
  (`Search.tags`; the quant's own row `Search.cur` comes from the run before the cores split). **Only better than now** (`only_better`)
  ranks only those; none → the result says so. Report: `current`, `recent_pct`, `recent_day`, per setting `prev` / `recent` / `fade` / `beats`,
  `summary.better`. Page: the quant-now strip, a Now-vs-this table, Tags / Earlier / Recent columns, an All / Better than now filter.
- **Trailing stop: Y can't be above X** (strategy.py; builder TrailModal; the optimizer skips such mixes — they fail the check).
- **Setup:** an (i) in plain words on every control; each search type's tests and time side by side (the smart search tests them all when
  there are fewer combinations than "Tests at most" — the same time); the default seconds a test follows the faster engine.
- **Progress panel** on a running optimization: combinations · tested · left · speed (last 30 s) · time left counting down each second.
- **Engine:** comparisons kept in the optimizer's cache keyed by the indicators they read; the optimizer skips each trade's minute curve
  (it needs day, profit, illiquid only). A checkpoint from an engine with another row size is tested again (`run`).
Tests: `better_unit.py` (7), `trail_yx_unit.py` (3), `opt52_ui.py` (8), opt / resume / speed / pair49 / knob2 / adj units.


## Round 53 (2026-11-26): the Rust engine core — the same numbers, many times faster; the server keeps Server mode by itself
Owner: "lakhs of settings in minutes, accurate — not random … like Quantman … rewrite it in Rust or C++ if that is better … move the
indicators, the most time-taking part or the whole backtest engine to Rust". Plan: `~/.claude/plans/jazzy-chasing-wave.md`.

**The core** (`backend/core/`, Rust, standard library only — no crates, nothing downloaded; `cargo build` in the builder stage of
`backend/Dockerfile`, the one file `/opt/lens/liblens_core.so` in the image; x86 laptop and ARM server alike). `engine/core.py` loads it with
ctypes (plain C functions, no Python headers) and checks its version (`VERSION` = `lc_version()`, now 4). No library or `LENS_CORE=0` → the
Python engine runs everything, as before. What it does:
- **Indicators** (`core.ema / supertrend / fisher / halftrend / chandelier / psar / ha_open / vwap`, called from `indicators.py`): the Python
  loops, line for line. The numpy parts (windows, sums, the seed mean) stay numpy, so their rounding is numpy's own.
- **A trade's minutes** (`Run.manage` → `Kernel.manage` → `lc_manage`): stops, trailing, book profit, transaction / daily targets, Exit when
  (also leg-reading ones: their terms as small postfix programs), clock fills, adjustments, re-entries. Opening a leg (the strike pick)
  stays in Python — the kernel asks for it through a callback (`_callback`, kinds 1 – 5) and Python packs the new leg into the shared leg
  table (`_LFB`, 34 numbers a leg). `Run.manage_py` is the Python reference.
- **The optimizer's whole run** (`Run(lean=True)` → `Kernel.run_lean` → `lc_run`): the day loop, the entry search, close_plan (positional
  days: each leg row carries its expiry's day index), manage and `record_lean` (day, last day, profit rounded as Python, illiquid). Python
  only opens legs and rolls a held leg to its next day (kind 4).
- **The strike pick's scans** (`sim.ltp_rows`, `sim.with_carry` → `lc_ltp_rows`, `lc_with_carry`).

**How it stays exact** (`pyf.rs`, `kern.rs` notes): every formula in Python's order of operations (f64; Rust never fuses a × b + c);
Python's own semantics where Rust differs — `max` / `min` keep the first argument on ties and NaN, `float // float` as CPython, `round(x, n)`
correctly rounded half-even on the exact value (`py_round`: a fast path away from ties, the exact decimal text otherwise); **numpy 2 compares
and subtracts a float32 price with a Python float in float32** (NEP 50: `np.float32(34.4) <= 34.4` is True) — the stop / target checks and
the re-entry at cost do the same in f32; logarithms from glibc, as Python's math.log; Python's negative slice ends in the illiquid check.

**Exact reuse in the optimizer** (nothing approximate): `_Cache.picks` — each entry minute's contract and fill price (`Run.pick_contract`,
keyed by script, day, signal / fill minute, clock fill, the leg's expiry / CE-PE / strike rule; only for chains held in memory) — the leg's
own numbers (SL, TP, trail) are worked out each time; `Run(lean=True)` builds only what the search reads (`record_lean`); the grid's knobs
that change an indicator are the outermost loop (each core computes each indicator variant once) and the rows are put back in the grid's
order at the end (the cores return them in any order).

**The fast data copy** (laptop only — `lens/.env LENS_FAST_BLOCKS=/data/fast`, Docker volume `lens_fast`): `blocks.mirror` copies NIFTY /
BANKNIFTY / SENSEX to the Linux disk after each build (`runner.mirrors`, a thread: at engine start and every 10 minutes, also beside a
data build — a copy taken while its index is rebuilt is older than the new build, so it is never read and the next turn copies again;
~2½ – 5 minutes an index over the Windows drive link, once a build). `Market` reads it by itself only while its `built_at` equals the blocks'
(`blocks.fast_root`); a replaced copy is kept `KEEP_OLD` like a build; a pair's other script picks its own root (`Market._root`). Five years of
BANKNIFTY's option chains: 27.7 s from the Windows drive, 4.1 s from the copy.

**Server mode by itself** (owner: "if it moves to production, the admin changes to Server mode automatically — it is the free one"):
`LENS_HOST` (compose default `server`; the laptop's `lens/.env` says `local`) on lens-api and lens-engine; `machine.host`. At engine start on
the server a saved Local profile, or any number above `runner.SERVER` (1 download · 2 backtests · 1 core · 20,000 combinations · 4 h), is put
back (`runner.server_preset`). The API refuses Local and larger numbers there (422, plain words); the admin page (`fyerslab.jsx`
SearchLimits, `#fl-server`) disables Local and says "This is the server".

**Also:** lens-engine runs one maths thread per worker (`OMP_NUM_THREADS` / `OPENBLAS_NUM_THREADS` / `MKL_NUM_THREADS` = 1). The search
types: Automatic still picks every combination whenever it fits the admin's limits (exact) — with the faster engine it almost always does;
the smart search is labelled **approximate** ("Smart (approximate)", its (i) says it tests a sample). The setup's time estimate counts only
optimizations made on the Rust engine (`created_at` ≥ 2026-11-26T14:15) and otherwise 0.2 % of the quant's backtest time. A finished optimization
says "1,00,352 settings tested in 6 min 45 s" (`runner.inr`, Indian grouping).

**Memory on the laptop:** Docker's VM has 16 GB and lens-engine may take 12. An 11 GB one-off benchmark beside it made the VM run out; the
killer took the engine's blocks worker (oom_score_adj 500, by design) and job 405 stayed "running" with no process — trimmed to the 12
stocks left and the engine restarted. One-off tests beside a live job: ≤ 6 GB. Found the same way: a finished search was still held
(`_W["s"]` for the forked cores, and `run.last`) with its market's option chains (~1.5 GB) until that worker's next search — now let go when
it ends (`run.last` only with `optimise.KEEP_LAST`, the benchmark's switch); the pick memo is capped at 60,000 entries (~30 MB a core).
Even so a worker that ran a 1-lakh search still held 1 – 2 GB with nothing of it alive (glibc keeps freed memory inside the process; a test:
1,939 MB → 98 MB) — every job now ends with `runner.give_back()` (gc + `malloc_trim(0)`). During a search each core holds its own cache
(`optimise._Cache.LIMIT`, now 150 MB a core, was 300 — a grid in indicator-outer order needs ~30 MB): at 300 MB, 14 cores filled an 8 GB
test container, the kernel killed some cores and Python's Pool then waits for ever (a stuck search) — so the cores × cache must stay inside
the engine's share. Before the limit counts, the quant's own run keeps every indicator it works out (`_Cache.pinned` is None until
`pin()`): at 150 MB copy-38's own 46 indicators did not all fit, and every setting worked them out again (1.3 s instead of 9 ms, gigabytes
of churn) — `mem_steps.py` checks it (the quant's 84 items pinned, 0.5 GB; 40 settings in 0.4 s; memory flat).
Three more, found by measuring a forked core from inside (`core_mem.py`: it held 26 MB of live data but 290 MB of its own memory after
600 settings, ~0.65 GB in a 1-lakh run — 8 cores filled 7 GB): (1) a Run and its Kernel pointed at each other, so each finished Run (clock
and condition arrays, 10 – 20 MB) waited for Python's slow full collection — the Kernel now holds a weak link (`weakref.proxy`): 290 →
140 MB; (2) before the cores fork, the search frees what it can (`gc.collect`, `optimise.trim()` = malloc_trim) and freezes its objects
(`gc.freeze`) so the cores' collectors leave the shared ones alone; (3) the cores get their settings in batches (`_eval_many`) and the
search waits at most `WATCH` = 30 minutes for the next batch — a core the computer stopped no longer leaves it waiting for ever: it stops
with "A core of this optimization stopped answering … press Resume" and keeps what it tested (`watch_unit.py`, 4). After these, the 1-lakh
grid on 8 cores: ~265 MB a core, 3.8 GB in all, flat from start to end.

**Measured** on the laptop (`bench_opt.py` jobs: A = copy-38, the exit RSI's period × interval × the two RSI exit levels; B = BN 3N, the PE's
SL × trail X × Y × premium; C = a NIFTY RSI quant, entry × exit × SL). One core, one setting (`prof2.py`, the quant's own indicators pinned):

| job | before today (Python) | Python now (memo, lean record) | Rust core |
|---|---|---|---|
| A | 180 – 300 ms | 64 ms (309 ms when its RSI is new) | 7 ms (9 ms) |
| B | ~975 ms | 615 ms | 13 ms |
| C | ~580 ms | 374 ms (496 ms) | 22 ms (37 ms) |

Whole searches (every row identical to the old engine's, 40 random settings each = plain backtests): A 1,296 settings at 243 a second
on 8 cores, B 320 at 260, C 648 at 149 (before: 14 · 3 · 6 a second including the load). The load before the first test: 12 – 36 s from the
Windows drive, ~4 s from the fast copy. A plain backtest: copy-38 18.5 s → 7 s, BN 3N 14 s → 5.4 s.
**1 lakh from the Optimizer page** (`opt53_ui.py`, the live engine, 16 cores, beside a data build): copy-38's exit RSI period 7 – 70 ×
interval 1 / 3 min × the two RSI exit levels in 0.75 steps = 1,00,352 combinations, Automatic → every combination; all tested in **405 s
(6.8 minutes, the data load and the report included)** at 15,000 – 18,000 a minute — before today about 2 hours. Its top 3 settings re-run as
plain backtests: the same profit, trades and drawdown (₹2,07,184.50 · 305 · ₹3,499.50 …). The setup's estimate said ~13 minutes.
The same 1,00,352 in a one-off container on only 8 cores (`bench_opt.py` FULL=1 SAMPLE=200): 415 s (21 s loading), 256 settings a second;
**200 of 200 random settings = plain backtests** (profit, trades, drawdown).

**Tests** (scratchpad): `core_cmp.py` (real blocks: 15 quants — copy-38 and BN 3N as they are, next-open fills, positional, transaction /
daily targets in ₹ / % / points, book profit, small trailing steps, re-entry asap / at cost, a sell leg with slippage, a leg-reading Exit
when with a formula and a clock, a futures leg — every trade identical core vs Python, the lean run identical to the full run's; 136
indicator kinds × intervals × candle types NaN for NaN; round / on_tick / floor division; ltp_rows + with_carry on 1,180 real chain views) ·
`bench_opt.py` (MODE=golden recorded the old engine's rows; MODE=check: every row identical, 40 random settings per job = plain backtests) ·
`fast_copy_unit.py` (19) · `host_unit.py` (17) · `qm_all_core.sh` (the four Quantman comparisons, output identical with and without the
core) · `units_core.sh` (every engine suite with the core: engine, adj 13, pos 14, re 11, fill 8, first 6, knob2 10, trail_yx 3, pair49 14,
qm_rules 16, better 7, resume 7, opt 47, speed 18, swap 4 — opt_unit's time-limit check now uses 0.15 s: the core tests all 180 in under
2 s) · `opt53_ui.py` (10: a 1-lakh optimization from the Optimizer page; its top 3 settings = plain backtests, `opt53_check.py`) ·
`host_ui.py` (7: the admin page with host local / server) · `opt52_ui.py` (8, on the new engine). `watch_unit.py` (4) · `mem_steps.py`, `core_mem.py`,
`grow_check.py`, `leak_check.py` (memory: read-only diagnostics).


## Round 54 (2026-11-26, in progress): the whole Optimizer sweep in Rust — results identical, Quantman-exact
Owner: "move the code completely to Rust and plan the storage properly … 1 crore in a few minutes, like 100 times than now … it must follow
the Quantman result … quality is very, very important". Plan: `~/.claude/plans/jazzy-chasing-wave.md` (6 phases, each gated). Nothing is
committed or deployed; the live engine image is still round 53 (`core.VERSION` is now 6 — a round-53 image's library is version 5, so a
restart of the live engine on this code without rebuilding the image would run the Python engine, slow but exact).

**Phase 1 — result numbers in Rust** (`core/src/stats.rs`, `Search.row` → `core.row`): `optimise.numbers` / `Search.row` line for line
(numpy's pairwise sums in 8,192-value chunks, Python's round, glibc pow for z³ / z⁴). The straightness of the curve: `np.corrcoef` went
through BLAS (its adding order differs between the laptop and the ARM server) → `optimise._corr_line` with `math.fsum` (exactly rounded),
the same in Rust. Fix found by the gate: `_corr_line` must return a Python float (numpy's round of an np.float64 splits ties differently).
Faster row (round 54 phase 6): every day's profit once, each stretch a slice (trades in day order, else the old path), the mean and squared
deviations shared by both standard deviations, the line's x side cached per length, one pow for all the no-trade days, scratch buffers.
Gate `stats_cmp.py`: 1 lakh random trade sets core = Python bit for bit; golden rows A / B / C identical. Against the old engine (BLAS):
377 of 1 lakh random sets differ by 0.1 in "smooth" — every one an exact rounding tie (e.g. 23.25) in a stretch with 1 – 2 trades, where
the old engine's own answer depended on the machine; all 2,264 golden real rows identical.

**Phase 2 — legs opened in Rust** (`core/src/pick.rs` + `nat.rs`, `engine/native.py`): `Run.pick_contract`, `optind.pick`, `by_premium`,
`ltp`, `with_carry`, `Run.roll`, `open_leg`'s fill / quantity / stop on the tick, the "no options that day" flag — line for line, numpy 2's
float32 rules (spot / step in float32, next-open premiums compared in float32). `native.Tables` = the markets once per Market (days,
expiries, futures ids, the chains the legs can reach — pointers, no copies —, yesterday's last prices, steps, lots, each expiry's trading
day; a pair's other script; extra chains ≤ LENS_NATIVE_GB 2.5; a chain not held → status −5 → the run goes back to the Python callback).
`lc_run` takes it (`Kernel.run_lean`); `LENS_NATIVE=0` = off. Gate `pick_cmp.py` (real blocks): BANKNIFTY + NIFTY pair 3,220,632 picks
and 77,750 next-day rolls, NIFTY with an option indicator 1,659,834 picks and 32,506 rolls — all identical (contract, expiry, strike, raw
price to the bit, every skip and its reason). The pair's other script is compared by content (its chains live in the Market's 24-chain
cache and come back from disk at a new address).

**Phase 3 — conditions in Rust** (`core/src/cond.rs`): every term over all minutes into a bitset (bit i = run minute i), numpy's own
element-wise float64 maths, ÷ as `np.where(y != 0, x / y, NaN)`, crosses against the minute before, the clock read now / a minute
earlier, Signals; conditions left to right. A fast path for an array against a number / an array (0.3 ms a term over 4.8 lakh minutes,
numpy 0.5 – 1.4). Gate `cond_cmp.py`: every term and condition of copy-38, BN 3N and bench C + 650 made-up terms — bit for bit.

**Phase 4 — the sweep** (`core/src/sweep.rs`, `engine/sweep.py`, `Search.sweep`, `optimise.run`): a grid search runs on Rust threads
when its plan builds and passes its check, else the Python engine as before (`s.engine` = "sweep" / "python", `s.sweep_off` = why).
The plan (once per search): what each knob changes in the normalized quant (an indicator → its variants worked out by `Run.indicator`;
numbers elsewhere), the conditions as terms over variants / knob numbers, each case's own kernel descriptor (`Kernel._case`) with the
offsets each knob's number goes to (found by building it again with another value) and every pointer named by its source, the legs
(`native.Legs` specs, patched the same way), the header (`Kernel.head`), validity = `strategy.normalize`'s own answers (whole tables up to
50,000 combinations, else singles + pairs checked on 2,000 random combinations), then **CHECK = 40 sample settings worked out by the sweep
must equal the Python engine's rows bit for bit** (`Plan._check`) — or the search keeps the Python engine. Per setting in Rust: knob
indices (mixed radix, grid order) → valid? → condition bitsets (per-thread cache keyed by exactly what they read) → patched descriptors
parsed → legs → `kern.rs run_days` (lc_run's day loop, bitset reads) → counted trades → `stats::row` → the rows (block-column-major,
65,536 settings a block) and a state byte. Threads take runs of settings that share their indicator variants. The kernel also reuses one
trade record (one trade is open at a time) and remembers the last traded price per leg (was a scan back every minute), the picks are
memoized per thread (the same day / minute / rule → the same contract and price), the illiquid check stops at a second price when the
market holds no infinite price (native.py checks).
Gates: `bench_opt.py` (now strict: `np.array_equal`, was 1e-6): A 1,296 · B 320 · C 648 rows identical to the golden ones through the
sweep, 40 random settings each = plain backtests; `core_cmp.py` all 15 feature variants (positional, re-entry, targets, book profit,
futures, sell + slippage, leg exits, next-open) — the lean run = the full run.

**Measured** (laptop, a one-off container beside a blocks build and a download): copy-38's full 1,00,352-setting job — **38 s** (round 53:
415 s on 8 cores, 6.8 min from the page), 200 of 200 random settings = plain backtests; one thread 1,327 settings a second (0.75 ms:
trades' minutes 0.29 · row 0.28 · conditions 0.07); 12 threads 5,074 a second — the laptop gives ~3.8× for 12 threads (power limit,
hyper-threads, efficiency cores: even thread-local work slows per thread). 1 crore of copy-38 ≈ 33 min at this speed.

**Still to do:** Phase 5 — rows on disk (1 crore × 159 numbers = 12.7 GB: today they are held in memory and the report builds a dict, fine
to ~10 lakh) and the report vectorized over the store, the admin's Local preset at 1 crore, UI estimates; Phase 6 — more speed (a trade
memo for quants whose trades end only by stops / array conditions, a faster exactly rounded sum), a browser test `opt54_ui.py`.
Scratchpad tests: `stats_cmp.py`, `pick_cmp.py`, `cond_cmp.py`, `bench_opt.py`, `core_cmp.py`, `prof3.py`, `sweep_prof.py`.

**Round 54, later (2026-11-27): 1 crore through the Optimizer's own path — done and checked.** copy-38, exit RSI period 7 – 70 × interval
1 / 3 × both RSI exit levels in 0.25 steps × the CE's stop loss 13 – 24 % = 1,03,28,064 settings, 12 threads in a 6 GB one-off container:
sweep **13.3 min** (12,930 a second), report 9.0 min, **22.5 min in all**; 60 of 60 random settings = plain backtests; 13.6 GB written
to disk (the store once). What it took, each found by a failed run:
- the store by WORK order (the threads' order), not the grid's — and written with positional writes (pwrite, `lc_sw_run`'s fd), never
  through a memory map: under a memory limit a mapped store was written 2× (one thread) to 40×+ (12 threads; one run wrote 557 GB for a
  13 GB file). Each thread keeps 4,096 rows and writes each field's run once; the report reads the file through a read-only map
  (`sweep.Cols`, a column read whole and put back in grid order: the same numbers, the same order). Probe: scratchpad `mmap_probe.py`.
- after a large sweep the option chains are let go (`Search.sweep`: `_kept`, the native tables, `_nat_off`) — the report re-runs ~15
  settings through the Python legs (proven identical); the robustness steps free their temporaries step by step and the 8 blocks' columns
  are worked in slices of 10 lakh rows (`robust_cmp.py`: = the version before, exactly). Report memory at 1 crore: ~5.9 GB peak of its own.
- gates after each change: `bench_opt.py` (strict), `report_cmp.py` (the report three ways: Python engine · sweep · sweep's store, field for
  field), `robust_cmp.py`, `core_cmp.py`, `qm_all_54.sh` (the four Quantman comparisons identical to round 53).
Quantman rules learned (owner's SENSEX quant "SX CE - Live copy-1", scratchpad `qmsx.py` / `qmsx_cmp.py`): in Exit when and the
adjustments the time of day is read to the second (`strategy._clock_seconds`: "above T" acts from minute T at its first price, 17 / 17;
"at or below T" ends before it); a held trade's stop on a later day, after its first minute, fills at that minute's worst price (low for a
buy, 4 / 4; `sim.stops`, `kern.rs` stops). SENSEX: 66 of 69 matched trades identical. NIFTY quant "__NF CE BUY copy-42" (`qmnf.py`): 66 of 70
identical; open: its 3-minute Stochastic at 09:15 – 09:16 (Quantman reads today's forming candle — 8 of 9 Quantman-only entries; to test
on all six exports before any change), a trail inside the entry minute, the adjustment timing ("Next Minute Start").


## Round 55 (2026-11-27): the Optimizer's result page rebuilt, a measured time estimate, Edit and run again
Owner: "the comparison of the real quant with the optimized output … a proper page that gives the real picture … what is the use of the Monte
Carlo … the proper estimation of the timing … the option to edit the already run optimization"; then "keep the verdict simple, the P&L full
width, both tables under it at a fixed height with a scroll, insights: is it really good, how reliable, less fade"; "Only better than now = the
default for every search type".
- **Engine** (`optimise.run` / `report`): the quant's own trades are kept from its run before the search (`s.cur_t`) → the report's
  `cur_equity` (its curve, like `top_equity` curves) and `mc_now` (its Monte Carlo, rng seed 7); `current` also has `is` / `oos`.
  `summary.phases` = {load, test, report, tested, rate, engine} (seconds; settings carried over by Resume are not timed). After the last
  setting `progress(n, 0)` → the runner writes "N settings tested — preparing the report". `main.py` keeps the request as sent in the job
  (`request`) for Edit; `OptIn.only_better` defaults to True. Gates: `report_cmp.py` (strips `phases`) job C identical three ways;
  opt_unit / better_unit / resume_unit pass with LENS_SWEEP=0 (with the sweep two checks fail by design of the tests: a 0.15 s time limit is
  shorter than one sweep span, and the sweep re-tests resumed settings — same rows, no time saved: still open).
- **Page** (`optimise.jsx`): a one-line verdict (dot + words + ✓/✗ pills, sentences on hover, (i) for the reasons) → "Your quant now vs the
  optimized setting": picks ★ Recommended / #1 … #10, four insight tiles (Is it really better? · How reliable? (High / Medium / Low from
  robustness, unseen days, PBO) · Is it fading? (recent pace ÷ earlier pace) · If luck changes / On the unseen days), `VsChart` (charts.jsx:
  both curves full width, grey dashed = the quant now, --c1 = the setting, names at the line ends, one crosshair with the difference), then
  "The numbers side by side" and "What this setting changes" side by side, each scrolling at 300 px → Ranking (starts on "Better than now"
  when any is) → "Can you trust it?": Is it luck? (PBO in words) · Choosing again as time went by (walk-forward, table + chart folded) · If
  luck had gone differently (Monte Carlo in sentences + "keep money aside for a fall of …", spread folded) → "For a closer look" (which
  numbers matter + two numbers together, folded). Older optimizations open with fallbacks (no own line → the setting's curve alone).
- **Time estimate** (`timeModel` / `estOf`): load + settings ÷ speed + report (base + 54 µs a setting), from the newest optimization of this
  quant with `phases` for that engine (every combination = the Rust sweep, smart = Python), else worked back from an older run's total, else a
  first estimate from the backtest time (said so). The progress panel: Now (waiting / loading / testing / preparing the report), speed,
  running for, and the time left for all phases (an engine before round 55: "every setting tested" also counts as the report phase).
- **Edit and run again** (`#opt-edit` on a finished / stopped one, "Edit" in the list) → `/quants/:id/optimise?from=<id>`: the setup filled
  in from `request` (older runs: worked back from the engine's knobs, a side's own indicator copy → the indicator + its scope) — numbers,
  ranges, intervals, goals, search, unseen %, fewest trades, slippage, recent part, only better.
- Test: scratchpad `opt55_ui.py` (a copy of a real optimization under a test user made directly — sign-ups are 5 an hour, sign-ins 10 per
  15 min per address): all pass, incl. phone width and console.

**The smart optimizer** (round 55, owner 2026-11-27: "lots of unwanted indicators in my quant … a smart optimizer that does the regression
testing automatically … the count 1 lakh … 1 crore … eliminate what is not good … add an indicator only if needed … never the premium or the
strike … round numbers"). `engine/auto.py`, job method `smartauto` (`main._smart_start`, OptIn `allow` {remove, add, target}); runner: Market
warm-up from `auto.warm_need`, `say()` = the step on the screen (Stop ends it between steps), no checkpoint (Start again = from the start).
- Steps: 1 remove (each entry / exit condition off in turn — ~5 ms a test, the Rust kernel; dropped when every goal stays within 3 % of the step
  before AND of the quant as it was, the unseen profit within 5 %, Kelly not lower and the worst fall not deeper than the quant as it was, no
  new fade; then indicators nothing reads are left out) · 2 feel (each number alone over 7 round values; importance = its best improvement) ·
  3 tune on the Rust sweep (`optimise.run(..., cur_of=)` compares with the original quant): the ≤ 8 that matter most (~70 % of the budget,
  `alloc`), the next ones (~10 %), then finer around the best (the rest — its report is the one shown); every grid takes only settings better
  than now in every way, none → that step keeps the quant · 4 only if still not better: one filter from `_filters` (ADX 14 level, Super
  Trend / VWAP / CPR side, RSI band), then a target on the option legs — each kept only when the goals rise ≥ 3 % on the ranked days and the
  unseen profit does not fall, then re-tuned in a last grid.
- It may change: indicator params (not `shift` / `days` — which candle a condition reads) and intervals, entry / exit levels, legs' SL and
  trailing X / Y (+ TP in step 4). Never strike / premium / expiry / lots / re-entries / adjustments / the day's settings. Values: `values_of` —
  whole numbers for periods, levels ≥ 2 and %, 0.5 / 0.2 steps for multipliers, the quant's own value always in.
- Report: the last grid's report + `auto` {base, knobs (each with `orig`), steps, removed, dropped, added, target, changes, mattered, tested};
  `summary.tested_all`, `auto_phases`. Page: "How to optimize: Smart optimizer / I choose the numbers", budget chips 1 L … 1 Cr (≤ the admin's
  limit), the three switches; result card "What the smart optimizer did" + the changes table with removed / added rows (`smartRows`).
- Measured (laptop, copy-38): 1 lakh budget in 42 – 50 s; conditions 28 → 15, indicators 46 → 27, +13 % profit, smaller worst fall, robustness 79,
  held up — better in every way; the recommended setting run as its own quant = the optimizer's numbers. Tests: scratchpad `smart_unit.py`
  (engine, one-off container), `opt55_smart_ui.py` (the page on the live engine). The manual setup's default ranges are round too (`range0`).

**Smart optimizer v2 – v4 (same day; owner: "from good to great … the most regression to identify the best … any number of steps …
quality is important"; then "handle the fade-off — a must", "bi-directional: straddle, strangle, iron condor", "the exit matters most —
RSI, Super Trend, MACD histogram, with the SL and TSL", "realistic only — no 1:1 trailing", "drawdown cycles … in the max drawdown card and
the smart search"):**
- **Two paths** (`_path`): "Remove first" and "Tune first" each walk rounds with their own share of the budget (20 % kept for the final
  grid); the better end wins (`_better_end`: better than now in every way → held up on unseen days → the number). Rounds (≤ 8): backward
  removal (`_prune`) + floating re-adding (`_readd`, a re-added condition is tabu), feel (zoomed by `scale` 1 → ½ → ¼), block tuning
  (`_tune_round`: ≤ 8 numbers, up to 3 of them from the exit side — `is_exit_side`: exit levels, legs' SL / trail / TP, the trade's and the
  day's targets), a better exit (`_add_exit`, `_exits`: RSI crossing, price vs Super Trend 10·2 / 10·3, MACD histogram crossing 0 — in the
  trade's own `direction`; two-sided quants: ADX crossing up, RSI leaving 30 – 70; added to Exit when with OR); a round with no change zooms
  in; stops at the finest zoom. Then (only if still not better) a filter (`_filters`, by direction: trend filters one-sided, range filters
  for two-sided — ADX below, RSI band, CPR wide / narrow, inside the CPR) and a target; the final grid; `_verify` (the pick as an ordinary
  backtest — `auto.verified`); `simplified` = the same quant with fewer conditions when nothing was better in every way.
- **The number J** (decisions on the ranked days only): the goals in their order (relative to the reference), Kelly 20 % when not a goal,
  25 % the recency-weighted profit (the 8 stretches of the ranked days weigh 1 … 8 — what works lately counts more), 10 % fewer drawdown
  cycles. Guards: no new fade inside the ranked days (`fades_in`: the last quarter under half the pace), unseen profit not lower (5 %),
  removals never lower Kelly nor deepen the worst fall vs the original (ranked days AND whole period — `keeps_better`). `_accept` takes from
  a grid the robust pick or one of the top 10: reaching "better than now in every way" first (allowed to lose ≤ 3 % of J), robust ≥ 60 next.
- **Realistic** (`realistic`, `_realism` → `optimise.Search.report`'s mask from `job["realism"]`): a trailing Y ≤ 0.75 × X (the quant's own
  pair allowed); floors: leg SL ≥ 5 %, trail X ≥ 5 %, Y ≥ 2 % (or the quant's own lower value).
- **Drawdown cycles** (`metrics.dd_cycles`, `stats.js` the same): falls from a high of at least ¼ of the worst fall, counted once until a
  new high — `metrics.drawdown_cycles`, on the result page's Max drawdown card (`#r-maxdd`); in the smart optimizer measured with one
  yardstick (¼ of the original's worst fall on the ranked days) as two extra numbers after each row (`Smart._ext`, `self.W` = the plain
  row's width). The ranking's own goals do not have it yet (it would need a new field in the Rust row).
- **Trade / day targets** are knobs too (`targets.sl/tp.value`, `options.daily.sl/tp`); a leg's own existing TP is tuned.
- **"Still strong lately"** (Rank and test, `#opt-nofade`, default on; `OptIn.no_fade` → `Search.report`): only settings without a
  recent fade, for every search type.
- **Pencil to rename** (`ui.QuantName`): dashboard cards (now a div role=link), the best quant, the quant list, the result page, the
  optimizer header, the portfolio; Enter / leaving saves (POST /api/quants/{id} {name}), Esc cancels.
- Measured, 1 lakh budget (laptop): copy-38 3½ min — worst fall ₹4,116 → ₹2,451, profit +3 %, Kelly same, unseen +12 %, 28 → 14
  conditions, better in every way, verified; a test NIFTY short straddle ₹37 K → ₹3.0 L, worst fall ₹54.8 K → ₹17.1 K, robustness 93;
  SENSEX / NIFTY Quantman quants: nothing better in every way (the simpler quant offered). Tests: `smart_unit.py` (Q=quant json,
  BUDGET), `opt55_smart_ui.py` (all pass on the live engine), `opt55_ui.py`; opt_unit's time-limit check now uses 0.01 s (it passes with
  the Python grid; the Rust sweep checks the clock per span, so a 180-setting grid finishes inside its first span).

**Same day, later:**
- **Smart progress fixed** (owner: "it shows it was completed but actually not" — O556 read "Running 100%", Tested 0): each grid inside the
  smart optimizer ended with optimise.run's "every setting tested — preparing the report" (progress = 1), and the steps' messages had no
  count. Now `Smart.say` passes `used + tested` and the budget to `runner.say(text, done, planned)`, a grid's progress is the whole run's
  (`base_n + d` of the budget), and the runner's smart branch caps progress at 0.99 (the total shown is never below the count — quick tests
  come on top of the budget). Page: "Budget" instead of Combinations; the time left follows the pace once a tenth is used. Test:
  scratchpad `smart_prog.py` (one-off container: every update carries the budget, the count never goes back).
- **Remove unused indicators** in the builder (owner: "in the quant edit … remove the unused indicators with a pop-up warning, okay from the
  user"): `builder.usedIds` = the engine's `auto.used_ids` (conditions, adjustments, a leg's "Same as" strike, and what a read Math /
  Previous value / Signal reads); unused rows are marked "Not used"; `#b-unused` "Remove unused indicators (n)" → a centred pop-up
  (`#b-unused-pop`) listing them, Cancel / "OK, remove n". Test: `unused_ui.py` (copy-38: 10 of 46 unused = the engine's count; the quant
  without them = the same trades, profit and worst fall).
- **"Failed to fetch"** (owner: "most of the time it shows Failed to fetch"): the Optimizer page polls every 1.5 s and any one dropped request
  left a red error for good. `ui.api` now asks a GET again 3 times over ~6 s (network error, 502 / 503 / 504) and then says "Lens could not be
  reached …" (`e.network`); POSTs are never repeated. The Optimizer's polling shows a small "Reconnecting to Lens…" note (`#opt-net`) that goes
  away on the next answer; the dashboard, quant list and result page clear such an error on their next good answer.
- **The smart optimizer faster** (owner: "it takes too much time compared to the normal optimization"). Profile of a 10-lakh copy-38 run
  (`auto_phases` now has quick / grid_load / grid_test / grid_report / grid_other / grids / quick_n; `AUTO_DEBUG=1` prints each grid):
  644 s = 290 quick tests (5,293 one by one, one core) + 143 the in-between grids' curves / Monte Carlo / walk-forward re-runs nobody read
  + 88 grid set-up + 82 testing. Now: (1) `Smart.rows` — the quick tests of a step (every removal of a pass, every number's values, the
  exits / filters / targets / setups, a grid's candidates) go to cores forked ONCE after the quant's own run (`Smart._fork`, `_row_task`;
  as many as the free memory allows: `_mem_free` = cgroup limit − anon, `CORE_MB` 400 MB a core, each core's indicator cache 30 MB; a
  fresh fork per batch cost ~1 s a batch and gave nothing); the rows are exactly the one-by-one rows (`smart_par.py`). (2) in-between grids:
  `job["lean_report"]` (no curves, Monte Carlo, walk-forward picks) and `job["check_n"]` 12 sweep samples (their picks are re-tested on the
  Python engine in `_accept`; the final grid keeps the full report and CHECK 40). Result: 644 → 355 s in a 6 GB / 7-core test container
  (quick 149 s, grid set-up 57, extras 37); the live engine has more room and cores.
- **A thin quant built up** (owner: "sometimes I give only 2 – 3 indicators … understand I am building a CE or PE strategy, straddle or
  strangle, and help me add more indicators with the proper setup"): `auto.kind_of` (ce/pe buy/sell, straddle / strangle buy / sell, iron
  condor, futures) and, when the conditions read ≤ `THIN` 4 indicators (a price candle counts), `Smart._build` before the paths: forward
  steps over `_setups(s, kind)` — one-sided: Super Trend 10·3 (5 min) / 10·2 (3 min), EMA 9 vs 21, EMA 50, VWAP, MACD vs signal, CPR side,
  from 09:30, and for buyers ADX 14 (5 min) > 20 / 25 with the DI in its direction, RSI momentum 55 / 60 (45 / 40), a Bollinger breakout,
  yesterday's high / low, not after 14:30; for sellers RSI vs 50, not stretched, Bollinger middle, yesterday's close. Two-sided sells: ADX
  below 20 / 25, RSI 40 – 60, inside the Bollinger bands, inside yesterday's range, a wide CPR, from 09:45, not after 14:00. Two-sided buys:
  a narrow CPR, ADX above 20 / 25, not after 14:30. Each kept only when it lifts the goals GAIN_ADD on the ranked days, holds the unseen
  profit, adds no fade and keeps Kelly / the worst fall — up to `MAX_BUILD` 3, one per family; the kept ones are tabu for the paths' removal,
  the paths start from the built quant (journey "Built up · n setups added"). Report `auto.kind`, `kind_text`, `built`; page: the kind chip in
  "What the smart optimizer did", the built setups and added exits as rows in the changes table, a line in the setup card (`#opt-qkind`) —
  "Your quant looks like a CE buy and its conditions read 3 indicators …". Test `smart_build.py` (Q, KIND, BUDGET).
- **The Ranking's numbers are the whole period** (owner: "I chose #1 for its very small drawdown — after the test it shows 4 K, why?"): O567's
  #1 showed ₹1,836 — its worst fall on the RANKED days (to 16 May 2025); its worst fall came on the unseen days (₹4,116), and the backtest
  (Q265: ₹2,94,688.5, 316 trades = the row's `all`) is the whole period. The engine was right, the table was not: Profit, Steady growth, Max
  drawdown, Kelly, Win %, Sharpe and Trades now read `all` (`W(r)`, older runs fall back to `is`); the score stays the ranked days' (the
  method); one drawdown column, "Max drawdown (whole period)" (owner: "the complete drawdown, not the earlier or unseen"), and a line above the table says so (`#opt-rank-note`). Test: scratchpad `rank_ui.py` (a copy of
  O567: sorted by max drawdown, the first row = the smallest whole-period fall, ₹3,056).
- **"Remove the fade" aim for the smart optimizer** (owner: "a specific option only to remove the fade — its ultimate goal to remove the current
  fade, a quant common for all the period"): `OptIn.aim` better (default) | fade → `job["aim"]`. `Search.paces` (profit a day in the 5 equal
  pieces of the whole period — the walk-forward pieces' numbers already in every row — and earlier · recent), `Search.steady` (0 … 1: 35 % the
  weakest piece against the average, 35 % recent ÷ earlier pace capped at 1, 20 % pieces that made money, 10 % the whole period's steady
  growth), `Search.fade_gone` (recent pace ≥ `FADE_OK` 80 % of the earlier, and making money). With aim fade: every grid's ranking number is
  100 × (0.6 steadiness + 0.2 profit + 0.2 worst fall, the last two against the quant now — steadiness alone picked a steady setting
  earning a third, ₹85,917 vs ₹2.64 L), only settings whose whole-period worst fall is no deeper than now, then only those with the fade
  gone and ≥ 90 % of the quant's profit when any (else the fade gone when any), no "only better" / "still strong lately" masks (the profit-kept tier also in `_accept` and `_better_end`: aim reached → ≥ 90 % profit kept → robust → J; copy-38, 2 L: fade 44 % → 90 % of the earlier pace, worst fall ₹4,116 → ₹3,429, profit ₹2.64 L → ₹2.01 L, Kelly 2.41 → 1.48 — the owner's priority is the fade gone; an earlier run's path found the fade gone at ₹2.65 L, so the path matters); in auto
  `J` = 60 % steadiness gained + 20 % whole profit + 20 % worst fall, removals may give up ≤ 3 % of steadiness / profit / worst fall
  (`worst_rel`), `keeps_better` = no deeper whole-period worst fall, `new_fade` = the fade coming back once gone, `goal_met` = the fade gone
  (accept, the paths' winner, whether to try a filter / a target). The fade is in the recent days, so this aim looks at the whole period
  (said in its (i)); the plateau / walk-forward checks still run. Journey rows carry `steady`, `pace` (recent ÷ earlier %), `fade_gone`
  (page columns Steadiness · Recent ÷ earlier pace · Fade gone). Page: "What to aim for" (`#opt-aim`, `data-aim`), `#opt-aim-chip`; Edit
  keeps it. Test `fade_aim.py`.
- **Small searches whose settings are indicator variants** (owner: "for the smaller combination it takes so much time"; O597 1,520 Bollinger
  variants 83 s, O601 3,120 Super Trend variants 107 s — the Rust sweep itself is fast: O604 7,84,080 level settings at 12,740 a second): the
  time was the variants worked out ONE BY ONE in Python (`sweep.Plan._load` → `Run.indicator`), ~50 – 230 ms each. Now (1) `_load` works them
  out on the cores at once (`_load_cores`: by free memory, ~300 MB a core; `_load_part` writes into one anonymous shared map; each core a
  contiguous run; `s.load_cores` = the search's cores; `LENS_SERIAL_VARIANTS=1` = one by one) and (2) exact reuse inside indicators.py
  (`LENS_NO_REUSE=1` = off): `bars()` keeps the candles of a source at an interval (each call gets copies), `_part()` keeps what a setting
  only scales — Bollinger's average + spread per period, Super Trend's / Keltner's ATR (RMA of the true range) per period, Keltner's EMA —
  keyed by the source array, interval and chart (`_CUR`, set by `compute`); `clear_reuse()` in `runner.give_back`. Test `variant_speed.py`
  (JOB=…): O601 three ways (cores · reuse one by one · from scratch) give identical reports; 235 → 89 s in a 5 GB / few-core test container.
  The next step the owner asked for ("Rust for everything, Python the backup"): the variant preparation (candles, windows, to_minutes) in Rust.
- **Incident 2026-11-27:** a 6 GB test container beside a live smart run (the engine may take 12 GB) hung Docker Desktop's 16 GB VM; the
  owner restarted Docker. Test containers only while Lens is idle (check bt_runs / fyers_jobs first), ≤ 5 GB.
- **Two indicators in groups** (O613: two ADX, 400 + 504 variants → "do not fit the memory allowed" → the Python engine): the sweep's
  variants allowance is now `sweep._gb()` (LENS_SWEEP_GB, else 35 % of the engine's memory: laptop 4.2 GB, server ~1 GB) and a second large
  indicator is grouped too (`Plan.lazy2`: its knobs second in the work order; its groups inside each of the first's; one stretch per
  first-variant when the second is split). Test `lazy2_test.py`: a smaller O613 with both in groups = all at once, identical, both on the sweep.

## Round 56 (planned, owner 2026-11-27: "move everything related to the backtest to Rust only — Python the backup for some cases, I will
deprecate it"): the indicator preparation in Rust
- Today Rust has the trade engine (kern.rs: lc_run / lc_manage), the legs (pick.rs, nat.rs), the conditions (cond.rs), the rows (stats.rs),
  the sweep (sweep.rs) and 8 indicator loops (ind.rs: EMA, Super Trend, Fisher, Half Trend, Chandelier, PSAR, Heikin Ashi open, VWAP).
  Still numpy: `indicators.bars` (candles at an interval), `to_minutes`, `_valid`, the windows (`_sma` cumsum, `_std` pairwise via
  sliding_window_view.std, `_roll` max/min/sum, `_wma` a BLAS matmul), and the other 25 types; `optind` (option indicators).
- Phase 1: a Rust `compute` for the pipeline (bars from the (D, N, F) float32 minutes — nanmax / nanmin in float32 then f64, close at the bar
  end; to_minutes; _valid; the windows with numpy's exact order — cumsum sequential, pairwise sums for mean / std (stats.rs `pairwise`), the
  EMA seed mean pairwise) + sma, ema, rma, rsi, atr (wilder / sma / ema), supertrend, bollinger, adx, macd, keltner, cpr, candle, yesterday,
  candle_at, vwap. Gate: every type × interval × chart × previous values on real blocks NaN for NaN, bit for bit (core_cmp-style), and the
  bench / Quantman comparisons unchanged.
- Phase 2: wma / hma (BLAS matmul → exactly rounded sums in both Rust and the Python reference: may move the last bit — say so), stochastic,
  stoch_rsi, cci, williams_r, tii, roc, momentum, aroon, ichimoku, donchian, mrc, mfi, obv, lastn, halftrend / chandelier / psar / fisher
  wrappers. Phase 3: option indicators; then `sweep.Plan._load` builds the variants in Rust on its own threads (no Python in a search).
- Python stays the reference (`LENS_RUST_IND=0`), exactly as for the trade engine.

## 2026-11-28: a run beside a normal backtest never gets stuck; the ranking's P&L line
- O622 (smart, 16 helper cores ~0.5 – 0.8 GB each) + a normal backtest (O623, 2.4 GB) → the engine's 12 GB cgroup OOM-killed the backtest's
  process; Python's `ProcessPoolExecutor` treats one dead worker as fatal: it terminated every job (the smart run too) and refused all new
  jobs, while the DB still said "running" (the page: Running 37 %, speed "measuring…", for ever).
- `runner.main`: one forked process per job (`fork.Process(target=execute, args=(id, kind))`), no shared pool. `reap()` each turn: a job whose
  process ended with a non-zero exit and still says 'running' → queued again once (`KILLED_MSG`), a second time → 'failed' with `FAILED_MSG`.
  Kill order (`/proc/self/oom_score_adj`, raising needs no rights): smart helper cores 1000 (`auto._helper_init`), plain backtests 700
  (`execute` → `oom_adj(700)`), searches the container's default 500.
- `auto.Smart._on_cores`: the pool is sized with `KEEP_MB` 3 GB left free (room for one normal backtest) and `CORE_MB` 500 MB a core; before a
  batch, free < `LOW_MB` 1.5 GB → the pool is let go and forked again from what is free (fresh cores: their grown memory goes back too); a
  helper killed mid-batch (watched each second) → the pool is forked again at half size (`shrink`) and the batch repeated (rows are pure, so
  the same rows); 20 batches later the size grows back. Tests: scratchpad `smart_oom.py` (kill a helper mid-batch, fake low memory, rows =
  one by one), `reap_unit.py` (killed → queued once → failed; a finished job untouched; others keep running).
- Ranking: a "P&L line" column (`charts.Spark`) after the ranking number — the whole-period profit, each on its own scale, zero in view,
  green above / red below, the dashed line where the unseen days begin, hover = profit · worst fall; not sortable. `optimise.TOP_CURVES`
  10 → 25 (the ranking's first page; the comparison chart now works for all 25). Long knob headers wrap (≤ 150 px), so Profit / Earlier /
  Recent fit beside them. Rows without a kept curve show "—". Test: `rank_ui.py`.
- "I couldn't see the P&L graph" = the open tab still ran the old page. `app.jsx useNewBuild`: every minute and when the tab comes back, the
  page fetches `/` and compares its `/assets/index-….js` with its own; a newer one → a centred bar "Lens has been updated. [Reload]", and the
  next move to another page reloads by itself. Test: `upd_ui.py`.
- Time of day (builder, owner 2026-11-28: "automatically bring the time and only allow the time"): left = Time of day → the right side is a
  time box only (`Operand timeOnly`, 09:15 – 15:30), set to 15:15 when picked (`withLeft`); away from Time of day a fixed time → a number;
  "Time…" is offered nowhere else; an old "Time of day vs number" shows a red box and saving says "needs a time". Test: `time_ui.py`.
- Time knobs (manual optimizer, "from 09:15 to 3:30"): path `…, "right", "time"` (entry / exit / adjustment terms) in `knob_path`; values =
  minutes of the session 0 – 375 (= what normalize makes of "HH:MM", so the sweep's slots and checks see the knob's own number; sweep `node`
  → op 7 for a time knob); `apply` / `applyKnobs` write "HH:MM" (`optimise.hhmm`); `check_knobs` refuses non-whole minutes / outside the
  session / a time where the quant has a number. Page: time boxes from / to + "every N min" (default ±30 min, every 15), HH:MM in the
  ranking, changes table, heatmap axes, settings text. Tests: `time_knob.py` (Rust sweep = Python engine), `opt_time_ui.py`.
- Drawdown cycles ("show them like Average profit · loss; properly highlight"): the tile "Max drawdown · cycles" shows the worst fall and
  the cycles side by side (amber); the drawdown chart shades every cycle (`charts.ddCycles` = metrics.dd_cycles' rule: a fall ≥ a quarter of
  the worst from a high, from the day after the high to the day back at it), numbered, the worst marked, hover = cycle k of N · deepest ·
  trading days. Test: `ddcyc_ui.py` (19 bands = the engine's 19 on copy-38).
- Testing note: the API limits sign-ins to 10 per 15 min per address, and the owner's browser shares the tests' address (172.20.0.1) —
  many browser tests in a row can refuse the owner's sign-in; `docker compose restart lens-api` clears it (jobs live in the engine).
- The four answers ("Is it really better? · How reliable? · Is it fading? · On the unseen days", `Insights`) moved out of the comparison card
  (owner: "remove this part, put it somewhere else") to the top of "Can you trust it?" as `#opt-ins` "<setting> at a glance" — they still
  follow the selected setting.
- CPR level knobs (owner: "bring the CPR levels for the optimization"): a condition reading a CPR level (`{"ind": <cpr>, "out": "r1"}`) can
  vary which level it reads — path `…, side, "out"`, values = level names (`optimise.CPR_LEVELS` s4 … r4, kept low → high; Fibonacci has
  no R4 / S4; `check_knobs` → `_level_knob`; `KnobIn.values: list[float | str]`). Sweep: the level knob is one more variant knob of that CPR
  (`kind ("ind", j)`), read through a virtual output `@<knob>` whose pointer per variant is the chosen level's array (`Plan.picks`, `_load`
  / `_load_part` via `real()`); `lc_sw_knob` gets the indices. Page: level chips S4 … R4 (TC · R1 · R2 around R1 by default), names in the
  ranking / changes ("changed") / heatmap / importance. Tests: `cpr_knob.py` (Q294: TC / R1 / R2 / R3 × wide × RSI, Rust sweep = Python,
  each level trades differently 109 / 90 / 36 / 6), `opt_cpr_ui.py`.

## Round 57 (2026-11-28): 1 crore under 10 minutes on the same laptop — "same output → skip", the report on every core, P&L lines for every row
Owner: "1 crore under 10 minutes … no additional RAM or cores … increase the speed of the reporting … only the first page of the ranking
has the P&L line (found while sorting) … scalable, not only for my laptop: the free server works on one core today, if I raise its limit it
must scale … if the outputs are the same, skip the unwanted one — but analyse everything … the admin identifies the cores, editable to
avoid a crash … don't disturb the Fyers download". Measured first (scratchpad `prof_1cr.py`, a slice of the 1-crore copy-38 grid):
72 – 90 % of the settings give exactly another setting's row (the first RSI exit level rarely decides), and 16 threads ran at 2.3× the
time a setting of one thread — partly the parts' timers (16 threads adding to the same counters).
- **Timers only for tests** (`sweep.rs PROF_ON`, `prof_now` / `prof_add(Option)`; `lc_sw_set(h, 2, 1)` switches them on): 16 threads
  14,689 → 20,393 settings a second on the same slice, nothing else changed.
- **"Same output → skip"** (`sweep.rs`: `Worker::try_skip` / `remember` / `store_exec`, `Sweep::cond_knobs`; `kern.rs`: `K.last_u`,
  `run_days(…, rec)`, `Case::reads_all_day`): a knob is "conditions only" when it is in no descriptor / head / leg patch and no case reads
  its indicator directly. Each thread remembers its last 65,536 settings (work position → the run they used, their condition pointers) and
  2,048 runs (the minutes each trade's manage loop read: `[em, last_u]` per trade and held day, merged; and the row). A setting one step
  higher in a conditions-only knob than one this thread worked out takes that run's row when every condition pointer is the same, or —
  read only inside trades — its bits equal the other's on those minutes (`eq_on`), or — read all day (the entry, the entry a minute
  earlier, the "another entry" check) — the whole bitset is equal. Exact by construction (the kernel is a function of what it reads); a
  cleared bitset cache bumps `gen` (remembered pointers invalid). A thread's run of settings is ≥ 8 steps of the largest such knob
  (within 3 runs a thread), so the neighbour is in the same thread. `LENS_SWEEP_SKIP=0` = off. `phases.same` = settings skipped.
  Slice of 82,656 settings: 18,982 → 114,091 a second (72,028 skipped), every row identical with it on and off (all 159 numbers).
- **The report on every core** (`core/src/rep.rs`; `core.pct / argsort / plateau / consistency / pbo_splits`, `core.THREADS` = the
  search's cores; `LENS_REP_RUST=0` = the numpy reference): pct (stable argsort on all cores; ties' places are whole numbers, exact in any
  order), the plateau by grid places (a place table — was a sort + 2 binary searches a knob: 3 min at 1 crore), the 8 stretches'
  consistency and the PBO's 70 splits with numpy's own row sums (`np_order.py`: 4 columns added left to right from 0.0, 8 = numpy's
  pairwise 8; `stats::pairwise`), the order by `argsort` (= np.lexsort), the recommended pick by one max scan (= its lexsort), the store's
  columns read on all cores (`lc_rep_cols`, `Cols.load`, kept up to `Cols.KEEP_BYTES` 0.5 GB, emptied before the robustness steps). The robust top 20 is now a STABLE sort
  (ties in the order tested) in both ways — numpy's default quicksort put ties in a machine-dependent order. Gates: `rep_unit.py` (each step
  = numpy bit for bit, 1 / 3 / 16 threads, ties / −0.0 / NaN), `rep_cmp.py` (the whole report four ways: Python engine + numpy report ·
  sweep dict · sweep lean store + skip · sweep full store without skip — field for field, jobs A / B / C).
- **The lean store** (`Search.lean_cols`, `Plan.run(keep=)`, `lc_sw_keep`, `lc_sw_need`, `stats::row_need`): a search above DICT_MAX
  keeps only the numbers its report reads (default goals: 52 of 159 — 13.6 GB → ~4.3 GB a crore), and the curve's straightness / skew /
  kurtosis are worked out only where read. `Cols(…, cols=)` maps the full row's columns; a shown row is worked out whole
  (`Plan.many(rows=True)` while the plan is alive, else Python): the same numbers. `LENS_SWEEP_LEAN=0` = all numbers.
- **P&L lines for every ranking row** (owner: "only the first page has the line"): `Search.lines` — the top 100's trades on the sweep's
  threads (`lc_sw_many`, one worker a thread: its bitsets stay warm), ≤ `LINE_POINTS` 240 points each (every k-th traded day + the
  highest + the lowest) → `rep.top_lines`; the first `TOP_CURVES` 25 keep their trades (`_tcache`: whole curves for the comparison chart,
  the best's Monte Carlo). The Python engine: the first 25, then as many as fit `LINE_SECONDS`. The sweep's plan now lives until the report
  has them (`Search.release`; kept through the robustness steps when `_mem_free()` — the cgroup limit less the container's anon memory —
  has room, else let go before; it also drops the plan's native tables `tb` — they hold the option chains, and a
  release that kept them was killed for memory in a 6 GB test). `Plan._check` also compares the samples' trades with the Python engine's. Page: `Ranking tl=` and the
  comparison chart read `rep.top_lines` too.
- **Machine & speed** (Hyperplane `fyerslab.jsx` SearchLimits; `runner.cpu_name`, `server_limits`): the processor is named (`/proc/cpuinfo`
  model name; ARM by its part — Neoverse N1 = Oracle's Ampere) with the computer's cores, the engine's share and the safe maximum; the
  Server preset and ceiling follow the engine's share (`server_limits(machine)`: cores = what its ENGINE_CPUS / ENGINE_MEM safely take — 1
  on the free server today —, 2 lakh combinations a core, 4 h), so a bigger server needs only lens/.env; the API's refusal reads the
  engine's stored machine. Every number stays editable; above "safe at most" the engine stays at the safe number.
- **Measured** (`bench57.py`, the same 1,03,28,064-setting copy-38 grid as round 54's 22.5 minutes; a 6 GB / 16-core one-off container at
  low CPU priority beside a Fyers download): **5 min 29 s in all** — load 10.7 s, testing 228.9 s (45,124 a second; 80,04,007 settings took
  another's identical run), report 79.3 s (in the 6 GB box the plan was let go before the robustness steps, so the robust rows went
  through Python: ~45 s of it; the live engine's 12 GB keeps the plan) — 4.44 GB written (was 13.6), memory peak 5.76 GB; 60 of 60 random
  settings: every stored number = the Python engine's row bit for bit, and = plain backtests; 100 P&L lines. (A first run's sweep took
  151.7 s.) Live (`lines_live_ui.py`, a test user's copy of copy-38, 1,65,312 settings from the page's API): 31 s from the request — test
  8.1 s (93,169 skipped), report 2.2 s; every ranking row on every page and after sorting has its line; a row past 25 gets the comparison
  chart. Gates: `rep_unit.py`, `rep_cmp.py`, `bench_opt.py` (golden A / B / C identical, 40 / 40 plain backtests each), `gates57.sh` (every
  engine suite — resume_unit's and opt_unit's known sweep-by-design checks as before —, `core_cmp.py` all pass, the four Quantman
  comparisons IDENTICAL to round 53). Live engine restarted 2026-11-28 ~19:30 with core VERSION 7 (the worker and its Fyers job untouched).

## Round 58 (started 2026-11-28): MCX commodities — Gold, Silver, Crude Oil (big + mini) first, then the others
Owner: "commodity download in the admin, same engine, same structure … near expiry options and the near future, like the stocks … gold,
silver and crude oil first … a commodity quant picks only commodities for the other script … a tab Quant – Commodity". Owner's choices:
GOLD + GOLDM, SILVER + SILVERM, CRUDEOIL + CRUDEOILM; BOTH MCX sessions (the whole day — limit with the time of day when needed); history
from Fyers' first day (11 Oct 2018) at ±20 strikes; then NATURALGAS, NATGASMINI, COPPER, ZINC … (listed, off until the admin switches them on).
Facts found (2026-11-28):
- Fyers' expired F&O data covers MCX from 11 Oct 2018; no Greeks for MCX; NCOM has none (fyers.in/api-docs/v3 … get-expired-fo-data).
- The public list `MCX_COM.csv` / `MCX_COM_sym_master.json` (no sign-in, not counted): futures `MCX:GOLD26DECFUT`, options
  `MCX:GOLD26DEC98500CE` (YY MON strike, the month of the OPTION's expiry); trading session "0900-2355|1815-1915:"; `minLotSize` is 1 for
  MCX — the rupees a point are `qtyMultiplier` (GOLD 100, GOLDM 10, CRUDEOIL 100 …; use it, never a hand table); `tickSize` per contract
  (GOLD option 0.5, CRUDEOIL option 0.1, CRUDEOILM option 0.05; futures 1.0) — the engine's stop "on the tick" must use the contract's
  tick; an option's `underFyTok` is its FUTURE (MCX options are on futures). Strike steps today: GOLD / GOLDM 500, SILVER / SILVERM 1000,
  CRUDEOIL / CRUDEOILM 50. Gold futures are bi-monthly (Feb, Apr, Jun, Aug, Oct, Dec), gold options monthly; crude options expire ~2 days
  before the same month's future.
- The expired endpoints' `symbol` for MCX = a LIVE futures contract of the commodity (probe: `MCX:GOLD26DECFUT` → GOLD's futures expiries
  2025-02-05 / 04-04 / 06-05 and options 01-27 … 06-30); `MCX:GOLD` and `MCX:GOLD-INDEX` are refused (-50 "Invalid symbol").
- The engine assumes the NSE day (375 minutes) in ~60 places (Rust NM in kern.rs / pick.rs / cond.rs, blocks, market, sim, indicators,
  strategy.minute_of, optind, optimise time knobs, lab, the pages' 09:15 – 15:30 time boxes); MCX needs 09:00 – 23:55 (895 minutes; 23:30 in
  US summer: the minutes after the close are empty). No spot for commodities: the commodity's price line = its near-month future, rolled at
  expiry (indicators, ATM).
Plan: 1 the day length per market (NSE results identical: every gate) · 2 MCX in the data console (plan, download, packing, coverage, lots
from qtyMultiplier) · 3 blocks + engine on commodity data (the near future as the line, the contract's tick) · 4 Lens "Quant – Commodity"
(the builder offers only commodities, the other script only other commodities; MCX hours in the time boxes).
**Built (2026-11-28/29):**
- `app/session.py`: NSE 09:15, 375 minutes · MCX 09:00, 895 (the whole day, both sessions); `of(idx)` (fy.INDICES grp 'commodity' → MCX),
  `of_n(n)` (a day's arrays carry their length: 895 → MCX). Every NSE path keeps 375 — gates58 (`gates58.sh`): every engine suite, core_cmp,
  the four Quantman comparisons IDENTICAL, golden rows, the report four ways.
- Rust (core VERSION 8): `Head.nm` (an optional 12th header value; absent = 375), `K.nm` (manage, the clock, eg / xg, stops), `plan` /
  `leg_flat` / `record` take nm, `Mkts.nm` (`lc_mkts_nm`) → `Mkt.nm` (picks, spot, futures), `cond::term_nm` (the clock in a term),
  `Sweep.nm` (`lc_sw_set(h, 3, nm)`), `lc_manage(…, nm)` (last argument). The contract's price step: leg row field 33 `TICK` (0 = 5 paise:
  NSE unchanged), `pyf::on_tick_t`, `Mkt.tick_opt / tick_fut` (`lc_mkts_tick`), `Opened.tick`; Python `sim.tick_of(script, fut)`,
  `on_tick(level, d, tick)`, `L["tick"]`.
- Python: `indicators` (a day's length from its data: `_NDAY` context var set by compute; `warmup_days(spec, n)`), `sim.Run.N` (every
  method), `trade_curves(…, N)`, `trade_path` and stored times (`sim.hhmm(m, N)`), `Market.N` (blocks summary "minutes"; a pair only of
  the same market), `optind`, `strategy` (`normalize` sets the quant's session: `minute_of` checks its hours; start / end defaults and the
  last minute per market), `optimise` (time knobs 0 … n of the quant's market, `hhmm(m, ses)`), `sweep` (D × N), `core` (header, tick
  field), `native` (the markets' day and ticks).
- Data: `fyers.refresh_mcx` / `mcx_list` (MCX_COM_sym_master.json: exInstType 30 futures / 31 options; spot = the nearest live future,
  lot = qtyMultiplier, step = the commonest strike gap, ticks) — `lens_scripts` grp 'commodity' (+ tick_opt / tick_fut; the CHECK widened
  once, `SCRIPTS_MIGRATE`); options on for GOLD · GOLDM · SILVER · SILVERM · CRUDEOIL · CRUDEOILM, the others listed off. `lab.is_mcx`,
  `lab.und` (the expired calls' underlying = the nearest live future), `lab.fut_daily` (a commodity's daily levels from its near futures'
  daily candles → fyers_spot_daily: ATM, the strike range, the trading days), plan_bulk (no spot; futures by contract list else
  `MCX:<SYM><YY><MON>FUT`; options all monthly, near-only from the previous option expiry, names by pattern when Fyers lists none; no
  Greeks asked for MCX), `GROUP_SETS["commodity"] = ("fut", "monthly")`, coverage / update count MCX options as monthly, `live_contracts`
  reads MCX_COM.csv. `runner.refresh_lots`: a commodity's lot = qtyMultiplier ("Fyers MCX list (rupees a point)"). `blocks.build`: a
  commodity's days and price line from its futures (the nearest contract that traded each day), every option expiry monthly, summary
  minutes / open / market; `FAST_IDX` + the six.
- API: `/api/bt/info` data[idx].market / name / open / close / last_minute; `/api/quants` `commodity`; `_check_strategy` refuses a quant
  reading or trading scripts of the other market.
- Lens app: side nav **Commodity** (`/commodity`: the commodity quants; "+ Create commodity quant" → `/quants/new?market=mcx`); the
  builder (`SES`, `mktOf`, `sesOf`, `COMMODITY_HINT`): the instrument list of the quant's market (names "Gold (GOLD)"), the pair scripts
  of the same market, every time box / default / note on its hours ("Price line (near future)" for the field). Optimizer: `setDay` (time
  knobs 09:00 – 23:55 for a commodity).
- Hyperplane admin (fyerslab.jsx): Commodities group (chip, optgroups, badge), no spot column ("the near future is its price line"),
  monthly options cell with Add / Remove options, the load dialog (futures + near-expiry options, "Everything Fyers has" from 11 Oct 2018),
  Up to date (Commodities group, first load: futures + options where on, near-only, ±20).
- Test: scratchpad `mcx_unit.py` (a made-up TESTGOLD through the real builder: 895 minutes from 09:00, the price line = the nearest
  future, the Rust engine = Python trade for trade — options, futures, positional; evening-session entries; stops on the ₹0.50 tick; the
  Rust sweep = Python on a grid with an MCX time knob).
- **A sweep fix found by mcx_unit (all searches):** `sweep.Plan` learns what a knob changes from its first value that differs from the quant's
  own — a time knob's value is a minute and the quant's a "HH:MM", so a first value equal to the quant's own time counted as "different",
  changed nothing, and the knob was taken for one without effect (the CHECK then refused the plan: the Python engine ran it, exact but slow).
  Now the first value that really changes the quant (`_diff`) is used. NSE gates after it: golden A / B / C identical, `rep_cmp` four ways,
  `cpr_knob.py`, `time_knob.py` — all pass.
- **Measured / checked (2026-11-28):** gates58 — every engine suite, core_cmp, the four Quantman comparisons IDENTICAL to round 53, golden
  rows, the report four ways; `mcx_unit.py` all pass (TESTGOLD: options 165 / futures 158 / positional 165 trades = Python; 61 stop exits on
  the ₹0.50 tick; the sweep = Python on 27 settings); real data: job 58 (CRUDEOIL 1 Sep – 27 Nov 2026: 6 futures, 536 option contracts
  stored, 358 far strikes no data, 0 failed calls; expiry-dates / underlying-symbols / historical-data all work for MCX) → blocks (64 days,
  895 minutes from 09:00, current-month options on 58); `mcx_ui.py` (the Commodity tab, only commodities offered, MCX time boxes, a Crude
  Oil backtest of 124 trades 09:10 – 22:50 at 100 rupees a point, listed under Commodity not Quants, a NIFTY indicator refused 422).
- **The first load (owner's choice):** job 59 — GOLD · GOLDM · SILVER · SILVERM · CRUDEOIL · CRUDEOILM, futures + near-expiry options ±20,
  from 11 Oct 2018 (estimate ~60,400 requests, ~4 h, ~4.7 GB). The blocks build follows by itself (blocks_sync).
- Still open: the memory plan for the free server (owner: "later"); a commodity's option chains are 2.4× an NSE day's (895 minutes) — a
  long commodity option search may not fit the kept-chains budget (the sweep then says so and the Python engine runs it, exact).

## Round 59 (2026-11-29): the indicators' numpy steps in Rust — the same numbers, bit for bit
Owner: "why Python for the indicators — use Rust as much as possible, Python is just the backup engine … quality is important — validate the
output along with the Quantman output, indicators should be accurate".
- `core/src/npx.rs` (core VERSION 9): numpy's own arithmetic for the indicators' building blocks — `lc_bars` (a k-minute candle: first open,
  float32 nanmax / nanmin, last close, the volume as numpy's float32 pairwise nansum, last OI; a day's short last bar as numpy's NaN padding),
  `lc_to_minutes`, `lc_sma` (cumsum from 0.0), `lc_window` (max / min — NaN wins, ties take the later element —, sum / std / mean / mean
  deviation by `0.0 + stats::pairwise` per window, argmax / argmin newest first). `rep.rs row_sum` also starts from 0.0 (numpy: a sum of −0.0 is +0.0).
- `engine/core.py` (`bars`, `to_minutes`, `sma`, `window`) and `indicators.py`: `_bars`, `to_minutes`, `_sma`, `_std`, `_roll` (np.max / min /
  sum), `_cci`, `_aroon` route to the core when it is loaded; `LENS_NPX=0` (or no core) = numpy, the reference.
- The only difference numpy itself allows: for windows ≥ 9 numpy's SIMD max / min returns either zero for −0.0 vs 0.0 (machine-dependent) —
  equal numbers, a zero's sign only; every comparison and condition reads them the same.
- Gates (`gates59.sh`, all pass — resume_unit's / opt_unit's two known sweep-by-design checks as before): every engine suite, `core_cmp` (136
  indicator kinds), the four Quantman comparisons IDENTICAL to round 53, golden A / B / C identical + 40 / 40 plain backtests each, the report
  four ways, `npx_unit.py` (bars / to_minutes NSE 375 + MCX 895 at 11 intervals with gaps; every window on 300 random series × 11 windows),
  `ind_cmp.py` (real blocks: 1,944 settings — 33 types × intervals 1 / 3 / 5 / 15 × candle / Heikin Ashi on NIFTY + BANKNIFTY spot and futures,
  CRUDEOIL and GOLD — identical with and without the Rust steps), `mcx_unit.py`.
- Live: lens-api and lens-engine rebuilt / restarted 2026-11-29 on core 9; lens-worker (Fyers job 59) not restarted — it takes the new image
  after the job.
- **Fixed the same day:** creating a quant with an adjustment that closes a leg answered 500 — round 58's market check read `action.leg` as a
  leg, but a close names its leg by number (`main._check_strategy`: only dict legs).
- Next: wma / hma (BLAS matmul → an exactly ordered sum), the remaining types' own loops, option indicators, the sweep's variants built in Rust.
- Job 59 (MCX first load): every future of the six loaded and built (from 11 Oct 2018); ~1.13 lakh option pieces wait for a Fyers sign-in
  (the token ends 06:30 IST).
- **MCX download fix (job 59 stuck in "sign-in expired"):** Fyers' MCX expiry list also holds the FUTURES' dates with a future and no options
  (SILVERM futures 30 Nov, options 23 Nov); `plan_bulk` named options for them by pattern → `-300 Invalid symbol` (HTTP 422, the token fine),
  which `Fyers.call` read as a lost sign-in. Now an MCX date in the futures list with no options is never an option expiry (nor a near
  window's start — the windows now start at the previous OPTION expiry), `-300` with 422 is a refused symbol (piece → no_data "Fyers: invalid
  symbol"), and 36,272 such pieces were removed from the manifest.
- **The machine found by itself** (owner: "Lens must understand the CPU, cores and RAM, adapt itself and change server / local in the admin"):
  `runner.host_info()` — Docker Desktop's kernel (WSL2 / LinuxKit) = local, any other Linux = server; `LENS_HOST` only with
  `LENS_HOST_FORCE=1` (compose default `auto`), so a laptop lens/.env copied to the server cannot run Local there. `auto_preset` at engine
  start: the server → the Server settings (`server_limits`, growing with ENGINE_CPUS / ENGINE_MEM); the laptop → Local at this machine's safe
  numbers (`local_limits`); Custom kept (capped). Admin Machine & speed shows "Found: Laptop / PC · Docker Desktop …" (`#fl-found`).
  Test `host59_unit.py` (13).
- **Old block copies:** `<idx>.v<time>` were removed only when the same script was built again (210 left on the laptop) — `blocks.prune_old()`
  every 10 minutes in the engine (both roots), and `export-market.ps1` never packs them.
- **Production data move (owner 2026-11-29: "only the Fyers data, not the backtest data"):** `export-market.ps1` packs `data/market` only +
  the catalogue (now also `lens_scripts` — options switches — and `lens_corp_actions`); `import-market.sh` replaces data/market, empties
  data/blocks and queues one blocks build of every script with data: NIFTY / BANKNIFTY / SENSEX, then the commodities, then the stocks.
- **MCX strikes on today's step only** (owner 2026-11-29: "only the near contract, ±20 is fine"): Fyers lists finer strikes for older commodity
  contracts (GOLD ₹100 apart in 2026, the step today ₹500; SILVER ₹1,000) — `plan_bulk` kept every listed strike inside the ±20 × step band
  (GOLD up to 606 strikes an expiry). The engine's ATM / ITM / OTM and premium walk move in today's step, so an MCX plan now keeps only
  strikes on it (`k % step`; full_chain keeps all); 80,333 such waiting pieces removed. Checked: near only (each contract from the day after
  the previous option expiry to its own, 0 overlaps), ~33 – 69 strikes a contract on average (±20 around the price over its life).
- 2026-11-29 job 59 stop: at 06:30 IST the day's Fyers token ends (`token_valid`), the job waits ("Fyers is not connected") and goes on by itself
  once Fyers is connected again — normal, not a fault. The re-ask pass (05:28–06:00) answered 0 rows for every piece: also normal (jobs 57 / 58 / 59
  recovered 9 of 4,908, 0 of 358, 20 of 9,084 on a re-ask). 30 GOLDM May 2022 pieces failed with Fyers' 100-day limit: Fyers lists no GOLDM options
  Dec 2021 … Apr 2022, so that contract's near window ran from 4 Nov 2021 (182 days). The planner now splits option windows into ≤ `CHUNK_DAYS`
  pieces (each its own `_parts` file); the 30 were re-made as 60 pending pieces.
- 2026-11-29 O706 (owner: "why the Rust takes more time"): a smart optimization of CRUDEOIL 2021-04 → 2026-11 (5.6 years: ~23× the days of O693,
  which did 62 lakh settings in 97 s on 3 months) ran beside the blocks build of BANKNIFTY + CRUDEOIL (after the MCX load): CPU shared, then the
  memory ran out — the kernel stopped 30 of the sweep's variant cores (`Plan._load`), the pool's lost parts never answered and
  `.get(timeout=3600)` waited an hour (Stop is only seen between steps); the blocks build waited for the run to let go of CRUDEOIL. Now
  `sweep._pool_done` notices a stopped core within a second and the variants are worked out in the run's own process, one by one (the same
  function, the same numbers). Tests: scratchpad `killcore_unit.py`; `variant_speed.py` has a "killed" mode (reports identical).
- 2026-11-29 History depth for every script (owner: "do the depth check for all the stocks, futures and indexes … show the right bar — start and
  end of the data available … don't download"): `lab.probe_depth` takes the job's `indices` (the API's depth job = every script when none are
  given) — spot by the binary search (`_depth_spot`, index or stock), futures / options by the first expiries Fyers lists from `fno_from` − 60
  days (up to 4 tried; options: the at-the-money one for an index, else the middle of the list), earliest = the first candle's day in the
  ≤ 95 days before that expiry. Coverage: each set's bar starts at its own depth (spot · fut · opt), or what is stored when that is earlier,
  else the published start; the bar's ends are labelled with both dates (Fyers' first day → the last complete day). ~15 requests a script;
  the 422 "outside the available historical data" answers are the binary search's own steps. Findings: BANKNIFTY / NIFTY / RELIANCE futures and
  options from 10 Oct 2018, index / stock minutes from 29 Nov 2017, GOLD futures 11 Oct 2018.
- 2026-11-29 commodities work exactly like Quantman (owner: "I want the system to work like Quantman — just instead of 15:30 it closes at
  midnight; if positional is ticked, carry the contract to the next day and continue as a single position; this is all I need"). An
  MCX-only entry rule (no day-before price) was built and REMOVED the same day at the owner's word — do not bring it back. So: the first
  entry at the first minute's close (09:00:59 MCX · 09:15:59 NSE, shown as 09:01 / 09:16), a contract not traded yet that day at its last
  traded price (Quantman's way, `with_carry`); positional holds to 23:54 and carries the same contract overnight (checked on CRUDEOIL Jun –
  Nov 2026: 21 trades held overnight, Python = Rust). Core VERSION stays 9; quant 337 = run 711 again (3,002 trades, ₹4,67,580).

## Round 61 (2026-11-29): "Genetic optimization" (renamed) · the ready-made formulas · the Genetic mutation (a third optimization)
Owner: "the smart optimization — change the name to the genetic optimization … a genetic mutation optimization, the most powerful: it can add,
remove both the indicators and conditions … AND / OR … create maths … 100s of math indicators by default (gap up / down, BB width, EMA width,
RSI to BB ratio …) … 100 % freedom … works for stocks and commodity, and later currency or crypto … don't touch the existing 2"; "use only
above or below — crosses mostly don't work"; "search, stop, see the result, research, not working — go back a step … capped to the budget";
"plan based on the budget — random run, and stop in the middle once the budget closes".
- **Rename (words only):** the page and the messages say "Genetic optimization"; the method key stays `smartauto` (old runs open as before);
  the manual sampled search is "Sampled". Run name "Genetic: …".
- **Ready-made formulas** (`engine/formulas.py`): 280 (8 groups: gaps & the day, trend spread, volatility, position in a band, momentum
  mixes, trend strength, volume, longer candles), each = catalogue indicators + one Math item (+ − × ÷, brackets) — ordinary quant JSON
  both engines run; the day's first minute from the market's session (NSE 09:15 · MCX 09:00); volume ones (`vol`) only where the script
  has volume (VWAP / MFI read the futures on an index). `library(ses)`, `build(f, prefix, taken)`. `/api/bt/info` lists them; `POST
  /api/bt/formula {key, index, taken}` builds one; the builder's "+ Add indicator" has a "Ready-made formula · …" group (search) — picking
  one adds its indicators + the Math item. Test `formulas_unit.py` (NIFTY, BANKNIFTY, CRUDEOIL, GOLD: valid, values, Python = Rust).
- **Genetic mutation** (`engine/genmut.py`, method `genmut`, run name "Genetic mutation: …", `main._smart_start`, `runner` → `genmut.run`):
  a subclass of `auto.Smart` (its rows, goals, cores, memory guards, final grid, `_verify`). Genes = 38 raw outputs (RSI, ADX, CCI, %K,
  sides …) + the formulas, each with its own ids (`g<i>_…`), warm-up ≤ 30 days; levels = the RANKED days' 5 … 95 % values (2 significant
  figures; a ±1 / 0-1 output: the points between its values); time-of-day genes from the session. Mutations (`Breeder`): add / remove /
  replace a condition (above / below only), flip above ↔ below, flip AND ↔ OR, move a level, a number (round values; a gene's own
  numbers only in the refine step), crossover (a side from another quant, ids renamed when they clash), a fresh quant on the owner's
  legs. Never: strike / premium / expiry / lots / legs / re-entries / adjustments / the day's settings. Limits 8 entry, 6 exit, 48 items.
  Budget plan: explore 60 % (2 – 4 islands, tournament, crossover 35 %, mutation strength grows while stuck, newcomers, migration every 5
  generations, a new gene bank every 25), refine 25 % (the 6 most different best quants walked: better → a step; else other neighbours,
  a step back, a bigger jump), the rest the final grid on the winner + `_verify`. Fitness (ranked days only) = `J` − shortfalls of profit /
  Kelly / worst fall against the quant now (aim "better") − a new fade − 0.004 a condition + 0.15 × the share of the 8 stretches earning.
  The finalists: better in every way, then the unseen days within 5 %, then no fade, then the fitness. Gene bank: worked out in the run's
  process and pinned in the shared cache (size from the engine's memory LIMIT, not what is free: the same seed → the same run), cores
  forked after it; a core's cache 120 MB; the cores breed and test (`_breed_task`) and return the quant's identity (`signature`).
  Report `rep["genmut"]` {generations, epochs, genes, tried, hall (10 different results, each runnable), timeline, genes_used, added,
  removed} + `rep["auto"]` (the steps card). Page: the third choice "Genetic mutation: the most powerful", its card (aim, budget 1 L …),
  "What the genetic mutation found" (`GenMutCard`: added / removed, formulas used, the 10 best with Run as a quant ↗).
- Measured: copy-38 BANKNIFTY 2024, 20,000 quants, 8 cores: 58 s — ₹72,436 → ₹1,06,438, worst fall ₹2,640 → ₹1,870, Kelly 2.66 → 2.70,
  unseen ₹16,742 → ₹16,804, better in every way, = an ordinary backtest. From the page (live engine): BANKNIFTY 2025, 1 lakh → 98,086 in
  7 min 16 s. CRUDEOIL 2025-06 → 2026-11, 20,000: 98 s, best ₹2.49 L → ₹5.37 L (recent fade → the recommended one ₹3.98 L, better in every way).
- Tests (scratchpad): `genmut_unit.py` (valid mutations 598/600, legs untouched, above/below only, levels = ranked days, same seed = same
  run, budget, explore → refine, hall = ordinary backtests, Stop), `formulas_unit.py`, `killcore_unit.py`, `genmut_ui.py` (builder formula,
  the three choices, a 1-lakh run from the page, result, Run as a quant, phone, console), gates61 (every engine suite, the four Quantman
  comparisons IDENTICAL, golden sweep rows, smart_unit).
- Round 61, later the same day: (1) the optimizer's shared cache also keeps a comparison's formula values (`sim.Run.operand_c`, key "op:" +
  the formula + the indicators it reads): a level change reuses them; the gene bank pins its formulas' values — CRUDEOIL 5.5 years ~1.8×
  faster a quant; gates62 all pass (golden sweep rows identical, the four Quantman comparisons identical, smart_unit, genmut_unit). (2) the
  aim: a quant short of the quant now on profit, Kelly or the worst fall (ranked days) costs 0.15 + 1.5 × the shortfall — CRUDEOIL 2021-04 →
  2026-11, 20,000 quants, 14 cores, 399 s: ₹4,53,425 → ₹8,84,050, worst fall ₹12,920 → ₹8,400, Kelly 1.44 → 1.44, unseen ₹2.54 L → ₹4.63 L,
  better in every way, = an ordinary backtest. Before (1 lakh, 48 min): ₹6.97 L but Kelly 1.31 — not better in every way, nothing recommended.

### 2026-12-01 — Quantman "DD NF CE + ADX 3 MINS copy-1" and Quantman's field names
- Q397 ("NF CE 2" folder, an optimizer result) lacks copy-1's Rsi 2 (70, 1 min) > 59; the exact copy-1 is Q399 in the Quantman folder (run 822):
  56 trades vs 55, 52 same entries, 48 same P&L, ₹1,50,914 vs ₹1,29,350. The rest are data, not formulas (Super Trend as TradingView = as
  pandas-ta, same trades): 2025-05-15 Quantman's tick prices hit the trailing stop inside the 13:09 minute (−1,700; Lens's minute candles
  +13,260); 2023-09-12 Fyers has no option prices; four signals within 1 point / 0.1 RSI of the level; two Super Trend exits 0.15 – 1 point
  apart. From 2026-08-03 the index is flat 15:15 – 15:28 nearly every day (NSE's closing auction), which moves a 1-candle Super Trend.
- Builder field names = Quantman's (`KINDS`): No of candles, Bollinger Multiplier, CPR Narrow range / Wide range, Traditional, Chandelier
  ATR period / Use close price, Stochastic RSI K period / D period, Ichimoku Span period; the optimizer's knob labels use the same names.
  Open: Quantman's CPR "Moderately range" and its "Moving Average For ATR" (read as ATR smoothing SMA) — rules not known, not built.
- 2026-12-02 — Quantman's minute walk (from the :14 / :29 / :44 exit stamps of every CSV in `D:\Trading\oracle server\Data`): open (:14) →
  high (:29) → low (:44) → close, on the index — a CE (or future) the same way, a PE low first. Same-day stops / targets: CE 59 targets at :29,
  246 stops at :44; PE 111 stops at :29, none against. Lens checks the stop before the trail (= PE buys only). Tested on the Python engine
  (scratchpad `tsl_order.py`, `index_path`): BN CE 11 AM 124 → 133 of 133 same P&L, copy-4 50 → 51, copy-1 48 → 49, nothing worse. Owner,
  same day: "work like Quantman … change the engine like Quantman" → built (round 64, below).
- Book profit P2 may equal P1 (Quantman "TSL P1(45%), P2(45%)"): strategy.py / builder.jsx edited, not deployed; then Q356 P2 44 → 45.

## Round 64 (2026-12-02): Quantman's minute walk in the engine
- **Rule** (owner: "change the engine like Quantman"): a minute is walked along the index — open → high → low → close. A CE or a future goes
  the same way, a PE the other way (low first). When the leg's favourable extreme comes first (a CE / future bought, a PE sold) and the open
  is not already past the stop: a target reached there closes the leg; else the trailing stop / book profit moves on that extreme, then the
  adverse extreme is checked against the moved stop. Otherwise (a PE bought, a CE sold) the stop first, as before.
- **Where:** `sim.Run.stops` (Python reference), `kern.rs` `stops` (lc_manage, lc_run and the sweep through run_days). Leg row field 34
  `LOWF` (1 = a PE; `core.py` packs it from `L["ref"]`, `nat.rs` `Opened.lowf` from the contract's `ci`); `LF` 35; core VERSION 11.
- **Fixed with it:** `kern.rs` `write_row` set `r[KEXP + 1] = 0.0` after `r[TICK]` — KEXP + 1 is TICK, so a leg Rust opened lost its MCX price
  step (trailing stops rounded to 5 paise in the optimizer's runs); now `r[LOWF]`.
- **Book profit P2 = P1** allowed (`strategy.py`, `builder.jsx`): Quantman "TSL P1(45%), P2(45%)".

## Round 65 (2026-12-02): the Portfolio manager (side nav, below Commodity) — deployed 2026-12-02 with round 64
Owner: "~₹1 Cr in my demat … the huge lot quantity … lost ~₹60 L within a month or two … I was poor on diversification — all the money on
10 – 15 quants … I want an advanced portfolio manager, the best quant manager / research analyst … position size and scalability, even at
₹10 Cr / ₹100 Cr … I need to sleep in peace". Plan: `~/.claude/plans/jazzy-chasing-wave.md`.
- **Engine** `engine/pm.py`, bt_runs kind `portfolio` (runner `_execute`; strategy = the job: capital, limit ₹, months 1–3, sure 20 / 100 /
  1000, fill_pct, window minutes, quants [{id, run_id, name, size}], others ≤ 200 of the person's finished quants):
  - per quant per day at 1 unit (the quant as built; sizes are whole multiples): P&L (a held trade on its exit day), the day's worst point
    (`quant_days`), money tied up (premiums; sold options 12 % of strike × qty, futures 15 % — estimates), turnover;
  - the common period of all quants; correlation → effective bets (Σλ)²/Σλ², groups (average link ≥ 0.5, labelled by index · CE/PE bought
    / sold · median entry time);
  - risk: the deepest fall from a high within 21 / 42 / 63 days (`worst_drop`, the start counts as a high, intraday worst points included)
    on 10,000 made-up futures (blocks of 10 real days, all quants together, seed 20261202) and on the real history (worst window + dates);
  - liquidity (`read_volumes`, each day's chain read once): each leg's entry and exit traded quantity over `window` minutes (default 3 —
    "a big order takes some seconds"); capacity = units fitting fill_pct on 9 of 10 trades; impact = 1 % × √(share) a side → c · m^1.5;
    exits in thin minutes (deep ITM, near the close) are the usual limit; Bank Nifty monthly options are thin (~4,500 units a minute ATM);
  - **sizes** (`Sizer.size`, greedy): candidates ranked by profit (net of impact, × 0.5 when the last 6 months fell under half the
    earlier pace) per unit of added daily risk; the pick checked on the made-up futures in a ROUGHER market (every loss × 1.5) — that
    1-in-N loss AND every quant's worst month at once both ≤ the limit; capital (busiest day ≤ 70 %), capacity (at least 1 unit — thin
    quants flagged), ≤ 20 % of the risk a quant / 35 % a group (once the sizes are big enough to mean shares); `why` per quant
    (limit / capital / volume / spread / impact / losing) → "stops at";
  - report: verdict too_big / concentrated / ok / rethink + checklist, now vs recommended (1/2/3 months × 1-in-20/100/1000, history),
    size curve × 0.25 … 4, stress (worst months together, rougher, +0.5 % fills, last 6 months), yearly per quant, scaling ladder ₹1 Cr …
    ₹100 Cr (each from the one before), quants worth adding (near-copies shown once), rules (each quant's pause = 1.5 × its own 1-in-N
    fall at its size; the monthly brake = half the limit), and `matrix` (days × quants P&L / low / money, the first 2,000 paths' block
    starts, mu, impact) for the page's instant what-if.
- **API** (`main.py`, `lens_portfolios` in db.py): `GET/POST /api/portfolios`, `GET/POST /api/portfolios/{id}`, `…/delete`, `…/analyse`
  (own quants only, finished backtests required, the same open-run limits as backtests).
- **Page** `pm.jsx` (`/pm`, `/pm/new`, `/pm/:id`): saved list; setup (quant picker with search / NSE / Commodity, your sizes, capital
  chips, loss limit % or ₹, months, how sure, market share per order over 1/3/5 min); report (verdict + checklist, tiles, the sizes
  table with a "Try" column re-checked in the browser — `riskOf` = pm.py on the first 2,000 paths — "Make these my sizes", risk table,
  size curve, diversification groups + correlation map, stress, rules, scaling ladder, quants worth adding). Styles `.pm-*` in app.css.js.
- **Checked:** `pm_unit.py` (scratchpad, made-up quants with known answers: P&L adds back, copies = 1 bet, 3 unrelated ≈ 3, a known
  worst fall, limits / capacity / capital kept, 15 near-copies flagged, 80× sizes flagged, same input = same report, capacity by hand);
  `pm_real.py` (read-only on the DB): the owner's Quantman folder, 99 quants, 25 s — "99 quants behave like 4.7 independent bets", the
  BANKNIFTY CE group 39 % of the risk, every stress test within ₹15 L at the recommended sizes.
- **Deployed** 2026-12-02 (lens-api / engine / worker / web, core VERSION 11). `pm_ui.py` on the live app (26 checks: menu, empty list,
  picker, limit, Save and analyse → report in ~5 s, every section, Try changes the risk at once and equals the report's figure with the
  recommended sizes — the page gets all 10,000 paths' block starts —, Make these my sizes, the list, 400 px phone emulation, console).
  Still to do: a written walkthrough of the owner's own live portfolio.
- **After the deploy:** Q400 (copy-4) ₹1,54,528 → ₹1,39,568, 51 of 58 trades = Quantman (the 15 May 2025 trade closes at 235.35);
  Q356 BN CE 11 AM with P2 45 (was 44, the old check) → 133 of 133 same entries = Quantman's P&L, ₹97,898 vs ₹99,273.

## Round 66 (2026-12-03 / 04): the genetic mutation's search in Rust · the manual sampled search on the Rust sweep · Rust first everywhere
Owner: "convert the entire mutation to Rust"; then "most speed along with the quality … even for the small search use Rust … Python just
the secondary backup … for the genetic optimization, mutation and manual, always Rust as default even for 100 runs or 1 Cr runs".
Plan: `~/.claude/plans/jazzy-chasing-wave.md`. Core VERSION 12 (13 with the conditions below).
- **The evaluator** (`core/src/gm.rs`, `engine/gmplan.py` GmPlan): a candidate (genome) = the knob vector + per case its Entry / Exit terms
  (kind 0 a sweep term — the owner's own, its flipped copy, a time-of-day term per side; kind 1 gene g above / below level lv) with joins
  read left to right. The template quant (every time term AND-appended to each Entry / Exit, never true) gives the sweep plan every term;
  knobs = the legs' SL / trail / TP, targets, the owner's own levels (±6 round steps) — not the indicators' numbers (the final grid tunes the
  winner's). Genes: each gene's minutes as one byte (levels below · equal-a-level bit · 255 NaN) from the ranked days' levels
  (`genmut.levels_of`), worked out once on the search's cores (`_genes_run`: 16 genes a quant reading only them, written into one shared
  map; a core's memory from the market's size — an MCX day is 895 minutes; the cores are watched every 0.2 s and a killed core's chunks
  are redone on half as many: `gm_watch.py`). Fitness = `GenMut.fit` line for line (J, shortfall, consistency, fade, simpler wins, the
  fade aim's steadiness). `gmplan.check`: 40 random genomes run by Rust must equal the Python engine's plain backtests bit for bit (rows,
  fitness, refusals) before the search, else the Python search runs and the report says why (`genmut.engine_why`).
- **The search** (`core/src/gmsearch.rs` `lc_gm_search`): Breeder + explore + refine with Python's rules (operator weights, islands,
  tournament of 3, 35 % crossover, newcomers 5 – 30 %, heat ≤ 5, migration every 5, the 6 most different shapes walked with go-back steps;
  shares 60 / 25 %), its own xoshiro256** numbers seeded per child → the same seed = the same search on any thread count. Limits: adding
  stops at 8 entry / 6 exit (the owner's own may hold more), ≤ 48 items (base items read + each gene's), every case an Entry, Y ≤ 0.75 X
  unless the owner's own pair. Ties are broken by the genome's hash, never a map's order. The hall (≤ 400, the owner's quant always kept)
  goes back through a buffer sized from the quant's own condition counts (status −8 rather than a quant dropped — a 28-term quant lost 116
  hall quants before). Exact speed-ups: tried before → its fitness (genome hash); "same output → skip" (`sweep.rs out_key`: a 128-bit
  fingerprint of the candidate's own Entry / Exit bitsets, the other conditions' ids, the patched knobs and the day loop's end → an earlier
  row, `OutMemo` ≤ 300 MB, `LENS_GM_SKIP=0` off); the ranked days only (`cut_day`: aim "better", intraday — the fitness reads nothing after
  them; `LENS_GM_CUT=0` off). At the end every hall quant is run again over every day without the memo and its fitness must come out the
  same (status −10 otherwise) — the hall's rows are always fresh, whole-period ones.
- **genmut.py**: `_search_rust` (the plan, the check, the search on a thread; progress / Stop / the time limit read every second through
  `ctr`), the hall into `self.hall`, then the same final steps (finalists → feel → the final grid → verify → report). `LENS_GM_RUST=0` or any
  failure → the Python search, with the reason in the log and `rep.genmut.engine_why`. `summary.auto_phases.rust_plan / rust_search`.
- **Manual optimizer**: the sampled search ("Smart (approximate)") now runs its batches on the Rust sweep (`Search.test_many` →
  `Plan.many`, `run`: a plan for every method; variants that do not fit together → Python with the reason). The sweep's CHECK runs its
  samples in one `many` call on the cores (was each sample alone on a cold worker, twice): copy-38 setup 12.3 → 5.3 s, the same check.
- **Page**: the genetic mutation's time estimate = preparing + the search at this quant's measured pace (its last Rust run) + the final
  tuning and report (`#opt-est-parts`).
- **Checked:** `gm_cmp.py` (phase 1: random genomes = Python, 5 quant types + the fade aim) · `gm_search.py` (the same seed on 8 / 2 threads;
  skip + cut = every day without skip; every hall quant = its Python backtest; limits, realism, nothing forbidden changed; the quant now's
  row) on copy-38, BN 3N - 2 (pair), BN CE 11 AM, DD NF CE (fade aim), CRUDEOIL — all ALL SAME · `gm_watch.py` · `genmut_unit.py` (Rust and
  LENS_GM_RUST=0) · `smp_cmp.py` (the sampled search's report, Rust = Python field for field, jobs A / B / C) · `bench_opt.py` golden rows
  (job A re-recorded on the Python engine: round 64's minute walk had changed it by design — A / B / C identical, 40 / 40 plain backtests).
- **Measured** (laptop, one-off container, 12 cores): 1 lakh — NIFTY DD NF CE 79 s (prepare 11 · search 46 · final steps 21), BANKNIFTY
  copy-38 98 s (12 · 38 · 45), CRUDEOIL 4 min (41 · 141 · 54; found better than now in every way, verified: ₹4.83 L vs ₹3.23 L). The Python
  search: ~16 min a lakh. The search on copy-38 (20,000): 1 thread 582 a second, 8 threads 1,684 (the laptop gives ~3× for 8 threads,
  nothing more for 16). Preparing: copy-38 111 → 14 s, CRUDEOIL 340 → 30 s. 1 crore ≈ 1½ – 2 h (not run: each candidate is its own quant).
- **The optimizer's runs' conditions on the core** (deployed 2026-12-04, core VERSION 13): `Run(lean=True)` (every quick test of the
  genetic optimization / mutation, `Search.trades`, the Python-engine fallback) works each comparison out with `cond.rs` (`core.term_bits`
  → `lc_term`: numpy's element-wise rules; an operand that is not float64 — a float32 price, NEP 50 — is compared by numpy and packed),
  combines them left to right (`lc_combine`), keeps them in the shared cache as bits ("bits:" keys, 64× smaller), and the kernel reads
  bits (`kern.rs Head.bits` — the 13th header value; `lc_run` passes it to `run_days`). A quant the kernel does not take gets bool arrays
  back (`Run._unbits`). `LENS_RUST_COND=0` = numpy's. The CHECKs' reference stays independent: `sweep._numpy_ref` runs the Python side
  with numpy's conditions (the sweep's CHECK and `gmplan.check`). Gate `cond_bits_cmp.py`: 6 quants (copy-38, BN 3N pair, BN CE 11 AM,
  NIFTY, a positional, CRUDEOIL) every condition's minutes and every trade identical; the genetic optimization's quick tests the same rows —
  prune 6.0 → 4.1 ms, feel 21 → 17–19 ms each (feel is mostly indicator work: windows / minutes / bars already on the core, numpy glue
  left — the indicator pipeline in Rust, round 56's plan, is the next step there). gates67: every suite, core_cmp, golden rows, the report
  four ways, the sampled search, the four Quantman comparisons identical; live genmut_ui passes (1 lakh in 21 s).
- **Next (owner 2026-12-04: "the next gen of the genetic mutation in Rust — not random sampling; understand, try different indicators with
  complex maths"):** formulas built by the search from a bank of basic values (Math / Previous value items, depth ≤ 3), learning which
  genes / operators help (bandit), the quant's own losing trades pointing at filters, guards against luck; gated like round 66 and
  measured against round 66 on 3 quants × 3 seeds.

## Round 67 (2026-12-04): the next-gen genetic mutation — formulas built by the search, learning, the quant's losing trades, a validation stretch
Owner: "mutation means not the random sampling … try different indicators with very complex maths … the next gen of the genetic mutation in
Rust … quality and efficiency very important". Plan: `~/.claude/plans/next-gen-genmut.md`. Each part has its own switch (env, default on):
`LENS_GM_FORM`, `LENS_GM_LEARN`, `LENS_GM_VAL`; all three 0 = round 66's search exactly.
- **Formulas built by the search** (`core/src/gmform.rs`; GTerm kind 2):
  - **Bank** (`gmplan._bank_pick` / `_bank_setup`): the genes' float64 values, the raw indicator outputs first, then the ready-made
    formulas group by group. Size: `LENS_GM_BANK_MB`, else 8 % of the engine's memory LIMIT, ≤ 1.5 GB (the limit, not what is free, so
    the same seed gives the same search on a machine). Written by the genes' own forked cores into `_bmap`.
  - **Units** (gene `unit`: osc / side, else the formula's %, ×, 0-1, pts → classes OSC · SIDE · PCT · RATIO):
    - `+` and `−` join one unit; two sides added = an agreement score;
    - `×` gates or signs by a side, or weighs by a ratio or a number;
    - `÷` makes a ratio of one unit, or scales by a ratio;
    - x − x and the like are refused.
  - **New formulas** (`FormTab::fresh`): a − b · a × side · a ÷ b · a + w × b · (a − b) ÷ c · a + b + c.
  - **Mutation** (`grow`): wrap (× side, ± a value of its unit, + a weighted value, ÷ a ratio), swap a value for one of its unit, change an
    operation, graft a part of another formula met in this search, simplify, change a weight. ≤ 5 values, depth ≤ 3.
  - **Values:** numpy's rules exactly — `÷` gives NaN where the divisor is 0, no fused a × b + c. Gate `form_cmp.py`: 225 formulas
    identical to the Math item to the bit.
  - **Levels:** 5 round numbers at the ranked days' 10 … 90 % points, with 0 added when the values change sign. 11 points overfit (see
    the measurements). Each formula is read as one byte a minute, like a gene (`Worker::form_bits`, cache kind 4).
  - **Table:** made only on the search's main thread in task order. Worked out on the threads after each generation (`ensure`). Bytes
    above `LENS_GM_FORM_MB` (else 5 % of the limit, ≤ 1 GB) are let go least-recently-used first and worked out again when needed.
  - **Identity is content-based:** a formula term's hash in `sig` / `shape` is its content; grafts come only from this search (`begin`);
    a formula that turns out to say nothing is still tried. So a second search on the same plan is the same search.
  - **As a quant:** `gmplan.form_quant` writes a fully bracketed Math item (`id nf<k>`, `"built": true`, a readable name such as
    "(RSI 21 (1 min) + +DI − −DI (7)) × Parabolic SAR side (5 min)"), with its genes' items above it.
  - **Fitness:** each operation of a built formula costs 0.002 (`genmut.built_ops` = gm.rs). The 48-items limit counts the formula's
    Math item plus its genes.
  - **The check:** the CHECK's random genomes include random formulas (`form_add`).
- **Learning** (step 2, `gmsearch.rs credit / reweigh`):
  - Each child bred from a known parent credits what its breeding used: the operator, the gene, and the bank values of a new or changed
    formula. That is a try, plus a success when it beat the parent (a crossover: the better parent). Credit is given in task order, so the
    same seed learns the same on any thread count.
  - Operator weights × 0.4 … 2.5. Genes and bank values are weighted ∝ (their shrunk success rate ÷ the average)^1.5, within 0.2 … 5.
  - 25 % of the choices stay uniform (`EXPLORE`).
- **Where the quant loses** (step 3, `gmplan.screen`):
  - One ordinary backtest of the owner's quant. On each of its ranked-days trades, at the entry minute, every gene's level is tried
    above / below as an extra Entry filter, keeping ≥ half of the trades and ≥ the fewest allowed.
  - Score = the profit of the trades it leaves out, negated (it scores when it leaves out losers).
  - → per gene a prior (× 1 … 3, fading as its own tries grow: ^20 / (20 + tries)), and the 8 best filters of different genes.
    `lc_gm_prior`.
  - The best filters are tried first, as Task kind 4 in each island's first generation, when the quant has one case.
- **Validation stretch** (step 4; aim "better" with the ranked-days cut; `gm.rs Val`, `val_begin` / `val_end`):
  - The search chooses on the ranked days' first 75 %. It has its own row layout (`train_spec`) and the quant now's training row; the
    minimum trades are scaled on that part, and the full minimum still applies on the ranked days.
  - A quant's place in the hall = its training fitness − the shortfall on the last 25 % (`val_pen`: profit below the quant now's by more
    than 5 %; worst fall deeper).
  - `full_rows` then works out every hall quant over the whole period with the plain fitness (= the Python engine's).
  - The unseen days stay untouched for the report.
- **The report:** `rep.genmut.formulas` {made, worked_out, mb, bank} and `formulas_used` (the built Math items the winner reads). The page
  (GenMutCard) shows "N new formulas tried" and "New formulas it built and used".
- **Checked** (scratchpad):
  - `gm_search.py` / `gm_gate5.sh`, five quants — copy-38, BN 3N (pair + adjustments), BN CE 11 AM, NIFTY with the fade aim, CRUDEOIL.
    The CHECK incl. formulas passes. The same seed gives the same hall on 8 / 2 threads. The skip + ranked-days cut = every day without
    the skip. Every hall quant (up to 397 of 399 reading a formula) = its Python backtest, row bit for bit, fitness exactly.
  - `form_cmp.py`.
  - The existing gates (`gates68.sh`).
- **Measured** (`gm_quality.py`, budget 30,000, seeds 11 / 12 / 13 — the hall's 10 best by fitness, their unseen-days profit ÷ the
  quant now's):

  | | NIFTY DD NF CE | copy-38 | BN CE 11 AM | mean |
  |---|---|---|---|---|
  | round 66 (all off) | 0.28 | 0.88 | 0.23 | 0.46 |
  | + validation | 0.71 | 0.89 | 0.80 | 0.80 |
  | all on (5 levels) | 0.91 | 0.68 | 0.77 | 0.79 |

  - Formulas or learning without the validation stretch fit the ranked days harder: best fitness +12 – 22 %, unseen 0.64.
  - Formulas with 11 levels, or without learning, overfit more.
  - The validation stretch is what made the hall hold on unseen days.
  - Speed: ~1.3 – 1.6× round 66's time a candidate (the formulas' values worked out on the threads).
- **Deployed 2026-12-04** (core VERSION 14; idle check first): gates68 all pass. opt_unit's known time-limit item stays as since round 54.
  The four Quantman comparisons are identical. Golden rows 1,296 / 320 / 648 identical. `gm_gate5` all five quants ALL SAME. Live
  `genmut_ui.py` ALL PASSED: a 1-lakh run (98,110 tried) in 43 s from start to report (round 66: 21 – 24 s).
- **Open:**
  - the exits screen (values at the minutes where open trades gave back);
  - a "k candles back" (Previous value) bank for slopes of any value;
  - the quality measured at 1 lakh and on more quants (3 seeds × 3 quants here is noisy, ± 0.15 per quant).

## Round 68 (2026-12-04): the unseen days' curve — what predicts it, measured; the optimizer's ranking; memory
Owner: "the unseen section — the last few months or year — is not steady, flat over the period … the nature of all the quants … bring
something better for the mutation and the optimization, in Rust; test the remaining".
- **Study** (`gm_study.py`, ~1,700 different quants of 3 quants, the genetic mutation's halls; `opt_study.py`, every setting of the
  bench jobs A / B / C from their golden rows):
  - Read on the ranked days only, the **Sharpe ratio** predicts the unseen days' profit and steadiness, across quants (+0.13 … +0.55) and
    across one quant's settings (job A +0.70 / +0.80).
  - Kelly, the ranked days' profit and "strong lately" (the trend of the 8 stretches, the last stretches ÷ the first) do not; they are
    often the opposite (BN CE 11 AM: profit −0.30, Kelly −0.40).
  - The typical quant found earns 0.13 – 0.53× its earlier pace on the unseen days (the flat curve the owner sees).
- **The optimizer's ranking** (`optimise.score`, every search type, walk-forward too): 75 % the goals in order + 25 % the Sharpe
  ratio's standing (`STEADY`, `LENS_STEADY=0` off).
  - On the bench jobs' every setting, the top 10 % earned on the unseen days ₹30,270 → ₹38,397 (copy-38's exit), ₹39,976 → ₹41,323
    (BN 3N's legs), ₹42,698 → ₹42,765 (the NIFTY RSI quant).
  - The page's goals (i) and ranking (i) say so.
- **Not kept: the same idea in the search's fitness** (`auto.Smart.J` + gm.rs `steady`: the Sharpe gained 25 % instead of the
  recency-weighted profit, Kelly 10 %). It made the genetic mutation's 10 best hold worse on the unseen days: NIFTY 0.91 → 0.35,
  copy-38 0.68 → 0.90, BN CE 11 AM 0.77 → 0.64; mean 0.79 → 0.63. A number searched for hard gets fitted to the noise. It stays behind
  `LENS_STEADY_FIT=1` (default off; the gm.rs flag bit 4 follows it).
- **Honest choices** (owner: "which is best for my research and better results, go with that"; `optimise.HONEST`, `LENS_HONEST=0` as
  before). Before, "Only better than now" (whole period), "Still strong lately" (the last `recent_pct` % of the whole period), the smart
  optimizer's ~10 step checks (`oos_ok` = the unseen days' profit) and `keeps_better` (whole-period Kelly / drawdown) all read the unseen
  days, so the page's unseen numbers were partly chosen on. Now every choice reads the ranked days only:
  - `Search.tags` / `tags_all`: "beats" = the ranked days' profit / Kelly / drawdown vs the quant now; "fades" = the ranked days' last
    quarter (2 of their 8 stretches) lost money or earned under half the pace of the rest.
  - `auto.oos_ok`: the ranked days' latest quarter (those 2 stretches) not below ref's by more than tol. `unseen_ok` = the old test, for
    what is shown (the genetic mutation's hall "oos_ok").
  - `keeps_better`: the ranked days.
  - The aim "remove the fade" keeps the whole period by its own definition.
  - The lean store keeps part 0's Kelly / drawdown and every scored part's Sharpe (`lean_cols`).
  - Page: the two filters' (i) say "on the days used to choose … the unseen days stay an honest test".
- **Memory** (BN 3N, a pair, was killed at budget 30,000 in 6 GB):
  - the bank is now 8 % of the engine's limit (was 12 %), the formulas 5 % (was 8 %);
  - the "same output" memo is limited in bytes (`OutMemo.held` / `cap`; with the validation stretch each row is two rows).
  - BN 3N at 30,000 now peaks at 5.98 GB in 6 GB (round 66 at 10,000: 4.4 GB).
- **1 lakh, round 66 vs now** (`gm_lakh.sh`, honest picking, 3 seeds; the hall's 10 best: unseen profit ÷ the quant now's):

  | | pick's unseen profit (round 66 → now) | 10 best (round 66 → now) |
  |---|---|---|
  | NIFTY DD NF CE | ₹15,771 → ₹27,745 | 0.30 → 0.39 |
  | copy-38 | ₹26,786 → ₹27,066 | 0.61 → 0.60 |
  | BN CE 11 AM | ₹2,310 → ₹8,998 | 0.23 → 0.59 |
  | BN 3N | ₹27,291 → ₹39,037 | 0.47 → 0.81 |
  | mean | | 0.40 → 0.60 |

  - The unseen pace ÷ the earlier pace stays 0.12 – 0.35.
  - At 30,000 the same version averaged 0.79: a larger budget fits the ranked days harder.
- **Checked:**
  - gm_gate6, all five quants ALL SAME.
  - gates69: the four Quantman comparisons identical; golden rows identical; smart_unit, genmut_unit, core_cmp, cond_bits all pass;
    rep_cmp passes after the `lean_cols` fix.
  - opt_unit: the two ranking checks now work the new number by hand (75 % goals + 25 % Sharpe); only the known time-limit item fails.
    `better_unit` still encodes the whole-period "better" (`LENS_HONEST=0`).
  - Peaks in 6 GB at 1 lakh: 3.2 – 6.3 GB (BN 3N, a pair, the most).
- **Deployed 2026-12-04 ~13:10** (idle check first). Live `genmut_ui.py`: ALL PASSED, 1 lakh in 38 s.

## Round 69 (2026-12-05): pause for every optimization · Math in the Entry / Exit · goals in strict order · the portfolio manager's matrix, drawdown and optimizer
Owner: "a pause button for all the optimizations, restart from the pause — in Rust"; "if I select Math with indicators, ask Math at Entry or
Exit"; "Steady growth · more profit hierarchy — not sure it works, make it work properly"; "the portfolio manager is not helpful — no
correlation matrix, no cumulative drawdown graph … an (i) on every metric … a portfolio optimization: less investment for better results — what
the top quant companies use from research … you know the backstory of my loss". Plan: `~/.claude/plans/jazzy-chasing-wave.md` (its §4
correction: the round-65 Portfolio manager is improved, not rebuilt; the owner keeps every section). Owner's choices: strict order with a 5 %
band; the optimizer's aim = most profit per rupee within the loss limit; capital = premium paid (sold legs not counted); pause within seconds.
Also found and fixed this round: the laptop's slowdown (2026-12-05) was its power state (the processor at ~13 % of its speed after an unclean
shutdown / on battery; MyASUS Full-speed + Best performance + a full shut down fixed it — memory `laptop_throttle`), not the code: O793 re-run
on the new code 30,917 settings a second vs 11,776 on 30 Nov.
- **Pause** (bt_runs status `paused`; `POST /api/bt/runs/{id}` action `pause` for `main.PAUSABLE` = grid · smart · genmut · smartauto, `resume`
  also from paused; one search at a time also on Resume). The runner's callbacks answer "pause" (`told`); each engine saves its place and
  raises `sim.Paused`; `_execute` leaves the run paused ("Paused · N settings tested — Resume carries on from here"). Results files live in the
  engine's volume `lens_work` (`LENS_WORK_DIR=/data/work`, kept by a restart); `runner.main` removes those of runs done / deleted (and of
  stopped / failed ones after 3 days) every 10 minutes (`sweep.clean_work`). Page: Pause beside Stop (`#opt-pause`), "Saving its place…",
  Resume (`#opt-resume`) on paused runs.
  - Grid on the Rust sweep: Stop / Pause set the threads' stop (they finish their chunk — rows are flushed before a chunk ends, so a state of
    "tested" always has its row); `Search.sweep` saves the states + the store's layout (`pack_sweep`, opt_checkpoints) and leaves the rows in
    `sweep_run<id>.f64` (or `.mem.npy` for a store held in memory); Resume: `sweep.Plan.run` reopens them (`S.sweep_resume`, same layout or it
    starts again) and `lc_sw_run` skips the tested settings. A crash keeps nothing (a chunk may be half written). Grids inside the genetic
    optimization / mutation (no `save`) just stop. The Python engine's grids keep the dict checkpoint (`Search._poll`).
  - Genetic mutation (core VERSION 15): replay. The search is deterministic (each child's numbers from its seed), so it keeps a journal: every
    quant run → (signature, fitness, hall value) and every formula's levels (by content hash) — `gmsearch.rs jr` / `write_journal`, out through
    `lc_gm_journal`, written at every end. Resume: `lc_gm_replay` → the search runs from the start, every quant in the journal taken from it
    (`rc`), formula levels adopted without their values (`FormTab.adopt`; values worked out only for quants run now) → the same state at the
    pause, then it carries on. Pause stops within a second: the threads check the stop flag before each quant (`ctr[3]` 2 = pause, 1 = stop).
    The hall no longer holds rows while searching (`Ev.hv`, `fresh`; full_rows works every hall row out at the end anyway). Files:
    `gm_run<id>.journal` + `smart_run<id>.journal` (the final steps); opt_checkpoints data `GMJ1`.
  - Genetic optimization (`auto.Smart`): the same replay in Python — `rows()` and `_grid()` journal every row / grid report by the exact quant /
    grid asked (`_jkey`), pickled to `smart_run<id>.journal`; Resume answers from it (no random numbers in the smart optimizer).
    opt_checkpoints data `SMJ1`.
- **Math placement** (`allow.math_side` entry | exit | both, `lc_gm_fside(h, mask, formula-gene flags)`): `Br.term` makes formulas and
  ready-made formula genes only on allowed sides (a formula gene drawn for a disallowed side → a plain gene), `form_op` and the screen's seeds
  likewise. "both" draws the same numbers as before. Page: "Math in the Entry · the Exit · both" under "Add indicators with Math"
  (`#opt-gm-mside`); "Add indicators" off → the mutation is refused (422) and the page says to use the genetic optimization.
- **Goals in strict order** (`optimise.STRICT`, `LENS_STRICT=0` = the old 50/33/17 + 25 % Sharpe): `strict_keys` / `score_strict` — goal 1 in
  5 % bands of the best (`BAND`), goal 2 in 5 % bands inside each, the last goal by value, the Sharpe only for exact ties; the score = the place
  (100 first). Rust `rep.rs lc_strict` (= numpy bit for bit, `strict_cmp.py` 300 awkward sets; 1 crore 8.6 s vs numpy 22.9 s). The final picks
  follow it after their gates (`genmut._finalists`, `auto._better_end`). The searches' own fitness is unchanged (weights in order). Page:
  goal chips say "decides · within 5 % · then the most" and the (i) explains the order.
- **Portfolio manager** (pm.jsx): the correlation matrix with names and numbers + "losing on the same day" (of the days either lost, both
  did) (`Matrix`, `#pm-matrix`), the profit + cumulative drawdown chart at the Try sizes, per quant or all (`Underwater`, `#pm-under`), an (i)
  on every tile, column and section; the old unlabelled heat grid removed.
- **Portfolio optimizer** (`pm.optimizer`, report `optimizer`, page `Optimizer` `#pm-opt` with "Try these"): five ways of sizing under the same
  rules as the recommended sizes (1-in-N loss in a rougher market, every worst month together, busiest day ≤ 70 % of capital, capacity):
  most profit per rupee (`_per_rupee`: Δprofit ÷ Δ(premium tied up + bad-stretch loss)), recommended, equal units, risk parity (1 ÷ σ),
  hierarchical risk parity (`_hrp`, López de Prado 2016), each scaled with `_scale`; capital needed = premium on the busiest day + the 1-in-N
  loss; each also chosen on the first 70 % of the days and run on the last 30 %. "Best" = among the ways that reach 75 % of the largest
  profit, the most profit per rupee on the later days. `measure`'s max drawdown fixed (the peak before the day, as `worst_drop`).
- **Focus: Entry · Exit · Both** (owner 2026-12-05/06: "default both; Exit = only the SL, TSL, target and the exit conditions"; `allow.focus`):
  mutation (Rust `Br.scope`, `lc_gm_fside` mask bits 2 – 3): `cands` / `flip_join` skip the other side's slots, `add` refuses it, `cross` never
  crosses it, `random_quant` keeps it as the owner's, `seed_term` (Entry), `tweak_number` (the legs' / targets' numbers = Exit side). Genetic
  optimization and the mutation's final steps: `Smart.knobs` = knobs_of within `auto.in_focus` (Exit: `is_exit_side` or an indicator only the
  Exit reads — `side_reads`; Entry: Entry levels or indicators only the Entry reads); `_prune` only its side; exits / targets only with Exit,
  filters / setups only with Entry. The Python fallback search (`Breeder`) does not know the focus. Page: "What it may change" in both setups
  (`#opt-gm-focus`, `#opt-sm-focus`). `focus_test.py`: mutation Exit only — 295 hall quants, every Entry + level untouched; Entry only — 382,
  every Exit, level and SL / TSL / target untouched; genetic optimization both ways — every tuned number / removed condition on its side.
- **Quantman-only outputs** (owner 2026-12-05: "Super Trend side · Direction is not in Quantman"): the mutation's genes no longer read
  `direction` / Aroon `oscillator`; `genmut.side_genes` builds them as Math items over Quantman's outputs (close − Super Trend / SAR / Half Trend
  value: above 0 = the up side; Aroon up − down), only with Math on; Chandelier side dropped (no single line); the ready-made formula
  "Aroon oscillator" is (up − down) ÷ 100.
- **Build in Quantman** (owner 2026-12-06: "it takes most of the time to implement a Lens strategy in Quantman … Quantman doesn't support the
  full Math — one by one … a copy-and-paste button on every quant page; keep View details"): `quantman.jsx` (`#r-qm` beside `#r-details`,
  pop-up `#qm`): numbered steps in Quantman's order (create · each indicator with its settings / Item / interval / chart · Math items split
  one sign at a time by precedence (`mathSteps`: shunting-yard → steps "<name> 1 … <name>", the last keeps the name) · a value n candles back
  first as a Previous value item · Signals · Entry / Exit When per case (left-to-right note when AND and OR mix) · legs · targets ·
  adjustments · advanced options · expiry), Copy per step, Copy all, tick-off.
- **Checked:** pause — grid 32,000 in memory (stops 0.1 – 0.2 s) and 33,35,904 in memory / on file (0.3 – 0.4 s), each paused twice: the
  report = the straight run's; mutation (copy-38, 20,000, paused inside the search twice, 0.1 s) and genetic optimization (30,000, 0.1 – 0.2 s):
  the report = the straight run's (`pause_grid2.sh`, `pause_gm.sh` — one process per leg, frozen code). Math placement: "both" = the round-68
  search (hall, timeline, spent), Entry / Exit only never put a formula on the other side (`gm_ref.sh`). Strict order: Rust = numpy on 300
  awkward sets (`strict_cmp.py`). gates70: the four Quantman comparisons IDENTICAL to round 67, golden rows identical, ind_cmp 1,944
  identical, smart_unit / genmut_unit / core_cmp / cond_bits / gm_search ALL PASSED; resume_unit's stop-without-run-id fixed; opt_unit's two
  ranking checks rewritten for the strict order. Portfolio optimizer on the owner's 105 quants (₹1 Cr, ₹15 L limit, 95 s): most profit per
  rupee ₹2.04 Cr a year on ₹47.9 L needed (425 %), recommended ₹1.99 Cr on ₹58.5 L (340 %); on the later days equal units 208 % vs per rupee
  205 % (marked best).
- **Deployed 2026-12-06** (idle check first; core VERSION 15, volume `lens_work`).

## Round 70 (2026-12-06): the Portfolio manager's report rebuilt around your capital and the quant page's charts (frontend only, `pm.jsx`)
Owner: "the cumulative P&L first … eliminate some … the stats of all the quants … the correlation matrix … how the P&L changes as I increase the size —
sized automatically from my input"; "the quant graphs … my capital is ₹1 Cr: how much is used, how much is the buffer for the drawdown — first";
"long and short on the same capital — when a CE is in, no short trade enters — as a button"; "not the same quantity for every quant — the lots the best optimized way".
- **Order of the report:** Your capital (`#pm-capital`) → Profit and drawdown (`#pm-pnl`: `charts.EquityChart` + `DrawdownChart` with cycles) → Numbers
  (`#pm-stats`: `results.Metrics` + 6 portfolio tiles) → Each quant (`#pm-quants`, tick boxes, side, share, moves with the rest) → Correlation matrix (ticked
  only; `pearson` = numpy corrcoef) → Sizing (`#pm-sizing`) → Profit and loss by month (`MonthlyPnl`) → Transactions analytics → **Deeper checks** (everything
  before: verdict, Try sizes, optimizer, stress, rules, growth, quants worth adding). The old hand-drawn P&L / underwater chart is gone.
- **Data:** each quant's trades from its own finished run (`useQuantTrades`), on the analysis's common days, illiquid out (`buildBook`); trades at size n ×
  n (`scaledTrades`) → `stats.summarize` → the quant page's charts and cards. The day × quant profit (`book.P`) replaces `matrix.pnl` (`withPnl`); checked:
  as built the metric card's max drawdown = the analysis's (₹17,936.25 on the owner's 6-Dec portfolio).
- **Your capital:** capital + maximum drawdown (typed here, saved with "Make these my sizes"), sizes Your sizes / Optimized ★ / As built (+ any sizing row).
  In trades = the premium at the busiest moment (+ a typical day); keep aside = max(worst fall in the history, the 1-in-N bad stretch of `riskOf`);
  free = capital − both. **Long and short share the capital** (`#pm-share`, off by default): one side at a time — a trade does not enter while a quant of the
  other side is in one (first come, first served, minute keys day × 1440 + minute; side from the legs: CE bought / PE sold / future bought = long); the
  trades left out leave the P&L and are listed (`#pm-clash`); in trades = the most really open at the same minute (`useFnOf`). Off = every quant's premium of
  the day added up (the engine's `money`). Owner's 6-Dec portfolio: 4 long · 4 short, 1 clash in 4 years.
- **Optimized sizes** (`optSizes`, in the browser, ~0.1 s): greedy, units (a few at a time once a quant holds many) to the quant with the most profit per
  added portfolio drawdown (+ 5 % of its own as a floor), within: history drawdown ≤ limit; each quant's own worst fall ≤ max(35 %, 1.5 ÷ quants) of it;
  in trades + drawdown ≤ capital; (switch `#pm-fillcap`, on) ≤ what the market can fill on a typical trade (`capacity_med`; the 9-of-10 `capacity` reads 0
  for most quants because of minutes without a trade in the data); losing quants get 0; then all scaled down until `riskOf`'s bad stretch also fits.
  Owner's 6-Dec portfolio, ₹1 Cr / ₹20 L: market limit on 86 · 4 · 5 · 3 · 18 · 3 · 6 · 6 units (every quant at its market fill, ₹81 L free —
  `#pm-bound` says so); off 305 · 271 · 47 · 135 · 60 · 18 · 38 · 5 (₹88 L in trades, ₹9.7 L buffer).
- **Sizing table:** as built, your sizes, the optimized mix × 0.25 … 3: profit, a year, return, max drawdown, bad stretch, in trades, within limits, market fill.
- Test: scratchpad `pm71_ui.py` (a test user with copies of the 8 quants and runs, a fresh analysis, 24 checks incl. phone 400 px via CDP emulation —
  `set_window_size(400)` hits headless Chrome's ~500 px minimum).

## Lens Live, step 1 (2026-12-09): the instrument map — plan `~/.claude/plans/jazzy-chasing-wave.md`
`backend/app/live/instruments.py`, table `live_instruments` (+ `live_instrument_runs`), built by the worker from 08:30 IST on weekdays
(`worker.live_map_due`, retry after 10 min) or `python -m app.live.instruments`. Fyers' public list is the base; Shoonya (`api.shoonya.com/
{NFO,BFO}_symbols.txt.zip`) and Flattrade (`flattrade.s3…/scripmaster/{Nfo,Bfo}_Index_Derivatives.csv`) join on the exchange token; a contract is
tradable (`ok`) only if expiry, strike, CE/PE and lot agree everywhere. 2026-12-09: 15,318 contracts, 0 blocked. Test: scratchpad `live_map_unit.py`.
**Brokers page (2026-12-09):** `/brokers` (`frontend/src/brokers.jsx`), `/api/brokers` (+ `/{id}` edit / delete), table `live_accounts` (per user),
`live/accounts.py` FORMS = each broker's fields (Flattrade, Shoonya — order brokers only; Dhan moved to the admin, see below). Secrets AES-GCM sealed (salt `lens-live-accounts`, field name as AAD), never
returned (only "saved"); `accounts.secrets(row)` is the engine's read. `LENS_PUBLIC_IP` shows the IP to register. Test: scratchpad `bk_ui.py` (17).

## Dhan in the admin (2026-12-09) — and the plan for one data set
Owner: "if Fyers is in the admin, keep Dhan there as well … only the admin can load the data … the data must be one set, not two — Dhan only
fetches what is left … plan the rate limits dedicatedly for Dhan".
- **Built:** Dhan left the Lens Brokers page (`accounts.FORMS` = Flattrade, Shoonya; old `dhan` rows are never shown). `app/dhan.py`: table
  `dhan_settings` (id 1, client_id, `sealed` {access_token, api_key, api_secret} AES-GCM salt `lens-dhan`, field name as AAD), `check` = GET
  `/v2/profile` (token validity, `dataPlan`, `dataValidity`, the token's client) — `DHAN_API_BASE` for tests. Routes `/internal/admin/dhan`
  (+ `/settings`, `/check`, `/remove`) ← Hyperplane `/api/admin/lens/dhan[/{settings|check|remove}]` (admin_user). Hyperplane ⚙ Admin → Lens
  admin → **Dhan** tab (`fyerslab.jsx DhanAdmin`, ids `#dh-*`). Tests (scratchpad): `dhan_unit.py` (20, a stand-in Dhan inside lens-api),
  `dhan_ui.py` (20, browser; Check is never pressed — no real Dhan call).
- **Dhan facts (docs export 2026-11-25):** Data API ₹499 / month (Pro ₹999). Intraday `POST /v2/charts/intraday` (securityId, exchangeSegment
  NSE_EQ / NSE_FNO / BSE_EQ / BSE_FNO / MCX_COMM / IDX_I, instrument, interval 1 / 5 / 15 / 25 / 60, oi, from / to dates) — 90 days a request,
  the last 5 years, arrays open / high / low / close / volume / timestamp (epoch s) / open_interest. Expired options `POST
  /v2/charts/rollingoption` — NSE_FNO / BSE_FNO only (no MCX), OPTIDX / OPTSTK, expiryFlag WEEK / MONTH, expiryCode 1 near · 2 next · 3 far,
  strike ATM … ATM±10 (index, near expiry) / ±3 (others), CALL / PUT, one day a call, 5 years, returns per minute the real `strike`, iv, oi,
  spot. Expired contracts are addressed by underlying + expiry code + ATM offset (no security ID): the expiry DATE is ours (Fyers' list).
  Limits: Data APIs 5 a second, 1,00,000 a day (no minute limit given); option chain 1 per 3 s. US stocks: only "Global Stocks" (US
  orders + a live price WebSocket, segment INX_EQ) — no US candle history in the docs; which plan covers it is not stated.
- **Plan (to build):** one data set — Dhan writes into the SAME Parquet files / manifest (column `source` fyers | dhan), only where Fyers has
  nothing (a piece `no_data` after its recheck, or an instrument Fyers lacks); Fyers always wins if it later has the day. First an overlap
  gate (days both have: every minute's OHLC / volume / OI / timestamps compared, shown in the Dhan tab) — no fill until it passes. Its own
  limiter (80 %: 4 a second, 80,000 a day, sliding windows) and call log `dhan_calls`; a token refusal stops the job until a new token,
  "not subscribed" stops it, a rate error pauses 65 s (2 a day → until tomorrow), network drops retry. Known fills: NIFTY / BANKNIFTY options
  12 – 13 Sep 2023 and BANKNIFTY 28 Sep 2023 (±10 strikes only). Dhan cannot fill MCX contracts (no MCX in the expired-options call).
- **The running data job in detail (2026-12-09, owner: "nothing in detail — show what is pending and how much time"):** `Running` (fyerslab.jsx)
  shows while listing (step 1 of 2) Step · Scripts checked n of N (`progress.script_i / scripts / list_eta_min`, set by `plan_bulk` per
  script) · Waiting to download · Time left; while downloading the four tiles as before; always **What is waiting** (`#dc-wait`: per script
  and data set the requests left, failed, days, time at the usual speed). Status gives `waiting` and `rate` (`_dl_rate`: the middle of the
  busy download minutes of 30 days, ≤ the limiter, cached 10 min — the query reads the whole call log, ~4 s). The status took 7 – 17 s
  while a job ran (Hyperplane waits 8 s → "Lens is not running" / a page stuck on Loading): `lab.coverage` now reuses a summary under a
  minute old while pieces change, `_summaries60` keeps the blocks' summaries a minute, and lens-api warms both at start → ~0.6 s.
  Missing-data check (scratchpad `missing_inv.py`, `fut_gaps.py`, `refetch_probe.py`): Fyers still has nothing for 12 / 13 / 28 Sep 2023
  (index and stock F&O); IDEA futures 15 May 2024 came back at Fyers (piece re-queued); Muhurat evenings exist at Fyers (60 minutes) but are
  not loaded (owner to decide).
- **Machine & speed per machine (2026-12-10, owner: "the setting is not properly changed based on the laptop or server size"):** on the laptop
  the Server button built "server" numbers from the laptop's own share (16 cores, 32 lakh) and cut downloads to 1 — and the engine put Local
  back at its next start anyway. Now each machine has only its own preset: the laptop Local (`#fl-laptop`; Server locked, the API refuses
  `profile: server` off the server), the server Server (Local locked, as before). Local downloads at once 6 → 8 (`runner.LOCAL`,
  `PROFILES.local`; owner asked for 8 — Fyers' pace stays ≤ 250 a minute, the limiter's cap). Test: scratchpad `limits_ui.py`.

## Round 71 (2026-12-10): quant templates + the template agent (knowledge base) + the template maker in Rust — deployed 2026-12-10
Owner: "I was too concentrated on building the app, not on the strategy … the template for CE, PE and the bi-directions (→ Range selling,
straddle / strangle sell) … 6 – 10 indicators for entry, 3 – 4 exits with OR … high frequency / intraday / swing … different timeframes and
correlation (no repeating indicators · across timeframes · different from my quants) … add more similar indicators after the template …
a very intelligent template agent that learns from the best results — not random … the agent is a knowledge base updated by the
optimization, mutation, manual optimization and every quant, pooled for everyone … Default template or Trained agent template … in Rust".
Plan: `~/.claude/plans/jazzy-chasing-wave.md`.
- **Library** (`engine/tpl.py`): ~110 blocks a kind × style (idea × interval × level; entries above / below only; exits single-term, OR-ed),
  mirrored CE / PE, Range selling's own entries / exits; styles hf (1 / 3 – 5 / 15 min, 18 months, 3 unseen) · intraday (3 / 5 – 15 / 60,
  36 months, 6 unseen) · swing (15 / 60 + day / week levels, positional 1 day before expiry, 48 months, 6 unseen); legs the owner's way
  (premium = the style's expiry's median ATM premium at ~30 min after the open, ₹10 / ₹5 steps; SL 10 / 18 / 30 %, trail 15·8 / 40·24 /
  50·30; range: straddle ATM / strangle OTM 2 sold, SL 20 – 35 %). `canon_term` / `atom` / `decompose` (any quant → learning atoms).
- **Rust** (`core/src/tpl.rs`, core VERSION 16): lc_tpl_base / stats (forward move after a block's "episodes" — first true minute after a
  cooldown), overlap (popcount), eps, setstats, compose (beam: 6 – 10 blocks, one per group, containment ≤ 0.85, trigger + trend + regime /
  level roles, episode band, fold consistency² on 4 folds, + w_prior × prior, avoid-days share), exits (every 3 – 4 set, ≥ 2 roles, judged
  inside the entries' trades vs holding), exit_eval. `tplmake.py` holds the exact Python reference (*_py); gate `tpl_cmp.py` (scratchpad
  tpl/): every value equal, 1 and 8 threads, 4 kinds × styles — ALL SAME.
- **make** (`tplmake.make`): Profile (library + the quant's own conditions as "user" blocks) on train (first 75 % of the ranked days, 4 folds)
  · val (last 25 %) · unseen (the style's last months, never chosen on); block score = its edge averaged over 6 windows of the train days
  (persistence measured: rank correlation +0.14 window to window, top quarter beats bottom quarter on every instrument) → compose (w_prior 4)
  → 30 entry sets × 2 exit sets → ordinary backtests (the engine, shared `_Cache`) → pick = min(Sharpe train, Sharpe val) (round 68: Sharpe
  predicts unseen days; Kelly does not) → 6 shown with train / val / ranked / unseen numbers. 4 – 30 s.
- **Suggestions** (`tplmake.suggest`): each library block measured WITH the quant's own entry (setstats) / exits (exit_eval); time-of-day
  terms ignored for "repeats a condition"; never one already there.
- **Knowledge base** (`engine/kb.py`, tables `tpl_kb` (ctx = kind|style|group, side, atom, tries, gain, wins, levels) and `tpl_kb_log` —
  pooled, no user / quant columns): half-life 120 days, shrunk to the library prior (K 5); hooks in runner (never failing a run):
  every finished backtest (W 0.2 × its quality), each made template's UNSEEN result (0.5), every optimization's pick vs the quant
  (`learn_diff`: added +, removed −, re-levelled; improved = unseen profit change + beats); `KB.block_score` = the Trained agent's prior;
  the genetic mutation reads it too (`gmplan._kb_boost`: genes with positive evidence tried first; `kb.CURRENT` set per job, LENS_GM_KB=0 off).
- **API**: `GET /api/tpl/options?index`, `POST /api/tpl/make {index, kind, style, source}` (avoid days = the person's own quants' trade days on
  that instrument), `POST /api/tpl/suggest {strategy, side}`, `GET /api/tpl/{rid}`; bt_runs kind `tpl` (runner `tpl_job`).
- **Screens**: builder (new quant) "Start from a template" card (`tpl.jsx TemplateCard`: What · Style · Template, Make, the 6 with chosen
  vs unseen numbers, why each condition, Use this); "+ Add similar indicators" beside "+ Add condition" (Entry `#b-sg-entry`, Exit
  `#b-sg-exit` → `SuggestPop`, `addBlock` merges items by content).
- **Measured honestly** (`tpl_quality.py`: made #1 vs 8 random templates from the same library, same legs, unseen months only, 15 cases):
  first version beat the random median 13 / 30 (two windows); now 17 / 30 on profit and 17 / 30 on Sharpe (window ending now 12 / 15,
  ending 2026-06-09 5 / 15 — a bad stretch for CE buys whatever the conditions). A modest edge, close to noise: the agent's value has to grow
  with evidence. Tests also: `kb_unit.py` (learning, levels, decay, pooled, hooks, suggestions valid, rolled back) — ALL PASSED.
- **Deployed 2026-12-10** (owner: "need to deploy"; the blocks rebuild job 1004 re-queued). The first lens-api start crashed (`Query` not
  imported in main.py → 502 on every /api call, "can't see anything"): fixed, and every new module import-checked + pyflakes before a deploy.
  Live browser test `tpl_ui.py` (scratchpad tpl/) ALL PASSED: card, 6 templates in 7 s, Use this, Entry / Exit suggestions added, phone,
  Run backtest done, the agent learned. Still to do: the admin's "Template agent" panel; a "Find the best template" button (= Genetic
  mutation on the template, already KB-seeded).
- **2026-12-10, later** (owner: "why is Start from a template at the top — keep it below, toggle Manual / Template first … from / to presets
  last 1 – 5 yr or the whole data, updated by the indicator calculation"): the card is below the name / instrument / dates card, titled
  "How to build" with `#b-start` Manual (default) / From a template (the options only then). Period presets `#b-period` 1 – 5 yr · All data
  (`withPeriod`: the last N years to the newest stored day, never before `span`'s first allowed day — warm-up and option data included);
  a chosen period is re-applied on every indicator / case / instrument change (`set`), a typed date or a used template = custom; a new
  quant starts at 1 yr. `tpl_ui.py` extended (order, switch, presets, All data follows the template's warm-up 2019-10-04 → 2019-12-04).
- 2026-12-10 (owner: "don't mention the indicators near the dates … move the start by itself and show a short notice at the bottom"): the
  warm-up wording is gone from the period line, the data line (`#b-span`) and the Trading section (`#b-warm` removed); the "start date
  moved" pop-up became a bottom notice (`#b-moved`, `.b-toast`, ~2.4 s, above the action bar): "Start date moved from A to B — RSI 14
  (1-hour candles) needs N trading days of calculation first" / "— less calculation history is needed now" / "— to stay inside the stored
  data". Also after "+ Add similar indicators". Not shown for a period click or a typed date. Test: scratchpad `tpl/toast_ui.py`.

## Upstox in the admin (2026-12-10)
Owner: "instead of Dhan, any free way?" → researched (ICICI Breeze and Upstox Plus give expired option minutes with an account; NSE / BSE
bhavcopy is daily only; Angel One has no expired F&O; Kite needs ₹500); "I have the Upstox account already, how to connect".
- `app/upstox.py`: `upstox_settings` (id 1: api_key, redirect_uri, sealed {api_secret, access_token} — AES-GCM, HKDF salt `lens-upstox`),
  `upstox_oauth` (state, 10 min, single use — committed before the code exchange). Default Redirect URL `https://127.0.0.1/upstox` (the page
  need not load; the admin pastes the address with `code=` + `state=`). `check` = `/v2/user/profile` + `/v2/expired-instruments/expiries` for
  NIFTY / BANKNIFTY / SENSEX (count, first, last; UDAPI1149 / 401 → "needs Upstox Plus"). Nothing loads data from Upstox yet.
- Routes `/internal/admin/upstox` (+ settings · login · code · check · remove) ← Hyperplane `/api/admin/lens/upstox/*` (`LENS_UPSTOX_POST`).
- Hyperplane `fyerslab.jsx` `UpstoxAdmin` (ids `#up-*`), tab `["upstox", "Upstox"]` in `lens.jsx`.
- Tests: scratchpad `upstox_ui.py` (browser; the only console error is Upstox's own favicon in its sign-in tab) + an in-container API test
  (10 checks, a fake code → Upstox's 401 UDAPI100069).

## Two data vendors, Phase A (2026-12-10): Dhan fills what Fyers lacks — plan `~/.claude/plans/jazzy-chasing-wave.md`
Owner: "Dhan only fills the gaps … two vendor engines, the same, no dependency on each other — Dhan the backup". Facts (docs.dhanhq.co, 10 Dec):
expired options `rollingoption` ATM ±10 (index, near expiry; ±3 otherwise — NOT ±20), one day a call, 5 years, per minute the real strike + iv +
oi + spot; no expired futures; Data APIs 5/s, 1,00,000/day; Dhan's security id = the exchange token (NIFTY 15 Dec 25650 PE = 52794, as Angel /
NSE); index ids NIFTY 13, BANKNIFTY 25, FINNIFTY 27, NIFTYNXT50 38, MIDCPNIFTY 442 (NSE_FNO), SENSEX 51, BANKEX 69 (BSE_FNO).
- `dhan.py` data engine: `Dhan(c, job_id).post` — own pace (`PER_SEC` 4, `PER_DAY` 80,000, sliding 1.05 s), call log `dhan_calls`, `_kind` maps
  answers (429 / 805 / DH-904 → 65 s pause, twice a day → `Wait` until tomorrow; 806 / DH-902 → `Stop` "not active"; 401 / 403 / 807 – 810 / DH-901
  → `Stop` "refused the token"; 811 – 814 / 400 → `Bad` = that request has no data; network → asked again, then `Offline`). `rolling(idx, day,
  flag, off, cp, code=1)`. `UNDERLYING`, `OFFSETS` 10. dhan_settings + `overlap`, `holes`, `holes_at`.
- `dhanfill.py`: `scan` (holes = full trading days — index minutes ≥ 300, so no Muhurat hour — inside an expiry window Fyers WAS asked for
  (manifest done / no_data, source fyers) whose file has no minute of that day; only the day's nearest weekly or nearest monthly expiry;
  last 5 years; flag MONTH for a monthly expiry) · `verify` (the gate: the day before the last expired near expiry that Fyers itself has
  (`_file_days(..., fyers_only)`), ATM ±3 CE / PE, minute by minute vs Fyers' rows: close within ₹0.051, volume, OI, timestamp shift 0 / ±60;
  pass = shift 0, ≥ 80 % of Dhan's minutes found, ≥ 98 % equal; kept 7 days) · `fill` (42 calls a hole, rows regrouped by the REAL strike,
  parts `{strike}{cp}_{day}_dhan.parquet` with `src` 1, manifest rows `source` 'dhan' symbol `DHAN:{idx}:{exp}:{strike}{cp}:{day}`, packed).
- `lab.pack_expiry` / `merge_into`: ORDER BY …, `COALESCE(src, 0)` → Fyers wins a minute both have. `fyers_manifest.source` (default fyers).
- Worker kinds `dhan_scan` / `dhan_check` / `dhan_fill` (in `NO_FYERS`; blocks rebuild after a fill). Routes `/internal/admin/dhan/job/{scan|verify
  |fill}` (one data job at a time; fill needs holes + a passed gate) ← Hyperplane `/api/admin/lens/dhan/{scan|verify|fill}`. Dhan tab card
  `#dh-fill` (1 Find the gaps `#dh-scan` · 2 Compare with Fyers `#dh-verify` · 3 Fill `#dh-go`, table `#dh-holes`, jobs `#dh-jobs`).
- First real scan (job 73): NIFTY 12 / 13 / 28 Sep 2023 + 2 – 8 Dec 2026 (the 8 Dec expiry Fyers has not archived yet), BANKNIFTY 12 / 13 / 28 Sep
  2023 + 28 Mar 2024 — 14 holes, 588 calls.
- Test: scratchpad `dhan_fill_unit.py` (16: a stand-in Dhan with a walking ATM, a throwaway schema `dhan_t`, /tmp market — scan, gate, a
  shifted clock refused, stitching = expected per strike, Fyers wins, 806 / token refusals, 805 pause, call log).

## Two data vendors, Phase B + C (2026-12-10)
**B · the daily sign-in by itself** (owner: "both automatic … an option to turn it to manual — sometimes I take a break and don't pay"):
`fyers_settings` / `dhan_settings` `mode` auto · manual · paused (Manual and Paused never call). Worker `logins_due` every loop.
- Fyers: `finish_login` keeps the 15-day `refresh_token` (sealed `refresh_enc`, `refresh_at`); the admin saves the PIN once (`pin_enc`, sealed,
  FyersSettingsIn `pin` / `clear_pin`, never returned — status gives `pin_set`). `fy.auto_refresh`: no working token → POST
  `/api/v3/validate-refresh-token` {grant_type refresh_token, appIdHash, refresh_token, pin} → today's token; failure noted (`auto_note`), retried
  after 15 min; `refresh_left` ≤ 0 → "click Connect once". Card `FyersAuto` (`#fl-auto`, `#fl-mode`, `#fl-pin`).
- Dhan: `token_exp` read from the token (JWT exp) on save; `dh.auto_renew`: under `RENEW_BEFORE_H` 3 h left → GET `/v2/RenewToken` (headers
  access-token + dhanClientId) → `accessToken` sealed, `token_exp`, `renew_note`; an ended token can't be renewed (paste a new one). Card
  `DhanAuto` (`#dh-auto`, `#dh-mode`). A mode-only POST to `/internal/admin/dhan/settings` changes only the mode.
- Test: scratchpad `login_auto_unit.py` (22, stand-ins, throwaway schema `login_t`).
**C · multi-tenant:** `engine/pm.py run(..., user_id=)` reads only the owner's backtests (runner passes `r["user_id"]`; active after the next
engine restart); `bt_action` resume checks ownership before reading `opt_checkpoints`. Test: scratchpad `tenant_test.py` (45: user B calls every
`/api` route with user A's ids and every list — all refused / nothing of A; A's rows byte-identical after; cross links — a quant in A's folder,
B's quant moved there, a portfolio of A's quants — refused). Run inside lens-api; removes its two users. Browser: `vendors_ui.py` (12).
- **First real fill (2026-12-10):** the gate measured Dhan vs Fyers on 30 Nov (NIFTY) / 20 Nov 2026 (BANKNIFTY): minutes and volume / OI the same,
  closes exactly equal only 52 / 66 % (each vendor builds its own candles: ₹0.05 – 0.35 on a ₹130 option), within 0.5 % 91 %, within 1 % 98.7 /
  98.4 %. Owner: "just fill the gaps" → `NEAR` = 1 % on ≥ `PASS_PCT` 95 % of minutes (`near_pct`). Job 81 filled all 14 holes: 719 contracts, 2,20,372
  minutes, 760 calls; the scan after it finds none. The Dhan / Fyers / Upstox tabs now share one pattern: `VendorStrip` (Connection · Sign-in ends
  · Plan · Requests today, ids `#fl-strip` / `#dh-strip` / `#up-strip`), `VendorTabs` (Connection · Usage & limits · Fill the gaps; Fyers keeps its
  extras), Dhan usage tiles from `dhan_calls` (`_dhan_view` `usage`), Upstox `mode` (Automatic not offered — its sign-in needs the browser).
  Browser test `vendor_same_ui.py` (17). The lens-worker uses the lens-api image: rebuild `lens-api` together with it.

## Missing futures from Fyers' continuous series (2026-12-10) — `app/futfill.py`
Owner: "most of my quants use the futures for the entry … check the continuous futures". Fyers `/data/history` with `cont_flag` 1 on TODAY's
futures contract (`lab.live_contracts`) returns past days stitched from the old contracts = the near-month contract until its expiry (Sep / Oct
2023: equal to the stored contracts; a few minutes differ ≤ 5.5 pts on a 20,000 NIFTY future — Fyers' two services record them slightly
differently; the next month's contract is ~0.5 % away). Dhan cannot give expired futures (their ids are deleted), Upstox starts Oct 2024.
- `scan`: per script with futures (not MCX / spot): NIFTY's full days inside a futures contract's asked window (manifest fut done / no_data,
  source fyers) whose near contract file lacks the day → `fyers_settings.fut_holes` (+ `fut_holes_at`). Days before a stock entered F&O look
  like gaps (Fyers was asked) — the fill writes nothing there (the continuous series has no minutes).
- `fill` (job `fut_fill`, needs Fyers + consent; `force` = also stretches with no stored day around): holes grouped ≤ 80 days, one request
  ± 7 days; the check = the near contract's stored neighbour days: ≥ 98 % of closes within `NEAR` 0.05 %, ≥ 300 minutes; the expiry day: the
  continuous open must be nearer the expiring contract's last close than the next one's; written via `lab.merge_into` with `src` 2 (a stored
  minute wins); manifest rows `source` 'fyers_cont' symbol `FYC:{idx}:{exp}:{day}`; result in `fyers_settings.fut_result`.
- Job `gap_scan` = `dhanfill.scan` + `futfill.scan` (the Data console's **Check the gaps** `#dc-gaps`, line `#dc-gapline`). Fyers sub-tab **Fill the
  gaps** (`FyersFill`, `#fl-fill`, `#fl-gscan`, `#fl-gfill`, warning `#fl-gwarn` + `#fl-gforce`). JobIn kinds `gap_scan` / `fut_fill`, `force`.
- First run (job 87): NIFTY 12 / 13 / 28 Sep 2023 filled (the check 100 %), BANKNIFTY the same 3 (its whole Apr 2024 contract — 28 Mar → 24 Apr 2024
  — has no stored day around: left for the admin's tick), SENSEX 4 filled, 44 left (its first BSE months differ more: 74 – 97.6 %).
- Dhan tab: refreshes itself every 15 s (3 s while a Dhan job runs); Fill is pressable once compared — a check that did not pass shows "⚠ differs
  by paise" and the fill asks first (`#dh-warn`, `force`). Tests: scratchpad `gaps_ui.py` (8), `warn_ui.py` (10, a faked answer in the browser).

## Lens Live, Phase 1 (2026-12-10): the two-vendor live feed — plan `~/.claude/plans/jazzy-chasing-wave.md`
Owner: "the value of Fyers and Dhan simultaneously … two data sources is most trustable … 1 is fine, 2 is good … any broker later … Rust
for every calculation, Python only where it is the only way". Facts: Dhan live feed `wss://api-feed.dhan.co?version=2&token&clientId&authType=2`,
JSON subscribe (RequestCode 21 Full, ≤ 100 per message, 5 sockets × 5,000), binary little-endian packets (layouts in `core/src/live.rs`);
Fyers via the official SDK `fyers-apiv3==3.3.0` (requirements.txt; protocol unpublished), SymbolUpdate (no OI on this socket).
- **Rust (core VERSION 17, `live.rs`):** `lc_dhan_decode` (codes 2 / 4 / 5 / 6 / 8 / 50, index 1 read as a ticker); the bar builder `lc_bars_*`
  (sources 0 Fyers, 1 Dhan, 2 merged = the freshest exchange time; the running minute's OHLC, volume from the day's cumulative, OI;
  `close(minute)` each :00; `drain`; `current` for the :59 decision; `last`; `stats` = ticks, trades, delay histogram p50 / p99 in 100 ms
  steps, instruments silent ≥ 3 s while the other ticked). Python reference `app/live/barsref.py`. Test: scratchpad `live_bars_unit.py` (11:
  300 Dhan packets of every type packed from the docs' tables = decode = reference; 6 random two-vendor streams with late ticks — every
  finished bar, current, last and count = the reference; the merged stream's freshest-tick rule). Core wrappers `core.dhan_decode`, `LiveBars`.
- **Service `lens-live`** (compose; image lens-api, `python -m app.live.service`, internal :8010, 768 MB / 1 CPU, cpu_shares 256,
  data in `./data/live`): `universe.build` (indices + near futures + NIFTY / BANKNIFTY / SENSEX options of the 2 nearest expiries ATM ±20
  from the last close + every MCX near future; Dhan id = the exchange token, IDX_I ids `INDEX_DHAN`) → `hub.Hub` (feeds queue tuples; every
  100 ms → Rust; each :00 the minute is closed; bars written to `data/live/{day}/bars_*.parquet` every 5 min; `live_feed_stats` each minute)
  ← `feeds/dhan_feed.py` (websockets, Full mode, reconnect with backoff; code-50 805–810 waits 5 min; Dhan prices rounded to paise — they
  come as float32) and `feeds/fyers_feed.py` (SDK thread, chunks of 100, restarts when the token changes). Each feed runs alone if the
  other is off / Paused. Restarts itself after 08:55 IST each day for today's instruments.
- **Access:** `lens_users.live_on` (admin switch: Hyperplane Lens admin → People "Live"); lens-api `/api/live/snapshot`, `/api/live/health`
  (403 without Live), `/internal/admin/live/health` ← Hyperplane `/api/admin/lens/live/health`; `/api/me` gives `live_on`. The owner (user 38)
  has Live on.
- **Screens:** Lens side nav **Live** (`live.jsx` `LiveData`: both feeds' state, filters All / Indices / Futures / Options / MCX + search,
  table Fyers · Dhan · difference · ages · this minute (merged) · volume · OI, refresh 1 s). Hyperplane Lens admin **Live feeds** tab
  (`LiveFeeds`: the strip, per-vendor now, reliability by day with a plain verdict).
- **First live run (10 Dec, 23:40, MCX):** both connected, 533 instruments; Fyers and Dhan prices identical to the paisa on every MCX future
  (GOLD 1,28,347 · CRUDEOIL 7,620 …); Dhan's MCX security id = the exchange token (confirmed). Browser test `live_ui.py` (14: the admin tab,
  the People switch, the Live page, the MCX filter, phone width, a person without Live: no nav item, API 403).
- Still to do in Phase 1: an index-hours session (spots, futures, options); the next morning's check of the live bars vs Fyers' history; raw
  ticks are not stored yet (bars + stats only).

## Lens Live, Phase 2 (2026-12-11): the instrument map v2 + the full live universe
- `live/instruments.py` v2: every future and option of NFO (indices + F&O stocks), BFO and MCX; providers Fyers (base) · Shoonya · Flattrade ·
  **Dhan** (its detailed master `api-scrip-master-detailed.csv`, streamed — as dicts it took > 1 GB; segments NSE/D, BSE/D, MCX/M; its
  `SM_FREEZE_QTY` → column `freeze_qty`); Flattrade files Nfo_Index / Nfo_Equity / Bfo_Index / Bfo_Equity_Derivatives + Commodity.csv; Shoonya
  `{NFO,BFO,MCX}_symbols.txt.zip` (MCX has an extra GNGD column — read by name). MCX lots: Fyers and Dhan count 1 a lot, Noren the contract's
  units (SILVER 30) → `noren_lot`, not compared. `freeze` is a reserved word in Postgres → `freeze_qty`. Build: 70 s, 278 MB peak.
  First build (for 10 Dec): NFO 87,446 contracts all ok; BFO 9,157 ok / 256 blocked (Flattrade's strike differs, e.g. 198 vs 197.5); MCX 17,075 ok
  / 734 blocked (MCX index options not at Shoonya). (Scratchpad `live_map_unit.py` used v1's file names — update before rerunning.)
- `live/universe.py`: + every F&O stock's price (NSE_EQ; Dhan id = the NSE token from Fyers' NSE_CM list), near future and near-expiry options
  ATM ±3; GOLD / GOLDM / SILVER / SILVERM / CRUDEOIL / CRUDEOILM options ATM ±5; index futures only from the index list; cut at `CAP` 4,900
  (Fyers Prime 5,000). Now 4,154 instruments (INDEX 6 · FUT 7 · OPT 492 · MCX 29 · MOPT 132 · STOCK 218 · SFUT 218 · SOPT 3,052); both feeds
  subscribed all of them. Live page filters for every kind (API `kind` pattern extended).

## Lens Live, Phase 3 (2026-12-11): the decision engine = the backtest
- `live/engine.py`: the live engine runs the backtest's own `sim.Run` (Rust kernel) on the day so far — `masked(mk, di, t)` = the day known up
  to minute t (spot, futures, every option chain NaN after t) — and acts only on the decisions due now (`events(trades, upto=t + 1)`: entries /
  exits per leg with minute, contract, side, qty, price, reason). Nothing is re-implemented. `day_market` = `Market(idx, day, day, warm, HISTORY
  40)`. `replay(strategy, day)` / `gate(...)`: every decision of the masked minute-by-minute replay = the full-day backtest's, and known on
  the close of the minute before it falls due (`n_late`). Pair quants (another script) and positional quants are skipped for now.
- Tests (scratchpad): `live_replay.py` (Q185 copy-38 and Q216 NF CE BUY copy-42: 2 days each — identical, 0 late, 33 ms a masked run);
  `live_anchor.py` (a 40-day-history day run = the owner's long stored backtest: 10 of 10 days identical for both quants).

## Lens Live, Phase 4 (2026-12-11): Paper deployments end to end
- **Hub keeps today** (`hub.py`): `day_bars` per market (NSE 375 / MCX 895 minutes, o h l c vol oi), `keep_day` under the lock, `today(insts, t)` = the
  day so far + the running bar (its close = the last price, the ":59" rule) with `blocks.ffill`'s own rules. `core.LiveBars.drain` returns a COPY
  (a slice kept the 16 MB scratch buffer alive per minute: +15 MB a minute, the OOM that looked like an engine leak).
- **`live/paper.py`**: `Deployment` = stored history (blocks, `engine.HISTORY` 40 + warm-up) + today from the hub as one Market (today = the only
  traded day); `step(t, hold, stop)` runs the backtest's own `sim.Run` each minute → the decisions due at t + 1 (`engine.events`, keyed by `ekey`
  = without qty), the checklist (`run.term` per Entry / Exit term at the minute), today's trades with each open leg's last price and open P&L,
  realized / mtm / pnl. `hold` = paused at that minute: trades entered later are hidden (exact: one trade at a time). `stop` squares off at the
  last price ("stopped by you"). `save()` writes state + `live_events`; `run()` (lens-live, every :59) steps running / paused / stopping Paper
  deployments one after another, rebuilds one when its row changes or the day changes, reloads `seen` from today's events (no duplicate log).
  **Guard:** a trading day in `fyers_spot_daily` after the last stored block day and before today → no trading ("10 Dec is not in the stored
  backtest data yet …"), shown at once, re-checked every 5 minutes. Pair and positional quants: refused ("not in Paper yet").
- **Universe:** NIFTY / BANKNIFTY / SENSEX options = the 2 nearest expiries + this and next month's (4,482 instruments).
- **Tables** (paper.SCHEMA via `db.init_db`): `live_deployments` (status running / paused / stopping / stopped / error, `hold_day` / `hold_minute`,
  settings, state jsonb; one active deployment per quant — partial unique index) · `live_events`.
- **API** (`main.py`, `live_on` + own rows): `GET/POST /api/live/deployments`, `GET /api/live/deployments/{id}` (+ strategy, checklist, trades,
  300 events), `POST …/{id}` {pause | resume | stop | delete}. Settings checked by `paper.clean_settings` (`SETTINGS`: product, entry / exit
  buffers, cancel-after, retries, SL-L buffer, SL/TP at the broker or Lens watches, signal / traded basis, buy legs first, square off on a failed
  entry, day max loss). Mode `live` → 422 "comes in the next step" until Phase 5. ≤ 20 active a person.
- **Screens** (`frontend/src/deploy.jsx`): result page **Deploy** (Live access, a finished run) → centred pop-up (Paper / the person's order
  accounts, lot multiplier, order settings with (i)); side nav Live = **Deployments** | **Market data** (`/live`, `/live/data`); run page
  `/live/:id`: tiles, Pause (no new trades today, the open one managed; Resume → new trades from the next trading day) / Resume / Stop (closes
  what is open) / Delete pop-ups, **Conditions now** (each term in words, green ✓ / red ✗, AND / OR inline; > 8 terms full width in columns),
  open positions, today's trades, the log.
- lens-live now mounts `data/blocks` / `data/market` / `lens_fast` read-only (compose).
- Tests (scratchpad): `live_paper_replay.py` (a stored day played as ticks through the hub, the deployment stepping each minute: Q185 3 days,
  Q216 2 days — decisions identical to the full-day backtest, 0 late, memory flat ~140 MB) · `deploy_api_test.py` (36: access, refusals, another
  person, actions, lens-live finishing a Stop; `clean`) · `deploy_fill.py` (a stored day into a deployment's "today") · `deploy_ui.py` (30: list,
  run page checklist = the step's values, pop-ups centred, phone width, Deploy pop-up, console).
- Still to come: Paper proven on a live session; pair / positional in Paper; Phase 5 (brokers, order manager).

## Lens Live, Phase 4b (2026-12-11): tick stops, primary / backup feed, market hours, 1000 deployments, pairs, positional
Owner (11 Dec, market open): "one broker for the data, the other just the backup … entry, exit and adjustment on the 1-minute candle; TP, TSL
and SL live, tick based … the live board with the data and indicator values … stop checking outside NSE / MCX hours … peak optimization in
Rust, light — the free server must carry even 1000 strategies … positional entries, futures rolling at expiry, BTST … all tested".
- **Feeds** (`live.rs`, core VERSION 19): the merged stream = the PRIMARY vendor (`lens_limits.live_primary`, default fyers; Hyperplane Lens
  admin → Live feeds → "Prices from", `POST /api/admin/lens/live/primary` → `/internal/admin/live/primary`, lens-live reads it each minute);
  the backup's tick is taken for an instrument only after the primary was silent on it for 3 s (`lc_bars_set` 0 primary / 1 failover ms).
  Volume never subtracts one vendor's cumulative count from the other's (`vadd`, the new vendor goes on from its own last count). The
  session's first minute counts the day's volume from 0 (`lc_bars_first`; before, the 09:15 bar had ~no volume and a futures VWAP read
  NaN on its first candle — copy-38 missed its 09:15 entries). A feed with ticks flowing shows "connected" (the SDK's callback can come late).
- **Hours** (`live/hours.py`): feeds connect 08:55 – the last session's end + 5 min (NSE 15:30, MCX 23:55), Mon – Fri; deployments step only
  in their market's session; a deployment whose index had no tick for 2 minutes takes no decision ("No live prices for 2 minutes").
- **The :59 freeze** (`hub.snap59`, `hub.dec`): each minute's bar as it was at :59 is the decision bar for ever (written as src
  `decision`); a minute never frozen takes its finished bar. Bars are written every minute and `hub.reload(day)` brings the day back after
  a restart. Universe lists are retried 3× and kept on disk (`data/live/lists/`); the instrument map retries after 2 min (and commits —
  it was rebuilt every 36 s and thrown away inside the worker's transaction).
- **Tick stops**: the Rust watcher inside the bar builder (`lc_watch_put / drain / state`, groups = deployments, legs: dir, entry, SL, TP,
  trail X / Y, book P1 / P2, sl0, best, trails, tick) checks every merged tick: the trail moves on the price (sim.Run.trail's arithmetic,
  one count a minute), SL / TP compared in float32 as the backtest. Python reference `barsref.WLeg`. Events → `hub.wq` → `Deployment.absorb`
  → `live_events` kind `tick` + an immediate `paper_out`. The engine replays them: `Run(live={(trade no, leg place): [(minute, kind, price, sl,
  best, trails)]})` → `stops()` uses ONLY those events (`sim.tick_stops`, and in Rust `kern.rs tick_stops` via `lc_live_events`, per thread;
  `LENS_LIVE_RUST=0` = the Python manage). An event before a leg's entry minute counts in it. Each step: `watch_take` (legs off, events in) →
  the run → `arm` (the legs open after minute t, with the watcher's best) → `watch_put`.
- **Decisions**: identity without the price (`ekey`): an order made by the clock fills at the next minute's open, known a minute later →
  `paper_fix` (the log says so), never a second exit. Day max loss (setting) squares off and holds the day.
- **Pairs**: `Feed` per index (price line, two nearest futures, chains, monthly); `today_market(h, feed, …)`; the other script's history
  `Market(sc, h.days[0], last stored)` + today → `m._others`. A leg's instrument by its script and (futures) by its expiry.
- **Positional / BTST**: `Run.run(held0=…)`, `carry_out()` / `_restore()` (number 0, legs with their days, wait / re-entry state, mem, base);
  state keeps `carry` (end of the day) and `carry_in` (today's start, so a restart begins from it). Live `close_plan` counts the weekdays to
  the expiry (today is never "the end of the test"). Universe: each index's two nearest futures (`fut2_i`, `m.fut[1]`).
- **Scale** (`paper.HIST`, `MINUTE`): the stored history once per (script, warm-up, last stored day); per market and minute one today-market,
  one indicator cache, one run per identical strategy (+ its tick events + carry) and its checklist; after the minute `trim()` = gc.collect +
  malloc_trim (the runs' reference cycles waited for Python's rare full collection: +3 – 6 MB a minute). Measured (laptop, 1 core): 200
  copies of copy-38 0.04 s a minute; 100 deployments of 42 of the owner's quants 0.17 s a minute (they share most indicators); one copy-38 alone
  ~85 ms (46 indicators — the next speed step is incremental indicators in Rust); memory flat ~140 – 300 MB.
- **Live board** (`deploy.jsx`): each condition row shows the two values now (`checklist[].values`), the price strip (index, future, prices
  from, F / D dots, legs watched on ticks, contracts not streamed), open legs with the stop now / target / trailed n×, carried trades.
- **Tests** (scratchpad, all with the fresh core mounted): `live_bars_unit.py` (primary / backup, volume, 09:15), `live_watch_unit.py` (11 +
  30 random streams = the reference), `live_tick_replay.py` (a stored day as walking ticks through hub + watcher + Paper = the backtest;
  REASON / DAYS / DEBUG), `live_features.py` (11 feature quants × 3 days), `live_positional.py` (two days with the carry, BTST, futures across the
  Nov expiry), `live_scale.py` (K deployments, time + memory), `live_reload_unit.py` (a restart reloads the decision bars exactly; bar files are
  named uniquely — two writes in one second overwrote each other), `deploy_api_test.py` (+ pair / positional: NRML by itself, MIS refused),
  `deploy_fill.py` (Hub(day=), snap59), `deploy_ui.py` (+ the price strip, both values per condition, stop now; waits for a Stop to finish at
  the next :59). A minute that cannot step keeps the day's state and adds the reason (`save`: before, a feed drop or the missing-day guard
  wiped the run page). Gates (`gates72.sh`, core 19): engine 73 · adj 13 · pos 14 · re 11 · fill 8 pass; first_unit / qm_rules_unit's 09:15
  checks are out of date (signal_0915 became the default in a later round); BN 3N identical; copy-1 / copy-2 / copy-38 differ from round 71
  only by the 10 Dec gap fills (copy-38: 29 Sep 2023 now matched, 261 all equal). Known differences, by design: a stop / target gapped through at a minute's
  open fills live at the open (the backtest at the level); a held trade's later-day stop fills live at the crossing tick (the backtest at the
  minute's worst — Quantman's next-day rule).

## Lens Live, Phase 5 (2026-12-11): real orders — Shoonya / Flattrade, the order manager, Live deployments
Owner: "I need the order manager for all my live … SL, TSL and TP added to the broker the next second of the entry … I want to test placing
the order in Shoonya … the complete algo system … don't force Paper".
- **Broker interface** (`live/brokers/base.py`): Broker (login, place, modify, cancel, orders, positions, funds), Contract, OrderState, normalized
  statuses, errors Rejected / RateLimited / SessionExpired / Network, `round_tick`. A new broker = one adapter file.
- **Noren** (`live/brokers/noren.py`, Shoonya + Flattrade): form body `jData=<json>&jKey=<token>`, every answer HTTP 200 with stat Ok / Not_Ok;
  Shoonya's classic QuickAuth (sha256 password, the TOTP made by `totp()` — RFC 6238, appkey = sha256("uid|API key"), vendor code); PlaceOrder
  (LMT / SL-LMT only — algos may not send market orders; prd M / I; ret DAY; ordersource API; remarks = Lens's tag; `algo_id` only when saved —
  Shoonya says the field name is "being finalized"); ModifyOrder, CancelOrder, OrderBook, PositionBook, Limits. Shoonya's own documents
  disagree on the address (classic NorenWClientTP vs NorenWClientAPI) — `base` in the account's public data or LENS_NOREN_BASE picks one.
  Flattrade: Connect opens auth.flattrade.in with the API key; its Redirect URL `https://<Lens>/api/brokers/flattrade/callback` (server:
  https://lens.quantfriday.in/api/brokers/flattrade/callback) gets ?code=&client= → `exchange()` (authapi.flattrade.in/trade/apitoken,
  api_secret = sha256(key + code + secret)) → the day's token. Sessions sealed in live_accounts.sealed["session"] (`accounts.keep_session`).
- **Order manager** (`live/orders.py` Desk, one per account, shared by its deployments): one pacer (≤ 8 actions a second; cancels / exits
  first, then stop changes, then entries; Rate_Limited → wait; Session Expired → sign in again once (Shoonya TOTP) → retry; a lost answer to
  a NEW order is never re-sent — it is looked up by its tag); entries LMT at LTP ± buffer on the tick, cancel after N s, N retries every S s,
  partial fills kept; protection right after the fill: SL-LMT (trigger = the stop, limit = ∓ the SL-L buffer) + target LMT; the trail
  modifies the stop order (never back); one-cancels-other by Lens (`_protect_fill`); `exit` cancels the protection first, then exit LMTs
  until out (past the set retries it keeps going and says so); `ensure_out` chases a stop-limit that jumped over its limit; freeze slicing;
  `reconcile` (positions vs Lens).
- **Live deployments** (`live/execute.py` Exec + paper.run): the engine decides as in Paper; decisions → orders (buy legs first; a leg that
  does not fill → the trade is not taken, filled legs squared off, no new trades today); the watcher is armed with the TRADED levels (as the
  broker's orders), its trail moves → modify, its stop / target touch → at the broker: ensure_out, "Lens watches": exit orders; the broker's
  stop / target fill → the engine's tick events (the replay closes the leg there). Every 15 s each account's positions vs Lens's (only the
  symbols Lens trades) → an alert. Orders and statuses → `live_orders` (kinds placed / order / cancel / modify / entry / exit / fill / alert /
  test / connect).
- **API / screens**: POST /api/brokers/{id}/connect (Shoonya: signs in + reads the funds; Flattrade: returns its sign-in URL), GET
  /api/brokers/flattrade/callback, POST /api/brokers/{id}/test-order (a REAL 1-lot buy of a cheap NIFTY option at half its price — it cannot
  fill — read back and cancelled; every step returned), GET /api/brokers/{id}/orders. Deploy: Live allowed on a signed-in order account
  ("Deploy with real orders"). Run page: "Orders at the broker" and alerts.
- **Deploy defaults** (owner): NRML · entry buffer 1 % · cancel after 120 s · 3 retries every 3 s · exit buffer 2 % · 5 retries every 3 s ·
  SL-L buffer 0 % · at the broker · traded price · buy legs first · square off on a failed entry.
- **Tests** (scratchpad): `orders_unit.py` (17, the simulated exchange: fills, cancel-retry, partial, refused, rate / session / lost answer,
  stop + target at the broker 0 ms after the fill, trail modify, OCO, exits past the retries, 8 a second with exits first, freeze slicing,
  a jumped stop chased out, reconcile), `noren_unit.py` (16, a stand-in Noren server: the wire format, TOTP = RFC 6238's values, QuickAuth,
  Algo ID, statuses, errors, the Desk through the wire), `live_exec_unit.py` (stored days through hub + engine + Exec + Desk on the simulated
  exchange: every leg filled, stops at the broker, trail modifies, broker stop fills = the backtest's, flat at the end; "Lens watches" too).
- **Not proven yet**: a real Shoonya order — orders only from the IP registered with the broker (the server's): Brokers → Connect + Test
  order there first, then one lot live.

## Before production (2026-12-11, Phase A of the move) — `lens/deploy/MOVE.md` is the owner's step-by-step
Owner: "a server restart must bring every live quant back … only 1–2 people, no sign-in page … ultra security … research must never affect
live … Lens its own docker … a smooth go-live". Server facts: Oracle Always Free = 2 OCPU / 12 GB (the owner's), disk grown to 96 GB.
- **Live restart recovery** (`execute.Exec.recover` / `settle`): a Live deployment rebuilt (restart, pause, a new day's object) reads the
  broker's order book, takes its own tagged orders (`dep:tno:k:role`), rebuilds each leg (filled entries − exits, the resting stop / target
  re-attached, interrupted entries cancelled with the filled part kept, an interrupted exit finished); at its first step the engine and the
  broker are made to agree (a leg the engine closed meanwhile goes out, a held leg without its stop at the broker gets it again, a decided entry
  with no order = not taken). The broker's stop / target fills are stored as `tick` events and failed trades as `live_failed` (a restart
  replays both). Test `live_exec_unit.py RESTARTS=auto` (restarts 3 min after each entry and 1 min before each exit).
- **Research never touches live**: compose — lens-live cpu_shares 4096, oom_score_adj −800, LIVE_MEM 1536m; lens-engine cpu_shares 64,
  oom_score_adj 900; `runner.research_paused()` — on the server (host() = server; LENS_RESEARCH_WINDOW=off lifts it, =on forces it on a
  laptop) optimizations start only outside 09:00 – 15:35 IST on weekdays (their message says so); plain backtests still run.
- **No sign-in page** (LENS_SSO_ONLY=1, written by setup.sh): /api/login and /api/signup answer 404; GET /api/public-config tells the page;
  Hyperplane `GET /api/admin/lens/open` (admin_user) → Lens `POST /internal/admin/sso` (the shared key; the admin must be in
  LENS_SSO_USERS "admin:email,…") → a one-time token (32 random bytes, only its sha256 stored in `lens_sso`, 60 s, single use) →
  `https://<LENS_PUBLIC_URL or LENS_DOMAIN>/api/sso?t=…` sets the session cookie (strict, HttpOnly) and logs the sign-in. Hyperplane Lens admin
  has **Open Lens ↗** (`#ln-open`). Test `sso_test.py` (13).
- **Deploy guard**: `lens/deploy/deploy.sh` (Hyperplane's deploy.sh calls it) — builds, restarts every Lens service except lens-live; lens-live
  only outside 09:00 – 23:59 on weekdays, or `--live` with a typed LIVE in hours. The front door stays Hyperplane's Caddy: live trading never
  goes through it, and Lens is opened from Hyperplane admin anyway.
- **Shadow mode** (`brokers/sim.Shadow`, setting `shadow`): a Live deployment whose orders are worked out exactly (the broker's symbols, buffers,
  levels, trail, exits) and filled on live prices in a private book (desk key `shadow:<dep>`) — nothing sent; may be deployed without a
  signed-in account. Deploy pop-up `#dp-shadow`, run page chip "Shadow". Test `shadow_unit.py`.
- **Alerts** (`live/notify.py`): Telegram with Lens's own LENS_TELEGRAM_TOKEN / LENS_TELEGRAM_CHAT — Exec alerts, desk alerts (refused orders),
  a step that failed, no live price for 2 minutes in the NSE session; the same text once in 10 minutes, ≤ 20 a minute, never blocking.
- **The move**: `deploy/export-all.ps1` (laptop: the whole database + the market files, checksums) → `deploy/import-all.sh` (server: the same
  LENS_SECRET needed; restores, every deployment STOPPED, broker sessions dropped, jobs cancelled, market files in, day files queued — indices
  first). first_unit / qm_rules_unit now switch the old 09:16 rule off by hand (acting on 09:15 is the default).
- **Server prep before the move** (MOVE.md §0a / §0b): a 4 GB swap FILE on the existing boot disk (`/swapfile`, in `/etc/fstab`,
  `vm.swappiness=10` in `/etc/sysctl.d/99-swappiness.conf`) — free, no new Oracle resource, stays inside Always Free (owner asked
  2026-12-11; answer: it is only a file on the 96 GB disk); `timedatectl` synchronized. Undo steps are in MOVE.md.
- **Restart test bug fixed (2026-12-11):** `Exec.settle` skips legs decided in the same step (`L["eg"] >= D + t + 1`; their order goes out
  right after) — before, they were marked "not taken" (adjust quant, 8 Dec). `live_exec_unit.py` checks resting stops only when the quant
  has a leg SL (`has_sl`). All 7 quants × 2 days pass with automatic restarts.

## Every segment + MCX evening-only days (2026-12-11 evening, owner: "the execution engine must work properly on all the segments …
## MCX is sometimes closed in the morning and opens only in the evening — handle it automatically … Shoonya and Flattrade on the server tonight")
- **Order quantity = lots × the CONTRACT's broker lot** (`execute.Exec.contract` → `Contract.mult` = broker lot ÷ Lens lot; `_enter_trade`
  sends `qty × mult` and refuses (alert, nothing sent) a quantity that is not whole lots). Why: Lens has ONE lot per script (`lot_sizes`:
  NFO / BFO the exchange lot, MCX rupees a point = Fyers' qtyMultiplier) but (1) NFO / BFO lots differ between expiries after a revision
  (SENSEX 20 / 25, BHEL 2625 / 1250, IDEA 71475 / 36125) and (2) Shoonya / Flattrade count MCX in their own units (GOLD 1 — Lens 100: one lot
  would have gone out as **100 lots**; GOLDM 100 — Lens 10: refused). Test `segments_unit.py` (real map, both brokers, NFO index + stock
  options / futures, BFO, every MCX commodity: 2 Lens lots → the right broker quantity) and `live_exec_unit.py QIDS=335 BLOT=1 MULT=0.01`
  (a GOLD-like lot through the whole order path with restarts).
- **Test order** (`POST /api/brokers/{aid}/test-order`): NSE open → a cheap NIFTY CE as before; NSE closed and MCX open → the cheapest Crude Oil
  CE with a live price (kind MOPT), at half its price, the broker's lot (`noren_lot`); both closed → 422 in words.
- **A market with no price today = closed** (a holiday; MCX opening only for its 17:00 session — 12 such Crude days in 2026, e.g. 10 / 24 Nov):
  the deployment's step says "No MCX prices yet today — the market looks closed … starts by itself on the first price" (`Deployment.ever_priced`,
  `closed: True`), and the feeds watch (`paper.run.reconcile`) sends ONE message a day per market 15 min after its open (`notify.send(…,
  every=86400)`); prices that came and stopped for 2 minutes keep the "no live prices" alert (per market now). The engine itself needs nothing:
  replays on 10 Nov / 24 Nov / 20 Oct 2026 — every decision identical to the backtest (Q332 / Q335 / Q337).
- **Crude Oil live = backtest**: `live_tick_replay.py 335,337` (7 – 9 Dec: 22 / 22 identical, none late); the replay / order tests now build
  a commodity's instruments as the live universe does (futures kind MCX — the near one its price line, options MOPT, no index).
- **One place downloads from Fyers**: the laptop and the server share the Fyers account's limits (each Lens counts only its own) — from the
  move on, only the server runs the evening update; the laptop's evening update is switched off and its lens-live stopped once the server trades.
- **Shoonya's address** (11 Dec evening, the server's first Connect: "QuickAuth: not JSON … 502 Bad Gateway"): probed — `NorenWClientTP`
  answers 502 (gone), `NorenWClientAPI/QuickAuth` answers the Noren way. `noren.BASES["shoonya"]["classic"]` (every saved account's default)
  now points to NorenWClientAPI (`old` = the dead one). Shoonya's Password and TOTP key are required fields (its API signs in only with them;
  the old help "leave empty to use Connect" was wrong).
- **Flattrade's callback lost the sign-in** ("Please sign in" with the code in the address): the Lens cookie is SameSite=Strict, so the
  browser drops it on the redirect from flattrade.in. `flattrade_callback` now answers a request without a session by a tiny Lens page that
  opens the same address again from Lens (`same=1`, a meta refresh — the CSP allows no inline script); that request carries the cookie. Still
  no session → a plain 401 page. Checked: no cookie → the page; same=1 without → 401; signed in → on to the account.
- **Noren request body = plain JSON** (`Noren._post`: `jData=<json>&jKey=<token>`, NOT url-encoded — Shoonya answered an encoded one "jData is
  not valid json object"; probed raw → the normal "uid or pwd … Missing"); a value holding "&" is refused. **Flattrade's address** =
  `https://piconnect.flattrade.in/PiConnectAPI/` (PiConnectTP/PlaceOrder answers 404; PiConnectAPI answers "Session Expired : Invalid
  Session Key" without a session — the Noren way). noren_unit / orders_unit pass.
- **Shoonya = browser sign-in since April 2026** (OAuth; its QuickAuth answers "Invalid Vendor code"; the old NorenWClientTP is gone —
  shoonya.com/api-documentation/manual-authentication-oauth): Connect → `https://api.shoonya.com/OAuthlogin/authorize/oauth?client_id=<vendor
  code>` → Shoonya's own page (user ID, password, TOTP) → the Redirect URL registered at Shoonya (Profile → API Key) =
  `https://lens.quantfriday.in/api/brokers/shoonya/callback?code=…` → `Noren.exchange`: POST `NorenWClientAPI/GenAcsTok`, text/plain,
  `jData={"code","checksum": sha256(vendor code + secret code + code)}` → `susertoken`. Orders send the session as jKey AND
  `Authorization: Bearer` (Shoonya's pages disagree). `login()` refuses for Shoonya and Flattrade ("Connect once each morning" — SEBI's daily
  2-factor rule), so a session lost mid-day means Connect again (an alert). Shoonya's fields: user ID, vendor code (= client_id), secret code;
  the password / TOTP are no longer asked. Both callbacks share `_broker_callback` (the same=1 cookie step). Test order = NRML (Flattrade
  refused "OPTION MIS DIRECT BUY NOT ALLOWED" on MCX). noren_unit (19) against a stand-in built to the documentation.
- **Exchange / SEBI rules kept as defaults** (retail algo framework, in force 1 Apr 2026): LMT and SL-LMT only (no market orders); ≤ 10 orders a
  second (Lens 8); every order from the server's static IP registered at the broker; the Algo ID on every order when the broker gives one
  (Brokers → account → Algo ID); a daily 2-factor sign-in (Connect each morning); product NRML by default (brokers refuse direct MIS option buys).
- **Paste to finish a sign-in** (owner: "if the post back is refused, the option there itself to paste the token or the whole URL"): Brokers →
  a Shoonya / Flattrade account not signed in shows a box "Paste the whole address here (or the code)" → `POST /api/brokers/{aid}/code {text}`
  takes `code=` / `request_code=` / `auth_code=` from an address or the code alone → `Noren.exchange` (as the callback). Shoonya's return
  address is accepted as `/api/brokers/shoonya/postback` too (what the owner registered) besides `/callback`.
- **Today's missed minutes** (`live/catchup.py`, owner: "how will live work — the server started at 19:00"): a deployment built in the middle
  of a session (not the tests: `today` given) asks Fyers ONCE a day per instrument for today's 1-minute candles of its price line, futures
  and a pair's other scripts, and fills only the minutes the stream never made (the decision and the finished bars). Checked on 11 Dec: an
  empty hub got 721 Crude future minutes; 96.6 % of closes equal the laptop's own stream, the rest a tick or two (these are the candles the
  backtest's day files are built from). Option chains are not filled. `catchup_unit.py`.
- **Copy settings / Import** (owner 2026-12-11: "a copy-JSON button and an Import in the builder — copy the whole quant and paste it into any
  Lens account", e.g. laptop → server): `ui.quantText(name, strategy)` = `{"lens_quant": 1, "name", "strategy"}`; `ui.readQuantText` (a bare
  strategy also accepted; plain refusals); `ui.copyText` (clipboard, else a hidden text box). Result page `#r-copyjson`; builder `#b-copyjson`
  and `#b-import` → a centred pop-up `#b-import-pop` (textarea) → fills the builder (an instrument this Lens has no data for is refused in
  words); nothing runs until Run backtest, which makes a new quant with its own id. Test `quant_io_ui.py` (8: the imported quant = the
  original — index, indicators, cases, options, dates).
- **The slicer — one engine for every filter panel** (`frontend/src/slicer.jsx`, owner 2026-12-11 with a sample: "keep this slicer as the
  common engine; anywhere in Lens it uses the same code"): `useSlicers(rows, defs, storeKey)` + `<SlicerBar sl id/>` (+ `Slicer` alone). A def =
  `{key, title, get: row → value, label?, order?}`. Each slicer: select-all / clear box, title, search, clear-filter icon (accent while it
  filters), ⋮ menu (default order, A → Z, Z → A, most first, select all shown, clear), a scrolling multi-select list with ✓ and counts. Slicers
  filter each other (a value's count = rows with the OTHER slicers applied; zero-count values stay, dimmed); nothing chosen = no filter; the
  choice is remembered per page (localStorage `lens_slicers_<key>`). Styles `SLICER_CSS` (main.jsx). Colour = the accent, not the sample's red
  (red reads as a loss here).
- **Live page slicers** (`deploy.jsx` `LIVE_SLICERS`): Market (NSE / MCX), Broker (Paper / Shoonya / Flattrade), Client, Mode (Live / Shadow /
  Paper), Status, Instrument, Quant — the tiles and the table follow them. `/api/live/deployments` rows now carry idx, market, broker, client,
  acc_label, shadow, kind; the "Trades on" column names the broker and client (+ market · instrument). Test `slicer_ui.py` (13 + console).
- **The server's disk filled (11 Dec night): every stock's day files built twice, each old copy kept 3 h** → ~60 GB of day files + the 9 GB
  pack + Docker build cache = 96 GB; both Postgres went unhealthy (Hyperplane's dashboard lost its tabs, Lens 500s, the live page idle).
  Fixed in Lens: `blocks.build(keep_old=)` — the runner keeps the replaced copy only while a non-blocks run is running, else it is deleted at
  once (`keepold_unit.py`); a script another build finished after this job was queued is skipped (unless `force`); before each script the
  build needs `max(LENS_MIN_FREE_GB 6 GB, 2 × its size)` free, else the job stops in words. Day files written by the engine belong to root —
  deleting them by hand needs `sudo`.

## Storage, lossless (2026-12-12, owner: "very limited space … 100 quants live on the free server … reduce the unwanted storage on local
## too … no sacrifice on quality, not even 0.001 %")
- **Day files format 2** (`blocks.FORMAT`): the day folders no longer repeat the price line, futures and meta (`spot.npy` / `fut.npy` /
  `meta.json` — the yearly file `_year/{Y}.npz` + `.json` held them already; a stock was 128 MB, 74 MB of it those copies in ~6,600 tiny
  files); the yearly arrays are packed like the option chains (`write_year` / `read_year`: byte shuffle + zstd, bit-exact, 2.3 – 5.5×
  smaller, ~0.1 s a year to read). A day folder exists only for option chains. `Market._load` takes its days from `summary.json` "dates"
  (format 1: the folders); `instrument_minutes` reads the yearly file when the day copies are gone. Format 1 stays readable everywhere.
- **`blocks.compact(idx, root)`** — a format-1 build → format 2 in place, without the market files: every yearly file checked against every
  day's own files bit for bit (price line, the two nearest futures — the only ones the engine ever reads —, the meta), written packed, read
  back and checked again, swapped in; only then the day copies deleted; any difference → that script is left as it is, with the reason.
  `docker compose exec lens-engine python -m app.blocks compact [SCRIPT …]` (both the blocks and, on the laptop, the fast copy). The third and
  later futures of a day (never read by the engine) are not kept — they stay in the market files.
- **Stream folders** `data/live/YYYY-MM-DD` (~70 MB a day, never cleaned): `service.prune_live_days` at every start (the service restarts
  each morning at 08:55) keeps the last `LENS_LIVE_KEEP_DAYS` = 5.
- **Docker**: `lens/deploy/deploy.sh` and Hyperplane's `deploy/deploy.sh` prune old images and cap the build cache (`--keep-storage 3gb`)
  after every update, and print the free disk.
- 100 live quants add no storage: they share the day files and today's stream (measured earlier: 100 deployments 0.17 s a minute, memory flat).
- **Nightly housekeeping** (`worker.housekeeping_due`, 03:10 – 05:00 IST, once a day, only when no data job / backtest runs): the Fyers call
  log keeps `LENS_CALLS_KEEP_DAYS` = 30 days (every reader looks back ≤ 30 days); `VACUUM FULL` on fyers_calls / opt_checkpoints /
  live_instruments gives freed space back to the disk, plain VACUUM on bt_runs / fyers_manifest; the instrument map keeps 3 days (was 7).
  Measured before: call log 111 MB growing ~110 MB a month for ever, instrument map 168 MB, checkpoints 105 MB mostly dead space. Tested on a
  scratch copy of the tables (rows in the last 30 days untouched).
- Verified for format 2: `format2_unit.py` + `format2_diff.py` (compact GAIL / CRUDEOIL / NIFTY bit for bit, 2,013 + 3,254 option chains;
  Q335 4,828 / Q337 3,009 / Q333 55 trades identical in every field), engine_unit 73 (its "year bundles = day files" check replaced by "format
  2: no per-day copies"), swap 4, pos 14, fill 8, adj 13, re 11.
- **Incremental day files** (`blocks.build(…, incremental=True)` — the engine's build job uses it unless `force` / LENS_INCREMENTAL=0): the
  price line, futures, splits and monthly / weekly labels worked out in full (cheap); an option expiry whose market file is older than the
  last build's start (`summary.built_ts`) and none of whose days' prices changed (bit-compare with the previous yearly file) keeps its chain
  files (`_reuse`: hard link, else copy) and metas (the label from this build); everything else is built. A changed split / bonus set, another
  width / step, no `built_ts` (format 1, or compacted) → a full build. `incr_unit.py`: an older state (3 days cut + one older day of an expiry
  missing — a late archive) built in full, the update applied (only the files that changed), incremental vs a full rebuild → every file
  byte for byte, summary equal; CRUDEOIL 5 of 197 files changed: 94 expiries kept, 2 built, 36.5 s → 5.0 s.
- **Low-disk alert** (`live/service.py` stats, every 30 min): Telegram under `LENS_DISK_ALERT_GB` = 15 GB free (once in 6 h).
- **compact can be stopped and run again** (the owner pressed Ctrl+C on the server, 12 Dec): a leftover `*.new.npz` (stopped while writing)
  is removed; a year already packed (stopped later) is taken as done — its checks passed when it was swapped in — so a run stopped while
  deleting the day copies finishes them. Half-converted, the engine reads the same data (summary dates + packed years). `compact_resume.py`.
  Run it with the engine stopped (`docker compose stop lens-engine`) so no build swaps a script under it.

## Live safety, status, many copies, the live quant page (2026-12-12)
- **Closed by hand at the broker** (owner: "if I closed it manually, don't place the exit again"): `Desk.exit` caps what it sells at what the
  account holds in that contract and direction (`Desk.held` → PositionBook) — an exit can never open a short; the 15-s reconcile calls
  `Desk.sync_positions(got)`: a contract Lens holds that the account no longer holds, on TWO checks in a row → its resting stop / target are
  cancelled, the legs closed (`manual_close` order event, `Exec.closed_by_hand` → `closed_by_hand` live event); a partial difference → an alert
  only. After a restart `Exec.settle` puts a missing stop back only for what the account still holds. `manual_unit.py` (8).
- **Square off all** (Brokers, typed SQUARE OFF): `POST /api/brokers/{aid}/squareoff` → every running / paused live deployment on the account
  → stopping; `paper.run.commands()` (every 2 s) exits a stopping deployment's open legs at once (a plain Stop too — not at the next minute).
  Only Lens's own positions. **Sign-in reminder**: from 08:50 and while a market is open, every 5 min, a Telegram per account not signed in
  today with live deployments on it (once in 2 h). `accounts.signed_today` = a session made today (IST) — the Brokers page ("Not signed in today
  — the last sign-in was …"), Deploy and Start again use it (Shoonya / Flattrade sessions end daily).
- **Status in words** (`main._phase`): Starting (running, not yet prepared by the live service — `live_deployments.ready_at`, set when built,
  cleared at the service's start) · Waiting for the market · Market closed for today / the weekend · Market closed today (no prices) · Waiting for
  prices · Running · Paused · Stopping · Stopped · Needs a look. `PhaseChip` on the list and the run page, the words under the header, a
  spinner while Starting. **Start again** (`action: start`) for a stopped deployment (Live: its account signed in today).
- **One quant, many live copies**: the unique index `live_deployments_one` is dropped; each Deploy is its own copy (name from the dialog, else
  the quant's name + #n) with its own account, lots and order tags.
- **The live quant page** (owner's Qubit screenshots): `GET /api/live/deployments/{id}/trades` (`_dep_history`: every day's trades from the
  decision events + the order log — per leg the signal in / out, each broker order: id, role entry / stop / target / exit, side, type, limit,
  trigger, placed / executed / cancelled times, status, traded price, quantity, traded quantity, trailing moves, the broker's reason; traded
  P&L for Live, Lens's prices for Paper; cumulative, equity, drawdown, daily) and `/chart?day&no` (a trade's profit minute by minute: today from
  the live service's `/leg_minutes`, an earlier day from the day files — `TradeChart`). `deploy.LiveHistory`: tiles (completed P&L, run type,
  worst fall, status), the P&L curve + drawdown chart, the transactions (expand → legs with BUY / SELL, prices, times, executed / cancelled),
  a leg's pop-up with Entry · Stop loss · Target · Exit cards, a Chart button per trade. Tests `live_page_seed.py` + `live_page_api.py` (15) +
  `live_page_ui.py` (all pass, phone width, no console errors).
- **When live decides** (`hub.DECIDE`, env `LENS_DECIDE`; owner 2026-12-12: "I want the exact output of the Lens / Quantman backtest in live"):
  `close` (default) — `paper.run.minutes` wakes at xx:00.4, closes the ended minute (`hub.minute`), and every deployment steps on minute t =
  the one that just ended, on FINISHED candles only (`hub.today` returns `day_bars` up to t) — the backtest's own candles, so its decisions are
  the backtest's; the 15:29 minute is decided at 15:30:00 (`when` = now − 1 s for the session check). `59` — the old way: steps at xx:59 on
  the running minute, every minute kept as it was at its :59 (`dec`) so the day's re-run always finds the trades already taken (switching
  only the past minutes to final candles would let a taken trade vanish from the re-run — an orphan position; never mix the two).
- **Automatic broker sign-in** (`live/autologin.py`, service `lens-login` = the backend image's `login` stage: + Chromium / chromedriver /
  Selenium; owner 2026-12-12: "auto login for Flattrade and Shoonya like my Quantman script … Telegram … one click on the Brokers page"):
  headless Chromium on the broker's own sign-in page (`Noren.auth_url`) with the saved user ID, password and TOTP (`noren.totp`); the code is
  read from the address bar (`code` / `request_code` / `auth_code`) and exchanged (`Noren.exchange`) — no dependence on the redirect reaching
  Lens. Flattrade: inputs by placeholder "User ID" / "Password" / "OTP / TOTP", `button.shine-button` (the owner's working Quantman script);
  Shoonya: `#lgnusrid` / `#lgnpwd` / `#lgnotp`, the submit button, then "Authorize" (`button.lgnBtnClss`) — read from its own page's code
  (no captcha on either). At `LENS_AUTOLOGIN_AT` (08:30) each weekday for every account with password + TOTP key saved and not signed in today
  (3 tries, 20 / 40 s apart); `POST /login/{aid}` ← lens-api `POST /api/brokers/{aid}/autologin` ← Brokers "Auto login" (`#bk-auto-{id}`).
  One browser at a time. A failure: the step in words, a screenshot in data/live/login/, Telegram with the picture (`notify.send_photo`).
  The laptop's lens/.env has `LENS_AUTOLOGIN_AT=off` (Shoonya / Flattrade sign in on the server only; the button still works).
  The password / TOTP key are optional account fields ("automatic sign-in"), sealed. Not done on purpose: anti-bot tricks (navigator.webdriver,
  user-agent overrides) — neither page has a bot check. **Fyers** is not automated in a browser (its page has Cloudflare Turnstile): its
  refresh token + PIN sign it in each morning (worker), now with a Telegram note each time and a reminder from 2 days before the 15-day
  sign-in ends. Test `autologin_unit.py` (stand-ins of both pages that check the TOTP of the window; real Chromium; wrong password → the
  broker's words + a picture; no password → refused).
- **Validate / Log out** (Brokers, owner 2026-12-12): `POST /api/brokers/{aid}/validate` asks the saved session for the funds (`Noren.funds`,
  read-only) — the time it took, the cash, "signed in today" or not; a refused session → the account marked not signed in. `POST …/logout`
  → `Noren.logout` (Noren's Logout) and the session removed from Lens (status saved); the pop-up warns that live deployments on the account
  cannot order until it signs in again (resting stops stay at the broker). Log out is shown only while signed in. `bk_buttons_ui.py`.
- Auto login failures now end with what the page shows (`_page_says`: the broker's message — toasts / error lines — else its visible text,
  and its address); buttons are pressed with a real click first (`_click`), the scripted one as the fallback.
- Auto login, first real tries (12 Dec): both pages stayed on their form with no message. Now: the browser is the owner's working Quantman
  script's (a normal Chrome identity instead of "HeadlessChrome", AutomationControlled off, the automation switch hidden — the owner's own
  account and credentials); Flattrade's button is ONLY the Log In one (`button.shine-button` / text "Log In" — the old fallback
  `form.v-form button[type=button]` could match the password eye or "Get OTP" first); before the press the fields' lengths (never values)
  and `form.checkValidity()`; after a failure the page's own calls since the press (`_calls`, Chrome's performance log: host/path → status).
- **Auto login schedule + retry rule** (owner 2026-12-12: "sometimes it works, sometimes not … 08:01, if not 08:30, 09:02, 09:14, last 09:20 —
  only when the problem is the connection or Lens; a new page design or a password reset → Telegram once, no more tries; for every broker,
  now and later"): `LENS_AUTOLOGIN_AT` = "08:01,08:30,09:02,09:14,09:20" (`SLOTS`; "off" on the laptop). `login()` → (ok, steps, kind): `Stop`
  (the broker's message with a STOP_WORDS word — invalid / incorrect / wrong / locked / blocked / expired / reset …, a field or button gone =
  the page's design changed, no password saved) → "stop": Telegram once ("needs you … no more automatic tries today"), the account skipped for
  the day; anything else (the page not loading, a timeout, the browser, the page moving on while read, no code) → "retry": Telegram "… tries
  again at HH:MM", the next slot; a service started late runs the latest passed slot once. The page moving on while Lens reads it
  (StaleElementReference — the first real Flattrade failure) is no longer a failure: the waiting loop ignores WebDriver errors and keeps
  watching the address bar. More time on the pages (2 s for Vuetify / 1.5 s Shoonya, 0.4 s per field, 0.8 s before the press).
  `autologin_unit.py` (7: both sign-ins, stop on a refusal / no password, retry on an unreachable page, the schedule on a made-up clock).

## The non-correlated finder (2026-12-13) — first version; the engine and pages below were replaced the same day (next section)
Owner: "a button to bring the non-correlated strategy against the quant … one more page … the same budget, 1 L, 2 L, 1 Cr … remove the
unwanted indicator and add others by the mutation … a good steady strategy, the most non-correlated, in the same segment and type".
- **Engine** = the genetic mutation with the reference quants' daily P&L in its number (`job["corr"]` = {refs: strategies, names, target}).
  `genmut.corr_exact` (Pearson with `math.fsum`; 0 when n < 3 or a series is flat) = Rust `gm.rs corr_exact` (`stats::fsum`). Each row
  gets one more number (`Smart._ext` → the max correlation with any reference on the ranked days; `corr_of(r)` = `r[W + 2]`; gmplan width
  +3; `Fit::extra()`; flags | 8). Fit: −0.1 × corr, and above the target −(corr − t) ÷ (1 − t); the short-trades penalty halved (a different
  quant trades differently). Finalists: under the target first. Hall rows carry `corr`; `rep["corr"]` = target, names, base (the quant's
  own, 1.0 against itself), picked, whole (all days), both_days, refs / pick / together (profit, max_dd, sharpe, days), curve (days, refs,
  together, ≤ 400 points). Legs, strike, premium, expiry never change → the same instrument and type. Core VERSION 20.
- **API**: `OptIn.corr_refs` (≤ 10, own quants of the same index, else 404 / 422) + `corr_target` (0 – 0.9, default 0.3); genetic mutation
  only (422 otherwise); job name "Non-correlated: …"; the list returns `corr` (names).
- **Pages**: result page `#r-corr` "Find a non-correlated quant" → `/quants/:id/optimise?corr=1` — title "Non-correlated finder", card
  `#opt-corr-set` (this instrument's quants, this one ticked, search, `#opt-corr-t` 0.2 / 0.3 / 0.5), then the genetic mutation's card (the
  budget chips), Start "Find a non-correlated quant". Report `CorrCard` (`#opt-corr`: verdict, correlation was → now, days both traded,
  profit / worst fall / Sharpe together vs alone, `VsChart nowName=` alone vs together), the hall's Correlation column, the list's
  "Non-correlated finder · against …", Edit fills the references and target.
- **Measured** (copy-38 from 2024, the quant itself as reference, target 0.3): 20,000 → 0.31 (just above); 60,000 in 47 s → 0.24, the pick
  ₹1.51 L alone (quant ₹1.41 L), together ₹2.91 L, Sharpe 3.96 vs 2.79, worst fall together ₹4,956 vs ₹8,187 added up. A small budget can
  pick a quant that is weak on the unseen days — use 1 L or more. Live engine, 1 L budget, copy-38 2021 – 2026, target 0.2: 85 s, correlation 0.19, Sharpe together 3.74 vs 2.97, worst fall together ₹5,818 vs ₹11,418 added up. The chart's names stay ≤ 16 characters (VsChart shortens longer ones to "Optimized"). Tests: scratchpad `corr_try.py` (engine, one-off container), `corr_ui.py` (33: button, page, references, refusals 422 / 404, a real 1-lakh job on the live engine, card, chart, hall, list, Edit, phone, console).

## Improve one thing (2026-12-13)
Owner: "reduce the trade count without affecting the profit … the same for drawdown … everything is good, increase the profit … only increase
the Kelly". `OptIn.focus` ∈ trades / drawdown / profit / kelly (genetic mutation and genetic optimization) → `job["focus"]`, goals = [focus],
aim "better". `optimise.beat(focus, P, K, D, T, c)` replaces the plain "better than now" everywhere `Search.tags` / `tags_all` are used (only-better
masks, goal_met, finalists, the report's better count): that number better than now AND profit, Kelly and the worst fall each within
`FOCUS_TOL` 2 % of now (fewer trades: profit / Kelly / worst fall kept; profit: Kelly / worst fall kept …); no fade as before. The Rust fitness
is unchanged (its goals = [focus]; its shortfall penalty already guards profit / worst fall / Kelly). Report: `summary.focus`,
`auto.focus`; page: the aim picker (`#opt-gm-aim`, `#opt-aim`) has Better in every way · Fewer trades · Less drawdown · More profit · Higher
Kelly · Remove the fade (`data-aim` "f:<focus>"), a note `[data-focus-note]`, chip `#opt-focus-chip`, hall / journey column "Aim reached";
Edit refills it. Measured (copy-38 2021 – 2026, 1 L): fewer trades 297 → 268, profit −1.7 %, worst fall ₹4,116 → ₹3,476, Kelly 2.41 → 2.53;
less drawdown ₹4,116 → ₹4,030 with profit +2 %. On 2024 – 2026 with 60,000 nothing passed (no recommended setting — said so on the page).
Tests: scratchpad `focus_try.py` (engine), `focus_ui.py` (15).

## The whole non-correlated finder engine (2026-12-13, later)
Owner: "build the whole non correlation finder engine … the correlation difference between my quant and the system's … Math or not (default
off) … any row of the table → see it against the original in the top graph with the stats … remove the top-10 table, add the correlation and
its rank to the ranking … remove 'What the genetic mutation did' … use BOTH the genetic mutation and the genetic optimization … ask the period
and Math after the button … like a car's headlights: see 20 m, move, see the next 20 m … bad unseen days → remove the fade; too many trades
or a low Kelly → those options … within the budget, a few % more only to finish … a long CE stays a long CE".
- **Engine `engine/corrfind.py`** (job method `corrfind`; the API turns a genetic-mutation request with `corr_refs` into it): stages, each a
  whole search starting from the previous stage's pick, with `job["corr"]` kept. Stage 1 = the genetic mutation (~55 % of the budget,
  `only_better` off — a different quant need not beat the reference). After each stage `diagnose` (first that applies, not tried yet):
  correlation above target + 0.02 → the mutation again (at most twice) · `_weak` (unseen profit ≤ 0, a recent fade, or the unseen pace under
  half the ranked pace) → the genetic optimization, aim fade · trades > 1.2 × the reference's → focus trades · Kelly below the reference's →
  focus kelly · nothing wrong → "polish" (the genetic optimization, better in every way; owner: "utilize both"). A later stage is kept only
  when `better()` says so over the whole period vs the step before (polish: `optimise.beat` plain; trades / kelly: `beat(focus)`; fade: no
  longer weak, ≥ 80 % of the profit, worst fall ≤ 105 %; corr: lower by > 0.01 and ≥ 80 % profit) and the correlation never rises above
  max(target, before). Budget: the plain budget shared by what is left; a needed stage below its minimum (genetic optimization 6,000,
  mutation 4,000) takes up to `EXTRA` 10 % more; at most 4 stages. The legs (segment, CE/PE, buy/sell, expiry, script) are compared at the
  end (`same_type`); neither search changes them. Not pausable (Stop only; `PAUSABLE` leaves it out); the runner gives it no knowledge-base
  lesson.
- **Correlation in both searches** (`auto.Smart`): `corr_exact` (module level; genmut aliases it), `_refs`, `_ext`, `corr_of`, `corr_ok`
  (gates `keeps_better` and `_accept`), `_grid` passes `_refd` to `optimise.Search` (its `lines()` give each P&L line `corr` — ranked days,
  max over the references — and `corr_all`; the report gets `corr_refs` = the references' cumulative profit per day). `corr_pick(rep)`:
  the final grid's pick must stay under the limit (target, or the start's own correlation when that is lower than 1) — else the best-ranked
  top row under it (summary.best, robust = None, `summary.corr_pick`); from the reference itself with none under it → the closest.
  `corr_block(rep, pick)` = `rep["corr"]` (both engines): + `per` (each reference: ranked, whole) and `curve.pick`.
- **Report** `rep["corrfind"]` = {stages [{step, what, why, budget, tested, kept, text, profit, kelly, trades, max_dd, oos, fade, corr}],
  target, budget, used, extra, original (the reference's whole-period numbers), same_type, seconds}; progress says "Step k · …" and never
  steps back (`hi`).
- **API**: `OptIn.period_from` / `period_to` (inside `date_window`, else 422 with the allowed dates) for every smart start.
- **Pages**: `#r-corr` opens `CorrAsk` (results.jsx, centred `#corr-ask`: period `#corr-ask-from/to`, `#corr-ask-math` default off) →
  `/quants/:id/optimise?corr=1&pf=…&pt=…&math=0` (`app.jsx corrAsk()`). Setup: `#opt-corr-period` (dates + Math), `#opt-corr-how`, no aim
  picker. Report `FinderReport` (only for reports with `corr_refs`; older finder runs keep the old layout): verdict + `#opt-corr-diff`
  (correlation start → the selected), `#opt-stages` (`.cf-steps`), `#opt-compare` (the selected row: tiles `#opt-corr-val`, `#opt-tog-profit`,
  `#opt-tog-dd`, `#opt-corr-per`; `VsChart` your quant vs this one, and vs together — `togetherOf` adds the references' daily curve and the
  row's line), Ranking with `corrT` → columns `cr` Correlation and `crk` Corr. rank (sortable, lower first). No hall, no SmartSteps.
- Tests (scratchpad): `cf_try.py` (engine, one-off 5 GB container), `cf_ui.py` (browser + a real job on the live engine). Final run 23 / 23 PASS: job O1120 1,01,516 settings in 2 min 14 s, stages mutation (found) → mutation again (kept) → polish (not kept), correlation 1.00 → 0.338 (target 0.3 → "the closest"), phone 400 px, no console errors.
- Measured (cf_try, copy-38 as its own reference): 40,000 from 2023, target 0.3 → stage 1 correlation 0.235, stage 2 polish kept only when
  really better; 60,000 from 2022, target 0.2 → stage 1 0.205 with 974 trades vs 289 → fewer trades (nothing safe, not kept) → higher Kelly
  (kept, 2.00 → 2.05), 9.5 % extra used; together ₹4.10 L, Sharpe 3.93 vs 2.99 alone, 182 s.


## The LENS Agent — deep research mode (2026-12-13, latest)
Owner: "use the same non-correlation engine strategy but for new quant creation using the template … the deep genetic research mode, like a
complete agent … I only give the script, from / to, number of trades, intraday / HF / swing, what matters (fewer trades, more profit …) … it
can run for longer, but must use Rust … budget 1 Cr even 5 Cr … the stepping process, not the single process … use 2 – 3 GB, release it, then
proceed … if the optimization or the mutation does not help, go back and retry with a new strategy … Math / without Math in the template page
itself"; then "do all the testing properly … set the limit for the local and the server for the new options, for safety".
- **Engine** `engine/agent.py` (reuses corrfind's `_pick`, `_weak`, `_legs_sig`, `_num`): starting quants = the template maker
  (`tplmake.make(…, months=, unseen=)` — new passthrough so the profile covers the person's period; the agent's own knowledge base); then steps
  from the best start: genetic mutation ↔ genetic optimization take turns (`plan_step`: weak / fading → a "remove the fade" step (≤ 2);
  more trades than allowed → a "fewer trades" step (≤ 2); else the other engine with the priority's aim / focus — better · trades · profit ·
  drawdown · kelly · steady). Each step is a whole search from the best so far; kept only when `agent.better()` says so over the whole period
  (makes money, ≤ the trades allowed or bringing them down, no new fade, `optimise.beat(focus)` / steadier); not kept → back to the best so
  far (the next step always starts from the best so far). A budget is walked in ≥ `STEPS_MIN` 4 steps (a step ≤ a quarter of the budget,
  ≤ the step limit). `MISS_MAX` 3 misses in a row → the next starting template (≤ `MAX_STARTS` 3, "a new strategy"); the best over every walk wins. Legs
  never change (checked). No step beat any template → the first template is the answer, its report kept and `nothing_better` set (the
  pages say so). Stop: a progress / say answer False during a step → `Cancelled` (the agent ends there; also checked after the templates).
  `give_back()` after every step (indicator reuse cleared, gc, malloc_trim); each step's results file is deleted by
  `plan.drop_rows` when its report is made.
- **Safety limits** (`agent.limits(host, opt_max_combos)`): step ≤ min(admin's per-search limit, `STEP_MAX` 50 L) (lean store ~2.2 GB);
  Local total 1 L … `MAX_LOCAL` 5 Cr; Server total ≤ min(10 × its per-search limit, 50 L) — the free 1-core server: 2 L a step, 20 L in all;
  a step is also cut to what the work disk holds (`step_size`: free − 1 GB at 4.5 GB a crore); hours = the admin's `opt_max_hours`. The API
  refuses a budget outside the limit (422 "… on this server / this computer (the safety limit)"); one search at a time; 20 starts an hour.
- **Job**: `POST /api/agent` (AgentIn: index, kind, style, period_from / period_to inside the stored days and ≥ 120 days, priority,
  max_trades (whole period, optional), budget, math default off) → bt_runs kind 'optimise', `method "agent"`, quant_id NULL; `GET
  /api/agent/limits` {host, min, max, step, hours, disk_gb}. `runner.optimise_job` → `agent_job`: templates → Market (warm = the starts' most)
  → `agent.run` → the best quant saved in folder "LENS Agent" ("LENS Agent · NIFTY CE buy Intraday"), its backtest queued, bt_runs.quant_id
  set and `strategy.base` = the last kept step's quant (the report page reads it). Not pausable (an engine restart runs it again from the start;
  nothing is saved until the end).
- **Pages**: builder → How to build → **Deep research (LENS Agent)** (`tpl.jsx AgentCard`, `#agent-*`): what, style, period (default the
  last 3 years of stored data), what matters most, most trades, budget chips (1 L · 10 L · 50 L · 1 Cr · 5 Cr, cut at the limit) + box, Math,
  the limit line; follows the job (localStorage `lens_agent_job`, survives leaving the page), Stop; done → steps (`AgentSteps`), "Open the
  report" / "Open the quant". Report page: `AgentReport` card "What the LENS Agent did" (`#opt-agent`), label "LENS Agent (deep research)",
  no Edit and run again.
- **Tests** (scratchpad): `agent_unit.py` (26, stand-in engines in a one-off container: keep / go back from the best, engines take turns,
  ≥ 4 steps, 3 misses → next template and the best over walks, the template fallback, Stop, trades limit + fewer-trades step, fade step,
  better() rules, the Local / Server limits, a full work disk shrinks the step) · `agent_try.py` (the real engine, one-off 4 GB / 3-core
  container beside a live job: NIFTY CE buy intraday Jun 2024 – Jun 2026, 60k budget, 20k steps — 6 templates in 82 s, 3 steps, 1 kept:
  profit ₹93,712 → ₹1,07,850, worst fall ₹21,225 → ₹5,288, Kelly 1.00 → 1.65, 128 → 96 trades; 60,219 of 60,000 used; legs unchanged;
  progress never back; peak 2.5 GB) · `agent_ui.py` (API + browser, test user ag13.*: limits, 7 refusals, the safety-limit message, the
  server / local numbers, the form and its defaults, the manual builder hidden in agent mode, compact dates, phone 400 px with no button
  cut off, console; `JOB=1` adds a real 1 L run: stored request, Stop button, follows the job after leaving the page, the saved quant in
  "LENS Agent" + its backtest, the job on that quant, the report's agent card first (above the verdict), every step listed, no Edit).
  Final run 39 / 39 PASS: job O1124, NIFTY CE buy intraday Jun 2024 – Dec 2026, 1 L → 4 steps of ~25k (mutation not kept: fades ·
  optimization kept · mutation kept · optimization not kept: deeper worst fall), start ₹87,747 / worst fall ₹28,178 / Kelly 0.81 → best
  ₹1,04,666 / ₹11,281 / 1.03, 1,00,449 settings in under a minute on the laptop's 16 cores.

**Round 2 (same day, frontend only — owner with a screenshot: "year chooser 1 – 5 yr or all … the trade count in the template too … once the
deep search starts don't allow the template / normal trade in this tab … a duplicate tab can do them"):**
- Agent period: chips 1 – 5 yr + All data (`#agent-years`, last 3 yr by default) beside the dates. Trades: `TradesPick` (Any · 100 · 200 · 300
  · 500 · 1000 + a number box) in the agent (`agent-maxt`) and the template mode (`tpl-maxt`): templates inside the limit first, chips
  "N trades · over M" (`data-over`), "recommended" only within it (`tplOrder`).
- Tab lock: the starting tab claims a Web Lock `lens-agent-<rid>` (`claimAgentTab`, sessionStorage `lens_agent_tab`, `navigator.locks`
  ifAvailable): in that tab the builder stays on the agent (manual / template disabled, `#agent-locked`); other pages are free; a duplicated
  tab copies the sessionStorage but cannot get the lock → normal builder. Released when the run ends. Test `agent_ui2.py` 23 / 23.

## Non-correlated finder pop-up: same period + budget (2026-12-13)
Owner: "give the same period or choosing the different period as the check box, default same period"; "bring the budget for the non
correlate". `results.jsx CorrAsk`: `#corr-ask-same` "Same period as this quant (from → to)" ticked by default (dates hidden; unticked shows
`#corr-ask-from` / `-to` filled with the quant's period); Budget chips `#corr-ask-sb` 1 L … 1 Cr up to the admin's limit (`/api/bt/info`
opt_limits; "Getting your limit…" and Continue disabled until it arrives), 1 L picked → URL `sb=` → `app.corrAsk` → the finder page's budget
(`#opt-gm-sb`) starts on it. Tests: scratchpad `cf_ask.py` (desktop + phone), `cf_ui.py` unticks the box before typing a date.

## The LENS Agent, round 3 (2026-12-13): around N trades, its own comparison, the live-trading rules, slippage
Owner: "I gave a new quant — how does it compare with my old strategy … I gave around 200 trades and the output was 2,000+ … if I give 200 the
output must be ±10 %, slightly above is fine, not more than 20 % in the worst case — remove the 'greater than', just around"; then "a stop
loss under 10 % gives attractive results but won't work in real life … TSL 20 / 10 or 20 / 8 works, trailing X is more important than Y …
a specific number like 1000 does not work — remove it for any optimization, mutation or research … strong conditions for SL and TP … give
1 % slippage for the long entries, 0.5 for bi-directional — still good after that is the best … slippage profit, slippage DD … change the
slippage in the research table itself … set the guidelines like this, else this product is again the dustbin product".
- **What was wrong (job 1126):** no step was kept, the saved quant (Q594) was the template (165 trades), but the page showed one step's
  REJECTED pick (2,953 trades) next to a "Your quant now" that does not exist for a new quant; and the trade count reached only the agent's
  keep-or-drop check, never the searches inside a step.
- **Around N trades** (`agent.BAND_OK` 10 % on target, `BAND_MAX` 20 % the most allowed; `band`, `in_band`, `band_text`): every step's job
  carries `trades_band` → `optimise.Search.report` ranks only settings whose whole-period trades are inside it; none → those nearer to it
  than the quant the search began from. While the best so far is outside, a step moves towards it (`only_better` off) and a nearer pick is
  kept; once inside, a pick outside is never kept, whatever it earns. The starting templates inside the band go first, then the nearest
  (`runner.agent_job`). The API field is still `max_trades`, meaning "around". UI: chips ~100 … ~1,000 + a box, "around this many (±10%,
  never past ±20%)"; the template mode lists templates within ±20 % first ("far from ~N" on the others).
- **The agent's own result page** (`optimise.jsx AgentReport`; an agent job shows ONLY this — no verdict, "your quant now", ranking or
  step internals): the trade check (`#agent-trades` ✓ on target / within 20 % / ✗ the closest found), "Start: Template #n vs the LENS
  Agent's quant" (`#agent-vs`: profit, worst fall, Kelly, trades, win %, unseen days — the search's numbers, at the agent's slippage), both
  curves (`ag.start.equity`, `ag.final.equity`), **After slippage** (`AgentSlip`, `#agent-slip-t`: the saved quant's own backtest trades,
  `stats.withSlippage` + `summarize` in the browser — No slippage · After X % · Change for profit, worst fall, risk per trade, win %, average
  profit / loss, trades; `#agent-slip-n` changes X; "keeps N% of the profit"), the steps, "Open the quant it made". `agent.run` adds
  `start`, `final`, `trades_ok`, `trades_text`, `band`; `runner` adds `slippage_pct`.
- **Slippage** (`agent.SLIP_ONE` 1 %, `SLIP_TWO` 0.5 % for range selling; `slip_of(kind)`): set on every starting quant
  (`options.slippage_pct`), so every step is ranked and judged after slippage and the saved quant's backtest carries it.
- **The live-trading rules, for EVERY automatic search** (smart optimizer, genetic mutation, LENS Agent — `auto.REAL_*`, through
  `knobs_of` / `values_of` / `realistic` / the report's realism mask, which genmut also uses): on an option leg a new stop loss ≥ 10 %, take
  profit ≥ 10 %, trailing X ≥ 15 %, Y ≥ 5 % and Y ≤ 0.6 X (20 / 10, 20 / 8, 40 / 24 pass; 20 / 15, 10 / 5 do not); a % trade stop ≥ 10 %,
  target ≥ 10 %. ₹ / points stops and targets, ₹ / points trade targets and the day's ₹ targets are never tuned or added. The quant's own
  unchanged value stays a choice (the manual optimizer is unchanged: the owner picks its numbers). Values chosen by Claude — the owner may
  tune them. Futures legs keep their own small floors (they move less).
- **Measured** (one-off container, BANKNIFTY CE buy intraday 2021 – Dec 2026, around 200, 1 L): templates 49 s, 4 steps 172 s → 208 trades
  (on target), ₹3.07 L → ₹3.65 L, worst fall ₹17,518 → ₹8,109, Kelly 1.84 → 2.17. Tests (scratchpad): `agent_unit.py` (+ the band:
  further not kept, nearer kept, inside then outside not kept, the band in every step, the result's start / final), `real_unit.py` 20 / 20
  (the rules), `agent_ui2.py` 23 / 23, `agent_ui.py` (JOB=1 adds: chips "~200", stored 200, no "your quant now", Start vs agent headers,
  trades 160 – 240, `#agent-trades` met). Real job O1136 (NIFTY CE intraday, around 200, 1 L): 99,568 settings in 1 min 1 s, 177 trades =
  the saved quant's backtest; all checks pass (one test fix: headers are drawn in capitals). Owner's job 1132 on the new rules: template
  −₹49,652 after 1 % slippage, 694 trades → Q596 +₹72,572, worst fall ₹15,027, 161 trades (two later picks with 99 / 92 trades refused).
- **Incident:** the deploy restarted lens-engine while the owner's agent job 1132 was at 7 L of 10 L (the idle check printed "1" but the
  command went on) — it re-queued itself and ran again from the start on the new engine. Check the count and STOP when it is not 0.



## Comparison chart legend (2026-12-13)
Owner: "I can't understand which is the research line and which the old quant — bring the dotted and blue line label at the right top …
just 2 legends … keep the legend simple". `charts.VsChart` now has a two-item legend at its top right (`#vs-legend`): a dotted grey sample
+ the word for the old line (`nowName`, default "Old quant") and a solid blue sample + the word for the new one (`optName`, default
"Researched"). No quant / setting names in the legend (the owner rejected them), and no name labels at the line ends any more. The tooltip
reads "Old quant ₹… / Researched ₹… / Researched ahead by …". Optimizer card heading "Old quant vs researched", its table columns
Old quant / Researched; the LENS Agent card: Template / Agent's quant (· X % slippage); the finder: Yours / This one, Yours / Together.
Test: scratchpad `vs_legend_ui.py` (copies of O1138 / O1132 under a test user: two items, samples = lines, top right, no end labels,
tables, tooltip, dark, phone, console) — all pass. Only lens-web was rebuilt.


## Live trading regression: 1,020 cases (2026-12-13)
Owner: "the real regression on Shoonya and Flattrade … 1000 test cases containing all the scenarios of live trading … must obey all the
settings … in none of the way I lose any amount … pass the SEBI / broker benchmark". Owner's choice for real brokers: never-fill orders
only (Phase 4 of the plan, not built yet); fills are proven here.

**The suite** (`backend/tests/live/`, in the repo; the image copies only `app/`, so the tests are mounted):
- `stand_in.py`: a local stand-in broker speaking Noren's wire format, Shoonya (`/NorenWClientAPI/`, GenAcsTok, the session also as
  Bearer) and Flattrade (`/PiConnectAPI/`, `/trade/apitoken`). One session + one simulated exchange (`Exchange(Sim)`) per case. A case can
  make calls fail on purpose: the broker's refusal in its words, rate limited, session expired, no answer ("network"), order placed but the
  answer lost ("lost").
- `scenarios.py`: 51 scenarios (E01–E51: entry, protection, exit, reconcile, pacing, books, broker down), each written once for a buy leg
  and a sell leg.
- `run.py`: 51 × 2 brokers × 5 segments (NFO index option, NFO stock option, NFO future, BFO option, MCX option) × 2 sides = **1,020
  cases**. Each case goes through Lens's real `orders.Desk` and its real `brokers/noren.Noren` client.
- **The money-safety rules**, checked after every case on what the broker received and did:
  - limit / stop-limit orders only;
  - every price on the tick;
  - whole lots, each order ≤ freeze;
  - no opposite position left (closed within 3 s if both resting orders fill at once);
  - never more than the settings' quantity;
  - ≤ 10 order actions a second at the broker;
  - no order sent twice;
  - the Algo ID on every order;
  - Lens's count = the broker's position;
  - the expected end (flat / held with its stop resting / nothing).
- **Run:**
  `docker compose run --rm --no-deps -v ./backend/tests:/app/tests -v <out>:/out lens-api python -m tests.live.run --out /out`. It takes
  ~20–40 s and writes an HTML + CSV + JSON report. Options: `--only E05,E47`, `--broker`, `--seg`, `--side`, `--par`, `--verbose`,
  `--catalogue <csv>`. The case list is in `docs/LIVE_TEST_CASES.csv`; the latest report is `docs/live-regression-latest.html`.

**Bugs it found in `live/orders.py`, now fixed:**
- **E50, a repeated entry signal doubled the position.** `Desk.enter` now refuses a new entry while the leg holds a position, is
  entering or is exiting. It returns what the leg holds, with an alert. `protect` never places a second stop / target while one rests.
  A re-entry of a closed leg gets its own tags (`Leg.gen`, suffix `.r<n>`; `execute.recover` restores `gen`), so the "lost answer"
  lookup by tag can never find the previous entry's order.
- **E47, a target that filled in part then the stop sold the full quantity: an accidental short.**
  - `Desk._trim`: on a part fill of a stop or target, the other side's open orders are cut to what is still held. Only unfilled orders
    are changed, so a modify's quantity is the whole order.
  - **E51**, when both fill before Lens reads the book (no software can prevent this), `Desk._undo` closes the extra at once with exit
    limits (tags `<key>:fix<n>.<k>`) and an alert. `execute.recover` counts fix fills back.
  - `refresh` now stores the whole order book before acting, so a stop and a target that changed in one reading see each other.
  - A settled leg's protective orders are watched on (`Leg.settled`): a later fill also counts as an over-close.

**Results:** 1,020 / 1,020 pass, three runs in a row. The earlier scratchpad live tests still pass on the changed desk: `orders_unit`,
`noren_unit`, `manual_unit`, `shadow_unit` (`live_exec_unit`: see PROGRESS).

**Still to do (the plan's other phases):**
- the risk gate (account kill switch, max lots / order value, price sanity vs the last price);
- restarts at every phase × real quants in the suite;
- the real-broker never-fill checks from the server during market hours;
- the security redesign;
- the SEBI rulebook (`docs/COMPLIANCE.md`).

## Live test button on every broker account (2026-12-13)
Owner: "bring this as the live test button in the broker section … if I click the button it starts the test … for every broker" (after "test tomorrow
after the market open — ₹1,000 in Flattrade, 0 brokerage; Shoonya costs ₹5 an order"; chosen: "Both, small", run from the server's registered IP).
- **Engine** `app/live/brokercheck.py` `LiveTest(n, contract, ltp, save, log, stopped)` → `run(parts, trips)` → (done | stopped | failed, summary):
  - **read** (always first): R1 session · R2 funds (free = cash + payin − marginused) · R3 order book · R4 positions · R5 Algo ID saved (a note when not).
  - **never**: N1 contract · N2 BUY LMT 1 lot at half the price · N3 open in the book · N4 as sent · N5 tag back · N6 Algo ID field (note) · N7 price
    modify · N8/N9 2 lots and back (skipped without funds) · N10 cancel · N11 second cancel refused · N12 modify of cancelled refused · N13–N16 BUY
    SL-LMT trigger 2× the price, trigger moved, cancelled · N17–N19 part lot / off the step / unknown contract must be refused (accepted = a note,
    cancelled at once) · N20/N21 a burst of ≤ 5 at 0.3× the price, all cancelled · N22 nothing open or held · N23 busiest second ≤ 8. Never a SELL;
    `guard()` after each step: anything held → cancel + sell back (`flatten`, limit at 0.97 × the price, ≤ 6 tries) → stopped.
  - **real**: `orders.Desk` (the live code) — enter 1 lot (entry buffer 1 %, cancel after 10 s, 2 retries), protect SL 0.7× / TP 1.6× the fill,
    `move_sl` to 0.8×, exit (in `finally`); per trip B.1 – B.7, B9 the trips' result before charges. The desk takes the test's action times
    (`desk.stamps`) so the whole test keeps one 8-a-second budget. Funds < 1.15 × a lot → stopped before any order.
  - `cleanup()` in `run`'s finally: any open order of the test (its oids, or tag prefix `LT<n>`) cancelled; any held quantity of a used contract
    sold back; a short → ✗ "close it at the broker". Tags: never part `LT<n>-<k>-<what>`, real part the desk's `LT<n>:<trip>:0:<part>` (no numeric
    deployment prefix, so `Exec.recover` never adopts them).
- **Contract** (`main._lt_contract`): a NIFTY option of the nearest expiry in today's `live_instruments` (ok, the broker's symbol present), with a lens-live
  price ≤ 10 s old, ≥ ₹3, price × lot between ₹100 and ₹800 (`CAP_RS`); the dearest such (nearest the money = busiest). `_lt_ltp` = the merged price
  from `/snapshot`, None when older than 10 s.
- **Routes** (lens-api, own accounts only): `POST /api/brokers/{aid}/livetest` {parts, trips 1–3, confirm} — signed in today, REAL typed for the real
  part, NSE open for the order parts, one running test per account, 6 an hour → a thread (`_lt_run`) writes every line to `live_checks.steps` and
  `live_orders` (kind `check`, broker answers with ids blanked by `redact`); `GET …/livetest` = the newest test; `POST …/livetest/stop` (between steps;
  a held trip is sold first). A lens-api restart marks a running test stopped with a line to check the broker.
- **Page** (`brokers.jsx` `LiveTest`, `#bk-lt-<id>`, pop-up `#bk-lt-pop`): three parts with a line each (Flattrade: all ticked; Shoonya: Read only),
  the cost note per broker, trips 1/2/3 and "Type REAL"; while running the steps list (✓ / ✗ / •) polls every 1.5 s, Stop; then the summary
  (passed · failed · notes · trips' result) and New test. Styles `.lt-*` in app.css.js.
- Tests: `backend/tests/live/livetest_unit.py` (one-off lens-api container, stand-in broker: a whole run read + never + real ×2 with 0 failed, all
  never-part orders BUY, Algo ID on all, flat, nothing open, never short, ≤ 8 a second; a far buy that fills is sold back and stops the test; Stop;
  Shoonya read sends nothing; low funds stops before any order) · scratchpad `lt_ui.py` (a test user, a stand-in Flattrade served inside lens-api
  with a sealed session: button on every account, defaults, REAL gate, refusals in words, Read run end to end, stored, phone width).

## Lens → Quantman with Claude (2026-12-13)
Owner: "a button in every quant that contains all the information that suits Quantman to enter … the quant information + the prompt that can take over
that screen and create the quant in Qubit … the first time the extension provides the trained prompt, I give it to Claude Code, then you update the
prompt in the application". Built on the existing **Build in Quantman** pop-up (`quantman.jsx`, `#r-qm`, its numbered steps unchanged):
- `#qm-claude` **Copy for Claude** = `quantman-guide.js buildPrompt(qmName(name), steps, res.metrics)`: `QM_RULES` (only the open Quantman tab; never
  sign in / settings / deploy / live / paper / orders; never touch other quants; exact values; STOP and ask on any mismatch, never the nearest choice;
  items before what reads them; no backtest unless asked) + `QM_GUIDE.text` (or "no guide yet") + the steps numbered + finish: save, compare with
  Quantman's View Details, report, Lens's trades / profit / max drawdown for a backtest comparison, "GUIDE UPDATE:" lines.
- `#qm-learn` **Teach Claude the screens** = `LEARN_PROMPT`: explore the create-quant flow (9 headings: open, first screen, indicator types + forms,
  conditions, legs, adjustments, options / expiry, save / View Details / backtest, traps), only a throw-away quant "Claude Test Delete Me" (deleted,
  never run), reply one block starting "QUANTMAN SCREEN GUIDE".
- `QM_GUIDE {version, learned, text}` starts empty (`#qm-guide-off` says so; learned → `#qm-guide-on`). **Claude Code's job:** when the owner pastes
  the guide or a GUIDE UPDATE, merge it into `QM_GUIDE.text` (keep it short, by heading; correct wrong lines), version + 1, learned = the date, and
  if the guide shows Quantman names differing from Lens's (indicator types, comparisons, strike words), fix `quantmanSteps` so the steps use
  Quantman's words; rebuild lens-web.
- Test: scratchpad `qm_claude_ui.py` (a test user's copy of a quant + run: both buttons, the copied texts, rules, steps, Lens numbers, phone, console).
- **v1, the Qubit fill sheet (2026-12-13, later):** the owner's first real fill (Q550) took ~5 minutes (a screenshot per click, names unlike the
  screen, numbers lost without Tab, typed dates ignored); Claude wrote a "Qubit … Screen Guide for Filling a Quant Fast" and the owner asked to
  change the Copy for Claude prompt from it. Facts from that guide (Qubit = qubit.flattrade.in/runs/new): **no Save — Submit runs the backtest and
  costs 5 credits**; no Candle type, no Fills, no 09:15 setting; native selects take VALUES via form_input (intervals `1 minutes` … `1 hours`,
  operators `isAbove` / `isBelow` / `crossesAbove` / `crossesBelow` / `equalOrAbove` / `equalOrBelow` / `equalTo`, MRC filters); numbers need Tab;
  dates by year / month selects + a day click; the end date at most ~1 month back; a default "Current" card exists.
  - `QM_GUIDE` v1 = that guide condensed (WORK FAST, CONTROLS, PAGE, ADD INDICATOR, ADD SIGNAL, LEG ROW, CHECKS = two JavaScript reads).
  - `QM_RULES`: only the open /runs/new tab; never Live / Deploy / Paper / orders / settings; the main Submit only when the sheet says "SUBMIT: yes"
    (the trailing dialog's Submit is fine); STOP and ask on anything unlike the guide or marked "(not in the guide yet)".
  - `quantman.jsx qubitSheet(strategy, name, today)` = the sheet in the guide's template: RUN NAME · DATES (DD-Mon-YYYY + how to click; an end
    later than today − 31 days → "the latest day allowed") · INSTRUMENT · KEEP DEFAULT "Current" · INDICATORS (`QB`: search word → option → which
    row, Qubit's field names: Keltner Length / Atr Length / Multiplier, Aroon / Williams R (2nd option) / CCI / Fisher / RSI Period, CPR (2nd,
    Category / Time Frame / Narrow / Wide, no interval), MRC Period / Inner / Outer / Filter Type, Chandelier Atr Period / Atr Multiplier / Use
    Close Price; the interval as a select value) · ENTRY / EXIT rows `left | operator value | right` (`QB_OUT` labels: Keltner Upper / Basis /
    Lower, "Aroon Oscillator", CPR "R 1", MRC Mean / "R 1", Fisher / Trigger, Chandelier Long Stop; Time Of Day + "type 143000"; the join before
    the row) · LEG line (Spot Based ATM / ITM n, Premium near / lesser / greater + value, SL % / ₹ / Pts, Trailing X / Y) · targets ·
    adjustments · FEATURES · EXPIRY (Start / End Hour + Minute, Max Transactions) · NOTE (Lens-only: next-open fills, no 09:15 entry when trading
    from ≤ 09:16, slippage) · `SUBMIT: no`. Anything else (other indicator types, Math / Previous value / Signal, futures fields, pairs, re-entry,
    book profit, adjustments, positional) is in Lens's words + "(not in the guide yet)". "Premium lesser / greater" for at-or-below / at-or-above
    is a reading of the guide's option names — confirm with the next GUIDE UPDATE.
  - `buildPrompt(name, sheet, lens)`: the rules, the guide, a FAST ORDER, the sheet, WHEN DONE (checks, differences, Lens's numbers if submitted,
    GUIDE UPDATE). `LEARN_PROMPT` ("Teach Claude new screens") now learns only what the guide lacks (listed) and asks for a "GUIDE UPDATE:".
  - The visible steps lost "Candle type" and the Advanced options block (only Daily targets remain).
  - Checked: the sheet built for all 184 saved quants (0 errors, no undefined / NaN); scratchpad `qbs/` (esbuild + node), `qm_claude_ui2.py`
    (24 checks on a test user's copy of Q550: guide v1, every sheet line, SUBMIT: no, teach prompt, phone, console — all pass). lens-web rebuilt.

- **2026-12-14, owner after filling the big BN PE pair quant:** "could not find any difference … the run took almost 100 screenshots just to fill
  the data … is it possible to know the location from the HTML?" and "only the Copy for Claude, one button is enough". Done: the "Teach Claude"
  button and `LEARN_PROMPT` removed (only Copy for Claude, Copy all and the per-value copy icons remain). The fix for the screenshots = a ONE-TIME
  knowledge-base prompt `docs/qubit-kb-prompt.md` (the owner pastes it into Claude in Chrome): Claude studies Qubit's HTML with JavaScript (no
  screenshots), writes and tests `window.QF` (dates, name, instrument, feature, indicator, conditions, leg, targets, daily, expiry, adjustment,
  read — the API is fixed in that prompt) and catalogues every indicator type's search word / option / fields / outputs; it replies
  "QUBIT KNOWLEDGE BASE". **Claude Code's next job when the owner pastes it:** store the library + catalogue in `quantman-guide.js`, and make
  Copy for Claude = install the library (one JavaScript call) + the quant as `QF` calls generated from the strategy (`qubitSheet` → calls,
  `QB` / `QB_OUT` filled from the catalogue) + `QF.read()` compared with the expected text; screenshots only on an error.

- **2026-12-14, v2: Copy for Claude = a fill program + the quant as a plan** (owner pasted Claude in Chrome's "QUBIT FILL — WHAT WAS LEARNED"
  report of the BN 3N pair fill instead of running the KB prompt: "next time no 100 screenshots … use the HTML … speed, quality, very very less
  token usage … bring it in the copy for claude button"). The KB prompt stays as an option; v2 is built from that report.
  - `frontend/src/qubit-qf.js` = `window.QF` (an IIFE, never run inside Lens). `quantman-guide.js` imports it as `./qubit-qf.js?min` — the
    `minText` plugin in `vite.config.js` minifies it with esbuild at build time and exports the text. API: `QF.load(plan)` → "QF ready: N
    steps"; `await QF.next(ms = 20000)` runs as many steps as fit and answers short lines ("ok …", "MANUAL step n …", "ERROR step n …",
    "ALL DONE"); `QF.done()` (after a hand step), `QF.go(n)`, `QF.at()`, `QF.check()` (indicator names missing from the cards + the Case text).
    Never returns input values (the extension blocks them). Facts it relies on (from the owner's report): React boxes = native value setter +
    input event + blur; selects = setter + change; searchable boxes ("Select an option...") = mousedown/click, type, click the `[role=option]`
    with exactly that text; act on the last VISIBLE dialog, wait for it to close; dates through Custom → month / year selects → the day cell
    `aria-label "Choose Tuesday, January 18th, 2022"`, the end cut to the latest allowed day; pair = Advanced + count select 1/2/3 + "Search..."
    boxes; leg-row select VALUES (`future`/`option`, `1-weekly` …, `EquityBasedStrikeIndex-`, `PremiumBased-Nearest/-GreaterThan/-LesserThan`,
    strike −30 … 30, Item 0 / 1, `Percent-self` …), CE/PE and Buy/Sell toggles, the premium in "Strike Index"; trailing "+ Add" dialog X / Y +
    its own Submit (the only Submit `clk` allows — Submit / Deploy / Live / Paper trade / Delete are refused); adjustments: "Edit signal" buttons
    in order entry, exit, one per adjustment; "Add/Modify Leg" → OpenLeg / CloseLeg. **An opened leg's number is read from the page** (Qubit
    skipped a number in the owner's fill): the plan writes it `{Ln}` and `QF.legmap` resolves it in later conditions / closes; the open row is
    found again as the new "Delete Leg n" row (React may draw it again after the choice). A searchable box not finding its option types the
    first word and lists what the list offers in the ERROR, so Claude can fix it without a screenshot. Waits are condition-based (no fixed sleeps
    beyond 30 – 150 ms).
  - `quantman.jsx qubitPlan(strategy, name)` → `{plan, notes, pair}` (replaced `qubitSheet`): `Q_IND` (Lens type → option text, search word,
    fields, select values, output labels, has interval — ADX "Adx / adx+dmi / adx-dmi", Bollinger "Upper / Middle / Lower Bollinger Band",
    CPR "R 1" … "Is Wide" with basis + category (classic → traditional), MRC, MACD, TII, Chandelier, yesterday / CandleAt, Keltner, Aroon, Williams
    R, FT, EMA / SMA / WMA / HMA — the last ones' option texts are guesses until a fill confirms them); `Q_SEEN_NAME` (VWAP, Stochastic, Half Trend,
    Donchian, Last N …) → a MANUAL step with the option text; Math split per sign; Previous value / "ago" → "PV (Previous Value)" (n ≤ 5);
    Previous Candle for shift 1; booleans (CPR wide, Signal, Already Exited …) → `equalTo` True / False; Book Profit, re-entry, Indicator-based
    strike, targets, daily targets, positional → MANUAL items; notes for next_open fills, a 09:15 start without signal_0915, slippage, > 2
    scripts, > 1 case. Ichimoku outputs not seen yet (its rows ERROR with the list's options).
  - `quantman-guide.js buildPrompt(name, {plan, notes, pair}, lens)`: title · RULES (only /runs/new; never Live / Deploy / Paper / settings /
    other runs; no main Submit unless the last line says "SUBMIT: yes"; no screenshots / zooms / whole-page read_page — at most one for a
    failed step; STOP and ask when unsure or the same error twice) · HOW 1 – 5 · Lens numbers (only if Submit was pressed) · NOTES · pair = 10
    credits · the js block `${LIB}\nQF.load(plan)` · HELP for MANUAL steps (`QM_GUIDE` v2) · `SUBMIT: no`. Pop-up: Copy for Claude, Copy all,
    the copy icons, `#qm-guide-on` "Screen guide v2". BN 3N prompt 27.9 K characters (program + plan 24 K); all quants median 23 K, max 31 K.
  - **Checked:** all 184 saved quants build a plan and `QF.load` answers "ready" (scratchpad `qbs/all3.jsx` → `b3.cjs` with the `?min` plugin →
    `node all3.mjs all.json [id out]`; 69 have MANUAL items). A stand-in Qubit page built ONLY from the report's facts (`qbs/mock.jsx`, React,
    `mockbuild.cjs` → `m<id>/`, `mockrun.py <dir> [--go-on]`, `mockverify.py`; it even skips a leg number in adjustment 2): BN 3N (Q193) filled
    to "ALL DONE" in 6 `QF.next` calls, 106 s, every indicator / field / select / Math / PV / Signal, 28 entry rows, the leg, 3 adjustments (the
    opened leg became 4, later rows and the close used 4), dates, name, pair, features, trading window — 0 differences; Q550 31 s, 2 calls, 0
    missing. `qm_claude_ui2.py` (the real Lens pop-up on a test user's copy of Q550: v2 text, plan, then the COPIED program run on the stand-in
    page to ALL DONE, Submit never pressed, phone, console) — all pass. lens-web rebuilt. **Not yet run on the real Qubit** — the owner's first
    run will show what the stand-in got wrong; Claude replies with a "GUIDE UPDATE:" → merge into `Q_IND` / `qubit-qf.js` / `QM_GUIDE`.
  - **First real run (2026-12-14):** stopped at step 1 — Qubit's Backtest Duration box shows start / "To" / end as SEPARATE pieces, and the
    extension's javascript tool failed twice when clicking the duration menu → Custom by script (no Start / End boxes appeared). Owner: "Qubit
    historical data always 1 month back … add 1 more for the buffer". Now: (1) `quantman.jsx qubitEnd(to, today)` cuts the end to today − 1
    month − 3 days (Qubit's latest allowed on 14 Dec was 12 Nov = −2 days; + 1 day buffer), moved off a weekend; a NOTE says so, the pop-up's
    End date shows it, and the Lens numbers line says Lens ran further ("compare roughly"); (2) the dates are the LAST step and a MANUAL step
    ("use the extension's own clicks, not JavaScript": box → Custom → Start / End → Apply; greyed out = the latest allowed); `QF.dates` only
    reads the box (pieces joined) and passes when it already shows the plan's dates; `QF.check()` starts with "DATES shown: … (plan …)"; HELP
    has a Dates line. The stand-in page now draws the box in 3 pieces. `qm_claude_ui2.py` all pass; 184 quants 0 bad.
  - **Second real run (2026-12-14): stopped at step 4, "the Add Indicator dialog did not open" while it was open.** Qubit's dialogs are
    `div.fade.add-indicator-modal.modal.show` (`role=dialog`, `position: fixed`) — `offsetParent` is null for a fixed element, so `vis()`
    called the open dialog hidden. `vis` = offsetParent OR `getClientRects().length > 0`. The stand-in page's `Dialog` is now built the same way
    (fixed `.modal.show` + `.modal-dialog`): the old check stops at step 4 there exactly as on Qubit, the new one fills BN 3N (0 differences)
    and Q550. Qubit's Indicator Type input is linked to its label by `<label for>` (`input.labels` = "Indicator Type") — already read by `lab()`.
    To carry on after this fix: run the new Copy for Claude code block, then `await QF.go(4)` (steps 1 – 3 were done).
  - **Third real run (2026-12-14, the owner's copy-38 "Bn Ce Copy …"): filled, with 4 GUIDE UPDATE facts** (all now in the stand-in page too;
    the unchanged filler failed there exactly so, the new one fills BN 3N (0 differences), Q550 and Q185 to the dates step):
    (1) adjustment "Close" left the leg list EMPTY — Qubit draws the row again after Close is chosen, the old code set the leg on the detached
    copy and said ok. `QF.action` now finds the NEW leg list in the page (`closeSels`: a select whose options end "Leg n", options text
    "Case 1 Leg 1"), picks by text, re-checks it stayed; `QF.check()` adds "ADJUSTMENT legs to close not chosen: n". (2) one instrument → Fields
    are "Equity" | "Future" | "INDIAVIX" (a pair keeps "Future Item n") — `fieldOf`. (3) PV's Indicator Name lists indicator NAMES only ("Macd",
    then Math shows "PV MACD Macd Histogram") — `pvSrc`. (4) the leg's trailing button reads "Add" (dialog: Book Profit, X %, Y %, Clear All,
    Submit) — found by /^\+?\s*Add$/ in the row, or the X : / Y : box to edit. Dates help: the menu (Last week … Custom), calendars with
    month "Jan"…"Dec" / year selects, boxes DD-MM-YYYY. `QM_GUIDE` v3. 184 quants 0 bad; `qm_claude_ui2.py` all pass; lens-web rebuilt.
    Note: a pasted Qubit page source carries the owner's broker sign-in details (token, API key / secret) — never copy them anywhere.


## Q550 vs Quantman (2026-12-13, no code changed)
Owner: "why this quant is not match" — Quantman's "NIFTY CE Buy Intraday Template Stop Loss 13 Exit Level RSI 7 5 Min", 10 Dec 2021 – 12 Nov 2026,
149 trades ₹1,55,090; Lens Q550 run 1064 (to 10 Dec 2026) 129 trades ₹1,74,375.5. Scratchpad: `cmp550.py` (trade match), `diag550.py` (each
condition at a minute), `var550*.py` (variants, one-off container on the real blocks).
- Settings identical (the Lens indicator *names* are stale labels from a template — "Aroon 14 (15 min)" is period 30, etc.; Quantman's are the same).
- Up to 11 Nov 2026: 111 entries in the same minute, 98 identical in everything; 32 Quantman-only, 13 Lens-only; Lens's 5 trades after Quantman's
  end date = ₹10,617.75. Warm-up was not late (run began 10 Dec 2021).
- Quantman-only entries by the condition Lens reads false: **Aroon oscillator exactly 50** vs "Is Above 50" — 14 (TradingView's formula, tie
  rule newest / oldest makes no difference, no floating-point form puts most of them above 50); **MRC 200 · 1 hour close below R1** — 9, all
  Dec 2021 – Mar 2022 (Lens's R1 600 – 900 points above the price: Quantman's channel still warming up from the backtest start; an RMA started
  at 0 near the start recovers 7 of 10 early trades but adds Lens-only ones — Quantman's exact start not known); Williams %R 15 · 1 min just
  under −20 (−20.3 … −26) — 5; Aroon far off (one extreme a few points different in the data) — 4; CPR R1 by 0.4 pt, Keltner by 0.17 pt, MRC
  by 22 pt — 3; all true in Lens but Lens was in another trade that day — 3.
- Variant results (to 12 Nov 2026): Aroon "≥ 50" → identical 98 → 110, Quantman-only 38 → 26, Lens-only 13 → 15 (12 of the 14 new entries are
  Quantman's); every Is Above / Is Below inclusive → 111 / 25 / 17. Exits that differ: Chandelier long stop within 0.15 – 7 points, RSI 60.08.
- Not changed: the comparison rule waits for the owner (it touches every quant, Rust `cond.rs` + `sim.Run._term`, and Lens Live); gate = all
  Quantman comparisons (`qm_compare` copy-1 / copy-2, copy-38, BN 3N, Q550).
- Lens to 12 Nov 2026 (same dates as Quantman): 124 trades ₹1,63,757.75. Its 13 Lens-only trades (₹48,061 together, scratchpad `lensonly550.py`):
  5 because Quantman was already in a trade it entered a candle earlier (2 of those from the Aroon = 50 rule, 3 data), 2 Lens entered earlier
  the same day (Williams %R −19.885 vs −20; 1-min price 12.8 pt over CPR R1), 6 days Quantman had no trade with a condition just passed in Lens
  (Keltner upper by 0.005 / 1.8 / 2.0 / 12 pt, CPR R1 by 9.6 pt, Williams %R −18.8 with Keltner by 19 pt).
- Gate for "an equal value passes Is Above / Is Below" (scratchpad `incl/`: `incl_patch.py` rewrites the normalized ops — INCL=all / notime / off,
  `run_incl.sh`; a first run's "off" was wrongly inclusive too — fixed). **Not a general Quantman rule:** copy-38, BN 3N, SX CE unchanged; banknifty
  copy-1 and copy-2 gain one trade Quantman did not take (24 Feb 2021 11:06: the 3-min close exactly equal to the Bollinger upper band — Quantman
  stayed out, so strict there); NF CE BUY gains a losing 24 Mar 2025 11:00 trade from "time below 11:00" read as ≤ (time stays strict). Only
  Q550's Aroon gains (+12 identical). So Quantman's Aroon itself must differ (its value above 50 where Lens's is exactly 50) — to find with one of
  Quantman's Aroon values at a minute (e.g. 28 Mar 2024 09:30, 5-min Aroon 14) or another Aroon quant's export. No engine change.
- **Built (owner 2026-12-13: "for the Aroon alone use equal = above … remaining indicators follow the same one"):** `strategy._aroon_equal`, run at
  the end of `normalize` on every entry / exit / adjustment condition (Signals inside too): a term whose op is "above" and that reads an Aroon output
  directly (either side) becomes "at_or_above". "Is Below", crosses and every other indicator stay strict; the saved quant is not changed (only
  the normalized copy), so backtests, the Optimizer (Rust sweep / kernel read op 2), the smart optimizer and Lens Live all follow it.
  Gates: `aroon_unit.py` (6) · the six older Quantman comparisons byte-identical to strict Lens (`incl/run_new.sh`, *.new.txt = *.off.txt) ·
  Q550 to 12 Nov 2026: 138 trades ₹1,61,502.25, identical 98 → 110, Quantman-only 38 → 26, Lens-only 13 → 15 · Q550 lean (Rust) run = full run,
  138 trades, same days and profit. Laptop: lens-api + lens-engine rebuilt 13 Dec 23:45; lens-live NOT restarted (gets it with the next deploy).
  A quant already run keeps its old result: Copy and edit → run to see the new one.
- Which other indicators sit exactly on a level (scratchpad `eqshare.py`, NIFTY 2024 – 2025, 5-min, share of minutes): Aroon osc 50 3.3 % /
  up 100 15 % (the Aroon rule covers every Aroon output) · TII 100 / 0 ~18 % each (80 / 20 / 50: never) · Stochastic RSI %K 100 / 0 ~3 % each
  (80 / 20: never) · Stochastic %K (smooth 1) and Williams %R at their ends 0.2 % · ROC / Momentum = 0 0.25 % · RSI, CCI, ADX, MACD, Fisher at
  usual levels: never. Price against price: close = previous close 0.5 – 0.7 %, Half Trend 0.45 %, last-N high / Donchian 0.1 – 0.3 %,
  Bollinger upper 0.1 % (Quantman strict there), SuperTrend never. Only Aroon has Quantman evidence for "equal passes"; the rest stay strict.


## 2026-12-14: the portfolio page — how the quants move together
Owner: "in the view portfolio after selecting multiple quants … more stats for the correlation — correlation between the strategies chosen,
identical trades count". `frontend/src/portfolio-corr.jsx` `CorrCard` (`#pf-corr`), under "What each quant brought" in `portfolio.jsx`'s `top`
(so the page's filters — illiquid, legs — apply). All in the browser from the trades on screen, nothing stored:
- **Correlation** per pair = Pearson of the daily P&L (a trade on the day it closed, `exit_day || day`; 0 on a day without a trade) over the days
  BOTH quants were run (`result.run_days` ∩; the traded days when a run has none) — the non-correlated finder's measure. Words: ≥ 0.7 move almost
  as one · ≥ 0.4 together · ≥ 0.15 slightly linked · > −0.15 independent · else opposite.
- **Identical trades** = the same day, entry minute, exit day + minute and the same contracts bought / sold (`instrument` + action, lots may
  differ), counted as a multiset per pair; **Same entry** = day + entry minute only. **Lost together** = of the first quant's losing days, those
  the second lost too. **Both traded** = days both had a trade.
- Shown: tiles (average correlation, most / least alike pair, identical trades = trades placed in 2+ quants and their share), a correlation
  matrix for 3+ quants (red = together, blue = opposite, grey = no link; text in the normal colour), plain-words lines beside it (`sayings`:
  the same trade placed twice, pairs ≥ 0.7, a high lost-together share, the quant that moves most on its own, the average a good mix or not),
  and the pairs table (sorted by correlation, scrolls at 360 px).
- Test: scratchpad `pf_corr_ui.py` (a test user with copies of Q185 twice, Q193, Q550: every pair's correlation and identical count = an
  independent Python working from the stored trades; the two copies 1.00 and 296 of 296 identical; matrix; phone width; console) — all pass.

## 2026-12-14: Fyers sign-in — a new app clears the old one, the admin page follows the sign-in, Check connection, Fyers' refresh switched off
Owner: "the automatic login was not working, it still holds the old local cred … after the Fyers sign-in the admin page still shows not
connected, I need to refresh … need a validate button after login".
- **A new app clears the old app's sign-ins** (`main.fyers_settings`): saving an App ID that differs, or a secret that differs (compared
  unsealed), clears token_enc / token_at / token_bad / refresh_enc / refresh_at / profile (+ auto_note / auto_at unless a mode or PIN is being
  saved) and answers `new_app: true` → the admin says "Saved — a new app: the old app's sign-ins were removed. Click Connect Fyers once."
  Saving the same values again changes nothing; the PIN stays.
- **Check connection** `POST /internal/admin/fyers/check` (hp_admin; Hyperplane allowlist `LENS_FYERS_POST` + "check"): no token → 409
  "Not connected — click Connect Fyers first"; else 2 calls — profile (stores it, clears token_bad) + one NIFTY day-candle request (10 days) →
  `{ok, profile, fyers_id, data, checked_at, message}` ("Working — signed in as X; market data answers …"). `fy.Offline` / `QuotaWait` are
  caught before `NotConnected` (Offline is a NotConnected) → "Fyers refused the sign-in … click Connect Fyers again" only for a real refusal.
- **The admin follows the sign-in** (`frontend/src/fyerslab.jsx`): after Connect it remembers token_at and reads the status every 3 s for up
  to 10 minutes (`#fl-wait` "Waiting for the Fyers sign-in in the other tab… this page updates by itself", Stop waiting), also on window focus
  / tab visible; a new token_at → "Fyers connected" + one automatic Check. `#fl-check` "Check connection" (when connected), result
  `#fl-check-res` (✓ green / ✗ amber + time). The callback page says to close the tab and that the admin turns Connected by itself.
- **Why the automatic sign-in failed** (fyers_calls, endpoint validate-refresh-token): every try from 12 Dec 2026 answered HTTP 400, code
  −16 "Refresh token API is currently disabled to comply with SEBI regulations." — Fyers has switched it off; no Lens change can bring it
  back. `fyers.auto_refresh` now writes `OFF_NOTE` "Fyers has switched off the automatic sign-in: "…" — click Connect Fyers each morning
  (tried again tomorrow)" and asks Fyers only once a day while that note stands (it was every 15 minutes: 29 – 43 failed calls a day); other
  failures still retry every 15 minutes. An ended token (Fyers' 15 days, Dhan's token) is reported once (`None` while its note stands) — it
  was printed "dhan sign-in: failed" every 5-second worker loop. Until Fyers turns it back on: one Connect each morning (the sign-in lasts until 06:30 the next day).
- Tests (scratchpad, rolled back inside lens-api): `fy_newapp_unit.py`, `fy_check_unit.py`, `fy_off_unit.py` (4); `fy_connect_ui.py`
  (the admin page: waits, turns Connected by itself in ~1.3 s, checks once, Check button, focus reload). Laptop lens-api, lens-worker and
  Hyperplane api + web rebuilt.

## 2026-12-14: genetic mutation fell back to Python on Q636 — a flipped Exit time term (fixed)
- Owner (O1187, Q636 genetic mutation at ~800 a minute instead of thousands a second): "why my mutation slowed down … close that one, investigate
  and rerun with the rust". The engine log: "the Python search runs — the Rust search its check … found a difference (sample 0)".
- Cause (`gmplan.py` term catalogue): the mutation offers each of the owner's own terms as it is and FLIPPED. The flipped term's Rust program
  took the raw word (`FLIP["below"]` = "above") into the NORMALIZED program — but in Exit when, normalize reads a time of day to the second
  (`strategy._clock_seconds`: "above T" → "at_or_above", acts from minute T). Q636's Exit has "time of day is below 14:15"; flipped, Rust read
  "above 14:15" (from 14:16) while the Python engine read "at or above" (from 14:15). One of the 40 check samples carried it → the whole
  search ran on Python. Proved by running the term both ways: Rust = Python with op "above" exactly (₹14,812.5, 4,026 trades).
- Fix: the flipped term goes through `_clock_seconds` on the Exit side before its op is packed (a deep copy; the template is untouched). The
  decode (`to_quant`) already flips the raw word and normalizes, so both sides now read the same.
- Found by the same gate: the Rust search's own limits (`gmsearch.rs ok`) still had the old trailing rule (Y ≤ 0.75 X, no floors) after the
  13 Dec rule (auto `REAL_RATIO` 0.6, option legs X ≥ `REAL_X` 15, Y ≥ `REAL_Y` 5) — Python refused such quants, Rust kept them in the hall
  ("hall n: unrealistic trailing" in gm_search.py), so a result could break the owner's live rule. Now gmplan passes the rule's numbers per
  trailing pair (7 floats a pair: X, Y, the owner's X, Y, ratio, min X, min Y — 0 floors on a non-option leg); the owner's own pair always
  passes, as in Python. Core VERSION 21 (an image before it → the Python engine).
- And the one O1187 actually hit (its own request: aim "remove the fade", seed 29 — `gm_o1187.py` runs the live path's `P.check(40, 29)`): the
  rows were identical but the fitness differed by 0.002 / 0.004 on 7 of 40. Q636 came from an earlier mutation, so two of its own Math items
  are still marked `built` (nf17150 1 operation, nf20600 2). Python's `built_ops` charged them 0.002 an operation; Rust charges only the
  formulas THIS search makes (kind-2 terms). Python now skips the quant's own ids (`GenMut.own_ids`, `built_ops(s, own)`) — the rule is
  "a formula the search built", and the owner's own formulas should not be pushed out. New formulas never take an own id (gmplan `have`).
  After: `gm_o1187.py` CHECK True, 0 of 40 differ.
- Checked: scratchpad `gm_q636.py` 40 / 40 and 200 / 200 (another seed) random genomes Rust = Python bit for bit (was 39 / 40);
  `gm_q636b.py` / `gm_q636c.py` (the bisect and the op-by-op proof); `gm_gate7.sh` (gm_gate6 on the image's own core v20).

## 2026-12-14: the first real Flattrade Live test (server, 09:45) — what failed and the fixes (`live/brokercheck.py`)
- Owner's run: read ✓, the far BUY placed / read back / price + quantity modified / cancelled ✓, refusals ✓, burst ✓ (8 a second), flat at the
  end ✓. Four ✗ and a stop — none of them a fault in placing or cancelling orders:
  1. **N11 / N12** "a second cancel / a modify of the cancelled order was accepted": real Flattrade answers "Ok" to the request (the stand-in
     and the test expected a refusal). Now judged by the book read back: still cancelled, same quantity and price = ✓ ("taken by the broker,
     but nothing changed"); changed = ✗ + guard. The modify is now 1 lot at another price (was 2 lots).
  2. **N14 – N16** the BUY stop-limit REJECTED: its limit ₹20.80 × 65 = ₹1,352 against ₹881.70 free (a BUY's limit × quantity is blocked when
     placed; the plain far buy needed ₹322). N15 / N16 only followed from it. Now: not enough free → a note "Stop-limit skipped — needs about ₹…"
     (nothing sent); a rejection shows the broker's reason (`rejreason`) on the line and the trigger move / cancel lines are left out (an
     open stop-limit with another trigger is cancelled).
  3. **Real part stopped**: the picker took the dearest contract under ₹800 a lot (₹799.50) and the check wants 15 % room (₹919.42 > ₹881.70).
     Now the picker is asked for at most min(₹800, free ÷ 1.15) a lot (`contract(hi=)`, `main._lt_run`).
  - Algo ID (owner, same day: "I don't have the algo id … it is only for above 10 orders"): SEBI's retail-algo framework needs an
    exchange-registered algo (and its ID) only above 10 orders a second; Lens keeps to 8 (`OPS`), and nothing in Lens ever required it
    (noren sends `algo_id` only when saved; today's orders went through without one). The test note (R5) and the Brokers form's help
    (`accounts.py`) now say it is optional — leave it empty unless the broker issues one. To confirm with Flattrade if they ever ask.
- Test: `backend/tests/live/livetest_unit.py` ALL PASSED, + case 6 (a broker that takes a second cancel / modify with "Ok"; ₹881.70 → stop-limit
  skipped, no failure) and case 7 (₹881.70 → the contract asked for ≤ ₹766.70 a lot, real part done). Laptop only — the server runs it after
  the owner's next deploy (lens-api).
- **Second real run (10:30, after the fixes): all ✓ but B1.4 "The target is NOT resting at the broker"** (no alert: `place` returned an order
  number, so the refusal came after — not open in the book). Most likely Flattrade's risk check: the stop (SELL SL-LMT 65) already covers the
  65 held, so a second SELL 65 (the target) reads as a new short option sale needing margin. To confirm with the reason in Flattrade's order
  book. Money is safe either way: the tick watcher's target touch → `execute.chase` → `Desk.ensure_out` exits the leg itself after 3 s while
  the stop rests. The line now shows the book's status + `rejreason` (`B{i}.4`). The stand-in accepts both orders (it has no margin check).
  Proposed (owner to decide): with a broker stop resting for the whole quantity, do not send the target — Lens watches it (as now on a refusal).
- **Confirmed (owner ran a read of Flattrade's order book on the server):** the target `…:tp.0` SELL LMT 65 at ₹17.40 = REJECTED
  "RED:Margin Shortfall:INR 184936.49 Available:INR 881.70" — the target beside the resting stop is a new short option sale to the broker's
  risk check; with that margin there, a gap through both could fill both (an accidental short). **Fixed (owner's choice):** `Desk.protect`
  sends the target only when no stop rests for the leg — otherwise `L.tp_level` is kept and Lens watches it; `execute.on_ticks` now decides
  per level: the touched level's own order rests → chase (as before); none → `exit_leg` at once (a watched target no longer waits 3 s for an
  order that was never sent; a refused stop is also taken out at once). `tp_with_sl` (not a screen setting) = the old way, kept for the
  regression's cases (scenarios `S`). Live test B{i}.4: "Target … watched by Lens while the stop rests" = ✓.
- Tests: `tests/live/run.py` 1,040 cases (52 scenarios incl. new E52 "the default: stop rests, target watched") all pass, every money rule kept;
  `livetest_unit` ALL PASSED (no target order sent, the line ✓); new `tests/live/exec_ticks_unit.py` 9 (touched target / stop × what rests,
  trailing, closed leg). Server: needs `deploy.sh` + `lens/deploy/deploy.sh --live` (lens-live runs execute.py / orders.py).
- **Third real run (11:29, after the deploy): stopped "No live price for NIFTY 15 Dec 26300 CE".** The picker takes a contract whose price is
  ≤ 10 s old (`hub.snapshot` age = seconds since its last tick); a far contract with a 9-second-old price had none fresh a moment later. Now
  `_lt_contract` prefers contracts that traded in the last 3 s (then the dearest under the cap), and `LiveTest.fresh` waits up to ~10 s
  for a fresh price before stopping. `livetest_unit` case 8 (3 reads without a price → waits, finishes). lens-api only (no --live needed).
- **Fourth real run (11:39): PASSED — 45 ✓ · 0 ✗ · 3 notes** (no Algo ID, stop-limit skipped for funds ₹875, trips −₹9.75 before charges).
  3 trips on NIFTY 15 Dec 26300 CE: filled 65 / 65, broker position +65, stop SL-LMT resting, target watched by Lens, trail modified and read
  back at the broker, exit sold, stop cancelled, nothing left. What this does NOT prove (told the owner): sell legs and their margin,
  multi-leg / straddles, positional overnight, MCX / BFO / stock options, a stop actually triggered at the broker, a lens-live restart
  mid-trade, a whole day of a quant's own signals. Advice given: paper mode first on the chosen quant, then 1 lot live with enough money.

## 2026-12-14: a deployment started mid-session trades only from that minute; the LIVE CHECK quants
- **Found while building the owner's test quant (before its first live run):** a deployment's first step ran the engine over the whole day
  and its `seen` set was empty, so every decision of the day was "new". Started at 12:00, Live would have bought and sold the morning's
  finished trades and entered the open one hours late; Paper counted the morning's trades against the day's maximum (the always-true test
  quant had used its 5 by 10:00). `paper.from_deploy(s, started_at, today)` (called in `Deployment.__init__`): when `started_at` (set at
  Deploy and at Start) is today, the strategy's `options.start` = max(its own, the session minute it started in) → the first signal is that
  minute's close, filled the next minute. A positional trade held from an earlier day is unchanged; a lens-live restart keeps the same
  start (started_at does not change). Test `backend/tests/live/deploy_start_unit.py` (rule + the engine on the last stored NIFTY day:
  deployed 12:00 → entries 12:01 …, 5 trades). Live regression 1,040 / 1,040, livetest_unit, exec_ticks_unit pass. Needs lens-live restarted
  (`--live`).
- **`deploy/live_check_quants.py`** (run once on the server: `docker compose exec -T lens-api python - < deploy/live_check_quants.py`) adds,
  for the Lens user who owns the Flattrade account, folder LIVE CHECK: "LIVE CHECK - all exits" (Paper + Live: NIFTY nearest weekly,
  always-true entry, 2 BUY legs CE / PE premium AT OR BELOW ₹6 — SL 10 / 12 %, TP 10 %, trails 5·3 / 4·2, re-entry after SL —, adjustments
  close leg 2 at +6 % / open leg 3 when leg 2 is out, Exit when 6 minutes after leg 2, trade SL ₹60, day SL ₹300, 5 trades a day) and
  "LIVE CHECK - sell legs (paper only)" (sold legs ≤ ₹20). "Nearest ₹5" was rejected: early in an expiry week no ₹5 option lies inside the
  ±20 strikes and the nearest was ₹30 – 58 (₹6,750 for two legs); "at or below" never exceeds the cap — no option that cheap = no trade.
  Backtest 1 – 11 Dec: 30 trades on 6 days, every path fired (SL 16, TP 20, trailing hit 5, re-entries 10, adjustment legs 13, Exit when,
  trade SL). After the test the owner must STOP both deployments, or they trade again the next day.

## 2026-12-14: the runaway exit at Flattrade (~1,000 orders) — what happened, the safety layer, the random regression
**What happened (server, 12:08 – 13:38 IST).** "LIVE CHECK - sell legs (paper only)" (deployment 58) was deployed LIVE on the Flattrade account.
At 12:09 both sell legs entered on paper; one live sell was refused for margin → `squareoff_on_fail` → `desk.exit` on the leg that had filled.
The owner had closed that position by hand at Flattrade, so each exit BUY opened a NEW long and was refused for margin ("RED:Margin Shortfall").
The old `Desk.exit` (`while L.qty > 0`, the position read once, no limit on tries) sent a refused order every second for ~45 minutes. Nothing
stopped it: the loop lived inside `_enter_trade`, so stopping / deleting the deployment did not end it; the desk kept the account's token in
memory, so removing the account did not either; on the broker's logout the pacer signed in again by itself (`relogin`); a new API secret does
not end a running session. I stopped lens-live, lens-api and lens-login on the server over SSH at 13:38 (owner's request) and set live
deployment 57 to stopped. `live_orders.account_id` was `ON DELETE CASCADE`, so removing account 25 deleted its whole order log (later inserts
failed the foreign key silently) — only Flattrade's own order book has the orders.

**The safety layer (`live/orders.py`, header "SAFETY LIMITS"):**
- Per account `halt` (kept in `live_accounts.public.halted`; only the owner's Resume clears it): the broker refused `MAX_REFUSED_IN_ROW` 3
  orders in a row · more than `MAX_NEW_PER_MIN` 30 new orders a minute or `MAX_NEW_PER_DAY` 300 a day · the broker's session ended (never signs
  in again by itself — `Desk(relogin=None)`) · the account removed / Stop all orders · an order's answer lost while the book cannot be read.
  While halted no new order and no modify leaves (queued ones are dropped by the pacer); cancels still go; open entries are cancelled.
- `paused` = signed out in Lens (lifts by itself on the next sign-in). `forget(dep)` = a stopped / deleted deployment's legs send nothing.
  `guard_accounts` (paper.py, every 2 s) follows each account row: removed → halted, flag set / cleared → halt / resume, signed out → paused.
- Per leg: at most `MAX_NEW_PER_LEG` 40 new orders an entry, then `stuck`. Exits are bounded: the position is read FIRST and before every
  try (closed by hand → no order), ≤ exit_retries + 1 tries, two refusals → stop; when Lens stops for a leg it says so and puts the stop back
  only for what the account still holds.
- **Lost answers** (found by the random regression): a new order whose answer never came is looked for by its tag (3 reads ~0.4 s apart,
  `_find_tag` — only that order is added, as placed, so the next refresh reports its fills). Read twice without it → it never reached the broker
  ("not sent"). Book unreadable → the account halts and the leg is **in doubt** (`Leg.doubt`: no new entry for it); every later book read
  resolves it (`_resolve_lost`): found → adopted (a stop / target joins the leg's protection, an entry / exit is cancelled if still working
  and its fill counted into the leg — `adopt`, `_count_adopted`, `on_adopted` → `Exec.adopted`, which squares off an entry of a trade that was
  not taken) — or not there twice → forgotten. Before the fix an entry whose answer was lost with the book unreadable raised out of `_enter`
  and forgot what had already filled; the next entry signal then doubled the position (chaos seed 23: −130 for a 65 leg).
- Every entry / exit / fix waits for and cancels the slices it placed even when a later slice failed (before, a failed slice left the earlier
  ones working and uncounted); an order that cannot be cancelled is counted later (adopted) and blocks a new entry (entry) or a second exit
  order beside it (exit). `_cancel` and `_cancel_entries` never raise (a background "Task exception was never retrieved" is gone).
- **The account held the other way** after Lens's own stop / target / exit filled and the owner had closed by hand meanwhile:
  `_check_other_way` reads the position and buys / sells back only what Lens closed (`_undo`, bounded) — unless another leg holds the same
  contract; when Lens cannot (stopped, positions unreadable) an alert names the contract and "the other way".
- **Checked again just before sending** (found by 5,000 random cases: 33 of 34 failures): a queued order, and every retry the pacer makes
  after a rate-limit answer, passes `Desk._gate` right before it leaves (`call(..., gate=)`, evaluated after the pacing sleep): account
  halted → `Halted`, deployment forgotten / leg dead → `Stopped`, plus the caller's own guard (a stop / target only while the leg still holds
  and no exit is working). Before, a retry queued before Stop all orders / a stopped deployment still went out up to a second later.
- **No stop / target while an exit works** (`protect` returns when `L.busy`, except the exit's own put-back): a repeated entry signal during
  an exit placed a target that then filled against an already-closed position (seed 2956: the account ended long 500).
- **One fix at a time per leg** (`_undo` under `L.fix_lock`, tags `fix{n}.{k}` unique per try): it reads the position first and buys / sells
  back only what is really held the other way (`min(extra, -have)`; flat or the right way → nothing). Two fixes at once used to send the
  same tag twice and overshoot.
- **A new entry first clears the earlier entry's leftovers**: open stops / targets of the leg are cancelled and waited for; one that filled
  meanwhile → the other-way check; one that cannot be cancelled → the entry is refused ("a stop / target of this leg's earlier entry is still
  at the broker"). A new entry is also refused while a fix runs or while the leg is in doubt.
- `live_orders.account_id` is nullable, `ON DELETE SET NULL` (a migration swaps the old CASCADE); removing an account stops its live
  deployments and logs the removal first. `keep_session` writes only its own keys of `public` (the halted flag is never lost).
- Brokers page: **Stop all orders** (`#bk-halt-{id}`, no confirmation) and, when stopped, a banner with **Resume orders…** (type RESUME).
  API `POST /api/brokers/{id}/halt`; test order and Live test refuse a halted account (409).

**Tests (`backend/tests/live/`):**
- `run.py` (written scenarios × Shoonya / Flattrade × 5 segments × buy / sell). E11 / E28 / E31 changed (a session end halts, never signs in
  again; an illiquid exit is bounded and the stop goes back). New E53 – E66 (the incident and every limit) and E67 – E70 (a lost answer with
  the book unreadable; part filled then no answer; closed by hand, then the resting stop fills — bought back; the same while stopped — named).
  E12 changed: a no-answer entry returns "not sent" (it used to raise). E45 / E46 changed: a halt / logout before the order leaves →
  nothing sent, the account halted (they expected an error to be raised). Invariants added: nothing sent after the halt; orders bounded; an
  opposite position is closed within 3 s or named in an alert when Lens cannot act.
- `chaos.py` — random sequences (seeded, repeatable: `--seed N --n 1`, `DUMP=1` prints the timeline; failures keep theirs in the JSON).
  6 – 40 events on 1 – 3 legs: entries, stops, trails, exits (two at once), price moves / gaps, closes by hand (also at the moment Lens's exit
  arrives), refusals, rate limits, lost answers, kill switch, margin refusals, an illiquid market, unreadable positions, logout / sign-in,
  Stop / Resume, a stopped deployment, position syncs, stop chases. Half the cases are "calm" (no account-wide stop) for longer stories.
  Checks per case: limit / SL-LMT only, ticks, lots / freeze, Algo ID, one order per tag, ≤ 10 actions a second, never more than a leg's
  quantity, the other-way rule above, nothing while halted (0.5 s grace) or after forget, ≤ one exit batch after a hand close, bounded, no hang.

## 2026-12-14 (evening): control of every live trade — Square off per leg / all, Close everything at the broker, the live page rebuilt
Owner: "no zombie triggers … all the workflow must be under control"; "square off on the broker also not working … check how many are
there, then ask me to close all"; "logs against each quant and each leg, an overall log with transaction numbers, search by date … the live
indicator calculations in a table … transactions a proper table".
- **Commands to lens-live** (`live_commands`: dep_id, kind, detail, status pending / working / done / failed, result): lens-api only inserts;
  lens-live's `commands()` (every 2 s, after `guard_accounts`) runs `do_commands`. `POST /api/live/deployments/{did}/square-leg` {txn, leg}
  → `Exec.square_leg(tno, k)` → `(done, words, rows)`: the leg's resting stop / target cancelled first, then a bounded exit (`desk.exit`,
  the position read first); paper = closed at the last price. The engine records the leg as event kind 5 "squared off by you" (core VERSION
  22, Rust R_MAN = 10; `sim.Run(live={(trade no, leg): [(minute, 5, px, …)]})`, acting at `max(minute, entry minute)`) so the backtest of
  the live day shows the same close. `GET …/commands/{cid}` = its state (the page polls it each second, ≤ 90 s).
- **Square off all** = the deployment's Stop with `by: "square off all"` (DeployAct.by; the stop event names who); the header button reads
  "Square off all (n)" when legs are open and its pop-up lists them.
- **Close everything at the broker** (Brokers → account → "Close everything…", `CloseAll` in brokers.jsx; replaces the old Square off all
  button — `/api/brokers/{aid}/squareoff` is still there, unused): `GET /api/brokers/{aid}/open` → positions, open orders, live deployments,
  halted, read time (shown as tiles + tables + "Read again"); typing CLOSE ALL → `POST …/closeall` {confirm: "CLOSE ALL"}: stops the
  account's live deployments, holds the account (halt), waits 3 s, then `live/flatten.py close_all`: cancels every open order first (a symbol
  whose order cannot be cancelled is skipped — never closed into a resting order), closes each position with LIMIT orders only (buffers 2 / 3 /
  5 % over 3 rounds, 8 s to fill, freeze-size slices), two refusals → that symbol is left, the session ending stops it; answer {steps,
  positions, orders, ok, stopped, halted} → the dialog shows each step and what is still open. Works while the account is halted (the only
  thing that does).
- **Live page** (`deploy.jsx` RunPage): tabs Overview · Indicators · Transactions · Log · Orders at the broker (live only), `?tab=`.
  Overview = price strip, tiles, Open positions table (Txn #, leg, instrument, side, qty, entry, since, last, stop now, target, open P&L, per
  row Log + Square off), Conditions now. Indicators = a table of every indicator (settings, output, now, before, change; "–" while the market
  is closed or not computed yet), searchable. Transactions = one row per leg (filters: #txn, dates, Open / Closed / Profit / Loss, order, CSV,
  Show more), a row opens the leg (its orders + its own log). Log (`GET /api/live/deployments/{did}/log`, transaction numbers from `_txn_map`)
  = search, From / To dates, kinds (Trades, Orders, Alerts, Controls), CSV; the same LogView per leg. Styles `.dp-*` in app.css.js.
- **Found by the random regression after the incident fixes** (chaos 20,000 cases, seed 10001: 19,998 pass): seed 20715 — `_protect_fill`
  looped over `self.legs` across awaits ("dictionary changed size during iteration"; now `list(...)`, the same in `execute.recover`'s
  `run._trs`); seed 20697 — closed by hand while positions were unreadable, then the resting stop filled unseen after the session ended:
  the exit's give-up alert now says the stop / target may still be at the broker or already filled, cancel it there first and check the
  account does not hold it the other way.
- **Tests:** `tests/live/control_unit.py` (new, 27 checks: `flatten.close_all` on the simulated exchange with a virtual clock — long / short,
  cancel first, a stuck order, part fills, refusals, session ended, no last price, freeze 50, nothing open, 400 random books; `square_leg`'s
  branches), written regression 1,400 / 1,400, `livetest_unit`, `exec_ticks_unit`, `deploy_start_unit`, Rust = Python for kind 5 on Q185
  (36 trades), chaos 20,000 seed 30001 on all fixes: **20,000 passed, 0 failed** (459,950 events, 68,182 orders at the stand-in, the
  account stopped in 4,184 cases, 13 opposite positions Lens could not close — each named in an alert).

## 2026-12-14 (evening): the genetic search fell back to Python again (O1195) — Python 3.12's `sum()`
O1195 (corrfind, Q639 BANKNIFTY) ran on Python: "check … found a difference (sample 5)". The rows were identical; the score J differed in the
last bit. Python 3.12's builtin `sum()` adds plain Python floats with Neumaier compensation (exactly rounded-ish) but numpy float64s
straight; goals capped at ±1 become plain floats, so a mixed list summed differently from Rust's straight addition. `auto.J` now adds in a
plain loop (`j += w * x`, in order) like Rust. `gmplan.GmPlan.check` on O1195's seed: 0 of 40 and 0 of 300 differ. Never use the builtin
`sum()` on numbers Rust must reproduce.

## 2026-12-14 (evening): "LIVE CHECK - Crude oil, 1 trade a day" (`deploy/live_check_crude.py`)
Owner: "I hit the kill switch only for the NSE F&O — create one more live run for the crude oil … per day 1 trade". Crude Oil Mini (CRUDEOILM,
10 a lot), the near monthly CALL **2 strikes out of the money** (not by premium: live Lens streams MCX options only ATM ± `MCX_WIDTH` 5, and
"≤ ₹60" was 7 – 21 strikes out in Dec 2026 — it would never have traded live), 1 lot buy, SL 10 % (rests at the broker), TP 10 % (Lens),
trail 5 / 3, Exit 6 minutes after the entry, 1 trade a day, day SL ₹300, 09:05 – 23:15. Backtest 1 – 10 Dec 2026: 8 trades, one a day,
entry ₹121 – 270 a barrel (₹1,210 – 2,700 a lot). The owner is found by the other LIVE CHECK quants (else Flattrade, else live deployments);
`DRY=1` checks without adding; it queues its backtest. Run on the server:
`cd ~/hyperplane/lens && docker compose exec -T lens-api python - < deploy/live_check_crude.py`.

## 2026-12-14 (night): the crude live test at Flattrade — an exit on hold now waits with its stop kept
Server, Flattrade MCX, Q593 (CRUDEOILM 16 Dec 7300 CE, 10 qty). **Live A** (deployment 61): entry filled ₹66.75, SL-LMT rested at
the broker, the stop filled AT THE BROKER ₹60.10, Lens saw the fill, flat ✓. **Live B** (62): Square off on the leg → stop cancelled,
exit limit filled ₹61.70, "squared off by you" ✓. **Live C** (63) found a bug: Stop all orders (hold) with a leg open, then the 6-minute
exit came. `Desk.exit` cancelled the resting stop FIRST, then could not send the exit (account held) — the position sat at Flattrade
with NO stop, and Resume did nothing (the engine's trade was already out). Closed by Brokers → Close everything (sold at the 2 % limit).
**Fix** (`live/orders.py`, `execute.py`, `paper.py`): after the position read and BEFORE cancelling the stop, if the account is held
or signed out (`Desk.blocked`) the exit stops there: `Leg.waits = why`, the stop stays at the broker, an alert "the exit … waits".
`Exec.exit_leg` puts it in `Desk.waiting` (leg key → the exit again); `Desk.resume()` and a sign-in again (`guard_accounts`) call
`Desk.kick_waiting()`, which sends the waiting exits. Square off on a held leg answers "Not closed yet — … the square off goes out when
orders are resumed". Tests: E71 (hold, then the exit, then Resume) and E72 (signed out, then the exit, then signed in) — written
regression 1,440 / 1,440; control_unit, deploy_start, exec_ticks, livetest units; chaos seed 40001 5,000 / 5,000.
Seen, not changed: the funds shown for Flattrade are the overall cash (`Limits` without `seg`), not the commodity money (`seg: COM`);
paper records a stop at the crossing tick (₹61.00 for a ₹61.20 stop); `sll_buffer_pct` 0 = the stop's limit = its trigger.

## 2026-12-14 (night): entry orders at :59 / :00 / :01 — a per-deployment setting, entries only
Owner: "take the entry at XX:XX:59 … only the 0th entry must consider the :59, the previous indicators must follow the :00 close for the −1 to −n
look back … also the exact-backtest fast send … for the 59 entry or the 00 entry, also bring the 01 … only for the legs entry (main and adj legs),
not for the exit or adj exit — those at the 00 … for the time-of-day entries also: a second before, at the second and a second after".
- **Setting** `entry_at` (`paper.SETTINGS`, "59" / "00" / "01", default "00"). Deploy pop-up → **Entry timing** → "Place entry orders"
  (`#dp-entryat`, outside Order settings, applies to Paper too); run page tile "Entry orders" (`#dp-entryat-tile`). Only ENTRIES follow it: a
  trade's legs and an adjustment's new legs, also when the entry is made by the time of day. Exits, adjustment exits, stop loss / target /
  trail act on the finished candle (:00) or on ticks, always.
- **The loop** (`paper.run` → `minutes()` with `hub.DECIDE` = "close", the default): each minute m0 — prep at m0+45 (markets, desks), **peek**
  at m0+59 when any running deployment is "59", **close** at m0+60 + `LENS_CLOSE_MS` (default 50 ms) — `hub.flush()` + `hub.minute()`, every
  deployment steps; the orders task is created BEFORE `save` —, **late** at m0+61 when any is "01" (its entries were held back at close:
  `step(defer_in=True)`). `state.ms` = {phase, decided, at}. `LENS_DECIDE=59` keeps the old way (every candle frozen at :59).
- **:59 = the running candle for t only** (`hub.today(…, peek=True)`: minute t's row from `bars.current`, every earlier minute the finished
  candle). `Deployment.peek(t)` runs the day with that view and takes only the NEW ENTRIES due at t+1 (`decided_at59`: a trade's legs and
  opening adjustments' legs, not re-entries). What it decided is **pinned**: the entry / entry_nc booleans of the case and the opening
  adjustments' conditions at minute t (`Run(pins=)` → `Run._pin` on copies before the Rust kernel is built) and each entered leg's contract
  and raw price (`Run.pinned` in `open_leg`). Every later run on finished candles uses the pins, so an entry made at :59 is never lost,
  moved or entered again late. Pins are `live_events` kind 'pin' (loaded at a rebuild, `load_pins`). The :59 and :00 trades can differ
  from the backtest — the last second of the candle is not known at :59 (said in the (i)).
- **Tests:** `tests/live/entry59_unit.py` (engine: peek with pins → `decided_at59` → the :00 runs; never lost / moved, no late entry, the last
  run = what was logged, adjustment legs, contract flips) and `tests/live/entry59_replay.py` (the WHOLE live path through the hub: a stored
  NIFTY day as ticks, three Deployments 59 / 00 / 01 for an RSI quant and a time-of-day quant — '00' = the full-day backtest by `ekey`
  (a clock-made fill's price is fixed a minute later), '01' = '00' with entries at :01, '59' entries at :59 decided on the minute before,
  exits at :00, the last run = everything logged, the clock entries on the same minutes for all three). The replay sends open / high / low,
  then a price near the close at :58, the :59 decision, then the exact close — a first version sent the close after :59 so the :59
  candle always closed at its low and an RSI "crosses above" never fired (a test artefact, not a Lens bug). Browser: scratchpad
  `entryat_ui.py`. Regression 1,440 / 1,440, chaos seed 40002 5,000 / 5,000, control / deploy_start / exec_ticks / livetest units pass.
- **Timing, what is known:** before this, entries reached Flattrade 0.66 – 1.05 s after the minute (deployment 64: woke :00.400, placed
  :00.661, filled :00.812). The new loop wakes at :00.05 and starts the orders before saving; not yet measured live (needs the deploy).
  Flattrade's own answer to an order (~100 ms) cannot be made shorter by Lens.
- **Deployed 2026-12-14 ~22:43** (cbf75a0, owner's go; lens-live restarted flat). Live on Flattrade MCX, Q593 CRUDEOILM CE, 1 lot each:
  | test | dep | decided | Flattrade accepted | filled | result |
  |---|---|---|---|---|---|
  | :59 (deployed after :45 → no :59 build, entered at the close instead) | 67 | 22:45:00.529 | .739 | .913 ₹74.50 | TP ₹82.55, +₹80.5 |
  | :59 | 68 | 22:52:59.008 | :59.045 | :59.211 ₹61.75 | hold test below, +₹16.5 |
  | :01 | 69 | 23:02:01.008 | .088 | .252 ₹64.45 | closed by the owner by hand |
  | :00 | 70 | 23:10:00.062 | .140 | .271 ₹70.30 (signal 70.25) | end time ₹65.20, −₹51 |
  Before: accepted 0.66 – 1.05 s after the minute. A deployment created after a minute's :45 prep is not built for that minute's :59 —
  its first entry then goes at the close (never lost).
- **Hold, live (68):** Stop all orders 22:55:37, exit 23:00:00 → "the exit waits", SL-LMT kept at Flattrade; Resume 23:00:16 → stop
  cancelled, sold 23:00:23 ✓. **Hand close, live (69):** owner cancelled the SL 23:04:27, sold by hand → 23:04:37 "positions differ",
  23:04:52 "closed at the broker (not by Lens)", nothing sent at the 23:08 exit ✓.
- **Stop cancelled by hand, position kept (70)** — Lens keeps the stop level and, with none at the broker (`Desk.protected`), a touched
  stop makes it send its own bounded exit (`Exec` tick kind 2 → `exit_leg`). It was silent about it: now `Desk.cx` (oids Lens cancelled)
  and `Desk._cancelled_outside` → alert "its stop loss order was cancelled at the broker (not by Lens). Lens now watches …" (86f46a6,
  deployed, lens-live restarted flat). Regression **E73** — written 1,460 / 1,460, units, chaos seed 40003 5,000 / 5,000. Lens never
  re-places a stop the owner cancelled. Without a broker stop nothing exits while Lens is down, and on hold the exit waits.
- Entry timing (i) is a table (`#dp-entryat-info`); `ui.Info` `wide` and every (i) now stays inside the screen (above when below is short).

## 2026-12-15: goal targets — "trades around N", "Kelly at least K" (adjustment-research plan, phase 1)
Owner: "if i choose the less trades … the option to bring the trades count … non mandatory … same for the kelly". Optional boxes under the
goals (`optimise.jsx GoalTargets`, `#opt-gt-trades` / `#opt-gt-kelly`): shown only when Fewer trades / Good Kelly is a goal (or the aim is
Fewer trades / Higher Kelly). Sent as `goal_targets {trades, kelly}` (main.py `GoalTargets`, in the job and its request: Edit and run again
keeps them); empty = nothing sent = exactly as before.
- **Engine**: `optimise.targets(job)` (a target counts only with its goal) · `gcol` (trades → −|trades − N| ÷ N; Kelly below K → −∞) ·
  `score / score_strict / strict_keys(…, tg)` — below K the ranking number is 0. Rust `lc_strict` gets the transformed columns (same result).
- **Genetic optimization / mutation**: `auto.Smart.tg`, `rel` (trades: the step closer to N as a share of N, ±1), `under_k` → `J = −10`,
  `genmut.fit` → None (not ranked, like too few trades). Rust `gm.rs`: `Fit.t_trades / k_min`, `lc_gm_targets` (called by gmplan after
  `lc_gm_new`; an older core → the Python search). `gmplan.check` accepts None ↔ NaN for the Kelly gate.
- **Checks**: scoring (scratch, in the engine: Rust strict = numpy, no targets = identical); `gt_check.py` (Q550, 18 months: genmut Rust
  check 40 samples ✓ for {60, 0.8}, {300}, {K 1.5}, {K 5 — every sample gated}, {1}); `goaltarget_ui.py` 7/7 (boxes, POST body, phone).

## 2026-12-15: the live prices light in the header; why Fyers did not sign in by itself
Owner: "the streaming green signal in the lens top right corner … the data vendor is connected or not … why fyers is not connected".
- **Why**: Fyers switched off its refresh-token sign-in on 12 Dec 2026 ("Refresh token API is currently disabled to comply with SEBI
  regulations", already handled by `fy.auto_refresh` — asked once a day at 06:30, note `OFF_NOTE`). Server 15 Dec: refused at 06:30:03; the last
  token came from the owner's Connect on 14 Dec 09:32. Until Fyers turns it back on: Connect Fyers each morning (Lens admin → Fyers & limits →
  Connection). Dhan renews itself; with Fyers off, Dhan's prices carry on (backup per instrument after 3 s; or set Prices from → Dhan).
- **Light** (`app.jsx FeedLight`, `#feed-light`, `#feed-menu`, people with Live on): `/api/live/health` every 15 s, one try each (not api()'s
  three retries — red at once), paused while the tab is hidden. Per vendor: connected = ok · off for the market's hours = resting · off "not
  signed in / not set up / paused", reconnecting, error = down. Pill: green "Live prices" (all that should stream do, pulsing dot) · amber
  "Live prices · N down" · red "No live prices" / "Live stopped" (lens-live not answering) · grey "Market closed". The menu lists each vendor
  (streaming since hh:mm · delay) or why it is off, plus the Fyers morning hint when Fyers is not signed in. Phone: the dot only. Own class
  names (`fd-ok` …: the app has global `.ok` / `.bad`). `/api/live/health` now also gives each feed's `error` (≤ 160 characters).
- Test: scratchpad `feedlight_ui.py` 9/9 (laptop has no lens-live → red; the other states faked in the page).

## 2026-12-15: the Adjustment Research (plan phases 3–5, first version) — `engine/adjres.py`
Owner: "the searches only consider the entry and exit … we can make n number money only from the adjustment legs … all the research in my
control rather than the random loops". The quant's entry, exit and legs stay FROZEN; each chosen family is a few READY-MADE adjustment
templates (`Tpl`: fixed shape, `K("X")` places for the searched numbers, plain words, optional indicators it reads); nothing new in the day
loop — they are the engine's own `adjustments` (Rust kernel = Python, checked).
- **Families** (`templates(s0, fam)`, the main leg = case 1's first option leg; a family that does not apply is skipped with its reason):
  - reverse: `hedge` (main still open, down ≥ Y % within W min → buy the opposite ATM, SL / TP / closed after M min), `hedge1` (OTM 1),
    `flip` (also closes the main), `after_sl` (its stop hit within W min), `turn` (the owner's own reversal in "BN 3N - 1 live": after the main
    closes with under P % profit, once price is on the other side of Super Trend 10 3 and RSI 14 (3 min) ≥ R (≤ for PE) → buy the opposite
    ATM; closed when the price goes back through the Super Trend or after M min — that close reads "(back OR time) AND entered", left to
    right, so it cannot fire and be used up before the leg opens). The opposite = flip(cp) for a buyer, the same cp for a writer. Y = 30 / 50 /
    70 % of the main's % stop.
  - quick: still open, since entry ≥ N, profit % ≤ X → close every base leg.
  - scale: buyer — up ≥ P % after N min → buy 1 more ATM (pyramid: a second add at P2); writer — the trend-side buy (PE sell → CE buy).
    Never adds to a loser.
  - repair (needs a sold CE + PE): re-centre the side whose stop hit, roll the other side in, close the other side if the stop came within W
    min, or a wing (OTM 2, SL 50) when a side is down Y (shares of its stop). Both sides' numbers tied with `also`.
  - Stops are ≥ 10 % (owner's rule); never strike / premium searched.
- **Driver** `run(job, …)`: the quant's own row once (`cur_of` for every family search) → per template `variant()` (template added after the
  quant's own adjustments, its indicators appended, leg numbers after the quant's own) → `optimise.run` grid when it fits its share, else the
  sampled search — always on the Rust sweep so far (`summary.engine`). Per template the pick (robust else best) re-run lean; the family
  winner = `O.score` of the picks better than now (when "Only better than now"); then "all at once" = the winners stacked
  (`variant(q, normalize(q), …)` so each keeps its indicators); final = the best of the winners and the stack, on the ranked days only
  (honest — the unseen days shown as they are). Full Python runs of the quant and the pick → `compare()`: money by the adjustment legs, trades
  changed / helped / hurt, rescued (loss → profit), loss saved, cost, new / gone trades; `cvar` (worst 5 % days), drawdown removed, curves.
  Report = the lead family's optimise report + `rep["adjres"]` {focus, skipped, families, templates, current, final{quant, words, labels,
  numbers…}, curves}. Not resumable (pause = stop). `warm_need` covers the templates' indicators.
- **knob_path**: a leg an adjustment opens — its sl / tp value and trail x / y (n == 9 paths).
- **API**: `OptIn.method` adds `adjres`, `adj_focus`, `adj_shares`; `_adjres_start` (budget 1,000 – admin limit, focus ⊆ families, shares
  0 – 100, refuses when none of the chosen families fits the quant). Runner: `ar` in the smart branch (no kb_opt).
- **Page** (`optimise.jsx`): How to optimize → "Adjustment research" (`#opt-adj`: family cards `.adj-fam[data-fam]`, repair off unless a sold
  pair, share boxes `[data-share]`, budget `#opt-ab` 5 K – 1 L, plan line `#opt-adj-plan`); `?adj=reverse|all` from the result page
  (`#r-adj-rev`, `#r-adj`); report `AdjReport` (`#adj-verdict`, `#adj-checks`, `#adj-words`, VsChart, `#adj-tiles`, `#adj-side`,
  `#adj-table`); Edit and run again refills it.
- **Tests** (scratchpad): `adjres_unit.py` (MODE=py with LENS_CORE=0 then MODE=core: every template normalizes and its knobs pass; full run =
  lean run; Rust = Python trade and leg for all 19 templates on Q550 + a straddle copy; the hand replay of the reverse trade from the raw
  minutes — 16 triggers → 16 PE legs, all one minute later, none without a trigger; the family grid on the sweep; the driver end to end),
  `adjres_recover.py` (Q193 without its reverse leg: research 9 s, found the `turn` reversal: whole ₹2,85,410 vs the owner's ₹2,64,447;
  ranked +₹10,718 and −₹352 drawdown vs the owner's; unseen drawdown ₹5,796 deeper), `adjres_ui.py` (21 checks; the laptop's live-light 503
  is expected). On Q550 (18 months) no adjustment beat the quant — the page says so.

## 2026-12-15 (later): Adjustment Research — 1-crore budget, Optimization / Mutation, per-adjustment stats, other good choices, Qubit
Owner: "the same 1 crore budget for the adjustment research … what engine — mutation or optimization?" (answer: the Optimizer's own engine,
`optimise.run` on the Rust sweep — every combination of a template's numbers, exact, CHECK against Python; not genmut, not auto) · "in the
scaling more stats: how many trades scaled, how many made the profit, how many hit the loss, the max loss — the same for all 4 types" · "the
better alternatives with the original, Kelly and everything, as the normal optimization" · "under the adjustment the option for the mutation
or the optimization … do the proper testing … it all must support Qubit".
- **Budget up to 1 crore** (`Tpl` finer levels, `Tpl.levels(k)` coarse → fine, `Tpl.fit(vb)` balanced ratio fit within a template's share,
  `plan_budget` = each template `left // remaining`, leftovers flow on to later templates / families). Each template's knobs get round values
  (`_rng`, `_sl_fine` = 20 – 90 % of the main leg's % stop). `info.method` grid / smart, `budget`, `ranges [{label, lo, hi, n}]`.
  1 crore on Q193 plans 9,968,006 settings; the straddle saturates at 2.96 M (its templates have no more distinct values).
- **Modes** `job["adj_mode"]` ready | optimize | mutate (`MODES`, OptIn `adj_mode`, `adj_math`; `MODE_SHARE` 40 % of the budget, the rest to
  the templates). Both start from the ready-made final (else the best family pick, else the quant's own adjustments) through `auto.Smart`
  (`only_better False`, `no_fade False` inside; the final pick still needs "better than now" via `best_of`):
  - `mode_optimize`: backward removal of adjustment terms (never a yes / no leg flag — `FLAGS` —, never an adjustment's last term; guards
    `_ok` + `worst_rel ≥ −TOL`; ≤ 50 % of its budget) → `genmut.tidy` (`dropped_indicators`) → `_tune`.
  - `mode_mutate`: genes `genmut.gene_pool(math=adj_math)` that Qubit can take (`qubit_ok`, below), 48 random, levels from the ranked days,
    genome ≤ 3 terms AND-ed onto the leg-opening adjustments, GA (32 + generations of 24, tournament 2, ops add / remove / replace / flip /
    retarget / move level), fitness `J − 0.002 × terms` when `_ok`; stops at 60 % of the budget / 12 stale generations → `_tune`.
  - `_tune`: each adjustment number alone (`_feel`), the ≤ 6 that matter on the Rust sweep (`_grid(final=True)`, `_accept`). Settings of
    indicators read by a LEG-READING adjustment condition (`_leg_read_ids`; the sweep's CHECK finds a difference for those — "a sample setting
    differs from the Python engine" → it fell back to Python) are taken at their best single value on the Rust kernel and kept only when the
    whole is better. With that every mode grid runs on the sweep (Q193: 14,406 settings in 9.4 s, engine "sweep").
  - `res["mode_res"]` {mode, name, tested, start, removed, dropped_indicators, added, changes, tried, generations, ranked, unseen, beats, fade,
    picked, why}; the final's words / labels carry "Removed: …" / "Added: …" / "label: from → to".
- **Per-adjustment stats** `adj_stats(base_trades, new_trades, s, names)`: by adjustment name (legs `adj`, closes `reason`) — trades acted on,
  closed, legs, legs won / lost, their money, biggest leg loss / profit, average win / loss, the trades won / lost and their biggest loss,
  helped / hurt and ₹ against the same trades of the quant now. On the final (`final.per_adj`) and on each family's best template (`stats`).
- **Other good choices** `res["alternatives"]`: every template's top 5 (`near`: ok rows, else enough trades), scored together by `O.score`,
  deduped, top `ALTS` 10 — whole-period numbers, unseen, robust, beats / fade, `quant` ready to run. A template with nothing better than now
  still shows its best numbers (✗) instead of an empty row.
- **Qubit** (`qubit_ok`, `QUBIT_TYPES` = quantman.jsx Q_IND + Q_SEEN_NAME + math / prev / signal, `QUBIT_PV` 5): Mutation genes outside
  Qubit's list or reading > 5 candles back are left out (6 of 310: ema20/50_slope10, rsi14_chg10, adx_chg10, mom10/20_atr). Template flag
  terms use `is_true` / `is_false` (`_f`) — Qubit's "equalTo True / False".
- **Page** (`optimise.jsx`): budget chips 5 K · 20 K · 1 L · 5 L · 10 L · 20 L · 50 L · 1 Cr (≤ the admin's limit; the server's 20,000 shows
  5 K / 20 K); "After the ready-made search" seg `#opt-adj-mode` (`data-amode` ready / optimize / mutate) + `#opt-adj-math` (Mutation only);
  `prefillOf` keeps `adjMode` / `adjMath`; the run line says "+ Optimization" / "+ Mutation". Report: `AdjMode` (`#adj-mode`, `#adj-mode-list`
  removed / left out / added / changed, `#adj-mode-picked`), `AdjStats` (`#adj-stats`, chooser `#adj-stats-pick` final + each family,
  `#adj-stats-t` metrics × adjustments), `AdjAlts` (`#adj-alts-t`: your quant first, then #1 … with Profit, Max drawdown, Kelly, Win %, Trades,
  Unseen profit, Robust, ✓ / ✗, Run ↗ `[data-alt-run]`), "Numbers tried" column `[data-ranges]` in `#adj-table`.
- **Tests** (scratchpad): `adjres_fit.py` (plans at 1 K … 1 Cr within budget, values sorted / whole, S ≥ 10, Y below the main SL, variants
  pass check_knobs: FAILS 0) · `adjres_unit.py` MODE=py and MODE=core (A – F incl. alternatives = plain backtests, stats = by-hand counts,
  both modes: FAILS none) · `adjres_recover.py` (Q193, KEEP=1, ADJ_MODE=optimize: removed 3 terms incl. the owner's "time = 15:14", 9
  indicators left out, tuned; plain backtest = reported; mutate: added 3 gene terms) · `qubit_adj_dump.py` + `qubit_adj_check.mjs` (esbuild
  bundle of quantman.jsx via `qm_build.cjs`: 332 quants — 27 templates on a CE buy / the owner's PE pair / a straddle, 304 genes, the
  Optimization shape — every plan builds, every adjustment action in it, 655 / 655 flag terms → equalTo True / False, 0 STOP; 40 genes need
  Qubit's guided step for an indicator whose fields the fill has not learned yet: Stochastic, Donchian, PSAR, Half Trend, Last N, ROC) ·
  `adjres_ui.py` (30 checks: chips to 1 Cr, the mode seg + Math tick, the request, a real Optimization run on Q643 in 24 s, mode card, stats
  chooser, alternatives with Run ↗, numbers tried, phone width, Edit keeps the mode; the laptop's live-light 503 is expected).
- **Gates**: `bench_opt.py` (in the older scratchpad `…\claude\d--Trading\59e85ce5…\scratchpad`, goldens read from `/t`) — goldens recorded
  on the last commit's code (`git archive HEAD lens/backend/app`) vs the working tree: A 1,296 · B 320 · C 648 rows identical, plain backtests
  equal; the stored 4-Dec goldens of A / C differ by commits made before 15 Dec (B identical). `rep_cmp.py`: ALL PASSED (A / B / C, four ways).

## 2026-12-15: a live entry the broker refuses no longer stops the quant for the day (the CRUDEOILM case at Shoonya)
Owner (live CRUDEOILM at Shoonya, 10:05): three BUY LIMIT orders refused "Margin Shortfall", nothing entered — yet the run page showed "1 leg
entered", today's P&L, "Square off all" and "No new trades today (the day's max loss was reached, or a live entry failed)", and the account
needed Brokers → Resume orders. Asked: "if the live entry failed, don't stop for the day — wait for any entry condition from the next minutes
and restart from the next minute; a day SL hit is different"; "a cross button to remove the warning"; "remove the Resume … if any issue".
- **Why it showed a leg entered:** the replay still held the trade the broker refused (the old rule set `day_stop`, which keeps trades
  entered by then), so the page drew its leg, P&L and the Square off prompt.
- **Now (`execute.Exec._wait_next` / `_void`, `paper.Deployment.apply_voids`):** when the broker refuses a trade's own entry and nothing of
  it is held or in doubt, its signal minute is dropped from today's replay — a pin `{"e": {case: [False, False]}}` at that minute (as the
  :59 decisions), applied at the start of the next `_run` (`void_q`; the step runs in a thread) — so the trade disappears from the page and
  the quant looks for its next entry from the next minute. The trade number is free again (the next trade takes it: `failed` / `real`
  cleared; ticks of that number up to the void minute dropped). Logged as `live_failed` with `void`, `t` (the signal minute), `case`,
  `upto`, `why`; a restart / rebuild applies them again (`exec.voids` counts them) and only the others stop the day.
- **Still stops the day** (the old rule, now with the reason in words — `day_stop_why`, shown as "No new trades today: trade N was not taken
  (…)"): a filled leg that could not be squared off (stuck), an adjustment's / re-entry's leg, the setting "square off on a failed entry"
  off, the account halted, a lost / uncancelled order in doubt, another trade open beside it (a dropped minute would renumber it), a
  contract that could not be sent, or `MAX_FAILED_ENTRIES` = 5 such entries a day. The day's max loss keeps its own words.
- **Orders (`orders.Desk`):** a refused entry is not sent again (`_enter` stops after an attempt whose order the broker refused in the book;
  an at-once refusal already stopped), and entry refusals (tag part `in…`) no longer count toward `MAX_REFUSED_IN_ROW` — so no Resume after
  margin refusals. Stops, targets, exits and fixes still count (the 14 Dec runaway exit rules unchanged).
- **The trade not taken stays on the page** (owner, same day: "keep the leg … not placed; my problem is why Square off for a leg never
  placed — keep the errored transaction"): `paper._finish` (Live) shows a leg of a failed trade with no fill as `failed` ("not placed at the
  broker"; one filled and squared off because the trade was not taken: `real[..]["unwound"]` + closed) — never open, no P&L, no Square off
  (`legsOpen` skips `failed`); a leg really held (stuck) stays open. State `not_placed` (count) → the "Trades today" tile "· n not placed (see
  Transactions)". Transactions tab (`main._dep_history`): `live_failed` events are read; a trade not taken is kept — legs `failed`, the
  broker's own words (`why`: the refused order's reason), status "Not placed", no P&L, no Chart; a voided one is kept apart from the next
  trade that took its number (key `day:no:x0`; an order up to the void's time is its own; no transaction number).
- **Page (`deploy.jsx`):** × on the day-stop note (`#dp-daystop-x`) and the alerts (`#dp-alerts-x`), hidden per deployment until the text
  changes (localStorage `lens.dp.hide.<id>`); a new alert shows again. The "square off on a failed entry" (i) says the quant then looks for
  its next entry.
- **Tests:** `backend/tests/live/entryfail_unit.py` (37: Exec decisions on fakes, apply_voids, the page state, the Transactions history, and on a stored NIFTY day: a voided crossing entry
  comes back later with the same number, a clock entry exactly one minute later) · regression E74 / E75 (refused for margin after being
  taken: one order, the broker's words, account not stopped; three refused signals then the next fills) — written regression 1,500 / 1,500 ·
  chaos seed 40004 5,000 / 5,000 · control 27, deploy_start 8, exec_ticks 9, entry59 9, entry59_replay 21, livetest 28 pass · scratchpad `dismiss_ui.py` (the × buttons,
  refresh, reload, a new alert, phone width) · `notplaced_ui.py` (the Transactions tab: Not placed row, the broker's words, no Chart / number, the next trade's own row).
- **Today's server state:** the account halted at 10:05 stays halted until the owner presses Resume once; today's old `live_failed` row has
  no `void`, so a lens-live restart today still keeps "no new trades today" for that deployment.

## 2026-12-15 (round 3): Adjustment Research senses your own adjustments; the real Optimization / Mutation on the adjustments; the optimizer's page
Owner: "the mutation and optimization won't bring the proper reversal trades, and the system does not notice my existing reversal — it creates a
new one; it must sense the existing one … if I choose optimization under the adjustment I want all the options the real optimization has (remove
conditions, fade, Kelly …) — the budget is already at the top … the mutation must add any number of indicators or Math to the adjustment, not
the entry and exit … a reversal only after the main trade closes, to re-use the same funds … the output page is useless — I need the exact
research page like the optimization or the mutation, along with the additional stats of the adjustment legs". Then: "once everything is tested
100 %, move it to production".
- **Sense (`adjres.units`)**: an adjustment that opens a leg + the adjustments that only close that leg = one unit; its family from the leg it
  opens against your main leg (the first option leg): reverse (buy main → the other option; sell main → the same option bought), scale (the
  same option for a buyer; the trend-side buy for a writer), repair (a sold CE + PE pair: a sold leg, or an OTM ≥ 2 wing), other. A close-only
  adjustment of your own legs: quick (reads their since-entry / profit / loss), repair (a pair, reads a side's stop loss), else **exit** (your
  own exit — Q193's Adjustment 1 — never changed). `after` = it opens only once your leg has closed (it closes it itself, or "leg m exited / in
  loss / in profit is true" read left to right: that term and every join from just before it on is AND). Words in plain text per unit.
  `GET /api/quants/{id}/adjustments` (the saved quant, so names stay) feeds the setup's list.
- **Ready-made step (`family_ways`)**: your own units of a family first — `OwnTpl` (their numbers as they are, ≤ 8: condition levels, the
  opened legs' SL / TP / trailing, settings of indicators only they read; not the ones read by a leg-reading condition — not on the sweep);
  with "only after your trade closes" and a unit that opens while your leg is open, also `own_after` (+ "leg m exited", AND); then each
  ready-made template `Swap`ped in INSTEAD of yours (`without_units`: the units out, later opened legs renumbered in conditions and close
  actions, indicators only they read left out; None when anything else still reads their legs). No own unit → the templates added as before.
  `combine`: own numbers in place first, then all replaced units out at once, then the templates appended. **When** (`adj_when`, default
  after): after = the reverse templates flip · after your leg closes in a loss (was "after your stop loss": exited_loss is any loss exit) ·
  after it closes when the trend turns (`AFTER_KEYS`); any = + keep-and-hedge ATM / OTM 1.
- **Modes**: ready 80 % of the budget, final 20 %; Optimization / Mutation: ready 30 %, the mode 50 %, final 20 %. One budget (the top chips).
  `AdjSmart(auto.Smart)` = the genetic optimization on the work set (`work_of`: the units of the families chosen, recomputed on every quant):
  `knobs` = `adj_knobs(s, work)` (+ candle intervals of indicators only they read), `_prune` / `_readd` over their non-flag terms (never
  leaving an adjustment with only in / exited checks), `_alone` (leg-read indicator settings: best single value), `_tune_round` / `_final`
  without those on the sweep, `_add_exit` (a new "Exit of leg n" adjustment: RSI 14 crossing 60/50/40, price vs Super Trend 10·2 / 10·3,
  MACD histogram vs 0 — against the leg's own direction, AND "leg n entered"), `_add_filter` (AND on when it opens: price vs Super Trend 10·3
  3-min, RSI 14 3-min ≥ 55 / 60 (≤ 45 / 40), ADX 14 5-min > 20 / 25 — no VWAP: Qubit cannot fill it by itself), `_add_target` (10 … 100 % on
  opened legs without one); its aims (better / one thing / fade), allow (remove / add / target), two paths, the journey and the check — all
  the real one's. `auto.Smart._path` starts from `start_ref` / `start_label` when set (the ready-made pick, judged against your quant as it
  is); the genetic optimization itself is unchanged (smart_unit 5 / 5). `AdjMut(AdjSmart)` = the mutation: genes = `genmut.gene_pool`
  (+ Math when ticked, `qubit_ok`), up to `MUT_GENES` 160 within the memory, worked out once in the parent (`_bank`, pinned, cores forked
  again); targets per unit: "o" = AND on when it opens (≤ 6), "c" = a new "Exit of leg n (mutation)" adjustment (≤ 4, OR, then AND entered);
  Math only where chosen (`allow.math_side`: entry = when it opens, exit = when its leg closes); genome = adds · removals of its own non-flag
  terms · number moves (values_of 7); fitness = genmut's (J vs your quant, penalties when worse in profit / fall / Kelly, 8 stretches, fade,
  −0.004 a condition); explore (tournament of 3, crossover, newcomers, stronger mutation while stuck, a fresh start after 25 stuck
  generations so the budget is used) 75 %, refine (best 3 different ones, neighbours) the rest; the final ranking gets what is left.
- **Report**: always the optimizer's own (`rep.auto`, the final grid's ranking, comparison, PBO / walk-forward / Monte Carlo) + `rep.adjres`
  (`sensed`, `when`, `start`, `templates` = every way with `own` / `swap`, `alternatives`, `final` = the recommended quant's `per_adj` and
  compare(), `mutation`) + `rep.genmut` for the Mutation (hall with `adj` words). Page (`optimise.jsx`): `AdjSense` (your adjustments,
  every way tried, where the next step started), `AdjLegs` (legs' money, rescued, helped / hurt, worst days), `AdjStats`, `AdjAlts`;
  `SmartSteps ar` ("What the adjustment research did", adjustment conditions), `GenMutCard` with `g.ar`, `smartRows` + `au.adj_rows`.
  Results from before round 3 (no `adjres.sensed`) keep their own page (`AdjReport`). Setup: the sensed list, "yours: …" chips, When a
  reverse trade may open (`#opt-adj-when`), Then (`#opt-adj-mode`) with the real ones' options (`#opt-adj-aim`, `#opt-adj-allow`,
  `#opt-adj-mallow`, `#opt-adj-mside`); the time from this quant's last research (`summary.adj_secs` × budget ratio). Edit keeps it all.
- **Measured (laptop, Q193 "BN 3N - 1 live", 20 K – 40 K)**: ready-made (it tunes your own reversal, no second one): ₹2,64,447 / worst fall
  ₹5,014 → ₹2,83,754 / ₹4,026 in 33 s; Optimization → removed 4 of the reversal's conditions, tuned SL / TP, ₹2,82,966 / ₹4,108 in 63 s;
  Mutation → 4 conditions on when it opens + a new exit for its leg, ₹2,80,635 / ₹2,988 in 89 s; Q193 without its reversal (₹2,34,456):
  the "after it closes, when the trend turns" reversal added then mutated (15,156 versions) → ₹3,36,918 / ₹3,766, unseen ₹37,026 → ₹52,654.
  Every pick re-run as an ordinary backtest = the reported numbers.
- **Tests (scratchpad)**: `adj3_struct.py` (45: units, renumbering, ways, swap, own-after, combine, every template sensed as its family) ·
  `adj3_run.py` (QID / MODE / KEEP / WHEN / BUDGET) · `adj3_unit.py` (97: templates vs a by-hand replay, the report = plain backtests, verified,
  alternatives, every adjustment's stats by hand, full = lean, entry and legs unchanged, Optimization and Mutation end to end, the mutation's
  best = plain backtests) · `qubit_adj3_dump.py` + `qubit_adj_check.mjs` (138 quants: recommended, alternatives, the mutation's best, every
  way, every exit / filter the Optimization may add — 138 plans, 0 STOP, 0 manual steps, every action, 406 / 406 flag checks) · `adj3_ui.py`
  (43: the setup, a real Optimization (35 s) and Mutation (56 s) through the app, the optimizer's page + the adjustment cards, Edit, phone,
  console) · `smart_unit.py` (the genetic optimization unchanged).

## 2026-12-15: Brokers → Validate shows the money added today
Owner: "I added ₹500 two hours back — Lens still shows ₹500". Shoonya / Flattrade (Noren) keep the money added during the day apart from the
morning's cash (Limits `payin`) until the next day; Validate showed `cash` only. `main._funds_line`: "NSE funds: ₹1,000.00 available (opening
cash ₹500.00 + added today ₹500.00 − margin in use …)" — the same sum the live test already used (`brokercheck.funds`: cash + payin −
marginused). Orders never depended on it (the broker checks its own margin). The MCX line's "TimeoutError" is Shoonya not answering the
commodity-segment Limits request in time; unchanged.

## 2026-12-15: the Qubit fill learned from the extension's fill of Q648 (the research's rebuilt reversal)
The extension filled Q648 (66 indicators, 28 entry rows, 4 adjustments) with three hand steps; its GUIDE UPDATE went into the fill:
- `Q_IND.donchian` = "Don Chian Channel" (search "Don Chian"): Length, the "Lag" select true / false (Lens lag yes → true), outputs Upper /
  Lower (Lens's middle has no Qubit output). Out of `Q_SEEN_NAME`.
- `qmName` puts a space between a letter and a digit, as Qubit shows names ("S1 And R1" → "S 1 And R 1") — the Math options and `QF.check`
  found the Position-between-S1-and-R1 items missing before.
- `QM_GUIDE` v4: the close-without-saving confirmation, the date panel (re-find it after a scroll; day cells "Choose Tuesday, January 18th,
  2022"), Qubit's own adjustment-leg numbering, the extra strike modes / SL types / the *10 … *500 select.
- Checks: Q648's plan — 0 manual steps (was 1), 0 STOP, every adjustment and action; the research outputs 138 / 138, 0 manual; the wide
  check 332 / 332, 0 STOP, 38 genes still need a guided step (Stochastic, ROC, Parabolic SAR …: forms not seen yet).

## 2026-12-15: Lens vs Qubit on Q648 (the research's BN reversal) → Quantman's Aroon
Owner: "there is a deviation between Lens and Qubit on the trades" (Qubit's export of Q648, 18 Jan 2022 – 18 Jun 2026; the owner's Q649 is a
copy with longer dates, 11 Dec 2021 – 11 Dec 2026). Scratchpad `qcmp/cmp.py` (leg by leg: day, entry minute, CE / PE), `qcmp/aroon.py`,
`qcmp/a550.py`, `incl/run_aroon.sh`.
- Before: Lens 252 legs ₹3,36,918 · Qubit 248 legs ₹3,29,953.5; the same entry minute on 243, identical to the paisa 172; 23 legs closed at
  another minute (₹14,840 apart). The big ones: the mutation's "Exit of leg 2" closed the reverse CE exactly 30 minutes later in Lens (10:45 vs
  10:15, 11:15 vs 10:45, 12:15 vs 11:45 …) — its condition "Aroon oscillator 14 ÷ 100 · 30 min above −0.1".
- Found: **Quantman's Aroon = the last n candles scaled by n − 1** (Aroon 14 = 100 × (13 − candles since the high) ÷ 13); Lens had TradingView /
  TA-Lib's n + 1 candles scaled by n. With Quantman's, 12 of 12 such exits fall on Qubit's minute (TradingView's: 0 of 12; whether the newest
  or the oldest equal high counts makes no difference). Q550 vs its Quantman export (to 12 Nov 2026): identical 110 → 114, Lens-only 15 → 6,
  Quantman-only 20 → 16 — and it explains that note ("Quantman's Aroon above 50 where Lens's is exactly 50": 100 × k ÷ 13 is never 50).
  copy-38 (Aroon up above 90, 1-min) unchanged (261 equal); the other Quantman comparisons read no Aroon.
- Built: `indicators._aroon` (window n, scale n − 1; `LENS_AROON=tv` = the formula before); the Rust core is only its window search (same
  path). Core path = numpy path = a by-hand version on random series with ties. `strategy._aroon_equal` (owner 2026-12-13) kept — at period
  14 it no longer changes anything. A quant already run keeps its stored result; Copy and edit → run for the new one (Aroon quants only).
- After: Q648 Lens ₹3,33,390 vs Qubit ₹3,29,953.5; legs at another exit minute 23 → 16 (₹2,271 apart); the reverse CE now exits at Qubit's
  minute and price. What is left: the reverse CE's entry price (Quantman fills an adjustment at hh:mm:14, a tick Fyers' minutes do not have —
  ± a few rupees, both ways); exits Quantman makes 15 s after an adjustment opens (hh:mm:29, the condition already true) where Lens closes at
  the next minute; and the base quant's own known entry differences (MRC R1 warm-up, Signal Ex on a few days — the BN 3N comparison).

## 2026-12-15: the timeframe rule — "keep most indicators on one timeframe" (templates, genetic optimization, mutation, adjustment research)
Owner: "a timeframe selector in the new template, the optimization and the mutation — if I choose 80 % same timeframe and 20 % different it
must follow that … today every indicator has a different timeframe, it becomes curve fitting … a check box; ticked, a slider, 80 % by
default … the most different timeframes can lose the validity of the alpha".
- **The share** (`engine/tfrule.py`): of the indicators the conditions read (entry, exit, adjustments, through Math / Previous / Signal —
  `auto.used_ids`), the share on their most common candle interval. Day-based types (`indicators.DAILY`: CPR, yesterday, candle at) and
  Math / Previous / Signal items do not count. `share(s)` → (main interval, share, count); `ok(s, pct, floor)` — passes at ≥ pct OR at ≥ the
  starting quant's own share (`floor`: a quant that already mixes more is never made to mix more). `rule(base, pct)` → {pct, floor, main}
  (None = off); `mask(base, knobs, combos, r)` = the grid rows that keep it (only interval knobs change the share). Measured shares: Q185
  82 % (1 min), Q193 81 % (3 min), Q550 25 % (5 min), Q648 61 % (3 min).
- **Where it acts** (all only when `tf_same` is sent; unticked = exactly as before):
  - `main.py`: `TplIn.tf_same`, `OptIn.tf_same` (int 50 – 100); `_smart_start` / `_adjres_start` put it in the job.
  - Optimizer grid (`optimise.Search.report`): settings that break the rule are never ranked (`job["tf_rule"]`).
  - Genetic optimization (`auto.Smart`): `self.tf_rule`; `realistic()` refuses a quant that breaks it (every step: removal, feel, tuning,
    exits, filters, build-up); the inner grids get `tf_rule`; report `auto.tf_rule`.
  - Genetic mutation (`genmut`): the gene pool only on the main interval (or day-based) — `same_tf(genes, tf)`; finalists filtered by
    `realistic`; the Rust search does not know the rule, its quants are judged in Python.
  - Adjustment research (`adjres`): ready-made ways that read other intervals are "Invalid" with the reason; AdjMut genes through `same_tf`;
    the sub-jobs carry `tf_rule`.
  - Templates (`tplmake.make(..., tf_same)`, `runner` passes it): the composer mixes intervals by design, so with the rule the entries are
    composed per interval — for the 4 most common intervals among the candidates, from that interval's blocks plus day-based ones
    (`_btf`: a block's interval, None = day-based, −1 = mixed); the sets merged, best 40 by the search score. Exits: the full exit pool
    first; when no exit set keeps the share, the exit pool narrowed to the entry's interval. The final quant is checked with `tfrule.ok`;
    none → "No template keeps X % … lower the share, or untick it".
- **Screens**: `ui.TfRule` (check box "Keep most indicators on one timeframe" + range 50 – 100 step 5, "{pct}% on one timeframe ·
  {100 − pct}% may differ", (i)); template card `#tpl-tf` (its (i) says timeframes are mixed unless ticked), optimizer `#opt-sm-tf`
  (genetic optimization), `#opt-gm-tf` (mutation), `#opt-adj-tf` (adjustment research); result chip `#opt-tf-chip` "Timeframes: at least
  75% on one (3 min)"; Edit and run again keeps it (`prefillOf.tfSame`). The manual "I choose the numbers" grid has no control (the owner
  picks the intervals himself).
- **Tests** (scratchpad): `tf_unit.py` (MODES=share,smart,gm,adj,tpl — the shares above, the grid mask on every setting at 60 / 80 / 100 %,
  smart Q185 26 quants / gm Q185 36 / adj mutate Q648 36 all keep it at 80 %, templates NIFTY CE buy: 6 made, shares 1.0 / 0.8 / 1.0 …);
  `tf_ui.py` (35: the four controls, unticked → no tf_same, ticked → the slider's share in the request, a real genetic optimization with 75 %
  → the chip, Edit keeps 75 %, the control inside its card at 400 px, console). Known, not from this change: the Optimizer page is ~511 px
  wide at a 400 px phone (its runs table / ranking tables).

## 2026-12-15: streaming reliability charts — Fyers and Dhan every day (Hyperplane ⚙ Admin → Lens admin → Live feeds)
Owner: "in the Lens admin I need every day a Fyers and Dhan chart to track the reliability of the streaming — whatever is connected".
Before: `live_feed_stats` kept one row a vendor a day with the day's LAST numbers (a lens-live restart reset them) — nothing said WHEN a feed
went down.
- **The minute log** (`live/hub.py`): table `live_feed_minutes (day, vendor, m = IST minute, secs, up_s, status, ticks, seen, silent,
  subscribed, d50, d99)`, written by the stats loop every minute (`Hub._minute_rows` after `stats()`, stored by `store_stats`), from 09:00;
  the first sample after a start only sets the totals; kept 90 days (deleted once a day). Its delay is that minute's own: the difference of
  two delay histograms (Rust `lc_bars_hist`, core **VERSION 23**; `LiveBars.hist`) through `hub._pct` = live.rs `pct` (the same rule as the
  day's numbers). The schema is applied by lens-api at start (`db.py` runs `live_hub.SCHEMA`), the rows come only once lens-live runs this code.
- **States** (`live/feedlog.py`, pure): each market minute of each vendor → ok (connected ≥ 80 % of the minute, prices came, quiet
  instruments ≤ max(3, 15 % of subscribed — measured on the server: a healthy minute 1 – 5 % of 4,488, healthy days peak ~10 %,
  real trouble 50 – 87 %) — quiet = no price for 3 s while the other vendor had one) · gaps (connected, more quiet) · down
  (connected < 80 % or no price) · none (no row: lens-live was not running; left out of the %). Market minutes = minutes any vendor had
  prices + the NSE session 09:15 – 15:29 on weekdays; a day no vendor had prices is skipped (holiday); a vendor is shown for a day only if it
  was connected at some point ("whatever is connected"). Per day: % fine of recorded minutes, down / gaps minutes, typical delay (median of
  the minutes' d50), worst 1 % (max d99), longest outage, drops (`live_feed_stats.reconnects`).
- **API**: Lens `GET /internal/admin/live/minutes?day=YYYY-MM-DD` (hp_admin; default the newest day) → days (90), the day minute by
  minute, summary, trend (30 days); Hyperplane `GET /api/admin/lens/live/minutes` (admin_user).
- **Screen** (Hyperplane `frontend/src/fyerslab.jsx` `FeedReliability`, in `LiveFeeds` above "Reliability by day"; also shown when the
  live service is down): `#lfr` — (i) pop-up `#lfr-help`, day picker `#lfr-day` + ‹ › ; the 30-day line chart `#lfr-trend` (share of
  market minutes fine per feed, hover tooltip, click a day = open it); tiles per connected feed `#lfr-t-<vendor>`; the day chart
  `#lfr-daychart` (a strip per feed — `#lfr-strip-<vendor>`, every minute in its state colour — and each feed's delay line, one crosshair
  tooltip); "Times not fine that day" `#lfr-outs`. Colours: feeds `--lf-f` / `--lf-d` (dark #0e93ad / #a259ff, light #0891b2 / #7c3aed —
  dataviz validator pass), states = `--long` / `--mixed` / `--short` / `--b2` with ✓ ! ✕ – and words. Refreshes every minute.
- Tests (scratchpad): `feedlog_unit.py` (11: states, holidays, a feed never connected, Saturday, the percentile rule), `hub_minutes_unit.py`
  (11, the real Rust bar builder: the minute's ticks / own delay / seconds connected, stored and read back), `lfr_ui.py` (26, made-up rows
  dated Jan 2001, removed after: the API, refusals, both charts, tiles, tooltip, ‹, a Fyers-only day, (i), phone, console).

## 2026-12-15: the price-vendor switch asks first; Upstox removed; tabs "Fyers login" / "Dhan login"
- **Prices from Fyers / Dhan** (Hyperplane `fyerslab.jsx` `LiveFeeds`, owner: "a pop-up confirmation — don't switch directly"): clicking the
  vendor not in use opens a centred pop-up `#lf-prim-pop` "Switch prices to Dhan?" — what changes (every running quant's bars, indicators and
  stops from the next minute; the other becomes the backup), both feeds' state now (`#lf-prim-state`), a red warning when the new one is not
  connected (`#lf-prim-warn`), Cancel `#lf-prim-no` / Escape send nothing, `#lf-prim-yes` sends the switch. The vendor already in use does
  nothing. Test (scratchpad) `prim_ui.py` (16, a made-up health answer — lens-live does not run on the laptop — and the request caught).
- **Upstox removed** (owner: "not useful"): `lens/backend/app/upstox.py`, its `/internal/admin/upstox*` routes, the schema call in `db.py`,
  Hyperplane's `/api/admin/lens/upstox*` proxy and `UpstoxAdmin` (the round 2026-12-10 notes above are history). The table `upstox_settings`
  is left in the database as it was (it may hold the sealed key; nothing reads it) — `DROP TABLE upstox_settings` if it should go too.
- **Lens admin tab names**: "Fyers & limits" → **Fyers login**, "Dhan" → **Dhan login** (`lens.jsx` tabs; ids `ln-tab-fyers` / `ln-tab-dhan` unchanged).

## 2026-12-15: Lens's own sign-in (people in lens/.env, password + authenticator code) and strict multi-tenant privacy
Owner: "remove the current Lens login workflow linked with the admin … only a login page, no sign-up … lens has its separate .env, I add the
people there … it must be multi-tenant — all the data in my name never visible to another person, data privacy is the important one …
check all the security aspects". Plan: `~/.claude/plans/jazzy-chasing-wave.md` (Phase 1 of 3; 2 = Inbox, 3 = phone app). **SUPERSEDES**
"Sign-in (Phase 2, 2026-11-21)" (sign-up / approval) and "No sign-in page" (LENS_SSO_ONLY / Open Lens) above.
- **People only from lens/.env** (`backend/app/users.py`): one line a person `LENS_USER_<tag>=email|Name|role|scrypt:N:r:p:salt:hash|TOTPKEY`
  (":" for "$" — docker compose would read "$" as a variable). Roles: admin (everything + data-login / system notices) · trader (Live) ·
  member (research only, no Live) — `live_on` follows the role. lens-api reads the file from a read-only mount of the lens folder
  (`/run/lens-conf/.env`, `LENS_USERS_FILE`; the folder, not the file, so an editor that replaces the file is seen) whenever its mtime
  changes — no restart. `users.sync` (advisory lock 727102) makes lens_users follow it: matched by email (the owner keeps id 38 and all his
  data); a new hash raises `session_ver`; someone no longer in the file → status `off`, every session ended, data kept. An empty file changes
  nobody. `current()` also asks the file, so a row put in the database any other way never signs in. A line without an authenticator key is
  refused unless `LENS_ALLOW_NO_TOTP=1` (the laptop's two existing accounts only). Bad lines are named in words (`users.problems`).
- **The helper** `bash lens/deploy/user.sh add <email> "<Full name>" admin|trader|member` (`lens/deploy/lens_user.py`, standard library,
  runs on the HOST so the password and key appear only in the owner's terminal): asks the password twice (12+ characters, letters + digits,
  not the email), writes the scrypt hash (same parameters as `security.py`) and a new 160-bit authenticator key, shows the key grouped + an
  `otpauth://` line. `password` / `key` / `role` / `remove` / `list`. Writes the file IN PLACE (a `.env.bak` copy first, mode 600) and reads
  CRLF and LF lines.
- **Sign-in** (`main.py`): `POST /api/login` {email, password, remember} → wrong / unknown / not in the file = one answer "The email,
  password or code is not correct." (dummy hash for equal timing — measured 0.12 s both) → right → `{code: true, ticket}` (itsdangerous salt
  `lens-2fa`, 5 min; NO session yet) → `POST /api/login/code` {ticket, code, remember}: RFC 6238 (`users.totp_step`: the step before / now /
  after, never a step ≤ `lens_users.totp_last` — a used code is refused) → session. Wrong codes count toward the 5-failure 15-minute lock;
  limits 10 / 15 min per address and per email (password), 20 per address and 8 per person (code). No `/api/signup`, `/api/sso`,
  `lens_sso` table (dropped), `LENS_SSO_ONLY` / `LENS_SSO_USERS`; `/api/public-config` = {signup: false}. `/api/account/password` removed
  (the password is in lens/.env); `/api/account/profile` changes the mobile number only.
- **Sessions** (`lens_sessions`: sha256 of a 32-byte random id, user, created / last_seen (written at most once a minute) / expires,
  remember, device, ip, `ver` = the person's session_ver at sign-in, ended_at / why): cookie `lens_session` = the signed id, HttpOnly,
  SameSite=Strict, Secure behind https, host-only; 7 days, 30 with "Keep me signed in on this device" (ticked by default inside the installed
  app). Account → **Signed-in devices** (`GET /api/account/sessions`, `POST /api/account/sessions/end {id | others}`), Sign out ends the row.
- **Screens**: `auth.jsx` — email + password → "Enter your code" (auto-submits at 6 digits, Use another account); no Request access; the
  footnote says accounts come from the administrator. `app.jsx AccountModal` — name read-only, mobile number, the "set by your Lens
  administrator" note, devices with Sign out / Sign out all other devices. `main.jsx` — no SSO screen.
- **Hyperplane admin** (`frontend/src/lens.jsx`, `backend/app/main.py`): "Open Lens ↗" and `/api/admin/lens/open` removed; People is
  read-only (role, Active / Removed, devices signed in, last sign-in, sign-ins, Excel) with the how-to line and the file's problems
  (`/api/admin/lens/users/file` → Lens `/internal/admin/users/file`); `POST /internal/admin/users/{id}` answers 410. The admin keeps the
  shared market-data pages; it never sees a person's quants and cannot sign in to Lens.
- **Multi-tenant fixes**: the template knowledge (`tpl_kb`, `tpl_kb_log`) is now PER PERSON (it was pooled on purpose since 2026-12-10;
  owner's privacy rule wins): `user_id` in the key (`tpl_kb_user_pkey`), the pooled rows given once to the person with the most quants (the
  owner); `kb.learn_quant / learn_diff / KB(c, uid, …)`, the runner passes the run's `user_id` (backtests, templates, optimizations,
  mutation's `kb.CURRENT`, the LENS Agent), `/api/tpl/options` reads the person's own evidence.
- **Row-level security, the safety net** (`db.py`): the 61 signed-in routes use `udb(u)` — a connection as the database login `lens_web`
  (NOSUPERUSER, NOBYPASSRLS; password = HMAC of LENS_SECRET, set at every start) with `lens.uid` set to the person (the pool's reset clears
  it; none set → no rows). Policies `lens_own` on lens_users (own row), lens_sessions, lens_folders, lens_quants, lens_portfolios, bt_runs,
  live_accounts, live_deployments, tpl_kb, tpl_kb_log (user_id) and through their parent: opt_checkpoints (run), live_events / live_commands
  (deployment), live_orders (account or deployment), live_checks (account). Shared market tables: read-only. Never readable by lens_web
  (`CLOSED`): lens_logins, lens_admin_log, fyers_settings, fyers_oauth, fyers_calls, dhan_settings, dhan_calls, upstox_*. The engine,
  worker, live service and admin routes keep the owner login. `setup_web_role` runs in init_db wherever LENS_SECRET is set.
- **Tests** (scratchpad): `signin_test.py` (37: no sign-up / SSO, equal answers and timing, password alone signs nobody in, wrong / changed
  / reused code, cookie flags, 7 / 30 days, roles, devices + sign out another, B cannot end A's device, a DB row not in the file refused,
  password change signs out everywhere, removed → signed out at once + row off + can't sign in, added back, a bad line named in Hyperplane,
  no Open Lens, read-only People, lock-out, rate limit), `tenant_test.py` (14: copies of real rows of every kind for A; B on 16 read and 29
  change routes with A's ids — refused, A's rows unchanged; B's lists; per-person knowledge; the database as B with no WHERE — 0 of A's rows
  in every table, updates / deletes touch 0, an insert in A's name refused, the secrets unreadable, no person = no rows), `user_smoke.py`
  (25: folders, quants + a backtest, portfolio + analysis, every list — no permission error), `signin_ui.py` (13, browser + phone), and
  `tf_ui.py` / `notplaced_ui.py` / `dismiss_ui.py` on the new login.
- **Moving to the server**: after the deploy nobody can sign in until the owner adds himself: `bash lens/deploy/user.sh add <email> "<name>"
  admin` on the server (his existing data stays his: matched by email). The live service keeps trading meanwhile.

## 2026-12-15: the Lens Inbox — every trade, broker / data sign-in reminders 08:00 – 09:30, research and system notices (Phase 2)
Owner: "a unified Inbox for Lens like Hyperplane's … every trade taken in live … a button on each live and paper quant to turn on the
notification … proper categories … mostly information (approvals later, when colleagues have roles — not this plan) … broker login: the engine
tries many times, in parallel the Inbox reminds me many times from 8 am to 9:30 … Fyers and Dhan daily login notifications".
- **Data** (`backend/app/inbox.py`): `lens_inbox` (user_id, cat, kind, sev info / warn / alert, title, body jsonb, ref {dep | acc | run,
  quant}, key, created / updated / read / done / pushed, action — kept empty for later approvals), unique (user_id, key) → a keyed notice is
  ONE item, updated and unread again (a reminder). `lens_inbox_prefs` (the phone's categories, Phase 3). Both under row-level security
  (OWN). Kept 180 days. `post / done / post_admins / done_admins`.
- **Categories**: live (Live trades — Shadow counts as Live) · paper · safety (Orders & safety) · broker (Broker login) · data (Data login,
  admins) · research · system (admins). The page hides the admin ones from others (they never get them anyway).
- **The scanner** (`inbox.scan`, lens-worker every loop through `inbox.tick`): watermarks in `lens_meta` (`inbox_ev`, `inbox_ord`; the first run
  only sets them — history is never replayed). live_events: `paper_in` / `paper_out` of Paper and Shadow deployments → entry ("bought NIFTY
  29 Dec 64300 CE", qty, price) / exit (reason in words, P&L = (exit − entry) × qty × ±1 from the matching paper_in); `live_failed` → safety
  "not placed"; `closed_by_hand`, `exit_stopped` → safety; start / stop / pause / resume → the trades category. live_orders (Live, not Shadow
  — the broker's fills): `entry` (+ the `placed` row for symbol and side), `exit` / `fill` (sl / tp at the broker) / `squared` → exit with
  P&L from the entry's average; `alert` (deployment or account) / `manual_close` → safety; `halted` (account) → safety alert.
- **The switch** per deployment: `settings.notify` (`POST /api/live/deployments/{id}/notify {on}`; `_dep_out` sends `notify`); default
  on for Live / Shadow, off for Paper (`inbox.notify_on`). Off = no trade notices; a Live deployment's safety notices are always sent. Screen:
  `NotifyToggle` — a bell on each Live-list row (does not open the row) and "Notifications on / off" on the run page.
- **Broker login** (`inbox.broker_reminders`): every account that should trade (a Live, not Shadow, deployment running / paused on it, or an
  automatic sign-in saved) and is not signed in today → one notice `broker-<acc>-<day>`, updated + unread again at 08:00, 08:15 … 09:30 on
  weekdays (warn; from 09:15 "Needs you now"), "Lens is also trying by itself (08:01, 08:30, 09:02, 09:14, 09:20)" — the owner's
  automatic sign-in times stay as they were; signed in → closed "signed in at 08:16 ✓". A "stop" failure of the automatic sign-in (a refused
  password / a new page) → `broker-stop-<acc>-<day>` alert at once (`autologin.run_one`).
- **Data login** (admins, `inbox.data_reminders`): Fyers (token valid today — Fyers' refresh API is off since 12 Dec, so a Connect each
  morning) and Dhan (token not expired): not signed in → the same 08:00 – 09:30 reminders with where to connect; signed in → "signed in for
  today ✓" once a day (or the reminder closed); Fyers' 15-day end (worker) → a warning.
- **Day summary** (`inbox.day_summary`): at 15:40 (NSE) and 23:58 (MCX) each deployment with notices on that closed legs today → "today
  +₹937.50 · 1 exit". **Research** (`runner.execute`'s end → `inbox.research_done`): optimizations / templates / LENS Agent / portfolio analyses
  finished or failed, a backtest only when it failed. **System** (admins): no prices since the open / both feeds down (→ "back ✓") from
  lens-live's reconcile loop, disk low (lens-live), via `notify.inbox`.
- **Telegram per person** (`live/notify.py`): `send(…, uid=)` / `send_photo(…, uid=)` reach Lens's Telegram chat only for an admin's own
  alerts or system alerts (`for_admin`) — never another person's trades (was: every alert went to the one chat). `notify.inbox(uid |
  "admins", …)` writes a notice from any service and never raises.
- **API**: `GET /api/inbox?cat=…|unread&before=` (items, the categories with counts / unread, total unread), `GET /api/inbox/count`
  {unread, alerts} (the bell), `POST /api/inbox/read {ids | all, cat}` — all through `udb` (own rows only).
- **Screens** (`frontend/src/inbox.jsx`): side menu **Inbox**; the bell in the top bar (count, red when a notice needs you now; follows
  every reading — window event `lens-inbox`); the page: chips All · Unread · each category (counts), list + reading pane (facts: trade, qty,
  entry, exit, why, P&L, reminded at, "Settled"), Open → the deployment / Brokers / the optimization / the quant, Mark all read; phone =
  list or notice with ‹ Inbox; `/inbox?n=<id>` opens one notice (the phone notification's tap, Phase 3).
- **Tests** (scratchpad): `inbox_unit.py` (22, one rolled-back transaction: Paper quiet by default then entry + exit P&L; Live from the
  broker fills, its alert, switch off still tells refusals, an account halted; Shadow; a keyed notice; the reminders on a fixed clock 07:59 /
  08:00 / 08:07 / 08:15 / 09:15 / 10:00 / Saturday; Fyers to admins only; the day summary; research; owners only), `inbox_ui.py` (23, browser +
  phone).

## 2026-12-15: Lens on the phone — installable app + phone notifications (Phase 3a); the Android APK waits for the owner's Firebase file (3b)
Owner: "a mobile app for Lens, exactly like Hyperplane's … a very, very must … the same notifications … the reminders … the broker / data
vendor login". Lens signs in on the phone like on a computer (email + password + the authenticator code, "Keep me signed in on this device"
= 30 days, ticked by default inside the installed app).
- **Installable** (`frontend/public/`): `manifest.json` (Hyperplane LENS / "Lens", id / start / scope `/`, standalone, #070d1a), icons drawn
  from `favicon.svg` in headless Chrome (scratchpad `make_lens_icons.py`: icon-192 / 512, maskable-512 with the mark in the safe circle,
  apple-180, a white badge-96), `sw.js` (network-first page loads with `offline.html`; never `/api/*` or files — an update reaches the phone at its
  next open, no data kept on the phone; `push` → the notification with the Lens icon / badge, `tag` replaces the same notice;
  `notificationclick` → focus / navigate an open Lens window to `/inbox?n=<id>`, else open one). `index.html`: manifest, apple-touch-icon,
  the web-app metas. `main.jsx` registers `/sw.js` in production builds. Caddy: `/sw.js`, `/manifest.json`, `/offline.html` no-cache.
- **Phone notifications** (`backend/app/push.py`, COPIED from Hyperplane's `backend/app/push.py` — RFC 8291 aes128gcm + RFC 8292 VAPID, the
  FCM HTTP v1 sender and the AES-GCM seal for app installs): `lens_push_keys` (Lens's own VAPID pair, made at start; CLOSED to lens_web),
  `lens_push_web` (Web Push phones / browsers) and `lens_push_app` (Android app installs, 3b) — per person under row-level security;
  `subscribe` / `subscribe_app` (owner login after the route's checks: a phone moving to another sign-in moves, never two owners, 10 at most);
  `from_inbox` (lens-worker every loop): every new or reminded notice still unread and open, ≤ 30 minutes old, of a category the person keeps
  on (`lens_inbox_prefs.phone`, all on by default; a test always) → each of THAT person's phones once (`tag n<id>`, `url /inbox?n=<id>`,
  channel trades / safety / login / research / system); a 404 / 410 removes the phone, 20 failures too. VAPID `sub` = https://LENS_DOMAIN
  (lens.quantfriday.in). FCM: Lens's own service account at `lens/secrets/firebase/service-account.json`, mounted into lens-worker only
  (`/run/lens-firebase`, `FCM_CREDENTIALS`) — without it app installs are skipped.
- **API**: `GET /api/push/key`, `POST /api/push/subscribe {endpoint, p256dh, auth}` (only real push services over https — `endpoint_ok`;
  422 otherwise), `/api/push/app {token, key}`, `/api/push/off {endpoint | token}`, `/api/push/status`, `/api/push/test` (409 without a
  phone; 5 / 10 min; a "Test notification" notice that is always sent), `GET / POST /api/inbox/prefs` (the phone's categories).
- **Screens** (`frontend/src/phone.jsx`): Account → **Phone notifications** (`#ph-push`: states off · on (Send a test · Turn off) · blocked
  (how to allow) · ios (add to the Home Screen first) · no; a 10-second limit when a phone's push service does not answer; "Ring the phone
  for:" per category); the account menu's **Mobile app** (`#mob-pop`, at the page's level, hidden inside the installed app): Android — the
  browser's own Install button when offered, else Chrome ⋮ → Install app; iPhone — Safari → Share → Add to Home Screen (iOS 16.4+ for
  notifications). On Android an app installed by Chrome is a real app (its own name and icon, notifications as Lens).
- **3b, the downloadable APK like Hyperplane's** (a Trusted Web Activity + its own FCM receiver, `deploy/android/` made to take a profile):
  needs the owner to add an Android app `in.quantfriday.lens` to the existing Firebase project and put its `google-services.json` in
  `secrets/android/` + a copy of the service account in `lens/secrets/firebase/`. The server side (`/api/push/app`, the FCM sender) is
  already in place.
- **Tests** (scratchpad): `push_unit.py` (16: Lens's encryption = Hyperplane's verified code byte for byte, the phone's key opens it, VAPID
  verifies, the app seal; only real push hosts; in a rolled-back transaction — each notice to its owner's phones only, the phone categories, read
  / phone-less not sent, nothing twice, a reminder rings again, 410 removes the phone, a test always, a phone moves between people),
  `pwa_ui.py` (19: the manifest / icons / helper / offline page, Chrome's installability check = no errors, the helper active, Mobile app pop-up
  (computer, iPhone), Phone notifications states, categories saved, a phone that does not answer told why, the iPhone Home Screen hint, phone
  width, console).

## 2026-12-15: the Lens Inbox = Hyperplane's Inbox (owner: "I want the exact UI and UX experience of the Hyperplane inbox")
**SUPERSEDES** the Inbox screen above (chips + list + pane). `frontend/src/inbox.jsx` `InboxPage` is now Hyperplane's `frontend/app/src/inbox.jsx`
layout and CSS (copied as it is; its swap / helpdesk parts left out): left — tabs **Action · Updates · Done** with counts (Action = a notice
that needs you, sev warn / alert and not done; Updates = the rest; Done = settled or marked done), search (title, quant, #id) + **Read all**,
the category filter and **group by** category / quant or account / none, collapsible groups with a coloured code (LT Live trades · PT Paper ·
OS Orders & safety · BL Broker login · DL Data login · RS Research · SY System); each row: title · age, **who it is from** · summary, #id ·
code · status · date. Middle — the type chip (TRADE ENTRY / TRADE EXIT / SIGN-IN NEEDED / OPTIMIZATION …), #id, title, category · raised ·
age · status; the fact strip (deployment, trade, quantity, entry, exit, why, P&L …); **Overview** (the words, Open the deployment /
Brokers / the optimization, **Mark done** with a note / **Reopen**) and **Activity** (raised, reminded again at …, seen, closed). Right —
the **status flow** (Raised → Seen → Done; a sign-in reminder: Reminder → Reminded at 08:00 · 08:15 … → Seen → Signed in) and a help box.
Phone: list → notice with ‹ All items (container queries, as Hyperplane). API: `POST /api/inbox/{id}/done {note}` and `/reopen` (own rows),
the list takes up to 500. The row's parts are `ib-tt / ib-sm / ib-mt / ib-ag / ib-dd` (Lens has global `.mt` / `.sm` classes). Test (scratchpad)
`inbox_ui2.py` (27).

## 2026-12-15: failures ring like a call (owner: "a call to my mobile if anything fails" → chose "the app rings like a call")
- `push.urgent(n)`: a notice of Orders & safety / Broker login / Data login / System with sev warn or alert → the phone message carries
  `urgent: true`, channel `urgent`. Web Push (`sw.js`): `requireInteraction` (stays until opened) + a long call-like vibration. The Lens
  Android app (3b, with the APK): an `urgent` channel that rings with the alarm sound, repeating until the notice is opened (FLAG_INSISTENT),
  allowed through Do Not Disturb when the person permits it. Trades stay normal notifications. A real phone call (Exotel / Twilio) was offered
  and not chosen. `push_unit.py` checks it.
- **Still waiting for the owner** (3b): `secrets/android/lens-google-services.json` (Firebase → the existing project → Add app → Android
  `in.quantfriday.lens`) and `lens/secrets/firebase/service-account.json` (a copy of the existing one, PC and server).

## 2026-12-15: the Lens Android app — a real app like Hyperplane's (Phase 3b; owner: "the app is not really an app, just a shortcut … the exact separate app like Hyperplane")
- **Build** (`lens/deploy/android/`, Lens's COPY of Hyperplane's `deploy/android/`): `bash lens/deploy/android/build-apk.sh` from the
  hyperplane folder (Docker image `lens-apk-builder` = the same Dockerfile; Gradle cache volume shared). Trusted Web Activity
  `in.quantfriday.lens`, "Lens" / "Hyperplane LENS", opens `https://lens.quantfriday.in/` full screen (camera strip too, `cutout.java.txt`),
  version 1.0.0 (code 1). Signing key: `secrets/android/lens.keystore` + `lens-keystore.pass` (made on the first build — **the owner must back
  them up**; without them the app can never be updated in place). Firebase: `secrets/android/lens-google-services.json` (the existing project,
  the Android app in.quantfriday.lens — the owner added it 2026-12-15); `patch-app.js` writes its four public values into `res/values/firebase.xml`.
  Output: `lens/frontend/public/download/lens.apk` and `lens/frontend/public/.well-known/assetlinks.json` (the key's SHA-256) → commit, deploy.
- **The receiver** (`LensMessaging.java.txt`, from Hyperplane's HpMessaging): FCM data messages AES-GCM-opened with the phone's own key; channels
  `lens_urgent` ("Urgent — needs you": the ALARM sound with USAGE_ALARM, a long vibration, bypass DND when allowed, lock-screen public;
  each urgent notice gets FLAG_INSISTENT — it keeps ringing until opened), `lens_trades`, `lens_safety`, `lens_login`, `lens_research`,
  `lens_system`; the white icon `notify-icon/*/ic_lens_notify.png` (from icons/badge-96, scratchpad `make_lens_notify.py`); a tap opens
  `https://lens.quantfriday.in/inbox?n=<id>` (only this site's own paths). `launcher-notify.java.txt`: Android 13+'s Allow once, then the page
  gets `#lna=<FCM token>.<key>.<allowed>.<version>`.
- **The page** (`phone.jsx`): reads `#lna` at load and clears it (the key kept for this visit only); `appPushSync()` (App mount) registers
  the app for the signed-in person (`POST /api/push/app`) unless turned off on this phone; Phone notifications shows the app's states (on /
  off / Android blocked) — Turn off → `/api/push/off {token}`; `APP_LATEST` = 1. Mobile app pop-up: **Download for Android**
  (`/download/lens.apk`, "Lens.apk") + the install steps; the iPhone stays Add to Home Screen (Apple allows no app file outside the App Store).
- **Caddy** (Lens): `/download/*.apk` as `application/vnd.android.package-archive`, attachment "Lens.apk"; `/.well-known/assetlinks.json`
  as JSON, no-cache.
- **Server**: `lens/secrets/firebase/service-account.json` (a copy of the existing one, root-owned 600 — the folder was made by Docker)
  → lens-worker reads it (`push.fcm_creds()` checked True).

## 2026-12-15: what rings — only live failures, broker failures and legs out of control (owner: "only the live trades failure or the broker failure or any legs out of control — that is it"); Test the ring
**SUPERSEDES** "failures ring like a call" above (it rang for data / system too). `push.urgent(n)`: rings ONLY for
- a live trade failing: safety `not_placed`, `step` of a LIVE deployment (mode live, not Shadow);
- a broker failure: broker `login` (the 08:00 – 09:30 reminders), `login_stop`; safety `halted` (account) and account-level `alert`;
- a leg out of control: safety `exit_stopped`, `alert` (a stop cancelled at the broker, a position mismatch …) of a live deployment;
- `test_ring` (the button). Never: Paper / Shadow, trades, closed by hand (the person did it), data / system notices, research.
`from_inbox` joins the notice's deployment (`ref.dep` → live_deployments mode / shadow). `POST /api/push/test {ring: true}` posts a
"Test ring" notice (safety, alert) that always goes to the phone. Page: Account → Phone notifications → **Test the ring** (`#ph-ring`)
and the rule in words (`#ph-ringwhen`). The sound = the phone's own ALARM tone (Settings → Apps → Lens → Notifications → "Urgent — needs
you" → Sound), repeating until the notice is opened, at the alarm volume. Test (scratchpad) `ring_unit.py` (18).
- **Fix (2026-12-15, "no ring in the phone")**: the Inbox tick and the phone sends ran inside lens-worker's main loop, and a data job (the evening
  update, job 95) runs inside that loop for hours — the test rings waited unsent. Now `worker.notices_loop()` runs them in their own
  thread every 3 s (a notice is handled in ~0.5 s whatever the data jobs do; the 08:00 – 09:30 reminders can no longer be held back).

## 2026-12-15: the new Dashboard; Remind me; a tap goes to the deployment; Notification settings
Owner: "the dashboard is just a junk of data — a proper dashboard with intelligent stats … a complete easy reminder in the Inbox … if a live
goes wrong, take me to that live … proper notification management".
- **`GET /api/dash`** (main.py, own rows through `udb`): `_ratio` = profit ÷ |worst fall| of the quant's latest backtest; `_grade`: losing
  (profit ≤ 0) · fragile (< 30 trades or ratio < 1) · strong (ratio ≥ 3 and risk per trade ≥ 1) · fair (the rest). Returns `grades`, `lead`
  (the top 6 not losing — strong / fair first, then by ratio — each with a 60-point curve `_thin`), `profitable`, `best_ratio`,
  `median_win`, `favourites`, `running` {bt, opt}, `need` (unfinished warn / alert notices) + `need_n`, `unread`, `brokers` [{id, name,
  signed}], `live` (today's P&L live / paper, running, open, trades, rows — only when live is on), `research` (30 days: done, failed,
  running, settings tested, better found, recent), `activity` (30 days, backtests / optimizations a day), `data` (scripts, last day).
  `tested` / `better` are read as numeric (`better` may be a count, never an array).
- **Page** (`dashboard.jsx`, `DASH_CSS` `.db-*`): greeting + Create quant; 5 tiles (Today's P&L or the best ratio · Needs you · Brokers signed
  in · Profitable quants · Research 30 days), each opens its page; Live now (deployments table) | Needs you (the notices, a click opens
  them); Best quants, risk-adjusted (curve, profit, worst fall, profit ÷ fall, win %, trades, the grade word) | Quality of your quants
  (one bar + the four grades in words); Research activity (30-day bars: backtests `--acc`, optimizations `--ret`) | Recent optimizations;
  favourites; the data line. Phone: one column, an odd last tile spans the row.
- **Remind me** (Inbox): `lens_inbox.remind_at`; `POST /api/inbox/{id}/remind` {minutes | tomorrow (09:00 IST) | off}; `inbox.reminders_due`
  (in `tick`) brings it back unread / not done / not pushed with `body.reminded_you`, so the phone gets it again. Inbox reading pane:
  15 min · 1 hour · 3 hours · Tomorrow 9:00, Cancel (`RemindMe`, `.ib-remind`).
- **A tap goes to the place**: `push.from_inbox` url = `/live/{dep}?n=<id>` for live / paper / safety notices with a deployment,
  `/brokers?n=` for broker notices, else `/inbox?n=`; `app.jsx` marks `?n=` read on any page.
- **Notification settings** (Inbox gear `#ib-settings` → `#ns-modal`): this phone (PhonePush), which failures ring (`ring:safety` /
  `ring:broker` in `lens_inbox_prefs.phone`; `push` rings only when not switched off; Test ring always), and each deployment's
  Notifications switch. `/api/inbox/prefs` returns / takes the `ring` rows.
- Tests (scratchpad): `dash_ui.py` 19, `inbox_ui2.py` 26, `push_unit.py` 18, `ring_unit.py` 18, `tenant_test.py` 14, `user_smoke.py` 29,
  `signin_ui.py` 13.

## 2026-12-16: a second script for every research (the parent index, another index, a stock or a commodity) — "only a few conditions"
Owner: "bring the parent index along with the research … a button before all the research — optimization, mutation, adjustment and the deep
research … I choose the additional index, the stock or any script … only a few conditions, not entirely: too many conditions from the
parent would govern the original quant … for an index explain spot or future; for a stock only the spot … reduce the research's start to
the second script's data: my quant is tested for 5 years, SENSEX has data only from 2023 … accurate results, not random".
- **`app/second.py`**: `kind_of` (index · stock (grp fno / spot) · commodity), `sources_of` (index: spot + fut; stock: spot only; commodity:
  spot = its near-month future line), `span(script, source)` = where the data is COMPLETE — spot: the stored days; futures: the first day after
  the last run of more than `GAP_OK` 2 missing days (the yearly day lists' `fut`, checked = the minutes on every day; SENSEX futures stored
  from 11 Aug 2023 with 36 days missing → complete from 15 Dec 2023; NIFTY / BANKNIFTY futures from 10 Oct 2018) — cached `SPAN_TTL` 120 s
  (the laptop's data sit on the slow drive link: the list took 3 s, now ~0.4 s warm, ~4 s cold). `options(index)` = the market's built
  scripts except itself (NSE with NSE / BSE, MCX with MCX), the parent first (`PARENT`: BANKNIFTY ↔ NIFTY, SENSEX → NIFTY, a stock → NIFTY,
  GOLDM → GOLD, CRUDEOILM → CRUDEOIL …), then indices, then stocks. `check(index, {script, source, max}, from, to, warm)` → the job's
  `second` with the research period cut: from ≥ the complete start + max(`WARM` 40, the quant's warm-up) trading days of the second script
  (the same 40 days a backtest loads, so the search's numbers = a later backtest's), to ≤ its last day; < `MIN_DAYS` 120 → refused in words;
  `max` 1 · 2 · 3 (`MAX_TERMS`).
- **API**: `GET /api/second/options?index=` · `POST /api/second/check {second, quant_id | index + period}` (the exact period and why) ·
  `OptIn.second` / `AgentIn.second` = `SecondIn {script, source spot|fut, max 1-3}`; `_with_second` cuts `base.from/to`, `job["second"]`
  (+ `own` = conditions the quant already has on that script — not counted). The manual optimizer and the adjustment research without its
  Mutation refuse it (422, in words). `main.date_window` now also narrows to every other script an indicator reads (its span + the warm-up on
  that script's days), and `_blocks_view` gives an index's `fut_first / fut_last` — the builder's `span` (builder.jsx, `ALL` = every
  script's data) clamps the dates the same way.
- **The cap**: `auto.sec_count(s, script)` (Entry / Exit conditions reading it, through Math / Previous value too) and `sec_room(s, sec)` =
  max + own − now: steps in a row (the LENS Agent, the non-correlated finder) never add up past it.
- **Genetic mutation** (`genmut.gene_pool(…, second=)`): the second script's own genes after the quant's — the raw outputs, the trend sides
  and its day (change from yesterday's close, move since today's open, gap; `SEC_DAY`), on its price line, named "<script> · …", `Gene.sec`;
  no volume ones; never in the formula bank (`gmplan._bank_pick`: a built formula never mixes the two). The cap: Python `_breed_task`
  (`sec_terms` of the gene items) and Rust **core VERSION 24** (`gmsearch.rs` catalogue: `sec_max` + one flag a gene, optional at its end;
  `Br::ok` refuses a genome with more conditions on the second script's genes, formulas through their leaves). A deliberate trial
  (`gmplan.screen`): its genes' prior ≥ `SEC_PRIOR` 0.5 and its best loss filters get up to `SEC_SEEDS` 2 of the first generation's
  seeds — only what is tried first; every quant is judged by its own backtest.
- **Genetic optimization** (`auto.Smart._add_second`, round 1 of each path, after the thin build): `second_setups` — checks in the trade's
  direction on the second script (Super Trend 10·3 5 min / 10·2 3 min, EMA 9 vs 21, EMA 50, up / down on the day, vs today's open, vs its CPR,
  RSI 50 / 55 (45), ADX > 20 for buyers, VWAP only on futures; two-sided: quiet ADX < 20 / 25, wide / narrow CPR, inside yesterday's range;
  exits with OR: below its Super Trend, RSI below 40 (above 60), below yesterday's close) — forward, one per family, each kept only on the
  `_build` rules (goals +3 % on the ranked days, unseen profit within 5 %, Kelly / worst fall no worse, no new fade), until `sec_room` is 0;
  then the rounds tune its numbers like the quant's own. Notes "second" in the steps; `rep.auto.second_added`. `AdjSmart.SECOND_STEP = False`.
- **Adjustment research**: only its Mutation (`AdjMut`): the second script's genes first in the bank (≤ a fifth), `_canon` keeps at most
  `sec_room` adds on them.
- **LENS Agent**: `agent_start` cuts its period; every step's job carries `second` (the cap over all steps).
- **Report** (`runner`): `res.second = auto.second_report(sec, final quant)` — the choice, the cut and why, the final quant's conditions on it
  (Entry / Exit / adjustments) in words.
- **Pages** (`frontend/src/second.jsx`): `SecondPick` (Optimizer — genetic optimization, mutation, adjustment research (choosing it picks the
  Mutation; Ready-made / Optimization + a second script → Start waits with the reason), the finder; the LENS Agent's card): "+ Add a second
  script", the parent chip, a searchable list (kind, parent, data from), the price line (an index: Spot / Futures with words; a stock: spot only,
  said so; a commodity: its near-month future), "At most 1 / 2 / 3 conditions" with why only a few, the exact research period from
  `/api/second/check` ("instead of …: SENSEX futures complete from …"). `SecondCard` (`#opt-second`) on the result page and the agent's report.
  Edit and run again keeps it (`prefillOf.second`); the running job's line names it.
- **Checked** (scratchpad): `sec_unit.py` 35 (spans = the minutes, the list, refusals, the cut, genes, counters, every ready-made check runs);
  `sec_engine.py` on real blocks — A copy-38 + NIFTY spot (genetic mutation: Rust CHECK = Python bit for bit with the NIFTY genes, every hall
  quant ≤ 2, the pick run as a NEW quant (fresh Market) = the report ₹1,17,499.50 / 127), B a NIFTY quant + SENSEX futures (genetic
  optimization: period cut to 13 Feb 2024, pick = a fresh backtest, dates pass), C BN 3N + SENSEX (adjustment Mutation: 1 adjustment
  condition on SENSEX, entry untouched, = a fresh backtest), D Q594 / Q550 both engines (= fresh backtests), E the add path forced open
  (2 added — 1 entry + 1 exit — never more; the words), F 5 hall quants reading NIFTY futures = fresh backtests to the paisa; `sec_ui.py`
  (browser + API as the laptop test account).

### 2026-12-16 (later, owner): tick boxes for spot / futures, a 0 – 40 % share instead of a count — SUPERSEDES `source` / `max` above
Owner: "a check box to choose both futures and spot, or only one … if it only has the spot, restrict to that … don't allow NSE data with MCX
or vice versa … no condition count: a slider 0 to 40 % to use the index in the entry, exit, adjustment — no strict 3".
- `SecondIn {script, sources: [spot | fut] (1 – 2), pct 0 – 40 (default 20)}`; `second.check`: every ticked line's span, the start = the one
  whose data starts last (+ WARM), the end = the earliest end; a stock / commodity: spot only (futures refused); NSE ↔ MCX refused in words.
- **The share rule** `auto.sec_ok(s, sec)`: (conditions reading the second script − the person's own `own`) × 100 ≤ pct × all conditions
  (Entry, Exit, the adjustments' when) — `auto.n_conds`, `sec_count` (all three places). Used by the genetic optimization's `_add_second`
  (a candidate must keep it), genmut `_breed_task`, Rust `Br::ok` (core 24: the catalogue carries pct, own, the adjustments' total and
  second-script count, gene flags and the quant's own term ids that read it — `gmplan.catalogue`), the adjustment Mutation's `_canon` (the
  built quant checked exactly, the last second-script add dropped until it holds). pct 0 = nothing added (genmut / AdjMut skip its genes).
- Genes / checks on each ticked line: "NIFTY · …" (spot), "NIFTY futures · …" (futures); `second_setups` families per line (`spot:` / `fut:`).
- Report: `sources`, `pct`, `added`, `n_all`, `share`; page: tick boxes (`#sec-src label[data-src]`, the last one locked, a stock's futures
  locked "spot only"), the slider `#sec-pct` (0 – 40, step 5), the card's chips "up to X %" and "used a of n · y %".
- Checked again: `sec_unit` (strict sources, the share maths, both lines' genes), `sec_engine` A – F (every hall quant keeps the share, the
  Rust CHECK, every pick run as a new quant = the report), `sec_ui`.

## 2026-12-16: the official Lens logo (owner: "keep this as the official logo for the Lens alone — change the Lens logo everywhere … bring the exact image I have shared, don't alter anything — logo, tab logo, mobile logo")
- **The file**: `frontend/public/brand/lens-logo.png` — the owner's own picture (1254 × 1254, saved by him), never edited. A first try that redrew it
  as vectors was rejected and removed (no SVG logo any more).
- **Every icon = that picture, only resized** (scratchpad `logo/apply_logo.py <image>`, Pillow LANCZOS, no corners). After "slightly zoom
  the logo" the icons were cut 1.3× from the first picture; the owner then saved a second picture (black background, a dotted circle, the
  art filling the frame — `lens-logo.png` since 16 Dec 00:08), used as it is (`ZOOM=1`).: `icons/icon-192`,
  `icon-512`, `maskable-512` (the picture already keeps its art inside the safe circle), `apple-180`, `brand/favicon-48` (the tab: index.html
  links favicon-48 + icon-192). `ui.jsx Logo` = `<img>` of icon-192 (≤ 96 px: the side menu, the sign-in) or the file itself; the offline page
  and the Mobile app pop-up read icon-192; Hyperplane's `frontend/src/lens.jsx LensMark` (the Lens admin tab) = the picture at 64 px as a data URI.
- **The one exception Android forces**: the status-bar notification icon (`icons/badge-96.png`, `deploy/android/notify-icon`) is drawn by Android
  as one white shape — it stays a white outline of the logo (a colour picture there would be a white square).
- **The Android app** (APK 1.0.1, versionCode 2 — rebuilt 16 Dec with the owner's second picture, black background, saved 00:08, `APP_LATEST` 2 in phone.jsx so the 1.0.0 app is asked to update): its launcher icon and
  splash come from icon-512 / maskable-512 (`ICON_HOST=http://host.docker.internal:8081 bash lens/deploy/android/build-apk.sh` takes the
  laptop's icons before they are deployed).

## 2026-12-16: the notification control centre; nothing moves to Reviewed by itself; tabs by kind; swipe on a phone
Owner: "I turned off Research and still got it in the Inbox — the control centre is not working … the clear meaning of each check box … it
must work properly … don't move any notification to Done without me (change it to Reviewed) … keep data login, system issues and issues
under Action; Updates only for the research … the control centre under My profile … the list of notifications for a live failure, an
optimization failure, a data failure … in the mobile inbox swipe right and left to see the previous and next notification".
- **Control centre** (`inbox.jsx ControlCentre`, `/notifications`; account menu "Notification control centre" `#acct-notif`; the Inbox gear):
  the key (`.ns-key`), **Everyday notices** (`#ns-cats`: Live trades · Paper trades · Orders & safety (by hand) · Data login ✓ (admins) ·
  Research finished — In the Inbox / On my phone) and **Failures — each one on its own** (`#ns-fail-t`, grouped Live trading · Research ·
  Data & system (admins); In the Inbox / On my phone / Rings like a call for the live ones), this phone (PhonePush, its category boxes moved
  here), each deployment's trades (NotifyToggle). Inbox off locks the phone + ring switches; saved at once.
- **The rule** (`inbox.FAILS` catalogue, `rule_of(cat, kind, sev)`, `wanted(prefs, …)`): a failure follows ITS row (on by default), an
  everyday notice its category — research / data-login notices are failures only when not plain info. `inbox.post` does not post a notice
  switched off (`lens_inbox_prefs.inbox`, new column) — so nothing in the Inbox and nothing on the phone; `push.from_inbox` sends only what
  the phone prefs allow and rings per the failure's `ring:<rule>` (older `ring:<cat>` as the fallback). `/api/inbox/prefs` returns `cats`
  (everyday), `fails` and the older `phone` / `ring` lists; POST takes `inbox` / `phone` with category or failure keys and `ring:<key>`.
- **Resolved, not Done** (`lens_inbox.resolved_at`): `inbox.resolve` / `resolve_admins` (were done / done_admins — a broker or data
  sign-in that succeeds, prices back) mark it resolved with a new title; it stays in its tab until the person clicks **Mark reviewed**
  (done_at). A re-posted key clears resolved_at.
- **Tabs by kind**: Action (safety · broker · data · system) · Trades (live · paper) · Updates (research only) · Reviewed; "Resolved" shown on
  the row and the notice; the status flow ends "Reviewed by you".
- **Phone**: previous / next (`#ib-prev`, `#ib-next`, "n of m") and a swipe left / right on the open notice (`useSwipe`; `#ib-detail`
  `touch-action: pan-y; overscroll-behavior-x: contain` — without it the browser took the right swipe). The same in Hyperplane's Inbox.
- Tests (scratchpad): `inbox_cc.py` 30 (the switches really stop posting / pushing, a failure on its own row, resolved vs reviewed, tabs,
  next / swipe on 400 px), `inbox_ui2.py` / `dash_ui.py` updated to the new rules, `inbox_unit`, `push_unit`, `ring_unit`.

## 2026-12-17: Portfolio intelligence — the portfolio manager rebuilt (step 1 of 4)
Owner: "the current portfolio manager is completely the worst … the best suggestion by the filter first … remove the unwanted AI summaries …
start with the capital, drawdown, overall profit stats, the graph, then the drawdown, then the basic stats … the lot sizes that bring the best
Kelly, the steadiest, the best standard deviation, less drawdown along with the proper diversification ratio … the 1 crore permutation and
combination engine … the engine in Rust, even for ₹100 Cr … remove 'Portfolio optimizer — less money for more profit' … the data table like the
quant's at the end … research how the best quant firms manage a portfolio". Plan (4 steps): `~/.claude/plans/jazzy-chasing-wave.md`.
Step 1 (this round) = the engine + the new page. Step 2 = the global auto search (all the person's quants → the ones that improve the
portfolio) + the losing-month map; step 3 = Move to live (grouped deployments, lots above 100 with order slicing) + Inbox alerts (fading,
a quant past its backtest drawdown, the portfolio near its limit) + pod-style risk budgets; step 4 = portfolio-aware research (mutation /
genetic optimization fitness = the gain to the portfolio).
- **Engine** `engine/pf.py` (the reference, every number the page shows) + `core/src/pf.rs` (the lot search; core VERSION 25:
  `lc_pf_eval`, `lc_pf_search`). `pm.py` keeps only its helpers (quant_days, traits, read_volumes / capacity, groups); the old analysis
  (made-up 1-in-N stretches, Sizer, optimizer, stress, ladder, rules, quants worth adding) is removed. Runner: `pf.run(..., threads=speed(c)[1])`.
  - Matrices on the common days at 1 unit (the quant as built): P profit, LO the day's worst point, KM money tied up, KW (wins, win sum,
    losses, loss sum) of the trades closed that day (Kelly), calendar months. Correlation shrunk by Ledoit-Wolf on the standardised columns
    (`shrunk`); look-alike groups from the raw correlation (`pm.groups`, ≥ 0.5).
  - Numbers of a lot set (`evaluate` = pf.rs `metrics`, checked equal to 7e-15 on 1,000 sets): profit, max drawdown on the closes (= the
    quant page), the worst fall inside a day (constraint), the busiest day's money, losing months / months, worst month, loss depth,
    Sharpe, daily sd, steadiness (R² of the curve, 0 when it lost), Kelly fraction (the quant page's kellyScore before × 5), diversification
    ratio (Σ nσ ÷ portfolio σ), the largest quant / group risk share.
  - Rules: HARD — worst fall inside a day ≤ the drawdown limit · busiest day's money + the limit ≤ capital · lots ≤ the market's typical fill
    (`capacity_med`, the "within what the market can fill" mode). SOFT (penalty 4 × the overrun × the goal's own size — whole lots can't
    always meet it): one quant ≤ 25 % of the risk (or 1.2 ÷ profitable quants), one group ≤ 40 %.
  - Goals (`GOALS`, pf.rs `objective`): balanced (profit a year ÷ drawdown × steadiness × (1 − losing months share) × diversification),
    best Kelly, steadiest, lowest volatility (lowest daily sd) and least drawdown (both keep a profit floor = 60 % of balanced's — soft,
    heavily weighted), most diversified (the ratio), fewest losing months (then the smallest losses). The profit breaks near-ties (≤ 5 %).
  - Search (pf.rs): simulated annealing on whole lots (moves ±1 / ±5 % / ±25 % on one quant, a quarter also moving another quant the other
    way by the same risk), every move worked out incrementally (one quant's column), start = 1 ÷ risk lots scaled up while the hard rules
    hold. Per goal on 2 + 2R histories (R = 24): the real one, its first 70 %, R made-up histories of each (blocks of 10 real days, months =
    21 days). Deterministic for a seed whatever the threads. Budget `pf.BUDGET` 1 crore per mode (÷ goals ÷ histories).
  - The recommended lots (`blend` + `fit`): the made-up histories' picks, each brought to the same total risk, averaged without the highest /
    lowest 20 % per quant (resampled efficiency — averaging raw lots let a few lopsided histories drag the mix), then sized on the real days:
    a growing goal takes the largest size that keeps the hard rules while no quant / group takes more risk than the mix itself (+ 3 points)
    — past that, quants at their market limit stop and the rest pile up; a floor goal takes its best number. Found by measuring: the score
    alone chose tiny sizes (rounding noise), a 2 % score window stopped far below the limits.
  - Both modes: within the market's fill and (when any quant has a market limit) without it — `goals` / `goals_free`.
  - Tested on unseen days: the same method on the first 70 % only, its lots on the last 30 % (`unseen`), with the person's own lots there.
  - Each quant: the deflated Sharpe ratio (Bailey & López de Prado 2014; trials = the person's finished quants, the job's `n_trials`;
    `dsr`), fading (its last 20 / 100 trades against the earlier ones, 2,000 resampled averages — both low = fading, only 20 = bad patch;
    `decay`), the market it earns in (its index's daily candles: trend up / down / sideways × calm / wild; `regimes`).
- **API**: `PmSettings.goal` (the goal shown first); the analyse job carries `n_trials`; `PM_COLS.goal_m` (the list's profit / drawdown).
- **Page** `pm.jsx` (rewritten): Setup (quants, your lots, capital, drawdown you accept, market share per order — months / safety level
  gone) → "Best lots for your goal" (`#pm-goals`: Your lots + 7 goals, each with profit / drawdown / losing months; `#pm-free` = within what
  the market can fill; `#pm-limited` what stops the lots) → headline tiles (`#pm-head`: profit, max drawdown vs the limit, in trades / kept
  aside / free, losing months + worst month, Kelly + Sharpe, steadiness, diversification + largest share, lots) → profit + drawdown charts
  (`#pm-pnl`) → months (`#pm-month-card`) → the quant page's statistics (`#pm-stats`) → lots by quant (`#pm-lots`: editable, market
  fill, share of risk, kept in n of 24 histories, profit at these lots, luck check, fading, earns most · loses most; "Make these my lots"
  saves the sizes + the goal) → tested on unseen days (`#pm-unseen`) → how the quants move together (`#pm-corr`, folded) → transactions
  (`results.Trades`). The headline is worked out in the browser for any lots (`numbersOf`, the engine's rules; = the engine's numbers for
  its lots). Removed: verdict / checklist, Try sizes, "Portfolio optimizer — less money for more profit", stress, rules, the ladder, quants
  worth adding, the long / short shared-capital switch; 84 unused `.pm-*` styles. Older analyses say "press Analyse again".
- **Measured** (laptop): the owner's portfolio 9 (8 quants, 989 days, ₹1 Cr / ₹20 L): 2 crore lot sets (both modes) in 14 – 18 s on 12
  threads (~2 million a second; one thread ~0.3 million). Within the market's fill Balanced ₹58.6 L, drawdown ₹0.3 L (the owner's lots ₹18.3 L);
  without it the capital binds (Balanced ₹15.8 Cr, drawdown ₹6.8 L). Every quant there is limited by the market at BANKNIFTY monthly options.
- **Tests** (scratchpad): `pf_unit.py` 32 (Rust = Python on 1,000 lot sets, every goal keeps the rules, 1 thread = 8 threads, a perfect
  hedge → 0 losing months, a losing quant gets 0, the limit holds, least drawdown falls less with ≥ 60 % of the profit, the recommended lots
  use the room); `pf_real.py` (the owner's portfolio, read-only); `pf_ui.py` 30 (the test account's 6 quants: buttons, lots = the engine's,
  headline = the engine's profit, every goal within the limit and the capital, edit → follows / back, market switch, unseen, correlation,
  transactions, Make these my lots + reload, the list, phone 400 px, console).

## 2026-12-17 (later): Portfolio intelligence steps 2 – 4 — the auto search, the losing map, Move to live + the live watch, research for the portfolio
Owner: "continue with the other steps" (plan `~/.claude/plans/jazzy-chasing-wave.md`).
- **Step 2 — the global auto search** (`pf.auto_search`, `extend`, `best_add`): the person's other finished quants (the analyse job's `others`,
  now up to 500; loaded only when their backtest covers ≥ 70 % of the portfolio's period — `COVER`), each added to the saved goal's lots
  (`settings.goal`, within the market's fill) at its best number of lots (1, 2, 3 … then 3 % apart until a rule breaks), kept when the goal's
  number rises. Left out: quants that lost money, near-copies (correlation > 0.95, `COPY_RHO`) of a portfolio quant or of one already listed.
  The market limit is read only for the 15 best (`caps_of` → `read_volumes`), which are then scored again within it. Up to 10 listed
  (`ADD_SHOW`) with what each changes (profit, drawdown, losing months), `fills` (losing months turned positive), its correlation with the
  portfolio and the kind of day it earns most on; the best set (`ADD_SET` 5) adds them one at a time, each checked with the ones before.
  Report `auto` {scanned, eligible, goal, base, list, set}. Page `#pm-auto` (Add → the quant joins at its lots and a new analysis runs;
  "Add all n" for the set).
- **The losing map**: the market days of the portfolio's main index (its most common one) — `cells` {index, days} — and on the page
  (`#pm-lose`, in the browser for any lots): profit by kind of day (rising / falling / sideways × calm / wild; the weakest first) and the
  worst months with the quants that lost most and the month's main kind of day.
- **Step 3 — Move to live** (`POST /api/portfolios/{id}/live` {mode paper|live, account_id, shadow}): one deployment per quant with lots,
  named "<portfolio> · <quant>", at the saved lots (`Make these my lots`), `live_deployments.portfolio_id`; all or nothing (one refusal →
  none made, the transaction rolls back); refused while the portfolio already runs (409). `_deploy_one` = the Deploy button's own checks
  (`deploy` calls it). Lots per deployment 1 – 1,000 (was 100; DB check widened once in paper.SCHEMA; the Deploy dialog too) — orders are
  sliced at the freeze quantity (orders.slices). Page: Move to live (`#pm-golive`, `LiveDialog` `#pm-live-modal`), "Running from this
  portfolio" (`#pm-deps`, links to each deployment); `GET /api/portfolios/{id}` returns `deployments`.
- **The live watch** (`live/pfwatch.py`, run by `inbox.tick` right after each market's day summary): each portfolio deployment's closed P&L
  by day is kept in `live_dep_days` (row policy like live_events; `inbox.day_pnl` = the day summary's own sums, shared). Alerts (Inbox,
  category safety, each its own row in the notification control centre): `pf_qdd` a quant's live fall from its high ≥ its backtest's worst
  fall at its lots (warn; ≥ 1.5 × alert); `pf_fade` its last 20 traded days under half the backtest's pace on traded days and below 1 in 20
  of 2,000 resampled stretches of its backtest days; `pf_dd` the portfolio together ≥ 50 % of the drawdown you accept (warn), ≥ 100 % (alert —
  the only one that rings). A level is posted once (again only when it rises); back at a new high / its pace → resolved (stays until
  reviewed). The words say what a multi-manager desk does there (halve the lots / stop and look again) — Lens never changes a lot or stops a
  deployment by itself. Portfolio notices open the portfolio (inbox.jsx: kind `pf_*` → `/pm/<id>`).
- **Step 4 — research for the portfolio** (`#pm-research`): starts the non-correlated finder (`method genmut` + `corr_refs`, corr target 0.3)
  from a quant of the portfolio, against the portfolio's other quants on the same instrument (the finder's rule); the default start is a quant
  whose instrument has another quant in the portfolio; the budget from the admin's search limit (10,000 … 10 lakh). Its result, run as a new
  quant, is checked by the next analysis's auto search. (A portfolio-wide fitness inside the mutation itself is not built — the finder works
  pair by pair against each reference.)
- **Tests** (scratchpad): `pf_unit.py` 37 (+ the auto search: a perfect hedge of the portfolio first, it fills 10 losing months and lowers the
  drawdown; a copy and a losing quant left out; the best set; the market limit caps the added lots); `pfwatch_unit.py` 14 (laptop DB, the
  test account, paused deployments: past the backtest's fall warn → alert, no repeat, the portfolio at 50 % / 100 %, fading, resolved at a new
  high, the control-centre switch, MCX close leaves NSE alone, row policy); `pf_ui.py` 42 (+ the losing map, the auto search on the account's
  other quants, Add → joined + re-analysed, the finder started and cancelled, Move to live Paper → 4 deployments at their lots, a second one
  refused, removed); `inbox_unit`, `ring_unit` unchanged.

## 2026-12-17 (round 3): Lens recommends, the playbook, long + short on one capital, slippage, a quant built for the portfolio, live at the page's lots, faster
Owner: "long and short can hold the same capital — give this button … the portfolio manager is good but not great … create a quant that
brings more value to the portfolio … the slippage option … I still couldn't find any intelligence — in which way can it help me make more
profit … the live button takes only 1 lot … use the Rust engine even for the small combinations … read how the funds manage ₹1,000 crore".
Research read (round's sources): volatility-managed portfolios (Moreira & Muir 2017 and the replications that find it period-dependent),
trading the equity curve (practitioners: mostly hurts unless losses cluster), drawdown control (Grossman & Zhou 1993, CPPI), regime-switching
allocation (Shu, Yu & Mulvey 2024), pod-shop risk budgets, NSE SPAN netting. Conclusion used: none of these is right for every book, so each is
TESTED on the person's quants (chosen on the first 70 %, judged on the last 30 %) and only what wins there is suggested.
- **Playbook** (`engine/pfplay.py`, report `play` {base, levers}): vol (monthly ×target ÷ trailing swing, window 20/40/60, cap ×1/×1.5),
  brake (half lots at 25 / 50 % of the limit until a new high), equity (a quant waits while its shadow curve is under its 20/40/80-day
  average), regime (a quant sits out the day after a kind of day it lost on — first part only), budget (lots × √(profit share ÷ risk share)
  at the same drawdown as now), compound (lots × (capital + profit) ÷ capital, monthly; verdict "info"). Whole lots, never above the market
  limit (`CAP`). Verdict helps = on the unseen days profit ÷ drawdown ≥ 5 % better keeping ≥ 90 % of the profit, or ≥ 5 % more profit with
  ≤ 5 % more drawdown. Each with a 300-point curve (as it is vs with it). Page `#pm-play` (a row opens its `VsChart`).
- **Lens recommends** (`pf.advise`, report `advice`, page `#pm-advice` right under the goals): the saved goal's lots vs yours (only when they
  also win on the unseen days) · the auto search's best quant (Add it) · the playbook ideas that help (vol: this month's factor; equity: the
  quants waiting now) · quants to watch (fading, or a luck check under 80 %) · long + short on one capital when it frees ≥ 5 % of the capital ·
  the market limit leaving capital free. Sorted by the money a year.
- **Long and short share the capital** (settings `share`; `pf.share_capital` = pm.jsx buildBook's rule: one side at a time, first come first
  served by minute; the trades it leaves out leave the profit; `side_of`): the day's money = the larger side + the both-ways quants — Rust
  `St.k / ks / kb`, `Par.share` (pp[7]), Python `evaluate`; the page's headline (`numbersOf`) and the charts (`buildBook`) the same. Report
  `share` {on, sides, left_out}. Switch on the result (`#pm-r-share`, analyses again) and in the setup (`#pm-share`).
- **Slippage** (settings `slippage_pct`, None = each backtest's own; `pf.slip` = stats.js withSlippage): applied to the portfolio's and the
  auto search's trades before anything; the page's trades the same (`withSlippage` with each run's own s0). Field on the result (`#pm-r-slip`,
  "Apply and analyse again") and in the setup.
- **A new quant for the portfolio** (`POST /api/portfolios/{id}/build` {quant_id, budget, lots, target 0.3}): the non-correlated finder
  (`_smart_start(..., series=)`) from ANY of the person's quants, kept away from the whole portfolio — its daily profit at the page's lots,
  every instrument (job `corr.series` {days, pnl}; `auto.Smart._refs` maps it by date; `corr_on` with refs or series; corrfind accepts it).
  Page `#pm-research` "Build a new quant for this portfolio" (replaces the pair-by-pair start).
- **Move these lots to live** (`#pm-golive` in the lots table): `PmLiveIn.lots` — the lots ON THE PAGE (goal / edited), not the saved sizes;
  the dialog lists each quant's lots and its own lots × lots.
- **Speed**: core VERSION 26 `lc_pf_batch` (many lot sets on all cores) — `fit` and `best_add` scan in one batch instead of Python one by
  one; the search's evaluations a history = min(the budget's share, 3,500 × quants) (a 4-quant portfolio 9.8 M instead of 2 crore); the market
  limits cached per backtest (`pf_caps`, CLOSED to the web role) — an analysis again skips the blocks' volumes. Laptop: the test account's 4
  quants 12 s → 6 s; the owner's 8 quants 12.5 s.
- **Measured** on the owner's portfolio 9 (₹1 Cr / ₹20 L): recommends the Balanced lots (₹16.2 L a year vs ₹4.7 L, still ₹12.8 L vs ₹3.7 L on
  the unseen days), budgeting helps (₹15.5 L vs ₹14.3 L unseen at the same drawdown), Q432 fading, ₹76 L free (the market limits); vol targeting,
  the brake, the equity switch and regime lots did NOT help these quants on the unseen days.
- **Tests**: `pf_unit.py` 43 (+ shared capital Rust = Python 500 sets, the money smaller with it, batch = one by one on 8 threads, slippage
  1 % = 79 and back, the long / short rule's known case); `pf_ui.py` 37 (+ recommends, the playbook rows + chart, build → the finder against the
  whole portfolio's 580 days, live at the page's lots, slippage 1 % → analysed again + less profit, the shared-capital switch kept); unchanged:
  `pfwatch_unit` 14.

## 2026-12-17 (round 4): When to scale up, settings that follow at once, a quant's own slippage, cleaner buttons
Owner: "slippage and the shared capital search again every time — is it needed? … slippage for each strategy as well … if I gave 1 before the
search and 1 after, does it become 2? … bring the scale-up option — the major one, I was losing most of my money in the scaling — can an
indicator on the P&L tell where to scale, how do big companies scale at the right time … still I don't see the intelligence … bugs in the
slippage … the UI has too many buttons and the buttons are not good".
- **Settings follow at once** (pm.jsx `cfg` {slip, slipQ, share}): changing the slippage, a quant's own slippage or "Long and short share the
  capital" re-prices YOUR LOTS in the browser at once (`buildBook(res, map, cfg)` → the day × quant profit `Pm`; `numbersOf(…, Pm, share)`,
  the charts, the lots table, where it loses); a bar (`#pm-preview`) says the best lots were searched at the old settings, with Undo and ONE
  button "Find the best lots for these settings" (`#pm-research-lots` → saved + analysed). Checked: the preview = the engine's numbers at the
  same settings (₹3.24 L vs ₹3,23,886).
- **Slippage replaces, never adds** (said in its (i)): the setup's field and the result's field are the same setting; 1 % is 1 % whatever the
  backtest used (`pf.slip` / `withSlippage` take the run's own out first).
- **A quant's own slippage** (settings `slippage_q` {quant id: %}, 0 – 5, the portfolio's own quants only — `_pm_check`): its own, else the
  portfolio's, else its backtest's. Lots table column (placeholder = the default, "backtest x %" under it); report `slippage_q`, `s0`.
- **When to scale up** (`engine/pfscale.py`, report `scale`, page `#pm-scale`) — target = the saved goal's lots, rungs ¼ · ½ · ¾ · full (whole
  lots, ≥ 1 for a quant in the portfolio, within the market):
  - unit = the full lots' worst fall on the first 70 %; the bad 3 months (1 in 100 of 2,000 made-up 3-month stretches) → `safe` (≤ 1).
  - `states`: what the next 20 trading days earned after each state of the curve at its close (a new high; under ¼, ¼ – ½, ≥ ½ of the worst fall
    below the high; above / below its 20-day average; after 5 winning / 3 losing days) vs any 20 days; "more than luck" = 2,000 random sets
    of the same size, p < 0.05 and n ≥ 30 (overlapping windows — a guide).
  - `rules` (settings chosen on the first 70 % by profit ÷ fall, judged on the last 30 %): full from day one; ladder "earn your way up" (up
    after X × the worst fall at the current rung in profit since the last step, X 0.5 / 1 / 2; down after a fall of Y × it, Y 0.5 / 1); trend
    (the curve above its 10/40 or 20/60-day averages, a step at most every 20 days, down below the long one); compound (monthly); hot (the
    trap: full size after 10 winning days or a month twice the average). Recommended = ladder or trend, the better unseen profit ÷ fall.
  - `today`: the recommended rule's rung now, its lots, the profit still needed for the next step and the fall that steps it down.
  - Lens recommends adds: scale by the recommended rule (when it beats full size on the unseen days), the hot-streak trap, the safe size, and
    the timing evidence (the states that are more than luck — or "no timing pattern stronger than luck: scale by fixed steps").
- **Live: confirmed steps** (`pfwatch._scale`, safety · `pf_scale`, keys `pf-scale-<pid>-up|down-<rung>`, each step posted once): the live
  rung = the live lots ÷ the target lots; a step up only after the live profit ≥ X × the worst fall at this rung AND ≥ 20 traded days at
  ≥ 70 % of the backtest's pace (at the live lots) AND the curve above its 20-day average; a step down after a fall of Y × it. Advice only.
- **Buttons**: one look for action buttons in the portfolio pages (`.pm :is(button.sm, button.primary)` 30 px, 8 px radius, accent primary),
  text links (`.lnk`) for the actions inside cards (recommends, the auto search's + Add, Back to …); the playbook rows open with a chevron
  (no Chart buttons); the lots table: "Save as my lots" + "Move to live" (primary) only, 6 columns (lots with "n lots · market m", slippage,
  share of risk + kept in, profit, "What Lens knows": luck · fading · earns / loses on).
- **Tests**: `pf_ui.py` 44 (+ the slippage preview without a search, a quant's own 2 %, Find the best lots → searched at 1 % + Q's 2 %, the
  preview = the engine's numbers, the shared capital at once then searched with the slippage kept at 1 %, When to scale up: 8 states / 5 rules /
  a rule's curve, recommends says how to scale); `pfscale_watch_unit.py` 4 (no step before 20 live days; step up at the pace + above the average;
  not posted twice; step down after the fall); `pf_unit` 43, `pfwatch_unit` 14 unchanged.

## 2026-12-17 (round 5): Deploy at the top, auto-compounding (tested, live), the live portfolio
Owner: "where is the deploy button for the portfolio — paper or live? … the best portfolio manager: it holds the data and the P&L … an auto
compound in live: it tracks my amount in the account and the quants and compounds to the next level by itself with a proper drawdown …
first proper testing: in any situation it never compounds the wrong way; compounding can bring a loss too … how did compounding work in the
past, how much drawdown … safe, aggressive … all must be safe, never wipe my investment — the return OF investment matters most".
- **Deploy** (`#pm-deploy`, top of the result; also "Deploy these lots" in the lots table): the dialog — Paper / Live (+ Shadow), the lots on
  the page, and **Auto-compound** Off / Safe / Balanced / Aggressive (`PmLiveIn.compound`) with each mode's history + 1,000-year figures.
- **The compounder** (`engine/pfcomp.py`) — ONE rule (`step`, numpy over any number of accounts) for the backtest, the made-up years and the
  live account. Size f × the 1× lots (1× = the lots the capital supports — the saved goal's in the report, the deployed lots live):
  compound only out of profit (base = (C0 + reinvest × profit) ÷ C0; under the start the size stays — a dip must not cut a 1-lot book to 0) ·
  the brake (half once the fall from the high ≥ brake × the limit, the limit growing with the account) · the protected floor C0 − floor × L,
  the REAL size (`eff`: whole lots, ≥ 1 a quant) capped so a bad 3 months at 1× (`unit_risk`, 1 in 100 of 2,000 made-up 3-month stretches)
  can not cross it, at / under it STOP · up only at a new high, +¼ a step, every 5 trading days at most; down at once · ≤ F_MAX 20, ≤ 1,000
  lots, the money (the busiest day at f ≤ the account), each quant within its market fill. Modes: Safe (reinvest ½, brake 30 %, floor ½ L) ·
  Balanced (¾, 40 %, ¾ L) · Aggressive (all, 50 %, L). Compared with "No compounding" and "Compound everything (no protection)".
  Report `compound` {C0, L, U, modes [{hist (end, return, worst fall ₹ / %, lowest vs the start, worst month, steps, stop), boot (1 year: ends
  under the start, touches the floor; rougher × 1.5 the same; the 5th percentile end), safe, start_f, floor, curve}], recommended (the most
  return among the safe), market_bound (the market can not fill 2× these lots — said on the page)}. Page `#pm-comp`.
- **Found by the tests and fixed**: proportional shrinking under the start rounded a 1-lot book to 0 lots after a 0.01 % dip → frozen below
  the start for ever (47 % of the made-up years on the owner's 1-lot portfolio). Now: under the start the size stays, each quant keeps ≥ 1 lot,
  and the risk checks use the real size.
- **Live auto-compounding** (`main._pm_compound`, `POST /api/portfolios/{id}/compound` {on, mode, capital}; `pfwatch.compound`): the state
  in `settings.compound` {on, mode, start, C0, params, state, lots1, cap, last_day, log} — server-side only (pm_update keeps it; never from
  the page). After the close of the portfolio's last market: each new closed day of `live_dep_days` steps the state; lots = `lots_at(lots1,
  f)` written to a deployment only when it holds nothing overnight (`state.carry`; lens-live rebuilds it on `updated_at`), logged as a
  live event `lots`, an Inbox note (live · `pf_comp`); at the floor every deployment paused + `safety:pf_floor` (rings).
- **Live portfolio** (`#pm-livebox`, replaces the deployments strip): live profit / drawdown, each deployment's lots and live profit, the
  compounder's state (size, account, high, floor) with Safe / Balanced / Aggressive, the money for the portfolio, Turn on / off, the last steps.
  `GET /api/portfolios/{id}` adds `live` {days, by_dep}.
- **Tests**: `pfcomp_unit.py` 29 — every rule on every day of 600 accounts × 500 days × 3 modes × normal / ×1.5 / ×3 rougher markets (up only
  at a new high, ¼, 5 days apart · the real size within the floor's cushion · stopped stays stopped · the brake · the profit, the money, the
  size cap, each quant's market · never frozen at 0 lots), a crash 5 × U (stop + stay stopped), gains then losses (compound-everything ends
  under no compounding; the protected one does not, keeps the floor, steps down), a 1-lot book after a dip keeps trading, live (1 account) =
  the batch; `pfcomp_live_unit.py` 10 (laptop DB, paused deployments: on, steps, = the tested rule, a held trade keeps its lots, no step under
  the high, the floor pauses + rings, off keeps the lots, the state never from the page); `pf_ui.py` (+ Deploy at the top with Safe, the
  compounder on, the live portfolio card, Turn off, the compounding table); `pfwatch_unit`, `pfscale_watch_unit`, `inbox_unit` unchanged.
- **On the owner's portfolio 9**: the market already caps these Bank Nifty lots at 1× (`market_bound`) — compounding has no room there; the
  test account's free lots: Safe +180 % (worst fall 2.4 %), Aggressive +231 % (3.6 %), never under the start, 0 % touched the floor.

## 2026-12-18 (round 6): one "Grow the size", the playbook card gone, the deploy pop-up fixed, the order manager at scale, Advanced setup
Owner: "why is this option needed — market share per order … even 100 portfolios and 1,000 quants, all must go via the Lens order manager, 10
orders a second … in the compounding Safe shows 0 … what is the difference between scaling and compounding — combine both … what is 'What
else could earn more' — is it really needed … the worst experience deploying to live — it opens somewhere".
- **Grow the size** (`Grow`, `#pm-grow`) = compounding + scaling in ONE card: the modes (No compounding · Compound everything · Safe · Balanced ·
  Aggressive, the live rule) + the hot-streak trap as a row (account end and fall vs one steady size, from `pfscale` "hot"/"full"), the chart in
  PROFIT (no jump from ₹0 to the capital), and "Is there a better moment to add size?" folded (`#pm-when`: the curve's states, more than luck
  or not). The separate scaling card, its rules table (ladder / trend) and the live step notices (`pfwatch._scale`, `pf_scale`) are REMOVED —
  only the compounder changes lots live. Advice: "Grow the lots with <recommended> compounding" (when not market-bound and better than
  none), the trap, the timing evidence.
- **"Safe shows 0"**: the goal lots use your whole drawdown; Safe risks only half of it. When even one lot of each quant risks more than its
  cushion it can not start — the row now says "can't start …" (why, and what to do) instead of zeros, and the deploy dialog disables it. An
  analysis made before compounding says "Analyse again".
- **The playbook card** ("What else could earn more") is removed from the page: the six ideas are still tested (engine/pfplay.py) and only
  one that HELPS shows, in "Lens recommends".
- **The deploy dialog** used a style name that does not exist (`modal-bg`) and so was drawn in the page instead of over it. Now the app's own
  pop-up (`modal-back` / `modal-b`, centred, `aria-modal`), Esc closes, after deploying the page brings the Live portfolio card into view.
- **Advanced setup**: "Market share per order" folded under "Advanced — how big one order may be" with what it does (the market limit on
  lots: 10 % over 3 min the usual; it matters only once the lots are large).
- **The order manager at scale** (`live/orders.Desk.use`, `paper.py` attaches each deployment): every order of every deployment on a broker
  account goes through ONE desk queue at most `max_ops` 8 a second (the brokers allow 10), exits and cancels first — already so. NEW: the
  account's safety caps (30 new orders a minute, 300 a day — set after the 2026-12-14 runaway exit) now grow with the deployments the desk
  serves: 10 a minute and 60 a day each (never under 30 / 300, never over 8 × 60 = 480 a minute). Per-leg cap (40) and refusals in a row (3)
  unchanged. Needs lens-live restarted (`deploy.sh --live` outside a session). `desk_caps_unit.py` 5. (`orders_unit.py`'s target-at-the-broker
  check is stale since 2026-12-14 — it fails the same on the old code.)
- **Tests**: `pf_ui.py` (+ Advanced folded, one grow card, the dialog a centred pop-up + Esc, the trap row, the evidence), `pf_unit` 43,
  `pfcomp_unit` 29, `pfcomp_live_unit` 10, `pfwatch_unit` 14, `inbox_unit`; `pfscale_watch_unit` retired with the live step notices.

## 2026-12-18 (round 7): orders 10 a second per broker account, the money you need, the compound STRATEGY (indicators on the P&L)
Owner: "the order manager also multi-tenant, broker-wise — and keep the max orders at 10, not 8 … in the lots table the amount invested in each
quant, handle the shared capital, and the total capital to invest — the drawdown money and any buffer … the compounding itself as a strategy:
apply indicators on top of the P&L — EMA, SMA, RSI, ADX, ATR — whenever the condition is met it compounds some points … in the portfolio manager".
- **Order manager**: one desk (queue) per broker ACCOUNT (`paper.py` dkey = the account id; a shadow its own) — every person's every
  broker account is paced and capped on its own, a halt at one never touches another. The pace is now `max_ops` 10 a second (base / noren /
  sim; was 8), the minute cap at most 10 × 60. `desk_caps_unit.py` 7 (+ never more than 10 actions in any second on an account; two
  accounts paced apart: 2 × 35 actions in 3.0 s). Needs lens-live restarted.
- **The money you need** (lots table, `#pm-need`): In trades (all the quants on their busiest day; with "Long and short share the capital"
  the larger side) + Drawdown money (the bigger of the worst fall at these lots and a bad 3 months — 1 in 100 of 1,000 made-up 3-month
  stretches, `bad3m`, worked out in the browser) + Buffer (a % of in trades, 10 % default, editable) = Money you need, against your capital
  (free / short). Each quant: "Money · worst fall" alone at its lots.
- **Your compound strategy** (`engine/pfcomp.py` `Custom`, `Ind`, `check_strategy`, `run_custom`, `PRESETS`): the account as a daily candle
  (open = yesterday's account, close = today's, low = open + the day's loss, high = max(open, close)); values: the account, profit, the fall
  from the high (% of the limit, growing with the account), profit since the last step (% of the capital), days since the last step, at a new
  high, and EMA / SMA / RSI / ATR / ADX of the account (Wilder's smoothing, seeded with the plain average). "Step up when" all of ≤ 6
  conditions (by up_by, at most every `every` days), "Step down when" any of ≤ 6 (by down_by); comparisons > < ≥ ≤ crosses above / below; size
  min – max. ALWAYS ON whatever the rules say: the protected floor of the chosen mode (stop there), the cushion cap on the REAL size, the money,
  the size cap. Ready-made: Trend — above its EMA · Momentum — RSI · Strong trend — ADX · Earn your way up.
  API: `GET /api/portfolios/compound/meta`, `POST /api/portfolios/{id}/compound/test` {strategy, save} (the last analysis' matrix, the goal's
  lots; save → `settings.compound_rules`, kept by every page save); the next analysis adds `compound.custom`. Live: mode `custom` — the
  compounder replays the whole live curve through the same `Custom` each close (its indicators need it). Page: "Your compound strategy" in
  Grow the size (`#pm-strat`: a ready-made one, conditions, steps, floor, Test on the history, Save), "My strategy" in the deploy dialog and
  the live card.
- **Tests**: `pfcomp_custom_unit.py` 16 (EMA / SMA / RSI / ATR / ADX = plain workings to 1e-9; 12 random strategies × normal and 3× rougher —
  no safety rail broken on 300 accounts × 400 days; the presets run; RSI rules fire the right way; live replay = the batch; refusals);
  `pfcomp_live_unit.py` 13 (+ "My strategy" on, live = the tested strategy on the same days, the lots follow); `pf_ui.py` (+ the money you need
  adds up, the strategy builder tests and saves a ready-made one, "My strategy" offered and deployed).

## 2026-12-18 (round 8): the compound strategy on Rust — any close-price indicator, the research (mutation + optimization), every way compared
Owner: "where to do the compounding strategy … not only the mentioned indicators — any indicator that only needs the close price … it must use the
deep research, mutation and optimization for the compound itself, reuse the same Rust engines … if I change the P&L ask for the re-run, but store
the previous research against the portfolio"; then "I want to see the result for compounding like the quant output — without compound and with
compound, multiple compound comparisons in the chart itself"; "compound must follow the proper lot size of the quants?".
- **The engine** (`engine/pfcomp.py`): the indicator catalogue `CAT` (20 kinds, `KIND_ID` = the Rust numbers — never reorder, only append):
  SMA · EMA · WMA · Hull · DEMA · TEMA · Bollinger (upper / middle / lower / %B / width) · highest / lowest close · RSI · Stochastic RSI · CMO ·
  ROC · momentum · TRIX · Z-score · MACD and PPO (line / signal / histogram) — the close only — plus ATR and ADX (the day's loss as the low).
  Operand text `kind:p1:p2@out` (`ema:20`, `bb:20:2.5@upper`, `macd:12:26:9@hist`; no settings = the standard ones; `opnd_text` = the saved
  form); `strategy_words` = one plain sentence. `Ind` is small building blocks (`_Ema`, `_Win`, `_Rsi`) fed once their input is ready; every
  sum is written out oldest first from 0.0 and the day's profit is added quant by quant (no numpy reduction, no BLAS) so that…
- **Rust** (`core/src/comp.rs`, `lc_comp`, core VERSION 27): one account per (strategy, path) on threads — the lots (whole lots, ≥ 1 a quant,
  the market cap, 1,000), the candle, the indicators, the rules, the rails — line for line `_sim_py`. `pfcomp.evaluate(Ss, prms, P, lots1, cap, ix,
  rough, curve, threads)` = the Rust core when loaded, else the Python reference (`LENS_COMP_RUST=0`); `run_custom` / the research / the test
  route all go through it (live replays one account through `Custom`, the same rules). `boot_ix` = the made-up years' rows (old draws kept),
  `setup` (U, fmax, money1), `book_of(res)` (a portfolio analysis → the compounder's book + `fingerprint`), `months_of`, `lots_line`. The modes'
  rows (`run`) now carry `months` and `lots` too.
- **The research** (`engine/pfresearch.py`, bt_runs kind `compres`, `runner.compres_job`): building blocks `UP` / `DOWN` (any indicator above,
  levels, the account's own values) + step settings `STEPS`; 1 research (30 % of the budget, random) → 2 mutation (genetic: tournament,
  crossover of each side's conditions, mutation of a setting / a block / a condition more or less / a step; elite 8, population 48, stops after
  12 generations without a better one) → 3 optimize (the best 3, one setting a step either way while it helps) → 4 the check (the finalists
  on the whole history with 1,000 made-up years + the 1.5× market, and the last 30 % real days fresh from the capital vs a fixed 1×; ten that end
  differently). It chooses on made-up years cut from the FIRST 70 % only (300 normal + 300 rough a test, common random numbers seeded by the
  fingerprint — the same book gives the same research). Aims `AIMS`: protect (the 5th-percentile year end — the return OF the investment),
  grow (the median), steady (growth per % of the 95th-percentile fall); only safe ones count. Depth `BUDGETS` quick 1,200 · deep 5,000 ·
  deepest 20,000. Measured (laptop, the test account's book, 4 quants × ~640 days): 1,069 strategies in 2 – 8 s; Rust ~140× the Python reference.
- **API**: `GET /api/portfolios/compound/meta` (+ `cat`, `aims`, `budgets`); `POST /api/portfolios/{id}/compound/research` {aim, budget ≤ 20,000}
  (one at a time a portfolio, the usual job limits, 30 an hour); `GET …/compound/research` (every research newest first, `stale` = made on
  another fingerprint than the last analysis'); `GET …/compound/research/{rid}`; Stop = `/api/bt/runs/{id}` cancel; deleting the portfolio
  deletes its researches. Inbox: "Compound research finished" opens the portfolio (`ref.pm`).
- **Page** (`pm.jsx`): "Grow the size — compounding" has tabs **Compare** (every way in one table and on one chart — `charts.CompChart`: the
  account for each way, no compounding dashed, the starting money, the chosen way's size × below; legend chips show / hide; a row or a line →
  `WayResult`: the numbers like a quant's, the lots of each quant at the start / the largest size / the end ("market limit" where its market
  fills fewer), the fall from the best with its cycles, the months) · **Research** (`CompResearch`, ids `pm-cres-*` — `pm-res-*` belong to the
  "build a quant" card) · **Build your own** (`StrategyBuilder`, every indicator with its settings and output) · **Better moment?** (the curve
  states). A tested strategy and the research's top 3 join Compare. "Save as mine" on a research row = the portfolio's compound strategy
  ("My strategy" when deploying).
- **Lots** (owner's question): every way always trades whole lots of each quant's own lot size — 1× = the analysis' lots; f × those, rounded
  down, ≥ 1 lot a quant while the size is above 0, never above what that quant's market fills or 1,000.
- **Tests**: `pfcomp_rust_unit.py` (48: every indicator = a plain working; Rust = Python bit for bit on 336 random strategy runs over every
  kind / output / comparison, 1 / 4 / 8 threads, rough markets; the presets' whole rows; refusals) · `pfcomp_custom_unit.py` 18 · `pfcomp_unit.py`
  29 · `pfcomp_live_unit.py` · `pfwatch_unit.py` · `pf_ui.py` (+ Compare chart / result / whole lots / legend; the catalogue offered; research
  → mutation → optimize → check on Rust; research #1 on the chart; save a research pick; Edit it; the P&L changed → "run it again" and the
  earlier research kept, marked older; phone 400 px).

## 2026-12-18 (round 9): the compound strategy as a quant on the P&L — combinations, Math, days ago; research to 1 crore on Rust; the proof; the fade monitor
Owner: "why does the compound use only a few indicators — bring the combinations of the indicators, as well Math … the most safest compounding with
very less drawdown with the historical proof … why only 20k — up to 1 crore, use the Rust engine … compounding can reduce the overall drawdown,
can increase the Kelly … compounding can also fade off — I need that monitor, when to improve it, mutate the saved compounding strategy … the
compounding strategy is a kind of quant on the P&L — all the features a normal quant has … do compound like every minute, 100 times a week, or
something else — I want proper, decent compounding". Read as: decisions once a day after the close, applied only when flat (a trade's lots never
change mid-trade), a decent pace (the research: at most one step up every 3 – 20 trading days; > 4 size changes a month is penalised).
- **Strategy v2** (`pfcomp.py`): `src` — "pnl" = the portfolio's P&L at the starting lots (C0 + its 1× profit; the same whatever the sizing does —
  new strategies, presets and the research) or "account" (the compounded account; saved strategies without `src` keep it). Base value `curve` =
  the line the indicators read. Operands: `kind:p@out#k` (k = the value k trading days ago, 0 – 60; `Ind.keep` / `Ind.past`), Math
  `{"math": [A, "+"|"-"|"*"|"/", B]}` nested ≤ 3 (÷ 0 = no value). New preset "Rising average + spread". `encode` v2 = a node table (base ·
  number · indicator output/ago · + − × ÷) and conditions on nodes; `Custom.day(pnl, pnl1)`; `_sim_py` / `lc_comp` also return Σr, Σr², n
  (Kelly = mean ÷ variance of the daily returns r = profit ÷ the account before it) and the size changes. `_hist_stats` adds `kelly`,
  `chg_month`. Rust core VERSION 28 (`comp.rs`: `Node`, `Acct` — the size rules shared by every path; a lot cache and an eff cache — the lots
  change only with the size).
- **The research v2** (`pfresearch.py`): the library `UP_LIB` / `DN_LIB` (~1,500 + 1,500 conditions, 24 families — the curve against any MA,
  any MA against any other KIND (1,620 cross-kind pairs), MAs / RSI / TRIX / MACD rising, levels, Bollinger, highest / lowest, ADX, Math spreads
  and stretch ÷ ATR); `lc_comp_lib` works every condition out ONCE per path into bitsets (they read the 1× P&L, so no strategy changes them);
  `lc_comp_gen` runs genomes (13 numbers: ≤ 3 up conditions, ≤ 2 down, an account-state condition each side, the step indices) through the
  full account rules. Screening: the first 70 % of the real days + 16 normal + 16 rough made-up years (+ for "safest" the training days in 3
  stretches from the start money). Stages: research (15 %) → mutation (tournament, crossover, mutation to a neighbour / another condition / one
  less, 10 % newcomers, elitism; a stuck population restarts from its best 5 % + newcomers, until 90 % of the budget) → optimize (the best 400
  on 128 + 128 made-up years, the best 5 one setting at a time) → the proof (`run_custom` on the general engine + `unseen`, `periods` (4),
  `proof` (7 ✓/✗ lines against no compounding), `fade`). Aims: **safest** (default — the least fall, while ending higher with a Kelly at least
  as high as no compounding, on the real days, in each stretch and in the typical year), protect, grow, steady. Depth: quick 1 lakh · deep 10
  lakh · deepest 1 crore. "Improve my strategy" (`improve`): the saved strategy's own signal conditions join the library ("own"), it seeds the
  population and is shown next to the picks (`saved`). `assess()` puts your own strategy (the analysis and the builder's Test) through the
  same proof. Deterministic (seeded by the book's fingerprint).
- **The fade monitor**: backtest — `fade()` on the last 20 % of the days (compounding helped before, now a lower Kelly AND a deeper fall than no
  compounding = fading); live — `pfwatch.health` each close for a compounding portfolio: the compounded account against the same quants at the
  starting lots over the live days (`live_days`: the 1× P&L = each day × 1× lots ÷ the lots it ran, `live_dep_days.lots` stored per day from
  now on); after 40 live days a lower Kelly and a deeper fall → Inbox `pf_cfade` (warn, "Improve it"), a fall past the tested bad year
  (`expect_dd95`, kept when compounding is turned on) → `pf_cdd`; settled when it helps again / at a new high. The live card shows "Is
  compounding helping?" (`#pm-comp-health`).
- **API**: research {aim safest|protect|grow|steady, budget 1,000 – 1 crore, improve}; the list carries `rate` (this machine's genomes a second,
  for the time estimate) and `saved`; meta `sources`. **Page**: the builder's values — Math (nested), "days ago", "The indicators read"; the
  research — 4 aims, depth with the estimated time, Run / Improve my strategy, Kelly and changes a month per pick, proof N/7 (a row click →
  the 7 lines + the 4 periods + fading), your saved one beside the picks; Compare — a Kelly column, "fading lately"; a way's result — Kelly ·
  pace and its proof.
- **Measured** (laptop, the owner's 9-quant book, 989 days): screening 11,281 genomes a second on 8 threads (the real days + 32 made-up
  years each); 10 lakh in 46 s on 16 threads. The honest finding on that book: the best picks end higher with a higher Kelly and a lower
  bad-year fall over the whole history, but in the separate periods and the last 30 % the edge over a fixed size is small or negative —
  the proof says so (5 of 7), it never claims more.
- **Tests**: `pfcomp_rust_unit.py` (Rust = Python on 336 random strategies with Math / days ago / both sources incl. Kelly sums and changes; the
  P&L source's indicators do not move with the size; refusals) · `pfresearch_unit.py` (library; screening = the general engine bit for bit on
  300 genomes × all paths; the floor in a 3× market; deterministic; the proof lines; safest #1 vs no compounding; pace; improve; speed) ·
  `pfcomp_live_unit.py` (+ the 1× P&L rebuilt from each day's lots = the test; the fade monitor raises and settles) · `pfwatch_unit.py` ·
  `pf_ui.py` (+ Math, days ago, the source, proof rows, Kelly, Improve).

## 2026-12-18 (round 10): the deep portfolio research; the live compounder counts every trading day; the Kelly that does not move with size; forward tests
Owner: "same like the compound, the deepest way to bring the best portfolio — different combinations, even 1 crore — with steady diversification
… the compound must work properly in real time, if I move to live it must follow … test all the proper cases, the forward test with our own
sample broker, try the portfolio manager in live — is it compounding better … multiple years forward, multiple fades — how the portfolio
handles that … a bugless product, because it is money".
- **The deep portfolio research** (`engine/pfdeep.py`, bt_runs kind `pfdeep`, `runner` → `pfdeep.run`): WHICH of all your finished quants and their
  lots — the analysis's own Rust search (`pf.search` = lc_pf_search: annealing on whole lots, 0 = left out) over your portfolio's quants + up to
  `MAX_Q` 40 candidates (your other quants covering ≥ 70 % of the days; judged on the FIRST 70 % only — a positive daily Sharpe there and a
  profit in each third of it; not a variant of a better one, ρ ≥ `COPY` 0.85), the made-up histories' picks blended, at most `max_quants`
  (8 / 12 / 15 / 20 / 30, standard 15 — the ones carrying the most risk stay), sized by `pf.fit`. Aims: balanced ("steady and spread",
  default), steady, diverse, kelly, months; depth 10 lakh / 50 lakh / 1 crore. The proof (7 lines) against your portfolio as it is — and the
  fair unseen test: YOUR quants alone, chosen the same way on the first 70 % (the same search, the candidates held at 0), against the deep
  pick, both on the last 30 %. The verdict says plainly when your own quants held up better lately ("Keep yours"). API: `POST/GET
  /api/portfolios/{id}/deep`, `GET …/deep/{rid}`, `POST …/deep/{rid}/adopt` (a NEW portfolio, analysed; yours stays). Page: "Find the best
  portfolio — deep research" (`#pm-deep`, under "Quants that would make it better"). Measured on the owner's portfolio 60 (9 quants, 160
  candidates → 40 searched): 1 crore in 82 – 114 s; Balanced: ₹2.81 Cr vs ₹2.27 Cr, a fall of ₹1.65 L vs ₹2.12 L, 6 of 7 — but on the
  last 30 % chosen fairly 9.8 vs 29.5 profit ÷ fall: the added quants earned their history more than their recent days (said so).
- **The compound account's Kelly** (`pfcomp.kelly_of`, `kelly_days`; comp.rs reports the winning / losing days' Σ return and count, core
  VERSION 29): as on the quant pages — win rate − (1 − win rate) ÷ (average winning day ÷ average losing day), the days as returns. The
  earlier mean ÷ variance fell by itself whenever the size rose (× f → ÷ f), so compounding always looked worse and the live fade monitor
  fired on growth; this one does not move with a plain larger size and rises only when the bigger size lands on the better days.
- **The live compounder counts every TRADING day** (`pfwatch.compound`, `market_day`): a day when no quant of the portfolio traded has no
  `live_dep_days` row and was skipped — the tested rule counts it (P&L 0), so "at most one step up every N days" drifted from the test (found
  by the 3-year forward test). Now each close steps every trading day (a quant's row, or the feeds ticked — `live_feed_stats`; a holiday has
  neither), the days kept in `compound.days` (a strategy's replay uses them).
- **Forward tests** (scratchpad):
  - `pf_forward_unit.py` — 3 years of forward days (blocks of a real 4-quant book, book1641.json) through the REAL pfwatch each close (the
    alerts, the compounder, the lots), scenarios normal / one quant fades / every edge fades / a crash / fades and recovery × safe, balanced,
    aggressive, your strategy: live = an independent replay every day, whole lots at the size, never more than a day under the floor, the
    fading / drawdown alerts raised — 42 checks. Compounding ended higher than no compounding in every scenario (normal ₹2.33 Cr vs ₹1.10 Cr,
    balanced); the modes took a deeper worst fall (more lots), your strategy (the "slope" preset) a SHALLOWER one where edges faded (3.8 %
    vs 6.4 %, 4.2 % vs 11.9 %).
  - `pf_live_forward.py` — a compounding portfolio through the WHOLE live path on the simulated broker (ticks → hub → the engine's step → Exec →
    the account's Desk → `Sim`), every script a quant reads streaming (pair quants too), each day at the lots the compounder wrote the night
    before; the realised P&L from the broker's fills → live_dep_days → pfwatch. Run in its own container (`docker run --network lens_default
    --memory 6g`, the API's settings passed from the running container — lens-api itself is capped at 256 MB).
  - `pfdeep_unit.py` — deterministic; another person's quants never loaded; within the limit / capital / max quants; the proof lines.
- **Compounding keeps the book's mix** (owner, with a screenshot — "why did some quants not increase the lot size … if you compound you have to
  compound in the same way … focusing on certain quants is not the right approach, everything must stay diversified"): the compounder used to
  grow every quant to its own market limit and the others on past it (Q437 25 lots at 1× and at 6×, the rest 6×) — the mix bent towards the
  quants with room. Now `pfcomp.fmax_of(lots1, cap)` = the largest size at which EVERY quant × f is within its market fill and 1,000 lots (the
  first quant that can not grow stops the size) — used by the modes (`run`), `setup` (your strategy, the research) and live (`_pm_compound`).
  `compound.bound_by` names that quant; the page says it ("the size stops at N×, where Q… reaches what its market fills"; at 1× already:
  "this mix has no room to grow" + what gives room). The owner's portfolio 60: Q437's 25 lots at 1× = its market fill → no room to compound
  this mix (honest). `pfcomp_prop_unit.py`: 500 random books — at every reachable size each quant has its starting lots × the size.
- **…then the rule widened** (owner, after "Analyse again": "it shows the same as no compounding — why"): the strict rule (no quant held back
  at all) blocked every portfolio whose goal lots already reach a quant's market fill at 1× — `pf.fit` sizes them right up to it, so most
  books could never compound. `fmax_of(lots1, cap, P)` now: every quant grows with the size, one at its market's fill stays there, and the
  size stops before the RISK bends — no quant above max(¼, its 1× share) + 3 points of the risk, no group of look-alikes above max(40 %, its
  1× share) + 3 points, the diversification ratio ≥ 90 % of the 1× one (`QCAP`, `GCAP`, `DR_KEEP` — the analysis's own spread rules; the
  covariance and groups from the day profits). Without a market limit it is still exact (every quant × the size). "Compound everything"
  keeps the same limit. The owner's 9-quant book: up to 2.25× (Q437 stays at 25, the others 11 → 24, 39 → 87). Result versions: the
  analysis' `compound.v` 4, the research `v` 4 (older ones are marked on the page). `pfcomp_prop_unit.py` rewritten for the rule (200 random
  books: the risk stays spread at every reachable size; no market limit → exact).

## 2026-12-18 (round 11): profit-funded compounding with de-compounding (Rust), compounding from the Lots table, saved compound strategies (CRUD), modern controls
Owner: "increase the portfolio based on the investment equally … compound only from the profit money (after the drawdown + buffer) + a condition
met … little profit, compound less; more profit, more"; then "bring the de-compounding as the feature — drawdown limit crossed → de-compound,
if it continues, continue … like the compound"; "all the engine with the Rust"; "research options 5 L, 20 L, 30 L, 50 L"; "the compound UI looks
old school"; "the Lots by quant table — take its lots as the source … I change the lot size sometimes → re-analyse the compound for the new lots
(milliseconds) … the complete CRUD for the compound quants, now I can't delete the old one … a proper window … say compound and de-compound,
not entry and exit".
- **Profit-funded** (`pfcomp.Funded`, Rust `comp.rs FAcct` / `Ladder` / `account_funded`, core VERSION 30): strategy `kind: "funded"`
  (else "steps"), fields `buffer` 0 – 50 % (std 10), `dd_at` 10 – 100 % of the limit (std 20 in the analysis row, 50 for a hand-made one), `dd_more`
  5 – 100 (std 10 / 25), `cut` 5 – 75 % (std 50 / 25), `down_on`. N1 = money1 + U + buffer % × money1 = the money one more 1× needs (in trades + a bad
  3 months + the buffer); affordable size = 1 + (account − capital) ÷ N1; at most every `every` days and only when the up conditions (optional)
  hold, it moves up the ladder to the affordable rung. De-compounding: once the fall from the high reaches dd_at % of the limit (the limit grows
  with the account), and again after every dd_more % more, down to what the money pays for, by at least cut %; the down conditions (optional) cut
  the same way; a new high re-arms it. The floor, the cushion cap and the money rule stay on every rung.
- **The ladder** (`pfcomp.ladder_of`, built in Python, passed to Rust as data): sizes 0.25, 0.30 … (step `LSTEP` 0.05), each rung = whole lots of
  every quant × the size; a quant at its market fill waits there (caps floored to whole lots); above 1× a quant whose share of the risk would pass
  max(¼, its 1× share) + 3 points waits while the others go on (never below the rung under it); a rung whose whole lots still break a rule — any
  quant, a group of look-alikes above max(40 %, its 1× share) + 3 points, the diversification ratio under 90 % of the 1× one — is skipped. So it can
  go past `fmax_of` (portfolio 9-quant book: 2.4× vs 2.25×) while every rung keeps the spread. `pfcomp_prop_unit.py` checks every rung of 200
  random books (found two bugs on the way: the first version stopped at the first rounding blip — 1.55× — and fractional caps let a trim go one
  lot under the rung below).
- **Rust**: `lc_comp` / `lc_comp_gen` gained the ladder (`nk, lfs, llots, le`), `PW` 7 (prm + N1), the genome `GL` 21 (cols 15 – 19 kind, dd_at,
  dd_more, cut, down_on). `pfcomp_rust_unit.py`: 336 / 336 bit for bit with funded strategies mixed in (conditions or none, de-compounding on/off).
- **The analysis** (`pfcomp.run`) has a 6th row `funded` "Profit-funded" (`FUNDED_STD`: buffer 10, dd_at 20, dd_more 10, cut 50, every 5, up to the
  ladder's top, Aggressive floor = capital − your limit), recommended when safe and best; `PRESETS["funded"]` to edit it. `pf.compound_for` = the analysis's compound
  part (modes + your strategy + proof + bound_by), used by the analysis and by the lots route.
- **Research**: genomes are either kind (`FUND` grid, half funded), `Bench.prm_of` passes the ladder (fmax = its top); `BUDGETS` 1 L, 5 L, 10 L,
  20 L, 30 L, 50 L, 1 Cr (compound research); the deep research 5 L, 10 L, 20 L, 30 L, 50 L, 1 Cr (`pfdeep.BUDGETS`).
- **Live**: mode `funded` (deploy dialog, the Live portfolio card) and a saved funded strategy (`custom`): `_pm_compound` stores the ladder as
  lists in `params.ladder` and the quant order `ids`; `pfwatch.compound` rebuilds it, replays every trading day with `pfcomp.compounder`, and
  each deployment's lots = the rung's lots for its quant. Inbox: "spare profit paid for a bigger size" / "the fall from the high —
  de-compounding". `pfcomp_live_unit.py` +6 checks (grown from profit, cut after the fall, live = tested, lots = rung, the note).
- **Compounding from the Lots table** (`POST /api/portfolios/{pid}/compound/lots` {lots: {qid: n}}): `pf.compound_for` again with 1× = the table's
  lots on the stored day profits (~0.5 s), written into the analysis (`bt_runs.result.compound`), so the research, your strategy's test and the
  page all read them (`book_of`). The compound card says "Compounding from the table's lots: 1× = …"; changed lots → "Re-analyse for these lots"
  (`#pm-comp-reanalyse`). Refused: an unknown quant, > 1,000 lots, no lots.
- **Saved compound strategies** (settings `compound_saved` [{id, name, strategy, saved_at, sum}], `compound_active`; `compound_rules` = the active
  one, read by the deploy dialog, live and the next analysis; a portfolio with only `compound_rules` shows it as entry 1). Save in the builder =
  new (`sid` back) or "Save changes" over the opened one; `GET /api/portfolios/{pid}/compound/saved`, `POST …/saved/{sid}` {action rename | use |
  duplicate | delete} (≤ 30). Window "My compound strategies" (`SavedWindow`, `#pm-saved`): Open (into Build your own), Use, Rename, Duplicate,
  Delete, "In use", its result. The page's own save keeps them (pm_update + adopt carry `compound_saved` / `compound_active`). An old compound or
  deep research can be deleted (`bt_action` delete now also `compres`, `pfdeep`; `#pm-cres-del`, `#pm-deep-del`). Test `pm_saved_unit.py` (16).
- **Words**: Compound when / De-compound when (builder), "compounded n× · de-compounded n×", strategy sentences "Compound ×… when …; de-compound
  ×… when …", the builder's kinds "Compound by conditions" / "Profit-funded".
- **Modern controls** (`app.css.js`): `.pm-seg` (a soft track, the selected one a raised pill — every switch on the portfolio page), `.pm-choice`
  cards (aim / depth with the time each takes, `.pm-choices`), `.pm-ctl` panel, `.pm-kind`, `.pm-fund`, `.pm-base`, the saved window rows.
- **Portfolio 60** (₹25 L, limit ₹5 L, Jun 2022 – Jun 2026 — the data's span, not 5 years): the first prototype's ~₹7.5 Cr grew the quants with
  room past the others (the mix bent). With every rung kept diversified the ladder ends at 1.4× (Q437 at its fill of 25 lots, another at 32):
  ₹3.17 Cr vs ₹2.52 Cr without compounding, compounded 3 times, no de-compounding needed on the real days, worst fall 3.55 % vs 3.34 %.
  The standard row's floor is Aggressive (capital − the whole limit): with the Balanced floor 32 % of the made-up years ended under the start
  (the cushion held barely one bad 3 months, a dip took the size to 0), with Aggressive 2.8 % (rough 17 %) — still just over the 2 % safety
  rule, so marked not safe there; the 9-quant book: 1.0 %, safe, ₹4.71 Cr, up to 2.4×.
- **Later the same day (owner: "remove the market fill concept completely — no market fill, no restriction"; "the profit-based compound as
  the condition + profit … the research must be based on this … 1,000s of concepts for compound and de-compound — you explore very little …
  try some, mutate, then mutate again, then optimize, then bring the best")**:
  - `pfcomp.MARKET_FILL = False` + `pfcomp.fill(cap, n)`: every compounding path (the modes `run`, `run_custom`, `fmax_of`, `ladder_of`,
    `evaluate`, `book_of`, the research's `Bench`, live `_pm_compound` — its `cap` stored `{}`) grows every quant exactly with the size, at most
    1,000 lots a deployment (`fmax` = 1,000 lots of the largest quant, ≤ 20×). `pf.compound_for` names `bound_by` only with the fill on; the page's
    old "can not grow … market fills" note now says the result was made with the fill and offers "Re-analyse for these lots". The goal lots /
    the "Fills" column / the deep research still use the market fill (portfolio sizing, not compounding). `pfcomp_prop_unit.py` runs its fill
    checks with the switch on and adds a no-fill section.
  - `pfresearch.ONLY_FUNDED = True`: every research genome is profit-funded with at least one condition (compounds only when the conditions
    hold AND the spare profit pays; de-compounds on the fall and by its own conditions); an "Improve" seed of the other kind is turned into one.
  - The deep search in ROUNDS (2 – 6 by depth): each round = a fresh wide look + the elites so far mutated again (twice) → the genetic mutation for
    its share of 85 % of the budget → its best 6 concepts optimized one setting at a time → the elites; then the final optimize on 8 × more
    made-up years. `_concept` = (family of the first compound condition, family of the first de-compound condition); `_niche` keeps ≤ 12 % of
    the population per concept, the finalists ≤ 3 per concept. Journey rows carry `round` (the page shows "Mutation 2 · Optimize 2 · … final").
  - Portfolio 60, 10 lakh (98 s, 8 cores, 4 rounds): Research #1 ₹3.91 Cr vs ₹2.52 Cr without compounding, worst fall 2.63 % vs 3.34 %, Kelly
    2.53 vs 2.48, compounded 17× / de-compounded 25×, up to 2.5×, safe (0.3 % of made-up years under the start), proof 5 / 7.
  - Engine fix: a portfolio analysis whose row was deleted while it ran (its portfolio deleted) crashed on its progress check (`pm_progress`
    got no row) — now it stops as cancelled. Note: right after an engine restart the lot-size refresh holds the queue ~4 minutes (laptop).
  - **Transactions, details, kinds, the new Compare (owner: "how is profit-funded calculated … the transaction table for the compounding …
    I did not ask to compound on every profit … which strategy does Improve improve … normal compound and profit-based compound … View details …
    how many times compounded / de-compounded as a graph and a number … the UX is too complex")**:
    - `pfcomp.transactions(S, prm, P, lots1, cap, days)` replays a strategy on the real days (the Python compounder = Rust) → every size change
      `{d, act compound | de-compound | stopped, from, to, eq, high, pnl, spare, lots_from, lots_to, why, aff, need}` (≤ `TX_MAX` 600); `Funded`
      keeps `why` per day (aff, up_ok, trig, dn, fall, Lt, rail — read only); the modes get theirs from their sizes (`_mode_tx`). Every row has
      `tx`; strategy rows also `lines` (`strategy_lines`: each condition in words) and funded rows `fund` {N1, money1, U, buffer, C0}.
    - `FUNDED_STD` now has conditions: compound only at a new high of the account with the P&L above its 20-day EMA, and only to the size the
      spare profit pays for. Portfolio 126 (₹25 L): no conditions ₹26.78 Cr → with them ₹25.65 Cr (compounded 32×, de-compounded 8×, safe).
      Why the numbers are big: at 1× the quants earn ₹1.80 Cr in 4 years on ₹25 L (721 %); each 1× more needs ₹15.49 L of spare profit (money in
      trades ₹11.6 L + a bad 3 months ₹2.7 L + buffer ₹1.2 L); within ~13 months it reaches 20× (up to 540 lots of one quant) — with no market fill
      the backtest assumes those lots fill at the same prices.
    - Research: `kind` funded (default) | steps (`PmResIn.kind`, `pfresearch.KIND`, `research(kind=)`, `#pm-cres-kind`); Improve takes a saved
      strategy (`PmResIn.sid`, `#pm-cres-sid` "Improve this one", default the one in use; job `seed_name`, shown in the research list).
    - Compare rebuilt (`Compare`): way cards (`#pm-ways .pm-wcard[data-way]`: end, × your money, fall, ▲ compounded · ▼ de-compounded, safe; ★ best)
      → the chosen way (`WayResult`): `#pm-way-kpis` start → end + profit, "No compounding = start + the quants' own profit at the starting lots",
      ▲ / ▼ counts, worst fall, safe, Kelly; ONE chart (it vs no compounding; `CompChart marks` ▲ / ▼ on the size strip, hover = why) and tabs
      `#pm-way-tabs` Transactions (`TxTable`: filter, CSV) · How it works (`WayRules` + `FundedHow`) · Lots of each quant · By month · Falls · Proof.
      "Compare all in a table" (`#pm-cmp-view`) = the old table + all lines + "View details" (`WayDetails` pop-up). pf_ui.py rewritten for it.
  - **The money of one 1× and no 20× top (owner: "my portfolio needs ₹12 Cr — capital + DD + buffer — and I have ₹1 Cr more: when the condition
    is met, use that ₹1 Cr for a few points"; "why does it stop at 20× — there is no reason, remove it")**:
    - Profit-funded size = the account ÷ N1 (Rust `FAcct`: `aff = c / n1`, was 1 + (c − C0) ÷ N1), N1 = the page's "Money you need" = in trades
      + drawdown money (`pfcomp.dd_money`: the bigger of the worst fall at the 1× lots and a bad 3 months) + buffer % of in trades
      (`custom_params(..., dm=)`; research `Bench.DM`; live `_pm_compound`). ₹13 Cr on a ₹12 Cr book = 1.08×.
    - `F_MAX` 20 → 1,000 (Python and `comp.rs`); the real top = 1,000 lots of the largest quant (a deployment's `lot_mult` ≤ 1,000, orders
      sliced at the freeze quantity). The ladder steps 2 % above 1× (at least 0.05×). Research funded genomes have no top but the ladder
      (`strategy_of` max = F_MAX, genes col 13). `fund.top` / `ceiling_at` = where it reaches that size.
    - "How it works" lists every compound / de-compound rule with ₹ amounts (`WayRules`), the hero's years from the dates (was days ÷ 252 of a
      thinned curve: "1.0 years").
    - Portfolio 126 (₹25 L): one 1× needs ₹15.88 L, the ₹25 L pays for 1.57× at the start; ₹40.08 Cr, compounded 31× / de-compounded 8×, up to
      30.91× (1,000 lots of its largest quant) from Feb 2024, worst fall 7.05 %, safe.

## 2026-12-19 (round 70): the Adjustment Research's mutation on Rust — 40 min → ~6 min for 10 lakh
Owner: "the mutation on the adjustment legs takes more than 40 minutes for 10 lakh … 1 crore under 10 minutes … completely Rust — is Python
needed? … only in the worst case, as the backup … this is stopping my work".
- **Why it was slow** (profile, job 1947, Q742 reverse trades): every candidate was BUILT (deepcopy, 1.25 ms) and NORMALIZED (1.15 ms) in the
  main process one at a time, then sent to the cores (~33 a generation) — ~385 a second at most, whatever the cores. 375,031 versions in ~20 min.
- **Step 1** (`AdjMut.rows_g` / `_on_cores_g` / module `_gene_task`): the cores build, check and test their own candidates from the small
  genome; generations of 16 a core. Rows = the old path bit for bit (`adjmut_same.py`, 60 genomes). ~2× on 8 cores.
- **Step 2 — Rust** (`engine/adjplan.py` AdjPlan, core VERSION 31): each candidate a genome on the Rust mutation engine (gm.rs over the sweep):
  - template = the quant + one CLOSE adjustment per "its leg also closes when" place: [before the market opens (never) AND leg entered];
  - an adjustment condition that reads no leg → a dynamic condition (its own terms minus the removed ones, exactly as AdjMut.build deletes
    a term and its join, + the genes AND'ed);
  - one that reads a leg → unchanged, with a GATE (kern.rs `Adj.gate`, a condition array read after its own; sweep.Plan `S.gates` registers
    a placeholder condition per gate — always true for "and", never for "or" — and points the descriptor at it) = the genes AND'ed;
  - a removed own term → switched off (kern.rs ops 9 true / 10 false = the neutral of its join: the same left to right as deleting it),
    sweep.rs `rmtab` (lc_sw_rmtab) + `Genome.rm`; a close adjustment's never-true term switched off when it has genes;
  - the candidate's removals are in its fingerprint (out_key) and the "same output" ring is off with removals (rmtab);
  - `Kernel._case` writes each adjustment's gate (−1) and returns `gate_at` / `cond_at` offsets.
  - Gate: 40 random genomes on Rust = `AdjMut._row_g` (the Python engine on the built quant, numpy conditions) — rows bit for bit, refusals
    the same — else the Python path and the reason (`info.why_python`, printed). Not yet: trailing numbers among the knobs (the realism rule
    per candidate) → Python.
  - Measured (job 1947, 16 threads): ~3,500 candidates a second in Rust, the whole mutation ~2,700/s → 10 lakh ≈ 6 min (was 24 – 40), 1 crore
    ≈ 1 h. Per candidate per thread: conditions + descriptors 1.3 ms, the kernel 4.4 ms (4 years minute by minute, leg-reading adjustments),
    the row 0.3 ms — the next 6× needs the kernel itself (or skipping candidates whose trades cannot change).
  - Gates (core 31): every engine suite passes (engine 73, adj, pos, re, fill, first, knob2, trail_yx, pair49, qm_rules, speed, swap), core_cmp
    on the real blocks identical (adjustment quants included), opt_unit's known time-limit check as before. better_unit's two fade checks
    fail the same with the core OFF (LENS_CORE=0) — older than this round (the test predates a later fade rule); to look at separately.

## 2026-12-19: search by quant id on the Quants page
- `quants.jsx matchQ`: the search box takes a quant id — "Q12", "12" or several ("Q12, Q45") shows exactly those quants (the Commodity
  list too); any other words search the name, script and folder as before (the id is in that text too). Placeholder "Search quants — name or id".

## 2026-12-19: Q447 could not be copied — the SAR "direction" output (removed 6 Dec)
- Q447 (saved 6 Dec 00:13, before the rule) had a Math item `(ADX 14 + Williams %R 14 + 50) × Parabolic SAR direction` read in Exit when
  (`… below 16`); `strategy.NO_QUANTMAN` refuses `direction`, so Copy and edit failed. Rebuilt as Q757 without it: two Signals —
  `SMA 1 (5 min) above the SAR AND (ADX + W%R) below 16` OR `SMA 1 (5 min) below the SAR AND (ADX + W%R) above −16` (= (A × dir) < 16).
  The 5-minute price must be an SMA of period 1, not a 5-minute candle: a k-minute candle has a value only at its closing minute (round 49),
  which matched 46 / 89 trades; SMA 1 holds the close between closes → 89 / 89 trades identical, ₹1,83,072.5, max DD ₹1,326 (run 1988 = run 897).
  Up ⇔ close > SAR holds in `_psar` (up: SAR ≤ the bar's low; down: SAR ≥ its high). Scratchpad `q447_fix.py` (old vs new, trade by trade).
- 10 more saved quants read a `direction` (436, 438 – 444, 446, 454 — Super Trend, Half Trend, PSAR); they can be rebuilt the same way.

## 2026-12-20: Optimizer error "knobs › 2 › label: String should have at most 80 characters"
- A knob's `label` is the number's display name, built by `optimise.jsx knobsOf` from the condition's full text (e.g. an exit level on a long Math item). The API's `KnobIn.label` allowed 80 characters, so starting an optimization with such a number was refused (422). Now `max_length=300` (display only, never read by the engine) and the page cuts the label at 300. lens-api + lens-web rebuilt.

## 2026-12-20: the Adjustment Research's mutation starved the Rust threads (O2014: 26 min for half of 10 lakh, ~3 new versions a generation)
- Cause (measured on the live O2014): 19 generations a second but ~3 NEW versions each — `explore` bred 1,024 children in Python and nearly
  all had been tried (`self.seen`), so Rust tested ~65 a second and the engine used ~2.7 of 16 cores; the loop ran on until the budget (~2 h).
- Fixes (`adjres.AdjMut`): (1) a generation is bred until it holds `batch` UNSEEN versions — each round of repeats mutates harder and adds
  more random ones; the next generation starts one round below where this one filled (`self.lvl`, capped); a generation under 1/20 new after
  8 rounds counts dry, 3 dry in a row = exhausted → explore stops (info `exhausted`, said in the note). (2) pipelined: `_submit` sends a
  generation to Rust on a thread (ctypes releases the GIL) while the main process breeds the next; `_collect` reads the rows (one generation
  late; `evaluate` = both at once, used by refine and the restarts). (3) breeding draws from Python's `random.Random` (`self.pr`, seeded from
  `self.rng`) — numpy's scalar draws cost microseconds each. (4) the hall keeps the best 400 (`heapq.nlargest`) — it used to drop only 400 a
  time above 800, so with 1,000 new a generation it grew past 1 lakh and was sorted twice a generation; the tops via `heapq.nlargest`.
- Rows are untouched (the Rust gate still checks 40 random versions = the Python engine). Measured (job 2014's request, 10 lakh, 16 cores, a
  6 GB one-off container, cProfile on): mutation 3,76,944 versions in 192 s (~1,960 a second, Rust busy 162 s of it); the whole run 503 s.
  Hall fix alone: the same 3,76,944 versions / 368 generations as before it (the path unchanged). Live engine rebuilt and restarted (idle).

## 2026-12-20: the Rust kernel 1.5 – 2× faster (perf profiles; adjustment research, genetic mutation, every grid) — results identical
Owner: "mutation everywhere at full speed with the quality … convert everything to Rust … adjustment legs 10 lakh takes 10 – 15 minutes … why
is the speed lagging everywhere". Measured first (scratchpad `speedprof.py`: a past job's own request, every 5 s the step + the cgroup's busy
cores; `perfrun.sh`: the same with a debug-symbol core and `perf record` from a privileged `lensperf` container sharing its PID namespace):
- Adjustment research (job 2016, 10 lakh): all 16 cores busy the whole run (~15.5) — the time is inside the kernel, 10 – 15 ms of one core
  per candidate. perf: `K::eval` 29 % + libc memset 18 % (eval's `[0.0f64; 64]` stack cleared on every side of every term every minute) +
  `cond_terms` 17 % — the adjustment conditions that read legs, worked out every minute.
- Genetic mutation (job 2024): the per-candidate bitsets (`Worker::byte_bits` 14 %), new formulas (`eval_prog` 10 %, a full sort per formula
  in `levels` ~7 %, `bucket`), the trail (~16 % with `py_round` / `fmod`), leg opening, the row stats.
- Genetic optimization (smartauto, e.g. job 1999: 24 min): its quick tests are forked PYTHON processes sized by free memory (KEEP 3 GB,
  500 MB a core) — "Feeling each number alone · 53 numbers on 16 cores" ran on 1 core in a 6 GB container; the grids' variant loading 2 – 6.
  The saved auto_phases agree (quick 407 s for 5,551 rows, grid_load 523 s). Not changed in this round — see NEXT in PROGRESS.
Changes (core binary 34 in the scratchpad; VERSION unchanged — no interface change):
- `kern.rs`: `K.lazy` (true on the backtest / sweep / mutation path `kk`, false in `lc_manage`): in `cond_terms` a term after a false AND
  or a true OR is not worked out (crossings 7 / 8 always are — they remember this minute's pair; the term memory is read only by
  crossings); switched-off terms (9 / 10) need no numbers. `eval`: a one-node side read directly (`leaf`), the stack `MaybeUninit` (not
  cleared). `trail`: `K.tc` per row remembers the best move the stop was last worked out from — the same best → return (in a backtest a
  leg's SL is written only at its opening and by the trail).
- `sweep.rs Worker::byte_bits`: a 256-entry table per call, 64 minutes to a word without a branch.
- `gmform.rs`: `eval_prog` → `run_op` / `op_loop` (operator and operand kinds chosen once per step — vectorized, the same element-wise
  arithmetic); `levels` without the full sort (distinct values met in order — the stable sort's first of each equal run —, the 10 … 90 %
  order statistics by `select_nth_unstable_by`; `nice` reads −0 as 0); `bucket` counts the levels below without a branch.
- Tried and reverted: a fast hasher for the leg-pick memo (no measurable change — the memo is cache-miss bound).
Measured (same request, 16 cores, old vs new library, reports compared field by field — `ab.sh` / `abcmp.py`):
- Adjustment research, job 2016's request at 2 lakh: 112.6 s → 56.4 s (reverse-trade grid 37.6 → 17.3 s, mutation 68.9 → 33.2 s); the
  report (241,483 characters) identical but for the speed field.
- Genetic mutation, job 2024's request at 3 lakh: 138.9 s → 100.9 s (exploring 97.2 → 65.1 s); the report (1.4 M characters) identical but
  for timings and `phases.same` (the "same output" ring's skips — thread order).
Gates (`gates74.sh`, all pass): every engine suite (engine 73, adj, pos, re, fill, first, knob2, trail_yx, pair49, qm_rules, speed, swap),
killcore, smart_unit, genmut_unit, gm_cmp (Rust genomes = Python), form_cmp (formulas = Math items, NaN and the sign of zero), core_cmp on
the real blocks, rep_cmp, smp_cmp, cond_bits_cmp, gm_search. Known, older and unchanged with the OLD library too: better_unit's 2 fade checks,
opt_unit's time-limit check, and bench_opt's golden rows for jobs A (0 of 1,296) and C (0 of 648) — the sweep still equals plain backtests
(40 of 40) with both libraries; the golden files predate a data / indicator change (to look at separately). Laptop engine rebuilt (idle);
its library = the tested build byte for byte. Not committed / deployed to the server.

## 2026-12-20: Previous value at most 5 candles back (as Quantman) + the Qubit GUIDE UPDATE from two fills (NF CE BUY Q447, NIFTY CE Template)
Owner: "I ran 2 Claude copies for Quantman … Quantman's PV goes only to 5 — keep the same for Lens as well" + the fills' GUIDE UPDATE.
- **Lens's limit** (`strategy.MAX_BACK` 10 → 5): every new or edited quant reads at most 5 candles back. `strategy.over_back(s)` names what
  reads further (a Previous value's n, an "n back" inside a Math / Signal / Entry / Exit / adjustment); `main._back_ok` refuses it on
  `POST /api/quants` and `POST /api/quants/{id}` with a strategy (422: "<item>: reads more than 5 candles back — Quantman's Previous value
  goes back at most 5 candles, so Lens does too. Change it to 5 or fewer."). Rename / move / favourite are not checked. Quants saved before
  keep running as they are (`RUN_BACK` 10 in `normalize`: backtests, searches, live) — on the laptop only Q447 and Q757 read 10 back (their
  "EMA 50 slope (10 candles) %"); no live deployment; the server's quants were not checked (needs the owner's go-ahead to connect).
- **Day candle = yesterday only** (2026-12-21, from a Qubit fill of Q795 step 88 "Two Day Change Y 2"): Qubit's "yesterday Candle" /
  "Previous Day Candle" has no Days back and "Previous Nth Candle" stops at 1 hour, so a day candle older than yesterday can't be built.
  `over_back` also names a `yesterday` with `days` > 1 (`_days_back`), so saving refuses it (the 422 text names "a day candle older than
  yesterday"); the ready-made "Two-day change %" (`y2_change`) is removed; `adjres.qubit_ok` refuses it in mutation genes; the Builder's
  label says "Quantman has yesterday only". Old quants still run unchanged (laptop: Q536, Q729, Q751, Q752, Q795). Live edits
  (`/api/live/deployments/{id}/edit`) don't call `_back_ok`, so a running live quant with 10 back or 2 days back keeps trading the same and its
  settings can still be edited. Qubit plan (`quantman.jsx`): such an item is planned as a yesterday Candle + a NOTES line (never a stop
  mid-fill); QM_GUIDE v9 lists the day-candle indicator types and fields. Test: `days_unit.py` 8, `qm_days.mjs` 5 (only those 5 plans change).
- Builder: "Candles back" is a 1 – 5 select (an older 6 – 10 item shows its number, disabled, until changed).
- Ready-made formulas (`formulas.py`, the genetic searches' genes too): the 10-candle versions are gone — EMA 20 / 50 slope (10), RSI 14
  change over 10, ADX change over 10; EMA 50 slope (5 candles) added. 279 → 276 formulas.
- **Qubit plan** (`quantman.jsx`, `PV_MAX` 5): a value further back is planned as a PV of 5 named "… Prev 5" (a Previous value item named
  "… Prev N" renamed the same — `pvName`), read under that name in every Math row / condition, with a NOTES line ("Lens reads X 10 candles back;
  Qubit's PV goes to 5 …"); the step list shows "Period 5 (Lens reads 10 back — Quantman goes to 5)". Parabolic SAR is filled by the program
  (`Q_IND.psar`: Start, Increment, Max ← start, increment, maximum; read by its bare name). "Case 1 Leg N Duration After Entry / Exit" rows:
  `r.dur = [minutes, "minutes"]` (only Is above / Is below a number, else a manual step that says so). `nameCheck`: an indicator whose name's
  interval / numbers differ from its settings (optimizer copies keep their old names, e.g. Q550's "CCI 20 (5 min)" runs on 10 min) → ONE
  NOTES line "Names that differ from their settings … "X" is 10 · 3 min" (a ready-made formula's inner items "… · c" are not checked).
- **QF** (`qubit-qf.js`): the operator select = the last one offering the operator (a duration row has a unit select after it); a duration
  row types the number box and picks the unit by its text; a PV waits for Qubit's "previousValue" pre-fill before typing the name, and every
  indicator re-checks its Name before Save; the dates step says to find End Date by its DD-MM-YYYY text.
- **Guide** (`quantman-guide.js` v5, 2026-12-20): PV 1 – 5 + the pre-filled name, Parabolic SAR's fields, the duration row, blur clicks inside
  the dialog (outside → "Are you sure to close without saving", No keeps the work), End Date by its text (Qubit's latest day 18-Nov-2026 on
  20 Dec), the types the program fills with no manual step (Keltner, Aroon, Williams R, FT, Chandelier, MRC, EMA, SMA, Signal, PSAR, Donchian).
- Checked: scratchpad `pv5_unit.py` (10: limit, Q447 / Q757 still run, over_back, no other of 256 quants affected, formulas ≤ 5),
  `pv5_plan.mjs` (old vs new plan on all 258 saved quants via `qm_build.mjs` bundles: 191 unchanged; the 67 changed = 64 duration rows, 15
  Parabolic SAR, Q447 / Q757's PV — nothing else; made-up PSAR / duration / PV 8 / name check), `pv5_api.py` (the live save: 6 back → 422
  named, 5 back saved then deleted), `gates75.sh` (engine 73, adj 13, genmut_unit, gm_cmp, form_cmp pass; `formulas_unit`'s "≥ 280 formulas"
  already failed before at 279; `ind_engine` stops on its old SAR "direction" quant — refused since 6 Dec). lens-api, lens-engine and
  lens-web rebuilt on the laptop (idle). Not committed / deployed.

## 2026-12-20: Q739 (NIFTY CE template) vs Qubit — why the outputs differ (analysis only; no engine change)
Owner: "why the output differs a lot" → "I want Lens 100 % accurate" → "don't overfit — Lens should work properly like a standard application".
- Same dates (Qubit's data ends 17 Nov; Lens's run went to 10 Dec, +4 trades ₹11,924): Qubit 150 trades ₹1,53,793 · Lens 134 ₹1,61,909.
  On the 112 days both traded, the first trade is identical (time, strike, entry, exit) on 98; Lens's own rules predict Qubit's exit minute on
  108 of 116 rule exits (a "forming 10-minute candle" model: 92 / 46 — Lens's last-finished-candle rule is right).
- **Qubit's start-up** (the biggest part): Qubit works its indicators out only from ITS backtest start date, and an indicator with no value
  yet counts as 0 — so "price above MRC R1" (200 one-hour candles ≈ 32 trading days) passes in its first weeks. Lens run that way (data only
  from 10 Dec 2021, no value = 0 for every indicator) trades first on 21 Dec 2021 = Qubit's first trade; shared days 112 → 119, identical
  98 → 102. Lens's proper warm-up (indicators ready before the first trade, as live trading has) is kept — Qubit's first ~3 months are a
  backtest artefact (verify: run the same quant in Qubit from an earlier start). Variants of how the MRC's averages start were tested and
  not adopted (2 – 3 trades only: no fitting).
- **Price feed at thresholds**: the rest are conditions sitting on the line — Williams %R (15 one-minute candles) −20.3 / −21.9 vs −20,
  price vs CPR R1 −0.43, vs Keltner −0.17 / +0.00 / +0.43, RSI 60.08 vs 60, Chandelier +0.16 / +0.36 — both ways; option prices match
  Fyers to 5 paise on the shared trades, so these are small differences in the INDEX minute data (high / low / close) between Fyers and
  Qubit's feed. Not fixable by rules — only with the same data.
- Seen once, not adopted (no fitting on one trade): an entry "Time Of Day Is Below 14:30" at 14:30:00 on the 14:29 close (Lens reads that
  close as 14:30); 17 Apr 2025 11:29 — every Lens condition passes by a wide margin, Qubit did not enter (₹8,362 of the gap; unexplained).
- Scratchpad: `q739_qubit.csv`, `q739_cmp.py` (by day), `q739_diag.py` (each condition's two sides at every differing minute),
  `q739_form.py` (exit models), `q739_warm.py` / `q739_nohist.py` (history / start-up tests), `q739_mrc.py`.

## 2026-12-20: the look-back check (confirmed, no change) + Q781 = Q757 (NIFTY, until 11:00) → Q779 (BANKNIFTY, from 11:00)
- Look-back (owner: "enough look-back to calculate the indicator … if it takes too many days, move the start date forward — check it is
  there"): it is — `indicators.warmup_bars` (Wilder / RMA 5 × period, EMA 3 ×, windows 1 ×) → `warmup_days`; `main.date_window` = the first
  data day + those days (also a second script's own data); `_check_strategy` refuses earlier dates in words, the builder moves From and says
  "The start date moved"; `Market(warm, history)` loads the history before day one; a run records `warmup` {by, days, late, first_day}.
  Q739: MRC 200 × 1 h → 144 trading days, data from 2017 → ready on its first day (late false).
- Q781 "NF CE till 11:00 → BN CE from 11:00 (Q757 + Q779)" (owner's account, scratchpad `combo_build.py`): index NIFTY; case 1 = Q757 +
  entry "Time of day at or below 11:00"; case 2 = Q779 with its 44 indicators on script BANKNIFTY (ids b_…, names "BN · …"), its leg on
  BANKNIFTY, entry + "Time of day above 11:00" (= its own 11:00 start) and exit + "OR at or above 15:15" (= its own 15:15 end; the quant's
  window is Q757's 09:15 – 15:20, 09:15 candle on, 10 trades a day); dates = the overlap 13 Jun 2022 – 25 Nov 2026. Q757's "EMA 50 slope
  (10 candles)" saved as 5 candles (the 5-back rule; Quantman can only do 5). One trade at a time = the engine's rule.
  Run 2029: 254 trades ₹2,72,635.5, max DD ₹2,460, Sharpe 2.78 — case 1 89 trades ₹1,82,461.5 (Q757 alone 89 · ₹1,83,072.5), case 2 165
  ₹90,174. Not expressible yet: "BANKNIFTY only if NIFTY did not trade before 11:00" — 22 BANKNIFTY trades (₹9,252) came on days NIFTY
  had traded and closed earlier (needs a case setting "only on days the cases above have not traded" — asked).

## 2026-12-20: Cases in sequence / in parallel (a quant setting) + Q782 = Q758 (NIFTY, until 11:00) → Q778 (BANKNIFTY, from 11:00)
Owner: "if NIFTY traded 9:45 – 10:30 and BANKNIFTY at 13:00 — let BANKNIFTY trade" (so Q781 is as wanted; no "only if the cases above did not
trade" rule) · "an option to run the cases parallelly or sequentially — sequence: Case 1 first, one case at a time; parallel: both cases
independently, even at the same time; default sequence".
- `options.cases`: "sequence" (default — the engine as always: one trade at a time, at each minute the first case whose entry is true) or
  "parallel" (`strategy.normalize` checks it). `sim.Run.run` → `_run_parallel`: each case as its own quant (`Run({**s, "cases": [case]})`,
  `_sub`), one indicator cache shared (`_Share`, the parent's `_share`), trades together by (day, entry minute, case place), numbered again,
  `skipped` added up; its own max trades a day, daily targets and positional days per case. Lean runs (the optimizer) do the same, each case
  on the Rust kernel.
- The Rust sweep (`sweep.Plan`) and the Rust genetic search (`gmplan.GmPlan`) decline parallel quants in words → the Python engine (the
  adjustment research's AdjPlan already declines more than one case). Lens Live: `paper.paper_ready` refuses a parallel quant ("Deploy each
  case as its own quant, or set Cases to In sequence") — Live keeps one trade at a time per deployment until it supports parallel.
- Builder: Trading → "Cases" (`#b-cases`, shown with 2+ cases); View details shows it; Copy for Claude adds a NOTES line.
- Checked: scratchpad `par_unit.py` (10: default sequence = stored run 2029 exactly; parallel = each case alone together, 261 vs 255 trades,
  6 overlaps; the optimizer's lean run = each case alone; Live refuses; a wrong value refused; one case + parallel = sequence),
  `par_opt.py` (a grid on Q781 parallel: the sweep declines → Python engine; each top setting = a plain backtest), engine suites (engine 73,
  adj, pos, re, fill, first, knob2, pair49, qm_rules, swap) + core_cmp all pass; the page builds. Laptop lens-api / engine / web rebuilt.
- Q782 "NF CE till 11:00 → BN CE from 11:00 (Q758 + Q778)" (`combo_build.py` A_ID=758 B_ID=778, the same build as Q781): run 2030 — 209
  trades ₹2,93,107, max DD ₹2,876.75, Sharpe 3.05; case 1 76 trades ₹1,64,320 (= Q758 alone exactly), case 2 133 trades ₹1,28,787.

## 2026-12-20: manual optimizer — Signal levels + adjustment legs; Q783 / Q784 replace Q781 / Q782
Owner: "the manual optimization must consider case 2 … the adjustment legs and their SL, TSL … iteration inside the signal is missing …
build the 2 combinations again, no times in names, keep it dynamic; delete the earlier two".
- Case 2's conditions / legs / adjustment levels / targets were already offered (`knobsOf` loops every case). Added: section "Signal levels"
  (`sec: "sig"`) — every number / time inside a Signal item, path ["indicators", i, "cond", "terms", k, side, "num" | "time"]; the SL / TP /
  trailing X, Y / book profit P1, P2 of the legs an adjustment opens (Legs section, "<adjustment> · new leg"). Engine: `optimise.knob_path`
  takes both (+ book P1 / P2 of an adjustment leg); `check_knobs` lets a Signal level be negative. Test (`sig_opt.py`, Q783: the Signal's
  11:00 × BANKNIFTY leg SL): on the Rust sweep, every top setting = a plain backtest.
- Q783 = Q757 + Q779, Q784 = Q758 + Q778 (`combo_build.py`): names "NIFTY + BANKNIFTY (Qa + Qb)", cases named by their script; case 1's
  window is a Signal item "Time of day at or below 11:00" (as the owner's Qubit quant) read by its entry — optimizable. Trades identical to
  Q781 / Q782 (255 / 209, 0 differences); Q781 / Q782 deleted. Laptop rebuilt.
- Not yet (asked): the genetic optimization / mutation / adjustment research change case 1 mainly (genmut reads case 0's terms; AdjPlan
  declines more than one case → Python).

## 2026-12-20: Portfolio page — turn a quant on / off
- `portfolio.jsx`: "What each quant brought" has an "On" tick box per quant (`off` set, `on` = the ticked ones). A quant ticked off is left out
  of the trades, the curve, the tiles (Quants "n of m", worst fall, from → to) and the moves-together card; its row stays, dimmed, "Off — left
  out of the portfolio". The last quant on cannot be ticked off. Nothing stored (a reload shows all on). lens-web rebuilt (laptop).
- Also built today: Q785 = Q757 + Q778, Q786 = Q758 + Q779 (`combo_build.py`).

## 2026-12-20: Days to expiry (indicator type "dte") + copy / paste conditions
- `dte` (indicators.CATALOGUE, DAILY, CHOICES expiry current_week / next_week / current_month / next_month): Quantman's "Days To Expire" —
  `sim.dte_values(mk, which)`: per run day the trading days (blocks.trading_days ∪ the run's days) from the day to `mk.expiry(di, which)`, 0
  on the expiry day, NaN without that expiry; computed in `Run.indicator` (compute() never sees it; the sweep loads it through Run.indicator).
  Checked on BANKNIFTY current month: 24 / 25 / 26 May 2022 → 2 / 1 / 0, 27 May → 24 (30 Jun); 28 Jul, 24 Nov 2022 → 0. Builder: "Days to
  expiry" (Price group, no interval). Q787's Qubit Case 1 (expiry day → next month) still can't be backtested: no BANKNIFTY next-month
  options are stored (date_window refuses) — load them in the data console; live picks next month from the live contract list.
- Copy / paste conditions (`builder.jsx`): every condition box (Entry, Exit, Adjust when, a Signal's True when) has Copy and Paste. Copy =
  localStorage `lens_cond_clip` {terms, joins, inds: every indicator the terms read + what those read}. Paste = `mergeClip` (an indicator with
  the same settings is reused, an id clash gets `<id>_2`, refs rewritten) + `addTerms` (AND after the existing terms); one builder update
  (`pasteAt(case, "entry" | "exit" | adjustment index)`). Leg-reading terms only where legs can be read (Entry drops them, said); legs are never
  copied (Copy and edit duplicates a quant). A Signal box pastes only terms whose indicators are above it. Test `clip_test.mjs` (7, Q739 → Q757).

## 2026-12-20: Live portfolios — a portfolio and its live copies kept apart; the order manager's freeze rule
Owner: "a portfolio is different, a portfolio live is different … pause, mode change, another copy to another account … the complete live
portfolio page like the live quant: each quant's performance as a filter, the overall P&L and drawdown with cycles … today if I deploy the
portfolio I can't deploy another"; then "all the trades through the order manager — 10 orders a second + the freeze quantity per order … if it
crosses the freeze quantity just split the order in 2 or more".
- **Data:** `live_portfolios` (id, user_id, portfolio_id, name, created_at; own rows — `db.OWN`, row-level security) and
  `live_deployments.live_pf_id` (paper.COMMANDS_SCHEMA; a once-only backfill groups older portfolio deployments by portfolio). Each Move to live
  (`POST /api/portfolios/{pid}/live`) makes a NEW live portfolio named "<portfolio> · Paper | Shadow | Live[ · account]" — the old "already
  running" refusal is gone, so one portfolio can run on several accounts / modes. Auto-compound refuses while a portfolio runs as more than one
  live copy (`_pm_compound`, 409) and when starting a second copy with compound on.
- **API:** `GET /api/live/portfolios` (each live portfolio with its deployments and their daily P&L from live_dep_days; empty ones left out) ·
  `POST /api/live/portfolios/{lid}` {action pause | resume | stop | start | delete | mode, mode paper | shadow | live, account_id} — the group
  actions run `deployment_act` on each deployment (skipped ones listed); mode only while every deployment is stopped / error, Shadow and Live
  need an account; delete removes the live portfolio once nothing was skipped. `/api/live/deployments` rows carry `live_pf_id`.
- **Page:** Live → tabs Deployments · **Portfolios** (`/live/portfolios`, `livepf.jsx`) · Market data. The Deployments tab leaves portfolio
  deployments out. List: name (LP<id>, from portfolio n, since), mode, account, quants, live profit, status, Pause all / Resume all / Stop all /
  Start all, and when all stopped Change mode (+ account) / Delete — each with a confirm where it matters. Detail `/live/portfolios/<id>`: tiles
  (live profit, drawdown, days, quants n of m), the curve + drawdown chart with its cycles, each quant with an On tick (filters every figure; the
  last one can't be ticked off), rows open the deployment's own page.
- **Order manager (orders.py):** already one queue per broker account, ≤ `max_ops` 10 actions a second, exits first. Now `per_order(lot, fz)`
  = whole lots STRICTLY below the freeze quantity (the broker lists give the first refused quantity: BANKNIFTY 601 → 600 an order, NIFTY 1756 →
  1755) and `freeze_units(row)` = MCX freeze (lots in Dhan's list) × the Noren lot (Shoonya / Flattrade order MCX in units). `slices` uses it
  for entries, stops / targets and exits; Close everything (`flatten.close_all`) uses it too (its MCX slices were 20 units for SILVER's 30-unit
  lot — refused) and is now paced ≤ 10 a second (`pace()` before every cancel / order). Every contract on today's map has a freeze quantity.
- Tests (scratchpad): `lpf_test.py` (12, API as user 286, Paper), `lpf_ui.py` (19, browser: list, detail, tick filter, pause / resume, phone,
  console), `omgr_unit.py` (17: per_order, freeze_units, slices, close-all slices + pace, the Desk's pace). orders_unit / noren_unit /
  manual_unit / shadow_unit fail the same checks on the committed code (they still expect a resting target beside the stop — the 2026-12-14
  rule changed it): to update.
- **Round 2 (2026-12-21, owner: "no live information in the portfolio … the portfolio as a single live, its quants inside … many deploys under one
  portfolio … stop the whole portfolio or a single quant … the real trade with the portfolio"):** the portfolio page (pm.jsx) has no live box any
  more (`LivePortfolio` removed; auto-compound moved to the live portfolio page, `livepf.jsx Compound`), Deploy is never blocked by a running copy
  and its dialog offers Paper · Shadow (no orders) · Live (real orders, the account; the button says "Start with real orders"); after Start the page
  opens that live portfolio. Live → Deployments: each live portfolio is ONE row (Portfolio chip, LP<id>, n quants, status counts, today's P&L) with
  Pause all / Resume all / Stop all / Open, a caret shows its quants under it (`dp-pf`, `dp-sub`); the earlier filter never applied (the list
  answer is an object) — fixed by grouping. The live portfolio page: per-quant Pause / Resume / Stop / Start (`QuantAct`, the others go on).
  Test `lpf_ui2.py` (24: analyse, no live box, deploy twice from the portfolio page, one row each, caret, Pause all / Resume all on the row, the other
  copy untouched, tiles, charts, compound card, a single quant's Stop, phone, console).
- **Round 3 (2026-12-21, owner: "the compound's live indicator data — what criteria, is it met — like the live quant; how many times it compounded /
  de-compounded and their transactions; compound on the overall portfolio profit, not each quant; a warning when the type changes; the complete
  transactions on the live portfolio page, the same table as the live quant, with the chart"; then "keep every strategy as NRML orders"):**
  - Compounding was already one account per portfolio (every quant's day P&L added, one size factor × every quant's starting lots). Now it is tied
    to ONE live copy: `settings.compound.live_pf` (set by `_pm_compound`; older settings → the first live copy running) and `pfwatch.compound`
    counts and resizes only that copy's deployments (`inbox.DEP_COLS` carries `live_pf_id`).
  - `pfwatch.view(c, p, lid)` + `GET /api/live/portfolios/{lid}/compound` (read only): the SAME days the live step used (`compound.days`) replayed with
    the same code → size, account, high, fall, floor, compounds / de-compounds counted, every size change (day, ▲ / ▼, from → to, account, day's
    P&L, why, each quant's lots before → after — never under 1 lot, as the live step), the rules for the next close with their values and ✓ / ✗
    (modes: new high, 5 days since the last step up, the profit pays for a bigger size, above the floor / the brake, the cushion; custom and
    profit-funded: each of the strategy's conditions with its two values and its answer on the last day, the every-N-days rail, the affordable
    size, the fall trigger, the floor), `same` = the replay equals the stored live size, `below_one` = the size is under one lot for some quant.
  - Page (`livepf.jsx Compound`): status chip, the rule in words, 5 tiles, the two checklists, the lots table, the transactions table, the type
    buttons with a warning pop-up for turn on / change type (names both, says the count and high start afresh) / restart / turn off.
  - `GET /api/live/portfolios/{lid}/trades`: every quant's `_dep_history`, tagged (dep, quant, live, paper), the totals of all together;
    `LiveHistory` (deploy.jsx) takes `src` + `multi` (a Quant column; chart and log by the trade's own deployment) and is on the page.
  - **Known (existing compounder, not changed):** with 1 lot per quant the size moves 1× → 1.75× without any lot change, and one brake takes it to
    0× while every quant keeps trading 1 lot live (the live step never writes under 1 lot) — the page says so (`#lpf-comp-below`); asked the owner.
  - **Every live order is NRML** (`execute.Exec.product = "M"` always; the deploy window shows "NRML · every order"; a lower-case "nrml" setting
    used to fall through to MIS). A per-quant product comes back with the owner's new design.
  - Tests: `lpc_test.py` (13: compounding tied to copy A, 70 days stepped by the real live step, copy B's profit never counted and its lots never
    moved, the view = the live state and the deployments' lots, 4 compounds / 2 de-compounds with reasons and lots, the rules, 404), `lpc_ui.py`
    (18: turn on / change type / turn off each warn first and Cancel changes nothing, tiles, checklists, lots, transactions section, phone,
    console), `lpf_ui2.py` (24) again.

## 2026-12-21: Copy for Claude (Qubit) — every case, guide v6
Owner's GUIDE UPDATE: "currently only Case 1 is covered … bring the other cases, their own legs and adjustments".
- `quantman.jsx qubitPlan`: the plan is `{…, inds, cases: [{entry, exit, legs, adj}], legest, manual}` — every Lens case, each with its own Entry /
  Exit rows, legs (segment, expiry, CE / PE, side, strike mode, strike or premium, Item, lots, SL, TP, trailing) and adjustments (Adjust When rows;
  Close names the leg, Open is a full leg); indicators one shared list. Every leg is `{L<case>.<Lens leg>}` (conditions "Case N Leg {L…} …",
  Close actions, manual texts); `legest` = the expected Qubit number (one count across the run: each case's legs, then each adjustment action
  row). Per-case Transaction Targets are manual lines naming the case. Stochastic Oscillator ("Period", "Signal Period"; a NOTES line when Lens
  smooths %K) and Stochastic RSI ("Rsi Period", "Stochastic Period", "K Period", "D Period"; `verify` → QF reads the card after Save) are filled
  by the program; outputs "<name> K" / "D". Time Of Day ≤ T → isBelow T + 1 s, ≥ T → isAbove T − 1 s (`secShift`).
- `qubit-qf.js`: `QF.case(n)` (Add Case — never Copy Case —, select "Case N", wait for its Edit signal boxes); every lookup scoped to the visible
  panel (`edits()`, `legDels()`, `closeSels`, the action selects); `QF.leg(k, L, key)` = the k-th leg row of the selected case, Qubit's number
  from its "Delete Leg N" → `QF.legmap[key]`; `L()` resolves `{L1.2}` from legmap, else `legest`; `QF.row` reuses the last row when its left
  box is empty or this same step added it before failing (`QF._row`); `QF.dates(from)` = Last year → Custom → Start Date only (only the start
  is checked); `QF.check()` selects each case and reports its legs / adjustments / closes not chosen + the case text + LEG NUMBERS;
  `QF.load` accepts an old plan (top-level entry / exit / legs / adj = Case 1).
- `quantman-guide.js` QM_GUIDE v6 (2026-12-21): cases, leg numbers, dates the simple way, row recovery, Time Of Day, duration rows, Stochastic,
  Stochastic RSI, Parabolic SAR, Don Chian, the full "filled by the program" list.
- Tests (scratchpad): `qm6_plan.mjs` (all 254 of the owner's quants: 186 of 250 single-case plans identical with legs resolved, the other 64 only
  by Stochastic now filled / Time Of Day ± 1 s; Q783–Q786 every case with its own rows, legs, adjustments, leg refs of its own case, one count;
  a made-up 2-case quant), `qf_cases_ui.py` (16, QF on a stand-in page `qf_mock.html` that numbers legs unlike the plan's guess: Add Case, scoped
  panels, real leg numbers in Close and rows, a broken row reused, the open leg's full settings, QF.check every case).
- **v7, the same day (the first multi-case fill's GUIDE UPDATE):** Qubit numbers legs PER CASE (Case 2's first leg = "Case 2 Leg 1") → `legest`
  starts at 1 in every case (the case's legs, then its action rows); leg conditions take every operator (only Time Of Day is limited);
  `QF.check()` counts "leg rows" and "close rows" apart (`isClose`: a Close action row has a "Delete Leg" button too; the walk up stops where a
  block holds more than one); `QF.next()` defaults to 15 s and answers "BUSY" while another call still runs in the page (`QF.busy`; QF.done /
  QF.go / QF.check too) — a call that timed out on Claude's side keeps running. Tests: `qm6_plan.mjs`, `qf_cases_ui.py` (18: the stand-in now
  numbers per case, skips one at Add Adjustment, a BUSY second call, leg / close rows counted apart).

## 2026-12-21: Live quants — each deployment its own quant (L<id>), edited while stopped, every change a version
Owner: "the option to edit the live quant — lots, conditions, anything … Qubit makes a separate quant for each live with its id … stop, edit, restart, or
create a new live quant from the existing one … every change a version, go to any version … from the live, create a backtest … NRML / MIS, buffers,
every deploy setting on the live quant … the 5 live quants of the portfolio the same way". Chosen defaults: the existing deployments are converted in
place (their trades, logs, broker tags and compounding kept); edits only while stopped (as Qubit).
- **Data** (`paper.COMMANDS_SCHEMA`): `live_deployments.version` (default 1) and `live_versions` (dep_id, version, at, kind created / edit / restore /
  copy, note = your words + what changed, name, strategy, mode, account_id, lot_mult, settings; row security via the deployment, `db.OWN`). Every
  deployment gets its version 1 at start-up (an INSERT … WHERE NOT EXISTS — the in-place conversion) and `_deploy_one` writes it for new ones.
  The deployment row already held its own strategy copy and settings; the live service rebuilds a deployment when `updated_at` changes, so an
  edit (saved while stopped) is what the next Start trades.
- **API** (main.py, all `_live_user`, own rows only): `POST /api/live/deployments/{id}/edit` {name, strategy, mode, account_id, lot_mult, settings,
  note} — only when stopped / error and not holding overnight (`_live_editable`), the content checked as a deploy (`_live_check`: normalize +
  paper_ready, `clean_settings` incl. MIS refused for positional, the account the person's) → `_live_save` (version + 1, `_live_diff` words: lots,
  mode / account, each setting, indicators' settings, each case's conditions / adjustments / targets, each leg's SL / TP / trailing / lots, the
  trading options), refuses "Nothing changed"; `GET …/versions`, `GET …/versions/{v}`; `POST …/restore` {version} (a NEW version with that one's
  whole content; the current one refused); `POST …/copy` {name} (a new stopped live quant, its version 1 "copy of L… version n");
  `POST …/backtest` {version} (a new quant "L<id> v<n> · name" from that version, its start to the latest data — `quant_new(fit_dates)`); `POST
  /api/live/portfolios/{lid}/settings` {settings} (order settings for every quant, each a version; all must be stopped; unchanged quants skipped).
  Trades carry `version` (the version whose time is before the trade's entry — versions change only while stopped); the log has "Version n saved —
  …" (`live_events` kind `version`).
- **NRML / MIS per live quant** again (`execute.Exec.product`: "MIS" → I, anything else → M; positional = NRML only); the deploy window offers both.
- **Screens:** the live quant page shows `L<id>`, `v<n>`, "from Q…" and Backtest quant · Edit settings · Edit strategy (both disabled unless stopped) ·
  Versions · Backtest · Copy; Edit settings = the deploy window in edit mode (`DeployDialog edit=`, "Save as version n+1", a note); Edit strategy =
  `/live/<id>/edit` → the builder in live mode (`Builder live=`: the live copy, no folder / templates / Run backtest, "Save as version n+1" + note →
  back with "Version n saved"); `Versions` (deploy.jsx): every version with what changed, View (`QuantDetails`), Backtest, Go to this version.
  Lists show "L<id> · v<n> · from Q…"; the live portfolio page: Edit per quant and **Edit settings for all** (`DeployDialog pfEdit=`).
- Tests (scratchpad): `lq_test.py` (26 API: v1 at deploy, refused while running, settings / strategy versions with words, invalid / MIS-positional /
  nothing changed / no account / another's account refused, restore = v1's content, copy, backtest a version run to done, another person 404, the log,
  trades tagged by version, settings for all), `lq_engine.py` (the edit changes `updated_at`; on Q732's 8 Dec v1 and the edited SL 3 % decide
  differently and the row's decisions = the edited version's — the old replay gate skips quants whose indicators name their own script), `lq_ui.py`
  (27 browser: chips, disabled while running, edit settings → v2, builder live mode → v3, versions / view / go back → v4 / backtest in a new tab /
  copy, Start again disables editing, settings for all, the list, phone, console); earlier suites again: lpf_test, lpc_test, omgr_unit, lpf_ui2, lpc_ui.
- **:59 the default entry timing (same day, owner: ":59 as the default for all the quants and in the current running quants — it must not affect
  anything other"):** `paper.SETTINGS["entry_at"]` default "59" (and the service's reading of a missing value), deploy.jsx `DEFAULTS.entry_at`
  "59", the live quant page's Entry orders tile. Existing live quants set once by scratchpad `set59.py` (every live quant not at :59 → only
  `settings.entry_at` = "59", a version each "entry timing :59 — the default for every quant (owner); entry at 00 → 59", running ones too — run
  outside a session). :59 sends only NEW entries on the forming candle; exits, stops, targets, trailing and adjustment exits are unchanged.
  Tests: `set59_test.py` (10: the cleaner fills 59 / keeps an asked 00, a new deploy 59, the script changes only entry_at on every live quant with
  one version each, a second run changes nothing), `set59_ui.py` (the Deploy window opens on :59), `lq_ui.py` again.
- **View details on every live quant (same day, owner: "for every live quant the View details like the quant's, in the same UI, + the live
  settings I chose"):** `QuantDetails live=` (details.jsx) — the same window as a backtest quant's; the run card says Paper / Shadow / Live, "L<id>
  · version n", "From Backtest Quant Q…", status, live since; a **Live Settings** card (`LIVE_ROWS`: where it trades, lot multiplier, product,
  entry orders, every buffer / retry, stop loss at the broker or Lens watches, worked out from, buy legs first, square off on a failed entry, the
  day's max loss — in words). Header button `#dp-details` on the live quant page; Versions → View shows that version's own settings; the live
  portfolio page's quant rows open the live quant (Open / Edit). Test `lqd_ui.py` (11: the strategy sections word for word = the backtest quant's
  window, the live settings, a version's own settings, phone, console).
- **v8, Q795's fill (same day):** Qubit's Math offers a CPR's Pivot, BC, TC, R 1–R 5, S 1–S 5 only. `qubitPlan`: a case row "CPR width below /
  at or below / above / at or above a number" (the width directly, or a Math that is just one CPR's width — `wAlias`) → a copy of that CPR with
  Narrow (Wide) Range = the number (`wCopy`, appended to the indicators, a NOTES line) and the row "<copy> Is Narrow / Is Wide" equalTo True; the
  alias Math is left out when only such rows read it (`aliasNeed`); a width read any other way (another Math, a Signal, against an indicator) →
  three Math items TC − BC, ÷ Pivot, × 100 after the CPR (`wNeed`, label `<cpr> Width`, a NOTES line: Lens's TC is the upper edge, Qubit's may sit
  below BC). Duration rows "at or below / at or above N minutes" → isBelow / isAbove N × 60 ± 1 seconds; QF's unit select matches "second(s)".
  Guide v8. Test `qm795.mjs` (13: only the 23 quants reading a CPR width / an at-or duration row change; Q795: the alias out, the copy with
  Narrow Range 0.018, adjustment 7 row 1 "… Is Narrow" = True, ≤ 52 min → isBelow 3121 s, no manual step, steps 1–71 as before; the fallback
  Math on a made-up quant).
- **The manual steps from the plan (same day, owner: "in the manual steps why is it not fixed … don't use % or any other symbols in the name —
  Qubit eliminates those symbols"):** `quantmanSteps(s, name)` is now written from `qubitPlan` — the same indicators (names as Qubit keeps them,
  Qubit's field labels, select values, Candle Interval, Field), every case's Entry / Exit rows in Qubit's words (Is Above … Equal To, ± 1 s times,
  durations in seconds, a CPR width as the copy's Is Narrow), legs (side, expiry, option / future, lots, spot strike or premium, Item, SL / TP
  unit and value, trailing X / Y) with the expected leg numbers, adjustments (Close Leg n / Open Leg n), the by-hand list, Expiry and the NOTES as
  "Good to know". Every fix to the plan reaches the manual steps too. Tests `qm_manual.mjs` (10 on all 254 quants: every Name letters / digits /
  spaces, no "·" Lens wording or "Width %" typed into Qubit, Q795's copy / Is Narrow / 3121 seconds, both cases of Q783), `qm_ui.py` (renders).

## 2026-12-21: a stuck search ends by itself (O2080)
O2080 (Q804, genetic mutation, 10 lakh) stayed "running" at 97 % for ever: the Rust search had declined ("a pointer the sweep cannot name"), the
Python search's helpers were killed for memory 22 times (cgroup oom_kill), and the job's process then slept on a futex with 0 CPU holding 14 GB.
Stopped by hand (marked failed, its tree killed; no genmut journal existed — one is written only when paused). The decline could not be
reproduced (Q804's own run, a 3,000 and a 10-lakh preparation in a test container all ran on Rust) — it depends on the candidates a run builds.
- `sweep.Plan`: the refusal now names the value ("a pointer the sweep cannot name: <indicator>.<output> (dtype, not contiguous)").
- `runner.stalled` (every 30 s beside `reap`): a job (not a "blocks" build) whose whole process tree used NO CPU for `STALL_S` (LENS_STALL_S,
  1,200 s) → marked failed with `STALL_MSG` (plain words, "please start it again"), every process of the tree killed; not started again.
  `KIND_OF` = each running job's kind. Tests: scratchpad `stall_unit.py` (5: a stuck job and its helper ended and marked, a busy job and a
  sleeping blocks build untouched), `reap_unit.py` again.

- **Compounding round 2026-12-22** (owner: "manual amount per lot … the quant behind the default compound … edit button … profit-funded stops
  after 2023 … how much of the profit to use"):
  · **No ceiling** (owner chose "No ceiling", backtest only): `pfcomp.F_MAX` 1,000 → 1,000,000, `LOTS_MAX` 1,000,000 replaces every 1,000-lot
    cap (lots_at, fmax_of, ladder_of; comp.rs `F_MAX` / `LOTS_MAX`). Why: on portfolio 126 (₹25 L) profit-funded reached "1,000 lots of the
    largest quant" in 2023 and never grew again. Live still holds 1,000 lots a deployment (`lot_mult` le=1000, pfwatch `min(1000, …)`).
  · **Profit-funded "Use of the profit"** `S["use"]` 10 – 100 (default 100 = before, bit for bit): size paid for = (C0 + use % × profit) ÷ N1
    (`pfcomp.funded_aff`; comp.rs `Steps.use_`, read as an optional 7th number of the funded block — the research genome keeps 100).
  · **Safe / Balanced / Aggressive as strategies**: kind `"share"` (reinvest / brake / floor % of the limit, `up_by` step, `every` wait) =
    the modes' own `start` / `step` with its numbers (`pfcomp.Share`, `custom_params`, `step` reads `prm["up"]` / `prm["wait"]`); PRESETS
    safe / balanced / aggressive; runs on the Python reference only (`evaluate` skips Rust for it); research refuses to improve one (422).
    Page: every default way's result has **Edit a copy** → Build your own with its numbers (third kind "Share of the profit"); the original stays.
  · **Your money per lot** (`POST /api/portfolios/{id}/money` {mode auto|mine, per_lot}): settings `money_mode` / `per_lot`; the Lots table
    has Automatic | My amount per lot (an empty box = the automatic amount for 1 lot = its busiest day's money + its own worst fall,
    `pfcomp.auto_per_lot`); Money you need = Σ amount × lots. `pfcomp.own_money1` → `own1` replaces money1 and profit-funded's N1 (DM 0, no
    buffer) in `run`, `run_custom`, `assess`, `_pm_compound`, `compound_for` and the test endpoint; saving re-analyses the compounding.
  · Tests: comp22_unit 20 (Rust = Python at 80 %; the share presets = the modes exactly), comp22_api 10, comp22_live 8 (Paper, user 286),
    comp22_ui 12 of 14 (the 2 left: the hover-only text and the laptop's pre-existing 401 / live-health console lines); pfcomp_unit 29,
    pfcomp_custom_unit 23, pfcomp_rust_unit 55 of 56 (its version check still says 30; the core is 31).

- **Most lots per live quant = an admin setting** (2026-12-22, owner: "the 1,000 could be a setting in the admin app … I can extend it"):
  `lens_limits.live_max_lots` (default 1,000; runner.SCHEMA). It caps a deployment's `lot_mult` — the multiplier of each leg's own lots — PER LIVE
  QUANT (not per portfolio, not per broker account). `main.live_max_lots` / `_lots_ok` in `_deploy_one` (Deploy + Move to live) and `_live_check`
  (edit / restore / copy / Edit settings for all); pfwatch `max_lots` holds auto-compound at it (Inbox says "held at the admin's limit"). The
  table's CHECK became 1 – 1,000,000 (paper.COMMANDS_SCHEMA, runs at API start). Admin: Hyperplane ⚙ Admin → Lens → Live feeds → "Most lots
  per live quant" (`GET/POST /api/admin/lens/live/limits` → `/internal/admin/live/limits`, shows the largest live quant now). Test: maxlots_test 7.

## 2026-12-22: the adjustment research senses your own second exit (no more a "Quick exit" stacked beside yours)
Owner: "it was not sensing the existing manually added quick exit or secondary exit … even added by me, the system must identify it"
(Q737 = run 1933 / 1934 on Q736: Q736's "Adjustment 1" closes leg 1 on Math RSI / MACD while the case has its own Exit when; `units()` called
it "your exit", left alone, so the ready-made "Quick exit" was added beside it).
- `adjres.units`: an adjustment that only closes your legs = **quick** ("Quick / second exit", `UNIT_FAMS`) when it reads the legs' profit /
  time in (as before) OR reads indicators / Signals while the case has its own Exit when (or an earlier such adjustment already stands for the
  exit). **exit** (left alone) only for a time-only square-off ("Square off 15:14"), a linked close that reads only legs' in / out flags
  ("close leg 2 when leg 1 exits"), and — with no Exit when — the first indicator one (Q193 "Signal Ex OR 15:14" stays your exit). **repair**
  now needs a side closed (`exited` / `exited_loss` is true); a straddle's quick exit ("leg 1 exited is false …", Q729) was called repair.
- Owner's 266 quants: 99 adjustments exit → quick, 1 repair → quick, nothing else changed. Q736 quick / ready: "Your own (Adjustment 1)"
  tuned and kept, the ready-made one only "instead of yours" (not better) — no second quick exit. Test: scratchpad `adj3_struct.py` (FAILS
  none), `units_diff.py` (old vs new on every quant), `adj3_run.py` QID=736 FOCUS=quick (run on the lens-engine service: lens-api's memory
  limit kills a Market load silently).
- Found, not changed yet (owner's other two points, asked first): the ready-made / mutation results act on few trades — the PE quant
  (Q792 – Q795) trades 152 times in 5 years (26 AND entry terms), so a quick exit touched ~7 – 19 trades and the mutation stacked up to 13
  conditions for them (2045: 6 conditions; 2052: scaling +₹2 L but worst fall ₹2,721 → ₹4,548); the mutation's genes are 160 of ~300
  drawn at random per run, each at fixed settings (RSI 7 / 14 / 21 × 1 / 5 / 15 min, CPR wide / narrow + the formula library).

## 2026-12-22: the adjustment research — quality checks, a wider gene pool, only what Qubit fills by itself
Owner: "the output of the reverse trade, quick exit or the scaling is not up to the best quality … still giving the most garbage"; "the
mutation … gives almost the same output as the original … try all the indicators, different settings, even the CPR"; "it should work on
Qubit as well". All choices read the ranked days only (HONEST, round 68).
- **Qubit:** `adjres.QUBIT_AUTO` = `QUBIT_TYPES` minus VWAP / Half Trend / ROC / MFI / Last N (Qubit lists them but they are a MANUAL step);
  `qubit_ok(items, strict=True)` also refuses a Stochastic with %K smoothing > 1 (Qubit has no such field). The mutation's genes are strict.
- **Wider pool** (`genmut.gene_pool(..., wide=True)`, only the adjustment mutation asks for it; the usual genes first with their ids
  unchanged, so genmut's own searches are untouched): `_wide_raw` RSI 5 / 7 / 9 / 14 / 21 / 28, ADX 14, CCI 20, Stochastic 14 (no smoothing),
  Williams %R 14 × 1 / 3 / 5 / 15 / 30 / 60 min, ADX 7, CCI 14 / 50, Aroon 14 / 25; `_wide_lib` Super Trend side (7·3, 14·3, 10·1.5) × 5
  intervals, EMA spreads 9/21, 20/50, 50/200, price vs EMA 50 / 200, CPR day Fibonacci S1–R1 / S2–R2 and Camarilla S3–R3 / S4–R4 position,
  room to R2 / S2 (day, week). Strict pool for BANKNIFTY: 274 → 368 genes.
- **Screen** (`AdjMut._events`, `_split_gain`, `_screen`): the moments your adjustments acted on the ranked days (an opener at its leg's entry
  minute, a close at the leg's exit minute; Δ = the trade with − without that adjustment) → every gene read there (24 at a time as entry
  terms of one Run) → score = the best "above / below a level" split's share of the harm cut (keeps ≥ a fifth of the moments, ≥ 3) → the
  bank (`MUT_GENES` 160) takes the promising ones first (score > 0.02, ≤ `SCREEN_PER` 3 of a kind, `SCREEN_SHARE` 75 %), the rest drawn.
  Step note "screen". Fewer than 6 moments → the bank is drawn as before.
- **Quality** (`MIN_ACT` 8, `ACT_SHARE` 5 %, `COMPLEX` 0.02): `AdjMut.MAX_O, MAX_C` = 3, 2 (was 6 / 4); each added condition costs 2 % of the
  number (was 0.4 %); `_prune` drops any piece whose removal scores as well; `_quality` walks the best ≤ 8 trimmed versions and keeps the
  first that changes ≥ max(8, 5 % of the ranked trades) trades vs the start (changed + new + gone), else the start (step note "quality",
  `mutation.quality`). Ready-made picks go through the same gate in `run.best_of` (`res.quality.thin`, a note at the top of the steps);
  the final pick too (`res.quality.final_acted / final_thin`, note "the best version found changes only N trades … keeping your quant as it
  is is just as good" — the ranking is still shown).
- **Measured** (20,000 budget, mutate, old code vs new): Q794 reverse — old: nothing better than now (its best ₹3,04,924); new: 165 better,
  pick ₹3,08,531 vs yours ₹3,08,391, 17 trades acted on (the reverse trade acts at only 19 moments of the ranked days — a small change is
  the honest answer; its whole-period worst fall ₹3,226 vs ₹2,721 comes on the unseen days). Q794 scaling — old ₹3,94,827 (672 better);
  new ₹4,05,380 (2,274 better), 30 trades acted on. Q794 quick — nothing better either way (your quant stays). Q736 quick — your own
  Adjustment 1 changes 3 trades → left out; the final pick changes 6 of 243 ranked trades → the "keep your quant" note.
  Qubit plans of every pick (`qubit_out4.mjs` on the rebuilt `qm_bundle.mjs`): 0 STOP, 0 manual steps (Q794's own smoothed Stochastic gives
  its usual note). Engine: rust (adjplan) in every run.
- Tests (scratchpad): `mutq_unit.py` (split score, pool, strict filter — FAILS none), `adj3_struct.py` (FAILS none), `adj4_run.py`
  (QID / FOCUS / MODE / TAG → `out4/adj4_<tag>.json` with the pick), `oldapp/` = HEAD's code for the before runs.

## 2026-12-23: copy a portfolio, or everything, from one Lens to another (laptop → server)
Owner: "copy and paste the whole portfolio with the quants and the saved data … just like the quant's Copy button … all the research from the
local, paste it to the server"; "every quant will rerun with the server data, right?" — yes: backtests and portfolio analyses run again on the
importing Lens's data by themselves; optimizations are copied as they are, marked where they were tested.
- **Two ways** (`frontend/src/transfer.jsx`): **Copy portfolio** (`#pm-copy` on a portfolio page → the package as text on the clipboard; the
  other Lens: Portfolios → `#pm-import`, or Quants → `#q-import`, paste) · **Export / Import** (Quants → `#q-export`: a gzip file
  `lens-<local|server>-<date>.lenspack.gz` with every quant, folder and portfolio, optimizations ticked by default (`#tx-runs`); Import →
  Choose a file). The Import window (`ImportModal`): paste (`#tx-text`) or a file (`#tx-pick` / `#tx-file`), **See what comes across** (`#tx-look`
  = the same import as a dry run, rolled back — exact counts: `#tx-q` quants, `#tx-p` portfolios, `#tx-r` optimizations, what is left out and
  why) → **Import** (`#tx-go`). A file's preview is sent without the optimizations' reports (`packText` strips `result`, in the browser).
- **The package** (`backend/app/transfer.py`, `FORMAT` 1): JSON lines in the order header → folder → quant → portfolio → run; keys are the old
  ids, only to link lines. `export_lines` streams one row at a time (`strategy::text` / `result::text`, never parsed — lens-api has 256 MB);
  `gzip_chunks` 1 MB; `open_lines` (gzip by its magic bytes, `MAX_LINE` 64 MB a line, `MAX_RAW` 3 GB unpacked). Upload ≤ `MAX_UPLOAD` 400 MB
  (Caddy `request_body /api/import 400MB`; every other `/api/*` still 64 KB). The export answers `Content-Encoding: identity` so the GZip
  middleware leaves it alone.
- **Import rules** (`apply`, one transaction as the person — `udb`, RLS): a quant whose strategy is already there (`canon`: sha256 of the sorted
  JSON) is reused, not doubled; otherwise checked like a saved one (`main._tx_check`: normalize, dates fitted into this Lens's `date_window`,
  `_check_strategy`; the 6 – 10 candles-back limit is not applied to copies) → inserted with `rerun_pending`; one this Lens can't run is left out
  with the reason. ≤ 500 new quants an import. A portfolio needs ≥ 2 of its quants; its settings checked (`_tx_pm`) — kept beside the page's
  settings: the saved compound strategies (`compound_saved` / `compound_active` / `compound_rules`, each through `pfcomp.check_strategy`) and
  the money per lot (`money_mode`, `per_lot` remapped to the new quant ids, like `slippage_q`); never `compound` (the live compounder's state).
  Same name + same quants → already here; ≤ 100 portfolios; inserted with `analyse_pending`. Optimizations (`RUN_KINDS` = optimise) inserted
  done with `bt_runs.origin` = 'local' / 'server' and their own dates (same quant + `created_at` → already here). Never copied: live
  deployments, broker accounts, sessions, secrets, people. Both `_tx_run` and the loop load the script list first (commodity / stock quants).
- **The re-run loop** (`main._tx_tick`, a lens-api lifespan thread every 15 s, advisory lock 727303, the owner login `pool`): per person ≤
  `IMPORT_AT_ONCE` 2 open runs and leaves room in Lens's overall limit; inserts the backtests itself (`_start_run` clears `rerun_pending`);
  a portfolio whose quants are all done → `_pm_analyse_start` (the old `pm_analyse` body; clears `analyse_pending`; 429 → next turn; a failed
  quant run or any other error clears the flag — the person presses Analyse). `GET /api/import/status` → {waiting, running, portfolios};
  `CopyStatus` (`#tx-status`) polls it while anything waits (again after an import on the page: `kick`), quant rows say "Runs here soon"
  (`.q-wait`) instead of Run. A copied optimization: "Tested on the laptop / server · copied here" (`#opt-origin`).
- **Schema:** `lens_quants.rerun_pending`, `lens_portfolios.analyse_pending` (db.py), `bt_runs.origin` (runner.py) — ADD COLUMN IF NOT EXISTS.
- **Measured** (laptop, a one-off lens-api container = 256 MB): the owner's whole Lens (266 quants, 5 portfolios, 241 optimizations) →
  26.2 MB gz in 17 s, peak 154 MB; its dry import into the test account 255 new + 11 already there, 0 left out, 3 + 2 portfolios, 241
  optimizations, peak 206 MB, ~2 min (the strategy checks).
- Tests (scratchpad): `tx_api.py` (23 with `TICK_WAIT=1`: export counts, dry run leaves nothing, Copy portfolio, again = nothing new, an
  optimization's report identical + origin, refusals, the loop two at a time → every quant done → the portfolio analysis queued),
  `tx_pf.py` (the owner's 5 portfolios: all come across, compound strategies kept, no live state), `tx_ui.py` (browser, test account 286:
  buttons, Export = gzip, Copy portfolio text, paste → preview → Import → strip + Runs here soon → backtests start by themselves, a file with
  an optimization → `#opt-origin`, Nothing new, garbage refused, phone width). Laptop only; not on the server yet.

## 2026-12-23: Profit-funded's "use of the profit" on the Compare screen; Edit a copy = its exact plan
Owner: "in the main itself give the option … only use 70 or 80 %" (it was only inside Build your own); then "I only asked to bring the % of the
profit use … remove the conditions from the cards … the rules in the tab as before … click Edit on the default one → the manual one, and I want to
see its exact plan". (A first version also put each way's rule on its card and the rules above the chart — REMOVED on the owner's word; the rules
stay in the way's "How it works" tab.)
- **Profit-funded uses 100 / 90 / 80 / 70 % or your own** (`UsePick`, `#pm-use`, `[data-use]`, `#pm-use-n` 10 – 100) under the cards →
  `POST /api/portfolios/{pid}/compound/use {use}` → `lens_portfolios.settings.funded_use` and the compounding worked out again for the lots it is
  on (`pm_comp_lots`, seconds). Read by: `pfcomp.run(…, use=)` (the analysis's Profit-funded row, via `pf.compound_for` settings — lens-engine),
  Re-analyse for these lots, live auto-compound mode funded (`_pm_compound`: `{**FUNDED_STD, "use": …}`); `pfcomp.funded_use()` clamps (outside
  10 – 100 = 100). The row carries `use`; "How it works" → "How the size is worked out" explains capital + N % (`FundedHow`).
  `PmSettings.funded_use` (None = keep): a page save keeps the stored one; a Lens-to-Lens copy keeps it. Safe / Balanced / Aggressive unchanged.
- **Edit a copy** (`Grow.onEdit` → `load {key, use}` → `StrategyBuilder`): Build your own gets the default's exact rules (Profit-funded with this
  portfolio's %), scrolls to it, says so (`#pm-strat-from`) and tests it at once (`go_(false, s0)`) — its result = the Compare card (it joins
  the cards as "My Profit-funded"; nothing is saved until Save).
- Tests (scratchpad): `use_ui.py` (the % control: saved, re-worked ₹7.86 L → ₹8.69 L at 80 %, own 75 %, 5 % refused, reload; its card / panel
  checks are from the removed first version), `edit_ui.py` (11: no card rules / panel, rules in How it works, the % stays, Edit a copy → the
  80 % plan tested = the default ₹8.69 L, console). Live auto-compound with a funded_use: code only.

## 2026-12-23: live quant page — "Parent quant" and Backtest in the quant builder
Owner: "Change the name of Backtest quant to the parent quant … Backtest should open the complete quant builder with all the indicators, conditions,
legs — 100 % of the backtest builder … if I need I can add more conditions, else I directly hit the backtest button".
- `deploy.jsx`: `#dp-quant` reads **Parent quant** (opens Q<quant_id>, the quant it was deployed from). `#dp-backtest` and the Versions window's
  Backtest open `/quants/new?live=<id>[&v=<version>]` in a new tab (the live page stays).
- `app.jsx` route → `Builder fromLive={id, v}` (`builder.jsx`): loads the deployment (+ that version), the strategy as it is with To = the latest
  data (`fit`), name "L<id> v<n> · <name>"; works like Copy and edit (a new quant on Run backtest; no templates / agent); the live quant never
  changes. The old `POST /api/live/deployments/{did}/backtest` (run at once) is no longer called by the page; kept.
- Test (scratchpad): `lbt_ui.py` (L36 v2: Parent quant, Backtest → builder with every indicator, Run as it is → a new quant whose strategy = the
  live version's apart from dates and name, Versions → v1, live quant unchanged, console).

## 2026-12-24: the Lens access manager (RBAC like Hyperplane's) and Data login inside the Lens app
Owner: "the data login in the Lens app itself — keep it in both places, admin and Lens … Fyers and Dhan, with the data of the admin … only the admin
can see the data login in the side nav, others can't … the proper access manager for the Lens admin like Hyperplane's … I can provide those
accesses to others … Permission manager, access manager, roles to users — everything exactly"; why: "I can't sign in to Fyers on my phone — the
admin is only for the web". Choices: the access manager lives in Hyperplane ⚙ Admin → Lens admin; the lens/.env role is the STARTING role only.
- **Model** (`backend/app/access.py`, a port of Hyperplane's permissions.py + access_admin.py onto Lens's own DB): person → roles → permissions
  `<page>:<action>` + direct grants (reason, optional last day). Tables `lens_modules` (the 8 side-nav pages), `lens_permissions` (catalogue in
  code: dashboard / quants / commodity / pm / live / brokers / inbox `:view`, `inbox:system` (owner-level), `datalogin:view` (owner-level);
  commodity / pm / live require quants:view; inbox:system requires inbox:view), `lens_roles`, `lens_role_permissions`, `lens_user_roles`,
  `lens_user_permissions`, view `lens_effective_permissions` (the one answer). All in db.CLOSED (lens_web can't read them). `sync_catalogue`
  every start (labels etc. the admin edited kept; gone keys → retired). `seed` once (lens_meta `access_v1`): **Admin** (everything, built-in),
  **Trader** (all but Data login + system notices), **Member** (default: dashboard, quants, commodity, pm, inbox). `starting_roles`: a person
  with no role gets the role named like their lens/.env role (else the default) — at start and after every people sync (`users.sync`); later
  .env role changes do nothing. `refresh_flags`: `lens_users.live_on` = holds live:view (users.sync no longer sets it).
- **Enforced by the server**: `main.current()` loads the person's effective permissions (`u["perms"]`) and refuses (403 "Your access does not
  include this page") any path in `access.PATH_PERMS` they don't hold (/api/dash, quants / bt / opt / folders / tpl / agent / second / export /
  import, portfolios, live, brokers, inbox, datalogin). `u["live_on"]` = live:view. A commodity quant also needs commodity:view (quant_new).
  System notices (Inbox `ADMIN_CATS`, `inbox.admins` / `is_admin`, `live/notify.py`) go to holders of inbox:system (was role admin).
  `/api/me` adds `perms` + `apps` (the pages, with the admin's names).
- **Admin API** `/internal/admin/acc/*` (hp_admin key) — the same routes and answers as Hyperplane's `/api/admin/access|roles|modules…` (people
  sent under Hyperplane's field names `customer`, `customer_ids`, `customers` so the screens read them; status approved / off). Previews
  (dry_run in a savepoint, rolled back), owner-level needs confirm_owner_level (409 otherwise), never on the default role, a person keeps ≥ 1
  role, a grant needs a reason, every change into lens_admin_log (`by` = the Hyperplane admin). Hyperplane: `/api/admin/lens/acc/{path}`
  (GET/POST/PUT/PATCH/DELETE + query, admin_user) → Lens.
- **Screens**: Hyperplane `frontend/src/lens.jsx` tab **Access manager** (`#ln-tab-access`) = Hyperplane's own `AccessTab` with `api` rewritten to
  /api/admin/lens/acc/… and `words={LENS_WORDS}` (access/shared.jsx `AxWords` context: person / people / page; Hyperplane's own keeps
  HP_WORDS); Lens page icons in `APP_SVG`. People tab shows the roles + "starting role".
- **Data login in Lens** (`frontend/src/datalogin.jsx`, side nav `/datalogin` `#nav-datalogin`, shown only with datalogin:view): tabs Fyers /
  Dhan (`#dl-tabs`), tiles, Fyers Connection (Connect — the tab opened at the click so a phone does not block it —, Finish connecting with
  **Paste from clipboard** `#dl-fy-paste`, Check connection, Disconnect), Daily sign-in (mode, PIN, 15-day sign-in), Fyers app (ID, secret,
  redirect, plan); Dhan Connection (Check with Dhan), account (client ID, token, key / secret), Daily sign-in. Phone first (cards stack ≤ 1000 px,
  2 tiles ≤ 640 px). API `GET /api/datalogin` ({fyers: a slim view, dhan: `_dhan_view`}), `POST /api/datalogin/fyers/{settings|check|connect|
  code|disconnect}`, `/api/datalogin/dhan/{settings|check|remove}` — they call the admin routes' own functions with who = "<name> (Lens)";
  the same fyers_settings / dhan_settings rows: signing in at either place connects both. Secrets never leave the server.
- The side nav shows only the pages held (`NAV_KEY`, names from /api/me apps); the Inbox bell only with inbox:view.
- Test (scratchpad) `lacc_ui.py` (36: through Hyperplane admin-only, Lens /internal not public, pages / roles / permissions, Member default, preview
  changes nothing, owner-level refused on the default role; Lens as 286: no Data login (menu, page, 403) → direct grant (409 without the
  confirmation) → menu + Fyers + Dhan cards with the admin's state, an empty save harmless, phone width → removed → gone; Member → no Live /
  Brokers (menu + 403), live_on off, Quants work, ≥ 1 role, Trader back; Hyperplane screens in person words, drawer; console). The older
  `signin_test.py` step "a changed role in lens/.env changes Live" no longer holds by design (starting role only).
- **On the server**: at the first start everyone gets the role of their lens/.env line (admin → Admin …), so nothing changes for anyone until
  the admin edits it. Update lens-api, lens-worker, lens-engine, lens-web and Hyperplane api + web.

## 2026-12-24: the manual optimizer offers what a leg does not have yet
Owner: "in the manual optimization bring all the legs for the permutation and combination — not only the main leg … even if there is no value,
bring it in the manual optimization to find the best combination". Every leg's existing numbers were already listed (every case's legs and the
legs adjustments open); what was missing were the numbers a leg does not have — so legs without a stop loss / target looked absent.
- **Setup** (`optimise.jsx knobsOf`): for every case leg (a straddle / strangle pair as one row, `also`) and every leg an adjustment opens: stop loss
  (%), take profit (%), trailing X / Y (%) when the leg has none; per case the trade's stop loss / take profit (₹); the day's (₹). Rows `miss: true`,
  value "not set" (`.sw-now`), unticked "not added"; first range `MISS0` (stop loss 10 – 30 step 5, take profit 20 – 100 step 20, X 10 – 40 step 10,
  Y 5 – 20 step 5, trade ₹500 – 3,000, day ₹1,000 – 5,000). The request sends `create: true` (KnobIn.create). Re-entries are not offered when missing
  (they need a mode and a trigger).
- **Engine** (`optimise.add_missing`, called in `main.quant_optimise` after split_scope): a missing setting is created in a COPY of the quant —
  leg / adjustment-leg stop loss / take profit `{unit: pct, value: first}`, trailing `{x: the largest X, y: the smallest Y}` (the one not chosen =
  half / twice the other; Y above every X refused), trade targets `{unit: rs}`, `options.daily.sl|tp`; the copy is checked with normalize (e.g. a
  trailing stop needs the leg's stop loss: "tick that too"). Every combination then has it; `job["base"]` = the copy, `job["cur_base"]` = the quant
  as it is — `optimise.run` works out "the current" (the comparison, the Now column, Only better than now) from cur_base. Knobs carry
  `orig: None, created: True`; the changes table says "not set → value · added". Nothing added = the quant itself (no cur_base).
- Tests (scratchpad): `miss_unit.py` (15: copy only, values, trailing defaults / refusals, ₹ targets, a pair, plain knobs untouched),
  `miss_ui.py` (setup rows on Q732 of the test account, 20 → 100 step 20, the job's base / cur_base / created knob).

## 2026-12-24: Premium Finder — the most liquid premium (a 5th engine beside the genetic optimization / mutation / adjustment research / manual)
Owner: "the most liquid premium finder … I give some nearest premium but I don't know if it was a liquid or an illiquid premium … I don't want
ATM / ITM / OTM … one more engine that goes through all the premiums … the best, most liquid premium for the recent regime … a proper depth advanced
engine". Choices: the FINDER only (it recommends the premium value; the quant keeps the ordinary "premium nearest ₹X" rule, as in Quantman /
Qubit); judged on the whole quant period AND the latest 6 months.
- **Engine** `engine/premfind.py` (bt_runs kind optimise, method `premfind`; `runner.premfind_job`; `main._premfind_start`, OptIn.premfind
  {leg: [case, leg], from, to, step}, ≤ `MAX_VALUES` 40): `option_legs` (option legs; a straddle / strangle pair together; a leg on an
  indicator's contract left out), `with_premium` (that leg → premium nearest ₹X — a premium leg keeps its own nearest / below / above; an ATM /
  ITM / OTM leg tried on "premium nearest"). Each premium = an ordinary backtest (sim.Run, full records — every trade, illiquid ones included),
  plus "your quant as it is". `Liq` reads each trade leg's contract from the chain (o h l c volume OI, `(S, 2, 375, 6)`): filled in the entry /
  exit minute (volume > 0), alive while held (share of minutes with a trade), depth (nan-safe median volume ± 5 minutes ÷ quantity), OI ÷
  quantity at entry, and the cost of thin trading per fill = qty × price × max(½ × minute (high − low) / close, 0.25 %) × √(qty ÷ volume) within
  ½ … 3, × 3 with no trade (an estimate; the backtest's own slippage stays in the profit). `judge`: score 0 – 100 = 35 % filled (both) + 25 %
  alive + 25 % depth (log scale, full at 100 × qty) + 15 % OI (full at 50 × qty); grades Very liquid ≥ 80 · Liquid ≥ 65 · Thin ≥ 45 · Illiquid;
  profit, profit after liquidity, worst fall after, win % after, illiquid trades, median premium paid. Whole period and since end − 183 days.
  Recommendation: recent ≥ 65 and whole ≥ 55, ≥ 10 recent trades, whole profit after liquidity > 0 → the most recent profit after liquidity
  (a note when it is the first / last premium tried: "try a wider range"); none → the most liquid, said so. Report `result.premfind` {leg,
  leg_at, now, values, rows [{premium, whole, recent}], current, recommended, why, since}.
- **Page** `frontend/src/premfind.jsx`: How to optimize → **Premium Finder: the most liquid premium** (`#opt-type [data-v=pf]`) → its own form
  `PremSetup` (`#pf-setup`: leg `#pf-leg`, ₹ from / to / step around today's premium (0.4× … 2×), `#pf-n`, slippage, `#pf-start`); the report
  `PremReport` (`Report` dispatches on result.premfind): tiles recommended / now / filled in the minute / profit after liquidity, `#pf-why`,
  a liquidity-score-by-premium chart (latest 6 months · whole period, the recommended line, ▼ now), the table `#pf-t` (Latest 6 months / Whole
  period switch `#pf-per`, every column sortable, the "now" row, Use per row) and **Use ₹X as a new quant** (`#pf-use-rec`: the quant with that
  premium, backtested in a new tab). The optimizations list names the run "Premium Finder".
- Measured: test Q732 (NIFTY weekly CE) 4 backtests in 1.8 s — every premium ₹100 – 300 very liquid; the owner's Q811 (BANKNIFTY monthly CE,
  read-only, nothing saved) 8 backtests in 4 s — whole-period fill 88 – 96 %, ₹200 the thinnest (92.9), ₹700 the most liquid (98.2) and the
  most profit after liquidity, flagged as the top of the range.
- Tests (scratchpad): `premfind_unit.py` (9, real blocks: rows, the quant untouched, a premium's trades = an ordinary backtest, median paid near
  ₹X, one trade's facts recomputed from the chain, scores / grades, the 6-month part, a recommendation), `premfind_bn.py` (read-only owner
  quant), `premfind_ui.py` (browser: the kind, the form, run, report, switch, sort, Use → a new quant with premium nearest ₹X, phone, console).

## 2026-12-24: an adjustment reading a leg's profit / loss / price is "touched" inside the minute (Qubit / Quantman parity)
Owner: "there is a huge difference in the strategy output — who is wrong" (Q795 vs Qubit "BN PE 3N LE Live Copy 1 Copy Exit Level Relative Strength
Index Is Ab": Lens ₹5,09,001 / 152 trades vs Qubit ₹4,54,371 / 153), then "as like Qubit, bring the lowest point … proceed".
- **The finding** (read-only, scratchpad `q795_cmp.py`, `q795_days.py`, `q795_diag.py`, `q795_opt.py`, `q795_opt2.py`, `q795_split.py`): entries
  identical (132 of 137 common days: strike, minute, price); the indicators of the "Quick exit" adjustment true in Lens too; the gap = WHEN a leg's
  profit is read. Qubit checks "leg 1 profit % ≤ −1.3" against the minute's LOW and exits at that low (2023-12-20 13:30 low 470.55 = its exit
  13:30:29 at 470.55; 2021-12-17 09:24 low 478.00; 2024-01-08 14:27 low 450.85), and "profit % ≥ 30" against the minute's HIGH (2023-01-25: the
  09:33 high 635.25 ≥ 632 → the second add at 09:34:14; Lens waited for a close, 09:35 → 09:36), with the indicators of the last closed minute.
  Lens read the leg at the minute's close. 12 days, ₹47,384 of the ₹54,630 gap.
- **The rule** (`sim.touches` / `Run.cond_touch`, kern.rs Cond kind 3 `cond_touch` / `touch_side` / `touch_live`, core VERSION 32): an
  adjustment whose term compares a leg's profit / loss % · ₹ · points or LTP directly (a side that is just that leg number, under > < ≥ ≤) is,
  while that leg is OPEN, worked out inside each minute: that side at the minute's low and high, counting at whichever meets the comparison;
  every other number (indicators, the time of day) the last closed minute's (i − 1). If it fires, a leg it closes and read this way closes in
  that minute at the price it was met at; other closes and the legs it opens as before (the next minute; no clock fill). A closed leg's
  number is its exit's — read at the close as before (BN 3N's "the PE closed under 20 % profit": its CE entries stay 74 of 76 to the minute).
  Exit when, transaction / daily targets and adjustments that read no leg price are unchanged. In Lens Live the same check runs as the minute
  ends; its order goes out then, at the market.
- **Result**: Q795 ₹4,63,698 (152 trades) vs Qubit ₹4,54,371 — the quick exits match to the minute and the rupee, the reverse CE follows
  (2024-01-08 identical). Left: Qubit closes the added ATM PE ~15 s after opening it on 9 days (₹4,749 — Lens's three values for that exit are
  clearly false on 13 Dec 2021: CPR width 0.207 % vs < 0.018, gap 0.77 vs > 0.8, yesterday's range 0.89 % vs > 1.7 — Qubit's own values needed),
  small differences on the rest (₹8,426). The stored run of Q795 (2053) keeps the old number — Copy and edit shows the new one.
- **Gates** (scratchpad `gates76.sh`, `qm_ba.sh`): engine_unit 73 · adj_unit 13 (check 6 now "the minute's high", `adj_unit.r75.py` = before) ·
  qm_rules_unit 16 · pair49 14 · core_cmp 30 of 30 (Rust = Python on 15 feature quants + the lean run); the four Quantman comparisons (copy-1,
  copy-2, copy-38, BN 3N) identical before / after; Q795 Rust = Python trade for trade (`q795_new.py`). core_cmp's indicator section stops on a
  stale indicator kind (not this change).
- **Premium Finder fix** (O2885 on CRUDEOIL Q1708, "Token NaN is invalid"): an MCX minute without volume is "no trade" (nan-safe), and the report
  is cleaned of NaN / ∞ before it is stored (`premfind._clean`). Q1708 read-only: clean JSON, crude options "Thin" (fill 62 – 100 %).
- **Where each premium sits** (2026-12-24, owner: "where each premium sits — ITM 1 or OTM 2"): `premfind.Liq.where` — steps from the ATM =
  the index level at the signal minute (em − 1) rounded to the strike step (`optind.STEP`, the engine's own ATM), negative = in the money (a CE
  below / a PE above the ATM), per trade leg; `judge` → `where` {typical (median), lo / hi (10th / 90th percentile), share per place}. Page:
  column "Where it sits" (`.pf-where-c`, the shares on hover), "usually …" in the recommended (`#pf-rec-where`) and now tiles, and "Show where
  each premium sits" (`#pf-where-btn` → `#pf-where`: premiums × places, the share of trades, shaded). Checked by hand (scratchpad
  `pf_where.py`): Q811 index 50,045.50 → ATM 50,000 → 51,000 CE = OTM 10; Q732 24,912.50 → 24,900 → 24,750 CE = ITM 3. Q811's ₹310 usually
  OTM 8 (whole), OTM 11 (latest 6 months); Q732's ₹160 ITM 1. `premfind_ui.py` (+3 checks) passes.
- **Round 2: fill speed, follows the index, stop-loss behaviour, the premium that works now** (2026-12-24, owner: "on BANKNIFTY / NIFTY every
  strike is liquid — which fills fastest … which premium moves along with the index … sometimes the index moves a lot and the premium doesn't …
  the stop loss hits before the index moves … 250 worked for 3 years but not now … proper graphs"). All from the contract's own minutes while
  each trade was held (`Liq.leg`), Lens has minute bars, not ticks — estimates for comparing premiums:
  - **Fill speed** `secs` = 60 × your quantity ÷ the entry minute's volume (cap `SECS_CAP` 600 s; no volume = none) → `speed` {secs median,
    fast % (≤ `FAST_SECS` 5 s), none %}.
  - **Follows the index** (`track`, pooled over every held minute of the entry day): x = the index's minute change signed for the leg (CE +,
    PE −), y = the option's change (a missing minute takes the last price) → correlation %, `per100` = slope × 100 (₹ per 100 index points),
    `with` / `against` = the slope on minutes the index moved for / against the leg, `late` % = the share of the reaction that came a minute
    after (lag term over the total), `stuck` % = minutes the index moved ≥ `STUCK_MOVE` 0.04 % but the premium did not change.
  - **Stop loss** (`stop`): SL % and trailing-SL % of trades; **early** = a stop whose index move against the leg (signal minute → exit) was
    under `EARLY_SHARE` ½ of what that loss needs at the premium's usual slope (loss ÷ per-point slope) — the premium ran ahead of the index.
  - **The premium that works now**: `judge(items, since, until)` per window — `recent` (6 months), `m3`, `m1`, every month (`MONTH_MIN` 2 trades,
    windows `WIN_MIN` 3) → `timeline` [{m, best, rows {premium: [profit after liquidity, score, trades]}}] (keys written as the page writes
    numbers, `_key`: 100.0 → "100") and `trend` {m1, m3, m6, since1, since3}.
  - Page (`premfind.jsx`): chart tabs `#pf-ctabs` Liquidity · Fill speed · Follows the index · Stop loss · Trend over time; `LineChart` (one
    axis, round tick steps, the key under the chart — `Legend`), `Timeline` (the best premium of each month, the last three in green, and a
    "3-month best" line = the liquid premium with the most profit after liquidity over that month and the two before); `#pf-trend` tiles (the
    best premium of the latest 1 / 3 / 6 months); table columns Fill ~ s, Follows %, ₹ / 100 pts (with / against on hover), Stuck %, SL hit %,
    Early SL % (sortable). Found on the laptop: Q732 (NIFTY CE) ₹300 – 400 follow the index best (~89 %, ~₹85 per 100 points) with the fewest
    stops and almost no early ones; ₹100: SL 33 %, early 43 %; deep ITM ₹600 fills in ~3 s but sits stuck 10.5 % of the minutes; Q811's cheaper
    premiums track worse. Tests: `premfind_ui.py` (23 checks), `pf_r2.py` (the numbers on Q732 / Q811), `pf_shots.py` (screenshots).
  - **Easier to read** (same day, owner: "I can't even understand how to read the data … bring the mouse pointer hover … don't clutter it"): every
    chart is drawn at the page's real width (`useWidth`, ResizeObserver; was a scaled 760-wide picture whose axis labels ran into the bars) by
    one `HoverChart`: a pointer or a finger over a premium's column lights it and shows a card with that premium's numbers in words and counts
    ("Stop loss hit 2 of 28 · 7.1 %", "Early stops 0 of 2", "For 100 index points ₹85 · going your way ₹88 · against you ₹83", "Time to
    fill under 1 s"); the card flips to the left near the right edge. Above each chart a short stats line (`Stats`, `ext`): the best and the
    worst premium of that tab (Most / Least liquid · Fastest / Slowest fill · Follows the index best / Most stuck minutes · Fewest / Most stop
    losses · Most early stops or "none") — one or two premiums by name, more as "N premiums, ₹a to ₹b". The long notes moved behind (i). Test
    `pf_hover.py` (every tab: full width, the card on hover and gone on leaving, the stats line; WW=430 for a phone).
- **Round 3: CE / PE apart, the deep search, one best premium** (2026-12-24, owner: "the split for the PE and CE … CE and PE work slightly
  differently, ask CE or PE before the run … the deep search across all the data … at the end I need the best premium"):
  - **Side first** (`PremSetup`): "Which side? CE · PE" (only the sides the quant has; one side → chosen), then the leg when that side has
    more than one. Runs are always `split`: `option_legs(s, split=True)` lists every option leg on its own, so a straddle / strangle's CE and
    PE are searched apart (the other leg keeps its strike); "Use ₹X" on a split pair removes the `pair` link (`withPremium(…, kind, split)`)
    so the builder does not copy one leg's premium to the other.
  - **Deep search** (`PremIn.deep`, default on in the form): the API (`_premfind_start`) works out a set per expiry in `premfind.EXPIRIES`
    (this week, next week, this month, next month) — the searched leg moved to that expiry, `date_window` = all its stored days after the
    warm-up (a pair's other script narrows it too), kept when ≥ `MIN_SET_DAYS` 120 trading days. `runner.premfind_job` loads one Market per
    set's dates (reused when equal, the chains let go between) → `premfind.run_set` per set (rows, recommendation, timeline, **years** —
    the best premium of each year, `YEAR_MIN` 5 trades — and `trend.whole` = the best over all its history).
  - **The final pick** (`premfind.run`): each expiry's own recommendation (liquid now ≥ 65 and over its whole history ≥ 55, earning after
    liquidity over the whole history), then the one earning the most after liquidity in the latest 6 months; ties → the quant's own expiry;
    an expiry whose data stopped > `STALE_DAYS` 31 before the others (BANKNIFTY's weeklies, ended Nov 2024) is shown "data ended" and never
    picked. Report: the best set's fields at the top level (older pages work) + `sets`, `best_set`, `best` {premium, kind, label, now, whole,
    profits, score}, `split`, `cp`, `own_kind`.
  - **Page**: `#pf-best` (the best CE / PE premium, its expiry, best now, best over all of history, its profit after liquidity, Use it) →
    `#pf-sets` (one row per expiry: stored months, best now, best over its history, its pick, profit 6 months / all; click = that expiry's
    numbers below) → the tiles … → `#pf-years` (best premium by year + all years). Found on the laptop: Q732 (NIFTY CE, Nov 2019 – Dec 2026,
    9 premiums × 3 expiries in 16 s): by year ₹100 (2020 – 22) → ₹150 → ₹200 → ₹250 → ₹300 (2026); best over all history ₹150, best now
    and the pick ₹300 on this week's expiry. Q731 (BANKNIFTY PE, a NIFTY pair: from Jan 2024): ₹550 on its own monthly expiry, best over the
    history ₹650. Tests: `pf_deep.py` (API: one set per stored expiry, the pick = the rule, never an ended expiry, years add up to all;
    Q / LEG / RG / DEEP), `premfind_ui.py` (30 checks).
- **Round 4: the real best premium, not the dearest** (2026-12-24, owner on O2923 — Q737 BANKNIFTY CE: "it shows ₹650 / ₹700 … now it always
  leverages the higher premium … go through all the expiries and all the ±40 / ±20 strikes … fills lots of lots in very little time, tracks the
  index — spot and futures, both — and does not hunt the stop loss … where the liquidity lies … use the math … the Rust engine completely … keep
  the UI very simple"):
  - **Why it picked ₹640 – 700:** the pick was the most profit after liquidity — a dearer premium makes more ₹ a point (BANKNIFTY: 6 months'
    profit ₹7,342 at ₹100 → ₹40,048 at ₹640), and the liquidity score was 95 – 100 for every BANKNIFTY premium, so it never separated them.
  - **Rust** (`core/src/prem.rs`, core VERSION 33): `lc_prem_scan` — one day · one expiry · one side, every stored strike, every minute →
    sums per group (the candidate premiums ± half a step, then the strike places ATM ± `OFF_MAX` 40): minutes, minutes with a trade, lots,
    OI, a log histogram of lots a minute (bin = ⌊4·log2(1 + lots)⌋), tracking sums against the index AND the futures (n, Σx, Σy, Σxx, Σyy, Σxy,
    up / down split, a minute's lag, big / stuck moves), Σ premium, Σ place. A minute counts with the price and place held into it (the
    minute before); no trade → the price stays. `lc_prem_leg` — a trade leg's held minutes → the same tracking sums (spot + futures); it replaced
    the per-trade numpy working (`Liq.leg`; the numpy path stays the backup without the core). x is signed by the option's own direction
    (CE: index up); a sold leg reads up / down swapped (`track_of(T, sell)`). Gate `pf4_unit.py` (real chains): scan and leg sums = a plain
    step-by-step working.
  - **Engine** (`premfind.scan`, `choose`, `checks`): per expiry the market scan over all its dates (whole + latest 6 months) →
    `row.market`; four marks, 25 % each, on FIXED scales (a first try ranked the premiums against each other — the tiny BANKNIFTY differences
    then decided and ₹600 won again): **fills** = log(1 + lots a minute) ÷ log(1 + `FILL_HEAD` 20 × the quant's lots) × minutes with a
    trade · **tracks** = mean of the index and futures correlation × (1 − stuck share), 50 % → 90 % · **stop hunting** = 0.6 × falls ÷ rises
    speed (0.9× full … 1.3× none) + 0.4 × early stops (60 % = none) · **earns** = against the best premium tried: ₹ after liquidity per ₹100 of
    premium (`rop`, latest 6 months and whole) and profit ÷ worst fall (`pdd`) — never ₹ alone. Gates (tier 1): whole and 6-month profit after
    liquidity > 0, ≥ 10 trades lately, the quant's lots fill within a minute (median pace) with ≥ 50 % minutes traded; tier 2 drops the 6-month
    profit and the fill; tier 3 = the best of the rest. `best_whole` = the same on the whole period ("best over all of history"). Between
    expiries the same marks on their picks (ties → the quant's own). Month / year / 1-3-month bests = the most earned per ₹100 (`best_of`).
  - **O2923's setup again** (laptop, one-off container, 53 s for 31 premiums × 3 expiries incl. the scans): this month's expiry → **₹320**
    (fills in ~2 s · moves with index 76.5 % · futures 69.5 % · falls 1.03× · ₹5.98 per ₹100 lately, ₹8.90 all), best over all history ₹420;
    was ₹600 – 700. Liquidity peaks at the ATM (~234 lots a minute), ITM beyond 8 strikes ~0.
  - **Page** (report `v: 4`): `#pf-best` with the four ✓ / ✗ lines (`#pf-checks`) + best over all of history + the marks; `#pf-sets` (pick,
    checks met, lots a minute, moves with index, ₹ per ₹100); **How the premiums compare** `#pf-cmp` (score bar, lots a minute, your order fills
    in, index · futures, falls ÷ rises, ₹ per ₹100 6 m / all, profit, Use); **Where the liquidity lies** `#pf-liq` (bars of lots a minute by
    premium — the best green — or by strike place ITM / ATM / OTM, `#pf-liq-by`; hover = lots, a slow minute, minutes traded, tracking, OI);
    everything earlier (tiles, 5 chart tabs, the full table, years, where it sits) under the closed `#pf-more` "More detail". Older reports show
    as before. Tests: `pf4_unit.py`, `pf4_run.py` (JOB=…, read-only), `pf_deep.py`, `premfind_ui.py` (+ round 4 checks).

## 2026-12-25: the Premium Finder app — the best premium of every script with options (its own app, side menu "Premium Finder")
Owner: "move the premium finder into its own app instead of per quant … a dashboard with every script that has options — index, stock,
commodity — with filter buttons … the table shows the best premium directly: weekly CE / PE, monthly CE / PE; a script with only monthly shows
monthly alone … a Premium Finder button at the top: script, CE or PE, from / to with steps, allow more than 40 … graphs: filling the lots,
deviation from the spot, liquidity upward and downward … a professional UI like Hyperplane … the same Rust engine". The per-quant finder in the
Optimizer stays for now (whether to remove it: asked).
- **Engine** `engine/pfmarket.py` (the market itself, no quant): `windows(mk)` — weekly = days whose nearest expiry is not a monthly one,
  monthly = days with a monthly expiry, each ≥ `MIN_DAYS` 60 (BANKNIFTY weekly = Apr – Nov 2024 → "ended"; commodities monthly only);
  `auto_range` — the at-the-money premium (median of the last 15 days, the price line at minute 45 or the nearest stored minute — a commodity's
  line from its futures can be empty) → from ~0.1× to 1.3× in ~30 round steps; `scan_both` — one pass, each chain read once, `core.prem_scan`
  (Rust, round 4) per side; per premium the latest 6 months and the whole history (`_group`, now with `with` / `against` ₹ per 100 points).
  `choose`: tiers as round 4 (tier 1 = your lots fill within a minute, ≥ 50 % minutes traded, moves with the index ≥ 50 %); marks on fixed
  scales — **fills** (log lots a minute ÷ log(1 + 20 × lots) × minutes traded), **tracks** (index + futures correlation × (1 − stuck),
  50 → 90 %), **stop loss** (falls ÷ rises, 0.9× full … 1.3× none), **value** (₹ moved per 100 points per ₹100 of premium, against the best
  tried); the score = the GEOMETRIC mean of the four (each ≥ 0.05) — a plain average let "value" (highest on the cheapest premium) win where
  tracking was weak: BANKNIFTY monthly CE all history ₹100 → ₹700, now beside ₹600 lately. `checks` = the four ✓ / ✗ lines; `analyse(mk, idx,
  lot, kinds, cps, rng, ref_lots, side)` → a report per (weekly / monthly × CE / PE) or {none, why}; `summary_of` → the dashboard cell.
  Range: up to `MAX_VALUES` 200 premiums. Laptop timing: NIFTY 29 s, BANKNIFTY 14 s, SENSEX 10 s, a commodity ~13 – 18 s (all stored days).
- **MCX volume is in lots**: Fyers' MCX option volume is lots already (Crude oil's at-the-money call on 10 Dec 2026: 133 a minute, 1.8 lakh a
  day — in barrels that would be 1,835 lots a day), so a commodity's scan uses lot = 1 (`runner.pfmkt_job`, `mk.N != 375`). Gold's options
  move with the futures only ~30 % → tier 3 (the cheapest premium, said so).
- **Jobs** (`runner.pfmkt_job`, bt_runs kind `pfmkt`): mode `all` = every script with options (or the stale ones) → table `pf_best` (idx,
  kname, cp, summary, report, built_at = the data build read, run_id; shared — market data, the web login reads it through the owner pool);
  one script's error is logged and the others go on (`result.errors`). Mode `one` = a person's search {script, cp CE / PE / both, kinds,
  from / to / step or automatic, lots, side} → `result.pfmkt` (the reports).
- **API** (`main.py`, all under `/api/pf`, permission `premium:view`): `GET /api/pf/list` (scripts with options from the blocks summaries —
  group index / stock / commodity, weekly / monthly, the cells, stale = a cell read an older build; queues ONE shared refresh when stale and
  none is waiting — not within an hour of a failed one), `POST /api/pf/refresh`, `GET /api/pf/best/{idx}/{kname}/{cp}`, `POST /api/pf/run`
  (422: unknown script, to ≤ from, a missing step, > 200 premiums, wrong side / expiry; 429 at 2 open searches), `GET /api/pf/runs`,
  `GET /api/pf/runs/{id}` and `POST …/delete` (own rows only).
- **Access** (`access.py`): module `premium` "Premium Finder", permission `premium:view`, PATH_PERMS `("/api/pf", …)` (a trailing "/" never
  matched — `need_for` adds its own), Member seed; once-flag `premium_v1` gives it to every role with quants:view.
- **Page** `frontend/src/pfapp.jsx` (route `/premium`, `#nav-premium`): Hyperplane's format — slim band (eyebrow · title · sub · Refresh ·
  **Premium Finder**), four tiles (scripts with options, best premiums worked out, pass all four checks, updated), the refresh job's bar,
  filters All / Indices / Stocks / Commodities with counts + search, the table (script + group chip; Weekly CE · Weekly PE · Monthly CE ·
  Monthly PE: the best ₹, four check dots, "ended <month>"; "—" where the script has no such expiry; hover = best now vs all history; click →
  the report). **Your searches** (own runs: Open, delete). **Form** `#pfa-form`: script (grouped), CE / PE / both, weekly / monthly (only
  what the script has), Automatic or From / To / Step (live count, ≤ 200), lots, buy / sell → `#pfa-run` (progress, then the report; CE and PE
  as tabs). **Report** `PfReport`: best card (best now, all history, ended, the four checks, the score + four mark bars), Latest 6 months /
  All history, four hover graphs (helpers exported from premfind.jsx): **How fast your N lots fill** (seconds, log scale, the minute dashed) ·
  **Moves with the index** (index + futures lines) · **Up vs down for 100 index points** (₹ gained green / lost red; falls ÷ rises in the
  hover) · **Where the liquidity lies** (lots a minute by strike ITM / ATM / OTM or by premium), then every premium side by side (best
  highlighted, scrolls at 320 px). Colours: --c1 / --c2 lines (dataviz validator: blue / purple failed, blue / orange passes), --long / --short
  bars. CSS `.pfa-*` in app.css.js.
- Rust: `prem.rs` band lookup is constant-time for evenly spaced premiums (j0 = ⌊(price − (first − half)) ÷ 2·half⌋, checks j0 − 1 … j0 + 1).
- Tests (scratchpad): `pfm_try.py` (NIFTY,BANKNIFTY,… — every report's pick, range, timing), `pfm_rows.py` (each premium's marks),
  `mcx_vol.py` (raw volumes), `pfapp_ui.py` (the app end to end as the test account: menu, refresh job, cells, report, refusals, a 61-premium
  search, phone, dark, console).

## 2026-12-25 (later): the most liquid premium is the best — no profit; stopped expiries; table padding; full-page reports
Owner: "the table indentation is wrong · the pop-up is not taking the whole page · it always chooses the highest profit premium … which has
the more liquid is the best, not the profit … remove the profit from the calculation · BN doesn't have the weekly — how does it show a best
premium?"
- **The rule, both finders** (the app `pfmarket.choose` and the Optimizer's per-quant `premfind.choose`): the best premium = the most liquid
  one among those that pass "Tracks the index" (app: corr ≥ `OK_TRACK` 70 %; per-quant: index and futures ≥ TRACK_OK) and "Does not hunt the
  stop loss" (app: falls ≤ OK_RATIO 1.1× as fast as it rises; per-quant: + early stops ≤ EARLY_OK) — both checks first, else one, else any
  (`gates`). Liquidity = lots in an average minute = the median minute's lots × the share of minutes with a trade, STRAIGHT (a log scale made
  1,386 and 1,704 lots a minute look alike and tracking decided); ties (thin GOLD / SILVER: 0 lots in the median minute) → the share of
  minutes with a trade, then the lower premium. The score shown = liquidity against the most liquid premium tried (100 = the most liquid).
  Removed: the app's "move" (₹ per ₹100 of premium) mark and its check "Moves well for its price"; the per-quant "earn" mark (rop / pdd), its
  profit gates (`profit_after > 0`), "Earns well", and `best_of`'s ranking by rop (now the liquidity score, ≥ the trades needed). 3 checks;
  the page's dots / KPI "Pass every check" / PARTS (Liquidity · Tracks index · Stop loss) follow `summary.n`. `_hist_q` reads between the
  histogram bin's edges (no more 48.4-lot ties).
- **Stopped expiries**: a kind whose stored window ended > STALE_DAYS before the newest day gets no best premium — `analyse` →
  `{none, stopped: <last day>, why: "BANKNIFTY has no weekly options now — they stopped in Nov 2024"}`; the dashboard cell "No weekly now ·
  stopped Nov 2024", the script "monthly only", the form offers monthly only, the KPI "with weekly and monthly" leaves it out (`live()`).
- **Page**: `.pfa-t` fixed layout (`colgroup`: script 23 %, data-up-to 13 %), padding 10 × 18 px, the date column right-aligned; the report
  and a search's run open full page (`Modal full` → `.modal.pfa-full` 100vw × 100vh, body scroll locked); the big "/100" number removed (the
  best is always 100); the side-by-side column "Liquidity".
- Picks now (laptop, 25 Dec): NIFTY weekly ₹100 CE / ₹100 PE (6,594 / 6,714 lots a minute), monthly ₹260 / ₹240; BANKNIFTY monthly ₹600 / ₹600,
  weekly none; SENSEX weekly ₹325 / ₹320, monthly ₹300 / ₹320; CRUDEOIL ₹300 / ₹300, CRUDEOILM ₹300 / ₹300; GOLD / SILVER big contracts
  trade too thinly to judge (1 of 3 checks).
- Tests: `pfapp_ui.py` (45 pass; the only console entries are the test's own 422 refusals), `pf_deep.py` (per-quant: each expiry's pick =
  the most liquid that passes the checks, 3 checks, no earn), `pfm_try.py` (prints each kind's top-liquidity premiums beside the pick).

## 2026-12-25 (later): the per-quant Premium Finder removed from the Optimizer
Owner: "remove the per-quant Premium Finder from the Optimizer" (the Premium Finder app does the job). `optimise.jsx`: "How to optimize" has no
Premium Finder choice (Genetic optimization · Genetic mutation · Adjustment research · I choose the numbers); `PremSetup` no longer used; an Edit
of an older finder run opens the normal setup and older finder runs have no "Edit and run again". `main.py`: `method: "premfind"` → 422 "The
Premium Finder has its own app now — open Premium Finder in the side menu" (`_premfind_start` kept, unused). Older finder runs still open their
report (`PremReport`); `engine/premfind.py` stays (pfmarket / runner use its helpers; a queued run still finishes). Test: scratchpad
`pf_removed_ui.py` (6: refusal, no choice, old run opens, no Edit, console).

## 2026-12-25 (later): the best point — the cheapest premium that fills about as fast as the fastest
Owner (screenshot of search P3010, BANKNIFTY monthly CE ₹750 picked): "don't include the premium which gives more gain … I need the best premium
which fills fast … how many seconds to fill … 300 to 500 is better for BN … some best point to identify the premium". Profit was already out;
₹750 won by liquidity alone (100 lots: ₹525 2 min 3 s … ₹600 1 min 58 s … ₹750 2 min 0 s — every premium from ₹525 up fills in ~2 minutes,
the last few seconds are noise). `pfmarket.choose` now: among the premiums passing the most of the two checks (tracks the index, no stop
hunting — `gates`), the fastest fill time (`secs` = 60 × lots ÷ the median minute's lots), then the CHEAPEST premium within `FILL_TOL` 10 % of
it (`rec[key]["fastest"]`); no fill time anywhere (thin GOLD / SILVER) → the most minutes with a trade. P3010 again: CE ₹525 (2 min 3 s; the
fastest ₹750 2 min 0 s), PE ₹500 (2 min 4 s; ₹600 1 min 55 s). Report: `fill` ("100 lots fill in 2 min 3 s", `pfmarket.dur`) under the big
premium (`#pfa-fillt`) and `why` saying the fastest premium and its time; dashboard cells show "10 lots in 13 s" (`.pfa-cfill`, summary
`fill` / `ref_lots`). The dashboard's own picks are for its reference lots (10): with few lots many premiums fill at once, so the cheaper one
wins (NIFTY weekly ₹60, under a second) — the form gives the answer for the owner's own lots. Tests: `pf_knee.py` (P3010's search, the rule
checked row by row), `pfapp_ui.py` (47 pass).

## 2026-12-25 (later): the genetic mutation faster, the same results; the "pass-all" stepped search tried and NOT switched on
Owner: "1 crore under 10 to 15 minutes … stepped … better, intelligent, not over-fitted … the strategy must pass all … not 30 to 40 indicators".
Plan: `~/.claude/plans/stepped-fast-search.md` (5 phases).
- **Phase 1, exact speed** (`core/src/bits.rs` new, `kern.rs`, `sweep.rs`, `gmform.rs`, `gm.rs`, `gmsearch.rs`): a trade already worked out from
  the same entry is reused (trade memory), conditions are read only where they are needed (lazy), a quant that can no longer enter the
  kept ones stops early (`LENS_GM_RACE=0` = off; the bound is exact), a formula's values are worked out in pieces and only for the quants run,
  and the refine walks go side by side on all cores. Gate: every candidate of a 30,000 search = the engine before, bit for bit (scratchpad
  `gate1.txt` + `jcmp.py`: 24,739 quants, 4,000 formulas), 60 random quants = the Python engine.
- **The pass-all search** (`job["search"] == "strong"`; `genmut._strong_par / fit_strong` = `gm.rs Strong`, FFI `lc_gm_strong`; `gmsearch.rs`
  `build` = every condition alone, then the best added one by one, `trim`, `plateau`). NOTHING sends it: no page and no route. Judged on the
  days it never saw, 1 % slippage, several fresh starts of 40,000 a quant (the ranking looked good every time — only the unseen days tell):

  | quant | the search | unseen Sharpe | quants that made money |
  |---|---|---|---|
  | BANKNIFTY PE buy (O2925) | the new one | +1.0 | 100 % (random quants 3 %) |
  | NIFTY CE buy (O1987) | the new one | −1.0 … +0.3 | 0 – 28 % (100 % at +0.3 when only 2 values fitted the timeframe rule) |
  | CRUDEOIL CE buy (O2865) | the new one | −1.1 … +0.4 | 0 – 72 % |

  Learning from all seven years and asking for more trades a year did not repair NIFTY / CRUDEOIL. A higher score on the learned days said
  nothing about the unseen ones among the winners (rank correlation −0.05 … −0.10): with 10 – 50 trades a year, the best of 40,000 tries is
  mostly luck. Do not switch it on, or claim it is better, without passing this test on at least three quants.
- **Every condition on the quant's own interval** (`formulas.library_tf`, `_more`; `genmut.tf_pool`): 299 values instead of 2 – 32 when the
  timeframe rule is on. Off unless `LENS_GM_TFLIB=1`: more to choose from did not give better unseen results (NIFTY Sharpe 0.97 → 0.18,
  CRUDEOIL −0.43 → +0.29).
- Trap met: `explore(cap_e − spent)` instead of `explore(cap_e)` changed the islands' size by one and so every path of the ordinary search —
  run the journal gate after ANY edit of gmsearch.rs, also one meant for another mode.

## 2026-12-25 (evening): where the time really went — memory; the quick tests on Rust; the stored library
Owner: "find every place that takes too much time … move all the time-taking code to Rust … store the formulas with the indicators, use them
directly, else the existing one". Results are the same by fingerprint (md5 of the best and the robust pick); only the time changed.
- **The cause was memory, not arithmetic.** Idle forked helpers (1.1 – 1.4 GB each) pushed the engine's memory to swap, and the main process
  read it back at ~50 MB/s (the last grid's load: 122 s). `auto._mem_free` did not count swap or shared blocks → `optimise.mem_used()` = anon +
  shmem + swap; use it for every "is there room" question.
  - Helpers are let go before every grid (`_grid`, `genmut._final`, `adjres` once its Rust plan is accepted) and not forked again after the
    Rust search. After a grid: `gc.collect(); O.trim()` (a finished plan is ~0.4 GB and waited for the full collection).
  - The option-price tables (`mk._nat`, 3 s) are built once before any fork (`warm_tables`) and kept (`_keep_chains`, `CHAINS_ROOM` 5 GB free).
  - `_hold`: the indicators a batch shares are worked out once and pinned.
- **Quick tests on Rust threads** (`auto.rows_alone` → `sweep.Plan` with `S.singles`, `sweep.quick_prepare`): one number changed at a time, as
  small sweep plans; the variants come from one short-lived pool (indicators.py keeps module globals: never call it from threads). What a
  plan does not take goes the old way (`rows`). `LENS_QUICK_RUST=0` = off. 527 of 527 rows = Python. `auto_phases` has `quick_rust` (count),
  `q_hold`, `q_prepare`, `q_rust`, `q_cores` (seconds).
- **The stored library** (`engine/genestore.py`, read by `gmplan._genes_chunk`): every gene's bytes and levels, and the formula bank's exact
  values, in `$FAST_BLOCKS_DIR/_library/<script>/<fingerprint>/`. The fingerprint = the code of indicators / optind / sim / market / gmplan /
  genmut + the core VERSION + the data build + the days loaded, so a data update or a code change makes a new folder by itself; missing or
  damaged files are worked out as before and written. At most `LENS_GENE_STORE_GB` 6 (`tidy`); `LENS_GENE_STORE=0` = off; no fast disk (the
  server) = off. A level keeps its number type (`_AS`: np.float64 and float round differently). The genes of one search 11 s → 0.6 s, the
  preparation 20.0 s (first run, which writes) → 9.3 s; the whole search was 2 min 16 s with it and 2 min 4 s without, so it is a small
  gain inside the run-to-run noise. The big gains are the memory and the Rust quick tests.
- **Measured** (laptop, a BANKNIFTY copy, Math on, through the page's own route):

  | search | before the day | now |
  |---|---|---|
  | mutation 10 L | 11 min 47 s | 2 min 4 – 16 s |
  | mutation 1 Cr | 13 min 1 s (after phase 1) | 9 min 7 s |
  | genetic optimization 10 L | 8 min 4 s (after phase 1) | 2 min 53 s |
  | genetic optimization 1 Cr | – | 6 min 30 s |
- **The adjustment research back on Rust** (found by re-running O2873: 1 min 55 s had become 4 min 16 s). Since 116bd2a (24 Dec, 17:37) an
  adjustment reading a leg's profit / loss / price is condition kind 3 (checked inside the minute); `adjplan.term_ops` knew only kind 2, so
  every such search silently went to Python (`why_python` "a removable term's place" in the report, a line in the engine's log). Now kinds 2
  and 3; in a touched minute the added genes' gate is read at the last closed minute (`kern.rs` manage: gi − 1), as `sim.cond_touch` reads
  every indicator, and that minute belongs to what the trade looked at (`note`).
  - Found on the way with a larger check (600 random versions instead of 40): Aroon read directly, "Is Above" passes on an equal value
    (`strategy._aroon_equal`), but the genes' bytes did not know it. `GmPlan.bucket(…, incl)` follows the op as normalize reads it.
  - Gate: 600 random versions of O2873, 1,500 of O2871 and 1,500 of O2052 = the Python engine, bit for bit (scratchpad `prof_adj.py`, `CHK`).
  - After ANY change of how a condition is read (a new kind, op or timing): re-run one adjustment research and look at `why_python`.
- **Deep research judged on two hidden years** (scratchpad `dr_cmp.py`, `dr_cmp2.py`, `lock1.py`; test account, 10 L a run, around 240 trades, 1 %
  slippage; BANKNIFTY / NIFTY / CRUDEOIL x CE / PE buy; 4 years seen, the next year only for judging; "now" = as it is, "strong" = the pass-all
  score in its mutation steps, `job["search"]`):

  | hidden year | now | strong |
  |---|---|---|
  | 11 Dec 2025 – 11 Dec 2026 | 2 of 6 up, −71,452 | 4 of 6 up, +71,108 |
  | 11 Dec 2024 – 11 Dec 2025 | 1 of 6 up, −1,12,443 | 1 of 6 up, −92,624 |

  4 of the 12 pairs are the same quant (the kept steps were the optimization's). Not switched on: it did not win the second year.
  - **One hidden year is not an exam.** The 10 different quants found up to Dec 2024: 2025 1 of 10 up (−2,01,794), 2026 8 of 10 up (+1,81,807);
    the only one that passed 2025 lost in 2026. A "must pass the last year" rule would have thrown away the eight that earned next. The year
    itself (2025 was bad for all these option buys) decides more than the pick, so judge on several years, never on one.
- A mutation's result depends on the person's learning store (`tpl_kb`: what to try first). Compare runs only with the same store: the same
  code gave another md5 after the test account's rows were cleared; old code = new code with the same store, and without one (`prof_gm.py`).

## 2026-12-25 (night): the 1-crore Deep research error, "More indicators", the mutation's clean-up
- **Deep research at 1 crore** (run 3116) stopped with `KeyError: "the search's store does not keep number 23 of the row"`. A grid above
  `DICT_MAX` (2 lakh settings) keeps only `optimise.lean_cols`; `trades_band` reads the whole period's trades, which were not in it. Added.
  Checked with small runs only (owner: no 1-crore tests, they take too long): the same search with the lean store forced
  (`LENS_SWEEP_DICT=300`) and without it gives the same result. **A new number read from `s.done` rows must be added to `lean_cols`.**
- **"More indicators"** (mutation page, `#opt-gm-moreind`, `allow.more`, off by default): `genmut.more_pool`, about 1,029 values to build
  conditions from instead of about 300 (more periods and more timeframes, `MORE_TF`). The usual values keep their ids. With the timeframe
  rule on, its own pool is used. It needs about half a minute more; the result shows "N values to build from".
- **The clean-up at the end** (`_clean_up`, `_clean`): over the 12 finalists and the quant as it is now, a condition goes ONLY when the quant
  loses nothing without it. Owner: "cleaning only happens if the indicator has 0 value to the quant, don't forcefully do the clean-up".
  - Nothing may get worse: profit, Kelly and worst fall (ranked days and whole period), every goal, the latest quarter, the unseen profit; no
    new fade; not over 10 % more trades; Deep research's trades band is kept.
  - No target count and nothing given up for fewer indicators, so the count can stay above the quant's own. An earlier version that forced
    the count down made a small CRUDEOIL quant worse on the unseen days; do not bring it back.
  - Singles first, then pairs (up to 40 conditions). Its tests are on top of the budget (`clean_n`), or the final tuning would lose its
    share. It takes 0.1 – 1.6 s. Deep research and the non-correlated finder use the same mutation, so they get it too.
  - Report `genmut.clean` {start, before, after, removed}; chip `#opt-gm-clean`; journey "Cleaned up".
- **Measured at a 40,000 budget** (small on purpose): BANKNIFTY 45 → 44 indicators (quant now 32), three others 15 → 15, 21 → 21, 45 → 45.
  The search's own conditions nearly always do something; what adds nothing is rare. Every cleaned quant = the Python engine.
- Tests (scratchpad): `more.sh` (a stored job, each cleaned quant = Python), `more_ui.py`, `gates79.sh a|b`, `genmut_unit.py`.

## 2026-12-25 (late): "I choose the numbers" (every combination) 3 – 17× faster, the same results
Owner: "I want the manual optimization to be faster than everything, with the same quality as Quantman … 1 crore in 5 minutes, in Rust". No
1-crore run was made (owner: they take too long): speeds are measured on slices and scaled. Core `VERSION` 34 (Rust and Python together).
- **A variant is held one value a CANDLE** (`Slot.tf`, `lc_sw_slot_tf`, `Worker::slot_arr`; Python `indicators.compute_bars`, `Plan.tfs`):
  each thread spreads it to minutes when it needs it. `LENS_SWEEP_BARS=0` = off. The plan refuses if the trade loop would read such an array.
- **A trade is worked out once per way it closes by itself** (`Case.solo`, `Paths.solo`): when SL / TP / trail of an entry leg are the knobs,
  the leg alone is run once per entry and numbers. Intraday, no re-entry, no condition that reads "moved to cost" / "stop-loss trails".
- **Boxes** (`bits.rs Boxes`): for numbers inside minute-by-minute conditions and trade SL / TP targets a trade is kept with the RANGE those
  numbers may move in without changing one answer; a setting inside the range takes it. `lc_sw_set` 8 = 0 switches solo and boxes off.
- **Settings a second** (slices, 16 threads, 5 GB): O3125 5,206 → ~86,600 · O1538 7,632 → 36,807 · O642 21,251 → 138,976 · O2060 2,590 → 30,732 ·
  O1937 2,346 → 34,445 · O620 45,350 → 112,093 · O749 150,250. 1 crore in 5 minutes needs 33,333. **Still over it:** grids whose
  indicator itself is expensive to work out for each variant (MACD, O2924: 654 → 11,283, ~15 minutes a crore) — next = variants in Rust.
- **Gates:** 24 stored grids row by row = the engine before; every engine suite; the report four ways; `core_cmp` (35); mutation, smart and
  memory suites; four Quantman comparisons identical to before. Failing before and after alike (outdated tests): better_unit 2, opt_unit 1.
- **Trailing X × Y grids fell back to the Python engine** (found by the live check, there before this work): above 50,000 mixes
  `Plan._validity` judged a value beside the quant's OWN other values, so "Y at most X" called every Y above the quant's own X impossible →
  "the knobs' validity is not pairwise". Now a value or a pair is out only when no choice of the others allows it. `valid80.py`: 83,040 mixes
  = strategy.normalize, 608 rows = Python. The live 83,607-setting grid: 40 s → 12 s in all (testing 33.5 → 4.3 s), 3 of 3 = plain backtests.
  When an optimization is slow, look in the engine's log for "the Rust sweep did not take this search" and the reason.
- **Jobs no longer wait for the lot sizes** (`runner.lots_job`): the engine downloaded Fyers' lists (several MB) before it started any job, so
  on a slow line every run stood at "queued" for minutes after a restart and each morning at 08:00. Its own process now; until the lists are
  in, a job uses the stored sizes (as when the download failed before).
- Test containers: at most 2 – 3 grids each at 5 GB. `core_cmp.py` must skip catalogue types without a function (`dte`): `core_cmp80.py`.

## 2026-12-25 (late): Account → Change authenticator
Owner lost the server's authenticator entry, then: "bring the option in the frontend for the TOTP change".
- **Page** (`app.jsx TotpChange`, `#ac-totp-btn`): password → a QR picture (drawn in the browser, package `qrcode-generator`, loaded only
  then), the key with Copy, "Open in the authenticator app" → the first code from the new entry. The old code works until that code is right;
  then every other device is signed out. The sign-in's code step says what to do when the authenticator is lost (`#auth-lost`).
- **Server** (`POST /api/account/totp/start {password}`, `POST /api/account/totp {ticket, code}`): wrong passwords count toward the 15-minute lock; the
  ticket belongs to this session, 10 minutes; the code used cannot sign in as well; logged in lens_logins. The old code is not asked (the
  usual reason is a lost phone).
- **Where the key is**: `lens/.env` stays read-only for the web app. The new key is in `lens_totp`, sealed (AES-256-GCM from LENS_SECRET), closed
  to `lens_web`. It counts only while the person's key in lens/.env is the one it replaced (`file_fp`), so **`user.sh key <email>` always
  wins** (the rescue when no device is signed in). Another LENS_SECRET → refused, the replaced key never comes back. Read the key only through
  `users.totp_of`, never `p["totp"]`. The laptop and the server have separate keys.
- Tests (scratchpad): `totp_unit.py` (7), `totp_ui.py` (16, browser and API).

## 2026-12-26: indicators in Rust, the trade limit, the worst-year test, step by step, the share of the volume, Qubit's own list
Owner: "build the whole list … test everything properly … don't run the 1 crore or 50 lakh … and finally move to production".
Core VERSION **35** (`lc_version()` = `engine/core.py VERSION`).
- **Copy for Claude / the Qubit guide (v10)**: `qubit-qf.js`, `quantman.jsx`, `quantman-guide.js` follow the catalogue of Qubit's own indicators, outputs and
  settings the owner pasted. Candle patterns (hammer, hanging man …) are left alone: their formulas are not published.
- **Indicator work in Rust** (`core/src/indv.rs`, `core.Vars / IV`, `indicators.on_core / compute_bars_many`, `sweep._load_core`, `sweep.rs term_bars`;
  `LENS_IV=0` = the earlier way): the variants of a grid's indicators are worked out by the core, kept per candle and not per minute. A slice of the
  slow MACD grid (O2924): 4,850 → 20,445 settings a second, so about 8 minutes of testing for 1 crore (scaled from the slice, never run;
  the 4 – 6 minutes hoped for is not reached). `indv_cmp.py`: 12,400 outputs, 10.86 crore numbers, 0 different.
- **Why some mutations were slow**: the search drifted to quants that trade many times more often than the owner's, and the time of a test is the
  number of trades. **Trade limit** (`genmut._trades_cap`, `lc_gm_cap`, `job["trades_cap"]`): at most 2 × the quant's own trades or 100 a year,
  whichever is more; with "around N" 1.5 × N or 1.2 × now. A test stops as soon as it passes the limit. `LENS_GM_CAP=0` = off, `LENS_GM_CAPSTOP=0` = work to the
  end (same result). The slow case (O3132) is 3.4 × faster. Median profit on the unseen days of the best 8, off → on: O3132 53,579 → 52,698 ·
  O3121 4,417 → 8,487 · O3119 17,921 → 3,411 · O2865 −16,081 → −4,405 · O3134 27,798 → 27,211. A gain in speed; no clear change in quality.
- **Worst-year test** (`engine/years.py`): the pick must also survive its worst calendar year, after slippage (1 % one-sided buying, 0.5 % otherwise, never under
  the quant's own). Among the 24 most robust settings (≤ 60 s) the first of the best grade is taken: 2 = every year up, 1 = no year worse than the quant's
  now, 0 = worse. It chooses on the RANKED days only; the unseen years are only shown. A part of a year under 60 trading days joins its neighbour. Used by the
  last grid of the genetic optimization, the mutation, the adjustment research and Deep research (`job["year_test"]`); a manual grid only shows
  the years. Report `rep["years"]`, page `#opt-years` ("Can you trust it?") and a tick in the checklist. `LENS_YEARS=0` = shown only.
- **Step by step** (`engine/steps.py`, method `steps`, tick box `#opt-steps` in the mutation and the genetic optimization, OFF by default, budget ≥ 20,000):
  tuning and new ideas in turn, each on a sixth of the budget and starting from the best quant so far; a step is kept only when it is better AND no worse in its
  worst year; stops after 3 steps in a row without a gain. Every comparison on the page is against the person's own quant (`_against`). Card
  `#opt-steps-card`. It cannot be paused (Stop ends it).
- **The fair exam** (`exam2.py`, scratchpad): exam on the owner's own quants is unfair (they were built knowing every year), so it starts from plain template
  quants that see only the days up to the cut, then reads the years after it. NIFTY and BANKNIFTY CE / PE buying cut at the end of 2023 and of 2024, crude oil CE / PE at the end of 2024 (10 cases), budget 60,000, 1 % slippage,
  all hidden years added up:

  | | profit in the hidden years | hidden years up | indicators | worst fall (mean) | time |
  |---|---|---|---|---|---|
  | the start quant | −3,42,965 | 5 of 24 | – | 65,829 | – |
  | one large mutation | −1,26,655 | 6 of 24 | 23 | 38,370 | 25 s |
  | + worst-year test | −39,708 | 6 of 24 | 24 | 33,302 | 26 s |
  | step by step | −98,270 | 10 of 24 | 20 | 45,988 | 84 s |

  A second round (other start quants, NIFTY / BANKNIFTY only, 8 cases, 20 hidden years): start −82,925 (8 years up) · with the worst-year test −52,658 (7 up,
  worst year −48,052) · step by step −59,345 (8 up, worst year −26,310, 20 indicators against 24). The same picture.

  Read it honestly: all of them lose much less than the start, NONE makes money on the sum of the hidden years. The worst-year test changed the pick in
  2 cases of 10, and its whole gain is one of them (CRUDEOIL CE). Step by step has more years up and fewer indicators, not more profit: so it stays a choice, not
  the default. Never call either "better quants" without a wider exam.
- **Premium Finder: your share of the market's volume** (`#pfa-share` beside `#pfa-lots`, kept in localStorage `lens_pf_size`; `pfmarket.summary_of` stores traded /
  fill_ok): the fill time follows the share of each minute's volume you allow yourself.
- Tests: `years_unit.py` (17), `steps_ui.py`, `indv_cmp.py`, `iveq.sh` (grids row for row, old image against new, one 5 GB container a grid), `capq`, `gates80.sh a / b`,
  `qmnew.sh` (the four Quantman comparisons, installed image against new). `better_unit` 2 and `opt_unit` 1 fail as before (outdated tests).
  Results: 18 stored grids row for row the same (old image = new), the four Quantman comparisons identical, a mutation paused twice = the straight run in every
  result field, the adjustment research and the mutation all on Rust. `gm_cmp.py` now counts Python's None and Rust's NaN (over the trade limit) as the same answer.

## 2026-12-26 (evening): Lens Live — a positional trade held over a restart, quick exits at the minute's close
Owner: "check what happens if I restart with a positional trade held, in market hours and out of the market hours … strengthen the live trading … create the proper test cases".
- **When each exit fires** (owner's rule): stop loss, trail and target any time inside the minute, on live prices · Exit when on the minute's close, live = backtest ·
  **Quick exit** (an adjustment reading a leg's profit / loss / price): live waits for the minute's end and reads the CLOSE (`Run.adj_touch` empty when `live is not None`),
  the backtest reads the minute's low / high and closes there (Qubit). So a loss-based quick exit is a little worse in the backtest than live, but a PROFIT-based one is
  BETTER in the backtest (it closes at the minute's high; live needs a close there and may not get one).
- **What is held is in the database**: `live_deployments.held` {day, start, left, legs[, unknown]}, written by `Exec.keep()` at every change. The broker's order book holds only
  today's orders, so a position from an earlier day was unknown after a restart. `paper.rolled` / `roll_day` hand the trade and the record over ONCE a day (`state.carry_day`,
  not `state.day`: that also moves when a build fails or a minute has no prices, and the trade was then lost); it becomes trade number 0, legs keep their places.
- **The next open**: `arm_carry` watches the held trade from the first price (it was unwatched until the first candle closed); `Exec.ensure` (every 2 s in the session) compares it
  with the broker's positions, puts ONE stop back at the last (trailed) level, sells at once when the price opened past it; 0 at the broker on 5 readings → counted closed
  by hand; fewer → goes on with those; signed out → "NO stop at the broker yet", placed as soon as orders can go.
- **An order book that cannot be read is not "nothing held"**: `Exec.unread` → no entry, no exit, no guess until it is read; resting stops stay at the broker.
- **Nights**: `Desk.hours` (`trading(exch, grace)`; no price today = a holiday): the DAY stop's own end, an empty position book and the broker's overnight sign-out are no alarm and do not
  stop the account; no exit is sent outside the session. `Desk.new_day` clears yesterday's trade numbers when the service lives through midnight.
- **A live fill is watched at once** (`arm_filled` / `_watch_now`): its target and trail were watched only from the next minute.
- Also fixed: Stop is finished only when nothing is held (`Exec.holding`) · stop → start of the same deployment was blocked for ever (`Desk.dead`) · a held contract outside today's strike list
  had no price (`universe.held_contracts`) · **a two-leg trade with one leg closed on an earlier day made every minute of the next day fail** (`Run._restore`: a closed leg's
  minutes had one row, the kernel wants the whole day) · **11 order actions in one second at the broker** when a quantity above the freeze limit was closed: the pacer counted from the
  sending, now from the broker's answer (`Desk._pacer`, `flatten.pace`).
- Tests in the repo (one-off lens-api container, nothing real is called): `tests.live.positional_restart_unit` (made-up clock, cases A – K; the code before: 54 checks fail) ·
  `tests.live.positional_replay` (two stored days through the real engine, orders and simulated exchange, never restarted against restarted 7 times; `NAMES=a|b`, ~4 minutes each) ·
  `tests.live.quick_exit_unit` (12 stored days, exits worked out by hand, Rust and Python). All others: `run` 1,500 / 1,500, `chaos` 3,000 / 3,000, control, entry59 (+ replay), deploy_start,
  entryfail, exec_ticks, livetest. The scratchpad's `orders_unit` / `noren_unit` / `live_watch_unit` fail the same way on the old code (they expect a target order at the broker / core 18).
  `live_features` "adjust" differs from the backtest by the quick-exit rule only (with the touch switched off: all 40 decisions identical).

## 2026-12-26 (night): the Optimizer's comparison at the quant page's own slippage
Owner: "the actual P&L is 1,83,280 (Q1719) … on its mutation it shows a lesser value". Same quant, same 97 trades: step by step charges 1 % slippage unasked,
the quant's page 0 % — 1,83,280 − 65,856.6 = 1,17,423.4. The numbers were right, nothing said so.
- `engine/plain.py` `attach(job, rep, mk, lot, own)`, called by `runner.optimise_job` for every search but the non-correlated finder: the quant now and the settings of the
  comparison (★ + the first 25) run once more at the quant's own slippage → `rep["plain"]` {slip, judged, current, cur_equity, rows}. Only when the two slippages differ,
  and only when the quant run again at the search's slippage gives the report's own numbers exactly (else `why`).
- Page (`optimise.jsx` `SlipSwitch`): the comparison (chart + table) opens at the quant page's slippage, a switch shows it as the search judged it; a line says when the
  winner depends on slippage. Verdict, steps, ranking, chips: marked "after N % slippage" (the choice stays after slippage). A result without `plain`: a note.
- A winner run as a new quant gets the slippage of the quant it came from (was the search's), so both pages compare like for like.
- Older results: scratchpad `plain_fill.py` (`pf.sh "ids"`) filled the laptop's four (1529, 2857, 3143, 3150). Tests: `slip_ui.py`, `slip_run.py` (a real run through the engine).
- **The whole page follows the switch** (owner, the same evening, with a picture of row #31: "the bottom table is not yet resolved … check the complete output page"). `plain.attach` works out
  EVERY ranking row (≤ 100; before: ★ + 25, so a click on #31 fell back to 1 %), the mutation's other quants (`hall`), both Monte Carlos and step by step's steps
  (`steps.run` hands each step's quant over in `st["_q"]`, taken out before the report is stored); `full` = every row is there. One state (`slipAt`): the switch is above the comparison
  AND in the Ranking's header (`#opt-slip-rank`). Always as judged, and said so: the verdict, the ranking's order (Score), the worst-year test, walk-forward, the chance of luck, "What the genetic
  … did". `Ranking only=`: a row keeps its place when only the better ones are shown (#31 in the table = #31 above). Runs made before show "—" for a step whose quant was not kept.
- **Is the engine right?** O3164 checked three ways: all 61 settings + the quant now = ordinary backtests (profit, trades); 5 of them on the Python engine, the same; every trade's entry and exit price of
  the quant now (97), ★ (49) and #31 (59) found in Fyers' raw minute files. Tests: scratchpad `slip2_ui.py`, `true3164.py`, `raw3164.py`, `slip_run2.py`.

## 2026-12-26 (night, the full audit): Lens Live — the zombie orders, and the whole live service tested in a made-up world
Owner: "create complete test cases for the complete live trading … both NSE and the commodity … few days back I found the zombie trades: every second hit to the broker, because I closed the
trade in the broker". `tests/live/world.py` runs the REAL live service (feeds → watcher → engine step → orders → desk → pacer → database) on virtual time against a stand-in broker and feed and a
throwaway Postgres: NSE + MCX, several quants and accounts, two days, and anything that can go wrong at any second (broker away / slow / answers lost / book unreadable / refusals / margin, feed
silent or wrong, database away, disk full, a failing build or step, restart, sign-in / sign-out, Stop all orders, closed / part closed / stop cancelled / bought by hand, pause, stop, edit, delete, square off,
account removed). A watcher checks every half second: never the other way round, never more than asked, no stop orders beyond what is held, held without a stop, past its stop, exits that did not happen, a
stream of orders (the zombie), Lens's count = the broker's, no error inside the service. The code before: 1,265 of 1,500 random cases passed (84 %).
- **The zombie**: an exit reads the account's position first and again before every try; nothing there → the leg is over, nothing is sent. Tries are bounded (`execute.AGAIN`: which reasons pass
  and how often each is tried again), then ONE alert.
- **Nothing is given up in silence** (`Exec.tend`, every 2 s): an exit that a passing reason stopped (book unreadable, broker away, rate limit) is done later; what the engine closed and what the broker
  holds are brought together; exits first, sold legs before bought ones; 45 s before the close what is left goes out (`ending`).
- **Database behind the orders** (`later.py`): every write goes through ONE background writer in order and waits while the database is away; no order, stop or price waits for it. `forever`: a loop that fails
  is said and started again (one error used to end the whole service). A write for a deployment deleted meanwhile is dropped quietly.
- **Forgotten stops** (`Desk.sweep`, every reconcile + at once after a sign-in): closed by hand while signed out → the cancel was refused, the stop stayed at the broker without a leg and could open the
  opposite position. Now cancelled again until the broker says it is gone (two checks; a leg nobody knows any more: only what covers more than is held).
- **An exit and a closing by hand in the same moment** with another quant in the same contract → what Lens sold too much is bought back (`_later` → `_check_other_way` → `_undo`). For some 20 s the account
  does hold it the other way: two orders sent at the same instant cannot be prevented.
- **A stop placed while the leg goes out** (`_protect`): its order number was lost (`stop_race_unit`).
- **An exit decided on the session's last candle** (`Desk.takes` = the clock alone, `CLOSED`): a positional quant's Exit when met at the 15:29 / 23:54 close was sent when no order is taken any more, refused
  three times → the WHOLE account stopped, still so the next morning, and the position was given up. Now nothing is sent; the exit waits (`waits`, `held.legs[].due`, `paper.rolled`) and goes out at the next
  open, the position read first. A refusal after the close never counts. No price yet (feeds away) does not hold an exit back.
- **A refused exit after Resume orders** (case 53800): (1) every kind of reason has its own count of rounds (`real[..]["rounds"]`) — two rounds waiting for a cancel had used up the three of a refused
  exit; (2) an exit given up (`gave_up`) gets a fresh, equally bounded set of rounds when the owner presses Resume orders (`Desk.resumes`, `Exec.tend`): before, the position stayed there and nobody closed
  it, while a message said "Lens goes on closing". Written case "the exit refused until Lens gave up, then Resume orders" (without the fix 0 of 4, with it 4 of 4).
- **Held overnight, the positions unreadable until after the exit was due** (case 54987): the leg was "still to be compared" (`check`) AND "stuck": `ensure` takes only open legs, `tend` skipped legs still to be
  compared → nobody closed it, for ever. A stuck leg drops `check` (every exit reads the position itself). Written case "held overnight, the position book not readable until after the exit" (0 of 4 without).
- **Your own opposite position in the same contract and account** (cases 51512, 57070): the broker nets the two, so Lens cannot tell it from "closed by hand": its leg counts as closed, its stop is cancelled,
  no exit is sent, and the alert says so ("… the OTHER way … Check the broker"). Not solved by guessing whose lots they are; hand trades against a quant belong in another account.
- **Deleted while holding**: said by the delete itself (`notify.left_behind`: Inbox + Telegram), so a restart cannot swallow it.
- Also: `Desk.ready` (after a restart nobody judges "closed by hand" before every quant of the account is known) · part closed by hand counted once, the stop trimmed · a rebuild waits for a working order ·
  a failed build tried again · Stop never says "stopped" while holding · the order book never goes backwards · the feeds reconnect after 45 s of silence · MCX closes 23:30 in US summer.
- **Cannot be prevented** (say so, never "it cannot fail"): the broker or the exchange down (the resting stop is the protection), a price jumping over a stop, the laptop / server without internet.
- **Open, not a trading risk**: an EMPTY database cannot be set up by the app itself (`access.refresh_flags` reads `lens_users.live_on`, `runner.SCHEMA` refers to `bt_runs`, before either exists).
- **Tests**: `bash backend/tests/live/world.sh --n 2000` (random; `--from N`, `--seeds "1,2"`, `--seed N --show` = one case with its story, `--named` = the 402 written cases, one or more per bug;
  env CPUS / PAR / MEM; low priority, its own database) · `sweep_unit`, `market_closed_unit`, `stop_race_unit`, `entryfail_unit` (stand-in renewed) + every older suite. After ANY change in `app/live`: `--named`, ≥ 2,000 new
  seeds, `chaos --n 3000` and the older suites.
- **Numbers**: old code 1,265 of 1,500 random cases (84 %) → now 402 / 402 written, chaos 3,000 / 3,000, every older suite (only `lfeat` adjust differs = the owner's quick-exit rule); random 50001–60000: 9,996 of 10,000, the 4 failures looked at (two fixed, two = the owner's own opposite position); random 60001–70000 on the final code: 9,998 of 10,000 — 64226 = the owner's own opposite hand position (the known limit), 64592 = the checker's mistake (hand trades that add up to nothing; fixed in world.py), nothing to change in Lens.

## 2026-12-27: quants added to / removed from a running portfolio; stopped ones in their own tab
Owner: "add new quants into the existing portfolio and live portfolio … remove the existing quant from the portfolio … if it is stopped don't show it in the main page, keep it in a separate tab".
- **Add** (`POST /api/live/portfolios/{lid}/quants` {quants: [{id, lots}], saved}; `main.live_pf_add`): each new quant copies mode, account and order settings from the portfolio's running (else paused, else any)
  quant; NRML when it is positional. It takes the portfolio's state (`_deploy_one(joins=)`): running → running, all paused → paused, all stopped → stopped. All or nothing. Refused: already in it, twice in the
  list, quants of the portfolio with different modes / accounts. No sign-in is asked for (`joins`): a running one waits for it like its neighbours, a stopped one is asked at Start. `saved` = also into the saved portfolio.
- **Remove** (`POST …/remove` {dep}): the normal stop (Lens closes what it holds) + `live_deployments.pf_removed`. Its trades and P&L stay in the portfolio's history. "Start all", "Edit settings for all", the mode change
  and "Stop all" leave it out; its own Start ("Add back") clears the mark, refused when the same quant was added again meanwhile (it would trade twice). Delete the live portfolio deletes it too.
- An action on all goes only to the quants it can change (`able`), so one stopped quant is no longer reported as "not done".
- **Money**: auto-compound and the portfolio drawdown alert count what stopped / removed quants made and lost (`pfwatch.compound` `gone`, `check_portfolio`); before, a losing quant taken out made the account look richer and
  the fall smaller. A new quant is not in `compound.lots1`: it keeps its lots until auto-compound is started again.
- **Pages**: `addquants.jsx` (one window for the live and the saved portfolio, `#aq`) · `livepf.jsx` Active / Stopped tabs (`#lpf-tabs`, list `#lpf-ltabs`), "Each quant" moved above the curve · `deploy.jsx` Stopped tile
  (`#dp-tile-stopped`); the main view shows running, paused, stopping and "needs a look", never stopped · `pm.jsx` `#pm-add` (saved + analysed again; live copies do not change).
- **Tests** (scratchpad): `pfq_api.py` (API, 31), `pfq_ui.py` (browser + phone + dark, 26), `pfq_comp.py` (compounding, alert), `pfwatch_unit`, `lpc_test`.

## 2026-12-27: Change broker — a portfolio or chosen quants to another account, nothing restarted
Owner: "every quarter I change the account (income tax) … the portfolio or the individual quant must change simply and with the exact compound plan … just the account swap, don't restart anything … a position that is
running: I close it on the broker side, you restart that quant … the day's current price as the profit … and move that to the Inbox, action required".
- **What it is** (`live/swap.py move()`): the SAME `live_deployments` row gets another `account_id` + a version (kind `account`). Lots, settings, days, history and `lens_portfolios.settings.compound` are not touched
  (compounding replays `live_dep_days` by deployment id, so it cannot notice). A live portfolio's name that ends with the old account's label follows once all its quants are moved.
- **A trade held**: booked at the price now (today's session) or the last price (market closed: on the last trading day) as `exit` rows on the OLD account with `moved: true`; `held` is emptied and marked with the new account
  (`acc`), its day row worked out again; the quant looks for its next entry on the new account. Lens sends nothing more to the old broker: the resting stop stays as protection until the owner has closed, then Lens cancels it
  (`Desk.released`, `sweep`; `paper.left_desks()` after a restart). Inbox: Action, kind `swap`, key `swap-<dep>-<version>`: side, quantity, contract, booked price and profit.
- **Who does it**: a running / paused quant while the service answers = a `live_commands` row `swap_account` → `paper.move_account` (its orders on the way finish first, ≤ 150 s; the quant takes no step meanwhile; on any failure
  it goes on as it was). Stopped, or the service down = the API itself (`POST /api/live/account-swap` {deps, account_id} → {jobs, signed}; the page reads `/deployments/{did}/commands/{cid}`).
- **What is held must be known first**: just started / the order book unread → it waits until the quant has been built and the book read; an entry / exit order whose end is not in the log (`swap.unsettled`: the service stopped in
  that second) → refused in words, nothing changed. Found by case 5001233 (20 lots left at the old broker without a notice).
- **Closed by hand while the stop still rests**: the price can touch the stop before Lens cancels it (it looks every 15 s, two checks in a row) → the account holds the other way. So the notice says: cancel the stop loss order
  first, then close; and `Desk.after` (in `sweep`, also with no quant left on that account) says it at once: how many to buy / sell to be flat (Telegram + Inbox). Lens does not trade it itself.
- Going back to an older version (`live_restore`) keeps the account of now; Paper quants and somebody else's account are refused; a quant being stopped is refused.
- **Also fixed on the way** (they changed the P&L that compounding and the alerts read): a trade held overnight is number 0 the next day → its profit was missing in `inbox.day_pnl`; gold, gold mini and zinc were counted in
  the broker's units instead of rupees a point (`inbox.unit`). A stop whose leg was gone was not found when the order had no exchange in Lens's book (`raw.exch`): it could stay open after a hand close.
- A broker account REMOVED while its quants hold something is now said by the API itself (`broker_edit` → `notify.left_behind`; case 80097: the live service was down that moment and nobody said it).
- **Pages**: `swapbroker.jsx` (`#swb`), opened by `#lpf-swap` (live portfolio, all quants ticked) and `#dp-swap` (Deployments, tick any).
- **Tests**: `world.sh --named` (23 account-change stories × market × side), seeds from 5,000,000 on = the ordinary random case with account changes in it; scratchpad `swap_api.py`, `swap_unit.py` (day's profit, compounding
  the same before / after), `swap_ui.py` (browser + phone + dark).

## 2026-12-27: the two choosers connected — the top is the aim, the bottom its conditions; "better" only when the whole period says so
Owner: "if I choose more profit it reduces the Kelly … 2 places we choose the category, one at the top and one at the bottom … more profit at the top, good Kelly, fewer trades, less drawdown at the bottom means
more profit WITH the higher Kelly, fewer trades and less drawdown — interconnect both". Before: with an aim at the top the bottom list was ignored; Kelly and the worst fall could lose up to `FOCUS_TOL`.
- **Rule** (`optimise.musts / met / wins / behind`; job["focus"] = the aim, job["must"] = the ticked conditions, `OptIn.must`, `main._connect_goals`): a setting is better only when the aim AND every ticked condition is better
  than the quant now; what is not ticked is only kept within `FOCUS_TOL`. Works in the manual optimizer, smart, step by step, mutation (Rust `gm.rs Fit.must / missed`, `lc_gm_must`: 0.15 off the fitness a condition missed)
  and the adjustment research. No conditions ticked = the rule as it was. Aim "Remove the fade" has no conditions.
- **The whole period** (`Search.whole`, a row's `whole`): the same rule over all days, the unseen ones in it. The search still chooses on the ranked (first ~70 %) days only (round 68) — `whole` is shown, never used to choose.
  The page says "Better" only with `beats` and `whole`; `beats` alone = "First part only".
- **Nothing passes** → `summary.closest` (`behind`: 0.15 a condition missed + how far, + 0.3 with a fade): shown with a tick or a cross for each condition, its own run button. It can be refused only for its recent fade.
- **"Trades around N"** = N trades in the WHOLE period (`Search.tg_all`); the ranked days get their share (`tg`). Before, 200 asked gave ~285 in all.
- **Page** (`optimise.jsx`): `MustPicker` (`#opt-must`) under the aim, its defaults `MUST0` (More profit → good Kelly, fewer trades, less drawdown), remembered per aim; `CondCard` (`#opt-conds`, `#opt-closest`) on the result; ranking tag and
  the "Better than now" filter use `isBetter`; `#opt-alt` = another ranking row that holds over the whole period.
- **Honest limit**: more conditions = fewer settings pass, often none ("keep your quant"). Measured with 1 % slippage, whole period: Q737 mutation, now 2,73,157 · Kelly 1.70 · fall 7,398 · 368 trades; more profit alone → 2,89,309 · 1.52 · 34,396 ·
  431; + the three conditions → 2,84,111 · 2.24 · 6,203 · 267 (16 of 82 rows hold). Q1797: smart, steps and mutation: nothing held over the whole period. With the three conditions: Q737 step by step 3,06,771 · 1.98 · 6,955 · 307; Q737 adjustments + Optimization 3,32,621 · 2.21 · 3,618 · 353 (unseen days 49,076 against 35,267); crude Q1699 less drawdown + Kelly 98,288 · 1.66 · 15,939 → 1,05,773 · 2.63 · 12,063.
- The adjustment research has the aim (and so the conditions) only in its Optimization / Mutation modes; "ready-made" ranks by the goals below.
- **Two indicators with the same settings** (`sweep.Plan`, found on Q1797: `rsi` = `ar_rsi3`, `cur` = `ar_px3`; older than this change): they share one cached array, and the values the trade loop reads (conditions that also read a leg) are named by
  their address, so varying one of the twins moved the wrong one. The CHECK refused such plans, so no result was ever wrong, but the slow Python engine ran them (20 of 37 plans of one smart search). Now every indicator the trade
  loop reads gets an array of its own: 37 of 37 on Rust, 102 → 56 s, the same result.
- **Tests** (scratchpad): `gm_cmp2.py` (Rust = Python with conditions), `must_unit.py`, `alias.py` (the twins, both directions), `smart_path.py` (plans refused), `must_api.py` (real searches), `must_setup_ui.py`, `must_res_ui.py` (page, phone, dark).

## 2026-12-27: up to 1,000 settings in the output, in lists; "Remove the unseen fade"
Owner: "we do up to 1 crore permutations but only 100 is visible … bring 1000 in the output as the table with the different categories … requested is the default one, don't change it … one better tab, unseen based" and "one more option to
remove the recent fade … I only need to remove the unseen fade, with more profit and good drawdown".
- **Why only 100**: every setting was always tested and ranked; the report kept only the ranking's first 100 rows (`rep["top"]`). Still so — the result is read on every look at the page, so the lists live beside it.
- **Lists** (`engine/views.py`, `job["_views"]` = `runner.VIEW_ROWS`, env `LENS_VIEW_ROWS`, 0 = off): `req` Requested (the ranking as it is) · `unseen` Best on unseen days (Kelly and profit there 35 % each, small fall 20 %, Sharpe 10 %, as standings) ·
  `steady` No recent fade (unseen pace ≥ 80 % of the ranked pace, most profit first) · `profit` · `kelly` · `drawdown` (these two among settings with ≥ half of the quant's profit). All but `req` come from every setting with enough trades that is
  realistic and follows the timeframe rule, better than now or not; the same result once. In an automatic search they come from its LAST grid (one ranking = one base quant), not from every quant the mutation tried.
- **Built** while the sweep plan is alive (`Plan.batches / many_any`: also when the indicator variants are in groups), rows = the search's own numbers + a small line (≤ 60 points). `add_own` = the same settings at the slippage of the quant's page (a second
  plan; ≤ `OWN_SECONDS`; a row not reached shows only the judged numbers). An error in them never loses the report.
- **Kept** in `opt_views (run_id, view, n, total, data gzip)`, own rows only (`db.OWN`), gone with the run; `rep["views"]` = what there is. `GET /api/opt/{rid}/rows?view=`. The export to another Lens (transfer.py) does not carry them: the page then shows the 100.
- **Remove the unseen fade** (`OptIn.no_unseen_fade` → `Search.nuf`; off by default; not with the aim "Remove the fade"): a setting passes only when the unseen days make money at ≥ `FADE_OK` 80 % of the ranked days' pace, and everything else (goals,
  aim and conditions, Kelly, worst fall, better than now) is judged on the WHOLE period. Older slow stretches do not count (that is what cut the profit with the old aim). **This is the one exception to round 68**: the unseen days then choose too, so they are no
  clean test; the page says so in the setup, on the result and in the lists. Never make it the default.
  - `S.jp` = the part of a row that is judged (0, or 2·NF), `S.jtg` its targets, `S.judged(r)`, `S.unseen_fades(r)`, `S.unseen_depth(r)`; smart `J` + 0.5 × the depth gained; Rust `gm.rs Fit.nuf / o` (`lc_gm_new` flag 16), core 37. Option off = every report identical to before.
- **Page**: `RankTabs` (`#opt-views`), `rankCard` (also shown when nothing passed), rows keep their place `rk`; a click on any row opens it in the comparison; `UnseenFade` (`#opt-nuf`) in the setup of all four kinds; older results look as before. Nothing passed: the lists still show, with the same slippage switch; the count says "passed everything you asked" when Only better than now is on; no Score column where no row has one. A new setup control must go in ALL the cards (`#opt-smart`, `#opt-gm`, `.adj-mode-box`, Rank and test): the mutation card was missed at first.
- **Tests** (scratchpad): `views_unit.py` (JOB=B|C TAGS=…: lists = a plain sort of every setting, rows = plain backtests at both slippages, three engines the same, the option keeps what it says), `gm_cmp27.py` (NUF=1: Rust = Python), `rep_dump.py` (old image = new image with
  the option off), `nuf_api.py` (real searches), `nuf_ui.py` (browser, phone, dark).

## 2026-12-27: Qubit export — a CPR's Is Narrow / Is Wide inside a Math becomes a Signal (guide version 11)
Owner's fill of Q1827: Qubit's Math does not list "<CPR> Is Narrow" / "<CPR> Is Wide", its Signal does. 35 of 346 saved quants had such a Math.
- `quantman.jsx` `flagRow` (with `flagIn`, `flagMath`, `foldMath`, `vLabel`): a row testing flag × value against a fixed number → a Signal. 0 fails the test → every flag True AND the value's own test; 0 passes it → any flag False OR it. flag × X ÷ Y → the value
  X ÷ Y as its own Math first. The row becomes `{l: <Signal>, op: "equalTo", r: "True"}`, its place and AND / OR kept; the Signal comes after what it reads; Math items nothing reads any more are not written. A flag never goes into a Math.
- Not convertible (flag + value, value ÷ flag, a cross, against another indicator, read candles back): a NOTE + a `manual` step "STOP and ask" (today Q536, Q1771, Q1777).
- `qubitStart`: a weekend start → the next Monday (+ NOTE). `QF.check()` → a list of texts under 900 characters without = & ? (the Chrome tool blocked the long text). Help v11.
- **Tests** (scratchpad `qs/`): `test.mjs` (7 formula types × 5 operators × 4 limits × both sides = 40,320 comparisons; every saved quant old = new without a flag; 36 real rows × 400 random values), `qf_cases.py` (stand-in page), `pop.py` (the pop-up).
- **Q1827 Lens vs Quantman** (88 trades ₹3,33,525 vs 91 ₹3,03,787.50): the Signal rewrite is not the cause (the same 88 trades field for field). 86 trades start the same minute at the same strike. The gap = values a hair from their limit (feed differences; one Lens-only trade,
  28 Sep 2026, = ₹14,971.50) + **no April 2024 BANKNIFTY future in Lens** (`NSE:BANKNIFTY24APRFUT` "done" with 105 minutes of 2 Mar 2024: 28 Mar – 24 Apr 2024 reads the May contract). Hourly candles from 09:15 fit Quantman best (clock hours, a dropped or merged last
  15 minutes fit worse): no engine change.

## 2026-12-27: BTST quants Q1839 (CE copy-111) and Q1840 (PE copy-27) — Qubit's clock near the close, written with Lens's settings
Owner: "create a folder BTST … create these 2 quants … validate it will match with the Qubit". Scratchpad `btst/` (`build.py` = the View Details as they are, `var.py` / `fin.py` = the settings below, `cmp.py`). No engine change.
- **As written, Lens differs in four places** (CE 16 of 68 identical; PE 50 of 58 days, 10 identical):
  - CE `Time > 15:16:00`: Qubit fills at the 15:16 candle's close (68 of 68, stamp 15:17:00); Lens calls it an order of the clock and takes the 15:17 minute's first price. → start 15:17, no "above" row.
  - PE, the same row: Qubit acts at 15:16:14 = the 15:16 minute's first price (44 trades). → `above 15:15`. Why the two quants differ inside Qubit is not known.
  - `Time < T` counts the candle that closes at T (PE entries stamped 15:25:00 with `< 15:25`; CE exits stamped 09:19:00 with `< 09:19`). → entry `at or below 15:25`; adjustment `below 09:20`, and that adjustment first.
  - Lens's end time is also the last entry; Qubit's 15:24 closes only on the expiry day and it still enters at 15:24 / 15:25. → end 15:27 + a Signal "Expiry Day Close" (Days To Expire = 0 AND time at or above 15:24) in Exit when, 1 trade a day.
- **Left**: CE 23 May 2024 and 29 Oct 2025, only in Lens (every condition true there; Adx 1 16.3 / 15.8 against 15). PE 7 trades = prices: 11 Mar 2026 the 52000 PE is not stored (lowest strike 53200), 24 Jan 2024 the Super Trend exit a minute later (26 points off), the others another first price in that minute.
- Possible general engine rules (asked, not built): the candle closing at T passes "below T"; a positional quant may still enter after its close time on days that are not its last.

## 2026-12-27 (late): "why the sudden stops" — O3289 / O3291 / O3237: searches that crawled or froze, then Stop (core 38)
Owner: "O3289 … again this was stopped … check the root cause and resolve". Nothing crashed: 0 engine restarts, no out-of-memory, each "Cancelled" = the page's Stop (one click, no question). They were stopped because they looked frozen:
- **O3286 / O3289 / O3291 (BTST quants)**: an adjustment joins a Signal with "minutes from entry > 18". A condition with a leg number is read minute by minute, and there the Signal had no name for the sweep → `Unsupported` → the whole search on Python (O3289: 6.7 % after 17 min).
  → a Signal inside such a condition is its own array read as 1 / 0: `kern.rs Node::Bit` (code 6), `core._case` (`sigs`, pointer = the Signal's condition), `sweep.py` names it `(1, cond, 0)`. `trade_ptrs` / `reads_all_day` include `sig_ptrs()`
  ("same output → skip" and the remembered trades depend on them).
- **O3237 (Q1797, "same timeframe 80 %")**: step 1 handed over a setting that broke the rule → every version refused, the count stood at 65,536 for ever. → `adjres.run`: `tf_ok(q)` guards every pick and the hand-over; `_explore_loop` stops after ≥ max(3000, 3 batches) versions with
  none allowed and says why ("every version was refused by your limits …"), the adjustments' own numbers are still searched.
- **Adjustment mutation fell back to Python** (its 300-sample check failed, so no wrong result came out): Rust did not know the timeframe rule (`AdjPlan.eval` now refuses first, `AdjMut.tf_ok_g`), and an adjustment's unchanged own condition was sent as "never true" (`encode`).
- **Page**: Stop asks first (`#opt-stop-pop`: Keep it running / Stop it `#opt-stop-ok`); it says whether the search can carry on later (`canPause`) or starts from the beginning. The step text says " · on the slower engine …" when a search is on Python (`auto.SLOW_TXT`).
- **Measured** (40,000 – 1 lakh settings): O3289's setup 46 s and O3291's 48 s on the live laptop Lens; O3237's 244 → 43 s, the same final answer.
- **Tests** (scratchpad `stop/`): `sig_cmp.py` (CASE a – f: Signals in adjustments / touched / leg-reading Exit when / formula + clock; every trade and the sweep's report = Python), `run_job.py` (a stopped job again), `run_ref.py` (REFUSE=1: all refused → ends in 9 s with the reason),
  `live_ui.py` (live page). Older gates on core 38: engine suites, `core_cmp`, `rep_cmp27`, `views_unit`, `gm_cmp27` (Q1839), `adjmut_same` / `adjmut_rust`. Known, the same on the image before: `better_unit` 2, `opt_unit` 1 (time limit), `core_cmp`'s last lines (the stub sets `core.LIB = None`).
- `corrfind` and `adjres` have no Pause (idea, not asked).

## 2026-12-30: mutation of leg-reading Exit rules on Rust · Lens Live, exits in the same second · the non-correlated finder v2 (core 40)
Owner: "Mutation is slow on quants like Q1843" · "Live trading, still unproven … what if multiple exit is triggered in same second .. which will place the exit order and which one get cancelled" ·
"speed up and make it better … find a uncorrelated quant … bring the new features of the mutation and optimization to the finder" · "I don't need to delete any quant research or optimization data".

**1 · The mutation of a quant whose Exit when reads a leg ("minutes from entry", profit %)** (core 39): `gmplan.py` refused such a quant → Python. Now a case's own Exit is built minute by minute
from its terms (`sweep.rs Mix`, `lc_gm_mix`, `GmPlan.leg_exit`). O3295's setup (Q1843): 97,831 settings in 25 s on the live laptop Lens (the whole 5 lakh was heading for over an hour). Rust = Python checked.

**2 · Lens Live — who exits when several exits come together (tested, true by design)**
- One exit per leg: the first trigger takes the leg (`busy`); any other finds it busy or gone and sends nothing.
- The broker's own resting stop / target is touched first → the broker's order does it; Lens waits about 3 s and exits itself only if it did not fill. A fill cancels the other resting order.
- Lens's exit comes first → it reads the broker's position, cancels the resting stop / target, counts what they filled meanwhile, then sends ONE limit exit for what is still held (the position is read again before each try).
- Exits before entries; sold legs before bought ones.
- **Four faults found and fixed** (`live/execute.py`, `live/orders.py`):
  1. a re-entry sent while the stopped leg was still going out (`_old_leg`, `engine_out`) — also hardens the "one missed re-entry": its cause was the TEST (it fed the computer's real clock); `live_exec_unit.py` now has a made-up clock (`WALL=sim|real|HH:MM`, `AT=stop`).
  2. slices of the target / stop filled during an exit were subtracted twice (`_protect_fill`, `twice`);
  3. one slice of a stop cancelled at the broker: the rest now goes out at once;
  4. "the other way" misread when three quants on one contract exit in the same second and one re-enters (`_other_way` waits while another leg of that contract is moving: `_moving`, `_asks`).
- By design: an entry decided while Lens is down is not taken late.
- Closed by hand while Lens is signed out: the broker's resting stop stays at the broker and can still fill → cancel it there too. Lens says "positions differ".
- **Tests**: `tests/live/world_named.py` (858 written cases: selling, several legs, overnight, MCX, 200 lots, every pair of exits in one second), `world.sh --named`, `--n 700 --seed 10030001` (mixed), swaps 300, plain days 500; `IMG=<image>` runs a copy on another image.

**3 · A search that hung for ever**: Python's `Pool.terminate()` waits for ever when a helper was killed (memory) while it held the queue's lock → `engine/cores.py shut()` everywhere a pool ends.

**4 · The non-correlated finder v2** (`corrfind.py`, core 40; result `corrfind.v = 2`, older results keep the old page `FinderReport`)
- **Search**: looks from different starting ideas on the quant's own legs (genetic mutation, "strong" score) → the best one made better in turns (tuning / new ideas / no fade / fewer trades). A step stays only when both quants TOGETHER are better. Final pick = the best of everything seen.
- **On Rust**: the correlation day by day and week by week, against up to 10 quants (`gm.rs corr_max`, `weekly`); a look never falls back to Python because the start has many trades (`val_begin` measures the start without the trade cap).
- **Trades**: at least 0.4 × your quant's (`TRADES`, `Beside.trades()`), or ± 20 % of a target; the searches themselves count only such quants (`min_trades` on the learned days), unless two looks found none.
- **Checks** (`worth()` → `checks`): moves on its own · profit · unseen days and no fade · trades · worst fall (≤ `DEEPER` 1.05 × yours) · Kelly · your own conditions · no bad year (worst year ≥ min(0, yours, −25 % of your quant's worst fall)).
- **The pick** (`_final`): the best number of everything seen; within `TIE` 0.01 the one with more profit and a higher Kelly on the days it may choose by. "Other quants" never offers one whose years after slippage add up to a loss (`_spent`).
- **Names** (`genmut.relabel`): tuning changed a period but kept the name ("RSI 21" with period 28). Names in Lens's own style now follow their numbers — in the finder and when any search's winner is saved as a quant (`POST /api/quants` with `fit_dates`); a person's own names are never touched.
- `summary.pick_holds` = the pick on the unseen days, for the list of optimizations (the summary itself belongs to the last search).
- **New in the setup**: What to aim for, conditions, goal targets, Remove the unseen fade, Pause / Resume, lists, the page-wide slippage switch.
- **Page** `finder.jsx FinderV2`: verdict + ✓/✗ → your quant, the new one, both together (losing weeks, chart side by side / one account, year by year) → other quants found → every setting of the last search → how it got there.
- **Before → after, 1 lakh** (same setups): Q742 (O1961, NIFTY CE, 0.2): ₹86,499 · Kelly 1.90 · fall ₹7,901 · unseen −₹5,346 · corr 0.31 → ₹90,698 · 3.14 · ₹2,223 · +₹18,148 · 0.04 (107 trades, 1 min 31 s) ·
  Q1842 (O3289, BANKNIFTY overnight, 0.3): ₹2.36 L · 3.35 · ₹13,499 · corr 0.33, 77 trades → ₹2,20,637 · 3.38 · ₹8,658 · 0.28, 144 trades (1 min 58 s) · Q437 against "My portfolio" (O1622, 0.3): hung for ever → ₹1,29,956 · 2.15 · ₹3,111 · 0.22, 264 trades (2 min 12 s).
  "Before" ran in a test box with 5 cores, "after" on the real engine with 16 cores (memory peak 7 – 9 of 15 GB), so compare the quants, not the times. The same job gives the same answer again.
- **Tests** (scratchpad `stop/`): `cf_run.py` (JOB=1961|3289|1622), `racecmp.py`, `cflive.py` (through the API: straight / pause twice; the resumed run gives the same result as the straight one), `cf_ui.py`, `cf_setup.py` (browser: result, old result, setup, phone, dark).
- The early stop (`LENS_GM_RACE`) on or off: only the counts and the relative `fit` numbers differ, never the pick.

## 2026-12-31: an index has no volume · the time window of overnight quants in Quantman (Q1888, Q1874) — core 41, guide v13
Owner: "do the changes in the lens properly … use proper equity and future … make sure it will not happen again"; then Q1874: "completely getting the different output, why?".

**1 · Volume only from the future on an index** (`engine/volsrc.py`)
- Fyers' index has a volume number only since 1 Jul 2025 (0 before) and Quantman has none. Before, `_mfi` answered 100 for "no volume" → conditions true or false for years by accident.
- MFI / OBV: no volume in the window = NO VALUE (`indicators._mfi`, `_obv`, `indv.rs` code 24). VWAP already did.
- `volsrc.fix(s)` moves MFI / OBV / VWAP (and a candle's volume, on its own copy `<id>_vol`) of NIFTY / BANKNIFTY / SENSEX to the future. Used by: `quant_new`, `quant_edit`, import, the agent, the searches' own ideas (`genmut`, `adjres`, `auto`, `tpl`).
  Stocks and commodities have real volume: unchanged. The near future has volume on 99 – 100 % of the minutes in every year.
- A search started from an old quant that reads the index's volume is refused in plain words (`main._vol_ok`): Copy and edit → run the copy → search from the copy. Old quants and results are never changed; an old LIVE deployment is not blocked.
- Builder: for these three the index is not offered (`#ind-volfut`); Copy and edit moves them by itself.
- Affected quants of the owner: 536, 1863 – 1868, 1873, 1874, 1885 – 1888.

**2 · "Copy for Claude": short names** (≤ 20 characters + a letter; long names gave Quantman's error 9999), whole-number lengths, a red STOP box for index volume.

**3 · Q1874: Quantman 3,767 trades ₹1,96,473, Lens 157 trades ₹3,81,862 — the hand-over lost the time window**
- Lens enters only 15:17 – 15:24. In Quantman a POSITIONAL strategy has NO "Trade During" (only Intraday has) → Quantman traded all day: 3,717 of 3,767 trades outside the window, the 10 a day used up by the morning.
- Now (`quantman.jsx qubitPlan`): a positional quant's window = Time Of Day rows at the end of Entry When — start − 15 s (Is Above 15:16:45) and the last entry minute + 1 s (Is Below 15:23:01; Lens's last entry is end − 1 minute). The expiry-day time goes to "On Expiry Day Force Exit At".
  `QF.check()` answers "STOP — do NOT submit" when Positional or a time row is missing. Had this fault: 557, 1839, 1841, 1842, 1862 – 1868, 1874.
- "Minutes after entry" was handed over a minute early: Lens's 1 minute = 120 s on Quantman's clock ("Is Above 119 seconds"). First exits of 186 days: 117 → 128 the same minute.
- **Quantman's rule seen here (NOT in the engine, asked)**: Exit when is already read at the first price of the entry minute (:14). True at the entry → sold at once: 143 of 145 days; not true → 2 of 225. Lens reads it a minute later.
  Then Quantman buys again at :29 / :44 … (that minute's high / low price), so a quant whose entry and exit are true together makes thousands of 15-second trades. Inside Q1874's own window it is true at 0 of 141 entries: no effect there.
- Lens with Quantman's faulty set-up (no window): 2,645 trades, Kelly 0.80, fall ₹46,280 — so the window is what makes the quant. With the window and no index volume: 141 trades, ₹3,35,140; MFI on the future: 142, ₹3,34,035 (after 0.5 % slippage ₹3,16,568, Kelly 3.63).
- Corrected copies (old → new, before slippage): 1874 157 trades ₹3,81,863 → Q1889 142 · ₹3,34,035 · Kelly 4.22 · 1864 ₹4,37,676 → Q1893 138 · ₹3,60,564 · 4.08 · 1873 ₹6,35,331 → Q1891 179 · ₹5,85,134 · 3.67 · 1888 ₹6,65,145 → Q1890 195 · ₹4,82,934 · 2.24. After 0.5 % slippage: Q1889 ₹3,16,568 / 3.63, Q1893 ₹3,30,648 / 3.44, both positive every year.
  Q1891's Exit when is already true at 117 of 179 entries → Quantman would sell those at once; Q1889, Q1890, Q1893: 0.
- Tests (scratchpad `q1874/`): `cmp2.py`, `cmp3.py`, `var.py`, `both.py`, `adjt.py`; `q1888/pos.jsx` (all 382 quants: 26 positional, 0 wrong), `mockrun2.py`.

**4 · Q1873 (PE "Overnight" copy): most of its profit is not real** (measured only, nothing changed)
- A search replaced its entry: it buys at 09:16 after a gap (104 of 180), often sells at 09:17 — no longer an overnight quant. The name stayed.
- 37 of 180 trades were bought at the option's last price of an EARLIER day (it had not traded yet that morning; `sim.with_carry`, Quantman's own rule of round 48): ₹3,62,204 of its ₹6,35,331. At the first real price ₹2,21,053 of that is gone (9 Mar 2026: bought ₹445, really opened at ₹1,130).
- Its Exit when is already true at 117 of 179 entries (Q1891) → Quantman would sell those at once.
- All 346 quants (scratchpad `q1873/scan.py`): 68 have such trades; the false gain is over 20 % of the profit in 9; the "Bn Ce" family (Q737 …) ₹55,080 of ~₹4 L. Clean (0): 1839, 1840, 1842, 1889, 1890, 1893.
- OPEN (asked): leave trades bought at an old day's price out of results and searches, like illiquid trades.

## 2026-12-31 (later): the backtest walks a minute in Quantman's four steps — core 42 (laptop only)
Owner: "i want the lens must work similar like the quantman … backtest as well, and all the mutations and permutations". Found by comparing 22 quants with their Quantman exports leg by leg (3,874 legs; same = entry minute, strike, both prices, exit day).

**Quantman's minute = 4 steps**: first price (:14) → along the index the high (:29) → the low (:44), a PE the other way round → the close (:00). One order a step. At the first three steps an indicator has the value of the last CLOSED minute.
1. **A candle inside a Math formula** (its last completed value): a 3-minute candle in a formula keeps the last finished candle until the next one closes (output `close~`, `strategy.normalize` walk → `indicators._compute`, `optind`). Compared directly it still counts only on its close.
2. **After an entry the next step already reads Exit when** and the adjustments that only close legs (`Run.early`). After an exit inside a minute a new entry may come at the next step, its strike picked at that step's prices (`next_step`, `open_leg` / `pick_contract` code 2 + step).
3. **A leg an adjustment opens** fills at the next minute's first price (Quantman "Next Minute Start"), and the closing adjustments are read one step later.
4. **A touched adjustment** (quick exit) is read at the first price, then at the low / high, then at the close with that close's indicators. A condition already true at the first price fills there, not at the low.
- **Where**: `sim.py` (`TICKS`, `Run.ticks` = backtest filled at the signal; reference `manage_py`), Rust `kern.rs` (`early`, `cond_step`, `comes_back`, `next_step`, `lc_manage(step0, ticks, start)`, leg field 35 `XT` = the step it closed at, `LF` 36, header field 13), `pick.rs` / `nat.rs` / `bits.rs` (the at code 0 close · 1 first price · 2 + step). A remembered trade keeps its next step (`Path.nt`).
- **LIVE IS NOT CHANGED**: with `Run(live=…)` the steps are off (the owner's live rules: Exit when and Quick exit wait for the minute's close). `live/engine.minute_run` = the same for the replay gate. Rule 1 is in the indicators, so it DOES reach live quants with a 3-minute-or-longer candle in a formula at the next live deploy.
- `LENS_TICKS=0` = the rules before (tests only). Old results are never recalculated; Copy and edit → run gives the new rules. A paused search resumed now would mix old and new numbers (O3225): start it fresh.
- **Result**: same legs 2,597 → 2,983 of 3,874; the same entry 3,284 → 3,507. Q1893: 46 → 315 of its 468. Q353 154 → 186, Q648 173 → 232, Q737 276 → 288, Q795 126 → 194; 16 quants unchanged. Q193 went down 240 → 186: its export was made with the adjustment timing "Immediate", Lens follows "Next Minute Start" (profit still ₹2,63,661 against ₹2,63,950).
- **Still different, on purpose**: ADX read at 09:16:00 (seen in Q1893 only, so no rule made of it); strikes that had not traded that day; index data a few paise apart at a threshold.
- **"1 hour after 3 pm" = 4 pm in both**: minutes after entry count clock time, also over the night (`clock_gap`); the hand-over writes the one-minute offset (guide v13).
- **Copies on the new rules** (owner's account): Q1904 (of Q1889), Q1905 (of Q1893). Most of their trades start and end inside one minute (Q1905: 264 of 372, together −₹25,816; the other 108 made ₹3,60,588; after 0.5 % slippage a side the whole quant ₹2,80,837 — Q1904: 279 of 391, −₹28,520; the other 112 ₹2,17,952; after slippage ₹1,44,815); a search that finds an entry and an exit true together makes such quants.
- **Speed**: the same for a simple quant (5,100 candidates a second); about a quarter slower where a quant now trades many times a day (Q737 583 → 424).
- **Tests** (scratchpad): `bench/all42.sh` (22 quants against Quantman), `bench/eq.py` + `eqm.py` (Rust = Python: 9 quants and crude oil × 8 variants, full run · native legs · callback), `gm_cmp27.py`, `sw42.py`, `adj42.py` (mutation, optimizer grid, adjustment mutation = plain backtests on quants that trade inside a minute),
  `mut42.py` (a whole mutation, shortcuts on / off: the same winner, verified), `pick42.py` (1.6 million picks), `gates27.sh` units, `core_cmp_g.py`; live: 1,500 order cases, 300 made-up days, `positional_replay`, `entry59_*`, `quick_exit_unit` (updated: first price), all pass.
  Known, as before this change: `better_unit` 2 and `opt_unit` 1 fail on the old engine too (those tests are out of date).
- Back: image `lens-api:before42`.

## 2026-12-31 (evening): only what Quantman has, on the index and its future — core 43 (laptop only)
Owner: "I need my NIFTY PE, ON CE, ON PE must work in Quantman … check every indicator and its way of work, future or option … you always use only the spot, you can also use the future and combined, whichever brings the better output — add this to all the optimizations … restrict first … if the stock or commodity only has the future, use the future alone".

**Quantman facts measured on the owner's own trade lists**
- **Its Stochastic smooths %K over 3 candles** (its form has no field for it). Smoothing 1 / 2 / 3 / 4 / 5 on 5 quants: 3 is best on every one (hand-made NIFTY CE quant Q216: same entry 70 · 73 · **77** · 74 · 73 of 79 — this was the open 3-minute Stochastic question of round 54). `lines.K_SMOOTH`, the catalogue's default (was 1), `qubit_ok`, the templates, the guide text.
- **A held overnight trade is read at the new day's first price (09:15:14)**: Exit when and the closing adjustments with yesterday's last closed minute's indicators, the clock 09:15:00 (core 43; `Run.held_step`, `strategy._open_candles`, a day's last minute i = d·N − 1 of a condition array holds that reading; only with `signal_0915`, positional, backtest — live unchanged). 16 of 16 exits at 09:15:14 of the owner's copy-1 export.
- Open, NOT built: at the 09:15 close "ADX 14 (30 min) is below 37" behaves as true (one quant family only). Test in Quantman: BANKNIFTY, only entry "ADX 14 (30 minutes) Is Below 2", trade from 09:16 — buys every morning at 09:16 = proven.

**`engine/lines.py`** (read its header): `available` / `choose` / `why_not_fut` (NIFTY and BANKNIFTY futures complete from 10 Oct 2018, SENSEX from 15 Dec 2023, + 40 days of history; a commodity = its near future), `job["lines"]` (main `_lines_of`, OptIn / AgentIn `lines` both | spot | fut, GET /api/lines).
- **A search made before this has no `lines`: its gene pool, ready-made checks and tuned numbers are exactly the old ones** (paused O2017 / O2066 go on as they began; checked: the same journey on both images).
- With `lines`: genes, filters, exits, setups, the adjustment research, the non-correlated finder and the template maker read each line ("Future · …", "— on the future"), plus "Future above the index %"; `quantman()` drops what Quantman lacks (Momentum, OBV, a Stochastic not over 3, a VWAP on longer candles, previous value > 5, yesterday > 1 day, ATR not Wilder); `tunable()` never tunes a VWAP's interval or the Stochastic's smoothing; `Smart._move_lines` tries the quant's own indicators on the other line (all, entry, exit, each alone) in round 1 and in the mutation's final tuning.
- "I choose the numbers" is not changed: it tries only the numbers ticked.
**Screens**: "Read prices from" (LinePick, second.jsx) in the Optimizer and the LENS Agent; the badge "Works in Quantman / N parts differ in Quantman" (`quantmanDiffs`, quantman.jsx) on the quant page, Optimizer and builder, with **Match Quantman** in the builder (`quantmanFix`); Momentum / OBV no longer offered for a new indicator; a commodity's Field goes to Quantman as Future.
**Owner's 405 quants**: 147 have a part that differs (Stochastic smoothing 1 / 2 / 4, the 09:16 first candle, index volume, ATR by simple average …). Nothing stored was changed.
**Tests** (scratchpad): `gl1.py` + `qmc/aud2.mjs` (12,512 ideas on every line → 0 that Quantman cannot take), `gm_cmp43.py` / `adj42.py` with lines (Rust = Python), `mut44.py` (old job: the same journey; index against future against both), `bench/` (smoothing 1 – 5), units pair49 / qm_rules (a day's last minute left out).
**Index only against index + future** (mutation, 40,000 tests, 3 random starts each; average unseen profit): overnight PE ₹13,401 → ₹16,411, BANKNIFTY PE ₹19,185 → ₹24,552, BANKNIFTY CE ₹26,512 → ₹14,270 — two better, one worse, about equal in all; robustness 81 → 83. So "both" is the default and the choice stays on the page. NIFTY PE Q1900 (7 years) needs more than a 4 GB test container with both lines.
**A blank page, caught at the install (31 Dec, ~2 minutes, old pages put back at once):** quantman.jsx used `Info` without importing it — the page build does not notice. `frontend/check-names.cjs` now runs inside `npm run build` (and the image build): any name used but not defined or imported in `src/` stops the build. After every page change open the quant page, the builder and the Optimizer in a browser BEFORE the image becomes `latest` (run it beside Lens on port 8099, network lens_default).
Installed on the laptop 31 Dec 11:00 (lens-api, engine, worker, web; not lens-live). Back: image `lens-api:before43`, `lens-web:before43`.

## 2026-12-31 (night): live trading in every trade shape · the "Complete test" of a broker account (laptop only)
Owner: "CE, PE, bidirectional, legs, re-entry legs, buy after selling to reduce the margin, multiple legs at the same time, BTST, overnight … it must survive every situation in the fake broker … and I need the complete test button broker wise for the real test … use minimal capital … mention how much capital".

**Faults found and fixed in Lens Live** (each found by a made-up case; reach the server only with a deploy AND a live restart)
1. **A bought cover was sold back before the sold leg it covers** (Stop, square off, a failed entry, a restart, the exit): the broker then wants the full margin of a naked sold option. Now: in = bought first, out = sold first (`brokers/base.covers`: same underlying, same CE / PE; `execute._sold_first`, `_after_sold`, `flatten.close_all`). A cover whose sold leg cannot be closed STAYS and Lens says why.
2. A cover leg closed by the quant while the sold one stays: 3 margin refusals stopped the whole account. Now it waits (`after` / `short`), such refusals do not count (`orders.SHORT`, `Desk.covered`).
3. After the day's max loss a stopped-out sold leg was sold once more, alone, in the same step. An exit decided in a step cancels that step's entry.
4. A partly filled cover followed by the full sold quantity: the sold leg is cut to what is covered (`_cover_part`).
5. **The same leg sold twice** (world case 10060152): entries at :59 + an adjustment that opens a leg + a stop touched in that minute's last second with a re-entry. A leg is known by its PLACE in the trade; the re-entry took the place of the leg already sent. `paper.Deployment.keep_places`: the legs sent at :59 keep the first places of their minute, `order` / `ticks_of` give the watcher's events to the right leg (`_run` runs once more after a restart when needed). `places_unit.py`.
   With it: an adjustment that reads a leg's OWN numbers is not sent at :59 any more (`own_reading`): its answer can change in the last second, then no later run knew the leg. It goes at :00.
6. **Stop pressed in the seconds the legs go in** (world case 20140449): the sold leg that filled in that very second was not in the list to close — its cover went first (refused for margin) and it stayed open until the next step (~40 s). `paper.commands` now also closes the legs whose entry is on its way, and `_enter_trade` sends no further leg once Stop is pressed.
7. **The same exit sent twice** (20102822): Stop while signed out, a rebuild of the quant, then the sign-in — the exit that waited for the old copy (`Desk.waiting`) went out beside the new copy's. `recover` drops the old one and lets an exit at work finish first. + Square off while the order book is still unread after a restart says "try again" (it said "nothing held").
8. **A restart while several legs go out** (30002494): only an exit that waited was remembered (`held` → `due`), not one at work or to be tried again — the covers went before their sold legs. `Exec._due`; the record is written when an exit begins.
9. **A restart after a trade whose number was used before** (30010332): a trade not taken gives its number to the next one; its old exit orders in the book were read as an interrupted exit of the OPEN trade, and its bought legs were sent out. `recover` looks at the exit orders of this entry only (`gen(r) == top`).
10. The broker account removed from Lens in the moment after an entry, the service just down (30010427): nothing was said. `notify.entered_open` (the day's log) → "check the broker".
11. **"Read" before it was read** (30021770, 30021916, 20120586): after a sign-in or a restart `recover` cleared `unread` before the first leg was in `real`. A Stop in that half second sent the bought legs before the sold ones; a new trade went in on top of one still held. Now `unread` stays until the last leg (`recover` → `_recover`, `_reading`; `on_step` waits ≤ 5 s for it).
12. **A leg the engine has already closed was entered** (30010902): a pair decided just before a restart, one leg squared off in Lens meanwhile → only the sold leg went out. `on_step`: `gone` also takes `engine_closed` legs.
13. **The sold leg's stop touched, then a restart** (30102788): until the first step the engine has not run, so `_sold_first` did not know that leg was going out; its cover was sent first. It now reads the day's log too (`d_out`) while `recovered` is set.
14. **A paused quant's re-entry was watched by nobody** (10100644, 1 Jan 2027): paused = no new trade, but the open trade's re-entry / adjustment leg still goes in. `paper.Deployment.arm` left such a leg out of the tick watcher: its stop rested at the broker, its target and its trailing stop were not followed until the quant ran again. Now only a whole TRADE begun after the pause is left out.
- After a restart Lens reads the broker's order book at second 45 of the minute: until then only the stop orders resting at the broker protect a position. A position closed by hand in that time needs its stop order cancelled by hand too (10090326).
- Cannot be prevented, always said in an alert: a close by hand in the same instant as Lens's own exit, or while Lens is off (the stop still resting at the broker fills after it).

**The fake world** (`tests/live/world.py`): margin model (`hedged`, naked sold legs refused), HEDGE cases (seed 20,000,000 +), 630 written shape cases (`world_named.shapes`: 15 shapes × 21 situations × NSE / MCX; 1,488 written cases in all). Checker: compares a stop with the level Lens watches (from the traded price). RUSH cases (seed 30,000,000 +, `rushed`): the option shapes with Stop / Square off / Pause / edit / restart / Stop all orders / sign-out / a fault within −1.5 … +6 s of an entry or exit (the code before 6 and 7: 3 of the first 280 wrong; after: 0). A hand close + Lens's stop in the same second + a restart within 3 s counts as "must be SAID" (10061056, 10061975).

**Complete test** (Brokers → an account → **Complete test**; `live/fulltest.py`, routes `…/livetest/needs`, `…/livetest`): real orders, 1 lot, the cheapest contracts, through the SAME `execute.Exec` + `orders.Desk` as a live quant.
- Parts: bought options (CE · PE whose stop really fills + re-entry · CE + PE together with a restart · closed outside Lens) · a sold option with its cover · four legs together · over the night, and the next day **Finish the overnight test**. NIFTY or Crude Oil Mini.
- Money, before it starts (Noren's own calculator `SpanCalc`, else an estimate; needed once, not added up). Estimates of 31 Dec 2026: NIFTY ₹500 – 1,500 · ₹45,000 – 50,000 · ₹90,000 – 1,00,000 · ₹250 – 750. Crude Oil Mini covered ₹5,000, four legs ₹10,000 (a broker may give less margin benefit). A part without enough money is left out and says so.
- Safety: typed REAL, signed in today, market open with ≥ 15 minutes left, one at a time, 8 order actions a second for all of it, a pause when Lens's own limit of new orders a minute is near (`room`), Stop closes everything, a last clean-up reads the broker. `deploy.sh` waits (≤ 10 minutes) while a real test runs — a restart of lens-api would cut it off.
- It must run on the SERVER (its address is registered with the broker). I never press it.
- Tests: `fulltest_unit.py` (9 cases; runner scratchpad `ft.sh`), scratchpad `lv/ft_route.py` (the whole test through the API with a stand-in broker, incl. the next day), `lv/ft_ui.py` (page, phone, dark), `lv/ft_api.py` (another person's account, no sign-in, another market → refused).

**Results** (fake broker): with faults 1 – 12 fixed, 8,988 cases: written 1,488 / 1,488 · hedge 2,500 / 2,500 · swaps 500 / 500 · base 500 / 500 · rush 2,999 / 3,000 (30102788 → fault 13, fixed) · mix 999 / 1,000 (10090326: the test's own sum, corrected). With all 13 fixed: the failed cases replayed pass, 1,500 cases (rush, hedge, written: the first 500 each) 0 wrong, the 11 older sets and the 9 Complete test cases pass. The full repeat with all 13 (8,488 cases, scratchpad `lv/long.sh`) had NOT run yet on 1 Jan 2027 00:10 — it waits for the charger. Installed on the laptop 1 Jan 2027 00:07 (lens-api).
- The long repeat of 1 Jan 2027 (8,488 cases): 8,012 passed, 1 real fault (14, fixed). 475 cases (19 groups of 25) never ran to their end because the guard paused them while the owner had a job: repeated with the fix: all pass. With 1,100 new made-up days and every written case: 3,041 of 3,042; the one ("stopped out just before the exit signal, entered again · NSE sell") was the test's own jump, too close to the stop — corrected, passes. New check `Watch.unwatched`, every half second: a held leg's stop, target and trail is at the broker or watched (fails on the code before fault 14, passes after).
- `fulltest_unit.py` does not depend on the time of day any more (its market is always open): run after 15:30 the overnight case failed, because Lens rightly places a held trade's stop only in market hours. "Finish the overnight test" no longer says "nothing left at the broker" (`_Exec._drop_carry`).
- Test runs beside the owner's jobs: `lv/guard.sh` pauses the test containers while a job runs (31 Dec: the tests took ~13 of 16 cores and the owner's mutation O3408 crawled; 48,000 → 5,79,000 settings a minute once stopped).

## 2027-01-01: the Queue — "Add to queue?" and the page that follows every search (laptop only)
Owner: "the current one optimization or mutation is run by the engine … if something is already running and I add another one, ask: cancel or add to the queue … once the existing one is completed the next … a sub-app to monitor the whole queue, what is completed, a link to each result page … with the best user interface, not the old-school one".

- **One rule, one place** (`app/jobqueue.py gate`, called right before each of the five INSERTs of a search and by Resume): nothing of this person's running → go; else HTTP 409, detail `{code: "queue", now, waiting, place}`; the SAME request with `?queue=1` (`current()` → `u["queue"]`) is stored as queued. 25 waiting per person (`QUEUE_MAX`). "One search at a time" (429) is gone. Answers carry `queued` (0 = started).
- **Order**: `bt_runs.qpos` (null = the run's own id), `coalesce(qpos, id), id`. `POST /api/queue/order {ids}` only deals out the places these searches already had: another person's stay where they are. A resumed one goes to the end (`last_place`).
- **Engine** (`runner.main`): all waiting backtests as before + only the FIRST waiting search, when none runs → the next one starts ~1 s after the one before. A queue survives a restart (rows in the database).
- **Counting**: searches that wait do not count as open jobs (`OPEN_SQL`), so a long queue never blocks a backtest. A new "open jobs" count must use it.
- **API** (permission `queue:view`, module `queue`; given once to every role with quants:view, flag `queue_v1`): `GET /api/queue` (running · waiting with "starts" · paused), `/count` (menu badge, every 10 s), `/done` (show = all | better | none | stopped, q, before). `bt_runs.brief` = the result in a few numbers, kept beside it: reading 355 results of 2 – 3 MB takes ~10 s, so `fill_briefs` does 40 a call until all have it (the results are never changed).
- **Times**: `pace` / `takes` = the middle of the person's last 9 finished of that kind within ¼ – 4× of the size; "about" everywhere.
- **Pages** (`queue.jsx`): every start goes through `startJob(path, json)` (Optimizer, Resume, LENS Agent, the portfolio's research) — null = Cancel; `QueueHost` = the pop-up + the "Added to the queue — number n" note; after adding, the person stays on the page. `/queue`: running (ring, live message, time, Open / Pause / Stop), Up next (drag, arrows, Run next, remove), Paused, Completed (profit · worst fall · Kelly against the quant now, link to the result). A NEW way to start a search must use `startJob` and `gate`.
- Tests: scratchpad `q/unit.py` (17, in a transaction that is undone), `q/api.py` (22: three real mutations start by themselves in the chosen order), `q/ui.py` (21, browser: pop-up, drag, phone, dark), `q/access.py` (7).

## 2027-01-01 (later): Upstox, the third data vendor · an on / off switch for every vendor (core 44, laptop only)
Owner: "add Upstox as the 3rd data vendor … keep Dhan … a switch for every data vendor in the Data login page … once the Dhan subscription closes I can turn it off … still use Dhan for history if needed … test every case". (Replaces the 2026-12-10 and 2026-12-15 Upstox notes above.)

- **Vendor numbers**: 0 Fyers · 1 Dhan · 2 merged · 3 Upstox · 4 Python's decision bars. Merged: the main vendor first, then the others in order; a later vendor's tick is taken only when every earlier one never ticked or was silent > 3 s on that instrument.
- **Switch** (`app/vendors.py`): off = `mode` 'paused', `mode_on` keeps the mode before. Off = no live prices, renewals or reminders; sign-in, stored data and history jobs by hand stay. Main vendor off → the next usable one takes over; none usable → `vendors.Confirm` (409 `{code: "confirm"}`, send again with `sure: true`; Hyperplane's `_lens` turns it into `{"confirm": text}`). The first good Upstox sign-in switches Upstox on by itself, only while `mode_on` is NULL.
- **Sign-in** (`app/upstox.py`): the 1-year Analytics token (read-only, recommended) or the daily OAuth (ends 03:30). Live: `live/feeds/upstox_feed.py` (one-time wss address, protobuf decoded in Rust `core/src/live.rs`), `live/feeds/signin.py`; free limits: Full 2,000 alone, 1,500 beside Greeks.
- **History** (`app/upfill.py`, jobs `upstox_check` / `upstox_fill`, neither needs Fyers): only contracts that still trade. A script is filled only when EVERY missing day can be completed; else left for Fyers with the reason. First the comparison with stored prices (98 % equal, kept 30 days). Stored minutes are never replaced; Fyers' later rows win. A commodity only to the last finished day. Free Upstox cannot fill 12 – 31 Dec 2026 for 248 of 250 scripts.
- **Pages**: Lens `datalogin.jsx` (three cards with a switch, Make main, the Upstox sign-in); `live.jsx` a column per vendor in use. Hyperplane `fyerslab.jsx` `VendorBar`, `UpstoxAdmin` (Connection · Usage & limits · Fill the gaps), Live feeds and reliability charts for three vendors. Routes: `/api/datalogin/vendor/{v}`, `/api/datalogin/upstox/{action}`; `/internal/admin/vendors…`, `/internal/admin/upstox…`.
- `lab.live_contracts`: the public contract file of an exchange is downloaded once per 30 minutes (was once per script).
- **Tests** (pretend Upstox `tests/live/upstox_stand.py`; no real account): `upstox_unit`, `upstox_feed_unit` 56, `vendors_unit` 47, `upfill_unit a | b | c` 26 · 20 · 15 (c = Gold Mini + everything through the worker), named live cases 1,492 / 1,492, Fyers + Upstox 60 / 60, all three 60 / 60, chaos 1,500 / 1,500, every older live suite. Real public lists (read-only): 1,046 of 1,046 stored contracts found. Browser: both pages, phone, dark.
- **NOT proven until a real sign-in**: that the 1-year token may open the live feed, and that Upstox counts volume in shares like Fyers (the comparison and Live feeds show it).

## 2027-01-01 (evening): Quantman's strike on a gap morning · "Last N candles" without the current one (Q1940) — core 45, laptop only
Owner: "again the issue with the output of the PE overnight … more than 2 lakhs different" (Q1940: Lens ₹6,79,203, Qubit ₹3,94,178). Two general rules, each measured on every Quantman export here (26 quants, 2,189 premium entries), not on this quant alone.

1. **A premium's strike is counted from the cheap end** (`sim.by_premium`, `pick.rs by_premium`): from the far out-of-the-money strikes towards the dear ones, stop at the first strike costing ₹X or more; above = it, below = the one before, nearest = the closer of the two. Before, it was counted from the ATM.
   - Why it matters: on a gap morning the strikes near the money have not traded yet and carry yesterday's far lower price (`with_carry`, unchanged). Lens bought those and sold at the real price. ₹2,25,000 of the ₹2,85,000 was this.
   - Right strike in the first two minutes: CE 214 → 222 of 231, PE 53 → 70 of 88; the rest of the day 1,850 of 1,870 both ways (with every strike traded the two ways agree).
   - Tried and worse: the nearest overall, a binary search, prices older than one day, a limited chain.
2. **"Last N candles" = the N candles BEFORE the one that just closed** (`indicators._lastn`, `indv.rs` kind 26; warm-up + 1, also `builder.jsx`; the formulas lastn15 / 30 / 60). Identical trades: Q1893 315 → 332, its family 81 → 92 of 110, Q1940 58 → 79. Seen on 1- and 3-minute candles.
- **Result**: Q1942 (the copy of Q1940) 127 trades, ₹4,27,154, max drawdown ₹2,631; 11 trades still start at an earlier day's price, worth ₹26,000 (Q1873's family: most of the profit before). The 22 quants: identical legs 2,983 → 3,011, none worse. Q185's profit moved away from Quantman (₹2,62,762 → ₹2,54,884, Quantman ₹2,65,218) although 6 more trades are identical.
- **Still different in Q1940** (₹33,000): 24 Feb 2022 alone ₹26,000 (Quantman's exit at 11:37; our exit number is not near its level then — no cause found), 28 Sep 2026 ₹8,756 (Lens only), and March 2020 strikes Fyers never stored (15500 PE).
- **Reaches live** at the next live deploy (the strike pick and the indicator are shared). Old results are never recalculated: Copy and edit → run. 83 of the owner's quants hold a "Last N candles". A paused search resumed now would mix old and new numbers: start it fresh.
- **Tests** (scratchpad): `bench/stale.py`, `dump.py`, `hyp.py` (the strike ways side by side), `left.py TAG QUANT` (what still differs), `all42.sh`; Rust = Python: `pick42.py` (2.4 million picks), `indv_cmp.py` (12,400 outputs), `eq.py`, `gm_cmp43.py`, `sw42.py`; units engine / fill / first / qm_rules; live `run` 1,500, `world` 200, quick_exit, entry59, exec_ticks, livetest.
- Back: images `lens-api:before47`, `lens-web:before47`.

## 2027-01-01 (night): Quantman's second leg, "Immediate" adjustments, no old-price trades in the numbers, the fall with trades open — core 46, laptop only
Owner: "understand all the patterns from Qubit, implement the same in Lens" · "must work in backtest like Quantman: entry, exit, strike chooser" · "no fake profits, no fake lesser drawdowns".

1. **A closing adjustment is read one step after a leg closed inside the minute** (Quantman's Quick Adjustments "On LossExit / ProfitExit, CloseLeg n"): the second leg closes one of the four steps later, at that step's price (60 of 60 in Q352 / Q354). `sim.manage_py` after `stops`, `kern.rs step_after`.
2. **`options.adjust_at`**: "next" (default = Quantman's "Next Minute Start") | "immediate" (a new leg opens at the signal's price). Builder `#b-adjat` (only when an adjustment opens a leg), View details, the Quantman hand-over (Advanced Options).
3. A stop / target already passed at the minute's first price closes at step 0 (:14).
4. **Old-price trades** (`sim.old_price`, `kern.rs old_price`; leg flag `old`, the trade counts as `illiquid`): with fills at the signal, a leg bought at an earlier day's price while the contract had not traded yet that day and that price was not there in the entry minute. Quantman counts such a trade; nobody could make it. Left out of every number and every search; the result page's tick box "Include trades that could not be filled" brings them back = Quantman's count. Never in Lens Live. Q1942: 11 trades, ₹63,512, and the worst fall was ₹2,631 with them, ₹4,480 without. Q737: 24 trades, ₹79,136; Q185: 11, ₹32,001. The other 25 sample quants: none.
5. **`open_drawdown`** (`stats.js`, the Max drawdown card): from the highest closed profit to the worst moment while a trade was open. Display only; the searches' goal is still the closed-trade fall. Counted over the same trades minute by minute, Lens and Quantman give the same number (₹42,963 within the trade of 4 June 2024 in the PE overnight file, its own profit given back included).

- **Setting, not engine**: Q352 – 355 have "Trade During 09:16 – 15:14" in Quantman; the Lens copies had end 15:15 + an adjustment "Square off 15:14". Right = end 15:14 without that adjustment. Q193, 648, 795, 1826, 1827 really have the 15:14 adjustment in Quantman.
- **Identical legs** before → after: Q352 157 → 192, Q353 186 → 206, Q354 205 → 255, Q355 116 → 131, Q193 186 → 240; no other sample worse.
- **No further general rule found.** What is left: Quantman prices where Fyers has no trade, paise at a minute's first price, thresholds, no Lens options before Oct 2019. Q737's 85 Lens-only reversal legs: an always-true row in Adjustment 2, for the owner to test in Quantman. Tried and wrong: the ATM strike from the new minute's first index price.
- **Owner's folder "Like Qubit · 1 Jan 2027" (184)**: Q1943 – Q1988, fresh copies of 23 overnight quants + Q352 – 355 + Q193; the old ones are untouched. SENSEX's lot is 25 since this round (Fyers' list; was 20): its copies show 25 % more for that reason.
- Checks: Rust = Python `eq.py` 56 variants (incl. immediate, two legs), `gm_cmp43` and `sw42` (one leg and adjustments), `pick42`, `indv_cmp`; 10 unit files (168); live `run` 1,500, `world` 200, quick_exit, entry59, exec_ticks, livetest; browser `stop/c46_ui.py`.
- Back: images `lens-api:before48`, `lens-web:before48`.

## 2027-01-01 (last): Delta Exchange India — data, backtests, live trading · a leg linked to another leg's closing
Owner: "the perpetual futures … US stocks all, commodity all, crypto only the most traded … options the daily expiry alone … one more tab for Delta Exchange … same engine, don't create a new one … keep the MCX commodity and the Delta commodity different".

**The day** (`session.DELTA`, owner's choice): 17:30 … 17:29 IST, 1,440 minutes, every day of the year, named by the date it ENDS = the expiry of its daily option. CPR, yesterday and the week use these days (Delta's own chart starts its day at 05:30, so its daily numbers differ a little). Helpers `of / day_of / date_at / at / hhmm / market / is_delta`: never write 375 or 09:15 for a script again.
**Scripts**: `lens_scripts.grp = 'delta'`, always `…USD` (`builder.isDelta`). Price line = the spot index, future = the perpetual (expiry 2099-12-31, written "SOLUSD perpetual"), options = the one expiring at the day's end (BTC, ETH; from 1 Jan 2025; stored ±8 strikes). Perpetual quants are positional; option quants intraday, closed a few minutes before 17:30.
**Money**: prices in dollars, results in rupees. A lot = contract value × the fixed rate (`delta_settings.usd_inr`, 85, editable). `inbox.price / qty_txt / unit` write prices ($), contracts and rupees per contract.
**Costs**: fee + the usual price gap per script are always counted (`delta.cost_pct`); the 8-hourly funding is NOT. Scalper offer (no closing fee within 30 min BTC / ETH, 15 min others) needs opting in at Delta and is not assumed.
**Data** (`app/delta.py`, worker job `delta_load`): public candles, no key; goes on where it stopped; daily after 17:30. A minute an option did not trade takes Delta's mark price. Live minutes = Delta's candles (volume equal; a trade on the minute's edge can move one price by 0.01 %).
**Live**: the SAME service in its own container **lens-delta** (`LIVE_MARKET=delta` → `hours.DELTA`, `paper.MINE` splits the deployments; 768 MB, 0.5 CPU), so Delta never touches the Indian live service. Feed `live/feeds/delta_feed.py`, day change `deltaday.py`, today's missing minutes from Delta at the start (`catchup.py`), orders `live/brokers/delta.py` (signed; whole contracts; its clock error and lost answers handled; closing orders reduce-only). `deploy.sh` restarts lens-delta at every deploy unless a real Delta position is held (then only `--live`).
**Accounts**: Brokers → Delta Exchange: API key + secret, no daily sign-in; works only from the address allowed at Delta (the server). A Delta quant deploys only to a Delta account and the other way round (422). **Live test** (`deltatest.py`): one XRPUSD contract (≈ ₹65; a BTCUSD contract needs ≈ ₹4,200 at the account's 1× leverage) — an order far away placed, changed, cancelled; then bought, stop placed / moved / cancelled, sold.
**Keys**: `DELTA_API_KEY`, `DELTA_API_SECRET` (the older spelling `DELAT_API_SECRET` also read) in `lens/.env` are only for the key check in the Hyperplane admin (Lens admin → Delta Exchange).
**Rights**: `delta:view` (Access manager).

**Linked leg** (owner: "if leg 1 closes, close the next leg at the next second; if I gave minutes, wait those minutes"): live only. An adjustment that closes leg B because leg A closed is not read at the minute's close: `paper.links_of`, `linked()` send B's exit in the next second after A's stop / target is touched, or exactly the given minutes later. The backtest keeps Quantman's steps (core 46).

**Tests**: `tests/live/delta_unit.py` (a pretend Delta: signature, orders, stops, lost answers, day change, Live test); `world.py` spec `links`, 60 written linked cases; everything in the made-up market: 1,552 written + 1,640 random, all pass; 24 reference backtests byte for byte the same; the production tables upgraded twice from a copy of their real layout; the 6 live quants replayed May – Dec 2026 on 3a4dad0 and on this code: 5 identical, #85 picks another strike on two gap mornings at 09:16 (core 45's rule, wanted).

**On the server since 2027-01-01 19:10 IST** (commit 0e51555 + the XRP test): Lens, Hyperplane, lens-delta and the live service restarted with nothing held; all 6 live quants back, both broker accounts connected, Dhan stream back within a minute (Fyers' sign-in there has expired). Real test from the server: 15 of 15 steps (an order that cannot fill placed / changed / cancelled; 1 XRP bought at 0.7518, its stop placed / moved / cancelled, sold at 0.7516), cost ₹0.09. The account's Bitcoin leverage is 1×; the scalper offer is off (`futures_scalper_offer_enabled`). Way back: images `lens-api|lens-web|hyperplane-*:before2jan`, `~/liveold/live_tables_2jan.dump`. Delta data loads there as job 101.
