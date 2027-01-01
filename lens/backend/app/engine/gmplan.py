"""The genetic mutation's plan for the Rust engine (round 66; owner 2026-12-03: "convert the entire mutation to Rust").

Built once per search, then no Python per candidate:
  · a template quant — the owner's quant with every time-of-day condition (above / below each 15-minute time) added to each case's Entry and
    Exit (joined by AND: never true, so the template itself trades nothing) — so the Rust sweep plan (engine/sweep.py) registers every term a
    candidate may use, and every case's descriptor holds both the condition and its "a minute earlier" copy (clock fills);
  · the knobs: the owner's indicators' numbers and intervals and the legs' stop loss / trailing / target (auto.values_of, 7 round values),
    the levels of the owner's own conditions (± 6 steps of their round step);
  · the term catalogue: each own condition as it is and with above / below swapped, each time condition, and the genes (genmut.gene_pool,
    every one of them — no epochs): each gene's values turned into one byte a minute against its levels (the levels below it, equal to one,
    NaN), so "above / below level k" is read exactly;
  · the fitness settings (genmut.GenMut.fit).
A candidate (genome) = the knob vector + per case its Entry / Exit terms and joins; core/src/gm.rs runs it as a plain backtest. A genome turns
back into the quant JSON (to_quant) for the report, the final tuning and the check against the Python engine."""
import copy
import ctypes as C
import mmap
import multiprocessing as mp
import os
import time

import numpy as np

from . import auto as A, core, genestore as GS, genmut as G, optimise as O, sweep
from .cores import shut as shut_cores
from .sim import Run, has_clock, reads_legs
from .strategy import Invalid, _clock_seconds, normalize

OPS = ("above", "below")
FLIP = {"above": "below", "below": "above"}
UNIT_CLASS = {"osc": 0, "pts": 0, "side": 1, "%": 2, "×": 3, "0-1": 3}   # gmform.rs: an oscillator · a side / yes-no · a % · a ratio / position
SYM = {0: "+", 1: "-", 2: "*", 3: "/"}
SAY = {0: " + ", 1: " − ", 2: " × ", 3: " ÷ "}


def _a(x):
    return x.__array_interface__["data"][0]


def _sigs():
    L = core.LIB
    p, z, i64, d, i = C.c_void_p, C.c_size_t, C.c_int64, C.c_double, C.c_int
    L.lc_gm_setup.argtypes, L.lc_gm_setup.restype = [p, p, z, p, z, z], i
    if hasattr(L, "lc_gm_mix"):
        L.lc_gm_mix.argtypes, L.lc_gm_mix.restype = [p, z, z, z, p, z], i
    L.lc_gm_new.argtypes, L.lc_gm_new.restype = [p, p, z, i, p, z, i64, d, d, z, p, z, z, d], p
    L.lc_gm_free.argtypes, L.lc_gm_free.restype = [p], None
    if hasattr(L, "lc_gm_targets"):
        L.lc_gm_targets.argtypes, L.lc_gm_targets.restype = [p, d, d], i
    if hasattr(L, "lc_gm_must"):
        L.lc_gm_must.argtypes, L.lc_gm_must.restype = [p, p, z], i
    L.lc_gm_cap.argtypes, L.lc_gm_cap.restype = [p, C.c_double], None
    if hasattr(L, "lc_gm_strong"):
        L.lc_gm_strong.argtypes, L.lc_gm_strong.restype = [p, p, z], i
    L.lc_gm_eval.argtypes, L.lc_gm_eval.restype = [p, p, p, z, z, p, p, p], i
    L.lc_gm_opt.argtypes, L.lc_gm_opt.restype = [p, i, i64], None
    L.lc_gm_stats.argtypes, L.lc_gm_stats.restype = [p, p], None
    L.lc_gm_search.argtypes, L.lc_gm_search.restype = [p, p, z, p, z, p, z, p, p, p, z, p, p, p, p, z, p, z], i
    L.lc_gm_bank.argtypes, L.lc_gm_bank.restype = [p, p, z, p, p, z, z, i64], i
    L.lc_gm_form_add.argtypes, L.lc_gm_form_add.restype = [p, p, z, z], i64
    L.lc_gm_form_info.argtypes, L.lc_gm_form_info.restype = [p, i64, p, z, p, z, p], i
    L.lc_gm_form_stats.argtypes, L.lc_gm_form_stats.restype = [p, p], None
    L.lc_gm_prior.argtypes, L.lc_gm_prior.restype = [p, p, z, p, z], None
    L.lc_gm_replay.argtypes, L.lc_gm_replay.restype = [p, p, z], None          # (pause, 2026-12-05: a paused search's journal in)
    L.lc_gm_journal.argtypes, L.lc_gm_journal.restype = [p, p, z], i64          # (… and out)
    L.lc_gm_fside.argtypes, L.lc_gm_fside.restype = [p, i, p, z], None          # (where formulas may go: owner 2026-12-05)


SEC_PRIOR = 0.5                 # the second script's genes: their prior at least this (the screen's scale 0 … 1) — 2026-12-16
SEC_SEEDS = 2                   # … and its best filters get up to this many of the screen's first-generation places

class Unsupported(Exception):
    pass


_GP = {}


def _genes_chunk(ks, P=None):
    """the genes ks worked out (in a forked core, or here): their levels from the ranked days, their bytes into the shared map → {k: levels}"""
    P = P or _GP["p"]
    s = copy.deepcopy(P._gbase)
    have = {x["id"] for x in s.get("indicators") or []}
    terms = []
    for k in ks:
        g = P.genes[k]
        s["indicators"] += [copy.deepcopy(x) for x in g.items if x["id"] not in have]
        have |= {x["id"] for x in g.items}
        terms.append({"left": copy.deepcopy(g.operand), "op": "above", "right": {"num": 0}})
    s["cases"][0]["entry"] = {"terms": terms, "joins": ["OR"] * (len(terms) - 1)}
    try:
        n = normalize(s)
    except Invalid:
        return {}
    lo, hi = P._lohi
    out, keys = {}, {}
    if P._store and len(n["cases"][0]["entry"]["terms"]) == len(ks):
        inds = {x["id"]: x for x in n["indicators"]}
        for j, k in enumerate(ks):                                 # the stored library first (2026-12-25: genestore.py)
            keys[j] = GS.key_of(n["cases"][0]["entry"]["terms"][j]["left"], inds, P.mk)
            b = P._bslot.get(k)
            g = GS.read(P._store, keys[j], (lo, hi), P.DN, b is not None)
            if g is not None:
                P._gmap[k * P.DN:(k + 1) * P.DN] = g[1]
                if b is not None:
                    P._bmap[b * P.DN * 8:(b + 1) * P.DN * 8] = g[2]
                out[k] = g[0]
        if len(out) == len(ks):
            return out
    if out:                                                        # (some were stored: only the others are worked out)
        have_ = dict(out)
        have_.update(_genes_chunk([k for k in ks if k not in out], P))
        return have_
    r = Run(n, P.mk, P.lot)
    for j, k in enumerate(ks):
        v = np.asarray(r.operand(n["cases"][0]["entry"]["terms"][j]["left"]), np.float64)
        if v.shape[0] != P.DN:
            continue
        lv = G.levels_of(v[lo:hi])
        P._gmap[k * P.DN:(k + 1) * P.DN] = GmPlan.bucket(v, lv, n["cases"][0]["entry"]["terms"][j]["op"] == "at_or_above").tobytes()
        b = P._bslot.get(k)
        if b is not None:                                          # (in the formulas' bank: its float64 values too, exactly as read)
            P._bmap[b * P.DN * 8:(b + 1) * P.DN * 8] = np.ascontiguousarray(v, np.float64).tobytes()
        if j in keys:
            GS.write(P._store, keys[j], (lo, hi), lv, P._gmap[k * P.DN:(k + 1) * P.DN], v if b is not None else None)
        out[k] = lv
    return out


class GmPlan:
    def __init__(self, gm, cores=1):
        if core.LIB is None or not hasattr(core.LIB, "lc_gm_new"):
            raise Unsupported("the engine core has no genetic mutation")
        _sigs()
        import time as _t
        self.tm, t0 = {}, _t.monotonic()
        self.gm, self.mk, self.lot = gm, gm.mk, gm.lot
        base = copy.deepcopy(gm.job["base"])
        if (base.get("options") or {}).get("cases") == "parallel" and len(base.get("cases") or []) > 1:
            raise Unsupported("its cases run in parallel (the Rust search runs them in sequence)")
        self.base = base
        # (2026-12-30: an Exit when that reads a leg's own numbers — "minutes from entry" — is built minute by minute, sweep.rs Mix; before, such
        # a quant's whole mutation ran on the slower engine: O3295, over an hour for 5 lakh)
        self.leg_exit = [bool(c.get("exit") and reads_legs(c["exit"])) for c in base["cases"]]
        if any(self.leg_exit) and not hasattr(core.LIB, "lc_gm_mix"):
            raise Unsupported("an Exit when that reads a leg's own numbers needs the newer core")
        self.times = list(gm.br.times)
        # 1 · the template
        tmpl = copy.deepcopy(base)
        self.nbase = {}                                            # (case, side) → the owner's own terms
        extra = [{"left": {"clock": "now"}, "op": op, "right": {"time": t}} for t in self.times for op in OPS]
        for ci, c in enumerate(tmpl["cases"]):
            for side in ("entry", "exit"):
                cd = c.get(side) or {"terms": [], "joins": []}
                n0 = len(cd.get("terms") or [])
                self.nbase[(ci, side)] = n0
                terms = list(cd.get("terms") or []) + copy.deepcopy(extra)
                joins = list(cd.get("joins") or (["AND"] * max(0, n0 - 1))) + ["AND"] * (len(extra) - (0 if n0 else 1))
                c[side] = {"terms": terms, "joins": joins}
        self.tmpl = tmpl
        # 2 · the knobs (genes' own numbers stay — the final grid tunes the winner's)
        ks = []
        for k in A.knobs_of(tmpl, with_tp=True):
            p = k["path"]
            if p[0] == "indicators":                               # (every indicator's own numbers: the final grid tunes the winner's — 7 values
                continue                                           # a number for all of them do not fit: a MACD alone has 7⁴ variants)
            if p[0] == "cases" and p[2] in ("entry", "exit"):
                if p[-1] != "num" or p[4] >= self.nbase[(p[1], p[2])]:
                    continue
                v = float(k["cur"])
                st = A._nice(max(abs(v), 1e-6) * 0.08, A.unit_of("level", v))
                vals = sorted({A._r(v + st * j) for j in range(-6, 7)} | {A._r(v)})
            else:
                vals = A.values_of(k, 7)
            ks.append({**k, "values": vals})
        self.knobs = O.check_knobs(tmpl, ks)
        self.kpath = {tuple(k["path"]): j for j, k in enumerate(self.knobs)}
        self.k0 = []                                               # the owner's own value of each knob
        for k in self.knobs:
            cur = sweep._at(tmpl, k["path"])
            self.k0.append(k["values"].index(min(k["values"], key=lambda x: abs(float(x) - float(cur)))))
        # 3 · the Rust sweep plan of the template
        j2 = {**gm.job, "base": tmpl, "knobs": self.knobs, "method": "grid", "budget": 1, "realism": None, "check_n": 8}
        S = O.Search(j2, self.mk, self.lot)
        S.cache = gm.S.cache
        S.cur_t = gm.S.cur_t if getattr(gm.S, "cur_t", None) is not None else gm.cur_t
        S.cur = gm.S.cur if getattr(gm.S, "cur", None) is not None else gm.cur_plain
        S.load_cores = max(1, cores)
        S.leg_exit = any(self.leg_exit)
        self.S = S
        self.tm["setup"] = _t.monotonic() - t0
        self.plan = sweep.Plan(S)
        self.tm["sweep_plan"] = _t.monotonic() - t0 - self.tm["setup"]
        if not self.plan.checked:
            raise Unsupported("the sweep plan's check failed")
        L = core.LIB
        P = self.plan
        # 4 · the term catalogue: (kind 0, sweep term id) — the owner's own (as is / flipped), the time conditions
        self.cat = []                                              # [(case, side, ti, flipped) | ("time", t, op)] per catalogue id
        self.own = {}                                              # (case, side) → [(catalogue id, flipped id or None)]
        self.keep = []
        for ci, c in enumerate(tmpl["cases"]):
            for side in ("entry", "exit"):
                path = ("cases", ci, side)
                lst = []
                for ti in range(self.nbase[(ci, side)]):
                    tid = P._tid[path + ("terms", ti)]
                    t = c[side]["terms"][ti]
                    fl = None
                    if t.get("op") in FLIP:
                        td = P._td[path + ("terms", ti)].copy()
                        # the flipped term as normalize would read it: in Exit when a time of day is read to the second
                        # (strategy._clock_seconds: "below 14:15" flipped = "above" → "at_or_above"); 2026-12-14 Q636: the raw op made
                        # the Rust check differ from the Python engine and the search fell back to Python (~800 a second)
                        ft = copy.deepcopy({"left": t.get("left"), "op": FLIP[t["op"]], "right": t.get("right")})
                        if side == "exit":
                            _clock_seconds({"terms": [ft]})
                        td[0] = core.OPS[ft["op"]]
                        self.keep.append(td)
                        fid = L.lc_sw_term(P.h, _a(td), len(td))
                        if fid < 0:
                            raise Unsupported("a flipped term")
                        fl = fid
                    lst.append((tid, fl))
                self.own[(ci, side)] = lst
        # the time conditions of each case and side (an Exit's time is read to the second — strategy._clock_seconds — an Entry's at the minute)
        self.time_ids, self.time_of = {}, {}                       # (case, side) → [(sweep term id, "HH:MM", op)] · term id → ("HH:MM", op)
        for (ci, side), n0 in self.nbase.items():
            lst = []
            for j, (t, op) in enumerate([(t, op) for t in self.times for op in OPS]):
                tid = P._tid[("cases", ci, side, "terms", n0 + j)]
                lst.append((tid, t, op))
                self.time_of[tid] = (t, op)
            self.time_ids[(ci, side)] = lst
        # 5 · the genes: every gene's values → one byte a minute, worked out on the search's cores (16 genes a quant that reads only them;
        # the bytes go straight into one shared map)
        t5 = _t.monotonic()
        self.genes = [g for g in gm.genes]
        D, N = len(self.mk.days), int(getattr(self.mk, "N", 375))
        self.DN, self._lohi = D * N, (self.mk.first * N, (self.mk.first + gm.S.split) * N)
        ng = len(self.genes)
        self._gmap = mmap.mmap(-1, max(1, ng * D * N))
        bare = copy.deepcopy(base)                                 # (a gene's quant: the first case's legs, its Entry = the genes, nothing else)
        c0 = bare["cases"][0]
        c0["entry"], c0["exit"], c0["adjustments"] = None, None, []
        bare["cases"] = [c0]
        keep_ids = A.used_ids(bare)
        bare["indicators"] = [x for x in bare.get("indicators") or [] if x["id"] in keep_ids]
        self._gbase = bare
        self._bank_pick()
        self._store = GS.folder(self.mk)
        lv_of = self._genes_run([list(range(j, min(ng, j + 16))) for j in range(0, ng, 16)], cores)
        self.gbytes, self.glevels = [], []
        for k, g in enumerate(self.genes):
            lv = lv_of.get(k)
            if lv is None:
                self.gbytes.append(None)
                self.glevels.append([0.0])
                continue
            g.levels = lv
            self.glevels.append(lv)
            self.gbytes.append(np.frombuffer(self._gmap, np.uint8, self.DN, k * self.DN))
        self.tm["genes"] = _t.monotonic() - t5
        if self._store:
            GS.tidy(self._store)
        if any(len(lv) > 31 for lv in self.glevels):
            raise Unsupported("a gene with more than 31 levels")
        ok = [k for k, b in enumerate(self.gbytes) if b is not None and b.shape[0] == D * N]
        self.gok = ok
        ptrs = np.array([_a(self.gbytes[k]) if k in set(ok) else _a(self.gbytes[ok[0]]) for k in range(len(self.gbytes))], np.uint64)
        self.keep.append(ptrs)
        dyn = []
        for ci in range(len(tmpl["cases"])):
            dyn += [P._cid[("cases", ci, "entry")], 2 * ci, P._cid[("cases", ci, "exit")], 2 * ci + 1]
        da = np.array(dyn, np.int64)
        self.keep.append(da)
        self.nslot = 2 * len(tmpl["cases"])
        if L.lc_gm_setup(P.h, _a(ptrs), len(ptrs), _a(da), len(dyn) // 2, self.nslot) != 0:
            raise Unsupported("the genes could not be set up")
        for ci, on in enumerate(self.leg_exit):
            if on:
                self._mix(ci, P, tmpl)
        # 6 · the fitness
        goals = np.array([x for g in gm.goals for x in (O.FIELDS.index(O.GOALS[g][0]), float(O.GOALS[g][1]))] or [0.0], np.float64)
        cur = np.ascontiguousarray(gm.cur, np.float64)
        self.keep += [goals, cur]
        flags = (1 if "kelly" in gm.goals else 0) | (2 if gm.fade_aim else 0) | (4 if getattr(gm, "steady_fit", False) else 0) \
            | (8 if getattr(gm, "corr_on", False) else 0) | (16 if getattr(gm, "nuf", False) else 0)
        refs = np.ascontiguousarray(np.stack(gm.refd) if getattr(gm, "corr_on", False) else np.zeros((1, 1)), np.float64)   # (the non-correlated finder)
        self.keep.append(refs)
        self.h = L.lc_gm_new(P.h, _a(goals), len(gm.goals), flags, _a(cur), len(cur), int(gm.n0), float(gm.S.min_trades), float(gm.thr), self.nslot,
                             _a(refs), refs.shape[0] if getattr(gm, "corr_on", False) else 0, refs.shape[1], float(getattr(gm, "corr_t", 0.3)))
        tg = getattr(gm, "tg", None) or {}
        if tg:                                                      # the goal targets (owner 2026-12-15): on the core, or the search stays on Python
            if not hasattr(L, "lc_gm_targets"):
                raise Unsupported("the goal targets need the newer core")
            L.lc_gm_targets(self.h, float(tg.get("trades") or 0.0), float(tg["kelly"]) if "kelly" in tg else float("nan"))
        must = getattr(gm, "must", None) or []
        if must:                                                    # the ticked conditions of a focus run (2026-12-27)
            if not hasattr(L, "lc_gm_must"):
                raise Unsupported("the ticked conditions need the newer core")
            mv = np.array([x for g in must for x in (O.FIELDS.index(O.GOALS[g][0]), float(O.GOALS[g][1]))], np.float64)
            L.lc_gm_must(self.h, _a(mv), len(must))
        if getattr(gm, "t_cap", 0):
            L.lc_gm_cap(self.h, float(gm.t_cap))
        sg = getattr(gm, "strong", None)
        if sg:                                                      # the pass-all score + the stepped search (2026-12-25)
            if not hasattr(L, "lc_gm_strong"):
                raise Unsupported("the pass-all score needs the newer core")
            v = np.array(sg, np.float64)
            if L.lc_gm_strong(self.h, _a(v), len(v)) != 0:
                raise Unsupported("the pass-all score could not be set")
        self.width = P.width + (3 if getattr(gm, "corr_on", False) else 2)
        self._finfo = {}
        self._bank_setup()
        self.skip(os.environ.get("LENS_GM_SKIP", "1") != "0")

    def _mix(self, ci, P, tmpl):
        """a case whose own Exit when reads a leg: each term id → its row in the template's Exit (sweep.rs Mix)"""
        ex = P.s0["cases"][ci]["exit"]                             # (as normalize reads it: the template's own rows, then the time ones)
        n0, rows = self.nbase[(ci, "exit")], []
        if len(ex["terms"]) < max(G.MAX_EXIT, n0) or len(ex["terms"]) != len(tmpl["cases"][ci]["exit"]["terms"]):
            raise Unsupported("an Exit when with too few places")

        def row(tid, j, op):
            one = {"terms": [ex["terms"][j]], "joins": []}
            return [int(tid), j, op, int(reads_legs(one)), int(has_clock(one))]
        for ti, (a, b) in enumerate(self.own[(ci, "exit")]):
            rows += row(a, ti, -1)
            if b is not None:
                ft = copy.deepcopy(tmpl["cases"][ci]["exit"]["terms"][ti])
                ft["op"] = FLIP[ft["op"]]
                _clock_seconds({"terms": [ft]})
                rows += row(b, ti, core.OPS[ft["op"]])
        for j, (tid, _, _) in enumerate(self.time_ids[(ci, "exit")]):
            rows += row(tid, n0 + j, -1)
        ra = np.array(rows, np.int64)
        self.keep.append(ra)
        if core.LIB.lc_gm_mix(P.h, ci, 2 * ci + 1, P.mix_at[ci], _a(ra), len(ra) // 5) != 0:
            raise Unsupported("an Exit when that reads a leg could not be set up")

    # ── round 67: the bank the search builds formulas from ──
    def _bank_pick(self):
        """which genes' float64 values the formulas may read: as many as the memory allows (LENS_GM_BANK_MB, else 8 % of the engine's
        memory limit, ≤ 1.5 GB) — the raw indicator outputs first, then the ready-made formulas taken group by group in turn. LENS_GM_FORM=0: none"""
        self._bslot, self.bank = {}, []
        self._bmap = None
        if os.environ.get("LENS_GM_FORM", "1") == "0" or not getattr(self.gm, "math", True):     # (the owner's Math box unticked)
            return
        lim = G._mem_limit()                                       # (the limit, not what is free now: the same search on this machine every time)
        mb = float(os.environ.get("LENS_GM_BANK_MB") or min(1500.0, 0.08 * lim / 1e6))
        nb = int(mb * 1e6 // (self.DN * 8))
        if nb < 8:
            return
        cand = [k for k, g in enumerate(self.genes) if UNIT_CLASS.get(g.unit) is not None and not g.sec]   # (never the second script's: 2026-12-16)
        raw = [k for k in cand if self.genes[k].items[-1].get("type") != "math"]
        groups = {}
        for k in cand:
            if k not in raw:
                groups.setdefault(self.genes[k].group, []).append(k)
        order, lists = list(raw), list(groups.values())
        while any(lists):
            for l_ in lists:
                if l_:
                    order.append(l_.pop(0))
        for k in order[:nb]:
            self._bslot[k] = len(self._bslot)
        self._bmap = mmap.mmap(-1, max(1, len(self._bslot) * self.DN * 8))

    def _bank_setup(self):
        """the bank handed to the core (the genes whose values were worked out), each with its class and gene"""
        ok = set(self.gok)
        self.bank = [k for k, _ in sorted(self._bslot.items(), key=lambda x: x[1]) if k in ok]
        if not self.bank:
            return
        views = [np.frombuffer(self._bmap, np.float64, self.DN, self._bslot[k] * self.DN * 8) for k in self.bank]
        ptrs = np.array([_a(v) for v in views], np.uint64)
        cls = np.array([UNIT_CLASS[self.genes[k].unit] for k in self.bank], np.int64)
        gid = np.array(self.bank, np.int64)
        self.keep += [views, ptrs, cls, gid]
        cap = int(float(os.environ.get("LENS_GM_FORM_MB") or min(1000.0, 0.05 * G._mem_limit() / 1e6)))
        lo, hi = self._lohi
        if core.LIB.lc_gm_bank(self.h, _a(ptrs), len(self.bank), _a(cls), _a(gid), int(lo), int(hi), cap) != 0:
            raise Unsupported("the formulas' bank could not be set up")

    def form_info(self, fid):
        """a formula's program [(kind, value)] and its levels"""
        if fid not in self._finfo:
            pr, lv, o = np.zeros(64, np.float64), np.zeros(64, np.float64), np.zeros(4, np.int64)
            if core.LIB.lc_gm_form_info(self.h, int(fid), _a(pr), 64, _a(lv), 64, _a(o)) != 0:
                raise RuntimeError(f"formula {fid} is not known")
            self._finfo[fid] = ([(int(pr[2 * k]), float(pr[2 * k + 1])) for k in range(int(o[0]))], [float(x) for x in lv[:int(o[1])]])
        return self._finfo[fid]

    def form_add(self, prog):
        """a formula from a postfix program over the bank (the CHECK's random formulas) → its id"""
        a = np.array([x for kv in prog for x in kv], np.float64)
        fid = int(core.LIB.lc_gm_form_add(self.h, _a(a), len(prog), 1))
        if fid < 0:
            raise RuntimeError(f"the formula could not be made (status {fid})")
        return fid

    def form_stats(self):
        """{made, worked_out, mb held, bank}"""
        o = np.zeros(4, np.int64)
        core.LIB.lc_gm_form_stats(self.h, _a(o))
        return {"made": int(o[0]), "worked_out": int(o[1]), "mb": round(int(o[2]) / 1e6), "bank": int(o[3])}

    def form_quant(self, fid, s, have):
        """the formula as a Math item in quant s (the genes it reads added above it, once) → the operand that reads it"""
        prog, _ = self.form_info(fid)
        st = []
        for k, v in prog:
            if k == 0:
                g = self.genes[self.bank[int(v)]]
                for x in g.items:
                    if x["id"] not in have:
                        s["indicators"].append(copy.deepcopy(x))
                        have.add(x["id"])
                st.append(([copy.deepcopy(g.operand)], g.name))
            elif k == 1:
                st.append(([{"num": float(v)}], f"{v:g}"))
            else:
                (tb, nb), (ta, na) = st.pop(), st.pop()
                st.append(([{"paren": "("}] + ta + [{"op": SYM[int(v)]}] + tb + [{"paren": ")"}], f"({na}{SAY[int(v)]}{nb})"))
        toks, name = st[0]
        iid = f"nf{fid}"
        while iid in have:
            iid += "x"
        if name.startswith("(") and name.endswith(")"):
            name = name[1:-1]
        s["indicators"].append({"id": iid, "name": name, "type": "math", "expr": toks, "built": True})   # (built: genmut.built_ops)
        have.add(iid)
        return {"ind": iid}

    # ── round 67 step 3: where the quant loses ──
    def screen(self, top=8):
        """the owner's quant's own trades on the ranked days (one ordinary backtest): each gene at each trade's entry minute, every level
        above / below as an extra Entry filter — the profit the trades it would have left out had (a filter that leaves out losing trades
        scores high), keeping at least half of the trades and the fewest trades allowed. → the core: a score 0 … 1 per gene (the breeder's
        prior, fading as the search learns) and the best filters of different genes (tried in the first generation, a quant of one case).
        Only what to try first comes from here: every quant is still judged by its own backtest"""
        if getattr(self, "_screen", None) is not None:
            return self._screen
        gm, info = self.gm, {"trades": 0, "genes": 0, "seeds": []}
        self._screen = info
        try:
            tr = Run(normalize(self.base), self.mk, self.lot).run()
        except Exception:                                          # noqa: BLE001
            return info
        pos = {d.isoformat(): k for k, d in enumerate(self.mk.days)}
        N = self.DN // max(1, len(self.mk.days))
        end = self.mk.first + gm.S.split
        mins, pnl = [], []
        for t in tr:
            di = pos.get(t.get("day"))
            if di is None or di >= end or t.get("illiquid"):
                continue
            mins.append(di * N + int(t["em"]))
            pnl.append(float(t["pnl"]))
        n = len(pnl)
        info["trades"] = n
        if n < max(20, int(gm.S.min_trades)):
            return self._kb_only(info)
        M, P = np.array(mins, np.int64), np.array(pnl, np.float64)
        tot = float(np.abs(P).sum()) or 1.0
        need = max(float(gm.S.min_trades), 0.5 * n)
        gw = np.zeros(len(self.genes), np.float64)
        best = []
        for k in self.gok:
            b = self.gbytes[k][M]
            ok = b != 255
            lt, eq = (b & 31).astype(np.int64), ((b >> 5) & 1).astype(np.int64)
            top_k = (0.0, 0, 0)
            for lv in range(len(self.glevels[k])):
                for op in (0, 1):
                    keep = ok & ((lt > lv) if op == 0 else (lt + eq <= lv))
                    nk = int(keep.sum())
                    if nk < need or nk == n:
                        continue
                    d = -float(P[~keep].sum()) / tot
                    if d > top_k[0]:
                        top_k = (d, op, lv)
            gw[k] = top_k[0]
            if top_k[0] > 0:
                best.append((top_k[0], k, top_k[1], top_k[2]))
        mx = float(gw.max())
        if mx > 0:
            gw /= mx
        info["kb_genes"] = self._kb_boost(gw)
        best.sort(key=lambda x: (-x[0], x[1]))
        if self._sec_on():                                         # the second script (2026-12-16): its best filters get up to 2 of the places
            sb = [x for x in best if self.genes[x[1]].sec][:SEC_SEEDS]
            best = sb + [x for x in best if not self.genes[x[1]].sec][:top - len(sb)]
            best.sort(key=lambda x: (-x[0], x[1]))
            self._sec_prior(gw)
        seeds = [(k, op, lv) for _, k, op, lv in best[:top]] if len(self.base["cases"]) == 1 else []
        sd = np.array([x for t in seeds for x in t] or [0], np.int64)
        self.keep += [gw, sd]
        core.LIB.lc_gm_prior(self.h, _a(gw), len(gw), _a(sd), len(seeds))
        info.update(genes=int((gw > 0).sum()), seeds=[{"gene": self.genes[k].name, "op": OPS[op], "level": float(self.glevels[k][lv]),
                                                        "kept_out": round(d * tot, 2)} for d, k, op, lv in best[:top]])
        return info

    def _kb_boost(self, gw):
        """the template agent's knowledge (engine/kb.py, set by the runner for this job's process): a gene whose condition has POSITIVE
        evidence in this kind / style is tried earlier — gw[k] = max(the screen's score, the evidence above the neutral prior, 0 … 1).
        Only what to try first; every quant is still judged by its own backtest. LENS_GM_KB=0 = off"""
        import os as _os
        from . import kb as _kb, tpl as _tp
        K = getattr(_kb, "CURRENT", None)
        if K is None or _os.environ.get("LENS_GM_KB", "1") == "0":
            return 0
        n = 0
        for k, g in enumerate(self.genes):
            items = {x["id"]: x for x in g.items}
            best = 0.0
            for op in ("above", "below"):
                a, _lv = _tp.atom(_tp.canon_term({"left": g.operand, "op": op, "right": {"num": 0}}, items))
                if ("entry", a) in K.rows:
                    best = max(best, 2.0 * (K.atom_score("entry", a, None, 0.5) - K.atom_score("entry", "\x00none", None, 0.5)))
            if best > gw[k]:
                gw[k] = min(1.0, best)
                n += 1
        return n

    def _sec_on(self):
        return bool(getattr(self.gm, "sec_pct", None)) and any(self.genes[k].sec for k in self.gok)

    def _sec_prior(self, gw):
        """the person chose the second script: its genes are tried more from the start (a prior of at least SEC_PRIOR — about twice as often
        as a gene with no evidence); only what to try first — every quant is judged by its own backtest, and at most `max` conditions read it"""
        for k in self.gok:
            if self.genes[k].sec:
                gw[k] = max(gw[k], SEC_PRIOR)

    def _kb_only(self, info):
        """too few trades for the screen: the knowledge base's prior alone"""
        gw = np.zeros(len(self.genes), np.float64)
        info["kb_genes"] = self._kb_boost(gw)
        if self._sec_on():
            self._sec_prior(gw)
            info["kb_genes"] = info["kb_genes"] or 1
        if info["kb_genes"]:
            sd = np.array([0], np.int64)
            self.keep += [gw, sd]
            core.LIB.lc_gm_prior(self.h, _a(gw), len(gw), _a(sd), 0)
        return info

    def skip(self, on=True, mb=None):
        """same output → skip (a candidate whose kernel inputs equal an earlier one's takes that row — exact by construction)"""
        core.LIB.lc_gm_opt(self.h, 1, 1 if on else 0)
        if mb:
            core.LIB.lc_gm_opt(self.h, 2, int(mb))

    def stats(self):
        """(kernel runs, candidates that took an earlier run's row) since the last call"""
        a = np.zeros(2, np.int64)
        core.LIB.lc_gm_stats(self.h, _a(a))
        return int(a[0]), int(a[1])

    def _genes_run(self, chunks, cores):
        """the chunks on up to `cores` forked cores — as many as the free memory allows (a core's need from the market's size: a chunk's
        indicators are minute arrays, ~80 of them; an MCX day is 895 minutes, NSE's 375) — else here one by one. The cores are watched
        every second: one the computer stopped (out of memory) never answers, so the rest of the chunks are worked out on half as many
        cores, and at last here (a chunk's result is the same wherever it is worked out)"""
        need = 0.3e9 + self.DN * 8 * 80
        out, todo = {}, list(range(len(chunks)))
        n = int(cores)
        while todo:
            free = A._mem_free()
            n = max(1, min(n, len(todo), int((free - 1.0e9) / need) if free else n))
            if n <= 1:
                for i in todo:
                    out.update(_genes_chunk(chunks[i], self))
                return out
            _GP["p"] = self
            pool = mp.get_context("fork").Pool(n)
            try:
                procs = list(pool._pool)
                res = {i: pool.apply_async(_genes_chunk, (chunks[i],)) for i in todo}
                lost = False
                while res and not lost:
                    for i in [i for i, r in res.items() if r.ready()]:
                        out.update(res.pop(i).get())
                        todo.remove(i)
                    if res:
                        time.sleep(0.2)
                        lost = any(p.exitcode is not None for p in procs)
                if lost:
                    print(f"gmplan: a core working out the genes was stopped — {len(todo)} chunks again on {max(1, n // 2)}", flush=True)
                    n = max(1, n // 2)
            finally:
                shut_cores(pool)
                _GP.pop("p", None)
        return out

    @staticmethod
    def bucket(v, lv, incl=False):
        """one byte a minute: the levels below the value (low 5 bits) · equal to a level (bit 5) · 255 = NaN. incl: "Is Above" passes on an
        equal value too (Aroon read directly, strategy._aroon_equal): a value on a level is stored as just above it — "Is Below" stays strict"""
        L_ = np.asarray(lv, np.float64)
        a = np.searchsorted(L_, v, side="left")
        b = np.searchsorted(L_, v, side="right")
        out = b.astype(np.uint8) if incl else (a.astype(np.uint8) | ((b > a).astype(np.uint8) << 5))
        out[~np.isfinite(v)] = 255
        return np.ascontiguousarray(out, np.uint8)

    # ── a genome: (knob indices, [per slot None | ([(kind, id, op, lv)], [joins])]) ──
    def encode(self, g):
        knobs, conds = g
        out = list(knobs)
        for c in conds:
            if not c:
                out.append(0)
                continue
            terms, joins = c
            out.append(len(terms))
            for t in terms:
                out += list(t)
            out += [0 if j == "AND" else 1 for j in joins]
        return out

    def to_quant(self, g):
        """the genome as the quant JSON the Python engine runs (the owner's quant with its conditions and numbers replaced)"""
        knobs, conds = g
        s = copy.deepcopy(self.base)
        have = {x["id"] for x in s.get("indicators") or []}
        for ci in range(len(s["cases"])):
            for k, side in enumerate(("entry", "exit")):
                c = conds[2 * ci + k]
                if not c:
                    s["cases"][ci][side] = None
                    continue
                terms, joins = c
                out = []
                for kind, tid, op, lv in terms:
                    if kind == 2:
                        out.append({"left": self.form_quant(tid, s, have), "op": OPS[op], "right": {"num": float(self.form_info(tid)[1][lv])}})
                        continue
                    if kind == 1:
                        gn = self.genes[tid]
                        s["indicators"] += [copy.deepcopy(x) for x in gn.items if x["id"] not in have]
                        have |= {x["id"] for x in gn.items}
                        out.append({"left": copy.deepcopy(gn.operand), "op": OPS[op], "right": {"num": float(self.glevels[tid][lv])}})
                        continue
                    if tid in self.time_of:
                        t_, op_ = self.time_of[tid]
                        out.append({"left": {"clock": "now"}, "op": op_, "right": {"time": t_}})
                        continue
                    for (cj, sd), lst in self.own.items():
                        for ti, (a, b) in enumerate(lst):
                            if tid in (a, b):
                                t = copy.deepcopy(self.tmpl["cases"][cj][sd]["terms"][ti])
                                if tid == b:
                                    t["op"] = FLIP[t["op"]]
                                for lr in ("left", "right"):
                                    q = self.kpath.get(("cases", cj, sd, "terms", ti, lr, "num"))
                                    if q is not None:
                                        t[lr] = {"num": self.knobs[q]["values"][knobs[q]]}
                                out.append(t)
                                break
                        else:
                            continue
                        break
                s["cases"][ci][side] = {"terms": out, "joins": list(joins)}
        rest = [j for j, k in enumerate(self.knobs) if not (k["path"][0] == "cases" and k["path"][2] in ("entry", "exit"))]
        if rest:
            s = O.apply(s, [self.knobs[j] for j in rest], [knobs[j] for j in rest])
        return G.tidy(s)

    def decode(self, e):
        """the flat encoding (encode / the Rust hall) → a genome"""
        nk = len(self.knobs)
        knobs, conds, i = [int(x) for x in e[:nk]], [], nk
        for _ in range(self.nslot):
            n = int(e[i]); i += 1
            if not n:
                conds.append(None)
                continue
            terms = [tuple(int(x) for x in e[i + 4 * k:i + 4 * k + 4]) for k in range(n)]
            i += 4 * n
            joins = ["AND" if int(x) == 0 else "OR" for x in e[i:i + n - 1]]
            i += n - 1
            conds.append((terms, joins))
        return knobs, conds

    def base_genome(self):
        """the owner's quant as a genome"""
        conds = []
        for ci, c in enumerate(self.base["cases"]):
            for side in ("entry", "exit"):
                cd = c.get(side) or {}
                terms = [(0, int(a), 0, 0) for a, _ in self.own[(ci, side)]]
                conds.append((terms, list(cd.get("joins") or ["AND"] * max(0, len(terms) - 1))) if terms else None)
        return list(self.k0), conds

    def catalogue(self):
        """what a candidate may be built from, packed for core/src/gmsearch.rs (read_cat)"""
        base, items = self.base, [x["id"] for x in self.base.get("indicators") or []]
        at = {x: j for j, x in enumerate(items)}
        v, tr = [len(base["cases"])], []
        for ci, c in enumerate(self.tmpl["cases"]):
            for side in ("entry", "exit"):
                lst = self.own[(ci, side)]
                v.append(len(lst))
                for ti, (a, b) in enumerate(lst):
                    t = c[side]["terms"][ti]
                    reads = A.used_ids({"cases": [{"entry": {"terms": [t], "joins": []}, "exit": None, "legs": []}], "indicators": base["indicators"]})
                    its = sorted(at[x] for x in reads if x in at)
                    q = self.kpath.get(("cases", ci, side, "terms", ti, "right", "num"))
                    q = self.kpath.get(("cases", ci, side, "terms", ti, "left", "num")) if q is None else q
                    v += [int(a), -1 if b is None else int(b), -1 if q is None else int(q), len(its)] + its
        for ci in range(len(base["cases"])):
            for side in ("entry", "exit"):
                v.append(len(self.time_ids[(ci, side)]))
                v += [int(t) for t, _, _ in self.time_ids[(ci, side)]]
        v.append(len(self.genes))
        for k, g in enumerate(self.genes):
            v += [len(self.glevels[k]), len(g.items)]
        v.append(len(self.gok))
        v += [int(k) for k in self.gok]
        bare = copy.deepcopy(base)                                 # what the adjustments and the legs read: always kept
        for c in bare["cases"]:
            c["entry"], c["exit"] = None, None
        fixed = sorted(at[x] for x in A.used_ids(bare) if x in at)
        v += [len(items), len(fixed)] + fixed
        tweak = [j for j, k in enumerate(self.knobs) if k["path"][0] == "cases" and k["path"][2] in ("legs", "targets")]
        v += [len(tweak)] + tweak
        pairs = A.trail_pairs(base)
        v.append(len(pairs))
        for ci, li, x, y in pairs:
            kx = self.kpath.get(("cases", ci, "legs", li, "trail", "x"))
            ky = self.kpath.get(("cases", ci, "legs", li, "trail", "y"))
            o = self.gm.orig_trails.get((ci, li), (None, None))
            v += [-1 if kx is None else kx, -1 if ky is None else ky]
            # the realism rule's own numbers (auto.Smart.realistic: Y ≤ REAL_RATIO × X; on an option leg X ≥ REAL_X, Y ≥ REAL_Y) — passed,
            # so Rust never keeps an older copy (2026-12-14: gmsearch.rs still had 0.75 and no floors after the 13 Dec rule)
            opt = (self.base["cases"][ci]["legs"][li].get("segment") == "option")
            tr += [float("nan") if x is None else float(x), float("nan") if y is None else float(y),
                   float("nan") if o[0] is None else float(o[0]), float("nan") if o[1] is None else float(o[1]),
                   float(A.REAL_RATIO), float(A.REAL_X) if opt else 0.0, float(A.REAL_Y) if opt else 0.0]
        v += [G.MAX_ENTRY, G.MAX_EXIT, G.MAX_INDS]
        # 2026-12-16 a second script — the share rule (auto.sec_ok, core 24 gmsearch.rs Br::ok): its pct, the person's own count, the
        # adjustments' conditions (fixed here) and how many read it, which genes read it, and which of the quant's own terms read it
        sp = getattr(self.gm, "sec_pct", None)
        if sp is None:
            v.append(-1)
        else:
            sc = self.gm.second["script"]
            ids = {x["id"] for x in base.get("indicators") or [] if x.get("script") == sc}
            reads = lambda t: bool(A.sec_terms({"cases": [{"entry": {"terms": [t]}}], "indicators": base.get("indicators") or []}, ids))   # noqa: E731
            adj = [t for c in base["cases"] for a in c.get("adjustments") or [] for t in ((a.get("when") or {}).get("terms") or [])]
            own_t = []
            for ci, c in enumerate(self.tmpl["cases"]):
                for side in ("entry", "exit"):
                    for ti, (a, b) in enumerate(self.own[(ci, side)]):
                        if reads(c[side]["terms"][ti]):
                            own_t += [int(a)] + ([int(b)] if b is not None else [])
            v += [int(sp), int(self.gm.second.get("own") or 0), len(adj), sum(1 for t in adj if reads(t)), len(self.genes)]
            v += [1 if g.sec else 0 for g in self.genes] + [len(own_t)] + own_t
        return np.array(v, np.int64), np.array(tr or [0.0], np.float64), len(tr)

    def cut_day(self):
        """the day the search's backtests may stop at: the end of the ranked days, when the fitness reads nothing after them (the aim
        "better than now"; an intraday quant — a positional one may hold a trade across) — else 0 (every day). The hall's quants are run over
        the whole period at the end, and their fitness must come out the same (gmsearch.rs full_rows). LENS_GM_CUT=0: off"""
        if os.environ.get("LENS_GM_CUT", "1") == "0" or self.gm.fade_aim or getattr(self.gm, "nuf", False) or (self.base.get("options") or {}).get("positional"):
            return 0
        return int(self.mk.first + self.gm.S.split)

    def search(self, budget, seed=29, threads=1, share=(0.60, 0.25), seconds=(3600.0, 3600.0), m=None, hall_cap=400, ctr=None, cut=None,
               replay=None):
        """the whole search in Rust (explore + refine) → {hall: [(genome, row, fit, where)] best first, timeline: [(spent, best)], spent,
        gens, seen}; ctr (int64 × 8, optional) is read while it runs: [spent, generations, phase, stop (set it to 1 to stop, 2 to pause), seen,
        best fitness bits, timeline points, hall size]. Paused (owner 2026-12-05) → {paused: True, journal: bytes, spent}: given back as
        replay, the next search of the same plan replays it (every quant it ran taken from it, not run again) and carries on — the same
        result as one search straight through"""
        L = core.LIB
        cat, tr, ntr = self.catalogue()
        b = np.array(self.encode(self.base_genome()), np.int64)
        learn = os.environ.get("LENS_GM_LEARN", "1") != "0"       # round 67 steps 2 – 3 (0: round 66's search)
        if learn:
            self.screen()
        par = np.array([budget, seed, share[0], share[1], seconds[0], seconds[1], threads, m or max(8, min(40, budget // 400)),
                        self.cut_day() if cut is None else cut, 1.0 if learn else 0.0,
                        0.0 if os.environ.get("LENS_GM_VAL", "1") == "0" else 1.0], np.float64)   # step 4: the validation stretch (when cut)
        ctr = np.zeros(8, np.int64) if ctr is None else ctr
        per = len(self.knobs)                                      # (a genome's longest encoding: the owner's own conditions may be more than 8 / 6)
        for (ci, side), n0 in self.nbase.items():
            per += 1 + 5 * max(G.MAX_ENTRY if side == "entry" else G.MAX_EXIT, n0)
        hg = np.zeros(hall_cap * per, np.int64)
        ho = np.zeros(hall_cap + 1, np.int64)
        hr = np.full((hall_cap, self.width), np.nan)
        hf = np.full(hall_cap, np.nan)
        hw = np.zeros(hall_cap, np.int64)
        tl = np.zeros(2 * 2000, np.float64)
        # owner 2026-12-05 ("if I select Math with indicators, ask Math at Entry or Exit"): where the search may put formulas — its own and the
        # ready-made ones (genes whose last item is a Math item)
        side = ((self.gm.job.get("allow") or {}).get("math_side") or "both")
        fg = np.array([1 if g.items[-1].get("type") == "math" else 0 for g in self.genes], np.uint8)
        focus = {"entry": 1, "exit": 2}.get((self.gm.job.get("allow") or {}).get("focus"), 0)    # (owner 2026-12-05: Entry · Exit · both)
        L.lc_gm_fside(self.h, {"entry": 1, "exit": 2}.get(side, 3) | (focus << 2), _a(fg) if len(fg) else None, len(fg))
        rb = np.frombuffer(replay, np.uint8) if replay else np.zeros(0, np.uint8)
        L.lc_gm_replay(self.h, _a(rb) if len(rb) else None, len(rb))
        r = L.lc_gm_search(self.h, _a(cat), len(cat), _a(tr), max(ntr, 1), _a(b), len(b), _a(par), _a(ctr), _a(hg), len(hg), _a(ho), _a(hr),
                           _a(hf), _a(hw), hall_cap, _a(tl), 2000)
        L.lc_gm_replay(self.h, None, 0)
        nj = int(L.lc_gm_journal(self.h, None, 0))                 # its journal (paused, or finished: a pause in the final steps)
        jb = np.zeros(nj, np.uint8)
        if nj:
            L.lc_gm_journal(self.h, _a(jb), nj)
        if r == -20:                                               # paused
            return {"paused": True, "journal": jb.tobytes(), "spent": int(ctr[0])}
        if r != 0:
            raise RuntimeError(f"the genetic mutation search stopped (status {r})")
        n = int(ctr[7])
        hall = [(self.decode(hg[ho[k]:ho[k + 1]]), hr[k].copy(), float(hf[k]), int(hw[k])) for k in range(n)]
        return {"hall": hall, "timeline": [(int(tl[2 * k]), float(tl[2 * k + 1])) for k in range(int(ctr[6]))],
                "spent": int(ctr[0]), "gens": int(ctr[1]), "seen": int(ctr[4]), "journal": jb.tobytes()}

    def _rand_term(self, rng, ci, side):
        u = rng.random()
        own = self.own[(ci, side)]
        if own and u < 0.3:
            a, b = own[int(rng.integers(len(own)))]
            return (0, int(b if (b is not None and rng.random() < 0.4) else a), 0, 0)
        if u < 0.4:
            tl = self.time_ids[(ci, side)]
            return (0, int(tl[int(rng.integers(len(tl)))][0]), 0, 0)
        if self.bank and u < 0.65:                                 # a formula: 2 – 4 bank values with any of + − × ÷ (the check reads any)
            prog = [(0, float(rng.integers(len(self.bank))))]
            for _ in range(int(rng.integers(1, 4))):
                prog += [(1, float(rng.choice([0.5, 2.0, 3.0, -1.0])))] if rng.random() < 0.15 else [(0, float(rng.integers(len(self.bank))))]
                prog.append((2, float(rng.integers(4))))
            fid = self.form_add(prog)
            return (2, fid, int(rng.integers(2)), int(rng.integers(len(self.form_info(fid)[1]))))
        g = int(self.gok[int(rng.integers(len(self.gok)))])
        return (1, g, int(rng.integers(2)), int(rng.integers(len(self.glevels[g]))))

    def random_genomes(self, n, seed):
        """n random genomes: the owner's own terms (as they are and flipped), time terms, genes, AND / OR, other numbers"""
        rng = np.random.default_rng(seed)
        out = []
        for _ in range(n):
            knobs = [int(rng.integers(len(kb["values"]))) if rng.random() < 0.3 else self.k0[j] for j, kb in enumerate(self.knobs)]
            conds = []
            for ci in range(len(self.base["cases"])):
                for side, (lo, hi) in (("entry", (1, 5)), ("exit", (0, 3))):
                    k = int(rng.integers(lo, hi))
                    if k == 0:
                        conds.append(None)
                        continue
                    terms = [self._rand_term(rng, ci, side) for _ in range(k)]
                    conds.append((terms, ["AND" if rng.random() < (0.7 if side == "entry" else 0.3) else "OR" for _ in range(k - 1)]))
            out.append((knobs, conds))
        return out

    def check(self, n=40, seed=5, threads=1):
        """the search's own CHECK (like the sweep's): n random genomes run by Rust = the Python engine's plain backtests — every row bit for
        bit, every fitness exactly, the refusals the same → (True, "") or (False, why)"""
        gm = self.gm
        gs = self.random_genomes(n, seed)
        rows, fit, st = self.eval(gs, threads)
        trades = O.FIELDS.index("trades")
        for k, g in enumerate(gs):
            q = self.to_quant(g)
            if not gm.realistic(q):
                continue
            try:
                nq = normalize(q)
            except Invalid:
                if st[k] != 0:
                    return False, f"sample {k}: the Python engine refuses it, Rust does not"
                continue
            r = sweep._numpy_ref(gm._row_n, nq)                    # (the reference: numpy's conditions, none of the core's condition code)
            if r is None:
                if not (st[k] == 1 and not np.isfinite(fit[k]) and rows[k][trades] < gm.S.min_trades):
                    return False, f"sample {k}: too few trades in Python, not in Rust"
                continue
            fp = gm.fit(q, r)                                      # (None: below "Kelly at least K" — Rust NaN)
            if not (st[k] == 1 and np.array_equal(rows[k], np.asarray(r, float), equal_nan=True)
                    and (fit[k] == fp if fp is not None else not np.isfinite(fit[k]))):
                return False, f"sample {k}: its numbers differ"
        return True, ""

    def eval(self, genomes, threads=1):
        """genomes → (rows (n × width) — NaN when not valid, fitness (n), state (n: 1 ok · 0 not valid))"""
        L = core.LIB
        flat, offs = [], [0]
        for g in genomes:
            e = self.encode(g)
            flat += e
            offs.append(len(flat))
        fa = np.array(flat or [0], np.int64)
        oa = np.array(offs, np.int64)
        n = len(genomes)
        rows = np.full((max(1, n), self.width), np.nan)
        fit = np.full(max(1, n), np.nan)
        st = np.zeros(max(1, n), np.int32)
        r = L.lc_gm_eval(self.h, _a(fa), _a(oa), n, threads, _a(rows), _a(fit), _a(st))
        if r != 0:
            raise RuntimeError(f"the genetic mutation core stopped (status {r})")
        return rows[:n], fit[:n], st[:n]

    def free(self):
        if getattr(self, "h", None):
            core.LIB.lc_gm_free(self.h)
            self.h = None
        if getattr(self, "plan", None) is not None:
            self.plan.free()
            self.plan = None

    def __del__(self):
        try:
            self.free()
        except Exception:                                          # noqa: BLE001
            pass
