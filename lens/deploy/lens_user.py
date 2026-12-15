#!/usr/bin/env python3
"""Lens people in lens/.env (owner 2026-12-15: "no sign-up, only login — I add the people in the .env"). Run on the server (or the laptop):

    bash lens/deploy/user.sh add  <email> "<Full name>" [admin|trader|member]   a new person: asks the password twice, makes the
                                                                               authenticator key and shows it — add it in Google /
                                                                               Microsoft Authenticator ("Enter a setup key")
    bash lens/deploy/user.sh password <email>        a new password (that person is signed out everywhere)
    bash lens/deploy/user.sh key      <email>        a new authenticator key (a lost phone) — the old one stops working
    bash lens/deploy/user.sh role     <email> <role> admin: everything + data-login / system notices · trader: Live · member: research only
    bash lens/deploy/user.sh remove   <email>        takes the person out: signed out at once, their data kept
    bash lens/deploy/user.sh list                    who is in the file (no passwords, no keys)

Lens reads the file again by itself within a few seconds (no restart). The password is never written anywhere, only its scrypt hash
(the same as lens/backend/app/security.py); the line keeps ":" for "$" so docker compose leaves it alone. Standard library only."""
import base64
import getpass
import hashlib
import os
import re
import sys
import urllib.parse

ENV = os.environ.get("LENS_ENV_FILE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
ROLES = ("admin", "trader", "member")
LINE = re.compile(r"^\s*LENS_USER_([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$")
EMAIL_RE = re.compile(r"^[^@\s|]{1,64}@[^@\s|]{1,190}\.[A-Za-z]{2,}$")


def die(msg):
    print(f"✗ {msg}", file=sys.stderr)
    sys.exit(1)


def scrypt_hash(pw):
    salt = os.urandom(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt:16384:8:1:{base64.b64encode(salt).decode()}:{base64.b64encode(dk).decode()}"


def ask_password(email):
    for _ in range(3):
        a = getpass.getpass(f"New password for {email} (12+ characters, letters and numbers): ")
        if len(a) < 12 or not re.search(r"[A-Za-z]", a) or not re.search(r"\d", a) or email.split("@")[0].lower() in a.lower():
            print("  Use 12+ characters with letters and numbers, not the email.", file=sys.stderr)
            continue
        if getpass.getpass("The same password again: ") != a:
            print("  The two did not match.", file=sys.stderr)
            continue
        return a
    die("No password set.")


def new_key():
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def show_key(email, key):
    uri = f"otpauth://totp/{urllib.parse.quote('Lens:' + email)}?secret={key}&issuer=Lens&digits=6&period=30"
    grouped = " ".join(key[i:i + 4] for i in range(0, len(key), 4))
    print("\n  Authenticator key — add it now in Google Authenticator / Microsoft Authenticator:")
    print("    + → Enter a setup key → account: Lens · key below → Time based")
    print(f"\n      {grouped}\n")
    print(f"  (or a QR code from this text with any QR maker you trust offline: {uri})")
    print("  It is shown only now. A lost phone: bash lens/deploy/user.sh key <email>\n")


def read():
    try:
        with open(ENV, encoding="utf-8", newline="") as f:
            text = f.read()
    except FileNotFoundError:
        die(f"{ENV} not found — run lens/deploy/setup.sh first")
    crlf = text.count("\r\n")
    nl = "\r\n" if crlf * 2 > text.count("\n") else "\n"          # the file's usual line ending (both are read)
    lines = re.split(r"\r?\n", text) if text else []
    if lines and lines[-1] == "":
        lines.pop()
    return lines, nl


def write(lines, nl):
    """written IN PLACE (the same file), so the running Lens sees it; a copy of the old one first"""
    with open(ENV, encoding="utf-8", newline="") as f:
        old = f.read()
    with open(ENV + ".bak", "w", encoding="utf-8", newline="") as f:
        f.write(old)
    try:
        os.chmod(ENV + ".bak", 0o600)
    except OSError:
        pass
    text = nl.join(lines)
    if not text.endswith(nl):
        text += nl
    with open(ENV, "r+", encoding="utf-8", newline="") as f:
        f.seek(0)
        f.write(text)
        f.truncate()


def people(lines):
    out = {}
    for i, ln in enumerate(lines):
        m = LINE.match(ln)
        if m:
            parts = m.group(2).strip("'\"").split("|")
            if parts and parts[0]:
                out[parts[0].strip().lower()] = (i, m.group(1), parts)
    return out


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    cmd, args = argv[0], argv[1:]
    lines, nl = read()
    ps = people(lines)
    if cmd == "list":
        if not ps:
            print("Nobody yet — bash lens/deploy/user.sh add <email> \"<Full name>\" admin")
        for e, (_, _, parts) in ps.items():
            print(f"  {e:<40} {parts[1] if len(parts) > 1 else '':<28} {parts[2] if len(parts) > 2 else '':<8} "
                  f"{'authenticator ✓' if len(parts) > 4 and parts[4] else 'NO authenticator'}")
        return
    if not args:
        die("Which email?")
    email = args[0].strip().lower()
    if not EMAIL_RE.match(email):
        die("That is not a valid email.")
    if cmd == "add":
        if email in ps:
            die(f"{email} is already in the file — use password / key / role / remove")
        name = (args[1] if len(args) > 1 else "").strip()
        role = (args[2] if len(args) > 2 else "member").strip().lower()
        if not name or len(name) > 60 or "|" in name:
            die('Give the full name in quotes: user.sh add <email> "<Full name>" [role]')
        if role not in ROLES:
            die(f"The role is one of: {', '.join(ROLES)}")
        h, key = scrypt_hash(ask_password(email)), new_key()
        tag = re.sub(r"[^A-Za-z0-9]", "_", email.split("@")[0]).upper()[:24] or "USER"
        while any(t == tag for _, t, _ in ps.values()):
            tag += "_2"
        while lines and lines[-1] == "":
            lines.pop()
        lines.append(f"LENS_USER_{tag}={email}|{name}|{role}|{h}|{key}")
        write(lines, nl)
        print(f"✓ {email} added as {role}.")
        show_key(email, key)
        return
    if email not in ps:
        die(f"{email} is not in the file (bash lens/deploy/user.sh list)")
    i, tag, parts = ps[email]
    parts = (parts + ["", "", "", "", ""])[:5]
    if cmd == "password":
        parts[3] = scrypt_hash(ask_password(email))
        msg = f"✓ New password for {email} — signed out everywhere."
    elif cmd == "key":
        parts[4] = new_key()
        msg = f"✓ New authenticator key for {email} — the old one no longer works."
    elif cmd == "role":
        role = (args[1] if len(args) > 1 else "").strip().lower()
        if role not in ROLES:
            die(f"The role is one of: {', '.join(ROLES)}")
        parts[2] = role
        msg = f"✓ {email} is now {role}."
    elif cmd == "remove":
        del lines[i]
        write(lines, nl)
        print(f"✓ {email} removed — signed out at once; their quants and history stay in Lens.")
        return
    else:
        die(f"Unknown command {cmd} (add / password / key / role / remove / list)")
    lines[i] = f"LENS_USER_{tag}={'|'.join(parts)}"
    write(lines, nl)
    print(msg)
    if cmd == "key":
        show_key(email, parts[4])


if __name__ == "__main__":
    main(sys.argv[1:])
