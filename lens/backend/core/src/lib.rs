//! lens_core: the Lens engine's hot loops, written to give the SAME numbers as the Python engine (backend/app/engine), bit for bit.
//!
//! Rules that keep it exact (checked by the scratchpad's fast_unit.py against the Python engine):
//!   · every formula is the Python one, in the same order of operations (f64; Rust never fuses a * b + c on its own);
//!   · Python's own semantics where they differ from Rust's: max / min keep the first argument on ties and NaN (pyf::py_max / py_min),
//!     float // float (pyf::py_floordiv), round(x, n) (pyf::py_round, correctly rounded half-even);
//!   · numpy 2 compares and subtracts a float32 price with a Python float IN FLOAT32 (NEP 50) — the stop / target checks and the
//!     re-entry at cost do the same here;
//!   · logarithms come from the same C library as Python's math.log (glibc in the image).
//! Every function is a plain C function; the caller (core.py) owns all memory. A panic never crosses the boundary (status −9).

mod bits;
mod comp;
mod cond;
mod gm;
mod gmsearch;
mod gmform;
mod ind;
mod indv;
mod kern;
mod live;
mod nat;
mod npx;
mod pf;
mod pick;
mod prem;
mod pyf;
mod rep;
mod stats;
mod sweep;
mod tpl;

pub use comp::{lc_comp, lc_comp_gen, lc_comp_lib};
pub use cond::{lc_combine, lc_term};
pub use gm::*;
pub use gmsearch::*;
pub use gmform::*;
pub use ind::*;
pub use indv::*;
pub use kern::*;
pub use live::*;
pub use nat::*;
pub use npx::*;
pub use pf::*;
pub use prem::{lc_prem_leg, lc_prem_scan};
pub use rep::*;
pub use stats::{lc_fsum, lc_np_sum, lc_row};
pub use sweep::*;
pub use tpl::*;

/// the version core.py expects (it refuses another one and keeps the Python engine)
#[no_mangle]
pub extern "C" fn lc_version() -> i32 {
    35
}

/// Python's round(x, n) — exposed for the tests
#[no_mangle]
pub extern "C" fn lc_round(x: f64, n: i32) -> f64 {
    pyf::py_round(x, n)
}

/// the engine's on_tick — exposed for the tests
#[no_mangle]
pub extern "C" fn lc_on_tick(level: f64, d: i32) -> f64 {
    pyf::on_tick(level, d)
}

/// Python's float floor division — exposed for the tests
#[no_mangle]
pub extern "C" fn lc_floordiv(a: f64, b: f64) -> f64 {
    pyf::py_floordiv(a, b)
}
