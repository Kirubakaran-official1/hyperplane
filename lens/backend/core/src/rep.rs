//! The optimizer report's heavy steps on every core (round 57; owner 2026-11-28: "increase the speed of the reporting … it should scale"):
//! engine/optimise.py's own maths over every tested setting, with numpy's own arithmetic, so the report is the same number for number:
//!   · pct (each value's standing, ties share their average place): a stable argsort on all cores, then the ties' places —
//!     whole numbers, so their sums are exact in any order (numpy's bincount gives the same)
//!   · the plateau: each setting's ±1 neighbours looked up by their place in the grid (was a sort + 2 binary searches per knob)
//!   · the PBO's 70 splits and the 8 stretches' consistency: per setting numpy's own row sums (pairwise_sum: n < 8 added in order
//!     from 0.0, 8 as ((a0 + a1) + (a2 + a3)) + ((a4 + a5) + (a6 + a7)); scratchpad np_order.py)
//!   · a few columns of the store read for every setting at once, in the grid's order
//! Threads: `threads` of them; the result does not depend on how many.

use std::slice;

fn chunks(n: usize, t: usize) -> Vec<(usize, usize)> {
    let t = t.max(1).min(n.max(1));
    let per = (n + t - 1) / t;
    (0..t).map(|k| (k * per, ((k + 1) * per).min(n))).filter(|(a, b)| a < b).collect()
}

/// a key numpy orders the same way: NaN last (one group, as np.unique with equal_nan), −0.0 = 0.0
#[inline]
fn canon(x: f64) -> f64 {
    if x.is_nan() {
        f64::NAN
    } else if x == 0.0 {
        0.0
    } else {
        x
    }
}

#[inline]
fn less(a: &(f64, u32), b: &(f64, u32)) -> bool {
    match a.0.total_cmp(&b.0) {
        std::cmp::Ordering::Less => true,
        std::cmp::Ordering::Greater => false,
        std::cmp::Ordering::Equal => a.1 < b.1,
    }
}

fn merge(a: &[(f64, u32)], b: &[(f64, u32)], out: &mut [(f64, u32)]) {
    let (mut i, mut j, mut k) = (0, 0, 0);
    while i < a.len() && j < b.len() {
        if less(&b[j], &a[i]) {
            out[k] = b[j];
            j += 1;
        } else {
            out[k] = a[i];
            i += 1;
        }
        k += 1;
    }
    out[k..k + a.len() - i].copy_from_slice(&a[i..]);
    let k2 = k + a.len() - i;
    out[k2..].copy_from_slice(&b[j..]);
}

/// np.argsort(x, kind="stable") as (key, index) pairs: ascending, ties by index, NaN last
pub fn argsort(x: &[f64], threads: usize) -> Vec<(f64, u32)> {
    let n = x.len();
    let mut v: Vec<(f64, u32)> = x.iter().enumerate().map(|(i, &a)| (canon(a), i as u32)).collect();
    let cs = chunks(n, if n < 200_000 { 1 } else { threads });
    {
        let mut rest: &mut [(f64, u32)] = &mut v;
        let mut parts = Vec::new();
        let mut at = 0;
        for &(a, b) in &cs {
            let (h, t) = std::mem::take(&mut rest).split_at_mut(b - at);
            let _ = a;
            parts.push(h);
            rest = t;
            at = b;
        }
        std::thread::scope(|sc| {
            for p in parts {
                sc.spawn(move || p.sort_unstable_by(|a, b| if less(a, b) { std::cmp::Ordering::Less } else { std::cmp::Ordering::Greater }));
            }
        });
    }
    // merge neighbouring runs until one is left
    let mut runs: Vec<(usize, usize)> = cs;
    let mut buf = vec![(0.0f64, 0u32); n];
    while runs.len() > 1 {
        let mut next = Vec::new();
        {
            let src = &v;
            let mut dst: &mut [(f64, u32)] = &mut buf;
            let mut at = 0;
            let mut jobs = Vec::new();
            let mut k = 0;
            while k < runs.len() {
                let (a, m) = runs[k];
                let b = if k + 1 < runs.len() { runs[k + 1].1 } else { m };
                let (h, t) = std::mem::take(&mut dst).split_at_mut(b - at);
                jobs.push((h, a, m, b));
                dst = t;
                at = b;
                next.push((a, b));
                k += 2;
            }
            std::thread::scope(|sc| {
                for (h, a, m, b) in jobs {
                    sc.spawn(move || merge(&src[a..m], &src[m..b], h));
                }
            });
        }
        std::mem::swap(&mut v, &mut buf);
        runs = next;
    }
    v
}

/// optimise.pct
pub fn pct(x: &[f64], out: &mut [f64], threads: usize) {
    let n = x.len();
    if n < 2 {
        out.iter_mut().for_each(|o| *o = 1.0);
        return;
    }
    let s = argsort(x, threads);
    let d = (n - 1) as f64;
    let mut a = 0usize;
    while a < n {
        let mut b = a + 1;
        let ka = s[a].0;
        // numpy groups equal values (NaN with NaN): the keys are canonical, so == except for NaN
        while b < n && (s[b].0 == ka || (ka.is_nan() && s[b].0.is_nan())) {
            b += 1;
        }
        let cnt = (b - a) as u64;
        let sum = cnt * (2 * a as u64 + cnt - 1) / 2; // the places a … b − 1 added: a whole number (exact as f64 below 2^53)
        let v = (sum as f64 / cnt as f64) / d;
        for p in a..b {
            out[s[p].1 as usize] = v;
        }
        a = b;
    }
}

/// numpy's pairwise_sum for a short row (n ≤ 8 here; the general one is stats::pairwise)
#[inline]
fn row_sum(a: &[f64]) -> f64 {
    0.0 + crate::stats::pairwise(a)                              // (numpy adds the row's sum to the 0.0 it starts from)
}

// ── C entry points ──

/// the store's columns `cols` for the settings at work positions wp (in the order given): out[c · n + i]
#[no_mangle]
pub unsafe extern "C" fn lc_rep_cols(rows: *const f64, block: usize, wd: usize, wp: *const i64, n: usize, cols: *const i64, k: usize, out: *mut f64,
                                     threads: usize) -> i32 {
    let r = std::panic::catch_unwind(|| {
        let wp = slice::from_raw_parts(wp, n);
        let cols = slice::from_raw_parts(cols, k);
        let (ra, oa) = (rows as usize, out as usize);
        std::thread::scope(|sc| {
            for (a, b) in chunks(n, threads) {
                sc.spawn(move || {
                    let (rows, out) = (ra as *const f64, oa as *mut f64);
                    for (c, &col) in cols.iter().enumerate() {
                        let o = out.add(c * n);
                        for i in a..b {
                            let w = wp[i] as usize;
                            *o.add(i) = *rows.add((w / block) * wd * block + col as usize * block + w % block);
                        }
                    }
                });
            }
        });
    });
    if r.is_ok() { 0 } else { -9 }
}

/// optimise.pct of x (n values) into out
#[no_mangle]
pub unsafe extern "C" fn lc_pct(x: *const f64, n: usize, out: *mut f64, threads: usize) -> i32 {
    let r = std::panic::catch_unwind(|| {
        let x = if n == 0 { &[][..] } else { slice::from_raw_parts(x, n) };
        let out = if n == 0 { &mut [][..] } else { slice::from_raw_parts_mut(out, n) };
        pct(x, out, threads);
    });
    if r.is_ok() { 0 } else { -9 }
}

/// np.argsort(x, kind="stable") into out
#[no_mangle]
pub unsafe extern "C" fn lc_argsort(x: *const f64, n: usize, out: *mut i64, threads: usize) -> i32 {
    let r = std::panic::catch_unwind(|| {
        if n == 0 {
            return;
        }
        let s = argsort(slice::from_raw_parts(x, n), threads);
        let out = slice::from_raw_parts_mut(out, n);
        for (k, p) in s.iter().enumerate() {
            out[k] = p.1 as i64;
        }
    });
    if r.is_ok() { 0 } else { -9 }
}

/// Search.robustness's plateau: combos (n × K, row-major, int32) of the settings with enough trades, their ranking standing rv →
/// out = the mean standing of the setting and its tested ±1 neighbours × (0.5 + 0.5 × the share of neighbours tested).
/// Status 0, or −1 when the grid is too large for the place table (the caller keeps numpy's way)
#[no_mangle]
pub unsafe extern "C" fn lc_plateau(combos: *const i32, n: usize, sizes: *const i64, nk: usize, rv: *const f64, out: *mut f64, threads: usize) -> i32 {
    let sizes = slice::from_raw_parts(sizes, nk);
    let mut mult = vec![1i64; nk];
    let mut total: i128 = 1;
    for j in 0..nk {
        mult[j] = total as i64;
        total *= sizes[j].max(1) as i128;
    }
    if total > 600_000_000 || n == 0 {
        return if n == 0 { 0 } else { -1 };
    }
    let r = std::panic::catch_unwind(|| {
        let cb = slice::from_raw_parts(combos, n * nk);
        let rv = slice::from_raw_parts(rv, n);
        let out = slice::from_raw_parts_mut(out, n);
        let key = |i: usize| -> i64 { (0..nk).map(|j| cb[i * nk + j] as i64 * mult[j]).sum() };
        let mut table = vec![u32::MAX; total as usize];
        for i in 0..n {
            table[key(i) as usize] = i as u32;
        }
        let (table, mult) = (&table, &mult);
        let oa = out.as_mut_ptr() as usize;
        std::thread::scope(|sc| {
            for (a, b) in chunks(n, threads) {
                sc.spawn(move || {
                    let o = oa as *mut f64;
                    for i in a..b {
                        let k0 = key(i);
                        let (mut tot, mut cnt, mut possible) = (rv[i], 1.0f64, 0.0f64);
                        for j in 0..nk {
                            let size = sizes[j];
                            if size < 2 {
                                continue;
                            }
                            let cj = cb[i * nk + j] as i64;
                            for st in [-1i64, 1] {
                                let inside = cj + st >= 0 && cj + st < size;
                                possible += if inside { 1.0 } else { 0.0 };
                                if inside {
                                    let t = table[(k0 + st * mult[j]) as usize];
                                    if t != u32::MAX {
                                        tot += rv[t as usize];
                                        cnt += 1.0;
                                    }
                                }
                            }
                        }
                        let cover = if possible > 0.0 { (cnt - 1.0) / (if possible > 1.0 { possible } else { 1.0 }) } else { 1.0 };
                        *o.add(i) = tot / cnt * (0.5 + 0.5 * cover);
                    }
                });
            }
        });
    });
    if r.is_ok() { 0 } else { -9 }
}

/// the 8 stretches' consistency: per setting the profitable stretches (up) and 0.5 × their share + 0.5 × the mean standing per stretch
/// (sums: S column pointers of the stretches' profit Σ, ranks: S column pointers of their standings)
#[no_mangle]
pub unsafe extern "C" fn lc_cons(sums: *const u64, ranks: *const u64, s: usize, n: usize, up: *mut f64, cons: *mut f64, threads: usize) -> i32 {
    let r = std::panic::catch_unwind(|| {
        let sp: Vec<usize> = slice::from_raw_parts(sums, s).iter().map(|&p| p as usize).collect();
        let rp: Vec<usize> = slice::from_raw_parts(ranks, s).iter().map(|&p| p as usize).collect();
        let (ua, ca) = (up as usize, cons as usize);
        let (sp, rp) = (&sp, &rp);
        std::thread::scope(|sc| {
            for (a, b) in chunks(n, threads) {
                sc.spawn(move || {
                    let mut row = [0.0f64; 64];
                    for i in a..b {
                        let mut c = 0usize;
                        for k in 0..s {
                            if *(sp[k] as *const f64).add(i) > 0.0 {
                                c += 1;
                            }
                            row[k] = *(rp[k] as *const f64).add(i);
                        }
                        *(ua as *mut f64).add(i) = c as f64;
                        let share = c as f64 / s as f64;
                        *(ca as *mut f64).add(i) = 0.5 * share + 0.5 * (row_sum(&row[..s]) / s as f64);
                    }
                });
            }
        });
    });
    if r.is_ok() { 0 } else { -9 }
}

/// the sweep's PBO (CSCV): for each split (its S / 2 stretches `sel`, the rest the test), the best Sharpe on the split's stretches
/// (np.argmax: the first highest) and, on the others, how many settings rank below / equal to it → out[3 · k …] = (b, below, equal)
#[no_mangle]
pub unsafe extern "C" fn lc_pbo(sums: *const u64, sqs: *const u64, s: usize, n: usize, blen: *const f64, sel: *const u8, nsplit: usize, out: *mut i64,
                                threads: usize) -> i32 {
    let r = std::panic::catch_unwind(|| {
        let sp: Vec<usize> = slice::from_raw_parts(sums, s).iter().map(|&p| p as usize).collect();
        let qp: Vec<usize> = slice::from_raw_parts(sqs, s).iter().map(|&p| p as usize).collect();
        let blen = slice::from_raw_parts(blen, s);
        let sel = slice::from_raw_parts(sel, nsplit * s);
        let out = slice::from_raw_parts_mut(out, nsplit * 3);
        let cs = chunks(n, threads);
        for k in 0..nsplit {
            let tr: Vec<usize> = (0..s).filter(|&q| sel[k * s + q] != 0).collect();
            let te: Vec<usize> = (0..s).filter(|&q| sel[k * s + q] == 0).collect();
            // shp(ix): nd = blen[ix].sum(); mu = Σ / nd; v = Σ² / nd − mu²; mu / √max(v, 1e−12) when v > 1e−12, else 0
            let shp = |ix: &[usize], i: usize| -> f64 {
                let mut a = [0.0f64; 64];
                let mut q = [0.0f64; 64];
                let mut nl = [0.0f64; 64];
                for (t, &x) in ix.iter().enumerate() {
                    a[t] = *(sp[x] as *const f64).add(i);
                    q[t] = *(qp[x] as *const f64).add(i);
                    nl[t] = blen[x];
                }
                let nd = row_sum(&nl[..ix.len()]);
                let mu = row_sum(&a[..ix.len()]) / nd;
                let v = row_sum(&q[..ix.len()]) / nd - mu * mu;
                if v > 1e-12 {
                    mu / (if v > 1e-12 { v } else { 1e-12 }).sqrt()
                } else {
                    0.0
                }
            };
            let (tr, te, shp) = (&tr, &te, &shp);
            // the first highest of the training Sharpe (np.argmax: a NaN counts as the highest, the first one)
            let best: Vec<(f64, usize)> = std::thread::scope(|sc| {
                let hs: Vec<_> = cs
                    .iter()
                    .map(|&(a, b)| {
                        sc.spawn(move || {
                            let (mut bv, mut bi) = (f64::NEG_INFINITY, usize::MAX);
                            for i in a..b {
                                let v = shp(tr, i);
                                if bi == usize::MAX || (!bv.is_nan() && (v.is_nan() || v > bv)) {
                                    bv = v;
                                    bi = i;
                                }
                            }
                            (bv, bi)
                        })
                    })
                    .collect();
                hs.into_iter().map(|h| h.join().unwrap()).collect()
            });
            let (mut bv, mut b) = (f64::NEG_INFINITY, usize::MAX);
            for &(v, i) in &best {
                if i == usize::MAX {
                    continue;
                }
                if b == usize::MAX || (!bv.is_nan() && (v.is_nan() || v > bv)) {
                    bv = v;
                    b = i;
                }
            }
            let tb = shp(te, b);
            let cnt: Vec<(i64, i64)> = std::thread::scope(|sc| {
                let hs: Vec<_> = cs
                    .iter()
                    .map(|&(a, z)| {
                        sc.spawn(move || {
                            let (mut lo, mut eq) = (0i64, 0i64);
                            for i in a..z {
                                let v = shp(te, i);
                                if v < tb {
                                    lo += 1;
                                } else if v == tb {
                                    eq += 1;
                                }
                            }
                            (lo, eq)
                        })
                    })
                    .collect();
                hs.into_iter().map(|h| h.join().unwrap()).collect()
            });
            out[3 * k] = b as i64;
            out[3 * k + 1] = cnt.iter().map(|c| c.0).sum();
            out[3 * k + 2] = cnt.iter().map(|c| c.1).sum();
        }
    });
    if r.is_ok() { 0 } else { -9 }
}

/// owner 2026-12-05 ("Steady growth · less drawdown · more profit — make the hierarchy work"): the goals in strict order — optimise.strict_keys
/// + score_strict, the same float steps: x = ng goal columns one after another (each signed so larger is better; non-finite already −inf),
/// sh = the Sharpe ratio (non-finite → −inf here, as numpy). Per goal but the last, its band step: floor((best − x) ÷ (band × |best|)) with
/// best = the largest among the settings alike on every goal before it (0 = within band of it); then the last goal's value, then the Sharpe.
/// out = each setting's place in that order (0 = first), settings equal on every key sharing their average place
#[no_mangle]
pub unsafe extern "C" fn lc_strict(x: *const f64, n: usize, ng: usize, sh: *const f64, band: f64, out: *mut f64) -> i32 {
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        if n == 0 || ng == 0 {
            return 0;
        }
        let xs = slice::from_raw_parts(x, n * ng);
        let sh = slice::from_raw_parts(sh, n);
        let out = slice::from_raw_parts_mut(out, n);
        let mut grp: Vec<u64> = vec![0; n];
        let mut ng_ = 1usize; // groups so far (ids 0 … ng_ − 1, in the order of their band steps)
        for k in 0..ng - 1 {
            let xk = &xs[k * n..(k + 1) * n];
            let mut best = vec![f64::NEG_INFINITY; ng_];
            for i in 0..n {
                let g = grp[i] as usize;
                if xk[i] > best[g] {
                    best[g] = xk[i]; // (np.maximum.at: no NaN here — non-finite values come as −inf)
                }
            }
            // the new group = (group, band step), numbered in that order (np.unique of grp · 4,000,003 + step)
            let mut key: Vec<u64> = Vec::with_capacity(n);
            for i in 0..n {
                let b = best[grp[i] as usize];
                let xi = xk[i];
                let width = band * b.abs();
                let mut t = ((b - xi) / if width > 0.0 { width } else { 1.0 }).floor();
                if !(width > 0.0) {
                    t = if xi >= b { 0.0 } else { 1.0 };
                }
                t = if xi.is_finite() { if t < 1e6 { t } else if t.is_nan() { t } else { 1e6 } } else { 2e6 };
                if !b.is_finite() {
                    t = 0.0;
                }
                key.push(grp[i] * 4_000_003 + t as i64 as u64);
            }
            let mut uniq = key.clone();
            uniq.sort_unstable();
            uniq.dedup();
            let idx: std::collections::HashMap<u64, u64> = uniq.iter().enumerate().map(|(j, &v)| (v, j as u64)).collect();
            for i in 0..n {
                grp[i] = idx[&key[i]];
            }
            ng_ = uniq.len();
        }
        // the order: group (its band steps), the last goal larger first, the Sharpe larger first — equal keys share their average place
        let last = &xs[(ng - 1) * n..ng * n];
        let shc: Vec<f64> = sh.iter().map(|&v| if v.is_finite() { v } else { f64::NEG_INFINITY }).collect();
        let k1: Vec<f64> = last.iter().map(|&v| canon(-v)).collect();
        let k2: Vec<f64> = shc.iter().map(|&v| canon(-v)).collect();
        let mut ord: Vec<u32> = (0..n as u32).collect();
        ord.sort_unstable_by(|&a, &b| {
            let (a, b) = (a as usize, b as usize);
            grp[a].cmp(&grp[b]).then(k1[a].total_cmp(&k1[b])).then(k2[a].total_cmp(&k2[b])).then(a.cmp(&b))
        });
        let mut a = 0usize;
        while a < n {
            let ia = ord[a] as usize;
            let mut b = a + 1;
            while b < n {
                let ib = ord[b] as usize;
                if grp[ib] != grp[ia] || k1[ib] != k1[ia] || k2[ib] != k2[ia] {
                    break;
                }
                b += 1;
            }
            let place = a as f64 + ((b - a) as f64 - 1.0) / 2.0;
            for p in a..b {
                out[ord[p] as usize] = place;
            }
            a = b;
        }
        0
    }));
    r.unwrap_or(-9)
}
