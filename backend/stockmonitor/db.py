"""SQLite storage (WAL mode). One connection per thread, schema migrations by version."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, List, Optional

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    symbol          TEXT PRIMARY KEY,
    name            TEXT,
    short_name      TEXT,
    exchange        TEXT,
    exchange_name   TEXT,
    currency        TEXT,
    type            TEXT,
    timezone        TEXT,
    gmtoffset       INTEGER,
    first_trade     INTEGER,
    price_hint      INTEGER,
    trading_start   INTEGER,
    trading_end     INTEGER,
    meta_json       TEXT,
    updated_at      INTEGER NOT NULL DEFAULT 0
);

-- OHLCV bars. open/high/low/close are split-adjusted (as delivered by the source),
-- adjclose is split + dividend adjusted. ts = bar start, unix seconds UTC.
CREATE TABLE IF NOT EXISTS bars (
    symbol   TEXT NOT NULL,
    interval TEXT NOT NULL,
    ts       INTEGER NOT NULL,
    open     REAL,
    high     REAL,
    low      REAL,
    close    REAL,
    adjclose REAL,
    volume   REAL,
    PRIMARY KEY (symbol, interval, ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS series_state (
    symbol      TEXT NOT NULL,
    interval    TEXT NOT NULL,
    first_ts    INTEGER,
    last_ts     INTEGER,
    fetched_at  INTEGER NOT NULL DEFAULT 0,
    full        INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    PRIMARY KEY (symbol, interval)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS events (
    symbol      TEXT NOT NULL,
    type        TEXT NOT NULL,      -- 'div' | 'split'
    ts          INTEGER NOT NULL,
    amount      REAL,               -- dividend amount
    numerator   REAL,               -- split
    denominator REAL,
    PRIMARY KEY (symbol, type, ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS quotes (
    symbol      TEXT PRIMARY KEY,
    price       REAL,
    prev_close  REAL,
    market_time INTEGER,
    trading_start INTEGER,
    trading_end INTEGER,
    spark_json  TEXT,
    fetched_at  INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT
);

CREATE TABLE IF NOT EXISTS watchlists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0,
    sort_mode   TEXT NOT NULL DEFAULT 'custom',
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    watchlist_id INTEGER NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
    symbol       TEXT NOT NULL,
    position     INTEGER NOT NULL DEFAULT 0,
    group_name   TEXT NOT NULL DEFAULT '',
    UNIQUE (watchlist_id, symbol)
);
CREATE INDEX IF NOT EXISTS ix_wl_items_symbol ON watchlist_items(symbol);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drawings (
    id          TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    data        TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_drawings_symbol ON drawings(symbol);

CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol          TEXT NOT NULL,
    kind            TEXT NOT NULL,
    params          TEXT NOT NULL,
    enabled         INTEGER NOT NULL DEFAULT 1,
    notify_app      INTEGER NOT NULL DEFAULT 1,
    notify_browser  INTEGER NOT NULL DEFAULT 1,
    notify_email    INTEGER NOT NULL DEFAULT 0,
    note            TEXT NOT NULL DEFAULT '',
    armed           INTEGER NOT NULL DEFAULT 1,
    last_state      TEXT,
    last_checked_at INTEGER,
    last_triggered_at INTEGER,
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_alerts_symbol ON alerts(symbol);

CREATE TABLE IF NOT EXISTS alert_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id     INTEGER,
    symbol       TEXT NOT NULL,
    message      TEXT NOT NULL,
    value        REAL,
    triggered_at INTEGER NOT NULL,
    read         INTEGER NOT NULL DEFAULT 0,
    emailed      INTEGER NOT NULL DEFAULT 0,
    dedupe_key   TEXT,
    UNIQUE (alert_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS ix_alert_events_time ON alert_events(triggered_at);

CREATE TABLE IF NOT EXISTS news_cache (
    symbol     TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS search_cache (
    query      TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    user_agent TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._all_conns: List[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        self.migrate()

    # -- connections -------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-16000")
        with self._conns_lock:
            self._all_conns.append(conn)
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = self._connect()
            self._local.conn = c
        return c

    def close(self) -> None:
        with self._conns_lock:
            for c in self._all_conns:
                try:
                    c.close()
                except Exception:  # pragma: no cover
                    pass
            self._all_conns.clear()
        self._local = threading.local()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Serialized write transaction (BEGIN IMMEDIATE)."""
        with self._write_lock:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            else:
                c.execute("COMMIT")

    # -- helpers -----------------------------------------------------------
    def query(self, sql: str, params: Any = ()) -> List[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: Any = ()) -> Optional[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchone()

    def execute(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        with self._write_lock:
            return self.conn.execute(sql, params)

    def migrate(self) -> None:
        with self._write_lock:
            c = self.conn
            c.executescript(SCHEMA)
            row = c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            current = int(row[0]) if row else 0
            if current < SCHEMA_VERSION:
                c.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),)
                )
                log.info("database schema at version %s", SCHEMA_VERSION)

    # -- settings ----------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, json.dumps(value)))

    def backup(self, dest: Path) -> None:
        """Online, consistent backup using the SQLite backup API."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(dest))
        try:
            self.conn.backup(target)
        finally:
            target.close()


def now() -> int:
    return int(time.time())
