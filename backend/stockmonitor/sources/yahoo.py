"""Yahoo Finance adapter.

Uses only Yahoo's public, unauthenticated JSON/RSS endpoints:

* ``/v8/finance/chart/{symbol}``  – OHLCV history + instrument meta + dividends/splits
* ``/v8/finance/spark``           – batched intraday close series (≤ 20 symbols / request)
* ``/v1/finance/search``          – symbol / ISIN / name search
* ``feeds.finance.yahoo.com/rss`` – per-symbol headlines (title, source, time, short summary)

Limitations (documented in README):
* Yahoo offers no official API or SLA; data is for personal, non-commercial use under
  Yahoo's terms. Endpoints may change or throttle without notice.
* Intraday history is limited (5m/15m ≈ 60 days, 60m ≈ 730 days).
* Fundamentals that require the authenticated ``quoteSummary`` endpoint (P/E, forward P/E,
  EPS, market cap, beta) are *not* fetched: that endpoint needs a cookie/crumb session we
  deliberately do not emulate. ``fundamentals()`` therefore returns ``None`` and the UI hides
  those fields. Plug a licensed fundamentals source in via :class:`DataSource` to enable them.
"""
from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional, Sequence

from .base import (
    DataSource,
    History,
    InstrumentMeta,
    NewsItem,
    SearchHit,
    SourceError,
    SparkQuote,
    SymbolNotFound,
)
from .http import PoliteClient

log = logging.getLogger(__name__)

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
SPARK_URL = "https://query1.finance.yahoo.com/v8/finance/spark"
SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
RSS_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline"

DAY = 86400
LOOKBACK = {"1m": 7 * DAY, "5m": 59 * DAY, "15m": 59 * DAY, "30m": 59 * DAY, "60m": 729 * DAY}
SYMBOL_RE = re.compile(r"^[A-Za-z0-9\^=\.\-]{1,32}$")

TYPE_MAP = {
    "EQUITY": "stock",
    "ETF": "etf",
    "MUTUALFUND": "fund",
    "INDEX": "index",
    "CURRENCY": "fx",
    "CRYPTOCURRENCY": "crypto",
    "FUTURE": "future",
    "COMMODITY": "commodity",
}


def _f(v) -> Optional[float]:
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:  # NaN
        return None
    return x


class YahooSource(DataSource):
    name = "yahoo"
    limitations = (
        "Unofficial endpoints, no SLA; for personal use under Yahoo's terms of service.",
        "Intraday history: 5m/15m ≈ 60 days, 60m ≈ 2 years.",
        "P/E, forward P/E, EPS, market cap and beta are unavailable (need an authenticated endpoint).",
        "Quotes of many non-US exchanges are delayed by 15–20 minutes.",
    )

    def __init__(self, client: PoliteClient):
        self.http = client

    # ------------------------------------------------------------------ chart
    def history(self, symbol, interval, start=None, end=None, full=False) -> History:
        if not SYMBOL_RE.match(symbol):
            raise SymbolNotFound(symbol)
        params: Dict[str, object] = {
            "interval": interval,
            "includePrePost": "false",
            "events": "div,split",
            "includeAdjustedClose": "true",
        }
        now = int(time.time())
        if full and interval == "1d":
            # NB: range=max silently downgrades to monthly bars; explicit bounds keep daily granularity
            params["period1"] = -2208988800  # 1900-01-01
            params["period2"] = now + 60
        else:
            lb = LOOKBACK.get(interval)
            s = start if start is not None else now - (lb or 400 * DAY)
            if lb is not None:
                s = max(s, now - lb)
            params["period1"] = int(s)
            params["period2"] = int(end or now + 60)
        data = self.http.get(CHART_URL.format(symbol=symbol), params=params)
        return self._parse_chart(symbol, interval, data)

    def _parse_chart(self, symbol: str, interval: str, data: dict) -> History:
        chart = (data or {}).get("chart") or {}
        if chart.get("error"):
            desc = chart["error"].get("description") or chart["error"].get("code")
            if (chart["error"].get("code") or "").lower().startswith("not found"):
                raise SymbolNotFound(desc)
            raise SourceError(desc)
        results = chart.get("result") or []
        if not results:
            raise SymbolNotFound(symbol)
        r = results[0]
        meta = self._parse_meta(symbol, r.get("meta") or {})
        gran = (r.get("meta") or {}).get("dataGranularity")
        if gran and gran != interval and not (gran == "1h" and interval == "60m"):
            raise SourceError(f"source returned {gran} bars instead of {interval}")
        ts = r.get("timestamp") or []
        ind = r.get("indicators") or {}
        q = (ind.get("quote") or [{}])[0] or {}
        adj = ((ind.get("adjclose") or [{}])[0] or {}).get("adjclose") or []
        o, h, l, c, v = (q.get(k) or [] for k in ("open", "high", "low", "close", "volume"))
        bars = []
        for i, t in enumerate(ts):
            close = _f(c[i]) if i < len(c) else None
            if close is None:
                continue  # missing data point: skip rather than invent
            op = _f(o[i]) if i < len(o) else None
            hi = _f(h[i]) if i < len(h) else None
            lo = _f(l[i]) if i < len(l) else None
            vol = _f(v[i]) if i < len(v) else None
            ac = _f(adj[i]) if i < len(adj) else None
            bars.append((int(t), op if op is not None else close, hi if hi is not None else close,
                         lo if lo is not None else close, close, ac if ac is not None else close, vol))
        ev = r.get("events") or {}
        divs = sorted((int(k), float(d.get("amount"))) for k, d in (ev.get("dividends") or {}).items()
                      if _f(d.get("amount")) is not None)
        splits = []
        for k, s in (ev.get("splits") or {}).items():
            num, den = _f(s.get("numerator")), _f(s.get("denominator"))
            if num and den:
                splits.append((int(k), num, den))
        splits.sort()
        return History(meta=meta, interval=interval, bars=bars, dividends=divs, splits=splits)

    @staticmethod
    def _parse_meta(symbol: str, m: dict) -> InstrumentMeta:
        reg = ((m.get("currentTradingPeriod") or {}).get("regular") or {})
        itype = (m.get("instrumentType") or "").upper()
        def clean(x):
            return " ".join(x.split()) if isinstance(x, str) else x

        return InstrumentMeta(
            symbol=m.get("symbol") or symbol,
            name=clean(m.get("longName") or m.get("shortName")),
            short_name=clean(m.get("shortName") or m.get("longName")),
            exchange=m.get("exchangeName"),
            exchange_name=m.get("fullExchangeName") or m.get("exchangeName"),
            currency=m.get("currency"),
            type=TYPE_MAP.get(itype, itype.lower() or None),
            timezone=m.get("exchangeTimezoneName"),
            gmtoffset=m.get("gmtoffset"),
            first_trade=m.get("firstTradeDate"),
            price_hint=m.get("priceHint"),
            trading_start=reg.get("start"),
            trading_end=reg.get("end"),
            price=_f(m.get("regularMarketPrice")),
            prev_close=_f(m.get("previousClose") if m.get("previousClose") is not None else None),
            market_time=m.get("regularMarketTime"),
            day_high=_f(m.get("regularMarketDayHigh")),
            day_low=_f(m.get("regularMarketDayLow")),
            day_volume=_f(m.get("regularMarketVolume")),
            raw={k: m.get(k) for k in ("fiftyTwoWeekHigh", "fiftyTwoWeekLow", "chartPreviousClose")},
        )

    # ------------------------------------------------------------------ spark
    def spark(self, symbols: Sequence[str]) -> Dict[str, SparkQuote]:
        out: Dict[str, SparkQuote] = {}
        syms = [s for s in symbols if SYMBOL_RE.match(s)]
        for i in range(0, len(syms), 20):
            chunk = syms[i : i + 20]
            data = self.http.get(SPARK_URL, params={"symbols": ",".join(chunk), "range": "1d", "interval": "5m"})
            for sym, d in (data or {}).items():
                if not isinstance(d, dict):
                    continue
                ts = d.get("timestamp") or []
                cl = d.get("close") or []
                pts = [(int(t), float(c)) for t, c in zip(ts, cl) if _f(c) is not None]
                price = pts[-1][1] if pts else None
                prev = _f(d.get("previousClose"))
                if prev is None:
                    prev = _f(d.get("chartPreviousClose"))
                out[d.get("symbol") or sym] = SparkQuote(
                    symbol=d.get("symbol") or sym,
                    price=price,
                    prev_close=prev,
                    trading_start=d.get("start"),
                    trading_end=d.get("end"),
                    points=pts,
                )
        return out

    # ------------------------------------------------------------------ search
    def search(self, query: str) -> List[SearchHit]:
        data = self.http.get(
            SEARCH_URL,
            params={"q": query, "quotesCount": 12, "newsCount": 0, "listsCount": 0, "enableFuzzyQuery": "false"},
        )
        hits = []
        for q in (data or {}).get("quotes") or []:
            sym = q.get("symbol")
            if not sym:
                continue
            hits.append(
                SearchHit(
                    symbol=sym,
                    name=q.get("longname") or q.get("shortname") or sym,
                    exchange=q.get("exchDisp") or q.get("exchange") or "",
                    type=TYPE_MAP.get((q.get("quoteType") or "").upper(), (q.get("typeDisp") or "").lower()),
                )
            )
        return hits

    # ------------------------------------------------------------------ news
    def news(self, symbol: str) -> List[NewsItem]:
        if not SYMBOL_RE.match(symbol):
            return []
        text = self.http.get(RSS_URL, params={"s": symbol, "region": "US", "lang": "en-US"}, expect="text")
        return parse_rss(text)

    def max_lookback(self, interval: str) -> Optional[int]:
        return LOOKBACK.get(interval)


_TAG_RE = re.compile(r"<[^>]+>")


def parse_rss(text: str) -> List[NewsItem]:
    if not text or "<!ENTITY" in text or "<!DOCTYPE" in text:
        return []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link.startswith(("http://", "https://")):
            continue
        pub = it.findtext("pubDate") or ""
        try:
            ts = int(parsedate_to_datetime(pub).timestamp()) if pub else 0
        except (TypeError, ValueError):
            ts = 0
        desc = _TAG_RE.sub("", it.findtext("description") or "").strip()
        source = (it.findtext("source") or "").strip()
        if not source:
            m = re.match(r"https?://(?:www\.)?([^/]+)", link)
            source = m.group(1) if m else ""
        items.append(
            NewsItem(
                id=(it.findtext("guid") or link).strip(),
                title=title,
                publisher=source,
                link=link,
                published=ts,
                summary=desc[:400],
            )
        )
    items.sort(key=lambda n: n.published, reverse=True)
    return items
