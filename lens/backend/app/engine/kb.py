"""The template agent's knowledge base (owner 2026-12-10: "agent doesn't mean an AI model — a knowledge base that keeps on updating from the
optimization, the mutation, the manual optimization and every individual quant … the Trained agent template"; learning pooled across all
users: "everyone's pooled").

What is kept: per context (what the quant trades · style · instrument group) and side (entry / exit), per condition ATOM (tpl.atom: a term
with its level taken out — "rsi(period=14)@5.value above #"), the evidence: tries, gain (Σ weight × quality in −1 … 1), wins, and per level
the same. Never a quant or a name — only these counts. PER PERSON since 2026-12-15 (owner: "multi-tenant — all the data in my name never
visible to another person"; it was pooled across everyone from 2026-12-10): every row carries its owner's user_id and a person's templates,
mutations and optimizations read and teach only their own rows.

Evidence decays (half-life HALF_DAYS) so what worked long ago fades; a score is shrunk to the library's prior until the evidence is there
(K pseudo-tries). Sources and their weights:
  backtest (any finished quant, by its own quality)                  W_BACKTEST  — weak: conditions that merely sat in a good quant;
  template (a made template, judged on its UNSEEN months)            W_TEMPLATE;
  optimizer (genetic optimization / mutation / manual — what the     W_OPT       — strong: added / removed / re-levelled conditions and
    winner added, removed or re-levelled, and whether it beat the quant)           whether that made the quant better.
"""
import json
import math

from . import tpl as TP

HALF_DAYS = 120.0
K = 5.0                     # pseudo-tries of the prior
W_BACKTEST, W_TEMPLATE, W_OPT = 0.2, 0.5, 1.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS tpl_kb (
  ctx text NOT NULL,
  side text NOT NULL,
  atom text NOT NULL,
  tries double precision NOT NULL DEFAULT 0,
  gain double precision NOT NULL DEFAULT 0,
  wins double precision NOT NULL DEFAULT 0,
  levels jsonb NOT NULL DEFAULT '{}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (ctx, side, atom));
CREATE TABLE IF NOT EXISTS tpl_kb_log (
  id bigserial PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT now(),
  source text NOT NULL,
  ctx text NOT NULL,
  n int NOT NULL DEFAULT 0,
  quality double precision,
  note text NOT NULL DEFAULT '');
ALTER TABLE tpl_kb ADD COLUMN IF NOT EXISTS user_id bigint;
ALTER TABLE tpl_kb_log ADD COLUMN IF NOT EXISTS user_id bigint;
"""
# per person (2026-12-15): the pooled rows go to the person with the most quants (on the server the only one), then the key includes the person
SCHEMA_PER_USER = """
DO $$
DECLARE owner bigint;
BEGIN
  IF EXISTS (SELECT 1 FROM tpl_kb WHERE user_id IS NULL) OR EXISTS (SELECT 1 FROM tpl_kb_log WHERE user_id IS NULL) THEN
    SELECT user_id INTO owner FROM lens_quants GROUP BY user_id ORDER BY count(*) DESC, user_id LIMIT 1;
    UPDATE tpl_kb SET user_id = owner WHERE user_id IS NULL;
    UPDATE tpl_kb_log SET user_id = owner WHERE user_id IS NULL;
    DELETE FROM tpl_kb WHERE user_id IS NULL;
    DELETE FROM tpl_kb_log WHERE user_id IS NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'tpl_kb_user_pkey') THEN
    ALTER TABLE tpl_kb DROP CONSTRAINT IF EXISTS tpl_kb_pkey;
    ALTER TABLE tpl_kb ALTER COLUMN user_id SET NOT NULL;
    ALTER TABLE tpl_kb ADD CONSTRAINT tpl_kb_user_pkey PRIMARY KEY (user_id, ctx, side, atom);
    ALTER TABLE tpl_kb_log ALTER COLUMN user_id SET NOT NULL;
    CREATE INDEX IF NOT EXISTS tpl_kb_log_user ON tpl_kb_log (user_id, id DESC);
  END IF;
END $$;
"""


def ctx_of(kind, style, grp):
    g = grp if grp in ("commodity", "delta") else "stock" if grp in ("fno", "spot", "stock") else "index"
    return f"{kind}|{style}|{g}"


def quality(m):
    """a quant's quality −1 … 1 from its numbers: profit ÷ worst fall (1 = break-even quality, 4 = good) and the Kelly number; few
    trades → closer to 0"""
    trades = int(m.get("trades") or 0)
    if trades == 0:
        return 0.0, 0.0
    profit, dd = float(m.get("profit") or 0.0), float(m.get("max_drawdown", m.get("max_dd")) or 0.0)
    ratio = profit / max(dd, 1.0)
    q = math.tanh((ratio - 1.0) / 3.0)
    kelly = m.get("risk_per_trade", m.get("kelly"))
    if kelly is not None:
        q = 0.8 * q + 0.2 * math.tanh(float(kelly) / 2.0)
    return max(-1.0, min(1.0, q)), min(1.0, trades / 30.0)


def _upsert(c, uid, rows, source, ctx, q, note=""):
    """rows: [(side, atom, level, weight, gain)] — decayed by the time since the row last changed, then added (one statement a row)"""
    for side, atom, lv, w, g in rows:
        lvk = "" if lv is None else (str(int(lv)) if float(lv).is_integer() else f"{lv:g}")
        c.execute("""
            INSERT INTO tpl_kb AS k (user_id, ctx, side, atom, tries, gain, wins, levels) VALUES (%(uid)s, %(ctx)s, %(side)s, %(atom)s, %(w)s, %(g)s, %(win)s,
                   CASE WHEN %(lv)s = '' THEN '{}'::jsonb ELSE jsonb_build_object(%(lv)s, jsonb_build_array(%(w)s, %(g)s)) END)
            ON CONFLICT (user_id, ctx, side, atom) DO UPDATE SET
              tries = k.tries * pow(0.5, extract(epoch FROM now() - k.updated_at) / 86400.0 / %(half)s) + %(w)s,
              gain = k.gain * pow(0.5, extract(epoch FROM now() - k.updated_at) / 86400.0 / %(half)s) + %(g)s,
              wins = k.wins * pow(0.5, extract(epoch FROM now() - k.updated_at) / 86400.0 / %(half)s) + %(win)s,
              levels = CASE WHEN %(lv)s = '' THEN k.levels ELSE jsonb_set(k.levels, ARRAY[%(lv)s], jsonb_build_array(
                         coalesce((k.levels -> %(lv)s ->> 0)::float8, 0) + %(w)s, coalesce((k.levels -> %(lv)s ->> 1)::float8, 0) + %(g)s)) END,
              updated_at = now()""",
                  {"uid": int(uid), "ctx": ctx, "side": side, "atom": atom, "w": float(w), "g": float(g), "win": float(w) if g > 0 else 0.0, "lv": lvk, "half": HALF_DAYS})
    c.execute("INSERT INTO tpl_kb_log (user_id, source, ctx, n, quality, note) VALUES (%s, %s, %s, %s, %s, %s)", (int(uid), source, ctx, len(rows), q, note[:200]))


def _atoms(s, case=None):
    return [(side, a, lv) for ci, side, a, lv in TP.decompose(s) if case is None or ci == case]


def learn_quant(c, uid, s, metrics, grp, source="backtest", weight=W_BACKTEST, note=""):
    """a finished quant: each of its conditions gets the quant's quality (weak evidence — it sat in a good or a bad quant)"""
    from .tplmake import kind_style
    kind, style = kind_style(s)
    if kind == "other":
        return 0
    q, conf = quality(metrics)
    w = weight * conf
    if w <= 0:
        return 0
    rows = [(side, a, lv, w, w * q) for side, a, lv in _atoms(s)]
    _upsert(c, uid, rows, source, ctx_of(kind, style, grp), q, note)
    return len(rows)


def learn_diff(c, uid, before, after, improved, grp, source="optimizer", note=""):
    """an optimizer's winner against the quant it started from: conditions it ADDED get +improved, ones it REMOVED −improved (removing them
    helped), a condition whose level it changed: the new level +, the old one −; the ones kept a small share. improved −1 … 1 (> 0: the
    winner was better on the unseen days too)"""
    from .tplmake import kind_style
    kind, style = kind_style(before)
    if kind == "other" or not improved:
        return 0
    A = {(sd, a): lv for sd, a, lv in _atoms(before)}
    B = {(sd, a): lv for sd, a, lv in _atoms(after)}
    w, rows = W_OPT, []
    for k, lv in B.items():
        if k not in A:
            rows.append((k[0], k[1], lv, w, w * improved))
        elif lv is not None and A[k] is not None and lv != A[k]:
            rows.append((k[0], k[1], lv, w, w * improved))
            rows.append((k[0], k[1], A[k], 0.5 * w, -0.5 * w * improved))
        else:
            rows.append((k[0], k[1], lv, 0.2 * w, 0.2 * w * improved))
    for k, lv in A.items():
        if k not in B:
            rows.append((k[0], k[1], lv, w, -w * improved))
    if rows:
        _upsert(c, uid, rows, source, ctx_of(kind, style, grp), improved, note)
    return len(rows)


class KB:
    """a read-only view for one person and one context, loaded once (the template maker's scores)"""

    def __init__(self, c, uid, kind, style, grp):
        self.ctx = ctx_of(kind, style, grp)
        self.rows = {(r["side"], r["atom"]): r for r in c.execute(
            "SELECT side, atom, tries * pow(0.5, extract(epoch FROM now() - updated_at) / 86400.0 / %s) AS tries, "
            "gain * pow(0.5, extract(epoch FROM now() - updated_at) / 86400.0 / %s) AS gain, levels FROM tpl_kb WHERE user_id = %s AND ctx = %s",
            (HALF_DAYS, HALF_DAYS, int(uid), self.ctx)).fetchall()}
        self.evidence = round(sum(float(r["tries"]) for r in self.rows.values()), 1)

    def atom_score(self, side, atom, lv, prior):
        """−1 … 1: the evidence's mean shrunk to the prior (prior 0 … 1 → −0.3 … 0.3), the level's own evidence added"""
        p = (2.0 * prior - 1.0) * 0.3
        r = self.rows.get(("entry" if side == "entry" else "exit", atom))
        if not r:
            return p
        s = (float(r["gain"]) + K * p) / (float(r["tries"]) + K)
        if lv is not None:
            lvk = str(int(lv)) if float(lv).is_integer() else f"{lv:g}"
            L = (r["levels"] or {}).get(lvk)
            if L:
                s += 0.5 * float(L[1]) / (float(L[0]) + 3.0)
        return max(-1.0, min(1.0, s))

    def block_score(self, block, prior):
        """a library block's score on the prior's scale (0 … 1)"""
        items = {x["id"]: x for x in block["items"]}
        vals = []
        for t in block["terms"]:
            a, lv = TP.atom(TP.canon_term(t, items))
            vals.append(self.atom_score("entry" if block["side"] == "entry" else "exit", a, lv, prior))
        s = sum(vals) / len(vals) if vals else 0.0
        return (s + 1.0) / 2.0


def summary(c):
    """the admin's view: evidence per context, the last lessons"""
    ctx = c.execute("SELECT ctx, count(*) AS atoms, round(sum(tries)::numeric, 1) AS tries, max(updated_at) AS last FROM tpl_kb GROUP BY ctx ORDER BY ctx").fetchall()
    log = c.execute("SELECT at, source, ctx, n, quality, note FROM tpl_kb_log ORDER BY id DESC LIMIT 50").fetchall()
    return {"contexts": ctx, "log": log}


def to_json(x):
    return json.loads(json.dumps(x, default=str))
