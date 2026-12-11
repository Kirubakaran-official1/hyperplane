//! The indicators' numpy steps in Rust (round 59; owner 2026-11-29: "why Python for the indicators — use Rust as much as possible, Python
//! just the backup"): engine/indicators.py's building blocks with numpy's own arithmetic, so every indicator gives the same numbers:
//!   · bars: a k-minute candle from its minutes — the first minute's open, nanmax / nanmin of the highs / lows in float32, the last minute's
//!     close, the volume's nansum in float32 (numpy's pairwise_sum on float32), the last minute's open interest
//!   · to_minutes: each minute the value of the last bar closed by it (a day's first minutes: the day before's last bar)
//!   · sma by numpy's cumsum (added in order from 0.0); a window's mean / std / sum by numpy's pairwise_sum per window (np.mean /
//!     np.std / np.sum over sliding_window_view's rows); a window's max / min (np.max / np.min: NaN wins); argmax / argmin (the first)
//! Checked bit for bit against numpy (scratchpad npx_unit.py) and through every indicator (core_cmp).

use std::slice;

/// numpy's pairwise_sum on float32 (loops_utils.h.src, float accumulators)
fn pairwise_f32(a: &[f32]) -> f32 {
    let n = a.len();
    if n < 8 {
        let mut res = 0.0f32;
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
        pairwise_f32(&a[..n2]) + pairwise_f32(&a[n2..])
    }
}

/// np.sum of a window: numpy's pairwise_sum added to the 0.0 it starts from (so a sum of −0.0s is +0.0, as numpy)
#[inline]
fn pw(a: &[f64]) -> f64 {
    0.0 + crate::stats::pairwise(a)
}

/// indicators._bars: base (D, N, F) float32 → open, high, low, close (+ volume when F > 4, + oi when F > 5), D · nb each (float64)
#[no_mangle]
pub unsafe extern "C" fn lc_bars(base: *const f32, d: usize, n: usize, f: usize, tf: usize, out: *mut f64) -> i32 {
    if tf == 0 || f < 4 {
        return -3;
    }
    let b = slice::from_raw_parts(base, d * n * f);
    let nb = (n + tf - 1) / tf;
    let nout = 4 + (f > 4) as usize + (f > 5) as usize;
    let o = slice::from_raw_parts_mut(out, nout * d * nb);
    let at = |dd: usize, m: usize, k: usize| b[(dd * n + m) * f + k];
    let mut vol = vec![0.0f32; tf];
    for dd in 0..d {
        for k in 0..nb {
            let (m0, m1) = (k * tf, ((k + 1) * tf).min(n)); // the bar's minutes (the last bar of a day may be shorter: numpy pads NaN)
            let i = dd * nb + k;
            o[i] = at(dd, m0, 0) as f64;
            let (mut hi, mut lo) = (f32::NAN, f32::NAN);
            for m in m0..m1 {
                let (h, l) = (at(dd, m, 1), at(dd, m, 2));
                if !h.is_nan() && (hi.is_nan() || h > hi) {
                    hi = h;
                }
                if !l.is_nan() && (lo.is_nan() || l < lo) {
                    lo = l;
                }
            }
            o[d * nb + i] = hi as f64;
            o[2 * d * nb + i] = lo as f64;
            o[3 * d * nb + i] = at(dd, m1 - 1, 3) as f64;
            if f > 4 {
                // np.nansum over the bar's tf minutes (the padding counts as 0): float32 pairwise
                for (t, m) in (m0..m0 + tf).enumerate() {
                    let v = if m < m1 { at(dd, m, 4) } else { 0.0 };
                    vol[t] = if v.is_nan() { 0.0 } else { v };
                }
                o[4 * d * nb + i] = pairwise_f32(&vol[..tf]) as f64;
            }
            if f > 5 {
                o[5 * d * nb + i] = at(dd, m1 - 1, 5) as f64;
            }
        }
    }
    0
}

/// indicators.to_minutes: bar values (D · nb) → D · N minutes, each the last bar closed by it (−1: yesterday's last bar)
#[no_mangle]
pub unsafe extern "C" fn lc_to_minutes(v: *const f64, d: usize, n: usize, tf: usize, out: *mut f64) {
    let nb = (n + tf - 1) / tf;
    let v = slice::from_raw_parts(v, d * nb);
    let o = slice::from_raw_parts_mut(out, d * n);
    for dd in 0..d {
        for m in 0..n {
            // ends[k] = min((k + 1) · tf, N) − 1; k_in_day = the last k with ends[k] ≤ m
            let k = ((m + 1) / tf) as i64 - 1;
            let k = if (m + 1) == n && n % tf != 0 { (nb - 1) as i64 } else { k };
            let g = dd as i64 * nb as i64 + k;
            o[dd * n + m] = if g >= 0 { v[g as usize] } else { f64::NAN };
        }
    }
}

/// indicators._sma (numpy's cumsum from 0.0, then (cs[n:] − cs[:−n]) / n)
#[no_mangle]
pub unsafe extern "C" fn lc_sma(x: *const f64, len: usize, n: usize, out: *mut f64) {
    let x = slice::from_raw_parts(x, len);
    let o = slice::from_raw_parts_mut(out, len);
    o.iter_mut().for_each(|v| *v = f64::NAN);
    if n == 0 || len < n {
        return;
    }
    let mut cs = Vec::with_capacity(len + 1);
    cs.push(0.0f64);
    let mut c = 0.0f64;
    for &v in x {
        c += v;
        cs.push(c);
    }
    let nf = n as f64;
    for i in n - 1..len {
        o[i] = (cs[i + 1] - cs[i + 1 - n]) / nf;
    }
}

/// np.mean of x (a 1-D contiguous array: np.add.reduce in 8,192-value chunks from 0.0, ÷ len)
#[no_mangle]
pub unsafe extern "C" fn lc_mean(x: *const f64, len: usize) -> f64 {
    crate::stats::np_sum(slice::from_raw_parts(x, len)) / len as f64
}

/// a window function over the last n points (sliding_window_view rows): kind 0 max · 1 min · 2 sum · 3 std (ddof 0) · 4 mean ·
/// 5 mean absolute deviation from the window's mean (CCI) · 6 argmax of the window newest first · 7 argmin newest first (Aroon)
#[no_mangle]
pub unsafe extern "C" fn lc_window(x: *const f64, len: usize, n: usize, kind: i32, out: *mut f64) {
    let x = slice::from_raw_parts(x, len);
    let o = slice::from_raw_parts_mut(out, len);
    o.iter_mut().for_each(|v| *v = f64::NAN);
    if n == 0 || len < n {
        return;
    }
    let mut buf = vec![0.0f64; n];
    let nf = n as f64;
    for i in n - 1..len {
        let w = &x[i + 1 - n..=i];
        o[i] = match kind {
            0 | 1 => {
                // np.max / np.min: a NaN anywhere wins (the first NaN met); among equal values the later one (numpy: −0.0 / 0.0)
                let mut m = w[0];
                for &v in &w[1..] {
                    if m.is_nan() {
                        break;
                    }
                    if v.is_nan() || (kind == 0 && v >= m) || (kind == 1 && v <= m) {
                        m = v;
                    }
                }
                m
            }
            2 => pw(w),
            3 => {
                let mean = pw(w) / nf;
                for (k, &v) in w.iter().enumerate() {
                    let dv = v - mean;
                    buf[k] = dv * dv;
                }
                (pw(&buf) / nf).sqrt()
            }
            4 => pw(w) / nf,
            5 => {
                let mean = pw(w) / nf;
                for (k, &v) in w.iter().enumerate() {
                    buf[k] = (v - mean).abs();
                }
                pw(&buf) / nf
            }
            _ => {
                // np.argmax / np.argmin of the window newest first: the first extreme from the newest (NaN: the first NaN)
                let mut best = 0usize;
                let mut bv = w[n - 1];
                for k in 1..n {
                    let v = w[n - 1 - k];
                    if bv.is_nan() {
                        break;
                    }
                    if v.is_nan() || (kind == 6 && v > bv) || (kind == 7 && v < bv) {
                        bv = v;
                        best = k;
                    }
                }
                best as f64
            }
        };
    }
}
