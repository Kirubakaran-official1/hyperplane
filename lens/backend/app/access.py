"""
Lens access manager (owner 2026-12-24: "only the admin can see the data login application in the side nav … a proper access manager for the
Lens admin like Hyperplane's … I can provide those accesses to others if needed … Permission manager, Permissions ↔ Roles, Roles ↔ Users,
everything exactly"). A port of Hyperplane's permissions.py + access_admin.py onto Lens's own database (Lens never reads Hyperplane's).

Model (NIST RBAC + direct grants):  person → roles → permissions "<page>:<action>"  +  person → direct grants (reason, optional last day).
  * "<page>:view" = open that page of the Lens app (its side-nav item); every other action requires its page's view (one level deep).
  * The catalogue lives HERE, in code; init syncs it every start (new keys added, code-owned fields follow the code, the admin's label /
    description / group / owner-level / on-off kept, keys gone from the code → retired, never deleted).
  * Effective = held through a role or an active direct grant, the permission on and not retired, and the one it requires effective too —
    one view (lens_effective_permissions) answers it for the API guard (main.current), the side nav (/api/me) and the admin screens.
  * People still come from lens/.env (who can sign in: password + authenticator). The role on their line is their STARTING role only: given
    once, when the person first has no role here; after that the access manager decides (owner's choice 2026-12-24).
  * The screens are Hyperplane's own access manager (frontend/src/access) in Hyperplane ⚙ Admin → Lens admin → Access manager; Hyperplane
    passes /api/admin/lens/acc/* to /internal/admin/acc/* here with the shared admin key. Same answers as Hyperplane's API (the people are
    sent under the same field names — "customer" — so the same screens read them).
"""
import json
from datetime import date, datetime

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .db import pool

IST_SQL = "(now() AT TIME ZONE 'Asia/Kolkata')::date"
ACTIVE_GRANT = f"(g.expires_on IS NULL OR g.expires_on >= {IST_SQL})"
ROLE_NAME_MAX, ROLE_DESC_MAX = 40, 200
PAGE_MAX, BULK_MAX = 200, 5000
OWNER_CONFIRM = "This gives owner-level access. Send confirm_owner_level to go ahead."

# the pages of the Lens app (the side nav, in its order): key, name, description
MODULES = (
    ("dashboard", "Dashboard", "The home page: your best quants, runs and live summary"),
    ("quants", "Quants", "Backtest quants: the builder, results, the Optimizer and the research tools"),
    ("commodity", "Commodity", "Commodity quants (Gold, Silver, Crude Oil … on MCX)"),
    ("delta", "Delta Exchange", "Quants on Delta Exchange: crypto, US stocks, metals and oil — perpetual futures and daily options, open day and night"),
    ("premium", "Premium Finder", "The best option premium of every script with options — weekly / monthly, CE / PE — from the market itself"),
    ("queue", "Queue", "The optimizations and mutations: what runs, what waits and what each one found"),
    ("pm", "Portfolio manager", "Portfolios of quants: sizes, diversification, compounding"),
    ("live", "Live", "Live trading: paper, shadow and real orders"),
    ("brokers", "Brokers", "Broker accounts for live orders (Flattrade, Shoonya …)"),
    ("inbox", "Inbox", "Every trade, sign-in reminders and research notices"),
    ("datalogin", "Data login", "The market-data vendors for the whole of Lens (Fyers, Dhan, Upstox): sign-in, on / off, the main one"),
)
# key, label, description, requires, owner-level (restricted)
PERMISSIONS = (
    ("dashboard:view", "Open Dashboard", "The home page with your best quants and runs", None, False),
    ("quants:view", "Open Quants", "Build and backtest quants, results, the Optimizer, templates and import / export", None, False),
    ("commodity:view", "Open Commodity", "Commodity quants on MCX (Gold, Silver, Crude Oil …)", "quants:view", False),
    ("delta:view", "Open Delta Exchange", "Quants on Delta Exchange: crypto, US stocks, metals and oil (apart from the MCX commodities)", "quants:view", False),
    ("premium:view", "Open Premium Finder",
     "The best premium of every script with options (indices, stocks, commodities): fills, tracking, stop-loss hunting, where the liquidity lies",
     None, False),
    ("queue:view", "Open Queue", "Every optimization and mutation: running, waiting (change the order) and finished, with its result", "quants:view", False),
    ("pm:view", "Open Portfolio manager", "Portfolios of your quants: lots, diversification, compounding, deep research", "quants:view", False),
    ("live:view", "Open Live", "Deploy quants live — paper, shadow or real orders through a broker", "quants:view", False),
    ("brokers:view", "Open Brokers", "Add and sign in broker accounts for live orders", None, False),
    ("inbox:view", "Open Inbox", "Every trade, broker sign-in reminders and research notices", None, False),
    ("inbox:system", "System and data sign-in notices",
     "The Inbox's admin notices: data sign-in (Fyers / Dhan / Upstox) reminders, feeds and disk alerts", "inbox:view", True),
    ("datalogin:view", "Open Data login",
     "Sign in Fyers, Dhan and Upstox for the whole of Lens, switch each one on or off, choose the main one (the same connection as Hyperplane's Lens admin) — every backtest and live price uses it",
     None, True),
)
KEYS = tuple(p[0] for p in PERMISSIONS)
assert all(r is None or r in KEYS for *_, r, _ in PERMISSIONS)
assert all(r is None or dict((k, q) for k, _, _, q, _ in PERMISSIONS)[r] is None for *_, r, _ in PERMISSIONS), "requires is one level deep"
# the starting roles (from the role on a person's lens/.env line) — seeded once; afterwards the admin edits them freely
SEED_ROLES = (
    ("Admin", "Everything, including the data login and the system notices", set(KEYS), False, True),
    ("Trader", "Research and Live trading", set(KEYS) - {"datalogin:view", "inbox:system"}, False, False),
    ("Member", "Research only — no Live, no brokers", {"dashboard:view", "quants:view", "commodity:view", "delta:view", "premium:view", "queue:view", "pm:view", "inbox:view"}, True, False),
)
# an API path → the permission it needs (main.current checks it on every signed-in request; the longest prefix wins)
PATH_PERMS = (
    ("/api/dash", "dashboard:view"),
    ("/api/quants", "quants:view"), ("/api/bt", "quants:view"), ("/api/opt", "quants:view"), ("/api/folders", "quants:view"),
    ("/api/tpl", "quants:view"), ("/api/agent", "quants:view"), ("/api/second", "quants:view"),
    ("/api/export", "quants:view"), ("/api/import", "quants:view"),
    ("/api/queue", "queue:view"),
    ("/api/portfolios", "pm:view"),
    ("/api/pf", "premium:view"),
    ("/api/live", "live:view"),
    ("/api/brokers", "brokers:view"),
    ("/api/inbox", "inbox:view"),
    ("/api/datalogin", "datalogin:view"),
)

SCHEMA = f"""
-- (an empty database: seed() reads this column before live/hub.py adds it — a new Lens could not start, 2027-01-01)
ALTER TABLE lens_users ADD COLUMN IF NOT EXISTS live_on boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS lens_modules (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', sort INT NOT NULL DEFAULT 0,
    enabled BOOLEAN NOT NULL DEFAULT true);
CREATE TABLE IF NOT EXISTS lens_permissions (
    key TEXT PRIMARY KEY, module TEXT NOT NULL REFERENCES lens_modules(key), action TEXT NOT NULL, name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '', grp TEXT, restricted BOOLEAN NOT NULL DEFAULT false, enabled BOOLEAN NOT NULL DEFAULT true,
    requires TEXT, retired BOOLEAN NOT NULL DEFAULT false, sort INT NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS lens_roles (
    id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', is_default BOOLEAN NOT NULL DEFAULT false,
    is_system BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS lens_roles_name ON lens_roles (lower(name));
CREATE UNIQUE INDEX IF NOT EXISTS lens_roles_one_default ON lens_roles (is_default) WHERE is_default;
CREATE TABLE IF NOT EXISTS lens_role_permissions (
    role_id BIGINT NOT NULL REFERENCES lens_roles(id) ON DELETE CASCADE,
    permission TEXT NOT NULL REFERENCES lens_permissions(key) ON DELETE CASCADE, PRIMARY KEY (role_id, permission));
CREATE TABLE IF NOT EXISTS lens_user_roles (
    user_id BIGINT NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE, role_id BIGINT NOT NULL REFERENCES lens_roles(id) ON DELETE CASCADE,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(), assigned_by TEXT, PRIMARY KEY (user_id, role_id));
CREATE TABLE IF NOT EXISTS lens_user_permissions (
    user_id BIGINT NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
    permission TEXT NOT NULL REFERENCES lens_permissions(key) ON DELETE CASCADE,
    reason TEXT NOT NULL, expires_on DATE, granted_by TEXT, granted_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (user_id, permission));
CREATE INDEX IF NOT EXISTS lens_user_permissions_perm ON lens_user_permissions (permission);
CREATE INDEX IF NOT EXISTS lens_role_permissions_perm ON lens_role_permissions (permission);
CREATE OR REPLACE VIEW lens_effective_permissions AS
SELECT h.user_id, h.key FROM (
    SELECT ur.user_id, rp.permission AS key FROM lens_user_roles ur JOIN lens_role_permissions rp ON rp.role_id = ur.role_id
    UNION
    SELECT g.user_id, g.permission FROM lens_user_permissions g WHERE {ACTIVE_GRANT}
) h JOIN lens_permissions p ON p.key = h.key AND p.enabled AND NOT p.retired
WHERE p.requires IS NULL OR EXISTS (
    SELECT 1 FROM lens_permissions q WHERE q.key = p.requires AND q.enabled AND NOT q.retired AND (
        EXISTS (SELECT 1 FROM lens_user_roles ur2 JOIN lens_role_permissions rp2 ON rp2.role_id = ur2.role_id
                WHERE ur2.user_id = h.user_id AND rp2.permission = q.key)
        OR EXISTS (SELECT 1 FROM lens_user_permissions g WHERE g.user_id = h.user_id AND g.permission = q.key AND {ACTIVE_GRANT})));
"""
TABLES = ("lens_modules", "lens_permissions", "lens_roles", "lens_role_permissions", "lens_user_roles", "lens_user_permissions")


def sync_catalogue(c):
    """lens_modules / lens_permissions follow the code (the admin's labels / descriptions / group / owner-level / on-off kept)"""
    for i, (key, name, desc) in enumerate(MODULES):
        c.execute("INSERT INTO lens_modules (key, name, description, sort) VALUES (%s, %s, %s, %s) ON CONFLICT (key) DO UPDATE SET sort = EXCLUDED.sort",
                  (key, name, desc, i))
    for i, (key, label, desc, requires, restricted) in enumerate(PERMISSIONS):
        module, action = key.split(":")
        c.execute("INSERT INTO lens_permissions (key, module, action, name, description, restricted, sort, requires, retired) "
                  "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, false) ON CONFLICT (key) DO UPDATE SET module = EXCLUDED.module, action = EXCLUDED.action, "
                  "requires = EXCLUDED.requires, sort = EXCLUDED.sort, retired = false", (key, module, action, label, desc, restricted, i, requires))
    c.execute("UPDATE lens_permissions SET retired = true WHERE NOT (key = ANY(%s))", (list(KEYS),))


def seed(c):
    """once: the three starting roles; then every person without a role gets one (their lens/.env role, else the default role)"""
    c.execute("CREATE TABLE IF NOT EXISTS lens_meta (key text PRIMARY KEY, val text NOT NULL)")
    if not c.execute("SELECT 1 FROM lens_meta WHERE key = 'access_v1'").fetchone():
        for name, desc, keys, default, system in SEED_ROLES:
            rid = c.execute("INSERT INTO lens_roles (name, description, is_default, is_system, updated_by) VALUES (%s, %s, %s, %s, 'Lens') "
                            "ON CONFLICT ((lower(name))) DO UPDATE SET description = lens_roles.description RETURNING id",
                            (name, desc, default, system)).fetchone()["id"]
            for k in keys:
                c.execute("INSERT INTO lens_role_permissions (role_id, permission) VALUES (%s, %s) ON CONFLICT DO NOTHING", (rid, k))
        c.execute("INSERT INTO lens_meta (key, val) VALUES ('access_v1', 'true') ON CONFLICT DO NOTHING")
    if not c.execute("SELECT 1 FROM lens_meta WHERE key = 'premium_v1'").fetchone():     # once (2026-12-25): the Premium Finder page for every
        c.execute("INSERT INTO lens_role_permissions (role_id, permission) SELECT role_id, 'premium:view' FROM lens_role_permissions "
                  "WHERE permission = 'quants:view' ON CONFLICT DO NOTHING")             # role that can open Quants
        c.execute("INSERT INTO lens_meta (key, val) VALUES ('premium_v1', 'true') ON CONFLICT DO NOTHING")
    if not c.execute("SELECT 1 FROM lens_meta WHERE key = 'queue_v1'").fetchone():       # once (2027-01-01): the Queue for every role with Quants
        c.execute("INSERT INTO lens_role_permissions (role_id, permission) SELECT role_id, 'queue:view' FROM lens_role_permissions "
                  "WHERE permission = 'quants:view' ON CONFLICT DO NOTHING")
        c.execute("INSERT INTO lens_meta (key, val) VALUES ('queue_v1', 'true') ON CONFLICT DO NOTHING")
    if not c.execute("SELECT 1 FROM lens_meta WHERE key = 'delta_v1'").fetchone():       # once (2027-01-01): Delta Exchange for every role with Commodity
        c.execute("INSERT INTO lens_role_permissions (role_id, permission) SELECT role_id, 'delta:view' FROM lens_role_permissions "
                  "WHERE permission = 'commodity:view' ON CONFLICT DO NOTHING")
        c.execute("INSERT INTO lens_meta (key, val) VALUES ('delta_v1', 'true') ON CONFLICT DO NOTHING")
    starting_roles(c)


def starting_roles(c):
    """a person with no role here gets their lens/.env role (a role of that name), else the default role — once (owner: "starting role only")"""
    n = c.execute(
        "INSERT INTO lens_user_roles (user_id, role_id, assigned_by) "
        "SELECT u.id, coalesce((SELECT r.id FROM lens_roles r WHERE lower(r.name) = lower(u.role)), (SELECT r.id FROM lens_roles r WHERE r.is_default)), "
        "'lens/.env (starting role)' FROM lens_users u "
        "WHERE NOT EXISTS (SELECT 1 FROM lens_user_roles x WHERE x.user_id = u.id) "
        "AND coalesce((SELECT r.id FROM lens_roles r WHERE lower(r.name) = lower(u.role)), (SELECT r.id FROM lens_roles r WHERE r.is_default)) IS NOT NULL "
        "ON CONFLICT DO NOTHING").rowcount
    refresh_flags(c)
    return n


def refresh_flags(c):
    """lens_users.live_on follows the Live permission (it was the lens/.env role's before 2026-12-24)"""
    c.execute("UPDATE lens_users u SET live_on = x.on_ FROM (SELECT u2.id, EXISTS (SELECT 1 FROM lens_effective_permissions e "
              "WHERE e.user_id = u2.id AND e.key = 'live:view') AS on_ FROM lens_users u2) x WHERE x.id = u.id AND u.live_on IS DISTINCT FROM x.on_")


def effective(c, uid):
    return {r["key"] for r in c.execute("SELECT key FROM lens_effective_permissions WHERE user_id = %s", (uid,))}


def holders(c, key):
    """the active people holding a permission (the Inbox's system notices go to them)"""
    return [r["user_id"] for r in c.execute("SELECT e.user_id FROM lens_effective_permissions e JOIN lens_users u ON u.id = e.user_id "
                                            "AND u.status = 'approved' WHERE e.key = %s ORDER BY e.user_id", (key,))]


def need_for(path):
    """the permission an API path needs (None = any signed-in person)"""
    best = None
    for pre, key in PATH_PERMS:
        if (path == pre or path.startswith(pre + "/") or path.startswith(pre + "?")) and (best is None or len(pre) > len(best[0])):
            best = (pre, key)
    return best[1] if best else None


def apps_of(c, perms):
    """the pages a person can open, in side-nav order, with the admin's names"""
    return [{"key": r["key"], "name": r["name"]} for r in c.execute("SELECT key, name FROM lens_modules ORDER BY sort")
            if f"{r['key']}:view" in perms]


def explain(c, uid):
    cat = c.execute("SELECT p.key, p.module, p.action, p.name, p.restricted, p.enabled, p.retired, p.requires, m.name AS app "
                    "FROM lens_permissions p JOIN lens_modules m ON m.key = p.module ORDER BY m.sort, p.sort, p.key").fetchall()
    via = {}
    for r in c.execute("SELECT rp.permission, r.name FROM lens_user_roles ur JOIN lens_roles r ON r.id = ur.role_id "
                       "JOIN lens_role_permissions rp ON rp.role_id = r.id WHERE ur.user_id = %s ORDER BY r.name", (uid,)):
        via.setdefault(r["permission"], []).append({"kind": "role", "name": r["name"]})
    for r in c.execute(f"SELECT g.permission, g.reason, g.expires_on FROM lens_user_permissions g WHERE g.user_id = %s AND {ACTIVE_GRANT}", (uid,)):
        via.setdefault(r["permission"], []).append({"kind": "direct", "reason": r["reason"], "until": r["expires_on"].isoformat() if r["expires_on"] else None})
    eff = effective(c, uid)
    names = {p["key"]: p["name"] for p in cat}
    out = []
    for p in cat:
        held = p["key"] in eff
        why = None
        if not held:
            why = ("retired" if p["retired"] else "off" if not p["enabled"] else
                   "needs" if p["key"] in via and p["requires"] and p["requires"] not in eff else "not_given")
        out.append({**{k: p[k] for k in ("key", "module", "app", "action", "name", "restricted")}, "held": held, "sources": via.get(p["key"], []),
                    "why": why, **({"needs": names.get(p["requires"], p["requires"])} if why == "needs" else {})})
    return out


# ─── the admin API (the same shapes as Hyperplane's access_admin.py) ───────────────────────────────────────────────────────────────────────
class RoleIn(BaseModel):
    name: str
    description: str = ""
    permissions: list[str] = []
    modules: list[str] = []
    is_default: bool = False
    confirm_owner_level: bool = False


class RolePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    permissions: list[str] | None = None
    modules: list[str] | None = None
    is_default: bool | None = None
    confirm_owner_level: bool = False


class ModulePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None


class PermPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    grp: str | None = None
    restricted: bool | None = None
    enabled: bool | None = None


class Change(BaseModel):
    role: int
    perm: str
    on: bool


class ChangesIn(BaseModel):
    changes: list[Change]
    dry_run: bool = False
    confirm_owner_level: bool = False


class PermRolesIn(BaseModel):
    add: list[int] = []
    remove: list[int] = []
    dry_run: bool = False
    confirm_owner_level: bool = False


class GrantIn(BaseModel):
    permission: str
    reason: str
    expires_on: date | None = None
    confirm_owner_level: bool = False


class UserFilter(BaseModel):
    q: str = ""
    role: int | None = None
    perm: str | None = None
    direct: bool | None = None
    owner: bool | None = None
    status: str | None = None


class BulkUsersIn(BaseModel):
    customer_ids: list[int] = []
    filter: UserFilter | None = None
    add_roles: list[int] = []
    remove_roles: list[int] = []
    grant: GrantIn | None = None
    revoke: str | None = None
    dry_run: bool = False
    confirm_owner_level: bool = False


class UserRolesIn(BaseModel):
    role_ids: list[int]


def _iso(v):
    return v.isoformat() if isinstance(v, (datetime, date)) else v


def _today(c):
    return c.execute(f"SELECT {IST_SQL} AS d").fetchone()["d"]


def _log(c, who, action, target=None, **detail):
    c.execute("INSERT INTO lens_admin_log (action, target_id, detail) VALUES (%s, %s, %s)", (action, target, json.dumps({"by": who, **detail}, default=str)))


def _catmap(c):
    return {r["key"]: r for r in c.execute("SELECT p.*, m.name AS app FROM lens_permissions p JOIN lens_modules m ON m.key = p.module")}


def _access(c):
    restricted = {r["key"] for r in c.execute("SELECT key FROM lens_permissions WHERE restricted")}
    roles = c.execute(
        "SELECT r.id, r.name, r.description, r.is_default, r.is_system, r.created_at, r.updated_at, r.updated_by, "
        "ARRAY(SELECT rp.permission FROM lens_role_permissions rp JOIN lens_permissions p ON p.key = rp.permission "
        "      JOIN lens_modules m ON m.key = p.module WHERE rp.role_id = r.id ORDER BY m.sort, p.sort) AS permissions, "
        "(SELECT count(*) FROM lens_user_roles ur WHERE ur.role_id = r.id) AS users "
        "FROM lens_roles r ORDER BY r.is_system DESC, r.is_default DESC, lower(r.name)").fetchall()
    return {
        "modules": c.execute("SELECT m.key, m.name, m.description, m.sort, COALESCE(p.enabled, m.enabled) AS enabled FROM lens_modules m "
                             "LEFT JOIN lens_permissions p ON p.key = m.key || ':view' ORDER BY m.sort, m.key").fetchall(),
        "roles": [{**r, "created_at": _iso(r["created_at"]), "updated_at": _iso(r["updated_at"]),
                   "modules": [k.split(":")[0] for k in r["permissions"] if k.endswith(":view")],
                   "owner": any(k in restricted for k in r["permissions"])} for r in roles],
        "permissions": c.execute(
            "SELECT p.key, p.module, p.action, p.name, p.description, p.grp, p.restricted, p.enabled, p.requires, p.retired, m.name AS app, "
            "(SELECT count(*) FROM lens_role_permissions rp WHERE rp.permission = p.key) AS roles, "
            "(SELECT count(*) FROM lens_effective_permissions e WHERE e.key = p.key) AS holders, "
            f"(SELECT count(*) FROM lens_user_permissions g WHERE g.permission = p.key AND {ACTIVE_GRANT}) AS direct "
            "FROM lens_permissions p JOIN lens_modules m ON m.key = p.module ORDER BY m.sort, p.sort, p.key").fetchall()}


def _eff_map(c, ids):
    out = {i: set() for i in ids}
    if ids:
        for r in c.execute("SELECT user_id, key FROM lens_effective_permissions WHERE user_id = ANY(%s)", (list(ids),)):
            out[r["user_id"]].add(r["key"])
    return out


def _diff(c, before, after):
    cat = _catmap(c)
    gains, losses, changed = {}, {}, 0
    for uid in before:
        b, a = before[uid], after.get(uid, set())
        changed += a != b
        for k in a - b:
            gains[k] = gains.get(k, 0) + 1
        for k in b - a:
            losses[k] = losses.get(k, 0) + 1
    fmt = lambda d: [{"key": k, "name": cat[k]["name"], "app": cat[k]["app"], "restricted": cat[k]["restricted"], "n": n}
                     for k, n in sorted(d.items(), key=lambda x: -x[1])]
    return {"customers": changed, "gains": fmt(gains), "losses": fmt(losses)}


def _with_needs(cat, keys):
    keys = set(keys)
    return keys | {cat[k]["requires"] for k in keys if k in cat and cat[k]["requires"]}


def _without_orphans(cat, keys):
    return {k for k in keys if not (k in cat and cat[k]["requires"] and cat[k]["requires"] not in keys)}


def _check_role_set(cat, role, keys, had):
    unknown = [k for k in keys if k not in cat]
    if unknown:
        raise HTTPException(422, f"Unknown permission: {unknown[0]}")
    new_retired = [k for k in keys - had if cat[k]["retired"]]
    if new_retired:
        raise HTTPException(422, f"“{cat[new_retired[0]]['name']}” is retired and cannot be given any more")
    if role["is_default"]:
        if not any(k.endswith(":view") for k in keys):
            raise HTTPException(422, "The default role needs at least one page")
        bad = [k for k in keys if cat[k]["restricted"]]
        if bad:
            raise HTTPException(422, f"“{cat[bad[0]]['name']}” ({cat[bad[0]]['app']}) is owner-level and can never be on the default role — "
                                     "every new person would get it")


def _apply_roles(c, who, new_sets, dry_run=False, confirm=False):
    cat = _catmap(c)
    roles = {r["id"]: r for r in c.execute("SELECT id, name, is_default FROM lens_roles WHERE id = ANY(%s)", (list(new_sets),))}
    if any(rid not in roles for rid in new_sets):
        raise HTTPException(404, "Role not found")
    cur = {rid: set() for rid in new_sets}
    for r in c.execute("SELECT role_id, permission FROM lens_role_permissions WHERE role_id = ANY(%s)", (list(new_sets),)):
        cur[r["role_id"]].add(r["permission"])
    per_role, owner_added = [], False
    for rid, keys in new_sets.items():
        keys = set(keys)
        _check_role_set(cat, roles[rid], keys, cur[rid])
        added, removed = sorted(keys - cur[rid]), sorted(cur[rid] - keys)
        owner_added |= any(cat[k]["restricted"] for k in added)
        if added or removed:
            per_role.append({"id": rid, "name": roles[rid]["name"], "added": added, "removed": removed})
    if owner_added and not confirm and not dry_run:
        raise HTTPException(409, OWNER_CONFIRM, headers={"X-Confirm": "owner-level"})
    hold = [r["user_id"] for r in c.execute("SELECT DISTINCT user_id FROM lens_user_roles WHERE role_id = ANY(%s)",
                                            ([p["id"] for p in per_role],))] if per_role else []
    before = _eff_map(c, hold)
    with c.transaction() as tx:
        for p in per_role:
            if p["removed"]:
                c.execute("DELETE FROM lens_role_permissions WHERE role_id = %s AND permission = ANY(%s)", (p["id"], p["removed"]))
            for k in p["added"]:
                c.execute("INSERT INTO lens_role_permissions (role_id, permission) VALUES (%s, %s) ON CONFLICT DO NOTHING", (p["id"], k))
            c.execute("UPDATE lens_roles SET updated_at = now(), updated_by = %s WHERE id = %s", (who, p["id"]))
        after = _eff_map(c, hold)
        summary = {"roles": per_role, "owner_level": owner_added, "dry_run": dry_run, **_diff(c, before, after)}
        if dry_run:
            raise psycopg.Rollback(tx)
        for p in per_role:
            _log(c, who, "role_updated", role=p["name"], added=p["added"], removed=p["removed"], people_changed=summary["customers"])
        refresh_flags(c)
    return summary


def _user_where(f: UserFilter):
    w, a = [], []
    if f.q and f.q.strip():
        like = f"%{f.q.strip()}%"
        w.append("(c.name ILIKE %s OR c.email ILIKE %s)"); a += [like, like]
    if f.role:
        w.append("EXISTS (SELECT 1 FROM lens_user_roles ur WHERE ur.user_id = c.id AND ur.role_id = %s)"); a.append(f.role)
    if f.perm:
        w.append("EXISTS (SELECT 1 FROM lens_effective_permissions e WHERE e.user_id = c.id AND e.key = %s)"); a.append(f.perm)
    if f.direct is not None:
        w.append(("" if f.direct else "NOT ") + f"EXISTS (SELECT 1 FROM lens_user_permissions g WHERE g.user_id = c.id AND {ACTIVE_GRANT})")
    if f.owner is not None:
        w.append(("" if f.owner else "NOT ") + "EXISTS (SELECT 1 FROM lens_effective_permissions e JOIN lens_permissions p "
                 "ON p.key = e.key AND p.restricted WHERE e.user_id = c.id)")
    if f.status:
        w.append("c.status = %s"); a.append(f.status)
    return (" WHERE " + " AND ".join(w)) if w else "", a


def _grant(c, who, ids, g: GrantIn, dry=False):
    cat = _catmap(c)
    p = cat.get(g.permission)
    if not p:
        raise HTTPException(422, "Unknown permission")
    if p["retired"]:
        raise HTTPException(422, f"“{p['name']}” is retired and cannot be given any more")
    reason = " ".join((g.reason or "").split())
    if not 3 <= len(reason) <= 200:
        raise HTTPException(422, "Write a reason (3–200 characters), e.g. “covering for a week” or “checking results”")
    if g.expires_on and g.expires_on < _today(c):
        raise HTTPException(422, "The last day cannot be in the past")
    if p["restricted"] and not (g.confirm_owner_level or dry):
        raise HTTPException(409, OWNER_CONFIRM, headers={"X-Confirm": "owner-level"})
    keys = [g.permission]
    eff = _eff_map(c, ids)
    for uid in ids:
        give = [g.permission] + ([p["requires"]] if p["requires"] and p["requires"] not in eff[uid] else [])
        for k in give:
            c.execute("INSERT INTO lens_user_permissions (user_id, permission, reason, expires_on, granted_by) VALUES (%s, %s, %s, %s, %s) "
                      "ON CONFLICT (user_id, permission) DO UPDATE SET reason = EXCLUDED.reason, expires_on = EXCLUDED.expires_on, "
                      "granted_by = EXCLUDED.granted_by, granted_at = now()", (uid, k, reason, g.expires_on, who))
        if len(give) > 1:
            keys = give
        if not dry:
            _log(c, who, "grant_added", uid, permissions=[cat[k]["name"] + f" ({cat[k]['app']})" for k in give], reason=reason,
                 until=g.expires_on.isoformat() if g.expires_on else None)
    return keys


def _revoke(c, who, ids, key, dry=False):
    cat = _catmap(c)
    rows = c.execute("DELETE FROM lens_user_permissions WHERE user_id = ANY(%s) AND permission = %s RETURNING user_id, permission",
                     (list(ids), key)).fetchall()
    if rows:
        rows += c.execute("DELETE FROM lens_user_permissions WHERE user_id = ANY(%s) AND permission IN (SELECT key FROM lens_permissions WHERE requires = %s) "
                          "RETURNING user_id, permission", ([r["user_id"] for r in rows], key)).fetchall()
    if not dry:
        done = {}
        for r in rows:
            done.setdefault(r["user_id"], []).append(r["permission"])
        for uid, ks in done.items():
            _log(c, who, "grant_removed", uid, permissions=[cat[k]["name"] + f" ({cat[k]['app']})" for k in ks if k in cat])
    return len(rows)


def _set_roles(c, who, uid, role_ids, valid):
    before = [r["role_id"] for r in c.execute("SELECT role_id FROM lens_user_roles WHERE user_id = %s ORDER BY role_id", (uid,))]
    after = sorted(set(role_ids))
    if before == after:
        return False
    c.execute("DELETE FROM lens_user_roles WHERE user_id = %s AND NOT (role_id = ANY(%s))", (uid, after))
    for rid in after:
        c.execute("INSERT INTO lens_user_roles (user_id, role_id, assigned_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (uid, rid, who))
    _log(c, who, "roles_changed", uid, before=[valid[x] for x in before if x in valid], after=[valid[x] for x in after])
    return True


def _bulk_users(c, who, ids, add_roles=(), remove_roles=(), grant=None, revoke=None, dry_run=False, confirm=False):
    valid = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM lens_roles")}
    if any(r not in valid for r in list(add_roles) + list(remove_roles)):
        raise HTTPException(404, "Role not found")
    cat = _catmap(c)
    owner_roles = {r["role_id"] for r in c.execute("SELECT DISTINCT rp.role_id FROM lens_role_permissions rp JOIN lens_permissions p "
                                                   "ON p.key = rp.permission AND p.restricted")}
    if (any(r in owner_roles for r in add_roles) or (grant and cat.get(grant.permission, {}).get("restricted"))) and not (confirm or dry_run):
        raise HTTPException(409, OWNER_CONFIRM, headers={"X-Confirm": "owner-level"})
    if grant:
        grant = grant.model_copy(update={"confirm_owner_level": True})
    names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM lens_users WHERE id = ANY(%s)", (list(ids),))}
    ids = [i for i in dict.fromkeys(ids) if i in names]
    have = {i: set() for i in ids}
    for r in c.execute("SELECT user_id, role_id FROM lens_user_roles WHERE user_id = ANY(%s)", (ids,)):
        have[r["user_id"]].add(r["role_id"])
    before = _eff_map(c, ids)
    skipped = role_changes = 0
    with c.transaction() as tx:
        if add_roles or remove_roles:
            for uid in ids:
                new = (have[uid] | set(add_roles)) - set(remove_roles)
                if not new:
                    skipped += 1
                    continue
                if new == have[uid]:
                    continue
                role_changes += 1
                _set_roles(c, who, uid, new, valid)
        if grant:
            _grant(c, who, ids, grant, dry=dry_run)
        if revoke:
            _revoke(c, who, ids, revoke, dry=dry_run)
        after = _eff_map(c, ids)
        summary = {"matched": len(ids), "skipped": skipped, "role_changes": role_changes, "dry_run": dry_run, **_diff(c, before, after)}
        if dry_run:
            raise psycopg.Rollback(tx)
        refresh_flags(c)
    return summary


def _person(row):
    """a lens_users row as the screens read a person (Hyperplane's customer fields)"""
    return {"id": row["id"], "name": row["name"], "email": row["email"], "status": {"approved": "active", "off": "removed"}.get(row["status"], row["status"]),
            "created_at": _iso(row["created_at"]), "last_login": _iso(row.get("last_login_at")), "starting_role": row.get("role")}


def build(hp_admin):
    """the routes, mounted by main.py under /internal/admin/acc (hp_admin = the shared-key check; its value = the Hyperplane admin's name)"""
    r = APIRouter(prefix="/internal/admin/acc")
    P = "lens_users"

    def _role_or_404(c, rid):
        row = c.execute("SELECT * FROM lens_roles WHERE id = %s", (rid,)).fetchone()
        if not row:
            raise HTTPException(404, "Role not found")
        return row

    def _clean_name(c, name, rid=None):
        name = " ".join((name or "").split())
        if not 2 <= len(name) <= ROLE_NAME_MAX:
            raise HTTPException(422, f"Role name must be 2–{ROLE_NAME_MAX} characters")
        if c.execute("SELECT 1 FROM lens_roles WHERE lower(name) = lower(%s) AND id IS DISTINCT FROM %s", (name, rid)).fetchone():
            raise HTTPException(409, f"A role called “{name}” already exists")
        return name

    def _keys_from(perms, mods):
        return set(perms or []) | {f"{m}:view" for m in (mods or [])}

    @r.get("/access")
    def overview(who=Depends(hp_admin)):
        with pool.connection() as c:
            return _access(c)

    @r.post("/roles")
    def create_role(body: RoleIn, who=Depends(hp_admin)):
        with pool.connection() as c:
            name = _clean_name(c, body.name)
            cat = _catmap(c)
            keys = _with_needs(cat, _keys_from(body.permissions, body.modules))
            _check_role_set(cat, {"is_default": body.is_default}, keys, set())
            if any(cat[k]["restricted"] for k in keys) and not body.confirm_owner_level:
                raise HTTPException(409, OWNER_CONFIRM, headers={"X-Confirm": "owner-level"})
            if body.is_default:
                c.execute("UPDATE lens_roles SET is_default = false WHERE is_default")
            rid = c.execute("INSERT INTO lens_roles (name, description, is_default, updated_by) VALUES (%s, %s, %s, %s) RETURNING id",
                            (name, body.description.strip()[:ROLE_DESC_MAX], body.is_default, who)).fetchone()["id"]
            for k in keys:
                c.execute("INSERT INTO lens_role_permissions (role_id, permission) VALUES (%s, %s)", (rid, k))
            _log(c, who, "role_created", role=name, permissions=sorted(keys), default=body.is_default)
            return {**_access(c), "id": rid}

    @r.patch("/roles/{rid}")
    def update_role(rid: int, body: RolePatch, who=Depends(hp_admin)):
        with pool.connection() as c:
            role = _role_or_404(c, rid)
            name = _clean_name(c, body.name, rid) if body.name is not None else role["name"]
            if body.is_default is False and role["is_default"]:
                raise HTTPException(422, "There must always be a default role — make another role the default instead")
            make_default = bool(body.is_default) and not role["is_default"]
            cat = _catmap(c)
            cur = {x["permission"] for x in c.execute("SELECT permission FROM lens_role_permissions WHERE role_id = %s", (rid,))}
            if body.permissions is not None:
                keys = _with_needs(cat, _keys_from(body.permissions, body.modules))
            elif body.modules is not None:
                views = _keys_from([], body.modules)
                keys = views | {k for k in cur if not k.endswith(":view") and cat.get(k, {}).get("requires") in views}
            else:
                keys = cur
            if make_default:
                _check_role_set(cat, {"is_default": True}, keys, cur)
                c.execute("UPDATE lens_roles SET is_default = false WHERE is_default")
            c.execute("UPDATE lens_roles SET name = %s, description = %s, is_default = %s, updated_at = now(), updated_by = %s WHERE id = %s",
                      (name, (body.description if body.description is not None else role["description"]).strip()[:ROLE_DESC_MAX],
                       role["is_default"] or make_default, who, rid))
            summary = _apply_roles(c, who, {rid: keys}, confirm=body.confirm_owner_level) if keys != cur else None
            if name != role["name"] or make_default:
                _log(c, who, "role_updated", role=name, **({"renamed_from": role["name"]} if name != role["name"] else {}),
                     **({"default": True} if make_default else {}))
            return {**_access(c), "summary": summary}

    @r.post("/roles/{rid}/duplicate")
    def duplicate_role(rid: int, who=Depends(hp_admin)):
        with pool.connection() as c:
            role = _role_or_404(c, rid)
            name, n = f"{role['name'][:ROLE_NAME_MAX - 7]} (copy)", 2
            while c.execute("SELECT 1 FROM lens_roles WHERE lower(name) = lower(%s)", (name,)).fetchone():
                name = f"{role['name'][:ROLE_NAME_MAX - 10]} (copy {n})"; n += 1
            new = c.execute("INSERT INTO lens_roles (name, description, updated_by) VALUES (%s, %s, %s) RETURNING id",
                            (name, role["description"], who)).fetchone()["id"]
            c.execute("INSERT INTO lens_role_permissions (role_id, permission) SELECT %s, permission FROM lens_role_permissions WHERE role_id = %s", (new, rid))
            _log(c, who, "role_created", role=name, copied_from=role["name"])
            return {**_access(c), "id": new}

    @r.delete("/roles/{rid}")
    def delete_role(rid: int, who=Depends(hp_admin)):
        with pool.connection() as c:
            role = _role_or_404(c, rid)
            if role["is_system"]:
                raise HTTPException(422, f"“{role['name']}” is the built-in role and cannot be deleted (you can edit it)")
            if role["is_default"]:
                raise HTTPException(422, "This is the default role — make another role the default first")
            moved = c.execute("INSERT INTO lens_user_roles (user_id, role_id, assigned_by) "
                              "SELECT ur.user_id, d.id, %s FROM lens_user_roles ur CROSS JOIN (SELECT id FROM lens_roles WHERE is_default) d "
                              "WHERE ur.role_id = %s AND NOT EXISTS (SELECT 1 FROM lens_user_roles o WHERE o.user_id = ur.user_id AND o.role_id <> %s) "
                              "ON CONFLICT DO NOTHING", (f"{who} (role deleted)", rid, rid)).rowcount
            c.execute("DELETE FROM lens_roles WHERE id = %s", (rid,))
            _log(c, who, "role_deleted", role=role["name"], moved_to_default=moved)
            refresh_flags(c)
            return {**_access(c), "moved": moved}

    @r.post("/access/role-permissions")
    def change_role_permissions(body: ChangesIn, who=Depends(hp_admin)):
        if not body.changes:
            raise HTTPException(422, "Nothing to change")
        with pool.connection() as c:
            cat = _catmap(c)
            sets = {}
            for ch in body.changes:
                if ch.perm not in cat:
                    raise HTTPException(422, f"Unknown permission: {ch.perm}")
                if ch.role not in sets:
                    sets[ch.role] = {x["permission"] for x in c.execute("SELECT permission FROM lens_role_permissions WHERE role_id = %s", (ch.role,))}
                sets[ch.role] = _with_needs(cat, sets[ch.role] | {ch.perm}) if ch.on else _without_orphans(cat, sets[ch.role] - {ch.perm})
            summary = _apply_roles(c, who, sets, body.dry_run, body.confirm_owner_level)
            return summary if body.dry_run else {**_access(c), "summary": summary}

    @r.patch("/access/permissions/{key}")
    def update_permission(key: str, body: PermPatch, who=Depends(hp_admin)):
        with pool.connection() as c:
            p = c.execute("SELECT * FROM lens_permissions WHERE key = %s", (key,)).fetchone()
            if not p:
                raise HTTPException(404, "Permission not found")
            name = " ".join((body.name if body.name is not None else p["name"]).split())
            if not 2 <= len(name) <= 60:
                raise HTTPException(422, "Permission label must be 2–60 characters")
            grp = (" ".join(body.grp.split())[:40] or None) if body.grp is not None else p["grp"]
            restricted = p["restricted"] if body.restricted is None else body.restricted
            if restricted and not p["restricted"] and c.execute(
                    "SELECT 1 FROM lens_role_permissions rp JOIN lens_roles r ON r.id = rp.role_id AND r.is_default WHERE rp.permission = %s", (key,)).fetchone():
                raise HTTPException(422, "The default role holds this permission — take it off the default role before making it owner-level")
            enabled = p["enabled"] if body.enabled is None else body.enabled
            c.execute("UPDATE lens_permissions SET name = %s, description = %s, grp = %s, restricted = %s, enabled = %s WHERE key = %s",
                      (name, (body.description if body.description is not None else p["description"]).strip()[:200], grp, restricted, enabled, key))
            if key.endswith(":view") and enabled != p["enabled"]:
                c.execute("UPDATE lens_modules SET enabled = %s WHERE key = %s", (enabled, p["module"]))
            _log(c, who, "perm_updated", permission=key, label=name, group=grp, owner_level=restricted, enabled=enabled)
            refresh_flags(c)
            return _access(c)

    @r.patch("/modules/{key}")
    def update_module(key: str, body: ModulePatch, who=Depends(hp_admin)):
        with pool.connection() as c:
            m = c.execute("SELECT * FROM lens_modules WHERE key = %s", (key,)).fetchone()
            if not m:
                raise HTTPException(404, "Page not found")
            name = " ".join((body.name if body.name is not None else m["name"]).split())
            if not 2 <= len(name) <= 60:
                raise HTTPException(422, "Page name must be 2–60 characters")
            enabled = m["enabled"] if body.enabled is None else body.enabled
            c.execute("UPDATE lens_modules SET name = %s, description = %s, enabled = %s WHERE key = %s",
                      (name, (body.description if body.description is not None else m["description"]).strip()[:200], enabled, key))
            c.execute("UPDATE lens_permissions SET enabled = %s WHERE key = %s", (enabled, f"{key}:view"))
            _log(c, who, "app_updated", app=key, name=name, enabled=enabled)
            refresh_flags(c)
            return _access(c)

    @r.get("/access/permissions/{key}/holders")
    def permission_holders(key: str, q: str = "", source: str = "all", page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=PAGE_MAX),
                           who=Depends(hp_admin)):
        if source not in ("all", "role", "direct"):
            raise HTTPException(422, "source is all, role or direct")
        with pool.connection() as c:
            if not c.execute("SELECT 1 FROM lens_permissions WHERE key = %s", (key,)).fetchone():
                raise HTTPException(404, "Permission not found")
            w, a = ["e.key = %s"], [key]
            if q.strip():
                w.append("(c.name ILIKE %s OR c.email ILIKE %s)"); a += [f"%{q.strip()}%"] * 2
            via_role = ("EXISTS (SELECT 1 FROM lens_user_roles ur JOIN lens_role_permissions rp ON rp.role_id = ur.role_id "
                        "WHERE ur.user_id = c.id AND rp.permission = e.key)")
            direct = f"EXISTS (SELECT 1 FROM lens_user_permissions g WHERE g.user_id = c.id AND g.permission = e.key AND {ACTIVE_GRANT})"
            if source == "role":
                w.append(via_role)
            elif source == "direct":
                w.append(direct)
            where = " WHERE " + " AND ".join(w)
            frm = f"FROM {P} c JOIN lens_effective_permissions e ON e.user_id = c.id"
            total = c.execute(f"SELECT count(*) AS n {frm}{where}", a).fetchone()["n"]
            rows = c.execute(
                "SELECT c.id, c.name, c.email, c.status, "
                "ARRAY(SELECT r.name FROM lens_user_roles ur JOIN lens_roles r ON r.id = ur.role_id JOIN lens_role_permissions rp "
                "      ON rp.role_id = r.id AND rp.permission = e.key WHERE ur.user_id = c.id ORDER BY r.name) AS via_roles, "
                "(SELECT json_build_object('until', g.expires_on, 'reason', g.reason) FROM lens_user_permissions g "
                f" WHERE g.user_id = c.id AND g.permission = e.key AND {ACTIVE_GRANT}) AS direct "
                f"{frm}{where} ORDER BY lower(c.name) LIMIT %s OFFSET %s", (*a, size, (page - 1) * size)).fetchall()
            roles = c.execute("SELECT r.id, r.name, (SELECT count(*) FROM lens_user_roles ur WHERE ur.role_id = r.id) AS users "
                              "FROM lens_role_permissions rp JOIN lens_roles r ON r.id = rp.role_id WHERE rp.permission = %s ORDER BY lower(r.name)", (key,)).fetchall()
        return {"total": total, "page": page, "size": size, "rows": rows, "roles": roles}

    @r.put("/access/permissions/{key}/roles")
    def permission_roles(key: str, body: PermRolesIn, who=Depends(hp_admin)):
        if not (body.add or body.remove):
            raise HTTPException(422, "Pick roles to add or remove")
        with pool.connection() as c:
            cat = _catmap(c)
            if key not in cat:
                raise HTTPException(404, "Permission not found")
            sets = {}
            for rid in dict.fromkeys(body.add + body.remove):
                cur = {x["permission"] for x in c.execute("SELECT permission FROM lens_role_permissions WHERE role_id = %s", (rid,))}
                sets[rid] = _with_needs(cat, cur | {key}) if rid in body.add else _without_orphans(cat, cur - {key})
            summary = _apply_roles(c, who, sets, body.dry_run, body.confirm_owner_level)
            return summary if body.dry_run else {**_access(c), "summary": summary}

    SORTS = {"name": "lower(c.name)", "email": "lower(c.email)", "last_login": "c.last_login_at DESC NULLS LAST", "created": "c.created_at DESC"}

    @r.get("/access/users")
    def access_users(q: str = "", role: int | None = None, perm: str | None = None, direct: bool | None = None, owner: bool | None = None,
                     status: str | None = None, sort: str = "name", page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=PAGE_MAX),
                     who=Depends(hp_admin)):
        where, args = _user_where(UserFilter(q=q, role=role, perm=perm, direct=direct, owner=owner, status=status))
        with pool.connection() as c:
            total = c.execute(f"SELECT count(*) AS n FROM {P} c{where}", args).fetchone()["n"]
            rows = c.execute(
                "SELECT c.id, c.name, c.email, c.status, c.last_login_at AS last_login, c.created_at, c.role AS starting_role, "
                "ARRAY(SELECT ur.role_id FROM lens_user_roles ur WHERE ur.user_id = c.id ORDER BY ur.role_id) AS roles, "
                "COALESCE((SELECT json_agg(json_build_object('key', g.permission, 'until', g.expires_on, 'reason', g.reason) ORDER BY g.permission) "
                f"FROM lens_user_permissions g WHERE g.user_id = c.id AND {ACTIVE_GRANT}), '[]'::json) AS grants, "
                "ARRAY(SELECT e.key FROM lens_effective_permissions e WHERE e.user_id = c.id) AS perms "
                f"FROM {P} c{where} ORDER BY {SORTS.get(sort, SORTS['name'])}, c.id LIMIT %s OFFSET %s", (*args, size, (page - 1) * size)).fetchall()
        return {"total": total, "page": page, "size": size,
                "rows": [{**x, "last_login": _iso(x["last_login"]), "created_at": _iso(x["created_at"])} for x in rows]}

    @r.get("/access/users/{uid}")
    def access_user(uid: int, who=Depends(hp_admin)):
        with pool.connection() as c:
            row = c.execute(f"SELECT id, name, email, status, created_at, last_login_at, role FROM {P} WHERE id = %s", (uid,)).fetchone()
            if not row:
                raise HTTPException(404, "Person not found")
            roles = c.execute("SELECT r.id, r.name, ur.assigned_at, ur.assigned_by FROM lens_user_roles ur JOIN lens_roles r ON r.id = ur.role_id "
                              "WHERE ur.user_id = %s ORDER BY r.name", (uid,)).fetchall()
            grants = c.execute("SELECT g.permission AS key, p.name, m.name AS app, g.reason, g.expires_on, g.granted_by, g.granted_at, "
                               f"{ACTIVE_GRANT} AS active FROM lens_user_permissions g JOIN lens_permissions p ON p.key = g.permission "
                               "JOIN lens_modules m ON m.key = p.module WHERE g.user_id = %s ORDER BY m.sort, p.sort", (uid,)).fetchall()
            access = explain(c, uid)
        return {"customer": _person(row), "roles": [{**x, "assigned_at": _iso(x["assigned_at"])} for x in roles],
                "grants": [{**g, "expires_on": g["expires_on"].isoformat() if g["expires_on"] else None, "granted_at": _iso(g["granted_at"])} for g in grants],
                "access": access}

    @r.put("/access/users/{uid}/roles")
    def access_user_roles(uid: int, body: UserRolesIn, who=Depends(hp_admin)):
        with pool.connection() as c:
            if not c.execute(f"SELECT 1 FROM {P} WHERE id = %s", (uid,)).fetchone():
                raise HTTPException(404, "Person not found")
            if not body.role_ids:
                raise HTTPException(422, "A person needs at least one role (take them out of lens/.env to stop all access)")
            valid = {x["id"]: x["name"] for x in c.execute("SELECT id, name FROM lens_roles")}
            if any(x not in valid for x in body.role_ids):
                raise HTTPException(404, "Role not found")
            _set_roles(c, who, uid, body.role_ids, valid)
            refresh_flags(c)
            return {"roles": sorted(set(body.role_ids))}

    @r.post("/access/users/{uid}/grants")
    def add_grant(uid: int, body: GrantIn, who=Depends(hp_admin)):
        with pool.connection() as c:
            if not c.execute(f"SELECT 1 FROM {P} WHERE id = %s", (uid,)).fetchone():
                raise HTTPException(404, "Person not found")
            keys = _grant(c, who, [uid], body)
            refresh_flags(c)
        return {"granted": keys}

    @r.delete("/access/users/{uid}/grants/{key}")
    def remove_grant(uid: int, key: str, who=Depends(hp_admin)):
        with pool.connection() as c:
            n = _revoke(c, who, [uid], key)
            refresh_flags(c)
        if not n:
            raise HTTPException(404, "No such direct grant")
        return {"removed": n}

    @r.post("/access/users/bulk")
    def bulk_users(body: BulkUsersIn, who=Depends(hp_admin)):
        if not (body.add_roles or body.remove_roles or body.grant or body.revoke):
            raise HTTPException(422, "Pick something to change")
        with pool.connection() as c:
            if body.filter is not None:
                where, args = _user_where(body.filter)
                ids = [x["id"] for x in c.execute(f"SELECT c.id FROM {P} c{where} LIMIT %s", (*args, BULK_MAX + 1))]
            else:
                ids = list(dict.fromkeys(body.customer_ids))
            if not ids:
                raise HTTPException(422, "No people picked")
            if len(ids) > BULK_MAX:
                raise HTTPException(422, f"Too many people at once (up to {BULK_MAX:,})")
            return _bulk_users(c, who, ids, body.add_roles, body.remove_roles, body.grant, body.revoke, body.dry_run, body.confirm_owner_level)

    return r
