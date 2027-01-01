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


# ── multi-tenant safety net (owner 2026-12-15: "all the data in my name never visible to another person — data privacy is the important
# one"): lens-api answers a person's own requests through a second database login, lens_web, which row-level security holds to that
# person's rows — set per connection from the signed-in session (`udb(uid)`); with no person set it sees no rows at all. The engine, the
# worker, the live service and the admin routes keep the owner login (they work for everyone). So a query that forgot its
# "WHERE user_id = …" still cannot return another person's row. lens_web cannot read the admin's secrets (Fyers / Dhan / Upstox tokens, the logs). ──
UID_SQL = "nullif(current_setting('lens.uid', true), '')::bigint"
OWN = {                                  # table → the condition that makes a row this person's
    "lens_users": f"id = {UID_SQL}",
    "lens_sessions": f"user_id = {UID_SQL}",              # (Account → signed-in devices: own sessions only)
    "lens_inbox": f"user_id = {UID_SQL}",                 # the Inbox (2026-12-15)
    "lens_inbox_prefs": f"user_id = {UID_SQL}",
    "lens_push_web": f"user_id = {UID_SQL}",               # phones (2026-12-15, Phase 3)
    "lens_push_app": f"user_id = {UID_SQL}",
    "lens_folders": f"user_id = {UID_SQL}",
    "lens_quants": f"user_id = {UID_SQL}",
    "lens_portfolios": f"user_id = {UID_SQL}",
    "bt_runs": f"user_id = {UID_SQL}",
    "live_accounts": f"user_id = {UID_SQL}",
    "live_deployments": f"user_id = {UID_SQL}",
    "live_portfolios": f"user_id = {UID_SQL}",            # live copies of a portfolio (2026-12-20)
    "live_versions": f"dep_id IN (SELECT id FROM live_deployments WHERE user_id = {UID_SQL})",   # a live quant's versions (2026-12-21)
    "tpl_kb": f"user_id = {UID_SQL}",
    "tpl_kb_log": f"user_id = {UID_SQL}",
    "opt_checkpoints": f"run_id IN (SELECT id FROM bt_runs WHERE user_id = {UID_SQL})",
    "opt_views": f"run_id IN (SELECT id FROM bt_runs WHERE user_id = {UID_SQL})",      # the output's lists of 1,000 settings (2026-12-27)
    "live_events": f"dep_id IN (SELECT id FROM live_deployments WHERE user_id = {UID_SQL})",
    "live_commands": f"dep_id IN (SELECT id FROM live_deployments WHERE user_id = {UID_SQL})",
    "live_dep_days": f"dep_id IN (SELECT id FROM live_deployments WHERE user_id = {UID_SQL})",   # the portfolio watch's daily P&L (2026-12-17)
    "live_orders": f"(account_id IN (SELECT id FROM live_accounts WHERE user_id = {UID_SQL}) OR dep_id IN (SELECT id FROM live_deployments WHERE user_id = {UID_SQL}))",
    "live_checks": f"account_id IN (SELECT id FROM live_accounts WHERE user_id = {UID_SQL})",
}
EXTRA_OWN = {}                           # tables added later (the Inbox, phones) register here before init_db runs
CLOSED = ("pf_caps", "lens_push_keys", "lens_totp", "lens_logins", "lens_admin_log", "fyers_settings", "fyers_oauth", "fyers_calls", "dhan_settings", "dhan_calls",
          "upstox_settings", "upstox_oauth", "upstox_calls",
          # the access manager (2026-12-24): read by the owner login only (main.current, the admin routes)
          "lens_modules", "lens_permissions", "lens_roles", "lens_role_permissions", "lens_user_roles", "lens_user_permissions")   # never readable by lens_web


def web_password():
    import hashlib
    import hmac
    return hmac.new(os.environ["LENS_SECRET"].encode(), b"lens_web database role", hashlib.sha256).hexdigest()


def _web_dsn():
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    d = conninfo_to_dict(os.environ["DATABASE_URL"])
    d.update(user="lens_web", password=web_password(), application_name="lens-web-user")
    return make_conninfo(**d)


def _reset(conn):
    conn.execute("SELECT set_config('lens.uid', '', false)")
    conn.commit()


upool = ConnectionPool(_web_dsn(), min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row}, reset=_reset) \
    if os.environ.get("LENS_SECRET") else None


class udb:
    """`with udb(uid) as c:` — a connection that sees only this person's rows (lens_web + row-level security)"""

    def __init__(self, uid):
        self.uid = int(uid["id"] if isinstance(uid, dict) else uid)

    def __enter__(self):
        if upool.closed:
            upool.open(wait=True, timeout=60)
        self._cm = upool.connection()
        c = self._cm.__enter__()
        c.execute("SELECT set_config('lens.uid', %s, false)", (str(self.uid),))
        return c

    def __exit__(self, *exc):
        return self._cm.__exit__(*exc)


WEB_VERSION = 1                          # raise when the rights / policies change in a way the fingerprint below cannot see


def setup_web_role(c):
    """the lens_web login, its rights and the row policies. The table rights and policies are written only when something changed (the
    tables, OWN, CLOSED, WEB_VERSION — a fingerprint kept in lens_meta): ALTER TABLE … ENABLE ROW LEVEL SECURITY / CREATE POLICY take each
    table's exclusive lock, and at every start beside the engine's own schema that deadlocked (2026-12-15). The password is set every start
    (no table lock)."""
    import hashlib
    import json as _json
    from psycopg import sql
    c.execute("CREATE TABLE IF NOT EXISTS lens_meta (key text PRIMARY KEY, val text NOT NULL)")
    c.execute("""DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lens_web') THEN
        CREATE ROLE lens_web LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
      END IF; END $$""")
    c.execute(sql.SQL("ALTER ROLE lens_web LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD {}").format(sql.Literal(web_password())))
    c.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO lens_web").format(sql.Identifier(c.info.dbname)))
    c.execute("GRANT USAGE ON SCHEMA public TO lens_web")
    tables = sorted(r["tablename"] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall())
    own = {**OWN, **EXTRA_OWN}
    fp = hashlib.sha256(_json.dumps([WEB_VERSION, tables, sorted(own.items()), sorted(CLOSED)]).encode()).hexdigest()
    have = c.execute("SELECT val FROM lens_meta WHERE key = 'web_role'").fetchone()
    pol = c.execute("SELECT count(*) AS n FROM pg_policies WHERE policyname = 'lens_own'").fetchone()["n"]
    if have and have["val"] == fp and pol == len([t for t in own if t in tables]):
        return
    for t in tables:
        if t in CLOSED:
            c.execute(sql.SQL("REVOKE ALL ON {} FROM lens_web").format(sql.Identifier(t)))
            continue
        c.execute(sql.SQL("GRANT SELECT ON {} TO lens_web").format(sql.Identifier(t)))
        if t in own:
            c.execute(sql.SQL("GRANT INSERT, UPDATE, DELETE ON {} TO lens_web").format(sql.Identifier(t)))
            c.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(t)))
            c.execute(sql.SQL("DROP POLICY IF EXISTS lens_own ON {}").format(sql.Identifier(t)))
            c.execute(sql.SQL("CREATE POLICY lens_own ON {} TO lens_web USING ({}) WITH CHECK ({})").format(
                sql.Identifier(t), sql.SQL(own[t]), sql.SQL(own[t])))
        else:
            c.execute(sql.SQL("REVOKE INSERT, UPDATE, DELETE ON {} FROM lens_web").format(sql.Identifier(t)))
    c.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO lens_web")
    c.execute("INSERT INTO lens_meta (key, val) VALUES ('web_role', %s) ON CONFLICT (key) DO UPDATE SET val = EXCLUDED.val", (fp,))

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
-- copied from another Lens (2026-12-23, transfer.py): its backtest runs again here / it is analysed here once its quants' backtests are done
ALTER TABLE lens_quants ADD COLUMN IF NOT EXISTS rerun_pending BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE lens_portfolios ADD COLUMN IF NOT EXISTS analyse_pending BOOLEAN NOT NULL DEFAULT false;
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
        from . import users                           # sign-in from lens/.env: sessions, the authenticator's last step (2026-12-15)
        _run(c, users.SCHEMA)
        from . import access                          # the access manager (2026-12-24): pages, permissions, roles, starting roles
        _run(c, access.SCHEMA)
        access.sync_catalogue(c)
        access.seed(c)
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
        from . import upstox, vendors                     # Upstox, the third data vendor; the on / off switch of all three (2027-01-01)
        _run(c, upstox.SCHEMA)
        _run(c, vendors.SCHEMA)
        from . import futfill                             # missing futures days from Fyers' continuous series (2026-12-10)
        _run(c, futfill.SCHEMA)
        from .live import hub as live_hub                 # Lens Live: feed stats, the per-person Live switch (2026-12-10)
        _run(c, live_hub.SCHEMA)
        from .live import paper as live_paper             # Lens Live: deployments (Paper / Live) and their events (2026-12-11)
        _run(c, live_paper.SCHEMA)
        from .live import pfwatch                         # the live portfolios' daily P&L (2026-12-17)
        _run(c, pfwatch.SCHEMA)
        from .engine import pf as _pf                     # the portfolio manager's market-limit cache (2026-12-17)
        _run(c, _pf.SCHEMA)
        from .engine import kb as tpl_kb                  # the template agent's knowledge base (2026-12-10; per person since 2026-12-15)
        _run(c, tpl_kb.SCHEMA)
        _run(c, tpl_kb.SCHEMA_PER_USER)
        from . import inbox                               # the Inbox (2026-12-15): notices per person, the phone choices
        _run(c, inbox.SCHEMA)
        from . import push                                # phone notifications (2026-12-15, Phase 3): Lens's own keys, the phones
        _run(c, push.SCHEMA)
        push.ensure_keys(c)
        if os.environ.get("LENS_SECRET"):                 # the per-person login + row-level security (2026-12-15; lens-api, worker, live)
            setup_web_role(c)
