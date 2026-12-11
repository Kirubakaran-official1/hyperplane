//! A tested setting's result numbers — engine/optimise.py `numbers` and `Search.row`, line for line, with numpy 2's own arithmetic:
//!   · np.sum / mean / std: pairwise summation inside chunks of 8,192 values, the chunks added in order from 0 (numpy's reduction buffer;
//!     checked on 1,590 arrays of 0 – 100,001 values, scratchpad np_sum_probe.py) — `np_sum`
//!   · np.cumsum and np.bincount(weights): added in order
//!   · x ** 3 / x ** 4: the C library's pow (as numpy); x ** 2: x * x
//!   · round(x, n): Python's (pyf::py_round)
//!   · the straightness of the profit curve (np.corrcoef in today's numbers) with exactly rounded sums (Python's math.fsum algorithm) —
//!     np.corrcoef's dot product goes through BLAS, whose summation order differs between computers; optimise._corr_line is the same

use crate::pyf::py_round;

const FIELDS: usize = 11; // profit, trades, win_pct, sharpe, max_dd, kelly, ratio, smooth, best_day, skew, kurt

/// numpy's pairwise_sum (loops_utils.h.src)
pub(crate) fn pairwise(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut res = 0.0;
        for &x in a {
            res += x;
        }
        res
    } else if n <= 128 {
        let mut r = [a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]];
        let mut i = 8;
        while i < n - (n % 8) {
            for j in 0..8 {
                r[j] += a[i + j];
            }
            i += 8;
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while i < n {
            res += a[i];
            i += 1;
        }
        res
    } else {
        let mut n2 = n / 2;
        n2 -= n2 % 8;
        pairwise(&a[..n2]) + pairwise(&a[n2..])
    }
}

/// np.sum of a contiguous float64 array (np.add.reduce): pairwise inside 8,192-value chunks, the chunks added in order from 0.0
pub fn np_sum(a: &[f64]) -> f64 {
    let mut acc = 0.0;
    for ch in a.chunks(8192) {
        acc += pairwise(ch);
    }
    acc
}

fn np_mean(a: &[f64]) -> f64 {
    np_sum(a) / a.len() as f64
}

/// np.std(a, ddof): mean, deviations, their squares, pairwise sum, ÷ (n − ddof), sqrt
fn np_std(a: &[f64], ddof: usize) -> f64 {
    let m = np_mean(a);
    let sq: Vec<f64> = a.iter().map(|&x| {
        let d = x - m;
        d * d
    }).collect();
    (np_sum(&sq) / (a.len() - ddof) as f64).sqrt()
}

/// Python's math.fsum (CPython mathmodule.c, finite values): the exactly rounded sum
pub fn fsum(xs: impl Iterator<Item = f64>) -> f64 {
    let mut p: Vec<f64> = Vec::with_capacity(32);
    for x0 in xs {
        let mut x = x0;
        let mut i = 0;
        for j in 0..p.len() {
            let mut y = p[j];
            if x.abs() < y.abs() {
                std::mem::swap(&mut x, &mut y);
            }
            let hi = x + y;
            let yr = hi - x;
            let lo = y - yr;
            if lo != 0.0 {
                p[i] = lo;
                i += 1;
            }
            x = hi;
        }
        p.truncate(i);
        if x != 0.0 {
            p.push(x);
        }
    }
    let mut n = p.len();
    let mut hi = 0.0;
    if n > 0 {
        n -= 1;
        hi = p[n];
        let mut lo = 0.0;
        while n > 0 {
            let x = hi;
            n -= 1;
            let y = p[n];
            hi = x + y;
            let yr = hi - x;
            lo = y - yr;
            if lo != 0.0 {
                break;
            }
        }
        if n > 0 && ((lo < 0.0 && p[n - 1] < 0.0) || (lo > 0.0 && p[n - 1] > 0.0)) {
            let y = lo * 2.0;
            let x = hi + y;
            let yr = x - hi;
            if y == yr {
                hi = x;
            }
        }
    }
    hi
}

/// optimise._corr_line: np.corrcoef(np.arange(D), cum)[0, 1] with exactly rounded sums
fn corr_line(cum: &[f64]) -> f64 {
    let d = cum.len();
    let xs: Vec<f64> = (0..d).map(|i| i as f64).collect();
    let (mx, my) = (np_mean(&xs), np_mean(cum));
    let dx: Vec<f64> = xs.iter().map(|&x| x - mx).collect();
    let dy: Vec<f64> = cum.iter().map(|&y| y - my).collect();
    let f = 1.0 / (d - 1) as f64;
    let c00 = fsum(dx.iter().map(|&a| a * a)) * f;
    let c11 = fsum(dy.iter().map(|&b| b * b)) * f;
    let c01 = fsum(dx.iter().zip(&dy).map(|(&a, &b)| a * b)) * f;
    let r = c01 / c00.sqrt() / c11.sqrt();
    if r > 1.0 {
        1.0
    } else if r < -1.0 {
        -1.0
    } else {
        r
    }
}

/// metrics.kelly_score
fn kelly(w: f64, aw: f64, al: f64) -> f64 {
    let k = if al <= 0.0 {
        w
    } else if aw <= 0.0 {
        0.0
    } else {
        w - (1.0 - w) / (aw / al)
    };
    let k = if k > 0.0 { k } else { 0.0 }; // max(0.0, k)
    py_round(k * 5.0, 2)
}

/// optimise.numbers: the result numbers of the trades on run days lo … hi − 1 → FIELDS values
fn numbers(di: &[i32], pnl: &[f64], lo: i64, hi: i64, out: &mut [f64]) {
    let big_d = (hi - lo).max(1) as usize;
    let mut p: Vec<f64> = Vec::new();
    let mut daily = vec![0.0f64; big_d];
    for (k, &x) in pnl.iter().enumerate() {
        let d = di[k] as i64;
        if d >= lo && d < hi {
            p.push(x);
            daily[(d - lo) as usize] += x; // np.bincount(d, weights=p): in order from 0.0
        }
    }
    let n = p.len();
    // curve = [0] + cumsum(daily); the deepest fall from a running peak
    let mut dd = 0.0f64;
    let (mut c, mut peak) = (0.0f64, 0.0f64);
    let mut cum = Vec::with_capacity(big_d);
    for (i, &x) in daily.iter().enumerate() {
        c = if i == 0 { x } else { c + x };
        cum.push(c);
        if c > peak {
            peak = c;
        }
        let fall = peak - c;
        if fall > dd {
            dd = fall;
        }
    }
    let wins: Vec<f64> = p.iter().copied().filter(|&x| x > 0.0).collect();
    let rest: Vec<f64> = p.iter().copied().filter(|&x| !(x > 0.0)).collect();
    let w = if n > 0 { wins.len() as f64 / n as f64 } else { 0.0 };
    let aw = if !wins.is_empty() { np_mean(&wins) } else { 0.0 };
    let al = if !rest.is_empty() { -np_mean(&rest) } else { 0.0 };
    let sd = if big_d > 1 { np_std(&daily, 1) } else { 0.0 };
    let profit = np_sum(&p);
    let r = if big_d >= 3 && np_std(&cum, 0) > 0.0 { corr_line(&cum) } else { 0.0 };
    let dmax = daily.iter().copied().fold(f64::NEG_INFINITY, |a, b| if b > a || a.is_nan() { b } else { a });
    let share = if profit > 0.0 { dmax / profit } else { 1.0 };
    let smooth = if profit > 0.0 && r > 0.0 {
        let m = (1.0 / 3.0) / share;
        100.0 * r * r * (if m < 1.0 { m } else { 1.0 })
    } else if r < 0.0 {
        -100.0 * r * r
    } else {
        0.0
    };
    let sd0 = np_std(&daily, 0);
    let (skew, kurt) = if sd0 > 0.0 {
        let mu = np_mean(&daily);
        let z: Vec<f64> = daily.iter().map(|&x| (x - mu) / sd0).collect();
        let z3: Vec<f64> = z.iter().map(|&v| v.powf(3.0)).collect();
        let z4: Vec<f64> = z.iter().map(|&v| v.powf(4.0)).collect();
        (np_mean(&z3), np_mean(&z4))
    } else {
        (0.0, 3.0)
    };
    let mut den = dd;
    let a5 = profit.abs() * 0.05;
    if a5 > den {
        den = a5;
    }
    if 1.0 > den {
        den = 1.0;
    }
    out[0] = py_round(profit, 2);
    out[1] = n as f64;
    out[2] = py_round(w * 100.0, 2);
    out[3] = if sd > 0.0 { py_round(np_mean(&daily) / sd * 252f64.sqrt(), 2) } else { 0.0 };
    out[4] = py_round(dd, 2);
    out[5] = kelly(w, aw, al);
    out[6] = py_round(profit / den, 2);
    out[7] = py_round(smooth, 1);
    out[8] = if profit > 0.0 { py_round(100.0 * share, 1) } else { 0.0 };
    out[9] = py_round(skew, 3);
    out[10] = py_round(kurt, 3);
}

// ── the fast row (round 54): the same arithmetic, shared where it is the same — trades in time order (the engine's) ──
struct Scratch {
    daily: Vec<f64>,
    cum: Vec<f64>,
    wins: Vec<f64>,
    rest: Vec<f64>,
    sq: Vec<f64>,
    z3: Vec<f64>,
    z4: Vec<f64>,
    dy: Vec<f64>,
    line: std::collections::HashMap<usize, (Vec<f64>, f64)>, // a stretch's length → (np.arange − its mean, fsum of their squares × 1 / (D − 1))
}

thread_local! {
    static SCR: std::cell::RefCell<Scratch> = std::cell::RefCell::new(Scratch {
        daily: Vec::new(), cum: Vec::new(), wins: Vec::new(), rest: Vec::new(), sq: Vec::new(), z3: Vec::new(), z4: Vec::new(), dy: Vec::new(),
        line: std::collections::HashMap::new(),
    });
}

/// optimise.numbers on one stretch: p = its trades' profits in order, daily = its days' profit (np.bincount's sums) — numbers() above,
/// step for step. need: bit 0 the curve's straightness (smooth), bit 1 skew / kurtosis — a number not needed is left NaN (round 57: the
/// sweep's store keeps only what the report reads; the rows shown are worked out whole)
fn numbers_fast(p: &[f64], daily: &[f64], sc: &mut Scratch, out: &mut [f64], need: u8) {
    let big_d = daily.len();
    let n = p.len();
    let mut dd = 0.0f64;
    let (mut c, mut peak) = (0.0f64, 0.0f64);
    sc.cum.clear();
    for (i, &x) in daily.iter().enumerate() {
        c = if i == 0 { x } else { c + x };
        sc.cum.push(c);
        if c > peak {
            peak = c;
        }
        let fall = peak - c;
        if fall > dd {
            dd = fall;
        }
    }
    sc.wins.clear();
    sc.rest.clear();
    for &x in p {
        if x > 0.0 {
            sc.wins.push(x);
        } else {
            sc.rest.push(x);
        }
    }
    let w = if n > 0 { sc.wins.len() as f64 / n as f64 } else { 0.0 };
    let aw = if !sc.wins.is_empty() { np_mean(&sc.wins) } else { 0.0 };
    let al = if !sc.rest.is_empty() { -np_mean(&sc.rest) } else { 0.0 };
    // np.std(daily, ddof = 1) and np.std(daily) share their mean and squared deviations
    let m = np_mean(daily);
    sc.sq.clear();
    sc.sq.extend(daily.iter().map(|&x| {
        let d = x - m;
        d * d
    }));
    let ssq = np_sum(&sc.sq);
    let sd = if big_d > 1 { (ssq / (big_d - 1) as f64).sqrt() } else { 0.0 };
    let sd0 = (ssq / big_d as f64).sqrt();
    let profit = np_sum(p);
    let r = if need & 1 == 0 {
        f64::NAN
    } else if big_d >= 3 {
        let mc = np_mean(&sc.cum);
        sc.sq.clear();
        sc.sq.extend(sc.cum.iter().map(|&x| {
            let d = x - mc;
            d * d
        }));
        if (np_sum(&sc.sq) / big_d as f64).sqrt() > 0.0 {
            // optimise._corr_line: the x side depends on the length only (kept); my = np.mean(cum) = mc
            let (dx, c00) = {
                let e = sc.line.entry(big_d).or_insert_with(|| {
                    let xs: Vec<f64> = (0..big_d).map(|i| i as f64).collect();
                    let mx = np_mean(&xs);
                    let dx: Vec<f64> = xs.iter().map(|&x| x - mx).collect();
                    let f = 1.0 / (big_d - 1) as f64;
                    let c00 = fsum(dx.iter().map(|&a| a * a)) * f;
                    (dx, c00)
                });
                (e.0.as_ptr(), e.1)
            };
            let dx = unsafe { std::slice::from_raw_parts(dx, big_d) };
            sc.dy.clear();
            sc.dy.extend(sc.cum.iter().map(|&y| y - mc));
            let f = 1.0 / (big_d - 1) as f64;
            let c11 = fsum(sc.dy.iter().map(|&b| b * b)) * f;
            let c01 = fsum(dx.iter().zip(&sc.dy).map(|(&a, &b)| a * b)) * f;
            let r = c01 / c00.sqrt() / c11.sqrt();
            if r > 1.0 {
                1.0
            } else if r < -1.0 {
                -1.0
            } else {
                r
            }
        } else {
            0.0
        }
    } else {
        0.0
    };
    let dmax = daily.iter().copied().fold(f64::NEG_INFINITY, |a, b| if b > a || a.is_nan() { b } else { a });
    let share = if profit > 0.0 { dmax / profit } else { 1.0 };
    let smooth = if profit > 0.0 && r > 0.0 {
        let mm = (1.0 / 3.0) / share;
        100.0 * r * r * (if mm < 1.0 { mm } else { 1.0 })
    } else if r < 0.0 {
        -100.0 * r * r
    } else {
        0.0
    };
    let (skew, kurt) = if need & 2 == 0 {
        (f64::NAN, f64::NAN)
    } else if sd0 > 0.0 {
        // z = (daily − mean) / sd0, z ** 3 and z ** 4 by the C library's pow — the days without a trade share one z: worked out once
        let mu = m;
        let zz = (0.0 - mu) / sd0;
        let (zz3, zz4) = (zz.powf(3.0), zz.powf(4.0));
        sc.z3.clear();
        sc.z4.clear();
        for &x in daily {
            let z = (x - mu) / sd0;
            if z.to_bits() == zz.to_bits() {
                sc.z3.push(zz3);
                sc.z4.push(zz4);
            } else {
                sc.z3.push(z.powf(3.0));
                sc.z4.push(z.powf(4.0));
            }
        }
        (np_mean(&sc.z3), np_mean(&sc.z4))
    } else {
        (0.0, 3.0)
    };
    let mut den = dd;
    let a5 = profit.abs() * 0.05;
    if a5 > den {
        den = a5;
    }
    if 1.0 > den {
        den = 1.0;
    }
    out[0] = py_round(profit, 2);
    out[1] = n as f64;
    out[2] = py_round(w * 100.0, 2);
    out[3] = if sd > 0.0 { py_round(m / sd * 252f64.sqrt(), 2) } else { 0.0 };
    out[4] = py_round(dd, 2);
    out[5] = kelly(w, aw, al);
    out[6] = py_round(profit / den, 2);
    out[7] = if need & 1 == 0 { f64::NAN } else { py_round(smooth, 1) };
    out[8] = if profit > 0.0 { py_round(100.0 * share, 1) } else { 0.0 };
    out[9] = if need & 2 == 0 { f64::NAN } else { py_round(skew, 3) };
    out[10] = if need & 2 == 0 { f64::NAN } else { py_round(kurt, 3) };
}

/// the row of Search.row: first part · unseen · whole · (4 walk-forward pieces: training, test) · earlier · recent · (block Σ, Σ²)
/// spec = [D, split, rs, has_edges, e0 … e5, S, b0 … bS]; returns the number of values written (−1: out too short)
pub fn row(di: &[i32], pnl: &[f64], spec: &[i64], out: &mut [f64]) -> i64 {
    row_need(di, pnl, spec, &[], out)
}

/// row(), the parts' numbers as `need` says (one byte a part in the row's order, numbers_fast's bits; empty = everything)
pub fn row_need(di: &[i32], pnl: &[f64], spec: &[i64], need: &[u8], out: &mut [f64]) -> i64 {
    let d = spec[0];
    let sorted = di.windows(2).all(|w| w[0] <= w[1]) && di.first().map_or(true, |&x| x >= 0) && di.last().map_or(true, |&x| (x as i64) < d);
    if !sorted {
        return row_slow(di, pnl, spec, out);
    }
    let (split, rs, has_edges) = (spec[1], spec[2], spec[3] != 0);
    let e = &spec[4..10];
    let s = spec[10] as usize;
    let b = &spec[11..11 + if s > 0 { s + 1 } else { 0 }];
    let width = FIELDS * (3 + if has_edges { 8 } else { 0 } + 2) + 2 * s;
    if out.len() < width {
        return -1;
    }
    SCR.with(|cell| {
        let mut sc = cell.borrow_mut();
        let sc = &mut *sc;
        // every day's profit once (np.bincount: each day's trades added in order from 0.0); a stretch's days are a slice of it
        sc.daily.clear();
        sc.daily.resize(d.max(1) as usize, 0.0);
        for (j, &x) in pnl.iter().enumerate() {
            sc.daily[di[j] as usize] += x;
        }
        let daily = std::mem::take(&mut sc.daily);
        let zero = [0.0f64];
        let mut k = 0usize;
        let mut put = |lo: i64, hi: i64, out: &mut [f64], sc: &mut Scratch| {
            let a = di.partition_point(|&x| (x as i64) < lo);
            let z = di.partition_point(|&x| (x as i64) < hi);
            let dl = if hi - lo >= 1 { &daily[lo as usize..hi as usize] } else { &zero[..] }; // D = max(1, hi − lo)
            let nd = need.get(k / FIELDS).copied().unwrap_or(3);
            numbers_fast(&pnl[a..z.max(a)], dl, sc, &mut out[k..k + FIELDS], nd);
            k += FIELDS;
        };
        put(0, split, out, sc);
        put(split, d, out, sc);
        put(0, d, out, sc);
        if has_edges {
            for i in 1..5 {
                put(0, e[i], out, sc);
                put(e[i], e[i + 1], out, sc);
            }
        }
        put(0, rs, out, sc);
        put(rs, d, out, sc);
        if s > 0 {
            let dd = &daily[..split.max(0) as usize];
            for q in 0..s {
                out[k] = np_sum(&dd[b[q] as usize..b[q + 1] as usize]);
                k += 1;
            }
            for q in 0..s {
                sc.sq.clear();
                sc.sq.extend(dd[b[q] as usize..b[q + 1] as usize].iter().map(|&x| x * x));
                out[k] = np_sum(&sc.sq);
                k += 1;
            }
        }
        sc.daily = daily;
        k as i64
    })
}

/// the row when the trades are not in day order (the reference path, filtering each stretch)
fn row_slow(di: &[i32], pnl: &[f64], spec: &[i64], out: &mut [f64]) -> i64 {
    let (d, split, rs, has_edges) = (spec[0], spec[1], spec[2], spec[3] != 0);
    let e = &spec[4..10];
    let s = spec[10] as usize;
    let b = &spec[11..11 + if s > 0 { s + 1 } else { 0 }];
    let width = FIELDS * (3 + if has_edges { 8 } else { 0 } + 2) + 2 * s;
    if out.len() < width {
        return -1;
    }
    let mut k = 0usize;
    let mut put = |lo: i64, hi: i64, out: &mut [f64]| {
        numbers(di, pnl, lo, hi, &mut out[k..k + FIELDS]);
        k += FIELDS;
    };
    put(0, split, out);
    put(split, d, out);
    put(0, d, out);
    if has_edges {
        for i in 1..5 {
            put(0, e[i], out);
            put(e[i], e[i + 1], out);
        }
    }
    put(0, rs, out);
    put(rs, d, out);
    if s > 0 {
        let mut daily = vec![0.0f64; split.max(0) as usize];
        for (j, &x) in pnl.iter().enumerate() {
            let dd = di[j] as i64;
            if dd < split {
                daily[dd as usize] += x;
            }
        }
        for q in 0..s {
            out[k] = np_sum(&daily[b[q] as usize..b[q + 1] as usize]);
            k += 1;
        }
        for q in 0..s {
            let sq: Vec<f64> = daily[b[q] as usize..b[q + 1] as usize].iter().map(|&x| x * x).collect();
            out[k] = np_sum(&sq);
            k += 1;
        }
    }
    k as i64
}

/// Search.row on the core
#[no_mangle]
pub unsafe extern "C" fn lc_row(di: *const i32, pnl: *const f64, n: usize, spec: *const i64, nspec: usize, out: *mut f64, nout: usize) -> i64 {
    let r = std::panic::catch_unwind(|| {
        let di = if n == 0 { &[][..] } else { std::slice::from_raw_parts(di, n) };
        let pnl = if n == 0 { &[][..] } else { std::slice::from_raw_parts(pnl, n) };
        let spec = std::slice::from_raw_parts(spec, nspec);
        let out = std::slice::from_raw_parts_mut(out, nout);
        row(di, pnl, spec, out)
    });
    r.unwrap_or(-9)
}

/// np.sum (exposed for the tests)
#[no_mangle]
pub unsafe extern "C" fn lc_np_sum(a: *const f64, n: usize) -> f64 {
    np_sum(if n == 0 { &[] } else { std::slice::from_raw_parts(a, n) })
}

/// math.fsum (exposed for the tests)
#[no_mangle]
pub unsafe extern "C" fn lc_fsum(a: *const f64, n: usize) -> f64 {
    fsum(if n == 0 { &[][..] } else { std::slice::from_raw_parts(a, n) }.iter().copied())
}
