"""Round 54 (owner 2026-11-26: "1 crore in a few minutes … it must follow the Quantman result"): a Run's legs opened by the Rust core
(core/src/pick.rs + nat.rs) instead of a Python callback per leg — what sim.Run.open_leg / pick_contract / roll do, line for line.

  · Tables — the markets of a search, built once and kept on the Market: every script a leg trades (the run's own and a pair's other),
    its days, each day's option expiries (sorted, monthly or not) and futures expiries, the option chains the legs can reach (pointers to
    the Market's own arrays, no copies), yesterday's last prices (Market.prev_last), the strike step, the lot, each expiry's trading day
  · legs(run) — one Run's legs (their rule and numbers, per case and per adjustment) for lc_run; freed after the run
  · anything it does not take returns None and the Run keeps the Python callback; a chain the tables do not hold stops the Rust run
    (status −5) and core.py runs it again through Python — never a different answer. LENS_NATIVE=0 switches it off.
"""
import ctypes as C
import os
import weakref
from bisect import bisect_right
from datetime import date

import numpy as np

from . import core

WHICH = {"current_week": 0, "next_week": 1, "current_month": 2, "next_month": 3}
BY = {"atm": 0, "itm": 1, "otm": 2, "premium": 3, "ind": 4}
SIDE = {"below": 1, "above": 2}                    # anything else: nearest (sim.by_premium)
NOT_HELD = -2
UNKNOWN = 2 ** 31 - 1                              # an indicator's expiry no day of the market has
ON = os.environ.get("LENS_NATIVE", "1") != "0"
EXTRA_MAX = float(os.environ.get("LENS_NATIVE_GB", "2.5")) * 1e9   # chains held beyond the search's own (a pair's other script)
_SIG = False


def _sigs():
    global _SIG
    if _SIG:
        return
    L = core.LIB
    p, z, d, i = C.c_void_p, C.c_size_t, C.c_double, C.c_int
    L.lc_mkts_new.argtypes, L.lc_mkts_new.restype = [], p
    L.lc_mkts_free.argtypes, L.lc_mkts_free.restype = [p], None
    L.lc_mkts_add.argtypes, L.lc_mkts_add.restype = [p, z, d, p, p, p, z, d, p, z], i
    L.lc_mkts_chain.argtypes, L.lc_mkts_chain.restype = [p, z, p, z, p, z, z, z, z, p], i
    L.lc_mkts_day.argtypes, L.lc_mkts_day.restype = [p, z, z, p, p, p, i, i, i], None
    L.lc_nat_new.argtypes, L.lc_nat_new.restype = [p, i], p
    L.lc_nat_free.argtypes, L.lc_nat_free.restype = [p], None
    L.lc_nat_leg.argtypes, L.lc_nat_leg.restype = [p, p, z, p, p], i
    L.lc_nat_case.argtypes, L.lc_nat_case.restype = [p, p, z], None
    L.lc_nat_adj.argtypes, L.lc_nat_adj.restype = [p, p, z], None
    L.lc_pick.argtypes, L.lc_pick.restype = [p, z, z, z, z, i, i, p, p], i
    L.lc_roll.argtypes, L.lc_roll.restype = [p, z, i, i, z, d, z, z], C.c_uint64
    L.lc_mkts_finite.argtypes, L.lc_mkts_finite.restype = [p, i], None
    L.lc_mkts_nm.argtypes, L.lc_mkts_nm.restype = [p, z], None
    L.lc_mkts_tick.argtypes, L.lc_mkts_tick.restype = [p, z, d, d], None
    _SIG = True


def _addr(a):
    return core._addr(a) if a is not None else None


def _legs_of(s):
    """every leg a quant can open: (case, entry legs) and each adjustment's open orders"""
    for c in s["cases"]:
        yield from c["legs"]
        for a in c.get("adjustments") or []:
            for x in a["actions"]:
                if x["do"] == "open":
                    yield x["leg"]


def _ind_kind(s, ind):
    for it in s.get("indicators") or []:
        if it.get("id") == ind:
            return (it.get("option") or {}).get("expiry")
    return None


class Tables:
    """the markets of a search for the Rust legs (one per Market and shape of need)"""

    def __init__(self, run, scripts, kinds, at_signal):
        from .optind import STEP
        _sigs()
        L = core.LIB
        self.h = L.lc_mkts_new()
        weakref.finalize(self, L.lc_mkts_free, self.h)
        L.lc_mkts_nm(self.h, int(getattr(run.mk, "N", 375)))          # the market's day (round 58: MCX 895)
        self.keep, self.sidx, self.eids, extra = [], {}, [], 0
        finite = True                                       # no price is infinite: the illiquid check may stop at a second price
        mk0 = run.mk
        days0 = mk0.days
        first, D0 = mk0.first, len(days0)
        for si, sc in enumerate(scripts):
            if sc == mk0.idx:
                m, dmap = mk0, np.arange(D0, dtype=np.int32)
                lot = run.lot
            else:
                m, dm = mk0.other(sc)
                dmap = np.ascontiguousarray(dm, dtype=np.int32)
                lot = (getattr(mk0, "lots", None) or {}).get(sc)
            names = set()
            for meta in m.meta:
                names.update((meta or {}).get("opt") or {})
                names.update((meta or {}).get("fut") or [])
            names = sorted(names)
            eid = {e: k for k, e in enumerate(names)}
            kexp = np.array([float(bisect_right(days0, x) - 1) if x <= days0[-1] else core.BIG
                             for x in (date.fromisoformat(str(e)[:10]) for e in names)] or [0.0])
            spot = np.ascontiguousarray(m.spot, dtype=np.float32)
            fut = np.ascontiguousarray(m.fut, dtype=np.float32)
            if spot is not m.spot or fut is not m.fut:
                raise core.Unsupported("market arrays")
            self.keep += [dmap, kexp, spot, fut]
            finite = finite and not np.isinf(spot).any() and not np.isinf(fut).any()
            step = STEP.get(sc) or 0
            got = L.lc_mkts_add(self.h, len(m.days), float(step), _addr(spot), _addr(fut), _addr(dmap), len(dmap), float(lot or 0.0),
                                _addr(kexp), len(names))
            if got != si:
                raise RuntimeError("native tables out of order")
            from .. import fyers as fy
            sm = fy.INDICES.get(sc) or {}
            if sm.get("tick_opt") or sm.get("tick_fut"):            # an MCX contract's own price steps (0 = 5 paise)
                L.lc_mkts_tick(self.h, si, float(sm.get("tick_opt") or 0), float(sm.get("tick_fut") or 0))
            self.sidx[sc] = si
            self.eids.append(eid)
            need = {int(dmap[di]) for di in range(first, D0) if dmap[di] >= 0}
            ks = kinds.get(sc) or ()
            for dd in range(len(m.days)):
                meta = m.meta[dd] or {"opt": {}, "fut": [], "_exps": []}
                exps = meta.get("_exps") or sorted(meta.get("opt") or {})
                want = {m.expiry(dd, w) for w in ks} if dd in need else set()
                ids, mon, chs = [], [], []
                for e in exps:
                    ids.append(eid[e])
                    mon.append(1 if meta["opt"][e].get("monthly") else 0)
                    if e in want or (dd in need and (dd, e) in m._kept):
                        held = (dd, e) in m._kept
                        strikes, arr = m.chain(dd, e)
                        if not held:
                            extra += arr.nbytes
                            if extra > EXTRA_MAX:
                                raise core.Unsupported("the option chains do not fit the memory allowed")
                        if arr.dtype != np.float32 or arr.ndim != 4 or any(x % 4 for x in arr.strides) or strikes.dtype != np.float64:
                            raise core.Unsupported("an option chain's layout")
                        strikes = np.ascontiguousarray(strikes)
                        pv = m.prev_last(dd, e, strikes) if at_signal and e in want else None
                        if pv is not None:
                            pv = np.ascontiguousarray(pv, dtype=np.float64)
                        self.keep += [strikes, arr] + ([pv] if pv is not None else [])
                        finite = finite and not np.isinf(arr).any()
                        st = [x // 4 for x in arr.strides]
                        chs.append(L.lc_mkts_chain(self.h, si, _addr(strikes), len(strikes), _addr(arr), st[0], st[1], st[2], st[3],
                                                   _addr(pv) if pv is not None else None))
                    else:
                        chs.append(NOT_HELD)
                f = meta.get("fut") or []
                a_ids = np.array(ids or [0], np.int32)
                a_mon = np.array(mon or [0], np.uint8)
                a_chs = np.array(chs or [0], np.int32)
                L.lc_mkts_day(self.h, si, len(ids), _addr(a_ids), _addr(a_mon), _addr(a_chs), len(f), eid[f[0]] if len(f) > 0 else -1,
                              eid[f[1]] if len(f) > 1 else -1)
        L.lc_mkts_finite(self.h, int(finite))


def tables(run):
    """the run's Tables (built once per Market and need), or None when the Rust legs cannot take this quant"""
    if not ON or core.LIB is None or getattr(run.mk, "_nat_off", False):
        return None
    s = run.s
    own = run.mk.idx
    scripts, kinds = [own], {}
    pos = bool(s["options"].get("positional"))
    for L in _legs_of(s):
        sc = L.get("script") or own
        if sc not in scripts:
            scripts.append(sc)
        if L["segment"] != "option":
            continue
        st = L.get("strike") or {}
        if st.get("by") not in BY:
            return None
        k = _ind_kind(s, st.get("ind")) if st.get("by") == "ind" else L.get("expiry")
        if k not in WHICH:
            return None
        ks = kinds.setdefault(sc, set())
        ks.update(WHICH if pos else (k,))                   # a held leg keeps its expiry: every kind's chains, later days too
    key = (tuple(scripts), tuple(sorted((a, tuple(sorted(b))) for a, b in kinds.items())), bool(run.at_signal), run.lot,
           tuple(sorted((getattr(run.mk, "lots", None) or {}).items())))
    cache = run.mk.__dict__.setdefault("_nat", {})
    if key not in cache:
        try:
            cache[key] = Tables(run, scripts, kinds, bool(run.at_signal))
        except core.Unsupported:
            cache[key] = None
    return cache[key]


class Legs:
    """one Run's legs for lc_run (h), freed with free()"""

    def __init__(self, run, tb):
        L = core.LIB
        self.tb, self.keep = tb, []
        self.specs, self.cases = [], []                   # (each leg's numbers, ind_e, ind_k) · per case (entry legs, [adjustment orders])
        self.h = L.lc_nat_new(tb.h, int(bool(run.s["options"].get("positional"))))
        own = run.mk.idx
        try:
            for c in run.s["cases"]:
                ids = np.array([self._leg(run, x, own) for x in c["legs"]] or [0], np.int64)
                self.keep.append(ids)
                L.lc_nat_case(self.h, _addr(ids), len(c["legs"]))
                adj = []
                for a in c.get("adjustments") or []:
                    acts = np.array([self._leg(run, x["leg"], own) if x["do"] == "open" else -1 for x in a["actions"]] or [0], np.int64)
                    self.keep.append(acts)
                    L.lc_nat_adj(self.h, _addr(acts), len(a["actions"]))
                    adj.append(acts[:len(a["actions"])].tolist())
                self.cases.append((ids[:len(c["legs"])].tolist(), adj))
        except BaseException:
            self.free()
            raise

    def _leg(self, run, L_, own):
        tb = self.tb
        sc = L_.get("script") or own
        fut = L_["segment"] == "future"
        st = L_.get("strike") or {}
        by = BY.get(st.get("by"), 0) if not fut else 0
        ind_e = ind_k = None
        if not fut and by == 4:
            v = run.vals[st["ind"]]
            emap = tb.eids[tb.sidx[own]]
            ind_e = np.array([-1 if not e else emap.get(e, UNKNOWN) for e in v["_exp"]], np.int32)
            ind_k = np.ascontiguousarray(v["_k"], dtype=np.float64)
            self.keep += [ind_e, ind_k]

        def tg(t):
            return [1, 0 if t["unit"] == "pct" else 1 if t["unit"] == "pts" else 2, float(t["value"])] if t else [0, 0, 0.0]
        tr, re_ = L_.get("trail"), L_.get("reentry")
        book = tr.get("book") if tr else None
        spec = [tb.sidx[sc], int(fut), WHICH.get(L_.get("expiry"), 3 if fut else 0), 0 if L_.get("cp", "CE") == "CE" else 1, by,
                float(st.get("n") or 0), float(st.get("premium") or 0.0), SIDE.get(st.get("side"), 0), float(L_["lots"]),
                1.0 if L_["action"] == "buy" else -1.0] + tg(L_.get("sl")) + tg(L_.get("tp")) + \
            ([1, float(tr["x"]), float(tr["y"]), 1 if book else 0, float(book["p1"]) if book else 0.0, float(book["p2"]) if book else 0.0]
             if tr else [0, 0, 0, 0, 0, 0]) + \
            ([1, {"sl": 0, "tp": 1}.get(re_["after"], 2), 0 if re_["mode"] == "asap" else 1, float(re_.get("times", 0))] if re_ else [0, 0, 0, 0]) + \
            [float(L_.get("no", 1))]
        a = np.array(spec, np.float64)
        self.keep.append(a)
        self.specs.append((a, ind_e, ind_k))
        k = core.LIB.lc_nat_leg(self.h, _addr(a), len(a), _addr(ind_e), _addr(ind_k))
        if k < 0:
            raise core.Unsupported("a leg")
        return k

    def free(self):
        if self.h:
            core.LIB.lc_nat_free(self.h)
            self.h = None


def legs(run):
    """the run's legs for lc_run, or None (the Python callback opens them)"""
    tb = tables(run)
    if tb is None:
        return None
    try:
        return Legs(run, tb)
    except core.Unsupported:
        return None
