"""Background jobs (asyncio tasks; blocking work runs in worker threads).

* quotes:  every SM_QUOTE_INTERVAL seconds refresh quotes of all watchlist symbols.
           Symbols whose market is closed are skipped until SM_QUOTE_INTERVAL_CLOSED.
* daily:   every 30 minutes refresh daily history tails of watchlist symbols
           (one symbol at a time, so the source is not hammered).
* alerts:  every SM_ALERT_INTERVAL seconds evaluate alerts server side.
* cleanup: hourly housekeeping (expired sessions, old alert events, WAL checkpoint).
"""
from __future__ import annotations

import asyncio
import logging
from typing import List

from .alerts import AlertEngine
from .config import Settings
from .db import Database, now
from .marketdata import MarketData
from .sources.base import SourceError, SymbolNotFound

log = logging.getLogger(__name__)


def watchlist_symbols(db: Database) -> List[str]:
    return [r["symbol"] for r in db.query("SELECT DISTINCT symbol FROM watchlist_items ORDER BY symbol")]


class Scheduler:
    def __init__(self, db: Database, md: MarketData, alerts: AlertEngine, settings: Settings):
        self.db = db
        self.md = md
        self.alerts = alerts
        self.settings = settings
        self.tasks: List[asyncio.Task] = []
        self.last_run = {}

    def start(self) -> None:
        loop = asyncio.get_event_loop()
        self.tasks = [
            loop.create_task(self._every("quotes", self.settings.quote_interval, self.job_quotes, delay=1)),
            loop.create_task(self._every("daily", 1800, self.job_daily, delay=20)),
            loop.create_task(self._every("alerts", self.settings.alert_interval, self.alerts.check_all, delay=10)),
            loop.create_task(self._every("cleanup", 3600, self.job_cleanup, delay=60)),
        ]

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        for t in self.tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass

    async def _every(self, name: str, seconds: int, fn, delay: int = 0) -> None:
        await asyncio.sleep(delay)
        while True:
            try:
                await asyncio.to_thread(fn)
                self.last_run[name] = now()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("background job failed", extra={"job": name})
            await asyncio.sleep(seconds)

    def job_quotes(self) -> None:
        syms = watchlist_symbols(self.db)
        if syms:
            n = self.md.refresh_quotes(syms)
            if n:
                log.debug("quotes refreshed", extra={"count": n})
        # make sure every watched symbol has instrument metadata
        missing = [s for s in syms if self.md.instrument(s) is None]
        for s in missing:
            try:
                self.md.ensure_meta(s)
            except (SourceError, SymbolNotFound) as exc:
                log.warning("instrument metadata unavailable", extra={"symbol": s, "error": str(exc)})

    def job_daily(self) -> None:
        for s in watchlist_symbols(self.db):
            try:
                self.md.refresh_series(s, "1d")
            except (SourceError, SymbolNotFound):
                continue

    def job_cleanup(self) -> None:
        t = now()
        self.db.execute("DELETE FROM sessions WHERE expires_at<?", (t,))
        self.db.execute("DELETE FROM alert_events WHERE triggered_at<?", (t - 180 * 86400,))
        self.db.execute("DELETE FROM search_cache WHERE fetched_at<?", (t - 7 * 86400,))
        self.db.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
