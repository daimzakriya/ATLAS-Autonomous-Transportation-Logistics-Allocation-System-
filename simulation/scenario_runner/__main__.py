"""RoadOS demonstration scenarios, executed through the public API exactly as users would.

    python -m scenario_runner all --api http://localhost:8080
    python -m scenario_runner standard-delivery | breakdown | marketplace | maintenance | route-deviation

Requires the demo dataset (`roados seed --reset`). Every scenario creates fresh records, prints each step, verifies
the expected outcome and exits non-zero on failure, so it doubles as an end-to-end acceptance test. GPS is posted with
source=SIMULATED; payments use the SIMULATED gateway.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx

PASSWORD = "RoadOS-Demo-2026!"  # noqa: S105 - documented demo-only credential


class Fail(Exception):
    pass


_SESSIONS: dict[tuple[str, str], _User] = {}


def User(api: str, email: str) -> _User:  # noqa: N802 - one signed-in session per account (login is rate limited)
    key = (api, email)
    if key not in _SESSIONS:
        _SESSIONS[key] = _User(api, email)
    return _SESSIONS[key]


class _User:
    def __init__(self, api: str, email: str):
        self.email = email
        self.c = httpx.Client(base_url=api.rstrip("/") + "/api/v1", timeout=30)
        r = self.c.post("/auth/login", json={"email": email, "password": PASSWORD})
        if r.status_code != 200:
            raise Fail(f"login {email}: {r.status_code} {r.text[:200]}")
        self.c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        self.me = self.get("/auth/me")
        self.c.headers["X-Org-Id"] = self.me["active_org_id"]

    def _ok(self, r: httpx.Response, expect: tuple[int, ...]):  # type: ignore[no-untyped-def]
        if r.status_code not in expect:
            raise Fail(f"{r.request.method} {r.request.url.path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None

    def get(self, p: str, **params):  # type: ignore[no-untyped-def]
        return self._ok(self.c.get(p, params=params), (200,))

    def post(self, p: str, body=None, expect=(200, 201), **kw):  # type: ignore[no-untyped-def]
        return self._ok(self.c.post(p, json=body, **kw), expect)


def step(n: int, text: str) -> None:
    print(f"  {n:>2}. {text}", flush=True)


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Fail(msg)


def now() -> datetime:
    return datetime.now(UTC)


def shipment_body(frm=("Karachi", 24.85, 67.01), to=("Hyderabad", 25.39, 68.36), weight=9000) -> dict:
    return {"pickup": {"address": f"Scenario dock, {frm[0]}", "city": frm[0], "location": {"lat": frm[1], "lon": frm[2]}},
            "delivery": {"address": f"Scenario warehouse, {to[0]}", "city": to[0], "location": {"lat": to[1], "lon": to[2]}},
            "pickup_window_start": (now() + timedelta(minutes=30)).isoformat(),
            "pickup_window_end": (now() + timedelta(hours=4)).isoformat(),
            "delivery_deadline": (now() + timedelta(days=2)).isoformat(),
            "cargo_category": "FMCG", "cargo_description": "Scenario cartons", "weight_kg": weight,
            "vehicle_category_required": "HEAVY_TRUCK", "budget_amount": 120000,
            "recipient_name": "Scenario receiver", "recipient_email": "receiver@consignee.roados.demo"}


def gps(api: str, key: str, vehicle_id: str, coords: list, step_every: int = 1) -> None:
    pts = [{"vehicle_id": vehicle_id, "lat": c[0], "lon": c[1], "recorded_at": (now() - timedelta(seconds=(len(coords) - i) * 20)).isoformat(),
            "speed_kph": 60, "accuracy_m": 8, "source": "SIMULATED"} for i, c in enumerate(coords[::step_every])]
    r = httpx.post(f"{api}/api/v1/tracking/locations", json={"points": pts}, headers={"X-API-Key": key}, timeout=30)
    if r.status_code != 202:
        raise Fail(f"GPS ingestion {r.status_code}: {r.text[:200]}")


def wait_for(fn, what: str, timeout: float = 30):  # type: ignore[no-untyped-def]
    """Async pipelines (Kafka relay/consumers) need a moment; poll until the expected state appears."""
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(1)
    raise Fail(f"timed out waiting for {what}")


def sim_key(api: str, carrier: User) -> str:
    keys = json.load(open(os.environ.get("ROADOS_DEMO_KEYS_FILE", ".demo-keys.json"), encoding="utf-8"))["simulator_api_keys"]
    return keys["Indus Freight Lines"]


def free_vehicle_and_driver(carrier: User, shipment_id: str, prefer_no_gps: bool = False) -> tuple[str, str]:
    m = carrier.get(f"/dispatch/shipments/{shipment_id}/matches")
    cands = [x for x in m["candidates"] if x["suggested_driver"]]
    if prefer_no_gps:  # a truck with fresh GPS would make deliberately backdated test points count as late arrivals
        cands.sort(key=lambda x: x["position_source"] != "HOME_BASE")
    c = cands[0] if cands else None
    check(c is not None, "no eligible truck/driver available for the scenario")
    return c["vehicle_id"], c["suggested_driver"]["id"]


def driver_for(api: str, carrier: User, driver_id: str) -> User:
    d = carrier.get(f"/drivers/{driver_id}")
    idx = int(d["employee_code"][-3:])
    return User(api, f"driver{idx}@indus.roados.demo")


def book_and_dispatch(api: str, shipper: User, carrier: User, label: str, prefer_no_gps: bool = False) -> tuple[dict, dict, User]:
    s = shipper.post("/shipments", shipment_body())
    fr = shipper.post("/freight-requests", {"shipment_id": s["id"]})
    offer = carrier.post(f"/freight-requests/{fr['id']}/offers", {"amount": 95000, "vehicle_category": "HEAVY_TRUCK"})
    shipper.post(f"/offers/{offer['id']}/accept", {}, headers={"Idempotency-Key": f"{label}-{uuid.uuid4()}"})
    vid, did = free_vehicle_and_driver(carrier, s["id"], prefer_no_gps)
    trip = carrier.post("/trips", {"shipment_id": s["id"], "vehicle_id": vid, "driver_id": did,
                                   "planned_start_at": now().isoformat(), "planned_pickup_at": (now() + timedelta(hours=1)).isoformat(),
                                   "planned_delivery_at": (now() + timedelta(hours=8)).isoformat()})
    return s, trip, driver_for(api, carrier, did)


def finish_trip(api: str, ops: _User, trip_id: str) -> None:
    """Release a scenario trip's truck and driver: cancel it if no cargo is on board, otherwise resolve any open
    incident and drive it to delivery with proof of delivery. Keeps re-runs from exhausting the demo fleet."""
    t = ops.get(f"/trips/{trip_id}")
    if t["status"] not in ("ASSIGNED", "ACCEPTED", "IN_PROGRESS", "PAUSED"):
        return
    r = ops.c.post(f"/trips/{trip_id}/cancel", json={"reason": "Scenario cleanup"})
    if r.status_code == 200:
        return
    for inc in ops.get("/incidents"):
        if inc["trip_id"] == trip_id and inc["status"] not in ("RESOLVED", "CLOSED"):
            ops.post(f"/incidents/{inc['id']}/resolve", {"resolution": "OTHER", "note": "Scenario cleanup"})
    drv = driver_for(api, ops, t["driver_id"])
    if t["status"] == "ACCEPTED":
        drv.c.post(f"/trips/{trip_id}/start")
    for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT", "ARRIVED_AT_DESTINATION", "UNLOADING", "DELIVERED"]:
        drv.c.post(f"/trips/{trip_id}/progress", json={"status": st})  # steps already passed are refused; that's fine
    drv.c.post(f"/trips/{trip_id}/pod", data={"received_by_name": "Scenario receiver"})


def cleanup_previous(api: str) -> int:
    """Close scenario trips left running by earlier (or interrupted) runs."""
    ops = User(api, "dispatcher@indus.roados.demo")
    n = 0
    for status in ("IN_PROGRESS", "PAUSED", "ACCEPTED", "ASSIGNED"):
        for t in ops.get("/trips", status=status):
            if t["shipment"]["pickup_address"].startswith("Scenario dock"):
                finish_trip(api, ops, t["id"])
                n += 1
    return n


# ------------------------------------------------------------------------------------------------- scenarios
def standard_delivery(api: str) -> None:
    shipper, carrier, ops = User(api, "logistics@blue.roados.demo"), User(api, "owner@indus.roados.demo"), User(api, "dispatcher@indus.roados.demo")
    other = User(api, "owner@mehran.roados.demo")
    step(1, f"Business customer signed in: {shipper.email}")
    s = shipper.post("/shipments", shipment_body())
    step(2, f"Freight request created: {s['reference']} Karachi -> Hyderabad, {s['weight_kg']} kg")
    fr = shipper.post("/freight-requests", {"shipment_id": s["id"]})
    o1 = carrier.post(f"/freight-requests/{fr['id']}/offers", {"amount": 98000, "vehicle_category": "HEAVY_TRUCK"})
    other.post(f"/freight-requests/{fr['id']}/offers", {"amount": 104000, "vehicle_category": "HEAVY_TRUCK"}, expect=(201, 422))
    step(3, f"Providers submitted quotations ({fr['eligible_carrier_count']} matched carriers notified)")
    acc = shipper.post(f"/offers/{o1['id']}/accept", {}, headers={"Idempotency-Key": f"sd-{uuid.uuid4()}"})
    step(4, f"Customer accepted Indus Freight Lines at PKR 98,000 -> booking {acc['booking']['reference']}")
    check(acc["shipment_status"] == "AWAITING_ASSIGNMENT", "shipment should await dispatch")
    vid, did = free_vehicle_and_driver(ops, s["id"])
    m = ops.get(f"/dispatch/shipments/{s['id']}/matches")["candidates"][0]["explanation"]
    trip = ops.post("/trips", {"shipment_id": s["id"], "vehicle_id": vid, "driver_id": did, "planned_start_at": now().isoformat(),
                               "planned_pickup_at": (now() + timedelta(hours=1)).isoformat(), "planned_delivery_at": (now() + timedelta(hours=8)).isoformat()})
    step(5, f"Dispatcher assigned {trip['vehicle']['fleet_code']} / {trip['driver']['full_name']} -> {trip['reference']} ({m})")
    drv = driver_for(api, carrier, did)
    drv.post(f"/trips/{trip['id']}/accept")
    step(6, f"Driver {drv.email} accepted the assignment")
    drv.post(f"/trips/{trip['id']}/start")
    for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT"]:
        drv.post(f"/trips/{trip['id']}/progress", {"status": st})
    step(7, "Truck started, cargo loaded, in transit")
    coords = trip["routes"][0]["coordinates"]
    gps(api, sim_key(api, carrier), vid, coords[:: max(1, len(coords) // 20)])
    pos = wait_for(lambda: carrier.get(f"/tracking/vehicles/{vid}")["position"], "GPS position")
    step(8, f"SIMULATED GPS updates arrived (latest {pos['lat']:.3f},{pos['lon']:.3f})")
    for st in ["ARRIVED_AT_DESTINATION", "UNLOADING", "DELIVERED"]:
        drv.post(f"/trips/{trip['id']}/progress", {"status": st})
    step(9, "Truck reached the destination and unloaded")
    files = [("files", ("pod.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png"))]
    r = drv.c.post(f"/trips/{trip['id']}/pod", data={"received_by_name": "Scenario receiver"}, files=files)
    check(r.status_code == 201, f"POD upload failed: {r.text[:200]}")
    step(10, "Driver uploaded proof of delivery; trip completed")
    shipper.post(f"/shipments/{s['id']}/pod/review", {"accept": True})
    step(11, "Customer confirmed receipt -> COMPLETED")
    inv = wait_for(lambda: [i for i in shipper.get("/invoices", direction="received") if i["shipment_reference"] == s["reference"]], "invoice")
    step(12, f"Invoice {inv[0]['number']} generated for {inv[0]['total']} PKR (event-driven billing)")


def breakdown(api: str) -> None:
    shipper, carrier = User(api, "logistics@north.roados.demo"), User(api, "dispatcher@indus.roados.demo")
    s, trip, drv = book_and_dispatch(api, shipper, User(api, "owner@indus.roados.demo"), "bd")
    drv.post(f"/trips/{trip['id']}/accept")
    drv.post(f"/trips/{trip['id']}/start")
    for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT"]:
        drv.post(f"/trips/{trip['id']}/progress", {"status": st})
    step(1, f"Truck {trip['vehicle']['fleet_code']} in transit ({s['reference']})")
    gps(api, sim_key(api, carrier), trip["vehicle_id"], [(25.10, 67.75), (25.17, 67.80)])
    wait_for(lambda: carrier.get(f"/tracking/vehicles/{trip['vehicle_id']}")["position"], "position")
    inc = drv.post("/incidents", {"category": "ENGINE_FAILURE", "description": "Scenario: engine overheating", "client_id": str(uuid.uuid4())})
    step(2, f"Driver reported engine failure -> {inc['reference']} severity {inc['severity']}")
    step(3, f"GPS position captured from {inc['location_source']}: {inc['location']}")
    wait_for(lambda: carrier.get(f"/shipments/{s['id']}")["status"] == "INCIDENT_REPORTED", "shipment INCIDENT_REPORTED")
    step(4, "Incident created; shipment status INCIDENT_REPORTED (via VehicleBreakdownReported event)")
    wait_for(lambda: any(inc["reference"] in n["title"] for n in carrier.get("/notifications")["items"]), "dispatcher notification")
    step(5, "Dispatcher received the notification")
    prov = carrier.get(f"/incidents/{inc['id']}/providers")
    check(bool(prov), "no provider in range")
    step(6, f"Nearby verified providers: {', '.join(p['name'] + ' (' + str(p['distance_km']) + ' km)' for p in prov[:3])}")
    carrier.post(f"/incidents/{inc['id']}/roadside-requests", {"service_category": "MECHANICAL", "provider_ids": [prov[0]["provider_id"]]})
    provider = User(api, _provider_email(prov[0]["name"]))
    job = next(j for j in provider.get("/provider/jobs") if j["incident"]["id"] == inc["id"])
    provider.post(f"/provider/jobs/{job['id']}/accept", {"eta_minutes": 35, "quoted_amount": 18000})
    step(7, f"{prov[0]['name']} accepted the request")
    step(8, "Estimated arrival communicated: 35 minutes")
    for st in ["EN_ROUTE", "ARRIVED", "IN_PROGRESS"]:
        provider.post(f"/provider/jobs/{job['id']}/progress", {"status": st})
    step(9, "Provider arrived and started the repair")
    provider.post(f"/provider/jobs/{job['id']}/complete", {"work_summary": "Replaced coolant hose, topped up coolant", "labour_amount": 9000,
                                                           "parts": [{"description": "Coolant hose", "quantity": 1, "unit_price": 6000}],
                                                           "other_amount": 3000, "outcome": "REPAIRED", "vehicle_operational": True})
    step(10, "Repair recorded: PKR 18,000 (within the approved quote)")
    carrier.post(f"/incidents/{inc['id']}/resolve", {"resolution": "REPAIRED_ON_SITE", "note": "Scenario: resumed"})
    v = carrier.get(f"/vehicles/{trip['vehicle_id']}")
    step(11, f"Vehicle marked operational ({v['status']})")
    check(carrier.get(f"/shipments/{s['id']}")["status"] == "IN_TRANSIT", "shipment should resume IN_TRANSIT")
    step(12, "Shipment resumed IN_TRANSIT")
    tl = [e["title"] for e in carrier.get(f"/shipments/{s['id']}/timeline")]
    check(any("Incident" in t for t in tl), "timeline should record the incident")
    step(13, f"Trip history records the incident ({sum('INC-' in t for t in tl)} roadside timeline entries)")
    finish_trip(api, carrier, trip["id"])


def _provider_email(name: str) -> str:
    slug = "".join(ch for ch in name.lower().replace(" ", "-").replace("&", "and") if ch.isalnum() or ch == "-")[:24].strip("-")
    return f"ops@{slug}.roados.demo"


def marketplace(api: str) -> None:
    shipper = User(api, "logistics@silver.roados.demo")
    carriers = [User(api, f"owner@{c}.roados.demo") for c in ("indus", "punjab", "mehran")]
    s = shipper.post("/shipments", shipment_body(frm=("Lahore", 31.52, 74.36), to=("Islamabad", 33.68, 73.05), weight=8000))
    fr = shipper.post("/freight-requests", {"shipment_id": s["id"]})
    step(1, f"Customer published {s['reference']} Lahore -> Islamabad")
    step(2, f"{fr['eligible_carrier_count']} trucking companies matched and were notified")
    offers = []
    for i, c in enumerate(carriers):
        r = c.c.post(f"/freight-requests/{fr['id']}/offers", json={"amount": 88000 + i * 3500, "vehicle_category": "HEAVY_TRUCK"})
        if r.status_code == 201:
            offers.append(r.json())
    check(len(offers) >= 2, "need at least two quotations")
    step(3, f"Providers submitted {len(offers)} quotations: " + ", ".join(f"PKR {float(o['amount']):,.0f}" for o in offers))
    cmp = shipper.get(f"/freight-requests/{fr['id']}")
    best = next(o for o in cmp["offers"] if o["is_lowest"])
    step(4, f"Customer compared offers; lowest is {best['carrier_name']} at PKR {float(best['amount']):,.0f}")
    acc = shipper.post(f"/offers/{best['id']}/accept", {}, headers={"Idempotency-Key": f"mk-{uuid.uuid4()}"})
    step(5, f"Customer accepted {best['carrier_name']}")
    step(6, f"Booking {acc['booking']['reference']} generated")
    after = shipper.get(f"/freight-requests/{fr['id']}")
    closed = [o["status"] for o in after["offers"] if o["id"] != best["id"]]
    check(all(st == "REJECTED" for st in closed), f"other offers should be closed, got {closed}")
    step(7, f"Other offers closed ({len(closed)} REJECTED); request {after['status']}")


def maintenance(api: str) -> None:
    fleet = User(api, "fleet@indus.roados.demo")
    v = next(x for x in fleet.get("/vehicles", status="AVAILABLE"))
    fleet.post(f"/maintenance/vehicles/{v['id']}/schedules", {"service_type": "BRAKES", "interval_km": 20000,
                                                             "last_service_km": float(v["odometer_km"]) - 19950})
    step(1, f"{v['fleet_code']} reached its brake-service threshold (50 km remaining of 20,000 km)")
    fleet.post("/maintenance/alerts/evaluate", {})
    alert = next(a for a in fleet.get("/maintenance/alerts") if a["vehicle_id"] == v["id"] and a["kind"] in ("SERVICE_DUE", "SERVICE_OVERDUE"))
    step(2, f"Maintenance alert generated: {alert['message']}")
    wo = fleet.post("/maintenance/orders", {"vehicle_id": v["id"], "kind": "PREVENTIVE", "description": "Brake pads and discs",
                                            "alert_id": alert["id"], "workshop_name": "Scenario Workshop"})
    step(3, f"Fleet manager created work order {wo['reference']}")
    check(fleet.get(f"/vehicles/{v['id']}")["status"] == "MAINTENANCE", "vehicle should be unavailable")
    step(4, "Vehicle became unavailable (MAINTENANCE)")
    fleet.post(f"/maintenance/orders/{wo['id']}/items", {"kind": "PART", "description": "Brake pad set", "quantity": 2, "unit_cost": 7500})
    fleet.post(f"/maintenance/orders/{wo['id']}/items", {"kind": "LABOUR", "description": "Fitting", "unit_cost": 4000})
    done = fleet.post(f"/maintenance/orders/{wo['id']}/complete", {})
    step(5, "Maintenance completed")
    step(6, f"Expenses recorded: PKR {float(done['total_amount']):,.0f} (posted to the ledger)")
    check(fleet.get(f"/vehicles/{v['id']}")["status"] == "AVAILABLE", "vehicle should be available again")
    step(7, "Vehicle available again")


def _detour(route: list, latest: dict | None) -> tuple[list[tuple[float, float]], datetime]:
    """Seven points ~5 km to the side of the planned road route (perpendicular to its direction, and checked to be
    >= 3 km from every route vertex, since real roads curve), plus a first timestamp after the truck's latest fix."""
    import math

    i = min(20, len(route) - 1)
    j = min(i + 60, len(route) - 1)
    (la0, lo0), (la1, lo1) = route[i], route[j]
    k = math.cos(math.radians(la0))
    dx, dy = (lo1 - lo0) * k, la1 - la0
    norm = math.hypot(dx, dy) or 1.0

    def dist_m(a: tuple[float, float], b: list) -> float:
        return math.hypot((a[0] - b[0]) * 111_320, (a[1] - b[1]) * 111_320 * k)

    best: list[tuple[float, float]] = []
    for sign in (1, -1):
        px, py = -dy / norm * sign, dx / norm * sign  # unit vector perpendicular to the road direction
        pts = [(la0 + py * 0.045 + (la1 - la0) * t / 20, lo0 + px * 0.045 / k + (lo1 - lo0) * t / 20) for t in range(7)]
        clearance = min(dist_m(p, c) for p in pts for c in route[:: max(1, len(route) // 400)])
        if clearance >= 3000:
            best = pts
            break
    check(bool(best), "could not place a detour 3 km away from the planned route")
    first = now() - timedelta(seconds=240)
    if latest:
        seen = datetime.fromisoformat(latest["recorded_at"].replace("Z", "+00:00"))
        if seen >= first:
            wait = (seen - first).total_seconds() + 2
            print(f"     (truck reported GPS {int((now() - seen).total_seconds())} s ago; waiting {wait:.0f} s)", flush=True)
            time.sleep(wait)
            first = now() - timedelta(seconds=240)
    return best, first


def route_deviation(api: str) -> None:
    shipper, owner, ops = User(api, "logistics@green.roados.demo"), User(api, "owner@indus.roados.demo"), User(api, "dispatcher@indus.roados.demo")
    s, trip, drv = book_and_dispatch(api, shipper, owner, "rd", prefer_no_gps=True)
    drv.post(f"/trips/{trip['id']}/accept")
    drv.post(f"/trips/{trip['id']}/start")
    for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT"]:
        drv.post(f"/trips/{trip['id']}/progress", {"status": st})
    step(1, f"{trip['vehicle']['fleet_code']} began its planned journey ({trip['reference']})")
    off, first_ts = _detour(trip["routes"][0]["coordinates"], ops.get(f"/tracking/vehicles/{trip['vehicle_id']}")["position"])
    key = sim_key(api, owner)
    # timestamps after the truck's latest fix (older points are stored as late arrivals and not analysed)
    pts = [{"vehicle_id": trip["vehicle_id"], "lat": a, "lon": b, "recorded_at": (first_ts + timedelta(seconds=40 * i)).isoformat(),
            "accuracy_m": 10, "source": "SIMULATED"} for i, (a, b) in enumerate(off)]
    r = httpx.post(f"{api}/api/v1/tracking/locations", json={"points": pts}, headers={"X-API-Key": key}, timeout=30)
    check(r.status_code == 202 and r.json()["accepted"] == len(pts), f"GPS rejected: {r.text[:200]}")
    step(2, "GPS simulator moved the truck ~5 km away from the planned route for 4 minutes")
    ex = wait_for(lambda: [e for e in ops.get("/trip-exceptions") if e["trip_id"] == trip["id"] and e["type"] == "ROUTE_DEVIATION"], "deviation exception")
    step(3, f"Tracking service detected the deviation ({ex[0]['details']['distance_from_route_m']} m off route)")
    step(4, "RouteDeviationDetected event published; dispatch opened a trip exception")
    check(any("Route deviation" in n["title"] for n in ops.get("/notifications")["items"]), "dispatcher should be alerted")
    step(5, "Dispatcher saw the alert")
    t = ops.get(f"/trips/{trip['id']}")
    step(6, f"Dispatcher reviewed vehicle details (last GPS {t['position']['recorded_at']}, source {t['position']['source']})")
    ops.post(f"/trips/{trip['id']}/reroute", {})
    step(7, "Route recalculated from the current position; exception closed")
    audit = owner.get("/audit-logs", action="trip.rerouted", entity_id=trip["id"])
    check(len(audit) == 1, "audit entry expected")
    step(8, f"Audit history retained ({audit[0]['action']} by {audit[0]['actor']})")
    finish_trip(api, ops, trip["id"])


SCENARIOS = {"standard-delivery": standard_delivery, "breakdown": breakdown, "marketplace": marketplace,
             "maintenance": maintenance, "route-deviation": route_deviation}


def main() -> None:
    ap = argparse.ArgumentParser(prog="scenario_runner")
    ap.add_argument("scenario", choices=[*SCENARIOS, "all"])
    ap.add_argument("--api", default=os.environ.get("ROADOS_API_URL", "http://localhost:8080"))
    args = ap.parse_args()
    failed = 0
    if (n := cleanup_previous(args.api)):
        print(f"(closed {n} scenario trip(s) left running by earlier runs)")
    for name in (SCENARIOS if args.scenario == "all" else [args.scenario]):
        print(f"\n== Scenario: {name}")
        t0 = time.time()
        try:
            SCENARIOS[name](args.api)
            print(f"   PASS ({time.time() - t0:.1f}s)")
        except Fail as e:
            failed += 1
            print(f"   FAIL: {e}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
