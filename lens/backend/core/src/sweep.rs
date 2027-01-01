//! The optimizer's whole sweep in Rust (round 54 phase 4; owner 2026-11-26: "1 crore in a few minutes … it must follow the Quantman
//! result … quality is very very important"). No Python per setting: engine/sweep.py builds a plan once — the knobs and their values,
//! the indicator variants (worked out by the Python engine itself), every condition as terms over those variants and the knob numbers,
//! each case's kernel descriptor (core.py Kernel._case, the very one the plain engine uses) with the places a knob's number goes, the legs
//! (native.py) likewise, the validity of the knob values (strategy.normalize's own answers) — and the threads here test the settings:
//!
//!   setting → its knob values (mixed radix, the grid's order) → is it valid → every condition's bitset (cond.rs; cached per thread,
//!   keyed by exactly what it reads: the variants and numbers) → the patched descriptors parsed (kern.rs) → the legs (nat.rs) → the
//!   day loop (kern.rs run_days, the optimizer's lean run) → the counted trades → the row (stats.rs) → the store (rows, state)
//!
//! Each piece is the engine's own, checked bit for bit (stats_cmp, pick_cmp, cond_cmp); engine/sweep.py checks the whole plan on
//! sample settings against the Python engine before a search uses it, and a search it cannot take keeps the Python engine.

use crate::bits::{mix, tag, Item, Lazy, Paths, Picks, Store, TBits};
use crate::cond::{combine, term_nm as eval_term, Node as CNode, Term as CTerm};
use crate::kern::{parse_case, parse_head, run_days, Case, LF};
use crate::nat::{parse_leg, Mkts, Native};
use std::collections::HashMap;
use std::slice;
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};

const CAP: usize = 2048;
const CHUNK: i64 = 32;
// round 57, "same output → skip" (owner 2026-11-28: "if the outputs are the same, skip the unwanted one … but analyse everything"): the
// settings a thread worked out lately (RING work positions) and the runs they share (NE runs, each with the minutes it read)
const RING: usize = 65_536;
const NE: usize = 2_048;

#[derive(Clone, Copy)]
enum PNode {
    Num(f64),
    Knob(usize),
    Arr(*const f64),
    Slot(usize, usize),
    Clock,
    Math(u8),
    Sig(usize),
}

#[derive(Clone, Copy, PartialEq)]
enum Dep {
    Slot(usize),
    Knob(usize),
}

struct PTerm {
    op: u8,
    left: Vec<PNode>,
    right: Vec<PNode>,
    deps: Vec<Dep>,
    clock: bool,
}

struct PCond {
    terms: Vec<usize>,
    joins: Vec<u8>,
    deps: Vec<Dep>,
    clock: bool,
}

struct Slot {
    knobs: Vec<usize>,
    nout: usize,
    ptrs: Vec<*const f64>, // variant × nout + output
    // 2026-12-25 (the manual grid): each variant's candle interval when its arrays hold one value a CANDLE (0 / 1, or no table: a value a
    // minute) — read into minutes by the thread that tests it (Worker::slot_arr = indicators.to_minutes): a third (3 minutes) of the memory
    tf: Vec<u32>,
}

enum PSrc {
    Cond(usize, bool),
    Arr(*const f64),
    Slot(usize, usize),
}

struct CaseT {
    cd: Vec<f64>,
    patch: Vec<(usize, usize)>,
    src: Vec<PSrc>,
    mix: Option<Mix>,
}

/// (2026-12-30, owner: "Mutation is slow on quants like Q1843" — an Exit row "minutes from entry" sent the whole mutation to Python) a case whose
/// own Exit when reads a leg's numbers, in the genetic mutation: the candidate's rows are read minute by minute in the trade loop, the
/// template's own rows as the kernel reads them for that quant, an added indicator's row as its ready bits. A candidate without a
/// leg-reading row has an ordinary Exit: a bitset (places at, at + 1)
struct Mix {
    slot: usize,
    at: usize,
    of: HashMap<u32, MixRow>, // a term's id → its row
}

struct MixRow {
    j: usize,   // its place in the template's Exit
    op: i32,    // its comparison (the flipped one), −1 the template's
    leg: bool,
    clock: bool,
}

struct LegT {
    spec: Vec<f64>,
    patch: Vec<(usize, usize)>,
    ind_e: *const i32,
    ind_k: *const f64,
}

struct Group {
    knobs: Vec<usize>,
    table: Vec<u8>,
}

pub struct Sweep {
    mk: *const Mkts,
    pos: bool,
    head: Vec<f64>,
    head_patch: Vec<(usize, usize)>,
    pub(crate) vals: Vec<Vec<f64>>,
    order: Vec<usize>,
    slots: Vec<Slot>,
    terms: Vec<PTerm>,
    conds: Vec<PCond>,
    cases: Vec<CaseT>,
    legs: Vec<LegT>,
    case_legs: Vec<Vec<usize>>,
    adj_legs: Vec<Vec<Vec<i64>>>,
    groups: Vec<Group>,
    pub(crate) m: usize,
    mk_first: i64,
    pub(crate) spec: Vec<i64>,
    pub(crate) width: usize,
    cache_bytes: usize,
    nm: usize,        // minutes in this market's day (lc_sw_set 3; NSE 375 the default)
    skip: bool,       // "same output → skip" on (lc_sw_set 1)
    keep: Vec<usize>, // the row's numbers the store keeps, in order (empty: all) — lc_sw_keep
    pub(crate) need: Vec<u8>, // per part of the row: the slow numbers worked out (stats::row_need) — lc_sw_need
    // round 66, the genetic mutation in Rust (gm.rs): a case's Entry / Exit taken from the candidate (dynmap: condition → its slot, case × 2
    // + side; −1 a fixed one), and the genes — one byte a minute: the levels below the value (low 5 bits), equal to a level (bit 5), 255 NaN
    pub(crate) dynmap: Vec<i32>,
    pub(crate) ndyn: usize,
    pub(crate) genes: Vec<*const u8>,
    // round 70, the adjustment mutation on Rust: an adjustment's own terms a candidate may switch off — (case, the term's op in its
    // descriptor, the op, the neutral op 9 true · 10 false); a candidate's Genome.rm names the ones it switches off (lc_sw_rmtab)
    pub(crate) rmtab: Vec<(usize, usize, f64, f64)>,
    // 2026-12-25 (bits.rs), shared by the threads: the strike picks and the trades already run; lc_sw_set 4 / 5 their megabytes (0 off),
    // 6 a candidate's conditions joined where they are read (off: whole, as before) — none changes a number
    pub(crate) paths_mb: i32,
    pub(crate) picks_mb: i32,
    pub(crate) lazy: bool,
    solo: bool, // lc_sw_set 8: a leg's stop / target / trail known by how the leg closes (off: by the numbers)
    asks: bool, // lc_sw_set 7: trades remembered across an adjustment's changing condition (off: as before, one condition at a time)
    paths: std::sync::OnceLock<Paths>,
    picks: std::sync::OnceLock<Picks>,
    gstore: std::sync::OnceLock<Store>, // the grid's terms, worked out once for all the threads
}

unsafe impl Sync for Sweep {}

impl Sweep {
    /// the knobs that change only condition bitsets (a number in a term, an indicator read only by terms): two settings that differ in
    /// such a knob alone run the same way as long as every bit the kernel reads is the same
    fn cond_knobs(&self) -> Vec<bool> {
        let mut ok = vec![true; self.vals.len()];
        for &(_, q) in &self.head_patch {
            ok[q] = false;
        }
        for c in &self.cases {
            for &(_, q) in &c.patch {
                ok[q] = false;
            }
            for s in &c.src {
                if let PSrc::Slot(sl, _) = *s {
                    for &q in &self.slots[sl].knobs {
                        ok[q] = false;
                    }
                }
            }
        }
        for l in &self.legs {
            for &(_, q) in &l.patch {
                ok[q] = false;
            }
        }
        ok
    }
}

/// a run of the kernel a setting gave: the minutes it read in trades (global ranges) and its row
struct Exec {
    id: u64,
    ranges: Vec<(u32, u32)>,
    row: Vec<f64>,
}

/// a gene's / formula's bytes → its minutes above / below level lv: "above level k" = more than k levels lie below the value, "below level k"
/// = at most k levels lie at or below it, 255 (NaN) neither — numpy's float64 comparisons, exactly. 64 minutes at a time: the answers as
/// bytes (the compiler works them out side by side), then eight bytes → eight bits by one multiplication
fn byte_words(bs: &[u8], op: u8, lv: u8, nw: usize) -> Box<[u64]> {
    let mut w = vec![0u64; nw].into_boxed_slice();
    let mut t = [0u8; 64];
    for (wi, ch) in bs.chunks(64).enumerate() {
        t = [0u8; 64];
        if op == 0 {
            for (o, &x) in t.iter_mut().zip(ch) {
                *o = ((x & 31) > lv) as u8 & (x != 255) as u8;
            }
        } else {
            for (o, &x) in t.iter_mut().zip(ch) {
                *o = ((x & 31) + ((x >> 5) & 1) <= lv) as u8 & (x != 255) as u8;
            }
        }
        let mut m = 0u64;
        for (k, q) in t.chunks_exact(8).enumerate() {
            let v = u64::from_le_bytes([q[0], q[1], q[2], q[3], q[4], q[5], q[6], q[7]]);
            m |= (v.wrapping_mul(0x0102_0408_1020_4080) >> 56) << (8 * k);
        }
        w[wi] = m;
    }
    let _ = t;
    w
}

/// two bitsets equal on the minutes s … e (inclusive) of every range
unsafe fn eq_on(a: u64, b: u64, ranges: &[(u32, u32)]) -> bool {
    let (pa, pb) = (a as *const u64, b as *const u64);
    for &(s, e) in ranges {
        let (ws, we) = ((s >> 6) as usize, (e >> 6) as usize);
        for wi in ws..=we {
            let mut m = !0u64;
            if wi == ws {
                m &= !0u64 << (s & 63);
            }
            if wi == we {
                m &= !0u64 >> (63 - (e & 63));
            }
            if (*pa.add(wi) ^ *pb.add(wi)) & m != 0 {
                return false;
            }
        }
    }
    true
}

/// mixed radix, the first knob outermost
fn index_of(knobs: &[usize], c: &[usize], vals: &[Vec<f64>]) -> usize {
    let mut i = 0usize;
    for &k in knobs {
        i = i * vals[k].len() + c[k];
    }
    i
}

/// a quick hash for the bitsets' keys (a few small numbers)
#[derive(Default)]
struct Quick(u64);

impl std::hash::Hasher for Quick {
    fn finish(&self) -> u64 {
        self.0 ^ (self.0 >> 29)
    }
    fn write(&mut self, b: &[u8]) {
        for c in b.chunks(8) {
            let mut x = [0u8; 8];
            x[..c.len()].copy_from_slice(c);
            self.write_u64(u64::from_le_bytes(x));
        }
    }
    fn write_u64(&mut self, v: u64) {
        self.0 = (self.0.rotate_left(23) ^ v).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    }
    fn write_usize(&mut self, v: usize) {
        self.write_u64(v as u64);
    }
}

type Map = HashMap<Vec<u32>, Box<[u64]>, std::hash::BuildHasherDefault<Quick>>;

/// a thread's condition bitsets, two ages of them (2026-12-25, the manual grid): full, the older age goes and the newer becomes the older; one
/// read again moves to the newer. What every setting reads (the entry's terms) so stays, only what no setting asks any more goes — before, the
/// whole cache was emptied every few hundred settings and all of it worked out again. A bitset keeps its place in memory until it goes
#[derive(Default)]
struct Kept {
    new: Map,
    old: Map,
    spare: Vec<Box<[u64]>>,
}

impl Kept {
    fn get(&mut self, k: &Vec<u32>) -> Option<*const u64> {
        if let Some(w) = self.new.get(k) {
            return Some(w.as_ptr());
        }
        let (k, w) = self.old.remove_entry(k)?;
        let p = w.as_ptr();
        self.new.insert(k, w);
        Some(p)
    }
    fn put(&mut self, k: Vec<u32>, w: Box<[u64]>) -> *const u64 {
        let p = w.as_ptr();
        self.new.insert(k, w);
        p
    }
    /// room for a bitset (its words are written over)
    fn room(&mut self, nw: usize) -> Box<[u64]> {
        self.spare.pop().unwrap_or_else(|| vec![0u64; nw].into_boxed_slice())
    }
    fn turn(&mut self) {
        let gone = std::mem::replace(&mut self.old, std::mem::take(&mut self.new));
        self.spare.clear();
        self.spare.extend(gone.into_values());
    }
}

/// the rows of this thread's settings by the trades they came from (2026-12-25, the manual grid): the same trades = the same row, so it is
/// worked out once. The trades are compared one by one, the hash only finds them. Two ages, as Kept
#[derive(Default)]
struct Rows {
    new: HashMap<u64, (Vec<i32>, Vec<f64>, Vec<f64>), std::hash::BuildHasherDefault<Quick>>,
    old: HashMap<u64, (Vec<i32>, Vec<f64>, Vec<f64>), std::hash::BuildHasherDefault<Quick>>,
    bytes: usize,
}

const ROWS_BYTES: usize = 4_000_000; // of one age, a thread

impl Rows {
    fn key(di: &[i32], pnl: &[f64]) -> u64 {
        let mut h = di.len() as u64 ^ 0x51ed_270b_27a3_9c11;
        for (&d, &p) in di.iter().zip(pnl) {
            h = (h ^ p.to_bits()).wrapping_mul(0x9E37_79B9_7F4A_7C15).rotate_left(29) ^ d as u64;
        }
        mix(h, 0)
    }
    fn get(&mut self, k: u64, di: &[i32], pnl: &[f64], row: &mut [f64]) -> bool {
        let same = |e: &(Vec<i32>, Vec<f64>, Vec<f64>)| {
            e.0 == di && e.1.len() == pnl.len() && e.1.iter().zip(pnl).all(|(a, b)| a.to_bits() == b.to_bits())
        };
        if let Some(e) = self.new.get(&k) {
            if same(e) {
                row[..e.2.len()].copy_from_slice(&e.2);
                return true;
            }
            return false;
        }
        match self.old.remove(&k) {
            Some(e) if same(&e) => {
                row[..e.2.len()].copy_from_slice(&e.2);
                self.add(k, e);
                true
            }
            _ => false,
        }
    }
    fn add(&mut self, k: u64, e: (Vec<i32>, Vec<f64>, Vec<f64>)) {
        self.bytes += e.0.len() * 12 + e.2.len() * 8 + 128;
        self.new.insert(k, e);
        if self.bytes > ROWS_BYTES {
            self.old = std::mem::take(&mut self.new);
            self.bytes = 0;
        }
    }
}

pub(crate) struct Worker<'a> {
    sw: &'a Sweep,
    pub(crate) c: Vec<usize>,
    lf: Vec<f64>,
    lp: Vec<u64>,
    nat: Native,
    cache: Kept,
    nw: usize,
    cds: Vec<Vec<f64>>,
    ptrs: Vec<Vec<u64>>,
    head: Vec<f64>,
    pub(crate) di: Vec<i32>,
    pub(crate) pnl: Vec<f64>,
    pub(crate) row: Vec<f64>,
    pub(crate) full: bool, // the whole row (lc_sw_one / lc_sw_trades), not the store's numbers only
    // round 66: the candidate whose Entry / Exit the dynamic conditions read (null: the plain sweep), their bitsets (slot × 2 + nc)
    pub(crate) geno: *const crate::gm::Genome,
    pub(crate) forms: *const crate::gmform::FormTab, // round 67: the search's formulas (a term of kind 2 reads one's bytes)
    dynbuf: Vec<Box<[u64]>>,
    // "same output → skip" (round 57)
    w: i64,   // this setting's work position (−1: not in a run)
    gen: u64, // the bitset cache's age (a bitset is there for its own age and the next: Kept)
    rec: Vec<(u32, u32)>,
    ring_w: Vec<i64>,
    ring_x: Vec<u32>,
    ring_id: Vec<u64>,
    ring_gen: Vec<u64>,
    ring_p: Vec<u64>,
    nsrc: usize,
    execs: Vec<Exec>,
    next_x: usize,
    next_id: u64,
    kstride: Vec<i64>,
    condk: Vec<bool>,
    skipped: i64,
    // round 66 "same output → skip" for the genetic mutation: what the kernel reads, fingerprinted (gm.rs OutMemo)
    pub(crate) omemo: *const crate::gm::OutMemo,
    pub(crate) okey: u128,
    pub(crate) ohit: bool,
    pub(crate) orow: Vec<f64>,
    kk: Option<Vec<usize>>,
    // 2026-12-25: the terms' bitsets of the search (gm.rs), each dynamic condition's lazy join (slot × 2 + nc; a fixed place in memory: the
    // kernel holds its address), the knobs a trade depends on, are all the cases' trades remembered
    // 2026-12-25 (gmsearch.rs Search::race): stop a quant once its fall is this deep on the days before this one — its score can no longer matter
    pub(crate) race: Option<(f64, i32)>,
    pub(crate) raced: bool,
    pub(crate) tcap: Option<(usize, i32)>, // (the mutation: at most so many trades on days before this one — past it the quant is not kept)
    pub(crate) store: *const Store,
    held: Vec<std::sync::Arc<TBits>>, // (Mix) the added rows' bits this candidate's Exit reads
    lazies: Box<[Lazy]>,
    glz: Box<[Lazy]>,           // the grid's conditions joined where they are read (condition × 2 + a minute earlier; a fixed place in memory)
    gkey: Vec<Option<Vec<u32>>>, // … and the setting's numbers each was joined for
    rows: Rows,
    exp: HashMap<(usize, usize), (usize, Vec<f64>)>, // (indicator, output) → the variant's values by the minute
    tk: Vec<usize>,
    offs: Vec<Vec<usize>>, // per case: the knobs' places in its descriptor
    boxed: Vec<bool>, // … are its trades kept with the ranges those numbers may move in (kern.rs Case.boxed)
    boxes: crate::bits::Boxes,
    solo: Vec<u32>, // per case: the entry legs known by how they close by themselves (kern.rs Case.solo)
    asked: Vec<u32>, // per case: the adjustments whose condition the settings change (kern.rs Case.asked)
    easy: Option<bool>,
    pub(crate) okeyed: bool, // okey is this candidate's fingerprint (its row goes into the "same output" memo)
    pub(crate) nd_cut: i64, // > 0: the day loop stops there (the genetic mutation's search reads only the ranked days — gmsearch.rs)
}

// a worker moves to one search thread and stays there (gm.rs keeps each thread's worker — its bitsets — for the whole search)
unsafe impl<'a> Send for Worker<'a> {}

impl<'a> Worker<'a> {
    pub(crate) fn new(sw: &'a Sweep) -> Worker<'a> {
        let nat = Native {
            mk: sw.mk,
            pos: sw.pos,
            legs: sw.legs.iter().map(|l| parse_leg(&l.spec, l.ind_e, l.ind_k)).collect(),
            case_legs: sw.case_legs.clone(),
            adj_legs: sw.adj_legs.clone(),
            row_leg: Vec::new(),
            row_con: Vec::new(),
            no_opt: false,
            fail: false,
            memo: Some(HashMap::new()),
            picks: if sw.picks_mb > 0 { sw.picks.get_or_init(|| Picks::new(sw.m, sw.picks_mb as i64 * 1_000_000)) } else { std::ptr::null() },
            tabs: HashMap::new(),
        };
        let ck = sw.cond_knobs();
        Worker {
            sw,
            c: vec![0; sw.vals.len()],
            lf: vec![0.0; CAP * LF],
            lp: vec![0; CAP],
            nat,
            cache: Kept::default(),
            nw: (sw.m + 63) / 64,
            cds: sw.cases.iter().map(|c| c.cd.clone()).collect(),
            ptrs: sw.cases.iter().map(|c| vec![0u64; c.src.len()]).collect(),
            head: sw.head.clone(),
            di: Vec::with_capacity(4096),
            pnl: Vec::with_capacity(4096),
            row: vec![0.0; sw.width],
            full: false,
            w: -1,
            gen: 0,
            rec: Vec::new(),
            ring_w: Vec::new(),
            ring_x: Vec::new(),
            ring_id: Vec::new(),
            ring_gen: Vec::new(),
            ring_p: Vec::new(),
            nsrc: sw.cases.iter().map(|c| c.src.len()).sum(),
            execs: Vec::new(),
            next_x: 0,
            next_id: 1,
            kstride: Vec::new(),
            condk: Vec::new(),
            skipped: 0,
            omemo: std::ptr::null(),
            okey: 0,
            ohit: false,
            orow: Vec::new(),
            kk: None,
            nd_cut: 0,
            race: None,
            raced: false,
            tcap: None,
            store: std::ptr::null(),
            held: Vec::new(),
            lazies: (0..2 * sw.ndyn).map(|_| Lazy::default()).collect(),
            glz: (0..2 * sw.conds.len()).map(|_| Lazy::default()).collect(),
            gkey: vec![None; 2 * sw.conds.len()],
            rows: Rows::default(),
            exp: HashMap::new(),
            tk: (0..sw.vals.len()).filter(|&q| !ck[q]).collect(), // (+ what the adjustments' conditions read, at the first setting)
            asked: vec![0; sw.cases.len()],
            offs: sw.cases.iter().map(|c| c.patch.iter().map(|&(off, _)| off).collect()).collect(),
            boxed: vec![false; sw.cases.len()],
            boxes: Default::default(),
            solo: vec![0; sw.cases.len()],
            easy: None,
            okeyed: false,
            geno: std::ptr::null(),
            forms: std::ptr::null(),
            dynbuf: (0..2 * sw.ndyn).map(|_| vec![0u64; (sw.m + 63) / 64].into_boxed_slice()).collect(),
        }
    }

    /// a gene's minutes above / below one of its levels (kind 3 in the cache): from its byte a minute — "above level k" = more than k levels
    /// lie below the value; "below level k" = at most k levels lie at or below it; NaN neither (numpy's float64 comparisons, exactly)
    fn gene_bits(&mut self, g: u32, op: u8, lv: u8) -> *const u64 {
        let b = self.sw.genes[g as usize];
        self.byte_bits(vec![3u32, g, op as u32, lv as u32], b, op, lv)
    }

    /// a formula's minutes above / below one of its levels (kind 4 in the cache; round 67, gmform.rs) — its bytes are held while the
    /// search runs a quant that reads it (FormTab::ensure)
    fn form_bits(&mut self, f: u32, op: u8, lv: u8) -> *const u64 {
        let ft = unsafe { &*self.forms };
        let b = ft.f[f as usize].bytes.as_ref().expect("a formula's bytes are held while it is read").as_ptr();
        self.byte_bits(vec![4u32, f, op as u32, lv as u32], b, op, lv)
    }

    fn byte_bits(&mut self, key: Vec<u32>, b: *const u8, op: u8, lv: u8) -> *const u64 {
        if let Some(p) = self.cache.get(&key) {
            return p;
        }
        let w = byte_words(unsafe { slice::from_raw_parts(b, self.sw.m) }, op, lv, self.nw);
        self.cache.put(key, w)
    }

    /// (2026-12-25) a dynamic condition joined where the kernel reads it: its terms' bitsets from the search's store (worked out once for all
    /// threads), the kernel gets the Lazy's address (bits.rs tag)
    fn lazy_bits(&mut self, slot: usize, noclk: bool) -> u64 {
        let g = unsafe { &*self.geno };
        let st = unsafe { &*self.store };
        let q = 2 * slot + noclk as usize;
        let (ts, joins): (Vec<std::sync::Arc<TBits>>, &[u8]) = match &g.conds[slot] {
            None => (Vec::new(), &[]),
            Some(c) => (
                c.terms
                    .iter()
                    .map(|t| match t.kind {
                        0 => {
                            let id = t.id as usize;
                            let nc = noclk && self.sw.terms[id].clock;
                            let key = self.key(0, id, nc, &self.sw.terms[id].deps);
                            st.get(key, || self.term_words(id, nc, noclk))
                        }
                        k => {
                            let b = if k == 1 {
                                self.sw.genes[t.id as usize]
                            } else {
                                let ft = unsafe { &*self.forms };
                                ft.f[t.id as usize].bytes.as_ref().expect("a formula's bytes are held while it is read").as_ptr()
                            };
                            let (m, nw) = (self.sw.m, self.nw);
                            st.get(vec![2 + k as u32, t.id, t.op as u32, t.lv as u32], || byte_words(unsafe { slice::from_raw_parts(b, m) }, t.op, t.lv, nw))
                        }
                    })
                    .collect(),
                &c.joins,
            ),
        };
        let nw = self.nw;
        self.lazies[q].set(ts, joins, nw);
        tag(&self.lazies[q])
    }

    /// (Mix) does this candidate's Exit read a leg?
    fn mixed(&self, ci: usize) -> bool {
        match (&self.sw.cases[ci].mix, self.geno.is_null()) {
            (Some(mx), false) => match unsafe { &(&*self.geno).conds[mx.slot] } {
                Some(c) => c.terms.iter().any(|t| t.kind == 0 && mx.of.get(&t.id).map_or(false, |r| r.leg)),
                None => false,
            },
            _ => false,
        }
    }

    /// (Mix) the candidate's Exit in this case: none · a bitset · its rows minute by minute
    fn mix_exit(&mut self, ci: usize, case: &mut Case, mixed: bool) -> Result<(), i32> {
        let sw = self.sw;
        let mx = match &sw.cases[ci].mix {
            Some(m) if !self.geno.is_null() => m,
            _ => return Ok(()),
        };
        let g = unsafe { &*self.geno };
        let c = match &g.conds[mx.slot] {
            None => {
                case.exit_none();
                return Ok(());
            }
            Some(c) => c,
        };
        if !mixed {
            case.exit_bits(mx.at);
            return Ok(());
        }
        let n0 = sw.cases[ci].src.len();
        self.ptrs[ci].truncate(n0);
        let mut rows = Vec::with_capacity(c.terms.len());
        let mut clock = false;
        for t in &c.terms {
            if t.kind == 0 {
                let r = mx.of.get(&t.id).ok_or(-3)?;
                clock |= r.clock;
                rows.push(crate::kern::ExRow::Own(r.j, r.op));
                continue;
            }
            let p = if self.store.is_null() {
                if t.kind == 1 { self.gene_bits(t.id, t.op, t.lv) } else { self.form_bits(t.id, t.op, t.lv) }
            } else {
                let b = if t.kind == 1 {
                    sw.genes[t.id as usize]
                } else {
                    let ft = unsafe { &*self.forms };
                    ft.f[t.id as usize].bytes.as_ref().expect("a formula's bytes are held while it is read").as_ptr()
                };
                let (m, nw) = (sw.m, self.nw);
                let st = unsafe { &*self.store };
                let a = st.get(vec![2 + t.kind as u32, t.id, t.op as u32, t.lv as u32], || byte_words(unsafe { slice::from_raw_parts(b, m) }, t.op, t.lv, nw));
                let p = a.w.as_ptr();
                self.held.push(a);
                p
            };
            rows.push(crate::kern::ExRow::Bits(self.ptrs[ci].len()));
            self.ptrs[ci].push(p as u64);
        }
        case.exit_rows(&rows, &c.joins, clock)
    }

    /// (Mix) the candidate's leg-reading Exits as one number: its rows and joins (their numbers are knobs, known apart)
    fn mix_print(&self, mut h: u64) -> u64 {
        for ci in 0..self.sw.cases.len() {
            if let (Some(mx), true) = (&self.sw.cases[ci].mix, self.mixed(ci)) {
                h = mix(h, 0x4d49_5800 + ci as u64);
                if let Some(c) = unsafe { &(&*self.geno).conds[mx.slot] } {
                    for (k, t) in c.terms.iter().enumerate() {
                        let j = if k == 0 { 0 } else { 1 + c.joins[k - 1] as u64 };
                        h = mix(h, (t.kind as u64) << 60 | j << 56 | (t.op as u64) << 48 | (t.lv as u64) << 40 | t.id as u64);
                    }
                }
            }
        }
        h
    }

    /// a dynamic condition (a case's Entry / Exit) of the candidate: its terms combined left to right; none = never true
    fn dyn_bits(&mut self, slot: usize, noclk: bool) -> *const u64 {
        let g = unsafe { &*self.geno };
        let ptrs: Vec<*const u64> = match &g.conds[slot] {
            None => Vec::new(),
            Some(c) => c
                .terms
                .iter()
                .map(|t| match t.kind {
                    0 => self.bits(0, t.id as usize, noclk),
                    1 => self.gene_bits(t.id, t.op, t.lv),
                    _ => self.form_bits(t.id, t.op, t.lv),
                })
                .collect(),
        };
        let nw = self.nw;
        let buf = &mut self.dynbuf[2 * slot + noclk as usize];
        if ptrs.is_empty() {
            buf.iter_mut().for_each(|x| *x = 0);
        } else {
            let ts: Vec<&[u64]> = ptrs.iter().map(|&p| unsafe { slice::from_raw_parts(p, nw) }).collect();
            let joins = &g.conds[slot].as_ref().unwrap().joins;
            combine(&ts, joins, buf);
        }
        buf.as_ptr()
    }

    /// the fingerprint (128 bits, two multiply-rotate lanes) of everything the kernel reads for this candidate: the content of its own
    /// Entry / Exit bitsets (the dynamic conditions), the other conditions by their id with every knob (their bits follow from those),
    /// the fixed arrays' and the variants' pointers, the knobs the descriptors / head / legs are patched from, and the day loop's end.
    /// Two candidates with one fingerprint run the same way (the kernel is a function of these); the search re-runs its hall without
    /// it at the end and checks the fitness (gmsearch.rs full_rows)
    unsafe fn out_key(&mut self) -> u128 {
        const K1: u64 = 0x9E37_79B9_7F4A_7C15;
        const K2: u64 = 0xC2B2_AE3D_27D4_EB4F;
        let sw = self.sw;
        if self.kk.is_none() {
            let ck = sw.cond_knobs();
            let fixed_cond = sw.cases.iter().any(|c| c.src.iter().any(|s| matches!(*s, PSrc::Cond(cid, _) if sw.dynmap.get(cid).map_or(true, |&d| d < 0))));
            self.kk = Some((0..sw.vals.len()).filter(|&q| fixed_cond || !ck[q]).collect());
        }
        let (mut x, mut y) = (0x51ed_270b_27a3_9c11u64, 0xa076_1d64_78bd_642fu64);
        let mix = |v: u64, x: &mut u64, y: &mut u64| {
            *x = (*x ^ v).wrapping_mul(K1).rotate_left(29);
            *y = (y.wrapping_add(v ^ K2)).wrapping_mul(K2).rotate_left(31);
        };
        for ci in 0..sw.cases.len() {
            for (j, src) in sw.cases[ci].src.iter().enumerate() {
                match *src {
                    PSrc::Cond(cid, nc) if sw.dynmap.get(cid).map_or(false, |&d| d >= 0) => {
                        mix(0xD1 ^ ((j as u64) << 8), &mut x, &mut y);
                        let p = self.ptrs[ci][j];
                        if p == 0 {
                            continue; // (Mix: read minute by minute — its rows are added below)
                        }
                        if p & 1 != 0 {
                            (*((p & !1) as *const Lazy)).each(|wi, w| {
                                mix(wi as u64, &mut x, &mut y);
                                mix(w, &mut x, &mut y);
                            });
                        } else {
                            for &w in slice::from_raw_parts(p as *const u64, self.nw) {
                                mix(w, &mut x, &mut y);
                            }
                        }
                        let _ = nc;
                    }
                    PSrc::Cond(cid, nc) => {
                        mix(0xC0 ^ ((cid as u64) << 8) ^ ((nc as u64) << 40), &mut x, &mut y);
                    }
                    _ => mix(self.ptrs[ci][j], &mut x, &mut y),
                }
            }
        }
        for &q in self.kk.as_ref().unwrap() {
            mix(0xA0 ^ ((q as u64) << 8) ^ ((self.c[q] as u64) << 32), &mut x, &mut y);
        }
        if !self.geno.is_null() {
            // (round 70) the terms it switches off change its descriptors: part of what the kernel reads
            for &r in &(*self.geno).rm {
                mix(0xB0 ^ ((r as u64) << 8), &mut x, &mut y);
            }
        }
        if sw.cases.iter().any(|c| c.mix.is_some()) {
            mix(self.mix_print(0x6d69_7870), &mut x, &mut y);
            for (q, &c) in self.c.iter().enumerate() {
                mix(0xA7 ^ ((q as u64) << 8) ^ ((c as u64) << 32), &mut x, &mut y);
            }
        }
        mix(self.nd_cut as u64 ^ 0xE0E0_0000_0000_0000, &mut x, &mut y);
        // a final avalanche per lane
        let fin = |mut h: u64| {
            h ^= h >> 33;
            h = h.wrapping_mul(0xff51_afd7_ed55_8ccd);
            h ^= h >> 33;
            h = h.wrapping_mul(0xc4ce_b9fe_1a85_ec53);
            h ^ (h >> 33)
        };
        ((fin(x) as u128) << 64) | fin(y) as u128
    }

    fn enable_ring(&mut self, kstride: Vec<i64>, condk: Vec<bool>) {
        if !condk.iter().any(|&c| c) {
            return; // no knob changes conditions only: nothing to skip
        }
        self.ring_w = vec![-1; RING];
        self.ring_x = vec![0; RING];
        self.ring_id = vec![0; RING];
        self.ring_gen = vec![0; RING];
        self.ring_p = vec![0; RING * self.nsrc];
        self.execs = (0..NE).map(|_| Exec { id: 0, ranges: Vec::new(), row: Vec::new() }).collect();
        self.kstride = kstride;
        self.condk = condk;
    }

    #[inline]
    fn ring_on(&self) -> bool {
        self.w >= 0 && !self.ring_w.is_empty() && self.sw.rmtab.is_empty()
    }

    /// a setting one step lower in a conditions-only knob, worked out by this thread, whose run read exactly the bits this setting's
    /// conditions hold → that run (its row is this setting's row: the kernel is a function of what it reads)
    unsafe fn try_skip(&self, cases: &[Case]) -> Option<usize> {
        let sw = self.sw;
        for k in 0..sw.vals.len() {
            if !self.condk[k] || self.c[k] == 0 {
                continue;
            }
            let wpos = self.w - self.kstride[k];
            if wpos < 0 {
                continue;
            }
            let slot = wpos as usize % RING;
            if self.ring_w[slot] != wpos || self.ring_gen[slot] + 1 < self.gen {
                continue;
            }
            let x = self.ring_x[slot] as usize;
            if self.execs[x].id != self.ring_id[slot] {
                continue;
            }
            let mut ok = true;
            let mut q = 0usize;
            'cases: for (ci, ct) in sw.cases.iter().enumerate() {
                for (j, src) in ct.src.iter().enumerate() {
                    let (a, b) = (self.ring_p[slot * self.nsrc + q], self.ptrs[ci][j]);
                    q += 1;
                    if a == b {
                        continue;
                    }
                    let same = match src {
                        PSrc::Cond(..) => {
                            if cases[ci].reads_all_day(j) {
                                slice::from_raw_parts(a as *const u64, self.nw) == slice::from_raw_parts(b as *const u64, self.nw)
                            } else {
                                eq_on(a, b, &self.execs[x].ranges)
                            }
                        }
                        _ => false,
                    };
                    if !same {
                        ok = false;
                        break 'cases;
                    }
                }
            }
            if ok {
                return Some(x);
            }
        }
        None
    }

    fn remember(&mut self, x: usize) {
        let slot = self.w as usize % RING;
        self.ring_w[slot] = self.w;
        self.ring_x[slot] = x as u32;
        self.ring_id[slot] = self.execs[x].id;
        self.ring_gen[slot] = self.gen;
        let mut q = slot * self.nsrc;
        for p in &self.ptrs {
            for &a in p {
                self.ring_p[q] = a;
                q += 1;
            }
        }
    }

    fn store_exec(&mut self) -> usize {
        let x = self.next_x;
        self.next_x = (x + 1) % NE;
        let wd = self.sw.width;
        let e = &mut self.execs[x];
        e.id = self.next_id;
        self.next_id += 1;
        std::mem::swap(&mut e.ranges, &mut self.rec);
        self.rec.clear();
        e.row.clear();
        e.row.extend_from_slice(&self.row[..wd]);
        x
    }

    fn key(&self, kind: u32, id: usize, noclk: bool, deps: &[Dep]) -> Vec<u32> {
        let mut k = Vec::with_capacity(3 + deps.len());
        k.push(kind);
        k.push(id as u32);
        k.push(noclk as u32);
        for d in deps {
            k.push(match *d {
                Dep::Slot(s) => index_of(&self.sw.slots[s].knobs, &self.c, &self.sw.vals) as u32,
                Dep::Knob(q) => self.c[q] as u32,
            });
        }
        k
    }

    /// an indicator variant's output by the minute: its array, or (a value a candle) read into minutes — at a minute the value of the last candle
    /// closed by it, a day's first minutes the day before's last (indicators.to_minutes). The latest variant is kept: the settings of one
    /// variant come one after another
    fn slot_arr(&mut self, s: usize, o: usize) -> *const f64 {
        let sw = self.sw;
        let sl = &sw.slots[s];
        let v = index_of(&sl.knobs, &self.c, &sw.vals);
        let p = sl.ptrs[v * sl.nout + o];
        let tf = sl.tf.get(v).copied().unwrap_or(0) as usize;
        if tf <= 1 {
            return p;
        }
        let e = self.exp.entry((s, o)).or_insert_with(|| (0, vec![f64::NAN; sw.m]));
        if e.0 != v + 1 {
            e.0 = v + 1;
            let n = sw.nm;
            let (days, nb) = (sw.m / n, (n + tf - 1) / tf);
            let b = unsafe { slice::from_raw_parts(p, days * nb) };
            for d in 0..days {
                let out = &mut e.1[d * n..(d + 1) * n];
                let first = tf.min(n) - 1;
                out[..first].fill(if d > 0 { b[d * nb - 1] } else { f64::NAN });
                for k in 0..nb {
                    let a = ((k + 1) * tf).min(n) - 1;
                    let z = if k + 1 < nb { ((k + 2) * tf).min(n) - 1 } else { n };
                    out[a..z].fill(b[d * nb + k]);
                }
            }
        }
        e.1.as_ptr()
    }

    /// (2026-12-26) a term that reads only indicators held one value a candle of ONE interval, and numbers: answered once a candle, each answer
    /// then written over the minutes that candle is the last closed one — the same bits as read by the minute (slot_arr), a third to a
    /// sixtieth of the work. "Crosses" is true at a candle's first such minute only: at the next ones the minute before holds the same values
    fn term_bars(&mut self, t: &PTerm) -> Option<Box<[u64]>> {
        let sw = self.sw;
        let mut tf = 0usize;
        for n in t.left.iter().chain(&t.right) {
            match *n {
                PNode::Slot(s, _) => {
                    let sl = &sw.slots[s];
                    let x = sl.tf.get(index_of(&sl.knobs, &self.c, &sw.vals)).copied().unwrap_or(0) as usize;
                    if x <= 1 || (tf != 0 && tf != x) {
                        return None;
                    }
                    tf = x;
                }
                PNode::Num(_) | PNode::Knob(_) | PNode::Math(_) => {}
                _ => return None,
            }
        }
        if tf == 0 || sw.nm == 0 {
            return None;
        }
        let conv = |p: &[PNode]| -> Vec<CNode> {
            p.iter()
                .map(|n| match *n {
                    PNode::Num(x) => CNode::Num(x),
                    PNode::Knob(q) => CNode::Num(sw.vals[q][self.c[q]]),
                    PNode::Slot(s, o) => {
                        let sl = &sw.slots[s];
                        CNode::Arr(sl.ptrs[index_of(&sl.knobs, &self.c, &sw.vals) * sl.nout + o])
                    }
                    PNode::Math(op) => CNode::Math(op),
                    _ => unreachable!(),
                })
                .collect()
        };
        let ct = CTerm { op: t.op, left: conv(&t.left), right: conv(&t.right) };
        let (n, days) = (sw.nm, sw.m / sw.nm);
        let nb = (n + tf - 1) / tf;
        let m = days * nb;
        let mut b = vec![0u64; (m + 63) / 64];
        eval_term(&ct, m, nb, false, &mut b);
        let mut w = self.cache.room(self.nw);
        w.iter_mut().for_each(|x| *x = 0);
        let start = |j: usize| if j >= m { sw.m } else { j / nb * n + ((j % nb + 1) * tf).min(n) - 1 };
        let cross = t.op >= 7;
        for (wi, &x0) in b.iter().enumerate() {
            let mut x = x0;
            while x != 0 {
                let j = wi * 64 + x.trailing_zeros() as usize;
                if cross {
                    let i = start(j);
                    w[i >> 6] |= 1u64 << (i & 63);
                    x &= x - 1;
                    continue;
                }
                // the candles in a row (inside this word) that answer yes: one stretch of minutes
                let run = (!(x >> (j - wi * 64))).trailing_zeros() as usize;
                let run = run.min(64 - (j - wi * 64));
                let (a, z) = (start(j), start(j + run));
                let (wa, wz) = (a >> 6, (z - 1) >> 6);
                let (lo, hi) = (!0u64 << (a & 63), !0u64 >> (63 - ((z - 1) & 63)));
                if wa == wz {
                    w[wa] |= lo & hi;
                } else {
                    w[wa] |= lo;
                    w[wa + 1..wz].iter_mut().for_each(|y| *y = !0);
                    w[wz] |= hi;
                }
                let e = j - wi * 64 + run;
                x = if e >= 64 { 0 } else { x & (!0u64 << e) };
            }
        }
        Some(w)
    }

    /// a term's minutes for this setting, worked out now
    fn term_words(&mut self, id: usize, nc: bool, noclk: bool) -> Box<[u64]> {
        let sw = self.sw;
        let t = &sw.terms[id];
        if let Some(w) = self.term_bars(t) {
            return w;
        }
        let conv = |me: &mut Worker, p: &[PNode]| -> Vec<CNode> {
            p.iter()
                .map(|n| match *n {
                    PNode::Num(x) => CNode::Num(x),
                    PNode::Knob(q) => CNode::Num(sw.vals[q][me.c[q]]),
                    PNode::Arr(a) => CNode::Arr(a),
                    PNode::Slot(s, o) => CNode::Arr(me.slot_arr(s, o)),
                    PNode::Clock => CNode::Clock,
                    PNode::Math(op) => CNode::Math(op),
                    PNode::Sig(cid) => CNode::Sig(me.bits(1, cid, noclk)),
                })
                .collect()
        };
        let left = conv(self, &t.left);
        let right = conv(self, &t.right);
        let mut w = self.cache.room(self.nw);
        eval_term(&CTerm { op: t.op, left, right }, sw.m, sw.nm, nc, &mut w);
        w
    }

    /// a condition's (kind 1) or a term's (kind 0) bitset for this setting — from the cache, or worked out now
    fn bits(&mut self, kind: u32, id: usize, noclk: bool) -> *const u64 {
        let sw = self.sw;
        if kind == 1 && !self.geno.is_null() {
            if let Some(&d) = sw.dynmap.get(id) {
                if d >= 0 {
                    return self.dyn_bits(d as usize, noclk);
                }
            }
        }
        if kind == 0 {
            // "a Signal is true": the Signal's own bits
            if let (5, [PNode::Sig(cid)]) = (sw.terms[id].op, &sw.terms[id].left[..]) {
                return self.bits(1, *cid, noclk);
            }
        } else if sw.conds[id].terms.len() == 1 {
            return self.bits(0, sw.conds[id].terms[0], noclk);
        }
        let (deps, clock) = if kind == 0 { (&sw.terms[id].deps, sw.terms[id].clock) } else { (&sw.conds[id].deps, sw.conds[id].clock) };
        let nc = noclk && clock; // a term without the clock reads the same either way
        let key = self.key(kind, id, nc, deps);
        if let Some(p) = self.cache.get(&key) {
            return p;
        }
        let w = if kind == 0 {
            self.term_words(id, nc, noclk)
        } else {
            let cd = &sw.conds[id];
            let fixed = |t: usize| sw.terms[t].deps.is_empty();
            // the terms no setting changes are joined once: all joined by AND any of them (the order changes nothing), else those before the
            // first that changes (read left to right)
            let and = cd.joins.iter().all(|&j| j == 0);
            let n0 = cd.terms.iter().take_while(|&&t| fixed(t)).count();
            let nf = if and { cd.terms.iter().filter(|&&t| fixed(t)).count() } else { n0 };
            if nf >= 2 && nf < cd.terms.len() {
                let fk = vec![5u32, id as u32, nc as u32];
                let f = match self.cache.get(&fk) {
                    Some(p) => p,
                    None => {
                        let js = if and { vec![0u8; nf - 1] } else { cd.joins[..nf - 1].to_vec() };
                        let ts: Vec<usize> = cd.terms.iter().copied().filter(|&t| fixed(t)).take(nf).collect();
                        let w = self.join(&ts, &js, noclk, None);
                        self.cache.put(fk, w)
                    }
                };
                let rest: Vec<usize> = if and { cd.terms.iter().copied().filter(|&t| !fixed(t)).collect() } else { cd.terms[nf..].to_vec() };
                let js = if and { vec![0u8; rest.len()] } else { cd.joins[nf - 1..].to_vec() };
                self.join(&rest, &js, noclk, Some(f))
            } else {
                self.join(&cd.terms, &cd.joins, noclk, None)
            }
        };
        self.cache.put(key, w)
    }

    /// (2026-12-25, the manual grid) a condition of this setting joined where the kernel reads it (bits.rs Lazy): only the minutes of the trades
    /// and the days' entries are looked at, not all of them for every setting. Its terms come from the store the threads share
    fn grid_lazy(&mut self, cid: usize, noclk: bool) -> u64 {
        let sw = self.sw;
        let cd = &sw.conds[cid];
        let sig = |t: usize| match (sw.terms[t].op, &sw.terms[t].left[..]) {
            (5, [PNode::Sig(c)]) => Some(*c),
            _ => None,
        };
        if let [t] = cd.terms[..] {
            if let Some(c) = sig(t) {
                return self.grid_lazy(c, noclk);
            }
        }
        let nc = noclk && cd.clock;
        let q = 2 * cid + nc as usize;
        let now = self.key(1, cid, nc, &cd.deps);
        if self.gkey[q].as_ref() == Some(&now) {
            return tag(&self.glz[q]);
        }
        let st = sw.gstore.get_or_init(|| Store::new(sw.cache_bytes as i64));
        let fixed = |t: usize| sw.terms[t].deps.is_empty();
        let and = cd.joins.iter().all(|&j| j == 0);
        let n0 = cd.terms.iter().take_while(|&&t| fixed(t)).count();
        let nf = if and { cd.terms.iter().filter(|&&t| fixed(t)).count() } else { n0 };
        let mut its: Vec<Item> = Vec::with_capacity(cd.terms.len());
        let (rest, joins): (Vec<usize>, Vec<u8>) = if nf >= 2 {
            let ts: Vec<usize> = cd.terms.iter().copied().filter(|&t| fixed(t)).take(nf).collect();
            let js = if and { vec![0u8; nf - 1] } else { cd.joins[..nf - 1].to_vec() };
            its.push(Item::B(st.get(vec![5, cid as u32, nc as u32], || self.join(&ts, &js, noclk, None))));
            if and {
                (cd.terms.iter().copied().filter(|&t| !fixed(t)).collect(), vec![0u8; cd.terms.len() - nf])
            } else {
                (cd.terms[nf..].to_vec(), cd.joins[nf - 1..].to_vec())
            }
        } else {
            (cd.terms.clone(), cd.joins.clone())
        };
        for t in rest {
            its.push(match sig(t) {
                Some(c) => Item::L(self.grid_lazy(c, noclk)),
                None => {
                    let tnc = noclk && sw.terms[t].clock;
                    let k = self.key(0, t, tnc, &sw.terms[t].deps);
                    Item::B(st.get(k, || self.term_words(t, tnc, noclk)))
                }
            });
        }
        let nw = self.nw;
        self.glz[q].set_items(its, &joins, nw);
        self.gkey[q] = Some(now);
        tag(&self.glz[q])
    }

    /// what never changes between the settings: are all the cases' trades remembered, which adjustments are asked, what a trade depends on
    fn look(&mut self) -> Result<(), i32> {
        let sw = self.sw;
        let mut cases = Vec::with_capacity(sw.cases.len());
        for (ci, ct) in sw.cases.iter().enumerate() {
            let mut cd = self.cds[ci].clone();
            for &(off, q) in &ct.patch {
                cd[off] = sw.vals[q][self.c[q]];
            }
            cases.push(crate::kern::parse_case_nums(&cd, &self.offs[ci])?);
        }
        let mut more: Vec<usize> = Vec::new(); // what the adjustments' conditions read
        let mut ok = sw.paths_mb > 0 && sw.rmtab.is_empty() && crate::kern::remembers(&cases, &self.nat).iter().all(|&x| x);
        for (ci, c) in cases.iter_mut().enumerate() {
            // (2026-12-25, the manual grid) an adjustment whose condition the settings change: a trade keeps when it was asked, so every
            // setting shares the trades — before, each such setting ran all its trades again
            if sw.asks && self.geno.is_null() {
                for k in 0..c.adjs_n() {
                    let moves = |j: usize| matches!(sw.cases[ci].src[j], PSrc::Cond(cid, _) if !sw.conds[cid].deps.is_empty());
                    if c.askable(k) && c.adj_ptrs(k).into_iter().any(moves) {
                        c.asked |= 1 << k;
                    }
                }
                self.asked[ci] = c.asked;
            }
            for j in crate::kern::trade_ptrs(c) {
                if let PSrc::Cond(cid, _) = sw.cases[ci].src[j] {
                    if !self.geno.is_null() && sw.dynmap.get(cid).map_or(false, |&d| d >= 0) {
                        ok = false; // (the adjustment mutation: every candidate's adjustments are its own — nothing to remember)
                    }
                    for d in &sw.conds[cid].deps {
                        match *d {
                            Dep::Knob(q) => more.push(q),
                            Dep::Slot(s) => more.extend(&sw.slots[s].knobs),
                        }
                    }
                }
            }
        }
        // (2026-12-25, the manual grid: two legs each with its own stop loss × target ran every combination's trades again) an entry leg whose
        // stop / target / trail are knobs is known by how it closes by itself (kern.rs run_days): those knobs leave the trade's own key
        if sw.solo && sw.asks && self.geno.is_null() {
            let mut fine = vec![false; sw.legs.len()];
            for (ci, c) in cases.iter().enumerate() {
                if c.reads_stop() {
                    continue;
                }
                for (j, &l) in sw.case_legs[ci].iter().enumerate().take(32) {
                    let t = &sw.legs[l];
                    if !t.patch.is_empty() && t.spec[22] == 0.0 && t.patch.iter().all(|&(off, _)| matches!(off, 12 | 15 | 17 | 18 | 20 | 21)) {
                        self.solo[ci] |= 1 << j;
                        fine[l] = true;
                    }
                }
            }
            let mut used = vec![false; sw.vals.len()];
            let mut own = vec![false; sw.vals.len()];
            for &(_, q) in &sw.head_patch {
                used[q] = true;
            }
            // a number inside a condition read minute by minute (it reads a leg), or the trade's own target: kept as the range it may move in —
            // intraday, and where no adjustment is asked by its bitset (such a trade is a chain of answers: Paths)
            let day = sw.head_patch.is_empty() && parse_head(&sw.head)?.pos_days < 0;
            for (ci, c) in cases.iter().enumerate() {
                self.boxed[ci] = day && c.asked == 0 && c.seen.len() <= crate::bits::NB && c.seen.iter().any(|&x| x);
                for (&(_, q), &x) in sw.cases[ci].patch.iter().zip(&c.seen) {
                    if self.boxed[ci] && x { own[q] = true } else { used[q] = true }
                }
                for src in &sw.cases[ci].src {
                    if let PSrc::Slot(sl, _) = *src {
                        sw.slots[sl].knobs.iter().for_each(|&q| used[q] = true);
                    }
                }
            }
            for (l, t) in sw.legs.iter().enumerate() {
                for &(_, q) in &t.patch {
                    if fine[l] { own[q] = true } else { used[q] = true }
                }
            }
            self.tk.retain(|&q| !own[q] || used[q]);
        }
        self.tk.extend(more);
        self.tk.sort_unstable();
        self.tk.dedup();
        self.easy = Some(ok);
        Ok(())
    }

    /// terms joined left to right (after `first`, when given: joins then has one for each term)
    fn join(&mut self, terms: &[usize], joins: &[u8], noclk: bool, first: Option<*const u64>) -> Box<[u64]> {
        let mut ps: Vec<*const u64> = first.into_iter().collect();
        for &t in terms {
            ps.push(self.bits(0, t, noclk));
        }
        let nw = self.nw;
        let ts: Vec<&[u64]> = ps.iter().map(|&p| unsafe { slice::from_raw_parts(p, nw) }).collect();
        let mut w = self.cache.room(nw);
        combine(&ts, joins, &mut w);
        w
    }

    /// one setting (its knob value indices in self.c) → Ok(false) invalid · Ok(true) its row in self.row
    pub(crate) unsafe fn one(&mut self) -> Result<bool, i32> {
        let sw = self.sw;
        for g in &sw.groups {
            if g.table[index_of(&g.knobs, &self.c, &sw.vals)] == 0 {
                return Ok(false);
            }
        }
        if self.cache.new.len() * (self.nw * 8 + 64) > sw.cache_bytes / 2 {
            self.cache.turn();
            self.gen += 1;
        }
        let t0 = prof_now();
        // (2026-12-25) a quant whose trades are all remembered costs less to run than its whole conditions cost to fingerprint
        if self.easy.is_none() {
            self.look()?;
        }
        let easy = self.easy == Some(true);
        let glazy = easy && sw.lazy && sw.asks && self.geno.is_null();
        let mut cases: Vec<Case> = Vec::with_capacity(sw.cases.len());
        self.held.clear();
        for ci in 0..sw.cases.len() {
            let ct = &sw.cases[ci];
            let mixed = self.mixed(ci);
            for (j, src) in ct.src.iter().enumerate() {
                let a = match *src {
                    PSrc::Cond(..) if mixed && ct.mix.as_ref().map_or(false, |m| j == m.at || j == m.at + 1) => 0,
                    PSrc::Cond(cid, nc) => match sw.dynmap.get(cid) {
                        Some(&d) if d >= 0 && sw.lazy && !self.geno.is_null() && !self.store.is_null() => self.lazy_bits(d as usize, nc),
                        _ if glazy => self.grid_lazy(cid, nc),
                        _ => self.bits(1, cid, nc) as u64,
                    },
                    PSrc::Arr(p) => p as u64,
                    PSrc::Slot(s, o) => {
                        let sl = &sw.slots[s];
                        sl.ptrs[index_of(&sl.knobs, &self.c, &sw.vals) * sl.nout + o] as u64
                    }
                };
                self.ptrs[ci][j] = a;
            }
            let cd = &mut self.cds[ci];
            for &(off, q) in &ct.patch {
                cd[off] = sw.vals[q][self.c[q]];
            }
            if !sw.rmtab.is_empty() {
                // (round 70) every switchable term back to its own op, then the candidate's switched off
                for &(c, off, op, _) in &sw.rmtab {
                    if c == ci {
                        cd[off] = op;
                    }
                }
                if !self.geno.is_null() {
                    for &x in &(*self.geno).rm {
                        let (c, off, _, nt) = sw.rmtab[x as usize];
                        if c == ci {
                            cd[off] = nt;
                        }
                    }
                }
            }
            let mut c = if self.boxed[ci] { crate::kern::parse_case_nums(cd, &self.offs[ci])? } else { parse_case(cd)? };
            c.boxed = self.boxed[ci];
            c.asked = self.asked[ci];
            c.solo = self.solo[ci];
            self.mix_exit(ci, &mut c, mixed)?;
            cases.push(c);
        }
        prof_add(0, t0);
        if t0.is_some() {
            PROF[7].fetch_add(1, Ordering::Relaxed);
        }
        self.ohit = false;
        self.okeyed = false;
        if !self.omemo.is_null() && !(easy && sw.lazy) {
            let k = self.out_key();
            self.okey = k;
            self.okeyed = true;
            if (*self.omemo).get(k, &mut self.orow) {
                self.ohit = true;
                return Ok(true);
            }
        }
        let ring = self.ring_on() && !glazy; // (the same output is found by its trades then: Rows)
        if ring {
            if let Some(x) = self.try_skip(&cases) {
                let wd = sw.width;
                let (row, e) = (&mut self.row, &self.execs[x]);
                row[..wd].copy_from_slice(&e.row);
                self.remember(x);
                self.skipped += 1;
                return Ok(true);
            }
        }
        for &(off, q) in &sw.head_patch {
            self.head[off] = sw.vals[q][self.c[q]];
        }
        let mut hd = parse_head(&self.head)?;
        if self.nd_cut > 0 && self.nd_cut < hd.nd {
            hd.nd = self.nd_cut;
        }
        for (j, l) in sw.legs.iter().enumerate() {
            if !l.patch.is_empty() {
                let mut v = l.spec.clone();
                for &(off, q) in &l.patch {
                    v[off] = sw.vals[q][self.c[q]];
                }
                self.nat.legs[j] = parse_leg(&v, l.ind_e, l.ind_k);
                self.nat.legs[j].nh = l.patch.iter().fold(j as u64 + 1, |h, &(off, q)| mix(h, (off as u64) << 32 | self.c[q] as u64));
            }
        }
        self.nat.no_opt = false;
        self.nat.fail = false;
        let recp: *mut Vec<(u32, u32)> = if ring {
            self.rec.clear();
            &mut self.rec
        } else {
            std::ptr::null_mut()
        };
        let ptrs: Vec<&[u64]> = self.ptrs.iter().map(|v| &v[..]).collect();
        let pm = if easy {
            // the numbers a trade depends on: every knob but the conditions' own, and the day the loop stops at
            let mut h = mix(0x7261_6465_5061_7468, self.nd_cut as u64);
            for &q in &self.tk {
                h = mix(h, (q as u64) << 32 | self.c[q] as u64);
            }
            h = self.mix_print(h); // (an Exit that reads a leg is part of the trade itself)
            Some((sw.paths.get_or_init(|| Paths::new(sw.paths_mb as usize * 1_000_000)), h))
        } else {
            None
        };
        self.di.clear();
        self.pnl.clear();
        let (di, pnl, first) = (&mut self.di, &mut self.pnl, sw.mk_first);
        self.raced = false;
        let (race, raced) = (self.race, &mut self.raced);
        let (tcap, mut over) = (self.tcap, false);
        let ov = &mut over;
        let (mut r_day, mut r_sum, mut r_peak) = (i32::MIN, 0.0f64, 0.0f64); // the curve at each day's end (stats.rs numbers), day by day
        let mut emit = |day: i64, xday: i64, p: f64, ill: bool| -> Result<(), i32> {
            if !ill {
                let d = ((if xday >= 0 { xday } else { day }) - first) as i32; // Search.counted: the day it closed, from the first trading day
                if let Some((deep, days)) = race {
                    if d != r_day {
                        if r_day < days {
                            r_peak = r_peak.max(r_sum);
                            if r_peak - r_sum > deep {
                                *raced = true;
                                return Err(RACED);
                            }
                        }
                        r_day = d;
                    }
                    r_sum += p;
                }
                di.push(d);
                pnl.push(p);
                if let Some((most, days)) = tcap {
                    if di.len() > most && d < days {
                        *ov = true;
                        return Err(RACED);
                    }
                }
            }
            Ok(())
        };
        let t2 = prof_now();
        match run_days(&hd, &cases, &ptrs, self.lf.as_mut_ptr(), self.lp.as_mut_ptr(), CAP, None, &mut self.nat, true, recp, pm, &mut self.boxes, &mut emit) {
            Err(RACED) => {
                prof_add(2, t2);
                if over {
                    return Ok(false); // (too many trades: not kept)
                }
                return Ok(true); // (raced: no row)
            }
            x => x?,
        }
        prof_add(2, t2);
        let t3 = prof_now();
        let rk = if glazy && self.w >= 0 && !self.full {
            let k = Rows::key(&self.di, &self.pnl);
            if self.rows.get(k, &self.di, &self.pnl, &mut self.row) {
                self.skipped += 1;
                prof_add(3, t3);
                return Ok(true);
            }
            Some(k)
        } else {
            None
        };
        let need: &[u8] = if self.full { &[] } else { &sw.need };
        if crate::stats::row_need(&self.di, &self.pnl, &sw.spec, need, &mut self.row) != sw.width as i64 {
            return Err(-7);
        }
        if let Some(k) = rk {
            self.rows.add(k, (self.di.clone(), self.pnl.clone(), self.row[..sw.width].to_vec()));
        }
        prof_add(3, t3);
        if ring {
            let x = self.store_exec();
            self.remember(x);
        }
        Ok(true)
    }
}

const RACED: i32 = -77;

// ── building it (engine/sweep.py) ──
#[no_mangle]
pub unsafe extern "C" fn lc_sw_new(mk: *const Mkts, pos: i32, head: *const f64, nhead: usize, m: usize, mk_first: i64, spec: *const i64, nspec: usize,
                                   width: usize, cache_mb: f64) -> *mut Sweep {
    Box::into_raw(Box::new(Sweep {
        mk,
        pos: pos != 0,
        head: slice::from_raw_parts(head, nhead).to_vec(),
        head_patch: Vec::new(),
        vals: Vec::new(),
        order: Vec::new(),
        slots: Vec::new(),
        terms: Vec::new(),
        conds: Vec::new(),
        cases: Vec::new(),
        legs: Vec::new(),
        case_legs: Vec::new(),
        adj_legs: Vec::new(),
        groups: Vec::new(),
        m,
        mk_first,
        spec: slice::from_raw_parts(spec, nspec).to_vec(),
        width,
        cache_bytes: (cache_mb * 1e6) as usize,
        nm: 375,
        skip: false,
        keep: Vec::new(),
        need: Vec::new(),
        dynmap: Vec::new(),
        rmtab: Vec::new(),
        paths_mb: 200,
        picks_mb: 900,
        lazy: true,
        solo: true,
        asks: true,
        paths: std::sync::OnceLock::new(),
        picks: std::sync::OnceLock::new(),
        gstore: std::sync::OnceLock::new(),
        ndyn: 0,
        genes: Vec::new(),
    }))
}

#[no_mangle]
pub unsafe extern "C" fn lc_sw_free(h: *mut Sweep) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// a knob's values (in the grid's knob order)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_knob(h: *mut Sweep, v: *const f64, n: usize) -> i32 {
    let s = &mut *h;
    s.vals.push(slice::from_raw_parts(v, n).to_vec());
    (s.vals.len() - 1) as i32
}

/// the order the settings are worked out in (knob numbers, outermost first: the indicator variants' knobs first)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_order(h: *mut Sweep, o: *const i64, n: usize) {
    (*h).order = slice::from_raw_parts(o, n).iter().map(|&x| x as usize).collect();
}

/// an indicator with knobs: its knobs (mixed radix, first outermost), its outputs, the arrays (variant × outputs + output)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_slot(h: *mut Sweep, knobs: *const i64, nk: usize, nout: usize, ptrs: *const u64, np_: usize) -> i32 {
    let s = &mut *h;
    s.slots.push(Slot {
        knobs: slice::from_raw_parts(knobs, nk).iter().map(|&x| x as usize).collect(),
        nout,
        ptrs: slice::from_raw_parts(ptrs, np_).iter().map(|&p| p as *const f64).collect(),
        tf: Vec::new(),
    });
    (s.slots.len() - 1) as i32
}

unsafe fn pnodes(v: &[f64], i: &mut usize) -> Result<Vec<PNode>, i32> {
    let n = *v.get(*i).ok_or(-3)? as usize;
    *i += 1;
    let mut out = Vec::with_capacity(n);
    for _ in 0..n {
        let (k, a, b) = (*v.get(*i).ok_or(-3)? as i32, *v.get(*i + 1).ok_or(-3)?, *v.get(*i + 2).ok_or(-3)?);
        *i += 3;
        out.push(match k {
            1 => PNode::Num(a),
            2 => PNode::Arr(a.to_bits() as *const f64),
            3 => PNode::Clock,
            5 => PNode::Math(a as u8),
            6 => PNode::Sig(a as usize),
            7 => PNode::Knob(a as usize),
            8 => PNode::Slot(a as usize, b as usize),
            _ => return Err(-3),
        });
    }
    Ok(out)
}

fn deps_of(p: &[PNode], conds: &[PCond], out: &mut Vec<Dep>, clock: &mut bool) {
    for n in p {
        match *n {
            PNode::Knob(q) => {
                if !out.contains(&Dep::Knob(q)) {
                    out.push(Dep::Knob(q))
                }
            }
            PNode::Slot(s, _) => {
                if !out.contains(&Dep::Slot(s)) {
                    out.push(Dep::Slot(s))
                }
            }
            PNode::Clock => *clock = true,
            PNode::Sig(c) => {
                for d in &conds[c].deps {
                    if !out.contains(d) {
                        out.push(*d)
                    }
                }
                *clock |= conds[c].clock;
            }
            _ => {}
        }
    }
}

/// a term: td = [op, left program, right program], each [n, (kind, a, b) × n] — 1 a number · 2 an array (a = its address as the f64's
/// bits) · 3 the clock · 5 math (a = op) · 6 a Signal (a = a condition defined before) · 7 a knob's number (a = knob) · 8 an indicator
/// variant's output (a = slot, b = output)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_term(h: *mut Sweep, td: *const f64, n: usize) -> i32 {
    let s = &mut *h;
    let v = slice::from_raw_parts(td, n);
    let mut i = 1usize;
    let op = v[0] as u8;
    let (left, right) = match (pnodes(v, &mut i), pnodes(v, &mut i)) {
        (Ok(a), Ok(b)) => (a, b),
        _ => return -3,
    };
    let (mut deps, mut clock) = (Vec::new(), false);
    deps_of(&left, &s.conds, &mut deps, &mut clock);
    deps_of(&right, &s.conds, &mut deps, &mut clock);
    s.terms.push(PTerm { op, left, right, deps, clock });
    (s.terms.len() - 1) as i32
}

/// (Mix) case ci's own Exit when reads a leg: the genetic mutation builds the candidate's (slot = its place in the genome) from rows [term id, its
/// place in the template's Exit, its comparison or −1, reads a leg, reads the clock] × n; at = the place of its bitset pointers
#[no_mangle]
pub unsafe extern "C" fn lc_gm_mix(h: *mut Sweep, ci: usize, slot: usize, at: usize, rows: *const i64, n: usize) -> i32 {
    let s = &mut *h;
    if ci >= s.cases.len() || at + 1 >= s.cases[ci].src.len() {
        return -3;
    }
    let v = slice::from_raw_parts(rows, n * 5);
    let of = v.chunks(5).map(|r| (r[0] as u32, MixRow { j: r[1] as usize, op: r[2] as i32, leg: r[3] != 0, clock: r[4] != 0 })).collect();
    s.cases[ci].mix = Some(Mix { slot, at, of });
    0
}

/// a condition: its terms (defined before) and the joins (0 AND · 1 OR), read left to right
#[no_mangle]
pub unsafe extern "C" fn lc_sw_cond(h: *mut Sweep, terms: *const i64, n: usize, joins: *const u8) -> i32 {
    let s = &mut *h;
    let terms: Vec<usize> = slice::from_raw_parts(terms, n).iter().map(|&x| x as usize).collect();
    let joins = if n > 1 { slice::from_raw_parts(joins, n - 1).to_vec() } else { Vec::new() };
    let (mut deps, mut clock) = (Vec::new(), false);
    for &t in &terms {
        for d in &s.terms[t].deps {
            if !deps.contains(d) {
                deps.push(*d);
            }
        }
        clock |= s.terms[t].clock;
    }
    s.conds.push(PCond { terms, joins, deps, clock });
    (s.conds.len() - 1) as i32
}

/// a case: its kernel descriptor, the places knob numbers go (offset, knob), and each pointer's source: [kind, a, b] × n — 1 a condition
/// (a = condition, b = read a minute earlier) · 2 a fixed array (a = address bits) · 3 a variant's output (a = slot, b = output)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_case(h: *mut Sweep, cd: *const f64, ncd: usize, patch: *const i64, npatch: usize, src: *const f64, nsrc: usize) -> i32 {
    let s = &mut *h;
    let p = slice::from_raw_parts(patch, npatch * 2);
    let v = slice::from_raw_parts(src, nsrc * 3);
    let mut srcs = Vec::with_capacity(nsrc);
    for k in 0..nsrc {
        let (a, b) = (v[3 * k + 1], v[3 * k + 2]);
        srcs.push(match v[3 * k] as i32 {
            1 => PSrc::Cond(a as usize, b != 0.0),
            2 => PSrc::Arr(a.to_bits() as *const f64),
            3 => PSrc::Slot(a as usize, b as usize),
            _ => return -3,
        });
    }
    s.cases.push(CaseT {
        cd: slice::from_raw_parts(cd, ncd).to_vec(),
        patch: (0..npatch).map(|k| (p[2 * k] as usize, p[2 * k + 1] as usize)).collect(),
        src: srcs,
        mix: None,
    });
    (s.cases.len() - 1) as i32
}

/// round 70: the switchable terms — flat [case, offset, op, neutral op] × n
#[no_mangle]
pub unsafe extern "C" fn lc_sw_rmtab(h: *mut Sweep, flat: *const f64, n: usize) {
    let p = slice::from_raw_parts(flat, n * 4);
    (*h).rmtab = (0..n).map(|k| (p[4 * k] as usize, p[4 * k + 1] as usize, p[4 * k + 2], p[4 * k + 3])).collect();
}

/// the header's knob places (positional days)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_head_patch(h: *mut Sweep, patch: *const i64, n: usize) {
    let p = slice::from_raw_parts(patch, n * 2);
    (*h).head_patch = (0..n).map(|k| (p[2 * k] as usize, p[2 * k + 1] as usize)).collect();
}

/// a leg (native.py's 27 numbers) and its knob places, in native.Legs' order; then lc_sw_legs_of: each case's entry legs and adjustments
#[no_mangle]
pub unsafe extern "C" fn lc_sw_leg(h: *mut Sweep, spec: *const f64, n: usize, patch: *const i64, npatch: usize, ind_e: *const i32,
                                   ind_k: *const f64) -> i32 {
    let s = &mut *h;
    let p = slice::from_raw_parts(patch, npatch * 2);
    s.legs.push(LegT {
        spec: slice::from_raw_parts(spec, n).to_vec(),
        patch: (0..npatch).map(|k| (p[2 * k] as usize, p[2 * k + 1] as usize)).collect(),
        ind_e,
        ind_k,
    });
    (s.legs.len() - 1) as i32
}

#[no_mangle]
pub unsafe extern "C" fn lc_sw_case_legs(h: *mut Sweep, legs: *const i64, n: usize) {
    let s = &mut *h;
    s.case_legs.push(if n > 0 { slice::from_raw_parts(legs, n).iter().map(|&x| x as usize).collect() } else { Vec::new() });
    s.adj_legs.push(Vec::new());
}

#[no_mangle]
pub unsafe extern "C" fn lc_sw_adj_legs(h: *mut Sweep, acts: *const i64, n: usize) {
    let s = &mut *h;
    let v = if n > 0 { slice::from_raw_parts(acts, n).to_vec() } else { Vec::new() };
    if let Some(c) = s.adj_legs.last_mut() {
        c.push(v);
    }
}

/// an indicator's variant arrays replaced (a search in groups: only the group's variants are held; the rest 0)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_slot_set(h: *mut Sweep, slot: usize, ptrs: *const u64, n: usize) -> i32 {
    let s = &mut *h;
    if slot >= s.slots.len() || n != s.slots[slot].ptrs.len() {
        return -3;
    }
    s.slots[slot].ptrs = slice::from_raw_parts(ptrs, n).iter().map(|&p| p as *const f64).collect();
    0
}

/// an indicator's variants hold one value a candle: each one's interval in minutes (Slot.tf)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_slot_tf(h: *mut Sweep, slot: usize, tf: *const u32, n: usize) -> i32 {
    let s = &mut *h;
    if slot >= s.slots.len() || n * s.slots[slot].nout != s.slots[slot].ptrs.len() || s.nm == 0 || s.m % s.nm != 0 {
        return -3;
    }
    s.slots[slot].tf = slice::from_raw_parts(tf, n).to_vec();
    0
}

/// a validity table over some knobs' values (strategy.normalize's answers: 1 valid · 0 refused), mixed radix, first knob outermost
#[no_mangle]
pub unsafe extern "C" fn lc_sw_valid(h: *mut Sweep, knobs: *const i64, nk: usize, table: *const u8, n: usize) {
    let s = &mut *h;
    s.groups.push(Group {
        knobs: slice::from_raw_parts(knobs, nk).iter().map(|&x| x as usize).collect(),
        table: slice::from_raw_parts(table, n).to_vec(),
    });
}

/// test the settings of work indices w0 … w1 − 1 on `threads` threads. The store: rows by WORK index (block-column-major, `block`
/// settings a block: field f of work index w at (w / block) · width · block + f · block + w % block), state by GRID index (one byte a
/// setting: 0 untested, 1 tested,
/// 2 invalid; a setting already ≠ 0 is skipped — resume). ctr: [done, stop (set by Python), status, next, invalid] — status 0 or the
/// first error. Returns the status.
#[no_mangle]
pub unsafe extern "C" fn lc_sw_run(h: *const Sweep, w0: i64, w1: i64, threads: usize, rows: *mut f64, block: usize, state: *mut u8, ctr: *mut i64,
                                   fd: i32) -> i32 {
    let sw = &*h;
    let ctr_a = ctr as usize;
    let at = move |k: usize| -> &'static AtomicI64 { &*((ctr_a as *mut i64).add(k) as *const AtomicI64) };
    at(3).store(w0, Ordering::SeqCst);
    let nk = sw.vals.len();
    let sizes: Vec<usize> = sw.vals.iter().map(|v| v.len()).collect();
    // the grid index's strides (itertools.product: the last knob fastest)
    let mut gstride = vec![1usize; nk];
    for k in (0..nk.saturating_sub(1)).rev() {
        gstride[k] = gstride[k + 1] * sizes[k + 1];
    }
    let order: Vec<usize> = if sw.order.len() == nk { sw.order.clone() } else { (0..nk).collect() };
    let mut wstride = vec![1usize; nk];
    for j in (0..nk.saturating_sub(1)).rev() {
        wstride[j] = wstride[j + 1] * sizes[order[j + 1]];
    }
    // a thread takes runs of settings that share their indicator variants (the innermost knobs that are not an indicator's): each thread
    // then works out a variant's conditions once instead of every thread all of them — capped so the threads stay balanced
    let var_knobs: Vec<usize> = sw.slots.iter().flat_map(|s| s.knobs.iter().copied()).collect();
    let mut inner = 1i64;
    for j in (0..nk).rev() {
        if var_knobs.contains(&order[j]) {
            break;
        }
        inner *= sizes[order[j]] as i64;
    }
    let mut kstride = vec![0i64; nk];
    for j in 0..nk {
        kstride[order[j]] = wstride[j] as i64;
    }
    let condk = sw.cond_knobs();
    sw.gstore.get_or_init(|| Store::new(0)).cap.store(sw.cache_bytes as i64 * (threads.max(1) as i64 + 2) / 3, Ordering::Relaxed);
    // a thread's run of settings: long enough that a setting's neighbour one step lower in a conditions-only knob is mostly in the same
    // run ("same output → skip" compares with what this thread worked out: 8 of that knob's steps), short enough for every thread to
    // have work (at least 3 runs a thread)
    let th = threads.max(1) as i64;
    let smax = (0..nk).filter(|&k| condk[k] && sw.skip && kstride[k] < inner).map(|k| kstride[k]).max().unwrap_or(0);
    let want = (8 * smax).min(((w1 - w0) / (th * 3)).max(1));
    let chunk = inner.min(((w1 - w0) / (th * 6)).max(1).max(want)).max(CHUNK);
    let (rows_a, state_a) = (rows as usize, state as usize);
    let keep: Vec<usize> = if sw.keep.is_empty() { (0..sw.width).collect() } else { sw.keep.clone() };
    let (kstride, condk, keep) = (&kstride, &condk, &keep);
    std::thread::scope(|sc| {
        for _ in 0..threads.max(1) {
            let (gstride, wstride, order, sizes) = (&gstride, &wstride, &order, &sizes);
            sc.spawn(move || {
                let _ = gstride;
                let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    let mut wk = Worker::new(sw);
                    if sw.skip {
                        wk.enable_ring(kstride.clone(), condk.clone());
                    }
                    let (rows, state) = (rows_a as *mut f64, state_a as *mut u8);
                    // the thread's rows wait in its own memory (row by row) and go to the store as whole runs of consecutive work positions,
                    // a field at a time: every page of the store is written once, full (the rows straight into the column-major store
                    // left ~159 half-filled pages a thread open; under a memory limit the system wrote them again and again: 557 GB for 13 GB)
                    const RB: usize = 4096;
                    let wd = sw.width;
                    let wdp = keep.len(); // the store's numbers a setting
                    let mut rbuf = vec![f64::NAN; wd * RB];
                    let (mut r0, mut rn) = (0usize, 0usize); // the run's first work position, its rows
                    // fd ≥ 0: the store is a file, written with positional writes (pwrite) — through a memory map the system wrote it
                    // again and again under a memory limit (2× – 40×); pwrite writes each byte once
                    let file = if fd >= 0 {
                        use std::os::unix::io::FromRawFd;
                        Some(std::mem::ManuallyDrop::new(std::fs::File::from_raw_fd(fd)))
                    } else {
                        None
                    };
                    let mut col = vec![0u8; RB * 8];
                    let mut flush = |rbuf: &[f64], r0: usize, rn: usize| {
                        for (fp, &f) in keep.iter().enumerate() {
                            let mut k = 0usize;
                            while k < rn {
                                let wp = r0 + k;
                                let (blk, off) = (wp / block, wp % block);
                                let n = (rn - k).min(block - off);
                                let at_ = blk * wdp * block + fp * block + off;
                                match &file {
                                    Some(fh) => {
                                        use std::os::unix::fs::FileExt;
                                        for t in 0..n {
                                            col[t * 8..t * 8 + 8].copy_from_slice(&rbuf[(k + t) * wd + f].to_le_bytes());
                                        }
                                        if fh.write_all_at(&col[..n * 8], (at_ * 8) as u64).is_err() {
                                            let _ = at(2).compare_exchange(0, -8, Ordering::SeqCst, Ordering::SeqCst);
                                        }
                                    }
                                    None => {
                                        let dst = rows.add(at_);
                                        for t in 0..n {
                                            *dst.add(t) = rbuf[(k + t) * wd + f];
                                        }
                                    }
                                }
                                k += n;
                            }
                        }
                    };
                    loop {
                        if at(1).load(Ordering::Relaxed) != 0 || at(2).load(Ordering::Relaxed) != 0 {
                            flush(&rbuf, r0, rn);
                            return;
                        }
                        let a = at(3).fetch_add(chunk, Ordering::Relaxed);
                        if a >= w1 {
                            return;
                        }
                        let b = (a + chunk).min(w1);
                        if let Some(st) = sw.gstore.get() {
                            st.next();
                        }
                        let (mut done, mut bad) = (0i64, 0i64);
                        for w in a..b {
                            let mut g = 0usize;
                            for j in 0..nk {
                                let k = order[j];
                                let ci = (w as usize / wstride[j]) % sizes[k];
                                wk.c[k] = ci;
                                g += ci * gstride[k];
                            }
                            if *state.add(g) != 0 {
                                flush(&rbuf, r0, rn); // (tested before: its row stays as it is)
                                rn = 0;
                                continue;
                            }
                            // the row at its WORK position (the threads' order)
                            let wp = w as usize; // (absolute: a search in groups of indicator variants runs several ranges)
                            if rn > 0 && (wp != r0 + rn || rn == RB) {
                                flush(&rbuf, r0, rn);
                                rn = 0;
                            }
                            if rn == 0 {
                                r0 = wp;
                            }
                            wk.w = w;
                            match wk.one() {
                                Ok(true) => {
                                    rbuf[rn * wd..(rn + 1) * wd].copy_from_slice(&wk.row[..wd]);
                                    rn += 1;
                                    *state.add(g) = 1;
                                    done += 1;
                                }
                                Ok(false) => {
                                    rbuf[rn * wd..(rn + 1) * wd].iter_mut().for_each(|x| *x = f64::NAN); // (never read: state 2)
                                    rn += 1;
                                    *state.add(g) = 2;
                                    done += 1;
                                    bad += 1;
                                }
                                Err(e) => {
                                    flush(&rbuf, r0, rn);
                                    let _ = at(2).compare_exchange(0, e as i64, Ordering::SeqCst, Ordering::SeqCst);
                                    return;
                                }
                            }
                        }
                        flush(&rbuf, r0, rn);
                        rn = 0;
                        at(0).fetch_add(done, Ordering::Relaxed);
                        at(4).fetch_add(bad, Ordering::Relaxed);
                        at(5).fetch_add(std::mem::take(&mut wk.skipped), Ordering::Relaxed);
                    }
                }));
                if r.is_err() {
                    let _ = at(2).compare_exchange(0, -9, Ordering::SeqCst, Ordering::SeqCst);
                }
            });
        }
    });
    at(2).load(Ordering::SeqCst) as i32
}

/// one setting in the calling thread (engine/sweep.py checks the plan with it): combo = each knob's value index → 1 and its row in out,
/// 0 refused (invalid), or the error status
#[no_mangle]
pub unsafe extern "C" fn lc_sw_one(h: *const Sweep, combo: *const i64, n: usize, out: *mut f64, nout: usize) -> i32 {
    let sw = &*h;
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<i32, i32> {
        if n != sw.vals.len() || nout < sw.width {
            return Err(-3);
        }
        let mut wk = Worker::new(sw);
        wk.full = true;
        for k in 0..n {
            let c = *combo.add(k);
            if c < 0 || c as usize >= sw.vals[k].len() {
                return Err(-3);
            }
            wk.c[k] = c as usize;
        }
        if !wk.one()? {
            return Ok(0);
        }
        std::ptr::copy_nonoverlapping(wk.row.as_ptr(), out, sw.width);
        Ok(1)
    }));
    match r {
        Ok(Ok(v)) => v,
        Ok(Err(e)) => e,
        Err(_) => -9,
    }
}

// ── timing (the tests: where a setting's time goes) ──
pub static PROF: [AtomicI64; 8] = [AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0),
                                   AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0)];

/// the parts' timers run only while a test switched them on (lc_sw_set 2): 16 threads adding to the same counters cost ~10 % (round 57)
pub static PROF_ON: AtomicBool = AtomicBool::new(false);

#[inline]
pub fn prof_now() -> Option<std::time::Instant> {
    if PROF_ON.load(Ordering::Relaxed) {
        Some(std::time::Instant::now())
    } else {
        None
    }
}

#[inline]
pub fn prof_add(k: usize, t: Option<std::time::Instant>) {
    if let Some(t) = t {
        PROF[k].fetch_add(t.elapsed().as_nanos() as i64, Ordering::Relaxed);
    }
}

/// options: 1 "same output → skip" on / off · 2 the parts' timers on / off (for every sweep)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_set(h: *mut Sweep, key: i32, v: i32) {
    match key {
        4 => {
            (*h).paths_mb = v;
            (*h).paths = std::sync::OnceLock::new();
        }
        5 => (*h).picks_mb = v,
        6 => (*h).lazy = v != 0,
        7 => (*h).asks = v != 0,
        8 => (*h).solo = v != 0,
        1 => (*h).skip = v != 0,
        2 => PROF_ON.store(v != 0, Ordering::Relaxed),
        3 => (*h).nm = v.max(1) as usize,
        _ => {}
    }
}

/// the row's numbers the store keeps (the report reads only these; the rows shown are worked out whole)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_keep(h: *mut Sweep, cols: *const i64, n: usize) -> i32 {
    let s = &mut *h;
    let v: Vec<usize> = slice::from_raw_parts(cols, n).iter().map(|&c| c as usize).collect();
    if v.iter().any(|&c| c >= s.width) {
        return -3;
    }
    s.keep = v;
    0
}

/// per part of the row: which slow numbers the sweep works out (stats::row_need)
#[no_mangle]
pub unsafe extern "C" fn lc_sw_need(h: *mut Sweep, need: *const u8, n: usize) {
    (*h).need = slice::from_raw_parts(need, n).to_vec();
}

/// many settings at once (combos: m × n knob indices) on `threads` threads, each thread one worker (its bitsets kept between its settings):
/// rows (m × width, or null) their whole rows; di / pnl (m × cap, or null) their counted trades; counts[k] = the trades (−1000 not valid).
/// The report's shown rows and the ranking's P&L lines (round 57). Status 0 or the first error
#[no_mangle]
pub unsafe extern "C" fn lc_sw_many(h: *const Sweep, combos: *const i64, m: usize, n: usize, rows: *mut f64, di: *mut i32, pnl: *mut f64, cap: usize,
                                    counts: *mut i64, threads: usize) -> i32 {
    let sw = &*h;
    if n != sw.vals.len() {
        return -3;
    }
    let (ca, ra, da, pa, ka) = (combos as usize, rows as usize, di as usize, pnl as usize, counts as usize);
    let st = AtomicI64::new(0);
    let next = AtomicI64::new(0);
    let (st, next) = (&st, &next);
    std::thread::scope(|sc| {
        for _ in 0..threads.max(1).min(m.max(1)) {
            sc.spawn(move || {
                let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<(), i32> {
                    let mut wk = Worker::new(sw);
                    wk.full = true;
                    loop {
                        let k = next.fetch_add(1, Ordering::Relaxed) as usize;
                        if k >= m || st.load(Ordering::Relaxed) != 0 {
                            return Ok(());
                        }
                        for q in 0..n {
                            let c = *(ca as *const i64).add(k * n + q);
                            if c < 0 || c as usize >= sw.vals[q].len() {
                                return Err(-3);
                            }
                            wk.c[q] = c as usize;
                        }
                        let cnt = if wk.one()? {
                            if ra != 0 {
                                std::ptr::copy_nonoverlapping(wk.row.as_ptr(), (ra as *mut f64).add(k * sw.width), sw.width);
                            }
                            let t = wk.di.len();
                            if da != 0 && t <= cap {
                                std::ptr::copy_nonoverlapping(wk.di.as_ptr(), (da as *mut i32).add(k * cap), t);
                                std::ptr::copy_nonoverlapping(wk.pnl.as_ptr(), (pa as *mut f64).add(k * cap), t);
                            }
                            t as i64
                        } else {
                            -1000
                        };
                        *(ka as *mut i64).add(k) = cnt;
                    }
                }));
                let e = match r {
                    Ok(Ok(())) => 0,
                    Ok(Err(e)) => e as i64,
                    Err(_) => -9,
                };
                if e != 0 {
                    let _ = st.compare_exchange(0, e, Ordering::SeqCst, Ordering::SeqCst);
                }
            });
        }
    });
    st.load(Ordering::SeqCst) as i32
}

/// one setting's counted trades (the run day it closed on, from the first day · its profit) — the ranking's P&L lines: ≥ 0 the number
/// of trades (written when they fit `cap`), −1000 the setting is not valid, else the error status
#[no_mangle]
pub unsafe extern "C" fn lc_sw_trades(h: *const Sweep, combo: *const i64, n: usize, di: *mut i32, pnl: *mut f64, cap: usize) -> i64 {
    let sw = &*h;
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<i64, i32> {
        if n != sw.vals.len() {
            return Err(-3);
        }
        let mut wk = Worker::new(sw);
        wk.full = true;
        for k in 0..n {
            let c = *combo.add(k);
            if c < 0 || c as usize >= sw.vals[k].len() {
                return Err(-3);
            }
            wk.c[k] = c as usize;
        }
        if !wk.one()? {
            return Ok(-1000);
        }
        let m = wk.di.len();
        if m <= cap {
            std::ptr::copy_nonoverlapping(wk.di.as_ptr(), di, m);
            std::ptr::copy_nonoverlapping(wk.pnl.as_ptr(), pnl, m);
        }
        Ok(m as i64)
    }));
    match r {
        Ok(Ok(v)) => v,
        Ok(Err(e)) => e as i64,
        Err(_) => -9,
    }
}

/// the trades remembered since the last call: [read back, run, not kept × 3 (bits.rs Paths.left)], then reset
#[no_mangle]
pub unsafe extern "C" fn lc_sw_paths(h: *const Sweep, out: *mut i64) {
    for k in 0..5 {
        *out.add(k) = (*h).paths.get().map_or(0, |p| match k {
            0 => p.hits.swap(0, Ordering::Relaxed),
            1 => p.runs.swap(0, Ordering::Relaxed),
            k => p.left[k - 2].swap(0, Ordering::Relaxed),
        });
    }
}

/// the nanoseconds spent in each part since the last call (0 conditions · 1 parse · 2 the day loop · 3 the row · 4 leg opening ·
/// 5 manage · 6 the illiquid check · 7 settings), then reset
#[no_mangle]
pub unsafe extern "C" fn lc_sw_prof(out: *mut i64) {
    for k in 0..8 {
        *out.add(k) = PROF[k].swap(0, Ordering::Relaxed);
    }
}

pub static FINE: [AtomicI64; 6] = [AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0), AtomicI64::new(0)];

#[inline]
pub fn fine(k: usize, t: std::time::Instant) {
    FINE[k].fetch_add(t.elapsed().as_nanos() as i64, Ordering::Relaxed);
    FINE[5].fetch_add(1, Ordering::Relaxed);
}

/// the trade loop's parts (0 stops · 1 targets + Exit when · 2 re-entries · 3 adjustments · 4 idle checks · 5 timer calls), then reset
#[no_mangle]
pub unsafe extern "C" fn lc_sw_fine(out: *mut i64) {
    for k in 0..6 {
        *out.add(k) = FINE[k].swap(0, Ordering::Relaxed);
    }
}
