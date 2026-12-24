from tests.conftest import PASSWORD, make_platform_admin, register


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


def test_platform_admin_lists_and_searches_users(client):
    admin = make_platform_admin(client)
    other = register(client, "CARRIER")
    r = admin.get("/api/v1/admin/users")  # no search term: used to fail with an untyped NULL parameter
    assert r.status_code == 200, r.text
    assert {admin.email, other.email} <= {u["email"] for u in r.json()}
    r = admin.get("/api/v1/admin/users", params={"q": other.email.upper()})
    assert [u["email"] for u in r.json()] == [other.email]
    assert other.get("/api/v1/admin/users").status_code == 403
