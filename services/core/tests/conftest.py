"""Test harness: real PostgreSQL/PostGIS + Redis (docker compose), schema built by Alembic migrations, inline event bus.

Every test starts from empty tables. Helpers create organisations/users through the public API wherever possible so
tests exercise the same code paths as clients.
"""
from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from typing import Any

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://roados:roados@localhost:55432/roados_test")
os.environ["ROADOS_ENV"] = "test"
os.environ["EVENT_BUS"] = "inline"
os.environ.setdefault("REDIS_URL", "redis://localhost:56379/15")
os.environ.setdefault("OSRM_URL", "")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from alembic import command
from alembic.config import Config
from roados.config import get_settings
from roados.db import get_engine, reset_engine, session_scope

HERE = os.path.dirname(__file__)
PASSWORD = "Str0ng!Passw0rd"


@pytest.fixture(scope="session", autouse=True)
def _schema() -> Iterator[None]:
    get_settings.cache_clear()
    reset_engine()
    with get_engine().begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.execute(text("GRANT ALL ON SCHEMA public TO public"))
    cfg = Config(os.path.join(HERE, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "..", "alembic"))
    command.upgrade(cfg, "head")
    from roados.platform.rbac_sync import sync_rbac

    with session_scope() as db:
        sync_rbac(db)
    yield
    reset_engine()


_KEEP = {"roles", "permissions", "role_permissions", "alembic_version", "spatial_ref_sys"}


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    with get_engine().begin() as c:
        tables = [r[0] for r in c.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT LIKE 'vehicle_locations_p%'"))]
        tables = [t for t in tables if t not in _KEEP]
        c.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))
    try:
        from roados.platform.redis_client import get_redis

        get_redis().flushdb()
    except Exception:  # noqa: BLE001
        pass
    yield


@pytest.fixture(scope="session")
def app():
    from roados.app import create_app

    return create_app()


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


class Actor:
    """A signed-in user acting in one organisation."""

    def __init__(self, client: TestClient, token: str, org_id: str | None, user_id: str, email: str):
        self.client, self.token, self.org_id, self.user_id, self.email = client, token, org_id, user_id, email

    @property
    def headers(self) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self.token}"}
        if self.org_id:
            h["X-Org-Id"] = self.org_id
        return h

    def get(self, url: str, **kw: Any):
        return self.client.get(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    def post(self, url: str, json: Any = None, **kw: Any):
        return self.client.post(url, json=json, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    def put(self, url: str, json: Any = None, **kw: Any):
        return self.client.put(url, json=json, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    def patch(self, url: str, json: Any = None, **kw: Any):
        return self.client.patch(url, json=json, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    def delete(self, url: str, **kw: Any):
        return self.client.delete(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)


def register(client: TestClient, org_type: str | None, name: str | None = None, city: str = "Karachi",
             email: str | None = None) -> Actor:
    email = email or f"user-{uuid.uuid4().hex[:8]}@roados-test.pk"
    body: dict[str, Any] = {"email": email, "password": PASSWORD, "full_name": "Test User"}
    if org_type:
        body["organization"] = {"name": name or f"{org_type.title()} {uuid.uuid4().hex[:5]}", "type": org_type,
                                "city": city}
    r = client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    return Actor(client, tok, str(me["active_org_id"]) if me["active_org_id"] else None, me["user"]["id"], email)


def approve(org_id: str) -> None:
    with session_scope() as db:
        db.execute(text("UPDATE organizations SET status='ACTIVE', approved_at=now() WHERE id=:id"), {"id": org_id})


def make_platform_admin(client: TestClient) -> Actor:
    from roados.modules.identity import service as identity
    from roados.modules.organizations.models import MemberRole, Organization, OrganizationMember

    email = f"admin-{uuid.uuid4().hex[:6]}@roados-test.pk"
    with session_scope() as db:
        user = identity.create_user(db, email=email, password=PASSWORD, full_name="Platform Admin", verified=True)
        org = Organization(name="RoadOS Platform", slug=f"platform-{uuid.uuid4().hex[:6]}", type="PLATFORM", status="ACTIVE")
        db.add(org)
        db.flush()
        m = OrganizationMember(org_id=org.id, user_id=user.id)
        m.roles = [MemberRole(role_code="PLATFORM_ADMIN")]
        db.add(m)
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    tok = r.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    return Actor(client, tok, me["active_org_id"], me["user"]["id"], email)


def add_member(client: TestClient, owner: Actor, roles: list[str]) -> Actor:
    """Invite + accept through the API; returns the new member signed in to the owner's organisation."""
    email = f"member-{uuid.uuid4().hex[:6]}@roados-test.pk"
    r = owner.post("/api/v1/organizations/me/invitations", json={"email": email, "roles": roles})
    assert r.status_code == 201, r.text
    from roados.modules.notifications.models import Notification

    with session_scope() as db:
        body = db.execute(text("SELECT body FROM notifications WHERE recipient_email=:e ORDER BY created_at DESC LIMIT 1"),
                          {"e": email}).scalar_one()
    token = body.split("token=")[1].split()[0]
    r = client.post("/api/v1/invitations/accept", json={"token": token, "full_name": "Member", "password": PASSWORD})
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    _ = Notification
    return Actor(client, tok, owner.org_id, me["user"]["id"], email)


# ------------------------------------------------------------------------------------------------ world builder
from datetime import UTC, datetime, timedelta  # noqa: E402

KHI = {"lat": 24.8607, "lon": 67.0011}
LHE = {"lat": 31.5204, "lon": 74.3587}


def now() -> datetime:
    return datetime.now(UTC)


def make_vehicle(carrier: Actor, code: str = "TRK-101", category: str = "HEAVY_TRUCK", capacity: int = 20000,
                 city: str = "Karachi", **extra: Any) -> dict:
    body = {"fleet_code": code, "registration_number": f"TLX-{uuid.uuid4().hex[:6].upper()}", "make": "Hino",
            "model": "500", "year": 2021, "category": category, "capacity_kg": capacity, "home_city": city,
            "odometer_km": 120000, "tank_capacity_l": 300,
            "registration_expiry": (now() + timedelta(days=365)).date().isoformat(),
            "insurance_expiry": (now() + timedelta(days=365)).date().isoformat(), **extra}
    r = carrier.post("/api/v1/vehicles", body)
    assert r.status_code == 201, r.text
    return r.json()


def make_driver(client: TestClient, carrier: Actor, code: str = "D-001", licence: str = "HTV",
                with_login: bool = True) -> tuple[dict, Actor | None]:
    email = f"driver-{uuid.uuid4().hex[:6]}@roados-test.pk"
    body: dict[str, Any] = {"employee_code": code, "full_name": f"Driver {code}", "phone": "+923001234567",
                            "licence_number": f"LIC-{uuid.uuid4().hex[:8]}", "licence_category": licence,
                            "licence_expiry": (now() + timedelta(days=700)).date().isoformat(), "home_city": "Karachi"}
    if with_login:
        body["login"] = {"email": email, "password": PASSWORD}
    r = carrier.post("/api/v1/drivers", body)
    assert r.status_code == 201, r.text
    actor = None
    if with_login:
        tok = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
        actor = Actor(client, tok, carrier.org_id, me["user"]["id"], email)
    return r.json(), actor


def shipment_body(**over: Any) -> dict:
    body = {"pickup": {"address": "SITE Area, Karachi", "city": "Karachi", "location": KHI,
                       "contact_name": "Dock A", "contact_phone": "+922100000000"},
            "delivery": {"address": "Sundar Industrial Estate, Lahore", "city": "Lahore", "location": LHE},
            "pickup_window_start": (now() + timedelta(hours=2)).isoformat(),
            "pickup_window_end": (now() + timedelta(hours=6)).isoformat(),
            "delivery_deadline": (now() + timedelta(days=3)).isoformat(),
            "cargo_category": "TEXTILES", "cargo_description": "Cotton yarn bales", "weight_kg": 12000,
            "vehicle_category_required": "HEAVY_TRUCK", "budget_amount": 250000,
            "recipient_name": "Receiving", "recipient_email": "receiving@roados-test.pk",
            "items": [{"description": "Yarn bale", "quantity": 120, "weight_kg": 100}]}
    body.update(over)
    return body


def make_world(client: TestClient) -> dict:
    shipper = register(client, "SHIPPER", name="Acme Textiles", city="Karachi")
    approve(shipper.org_id)  # type: ignore[arg-type]
    carrier = register(client, "CARRIER", name="Indus Freight", city="Karachi")
    approve(carrier.org_id)  # type: ignore[arg-type]
    vehicle = make_vehicle(carrier)
    driver, driver_actor = make_driver(client, carrier)
    return {"shipper": shipper, "carrier": carrier, "vehicle": vehicle, "driver": driver, "driver_actor": driver_actor}


def book_shipment(w: dict, price: int = 230000) -> dict:
    """Marketplace path: create -> publish -> offer -> accept. Returns the shipment JSON (AWAITING_ASSIGNMENT)."""
    s = w["shipper"].post("/api/v1/shipments", shipment_body()).json()
    fr = w["shipper"].post("/api/v1/freight-requests", {"shipment_id": s["id"]})
    assert fr.status_code == 201, fr.text
    offer = w["carrier"].post(f"/api/v1/freight-requests/{fr.json()['id']}/offers",
                              {"amount": price, "vehicle_category": "HEAVY_TRUCK"})
    assert offer.status_code == 201, offer.text
    acc = w["shipper"].post(f"/api/v1/offers/{offer.json()['id']}/accept")
    assert acc.status_code == 200, acc.text
    return w["shipper"].get(f"/api/v1/shipments/{s['id']}").json()


def assign(w: dict, shipment_id: str, vehicle_id: str | None = None, driver_id: str | None = None,
           start_h: float = 0, hours: float = 30):
    return w["carrier"].post("/api/v1/trips", {
        "shipment_id": shipment_id, "vehicle_id": vehicle_id or w["vehicle"]["id"],
        "driver_id": driver_id or w["driver"]["id"],
        "planned_start_at": (now() + timedelta(hours=start_h)).isoformat(),
        "planned_pickup_at": (now() + timedelta(hours=start_h + 1)).isoformat(),
        "planned_delivery_at": (now() + timedelta(hours=start_h + hours)).isoformat()})


def api_key(carrier: Actor, scopes: list[str] | None = None) -> str:
    r = carrier.post("/api/v1/api-keys", {"name": "telematics", "scopes": scopes or ["tracking:ingest", "simulation:read"]})
    assert r.status_code == 201, r.text
    return r.json()["key"]
