//! Conditions over every minute at once (round 54 phase 3) — sim.Run._term / cond / operand as numpy works them out, into bitsets
//! (bit i of word i / 64 = minute i of the run: day × 375 + minute). Exact by construction: the same float64 element-wise maths (no
//! fused multiply-add), division as np.where(y != 0, x / y, NaN), NaN compares false, "crosses" against the minute before (NaN before the
//! first), and the terms combined left to right ("A OR B AND C" = "(A OR B) AND C", as Quantman).
//!
//! An operand is a small postfix program: 1 a number · 2 a float64 array (an indicator's output; a pointer) · 3 the clock (the time of day
//! at a candle's close: minute + 1, one less read "a minute earlier") · 5 math (+ − × ÷) · 6 a Signal (a condition's bitset: 1 / 0).

const CH: usize = 2048;
const NM: usize = 375; // the NSE day (lc_term, the tests); the sweep passes its market's (round 58)

#[derive(Clone, Copy)]
pub enum Node {
    Num(f64),
    Arr(*const f64),
    Clock,
    Math(u8),
    Sig(*const u64),
}

pub struct Term {
    pub op: u8, // 0 above · 1 below · 2 at or above · 3 at or below · 4 equal · 5 is true · 6 is false · 7 crosses above · 8 crosses below
    pub left: Vec<Node>,
    pub right: Vec<Node>,
}

#[inline]
fn bit(w: &[u64], i: usize) -> bool {
    (w[i >> 6] >> (i & 63)) & 1 != 0
}

/// the operand's values at minutes s − 1 … e − 1 into out[0 .. e − s + 1] (out[0] = NaN when s = 0: "the minute before the first")
fn eval(prog: &[Node], s: usize, e: usize, nm: usize, noclk: bool, stack: &mut Vec<Vec<f64>>, out: &mut [f64]) {
    let lo = if s == 0 { 0 } else { s - 1 };
    let off = if s == 0 { 1 } else { 0 }; // where minute lo lands in the buffer
    let n = e - lo;
    let mut sp = 0usize;
    for nd in prog {
        match *nd {
            Node::Math(op) => {
                sp -= 1;
                let (a, b) = stack.split_at_mut(sp);
                let x = &mut a[sp - 1];
                let y = &b[0];
                for k in 0..n {
                    let (p, q) = (x[k], y[k]);
                    x[k] = match op {
                        0 => p + q,
                        1 => p - q,
                        2 => p * q,
                        _ => {
                            if q != 0.0 {
                                p / q
                            } else {
                                f64::NAN
                            }
                        }
                    };
                }
            }
            _ => {
                if stack.len() <= sp {
                    stack.push(vec![0.0; CH + 1]);
                }
                let v = &mut stack[sp];
                match *nd {
                    Node::Num(c) => v[..n].iter_mut().for_each(|x| *x = c),
                    Node::Arr(p) => {
                        for k in 0..n {
                            v[k] = unsafe { *p.add(lo + k) };
                        }
                    }
                    Node::Clock => {
                        let d = if noclk { 1.0 } else { 0.0 };
                        for k in 0..n {
                            v[k] = (((lo + k) % nm + 1) % nm) as f64 - d; // (a day's last minute: 0, sim.Run.clock)
                        }
                    }
                    Node::Sig(w) => {
                        let ws = unsafe { std::slice::from_raw_parts(w, (e + 63) / 64) };
                        for k in 0..n {
                            v[k] = if bit(ws, lo + k) { 1.0 } else { 0.0 };
                        }
                    }
                    Node::Math(_) => unreachable!(),
                }
                sp += 1;
            }
        }
    }
    let r = &stack[sp - 1];
    if off == 1 {
        out[0] = f64::NAN;
    }
    out[off..off + n].copy_from_slice(&r[..n]);
}

/// a plain operand read straight from memory: an array, or one number
#[derive(Clone, Copy)]
enum Plain {
    A(*const f64),
    N(f64),
}

fn plain(p: &[Node]) -> Option<Plain> {
    match p {
        [Node::Arr(a)] => Some(Plain::A(*a)),
        [Node::Num(x)] => Some(Plain::N(*x)),
        _ => None,
    }
}

#[inline(always)]
fn val(p: Plain, i: usize) -> f64 {
    match p {
        Plain::A(a) => unsafe { *a.add(i) },
        Plain::N(x) => x,
    }
}

/// 64 answers as bytes (0 / 1) → 64 bits: eight at a time by one multiplication
#[inline(always)]
pub(crate) fn pack(t: &[u8; 64]) -> u64 {
    let mut m = 0u64;
    for (k, q) in t.chunks_exact(8).enumerate() {
        let v = u64::from_le_bytes([q[0], q[1], q[2], q[3], q[4], q[5], q[6], q[7]]);
        m |= (v.wrapping_mul(0x0102_0408_1020_4080) >> 56) << (8 * k);
    }
    m
}

/// (2026-12-25, the manual grid) the comparisons that look at one minute only, whole words at a time: the answers as bytes — the compiler
/// works them out side by side —, then packed. The same float64 comparisons as term_plain; false = this operand / comparison is not one of them
fn term_wide(op: u8, a: Plain, b: Plain, m: usize, words: &mut [u64]) -> bool {
    macro_rules! go {
        ($f:expr, $ya:expr) => {{
            let x = match a {
                Plain::A(p) => unsafe { std::slice::from_raw_parts(p, m) },
                _ => return false,
            };
            let y = $ya;
            for (wi, w) in words.iter_mut().enumerate().take((m + 63) / 64) {
                let (s, n) = (wi * 64, 64.min(m - wi * 64));
                let mut t = [0u8; 64];
                let xs = &x[s..s + n];
                match y {
                    Ok(c) => {
                        for (o, &u) in t[..n].iter_mut().zip(xs) {
                            *o = $f(u, c) as u8;
                        }
                    }
                    Err(p) => {
                        let ys: &[f64] = unsafe { std::slice::from_raw_parts((p as *const f64).add(s), n) };
                        for ((o, &u), &v) in t[..n].iter_mut().zip(xs).zip(ys) {
                            *o = $f(u, v) as u8;
                        }
                    }
                }
                *w = pack(&t);
            }
            true
        }};
    }
    let y: Result<f64, *const f64> = match b {
        Plain::N(c) => Ok(c),
        Plain::A(p) => Err(p),
    };
    match op {
        0 => go!(|x: f64, y: f64| x > y, y),
        1 => go!(|x: f64, y: f64| x < y, y),
        2 => go!(|x: f64, y: f64| x >= y, y),
        3 => go!(|x: f64, y: f64| x <= y, y),
        5 => go!(|x: f64, _: f64| x >= 0.5, y),
        6 => go!(|x: f64, _: f64| x < 0.5, y),
        _ => false,
    }
}

/// the fast path: 64 minutes a word, the comparison chosen once (the same answers as term's general path)
fn term_plain(op: u8, a: Plain, b: Plain, m: usize, words: &mut [u64]) {
    macro_rules! run {
        ($f:expr) => {{
            for (wi, w) in words.iter_mut().enumerate() {
                let s0 = wi * 64;
                let e = (s0 + 64).min(m);
                let mut bitsw = 0u64;
                for i in s0..e {
                    let x = val(a, i);
                    let y = val(b, i);
                    let (px, py) = if i == 0 { (f64::NAN, f64::NAN) } else { (val(a, i - 1), val(b, i - 1)) };
                    if $f(x, y, px, py) {
                        bitsw |= 1u64 << (i - s0);
                    }
                }
                *w = bitsw;
            }
        }};
    }
    match op {
        0 => run!(|x: f64, y: f64, _: f64, _: f64| x > y),
        1 => run!(|x: f64, y: f64, _: f64, _: f64| x < y),
        2 => run!(|x: f64, y: f64, _: f64, _: f64| x >= y),
        3 => run!(|x: f64, y: f64, _: f64, _: f64| x <= y),
        4 => run!(|x: f64, y: f64, _: f64, _: f64| (x - y).abs() < 1e-9),
        5 => run!(|x: f64, _: f64, _: f64, _: f64| x >= 0.5),
        6 => run!(|x: f64, _: f64, _: f64, _: f64| x < 0.5),
        7 => run!(|x: f64, y: f64, px: f64, py: f64| px <= py && x > y),
        _ => run!(|x: f64, y: f64, px: f64, py: f64| px >= py && x < y),
    }
}

/// one term over minutes 0 … m − 1 into words (ceil(m / 64), the bits past m stay 0)
pub fn term(t: &Term, m: usize, noclk: bool, words: &mut [u64]) {
    term_nm(t, m, NM, noclk, words)
}

/// term() on a market whose day has nm minutes (the sweep: its market's)
pub fn term_nm(t: &Term, m: usize, nm: usize, noclk: bool, words: &mut [u64]) {
    let unary = t.op == 5 || t.op == 6;
    if let (Some(a), Some(b)) = (plain(&t.left), if unary { Some(Plain::N(0.0)) } else { plain(&t.right) }) {
        if !term_wide(t.op, a, b, m, words) {
            term_plain(t.op, a, b, m, words);
        }
        let full = m / 64;
        if m % 64 != 0 && full < words.len() {
            words[full] &= (1u64 << (m % 64)) - 1;
        }
        for w in words.iter_mut().skip((m + 63) / 64) {
            *w = 0;
        }
        return;
    }
    // (2026-12-25) "a Signal is true / is false": its bits as they are / turned round (read as 1 / 0 against 0.5 minute by minute this was 90 %
    // of a grid's time — job 3125, 68.9 lakh settings of a Signal's two levels)
    if let (true, [Node::Sig(w)]) = (unary, &t.left[..]) {
        let nw = (m + 63) / 64;
        let src = unsafe { std::slice::from_raw_parts(*w, nw) };
        let flip = if t.op == 6 { !0u64 } else { 0 };
        for (o, &x) in words.iter_mut().zip(src) {
            *o = x ^ flip;
        }
        if m % 64 != 0 {
            words[nw - 1] &= (1u64 << (m % 64)) - 1;
        }
        words.iter_mut().skip(nw).for_each(|x| *x = 0);
        return;
    }
    let mut sa: Vec<Vec<f64>> = Vec::new();
    let mut a = vec![0.0f64; CH + 1];
    let mut b = vec![0.0f64; CH + 1];
    words.iter_mut().for_each(|w| *w = 0);
    let unary = t.op == 5 || t.op == 6;
    let mut s = 0usize;
    while s < m {
        let e = (s + CH).min(m);
        eval(&t.left, s, e, nm, noclk, &mut sa, &mut a);
        if !unary {
            eval(&t.right, s, e, nm, noclk, &mut sa, &mut b);
        }
        // a[1 + k] = minute s + k, a[k] = the minute before it
        for k in 0..e - s {
            let (x, y) = (a[k + 1], b[k + 1]);
            let on = match t.op {
                0 => x > y,
                1 => x < y,
                2 => x >= y,
                3 => x <= y,
                4 => (x - y).abs() < 1e-9,
                5 => x >= 0.5,
                6 => x < 0.5,
                7 => a[k] <= b[k] && x > y,
                _ => a[k] >= b[k] && x < y,
            };
            if on {
                let i = s + k;
                words[i >> 6] |= 1u64 << (i & 63);
            }
        }
        s = e;
    }
}

/// a condition: its terms combined left to right (joins: 0 AND · 1 OR), into words
pub fn combine(terms: &[&[u64]], joins: &[u8], words: &mut [u64]) {
    words.copy_from_slice(terms[0]);
    for (j, t) in joins.iter().zip(&terms[1..]) {
        if *j == 0 {
            words.iter_mut().zip(t.iter()).for_each(|(w, x)| *w &= *x);
        } else {
            words.iter_mut().zip(t.iter()).for_each(|(w, x)| *w |= *x);
        }
    }
}

/// a program from core.py: [n, (kind, a) × n] — kind 1 a number, 2 an array (a = its index in ptrs), 3 the clock, 5 math (a = op),
/// 6 a Signal (a = a bitset's index in ptrs)
pub unsafe fn prog(v: &[f64], i: &mut usize, ptrs: &[u64]) -> Result<Vec<Node>, i32> {
    let n = *v.get(*i).ok_or(-3)? as usize;
    *i += 1;
    let mut out = Vec::with_capacity(n);
    for _ in 0..n {
        let (k, a) = (*v.get(*i).ok_or(-3)? as i32, *v.get(*i + 1).ok_or(-3)?);
        *i += 2;
        out.push(match k {
            1 => Node::Num(a),
            2 => Node::Arr(*ptrs.get(a as usize).ok_or(-3)? as *const f64),
            3 => Node::Clock,
            5 => Node::Math(a as u8),
            6 => Node::Sig(*ptrs.get(a as usize).ok_or(-3)? as *const u64),
            _ => return Err(-3),
        });
    }
    Ok(out)
}

/// one term (the tests: compared with sim.Run._term): td = [op, left program, right program]; m minutes; words out
#[no_mangle]
pub unsafe extern "C" fn lc_term(td: *const f64, ntd: usize, ptrs: *const u64, nptrs: usize, m: usize, noclk: i32, words: *mut u64) -> i32 {
    let r = std::panic::catch_unwind(|| -> Result<(), i32> {
        let v = std::slice::from_raw_parts(td, ntd);
        let ptrs = if nptrs == 0 { &[][..] } else { std::slice::from_raw_parts(ptrs, nptrs) };
        let mut i = 1usize;
        let op = *v.first().ok_or(-3)? as u8;
        let left = prog(v, &mut i, ptrs)?;
        let right = prog(v, &mut i, ptrs)?;
        let t = Term { op, left, right };
        term(&t, m, noclk != 0, std::slice::from_raw_parts_mut(words, (m + 63) / 64));
        Ok(())
    });
    match r {
        Ok(Ok(())) => 0,
        Ok(Err(e)) => e,
        Err(_) => -9,
    }
}

/// a condition from its terms' bitsets (the tests): tw = the n terms' word arrays (pointers), joins (n − 1)
#[no_mangle]
pub unsafe extern "C" fn lc_combine(tw: *const u64, n: usize, joins: *const u8, nw: usize, words: *mut u64) {
    let ts: Vec<&[u64]> = (0..n).map(|k| std::slice::from_raw_parts(*tw.add(k) as *const u64, nw)).collect();
    let js = if n > 1 { std::slice::from_raw_parts(joins, n - 1) } else { &[][..] };
    combine(&ts, js, std::slice::from_raw_parts_mut(words, nw));
}
