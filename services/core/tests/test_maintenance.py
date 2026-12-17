"""Scenario 4: maintenance threshold -> alert -> work order -> vehicle unavailable -> completion -> expenses."""
from datetime import timedelta

from tests.conftest import make_vehicle, make_world, now


def test_maintenance_alert_work_order_lifecycle(client):
    w = make_world(client)
    c, vid = w["carrier"], w["vehicle"]["id"]
    # oil change every 10,000 km, last done 9,500 km ago -> due soon (threshold 1,000 km)
    c.post(f"/api/v1/maintenance/vehicles/{vid}/schedules", {"service_type": "OIL_CHANGE", "interval_km": 10000,
                                                            "last_service_km": 110500})
    assert c.get("/api/v1/maintenance/schedules").json()[0]["state"] == "DUE_SOON"
    assert c.post("/api/v1/maintenance/alerts/evaluate").json()["alerts_raised"] >= 1
    assert c.post("/api/v1/maintenance/alerts/evaluate").json()["alerts_raised"] == 0  # deduplicated
    alert = [a for a in c.get("/api/v1/maintenance/alerts").json() if a["kind"] == "SERVICE_DUE"][0]
    sched = c.get("/api/v1/maintenance/schedules").json()[0]
    wo = c.post("/api/v1/maintenance/orders", {"vehicle_id": vid, "kind": "PREVENTIVE", "description": "Oil and filter change",
                                               "schedule_id": sched["id"], "alert_id": alert["id"], "workshop_name": "Shah Motors"}).json()
    assert c.get(f"/api/v1/vehicles/{vid}").json()["status"] == "MAINTENANCE"
    c.post(f"/api/v1/maintenance/orders/{wo['id']}/items", {"kind": "PART", "description": "Engine oil 15W-40", "quantity": 20, "unit_cost": 1100})
    c.post(f"/api/v1/maintenance/orders/{wo['id']}/items", {"kind": "LABOUR", "description": "Service labour", "unit_cost": 3000})
    c.post(f"/api/v1/maintenance/orders/{wo['id']}/start")
    done = c.post(f"/api/v1/maintenance/orders/{wo['id']}/complete", {"odometer_km": 120050}).json()
    assert done["status"] == "COMPLETED" and done["total_amount"] == "25000.00"
    assert c.get(f"/api/v1/vehicles/{vid}").json()["status"] == "AVAILABLE"
    assert c.get("/api/v1/maintenance/schedules").json()[0]["state"] == "OK"
    assert not [a for a in c.get("/api/v1/maintenance/alerts").json() if a["kind"] == "SERVICE_DUE"]
    bal = {a["code"]: a["balance"] for a in c.get("/api/v1/finance/ledger").json()["accounts"]}
    assert bal["MAINTENANCE_EXPENSE"] == "25000.00"


def test_fuel_efficiency_and_anomaly(client):
    w = make_world(client)
    c, vid = w["carrier"], w["vehicle"]["id"]
    t = now() - timedelta(days=10)
    fills = [(120000, 200), (120800, 200), (121600, 200), (122400, 200), (122800, 200)]  # last: 2 km/L vs 4 km/L avg
    for i, (odo, litres) in enumerate(fills):
        r = c.post("/api/v1/maintenance/fuel", {"vehicle_id": vid, "filled_at": (t + timedelta(days=i)).isoformat(),
                                                "litres": litres, "price_per_litre": 285.5, "odometer_km": odo})
        assert r.status_code == 201, r.text
    recs = c.get("/api/v1/maintenance/fuel", params={"vehicle_id": vid}).json()
    assert recs[0]["km_per_litre"] == "2.00" and recs[0]["is_anomaly"] is True and recs[1]["km_per_litre"] == "4.00"
    assert any(a["kind"] == "FUEL_ANOMALY" for a in c.get("/api/v1/maintenance/alerts").json())
    # odometer must increase; tank capacity respected
    assert c.post("/api/v1/maintenance/fuel", {"vehicle_id": vid, "filled_at": now().isoformat(), "litres": 50,
                                               "price_per_litre": 280, "odometer_km": 100}).json()["error"]["code"] == "ODOMETER_DECREASE"
    assert c.post("/api/v1/maintenance/fuel", {"vehicle_id": vid, "filled_at": now().isoformat(), "litres": 900,
                                               "price_per_litre": 280, "odometer_km": 130000}).json()["error"]["code"] == "FUEL_EXCEEDS_TANK"


def test_expiring_documents_raise_alerts(client):
    w = make_world(client)
    make_vehicle(w["carrier"], code="TRK-OLD", insurance_expiry=(now() + timedelta(days=5)).date().isoformat())
    w["carrier"].post("/api/v1/maintenance/alerts/evaluate")
    kinds = [a["kind"] for a in w["carrier"].get("/api/v1/maintenance/alerts").json()]
    assert "DOCUMENT_EXPIRING" in kinds
