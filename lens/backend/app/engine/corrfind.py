"""The non-correlated finder (owner 2026-12-13: "every CE quant is correlated … find a good, steady quant in the same segment and type that is NOT
correlated"; 2026-12-30: "the output is not up to the mark … I want the non-correlation as well, top-notch quality … bring the new features of the
mutation and the optimization to it").

Before (stages from the person's own quant): every search began as a copy of the quant it had to be different from, was paid for being "better than
that quant" and only later pushed away from it — on Q742 it answered with 45 % of the profit, twice the worst fall and a loss on the unseen days.

Now, two parts:
  1. Look in different places. Each look is a whole genetic mutation with its own slice of the budget and its own beginning: your quant's own
     conditions once, and ready-made ideas on your quant's own legs that earned on other days than it did (ideas(): trend, breakout, momentum, and
     the opposite — buying a dip). Each is judged by the pass-all score (genmut.fit_strong) against YOUR quant's profit, fall and trade count, less
     the correlation.
  2. The best one is made better in turns: the genetic optimization (tunes, removes a fade, fewer trades) and the genetic mutation (new ideas). A
     step is kept only when it is really better BESIDE your quant (worth()). Two steps without a gain → the next best different one is tried.

worth() — how good a quant is beside yours: the gates first (its days do not follow yours, on the learned days and over the whole period; it earns on
the unseen days and does not fade; its worst year; a proper trade count; the ticked conditions), then one number on the learned days: how much
better the two together are than yours alone, at equal risk (Sharpe, profit ÷ worst fall), its own Kelly and its own profit.

"Do not follow" is measured day by day AND week by week, the higher one counts (auto.corr_two). The legs are never changed. The run's place is kept
after every step (state file): Pause, Resume and a restart of the engine carry on from the last finished step."""
import copy
import math
import os
import pickle
import re
import time

import numpy as np

from . import auto as A, genmut as G, lines as LN, optimise as O, years as Y
from .sim import Cancelled, Paused, Run
from .strategy import Invalid, normalize

LOOK = 0.55                     # the looks' share of the budget
MIN_LOOK = 8000                 # settings a look needs at least
MIN_STEP = 6000
WALK_MISS = 2                   # steps in a row that kept nothing → the next quant
MAX_WALKS = 3
MAX_STEPS = 12
CORR_EPS = 0.02                 # above the target by at most this on the learned days …
CORR_ALL = 0.10                 # … and by this over the whole period
TIE = 0.01                      # two quants this close in the number are as good as equal beside yours (a step needs as much to be kept)
DEEPER = 1.05                   # its own worst fall against your quant's: a hair deeper is not a warning
TRADES = (0.4, 2.0)             # a proper trade count: between these × your quant's
FOUND = 10                      # different quants shown
SAME = 0.60                     # two of them moving together more than this: only the better one is shown
IDEA_SECONDS = 25

SAY = {"genmut": "New ideas", "smart": "Tuning", "fade": "Tuning · no fade", "trades": "Tuning · fewer trades"}


# ── small helpers (steps.py and agent.py read these too) ──
def _legs_sig(s):
    return [[(g.get("segment"), g.get("cp"), g.get("action"), g.get("expiry"), g.get("script")) for g in c.get("legs") or []] for c in s.get("cases") or []]


def _pick(rep):
    """the stage's chosen setting: (quant, its row in the report) — None when the stage found nothing better than its start"""
    b = rep["summary"].get("robust") or rep["summary"].get("best")
    if not b:
        return None, None
    a = rep["auto"]
    q = O.apply(a["base"], a["knobs"], b["combo"])
    row = next((x for x in rep.get("top") or [] if x["combo"] == b["combo"]), None) or b
    return q, row


def _num(d, k, default=0.0):
    try:
        v = (d or {}).get(k)
        return default if v is None else float(v)
    except (TypeError, ValueError):
        return default


def _weak(row):
    oo, i_ = row.get("oos") or {}, row.get("is") or {}
    oos_p, is_p = _num(oo, "profit"), _num(i_, "profit")
    if oos_p <= 0 or bool(row.get("fade")):
        return True
    return bool(is_p > 0 and i_.get("days") and oo.get("days") and oos_p / max(1, _num(oo, "days")) < 0.5 * is_p / max(1, _num(i_, "days")))


# ── how good a quant is beside yours ──
def _sharpe(d):
    sd = float(d.std())
    return float(d.mean()) / sd * math.sqrt(252) if sd > 0 else 0.0


def _fall(d):
    c = np.concatenate([[0.0], np.cumsum(d)])
    return float((np.maximum.accumulate(c) - c).max())


def _ratio(a, b, lo=-1.0, hi=1.0):
    """ln(a ÷ b), both at least a little above zero, kept within lo … hi"""
    return max(lo, min(hi, math.log(max(a, 0.05) / max(b, 0.05))))


class Beside:
    """your quant(s) on the search's days, and every quant found read beside them"""

    def __init__(self, job, mk, lot, years=True):
        self.job, self.mk, self.lot = job, mk, lot
        self.S = S = O.Search({**{k: v for k, v in job.items() if k not in ("focus", "must", "_views")}, "knobs": [], "method": "grid", "budget": 1, "target": "score",
                               "goals": [g for g in job.get("goals") or [] if g in O.GOALS] or ["smooth", "drawdown", "profit"]}, mk, lot)
        self.sp, self.D = S.split, len(S.days)
        self.target = float(job["corr"].get("target", 0.3))
        self.now = self._read(job["base"])                         # the quant the finder was opened from: its numbers are the measure
        S.cur, S.cur_t = self.now["r"], self.now["t"]
        S.cache.pin()
        self.refd = A.refs_of(job, S, mk, lot)
        self.rf = np.sum(self.refd, axis=0)
        self.year = Y.of(S, job["base"]) if years else None
        self.focus, self.must, self.tg = job.get("focus") if job.get("focus") in O.GOALS else None, O.musts(job), O.targets(job) or {}

    def _read(self, q):
        S = self.S
        t = S.counted(Run(normalize(q), self.mk, self.lot, cache=S.cache, lean=True).run())
        r = S.row(*t)
        return {"t": t, "r": r, "d": np.bincount(t[0], weights=t[1], minlength=self.D).astype(np.float64)}

    def corr(self, d):
        """(learned days, whole period): the highest with any of your quants"""
        return (max(A.corr_two(d[:self.sp], x[:self.sp]) for x in self.refd), max(A.corr_two(d, x) for x in self.refd))

    def gain(self, d):
        """what it adds beside yours on the learned days, at equal risk"""
        sp = self.sp if not self.S.nuf else self.D
        a, b = self.rf[:sp], d[:sp]
        sa, sb = float(a.std()), float(b.std())
        if not (sa > 0 and sb > 0):
            return -1.0
        mix = a / sa + b / sb
        return 0.55 * _ratio(_sharpe(mix), _sharpe(a)) + 0.45 * _ratio(float(mix.sum()) / max(_fall(mix), 1e-9), float((a / sa).sum()) / max(_fall(a / sa), 1e-9))

    def trades(self):
        """(fewest, most) trades over the whole period that still are a proper number beside your quant"""
        n0, tn = max(1.0, float(self.now["r"][2 * O.NF + O.FIELDS.index("trades")])), self.tg.get("trades")
        return (0.8 * tn, 1.2 * tn) if tn else (max(float(self.job.get("min_trades") or 1), TRADES[0] * n0), max(TRADES[1] * n0, 60.0))

    def worth(self, q, quick=False):
        """→ {"q", "d", "corr", "corr_all", "row", "bad": [what is not good, in words], "v": the number, "key"} — None: not a valid quant"""
        try:
            x = self._read(q)
        except Invalid:
            return None
        S, r, d = self.S, x["r"], x["d"]
        al, is_, oos = O.dic(r[2 * O.NF:3 * O.NF]), O.dic(r[:O.NF]), O.dic(r[O.NF:2 * O.NF])
        fade = S.tags(r)[0]
        row = {"all": al, "is": is_, "oos": oos, "fade": bool(fade)}
        now = O.dic(self.now["r"][2 * O.NF:3 * O.NF])
        c, ca = self.corr(d)
        v = self.gain(d)
        jp = 2 * O.NF if S.nuf else 0                              # (the part it is judged by)
        g = lambda rr, k: float(rr[jp + O.FIELDS.index(k)])                                 # noqa: E731
        me = self.now["r"]
        v += 0.25 * _ratio(1 + max(g(r, "kelly"), 0.0), 1 + max(g(me, "kelly"), 0.0))
        v += 0.25 * _ratio(g(r, "profit"), max(g(me, "profit"), 1.0))      # (a small quant with no link at all is worth less than a good one under the target)
        for k, wt in ((self.focus, 0.35), *((m, 0.1) for m in self.must)):
            if k:
                f, sg = O.GOALS[k][0], O.GOALS[k][1]
                v += wt * sg * _ratio(max(g(r, f), 0.0) + 1e-9, max(g(me, f), 0.0) + 1e-9)
        v -= 0.05 * max(0.0, c)
        lo, hi = self.trades()
        bad, checks = [], []                                       # checks: [key, met?, what the page says] — every one, in the page's order

        def check(key, ok, good, wrong):
            checks.append([key, bool(ok), good])
            if not ok:
                bad.append(wrong)
        check("corr", c <= self.target + CORR_EPS and ca <= self.target + CORR_ALL, "Moves on its own", "its days follow your quant's")
        check("profit", al["profit"] > 0, "Makes money over the whole period", "no profit over the whole period")
        check("unseen", not _weak(row), "Good on the unseen days, not fading", "weak on the unseen days or fading lately")
        check("trades", lo <= al["trades"] <= hi, "A proper number of trades", "too few trades" if al["trades"] < lo else "too many trades")
        if "drawdown" not in self.must and self.focus != "drawdown":   # (owner: "very less drawdown" — ticked as a condition it must even be smaller)
            y_dd = _num(now, "max_dd")
            check("fall", al["max_dd"] <= max(DEEPER * y_dd, 0.0), "Its worst fall is no deeper than yours", f"a deeper worst fall than yours (₹{al['max_dd']:,.0f} against ₹{y_dd:,.0f})")
        if "kelly" in self.tg:
            check("kelly", al["kelly"] >= self.tg["kelly"] - 1e-9, f"Kelly at least {self.tg['kelly']:g}", f"Kelly below {self.tg['kelly']:g}")
        for m in self.must:
            check(f"must-{m}", O.met(m, lambda k: _num(al, k), lambda k: _num(now, k), O.targets(self.job)), O.GOAL_SAY[m][:1].upper() + O.GOAL_SAY[m][1:], f"not met: {O.GOAL_SAY[m]}")
        yr = None
        if not quick:
            yr = Y.of(S, q)
            if self.job.get("aim") != "fade":
                # (a year with a small loss is not a bad year: up to a quarter of your quant's own worst fall)
                low, mine = Y.worst(yr, True), Y.worst(self.year, True) if self.year else 0.0
                check("year", low >= min(0.0, mine, -0.25 * float(self.now["r"][2 * O.NF + O.FIELDS.index("max_dd")])), "No bad year", f"a bad year (a loss of ₹{abs(low):,.0f})")
        far = c <= self.target + CORR_EPS and ca <= self.target + CORR_ALL
        return {"q": q, "d": d, "corr": c, "corr_all": ca, "row": row, "years": yr, "bad": bad, "checks": checks, "v": v, "key": (far, -len(bad), v)}


# ── the beginnings: ready-made ideas on your quant's own legs ──
FLIPPED = {"above": "below", "below": "above"}


def _bare(base):
    """your quant without its Entry's conditions (legs, stop loss, exit, times stay)"""
    q = copy.deepcopy(base)
    for c in q["cases"]:
        c["entry"] = {"terms": [], "joins": []}
    used = A.used_ids(q)
    q["indicators"] = [x for x in q.get("indicators") or [] if x["id"] in used]
    return q


def ideas(B, say=None):
    """[(name, quant, its worth)] — every ready-made check as a quant of its own (and turned round: a dip instead of a breakout), each run once
    on your legs; the ones that earned beside your quant first, one of a family"""
    base = B.job["base"]
    bare, t0 = _bare(base), time.monotonic()
    out = []
    for fam, name, inds, terms in LN.each(A._setups, bare, B.job.get("lines"), A.kind_of(base)):
        if fam in ("time", "late") or not terms:
            continue
        for turned in (False, True):
            ts = copy.deepcopy(terms)
            if turned:
                if len(ts) > 1 or ts[0].get("op") not in FLIPPED:
                    continue
                ts[0]["op"] = FLIPPED[ts[0]["op"]]
            q = copy.deepcopy(bare)
            have = {x["id"] for x in q["indicators"]}
            q["indicators"] += [copy.deepcopy(x) for x in inds if x["id"] not in have]
            for c in q["cases"]:
                c["entry"] = {"terms": copy.deepcopy(ts), "joins": ["AND"] * (len(ts) - 1)}
            if time.monotonic() - t0 > IDEA_SECONDS:
                break
            if say and not say(f"Trying ready-made ideas on your quant's legs · {len(out) + 1}"):
                raise Cancelled()
            w = B.worth(q, quick=True)
            if w is not None and w["row"]["all"]["trades"] >= 20:
                # (an idea alone need not earn yet: what counts is how it moves beside yours and what it earns for its ups and downs)
                k = B.gain(w["d"]) - max(0.0, w["corr"] - B.target)
                out.append((k, (fam, turned), ("The other way round: " if turned else "") + name, q))
    out.sort(key=lambda x: -x[0])
    pick, fams = [], set()
    for _, f, n, q in out:
        if f not in fams:
            fams.add(f)
            pick.append((n, q))
    return pick


def _looks_n(b):
    return 1 if b < 3 * MIN_LOOK / LOOK else 3 if b < 3_00_000 else 4 if b < 20_00_000 else 6


# ── the run's place: kept after every step ──
def state_path(run_id):
    from .sweep import work_dir
    return os.path.join(work_dir(), f"cf_run{run_id}.state")


def _save(run_id, st):
    if run_id is None:
        return
    p = state_path(run_id)
    try:
        with open(p + ".tmp", "wb") as f:
            pickle.dump(st, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(p + ".tmp", p)
    except OSError as e:
        print(f"corrfind: the place could not be kept ({e})", flush=True)


def _load(run_id, sig):
    try:
        with open(state_path(run_id), "rb") as f:
            st = pickle.load(f)
        return st if st.get("sig") == sig else None
    except (OSError, EOFError, pickle.UnpicklingError, AttributeError, KeyError, ValueError):
        return None


def _drop(run_id):
    if run_id is not None:
        for p in (state_path(run_id), G.journal_path(run_id), A.journal_path(run_id)):
            try:
                os.remove(p)
            except OSError:
                pass


def _brief(w):
    al = w["row"]["all"]
    return {"profit": _num(al, "profit"), "kelly": _num(al, "kelly"), "trades": int(_num(al, "trades")), "max_dd": _num(al, "max_dd"), "oos": _num(w["row"]["oos"], "profit"),
            "fade": bool(w["row"].get("fade")), "corr": round(w["corr"], 3), "corr_all": round(w["corr_all"], 3)}


def _next(st, B, n_all):
    """the next step from the run's place → {"eng", "q", "share", "why", "name", "aim", "focus", "seed", "look"} — None: done"""
    left = n_all - st["used"]
    k = len(st["stages"])
    if st["look"] < len(st["starts"]):
        n = len(st["starts"]) - st["look"]
        share = int(min(left, max(0, LOOK * n_all - st["used"]) / n)) if len(st["starts"]) > 1 else int(LOOK * n_all)
        name, q = st["starts"][st["look"]]
        return {"eng": "genmut", "q": q, "share": max(share, min(left, 4000)), "why": name, "seed": 29 + 17 * st["look"], "look": True, "what": f"Look {st['look'] + 1}"}
    if left < MIN_STEP or k >= MAX_STEPS + len(st["starts"]):
        return None
    w = st["walk"]
    if w is None or w["miss"] >= WALK_MISS:
        if st["walks"] >= MAX_WALKS:
            return None
        nxt = next((x for x in sorted(st["pool"], key=lambda x: x["key"], reverse=True)
                    if not any(A.corr_two(x["d"][:B.sp], d[:B.sp]) > SAME for d in st["walked"]) or not st["walked"]), None)
        if nxt is None or (st["best"] is not None and nxt["key"][:2] < st["best"]["key"][:2]):
            return None
        st["walk"] = w = {"w": nxt, "miss": 0, "last": "genmut", "fade": 0, "trades": 0, "tuned": False}
        st["walked"].append(nxt["d"])
        st["walks"] += 1
    share = max(MIN_STEP, int((1 - LOOK) * n_all / 4))
    if left - share < MIN_STEP:
        share = left
    share = min(share, left)
    p = {"q": w["w"]["q"], "share": int(share), "seed": 101 + k, "look": False}
    row = w["w"]["row"]
    if _weak(row) and w["fade"] < 1:
        return {**p, "eng": "smart", "aim": "fade", "what": SAY["fade"], "why": "weak on the unseen days or fading lately"}
    if "too many trades" in w["w"]["bad"] and w["trades"] < 1:
        return {**p, "eng": "smart", "focus": "trades", "what": SAY["trades"], "why": "far more trades than your quant"}
    if w["last"] == "genmut" and not w["tuned"]:
        return {**p, "eng": "smart", "what": SAY["smart"], "why": "its numbers and what it does not need"}
    return {**p, "eng": "genmut", "what": SAY["genmut"], "why": "new conditions on the best one so far"}


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, say=None):
    t0 = time.monotonic()
    n_all = int(job.get("budget") or 0)
    if not (job.get("corr", {}).get("refs") or job.get("corr", {}).get("series")):
        raise Invalid("The non-correlated finder needs at least one quant to compare with")
    rid = job.get("_run_id")
    base0, legs0 = copy.deepcopy(job["base"]), _legs_sig(job["base"])
    tell = (lambda t: say(t) is not False) if say else (lambda t: True)
    tell("Reading your quant day by day")
    B = Beside(job, market, lot)
    sig = (n_all, repr(base0), repr(job["corr"].get("target")), repr(job.get("goals")), repr(job.get("focus")), repr(job.get("must")))
    st = _load(rid, sig) if rid is not None else None
    carried = st is not None
    if st is None:
        starts = [("your quant's own conditions, changed until its days differ", base0)]
        n = _looks_n(n_all)
        if n > 1:
            got = ideas(B, lambda t: say(t) if say else True)[:n - 1]
            starts = [*got, *starts]                               # (the ideas first: your own quant's surroundings are the likeliest to follow it)
        st = {"sig": sig, "used": 0, "stages": [], "starts": starts, "look": 0, "pool": [], "best": None, "best_rep": None, "first": None, "walk": None, "walks": 0,
              "walked": [], "secs": 0.0}
        _save(rid, st)
    me = B.now["r"]
    F = lambda k: float(me[O.FIELDS.index(k)])                                              # noqa: E731
    yrs = max(1, B.sp) / 250.0
    dd = max(1.0, F("max_dd"))
    npy = F("trades") / yrs
    # the pass-all score's references: what YOUR quant earns and loses in a year, its trade count (genmut._strong_par's own places)
    strong = {"0": max(F("profit") / yrs, 2.0 * dd), "1": dd, "2": max(12.0, 0.6 * npy), "3": max(30.0, 1.5 * npy)}
    spent0 = st["secs"]
    while True:
        p = _next(st, B, n_all)
        if p is None:
            break
        el = time.monotonic() - t0 + spent0
        if st["stages"] and el > seconds - 90:
            break
        base_n, k = st["used"], len(st["stages"])
        lab, hi, stop = f"Step {k + 1} · {p['what']}", [base_n], [False]

        def prog(d, _p, _h=hi, _b=base_n, _s=stop):
            _h[0] = max(_h[0], _b + d)
            ok = progress(_h[0], max(n_all, _h[0])) if progress else True
            _s[0] = _s[0] or ok is False
            return ok

        def say_(text, d=0, pl=0, _h=hi, _b=base_n, _l=lab, _s=stop):
            if pl:
                _h[0] = max(_h[0], _b + d)
            ok = say(f"{_l} · {text}", _h[0] if pl else 0, max(n_all, _h[0]) if pl else 0) if say else True
            _s[0] = _s[0] or ok is False
            return ok

        j = {key: v for key, v in job.items() if key not in ("_gm_resume", "_sm_resume", "focus", "must", "trades_cap", "steps")}
        j.update(base=copy.deepcopy(p["q"]), budget=int(p["share"]), knobs=[], method="genmut" if p["eng"] == "genmut" else "smartauto", seed=p["seed"], aim=p.get("aim", "better"))
        if p["eng"] == "genmut":
            j.update(search="strong", _strong=strong, _trades_now=F("trades"))
            goals = [job.get("focus"), *(job.get("must") or [])] if job.get("focus") else job.get("goals") or []
            j["goals"] = [g for g in goals if g in O.GOALS] or ["smooth", "drawdown", "profit"]
        elif p.get("focus"):
            j.update(focus=p["focus"], goals=[p["focus"]])
        elif job.get("focus") and p.get("aim") != "fade":
            j.update(focus=job["focus"], must=[], goals=[job["focus"]])
        if st["pool"] or st["look"] < 2:                           # the searches count only quants with a proper number of trades (their share on the learned days);
            j["min_trades"] = max(int(job.get("min_trades") or 1), int(B.trades()[0] * B.sp / max(1, B.D)))      # two looks without any: back to your own floor
        if p["look"]:
            j["only_better"] = False                               # (a different quant need not beat the idea it began from in every way)
        if carried and st.get("paused"):                           # the step the pause fell in: its own journal carries it on
            jp = (G if p["eng"] == "genmut" else A).journal_path(rid)
            if os.path.exists(jp):
                j["_gm_resume" if p["eng"] == "genmut" else "_sm_resume"] = True
        carried, st["paused"] = False, False
        say_("starting")
        secs = min(max(300.0, (seconds - el) * p["share"] / max(1, n_all - base_n) * 1.6), max(60.0, seconds - el))
        rep, err = None, ""
        try:
            rep = (G if p["eng"] == "genmut" else A).run(j, market, lot, prog, int(secs), cores=cores, keep=keep, say=say_)
        except Paused:
            st["paused"], st["secs"] = True, time.monotonic() - t0 + spent0
            _save(rid, st)
            raise Paused(hi[0]) from None
        except Invalid as e:
            err = str(e)
        if stop[0]:
            raise Cancelled()
        for f in ((G, A) if rid is not None else ()):              # (a finished step's journal is not the next one's)
            try:
                os.remove(f.journal_path(rid))
            except OSError:
                pass
        tested = int(rep["summary"].get("tested_all") or 0) if rep else 0
        st["used"] = base_n + (max(tested, hi[0] - base_n) or p["share"])
        x = {"step": k + 1, "what": p["what"], "engine": p["eng"], "why": p["why"], "budget": int(p["share"]), "tested": tested, "look": p["look"]}
        if rep is not None and st["first"] is None and p["q"] == base0:
            st["first"] = {key: rep.get(key) for key in ("current", "cur_equity", "mc_now", "years")}
        q, _ = _pick(rep) if rep else (None, None)
        w = B.worth(G.relabel(q)) if q is not None and _legs_sig(q) == legs0 else None
        cand, more = [w] if w is not None else [], []
        for h in ((rep or {}).get("genmut") or {}).get("hall") or []:      # the search's other quants: they may be the better beginning, or shown
            if _legs_sig(h["quant"]) == legs0 and (h.get("corr") is None or h["corr"] <= B.target + 0.1):
                more.append(h["quant"])
        for hq in more[:8]:
            hw = B.worth(G.relabel(hq))
            if hw is not None:
                cand.append(hw)
        for c_ in cand:
            c_["step"] = k + 1
        st["pool"] += cand
        w = max(cand, key=lambda z: z["key"], default=None)        # (the search chose without your quant beside it: the best of what it found counts)
        if w is not None:
            x.update(_brief(w))
            x["bad"] = w["bad"]
        best = st["best"]
        if p["look"]:
            st["look"] += 1
            kept = w is not None and (best is None or w["key"] > best["key"])
            x["text"] = "Nothing found" if w is None else "Best so far" if kept else "Found — another one is better beside your quant"
        else:
            wk = st["walk"]
            wk["last"] = p["eng"]
            wk["fade"] += p.get("aim") == "fade"
            wk["trades"] += p.get("focus") == "trades" and p["what"] == SAY["trades"]
            up = w is not None and (w["key"][:2] > wk["w"]["key"][:2] or (w["key"][:2] == wk["w"]["key"][:2] and w["v"] > wk["w"]["v"] + TIE))
            if up:
                wk.update(w=w, miss=0, tuned=p["eng"] == "smart")
            else:
                wk["miss"] += 1
                wk["tuned"] = wk["tuned"] or p["eng"] == "smart"
            kept = up and (best is None or w["key"] > best["key"])
            x["text"] = "Kept" if up else f"Not kept — {err or 'nothing better was found' if w is None else (w['bad'] or ['not better beside your quant'])[0]}"
        x["kept"] = bool(kept)
        if kept:
            st["best"], st["best_rep"] = w, rep
        st["stages"].append(x)
        st["pool"] = sorted(st["pool"], key=lambda z: z["key"], reverse=True)[:60]
        rep = None
        st["secs"] = time.monotonic() - t0 + spent0
        _save(rid, st)
        from .agent import give_back                               # (agent.py reads this module's helpers: not at the top)
        give_back()
    if st["best_rep"] is None:
        raise Invalid("No quant moving on its own was found — give it a bigger budget or a higher correlation target")
    tell("Putting the result together")
    rep, best = st["best_rep"], st["best"] = st["best_rep"], _final(st["pool"], B)
    _against(rep, st["first"] or _first(B), base0, job)
    if best.get("years"):
        rep["years"] = {**(rep.get("years") or {}), **best["years"], "now": B.year, "grade": Y.grade(best["years"], B.year)}
    rep["corr"] = A.corr_report(best["d"], B.refd, B.S.days, B.sp, job["corr"].get("names") or [], B.target)
    now = O.dic(me[2 * O.NF:3 * O.NF])
    st["stages"][best["step"] - 1]["best"] = True
    rep["corrfind"] = {"v": 2, "stages": st["stages"], "target": B.target, "budget": n_all, "used": st["used"], "extra": max(0, st["used"] - n_all), "found": found(st, B),
                       "original": {key: now.get(key) for key in ("profit", "kelly", "trades", "max_dd", "sharpe")}, "same_type": True, "bad": best["bad"], "checks": best["checks"],
                       "start_corr": round(max(A.corr_two(B.now["d"][:B.sp], x[:B.sp]) for x in B.refd), 3), "ok": not best["bad"], "looks": len(st["starts"]),
                       "entry": _says(best["q"], "entry"), "exit": _says(best["q"], "exit"), "seconds": round(st["secs"], 1)}
    rep["summary"]["tested_all"] = st["used"]
    rep["summary"]["pick_holds"] = bool(O.holds(best["row"]["is"], best["row"]["oos"]))     # (the list of optimizations speaks of the pick, not of the last search's own favourite)
    if job.get("_own_slip") is not None and abs(float((base0.get("options") or {}).get("slippage_pct") or 0) - float(job["_own_slip"])) > 1e-9:
        try:
            _own(rep, best["q"], job, market, lot, float(job["_own_slip"]))
        except Invalid as e:                                       # (only the switch on the page is missing then)
            print(f"corrfind: no numbers at the page's own slippage ({e})", flush=True)
    _drop(rid)
    return rep


def _own(rep, pick, job, mk, lot, slip):
    """the same quants at the slippage of the quant's own page (the search judged after its own): rep["corr"]["own"], rep["corrfind"]["found"][i]["own"]"""
    at = lambda q: {**q, "options": {**(q.get("options") or {}), "slippage_pct": slip}}     # noqa: E731
    B = Beside({**job, "base": at(job["base"])}, mk, lot, years=False)
    w = B.worth(at(pick), quick=True)
    rep["corr"]["own"] = {**A.corr_report(w["d"], B.refd, B.S.days, B.sp, [], B.target), "slip": slip, "row": {k: w["row"][k] for k in ("all", "oos")},
                          "now": O.dic(B.now["r"][2 * O.NF:3 * O.NF]), "now_oos": _num(O.dic(B.now["r"][O.NF:2 * O.NF]), "profit")}
    for f in rep["corrfind"]["found"]:
        w = B.worth(at(f["quant"]), quick=True)
        c = A.corr_report(w["d"], B.refd, B.S.days, B.sp, [], B.target, curve=False)
        f["own"] = {**_brief(w), "together": c["together"], "pick": c["pick"], "weeks": c["weeks"], "curve": _line(w["d"])}


def _final(pool, B):
    """the pick: the best key of everything seen — and among those as good as equal beside yours (within TIE), the one that is the better quant itself: more profit and a higher
    Kelly on the days it is judged by, as long as its own worst fall is no deeper than yours there (or than the first one's)"""
    top = max(pool, key=lambda z: z["key"])
    jp = "all" if B.S.nuf else "is"
    me = O.dic(B.now["r"][2 * O.NF:3 * O.NF] if B.S.nuf else B.now["r"][:O.NF])
    f = lambda w, k: _num(w["row"][jp], k)                                                  # noqa: E731
    cap = max(f(top, "max_dd"), _num(me, "max_dd"))
    near = [w for w in pool if w is top or (w["key"][:2] == top["key"][:2] and w["v"] >= top["v"] - TIE and f(w, "max_dd") <= cap
                                            and f(w, "profit") >= f(top, "profit") and f(w, "kelly") >= f(top, "kelly"))]
    return max(near, key=lambda w: (_ratio(f(w, "profit"), max(f(top, "profit"), 1.0)) + _ratio(1 + max(f(w, "kelly"), 0.0), 1 + max(f(top, "kelly"), 0.0)), w["key"]))


def _says(q, side):
    """the conditions in words: "ADX 14 is below 35" (not "ADX 14 adx is …"), "Today's CPR is wide" (a yes / no value), "or …" where it is an OR"""
    def words(t):
        o, op = t.get("left") or {}, t.get("op")
        txt = A.term_text(q, t)
        out = o.get("out") if "ind" in o else None
        if out and out != "value":
            nm = A._nm(q, o["ind"])
            if out in ("wide", "narrow") and op in ("above", "below") and not o.get("ago"):
                base = nm[:-len(f" is {out}")] if nm.lower().endswith(f" is {out}") else nm
                return f"{base} is {'' if op == 'above' else 'not '}{out}"
            if out.lower() in re.split(r"[^a-z0-9]+", nm.lower()):
                txt = txt.replace(f"{nm} {out}", nm, 1)
        return txt
    cd = q["cases"][0].get(side) or {}
    ts, js = cd.get("terms") or [], cd.get("joins") or []
    return [("or " if i and i - 1 < len(js) and str(js[i - 1]).upper() == "OR" else "") + words(t) for i, t in enumerate(ts)]


def found(st, B):
    """the different quants it found, the best beside yours first: none moves with one shown above it"""
    out = [st["best"]]                                             # (the pick first, also when nothing reached the target)
    for w in sorted(st["pool"], key=lambda z: z["key"], reverse=True):
        if len(out) >= FOUND:
            break
        if w is st["best"]:
            continue
        if not w["key"][0] or w["row"]["all"]["profit"] <= 0 or _weak(w["row"]) or _spent(w):
            continue                                               # (a loss on the unseen days, a fade, or nothing left after slippage is nothing to offer)
        if any(A.corr_two(w["d"], x["d"]) > SAME for x in out):
            continue
        out.append(w)
    rep = []
    for w in out:
        c = A.corr_report(w["d"], B.refd, B.S.days, B.sp, [], B.target, curve=False)
        rep.append({"quant": G.tidy(copy.deepcopy(w["q"])), **_brief(w), "bad": w["bad"], "checks": w["checks"], "pick": c["pick"], "whole": c["whole"], "entry": _says(w["q"], "entry"), "exit": _says(w["q"], "exit"),
                    "together": c["together"], "weeks": c["weeks"], "curve": _line(w["d"]), "best": w is st["best"]})
    return rep


def _spent(w):
    """thousands of small trades that only earn while slippage is not counted: its years after slippage add up to no profit"""
    y = w.get("years")
    return bool(y) and sum(x[1] for k in ("learned", "unseen") for x in y.get(k) or []) <= 0


def _line(d, n=120):
    """a quant's running profit on its traded days, at most n points (the highest and the lowest always)"""
    tr, cm = np.flatnonzero(d), np.cumsum(d)
    if len(tr) > n:
        tr = tr[np.unique(np.concatenate([np.linspace(0, len(tr) - 1, n - 2).round().astype(int), [int(np.argmax(cm[tr])), int(np.argmin(cm[tr]))]]))]
    return [[int(i), int(round(float(cm[i])))] for i in tr]


def _first(B):
    """your quant's own part of a report (no look began from it)"""
    r, (di, pnl) = B.now["r"], B.now["t"]
    S, d = B.S, (lambda a: O.dic(r[a:a + O.NF]))
    cm, tr = np.cumsum(B.now["d"]), np.bincount(di, minlength=B.D) > 0
    return {"current": {"all": d(2 * O.NF), "is": d(0), "oos": d(O.NF), "prev": d(S.ro), "recent": d(S.ro + O.NF), "fade": S.tags(r)[0]},
            "cur_equity": [[i, round(float(cm[i]), 2)] for i in range(B.D) if tr[i]], "mc_now": O.monte_carlo(pnl, np.random.default_rng(7)), "years": {"now": B.year}}


def _against(rep, first, base0, job):
    from .steps import _against as f
    f(rep, first, base0, job)
