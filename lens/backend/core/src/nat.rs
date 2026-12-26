//! A Run's legs opened without Python (round 54). Two parts:
//!   · Mkts — the markets (pick.rs Mkt: days, expiries, option chains, futures), each script's lot and each expiry's trading day
//!     (positional); built once per search by core.py (native.py) and shared, read-only, by every setting and every core;
//!   · Native — one Run's legs (their rule and numbers, per case and per adjustment) and the running trade's contracts.
//! lc_run then opens entry legs, adjustment legs and re-entries itself and rolls held legs to their next day — what sim.Run.open_leg /
//! Run.roll did through the callback (kinds 1 – 5). A chain the tables do not hold stops the run with status −5: core.py runs it again
//! through Python (never a different answer).

use crate::pick::{pick_contract, roll, Chain, Contract, Mkt, PickSpec, Ser, Skip, NM};
use crate::pyf::on_tick_t;
use std::slice;

pub struct Mkts {
    pub nm: usize, // minutes in a day of these markets (one market kind a run: NSE 375 · MCX 895) — lc_mkts_nm
    pub finite: bool, // no price is infinite (native.py checked every array): the illiquid check may stop early
    pub m: Vec<Mkt>,
    pub lots: Vec<f64>,
    pub kexp: Vec<Vec<f64>>,
    pub nan: Vec<f32>,
}

pub struct LegSpec {
    pub ps: PickSpec,
    pub lots: f64,
    pub dir: f64,
    pub sl: Option<(u8, f64)>, // unit 0 pct · 1 pts · 2 rs
    pub tp: Option<(u8, f64)>,
    pub trail: Option<(f64, f64, Option<(f64, f64)>)>,
    pub re: Option<(f64, f64, f64)>, // after (0 sl · 1 tp · 2 any), mode (0 asap · 1 cost), times
    pub no: f64,
    pub nh: u64, // (2026-12-25, the manual grid) this setting's own numbers of the leg, as a hash (sweep.rs one: Case.solo)
    pub pk: u64, // the pick rule's own key (the memo): script, segment, expiry, CE / PE, rule, n, premium, side, its indicator
}

pub struct Native {
    pub mk: *const Mkts,
    pub pos: bool,
    pub legs: Vec<LegSpec>,
    pub case_legs: Vec<Vec<usize>>,
    pub adj_legs: Vec<Vec<Vec<i64>>>, // [case][adjustment][action] → leg (−1: a close)
    pub row_leg: Vec<usize>,
    pub row_con: Vec<Contract>,
    pub no_opt: bool,
    pub fail: bool,
    pub memo: Option<std::collections::HashMap<(u64, u64), Result<(Ser, Contract, f64), Skip>>>, // the sweep's exact picks (per thread)
    pub picks: *const crate::bits::Picks, // 2026-12-25: the search's picks, one table for all its threads (null: the memo above)
    pub tabs: std::collections::HashMap<(u64, bool), Option<std::sync::Arc<crate::bits::Tab>>>, // … the tables this thread has met
}

/// Skip as its number and back (bits.rs Tab keeps the number)
fn skip_of(k: u32) -> Skip {
    use Skip::*;
    for s in [NoDay, NoFutures, IndNoData, NoOptions, NoExpiry, NoChain, NoIndex, IndStrike, NoPrices, NoPremium, NoStrike, NoPrice] {
        if s as u32 == k {
            return s;
        }
    }
    NotLoaded
}

/// what a new leg's row holds (kern.rs writes it into the leg table)
pub struct Opened {
    pub tick: f64, // the contract's price step (0 = 5 paise)
    pub ser: Ser,
    pub entry: f64,
    pub qty: f64,
    pub dir: f64,
    pub sl: f64, // NaN = None
    pub sl0: f64,
    pub tp: f64,
    pub kexp: f64,
    pub lowf: f64, // 1: a PE (Quantman walks its minute low first)
}

impl Native {
    #[inline]
    fn mkts(&self) -> &Mkts {
        unsafe { &*self.mk }
    }

    fn kexp_of(&self, c: &Contract) -> f64 {
        if !self.pos {
            return 0.0;
        }
        let k = &self.mkts().kexp[c.script];
        if c.eid >= 0 && (c.eid as usize) < k.len() {
            k[c.eid as usize]
        } else {
            crate::kern::BIG_DAY
        }
    }

    /// sim.Run.open_leg: the pick, then the fill with slippage, the quantity, the stop loss / take profit on the tick
    #[allow(clippy::too_many_arguments)]
    pub fn open(&mut self, leg: usize, di: usize, t: usize, em: usize, same: Option<(Ser, Contract)>, at_open: bool, at_signal: bool,
                slip: f64) -> Option<(Opened, Contract)> {
        let mk = unsafe { &*self.mk }; // (the shared tables, not part of self)
        let sp = unsafe { &*(&self.legs[leg] as *const LegSpec) }; // legs never change while a run opens them
        let script = sp.ps.script;
        mk.m[script].day_of(di)?; // "no <script> data that day"
        let lot = mk.lots[script];
        if !(lot > 0.0) {
            return None; // "no lot size for <script>"
        }
        // 2026-12-25: a pick at minute t filled at t + 1 depends only on the leg's rule, the minute and "at the open" — one table for every
        // thread of the search (profile: 19 of a random candidate's 22 ms was picking strikes, each thread its own memo)
        let tab: Option<&crate::bits::Tab> = if !self.picks.is_null() && same.is_none() && em == t + 1 {
            let ps = unsafe { &*self.picks };
            // (borrowed, not counted: this thread's map holds it as long as the thread's Native lives)
            self.tabs.entry((sp.pk, at_open)).or_insert_with(|| ps.tab(sp.pk, at_open)).as_deref().map(|t| unsafe { &*(t as *const crate::bits::Tab) })
        } else {
            None
        };
        let got = if let Some(tb) = tab {
            let i = di * mk.nm + t;
            match tb.get(i) {
                Some(Ok(g)) => Ok((Ser { p: g.p as *const f32, rs: g.rs, cs: g.cs },
                                   Contract { script, fut: sp.ps.fut, eid: g.eid, fut_k: g.fut_k, strike: g.strike, ci: g.ci }, g.raw)),
                Some(Err(k)) => Err(skip_of(k)),
                None => {
                    let r = pick_contract(&mk.m, &sp.ps, di, t, em, None, at_open, at_signal).map(|p| (p.ser, p.con, p.raw));
                    tb.put(i, match &r {
                        Ok((s, c, raw)) => Ok(crate::bits::Got { p: s.p as u64, rs: s.rs, cs: s.cs, eid: c.eid, fut_k: c.fut_k, strike: c.strike, ci: c.ci, raw: *raw }),
                        Err(e) => Err(*e as u32),
                    });
                    r
                }
            }
        } else {
            match (&mut self.memo, same.is_none()) {
            (Some(m), true) => {
                let key = (sp.pk, ((di as u64) << 24) | ((t as u64) << 13) | ((em as u64) << 2) | ((at_open as u64) << 1) | at_signal as u64);
                *m.entry(key).or_insert_with(|| pick_contract(&mk.m, &sp.ps, di, t, em, None, at_open, at_signal).map(|p| (p.ser, p.con, p.raw)))
            }
            _ => pick_contract(&mk.m, &sp.ps, di, t, em, same, at_open, at_signal).map(|p| (p.ser, p.con, p.raw)),
            }
        };
        if let Some(m) = &mut self.memo {
            if m.len() > 400_000 {
                m.clear(); // (~40 MB a thread)
            }
        }
        let p = match got.map(|(ser, con, raw)| crate::pick::Picked { ser, con, raw }) {
            Ok(p) => p,
            Err(e) => {
                if e == Skip::NoOptions {
                    self.no_opt = true;
                } else if e == Skip::NotLoaded {
                    self.fail = true;
                }
                return None;
            }
        };
        let qty = sp.lots * lot;
        let d = sp.dir;
        let entry = p.raw * (1.0 + d * slip);
        let dist = |tg: Option<(u8, f64)>| -> Option<f64> { tg.map(|(u, v)| if u == 0 { entry * v / 100.0 } else if u == 1 { v } else { v / qty }) };
        let (sl, tp) = (dist(sp.sl), dist(sp.tp));
        let tick = {
            let m = &self.mkts().m[p.con.script];
            if p.con.fut { m.tick_fut } else { m.tick_opt }
        };
        let o = Opened {
            tick,
            ser: p.ser,
            entry,
            qty,
            dir: d,
            sl: sl.map_or(f64::NAN, |s| on_tick_t(entry - d * s, d as i32, tick)),
            sl0: sl.map_or(f64::NAN, |s| entry - d * s),
            tp: tp.map_or(f64::NAN, |s| on_tick_t(entry + d * s, (-d) as i32, tick)),
            kexp: self.kexp_of(&p.con),
            lowf: if !p.con.fut && p.con.ci == 1 { 1.0 } else { 0.0 },
        };
        Some((o, p.con))
    }

    /// sim.Run.roll's minutes (all missing that day: the NaN day)
    pub fn roll(&mut self, con: &Contract, di: usize) -> Ser {
        let mk = unsafe { &*self.mk }; // (the shared tables, not part of self)
        match roll(&mk.m, con, di) {
            Ok(Some(s)) => s,
            Ok(None) => Ser { p: mk.nan.as_ptr(), rs: 4, cs: 1 },
            Err(_) => {
                self.fail = true;
                Ser { p: mk.nan.as_ptr(), rs: 4, cs: 1 }
            }
        }
    }
}

// ── the markets (native.py) ──
#[no_mangle]
pub extern "C" fn lc_mkts_new() -> *mut Mkts {
    Box::into_raw(Box::new(Mkts { nm: NM, finite: false, m: Vec::new(), lots: Vec::new(), kexp: Vec::new(), nan: vec![f32::NAN; 1440 * 4] }))
}

/// a script's price steps (round 58: an MCX contract's tickSize): options, futures — 0 = 5 paise
#[no_mangle]
pub unsafe extern "C" fn lc_mkts_tick(h: *mut Mkts, script: usize, opt: f64, fut: f64) {
    if let Some(m) = (*h).m.get_mut(script) {
        m.tick_opt = opt;
        m.tick_fut = fut;
    }
}

/// the day length of these markets (before lc_mkts_add): NSE 375 (the default) · MCX 895
#[no_mangle]
pub unsafe extern "C" fn lc_mkts_nm(h: *mut Mkts, nm: usize) {
    (*h).nm = nm;
}

#[no_mangle]
pub unsafe extern "C" fn lc_mkts_finite(h: *mut Mkts, v: i32) {
    (*h).finite = v != 0;
}

#[no_mangle]
pub unsafe extern "C" fn lc_mkts_free(h: *mut Mkts) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// a script's market → its number (0 = the run's own); dmap: the run's day → this script's day (−1 none); kexp: each expiry id's trading
/// day of the run (sim.close_plan)
#[no_mangle]
pub unsafe extern "C" fn lc_mkts_add(h: *mut Mkts, d: usize, step: f64, spot: *const f32, fut: *const f32, dmap: *const i32, nd: usize, lot: f64,
                                     kexp: *const f64, nk: usize) -> i32 {
    let n = &mut *h;
    let nm = n.nm;
    n.m.push(Mkt {
        d,
        nm,
        tick_opt: 0.0,
        tick_fut: 0.0,
        step,
        spot,
        fut,
        day_start: vec![0],
        ent_eid: Vec::new(),
        ent_monthly: Vec::new(),
        ent_chain: Vec::new(),
        day_fut: Vec::with_capacity(d),
        chains: Vec::new(),
        dmap: slice::from_raw_parts(dmap, nd).to_vec(),
    });
    n.lots.push(lot);
    n.kexp.push(if nk > 0 { slice::from_raw_parts(kexp, nk).to_vec() } else { Vec::new() });
    (n.m.len() - 1) as i32
}

/// one option chain of a script → its number; prev: (S, 2) yesterday's last prices or null
#[no_mangle]
pub unsafe extern "C" fn lc_mkts_chain(h: *mut Mkts, s: usize, strikes: *const f64, ns: usize, data: *const f32, st0: usize, st1: usize, st2: usize,
                                       st3: usize, prev: *const f64) -> i32 {
    let m = &mut (*h).m[s];
    m.chains.push(Chain { strikes, s: ns, data, st: [st0, st1, st2, st3], prev });
    (m.chains.len() - 1) as i32
}

/// a script's next day (called for every day in order): its option expiries (sorted: ids, monthly, chain number or −2 not held) and its
/// futures expiries (count, the first two ids)
#[no_mangle]
pub unsafe extern "C" fn lc_mkts_day(h: *mut Mkts, s: usize, n: usize, eids: *const i32, monthly: *const u8, chain: *const i32, nfut: i32, f0: i32,
                                     f1: i32) {
    let m = &mut (*h).m[s];
    for k in 0..n {
        m.ent_eid.push(*eids.add(k));
        m.ent_monthly.push(*monthly.add(k));
        m.ent_chain.push(*chain.add(k));
    }
    m.day_start.push(m.ent_eid.len());
    m.day_fut.push([nfut, f0, f1]);
}

// ── one Run's legs (core.py Kernel) ──
#[no_mangle]
pub extern "C" fn lc_nat_new(mk: *const Mkts, pos: i32) -> *mut Native {
    Box::into_raw(Box::new(Native {
        mk,
        pos: pos != 0,
        legs: Vec::new(),
        case_legs: Vec::new(),
        adj_legs: Vec::new(),
        row_leg: Vec::new(),
        row_con: Vec::new(),
        no_opt: false,
        fail: false,
        memo: None,
        picks: std::ptr::null(),
        tabs: std::collections::HashMap::new(),
    }))
}

#[no_mangle]
pub unsafe extern "C" fn lc_nat_free(h: *mut Native) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// a leg's rule and numbers → its number: [script, fut, which, ci, by, n, premium, side, lots, dir, sl?, unit, value, tp?, unit, value,
/// trail?, x, y, book?, p1, p2, reentry?, after, mode, times, no]; ind_eid / ind_k: the option indicator's contract each run day
#[no_mangle]
pub unsafe extern "C" fn lc_nat_leg(h: *mut Native, sp: *const f64, nsp: usize, ind_eid: *const i32, ind_k: *const f64) -> i32 {
    if nsp < 27 {
        return -3;
    }
    let leg = parse_leg(slice::from_raw_parts(sp, nsp), ind_eid, ind_k);
    let n = &mut *h;
    n.legs.push(leg);
    (n.legs.len() - 1) as i32
}

/// a leg's 27 numbers (lc_nat_leg's layout) → its spec (the sweep patches the numbers of each setting)
pub fn parse_leg(v: &[f64], ind_eid: *const i32, ind_k: *const f64) -> LegSpec {
    LegSpec {
        ps: PickSpec {
            script: v[0] as usize,
            fut: v[1] != 0.0,
            which: v[2] as u8,
            ci: v[3] as usize,
            by: v[4] as u8,
            n: v[5],
            premium: v[6],
            side: v[7] as u8,
            ind_eid,
            ind_k,
        },
        lots: v[8],
        dir: v[9],
        sl: if v[10] != 0.0 { Some((v[11] as u8, v[12])) } else { None },
        tp: if v[13] != 0.0 { Some((v[14] as u8, v[15])) } else { None },
        trail: if v[16] != 0.0 { Some((v[17], v[18], if v[19] != 0.0 { Some((v[20], v[21])) } else { None })) } else { None },
        re: if v[22] != 0.0 { Some((v[23], v[24], v[25])) } else { None },
        no: v[26],
        nh: 0,
        pk: {
            let mut h: u64 = 0xcbf2_9ce4_8422_2325;
            for x in v[..8].iter().map(|x| x.to_bits()).chain([ind_eid as u64, ind_k as u64]) {
                h = (h ^ x).wrapping_mul(0x0100_0000_01b3);
                h ^= h >> 29;
            }
            h
        },
    }
}

/// a case: its entry legs; then lc_nat_adj once per adjustment: the leg each action opens (−1 for a close)
#[no_mangle]
pub unsafe extern "C" fn lc_nat_case(h: *mut Native, legs: *const i64, n: usize) {
    let nat = &mut *h;
    nat.case_legs.push(if n > 0 { slice::from_raw_parts(legs, n).iter().map(|&x| x as usize).collect() } else { Vec::new() });
    nat.adj_legs.push(Vec::new());
}

#[no_mangle]
pub unsafe extern "C" fn lc_nat_adj(h: *mut Native, acts: *const i64, n: usize) {
    let nat = &mut *h;
    let v = if n > 0 { slice::from_raw_parts(acts, n).to_vec() } else { Vec::new() };
    if let Some(c) = nat.adj_legs.last_mut() {
        c.push(v);
    }
}

/// the pick alone (the tests: compared with sim.Run.pick_contract) → 0 and out = [expiry id, strike, raw price, futures k, futures?],
/// optr = the minutes' address; else the skip reason (pick.rs Skip)
#[no_mangle]
pub unsafe extern "C" fn lc_pick(h: *mut Native, leg: usize, di: usize, t: usize, em: usize, at_open: i32, at_signal: i32, out: *mut f64,
                                 optr: *mut u64) -> i32 {
    let n = &*h;
    let mk = &*n.mk;
    let sp = &n.legs[leg];
    match pick_contract(&mk.m, &sp.ps, di, t, em, None, at_open != 0, at_signal != 0) {
        Ok(p) => {
            *out = p.con.eid as f64;
            *out.add(1) = p.con.strike;
            *out.add(2) = p.raw;
            *out.add(3) = p.con.fut_k as f64;
            *out.add(4) = p.con.fut as i32 as f64;
            *optr = p.ser.p as u64;
            0
        }
        Err(e) => e as i32,
    }
}

/// a held leg's next day alone (the tests: sim.Run.roll) → the minutes' address (0: none that day, 1: a chain not held)
#[no_mangle]
pub unsafe extern "C" fn lc_roll(h: *mut Mkts, script: usize, fut: i32, eid: i32, fut_k: usize, strike: f64, ci: usize, di: usize) -> u64 {
    let mk = &*h;
    let c = Contract { script, fut: fut != 0, eid, fut_k, strike, ci };
    match roll(&mk.m, &c, di) {
        Ok(Some(s)) => s.p as u64,
        Ok(None) => 0,
        Err(_) => 1,
    }
}
