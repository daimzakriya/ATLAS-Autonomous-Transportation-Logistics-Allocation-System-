"""Security: one organisation must never read or modify another organisation's records."""
import pytest

from tests.conftest import add_member, api_key, assign, book_shipment, make_world, register


@pytest.fixture
def two(client):
    a = make_world(client)
    b = make_world(client)
    s = book_shipment(a)
    t = assign(a, s["id"]).json()
    inc = a["carrier"].post("/api/v1/incidents", {"category": "TIRE_PUNCTURE", "vehicle_id": a["vehicle"]["id"],
                                                  "location": {"lat": 25.0, "lon": 67.5}}).json()
    return a, b, s, t, inc


def test_cross_tenant_reads_return_404(two):
    a, b, s, t, inc = two
    intruder = b["carrier"]
    for url in [f"/api/v1/shipments/{s['id']}", f"/api/v1/shipments/{s['id']}/timeline",
                f"/api/v1/shipments/{s['id']}/documents", f"/api/v1/vehicles/{a['vehicle']['id']}",
                f"/api/v1/drivers/{a['driver']['id']}", f"/api/v1/trips/{t['id']}", f"/api/v1/incidents/{inc['id']}",
                f"/api/v1/tracking/vehicles/{a['vehicle']['id']}", f"/api/v1/tracking/vehicles/{a['vehicle']['id']}/history",
                f"/api/v1/maintenance/vehicles/{a['vehicle']['id']}"]:
        r = intruder.get(url)
        assert r.status_code == 404, (url, r.status_code, r.text)
    # the other shipper cannot see shipments either
    assert b["shipper"].get(f"/api/v1/shipments/{s['id']}").status_code == 404
    # lists are scoped
    assert all(x["id"] != s["id"] for x in intruder.get("/api/v1/shipments").json()["items"])
    assert all(v["id"] != a["vehicle"]["id"] for v in intruder.get("/api/v1/vehicles").json())
    assert all(v["vehicle_id"] != a["vehicle"]["id"] for v in intruder.get("/api/v1/tracking/vehicles").json())
    assert intruder.get("/api/v1/incidents").json() == [] or all(i["id"] != inc["id"] for i in intruder.get("/api/v1/incidents").json())
    assert all(x["id"] != t["id"] for x in intruder.get("/api/v1/trips").json())


def test_cross_tenant_writes_are_rejected(two, client):
    a, b, s, t, inc = two
    x = b["carrier"]
    assert x.post(f"/api/v1/shipments/{s['id']}/cancel", {"reason": "sabotage"}).status_code == 404
    assert x.post(f"/api/v1/shipments/{s['id']}/transition", {"to_status": "IN_TRANSIT"}).status_code == 404
    assert x.post(f"/api/v1/trips/{t['id']}/cancel", {"reason": "sabotage"}).status_code == 404
    assert x.patch(f"/api/v1/vehicles/{a['vehicle']['id']}", {"notes": "hacked"}).status_code == 404
    assert x.post(f"/api/v1/vehicles/{a['vehicle']['id']}/status", {"status": "OUT_OF_SERVICE", "reason": "sabotage"}).status_code == 404
    assert x.post(f"/api/v1/incidents/{inc['id']}/resolve", {"resolution": "OTHER"}).status_code == 404
    # assigning someone else's truck/driver to my own booked shipment
    mine = book_shipment(b)
    r = x.post("/api/v1/trips", {"shipment_id": mine["id"], "vehicle_id": a["vehicle"]["id"], "driver_id": a["driver"]["id"],
                                  "planned_start_at": "2030-01-01T00:00:00Z", "planned_pickup_at": "2030-01-01T01:00:00Z",
                                  "planned_delivery_at": "2030-01-02T00:00:00Z"})
    assert r.status_code == 404
    # GPS for someone else's truck via my own API key is rejected
    r = client.post("/api/v1/tracking/locations", headers={"X-API-Key": api_key(x)}, json={"points": [
        {"vehicle_id": a["vehicle"]["id"], "lat": 25, "lon": 67, "recorded_at": "2026-12-16T00:00:00Z", "source": "SIMULATED"}]})
    assert r.json()["accepted"] == 0


def test_role_permissions_are_enforced_server_side(client):
    w = make_world(client)
    driver = w["driver_actor"]
    for method, url, body in [("post", "/api/v1/vehicles", {}), ("get", "/api/v1/customers", None),
                              ("get", "/api/v1/invoices", None), ("post", "/api/v1/organizations/me/invitations",
                                                                   {"email": "x@roados-test.pk", "roles": ["DRIVER"]}),
                              ("get", "/api/v1/admin/organizations", None), ("get", "/api/v1/analytics/dashboard", None)]:
        r = getattr(driver, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code in (403, 422), (url, r.status_code)
        if r.status_code == 422:
            assert method == "post"
    # dispatcher can dispatch but cannot manage fleet or finance
    disp = add_member(client, w["carrier"], ["DISPATCHER"])
    assert disp.get("/api/v1/vehicles").status_code == 200
    assert disp.post("/api/v1/vehicles", {"fleet_code": "X-1"}).status_code in (403, 422)
    assert disp.get("/api/v1/finance/summary").status_code == 403
    # members can see colleagues but cannot escalate themselves to owner
    members = disp.get("/api/v1/organizations/me/members").json()
    mine = [m for m in members if m["user_id"] == disp.user_id][0]
    r = disp.patch(f"/api/v1/organizations/me/members/{mine['id']}", {"roles": ["ORG_OWNER"]})
    assert r.status_code == 403
    assert disp.get("/api/v1/auth/me").json()["roles"] == ["DISPATCHER"]


def test_invalid_and_forged_tokens(client):
    a = register(client, "SHIPPER")
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.def.ghi"}).json()["error"]["code"] == "TOKEN_INVALID"
    import jwt

    forged = jwt.encode({"sub": a.user_id, "sid": a.user_id, "iss": "roados", "iat": 0, "exp": 9999999999, "typ": "access"},
                        "wrong-secret-wrong-secret-wrong-secret", algorithm="HS256")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    # logout revokes the session behind the access token
    a.post("/api/v1/auth/logout")
    assert a.get("/api/v1/auth/me").json()["error"]["code"] == "SESSION_REVOKED"
    assert client.get("/api/v1/vehicles", headers={"X-API-Key": "rdk_invalid"}).status_code == 401


def test_invalid_upload_rejected(client):
    w = make_world(client)
    s = book_shipment(w)
    r = w["shipper"].post(f"/api/v1/shipments/{s['id']}/documents", data={"doc_type": "PACKING_LIST"},
                          files={"file": ("evil.pdf", b"#!/bin/sh\nrm -rf /", "application/pdf")})
    assert r.json()["error"]["code"] == "UPLOAD_TYPE_NOT_ALLOWED"
    ok = w["shipper"].post(f"/api/v1/shipments/{s['id']}/documents", data={"doc_type": "PACKING_LIST"},
                           files={"file": ("list.pdf", b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", "application/pdf")})
    assert ok.status_code == 201, ok.text
    assert w["carrier"].get(f"/api/v1/shipments/{s['id']}/documents/{ok.json()['id']}/url").status_code == 200
    assert make_world(client)["carrier"].get(f"/api/v1/shipments/{s['id']}/documents/{ok.json()['id']}/url").status_code == 404
