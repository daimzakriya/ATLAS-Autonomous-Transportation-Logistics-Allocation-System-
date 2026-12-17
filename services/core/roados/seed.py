"""Reproducible demo dataset, created through the public API (same validation, events and rules as real clients).

    roados seed --reset          # wipe and recreate (refused outside local/test unless ROADOS_ALLOW_RESET=1)
    roados seed --profile small  # faster, smaller dataset

Every organisation is flagged is_demo=true and every account uses the *.roados.demo domain (not a real TLD), so demo
data is always distinguishable from operational data. Positions are SIMULATED.
"""
from __future__ import annotations

import json
import os
import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from roados.config import get_settings
from roados.db import get_engine, session_scope

PASSWORD = "RoadOS-Demo-2026!"  # noqa: S105 - documented demo-only credential for *.roados.demo accounts
rnd = random.Random(2026)

CARRIERS = [
    ("Indus Freight Lines", "indus", "Karachi"), ("Punjab Cargo Movers", "punjab", "Lahore"),
    ("Khyber Logistics", "khyber", "Peshawar"), ("Mehran Transport Co.", "mehran", "Hyderabad"),
    ("Capital Haulage", "capital", "Islamabad"),
]
SHIPPERS = [
    ("Blue Lotus Textiles", "Karachi", "TEXTILES"), ("Silver Oak Foods", "Lahore", "FMCG"),
    ("Green Field Agro", "Multan", "AGRICULTURE"), ("North Star Pharma", "Karachi", "PHARMACEUTICALS"),
    ("Riverbend Electronics", "Lahore", "ELECTRONICS"), ("Stonebridge Cement Works", "Islamabad", "CONSTRUCTION"),
    ("Clearwater Beverages", "Faisalabad", "FMCG"), ("Desert Rose Ceramics", "Hyderabad", "CONSTRUCTION"),
    ("Harbourline Imports", "Karachi", "CONTAINERIZED"), ("Snowpeak Dairy", "Sukkur", "FROZEN_FOOD"),
    ("Amberfield Rice Mills", "Gujranwala", "AGRICULTURE"), ("Copperleaf Auto Parts", "Sialkot", "AUTOMOTIVE"),
    ("Brightway Home Goods", "Rawalpindi", "GENERAL"), ("Iron Valley Steel", "Karachi", "MACHINERY"),
    ("Orchard Lane Fruits", "Quetta", "AGRICULTURE"), ("Kite Hill Garments", "Faisalabad", "TEXTILES"),
    ("Palmgrove Oils", "Karachi", "FMCG"), ("Meadowbrook Feeds", "Sahiwal", "AGRICULTURE"),
    ("Lighthouse Paper", "Peshawar", "GENERAL"), ("Redstone Chemicals", "Karachi", "CHEMICALS"),
]
PROVIDERS = [
    ("Highway Rescue Karachi", "Karachi", (24.93, 67.10)), ("M-9 Recovery Services", "Nooriabad", (25.17, 67.80)),
    ("Hyderabad Truck Clinic", "Hyderabad", (25.40, 68.37)), ("Moro Tyre & Battery", "Moro", (26.66, 68.00)),
    ("Sukkur Heavy Towing", "Sukkur", (27.70, 68.86)), ("Rahim Yar Khan Motor Works", "Rahim Yar Khan", (28.42, 70.30)),
    ("Multan Roadside Assist", "Multan", (30.16, 71.52)), ("Sahiwal Diesel Experts", "Sahiwal", (30.67, 73.11)),
    ("Lahore Fleet Rescue", "Lahore", (31.52, 74.36)), ("Faisalabad Auto Electric", "Faisalabad", (31.45, 73.13)),
    ("Pindi Bhattian Motorway Aid", "Pindi Bhattian", (31.90, 73.27)), ("Kallar Kahar Recovery", "Kallar Kahar", (32.78, 72.70)),
    ("Islamabad Heavy Vehicle Care", "Islamabad", (33.65, 73.00)), ("Peshawar Truck Rescue", "Peshawar", (34.00, 71.55)),
    ("Gujranwala Fuel & Tyre", "Gujranwala", (32.19, 74.19)),
]
CITIES = ["Karachi", "Hyderabad", "Sukkur", "Multan", "Lahore", "Islamabad", "Rawalpindi", "Faisalabad", "Peshawar",
          "Gujranwala", "Sialkot", "Sahiwal", "Bahawalpur", "Quetta", "Rahim Yar Khan"]
LANES = [("Karachi", "Lahore"), ("Karachi", "Islamabad"), ("Karachi", "Multan"), ("Karachi", "Sukkur"),
         ("Karachi", "Hyderabad"), ("Lahore", "Peshawar"), ("Faisalabad", "Karachi"), ("Multan", "Lahore"),
         ("Islamabad", "Lahore"), ("Hyderabad", "Faisalabad"), ("Sukkur", "Quetta"), ("Lahore", "Sialkot"),
         ("Peshawar", "Karachi"), ("Gujranwala", "Islamabad"), ("Sahiwal", "Karachi")]
FLEET_MIX = [("HEAVY_TRUCK", 25000, "Hino", "700"), ("HEAVY_TRUCK", 22000, "Isuzu", "Giga"),
             ("MEDIUM_TRUCK", 9000, "Hino", "500"), ("MEDIUM_TRUCK", 8000, "Isuzu", "FTR"),
             ("SMALL_TRUCK", 3500, "Isuzu", "NPR"), ("FLATBED", 30000, "FAW", "J6"),
             ("CONTAINER_CARRIER", 32000, "Volvo", "FM"), ("REFRIGERATED", 12000, "Hino", "500 Reefer"),
             ("TANKER", 28000, "Mercedes", "Actros"), ("PICKUP", 1200, "Suzuki", "Ravi")]
FIRST = ["Ahmed", "Bilal", "Imran", "Kashif", "Naveed", "Rashid", "Sajid", "Tariq", "Usman", "Waqas", "Zahid", "Fahad",
         "Habib", "Irfan", "Junaid", "Khalid", "Majid", "Nadeem", "Qasim", "Shahid", "Asif", "Faisal", "Gul", "Saleem"]
LAST = ["Khan", "Ali", "Hussain", "Shah", "Baloch", "Butt", "Chaudhry", "Abbasi", "Qureshi", "Memon", "Malik", "Afridi"]


def _now() -> datetime:
    return datetime.now(UTC)


class Api:
    def __init__(self, client: Any, token: str, org_id: str | None):
        self.c, self.token, self.org_id = client, token, org_id

    def _h(self, extra: dict | None = None) -> dict:
        h = {"Authorization": f"Bearer {self.token}"}
        if self.org_id:
            h["X-Org-Id"] = self.org_id
        return {**h, **(extra or {})}

    def req(self, method: str, url: str, body: Any = None, ok: tuple[int, ...] = (200, 201, 204), **kw: Any) -> Any:
        r = self.c.request(method, url, json=body, headers=self._h(kw.pop("headers", None)), **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {url} -> {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else None

    def get(self, url: str, **kw: Any) -> Any:
        return self.req("GET", url, **kw)

    def post(self, url: str, body: Any = None, **kw: Any) -> Any:
        return self.req("POST", url, body, **kw)

    def put(self, url: str, body: Any = None, **kw: Any) -> Any:
        return self.req("PUT", url, body, **kw)


def _login(client: Any, email: str) -> Api:
    tok = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    return Api(client, tok, me["active_org_id"])


def _register(client: Any, email: str, name: str, org: dict | None) -> Api:
    body: dict[str, Any] = {"email": email, "password": PASSWORD, "full_name": name}
    if org:
        body["organization"] = org
    r = client.post("/api/v1/auth/register", json=body)
    if r.status_code != 201:
        raise RuntimeError(r.text)
    return _login(client, email)


def _reset() -> None:
    s = get_settings()
    if s.roados_env not in ("local", "test") and os.environ.get("ROADOS_ALLOW_RESET") != "1":
        raise SystemExit("Refusing to reset a non-local environment (set ROADOS_ALLOW_RESET=1 to override)")
    keep = {"roles", "permissions", "role_permissions", "alembic_version", "spatial_ref_sys"}
    with get_engine().begin() as c:
        tables = [r[0] for r in c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' "
                                               "AND tablename NOT LIKE 'vehicle_locations_p%'")) if r[0] not in keep]
        c.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))
    try:
        from roados.platform.redis_client import get_redis

        for k in get_redis().scan_iter("vpos:*"):
            get_redis().delete(k)
    except Exception:  # noqa: BLE001
        pass


def _admin(client: Any) -> Api:
    from roados.modules.identity import service as identity
    from roados.modules.organizations.models import MemberRole, Organization, OrganizationMember

    with session_scope() as db:
        user = identity.create_user(db, email="admin@roados.demo", password=PASSWORD, full_name="Platform Administrator",
                                    verified=True)
        org = Organization(name="RoadOS Platform", slug="roados-platform", type="PLATFORM", status="ACTIVE", is_demo=True)
        db.add(org)
        db.flush()
        m = OrganizationMember(org_id=org.id, user_id=user.id)
        m.roles = [MemberRole(role_code="PLATFORM_ADMIN")]
        db.add(m)
    return _login(client, "admin@roados.demo")


def _flag_demo_and_verify() -> None:
    with session_scope() as db:
        db.execute(text("UPDATE organizations SET is_demo = true"))
        db.execute(text("UPDATE users SET email_verified_at = now() WHERE email LIKE '%roados.demo'"))


def _city(name: str) -> dict:
    from roados.modules.routing.service import city_center

    lat, lon = city_center(name)  # type: ignore[misc]
    return {"lat": round(lat + rnd.uniform(-0.03, 0.03), 5), "lon": round(lon + rnd.uniform(-0.03, 0.03), 5)}


def _shipment_body(frm: str, to: str, cat: str, vehicle: str, weight: int, days_ahead: float = 0.2) -> dict:
    pick = _now() + timedelta(days=days_ahead)
    return {"pickup": {"address": f"Industrial Area, {frm}", "city": frm, "location": _city(frm),
                       "contact_name": f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", "contact_phone": "+92300" + str(rnd.randint(1000000, 9999999))},
            "delivery": {"address": f"Warehouse District, {to}", "city": to, "location": _city(to),
                         "contact_name": f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", "contact_phone": "+92321" + str(rnd.randint(1000000, 9999999))},
            "pickup_window_start": pick.isoformat(), "pickup_window_end": (pick + timedelta(hours=6)).isoformat(),
            "delivery_deadline": (pick + timedelta(days=3)).isoformat(),
            "cargo_category": cat, "cargo_description": {
                "TEXTILES": "Cotton yarn bales", "FMCG": "Packaged consumer goods (cartons)", "AGRICULTURE": "Wheat and rice sacks",
                "PHARMACEUTICALS": "Medicines (temperature-logged)", "ELECTRONICS": "Home appliances, palletised",
                "CONSTRUCTION": "Cement bags", "CONTAINERIZED": "20ft container - mixed goods", "FROZEN_FOOD": "Frozen dairy products",
                "AUTOMOTIVE": "Auto parts crates", "MACHINERY": "Steel coils", "CHEMICALS": "Industrial chemicals (sealed drums)",
                "GENERAL": "General cargo"}.get(cat, "General cargo"),
            "weight_kg": weight, "vehicle_category_required": vehicle, "budget_amount": int(weight * rnd.uniform(14, 22)),
            "temperature_controlled": vehicle == "REFRIGERATED", "hazardous": cat == "CHEMICALS",
            "recipient_name": "Receiving desk", "recipient_email": f"receiving+{uuid.uuid4().hex[:6]}@consignee.roados.demo",
            "package_count": rnd.randint(10, 400)}


def run_seed(reset: bool, profile: str = "demo") -> dict:
    from fastapi.testclient import TestClient

    from roados.app import create_app

    # The seed drives the API in-process from one client address: per-IP rate limiting does not apply here.
    get_settings().rate_limit_enabled = False
    if reset:
        _reset()
    scale = 1.0 if profile == "demo" else 0.3
    out: dict[str, Any] = {"password": PASSWORD, "accounts": {}}
    with TestClient(create_app()) as client:
        admin = _admin(client)
        out["accounts"]["platform_admin"] = "admin@roados.demo"
        # ------------------------------------------------------------------ carriers, fleet, drivers
        carriers: list[dict] = []
        for name, slug, city in CARRIERS:
            owner = _register(client, f"owner@{slug}.roados.demo", f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                              {"name": name, "type": "CARRIER", "city": city, "registration_number": f"NTN-{rnd.randint(1000000, 9999999)}"})
            admin.post(f"/api/v1/admin/organizations/{owner.org_id}/approve")
            owner = _login(client, f"owner@{slug}.roados.demo")
            for c2 in rnd.sample([c for c in CITIES if c != city], 4):
                owner.post("/api/v1/organizations/me/service-areas", {"city": c2, "radius_km": 150})
            carriers.append({"name": name, "slug": slug, "city": city, "owner": owner, "vehicles": [], "drivers": [], "driver_logins": []})
        n_vehicles = max(4, int(20 * scale))
        n_drivers = max(5, int(24 * scale))
        for ci, c in enumerate(carriers):
            for i in range(n_vehicles):
                cat, cap, make, model = FLEET_MIX[i % len(FLEET_MIX)] if i >= 6 else FLEET_MIX[i % 2]
                v = c["owner"].post("/api/v1/vehicles", {
                    "fleet_code": f"TRK-{ci + 1}{i + 1:02d}", "registration_number": f"{c['slug'][:3].upper()}-{rnd.randint(1000, 9999)}-{ci}{i:02d}",
                    "make": make, "model": model, "year": rnd.randint(2014, 2024), "category": cat, "capacity_kg": cap,
                    "home_city": c["city"] if i % 3 else rnd.choice(CITIES), "odometer_km": rnd.randint(40000, 480000),
                    "tank_capacity_l": 400 if cap > 10000 else 150, "insurance_policy_number": f"POL-{rnd.randint(100000, 999999)}",
                    "insurance_expiry": (_now() + timedelta(days=rnd.choice([12, 25, 90, 200, 300]))).date().isoformat(),
                    "registration_expiry": (_now() + timedelta(days=rnd.randint(60, 700))).date().isoformat(),
                    "fitness_expiry": (_now() + timedelta(days=rnd.choice([-3, 20, 150, 400]))).date().isoformat(),
                    "restrictions": ["NO_HAZMAT"] if cat in ("PICKUP", "SMALL_TRUCK") else []})
                c["vehicles"].append(v)
            for i in range(n_drivers):
                with_login = True  # every demo driver can sign in to the driver app
                body = {"employee_code": f"DRV-{ci + 1}{i + 1:03d}", "full_name": f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                        "phone": "+92300" + str(rnd.randint(1000000, 9999999)), "national_id": f"00000-{rnd.randint(1000000, 9999999)}-{i % 10}",
                        "licence_number": f"LIC-{ci}{i:03d}-{rnd.randint(1000, 9999)}", "licence_category": "LTV" if i % 9 == 8 else "HTV",
                        "licence_expiry": (_now() + timedelta(days=rnd.choice([20, 300, 700, 1200]))).date().isoformat(),
                        "home_city": c["city"], "hired_on": (_now() - timedelta(days=rnd.randint(100, 3000))).date().isoformat()}
                if i < len(c["vehicles"]):
                    body["assigned_vehicle_id"] = c["vehicles"][i]["id"]
                if with_login:
                    email = f"driver{i + 1}@{c['slug']}.roados.demo"
                    body["login"] = {"email": email, "password": PASSWORD}
                    c["driver_logins"].append(email)
                c["drivers"].append(c["owner"].post("/api/v1/drivers", body))
            # staff for the first carrier
            if ci == 0:
                for role, email in (("DISPATCHER", "dispatcher@indus.roados.demo"), ("FLEET_MANAGER", "fleet@indus.roados.demo"),
                                    ("FINANCE", "finance@indus.roados.demo")):
                    _invite_accept(client, c["owner"], email, role)
            key = c["owner"].post("/api/v1/api-keys", {"name": "RoadOS GPS simulator", "scopes": ["tracking:ingest", "simulation:read"],
                                                       "description": "Demo simulator - all points are SIMULATED"})
            c["sim_key"] = key["key"]
            for v in c["vehicles"]:
                c["owner"].post(f"/api/v1/maintenance/vehicles/{v['id']}/schedules", {
                    "service_type": "OIL_CHANGE", "interval_km": 10000,
                    "last_service_km": float(v["odometer_km"]) - rnd.choice([2000, 5000, 9300, 10400])})
        out["accounts"]["carriers"] = {c["name"]: {"owner": f"owner@{c['slug']}.roados.demo", "drivers": c["driver_logins"]}
                                       for c in carriers}
        out["accounts"]["indus_staff"] = ["dispatcher@indus.roados.demo", "fleet@indus.roados.demo", "finance@indus.roados.demo"]
        # ------------------------------------------------------------------ roadside providers
        for name, city, (lat, lon) in PROVIDERS[: max(4, int(15 * scale))]:
            slug = "".join(ch for ch in name.lower().replace(" ", "-").replace("&", "and") if ch.isalnum() or ch == "-")[:24].strip("-")
            pr = _register(client, f"ops@{slug}.roados.demo", f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                           {"name": name, "type": "ROADSIDE_PROVIDER", "city": city if city in CITIES else "Hyderabad"})
            admin.post(f"/api/v1/admin/organizations/{pr.org_id}/approve")
            pr = _login(client, f"ops@{slug}.roados.demo")
            prof = pr.put("/api/v1/provider/profile", {
                "base_city": city, "base_location": {"lat": lat, "lon": lon}, "coverage_radius_km": rnd.choice([80, 120, 150]),
                "phone": "+92300" + str(rnd.randint(1000000, 9999999)), "operating_hours": "24/7",
                "services": [{"category": "MECHANICAL", "callout_fee": 6000, "per_km_fee": 120},
                             {"category": rnd.choice(["TIRE", "BATTERY", "ELECTRICAL"]), "callout_fee": 3500, "per_km_fee": 80},
                             {"category": "TOWING", "callout_fee": 18000, "per_km_fee": 350}]})
            admin.post(f"/api/v1/admin/service-providers/{prof['id']}/verify")
        out["accounts"]["roadside_provider_example"] = "ops@highway-rescue-karachi.roados.demo"
        # ------------------------------------------------------------------ shippers
        shippers = []
        for name, city, cat in SHIPPERS[: max(5, int(20 * scale))]:
            slug = name.lower().split()[0]
            sh = _register(client, f"logistics@{slug}.roados.demo", f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                           {"name": name, "type": "SHIPPER", "city": city})
            admin.post(f"/api/v1/admin/organizations/{sh.org_id}/approve")
            sh = _login(client, f"logistics@{slug}.roados.demo")
            sh.post("/api/v1/organizations/me/addresses", {"label": f"{city} warehouse", "kind": "WAREHOUSE",
                                                           "line1": f"Plot {rnd.randint(1, 300)}, Industrial Estate", "city": city})
            shippers.append({"name": name, "city": city, "cat": cat, "api": sh})
        out["accounts"]["shippers"] = [f"logistics@{n.lower().split()[0]}.roados.demo" for n, _, _ in SHIPPERS[: len(shippers)]]
        # one pending registration for the admin approval queue
        _register(client, "owner@newroad.roados.demo", "Pending Owner", {"name": "New Road Transport", "type": "CARRIER", "city": "Multan"})
        _flag_demo_and_verify()
        # ------------------------------------------------------------------ shipments in every state
        stats = _shipments(client, carriers, shippers, admin, scale)
        out["shipments"] = stats
        out["simulator_api_keys"] = {c["name"]: c["sim_key"] for c in carriers}
    _flag_demo_and_verify()
    path = os.environ.get("ROADOS_DEMO_KEYS_FILE", ".demo-keys.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(json.dumps({k: v for k, v in out.items() if k != "simulator_api_keys"}, indent=2))
    print(f"Simulator API keys written to {path} (git-ignored).")
    return out


def _invite_accept(client: Any, owner: Api, email: str, role: str) -> None:
    owner.post("/api/v1/organizations/me/invitations", {"email": email, "roles": [role]})
    with session_scope() as db:
        body = db.execute(text("SELECT body FROM notifications WHERE recipient_email=:e ORDER BY created_at DESC LIMIT 1"),
                          {"e": email}).scalar_one()
    token = body.split("token=")[1].split()[0]
    r = client.post("/api/v1/invitations/accept", json={"token": token, "full_name": f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                                                        "password": PASSWORD})
    if r.status_code != 200:
        raise RuntimeError(r.text)


def _book(sh: dict, carrier: dict, frm: str, to: str, vehicle: str, weight: int, extra_carriers: list[dict]) -> dict:
    s = sh["api"].post("/api/v1/shipments", _shipment_body(frm, to, sh["cat"], vehicle, weight))
    fr = sh["api"].post("/api/v1/freight-requests", {"shipment_id": s["id"], "quote_deadline_hours": 48})
    winner = None
    for c in [carrier, *extra_carriers]:
        try:
            o = c["owner"].post(f"/api/v1/freight-requests/{fr['id']}/offers",
                                {"amount": int(weight * rnd.uniform(13, 20)), "vehicle_category": vehicle,
                                 "notes": "Includes loading supervision"})
            if c is carrier:
                winner = o
        except RuntimeError:
            pass
    if winner is None:
        raise RuntimeError("winning carrier could not quote")
    sh["api"].post(f"/api/v1/offers/{winner['id']}/accept", headers={"Idempotency-Key": f"seed-{s['id']}"})
    return s


def _vehicle_for(c: dict, cat: str, used: set) -> dict | None:
    from roados.modules.fleet.service import compatible_categories

    return next((v for v in c["vehicles"] if v["category"] in compatible_categories(cat) and v["id"] not in used), None)


def _driver_for(c: dict, used: set, login_first: bool = True) -> dict:
    ds = sorted(c["drivers"], key=lambda d: (not login_first or d["user_id"] is None, d["employee_code"]))
    return next(d for d in ds if d["id"] not in used and d["licence_category"] == "HTV")


def _shipments(client: Any, carriers: list[dict], shippers: list[dict], admin: Api, scale: float) -> dict:
    from roados.modules.routing.service import city_center

    counts: dict[str, int] = {}
    used_v: set = set()
    used_d: set = set()

    def lane(i: int) -> tuple[str, str]:
        return LANES[i % len(LANES)]

    def pick(i: int) -> tuple[dict, dict]:
        return shippers[i % len(shippers)], carriers[i % len(carriers)]

    def assign_trip(c: dict, s: dict, cat: str, hours: float = 40) -> tuple[dict, dict] | None:
        """Pick the best eligible truck + driver the same way a dispatcher would: via explainable matching."""
        start = _now() - timedelta(hours=2)
        end = start + timedelta(hours=hours)
        m = c["owner"].get(f"/api/v1/dispatch/shipments/{s['id']}/matches",
                           params={"start": start.isoformat(), "end": end.isoformat()})
        cand = next((x for x in m["candidates"] if x["vehicle_id"] not in used_v and x["suggested_driver"]
                     and x["suggested_driver"]["id"] not in used_d), None)
        if cand is None:
            return None
        d = next(x for x in c["drivers"] if x["id"] == cand["suggested_driver"]["id"])
        t = c["owner"].post("/api/v1/trips", {"shipment_id": s["id"], "vehicle_id": cand["vehicle_id"], "driver_id": d["id"],
                                              "planned_start_at": start.isoformat(),
                                              "planned_pickup_at": (start + timedelta(hours=1)).isoformat(),
                                              "planned_delivery_at": end.isoformat(),
                                              "explanation": {"text": cand["explanation"], "score": cand["score"]}})
        used_v.add(cand["vehicle_id"])
        used_d.add(d["id"])
        return t, d

    def driver_api(c: dict, d: dict) -> Api:
        email = next(e for e in c["driver_logins"] if e.startswith(f"driver{int(d['employee_code'][-3:])}@"))
        return _login(client, email)

    def progress(c: dict, t: dict, d: dict, until: str) -> None:
        api = driver_api(c, d)
        api.post(f"/api/v1/trips/{t['id']}/accept")
        api.post(f"/api/v1/trips/{t['id']}/inspection", {"checklist": {k: "OK" for k in ("brakes", "tyres", "lights", "steering", "fluids")}})
        api.post(f"/api/v1/trips/{t['id']}/start")
        for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT", "ARRIVED_AT_DESTINATION", "UNLOADING", "DELIVERED"]:
            api.post(f"/api/v1/trips/{t['id']}/progress", {"status": st})
            if st == until:
                return

    def gps(c: dict, t: dict, frac: float) -> None:
        coords = c["owner"].get(f"/api/v1/trips/{t['id']}")["routes"][0]["coordinates"]
        p = coords[min(len(coords) - 1, int(len(coords) * frac))]
        client.post("/api/v1/tracking/locations", headers={"X-API-Key": c["sim_key"]}, json={"points": [{
            "vehicle_id": t["vehicle_id"], "lat": p[0], "lon": p[1], "recorded_at": _now().isoformat(), "speed_kph": 62,
            "accuracy_m": 8, "source": "SIMULATED", "telemetry": {"seeded": True}}]})

    i = 0
    n = lambda k: max(1, int(k * scale))  # noqa: E731
    # completed historical deliveries (invoiced, some paid)
    for _ in range(n(10)):
        sh, c = pick(i)
        frm, to = lane(i)
        s = _book(sh, c, frm, to, "HEAVY_TRUCK", rnd.randint(9000, 20000), [])
        res = assign_trip(c, s, "HEAVY_TRUCK")
        if res:
            t, d = res
            progress(c, t, d, "DELIVERED")
            driver_api(c, d).req("POST", f"/api/v1/trips/{t['id']}/pod", data={"received_by_name": "Store supervisor"}, ok=(201,))
            sh["api"].post(f"/api/v1/shipments/{s['id']}/pod/review", {"accept": True})
            sh["api"].post(f"/api/v1/shipments/{s['id']}/rating", {"score": rnd.choice([4, 4, 5, 5, 3]), "comment": "On time"})
            inv = sh["api"].get("/api/v1/invoices", params={"direction": "received"})
            if inv and rnd.random() < 0.6:
                sh["api"].post("/api/v1/payments", {"invoice_id": inv[0]["id"], "amount": inv[0]["balance_due"],
                                                    "method": "SIMULATED_GATEWAY"})
            used_v.discard(t["vehicle_id"])
            used_d.discard(t["driver_id"])
            _backdate(s["id"], rnd.randint(2, 25))
            counts["COMPLETED"] = counts.get("COMPLETED", 0) + 1
        i += 1
    # active trips at various milestones (positions seeded; simulator runs queued)
    for k in range(n(8)):
        sh, c = pick(i)
        frm, to = lane(i)
        s = _book(sh, c, frm, to, "HEAVY_TRUCK", rnd.randint(9000, 20000), [])
        res = assign_trip(c, s, "HEAVY_TRUCK", hours=rnd.choice([18, 30, 40]))
        if res:
            t, d = res
            until = ["ARRIVED_AT_PICKUP", "LOADING", "IN_TRANSIT", "IN_TRANSIT", "IN_TRANSIT", "IN_TRANSIT", "ARRIVED_AT_DESTINATION", "IN_TRANSIT"][k % 8]
            progress(c, t, d, until)
            gps(c, t, {"ARRIVED_AT_PICKUP": 0.0, "LOADING": 0.0, "ARRIVED_AT_DESTINATION": 0.99}.get(until, rnd.uniform(0.15, 0.7)))
            if until == "IN_TRANSIT":
                c["owner"].post("/api/v1/tracking/simulation/runs", {"trip_id": t["id"], "time_scale": 60,
                                                                     "profile": ["NORMAL_HIGHWAY", "TRAFFIC_DELAYS", "ROUTE_DEVIATION",
                                                                                 "UNEXPECTED_STOPS"][k % 4]}, ok=(201, 409))
            counts["ACTIVE_TRIP"] = counts.get("ACTIVE_TRIP", 0) + 1
        i += 1
    # assigned / accepted, not yet started
    for k in range(n(6)):
        sh, c = pick(i)
        frm, to = lane(i)
        s = _book(sh, c, frm, to, "MEDIUM_TRUCK", rnd.randint(3000, 8000), [])
        res = assign_trip(c, s, "MEDIUM_TRUCK")
        if res and k % 2 == 0:
            driver_api(c, res[1]).post(f"/api/v1/trips/{res[0]['id']}/accept")
        counts["ASSIGNED"] = counts.get("ASSIGNED", 0) + 1
        i += 1
    # booked, awaiting dispatch
    for _ in range(n(8)):
        sh, c = pick(i)
        frm, to = lane(i)
        _book(sh, c, frm, to, rnd.choice(["HEAVY_TRUCK", "MEDIUM_TRUCK", "FLATBED"]), rnd.randint(3000, 15000), [])
        counts["AWAITING_ASSIGNMENT"] = counts.get("AWAITING_ASSIGNMENT", 0) + 1
        i += 1
    # open marketplace requests with competing quotations
    for k in range(n(10)):
        sh = shippers[i % len(shippers)]
        frm, to = lane(i)
        cat = rnd.choice(["HEAVY_TRUCK", "MEDIUM_TRUCK", "REFRIGERATED" if sh["cat"] in ("FROZEN_FOOD", "PHARMACEUTICALS") else "FLATBED"])
        s = sh["api"].post("/api/v1/shipments", _shipment_body(frm, to, sh["cat"], cat, rnd.randint(2000, 14000), days_ahead=1.5))
        fr = sh["api"].post("/api/v1/freight-requests", {"shipment_id": s["id"], "quote_deadline_hours": 72})
        if k % 3 != 2:
            for c in rnd.sample(carriers, 3):
                c["owner"].post(f"/api/v1/freight-requests/{fr['id']}/offers",
                                {"amount": int(float(s["weight_kg"]) * rnd.uniform(13, 21)), "vehicle_category": cat}, ok=(201, 422, 409))
        counts["MARKETPLACE"] = counts.get("MARKETPLACE", 0) + 1
        i += 1
    for _ in range(n(4)):
        sh = shippers[i % len(shippers)]
        frm, to = lane(i)
        sh["api"].post("/api/v1/shipments", _shipment_body(frm, to, sh["cat"], "HEAVY_TRUCK", rnd.randint(5000, 15000), days_ahead=4))
        counts["DRAFT"] = counts.get("DRAFT", 0) + 1
        i += 1
    for _ in range(n(2)):
        sh, c = pick(i)
        s = _book(sh, c, *lane(i), "HEAVY_TRUCK", 10000, [])
        sh["api"].post(f"/api/v1/shipments/{s['id']}/cancel", {"reason": "Customer order cancelled"})
        counts["CANCELLED"] = counts.get("CANCELLED", 0) + 1
        i += 1
    # an active breakdown on the first carrier's busiest lane, with a provider en route
    c = carriers[0]
    sh = shippers[0]
    s = _book(sh, c, "Karachi", "Lahore", "HEAVY_TRUCK", 14000, [])
    res = assign_trip(c, s, "HEAVY_TRUCK")
    if res:
        t, d = res
        progress(c, t, d, "IN_TRANSIT")
        lat, lon = city_center("Hyderabad")  # type: ignore[misc]
        client.post("/api/v1/tracking/locations", headers={"X-API-Key": c["sim_key"]}, json={"points": [{
            "vehicle_id": t["vehicle_id"], "lat": lat + 0.12, "lon": lon - 0.05, "recorded_at": _now().isoformat(),
            "speed_kph": 0, "accuracy_m": 9, "source": "SIMULATED", "telemetry": {"engine_status": "FAULT"}}]})
        # explicit location: with EVENT_BUS=kafka the GPS point above is processed asynchronously
        inc = c["owner"].post("/api/v1/incidents", {"category": "ENGINE_FAILURE", "vehicle_id": t["vehicle_id"],
                                                    "description": "Engine overheating, white smoke, stopped on hard shoulder",
                                                    "cargo_at_risk": True, "location": {"lat": lat + 0.12, "lon": lon - 0.05}})
        provs = c["owner"].get(f"/api/v1/incidents/{inc['id']}/providers")
        if provs:
            c["owner"].post(f"/api/v1/incidents/{inc['id']}/roadside-requests",
                            {"service_category": "MECHANICAL", "provider_ids": [p["provider_id"] for p in provs[:2]]})
        counts["INCIDENT"] = 1
    # one open preventive work order
    c = carriers[1]
    v = next(x for x in c["vehicles"] if x["id"] not in used_v)
    c["owner"].post("/api/v1/maintenance/orders", {"vehicle_id": v["id"], "kind": "PREVENTIVE", "workshop_name": "Ravi Road Workshop",
                                                   "description": "10,000 km service: oil, filters, brake check"})
    for c in carriers:
        c["owner"].post("/api/v1/maintenance/alerts/evaluate")
        for v in c["vehicles"][:4]:
            odo = float(c["owner"].get(f"/api/v1/vehicles/{v['id']}")["odometer_km"])
            for j in range(3):
                odo += rnd.randint(650, 900)
                c["owner"].post("/api/v1/maintenance/fuel", {"vehicle_id": v["id"], "filled_at": (_now() - timedelta(days=9 - 3 * j)).isoformat(),
                                                             "litres": rnd.randint(170, 230), "price_per_litre": 283.6,
                                                             "odometer_km": odo, "city": c["city"], "station": "Highway fuel station"})
    admin.get("/api/v1/admin/system-health")
    return counts


def _backdate(shipment_id: str, days: int) -> None:
    """Demo-only: move a completed shipment's history into the past so dashboards show a realistic spread."""
    shift = f"interval '{int(days)} days'"
    with session_scope() as db:
        db.execute(text(f"""UPDATE shipments SET created_at = created_at - {shift}, booked_at = booked_at - {shift},
                            picked_up_at = picked_up_at - {shift}, delivered_at = delivered_at - {shift},
                            completed_at = completed_at - {shift} WHERE id = :s"""), {"s": shipment_id})  # noqa: S608
        db.execute(text(f"UPDATE shipment_events SET occurred_at = occurred_at - {shift} WHERE shipment_id = :s"), {"s": shipment_id})  # noqa: S608
        db.execute(text(f"""UPDATE trips SET planned_start_at = planned_start_at - {shift}, planned_pickup_at = planned_pickup_at - {shift},
                            planned_delivery_at = planned_delivery_at - {shift}, actual_start_at = actual_start_at - {shift},
                            actual_pickup_at = actual_pickup_at - {shift}, actual_delivery_at = actual_delivery_at - {shift},
                            completed_at = completed_at - {shift} WHERE shipment_id = :s"""), {"s": shipment_id})  # noqa: S608
        db.execute(text(f"""UPDATE vehicle_reservations SET period = tstzrange(lower(period) - {shift}, upper(period) - {shift})
                            WHERE trip_id IN (SELECT id FROM trips WHERE shipment_id = :s) AND NOT active"""), {"s": shipment_id})  # noqa: S608
        db.execute(text(f"""UPDATE invoices SET issued_at = issued_at - {shift}, due_at = due_at - {shift} WHERE shipment_id = :s"""),  # noqa: S608
                   {"s": shipment_id})
