"""Broker accounts (owner 2026-12-09: "a frontend to enter those details in Lens as the broker integration … not in the chat … proper
placeholders based on the broker I choose"). Data sources (Fyers, Dhan) are the admin's, in Hyperplane ⚙ Admin → Lens admin — not here. Each person's own accounts (multi-tenant): secrets sealed with AES-256-GCM (HKDF from LENS_SECRET,
its own salt; the field name is the associated data, so a sealed value can't be moved to another field), never returned to the screen — the
page only learns whether a field is set. The fields per broker come from FORMS (the page draws them; the server checks them).
"""
import base64
import json
import os
import re

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAX_ACCOUNTS = 10

# key, label, secret, required, placeholder, help
FORMS = {
    "flattrade": {
        "name": "Flattrade", "role": "orders", "about": "Places Lens's orders (Noren OMS).",
        "fields": [
            ("client_id", "Client ID", False, True, "e.g. FT012345", "The ID you sign in to Flattrade with."),
            ("api_key", "API key", True, True, "Paste the API key", "wall.flattrade.in → Pi menu → New API Key → API Key. Set its Redirect URL to the address shown below."),
            ("api_secret", "API secret", True, True, "Paste the API secret", "Shown with the API key when you create it (Secret Key)."),
            ("password", "Password (automatic sign-in)", True, False, "Your broker password", "Optional: with the TOTP key, Lens signs this account in by itself at 08:30 each weekday (and on Auto login). Kept sealed, never shown again."),
            ("totp_secret", "TOTP key (automatic sign-in)", True, False, "The text key under the QR code", "Optional: the key shown under the QR code when you switch on TOTP at the broker — Lens makes the 6-digit code from it."),
            ("algo_id", "Algo ID", False, False, "e.g. given by Flattrade", "Optional. Only for an algo registered with the exchange (above SEBI's 10 orders a second); Lens stays at 8 a second, so leave it empty unless Flattrade gives you one."),
        ]},
    "shoonya": {
        "name": "Shoonya (Finvasia)", "role": "orders", "about": "Places Lens's orders (Noren OMS).",
        "fields": [
            ("client_id", "User ID", False, True, "e.g. FA12345", "The user ID you sign in to Shoonya with."),
            ("vendor_code", "Vendor code (client ID)", False, True, "e.g. FA12345_U", "Shoonya → Profile → API Key: the Vendor code (your user ID with _U). It is the client_id of Shoonya's sign-in page."),
            ("api_key", "Secret code", True, True, "Paste the API secret code", "Shoonya → Profile → API Key: the Secret Code. Set the Redirect URL there to the address shown below; Connect opens Shoonya's sign-in each morning (SEBI's daily 2-factor rule)."),
            ("password", "Password (automatic sign-in)", True, False, "Your broker password", "Optional: with the TOTP key, Lens signs this account in by itself at 08:30 each weekday (and on Auto login). Kept sealed, never shown again."),
            ("totp_secret", "TOTP key (automatic sign-in)", True, False, "The text key under the QR code", "Optional: the key shown under the QR code when you switch on TOTP at the broker — Lens makes the 6-digit code from it."),
            ("algo_id", "Algo ID", False, False, "e.g. given by Shoonya", "Optional. Only for an algo registered with the exchange (above SEBI's 10 orders a second); Lens stays at 8 a second, so leave it empty unless Shoonya gives you one."),
        ]},
    "delta": {
        "name": "Delta Exchange (India)", "role": "orders", "about": "Crypto, US stocks and metals around the clock. Signed in once with its API key — no daily sign-in.",
        "fields": [
            ("client_id", "A name for this account", False, True, "e.g. My-Delta", "Any short name without spaces, to tell your accounts apart."),
            ("api_key", "API key", True, True, "Paste the API key", "Delta Exchange → Account → API Management → Create new key, with Trading switched on and the address of this Lens in its allowed list."),
            ("api_secret", "API secret", True, True, "Paste the API secret", "Shown once, when the key is created."),
        ]},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_accounts (
  id bigserial PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES lens_users(id) ON DELETE CASCADE,
  broker text NOT NULL,
  label text NOT NULL DEFAULT '',
  client_id text NOT NULL,
  public jsonb NOT NULL DEFAULT '{}'::jsonb,
  sealed jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'saved',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, broker, client_id));
CREATE INDEX IF NOT EXISTS live_accounts_user ON live_accounts (user_id);
-- every order Lens sends or the broker reports for an account (2026-12-11): placed / order (a status) / cancel / modify / entry / exit / alert / test
CREATE TABLE IF NOT EXISTS live_orders (
  id bigserial PRIMARY KEY,
  account_id bigint REFERENCES live_accounts(id) ON DELETE SET NULL,
  dep_id bigint,
  at timestamptz NOT NULL DEFAULT now(),
  day date NOT NULL DEFAULT (now() AT TIME ZONE 'Asia/Kolkata')::date,
  kind text NOT NULL,
  tag text,
  oid text,
  detail jsonb NOT NULL DEFAULT '{}'::jsonb);
CREATE INDEX IF NOT EXISTS live_orders_acc ON live_orders (account_id, id DESC);
-- 2026-12-14: removing an account deleted its whole order log (ON DELETE CASCADE) — the audit trail of a runaway exit was lost. The log is
-- kept now (the account id set to NULL; the removal itself is logged with the broker and client id first)
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'live_orders_account_id_fkey' AND confdeltype = 'c') THEN
    ALTER TABLE live_orders ALTER COLUMN account_id DROP NOT NULL;
    ALTER TABLE live_orders DROP CONSTRAINT live_orders_account_id_fkey;
    ALTER TABLE live_orders ADD CONSTRAINT live_orders_account_id_fkey FOREIGN KEY (account_id) REFERENCES live_accounts(id) ON DELETE SET NULL;
  END IF;
END $$;
CREATE INDEX IF NOT EXISTS live_orders_dep ON live_orders (dep_id, id DESC);
-- the Live test of an account (2026-12-13, Brokers → Live test): its parts, every step in words, the outcome (brokercheck.py)
CREATE TABLE IF NOT EXISTS live_checks (
  id bigserial PRIMARY KEY,
  account_id bigint NOT NULL REFERENCES live_accounts(id) ON DELETE CASCADE,
  parts text[] NOT NULL,
  trips int NOT NULL DEFAULT 1,
  status text NOT NULL DEFAULT 'running',
  stop boolean NOT NULL DEFAULT false,
  steps jsonb NOT NULL DEFAULT '[]'::jsonb,
  summary jsonb NOT NULL DEFAULT '{}'::jsonb,
  started_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz);
CREATE INDEX IF NOT EXISTS live_checks_acc ON live_checks (account_id, id DESC);
"""


def broker_of(row, base=None):
    """a saved account → its signed (or not yet signed) broker client; the session token, when one is kept, comes with it"""
    from .brokers.noren import Noren
    if row["broker"] == "delta":
        from .brokers.delta import Delta
        return Delta(row["client_id"], {k: unseal(k, v) for k, v in (row["sealed"] or {}).items() if k != "session"}, row["public"], base=base)
    sec = {k: unseal(k, v) for k, v in (row["sealed"] or {}).items() if k != "session"}
    tok = unseal("session", row["sealed"]["session"]) if (row["sealed"] or {}).get("session") else None
    pub = row["public"] or {}
    return Noren(row["broker"], row["client_id"], sec, pub, base=base or pub.get("base") or os.environ.get("LENS_NOREN_BASE") or "classic",
                 token=tok, actid=pub.get("actid"))


def row_is_key(n):
    """Delta Exchange: the saved key is the sign-in, there is no session to keep"""
    return getattr(n, "broker", "") == "delta"


def keep_session(c, aid, n, who=None, note=""):
    """the signed-in session (sealed) and who it is → the account row"""
    from datetime import datetime, timezone
    row = c.execute("SELECT sealed, public FROM live_accounts WHERE id = %s", (aid,)).fetchone()
    sealed, public = dict(row["sealed"]), dict(row["public"])
    if row_is_key(n):
        pass
    elif n.token:
        sealed["session"] = seal("session", n.token)
    else:
        sealed.pop("session", None)
    new = dict(actid=n.actid, session_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), note=note,
               **({"name": who.get("name")} if who and who.get("name") else {}))
    # 2026-12-14: only these keys are written (public || new) — a "Stop all orders" flag written meanwhile by the live service is never lost
    c.execute("UPDATE live_accounts SET sealed = %s::jsonb, public = public || %s::jsonb, status = %s, updated_at = now() WHERE id = %s",
              (to_json(sealed), to_json(new), "connected" if n.token else "error", aid))



def _key():
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"lens-live-accounts", info=b"lens-live-v1").derive(os.environ["LENS_SECRET"].encode())


def seal(field, text):
    n = os.urandom(12)
    return base64.b64encode(n + AESGCM(_key()).encrypt(n, text.encode(), field.encode())).decode()


def unseal(field, blob):
    raw = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], field.encode()).decode()


def forms():
    """for the page: each broker's fields (no values)"""
    return {k: {"name": f["name"], "role": f["role"], "about": f["about"],
                "fields": [{"key": a, "label": b, "secret": s, "required": r, "placeholder": p, "help": h} for a, b, s, r, p, h in f["fields"]]}
            for k, f in FORMS.items()}


def signed_today(row):
    """owner 2026-12-12 ("it shows connected, but I need a proper note when it is not signed in"): Shoonya and Flattrade sessions end every day
    — an account counts as signed in only with a session made today (IST)"""
    from datetime import datetime
    from .. import fyers as fy
    if row.get("broker") == "delta":                              # (its key works until it is deleted at Delta Exchange)
        return row.get("status") == "connected"
    if "session" not in (row.get("sealed") or {}) or row.get("status") != "connected":
        return False
    at = (row.get("public") or {}).get("session_at")
    try:
        return bool(at) and datetime.fromisoformat(str(at)).astimezone(fy.IST).date() == datetime.now(fy.IST).date()
    except ValueError:
        return False


def out(row):
    """an account for the page: never a secret — only whether each secret field is set"""
    spec = FORMS[row["broker"]]
    pub = {k: v for k, v in (row["public"] or {}).items() if k not in ("base",)}
    return {"id": row["id"], "broker": row["broker"], "name": spec["name"], "role": spec["role"], "label": row["label"], "client_id": row["client_id"],
            "public": pub, "set": {a: a in row["sealed"] for a, _b, s, *_ in spec["fields"] if s},
            "status": row["status"], "updated_at": row["updated_at"], "connected": signed_today(row),
            "expired": "session" in (row["sealed"] or {}) and row["status"] == "connected" and not signed_today(row)}


class Bad(ValueError):
    pass


_ID = re.compile(r"^[A-Za-z0-9_.@-]{2,40}$")


def check(broker, values, old=None):
    """→ (client_id, public, sealed) after the checks. old = the stored row on an edit (an empty secret keeps the saved one)"""
    spec = FORMS.get(broker)
    if not spec:
        raise Bad("Choose Flattrade, Shoonya or Delta Exchange")
    known = {f[0] for f in spec["fields"]}
    extra = set(values) - known
    if extra:
        raise Bad(f"Unknown field: {sorted(extra)[0]}")
    public, sealed = dict(old["public"]) if old else {}, dict(old["sealed"]) if old else {}
    cid = (old or {}).get("client_id")
    for key, label, secret, required, _p, _h in spec["fields"]:
        v = values.get(key)
        v = v.strip() if isinstance(v, str) else None
        if v and len(v) > 300:
            raise Bad(f"{label} is too long")
        if key == "client_id":
            if v:
                if not _ID.match(v):
                    raise Bad("The client / user ID has letters, digits and _ . - @ only")
                cid = v
            if not cid:
                raise Bad(f"{label} is needed")
            continue
        if secret:
            if v:
                sealed[key] = seal(key, v)
            elif required and key not in sealed:
                raise Bad(f"{label} is needed")
        else:
            if v:
                public[key] = v
            elif v == "" and key in public:                       # an emptied optional field is removed
                public.pop(key)
            if required and not public.get(key):
                raise Bad(f"{label} is needed")
    return cid, public, sealed


def secrets(row):
    """the engine's view (never the page's): every saved field in clear text"""
    return {"client_id": row["client_id"], **row["public"], **{k: unseal(k, v) for k, v in row["sealed"].items()}}


def to_json(d):
    return json.dumps(d)
