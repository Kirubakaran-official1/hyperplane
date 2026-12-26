//! Round 67 (the next-gen genetic mutation): formulas the search builds — expression trees over the bank's values (each a float64 array
//! of every minute: an indicator's output or a ready-made formula, worked out once in Python) and round numbers, with + − × ÷.
//!
//! The values are exactly what the Python engine works out for the same Math item (sim.Run.operand): each operation element by element in
//! float64, in the tree's own order (the Math item is written fully bracketed, so its tree is this one), x ÷ y = NaN where y is 0 (numpy's
//! `np.where(y != 0, x / y, nan)`: a NaN divisor gives NaN, −0 counts as 0); a number is the same number at every minute. Rust never fuses
//! a × b + c, so every result is the correctly rounded IEEE value numpy gives.
//!
//! The search's formula table (FormTab): formulas are made only while breeding, on the search's main thread in task order, so their ids are
//! the same on any thread count; their values are worked out on the threads after each generation (a pure function of the formula), turned
//! into levels (round numbers at the ranked days' 5 … 95 % points) and one byte a minute like a gene's (the levels below the value, equal to
//! one, 255 = NaN) — "above / below level k" is then read exactly. Bytes over the memory cap are let go (the least recently used first) and
//! worked out again when a quant needs them: only the speed depends on the cap, never a number.
//!
//! Units keep the formulas meaningful: every bank value has a class (OSC an oscillator's points, SIDE a side ±1 / a yes-no, PCT a %, RATIO a
//! ratio or a 0–1 position); + and − join values of one class, × gates / signs by a side or weighs by a ratio or a number, ÷ makes a ratio of
//! one class or scales by a ratio (`comb`). x − x, x ÷ x … are refused.

use crate::gmsearch::Rng;
use std::collections::HashMap;
use std::slice;
use std::sync::atomic::{AtomicI64, Ordering};

pub const OSC: u8 = 0;
pub const SIDE: u8 = 1;
pub const PCT: u8 = 2;
pub const RATIO: u8 = 3;
const NUM: u8 = 9;
pub const MAX_LEAVES: usize = 5;
pub const MAX_DEPTH: usize = 3;
const WEIGHTS: [f64; 3] = [0.5, 2.0, 3.0];
/// a level not known yet (a formula made while breeding): UNRES + its rank among RANKS evenly spread points, resolved once worked out
pub const UNRES: u8 = 128;
pub const RANKS: usize = 11;
/// the share of learned choices made uniformly at random all the same (round 67 step 2)
pub const EXPLORE: f64 = 0.25;
const QS: [f64; 5] = [0.1, 0.3, 0.5, 0.7, 0.9]; // (5 levels: fewer ways to fit the noise of the days chosen on)

/// a formula as a postfix program: (kind, value) pairs — kind 0 a bank value (value = its index), 1 a number, 2 an operation
/// (value 0 +, 1 −, 2 ×, 3 ÷)
#[derive(Clone, Debug, PartialEq)]
pub struct Form {
    pub prog: Vec<(u8, f64)>,
}

enum V {
    Num(f64),
    Arr(Vec<f64>),
    Bank(usize),
}

#[inline]
fn op(o: u8, x: f64, y: f64) -> f64 {
    match o {
        0 => x + y,
        1 => x - y,
        2 => x * y,
        _ => {
            if y != 0.0 {
                x / y
            } else {
                f64::NAN
            }
        }
    }
}

#[derive(Clone, Copy)]
enum Src {
    N(f64),
    P(*const f64),
}

#[inline(always)]
fn op_loop<F: Fn(f64, f64) -> f64>(f: F, a: Src, b: Src, out: *mut f64, m: usize) {
    // out may be a's or b's own array (each element read before it is written, as before)
    unsafe {
        match (a, b) {
            (Src::P(x), Src::P(y)) => {
                for i in 0..m {
                    *out.add(i) = f(*x.add(i), *y.add(i));
                }
            }
            (Src::P(x), Src::N(y)) => {
                for i in 0..m {
                    *out.add(i) = f(*x.add(i), y);
                }
            }
            (Src::N(x), Src::P(y)) => {
                for i in 0..m {
                    *out.add(i) = f(x, *y.add(i));
                }
            }
            (Src::N(x), Src::N(y)) => {
                let v = f(x, y);
                for i in 0..m {
                    *out.add(i) = v;
                }
            }
        }
    }
}

fn run_op(o: u8, a: Src, b: Src, out: *mut f64, m: usize) {
    match o {
        0 => op_loop(|x, y| x + y, a, b, out, m),
        1 => op_loop(|x, y| x - y, a, b, out, m),
        2 => op_loop(|x, y| x * y, a, b, out, m),
        _ => op_loop(|x, y| op(3, x, y), a, b, out, m),
    }
}

/// a program's value at every one of m minutes into out (bank: the bank's arrays, each m values)
pub fn eval_prog(prog: &[(u8, f64)], bank: &[*const f64], m: usize, out: &mut Vec<f64>) -> Result<(), i32> {
    let mut st: Vec<V> = Vec::with_capacity(8);
    for &(k, v) in prog {
        match k {
            0 => {
                let i = v as usize;
                if i >= bank.len() {
                    return Err(-3);
                }
                st.push(V::Bank(i));
            }
            1 => st.push(V::Num(v)),
            2 => {
                let b = st.pop().ok_or(-3)?;
                let a = st.pop().ok_or(-3)?;
                let o = v as u8;
                if let (V::Num(x), V::Num(y)) = (&a, &b) {
                    let r = op(o, *x, *y);
                    st.push(V::Num(r));
                    continue;
                }
                // (2026-12-20 profile: ~10 % of the genetic mutation) the operator and each side's kind are chosen once per step, so every
                // minute's loop is plain arithmetic the compiler vectorizes — the same operation on the same numbers, element by element
                let src = |x: &V| -> Src {
                    match x {
                        V::Num(n) => Src::N(*n),
                        V::Arr(a) => Src::P(a.as_ptr()),
                        V::Bank(j) => Src::P(bank[*j]),
                    }
                };
                let r = match (a, b) {
                    (V::Arr(mut x), b2) => {
                        let (pa, pb) = (Src::P(x.as_ptr()), src(&b2));
                        run_op(o, pa, pb, x.as_mut_ptr(), m);
                        x
                    }
                    (a2, V::Arr(mut y)) => {
                        let (pa, pb) = (src(&a2), Src::P(y.as_ptr()));
                        run_op(o, pa, pb, y.as_mut_ptr(), m);
                        y
                    }
                    (a2, b2) => {
                        let mut z = vec![0.0f64; m];
                        run_op(o, src(&a2), src(&b2), z.as_mut_ptr(), m);
                        z
                    }
                };
                st.push(V::Arr(r));
            }
            _ => return Err(-3),
        }
    }
    if st.len() != 1 {
        return Err(-3);
    }
    out.clear();
    match st.pop().unwrap() {
        V::Num(n) => out.resize(m, n),
        V::Arr(a) => out.extend_from_slice(&a[..m]),
        V::Bank(j) => out.extend_from_slice(unsafe { slice::from_raw_parts(bank[j], m) }),
    }
    Ok(())
}

/// 2026-12-25 (owner: "too much time for the math"): one new formula worked out in pieces of PIECE minutes. Whole arrays (three of 10 MB a
/// formula, made and copied) took one core ~4 ms but sixteen cores ~66 ms each — they waited for the memory; a piece stays in the core's
/// own cache. The same operations on the same numbers, element by element (form_unit: every byte and level = the whole-array way)
const PIECE: usize = 2048;

/// eval_prog for the minutes at … at + n (n ≤ PIECE) → the values' place (a register or the bank's own array)
fn eval_piece(prog: &[(u8, f64)], bank: &[*const f64], at: usize, n: usize, regs: &mut [Box<[f64; PIECE]>]) -> Result<*const f64, i32> {
    let mut st = [Src::N(0.0); 16];
    let mut d = 0usize;
    for &(k, v) in prog {
        match k {
            0 | 1 => {
                if d >= regs.len().min(16) || (k == 0 && v as usize >= bank.len()) {
                    return Err(-3);
                }
                st[d] = if k == 1 { Src::N(v) } else { Src::P(unsafe { bank[v as usize].add(at) }) };
                d += 1;
            }
            2 => {
                if d < 2 {
                    return Err(-3);
                }
                let (a, b) = (st[d - 2], st[d - 1]);
                d -= 1;
                st[d - 1] = if let (Src::N(x), Src::N(y)) = (a, b) {
                    Src::N(op(v as u8, x, y))
                } else {
                    let out = regs[d - 1].as_mut_ptr(); // (may be a's own register: each element is read before it is written)
                    run_op(v as u8, a, b, out, n);
                    Src::P(out)
                };
            }
            _ => return Err(-3),
        }
    }
    if d != 1 {
        return Err(-3);
    }
    Ok(match st[0] {
        Src::P(p) => p,
        Src::N(x) => {
            regs[0][..n].fill(x);
            regs[0].as_ptr()
        }
    })
}

/// what a thread keeps between formulas
pub struct Pieces {
    regs: Vec<Box<[f64; PIECE]>>,
    s: Vec<f64>,
}

impl Pieces {
    pub fn new() -> Pieces {
        Pieces { regs: (0..16).map(|_| Box::new([0.0; PIECE])).collect(), s: Vec::with_capacity(1 << 17) }
    }

    /// = levels(values[lo..hi]) of a program: the finite values counted, then every stride-th of them taken (stride from the count: guessed
    /// from the range's length, taken again when the count says another)
    fn levels(&mut self, prog: &[(u8, f64)], bank: &[*const f64], lo: usize, hi: usize) -> Result<Option<Vec<f64>>, i32> {
        let of = |n: usize| ((n + 65_535) / 65_536).max(1);
        let mut stride = of(hi.saturating_sub(lo));
        loop {
            self.s.clear();
            let (mut n, mut at) = (0usize, lo);
            while at < hi {
                let k = PIECE.min(hi - at);
                let v = unsafe { slice::from_raw_parts(eval_piece(prog, bank, at, k, &mut self.regs)?, k) };
                let fin: u64 = v.iter().map(|x| x.is_finite() as u64).sum();
                if fin as usize == k {
                    let mut i = (stride - n % stride) % stride;
                    while i < k {
                        self.s.push(v[i]);
                        i += stride;
                    }
                    n += k;
                } else if fin > 0 {
                    for &x in v {
                        if x.is_finite() {
                            if n % stride == 0 {
                                self.s.push(x);
                            }
                            n += 1;
                        }
                    }
                }
                at += k;
            }
            if n < 50 {
                return Ok(None);
            }
            if of(n) == stride {
                return Ok(levels_of(&mut self.s));
            }
            stride = of(n);
        }
    }

    /// = bucket(values, lv) of a program over m minutes, into out
    fn bucket(&mut self, prog: &[(u8, f64)], bank: &[*const f64], lv: &[f64], out: &mut [u8]) -> Result<(), i32> {
        let mut c = [0u64; PIECE];
        let mut at = 0;
        while at < out.len() {
            let k = PIECE.min(out.len() - at);
            let v = unsafe { slice::from_raw_parts(eval_piece(prog, bank, at, k, &mut self.regs)?, k) };
            c[..k].fill(0);
            for &l in lv {
                for (a, &x) in c[..k].iter_mut().zip(v) {
                    *a = (*a + (l < x) as u64) | ((l == x) as u64) << 5; // (two levels may be the same number: "equal" once)
                }
            }
            for ((o, &a), &x) in out[at..at + k].iter_mut().zip(&c[..k]).zip(v) {
                *o = if x.is_nan() { 255 } else { a as u8 };
            }
            at += k;
        }
        Ok(())
    }

    /// a formula's levels (lv: known already) and its bytes → (levels, dead)
    pub fn work(&mut self, prog: &[(u8, f64)], bank: &[*const f64], lo: usize, hi: usize, lv: Option<&[f64]>, out: &mut [u8]) -> Result<(Vec<f64>, bool), i32> {
        let (l, dead) = match lv {
            Some(l) => (l.to_vec(), false), // (a known formula's "dead" is known too)
            None => match self.levels(prog, bank, lo, hi)? {
                Some(l) => (l, false),
                None => (vec![0.0], true),
            },
        };
        self.bucket(prog, bank, &l, out)?;
        Ok((l, dead))
    }
}

impl Form {
    pub fn eval(&self, bank: &[*const f64], m: usize, out: &mut Vec<f64>) -> Result<(), i32> {
        eval_prog(&self.prog, bank, m, out)
    }

    pub fn nodes(&self) -> usize {
        self.prog.len()
    }
}

// ── the tree the breeder works on ──

#[derive(Clone, Debug, PartialEq)]
pub enum T {
    L(u32),
    N(f64),
    O(u8, Box<T>, Box<T>),
}

fn bx(t: T) -> Box<T> {
    Box::new(t)
}

/// the class of a op b, or None when it means nothing (see the module's notes)
fn comb(o: u8, a: u8, b: u8) -> Option<u8> {
    let real = |x: u8| x == OSC || x == PCT || x == RATIO;
    match o {
        0 | 1 => {
            if a == b && real(a) {
                Some(a)
            } else if a == SIDE && b == SIDE {
                Some(OSC) // two sides added: how many agree (a score)
            } else {
                None
            }
        }
        2 => match (a, b) {
            (NUM, NUM) => None,
            (NUM, x) | (x, NUM) => {
                if x == SIDE {
                    None
                } else {
                    Some(x)
                }
            }
            (SIDE, x) | (x, SIDE) => Some(x),
            (RATIO, x) | (x, RATIO) => Some(x),
            _ => None,
        },
        _ => match (a, b) {
            (x, y) if x == y && real(x) => Some(RATIO),
            (x, RATIO) if real(x) => Some(x),
            _ => None,
        },
    }
}

impl T {
    pub fn size(&self) -> usize {
        match self {
            T::O(_, a, b) => 1 + a.size() + b.size(),
            _ => 1,
        }
    }
    pub fn leaves(&self) -> usize {
        match self {
            T::O(_, a, b) => a.leaves() + b.leaves(),
            _ => 1,
        }
    }
    pub fn depth(&self) -> usize {
        match self {
            T::O(_, a, b) => 1 + a.depth().max(b.depth()),
            _ => 0,
        }
    }
    pub fn prog(&self, out: &mut Vec<(u8, f64)>) {
        match self {
            T::L(i) => out.push((0, *i as f64)),
            T::N(x) => out.push((1, *x)),
            T::O(o, a, b) => {
                a.prog(out);
                b.prog(out);
                out.push((2, *o as f64));
            }
        }
    }
    pub fn from_prog(p: &[(u8, f64)]) -> Option<T> {
        let mut st: Vec<T> = Vec::new();
        for &(k, v) in p {
            match k {
                0 => st.push(T::L(v as u32)),
                1 => st.push(T::N(v)),
                2 => {
                    let b = st.pop()?;
                    let a = st.pop()?;
                    st.push(T::O(v as u8, bx(a), bx(b)));
                }
                _ => return None,
            }
        }
        if st.len() == 1 {
            st.pop()
        } else {
            None
        }
    }
    fn key(&self) -> Vec<u64> {
        let mut p = Vec::new();
        self.prog(&mut p);
        p.iter().flat_map(|&(k, v)| [k as u64, v.to_bits()]).collect()
    }
    /// + and × with their two sides in one order (a + b = b + a exactly in IEEE arithmetic): one formula, one id
    pub fn canon(self) -> T {
        match self {
            T::O(o, a, b) => {
                let (a, b) = (a.canon(), b.canon());
                if (o == 0 || o == 2) && b.key() < a.key() {
                    T::O(o, bx(b), bx(a))
                } else {
                    T::O(o, bx(a), bx(b))
                }
            }
            x => x,
        }
    }
    pub fn class(&self, bc: &[u8]) -> Option<u8> {
        match self {
            T::L(i) => bc.get(*i as usize).copied(),
            T::N(_) => Some(NUM),
            T::O(o, a, b) => {
                if a == b {
                    return None;
                }
                comb(*o, a.class(bc)?, b.class(bc)?)
            }
        }
    }
    /// the k-th node, depth first (the node itself first)
    fn at(&self, k: usize) -> &T {
        if k == 0 {
            self
        } else {
            match self {
                T::O(_, a, b) => {
                    let s = a.size();
                    if k <= s {
                        a.at(k - 1)
                    } else {
                        b.at(k - 1 - s)
                    }
                }
                _ => unreachable!(),
            }
        }
    }
    fn at_mut(&mut self, k: usize) -> &mut T {
        if k == 0 {
            self
        } else {
            match self {
                T::O(_, a, b) => {
                    let s = a.size();
                    if k <= s {
                        a.at_mut(k - 1)
                    } else {
                        b.at_mut(k - 1 - s)
                    }
                }
                _ => unreachable!(),
            }
        }
    }
    fn idx(&self, pred: impl Fn(&T) -> bool) -> Vec<usize> {
        (0..self.size()).filter(|&k| pred(self.at(k))).collect()
    }
    pub fn bank_leaves(&self, out: &mut Vec<u32>) {
        match self {
            T::L(i) => {
                if !out.contains(i) {
                    out.push(*i)
                }
            }
            T::N(_) => {}
            T::O(_, a, b) => {
                a.bank_leaves(out);
                b.bank_leaves(out);
            }
        }
    }
}

/// an index drawn in proportion to the weights whose running sums are cum
pub(crate) fn pick_cum(cum: &[f64], r: &mut Rng) -> usize {
    let x = r.f64() * cum[cum.len() - 1];
    cum.partition_point(|&c| c <= x).min(cum.len() - 1)
}

// ── levels and bytes ──

/// a level in round numbers: 2 significant figures (genmut._nice_level)
fn nice(x: f64) -> f64 {
    if !x.is_finite() || x == 0.0 {
        return 0.0;
    }
    let e = x.abs().log10().floor() as i32 - 1;
    if e < 0 {
        let p = 10f64.powi(-e);
        (x * p).round_ties_even() / p
    } else {
        let p = 10f64.powi(e);
        (x / p).round_ties_even() * p
    }
}

/// a formula's levels from its values on the ranked days (≤ 65,536 of them, evenly spread): round numbers at the 10 … 90 % points (0 too
/// when it changes sign); ≤ 4 distinct values: the points between them. None: too few values or one value only (a formula that says nothing)
pub fn levels(v: &[f64]) -> Option<Vec<f64>> {
    let n = v.iter().filter(|x| x.is_finite()).count();
    if n < 50 {
        return None;
    }
    let stride = (n + 65_535) / 65_536;
    let mut s: Vec<f64> = v.iter().copied().filter(|x| x.is_finite()).step_by(stride).collect();
    levels_of(&mut s)
}

/// levels() of the finite values taken (s: reordered)
fn levels_of(s: &mut [f64]) -> Option<Vec<f64>> {
    // (2026-12-20 profile: the full sort of up to 65,536 values per new formula was ~7 % of the genetic mutation) — the same answer
    // without it: the distinct values kept in the order met (= the stable sort's first of each equal run, so −0 / 0 as before), sorted
    // when ≤ 4; else only the order statistics the 10 … 90 % points read, by selection (a level is nice(), which reads −0 as 0)
    let mut u: Vec<f64> = Vec::with_capacity(5);
    for &x in s.iter() {
        if !u.iter().any(|&y| y == x) {
            u.push(x);
            if u.len() > 4 {
                break;
            }
        }
    }
    if u.len() <= 1 {
        return None;
    }
    if u.len() <= 4 {
        u.sort_by(|a, b| a.partial_cmp(b).unwrap());
        return Some(u.windows(2).map(|w| (w[0] + w[1]) / 2.0).collect());
    }
    let n1 = s.len() - 1;
    let mut ks: Vec<usize> = Vec::with_capacity(2 * QS.len());
    for &p in QS.iter() {
        let lo = (p * n1 as f64).floor() as usize;
        ks.push(lo);
        ks.push((lo + 1).min(n1));
    }
    ks.sort_unstable();
    ks.dedup();
    let mut from = 0usize;
    for &k in &ks {
        if k >= from {
            s[from..].select_nth_unstable_by(k - from, |a, b| a.partial_cmp(b).unwrap());
            from = k + 1;
        }
    }
    let q = |p: f64| -> f64 {
        let pos = p * n1 as f64;
        let lo = pos.floor() as usize;
        let hi = (lo + 1).min(n1);
        s[lo] + (s[hi] - s[lo]) * (pos - lo as f64)
    };
    let qs: Vec<f64> = QS.iter().map(|&p| q(p)).collect();
    let mut lv: Vec<f64> = qs.iter().map(|&x| nice(x)).collect();
    if qs[0] < 0.0 && 0.0 < qs[qs.len() - 1] {
        lv.push(0.0);
    }
    lv.sort_by(|a, b| a.partial_cmp(b).unwrap());
    lv.dedup_by(|a, b| a == b);
    Some(lv)
}

/// one byte a minute against sorted levels: the levels below the value (low 5 bits) · equal to one (bit 5) · 255 = NaN — numpy's float64
/// comparisons (∞ above every level, −0 equal to 0)
pub fn bucket(v: &[f64], lv: &[f64]) -> Box<[u8]> {
    v.iter()
        .map(|&x| {
            if x.is_nan() {
                255u8
            } else {
                let lt = lv.iter().map(|&l| (l < x) as usize).sum::<usize>();
                let eq = lt < lv.len() && lv[lt] == x;
                lt as u8 | ((eq as u8) << 5)
            }
        })
        .collect()
}

// ── the table ──

pub struct Bank {
    pub ptrs: Vec<*const f64>,
    pub cls: Vec<u8>,
    pub gene: Vec<u32>, // the gene each bank value is (its items in a quant)
    pub by: [Vec<u32>; 4],
    pub of_gene: HashMap<u32, u32>,
}

pub struct FEntry {
    pub t: T,
    pub prog: Vec<(u8, f64)>,
    pub leaves: Vec<u32>, // bank values it reads
    pub lv: Vec<f64>,     // empty until worked out
    pub bytes: Option<Box<[u8]>>,
    pub dead: bool,
    pub used: u64,
    pub h: u64, // its content's hash (gmsearch's identity of a quant)
}

pub struct FormTab {
    pub bank: Bank,
    pub m: usize,
    pub lo: usize,
    pub hi: usize,
    pub f: Vec<FEntry>,
    by_key: HashMap<Vec<u64>, u32>,
    pub bytes: usize,
    free: Vec<Box<[u8]>>, // the bytes let go, written again by the next formulas (new memory costs the threads more than the sums)
    pub cap: usize,
    pub tick: u64,
    pub computed: i64,
    pub lcum: [Vec<f64>; 4], // round 67 step 2: the learned weights of each class's bank values, cumulative (empty: uniform)
    seen: Vec<u32>, // the formulas met in this search, in the order met (what a graft takes a part of)
    seen_set: std::collections::HashSet<u32>,
}

impl FormTab {
    pub fn new(m: usize) -> FormTab {
        FormTab {
            bank: Bank { ptrs: Vec::new(), cls: Vec::new(), gene: Vec::new(), by: Default::default(), of_gene: HashMap::new() },
            m,
            lo: 0,
            hi: m,
            f: Vec::new(),
            by_key: HashMap::new(),
            bytes: 0,
            free: Vec::new(),
            cap: 1 << 30,
            tick: 0,
            computed: 0,
            lcum: Default::default(),
            seen: Vec::new(),
            seen_set: std::collections::HashSet::new(),
        }
    }

    pub fn on(&self) -> bool {
        !self.bank.ptrs.is_empty()
    }

    pub fn nlev(&self, id: u32) -> usize {
        self.f[id as usize].lv.len()
    }

    /// a search starts: what it may graft from is only what it meets itself (the same search on any table)
    pub fn begin(&mut self) {
        self.seen.clear();
        self.seen_set.clear();
    }

    pub fn intern(&mut self, t: T) -> u32 {
        let k = t.key();
        let id = match self.by_key.get(&k) {
            Some(&id) => id,
            None => self.add(t, k),
        };
        if self.seen_set.insert(id) {
            self.seen.push(id);
        }
        id
    }

    fn add(&mut self, t: T, k: Vec<u64>) -> u32 {
        use std::hash::{Hash, Hasher};
        let mut hs = std::collections::hash_map::DefaultHasher::new();
        k.hash(&mut hs);
        let h = hs.finish();
        let mut prog = Vec::new();
        t.prog(&mut prog);
        let mut leaves = Vec::new();
        t.bank_leaves(&mut leaves);
        let id = self.f.len() as u32;
        self.f.push(FEntry { t, prog, leaves, lv: Vec::new(), bytes: None, dead: false, used: 0, h });
        self.by_key.insert(k, id);
        id
    }

    fn pick(&self, c: u8, r: &mut Rng) -> Option<u32> {
        let v = self.bank.by.get(c as usize)?;
        if v.is_empty() {
            return None;
        }
        let cum = &self.lcum[c as usize];
        if cum.len() == v.len() && r.f64() >= EXPLORE {
            Some(v[pick_cum(cum, r)])
        } else {
            Some(v[r.int(v.len())])
        }
    }

    fn any(&self, r: &mut Rng) -> u32 {
        r.int(self.bank.ptrs.len()) as u32
    }

    /// a tree that keeps the limits and means something → its id (None: refused). A formula that turns out to say nothing (one value)
    /// is still tried: refusing those known from before would make a search depend on what the table held when it began
    fn accept(&mut self, t: T) -> Option<u32> {
        let t = t.canon();
        if t.size() < 3 || t.leaves() > MAX_LEAVES || t.depth() > MAX_DEPTH || t.class(&self.bank.cls).is_none() {
            return None;
        }
        Some(self.intern(t))
    }

    /// a new formula over the bank: a difference or sum of one unit, a value gated / signed by a side, a ratio, a weighted sum, a
    /// distance in units of another value ((a − b) ÷ c), or a three-part score
    pub(crate) fn fresh(&mut self, r: &mut Rng) -> Option<u32> {
        let real: Vec<u8> = [OSC, PCT, RATIO].iter().copied().filter(|&c| self.bank.by[c as usize].len() >= 2).collect();
        let side = !self.bank.by[SIDE as usize].is_empty();
        for _ in 0..12 {
            let u = r.f64();
            let rc = if real.is_empty() { None } else { Some(real[r.int(real.len())]) };
            let t = match (u, rc) {
                (u, Some(c)) if u < 0.25 => {
                    let (x, y) = (self.pick(c, r)?, self.pick(c, r)?);
                    T::O(if r.f64() < 0.7 { 1 } else { 0 }, bx(T::L(x)), bx(T::L(y)))
                }
                (u, _) if u < 0.45 && side => {
                    let (x, s) = (self.any(r), self.pick(SIDE, r)?);
                    T::O(2, bx(T::L(x)), bx(T::L(s)))
                }
                (u, Some(c)) if u < 0.6 => {
                    let (x, y) = (self.pick(c, r)?, self.pick(c, r)?);
                    T::O(3, bx(T::L(x)), bx(T::L(y)))
                }
                (u, Some(c)) if u < 0.75 => {
                    let (x, y) = (self.pick(c, r)?, self.pick(c, r)?);
                    T::O(0, bx(T::L(x)), bx(T::O(2, bx(T::N(WEIGHTS[r.int(3)])), bx(T::L(y)))))
                }
                (u, Some(c)) if u < 0.9 => {
                    let (x, y) = (self.pick(c, r)?, self.pick(c, r)?);
                    let d = if !self.bank.by[RATIO as usize].is_empty() && r.f64() < 0.5 { RATIO } else { c };
                    let z = self.pick(d, r)?;
                    T::O(3, bx(T::O(1, bx(T::L(x)), bx(T::L(y)))), bx(T::L(z)))
                }
                (_, Some(c)) => {
                    let (x, y, z) = (self.pick(c, r)?, self.pick(c, r)?, self.pick(c, r)?);
                    T::O(0, bx(T::O(0, bx(T::L(x)), bx(T::L(y)))), bx(T::L(z)))
                }
                (_, None) if side => {
                    let (x, y) = (self.pick(SIDE, r)?, self.pick(SIDE, r)?);
                    T::O(0, bx(T::L(x)), bx(T::L(y)))
                }
                _ => return None,
            };
            if let Some(id) = self.accept(t) {
                return Some(id);
            }
        }
        None
    }

    /// a formula changed (or a bank value grown into one): wrap it (× a side, ± a value of its unit, + a weighted value, ÷ a ratio /
    /// a value of its unit), swap a value for another of its unit, change an operation, graft a part of another formula in place of a
    /// value, simplify an operation to one of its sides, or change a weight
    pub(crate) fn grow(&mut self, t0: &T, r: &mut Rng) -> Option<u32> {
        let cls = self.bank.cls.clone();
        let t0c = t0.clone().canon();
        for _ in 0..10 {
            let mut t = t0.clone();
            let u = r.f64();
            if t.size() == 1 || u < 0.22 {
                let c = match t.class(&cls) {
                    Some(c) => c,
                    None => continue,
                };
                let w = r.f64();
                let c2 = if c == SIDE || c == NUM { OSC } else { c };
                t = if w < 0.35 {
                    match self.pick(SIDE, r) {
                        Some(s) => T::O(2, bx(t), bx(T::L(s))),
                        None => continue,
                    }
                } else if w < 0.6 {
                    let y = if c == SIDE { self.pick(SIDE, r) } else { self.pick(c2, r) };
                    match y {
                        Some(y) => T::O(if c == SIDE || r.f64() < 0.5 { 0 } else { 1 }, bx(t), bx(T::L(y))),
                        None => continue,
                    }
                } else if w < 0.8 {
                    match self.pick(c2, r) {
                        Some(y) => T::O(0, bx(t), bx(T::O(2, bx(T::N(WEIGHTS[r.int(3)])), bx(T::L(y))))),
                        None => continue,
                    }
                } else {
                    let d = if r.f64() < 0.5 { RATIO } else { c2 };
                    match self.pick(d, r) {
                        Some(z) => T::O(3, bx(t), bx(T::L(z))),
                        None => continue,
                    }
                };
            } else if u < 0.5 {
                let ls = t.idx(|x| matches!(x, T::L(_)));
                if ls.is_empty() {
                    continue;
                }
                let k = ls[r.int(ls.len())];
                let c = match t.at(k) {
                    T::L(i) => cls[*i as usize],
                    _ => continue,
                };
                match self.pick(c, r) {
                    Some(j) => *t.at_mut(k) = T::L(j),
                    None => continue,
                }
            } else if u < 0.64 {
                let os = t.idx(|x| matches!(x, T::O(..)));
                let k = os[r.int(os.len())];
                let d = 1 + r.int(3) as u8;
                if let T::O(o, _, _) = t.at_mut(k) {
                    *o = (*o + d) % 4;
                }
            } else if u < 0.78 {
                if self.seen.is_empty() {
                    continue;
                }
                let part = {
                    let other = &self.f[self.seen[r.int(self.seen.len())] as usize].t;
                    other.at(r.int(other.size())).clone()
                };
                let ls = t.idx(|x| matches!(x, T::L(_) | T::N(_)));
                let k = ls[r.int(ls.len())];
                *t.at_mut(k) = part;
            } else if u < 0.9 {
                let os = t.idx(|x| matches!(x, T::O(..)));
                let k = os[r.int(os.len())];
                let part = match t.at(k) {
                    T::O(_, a, b) => {
                        if r.f64() < 0.5 {
                            (**a).clone()
                        } else {
                            (**b).clone()
                        }
                    }
                    _ => continue,
                };
                *t.at_mut(k) = part;
            } else {
                let ns = t.idx(|x| matches!(x, T::N(_)));
                if ns.is_empty() {
                    continue;
                }
                let k = ns[r.int(ns.len())];
                *t.at_mut(k) = T::N(WEIGHTS[r.int(3)]);
            }
            if t.clone().canon() == t0c {
                continue;
            }
            if let Some(id) = self.accept(t) {
                return Some(id);
            }
        }
        None
    }

    /// the formulas these ids name worked out (values → levels → bytes) where they are not held, on `threads` threads; each marked used
    /// now (the eviction keeps the most recently used)
    pub fn ensure(&mut self, ids: &[u32], threads: usize) -> Result<(), i32> {
        let mut todo: Vec<u32> = Vec::new();
        for &i in ids {
            let e = &mut self.f[i as usize];
            e.used = self.tick;
            if e.bytes.is_none() {
                todo.push(i);
            }
        }
        todo.sort_unstable();
        todo.dedup();
        if todo.is_empty() {
            return Ok(());
        }
        let bank: Vec<usize> = self.bank.ptrs.iter().map(|&p| p as usize).collect();
        let (m, lo, hi) = (self.m, self.lo.min(self.m), self.hi.min(self.m));
        let mut room: Vec<std::sync::Mutex<Option<Box<[u8]>>>> = Vec::with_capacity(todo.len());
        for _ in 0..todo.len() {
            room.push(std::sync::Mutex::new(self.free.pop()));
        }
        let room_r = &room;
        let known: Vec<Option<&[f64]>> = todo.iter().map(|&i| Some(&self.f[i as usize].lv[..]).filter(|l| !l.is_empty())).collect();
        let progs: Vec<&[(u8, f64)]> = todo.iter().map(|&i| &self.f[i as usize].prog[..]).collect();
        let next = AtomicI64::new(0);
        let err = AtomicI64::new(0);
        let mut got: Vec<(usize, Vec<f64>, Box<[u8]>, bool)> = Vec::with_capacity(todo.len());
        let (progs_r, bank_r, next_r, err_r, known_r) = (&progs, &bank, &next, &err, &known);
        std::thread::scope(|sc| {
            let mut hs = Vec::new();
            for _ in 0..threads.max(1).min(todo.len()) {
                hs.push(sc.spawn(move || {
                    let bp: Vec<*const f64> = bank_r.iter().map(|&p| p as *const f64).collect();
                    let mut out = Vec::new();
                    let mut w = Pieces::new();
                    loop {
                        let j = next_r.fetch_add(1, Ordering::Relaxed) as usize;
                        if j >= progs_r.len() || err_r.load(Ordering::Relaxed) != 0 {
                            return out;
                        }
                        let mut b = room_r[j].lock().unwrap().take().unwrap_or_else(|| vec![0u8; m].into_boxed_slice());
                        match w.work(progs_r[j], &bp, lo, hi.max(lo), known_r[j], &mut b) {
                            Ok((lv, dead)) => out.push((j, lv, b, dead)),
                            Err(e) => {
                                let _ = err_r.compare_exchange(0, e as i64, Ordering::SeqCst, Ordering::SeqCst);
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
                        let _ = err_r.compare_exchange(0, -9, Ordering::SeqCst, Ordering::SeqCst);
                    }
                }
            }
        });
        let e = err.load(Ordering::SeqCst);
        if e != 0 {
            return Err(e as i32);
        }
        for (j, lv, b, dead) in got {
            let fe = &mut self.f[todo[j] as usize];
            if fe.lv.is_empty() {
                fe.lv = lv;
                fe.dead = dead;
                self.computed += 1;
            }
            fe.bytes = Some(b);
            self.bytes += m;
        }
        Ok(())
    }

    /// (tests) the formulas worked out in pieces = the whole-array way, byte for byte and level for level → how many differ
    pub fn check(&self) -> usize {
        let (lo, hi) = (self.lo.min(self.m), self.hi.min(self.m));
        let mut v = Vec::new();
        self.f.iter().filter(|e| e.bytes.is_some()).filter(|e| {
            if eval_prog(&e.prog, &self.bank.ptrs, self.m, &mut v).is_err() {
                return true;
            }
            let (lv, dead) = levels(&v[lo..hi.max(lo)]).map_or((vec![0.0], true), |l| (l, false));
            let same = lv.len() == e.lv.len() && lv.iter().zip(&e.lv).all(|(a, b)| a.to_bits() == b.to_bits()) && dead == e.dead;
            !same || bucket(&v, &e.lv)[..] != e.bytes.as_ref().unwrap()[..]
        }).count()
    }

    /// a resumed search (pause, owner 2026-12-05): these formulas' levels from the paused search's journal (by content hash) — their
    /// values are worked out later, only if a quant reading them is run. Each marked used now. → the ids still without levels
    pub fn adopt(&mut self, ids: &[u32], flv: &std::collections::HashMap<u64, (bool, Vec<f64>)>) -> Vec<u32> {
        let mut need = Vec::new();
        for &i in ids {
            let e = &mut self.f[i as usize];
            e.used = self.tick;
            if e.lv.is_empty() {
                match flv.get(&e.h) {
                    Some((dead, lv)) => {
                        e.lv = lv.clone();
                        e.dead = *dead;
                        self.computed += 1; // (counted as when it was worked out: the same statistics as one run straight through)
                    }
                    None => need.push(i),
                }
            }
        }
        need
    }

    /// every formula's levels (content hash, dead, levels) — the journal of a paused search
    pub fn levels_out(&self, out: &mut Vec<u8>) {
        let held: Vec<&FEntry> = self.f.iter().filter(|e| !e.lv.is_empty()).collect();
        out.extend_from_slice(&(held.len() as u64).to_le_bytes());
        for e in held {
            out.extend_from_slice(&e.h.to_le_bytes());
            out.extend_from_slice(&(e.dead as u64).to_le_bytes());
            out.extend_from_slice(&(e.lv.len() as u64).to_le_bytes());
            for x in &e.lv {
                out.extend_from_slice(&x.to_bits().to_le_bytes());
            }
        }
    }

    /// over the cap: the bytes of the formulas used longest ago let go (to 70 % of the cap; those used now stay)
    pub fn evict(&mut self) {
        if self.bytes <= self.cap {
            return;
        }
        let mut c: Vec<(u64, u32)> = self
            .f
            .iter()
            .enumerate()
            .filter(|(_, e)| e.bytes.is_some() && e.used < self.tick)
            .map(|(i, e)| (e.used, i as u32))
            .collect();
        c.sort_unstable();
        for (_, i) in c {
            if self.bytes <= self.cap / 10 * 7 {
                break;
            }
            if let Some(b) = self.f[i as usize].bytes.take() {
                self.free.push(b);
            }
            self.bytes -= self.m;
        }
    }

    /// a term's level when its formula was made while breeding (UNRES + rank) → its index among the formula's levels
    pub fn resolve(&self, id: u32, lv: u8) -> u8 {
        if lv < UNRES {
            return lv;
        }
        let n = self.nlev(id);
        if n <= 1 {
            return 0;
        }
        let rank = (lv - UNRES).min(RANKS as u8 - 1) as f64;
        (rank * (n - 1) as f64 / (RANKS - 1) as f64).round() as u8
    }
}

/// a formula's values (the tests and gmplan): prog = (kind, value) pairs flat; bank = m-value arrays; out = m values
#[no_mangle]
pub unsafe extern "C" fn lc_form_eval(prog: *const f64, nprog: usize, bank: *const u64, nbank: usize, m: usize, out: *mut f64) -> i32 {
    let r = std::panic::catch_unwind(|| -> Result<(), i32> {
        let p = slice::from_raw_parts(prog, nprog * 2);
        let pr: Vec<(u8, f64)> = (0..nprog).map(|k| (p[2 * k] as u8, p[2 * k + 1])).collect();
        let b: Vec<*const f64> = slice::from_raw_parts(bank, nbank).iter().map(|&x| x as *const f64).collect();
        let mut v = Vec::with_capacity(m);
        eval_prog(&pr, &b, m, &mut v)?;
        std::ptr::copy_nonoverlapping(v.as_ptr(), out, m);
        Ok(())
    });
    match r {
        Ok(Ok(())) => 0,
        Ok(Err(e)) => e,
        Err(_) => -9,
    }
}
