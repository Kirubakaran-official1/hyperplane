"""Hyperplane LENS database — its own PostgreSQL (container lens-db), never Hyperplane's.

  lens_users   one row per person: sign-up details, status (pending → approved / blocked), lock-out counters
  lens_logins  every sign-in attempt, good or bad (who, when, result, device, address) — Hyperplane admin → Lens admin → Sign-ins
  lens_admin_log  what a Hyperplane admin changed (approve, block)
"""
import re
import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row})   # one transaction per `with pool.connection()`

SCHEMA = """
CREATE TABLE IF NOT EXISTS lens_users (
    id             BIGSERIAL PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL,
    phone          TEXT NOT NULL DEFAULT '',
    pw_hash        TEXT NOT NULL,
    role           TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    status         TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'blocked')),
    session_ver    INT NOT NULL DEFAULT 1,
    failed_logins  INT NOT NULL DEFAULT 0,
    locked_until   TIMESTAMPTZ,
    signup_ip      TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_at    TIMESTAMPTZ,
    approved_by    TEXT,
    last_login_at  TIMESTAMPTZ,
    login_count    INT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lens_logins (
    id        BIGSERIAL PRIMARY KEY,
    user_id   BIGINT REFERENCES lens_users(id) ON DELETE SET NULL,
    email     TEXT NOT NULL DEFAULT '',
    ok        BOOLEAN NOT NULL,
    reason    TEXT NOT NULL,
    ip        TEXT NOT NULL DEFAULT '',
    device    TEXT NOT NULL DEFAULT '',
    at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS lens_logins_at ON lens_logins (at DESC);
-- one-time links from Hyperplane admin → Lens (2026-12-11: no Lens sign-in page on the server): the token's sha256, 60 s, single use
CREATE TABLE IF NOT EXISTS lens_sso (
  token_hash text PRIMARY KEY, admin text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), used_at timestamptz);
CREATE INDEX IF NOT EXISTS lens_logins_user ON lens_logins (user_id, at DESC);
CREATE TABLE IF NOT EXISTS lens_admin_log (
    id        BIGSERIAL PRIMARY KEY,
    admin_id  BIGINT REFERENCES lens_users(id) ON DELETE SET NULL,
    action    TEXT NOT NULL,
    target_id BIGINT,
    detail    JSONB NOT NULL DEFAULT '{}'::jsonb,
    at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- a person's quants (saved backtest strategies) in folders, one level deep (owner 2026-11-21)
CREATE TABLE IF NOT EXISTS lens_folders (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, name)
);
CREATE TABLE IF NOT EXISTS lens_quants (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
    folder_id    BIGINT REFERENCES lens_folders(id) ON DELETE SET NULL,
    name         TEXT NOT NULL,
    strategy     JSONB NOT NULL,
    favourite    BOOLEAN NOT NULL DEFAULT false,
    last_run_id  BIGINT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS lens_quants_user ON lens_quants (user_id, updated_at DESC);
-- the portfolio manager (owner 2026-12-02): a saved portfolio = quants [{id, size}] + settings {capital, limit, months, sure, fill_pct};
-- its analyses are bt_runs of kind 'portfolio' (strategy.portfolio_id), the newest in last_run_id
CREATE TABLE IF NOT EXISTS lens_portfolios (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    quants       JSONB NOT NULL,
    settings     JSONB NOT NULL,
    last_run_id  BIGINT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS lens_portfolios_user ON lens_portfolios (user_id, updated_at DESC);
"""


_ADD_COL = re.compile(r"^\s*ALTER TABLE (?:IF EXISTS )?(\w+) ADD COLUMN IF NOT EXISTS (\w+)", re.I)
_ADD_IDX = re.compile(r"^\s*CREATE (?:UNIQUE )?INDEX IF NOT EXISTS (\w+)", re.I)


def _run(c, sql):
    """a schema script, statement by statement — an ALTER TABLE … ADD COLUMN or CREATE INDEX that already exists is skipped (2026-12-10:
    even "IF NOT EXISTS" takes the table's lock, and a deploy then deadlocked the running evening download, job 74)"""
    if "$$" in sql:
        c.execute(sql)
        return
    sql = re.sub(r"--[^\n]*", "", sql)                    # comments out first (one held a ";")
    for st in (s.strip() for s in sql.split(";")):
        if not st or all(not ln.strip() or ln.strip().startswith("--") for ln in st.splitlines()):
            continue
        m = _ADD_COL.match(re.sub(r"^(\s*--[^\n]*\n)+", "", st))
        if m and c.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s AND column_name = %s",
                           (m.group(1).lower(), m.group(2).lower())).fetchone():
            continue
        m = _ADD_IDX.match(re.sub(r"^(\s*--[^\n]*\n)+", "", st))
        if m and c.execute("SELECT 1 FROM pg_indexes WHERE schemaname = current_schema() AND indexname = %s", (m.group(1).lower(),)).fetchone():
            continue
        c.execute(st)


def init_db():
    pool.open(wait=True, timeout=60)
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(727101)")
        _run(c, SCHEMA)
        from . import fyers, lab                      # Fyers Data Lab (Phase 3): settings, call log, jobs, manifest, probe results
        _run(c, fyers.SCHEMA)
        _run(c, lab.SCHEMA)
        from .engine import runner             # backtest engine: runs, lot sizes
        _run(c, runner.SCHEMA)
        from .live import instruments                 # Lens Live: the instrument map (Fyers ↔ Shoonya ↔ Flattrade by exchange token)
        _run(c, instruments.SCHEMA)
        from .live import accounts as live_accounts       # Lens Live: each person's broker accounts (sealed)
        _run(c, live_accounts.SCHEMA)
        from . import dhan                                # Dhan: the admin's second data source (sealed token)
        _run(c, dhan.SCHEMA)
        from . import upstox                              # Upstox: the admin's source for expired contracts Fyers lacks
        _run(c, upstox.SCHEMA)
        from . import futfill                             # missing futures days from Fyers' continuous series (2026-12-10)
        _run(c, futfill.SCHEMA)
        from .live import hub as live_hub                 # Lens Live: feed stats, the per-person Live switch (2026-12-10)
        _run(c, live_hub.SCHEMA)
        from .live import paper as live_paper             # Lens Live: deployments (Paper / Live) and their events (2026-12-11)
        _run(c, live_paper.SCHEMA)
        from .engine import kb as tpl_kb                  # the template agent's knowledge base (2026-12-10, pooled — no user ids)
        _run(c, tpl_kb.SCHEMA)
