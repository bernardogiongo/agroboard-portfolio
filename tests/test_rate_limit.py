"""Rate limit: 5/min em /login."""

import pytest


def test_login_rate_limited_after_5(client):
    client.get("/login")
    csrf = client.cookies.get("csrf-token")
    last = None
    for _ in range(7):
        last = client.post(
            "/login",
            data={"email": "x@y.z", "password": "wrong", "next": "/", "_csrf": csrf},
        )
    assert last.status_code == 429
    assert "Muitas tentativas" in last.json().get("detail", "")
