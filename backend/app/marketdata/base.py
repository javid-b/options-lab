"""Provider-independent market data contracts.

Every number that leaves this package carries a ``quality`` label and an
``as_of`` timestamp so the UI can never confuse real, delayed, historical,
simulated or model-reconstructed data.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from enum import Enum


class DataQuality(str, Enum):
    REALTIME = "realtime"
    DELAYED = "delayed"            # typically 15 minutes
    END_OF_DAY = "end_of_day"
    HISTORICAL = "historical"
    SIMULATED = "simulated"        # synthetic instrument / model-generated
    RECONSTRUCTED = "reconstructed"  # model price built from historical underlying data
    MODELLED = "modelled"          # model option price built from the live underlying price (no option quotes)


class ProviderError(Exception):
    pass


class NotSupported(ProviderError):
    pass


class RateLimited(ProviderError):
    pass


class AuthError(ProviderError):
    pass


class SymbolNotFound(ProviderError):
    pass


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class SearchResult:
    symbol: str
    name: str
    asset_type: str = "stock"      # stock | etf | other
    exchange: str | None = None


@dataclass
class Quote:
    symbol: str
    price: float
    name: str | None = None
    asset_type: str | None = None
    change: float | None = None
    change_pct: float | None = None  # percent, e.g. 1.25 = +1.25%
    volume: float | None = None
    market_cap: float | None = None
    bid: float | None = None
    ask: float | None = None
    prev_close: float | None = None
    exchange: str | None = None


@dataclass
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None


@dataclass
class OptionQuote:
    contract_symbol: str
    underlying: str
    option_type: str               # call | put
    strike: float
    expiration: str                # ISO date
    bid: float | None = None
    ask: float | None = None
    last: float | None = None
    volume: float | None = None
    open_interest: float | None = None
    multiplier: float = 100.0
    provider_iv: float | None = None
    provider_greeks: dict | None = None
    extra: dict = field(default_factory=dict)


def to_dict(obj):
    if isinstance(obj, list):
        return [to_dict(o) for o in obj]
    if hasattr(obj, "__dataclass_fields__"):
        return asdict(obj)
    return obj


class MarketDataProvider(ABC):
    id: str = "base"
    name: str = "Base"
    requires_key: bool = False
    capabilities: set[str] = set()
    quality: DataQuality = DataQuality.DELAYED
    calls_per_minute: float = 60
    notes: str = ""

    def supports(self, cap: str) -> bool:
        return cap in self.capabilities

    def _unsupported(self, what):
        raise NotSupported(f"{self.name} does not provide {what}")

    def search(self, query: str) -> list[SearchResult]:
        self._unsupported("symbol search")

    def quote(self, symbol: str) -> Quote:
        self._unsupported("quotes")

    def history(self, symbol: str, start: date, end: date) -> list[Bar]:
        self._unsupported("price history")

    def expirations(self, symbol: str) -> list[str]:
        self._unsupported("option expirations")

    def chain(self, symbol: str, expiration: str) -> list[OptionQuote]:
        self._unsupported("option chains")

    def dividend_yield(self, symbol: str) -> float | None:
        return None

    def dividends(self, symbol: str) -> list[dict]:
        """Historical cash dividends: [{"ex_date": ISO, "amount": float}], oldest first."""
        self._unsupported("dividend history")

    @abstractmethod
    def describe(self) -> dict:
        ...


def as_list(x):
    """Several APIs return a dict instead of a list when there is one result."""
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def fnum(x):
    try:
        if x is None or x == "" or x == "None":
            return None
        v = float(str(x).replace("%", "").replace(",", ""))
        return v if v == v else None  # NaN -> None
    except (TypeError, ValueError):
        return None
