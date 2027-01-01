//! 2026-12-25 (owner: "1 crore in 10 – 15 minutes, everywhere"): what every candidate of a search shares, worked out once.
//!
//!   · Store — a term's minutes (one bit a minute, whole words) worked out once for all threads, with a SUMMARY: bit w = word w holds a set bit
//!   · Lazy — a candidate's Entry / Exit: its terms' words joined only where somebody reads them. The joined summary (a superset of the
//!     words that can hold a set bit) tells the entry search which words to look at; a word is joined left to right as cond::combine does,
//!     so every bit is the same as in the whole condition worked out at once
//!   · Picks — which contract a leg opens at a minute (pick.rs), one table for all threads
//!   · Paths — what one trade came to: the same case, leg numbers, entry minute and exit signal always give the same trade (kern.rs run_days)
//!
//! None of it changes a number: a value is either worked out by the engine's own code or read back as that code left it.

use std::cell::Cell;
use std::collections::HashMap;
use std::sync::atomic::{AtomicI64, AtomicU32, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

pub struct TBits {
    pub w: Box<[u64]>,
    pub s: Box<[u64]>,
    pub ones: u64,
    used: AtomicU32,
}

impl TBits {
    pub fn new(w: Box<[u64]>) -> TBits {
        let mut s = vec![0u64; (w.len() + 63) / 64].into_boxed_slice();
        let mut ones = 0u64;
        for (i, &x) in w.iter().enumerate() {
            s[i >> 6] |= ((x != 0) as u64) << (i & 63);
            ones += x.count_ones() as u64;
        }
        TBits { w, s, ones, used: AtomicU32::new(0) }
    }
}

const SHARDS: usize = 64;

/// the terms' bitsets, shared by the search's threads; over the cap the ones used longest ago are let go (a candidate holds its own)
pub struct Store {
    sh: Vec<Mutex<HashMap<Vec<u32>, Arc<TBits>>>>,
    held: AtomicI64,
    pub cap: AtomicI64,
    tick: AtomicU32,
    letting: Mutex<()>,
}

impl Store {
    pub fn new(cap: i64) -> Store {
        Store { sh: (0..SHARDS).map(|_| Mutex::new(HashMap::new())).collect(), held: AtomicI64::new(0), cap: AtomicI64::new(cap),
                tick: AtomicU32::new(1), letting: Mutex::new(()) }
    }

    #[inline]
    fn shard(k: &[u32]) -> usize {
        let mut h = 0x9E37_79B9_7F4A_7C15u64;
        for &x in k {
            h = (h ^ x as u64).wrapping_mul(0xC2B2_AE3D_27D4_EB4F).rotate_left(23);
        }
        (h >> 40) as usize % SHARDS
    }

    /// the bitset of key k — from the store, or worked out by `make` (two threads may work out the same one: the same bits)
    pub fn get(&self, k: Vec<u32>, make: impl FnOnce() -> Box<[u64]>) -> Arc<TBits> {
        let sh = &self.sh[Self::shard(&k)];
        let now = self.tick.load(Ordering::Relaxed);
        if let Some(a) = sh.lock().unwrap().get(&k) {
            if a.used.load(Ordering::Relaxed) != now {
                a.used.store(now, Ordering::Relaxed);
            }
            return a.clone();
        }
        let a = Arc::new(TBits::new(make()));
        a.used.store(now, Ordering::Relaxed);
        let b = (a.w.len() + a.s.len()) as i64 * 8 + 128;
        if sh.lock().unwrap().insert(k, a.clone()).is_none() {
            let h = self.held.fetch_add(b, Ordering::Relaxed) + b;
            if h > self.cap.load(Ordering::Relaxed) {
                self.let_go();
            }
        }
        a
    }

    fn let_go(&self) {
        let _g = match self.letting.try_lock() {
            Ok(g) => g,
            Err(_) => return, // (another thread is at it)
        };
        let cap = self.cap.load(Ordering::Relaxed);
        if self.held.load(Ordering::Relaxed) <= cap {
            return;
        }
        let mut ages: Vec<u32> = Vec::new();
        for s in &self.sh {
            ages.extend(s.lock().unwrap().values().map(|a| a.used.load(Ordering::Relaxed)));
        }
        if ages.is_empty() {
            return;
        }
        // the older half goes (all of one age — a store too small for one batch —: every one goes)
        let k = ages.len() / 2;
        ages.sort_unstable();
        let mid = ages[k];
        let from = if ages[0] == mid { mid + 1 } else { mid };
        for s in &self.sh {
            s.lock().unwrap().retain(|_, a| {
                let keep = a.used.load(Ordering::Relaxed) >= from;
                if !keep {
                    self.held.fetch_sub((a.w.len() + a.s.len()) as i64 * 8 + 128, Ordering::Relaxed);
                }
                keep
            });
        }
    }

    /// a new batch of candidates: what it uses counts as used later than before
    pub fn next(&self) {
        self.tick.fetch_add(1, Ordering::Relaxed);
    }

    #[allow(dead_code)]
    pub fn clear(&self) {
        for s in &self.sh {
            s.lock().unwrap().clear();
        }
        self.held.store(0, Ordering::Relaxed);
    }

    #[allow(dead_code)]
    pub fn held(&self) -> i64 {
        self.held.load(Ordering::Relaxed)
    }
}

/// a candidate's condition read where somebody looks: terms joined left to right (0 AND · 1 OR), exactly cond::combine's bits
#[derive(Default)]
pub struct Lazy {
    hold: Vec<Arc<TBits>>,
    t: Vec<*const u64>,
    j: Vec<u8>,
    s: Vec<u64>, // the joined summary: a word it leaves out has no set bit
    all_and: bool,
    nest: bool, // some of t are other Lazys (their address with the low bit set)
    last: Cell<(usize, u64)>,
}

/// one term of a Lazy: its minutes, or another condition joined where it is read ("a Signal is true")
pub enum Item {
    B(Arc<TBits>),
    L(u64), // tag()
}

impl Lazy {
    /// the condition of these terms; none = never true. Joined by AND only, the order of the terms changes nothing: the rarest first
    pub fn set(&mut self, mut ts: Vec<Arc<TBits>>, joins: &[u8], nw: usize) {
        self.all_and = joins.iter().all(|&j| j == 0);
        if self.all_and && ts.len() > 1 {
            ts.sort_by_key(|a| a.ones);
        }
        self.j.clear();
        self.j.extend_from_slice(joins);
        self.t.clear();
        self.t.extend(ts.iter().map(|a| a.w.as_ptr()));
        self.s.clear();
        match ts.first() {
            None => self.s.resize((nw + 63) / 64, 0),
            Some(a) => self.s.extend_from_slice(&a.s),
        }
        for (j, a) in joins.iter().zip(ts.iter().skip(1)) {
            if *j == 0 {
                self.s.iter_mut().zip(a.s.iter()).for_each(|(x, y)| *x &= *y);
            } else {
                self.s.iter_mut().zip(a.s.iter()).for_each(|(x, y)| *x |= *y);
            }
        }
        self.nest = false;
        self.hold = ts;
        self.last.set((usize::MAX, 0));
    }

    /// set() with terms that may be conditions themselves (2026-12-25, the manual grid)
    pub fn set_items(&mut self, mut its: Vec<Item>, joins: &[u8], nw: usize) {
        self.all_and = joins.iter().all(|&j| j == 0);
        if self.all_and && its.len() > 1 {
            its.sort_by_key(|a| match a {
                Item::B(b) => b.ones,
                Item::L(_) => u64::MAX,
            });
        }
        self.nest = its.iter().any(|a| matches!(a, Item::L(_)));
        self.j.clear();
        self.j.extend_from_slice(joins);
        self.t.clear();
        self.s.clear();
        for (k, a) in its.iter().enumerate() {
            let (p, s) = match a {
                Item::B(b) => (b.w.as_ptr(), &b.s[..]),
                Item::L(l) => (*l as *const u64, unsafe { &(*((*l & !1) as *const Lazy)).s[..] }),
            };
            self.t.push(p);
            if k == 0 {
                self.s.extend_from_slice(s);
            } else if joins[k - 1] == 0 {
                self.s.iter_mut().zip(s).for_each(|(x, y)| *x &= *y);
            } else {
                self.s.iter_mut().zip(s).for_each(|(x, y)| *x |= *y);
            }
        }
        if its.is_empty() {
            self.s.resize((nw + 63) / 64, 0);
        }
        self.hold.clear();
        self.hold.extend(its.into_iter().filter_map(|a| match a {
            Item::B(b) => Some(b),
            _ => None,
        }));
        self.last.set((usize::MAX, 0));
    }

    fn word_nest(&self, wi: usize) -> u64 {
        let at = |p: *const u64| unsafe {
            if p as usize & 1 != 0 { (*((p as usize & !1) as *const Lazy)).word(wi) } else { *p.add(wi) }
        };
        let mut x = at(self.t[0]);
        for (j, &p) in self.j.iter().zip(&self.t[1..]) {
            if *j == 0 {
                if x != 0 {
                    x &= at(p);
                }
            } else {
                x |= at(p);
            }
        }
        self.last.set((wi, x));
        x
    }

    #[inline]
    pub fn word(&self, wi: usize) -> u64 {
        if (self.s[wi >> 6] >> (wi & 63)) & 1 == 0 {
            return 0;
        }
        let (k, v) = self.last.get();
        if k == wi {
            return v;
        }
        if self.nest {
            return self.word_nest(wi);
        }
        let mut x = unsafe { *self.t[0].add(wi) };
        if self.all_and {
            for p in &self.t[1..] {
                if x == 0 {
                    break;
                }
                x &= unsafe { *p.add(wi) };
            }
        } else {
            for (j, p) in self.j.iter().zip(&self.t[1..]) {
                let y = unsafe { *p.add(wi) };
                if *j == 0 {
                    x &= y;
                } else {
                    x |= y;
                }
            }
        }
        self.last.set((wi, x));
        x
    }

    #[inline]
    pub fn get(&self, i: usize) -> bool {
        (self.word(i >> 6) >> (i & 63)) & 1 != 0
    }

    /// the first set minute at or after i, before lim (lim: none)
    #[inline]
    pub fn next(&self, i: usize, lim: usize) -> usize {
        if i >= lim {
            return lim;
        }
        let mut wi = i >> 6;
        let mut mask = !0u64 << (i & 63);
        let last = (lim - 1) >> 6;
        while wi <= last {
            let sw = self.s[wi >> 6] >> (wi & 63);
            if sw == 0 {
                wi = (wi | 63) + 1;
                mask = !0;
                continue;
            }
            let z = sw.trailing_zeros() as usize;
            if z > 0 {
                wi += z;
                mask = !0;
                if wi > last {
                    break;
                }
            }
            let w = self.word(wi) & mask;
            if w != 0 {
                return (wi * 64 + w.trailing_zeros() as usize).min(lim);
            }
            wi += 1;
            mask = !0;
        }
        lim
    }

    /// every word that can hold a set bit, in order (the fingerprint of a whole condition)
    pub fn each(&self, mut f: impl FnMut(usize, u64)) {
        for (k, &s0) in self.s.iter().enumerate() {
            let mut s = s0;
            while s != 0 {
                let wi = k * 64 + s.trailing_zeros() as usize;
                s &= s - 1;
                let w = self.word(wi);
                if w != 0 {
                    f(wi, w);
                }
            }
        }
    }
}

/// a condition pointer that names a Lazy (bitsets are 8-byte aligned: the low bit is free)
#[inline]
pub fn tag(l: &Lazy) -> u64 {
    l as *const Lazy as u64 | 1
}

/// the first set minute at or after i, before lim (lim: none) — of a plain bitset or a Lazy
#[inline]
pub unsafe fn next_set(p: u64, i: usize, lim: usize) -> usize {
    if p & 1 != 0 {
        return (*((p & !1) as *const Lazy)).next(i, lim);
    }
    let w = p as *const u64;
    let mut i = i;
    while i < lim {
        let word = *w.add(i >> 6) >> (i & 63);
        if word != 0 {
            return (i + word.trailing_zeros() as usize).min(lim);
        }
        i = (i | 63) + 1;
    }
    lim
}

// ── the strike picks ──

/// one minute's pick of one leg rule: written once (0 empty · 1 being written · 2 a contract · 3 + the reason it failed)
#[repr(C)]
struct Pick {
    state: AtomicU32,
    eid: std::cell::UnsafeCell<i32>,
    p: std::cell::UnsafeCell<u64>,
    raw: std::cell::UnsafeCell<f64>,
    strike: std::cell::UnsafeCell<f64>,
    rs: std::cell::UnsafeCell<u32>,
    cs: std::cell::UnsafeCell<u32>,
    fut_k: std::cell::UnsafeCell<u32>,
    ci: std::cell::UnsafeCell<u32>,
}

/// zeroed memory the system hands out page by page as it is touched
struct Zeroed<T> {
    p: *mut T,
    n: usize,
}

impl<T> Zeroed<T> {
    fn new(n: usize) -> Zeroed<T> {
        let l = std::alloc::Layout::array::<T>(n.max(1)).unwrap();
        let p = unsafe { std::alloc::alloc_zeroed(l) as *mut T };
        if p.is_null() {
            std::alloc::handle_alloc_error(l);
        }
        Zeroed { p, n: n.max(1) }
    }
    #[inline]
    fn at(&self, i: usize) -> &T {
        debug_assert!(i < self.n);
        unsafe { &*self.p.add(i) }
    }
}

impl<T> Drop for Zeroed<T> {
    fn drop(&mut self) {
        unsafe { std::alloc::dealloc(self.p as *mut u8, std::alloc::Layout::array::<T>(self.n).unwrap()) }
    }
}

pub struct Tab {
    v: Zeroed<Pick>,
}

/// what a pick came to, as nat.rs keeps it: the minutes' address and strides, the expiry, the future's place, the strike, CE / PE, the price
#[derive(Clone, Copy)]
pub struct Got {
    pub p: u64,
    pub rs: usize,
    pub cs: usize,
    pub eid: i32,
    pub fut_k: usize,
    pub strike: f64,
    pub ci: usize,
    pub raw: f64,
}

impl Tab {
    #[inline]
    pub fn get(&self, i: usize) -> Option<Result<Got, u32>> {
        if i >= self.v.n {
            return None;
        }
        let e = self.v.at(i);
        match e.state.load(Ordering::Acquire) {
            0 | 1 => None,
            2 => unsafe {
                Some(Ok(Got { p: *e.p.get(), rs: *e.rs.get() as usize, cs: *e.cs.get() as usize, eid: *e.eid.get(), fut_k: *e.fut_k.get() as usize,
                              strike: *e.strike.get(), ci: *e.ci.get() as usize, raw: *e.raw.get() }))
            },
            s => Some(Err(s - 3)),
        }
    }

    pub fn put(&self, i: usize, r: Result<Got, u32>) {
        if i >= self.v.n {
            return;
        }
        let e = self.v.at(i);
        if e.state.compare_exchange(0, 1, Ordering::Acquire, Ordering::Relaxed).is_err() {
            return; // (another thread has it: the same pick)
        }
        let s = match r {
            Ok(g) => {
                if g.rs > u32::MAX as usize || g.cs > u32::MAX as usize {
                    e.state.store(0, Ordering::Release);
                    return;
                }
                unsafe {
                    *e.p.get() = g.p;
                    *e.rs.get() = g.rs as u32;
                    *e.cs.get() = g.cs as u32;
                    *e.eid.get() = g.eid;
                    *e.fut_k.get() = g.fut_k as u32;
                    *e.strike.get() = g.strike;
                    *e.ci.get() = g.ci as u32;
                    *e.raw.get() = g.raw;
                }
                2
            }
            Err(k) => 3 + k,
        };
        e.state.store(s, Ordering::Release);
    }
}

/// the picks of every leg rule the search opens (a rule = its own key and "at the minute's open"): minute → contract, shared by the
/// threads. At most `room` bytes: a rule past it keeps the thread's own memo
pub struct Picks {
    m: usize,
    room: AtomicI64,
    tabs: Mutex<HashMap<(u64, u8), Option<Arc<Tab>>>>,
}

impl Picks {
    pub fn new(m: usize, room: i64) -> Picks {
        Picks { m, room: AtomicI64::new(room), tabs: Mutex::new(HashMap::new()) }
    }

    pub fn tab(&self, pk: u64, at_open: u8) -> Option<Arc<Tab>> {
        let mut t = self.tabs.lock().unwrap();
        t.entry((pk, at_open))
            .or_insert_with(|| {
                let b = (self.m * std::mem::size_of::<Pick>()) as i64;
                if self.room.load(Ordering::Relaxed) < b {
                    return None;
                }
                self.room.fetch_sub(b, Ordering::Relaxed);
                Some(Arc::new(Tab { v: Zeroed::new(self.m) }))
            })
            .clone()
    }
}

// ── the trades ──

/// the minutes a trade asked "an exit signal now?" (x) and, with nothing open and an adjustment still to come, "a new entry now?" (e) — on the
/// way it goes when every answer is no. Ranges of global minutes, inclusive; inside an x range the day's last minute and the minutes before
/// the first signal minute are not asked (kern.rs K::manage)
#[derive(Clone, Copy, Default, Debug)]
pub struct Reads {
    pub x: [(u32, u32); 3],
    pub e: [(u32, u32); 2],
    pub nx: usize,
    pub ne: usize,
    pub joined: bool,   // the last asked-exit minute and the next one belong together
    pub many: bool,     // more stretches than fit: the trade is not remembered
    pub by_entry: bool, // it ended because a new entry came while it waited
}

impl Reads {
    #[inline]
    pub fn exit(&mut self, g: u32) {
        if self.joined && self.nx > 0 {
            self.x[self.nx - 1].1 = g;
        } else if self.nx < 3 {
            self.x[self.nx] = (g, g);
            self.nx += 1;
        } else {
            self.many = true;
        }
        self.joined = true;
    }
    #[inline]
    pub fn entry(&mut self, g: u32) {
        if self.ne > 0 && self.e[self.ne - 1].1 + 1 == g {
            self.e[self.ne - 1].1 = g;
        } else if self.ne < 2 {
            self.e[self.ne] = (g, g);
            self.ne += 1;
        } else {
            self.many = true;
        }
    }
}

/// (2026-12-25, the manual grid) an adjustment whose condition the settings change said yes: the minute, which adjustment, was it the clock
/// only — and what the trade asked before it (since its entry, or since the adjustment before)
#[derive(Clone, Copy, Debug)]
pub struct Step {
    pub at: u32,
    pub k: u32,
    pub clk: bool,
    pub rd: Reads,
}

/// what one trade came to, and what it asked on the way
#[derive(Clone, Copy, Debug)]
pub struct Path {
    pub pnl: f64,
    pub last: u32,  // the last minute its day loop looked at (day × nm + minute)
    pub out: u32,   // the minute it was out
    pub ill: bool,
    pub over: bool, // held overnight (its last day is out's)
    pub stop: bool, // the day stops with it (a day limit)
    pub own: bool,  // it ran to its own end (every answer was no)
    pub adj: bool,  // its adjustments were asked at `last` too (off: until the minute before)
    pub nt: u8,     // (2026-12-31) 1 + the step inside `out` a new entry may come at (sim.next_step), 0 at its close
    pub rd: Reads,
}

/// the most knob numbers of one case a trade keeps ranges for
pub const NB: usize = 8;

/// 2026-12-25 (the manual grid: a number inside an adjustment that reads a leg — "profit % below N AND RSI above M" — ran every trade again
/// for every value): while a trade runs, every comparison with such a number narrows the range the number could move in with the same answer.
/// Every setting whose numbers lie in the ranges is told the same all along: the same trade. The next / previous double keep > and < exact
pub type Range = ([f64; NB], [f64; NB]);

pub fn up(x: f64) -> f64 {
    if x == 0.0 { f64::from_bits(1) } else if x == f64::INFINITY { x } else if x > 0.0 { f64::from_bits(x.to_bits() + 1) } else { f64::from_bits(x.to_bits() - 1) }
}
pub fn dn(x: f64) -> f64 {
    -up(-x)
}

struct BoxE {
    r: Range,
    p: Path,
    yes: u64, // what ended it (0 its own end), as the asker's answer must be
    next: u32,
}

#[derive(Default)]
struct Age {
    head: std::collections::HashMap<u64, u32, std::hash::BuildHasherDefault<Mixed>>,
    v: Vec<BoxE>,
}

/// (keys that are hashes already)
#[derive(Default)]
struct Mixed(u64);
impl std::hash::Hasher for Mixed {
    fn finish(&self) -> u64 {
        self.0
    }
    fn write(&mut self, b: &[u8]) {
        b.iter().for_each(|&x| self.0 = mix(self.0, x as u64));
    }
    fn write_u64(&mut self, x: u64) {
        self.0 = x;
    }
}

/// a thread's trades with their ranges, by the entry: the last one met first. Two ages (what is read again moves to the newer)
#[derive(Default)]
pub struct Boxes {
    new: Age,
    old: Age,
}

const BOXES: usize = 24_000; // of one age (~5 MB)

impl Age {
    fn find(&mut self, k: u64, nums: &[f64], ok: &mut dyn FnMut(&Path, u64) -> bool) -> Option<u32> {
        let h = *self.head.get(&k)?;
        let (mut i, mut prev) = (h, u32::MAX);
        while i != u32::MAX {
            let e = &self.v[i as usize];
            if nums.iter().enumerate().all(|(j, &x)| x >= e.r.0[j] && x <= e.r.1[j]) && ok(&e.p, e.yes) {
                if prev != u32::MAX {
                    self.v[prev as usize].next = self.v[i as usize].next;
                    self.v[i as usize].next = h;
                    self.head.insert(k, i);
                }
                return Some(i);
            }
            prev = i;
            i = e.next;
        }
        None
    }
}

impl Boxes {
    /// the trade kept under k that this setting's numbers and answers give too
    pub fn find(&mut self, k: u64, nums: &[f64], ok: &mut dyn FnMut(&Path, u64) -> bool) -> Option<Path> {
        if let Some(i) = self.new.find(k, nums, ok) {
            return Some(self.new.v[i as usize].p);
        }
        let i = self.old.find(k, nums, ok)?;
        let e = &self.old.v[i as usize];
        let (r, p, yes) = (e.r, e.p, e.yes);
        self.add(k, r, p, yes);
        Some(p)
    }
    pub fn add(&mut self, k: u64, r: Range, p: Path, yes: u64) {
        if self.new.v.len() >= BOXES {
            self.old = std::mem::take(&mut self.new);
        }
        let i = self.new.v.len() as u32;
        let next = self.new.head.insert(k, i).unwrap_or(u32::MAX);
        self.new.v.push(BoxE { r, p, yes, next });
    }
}

/// one trade, one cache line; k = the key ^ every other word: a row half written by another thread does not match
#[repr(C, align(64))]
struct Row {
    k: AtomicU64,
    v: [AtomicU64; 7],
}

/// trades by their key, shared without locks (two places a key; one is written over when both are taken)
pub struct Paths {
    v: Zeroed<Row>,
    mask: usize,
    solo: Zeroed<[AtomicU64; 2]>, // (2026-12-25) an entry's leg with some stop / target / trail → how it would close by itself (key ^ it, it)
    smask: usize,
    pub solos: AtomicI64, // … worked out
    pub hits: AtomicI64,
    pub runs: AtomicI64,
    pub left: [AtomicI64; 3], // not kept: asked in too many stretches · held overnight with a day limit · met a day without options
}

#[inline]
pub fn mix(h: u64, v: u64) -> u64 {
    let mut x = (h ^ v).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    x ^= x >> 32;
    x = x.wrapping_mul(0xD6E8_FEB8_6659_FD93);
    x ^ (x >> 29)
}

impl Paths {
    pub fn new(bytes: usize) -> Paths {
        let n = (bytes / std::mem::size_of::<Row>()).max(1024);
        let n = 1usize << (usize::BITS - 1 - n.leading_zeros());
        let sn = (n / 2).max(1024); // (an eighth of the trades' memory on top)
        Paths { v: Zeroed::new(n), mask: n - 1, solo: Zeroed::new(sn), smask: sn - 1, solos: AtomicI64::new(0), hits: AtomicI64::new(0), runs: AtomicI64::new(0), left: [AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0)] }
    }

    #[inline]
    pub fn solo(&self, key: u64) -> Option<u64> {
        let r = self.solo.at((key >> 9) as usize & self.smask);
        let v = r[1].load(Ordering::Relaxed);
        if v != 0 && r[0].load(Ordering::Relaxed) ^ v == key { Some(v) } else { None }
    }
    #[inline]
    pub fn solo_put(&self, key: u64, v: u64) {
        let r = self.solo.at((key >> 9) as usize & self.smask);
        r[0].store(key ^ v, Ordering::Relaxed);
        r[1].store(v, Ordering::Relaxed);
    }

    #[inline]
    pub fn get(&self, key: u64) -> Option<Path> {
        let i = (key >> 7) as usize & self.mask;
        for q in [i, i ^ 1] {
            let r = self.v.at(q);
            let k = r.k.load(Ordering::Relaxed);
            let mut w = [0u64; 7];
            let mut c = k;
            for (x, a) in w.iter_mut().zip(r.v.iter()) {
                *x = a.load(Ordering::Relaxed);
                c ^= *x;
            }
            if c != key || w[1] >> 63 == 0 {
                continue;
            }
            let two = |v: u64| ((v & 0xFFFF_FFFF) as u32, (v >> 32) as u32);
            let m = w[1];
            return Some(Path {
                pnl: f64::from_bits(w[0]),
                last: (m & 0x0FFF_FFFF) as u32,
                out: ((m >> 28) & 0x0FFF_FFFF) as u32,
                ill: (m >> 56) & 1 != 0,
                over: (m >> 57) & 1 != 0,
                stop: (m >> 58) & 1 != 0,
                own: (m >> 59) & 1 != 0,
                adj: (m >> 60) & 1 != 0,
                nt: ((m >> 61) & 3) as u8,
                rd: Reads { x: [two(w[2]), two(w[3]), two(w[4])], e: [two(w[5]), two(w[6])],
                            nx: (w[2] != 0) as usize + (w[3] != 0) as usize + (w[4] != 0) as usize, ne: (w[5] != 0) as usize + (w[6] != 0) as usize,
                            joined: false, many: false, by_entry: false },
            });
        }
        None
    }

    #[inline]
    pub fn put(&self, key: u64, p: &Path) {
        if p.last >= 1 << 28 || p.out >= 1 << 28 {
            return;
        }
        let i = (key >> 7) as usize & self.mask;
        let free = |q: usize| self.v.at(q).v[1].load(Ordering::Relaxed) == 0;
        let q = if free(i) {
            i
        } else if free(i ^ 1) {
            i ^ 1
        } else {
            i ^ (key as usize & 1)
        };
        let one = |r: (u32, u32)| r.0 as u64 | (r.1 as u64) << 32;
        let mut w = [p.pnl.to_bits(),
                     p.last as u64 | (p.out as u64) << 28 | (p.ill as u64) << 56 | (p.over as u64) << 57 | (p.stop as u64) << 58 | (p.own as u64) << 59 | (p.adj as u64) << 60 | (p.nt as u64) << 61 | 1 << 63,
                     0, 0, 0, 0, 0];
        for j in 0..p.rd.nx {
            w[2 + j] = one(p.rd.x[j]);
        }
        for j in 0..p.rd.ne {
            w[5 + j] = one(p.rd.e[j]);
        }
        let r = self.v.at(q);
        r.k.store(w.iter().fold(key, |a, &x| a ^ x), Ordering::Relaxed);
        for (a, &x) in r.v.iter().zip(w.iter()) {
            a.store(x, Ordering::Relaxed);
        }
    }
}

unsafe impl Sync for Tab {}
unsafe impl Send for Tab {}
unsafe impl Sync for Paths {}
unsafe impl Send for Paths {}
// (a pick is written once, before its state says so: a panic elsewhere leaves nothing half-read)
impl std::panic::RefUnwindSafe for Tab {}
impl std::panic::RefUnwindSafe for Picks {}
