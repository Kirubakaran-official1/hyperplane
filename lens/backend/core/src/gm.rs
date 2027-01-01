//! The genetic mutation in Rust (round 66; owner 2026-12-03: "convert the entire mutation to Rust"). A candidate quant is a genome over a
//! plan the Python engine builds once (engine/gmplan.py on top of engine/sweep.py's Plan): each case's Entry and Exit are terms — the
//! owner's own (sweep terms, their levels knobs), the time of day (sweep terms) or a gene (one byte a minute, sweep.rs gene_bits) — read
//! left to right with AND / OR, and a knob vector (the legs' stop loss / trailing / target, the owner's indicator numbers, levels).
//! A candidate runs exactly as a plain backtest does: its conditions' bitsets → the patched descriptors → kern::run_days → the row
//! (stats.rs) → the drawdown cycles (metrics.dd_cycles) → the fitness (genmut.GenMut.fit, line for line). Phase 1: the evaluator.

use crate::pyf::{py_max, py_min};
use crate::sweep::{Sweep, Worker};
use std::slice;
use std::sync::atomic::{AtomicI64, Ordering};

const NF: usize = 11; // optimise.FIELDS
const F_PROFIT: usize = 0;
const F_TRADES: usize = 1;
const F_WIN: usize = 2;
const F_SHARPE: usize = 3;
const F_MAXDD: usize = 4;
const F_KELLY: usize = 5;
const F_SMOOTH: usize = 7;
const FADE_OK: f64 = 0.8;

#[derive(Clone)]
pub struct GTerm {
    pub kind: u8, // 0 a sweep term (the owner's own, flipped or not; the time of day) · 1 a gene · 2 a formula (round 67, gmform.rs)
    pub id: u32,
    pub op: u8, // a gene: 0 above · 1 below
    pub lv: u8, // a gene: its level's index
}

#[derive(Clone)]
pub struct GCond {
    pub terms: Vec<GTerm>,
    pub joins: Vec<u8>, // 0 AND · 1 OR
}

#[derive(Clone)]
pub struct Genome {
    pub knobs: Vec<usize>,
    pub conds: Vec<Option<GCond>>, // per dynamic slot (case × 2 + side)
    pub rm: Vec<u32>,              // round 70: the switchable terms it switches off (sweep rmtab)
}

impl Genome {
    pub fn n_terms(&self) -> i64 {
        self.conds.iter().map(|c| c.as_ref().map_or(0, |c| c.terms.len()) as i64).sum()
    }
}

/// a genome from Python: [knob indices × nk] then per slot [n, (kind, id, op, lv) × n, joins × (n − 1)] (n = 0: none)
pub fn decode(v: &[i64], nk: usize, nslot: usize) -> Result<Genome, i32> {
    let mut i = 0usize;
    let get = |i: &mut usize| -> Result<i64, i32> {
        let x = *v.get(*i).ok_or(-3)?;
        *i += 1;
        Ok(x)
    };
    let mut knobs = Vec::with_capacity(nk);
    for _ in 0..nk {
        knobs.push(get(&mut i)? as usize);
    }
    let mut conds = Vec::with_capacity(nslot);
    for _ in 0..nslot {
        let n = get(&mut i)? as usize;
        if n == 0 {
            conds.push(None);
            continue;
        }
        let mut terms = Vec::with_capacity(n);
        for _ in 0..n {
            let (k, id, op, lv) = (get(&mut i)?, get(&mut i)?, get(&mut i)?, get(&mut i)?);
            terms.push(GTerm { kind: k as u8, id: id as u32, op: op as u8, lv: lv as u8 });
        }
        let mut joins = Vec::with_capacity(n - 1);
        for _ in 1..n {
            joins.push(get(&mut i)? as u8);
        }
        conds.push(Some(GCond { terms, joins }));
    }
    // (round 70) optional: [n, rmtab index × n] — the adjustment mutation's switched-off terms
    let mut rm = Vec::new();
    if i < v.len() {
        let n = get(&mut i)? as usize;
        for _ in 0..n {
            rm.push(get(&mut i)? as u32);
        }
    }
    Ok(Genome { knobs, conds, rm })
}

/// metrics.dd_cycles(curve, 0, thr): falls from a high of at least thr, counted once until a new high
fn dd_cycles(curve: &[f64], thr: f64) -> f64 {
    if curve.is_empty() || thr <= 0.0 {
        return 0.0;
    }
    let (mut peak, mut n, mut armed) = (f64::NEG_INFINITY, 0i64, true);
    for (k, &c) in curve.iter().enumerate() {
        peak = if k == 0 { c } else { peak.max(c) }; // np.maximum.accumulate (no NaN in a profit curve)
        let x = peak - c;
        if x <= 1e-9 {
            armed = true;
        } else if armed && x >= thr {
            n += 1;
            armed = false;
        }
    }
    n as f64
}

/// the fitness settings (genmut.GenMut / auto.Smart)
#[derive(Clone)]
pub struct Fit {
    goals: Vec<(usize, f64)>, // (field on the ranked part, sign)
    kelly_goal: bool,
    fade_aim: bool,
    // 2026-12-27: "remove the fade on the unseen days" (optimise.Search.nuf): judged on the whole period — o = where its numbers start in a row
    nuf: bool,
    o: usize,
    steady: bool, // round 68: the Sharpe gained 25 % (not the recency-weighted profit), Kelly 10 % (auto.Smart.J steady_fit)
    cur: Vec<f64>, // the quant now's row + its two cycle counts
    n0: i64,
    min_trades: f64,
    thr: f64,
    // the non-correlated finder (2026-12-13): the reference quants' daily P&L (nref × rlen, every run day) and the target correlation
    corr_on: bool,
    corr_t: f64,
    refs: Vec<f64>,
    nref: usize,
    rlen: usize,
    refid: u64, // (these references' own number: what each thread keeps worked out of them, ref_sums)
    // the goal targets (owner 2026-12-15, auto.Smart.tg): "trades around N" (0 = off) · "Kelly at least K" (NaN = off) — lc_gm_targets
    t_trades: f64,
    k_min: f64,
    // 2026-12-26: a quant trading more than this on the ranked days is not kept (0 = off; genmut.GenMut.t_cap, lc_gm_cap)
    pub(crate) t_cap: f64,
    // 2026-12-27: the ticked conditions of a focus run (field, sign) — each better than the quant now, or it costs a step (lc_gm_must)
    must: Vec<(usize, f64)>,
    pub(crate) strong: Option<Strong>,
}

/// 2026-12-25 (owner: "more profit, a proper trade count, good Kelly, very low drawdown … the strategy must pass all, along with limited
/// indicators"): the score that asks for ALL of it at once, not for a small gain on the quant as it is. Every part is turned into 0 … 1 (0.5 =
/// the reference) and multiplied (a weighted geometric mean, the weakest one counted again), so one bad number cannot be hidden behind
/// the others; each condition above a few costs. = genmut.GenMut.fit_strong, bit for bit (lc_gm_strong sets it; None: the score as before)
#[derive(Clone)]
pub struct Strong {
    p0: f64, // the reference profit a year
    d0: f64, // … worst fall
    lo: f64, // the trades a year that are neither too few …
    hi: f64, // … nor too many
    w: [f64; 8], // weights: profit · worst fall · Sharpe · Kelly · every stretch · trades · steady growth · winning %
    wmin: f64,   // the weakest part once more
    pt: f64,     // each condition above `free` costs
    free: f64,
    pn: f64,     // each operation of a formula the search built
    pub(crate) steps: u32, // the stepped search's parts: 1 from a clean page · 2 what is not needed goes · 4 the neighbours
}

const YEAR: f64 = 250.0;

impl Strong {
    /// o: where the numbers it is judged by start in the row (Fit::o); depth: how deep its fade on the unseen days is (0 without the option)
    fn score(&self, l: &Lay, r: &[f64], bs: &[f64], n_terms: i64, nodes: i64, fades: bool, o: usize, depth: f64) -> f64 {
        let yrs = (if o > 0 { l.d } else { l.split }) as f64 / YEAR;
        let p = r[o + F_PROFIT] / yrs;
        if !(p > 0.0) {
            return -5.0 + py_max(-4.0, p / self.p0);
        }
        let n = r[o + F_TRADES] / yrs;
        let up = bs.iter().filter(|&&v| v > 0.0).count() as f64 / py_max(bs.len() as f64, 1.0);
        let mean = r[F_PROFIT] / py_max(bs.len() as f64, 1.0);
        let mut mn = f64::INFINITY;
        for &b in bs {
            mn = py_min(mn, b);
        }
        let weak = if bs.is_empty() { 1.0 } else if mean > 0.0 { py_max(0.0, py_min(1.0, mn / mean)) } else { 0.0 };
        let sh = py_max(r[o + F_SHARPE], 0.0);
        let k = py_max(r[o + F_KELLY], 0.0);
        let x = [
            p / (p + self.p0),
            self.d0 / (r[o + F_MAXDD] + self.d0),
            sh / (sh + 2.0),
            k / (k + 2.0),
            0.7 * up + 0.3 * weak,
            if n < self.lo { n / self.lo } else if n > self.hi { self.hi / n } else { 1.0 },
            r[o + F_SMOOTH] / 100.0,
            r[o + F_WIN] / 100.0,
        ];
        let mut f = 0.0;
        let mut low = 0.0f64;
        for j in 0..8 {
            if self.w[j] > 0.0 {
                let g = py_max(x[j], 0.01).ln();
                f += self.w[j] * g;
                low = py_min(low, g);
            }
        }
        f += self.wmin * low;
        f -= self.pt * py_max(n_terms as f64 - self.free, 0.0);
        f -= self.pn * nodes as f64;
        if fades {
            f -= 0.15;
        }
        if o > 0 {
            f -= 0.5 * depth;
        }
        f
    }
}

impl Fit {
    /// the numbers after a row: its two cycle counts (+ its correlation when the finder runs)
    pub(crate) fn extra(&self) -> usize {
        2 + if self.corr_on { 1 } else { 0 }
    }
}

static REF_ID: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);

/// auto.corr_part of one series: its exactly rounded sum and its squares' sum about the mean (0 = flat). A day without a trade adds nothing to
/// an exactly rounded sum, so only the days with one are added up
fn corr_part(a: &[f64]) -> (f64, f64) {
    let s = crate::stats::fsum(a.iter().copied().filter(|&x| x != 0.0));
    let q = crate::stats::fsum(a.iter().filter(|&&x| x != 0.0).map(|&x| x * x));
    let v = q - s * s / a.len() as f64;
    (s, if v > 1e-12 * q { v } else { 0.0 })
}

/// auto.corr_exact: Pearson with exactly rounded sums (math.fsum); 0 when either series is flat (pa / pb: corr_part of each)
fn corr_exact(a: &[f64], pa: (f64, f64), b: &[f64], pb: (f64, f64)) -> f64 {
    if a.len() < 3 || !(pa.1 > 0.0 && pb.1 > 0.0) {
        return 0.0;
    }
    let sab = crate::stats::fsum(a.iter().zip(b).filter(|(&x, _)| x != 0.0).map(|(&x, &y)| x * y));
    let r = (sab - pa.0 * pb.0 / a.len() as f64) / pa.1.sqrt() / pb.1.sqrt();
    if r > 1.0 {
        1.0
    } else if r < -1.0 {
        -1.0
    } else {
        r
    }
}

/// auto.weekly: every five trading days added up (the last ones may be fewer)
fn weekly(a: &[f64]) -> Vec<f64> {
    a.chunks(WEEK).map(|c| c.iter().fold(0.0, |s, &x| s + x)).collect()
}

const WEEK: usize = 5;
const WEEKS_MIN: usize = 20; // fewer weeks than this: only day by day

/// a reference quant's side of the correlation, on the first `split` days: its week sums and both corr_parts
struct RefSums {
    day: (f64, f64),
    wk: Vec<f64>,
    wkp: (f64, f64),
}

thread_local! {
    static REFS: std::cell::RefCell<Vec<(u64, usize, std::rc::Rc<Vec<RefSums>>)>> = const { std::cell::RefCell::new(Vec::new()) };
}

/// auto.corr_two against every reference, the highest: day by day and week by week (2026-12-30: two quants that never trade on the same day can still
/// lose in the same weeks). The references' own sums are worked out once a thread
fn corr_max(a: &[f64], fit: &Fit) -> f64 {
    let sp = a.len();
    let rs = REFS.with(|c| {
        let mut c = c.borrow_mut();
        if let Some(x) = c.iter().find(|x| x.0 == fit.refid && x.1 == sp) {
            return x.2.clone();
        }
        let v: Vec<RefSums> = (0..fit.nref)
            .map(|k| {
                let r = &fit.refs[k * fit.rlen..k * fit.rlen + sp];
                let wk = weekly(r);
                let wkp = corr_part(&wk);
                RefSums { day: corr_part(r), wk, wkp }
            })
            .collect();
        if c.len() > 7 {
            c.clear();
        }
        let v = std::rc::Rc::new(v);
        c.push((fit.refid, sp, v.clone()));
        v
    });
    let pa = corr_part(a);
    let wk = if sp >= WEEK * WEEKS_MIN { weekly(a) } else { Vec::new() };
    let pw = if wk.is_empty() { (0.0, 0.0) } else { corr_part(&wk) };
    let mut best: Option<f64> = None;
    for (k, r) in rs.iter().enumerate() {
        let mut v = corr_exact(a, pa, &fit.refs[k * fit.rlen..k * fit.rlen + sp], r.day);
        if !wk.is_empty() {
            v = py_max(v, corr_exact(&wk, pw, &r.wk, r.wkp));
        }
        best = Some(match best { None => v, Some(b) => py_max(b, v) });
    }
    best.unwrap_or(0.0)
}

pub struct Gm {
    pub(crate) sw: *const Sweep,
    pub(crate) fit: Fit,
    pub(crate) nk: usize,
    pub(crate) nslot: usize,
    pub(crate) omemo: OutMemo,
    pub(crate) store: crate::bits::Store, // 2026-12-25: every term's minutes, one copy for all threads
    pub(crate) ft: std::cell::UnsafeCell<crate::gmform::FormTab>, // changed only on the search's main thread, between the threads' work
    pub(crate) prior: std::cell::UnsafeCell<Prior>,
    pub(crate) val: std::cell::UnsafeCell<Option<Val>>, // set only while lc_gm_search runs with a validation stretch
    // owner 2026-12-05 (pause): a paused search's journal in (lc_gm_replay: every quant it ran — signature, fitness, hall value — and every
    // formula's levels) and out (lc_gm_journal, written when the search stops for a pause). Read / written only between searches
    pub(crate) replay: std::cell::UnsafeCell<Vec<u8>>,
    pub(crate) journal: std::cell::UnsafeCell<Vec<u8>>,
    // owner 2026-12-05 ("if I select Math with indicators, ask Math at Entry or Exit"): where formulas may go — bit 0 the Entry, bit 1 the
    // Exit (3 both: the search as before) — and which genes are ready-made formulas (a Math item)
    pub(crate) fside: std::sync::atomic::AtomicU8,
    // owner 2026-12-05 ("only for Entry, or Exit, or both"): which sides the search may change — bit 0 the Entry, bit 1 the Exit (with the legs'
    // stop loss, trailing and targets); 3 both
    pub(crate) scope: std::sync::atomic::AtomicU8,
    pub(crate) fgene: std::cell::UnsafeCell<Vec<bool>>,
}

/// round 67 step 4, the validation stretch (aim "better", the ranked days cut): the search chooses on the ranked days' first 75 % (the
/// training part: its own row layout, the fitness against the quant now's training row) and a quant enters the hall by also holding on
/// the last 25 % (the validation stretch: its profit not below the quant now's by more than 5 %, its worst fall not deeper) — a quant that
/// only fits the noise of the days it was chosen on loses its place. The unseen days stay untouched for the report's final check; the
/// hall's rows and fitness are worked out afresh over the whole period at the end (gmsearch full_rows: = the Python engine's)
pub const VAL_SHARE: f64 = 0.25;

pub struct Val {
    fit: Fit,
    spec: Vec<i64>,
    l: Lay,
    cvp: f64,
    cvdd: f64,
    days: i64, // the stretch's own days
}

/// the training part's row layout: the split at 75 % of the ranked days, its 8 blocks over those days
fn train_spec(sp: &[i64]) -> Vec<i64> {
    let mut t = sp[..11].to_vec();
    let ts = ((sp[1] as f64) * (1.0 - VAL_SHARE)).floor() as i64;
    t[1] = ts;
    let s = sp[10];
    if s > 0 && ts >= 2 * s {
        for k in 0..=s {
            t.push(k * ts / s);
        }
    } else {
        t[10] = 0;
    }
    t
}

fn val_pen(v: &Val, tr: &[f64]) -> f64 {
    let (vp, vdd) = (tr[NF + F_PROFIT], tr[NF + F_MAXDD]);
    if v.fit.strong.is_some() {
        // (the pass-all score: at least half of the training part's pace, and no deeper fall than there)
        let (a, b) = (tr[F_PROFIT] / v.l.split as f64, vp / (v.days.max(1) as f64));
        let q = if a > 0.0 { b / a } else { 0.0 };
        let dd = py_max(tr[F_MAXDD], 1.0);
        return 0.8 * py_max(0.0, 0.5 - py_max(q, -0.5)) + 0.2 * py_max(0.0, py_min(1.0, (vdd - dd) / dd));
    }
    let mut p = 0.0;
    if vp < v.cvp - 0.05 * v.cvp.abs() {
        p += 0.25 + py_min(1.0, (v.cvp - vp) / py_max(v.cvp.abs(), 1.0));
    }
    if vdd > v.cvdd * 1.05 + 1e-9 {
        p += 0.1 * py_min(1.0, (vdd - v.cvdd) / py_max(v.cvdd.abs(), 1.0));
    }
    p
}

/// the validation stretch switched on for a search: the quant now's training row worked out (worker wk, genome g)
pub(crate) unsafe fn val_begin(gm: &Gm, wk: &mut Worker, g: &Genome) -> Result<(), i32> {
    let sw = &*gm.sw;
    let spec = train_spec(&sw.spec);
    let l = lay_of(&spec);
    for (k, &c) in g.knobs.iter().enumerate() {
        wk.c[k] = c;
    }
    wk.geno = g as *const Genome;
    wk.omemo = std::ptr::null();
    wk.forms = gm.ft.get() as *const crate::gmform::FormTab;
    // (the start itself may trade more than the search allows: the finder's looks begin from one plain idea, 2026-12-30 — it is only measured here)
    let tc = wk.tcap.take();
    let ok = wk.one();
    wk.tcap = tc;
    wk.geno = std::ptr::null();
    if !ok? {
        return Err(-11);
    }
    let mut tb = vec![0.0f64; l.w];
    crate::stats::row_need(&wk.di, &wk.pnl, &spec, &[], &mut tb);
    let mut ct = Vec::new();
    ext(&l, &wk.di, &wk.pnl, gm.fit.thr, &tb, &mut ct, &gm.fit);
    let mut fit = gm.fit.clone();
    fit.min_trades = (gm.fit.min_trades * (1.0 - VAL_SHARE)).floor();
    fit.t_cap = 0.0; // (eval_one holds the whole ranked part to it)
    let (cvp, cvdd) = (ct[NF + F_PROFIT], ct[NF + F_MAXDD]);
    fit.cur = ct;
    gm.omemo.clear();
    let days = sw.spec[1] - spec[1];
    *gm.val.get() = Some(Val { fit, spec, l, cvp, cvdd, days });
    Ok(())
}

pub(crate) unsafe fn val_end(gm: &Gm) {
    *gm.val.get() = None;
    gm.omemo.clear();
}

/// (the fall, the days it is measured on) that ends a quant early when only fitness ≥ thr matters (Fit::too_deep), with the validation
/// stretch on the training part
pub(crate) unsafe fn race_at(gm: &Gm, thr: f64) -> Option<(f64, i32)> {
    let (fit, l) = match &*gm.val.get() {
        Some(v) => (&v.fit, v.l.split),
        None => (&gm.fit, (*gm.sw).spec[1] as usize),
    };
    fit.too_deep(thr).map(|d| (d, l as i32))
}

pub(crate) unsafe fn val_on(gm: &Gm) -> bool {
    (*gm.val.get()).is_some()
}

/// round 67 step 3, where the quant loses (gmplan.screen): each gene's score as an extra Entry filter on the quant's own trades (0 … 1) and
/// the best such filters (gene, above / below, level), tried first
#[derive(Default)]
pub struct Prior {
    pub gene: Vec<f64>,
    pub seeds: Vec<(u32, u8, u8)>,
}

/// "same output → skip" (round 66): a candidate whose kernel inputs (Worker::out_key) equal an earlier one's takes that one's row —
/// shared by the search's threads, at most `cap` bytes of rows (cleared when full: only speed depends on it, never a number; round 68: counted
/// in bytes — with the validation stretch a row holds the training row too)
pub struct OutMemo {
    pub(crate) map: std::sync::Mutex<std::collections::HashMap<u128, Box<[f64]>>>,
    pub(crate) cap: AtomicI64,
    held: AtomicI64,
    pub(crate) on: std::sync::atomic::AtomicBool,
    pub(crate) hits: AtomicI64,
    pub(crate) runs: AtomicI64,
}

impl OutMemo {
    pub(crate) fn clear(&self) {
        self.map.lock().unwrap().clear();
        self.held.store(0, Ordering::Relaxed);
    }

    pub(crate) fn get(&self, k: u128, out: &mut Vec<f64>) -> bool {
        if !self.on.load(Ordering::Relaxed) {
            return false;
        }
        let m = self.map.lock().unwrap();
        match m.get(&k) {
            Some(r) => {
                out.clear();
                out.extend_from_slice(r);
                self.hits.fetch_add(1, Ordering::Relaxed);
                true
            }
            None => false,
        }
    }
    pub(crate) fn put(&self, k: u128, row: &[f64]) {
        self.runs.fetch_add(1, Ordering::Relaxed);
        if !self.on.load(Ordering::Relaxed) {
            return;
        }
        let mut m = self.map.lock().unwrap();
        let b = (8 * row.len() + 96) as i64;
        if self.held.load(Ordering::Relaxed) + b > self.cap.load(Ordering::Relaxed) {
            m.clear();
            self.held.store(0, Ordering::Relaxed);
        }
        if m.insert(k, row.to_vec().into_boxed_slice()).is_none() {
            self.held.fetch_add(b, Ordering::Relaxed);
        }
    }
}

unsafe impl Sync for Gm {}

/// the row's layout from sweep.spec: [days, split, recent start, has walk-forward, its 6 edges, blocks, …]
struct Lay {
    d: usize,
    split: usize,
    rs: f64,
    edges: Option<[i64; 6]>,
    s: usize,
    w: usize,
}

fn lay(sw: &Sweep) -> Lay {
    let mut l = lay_of(&sw.spec);
    l.w = sw.width;
    l
}

fn lay_of(sp: &[i64]) -> Lay {
    let edges = if sp[3] != 0 { Some([sp[4], sp[5], sp[6], sp[7], sp[8], sp[9]]) } else { None };
    let s = sp[10] as usize;
    Lay { d: sp[0] as usize, split: sp[1] as usize, rs: sp[2] as f64, edges, s, w: NF * (3 + if sp[3] != 0 { 8 } else { 0 } + 2) + 2 * s }
}

/// the row + the ranked / whole drawdown cycles (auto.Smart._ext)
fn ext(l: &Lay, di: &[i32], pnl: &[f64], thr: f64, row: &[f64], out: &mut Vec<f64>, fit: &Fit) {
    let mut daily = vec![0.0f64; l.d];
    for (&d, &p) in di.iter().zip(pnl) {
        daily[d as usize] += p;
    }
    let mut c = Vec::with_capacity(l.d + 1);
    c.push(0.0);
    let mut acc = 0.0;
    for &x in &daily[..l.split] {
        acc += x;
        c.push(acc);
    }
    let c_is = dd_cycles(&c, thr);
    for &x in &daily[l.split..] {
        acc += x;
        c.push(acc);
    }
    let c_all = dd_cycles(&c, thr);
    out.clear();
    out.extend_from_slice(&row[..l.w]);
    out.push(c_is);
    out.push(c_all);
    if fit.corr_on {
        // genmut.GenMut._ext: the highest correlation with a reference quant on the ranked days
        out.push(corr_max(&daily[..l.split], fit));
    }
}

#[inline]
fn clip1(x: f64) -> f64 {
    py_max(-1.0, py_min(1.0, x))
}

#[inline]
fn npclip01(x: f64) -> f64 {
    if x.is_nan() {
        x
    } else {
        x.max(0.0).min(1.0)
    }
}

impl Fit {
    /// optimise.Search.unseen_paces: profit a day on the ranked days · on the unseen days
    fn unseen_paces(&self, l: &Lay, r: &[f64]) -> (f64, f64) {
        (r[F_PROFIT] / l.split as f64, r[NF + F_PROFIT] / (l.d as i64 - l.split as i64).max(1) as f64)
    }

    /// optimise.Search.unseen_depth: how deep the fade on the unseen days is, 0 (none) … 1
    fn unseen_depth(&self, l: &Lay, r: &[f64]) -> f64 {
        let (p0, p1) = self.unseen_paces(l, r);
        if p0 <= 0.0 {
            return if p1 > 0.0 { 0.0 } else { 1.0 };
        }
        let want = FADE_OK * p0;
        py_max(0.0, py_min(1.0, (want - p1) / want))
    }

    /// one goal's number of the part it is judged by (auto.Smart.rel)
    fn rel_o(&self, r: &[f64], c: &[f64], f: usize, sign: f64) -> f64 {
        self.rel(&r[self.o..], &c[self.o..], f, sign)
    }

    fn rel(&self, r: &[f64], c: &[f64], f: usize, sign: f64) -> f64 {
        let (a, b) = (r[f], c[f]);
        if f == F_TRADES && self.t_trades > 0.0 {
            let n = self.t_trades;
            return clip1(((b - n).abs() - (a - n).abs()) / n);
        }
        clip1(sign * (a - b) / py_max(b.abs(), 1e-6))
    }

    /// auto.Smart.under_k: below "Kelly at least K"
    fn under_k(&self, r: &[f64]) -> bool {
        !self.k_min.is_nan() && !(r[self.o + F_KELLY] >= self.k_min)
    }

    /// auto.Smart.missed: (how much worse than now on the conditions profit, Kelly and the worst fall do not cover, conditions not met)
    fn missed(&self, r: &[f64]) -> (f64, i64) {
        let (mut short, mut n) = (0.0f64, 0i64);
        for &(f, sign) in &self.must {
            let (a, b) = (r[self.o + f], self.cur[self.o + f]);
            let (ok, worse) = if f == F_TRADES && self.t_trades > 0.0 {
                let (da, db) = ((a - self.t_trades).abs(), (b - self.t_trades).abs());
                (da <= 0.1 * self.t_trades || da < db, (da - db) / self.t_trades)
            } else if f == F_KELLY && !self.k_min.is_nan() {
                (a >= self.k_min, 0.0)
            } else {
                (sign * a > sign * b, sign * (b - a) / py_max(b.abs(), 1e-6))
            };
            if !ok {
                n += 1;
                if f != F_PROFIT && f != F_KELLY && f != F_MAXDD && worse > 0.0 {
                    short += py_min(1.0, worse);
                }
            }
        }
        (short, n)
    }

    /// the 8 stretches' profits of the ranked days (the row's Σ per block)
    fn over(&self, r: &[f64]) -> bool {
        self.t_cap > 0.0 && r[F_TRADES] > self.t_cap
    }

    fn blocks<'b>(&self, l: &Lay, r: &'b [f64]) -> &'b [f64] {
        &r[l.w - 2 * l.s..l.w - l.s]
    }

    fn recency(&self, l: &Lay, r: &[f64]) -> Option<f64> {
        if l.s == 0 {
            return None;
        }
        let bs = self.blocks(l, r);
        let wb: Vec<f64> = bs.iter().enumerate().map(|(k, &x)| (k + 1) as f64 * x).collect();
        let w: Vec<f64> = (1..=l.s).map(|k| k as f64).collect();
        Some(crate::stats::pairwise(&wb) / crate::stats::pairwise(&w))
    }

    fn fades_in(&self, l: &Lay, r: &[f64]) -> bool {
        if self.nuf {
            let (p0, p1) = self.unseen_paces(l, r);
            return p1 <= 0.0 || (p0 > 0.0 && p1 < FADE_OK * p0);
        }
        if l.s == 0 {
            return false;
        }
        let bs = self.blocks(l, r);
        let q = (l.s / 4).max(1);
        let late = crate::stats::pairwise(&bs[l.s - q..]) / q as f64;
        let early = crate::stats::pairwise(&bs[..l.s - q]) / (l.s - q) as f64;
        late <= 0.0 || (early > 0.0 && late < 0.5 * early)
    }

    fn paces(&self, l: &Lay, r: &[f64]) -> (Option<[f64; 5]>, f64, f64) {
        let ro = 3 * NF + if l.edges.is_some() { 8 * NF } else { 0 };
        let p = l.edges.map(|e| {
            let mut out = [0.0; 5];
            out[0] = r[3 * NF + F_PROFIT] / (e[1].max(1) as f64);
            for i in 1..5 {
                out[i] = r[3 * NF + (i - 1) * 2 * NF + NF + F_PROFIT] / ((e[i + 1] - e[i]).max(1) as f64);
            }
            out
        });
        let p0 = r[ro + F_PROFIT] / l.rs;
        let p1 = r[ro + NF + F_PROFIT] / ((l.d as f64 - l.rs).max(1.0));
        (p, p0, p1)
    }

    fn steady(&self, l: &Lay, r: &[f64]) -> f64 {
        let (p, p0, p1) = self.paces(l, r);
        let rec = if p0 > 0.0 { npclip01(p1 / p0) } else if p1 > 0.0 { 1.0 } else { 0.0 };
        let sm = npclip01(r[2 * NF + F_SMOOTH] / 100.0);
        match p {
            None => 0.7 * rec + 0.3 * sm,
            Some(p) => {
                let m = crate::stats::pairwise(&p) / 5.0;
                let mn = p.iter().fold(f64::INFINITY, |a, &x| if x.is_nan() || a.is_nan() { f64::NAN } else { a.min(x) });
                let weak = if m > 0.0 { npclip01(mn / m) } else { 0.0 };
                let up = p.iter().filter(|&&x| x > 0.0).count() as f64 / 5.0;
                0.35 * weak + 0.35 * rec + 0.2 * up + 0.1 * sm
            }
        }
    }

    fn fade_gone(&self, l: &Lay, r: &[f64]) -> bool {
        let (_, p0, p1) = self.paces(l, r);
        p1 > 0.0 && (p0 <= 0.0 || p1 >= FADE_OK * p0)
    }

    /// auto.Smart.J
    fn j(&self, l: &Lay, r: &[f64]) -> f64 {
        let c = &self.cur;
        if self.under_k(r) {
            return -10.0;
        }
        if self.fade_aim {
            return 0.6 * (self.steady(l, r) - self.steady(l, c)) + 0.2 * self.rel(r, c, 2 * NF + F_PROFIT, 1.0)
                + 0.2 * self.rel(r, c, 2 * NF + F_MAXDD, -1.0);
        }
        let n = self.goals.len() as f64;
        let mut j = 0.0f64;
        for (k, &(f, sign)) in self.goals.iter().enumerate() {
            let w = (n - k as f64) / (n * (n + 1.0) / 2.0);
            j += w * self.rel_o(r, c, f, sign);
        }
        let o = self.o;
        if !self.kelly_goal {
            if self.steady {
                j = 0.9 * j + 0.1 * clip1((r[o + F_KELLY] - c[o + F_KELLY]) / py_max(c[o + F_KELLY].abs(), 1e-6));
            } else {
                j = 0.8 * j + 0.2 * clip1((r[o + F_KELLY] - c[o + F_KELLY]) / py_max(c[o + F_KELLY].abs(), 1e-6));
            }
        }
        if self.steady {
            j = 0.75 * j + 0.25 * clip1((r[o + F_SHARPE] - c[o + F_SHARPE]) / py_max(c[o + F_SHARPE].abs(), 1e-6));
        } else if let (Some(a), Some(b)) = (self.recency(l, r), self.recency(l, c)) {
            j = 0.75 * j + 0.25 * clip1((a - b) / py_max(b.abs(), 1e-6));
        }
        let y = l.w + if self.nuf { 1 } else { 0 };
        let (cr, cb) = (r[y], c[y]);
        j = 0.9 * j + 0.1 * clip1((cb - cr) / py_max(cb, 1.0));
        if self.nuf {
            j += 0.5 * (self.unseen_depth(l, c) - self.unseen_depth(l, r));
        }
        j
    }

    /// 2026-12-25: how deep a quant's worst fall must be for its fitness to end below thr whatever the days still to come bring (None: no such
    /// depth, or another aim). A worst fall only grows with more days; with s = min(1, (fall − now's) ÷ now's): the shortfall takes
    /// 0.15 + 1.5 s, J is at most 1 less the fall's own part of it (goal weight × the factors around it) × (1 + s), the profitable
    /// stretches add at most 0.15, everything else only takes away
    pub(crate) fn too_deep(&self, thr: f64) -> Option<f64> {
        let c = self.cur.get(self.o + F_MAXDD).copied().unwrap_or(0.0);
        if let Some(s) = &self.strong {
            // (every other part is at most 1 and the costs only take away: the score is at most (its weight + wmin) × ln(d0 ÷ (fall + d0)))
            let w = s.w[1] + s.wmin;
            // (a correlation only takes away too: the bound holds for the non-correlated finder, 2026-12-30)
            if !thr.is_finite() || !(w > 1e-9) || thr >= 0.0 || thr < -4.0 {
                return None;
            }
            return Some(py_max(s.d0 / (thr / w).exp() - s.d0, 0.0) * (1.0 + 1e-9) + 0.02);
        }
        if self.fade_aim || !(c >= 1.0) || !thr.is_finite() {
            return None;
        }
        let n = self.goals.len() as f64;
        let w: f64 = self.goals.iter().enumerate().filter(|(_, g)| g.0 == F_MAXDD && g.1 < 0.0).map(|(k, _)| (n - k as f64) / (n * (n + 1.0) / 2.0)).sum();
        let w = w * 0.9 * 0.75 * if self.kelly_goal { 1.0 } else if self.steady { 0.9 } else { 0.8 };
        // (with the unseen-days option a shallower fade adds at most half a point)
        // (the finder takes half of the shortfall's cost: 0.075 + 0.75 s)
        let s = if self.corr_on { (1.075 + if self.nuf { 0.5 } else { 0.0 } - w - thr) / (0.75 + w) } else { (1.0 + if self.nuf { 0.5 } else { 0.0 } - w - thr) / (1.5 + w) } + 1e-6;
        if s >= 1.0 {
            return None;
        }
        Some(c * (1.0 + s.max(0.0)) + 0.02)
    }

    /// genmut.GenMut.fit — None (NaN) when too few trades on the ranked days
    fn fit(&self, l: &Lay, r: &[f64], n_terms: i64, nodes: i64) -> f64 {
        if r[F_TRADES] < self.min_trades || self.over(r) || self.under_k(r) {
            return f64::NAN;
        }
        if let Some(s) = &self.strong {
            let bs = if l.s > 0 { self.blocks(l, r) } else { &[] };
            let mut f = s.score(l, r, bs, n_terms, nodes, self.fades_in(l, r), self.o, if self.nuf { self.unseen_depth(l, r) } else { 0.0 });
            if self.corr_on {
                let cr = r[l.w + 2];
                f -= 0.1 * py_max(0.0, cr);
                if cr > self.corr_t {
                    f -= (cr - self.corr_t) / py_max(1e-9, 1.0 - self.corr_t);
                }
            }
            return f;
        }
        let c = &self.cur;
        let mut f = self.j(l, r);
        if !self.fade_aim {
            let mut short = 0.0f64;
            let (rj, cj) = (&r[self.o..], &c[self.o..]); // the part it is judged by
            if rj[F_PROFIT] < cj[F_PROFIT] {
                short += py_min(1.0, (cj[F_PROFIT] - rj[F_PROFIT]) / py_max(cj[F_PROFIT].abs(), 1.0));
            }
            if rj[F_MAXDD] > cj[F_MAXDD] {
                short += py_min(1.0, (rj[F_MAXDD] - cj[F_MAXDD]) / py_max(cj[F_MAXDD].abs(), 1.0));
            }
            if rj[F_KELLY] < cj[F_KELLY] {
                short += py_min(1.0, (cj[F_KELLY] - rj[F_KELLY]) / py_max(cj[F_KELLY].abs(), 1e-6));
            }
            let (more, miss) = if self.must.is_empty() { (0.0, 0) } else { self.missed(r) };
            short += more;
            if short > 0.0 {
                f -= (0.15 + 1.5 * short) * (if self.corr_on { 0.5 } else { 1.0 });
            }
            if miss > 0 {
                f -= 0.15 * miss as f64;
            }
        }
        if l.s > 0 {
            let up = |x: &[f64]| x.iter().filter(|&&v| v > 0.0).count() as f64 / x.len() as f64;
            f += 0.15 * (up(self.blocks(l, r)) - up(self.blocks(l, c)));
        }
        let new_fade = if self.fade_aim { self.fade_gone(l, c) && !self.fade_gone(l, r) } else { self.fades_in(l, r) && !self.fades_in(l, c) };
        if new_fade {
            f -= 0.25;
        }
        f -= 0.004 * (n_terms - self.n0).max(0) as f64;
        f -= 0.002 * nodes as f64; // round 67 step 4: each operation of a formula the search built costs a little (simpler wins)
        if self.corr_on {
            // the non-correlated finder: lower is better; above the target it costs heavily
            let cr = r[l.w + 2];
            f -= 0.1 * py_max(0.0, cr);
            if cr > self.corr_t {
                f -= (cr - self.corr_t) / py_max(1e-9, 1.0 - self.corr_t);
            }
        }
        f
    }
}

/// one candidate in a worker: → 1 ok (its row + cycles in out, its fitness), 0 not valid, or an error status
pub(crate) unsafe fn eval_one(gm: &Gm, wk: &mut Worker, g: &Genome, out: &mut Vec<f64>) -> Result<(i32, f64), i32> {
    let sw = &*gm.sw;
    for (k, &c) in g.knobs.iter().enumerate() {
        if c >= sw.vals[k].len() {
            return Err(-3);
        }
        wk.c[k] = c;
    }
    wk.geno = g as *const Genome;
    wk.omemo = &gm.omemo as *const OutMemo;
    wk.store = &gm.store as *const crate::bits::Store;
    wk.forms = gm.ft.get() as *const crate::gmform::FormTab;
    let ok = wk.one();
    wk.geno = std::ptr::null();
    if !ok? {
        return Ok((0, f64::NAN));
    }
    if wk.raced && !wk.ohit {
        out.clear();
        return Ok((1, f64::NEG_INFINITY));
    }
    let l = lay(sw);
    let vv = &*gm.val.get();
    if wk.ohit {
        out.clear();
        out.extend_from_slice(&wk.orow);
    } else {
        ext(&l, &wk.di, &wk.pnl, gm.fit.thr, &wk.row, out, &gm.fit);
        if let Some(v) = vv {
            // the training row (+ its cycles) after the plain one, so the memo holds both
            let mut tb = vec![0.0f64; v.l.w];
            crate::stats::row_need(&wk.di, &wk.pnl, &v.spec, &[], &mut tb);
            let mut t2 = Vec::new();
            ext(&v.l, &wk.di, &wk.pnl, gm.fit.thr, &tb, &mut t2, &gm.fit);
            out.extend_from_slice(&t2);
        }
        if wk.okeyed {
            gm.omemo.put(wk.okey, out);
        } else {
            gm.omemo.runs.fetch_add(1, Ordering::Relaxed);
        }
    }
    let ft = &*gm.ft.get();
    let nodes: i64 = g
        .conds
        .iter()
        .flatten()
        .flat_map(|c| c.terms.iter())
        .filter(|t| t.kind == 2)
        .map(|t| ft.f[t.id as usize].prog.iter().filter(|x| x.0 == 2).count() as i64)
        .sum();
    if let Some(v) = vv {
        // the search chooses on the training part; out = the plain row + its cycles, then the hall's score (training fitness − the
        // validation stretch's shortfall)
        let wd = l.w + gm.fit.extra();
        let tr = out[wd..].to_vec();
        // (too few trades on the ranked days for the plain fitness → not kept, as without the stretch)
        let ft = if out[F_TRADES] < gm.fit.min_trades || gm.fit.over(out) { f64::NAN } else { v.fit.fit(&v.l, &tr, g.n_terms(), nodes) };
        out.truncate(wd);
        out.push(ft - val_pen(v, &tr));
        return Ok((1, ft));
    }
    Ok((1, gm.fit.fit(&l, out, g.n_terms(), nodes)))
}

// ── FFI ──

/// the "pass all" score on (genmut.GenMut.strong_par): [profit a year, worst fall, fewest, most trades a year, 8 weights, the weakest part's
/// weight, a condition's cost, how many are free, an operation's cost, the steps]
#[no_mangle]
pub unsafe extern "C" fn lc_gm_strong(h: *mut Gm, v: *const f64, n: usize) -> i32 {
    if n == 0 {
        (*h).fit.strong = None;
        return 0;
    }
    if n != 17 {
        return -3;
    }
    let v = slice::from_raw_parts(v, n);
    let mut w = [0.0; 8];
    w.copy_from_slice(&v[4..12]);
    (*h).fit.strong = Some(Strong { p0: v[0], d0: v[1], lo: v[2], hi: v[3], w, wmin: v[12], pt: v[13], free: v[14], pn: v[15], steps: v[16] as u32 });
    0
}

/// the genes (one byte a minute each, sweep.m minutes) and the dynamic conditions: dyn = [condition id, slot] pairs; nslot = cases × 2
#[no_mangle]
pub unsafe extern "C" fn lc_gm_setup(sw: *mut Sweep, genes: *const u64, ng: usize, dynp: *const i64, nd: usize, nslot: usize) -> i32 {
    let s = &mut *sw;
    s.genes = slice::from_raw_parts(genes, ng).iter().map(|&p| p as *const u8).collect();
    let d = slice::from_raw_parts(dynp, nd * 2);
    let mx = (0..nd).map(|k| d[2 * k] as usize).max().unwrap_or(0);
    s.dynmap = vec![-1; (mx + 1).max(s.dynmap.len())];
    for k in 0..nd {
        s.dynmap[d[2 * k] as usize] = d[2 * k + 1] as i32;
    }
    s.ndyn = nslot;
    0
}

/// the fitness settings: goals [(field, sign) × ng]; flags 1 Kelly is a goal · 2 the fade aim · 16 no fade on the unseen days (judged on the whole period); cur = the quant now's row + 2 cycles
#[no_mangle]
pub unsafe extern "C" fn lc_gm_new(sw: *const Sweep, goals: *const f64, ng: usize, flags: i32, cur: *const f64, ncur: usize, n0: i64,
                                   min_trades: f64, thr: f64, nslot: usize, refs: *const f64, nref: usize, rlen: usize, corr_t: f64) -> *mut Gm {
    let g = slice::from_raw_parts(goals, ng * 2);
    let corr_on = flags & 8 != 0 && nref > 0;
    Box::into_raw(Box::new(Gm {
        sw,
        fit: Fit {
            goals: (0..ng).map(|k| (g[2 * k] as usize, g[2 * k + 1])).collect(),
            kelly_goal: flags & 1 != 0,
            fade_aim: flags & 2 != 0,
            steady: flags & 4 != 0,
            nuf: flags & 16 != 0,
            o: if flags & 16 != 0 { 2 * NF } else { 0 },
            cur: slice::from_raw_parts(cur, ncur).to_vec(),
            n0,
            min_trades,
            thr,
            corr_on,
            corr_t,
            refs: if corr_on { slice::from_raw_parts(refs, nref * rlen).to_vec() } else { Vec::new() },
            nref: if corr_on { nref } else { 0 },
            rlen,
            refid: REF_ID.fetch_add(1, Ordering::Relaxed),
            t_trades: 0.0,
            k_min: f64::NAN,
            t_cap: 0.0,
            must: Vec::new(),
            strong: None,
        },
        nk: (*sw).vals.len(),
        nslot,
        omemo: OutMemo {
            map: std::sync::Mutex::new(std::collections::HashMap::new()),
            cap: AtomicI64::new(300_000_000),
            held: AtomicI64::new(0),
            on: std::sync::atomic::AtomicBool::new(true),
            hits: AtomicI64::new(0),
            runs: AtomicI64::new(0),
        },
        store: crate::bits::Store::new(1_000_000_000),
        ft: std::cell::UnsafeCell::new(crate::gmform::FormTab::new((*sw).m)),
        prior: std::cell::UnsafeCell::new(Prior::default()),
        val: std::cell::UnsafeCell::new(None),
        replay: std::cell::UnsafeCell::new(Vec::new()),
        journal: std::cell::UnsafeCell::new(Vec::new()),
        fside: std::sync::atomic::AtomicU8::new(3),
        scope: std::sync::atomic::AtomicU8::new(3),
        fgene: std::cell::UnsafeCell::new(Vec::new()),
    }))
}

/// where the search may put formulas (mask: 1 the Entry · 2 the Exit · 3 both) and which genes are ready-made formulas (flags[g] = 1)
#[no_mangle]
pub unsafe extern "C" fn lc_gm_fside(h: *const Gm, mask: i32, flags: *const u8, n: usize) {
    (*h).fside.store((mask & 3) as u8, Ordering::Relaxed);
    let sc = ((mask >> 2) & 3) as u8; // (bits 2 – 3: the focus; 0 = both)
    (*h).scope.store(if sc == 0 { 3 } else { sc }, Ordering::Relaxed);
    let v = &mut *(*h).fgene.get();
    v.clear();
    if n > 0 && !flags.is_null() {
        v.extend(slice::from_raw_parts(flags, n).iter().map(|&x| x != 0));
    }
}

/// a paused search's journal for the next lc_gm_search (empty / len 0: none) — the search replays it: the same quants, their results taken
/// from it instead of being run again, so it reaches the pause point exactly as it was and carries on
#[no_mangle]
pub unsafe extern "C" fn lc_gm_replay(h: *const Gm, buf: *const u8, len: usize) {
    let v = &mut *(*h).replay.get();
    v.clear();
    if len > 0 && !buf.is_null() {
        v.extend_from_slice(slice::from_raw_parts(buf, len));
    }
}

/// the journal of the last search that stopped for a pause → its length; copied into buf when cap is large enough
#[no_mangle]
pub unsafe extern "C" fn lc_gm_journal(h: *const Gm, buf: *mut u8, cap: usize) -> i64 {
    let v = &*(*h).journal.get();
    if !buf.is_null() && cap >= v.len() {
        std::ptr::copy_nonoverlapping(v.as_ptr(), buf, v.len());
    }
    v.len() as i64
}

/// 2026-12-26 (owner: "find out why some mutations are slow" · "a proper trade count"): the most trades on the ranked days a quant may have —
/// one past it is not kept, and the search stops working it out at that trade (Worker.tcap)
#[no_mangle]
pub unsafe extern "C" fn lc_gm_cap(h: *mut Gm, cap: f64) {
    if !h.is_null() {
        (*h).fit.t_cap = if cap > 0.0 { cap.floor() } else { 0.0 };
    }
}

/// the goal targets (owner 2026-12-15): trades > 0 = "trades around N"; kmin not NaN = "Kelly at least K" (auto.Smart.tg)
#[no_mangle]
pub unsafe extern "C" fn lc_gm_targets(h: *mut Gm, trades: f64, kmin: f64) -> i32 {
    if h.is_null() {
        return -1;
    }
    (*h).fit.t_trades = if trades > 0.0 { trades } else { 0.0 };
    (*h).fit.k_min = kmin;
    0
}

/// the ticked conditions of a focus run (optimise.musts): (field, sign) × n
#[no_mangle]
pub unsafe extern "C" fn lc_gm_must(h: *mut Gm, v: *const f64, n: usize) -> i32 {
    if h.is_null() {
        return -1;
    }
    let v = slice::from_raw_parts(v, n * 2);
    (*h).fit.must = (0..n).map(|k| (v[2 * k] as usize, v[2 * k + 1])).collect();
    0
}

#[no_mangle]
pub unsafe extern "C" fn lc_gm_free(h: *mut Gm) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// many candidates on `threads` threads (the check against the Python engine; the search's own batches later): flat genomes with their
/// offsets (n + 1) → rows (n × (width + 2)), fit (n), state (n: 1 ok · 0 not valid). Status 0 or the first error
#[no_mangle]
pub unsafe extern "C" fn lc_gm_eval(h: *const Gm, flat: *const i64, offs: *const i64, n: usize, threads: usize, rows: *mut f64, fit: *mut f64,
                                    state: *mut i32) -> i32 {
    let gm = &*h;
    let sw = &*gm.sw;
    let o = slice::from_raw_parts(offs, n + 1);
    let total = o[n] as usize;
    let fv = slice::from_raw_parts(flat, total);
    let wd = sw.width + gm.fit.extra();
    let (ra, fa, sa) = (rows as usize, fit as usize, state as usize);
    let mut fids: Vec<u32> = Vec::new();
    for k in 0..n {
        match decode(&fv[o[k] as usize..o[k + 1] as usize], gm.nk, gm.nslot) {
            Ok(g) => form_ids(&g, &mut fids),
            Err(e) => return e,
        }
    }
    if let Err(e) = (*gm.ft.get()).ensure(&fids, threads) {
        return e;
    }
    gm.store.next();
    let st = AtomicI64::new(0);
    let next = AtomicI64::new(0);
    let (st, next) = (&st, &next);
    std::thread::scope(|sc| {
        for _ in 0..threads.max(1).min(n.max(1)) {
            sc.spawn(move || {
                let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<(), i32> {
                    let mut wk = Worker::new(sw);
                    wk.full = true;
                    let mut out = Vec::with_capacity(wd);
                    loop {
                        let k = next.fetch_add(1, Ordering::Relaxed) as usize;
                        if k >= n || st.load(Ordering::Relaxed) != 0 {
                            return Ok(());
                        }
                        let g = decode(&fv[o[k] as usize..o[k + 1] as usize], gm.nk, gm.nslot)?;
                        let (s, f) = eval_one(gm, &mut wk, &g, &mut out)?;
                        *(sa as *mut i32).add(k) = s;
                        *(fa as *mut f64).add(k) = f;
                        if s == 1 {
                            std::ptr::copy_nonoverlapping(out.as_ptr(), (ra as *mut f64).add(k * wd), wd);
                        }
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

/// options: 1 "same output → skip" on / off · 2 its memory in MB · 3 empty it
#[no_mangle]
pub unsafe extern "C" fn lc_gm_opt(h: *const Gm, k: i32, v: i64) {
    let gm = &*h;
    match k {
        1 => gm.omemo.on.store(v != 0, Ordering::Relaxed),
        2 => gm.omemo.cap.store(v.max(1) * 1_000_000, Ordering::Relaxed),
        3 => gm.omemo.clear(),
        4 => gm.store.cap.store(v.max(1) * 1_000_000, Ordering::Relaxed),
        _ => {}
    }
}

/// [kernel runs, candidates that took an earlier run's row] since the last call, then reset
#[no_mangle]
pub unsafe extern "C" fn lc_gm_stats(h: *const Gm, out: *mut i64) {
    let gm = &*h;
    *out = gm.omemo.runs.swap(0, Ordering::Relaxed);
    *out.add(1) = gm.omemo.hits.swap(0, Ordering::Relaxed);
}

/// the formulas a genome reads
pub(crate) fn form_ids(g: &Genome, out: &mut Vec<u32>) {
    for c in g.conds.iter().flatten() {
        for t in &c.terms {
            if t.kind == 2 {
                out.push(t.id);
            }
        }
    }
}

/// round 67: the bank the search's formulas are built from — nb float64 arrays of sweep.m minutes (pointers), each with its class
/// (gmform: 0 an oscillator, 1 a side / yes-no, 2 a %, 3 a ratio) and the gene it is; lo … hi = the ranked days' minutes (the levels);
/// cap_mb = the formulas' bytes held at most
#[no_mangle]
pub unsafe extern "C" fn lc_gm_bank(h: *const Gm, ptrs: *const u64, nb: usize, cls: *const i64, gene: *const i64, lo: usize, hi: usize,
                                    cap_mb: i64) -> i32 {
    let ft = &mut *(*h).ft.get();
    let p = slice::from_raw_parts(ptrs, nb);
    let c = slice::from_raw_parts(cls, nb);
    let g = slice::from_raw_parts(gene, nb);
    ft.bank.ptrs = p.iter().map(|&x| x as *const f64).collect();
    ft.bank.cls = c.iter().map(|&x| x as u8).collect();
    ft.bank.gene = g.iter().map(|&x| x as u32).collect();
    ft.bank.by = Default::default();
    ft.bank.of_gene.clear();
    for k in 0..nb {
        if c[k] < 0 || c[k] > 3 {
            return -3;
        }
        ft.bank.by[c[k] as usize].push(k as u32);
        ft.bank.of_gene.insert(g[k] as u32, k as u32);
    }
    ft.lo = lo;
    ft.hi = hi;
    ft.cap = (cap_mb.max(64) as usize) * 1_000_000;
    0
}

/// a formula given as a postfix program (the CHECK's random formulas) → its id (worked out now), or an error status
#[no_mangle]
pub unsafe extern "C" fn lc_gm_form_add(h: *const Gm, prog: *const f64, nprog: usize, threads: usize) -> i64 {
    let ft = &mut *(*h).ft.get();
    let p = slice::from_raw_parts(prog, nprog * 2);
    let pr: Vec<(u8, f64)> = (0..nprog).map(|k| (p[2 * k] as u8, p[2 * k + 1])).collect();
    let t = match crate::gmform::T::from_prog(&pr) {
        Some(t) => t,
        None => return -3,
    };
    let mut lv = Vec::new();
    t.bank_leaves(&mut lv);
    if lv.iter().any(|&i| i as usize >= ft.bank.ptrs.len()) {
        return -3;
    }
    let id = ft.intern(t);
    match ft.ensure(&[id], threads) {
        Ok(()) => id as i64,
        Err(e) => e as i64,
    }
}

/// a formula's program and levels (to write it as a Math item): out = [program length, levels, says nothing (1), held (1)]
#[no_mangle]
pub unsafe extern "C" fn lc_gm_form_info(h: *const Gm, id: i64, prog: *mut f64, pcap: usize, lv: *mut f64, lcap: usize, out: *mut i64) -> i32 {
    let ft = &*(*h).ft.get();
    let e = match ft.f.get(id as usize) {
        Some(e) => e,
        None => return -3,
    };
    if e.prog.len() * 2 > pcap || e.lv.len() > lcap {
        return -8;
    }
    for (k, &(a, b)) in e.prog.iter().enumerate() {
        *prog.add(2 * k) = a as f64;
        *prog.add(2 * k + 1) = b;
    }
    std::ptr::copy_nonoverlapping(e.lv.as_ptr(), lv, e.lv.len());
    *out = e.prog.len() as i64;
    *out.add(1) = e.lv.len() as i64;
    *out.add(2) = e.dead as i64;
    *out.add(3) = e.bytes.is_some() as i64;
    0
}

/// (tests) the formulas held whose levels or bytes are not the whole-array way's
#[no_mangle]
pub unsafe extern "C" fn lc_gm_form_check(h: *const Gm) -> i64 {
    (*(*h).ft.get()).check() as i64
}

/// [formulas made, worked out (first time), bytes held, the bank's values]
#[no_mangle]
pub unsafe extern "C" fn lc_gm_form_stats(h: *const Gm, out: *mut i64) {
    let ft = &*(*h).ft.get();
    *out = ft.f.len() as i64;
    *out.add(1) = ft.computed;
    *out.add(2) = ft.bytes as i64;
    *out.add(3) = ft.bank.ptrs.len() as i64;
}

/// the screen's answer (gmplan.screen): per gene a score 0 … 1, and seeds = (gene, op, level) × ns
#[no_mangle]
pub unsafe extern "C" fn lc_gm_prior(h: *const Gm, gw: *const f64, ng: usize, seeds: *const i64, ns: usize) {
    let p = &mut *(*h).prior.get();
    p.gene = slice::from_raw_parts(gw, ng).to_vec();
    let sd = slice::from_raw_parts(seeds, ns * 3);
    p.seeds = (0..ns).map(|k| (sd[3 * k] as u32, sd[3 * k + 1] as u8, sd[3 * k + 2] as u8)).collect();
}
