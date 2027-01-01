//! Lens Live — the two-vendor feed's calculations (owner 2026-12-10: "Rust first; Python only where it is the only way").
//!
//!   · lc_dhan_decode: Dhan's binary feed (docs.dhanhq.co v2 live-market-feed, little-endian). Header 8 bytes: response code u8, message
//!     length i16, exchange segment u8, security id i32. Ticker 2 (ltp f32@8, ltt i32@12) · Quote 4 (ltp@8, ltq i16@12, ltt@14, volume
//!     i32@22) · OI 5 (oi i32@8) · Prev close 6 (close f32@8, oi i32@12) · Full 8 (ltp@8, ltt@14, volume@22, oi@34, 162 bytes) ·
//!     Disconnect 50 (code i16@8). Index 1 has no published layout: read as a ticker (ltp f32@8, ltt i32@12), its length from the header.
//!     → rows of 8 numbers: code, segment, security id, ltp, ltt, volume, oi, extra (prev close / disconnect code).
//!   · 2027-01-01: a third vendor, Upstox (source 3; protobuf, lc_upstox_decode). The backups are taken in order: the next one only while
//!     every vendor before it is silent on that instrument. With two vendors every number is as before.
//!   · Bars: per instrument and source (0 Fyers, 1 Dhan, 2 merged, 3 Upstox) the running minute's bar (open, high, low, close, volume, OI, ticks);
//!     a tick in a later minute closes the bar into a queue Python drains. The merged source takes every tick whose exchange time is not
//!     older than the merged stream's last one (the freshest wins; Fyers is passed first, so on an equal time Fyers' price stands first and a
//!     same-second Dhan tick then updates it). Volume = the day's cumulative volume at the minute's end − at the previous minute's end.
//!   · Stats per source: ticks, trades (the last-trade time moved), arrival delay (receive − last-trade time, on trades) as a histogram of
//!     100 ms steps, and instruments silent for a while although the other source ticked them.
//!   · 2026-12-11 (owner: "use one broker for the data, the other just for the backup"): the merged stream is the PRIMARY vendor's; the
//!     backup's tick is taken for an instrument only when the primary has not ticked it for `failover_ms` (per instrument, so a vendor that
//!     drops some symbols is covered too). Never older than the merged stream's last exchange time. When the merged source switches, the
//!     minute's volume so far is kept (`vadd`) and the new vendor's count goes on from its own last cumulative (never one vendor's minus the other's).
//!   · The stop watcher (owner 2026-12-11: "TP, TSL and SL live, tick based"): open legs (per group = a deployment) on instruments; every
//!     merged tick of a watched instrument moves the trailing stop on the price (sim.Run.trail's arithmetic, Python's float rules), then checks
//!     the stop loss / take profit — compared in float32 as the backtest does (numpy 2: a float32 price against a Python float). Events are
//!     drained by Python and replayed into the backtest's own minute engine.
use crate::pyf::{on_tick_t, py_floordiv, py_max};
use std::slice;

const ROW: usize = 8;
const BAR: usize = 10; // inst, src, minute, o, h, l, c, vol, oi, ticks
const SRCS: usize = 4; // 0 Fyers, 1 Dhan, 2 merged, 3 Upstox
const MERGED: usize = 2;
const VENDORS: [usize; 3] = [0, 1, 3]; // (the merged stream keeps its number 2: every reader of it is as before)
const HIST: usize = 600; // 0 … 60 s in 100 ms steps
pub const LW_IN: usize = 15; // a watched leg in: key, inst, dir, entry, sl, tp, tx, ty, p1, p2, sl0, best, trails, tick, tmin
pub const LW_EV: usize = 10; // an event out: group, key, kind (1 trail moved, 2 stop, 4 take profit), ts, price, sl, best, trails, minute, recv ms

#[derive(Clone, Copy)]
struct WLeg {
    group: f64,
    key: f64,
    inst: usize,
    d: i32,
    e: f64,
    sl: f64, // NaN = none
    tp: f64,
    tx: f64, // NaN = no trailing
    ty: f64,
    p1: f64, // NaN = no book profit
    p2: f64,
    sl0: f64,
    best: f64,
    trails: f64,
    tick: f64,
    tmin: i64, // the IST minute the trail last counted a move (one a minute, as the backtest's minute steps)
    live: bool,
}

fn is_vendor(src: i32) -> bool {
    src >= 0 && VENDORS.contains(&(src as usize))
}

// ── Upstox's feed V3 (2027-01-01): protobuf FeedResponse {type 1, feeds 2 map<key, Feed>, currentTs 3, marketInfo 4}; Feed {ltpc 1 | fullFeed 2
// {marketFF 1 | indexFF 2} | firstLevelWithGreeks 3}; LTPC {ltp 1, ltt 2 ms}; market: vtt 6, oi 7; greeks: vtt 4, oi 5 ──
struct Pb<'a> {
    b: &'a [u8],
    p: usize,
}
enum Pv<'a> {
    Int(u64),
    F64(f64),
    Len(usize, &'a [u8]), // (where it starts in its parent, the bytes)
    Skip,
}
impl<'a> Pb<'a> {
    fn varint(&mut self) -> Option<u64> {
        let (mut v, mut sh) = (0u64, 0u32);
        loop {
            let c = *self.b.get(self.p)?;
            self.p += 1;
            if sh >= 64 {
                return None;
            }
            v |= ((c & 0x7f) as u64) << sh;
            if c & 0x80 == 0 {
                return Some(v);
            }
            sh += 7;
        }
    }
    /// the next field: Some(Ok((number, value))), None at the end, Some(Err) when the bytes are broken
    fn next(&mut self) -> Option<Result<(u64, Pv<'a>), ()>> {
        if self.p >= self.b.len() {
            return None;
        }
        Some(self.field().ok_or(()))
    }
    fn field(&mut self) -> Option<(u64, Pv<'a>)> {
        let k = self.varint()?;
        let no = k >> 3;
        if no == 0 {
            return None;
        }
        let v = match k & 7 {
            0 => Pv::Int(self.varint()?),
            1 => {
                let e = self.p.checked_add(8)?;
                let x = self.b.get(self.p..e)?;
                self.p = e;
                Pv::F64(f64::from_le_bytes(x.try_into().ok()?))
            }
            2 => {
                let n = usize::try_from(self.varint()?).ok()?;
                let e = self.p.checked_add(n)?;
                let x = self.b.get(self.p..e)?;
                let at = self.p;
                self.p = e;
                Pv::Len(at, x)
            }
            5 => {
                let e = self.p.checked_add(4)?;
                self.b.get(self.p..e)?;
                self.p = e;
                Pv::Skip
            }
            _ => return None,
        };
        Some((no, v))
    }
}

/// LTPC → (ltp, ltt ms); a price that is absent (0) is NaN
fn up_ltpc(b: &[u8]) -> Result<(f64, f64), ()> {
    let (mut ltp, mut ltt) = (f64::NAN, 0.0);
    let mut r = Pb { b, p: 0 };
    while let Some(f) = r.next() {
        match f? {
            (1, Pv::F64(v)) => ltp = if v > 0.0 { v } else { f64::NAN },
            (2, Pv::Int(v)) => ltt = (v as i64) as f64,
            _ => {}
        }
    }
    Ok((ltp, ltt))
}

/// a message holding an LTPC at 1 and (vtt_no, oi_no) → (ltp, ltt, volume today, oi); an absent volume / OI is NaN
fn up_body(b: &[u8], vtt_no: u64, oi_no: u64) -> Result<(f64, f64, f64, f64), ()> {
    let (mut ltp, mut ltt, mut vtt, mut oi) = (f64::NAN, 0.0, f64::NAN, f64::NAN);
    let mut r = Pb { b, p: 0 };
    while let Some(f) = r.next() {
        match f? {
            (1, Pv::Len(_, x)) => (ltp, ltt) = up_ltpc(x)?,
            (n, Pv::Int(v)) if n == vtt_no => vtt = (v as i64) as f64,
            (n, Pv::F64(v)) if n == oi_no => oi = v,
            _ => {}
        }
    }
    Ok((ltp, ltt, vtt, oi))
}

/// Feed → (ltp, ltt, volume, oi, kind: 0 price only, 1 market, 2 index, 3 with Greeks, −1 empty)
fn up_feed(b: &[u8]) -> Result<[f64; 5], ()> {
    let mut o = [f64::NAN, 0.0, f64::NAN, f64::NAN, -1.0];
    let mut r = Pb { b, p: 0 };
    while let Some(f) = r.next() {
        match f? {
            (1, Pv::Len(_, x)) => {
                let (p, t) = up_ltpc(x)?;
                o = [p, t, f64::NAN, f64::NAN, 0.0];
            }
            (2, Pv::Len(_, x)) => {
                let mut q = Pb { b: x, p: 0 };
                while let Some(g) = q.next() {
                    match g? {
                        (1, Pv::Len(_, y)) => {
                            let (p, t, v, i) = up_body(y, 6, 7)?;
                            o = [p, t, v, i, 1.0];
                        }
                        (2, Pv::Len(_, y)) => {
                            let (p, t, _, _) = up_body(y, u64::MAX, u64::MAX)?;
                            o = [p, t, f64::NAN, f64::NAN, 2.0];
                        }
                        _ => {}
                    }
                }
            }
            (3, Pv::Len(_, x)) => {
                let (p, t, v, i) = up_body(x, 4, 5)?;
                o = [p, t, v, i, 3.0];
            }
            _ => {}
        }
    }
    Ok(o)
}

fn up_all(b: &[u8], o: &mut [f64], cap: usize) -> Result<usize, ()> {
    let (mut n, mut typ, mut now) = (1usize, 0.0, 0.0); // (row 0 = the message itself)
    let mut r = Pb { b, p: 0 };
    while let Some(f) = r.next() {
        match f? {
            (1, Pv::Int(v)) => typ = v as f64,
            (3, Pv::Int(v)) => now = (v as i64) as f64,
            (2, Pv::Len(at, x)) => {
                let (mut key, mut feed) = ((0usize, 0usize), [f64::NAN, 0.0, f64::NAN, f64::NAN, -1.0]);
                let mut q = Pb { b: x, p: 0 };
                while let Some(g) = q.next() {
                    match g? {
                        (1, Pv::Len(k, y)) => key = (at + k, y.len()),
                        (2, Pv::Len(_, y)) => feed = up_feed(y)?,
                        _ => {}
                    }
                }
                if n >= cap {
                    return Err(()); // (more instruments than the bytes can hold)
                }
                o[n * ROW..n * ROW + ROW].copy_from_slice(&[key.0 as f64, key.1 as f64, feed[0], feed[1], feed[2], feed[3], feed[4], 0.0]);
                n += 1;
            }
            _ => {}
        }
    }
    o[..ROW].copy_from_slice(&[typ, now, (n - 1) as f64, 0.0, 0.0, 0.0, 0.0, 0.0]);
    Ok(n)
}

/// one message of Upstox's feed → rows of 8 numbers: row 0 = type (0 first, 1 live, 2 market info), its time (ms), instruments; then per
/// instrument: where its key starts in the message, the key's length, ltp, last trade (ms), volume today, oi, kind → rows (−1 bad pointers,
/// −2 a broken message: nothing of it is used)
#[no_mangle]
pub unsafe extern "C" fn lc_upstox_decode(buf: *const u8, len: i64, out: *mut f64, cap: i64) -> i64 {
    if buf.is_null() || out.is_null() || len < 0 || cap < 1 {
        return -1;
    }
    let b = slice::from_raw_parts(buf, len as usize);
    let o = slice::from_raw_parts_mut(out, cap as usize * ROW);
    match up_all(b, o, cap as usize) {
        Ok(n) => n as i64,
        Err(()) => -2,
    }
}

fn rd_i16(b: &[u8], p: usize) -> i16 {
    i16::from_le_bytes([b[p], b[p + 1]])
}
fn rd_i32(b: &[u8], p: usize) -> i32 {
    i32::from_le_bytes([b[p], b[p + 1], b[p + 2], b[p + 3]])
}
fn rd_f32(b: &[u8], p: usize) -> f32 {
    f32::from_le_bytes([b[p], b[p + 1], b[p + 2], b[p + 3]])
}

fn known_len(code: u8) -> usize {
    match code {
        2 => 16,
        4 => 50,
        5 => 12,
        6 => 16,
        8 => 162,
        50 => 10,
        _ => 0,
    }
}

/// decode a buffer of Dhan packets → rows (8 f64 each); returns the number of rows (−1 = bad pointers)
#[no_mangle]
pub unsafe extern "C" fn lc_dhan_decode(buf: *const u8, len: i64, out: *mut f64, cap: i64) -> i64 {
    if buf.is_null() || out.is_null() || len < 0 || cap < 0 {
        return -1;
    }
    let b = slice::from_raw_parts(buf, len as usize);
    let o = slice::from_raw_parts_mut(out, (cap as usize) * ROW);
    let (mut p, mut n) = (0usize, 0usize);
    while p + 8 <= b.len() && n < cap as usize {
        let code = b[p];
        let mlen = rd_i16(b, p + 1).max(0) as usize;
        let size = match known_len(code) {
            0 => mlen,
            k => k,
        };
        if size < 8 || p + size > b.len() {
            break;
        }
        let seg = b[p + 3] as f64;
        let sid = rd_i32(b, p + 4) as f64;
        let nan = f64::NAN;
        let (ltp, ltt, vol, oi, extra) = match code {
            2 => (rd_f32(b, p + 8) as f64, rd_i32(b, p + 12) as f64, nan, nan, nan),
            4 => (rd_f32(b, p + 8) as f64, rd_i32(b, p + 14) as f64, rd_i32(b, p + 22) as f64, nan, nan),
            5 => (nan, nan, nan, rd_i32(b, p + 8) as f64, nan),
            6 => (nan, nan, nan, rd_i32(b, p + 12) as f64, rd_f32(b, p + 8) as f64),
            8 => (rd_f32(b, p + 8) as f64, rd_i32(b, p + 14) as f64, rd_i32(b, p + 22) as f64, rd_i32(b, p + 34) as f64, nan),
            50 => (nan, nan, nan, nan, rd_i16(b, p + 8) as f64),
            1 if size >= 16 => (rd_f32(b, p + 8) as f64, rd_i32(b, p + 12) as f64, nan, nan, nan),
            _ => (nan, nan, nan, nan, nan),
        };
        let r = &mut o[n * ROW..n * ROW + ROW];
        r.copy_from_slice(&[code as f64, seg, sid, ltp, ltt, vol, oi, extra]);
        n += 1;
        p += size;
    }
    n as i64
}

#[derive(Clone, Copy)]
struct Cur {
    minute: i64, // IST minute number (epoch minutes + 330), −1 = none yet
    o: f64,
    h: f64,
    l: f64,
    c: f64,
    cum_start: f64, // the day's cumulative volume at the previous minute's end (NaN = unknown)
    cum_last: f64,
    oi: f64,
    ticks: f64,
    vadd: f64, // volume of this minute counted from another vendor before the merged stream switched
}

impl Cur {
    fn empty() -> Cur {
        Cur { minute: -1, o: f64::NAN, h: f64::NAN, l: f64::NAN, c: f64::NAN, cum_start: f64::NAN, cum_last: f64::NAN, oi: f64::NAN, ticks: 0.0, vadd: 0.0 }
    }
    fn vol(&self) -> f64 {
        let v = if self.cum_last.is_nan() || self.cum_start.is_nan() { f64::NAN } else { (self.cum_last - self.cum_start).max(0.0) };
        if self.vadd > 0.0 {
            if v.is_nan() { self.vadd } else { v + self.vadd }
        } else {
            v
        }
    }
}

pub struct Bars {
    n: usize,
    cur: Vec<Cur>,          // [src * n + inst]
    last_ts: Vec<i64>,      // last exchange time seen, per [src * n + inst]
    last_ltt: Vec<i64>,     // last trade time, per source/inst (trades = changes)
    last_ltp: Vec<f64>,
    last_recv: Vec<i64>,    // ms
    done: Vec<f64>,         // finished bars, BAR numbers each
    ticks: [u64; SRCS],
    trades: [u64; SRCS],
    hist: Vec<u64>,         // [src * HIST + bucket]
    primary: usize,         // the vendor whose ticks make the merged stream (0 Fyers, 1 Dhan, 3 Upstox)
    order: [usize; 3],      // the vendors, the primary first: a later one's tick is taken only while every earlier one is silent
    cover: Vec<bool>,       // [src * n + inst]: does the vendor follow this instrument? (one it does not follow is never "silent")
    failover_ms: i64,       // the backup's tick is taken after the primary was silent this long on the instrument
    msrc: Vec<u8>,          // per instrument: the vendor of the merged stream's last tick (255 = none yet)
    first: Vec<i64>,        // per instrument: the IST minute number of today's session open (−1 unknown)
    wl: Vec<WLeg>,          // the stop watcher's legs
    wby: Vec<Vec<u32>>,     // per instrument: its watched legs
    wev: Vec<f64>,          // events not drained yet, LW_EV numbers each
}

fn finish(bars: &mut Bars, k: usize, src: usize, inst: usize) {
    let c = bars.cur[k];
    if c.minute < 0 || c.ticks == 0.0 {
        return;
    }
    let vol = c.vol();
    bars.done.extend_from_slice(&[inst as f64, src as f64, c.minute as f64, c.o, c.h, c.l, c.c, vol, c.oi, c.ticks]);
}

/// the trailing stop after a price p (sim.Run.trail with the price as the minute's favourable extreme) → moved?
fn w_trail(l: &mut WLeg, p: f64) -> bool {
    if l.tx.is_nan() || !(l.e > 0.0) {
        return false;
    }
    let d = l.d as f64;
    let b = py_max(l.best, d * (p - l.e) / l.e * 100.0);
    l.best = b;
    let new = if !l.p1.is_nan() {
        if b < l.p1 {
            return false;
        }
        let k = py_floordiv(b - l.p1, l.tx).trunc();
        l.e * (1.0 + d * l.p2 / 100.0) + (d * k) * l.ty / 100.0 * l.e
    } else {
        let steps = py_floordiv(b, l.tx).trunc();
        if steps <= 0.0 || l.sl0.is_nan() {
            return false;
        }
        l.sl0 + (d * steps) * l.ty / 100.0 * l.e
    };
    let new = on_tick_t(new, l.d, l.tick);
    if l.sl.is_nan() || d * (new - l.sl) > 1e-9 {
        l.sl = new;
        return true;
    }
    false
}

/// the stop loss / take profit against a price, in float32 (the backtest's comparison) → 0 none, 2 stop, 4 take profit
fn w_hit(l: &WLeg, p: f64) -> i32 {
    let p32 = p as f32;
    if !l.sl.is_nan() && (if l.d == 1 { p32 <= l.sl as f32 } else { p32 >= l.sl as f32 }) {
        return 2;
    }
    if !l.tp.is_nan() && (if l.d == 1 { p32 >= l.tp as f32 } else { p32 <= l.tp as f32 }) {
        return 4;
    }
    0
}

fn w_event(bars: &mut Bars, j: usize, kind: i32, ts: i64, price: f64, recv: i64) {
    let l = bars.wl[j];
    let m = (ts + 19800).div_euclid(60);
    bars.wev.extend_from_slice(&[l.group, l.key, kind as f64, ts as f64, price, l.sl, l.best, l.trails, m as f64, recv as f64]);
}

/// one merged tick of instrument i through its watched legs
fn w_tick(bars: &mut Bars, i: usize, ts: i64, p: f64, recv: i64) {
    if i >= bars.wby.len() || bars.wby[i].is_empty() || p.is_nan() || p <= 0.0 {
        return;
    }
    let m = (ts + 19800).div_euclid(60);
    let ids = bars.wby[i].clone();
    for &j in &ids {
        let j = j as usize;
        if !bars.wl[j].live {
            continue;
        }
        let mut l = bars.wl[j];
        if w_trail(&mut l, p) {
            if m > l.tmin {
                l.trails += 1.0;
                l.tmin = m;
            }
            bars.wl[j] = l;
            w_event(bars, j, 1, ts, l.sl, recv);
        } else {
            bars.wl[j] = l; // (best may have moved)
        }
        let hit = w_hit(&bars.wl[j], p);
        if hit != 0 {
            bars.wl[j].live = false;
            w_event(bars, j, hit, ts, p, recv);
        }
    }
}

fn feed(bars: &mut Bars, src: usize, inst: usize, ts: i64, ltp: f64, cum: f64, oi: f64) {
    let k = src * bars.n + inst;
    let m = (ts + 19800).div_euclid(60);
    let mut c = bars.cur[k];
    if c.minute >= 0 && m > c.minute {
        finish(bars, k, src, inst);
        let carry_cum = if c.cum_last.is_nan() { c.cum_start } else { c.cum_last };
        let carry_oi = c.oi;
        c = Cur::empty();
        c.cum_start = carry_cum;
        c.oi = carry_oi;
    }
    if c.minute < 0 || m > c.minute {
        c.minute = m;
    }
    if m < c.minute {
        // a late tick of a closed minute: only the running values (OI / cumulative volume) are kept
        if !oi.is_nan() {
            c.oi = oi;
        }
        bars.cur[k] = c;
        return;
    }
    if !ltp.is_nan() && ltp > 0.0 {
        if c.o.is_nan() {
            c.o = ltp;
            c.h = ltp;
            c.l = ltp;
        }
        if ltp > c.h {
            c.h = ltp;
        }
        if ltp < c.l {
            c.l = ltp;
        }
        c.c = ltp;
        c.ticks += 1.0;
    }
    if !cum.is_nan() {
        if c.cum_start.is_nan() {
            // the first cumulative seen today: this minute's volume counts from here — in the session's first minute from 0 (the exchange's
            // day count starts there; 11 Dec 2026: the 09:15 bar's volume was lost and a futures VWAP read NaN on its first candle)
            c.cum_start = if inst < bars.first.len() && m == bars.first[inst] { 0.0 } else { cum };
        }
        if c.cum_last.is_nan() || cum >= c.cum_last {
            c.cum_last = cum;
        }
    }
    if !oi.is_nan() {
        c.oi = oi;
    }
    bars.cur[k] = c;
}

#[no_mangle]
pub extern "C" fn lc_bars_new(n_inst: i64) -> *mut Bars {
    let n = n_inst.max(1) as usize;
    let b = Bars {
        n,
        cur: vec![Cur::empty(); SRCS * n],
        last_ts: vec![i64::MIN; SRCS * n],
        last_ltt: vec![i64::MIN; SRCS * n],
        last_ltp: vec![f64::NAN; SRCS * n],
        last_recv: vec![0; SRCS * n],
        done: Vec::new(),
        ticks: [0; SRCS],
        trades: [0; SRCS],
        hist: vec![0; SRCS * HIST],
        primary: 0,
        order: VENDORS,
        cover: vec![true; SRCS * n],
        failover_ms: 3000,
        msrc: vec![255; n],
        first: vec![-1; n],
        wl: Vec::new(),
        wby: vec![Vec::new(); n],
        wev: Vec::new(),
    };
    Box::into_raw(Box::new(b))
}

/// each instrument's session open today (IST minute numbers, n = the instruments) → how many were set
#[no_mangle]
pub unsafe extern "C" fn lc_bars_first(h: *mut Bars, n: i64, mins: *const i64) -> i64 {
    if h.is_null() || mins.is_null() || n < 0 {
        return -1;
    }
    let bars = &mut *h;
    let k = (n as usize).min(bars.n);
    bars.first[..k].copy_from_slice(&slice::from_raw_parts(mins, k));
    k as i64
}

/// which instruments a vendor follows (n bytes, 0 = not) → how many were set (Upstox's limits are smaller than the day's list)
#[no_mangle]
pub unsafe extern "C" fn lc_bars_cover(h: *mut Bars, src: i32, n: i64, on: *const u8) -> i64 {
    if h.is_null() || on.is_null() || n < 0 || !is_vendor(src) {
        return -1;
    }
    let bars = &mut *h;
    let k = (n as usize).min(bars.n);
    let (at, m) = (src as usize * bars.n, slice::from_raw_parts(on, k));
    for i in 0..k {
        bars.cover[at + i] = m[i] != 0;
    }
    k as i64
}

/// a setting: 0 = the primary vendor (0 Fyers, 1 Dhan, 3 Upstox), 1 = the failover time (ms) → the value now
#[no_mangle]
pub unsafe extern "C" fn lc_bars_set(h: *mut Bars, key: i32, val: i64) -> i64 {
    if h.is_null() {
        return -1;
    }
    let bars = &mut *h;
    match key {
        0 => {
            if (0..SRCS as i64).contains(&val) && is_vendor(val as i32) {
                bars.primary = val as usize;
                bars.order[0] = bars.primary;
                let mut k = 1;
                for v in VENDORS {
                    if v != bars.primary {
                        bars.order[k] = v;
                        k += 1;
                    }
                }
            }
            bars.primary as i64
        }
        1 => {
            if val >= 0 {
                bars.failover_ms = val;
            }
            bars.failover_ms
        }
        _ => -1,
    }
}

/// the stop watcher: replace every leg of `group` (a deployment) with these n rows (LW_IN numbers each; n = 0 removes them). Each new leg is
/// checked at once against the merged stream's last price (a restart, or ticks that came while it was off). → legs watched in all
#[no_mangle]
pub unsafe extern "C" fn lc_watch_put(h: *mut Bars, group: f64, n: i64, rows: *const f64) -> i64 {
    if h.is_null() || n < 0 || (n > 0 && rows.is_null()) {
        return -1;
    }
    let bars = &mut *h;
    bars.wl.retain(|l| l.group != group);
    let r = if n > 0 { slice::from_raw_parts(rows, n as usize * LW_IN) } else { &[][..] };
    let first_new = bars.wl.len();
    for k in 0..n as usize {
        let x = &r[k * LW_IN..k * LW_IN + LW_IN];
        let inst = x[1];
        if !(inst >= 0.0) || inst as usize >= bars.n {
            continue;
        }
        bars.wl.push(WLeg { group, key: x[0], inst: inst as usize, d: if x[2] < 0.0 { -1 } else { 1 }, e: x[3], sl: x[4], tp: x[5], tx: x[6],
                            ty: x[7], p1: x[8], p2: x[9], sl0: x[10], best: x[11], trails: x[12], tick: x[13], tmin: x[14] as i64, live: true });
    }
    for v in bars.wby.iter_mut() {
        v.clear();
    }
    for (j, l) in bars.wl.iter().enumerate() {
        bars.wby[l.inst].push(j as u32);
    }
    for j in first_new..bars.wl.len() {
        let i = bars.wl[j].inst;
        let km = MERGED * bars.n + i;
        let p = bars.last_ltp[km];
        if !p.is_nan() && p > 0.0 {
            let hit = w_hit(&bars.wl[j], p);
            if hit != 0 {
                bars.wl[j].live = false;
                let (ts, recv) = (bars.last_ts[km], bars.last_recv[km]);
                w_event(bars, j, hit, ts, p, recv);
            }
        }
    }
    bars.wl.len() as i64
}

/// the watcher's events since the last drain (LW_EV numbers each) → how many were copied
#[no_mangle]
pub unsafe extern "C" fn lc_watch_drain(h: *mut Bars, out: *mut f64, cap: i64) -> i64 {
    if h.is_null() || out.is_null() || cap <= 0 {
        return 0;
    }
    let bars = &mut *h;
    let k = (bars.wev.len() / LW_EV).min(cap as usize);
    slice::from_raw_parts_mut(out, k * LW_EV).copy_from_slice(&bars.wev[..k * LW_EV]);
    bars.wev.drain(..k * LW_EV);
    k as i64
}

/// every watched leg now: [group, key, sl, best, trails, live] × n (cap rows) → rows written
#[no_mangle]
pub unsafe extern "C" fn lc_watch_state(h: *mut Bars, out: *mut f64, cap: i64) -> i64 {
    if h.is_null() || out.is_null() || cap <= 0 {
        return 0;
    }
    let bars = &*h;
    let k = bars.wl.len().min(cap as usize);
    let o = slice::from_raw_parts_mut(out, k * 6);
    for (j, l) in bars.wl.iter().take(k).enumerate() {
        o[j * 6..j * 6 + 6].copy_from_slice(&[l.group, l.key, l.sl, l.best, l.trails, if l.live { 1.0 } else { 0.0 }]);
    }
    k as i64
}

#[no_mangle]
pub unsafe extern "C" fn lc_bars_free(h: *mut Bars) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

/// a batch of ticks of one source (0 Fyers, 1 Dhan, 3 Upstox): inst, exchange time (s), last trade time (s; 0 = unknown), ltp, the day's
/// cumulative volume (NaN unknown), oi (NaN unknown), receive time (ms) → ticks taken
#[no_mangle]
pub unsafe extern "C" fn lc_bars_tick(h: *mut Bars, src: i32, n: i64, inst: *const i32, ts: *const i64, ltt: *const i64, ltp: *const f64,
                                      cum: *const f64, oi: *const f64, recv: *const i64) -> i64 {
    if h.is_null() || !is_vendor(src) || n <= 0 {
        return 0;
    }
    let bars = &mut *h;
    let (s, nn) = (src as usize, n as usize);
    let (inst, ts, ltt, ltp, cum, oi, recv) = (slice::from_raw_parts(inst, nn), slice::from_raw_parts(ts, nn), slice::from_raw_parts(ltt, nn),
                                               slice::from_raw_parts(ltp, nn), slice::from_raw_parts(cum, nn), slice::from_raw_parts(oi, nn),
                                               slice::from_raw_parts(recv, nn));
    let mut took = 0;
    for j in 0..nn {
        let i = inst[j];
        if i < 0 || i as usize >= bars.n {
            continue;
        }
        let i = i as usize;
        let k = s * bars.n + i;
        bars.ticks[s] += 1;
        if ltt[j] > 0 && ltt[j] != bars.last_ltt[k] {
            if bars.last_ltt[k] != i64::MIN {
                bars.trades[s] += 1;
                let d = recv[j] - ltt[j] * 1000;
                let b = (d.max(0) / 100).min(HIST as i64 - 1) as usize;
                bars.hist[s * HIST + b] += 1;
            }
            bars.last_ltt[k] = ltt[j];
        }
        let prev_cum = {
            let c = bars.cur[k];
            if c.cum_last.is_nan() { c.cum_start } else { c.cum_last }
        };
        feed(bars, s, i, ts[j], ltp[j], cum[j], oi[j]);
        if ts[j] >= bars.last_ts[k] {
            bars.last_ts[k] = ts[j];
        }
        if !ltp[j].is_nan() && ltp[j] > 0.0 {
            bars.last_ltp[k] = ltp[j];
        }
        bars.last_recv[k] = recv[j];
        // the merged stream: the primary vendor's ticks; the backup's only while the primary has been silent on this instrument for
        // failover_ms (by arrival) — never older than the merged stream's last exchange time
        let km = MERGED * bars.n + i;
        let take = ts[j] >= bars.last_ts[km]
            && bars.order.iter().take_while(|v| **v != s).all(|v| {
                let r = bars.last_recv[*v * bars.n + i];
                r == 0 || recv[j] - r > bars.failover_ms
            });
        if take {
            if bars.msrc[i] != s as u8 {
                // another vendor now: keep this minute's volume so far; the new vendor's count goes on from its OWN last cumulative
                // (two vendors' counts are never subtracted from each other)
                let c = &mut bars.cur[km];
                if bars.msrc[i] != 255 {
                    let v = if c.cum_last.is_nan() || c.cum_start.is_nan() { 0.0 } else { (c.cum_last - c.cum_start).max(0.0) };
                    c.vadd += v;
                }
                c.cum_start = prev_cum;
                c.cum_last = f64::NAN;
                bars.msrc[i] = s as u8;
            }
            bars.ticks[MERGED] += 1;
            feed(bars, MERGED, i, ts[j], ltp[j], cum[j], oi[j]);
            bars.last_ts[km] = ts[j];
            if !ltp[j].is_nan() && ltp[j] > 0.0 {
                bars.last_ltp[km] = ltp[j];
                w_tick(bars, i, ts[j], ltp[j], recv[j]);
            }
            bars.last_recv[km] = recv[j];
        }
        took += 1;
    }
    took
}

/// close every running bar of a minute before `minute` (each :00, so a quiet instrument's bar is finished too)
#[no_mangle]
pub unsafe extern "C" fn lc_bars_close(h: *mut Bars, minute: i64) -> i64 {
    if h.is_null() {
        return 0;
    }
    let bars = &mut *h;
    let mut n = 0;
    for src in 0..SRCS {
        for i in 0..bars.n {
            let k = src * bars.n + i;
            let c = bars.cur[k];
            if c.minute >= 0 && c.minute < minute {
                if c.ticks > 0.0 {
                    finish(bars, k, src, i);
                    n += 1;
                }
                let mut e = Cur::empty();
                e.cum_start = if c.cum_last.is_nan() { c.cum_start } else { c.cum_last };
                e.oi = c.oi;
                e.minute = minute;
                bars.cur[k] = e;
            }
        }
    }
    n
}

/// the finished bars (BAR numbers each) → how many were copied; the copied ones are removed
#[no_mangle]
pub unsafe extern "C" fn lc_bars_drain(h: *mut Bars, out: *mut f64, cap: i64) -> i64 {
    if h.is_null() || out.is_null() || cap <= 0 {
        return 0;
    }
    let bars = &mut *h;
    let have = bars.done.len() / BAR;
    let k = have.min(cap as usize);
    let o = slice::from_raw_parts_mut(out, k * BAR);
    o.copy_from_slice(&bars.done[..k * BAR]);
    bars.done.drain(..k * BAR);
    k as i64
}

/// the running minute of every instrument for one source: [minute, o, h, l, c, vol so far, oi, ticks] × n (the :59 decision reads it)
#[no_mangle]
pub unsafe extern "C" fn lc_bars_current(h: *mut Bars, src: i32, out: *mut f64) -> i64 {
    if h.is_null() || out.is_null() || !(0..SRCS as i32).contains(&src) {
        return 0;
    }
    let bars = &*h;
    let o = slice::from_raw_parts_mut(out, bars.n * 8);
    for i in 0..bars.n {
        let c = bars.cur[src as usize * bars.n + i];
        o[i * 8..i * 8 + 8].copy_from_slice(&[c.minute as f64, c.o, c.h, c.l, c.c, c.vol(), c.oi, c.ticks]);
    }
    bars.n as i64
}

/// the last value of every instrument for one source: [ltp, exchange time s, receive ms] × n
#[no_mangle]
pub unsafe extern "C" fn lc_bars_last(h: *mut Bars, src: i32, out: *mut f64) -> i64 {
    if h.is_null() || out.is_null() || !(0..SRCS as i32).contains(&src) {
        return 0;
    }
    let bars = &*h;
    let o = slice::from_raw_parts_mut(out, bars.n * 3);
    for i in 0..bars.n {
        let k = src as usize * bars.n + i;
        let ts = if bars.last_ts[k] == i64::MIN { f64::NAN } else { bars.last_ts[k] as f64 };
        o[i * 3..i * 3 + 3].copy_from_slice(&[bars.last_ltp[k], ts, bars.last_recv[k] as f64]);
    }
    bars.n as i64
}

/// the vendor's delay histogram so far today (HIST buckets of 100 ms, 0 … 60 s) → out (HIST numbers); the minute log takes the
/// difference of two of them for that minute's own delay (2026-12-15)
#[no_mangle]
pub unsafe extern "C" fn lc_bars_hist(h: *mut Bars, src: i32, out: *mut f64) -> i64 {
    if h.is_null() || out.is_null() || !is_vendor(src) {
        return 0;
    }
    let bars = &*h;
    let s = src as usize;
    let o = slice::from_raw_parts_mut(out, HIST);
    for (k, v) in bars.hist[s * HIST..s * HIST + HIST].iter().enumerate() {
        o[k] = *v as f64;
    }
    HIST as i64
}

fn pct(h: &[u64], q: f64) -> f64 {
    let tot: u64 = h.iter().sum();
    if tot == 0 {
        return f64::NAN;
    }
    let want = (q * tot as f64).ceil() as u64;
    let mut acc = 0u64;
    for (b, &v) in h.iter().enumerate() {
        acc += v;
        if acc >= want {
            return (b as f64 + 0.5) * 100.0;
        }
    }
    (h.len() as f64) * 100.0
}

/// one source's health: [ticks, trades, delay p50 ms, delay p99 ms, instruments seen, instruments silent ≥ silent_ms while the other
/// vendor ticked them within silent_ms] (only the instruments this vendor follows)
#[no_mangle]
pub unsafe extern "C" fn lc_bars_stats(h: *mut Bars, src: i32, now_ms: i64, silent_ms: i64, out: *mut f64) -> i64 {
    if h.is_null() || out.is_null() || !is_vendor(src) {
        return 0;
    }
    let bars = &*h;
    let s = src as usize;
    let (mut seen, mut silent) = (0u64, 0u64);
    for i in 0..bars.n {
        let a = bars.last_recv[s * bars.n + i];
        let b = VENDORS.iter().filter(|v| **v != s).map(|v| bars.last_recv[*v * bars.n + i]).max().unwrap_or(0);
        if a > 0 {
            seen += 1;
        }
        if bars.cover[s * bars.n + i] && b > 0 && now_ms - b < silent_ms && (a == 0 || now_ms - a >= silent_ms) {
            silent += 1;
        }
    }
    let hs = &bars.hist[s * HIST..s * HIST + HIST];
    let o = slice::from_raw_parts_mut(out, 6);
    o.copy_from_slice(&[bars.ticks[s] as f64, bars.trades[s] as f64, pct(hs, 0.5), pct(hs, 0.99), seen as f64, silent as f64]);
    6
}
