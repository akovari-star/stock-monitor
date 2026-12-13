"""Deterministic in-memory data source for tests (never used by the running application)."""
from __future__ import annotations

import hashlib
import math
import time
from typing import Dict, List, Optional, Sequence

from stockmonitor.sources.base import (
    DataSource, History, InstrumentMeta, NewsItem, SearchHit, SourceError, SparkQuote, SymbolNotFound,
)

DAY = 86400
KNOWN = {
    "AAA": ("Alpha Corp", "USD", "stock", "America/New_York", "NMS"),
    "BBB": ("Beta AG", "EUR", "stock", "Europe/Berlin", "GER"),
    "CCC.SW": ("Gamma N", "CHF", "stock", "Europe/Zurich", "EBS"),
    "^IDX": ("Test Index", "USD", "index", "America/New_York", "SNP"),
    "EURUSD=X": ("EUR/USD", "USD", "fx", "Europe/London", "CCY"),
    "USDEUR=X": ("USD/EUR", "EUR", "fx", "Europe/London", "CCY"),
    "CHFEUR=X": ("CHF/EUR", "EUR", "fx", "Europe/London", "CCY"),
    "BTC-USD": ("Bitcoin USD", "USD", "crypto", "UTC", "CCC"),
}


def _seed(sym: str) -> int:
    return int(hashlib.md5(sym.encode()).hexdigest()[:8], 16)


class FakeSource(DataSource):
    name = "fake"
    limitations = ("test data",)

    def __init__(self, now: Optional[int] = None, days: int = 900):
        self.now = now or int(time.time())
        self.days = days
        self.calls: List[tuple] = []
        self.fail = False
        self.dividends: Dict[str, List[tuple]] = {"AAA": []}
        self.splits: Dict[str, List[tuple]] = {"AAA": []}
        self.price_override: Dict[str, float] = {}

    # deterministic price path
    def _price(self, sym: str, i: int) -> float:
        s = _seed(sym)
        base = 50 + (s % 200)
        drift = ((s >> 8) % 7 - 3) * 0.0004
        return base * math.exp(drift * i + 0.05 * math.sin(i / 9.0 + s % 5) + 0.02 * math.sin(i / 2.3))

    def _meta(self, sym: str) -> InstrumentMeta:
        if sym not in KNOWN:
            raise SymbolNotFound(sym)
        name, cur, typ, tz, ex = KNOWN[sym]
        day0 = self.now - self.now % DAY
        price = self.price_override.get(sym, self._price(sym, self.days))
        return InstrumentMeta(symbol=sym, name=name, short_name=name, exchange=ex, exchange_name=ex, currency=cur,
                              type=typ, timezone=tz, gmtoffset=0, price_hint=2,
                              trading_start=day0 + 14 * 3600, trading_end=day0 + 21 * 3600,
                              price=price, prev_close=self._price(sym, self.days - 1), market_time=self.now - 60)

    def history(self, symbol, interval, start=None, end=None, full=False) -> History:
        self.calls.append(("history", symbol, interval, start, full))
        if self.fail:
            raise SourceError("simulated outage")
        meta = self._meta(symbol)
        bars = []
        if interval == "1d":
            first = self.now - self.days * DAY
            for i in range(self.days + 1):
                t = first - first % DAY + i * DAY + 14 * 3600
                if start is not None and t < start:
                    continue
                if meta.type not in ("crypto",) and time.gmtime(t).tm_wday >= 5:
                    continue
                c = self._price(symbol, i)
                if i == self.days and symbol in self.price_override:
                    c = self.price_override[symbol]
                bars.append((t, c * 0.995, c * 1.01, c * 0.99, c, c * 0.98, 1_000_000 + (i % 10) * 10_000))
        else:
            step = {"5m": 300, "15m": 900, "60m": 3600}[interval]
            s = start if start is not None else self.now - 5 * DAY
            s = max(s, self.now - 59 * DAY)
            t = s - s % step
            i = 0
            while t <= self.now:
                if (t % DAY) >= 14 * 3600 and (t % DAY) < 21 * 3600:
                    c = meta.price * (1 + 0.004 * math.sin(i / 7.0) - 0.002 * math.cos(i / 2.1))
                    bars.append((t, c, c * 1.001, c * 0.999, c, c, 1000.0))
                t += step
                i += 1
        return History(meta=meta, interval=interval, bars=bars,
                       dividends=list(self.dividends.get(symbol, [])), splits=list(self.splits.get(symbol, [])))

    def spark(self, symbols: Sequence[str]) -> Dict[str, SparkQuote]:
        self.calls.append(("spark", tuple(symbols)))
        if self.fail:
            raise SourceError("simulated outage")
        out = {}
        for s in symbols:
            if s not in KNOWN:
                continue
            m = self._meta(s)
            pts = [(self.now - 3600 * 6 + k * 300, m.price * (1 + 0.001 * math.sin(k))) for k in range(72)]
            pts[-1] = (pts[-1][0], m.price)
            out[s] = SparkQuote(symbol=s, price=m.price, prev_close=m.prev_close,
                                trading_start=m.trading_start, trading_end=m.trading_end, points=pts)
        return out

    def search(self, query: str) -> List[SearchHit]:
        q = query.lower()
        return [SearchHit(symbol=k, name=v[0], exchange=v[4], type=v[2]) for k, v in KNOWN.items()
                if q in k.lower() or q in v[0].lower()]

    def news(self, symbol: str) -> List[NewsItem]:
        return [NewsItem(id=f"{symbol}-{i}", title=f"{symbol} headline {i}", publisher="Test Wire",
                         link=f"https://example.com/{symbol}/{i}", published=self.now - i * 3600, summary="Summary.")
                for i in range(3)]
