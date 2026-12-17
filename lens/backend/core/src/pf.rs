//! pf.rs — the portfolio manager's lot search (owner 2026-12-17: "the 1 crore permutation and combination engine to bring the best
//! portfolio … the best Kelly, the steadiest, the best standard deviation, less drawdown along with the proper diversification … even for
//! ₹100 Cr … the engine in Rust").
//!
//! Input: the quants' day-by-day numbers at 1 unit (the quant as built) on the common days — profit, the day's worst point, the money tied
//! up, and per day the winning / losing trades' counts and sums (for the Kelly number) — the shrunk covariance of the daily profits, each
//! quant's group (look-alike quants) and its capacity (the most units the market fills).
//! The search: integer units per quant (0 = left out), simulated annealing with moves of one quant (±1, ±5 %, ±25 %) or a risk-neutral swap
//! between two, every move worked out incrementally (one quant's column, O(days)). Run on the real history, on its first 70 %, and on R
//! made-up histories of each (blocks of 10 real days drawn at random — the resampled pick: the lots that win in most histories, not the one
//! history). Python averages the made-up histories' lots and reports every number with its own reference evaluation (engine/pf.py), which
//! this file follows term for term (the tests compare the two).
//!
//! Rules every candidate must keep (hard): the worst fall inside a day ≤ the limit · the busiest day's money + the limit ≤ the capital ·
//! units ≤ capacity. Soft (a penalty in the objective — integer lots make a hard share rule unreachable for small portfolios): one quant ≤
//! qcap of the risk · one group ≤ gcap. The goal: see `objective`.
use std::slice;
use std::sync::atomic::{AtomicUsize, Ordering};

pub const NMET: usize = 18;
const BLOCK: usize = 10;
const MONTH: usize = 21;

struct Base<'a> {
    d: usize,
    q: usize,
    p: &'a [f64],   // Q × D, column by column: p[j * d + t]
    lo: &'a [f64],
    k: &'a [f64],
    kw: &'a [f64],  // Q × D × 4: wins, win sum, losses, loss sum
    mon: &'a [i32], // calendar month id of each day (0 …)
    cov: &'a [f64], // Q × Q
    sig: Vec<f64>,
    grp: &'a [i32],
    ng: usize,
    cap: &'a [f64],
    side: &'a [i32], // +1 long (CE bought, PE sold, future bought), −1 short, 0 both ways — for the shared capital
}

#[derive(Clone, Copy)]
struct Par {
    capital: f64,
    limit: f64,
    qcap: f64,
    gcap: f64,
    drf: f64,
    eps: f64,
    floor_rate: f64, // profit a day the goal must keep (0 = none) — soft, heavily weighted
    share: bool,     // long and short share the capital: the day's money = the larger side + the both-ways quants (owner 2026-12-17)
    goal: i32,
}

struct Hist {
    idx: Vec<u32>,
    mon: Vec<u32>,
    nm: usize,
    mu: Vec<f64>,
    kel: Vec<[f64; 4]>,
}

impl Hist {
    fn real(b: &Base, len: usize) -> Hist {
        let idx: Vec<u32> = (0..len as u32).collect();
        let m0 = if len > 0 { b.mon[0] } else { 0 };
        let mon: Vec<u32> = (0..len).map(|t| (b.mon[t] - m0) as u32).collect();
        Hist::make(b, idx, mon)
    }
    fn boot(b: &Base, len: usize, rng: &mut Rng) -> Hist {
        let mut idx = Vec::with_capacity(len);
        let hi = if len > BLOCK { len - BLOCK + 1 } else { 1 };
        while idx.len() < len {
            let s = (rng.next() % hi as u64) as usize;
            for k in 0..BLOCK {
                if idx.len() == len {
                    break;
                }
                idx.push((s + k).min(len - 1) as u32);
            }
        }
        let mon: Vec<u32> = (0..len).map(|t| (t / MONTH) as u32).collect();
        Hist::make(b, idx, mon)
    }
    fn make(b: &Base, idx: Vec<u32>, mon: Vec<u32>) -> Hist {
        let nm = mon.iter().max().map(|m| *m as usize + 1).unwrap_or(0);
        let n = idx.len().max(1) as f64;
        let mut mu = vec![0.0; b.q];
        let mut kel = vec![[0.0; 4]; b.q];
        for j in 0..b.q {
            let col = &b.p[j * b.d..(j + 1) * b.d];
            let mut s = 0.0;
            for &t in &idx {
                s += col[t as usize];
                let w = &b.kw[(j * b.d + t as usize) * 4..(j * b.d + t as usize) * 4 + 4];
                for c in 0..4 {
                    kel[j][c] += w[c];
                }
            }
            mu[j] = s / n;
        }
        Hist { idx, mon, nm, mu, kel }
    }
}

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn f(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }
}

/// the state of one candidate on one history: units, the portfolio's day series and cov · n
struct St {
    n: Vec<f64>,
    s: Vec<f64>,
    lo: Vec<f64>,
    k: Vec<f64>,  // the long side's money (side +1)
    ks: Vec<f64>, // the short side's (−1)
    kb: Vec<f64>, // both ways (0)
    c: Vec<f64>,
    ms: Vec<f64>,
    cum: Vec<f64>,
}

impl St {
    fn new(b: &Base, h: &Hist) -> St {
        let dd = h.idx.len();
        St { n: vec![0.0; b.q], s: vec![0.0; dd], lo: vec![0.0; dd], k: vec![0.0; dd], ks: vec![0.0; dd], kb: vec![0.0; dd], c: vec![0.0; b.q],
             ms: vec![0.0; h.nm], cum: vec![0.0; dd] }
    }
    fn add(&mut self, b: &Base, h: &Hist, j: usize, delta: f64) {
        if delta == 0.0 {
            return;
        }
        self.n[j] += delta;
        let (cp, cl, ck) = (&b.p[j * b.d..(j + 1) * b.d], &b.lo[j * b.d..(j + 1) * b.d], &b.k[j * b.d..(j + 1) * b.d]);
        let km = match b.side[j] { 1 => &mut self.k, -1 => &mut self.ks, _ => &mut self.kb };
        for (t, &ix) in h.idx.iter().enumerate() {
            let ix = ix as usize;
            self.s[t] += delta * cp[ix];
            self.lo[t] += delta * cl[ix];
            km[t] += delta * ck[ix];
        }
        for i in 0..b.q {
            self.c[i] += delta * b.cov[i * b.q + j];
        }
    }
    fn rebuild(&mut self, b: &Base, h: &Hist) {
        let n = self.n.clone();
        for v in self.s.iter_mut().chain(self.lo.iter_mut()).chain(self.k.iter_mut()).chain(self.ks.iter_mut()).chain(self.kb.iter_mut()).chain(self.c.iter_mut()) {
            *v = 0.0;
        }
        for v in self.n.iter_mut() {
            *v = 0.0;
        }
        for j in 0..b.q {
            self.add(b, h, j, n[j]);
        }
    }
}

/// every number of one candidate (the same order as pf.py METRICS):
/// 0 profit · 1 max drawdown on the closes · 2 the worst fall inside a day · 3 the busiest day's money · 4 losing months · 5 months ·
/// 6 the worst month · 7 loss depth (losing months' losses ÷ winning months' gains, ≤ 1) · 8 Sharpe · 9 the daily standard deviation ·
/// 10 steadiness (R² of the curve, 0 when it lost) · 11 Kelly fraction · 12 diversification ratio · 13 the largest quant's risk share ·
/// 14 the largest group's risk share · 15 the objective · 16 feasible (1 / 0) · 17 days
fn metrics(b: &Base, h: &Hist, st: &mut St, par: &Par, out: &mut [f64; NMET]) {
    let dd = h.idx.len();
    for v in st.ms.iter_mut() {
        *v = 0.0;
    }
    let (mut cum, mut peak, mut ddc, mut peakp, mut ddi, mut money) = (0.0f64, 0.0f64, 0.0f64, 0.0f64, 0.0f64, 0.0f64);
    let mut sum = 0.0;
    for t in 0..dd {
        let x = st.s[t];
        let prev = cum;
        if prev > peakp {
            peakp = prev;
        }
        let tr = prev + st.lo[t];
        if peakp - tr > ddi {
            ddi = peakp - tr;
        }
        cum += x;
        st.cum[t] = cum;
        if cum > peak {
            peak = cum;
        }
        if peak - cum > ddc {
            ddc = peak - cum;
        }
        let mt = if par.share { st.k[t].max(st.ks[t]) + st.kb[t] } else { st.k[t] + st.ks[t] + st.kb[t] };
        if mt > money {
            money = mt;
        }
        st.ms[h.mon[t] as usize] += x;
        sum += x;
    }
    let profit = cum;
    let nf = dd.max(1) as f64;
    let mean = sum / nf;
    let (mut var, mut tc, mut cc) = (0.0, 0.0, 0.0);
    let tm = (nf + 1.0) / 2.0;
    let cm = st.cum.iter().take(dd).sum::<f64>() / nf;
    let mut tt = 0.0;
    for t in 0..dd {
        let e = st.s[t] - mean;
        var += e * e;
        let a = (t + 1) as f64 - tm;
        let c = st.cum[t] - cm;
        tc += a * c;
        tt += a * a;
        cc += c * c;
    }
    let sd = if dd > 1 { (var / (nf - 1.0)).sqrt() } else { 0.0 };
    let sharpe = if sd > 0.0 { mean / sd * 252f64.sqrt() } else { 0.0 };
    let steady = if profit > 0.0 && tt > 0.0 && cc > 0.0 && tc > 0.0 { tc * tc / (tt * cc) } else { 0.0 };
    let (mut lm, mut worst, mut pos, mut neg) = (0.0, 0.0f64, 0.0, 0.0);
    for &m in st.ms.iter() {
        if m < 0.0 {
            lm += 1.0;
            neg -= m;
        } else {
            pos += m;
        }
        if m < worst {
            worst = m;
        }
    }
    let depth = if pos > 0.0 { (neg / pos).min(1.0) } else if neg > 0.0 { 1.0 } else { 0.0 };
    // Kelly over the trades of the quants in play (results' kellyScore before × 5)
    let (mut w, mut l, mut ws, mut ls) = (0.0, 0.0, 0.0, 0.0);
    for j in 0..b.q {
        if st.n[j] > 0.0 {
            let kk = h.kel[j];
            w += kk[0];
            ws += st.n[j] * kk[1];
            l += kk[2];
            ls += st.n[j] * kk[3];
        }
    }
    let kelly = if w + l > 0.0 {
        let wr = w / (w + l);
        let aw = if w > 0.0 { ws / w } else { 0.0 };
        let al = if l > 0.0 { -ls / l } else { 0.0 };
        if al <= 0.0 { wr } else if aw <= 0.0 { 0.0 } else { wr - (1.0 - wr) / (aw / al) }
    } else {
        0.0
    };
    // risk shares from the shrunk covariance
    let mut v = 0.0;
    let mut sn = 0.0;
    for j in 0..b.q {
        v += st.n[j] * st.c[j];
        sn += st.n[j] * b.sig[j];
    }
    let (mut mx, mut mg, mut dr) = (0.0f64, 0.0f64, 0.0);
    if v > 0.0 {
        dr = sn / v.sqrt();
        let mut gs = vec![0.0; b.ng.max(1)];
        for j in 0..b.q {
            let sh = st.n[j] * st.c[j] / v;
            if sh > mx {
                mx = sh;
            }
            let g = b.grp[j].max(0) as usize;
            if g < gs.len() {
                gs[g] += sh;
            }
        }
        for &g in &gs {
            if g > mg {
                mg = g;
            }
        }
    }
    let feas = ddi <= par.limit + 1e-9 && money + par.limit <= par.capital + 1e-9;
    out[0] = profit;
    out[1] = ddc;
    out[2] = ddi;
    out[3] = money;
    out[4] = lm;
    out[5] = h.nm as f64;
    out[6] = worst;
    out[7] = depth;
    out[8] = sharpe;
    out[9] = sd;
    out[10] = steady;
    out[11] = kelly;
    out[12] = dr;
    out[13] = mx;
    out[14] = mg;
    out[16] = if feas { 1.0 } else { 0.0 };
    out[17] = dd as f64;
    out[15] = objective(out, par);
}

/// the goals (pf.py GOALS): 0 balanced · 1 best Kelly · 2 steadiest · 3 lowest volatility · 4 least drawdown · 5 most diversified ·
/// 6 fewest losing months. The goal's own number decides; the profit only breaks near-ties (at most eps of it), so the lots grow
/// until the first rule stops them. Goals 3 and 4 keep a profit floor (a share of the balanced portfolio's profit) instead.
fn objective(m: &[f64; NMET], par: &Par) -> f64 {
    let (profit, ddc, lm, nm, depth, sd, steady, kelly, dr) = (m[0], m[1], m[4], m[5].max(1.0), m[7], m[9], m[10], m[11], m[12]);
    let lim = par.limit.max(1e-9);
    let years = (m[17] / 252.0).max(1e-9);
    let py = profit / years;
    let drf = if par.drf > 0.0 { (dr / par.drf).min(1.0) } else { 1.0 };
    let prim = match par.goal {
        0 => {
            if profit > 0.0 {
                py / ddc.max(0.01 * lim) * steady * (1.0 - lm / nm) * drf
            } else {
                profit / lim
            }
        }
        1 => kelly * drf,
        2 => steady * drf,
        3 => -sd / lim,
        4 => -ddc / lim,
        5 => {
            if profit > 0.0 {
                dr
            } else {
                profit / lim
            }
        }
        _ => (1.0 - lm / nm - 0.25 * depth) * drf,
    };
    // the risk spread (one quant ≤ qcap, one look-alike group ≤ gcap): a penalty in proportion to the goal's own size — 10 % over costs 40 %
    let over = (m[13] - par.qcap).max(0.0) + (m[14] - par.gcap).max(0.0);
    let mut j = prim + prim.abs().max(1e-3) * par.eps * (py / lim).tanh() - prim.abs().max(1e-3) * 4.0 * over;
    if par.floor_rate > 0.0 {
        let floor = par.floor_rate * m[17];
        if profit < floor {
            j -= 10.0 * (floor - profit) / lim;
        }
    }
    j
}

fn search(b: &Base, h: &Hist, par: &Par, budget: usize, seed: u64, out: &mut [f64]) -> f64 {
    let q = b.q;
    let mut rng = Rng(seed);
    let mut st = St::new(b, h);
    let mut m = [0.0; NMET];
    // the start: units in proportion to 1 ÷ risk for the quants that made money here, scaled up while every rule holds
    let w: Vec<f64> = (0..q).map(|j| if h.mu[j] > 0.0 && b.sig[j] > 0.0 && b.cap[j] >= 1.0 { 1.0 / b.sig[j] } else { 0.0 }).collect();
    let wmax = w.iter().cloned().fold(0.0, f64::max);
    let mut evals = 0usize;
    if wmax > 0.0 {
        let set = |st: &mut St, f: f64| {
            for j in 0..q {
                let target = (f * w[j] / wmax).round().min(b.cap[j]).max(0.0);
                let d = target - st.n[j];
                st.add(b, h, j, d);
            }
        };
        let (mut lo, mut hi) = (0.0f64, 1.0f64);
        loop {
            set(&mut st, hi);
            metrics(b, h, &mut st, par, &mut m);
            evals += 1;
            if m[16] < 0.5 || hi > 1e7 {
                break;
            }
            lo = hi;
            hi *= 2.0;
        }
        for _ in 0..30 {
            if hi - lo <= 0.5 {
                break;
            }
            let mid = 0.5 * (lo + hi);
            set(&mut st, mid);
            metrics(b, h, &mut st, par, &mut m);
            evals += 1;
            if m[16] > 0.5 {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        set(&mut st, lo);
    }
    st.rebuild(b, h);
    metrics(b, h, &mut st, par, &mut m);
    if m[16] < 0.5 {
        // nothing fits (e.g. one unit already breaks a rule): start empty
        for j in 0..q {
            let d = -st.n[j];
            st.add(b, h, j, d);
        }
        st.rebuild(b, h);
        metrics(b, h, &mut st, par, &mut m);
    }
    let mut cur = m[15];
    let mut best = cur;
    let mut best_n = st.n.clone();
    let movable: Vec<usize> = (0..q).filter(|&j| b.cap[j] >= 1.0).collect();
    if movable.is_empty() || budget <= evals {
        out[..q].copy_from_slice(&best_n);
        return best;
    }
    let left = budget - evals;
    let t0 = 0.05 * cur.abs().max(1e-3);
    let decay = (1e-4f64).ln() / left as f64;
    let mut accepted = 0usize;
    for it in 0..left {
        let temp = t0 * (decay * it as f64).exp();
        let j = movable[(rng.next() % movable.len() as u64) as usize];
        let nj = st.n[j];
        let r = rng.f();
        let mag = if nj < 1.0 || r < 0.5 { 1.0 } else if r < 0.8 { (0.05 * nj).round().max(1.0) } else { (0.25 * nj).round().max(1.0) };
        let up = rng.f() < 0.5;
        let dj = if up { mag.min(b.cap[j] - nj) } else { -mag.min(nj) };
        if dj == 0.0 {
            continue;
        }
        // a quarter of the moves also move another quant the other way, by about the same risk
        let mut k2 = usize::MAX;
        let mut dk = 0.0;
        if movable.len() > 1 && rng.f() < 0.25 {
            let k = movable[(rng.next() % movable.len() as u64) as usize];
            if k != j && b.sig[k] > 0.0 {
                let want = (-dj * b.sig[j] / b.sig[k]).round();
                let want = if want == 0.0 { -dj.signum() } else { want };
                let d = if want > 0.0 { want.min(b.cap[k] - st.n[k]) } else { -(-want).min(st.n[k]) };
                if d != 0.0 {
                    k2 = k;
                    dk = d;
                }
            }
        }
        st.add(b, h, j, dj);
        if k2 != usize::MAX {
            st.add(b, h, k2, dk);
        }
        metrics(b, h, &mut st, par, &mut m);
        let ok = m[16] > 0.5 && (m[15] >= cur || rng.f() < ((m[15] - cur) / temp).exp());
        if ok {
            cur = m[15];
            accepted += 1;
            if cur > best {
                best = cur;
                best_n.copy_from_slice(&st.n);
            }
            if accepted % 512 == 0 {
                st.rebuild(b, h);
            }
        } else {
            if k2 != usize::MAX {
                st.add(b, h, k2, -dk);
            }
            st.add(b, h, j, -dj);
        }
    }
    out[..q].copy_from_slice(&best_n);
    best
}

unsafe fn base<'a>(d: usize, q: usize, p: *const f64, lo: *const f64, k: *const f64, kw: *const f64, mon: *const i32, cov: *const f64,
                   grp: *const i32, ng: usize, cap: *const f64, side: *const i32) -> Base<'a> {
    let cov_s = slice::from_raw_parts(cov, q * q);
    let sig = (0..q).map(|j| cov_s[j * q + j].max(0.0).sqrt()).collect();
    Base {
        d,
        q,
        p: slice::from_raw_parts(p, q * d),
        lo: slice::from_raw_parts(lo, q * d),
        k: slice::from_raw_parts(k, q * d),
        kw: slice::from_raw_parts(kw, q * d * 4),
        mon: slice::from_raw_parts(mon, d),
        cov: cov_s,
        sig,
        grp: slice::from_raw_parts(grp, q),
        ng,
        cap: slice::from_raw_parts(cap, q),
        side: slice::from_raw_parts(side, q),
    }
}

fn par_of(pp: &[f64], goal: i32) -> Par {
    Par { capital: pp[0], limit: pp[1], qcap: pp[2], gcap: pp[3], drf: pp[4], eps: pp[5], floor_rate: pp[6], share: pp[7] > 0.5, goal }
}

/// every number of one set of units on the real history's first `len` days (the tests compare it with pf.py's evaluate)
#[no_mangle]
pub unsafe extern "C" fn lc_pf_eval(d: usize, q: usize, p: *const f64, lo: *const f64, k: *const f64, kw: *const f64, mon: *const i32,
                                    cov: *const f64, grp: *const i32, ng: usize, cap: *const f64, side: *const i32, pp: *const f64, goal: i32,
                                    len: usize, n: *const f64, out: *mut f64) -> i32 {
    let r = std::panic::catch_unwind(|| {
        let b = base(d, q, p, lo, k, kw, mon, cov, grp, ng, cap, side);
        let par = par_of(slice::from_raw_parts(pp, 8), goal);
        let h = Hist::real(&b, len.min(d));
        let mut st = St::new(&b, &h);
        let nn = slice::from_raw_parts(n, q);
        for j in 0..q {
            st.add(&b, &h, j, nn[j]);
        }
        let mut m = [0.0; NMET];
        metrics(&b, &h, &mut st, &par, &mut m);
        slice::from_raw_parts_mut(out, NMET).copy_from_slice(&m);
    });
    if r.is_ok() { 0 } else { -9 }
}

/// the lot search for one goal on 2 + 2R histories, on `threads` threads: 0 = the real history, 1 = its first `first` days, 2 … R+1 = made-up
/// histories of the whole, R+2 … 2R+1 = made-up histories of the first part. out = (2 + 2R) × Q units, jout = each one's objective.
/// `budget` = evaluations for each history. Deterministic for a seed (each history its own random stream, whatever the threads).
#[no_mangle]
pub unsafe extern "C" fn lc_pf_search(d: usize, q: usize, p: *const f64, lo: *const f64, k: *const f64, kw: *const f64, mon: *const i32,
                                      cov: *const f64, grp: *const i32, ng: usize, cap: *const f64, side: *const i32, pp: *const f64, goal: i32,
                                      first: usize, r: usize, budget: usize, seed: u64, threads: usize, out: *mut f64, jout: *mut f64) -> i32 {
    let res = std::panic::catch_unwind(|| {
        let b = base(d, q, p, lo, k, kw, mon, cov, grp, ng, cap, side);
        let par = par_of(slice::from_raw_parts(pp, 8), goal);
        let tasks = 2 + 2 * r;
        let outs = slice::from_raw_parts_mut(out, tasks * q);
        let js = slice::from_raw_parts_mut(jout, tasks);
        let next = AtomicUsize::new(0);
        let first = first.clamp(1, d);
        let chunks: Vec<std::sync::Mutex<(&mut [f64], &mut f64)>> =
            outs.chunks_mut(q.max(1)).zip(js.iter_mut()).map(|(a, b)| std::sync::Mutex::new((a, b))).collect();
        std::thread::scope(|sc| {
            for _ in 0..threads.max(1).min(tasks) {
                sc.spawn(|| loop {
                    let t = next.fetch_add(1, Ordering::Relaxed);
                    if t >= tasks {
                        break;
                    }
                    let s = seed ^ (0xA24B_AED4_963E_E407u64.wrapping_mul(t as u64 + 1)) ^ ((goal as u64) << 56);
                    let mut rng = Rng(s);
                    let h = match t {
                        0 => Hist::real(&b, d),
                        1 => Hist::real(&b, first),
                        _ if t < 2 + r => Hist::boot(&b, d, &mut rng),
                        _ => Hist::boot(&b, first, &mut rng),
                    };
                    let mut buf = vec![0.0; q];
                    let j = search(&b, &h, &par, budget, rng.next(), &mut buf);
                    let mut g = chunks[t].lock().unwrap();
                    g.0.copy_from_slice(&buf);
                    *g.1 = j;
                });
            }
        });
    });
    if res.is_ok() { 0 } else { -9 }
}

/// every number of many lot sets (rows of `n`, k × Q) on the real history's first `len` days, on `threads` threads → out (k × NMET) — the
/// lot sizing's scans and the auto search (owner 2026-12-17: "use the Rust engine even for the small combinations")
#[no_mangle]
pub unsafe extern "C" fn lc_pf_batch(d: usize, q: usize, p: *const f64, lo: *const f64, k: *const f64, kw: *const f64, mon: *const i32,
                                     cov: *const f64, grp: *const i32, ng: usize, cap: *const f64, side: *const i32, pp: *const f64, goal: i32,
                                     len: usize, n: *const f64, rows: usize, threads: usize, out: *mut f64) -> i32 {
    let r = std::panic::catch_unwind(|| {
        if rows == 0 {
            return;
        }
        let b = base(d, q, p, lo, k, kw, mon, cov, grp, ng, cap, side);
        let par = par_of(slice::from_raw_parts(pp, 8), goal);
        let h = Hist::real(&b, len.min(d));
        let nn = slice::from_raw_parts(n, rows * q);
        let outs = slice::from_raw_parts_mut(out, rows * NMET);
        let th = threads.max(1).min(rows);
        let per = (rows + th - 1) / th;
        std::thread::scope(|sc| {
            for (ci, chunk) in outs.chunks_mut(per * NMET).enumerate() {
                let (b, h, par) = (&b, &h, &par);
                sc.spawn(move || {
                    let mut st = St::new(b, h);
                    let mut m = [0.0; NMET];
                    for (ri, o) in chunk.chunks_mut(NMET).enumerate() {
                        let row = ci * per + ri;
                        let want = &nn[row * q..(row + 1) * q];
                        for j in 0..q {
                            let dlt = want[j] - st.n[j];
                            st.add(b, h, j, dlt);
                        }
                        if ri % 64 == 63 {
                            st.rebuild(b, h);
                        }
                        metrics(b, h, &mut st, par, &mut m);
                        o.copy_from_slice(&m);
                    }
                });
            }
        });
    });
    if r.is_ok() { 0 } else { -9 }
}
