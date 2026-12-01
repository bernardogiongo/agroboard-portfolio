"""CRUD de /api/properties — multi-propriedade."""

CSRF = "test-csrf-token"


def _login(client, user_id: int):
    from auth import create_session_token
    sid = create_session_token(user_id, "pytest", "127.0.0.1")
    client.cookies.set("agroboard_session", sid)
    client.cookies.set("csrf-token", CSRF)


_seq = [0]


def _seed_user() -> int:
    from database import db
    _seq[0] += 1
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)",
            (f"owner{_seq[0]}@test", "x:y", "Owner"),
        )
        return cur.lastrowid


def _headers():
    return {"X-CSRF-Token": CSRF}


def test_crud_happy_path(client):
    uid = _seed_user()
    _login(client, uid)

    resp = client.post(
        "/api/properties/",
        json={"name": "Fazenda Boa Vista", "total_ha": 500, "state": "MT", "city": "Sorriso"},
        headers=_headers(),
    )
    assert resp.status_code == 200
    prop_id = resp.json()["id"]

    resp = client.get("/api/properties/")
    assert resp.status_code == 200
    props = resp.json()
    assert len(props) == 1
    assert props[0]["name"] == "Fazenda Boa Vista"

    resp = client.put(
        f"/api/properties/{prop_id}",
        json={"name": "Fazenda Boa Vista II", "total_ha": 600},
        headers=_headers(),
    )
    assert resp.status_code == 200
    assert client.get("/api/properties/").json()[0]["name"] == "Fazenda Boa Vista II"

    resp = client.delete(f"/api/properties/{prop_id}", headers=_headers())
    assert resp.status_code == 200
    assert client.get("/api/properties/").json() == []


def test_scoped_per_tenant(client):
    owner_a = _seed_user()
    owner_b = _seed_user()

    _login(client, owner_a)
    client.post("/api/properties/", json={"name": "A"}, headers=_headers())

    _login(client, owner_b)
    resp = client.get("/api/properties/")
    assert resp.json() == []


def test_update_rejects_other_tenants_property(client):
    owner_a = _seed_user()
    owner_b = _seed_user()

    _login(client, owner_a)
    prop_id = client.post("/api/properties/", json={"name": "A"}, headers=_headers()).json()["id"]

    _login(client, owner_b)
    resp = client.put(f"/api/properties/{prop_id}", json={"name": "Hijack"}, headers=_headers())
    assert resp.status_code == 404
