//! The indicator recursions of engine/indicators.py — the Python loops, line for line. The vectorised numpy parts (windows, sums, the
//! seed mean) stay in numpy and are passed in, so their rounding is numpy's own. Outputs arrive filled with NaN.

use crate::pyf::{py_max, py_min};
use std::slice;

unsafe fn rd<'a>(p: *const f64, n: usize) -> &'a [f64] {
    if n == 0 {
        &[]
    } else {
        slice::from_raw_parts(p, n)
    }
}
unsafe fn wr<'a>(p: *mut f64, n: usize) -> &'a mut [f64] {
    if n == 0 {
        &mut []
    } else {
        slice::from_raw_parts_mut(p, n)
    }
}

/// _ema(x, n, alpha) from out[n − 1] = seed (numpy's x[:n].mean()): v += a · (x[i] − v)
#[no_mangle]
pub unsafe extern "C" fn lc_ema(x: *const f64, len: usize, n: i64, a: f64, seed: f64, out: *mut f64) {
    let x = rd(x, len);
    let out = wr(out, len);
    if n < 1 || (len as i64) < n {
        return;
    }
    let n = n as usize;
    let mut v = seed;
    out[n - 1] = v;
    for i in n..len {
        v += a * (x[i] - v);
        out[i] = v;
    }
}

/// _supertrend's band loop (atr, ub, lb from numpy)
#[no_mangle]
pub unsafe extern "C" fn lc_supertrend(c: *const f64, ub: *const f64, lb: *const f64, atr: *const f64, len: usize, st: *mut f64, dirn: *mut f64) {
    let (c, ub, lb, atr) = (rd(c, len), rd(ub, len), rd(lb, len), rd(atr, len));
    let (st, dirn) = (wr(st, len), wr(dirn, len));
    let (mut fu, mut fl, mut d) = (f64::NAN, f64::NAN, 1i32);
    for i in 0..len {
        if atr[i].is_nan() {
            continue;
        }
        let cp = c[if i == 0 { len - 1 } else { i - 1 }]; // Python's c[i - 1]: c[-1] at i = 0
        fu = if fu.is_nan() || ub[i] < fu || cp > fu { ub[i] } else { fu };
        fl = if fl.is_nan() || lb[i] > fl || cp < fl { lb[i] } else { fl };
        if d == 1 && c[i] < fl {
            d = -1;
        } else if d == -1 && c[i] > fu {
            d = 1;
        }
        st[i] = if d == 1 { fl } else { fu };
        dirn[i] = d as f64;
    }
}

/// _fisher's loop (hl2, hi, lo from numpy)
#[no_mangle]
pub unsafe extern "C" fn lc_fisher(hl2: *const f64, hi: *const f64, lo: *const f64, len: usize, fish: *mut f64) {
    let (hl2, hi, lo) = (rd(hl2, len), rd(hi, len), rd(lo, len));
    let fish = wr(fish, len);
    let (mut pv, mut pf) = (0.0f64, 0.0f64);
    for i in 0..len {
        let rng = hi[i] - lo[i];
        if rng.is_nan() || rng == 0.0 {
            pv = 0.0;
            pf = 0.0;
            continue;
        }
        let mut v = 0.66 * ((hl2[i] - lo[i]) / rng - 0.5) + 0.67 * pv;
        v = if v > 0.99 { 0.999 } else if v < -0.99 { -0.999 } else { v };
        let f = 0.5 * ((1.0 + v) / (1.0 - v)).ln() + 0.5 * pf;
        fish[i] = f;
        pv = v;
        pf = f;
    }
}

/// _halftrend's loop (hp, lp, hma, lma, dev from numpy)
#[no_mangle]
pub unsafe extern "C" fn lc_halftrend(h: *const f64, l: *const f64, c: *const f64, hp: *const f64, lp: *const f64, hma: *const f64, lma: *const f64,
                                      dev: *const f64, len: usize, ht: *mut f64, dirn: *mut f64, hi: *mut f64, lo: *mut f64) {
    let (h, l, c, hp, lp, hma, lma, dev) = (rd(h, len), rd(l, len), rd(c, len), rd(hp, len), rd(lp, len), rd(hma, len), rd(lma, len), rd(dev, len));
    let (ht, dirn, hi, lo) = (wr(ht, len), wr(dirn, len), wr(hi, len), wr(lo, len));
    let (mut trend, mut nxt, mut prev_trend) = (0i32, 0i32, i32::MIN); // MIN = None
    let (mut up, mut down) = (0.0f64, 0.0f64);
    let (mut maxlow, mut minhigh) = if len > 0 { (l[0], h[0]) } else { (0.0, 0.0) };
    for i in 0..len {
        if hp[i].is_nan() {
            continue;
        }
        let (pl, ph) = if i > 0 { (l[i - 1], h[i - 1]) } else { (l[i], h[i]) };
        if nxt == 1 {
            maxlow = py_max(lp[i], maxlow);
            if hma[i] < maxlow && c[i] < pl {
                trend = 1;
                nxt = 0;
                minhigh = hp[i];
            }
        } else {
            minhigh = py_min(hp[i], minhigh);
            if lma[i] > minhigh && c[i] > ph {
                trend = 0;
                nxt = 1;
                maxlow = lp[i];
            }
        }
        let line;
        if trend == 0 {
            up = if prev_trend != i32::MIN && prev_trend != 0 { down } else { py_max(maxlow, up) };
            line = up;
        } else {
            down = if prev_trend != i32::MIN && prev_trend != 1 { up } else { py_min(minhigh, down) };
            line = down;
        }
        ht[i] = line;
        dirn[i] = if trend == 0 { 1.0 } else { -1.0 };
        hi[i] = line + dev[i];
        lo[i] = line - dev[i];
        prev_trend = trend;
    }
}

/// _chandelier's loop (atr = multiplier × RMA, hh, ll from numpy)
#[no_mangle]
pub unsafe extern "C" fn lc_chandelier(c: *const f64, hh: *const f64, ll: *const f64, atr: *const f64, len: usize, ls: *mut f64, ss: *mut f64, dirn: *mut f64) {
    let (c, hh, ll, atr) = (rd(c, len), rd(hh, len), rd(ll, len), rd(atr, len));
    let (ls, ss, dirn) = (wr(ls, len), wr(ss, len), wr(dirn, len));
    let (mut pls, mut pss, mut d) = (f64::NAN, f64::NAN, 1i32);
    for i in 0..len {
        let (mut a, mut b) = (hh[i] - atr[i], ll[i] + atr[i]);
        if a.is_nan() || b.is_nan() {
            continue;
        }
        let lp = if pls.is_nan() { a } else { pls };
        let sp = if pss.is_nan() { b } else { pss };
        if i > 0 && c[i - 1] > lp {
            a = py_max(a, lp);
        }
        if i > 0 && c[i - 1] < sp {
            b = py_min(b, sp);
        }
        d = if c[i] > sp { 1 } else if c[i] < lp { -1 } else { d };
        ls[i] = a;
        ss[i] = b;
        dirn[i] = d as f64;
        pls = a;
        pss = b;
    }
}

/// _psar (TradingView's ta.sar)
#[no_mangle]
pub unsafe extern "C" fn lc_psar(h: *const f64, l: *const f64, c: *const f64, len: usize, start: f64, inc: f64, mx: f64, out: *mut f64, dirn: *mut f64) {
    let (h, l, c) = (rd(h, len), rd(l, len), rd(c, len));
    let (out, dirn) = (wr(out, len), wr(dirn, len));
    if len < 2 {
        return;
    }
    let mut below = c[1] > c[0];
    let (mut mm, mut res, mut acc) = if below { (h[1], l[0], start) } else { (l[1], h[0], start) };
    for i in 1..len {
        let mut first = i == 1;
        res = res + acc * (mm - res);
        if below {
            if res > l[i] {
                first = true;
                below = false;
                res = py_max(h[i], mm);
                mm = l[i];
                acc = start;
            }
        } else if res < h[i] {
            first = true;
            below = true;
            res = py_min(l[i], mm);
            mm = h[i];
            acc = start;
        }
        if !first {
            if below && h[i] > mm {
                mm = h[i];
                acc = py_min(acc + inc, mx);
            } else if !below && l[i] < mm {
                mm = l[i];
                acc = py_min(acc + inc, mx);
            }
        }
        if below {
            res = if i > 1 { py_min(py_min(res, l[i - 1]), l[i - 2]) } else { py_min(res, l[i - 1]) };
        } else {
            res = if i > 1 { py_max(py_max(res, h[i - 1]), h[i - 2]) } else { py_max(res, h[i - 1]) };
        }
        out[i] = res;
        dirn[i] = if below { 1.0 } else { -1.0 };
    }
}

/// heikin_ashi's open loop (hc = (o + h + l + c) / 4 from numpy)
#[no_mangle]
pub unsafe extern "C" fn lc_ha_open(o: *const f64, c: *const f64, hc: *const f64, len: usize, ho: *mut f64) {
    let (o, c, hc) = (rd(o, len), rd(c, len), rd(hc, len));
    let ho = wr(ho, len);
    let (mut po, mut pc) = (f64::NAN, f64::NAN);
    for i in 0..len {
        if hc[i].is_nan() {
            ho[i] = f64::NAN;
            continue;
        }
        ho[i] = if po.is_nan() { (o[i] + c[i]) / 2.0 } else { (po + pc) / 2.0 };
        po = ho[i];
        pc = hc[i];
    }
}

/// _vwap: per day, the running Σ(price × volume) (NaN products count 0, as nancumsum) ÷ the running volume; nb bars a day
#[no_mangle]
pub unsafe extern "C" fn lc_vwap(tp: *const f64, v: *const f64, len: usize, nb: usize, out: *mut f64) {
    let (tp, v) = (rd(tp, len), rd(v, len));
    let out = wr(out, len);
    if nb == 0 {
        return;
    }
    let (mut pv, mut vv) = (0.0f64, 0.0f64);
    for i in 0..len {
        let x = tp[i] * v[i];
        let x = if x.is_nan() { 0.0 } else { x };
        if i % nb == 0 {
            pv = x;
            vv = v[i];
        } else {
            pv += x;
            vv += v[i];
        }
        out[i] = if vv > 0.0 { pv / vv } else { f64::NAN };
    }
}
