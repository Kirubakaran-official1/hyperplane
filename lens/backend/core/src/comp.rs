//! The compound STRATEGY (engine/pfcomp.py Custom / _sim_py, owner 2026-12-18: "the compounding itself as a strategy — any indicator that
//! needs only the close price … the deep research, mutation and optimization for the compound itself, on the same Rust engines"): one account
//! per (strategy, path) — its lots (whole lots of each quant, ≥ 1 while the size is above 0, never above the quant's market or 1,000), the
//! day's profit added quant by quant, the indicators on its daily candle, the rules, the safety rails (the protected floor, the cushion cap
//! on the REAL size, the money, the size cap). Line for line the Python reference: sums from 0.0 oldest first, numpy's maximum / minimum
//! (`a >= b ? a : b` / `a <= b ? a : b`), the same order of operations — the same numbers bit for bit (scratchpad pfcomp_rust_unit.py).

use std::slice;
use std::sync::atomic::{AtomicUsize, Ordering};

const STEP: f64 = 0.25;
const F_MAX: f64 = 1_000_000.0;            // = pfcomp.F_MAX (owner 2026-12-22: no ceiling in the backtest's compounding)
const LOTS_MAX: f64 = 1_000_000.0;         // = pfcomp.LOTS_MAX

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
    hist: Vec<[f64; 5]>,                                          // the outputs of every day so far (only when a rule reads "N days ago")
    keep: bool,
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
    Some(Ind { k: kd, out: [f64::NAN; 5], hist: Vec::new(), keep: false })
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

impl Ind {
    fn feed(&mut self, h: f64, l: f64, c: f64) {
        self.put(h, l, c);
        if self.keep {
            self.hist.push(self.out);
        }
    }
    fn ago(&self, o: usize, k: usize) -> f64 {
        if k == 0 {
            return self.out[o];
        }
        let n = self.hist.len();
        if n > k { self.hist[n - 1 - k][o] } else { f64::NAN }
    }
}

// ── the strategy (encoding version 2, pfcomp.encode): a source, the indicators, a node table (children first), the conditions on nodes ──
#[derive(Clone, Copy)]
enum Node {
    Base(usize),
    Num(f64),
    Ind(usize, usize, usize),
    Bin(u8, usize, usize),
}
#[derive(Clone, Copy)]
struct Cond {
    l: usize,
    op: i64,
    r: usize,
}

struct Strat {
    src_pnl: bool,
    inds: Vec<(i64, [f64; 3])>,
    keep: Vec<bool>,
    nodes: Vec<Node>,
    up: Vec<Cond>,
    down: Vec<Cond>,
    st: Steps,
}
#[derive(Clone, Copy)]
struct Steps {
    up_by: f64,
    down_by: f64,
    every: f64,
    smin: f64,
    smax: f64,
    // profit-funded (pfcomp.Funded): its de-compounding numbers
    funded: bool,
    dd_at: f64,
    dd_more: f64,
    cut: f64,
    down_on: bool,
    use_: f64,                              // the share of the profit it may use, % (pfcomp.funded_aff; 100 = all)
}

const NBASE: usize = 7;                                           // equity, profit, fall, since_step, days_since, new_high, curve

fn decode(a: &[f64], max_conds: usize) -> Option<Strat> {
    let mut i = 0usize;
    let mut take = || -> Option<f64> {
        let v = *a.get(i)?;
        i += 1;
        if v.is_finite() { Some(v) } else { None }
    };
    if take()? as i64 != 2 {
        return None;
    }
    let src_pnl = take()? as i64 == 1;
    let ni = take()? as usize;
    if ni > 4096 {
        return None;
    }
    let mut inds = Vec::new();
    for _ in 0..ni {
        let k = take()? as i64;
        let p = [take()?, take()?, take()?];
        new_ind(k, p)?;
        inds.push((k, p));
    }
    let nn = take()? as usize;
    if nn > 100_000 {
        return None;
    }
    let mut keep = vec![false; ni];
    let mut nodes = Vec::with_capacity(nn);
    for j in 0..nn {
        let (t, x, y, z) = (take()? as i64, take()?, take()?, take()?);
        let nd = match t {
            0 if (x as usize) < NBASE => Node::Base(x as usize),
            1 => Node::Num(x),
            2 if (x as usize) < ni && (y as usize) < 5 && z >= 0.0 && z <= 250.0 => {
                if z > 0.0 {
                    keep[x as usize] = true;
                }
                Node::Ind(x as usize, y as usize, z as usize)
            }
            3 if (0.0..4.0).contains(&x) && (y as usize) < j && (z as usize) < j => Node::Bin(x as u8, y as usize, z as usize),
            _ => return None,
        };
        nodes.push(nd);
    }
    let mut sides = [Vec::new(), Vec::new()];
    for s in 0..2 {
        let n = take()? as usize;
        if n > max_conds {
            return None;
        }
        for _ in 0..n {
            let (l, op, r) = (take()? as usize, take()? as i64, take()? as usize);
            if l >= nn || r >= nn || !(0..6).contains(&op) {
                return None;
            }
            sides[s].push(Cond { l, op, r });
        }
    }
    let (up_by, down_by, every, smin, smax) = (take()?, take()?, take()?, take()?, take()?);
    // the profit-funded block (optional, pfcomp.encode): kind, buffer, dd_at, dd_more, cut, down_on
    let mut st = Steps { up_by, down_by, every, smin, smax, funded: false, dd_at: 0.0, dd_more: 0.0, cut: 0.0, down_on: false, use_: 100.0 };
    if let Some(kind) = take() {
        if kind as i64 == 1 {
            let _buffer = take()?;
            st.funded = true;
            st.dd_at = take()?;
            st.dd_more = take()?;
            st.cut = take()?;
            st.down_on = take()? as i64 == 1;
            if let Some(u) = take() {
                st.use_ = u;
            }
        }
    }
    let [up, down] = sides;
    Some(Strat { src_pnl, inds, keep, nodes, up, down, st })
}

/// the values of every node today (base values, numbers, indicator outputs — now or N days ago — and + − × ÷ of two nodes; ÷ 0 = no value)
fn nodes_eval(nodes: &[Node], base: &[f64; NBASE], inds: &[Ind], v: &mut Vec<f64>) {
    v.clear();
    for nd in nodes {
        let x = match *nd {
            Node::Base(b) => base[b],
            Node::Num(x) => x,
            Node::Ind(i, o, k) => inds[i].ago(o, k),
            Node::Bin(op, a, b) => {
                let (a, b) = (v[a], v[b]);
                match op {
                    0 => a + b,
                    1 => a - b,
                    2 => a * b,
                    _ => if b != 0.0 { a / b } else { f64::NAN },
                }
            }
        };
        v.push(x);
    }
}

/// one condition today (and its memory of yesterday for the crosses)
#[inline]
fn cond_eval(op: i64, a: f64, b: f64, prev: &mut (f64, f64)) -> bool {
    let ok = !(a.is_nan() || b.is_nan());
    let r = match op {
        0 => a > b,
        1 => a < b,
        2 => a >= b,
        3 => a <= b,
        _ => {
            let (pa, pb) = *prev;
            let okp = !(pa.is_nan() || pb.is_nan());
            okp && if op == 4 { pa <= pb && a > b } else { pa >= pb && a < b }
        }
    };
    *prev = (a, b);
    ok && r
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

/// the lots of each quant at size f (whole lots, ≥ 1 while f > 0, the market cap, 1,000) — worked out again only when the size changes
struct Lots {
    f: f64,
    n: Vec<f64>,
}
impl Lots {
    fn new(q: usize) -> Lots {
        Lots { f: f64::NAN, n: vec![0.0; q] }
    }
    #[inline]
    fn at(&mut self, b: &Book, f: f64) -> &[f64] {
        if f.to_bits() != self.f.to_bits() {
            for q in 0..b.q {
                let mut n = (f * b.l1[q] + 1e-9).floor();
                if f > 0.0 && b.l1[q] > 0.0 {
                    n = npmax(n, 1.0);
                }
                n = npmin(n, b.cap[q]);
                self.n[q] = npmin(n, LOTS_MAX);
            }
            self.f = f;
        }
        &self.n
    }
}

/// the day's profit at size f and at the starting lots (the 1× P&L)
#[inline]
fn day_pnl(b: &Book, row: usize, lots: &mut Lots, f: f64, rough: f64) -> (f64, f64) {
    let rp = &b.p[row * b.q..(row + 1) * b.q];
    let n = lots.at(b, f);
    let (mut v, mut v1) = (0.0, 0.0);
    for q in 0..b.q {
        let mut pq = rp[q];
        if rough != 1.0 && pq < 0.0 {
            pq = pq * rough;
        }
        v = v + pq * n[q];
        v1 = v1 + pq * b.l1[q];
    }
    (v, v1)
}

/// the account: the size rules and the rails (pfcomp.Custom.day), the rules' answer given by the caller
struct Acct {
    c0: f64,
    lim: f64,
    u: f64,
    floor: f64,
    fmax: f64,
    money1: f64,
    eq: f64,
    high: f64,
    f: f64,
    stopped: bool,
    day: i64,
    anchor: f64,
    last: f64,
    c1: f64,
    // what a path reports
    low: f64,
    hit: bool,
    dd: f64,
    sw: f64,                                                      // Σ of the winning days' returns, their count, Σ of the losing days', theirs
    nw: f64,
    sl: f64,
    nl: f64,
    chg: f64,
    ef: (u64, f64),                                               // the last eff(size) worked out
}
impl Acct {
    fn new(pr: &[f64], f0: f64) -> Acct {
        let (c0, lim, u0, flo_f, fmax, money1) = (pr[0], pr[1], pr[2], pr[3], pr[4], pr[5]);
        Acct { c0, lim, u: if 1e-9 > u0 { 1e-9 } else { u0 }, floor: c0 - flo_f * lim, fmax, money1, eq: c0, high: c0, f: f0, stopped: false, day: 0,
               anchor: c0, last: 0.0, c1: c0, low: c0, hit: false, dd: 0.0, sw: 0.0, nw: 0.0, sl: 0.0, nl: 0.0, chg: 0.0,
               ef: (f64::NAN.to_bits(), 0.0) }
    }
    /// one day: v = today's profit at the size traded, v1 = at the starting lots; `rules` gives (step up, step down) from the base values
    fn day<F: FnMut(&[f64; NBASE], f64, f64, f64, f64) -> (bool, bool)>(&mut self, v: f64, v1: f64, st: &Steps, b: &Book, mut rules: F) {
        let o = self.eq;
        let c = o + v;
        let o1 = self.c1;
        let c1 = o1 + v1;
        let high2 = if self.high >= c { self.high } else { c };
        let d1 = self.day + 1;
        let lt = self.lim * (if c >= self.c0 { c } else { self.c0 }) / self.c0;
        let base = [c, c - self.c0, 100.0 * (high2 - c) / lt, 100.0 * (c - self.anchor) / self.c0, d1 as f64 - self.last,
                    if c >= high2 - 1e-9 { 1.0 } else { 0.0 }, 0.0];
        let (up, down) = rules(&base, o, c, o1, c1);
        let stopped2 = self.stopped || c <= self.floor;
        let f0d = self.f;
        let up = up && (d1 as f64 - self.last >= st.every) && !down && !stopped2 && f0d > 0.0;
        let mut nf = if down { f0d - st.down_by } else if up { f0d + st.up_by } else { f0d };
        nf = npmin(npmax(nf, st.smin), st.smax);
        let mut cap = (c - self.floor) / self.u;
        if self.money1 != 0.0 {
            cap = npmin(cap, c / self.money1);
        }
        cap = npmin(cap, self.fmax);
        nf = (npmin(nf, npmax(cap, 0.0)) / STEP + 1e-9).floor() * STEP;
        for _ in 0..((F_MAX / STEP) as usize + 1) {
            let e = if self.ef.0 == nf.to_bits() { self.ef.1 } else {
                let e = eff(nf, b);
                self.ef = (nf.to_bits(), e);
                e
            };
            let over = nf > 0.0 && (e * self.u > c - self.floor + 1e-9 || e * self.money1 > c + 1e-9 || e > st.smax + 1e-9);
            if !over {
                break;
            }
            nf = npmax(nf - STEP, 0.0);
        }
        if stopped2 {
            nf = 0.0;
        }
        if (nf - f0d).abs() > 1e-9 {
            self.anchor = c;
            self.last = d1 as f64;
            self.chg = self.chg + 1.0;
        }
        if o > 0.0 {
            let r = v / o;
            if r > 0.0 {
                self.sw = self.sw + r;
                self.nw = self.nw + 1.0;
            } else if r < 0.0 {
                self.sl = self.sl + r;
                self.nl = self.nl + 1.0;
            }
        }
        self.eq = c;
        self.high = high2;
        self.f = nf;
        self.stopped = stopped2;
        self.day = d1;
        self.c1 = c1;
        self.low = if c < self.low { c } else { self.low };
        self.hit = self.hit || c <= self.floor;
        self.dd = npmax(self.dd, (high2 - c) / high2);
    }
}

/// a path's report: end, low, floor hit, worst fall %, the winning days' Σ return and count, the losing days' Σ return and count, size changes
const NOUT: usize = 9;
fn report(a: &Acct, o: &mut [f64]) {
    o[0] = a.eq;
    o[1] = a.low;
    o[2] = if a.hit { 1.0 } else { 0.0 };
    o[3] = a.dd;
    o[4] = a.sw;
    o[5] = a.nw;
    o[6] = a.sl;
    o[7] = a.nl;
    o[8] = a.chg;
}

/// the profit-funded ladder (pfcomp.ladder_of): its sizes, the lots of each quant at each (K × Q), the real size of each rung
#[derive(Clone, Copy)]
pub struct Ladder<'a> {
    fs: &'a [f64],
    lots: &'a [f64],
    e: &'a [f64],
}

/// how many rungs have a size ≤ x (numpy searchsorted(fs, x, "right"))
#[inline]
fn rungs_le(fs: &[f64], x: f64) -> i64 {
    fs.iter().take_while(|&&f| f <= x).count() as i64
}

/// the profit-funded account (pfcomp.Funded, line for line)
struct FAcct {
    c0: f64,
    lim: f64,
    u: f64,
    floor: f64,
    fmax: f64,
    money1: f64,
    n1: f64,
    k: i64,
    kmin: i64,
    kmax: i64,
    eq: f64,
    high: f64,
    c1: f64,
    dmark: f64,
    anchor: f64,
    last: f64,
    day: i64,
    stopped: bool,
    low: f64,
    hit: bool,
    dd: f64,
    sw: f64,
    nw: f64,
    sl: f64,
    nl: f64,
    chg: f64,
}
impl FAcct {
    fn new(pr: &[f64], st: &Steps, lad: &Ladder) -> FAcct {
        let (c0, lim, u0, flo_f, fmax, money1, n1) = (pr[0], pr[1], pr[2], pr[3], pr[4], pr[5], pr[6]);
        let fs = lad.fs;
        // the rung of 1× (numpy argmin of |fs − 1|: the first of the nearest)
        let mut k1 = 0usize;
        for (i, f) in fs.iter().enumerate() {
            if (f - 1.0).abs() < (fs[k1] - 1.0).abs() {
                k1 = i;
            }
        }
        let kmax = rungs_le(fs, st.smax + 1e-9) - 1;
        let kmin = fs.iter().take_while(|&&f| f < st.smin - 1e-9).count() as i64;
        let mut a = FAcct { c0, lim, u: if 1e-9 > u0 { 1e-9 } else { u0 }, floor: c0 - flo_f * lim, fmax, money1, n1, k: 0, kmin, kmax, eq: c0, high: c0, c1: c0,
                            dmark: 0.0, anchor: c0, last: 0.0, day: 0, stopped: false, low: c0, hit: false, dd: 0.0, sw: 0.0, nw: 0.0, sl: 0.0, nl: 0.0, chg: 0.0 };
        let k0 = if (k1 as i64) < kmax { k1 as i64 } else { kmax };
        a.k = k0.min(a.feasible(lad, c0));
        a
    }
    /// the highest rung the account can hold: the cushion on the real size and the money (the rungs from the bottom while they all pass)
    fn feasible(&self, lad: &Ladder, c: f64) -> i64 {
        let mut n = 0i64;
        for (i, &e) in lad.e.iter().enumerate() {
            let ok = e * self.u <= c - self.floor + 1e-9 && e * self.money1 <= c + 1e-9 && lad.fs[i] <= self.fmax + 1e-9;
            if !ok {
                break;
            }
            n += 1;
        }
        n - 1
    }
    fn f(&self, lad: &Ladder) -> f64 {
        if self.k >= 0 { lad.fs[self.k as usize] } else { 0.0 }
    }
    fn day<F: FnMut(&[f64; NBASE], f64, f64, f64, f64) -> (bool, bool)>(&mut self, v: f64, v1: f64, st: &Steps, lad: &Ladder, mut rules: F) {
        let o = self.eq;
        let c = o + v;
        let o1 = self.c1;
        let c1 = o1 + v1;
        let high = if self.high >= c { self.high } else { c };
        let d = self.day + 1;
        let lt = self.lim * (if c >= self.c0 { c } else { self.c0 }) / self.c0;
        let base = [c, c - self.c0, 100.0 * (high - c) / lt, 100.0 * (c - self.anchor) / self.c0, d as f64 - self.last,
                    if c >= high - 1e-9 { 1.0 } else { 0.0 }, 0.0];
        let (up_ok, dn) = rules(&base, o, c, o1, c1);
        let fall = high - c;
        let newhi = c >= high - 1e-9;
        let mut dmark = if newhi { 0.0 } else { self.dmark };
        // the account ÷ the money one 1× needs (owner 2026-12-18: "utilize the extra for a few points"); only a share of the profit (2026-12-22)
        let aff = if st.use_ >= 100.0 { c / self.n1 } else { (if c > self.c0 { self.c0 + st.use_ / 100.0 * (c - self.c0) } else { c }) / self.n1 };
        let k_aff = rungs_le(lad.fs, aff + 1e-9) - 1;
        let mut k = self.k;
        let trig = st.down_on && fall >= st.dd_at / 100.0 * lt && fall >= dmark + if dmark > 0.0 { st.dd_more / 100.0 * lt } else { 0.0 } && !newhi;
        let down = (trig || dn) && k > self.kmin;
        let f_now = if k >= 0 { lad.fs[k as usize] } else { 0.0 };
        let tgt = npmax(st.smin, npmin(aff, f_now * (1.0 - st.cut / 100.0)));
        let mut k_dn = rungs_le(lad.fs, tgt + 1e-9) - 1;
        k_dn = (k_dn.min(k - 1)).max(self.kmin);
        if down {
            k = k_dn;
        }
        if trig {
            dmark = fall;
        }
        let kup = k_aff.min(self.kmax);
        let up = !down && up_ok && (d as f64 - self.last >= st.every) && !self.stopped && k >= 0 && kup > k;
        if up {
            k = kup;
        }
        let stopped2 = self.stopped || c <= self.floor;
        k = k.min(self.feasible(lad, c));
        if stopped2 {
            k = -1;
        }
        if k != self.k {
            self.last = d as f64;
            self.anchor = c;
            self.chg = self.chg + 1.0;
        }
        if o > 0.0 {
            let r = v / o;
            if r > 0.0 {
                self.sw = self.sw + r;
                self.nw = self.nw + 1.0;
            } else if r < 0.0 {
                self.sl = self.sl + r;
                self.nl = self.nl + 1.0;
            }
        }
        self.eq = c;
        self.high = high;
        self.c1 = c1;
        self.k = k;
        self.dmark = dmark;
        self.stopped = stopped2;
        self.day = d;
        self.low = if c < self.low { c } else { self.low };
        self.hit = self.hit || c <= self.floor;
        self.dd = npmax(self.dd, (high - c) / high);
    }
    fn report(&self, o: &mut [f64]) {
        o[0] = self.eq;
        o[1] = self.low;
        o[2] = if self.hit { 1.0 } else { 0.0 };
        o[3] = self.dd;
        o[4] = self.sw;
        o[5] = self.nw;
        o[6] = self.sl;
        o[7] = self.nl;
        o[8] = self.chg;
    }
}

/// the day's profit on a ladder rung (k < 0 = no lots) and at the starting lots
#[inline]
fn day_pnl_rung(b: &Book, lad: &Ladder, row: usize, k: i64, rough: f64) -> (f64, f64) {
    let rp = &b.p[row * b.q..(row + 1) * b.q];
    let (mut v, mut v1) = (0.0, 0.0);
    for q in 0..b.q {
        let mut pq = rp[q];
        if rough != 1.0 && pq < 0.0 {
            pq = pq * rough;
        }
        let n = if k >= 0 { lad.lots[k as usize * b.q + q] } else { 0.0 };
        v = v + pq * n;
        v1 = v1 + pq * b.l1[q];
    }
    (v, v1)
}

#[allow(clippy::too_many_arguments)]
fn account_funded(s: &Strat, pr: &[f64], b: &Book, lad: &Ladder, ix: &[i64], rough: f64, mut cv: Option<(&mut [f64], &mut [f64], &mut [f64])>, out: &mut [f64]) {
    let mut inds: Vec<Ind> = s.inds.iter().enumerate().map(|(i, (k, p))| {
        let mut x = new_ind(*k, *p).unwrap();
        x.keep = s.keep[i];
        x
    }).collect();
    let mut prev = vec![(f64::NAN, f64::NAN); s.up.len() + s.down.len()];
    let mut vals = Vec::with_capacity(s.nodes.len());
    let mut a = FAcct::new(pr, &s.st, lad);
    for (d, &row) in ix.iter().enumerate() {
        let (v, v1) = day_pnl_rung(b, lad, row as usize, a.k, rough);
        if let Some((cp, cf, _)) = cv.as_mut() {
            cp[d] = v;
            cf[d] = a.f(lad);
        }
        let src = s.src_pnl;
        a.day(v, v1, &s.st, lad, |base, o, c, o1, c1| {
            let (so, sc, sv) = if src { (o1, c1, v1) } else { (o, c, v) };
            let lo = so + if sv <= 0.0 { sv } else { 0.0 };
            let hi = if so >= sc { so } else { sc };
            for ind in inds.iter_mut() {
                ind.feed(hi, lo, sc);
            }
            let mut bv = *base;
            bv[6] = sc;
            nodes_eval(&s.nodes, &bv, &inds, &mut vals);
            let mut up = true;
            let mut down = false;
            for (ci, cd) in s.up.iter().chain(s.down.iter()).enumerate() {
                let r = cond_eval(cd.op, vals[cd.l], vals[cd.r], &mut prev[ci]);
                if ci < s.up.len() {
                    up = up && r;
                } else {
                    down = down || r;
                }
            }
            (up, down)
        });
        if let Some((_, _, ce)) = cv.as_mut() {
            ce[d] = a.eq;
        }
    }
    a.report(out);
}

#[allow(clippy::too_many_arguments)]
fn account(s: &Strat, pr: &[f64], f0: f64, b: &Book, ix: &[i64], rough: f64, mut cv: Option<(&mut [f64], &mut [f64], &mut [f64])>, out: &mut [f64]) {
    let mut inds: Vec<Ind> = s.inds.iter().enumerate().map(|(i, (k, p))| {
        let mut x = new_ind(*k, *p).unwrap();
        x.keep = s.keep[i];
        x
    }).collect();
    let mut prev = vec![(f64::NAN, f64::NAN); s.up.len() + s.down.len()];
    let mut vals = Vec::with_capacity(s.nodes.len());
    let mut a = Acct::new(pr, f0);
    let mut lots = Lots::new(b.q);
    for (d, &row) in ix.iter().enumerate() {
        let f = a.f;
        let (v, v1) = day_pnl(b, row as usize, &mut lots, f, rough);
        if let Some((cp, cf, _)) = cv.as_mut() {
            cp[d] = v;
            cf[d] = f;
        }
        let src = s.src_pnl;
        a.day(v, v1, &s.st, b, |base, o, c, o1, c1| {
            let (so, sc, sv) = if src { (o1, c1, v1) } else { (o, c, v) };
            let lo = so + if sv <= 0.0 { sv } else { 0.0 };
            let hi = if so >= sc { so } else { sc };
            for ind in inds.iter_mut() {
                ind.feed(hi, lo, sc);
            }
            let mut bv = *base;
            bv[6] = sc;
            nodes_eval(&s.nodes, &bv, &inds, &mut vals);
            let mut up = true;
            let mut down = false;
            for (ci, cd) in s.up.iter().chain(s.down.iter()).enumerate() {
                let r = cond_eval(cd.op, vals[cd.l], vals[cd.r], &mut prev[ci]);
                if ci < s.up.len() {
                    up = up && r;
                } else {
                    down = down || r;
                }
            }
            (up, down)
        });
        if let Some((_, _, ce)) = cv.as_mut() {
            ce[d] = a.eq;
        }
    }
    report(&a, out);
}

unsafe fn strats_of(enc: *const f64, off: *const i64, ns: usize, max_conds: usize) -> Option<Vec<Strat>> {
    let offs = slice::from_raw_parts(off, ns + 1);
    let all = slice::from_raw_parts(enc, offs[ns] as usize);
    (0..ns).map(|si| decode(&all[offs[si] as usize..offs[si + 1] as usize], max_conds)).collect()
}

/// the params of each strategy: C0, L, U, floor share, fmax, money1, N1 (the money one more 1× needs — profit-funded)
pub const PW: usize = 7;

/// many compound strategies over the same paths, on `threads` threads. enc = the strategies one after the other (offsets `off`, ns + 1),
/// prm = ns × 6 (C0, L, U, floor share, fmax, money1), f0 = the starting size of each, p = D × Q day profit at 1 lot, ix = npath × ndays rows,
/// out = ns × npath × 9 (end, low, floor hit, worst fall %, Σ winning returns, wins, Σ losing returns, losses, size changes); cp / cf / ce (nullable) = the day profit, the size
/// traded and the account of path 0 (ns × ndays). Status: 0 ok · −2 a strategy that does not decode / a row outside P · −9 a panic.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn lc_comp(enc: *const f64, off: *const i64, ns: usize, prm: *const f64, f0: *const f64, p: *const f64, d: usize, q: usize,
                                 l1: *const f64, cap: *const f64, ix: *const i64, npath: usize, ndays: usize, rough: f64, threads: usize,
                                 out: *mut f64, cp: *mut f64, cf: *mut f64, ce: *mut f64, nk: usize, lfs: *const f64, llots: *const f64, le: *const f64) -> i32 {
    let r = std::panic::catch_unwind(|| -> i32 {
        if ns == 0 || npath == 0 {
            return 0;
        }
        let strats = match strats_of(enc, off, ns, 6) {
            Some(s) => s,
            None => return -2,
        };
        let book = Book { p: slice::from_raw_parts(p, d * q), q, l1: slice::from_raw_parts(l1, q), cap: slice::from_raw_parts(cap, q) };
        let prm = slice::from_raw_parts(prm, ns * PW);
        let f0 = slice::from_raw_parts(f0, ns);
        let ix = slice::from_raw_parts(ix, npath * ndays);
        if ix.iter().any(|&r| r < 0 || r as usize >= d) {
            return -2;
        }
        let lad = if nk > 0 { Some(Ladder { fs: slice::from_raw_parts(lfs, nk), lots: slice::from_raw_parts(llots, nk * q), e: slice::from_raw_parts(le, nk) }) } else { None };
        if strats.iter().any(|s| s.st.funded) && lad.is_none() {
            return -2;
        }
        let tasks = ns * npath;
        let curve = !cp.is_null() && !cf.is_null() && !ce.is_null();
        let (po, pcp, pcf, pce) = (out as usize, cp as usize, cf as usize, ce as usize);
        let next = AtomicUsize::new(0);
        std::thread::scope(|sc| {
            for _ in 0..threads.max(1).min(tasks) {
                let (strats, book, next, lad) = (&strats, &book, &next, &lad);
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
                    let o = slice::from_raw_parts_mut((po as *mut f64).add(t * NOUT), NOUT);
                    let pr = &prm[si * PW..si * PW + PW];
                    if strats[si].st.funded {
                        account_funded(&strats[si], pr, book, lad.as_ref().unwrap(), &ix[pi * ndays..(pi + 1) * ndays], rough, cv, o);
                    } else {
                        account(&strats[si], pr, f0[si], book, &ix[pi * ndays..(pi + 1) * ndays], rough, cv, o);
                    }
                });
            }
        });
        0
    });
    r.unwrap_or(-9)
}

/// the research's library (owner 2026-12-18: "1 crore … on the Rust engine"): K conditions on the 1× P&L curve, each a bitset per path — they do
/// not depend on a strategy's own sizing, so they are worked out once. enc = one strategy (version 2, source = the P&L) holding the K conditions
/// in its "up" list; bits = K × npath × words (word = 64 days, bit set = true that day)
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn lc_comp_lib(enc: *const f64, nenc: usize, p: *const f64, d: usize, q: usize, l1: *const f64, ix: *const i64, npath: usize,
                                     ndays: usize, rough: f64, c0: f64, threads: usize, bits: *mut u64) -> i32 {
    let r = std::panic::catch_unwind(|| -> i32 {
        let s = match decode(slice::from_raw_parts(enc, nenc), 1 << 20) {
            Some(s) if s.src_pnl && s.down.is_empty() => s,
            _ => return -2,
        };
        let ix = slice::from_raw_parts(ix, npath * ndays);
        if ix.iter().any(|&r| r < 0 || r as usize >= d) {
            return -2;
        }
        let pp = slice::from_raw_parts(p, d * q);
        let l1 = slice::from_raw_parts(l1, q);
        let k = s.up.len();
        let nw = (ndays + 63) / 64;
        let pb = bits as usize;
        let next = AtomicUsize::new(0);
        std::thread::scope(|sc| {
            for _ in 0..threads.max(1).min(npath) {
                let (s, next) = (&s, &next);
                sc.spawn(move || loop {
                    let pi = next.fetch_add(1, Ordering::Relaxed);
                    if pi >= npath {
                        break;
                    }
                    let mut inds: Vec<Ind> = s.inds.iter().enumerate().map(|(i, (kk, p))| {
                        let mut x = new_ind(*kk, *p).unwrap();
                        x.keep = s.keep[i];
                        x
                    }).collect();
                    let mut prev = vec![(f64::NAN, f64::NAN); k];
                    let mut vals = Vec::with_capacity(s.nodes.len());
                    let mut c1 = c0;
                    for (dd, &row) in ix[pi * ndays..(pi + 1) * ndays].iter().enumerate() {
                        let rp = &pp[row as usize * q..(row as usize + 1) * q];
                        let mut v1 = 0.0;
                        for j in 0..q {
                            let mut pq = rp[j];
                            if rough != 1.0 && pq < 0.0 {
                                pq = pq * rough;
                            }
                            v1 = v1 + pq * l1[j];
                        }
                        let (o1, n1) = (c1, c1 + v1);
                        c1 = n1;
                        let lo = o1 + if v1 <= 0.0 { v1 } else { 0.0 };
                        let hi = if o1 >= n1 { o1 } else { n1 };
                        for ind in inds.iter_mut() {
                            ind.feed(hi, lo, n1);
                        }
                        let mut bv = [f64::NAN; NBASE];
                        bv[6] = n1;
                        nodes_eval(&s.nodes, &bv, &inds, &mut vals);
                        for (ci, cd) in s.up.iter().enumerate() {
                            if cond_eval(cd.op, vals[cd.l], vals[cd.r], &mut prev[ci]) {
                                let w = (pb as *mut u64).add((ci * npath + pi) * nw + dd / 64);
                                *w |= 1u64 << (dd % 64);
                            }
                        }
                    }
                });
            }
        });
        0
    });
    r.unwrap_or(-9)
}

/// many genomes over the library's bitsets (lc_comp_lib) on `threads` threads. A genome (row of 15): up to 3 library conditions to step up
/// (−1 = none), up to 2 to step down, one state condition each side (kind, level — on the account itself), up_by, down_by, every, min, max,
/// and per genome its prm (6) and f0. out = G × npath × 9 as lc_comp. Status as lc_comp.
pub const GL: usize = 21;                                         // 15 + kind, dd_at, dd_more, cut, down_on, (spare)
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn lc_comp_gen(bits: *const u64, k: usize, npath: usize, ndays: usize, gen: *const f64, g: usize, prm: *const f64, f0: *const f64,
                                     p: *const f64, d: usize, q: usize, l1: *const f64, cap: *const f64, ix: *const i64, rough: *const f64,
                                     threads: usize, out: *mut f64, nk: usize, lfs: *const f64, llots: *const f64, le: *const f64) -> i32 {
    let r = std::panic::catch_unwind(|| -> i32 {
        if g == 0 {
            return 0;
        }
        let nw = (ndays + 63) / 64;
        let bits = slice::from_raw_parts(bits, k * npath * nw);
        let gen = slice::from_raw_parts(gen, g * GL);
        for row in gen.chunks(GL) {
            for &x in &row[0..5] {
                if x >= k as f64 || x < -1.0 || !x.is_finite() {
                    return -2;
                }
            }
        }
        let ix = slice::from_raw_parts(ix, npath * ndays);
        if ix.iter().any(|&r| r < 0 || r as usize >= d) {
            return -2;
        }
        let rough = slice::from_raw_parts(rough, npath);
        let book = Book { p: slice::from_raw_parts(p, d * q), q, l1: slice::from_raw_parts(l1, q), cap: slice::from_raw_parts(cap, q) };
        let prm = slice::from_raw_parts(prm, g * PW);
        let f0 = slice::from_raw_parts(f0, g);
        let lad = if nk > 0 { Some(Ladder { fs: slice::from_raw_parts(lfs, nk), lots: slice::from_raw_parts(llots, nk * q), e: slice::from_raw_parts(le, nk) }) } else { None };
        if gen.chunks(GL).any(|r| r[15] as i64 == 1) && lad.is_none() {
            return -2;
        }
        let tasks = g * npath;
        let po = out as usize;
        let next = AtomicUsize::new(0);
        std::thread::scope(|sc| {
            for _ in 0..threads.max(1).min(tasks) {
                let (book, next, lad) = (&book, &next, &lad);
                sc.spawn(move || loop {
                    let t = next.fetch_add(1, Ordering::Relaxed);
                    if t >= tasks {
                        break;
                    }
                    let (gi, pi) = (t / npath, t % npath);
                    let gr = &gen[gi * GL..(gi + 1) * GL];
                    let st = Steps { up_by: gr[9], down_by: gr[10], every: gr[11], smin: gr[12], smax: gr[13], funded: gr[15] as i64 == 1, dd_at: gr[16],
                                     dd_more: gr[17], cut: gr[18], down_on: gr[19] as i64 == 1, use_: 100.0 };
                    let ups: Vec<usize> = gr[0..3].iter().filter(|&&x| x >= 0.0).map(|&x| x as usize).collect();
                    let dns: Vec<usize> = gr[3..5].iter().filter(|&&x| x >= 0.0).map(|&x| x as usize).collect();
                    let (uk, uv, dk, dv) = (gr[5] as i64, gr[6], gr[7] as i64, gr[8]);
                    let pr = &prm[gi * PW..gi * PW + PW];
                    let rules = |base: &[f64; NBASE], dd: usize| {
                        let (wi, bi) = (dd / 64, 1u64 << (dd % 64));
                        let mut up = true;
                        for &c in &ups {
                            up = up && (bits[(c * npath + pi) * nw + wi] & bi) != 0;
                        }
                        up = up && match uk {
                            1 => base[5] >= 1.0,
                            2 => base[3] >= uv,
                            3 => base[2] <= uv,
                            4 => base[4] >= uv,
                            _ => true,
                        };
                        let mut down = false;
                        for &c in &dns {
                            down = down || (bits[(c * npath + pi) * nw + wi] & bi) != 0;
                        }
                        down = down || match dk {
                            1 => base[2] >= dv,
                            2 => base[3] <= dv,
                            _ => false,
                        };
                        (up, down)
                    };
                    if st.funded {
                        let lad = lad.as_ref().unwrap();
                        let mut a = FAcct::new(pr, &st, lad);
                        for (dd, &row) in ix[pi * ndays..(pi + 1) * ndays].iter().enumerate() {
                            let (v, v1) = day_pnl_rung(book, lad, row as usize, a.k, rough[pi]);
                            a.day(v, v1, &st, lad, |base, _, _, _, _| rules(base, dd));
                        }
                        a.report(slice::from_raw_parts_mut((po as *mut f64).add(t * NOUT), NOUT));
                        continue;
                    }
                    let mut a = Acct::new(pr, f0[gi]);
                    let mut lots = Lots::new(book.q);
                    for (dd, &row) in ix[pi * ndays..(pi + 1) * ndays].iter().enumerate() {
                        let (v, v1) = day_pnl(book, row as usize, &mut lots, a.f, rough[pi]);
                        let (wi, bi) = (dd / 64, 1u64 << (dd % 64));
                        a.day(v, v1, &st, book, |base, _, _, _, _| {
                            let mut up = true;
                            for &c in &ups {
                                up = up && (bits[(c * npath + pi) * nw + wi] & bi) != 0;
                            }
                            // the state conditions, as pfresearch.state_cond writes them
                            up = up && match uk {
                                1 => base[5] >= 1.0,
                                2 => base[3] >= uv,
                                3 => base[2] <= uv,
                                4 => base[4] >= uv,
                                _ => true,
                            };
                            let mut down = false;
                            for &c in &dns {
                                down = down || (bits[(c * npath + pi) * nw + wi] & bi) != 0;
                            }
                            down = down || match dk {
                                1 => base[2] >= dv,
                                2 => base[3] <= dv,
                                _ => false,
                            };
                            (up, down)
                        });
                    }
                    report(&a, slice::from_raw_parts_mut((po as *mut f64).add(t * NOUT), NOUT));
                });
            }
        });
        0
    });
    r.unwrap_or(-9)
}
