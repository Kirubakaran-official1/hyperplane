//! The minute-by-minute life of a trade — engine/sim.py Run.manage, stops, trail, mtm, close, fill, price, leg_value, sval, cond_at,
//! by_clock and reenter, line for line. Opening a leg (a strike pick from the option chain) stays in Python: the kernel asks for it
//! through a callback, and Python writes the new leg into the shared leg table.
//!
//! The leg table: one row of LF f64 per leg (layout below, core.py packs the same), plus each leg's minute series (float32, 375 × ≥ 4)
//! as a pointer with its row / column strides. Conditions come in a case descriptor (core.py `case_desc`): an all-minutes bool array, or
//! — when they read a leg's own numbers — the terms as small postfix programs over constants, f64 arrays, the clock and leg values.

use crate::bits::Step;
use crate::bits::{mix, Path, Paths, Reads};
use crate::nat::{Native, Opened};
use crate::pyf::{py_floordiv, py_max};
use std::panic;

pub const LF: usize = 36;
const NM0: i64 = 375; // the NSE day (09:15 … 15:29); a market's own day length comes in the header (round 58: MCX 895)

// the leg row
const ENTRY: usize = 0;
const QTY: usize = 1;
const DIR: usize = 2;
const SL: usize = 3; // NaN = None
const SL0: usize = 4; // NaN = None
const TP: usize = 5; // NaN = None
const OPEN: usize = 6;
const EXIT: usize = 7;
const EXIT_M: usize = 8;
const XG: usize = 9; // −1 = None
const REASON: usize = 10;
const PNL: usize = 11;
const TRAIL: usize = 12;
const TX: usize = 13;
const TY: usize = 14;
const BOOK: usize = 15;
const P1: usize = 16;
const P2: usize = 17;
const TRAILS: usize = 18;
const BEST: usize = 19;
const NO: usize = 20;
const EM: usize = 21;
const EG: usize = 22;
const RE_LEFT: usize = 23;
const RE_HAS: usize = 25;
const RE_AFTER: usize = 26; // 0 sl · 1 tp · 2 any
const RE_MODE: usize = 27; // 0 asap · 1 cost
const WAIT: usize = 28; // 2 absent · 0 None · 1 · −1
const LAST: usize = 29; // NaN = absent
const RS: usize = 30;
const CS: usize = 31;
const KEXP: usize = 32; // the trading day index of the leg's expiry (sim.close_plan), BIG beyond the data
const BIG: f64 = 1.0e12;
pub const BIG_DAY: f64 = BIG;
const RE: usize = 24;
const TICK: usize = 33; // the contract's price step (0 = 5 paise, NSE) — round 58: MCX contracts have their own
const XT: usize = 35; // (2026-12-31) the step inside its minute the leg closed at (0 – 2), −1 not known: by its reason (sim.next_step)
const LOWF: usize = 34; // 1: the contract walks a minute low first (a PE) — Quantman's minute: the index open → high → low → close

const W_ABSENT: f64 = 2.0;

// reasons (core.py maps them back to the words)
const R_SL: f64 = 1.0;
const R_TSL: f64 = 2.0;
const R_TP: f64 = 3.0;
const R_END: f64 = 4.0;
const R_EXIT: f64 = 5.0;
const R_TXSL: f64 = 6.0;
const R_TXTP: f64 = 7.0;
const R_DSL: f64 = 8.0;
const R_DTP: f64 = 9.0;
const R_MAN: f64 = 10.0; // Lens Live: one leg squared off by you (owner 2026-12-14) — never re-entered
const R_ADJ: f64 = 100.0;
const WHY_NONE: f64 = -1.0; // held overnight
const WHY_JOIN: f64 = -2.0; // the legs' own reasons joined

// owner 2026-11-29 ("minutes from entry 18 means after 15:30 around 15:38 … 1 hr means 16:18, not the next day … don't count row-wise"):
// minutes from entry / exit are clock minutes — each run day's calendar date (days since 1 Jan 1 AD) set by lc_set_days; none set: row-wise
static DAY_ORD: std::sync::RwLock<Vec<i64>> = std::sync::RwLock::new(Vec::new());

// Lens Live: the stop watcher's events of the trade lc_manage works on next — [leg place, minute, kind (1 trail moved, 2 stop, 4 take profit,
// 5 squared off by you),
// price, stop after, best %, trails] each; None = the backtest (stops from the minute bars). Per thread: the optimizer never sets them.
const LIVE_EVN: usize = 7;
thread_local! {
    static LIVE_EV: std::cell::RefCell<Option<Vec<f64>>> = const { std::cell::RefCell::new(None) };
}

/// set the live events for this thread's next lc_manage calls (n rows of LIVE_EVN); n < 0 = none (the backtest) → n
#[no_mangle]
pub unsafe extern "C" fn lc_live_events(ev: *const f64, n: i64) -> i64 {
    let v = if n < 0 {
        None
    } else if n == 0 || ev.is_null() {
        Some(Vec::new())
    } else {
        Some(std::slice::from_raw_parts(ev, n as usize * LIVE_EVN).to_vec())
    };
    LIVE_EV.with(|c| *c.borrow_mut() = v);
    n
}

#[no_mangle]
pub unsafe extern "C" fn lc_set_days(p: *const i64, n: usize) {
    let v = if n == 0 { Vec::new() } else { std::slice::from_raw_parts(p, n).to_vec() };
    if let Ok(mut w) = DAY_ORD.write() {
        *w = v;
    }
}

/// the clock minutes from global minute `then` to `now` (day × nm + minute): the same day = the minutes between; another day = the
/// calendar days between × 1 440 + the minutes of the day between
pub fn clock_gap(nm: i64, now: i64, then: i64) -> f64 {
    let (d1, u1, d0, u0) = (now.div_euclid(nm), now.rem_euclid(nm), then.div_euclid(nm), then.rem_euclid(nm));
    if d1 == d0 {
        return (now - then) as f64;
    }
    if let Ok(o) = DAY_ORD.read() {
        if d0 >= 0 && (d1 as usize) < o.len() {
            return ((o[d1 as usize] - o[d0 as usize]) * 1440 + (u1 - u0)) as f64;
        }
    }
    (now - then) as f64
}

// leg fields (strategy.LEG_FIELDS, in order)
const F_ENTERED: i32 = 13;
const F_EXITED: i32 = 14;
const F_EXITED_PROFIT: i32 = 15;
const F_EXITED_LOSS: i32 = 16;
const F_MOVED_TO_COST: i32 = 17;
const F_SL_TRAILS: i32 = 18;

/// (kind, a, b, u, v, at_open, day, case) → 1 a leg added at the next row · 0 none · −1 Python failed
/// kinds: 1 an adjustment opens (a = adjustment, b = action) · 2 a re-entry (a = row, b = at cost) · 3 an entry leg (a = leg, u = signal
/// minute, v = fill minute; a = 0 starts a new trade) · 4 a held leg's next day (a = row) · 5 had today no options at all? (and forget it)
pub type Cb = extern "C" fn(i32, i32, i32, i32, i32, i32, i32, i32) -> i32;

#[derive(Clone, Copy)]
enum Node {
    Const(f64),
    Num(f64, u8), // a knob's number (Case.boxed): its place among the case's
    Arr(usize),
    Clock,
    Leg(i64, i32),
    Math(i32),
    Bit(usize), // (2026-12-27) a Signal inside a condition that also reads a leg: its condition array, read as 1 / 0
}

#[derive(Clone)]
struct Term {
    op: i32,
    join: i32,
    left: Vec<Node>,
    right: Vec<Node>,
    num: u8, // a knob's number in it: 0 none · 1 the left side is it · 2 the right side is it · 3 inside a formula, or both
}

struct Cond {
    kind: i32, // 0 none (false) · 1 an all-minutes array · 2 worked out minute by minute · 3 touched inside the minute (sim.touches, 2026-12-24)
    clock: bool,
    arr: usize,
    nc: bool,
    arr_nc: usize,
    slot: usize,
    terms: Vec<Term>,
}

impl Cond {
    /// the Signals its terms read (Node::Bit): their pointers' places
    fn sig_ptrs(&self) -> impl Iterator<Item = usize> + '_ {
        self.terms.iter().flat_map(|t| t.left.iter().chain(&t.right)).filter_map(|n| match *n {
            Node::Bit(p) => Some(p),
            _ => None,
        })
    }
}

struct Adj {
    cond: Cond,
    actions: Vec<(i32, i64)>, // (0 close, leg no) · (1 open, −)
    opens_any: bool,
    gate: i64, // round 70 (the adjustment mutation on Rust): a condition array ANDed after its own condition (−1 none) — the genes added
}

pub(crate) struct Case {
    gate: bool,
    tsl: Option<(i32, f64)>,
    ttp: Option<(i32, f64)>,
    dsl: f64,
    dtp: f64,
    entries: Vec<usize>,
    exit: Cond,
    adjs: Vec<Adj>,
    maxt: usize,
    own: i64,      // this case's entry array (in its pointer table), −1 none
    nlegs: usize,  // its entry legs
    entry_nc: i64, // its entry read with the clock a minute earlier (in its pointer table), −1 none
    // 2026-12-25 (sweep.rs): bit k = the settings change adjustment k's condition — a remembered trade then keeps the minutes it was asked at
    // instead of being the trade of one such condition only
    pub(crate) asked: u32,
    // 2026-12-25 (sweep.rs): bit j = entry leg j's stop loss / target / trail are the settings' own, and nothing else reads them: a trade is
    // remembered by how that leg would close BY ITSELF (minute, price, why) — every pair of numbers that closes it the same is one trade
    pub(crate) solo: u32,
    // 2026-12-25 (sweep.rs, bits.rs Boxes): the numbers inside its minute-by-minute conditions and its trade targets that the settings change,
    // this setting's values; boxed = a trade is remembered with the ranges they may move in
    pub(crate) nums: Vec<f64>,
    pub(crate) seen: Vec<bool>, // (of the places asked for: is it such a number?)
    pub(crate) boxed: bool,
    tsl_n: i32,
    ttp_n: i32,
}

/// one row of a mutation candidate's Exit when that reads a leg (sweep.rs Mix, 2026-12-30): a row of the template — the person's own, or a time of
/// day (its place there, its comparison; −1 as it is) — or an added indicator row, ready as bits (its pointer's place)
pub(crate) enum ExRow {
    Own(usize, i32),
    Bits(usize),
}

impl Case {
    /// (2026-12-30, the genetic mutation) this candidate's Exit reads no leg: a bitset like every other one, at places at and at + 1 (the
    /// second with the clock a minute earlier)
    pub(crate) fn exit_bits(&mut self, at: usize) {
        self.exit = Cond { kind: 1, clock: true, arr: at, nc: true, arr_nc: at + 1, slot: 0, terms: Vec::new() };
    }
    pub(crate) fn exit_none(&mut self) {
        self.exit = Cond { kind: 0, clock: false, arr: 0, nc: false, arr_nc: 0, slot: 0, terms: Vec::new() };
    }
    /// … it reads a leg: worked out minute by minute from its rows (joins: before each row after the first, 1 = OR), as the template's is
    pub(crate) fn exit_rows(&mut self, rows: &[ExRow], joins: &[u8], clock: bool) -> Result<(), i32> {
        if rows.len() > self.maxt || self.exit.kind != 2 {
            return Err(-3);
        }
        let mut terms = Vec::with_capacity(rows.len());
        for (k, r) in rows.iter().enumerate() {
            let join = if k == 0 { 0 } else { (joins[k - 1] != 0) as i32 };
            terms.push(match *r {
                ExRow::Own(j, op) => {
                    let mut t = self.exit.terms.get(j).ok_or(-3)?.clone();
                    t.join = join;
                    if op >= 0 {
                        t.op = op;
                    }
                    t
                }
                ExRow::Bits(p) => Term { op: 5, join, left: vec![Node::Bit(p)], right: Vec::new(), num: 0 },
            });
        }
        self.exit.terms = terms;
        self.exit.clock = clock;
        Ok(())
    }
    /// adjustment k may be asked (Case.asked): its condition is one bitset, its clock copy (if it reads the clock) another
    pub(crate) fn askable(&self, k: usize) -> bool {
        let a = &self.adjs[k];
        k < 32 && a.gate < 0 && a.cond.kind == 1 && (!a.cond.clock || a.cond.nc)
    }
    /// a condition of this case reads where a leg's stop stands (moved to cost, stop-loss trails): not only how the leg closes
    pub(crate) fn reads_stop(&self) -> bool {
        let f = |c: &Cond| c.terms.iter().any(|t| t.left.iter().chain(&t.right).any(|n| matches!(n, Node::Leg(_, F_MOVED_TO_COST | F_SL_TRAILS))));
        f(&self.exit) || self.adjs.iter().any(|a| f(&a.cond))
    }
    pub(crate) fn adjs_n(&self) -> usize {
        self.adjs.len()
    }
    /// the places of adjustment k's pointers
    pub(crate) fn adj_ptrs(&self, k: usize) -> Vec<usize> {
        let c = &self.adjs[k].cond;
        if c.clock && c.nc { vec![c.arr, c.arr_nc] } else { vec![c.arr] }
    }

    /// pointer j of this case is read outside a trade's own minutes too — the entry search, the entry read a minute earlier, the "another
    /// entry while waiting" check (the sweep's "same output" check compares such a condition whole)
    pub(crate) fn reads_all_day(&self, j: usize) -> bool {
        // (a touched adjustment reads its Signals a minute earlier than the trade's own minutes: compared whole)
        self.own == j as i64 || self.entry_nc == j as i64 || self.entries.contains(&j)
            || self.adjs.iter().any(|a| a.cond.kind == 3 && a.cond.sig_ptrs().any(|p| p == j))
    }
}

/// a condition array at minute i: bool bytes (lc_run / lc_manage, numpy's arrays) or bits (the sweep: bit i of word i / 64)
#[inline]
pub(crate) unsafe fn on(p: u64, i: usize, bits: bool) -> bool {
    if bits {
        if p & 1 != 0 {
            return (*((p & !1) as *const crate::bits::Lazy)).get(i); // (2026-12-25) a candidate's condition, joined where it is read
        }
        (*(p as *const u64).add(i >> 6) >> (i & 63)) & 1 != 0
    } else {
        *(p as *const u8).add(i) != 0
    }
}

#[derive(Clone, Copy)]
struct DaySer {
    di: i64,
    p: u64,
    rs: usize,
    cs: usize,
}

struct Rd<'a> {
    v: &'a [f64],
    i: usize,
    nums: &'a [usize], // the knobs' places in it (parse_case_nums)
    seen: Vec<bool>,
}

impl<'a> Rd<'a> {
    fn f(&mut self) -> Result<f64, i32> {
        let x = *self.v.get(self.i).ok_or(-3)?;
        self.i += 1;
        Ok(x)
    }
    fn n(&mut self) -> Result<i64, i32> {
        Ok(self.f()? as i64)
    }
    /// is the number at place `at` a knob's (→ which of them, else −1)
    fn num(&mut self, at: usize) -> i32 {
        match self.nums.iter().position(|&x| x == at) {
            Some(j) => {
                self.seen[j] = true;
                j as i32
            }
            None => -1,
        }
    }
    fn nodes(&mut self) -> Result<Vec<Node>, i32> {
        let k = self.n()?;
        let mut out = Vec::with_capacity(k as usize);
        for _ in 0..k {
            let at = self.i + 1;
            let (code, a, b) = (self.n()?, self.f()?, self.f()?);
            out.push(match code {
                1 => match self.num(at) {
                    j if j >= 0 => Node::Num(a, j as u8),
                    _ => Node::Const(a),
                },
                2 => Node::Arr(a as usize),
                3 => Node::Clock,
                4 => Node::Leg(a as i64, b as i32),
                5 => Node::Math(a as i32),
                6 => Node::Bit(a as usize),
                _ => return Err(-3),
            });
        }
        Ok(out)
    }
    fn cond(&mut self) -> Result<Cond, i32> {
        let kind = self.n()? as i32;
        let clock = self.n()? != 0;
        let arr = self.n()?;
        let nc = self.n()? != 0;
        let arr_nc = self.n()?;
        let slot = self.n()? as usize;
        let nt = self.n()?;
        let mut terms = Vec::with_capacity(nt as usize);
        for _ in 0..nt {
            let op = self.n()? as i32;
            let join = self.n()? as i32;
            let left = self.nodes()?;
            let right = self.nodes()?;
            let has = |v: &[Node]| v.iter().any(|n| matches!(n, Node::Num(..)));
            let num = match (has(&left), has(&right)) {
                (false, false) => 0,
                (true, false) if left.len() == 1 => 1,
                (false, true) if right.len() == 1 => 2,
                _ => 3,
            };
            terms.push(Term { op, join, left, right, num });
        }
        Ok(Cond { kind, clock, arr: arr.max(0) as usize, nc, arr_nc: arr_nc.max(0) as usize, slot, terms })
    }
    fn case(&mut self) -> Result<Case, i32> {
        if self.n()? != 4 {
            return Err(-3);
        }
        let gate = self.n()? != 0;
        let (tsl_n, ttp_n) = (self.num(4), self.num(7));
        let tsl = if self.n()? != 0 { Some((self.n()? as i32, self.f()?)) } else { self.f()?; self.f()?; None };
        let ttp = if self.n()? != 0 { Some((self.n()? as i32, self.f()?)) } else { self.f()?; self.f()?; None };
        let dsl = self.f()?;
        let dtp = self.f()?;
        let ne = self.n()?;
        let mut entries = Vec::new();
        for _ in 0..ne {
            entries.push(self.n()? as usize);
        }
        let maxt = self.n()? as usize;
        let exit = self.cond()?;
        let na = self.n()?;
        let mut adjs = Vec::new();
        for _ in 0..na {
            let cond = self.cond()?;
            let nx = self.n()?;
            let mut actions = Vec::new();
            for _ in 0..nx {
                actions.push((self.n()? as i32, self.n()?));
            }
            let opens_any = self.n()? != 0;
            let gate = self.n()?;
            adjs.push(Adj { cond, actions, opens_any, gate });
        }
        let own = self.n()?;
        let nlegs = self.n()? as usize;
        let entry_nc = self.n()?;
        Ok(Case { gate, tsl, ttp, dsl, dtp, entries, exit, adjs, maxt, own, nlegs, entry_nc, asked: 0, solo: 0, nums: self.nums.iter().map(|&x| self.v[x]).collect(),
                  seen: std::mem::take(&mut self.seen), boxed: false, tsl_n, ttp_n })
    }
}

const BX0: crate::bits::Range = ([f64::NEG_INFINITY; crate::bits::NB], [f64::INFINITY; crate::bits::NB]);

struct K<'a> {
    lf: *mut f64,
    lp: *mut u64,
    n: usize,
    cap: usize,
    by_no: *mut i64,
    nby: usize,
    done: *mut u8,
    mem: *mut f64,
    ptrs: &'a [u64],
    case: &'a Case,
    di: i64,
    at_signal: bool,
    slip: f64,
    first: i64,
    cb: Option<Cb>,
    live: Vec<usize>,
    ci: i32,
    days: *mut Vec<Vec<DaySer>>, // lc_run: each row's minutes per day (the trade's illiquid check); null for lc_manage
    nat: *mut Native,            // lc_run: legs opened in Rust (null: through the callback)
    bits: bool,                  // the condition arrays are bitsets (the sweep)
    pc: std::cell::RefCell<Vec<(u64, i64, f64)>>, // price(): per row (its minutes' address, minutes scanned, the last close among them)
    last_u: i64,
    tc: std::cell::RefCell<Vec<f64>>, // (2026-12-20, lazy path) per row: the best move its trailing stop was last worked out from
    lazy: bool, // (2026-12-20) the backtest / sweep path: a term whose answer cannot change the condition is not worked out (lc_manage: off)
    evs: Vec<Step>,     // (2026-12-25) … and the asked adjustments that said yes, in order
    bx: std::cell::UnsafeCell<crate::bits::Range>, // (Case.boxed) the ranges this trade's numbers may move in with the same answers so far
    adj_at: i64,        // the last global minute its adjustments were asked at
    ask: Option<Reads>, // (2026-12-25) the minutes this trade asked for an exit / a new entry (run_days, trades remembered); None: not noted
    now: bool,          // (2027-01-01) an adjustment's new leg at the signal's price ("Immediate"), not a step later (sim.Run.adj_now)
    ticks: bool,        // (2026-12-31) Quantman's four steps a minute (sim.Run.ticks): backtests filled at the signal
    start: i64,         // the day's first signal minute (the run's start)
    nm: i64, // minutes in this market's day                 // manage(): the last minute it looked at (the sweep's "same output" check reads the minutes m0 … last_u)
}

impl<'a> K<'a> {
    #[inline]
    fn g(&self, i: usize, f: usize) -> f64 {
        unsafe { *self.lf.add(i * LF + f) }
    }
    #[inline]
    fn s(&self, i: usize, f: usize, v: f64) {
        unsafe { *self.lf.add(i * LF + f) = v }
    }
    #[inline]
    fn px(&self, i: usize, u: i64, f: usize) -> f32 {
        unsafe {
            let p = *self.lp.add(i) as *const f32;
            *p.add(u as usize * self.g(i, RS) as usize + f * self.g(i, CS) as usize)
        }
    }
    #[inline]
    fn open(&self, i: usize) -> bool {
        self.g(i, OPEN) != 0.0
    }
    #[inline]
    fn waiting(&self, i: usize) -> bool {
        let w = self.g(i, WAIT);
        w == 1.0 || w == -1.0
    }
    fn any_open(&self) -> bool {
        (0..self.n).any(|i| self.open(i))
    }
    fn any_open_or_wait(&self) -> bool {
        (0..self.n).any(|i| self.open(i) || self.waiting(i))
    }
    fn by(&self, no: i64) -> i64 {
        if no >= 0 && (no as usize) < self.nby {
            unsafe { *self.by_no.add(no as usize) }
        } else {
            -1
        }
    }
    fn set_by(&self, no: i64, row: usize) {
        if no >= 0 && (no as usize) < self.nby {
            unsafe { *self.by_no.add(no as usize) = row as i64 }
        }
    }

    /// lc_run: the row's minutes on this day (sim's L["s"][di])
    fn note_day(&self, row: usize) {
        if self.days.is_null() {
            return;
        }
        let days = unsafe { &mut *self.days };
        while days.len() <= row {
            days.push(Vec::new());
        }
        let ser = DaySer { di: self.di, p: unsafe { *self.lp.add(row) }, rs: self.g(row, RS) as usize, cs: self.g(row, CS) as usize };
        match days[row].iter_mut().find(|d| d.di == self.di) {
            Some(d) => *d = ser,
            None => days[row].push(ser),
        }
    }

    /// sim.Run.price
    fn price(&self, i: usize, u: i64, f: usize) -> f64 {
        let v = self.px(i, u, f);
        if !v.is_nan() {
            return v as f64;
        }
        // the latest close before minute u: remembered per row as the minutes move forward (the same answer as scanning back)
        let p = unsafe { *self.lp.add(i) };
        let found = {
            let mut pc = self.pc.borrow_mut();
            if pc.len() <= i {
                pc.resize(i + 1, (0, 0, f64::NAN));
            }
            let e = &mut pc[i];
            if e.0 != p || e.1 > u {
                *e = (p, 0, f64::NAN);
            }
            while e.1 < u {
                let c = self.px(i, e.1, 3);
                if !c.is_nan() {
                    e.2 = c as f64;
                }
                e.1 += 1;
            }
            e.2
        };
        if !found.is_nan() {
            return found;
        }
        let last = self.g(i, LAST);
        if last.is_nan() {
            self.g(i, ENTRY)
        } else {
            last
        }
    }

    /// sim.FIELD: the price at step j inside a minute — its open, then along the index the high, the low (a PE's low first)
    fn step_px(&self, i: usize, u: i64, j: i64) -> f64 {
        let f = if self.g(i, LOWF) != 0.0 { [0, 2, 1][j as usize] } else { j as usize };
        let v = self.px(i, u, f);
        if !v.is_nan() { v as f64 } else if u == 0 { self.price(i, 0, 0) } else { self.price(i, u - 1, 3) }
    }

    /// sim.Run.cond_step: a condition at a step inside minute u — bits / arrays of the last closed minute i = u − 1, a leg's numbers at the
    /// step's first price; a crossing comes at a close only
    fn cond_step(&self, c: &Cond, i: usize, u: i64) -> bool {
        match c.kind {
            0 => return false,
            1 => return unsafe { on(self.ptrs[c.arr], i, self.bits) },
            _ => {}
        }
        let mut cur = false;
        for (k, t) in c.terms.iter().enumerate() {
            let v = match t.op {
                7 | 8 => false,
                9 => true,
                10 => false,
                _ => {
                    let a = self.eval_at(&t.left, i, u, false, 0);
                    let b = self.eval_at(&t.right, i, u, false, 0);
                    let v = !a.is_nan() && !b.is_nan() && match t.op {
                        0 => a > b,
                        1 => a < b,
                        2 => a >= b,
                        3 => a <= b,
                        4 => (a - b).abs() < 1e-9,
                        5 => a >= 0.5,
                        _ => a < 0.5,
                    };
                    if t.num != 0 && self.case.boxed {
                        self.heard(t, a, b, v);
                    }
                    v
                }
            };
            cur = if k == 0 { v } else if t.join == 0 { cur && v } else { cur || v };
        }
        cur
    }

    /// sim.Run.early: right after a leg opened in minute u, at the next step j — Exit when (leave), then the adjustments that only close legs
    /// → did Exit when close the trade
    fn early(&mut self, u: i64, j: i64, leave: bool) -> bool {
        let case = self.case;
        let gi = (self.di * self.nm + u - 1) as usize;
        if leave && self.any_open() {
            if let Some(r) = self.ask.as_mut() {
                r.exit(gi as u32);
            }
            if self.cond_step(&case.exit, gi, u) {
                for i in 0..self.n {
                    if self.open(i) {
                        let p = self.step_px(i, u, j);
                        self.close(i, p, u, R_EXIT);
                        self.s(i, XT, j as f64);
                    }
                }
                return true;
            }
        }
        self.adj_at = gi as i64;
        for (k, a) in case.adjs.iter().enumerate() {
            if unsafe { *self.done.add(k) != 0 } || a.cond.kind == 3 || a.actions.iter().any(|&(w, _)| w != 0)
                || !a.actions.iter().any(|&(_, no)| { let r = self.by(no); r >= 0 && self.open(r as usize) })
                || !self.cond_step(&a.cond, gi, u)
                || (a.gate >= 0 && !unsafe { on(self.ptrs[a.gate as usize], gi, self.bits) })
            {
                continue;
            }
            unsafe { *self.done.add(k) = 1 };
            if k < 32 && case.asked >> k & 1 != 0 {
                let clk = self.by_clock(&a.cond, gi, u);
                if let Some(r) = self.ask.as_mut() {
                    self.evs.push(Step { at: gi as u32, k: k as u32, clk, rd: std::mem::take(r) });
                }
            }
            for &(_, no) in &a.actions {
                let row = self.by(no);
                if row >= 0 && self.open(row as usize) {
                    let p = self.step_px(row as usize, u, j);
                    self.close(row as usize, p, u, R_ADJ + k as f64);
                    self.s(row as usize, XT, j as f64);
                }
            }
        }
        false
    }

    /// a closed leg whose re-entry is due at this minute's close (sim.Run.comes_back; its wait not begun yet)
    fn comes_back(&self, i: usize) -> bool {
        if self.g(i, RE_HAS) == 0.0 || self.g(i, RE_LEFT) <= 0.0 || self.g(i, WAIT) != W_ABSENT {
            return false;
        }
        let r = self.g(i, REASON);
        match self.g(i, RE_AFTER) as i32 {
            0 => r == R_SL || r == R_TSL,
            1 => r == R_TP,
            _ => r == R_SL || r == R_TSL || r == R_TP,
        }
    }

    /// sim.Run.fill
    fn fill(&self, i: usize, u: i64, at_open: bool) -> f64 {
        if self.at_signal && u > 0 && !at_open {
            self.price(i, u - 1, 3)
        } else {
            self.price(i, u, 0)
        }
    }

    /// sim.Run.close
    fn close(&self, i: usize, px: f64, u: i64, why: f64) {
        self.s(i, XT, -1.0);
        let d = self.g(i, DIR);
        let fill = px * (1.0 - d * self.slip);
        self.s(i, OPEN, 0.0);
        self.s(i, EXIT, fill);
        self.s(i, EXIT_M, u as f64);
        self.s(i, XG, (self.di * self.nm + u) as f64);
        self.s(i, REASON, why);
        self.s(i, PNL, (fill - self.g(i, ENTRY)) * d * self.g(i, QTY));
    }

    /// sim.Run.trail
    fn trail(&self, i: usize, u: i64) {
        let (d, e) = (self.g(i, DIR), self.g(i, ENTRY));
        let ext = self.px(i, u, if d == 1.0 { 1 } else { 2 });
        if ext.is_nan() || e <= 0.0 {
            return;
        }
        let b = py_max(self.g(i, BEST), d * (ext as f64 - e) / e * 100.0);
        self.s(i, BEST, b);
        if self.lazy {
            // (2026-12-20 profile: the trail's floor-division + two Python roundings every minute were ~16 % of the kernel) — the new stop
            // depends only on the best move and the leg's fixed numbers, and in a backtest a leg's stop is written only when it opens and
            // here: worked out once from this best, it moved the stop then (or the stop was already past it) — the same best changes nothing
            let mut tc = self.tc.borrow_mut();
            if tc.len() <= i {
                tc.resize(i + 1, f64::NAN);
            }
            if tc[i] == b {
                return;
            }
            tc[i] = b;
        }
        let (x, y) = (self.g(i, TX), self.g(i, TY));
        let new;
        if self.g(i, BOOK) != 0.0 {
            let (p1, p2) = (self.g(i, P1), self.g(i, P2));
            if b < p1 {
                return;
            }
            new = e * (1.0 + d * p2 / 100.0) + d * py_floordiv(b - p1, x).trunc() * y / 100.0 * e;
        } else {
            let steps = py_floordiv(b, x).trunc();
            let sl0 = self.g(i, SL0);
            if steps <= 0.0 || sl0.is_nan() {
                return;
            }
            new = sl0 + d * steps * y / 100.0 * e;
        }
        let new = crate::pyf::on_tick_t(new, d as i32, self.g(i, TICK));
        let sl = self.g(i, SL);
        if sl.is_nan() || d * (new - sl) > 1e-9 {
            self.s(i, SL, new);
            self.s(i, TRAILS, self.g(i, TRAILS) + 1.0);
        }
    }

    /// Lens Live (owner 2026-12-11: "TP, TSL and SL live, tick based"): the stop watcher's events of minute u for the open legs (sim.Run.tick_stops,
    /// line for line) — the trailing stop's moves, then a stop loss / take profit at the tick's price; an event before the leg's entry minute
    /// counts in it. → false when no live events are set (the backtest's own minute rules below)
    fn tick_stops(&self, live: &[usize], u: i64) -> bool {
        LIVE_EV.with(|c| {
            let b = c.borrow();
            let ev = match b.as_ref() {
                Some(v) => v,
                None => return false,
            };
            for &i in live {
                let em = self.g(i, EG) as i64 - self.di * self.nm;
                for e in ev.chunks_exact(LIVE_EVN) {
                    if e[0] as usize != i || (e[1] as i64).max(em) != u || !self.open(i) {
                        continue;
                    }
                    if !e[4].is_nan() {
                        self.s(i, SL, e[4]);
                    }
                    self.s(i, BEST, e[5]);
                    self.s(i, TRAILS, e[6]);
                    if e[2] == 2.0 {
                        self.close(i, e[3], u, if e[6] != 0.0 { R_TSL } else { R_SL });
                    } else if e[2] == 4.0 {
                        self.close(i, e[3], u, R_TP);
                    } else if e[2] == 5.0 {
                        self.close(i, e[3], u, R_MAN);
                    } else if e[2] >= 10.0 {
                        // Lens Live: closed by adjustment kind − 10, right after another leg was out (paper.linked; 2027-01-01)
                        self.close(i, e[3], u, R_ADJ + e[2] - 10.0);
                        if ((e[2] - 10.0) as usize) < self.case.adjs.len() {
                            unsafe { *self.done.add((e[2] - 10.0) as usize) = 1 };
                        }
                    }
                }
            }
            true
        })
    }

    /// sim.Run.stops — a stop / target is compared IN FLOAT32 with the minute's price (numpy 2: np.float32 <= Python float)
    fn stops(&self, live: &[usize], u: i64) {
        if self.tick_stops(live, u) {
            return;
        }
        for &i in live {
            let o = self.px(i, u, 0);
            if o.is_nan() {
                continue;
            }
            let (s0, t0) = (self.g(i, SL), self.g(i, TP));
            self.leg_stops(i, u, o);
            // past its level at the minute's first price already: closed at that step (Quantman's :14), not at the low / high
            if self.ticks && !self.open(i) {
                let up = self.g(i, DIR) == 1.0;
                let past = if self.g(i, REASON) == R_TP {
                    if up { o >= t0 as f32 } else { o <= t0 as f32 }
                } else {
                    !s0.is_nan() && if up { o <= s0 as f32 } else { o >= s0 as f32 }
                };
                if past {
                    self.s(i, XT, 0.0);
                }
            }
        }
    }

    /// sim.Run.leg_stops: stops for one open leg (o = its minute's open)
    #[inline]
    fn leg_stops(&self, i: usize, u: i64, o: f32) {
        {
            let (h, l) = (self.px(i, u, 1), self.px(i, u, 2));
            let gap = !self.at_signal || (u == 0 && (self.g(i, EG) as i64) < self.di * self.nm);
            // owner 2026-12-02: Quantman's minute = the index open → high → low → close (a PE low first). The leg's favourable extreme first
            // (a CE / future bought, a PE sold) and the open not past the stop: a target there closes it, else the trail moves before the stop
            let d = self.g(i, DIR);
            let sl0 = self.g(i, SL);
            if (self.g(i, LOWF) == 0.0) == (d == 1.0) && !(!sl0.is_nan() && if d == 1.0 { o <= sl0 as f32 } else { o >= sl0 as f32 }) {
                let tp = self.g(i, TP);
                if !tp.is_nan() && (if d == 1.0 { h >= tp as f32 } else { l <= tp as f32 }) {
                    let p = if !gap {
                        tp
                    } else if d == 1.0 {
                        if (tp as f32) > o { tp } else { o as f64 }
                    } else if (tp as f32) < o {
                        tp
                    } else {
                        o as f64
                    };
                    self.close(i, p, u, R_TP);
                    return;
                }
                if self.g(i, TRAIL) != 0.0 {
                    self.trail(i, u);
                }
            }
            let later = self.at_signal && u > 0 && (self.g(i, EG) as i64) < self.di * self.nm; // a held trade's later minute: its worst price
            let (sl, tp) = (self.g(i, SL), self.g(i, TP));
            let sl_why = if self.g(i, TRAILS) != 0.0 { R_TSL } else { R_SL };
            if self.g(i, DIR) == 1.0 {
                if !sl.is_nan() && l <= sl as f32 {
                    // float(min(o, sl)): sl when sl < o (in float32), else the open
                    let p = if gap { if (sl as f32) < o { sl } else { o as f64 } } else if later { l as f64 } else { sl };
                    self.close(i, p, u, sl_why);
                } else if !tp.is_nan() && h >= tp as f32 {
                    let p = if gap { if (tp as f32) > o { tp } else { o as f64 } } else { tp };
                    self.close(i, p, u, R_TP);
                }
            } else if !sl.is_nan() && h >= sl as f32 {
                let p = if gap { if (sl as f32) > o { sl } else { o as f64 } } else if later { h as f64 } else { sl };
                self.close(i, p, u, sl_why);
            } else if !tp.is_nan() && l <= tp as f32 {
                let p = if gap { if (tp as f32) < o { tp } else { o as f64 } } else { tp };
                self.close(i, p, u, R_TP);
            }
            if self.open(i) && self.g(i, TRAIL) != 0.0 {
                self.trail(i, u);
            }
        }
    }

    /// sim.Run.mtm
    fn mtm(&self, u: i64) -> (f64, f64, f64) {
        let (mut pnl, mut pts, mut money) = (0.0f64, 0.0f64, 0.0f64);
        for i in 0..self.n {
            let px = if !self.open(i) { self.g(i, EXIT) } else { self.price(i, u, 3) };
            let x = self.g(i, DIR) * (px - self.g(i, ENTRY));
            pnl += x * self.g(i, QTY);
            pts += x;
            money += self.g(i, ENTRY) * self.g(i, QTY);
        }
        (pnl, pts, money)
    }

    /// sim.Run.leg_value(…, at): the leg's number at the minute's close (3), low (2) or high (1)
    fn leg_value_at(&self, no: i64, field: i32, u: i64, at: usize) -> f64 {
        let row = self.by(no);
        let g = self.di * self.nm + u;
        if row < 0 || g < self.g(row as usize, EG) as i64 {
            return match field {
                F_ENTERED | F_EXITED | F_EXITED_PROFIT | F_EXITED_LOSS | F_MOVED_TO_COST | F_SL_TRAILS => 0.0,
                _ => f64::NAN,
            };
        }
        let i = row as usize;
        let xg = self.g(i, XG);
        let closed = !self.open(i) && xg >= 0.0 && g >= xg as i64;
        let (d, e, qty) = (self.g(i, DIR), self.g(i, ENTRY), self.g(i, QTY));
        let ltp = self.price(i, u, at);
        let pts = d * ((if closed { self.g(i, EXIT) } else { ltp }) - e);
        match field {
            0 => if e != 0.0 { 100.0 * pts / e } else { f64::NAN },
            1 => if e != 0.0 { -100.0 * pts / e } else { f64::NAN },
            2 => pts * qty,
            3 => -pts * qty,
            4 => pts,
            5 => -pts,
            6 => e,
            7 => if closed { self.g(i, EXIT) } else { f64::NAN },
            8 => ltp,
            9 => self.g(i, EM),
            10 => if closed { self.g(i, EXIT_M) } else { f64::NAN },
            11 => clock_gap(self.nm, g, self.g(i, EG) as i64),
            12 => if closed { clock_gap(self.nm, g, xg as i64) } else { f64::NAN },
            F_ENTERED => 1.0,
            F_EXITED => if closed { 1.0 } else { 0.0 },
            F_EXITED_PROFIT => if closed && self.g(i, PNL) > 0.0 { 1.0 } else { 0.0 },
            F_EXITED_LOSS => if closed && self.g(i, PNL) < 0.0 { 1.0 } else { 0.0 },
            F_MOVED_TO_COST => {
                let sl = self.g(i, SL);
                if !sl.is_nan() && d * (sl - e) >= -1e-9 { 1.0 } else { 0.0 }
            }
            F_SL_TRAILS => self.g(i, TRAILS),
            _ => f64::NAN,
        }
    }

    #[inline(always)]
    fn leaf(&self, nd: &Node, i: usize, u: i64, noclk: bool, at: usize) -> f64 {
        match *nd {
            Node::Const(v) | Node::Num(v, _) => v,
            Node::Arr(p) => unsafe { *(self.ptrs[p] as *const f64).add(i) },
            Node::Clock => (((i as i64 % self.nm) + 1) % self.nm) as f64 - if noclk { 1.0 } else { 0.0 },
            Node::Leg(no, f) => self.leg_value_at(no, f, u, at),
            Node::Math(_) => f64::NAN,
            Node::Bit(p) => if unsafe { on(self.ptrs[p], i, self.bits) } { 1.0 } else { 0.0 },
        }
    }

    /// sim.Run.sval over a postfix program. (2026-12-20, profile of the adjustment research: this function + a 512-byte memset of its
    /// stack on every side of every term every minute were ~47 % of the kernel) — a one-node side is read directly; the stack is not
    /// cleared (every slot read was written first: a valid postfix program); the same numbers in the same order
    #[inline]
    fn eval(&self, nodes: &[Node], i: usize, u: i64, noclk: bool) -> f64 {
        self.eval_at(nodes, i, u, noclk, 3)
    }

    /// … a leg's numbers at the minute's price `at` (3 the close, 0 the first price)
    fn eval_at(&self, nodes: &[Node], i: usize, u: i64, noclk: bool, at: usize) -> f64 {
        if nodes.len() == 1 {
            return self.leaf(&nodes[0], i, u, noclk, at);
        }
        let mut st = [std::mem::MaybeUninit::<f64>::uninit(); 64];
        let mut sp = 0usize;
        for nd in nodes {
            let v = match *nd {
                Node::Math(op) => {
                    let (x, y) = unsafe { (st[sp - 2].assume_init(), st[sp - 1].assume_init()) };
                    sp -= 2;
                    match op {
                        0 => x + y,
                        1 => x - y,
                        2 => x * y,
                        _ => if y != 0.0 || y.is_nan() { x / y } else { f64::NAN },
                    }
                }
                _ => self.leaf(nd, i, u, noclk, at),
            };
            st[sp] = std::mem::MaybeUninit::new(v);
            sp += 1;
        }
        unsafe { st[0].assume_init() }
    }

    /// a comparison of x with knob number j answered `yes` (op as x op number): the range the number may move in with the same answer
    #[inline]
    fn narrow(&self, j: usize, op: i32, x: f64, v: f64, yes: bool) {
        use crate::bits::{dn, up};
        if x.is_nan() {
            return; // (no number changes that answer: false)
        }
        let (lo, hi) = unsafe { &mut *self.bx.get() };
        let (lo, hi) = (&mut lo[j], &mut hi[j]);
        match (op, yes) {
            (0, true) => if x <= *hi { *hi = dn(x) },                              // x > n
            (0, false) => if x > *lo { *lo = x },
            (1, true) => if x >= *lo { *lo = up(x) },                              // x < n
            (1, false) => if x < *hi { *hi = x },
            (2, true) => if x < *hi { *hi = x },                                   // x >= n
            (2, false) => if x >= *lo { *lo = up(x) },
            (3, true) => if x > *lo { *lo = x },                                   // x <= n
            (3, false) => if x <= *hi { *hi = dn(x) },
            _ => {
                *lo = v; // (is equal to, crossings: this number only)
                *hi = v;
            }
        }
    }

    /// a term with a knob's number in it, just answered (a, b its two sides)
    #[cold]
    #[inline(never)]
    fn heard(&self, t: &Term, a: f64, b: f64, yes: bool) {
        match (t.num, &t.left[..], &t.right[..]) {
            (2, _, &[Node::Num(v, j)]) => self.narrow(j as usize, t.op, a, v, yes),
            (1, &[Node::Num(v, j)], _) => self.narrow(j as usize, match t.op { 0 => 1, 1 => 0, 2 => 3, 3 => 2, o => o }, b, v, yes),
            _ => for n in t.left.iter().chain(&t.right) {
                if let Node::Num(v, j) = *n {
                    let (lo, hi) = unsafe { &mut *self.bx.get() };
                    lo[j as usize] = v;
                    hi[j as usize] = v;
                }
            },
        }
    }

    /// sim.Run.cond_at worked out from the terms (every term read, its pair remembered for the crossings)
    /// (half 1: its pairs remembered apart — with the clock a minute earlier, and a touched condition at the minute's close)
    fn cond_terms(&self, c: &Cond, i: usize, u: i64, noclk: bool, half: usize) -> bool {
        let slot = c.slot + half;
        let mut cur = false;
        for (k, t) in c.terms.iter().enumerate() {
            // (2026-12-20) the conditions join left to right: after a false, an AND term cannot change the answer, after a true an OR
            // term cannot — such a term is not worked out, unless it is a crossing (it must remember this minute's pair for the next) or
            // the first. A switched-off term (ops 9 / 10) needs no numbers. Reading a leg's number has no other effect, so the same answer
            if self.lazy && k > 0 && t.op != 7 && t.op != 8 && (if t.join == 0 { !cur } else { cur }) {
                continue;
            }
            if self.lazy && (t.op == 9 || t.op == 10) {
                cur = if k == 0 { t.op == 9 } else if t.join == 0 { cur && t.op == 9 } else { cur || t.op == 9 };
                continue;
            }
            let a = self.eval(&t.left, i, u, noclk);
            let b = self.eval(&t.right, i, u, noclk);
            let m = (slot * self.case.maxt + k) * 3;
            let (ph, p0, p1) = unsafe { (*self.mem.add(m), *self.mem.add(m + 1), *self.mem.add(m + 2)) };
            unsafe {
                *self.mem.add(m) = 1.0;
                *self.mem.add(m + 1) = a;
                *self.mem.add(m + 2) = b;
            }
            // ops 9 / 10 (round 70): a term switched off by the adjustment mutation — always true / false, the neutral of the join it sits in
            // (deleting term i and its join, as adjres.AdjMut.build does, reads the same left to right)
            let v = if t.op == 9 {
                true
            } else if t.op == 10 {
                false
            } else if a.is_nan() || b.is_nan() {
                false
            } else {
                match t.op {
                    0 => a > b,
                    1 => a < b,
                    2 => a >= b,
                    3 => a <= b,
                    4 => (a - b).abs() < 1e-9,
                    5 => a >= 0.5,
                    6 => a < 0.5,
                    7 => ph != 0.0 && !(p0.is_nan() || p1.is_nan()) && p0 <= p1 && a > b,
                    _ => ph != 0.0 && !(p0.is_nan() || p1.is_nan()) && p0 >= p1 && a < b,
                }
            };
            if t.num != 0 && self.case.boxed {
                self.heard(t, a, b, v);
            }
            cur = if k == 0 { v } else if t.join == 0 { cur && v } else { cur || v };
        }
        cur
    }

    /// one side of a touched term (sim.Run.cond_touch): a side that is just a leg's profit / loss / price (fields 0 – 5, 8) under > < ≥ ≤ is read
    /// at the minute's low and high and counts at whichever meets the comparison → (value, leg no, the price) — any other side is the last
    /// closed minute's (i − 1) → (value, −1, NaN)
    fn touch_side(&self, nodes: &[Node], left: bool, op: i32, i: usize, u: i64, first: bool) -> (f64, i64, f64) {
        if nodes.len() == 1 && op <= 3 {
            if let Node::Leg(no, f) = nodes[0] {
                if f <= 5 || f == 8 {
                    if first {
                        let row = self.by(no);
                        let px = if row >= 0 && self.open(row as usize) { self.price(row as usize, u, 0) } else { f64::NAN };
                        return (self.leg_value_at(no, f, u, 0), no, px);
                    }
                    let lo = self.leg_value_at(no, f, u, 2);
                    let hi = self.leg_value_at(no, f, u, 1);
                    if lo.is_nan() || hi.is_nan() {
                        return (if lo.is_nan() { hi } else { lo }, no, f64::NAN);
                    }
                    let want_max = (op == 0 || op == 2) == left;
                    let use_hi = (hi >= lo) == want_max;
                    let row = self.by(no);
                    let px = if row >= 0 && self.open(row as usize) { self.price(row as usize, u, if use_hi { 1 } else { 2 }) } else { f64::NAN };
                    return (if use_hi { hi } else { lo }, no, px);
                }
            }
        }
        (self.eval(nodes, i.saturating_sub(1), u, false), -1, f64::NAN)
    }

    /// a touched condition is touched only while a leg whose profit / loss / price it compares is open (sim.Run.manage_py: touches())
    fn touch_live(&self, c: &Cond) -> bool {
        c.terms.iter().any(|t| {
            t.op <= 3 && [&t.left, &t.right].iter().any(|nodes| {
                nodes.len() == 1 && matches!(nodes[0], Node::Leg(no, f) if (f <= 5 || f == 8) && { let r = self.by(no); r >= 0 && self.open(r as usize) })
            })
        })
    }

    /// sim.Run.cond_touch: every term read (no shortcut — the prices of the true terms are recorded, the same as Python), left to right;
    /// picks = (leg no, the price it was met at) of the true terms, the later one of a leg winning
    /// first: at the minute's first price instead (nothing remembered for the crossings: the low / high reading that follows does)
    fn cond_touch(&self, c: &Cond, i: usize, u: i64, picks: &mut Vec<(i64, f64)>, first: bool) -> bool {
        picks.clear();
        let mut cur = false;
        for (k, t) in c.terms.iter().enumerate() {
            let (a, na, pa) = self.touch_side(&t.left, true, t.op, i, u, first);
            let (b, nb, pb) = self.touch_side(&t.right, false, t.op, i, u, first);
            let m = (c.slot * self.case.maxt + k) * 3;
            let (ph, p0, p1) = unsafe { (*self.mem.add(m), *self.mem.add(m + 1), *self.mem.add(m + 2)) };
            if !first {
                unsafe {
                    *self.mem.add(m) = 1.0;
                    *self.mem.add(m + 1) = a;
                    *self.mem.add(m + 2) = b;
                }
            }
            let v = if t.op == 9 {
                true
            } else if t.op == 10 {
                false
            } else if a.is_nan() || b.is_nan() {
                false
            } else {
                match t.op {
                    0 => a > b,
                    1 => a < b,
                    2 => a >= b,
                    3 => a <= b,
                    4 => (a - b).abs() < 1e-9,
                    5 => a >= 0.5,
                    6 => a < 0.5,
                    7 => ph != 0.0 && !(p0.is_nan() || p1.is_nan()) && p0 <= p1 && a > b,
                    _ => ph != 0.0 && !(p0.is_nan() || p1.is_nan()) && p0 >= p1 && a < b,
                }
            };
            if t.num != 0 && self.case.boxed {
                self.heard(t, a, b, v);
            }
            if v {
                if na >= 0 && !pa.is_nan() {
                    picks.push((na, pa));
                }
                if nb >= 0 && !pb.is_nan() {
                    picks.push((nb, pb));
                }
            }
            cur = if k == 0 { v } else if t.join == 0 { cur && v } else { cur || v };
        }
        cur
    }

    fn cond_at(&self, c: &Cond, i: usize, u: i64) -> bool {
        match c.kind {
            0 => false,
            1 => unsafe { on(self.ptrs[c.arr], i, self.bits) },
            _ => self.cond_terms(c, i, u, false, 0),
        }
    }

    /// sim.Run.by_clock
    fn by_clock(&self, c: &Cond, i: usize, u: i64) -> bool {
        if !c.clock {
            return false;
        }
        if c.nc {
            unsafe { !on(self.ptrs[c.arr_nc], i, self.bits) }
        } else {
            !self.cond_terms(c, i, u, true, 1)
        }
    }

    /// ask Python to open a leg (kind 1: adjustment k, action x · kind 2: re-entry of leg row a, b = at cost); Ok(true) = added at row n
    fn ask(&mut self, kind: i32, a: i32, b: i32, u: i64, v: i64, at_open: u8) -> Result<bool, i32> {
        if self.n >= self.cap {
            return Err(-2);
        }
        if !self.nat.is_null() {
            let nat = unsafe { &mut *self.nat };
            let row = self.n;
            let ok = unsafe {
                if kind == 1 {
                    let leg = nat.adj_legs[self.ci as usize][a as usize][b as usize];
                    leg >= 0 && nat_open(nat, self.lf, self.lp, row, leg as usize, self.di, u, v, None, at_open, self.at_signal, self.slip)
                } else {
                    let q = a as usize;
                    let leg = nat.row_leg[q];
                    let got = nat_open(nat, self.lf, self.lp, row, leg, self.di, u, v, if b != 0 { Some(q) } else { None }, 0,
                                       self.at_signal, self.slip);
                    if got {
                        self.s(row, NO, self.g(q, NO));
                        self.s(row, RE_LEFT, self.g(q, RE_LEFT) - 1.0);
                        self.s(row, RE, self.g(q, RE) + 1.0);
                    }
                    got
                }
            };
            if nat.fail {
                return Err(-5);
            }
            if !ok {
                return Ok(false);
            }
            self.n += 1;
            self.set_by(self.g(row, NO) as i64, row);
            self.note_day(row);
            return Ok(true);
        }
        let cb = self.cb.ok_or(-4)?;
        match cb(kind, a, b, u as i32, v as i32, at_open as i32, self.di as i32, self.ci) {
            1 => {
                let row = self.n;
                self.n += 1;
                self.set_by(self.g(row, NO) as i64, row);
                self.note_day(row);
                Ok(true)
            }
            0 => Ok(false),
            _ => Err(-1),
        }
    }

    /// sim.Run.reenter
    fn reenter(&mut self, u: i64, v: i64) -> Result<(), i32> {
        let n0 = self.n; // for L in list(legs)
        for i in 0..n0 {
            if self.g(i, RE_HAS) == 0.0 || self.g(i, RE_LEFT) <= 0.0 {
                continue;
            }
            let r = self.g(i, REASON);
            let trig = match self.g(i, RE_AFTER) as i32 {
                0 => r == R_SL || r == R_TSL,
                1 => r == R_TP,
                _ => r == R_SL || r == R_TSL || r == R_TP,
            };
            let xg = self.g(i, XG);
            if !self.open(i) && xg >= 0.0 && (xg as i64) <= self.di * self.nm + u && trig && self.g(i, WAIT) == W_ABSENT {
                if self.g(i, RE_MODE) == 0.0 {
                    self.s(i, WAIT, 0.0);
                    self.ask(2, i as i32, 0, u, v, 0)?;
                } else {
                    self.s(i, WAIT, if self.g(i, EXIT) < self.g(i, ENTRY) { 1.0 } else { -1.0 });
                }
            } else if self.waiting(i) {
                let c = self.px(i, u, 3);
                if !c.is_nan() {
                    // L["wait"] * (c - entry / (1 + dir * slip)) >= 0, in float32 (np.float32 − Python float)
                    let back = (self.g(i, ENTRY) / (1.0 + self.g(i, DIR) * self.slip)) as f32;
                    if (self.g(i, WAIT) as f32) * (c - back) >= 0.0 {
                        self.s(i, WAIT, 0.0);
                        self.ask(2, i as i32, 1, u, v, 0)?;
                    }
                }
            }
        }
        Ok(())
    }

    fn max_xg(&self) -> f64 {
        let mut m = f64::NEG_INFINITY;
        for i in 0..self.n {
            m = m.max(self.g(i, XG));
        }
        m
    }

    /// sim.Run.manage → (last minute, why, the day stops)
    /// step0 (self.ticks): the trade was just entered in minute m0 — 1 + j: step j comes next · 4 at its last step · 0 not a new trade
    fn manage(&mut self, m0: i64, end: i64, day_pnl: f64, carry: bool, more: bool, step0: i64) -> Result<(i64, f64, bool), i32> {
        let case = self.case;
        let base = self.di * self.nm;
        let mut live = std::mem::take(&mut self.live);
        let mut picks: Vec<(i64, f64)> = Vec::new();
        self.last_u = m0 - 1;
        if (1..=3).contains(&step0) {
            // just entered: the next step inside the entry minute
            if self.early(m0, step0 - 1, true) {
                self.live = live;
                return Ok((m0, R_EXIT, false));
            }
            if !self.any_open() && !(0..self.n).any(|i| self.waiting(i))
                && !case.adjs.iter().enumerate().any(|(k, a)| unsafe { *self.done.add(k) == 0 } && a.opens_any)
            {
                self.live = live;
                return Ok((self.max_xg() as i64 - base, WHY_JOIN, false));
            }
        }
        for u in m0..=end {
            self.last_u = u;
            live.clear();
            if !(step0 == 4 && u == m0) {      // (entered at the minute's last price: nothing of it is left)
                live.extend((0..self.n).filter(|&i| self.open(i)));
            }
            if u == end {
                if carry && !live.is_empty() {
                    self.stops(&live, u);
                    if self.any_open() {
                        return Ok((u, WHY_NONE, false));
                    }
                    return Ok((u, WHY_JOIN, false));
                }
                for &i in &live {
                    let p = self.fill(i, u, false);
                    self.close(i, p, u, R_END);
                }
                return Ok((u, R_END, false));
            }
            self.stops(&live, u);
            // a leg closed inside this minute: the next step already reads the adjustments that only close (sim.manage_py, 2027-01-01)
            if self.ticks && !case.adjs.is_empty() && self.any_open() {
                let g = (base + u) as f64;
                let j = live.iter().filter(|&&i| !self.open(i) && self.g(i, XG) == g).map(|&i| unsafe { step_after(self.lf, i) }).max().unwrap_or(3);
                if j < 3 {
                    let was = self.adj_at;
                    self.early(u, j, false);
                    self.adj_at = was;
                }
            }
            // every leg closed inside this minute, an opening adjustment still to come: a new entry may come at the next step already
            if self.ticks && more && u < end - 1 && u > self.start.max(self.first)
                && !(0..self.n).any(|i| self.open(i) || self.waiting(i) || self.comes_back(i))
                && unsafe { next_step(self.lf, self.n, base + u) } != 0
            {
                if let Some(r) = self.ask.as_mut() {
                    r.entry((base + u - 1) as u32);
                }
                if case.entries.iter().any(|&p| unsafe { on(self.ptrs[p], (base + u - 1) as usize, self.bits) }) {
                    if let Some(r) = self.ask.as_mut() {
                        r.by_entry = true;
                    }
                    self.last_u = u - 1;
                    self.live = live;
                    return Ok((self.max_xg() as i64 - base, WHY_JOIN, false));
                }
            }
            if u < self.first {
                continue;
            }
            let v = u + 1;
            let gi = (base + u) as usize;
            let (mut hit, mut stop_day) = (0.0f64, false);
            if case.gate && self.any_open() {
                let (pnl, pts, money) = self.mtm(u);
                let now = |unit: i32| match unit {
                    0 => if money != 0.0 { 100.0 * pnl / money } else { 0.0 },
                    1 => pnl,
                    _ => pts,
                };
                let ask = |t: Option<(i32, f64)>, j: i32, loss: bool| t.map_or(false, |(unit, val)| {
                    let x = now(unit);
                    let yes = if loss { x <= -val } else { x >= val };
                    if j >= 0 && case.boxed {
                        self.narrow(j as usize, 2, if loss { -x } else { x }, val, yes); // (x <= −n is −x >= n)
                    }
                    yes
                });
                if ask(case.tsl, case.tsl_n, true) {
                    hit = R_TXSL;
                } else if ask(case.ttp, case.ttp_n, false) {
                    hit = R_TXTP;
                } else if case.dsl != 0.0 && day_pnl + pnl <= -case.dsl {
                    hit = R_DSL;
                    stop_day = true;
                } else if case.dtp != 0.0 && day_pnl + pnl >= case.dtp {
                    hit = R_DTP;
                    stop_day = true;
                }
            }
            let mut clk = false;
            if hit == 0.0 {
                let open = self.any_open();
                if let Some(r) = self.ask.as_mut() {
                    if open {
                        r.exit(gi as u32);
                    } else {
                        r.joined = false;
                    }
                }
                if open && self.cond_at(&case.exit, gi, u) {
                    hit = R_EXIT;
                    clk = self.by_clock(&case.exit, gi, u);
                }
            }
            if hit != 0.0 {
                for i in 0..self.n {
                    if self.open(i) {
                        let p = self.fill(i, v, clk);
                        self.close(i, p, v, hit);
                        if clk {
                            self.s(i, XT, 0.0);
                        }
                    }
                    self.s(i, WAIT, W_ABSENT);
                }
                return Ok((v, hit, stop_day));
            }
            self.reenter(u, v)?;
            self.adj_at = gi as i64;
            let mut opened = false;
            for (k, a) in case.adjs.iter().enumerate() {
                let done = unsafe { *self.done.add(k) != 0 };
                if done {
                    continue;
                }
                let touch = a.cond.kind == 3 && self.touch_live(&a.cond);   // touched inside the minute while a leg it reads is open (sim.touches)
                // (2026-12-25) the genes added to a touched adjustment are read like its own indicators: at the last closed minute
                let gate = |g: usize| a.gate < 0 || unsafe { on(self.ptrs[a.gate as usize], g, self.bits) };
                let mut at = -1i64; // (touched at the minute's first price: step 0)
                let ok = if touch {
                    // touched at the minute's first price, at its low / high, and at its close with that close's indicators (Quantman's steps)
                    let before = gate(gi.saturating_sub(1));
                    if self.ticks && self.cond_touch(&a.cond, gi, u, &mut picks, true) && before {
                        at = 0;
                        true
                    } else if self.cond_touch(&a.cond, gi, u, &mut picks, false) && before {
                        true
                    } else {
                        picks.clear();
                        self.ticks && self.cond_terms(&a.cond, gi, u, false, 1) && gate(gi)
                    }
                } else {
                    self.cond_at(&a.cond, gi, u) && gate(gi)
                };
                if !ok {
                    continue;
                }
                unsafe { *self.done.add(k) = 1 };
                let clk = if touch { false } else { self.by_clock(&a.cond, gi, u) };
                if case.asked >> (k & 31) & 1 != 0 && k < 32 {
                    if let Some(r) = self.ask.as_mut() {
                        self.evs.push(Step { at: gi as u32, k: k as u32, clk, rd: std::mem::take(r) });
                    }
                }
                for (x, &(what, no)) in a.actions.iter().enumerate() {
                    if what == 0 {
                        let row = self.by(no);
                        if row >= 0 && self.open(row as usize) {
                            let pick = if touch { picks.iter().rev().find(|&&(n, _)| n == no).map(|&(_, p)| p) } else { None };
                            if let Some(px) = pick {
                                let row = row as usize;
                                self.close(row, px, u, R_ADJ + k as f64);     // the leg it read: in this minute, at that price
                                self.s(row, XT, if at >= 0 { 0.0 } else if (px == self.price(row, u, 2)) != (self.g(row, LOWF) != 0.0) { 2.0 } else { 1.0 });
                            } else {
                                let p = self.fill(row as usize, v, clk);
                                self.close(row as usize, p, v, R_ADJ + k as f64);
                                if clk {
                                    self.s(row as usize, XT, 0.0);
                                }
                            }
                        }
                    } else {
                        opened |= self.ask(1, k as i32, x as i32, u, v, (clk || (self.ticks && !self.now)) as u8)?; // (Quantman: "Next Minute Start" — its first price)
                    }
                }
            }
            if opened && self.ticks && v < end {
                let was = self.adj_at;
                self.early(v, if self.now { 0 } else { 1 }, false); // the step after it opened: the adjustments that only close
                self.adj_at = was;
            }
            let idle = !self.any_open_or_wait();
            if idle && !case.adjs.iter().enumerate().any(|(k, a)| unsafe { *self.done.add(k) == 0 } && a.opens_any) {
                self.live = live;
                return Ok((self.max_xg() as i64 - base, WHY_JOIN, false));
            }
            if more && idle && u < end - 1 {
                if let Some(r) = self.ask.as_mut() {
                    r.entry(gi as u32);
                }
            }
            if more && idle && u < end - 1 && case.entries.iter().any(|&p| unsafe { on(self.ptrs[p], gi, self.bits) }) {
                if let Some(r) = self.ask.as_mut() {
                    r.by_entry = true;
                }
                self.live = live;
                return Ok((self.max_xg() as i64 - base, WHY_JOIN, false));
            }
        }
        self.live = live;
        Ok((end, R_END, false))
    }
}

/// one trade's day: sim.Run.manage. Status 0 = done (out: last minute, why, the day stops, the number of legs), −1 Python's callback
/// failed, −2 the leg table is full, −3 a bad descriptor, −4 no callback, −9 an internal error.
#[no_mangle]
pub unsafe extern "C" fn lc_manage(cd: *const f64, ncd: usize, ptrs: *const u64, nptrs: usize, lf: *mut f64, lp: *mut u64, nlegs: usize,
                                   cap: usize, by_no: *mut i64, nby: usize, done: *mut u8, mem: *mut f64, nmem: usize, di: i64, m0: i64,
                                   end: i64, day_pnl: f64, carry: i32, more: i32, at_signal: i32, slip: f64, first: i64, cb: Option<Cb>,
                                   out: *mut f64, nm: i64, step0: i64, ticks: i32, start: i64) -> i32 {
    let r = panic::catch_unwind(|| {
        let cdv = std::slice::from_raw_parts(cd, ncd);
        let case = Rd { v: cdv, i: 0, nums: &[], seen: Vec::new() }.case()?;
        let need = (2 + 2 * case.adjs.len()) * case.maxt.max(1) * 3;
        if nmem < need || nlegs > cap {
            return Err(-3);
        }
        let ptrs = if nptrs == 0 { &[][..] } else { std::slice::from_raw_parts(ptrs, nptrs) };
        let mut k = K {
            lf,
            lp,
            n: nlegs,
            cap,
            by_no,
            nby,
            done,
            mem,
            ptrs,
            case: &case,
            di,
            at_signal: at_signal != 0,
            slip,
            first,
            cb,
            live: Vec::with_capacity(16),
            ci: 0,
            days: std::ptr::null_mut(),
            nat: std::ptr::null_mut(),
            bits: false,
            pc: std::cell::RefCell::new(Vec::new()),
            last_u: -1,
            tc: std::cell::RefCell::new(Vec::new()),
            lazy: false,
            evs: Vec::new(),
            adj_at: -1,
            bx: std::cell::UnsafeCell::new(BX0),
            ask: None,
            nm: if nm > 0 { nm } else { NM0 },
            ticks: ticks != 0,
            now: ticks == 2,
            start,
        };
        let (u, why, stop) = k.manage(m0, end, day_pnl, carry != 0, more != 0, step0)?;
        *out = u as f64;
        *out.add(1) = why;
        *out.add(2) = if stop { 1.0 } else { 0.0 };
        *out.add(3) = k.n as f64;
        Ok(())
    });
    match r {
        Ok(Ok(())) => 0,
        Ok(Err(e)) => e,
        Err(_) => -9,
    }
}

/// sim.Run.next_step: a trade whose legs closed, the last at global minute g → 1 + the step inside that minute a new entry may come at, 0 = at
/// its close
unsafe fn next_step(lf: *const f64, n: usize, g: i64) -> u8 {
    let at = |i: usize, f: usize| *lf.add(i * LF + f);
    let mut out = 0i64;
    if (0..n).map(|i| at(i, XG)).fold(f64::NEG_INFINITY, f64::max) != g as f64 {
        return 0;
    }
    for i in (0..n).filter(|&i| at(i, XG) == g as f64) {
        out = out.max(step_after(lf, i));
    }
    if out < 3 { out as u8 + 1 } else { 0 }
}

/// the step after the one this closed leg closed at (0 – 3; 3 = the minute's close)
unsafe fn step_after(lf: *const f64, i: usize) -> i64 {
    let at = |f: usize| *lf.add(i * LF + f);
    let (xt, r) = (at(XT), at(REASON));
    if xt >= 0.0 {
        xt as i64 + 1
    } else if r == R_SL || r == R_TSL || r == R_TP {
        if ((r == R_TP) == (at(DIR) == 1.0)) != (at(LOWF) != 0.0) { 2 } else { 3 }
    } else if r == R_END || r == R_MAN {
        3
    } else {
        0
    }
}

// ── the optimizer's whole run (sim.Run.run with Run(lean=True)): the day loop, the entry search, close_plan, manage, record_lean ──

const NBY: usize = 64;

struct Trade {
    ci: usize,
    n: usize,
    by_no: Vec<i64>,
    done: Vec<u8>,
    mem: Vec<f64>,
    segs: Vec<(i64, i64, i64)>,
    base: f64,
    days: Vec<Vec<DaySer>>,
    live: Vec<usize>,
    pc: Vec<(u64, i64, f64)>,
    ask: Option<Reads>,
    evs: Vec<Step>,
}

impl Trade {
    fn new(ci: usize, case: &Case) -> Trade {
        Trade {
            ci,
            n: 0,
            by_no: vec![-1; NBY],
            done: vec![0; case.adjs.len().max(1)],
            mem: vec![0.0; (2 + 2 * case.adjs.len()) * case.maxt.max(1) * 3],
            segs: Vec::with_capacity(2),
            base: 0.0,
            days: Vec::with_capacity(4),
            live: Vec::with_capacity(8),
            pc: Vec::with_capacity(8),
            ask: None,
            evs: Vec::new(),
        }
    }

    /// the record ready for a new trade of case ci (the buffers kept)
    fn reset(&mut self, ci: usize, case: &Case) {
        self.ci = ci;
        self.n = 0;
        self.by_no.iter_mut().for_each(|x| *x = -1);
        self.done.clear();
        self.done.resize(case.adjs.len().max(1), 0);
        self.mem.clear();
        self.mem.resize((2 + 2 * case.adjs.len()) * case.maxt.max(1) * 3, 0.0);
        self.segs.clear();
        self.evs.clear();
        self.base = 0.0;
        for d in self.days.iter_mut() {
            d.clear();
        }
    }

    /// K::note_day for the run's own record: row's minutes on day di
    unsafe fn note(&mut self, lf: *mut f64, lp: *mut u64, row: usize, di: i64) {
        while self.days.len() <= row {
            self.days.push(Vec::new());
        }
        let ser = DaySer { di, p: *lp.add(row), rs: *lf.add(row * LF + RS) as usize, cs: *lf.add(row * LF + CS) as usize };
        match self.days[row].iter_mut().find(|d| d.di == di) {
            Some(d) => *d = ser,
            None => self.days[row].push(ser),
        }
    }
}

#[allow(clippy::too_many_arguments)]
unsafe fn kk<'a>(tr: &mut Trade, lf: *mut f64, lp: *mut u64, cap: usize, ptrs: &'a [u64], case: &'a Case, di: i64, at_signal: bool, slip: f64,
                 first: i64, cb: Option<Cb>, nat: *mut Native, bits: bool, nm: i64, ticks: (bool, bool), start: i64) -> K<'a> {
    K {
        lf,
        lp,
        n: tr.n,
        cap,
        by_no: tr.by_no.as_mut_ptr(),
        nby: NBY,
        done: tr.done.as_mut_ptr(),
        mem: tr.mem.as_mut_ptr(),
        ptrs,
        case,
        di,
        at_signal,
        slip,
        first,
        cb,
        ci: tr.ci as i32,
        days: &mut tr.days,
        nat,
        bits,
        pc: std::cell::RefCell::new(std::mem::take(&mut tr.pc)),
        last_u: -1,
        tc: std::cell::RefCell::new(Vec::new()),
        lazy: true,
        ask: tr.ask.take(),
        evs: std::mem::take(&mut tr.evs),
        adj_at: -1,
        bx: std::cell::UnsafeCell::new(BX0),
        nm,
        ticks: ticks.0,
        now: ticks.1,
        start,
        live: std::mem::take(&mut tr.live),
    }
}

/// a leg opened in Rust into row `row` (what core.py Kernel.pack writes for sim.Run.open_leg's new leg)
unsafe fn write_row(lf: *mut f64, lp: *mut u64, row: usize, o: &Opened, nat: &Native, leg: usize, di: i64, em: i64) {
    let sp = &nat.legs[leg];
    let r = std::slice::from_raw_parts_mut(lf.add(row * LF), LF);
    let (tr, book) = match sp.trail {
        Some((x, y, b)) => ((1.0, x, y), b.map_or((0.0, 0.0, 0.0), |(p1, p2)| (1.0, p1, p2))),
        None => ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
    };
    let re = sp.re.map_or((0.0, 0.0, 0.0, 0.0), |(after, mode, times)| (1.0, after, mode, times));
    r[ENTRY] = o.entry;
    r[QTY] = o.qty;
    r[DIR] = o.dir;
    r[SL] = o.sl;
    r[SL0] = o.sl0;
    r[TP] = o.tp;
    r[OPEN] = 1.0;
    r[EXIT] = f64::NAN;
    r[EXIT_M] = -1.0;
    r[XG] = -1.0;
    r[REASON] = 0.0;
    r[PNL] = 0.0;
    r[TRAIL] = tr.0;
    r[TX] = tr.1;
    r[TY] = tr.2;
    r[BOOK] = book.0;
    r[P1] = book.1;
    r[P2] = book.2;
    r[TRAILS] = 0.0;
    r[BEST] = 0.0;
    r[NO] = sp.no;
    r[EM] = em as f64;
    r[EG] = (di * (*nat.mk).nm as i64 + em) as f64;
    r[TICK] = o.tick;
    r[RE_LEFT] = re.3;
    r[RE] = 0.0;
    r[RE_HAS] = re.0;
    r[RE_AFTER] = re.1;
    r[RE_MODE] = re.2;
    r[WAIT] = W_ABSENT;
    r[LAST] = f64::NAN;
    r[RS] = o.ser.rs as f64;
    r[CS] = o.ser.cs as f64;
    r[KEXP] = o.kexp;
    r[XT] = -1.0;
    r[LOWF] = o.lowf; // (was r[KEXP + 1] = 0.0 — the row's TICK, set above: an MCX contract's step lost, 2026-12-02)
    *lp.add(row) = o.ser.p as u64;
}

/// open leg `leg` in Rust into row `row` (same_row: a re-entry at cost takes that row's contract) → added?
#[allow(clippy::too_many_arguments)]
unsafe fn nat_open(nat: &mut Native, lf: *mut f64, lp: *mut u64, row: usize, leg: usize, di: i64, t: i64, em: i64, same_row: Option<usize>,
                   at_open: u8, at_signal: bool, slip: f64) -> bool {
    let same = same_row.map(|q| {
        let g = |f: usize| *lf.add(q * LF + f);
        (crate::pick::Ser { p: *lp.add(q) as *const f32, rs: g(RS) as usize, cs: g(CS) as usize }, nat.row_con[q])
    });
    match nat.open(leg, di as usize, t as usize, em as usize, same, at_open, at_signal, slip) {
        Some((o, con)) => {
            write_row(lf, lp, row, &o, nat, leg, di, em);
            if nat.row_leg.len() <= row {
                nat.row_leg.resize(row + 1, 0);
                nat.row_con.resize(row + 1, con);
            }
            nat.row_leg[row] = leg;
            nat.row_con[row] = con;
            true
        }
        None => false,
    }
}

/// a held leg's next day in Rust (sim.Run.roll): its last close so far kept, then the same contract's minutes of day di
unsafe fn nat_roll(nat: &mut Native, lf: *mut f64, lp: *mut u64, row: usize, di: i64) {
    let g = |f: usize| *lf.add(row * LF + f);
    let (p, rs, cs) = (*lp.add(row) as *const f32, g(RS) as usize, g(CS) as usize);
    let mut u = (*nat.mk).nm;
    while u > 0 {
        u -= 1;
        let c = *p.add(u * rs + 3 * cs);
        if !c.is_nan() {
            *lf.add(row * LF + LAST) = c as f64;
            break;
        }
    }
    let con = nat.row_con[row];
    let s = nat.roll(&con, di as usize);
    *lf.add(row * LF + RS) = s.rs as f64;
    *lf.add(row * LF + CS) = s.cs as f64;
    *lp.add(row) = s.p as u64;
}

/// a case descriptor (core.py Kernel._case) → the case (the sweep parses its patched copy of the same descriptor)
pub(crate) fn parse_case(cd: &[f64]) -> Result<Case, i32> {
    Rd { v: cd, i: 0, nums: &[], seen: Vec::new() }.case()
}

/// … with the knobs' places in it: which of them are numbers a trade can keep ranges for (Case.seen, nums)
pub(crate) fn parse_case_nums(cd: &[f64], nums: &[usize]) -> Result<Case, i32> {
    Rd { v: cd, i: 0, nums, seen: vec![false; nums.len()] }.case()
}

/// lc_run's run header: [4, mk.first, days, start, end, max trades a day, the first signal minute, at the signal?, slippage, positional
/// days (−1 none), cases]
pub(crate) struct Head {
    pub mk_first: i64,
    pub nd: i64,
    pub start: i64,
    pub end: i64,
    pub maxt: i64,
    pub first: i64,
    pub at_signal: bool,
    pub slip: f64,
    pub pos_days: i64,
    pub nc: usize,
    pub nm: i64, // minutes in this market's day (an older header without it: the NSE day)
    pub ticks: bool, // (2026-12-31) sim.Run.ticks
    pub now: bool,   // (2027-01-01) sim.Run.adj_now
    pub bits: bool, // round 66: lc_run's condition arrays are bitsets (Run in the optimizer — sim.Run.cond_b), else bool bytes
}

pub(crate) fn parse_head(rd: &[f64]) -> Result<Head, i32> {
    let mut h = Rd { v: rd, i: 0, nums: &[], seen: Vec::new() };
    if h.n()? != 4 {
        return Err(-3);
    }
    let mut hd = Head { mk_first: h.n()?, nd: h.n()?, start: h.n()?, end: h.n()?, maxt: h.n()?, first: h.n()?, at_signal: h.n()? != 0,
                        slip: h.f()?, pos_days: h.n()?, nc: h.n()? as usize, nm: NM0, bits: false, ticks: false, now: false };
    if rd.len() > 11 {
        hd.nm = rd[11] as i64;
    }
    if rd.len() > 12 {
        hd.bits = rd[12] != 0.0;
    }
    if rd.len() > 13 {
        hd.ticks = rd[13] != 0.0;
        hd.now = rd[13] == 2.0;
    }
    Ok(hd)
}

/// sim.Run.close_plan → (the last minute today, held overnight?)
fn plan(lf: *mut f64, n: usize, pos_days: i64, nd: i64, di: i64, end: i64, nm: i64) -> (i64, bool) {
    if pos_days < 0 {
        return (end, false);
    }
    let mut kmin = f64::INFINITY;
    for i in 0..n {
        let g = |f: usize| unsafe { *lf.add(i * LF + f) };
        let w = g(WAIT);
        if g(OPEN) != 0.0 || w == 1.0 || w == -1.0 {
            kmin = kmin.min(g(KEXP));
        }
    }
    if kmin == f64::INFINITY {
        return (end, false);
    }
    let k = if kmin < BIG { kmin as i64 - pos_days } else { nd - 1 };
    if di < k {
        (nm - 1, true)
    } else {
        (end, false)
    }
}

/// is one leg flat over the trade's days (sim.flat on Python's slices of each day's 375 minutes — a negative end counts from the end)
/// early: the market's prices hold no infinity (native.py checked every array) — it may stop at a second distinct price
fn leg_flat(tr: &Trade, i: usize, eg: i64, xg: i64, early: bool, nm: i64) -> bool {
    let (mut any, mut hi, mut lo) = (false, f32::NEG_INFINITY, f32::INFINITY);
    for &(di, m0, m1) in &tr.segs {
        let ds = match tr.days.get(i).and_then(|v| v.iter().find(|d| d.di == di)) {
            Some(d) => *d,
            None => continue,
        };
        let a = m0.max(eg - di * nm);
        let mut b = m1.min(xg - di * nm) + 1;
        if b < 0 {
            b += nm;
        }
        let (a, b) = (a.clamp(0, nm), b.clamp(0, nm));
        for u in a..b {
            for f in 0..4usize {
                let v = unsafe { *(ds.p as *const f32).add(u as usize * ds.rs + f * ds.cs) };
                if !v.is_nan() {
                    any = true;
                    if v > hi {
                        hi = v;
                    }
                    if v < lo {
                        lo = v;
                    }
                    if early && hi != lo {
                        return false; // two distinct finite prices: not flat whatever follows
                    }
                }
            }
        }
    }
    !any || !hi.is_finite() || hi == lo
}

/// sim.old_price: entered at an earlier day's price nobody could trade at — not traded yet that day, and not there in the entry minute
fn old_price(tr: &Trade, i: usize, eg: i64, entry: f64, dir: f64, nm: i64, slip: f64) -> bool {
    let (di, em) = (eg.div_euclid(nm), eg.rem_euclid(nm) as usize);
    let ds = match tr.days.get(i).and_then(|v| v.iter().find(|d| d.di == di)) {
        Some(d) => *d,
        None => return false,
    };
    let at = |u: usize, f: usize| unsafe { *(ds.p as *const f32).add(u * ds.rs + f * ds.cs) };
    if (0..em).any(|u| !at(u, 3).is_nan()) {
        return false;
    }
    let (hi, lo, px) = (at(em, 1) as f64, at(em, 2) as f64, entry / (1.0 + dir * slip));
    !(lo - 0.011 <= px && px <= hi + 0.011)
}

/// sim.Run.record_lean → (profit rounded to the paisa as Python's round, illiquid)
fn record(tr: &Trade, lf: *mut f64, early: bool, nm: i64, old: Option<f64>) -> (f64, bool) {
    let g = |i: usize, f: usize| unsafe { *lf.add(i * LF + f) };
    let mut pnl = 0.0f64;
    for i in 0..tr.n {
        pnl += g(i, PNL);
    }
    let t = crate::sweep::prof_now();
    let ill = (0..tr.n).any(|i| old.map_or(false, |slip| old_price(tr, i, g(i, EG) as i64, g(i, ENTRY), g(i, DIR), nm, slip)) || leg_flat(tr, i, g(i, EG) as i64, g(i, XG) as i64, early, nm));
    crate::sweep::prof_add(6, t);
    (crate::pyf::py_round(pnl, 2), ill)
}

/// status 0 = done (o_n trades written), −1 Python's callback failed, −2 a table is full, −3 a bad descriptor, −4 no callback, −5 a chain
/// the native tables do not hold (core.py runs it through Python), −9 internal
#[no_mangle]
pub unsafe extern "C" fn lc_run(rd: *const f64, nrd: usize, cdp: *const u64, cdn: *const u64, ptp: *const u64, ptn: *const u64, lf: *mut f64,
                                lp: *mut u64, cap: usize, cb: Option<Cb>, nat: *mut Native, o_day: *mut i64, o_xday: *mut i64, o_pnl: *mut f64,
                                o_ill: *mut u8, o_cap: usize, o_n: *mut i64) -> i32 {
    let r = panic::catch_unwind(|| -> Result<(), i32> {
        let hd = parse_head(std::slice::from_raw_parts(rd, nrd))?;
        let nc = hd.nc;
        let mut cases = Vec::with_capacity(nc);
        let mut ptrs: Vec<&[u64]> = Vec::with_capacity(nc);
        for ci in 0..nc {
            let cd = std::slice::from_raw_parts(*cdp.add(ci) as *const f64, *cdn.add(ci) as usize);
            cases.push(Rd { v: cd, i: 0, nums: &[], seen: Vec::new() }.case()?);
            let n = *ptn.add(ci) as usize;
            ptrs.push(if n == 0 { &[][..] } else { std::slice::from_raw_parts(*ptp.add(ci) as *const u64, n) });
        }
        let mut out = 0usize;
        let mut emit = |day: i64, xday: i64, pnl: f64, ill: bool| -> Result<(), i32> {
            if out >= o_cap {
                return Err(-2);
            }
            *o_day.add(out) = day;
            *o_xday.add(out) = xday;
            *o_pnl.add(out) = pnl;
            *o_ill.add(out) = ill as u8;
            out += 1;
            Ok(())
        };
        run_days(&hd, &cases, &ptrs, lf, lp, cap, cb, nat, hd.bits, std::ptr::null_mut(), None, std::ptr::null_mut(), &mut emit)?;
        *o_n = out as i64;
        Ok(())
    });
    match r {
        Ok(Ok(())) => 0,
        Ok(Err(e)) => e,
        Err(_) => -9,
    }
}

/// the cases whose trades can be remembered (run_days): an Exit when read as a bitset (or none, or read minute by minute from the legs — then it
/// is part of the trade itself), its clock copy a bitset too
pub(crate) fn remembers(cases: &[Case], n: &Native) -> Vec<bool> {
    cases.iter().map(|c| cases.len() == n.case_legs.len() && c.exit.kind <= 2 && (c.exit.kind != 1 || !c.exit.clock || c.exit.nc)).collect()
}

/// the conditions a trade of this case reads as bitsets besides the entry and the Exit when — its adjustments' (and a leg-reading Exit's clock
/// copy): their pointers' places. What they depend on is part of the trade's key (sweep.rs) — not an adjustment that is asked (Case.asked)
pub(crate) fn trade_ptrs(c: &Case) -> Vec<usize> {
    let mut out = Vec::new();
    let mut add = |d: &Cond, whole: bool| {
        if d.kind == 1 && whole {
            out.push(d.arr);
        }
        if d.clock && d.nc && (whole || d.kind != 1) {
            out.push(d.arr_nc);
        }
    };
    add(&c.exit, false);
    for (k, a) in c.adjs.iter().enumerate() {
        if k >= 32 || c.asked >> k & 1 == 0 {
            add(&a.cond, true);
        }
    }
    for a in &c.adjs {
        if a.gate >= 0 {
            out.push(a.gate as usize);
        }
    }
    // the Signals read minute by minute beside a leg's numbers (2026-12-27): part of how the trade goes, wherever they stand
    out.extend(c.exit.sig_ptrs());
    for a in &c.adjs {
        out.extend(a.cond.sig_ptrs());
    }
    out
}

/// the day loop of a whole run (sim.Run.run, lean): each trade → emit(day, last day or −1, profit, illiquid)
#[allow(clippy::too_many_arguments)]
/// rec (the sweep, else null): every trade's minutes the manage loop looked at, as global minute ranges (day × 375 + minute), in order
pub(crate) unsafe fn run_days(hd: &Head, cases: &[Case], ptrs: &[&[u64]], lf: *mut f64, lp: *mut u64, cap: usize, cb: Option<Cb>, nat: *mut Native,
                              bits: bool, rec: *mut Vec<(u32, u32)>, pm: Option<(&Paths, u64)>, bm: *mut crate::bits::Boxes, emit: &mut dyn FnMut(i64, i64, f64, bool) -> Result<(), i32>)
                              -> Result<(), i32> {
    // 2026-12-25, trades remembered (pm = the table, this setting's numbers as a hash). A trade is decided by its entry (case, minute, at the
    // open), the numbers of its legs and adjustments, and what it is told on the way: "an exit signal now?" while something is open, "a new
    // entry now?" while nothing is and an adjustment may still open. So a trade once run is kept with the minutes it asked at; another
    // candidate entering at the same minute looks up its own first yes among those minutes: none → the same trade to its own end, one →
    // the trade that ended there (kept too, or run now by the same kernel)
    let keep: Vec<bool> = if pm.is_some() && bits && cb.is_none() && !nat.is_null() { remembers(cases, &*nat) } else { vec![false; cases.len()] };
    let limits = cases.iter().any(|c| c.dsl != 0.0 || c.dtp != 0.0);
    let (mut n_hit, mut n_run, mut n_solo) = (0i64, 0i64, 0i64); // (counted here, added once: a shared counter per trade would make the threads wait)
    // the first yes among the minutes asked → (minute, 1 an exit signal · 2 a new entry · 3 + k its adjustment k), or None. In one minute the
    // exit is asked first, then the adjustments in order, then the entry (K::manage). from = where this part of the trade starts: its minute
    // and the first adjustment asked in it; done = the asked adjustments that said yes already
    let held0 = hd.ticks && hd.first == 0; // a day's last minute is read too: at the next day's first price (sim.Run.held_step)
    let first_yes = |ci: usize, w: &Path, em: u32, from: (u32, u32), done: u32| -> Option<(i64, u64)> {
        let c = &cases[ci];
        let r = &w.rd;
        let mut x = i64::MAX;
        if c.exit.kind == 1 {
            let p = ptrs[ci][c.exit.arr];
            'x: for &(s, e) in &r.x[..r.nx] {
                let (mut i, lim) = (s as i64, e as i64 + 1);
                while i < lim {
                    i = crate::bits::next_set(p, i as usize, lim as usize) as i64;
                    if i >= lim {
                        break;
                    }
                    let u = i % hd.nm;
                    if u >= hd.first && (u != hd.nm - 1 || held0) {
                        x = i;
                        break 'x;
                    }
                    i += 1;
                }
            }
        }
        let mut y = i64::MAX;
        for &(s, e) in &r.e[..r.ne] {
            for &q in &c.entries {
                let i = crate::bits::next_set(ptrs[ci][q], s as usize, e as usize + 1) as i64;
                if i <= e as i64 {
                    y = y.min(i);
                }
            }
            if y != i64::MAX {
                break;
            }
        }
        if c.asked & !done != 0 {
            let (mut z, mut zk) = (i64::MAX, 0u64);
            let end = w.last as i64 + w.adj as i64;
            for (k, a) in c.adjs.iter().enumerate().take(32) {
                if (c.asked & !done) >> k & 1 == 0 {
                    continue;
                }
                let p = ptrs[ci][a.cond.arr];
                let mut i = from.0 as i64 + ((k as u32) < from.1) as i64;
                if i < em as i64 && !(a.actions.iter().all(|&(w, _)| w == 0) && a.actions.iter().any(|&(_, no)| no <= c.nlegs as i64)) {
                    i = em as i64; // (only an adjustment that closes an entry leg is asked at the step after the entry)
                }
                let lim = end.min(z); // (the same minute: the earlier adjustment)
                while i < lim {
                    i = crate::bits::next_set(p, i as usize, lim as usize) as i64;
                    if i >= lim {
                        break;
                    }
                    let u = i % hd.nm;
                    // (at the new day's first price only the adjustments that close are read, sim.Run.early)
                    if u >= hd.first && (u != hd.nm - 1 || (held0 && a.actions.iter().all(|&(w, _)| w == 0))) {
                        z = i;
                        zk = 3 + k as u64;
                        break;
                    }
                    i += 1;
                }
            }
            if z < x && z <= y {
                return Some((z, zk));
            }
        }
        if x == i64::MAX && y == i64::MAX { None } else if x <= y { Some((x, 1)) } else { Some((y, 2)) }
    };
    let yes_key = |kb: u64, ci: usize, x: i64, what: u64| -> u64 {
        let c = &cases[ci];
        let d = if what >= 3 { &c.adjs[what as usize - 3].cond } else { &c.exit };
        let clk = what != 2 && d.kind == 1 && d.clock && !on(ptrs[ci][d.arr_nc], x as usize, bits);
        mix(kb, (x as u64) << 12 | what << 1 | clk as u64)
    };
    // the trade of this entry, followed from answer to answer: each adjustment's yes leads on to what came after it
    // (em = its entry minute; e0 = the first minute its conditions are read at — the one before, when a step inside the entry minute reads them)
    let walk = |mem: &Paths, kb: u64, ci: usize, em: u32, e0: u32| -> Option<Path> {
        let (mut k, mut from, mut done) = (kb, (e0, 0u32), 0u32);
        loop {
            let w = mem.get(mix(k, 0))?;
            match first_yes(ci, &w, em, from, done) {
                None => return if w.own { Some(w) } else { None },
                Some((x, what)) => {
                    k = yes_key(k, ci, x, what);
                    if what < 3 {
                        return mem.get(k);
                    }
                    let a = what as u32 - 3;
                    done |= 1 << a;
                    from = (x as u32, a + 1);
                }
            }
        }
    };
    // a trade just run → the table: under its own first yes, and what it asked under its entry (the longest known; its own end the best)
    let way = |mem: &Paths, k: u64, p: &Path| {
        if mem.get(k).map_or(true, |w| !w.own && (p.own || p.last > w.last)) {
            mem.put(k, p);
        }
    };
    let learn = |mem: &Paths, mut kb: u64, evs: &[Step], ci: usize, why: f64, r: Reads, mut p: Path| {
        if !(limits && p.over) {
            for s in evs {
                if !s.rd.many {
                    way(mem, mix(kb, 0), &Path { pnl: 0.0, last: s.at, out: 0, ill: false, over: false, stop: false, own: false, adj: true, nt: 0, rd: s.rd });
                }
                kb = mix(kb, (s.at as u64) << 12 | (3 + s.k as u64) << 1 | s.clk as u64);
            }
        }
        if r.many || (limits && p.over) {
            mem.left[!r.many as usize].fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            return;
        }
        let yes = if r.by_entry { 2 } else if why == R_EXIT && cases[ci].exit.kind == 1 { 1 } else { 0 };
        p.rd = r;
        p.own = yes == 0;
        if yes != 0 {
            mem.put(yes_key(kb, ci, p.last as i64, yes), &p);
        }
        way(mem, mix(kb, 0), &p);
    };
    // (a touched adjustment's gate is read a minute earlier: that minute is part of what the trade looked at)
    let back = (hd.ticks || cases.iter().any(|c| c.adjs.iter().any(|a| a.gate >= 0 && a.cond.kind == 3))) as i64; // (… and the steps inside the entry minute)
    let note = |a: i64, b: i64| {
        let a = (a - back).max(0);
        if !rec.is_null() && b >= a {
            let r = &mut *rec;
            let (a, b) = (a as u32, b as u32);
            match r.last_mut() {
                Some(l) if a <= l.1.saturating_add(1) => {
                    if b > l.1 {
                        l.1 = b;
                    }
                }
                _ => r.push((a, b)),
            }
        }
    };
    {
        let (mk_first, nd, start, end, maxt, first, at_signal, slip, pos_days, nc, nm) =
            (hd.mk_first, hd.nd, hd.start, hd.end, hd.maxt, hd.first, hd.at_signal, hd.slip, hd.pos_days, hd.nc, hd.nm);
        if nat.is_null() && cb.is_none() {
            return Err(-4);
        }
        let early = !nat.is_null() && (*(*nat).mk).finite; // the illiquid check may stop at a second price (no infinity in the data)
        if !nat.is_null() && (*nat).case_legs.len() != nc {
            return Err(-3);
        }
        // kinds 3 (an entry leg into row `row`), 4 (a held row's next day), 5 (no options today?) — in Rust, or through the callback
        let np = nat; // (its own copy of the pointer: `ask` holds the other)
        let ask = |kind: i32, a: i32, b: i32, u: i64, v: i64, at_open: u8, di: i64, ci: usize, row: usize| -> i32 {
            if !nat.is_null() {
                let n = &mut *nat;
                let r = match kind {
                    3 => {
                        let leg = n.case_legs[ci][a as usize];
                        let t = crate::sweep::prof_now();
                        let r = nat_open(n, lf, lp, row, leg, di, u, v, None, at_open, at_signal, slip) as i32;
                        crate::sweep::prof_add(4, t);
                        r
                    }
                    4 => {
                        nat_roll(n, lf, lp, a as usize, di);
                        1
                    }
                    _ => {
                        let was = n.no_opt;
                        n.no_opt = false;
                        was as i32
                    }
                };
                return if n.fail { -5 } else { r };
            }
            (cb.unwrap())(kind, a, b, u as i32, v as i32, at_open as i32, di as i32, ci as i32)
        };
        let emit_raw = std::cell::RefCell::new(emit);
        let emit = |tr: &Trade| -> Result<(f64, bool), i32> {
            let (pnl, ill) = record(tr, lf, early, nm, if at_signal { Some(slip) } else { None });
            (emit_raw.borrow_mut())(tr.segs[0].0, if tr.segs.len() > 1 { tr.segs[tr.segs.len() - 1].0 } else { -1 }, pnl, ill)?;
            Ok((pnl, ill))
        };
        let mut tr = match cases.first() {
            Some(c) => Trade::new(0, c),
            None => return Ok(()),
        };
        let mut held = false; // tr is a trade held overnight
        let mut held_key: Option<u64> = None; // … and its entry's key, when it is one to remember
        let mut di = mk_first - 1;
        let mut back: Option<(i64, i64, u8)> = None; // a remembered trade out on a later day: that day goes on from its minute
        loop {
            di += 1;
            let resume = back.take();
            if let Some((d, _, _)) = resume {
                di = d;
            }
            if di >= nd {
                break;
            }
            let base = di * nm;
            let (mut taken, mut m, mut day_pnl) = (0i64, start.max(first), 0.0f64);
            let mut nt = 0u8; // 1 + the step a new entry may come at inside minute m
            if let Some((_, u, k)) = resume {
                m = u.max(start).max(first);
                nt = if u > start.max(first) { k } else { 0 };
            }
            if held {
                held = false;
                let ci = tr.ci;
                let case = &cases[ci];
                for i in 0..tr.n {
                    let w = *lf.add(i * LF + WAIT);
                    if *lf.add(i * LF + OPEN) != 0.0 || w == 1.0 || w == -1.0 {
                        let c = ask(4, i as i32, 0, 0, 0, 0, di, ci, i);
                        if c != 1 {
                            return Err(if c == -5 { -5 } else { -1 });
                        }
                        tr.note(lf, lp, i, di);
                    }
                }
                let (last, carry) = plan(lf, tr.n, pos_days, nd, di, end, nm);
                let base0 = tr.base;
                let mut k = kk(&mut tr, lf, lp, cap, ptrs[ci], case, di, at_signal, slip, first, cb, nat, bits, nm, (hd.ticks, hd.now), start);
                // (sim.Run.held_step: read at the new day's first price, with yesterday's last minute)
                let step0 = (hd.ticks && first == 0) as i64;
                let (out_m, why, stop_day) = k.manage(0, last, -base0, carry, false, step0)?;
                note(base - step0, base + k.last_u);
                let (k_last, k_adj) = (k.last_u, k.adj_at);
                let n = k.n;
                let held_on = why == WHY_NONE;
                let b = if held_on { k.mtm(nm - 1).0 } else { 0.0 };
                tr.live = std::mem::take(&mut k.live);
                tr.pc = k.pc.take();
                tr.ask = k.ask.take();
                tr.evs = std::mem::take(&mut k.evs);
                drop(k);
                tr.n = n;
                tr.segs.push((di, 0, out_m));
                if held_on {
                    tr.base = b;
                    held = true;
                    continue;
                }
                let (pnl, ill) = emit(&tr)?;
                let nx = if hd.ticks { next_step(lf, tr.n, base + out_m) } else { 0 };
                nt = if out_m > start.max(first) { nx } else { 0 };
                if let (Some(kb), Some((mem, _)), Some(r)) = (held_key.take(), pm, tr.ask.take()) {
                    if !(*nat).no_opt {
                        learn(mem, kb, &tr.evs, ci, why, r, Path { pnl, last: (base + k_last) as u32, out: (base + out_m) as u32, ill, over: true,
                                                                   stop: stop_day, own: false, adj: k_adj == base + k_last, nt: nx, rd: r });
                    }
                }
                day_pnl = pnl - tr.base;
                m = out_m.max(start).max(first);
                if stop_day {
                    continue;
                }
            }
            while taken < maxt && m < end - 1 {
                let mut best: Option<(i64, usize)> = None;
                let mut step = std::mem::replace(&mut nt, 0) as i64 - 1;
                if step >= 0 && m <= end - 2 {
                    // the entry stood at the last close: in again at the next step of this minute
                    best = (0..cases.len()).find(|&ci| cases[ci].own >= 0 && on(ptrs[ci][cases[ci].own as usize], (base + m - 1) as usize, bits)).map(|ci| (m - 1, ci));
                }
                if best.is_none() {
                    step = -1;
                }
                for (ci, c) in cases.iter().enumerate() {
                    if c.own < 0 || step >= 0 {
                        continue;
                    }
                    let eb = ptrs[ci][c.own as usize];
                    let mut u = m;
                    if bits && eb & 1 != 0 {
                        u = (crate::bits::next_set(eb, (base + m) as usize, (base + end - 1) as usize) as i64 - base).min(end - 1);
                    } else if bits {
                        // the next set bit at or after base + m (whole words skipped)
                        let lim = base + end - 1;
                        let mut i = (base + m) as usize;
                        let w = eb as *const u64;
                        loop {
                            if i as i64 >= lim {
                                u = end - 1;
                                break;
                            }
                            let word = *w.add(i >> 6) >> (i & 63);
                            if word != 0 {
                                i += word.trailing_zeros() as usize;
                                u = (i as i64 - base).min(end - 1);
                                break;
                            }
                            i = (i | 63) + 1;
                        }
                    } else {
                        while u < end - 1 && *(eb as *const u8).add((base + u) as usize) == 0 {
                            u += 1;
                        }
                    }
                    if u < end - 1 && best.map_or(true, |(b, _)| u < b) {
                        best = Some((u, ci));
                    }
                }
                let (t, ci) = match best {
                    Some(b) => b,
                    None => break,
                };
                let case = &cases[ci];
                let em = t + 1;
                let at_open: u8 = if step >= 0 { 2 + step as u8 } else { (case.entry_nc >= 0 && !on(ptrs[ci][case.entry_nc as usize], (base + t) as usize, bits)) as u8 };
                let step0 = if !hd.ticks { 0 } else if step < 0 { 1 } else { 2 + step };
                let mut key: Option<u64> = None;
                if keep[ci] && !(*nat).no_opt {
                    if let Some((mem, kh)) = pm {
                        let more = !case.adjs.is_empty() && taken + 1 < maxt;
                        let mut kb = mix(kh, ((base + t) as u64) << 12 | (ci as u64) << 4 | (at_open as u64) << 1 | more as u64);
                        if case.dsl != 0.0 || case.dtp != 0.0 {
                            kb = mix(kb, day_pnl.to_bits());
                        }
                        for j in 0..case.nlegs.min(32) {
                            if case.solo >> j & 1 == 0 {
                                continue;
                            }
                            let leg = (&(*nat).case_legs)[ci][j];
                            let nh = (&(*nat).legs)[leg].nh;
                            let mut h = nh;
                            if pos_days < 0 {
                                let sk = mix(mix(mix(0x736f_6c6f, ((base + t) as u64) << 12 | (ci as u64) << 4 | (at_open as u64) << 1), j as u64), nh);
                                h = match mem.solo(sk) {
                                    Some(v) => v,
                                    None => {
                                        // the leg opened as the trade would, its stops read minute by minute by the kernel's own rules until it closes
                                        tr.reset(ci, case);
                                        let got = nat_open(&mut *np, lf, lp, 0, leg, di, t, em, None, at_open, at_signal, slip);
                                        if (*np).fail {
                                            return Err(-5);
                                        }
                                        (*np).no_opt = false; // (it was: keep only while so — the real opening below says it again)
                                        let mut v = 2u64;
                                        if got {
                                            tr.n = 1;
                                            let mut k = kk(&mut tr, lf, lp, cap, ptrs[ci], case, di, at_signal, slip, first, None, nat, bits, nm, (hd.ticks, hd.now), start);
                                            let one = [0usize];
                                            for u in em + (step0 == 4) as i64..end {
                                                k.stops(&one, u);
                                                if !k.open(0) {
                                                    break;
                                                }
                                            }
                                            v = 1;
                                            if !k.open(0) {
                                                v = mix(mix(mix(k.g(0, XG) as u64, k.g(0, EXIT).to_bits()), k.g(0, REASON).to_bits()), k.g(0, PNL).to_bits()) | 4;
                                            }
                                            tr.live = std::mem::take(&mut k.live);
                                            tr.pc = k.pc.take();
                                        }
                                        n_solo += 1;
                                        mem.solo_put(sk, v);
                                        v
                                    }
                                };
                            }
                            kb = mix(kb, h);
                        }
                        let found = if case.boxed && !bm.is_null() {
                            // (its numbers in the ranges of a trade kept, and the first yes to what that trade asked is its own end)
                            (*bm).find(kb, &case.nums, &mut |p, yes| match first_yes(ci, p, (base + em) as u32, ((base + em) as u32, 0), 0) {
                                None => yes == 0,
                                Some((x, what)) => yes != 0 && yes == yes_key(1, ci, x, what),
                            })
                        } else {
                            walk(mem, kb, ci, (base + em) as u32, (base + em) as u32 - (1..=3).contains(&step0) as u32)
                        };
                        if let Some(p) = found {
                            n_hit += 1;
                            let (od, om) = (p.out as i64 / nm, p.out as i64 % nm);
                            (emit_raw.borrow_mut())(di, if p.over { od } else { -1 }, p.pnl, p.ill)?;
                            note(base + em, p.last as i64);
                            if p.over {
                                back = Some((od, om, p.nt));
                                break;
                            }
                            taken += 1;
                            day_pnl += p.pnl;
                            m = om.max(t + 1);
                            nt = if om > start.max(first) { p.nt } else { 0 };
                            if p.stop {
                                break;
                            }
                            continue;
                        }
                        key = Some(kb);
                    }
                }
                tr.reset(ci, case);
                let mut ok = case.nlegs > 0;
                for j in 0..case.nlegs {
                    if tr.n >= cap {
                        return Err(-2);
                    }
                    match ask(3, j as i32, 0, t, em, at_open, di, ci, tr.n) {
                        1 => {
                            tr.n += 1;
                            tr.note(lf, lp, tr.n - 1, di);
                        }
                        0 => {
                            ok = false;
                            break;
                        }
                        -5 => return Err(-5),
                        _ => return Err(-1),
                    }
                }
                if !ok {
                    if ask(5, 0, 0, 0, 0, 0, di, ci, 0) == 1 {
                        break; // no options at all today: the day is not tried again
                    }
                    m = t + 1;
                    continue;
                }
                for i in 0..tr.n {
                    let no = *lf.add(i * LF + NO) as i64;
                    if no >= 0 && (no as usize) < NBY {
                        tr.by_no[no as usize] = i as i64;
                    }
                }
                let (last, carry) = plan(lf, tr.n, pos_days, nd, di, end, nm);
                let tm = crate::sweep::prof_now();
                tr.ask = key.map(|_| Reads::default());
                let mut k = kk(&mut tr, lf, lp, cap, ptrs[ci], case, di, at_signal, slip, first, cb, nat, bits, nm, (hd.ticks, hd.now), start);
                let (out_m, why, stop_day) = k.manage(em, last, day_pnl, carry, taken + 1 < maxt, step0)?;
                crate::sweep::prof_add(5, tm);
                note(base + em, base + k.last_u);
                let (k_last, k_adj) = (k.last_u, k.adj_at);
                let range = *k.bx.get();
                let n = k.n;
                let held_on = why == WHY_NONE;
                let b = if held_on { k.mtm(nm - 1).0 } else { 0.0 };
                tr.live = std::mem::take(&mut k.live);
                tr.pc = k.pc.take();
                tr.ask = k.ask.take();
                tr.evs = std::mem::take(&mut k.evs);
                drop(k);
                tr.n = n;
                tr.segs.push((di, em, out_m));
                taken += 1;
                if held_on {
                    tr.base = b;
                    held = true;
                    held_key = key;
                    break;
                }
                let (pnl, ill) = emit(&tr)?;
                let nx = if hd.ticks { next_step(lf, tr.n, base + out_m) } else { 0 };
                if let (Some(kb), Some((mem, _)), Some(r)) = (key, pm, tr.ask.take()) {
                    // (an adjustment that met a day without options leaves the engine's "no options today" mark: such a trade is not kept)
                    if !(*nat).no_opt {
                        let p = Path { pnl, last: (base + k_last) as u32, out: (base + out_m) as u32, ill, over: false,
                                       stop: stop_day, own: false, adj: k_adj == base + k_last, nt: nx, rd: r };
                        if case.boxed && !bm.is_null() {
                            if r.many {
                                mem.left[0].fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                            } else {
                                let yes = if r.by_entry { 2 } else if why == R_EXIT && case.exit.kind == 1 { 1 } else { 0 };
                                (*bm).add(kb, range, p, if yes == 0 { 0 } else { yes_key(1, ci, p.last as i64, yes) });
                            }
                        } else {
                            learn(mem, kb, &tr.evs, ci, why, r, p);
                        }
                    } else {
                        mem.left[2].fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                    }
                    n_run += 1;
                }
                day_pnl += pnl;
                m = out_m.max(t + 1);
                nt = if out_m > start.max(first) { nx } else { 0 };
                if stop_day {
                    break;
                }
            }
        }
    }
    if let Some((mem, _)) = pm {
        mem.hits.fetch_add(n_hit, std::sync::atomic::Ordering::Relaxed);
        mem.runs.fetch_add(n_run, std::sync::atomic::Ordering::Relaxed);
        mem.solos.fetch_add(n_solo, std::sync::atomic::Ordering::Relaxed);
    }
    Ok(())
}

// ── the strike pick's price scan (sim.ltp_rows, sim.with_carry) ──

/// sim.ltp_rows: each strike's last traded price before minute em (its latest non-missing close), NaN for none — p points at the
/// chain's [strike 0, minute 0] close of one side (CE / PE), ss / ms the strike and minute strides in float32 elements
#[no_mangle]
pub unsafe extern "C" fn lc_ltp_rows(p: *const f32, ns: usize, ss: usize, ms: usize, em: usize, out: *mut f64) {
    for k in 0..ns {
        let mut v = f64::NAN;
        let mut u = em;
        while u > 0 {
            u -= 1;
            let x = *p.add(k * ss + u * ms);
            if !x.is_nan() {
                v = x as f64;
                break;
            }
        }
        *out.add(k) = v;
    }
}

/// sim.with_carry: a strike not traded yet today takes its last price the day before — always, or (always = 0) only where that price
/// still fits between today's traded strikes (no dearer strike above it, no cheaper one below it, read on today's prices)
#[no_mangle]
pub unsafe extern "C" fn lc_with_carry(today: *const f64, yday: *const f64, n: usize, ci: i32, always: i32, out: *mut f64) {
    let t = std::slice::from_raw_parts(today, n);
    let y = std::slice::from_raw_parts(yday, n);
    let o = std::slice::from_raw_parts_mut(out, n);
    o.copy_from_slice(t);
    for k in 0..n {
        if !(t[k].is_nan() && !y[k].is_nan()) {
            continue;
        }
        if always == 0 {
            let (dear, cheap) = if ci == 0 { (&t[..k], &t[k + 1..]) } else { (&t[k + 1..], &t[..k]) };
            let dmin = dear.iter().copied().filter(|x| !x.is_nan()).fold(None, |m: Option<f64>, x| Some(m.map_or(x, |m| m.min(x))));
            let cmax = cheap.iter().copied().filter(|x| !x.is_nan()).fold(None, |m: Option<f64>, x| Some(m.map_or(x, |m| m.max(x))));
            if dmin.map_or(false, |d| y[k] > d) || cmax.map_or(false, |c| y[k] < c) {
                continue;
            }
        }
        o[k] = y[k];
    }
}
