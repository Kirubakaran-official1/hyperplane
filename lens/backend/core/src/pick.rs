//! Opening a leg without Python — engine/sim.py Run.pick_contract, optind.pick, sim.by_premium, sim.ltp and Run.roll, line for line.
//!
//! The market of each script comes in a descriptor (engine/sweep.py market_tables): the index / futures minutes, each day's option
//! expiries (sorted, monthly or not) with their chain (strikes, the (S, 2, 375, F) float32 prices, yesterday's last prices), each day's
//! futures expiries, the strike step, a day map from the run's days. Numpy 2's float32 rules are kept where Python has them: the index
//! price is float32, so `spot / step` is a float32 division; with next-open fills the premiums are float32, so they compare with ₹X in
//! float32 (NEP 50).

use crate::kern::{lc_ltp_rows, lc_with_carry};
use std::slice;

pub const NM: usize = 375; // the NSE day; a market's own is Mkt.nm (round 58)

pub struct Chain {
    pub strikes: *const f64,
    pub s: usize,
    pub data: *const f32,
    pub st: [usize; 4], // element strides: strike, CE / PE, minute, field
    pub prev: *const f64, // (S, 2) yesterday's last price, or null
}

pub struct Mkt {
    pub d: usize,
    pub nm: usize, // minutes in this market's day
    pub tick_opt: f64, // its option and futures price steps (0 = 5 paise)
    pub tick_fut: f64,
    pub step: f64, // 0 = none (the strikes' smallest gap is used)
    pub spot: *const f32, // (D, 375, 5)
    pub fut: *const f32,  // (2, D, 375, 6)
    pub day_start: Vec<usize>,
    pub ent_eid: Vec<i32>,
    pub ent_monthly: Vec<u8>,
    pub ent_chain: Vec<i32>,
    pub day_fut: Vec<[i32; 3]>, // count, first id, second id
    pub chains: Vec<Chain>,
    pub dmap: Vec<i32>, // the run's day → this script's day (−1 none)
}

/// a leg's minutes: a pointer with its minute / field strides (float32)
#[derive(Clone, Copy)]
pub struct Ser {
    pub p: *const f32,
    pub rs: usize,
    pub cs: usize,
}

impl Ser {
    #[inline]
    pub fn at(&self, u: usize, f: usize) -> f32 {
        unsafe { *self.p.add(u * self.rs + f * self.cs) }
    }
}

/// the contract a leg holds (roll and a re-entry at cost take it again)
#[derive(Clone, Copy)]
pub struct Contract {
    pub script: usize,
    pub fut: bool,
    pub eid: i32,     // the expiry (this script's ids)
    pub fut_k: usize, // futures: 0 near, 1 next
    pub strike: f64,
    pub ci: usize,
}

pub struct PickSpec {
    pub script: usize,
    pub fut: bool,
    pub which: u8, // 0 current_week · 1 next_week · 2 current_month · 3 next_month
    pub ci: usize, // 0 CE · 1 PE
    pub by: u8,    // 0 atm · 1 itm · 2 otm · 3 premium · 4 the indicator's contract
    pub n: f64,
    pub premium: f64,
    pub side: u8, // 0 nearest · 1 below · 2 above
    pub ind_eid: *const i32, // by 4: the option indicator's contract each run day
    pub ind_k: *const f64,
}

/// why a pick failed (Python's skip reasons, in order); NoOptions also sets the "no options that day" rule
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Skip {
    NoDay = 1,
    NoFutures = 2,
    IndNoData = 3,
    NoOptions = 4,
    NoExpiry = 5,
    NoChain = 6,
    NoIndex = 7,
    IndStrike = 8,
    NoPrices = 9,
    NoPremium = 10,
    NoStrike = 11,
    NoPrice = 12,
    NotLoaded = 13, // a chain the market has but the tables do not hold: the run goes back to Python (never a different answer)
}

pub struct Picked {
    pub ser: Ser,
    pub con: Contract,
    pub raw: f64,
}

impl Mkt {
    /// Market.chain: NoChain when the day has no such expiry (NoData), NotLoaded when it has but the tables hold no chain for it
    fn chain(&self, dd: usize, eid: i32) -> Result<&Chain, Skip> {
        for e in self.day_start[dd]..self.day_start[dd + 1] {
            if self.ent_eid[e] == eid {
                let c = self.ent_chain[e];
                return if c >= 0 { Ok(&self.chains[c as usize]) } else { Err(Skip::NotLoaded) };
            }
        }
        Err(Skip::NoChain)
    }

    /// Market.expiry: current / next week = all expiries, current / next month = the monthly ones
    fn expiry(&self, dd: usize, which: u8) -> Option<i32> {
        let (a, b) = (self.day_start[dd], self.day_start[dd + 1]);
        let k = if which == 0 || which == 2 { 0 } else { 1 };
        if which < 2 {
            return if b - a > k { Some(self.ent_eid[a + k]) } else { None };
        }
        let mut seen = 0;
        for e in a..b {
            if self.ent_monthly[e] != 0 {
                if seen == k {
                    return Some(self.ent_eid[e]);
                }
                seen += 1;
            }
        }
        None
    }

    fn spot_close(&self, dd: usize, t: usize) -> f32 {
        unsafe { *self.spot.add((dd * self.nm + t) * 5 + 3) }
    }

    pub fn fut_ser(&self, k: usize, dd: usize) -> Ser {
        Ser { p: unsafe { self.fut.add(((k * self.d + dd) * self.nm) * 6) }, rs: 6, cs: 1 }
    }

    pub fn day_of(&self, di: usize) -> Option<usize> {
        let x = *self.dmap.get(di)?;
        if x >= 0 {
            Some(x as usize)
        } else {
            None
        }
    }
}

/// sim.ltp: the last traded price at the close of minute u (the latest close up to it)
pub fn ltp(s: &Ser, u: i64) -> f64 {
    let mut k = u;
    while k >= 0 {
        let c = s.at(k as usize, 3);
        if !c.is_nan() {
            return c as f64;
        }
        k -= 1;
    }
    f64::NAN
}

/// the premiums a pick reads: float64 (at the signal: last traded prices) or float32 (next-open fills: the minute's opens)
struct Prices {
    v: Vec<f64>,
    f32mode: bool,
}

impl Prices {
    #[inline]
    fn ge(&self, i: usize, x: f64) -> bool {
        if self.f32mode { (self.v[i] as f32) >= (x as f32) } else { self.v[i] >= x }
    }
    #[inline]
    fn le(&self, i: usize, x: f64) -> bool {
        if self.f32mode { (self.v[i] as f32) <= (x as f32) } else { self.v[i] <= x }
    }
    #[inline]
    fn gt(&self, i: usize, x: f64) -> bool {
        if self.f32mode { (self.v[i] as f32) > (x as f32) } else { self.v[i] > x }
    }
    #[inline]
    fn lt(&self, i: usize, x: f64) -> bool {
        if self.f32mode { (self.v[i] as f32) < (x as f32) } else { self.v[i] < x }
    }
    /// abs(p − X) in the prices' own type
    #[inline]
    fn dist(&self, i: usize, x: f64) -> f64 {
        if self.f32mode { ((self.v[i] as f32) - (x as f32)).abs() as f64 } else { (self.v[i] - x).abs() }
    }
}

/// sim.by_premium: walk out from the ATM, stop where the premium crosses ₹X — the crossing nearest the ATM wins
fn by_premium(pr: &Prices, atm: usize, ci: usize, x: f64, side: u8) -> Option<usize> {
    let s = pr.v.len();
    let order: Vec<usize> = if ci == 0 { (0..s).collect() } else { (0..s).rev().collect() };
    let order: Vec<usize> = order.into_iter().filter(|&k| !pr.v[k].is_nan()).collect();
    if order.is_empty() {
        return None;
    }
    let p = |i: usize| order[i];
    // a = argmin |order − atm| (the first smallest)
    let mut a = 0usize;
    let mut best = i64::MAX;
    for (i, &o) in order.iter().enumerate() {
        let dlt = (o as i64 - atm as i64).abs();
        if dlt < best {
            best = dlt;
            a = i;
        }
    }
    let step: i64 = if pr.ge(p(a), x) { 1 } else { -1 };
    let mut walked = vec![a];
    let mut j = a as i64;
    while j + step >= 0 && ((j + step) as usize) < order.len() && (if step == 1 { pr.gt(p(j as usize), x) } else { pr.lt(p(j as usize), x) }) {
        j += step;
        walked.push(j as usize);
    }
    let dabs = |i: usize| (i as i64 - a as i64).abs();
    // hi = min(above, key=(p, |i − a|)); lo = max(below, key=(p, −|i − a|)) — the first one wins ties
    let mut hi: Option<usize> = None;
    let mut lo: Option<usize> = None;
    for &i in &walked {
        if pr.ge(p(i), x) {
            hi = match hi {
                None => Some(i),
                Some(h) => {
                    let (pi, ph) = (pr.v[p(i)], pr.v[p(h)]);
                    if pi < ph || (pi == ph && dabs(i) < dabs(h)) { Some(i) } else { Some(h) }
                }
            };
        }
        if pr.le(p(i), x) {
            lo = match lo {
                None => Some(i),
                Some(l) => {
                    let (pi, pl) = (pr.v[p(i)], pr.v[p(l)]);
                    if pi > pl || (pi == pl && -dabs(i) > -dabs(l)) { Some(i) } else { Some(l) }
                }
            };
        }
    }
    let k = match side {
        2 => hi,
        1 => lo,
        _ => {
            // min([lo, hi], key=(|p − X|, |i − a|)), lo first
            let mut out: Option<usize> = None;
            for c in [lo, hi].into_iter().flatten() {
                out = match out {
                    None => Some(c),
                    Some(o) => {
                        let (dc, d0) = (pr.dist(p(c), x), pr.dist(p(o), x));
                        if dc < d0 || (dc == d0 && dabs(c) < dabs(o)) { Some(c) } else { Some(o) }
                    }
                };
            }
            out
        }
    };
    k.map(|k| order[k])
}

/// optind.pick: ATM / ITM n / OTM n by the index level (rounded to the strike step), or the premium
fn pick_strike(strikes: &[f64], pr: &Prices, spot: f32, ps: &PickSpec, step0: f64) -> Option<usize> {
    if strikes.is_empty() {
        return None;
    }
    let step = if step0 != 0.0 {
        step0
    } else if strikes.len() > 1 {
        strikes.windows(2).map(|w| w[1] - w[0]).fold(f64::INFINITY, |a, b| if b < a { b } else { a })
    } else {
        1.0
    };
    let at = ((spot / step as f32).round_ties_even() as f64) * step; // round(np.float32 / step) · step
    let spot64 = spot as f64;
    let mut near = 0usize;
    let mut bd = f64::INFINITY;
    for (i, &k) in strikes.iter().enumerate() {
        let dlt = (k - spot64).abs();
        if dlt < bd {
            bd = dlt;
            near = i;
        }
    }
    if ps.by == 3 {
        if pr.v.iter().all(|v| v.is_nan()) {
            return None;
        }
        return by_premium(pr, near, ps.ci, ps.premium, ps.side);
    }
    let lower = (ps.by == 1) == (ps.ci == 0); // CE ITM and PE OTM are the lower strikes
    let want = if ps.by == 0 { at } else if lower { at - ps.n * step } else { at + ps.n * step };
    let tol = step / 1000.0;
    strikes.iter().position(|&k| (k - want).abs() < tol)
}

/// Run.pick_contract — `same`: a re-entry at cost takes that contract (its minutes today); `exps_monthly` etc. come from the descriptor
#[allow(clippy::too_many_arguments)]
pub fn pick_contract(mks: &[Mkt], ps: &PickSpec, di: usize, t: usize, em: usize, same: Option<(Ser, Contract)>, at_open: bool, at_signal: bool)
                     -> Result<Picked, Skip> {
    let mk = &mks[ps.script];
    let dd = mk.day_of(di).ok_or(Skip::NoDay)?;
    let (ser, con, carry) = if let Some((s, c)) = same {
        (s, c, f64::NAN)
    } else if ps.fut {
        let k = if ps.which == 0 || ps.which == 2 { 0 } else { 1 };
        let f = mk.day_fut[dd];
        if (f[0] as usize) <= k {
            return Err(Skip::NoFutures);
        }
        (mk.fut_ser(k, dd), Contract { script: ps.script, fut: true, eid: f[1 + k], fut_k: k, strike: 0.0, ci: 0 }, f64::NAN)
    } else {
        let eid = if ps.by == 4 {
            let e = unsafe { *ps.ind_eid.add(di) };
            if e < 0 {
                return Err(Skip::IndNoData);
            }
            Some(e)
        } else {
            mk.expiry(dd, ps.which)
        };
        let eid = match eid {
            Some(e) => e,
            None => {
                return Err(if mk.day_start[dd + 1] == mk.day_start[dd] { Skip::NoOptions } else { Skip::NoExpiry });
            }
        };
        let ch = mk.chain(dd, eid)?;
        let strikes = unsafe { slice::from_raw_parts(ch.strikes, ch.s) };
        let ci = ps.ci;
        let base = unsafe { ch.data.add(ci * ch.st[1]) };
        // each strike's price at the signal
        let mut v = vec![f64::NAN; ch.s];
        let f32mode = !at_signal;
        if at_signal {
            unsafe { lc_ltp_rows(base.add(3 * ch.st[3]), ch.s, ch.st[0], ch.st[2], em, v.as_mut_ptr()) };
            if at_open && em < mk.nm {
                for (k, x) in v.iter_mut().enumerate() {
                    let o = unsafe { *base.add(k * ch.st[0] + em * ch.st[2]) };
                    if !o.is_nan() {
                        *x = o as f64;
                    }
                }
            }
        } else {
            for (k, x) in v.iter_mut().enumerate() {
                *x = unsafe { *base.add(k * ch.st[0] + em * ch.st[2]) } as f64;
            }
        }
        let carried = if at_signal && !ch.prev.is_null() { Some(unsafe { slice::from_raw_parts(ch.prev, ch.s * 2) }) } else { None };
        if let Some(cr) = carried {
            let yd: Vec<f64> = (0..ch.s).map(|k| cr[k * 2 + ci]).collect();
            let mut o = vec![0.0f64; ch.s];
            unsafe { lc_with_carry(v.as_ptr(), yd.as_ptr(), ch.s, ci as i32, (ps.by != 3 || t <= 1) as i32, o.as_mut_ptr()) };
            v = o;
        }
        let spot = mk.spot_close(dd, t);
        if spot.is_nan() {
            return Err(Skip::NoIndex);
        }
        let pr = Prices { v, f32mode };
        let k = if ps.by == 4 {
            let want = unsafe { *ps.ind_k.add(di) };
            strikes.iter().position(|&s| s == want).ok_or(Skip::IndStrike)?
        } else if ps.by == 3 {
            if pr.v.iter().all(|x| x.is_nan()) {
                return Err(Skip::NoPrices);
            }
            pick_strike(strikes, &pr, spot, ps, mk.step).ok_or(Skip::NoPremium)?
        } else {
            pick_strike(strikes, &pr, spot, ps, mk.step).ok_or(Skip::NoStrike)?
        };
        let ser = Ser { p: unsafe { base.add(k * ch.st[0]) }, rs: ch.st[2], cs: ch.st[3] };
        let carry = carried.map_or(f64::NAN, |cr| cr[k * 2 + ci]);
        (ser, Contract { script: ps.script, fut: false, eid, fut_k: 0, strike: strikes[k], ci }, carry)
    };
    let mut raw = if at_signal { ltp(&ser, em as i64 - 1) } else { ser.at(em, 0) as f64 };
    if at_open && at_signal && em < mk.nm {
        let o = ser.at(em, 0);
        if !o.is_nan() {
            raw = o as f64;
        }
    }
    if raw.is_nan() && at_signal && same.is_none() && !ps.fut {
        raw = carry;
    }
    if raw.is_nan() || raw <= 0.0 {
        return Err(Skip::NoPrice);
    }
    Ok(Picked { ser, con, raw })
}

/// Run.roll: a held leg on the next day — the same contract's minutes, or None (all missing: its last price holds); Err: a chain the
/// tables do not hold
pub fn roll(mks: &[Mkt], con: &Contract, di: usize) -> Result<Option<Ser>, Skip> {
    let mk = &mks[con.script];
    let dd = match mk.day_of(di) {
        Some(d) => d,
        None => return Ok(None),
    };
    if con.fut {
        let f = mk.day_fut[dd];
        let k = if f[0] >= 1 && f[1] == con.eid { 0 } else if f[0] >= 2 && f[2] == con.eid { 1 } else { return Ok(None) };
        return Ok(Some(mk.fut_ser(k, dd)));
    }
    let ch = match mk.chain(dd, con.eid) {
        Ok(c) => c,
        Err(Skip::NoChain) => return Ok(None),
        Err(e) => return Err(e),
    };
    let strikes = unsafe { slice::from_raw_parts(ch.strikes, ch.s) };
    Ok(strikes.iter().position(|&s| s == con.strike).map(|k| Ser {
        p: unsafe { ch.data.add(k * ch.st[0] + con.ci * ch.st[1]) },
        rs: ch.st[2],
        cs: ch.st[3],
    }))
}
