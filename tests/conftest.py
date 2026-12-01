"""Pytest fixtures — DB isolada por teste, env seguro, TestClient."""

import os
import secrets
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    """Cada teste: SECRET_KEY forte, ENV=development, DB temp, sem scheduler."""
    monkeypatch.setenv("SECRET_KEY", secrets.token_hex(32))
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("ENABLE_SCHEDULER", "0")
    monkeypatch.setenv("DEMO_SEED", "0")

    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_file))

    for mod in [m for m in list(sys.modules)
                if m == "routers" or m == "services"
                or m.startswith("routers.") or m.startswith("services.")
                or m in {"auth", "database", "main"}]:
        sys.modules.pop(mod, None)

    yield


@pytest.fixture
def app(_isolated_env):
    from main import app as fastapi_app
    from database import init_db
    init_db()
    return fastapi_app


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db_conn():
    from database import db
    return db
