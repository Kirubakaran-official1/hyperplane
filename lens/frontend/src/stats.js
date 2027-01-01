// The result numbers, worked out in the browser from the trades — the same rules as the engine's metrics.py (the tests keep the two
// equal), so the result page's filters (illiquid trades in or out, one leg, a portfolio of several quants) change every number at once.
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const r2 = v => Math.round(v * 100) / 100;
const sum = a => a.reduce((x, y) => x + y, 0);

// risk per trade on the owner's 0 – 5 scale: Kelly fraction × 5, not below 0
export function kellyScore(W, avgWin, avgLoss) {
  const k = avgLoss <= 0 ? W : avgWin <= 0 ? 0 : W - (1 - W) / (avgWin / avgLoss);
  return r2(Math.max(0, k) * 5);
}

// annualised Sharpe ratio of a day-by-day profit series (every trading day of the run; a day without a trade is 0)
export function sharpe(daily) {
  const n = daily.length;
  if (n < 2) return 0;
  const m = sum(daily) / n, sd = Math.sqrt(sum(daily.map(v => (v - m) ** 2)) / (n - 1));
  return sd > 0 ? r2(m / sd * Math.sqrt(252)) : 0;
}

const streak = (flags, want) => { let best = 0, cur = 0; for (const f of flags) { cur = f === want ? cur + 1 : 0; best = Math.max(best, cur); } return best; };

function groups(trades, key, label = k => k) {
  const g = new Map();
  for (const t of trades) {
    const k = key(t), x = g.get(k) || { hit: 0, miss: 0, profit: 0, loss: 0 };
    if (t.pnl > 0) { x.hit++; x.profit += t.pnl; } else { x.miss++; x.loss -= t.pnl; }
    g.set(k, x);
  }
  return [...g.entries()].sort((a, b) => (a[0] > b[0] ? 1 : a[0] < b[0] ? -1 : 0)).map(([k, v]) => [label(k), { ...v, profit: r2(v.profit), loss: r2(v.loss) }]);
}

// trades → everything the result page shows. runDays = the run's trading days (for drawdown days and the Sharpe ratio).
export function summarize(trades, runDays) {
  const pnl = trades.map(t => t.pnl), n = pnl.length, wins = pnl.map(p => p > 0), nw = wins.filter(Boolean).length, W = n ? nw / n : 0;
  const wp = pnl.filter(p => p > 0), lp = pnl.filter(p => p <= 0);
  const avgWin = wp.length ? sum(wp) / wp.length : 0, avgLoss = lp.length ? -sum(lp) / lp.length : 0;
  const byDay = new Map();
  const dayOf = t => t.exit_day || t.day;                                       // a positional trade counts on the day it closed
  for (const t of trades) byDay.set(dayOf(t), (byDay.get(dayOf(t)) || 0) + t.pnl);
  const days = runDays && runDays.length ? runDays : [...byDay.keys()].sort();
  // the curve over every day of the run, from 0 — drawdown in rupees and in trading days from the peak to the recovery
  let cum = 0;
  const curve = [0], at = new Map();
  for (const d of days) { cum += byDay.get(d) || 0; const v = r2(cum); curve.push(v); at.set(d, v); }
  let peak = -Infinity, maxDD = 0, j = 0;
  const peaks = curve.map((v, i) => { peak = Math.max(peak, v); if (peak - v > maxDD) { maxDD = peak - v; j = i; } return peak; });
  // the same fall with the open trades in it (owner 2027-01-01, "no fake lesser drawdowns"): from the highest closed profit down to the worst
  // moment while a trade was still open
  let openDD = maxDD, c0 = 0, p0 = 0;
  for (const t of [...trades].sort((a, b) => (dayOf(a) + (a.exit_time || "")).localeCompare(dayOf(b) + (b.exit_time || "")))) {
    openDD = Math.max(openDD, p0 - (c0 + Math.min(t.low ?? 0, t.pnl)));
    c0 += t.pnl; p0 = Math.max(p0, c0);
  }
  let ddDays = 0;
  if (maxDD > 0) {
    let p = j, r = j;
    while (curve[p] !== peaks[j]) p--;
    while (r < curve.length && curve[r] < peaks[j]) r++;
    ddDays = Math.min(r, curve.length - 1) - p;
  }
  // drawdown cycles (owner 2026-11-27; metrics.dd_cycles): falls of at least a quarter of the worst one, each counted once until a new high
  let ddCycles = 0;
  if (maxDD > 0) { let armed = true; const t = 0.25 * maxDD; curve.forEach((v, i) => { const d = peaks[i] - v; if (d <= 1e-9) armed = true; else if (armed && d >= t) { ddCycles++; armed = false; } }); }
  const traded = days.filter(d => byDay.has(d));
  const peakAt = new Map(); days.forEach((d, i) => peakAt.set(d, peaks[i + 1]));
  const metrics = {
    trades: n, profit: r2(sum(pnl)), win_pct: r2(W * 100), wins: nw, losses: n - nw, avg_profit: r2(avgWin), avg_loss: r2(avgLoss),
    risk_per_trade: kellyScore(W, avgWin, avgLoss), max_drawdown: r2(maxDD), open_drawdown: r2(openDD), drawdown_days: ddDays, drawdown_cycles: ddCycles,
    win_streak: streak(wins, true), loss_streak: streak(wins, false),
    max_profit: n ? r2(Math.max(...pnl)) : 0, max_loss: n && Math.min(...pnl) < 0 ? r2(-Math.min(...pnl)) : 0,
    days: days.length, days_traded: byDay.size, sharpe: sharpe(days.map(d => byDay.get(d) || 0)),
  };
  // month by month: the numbers of the monthly view
  const mm = new Map();
  for (const t of trades) {
    const k = dayOf(t).slice(0, 7), x = mm.get(k) || { key: k, pnl: 0, trades: 0, wins: 0, best: -Infinity, worst: Infinity, days: new Map() };
    x.pnl += t.pnl; x.trades++; if (t.pnl > 0) x.wins++;
    x.best = Math.max(x.best, t.pnl); x.worst = Math.min(x.worst, t.pnl);
    x.days.set(dayOf(t), (x.days.get(dayOf(t)) || 0) + t.pnl);
    mm.set(k, x);
  }
  const months = [...mm.values()].sort((a, b) => (a.key > b.key ? 1 : -1)).map(x => {
    const dv = [...x.days.entries()];
    const bd = dv.reduce((a, b) => (b[1] > a[1] ? b : a)), wd = dv.reduce((a, b) => (b[1] < a[1] ? b : a));
    return { key: x.key, pnl: r2(x.pnl), trades: x.trades, wins: x.wins, losses: x.trades - x.wins, win_pct: r2(100 * x.wins / x.trades),
             best: r2(x.best), worst: r2(x.worst), days: dv.length, best_day: [bd[0], r2(bd[1])], worst_day: [wd[0], r2(wd[1])] };
  });
  return {
    metrics, months,
    by_weekday: groups(trades, t => t.weekday, k => WEEKDAYS[k]), by_year: groups(trades, t => dayOf(t).slice(0, 4)), by_case: groups(trades, t => t.case),
    equity: traded.map(d => [d, at.get(d)]),                                    // the profit curve on the days that traded
    daily: traded.map(d => [d, r2(byDay.get(d))]),                              // each traded day's profit
    drawdown: traded.map(d => [d, r2(at.get(d) - peakAt.get(d))]),              // how far below its best the curve was (≤ 0)
  };
}

// another slippage than the run used (owner 2026-11-24: "slippage in the output page — enter it and see the results"): every fill moved by
// that percentage — a buy fills higher, a sell lower, at entry and exit. The run's own slippage (base0, or a portfolio trade's _slip0) is
// taken out first. The exits stay where the run made them; peak and low move with the profit.
export function withSlippage(trades, pct, base0) {
  const s = (+pct || 0) / 100;
  return trades.map(t => {
    const s0 = (+(t._slip0 ?? base0) || 0) / 100;
    if (Math.abs(s - s0) < 1e-12) return t;
    const legs = t.legs.map(l => {
      const d = l.action === "buy" ? 1 : -1, e = l.entry / (1 + d * s0) * (1 + d * s), x = l.exit / (1 - d * s0) * (1 - d * s);
      return { ...l, entry: r2(e), exit: r2(x), pnl: r2((x - e) * d * l.qty), peak: l.peak != null ? r2(l.peak + (x - e) * d * l.qty - l.pnl) : l.peak,
               low: l.low != null ? r2(l.low + (x - e) * d * l.qty - l.pnl) : l.low };
    });
    const pnl = r2(sum(legs.map(l => l.pnl))), shift = pnl - t.pnl;
    return { ...t, legs, pnl, peak: t.peak != null ? r2(t.peak + shift) : t.peak, low: t.low != null ? r2(t.low + shift) : t.low };
  });
}

// the legs a run's trades have: [key, label]. In a portfolio each trade also carries its quant (_quant), its own case (_case) and its
// quant's strategy (_strategy), so "Q12 · Leg 1" and "Q15 · Leg 1" are separate.
const SEP = "\u0001";
const legKey = (t, l) => [t.case, t._case || "", l.leg || 1].join(SEP);
export function legsOf(trades, strategy) {
  const seen = new Map();
  for (const t of trades) for (const l of t.legs) {
    const k = legKey(t, l);
    if (seen.has(k)) continue;
    const strat = t._strategy || strategy, cases = (strat && strat.cases) || [], cname = t._case || t.case;
    const cs = (t._quant ? `${t._quant} · ` : "") + (cases.length > 1 ? `${cname} · ` : "");
    const st = (cases.find(c => c.name === cname) || { legs: [] }).legs[(l.leg || 1) - 1];
    const what = st ? (st.segment === "future" ? `${st.action === "buy" ? "Buy" : "Sell"} future` :
      `${st.action === "buy" ? "Buy" : "Sell"} ${st.cp} ${st.strike.by === "premium" ? `₹${st.strike.premium}` : st.strike.by === "atm" ? "ATM"
        : st.strike.by === "ind" ? `as ${st.strike.ind}` : `${st.strike.by.toUpperCase()} ${st.strike.n}`}`) : l.adj ? `${l.action === "buy" ? "Buy" : "Sell"} ${l.instrument} (${l.adj})` : l.instrument;
    seen.set(k, `${cs}Leg ${l.leg || 1} · ${what}`);
  }
  return [...seen.entries()].sort((a, b) => (a[1] > b[1] ? 1 : -1));
}

// the trades seen through one leg (a key from legsOf), or all of them (null); illiquid trades left out unless asked for
export function view(trades, leg, withIlliquid) {
  let out = trades;
  if (leg) {
    out = trades.flatMap(t => {
      const l = t.legs.find(x => legKey(t, x) === leg);
      return l ? [{ ...t, pnl: l.pnl, peak: l.peak, low: l.low, illiquid: !!l.illiquid, legs: [l] }] : [];
    });
  }
  return withIlliquid ? out : out.filter(t => !t.illiquid);
}
