//! Python's float semantics, where they differ from Rust's.

/// max(a, b) in Python: b only when b > a (a on ties and whenever a comparison with NaN is false)
#[inline]
pub fn py_max(a: f64, b: f64) -> f64 {
    if b > a {
        b
    } else {
        a
    }
}

/// min(a, b) in Python: b only when b < a
#[inline]
pub fn py_min(a: f64, b: f64) -> f64 {
    if b < a {
        b
    } else {
        a
    }
}

/// a // b for floats, as CPython's float_floor_div (_float_div_mod)
pub fn py_floordiv(vx: f64, wx: f64) -> f64 {
    if wx == 0.0 {
        return f64::NAN; // Python raises; the engine never divides by zero here (x, y > 0 are checked)
    }
    let mut m = vx % wx; // fmod
    let mut div = (vx - m) / wx;
    if m != 0.0 {
        if (wx < 0.0) != (m < 0.0) {
            m += wx;
            div -= 1.0;
        }
    }
    let _ = m;
    if div != 0.0 {
        let mut fd = div.floor();
        if div - fd > 0.5 {
            fd += 1.0;
        }
        fd
    } else {
        0.0f64.copysign(vx / wx)
    }
}

const POW10: [f64; 9] = [1.0, 10.0, 100.0, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8];

/// round(x, nd) in Python: x rounded to nd decimals on its exact binary value, ties to even, then the nearest double
pub fn py_round(x: f64, nd: i32) -> f64 {
    if !x.is_finite() || x == 0.0 {
        return x;
    }
    let p = POW10[nd as usize];
    let a = x.abs();
    let s = a * p;
    if s < 1.0e12 {
        // |s − exact a·10^nd| ≤ half an ulp of s ≤ 2^-13 here: away from a half the nearest integer is certain
        let fl = s.floor();
        let fr = s - fl;
        if (fr - 0.5).abs() > 1e-3 {
            let n = if fr > 0.5 { fl + 1.0 } else { fl };
            return (n / p).copysign(x);
        }
    }
    slow_round(a, nd as usize).copysign(x)
}

/// the exact way: a's full decimal expansion, rounded half-even at nd digits as text, read back (correctly rounded)
fn slow_round(a: f64, nd: usize) -> f64 {
    let txt = format!("{:.80}", a);
    let (ip, fp) = match txt.split_once('.') {
        Some(v) => v,
        None => return a,
    };
    let mut digits: Vec<u8> = ip.bytes().chain(fp.bytes().take(nd)).map(|c| c - b'0').collect();
    let rest: Vec<u8> = fp.bytes().skip(nd).map(|c| c - b'0').collect();
    let up = match rest.first() {
        None => false,
        Some(&f) if f > 5 => true,
        Some(&f) if f < 5 => false,
        Some(_) => {
            if rest[1..].iter().any(|&c| c != 0) {
                true
            } else {
                digits.last().map(|&d| d % 2 == 1).unwrap_or(false)
            }
        }
    };
    if up {
        let mut i = digits.len();
        loop {
            if i == 0 {
                digits.insert(0, 1);
                break;
            }
            i -= 1;
            if digits[i] == 9 {
                digits[i] = 0;
            } else {
                digits[i] += 1;
                break;
            }
        }
    }
    let k = digits.len() - nd;
    let mut s = String::with_capacity(digits.len() + 2);
    for d in &digits[..k] {
        s.push((b'0' + d) as char);
    }
    if nd > 0 {
        s.push('.');
        for d in &digits[k..] {
            s.push((b'0' + d) as char);
        }
    }
    s.parse::<f64>().unwrap_or(a)
}

/// the engine's on_tick: a stop loss / take profit level on the 5-paise tick, towards the entry (sim.on_tick)
pub fn on_tick(level: f64, d: i32) -> f64 {
    on_tick_t(level, d, 0.05)
}

/// on_tick on the contract's own price step (round 58: an MCX contract's tickSize — GOLD options 0.5, CRUDEOIL options 0.1 …); 0 = 0.05
pub fn on_tick_t(level: f64, d: i32, tick: f64) -> f64 {
    let t = if tick > 0.0 { tick } else { 0.05 };
    // (sim.decimals: at least 2; Delta's XRP moves by 0.0001, DOGE by 0.000001)
    let nd = ((-t.log10() - 1e-9).ceil() as i32).max(2);
    let q = py_round(level, nd + 2) / t;
    let k = if d == 1 { (q - 1e-6).ceil() } else { (q + 1e-6).floor() };
    py_round(k * t, nd)
}
