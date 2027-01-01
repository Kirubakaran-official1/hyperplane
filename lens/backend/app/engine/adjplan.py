"""The Adjustment Research's mutation on the Rust engine (round 70; owner 2026-12-19: "the mutation on the adjustment legs takes more than 40
minutes for 10 lakh … I want 1 crore under 10 minutes … use completely Rust — Python only in the worst case, as the backup").

adjres.AdjMut keeps its genetic search (the genomes, their fitness, the hall) but no candidate is built, normalized or backtested in Python:
each one is a genome on the Rust mutation engine (core/src/gm.rs over the sweep, as engine/gmplan.py for Entry / Exit):

  · the template = the quant + one CLOSE adjustment per "its leg also closes when" place (its condition: a term never true, AND the leg
    entered — so the template trades as the quant does);
  · an adjustment's own condition that reads no leg (an array) → a dynamic condition: the candidate's own terms (those it removes left out,
    exactly as AdjMut.build deletes them and their join) + its genes AND'ed after them;
  · one that reads a leg (worked out minute by minute in the kernel) → it stays, and its GATE (kern.rs Adj.gate) is the candidate's genes
    AND'ed (none: always true); a removed own term is switched off (op 9 / 10, the neutral of its join — the same left to right);
  · a close adjustment's gate = its genes OR'ed (none: never), and its never-true term switched off when it has genes = (genes) AND entered,
    AdjMut.build's own order;
  · the numbers (AdjMut.NK) = the sweep's knobs; the genes = one byte a minute against their levels (gmplan.GmPlan.bucket).
check(): random genomes on Rust = AdjMut._row_g (the Python engine on the built quant) — every row bit for bit, every refusal the same —
or the search keeps the Python path (rows_g) and says why."""
import copy
import ctypes as C

import numpy as np

from . import core, gmplan, optimise as O, sweep
from .sim import Run, reads_legs
from .strategy import normalize
from ..session import of as session_of



def _a(x):
    return x.__array_interface__["data"][0]


class Unsupported(Exception):
    pass


class AdjPlan:
    def __init__(self, am, cores=1):
        from . import adjres as AR
        self.AR = AR
        L = core.LIB
        if L is None or not hasattr(L, "lc_sw_rmtab") or core.VERSION < 31:
            raise Unsupported("the engine core has no adjustment gates")
        gmplan._sigs()
        L.lc_sw_rmtab.argtypes, L.lc_sw_rmtab.restype = [C.c_void_p, C.c_void_p, C.c_size_t], None
        self.am, self.mk, self.lot = am, am.mk, am.lot
        q0 = am.q0
        if len(q0.get("cases") or []) != 1:
            raise Unsupported("more than one case")
        adjs0 = q0["cases"][0].get("adjustments") or []
        # 1 · the template: + a close adjustment per "c" place
        tmpl = copy.deepcopy(q0)
        tadjs = tmpl["cases"][0]["adjustments"]
        self.close_k = {}                                          # T index → its close adjustment's index
        for ti, (kind, k, legs, nm) in enumerate(am.T):
            if kind != "c":
                continue
            if len(tadjs) >= 20:
                raise Unsupported("more than 20 adjustments with the close ones")
            self.close_k[ti] = len(tadjs)
            never = {"left": {"clock": "now"}, "op": "below", "right": {"time": session_of(q0["index"])["open"]}}   # (before the market opens: never)
            tadjs.append({"name": f"Exit of leg {legs[0]} (mutation)"[:60], "when": {"terms": [never, AR._f(legs[0], "entered")],
                          "joins": ["AND"]}, "actions": [{"do": "close", "leg": n} for n in legs]})
        self.tmpl = tmpl
        s0 = normalize(tmpl)
        self.leg_reading = {k: reads_legs(a["when"]) for k, a in enumerate(s0["cases"][0]["adjustments"])}
        # which adjustments the candidates change: "o" places and removals
        self.o_k = sorted({k for (kind, k, _, _) in am.T if kind == "o"})
        self.r_k = sorted({k for k, _ in am.R})
        gates = {}
        for k in self.o_k:
            if self.leg_reading[k]:
                gates[(0, k)] = "and"
        for ti, kc in self.close_k.items():
            gates[(0, kc)] = "or"
        # 2 · the knobs (AdjMut.NK: the adjustments' numbers)
        ks = [{**k, "values": list(vals)} for k, vals in am.NK]
        self.knobs = O.check_knobs(tmpl, ks) if ks else []
        if len(self.knobs) != len(am.NK):
            raise Unsupported("a number the sweep does not take")
        if any("trail" in [str(x) for x in k["path"]] for k in self.knobs):
            raise Unsupported("a trailing stop's numbers (the realism rule per candidate)")
        self.k0 = []
        for k in self.knobs:
            cur = sweep._at(tmpl, k["path"])
            self.k0.append(k["values"].index(min(k["values"], key=lambda x: abs(float(x) - float(cur)))))
        # 3 · the Rust sweep plan of the template (its own check: the template = the Python engine on sample knob settings)
        j2 = {**am.job, "base": tmpl, "knobs": self.knobs or [{"path": ["options", "slippage_pct"], "label": "-", "values": [tmpl["options"].get("slippage_pct", 0)]}],
              "method": "grid", "budget": 1, "realism": None, "check_n": 8}
        if not self.knobs:
            raise Unsupported("no number to vary")                  # (a plan needs a knob; AdjMut always has some — its new legs' SL / TP)
        S = O.Search(j2, self.mk, self.lot)
        S.cache = am.S.cache
        S.cur_t = getattr(am.S, "cur_t", None)
        S.cur = getattr(am.S, "cur", None)
        S.load_cores = max(1, cores)
        S.gates = gates
        self.S = S
        try:
            self.plan = P = sweep.Plan(S)
        except core.Unsupported as e:
            raise Unsupported(f"the template: {e}")
        # 4 · the switchable terms: the removable own terms of leg-reading adjustments, the close adjustments' never-true terms
        r0 = Run(s0, self.mk, self.lot, cache=sweep._IndOnly(am.S.cache), lean=True)
        d0 = r0._kern._case(0)
        cd = d0["cd"]

        def term_ops(k):
            pos = d0["cond_at"][k]
            if int(cd[pos]) not in (2, 3):                          # (3 = touched inside the minute, 2026-12-24)
                return []
            n, p, out = int(cd[pos + 6]), pos + 7, []
            for _ in range(n):
                out.append(p)
                p += 2
                nl = int(cd[p])
                p += 1 + 3 * nl
                nr = int(cd[p])
                p += 1 + 3 * nr
            return out
        rm, self.rm_of = [], {}
        for k, ti in am.R:
            if not self.leg_reading[k]:
                continue
            ops = term_ops(k)
            if ti >= len(ops):
                raise Unsupported("a removable term's place")
            w = s0["cases"][0]["adjustments"][k]["when"]
            js = w.get("joins") or ["AND"] * (len(w["terms"]) - 1)
            jref = js[ti - 1] if ti >= 1 else (js[0] if js else "AND")
            self.rm_of[(k, ti)] = len(rm) // 4
            rm += [0, ops[ti], cd[ops[ti]], 9.0 if jref == "AND" else 10.0]
        self.never_rm = {}
        for ti, kc in self.close_k.items():
            ops = term_ops(kc)
            if not ops:
                raise Unsupported("a close adjustment's place")
            self.never_rm[ti] = len(rm) // 4
            rm += [0, ops[0], cd[ops[0]], 9.0]
        fl = np.array(rm or [0.0], np.float64)
        self.keep = [fl]
        L.lc_sw_rmtab(P.h, _a(fl), len(rm) // 4)
        # 5 · the genes: one byte a minute against their levels (the bank's, worked out once)
        self.genes = am.genes
        D, N = len(self.mk.days), int(getattr(self.mk, "N", 375))
        self.DN = D * N
        sb = copy.deepcopy(q0)
        have, terms = {x["id"] for x in sb.get("indicators") or []}, []
        for i in am.bank:
            g = self.genes[i]
            sb["indicators"] += [copy.deepcopy(x) for x in g.items if x["id"] not in have]
            have |= {x["id"] for x in g.items}
            terms.append({"left": copy.deepcopy(g.operand), "op": "above", "right": {"num": 0}})
        sb["cases"][0]["entry"] = {"terms": terms, "joins": ["OR"] * (len(terms) - 1)}
        n = normalize(sb)
        rg = Run(n, self.mk, self.lot, cache=am.S.cache)
        self.gbytes = {}
        for i, t in zip(am.bank, n["cases"][0]["entry"]["terms"]):
            lv = self.genes[i].levels
            if not lv or len(lv) > 31:
                raise Unsupported("a gene's levels")
            v = np.asarray(rg.operand(t["left"]), np.float64)
            if v.shape[0] != self.DN:
                raise Unsupported("a gene's minutes")
            self.gbytes[i] = gmplan.GmPlan.bucket(v, lv, t["op"] == "at_or_above")   # (the op as normalize reads "above")
        del rg
        dummy = next(iter(self.gbytes.values()))
        ptrs = np.array([_a(self.gbytes.get(i, dummy)) for i in range(len(self.genes))], np.uint64)
        self.keep.append(ptrs)
        # 6 · the dynamic conditions: array-only adjustments (own terms + genes) and the gates
        self.slot = {}
        dyn = []
        for k in sorted(set(self.o_k) | set(self.r_k)):
            if not self.leg_reading[k]:
                self.slot[("own", k)] = len(self.slot)
                dyn += [P._cid[("cases", 0, "adjustments", k, "when")], self.slot[("own", k)]]
        for (gci, gk), cid in P.gate_cid.items():
            self.slot[("gate", gk)] = len(self.slot)
            dyn += [cid, self.slot[("gate", gk)]]
        self.nslot = max(1, len(self.slot))
        da = np.array(dyn or [0, 0], np.int64)
        self.keep.append(da)
        if L.lc_gm_setup(P.h, _a(ptrs), len(ptrs), _a(da), len(dyn) // 2, self.nslot) != 0:
            raise Unsupported("the genes could not be set up")
        self.own_t = {}                                            # array-only adjustment → its own terms' sweep ids, joins
        for k in sorted(set(self.o_k) | set(self.r_k)):
            if not self.leg_reading[k]:
                w = s0["cases"][0]["adjustments"][k]["when"]
                self.own_t[k] = ([P._tid[("cases", 0, "adjustments", k, "when", "terms", t)] for t in range(len(w["terms"]))],
                                 list(w.get("joins") or ["AND"] * (len(w["terms"]) - 1)))
        # 7 · the engine handle (its own fitness is not used: AdjMut.fit on the rows, here in Python)
        goals = np.array([0.0, 1.0], np.float64)
        cur = np.ascontiguousarray(np.asarray(am.cur, np.float64))
        refs = np.zeros((1, 1), np.float64)
        self.keep += [goals, cur, refs]
        self.h = L.lc_gm_new(P.h, _a(goals), 1, 0, _a(cur), len(cur), 0, float(am.S.min_trades), float(am.thr), self.nslot, _a(refs), 0, 1, 0.3)
        if not self.h:
            raise Unsupported("the mutation engine could not start")
        self.width = P.width + 2
        self.ti_of = {}

    # ── a genome (AdjMut's: ("a", T index, gene, op, level) · ("r", R index) · ("n", NK index, value index)) → gm.rs's numbers ──
    def encode(self, gn):
        am = self.am
        knobs = list(self.k0)
        rm = {}
        o_add, c_add = {}, {}
        for x in gn:
            if x[0] == "n":
                knobs[x[1]] = x[2]
            elif x[0] == "r":
                k, ti = am.R[x[1]]
                rm.setdefault(k, set()).add(ti)
            else:
                kind, k, legs, nm = am.T[x[1]]
                t = (1, int(x[2]), 0 if x[3] == "above" else 1, int(x[4]))
                if kind == "o":
                    o_add.setdefault(k, []).append(t)
                else:
                    c_add.setdefault(x[1], []).append(t)
        conds = [None] * self.nslot
        rms = []
        adjs = am.q0["cases"][0]["adjustments"]
        # removals: only when a term not "already in / exited" stays (AdjMut.build)
        eff = {}
        for k, tis in rm.items():
            ts = adjs[k]["when"]["terms"]
            if any(not self.AR._flag(t) for i, t in enumerate(ts) if i not in tis):
                eff[k] = tis
        for k in sorted(set(self.o_k) | set(self.r_k)):
            adds = o_add.get(k, [])
            tis = eff.get(k, set())
            if not self.leg_reading[k]:
                ids, js = self.own_t[k]
                ts, jj = [(0, int(i), 0, 0) for i in ids], list(js)
                for i in sorted(tis, reverse=True):
                    del ts[i]
                    if jj:
                        del jj[max(0, i - 1)]
                # (2026-12-27: also when nothing of it changed — left out, the core read "no condition" = never true, and the check sent the
                # whole mutation to the slow engine whenever a sample only moved a number)
                conds[self.slot[("own", k)]] = (ts + adds, jj + ["AND"] * len(adds))
            else:
                for i in tis:
                    rms.append(self.rm_of[(k, i)])
                if ("gate", k) in self.slot:
                    if adds:
                        conds[self.slot[("gate", k)]] = (adds, ["AND"] * (len(adds) - 1))
                    else:
                        conds[self.slot[("gate", k)]] = ([(0, self.plan.gate_tid[(0, k)], 0, 0)], [])
        for ti, kc in self.close_k.items():
            adds = c_add.get(ti, [])
            if adds:
                conds[self.slot[("gate", kc)]] = (adds, ["OR"] * (len(adds) - 1))
                rms.append(self.never_rm[ti])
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
        out.append(len(rms))
        out += sorted(rms)
        return out

    def eval(self, gs, threads=1):
        """genomes → rows (None: refused or too few trades on the ranked days, as AdjMut._row_g / auto._row_n), and how many passed the check"""
        L = core.LIB
        # the timeframe rule (2026-12-27, O3237): the Rust side does not know it — the versions that break it are refused here, as the
        # Python engine does (before, the check found the difference and the whole mutation went to the slow engine)
        if self.am.tf_rule:
            keep = [i for i, g in enumerate(gs) if self.am.tf_ok_g(g)]
            if len(keep) < len(gs):
                out = [None] * len(gs)
                rows_, ok_ = self.eval_all([gs[i] for i in keep], threads) if keep else ([], 0)
                for i, r_ in zip(keep, rows_):
                    out[i] = r_
                return out, ok_
        return self.eval_all(gs, threads)

    def eval_all(self, gs, threads=1):
        L = core.LIB
        flat, offs = [], [0]
        for g in gs:
            flat += self.encode(g)
            offs.append(len(flat))
        fa = np.array(flat or [0], np.int64)
        oa = np.array(offs, np.int64)
        n = len(gs)
        rows = np.full((max(1, n), self.width), np.nan)
        fit = np.full(max(1, n), np.nan)
        st = np.zeros(max(1, n), np.int32)
        r = L.lc_gm_eval(self.h, _a(fa), _a(oa), n, max(1, threads), _a(rows), _a(fit), _a(st))
        if r != 0:
            raise RuntimeError(f"the mutation core stopped (status {r})")
        tr = O.FIELDS.index("trades")
        out, ok = [], 0
        for k in range(n):
            if st[k] != 1:
                out.append(None)
                continue
            ok += 1
            out.append(None if rows[k][tr] < self.am.S.min_trades else rows[k].copy())
        return out, ok

    def check(self, n=40, seed=5, threads=1):
        """n random genomes on Rust = the Python engine on the built quant (AdjMut._row_g): rows bit for bit, refusals the same"""
        am = self.am
        rng = np.random.default_rng(seed)
        gs, seen = [], set()
        tries = 0
        while len(gs) < n and tries < 50 * n:
            tries += 1
            g = ()
            for _ in range(int(rng.integers(1, 5))):
                g = am.mutate(g, int(rng.integers(1, 4)))
            if g not in seen:
                seen.add(g)
                gs.append(g)
        got, _ = self.eval(gs, threads)
        for k, g in enumerate(gs):
            ok_, ref = sweep._numpy_ref(am._row_g, g)
            a = got[k]
            if not ok_:
                if a is not None:
                    return False, f"sample {k}: the Python engine refuses it, Rust does not"
                continue
            if (a is None) != (ref is None) or (a is not None and not np.array_equal(a, np.asarray(ref, float), equal_nan=True)):
                return False, f"sample {k}: its numbers differ ({am._words(g)[:2]})"
        return True, f"{len(gs)} random versions = the Python engine"

    def free(self):
        if getattr(self, "h", None):
            core.LIB.lc_gm_free(self.h)
            self.h = None
        if getattr(self, "plan", None) is not None:
            self.plan.free()
            self.plan = None
