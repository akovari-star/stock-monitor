from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import FakeSource  # noqa: E402
from stockmonitor.auth import hash_password  # noqa: E402
from stockmonitor.config import Settings  # noqa: E402

PASSWORD = "correct horse battery"
HEADERS = {"X-Requested-With": "StockMonitor"}


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        password_hash=hash_password(PASSWORD, iterations=1000),
        secret_key="test",
        cookie_secure=False,
        background_tasks=False,
        log_json=False,
        log_level="WARNING",
        quote_interval=60,
        quote_interval_closed=900,
    )


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def client(settings, source):
    from fastapi.testclient import TestClient

    from stockmonitor.app import create_app

    app = create_app(settings, source)
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"password": PASSWORD}, headers=HEADERS)
        assert r.status_code == 200
        c.headers.update(HEADERS)
        yield c


@pytest.fixture
def md(settings, source):
    from stockmonitor.db import Database
    from stockmonitor.marketdata import MarketData

    db = Database(settings.db_path)
    yield MarketData(db, source, settings)
    db.close()
