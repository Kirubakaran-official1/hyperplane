"""The stored library of the genetic mutation (owner 2026-12-25: "store the formula with the indicator, directly patch and test with the mutation …
use this only, it will reduce time, else utilize the existing one").

Every gene (an indicator's value or a ready-made formula over the script's minutes) is worked out once and kept on the engine's fast disk:
its one byte a minute with its levels, and — for the genes the formulas are built from — its exact float64 values. The next mutation of the
same script and dates reads them. Nothing approximate: a file's name is a fingerprint of everything its numbers depend on (the script's data
build, the days loaded, the ranked days, the indicator with its settings, the engine's own indicator code), and each file carries a checksum;
a file that is missing, short or damaged is worked out again, exactly as without the store. No fast disk (the server) → the store is off.
LENS_GENE_STORE=0 switches it off, LENS_GENE_STORE_GB (6) is the most it may take — the oldest scripts' files go first."""
import hashlib
import json
import os
import shutil
import struct
import zlib

import numpy as np

from .. import blocks

DIR = os.path.join(blocks.FAST, "_library") if blocks.FAST and os.environ.get("LENS_GENE_STORE", "1") != "0" else ""
MAX_GB = float(os.environ.get("LENS_GENE_STORE_GB", "6"))
_CODE = None


def _code():
    """a fingerprint of the code the values come from: another engine never reads this one's files"""
    global _CODE
    if _CODE is None:
        from . import core
        h = hashlib.md5(str(core.VERSION).encode())
        here = os.path.dirname(os.path.abspath(__file__))
        for f in ("indicators.py", "optind.py", "sim.py", "market.py", "gmplan.py", "genmut.py"):
            with open(os.path.join(here, f), "rb") as fh:
                h.update(fh.read())
        _CODE = h.hexdigest()
    return _CODE


def folder(mk):
    """where this market's values lie (None = no store)"""
    if not DIR or not getattr(mk, "built", None):
        return None
    k = json.dumps([_code(), mk.idx, str(mk.built), str(mk.days[0]), str(mk.days[-1]), len(mk.days), int(mk.first), int(getattr(mk, "N", 375))])
    return os.path.join(DIR, mk.idx, hashlib.md5(k.encode()).hexdigest()[:20])


def key_of(operand, inds, mk):
    """a gene's fingerprint: its operand with every indicator it reads written out (never its name), and the data build of another script"""
    from .sweep import ind_key

    def full(o):
        if isinstance(o, dict):
            d = {k: full(v) for k, v in o.items()}
            if isinstance(o.get("ind"), str):
                x = inds[o["ind"]]
                d["ind"] = ind_key(x)
                sc = x.get("script")
                if sc and sc != mk.idx:
                    d["_built"] = str(mk.other(sc)[0].built)
            return d
        return [full(v) for v in o] if isinstance(o, (list, tuple)) else o
    return hashlib.md5(json.dumps(full(operand), sort_keys=True, default=str).encode()).hexdigest()


_AS = {0: float, 1: np.float64, 2: int}                            # (a level keeps its very number type: round() differs between them)


def _put(path, head, body):
    tmp = f"{path}.{os.getpid()}.tmp"
    h = json.dumps(head).encode()
    with open(tmp, "wb") as f:
        f.write(struct.pack("<III", len(h), zlib.crc32(h), zlib.crc32(body)))
        f.write(h)
        f.write(body)
    os.replace(tmp, path)


def _get(path, n):
    """(head, the n bytes) of a file, or None when it is not there or not whole"""
    try:
        with open(path, "rb") as f:
            a, b, c = struct.unpack("<III", f.read(12))
            h, body = f.read(a), f.read(n + 1)
        if len(body) != n or zlib.crc32(h) != b or zlib.crc32(body) != c:
            return None
        return json.loads(h), body
    except (OSError, ValueError, struct.error):
        return None


def read(d, key, lohi, DN, want_values):
    """(levels, the bytes, the float64 values or None) — None when anything of it is missing"""
    g = _get(os.path.join(d, f"{key}_{lohi[0]}_{lohi[1]}.b"), DN)
    if g is None:
        return None
    v = None
    if want_values:
        v = _get(os.path.join(d, f"{key}.v"), DN * 8)
        if v is None:
            return None
        v = v[1]
    return [_AS[t](x) for x, t in g[0]], g[1], v


def write(d, key, lohi, lv, data, values):
    try:
        os.makedirs(d, exist_ok=True)
        _put(os.path.join(d, f"{key}_{lohi[0]}_{lohi[1]}.b"), [[float(x), 1 if isinstance(x, np.floating) else 2 if isinstance(x, int) else 0] for x in lv], data)
        p = os.path.join(d, f"{key}.v")
        if values is not None and not os.path.exists(p):
            _put(p, [], np.ascontiguousarray(values, np.float64).tobytes())
    except OSError:                                                # (a full disk: worked out each time, as before)
        pass


def tidy(d):
    """this folder was used now; folders beyond MAX_GB go, the longest unused first (never this one)"""
    try:
        os.utime(d)
        al = []
        for a in os.listdir(DIR):
            for b in os.listdir(os.path.join(DIR, a)):
                p = os.path.join(DIR, a, b)
                al.append((os.path.getmtime(p), sum(x.stat().st_size for x in os.scandir(p)), p))
        room = MAX_GB * 1e9
        for t, size, p in sorted(al, reverse=True):
            room -= size
            if room < 0 and p != d:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass
