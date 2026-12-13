"""Data source registry."""
from __future__ import annotations

from ..config import Settings
from .base import DataSource
from .http import PoliteClient


def create_source(settings: Settings) -> DataSource:
    if settings.data_source == "yahoo":
        from .yahoo import YahooSource

        client = PoliteClient(
            user_agent=settings.user_agent,
            rate_per_sec=settings.rate_per_sec,
            max_concurrency=settings.max_concurrency,
            timeout=settings.http_timeout,
        )
        return YahooSource(client)
    raise ValueError(f"unknown data source: {settings.data_source}")
