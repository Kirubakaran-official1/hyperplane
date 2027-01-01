"""Round 54 phase 4 (owner 2026-11-26: "1 crore in a few minutes … it must follow the Quantman result … quality is very very important"):
the optimizer's grid on the Rust core (core/src/sweep.rs) — no Python per setting. This file builds the plan once per search:

  · each knob: what it changes in the quant as the engine reads it (strategy.normalize of the quant with another value) — inside one
    indicator (a variant knob), or numbers elsewhere (a condition's level, a leg's stop loss / trail / premium / ITM-OTM step /
    re-entries, the trade's and the day's targets, the positional days)
  · the indicator variants: every combination of an indicator's own knob values, worked out by the engine's own Run.indicator
    (indicators.compute / optind.option_indicator), held in memory (LENS_SWEEP_GB)
  · the conditions that do not read a leg: terms over the variants' outputs, the knob numbers, the clock, Signals (cond.rs)
  · each case's kernel descriptor (core.Kernel._case of the quant itself, the plain engine's own) with the offsets a knob's number goes to
    (found by building it again with another value) and the source of each of its pointers; the legs (native.Legs) and the run header
    (Kernel.head) likewise
  · validity: strategy.normalize's own answers per group of knobs that meet in one place (an indicator, a leg, the targets) — singles
    and pairs checked on random combinations, or the whole table
  · the check, before a search uses it: sample settings worked out by the sweep = the Python engine's rows (Search.trades → Search.row),
    bit for bit, refused where it refuses. Anything else → core.Unsupported: the search keeps the Python engine. LENS_SWEEP=0 = off.
"""
import ctypes as C
import gc
import itertools
import json
import math
import mmap
import multiprocessing as mp
import os
import threading
import time

import numpy as np

from . import core, native
from .cores import shut as shut_cores
from .sim import Run, reads_legs
from .indicators import DAILY, compute_bars, compute_bars_many, core_source, on_core
from .strategy import Invalid, normalize

ON = os.environ.get("LENS_SWEEP", "1") != "0"
def _gb():
    """the indicator variants held in memory (GB): LENS_SWEEP_GB, else 35 % of the engine's memory (laptop 12 GB → 4.2; server 3 GB → 1.05) —
    owner 2026-11-27 (O613, two ADX with 400 + 504 variants: a fixed 2 GB sent it to the Python engine)"""
    if os.environ.get("LENS_SWEEP_GB"):
        return float(os.environ["LENS_SWEEP_GB"])
    try:
        lim = open("/sys/fs/cgroup/memory.max").read().strip()
        if lim != "max":
            return max(1.0, 0.35 * int(lim) / 1e9)
    except OSError:
        pass
    return 2.0


GB = _gb()
CACHE_MB = float(os.environ.get("LENS_SWEEP_CACHE_MB", "96"))    # each thread's condition bitsets
CHECK = int(os.environ.get("LENS_SWEEP_CHECK", "40"))            # sample settings checked against the Python engine
MEM_ROWS = float(os.environ.get("LENS_SWEEP_MEM_GB", "1.5")) * 1e9  # rows above this go to a file (LENS_WORK_DIR, else /tmp)
FULL_TABLE = 50_000                                              # a group's validity worked out whole up to this many combinations
BLOCK = 65_536
# round 57 (owner 2026-11-28: "if the outputs are the same, skip the unwanted one … but analyse everything"): a setting one step from one the
# same thread worked out, differing only in what its conditions read, takes that run's row when every bit the kernel read is the same
SKIP = os.environ.get("LENS_SWEEP_SKIP", "1") != "0"
BARS = os.environ.get("LENS_SWEEP_BARS", "1") != "0"           # indicator variants held one value a candle (0: a value a minute)
LEAN = os.environ.get("LENS_SWEEP_LEAN", "1") != "0"            # a large search's store keeps only the numbers its report reads
_SIG = False


def _sigs():
    global _SIG
    if _SIG:
        return
    native._sigs()
    L = core.LIB
    p, z, d, i, i64 = C.c_void_p, C.c_size_t, C.c_double, C.c_int, C.c_int64
    L.lc_sw_new.argtypes, L.lc_sw_new.restype = [p, i, p, z, z, i64, p, z, z, d], p
    L.lc_sw_free.argtypes, L.lc_sw_free.restype = [p], None
    L.lc_sw_knob.argtypes, L.lc_sw_knob.restype = [p, p, z], i
    L.lc_sw_order.argtypes, L.lc_sw_order.restype = [p, p, z], None
    L.lc_sw_slot.argtypes, L.lc_sw_slot.restype = [p, p, z, z, p, z], i
    L.lc_sw_slot_set.argtypes, L.lc_sw_slot_set.restype = [p, z, p, z], i
    L.lc_sw_slot_tf.argtypes, L.lc_sw_slot_tf.restype = [p, z, p, z], i
    L.lc_sw_term.argtypes, L.lc_sw_term.restype = [p, p, z], i
    L.lc_sw_cond.argtypes, L.lc_sw_cond.restype = [p, p, z, p], i
    L.lc_sw_case.argtypes, L.lc_sw_case.restype = [p, p, z, p, z, p, z], i
    L.lc_sw_head_patch.argtypes, L.lc_sw_head_patch.restype = [p, p, z], None
    L.lc_sw_leg.argtypes, L.lc_sw_leg.restype = [p, p, z, p, z, p, p], i
    L.lc_sw_case_legs.argtypes, L.lc_sw_case_legs.restype = [p, p, z], None
    L.lc_sw_adj_legs.argtypes, L.lc_sw_adj_legs.restype = [p, p, z], None
    L.lc_sw_valid.argtypes, L.lc_sw_valid.restype = [p, p, z, p, z], None
    L.lc_sw_run.argtypes, L.lc_sw_run.restype = [p, i64, i64, z, p, z, p, p, i], i
    L.lc_sw_one.argtypes, L.lc_sw_one.restype = [p, p, z, p, z], i
    L.lc_sw_set.argtypes, L.lc_sw_set.restype = [p, i, i], None
    L.lc_sw_keep.argtypes, L.lc_sw_keep.restype = [p, p, z], i
    L.lc_sw_need.argtypes, L.lc_sw_need.restype = [p, p, z], None
    L.lc_sw_trades.argtypes, L.lc_sw_trades.restype = [p, p, z, p, p, z], i64
    L.lc_sw_many.argtypes, L.lc_sw_many.restype = [p, p, z, z, p, p, p, z, p, z], i
    L.lc_rep_cols.argtypes, L.lc_rep_cols.restype = [p, z, z, p, z, p, z, p, z], i
    _SIG = True


def _a(x):
    return core._addr(x)


def _bits(addr):
    """an address carried in a float64's bits (the plan's number arrays)"""
    return float(np.array([addr], np.uint64).view(np.float64)[0])


def _at(s, path):
    for k in path:
        s = s[k]
    return s


def _strip(s):
    return {k: v for k, v in s.items() if k != "warmup"}


def _diff(a, b, path=(), out=None):
    """the leaf paths where two normalized quants differ (the same shape, else Unsupported)"""
    out = [] if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            raise core.Unsupported("a knob changes the quant's shape")
        for k in a:
            _diff(a[k], b[k], path + (k,), out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            raise core.Unsupported("a knob changes the quant's shape")
        for k, (x, y) in enumerate(zip(a, b)):
            _diff(x, y, path + (k,), out)
    elif type(a) is not type(b) or a != b:
        out.append(path)
    return out


class _IndOnly:
    """the search's cache for indicators only: every condition array of a Run made with it is its own (their addresses name them)"""

    def __init__(self, c):
        self.c = c

    def __contains__(self, k):
        return k in self.c

    def __getitem__(self, k):
        return self.c[k]

    def put(self, k, v):
        if not str(k).startswith("term:"):
            self.c.put(k, v)

    def get(self, k, d=None):
        return d if str(k).startswith("term:") else self.c.get(k, d)


class _R:
    """enough of a Run for Run.indicator (the engine's own indicator code and cache keys)"""

    def __init__(self, mk):
        self.mk, self._ikey = mk, {}


class Plan:
    def __init__(self, S):
        if not ON or core.LIB is None:
            raise core.Unsupported("the sweep is off")
        _sigs()
        L = core.LIB
        t0 = time.monotonic()
        self.S, self.mk, self.lot = S, S.mk, S.lot
        base, knobs = S.base, S.knobs
        K = len(knobs)
        self.keep, self.h = [], None
        s0 = normalize(base)
        if (s0.get("options") or {}).get("cases") == "parallel" and len(s0["cases"]) > 1:
            raise core.Unsupported("its cases run in parallel (the Rust sweep runs them in sequence) — the Python engine runs each case on its own")
        n0 = _strip(s0)
        cache = _IndOnly(S.cache)
        r0 = Run(s0, self.mk, self.lot, cache=cache, lean=True)
        self.s0 = s0                                               # the quant as normalize reads it (gmplan.py)
        if r0._kern is None:
            raise core.Unsupported("the kernel does not take this quant")
        tb = native.tables(r0)
        if tb is None:
            raise core.Unsupported("the Rust legs do not take this quant")
        self.tb = tb
        # 1 · what each knob changes
        kind, alt, runs, lvl = [None] * K, [None] * K, {}, {}
        for k, kb in enumerate(knobs):
            cur = [_at(base, p) for p in [kb["path"], *kb.get("also", [])]]
            cands = [i for i, v in enumerate(kb["values"]) if any(v != c for c in cur)]
            got = None
            for i in cands[:6] + cands[-3:]:
                try:
                    s1_ = normalize(_one(base, kb, i))
                except Invalid:
                    continue
                if got is None:
                    got = (i, s1_)
                # the first value that really changes the quant (round 58: a time knob's value is a minute, the quant's own a "HH:MM" —
                # its first value can be the quant's own time, which changes nothing; the knob was then taken for one without effect)
                if _diff(n0, _strip(s1_)):
                    got = (i, s1_)
                    break
            if got is None:
                if cands:
                    raise core.Unsupported("no other valid value of a knob")
                kind[k] = ("none",)
                continue
            i, s1 = got
            d = _diff(n0, _strip(s1))
            alt[k] = i
            runs[k] = s1
            if not d:
                kind[k] = ("none",)
            elif all(p[0] == "indicators" for p in d) and len({p[1] for p in d}) == 1:
                kind[k] = ("ind", d[0][1])
            elif kb["path"][-1] == "out":                           # a CPR level: one more variant of that CPR, read through a virtual output
                op = _at(s1, tuple(kb["path"][:-1]))
                j = next((x for x, ind in enumerate(s0["indicators"]) if ind["id"] == op.get("ind")), None)
                if j is None or not all((p[0] == "indicators" and p[1] == j) or p == tuple(kb["path"]) for p in d):
                    raise core.Unsupported("a level knob changes more than its CPR")
                kind[k] = ("ind", j)
                lvl[k] = (tuple(kb["path"]), op.get("ago"))
            elif any(p[0] == "indicators" for p in d):
                raise core.Unsupported("a knob changes an indicator and more")
            else:
                v = float(kb["values"][i])
                for p in d:
                    x = _at(s1, p)
                    if isinstance(x, bool) or not isinstance(x, (int, float)) or float(x) != v:
                        raise core.Unsupported("a knob's number is changed on its way into the quant")
                kind[k] = ("num", [tuple(p) for p in d])
        self.kind = kind
        lvlslot = {p: k for k, (p, _) in lvl.items()}
        numslot = {p: k for k in range(K) if kind[k][0] == "num" for p in kind[k][1]}
        used_leaf = set()
        # 2 · the indicator variants
        used = {}

        def collect(o):
            if "ind" in o:
                used.setdefault(o["ind"], set()).add(f"{o['out']}@{o['ago']}" if o.get("ago") else o["out"])
            for x in (o.get("math") or [])[::2]:
                collect(x)
            for t in (o.get("cond") or {}).get("terms", []):
                collect(t["left"])
                collect(t.get("right") or {})
        for c in s0["cases"]:
            for cd in [c["entry"], c.get("exit")] + [a["when"] for a in c.get("adjustments") or []]:
                for t in (cd or {}).get("terms", []):
                    collect(t["left"])
                    collect(t.get("right") or {})
        ind_knobs = {}
        for k in range(K):
            if kind[k][0] == "ind":
                ind_knobs.setdefault(kind[k][1], []).append(k)
        groups = []                                                # validity tables: (knobs, table)
        self.slot_of, self.specs = {}, {}
        NDAY = int(getattr(self.mk, "N", 375))                      # minutes in the market's day (round 58: MCX 895)
        M8 = r0.D * NDAY * 8                                       # one output array's bytes
        self.picks = {}                                            # CPR levels: (indicator → per variant {virtual output: real output})
        for j, ks in ind_knobs.items():                             # each variant's own indicator (normalize's; cheap), its validity
            iid = s0["indicators"][j]["id"]
            lk = [k for k in ks if k in lvl]
            keys = sorted(used.get(iid, ())) + [f"@{k}" for k in lk]
            spec, picks = [], []
            for c in itertools.product(*[range(len(knobs[k]["values"])) for k in ks]):
                try:
                    sv = normalize(_many(base, [knobs[k] for k in ks], c))
                    spec.append(next(x for x in sv["indicators"] if x["id"] == iid))
                except Invalid:
                    spec.append(None)
                pk = {}
                for k in lk:
                    o = knobs[k]["values"][c[ks.index(k)]]
                    pk[f"@{k}"] = f"{o}@{lvl[k][1]}" if lvl[k][1] else o
                picks.append(pk)
            self.specs[iid] = (keys, spec)
            if lk:
                self.picks[iid] = picks
            self.slot_of[iid] = (len(self.slot_of), keys, ks, np.zeros(max(1, len(spec) * len(keys)), np.uint64))
            if None in spec:
                groups.append((ks, [0 if x is None else 1 for x in spec]))
        # (2026-12-25, the manual grid: a MACD grid spent 90 % of its time working out its variants, most of that writing every value of a 3-minute
        # candle three times over) a variant is held one value a CANDLE and read into minutes by the thread that tests it — unless the trade
        # loop reads the indicator itself (a condition that also reads a leg)
        direct = set()

        def ids(o):
            if isinstance(o, dict):
                if "cond" in o:                                # (a Signal is read as a condition, not by the trade loop — 2026-12-27)
                    return
                if "ind" in o:
                    direct.add(o["ind"])
                for x in o.values():
                    ids(x)
            elif isinstance(o, (list, tuple)):
                for x in o:
                    ids(x)
        for c in s0["cases"]:
            for cd in [c.get("exit")] + [a["when"] for a in c.get("adjustments") or []]:
                if cd and reads_legs(cd):
                    ids(cd)
        # (2026-12-27: two indicators with the same settings share one array, and the trade loop's values are named by their address — with one
        # of them varied, the loop read the wrong one's: the CHECK refused the plan and the slower Python engine ran it) an array of its own each
        for iid in direct:
            r0.vals[iid] = {k: x.copy() if isinstance(x, np.ndarray) else x for k, x in r0.vals[iid].items()}
        self.tfs, self.vbytes = {}, {}
        for iid, (keys, spec) in self.specs.items():
            ok = [x for x in spec if x is not None]
            if getattr(S, "singles", None) is None and BARS and iid not in direct and iid not in self.picks and ok and \
                    all(x["type"] not in DAILY and x["type"] != "candle" and x["source"] != "opt" for x in ok):
                self.tfs[iid] = np.array([int(x["tf"]) if x is not None else 1 for x in spec], np.uint32)
            tfs = self.tfs.get(iid)
            self.vbytes[iid] = [r0.D * math.ceil(NDAY / int(tfs[v])) * 8 if tfs is not None else M8 for v in range(len(spec))]
        need = {iid: sum(b for x, b in zip(spec, self.vbytes[iid]) if x is not None) * len(keys) for iid, (keys, spec) in self.specs.items()}
        # all the variants at once when they fit LENS_SWEEP_GB; else the largest indicator's in groups (run(): its knobs outermost, a
        # group of its variants worked out, their settings swept, let go, the next group — round 54, a MACD with 4 knobs: 3,267 variants)
        # two indicators too large (O613: two ADX, 400 + 504 variants): both in groups — the second's groups inside the first's
        self.lazy = self.lazy2 = None
        if sum(need.values()) > GB * 1e9:
            by = sorted(need, key=need.get, reverse=True)
            self.lazy = by[0]
            if sum(v for k, v in need.items() if k != by[0]) > GB * 1e9 / 2:
                self.lazy2 = by[1]
                if sum(v for k, v in need.items() if k not in by[:2]) > GB * 1e9 / 4:
                    raise core.Unsupported("the indicator variants do not fit the memory allowed")
        # (2026-12-25, the quick tests: S.singles = the only settings that will ever be asked — each number alone, the others as the quant has
        # them; every indicator's few variants worked out on the cores at once, no validity tables: the caller has checked each one)
        self.singles = getattr(S, "singles", None)
        if self.singles is not None:
            if self.lazy:
                raise core.Unsupported("the indicator variants do not fit the memory together")
            self._load_together()
        for iid in self.specs if self.singles is None else ():
            if iid not in (self.lazy, self.lazy2):
                self._load(iid, range(len(self.specs[iid][1])))
        for st in s0["cases"]:
            for g in st["legs"] + [x["leg"] for a in st.get("adjustments") or [] for x in a["actions"] if x["do"] == "open"]:
                if (g.get("strike") or {}).get("by") == "ind" and g["strike"]["ind"] in self.slot_of:
                    raise core.Unsupported("a leg on an option indicator that varies")
        self.vals = r0.vals
        # 3 · the conditions that do not read a leg → terms and conditions in the Rust plan
        self._terms, self._conds, self._cid = [], [], {}
        self._tid, self._td = {}, {}                                 # each term's id and program (round 66: gmplan.py reads them)

        def node(o, path, out):
            if "num" in o:
                k = numslot.get(path + ("num",))
                if k is not None:
                    used_leaf.add(path + ("num",))
                    out.extend((7, k, 0))
                else:
                    out.extend((1, float(o["num"]), 0))
            elif "time" in o:                                      # (a time knob: its value is the session minute, as normalize's)
                k = numslot.get(path + ("time",))
                if k is not None:
                    used_leaf.add(path + ("time",))
                    out.extend((7, k, 0))
                else:
                    out.extend((1, float(o["time"]), 0))
            elif "clock" in o:
                out.extend((3, 0, 0))
            elif "ind" in o:
                key = f"{o['out']}@{o['ago']}" if o.get("ago") else o["out"]
                if path + ("out",) in lvlslot:                     # a CPR level knob: the variant's virtual output
                    key = f"@{lvlslot[path + ('out',)]}"
                if o["ind"] in self.slot_of:
                    sl, keys, _, _ = self.slot_of[o["ind"]]
                    out.extend((8, sl, keys.index(key)))
                else:
                    a = np.ascontiguousarray(r0.vals[o["ind"]][key], dtype=np.float64)
                    self.keep.append(a)
                    out.extend((2, _bits(_a(a)), 0))
            elif "cond" in o:
                out.extend((6, cond(o["cond"], path + ("cond",)), 0))
            else:
                a, op, b = o["math"]
                node(a, path + ("math", 0), out)
                node(b, path + ("math", 2), out)
                out.extend((5, {"+": 0, "-": 1, "*": 2}.get(op, 3), 0))

        def prog(o, path):
            out = []
            if o is not None:
                node(o, path, out)
            return [len(out) // 3] + out

        def cond(c, path):
            if path in self._cid:
                return self._cid[path]
            tids = []
            for t, tm in enumerate(c["terms"]):
                op = core.OPS[tm["op"]]
                unary = tm["op"] in ("is_true", "is_false")
                if reads_legs({"terms": [tm], "joins": []}):       # (2026-12-30, S.leg_exit: a name only — the trade loop reads it, sweep.rs Mix)
                    td = np.array([core.OPS["below"], 1, 1, 1, 0, 1, 1, 0, 0], np.float64)
                else:
                    td = np.array([op] + prog(tm["left"], path + ("terms", t, "left")) +
                                  prog(None if unary else tm.get("right"), path + ("terms", t, "right")), np.float64)
                self.keep.append(td)
                x = L.lc_sw_term(self.h, _a(td), len(td))
                if x < 0:
                    raise core.Unsupported("a term")
                tids.append(x)
                self._tid[path + ("terms", t)], self._td[path + ("terms", t)] = x, td
            ta = np.array(tids, np.int64)
            ja = np.array([0 if j == "AND" else 1 for j in c["joins"]] or [0], np.uint8)
            self.keep += [ta, ja]
            cid = L.lc_sw_cond(self.h, _a(ta), len(tids), _a(ja))
            self._cid[path] = cid
            return cid

        # the Rust sweep's frame
        hd = r0._kern.head()
        self.width = 11 * (3 + (8 if S.edges is not None else 0) + 2) + 2 * S.S
        spec = S.row_spec()
        self.keep += [hd, spec]
        self.h = L.lc_sw_new(tb.h, int(bool(s0["options"].get("positional"))), _a(hd), len(hd), r0.D * NDAY, self.mk.first, _a(spec), len(spec),
                             self.width, CACHE_MB)
        L.lc_sw_set(self.h, 3, NDAY)
        for kb in knobs:
            v = np.arange(len(kb["values"]), dtype=np.float64) if kb["path"][-1] == "out" else np.array(kb["values"], np.float64)
            self.keep.append(v)
            L.lc_sw_knob(self.h, _a(v), len(v))
        # the work order: the indicators' knobs outermost (as Search.grid) — the one in groups (lazy) first of all, so a group of its
        # variants is one stretch of work positions
        lazy_ks = self.slot_of[self.lazy][2] if self.lazy else []
        lazy2_ks = self.slot_of[self.lazy2][2] if self.lazy2 else []
        self.order = sorted(range(K), key=lambda j: (j not in lazy_ks, j not in lazy2_ks, knobs[j]["path"][0] != "indicators", j))
        order = np.array(self.order, np.int64)
        self.keep.append(order)
        L.lc_sw_order(self.h, _a(order), K)
        for iid, (sl, keys, ks, ptrs) in sorted(self.slot_of.items(), key=lambda x: x[1][0]):
            ka = np.array(ks, np.int64)
            self.keep += [ka, ptrs]
            if L.lc_sw_slot(self.h, _a(ka), len(ks), len(keys), _a(ptrs), len(ptrs)) != sl:
                raise RuntimeError("the sweep's slots out of order")
            if iid in self.tfs and L.lc_sw_slot_tf(self.h, sl, _a(self.tfs[iid]), len(self.tfs[iid])) != 0:
                raise RuntimeError("the sweep's variant intervals")
        ent, ext, adj = [], [], []
        for ci, c in enumerate(s0["cases"]):
            ent.append(cond(c["entry"], ("cases", ci, "entry")))
            ext.append(cond(c["exit"], ("cases", ci, "exit")) if c.get("exit") and not reads_legs(c["exit"]) else None)
            adj.append([cond(a["when"], ("cases", ci, "adjustments", k, "when")) if not reads_legs(a["when"]) else None
                        for k, a in enumerate(c.get("adjustments") or [])])
        # round 70 (the adjustment mutation on Rust, engine/adjplan.py): S.gates = {(case, adjustment): "and" | "or"} — each a condition of its
        # own (a placeholder term: always true for "and", never for "or"; the candidates' genes replace it, gm.rs dynmap) read after the
        # adjustment's own condition (kern.rs Adj.gate)
        # (2026-12-30, the genetic mutation: S.leg_exit) an Exit when that reads a leg: its rows get their term ids and the case two places for a
        # candidate's ordinary Exit (sweep.rs Mix; gmplan.py names them)
        self.mix_at = {}
        mixc = {ci: cond(c["exit"], ("cases", ci, "exit")) for ci, c in enumerate(s0["cases"])
                if getattr(S, "leg_exit", False) and c.get("exit") and ext[ci] is None}
        self.gate_cid, self.gate_tid = {}, {}
        for (gci, gk), kind_ in sorted((getattr(S, "gates", None) or {}).items()):
            td = np.array([core.OPS["above" if kind_ == "and" else "below"], 1, 3, 0, 0, 1, 1, -1e9, 0], np.float64)
            self.keep.append(td)
            tid_ = L.lc_sw_term(self.h, _a(td), len(td))
            if tid_ < 0:
                raise core.Unsupported("a gate")
            ta_, ja_ = np.array([tid_], np.int64), np.array([0], np.uint8)
            self.keep += [ta_, ja_]
            self.gate_cid[(gci, gk)] = L.lc_sw_cond(self.h, _a(ta_), 1, _a(ja_))
            self.gate_tid[(gci, gk)] = int(tid_)
        # 4 · the descriptors, the legs, the header — the quant's own, and with each number knob at another value
        src = {}

        def name(a, s):
            if a is not None and s is not None:
                src.setdefault(_a(a), s)
        for j in range(len(s0["cases"])):
            name(r0.entry[j], (1, ent[j], 0))
            name(r0.entry_nc[j], (1, ent[j], 1))
            name(r0.exit[j], (1, ext[j], 0) if ext[j] is not None else None)
            name(r0.exit_nc[j], (1, ext[j], 1) if ext[j] is not None else None)
            for k, a in enumerate(r0.adj[j]):
                name(a, (1, adj[j][k], 0) if adj[j][k] is not None else None)
            for k, a in enumerate(r0.adj_nc[j]):
                name(a, (1, adj[j][k], 1) if adj[j][k] is not None else None)
        for iid, outs in r0.vals.items():
            for key, a in outs.items():
                if isinstance(a, np.ndarray) and a.dtype == np.float64 and a.flags.c_contiguous:
                    if iid in self.slot_of and key in self.slot_of[iid][1]:
                        name(a, (3, self.slot_of[iid][0], self.slot_of[iid][1].index(key)))
                    else:
                        name(a, (2, _bits(_a(a)), 0))
        nalt = {k: Run(runs[k], self.mk, self.lot, cache=cache, lean=True) for k in range(K) if kind[k][0] == "num"}
        if any(r._kern is None for r in nalt.values()):
            raise core.Unsupported("the kernel does not take a setting")
        lg0 = native.Legs(r0, tb)
        lgs = {k: native.Legs(r, tb) for k, r in nalt.items()}
        try:
            for ci in range(len(s0["cases"])):
                d0 = r0._kern._case(ci)
                cd0 = d0["cd"]
                sv = []
                for j_, a in enumerate(d0["ptrs"][:d0["n"]].tolist()):
                    # a Signal beside a leg's number (2026-12-27): a condition of the plan, like every other one
                    s_ = (1, cond(*d0["sigs"][j_]), 0) if j_ in d0["sigs"] else src.get(int(a))
                    if s_ is None:                              # (2026-12-21: say WHICH value — an indicator output in another type / layout …)
                        who = next((f"{iid}.{key} ({getattr(v, 'dtype', type(v).__name__)}{'' if getattr(getattr(v, 'flags', None), 'c_contiguous', True) else ', not contiguous'})"
                                    for iid, outs in r0.vals.items() for key, v in outs.items() if isinstance(v, np.ndarray) and _a(v) == int(a)), "not an indicator output")
                        raise core.Unsupported(f"a pointer the sweep cannot name: {who}")
                    if s_[0] == 3 and any(self.slot_of[iid][0] == s_[1] for iid in self.tfs):
                        raise core.Unsupported("the trade loop reads an indicator held one value a candle")   # (kept out above: `direct`)
                    sv += list(s_)
                if ci in mixc:
                    self.mix_at[ci] = len(sv) // 3
                    sv += [1, mixc[ci], 0, 1, mixc[ci], 1]
                patch = []
                for k, r in nalt.items():
                    cd1 = r._kern._case(ci)["cd"]
                    if len(cd1) != len(cd0):
                        raise core.Unsupported("a knob changes a descriptor's shape")
                    for off in np.flatnonzero(cd0 != cd1).tolist():
                        if cd1[off] != float(knobs[k]["values"][alt[k]]):
                            raise core.Unsupported("a descriptor number is not the knob's")
                        patch += [off, k]
                for (gci, gk), gcid in self.gate_cid.items():         # (round 70: the gates, after the knobs' places were found)
                    if gci == ci:
                        cd0 = cd0.copy() if cd0 is d0["cd"] else cd0
                        cd0[d0["gate_at"][gk]] = len(sv) // 3
                        sv += [1, gcid, 0]
                pa = np.array(patch or [0], np.int64)
                sa = np.array(sv or [0], np.float64)
                self.keep += [cd0, pa, sa, d0["keep"]]
                L.lc_sw_case(self.h, _a(cd0), len(cd0), _a(pa), len(patch) // 2, _a(sa), len(sv) // 3)
            hp = []
            for k, r in nalt.items():
                h1 = r._kern.head()
                for off in np.flatnonzero(hd != h1).tolist():
                    if h1[off] != float(knobs[k]["values"][alt[k]]):
                        raise core.Unsupported("a header number is not the knob's")
                    hp += [off, k]
            ha = np.array(hp or [0], np.int64)
            self.keep.append(ha)
            L.lc_sw_head_patch(self.h, _a(ha), len(hp) // 2)
            for j, (sp, ie, ik) in enumerate(lg0.specs):
                lp = []
                for k, lg in lgs.items():
                    s1 = lg.specs[j][0]
                    for off in np.flatnonzero(sp != s1).tolist():
                        if s1[off] != float(knobs[k]["values"][alt[k]]):
                            raise core.Unsupported("a leg number is not the knob's")
                        lp += [off, k]
                la = np.array(lp or [0], np.int64)
                self.keep += [sp, la] + [x for x in (ie, ik) if x is not None]
                L.lc_sw_leg(self.h, _a(sp), len(sp), _a(la), len(lp) // 2, _a(ie) if ie is not None else None, _a(ik) if ik is not None else None)
            for legs, adjs in lg0.cases:
                la = np.array(legs or [0], np.int64)
                self.keep.append(la)
                L.lc_sw_case_legs(self.h, _a(la), len(legs))
                for acts in adjs:
                    aa = np.array(acts or [0], np.int64)
                    self.keep.append(aa)
                    L.lc_sw_adj_legs(self.h, _a(aa), len(acts))
        finally:
            lg0.free()
            for lg in lgs.values():
                lg.free()
        # 5 · validity of the number knobs: strategy.normalize's answers, per group of knobs that meet in one place
        unit = {}
        for k in range(K):
            if kind[k][0] != "num":
                continue
            for p in kind[k][1]:
                u = p[:4] if p[0] == "cases" and p[2] == "legs" else p[:3] if p[0] == "cases" and p[2] == "targets" else \
                    ("options",) if p[0] == "options" else p
                unit.setdefault(u, set()).add(k)
        parts = []                                                 # connected knob groups
        for ks in unit.values():
            ks = set(ks)
            for g in [g for g in parts if g & ks]:
                ks |= g
                parts.remove(g)
            parts.append(ks)
        for g in parts if self.singles is None else ():
            groups += self._validity(sorted(g))
        for ks, table in groups:
            ka = np.array(ks, np.int64)
            ta = np.array(table, np.uint8)
            self.keep += [ka, ta]
            L.lc_sw_valid(self.h, _a(ka), len(ks), _a(ta), len(ta))
        self.seconds = time.monotonic() - t0
        # 6 · the check: sample settings = the Python engine's rows
        self.checked = self._check()

    def _validity(self, ks):
        """[(knobs, table)] for one group: the whole table when small, else singles and pairs (checked on random combinations)"""
        S, knobs = self.S, self.S.knobs
        sizes = [len(knobs[k]["values"]) for k in ks]

        def ok(c):
            try:
                normalize(_many(S.base, [knobs[k] for k in ks], c))
                return 1
            except Invalid:
                return 0
        if math.prod(sizes) <= FULL_TABLE:
            t = [ok(c) for c in itertools.product(*map(range, sizes))]
            return [(ks, t)] if 0 in t else []
        # a value (a pair of values) is out only when NO choice of the other knobs allows it (2026-12-25: judged beside the quant's own values
        # only, "Y at most X" called every Y above the quant's own X impossible, and the whole grid went to the Python engine, 20× slower).
        # The others are tried at the quant's own values, then at the ends of their ranges; the choice that worked last is tried first
        n = len(ks)
        ends = [{}] + ([dict(enumerate(e)) for e in itertools.product(*[(0, s - 1) for s in sizes])] if n <= 5 else [])
        if n > 5:
            r5 = np.random.default_rng(5)
            ends += [{a: e(a) for a in range(n)} for e in (lambda a: 0, lambda a: sizes[a] - 1)]
            ends += [{b: 0 if b == a else sizes[b] - 1 for b in range(n)} for a in range(n)]
            ends += [{b: sizes[b] - 1 if b == a else 0 for b in range(n)} for a in range(n)]
            ends += [{b: int(r5.integers(0, 2)) * (sizes[b] - 1) for b in range(n)} for _ in range(8)]

        def can(d):
            seen = set()
            for x, e in enumerate(ends):
                c = {**e, **d}
                key = tuple(sorted(c.items()))
                if key in seen:                                    # (the same mix: only the fixed knobs differed)
                    continue
                seen.add(key)
                if ok_part(S, knobs, ks, c):
                    ends.insert(0, ends.pop(x))
                    return 1
            return 0
        out = []
        singles = {}
        for a in range(len(ks)):
            singles[a] = []
            for i in range(sizes[a]):
                singles[a].append(can({a: i}))
            if 0 in singles[a]:
                out.append(([ks[a]], singles[a]))
        pairs = {}
        for a, b in itertools.combinations(range(len(ks)), 2):
            t = [singles[a][i] and singles[b][j] and can({a: i, b: j}) for i in range(sizes[a]) for j in range(sizes[b])]
            pairs[a, b] = t
            if 0 in t:
                out.append(([ks[a], ks[b]], t))
        rng = np.random.default_rng(54)
        for _ in range(2000):
            c = tuple(int(rng.integers(0, n)) for n in sizes)
            model = all(singles[a][c[a]] for a in singles) and all(pairs[a, b][c[a] * sizes[b] + c[b]] for a, b in pairs)
            if model != bool(ok(c)):
                raise core.Unsupported("the knobs' validity is not pairwise")
        return out

    def _variant(self, iid, v, cache=None):
        """variant v of indicator iid → [its values for each output read]: by the minute, or one a candle (self.tfs)"""
        keys, spec = self.specs[iid]
        x = spec[v]
        if iid in self.tfs:
            d = compute_bars(x, self.mk.series(x["source"], x.get("script")), self.mk.days, keys)
            return [d[k] for k in keys]
        picks = self.picks.get(iid)
        d = Run.indicator(_R(self.mk), x, cache)
        return [d[picks[v].get(k, k) if picks else k] for k in keys]

    def _load_together(self):
        """every indicator's variants of the quick tests: taken from what quick_prepare worked out for all their plans at once (S.pre) or from
        the quant's own pinned values (S.cache) — the same arrays, not copied; anything else is worked out here"""
        pre, own, hold = getattr(self.S, "pre", None) or {}, self.S.cache, []
        L = len(next(iter(next(iter(own.values())).values()))) if own else 0
        for iid, (keys, spec) in self.specs.items():
            ptrs = self.slot_of[iid][3]
            for v, x in enumerate(spec):
                if x is None:
                    continue
                pk = (self.picks.get(iid) or {v: {}})[v]
                real = [pk.get(key, key) for key in keys]
                vals = None
                for src in (pre, own):
                    d = src.get(ind_key(x))
                    if d is not None and all(isinstance(d.get(r), np.ndarray) and d[r].dtype == np.float64 and d[r].flags["C_CONTIGUOUS"]
                                             and d[r].shape == (L,) for r in real):
                        vals = [d[r] for r in real]
                        break
                if vals is None:
                    self.missed = getattr(self, "missed", 0) + 1
                    d = Run.indicator(_R(self.mk), x, None)
                    vals = [np.ascontiguousarray(d[r], np.float64) for r in real]
                hold.append(vals)
                for o, y in enumerate(vals):
                    ptrs[v * len(keys) + o] = y.ctypes.data
        self.__dict__.setdefault("_var", {})["*"] = hold

    def _load(self, iid, vs):
        """the arrays of variants vs of indicator iid worked out (the engine's own Run.indicator) into its pointer table — the others 0"""
        keys, spec = self.specs[iid]
        sl, _, _, ptrs = self.slot_of[iid]
        ptrs[:] = 0
        hold = self.__dict__.setdefault("_var", {})
        hold[iid] = []
        todo = [v for v in vs if spec[v] is not None]
        if not todo:
            self._ivs, self._ivb = {}, {}                          # (let go: the candles and the room of the last group)
        if todo and iid in self.tfs and all(on_core(spec[v]) for v in todo) and self._load_core(iid, todo):
            if self.h and core.LIB.lc_sw_slot_set(self.h, sl, _a(ptrs), len(ptrs)) != 0:
                raise RuntimeError("the sweep's variant table")
            return
        w = _load_cores(getattr(self.S, "load_cores", 1), len(todo))
        if w >= 2:
            # owner 2026-11-27: "for the smaller combination it takes so much time" (O597: 1,520 Bollinger variants, one by one, 76 of its 83 s):
            # the variants worked out on the cores at once — the same function (Run.indicator → indicators.compute), each core writing its
            # arrays straight into one shared block (an anonymous shared map: nothing copied back); the CHECK still compares with Python
            size = [self.vbytes[iid][v] // 8 for v in todo]        # one output's numbers of each variant
            at = [0, *itertools.accumulate(n * len(keys) for n in size)]
            buf = mmap.mmap(-1, max(8, at[-1] * 8))
            flat = np.frombuffer(buf, np.float64)
            arr = [flat[at[i]:at[i + 1]].reshape(len(keys), size[i]) for i in range(len(todo))]
            for o, y in enumerate(self._variant(iid, todo[0])):
                arr[0][o] = y
            _LD.update(plan=self, iid=iid, arr=arr, todo=todo)
            gc.collect()
            gc.freeze()
            pool = mp.get_context("fork").Pool(w)
            try:
                step = math.ceil((len(todo) - 1) / w)              # each core a contiguous run (the variants of one period stay together)
                chunks = [list(range(1 + i * step, min(len(todo), 1 + (i + 1) * step))) for i in range(w)]
                all_in = _pool_done(pool, _load_part, [c for c in chunks if c])
            finally:
                shut_cores(pool)
                gc.unfreeze()
                _LD.clear()
            if not all_in:
                # owner 2026-11-29 (O706, "why the Rust takes more time"): a core the kernel stopped (out of memory — a blocks build ran beside)
                # never answers; the run waited an hour. Now: the variants are worked out here, one by one — the same function, the same numbers
                print(f"sweep: a core was stopped (out of memory) — {len(todo) - 1} variants worked out here, one by one", flush=True)
                for i in range(1, len(todo)):
                    for o, y in enumerate(self._variant(iid, todo[i])):
                        arr[i][o] = y
            hold[iid].append((buf, arr))
            for i, v in enumerate(todo):
                for o in range(len(keys)):
                    ptrs[v * len(keys) + o] = arr[i][o].ctypes.data
        else:
            for v in todo:
                for o, y in enumerate(self._variant(iid, v, self.S.cache)):
                    a = np.ascontiguousarray(y, dtype=np.float64)
                    hold[iid].append(a)
                    ptrs[v * len(keys) + o] = _a(a)
        if self.h:
            if core.LIB.lc_sw_slot_set(self.h, sl, _a(ptrs), len(ptrs)) != 0:
                raise RuntimeError("the sweep's variant table")

    def _load_core(self, iid, todo):
        """(2026-12-26, owner: "move the indicator work to Rust": a MACD grid spent three quarters of its time here) the variants worked out by the
        core on the engine's threads — no forked processes, an average that several variants share worked out once — into the pointer table"""
        keys, spec = self.specs[iid]
        ptrs = self.slot_of[iid][3]
        size = [self.vbytes[iid][v] // 8 for v in todo]
        n = sum(size) * len(keys)
        room = self.__dict__.setdefault("_ivb", {})
        if iid not in room or len(room[iid]) < n:
            room.pop(iid, None)
            room[iid] = np.empty(n, np.float64)                    # (kept for the next group of this indicator's variants)
        at, a0, by = 0, _a(room[iid]), {}
        for v, k in zip(todo, size):
            x = spec[v]
            for o in range(len(keys)):
                ptrs[v * len(keys) + o] = a0 + 8 * at
                at += k
            by.setdefault((x["type"], x["source"], x.get("script"), int(x["tf"]), x.get("chart") or "candle"), []).append(v)
        for (_, source, script, tf, chart), vs in by.items():
            k = (source, script, tf, chart)
            src = self.__dict__.setdefault("_ivs", {})
            if k not in src:
                src[k] = core_source(self.mk.series(source, script), tf, chart, min(600e6, GB * 1e9 / 6))
            arrs = [ptrs[v * len(keys) + o] for v in vs for o in range(len(keys))]
            if not compute_bars_many(src[k], [spec[v] for v in vs], keys, arrs, max(1, getattr(self.S, "load_cores", 1))):
                ptrs[:] = 0
                room.pop(iid, None)
                return False
        return True

    def _variants_of(self, iid, combos):
        """the variant index of indicator iid in each combination (mixed radix over its knobs, the first outermost)"""
        ks, sizes = self.slot_of[iid][2], self.S.sizes
        out = set()
        for c in combos:
            v = 0
            for k in ks:
                v = v * sizes[k] + c[k]
            out.add(v)
        return sorted(out)

    def wstride(self):
        """each knob's step in the work order (the order lc_sw_run tests and stores in: the indicators' knobs outermost, as Search.grid;
        a search in groups of variants: that indicator's knobs first)"""
        knobs, sizes = self.S.knobs, self.S.sizes
        order = getattr(self, "order", None) or sorted(range(len(sizes)), key=lambda j: (knobs[j]["path"][0] != "indicators", j))
        ws, step = np.zeros(len(sizes), np.int64), 1
        for j in reversed(order):
            ws[j] = step
            step *= sizes[j]
        return ws

    def one(self, combo):
        """a setting on the Rust sweep → its row, or None (invalid)"""
        L = core.LIB
        c = np.array(combo, np.int64)
        out = np.empty(self.width)
        st = L.lc_sw_one(self.h, _a(c), len(c), _a(out), len(out))
        if st < 0:
            raise RuntimeError(f"the sweep stopped ({st})")
        return out if st == 1 else None

    def trades(self, combo):
        """a setting's counted trades on the Rust sweep (Search.counted's: run day it closed on · profit), None when not valid — or False
        when this plan cannot work it out any more (its variants in groups were let go)"""
        if not self.h or self.lazy or self.lazy2:
            return False
        L = core.LIB
        c = np.array(combo, np.int64)
        cap = 4096
        while True:
            di, pnl = np.empty(cap, np.int32), np.empty(cap, np.float64)
            n = L.lc_sw_trades(self.h, _a(c), len(c), _a(di), _a(pnl), cap)
            if n == -1000:
                return None
            if n < 0:
                raise RuntimeError(f"the sweep stopped ({n})")
            if n <= cap:
                return di[:n].copy(), pnl[:n].copy()
            cap = int(n)

    def batches(self, combos, n):
        """combos in parts of at most n that this plan can work out together (variants in groups: each part's own variants fit the memory)"""
        combos = [tuple(int(x) for x in c) for c in combos]
        lz = [x for x in (self.lazy, self.lazy2) if x]
        if not lz:
            return [combos[i:i + n] for i in range(0, len(combos), n)]
        per = {x: max(1, int(GB * 1e9 / (2 if len(lz) > 1 else 1) // max(1, len(self.specs[x][0]) * max(1, max(self.vbytes[x]))))) for x in lz}
        at = {c: tuple(self._variants_of(x, [c])[0] for x in lz) for c in combos}
        out, part, held = [], [], [set() for _ in lz]
        for c in sorted(combos, key=lambda c: at[c]):
            new = [h | {v} for h, v in zip(held, at[c])]
            if part and (len(part) >= n or any(len(h) > per[x] for h, x in zip(new, lz))):
                out.append(part)
                part, new = [], [{v} for v in at[c]]
            part.append(c)
            held = new
        return out + [part] if part else out

    def many_any(self, combos, rows=False, trades=False, threads=1):
        """many() — also when the plan's variants are in groups: this part's own are worked out first (batches() keeps them small enough)"""
        lz = [x for x in (self.lazy, self.lazy2) if x]
        if not self.h:
            return False
        for x in lz:
            self._load(x, self._variants_of(x, combos))
        try:
            return self.many(combos, rows=rows, trades=trades, threads=threads, loaded=True)
        finally:
            for x in lz:
                self._load(x, [])

    def many(self, combos, rows=False, trades=False, threads=1, loaded=False):
        """many settings on the Rust sweep's threads → {combo: (row or None, trades or None)} (None: not valid) — or False when this plan
        cannot work them out any more (its variants in groups were let go)"""
        if not self.h or ((self.lazy or self.lazy2) and not loaded):
            return False
        combos = [tuple(int(x) for x in c) for c in combos]
        if not combos:
            return {}
        L = core.LIB
        m, K = len(combos), len(combos[0])
        c = np.array(combos, np.int64).reshape(m, K)
        cap = 2048
        ro = np.empty((m, self.width)) if rows else None
        di = np.empty((m, cap), np.int32) if trades else None
        pn = np.empty((m, cap)) if trades else None
        cnt = np.zeros(m, np.int64)
        st = L.lc_sw_many(self.h, _a(c), m, K, _a(ro) if rows else None, _a(di) if trades else None, _a(pn) if trades else None, cap,
                          _a(cnt), max(1, int(threads)))
        if st != 0:
            raise RuntimeError(f"the sweep stopped ({st})")
        out = {}
        for k, cb in enumerate(combos):
            n = int(cnt[k])
            if n == -1000:
                out[cb] = None
                continue
            t = None
            if trades:
                t = (di[k, :n].copy(), pn[k, :n].copy()) if n <= cap else None if loaded else self.trades(cb)
            out[cb] = (ro[k].copy() if rows else None, t)
        return out

    def _check(self):
        """CHECK sample settings (the first, the last, random ones) on the sweep = the Python engine (Search.trades → Search.row)"""
        S = self.S
        sizes = S.sizes
        rng = np.random.default_rng(54)
        combos = {tuple(0 for _ in sizes), tuple(n - 1 for n in sizes)}
        # the smart optimizer's in-between grids check fewer samples (job["check_n"]): every pick they offer is tested again on the Python
        # engine before it is taken (auto._accept), and the final grid keeps the full CHECK
        n_chk = int(S.job.get("check_n") or CHECK)
        if self.singles is not None:                               # (only settings that are asked: some of every number)
            combos, n_chk = set(samples_of(self.singles, n_chk)), 0
        while len(combos) < min(n_chk, math.prod(sizes)):
            combos.add(tuple(int(rng.integers(0, n)) for n in sizes))
        for lz in (self.lazy, self.lazy2):                         # (variants in groups: the samples' own variants for the check)
            if lz:
                self._load(lz, self._variants_of(lz, combos))
        cs = sorted(combos)
        # the samples on the sweep's threads at once (round 66: one worker a thread keeps its bitsets warm — was each sample alone on a cold
        # worker, twice: ~0.45 s a sample on copy-38); the same Worker::one as every setting of the search, rows and trades
        got = self.many(cs, rows=True, trades=True, threads=max(1, int(getattr(S, "load_cores", 1) or 1)))
        for c in cs:
            if got is False:                                       # (variants in groups: one by one, as before)
                a = self.one(c)
            else:
                a = None if got[c] is None else got[c][0]
            refs = getattr(S, "refs", None) or {}
            t = refs[c] if c in refs else _numpy_ref(S.trades, c)
            b = None if t is None else S.row(*t)
            if (a is None) != (b is None) or (a is not None and not np.array_equal(a, b, equal_nan=True)):
                raise core.Unsupported(f"a sample setting differs from the Python engine ({c})")
            if got is not False:                                  # (the ranking's P&L lines come from here: the very trades)
                u = None if got[c] is None else got[c][1]
                if (u is None) != (t is None) or (u is not None and not (np.array_equal(u[0], t[0])
                                                                         and np.array_equal(u[1].view(np.uint64), t[1].view(np.uint64)))):
                    raise core.Unsupported(f"a sample setting's trades differ from the Python engine ({c})")
        return len(combos)

    def free(self):
        if self.h:
            core.LIB.lc_sw_free(self.h)
            self.h = None

    def drop_rows(self, S):
        """the search's rows let go (and their file deleted) once the report is made"""
        S._store = None
        p, self.path = getattr(self, "path", None), None
        m, self.mem_path = getattr(self, "mem_path", None), None
        for f in (p, m):
            if f:
                try:
                    os.remove(f)
                except OSError:
                    pass

    def pause_meta(self, rows):
        """a paused / stopped sweep: what Resume needs to carry on (the store's layout and file); rows held in memory are written beside it"""
        if self.mem_path and rows is not None and not isinstance(rows, np.memmap):
            np.save(self.mem_path, np.asarray(rows))
        return {**self.meta, "path": self.path or self.mem_path}

    def __del__(self):
        try:
            self.free()
        except Exception:
            pass

    # ── the run ──
    def run(self, cores, stop=None, done_cb=None, poll=0.5, keep=None):
        """every untested setting on `cores` threads → (rows, state): rows (blocks of BLOCK settings, column-major), state per setting (0
        untested · 1 tested · 2 invalid). stop() → True stops it; done_cb(n) is told how many are done. keep = (columns, need): the store
        holds only those numbers of each row (Search.lean_cols — a large search's report reads no others), the slow ones worked out only
        where `need` says"""
        S = self.S
        total = S.total
        L = core.LIB
        L.lc_sw_set(self.h, 1, int(SKIP))
        if keep:
            cols, need = keep
            ca, na = np.array(cols, np.int64), np.array(need, np.uint8)
            self.keep += [ca, na]
            if L.lc_sw_keep(self.h, _a(ca), len(ca)) != 0:
                raise RuntimeError("the sweep's kept numbers")
            L.lc_sw_need(self.h, _a(na), len(na))
            self.store_cols = list(cols)
        else:
            self.store_cols = None
        wdp = len(self.store_cols) if self.store_cols else self.width   # the store's numbers a setting
        self.store_width = wdp
        nb = (total + BLOCK - 1) // BLOCK
        n = nb * wdp * BLOCK if total > BLOCK else wdp * total
        block = BLOCK if total > BLOCK else total
        self.path = self.mem_path = None
        # owner 2026-12-05 ("a pause button for all the optimizations, restart from the pause"): a paused / stopped run of this job carries on —
        # its states (which settings are tested) come back in S.sweep_resume and its rows are still in its file (named by the run, in the work
        # folder that a restart keeps); the store must be laid out exactly as then, else it starts again
        rid, d = getattr(S, "run_id", None), work_dir()
        self.meta = {"total": int(total), "wdp": int(wdp), "block": int(block), "n": int(n), "cols": [int(x) for x in (self.store_cols or [])]}
        resume = getattr(S, "sweep_resume", None)
        if resume is not None and {k: resume[1].get(k) for k in self.meta} != self.meta:
            print(f"sweep: the saved progress does not fit this plan ({resume[1]} vs {self.meta}) — starting again", flush=True)
            resume = None
        os.makedirs(d, exist_ok=True)
        if n * 8 > MEM_ROWS:                                       # a large search: its rows in a file (the engine's work folder)
            import shutil
            self.path = os.path.join(d, f"sweep_run{rid}.f64" if rid else f"sweep_{os.getpid()}_{int(time.time() * 1000)}.f64")
            if resume is not None and os.path.exists(self.path) and os.path.getsize(self.path) == n * 8:
                fd = os.open(self.path, os.O_RDWR)                 # (carrying on: the rows tested before stay where they are)
            else:
                resume = None
                free = shutil.disk_usage(d).free + (os.path.getsize(self.path) if os.path.exists(self.path) else 0)
                if free < n * 8 * 1.05 + 1e9:
                    raise RuntimeError(f"This search needs {n * 8 / 1e9:.1f} GB of disk for its results; {free / 1e9:.1f} GB is free — "
                                       "free some space or test fewer combinations")
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600)    # written with pwrite (lc_sw_run), read through a map
                os.ftruncate(fd, n * 8)
            rows = None
        else:
            fd = -1
            rows = np.zeros(n, np.float64)
            if rid:
                self.mem_path = os.path.join(d, f"sweep_run{rid}.mem.npy")       # (written only when it pauses or stops)
            if resume is not None:
                try:
                    r0 = np.load(self.mem_path, allow_pickle=False)
                except (OSError, ValueError, TypeError):
                    r0 = None
                if r0 is not None and r0.shape == (n,):
                    rows[:] = r0
                else:
                    resume = None
        state = np.zeros(total, np.uint8)
        if resume is not None:
            state[:] = resume[0]
        self.resumed_n = int(np.count_nonzero(state))
        ws = self.wstride()
        for c, r in S.resumed.items():                            # tested before it stopped: not tested again
            g = int(np.ravel_multi_index(c, S.sizes))
            if r is None:
                state[g] = 2
            else:
                wp = int(np.dot(np.array(c, np.int64), ws))       # (rows are kept by the work order: lc_sw_run)
                base = (wp // block) * wdp * block + wp % block
                kept = self.store_cols or range(self.width)
                if fd >= 0:
                    for fp, f in enumerate(kept):
                        os.pwrite(fd, np.float64(r[f]).tobytes(), (base + fp * block) * 8)
                else:
                    rows[base + np.arange(wdp) * block] = np.asarray(r, np.float64)[list(kept)]
                state[g] = 1
        ctr = np.zeros(8, np.int64)
        res = {}

        def work(w0, w1):
            res["st"] = core.LIB.lc_sw_run(self.h, w0, w1, max(1, int(cores)), _a(rows) if rows is not None else None, block, _a(state),
                                           _a(ctr), fd)
        # the work in stretches: all of it at once, or (variants in groups) a group of the largest indicator's variants at a time — its
        # knobs are the outermost of the work order, so variant v's settings are work positions v · inner … (v + 1) · inner − 1
        big = lambda iid: max(1, max(self.vbytes[iid]))            # the most one output of a variant takes   # noqa: E731
        if self.lazy:
            keys, spec = self.specs[self.lazy]
            nv = len(spec)
            share = GB * 1e9 / (2 if self.lazy2 else 1)
            per = max(1, int(share // max(1, len(keys) * big(self.lazy))))
            groups = [(a, min(nv, a + per)) for a in range(0, nv, per)]
        else:
            nv, groups = 1, [(0, 1)]
        if self.lazy2:                                             # the second indicator's groups inside each of the first's
            keys2, spec2 = self.specs[self.lazy2]
            nv2 = len(spec2)
            per2 = max(1, int(GB * 1e9 / 2 // max(1, len(keys2) * big(self.lazy2))))
            groups2 = [(a, min(nv2, a + per2)) for a in range(0, nv2, per2)]
        else:
            nv2, groups2 = 1, [(0, 1)]
        inner = total // (nv * nv2)

        def stretch(w0, w1):
            res["st"] = 0
            th = threading.Thread(target=work, args=(w0, w1), daemon=True)
            th.start()
            while th.is_alive():
                th.join(poll)
                if done_cb:
                    done_cb(int(ctr[0]))
                if stop and stop():
                    ctr[1] = 1
            th.join()

        for va, vb in groups:
            if ctr[1] or res.get("st", 0) != 0:
                break
            if self.lazy:
                self._load(self.lazy, range(va, vb))
            if not self.lazy2:
                stretch(va * inner, vb * inner)
                continue
            for wa, wb in groups2:
                if ctr[1] or res.get("st", 0) != 0:
                    break
                self._load(self.lazy2, range(wa, wb))
                if wa == 0 and wb == nv2:                          # the second's variants all at once: one stretch for the whole group
                    stretch(va * nv2 * inner, vb * nv2 * inner)
                    continue
                for v in range(va, vb):                            # else one stretch per variant of the first
                    if ctr[1] or res.get("st", 0) != 0:
                        break
                    stretch((v * nv2 + wa) * inner, (v * nv2 + wb) * inner)
        for lz in (self.lazy, self.lazy2):
            if lz:
                self._load(lz, [])
        if fd >= 0:
            os.close(fd)
            rows = np.memmap(self.path, dtype=np.float64, mode="r", shape=(n,))      # the report reads it (reading writes nothing)
        self.skipped = int(ctr[5])                                # settings that took another's run (the same output)
        if res.get("st", -9) != 0:
            raise RuntimeError(f"the Rust sweep stopped (status {res.get('st')})")
        return rows, state, block, bool(ctr[1])


_LD = {}


def work_dir():
    """where a large search's results file lives (lens-engine: the volume lens_work at /data/work, kept by a restart)"""
    return os.environ.get("LENS_WORK_DIR") or "/tmp"


def clean_work(keep_ids):
    """the work folder's files of runs that can no longer carry on (done, deleted) — keep_ids: the runs paused / stopped / running"""
    import re
    d = work_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    n = 0
    for f in names:
        m = re.match(r"(?:sweep|gm|smart|cf)_run(\d+)\.", f)
        if m and int(m.group(1)) not in keep_ids:
            try:
                os.remove(os.path.join(d, f))
                n += 1
            except OSError:
                pass
    return n


def _load_cores(cores, n):
    """cores for working out n indicator variants: 1 for a few; else as many as the container's free memory allows (~300 MB a core)"""
    if cores < 2 or n < 8 or os.environ.get("LENS_SERIAL_VARIANTS"):
        return 1
    try:
        lim = open("/sys/fs/cgroup/memory.max").read().strip()
        lim = int(lim) if lim != "max" else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        from .optimise import mem_used
        anon = mem_used()
        cores = min(cores, max(1, int((lim - anon - 1.0e9) / 300e6)))
    except (OSError, ValueError, KeyError):
        pass
    return max(1, min(cores, n // 4))


def ind_key(ind):
    """the key Run.indicator keeps an indicator's values under"""
    return json.dumps([ind["type"], ind["source"], ind["tf"], ind.get("chart", "candle"), ind["params"], ind.get("option"), ind.get("agos"),
                       ind.get("script")], sort_keys=True)


def samples_of(singles, n):
    """which of the quick tests are shown to equal the Python engine (Plan._check)"""
    return [tuple(singles[int(i)]) for i in np.random.default_rng(54).permutation(len(singles))[:n]]


def outputs_read(s0):
    """a normalized quant's conditions → {indicator: the outputs they read}"""
    used = {}

    def walk(o):
        if isinstance(o, dict):
            if "ind" in o and "out" in o:
                used.setdefault(o["ind"], set()).add(f"{o['out']}@{o['ago']}" if o.get("ago") else o["out"])
            for x in o.values():
                walk(x)
        elif isinstance(o, (list, tuple)):
            for x in o:
                walk(x)
    walk(s0["cases"])
    return used


QUICK_CORES = 12                                                   # a few cores that end at once: a variant is ~15 ms, the memory is what costs


def quick_todo(plans):
    """what quick_prepare works out for these plans → ({key: (indicator, the outputs read, its first row)}, rows, minutes a row)"""
    own, todo, n = plans[0][0].cache, {}, 0
    L = len(next(iter(next(iter(own.values())).values())))
    room = int(GB * 1e9 / (8 * L))
    for S, ns in plans:
        for s in ns:
            used = None
            for x in s["indicators"]:
                if x["type"] == "dte":
                    continue
                k = ind_key(x)
                if k in own or k in todo:
                    continue
                used = used or outputs_read(s)
                outs = sorted(used.get(x["id"], ()))
                if outs and n + len(outs) <= room:
                    todo[k] = (x, outs, n)
                    n += len(outs)
    return todo, n, L


def quick_prepare(plans, cores):
    """plans = [(Search, its quants normalized)] of the quick tests (auto.rows_alone hands over as many plans as fit a quarter of the
    free memory): the plan's new indicator values and its Python samples worked out in ONE short-lived pool of a few cores, which ends here —
    S.pre {key: values}, S.refs {setting: its trades}. A core the kernel stops → nothing kept: the plan works its own out (the same
    numbers, slower)"""
    S0 = plans[0][0]
    if not S0.cache:
        return
    todo, n, L = quick_todo(plans)
    buf = mmap.mmap(-1, max(8, n * L * 8))
    arr = np.frombuffer(buf, np.float64).reshape(n, L) if n else np.zeros((0, L))
    by = {}
    for k, (x, _, _) in todo.items():                              # (an indicator's variants together: they share candles and averages)
        by.setdefault((x["id"], x["tf"]), []).append(k)
    items = [("v", ks[i:i + 4]) for ks in by.values() for i in range(0, len(ks), 4)]
    items += [("r", (j, c)) for j, (S, _) in enumerate(plans) for c in samples_of(S.singles, int(S.job.get("check_n") or CHECK))]
    w, got = min(QUICK_CORES, _load_cores(cores, len(items))), []
    _LD.update(plans=plans, todo=todo, arr=arr, mk=S0.mk)
    try:
        if w >= 2:
            gc.collect()
            gc.freeze()
            pool = mp.get_context("fork").Pool(w)
            try:
                if not _pool_done(pool, _quick_part, items, out=got):
                    return
            finally:
                shut_cores(pool)
                gc.unfreeze()
        else:
            got = [_quick_part(it) for it in items]
    finally:
        _LD.clear()
    pre, refs = {}, {}
    for (kind, what), r in zip(items, got):
        if kind == "v":
            for k in r:
                _, outs, at = todo[k]
                pre[k] = {o: arr[at + i] for i, o in enumerate(outs)}
        else:
            refs.setdefault(what[0], {})[what[1]] = r
    for j, (S, _) in enumerate(plans):
        S.pre, S.refs = pre, refs.get(j, {})


def _quick_part(it):
    """one piece of quick_prepare in a forked core"""
    kind, what = it
    if kind == "r":
        return _numpy_ref(_LD["plans"][what[0]][0].trades, what[1])
    done = []
    for k in what:
        x, outs, at = _LD["todo"][k]
        vals = Run.indicator(_R(_LD["mk"]), x, None)
        if all(o in vals and np.shape(vals[o]) == _LD["arr"].shape[1:] for o in outs):
            for i, o in enumerate(outs):
                _LD["arr"][at + i] = vals[o]
            done.append(k)
    return done


def _pool_done(pool, fn, items, limit=3600, out=None):
    """fn over items on the pool's cores; False as soon as a core has ended — the kernel stops a core when the memory runs out, the pool
    starts a new one but the lost part never answers (O706 2026-11-29: 30 cores stopped, the run waited for an hour)"""
    procs = list(pool._pool)
    res = pool.map_async(fn, items) if out is None else pool.map_async(fn, items, chunksize=1)
    t0 = time.monotonic()
    while not res.ready():
        res.wait(1)
        if any(p.exitcode is not None for p in procs):
            return False
        if time.monotonic() - t0 > limit:
            raise RuntimeError("The indicator variants took over an hour — start it again with fewer values")
    r = res.get()
    if out is not None:
        out.extend(r)
    return True


def _load_part(idx):
    """some indicator variants in a forked core → written into the shared block (Plan._load)"""
    p, iid, arr, todo = _LD["plan"], _LD["iid"], _LD["arr"], _LD["todo"]
    for i in idx:
        for o, y in enumerate(p._variant(iid, todo[i])):
            arr[i][o] = y
    return len(idx)


def _one(base, kb, i):
    return _many(base, [kb], (i,))


def _many(base, kbs, c):
    from .optimise import apply
    return apply(base, kbs, c)


def ok_part(S, knobs, ks, sel):
    """is the quant valid with these knobs (index in ks → value index) at those values and the rest as the quant has them"""
    sub = [knobs[ks[a]] for a in sel]
    try:
        normalize(_many(S.base, sub, tuple(sel.values())))
        return 1
    except Invalid:
        return 0


def _numpy_ref(f, *a):
    """f on the Python engine with numpy's conditions (round 66: the optimizer's runs otherwise work them out on the core) — so the CHECK
    compares the Rust sweep with an engine that shares none of its condition code"""
    from . import sim
    was, sim.RUST_COND = sim.RUST_COND, False
    try:
        return f(*a)
    finally:
        sim.RUST_COND = was


def plan_for(S):
    """the sweep's plan for a search, or None (it keeps the Python engine)"""
    if not ON or core.LIB is None:
        return None
    try:
        return Plan(S)
    except core.Unsupported as e:
        S.sweep_off = str(e)
        return None


class Cols:
    """the tested rows (state 1, in the grid's order) as the report's matrix M — a column is read from the store when asked (a few are
    kept), a single row straight from it. Round 54 phase 5: 1 crore rows × 159 numbers do not fit in memory as one matrix."""

    KEEP = 6
    KEEP_BYTES = 5e8                                              # (round 57: as many columns kept as fit this, at least KEEP)
    THREADS = 1

    def __init__(self, rows, block, W, g, wp=None, cols=None):
        """cols: the full row's number kept at each place of the store (a lean store), None = all of them"""
        self.rows, self.block, self.g = rows, block, g
        self.Wp = len(cols) if cols else W                        # the store's numbers a setting
        self.W = W                                                # the full row's (what the report indexes)
        self.vmap = {c: p for p, c in enumerate(cols)} if cols else None
        self.shape = (len(g), W)
        self._c = {}
        wp = g if wp is None else wp                              # each row's place in the file (the work order)
        self.wp = np.ascontiguousarray(wp, dtype=np.int64)
        self.keep_n = max(self.KEEP, int(self.KEEP_BYTES // max(1, 8 * len(g))))

    def __len__(self):
        return len(self.g)

    def phys(self, j):
        j = j % self.W
        if self.vmap is None:
            return j
        if j not in self.vmap:
            raise KeyError(f"the search's store does not keep number {j} of the row")
        return self.vmap[j]

    def col(self, j):
        j = j % self.W
        c = self._c.get(j)
        if c is None:
            c = self.load([j])[0]
        return c

    def load(self, js):
        """columns js (of the full row) read for every setting at once — on all the report's cores (core/src/rep.rs), in the grid's order"""
        js = [j % self.W for j in js]
        res = {j: self._c[j] for j in js if j in self._c}
        need = [j for j in dict.fromkeys(js) if j not in res]
        if need:
            n = len(self.g)
            out = np.empty((len(need), n), np.float64)
            if core.LIB is not None and n:
                _sigs()
                pc = np.array([self.phys(j) for j in need], np.int64)
                rows = self.rows if isinstance(self.rows, np.ndarray) else np.asarray(self.rows)
                if core.LIB.lc_rep_cols(_a(rows), self.block, self.Wp, _a(self.wp), n, _a(pc), len(pc), _a(out), max(1, self.THREADS)) != 0:
                    raise RuntimeError("reading the search's store")
            else:
                R = self.rows.reshape(-1, self.Wp, self.block)
                b, o = self.wp // self.block, self.wp % self.block
                for k, j in enumerate(need):
                    out[k] = R[:, self.phys(j), :][b, o]
            for k, j in enumerate(need):
                res[j] = out[k]
                while len(self._c) >= self.keep_n:
                    self._c.pop(next(iter(self._c)))
                self._c[j] = out[k]
        return [res[j] for j in js]

    def row(self, i):
        """one setting's row (the full width; a lean store: NaN where it keeps nothing — the report works out shown rows whole)"""
        g = int(self.wp[i])
        base = (g // self.block) * self.Wp * self.block + g % self.block
        r = np.asarray(self.rows[base + np.arange(self.Wp) * self.block], dtype=np.float64)
        if self.vmap is None:
            return r
        out = np.full(self.W, np.nan)
        for c, p in self.vmap.items():
            out[c] = r[p]
        return out

    def __getitem__(self, key):
        r, c = key if isinstance(key, tuple) else (key, slice(None))
        if isinstance(r, (int, np.integer)):
            row = self.row(int(r))
            return row[c]
        if isinstance(c, (int, np.integer)):
            return self.col(int(c))[r]
        idx = list(range(self.W))[c] if isinstance(c, slice) else list(c)
        if not idx:
            return np.zeros((len(self.col(0)[r]), 0))
        return np.stack([self.col(j)[r] for j in idx], axis=1)

    def __iter__(self):
        for i in range(len(self.g)):
            yield self.row(i)


class Part:
    """some rows of a Cols matrix from one column on (a part of the row: its FIELDS) — score() and walk() read a few of its columns,
    so only those are read (a large search: not all 11 for every setting)"""

    def __init__(self, M, sel, base):
        self.M, self.sel, self.base = M, sel, base

    def __len__(self):
        return len(self.M.col(0)[self.sel])

    def __getitem__(self, key):
        r, c = key
        if not isinstance(c, (int, np.integer)):
            raise TypeError("Part reads one column at a time")
        return self.M.col(self.base + int(c))[self.sel][r]
