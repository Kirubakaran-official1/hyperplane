//! The Premium Finder's market scan and trade reading (owner 2026-12-24: "go through all the expiries and all the ±40 / ±20 strikes …
//! the best high-liquid premium that fills lots of lots in very little time, tracks the index — spot and futures, both — and does not hunt
//! the stop loss … the depth: where the liquidity lies … use the math … use the Rust engine completely").
//!
//! lc_prem_scan: one day's chain of one expiry, one side (CE or PE), every stored strike, minute by minute → added into per-group sums
//! (groups = the premium bands the finder tries, then the strikes' places from the money). lc_prem_leg: one trade leg's held minutes → its
//! tracking sums against the index and against the futures. All sums are plain f64 additions; the caller (premfind.py) turns them into
//! numbers. A minute counts from the minute before: its premium band and its place are the ones you held into it.

pub const HB: usize = 64; // the volume histogram: bin = floor(4 · log2(1 + lots)), the last bin open-ended
pub const TRK: usize = 14; // the tracking sums (see track_add)
pub const F: usize = 5 + HB + 2 * TRK + 2; // per group: seen, traded, Σ lots, Σ oi lots, n oi, histogram, tracking spot, tracking futures, Σ premium, Σ place

#[inline]
fn track_add(t: &mut [f64], x: f64, y: f64, xp: f64, big: bool) {
    // n, Σx, Σy, Σxx, Σyy, Σxy, Σxy (x>0), Σxx (x>0), Σxy (x<0), Σxx (x<0), Σ x_{t−1}·y, Σ x_{t−1}², big moves, stuck big moves
    t[0] += 1.0;
    t[1] += x;
    t[2] += y;
    t[3] += x * x;
    t[4] += y * y;
    t[5] += x * y;
    if x > 0.0 {
        t[6] += x * y;
        t[7] += x * x;
    } else if x < 0.0 {
        t[8] += x * y;
        t[9] += x * x;
    }
    if xp.is_finite() {
        t[10] += xp * y;
        t[11] += xp * xp;
    }
    if big {
        t[12] += 1.0;
        if y.abs() < 1e-9 {
            t[13] += 1.0;
        }
    }
}

/// one day · one expiry · one side.
/// chain: f32 (S, 2, n, 6) C-contiguous (open, high, low, close, volume, oi); strikes: f64 (S); spot / fut: f64 (n) closes (NaN allowed);
/// cp 0 = CE, 1 = PE; bands: nb premiums, evenly spaced (their centres, `half` = half the spacing, either side); off_max: places −off_max … +off_max (+ = out of the money);
/// acc_a always, acc_b too when `both` (the latest months): f64 ((nb + 2·off_max + 1) · F).
#[no_mangle]
pub unsafe extern "C" fn lc_prem_scan(
    chain: *const f32, strikes: *const f64, s: usize, n: usize, spot: *const f64, fut: *const f64, cp: usize, step: f64, lot: f64,
    bands: *const f64, nb: usize, half: f64, off_max: i64, stuck: f64, acc_a: *mut f64, acc_b: *mut f64, both: i32,
) -> i32 {
    if chain.is_null() || strikes.is_null() || spot.is_null() || acc_a.is_null() || n < 3 || !(step > 0.0) || !(lot > 0.0) {
        return -1;
    }
    let groups = nb + (2 * off_max + 1) as usize;
    let a = std::slice::from_raw_parts_mut(acc_a, groups * F);
    let mut b = if both != 0 && !acc_b.is_null() { Some(std::slice::from_raw_parts_mut(acc_b, groups * F)) } else { None };
    let sp = std::slice::from_raw_parts(spot, n);
    let fu = if fut.is_null() { None } else { Some(std::slice::from_raw_parts(fut, n)) };
    let ks = std::slice::from_raw_parts(strikes, s);
    let bd = std::slice::from_raw_parts(bands, nb);
    let sgn = if cp == 0 { 1.0 } else { -1.0 };
    for (si, &k) in ks.iter().enumerate() {
        let base = chain.add(((si * 2 + cp) * n) * 6);
        let px = |m: usize, f: usize| -> f32 { *base.add(m * 6 + f) };
        let mut last = f64::NAN; // the option's price so far today (a minute without a trade keeps it)
        let mut xprev = f64::NAN;
        for m in 0..n {
            let c = px(m, 3) as f64;
            let prev = last;
            if c.is_finite() && c > 0.0 {
                last = c;
            }
            if m == 0 || !prev.is_finite() || !last.is_finite() {
                continue;
            }
            let s0 = sp[m - 1];
            let s1 = sp[m];
            if !(s0.is_finite() && s1.is_finite()) {
                xprev = f64::NAN;
                continue;
            }
            let x = sgn * (s1 - s0);
            let y = last - prev;
            let vol = { let v = px(m, 4) as f64; if v.is_finite() && v > 0.0 { v } else { 0.0 } };
            let oi = px(m, 5) as f64;
            let lots = vol / lot;
            let big = x.abs() >= stuck * s0.abs();
            let (fx, fok) = match fu {
                Some(f) if f[m].is_finite() && f[m - 1].is_finite() => (sgn * (f[m] - f[m - 1]), true),
                _ => (0.0, false),
            };
            let atm = (s0 / step).round() * step;
            let off = (sgn * (k - atm) / step).round() as i64;
            let mut gs = [usize::MAX; 2];
            if nb > 0 {
                // the bands are evenly spaced (the finder's from / to / step): the band straight from the price, its neighbours checked for
                // a price on an edge — the same answer as trying each band in turn, at any number of bands
                let j0 = ((prev - (bd[0] - half)) / (2.0 * half)).floor();
                if j0.is_finite() && j0 > -2.0 && j0 < nb as f64 + 1.0 {
                    let j0 = j0 as i64;
                    for j in [j0 - 1, j0, j0 + 1] {
                        if j >= 0 && (j as usize) < nb {
                            let c0 = bd[j as usize];
                            if prev >= c0 - half && prev < c0 + half {
                                gs[0] = j as usize;
                                break;
                            }
                        }
                    }
                }
            }
            if off.abs() <= off_max {
                gs[1] = nb + (off + off_max) as usize;
            }
            let hb = ((4.0 * (1.0 + lots).log2()).floor() as usize).min(HB - 1);
            for g in gs.iter().copied().filter(|&g| g != usize::MAX) {
                let add = |t: &mut [f64]| {
                    let r = &mut t[g * F..(g + 1) * F];
                    r[0] += 1.0;
                    if vol > 0.0 {
                        r[1] += 1.0;
                    }
                    r[2] += lots;
                    if oi.is_finite() && oi > 0.0 {
                        r[3] += oi / lot;
                        r[4] += 1.0;
                    }
                    r[5 + hb] += 1.0;
                    track_add(&mut r[5 + HB..5 + HB + TRK], x, y, xprev, big);
                    if fok {
                        track_add(&mut r[5 + HB + TRK..5 + HB + 2 * TRK], fx, y, f64::NAN, false);
                    }
                    r[5 + HB + 2 * TRK] += prev;
                    r[5 + HB + 2 * TRK + 1] += off as f64;
                };
                add(a);
                if let Some(bb) = b.as_deref_mut() {
                    add(bb);
                }
            }
            xprev = x;
        }
    }
    0
}

/// one trade leg's held minutes [m0, m1] of its contract (close column with its stride, in f32 elements) → out: f64 (2 · TRK) the tracking
/// sums against the index (first TRK, with big / stuck moves) and against the futures (next TRK). cp_sign +1 CE / −1 PE.
#[no_mangle]
pub unsafe extern "C" fn lc_prem_leg(
    close: *const f32, stride: usize, n: usize, spot: *const f64, fut: *const f64, m0: usize, m1: usize, cp_sign: f64, stuck: f64,
    out: *mut f64,
) -> i32 {
    if close.is_null() || spot.is_null() || out.is_null() || m1 >= n || m0 + 2 > m1 + 1 {
        return -1;
    }
    let o = std::slice::from_raw_parts_mut(out, 2 * TRK);
    let sp = std::slice::from_raw_parts(spot, n);
    let fu = if fut.is_null() { None } else { Some(std::slice::from_raw_parts(fut, n)) };
    let mut last = f64::NAN;
    let mut xprev = f64::NAN;
    for m in m0..=m1 {
        let c = *close.add(m * stride) as f64;
        let prev = last;
        if c.is_finite() && c > 0.0 {
            last = c;
        }
        if m == m0 || !prev.is_finite() || !last.is_finite() {
            continue;
        }
        let (s0, s1) = (sp[m - 1], sp[m]);
        if !(s0.is_finite() && s1.is_finite()) {
            xprev = f64::NAN;
            continue;
        }
        let x = cp_sign * (s1 - s0);
        let y = last - prev;
        track_add(&mut o[..TRK], x, y, xprev, x.abs() >= stuck * s0.abs());
        if let Some(f) = fu {
            if f[m].is_finite() && f[m - 1].is_finite() {
                track_add(&mut o[TRK..], cp_sign * (f[m] - f[m - 1]), y, f64::NAN, false);
            }
        }
        xprev = x;
    }
    0
}
