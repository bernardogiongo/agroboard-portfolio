"""Sessões SID em DB, logout, expiração."""

import pytest


def test_secret_key_weak_raises():
    import importlib
    import os
    import sys
    sys.modules.pop("auth", None)
    os.environ["SECRET_KEY"] = "agroboard-dev-secret"
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        importlib.import_module("auth")


def test_secret_key_short_raises():
    import importlib
    import os
    import sys
    sys.modules.pop("auth", None)
    os.environ["SECRET_KEY"] = "tooshort"
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        importlib.import_module("auth")


def test_create_and_read_session(app):
    from auth import create_session_token, get_user_id_from_token
    from database import db

    with db() as conn:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)",
            ("u@test", "x:y", "Test"),
        )
        uid = cur.lastrowid

    token = create_session_token(uid, "pytest-ua", "127.0.0.1")
    assert len(token) >= 16
    assert get_user_id_from_token(token) == uid


def test_invalid_token_returns_none(app):
    from auth import get_user_id_from_token
    assert get_user_id_from_token("nonexistent-token") is None
    assert get_user_id_from_token("") is None


def test_destroy_session(app):
    from auth import create_session_token, destroy_session, get_user_id_from_token
    from database import db

    with db() as conn:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)",
            ("u2@test", "x:y", "T2"),
        )
        uid = cur.lastrowid

    token = create_session_token(uid)
    assert get_user_id_from_token(token) == uid
    destroy_session(token)
    assert get_user_id_from_token(token) is None


def test_demo_seed_and_login(client):
    from seed_demo import seed_if_empty
    from database import db
    assert seed_if_empty() is True
    assert seed_if_empty() is False  # idempotente
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM harvests").fetchone()[0] >= 3
    client.cookies.set("csrf-token", "t")
    r = client.post("/login", data={"email": "demo@agroboard.example", "password": "demo12345", "_csrf": "t"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert client.get("/api/dashboard/summary").status_code == 200
    assert client.get("/api/costs/harvests").status_code == 200
    assert client.get("/api/credit/active").status_code == 200
