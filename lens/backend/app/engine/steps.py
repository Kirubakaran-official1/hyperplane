"""Step by step with both engines (owner 2026-12-26: "optimize, add one new idea, check it, repeat … really new quants without over-fitting").

The person's own quant is improved in small steps instead of one large search:
  1. the genetic optimization (auto.py) tunes and simplifies the best quant so far; the genetic mutation (genmut.py) tries new ideas on it.
     They take turns, each with its own slice of the budget (a quant already tuned without a gain gets new ideas only).
  2. A step is KEPT only when its pick is better than the best so far over the whole period (agent.better: the goal, no fade, held on the
     unseen days) AND survives the worst-year test after slippage (years.py): every year made money, or its worst year is no worse.
  3. Not kept → back to the best so far, and the other engine tries (another seed, so it does not walk the same way again).
  4. MISS_MAX steps in a row that kept nothing → it stops; what is left of the budget is not used (more tries only find luck).
Deep research (agent.py) does the same from the templates; this starts from your quant and never leaves it."""
import copy
import time

from . import auto as A, genmut as G, optimise as O, years as Y
from .agent import MIN_STEP, STEP_MAX, better, give_back, step_size
from .corrfind import _legs_sig, _num, _pick
from .sim import Cancelled, Paused
from .strategy import Invalid

STEPS = 6                       # the budget is walked in about this many steps
MISS_MAX = 3
MAX_STEPS = 12
ENGINE = {"genmut": "New ideas", "smart": "Tuning"}


def _brief(row, years):
    al = row.get("all") or {}
    return {"profit": _num(al, "profit"), "kelly": _num(al, "kelly"), "trades": int(_num(al, "trades")), "max_dd": _num(al, "max_dd"),
            "oos": _num(row.get("oos"), "profit"), "worst": round(Y.worst(years, True), 2) if years else None}


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, say=None):
    t0, B = time.monotonic(), int(job["budget"])
    base0 = copy.deepcopy(job["base"])
    legs0 = _legs_sig(base0)
    prio = "steady" if job.get("aim") == "fade" else job.get("focus") or "better"
    share0 = max(MIN_STEP, B // STEPS)
    must, tg, row0 = O.musts(job), O.targets(job), None               # the ticked conditions: always against the quant the run began from
    best_q, best_rep, best_row, best_y = base0, None, None, None
    first = None                                                   # the first step's report: your quant now, its line, its Monte Carlo
    used, stages, misses, last, stop, tuned = 0, [], 0, "genmut", [False], False
    while used <= B - MIN_STEP and misses < MISS_MAX and len(stages) < MAX_STEPS:
        k, elapsed = len(stages), time.monotonic() - t0
        if k and elapsed > seconds - 120:
            break
        eng = "smart" if last == "genmut" and not tuned else "genmut"   # (tuning the same quant again gives the same answer: once each)
        share = min(step_size(B - used, STEP_MAX), share0 if B - used >= share0 + MIN_STEP else B - used)
        if share < MIN_STEP:
            break
        base_n, hi, lab = used, [used], f"Step {k + 1} · {ENGINE[eng]}"

        def prog(d, p, _b=base_n, _h=hi):
            _h[0] = max(_h[0], _b + d)
            ok = progress(_h[0], max(B, _h[0])) if progress else True
            stop[0] = stop[0] or ok is False or ok == "pause"
            return False if ok == "pause" else ok

        def say_(text, d=0, p=0, _b=base_n, _l=lab, _h=hi):
            if p:
                _h[0] = max(_h[0], _b + d)
            ok = say(f"{_l} · {text}", _h[0] if p else 0, max(B, _h[0]) if p else 0) if say else True
            stop[0] = stop[0] or ok is False or ok == "pause"
            return False if ok == "pause" else ok

        j = {key: v for key, v in job.items() if key not in ("_gm_resume", "_sm_resume", "_run_id", "budget", "base", "steps", "trades_cap")}
        j.update(base=copy.deepcopy(best_q), budget=int(share), knobs=[], method="genmut" if eng == "genmut" else "smartauto", seed=int(job.get("seed") or 29) + k)
        if best_rep is not None:                                   # they are met already: this step only has to keep what is good (its own check:
            j["must"] = []                                         # the engine's 2 %, and every condition again below)
        say_("starting")
        rep, err = None, ""
        try:
            rep = (G if eng == "genmut" else A).run(j, market, lot, prog, int(max(120.0, min(seconds - elapsed, (seconds - elapsed) * share / max(1, B - used) * 1.5))),
                                                    cores=cores, keep=keep, say=say_)
        except Paused:
            raise Cancelled() from None
        except Invalid as e:
            err = str(e)
        if stop[0]:
            raise Cancelled()
        tested = int(rep["summary"].get("tested_all") or 0) if rep else 0
        used += max(tested, hi[0] - base_n)
        q, row = _pick(rep) if rep else (None, None)
        yr = (rep or {}).get("years")
        if rep is not None and first is None:
            first = rep
            cur = rep.get("current") or {}
            row0 = best_row = {"all": cur.get("all") or {}, "is": cur.get("is") or {}, "oos": cur.get("oos") or {}, "fade": cur.get("fade")}
        if best_y is None and yr:
            best_y = yr["now"]
        st = {"step": k + 1, "what": ENGINE[eng], "engine": eng, "budget": int(share), "tested": tested}
        if k == 0 and best_row:
            st["from"] = _brief(best_row, best_y)
        if q is None:
            ok, why = False, err or "nothing better was found"
        elif _legs_sig(q) != legs0:
            ok, why = False, "the legs changed"
        else:
            ok, why = better(prio, row, best_row, must=must, tg=tg, start=row0)
            if ok and job.get("aim") != "fade" and Y.grade(yr, best_y, True) < 1:
                ok, why = False, "its worst year is worse than before"
        if row is not None:
            st.update(_brief(row, yr))
            st["_q"] = copy.deepcopy(q)                            # (plain.py works it out at the quant page's own slippage, then takes it out)
        st["kept"], st["text"] = ok, "Kept" if ok else f"Not kept — {why}"
        stages.append(st)
        if ok:
            best_q, best_rep, best_row, best_y, misses, tuned = q, rep, row, yr, 0, False
        else:
            misses += 1
            tuned = tuned or eng == "smart"
        last, rep = eng, None
        give_back()
    if first is None:
        raise Invalid("No step could be made — give it more settings")
    rep = best_rep or first
    if best_rep is not None:
        _against(rep, first, base0, job)
    rep["summary"]["must"] = must
    if tg:
        rep["summary"]["tg"] = tg
    if rep.get("auto"):
        rep["auto"]["must"] = must
    rep["steps"] = {"stages": stages, "kept": sum(1 for x in stages if x["kept"]), "budget": B, "used": used, "nothing": best_rep is None,
                    "early": misses >= MISS_MAX and used <= B - MIN_STEP, "seconds": round(time.monotonic() - t0, 1)}
    rep["summary"]["tested_all"] = used
    return rep


def _against(rep, first, base0, job):
    """the last kept step's report, compared with the person's quant as it was at the start (its own "now" was the step before)"""
    for k in ("current", "cur_equity", "mc_now"):
        if k in first:
            rep[k] = first[k]
    c = (first.get("current") or {}).get("all") or {}
    f, must, tg = rep["summary"].get("focus"), O.musts(job), O.targets(job)
    seen = set()
    for r in [*(rep.get("top") or []), rep["summary"].get("robust"), *((rep.get("robustness") or {}).get("top") or []),
              *(x for v in (rep.get("_views") or {}).values() for x in v["rows"])]:
        if r and "all" in r and id(r) not in seen:
            seen.add(id(r))
            a = r["all"]
            r["whole"] = bool(O.wins(f, must, lambda k, a=a: _num(a, k), lambda k: _num(c, k), tg))
            r["beats"] = r["whole"] and not r.get("fade")
    if rep.get("years") and first.get("years"):
        rep["years"]["now"] = first["years"]["now"]
        rep["years"]["grade"] = Y.grade(rep["years"], rep["years"]["now"])
    au = rep["auto"]
    s = au["base"]
    for k in au["knobs"]:
        k["orig"] = A._orig_of(base0, s, k["path"])
    au["changes"] = A._changes(base0, s, au["knobs"])
    w0, w1 = G.GenMut._words(base0), G.GenMut._words(s)
    say = lambda w: [f"{'Entry' if sd == 'entry' else 'Exit'}: {t}" for sd, t in sorted(w)]     # noqa: E731
    au["removed"], new = say(w0 - w1), say(w1 - w0)
    au["dropped"], au["simplified"] = [], None
    if rep.get("genmut"):
        rep["genmut"]["added"], rep["genmut"]["removed"] = new, au["removed"]
    au["new"] = new
