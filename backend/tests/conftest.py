"""Shared pytest fixtures configuring isolated SQLite DB and FastAPI TestClient."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_TEMP_DIR = tempfile.TemporaryDirectory()
_TEST_DB_PATH = Path(_TEMP_DIR.name) / "test_coreweave.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"
os.environ["AUTONOMOUS_BOOT_ENABLED"] = "true"
os.environ["AUTONOMOUS_TICK_INTERVAL_SEC"] = "30.0"

from backend.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from backend.api.main import create_app  # noqa: E402
from backend.core.database import engine  # noqa: E402


@pytest.fixture(scope="session")
def app_client():
    app = create_app()
    with TestClient(app) as client:
        yield client
    engine.dispose()
    _TEMP_DIR.cleanup()
