from tests.conftest import PASSWORD, register


def test_register_login_me_and_refresh_rotation(client):
    a = register(client, "SHIPPER", name="Acme Textiles")
    me = a.get("/api/v1/auth/me").json()
    assert me["active_org_type"] == "SHIPPER" and "ORG_OWNER" in me["roles"]
    assert me["memberships"][0]["org_status"] == "PENDING_VERIFICATION"
    r = client.post("/api/v1/auth/login", json={"email": a.email, "password": PASSWORD})
    assert r.status_code == 200
    rt = r.json()["refresh_token"]
    r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
    assert r2.status_code == 200
    # reusing the rotated token revokes the chain
    r3 = client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
    assert r3.status_code == 401 and r3.json()["error"]["code"] == "REFRESH_REUSED"
    r4 = client.post("/api/v1/auth/refresh", json={"refresh_token": r2.json()["refresh_token"]})
    assert r4.status_code == 401


def test_wrong_password_and_unauthenticated(client):
    a = register(client, None)
    assert client.post("/api/v1/auth/login", json={"email": a.email, "password": "nope"}).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401


def test_cross_org_header_rejected(client):
    a = register(client, "CARRIER")
    b = register(client, "SHIPPER")
    r = client.get("/api/v1/organizations/me", headers={"Authorization": f"Bearer {a.token}", "X-Org-Id": b.org_id})
    assert r.status_code == 403 and r.json()["error"]["code"] == "NOT_A_MEMBER"
