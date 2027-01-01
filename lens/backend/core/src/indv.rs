//! Whole indicators in Rust, many variants at once on the engine's threads (2026-12-26; owner: "move the indicator to Rust"): what
//! engine/indicators.py works out from an interval's candles — the same steps in the same order, so the same numbers bit for bit
//! (scratchpad indv_cmp.py: every type, every output). The Python formulas stay the reference; the sweep's CHECK compares samples as before.
//!
//! A source = the candles of one script, price line, interval and chart (open, high, low, close, volume; NaN where there was no trade).
//! `_valid` of indicators.py = `Set`: the candles where every field the type reads is there, worked out side by side, then put back.
//! What several variants share (an average, a true range, a window's highest) is a `part`, worked out once and kept with the source.

use crate::ind::{lc_chandelier, lc_ema, lc_fisher, lc_halftrend, lc_psar, lc_supertrend};
use crate::npx::{lc_sma, lc_window};
use crate::stats::np_sum;
use std::collections::HashMap;
use std::slice;
use std::sync::atomic::{AtomicI32, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

type V = Arc<Vec<f64>>;
const NAN: f64 = f64::NAN;

/// the candles where all of a type's fields are there
struct Set {
    at: Option<Vec<u32>>, // None: every candle
    f: [Vec<f64>; 5],     // open high low close volume (only the fields the set reads)
}

type Key = (u8, u8, i64, i64, i64);

pub struct Src {
    len: usize,
    f: [Option<Vec<f64>>; 5],
    sets: [OnceLock<Set>; 5],
    parts: Mutex<HashMap<Key, Arc<OnceLock<V>>>>,
    bytes: AtomicUsize,
    cap: usize,
}

const C: u8 = 0;
const HLC: u8 = 1;
const HL: u8 = 2;
const HLCV: u8 = 3;
const OHLC: u8 = 4;
const READS: [&[usize]; 5] = [&[3], &[1, 2, 3], &[1, 2], &[1, 2, 3, 4], &[0, 1, 2, 3]];

fn sma(x: &[f64], n: i64) -> Vec<f64> {
    let mut o = vec![NAN; x.len()];
    if n >= 1 {
        unsafe { lc_sma(x.as_ptr(), x.len(), n as usize, o.as_mut_ptr()) };
    }
    o
}

/// _ema(x, n, alpha): the first value = numpy's mean of the first n
fn ema_a(x: &[f64], n: i64, a: f64) -> Vec<f64> {
    let mut o = vec![NAN; x.len()];
    if n >= 1 && x.len() >= n as usize {
        let seed = np_sum(&x[..n as usize]) / n as f64;
        unsafe { lc_ema(x.as_ptr(), x.len(), n, a, seed, o.as_mut_ptr()) };
    }
    o
}

fn ema(x: &[f64], n: i64) -> Vec<f64> {
    ema_a(x, n, 2.0 / (n + 1) as f64)
}

fn rma(x: &[f64], n: i64) -> Vec<f64> {
    ema_a(x, n, 1.0 / n.max(1) as f64)
}

/// the highest (max) / lowest of the last n values; no NaN in x. Among equal values the later one, as lc_window
fn extreme(x: &[f64], n: i64, max: bool) -> Vec<f64> {
    let mut o = vec![NAN; x.len()];
    if n < 1 || x.len() < n as usize {
        return o;
    }
    let n = n as usize;
    let mut q: Vec<u32> = vec![0; x.len()]; // the candidates' places, best first: q[a..b]
    let (mut a, mut b) = (0usize, 0usize);
    for i in 0..x.len() {
        let v = x[i];
        while b > a {
            let u = x[q[b - 1] as usize];
            if if max { v >= u } else { v <= u } {
                b -= 1;
            } else {
                break;
            }
        }
        q[b] = i as u32;
        b += 1;
        if q[a] as usize + n <= i {
            a += 1;
        }
        if i + 1 >= n {
            o[i] = x[q[a] as usize];
        }
    }
    o
}

fn window(x: &[f64], n: i64, kind: i32) -> Vec<f64> {
    let mut o = vec![NAN; x.len()];
    if n >= 1 {
        unsafe { lc_window(x.as_ptr(), x.len(), n as usize, kind, o.as_mut_ptr()) };
    }
    o
}

fn shift(x: &[f64], k: i64) -> Vec<f64> {
    if k <= 0 {
        return x.to_vec();
    }
    let k = (k as usize).min(x.len());
    let mut o = vec![NAN; x.len()];
    o[k..].copy_from_slice(&x[..x.len() - k]);
    o
}

/// _valid with one input: f over the values that are there, put back
fn valid(x: &[f64], f: impl Fn(&[f64]) -> Vec<f64>) -> Vec<f64> {
    let lead = x.iter().take_while(|v| v.is_nan()).count();
    let mut o = vec![NAN; x.len()];
    if !x[lead..].iter().any(|v| v.is_nan()) {
        o[lead..].copy_from_slice(&f(&x[lead..])); // (nearly always: missing only at the start)
        return o;
    }
    let at: Vec<usize> = (lead..x.len()).filter(|&i| !x[i].is_nan()).collect();
    let y: Vec<f64> = at.iter().map(|&i| x[i]).collect();
    for (&i, v) in at.iter().zip(f(&y)) {
        o[i] = v;
    }
    o
}

fn zip2(a: &[f64], b: &[f64], f: impl Fn(f64, f64) -> f64) -> Vec<f64> {
    a.iter().zip(b).map(|(&x, &y)| f(x, y)).collect()
}

fn zip3(a: &[f64], b: &[f64], c: &[f64], f: impl Fn(f64, f64, f64) -> f64) -> Vec<f64> {
    a.iter().zip(b).zip(c).map(|((&x, &y), &z)| f(x, y, z)).collect()
}

impl Src {
    fn set(&self, s: u8) -> Result<&Set, i32> {
        if READS[s as usize].iter().any(|&k| self.f[k].is_none()) {
            return Err(-4); // a field this source does not have (volume): Python works it out
        }
        Ok(self.sets[s as usize].get_or_init(|| {
            let g = |k: usize| self.f[k].as_ref().unwrap();
            let rd = READS[s as usize];
            let gone = |i: usize| rd.iter().any(|&k| g(k)[i].is_nan());
            let mut f: [Vec<f64>; 5] = Default::default();
            if !(0..self.len).any(gone) {
                rd.iter().for_each(|&k| f[k] = g(k).clone());
                return Set { at: None, f };
            }
            let at: Vec<u32> = (0..self.len).filter(|&i| !gone(i)).map(|i| i as u32).collect();
            rd.iter().for_each(|&k| f[k] = at.iter().map(|&i| g(k)[i as usize]).collect());
            Set { at: Some(at), f }
        }))
    }

    /// a part kept for the next variants (above `cap` bytes: worked out each time)
    fn part(&self, k: Key, make: impl FnOnce() -> Vec<f64>) -> V {
        let cell = {
            let mut m = self.parts.lock().unwrap_or_else(|e| e.into_inner());
            match m.get(&k) {
                Some(c) => c.clone(),
                None => {
                    let c = Arc::new(OnceLock::new());
                    if self.bytes.load(Ordering::Relaxed) + 8 * self.len <= self.cap {
                        self.bytes.fetch_add(8 * self.len, Ordering::Relaxed);
                        m.insert(k, c.clone());
                    }
                    c
                }
            }
        };
        cell.get_or_init(|| Arc::new(make())).clone()
    }

    fn tr(&self, s: u8, f: &Set) -> V {
        self.part((1, s, 0, 0, 0), || {
            let (h, l, c) = (&f.f[1], &f.f[2], &f.f[3]);
            (0..h.len())
                .map(|i| {
                    let a = h[i] - l[i];
                    if i == 0 {
                        return a;
                    }
                    let (p, q) = ((h[i] - c[i - 1]).abs(), (l[i] - c[i - 1]).abs());
                    let m = if p > a { p } else { a };
                    if q > m { q } else { m }
                })
                .collect()
        })
    }

    fn atr(&self, s: u8, f: &Set, n: i64) -> V {
        self.part((2, s, n, 0, 0), || rma(&self.tr(s, f), n))
    }

    fn ema(&self, s: u8, f: &Set, n: i64) -> V {
        self.part((3, s, n, 0, 0), || ema(&f.f[3], n))
    }

    /// the highest / lowest of a field over n candles
    fn ext(&self, s: u8, f: &Set, k: usize, n: i64, max: bool) -> V {
        self.part((4, s, k as i64, n, max as i64), || extreme(&f.f[k], n, max))
    }

    fn rsi(&self, f: &Set, n: i64) -> V {
        self.part((5, C, n, 0, 0), || {
            let c = &f.f[3];
            if c.is_empty() {
                return vec![NAN]; // (numpy: the NaN in front of nothing — put back over no candle)
            }
            let mv = |up: bool| -> Vec<f64> {
                c.windows(2)
                    .map(|w| {
                        let d = w[1] - w[0];
                        if up { if d > 0.0 { d } else { 0.0 } } else if d < 0.0 { -d } else { 0.0 }
                    })
                    .collect()
            };
            let (u, d) = (self.part((6, C, 0, 0, 0), || mv(true)), self.part((6, C, 1, 0, 0), || mv(false)));
            let (au, ad) = (rma(&u, n), rma(&d, n));
            let mut o = Vec::with_capacity(c.len());
            o.push(NAN);
            o.extend(au.iter().zip(&ad).map(|(&a, &b)| if b == 0.0 { 100.0 } else { 100.0 - 100.0 / (1.0 + a / b) }));
            o
        })
    }

    /// _stoch(x, h, l, n)
    fn stoch(x: &[f64], hh: &[f64], ll: &[f64]) -> Vec<f64> {
        zip3(x, hh, ll, |x, h, l| if h > l { 100.0 * (x - l) / (h - l) } else { NAN })
    }

    /// variant p of a type: its outputs in indicators.CATALOGUE's order, over the set's candles
    fn run(&self, kind: i32, p: &[f64]) -> Result<(u8, Vec<V>), i32> {
        let n = |k: usize| p[k] as i64;
        let a = |v: Vec<f64>| Arc::new(v);
        let s = match kind {
            1 | 2 | 3 | 4 | 8 | 11 | 14 | 15 | 18 => C,
            5 | 6 | 7 | 9 | 10 | 12 | 13 | 17 | 21 | 22 | 23 => HLC,
            16 | 19 | 20 | 25 => HL,
            24 => HLCV,
            26 => OHLC,
            _ => return Err(-3),
        };
        let f = self.set(s)?;
        let (h, l, c) = (&f.f[1], &f.f[2], &f.f[3]);
        let out = match kind {
            1 => vec![self.part((7, C, n(0), 0, 0), || sma(c, n(0)))],
            2 => vec![self.ema(C, f, n(0))],
            3 => vec![self.rsi(f, n(0))],
            4 => {
                let line = self.part((8, C, n(0), n(1), 0), || zip2(&self.ema(C, f, n(0)), &self.ema(C, f, n(1)), |x, y| x - y));
                let sig = valid(&line, |x| ema(x, n(2)));
                let hist = zip2(&line, &sig, |x, y| x - y);
                vec![line, a(sig), a(hist)]
            }
            5 => vec![match n(1) {
                0 => self.atr(HLC, f, n(0)),
                1 => a(sma(&self.tr(HLC, f), n(0))),
                2 => a(ema(&self.tr(HLC, f), n(0))),
                _ => return Err(-3),
            }],
            6 => {
                let (atr, m) = (self.atr(HLC, f, n(0)), p[1]);
                let mid = self.part((9, HLC, 0, 0, 0), || zip2(h, l, |x, y| (x + y) / 2.0));
                let (ub, lb) = (zip2(&mid, &atr, |x, y| x + m * y), zip2(&mid, &atr, |x, y| x - m * y));
                let (mut st, mut d) = (vec![NAN; c.len()], vec![NAN; c.len()]);
                unsafe { lc_supertrend(c.as_ptr(), ub.as_ptr(), lb.as_ptr(), atr.as_ptr(), c.len(), st.as_mut_ptr(), d.as_mut_ptr()) };
                vec![a(st), a(d)]
            }
            7 => {
                let k = n(0);
                if c.is_empty() {
                    return Err(-4);
                }
                // +DM / −DM (the first candle has none), smoothed; ÷ the smoothed true range
                let di = |up: bool| -> V {
                    self.part((10, HLC, k, up as i64, 0), || {
                        let dm = self.part((11, HLC, up as i64, 0, 0), || {
                            (1..c.len())
                                .map(|i| {
                                    let (u, d) = (h[i] - h[i - 1], -(l[i] - l[i - 1]));
                                    let (x, y) = if up { (u, d) } else { (d, u) };
                                    if x > y && x > 0.0 { x } else { 0.0 }
                                })
                                .collect()
                        });
                        let (r, tr) = (rma(&dm, k), self.atr(HLC, f, k));
                        let mut o = Vec::with_capacity(c.len());
                        o.push(100.0 * NAN / tr[0]);
                        o.extend(r.iter().zip(&tr[1..]).map(|(&x, &t)| 100.0 * x / t));
                        o
                    })
                };
                let (plus, minus) = (di(true), di(false));
                let dx = self.part((12, HLC, k, 0, 0), || {
                    zip2(&plus, &minus, |x, y| {
                        let s = x + y;
                        (x - y).abs() / if s == 0.0 { 1.0 } else { s }
                    })
                });
                let adx: Vec<f64> = valid(&dx, |x| rma(x, n(1))).iter().map(|&x| 100.0 * x).collect();
                vec![a(adx), plus, minus]
            }
            8 => {
                let (k, m) = (n(0), p[1]);
                let mid = self.part((7, C, k, 0, 0), || sma(c, k));
                let sd = self.part((13, C, k, 0, 0), || window(c, k, 3));
                vec![a(zip2(&mid, &sd, |x, y| x + m * y)), mid.clone(), a(zip2(&mid, &sd, |x, y| x - m * y))]
            }
            9 => {
                let (mid, m, rng) = (self.ema(HLC, f, n(0)), p[1], self.atr(HLC, f, n(2)));
                vec![a(zip2(&mid, &rng, |x, y| x + m * y)), mid.clone(), a(zip2(&mid, &rng, |x, y| x - m * y))]
            }
            10 => {
                let k = self.part((14, HLC, n(0), n(1), 0), || {
                    let raw = self.part((15, HLC, n(0), 0, 0), || Src::stoch(c, &self.ext(HLC, f, 1, n(0), true), &self.ext(HLC, f, 2, n(0), false)));
                    valid(&raw, |x| sma(x, n(1)))
                });
                let d = valid(&k, |x| sma(x, n(2)));
                vec![k, a(d)]
            }
            11 => {
                let k = self.part((16, C, n(0), n(1), n(2)), || {
                    let raw = self.part((17, C, n(0), n(1), 0), || {
                        valid(&self.rsi(f, n(0)), |r| Src::stoch(r, &extreme(r, n(1), true), &extreme(r, n(1), false)))
                    });
                    valid(&raw, |x| sma(x, n(2)))
                });
                let d = valid(&k, |x| sma(x, n(3)));
                vec![k, a(d)]
            }
            12 => {
                let tp = self.part((18, HLC, 0, 0, 0), || zip3(h, l, c, |x, y, z| (x + y + z) / 3.0));
                let (m, md) = (window(&tp, n(0), 4), window(&tp, n(0), 5));
                vec![a(zip3(&tp, &m, &md, |t, m, d| (t - m) / (0.015 * d)))]
            }
            13 => {
                let (hh, ll) = (self.ext(HLC, f, 1, n(0), true), self.ext(HLC, f, 2, n(0), false));
                vec![a(zip3(c, &hh, &ll, |x, h, l| if h > l { -100.0 * (h - x) / (h - l) } else { NAN }))]
            }
            14 => vec![a(zip2(c, &shift(c, n(0)), |x, y| 100.0 * (x - y) / y))],
            15 => vec![a(zip2(c, &shift(c, n(0)), |x, y| x - y))],
            16 => {
                let g = |k: usize, max: bool| shift(&self.ext(HL, f, k, n(0), max), n(1));
                let (hi, lo) = (g(1, true), g(2, false));
                let mid = zip2(&hi, &lo, |x, y| (x + y) / 2.0);
                vec![a(hi), a(mid), a(lo)]
            }
            17 => {
                let (k, how) = (n(0), n(1));
                let sm = |x: &[f64]| match how {
                    0 => rma(x, k),
                    1 => sma(x, k),
                    _ => ema(x, k),
                };
                if !(0..=2).contains(&how) {
                    return Err(-3);
                }
                let mid = self.part((19, HLC, k, how, 0), || {
                    sm(&self.part((18, HLC, 0, 0, 0), || zip3(h, l, c, |x, y, z| (x + y + z) / 3.0)))
                });
                let rng = self.part((20, HLC, k, how, 0), || sm(&self.tr(HLC, f)));
                let (k1, k2) = (std::f64::consts::PI * p[2], std::f64::consts::PI * p[3]);
                let b = |m: f64, up: bool| a(zip2(&mid, &rng, |x, y| if up { x + m * y } else { x - m * y }));
                vec![mid.clone(), b(k1, true), b(k1, false), b(k2, true), b(k2, false)]
            }
            18 => {
                let dev = self.part((21, C, n(0), 0, 0), || zip2(c, &self.part((7, C, n(0), 0, 0), || sma(c, n(0))), |x, y| x - y));
                let side = |sg: f64| -> Vec<f64> {
                    let y: Vec<f64> = dev.iter().map(|&x| if x.is_nan() { NAN } else if sg * x > 0.0 { sg * x } else { 0.0 }).collect();
                    window(&y, n(1), 2)
                };
                let (u, d) = (side(1.0), side(-1.0));
                vec![a(zip2(&u, &d, |p, q| {
                    let t = p + q;
                    if t.is_nan() { NAN } else if t > 0.0 { 100.0 * p / t } else { 50.0 }
                }))]
            }
            19 => {
                let w = n(0); // Quantman's Aroon: the last n candles, scaled by n − 1
                let sc = (w - 1) as f64;
                if w - 1 < 1 {
                    let z = a(vec![NAN; h.len()]);
                    return Ok((s, vec![z.clone(), z.clone(), z]));
                }
                let g = |x: &[f64], k: i32| -> Vec<f64> { window(x, w, k).iter().map(|&v| 100.0 * (sc - v) / sc).collect() };
                let (u, d) = (g(h, 6), g(l, 7));
                let o = zip2(&u, &d, |x, y| x - y);
                vec![a(u), a(d), a(o)]
            }
            20 => {
                let dc = |k: i64| zip2(&self.ext(HL, f, 1, k, true), &self.ext(HL, f, 2, k, false), |x, y| (x + y) / 2.0);
                let (cv, bs, lb) = (dc(n(0)), dc(n(1)), dc(n(2)));
                let la = zip2(&cv, &bs, |x, y| (x + y) / 2.0);
                let k = (n(3) - 1).max(0);
                vec![a(cv), a(bs), a(shift(&la, k)), a(shift(&lb, k)), a(la), a(lb)]
            }
            21 => {
                let m = p[1];
                let atr: Vec<f64> = self.atr(HLC, f, n(0)).iter().map(|&x| m * x).collect();
                let cl = p[2] != 0.0; // use_close
                let (hh, ll) = (self.ext(HLC, f, if cl { 3 } else { 1 }, n(0), true), self.ext(HLC, f, if cl { 3 } else { 2 }, n(0), false));
                let (mut x, mut y, mut d) = (vec![NAN; c.len()], vec![NAN; c.len()], vec![NAN; c.len()]);
                unsafe { lc_chandelier(c.as_ptr(), hh.as_ptr(), ll.as_ptr(), atr.as_ptr(), c.len(), x.as_mut_ptr(), y.as_mut_ptr(), d.as_mut_ptr()) };
                vec![a(x), a(y), a(d)]
            }
            22 => {
                let (k, m) = (n(0), p[1]);
                let dev: Vec<f64> = self.atr(HLC, f, 100).iter().map(|&x| m * (x / 2.0)).collect();
                let (hp, lp) = (self.ext(HLC, f, 1, k, true), self.ext(HLC, f, 2, k, false));
                let (hm, lm) = (sma(h, k), sma(l, k));
                let mut o = [vec![NAN; c.len()], vec![NAN; c.len()], vec![NAN; c.len()], vec![NAN; c.len()]];
                let [x, y, z, w] = &mut o;
                unsafe {
                    lc_halftrend(h.as_ptr(), l.as_ptr(), c.as_ptr(), hp.as_ptr(), lp.as_ptr(), hm.as_ptr(), lm.as_ptr(), dev.as_ptr(), c.len(),
                                 x.as_mut_ptr(), y.as_mut_ptr(), z.as_mut_ptr(), w.as_mut_ptr())
                };
                o.into_iter().map(a).collect()
            }
            23 => {
                let (mut x, mut d) = (vec![NAN; c.len()], vec![NAN; c.len()]);
                unsafe { lc_psar(h.as_ptr(), l.as_ptr(), c.as_ptr(), c.len(), p[0], p[1], p[2], x.as_mut_ptr(), d.as_mut_ptr()) };
                vec![a(x), a(d)]
            }
            24 => {
                let v = &f.f[4];
                let tp = zip3(h, l, c, |x, y, z| (x + y + z) / 3.0);
                let side = |up: bool| -> Vec<f64> {
                    let y: Vec<f64> = (0..tp.len())
                        .map(|i| {
                            let ch = if i == 0 { NAN } else { tp[i] - tp[i - 1] };
                            if if up { ch > 0.0 } else { ch < 0.0 } { tp[i] * v[i] } else { 0.0 }
                        })
                        .collect();
                    window(&y, n(0), 2)
                };
                // (no volume in the window = no value, 2026-12-31)
                let vol = window(v, n(0), 2);
                vec![a(zip3(&side(true), &side(false), &vol, |u, d, t| {
                    if t > 0.0 {
                        if d > 0.0 { 100.0 - 100.0 / (1.0 + u / d) } else { 100.0 }
                    } else {
                        NAN
                    }
                }))]
            }
            25 => {
                let m = self.part((22, HL, 0, 0, 0), || zip2(h, l, |x, y| (x + y) / 2.0));
                let (hi, lo) = (extreme(&m, n(0), true), extreme(&m, n(0), false));
                let mut x = vec![NAN; m.len()];
                unsafe { lc_fisher(m.as_ptr(), hi.as_ptr(), lo.as_ptr(), m.len(), x.as_mut_ptr()) };
                let t = shift(&x, 1);
                vec![a(x), a(t)]
            }
            _ => {
                let (hh, ll) = (self.ext(OHLC, f, 1, n(0), true), self.ext(OHLC, f, 2, n(0), false));
                // the n candles before this one (2027-01-01: Quantman leaves the candle that just closed out)
                let (hh, ll) = (shift(&hh, 1), shift(&ll, 1));
                let cl = zip2(&hh, &shift(c, 1), |x, y| if x.is_nan() { NAN } else { y });
                vec![a(shift(&f.f[0], n(0))), a(hh), a(ll), a(cl)]
            }
        };
        Ok((s, out))
    }

    /// output o of a variant, k candles back, over every candle
    fn put(&self, s: u8, v: &[f64], k: usize, out: &mut [f64]) {
        let k = k.min(self.len);
        out[..k].fill(NAN);
        match &self.sets[s as usize].get().unwrap().at {
            None => out[k..].copy_from_slice(&v[..self.len - k]),
            Some(at) => {
                out[k..].fill(NAN);
                for (&i, &x) in at.iter().zip(v) {
                    if i as usize + k < self.len {
                        out[i as usize + k] = x;
                    }
                }
            }
        }
    }
}

/// a source: fields = 5 pointers (open high low close volume; null = not there), len candles each; cap = bytes of parts kept
#[no_mangle]
pub unsafe extern "C" fn lc_iv_new(fields: *const *const f64, len: usize, cap: usize) -> *mut Src {
    let g = |k: usize| {
        let p = *fields.add(k);
        if p.is_null() { None } else { Some(slice::from_raw_parts(p, len).to_vec()) }
    };
    Box::into_raw(Box::new(Src { len, f: [g(0), g(1), g(2), g(3), g(4)], sets: Default::default(), parts: Mutex::new(HashMap::new()),
                                 bytes: AtomicUsize::new(0), cap }))
}

#[no_mangle]
pub unsafe extern "C" fn lc_iv_free(h: *mut Src) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// nv variants of a type: params nv × np; outs = no × (the output's place in the catalogue, candles back); ptrs nv × no arrays of len numbers.
/// 0 = done · −4 a field is missing · −3 not a type / an output it has · −9 a panic
#[no_mangle]
pub unsafe extern "C" fn lc_iv_run(h: *const Src, kind: i32, params: *const f64, nv: usize, np: usize, outs: *const i64, no: usize,
                                   ptrs: *const u64, threads: usize) -> i32 {
    let s = &*h;
    let ps = slice::from_raw_parts(params, nv * np);
    let os = slice::from_raw_parts(outs, no * 2);
    let at = slice::from_raw_parts(ptrs, nv * no);
    let (next, st) = (AtomicUsize::new(0), AtomicI32::new(0));
    let work = || {
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| loop {
            let v = next.fetch_add(1, Ordering::Relaxed);
            if v >= nv || st.load(Ordering::Relaxed) != 0 {
                return;
            }
            match s.run(kind, &ps[v * np..(v + 1) * np]) {
                Ok((set, vals)) => {
                    for (o, w) in os.chunks_exact(2).enumerate() {
                        let Some(x) = vals.get(w[0] as usize) else {
                            st.store(-3, Ordering::Relaxed);
                            return;
                        };
                        s.put(set, x, w[1].max(0) as usize, slice::from_raw_parts_mut(at[v * no + o] as *mut f64, s.len));
                    }
                }
                Err(e) => {
                    st.store(e, Ordering::Relaxed);
                    return;
                }
            }
        }));
        if r.is_err() {
            st.store(-9, Ordering::Relaxed);
        }
    };
    let n = threads.max(1).min(nv.max(1));
    if n == 1 {
        work();
    } else {
        std::thread::scope(|t| (0..n).for_each(|_| { t.spawn(work); }));
    }
    if s.bytes.load(Ordering::Relaxed) + 16 * s.len > s.cap {
        s.parts.lock().unwrap_or_else(|e| e.into_inner()).clear(); // full: the next call starts with its own parts
        s.bytes.store(0, Ordering::Relaxed);
    }
    st.load(Ordering::Relaxed)
}
