"""Shoonya (Finvasia) and Flattrade — both run Noren's OMS (2026-12-11). Plain HTTPS, form body "jData=<json>&jKey=<session token>".

What Shoonya's own documents say (read 11 Dec 2026; they contradict each other on the addresses, so both are supported):
  · classic: REST https://api.shoonya.com/NorenWClientTP/ (QuickAuth sign-in: user id, sha256(password), the TOTP, vendor code,
    appkey = sha256("<user id>|<API key>")); the newer pages: https://api.shoonya.com/NorenWClientAPI/ (OAuth: GenAcsTok). `base` picks one;
    "auto" tries the classic sign-in and keeps whichever answers.
  · algos may send only LMT and SL-LMT (no market orders); prd C / M (NRML) / I (MIS); trantype B / S; ret DAY; ordersource API;
    trgprc only for SL-LMT; remarks = our tag (there is no idempotency key: Lens tags every order and reconciles by it).
  · ~10 order actions a second per client (Lens keeps 8); "Rate_Limited" when over. Every answer is HTTP 200 — stat Ok / Not_Ok + emsg.
  · Orders only from the IP whitelisted at the broker (the server's), and an Algo ID on every algo order since 1 Apr 2026 (field "algo_id"
    — "being finalized" per Shoonya: sent only when the account has one saved).
Flattrade: https://piconnect.flattrade.in/PiConnectTP/ — the same calls; its sign-in is a browser redirect (a token pasted by hand)."""
import base64
import hashlib
import hmac
import json
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

from .base import Broker, Network, OrderState, RateLimited, Rejected, SessionExpired, norm_status

# 2026-12-11 evening, probed from the laptop: NorenWClientTP answers 502 Bad Gateway (gone); NorenWClientAPI answers QuickAuth the Noren way
# ({"stat":"Not_Ok","emsg":"Invalid Input : uid or pwd or factor2 …"}) — so "classic" (every saved account's default) now points there too
BASES = {"shoonya": {"classic": "https://api.shoonya.com/NorenWClientAPI/", "api": "https://api.shoonya.com/NorenWClientAPI/",
                     "old": "https://api.shoonya.com/NorenWClientTP/"},
         # Flattrade (probed 11 Dec 2026): PiConnectTP/PlaceOrder answers 404; PiConnectAPI answers the Noren way
         "flattrade": {"classic": "https://piconnect.flattrade.in/PiConnectAPI/", "old": "https://piconnect.flattrade.in/PiConnectTP/"}}
UA = "Lens/1.0"


def totp(secret, at=None, digits=6, step=30):
    """RFC 6238 (SHA-1, 30 s, 6 digits) from the base32 key under the QR code"""
    key = base64.b32decode(secret.replace(" ", "").upper() + "=" * (-len(secret.replace(" ", "")) % 8))
    n = int((at if at is not None else time.time()) // step)
    h = hmac.new(key, struct.pack(">Q", n), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


class Noren(Broker):
    max_ops = 10

    def __init__(self, broker, uid, secrets, public=None, base=None, token=None, actid=None, timeout=10):
        """secrets: api_key, password, totp_secret (sealed in live_accounts); public: vendor_code, algo_id. base: a URL (the stand-in in
        the tests) or "classic" / "api"; token: a session from an earlier sign-in (kept sealed in the account's session)"""
        self.broker, self.name, self.uid = broker, broker, uid
        self.sec, self.pub = secrets or {}, public or {}
        b = base or "classic"
        self.base = b if b.startswith("http") else BASES[broker].get(b) or BASES[broker]["classic"]
        self.token, self.actid, self.timeout = token, actid or uid, timeout
        self.calls = []                                           # (time, endpoint, ms, ok) — the last 200, for the page

    # ── the wire ──
    def _post(self, ep, values, key=True):
        # the JSON goes as plain text, NOT url-encoded — as Noren's own libraries send it (probed 11 Dec 2026: Shoonya answers an encoded
        # one "jData is not valid json object"); so no "&" may appear inside it (it would cut the form)
        data = json.dumps(values, separators=(",", ":"))
        if "&" in data:
            raise Rejected("a value holds '&' — not sent")
        body = "jData=" + data
        if key:
            if not self.token:
                raise SessionExpired("Not signed in")
            body += "&jKey=" + self.token
        hdr = {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA, "Accept": "application/json"}
        if key and self.broker == "shoonya":                      # Shoonya's API Structure page: "Authorization: Bearer <AccessToken>"; its
            hdr["Authorization"] = f"Bearer {self.token}"         # endpoint pages show jKey in the body — both are sent
        req = urllib.request.Request(self.base + ep, data=body.encode(), method="POST", headers=hdr)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 429:
                raise RateLimited("HTTP 429")
            if not raw:
                raise Network(f"HTTP {e.code}")
        except (urllib.error.URLError, OSError) as e:
            raise Network(f"no answer: {e.__class__.__name__}")
        finally:
            self.calls = (self.calls + [(time.time(), ep, int((time.perf_counter() - t0) * 1000))])[-200:]
        try:
            j = json.loads(raw or b"{}")
        except ValueError:
            raise Network(f"{ep}: not JSON ({raw[:80]!r})")
        if isinstance(j, dict) and j.get("stat") == "Not_Ok":
            msg = str(j.get("emsg") or "refused")
            low = msg.lower()
            if "session expired" in low or "invalid session" in low or "invalid user" in low and "session" in low:
                self.token = None
                raise SessionExpired(msg)
            if "rate_limited" in low or "too many" in low:
                raise RateLimited(msg)
            if ep in ("OrderBook", "PositionBook", "TradeBook") and "no data" in low:
                return []
            raise Rejected(msg)
        return j

    # ── sign-in ──
    def login(self):
        """the classic sign-in with the TOTP (no browser) → the session token"""
        if self.broker in ("flattrade", "shoonya"):
            # Shoonya too since April 2026 (OAuth, SEBI's daily 2-factor sign-in; QuickAuth answers "Invalid Vendor code" — 11 Dec 2026)
            raise SessionExpired(f"{self.broker.title()}'s sign-in is its own page — Brokers → {self.broker.title()} → Connect (once each morning)")
        for k in ("password", "api_key", "totp_secret"):
            if not self.sec.get(k):
                raise Rejected(f"Save the {k.replace('_', ' ')} in Brokers first (automatic sign-in needs it)")
        vals = {"source": "API", "apkversion": "1.0.0", "uid": self.uid, "pwd": sha(self.sec["password"]), "factor2": totp(self.sec["totp_secret"]),
                "vc": self.pub.get("vendor_code") or self.uid, "appkey": sha(f"{self.uid}|{self.sec['api_key']}"), "imei": "lens-live"}
        j = self._post("QuickAuth", vals, key=False)
        tok = j.get("susertoken")
        if not tok:
            raise Rejected(str(j.get("emsg") or "no session token in the answer"))
        self.token, self.actid = tok, j.get("actid") or self.uid
        return {"name": j.get("uname"), "actid": self.actid, "broker": j.get("brkname")}

    # ── the browser sign-in: Flattrade, and Shoonya since April 2026 (neither API has a password sign-in any more) ──
    def auth_url(self):
        """the broker's own sign-in page; it comes back to the Redirect URL registered there with ?code=…
        Shoonya (shoonya.com/api-documentation/manual-authentication-oauth): api.shoonya.com/OAuthlogin/authorize/oauth?client_id=<vendor code>"""
        if self.broker == "shoonya":
            return f"https://api.shoonya.com/OAuthlogin/authorize/oauth?client_id={urllib.parse.quote(self.pub.get('vendor_code') or self.uid)}"
        return f"https://auth.flattrade.in/?app_key={urllib.parse.quote(self.sec.get('api_key', ''))}"

    def exchange(self, code, url="https://authapi.flattrade.in/trade/apitoken"):
        """the one-time code → the day's token. Flattrade: api_secret = sha256(api key + code + API secret). Shoonya: POST GenAcsTok with
        jData={"code", "checksum": sha256(client_id + secret + code)} (text/plain, the JSON as plain text) → susertoken"""
        if self.broker == "shoonya":
            vc, sec = self.pub.get("vendor_code") or self.uid, self.sec.get("api_key", "")
            if not sec:
                raise Rejected("Save the Shoonya secret code (API key) first")
            data = json.dumps({"code": code, "checksum": sha(vc + sec + code)}, separators=(",", ":"))
            req = urllib.request.Request(self.base + "GenAcsTok", data=("jData=" + data).encode(), method="POST",
                                         headers={"Content-Type": "text/plain", "User-Agent": UA, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read()
            except urllib.error.HTTPError as e:
                raw = e.read()
            except (urllib.error.URLError, OSError) as e:
                raise Network(f"no answer from Shoonya: {e.__class__.__name__}")
            try:
                j = json.loads(raw or b"{}")
            except ValueError:
                raise Network(f"GenAcsTok: not JSON ({raw[:80]!r})")
            tok = j.get("susertoken")
            if not tok:
                raise Rejected(str(j.get("emsg") or "Shoonya gave no session"))
            self.token, self.actid = tok, j.get("actid") or j.get("uid") or self.uid
            return {"name": j.get("uname") or j.get("uid") or self.uid, "actid": self.actid}
        key, sec = self.sec.get("api_key", ""), self.sec.get("api_secret", "")
        body = json.dumps({"api_key": key, "request_code": code, "api_secret": sha(key + code + sec)}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                j = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            j = json.loads(e.read() or b"{}") if e.code < 500 else {}
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Network(f"no answer from Flattrade: {e.__class__.__name__}")
        tok = j.get("token")
        if not tok or str(j.get("stat") or j.get("status") or "Ok").lower() not in ("ok", "success"):
            raise Rejected(str(j.get("emsg") or j.get("message") or "Flattrade gave no token"))
        self.token = tok
        if j.get("client"):
            self.actid = j["client"]
        return {"name": j.get("client") or self.uid, "actid": self.actid}

    # ── orders ──
    def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
        v = {"ordersource": "API", "uid": self.uid, "actid": self.actid, "trantype": side, "prd": product, "exch": c.exch, "tsym": c.tsym,
             "qty": str(int(qty)), "dscqty": "0", "prctyp": kind, "prc": f"{price:.2f}", "ret": "DAY", "remarks": tag[:60]}
        if kind == "SL-LMT":
            v["trgprc"] = f"{trigger:.2f}"
        if self.pub.get("algo_id"):
            v["algo_id"] = self.pub["algo_id"]
        j = self._post("PlaceOrder", v)
        oid = j.get("norenordno")
        if not oid:
            raise Rejected(str(j.get("emsg") or "no order number in the answer"))
        return str(oid)

    def modify(self, oid, c, qty, kind, price, trigger=None):
        v = {"ordersource": "API", "uid": self.uid, "actid": self.actid, "norenordno": str(oid), "exch": c.exch, "tsym": c.tsym, "qty": str(int(qty)),
             "prctyp": kind, "prc": f"{price:.2f}", "ret": "DAY"}
        if kind == "SL-LMT":
            v["trgprc"] = f"{trigger:.2f}"
        self._post("ModifyOrder", v)

    def cancel(self, oid):
        self._post("CancelOrder", {"ordersource": "API", "uid": self.uid, "norenordno": str(oid)})

    def orders(self):
        rows = self._post("OrderBook", {"uid": self.uid})
        out = []
        for r in rows if isinstance(rows, list) else []:
            f = lambda k: float(r[k]) if r.get(k) not in (None, "") else None          # noqa: E731
            out.append(OrderState(oid=str(r.get("norenordno")), tag=r.get("remarks") or "", status=norm_status(r.get("status")),
                                  qty=int(float(r.get("qty") or 0)), filled=int(float(r.get("fillshares") or 0)), avg=f("avgprc"), price=f("prc"),
                                  trigger=f("trgprc"), kind=r.get("prctyp") or "", side=r.get("trantype") or "", tsym=r.get("tsym") or "",
                                  reason=r.get("rejreason") or "", raw=r))
        return out

    def positions(self):
        rows = self._post("PositionBook", {"uid": self.uid, "actid": self.actid})
        out = {}
        for r in rows if isinstance(rows, list) else []:
            out[r.get("tsym")] = out.get(r.get("tsym"), 0) + int(float(r.get("netqty") or 0))
        return out

    def position_rows(self):
        """the PositionBook as the broker gives it (exch, tsym, netqty, prd, lp = last price, ti = tick, urmtom, rpnl)"""
        rows = self._post("PositionBook", {"uid": self.uid, "actid": self.actid})
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def funds(self, seg=None):
        """the account's limits; seg "COM" = the commodity (MCX) segment (Flattrade keeps it apart; without seg = the NSE money)"""
        j = self._post("Limits", {"uid": self.uid, "actid": self.actid, **({"seg": seg} if seg else {})})
        return {k: j.get(k) for k in ("cash", "payin", "marginused", "brkcollamt") if k in j}

    def span(self, positions):
        """the broker's margin calculator (Noren SpanCalc, as in Shoonya's and Flattrade's own API libraries): the money blocked for these positions — nothing is
        sent to the exchange. positions = [{prd, exch, instname, symname, exd, optt, strprc, buyqty, sellqty, netqty}] → ₹ (SPAN + exposure)"""
        j = self._post("SpanCalc", {"actid": self.actid, "pos": positions})
        return float(j.get("span") or 0) + float(j.get("expo") or 0)

    def logout(self):
        """end the session at the broker (Noren's Logout) — the token is dropped either way"""
        try:
            self._post("Logout", {"uid": self.uid})
        finally:
            self.token = None
