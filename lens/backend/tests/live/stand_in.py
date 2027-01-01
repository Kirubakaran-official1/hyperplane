"""Lens Live regression — the stand-in broker (2026-12-13; owner: "the real regression on Shoonya and Flattrade … 1000 test cases").

One local HTTP server that answers the way Noren's OMS answers (both Shoonya and Flattrade run Noren): POST form "jData=<json>&jKey=<token>",
every answer HTTP 200 with stat Ok / Not_Ok + emsg. Shoonya under /NorenWClientAPI/ (its session also as "Authorization: Bearer"), Flattrade
under /PiConnectAPI/ with its token exchange at /trade/apitoken. Lens's own client (app/live/brokers/noren.py) talks to it unchanged.

Every test case has its own session and its own simulated exchange (`Exchange`), so 1,000 cases run side by side without touching each
other. A case can make the next calls fail on purpose (`CaseState.fails`): the broker's refusal in its words, rate limited, session expired,
no answer before the order reached the exchange ("network"), or the order placed and its answer lost ("lost"). Nothing here talks to a real
broker."""
import hashlib
import itertools
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.live.brokers.base import OrderState, Rejected
from app.live.brokers.sim import Sim


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


SHOONYA = {"vendor_code": "VC_TEST", "api_key": "KEY_TEST"}           # stand-in credentials only
FLATTRADE = {"api_key": "FT_KEY_TEST", "api_secret": "FT_SECRET_TEST"}
ALGO_ID = "ALGO_TEST_1"
SPAN_KEYS = {"prd", "exch", "instname", "symname", "exd", "optt", "strprc", "buyqty", "sellqty", "netqty"}
PATH = {"shoonya": "/NorenWClientAPI/", "flattrade": "/PiConnectAPI/"}
WORD = {"open": "OPEN", "complete": "COMPLETE", "cancelled": "CANCELED", "rejected": "REJECTED"}


class Exchange(Sim):
    """the simulated exchange of one case, plus what the checks need: every fill's position afterwards (`hist`), every order as it arrived
    (`placed`), a market that can stop matching (`halt`), a hook run on each new order before it can match (to move the market), and a
    position changed by hand at the broker (`manual`)"""

    def __init__(self):
        super().__init__()
        self.hist = []                 # (time, tsym, net position, how)
        self.halt = False
        self.hook = None               # fn(exchange, order) — inside the lock: change self.ltp / self.pos directly (never self.manual)
        self.placed = []               # dicts: the orders as the broker received them
        self.margin_d = 0              # 2026-12-14 margin mode: +1 / −1 = the case's direction; an order that would open a position the OTHER
        #                                way is taken, then REJECTED in the book for margin (what Flattrade did when the owner had closed by hand)
        self.margin_text = "RED:Margin Shortfall:INR 1300.00 Available:INR 881.70"
        self.margin_by = {}            # tsym → direction (several legs of both sides in one case: chaos.py)

    def _fill(self, o, n, px):
        super()._fill(o, n, px)
        if n > 0:
            self.hist.append((time.time(), o.tsym, self.pos.get(o.tsym, 0), o.tag or "untagged"))

    def _match(self, tsym):
        if not self.halt:
            super()._match(tsym)

    def place(self, c, side, qty, kind, price, trigger=None, product="M", tag=""):
        with self.lock:
            self.actions.append(("place", tag, time.time()))
            oid = str(next(self.ids))
            o = OrderState(oid=oid, tag=tag, status="open", qty=int(qty), price=price, trigger=trigger, kind=kind, side=side, tsym=c.tsym)
            o.raw = {"armed": kind != "SL-LMT"}
            self.book[oid] = o
            if self.hook:
                self.hook(self, o)
            md = self.margin_by.get(c.tsym, self.margin_d)
            if md and md * (self.pos.get(c.tsym, 0) + (int(qty) if side == "B" else -int(qty))) < 0:
                o.status, o.reason = "rejected", self.margin_text
                return oid
            self._match(c.tsym)
            return oid

    def unhalt(self, tsym):
        with self.lock:
            self.halt = False
            self._match(tsym)

    def manual(self, tsym, delta):
        """the owner traded at the broker by hand (outside Lens): the net position changes by delta"""
        with self.lock:
            self.pos[tsym] = self.pos.get(tsym, 0) + delta
            self.hist.append((time.time(), tsym, self.pos[tsym], "by hand"))


class CaseState:
    def __init__(self, cid, broker):
        self.cid, self.broker = cid, broker
        self.ex = Exchange()
        self.fails = []                # [(endpoint or "*", kind)] — used in order, each once
        self.always = {}               # endpoint → kind, every call (a kill switch: {"PlaceOrder": "reject:…"}) — after the one-shot fails
        self.after = []                # (time, endpoint) of every call made with a session the broker had ended (logout)
        self.tokens = set()
        self.wire = []                 # (time, endpoint, jData) of every signed-in call
        self.logins = 0
        self.cash, self.need = 500000.0, None                     # the account's money; need(positions) → the margin used (None = 0)
        self.lock = threading.Lock()

    def take_fail(self, ep):
        with self.lock:
            for i, (e, kind) in enumerate(self.fails):
                if e in (ep, "*"):
                    return self.fails.pop(i)[1]
            return self.always.get(ep) or self.always.get("*")


class StandIn:
    def __init__(self):
        self.cases, self.tokens, self.expired = {}, {}, {}
        self.lock = threading.Lock()
        self.n = itertools.count(1)
        me = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_POST(self):
                me.handle(self)

        class Srv(ThreadingHTTPServer):
            request_queue_size = 1024                            # many cases at once: a long listen queue (set before it listens)
            daemon_threads = True
        self.srv = Srv(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.root = f"http://127.0.0.1:{self.srv.server_port}"
        self.token_url = self.root + "/trade/apitoken"

    def base(self, broker):
        return self.root + PATH[broker]

    def new(self, cid, broker):
        st = CaseState(cid, broker)
        with self.lock:
            self.cases[cid] = st
        return st

    def drop(self, cid):
        with self.lock:
            st = self.cases.pop(cid, None)
            if st:
                for t in st.tokens:
                    self.tokens.pop(t, None)
                for t in [k for k, v in self.expired.items() if v is st]:
                    self.expired.pop(t, None)

    def expire(self, st):
        """the session ended at the broker (the owner signed out there): every later call with it is refused — and counted (st.after)"""
        with self.lock:
            for t in st.tokens:
                self.tokens.pop(t, None)
                self.expired[t] = st
            st.tokens.clear()

    def _token(self, st):
        tok = f"T{next(self.n)}x{st.cid}"
        with self.lock:
            self.tokens[tok] = st
            st.tokens.add(tok)
            st.logins += 1
        return tok

    # ── the wire ──
    @staticmethod
    def _send(h, obj):
        raw = json.dumps(obj).encode()
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(raw)))
        h.end_headers()
        h.wfile.write(raw)

    def handle(self, h):
        body = h.rfile.read(int(h.headers.get("Content-Length") or 0)).decode()
        path = h.path
        if path.endswith("/trade/apitoken"):                     # Flattrade: the one-time code → the day's token (JSON body)
            j = json.loads(body or "{}")
            code = j.get("request_code", "")
            st = self.cases.get(code)
            if st is None or st.broker != "flattrade" or j.get("api_key") != FLATTRADE["api_key"] \
                    or j.get("api_secret") != sha(FLATTRADE["api_key"] + code + FLATTRADE["api_secret"]):
                return self._send(h, {"stat": "Not_Ok", "emsg": "Invalid api_secret / request_code"})
            return self._send(h, {"stat": "Ok", "token": self._token(st), "client": "FT_TEST"})
        broker = next((b for b, p in PATH.items() if path.startswith(p)), None)
        ep = path.rsplit("/", 1)[-1]
        if broker is None:
            return self._send(h, {"stat": "Not_Ok", "emsg": "no such address"})
        if not body.startswith("jData={"):                         # Noren reads the JSON as plain text: an encoded one is refused
            return self._send(h, {"stat": "Not_Ok", "emsg": "Invalid Input :  jData is not valid json object"})
        part = body.split("&jKey=", 1)
        j = json.loads(part[0][len("jData="):])
        key = part[1] if len(part) > 1 else None
        if ep == "GenAcsTok":                                     # Shoonya's OAuth: the code + sha256(client id + secret + code)
            st = self.cases.get(j.get("code", ""))
            if broker != "shoonya" or st is None or j.get("checksum") != sha(SHOONYA["vendor_code"] + SHOONYA["api_key"] + j.get("code", "")):
                return self._send(h, {"stat": "Not_Ok", "emsg": "Invalid Input : Invalid checksum"})
            return self._send(h, {"stat": "Ok", "susertoken": self._token(st), "uid": "SH_TEST", "actid": "SH_TEST"})
        st = self.tokens.get(key)
        if st is None:
            gone = self.expired.get(key)
            if gone is not None:
                with gone.lock:
                    gone.after.append((time.time(), ep))
            return self._send(h, {"stat": "Not_Ok", "emsg": "Session Expired :  Invalid Session Key"})
        if st.broker != broker:
            return self._send(h, {"stat": "Not_Ok", "emsg": "Invalid Input : wrong broker"})
        if broker == "shoonya" and h.headers.get("Authorization") != f"Bearer {key}":
            return self._send(h, {"stat": "Not_Ok", "emsg": "Invalid Input : Authorization"})
        with st.lock:
            st.wire.append((time.time(), ep, j))
        f = st.take_fail(ep)
        if f == "network":                                        # no answer, nothing done
            h.close_connection = True
            return
        if f == "rate":
            return self._send(h, {"stat": "Not_Ok", "emsg": "Rate_Limited: too many requests, retry after backoff"})
        if f == "session":
            self.expire(st)
            return self._send(h, {"stat": "Not_Ok", "emsg": "Session Expired :  Invalid Session Key"})
        if f and f.startswith("reject:"):
            return self._send(h, {"stat": "Not_Ok", "emsg": f.split(":", 1)[1]})
        out = self.answer(st, ep, j)
        if f == "lost":                                           # done at the exchange, the answer never arrives
            h.close_connection = True
            return
        return self._send(h, out)

    def answer(self, st, ep, j):
        ex = st.ex
        from app.live.brokers.base import Contract
        c = Contract(exch=j.get("exch", ""), tsym=j.get("tsym", ""))
        if ep == "PlaceOrder":
            if j.get("prctyp") not in ("LMT", "SL-LMT") or j.get("ordersource") != "API" or (j.get("prctyp") == "SL-LMT") != ("trgprc" in j) \
                    or int(j.get("qty") or 0) <= 0 or j.get("trantype") not in ("B", "S") or j.get("ret") != "DAY":
                return {"stat": "Not_Ok", "emsg": "Invalid Input"}
            oid = ex.place(c, j["trantype"], int(j["qty"]), j["prctyp"], float(j["prc"]), float(j["trgprc"]) if "trgprc" in j else None,
                           j.get("prd", "M"), j.get("remarks", ""))
            with ex.lock:
                ex.placed.append({"t": time.time(), "oid": oid, "tag": j.get("remarks", ""), "side": j["trantype"], "qty": int(j["qty"]),
                                  "kind": j["prctyp"], "price": float(j["prc"]), "trigger": float(j["trgprc"]) if "trgprc" in j else None,
                                  "algo": j.get("algo_id"), "tsym": j.get("tsym"), "exch": j.get("exch")})
            return {"stat": "Ok", "norenordno": oid, "request_time": time.strftime("%H:%M:%S")}
        if ep == "ModifyOrder":
            if j.get("prctyp") not in ("LMT", "SL-LMT"):
                return {"stat": "Not_Ok", "emsg": "Invalid Input"}
            try:
                ex.modify(j["norenordno"], c, int(j["qty"]), j["prctyp"], float(j["prc"]), float(j["trgprc"]) if "trgprc" in j else None)
            except Rejected as e:
                return {"stat": "Not_Ok", "emsg": str(e)}
            return {"stat": "Ok", "result": j["norenordno"]}
        if ep == "CancelOrder":
            try:
                ex.cancel(j["norenordno"])
            except Rejected as e:
                return {"stat": "Not_Ok", "emsg": str(e)}
            return {"stat": "Ok", "result": j["norenordno"]}
        if ep == "OrderBook":
            rows = ex.orders()
            if not rows:
                return {"stat": "Not_Ok", "emsg": "Error Occurred : 5 \"no data\""}
            return [{"stat": "Ok", "norenordno": o.oid, "remarks": o.tag, "tsym": o.tsym, "trantype": o.side, "prctyp": o.kind,
                     "status": "TRIGGER_PENDING" if o.kind == "SL-LMT" and o.status == "open" and not o.raw.get("armed") else WORD[o.status],
                     "qty": str(o.qty), "fillshares": str(o.filled), "avgprc": f"{o.avg:.2f}" if o.avg else "",
                     "prc": f"{o.price:.2f}", "trgprc": f"{o.trigger:.2f}" if o.trigger else "", "rejreason": o.reason} for o in rows]
        if ep == "PositionBook":
            pos = ex.positions()
            if not pos:
                return {"stat": "Not_Ok", "emsg": "Error Occurred : 5 \"no data\""}
            return [{"stat": "Ok", "exch": "NFO", "tsym": k, "netqty": str(v), "prd": "M", "ti": "0.05",
                     **({"lp": f"{ex.ltp[k]:.2f}"} if ex.ltp.get(k) is not None else {})} for k, v in pos.items()]
        if ep == "Limits":
            return {"stat": "Ok", "cash": f"{st.cash:.2f}", "marginused": f"{st.need(ex.positions()) if st.need else 0:.2f}"}
        if ep == "SpanCalc":                                       # the margin calculator (Noren): SPAN + exposure of the positions given
            if not j.get("actid") or not isinstance(j.get("pos"), list) or any(set(x) != SPAN_KEYS for x in j["pos"]):
                return {"stat": "Not_Ok", "emsg": "Invalid Input"}
            sold = {x["optt"]: x for x in j["pos"] if int(x["netqty"]) < 0}
            v = sum(abs(float(sold[x["optt"]]["strprc"]) - float(x["strprc"])) * int(x["netqty"]) if x["optt"] in sold else 0 for x in j["pos"] if int(x["netqty"]) > 0)
            return {"stat": "Ok", "span": f"{v:.2f}", "expo": f"{30000.0 * len(sold):.2f}"}
        if ep == "Logout":
            return {"stat": "Ok"}
        return {"stat": "Not_Ok", "emsg": "no such call"}
