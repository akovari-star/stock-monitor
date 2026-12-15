"""Market data service: local OHLCV cache with incremental refresh.

* Every fetch goes through the source adapter (rate-limited, retried).
* Concurrent requests for the same (symbol, interval) are coalesced ("single flight").
* Daily bars are stored once in full (range=max) and then only the tail is refreshed.
  A new split or dividend triggers one full reload because adjusted history changes.
* Weekly and monthly bars are resampled locally from daily bars.
* If the source fails, the last stored data is returned with ``stale=True``.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .config import Settings
from .db import Database, now
from .sources.base import DataSource, History, InstrumentMeta, SourceError, SparkQuote, SymbolNotFound
from .timeutil import DAY, local_date_epoch, local_shift, today_local, utc_midnight

log = logging.getLogger(__name__)

STORED_INTERVALS = ("5m", "15m", "60m", "1d")
DERIVED_INTERVALS = ("1wk", "1mo")
ALL_INTERVALS = STORED_INTERVALS + DERIVED_INTERVALS
INTERVAL_SECONDS = {"5m": 300, "15m": 900, "60m": 3600, "1d": DAY, "1wk": 7 * DAY, "1mo": 30 * DAY}
# initial download window for intraday series
INITIAL_INTRADAY = {"5m": 8 * DAY, "15m": 40 * DAY, "60m": 729 * DAY}
KEEP_INTRADAY = {"5m": 60 * DAY, "15m": 60 * DAY, "60m": 730 * DAY}

# range code -> (default interval, calendar days back or special)
RANGES: Dict[str, Tuple[str, Optional[int]]] = {
    "1D": ("5m", 0),
    "1W": ("15m", 7),
    "1M": ("60m", 31),
    "3M": ("1d", 92),
    "6M": ("1d", 183),
    "YTD": ("1d", -1),
    "1Y": ("1d", 366),
    "2Y": ("1d", 731),
    "5Y": ("1wk", 1827),
    "10Y": ("1wk", 3653),
    "ALL": ("1mo", None),
}


class NotAvailable(Exception):
    pass


@dataclass
class SeriesStatus:
    stale: bool = False
    error: Optional[str] = None
    fetched_at: Optional[int] = None


class MarketData:
    def __init__(self, db: Database, source: DataSource, settings: Settings):
        self.db = db
        self.source = source
        self.settings = settings
        self._locks: Dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        # (symbol, interval) -> oldest stored ts for which the source had nothing older
        self._exhausted: Dict[Tuple[str, str], int] = {}

    # ------------------------------------------------------------ helpers
    # ------------------------------------------------------------ older history (scroll-back)
    def can_extend(self, symbol: str, interval: str) -> bool:
        """True if the source can serve intraday bars older than what is stored."""
        if interval not in INITIAL_INTRADAY:
            return False
        st = self._state(symbol, interval)
        if not st or not st["first_ts"]:
            return False
        if self._exhausted.get((symbol, interval)) == st["first_ts"]:
            return False
        lb = self.source.max_lookback(interval)
        return lb is None or st["first_ts"] > now() - lb + 2 * DAY

    def extend_back(self, symbol: str, interval: str, target_utc: int) -> bool:
        """Download intraday bars between ``target_utc`` and the oldest stored bar.
        Returns True if older bars were added."""
        if not self.can_extend(symbol, interval):
            return False
        st = self._state(symbol, interval)
        first = st["first_ts"]
        lb = self.source.max_lookback(interval)
        target = int(target_utc)
        if lb is not None:
            target = max(target, now() - lb + DAY)
        if target >= first - INTERVAL_SECONDS[interval]:
            return False
        with self._lock(f"{symbol}|{interval}"):
            try:
                hist = self.source.history(symbol, interval, start=target, end=first)
            except SourceError as exc:
                log.warning("backfill failed", extra={"symbol": symbol, "interval": interval, "error": str(exc)})
                return False
            older = [b for b in hist.bars if b[0] < first]
            if not older:
                self._exhausted[(symbol, interval)] = first
                return False
            self._store(symbol, hist)
            # a backfill is not a refresh of the latest bars: keep the previous fetch time
            self.db.execute("UPDATE series_state SET fetched_at=? WHERE symbol=? AND interval=?",
                            (st["fetched_at"], symbol, interval))
            return True

    def _lock(self, key: str) -> threading.Lock:
        with self._locks_guard:
            lk = self._locks.get(key)
            if lk is None:
                lk = self._locks[key] = threading.Lock()
            return lk

    # ------------------------------------------------------------ instruments
    def save_meta(self, m: InstrumentMeta) -> None:
        row = self.db.one("SELECT * FROM instruments WHERE symbol=?", (m.symbol,))
        old = dict(row) if row else {}

        def pick(new, key):
            return new if new not in (None, "") else old.get(key)

        meta = {
            "price": m.price,
            "prev_close": m.prev_close,
            "market_time": m.market_time,
            "day_high": m.day_high,
            "day_low": m.day_low,
            "day_volume": m.day_volume,
            **(m.raw or {}),
        }
        self.db.execute(
            """INSERT OR REPLACE INTO instruments(symbol,name,short_name,exchange,exchange_name,currency,type,
                 timezone,gmtoffset,first_trade,price_hint,trading_start,trading_end,meta_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                m.symbol,
                pick(m.name, "name"),
                pick(m.short_name, "short_name"),
                pick(m.exchange, "exchange"),
                pick(m.exchange_name, "exchange_name"),
                pick(m.currency, "currency"),
                pick(m.type, "type"),
                pick(m.timezone, "timezone"),
                pick(m.gmtoffset, "gmtoffset"),
                pick(m.first_trade, "first_trade"),
                pick(m.price_hint, "price_hint"),
                pick(m.trading_start, "trading_start"),
                pick(m.trading_end, "trading_end"),
                json.dumps(meta),
                now(),
            ),
        )

    def instrument(self, symbol: str) -> Optional[dict]:
        row = self.db.one("SELECT * FROM instruments WHERE symbol=?", (symbol,))
        if not row:
            return None
        d = dict(row)
        try:
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
        except ValueError:
            d["meta"] = {}
        return d

    def ensure_meta(self, symbol: str) -> Optional[dict]:
        """Cheap metadata fetch (5 daily bars) for symbols we have never seen."""
        inst = self.instrument(symbol)
        if inst is not None:
            return inst
        with self._lock(f"{symbol}|meta"):
            inst = self.instrument(symbol)
            if inst is None:
                hist = self.source.history(symbol, "1d", start=now() - 7 * DAY)
                self.save_meta(hist.meta)
                inst = self.instrument(symbol)
        return inst

    def ensure_instrument(self, symbol: str) -> dict:
        inst = self.instrument(symbol)
        if inst is None:
            self.refresh_series(symbol, "1d")  # downloads full daily history + meta
            inst = self.instrument(symbol)
            if inst is None:
                raise SymbolNotFound(symbol)
        return inst

    # ------------------------------------------------------------ market state
    def trading_period(self, symbol: str) -> Tuple[Optional[int], Optional[int]]:
        q = self.db.one("SELECT trading_start, trading_end, fetched_at FROM quotes WHERE symbol=?", (symbol,))
        i = self.db.one("SELECT trading_start, trading_end, updated_at, type FROM instruments WHERE symbol=?", (symbol,))
        best = None
        if q and q["trading_end"]:
            best = (q["trading_start"], q["trading_end"], q["fetched_at"])
        if i and i["trading_end"] and (best is None or i["updated_at"] > best[2]):
            best = (i["trading_start"], i["trading_end"], i["updated_at"])
        return (best[0], best[1]) if best else (None, None)

    def market_state(self, symbol: str, inst: Optional[dict] = None) -> str:
        inst = inst or self.instrument(symbol)
        if inst and inst.get("type") == "crypto":
            return "open"
        start, end = self.trading_period(symbol)
        if not start or not end:
            return "unknown"
        t = now()
        return "open" if start <= t < end else "closed"

    # ------------------------------------------------------------ series refresh
    def _state(self, symbol: str, interval: str) -> Optional[dict]:
        r = self.db.one("SELECT * FROM series_state WHERE symbol=? AND interval=?", (symbol, interval))
        return dict(r) if r else None

    def needs_refresh(self, symbol: str, interval: str) -> bool:
        st = self._state(symbol, interval)
        if not st or not st["last_ts"]:
            return True
        age = now() - (st["fetched_at"] or 0)
        state = self.market_state(symbol)
        if state == "open":
            return age >= self.settings.quote_interval
        _, end = self.trading_period(symbol)
        if end and st["fetched_at"] < end <= now():
            return True  # session closed since the last fetch: pick up the final bar
        return age >= max(self.settings.quote_interval_closed, 6 * 3600 if end and st["fetched_at"] >= end else 0)

    def refresh_series(self, symbol: str, interval: str, force: bool = False) -> SeriesStatus:
        if interval not in STORED_INTERVALS:
            raise ValueError(interval)
        key = f"{symbol}|{interval}"
        lock = self._lock(key)
        # single flight: if another thread is already fetching, wait for it and use its result
        if not lock.acquire(blocking=False):
            with lock:
                pass
            st = self._state(symbol, interval) or {}
            return SeriesStatus(stale=bool(st.get("last_error")), error=st.get("last_error"), fetched_at=st.get("fetched_at"))
        try:
            if not force and not self.needs_refresh(symbol, interval):
                st = self._state(symbol, interval) or {}
                return SeriesStatus(fetched_at=st.get("fetched_at"))
            return self._do_refresh(symbol, interval)
        finally:
            lock.release()

    def _do_refresh(self, symbol: str, interval: str) -> SeriesStatus:
        st = self._state(symbol, interval)
        t0 = time.monotonic()
        try:
            if interval == "1d":
                if not st or not st["full"] or not st["last_ts"]:
                    hist = self.source.history(symbol, "1d", full=True)
                    self._store(symbol, hist, replace=True)
                else:
                    hist = self.source.history(symbol, "1d", start=st["last_ts"] - 10 * DAY)
                    if self._has_new_corporate_action(symbol, hist):
                        log.info("new corporate action, reloading full history", extra={"symbol": symbol})
                        hist = self.source.history(symbol, "1d", full=True)
                        self._store(symbol, hist, replace=True)
                    else:
                        self._store(symbol, hist)
            else:
                if st and st["last_ts"]:
                    start = st["last_ts"] - 3 * INTERVAL_SECONDS[interval]
                else:
                    start = now() - INITIAL_INTRADAY[interval]
                hist = self.source.history(symbol, interval, start=start)
                self._store(symbol, hist)
                self.db.execute(
                    "DELETE FROM bars WHERE symbol=? AND interval=? AND ts<?",
                    (symbol, interval, now() - KEEP_INTRADAY[interval]),
                )
            log.debug("refreshed", extra={"symbol": symbol, "interval": interval, "ms": int((time.monotonic() - t0) * 1000)})
            return SeriesStatus(fetched_at=now())
        except SymbolNotFound:
            raise
        except SourceError as exc:
            msg = str(exc) or exc.__class__.__name__
            log.warning("refresh failed", extra={"symbol": symbol, "interval": interval, "error": msg})
            self.db.execute(
                """INSERT INTO series_state(symbol, interval, fetched_at, last_error) VALUES(?,?,?,?)
                   ON CONFLICT(symbol, interval) DO UPDATE SET last_error=excluded.last_error""",
                (symbol, interval, 0, msg),
            )
            if not st or not st["last_ts"]:
                raise
            return SeriesStatus(stale=True, error=msg, fetched_at=st["fetched_at"])

    def _has_new_corporate_action(self, symbol: str, hist: History) -> bool:
        # events are stored keyed by local trading date (see _store), so compare on that key;
        # comparing raw UTC timestamps made every recent dividend look "new"
        tzname = hist.meta.timezone or (self.instrument(symbol) or {}).get("timezone")
        if hist.splits:
            last = self.db.one("SELECT MAX(ts) m FROM events WHERE symbol=? AND type='split'", (symbol,))["m"] or 0
            if any(local_date_epoch(ts, tzname) > last for ts, _, _ in hist.splits):
                return True
        if hist.dividends:
            last = self.db.one("SELECT MAX(ts) m FROM events WHERE symbol=? AND type='div'", (symbol,))["m"] or 0
            if any(local_date_epoch(ts, tzname) > last for ts, _ in hist.dividends):
                return True
        return False

    def _store(self, symbol: str, hist: History, replace: bool = False) -> None:
        self.save_meta(hist.meta)
        tzname = hist.meta.timezone or (self.instrument(symbol) or {}).get("timezone")
        rows = hist.bars
        interval = hist.interval
        if interval == "1d":
            # key daily bars by exchange-local trading date; the live bar may carry the current time
            norm: Dict[int, tuple] = {}
            for b in rows:
                norm[local_date_epoch(b[0], tzname)] = b
            rows = [(t,) + tuple(b[1:]) for t, b in sorted(norm.items())]
        with self.db.tx() as c:
            if replace:
                c.execute("DELETE FROM bars WHERE symbol=? AND interval=?", (symbol, interval))
                c.execute("DELETE FROM events WHERE symbol=?", (symbol,))
            c.executemany(
                "INSERT OR REPLACE INTO bars(symbol,interval,ts,open,high,low,close,adjclose,volume) VALUES(?,?,?,?,?,?,?,?,?)",
                [(symbol, interval) + tuple(b) for b in rows],
            )
            c.executemany(
                "INSERT OR REPLACE INTO events(symbol,type,ts,amount) VALUES(?,?,?,?)",
                [(symbol, "div", local_date_epoch(ts, tzname), a) for ts, a in hist.dividends],
            )
            c.executemany(
                "INSERT OR REPLACE INTO events(symbol,type,ts,numerator,denominator) VALUES(?,?,?,?,?)",
                [(symbol, "split", local_date_epoch(ts, tzname), n, d) for ts, n, d in hist.splits],
            )
            r = c.execute(
                "SELECT MIN(ts) a, MAX(ts) b FROM bars WHERE symbol=? AND interval=?", (symbol, interval)
            ).fetchone()
            prev = c.execute("SELECT full FROM series_state WHERE symbol=? AND interval=?", (symbol, interval)).fetchone()
            full = 1 if replace else (prev["full"] if prev else 0)
            c.execute(
                "INSERT OR REPLACE INTO series_state(symbol,interval,first_ts,last_ts,fetched_at,full,last_error) VALUES(?,?,?,?,?,?,NULL)",
                (symbol, interval, r["a"], r["b"], now(), full),
            )

    # ------------------------------------------------------------ reading
    def load_frame(self, symbol: str, interval: str, since_ts: Optional[int] = None, utc: bool = False) -> pd.DataFrame:
        """Bars as DataFrame indexed by display time ``t`` (see timeutil); ``utc=True`` keeps
        real UTC timestamps for intraday bars."""
        base = "1d" if interval in DERIVED_INTERVALS else interval
        sql = "SELECT ts, open o, high h, low l, close c, adjclose ac, volume v FROM bars WHERE symbol=? AND interval=?"
        params: list = [symbol, base]
        if since_ts is not None and base != "1d":
            sql += " AND ts>=?"
            params.append(since_ts)
        sql += " ORDER BY ts"
        rows = self.db.query(sql, params)
        if not rows:
            return pd.DataFrame(columns=["o", "h", "l", "c", "ac", "v"], index=pd.Index([], name="t", dtype="int64"))
        arr = np.array([tuple(r) for r in rows], dtype=float)
        ts = arr[:, 0].astype(np.int64)
        if base != "1d" and not utc:
            inst = self.instrument(symbol) or {}
            ts = local_shift(ts, inst.get("timezone"))
        df = pd.DataFrame(arr[:, 1:], columns=["o", "h", "l", "c", "ac", "v"], index=pd.Index(ts, name="t"))
        if interval in DERIVED_INTERVALS:
            df = resample(df, interval)
        return df

    def get_frame(self, symbol: str, interval: str, utc: bool = False) -> Tuple[pd.DataFrame, SeriesStatus]:
        base = "1d" if interval in DERIVED_INTERVALS else interval
        status = self.refresh_series(symbol, base)
        return self.load_frame(symbol, interval, utc=utc), status

    def events(self, symbol: str) -> dict:
        rows = self.db.query("SELECT type, ts, amount, numerator, denominator FROM events WHERE symbol=? ORDER BY ts", (symbol,))
        divs = [{"t": r["ts"], "amount": r["amount"]} for r in rows if r["type"] == "div"]
        splits = [{"t": r["ts"], "num": r["numerator"], "den": r["denominator"]} for r in rows if r["type"] == "split"]
        return {"dividends": divs, "splits": splits}

    # ------------------------------------------------------------ history API
    def history(self, symbol: str, range_code: str, interval: Optional[str] = None, warmup: int = 0,
                from_t: Optional[int] = None) -> dict:
        """Bars for a range. ``from_t`` (display time) extends the returned data further back
        than the range start (chart scroll-back); change/base still refer to the range."""
        if range_code not in RANGES:
            raise ValueError("invalid range")
        inst = self.ensure_instrument(symbol)
        default_iv, days = RANGES[range_code]
        iv = interval or default_iv
        if iv not in ALL_INTERVALS:
            raise ValueError("invalid interval")
        df, status = self.get_frame(symbol, iv)
        base_iv = "1d" if iv in DERIVED_INTERVALS else iv
        if from_t is not None and not df.empty and from_t < int(df.index[0]) and base_iv in INITIAL_INTRADAY:
            # display time is exchange-local; one day of margin covers any UTC offset
            if self.extend_back(symbol, base_iv, int(from_t) - DAY):
                df = self.load_frame(symbol, iv)
        if df.empty:
            raise NotAvailable("no data")
        last_t = int(df.index[-1])
        last_date = dt.datetime.utcfromtimestamp(last_t).date()
        prev_close = None
        if days == 0:
            start_t = utc_midnight(last_date) if iv in ("5m", "15m", "60m") else int(df.index[max(0, len(df) - 1)])
            prev_close = self.previous_close(symbol, inst, last_date)
        elif days == -1:
            start_t = utc_midnight(dt.date(last_date.year, 1, 1))
        elif days is None:
            start_t = int(df.index[0])
        else:
            start_t = utc_midnight(last_date - dt.timedelta(days=days))
        idx = df.index.values
        first_vis = int(np.searchsorted(idx, start_t, side="left"))
        if first_vis >= len(df):
            first_vis = len(df) - 1
        if prev_close is not None:
            base = prev_close
        elif first_vis > 0:
            base = float(df["c"].iloc[first_vis - 1])
        else:
            base = float(df["c"].iloc[first_vis])
        if from_t is not None:
            first_vis = min(first_vis, int(np.searchsorted(idx, int(from_t), side="left")))
        lo = max(0, first_vis - max(0, warmup))
        out = df.iloc[lo:]
        last = float(df["c"].iloc[-1])
        ev = self.events(symbol)
        vis_from = int(df.index[first_vis])
        ev = {
            "dividends": [e for e in ev["dividends"] if e["t"] >= vis_from - DAY],
            "splits": [e for e in ev["splits"] if e["t"] >= vis_from - DAY],
        }
        return {
            "symbol": symbol,
            "range": range_code,
            "interval": iv,
            "currency": inst.get("currency"),
            "bars": frame_to_bars(out),
            "visible_from": vis_from,
            "has_more": bool(first_vis > 0 or self.can_extend(symbol, base_iv)),
            "base": base,
            "last": last,
            "change": last - base,
            "change_pct": (last / base - 1) * 100 if base else None,
            "events": ev,
            "stale": status.stale,
            "error": status.error,
            "fetched_at": status.fetched_at,
        }

    def previous_close(self, symbol: str, inst: dict, session_date: dt.date) -> Optional[float]:
        q = self.db.one("SELECT prev_close FROM quotes WHERE symbol=?", (symbol,))
        if q and q["prev_close"]:
            return float(q["prev_close"])
        r = self.db.one(
            "SELECT close FROM bars WHERE symbol=? AND interval='1d' AND ts<? ORDER BY ts DESC LIMIT 1",
            (symbol, utc_midnight(session_date)),
        )
        return float(r["close"]) if r else (inst.get("meta") or {}).get("prev_close")

    # ------------------------------------------------------------ quotes
    def refresh_quotes(self, symbols: Sequence[str], force: bool = False) -> int:
        """Batch-refresh last price + intraday sparkline. Returns number of symbols fetched."""
        due = []
        t = now()
        for s in symbols:
            q = self.db.one("SELECT fetched_at FROM quotes WHERE symbol=?", (s,))
            age = t - (q["fetched_at"] if q else 0)
            st = self.market_state(s)
            ttl = self.settings.quote_interval if st in ("open", "unknown") else self.settings.quote_interval_closed
            _, end = self.trading_period(s)
            if force or q is None or age >= ttl or (end and q["fetched_at"] < end <= t):
                due.append(s)
        if not due:
            return 0
        try:
            res = self.source.spark(due)
        except SourceError as exc:
            log.warning("quote refresh failed", extra={"error": str(exc), "count": len(due)})
            with self.db.tx() as c:
                c.executemany("UPDATE quotes SET last_error=? WHERE symbol=?", [(str(exc), s) for s in due])
            return 0
        # the batched spark endpoint returns too few points for some instruments (e.g. crypto):
        # fall back to a per-symbol 5-minute chart request for those
        for s in due:
            sq = res.get(s)
            inst = self.instrument(s)
            is_crypto = bool(inst and inst.get("type") == "crypto")
            if sq is not None and sq.price is not None and len(sq.points) >= 12 and not is_crypto:
                continue
            try:
                h = self.source.history(s, "5m", start=now() - 26 * 3600)
            except SourceError:
                continue
            if not h.bars:
                continue
            self.save_meta(h.meta)
            pts = [(b[0], b[4]) for b in h.bars if b[4] is not None]
            if h.meta.type == "crypto":
                pts = [p for p in pts if p[0] >= pts[-1][0] - 24 * 3600]
            else:
                last_day = local_date_epoch(pts[-1][0], h.meta.timezone)
                pts = [p for p in pts if local_date_epoch(p[0], h.meta.timezone) == last_day]
            prev = h.meta.prev_close if h.meta.prev_close is not None else (sq.prev_close if sq else None)
            if h.meta.type == "crypto" and pts:
                prev = pts[0][1] if prev is None else prev
            res[s] = SparkQuote(symbol=s, price=h.meta.price or pts[-1][1], prev_close=prev,
                                trading_start=h.meta.trading_start, trading_end=h.meta.trading_end, points=pts)
        with self.db.tx() as c:
            for s in due:
                sq = res.get(s)
                if sq is None or sq.price is None:
                    c.execute(
                        "INSERT INTO quotes(symbol, fetched_at, last_error) VALUES(?,?,?) "
                        "ON CONFLICT(symbol) DO UPDATE SET last_error=excluded.last_error",
                        (s, 0, "no quote from source"),
                    )
                    continue
                c.execute(
                    """INSERT OR REPLACE INTO quotes(symbol, price, prev_close, market_time, trading_start, trading_end,
                         spark_json, fetched_at, last_error) VALUES(?,?,?,?,?,?,?,?,NULL)""",
                    (
                        s,
                        sq.price,
                        sq.prev_close,
                        sq.points[-1][0] if sq.points else None,
                        sq.trading_start,
                        sq.trading_end,
                        json.dumps([[p[0], round(p[1], 6)] for p in sq.points]),
                        t,
                    ),
                )
        return len(due)

    def quote(self, symbol: str, with_spark: bool = True) -> dict:
        inst = self.instrument(symbol) or {}
        q = self.db.one("SELECT * FROM quotes WHERE symbol=?", (symbol,))
        meta = inst.get("meta") or {}
        price = q["price"] if q and q["price"] is not None else meta.get("price")
        prev = q["prev_close"] if q and q["prev_close"] is not None else meta.get("prev_close")
        if price is None:
            r = self.db.one(
                "SELECT close FROM bars WHERE symbol=? AND interval='1d' ORDER BY ts DESC LIMIT 2", (symbol,)
            )
            price = r["close"] if r else None
        change = (price - prev) if (price is not None and prev) else None
        pct = (change / prev * 100) if (change is not None and prev) else None
        state = self.market_state(symbol, inst or None)
        fetched = q["fetched_at"] if q else None
        market_time = q["market_time"] if q and q["market_time"] else meta.get("market_time")
        delay_min = None
        if state == "open" and market_time:
            lag = now() - (market_time + 300)  # spark points are 5-minute bar starts
            if lag > 10 * 60:
                delay_min = int(lag // 60)
        stale = False
        if q is None or not fetched:
            stale = True
        else:
            ttl = self.settings.quote_interval if state == "open" else self.settings.quote_interval_closed
            stale = bool(q["last_error"]) or (now() - fetched) > 3 * ttl + 60
        out = {
            "symbol": symbol,
            "name": inst.get("name"),
            "short_name": inst.get("short_name"),
            "exchange": inst.get("exchange_name") or inst.get("exchange"),
            "currency": inst.get("currency"),
            "type": inst.get("type"),
            "price_hint": inst.get("price_hint"),
            "price": price,
            "prev_close": prev,
            "change": change,
            "change_pct": pct,
            "market_state": state,
            "market_time": market_time,
            "fetched_at": fetched,
            "delay_min": delay_min,
            "stale": stale,
            "error": q["last_error"] if q else None,
        }
        if with_spark:
            pts = json.loads(q["spark_json"]) if q and q["spark_json"] else []
            out["spark"] = [p[1] for p in pts]
        return out

    # ------------------------------------------------------------ key statistics
    def stats(self, symbol: str) -> dict:
        inst = self.ensure_instrument(symbol)
        try:
            self.refresh_series(symbol, "1d")
        except SourceError:
            pass  # stats from whatever is cached
        inst = self.instrument(symbol) or inst
        meta = inst.get("meta") or {}
        daily = self.load_frame(symbol, "1d")
        q = self.quote(symbol, with_spark=False)
        out: Dict[str, Optional[float]] = {}
        price = q["price"]
        out["prev_close"] = q["prev_close"]
        # current session from 5m bars if we have them, else the last daily bar
        intraday = self.load_frame(symbol, "5m", since_ts=now() - 5 * DAY)
        if not intraday.empty:
            last_date = int(intraday.index[-1]) // DAY
            sess = intraday[(intraday.index.values // DAY) == last_date]
            out["open"] = float(sess["o"].iloc[0])
            out["day_high"] = float(sess["h"].max())
            out["day_low"] = float(sess["l"].min())
            vol = float(sess["v"].fillna(0).sum())
            out["volume"] = vol if vol > 0 else None
        elif not daily.empty:
            last = daily.iloc[-1]
            out.update(open=last["o"], day_high=last["h"], day_low=last["l"], volume=last["v"] or None)
        if meta.get("day_high") is not None and meta.get("day_volume"):
            # chart meta is authoritative for the regular session when fresh
            out["day_high"] = max(out.get("day_high") or 0, meta["day_high"]) if out.get("day_high") else meta["day_high"]
            if meta.get("day_low") is not None:
                out["day_low"] = min(out.get("day_low") or meta["day_low"], meta["day_low"])
            out["volume"] = meta["day_volume"]
        if not daily.empty:
            closes = daily["c"]
            vols = daily["v"].replace(0, np.nan).dropna()
            if len(vols) >= 10:
                out["avg_volume"] = float(vols.iloc[-63:].mean())
            last_t = int(daily.index[-1])
            yr = daily[daily.index.values >= last_t - 365 * DAY]
            out["high_52w"] = float(yr["h"].max())
            out["low_52w"] = float(yr["l"].min())
            ref = price if price is not None else float(closes.iloc[-1])
            out["from_high_52w_pct"] = (ref / out["high_52w"] - 1) * 100 if out["high_52w"] else None
            if len(closes) >= 50:
                out["sma50"] = float(closes.iloc[-50:].mean())
            if len(closes) >= 200:
                out["sma200"] = float(closes.iloc[-200:].mean())
            out["all_time_high"] = float(daily["h"].max())
            divs = self.db.query(
                "SELECT amount FROM events WHERE symbol=? AND type='div' AND ts>=?", (symbol, last_t - 365 * DAY)
            )
            if divs and ref and inst.get("type") in ("stock", "etf", "fund"):
                out["dividend_ttm"] = float(sum(r["amount"] for r in divs))
                out["dividend_yield_pct"] = out["dividend_ttm"] / ref * 100
        fund = None
        try:
            fund = self.source.fundamentals(symbol)
        except SourceError:
            fund = None
        if fund:
            for k in ("market_cap", "pe", "forward_pe", "eps", "beta"):
                if fund.get(k) is not None:
                    out[k] = fund[k]
        clean = {}
        for k, v in out.items():
            if v is None:
                continue
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv):
                clean[k] = fv
        return clean


def resample(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    if df.empty:
        return df
    dti = pd.to_datetime(df.index.values, unit="s")
    if interval == "1wk":
        key = (dti - pd.to_timedelta(dti.weekday, unit="D")).normalize()
    else:
        key = dti.to_period("M").to_timestamp()
    g = df.groupby(key.values)
    out = pd.DataFrame(
        {
            "t": g.apply(lambda x: x.index[0]),
            "o": g["o"].first(),
            "h": g["h"].max(),
            "l": g["l"].min(),
            "c": g["c"].last(),
            "ac": g["ac"].last(),
            "v": g["v"].sum(min_count=1),
        }
    )
    out = out.set_index("t")
    out.index = out.index.astype(np.int64)
    out.index.name = "t"
    return out


def frame_to_bars(df: pd.DataFrame) -> List[dict]:
    res = []
    for t, o, h, l, c, v in zip(df.index.values, df["o"].values, df["h"].values, df["l"].values, df["c"].values, df["v"].values):
        res.append({"t": int(t), "o": _r(o), "h": _r(h), "l": _r(l), "c": _r(c), "v": None if v != v else float(v)})
    return res


def _r(x) -> Optional[float]:
    if x is None or x != x:
        return None
    return float(x)
