"""Lens Live — the broker interface (owner 2026-12-10: "any broker can be added later, not only Flattrade / Shoonya"). The order manager
(live/orders.py) talks only to this; a broker is one adapter file (noren.py: Shoonya + Flattrade; sim.py: the simulated exchange for Paper
and the tests). Everything is normalized here: sides B / S, kinds LMT / SL-LMT, product M (NRML) / I (MIS), statuses open / complete /
rejected / cancelled, and the errors below."""
from dataclasses import dataclass, field


class BrokerError(Exception):
    """a broker call failed (the message is the broker's own words where it gave any)"""


class Rejected(BrokerError):
    """the broker / exchange refused the order (margin, price band, symbol …) — not tried again as it is"""


class RateLimited(BrokerError):
    """too many requests — the pacer backs off and tries again"""


class SessionExpired(BrokerError):
    """the sign-in ended — sign in again, then try again"""


class Network(BrokerError):
    """no answer / not JSON — tried again"""


@dataclass
class Contract:
    exch: str                 # NFO / BFO / MCX / NSE …
    tsym: str                 # the broker's own trading symbol (from the instrument map)
    lot: int = 1
    tick: float = 0.05
    freeze: int | None = None # the most one order may carry (larger ones are sliced)
    inst: int | None = None   # the hub's instrument number (its live price)
    label: str = ""
    mult: float = 1.0         # broker quantity per engine quantity (MCX: the broker's lot ÷ Lens's lot — GOLD 1 ÷ 100, GOLDM 100 ÷ 10)


@dataclass
class OrderState:
    """an order as the broker reports it"""
    oid: str
    tag: str = ""             # our remarks (who placed it — idempotent across restarts)
    status: str = "open"      # open · complete · rejected · cancelled
    qty: int = 0
    filled: int = 0
    avg: float | None = None
    price: float | None = None
    trigger: float | None = None
    kind: str = "LMT"
    side: str = "B"
    tsym: str = ""
    reason: str = ""          # a rejection's reason
    raw: dict = field(default_factory=dict)


STATUS = {"open": "open", "pending": "open", "trigger_pending": "open", "trigger pending": "open", "new": "open", "replaced": "open",
          "after market order req received": "open", "complete": "complete", "completed": "complete", "filled": "complete",
          "rejected": "rejected", "reject": "rejected", "canceled": "cancelled", "cancelled": "cancelled"}


def norm_status(s):
    return STATUS.get(str(s or "").strip().lower().replace("-", "_"), "open")


class Broker:
    """one signed-in account at one broker. Calls are plain (blocking) — the order manager runs them in threads and paces them."""
    name = "broker"
    max_ops = 10              # order actions a second, per broker account (owner 2026-12-18: "keep the max order to 10, not 8" — the brokers' own limit)

    def login(self):
        raise NotImplementedError

    def place(self, c: Contract, side, qty, kind, price, trigger=None, product="M", tag=""):
        """→ the broker's order id"""
        raise NotImplementedError

    def modify(self, oid, c: Contract, qty, kind, price, trigger=None):
        raise NotImplementedError

    def cancel(self, oid):
        raise NotImplementedError

    def orders(self):
        """→ [OrderState] — today's order book"""
        raise NotImplementedError

    def positions(self):
        """→ {tsym: net quantity} — today's net positions (+ bought, − sold)"""
        raise NotImplementedError

    def funds(self):
        """→ a dict of the broker's own numbers (a read-only check)"""
        return {}

    def position_rows(self):
        """→ the position book as rows {exch, tsym, netqty, prd, lp, ti} (Close everything at the broker reads these)"""
        return [{"exch": "", "tsym": t, "netqty": str(q), "prd": "M"} for t, q in self.positions().items()]


def round_tick(p, tick, up):
    """a price on the contract's step: up for a buy limit (pay at most this), down for a sell"""
    import math
    t = tick or 0.05
    q = round(p / t, 6)
    k = math.ceil(q) if up else math.floor(q)
    return round(k * t, 2)
