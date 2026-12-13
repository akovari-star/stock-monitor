"""Polite HTTP client: rate limiting, bounded concurrency, retry with exponential backoff,
and a global cool-down after the remote side signals throttling (HTTP 429)."""
from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any, Dict, Optional

import httpx

from .base import RateLimited, SourceError, SymbolNotFound

log = logging.getLogger(__name__)


class TokenBucket:
    def __init__(self, rate: float, burst: int = 4):
        self.rate = rate
        self.capacity = max(1, burst)
        self.tokens = float(self.capacity)
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate
            time.sleep(wait)


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        rate_per_sec: float = 2.0,
        max_concurrency: int = 4,
        timeout: float = 15.0,
        max_retries: int = 4,
        base_backoff: float = 1.0,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "application/json, text/xml;q=0.9, */*;q=0.5"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self.bucket = TokenBucket(rate_per_sec, burst=max(2, int(rate_per_sec * 2)))
        self.sem = threading.BoundedSemaphore(max_concurrency)
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self._cooldown_until = 0.0
        self._lock = threading.Lock()
        self.stats = {"requests": 0, "errors": 0, "throttled": 0}

    @property
    def cooling_down(self) -> bool:
        return time.monotonic() < self._cooldown_until

    def _cooldown(self, seconds: float) -> None:
        with self._lock:
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + seconds)

    def get(self, url: str, params: Optional[Dict[str, Any]] = None, expect: str = "json") -> Any:
        attempt = 0
        while True:
            remaining = self._cooldown_until - time.monotonic()
            if remaining > 0:
                if remaining > 30:
                    raise RateLimited(f"source cooling down for {int(remaining)}s")
                time.sleep(remaining)
            self.bucket.acquire()
            try:
                with self.sem:
                    self.stats["requests"] += 1
                    resp = self.client.get(url, params=params)
            except httpx.HTTPError as exc:
                self.stats["errors"] += 1
                if attempt >= self.max_retries:
                    raise SourceError(f"network error: {exc}") from exc
                self._sleep_backoff(attempt, url, str(exc))
                attempt += 1
                continue

            if resp.status_code == 404:
                raise SymbolNotFound(_error_text(resp))
            if resp.status_code == 429:
                self.stats["throttled"] += 1
                retry_after = _retry_after(resp) or (self.base_backoff * (2 ** (attempt + 2)))
                self._cooldown(min(retry_after, 300))
                if attempt >= self.max_retries:
                    raise RateLimited("HTTP 429 from source")
                attempt += 1
                continue
            if resp.status_code >= 500 or resp.status_code in (408,):
                self.stats["errors"] += 1
                if attempt >= self.max_retries:
                    raise SourceError(f"HTTP {resp.status_code}")
                self._sleep_backoff(attempt, url, f"HTTP {resp.status_code}")
                attempt += 1
                continue
            if resp.status_code >= 400:
                self.stats["errors"] += 1
                raise SourceError(f"HTTP {resp.status_code}: {_error_text(resp)}")
            if expect == "json":
                try:
                    return resp.json()
                except ValueError as exc:
                    raise SourceError("invalid JSON from source") from exc
            return resp.text

    def _sleep_backoff(self, attempt: int, url: str, reason: str) -> None:
        delay = min(30.0, self.base_backoff * (2**attempt)) * (0.5 + random.random() / 2)
        log.warning("retrying request", extra={"url": url, "reason": reason, "delay": round(delay, 2)})
        time.sleep(delay)

    def close(self) -> None:
        self.client.close()


def _retry_after(resp: httpx.Response) -> Optional[float]:
    v = resp.headers.get("Retry-After")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _error_text(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        err = (data.get("chart") or data.get("finance") or {}).get("error") or {}
        return err.get("description") or err.get("code") or resp.text[:200]
    except Exception:
        return resp.text[:200]
