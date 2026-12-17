"""The non-correlated finder engine (owner 2026-12-13: "build the whole non correlation finder engine … like the car with the headlight, not
the highway light — you only see 20 metres; once you moved 20 metres you see the next 20").

It walks in stages. Each stage is a whole search — the genetic mutation (genmut.py) or the genetic optimization (auto.py) — and starts from
the previous stage's pick. After each stage the pick is read against the quant(s) it must not move with (job["corr"]):
  • still moving with them (correlation above the target)  → the genetic mutation again
  • weak on the unseen days, or its recent days fade       → the genetic optimization, aim "remove the fade"
  • many more trades than the quant it was built against   → the genetic optimization, focus "fewer trades"
  • a lower Kelly than that quant                           → the genetic optimization, focus "Kelly"
  • none of these                                           → done.
Every stage keeps the correlation gate (auto.Smart.corr_ok), and a stage's pick is kept only when the stage found one (each search keeps
only settings better than its own starting quant). The legs are never changed by either search, so the segment and the type stay the
quant's own (a long CE stays a long CE); checked again at the end.

Budget: the first stage ~55 %, the next ones share the rest (what a stage leaves is carried forward); up to EXTRA (10 %) more is used only
to let a needed last stage run at all.
"""
import copy
import time

from . import auto as A, genmut as G, optimise as O
from .sim import Paused
from .strategy import Invalid

FIRST = 0.55                    # the first stage's share of the budget
EXTRA = 0.10                    # at most this much more than the budget, only to let a needed stage finish
MIN_SMART = 6000                # the genetic optimization needs about this many settings (its paths, the final grid)
MIN_GM = 4000
MAX_STAGES = 4
TRADES_X = 1.2                  # "many more trades": above 1.2 × the reference quant's
CORR_EPS = 0.02

WHY = {"corr": "still moves with your quant — searching again for a different one",
       "fade": "weak on the unseen days or fading lately — removing the fade",
       "trades": "far more trades than your quant — cutting the trades, keeping the profit",
       "kelly": "a lower Kelly than your quant — raising the Kelly",
       "polish": "nothing wrong left — the genetic optimization makes it better in every way with the rest of the budget"}
SAY = {"genmut": "Genetic mutation", "fade": "Genetic optimization · remove the fade", "trades": "Genetic optimization · fewer trades",
       "kelly": "Genetic optimization · higher Kelly", "polish": "Genetic optimization · better in every way"}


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


def diagnose(row, corr, ref, target, done):
    """what is wrong with the pick, the first that applies and was not tried yet — None = good"""
    pc = corr.get("picked") if corr else None
    if pc is not None and pc > target + CORR_EPS and "corr" not in done:
        return "corr"
    al = row.get("all") or {}
    if _weak(row) and "fade" not in done:
        return "fade"
    rt = _num(ref, "trades")
    if rt > 0 and _num(al, "trades") > TRADES_X * rt and "trades" not in done:
        return "trades"
    if _num(al, "kelly") < _num(ref, "kelly") and "kelly" not in done:
        return "kelly"
    if not done & {"fade", "trades", "kelly", "polish"}:            # healthy: the genetic optimization still gets its turn (owner: "utilize both")
        return "polish"
    return None


def _weak(row):
    oo, i_ = row.get("oos") or {}, row.get("is") or {}
    oos_p, is_p = _num(oo, "profit"), _num(i_, "profit")
    if oos_p <= 0 or bool(row.get("fade")):
        return True
    return bool(is_p > 0 and i_.get("days") and oo.get("days") and oos_p / max(1, _num(oo, "days")) < 0.5 * is_p / max(1, _num(i_, "days")))


def better(action, row, prev, corr, pcorr, target):
    """the stage's pick against the step before, over the whole period (as the owner reads it): kept only when it really fixed what it was
    run for and gave nothing else away — the correlation never above the limit"""
    a, b = row.get("all") or {}, prev.get("all") or {}
    P, K, D, T = _num(a, "profit"), _num(a, "kelly"), _num(a, "max_dd"), _num(a, "trades")
    c = (_num(b, "profit"), _num(b, "kelly"), _num(b, "max_dd"), _num(b, "trades"))
    if corr is not None and pcorr is not None and corr > max(target, pcorr) + 1e-9:
        return False, "it moved back with your quant"
    if action == "corr":
        ok = corr is not None and pcorr is not None and corr < pcorr - 0.01 and P >= 0.8 * c[0]
        return ok, ("" if ok else "not more different, or it gave away too much profit")
    if action == "fade":
        ok = not _weak(row) and P >= 0.8 * c[0] and D <= c[2] * 1.05
        return ok, ("" if ok else "the fade is still there, or it cost too much")
    focus = {"trades": "trades", "kelly": "kelly"}.get(action)
    ok = bool(O.beat(focus, P, K, D, T, c))
    return ok, ("" if ok else "not better than the step before")


def run(job, market, lot, progress=None, seconds=1800, cores=1, keep=0, say=None):
    t0 = time.monotonic()
    B = int(job.get("budget") or 0)
    if not (job.get("corr", {}).get("refs") or job.get("corr", {}).get("series")):
        raise Invalid("The non-correlated finder needs at least one quant to compare with")
    cap_all = int(B * (1 + EXTRA))
    target = float(job["corr"].get("target", 0.3))
    legs0 = _legs_sig(job["base"])
    used, stages, done, gm_runs, start_corr = 0, [], set(), 0, None
    base, best_rep, best_row, ref = copy.deepcopy(job["base"]), None, None, None
    k = 0
    action = "genmut"
    while action and k < MAX_STAGES:
        left = cap_all - used
        if k == 0:
            share = int(B * FIRST)
        else:
            plain = B - used                                       # what the budget itself still holds
            later = 1 if action != "corr" else 2
            share = max(plain // later, 0)
            need = MIN_GM if action == "corr" else MIN_SMART
            if share < need:
                share = min(need, left)                            # the extra few percent, only to finish a needed stage
            if share < need:
                stages.append({"step": k + 1, "what": SAY.get(action, action), "why": WHY.get(action, ""), "skipped": True,
                               "text": "Skipped — the budget is used up"})
                break
        secs_left = max(60.0, seconds - (time.monotonic() - t0))
        secs = secs_left if k == MAX_STAGES - 1 else max(300.0, secs_left * share / max(1, cap_all - used))
        base_n = used
        lab = f"Step {k + 1} · {SAY.get('genmut' if action in ('genmut', 'corr') else action)}"

        hi = [base_n]

        def prog(d, p, _b=base_n, _h=hi):
            _h[0] = max(_h[0], _b + d)
            return progress(_h[0], max(B, _b + (p or 0), _h[0])) if progress else True

        def say_(text, d=0, p=0, _b=base_n, _l=lab, _h=hi):
            if p:
                _h[0] = max(_h[0], _b + d)
            return say(f"{_l} · {text}", _h[0] if p else 0, max(B, _b + p, _h[0]) if p else 0) if say else True

        j = {key: v for key, v in job.items() if key not in ("_gm_resume", "_sm_resume", "focus")}
        j.update(base=copy.deepcopy(base), budget=share)
        if action in ("genmut", "corr"):
            j["method"] = "genmut"
            eng = G
            if k == 0:                                             # a different quant need not beat the one it is built against in every way
                j["only_better"] = False
        else:
            j["method"], eng = "smartauto", A
            if action == "fade":
                j["aim"] = "fade"
            elif action == "polish":
                j["aim"] = "better"
            else:
                j.update(aim="better", focus=action, goals=[action])
        say_("starting")
        try:
            rep = eng.run(j, market, lot, prog, int(secs), cores=cores, keep=keep, say=say_)
        except Paused:
            raise
        except Invalid as e:
            if k == 0:
                raise
            stages.append({"step": k + 1, "what": SAY.get("genmut" if action == "corr" else action), "why": WHY.get(action, ""), "kept": False,
                           "text": f"Not run — {e}"})
            done.add(action)
            action = None
            break
        tested = int(rep["summary"].get("tested_all") or rep["summary"].get("tested") or 0)
        used += max(tested, hi[0] - base_n) if tested else share   # (what the stage really tested: the progress never steps back)
        q, row = _pick(rep)
        corr = rep.get("corr")
        if k == 0:
            ref = (rep.get("current") or {}).get("all") or {}
            start_corr = (corr or {}).get("base")                  # your quant's own correlation (1.0 when it is one of the references)
        kept, why_not = q is not None and _legs_sig(q) == legs0, "" if q is not None else "nothing better than the step before"
        if kept and best_rep is not None:                          # later stages: really better than the step before (never back with the quant)
            kept, why_not = better(action, row, best_row, corr and corr.get("picked"), (best_rep.get("corr") or {}).get("picked"), target)
        st = {"step": k + 1, "what": SAY.get("genmut" if action == "corr" else action), "why": WHY.get(action, "the first search for a quant that moves on its own"),
              "budget": share, "tested": tested, "kept": kept}
        if row is not None:
            al = row.get("all") or {}
            st.update(profit=_num(al, "profit"), kelly=_num(al, "kelly"), trades=int(_num(al, "trades")), max_dd=_num(al, "max_dd"),
                      oos=_num(row.get("oos"), "profit"), fade=bool(row.get("fade")), corr=corr.get("picked") if corr else None)
        st["text"] = ("Kept" if kept else f"Not kept — {why_not}; the step before stays") if k else ("Found" if kept else "Nothing found")
        stages.append(st)
        if kept:
            base, best_rep, best_row = q, rep, row
        elif k == 0:
            print(f"corrfind: first stage kept nothing — pick {'none' if q is None else 'legs ' + str(_legs_sig(q)) + ' vs ' + str(legs0)} · "
                  f"summary {dict((x, rep['summary'].get(x)) for x in ('tested', 'valid', 'better', 'only_better', 'no_fade'))}", flush=True)
            raise Invalid("No quant moving on its own was found — give it a bigger budget or a higher correlation target")
        if action in ("genmut", "corr"):
            gm_runs += 1
            if gm_runs >= 2:
                done.add("corr")                                   # the mutation runs at most twice
        else:
            done.add(action)
        k += 1
        action = diagnose(best_row, best_rep.get("corr"), ref, target, done)
    if action is None and stages and not stages[-1].get("skipped"):
        stages[-1]["last"] = True
    rep = best_rep
    rep["corrfind"] = {"stages": stages, "target": target, "budget": B, "used": used, "extra": max(0, used - B),
                       "original": {key: ref.get(key) for key in ("profit", "kelly", "trades", "max_dd", "sharpe")} if ref else None,
                       "same_type": _legs_sig(base) == legs0, "start_corr": start_corr, "seconds": round(time.monotonic() - t0, 1)}
    rep["summary"]["tested_all"] = used
    return rep
