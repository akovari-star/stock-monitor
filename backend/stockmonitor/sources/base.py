"""Market data source interface.

Every concrete adapter (Yahoo, a future official/paid API, a broker API …)
implements :class:`DataSource`. The rest of the application only talks to this
interface, so a source can be swapped by changing SM_DATA_SOURCE.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# Intervals a source must be able to deliver natively. Weekly and monthly bars
# are derived locally from daily bars (see marketdata.resample) to save requests.
NATIVE_INTERVALS = ("5m", "15m", "60m", "1d")


class SourceError(Exception):
    """Generic data source failure (network, parse, server)."""


class SymbolNotFound(SourceError):
    pass


class RateLimited(SourceError):
    pass


@dataclass
class InstrumentMeta:
    symbol: str
    name: Optional[str] = None
    short_name: Optional[str] = None
    exchange: Optional[str] = None
    exchange_name: Optional[str] = None
    currency: Optional[str] = None
    type: Optional[str] = None
    timezone: Optional[str] = None
    gmtoffset: Optional[int] = None
    first_trade: Optional[int] = None
    price_hint: Optional[int] = None
    trading_start: Optional[int] = None
    trading_end: Optional[int] = None
    price: Optional[float] = None
    prev_close: Optional[float] = None
    market_time: Optional[int] = None
    day_high: Optional[float] = None
    day_low: Optional[float] = None
    day_volume: Optional[float] = None
    raw: Dict = field(default_factory=dict)


# (ts, open, high, low, close, adjclose, volume)
Bar = Tuple[int, Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]]


@dataclass
class History:
    meta: InstrumentMeta
    interval: str
    bars: List[Bar]
    dividends: List[Tuple[int, float]] = field(default_factory=list)
    splits: List[Tuple[int, float, float]] = field(default_factory=list)


@dataclass
class SparkQuote:
    symbol: str
    price: Optional[float]
    prev_close: Optional[float]
    trading_start: Optional[int]
    trading_end: Optional[int]
    points: List[Tuple[int, float]]


@dataclass
class SearchHit:
    symbol: str
    name: str
    exchange: str
    type: str


@dataclass
class NewsItem:
    id: str
    title: str
    publisher: str
    link: str
    published: int
    summary: str = ""


class DataSource:
    name = "base"
    #: human readable list of limitations, surfaced in the UI / docs
    limitations: Sequence[str] = ()

    def history(
        self,
        symbol: str,
        interval: str,
        start: Optional[int] = None,
        end: Optional[int] = None,
        full: bool = False,
    ) -> History:  # pragma: no cover - interface
        raise NotImplementedError

    def spark(self, symbols: Sequence[str]) -> Dict[str, SparkQuote]:  # pragma: no cover
        raise NotImplementedError

    def search(self, query: str) -> List[SearchHit]:  # pragma: no cover
        raise NotImplementedError

    def news(self, symbol: str) -> List[NewsItem]:  # pragma: no cover
        return []

    def fundamentals(self, symbol: str) -> Optional[Dict[str, float]]:
        """P/E, EPS, market cap, beta … Return None if the source cannot provide them."""
        return None

    def max_lookback(self, interval: str) -> Optional[int]:
        """Maximum history in seconds the source serves for an interval (None = unlimited)."""
        return None
