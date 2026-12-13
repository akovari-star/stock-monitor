"""Deterministic server for the Playwright end-to-end tests.

Uses the in-memory FakeSource (no network), a temporary data directory and a known
password. Usage:  python tests/e2e_server.py [port]
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import uvicorn  # noqa: E402

from fakes import KNOWN, FakeSource  # noqa: E402
from stockmonitor import watchlists  # noqa: E402
from stockmonitor.app import create_app  # noqa: E402
from stockmonitor.auth import hash_password  # noqa: E402
from stockmonitor.config import Settings  # noqa: E402

PASSWORD = "e2e-password"


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8601
    data = Path(tempfile.mkdtemp(prefix="sm-e2e-"))
    watchlists.DEFAULT_SYMBOLS[:] = [s for s in KNOWN if not s.startswith(("USDEUR", "CHFEUR"))]
    settings = Settings(
        data_dir=data, db_path=data / "e2e.db", password_hash=hash_password(PASSWORD, iterations=1000),
        secret_key="e2e", cookie_secure=False, background_tasks=False, log_json=False, log_level="WARNING",
        static_dir=HERE.parent.parent / "frontend" / "dist", news_enabled=True,
    )
    uvicorn.run(create_app(settings, FakeSource()), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
