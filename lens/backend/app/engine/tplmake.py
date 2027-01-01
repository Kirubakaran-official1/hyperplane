"""The template maker (plan 2026-12-10, "a very intelligent template, not random"). For one instrument × kind × style:

  1. the library's blocks (tpl.py) worked out on the instrument's own minutes as bits (the engine's own indicators and conditions — sim.Run);
  2. on the RANKED part only (the style's last `unseen` months stay unseen): each block's forward move after it fires, the overlap of every
     pair (core/src/tpl.rs: lc_tpl_stats, lc_tpl_overlap);
  3. entries composed by a beam search (lc_tpl_compose): 6 – 10 blocks of different groups, no pair repeating another, the timeframe roles
     covered, the episode count in the style's band — best t-statistic (+ the prior: the owner's style, or the knowledge base);
  4. exits (lc_tpl_exits): every 3 – 4 block set judged inside the chosen entries' trades;
  5. the best combinations run as ordinary backtests (the engine itself) over the whole period — the ranked part picks, the unseen part is
     shown as it is (no false hope).

The *_py functions are the exact Python reference of the Rust ones (the gate tpl_cmp.py compares them value for value).
"""
import copy
import math
import time
from datetime import date, timedelta

import numpy as np

from .. import session as SES
from . import core, lines as LN
from . import tpl as TP
from .indicators import DAILY
from .market import HISTORY, Market
from .metrics import summarize
from .sim import Run
from .strategy import normalize

ROLE_BIT = {"trigger": 1, "trend": 2, "regime": 4, "level": 8}
XROLE_BIT = {"quick": 1, "fade": 2, "trend": 4}
RED_MAX = 0.85                  # two blocks true together on more than 85 % of the rarer one's minutes "say the same thing"


_NOT_TF = ("math", "prev", "signal")


def _item_tfs(blocks):
    """the candle intervals the blocks' indicators read (day-based levels and formulas have none)"""
    return [int(x.get("tf") or 1) for bl in blocks for x in bl.get("items") or [] if x.get("type") not in DAILY and x.get("type") not in _NOT_TF]


def _btf(bl):
    """a block's candle interval: one interval → it; none (day-based levels, formulas) → None; several → -1"""
    tfs = set(_item_tfs([bl]))
    return tfs.pop() if len(tfs) == 1 else (None if not tfs else -1)


def _tf_share_ok(blocks, pct):
    tfs = _item_tfs(blocks)
    return not tfs or max(tfs.count(t) for t in set(tfs)) / len(tfs) >= pct / 100.0 - 1e-9


def _hm(t):
    h, m = map(int, t.split(":"))
    return h * 60 + m


class Profile:
    """the library on one instrument's minutes: bits per block, the window, the closes"""

    def __init__(self, idx, kind, style, d_to=None, grp="index", log=lambda m: None, days_avail=None, months=None, unseen=None, extra=None, lines=None):
        t0 = time.monotonic()
        self.idx, self.kind, self.style, self.S = idx, kind, style, TP.STYLES[style]
        self.ses = SES.of(idx)
        vol_src = "fut" if grp == "index" else "spot"
        end = date.fromisoformat(d_to) if d_to else date.fromisoformat(days_avail[-1])
        start = end - timedelta(days=int((months or self.S["months"]) * 30.44))
        if lines is None:                                          # the index and its future where both are stored for the whole period (2026-12-31)
            try:
                lines = LN.available(idx, start.isoformat(), end.isoformat())
            except (OSError, ValueError, KeyError, TypeError):
                lines = ("spot",)
        self.lines = tuple(lines)
        self.lib = TP.Lib(kind, style, self.ses, vol_src, self.lines).build()
        self.blocks = list(self.lib.blocks)
        user_items = []
        if extra:                                                 # the quant's own conditions (the suggestions measure next to them)
            libby = self.lib.items_by_id()
            same = lambda x: libby.get(x["id"]) is not None and TP.canon_item(libby[x["id"]]) == TP.canon_item(x) and x.get("type") not in ("math", "prev", "signal")   # noqa: E731
            ren = {x["id"]: f"u_{x['id']}" for x in extra["items"] if x["id"] in libby and not same(x)}   # same id, another indicator
            user_items = []
            for x in extra["items"]:
                if x["id"] in libby and same(x):
                    continue                                       # a template's own item: the library already has it
                x2 = _rename(copy.deepcopy(x), ren)
                x2["id"] = ren.get(x["id"], x["id"])
                user_items.append(x2)
            for side in ("entry", "exit"):
                for t in extra.get(side) or []:
                    if _reads_leg(t):
                        continue                                   # a leg's numbers exist only inside a trade
                    t = _rename(copy.deepcopy(t), ren)
                    self.blocks.append({"idea": "user", "group": f"user|{len(self.blocks)}", "family": "user", "role": "trigger", "tf": 1,
                                        "side": "user_" + side, "xrole": "quick", "name": "", "why": "", "items": [], "terms": [t], "level": None,
                                        "prior": 0.0, "key": TP.canon_term(t, {**self.lib.items_by_id(), **{x["id"]: x for x in user_items}})})
        self.split = end - timedelta(days=int((self.S["unseen"] if unseen is None else unseen) * 30.44))     # ranked < split ≤ unseen
        q = {"index": idx, "from": start.isoformat(), "to": end.isoformat(), "indicators": list(self.lib.items.values()) + [copy.deepcopy(x) for x in user_items],
             "cases": [{"name": "Profile", "entry": {"terms": [], "joins": []}, "exit": None,
                        "legs": [{"segment": "future", "expiry": "current_month", "lots": 1, "action": "buy"}]}],
             "options": {"start": self.ses["start"], "end": self.ses["end"], "max_trades_per_day": 1}}
        self.spans = []
        for b in self.blocks:
            a = len(q["cases"][0]["entry"]["terms"])
            for t in b["terms"]:
                if q["cases"][0]["entry"]["terms"]:
                    q["cases"][0]["entry"]["joins"].append("AND")
                q["cases"][0]["entry"]["terms"].append(copy.deepcopy(t))
            self.spans.append((a, a + len(b["terms"])))
        s = normalize(q)
        log(f"Loading {idx} minutes ({start} → {end})")
        self.mk = mk = Market(idx, start, end, warm=s["warmup"]["days"], history=HISTORY)
        self.N = mk.N
        log(f"Working out {len(self.lib.items)} indicators and {len(self.blocks)} conditions")
        run = Run(s, mk, 1, lean=True)
        terms = s["cases"][0]["entry"]["terms"]
        assert len(terms) == self.spans[-1][1], "normalize changed the terms"
        self.m = len(mk.days) * self.N
        self.bits = []
        for (a, b_) in self.spans:
            ws = [run.term_b(t) for t in terms[a:b_]]
            self.bits.append(core.combine_bits(ws, ["AND"] * (len(ws) - 1)))
        self.nw = len(self.bits[0])
        self.close = np.ascontiguousarray(mk.spot[:, :, 3].reshape(-1), dtype=np.float64)
        D = len(mk.days)
        o = _hm(self.ses["open"])
        a_min = _hm(TP.options_for(style, self.ses)["start"]) - o
        c_min = _hm(TP.entry_cut(style, self.ses)) - o
        e_min = _hm(self.ses["end"]) - o
        self.last = np.full(D, min(e_min, self.N - 1), np.int64)
        ranked = np.array([mk.first <= i and mk.days[i] < self.split for i in range(D)])
        self.unseen_days = [d.isoformat() for d in mk.days[mk.first:] if d >= self.split]
        self.ranked_days = int(ranked.sum())
        # the ranked days: the search's first 75 % (in 4 folds — an entry must earn in most of them), the last 25 % its validation stretch
        rk = np.flatnonzero(ranked)
        n_tr = int(round(len(rk) * 0.75))
        self.fold = np.full(D, 255, np.uint8)
        for k, di in enumerate(rk[:n_tr]):
            self.fold[di] = min(3, k * 4 // max(1, n_tr))
        self.val_from = mk.days[rk[n_tr]].isoformat() if n_tr < len(rk) else end.isoformat()
        self.wins = {}
        for name, sel in (("ranked", rk), ("train", rk[:n_tr]), ("val", rk[n_tr:])):
            w = np.zeros((D, self.N), bool)
            w[sel, a_min:c_min + 1] = True
            self.wins[name] = core.pack_bits(w.reshape(-1), self.m)
        self.n_days = {"ranked": len(rk), "train": n_tr, "val": len(rk) - n_tr}
        self._mask = (a_min, c_min)
        self._train_days = rk[:n_tr]
        self.use("ranked")
        self.dir = 1.0 if kind == "ce_buy" else -1.0 if kind == "pe_buy" else 0.0
        self.mode = 1 if kind == "range_sell" else 0
        self.seconds = round(time.monotonic() - t0, 1)
        log(f"Ready in {self.seconds} s")

    def windows(self, n=6):
        """the search's days cut into n equal windows (the multi-window evidence: a block's edge averaged over them)"""
        D, (a_min, c_min) = len(self.mk.days), self._mask
        per = max(1, len(self._train_days) // n)
        out = []
        for k in range(n):
            sel = self._train_days[k * per:(k + 1) * per if k < n - 1 else len(self._train_days)]
            w = np.zeros((D, self.N), bool)
            w[sel, a_min:c_min + 1] = True
            out.append((core.pack_bits(w.reshape(-1), self.m), len(sel)))
        return out

    def use(self, name):
        """which window the measurements read: ranked (all), train (the search) or val (its validation stretch)"""
        self.win, self.ranked_days, self.wname = self.wins[name], self.n_days[name], name
        return self

    def folds(self):
        return (self.fold, 4) if self.wname == "train" else (np.full(len(self.fold), 255, np.uint8), 0)

    def ptrs(self, ix):
        return np.array([self.bits[i].__array_interface__["data"][0] for i in ix], np.uint64)

    def mkt(self, h=None):
        return (self.close, self.N, self.last, self.S["horizon"] if h is None else h, int(self.S["cross"]))


def _rename(o, ren):
    """an operand / term / item with its indicator ids renamed (ren: old → new)"""
    if isinstance(o, dict):
        return {k: (ren.get(v, v) if k in ("ind", "of") and isinstance(v, str) else _rename(v, ren)) for k, v in o.items()}
    if isinstance(o, list):
        return [_rename(x, ren) for x in o]
    return o


def _reads_clock(o):
    if isinstance(o, dict):
        return "clock" in o or "time" in o or any(_reads_clock(v) for v in o.values())
    if isinstance(o, list):
        return any(_reads_clock(x) for x in o)
    return False


def _reads_leg(o):
    if isinstance(o, dict):
        return "leg" in o or any(_reads_leg(v) for v in o.values())
    if isinstance(o, list):
        return any(_reads_leg(x) for x in o)
    return False


# ── the Rust calls (core.py signatures) ──
def _a(x):
    return x.__array_interface__["data"][0]


def base(P, h=None, threads=1):
    out = np.zeros(3)
    close, npd, last, hh, cross = P.mkt(h)
    core.tpl_sigs()
    st = core.LIB.lc_tpl_base(_a(close), len(close), npd, _a(last), len(last), hh, cross, _a(P.win), P.nw, float(P.dir or 1.0), _a(out))
    assert st == 0, st
    return out


def stats(P, ix, b, threads=1):
    core.tpl_sigs()
    out = np.zeros(len(ix) * 4)
    close, npd, last, h, cross = P.mkt()
    pa = P.ptrs(ix)
    st = core.LIB.lc_tpl_stats(_a(pa), len(ix), P.nw, _a(close), len(close), npd, _a(last), len(last), h, h, cross, _a(P.win),
                               float(P.dir or 1.0), P.mode, _a(np.ascontiguousarray(b[:2])), _a(out), threads)
    assert st == 0, st
    return out.reshape(-1, 4)


def overlap(P, ix, threads=1):
    core.tpl_sigs()
    out = np.zeros(len(ix) * len(ix))
    pa = P.ptrs(ix)
    st = core.LIB.lc_tpl_overlap(_a(pa), len(ix), P.nw, _a(P.win), _a(out), threads)
    assert st == 0, st
    return out.reshape(len(ix), len(ix))


def redundancy(ov):
    d = np.diag(ov)
    mn = np.minimum.outer(d, d)
    with np.errstate(all="ignore"):
        r = np.where(mn > 0, ov / mn, 0.0)
    np.fill_diagonal(r, 1.0)
    return np.ascontiguousarray(r)


def eps(P, ix, cap=200000):
    core.tpl_sigs()
    out = np.zeros(cap, np.int64)
    close, npd, last, h, cross = P.mkt()
    pa = P.ptrs(ix)
    n = core.LIB.lc_tpl_eps(_a(pa), len(ix), P.nw, _a(close), len(close), npd, _a(last), len(last), h, h, cross, _a(P.win), _a(out), cap)
    assert n >= 0, n
    return out[:n].copy()


def setstats(P, sets, b, threads=1):
    """[n, mean, sd, t, fold share] of each set (block indices into P.blocks) on the current window"""
    core.tpl_sigs()
    flat = np.array([i for s in sets for i in s] or [0], np.int32)
    off = np.array([0] + list(np.cumsum([len(s) for s in sets])), np.int64)
    out = np.zeros(max(1, len(sets)) * 5)
    close, npd, last, h, cross = P.mkt()
    pa = P.ptrs(range(len(P.blocks)))
    fo, nf = P.folds()
    st = core.LIB.lc_tpl_setstats(_a(pa), P.nw, _a(close), len(close), npd, _a(last), len(last), h, h, cross, _a(P.win), float(P.dir or 1.0),
                                  P.mode, _a(np.ascontiguousarray(b[:2])), _a(flat), _a(off), len(sets), _a(fo), nf, _a(out), threads)
    assert st == 0, st
    return out.reshape(-1, 5)[:len(sets)]


def exit_eval(P, sets, ep, theta=0.0, threads=1):
    """[n, mean, sd, t] of given exit sets (block indices into P.blocks) on the entries ep"""
    core.tpl_sigs()
    flat = np.array([i for s in sets for i in s] or [0], np.int32)
    off = np.array([0] + list(np.cumsum([len(s) for s in sets])), np.int64)
    out = np.zeros(max(1, len(sets)) * 4)
    close, npd, last, _h, cross = P.mkt()
    pa = P.ptrs(range(len(P.blocks)))
    ne = len(ep)
    ep = np.ascontiguousarray(ep if ne else [0], dtype=np.int64)
    st = core.LIB.lc_tpl_exit_eval(_a(pa), len(P.blocks), P.nw, _a(close), len(close), npd, _a(last), len(last), int(P.S["hold"]), cross, _a(ep), ne,
                                   float(P.dir or 1.0), P.mode, float(theta), _a(flat), _a(off), len(sets), _a(out), threads)
    assert st == 0, st
    return out.reshape(-1, 4)[:len(sets)]


def compose_cfg(P, kmin=6, kmax=10, beam=48, w_prior=1.0, w_avoid=0.5, topn=8, min_diff=2, red_max=RED_MAX):
    lo, hi = P.S["eps_day"]
    return np.array([kmin, kmax, beam, lo * P.ranked_days, hi * P.ranked_days, red_max, w_prior,
                     ROLE_BIT["trigger"] | ROLE_BIT["trend"], ROLE_BIT["regime"] | ROLE_BIT["level"], w_avoid, topn, min_diff], np.float64)


def compose(P, ix, b, red, prior, cfg, avoid=None, threads=1):
    core.tpl_sigs()
    nb = len(ix)
    kmax, topn = int(cfg[1]), int(cfg[10])
    os_ = np.full(topn * kmax, -1, np.int32)
    oo = np.zeros(topn * 5)
    grp = _groups([P.blocks[i]["group"] for i in ix])
    role = np.array([ROLE_BIT[P.blocks[i]["role"]] for i in ix], np.int32)
    pr = np.ascontiguousarray(prior, dtype=np.float64)
    close, npd, last, h, cross = P.mkt()
    pa = P.ptrs(ix)
    av = None if avoid is None else np.ascontiguousarray(avoid, dtype=np.uint8)
    fo, nf = P.folds()
    n = core.LIB.lc_tpl_compose(_a(pa), nb, P.nw, _a(close), len(close), npd, _a(last), len(last), h, h, cross, _a(P.win), float(P.dir or 1.0),
                                P.mode, _a(np.ascontiguousarray(b[:2])), _a(grp), _a(role), _a(pr), _a(red), 0 if av is None else _a(av),
                                _a(fo), nf, _a(cfg), _a(os_), _a(oo), threads)
    assert n >= 0, n
    sets = [[int(j) for j in os_[i * kmax:(i + 1) * kmax] if j >= 0] for i in range(n)]
    return sets, oo.reshape(-1, 5)[:n]


def exits_cfg(kmin=3, kmax=4, red_max=RED_MAX, w_prior=0.5, min_roles=2, topn=4, theta=0.0):
    return np.array([kmin, kmax, red_max, w_prior, min_roles, topn, theta], np.float64)


def exits(P, ix, ep, red, prior, cfg, threads=1):
    core.tpl_sigs()
    nb = len(ix)
    kmax, topn = int(cfg[1]), int(cfg[5])
    os_ = np.full(topn * kmax, -1, np.int32)
    oo = np.zeros(topn * 5)
    grp = _groups([P.blocks[i]["group"] for i in ix])
    xr = np.array([XROLE_BIT[P.blocks[i]["xrole"]] for i in ix], np.int32)
    close, npd, last, _h, cross = P.mkt()
    pa = P.ptrs(ix)
    ne = len(ep)
    ep = np.ascontiguousarray(ep if ne else [0], dtype=np.int64)
    n = core.LIB.lc_tpl_exits(_a(pa), nb, P.nw, _a(close), len(close), npd, _a(last), len(last), int(P.S["hold"]), cross, _a(ep), ne, float(P.dir or 1.0), P.mode, _a(grp), _a(xr), _a(np.ascontiguousarray(prior, dtype=np.float64)), _a(red),
                              _a(cfg), _a(os_), _a(oo), threads)
    assert n >= 0, n
    sets = [[int(j) for j in os_[i * kmax:(i + 1) * kmax] if j >= 0] for i in range(n)]
    return sets, oo.reshape(-1, 5)[:n]


def _groups(names):
    ids = {}
    return np.array([ids.setdefault(g, len(ids)) for g in names], np.int32)


# ── the exact Python reference (the gate) ──
class _M:
    def __init__(self, close, npd, last, h, cross):
        self.close, self.npd, self.last, self.h, self.cross = close, npd, last, h, cross

    def end_of(self, t, h):
        m = len(self.close)
        u = t + h
        if not self.cross:
            lim = (t // self.npd) * self.npd + int(self.last[t // self.npd])
            u = min(u, lim)
        return min(u, m - 1)

    def ret(self, t, u):
        if u <= t:
            return math.nan
        a, b = float(self.close[t]), float(self.close[u])
        if not (math.isfinite(a) and math.isfinite(b)) or a == 0.0:
            return math.nan
        return b / a - 1.0

    def fwd(self, t):
        return self.ret(t, self.end_of(t, self.h))


def _setbits(w, m):
    return np.flatnonzero(core.unpack_bits(w, m)).tolist()


def episodes_py(w, M, cool):
    out, next_ok, last_day = [], None, None
    for t in _setbits(w, len(M.close)):
        d = t // M.npd
        if not M.cross and d != last_day:
            next_ok = None
        if next_ok is not None and t < next_ok:
            continue
        if not math.isfinite(M.fwd(t)):
            continue
        out.append(t)
        next_ok, last_day = t + cool, d
    return out


def ep_stats_py(eps_, M, dr, mode, b):
    n = len(eps_)
    if n == 0:
        return [0.0, 0.0, 0.0, 0.0]
    val = (lambda t: dr * M.fwd(t) - b[0]) if mode == 0 else (lambda t: b[1] - abs(M.fwd(t)))
    s = 0.0
    for t in eps_:
        s += val(t)
    mean = s / n
    if n < 2:
        return [float(n), mean, 0.0, 0.0]
    q = 0.0
    for t in eps_:
        d = val(t) - mean
        q += d * d
    sd = math.sqrt(q / (n - 1.0))
    return [float(n), mean, sd, mean / (sd / math.sqrt(n)) if sd > 0 else 0.0]


def fold_cons_py(eps_, M, dr, mode, b, fold, nf):
    if nf == 0:
        return 1.0
    sm, cnt = [0.0] * nf, [0] * nf
    for t in eps_:
        f = int(fold[t // M.npd])
        if f >= nf:
            continue
        r = M.fwd(t)
        sm[f] += (dr * r - b[0]) if mode == 0 else (b[1] - abs(r))
        cnt[f] += 1
    v = sum(1 for f in range(nf) if cnt[f] >= 2)
    p = sum(1 for f in range(nf) if cnt[f] >= 2 and sm[f] > 0.0)
    return 0.0 if v == 0 else p / v


def setstats_py(P, sets, b):
    M = _M(*P.mkt()[:4], bool(P.mkt()[4]))
    fo, nf = P.folds()
    out = []
    for s in sets:
        w = P.win.copy()
        for i in s:
            w = w & P.bits[i]
        e = episodes_py(w, M, P.S["horizon"])
        out.append(ep_stats_py(e, M, float(P.dir or 1.0), P.mode, b) + [fold_cons_py(e, M, float(P.dir or 1.0), P.mode, b, fo, nf)])
    return np.array(out).reshape(-1, 5)


def base_py(P, h=None):
    M = _M(*P.mkt(h)[:4], bool(P.mkt()[4]))
    s = a = n = 0.0
    dr = float(P.dir or 1.0)
    for t in _setbits(P.win, P.m):
        r = M.fwd(t)
        if math.isfinite(r):
            s += dr * r
            a += abs(r)
            n += 1.0
    return np.array([s / n if n else 0.0, a / n if n else 0.0, n])


def stats_py(P, ix, b):
    M = _M(*P.mkt()[:4], bool(P.mkt()[4]))
    out = []
    for i in ix:
        w = P.bits[i] & P.win
        out.append(ep_stats_py(episodes_py(w, M, P.S["horizon"]), M, float(P.dir or 1.0), P.mode, b))
    return np.array(out)


def overlap_py(P, ix):
    nb = len(ix)
    out = np.zeros((nb, nb))
    for a in range(nb):
        for c in range(a, nb):
            v = int(np.unpackbits((P.bits[ix[a]] & P.bits[ix[c]] & P.win).view(np.uint8)).sum())
            out[a, c] = out[c, a] = v
    return out


def compose_py(P, ix, b, red, prior, cfg, avoid=None):
    kmin, kmax, beam_w, nmin, nmax, red_max, w_prior, need_all, need_any, w_avoid, topn, min_diff = cfg.tolist()
    kmin, kmax, beam_w, topn, min_diff, need_all, need_any = int(kmin), int(kmax), int(beam_w), int(topn), int(min_diff), int(need_all), int(need_any)
    M = _M(*P.mkt()[:4], bool(P.mkt()[4]))
    nb, cool, dr = len(ix), P.S["horizon"], float(P.dir or 1.0)
    grp = _groups([P.blocks[i]["group"] for i in ix]).tolist()
    role = [ROLE_BIT[P.blocks[i]["role"]] for i in ix]

    fo, nf = P.folds()

    def obj(st, pm, share, cons):
        n, t = st[0], st[3]
        if n < 2.0:
            return -1e9
        if t > 0.0:
            if n < nmin:
                f = n / nmin
                t *= f * f
            if n > nmax:
                t *= math.sqrt(nmax / n)
            t *= 1.0 - w_avoid * share
            t *= cons * cons
        return t + w_prior * pm

    def ev(bits, st_set):
        e = episodes_py(bits, M, cool)
        st = ep_stats_py(e, M, dr, P.mode, b)
        pm = 0.0
        for j in st_set:
            pm += float(prior[j])
        share = (sum(1 for t in e if avoid[t // P.N]) / len(e)) if (avoid is not None and e) else 0.0
        return obj(st, pm / len(st_set), share, fold_cons_py(e, M, dr, P.mode, b, fo, nf)), st

    key = lambda s: (-s["obj"], s["set"])            # noqa: E731
    cands = []
    for j in range(nb):
        bits = P.bits[ix[j]] & P.win
        o, st = ev(bits, [j])
        cands.append({"set": [j], "bits": bits, "obj": o, "st": st})
    beam = sorted(cands, key=key)[:beam_w]
    pool = []

    def roles_ok(s):
        r = 0
        for j in s:
            r |= role[j]
        return (r & need_all) == need_all and (need_any == 0 or (r & need_any) != 0)
    for k in range(2, kmax + 1):
        ext, seen = [], set()
        for si, s in enumerate(beam):
            for j in range(nb):
                if j in s["set"] or any(grp[i] == grp[j] for i in s["set"]):
                    continue
                if any(red[i, j] > red_max for i in s["set"]):
                    continue
                ns = tuple(sorted(s["set"] + [j]))
                if ns not in seen:
                    seen.add(ns)
                    ext.append((si, j))
        if not ext:
            break
        nxt = []
        for si, j in ext:
            s = beam[si]
            bits = s["bits"] & P.bits[ix[j]]
            st_set = sorted(s["set"] + [j])
            o, st = ev(bits, st_set)
            nxt.append({"set": st_set, "bits": bits, "obj": o, "st": st})
        nxt.sort(key=key)
        if k >= kmin:
            pool += [{"set": s["set"], "obj": s["obj"], "st": s["st"]} for s in nxt if s["obj"] > -1e8 and roles_ok(s["set"])]
        beam = nxt[:beam_w]
    pool.sort(key=key)

    def diff(a, c):
        return max(sum(1 for x in a if x not in c), sum(1 for x in c if x not in a))
    picked = []
    for s in pool:
        if len(picked) >= topn:
            break
        if all(diff(p["set"], s["set"]) >= min_diff for p in picked):
            picked.append(s)
    return [p["set"] for p in picked], np.array([[p["obj"]] + list(p["st"]) for p in picked]).reshape(-1, 5)


def exits_py(P, ix, ep, red, prior, cfg):
    kmin, kmax, red_max, w_prior, min_roles, topn, theta = cfg.tolist()
    kmin, kmax, min_roles, topn = int(kmin), int(kmax), int(min_roles), int(topn)
    hold = int(P.S["hold"])
    M = _M(P.close, P.N, P.last, hold, bool(P.S["cross"]))
    dr = float(P.dir or 1.0)
    grp = _groups([P.blocks[i]["group"] for i in ix]).tolist()
    xr = [XROLE_BIT[P.blocks[i]["xrole"]] for i in ix]
    ends = [M.end_of(int(e), hold) for e in ep]
    unp = [core.unpack_bits(P.bits[i], P.m) for i in ix]
    first = []
    for bi in range(len(ix)):
        row = []
        for e, u in zip(ep, ends):
            seg = np.flatnonzero(unp[bi][int(e) + 1:u + 1])
            row.append(int(e) + 1 + int(seg[0]) if len(seg) else -1)
        first.append(row)

    def val(e, u):
        r = M.ret(e, u)
        r = r if math.isfinite(r) else 0.0
        return dr * r if P.mode == 0 else theta * (u - e) - abs(r)
    holdv = [val(int(e), u) for e, u in zip(ep, ends)]
    sets = []

    def rec(start, cur):
        if len(cur) >= kmin:
            sets.append(list(cur))
        if len(cur) == kmax:
            return
        for j in range(start, len(ix)):
            if any(grp[i] == grp[j] or red[i, j] > red_max for i in cur):
                continue
            cur.append(j)
            rec(j + 1, cur)
            cur.pop()
    rec(0, [])
    sets = [s for s in sets if bin(_or(xr, s)).count("1") >= min_roles]
    res = []
    for q, s in enumerate(sets):
        n = len(ep)
        if n == 0:
            res.append((-1e9, q, [0.0] * 4))
            continue

        def bf(i):
            u = -1
            for j in s:
                f = first[j][i]
                if f >= 0 and (u < 0 or f < u):
                    u = f
            ux = ends[i] if u < 0 else u
            return val(int(ep[i]), ux) - holdv[i]
        sm = 0.0
        for i in range(n):
            sm += bf(i)
        mean = sm / n
        if n > 1:
            q2 = 0.0
            for i in range(n):
                d = bf(i) - mean
                q2 += d * d
            sd = math.sqrt(q2 / (n - 1.0))
            t = mean / (sd / math.sqrt(n)) if sd > 0 else 0.0
        else:
            sd, t = 0.0, 0.0
        pm = 0.0
        for j in s:
            pm += float(prior[j])
        res.append((t + w_prior * pm / len(s), q, [float(n), mean, sd, t]))
    res.sort(key=lambda r: (-r[0], sets[r[1]]))
    res = res[:topn]
    return [sets[q] for _, q, _ in res], np.array([[o] + st for o, q, st in res]).reshape(-1, 5)


def _or(xs, s):
    r = 0
    for j in s:
        r |= xs[j]
    return r


# ── the whole template (the job) ──
MIN_TRADES = {"hf": 30, "intraday": 12, "swing": 5}
CANDIDATES = 30                 # entry sets backtested (each with its 2 best exit sets)
MW = 6                          # windows of the multi-window evidence
W_PRIOR = 4.0                   # the evidence's weight in the composition (against the combination's own t on the search's days)


def _premium(mk, days_ix, exp_kind, cp, minute=30):
    """the option's typical premium on the style's expiry: its at-the-money close at ~30 minutes after the open, the median of the given
    days — rounded the owner's way (₹10 steps above ₹200, ₹5 above ₹50)"""
    vals = []
    for di in days_ix:
        e = mk.expiry(di, exp_kind)
        if not e:
            continue
        try:
            strikes, arr = mk.chain(di, e)
        except Exception:                                         # noqa: BLE001 — a day without that chain
            continue
        px = float(mk.spot[di, minute, 3])
        k = int(np.argmin(np.abs(np.asarray(strikes, float) - px)))
        v = float(arr[k, 0 if cp == "CE" else 1, minute, 3])
        if math.isfinite(v) and v > 0:
            vals.append(v)
    if len(vals) < 5:
        return None
    p = float(np.median(vals))
    step = 10 if p > 200 else 5 if p > 50 else 1
    return int(round(p / step) * step) or step


def _expiry(mk, days_ix, kinds):
    for k in kinds:
        ok = sum(1 for di in days_ix if mk.expiry(di, k))
        if days_ix and ok >= 0.9 * len(days_ix):
            return k
    return None


def _split(trades, split, val_from=None, days=None):
    """the numbers of a backtest's parts — train (the search's days), val (its validation stretch), ranked (both), unseen, all (a
    positional trade counts on the day it closed)"""
    out = {}
    vf = val_from or split
    for part, keep in (("train", lambda d: d < vf), ("val", lambda d: vf <= d < split), ("ranked", lambda d: d < split),
                       ("unseen", lambda d: d >= split), ("all", lambda d: True)):
        pn = [t["pnl"] for t in trades if keep(t.get("exit_day", t["day"]))]
        eq = np.cumsum(pn) if pn else np.zeros(1)
        dd = float(np.max(np.maximum.accumulate(np.concatenate([[0.0], eq])) - np.concatenate([[0.0], eq]))) if pn else 0.0
        w = [p for p in pn if p > 0]
        lo = [-p for p in pn if p <= 0]
        win = len(w) / len(pn) if pn else 0.0
        aw, al = (sum(w) / len(w) if w else 0.0), (sum(lo) / len(lo) if lo else 0.0)
        kelly = (win - (1 - win) / (aw / al)) if aw > 0 and al > 0 else (1.0 if pn and not lo else 0.0)
        sharpe = 0.0
        if days:                                                  # every trading day of the part (0 on a day without a trade), as metrics.py
            dd_ = [d for d in days if keep(d)]
            by = {}
            for t in trades:
                d0 = t.get("exit_day", t["day"])
                if keep(d0):
                    by[d0] = by.get(d0, 0.0) + t["pnl"]
            x = np.array([by.get(d, 0.0) for d in dd_], np.float64)
            sd = float(x.std()) if len(x) > 1 else 0.0
            sharpe = float(x.mean() / sd * math.sqrt(252)) if sd > 0 else 0.0
        out[part] = {"trades": len(pn), "profit": round(float(sum(pn)), 2), "max_dd": round(dd, 2), "win_pct": round(100 * win, 1),
                     "avg_win": round(aw, 2), "avg_loss": round(al, 2), "kelly": round(kelly, 3), "sharpe": round(sharpe, 3)}
    return out


def _score(bt, style):
    """the pick: the real backtest's SHARPE ratio (daily P&L) on the search's months AND on its validation stretch — the WEAKER of the two
    decides (a template must hold up on days the search never chose on). Round 68 measured it: on the days used to choose, the Sharpe ratio
    predicts the unseen days (profit and steadiness); profit and Kelly do not (Kelly even the opposite). Too few trades in either part → last"""
    tr, va, rk = bt["train"], bt["val"], bt["ranked"]
    need = MIN_TRADES[style]
    if tr["trades"] < 0.75 * need or va["trades"] < max(3, 0.2 * need):
        return -1e6 + rk["trades"]
    return min(tr["sharpe"], va["sharpe"])


def block_out(b, st, P):
    """a block for the page: its words and its measured edge"""
    n, mean, _sd, t = (float(x) for x in st)
    h = P.S["horizon"]
    hz = f"{h} minutes" if h < 375 else f"{round(h / 375)} days"
    if P.mode == 0:
        say = f"after it fires the index moved {100 * mean:+.3f} % more than usual in the trade's direction over the next {hz} ({int(n)} times)"
    else:
        say = f"after it fires the index moved {100 * mean:.3f} % less than usual over the next {hz} ({int(n)} times)"
    return {"key": b["key"], "idea": b["idea"], "name": b["name"], "why": b["why"], "family": b["family"], "role": b["role"], "tf": b["tf"],
            "n": int(n), "edge": round(mean, 6), "t": round(t, 2), "measured": say}


def make(idx, kind, style, *, days_avail, lot, grp="index", source="default", kb=None, avoid_days=None, d_to=None, threads=4, topn=6,
         log=lambda m: None, backtest=True, months=None, unseen=None, tf_same=None, lines=None):
    """→ {"templates": [...best first], "profile": {...}} — see the file's notes. tf_same (owner 2026-12-15): at least this share (%) of the
    indicators on one candle interval (engine/tfrule.py) — the entry sets checked by their blocks' intervals, every template by its own"""
    t0 = time.monotonic()
    P = Profile(idx, kind, style, d_to=d_to, grp=grp, log=log, days_avail=days_avail, months=months, unseen=unseen, lines=lines)   # (months / unseen: the LENS Agent's period)
    S, mk = P.S, P.mk
    P.use("train")
    b = base(P)
    ent = [i for i, x in enumerate(P.blocks) if x["side"] == "entry"]
    ext = [i for i, x in enumerate(P.blocks) if x["side"] == "exit"]
    log(f"Measuring {len(ent)} entry and {len(ext)} exit ideas on {P.ranked_days} days (validated on the next {P.n_days['val']})")
    st = stats(P, ent, b, threads)
    stmap = {i: st[k] for k, i in enumerate(ent)}
    # multi-window evidence (2026-12-10, measured: one window's edge barely carries to the next — rank correlation +0.14 — but the top
    # quarter of one window beat the bottom quarter in the next on every instrument tested): each block's edge averaged over 6 windows of
    # the search's days is its score; the knowledge base (the Trained agent) adds what other instruments and runs taught
    wins = P.windows(MW)
    tw = np.zeros((len(wins), len(ent)))
    for k, (w, nd_) in enumerate(wins):
        P.win, P.ranked_days = w, nd_
        bw = base(P)
        sw = stats(P, ent, bw, threads)
        tw[k] = np.where(sw[:, 0] >= 3, np.clip(sw[:, 3], -3.0, 3.0), 0.0)
    P.use("train")
    mw = {i: float(tw[:, k].mean()) for k, i in enumerate(ent)}
    own = lambda i: (max(-1.0, min(1.0, mw[i] / 1.5)) + 1.0) / 2.0          # noqa: E731 — 0 … 1
    if kb:
        prior_of = lambda i: 0.5 * own(i) + 0.5 * kb.block_score(P.blocks[i], P.blocks[i]["prior"])   # noqa: E731
    else:
        prior_of = lambda i: 0.8 * own(i) + 0.2 * float(P.blocks[i]["prior"])                          # noqa: E731
    # candidates: blocks that fire often enough and do not work against the trade on the windows (the best 90 by their score)
    cand = [i for i in ent if stmap[i][0] >= 8 and mw[i] > -0.5]
    cand.sort(key=lambda i: (-prior_of(i), i))
    cand = cand[:90]
    red = redundancy(overlap(P, cand, threads))
    prior = np.array([prior_of(i) for i in cand])
    avoid = None
    if avoid_days:
        av = set(avoid_days)
        avoid = np.array([1 if d.isoformat() in av else 0 for d in mk.days], np.uint8)
    def compose_on(pos):
        """the beam search on these candidates (positions in cand) → sets as positions in cand"""
        sub = [cand[j] for j in pos]
        rs, ps = red[np.ix_(pos, pos)], prior[pos]
        for kmin, rmax, roles in ((6, RED_MAX, True), (6, 0.92, True), (5, 0.92, False), (4, 0.95, False)):
            cfg = compose_cfg(P, kmin=kmin, kmax=10, beam=48, w_prior=W_PRIOR, topn=40, min_diff=4, red_max=rmax)
            if not roles:
                cfg[7], cfg[8] = 0, 0
            ss, oo = compose(P, sub, b, rs, ps, cfg, avoid, threads)
            if ss:
                return [[pos[j] for j in s_] for s_ in ss], oo
        return [], np.zeros((0, 5))
    if not tf_same:
        sets, objs = compose_on(list(range(len(cand))))
    else:
        # the timeframe rule (owner 2026-12-15): the template maker mixes a quick trigger, a trend and a bigger picture on different intervals —
        # with the rule its entries are composed from ONE interval's blocks (plus day-based levels: CPR, yesterday), the most common intervals
        # tried in turn; its exits may read another interval only while the whole template keeps the share
        tf_of = {i: _btf(P.blocks[i]) for i in cand}
        common = sorted({t for t in tf_of.values() if t and t > 0}, key=lambda t: -sum(1 for v in tf_of.values() if v == t))
        sets, objs = [], np.zeros((0, 5))
        for T in common[:4]:
            pos = [j for j, i in enumerate(cand) if tf_of[i] in (T, None)]
            if len(pos) < 6:
                continue
            ss, oo = compose_on(pos)
            sets += ss
            objs = np.vstack([objs, oo]) if len(oo) else objs
            log(f"Timeframes kept together: {len(ss)} entry combinations on the {T}-minute interval")
        if sets:
            order = sorted(range(len(sets)), key=lambda k: -float(objs[k][0]))[:40]
            sets, objs = [sets[k] for k in order], objs[order]
        else:
            raise ValueError(f"No template keeps {tf_same:.0f} % of its indicators on one timeframe here — lower the share, or untick it")
    if not sets:
        raise ValueError("No template could be built from this instrument's data in this period (too few signals)")
    # the validation stretch: the search never saw these days — each finalist's edge there decides the order with its search score
    P.use("val")
    vs = setstats(P, [[cand[j] for j in s_] for s_ in sets], base(P), threads)
    final = [0.5 * float(objs[k][0]) + (0.5 * float(vs[k][3]) if vs[k][0] >= 3 else -1.0) for k in range(len(sets))]
    order = sorted(range(len(sets)), key=lambda k: (-final[k], k))
    sets, objs, vs = [sets[k] for k in order], objs[order], vs[order]
    final = [final[k] for k in order]
    P.use("ranked")
    b = base(P)
    log(f"{len(sets)} entry combinations found; choosing their exits")
    xc = [i for i in ext]
    xred = redundancy(overlap(P, xc, threads))
    xprior_of = (lambda i: float(P.blocks[i]["prior"])) if not kb else (lambda i: kb.block_score(P.blocks[i], P.blocks[i]["prior"]))
    xprior = np.array([xprior_of(i) for i in xc])
    theta = 0.0 if P.mode == 0 else base(P, h=S["hold"])[1] / S["hold"]
    xcfg = exits_cfg(kmin=3, kmax=4, topn=2, theta=theta)
    # the legs: the style's expiry where the data has it, the premium the owner's way
    ranked_ix = [i for i in range(mk.first, len(mk.days)) if mk.days[i] < P.split]
    has_opt = any((mk.meta[i] or {}).get("opt") for i in ranked_ix)
    exp_kind = _expiry(mk, ranked_ix, S["expiry"]) if has_opt else None
    if kind == "range_sell" and not exp_kind:
        raise ValueError("Range selling needs option data for this instrument")
    prem = None
    if kind != "range_sell" and exp_kind:
        prem = _premium(mk, ranked_ix[-20:], exp_kind, "CE" if kind == "ce_buy" else "PE")
    legs = TP.legs_for(kind, style, bool(exp_kind), exp_kind or "current_month", prem)
    base_q = {"index": idx, "from": mk.days[mk.first].isoformat(), "to": mk.days[-1].isoformat(), "legs": legs, "options": TP.options_for(style, P.ses)}
    cut = TP.entry_cut(style, P.ses)
    out = []
    for si, (es, ob) in enumerate(zip(sets[:CANDIDATES], objs[:CANDIDATES])):
        e_ix = [cand[j] for j in es]
        ep = eps(P, e_ix)
        xs, xo = exits(P, xc, ep, xred, xprior, xcfg, threads)
        xpool = xc
        if tf_same:                                               # the timeframe rule: exits that keep the share, else from the entry's interval
            T = next((t for t in (_btf(P.blocks[i]) for i in e_ix) if t and t > 0), None)
            fits = lambda xset: _tf_share_ok([P.blocks[i] for i in e_ix] + [P.blocks[xc[j]] for j in xset], tf_same)    # noqa: E731
            if not any(fits(x_) for x_ in xs or [[]]) and T:
                xpool = [i for i in xc if _btf(P.blocks[i]) in (T, None)]
                if xpool:
                    xs, xo = exits(P, xpool, ep, redundancy(overlap(P, xpool, threads)), np.array([xprior_of(i) for i in xpool]), xcfg, threads)
        for xj, (xset, xob) in enumerate(zip(xs or [[]], xo if len(xo) else [np.zeros(5)])):
            x_ix = [xpool[j] for j in xset]
            q = TP.assemble(base_q, [P.blocks[i] for i in e_ix], [P.blocks[i] for i in x_ix], cut=cut)
            if tf_same:
                from .tfrule import ok as _tf_ok
                if not _tf_ok(q, tf_same):
                    continue                                       # (its exit blocks took it past the timeframe rule)
            out.append({"strategy": q, "entry": [block_out(P.blocks[i], stmap[i], P) for i in e_ix],
                        "exit": [{"key": P.blocks[i]["key"], "idea": P.blocks[i]["idea"], "name": P.blocks[i]["name"], "why": P.blocks[i]["why"],
                                  "role": P.blocks[i]["xrole"], "tf": P.blocks[i]["tf"]} for i in x_ix],
                        "search": {"entry_obj": round(float(ob[0]), 3), "entries": int(ob[1]), "edge": round(float(ob[2]), 6), "t": round(float(ob[4]), 2),
                                   "val_t": round(float(vs[si][3]), 2), "val_n": int(vs[si][0]), "final": round(final[si], 3),
                                   "exit_obj": round(float(xob[0]), 3), "exit_gain": round(float(xob[2]), 6)}})
    if backtest:
        # every candidate is an ordinary backtest (the engine itself, the Rust kernel) on the profile's own market — the library's indicators
        # worked out once and shared (the optimizer's cache)
        from .optimise import _Cache
        cache = _Cache()
        run_days = [d.isoformat() for d in mk.days[mk.first:]]
        log(f"Backtesting {len(out)} candidates on {len(mk.days) - mk.first} days")
        for k, o in enumerate(out):
            s = normalize(o["strategy"])
            trades = Run(s, mk, lot, cache=cache).run(lambda f: True)
            counted = [t for t in trades if not t.get("illiquid")]
            o["backtest"] = _split(counted, P.split.isoformat(), P.val_from, days=run_days)
            o["score"] = round(_score(o["backtest"], style), 4)
            o["val_ok"] = o["backtest"]["val"]["profit"] > 0
            if k % 10 == 9:
                log(f"  {k + 1} of {len(out)} backtested")
        out.sort(key=lambda o: (-o["score"], not o["val_ok"]))
        seen, uniq = set(), []                                    # two templates that trade exactly alike are one
        for o in out:
            a_ = o["backtest"]["all"]
            sig = (a_["trades"], a_["profit"], a_["max_dd"])
            if sig not in seen:
                seen.add(sig)
                uniq.append(o)
        out = uniq[:max(topn, 6)]
    return {"templates": out, "profile": {"index": idx, "kind": kind, "style": style, "source": source, "from": base_q["from"], "to": base_q["to"],
                                           "split": P.split.isoformat(), "val_from": P.val_from, "ranked_days": P.n_days["ranked"], "blocks": len(P.blocks), "candidates": len(cand),
                                           "expiry": exp_kind, "premium": prem, "seconds": round(time.monotonic() - t0, 1)}}


# ── what kind / style a quant is (for the suggestions and the knowledge base) ──
def kind_style(s):
    """(kind, style) of any quant: kind from its legs (CE / PE buy, a sold straddle / strangle = range selling, else 'other'); style from
    positional (swing) or its fastest entry candle (1 minute = high frequency)"""
    from .auto import kind_of
    k = kind_of(s)
    kind = k if k in ("ce_buy", "pe_buy") else "range_sell" if k in ("straddle_sell", "strangle_sell", "iron_condor") else \
        "ce_buy" if k == "fut_long" else "pe_buy" if k == "fut_short" else "other"
    if (s.get("options") or {}).get("positional"):
        return kind, "swing"
    items = {x["id"]: x for x in s.get("indicators") or []}
    tfs, ctf = [], []                                             # indicators' intervals; price candles only when nothing else
    for c in s.get("cases") or []:
        for t in (c.get("entry") or {}).get("terms") or []:
            for o in (t.get("left") or {}, t.get("right") or {}):
                it = items.get(o.get("ind"))
                if it and it.get("type") == "candle":
                    ctf.append(int(it.get("tf", 1)))
                elif it and it.get("type") not in ("cpr", "yesterday", "candle_at", "vwap", "math", "prev", "signal"):
                    tfs.append(int(it.get("tf", 1)))
    tfs = tfs or ctf
    return kind, ("hf" if tfs and min(tfs) == 1 else "intraday")


def suggest(idx, s, side, *, days_avail, grp="index", kb=None, threads=4, n=15, log=lambda m: None):
    """"+ Add similar indicators": the library's blocks ranked by what each adds NEXT TO the quant's own conditions — entry: the forward move of
    (its entry AND the block) against its entry alone; exit: its exits + the block judged on its own entries — never a block that repeats a
    condition already there (overlap) or is already there (the same key)"""
    kind, style = kind_style(s)
    if kind == "other":
        raise ValueError("Suggestions need a CE / PE buy or a sold straddle / strangle quant")
    c0 = s["cases"][0]
    extra = {"items": s.get("indicators") or [], "entry": (c0.get("entry") or {}).get("terms") or [], "exit": (c0.get("exit") or {}).get("terms") or []}
    P = Profile(idx, kind, style, grp=grp, log=log, days_avail=days_avail, extra=extra)
    b = base(P)
    lib = [i for i, x in enumerate(P.blocks) if x["side"] == side]
    ue = [i for i, x in enumerate(P.blocks) if x["side"] == "user_entry"]
    ux = [i for i, x in enumerate(P.blocks) if x["side"] == "user_exit"]
    mine = ue if side == "entry" else ux
    keys = {P.blocks[i]["key"] for i in mine}
    lib = [i for i in lib if P.blocks[i]["key"] not in keys]
    # "says the same thing" is judged against the quant's own indicator conditions — not its time-of-day ones (true almost all day)
    mine_cmp = [i for i in mine if not _reads_clock(P.blocks[i]["terms"][0])]
    red = redundancy(overlap(P, lib + mine_cmp, threads))
    nl = len(lib)
    prior_of = (lambda i: float(P.blocks[i]["prior"])) if not kb else (lambda i: kb.block_score(P.blocks[i], P.blocks[i]["prior"]))
    out = []
    if side == "entry":
        now = setstats(P, [ue], b, threads)[0] if ue else np.zeros(5)
        withs = setstats(P, [ue + [i] for i in lib], b, threads)
        for k, i in enumerate(lib):
            rep = max([red[k, nl + q] for q in range(len(mine_cmp))] or [0.0])
            if rep > RED_MAX:
                continue
            gain = float(withs[k][3] - now[3])
            out.append((gain + 0.5 * prior_of(i), i, rep, withs[k], gain))
    else:
        ep = eps(P, ue) if ue else np.zeros(0, np.int64)
        theta = 0.0 if P.mode == 0 else base(P, h=P.S["hold"])[1] / P.S["hold"]
        now = exit_eval(P, [ux], ep, theta, threads)[0] if ux else np.zeros(4)
        withs = exit_eval(P, [ux + [i] for i in lib], ep, theta, threads)
        for k, i in enumerate(lib):
            rep = max([red[k, nl + q] for q in range(len(mine_cmp))] or [0.0])
            if rep > RED_MAX:
                continue
            gain = float(withs[k][3] - now[3])
            out.append((gain + 0.5 * prior_of(i), i, rep, withs[k], gain))
    out.sort(key=lambda x: (-x[0], x[1]))
    res, seen_grp = [], set()
    for score, i, rep, w, gain in out:
        bl = P.blocks[i]
        if bl["group"] in seen_grp:                               # one level per idea × interval (the best one)
            continue
        seen_grp.add(bl["group"])
        res.append({"key": bl["key"], "idea": bl["idea"], "name": bl["name"], "why": bl["why"], "family": bl["family"], "role": bl["role"],
                    "xrole": bl.get("xrole"), "tf": bl["tf"], "items": bl["items"], "terms": bl["terms"], "score": round(score, 3),
                    "gain": round(gain, 2), "t_with": round(float(w[3]), 2), "n_with": int(w[0]), "n_now": int(now[0]), "new_info": round(1.0 - float(rep), 2)})
        if len(res) >= n:
            break
    return {"kind": kind, "style": style, "side": side, "now": {"t": round(float(now[3]), 2), "n": int(now[0])}, "blocks": res,
            "from": P.mk.days[P.mk.first].isoformat(), "split": P.split.isoformat()}
