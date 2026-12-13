"""Configuration from environment variables (prefix SM_).

An optional env file (default: ./stockmonitor.env or the path in SM_ENV_FILE)
is read first; real environment variables take precedence.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    v = os.environ.get(name)
    try:
        return int(v) if v not in (None, "") else default
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    v = os.environ.get(name)
    try:
        return float(v) if v not in (None, "") else default
    except ValueError:
        return default


@dataclass
class Settings:
    data_dir: Path
    db_path: Path
    bind: str = "127.0.0.1"
    port: int = 8600
    # auth
    password_hash: str = ""
    auth_disabled: bool = False
    secret_key: str = ""
    cookie_secure: bool = True
    session_days: int = 30
    # market data
    data_source: str = "yahoo"
    quote_interval: int = 60
    quote_interval_closed: int = 900
    max_concurrency: int = 4
    rate_per_sec: float = 2.0
    http_timeout: float = 15.0
    user_agent: str = "Mozilla/5.0 (compatible; StockMonitor/1.0; self-hosted)"
    # alerts / email
    alert_interval: int = 60
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_to: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    # misc
    news_enabled: bool = True
    log_level: str = "INFO"
    log_file: str = ""
    log_json: bool = True
    static_dir: Optional[Path] = None
    background_tasks: bool = True
    trusted_proxies: List[str] = field(default_factory=lambda: ["127.0.0.1", "::1"])
    # set by the macOS desktop launcher: one-time-per-process login token for the embedded window
    desktop_token: str = ""

    @property
    def desktop(self) -> bool:
        return bool(self.desktop_token)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_to and (self.smtp_from or self.smtp_user))


def load_settings() -> Settings:
    env_file = Path(os.environ.get("SM_ENV_FILE", "stockmonitor.env"))
    _load_env_file(env_file)

    data_dir = Path(os.environ.get("SM_DATA_DIR", "./data")).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(os.environ.get("SM_DB_PATH", str(data_dir / "stockmonitor.db"))).expanduser().resolve()

    secret = os.environ.get("SM_SECRET_KEY", "")
    if not secret:
        # Persist a generated key in the data dir so sessions survive restarts.
        key_file = data_dir / ".secret_key"
        if key_file.is_file():
            secret = key_file.read_text().strip()
        else:
            secret = secrets.token_urlsafe(48)
            key_file.write_text(secret)
            try:
                key_file.chmod(0o600)
            except OSError:
                pass

    static_env = os.environ.get("SM_STATIC_DIR", "")
    static_dir: Optional[Path] = None
    if static_env:
        static_dir = Path(static_env).expanduser().resolve()
    else:
        guess = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
        if guess.is_dir():
            static_dir = guess

    proxies = os.environ.get("SM_TRUSTED_PROXIES", "127.0.0.1,::1")

    return Settings(
        data_dir=data_dir,
        db_path=db_path,
        bind=os.environ.get("SM_BIND", "127.0.0.1"),
        port=_int("SM_PORT", 8600),
        password_hash=os.environ.get("SM_PASSWORD_HASH", ""),
        auth_disabled=_bool("SM_AUTH_DISABLED", False),
        secret_key=secret,
        cookie_secure=_bool("SM_COOKIE_SECURE", True),
        session_days=_int("SM_SESSION_DAYS", 30),
        data_source=os.environ.get("SM_DATA_SOURCE", "yahoo"),
        quote_interval=max(15, _int("SM_QUOTE_INTERVAL", 60)),
        quote_interval_closed=max(60, _int("SM_QUOTE_INTERVAL_CLOSED", 900)),
        max_concurrency=max(1, _int("SM_MAX_CONCURRENCY", 4)),
        rate_per_sec=max(0.1, _float("SM_RATE_PER_SEC", 2.0)),
        http_timeout=_float("SM_HTTP_TIMEOUT", 15.0),
        user_agent=os.environ.get("SM_USER_AGENT", Settings.user_agent),
        alert_interval=max(15, _int("SM_ALERT_INTERVAL", 60)),
        smtp_host=os.environ.get("SM_SMTP_HOST", ""),
        smtp_port=_int("SM_SMTP_PORT", 587),
        smtp_user=os.environ.get("SM_SMTP_USER", ""),
        smtp_password=os.environ.get("SM_SMTP_PASSWORD", ""),
        smtp_from=os.environ.get("SM_SMTP_FROM", ""),
        smtp_to=os.environ.get("SM_SMTP_TO", ""),
        smtp_starttls=_bool("SM_SMTP_STARTTLS", True),
        smtp_ssl=_bool("SM_SMTP_SSL", False),
        news_enabled=_bool("SM_NEWS_ENABLED", True),
        log_level=os.environ.get("SM_LOG_LEVEL", "INFO").upper(),
        log_file=os.environ.get("SM_LOG_FILE", ""),
        log_json=_bool("SM_LOG_JSON", True),
        static_dir=static_dir,
        background_tasks=_bool("SM_BACKGROUND_TASKS", True),
        trusted_proxies=[p.strip() for p in proxies.split(",") if p.strip()],
        desktop_token=os.environ.get("SM_DESKTOP_TOKEN", ""),
    )
