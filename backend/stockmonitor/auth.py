"""Single-user password authentication with server-side sessions.

* Password stored only as a salted PBKDF2-SHA256 hash (SM_PASSWORD_HASH); create it with
  ``python -m stockmonitor.cli hash-password``.
* Session token: 256-bit random, stored hashed (SHA-256) in SQLite; cookie is
  HttpOnly, SameSite=Strict, Secure (configurable for plain-HTTP local dev).
* CSRF: SameSite=Strict + mutating requests must carry ``X-Requested-With: StockMonitor``.
* Login throttling: max 5 failed attempts / 5 minutes per client IP.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from .db import Database, now

COOKIE = "sm_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "StockMonitor"

_ITER = 600_000  # OWASP 2023 recommendation for PBKDF2-HMAC-SHA256


def hash_password(password: str, salt: Optional[bytes] = None, iterations: int = _ITER) -> str:
    """PBKDF2-HMAC-SHA256 (available in every CPython build, unlike hashlib.scrypt)."""
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256$%d$%s$%s" % (iterations, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, encoded: str) -> bool:
    try:
        parts = encoded.split("$")
        if parts[0] == "pbkdf2_sha256":
            _, it, salt_b64, dk_b64 = parts
            expected = base64.b64decode(dk_b64)
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(it))
            return hmac.compare_digest(dk, expected)
        if parts[0] == "scrypt" and hasattr(hashlib, "scrypt"):
            _, n, r, p, salt_b64, dk_b64 = parts
            expected = base64.b64decode(dk_b64)
            dk = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt_b64), n=int(n), r=int(r),
                                p=int(p), dklen=len(expected))
            return hmac.compare_digest(dk, expected)
        return False
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStore:
    def __init__(self, db: Database, days: int):
        self.db = db
        self.ttl = days * 86400

    def create(self, user_agent: str = "") -> str:
        token = secrets.token_urlsafe(32)
        t = now()
        self.db.execute(
            "INSERT INTO sessions(token_hash, created_at, expires_at, user_agent) VALUES(?,?,?,?)",
            (_token_hash(token), t, t + self.ttl, (user_agent or "")[:200]),
        )
        self.db.execute("DELETE FROM sessions WHERE expires_at<?", (t,))
        return token

    def valid(self, token: Optional[str]) -> bool:
        if not token or len(token) > 100:
            return False
        r = self.db.one("SELECT expires_at FROM sessions WHERE token_hash=?", (_token_hash(token),))
        return bool(r and r["expires_at"] > now())

    def delete(self, token: Optional[str]) -> None:
        if token:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))


class LoginThrottle:
    def __init__(self, max_failures: int = 5, window: int = 300):
        self.max = max_failures
        self.window = window
        self.fail: Dict[str, Deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def blocked(self, ip: str) -> bool:
        with self.lock:
            q = self.fail[ip]
            t = time.monotonic()
            while q and t - q[0] > self.window:
                q.popleft()
            return len(q) >= self.max

    def failure(self, ip: str) -> None:
        with self.lock:
            self.fail[ip].append(time.monotonic())

    def success(self, ip: str) -> None:
        with self.lock:
            self.fail.pop(ip, None)
