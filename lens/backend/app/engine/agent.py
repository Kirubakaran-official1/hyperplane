"""LENS Agent — the deep research mode (owner 2026-12-13: "the deep genetic research mode … like the complete agent … I only give which
script, from and end date, number of trades, intraday or HF or swing, which is important (fewer trades, more profit …) … based on the budget,
1 crore even 5 crore … but it is the stepping process, not the single process … use 2 – 3 GB, release it, then proceed … optimization then
mutation then optimization then mutation … if it does not help go back and retry with a new strategy … bring this with Math / without Math in
the template page itself").

How it works (the non-correlated finder's stage engine, corrfind.py, turned into a builder):
  1. Starting quants: the template maker (tplmake.make) builds the instrument's templates of the kind and style on the chosen period.
  2. Steps from the best start: the genetic mutation (genmut.py: adds / removes indicators, Math when allowed) and the genetic optimization
     (auto.py: tunes the numbers, removes the fade, fewer trades …) take turns. Each step is a whole search with its own slice of the budget
     (at most STEP_MAX settings — its results file stays ~2 GB and is deleted when the step's report is made; the memory is given back
     before the next step).
  3. A step is kept only when its pick is really better than the best so far for the owner's priority, over the whole period (better()).
     Not kept → back to the best so far, and the other engine / aim is tried next.
  4. After MISS_MAX steps in a row that kept nothing, it goes back to the next starting template (a new strategy) and walks again; the best
     over every walk is the answer.
  5. Weak on the unseen days / fading lately → a "remove the fade" step; more trades than asked → a "fewer trades" step.
The legs come from the template and are never changed (a CE buy stays a CE buy).
"""
import copy
import os
import shutil
import time

from . import auto as A, genmut as G, optimise as O
from .corrfind import _legs_sig, _num, _pick, _weak
from .sim import Cancelled, Paused
from .strategy import Invalid

# ── safety limits (owner 2026-12-13: "set the limit for the local and the server for the new options, for safety") ──
STEP_MAX = 50_00_000            # one step tests at most 50 L settings (lean store ~2.2 GB, deleted after the step)
MIN_TOTAL = 1_00_000            # the agent's budget: at least 1 L
MAX_LOCAL = 5_00_00_000         # the laptop: up to 5 Cr in all
MAX_SERVER_X = 10               # the server: up to 10 × its per-search limit (free server, 1 core: 2 L → 20 L) …
MAX_SERVER = 50_00_000          # … and never above 50 L
MIN_STEP = 10_000               # a step smaller than this is not run
DISK_SPARE = 1.0                # GB kept free on the work disk beside a step's results file
STORE_GB_PER_CR = 4.5           # the lean results file: ~4.4 GB a crore of settings
STEPS_MIN = 4                   # a budget is walked in at least this many steps (owner: "the stepping process, not the single process")
MISS_MAX = 3                    # steps in a row that kept nothing → back to the next starting quant
MAX_STARTS = 3                  # starting quants walked at most
MAX_STEPS = 40

PRIORITY = {"better": "Better in every way", "trades": "Fewer trades", "profit": "More profit", "drawdown": "Less drawdown",
            "kelly": "Higher Kelly", "steady": "Steady — no fade"}
ENGINE = {"genmut": "Genetic mutation", "smart": "Genetic optimization"}
KIND = {"ce_buy": "CE buy", "pe_buy": "PE buy", "range_sell": "Range selling"}
STYLE = {"hf": "High frequency", "intraday": "Intraday", "swing": "Swing"}


def limits(host, opt_max_combos):
    """(most in all, most a step) for this machine"""
    per = max(MIN_STEP, int(opt_max_combos or 0))
    if host == "server":
        return min(MAX_SERVER, MAX_SERVER_X * per), min(per, STEP_MAX)
    return MAX_LOCAL, min(per, STEP_MAX)


def disk_free_gb():
    try:
        return shutil.disk_usage(os.environ.get("LENS_WORK_DIR") or "/tmp").free / 1e9
    except OSError:
        return None


def step_size(left, step_max):
    """a step's settings: within the step limit and what the work disk can hold"""
    n = min(left, step_max)
    free = disk_free_gb()
    if free is not None:
        fits = int(max(0.0, free - DISK_SPARE) / STORE_GB_PER_CR * 1e7)
        n = min(n, max(fits, 0))
    return n


def give_back():
    """the step's memory back to the computer before the next step (glibc keeps freed memory otherwise)"""
    import ctypes
    import gc
    try:
        from .indicators import clear_reuse
        clear_reuse()
    except Exception:                                             # noqa: BLE001
        pass
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def _focus(priority):
    return {"trades": "trades", "profit": "profit", "drawdown": "drawdown", "kelly": "kelly"}.get(priority)


BAND_OK = 0.10                  # "around N trades" (owner 2026-12-13: "if I give 200 the output must be ±10 %, slightly above is fine,
BAND_MAX = 0.20                 #  not more than 20 % in the worst case"): ±10 % = on target, ±20 % = the most allowed


SLIP_ONE = 1.0                  # every step is judged after slippage (owner 2026-12-13: "for the long entries give 1 % slippage — if it
SLIP_TWO = 0.5                  #  still gives good results that is the best … 0.5 for the bi-directional"): buying one side 1 %, a range sell 0.5 %


def slip_of(kind):
    return SLIP_TWO if kind == "range_sell" else SLIP_ONE


def band(n):
    """(lowest, highest) whole-period trades accepted for "around n" — None without a count"""
    return (n * (1 - BAND_MAX), n * (1 + BAND_MAX)) if n else None


def in_band(t, n):
    return not n or n * (1 - BAND_MAX) - 1e-9 <= t <= n * (1 + BAND_MAX) + 1e-9


def band_text(t, n):
    """plain words for a trade count against 'around n'"""
    if not n:
        return ""
    d = (t - n) / n
    if abs(d) <= BAND_OK + 1e-9:
        return f"{int(t):,} trades — on target (around {n:,})"
    if abs(d) <= BAND_MAX + 1e-9:
        return f"{int(t):,} trades — within the 20% allowed around {n:,}"
    return f"{int(t):,} trades — {'more' if d > 0 else 'fewer'} than the {int(n * (1 + BAND_MAX) if d > 0 else n * (1 - BAND_MAX)):,} allowed around {n:,}"


def better(priority, row, prev, max_trades=None, must=None, tg=None, start=None):
    """the step's pick against the best so far, over the whole period (as the owner reads it); max_trades = around this many trades;
    must / tg / start: a focus run's ticked conditions, each better than the quant the whole run began from (steps.run)"""
    a, b = row.get("all") or {}, prev.get("all") or {}
    P, K, D, T = _num(a, "profit"), _num(a, "kelly"), _num(a, "max_dd"), _num(a, "trades")
    c = (_num(b, "profit"), _num(b, "kelly"), _num(b, "max_dd"), _num(b, "trades"))
    if P <= 0:
        return False, "it does not make money over the whole period"
    if _weak(row) and not _weak(prev):
        return False, "it fades on the unseen / recent days"
    n = max_trades
    if n and not in_band(T, n):                                    # the trade count is a rule, not a wish
        if in_band(c[3], n) or abs(T - n) >= abs(c[3] - n):
            return False, band_text(T, n)
        return True, ""                                           # nearer to the count asked (the best so far is outside it too)
    if n and not in_band(c[3], n):
        return True, ""                                           # the first one inside the count asked
    if priority == "steady":
        ok = (_weak(prev) and not _weak(row) and P >= 0.8 * c[0]) or (not _weak(row) and O.beat(None, P, K, D, T, c))
        return bool(ok), ("" if ok else "not steadier than the best so far")
    ok = bool(O.beat(_focus(priority), P, K, D, T, c))
    if ok and must:
        first = (start or prev).get("all") or {}
        bad = [O.GOAL_SAY[g] for g in must if not O.met(g, lambda k: _num(a, k), lambda k: _num(first, k), tg)]
        if bad:
            return False, f"not every condition met: {', '.join(bad)}"
    return ok, ("" if ok else "not better than the best so far")


def _row_of(rep):
    """the start's own numbers in a report (the quant the step began from)"""
    cur = rep.get("current") or {}
    return {"all": cur.get("all") or {}, "is": cur.get("is") or {}, "oos": cur.get("oos") or {}, "fade": cur.get("fade")}


def plan_step(best_row, priority, max_trades, last_engine, fade_tries, trade_tries):
    """(engine, aim, focus, why) of the next step"""
    if best_row is not None and _weak(best_row) and fade_tries < 2:
        return "smart", "fade", None, "weak on the unseen days or fading lately — removing the fade"
    if best_row is not None and max_trades and _num(best_row.get("all"), "trades") > max_trades * (1 + BAND_MAX) and trade_tries < 3:
        return "smart", "better", "trades", f"more trades than around {max_trades:,} — cutting the trades"
    eng = "smart" if last_engine == "genmut" else "genmut"
    if priority == "steady":
        return eng, ("fade" if eng == "smart" else "better"), None, "steadier, no fade"
    return eng, "better", _focus(priority), PRIORITY.get(priority, "").lower() or "better in every way"


def run(job, market, lot, starts, progress=None, seconds=1800, cores=1, keep=0, say=None):
    """job: {budget, step_max, priority, max_trades, allow, goals …}; starts: the starting quants (best first, legs never changed)"""
    t0 = time.monotonic()
    B = int(job["budget"])
    step_max = int(job.get("step_max") or STEP_MAX)
    priority = job.get("priority") or "better"
    max_trades = int(job["max_trades"]) if job.get("max_trades") else None
    used, stages, k = 0, [], 0
    g_best = None                                                  # (quant, report, row, start index) over every walk
    stop = [False]                                                 # Stop pressed (a progress / say callback answered False)
    fallback = None                                                # the first starting template with its report (nothing beat it)
    walked = []
    si = 0
    while si < min(len(starts), MAX_STARTS) and used < B - MIN_STEP and k < MAX_STEPS:
        start = starts[si]
        base = copy.deepcopy(start["strategy"])
        legs0 = _legs_sig(base)
        best_q, best_rep, best_row = None, None, None
        misses, last_engine, fade_tries, trade_tries, kept_n = 0, "smart", 0, 0, 0
        walk = {"start": si + 1, "name": start.get("name") or f"Template #{si + 1}", "steps": 0, "kept": 0}
        walked.append(walk)
        while used < B - MIN_STEP and misses < MISS_MAX and k < MAX_STEPS:
            elapsed = time.monotonic() - t0
            if elapsed > seconds - 60:
                break
            eng, aim, focus, why = plan_step(best_row, priority, max_trades, last_engine, fade_tries, trade_tries)
            share = min(step_size(B - used, step_max), max(2 * MIN_STEP, B // STEPS_MIN))   # (stepping: at least STEPS_MIN steps)
            if eng == "smart" and share < 6000:                    # the genetic optimization needs ~6,000 (its paths + the final grid)
                share = 0
            if share < MIN_STEP:
                stages.append({"step": k + 1, "start": si + 1, "what": ENGINE[eng], "why": why, "skipped": True,
                               "text": "Stopped — the budget or the work disk is used up"})
                si = len(starts)
                break
            secs = max(120.0, min(seconds - elapsed, (seconds - elapsed) * share / max(1, B - used) * 1.5))
            base_n = used
            lab = f"Step {k + 1} · {ENGINE[eng]}" + (" · remove the fade" if aim == "fade" else f" · {PRIORITY[focus].lower()}" if focus else "")
            hi = [base_n]

            def prog(d, p, _b=base_n, _h=hi):
                _h[0] = max(_h[0], _b + d)
                ok = progress(_h[0], max(B, _h[0])) if progress else True
                stop[0] = stop[0] or ok is False
                return ok

            def say_(text, d=0, p=0, _b=base_n, _l=lab, _h=hi):
                if p:
                    _h[0] = max(_h[0], _b + d)
                ok = say(f"{_l} · {text}", _h[0] if p else 0, max(B, _h[0]) if p else 0) if say else True
                stop[0] = stop[0] or ok is False
                return ok

            j = {key: v for key, v in job.items() if key not in ("_gm_resume", "_sm_resume", "focus", "must", "budget", "base", "starts")}
            j.update(base=copy.deepcopy(best_q or base), budget=int(share), aim=aim, knobs=[], target="score")
            if max_trades:
                t_base = _num((best_row or {}).get("all") or start.get("all") or {}, "trades")
                j["trades_band"] = list(band(max_trades))
                if t_base and not in_band(t_base, max_trades):
                    j["only_better"] = False                       # far from the count asked: moving towards it first, not "better in every way"
            if focus:
                j.update(focus=focus, goals=[focus])
            if eng == "genmut":
                j["method"], E = "genmut", G
            else:
                j["method"], E = "smartauto", A
            say_("starting")
            try:
                rep = E.run(j, market, lot, prog, int(secs), cores=cores, keep=keep, say=say_)
            except Paused:
                raise
            except Invalid as e:
                rep, err = None, str(e)
            else:
                err = ""
            if stop[0]:
                raise Cancelled()                                  # Stop pressed during the step: the agent ends here
            tested = int(rep["summary"].get("tested_all") or rep["summary"].get("tested") or 0) if rep else 0
            used += max(tested, hi[0] - base_n)
            st = {"step": k + 1, "start": si + 1, "what": ENGINE[eng], "aim": aim, "focus": focus, "why": why, "budget": int(share), "tested": tested}
            q, row = _pick(rep) if rep else (None, None)
            if rep is not None and best_row is None:               # the starting quant's own numbers (the first step's "now")
                best_row = _row_of(rep)
                if fallback is None:
                    fallback = (copy.deepcopy(base), rep, best_row, si)
                walk["from"] = {x: _num(best_row["all"], x) for x in ("profit", "kelly", "trades", "max_dd")}
                walk["view"] = {"row": best_row, "equity": rep.get("cur_equity"), "mc": rep.get("mc_now")}
            if q is None:
                kept, why_not = False, err or "nothing better than the best so far"
            elif _legs_sig(q) != legs0:
                kept, why_not = False, "the legs changed"
            else:
                kept, why_not = better(priority, row, best_row, max_trades)
            st["kept"] = kept
            if row is not None:
                al = row.get("all") or {}
                st.update(profit=_num(al, "profit"), kelly=_num(al, "kelly"), trades=int(_num(al, "trades")), max_dd=_num(al, "max_dd"),
                          oos=_num(row.get("oos"), "profit"), fade=bool(row.get("fade")))
            st["text"] = "Kept" if kept else f"Not kept — {why_not}; back to the best so far"
            stages.append(st)
            walk["steps"] += 1
            if kept:
                best_q, best_rep, best_row = q, rep, row
                misses, kept_n = 0, kept_n + 1
                walk["kept"] += 1
            else:
                misses += 1
            if aim == "fade":
                fade_tries += 1
            if focus == "trades" and why.startswith("more trades"):
                trade_tries += 1
            last_engine = eng
            k += 1
            rep = None
            give_back()                                            # the step's memory back before the next one
        if best_rep is not None:
            walk["to"] = {x: _num(best_row["all"], x) for x in ("profit", "kelly", "trades", "max_dd")}
            if g_best is None or better(priority, best_row, g_best[2], max_trades)[0]:
                g_best = (best_q, best_rep, best_row, si)
        if misses >= MISS_MAX and si + 1 < min(len(starts), MAX_STARTS) and used < B - MIN_STEP:
            stages.append({"step": k, "start": si + 2, "restart": True,
                           "text": f"{MISS_MAX} steps in a row kept nothing — going back to starting quant #{si + 2} (a new strategy)"})
        si += 1
    nothing = g_best is None
    if nothing and fallback is not None:                           # no step beat the template: the template itself is the answer, said so
        g_best = fallback
    if g_best is None:
        raise Invalid("The LENS Agent found nothing better than the starting templates — give it a bigger budget, another period or another style")
    q, rep, row, gsi = g_best
    sv = walked[gsi].get("view") or {}
    fin = (rep.get("top_equity") or {}).get("curves") or []
    pick = (rep["summary"].get("robust") or rep["summary"].get("best") or {}).get("combo")
    fcur = None if nothing else next((x["curve"] for x in fin if x.get("combo") == pick), None)
    al = row.get("all") or {}
    rep["agent"] = {"start": {"name": walked[gsi]["name"], "row": sv.get("row") or row, "equity": sv.get("equity"), "mc": sv.get("mc")},
                    "final": {"row": row, "equity": fcur if fcur is not None else sv.get("equity"), "days": (rep.get("top_equity") or {}).get("days")},
                    "trades_ok": in_band(_num(al, "trades"), max_trades), "trades_text": band_text(_num(al, "trades"), max_trades),
                    "stages": stages, "walks": walked, "best_start": gsi + 1, "priority": priority, "priority_text": PRIORITY.get(priority),
                    "max_trades": max_trades, "band": band(max_trades), "budget": B, "used": used, "step_max": step_max, "strategy": q, "nothing_better": nothing,
                    "seconds": round(time.monotonic() - t0, 1)}
    for w in walked:
        w.pop("view", None)
    rep["summary"]["tested_all"] = used
    return rep
