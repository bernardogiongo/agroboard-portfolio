"""Registro de aplicações por talhão/safra."""

H = {"X-CSRF-Token": "test-csrf-token"}


def _user(email="agro@test"):
    from database import db
    with db() as conn:
        return conn.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)",
            (email, "x:y", "Agro"),
        ).lastrowid


def _login(client, uid):
    from auth import create_session_token
    client.cookies.set("agroboard_session", create_session_token(uid, "pytest", "127.0.0.1"))
    client.cookies.set("csrf-token", "test-csrf-token")


def _harvest(uid, area=100.0):
    from database import db
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO crops (id, name) VALUES ('soja','Soja')")
        return conn.execute(
            "INSERT INTO harvests (tenant_id, crop_id, field_name, area_ha, year) VALUES (?,?,?,?,?)",
            (uid, "soja", "Talhão 1", area, 2026),
        ).lastrowid


def _body(hid, **over):
    b = {"harvest_id": hid, "app_date": "2026-11-01", "kind": "fungicida",
         "product": "Fox Xpro", "dose_per_ha": 0.4, "unit": "L", "withdrawal_days": 30}
    b.update(over)
    return b


def test_create_computes_total_and_defaults_to_full_area(client):
    uid = _user(); _login(client, uid); hid = _harvest(uid, 80)
    r = client.post("/api/applications", json=_body(hid), headers=H)
    assert r.status_code == 200
    rows = client.get("/api/applications").json()
    assert len(rows) == 1
    a = rows[0]
    assert a["area_ha"] == 80 and a["total_qty"] == 32.0
    assert a["kind_label"] == "Fungicida" and a["field_name"] == "Talhão 1"
    assert a["safe_harvest_date"] == "2026-12-01"          # 01/11 + 30 dias


def test_partial_area_and_area_cannot_exceed_harvest(client):
    uid = _user(); _login(client, uid); hid = _harvest(uid, 50)
    ok = client.post("/api/applications", json=_body(hid, area_ha=20), headers=H)
    assert ok.status_code == 200
    assert client.get("/api/applications").json()[0]["total_qty"] == 8.0
    bad = client.post("/api/applications", json=_body(hid, area_ha=60), headers=H)
    assert bad.status_code == 400


def test_validation_errors(client):
    uid = _user(); _login(client, uid); hid = _harvest(uid)
    post = lambda **o: client.post("/api/applications", json=_body(hid, **o), headers=H).status_code
    assert post(kind="magia") == 400
    assert post(unit="barril") == 400
    assert post(app_date="01/11/2026") == 400
    assert post(dose_per_ha=0) == 422
    assert post(kind="fertilizante", unit="kg", withdrawal_days=10) == 400   # carência só p/ defensivo
    assert post(kind="fertilizante", unit="kg", withdrawal_days=None) == 200


def test_tenant_isolation(client):
    a = _user("a@t"); b = _user("b@t")
    ha = _harvest(a)
    _login(client, a)
    app_id = client.post("/api/applications", json=_body(ha), headers=H).json()["id"]

    _login(client, b)
    assert client.get("/api/applications").json() == []
    assert client.post("/api/applications", json=_body(ha), headers=H).status_code == 404
    assert client.delete(f"/api/applications/{app_id}", headers=H).status_code == 404
    assert client.get(f"/api/applications/summary?harvest_id={ha}").status_code == 404

    _login(client, a)
    assert client.delete(f"/api/applications/{app_id}", headers=H).status_code == 200
    assert client.get("/api/applications").json() == []


def test_summary_groups_products_and_safe_date(client):
    uid = _user(); _login(client, uid); hid = _harvest(uid, 10)
    client.post("/api/applications", json=_body(hid, app_date="2026-11-01", withdrawal_days=30), headers=H)
    client.post("/api/applications", json=_body(hid, app_date="2026-11-15", withdrawal_days=45), headers=H)
    client.post("/api/applications", json=_body(hid, kind="fertilizante", product="MAP", unit="kg",
                                                dose_per_ha=150, withdrawal_days=None), headers=H)
    s = client.get(f"/api/applications/summary?harvest_id={hid}").json()
    assert s["count"] == 3 and s["last_application"] == "2026-11-15"
    prods = {p["product"]: p for p in s["products"]}
    assert prods["Fox Xpro"]["applications"] == 2 and prods["Fox Xpro"]["total_qty"] == 8.0
    assert prods["MAP"]["total_qty"] == 1500.0
    assert s["safe_harvest_date"] == "2026-12-30"          # 15/11 + 45
