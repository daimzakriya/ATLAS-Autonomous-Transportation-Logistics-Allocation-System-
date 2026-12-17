"""Scenario 2 / F: breakdown during an active shipment -> roadside recovery -> journey resumes; replacement vehicle."""
from decimal import Decimal

from tests.conftest import (
    api_key,
    approve,
    assign,
    book_shipment,
    make_driver,
    make_vehicle,
    make_world,
    register,
)
from tests.test_tracking import _post, _start_trip


def _provider(client, name="Highway Rescue", lat=25.30, lon=68.10, radius=120, verify=True, admin=None):
    pr = register(client, "ROADSIDE_PROVIDER", name=name, city="Hyderabad")
    approve(pr.org_id)
    r = pr.put("/api/v1/provider/profile", {"base_city": "Hyderabad", "base_location": {"lat": lat, "lon": lon},
                                            "coverage_radius_km": radius, "phone": "+922200000000",
                                            "services": [{"category": "MECHANICAL", "callout_fee": 5000, "per_km_fee": 100},
                                                         {"category": "TOWING", "callout_fee": 15000, "per_km_fee": 300}]})
    assert r.status_code == 200, r.text
    if verify:
        admin.post(f"/api/v1/admin/service-providers/{r.json()['id']}/verify")
    return pr, r.json()


def test_breakdown_to_recovery(client):
    from tests.conftest import make_platform_admin

    admin = make_platform_admin(client)
    w = make_world(client)
    s, trip = _start_trip(w)
    key = api_key(w["carrier"])
    # truck is near Hyderabad on the M-9 when the engine fails
    _post(client, key, [{"vehicle_id": w["vehicle"]["id"], "lat": 25.30, "lon": 68.12, "recorded_at": __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(),
                         "accuracy_m": 10, "source": "SIMULATED"}])
    near, near_profile = _provider(client, admin=admin)
    _provider(client, name="Unverified Mechanics", verify=False, admin=admin)
    _provider(client, name="Far Away Garage", lat=31.5, lon=74.3, admin=admin)

    inc = w["driver_actor"].post("/api/v1/incidents", {"category": "ENGINE_FAILURE", "description": "Engine stalled, smoke",
                                                       "cargo_at_risk": True, "client_id": "offline-123"})
    assert inc.status_code == 201, inc.text
    inc = inc.json()
    assert inc["location_source"] == "LAST_KNOWN" and inc["severity"] in ("MEDIUM", "HIGH") and inc["trip_id"] == trip["id"]
    assert any("cargo at risk" in r for r in inc["priority_reasons"])
    # offline replay returns the same incident
    assert w["driver_actor"].post("/api/v1/incidents", {"category": "ENGINE_FAILURE", "client_id": "offline-123"}).json()["id"] == inc["id"]
    assert w["carrier"].get(f"/api/v1/shipments/{s['id']}").json()["status"] == "INCIDENT_REPORTED"
    assert w["carrier"].get(f"/api/v1/vehicles/{w['vehicle']['id']}").json()["status"] == "BREAKDOWN"
    assert any(e["type"] == "BREAKDOWN" for e in w["carrier"].get("/api/v1/trip-exceptions").json())

    providers = w["carrier"].get(f"/api/v1/incidents/{inc['id']}/providers").json()
    assert [p["name"] for p in providers] == ["Highway Rescue"]  # unverified and out-of-range excluded
    assert Decimal(providers[0]["estimated_cost"]) > 5000
    req = w["carrier"].post(f"/api/v1/incidents/{inc['id']}/roadside-requests",
                            {"service_category": "MECHANICAL", "provider_ids": [providers[0]["provider_id"]]})
    assert req.status_code == 201, req.text
    jobs = near.get("/api/v1/provider/jobs").json()
    assert len(jobs) == 1 and jobs[0]["status"] == "OFFERED" and jobs[0]["request"]["approval_limit"] is None
    job_id = jobs[0]["id"]
    # quote above the carrier's 25,000 PKR limit -> requires dispatcher approval (no automatic approval)
    acc = near.post(f"/api/v1/provider/jobs/{job_id}/accept", {"eta_minutes": 35, "quoted_amount": 30000}).json()
    assert acc["status"] == "AWAITING_APPROVAL"
    assert near.post(f"/api/v1/provider/jobs/{job_id}/progress", {"status": "EN_ROUTE"}).status_code == 409
    assert w["carrier"].post(f"/api/v1/roadside-jobs/{job_id}/approval", {"approve": True}).json()["status"] == "APPROVED"
    for st in ["EN_ROUTE", "ARRIVED", "IN_PROGRESS"]:
        assert near.post(f"/api/v1/provider/jobs/{job_id}/progress", {"status": st}).json()["status"] == st
    # cannot resolve while the job is running
    assert w["carrier"].post(f"/api/v1/incidents/{inc['id']}/resolve", {"resolution": "REPAIRED_ON_SITE"}).status_code == 409
    done = near.post(f"/api/v1/provider/jobs/{job_id}/complete", {
        "work_summary": "Replaced fuel filter and bled injectors", "labour_amount": 12000, "outcome": "REPAIRED",
        "parts": [{"description": "Fuel filter", "quantity": 1, "unit_price": 8000}], "other_amount": 5000,
        "vehicle_operational": True}).json()
    assert done["repair_order"]["total_amount"] == "25000.00" and done["repair_order"]["status"] == "APPROVED"
    # provider invoice + settlement created; ledgers balanced on both sides
    assert near.get("/api/v1/invoices", params={"direction": "issued"}).json()[0]["kind"] == "ROADSIDE_SERVICE"
    assert w["carrier"].get("/api/v1/settlements").json()[0]["amount"] == "25000.00"
    assert near.get("/api/v1/finance/ledger").json()["balanced"] and w["carrier"].get("/api/v1/finance/ledger").json()["balanced"]
    # dispatcher resolves -> vehicle back in transit, shipment resumes, history retained
    res = w["carrier"].post(f"/api/v1/incidents/{inc['id']}/resolve", {"resolution": "REPAIRED_ON_SITE", "note": "Back on the road"})
    assert res.json()["status"] == "RESOLVED"
    assert w["carrier"].get(f"/api/v1/vehicles/{w['vehicle']['id']}").json()["status"] == "IN_TRANSIT"
    assert w["carrier"].get(f"/api/v1/shipments/{s['id']}").json()["status"] == "IN_TRANSIT"
    titles = [e["title"] for e in w["shipper"].get(f"/api/v1/shipments/{s['id']}/timeline").json()]
    assert "Incident reported" in titles and any("Provider arrived on site" in t for t in titles)


def test_breakdown_with_replacement_vehicle(client):
    w = make_world(client)
    s, trip = _start_trip(w)
    spare = make_vehicle(w["carrier"], code="TRK-202")
    d2, d2_actor = make_driver(client, w["carrier"], code="D-202")
    inc = w["carrier"].post("/api/v1/incidents", {"category": "ACCIDENT", "vehicle_id": w["vehicle"]["id"],
                                                  "injuries_reported": True,
                                                  "location": {"lat": 25.9, "lon": 68.4}}).json()
    assert inc["severity"] == "CRITICAL" and inc["escalated"] is True
    # resolving as replacement without a new trip is refused
    assert w["carrier"].post(f"/api/v1/incidents/{inc['id']}/resolve", {"resolution": "REPLACEMENT_VEHICLE"}).status_code == 409
    opts = w["carrier"].get(f"/api/v1/trips/{trip['id']}/reassignment-options").json()
    assert opts["requires_confirmation"] and opts["candidates"][0]["vehicle_id"] == spare["id"]
    new = w["carrier"].post(f"/api/v1/trips/{trip['id']}/reassign", {"vehicle_id": spare["id"], "driver_id": d2["id"],
                                                                      "reason": "Accident - load transfer"})
    assert new.status_code == 201, new.text
    assert w["carrier"].get(f"/api/v1/trips/{trip['id']}").json()["status"] == "CANCELLED"
    r = w["carrier"].post(f"/api/v1/incidents/{inc['id']}/resolve", {"resolution": "REPLACEMENT_VEHICLE"})
    assert r.status_code == 200, r.text
    assert w["carrier"].get(f"/api/v1/shipments/{s['id']}").json()["status"] == "IN_TRANSIT"
    assert w["carrier"].get(f"/api/v1/vehicles/{w['vehicle']['id']}").json()["status"] == "MAINTENANCE"
    wo = w["carrier"].get("/api/v1/maintenance/orders").json()
    assert wo[0]["kind"] == "CORRECTIVE" and wo[0]["incident_id"] == inc["id"]
    # the new driver continues the journey
    nt = new.json()
    d2_actor.post(f"/api/v1/trips/{nt['id']}/accept")
    assert d2_actor.post(f"/api/v1/trips/{nt['id']}/start").json()["status"] == "IN_PROGRESS"
    assert d2_actor.post(f"/api/v1/trips/{nt['id']}/progress", {"status": "ARRIVED_AT_DESTINATION"}).status_code == 200
    assert book_shipment and assign  # imported helpers used by other tests
