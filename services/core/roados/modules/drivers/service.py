"""Drivers: profiles, licences, availability, documents, reservations and performance."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import UploadFile
from psycopg.types.range import Range
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from roados.modules.drivers.models import Driver, DriverAvailability, DriverDocument, DriverReservation
from roados.platform import storage
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, NotFound, ValidationFailed
from roados.platform.rbac import OrgType, P, Role
from roados.platform.tx import audit


def _now() -> datetime:
    return datetime.now(UTC)


def get_owned(db: Session, p: Principal, driver_id: uuid.UUID, lock: bool = False) -> Driver:
    q = select(Driver).where(Driver.id == driver_id)
    if lock:
        q = q.with_for_update()
    d = db.execute(q).scalar_one_or_none()
    if d is None or (d.org_id != p.org_id and not p.is_platform_admin):
        raise NotFound("Driver not found")
    return d


def get(db: Session, driver_id: uuid.UUID, lock: bool = False) -> Driver:
    q = select(Driver).where(Driver.id == driver_id)
    if lock:
        q = q.with_for_update()
    d = db.execute(q).scalar_one_or_none()
    if d is None:
        raise NotFound("Driver not found")
    return d


def for_user(db: Session, p: Principal) -> Driver:
    d = db.execute(select(Driver).where(Driver.user_id == p.user_id, Driver.org_id == p.org_id)).scalar_one_or_none()
    if d is None:
        raise NotFound("No driver profile is linked to your account in this organisation", code="NOT_A_DRIVER")
    return d


def list_drivers(db: Session, p: Principal, *, availability: str | None, q: str | None) -> list[Driver]:
    p.require(P.DRIVERS_READ)
    stmt = select(Driver).where(Driver.org_id == p.require_org(OrgType.CARRIER))
    if availability:
        stmt = stmt.where(Driver.availability == availability)
    if q:
        stmt = stmt.where(Driver.full_name.ilike(f"%{q}%") | Driver.employee_code.ilike(f"%{q}%"))
    return list(db.execute(stmt.order_by(Driver.full_name)).scalars())


def create_driver(db: Session, p: Principal, data: dict[str, Any], login: dict | None) -> Driver:
    """Create a driver; optionally a login (user + DRIVER membership) so they can use the driver app."""
    p.require(P.DRIVERS_MANAGE)
    org_id = p.require_active_org(OrgType.CARRIER)
    if data["licence_category"] not in ("LTV", "HTV", "PSV"):
        raise ValidationFailed("licence_category must be LTV, HTV or PSV")
    if db.execute(select(Driver.id).where(Driver.org_id == org_id, Driver.employee_code == data["employee_code"])).first():
        raise Conflict("Employee code already exists", code="EMPLOYEE_CODE_TAKEN")
    if db.execute(select(Driver.id).where(Driver.org_id == org_id, Driver.licence_number == data["licence_number"])).first():
        raise Conflict("Licence number already registered", code="LICENCE_TAKEN")
    if data.get("assigned_vehicle_id"):
        from roados.modules.fleet.service import get_owned as get_vehicle

        get_vehicle(db, p, data["assigned_vehicle_id"])
    d = Driver(org_id=org_id, **data)
    if login:
        from roados.modules.identity import service as identity
        from roados.modules.organizations import service as orgs

        user = identity.find_user_by_email(db, login["email"])
        if user is None:
            user = identity.create_user(db, email=login["email"], password=login["password"], full_name=d.full_name,
                                        phone=d.phone, verified=True)
        elif db.execute(select(Driver.id).where(Driver.user_id == user.id)).first():
            raise Conflict("This account is already linked to a driver")
        orgs.add_member(db, org_id, user, [Role.DRIVER])
        d.user_id = user.id
    db.add(d)
    db.flush()
    if d.assigned_vehicle_id:
        from roados.modules.fleet.models import Vehicle

        v = db.get(Vehicle, d.assigned_vehicle_id)
        if v is not None:
            v.current_driver_id = d.id
    audit(db, p, "driver.created", "driver", d.id, {"employee_code": d.employee_code, "has_login": bool(login)})
    return d


def update_driver(db: Session, p: Principal, driver_id: uuid.UUID, changes: dict[str, Any]) -> Driver:
    p.require(P.DRIVERS_MANAGE)
    d = get_owned(db, p, driver_id, lock=True)
    if changes.get("employment_status") in ("SUSPENDED", "TERMINATED") and active_reservations(db, d.id):
        raise Conflict("Driver has upcoming or active trips; reassign them first", code="DRIVER_HAS_TRIPS")
    for k, v in changes.items():
        setattr(d, k, v)
    if "assigned_vehicle_id" in changes and changes["assigned_vehicle_id"]:
        from roados.modules.fleet.service import get_owned as get_vehicle

        get_vehicle(db, p, changes["assigned_vehicle_id"]).current_driver_id = d.id
    audit(db, p, "driver.updated", "driver", d.id, changes)
    return d


def add_unavailability(db: Session, p: Principal, driver_id: uuid.UUID, kind: str, start: datetime, end: datetime,
                       note: str | None) -> DriverAvailability:
    p.require(P.DRIVERS_MANAGE)
    d = get_owned(db, p, driver_id)
    if end <= start:
        raise ValidationFailed("End must be after start")
    a = DriverAvailability(org_id=d.org_id, driver_id=d.id, kind=kind, period=Range(start, end, "[)"), note=note)
    db.add(a)
    db.flush()
    return a


def eligibility_issues(db: Session, d: Driver, *, vehicle_category: str, start: datetime, end: datetime) -> list[str]:
    from roados.modules.fleet.service import REQUIRED_LICENCE

    issues = []
    if d.employment_status != "ACTIVE":
        issues.append(f"Driver is {d.employment_status.lower()}")
    if d.availability == "OFF_DUTY":
        issues.append("Driver is off duty")
    if d.licence_expiry < end.date():
        issues.append(f"Licence expires {d.licence_expiry.isoformat()} before the trip ends")
    if d.licence_category not in REQUIRED_LICENCE.get(vehicle_category, {"HTV"}):
        issues.append(f"{d.licence_category} licence is not valid for a {vehicle_category.replace('_', ' ').lower()}")
    leave = db.execute(text("SELECT kind FROM driver_availability WHERE driver_id = :d AND period && tstzrange(:s, :e)"),
                       {"d": d.id, "s": start, "e": end}).first()
    if leave:
        issues.append(f"Driver is on {leave.kind.lower().replace('_', ' ')} during the trip")
    return issues


def reserve(db: Session, d: Driver, *, start: datetime, end: datetime, trip_id: uuid.UUID | None,
            saga_id: uuid.UUID | None) -> DriverReservation:
    r = DriverReservation(org_id=d.org_id, driver_id=d.id, trip_id=trip_id, saga_id=saga_id, period=Range(start, end, "[)"))
    try:
        with db.begin_nested():
            db.add(r)
            db.flush()
    except IntegrityError as e:
        raise Conflict(f"Driver {d.full_name} already has an overlapping trip", code="DRIVER_DOUBLE_BOOKED",
                       details={"driver_id": str(d.id)}) from e
    return r


def release(db: Session, *, trip_id: uuid.UUID | None = None, saga_id: uuid.UUID | None = None, reason: str) -> int:
    q = update(DriverReservation).where(DriverReservation.active.is_(True))
    q = q.where(DriverReservation.trip_id == trip_id) if trip_id else q.where(DriverReservation.saga_id == saga_id)
    return db.execute(q.values(active=False, released_at=_now(), release_reason=reason)).rowcount or 0


def attach_trip(db: Session, saga_id: uuid.UUID, trip_id: uuid.UUID) -> None:
    db.execute(update(DriverReservation).where(DriverReservation.saga_id == saga_id).values(trip_id=trip_id))


def active_reservations(db: Session, driver_id: uuid.UUID) -> int:
    return int(db.execute(select(func.count()).select_from(DriverReservation).where(
        DriverReservation.driver_id == driver_id, DriverReservation.active.is_(True))).scalar_one())


def add_document(db: Session, p: Principal, driver_id: uuid.UUID, *, doc_type: str, number: str | None,
                 expires_at: date | None, file: UploadFile | None) -> DriverDocument:
    p.require(P.DRIVERS_MANAGE)
    d = get_owned(db, p, driver_id)
    stored = storage.store(file, org_id=d.org_id, area=f"drivers/{d.id}") if file else None
    doc = DriverDocument(org_id=d.org_id, driver_id=d.id, doc_type=doc_type, number=number, expires_at=expires_at,
                         file_key=stored.key if stored else None, file_name=stored.file_name if stored else None,
                         content_type=stored.content_type if stored else None)
    if doc_type == "LICENCE" and expires_at:
        d.licence_expiry = expires_at
    db.add(doc)
    db.flush()
    audit(db, p, "driver.document_added", "driver_document", doc.id, {"doc_type": doc_type})
    return doc


def documents(db: Session, p: Principal, driver_id: uuid.UUID) -> list[DriverDocument]:
    d = get_owned(db, p, driver_id)
    return list(db.execute(select(DriverDocument).where(DriverDocument.driver_id == d.id)).scalars())


def performance(db: Session, driver_id: uuid.UUID) -> dict:
    row = db.execute(text("""
        SELECT count(*) FILTER (WHERE t.status = 'COMPLETED') AS completed,
               count(*) FILTER (WHERE t.status = 'COMPLETED' AND t.actual_delivery_at <= t.planned_delivery_at) AS on_time,
               count(*) FILTER (WHERE t.status = 'REJECTED') AS rejected,
               COALESCE(sum(t.planned_distance_m) FILTER (WHERE t.status = 'COMPLETED'), 0) AS distance_m
        FROM trips t WHERE t.driver_id = :d"""), {"d": driver_id}).one()
    incidents = db.execute(text("SELECT count(*) FROM incidents WHERE driver_id = :d"), {"d": driver_id}).scalar_one()
    inspections = db.execute(text("SELECT count(*) FROM vehicle_inspections WHERE driver_id = :d"), {"d": driver_id}).scalar_one()
    completed = int(row.completed)
    return {"completed_trips": completed, "on_time_trips": int(row.on_time),
            "on_time_rate_pct": round(int(row.on_time) / completed * 100, 1) if completed else None,
            "rejected_trips": int(row.rejected), "distance_km": round(int(row.distance_m) / 1000),
            "incidents": int(incidents), "inspections": int(inspections)}


def driver_out(d: Driver) -> dict:
    nid = d.national_id
    return {**{c: getattr(d, c) for c in (
        "id", "org_id", "user_id", "employee_code", "full_name", "phone", "licence_number", "licence_category",
        "licence_expiry", "employment_status", "availability", "assigned_vehicle_id", "home_city", "hired_on", "rating",
        "notes", "created_at")},
        # national ID is masked in API responses
        "national_id_masked": f"*****-*******-{nid[-1]}" if nid else None,
        "licence_expiring_soon": (d.licence_expiry - date.today()).days <= 30}
