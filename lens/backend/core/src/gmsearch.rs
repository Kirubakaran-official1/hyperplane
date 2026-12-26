//! The genetic mutation's search in Rust (round 66, phase 2): genmut.py's Breeder and GenMut.explore / refine, line for line in their
//! rules (the operators and their weights, the limits, the island sizes, the tournament, the newcomers, the heat, the migration, the walk
//! that goes back a step). The random numbers are this file's own (xoshiro256**, seeded), so a search repeats itself exactly for the same
//! seed whatever the threads do. Each thread keeps one worker (its bitsets) for the whole search; every candidate runs through
//! gm::eval_one — a plain backtest, checked against the Python engine (gm_cmp.py).

use crate::pyf::py_max;
use crate::gm::{decode, eval_one, form_ids, val_begin, val_end, val_on, GCond, GTerm, Genome, Gm};
use crate::gmform::{pick_cum, FormTab, EXPLORE, RANKS, T, UNRES};
use std::cell::{Cell, RefCell};
use crate::sweep::Worker;
use std::collections::{HashMap, HashSet};
use std::hash::{Hash, Hasher};
use std::slice;
use std::sync::atomic::{AtomicI64, Ordering};

pub(crate) struct Rng {
    s: [u64; 4],
}

impl Rng {
    pub(crate) fn new(seed: u64) -> Rng {
        let mut z = seed;
        let mut s = [0u64; 4];
        for x in s.iter_mut() {
            z = z.wrapping_add(0x9E3779B97F4A7C15);
            let mut y = z;
            y = (y ^ (y >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
            y = (y ^ (y >> 27)).wrapping_mul(0x94D049BB133111EB);
            *x = y ^ (y >> 31);
        }
        Rng { s }
    }
    pub(crate) fn u64(&mut self) -> u64 {
        let r = self.s[1].wrapping_mul(5).rotate_left(7).wrapping_mul(9);
        let t = self.s[1] << 17;
        self.s[2] ^= self.s[0];
        self.s[3] ^= self.s[1];
        self.s[1] ^= self.s[2];
        self.s[0] ^= self.s[3];
        self.s[2] ^= t;
        self.s[3] = self.s[3].rotate_left(45);
        r
    }
    pub(crate) fn f64(&mut self) -> f64 {
        (self.u64() >> 11) as f64 * (1.0 / (1u64 << 53) as f64)
    }
    /// 0 … n − 1
    pub(crate) fn int(&mut self, n: usize) -> usize {
        if n <= 1 {
            return 0;
        }
        ((self.u64() as u128 * n as u128) >> 64) as usize
    }
    /// lo … hi − 1
    pub(crate) fn range(&mut self, lo: usize, hi: usize) -> usize {
        lo + self.int(hi - lo)
    }
}

/// what a candidate may be built from (gmplan.py packs it)
pub struct Cat {
    ncases: usize,
    own: Vec<Vec<(u32, i64, i64, Vec<u16>)>>, // per slot: (term, its flipped term or −1, its level knob or −1, the owner's items it reads)
    time: Vec<Vec<u32>>,                      // per slot: the time terms, index = time × 2 + op
    own_of: HashMap<u32, (usize, usize, bool)>, // term → (slot, own index, flipped)
    time_of: HashMap<u32, (usize, usize)>,      // term → (slot, its index in the slot's list)
    nlev: Vec<u8>,
    gitems: Vec<u16>,
    usable: Vec<u32>,
    nbase: usize,
    fixed: Vec<u16>,
    tweak: Vec<usize>,
    trails: Vec<(i64, i64, f64, f64, f64, f64, [f64; 3])>, // (X knob | −1, Y knob | −1, fixed X, fixed Y, the owner's X, Y, [Y ≤ r·X, X ≥, Y ≥])
    max_entry: usize,
    max_exit: usize,
    max_inds: usize,
    // 2026-12-16 a second script — the share rule (= auto.sec_ok): (conditions reading it − the person's own) × 100 ≤ pct × all conditions
    // (Entry, Exit and the adjustments' fixed ones); sec_pct −1 = no second script
    sec_pct: i64,
    sec_own: i64,
    adj_total: i64,
    adj_sec: i64,
    gsec: Vec<bool>,
    own_sec: std::collections::HashSet<u32>,
}

fn read_cat(v: &[i64], tr: &[f64]) -> Result<Cat, i32> {
    let mut i = 0usize;
    let mut g = || -> Result<i64, i32> {
        let x = *v.get(i).ok_or(-3)?;
        i += 1;
        Ok(x)
    };
    let ncases = g()? as usize;
    let nslot = 2 * ncases;
    let mut own = Vec::with_capacity(nslot);
    let mut own_of = HashMap::new();
    for sl in 0..nslot {
        let n = g()? as usize;
        let mut l = Vec::with_capacity(n);
        for k in 0..n {
            let (tid, ftid, lk, ni) = (g()? as u32, g()?, g()?, g()? as usize);
            let mut items = Vec::with_capacity(ni);
            for _ in 0..ni {
                items.push(g()? as u16);
            }
            own_of.insert(tid, (sl, k, false));
            if ftid >= 0 {
                own_of.insert(ftid as u32, (sl, k, true));
            }
            l.push((tid, ftid, lk, items));
        }
        own.push(l);
    }
    let mut time = Vec::with_capacity(nslot);
    let mut time_of = HashMap::new();
    for sl in 0..nslot {
        let n = g()? as usize;
        let mut l = Vec::with_capacity(n);
        for k in 0..n {
            let t = g()? as u32;
            time_of.insert(t, (sl, k));
            l.push(t);
        }
        time.push(l);
    }
    let ng = g()? as usize;
    let (mut nlev, mut gitems) = (Vec::with_capacity(ng), Vec::with_capacity(ng));
    for _ in 0..ng {
        nlev.push(g()? as u8);
        gitems.push(g()? as u16);
    }
    let nu = g()? as usize;
    let mut usable = Vec::with_capacity(nu);
    for _ in 0..nu {
        usable.push(g()? as u32);
    }
    let nbase = g()? as usize;
    let nf = g()? as usize;
    let mut fixed = Vec::with_capacity(nf);
    for _ in 0..nf {
        fixed.push(g()? as u16);
    }
    let nt = g()? as usize;
    let mut tweak = Vec::with_capacity(nt);
    for _ in 0..nt {
        tweak.push(g()? as usize);
    }
    let ntr = g()? as usize;
    let mut trails = Vec::with_capacity(ntr);
    for k in 0..ntr {
        let (kx, ky) = (g()?, g()?);
        let t = |j: usize| tr.get(7 * k + j).copied().ok_or(-3);
        trails.push((kx, ky, t(0)?, t(1)?, t(2)?, t(3)?, [t(4)?, t(5)?, t(6)?]));
    }
    let (max_entry, max_exit, max_inds) = (g()? as usize, g()? as usize, g()? as usize);
    // (optional — an older packing ends here): the second script's share rule
    let (mut sec_pct, mut sec_own, mut adj_total, mut adj_sec) = (-1i64, 0i64, 0i64, 0i64);
    let (mut gsec, mut own_sec) = (Vec::new(), std::collections::HashSet::new());
    if let Ok(p) = g() {
        if p >= 0 {
            sec_pct = p;
            sec_own = g()?;
            adj_total = g()?;
            adj_sec = g()?;
            let n = g()? as usize;
            if n != ng {
                return Err(-3);
            }
            for _ in 0..n {
                gsec.push(g()? != 0);
            }
            let no = g()? as usize;
            for _ in 0..no {
                own_sec.insert(g()? as u32);
            }
        }
    }
    Ok(Cat { ncases, own, time, own_of, time_of, nlev, gitems, usable, nbase, fixed, tweak, trails, max_entry, max_exit, max_inds, sec_pct, sec_own,
             adj_total, adj_sec, gsec, own_sec })
}

/// a term's identity: a formula by its content (its id depends on what the table held before — another search on the same plan)
fn tid(t: &GTerm, ft: &FormTab) -> u64 {
    if t.kind == 2 {
        ft.f[t.id as usize].h
    } else {
        t.id as u64
    }
}

fn py_max_nan(a: f64, b: f64) -> f64 {
    if b > a {
        b
    } else {
        a
    }
}

fn sig(g: &Genome, ft: &FormTab) -> u64 {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    g.knobs.hash(&mut h);
    for c in &g.conds {
        match c {
            None => 0u8.hash(&mut h),
            Some(c) => {
                1u8.hash(&mut h);
                for t in &c.terms {
                    (t.kind, tid(t, ft), t.op, t.lv).hash(&mut h);
                }
                c.joins.hash(&mut h);
            }
        }
    }
    h.finish()
}

/// genmut.shape: the conditions without their levels (two quants of one shape differ only in numbers)
fn shape(g: &Genome, ft: &FormTab) -> u64 {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    let mut v: Vec<(usize, u8, u64, u8)> = Vec::new();
    for (sl, c) in g.conds.iter().enumerate() {
        if let Some(c) = c {
            for t in &c.terms {
                v.push((sl, t.kind, tid(t, ft), if t.kind >= 1 { t.op } else { 0 }));
            }
        }
    }
    v.sort();
    v.hash(&mut h);
    h.finish()
}

struct Br<'a> {
    cat: &'a Cat,
    vals: &'a [Vec<f64>],
    ft: *mut FormTab, // round 67: the formulas (made here, on the main thread, in task order — their ids the same on any thread count)
    // round 67 step 2: what the breeding of the current child used (op k → k · gene g → 8 + g · bank value b → 8 + genes + b), the
    // operators' learned multipliers and the genes' learned weights (cumulative over cat.usable; empty: uniform), the screen's seeds
    log: RefCell<Vec<u32>>,
    opw: Cell<[f64; 8]>,
    gcum: RefCell<Vec<f64>>,
    seeds: Vec<(u32, u8, u8)>,
    // owner 2026-12-05: where formulas may go (bit 0 the Entry, bit 1 the Exit) and which genes are ready-made formulas
    fside: u8,
    fgene: Vec<bool>,
    scope: u8, // (owner 2026-12-05: the sides it may change — bit 0 the Entry, bit 1 the Exit + the legs' numbers)
}

// add remove replace move_level flip_op flip_join tweak_number formula (the last only with a bank: round 66's search draws the same numbers)
const OPS_W: [f64; 8] = [0.22, 0.14, 0.16, 0.18, 0.07, 0.06, 0.17, 0.10];
const SMALL_W: [f64; 8] = [0.7, 0.8, 0.8, 1.6, 0.6, 0.6, 1.6, 0.8];
const PF: f64 = 0.12; // a new term is a new formula (with a bank)

impl<'a> Br<'a> {
    /// may a formula go in this slot (2 · case + side)? — the owner's choice (both: always)
    /// may this slot (2 · case + side) be changed? — the owner's focus (both: always)
    fn sok(&self, slot: usize) -> bool {
        self.scope & (1 << (slot % 2)) != 0
    }

    fn fok(&self, slot: usize) -> bool {
        self.fside & (1 << (slot % 2)) != 0
    }

    fn term(&self, r: &mut Rng, slot: usize) -> GTerm {
        let tl = &self.cat.time[slot];
        if !tl.is_empty() && (r.f64() < 0.06 || self.cat.usable.is_empty()) {
            return GTerm { kind: 0, id: tl[r.int(tl.len())], op: 0, lv: 0 };
        }
        let ft = unsafe { &mut *self.ft };
        let fok = self.fok(slot);
        if ft.on() && r.f64() < PF && fok {
            if let Some(id) = ft.fresh(r) {
                self.log_leaves(id);
                return GTerm { kind: 2, id, op: r.int(2) as u8, lv: UNRES + r.int(RANKS) as u8 };
            }
        }
        let n = self.cat.usable.len();
        let j = {
            let cum = self.gcum.borrow();
            if cum.len() == n && n > 0 && r.f64() >= EXPLORE {
                pick_cum(&cum, r)
            } else {
                r.int(n)
            }
        };
        let mut gi = self.cat.usable[j];
        if !fok && self.fgene.get(gi as usize).copied().unwrap_or(false) {
            // no Math on this side (the owner's choice): a plain indicator instead of the ready-made formula drawn
            let plain: Vec<u32> = self.cat.usable.iter().copied().filter(|&g| !self.fgene.get(g as usize).copied().unwrap_or(false)).collect();
            if !plain.is_empty() {
                gi = plain[r.int(plain.len())]; // (the raw indicators are always there)
            }
        }
        self.log.borrow_mut().push(8 + gi);
        let op = r.int(2) as u8;
        let lv = r.int(self.cat.nlev[gi as usize].max(1) as usize) as u8;
        GTerm { kind: 1, id: gi, op, lv }
    }

    fn add(&self, g: &mut Genome, r: &mut Rng, side: Option<usize>, ci: Option<usize>) -> bool {
        let ci = ci.unwrap_or_else(|| r.int(self.cat.ncases));
        let side = side.unwrap_or_else(|| if r.f64() < 0.6 { 0 } else { 1 });
        if !self.sok(2 * ci + side) {
            return false; // (a side out of the owner's focus is left as it is)
        }
        let slot = 2 * ci + side;
        let n = g.conds[slot].as_ref().map_or(0, |c| c.terms.len());
        if n >= if side == 0 { self.cat.max_entry } else { self.cat.max_exit } {
            return false;
        }
        let t = self.term(r, slot);
        if n == 0 {
            g.conds[slot] = Some(GCond { terms: vec![t], joins: Vec::new() });
            return true;
        }
        let j = if r.f64() < if side == 0 { 0.75 } else { 0.25 } { 0u8 } else { 1u8 };
        let pos = r.int(n + 1);
        let c = g.conds[slot].as_mut().unwrap();
        c.terms.insert(pos, t);
        c.joins.insert(pos.saturating_sub(1), j);
        true
    }

    fn cands(&self, g: &Genome, pred: impl Fn(usize, &GTerm, usize) -> bool) -> Vec<(usize, usize)> {
        let mut out = Vec::new();
        for (sl, c) in g.conds.iter().enumerate() {
            if !self.sok(sl) {
                continue;
            }
            if let Some(c) = c {
                for (ti, t) in c.terms.iter().enumerate() {
                    if pred(sl, t, c.terms.len()) {
                        out.push((sl, ti));
                    }
                }
            }
        }
        out
    }

    fn remove(&self, g: &mut Genome, r: &mut Rng) -> bool {
        let cs = self.cands(g, |sl, _, n| !(sl % 2 == 0 && n <= 1));
        if cs.is_empty() {
            return false;
        }
        let (sl, ti) = cs[r.int(cs.len())];
        let c = g.conds[sl].as_mut().unwrap();
        c.terms.remove(ti);
        if !c.joins.is_empty() {
            c.joins.remove(if ti > 0 { ti - 1 } else { 0 });
        }
        if c.terms.is_empty() {
            g.conds[sl] = None;
        }
        true
    }

    fn replace(&self, g: &mut Genome, r: &mut Rng) -> bool {
        let cs = self.cands(g, |_, _, _| true);
        if cs.is_empty() {
            return self.add(g, r, None, None);
        }
        let (sl, ti) = cs[r.int(cs.len())];
        let t = self.term(r, sl);
        g.conds[sl].as_mut().unwrap().terms[ti] = t;
        true
    }

    fn flippable(&self, t: &GTerm) -> bool {
        t.kind >= 1 || self.cat.time_of.contains_key(&t.id) || self.cat.own_of.get(&t.id).map_or(false, |&(sl, k, _)| self.cat.own[sl][k].1 >= 0)
    }

    fn flip_op(&self, g: &mut Genome, r: &mut Rng) -> bool {
        let cs = self.cands(g, |_, t, _| self.flippable(t));
        if cs.is_empty() {
            return false;
        }
        let (sl, ti) = cs[r.int(cs.len())];
        let t = &mut g.conds[sl].as_mut().unwrap().terms[ti];
        if t.kind >= 1 {
            t.op ^= 1;
        } else if let Some(&(tsl, k)) = self.cat.time_of.get(&t.id) {
            t.id = self.cat.time[tsl][k ^ 1];
        } else if let Some(&(osl, k, fl)) = self.cat.own_of.get(&t.id) {
            let e = &self.cat.own[osl][k];
            t.id = if fl { e.0 } else { e.1 as u32 };
        }
        true
    }

    fn flip_join(&self, g: &mut Genome, r: &mut Rng) -> bool {
        let mut cs = Vec::new();
        for (sl, c) in g.conds.iter().enumerate() {
            if !self.sok(sl) {
                continue;
            }
            if let Some(c) = c {
                for k in 0..c.joins.len() {
                    cs.push((sl, k));
                }
            }
        }
        if cs.is_empty() {
            return false;
        }
        let (sl, k) = cs[r.int(cs.len())];
        let j = &mut g.conds[sl].as_mut().unwrap().joins[k];
        *j ^= 1;
        true
    }

    fn level_knob(&self, t: &GTerm) -> i64 {
        if t.kind != 0 {
            return -1;
        }
        self.cat.own_of.get(&t.id).map_or(-1, |&(sl, k, _)| self.cat.own[sl][k].2)
    }

    fn move_level(&self, g: &mut Genome, r: &mut Rng) -> bool {
        let ft = unsafe { &*self.ft };
        let cs = self.cands(g, |_, t, _| t.kind == 1 || (t.kind == 2 && t.lv < UNRES && ft.nlev(t.id) > 1) || self.level_knob(t) >= 0);
        if cs.is_empty() {
            return false;
        }
        let (sl, ti) = cs[r.int(cs.len())];
        let step = [-2i64, -1, 1, 2][r.int(4)];
        let t = g.conds[sl].as_ref().unwrap().terms[ti].clone();
        if t.kind >= 1 {
            let n = if t.kind == 1 { self.cat.nlev[t.id as usize] as i64 } else { ft.nlev(t.id) as i64 };
            if n <= 1 {
                return false;
            }
            let k = (t.lv as i64 + step).clamp(0, n - 1);
            if k == t.lv as i64 {
                return false;
            }
            g.conds[sl].as_mut().unwrap().terms[ti].lv = k as u8;
            true
        } else {
            let q = self.level_knob(&t) as usize;
            let n = self.vals[q].len() as i64;
            let k = (g.knobs[q] as i64 + step).clamp(0, n - 1);
            if k == g.knobs[q] as i64 {
                return false;
            }
            g.knobs[q] = k as usize;
            true
        }
    }

    fn tweak_number(&self, g: &mut Genome, r: &mut Rng) -> bool {
        if self.cat.tweak.is_empty() || self.scope & 2 == 0 {
            return false;
        }
        let q = self.cat.tweak[r.int(self.cat.tweak.len())];
        let n = self.vals[q].len();
        if n <= 1 {
            return false;
        }
        let mut k = r.int(n - 1);
        if k >= g.knobs[q] {
            k += 1;
        }
        g.knobs[q] = k;
        true
    }

    /// a formula term changed (gmform grow: wrap, swap a value, change an operation, graft, simplify, a weight), or a gene in the bank
    /// grown into a formula — its level kept at the same rank among the new formula's levels
    fn form_op(&self, g: &mut Genome, r: &mut Rng) -> bool {
        let ft = unsafe { &mut *self.ft };
        let cs = self.cands(g, |sl, t, _| (t.kind == 2 || (t.kind == 1 && ft.bank.of_gene.contains_key(&t.id))) && self.fok(sl));
        if cs.is_empty() {
            return false;
        }
        let (sl, ti) = cs[r.int(cs.len())];
        let t = g.conds[sl].as_ref().unwrap().terms[ti].clone();
        let (t0, nlev, oid) = if t.kind == 2 {
            (ft.f[t.id as usize].t.clone(), ft.nlev(t.id), Some(t.id))
        } else {
            (T::L(ft.bank.of_gene[&t.id]), self.cat.nlev[t.id as usize] as usize, None)
        };
        let id = match ft.grow(&t0, r) {
            Some(id) if Some(id) != oid => id,
            _ => return false,
        };
        self.log_leaves(id);
        let rank = if t.lv >= UNRES {
            t.lv - UNRES
        } else if nlev <= 1 {
            (RANKS / 2) as u8
        } else {
            ((t.lv as f64) * (RANKS - 1) as f64 / (nlev - 1) as f64).round() as u8
        };
        let tt = &mut g.conds[sl].as_mut().unwrap().terms[ti];
        tt.kind = 2;
        tt.id = id;
        tt.lv = UNRES + rank.min(RANKS as u8 - 1);
        true
    }

    fn log_leaves(&self, id: u32) {
        let ft = unsafe { &*self.ft };
        let ng = self.cat.nlev.len() as u32;
        let mut l = self.log.borrow_mut();
        for &b in &ft.f[id as usize].leaves {
            l.push(8 + ng + b);
        }
    }

    /// a seed of the screen: the gene added to the first case's Entry with AND (step 3)
    fn seed_term(&self, g: &mut Genome, k: usize) -> bool {
        let (gi, op, lv) = self.seeds[k];
        if !self.sok(0) {
            return false;
        }
        if !self.fok(0) && self.fgene.get(gi as usize).copied().unwrap_or(false) {
            return false; // (a ready-made formula, and no Math in the Entry)
        }
        let n = g.conds[0].as_ref().map_or(0, |c| c.terms.len());
        if n >= self.cat.max_entry {
            return false;
        }
        let t = GTerm { kind: 1, id: gi, op, lv };
        match g.conds[0].as_mut() {
            Some(c) => {
                c.terms.push(t);
                c.joins.push(0);
            }
            None => g.conds[0] = Some(GCond { terms: vec![t], joins: Vec::new() }),
        }
        self.log.borrow_mut().push(8 + gi);
        true
    }

    fn mutate(&self, g: &mut Genome, r: &mut Rng, n_ops: usize, small: bool) -> bool {
        let mut w = OPS_W;
        let ow = self.opw.get();
        for k in 0..8 {
            w[k] *= ow[k];
        }
        if small {
            for k in 0..8 {
                w[k] *= SMALL_W[k];
            }
        }
        if !unsafe { &*self.ft }.on() {
            w[7] = 0.0;
        }
        let tot: f64 = w.iter().sum();
        let mut done = 0;
        for _ in 0..n_ops * 3 {
            if done >= n_ops {
                break;
            }
            let mut u = r.f64() * tot;
            let mut op = 6;
            for k in 0..8 {
                if u < w[k] {
                    op = k;
                    break;
                }
                u -= w[k];
            }
            let ok = match op {
                0 => self.add(g, r, None, None),
                1 => self.remove(g, r),
                2 => self.replace(g, r),
                3 => self.move_level(g, r),
                4 => self.flip_op(g, r),
                5 => self.flip_join(g, r),
                7 => self.form_op(g, r),
                _ => self.tweak_number(g, r),
            };
            if ok {
                done += 1;
                self.log.borrow_mut().push(op as u32);
            }
        }
        done > 0
    }

    fn cross(&self, a: &Genome, b: &Genome, r: &mut Rng) -> Genome {
        let mut child = a.clone();
        let ci = r.int(self.cat.ncases);
        let side = if r.f64() < 0.6 { 0 } else { 1 };
        let slot = 2 * ci + side;
        if !self.sok(slot) {
            return child; // (a side out of focus is never crossed)
        }
        let cb = &b.conds[slot];
        if cb.is_none() && side == 0 {
            return child;
        }
        let a_has = a.conds[slot].as_ref().map_or(false, |c| !c.terms.is_empty());
        if side == 0 && cb.is_some() && r.f64() < 0.5 && a_has {
            let ca = a.conds[slot].as_ref().unwrap();
            let cbb = cb.as_ref().unwrap();
            let mut all: Vec<(GTerm, u8)> = Vec::new();
            for (k, t) in ca.terms.iter().enumerate() {
                all.push((t.clone(), if k == 0 { 0 } else { ca.joins[k - 1] }));
            }
            for (k, t) in cbb.terms.iter().enumerate() {
                all.push((t.clone(), if k == 0 { 0 } else { cbb.joins[k - 1] }));
            }
            let first = all[0].clone();
            let mut mix: Vec<(GTerm, u8)> = all.into_iter().filter(|_| r.f64() < 0.5).collect();
            mix.truncate(self.cat.max_entry);
            if mix.is_empty() {
                mix.push(first);
            }
            let joins = mix[1..].iter().map(|x| x.1).collect();
            child.conds[slot] = Some(GCond { terms: mix.into_iter().map(|x| x.0).collect(), joins });
        } else {
            child.conds[slot] = cb.clone();
        }
        child
    }

    fn random_quant(&self, base: &Genome, r: &mut Rng) -> Genome {
        let mut g = base.clone();
        for (sl, c) in g.conds.iter_mut().enumerate() {
            if self.scope & (1 << (sl % 2)) != 0 {
                *c = None; // (a side out of the owner's focus stays the owner's)
            }
        }
        for ci in 0..self.cat.ncases {
            for _ in 0..r.range(1, 5) {
                self.add(&mut g, r, Some(0), Some(ci));
            }
            for _ in 0..r.range(0, 3) {
                self.add(&mut g, r, Some(1), Some(ci));
            }
        }
        g
    }

    /// the limits a quant must keep (genmut._breed_task: ≤ 48 indicators, every case an Entry, realistic trailing)
    fn ok(&self, g: &Genome) -> bool {
        for ci in 0..self.cat.ncases {
            if g.conds[2 * ci].as_ref().map_or(true, |c| c.terms.is_empty()) {
                return false;
            }
        }
        let mut used = vec![false; self.cat.nbase];
        for &i in &self.cat.fixed {
            used[i as usize] = true;
        }
        let mut genes: Vec<u32> = Vec::new();
        let mut forms: Vec<u32> = Vec::new();
        let ft = unsafe { &*self.ft };
        for c in g.conds.iter().flatten() {
            for t in &c.terms {
                if t.kind == 1 {
                    if !genes.contains(&t.id) {
                        genes.push(t.id);
                    }
                } else if t.kind == 2 {
                    if !forms.contains(&t.id) {
                        forms.push(t.id); // its Math item, and the genes it reads
                        for &b in &ft.f[t.id as usize].leaves {
                            let gi = ft.bank.gene[b as usize];
                            if !genes.contains(&gi) {
                                genes.push(gi);
                            }
                        }
                    }
                } else if let Some(&(sl, k, _)) = self.cat.own_of.get(&t.id) {
                    for &i in &self.cat.own[sl][k].3 {
                        used[i as usize] = true;
                    }
                }
            }
        }
        let n = used.iter().filter(|&&u| u).count() + genes.iter().map(|&x| self.cat.gitems[x as usize] as usize).sum::<usize>() + forms.len();
        if n > self.cat.max_inds {
            return false;
        }
        // = auto.sec_ok: the conditions reading the second script (a gene of it, a formula with one of its genes inside, one of the quant's
        // own conditions on it, the adjustments' fixed ones) less the person's own, as a share of every condition
        if self.cat.sec_pct >= 0 {
            let sec = |gi: u32| self.cat.gsec.get(gi as usize).copied().unwrap_or(false);
            let (mut k, mut total) = (self.cat.adj_sec, self.cat.adj_total);
            for c in g.conds.iter().flatten() {
                for t in &c.terms {
                    total += 1;
                    let hit = match t.kind {
                        1 => sec(t.id),
                        2 => ft.f[t.id as usize].leaves.iter().any(|&b| sec(ft.bank.gene[b as usize])),
                        _ => self.cat.own_sec.contains(&t.id),
                    };
                    if hit {
                        k += 1;
                    }
                }
            }
            if (k - self.cat.sec_own) * 100 > self.cat.sec_pct * total {
                return false;
            }
        }
        // = auto.Smart.realistic (its numbers come from Python): the owner's own pair always passes; NaN (no X / Y) passes
        for &(kx, ky, fx, fy, ox, oy, [ratio, min_x, min_y]) in &self.cat.trails {
            let x = if kx >= 0 { self.vals[kx as usize][g.knobs[kx as usize]] } else { fx };
            let y = if ky >= 0 { self.vals[ky as usize][g.knobs[ky as usize]] } else { fy };
            if !(x == ox && y == oy) && (y > ratio * x + 1e-9 || x < min_x - 1e-9 || y < min_y - 1e-9) {
                return false;
            }
        }
        true
    }
}

/// a child to breed: kind 0 the parent as is · 1 a mutation · 2 a crossover (+ mutations) · 3 a random quant
struct Task {
    kind: u8,
    seed: u64,
    a: usize,
    b: usize,
    n_ops: usize,
    small: bool,
}

struct Ev {
    f: f64,     // NaN: not kept (refused, too few trades)
    hv: f64,    // its value in the hall (with the validation stretch: the training fitness less the stretch's shortfall), when fresh
    fresh: bool, // run now (or taken from a paused search's journal) — not a repeat of a quant run before (round 68 pause: the hall needs
                 // only this value; every hall quant's row is worked out afresh at the end, full_rows)
    sig: u64,
    g: Option<Genome>,
}

type Hall = HashMap<u64, (f64, Genome, Vec<f64>, i64)>;

struct Search<'a> {
    gm: &'a Gm,
    br: Br<'a>,
    base: Genome,
    rng: Rng,
    workers: Vec<Worker<'a>>,
    hall: Hall,
    best: Option<(f64, Genome)>,
    seen: HashSet<u64>,
    memo: HashMap<u64, f64>,
    spent: i64,
    gens: i64,
    timeline: Vec<(i64, f64)>,
    ctr: *mut i64,
    err: i32,
    wd: usize,
    // round 67 step 2: the learning (successes s / tries n per operator, gene, bank value) and the screen's prior per gene
    race_on: bool,
    pens: HashMap<u64, f64>, // (plateau: what a quant pays for its neighbours)
    learn: bool,
    a_ops: [Arm; 8],
    a_genes: Vec<Arm>,
    a_leaves: Vec<Arm>,
    prior: Vec<f64>,
    // owner 2026-12-05 (pause): rc = the paused search's results by signature (fitness, hall value) — replayed, not run again; flv = its
    // formulas' levels by content hash; jr = this search's journal (every quant run, in task order) for the next pause
    rc: HashMap<u64, (f64, f64)>,
    flv: HashMap<u64, (bool, Vec<f64>)>,
    jr: Vec<(u64, f64, f64)>,
}

/// where a search's time goes (tests): breeding · formulas · repeats looked up · running · keeping, in ns; batches; quants run
static FLOW: [AtomicI64; 7] = [const { AtomicI64::new(0) }; 7];

/// … since the last call, then reset
#[no_mangle]
pub unsafe extern "C" fn lc_gm_flow(out: *mut i64) {
    for (k, x) in FLOW.iter().enumerate() {
        *out.add(k) = x.swap(0, Ordering::Relaxed);
    }
}

const JMAGIC: u64 = 0x314E_524A_534E_454C; // "LENSJRN1"

/// a paused search's journal → (results by signature, formulas' levels by content hash), when it was written by this very search (key)
fn read_journal(b: &[u8], key: &[u64; 5]) -> Option<(HashMap<u64, (f64, f64)>, HashMap<u64, (bool, Vec<f64>)>)> {
    let mut p = 0usize;
    let mut u = || -> Option<u64> {
        let v = b.get(p..p + 8)?;
        p += 8;
        Some(u64::from_le_bytes(v.try_into().ok()?))
    };
    if u()? != JMAGIC {
        return None;
    }
    for &k in key {
        if u()? != k {
            return None;
        }
    }
    let n = u()? as usize;
    let mut rc = HashMap::with_capacity(n);
    for _ in 0..n {
        let s = u()?;
        let f = f64::from_bits(u()?);
        let hv = f64::from_bits(u()?);
        rc.insert(s, (f, hv));
    }
    let nf = u()? as usize;
    let mut flv = HashMap::with_capacity(nf);
    for _ in 0..nf {
        let h = u()?;
        let dead = u()? != 0;
        let nl = u()? as usize;
        let mut lv = Vec::with_capacity(nl);
        for _ in 0..nl {
            lv.push(f64::from_bits(u()?));
        }
        flv.insert(h, (dead, lv));
    }
    Some((rc, flv))
}

#[derive(Clone, Copy, Default)]
struct Arm {
    s: f64,
    n: f64,
}

/// each arm's success rate shrunk to the average (c tries' worth of it) ÷ the average: 1 = as good as the rest
fn rel(arms: &[Arm], c: f64) -> Vec<f64> {
    let (s, n) = arms.iter().fold((0.0, 0.0), |a, x| (a.0 + x.s, a.1 + x.n));
    let p0 = (s + 1.0) / (n + 2.0);
    arms.iter().map(|a| ((a.s + c * p0) / (a.n + c)) / p0).collect()
}

impl<'a> Search<'a> {
    fn c(&self, k: usize) -> &AtomicI64 {
        unsafe { &*(self.ctr.add(k) as *const AtomicI64) }
    }

    fn stopped(&self) -> bool {
        self.c(3).load(Ordering::Relaxed) != 0 || self.err != 0
    }

    /// breed the tasks' children (here, in order) and run the new ones on the threads → their results, in order
    fn run(&mut self, tasks: &[Task], parents: &[Genome]) -> Vec<Ev> {
        let t0 = std::time::Instant::now();
        let mut kids: Vec<Option<Genome>> = Vec::with_capacity(tasks.len());
        let mut logs: Vec<Vec<u32>> = Vec::with_capacity(tasks.len());
        for t in tasks {
            let mut r = Rng::new(t.seed);
            self.br.log.borrow_mut().clear();
            let g = match t.kind {
                0 => Some(parents[t.a].clone()),
                1 => {
                    let mut g = parents[t.a].clone();
                    if self.br.mutate(&mut g, &mut r, t.n_ops, t.small) {
                        Some(g)
                    } else {
                        None
                    }
                }
                2 => {
                    let mut g = self.br.cross(&parents[t.a], &parents[t.b], &mut r);
                    self.br.mutate(&mut g, &mut r, t.n_ops, t.small);
                    Some(g)
                }
                4 => {
                    let mut g = parents[t.a].clone();
                    if self.br.seed_term(&mut g, t.b) {
                        Some(g)
                    } else {
                        None
                    }
                }
                _ => Some(self.br.random_quant(&self.base, &mut r)),
            };
            kids.push(g.filter(|g| self.br.ok(g)));
            logs.push(std::mem::take(&mut *self.br.log.borrow_mut()));
        }
        let t1 = std::time::Instant::now();
        // round 67: the formulas these quants read worked out (on the threads) and the levels of the new ones resolved
        let ft = unsafe { &mut *self.br.ft };
        if ft.on() {
            ft.tick += 1;
            let mut fids = Vec::new();
            for g in kids.iter().flatten() {
                form_ids(g, &mut fids);
            }
            // a resumed search (pause): the levels of the formulas it had worked out come from its journal; only new ones are worked out here
            // (2026-12-25: a formula met before keeps its levels — its values are worked out again below, only for a quant that is run)
            let need = ft.adopt(&fids, &self.flv);
            if let Err(e) = ft.ensure(&need, self.workers.len()) {
                self.err = e;
            }
            for g in kids.iter_mut().flatten() {
                for c in g.conds.iter_mut().flatten() {
                    for t in c.terms.iter_mut() {
                        if t.kind == 2 && t.lv >= UNRES {
                            t.lv = ft.resolve(t.id, t.lv);
                        }
                    }
                }
            }
        }
        let t2 = std::time::Instant::now();
        self.gm.store.next();
        self.spent += tasks.len() as i64;
        self.c(0).store(self.spent, Ordering::Relaxed);
        let n = kids.len();
        let fts = unsafe { &*self.br.ft };
        let sigs: Vec<u64> = kids.iter().map(|g| g.as_ref().map_or(0, |g| sig(g, fts))).collect();
        // a quant worked out before (the same genome again): its fitness is known exactly — not run again
        let mut todo: Vec<usize> = Vec::new();
        let mut first: HashMap<u64, usize> = HashMap::new();
        for k in 0..n {
            if kids[k].is_some() && !self.memo.contains_key(&sigs[k]) && !first.contains_key(&sigs[k]) {
                first.insert(sigs[k], k);
                todo.push(k);
            }
        }
        // a resumed search (pause): quants run before the pause — their results from the journal, not run again
        let mut got: Vec<(usize, f64, f64)> = Vec::with_capacity(todo.len());
        let mut run_k: Vec<usize> = Vec::with_capacity(todo.len());
        for &k in &todo {
            match self.rc.get(&sigs[k]) {
                Some(&(f, hv)) => got.push((k, f, hv)),
                None => run_k.push(k),
            }
        }
        if !run_k.is_empty() {
            let ft = unsafe { &mut *self.br.ft };
            if ft.on() {
                let mut fr = Vec::new(); // (the values of their formulas: only for the quants run now)
                for &k in &run_k {
                    form_ids(kids[k].as_ref().unwrap(), &mut fr);
                }
                if let Err(e) = ft.ensure(&fr, self.workers.len()) {
                    self.err = e;
                }
            }
        }
        let t3 = std::time::Instant::now();
        let gm = self.gm;
        let wd = self.wd;
        let valon = unsafe { val_on(gm) };
        let stop_a = unsafe { self.ctr.add(3) } as usize;
        let next = AtomicI64::new(0);
        let errv = AtomicI64::new(0);
        let run_n = run_k.len();
        let (kids_r, todo_r) = (&kids, &run_k);
        std::thread::scope(|sc| {
            let mut hs = Vec::new();
            for wk in self.workers.iter_mut() {
                let (next, errv) = (&next, &errv);
                hs.push(sc.spawn(move || {
                    let stop = unsafe { &*(stop_a as *const AtomicI64) };
                    let mut out: Vec<(usize, f64, f64)> = Vec::new();
                    let mut buf = Vec::with_capacity(wd);
                    loop {
                        // Stop or Pause pressed (owner 2026-12-05: "within seconds"): the quants started finish, no new one starts
                        if stop.load(Ordering::Relaxed) != 0 {
                            return out;
                        }
                        let j = next.fetch_add(1, Ordering::Relaxed) as usize;
                        if j >= todo_r.len() || errv.load(Ordering::Relaxed) != 0 {
                            return out;
                        }
                        let k = todo_r[j];
                        let g = kids_r[k].as_ref().unwrap();
                        match unsafe { eval_one(gm, wk, g, &mut buf) } {
                            // the hall's value: with the validation stretch, the training fitness less its shortfall (eval_one puts it after the row)
                            Ok((1, f)) => out.push((k, f, if valon && buf.len() > wd { buf[wd] } else { f })),
                            Ok(_) => out.push((k, f64::NAN, f64::NAN)),
                            Err(e) => {
                                let _ = errv.compare_exchange(0, e as i64, Ordering::SeqCst, Ordering::SeqCst);
                                return out;
                            }
                        }
                    }
                }));
            }
            for h in hs {
                match h.join() {
                    Ok(v) => got.extend(v),
                    Err(_) => {
                        let _ = errv.compare_exchange(0, -9, Ordering::SeqCst, Ordering::SeqCst);
                    }
                }
            }
        });
        if errv.load(Ordering::SeqCst) != 0 {
            self.err = errv.load(Ordering::SeqCst) as i32;
        }
        let t4 = std::time::Instant::now();
        let mut res: Vec<Ev> = (0..n).map(|k| Ev { f: f64::NAN, hv: f64::NAN, fresh: false, sig: sigs[k], g: None }).collect();
        let by: HashMap<usize, (f64, f64)> = got.into_iter().map(|(k, f, hv)| (k, (f, hv))).collect();
        for &k in &todo {
            // (in task order: the journal is the same on any thread count; a quant a pause left unrun is not in it)
            if let Some(&(f, hv)) = by.get(&k) {
                self.memo.insert(sigs[k], f);
                self.jr.push((sigs[k], f, hv));
            }
        }
        for (k, g) in kids.into_iter().enumerate() {
            if let Some(g) = g {
                res[k].f = *self.memo.get(&sigs[k]).unwrap_or(&f64::NAN);
                if first.get(&sigs[k]) == Some(&k) {
                    if let Some(&(_, hv)) = by.get(&k) {
                        res[k].hv = hv;
                        res[k].fresh = true;
                    }
                }
                res[k].g = Some(g);
            }
        }
        if self.memo.len() > 4_000_000 {
            self.memo.clear();
        }
        unsafe { &mut *self.br.ft }.evict();
        if self.learn {
            self.credit(tasks, parents, &res, &logs);
        }
        let t5 = std::time::Instant::now();
        for (i, d) in [t1 - t0, t2 - t1, t3 - t2, t4 - t3, t5 - t4].iter().enumerate() {
            FLOW[i].fetch_add(d.as_nanos() as i64, Ordering::Relaxed);
        }
        FLOW[5].fetch_add(1, Ordering::Relaxed);
        FLOW[6].fetch_add(run_n as i64, Ordering::Relaxed);
        res
    }

    /// step 2: each child bred from a known parent (a mutation, a crossover — the better parent —, a seed) credits what its breeding used:
    /// a try, and a success when it beat the parent — in task order, so the same seed learns the same on any thread count
    fn credit(&mut self, tasks: &[Task], parents: &[Genome], res: &[Ev], logs: &[Vec<u32>]) {
        let ft = unsafe { &*self.br.ft };
        let mut pf: HashMap<usize, f64> = HashMap::new();
        let ng = self.a_genes.len();
        for (k, t) in tasks.iter().enumerate() {
            if !(t.kind == 1 || t.kind == 2 || t.kind == 4) || logs[k].is_empty() {
                continue;
            }
            let mut fp = |i: usize| -> f64 {
                *pf.entry(i).or_insert_with(|| self.memo.get(&sig(&parents[i], ft)).copied().unwrap_or(f64::NAN))
            };
            let a = fp(t.a);
            let p = if t.kind == 2 { py_max_nan(a, fp(t.b)) } else { a };
            if !p.is_finite() {
                continue;
            }
            let win = res[k].f.is_finite() && res[k].f > p + 1e-12;
            for &c in &logs[k] {
                let c = c as usize;
                let arm = if c < 8 {
                    &mut self.a_ops[c]
                } else if c < 8 + ng {
                    &mut self.a_genes[c - 8]
                } else if c - 8 - ng < self.a_leaves.len() {
                    &mut self.a_leaves[c - 8 - ng]
                } else {
                    continue;
                };
                arm.n += 1.0;
                if win {
                    arm.s += 1.0;
                }
            }
        }
        self.reweigh();
    }

    /// the breeder's weights from what was learned: operators × 0.4 … 2.5; genes and bank values ∝ (their rate ÷ the average)^1.5,
    /// within 0.2 … 5, times the screen's prior (1 … 3) fading as their own tries grow
    fn reweigh(&mut self) {
        let r = rel(&self.a_ops, 10.0);
        let mut ow = [1.0f64; 8];
        for k in 0..8 {
            ow[k] = r[k].clamp(0.4, 2.5);
        }
        self.br.opw.set(ow);
        let rg = rel(&self.a_genes, 10.0);
        let pr = |g: usize, n: f64| -> f64 {
            let p = 1.0 + 2.0 * self.prior.get(g).copied().unwrap_or(0.0).clamp(0.0, 1.0);
            p.powf(20.0 / (20.0 + n))
        };
        let mut cum = Vec::with_capacity(self.br.cat.usable.len());
        let mut acc = 0.0;
        for &g in &self.br.cat.usable {
            let g = g as usize;
            acc += rg[g].clamp(0.2, 5.0).powf(1.5) * pr(g, self.a_genes[g].n);
            cum.push(acc);
        }
        *self.br.gcum.borrow_mut() = cum;
        let ft = unsafe { &mut *self.br.ft };
        if !self.a_leaves.is_empty() {
            let rl = rel(&self.a_leaves, 10.0);
            for c in 0..4 {
                let mut cum = Vec::with_capacity(ft.bank.by[c].len());
                let mut acc = 0.0;
                for &b in &ft.bank.by[c] {
                    let b = b as usize;
                    acc += rl[b].clamp(0.2, 5.0).powf(1.5) * pr(ft.bank.gene[b] as usize, self.a_leaves[b].n);
                    cum.push(acc);
                }
                ft.lcum[c] = cum;
            }
        }
    }

    /// into the hall of fame (the best 200 – 400 different quants: those run now, with their rows) and the run's best
    fn keep(&mut self, e: &Ev, where_: i64) {
        let g = match &e.g {
            Some(g) => g,
            None => return,
        };
        let f = e.f;
        if !f.is_finite() {
            return;
        }
        if e.fresh {
            // with the validation stretch the hall ranks by the training fitness less the stretch's shortfall (Ev.hv). The row itself is
            // worked out at the end for every hall quant (full_rows), so none is held while searching
            let f = e.hv;
            let old = self.hall.get(&e.sig).map(|x| x.0);
            if old.map_or(true, |o| f > o) {
                self.hall.insert(e.sig, (f, g.clone(), Vec::new(), where_));
                if self.hall.len() > 400 {
                    let mut v: Vec<(u64, f64)> = self.hall.iter().filter(|(_, x)| x.3 != -1).map(|(k, x)| (*k, x.0)).collect();
                    v.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal).then(a.0.cmp(&b.0)));
                    for (k, _) in v.into_iter().take(200) {
                        self.hall.remove(&k);
                    }
                }
            }
        }
        if self.best.as_ref().map_or(true, |b| f > b.0) {
            self.best = Some((f, g.clone()));
            self.c(5).store(f.to_bits() as i64, Ordering::Relaxed);
        }
    }

    /// 2026-12-25 (owner: "small decisions"): from now on a quant stops as soon as it can no longer reach fitness thr — a value below which it
    /// would be dropped anyway (every island full of better ones; a walk far above it), so the search takes the very same way without
    /// working out the rest of a hopeless quant. thr NaN: every quant to its end. A stopped quant's fitness is −∞
    fn race(&mut self, thr: f64) {
        let r = if self.race_on { unsafe { crate::gm::race_at(self.gm, thr) } } else { None };
        for w in self.workers.iter_mut() {
            w.race = r;
        }
    }

    fn tour(&mut self, fs: &[f64]) -> usize {
        let idx = [self.rng.int(fs.len()), self.rng.int(fs.len()), self.rng.int(fs.len())];
        let mut b = idx[0];
        for &i in &idx[1..] {
            if fs[i] > fs[b] {
                b = i;
            }
        }
        b
    }

    fn mark(&mut self) {
        let bf = self.best.as_ref().map_or(f64::NAN, |b| b.0);
        self.timeline.push((self.spent, bf));
    }

    /// 2026-12-25, the stepped search (owner: "take some parameters first, then prepare the next set … small decisions, not one dump"),
    /// steps 1 and 2: from a clean page (the quant's legs and their numbers, no condition of its own) every condition is tried ALONE as the
    /// Entry — the day's conditions, every indicator value at every level, both ways —, then the best are built up one condition at a
    /// time: each of the best quants so far with each condition's best level, first as a filter (AND), then as an exit (OR). Each step only
    /// goes on with what the step before found. → the best quants of every step (the clean islands start from them)
    fn build(&mut self, cap: i64, t_end: std::time::Instant) -> Vec<Genome> {
        let start = self.spent;
        let cat = self.br.cat;
        if cat.ncases != 1 || !self.br.sok(0) || cap < 2_000 {
            return Vec::new();
        }
        let mut clean = self.base.clone();
        clean.conds[0] = None;
        if self.br.sok(1) {
            clean.conds[1] = None;
        }
        let with = |g: &Genome, sl: usize, t: &GTerm, join: u8| -> Genome {
            let mut g = g.clone();
            match g.conds[sl].as_mut() {
                Some(c) => {
                    c.terms.push(t.clone());
                    c.joins.push(join);
                }
                None => g.conds[sl] = Some(GCond { terms: vec![t.clone()], joins: Vec::new() }),
            }
            g
        };
        // 1 · every condition alone
        let mut terms: Vec<GTerm> = Vec::new();
        let genes: Vec<u32> = cat.usable.iter().copied().filter(|&g| self.br.fok(0) || !self.br.fgene.get(g as usize).copied().unwrap_or(false)).collect();
        let all: usize = genes.iter().map(|&g| 2 * cat.nlev[g as usize].max(1) as usize).sum();
        let step = (all as i64 / (cap / 4).max(1) + 1) as usize;
        for &gi in &genes {
            for op in 0..2u8 {
                for lv in (0..cat.nlev[gi as usize].max(1) as usize).step_by(step) {
                    terms.push(GTerm { kind: 1, id: gi, op, lv: lv as u8 });
                }
            }
        }
        for (tid, ftid, _, _) in &cat.own[0] {
            terms.push(GTerm { kind: 0, id: *tid, op: 0, lv: 0 });
            if *ftid >= 0 {
                terms.push(GTerm { kind: 0, id: *ftid as u32, op: 0, lv: 0 });
            }
        }
        for &t in &cat.time[0] {
            terms.push(GTerm { kind: 0, id: t, op: 0, lv: 0 });
        }
        let singles: Vec<Genome> = terms.iter().map(|t| with(&clean, 0, t, 0)).collect();
        let f1 = self.batch(&singles, 200, t_end);
        // each condition's best level (a gene and its way): what the next steps add
        let mut best: HashMap<(u8, u32, u8), (f64, usize)> = HashMap::new();
        for (k, t) in terms.iter().enumerate() {
            let f = if f1[k].is_finite() { f1[k] } else { -99.0 };
            let e = best.entry((t.kind, t.id, t.op)).or_insert((f, k));
            if f > e.0 {
                *e = (f, k);
            }
        }
        let mut adds: Vec<(f64, usize)> = best.into_values().collect();
        adds.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal).then(a.1.cmp(&b.1)));
        if self.learn {
            // (what the scout found is what the later breeding tries more: the same prior the screen gives)
            let (lo, hi) = (adds.iter().map(|x| x.0).filter(|&f| f > -5.0).fold(f64::INFINITY, f64::min), adds.first().map_or(0.0, |x| x.0));
            for &(f, k) in &adds {
                let t = &terms[k];
                if t.kind == 1 && f > -5.0 && hi > lo && (t.id as usize) < self.prior.len() {
                    let p = &mut self.prior[t.id as usize];
                    *p = py_max(*p, 0.7 * (f - lo) / (hi - lo));
                }
            }
            self.reweigh();
        }
        let mut pool: Vec<(f64, Genome, u32)> = Vec::new(); // (score, quant, the condition it began with)
        for &(f, k) in &adds {
            if f > -5.0 {
                pool.push((f, singles[k].clone(), terms[k].id));
            }
        }
        // 2 · built up, one condition at a time
        let ends = if self.br.sok(1) && !cat.time[1].is_empty() { 6 } else { 4 };
        let mut out: Vec<(f64, Genome)> = Vec::new();
        let mut beam: Vec<(f64, Genome, u32)> = Self::pick(pool, 48, 4);
        for d in 0..ends {
            if beam.is_empty() || self.stopped() || std::time::Instant::now() >= t_end {
                break;
            }
            out.extend(beam.iter().map(|x| (x.0, x.1.clone())));
            let left = cap - (self.spent - start);
            let room = left / (ends - d) as i64;
            if room < 200 {
                break;
            }
            let exit = self.br.sok(1) && (d == 1 || d == 3);
            let nb = beam.len().min((room / 100).max(4) as usize);
            let na = adds.len().min((room / nb as i64).max(1) as usize);
            let mut kids: Vec<Genome> = Vec::new();
            let mut from: Vec<u32> = Vec::new();
            for b in &beam[..nb] {
                for &(_, k) in &adds[..na] {
                    let t = &terms[k];
                    let sl = if exit { 1 } else { 0 };
                    if exit && t.kind == 0 {
                        continue; // (a term of the Entry: not one of the Exit's)
                    }
                    if exit && !self.br.fok(1) && self.br.fgene.get(t.id as usize).copied().unwrap_or(false) {
                        continue;
                    }
                    if b.1.conds[sl].as_ref().map_or(false, |c| c.terms.iter().any(|x| x.kind == t.kind && x.id == t.id && x.op == t.op)) {
                        continue;
                    }
                    let g = with(&b.1, sl, t, if exit { 1 } else { 0 });
                    if self.br.ok(&g) {
                        kids.push(g);
                        from.push(b.2);
                    }
                }
            }
            if self.err != 0 || kids.is_empty() {
                break;
            }
            let f = self.batch(&kids, 201 + d as i64, t_end);
            let mut nx: Vec<(f64, Genome, u32)> = kids.into_iter().zip(f).zip(from).filter(|((_, f), _)| f.is_finite() && *f > -5.0).map(|((g, f), b)| (f, g, b)).collect();
            nx.extend(beam.into_iter()); // (a quant that no addition helps stays as it is)
            beam = Self::pick(nx, 48, 6);
        }
        out.extend(beam.into_iter().map(|x| (x.0, x.1)));
        out.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
        let ft = unsafe { &*self.br.ft };
        let mut seen = HashSet::new();
        out.retain(|x| seen.insert(sig(&x.1, ft)));
        out.into_iter().map(|x| x.1).collect()
    }

    /// the best n, at most `per` that began with the same condition
    fn pick(mut v: Vec<(f64, Genome, u32)>, n: usize, per: usize) -> Vec<(f64, Genome, u32)> {
        v.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
        let mut cnt: HashMap<u32, usize> = HashMap::new();
        let mut out = Vec::new();
        for x in v {
            let c = cnt.entry(x.2).or_insert(0);
            if *c < per {
                *c += 1;
                out.push(x);
                if out.len() >= n {
                    break;
                }
            }
        }
        out
    }

    /// these quants run as they are → their scores (NaN: refused or too few trades), the good ones into the hall
    fn batch(&mut self, gs: &[Genome], where_: i64, t_end: std::time::Instant) -> Vec<f64> {
        let mut out = Vec::with_capacity(gs.len());
        self.race(f64::NAN);
        for ch in gs.chunks(2048) {
            if self.stopped() || std::time::Instant::now() >= t_end {
                break;
            }
            let tasks: Vec<Task> = (0..ch.len()).map(|k| Task { kind: 0, seed: 0, a: k, b: 0, n_ops: 0, small: false }).collect();
            let res = self.run(&tasks, ch);
            for e in &res {
                out.push(e.f);
                self.seen.insert(e.sig);
                self.keep(e, where_);
            }
            self.c(4).store(self.seen.len() as i64, Ordering::Relaxed);
            self.mark();
        }
        out.resize(gs.len(), f64::NAN);
        out
    }

    /// the hall's best n of different shapes, best first
    fn tops(&self, n: usize) -> Vec<(u64, f64, Genome)> {
        let mut all: Vec<(f64, u64)> = self.hall.iter().filter(|(_, x)| x.3 != -1).map(|(k, x)| (x.0, *k)).collect();
        all.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal).then(a.1.cmp(&b.1)));
        let ft = unsafe { &*self.br.ft };
        let mut used = HashSet::new();
        let mut out = Vec::new();
        for (f, k) in all {
            let g = &self.hall[&k].1;
            if used.insert(shape(g, ft)) {
                out.push((k, f, g.clone()));
                if out.len() >= n {
                    break;
                }
            }
        }
        out
    }

    /// step 4, what does not earn its place goes: each of the best quants without each of its conditions, the best removal taken while the
    /// score does not fall — again until every condition left is needed
    fn trim(&mut self, n: usize, t_end: std::time::Instant) {
        let mut cur: Vec<(f64, Genome)> = self.tops(n).into_iter().map(|x| (*self.memo.get(&sig(&x.2, unsafe { &*self.br.ft })).unwrap_or(&x.1), x.2)).collect();
        for _ in 0..12 {
            let (mut kids, mut of) = (Vec::new(), Vec::new());
            for (i, (_, g)) in cur.iter().enumerate() {
                for sl in 0..g.conds.len() {
                    let nt = g.conds[sl].as_ref().map_or(0, |c| c.terms.len());
                    if !self.br.sok(sl) || nt == 0 || (sl % 2 == 0 && nt <= 1) {
                        continue;
                    }
                    for ti in 0..nt {
                        let mut h = g.clone();
                        let c = h.conds[sl].as_mut().unwrap();
                        c.terms.remove(ti);
                        if !c.joins.is_empty() {
                            c.joins.remove(ti.saturating_sub(1));
                        }
                        if c.terms.is_empty() {
                            h.conds[sl] = None;
                        }
                        kids.push(h);
                        of.push(i);
                    }
                }
            }
            if kids.is_empty() || self.stopped() || std::time::Instant::now() >= t_end {
                return;
            }
            let f = self.batch(&kids, 300, t_end);
            let mut nx: HashMap<usize, (f64, usize)> = HashMap::new();
            for (k, &i) in of.iter().enumerate() {
                if f[k].is_finite() && f[k] >= cur[i].0 && nx.get(&i).map_or(true, |x| f[k] > x.0) {
                    nx.insert(i, (f[k], k));
                }
            }
            if nx.is_empty() {
                return;
            }
            let mut nv: Vec<(f64, usize)> = nx.into_values().collect();
            nv.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal).then(a.1.cmp(&b.1)));
            cur = nv.into_iter().map(|(f, k)| (f, kids[k].clone())).collect();
        }
    }

    /// step 5, its neighbours must work too: every level and every leg number of the best quants one step up and one step down. A quant whose
    /// neighbours do much worse stands on a lucky number: it pays half of the difference
    fn plateau(&mut self, n: usize, t_end: std::time::Instant) {
        let top = self.tops(n);
        let ft = unsafe { &*self.br.ft };
        let (mut kids, mut of) = (Vec::new(), Vec::new());
        for (i, (_, _, g)) in top.iter().enumerate() {
            for sl in 0..g.conds.len() {
                for ti in 0..g.conds[sl].as_ref().map_or(0, |c| c.terms.len()) {
                    let t = &g.conds[sl].as_ref().unwrap().terms[ti];
                    if t.kind == 0 {
                        continue;
                    }
                    let nl = if t.kind == 1 { self.br.cat.nlev[t.id as usize] as usize } else { ft.f[t.id as usize].lv.len() };
                    for d in [-1i64, 1] {
                        let v = t.lv as i64 + d;
                        if v >= 0 && (v as usize) < nl {
                            let mut h = g.clone();
                            h.conds[sl].as_mut().unwrap().terms[ti].lv = v as u8;
                            kids.push(h);
                            of.push(i);
                        }
                    }
                }
            }
            for k in 0..g.knobs.len() {
                for d in [-1i64, 1] {
                    let v = g.knobs[k] as i64 + d;
                    if v >= 0 && (v as usize) < self.br.vals[k].len() {
                        let mut h = g.clone();
                        h.knobs[k] = v as usize;
                        if self.br.ok(&h) {
                            kids.push(h);
                            of.push(i);
                        }
                    }
                }
            }
        }
        let f = self.batch(&kids, 400, t_end);
        if self.stopped() || self.err != 0 {
            return;
        }
        let ft = unsafe { &*self.br.ft };
        for (i, (k, hv, g)) in top.iter().enumerate() {
            let me = *self.memo.get(&sig(g, ft)).unwrap_or(hv);
            // (a neighbour equal to the quant — a level its trades never meet — says nothing: left out)
            let nb: Vec<f64> = of.iter().zip(&f).filter(|(o, x)| **o == i && **x != me).map(|(_, &x)| if x.is_finite() { py_max(x, me - 1.0) } else { me - 1.0 }).collect();
            if !nb.is_empty() {
                let m = nb.iter().sum::<f64>() / nb.len() as f64;
                self.pens.insert(*k, 0.5 * py_max(0.0, me - m));
            }
        }
    }

    fn explore(&mut self, cap: i64, t_end: std::time::Instant, clean: Vec<Genome>) {
        let start = self.spent;
        let k = if cap >= 20_000 { 4 } else { 2 };
        let nc = if clean.is_empty() { 0 } else { k / 2 }; // (the last nc islands: built from a clean page, never from the quant's own conditions)
        let p = ((cap as f64 / k as f64 / 60.0) as usize).clamp(24, 600);
        let mut isl: Vec<(Vec<(f64, Genome, u64)>, usize, usize, f64)> = Vec::new(); // (population, heat, stuck, best)
        let base = vec![self.base.clone()];
        for j in 0..k {
            if j >= k - nc {
                let mine: Vec<Genome> = clean.iter().skip(j - (k - nc)).step_by(nc).take(2 * p / 3).cloned().collect();
                let mut tasks: Vec<Task> = (0..mine.len()).map(|a| Task { kind: 0, seed: 0, a, b: 0, n_ops: 0, small: false }).collect();
                while tasks.len() < p {
                    tasks.push(Task { kind: 3, seed: self.rng.u64(), a: 0, b: 0, n_ops: 0, small: false });
                }
                let res = self.run(&tasks, &mine);
                let mut pop: Vec<(f64, Genome, u64)> = Vec::new();
                for e in &res {
                    if e.f.is_finite() {
                        pop.push((e.f, e.g.clone().unwrap(), e.sig));
                        self.keep(e, j as i64);
                    }
                }
                pop.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
                let b = pop.first().map_or(-9.0, |x| x.0);
                isl.push((pop, 1, 0, b));
                if self.stopped() {
                    return;
                }
                continue;
            }
            let mut tasks = vec![Task { kind: 0, seed: self.rng.u64(), a: 0, b: 0, n_ops: 0, small: false }];
            let ns = self.br.seeds.len().min(p / 4);
            for q in 0..ns {
                let b = (q + j * ns) % self.br.seeds.len(); // (each island its own share of the screen's best filters)
                tasks.push(Task { kind: 4, seed: 0, a: 0, b, n_ops: 0, small: false });
            }
            for _ in 0..p / 2 {
                let n_ops = self.rng.range(1, 4);
                tasks.push(Task { kind: 1, seed: self.rng.u64(), a: 0, b: 0, n_ops, small: false });
            }
            while tasks.len() < p {
                tasks.push(Task { kind: 3, seed: self.rng.u64(), a: 0, b: 0, n_ops: 0, small: false });
            }
            let res = self.run(&tasks, &base);
            let mut pop = Vec::new();
            for e in &res {
                if e.f.is_finite() {
                    pop.push((e.f, e.g.clone().unwrap(), e.sig));
                    self.keep(e, j as i64);
                }
            }
            pop.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
            pop.truncate(p);
            let b = pop.first().map_or(-9.0, |x| x.0);
            isl.push((pop, 1, 0, b));
            if self.stopped() {
                return;
            }
        }
        let mut gen = 0usize;
        while self.spent - start < cap && std::time::Instant::now() < t_end && !self.stopped() {
            gen += 1;
            self.gens += 1;
            self.c(1).store(self.gens, Ordering::Relaxed);
            let mut tasks = Vec::new();
            let mut owner = Vec::new();
            let mut parents: Vec<Genome> = Vec::new();
            for j in 0..isl.len() {
                let (heat, stuck) = (isl[j].1, isl[j].2);
                if isl[j].0.len() < 2 {
                    for _ in 0..p {
                        tasks.push(Task { kind: 3, seed: self.rng.u64(), a: 0, b: 0, n_ops: 0, small: false });
                        owner.push(j);
                    }
                    continue;
                }
                let fs: Vec<f64> = isl[j].0.iter().map(|x| x.0).collect();
                let pidx = parents.len();
                parents.extend(isl[j].0.iter().map(|x| x.1.clone()));
                let imm = (0.05 + 0.04 * stuck as f64).min(0.3);
                for _ in 0..p {
                    if self.rng.f64() < imm {
                        tasks.push(Task { kind: 3, seed: self.rng.u64(), a: 0, b: 0, n_ops: 0, small: false });
                    } else {
                        let a = pidx + self.tour(&fs);
                        if self.rng.f64() < 0.35 {
                            let b = pidx + self.tour(&fs);
                            let n_ops = self.rng.range(0, heat + 1);
                            tasks.push(Task { kind: 2, seed: self.rng.u64(), a, b, n_ops, small: false });
                        } else {
                            let n_ops = self.rng.range(1, heat + 2);
                            tasks.push(Task { kind: 1, seed: self.rng.u64(), a, b: 0, n_ops, small: false });
                        }
                    }
                    owner.push(j);
                }
            }
            let parents_all = if parents.is_empty() { base.clone() } else { parents };
            let full = isl.iter().all(|it| it.0.len() >= p);
            self.race(if full { isl.iter().map(|it| it.0.iter().fold(f64::INFINITY, |a, x| a.min(x.0))).fold(f64::INFINITY, f64::min) } else { f64::NAN });
            let res = self.run(&tasks, &parents_all);
            for (j, e) in owner.iter().zip(res.iter()) {
                if !e.f.is_finite() || self.seen.contains(&e.sig) {
                    if e.f == f64::NEG_INFINITY {
                        self.seen.insert(e.sig); // (tried, stopped early)
                    }
                    continue;
                }
                self.seen.insert(e.sig);
                isl[*j].0.push((e.f, e.g.clone().unwrap(), e.sig));
                self.keep(e, *j as i64);
            }
            self.c(4).store(self.seen.len() as i64, Ordering::Relaxed);
            for it in isl.iter_mut() {
                it.0.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
                let mut seen = HashSet::new();
                let mut uniq = Vec::new();
                for x in it.0.drain(..) {
                    if seen.insert(x.2) {
                        uniq.push(x);
                    }
                    if uniq.len() >= p {
                        break;
                    }
                }
                it.0 = uniq;
                let b = it.0.first().map_or(-9.0, |x| x.0);
                if b > it.3 + 1e-4 {
                    it.3 = b;
                    it.2 = 0;
                    it.1 = 1;
                } else {
                    it.2 += 1;
                    it.1 = (it.1 + if it.2 % 2 == 0 { 1 } else { 0 }).min(5);
                }
            }
            if gen % 5 == 0 && isl.len() > 1 {
                let n = isl.len();
                let movers: Vec<Option<(f64, Genome, u64)>> = isl.iter().map(|it| it.0.first().cloned()).collect();
                // (the clean islands exchange only among themselves until two thirds of the exploring is done: the quant's own family is
                // ahead at first and would take them over)
                let apart = nc > 0 && 3 * (self.spent - start) < 2 * cap;
                for (j, m) in movers.into_iter().enumerate() {
                    if let Some(m) = m {
                        let to = if !apart { (j + 1) % n } else if j < n - nc { (j + 1) % (n - nc) } else { n - nc + (j - (n - nc) + 1) % nc };
                        isl[to].0.push(m);
                    }
                }
            }
            self.mark();
        }
    }

    fn refine(&mut self, cap: i64, t_end: std::time::Instant, m: usize) {
        let start = self.spent;
        let mut all: Vec<(f64, u64, Genome)> = self.hall.iter().map(|(k, x)| (x.0, *k, x.1.clone())).collect();
        all.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal).then(a.1.cmp(&b.1))); // (ties: by the genome's hash — never the map's order)
        let mut seeds = Vec::new();
        let mut used = HashSet::new();
        for (f, _, g) in all {
            if used.insert(shape(&g, unsafe { &*self.br.ft })) {
                seeds.push((f, g));
            }
            if seeds.len() >= 6 {
                break;
            }
        }
        if seeds.is_empty() {
            return;
        }
        // 2026-12-25 (owner: "stepped and threaded"): the walks go side by side, one step each a batch — a step of one walk (m quants) kept
        // only 3 – 5 of 16 cores busy. What a walk that has ended leaves of its share goes to the others
        struct Walk {
            stack: Vec<(f64, Genome)>,
            fails: usize,
            on: bool,
        }
        let mut walks: Vec<Walk> = seeds.into_iter().map(|s| Walk { stack: vec![s], fails: 0, on: true }).collect();
        while self.spent - start < cap && std::time::Instant::now() < t_end && !self.stopped() {
            let live: Vec<usize> = (0..walks.len()).filter(|&w| walks[w].on).collect();
            if live.is_empty() {
                break;
            }
            let mut tasks = Vec::with_capacity(m * live.len());
            let mut parents = Vec::with_capacity(live.len());
            for (i, &w) in live.iter().enumerate() {
                let big = walks[w].fails >= 4;
                parents.push(walks[w].stack.last().unwrap().1.clone());
                for _ in 0..m {
                    let n_ops = if big { self.rng.range(2, 4) } else { 1 };
                    tasks.push(Task { kind: 1, seed: self.rng.u64(), a: i, b: 0, n_ops, small: !big });
                }
            }
            let low = live.iter().map(|&w| walks[w].stack.last().unwrap().0).fold(f64::INFINITY, f64::min);
            self.race(low - 0.02);
            let res = self.run(&tasks, &parents);
            for (i, &w) in live.iter().enumerate() {
                let mut best: Option<(f64, Genome)> = None;
                for e in &res[i * m..(i + 1) * m] {
                    if !e.f.is_finite() {
                        continue;
                    }
                    self.keep(e, 100 + w as i64);
                    if best.as_ref().map_or(true, |b| e.f > b.0) {
                        best = Some((e.f, e.g.clone().unwrap()));
                    }
                }
                let k = &mut walks[w];
                let (f, big) = (k.stack.last().unwrap().0, k.fails >= 4);
                match best {
                    Some(b) if b.0 > f + 0.002 || (big && b.0 > f - 0.02) => {
                        k.stack.push(b);
                        k.fails = 0;
                    }
                    _ => {
                        k.fails += 1;
                        if (k.fails == 2 || k.fails == 6) && k.stack.len() > 1 {
                            k.stack.pop();
                        }
                        k.on = k.fails < 8;
                    }
                }
            }
            self.mark();
        }
    }
}

impl<'a> Search<'a> {
    /// the hall's rows over the whole period, worked out afresh (the search may have run on the ranked days only, and took rows from the
    /// "same output" memo): every quant again with the full day loop and no memo — its fitness must come out the same (it reads the
    /// ranked days only when they were cut), else the search stops (status −10)
    fn full_rows(&mut self) {
        let val = unsafe { val_on(self.gm) };
        if val {
            unsafe { val_end(self.gm) }; // (the hall's fitness: the plain one over the ranked days, as the Python engine's)
        }
        let skip_was = self.gm.omemo.on.swap(false, Ordering::Relaxed); // (computed afresh: never from the memo)
        let items: Vec<(u64, Genome, f64)> = self.hall.iter().map(|(k, x)| (*k, x.1.clone(), x.0)).collect();
        let ft = unsafe { &mut *self.br.ft };
        ft.tick += 1;
        let mut fids = Vec::new();
        for it in &items {
            form_ids(&it.1, &mut fids);
        }
        if let Err(e) = ft.ensure(&fids, self.workers.len()) {
            self.err = e;
            return;
        }
        let gm = self.gm;
        let wd = self.wd;
        let next = AtomicI64::new(0);
        let errv = AtomicI64::new(0);
        let items_r = &items;
        let mut got: Vec<(usize, f64, Vec<f64>)> = Vec::with_capacity(items.len());
        std::thread::scope(|sc| {
            let mut hs = Vec::new();
            for wk in self.workers.iter_mut() {
                wk.nd_cut = 0;
                wk.race = None;
                let (next, errv) = (&next, &errv);
                hs.push(sc.spawn(move || {
                    let mut out = Vec::new();
                    let mut buf = Vec::with_capacity(wd);
                    loop {
                        let j = next.fetch_add(1, Ordering::Relaxed) as usize;
                        if j >= items_r.len() || errv.load(Ordering::Relaxed) != 0 {
                            return out;
                        }
                        match unsafe { eval_one(gm, wk, &items_r[j].1, &mut buf) } {
                            Ok((1, f)) => out.push((j, f, buf.clone())),
                            Ok(_) => out.push((j, f64::NAN, Vec::new())),
                            Err(e) => {
                                let _ = errv.compare_exchange(0, e as i64, Ordering::SeqCst, Ordering::SeqCst);
                                return out;
                            }
                        }
                    }
                }));
            }
            for h in hs {
                match h.join() {
                    Ok(v) => got.extend(v),
                    Err(_) => {
                        let _ = errv.compare_exchange(0, -9, Ordering::SeqCst, Ordering::SeqCst);
                    }
                }
            }
        });
        self.gm.omemo.on.store(skip_was, Ordering::Relaxed);
        if errv.load(Ordering::SeqCst) != 0 {
            self.err = errv.load(Ordering::SeqCst) as i32;
            return;
        }
        let tr_f: HashMap<usize, f64> = items.iter().enumerate().filter_map(|(j, it)| self.memo.get(&it.0).map(|&f| (j, f))).collect();
        for (j, f, row) in got {
            let (k, _, f0) = &items[j];
            if !val && f.to_bits() != f0.to_bits() {
                self.err = -10;
                return;
            }
            if let Some(x) = self.hall.get_mut(k) {
                x.2 = row;
                if val {
                    // (the pass-all score: what it lacked on the validation stretch stays with it)
                    x.0 = if self.gm.fit.strong.is_some() { f - py_max(0.0, tr_f.get(&j).map_or(0.0, |t| t - f0)) } else { f };
                }
                x.0 -= self.pens.get(k).copied().unwrap_or(0.0);
            }
        }
    }
}

fn encode(g: &Genome, e: &mut Vec<i64>) {
    e.clear();
    e.extend(g.knobs.iter().map(|&k| k as i64));
    for c in &g.conds {
        match c {
            None => e.push(0),
            Some(c) => {
                e.push(c.terms.len() as i64);
                for t in &c.terms {
                    e.extend([t.kind as i64, t.id as i64, t.op as i64, t.lv as i64]);
                }
                e.extend(c.joins.iter().map(|&j| j as i64));
            }
        }
    }
}

/// the search's journal (owner 2026-12-05, pause): every quant run (signature, fitness, hall value) + every formula's levels — what a replay
/// had not reached yet is kept too. Written when the search ends (paused or finished: a pause during the final steps carries on from it)
unsafe fn write_journal(s: &Search, gm: &Gm, jkey: &[u64; 5]) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::new();
    out.extend_from_slice(&JMAGIC.to_le_bytes());
    for k in jkey.iter() {
        out.extend_from_slice(&k.to_le_bytes());
    }
    let have: HashSet<u64> = s.jr.iter().map(|x| x.0).collect();
    let rest: Vec<(u64, f64, f64)> = s.rc.iter().filter(|(k, _)| !have.contains(k)).map(|(k, v)| (*k, v.0, v.1)).collect();
    out.extend_from_slice(&((s.jr.len() + rest.len()) as u64).to_le_bytes());
    for &(sg, f, hv) in s.jr.iter().chain(rest.iter()) {
        out.extend_from_slice(&sg.to_le_bytes());
        out.extend_from_slice(&f.to_bits().to_le_bytes());
        out.extend_from_slice(&hv.to_bits().to_le_bytes());
    }
    let ft = &*gm.ft.get();
    let mut lv_out = Vec::new();
    ft.levels_out(&mut lv_out);
    let held: HashSet<u64> = ft.f.iter().filter(|e| !e.lv.is_empty()).map(|e| e.h).collect();
    let more: Vec<(&u64, &(bool, Vec<f64>))> = s.flv.iter().filter(|(h, _)| !held.contains(h)).collect();
    let n0 = u64::from_le_bytes(lv_out[..8].try_into().unwrap());
    out.extend_from_slice(&(n0 + more.len() as u64).to_le_bytes());
    out.extend_from_slice(&lv_out[8..]);
    for (h, (dead, lv)) in more {
        out.extend_from_slice(&h.to_le_bytes());
        out.extend_from_slice(&(*dead as u64).to_le_bytes());
        out.extend_from_slice(&(lv.len() as u64).to_le_bytes());
        for x in lv {
            out.extend_from_slice(&x.to_bits().to_le_bytes());
        }
    }
    out
}

/// the search: cat / tr = the catalogue (gmplan.py), base = the owner's quant as a genome; par = [budget, seed, explore share, refine share,
/// explore seconds, refine seconds, threads, refine width, the ranked days' end (0: every day)]; ctr (read by Python while it runs) = [spent, generations, phase, stop (Python
/// sets it), seen, best fitness bits, timeline points, hall size]; out: the hall, best first (≤ hall_cap genomes flat + offsets, rows,
/// fits, where: −1 the owner's quant · 0 … islands · 100 + k the k-th refine walk) and the timeline (spent, best) pairs
#[no_mangle]
pub unsafe extern "C" fn lc_gm_search(h: *const Gm, cat: *const i64, ncat: usize, tr: *const f64, ntr: usize, base: *const i64, nbase: usize,
                                      par: *const f64, ctr: *mut i64, hall_g: *mut i64, hall_gcap: usize, hall_off: *mut i64, hall_rows: *mut f64,
                                      hall_fit: *mut f64, hall_where: *mut i64, hall_cap: usize, tl: *mut f64, tl_cap: usize) -> i32 {
    let gm = &*h;
    let sw = &*gm.sw;
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<i32, i32> {
        let cat = read_cat(slice::from_raw_parts(cat, ncat), slice::from_raw_parts(tr, ntr))?;
        let base = decode(slice::from_raw_parts(base, nbase), gm.nk, gm.nslot)?;
        let p = slice::from_raw_parts(par, 11);
        let learn = p[9] != 0.0; // round 67 step 2 / 3 (0: round 66's search)
        let (budget, seed, sh_e, sh_r) = (p[0] as i64, p[1] as u64, p[2], p[3]);
        let (sec_e, sec_r, threads, m) = (p[4], p[5], (p[6] as usize).max(1), (p[7] as usize).max(8));
        let wd = sw.width + gm.fit.extra(); // (+ the correlation when the non-correlated finder runs)
        let mut s = Search {
            gm,
            br: Br {
                cat: &cat,
                vals: &sw.vals,
                ft: gm.ft.get(),
                log: RefCell::new(Vec::new()),
                opw: Cell::new([1.0; 8]),
                gcum: RefCell::new(Vec::new()),
                seeds: if learn { (*gm.prior.get()).seeds.clone() } else { Vec::new() },
                fside: gm.fside.load(Ordering::Relaxed),
                scope: gm.scope.load(Ordering::Relaxed),
                fgene: (*gm.fgene.get()).clone(),
            },
            base: base.clone(),
            rng: Rng::new(seed),
            workers: (0..threads).map(|_| Worker::new(sw)).collect(),
            hall: HashMap::new(),
            best: None,
            seen: HashSet::new(),
            memo: HashMap::new(),
            spent: 0,
            gens: 0,
            timeline: Vec::new(),
            ctr,
            err: 0,
            wd,
            race_on: std::env::var("LENS_GM_RACE").map_or(true, |x| x != "0"),
            learn,
            pens: HashMap::new(),
            a_ops: [Arm::default(); 8],
            a_genes: vec![Arm::default(); cat.nlev.len()],
            a_leaves: vec![Arm::default(); (*gm.ft.get()).bank.ptrs.len()],
            prior: (*gm.prior.get()).gene.clone(),
            rc: HashMap::new(),
            flv: HashMap::new(),
            jr: Vec::new(),
        };
        // a paused search carried on (owner 2026-12-05): its journal, if it was written by this very search (the same seed, budget, catalogue
        // and quant) — the search replays from the start, every quant it ran then taken from the journal, and goes on from where it paused
        let jkey = [seed, budget as u64, gm.nk as u64, ncat as u64, nbase as u64 | (gm.fit.t_cap as u64) << 32];
        if gm.fit.t_cap > 0.0 && std::env::var("LENS_GM_CAPSTOP").map_or(true, |x| x != "0") {
            let days = (*gm.sw).spec[1] as i32;
            for w in s.workers.iter_mut() {
                w.tcap = Some((gm.fit.t_cap as usize, days)); // (LENS_GM_CAPSTOP=0: worked out to the end, the same result)
            }
        }
        (*gm.journal.get()).clear();
        if let Some((rc, flv)) = read_journal(&*gm.replay.get(), &jkey) {
            s.rc = rc;
            s.flv = flv;
        }
        if learn {
            s.reweigh();
        }
        (*gm.ft.get()).begin();
        let cut = p[8] as i64; // > 0: the search reads only the ranked days (the day loop stops at this day)
        for w in s.workers.iter_mut() {
            w.full = true;
            w.nd_cut = cut;
        }
        val_end(gm);
        if cut > 0 && p[10] != 0.0 {
            if let Err(e) = val_begin(gm, &mut s.workers[0], &base) {
                return Err(e);
            }
        }
        // the owner's quant itself
        let res = s.run(&[Task { kind: 0, seed: 0, a: 0, b: 0, n_ops: 0, small: false }], &[base.clone()]);
        s.keep(&res[0], -1);
        let t0 = std::time::Instant::now();
        s.c(2).store(1, Ordering::Relaxed);
        let steps = gm.fit.strong.as_ref().map_or(0, |x| x.steps);
        let e_end = t0 + std::time::Duration::from_secs_f64(sec_e.max(1.0));
        let cap_e = (budget as f64 * sh_e) as i64;
        let clean = if steps & 1 != 0 { s.build(cap_e * 2 / 5, e_end) } else { Vec::new() };
        // (without the build-up step the budget is passed as it always was: one quant fewer changes the islands' size and so every path)
        let cap_x = if steps & 1 != 0 { cap_e - s.spent } else { cap_e };
        s.explore(cap_x, e_end, clean);
        s.c(2).store(2, Ordering::Relaxed);
        let t1 = std::time::Instant::now();
        let cap_r = (budget as f64 * (sh_e + sh_r)) as i64 - s.spent;
        if cap_r > 0 && !s.stopped() {
            let r_end = t1 + std::time::Duration::from_secs_f64(sec_r.max(1.0));
            if steps & 2 != 0 {
                s.trim(60, r_end); // (the best first freed of what they do not need, then refined, then once more)
            }
            let cap_r = (budget as f64 * (sh_e + sh_r)) as i64 - s.spent;
            s.refine(cap_r - if steps & 6 != 0 { cap_r / 10 } else { 0 }, r_end, m);
            if steps & 2 != 0 && !s.stopped() {
                s.trim(60, r_end);
            }
            if steps & 4 != 0 && !s.stopped() {
                s.plateau(100, r_end);
            }
        }
        if s.err == 0 {
            *gm.journal.get() = write_journal(&s, gm, &jkey);
        }
        if s.err == 0 && s.c(3).load(Ordering::Relaxed) == 2 {
            s.c(0).store(s.spent, Ordering::Relaxed); // paused: the journal is out (lc_gm_journal); the next search replays it
            return Ok(-20);
        }
        if s.err == 0 {
            s.full_rows(); // the hall over every day, without the memo: each fitness must come out the same
        }
        s.c(2).store(3, Ordering::Relaxed);
        if s.err != 0 {
            return Err(s.err);
        }
        let mut v: Vec<(&u64, &(f64, Genome, Vec<f64>, i64))> = s.hall.iter().collect();
        v.sort_by(|a, b| b.1 .0.partial_cmp(&a.1 .0).unwrap_or(std::cmp::Ordering::Equal).then(a.0.cmp(b.0)));
        let v: Vec<&(f64, Genome, Vec<f64>, i64)> = v.into_iter().map(|x| x.1).collect();
        let mut off = 0usize;
        let mut n = 0usize;
        *hall_off = 0;
        let mut e = Vec::new();
        for x in v.into_iter().take(hall_cap) {
            encode(&x.1, &mut e);
            if off + e.len() > hall_gcap {
                return Err(-8); // (the hall's buffer too small — never drop a quant quietly)
            }
            std::ptr::copy_nonoverlapping(e.as_ptr(), hall_g.add(off), e.len());
            off += e.len();
            *hall_off.add(n + 1) = off as i64;
            std::ptr::copy_nonoverlapping(x.2.as_ptr(), hall_rows.add(n * wd), wd.min(x.2.len()));
            *hall_fit.add(n) = x.0;
            *hall_where.add(n) = x.3;
            n += 1;
        }
        s.c(7).store(n as i64, Ordering::Relaxed);
        let step = (s.timeline.len() / tl_cap.max(1)).max(1);
        let mut q = 0usize;
        for (k, &(sp, bf)) in s.timeline.iter().enumerate() {
            if k % step == 0 && q < tl_cap {
                *tl.add(2 * q) = sp as f64;
                *tl.add(2 * q + 1) = bf;
                q += 1;
            }
        }
        s.c(6).store(q as i64, Ordering::Relaxed);
        s.c(1).store(s.gens, Ordering::Relaxed);
        Ok(0)
    }));
    val_end(gm); // (however it ended: the evaluator back to the plain fitness)
    match r {
        Ok(Ok(v)) => v,
        Ok(Err(e)) => e,
        Err(_) => -9,
    }
}
