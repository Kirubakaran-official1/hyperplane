//! The compound STRATEGY (engine/pfcomp.py Custom / _sim_py, owner 2026-12-18: "the compounding itself as a strategy — any indicator that
//! needs only the close price … the deep research, mutation and optimization for the compound itself, on the same Rust engines"): one account
//! per (strategy, path) — its lots (whole lots of each quant, ≥ 1 while the size is above 0, never above the quant's market or 1,000), the
//! day's profit added quant by quant, the indicators on its daily candle, the rules, the safety rails (the protected floor, the cushion cap
//! on the REAL size, the money, the size cap). Line for line the Python reference: sums from 0.0 oldest first, numpy's maximum / minimum
//! (`a >= b ? a : b` / `a <= b ? a : b`), the same order of operations — the same numbers bit for bit (scratchpad pfcomp_rust_unit.py).

use std::slice;
use std::sync::atomic::{AtomicUsize, Ordering};

const STEP: f64 = 0.25;
const F_MAX: f64 = 20.0;

#[inline]
fn npmax(a: f64, b: f64) -> f64 {
    if a >= b || a.is_nan() { a } else { b }
}
#[inline]
fn npmin(a: f64, b: f64) -> f64 {
    if a <= b || a.is_nan() { a } else { b }
}

#[derive(Clone)]
struct Ema {
    a: f64,
    v: f64,
    ok: bool,
}
impl Ema {
    fn new(k: usize) -> Ema {
        Ema { a: 2.0 / (k as f64 + 1.0), v: f64::NAN, ok: false }
    }
    fn put(&mut self, x: f64) {
        if !self.ok {
            self.v = x;
            self.ok = true;
        } else {
            self.v = self.v + self.a * (x - self.v);
        }
    }
}

#[derive(Clone)]
struct Win {
    k: usize,
    buf: Vec<f64>,
}
impl Win {
    fn new(k: usize) -> Win {
        Win { k, buf: Vec::new() }
    }
    fn put(&mut self, x: f64) {
        self.buf.push(x);
    }
    fn ok(&self) -> bool {
        self.buf.len() >= self.k
    }
    fn mean(&self) -> f64 {
        let (m, k) = (self.buf.len(), self.k);
        let mut s = 0.0;
        for j in 0..k {
            s = s + self.buf[m - k + j];
        }
        s / k as f64
    }
    fn wmean(&self) -> f64 {
        let (m, k) = (self.buf.len(), self.k);
        let mut s = 0.0;
        for j in 0..k {
            s = s + (j + 1) as f64 * self.buf[m - k + j];
        }
        s / ((k * (k + 1)) as f64 / 2.0)
    }
    fn hi(&self) -> f64 {
        let (m, k) = (self.buf.len(), self.k);
        let mut h = self.buf[m - k];
        for j in 1..k {
            let x = self.buf[m - k + j];
            if x > h {
                h = x;
            }
        }
        h
    }
    fn lo(&self) -> f64 {
        let (m, k) = (self.buf.len(), self.k);
        let mut h = self.buf[m - k];
        for j in 1..k {
            let x = self.buf[m - k + j];
            if x < h {
                h = x;
            }
        }
        h
    }
    fn std(&self, mu: f64) -> f64 {
        let (m, k) = (self.buf.len(), self.k);
        let mut s = 0.0;
        for j in 0..k {
            let d = self.buf[m - k + j] - mu;
            s = s + d * d;
        }
        (s / k as f64).sqrt()
    }
}

#[derive(Clone)]
struct Rsi {
    k: usize,
    prev: Option<f64>,
    g: Option<f64>,
    l: Option<f64>,
    cnt: usize,
    a: Option<f64>,
    b: f64,
    ok: bool,
    v: f64,
}
impl Rsi {
    fn new(k: usize) -> Rsi {
        Rsi { k, prev: None, g: None, l: None, cnt: 0, a: None, b: 0.0, ok: false, v: f64::NAN }
    }
    fn put(&mut self, x: f64) {
        if let Some(p) = self.prev {
            let ch = x - p;
            let g = if ch >= 0.0 { ch } else { 0.0 };
            let ls = if -ch >= 0.0 { -ch } else { 0.0 };
            let k = self.k as f64;
            match self.a {
                None => {
                    self.g = Some(match self.g { None => g, Some(s) => s + g });
                    self.l = Some(match self.l { None => ls, Some(s) => s + ls });
                    self.cnt += 1;
                    if self.cnt == self.k {
                        self.a = Some(self.g.unwrap() / k);
                        self.b = self.l.unwrap() / k;
                    }
                }
                Some(a) => {
                    self.a = Some((a * (self.k - 1) as f64 + g) / k);
                    self.b = (self.b * (self.k - 1) as f64 + ls) / k;
                }
            }
            if let Some(a) = self.a {
                self.v = if self.b > 0.0 { 100.0 - 100.0 / (1.0 + a / self.b) } else { 100.0 };
                self.ok = true;
            }
        }
        self.prev = Some(x);
    }
}

#[derive(Clone)]
enum Kind {
    Sma(Win),
    Ema(Ema),
    Wma(Win),
    Hma(Win, Win, Win),
    Dema(Ema, Ema),
    Tema(Ema, Ema, Ema),
    Trix(Ema, Ema, Ema, Option<f64>),
    Bb(Win, f64),
    Zs(Win),
    Hh(Win),
    Ll(Win),
    Rsi(Rsi),
    Srsi(Rsi, Win),
    Roc(Vec<f64>, usize),
    Mom(Vec<f64>, usize),
    Cmo(Vec<f64>, usize),
    Macd(Ema, Ema, Ema, bool),
    Atr { k: usize, pc: Option<f64>, sa: Option<f64>, cnt: usize, a: Option<f64> },
    Adx { k: usize, pc: f64, ph: f64, pl: f64, first: bool, sa: Option<f64>, sb: Option<f64>, sc: Option<f64>, cnt: usize, a: Option<(f64, f64, f64)>,
          dxs: Option<f64>, dxn: usize, dx: Option<f64> },
}

#[derive(Clone)]
struct Ind {
    k: Kind,
    out: [f64; 5],
}

fn new_ind(kind: i64, p: [f64; 3]) -> Option<Ind> {
    let k = p[0] as usize;
    let kd = match kind {
        1 => Kind::Sma(Win::new(k)),
        2 => Kind::Ema(Ema::new(k)),
        3 => Kind::Wma(Win::new(k)),
        4 => Kind::Hma(Win::new((k / 2).max(1)), Win::new(k), Win::new(((k as f64).sqrt().floor() as usize).max(1))),
        5 => Kind::Dema(Ema::new(k), Ema::new(k)),
        6 => Kind::Tema(Ema::new(k), Ema::new(k), Ema::new(k)),
        7 => Kind::Bb(Win::new(k), p[1]),
        8 => Kind::Hh(Win::new(k)),
        9 => Kind::Ll(Win::new(k)),
        10 => Kind::Rsi(Rsi::new(k)),
        11 => Kind::Srsi(Rsi::new(k), Win::new(k)),
        12 => Kind::Cmo(Vec::new(), k),
        13 => Kind::Roc(Vec::new(), k),
        14 => Kind::Mom(Vec::new(), k),
        15 => Kind::Trix(Ema::new(k), Ema::new(k), Ema::new(k), None),
        16 => Kind::Zs(Win::new(k)),
        17 => Kind::Macd(Ema::new(p[0] as usize), Ema::new(p[1] as usize), Ema::new(p[2] as usize), false),
        18 => Kind::Macd(Ema::new(p[0] as usize), Ema::new(p[1] as usize), Ema::new(p[2] as usize), true),
        19 => Kind::Atr { k, pc: None, sa: None, cnt: 0, a: None },
        20 => Kind::Adx { k, pc: 0.0, ph: 0.0, pl: 0.0, first: true, sa: None, sb: None, sc: None, cnt: 0, a: None, dxs: None, dxn: 0, dx: None },
        _ => return None,
    };
    if k < 1 {
        return None;
    }
    Some(Ind { k: kd, out: [f64::NAN; 5] })
}

#[inline]
fn add_opt(s: Option<f64>, x: f64) -> Option<f64> {
    Some(match s { None => x, Some(v) => v + x })
}

impl Ind {
    fn put(&mut self, h: f64, l: f64, c: f64) {
        let out = &mut self.out;
        match &mut self.k {
            Kind::Sma(w) => {
                w.put(c);
                if w.ok() {
                    out[0] = w.mean();
                }
            }
            Kind::Ema(e) => {
                e.put(c);
                out[0] = e.v;
            }
            Kind::Wma(w) => {
                w.put(c);
                if w.ok() {
                    out[0] = w.wmean();
                }
            }
            Kind::Hma(w1, w2, w3) => {
                w1.put(c);
                w2.put(c);
                if w1.ok() && w2.ok() {
                    w3.put(2.0 * w1.wmean() - w2.wmean());
                    if w3.ok() {
                        out[0] = w3.wmean();
                    }
                }
            }
            Kind::Dema(e1, e2) => {
                e1.put(c);
                e2.put(e1.v);
                out[0] = 2.0 * e1.v - e2.v;
            }
            Kind::Tema(e1, e2, e3) => {
                e1.put(c);
                e2.put(e1.v);
                e3.put(e2.v);
                out[0] = 3.0 * e1.v - 3.0 * e2.v + e3.v;
            }
            Kind::Trix(e1, e2, e3, p3) => {
                e1.put(c);
                e2.put(e1.v);
                e3.put(e2.v);
                if let Some(p) = *p3 {
                    out[0] = if p != 0.0 { 100.0 * (e3.v - p) / p } else { f64::NAN };
                }
                *p3 = Some(e3.v);
            }
            Kind::Bb(w, kk) => {
                w.put(c);
                if w.ok() {
                    let mu = w.mean();
                    let sd = w.std(mu);
                    let up = mu + *kk * sd;
                    let lo = mu - *kk * sd;
                    out[0] = up;
                    out[1] = mu;
                    out[2] = lo;
                    out[3] = if up > lo { 100.0 * (c - lo) / (up - lo) } else { 50.0 };
                    out[4] = if mu != 0.0 { 100.0 * (up - lo) / mu } else { 0.0 };
                }
            }
            Kind::Zs(w) => {
                w.put(c);
                if w.ok() {
                    let mu = w.mean();
                    let sd = w.std(mu);
                    out[0] = if sd > 0.0 { (c - mu) / sd } else { 0.0 };
                }
            }
            Kind::Hh(w) => {
                w.put(c);
                if w.ok() {
                    out[0] = w.hi();
                }
            }
            Kind::Ll(w) => {
                w.put(c);
                if w.ok() {
                    out[0] = w.lo();
                }
            }
            Kind::Rsi(r) => {
                r.put(c);
                if r.ok {
                    out[0] = r.v;
                }
            }
            Kind::Srsi(r, w) => {
                r.put(c);
                if r.ok {
                    w.put(r.v);
                    if w.ok() {
                        let (hi, lo) = (w.hi(), w.lo());
                        out[0] = if hi > lo { 100.0 * (r.v - lo) / (hi - lo) } else { 50.0 };
                    }
                }
            }
            Kind::Roc(hs, k) => {
                hs.push(c);
                let t = hs.len() - 1;
                if t >= *k {
                    let p = hs[t - *k];
                    out[0] = if p != 0.0 { 100.0 * (c - p) / p } else { f64::NAN };
                }
            }
            Kind::Mom(hs, k) => {
                hs.push(c);
                let t = hs.len() - 1;
                if t >= *k {
                    out[0] = c - hs[t - *k];
                }
            }
            Kind::Cmo(hs, k) => {
                hs.push(c);
                let t = hs.len() - 1;
                let k = *k;
                if t >= k {
                    let (mut su, mut sd) = (0.0, 0.0);
                    for j in 0..k {
                        let ch = hs[t - k + 1 + j] - hs[t - k + j];
                        su = su + if ch >= 0.0 { ch } else { 0.0 };
                        sd = sd + if -ch >= 0.0 { -ch } else { 0.0 };
                    }
                    out[0] = if su + sd > 0.0 { 100.0 * (su - sd) / (su + sd) } else { 0.0 };
                }
            }
            Kind::Macd(ef, es, sg, ppo) => {
                ef.put(c);
                es.put(c);
                let line = if !*ppo { ef.v - es.v } else if es.v != 0.0 { 100.0 * (ef.v - es.v) / es.v } else { 0.0 };
                sg.put(line);
                out[0] = line;
                out[1] = sg.v;
                out[2] = line - sg.v;
            }
            Kind::Atr { k, pc, sa, cnt, a } => {
                let tr = match *pc { None => h - l, Some(p) => npmax(npmax(h - l, (h - p).abs()), (l - p).abs()) };
                let kf = *k as f64;
                match *a {
                    None => {
                        *sa = add_opt(*sa, tr);
                        *cnt += 1;
                        if *cnt == *k {
                            *a = Some(sa.unwrap() / kf);
                        }
                    }
                    Some(v) => *a = Some((v * (*k - 1) as f64 + tr) / kf),
                }
                if let Some(v) = *a {
                    out[0] = v;
                }
                *pc = Some(c);
            }
            Kind::Adx { k, pc, ph, pl, first, sa, sb, sc, cnt, a, dxs, dxn, dx } => {
                if !*first {
                    let kf = *k as f64;
                    let tr = npmax(npmax(h - l, (h - *pc).abs()), (l - *pc).abs());
                    let (up, dn) = (h - *ph, *pl - l);
                    let pdm = if up > dn && up > 0.0 { up } else { 0.0 };
                    let mdm = if dn > up && dn > 0.0 { dn } else { 0.0 };
                    match *a {
                        None => {
                            *sa = add_opt(*sa, tr);
                            *sb = add_opt(*sb, pdm);
                            *sc = add_opt(*sc, mdm);
                            *cnt += 1;
                            if *cnt == *k {
                                *a = Some((sa.unwrap(), sb.unwrap(), sc.unwrap()));
                            }
                        }
                        Some((x, y, z)) => *a = Some((x - x / kf + tr, y - y / kf + pdm, z - z / kf + mdm)),
                    }
                    if let Some((x, y, z)) = *a {
                        let pdi = 100.0 * if x > 0.0 { y / x } else { 0.0 };
                        let mdi = 100.0 * if x > 0.0 { z / x } else { 0.0 };
                        let s = pdi + mdi;
                        let d = if s > 0.0 { 100.0 * (pdi - mdi).abs() / s } else { 0.0 };
                        match *dx {
                            None => {
                                *dxs = add_opt(*dxs, d);
                                *dxn += 1;
                                if *dxn == *k {
                                    *dx = Some(dxs.unwrap() / kf);
                                    out[0] = dx.unwrap();
                                }
                            }
                            Some(v) => {
                                *dx = Some((v * (*k - 1) as f64 + d) / kf);
                                out[0] = dx.unwrap();
                            }
                        }
                    }
                }
                *first = false;
                *pc = c;
                *ph = h;
                *pl = l;
            }
        }
    }
}

#[derive(Clone, Copy)]
struct Opnd {
    t: i64,
    a: f64,
    b: usize,
}
#[derive(Clone, Copy)]
struct Cond {
    l: Opnd,
    op: i64,
    r: Opnd,
}

struct Strat {
    inds: Vec<(i64, [f64; 3])>,
    up: Vec<Cond>,
    down: Vec<Cond>,
    up_by: f64,
    down_by: f64,
    every: f64,
    smin: f64,
    smax: f64,
}

fn decode(a: &[f64]) -> Option<Strat> {
    let mut i = 0usize;
    let mut take = || -> Option<f64> {
        let v = *a.get(i)?;
        i += 1;
        Some(v)
    };
    let ni = take()? as usize;
    if ni > 24 {
        return None;
    }
    let mut inds = Vec::new();
    for _ in 0..ni {
        let k = take()? as i64;
        let p = [take()?, take()?, take()?];
        new_ind(k, p)?;
        inds.push((k, p));
    }
    let mut sides = [Vec::new(), Vec::new()];
    for s in 0..2 {
        let n = take()? as usize;
        if n > 6 {
            return None;
        }
        for _ in 0..n {
            let mut o = [Opnd { t: 0, a: 0.0, b: 0 }; 2];
            let l = Opnd { t: take()? as i64, a: take()?, b: take()? as usize };
            let op = take()? as i64;
            let r = Opnd { t: take()? as i64, a: take()?, b: take()? as usize };
            o[0] = l;
            o[1] = r;
            for x in o.iter() {
                if x.t < 0 || x.t > 7 || (x.t == 7 && (x.a as usize >= ni || x.b > 4)) {
                    return None;
                }
            }
            if !(0..6).contains(&op) {
                return None;
            }
            sides[s].push(Cond { l, op, r });
        }
    }
    let up_by = take()?;
    let down_by = take()?;
    let every = take()?;
    let smin = take()?;
    let smax = take()?;
    let [up, down] = sides;
    Some(Strat { inds, up, down, up_by, down_by, every, smin, smax })
}

struct Book<'a> {
    p: &'a [f64],
    q: usize,
    l1: &'a [f64],
    cap: &'a [f64],
}

/// eff(f, lots1): the real size once the lots are whole (each quant of the book keeps at least one lot)
fn eff(f: f64, b: &Book) -> f64 {
    let mut any = false;
    let mut m = f64::NAN;
    for q in 0..b.q {
        let l = b.l1[q];
        if l > 0.0 {
            let n = npmax((f * l + 1e-9).floor(), 1.0);
            let r = n / l;
            m = if !any { r } else { npmax(m, r) };
            any = true;
        }
    }
    if !any { 0.0 } else if f > 0.0 { m } else { 0.0 }
}

struct Out {
    end: f64,
    low: f64,
    hit: bool,
    dd: f64,
}

#[allow(clippy::too_many_arguments)]
fn account(s: &Strat, pr: &[f64], f0: f64, b: &Book, ix: &[i64], rough: f64, mut cv: Option<(&mut [f64], &mut [f64], &mut [f64])>) -> Out {
    let (c0, lim, u0, flo_f, fmax, money1) = (pr[0], pr[1], pr[2], pr[3], pr[4], pr[5]);
    let mut inds: Vec<Ind> = s.inds.iter().map(|(k, p)| new_ind(*k, *p).unwrap()).collect();
    let nc = s.up.len() + s.down.len();
    let mut prev = vec![(f64::NAN, f64::NAN); nc];
    let floor = c0 - flo_f * lim;
    let u = if 1e-9 > u0 { 1e-9 } else { u0 };
    let (mut eq, mut high, mut f, mut stopped, mut day) = (c0, c0, f0, false, 0i64);
    let (mut anchor, mut last) = (c0, 0.0f64);
    let (mut low, mut hit, mut dd) = (c0, false, 0.0f64);
    for (d, &row) in ix.iter().enumerate() {
        // the day's profit at today's whole lots, quant by quant
        let rp = &b.p[row as usize * b.q..(row as usize + 1) * b.q];
        let mut v = 0.0;
        for q in 0..b.q {
            let mut n = (f * b.l1[q] + 1e-9).floor();
            if f > 0.0 && b.l1[q] > 0.0 {
                n = npmax(n, 1.0);
            }
            n = npmin(n, b.cap[q]);
            n = npmin(n, 1000.0);
            let mut pq = rp[q];
            if rough != 1.0 && pq < 0.0 {
                pq = pq * rough;
            }
            v = v + pq * n;
        }
        if let Some((cp, cf, _)) = cv.as_mut() {
            cp[d] = v;
            cf[d] = f;
        }
        // Custom.day
        let o = eq;
        let c = o + v;
        let lo = o + if v <= 0.0 { v } else { 0.0 };
        let hi = if o >= c { o } else { c };
        for ind in inds.iter_mut() {
            ind.put(hi, lo, c);
        }
        let high2 = if high >= c { high } else { c };
        let d1 = day + 1;
        let lt = lim * (if c >= c0 { c } else { c0 }) / c0;
        let base = [c, c - c0, 100.0 * (high2 - c) / lt, 100.0 * (c - anchor) / c0, d1 as f64 - last, if c >= high2 - 1e-9 { 1.0 } else { 0.0 }];
        let val = |x: &Opnd, inds: &Vec<Ind>| -> f64 {
            match x.t {
                6 => x.a,
                7 => inds[x.a as usize].out[x.b],
                t => base[t as usize],
            }
        };
        let mut up = true;
        let mut down = false;
        for (ci, cd) in s.up.iter().chain(s.down.iter()).enumerate() {
            let a = val(&cd.l, &inds);
            let bb = val(&cd.r, &inds);
            let ok = !(a.is_nan() || bb.is_nan());
            let r = match cd.op {
                0 => a > bb,
                1 => a < bb,
                2 => a >= bb,
                3 => a <= bb,
                _ => {
                    let (pa, pb) = prev[ci];
                    let okp = !(pa.is_nan() || pb.is_nan());
                    okp && if cd.op == 4 { pa <= pb && a > bb } else { pa >= pb && a < bb }
                }
            };
            prev[ci] = (a, bb);
            if ci < s.up.len() {
                up = up && (ok && r);
            } else {
                down = down || (ok && r);
            }
        }
        let stopped2 = stopped || c <= floor;
        let f0d = f;
        let up = up && (d1 as f64 - last >= s.every) && !down && !stopped2 && f0d > 0.0;
        let mut nf = if down { f0d - s.down_by } else if up { f0d + s.up_by } else { f0d };
        nf = npmin(npmax(nf, s.smin), s.smax);
        let mut cap = (c - floor) / u;
        if money1 != 0.0 {
            cap = npmin(cap, c / money1);
        }
        cap = npmin(cap, fmax);
        nf = (npmin(nf, npmax(cap, 0.0)) / STEP + 1e-9).floor() * STEP;
        for _ in 0..((F_MAX / STEP) as usize + 1) {
            let e = eff(nf, b);
            let over = nf > 0.0 && (e * u > c - floor + 1e-9 || e * money1 > c + 1e-9 || e > s.smax + 1e-9);
            if !over {
                break;
            }
            nf = npmax(nf - STEP, 0.0);
        }
        if stopped2 {
            nf = 0.0;
        }
        if (nf - f0d).abs() > 1e-9 {
            anchor = c;
            last = d1 as f64;
        }
        eq = c;
        high = high2;
        f = nf;
        stopped = stopped2;
        day = d1;
        if let Some((_, _, ce)) = cv.as_mut() {
            ce[d] = eq;
        }
        low = if eq < low { eq } else { low };
        hit = hit || eq <= floor;
        dd = npmax(dd, (high - eq) / high);
    }
    Out { end: eq, low, hit, dd }
}

/// many compound strategies over the same paths, on `threads` threads. enc = the strategies one after the other (offsets `off`, ns + 1),
/// prm = ns × 6 (C0, L, U, floor share, fmax, money1), f0 = the starting size of each, p = D × Q day profit at 1 lot, ix = npath × ndays rows,
/// out_* = ns × npath; cp / cf / ce (nullable) = the day profit, the size traded and the account of path 0 (ns × ndays).
/// Status: 0 ok · −2 a strategy that does not decode · −9 a panic.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn lc_comp(enc: *const f64, off: *const i64, ns: usize, prm: *const f64, f0: *const f64, p: *const f64, d: usize, q: usize,
                                 l1: *const f64, cap: *const f64, ix: *const i64, npath: usize, ndays: usize, rough: f64, threads: usize,
                                 o_end: *mut f64, o_low: *mut f64, o_hit: *mut u8, o_dd: *mut f64, cp: *mut f64, cf: *mut f64, ce: *mut f64) -> i32 {
    let r = std::panic::catch_unwind(|| -> i32 {
        if ns == 0 || npath == 0 {
            return 0;
        }
        let offs = slice::from_raw_parts(off, ns + 1);
        let all = slice::from_raw_parts(enc, offs[ns] as usize);
        let mut strats = Vec::with_capacity(ns);
        for si in 0..ns {
            match decode(&all[offs[si] as usize..offs[si + 1] as usize]) {
                Some(s) => strats.push(s),
                None => return -2,
            }
        }
        let book = Book { p: slice::from_raw_parts(p, d * q), q, l1: slice::from_raw_parts(l1, q), cap: slice::from_raw_parts(cap, q) };
        let prm = slice::from_raw_parts(prm, ns * 6);
        let f0 = slice::from_raw_parts(f0, ns);
        let ix = slice::from_raw_parts(ix, npath * ndays);
        for &row in ix {
            if row < 0 || row as usize >= d {
                return -2;
            }
        }
        let tasks = ns * npath;
        let ends = slice::from_raw_parts_mut(o_end, tasks);
        let lows = slice::from_raw_parts_mut(o_low, tasks);
        let hits = slice::from_raw_parts_mut(o_hit, tasks);
        let dds = slice::from_raw_parts_mut(o_dd, tasks);
        let curve = !cp.is_null() && !cf.is_null() && !ce.is_null();
        let (cps, cfs, ces) = if curve {
            (slice::from_raw_parts_mut(cp, ns * ndays), slice::from_raw_parts_mut(cf, ns * ndays), slice::from_raw_parts_mut(ce, ns * ndays))
        } else {
            (&mut [][..], &mut [][..], &mut [][..])
        };
        // each task writes its own slot: hand them out through raw addresses (no two tasks share one)
        let (pe, pl, ph, pd) = (ends.as_mut_ptr() as usize, lows.as_mut_ptr() as usize, hits.as_mut_ptr() as usize, dds.as_mut_ptr() as usize);
        let (pcp, pcf, pce) = (cps.as_mut_ptr() as usize, cfs.as_mut_ptr() as usize, ces.as_mut_ptr() as usize);
        let next = AtomicUsize::new(0);
        let th = threads.max(1).min(tasks);
        std::thread::scope(|sc| {
            for _ in 0..th {
                let (strats, book, next) = (&strats, &book, &next);
                sc.spawn(move || loop {
                    let t = next.fetch_add(1, Ordering::Relaxed);
                    if t >= tasks {
                        break;
                    }
                    let (si, pi) = (t / npath, t % npath);
                    let cv = if curve && pi == 0 {
                        Some((slice::from_raw_parts_mut((pcp as *mut f64).add(si * ndays), ndays),
                              slice::from_raw_parts_mut((pcf as *mut f64).add(si * ndays), ndays),
                              slice::from_raw_parts_mut((pce as *mut f64).add(si * ndays), ndays)))
                    } else {
                        None
                    };
                    let o = account(&strats[si], &prm[si * 6..si * 6 + 6], f0[si], book, &ix[pi * ndays..(pi + 1) * ndays], rough, cv);
                    *(pe as *mut f64).add(t) = o.end;
                    *(pl as *mut f64).add(t) = o.low;
                    *(ph as *mut u8).add(t) = o.hit as u8;
                    *(pd as *mut f64).add(t) = o.dd;
                });
            }
        });
        0
    });
    r.unwrap_or(-9)
}
