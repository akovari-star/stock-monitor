"""Per-instrument news headlines with a 15-minute cache."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from typing import List

from .db import Database, now
from .sources.base import DataSource, SourceError

log = logging.getLogger(__name__)
TTL = 15 * 60


class NewsService:
    def __init__(self, db: Database, source: DataSource):
        self.db = db
        self.source = source

    def get(self, symbol: str) -> dict:
        row = self.db.one("SELECT data, fetched_at FROM news_cache WHERE symbol=?", (symbol,))
        if row and now() - row["fetched_at"] < TTL:
            return {"items": json.loads(row["data"]), "fetched_at": row["fetched_at"], "stale": False}
        try:
            items: List[dict] = [asdict(n) for n in self.source.news(symbol)[:20]]
        except SourceError as exc:
            log.warning("news fetch failed", extra={"symbol": symbol, "error": str(exc)})
            if row:
                return {"items": json.loads(row["data"]), "fetched_at": row["fetched_at"], "stale": True}
            return {"items": [], "fetched_at": None, "stale": True}
        self.db.execute(
            "INSERT OR REPLACE INTO news_cache(symbol, data, fetched_at) VALUES(?,?,?)",
            (symbol, json.dumps(items), now()),
        )
        return {"items": items, "fetched_at": now(), "stale": False}
