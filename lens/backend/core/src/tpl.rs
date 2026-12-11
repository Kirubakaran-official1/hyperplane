//! The template maker (owner 2026-12-10: "a very intelligent template … not random … write the template maker in Rust for the speed and the
//! many combinations"). Every library block (engine/tpl.py) is one condition's minutes as bits (bit i of word i / 64, the condition core's
//! layout); this file measures them on the instrument's own minutes and composes templates:
//!   · lc_tpl_base / lc_tpl_stats — how the index moved after a block fired (its "episodes": the first true minute at or after the last
//!     one + a cooldown, like one trade at a time), against every minute of the trading window;
//!   · lc_tpl_overlap — how often two blocks are true together ("says the same thing");
//!   · lc_tpl_eps — a block set's episodes (the entries the exits are judged on);
//!   · lc_tpl_compose — a beam search for 6 – 10 entry blocks: different groups, no pair repeating another, the timeframe roles covered,
//!     the episode count in the style's band — the best t-statistic of the forward move (+ the prior / the knowledge base's score);
//!   · lc_tpl_exits — every set of 3 – 4 exit blocks (OR: the first one to fire) judged inside the entries' trades: how much better the
//!     trade ends than holding to the window's end.
//! Sums run in order (index ascending), the same as the Python reference (tplmake.py *_py) — the gate compares them exactly. Threads only
//! split independent work; every answer is the same on any thread count.

use std::thread;

struct Mkt<'a> {
    close: &'a [f64],
    npd: usize,
    last: &'a [i64], // per day: the last minute (in the day) a trade may be held to
    h: i64,
    cross: bool,
}

impl<'a> Mkt<'a> {
    #[inline]
    fn end_of(&self, t: usize, h: i64) -> usize {
        let m = self.close.len();
        let mut u = t as i64 + h;
        if !self.cross {
            let d = t / self.npd;
            let lim = (d * self.npd) as i64 + self.last[d];
            if u > lim {
                u = lim;
            }
        }
        if u > m as i64 - 1 {
            u = m as i64 - 1;
        }
        u as usize
    }
    #[inline]
    fn ret(&self, t: usize, u: usize) -> f64 {
        if u <= t {
            return f64::NAN;
        }
        let a = self.close[t];
        let b = self.close[u];
        if !a.is_finite() || !b.is_finite() || a == 0.0 {
            return f64::NAN;
        }
        b / a - 1.0
    }
    #[inline]
    fn fwd(&self, t: usize) -> f64 {
        self.ret(t, self.end_of(t, self.h))
    }
}

#[inline]
fn bit(w: &[u64], i: usize) -> bool {
    (w[i >> 6] >> (i & 63)) & 1 == 1
}

/// the episodes of a bit set (already AND-ed with the window): the first true minute at or after the cooldown, the cooldown reset on a new
/// day when trades do not cross days; minutes whose forward move is unknown are skipped (no cooldown)
fn episodes(w: &[u64], mk: &Mkt, cool: i64, out: &mut Vec<usize>) {
    out.clear();
    let m = mk.close.len();
    let mut next_ok: i64 = i64::MIN;
    let mut last_day: usize = usize::MAX;
    for (k, &word) in w.iter().enumerate() {
        let mut x = word;
        while x != 0 {
            let b = x.trailing_zeros() as usize;
            x &= x - 1;
            let t = (k << 6) + b;
            if t >= m {
                break;
            }
            let d = t / mk.npd;
            if !mk.cross && d != last_day {
                next_ok = i64::MIN;
            }
            if (t as i64) < next_ok {
                continue;
            }
            if !mk.fwd(t).is_finite() {
                continue;
            }
            out.push(t);
            next_ok = t as i64 + cool;
            last_day = d;
        }
    }
}

/// n, mean, sd (n − 1), t of the episodes' values (directional: dir × move − base; range: base |move| − |move|)
fn ep_stats(eps: &[usize], mk: &Mkt, dir: f64, mode: i32, base: &[f64; 2]) -> [f64; 4] {
    let n = eps.len();
    if n == 0 {
        return [0.0, 0.0, 0.0, 0.0];
    }
    let val = |t: usize| -> f64 {
        let r = mk.fwd(t);
        if mode == 0 { dir * r - base[0] } else { base[1] - r.abs() }
    };
    let mut s = 0.0;
    for &t in eps {
        s += val(t);
    }
    let mean = s / n as f64;
    if n < 2 {
        return [n as f64, mean, 0.0, 0.0];
    }
    let mut q = 0.0;
    for &t in eps {
        let d = val(t) - mean;
        q += d * d;
    }
    let sd = (q / (n as f64 - 1.0)).sqrt();
    let tt = if sd > 0.0 { mean / (sd / (n as f64).sqrt()) } else { 0.0 };
    [n as f64, mean, sd, tt]
}

/// the share of the folds (time stretches; fold[day] = 0 … F − 1, 255 = none) with ≥ 2 episodes whose mean value is above 0, among those
/// folds — an entry set must earn in most stretches, not only on the whole (the overfitting guard)
fn fold_cons(eps: &[usize], mk: &Mkt, dir: f64, mode: i32, base: &[f64; 2], fold: &[u8], nf: usize) -> f64 {
    if nf == 0 {
        return 1.0;
    }
    let mut sum = vec![0.0f64; nf];
    let mut cnt = vec![0usize; nf];
    for &t in eps {
        let f = fold[t / mk.npd] as usize;
        if f >= nf {
            continue;
        }
        let r = mk.fwd(t);
        sum[f] += if mode == 0 { dir * r - base[0] } else { base[1] - r.abs() };
        cnt[f] += 1;
    }
    let (mut v, mut p) = (0usize, 0usize);
    for f in 0..nf {
        if cnt[f] >= 2 {
            v += 1;
            if sum[f] > 0.0 {
                p += 1;
            }
        }
    }
    if v == 0 { 0.0 } else { p as f64 / v as f64 }
}

unsafe fn words<'a>(p: u64, nw: usize) -> &'a [u64] {
    std::slice::from_raw_parts(p as *const u64, nw)
}

fn split(n: usize, threads: usize) -> Vec<(usize, usize)> {
    let t = threads.max(1).min(n.max(1));
    let per = (n + t - 1) / t.max(1);
    (0..t).map(|i| (i * per, ((i + 1) * per).min(n))).filter(|(a, b)| a < b).collect()
}

/// the window's own numbers: mean of dir × move and of |move| over every window minute with a known move — out[0], out[1], out[2] = count
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_base(close: *const f64, m: usize, npd: usize, last: *const i64, nd: usize, h: i64, cross: i32,
                                     win: *const u64, nw: usize, dir: f64, out: *mut f64) -> i32 {
    std::panic::catch_unwind(|| {
        let mk = Mkt { close: std::slice::from_raw_parts(close, m), npd, last: std::slice::from_raw_parts(last, nd), h, cross: cross != 0 };
        let w = std::slice::from_raw_parts(win, nw);
        let (mut s, mut a, mut n) = (0.0, 0.0, 0.0);
        for t in 0..m {
            if bit(w, t) {
                let r = mk.fwd(t);
                if r.is_finite() {
                    s += dir * r;
                    a += r.abs();
                    n += 1.0;
                }
            }
        }
        let o = std::slice::from_raw_parts_mut(out, 3);
        o[0] = if n > 0.0 { s / n } else { 0.0 };
        o[1] = if n > 0.0 { a / n } else { 0.0 };
        o[2] = n;
        0
    })
    .unwrap_or(-9)
}

/// every block's [n, mean, sd, t] (its bits AND the window) — out: nb × 4
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_stats(ptrs: *const u64, nb: usize, nw: usize, close: *const f64, m: usize, npd: usize, last: *const i64,
                                      nd: usize, h: i64, cool: i64, cross: i32, win: *const u64, dir: f64, mode: i32, base: *const f64,
                                      out: *mut f64, threads: usize) -> i32 {
    std::panic::catch_unwind(|| {
        let ps = std::slice::from_raw_parts(ptrs, nb);
        let cl = std::slice::from_raw_parts(close, m);
        let la = std::slice::from_raw_parts(last, nd);
        let w = std::slice::from_raw_parts(win, nw);
        let b2 = [*base, *base.add(1)];
        let o = std::slice::from_raw_parts_mut(out, nb * 4);
        let chunks = split(nb, threads);
        let res: Vec<Vec<[f64; 4]>> = thread::scope(|sc| {
            let hs: Vec<_> = chunks
                .iter()
                .map(|&(a, b)| {
                    sc.spawn(move || {
                        let mk = Mkt { close: cl, npd, last: la, h, cross: cross != 0 };
                        let mut buf = vec![0u64; nw];
                        let mut eps = Vec::new();
                        (a..b)
                            .map(|i| {
                                let x = words(ps[i], nw);
                                for k in 0..nw {
                                    buf[k] = x[k] & w[k];
                                }
                                episodes(&buf, &mk, cool, &mut eps);
                                ep_stats(&eps, &mk, dir, mode, &b2)
                            })
                            .collect()
                    })
                })
                .collect();
            hs.into_iter().map(|h| h.join().unwrap()).collect()
        });
        let mut i = 0;
        for part in res {
            for r in part {
                o[i * 4..i * 4 + 4].copy_from_slice(&r);
                i += 1;
            }
        }
        0
    })
    .unwrap_or(-9)
}

/// pairwise counts of minutes both blocks are true inside the window (the diagonal = each block's own count) — out: nb × nb
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_overlap(ptrs: *const u64, nb: usize, nw: usize, win: *const u64, out: *mut f64, threads: usize) -> i32 {
    std::panic::catch_unwind(|| {
        let ps = std::slice::from_raw_parts(ptrs, nb);
        let w = std::slice::from_raw_parts(win, nw);
        let o = std::slice::from_raw_parts_mut(out, nb * nb);
        let chunks = split(nb, threads);
        let res: Vec<Vec<(usize, usize, f64)>> = thread::scope(|sc| {
            let hs: Vec<_> = chunks
                .iter()
                .map(|&(a, b)| {
                    sc.spawn(move || {
                        let mut v = Vec::new();
                        for i in a..b {
                            let xi = words(ps[i], nw);
                            for j in i..nb {
                                let xj = words(ps[j], nw);
                                let mut c: u64 = 0;
                                for k in 0..nw {
                                    c += (xi[k] & xj[k] & w[k]).count_ones() as u64;
                                }
                                v.push((i, j, c as f64));
                            }
                        }
                        v
                    })
                })
                .collect();
            hs.into_iter().map(|h| h.join().unwrap()).collect()
        });
        for part in res {
            for (i, j, c) in part {
                o[i * nb + j] = c;
                o[j * nb + i] = c;
            }
        }
        0
    })
    .unwrap_or(-9)
}

/// a set's episodes (bits AND window) → out (minute indices), returns how many (≤ cap; −1 when more than cap)
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_eps(ptrs: *const u64, nb: usize, nw: usize, close: *const f64, m: usize, npd: usize, last: *const i64,
                                    nd: usize, h: i64, cool: i64, cross: i32, win: *const u64, out: *mut i64, cap: usize) -> i64 {
    std::panic::catch_unwind(|| {
        let ps = std::slice::from_raw_parts(ptrs, nb);
        let mk = Mkt { close: std::slice::from_raw_parts(close, m), npd, last: std::slice::from_raw_parts(last, nd), h, cross: cross != 0 };
        let w = std::slice::from_raw_parts(win, nw);
        let mut buf: Vec<u64> = w.to_vec();
        for &p in ps {
            let x = words(p, nw);
            for k in 0..nw {
                buf[k] &= x[k];
            }
        }
        let mut eps = Vec::new();
        episodes(&buf, &mk, cool, &mut eps);
        if eps.len() > cap {
            return -1;
        }
        let o = std::slice::from_raw_parts_mut(out, cap);
        for (i, &t) in eps.iter().enumerate() {
            o[i] = t as i64;
        }
        eps.len() as i64
    })
    .unwrap_or(-9)
}

struct Cfg {
    kmin: usize,
    kmax: usize,
    beam: usize,
    nmin: f64,
    nmax: f64,
    red_max: f64,
    w_prior: f64,
    need_all: i32,
    need_any: i32,
    w_avoid: f64,
    topn: usize,
    min_diff: usize,
}

fn objective(st: &[f64; 4], cf: &Cfg, prior_mean: f64, avoid_share: f64, cons: f64) -> f64 {
    let n = st[0];
    if n < 2.0 {
        return -1e9;
    }
    let mut t = st[3];
    if t > 0.0 {
        if n < cf.nmin {
            let f = n / cf.nmin;
            t *= f * f;
        }
        if n > cf.nmax {
            t *= (cf.nmax / n).sqrt();
        }
        t *= 1.0 - cf.w_avoid * avoid_share;
        t *= cons * cons;
    }
    t + cf.w_prior * prior_mean
}

#[derive(Clone)]
struct State {
    set: Vec<u32>,
    bits: Vec<u64>,
    obj: f64,
    st: [f64; 4],
}

fn better(a: &State, b: &State) -> std::cmp::Ordering {
    b.obj.partial_cmp(&a.obj).unwrap_or(std::cmp::Ordering::Equal).then_with(|| a.set.cmp(&b.set))
}

fn diff(a: &[u32], b: &[u32]) -> usize {
    a.iter().filter(|x| !b.contains(x)).count().max(b.iter().filter(|x| !a.contains(x)).count())
}

/// the entry template search: a beam over block sets (see the file's notes). cfg = [kmin, kmax, beam, nmin, nmax, red_max, w_prior, need_all,
/// need_any, w_avoid, topn, min_diff]; out_sets: topn × kmax block indices (−1 padded), out_obj: topn × 5 [obj, n, mean, sd, t]; returns
/// how many were found
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_compose(ptrs: *const u64, nb: usize, nw: usize, close: *const f64, m: usize, npd: usize, last: *const i64,
                                        nd: usize, h: i64, cool: i64, cross: i32, win: *const u64, dir: f64, mode: i32, base: *const f64,
                                        grp: *const i32, role: *const i32, prior: *const f64, red: *const f64, avoid: *const u8,
                                        fold: *const u8, nf: usize, cfg: *const f64, out_sets: *mut i32, out_obj: *mut f64,
                                        threads: usize) -> i64 {
    std::panic::catch_unwind(|| {
        let c = std::slice::from_raw_parts(cfg, 12);
        let cf = Cfg { kmin: c[0] as usize, kmax: c[1] as usize, beam: c[2] as usize, nmin: c[3], nmax: c[4], red_max: c[5], w_prior: c[6],
                       need_all: c[7] as i32, need_any: c[8] as i32, w_avoid: c[9], topn: c[10] as usize, min_diff: c[11] as usize };
        let ps = std::slice::from_raw_parts(ptrs, nb);
        let cl = std::slice::from_raw_parts(close, m);
        let la = std::slice::from_raw_parts(last, nd);
        let w = std::slice::from_raw_parts(win, nw);
        let g = std::slice::from_raw_parts(grp, nb);
        let rl = std::slice::from_raw_parts(role, nb);
        let pr = std::slice::from_raw_parts(prior, nb);
        let rd = std::slice::from_raw_parts(red, nb * nb);
        let av: Option<&[u8]> = if avoid.is_null() { None } else { Some(std::slice::from_raw_parts(avoid, nd)) };
        let fo: &[u8] = std::slice::from_raw_parts(fold, nd);
        let b2 = [*base, *base.add(1)];
        let eval = |bits: &[u64], set: &[u32], eps: &mut Vec<usize>| -> (f64, [f64; 4]) {
            let mk = Mkt { close: cl, npd, last: la, h, cross: cross != 0 };
            episodes(bits, &mk, cool, eps);
            let st = ep_stats(eps, &mk, dir, mode, &b2);
            let mut ps_ = 0.0;
            for &j in set {
                ps_ += pr[j as usize];
            }
            let share = match av {
                Some(a) if !eps.is_empty() => eps.iter().filter(|&&t| a[t / npd] != 0).count() as f64 / eps.len() as f64,
                _ => 0.0,
            };
            let cons = fold_cons(eps, &mk, dir, mode, &b2, fo, nf);
            (objective(&st, &cf, ps_ / set.len() as f64, share, cons), st)
        };
        // level 1
        let mut cands: Vec<State> = Vec::with_capacity(nb);
        {
            let mut eps = Vec::new();
            for j in 0..nb {
                let x = words(ps[j], nw);
                let bits: Vec<u64> = (0..nw).map(|k| x[k] & w[k]).collect();
                let set = vec![j as u32];
                let (o, st) = eval(&bits, &set, &mut eps);
                cands.push(State { set, bits, obj: o, st });
            }
        }
        cands.sort_by(better);
        let mut beam: Vec<State> = cands.into_iter().take(cf.beam).collect();
        let mut pool: Vec<State> = Vec::new();
        let roles_ok = |set: &[u32]| -> bool {
            let mut r = 0;
            for &j in set {
                r |= rl[j as usize];
            }
            (r & cf.need_all) == cf.need_all && (cf.need_any == 0 || (r & cf.need_any) != 0)
        };
        for k in 2..=cf.kmax {
            // candidate extensions, in order (deduplicated by the sorted set)
            let mut ext: Vec<(usize, u32)> = Vec::new();
            let mut seen: std::collections::HashSet<Vec<u32>> = std::collections::HashSet::new();
            for (si, s) in beam.iter().enumerate() {
                for j in 0..nb as u32 {
                    if s.set.contains(&j) || s.set.iter().any(|&i| g[i as usize] == g[j as usize]) {
                        continue;
                    }
                    if s.set.iter().any(|&i| rd[i as usize * nb + j as usize] > cf.red_max) {
                        continue;
                    }
                    let mut ns = s.set.clone();
                    ns.push(j);
                    ns.sort();
                    if seen.insert(ns) {
                        ext.push((si, j));
                    }
                }
            }
            if ext.is_empty() {
                break;
            }
            let chunks = split(ext.len(), threads);
            let beam_ref = &beam;
            let ext_ref = &ext;
            let parts: Vec<Vec<State>> = thread::scope(|sc| {
                let hs: Vec<_> = chunks
                    .iter()
                    .map(|&(a, b)| {
                        let ev = &eval;
                        sc.spawn(move || {
                            let mut eps = Vec::new();
                            (a..b)
                                .map(|q| {
                                    let (si, j) = ext_ref[q];
                                    let s = &beam_ref[si];
                                    let x = words(ps[j as usize], nw);
                                    let bits: Vec<u64> = (0..nw).map(|kk| s.bits[kk] & x[kk]).collect();
                                    let mut set = s.set.clone();
                                    set.push(j);
                                    set.sort();
                                    let (o, st) = ev(&bits, &set, &mut eps);
                                    State { set, bits, obj: o, st }
                                })
                                .collect()
                        })
                    })
                    .collect();
                hs.into_iter().map(|h| h.join().unwrap()).collect()
            });
            let mut next: Vec<State> = parts.into_iter().flatten().collect();
            next.sort_by(better);
            if k >= cf.kmin {
                for s in next.iter() {
                    if s.obj > -1e8 && roles_ok(&s.set) {
                        pool.push(State { set: s.set.clone(), bits: Vec::new(), obj: s.obj, st: s.st });
                    }
                }
            }
            next.truncate(cf.beam);
            beam = next;
        }
        pool.sort_by(better);
        let mut picked: Vec<State> = Vec::new();
        for s in pool.into_iter() {
            if picked.len() >= cf.topn {
                break;
            }
            if picked.iter().all(|p| diff(&p.set, &s.set) >= cf.min_diff) {
                picked.push(s);
            }
        }
        let os = std::slice::from_raw_parts_mut(out_sets, cf.topn * cf.kmax);
        let oo = std::slice::from_raw_parts_mut(out_obj, cf.topn * 5);
        for v in os.iter_mut() {
            *v = -1;
        }
        for (i, s) in picked.iter().enumerate() {
            for (k, &j) in s.set.iter().enumerate() {
                os[i * cf.kmax + k] = j as i32;
            }
            oo[i * 5..i * 5 + 5].copy_from_slice(&[s.obj, s.st[0], s.st[1], s.st[2], s.st[3]]);
        }
        picked.len() as i64
    })
    .unwrap_or(-9)
}

/// the stats [n, mean, sd, t, fold share] of given block SETS (their bits AND the window) — set_ix flattened, set_off[k] … set_off[k + 1];
/// out: nsets × 5
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_setstats(ptrs: *const u64, nw: usize, close: *const f64, m: usize, npd: usize, last: *const i64, nd: usize,
                                         h: i64, cool: i64, cross: i32, win: *const u64, dir: f64, mode: i32, base: *const f64,
                                         set_ix: *const i32, set_off: *const i64, nsets: usize, fold: *const u8, nf: usize, out: *mut f64,
                                         threads: usize) -> i32 {
    std::panic::catch_unwind(|| {
        let off = std::slice::from_raw_parts(set_off, nsets + 1);
        let six = std::slice::from_raw_parts(set_ix, off[nsets] as usize);
        let cl = std::slice::from_raw_parts(close, m);
        let la = std::slice::from_raw_parts(last, nd);
        let w = std::slice::from_raw_parts(win, nw);
        let fo = std::slice::from_raw_parts(fold, nd);
        let b2 = [*base, *base.add(1)];
        let o = std::slice::from_raw_parts_mut(out, nsets * 5);
        let nb = six.iter().map(|&x| x as usize + 1).max().unwrap_or(0);
        let ps: &[u64] = if nb == 0 { &[] } else { std::slice::from_raw_parts(ptrs, nb) };
        let chunks = split(nsets, threads);
        let res: Vec<Vec<[f64; 5]>> = thread::scope(|sc| {
            let hs: Vec<_> = chunks
                .iter()
                .map(|&(a, b)| {
                    sc.spawn(move || {
                        let mk = Mkt { close: cl, npd, last: la, h, cross: cross != 0 };
                        let mut eps = Vec::new();
                        (a..b)
                            .map(|k| {
                                let mut buf: Vec<u64> = w.to_vec();
                                for q in off[k] as usize..off[k + 1] as usize {
                                    let x = words(ps[six[q] as usize], nw);
                                    for i in 0..nw {
                                        buf[i] &= x[i];
                                    }
                                }
                                episodes(&buf, &mk, cool, &mut eps);
                                let st = ep_stats(&eps, &mk, dir, mode, &b2);
                                [st[0], st[1], st[2], st[3], fold_cons(&eps, &mk, dir, mode, &b2, fo, nf)]
                            })
                            .collect()
                    })
                })
                .collect();
            hs.into_iter().map(|h| h.join().unwrap()).collect()
        });
        let mut i = 0;
        for part in res {
            for r in part {
                o[i * 5..i * 5 + 5].copy_from_slice(&r);
                i += 1;
            }
        }
        0
    })
    .unwrap_or(-9)
}

/// the exits: every set of kmin … kmax exit blocks (different groups, no pair repeating another, ≥ min_roles of quick / fade / trend), each
/// judged on the given entries: an exit at the first minute any of them is true after the entry (within hold, the day's square-off unless
/// trades cross days), against holding to that end. value (directional) = dir × move; (range) = theta × minutes held − |move|.
/// cfg = [kmin, kmax, red_max, w_prior, min_roles, topn, theta]; out_sets: topn × kmax, out_obj: topn × 5 [obj, n, mean, sd, t]
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_exits(ptrs: *const u64, nb: usize, nw: usize, close: *const f64, m: usize, npd: usize, last: *const i64,
                                      nd: usize, hold: i64, cross: i32, eps: *const i64, ne: usize, dir: f64, mode: i32, grp: *const i32,
                                      xrole: *const i32, prior: *const f64, red: *const f64, cfg: *const f64, out_sets: *mut i32,
                                      out_obj: *mut f64, threads: usize) -> i64 {
    std::panic::catch_unwind(|| {
        let c = std::slice::from_raw_parts(cfg, 7);
        let (kmin, kmax, red_max, w_prior, min_roles, topn, theta) =
            (c[0] as usize, c[1] as usize, c[2], c[3], c[4] as u32, c[5] as usize, c[6]);
        let ps = std::slice::from_raw_parts(ptrs, nb);
        let mk = Mkt { close: std::slice::from_raw_parts(close, m), npd, last: std::slice::from_raw_parts(last, nd), h: hold,
                       cross: cross != 0 };
        let ep = std::slice::from_raw_parts(eps, ne);
        let g = std::slice::from_raw_parts(grp, nb);
        let xr = std::slice::from_raw_parts(xrole, nb);
        let pr = std::slice::from_raw_parts(prior, nb);
        let rd = std::slice::from_raw_parts(red, nb * nb);
        // each entry's window end and, per block, its first true minute in (entry, end]
        let ends: Vec<usize> = ep.iter().map(|&e| mk.end_of(e as usize, hold)).collect();
        let first: Vec<Vec<i64>> = (0..nb)
            .map(|b| {
                let x = words(ps[b], nw);
                ep.iter()
                    .zip(ends.iter())
                    .map(|(&e, &u)| {
                        let mut t = e as usize + 1;
                        while t <= u {
                            if bit(x, t) {
                                return t as i64;
                            }
                            t += 1;
                        }
                        -1
                    })
                    .collect()
            })
            .collect();
        let val = |e: usize, u: usize| -> f64 {
            let r = mk.ret(e, u);
            let r = if r.is_finite() { r } else { 0.0 };
            if mode == 0 { dir * r } else { theta * (u as f64 - e as f64) - r.abs() }
        };
        let holdv: Vec<f64> = ep.iter().zip(ends.iter()).map(|(&e, &u)| val(e as usize, u)).collect();
        // every allowed set, in lexicographic order
        let mut sets: Vec<Vec<u32>> = Vec::new();
        fn rec(start: usize, cur: &mut Vec<u32>, nb: usize, kmax: usize, kmin: usize, g: &[i32], rd: &[f64], red_max: f64,
               out: &mut Vec<Vec<u32>>) {
            if cur.len() >= kmin {
                out.push(cur.clone());
            }
            if cur.len() == kmax {
                return;
            }
            for j in start..nb {
                if cur.iter().any(|&i| g[i as usize] == g[j] || rd[i as usize * nb + j] > red_max) {
                    continue;
                }
                cur.push(j as u32);
                rec(j + 1, cur, nb, kmax, kmin, g, rd, red_max, out);
                cur.pop();
            }
        }
        rec(0, &mut Vec::new(), nb, kmax, kmin, g, rd, red_max, &mut sets);
        let sets: Vec<Vec<u32>> = sets
            .into_iter()
            .filter(|s| {
                let mut r = 0i32;
                for &j in s {
                    r |= xr[j as usize];
                }
                (r as u32).count_ones() >= min_roles
            })
            .collect();
        let chunks = split(sets.len(), threads);
        let sets_ref = &sets;
        let res: Vec<Vec<(f64, [f64; 4])>> = thread::scope(|sc| {
            let hs: Vec<_> = chunks
                .iter()
                .map(|&(a, b)| {
                    let (first, ends, holdv, val) = (&first, &ends, &holdv, &val);
                    sc.spawn(move || {
                        (a..b)
                            .map(|q| {
                                let s = &sets_ref[q];
                                let n = ep.len();
                                if n == 0 {
                                    return (-1e9, [0.0; 4]);
                                }
                                let bf = |i: usize| -> f64 {
                                    let mut u: i64 = -1;
                                    for &j in s {
                                        let f = first[j as usize][i];
                                        if f >= 0 && (u < 0 || f < u) {
                                            u = f;
                                        }
                                    }
                                    let ux = if u < 0 { ends[i] } else { u as usize };
                                    val(ep[i] as usize, ux) - holdv[i]
                                };
                                let mut sm = 0.0;
                                for i in 0..n {
                                    sm += bf(i);
                                }
                                let mean = sm / n as f64;
                                let (sd, t) = if n > 1 {
                                    let mut q2 = 0.0;
                                    for i in 0..n {
                                        let d = bf(i) - mean;
                                        q2 += d * d;
                                    }
                                    let sd = (q2 / (n as f64 - 1.0)).sqrt();
                                    (sd, if sd > 0.0 { mean / (sd / (n as f64).sqrt()) } else { 0.0 })
                                } else {
                                    (0.0, 0.0)
                                };
                                let mut pm = 0.0;
                                for &j in s {
                                    pm += pr[j as usize];
                                }
                                (t + w_prior * pm / s.len() as f64, [n as f64, mean, sd, t])
                            })
                            .collect()
                    })
                })
                .collect();
            hs.into_iter().map(|h| h.join().unwrap()).collect()
        });
        let mut all: Vec<(f64, usize, [f64; 4])> = res.into_iter().flatten().enumerate().map(|(i, (o, st))| (o, i, st)).collect();
        all.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal).then(sets[a.1].cmp(&sets[b.1])));
        let os = std::slice::from_raw_parts_mut(out_sets, topn * kmax);
        let oo = std::slice::from_raw_parts_mut(out_obj, topn * 5);
        for v in os.iter_mut() {
            *v = -1;
        }
        let mut k = 0;
        for (o, i, st) in all.into_iter() {
            if k >= topn {
                break;
            }
            for (q, &j) in sets[i].iter().enumerate() {
                os[k * kmax + q] = j as i32;
            }
            oo[k * 5..k * 5 + 5].copy_from_slice(&[o, st[0], st[1], st[2], st[3]]);
            k += 1;
        }
        k as i64
    })
    .unwrap_or(-9)
}

/// given exit SETS (block indices into ptrs; set_ix flattened, set_off) judged on the entries like lc_tpl_exits → out: nsets × 4 [n, mean,
/// sd, t] (the suggestions: the exits there now + one candidate)
#[no_mangle]
pub unsafe extern "C" fn lc_tpl_exit_eval(ptrs: *const u64, nb: usize, nw: usize, close: *const f64, m: usize, npd: usize, last: *const i64,
                                          nd: usize, hold: i64, cross: i32, eps: *const i64, ne: usize, dir: f64, mode: i32, theta: f64,
                                          set_ix: *const i32, set_off: *const i64, nsets: usize, out: *mut f64, threads: usize) -> i32 {
    std::panic::catch_unwind(|| {
        let ps = std::slice::from_raw_parts(ptrs, nb);
        let mk = Mkt { close: std::slice::from_raw_parts(close, m), npd, last: std::slice::from_raw_parts(last, nd), h: hold,
                       cross: cross != 0 };
        let ep = std::slice::from_raw_parts(eps, ne);
        let off = std::slice::from_raw_parts(set_off, nsets + 1);
        let six = std::slice::from_raw_parts(set_ix, off[nsets] as usize);
        let ends: Vec<usize> = ep.iter().map(|&e| mk.end_of(e as usize, hold)).collect();
        let first: Vec<Vec<i64>> = (0..nb)
            .map(|b| {
                let x = words(ps[b], nw);
                ep.iter()
                    .zip(ends.iter())
                    .map(|(&e, &u)| {
                        let mut t = e as usize + 1;
                        while t <= u {
                            if bit(x, t) {
                                return t as i64;
                            }
                            t += 1;
                        }
                        -1
                    })
                    .collect()
            })
            .collect();
        let val = |e: usize, u: usize| -> f64 {
            let r = mk.ret(e, u);
            let r = if r.is_finite() { r } else { 0.0 };
            if mode == 0 { dir * r } else { theta * (u as f64 - e as f64) - r.abs() }
        };
        let holdv: Vec<f64> = ep.iter().zip(ends.iter()).map(|(&e, &u)| val(e as usize, u)).collect();
        let o = std::slice::from_raw_parts_mut(out, nsets * 4);
        let chunks = split(nsets, threads);
        let res: Vec<Vec<[f64; 4]>> = thread::scope(|sc| {
            let hs: Vec<_> = chunks
                .iter()
                .map(|&(a, b)| {
                    let (first, ends, holdv, val) = (&first, &ends, &holdv, &val);
                    sc.spawn(move || {
                        (a..b)
                            .map(|k| {
                                let s = &six[off[k] as usize..off[k + 1] as usize];
                                let n = ep.len();
                                if n == 0 {
                                    return [0.0; 4];
                                }
                                let bf = |i: usize| -> f64 {
                                    let mut u: i64 = -1;
                                    for &j in s {
                                        let f = first[j as usize][i];
                                        if f >= 0 && (u < 0 || f < u) {
                                            u = f;
                                        }
                                    }
                                    let ux = if u < 0 { ends[i] } else { u as usize };
                                    val(ep[i] as usize, ux) - holdv[i]
                                };
                                let mut sm = 0.0;
                                for i in 0..n {
                                    sm += bf(i);
                                }
                                let mean = sm / n as f64;
                                if n < 2 {
                                    return [n as f64, mean, 0.0, 0.0];
                                }
                                let mut q2 = 0.0;
                                for i in 0..n {
                                    let d = bf(i) - mean;
                                    q2 += d * d;
                                }
                                let sd = (q2 / (n as f64 - 1.0)).sqrt();
                                [n as f64, mean, sd, if sd > 0.0 { mean / (sd / (n as f64).sqrt()) } else { 0.0 }]
                            })
                            .collect()
                    })
                })
                .collect();
            hs.into_iter().map(|h| h.join().unwrap()).collect()
        });
        let mut i = 0;
        for part in res {
            for r in part {
                o[i * 4..i * 4 + 4].copy_from_slice(&r);
                i += 1;
            }
        }
        0
    })
    .unwrap_or(-9)
}
