"""Scenario 3: freight marketplace (publish -> quotations -> compare -> accept -> booking; other offers closed)."""
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import approve, make_vehicle, make_world, register, shipment_body


def _carrier(client, name, city="Karachi", vehicle=True):
    c = register(client, "CARRIER", name=name, city=city)
    approve(c.org_id)
    if vehicle:
        make_vehicle(c, code="TRK-900")
    return c


def test_full_marketplace_flow(client):
    w = make_world(client)
    shipper, carrier = w["shipper"], w["carrier"]
    other = _carrier(client, "Sindh Haulage")
    far = _carrier(client, "Khyber Movers", city="Peshawar")  # service area does not cover Karachi pickup
    s = shipper.post("/api/v1/shipments", shipment_body()).json()
    assert s["status"] == "DRAFT" and float(s["route_distance_km"]) > 1000
    fr = shipper.post("/api/v1/freight-requests", {"shipment_id": s["id"]}).json()
    assert fr["eligible_carrier_count"] == 2
    # eligible carriers were notified in-app; the far carrier was not
    assert any("New freight" in n["title"] for n in carrier.get("/api/v1/notifications").json()["items"])
    assert not any("New freight" in n["title"] for n in far.get("/api/v1/notifications").json()["items"])
    assert carrier.get("/api/v1/freight-requests", params={"eligible_only": True}).json()["total"] == 1
    assert far.get("/api/v1/freight-requests", params={"eligible_only": True}).json()["total"] == 0

    o1 = carrier.post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 240000, "vehicle_category": "HEAVY_TRUCK"}).json()
    o2 = other.post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 235000, "vehicle_category": "HEAVY_TRUCK"}).json()
    assert shipper.get(f"/api/v1/shipments/{s['id']}").json()["status"] == "QUOTATION_PENDING"

    # carriers never see competitors' prices or the shipper's budget
    view = carrier.get(f"/api/v1/freight-requests/{fr['id']}").json()
    assert view["my_offer"]["amount"] == "240000.00" and view["lowest_offer"] is None and view["budget_amount"] is None
    assert view.get("offers") is None

    # shipper compares, counters the higher one, carrier revises
    cmp = shipper.get(f"/api/v1/freight-requests/{fr['id']}").json()
    assert [o["amount"] for o in cmp["offers"]] == ["235000.00", "240000.00"] and cmp["offers"][0]["is_lowest"]
    assert shipper.post(f"/api/v1/offers/{o1['id']}/counter", {"counter_amount": 225000}).json()["status"] == "COUNTERED"
    rev = carrier.post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 228000, "vehicle_category": "HEAVY_TRUCK"}).json()
    assert rev["id"] == o1["id"] and rev["revision"] == 2 and [h["kind"] for h in rev["history"]] == ["SUBMITTED", "COUNTERED", "REVISED"]

    # accept with idempotency key: retry returns the same booking
    h = {"Idempotency-Key": "accept-1"}
    a1 = shipper.post(f"/api/v1/offers/{o1['id']}/accept", headers=h)
    a2 = shipper.post(f"/api/v1/offers/{o1['id']}/accept", headers=h)
    assert a1.status_code == 200 and a2.status_code == 200 and a2.headers.get("Idempotency-Replayed") == "true"
    assert a1.json()["booking"]["id"] == a2.json()["booking"]["id"]
    assert a1.json()["shipment_status"] == "AWAITING_ASSIGNMENT" and a1.json()["rejected_offer_ids"] == [o2["id"]]
    sh = shipper.get(f"/api/v1/shipments/{s['id']}").json()
    assert sh["carrier_org_id"] == carrier.org_id and sh["agreed_price"] == "228000.00"
    # the losing offer is closed and cannot be accepted
    r = shipper.post(f"/api/v1/offers/{o2['id']}/accept")
    assert r.status_code == 409
    # carrier now sees the shipment; shipper's budget is hidden from it
    cs = carrier.get(f"/api/v1/shipments/{s['id']}").json()
    assert cs["status"] == "AWAITING_ASSIGNMENT" and cs["budget_amount"] is None
    # the shipper became a CRM customer of the carrier (activity history)
    assert any(c["linked_org_id"] == shipper.org_id for c in carrier.get("/api/v1/customers").json())


def test_concurrent_accepts_create_exactly_one_booking(client):
    w = make_world(client)
    other = _carrier(client, "Second Carrier")
    s = w["shipper"].post("/api/v1/shipments", shipment_body()).json()
    fr = w["shipper"].post("/api/v1/freight-requests", {"shipment_id": s["id"]}).json()
    o1 = w["carrier"].post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 200000, "vehicle_category": "HEAVY_TRUCK"}).json()
    o2 = other.post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 210000, "vehicle_category": "HEAVY_TRUCK"}).json()
    with ThreadPoolExecutor(2) as ex:
        results = list(ex.map(lambda o: w["shipper"].post(f"/api/v1/offers/{o['id']}/accept").status_code, [o1, o2]))
    assert sorted(results) == [200, 409]


def test_validation_and_rules(client):
    w = make_world(client)
    shipper, carrier = w["shipper"], w["carrier"]
    # temperature-controlled cargo needs a reefer
    r = shipper.post("/api/v1/shipments", shipment_body(temperature_controlled=True))
    assert r.status_code == 422
    # pending organisations cannot transact
    pending = register(client, "SHIPPER")
    assert pending.post("/api/v1/shipments", shipment_body()).json()["error"]["code"] == "ORGANIZATION_NOT_ACTIVE"
    s = shipper.post("/api/v1/shipments", shipment_body()).json()
    fr = shipper.post("/api/v1/freight-requests", {"shipment_id": s["id"]}).json()
    # incompatible vehicle category
    r = carrier.post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 1000, "vehicle_category": "PICKUP"})
    assert r.json()["error"]["code"] == "VEHICLE_CATEGORY_INCOMPATIBLE"
    # shipper cannot quote on its own request / carriers cannot accept
    o = carrier.post(f"/api/v1/freight-requests/{fr['id']}/offers", {"amount": 1000, "vehicle_category": "HEAVY_TRUCK"}).json()
    assert carrier.post(f"/api/v1/offers/{o['id']}/accept").status_code == 403
    # publishing twice is rejected; cancelling closes the request and its offers
    assert shipper.post("/api/v1/freight-requests", {"shipment_id": s["id"]}).status_code == 409
    assert shipper.post(f"/api/v1/shipments/{s['id']}/cancel", {"reason": "Plans changed"}).json()["status"] == "CANCELLED"
    fr2 = shipper.get(f"/api/v1/freight-requests/{fr['id']}").json()
    assert fr2["status"] == "CANCELLED" and fr2["offers"][0]["status"] == "REJECTED"
