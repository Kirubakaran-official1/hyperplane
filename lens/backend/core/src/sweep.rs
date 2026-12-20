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

pub(crate) struct Worker<'a> {
    sw: &'a Sweep,
    pub(crate) c: Vec<usize>,
    lf: Vec<f64>,
    lp: Vec<u64>,
    nat: Native,
    cache: HashMap<Vec<u32>, Box<[u64]>>,
    bytes: usize,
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
    gen: u64, // the bitset cache's generation (a cleared cache: the remembered bitsets are gone)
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
        };
        Worker {
            sw,
            c: vec![0; sw.vals.len()],
            lf: vec![0.0; CAP * LF],
            lp: vec![0; CAP],
            nat,
            cache: HashMap::new(),
            bytes: 0,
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
        if let Some(w) = self.cache.get(&key) {
            return w.as_ptr();
        }
        let sw = self.sw;
        let mut w = vec![0u64; self.nw].into_boxed_slice();
        let k = lv as u32;
        // (2026-12-20 profile of the genetic mutation: this loop's branch per minute was ~14 % of the search) — each byte's answer from a
        // 256-entry table worked out once, 64 minutes to a word without a branch; the same bits
        let mut tab = [0u64; 256];
        for (x, e) in tab.iter_mut().enumerate() {
            let x = x as u8;
            let lt = (x & 31) as u32;
            *e = (x != 255 && if op == 0 { lt > k } else { lt + ((x >> 5) & 1) as u32 <= k }) as u64;
        }
        let bs = unsafe { slice::from_raw_parts(b, sw.m) };
        for (wi, ch) in bs.chunks(64).enumerate() {
            let mut m = 0u64;
            for (j, &x) in ch.iter().enumerate() {
                m |= tab[x as usize] << j;
            }
            w[wi] = m;
        }
        let p = w.as_ptr();
        self.bytes += self.nw * 8 + 64;
        self.cache.insert(key, w);
        p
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
                        for &w in slice::from_raw_parts(self.ptrs[ci][j] as *const u64, self.nw) {
                            mix(w, &mut x, &mut y);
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
            if self.ring_w[slot] != wpos || self.ring_gen[slot] != self.gen {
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
        let (deps, clock) = if kind == 0 { (&sw.terms[id].deps, sw.terms[id].clock) } else { (&sw.conds[id].deps, sw.conds[id].clock) };
        let nc = noclk && clock; // a term without the clock reads the same either way
        let key = self.key(kind, id, nc, deps);
        if let Some(b) = self.cache.get(&key) {
            return b.as_ptr();
        }
        let mut w = vec![0u64; self.nw].into_boxed_slice();
        if kind == 0 {
            let t = &sw.terms[id];
            let conv = |me: &mut Worker, p: &[PNode]| -> Vec<CNode> {
                p.iter()
                    .map(|n| match *n {
                        PNode::Num(x) => CNode::Num(x),
                        PNode::Knob(q) => CNode::Num(sw.vals[q][me.c[q]]),
                        PNode::Arr(a) => CNode::Arr(a),
                        PNode::Slot(s, o) => {
                            let sl = &sw.slots[s];
                            CNode::Arr(sl.ptrs[index_of(&sl.knobs, &me.c, &sw.vals) * sl.nout + o])
                        }
                        PNode::Clock => CNode::Clock,
                        PNode::Math(op) => CNode::Math(op),
                        PNode::Sig(cid) => CNode::Sig(me.bits(1, cid, noclk)),
                    })
                    .collect()
            };
            let left = conv(self, &t.left);
            let right = conv(self, &t.right);
            eval_term(&CTerm { op: t.op, left, right }, sw.m, sw.nm, nc, &mut w);
        } else {
            let cd = &sw.conds[id];
            let ps: Vec<*const u64> = cd.terms.iter().map(|&t| self.bits(0, t, noclk)).collect();
            let ts: Vec<&[u64]> = ps.iter().map(|&p| unsafe { slice::from_raw_parts(p, self.nw) }).collect();
            combine(&ts, &cd.joins, &mut w);
        }
        let p = w.as_ptr();
        self.bytes += self.nw * 8 + 64;
        self.cache.insert(key, w);
        p
    }

    /// one setting (its knob value indices in self.c) → Ok(false) invalid · Ok(true) its row in self.row
    pub(crate) unsafe fn one(&mut self) -> Result<bool, i32> {
        let sw = self.sw;
        for g in &sw.groups {
            if g.table[index_of(&g.knobs, &self.c, &sw.vals)] == 0 {
                return Ok(false);
            }
        }
        if self.bytes > sw.cache_bytes {
            self.cache.clear();
            self.bytes = 0;
            self.gen += 1;
        }
        let t0 = prof_now();
        let mut cases: Vec<Case> = Vec::with_capacity(sw.cases.len());
        for ci in 0..sw.cases.len() {
            let ct = &sw.cases[ci];
            for (j, src) in ct.src.iter().enumerate() {
                let a = match *src {
                    PSrc::Cond(cid, nc) => self.bits(1, cid, nc) as u64,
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
            cases.push(parse_case(cd)?);
        }
        prof_add(0, t0);
        if t0.is_some() {
            PROF[7].fetch_add(1, Ordering::Relaxed);
        }
        self.ohit = false;
        if !self.omemo.is_null() {
            let k = self.out_key();
            self.okey = k;
            if (*self.omemo).get(k, &mut self.orow) {
                self.ohit = true;
                return Ok(true);
            }
        }
        let ring = self.ring_on();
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
        self.di.clear();
        self.pnl.clear();
        let (di, pnl, first) = (&mut self.di, &mut self.pnl, sw.mk_first);
        let mut emit = |day: i64, xday: i64, p: f64, ill: bool| -> Result<(), i32> {
            if !ill {
                di.push(((if xday >= 0 { xday } else { day }) - first) as i32); // Search.counted: the day it closed, from the first trading day
                pnl.push(p);
            }
            Ok(())
        };
        let t2 = prof_now();
        run_days(&hd, &cases, &ptrs, self.lf.as_mut_ptr(), self.lp.as_mut_ptr(), CAP, None, &mut self.nat, true, recp, &mut emit)?;
        prof_add(2, t2);
        let t3 = prof_now();
        let need: &[u8] = if self.full { &[] } else { &sw.need };
        if crate::stats::row_need(&self.di, &self.pnl, &sw.spec, need, &mut self.row) != sw.width as i64 {
            return Err(-7);
        }
        prof_add(3, t3);
        if ring {
            let x = self.store_exec();
            self.remember(x);
        }
        Ok(true)
    }
}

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
