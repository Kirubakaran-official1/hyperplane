"""Where volume is read (owner 2026-12-31, Q1888: "use proper equity and future … make sure it will not happen again").

An index has no volume of its own: nobody trades NIFTY itself. Fyers sends a number for it only since 1 Jul 2025 (0 before), Quantman has
none at all — so MFI on the index stood at 100 for years here and never had a value there: no entries. Everything that needs volume (VWAP, MFI, OBV,
a candle's own volume) therefore reads the FUTURE on an index. A stock's line and a commodity's line (its near future) have real volume: unchanged.

  fix(s)          a NEW quant's volume readings moved to the future → (strategy, names moved)
  reads(s)        the names that read an index's own volume (an older quant: it never changes, a search from it is refused)
  source(mk, idx) where a search's volume conditions read: "fut" / "spot", or None = no usable volume"""
import copy

import numpy as np

TYPES = ("vwap", "mfi", "obv")
MIN_DAYS = 0.95                                                    # volume on at least this share of the period's days


def is_index(idx):
    from .. import fyers as fy
    # a Delta perpetual: its spot line is Delta's index price, which nobody trades either — the volume is the perpetual's (2027-01-01)
    return ((fy.INDICES.get(idx) or {}).get("grp") or "index") in ("index", "delta")


def line_source(idx, src="spot"):
    """the source a volume indicator reads beside a quant that reads `src`"""
    return "fut" if src == "spot" and is_index(idx) else src


def _on_index(s, x):
    return isinstance(x, dict) and (x.get("source") or "spot") == "spot" and x.get("type") not in ("math", "prev", "signal") \
        and is_index(x.get("script") or s.get("index"))


def _refs(node, ids, hit):
    """hit(the dict, its key) for every place that reads the volume of one of `ids`"""
    if isinstance(node, dict):
        if node.get("out") == "volume":
            for k in ("ind", "of"):
                if isinstance(node.get(k), str) and node[k] in ids:
                    hit(node, k)
        for v in node.values():
            _refs(v, ids, hit)
    elif isinstance(node, list):
        for v in node:
            _refs(v, ids, hit)


def reads(s):
    inds = [x for x in (s or {}).get("indicators") or [] if _on_index(s, x)]
    names = [x.get("name") or x["id"] for x in inds if x.get("type") in TYPES]
    by, seen = {x.get("id"): x.get("name") or x.get("id") for x in inds}, []
    _refs(s, by, lambda n, k: seen.append(by[n[k]]))
    return list(dict.fromkeys(names + [f"{n} (its volume)" for n in seen]))


def fix(s):
    moved = reads(s)
    if not moved:
        return s, []
    s = copy.deepcopy(s)
    inds = s["indicators"]
    for x in inds:
        if x.get("type") in TYPES and _on_index(s, x):
            x["source"] = "fut"
    own = {x["id"]: x for x in inds if _on_index(s, x)}            # a candle's volume: its own copy on the future (its prices stay on the index)
    ids, made = {x["id"] for x in inds}, {}

    def hit(n, k):
        i = n[k]
        if i not in made:
            j = f"{i}_vol"
            while j in ids:
                j += "x"
            ids.add(j)
            made[i] = {**copy.deepcopy(own[i]), "id": j, "name": f"{own[i].get('name') or i} (future)"[:80], "source": "fut"}
        n[k] = made[i]["id"]
    _refs(s, own, hit)
    s["indicators"] = [y for x in inds for y in ([x, made[x["id"]]] if x["id"] in made else [x])]
    return s, moved


def words(names):
    n = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    return f"{n} read the index's own volume, which does not exist in most years"


def _has(a):
    try:
        v = np.asarray(a)[..., 4]
    except (IndexError, TypeError):
        return False
    if not v.size:
        return False
    v = np.where(np.isfinite(v), v, 0)
    return bool((v.reshape(len(v), -1) > 0).any(axis=1).mean() >= MIN_DAYS)


def source(mk, idx):
    src = line_source(idx)
    try:
        return src if _has(mk.series(src, None)) else None
    except (IndexError, KeyError, TypeError, AttributeError):
        return None
