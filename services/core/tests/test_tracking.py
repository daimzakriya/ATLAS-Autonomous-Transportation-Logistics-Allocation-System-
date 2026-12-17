"""GPS ingestion, late-point handling (Scenario E), route deviation (Scenario 5), geofences, simulation control."""
from datetime import timedelta

from sqlalchemy import text

from roados.db import session_scope
from tests.conftest import api_key, assign, book_shipment, make_world, now


def _start_trip(w):
    s = book_shipment(w)
    trip = assign(w, s["id"]).json()
    d = w["driver_actor"]
    d.post(f"/api/v1/trips/{trip['id']}/accept")
    d.post(f"/api/v1/trips/{trip['id']}/start")
    for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT"]:
        assert d.post(f"/api/v1/trips/{trip['id']}/progress", {"status": st}).status_code == 200
    return s, w["carrier"].get(f"/api/v1/trips/{trip['id']}").json()


def _post(client, key, pts):
    return client.post("/api/v1/tracking/locations", json={"points": pts}, headers={"X-API-Key": key})


def test_ingestion_validation_latest_position_and_late_points(client):
    w = make_world(client)
    s, trip = _start_trip(w)
    key = api_key(w["carrier"])
    route = trip["routes"][0]["coordinates"]
    vid = w["vehicle"]["id"]
    t0 = now() - timedelta(minutes=5)
    pts = [{"vehicle_id": vid, "lat": route[i][0], "lon": route[i][1], "recorded_at": (t0 + timedelta(seconds=30 * i)).isoformat(),
            "speed_kph": 60, "accuracy_m": 10, "source": "SIMULATED"} for i in range(1, 4)]
    bad = [{"vehicle_id": vid, "lat": 25, "lon": 67, "recorded_at": (now() + timedelta(hours=1)).isoformat(), "source": "SIMULATED"},
           {"vehicle_id": vid, "lat": 25, "lon": 67, "recorded_at": now().isoformat(), "source": "MANUAL_UPDATE"},
           {"vehicle_id": vid, "lat": 25, "lon": 67, "recorded_at": now().isoformat(), "speed_kph": 450, "source": "SIMULATED"}]
    r = _post(client, key, pts + bad).json()
    assert r["accepted"] == 3 and [x["index"] for x in r["rejected"]] == [3, 4, 5]
    latest = w["carrier"].get(f"/api/v1/tracking/vehicles/{vid}").json()["position"]
    assert latest["source"] == "SIMULATED" and abs(latest["lat"] - route[3][0]) < 1e-6
    # Scenario E: an older point arrives late -> stored in history (is_late) but does not move the vehicle back
    late = [{"vehicle_id": vid, "lat": route[0][0], "lon": route[0][1], "recorded_at": (t0 - timedelta(minutes=1)).isoformat(),
             "source": "SIMULATED"}]
    assert _post(client, key, late).json()["late"] == 1
    assert abs(w["carrier"].get(f"/api/v1/tracking/vehicles/{vid}").json()["position"]["lat"] - route[3][0]) < 1e-6
    hist = w["carrier"].get(f"/api/v1/tracking/vehicles/{vid}/history", params={"trip_id": trip["id"]}).json()
    assert len(hist) == 4 and hist[0]["is_late"] is True
    # progress along the planned route is updated
    assert float(w["carrier"].get(f"/api/v1/trips/{trip['id']}").json()["progress_pct"]) > 0
    # an API key of another carrier cannot report this vehicle
    other = make_world(client)
    assert _post(client, api_key(other["carrier"]), pts[:1]).json()["rejected"][0]["reason"].startswith("Unknown vehicle")
    assert w["carrier"].get("/api/v1/tracking/status").json()["simulation_active"] is True


def test_route_deviation_detected_once_and_rerouted(client):
    w = make_world(client)
    s, trip = _start_trip(w)
    key = api_key(w["carrier"])
    vid, route = w["vehicle"]["id"], trip["routes"][0]["coordinates"]
    base = route[5]
    t0 = now() - timedelta(minutes=20)
    # 6 points ~ 5 km off the route over 5 minutes (thresholds: 1500 m and 180 s)
    pts = [{"vehicle_id": vid, "lat": base[0] + 0.045, "lon": base[1] + 0.045,
            "recorded_at": (t0 + timedelta(minutes=i)).isoformat(), "accuracy_m": 15, "source": "SIMULATED"} for i in range(6)]
    # a noisy point with poor accuracy must be ignored by deviation logic
    pts.insert(0, {"vehicle_id": vid, "lat": base[0] + 0.3, "lon": base[1], "recorded_at": (t0 - timedelta(minutes=1)).isoformat(),
                   "accuracy_m": 2000, "source": "SIMULATED"})
    _post(client, key, pts)
    exc = w["carrier"].get("/api/v1/trip-exceptions").json()
    dev = [e for e in exc if e["type"] == "ROUTE_DEVIATION"]
    assert len(dev) == 1 and dev[0]["details"]["distance_from_route_m"] > 1500
    assert any("Route deviation" in n["title"] for n in w["carrier"].get("/api/v1/notifications").json()["items"])
    # more off-route points do not create duplicate exceptions
    _post(client, key, [{**pts[-1], "recorded_at": (t0 + timedelta(minutes=7)).isoformat()}])
    assert len([e for e in w["carrier"].get("/api/v1/trip-exceptions").json() if e["type"] == "ROUTE_DEVIATION"]) == 1
    # dispatcher recalculates the route from the current position -> exception resolved, audit kept
    r = w["carrier"].post(f"/api/v1/trips/{trip['id']}/reroute", {})
    assert r.status_code == 200 and [x for x in r.json()["routes"] if x["is_active"]][0]["summary"].startswith("Re-planned")
    assert not [e for e in w["carrier"].get("/api/v1/trip-exceptions").json() if e["type"] == "ROUTE_DEVIATION"]
    audit = w["carrier"].get("/api/v1/audit-logs", params={"action": "trip.rerouted"}).json()
    assert len(audit) == 1


def test_geofence_entry_and_stationary_detection(client):
    w = make_world(client)
    s, trip = _start_trip(w)
    key = api_key(w["carrier"])
    vid = w["vehicle"]["id"]
    dest = s["delivery_location"]
    t0 = now() - timedelta(minutes=40)
    pts = [{"vehicle_id": vid, "lat": dest["lat"] + 0.0005, "lon": dest["lon"], "recorded_at": (t0 + timedelta(minutes=i * 5)).isoformat(),
            "accuracy_m": 8, "speed_kph": 0, "source": "DEVICE_REPORTED"} for i in range(6)]
    _post(client, key, pts)
    types = {e["type"] for e in w["carrier"].get("/api/v1/trip-exceptions").json()}
    assert "STATIONARY" in types
    with session_scope() as db:
        n = db.execute(text("SELECT count(*) FROM geofence_events WHERE event='ENTER'")).scalar_one()
    assert n == 1


def test_simulation_run_claim_and_plan(client):
    w = make_world(client)
    s, trip = _start_trip(w)
    key = api_key(w["carrier"])
    r = w["carrier"].post("/api/v1/tracking/simulation/runs", {"trip_id": trip["id"], "profile": "TRAFFIC_DELAYS", "time_scale": 120})
    assert r.status_code == 201
    assert w["carrier"].post("/api/v1/tracking/simulation/runs", {"trip_id": trip["id"]}).status_code == 409
    plan = client.post("/api/v1/tracking/simulation/claim", params={"worker": "sim-1"}, headers={"X-API-Key": key}).json()
    assert plan["run"]["status"] == "RUNNING" and len(plan["route"]) > 10 and plan["vehicle_id"] == w["vehicle"]["id"]
    assert client.post("/api/v1/tracking/simulation/claim", params={"worker": "sim-2"}, headers={"X-API-Key": key}).json() is None
    # users cannot claim runs; only the simulator key can
    assert w["carrier"].post("/api/v1/tracking/simulation/claim", params={"worker": "x"}).status_code == 403
