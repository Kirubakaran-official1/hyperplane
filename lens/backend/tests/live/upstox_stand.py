"""A stand-in Upstox on this machine (2027-01-01): sign-in, quotes, history, the contract lists and the live feed — with its limits, its refusals and its bad
moods, all set from the test by the attributes below. Never the real Upstox."""
import gzip
import json
import struct
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from websockets.sync.server import serve


def vi(n):
    n &= (1 << 64) - 1
    out = b""
    while n > 127:
        out += bytes([n & 127 | 128])
        n >>= 7
    return out + bytes([n])


def pb(no, v):
    if isinstance(v, float):
        return vi(no << 3 | 1) + struct.pack("<d", v)
    if isinstance(v, int):
        return vi(no << 3) + vi(v)
    v = v.encode() if isinstance(v, str) else v
    return vi(no << 3 | 2) + vi(len(v)) + v


def feed(rows, typ=1):
    """[(key, mode, ltp, ltt ms, volume, oi)] → a FeedResponse"""
    out = pb(1, typ) if typ else b""
    for key, mode, ltp, ltt, vol, oi in rows:
        l = pb(1, pb(1, float(ltp)) + pb(2, int(ltt)) + pb(3, 1) + pb(4, 1.0))
        if mode == "option_greeks":
            body = pb(3, l + pb(4, int(vol)) + pb(5, float(oi)))
        elif "INDEX|" in key:
            body = pb(2, pb(2, l))
        else:
            body = pb(2, pb(1, l + pb(6, int(vol)) + pb(7, float(oi))))
        out += pb(2, pb(1, key) + pb(2, body))
    return out + pb(3, int(time.time() * 1000))


class Stand:
    def __init__(self):
        self.tokens = {}                     # token → {"feed": True}; an unknown one → 401
        self.codes = {}                      # a sign-in code → the token it gives
        self.auth = None                     # (status, message): every feed authorize answers this
        self.http = None                     # (status, message): every call answers this
        self.calls, self.forms = [], []
        self.lists = {"NSE": [], "BSE": [], "MCX": []}
        self.candles = lambda key, unit, frm, to: []      # the history
        self.intraday = lambda key: []
        self.plus = False
        self.early = 0                       # so many next connections are closed right after the subscription
        self.max_full = None                 # a smaller limit than the written one
        self.quiet = False
        self.px = {}                         # key → (ltp, volume, oi)
        self.old = set()                     # keys whose last trade was on an earlier day
        self.conns, self.problems, self.once = [], [], set()
        self.n = 0
        h = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        threading.Thread(target=h.serve_forever, daemon=True).start()
        self.ws = serve(self.socket, "127.0.0.1", 0, max_size=2 ** 24)
        threading.Thread(target=self.ws.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{h.server_address[1]}"
        self.wsport = self.ws.socket.getsockname()[1]

    def handler(st):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def say(self, code, j, raw=None):
                b = raw if raw is not None else json.dumps(j).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def no(self, code, msg, ec="UDAPI100050"):
                self.say(code, {"status": "error", "errors": [{"errorCode": ec, "message": msg}]})

            def do_POST(self):
                form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
                st.forms.append(form)
                t = st.codes.pop(form.get("code"), None)
                if not t:
                    return self.no(401, "Invalid Auth code", "UDAPI100057")
                self.say(200, {"access_token": t, "user_id": "AB1234", "user_name": "Test Person"})

            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                p = urllib.parse.unquote(u.path)
                if p.startswith("/files/"):
                    name = p[7:10]
                    return self.say(200, None, gzip.compress(json.dumps(st.lists[name]).encode())) if st.lists.get(name) is not None else self.no(404, "no list")
                tok = (self.headers.get("Authorization") or "")[7:]
                st.calls.append((p, tok))
                if st.http:
                    return self.no(*st.http)
                who = st.tokens.get(tok)
                if who is None:
                    return self.no(401, "Invalid token used to access API")
                if p == "/v3/market-quote/ltp":
                    return self.say(200, {"status": "success", "data": {"NSE_INDEX:Nifty 50": {"last_price": 26001.5}}})
                if p == "/v3/feed/market-data-feed/authorize":
                    if st.auth:
                        return self.no(*st.auth)
                    if not who.get("feed", True):
                        return self.no(403, "You are not allowed to use the feed", "UDAPI100051")
                    st.n += 1
                    st.once.add(str(st.n))
                    return self.say(200, {"status": "success", "data": {"authorized_redirect_uri": f"ws://127.0.0.1:{st.wsport}/feed?code={st.n}&t={urllib.parse.quote(tok)}"}})
                if p.startswith("/v3/historical-candle/intraday/"):
                    return self.say(200, {"data": {"candles": st.intraday(p.split("/")[4])[::-1]}})
                if p.startswith("/v3/historical-candle/"):
                    _, _, _, key, unit, _, to, frm = p.split("/")
                    r = st.candles(key, unit, frm, to)
                    return self.no(400, "Invalid Instrument key", "UDAPI100011") if r is None else self.say(200, {"data": {"candles": r[::-1]}})
                if p == "/v2/expired-instruments/expiries":
                    return self.say(200, {"data": []}) if st.plus else self.no(403, "Plus plan needed", "UDAPI1149")
                self.no(404, "unknown path " + p)
        return H

    def socket(st, ws):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(ws.request.path).query)
        if q["code"][0] not in st.once:                                  # the address works once
            return ws.close(1008, "used")
        st.once.discard(q["code"][0])
        me = {"sub": {}, "tok": q["t"][0], "t0": time.time(), "open": True, "max": (0, 0), "asked": []}
        st.conns.append(me)
        if sum(c["open"] for c in st.conns) > 2:
            st.problems.append("more than 2 connections")
        ws.send(pb(1, 2) + pb(3, int(time.time() * 1000)))               # market_info
        try:
            last = 0
            while True:
                try:
                    m = ws.recv(timeout=0.02)
                except TimeoutError:
                    m = None
                if m is not None:
                    if isinstance(m, str):
                        st.problems.append("a text frame: Upstox ignores it")
                        continue
                    j = json.loads(m)
                    d = j["data"]
                    me["asked"].append((j["method"], d["mode"], len(d["instrumentKeys"])))
                    for k in d["instrumentKeys"]:
                        if j["method"] == "sub":
                            me["sub"][k] = d["mode"]
                        elif me["sub"].pop(k, None) is None:
                            st.problems.append(f"unsubscribed what was not followed: {k}")
                    f, g = (sum(v == m_ for v in me["sub"].values()) for m_ in ("full", "option_greeks"))
                    me["max"] = (max(me["max"][0], f), max(me["max"][1], g))
                    if f > (2000 if not g else 1500) or g > 2000 + (1000 if not f else 0):
                        st.problems.append(f"over the limit: {f} full, {g} greeks")
                        return ws.close(1008, "limit")
                    if st.early and j["method"] == "sub" and not me.get("late"):
                        if st.early != "big" or f > (st.max_full or 0):
                            me["late"] = True
                            if st.early != "big":
                                st.early -= 1
                            return ws.close(1008, "refused")
                    if j["method"] == "sub":
                        st.send(ws, d["instrumentKeys"], me, 0)
                if me.get("drop"):
                    return ws.socket.close() if me["drop"] == "hard" else ws.close(1011, "restart")
                if not st.quiet and time.time() - last > 0.1:
                    last = time.time()
                    if me.get("junk"):
                        for x in (b"", b"\x0a\xff\xff", b"hello", "text", feed([("NSE_FO|unknown", "full", 5, time.time() * 1000, 1, 1)])):
                            ws.send(x)
                    st.send(ws, list(me["sub"]), me, 1)
        except Exception as e:                                           # noqa: BLE001 — the other side went
            me["end"] = type(e).__name__
        finally:
            me["open"] = False

    def send(st, ws, keys, me, typ):
        now = time.time() * 1000
        rows = []
        for k in keys:
            if k in st.px:
                p, v, o = st.px[k]
                rows.append((k, me["sub"].get(k), p, now - 86400000 * 2 if k in st.old else now, v, o))
        for a in range(0, len(rows), 1000):
            ws.send(feed(rows[a:a + 1000], typ))

    def live(st):
        return [c for c in st.conns if c["open"]]
