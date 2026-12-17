"""Fleet: vehicles, trailers, documents, inspections, status history, reservations, utilisation."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import UploadFile
from psycopg.types.range import Range
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from roados.modules.fleet.models import (
    Trailer,
    Vehicle,
    VehicleDocument,
    VehicleInspection,
    VehicleReservation,
    VehicleStatusHistory,
)
from roados.platform import storage
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, NotFound, ValidationFailed
from roados.platform.events import emit
from roados.platform.geo import point, to_latlon
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit

CATEGORIES = ("PICKUP", "SMALL_TRUCK", "MEDIUM_TRUCK", "HEAVY_TRUCK", "FLATBED", "CONTAINER_CARRIER",
              "REFRIGERATED", "TANKER", "SPECIALIZED")
STATUSES = ("AVAILABLE", "ASSIGNED", "IN_TRANSIT", "LOADING", "UNLOADING", "MAINTENANCE", "BREAKDOWN", "OUT_OF_SERVICE")
UNAVAILABLE = {"MAINTENANCE", "BREAKDOWN", "OUT_OF_SERVICE"}

# Which vehicle categories can carry a load that requires a given category.
_COMPATIBLE: dict[str, set[str]] = {
    "PICKUP": {"PICKUP", "SMALL_TRUCK"},
    "SMALL_TRUCK": {"SMALL_TRUCK", "MEDIUM_TRUCK"},
    "MEDIUM_TRUCK": {"MEDIUM_TRUCK", "HEAVY_TRUCK"},
    "HEAVY_TRUCK": {"HEAVY_TRUCK"},
    "FLATBED": {"FLATBED"},
    "CONTAINER_CARRIER": {"CONTAINER_CARRIER", "FLATBED"},
    "REFRIGERATED": {"REFRIGERATED"},
    "TANKER": {"TANKER"},
    "SPECIALIZED": {"SPECIALIZED"},
}
# Pakistani licence classes: LTV (light transport) / HTV (heavy transport).
REQUIRED_LICENCE: dict[str, set[str]] = {c: {"HTV"} for c in CATEGORIES} | {"PICKUP": {"LTV", "HTV"},
                                                                           "SMALL_TRUCK": {"LTV", "HTV"}}
INSPECTION_ITEMS = ("brakes", "tyres", "lights", "steering", "horn", "mirrors", "fluids", "load_securing",
                    "fire_extinguisher", "documents")


def _now() -> datetime:
    return datetime.now(UTC)


def compatible_categories(required: str) -> set[str]:
    return _COMPATIBLE.get(required, {required})


def get_owned(db: Session, p: Principal, vehicle_id: uuid.UUID, lock: bool = False) -> Vehicle:
    q = select(Vehicle).where(Vehicle.id == vehicle_id)
    if lock:
        q = q.with_for_update()
    v = db.execute(q).scalar_one_or_none()
    if v is None or (v.org_id != p.org_id and not p.is_platform_admin):
        raise NotFound("Vehicle not found")
    return v


def get(db: Session, vehicle_id: uuid.UUID, lock: bool = False) -> Vehicle:
    q = select(Vehicle).where(Vehicle.id == vehicle_id)
    if lock:
        q = q.with_for_update()
    v = db.execute(q).scalar_one_or_none()
    if v is None:
        raise NotFound("Vehicle not found")
    return v


def list_vehicles(db: Session, p: Principal, *, status: str | None, category: str | None, q: str | None) -> list[Vehicle]:
    p.require(P.FLEET_READ)
    stmt = select(Vehicle)
    if not p.is_platform_admin:
        stmt = stmt.where(Vehicle.org_id == p.require_org(OrgType.CARRIER))
    if status:
        stmt = stmt.where(Vehicle.status == status)
    if category:
        stmt = stmt.where(Vehicle.category == category)
    if q:
        stmt = stmt.where(Vehicle.fleet_code.ilike(f"%{q}%") | Vehicle.registration_number.ilike(f"%{q}%"))
    return list(db.execute(stmt.order_by(Vehicle.fleet_code).limit(1000)).scalars())


def create_vehicle(db: Session, p: Principal, data: dict[str, Any]) -> Vehicle:
    p.require(P.FLEET_MANAGE)
    org_id = p.require_active_org(OrgType.CARRIER)
    if data["category"] not in CATEGORIES:
        raise ValidationFailed("Unknown vehicle category")
    reg = data["registration_number"].upper().strip()
    if db.execute(select(Vehicle.id).where(Vehicle.registration_number == reg)).first():
        raise Conflict("A vehicle with this registration number already exists", code="REGISTRATION_TAKEN")
    if db.execute(select(Vehicle.id).where(Vehicle.org_id == org_id, Vehicle.fleet_code == data["fleet_code"])).first():
        raise Conflict("Fleet code already used in your fleet", code="FLEET_CODE_TAKEN")
    home = data.pop("home_location", None)
    if home is None and data.get("home_city"):
        from roados.modules.routing.service import city_center

        c = city_center(data["home_city"])
        home = {"lat": c[0], "lon": c[1]} if c else None
    v = Vehicle(org_id=org_id, **{**data, "registration_number": reg},
                home_location=point(home["lat"], home["lon"]) if home else None)
    db.add(v)
    db.flush()
    db.add(VehicleStatusHistory(org_id=org_id, vehicle_id=v.id, from_status=None, to_status=v.status,
                                reason="Registered", changed_by=p.user_id))
    audit(db, p, "vehicle.created", "vehicle", v.id, {"fleet_code": v.fleet_code, "registration": reg})
    return v


def update_vehicle(db: Session, p: Principal, vehicle_id: uuid.UUID, changes: dict[str, Any]) -> Vehicle:
    p.require(P.FLEET_MANAGE)
    v = get_owned(db, p, vehicle_id, lock=True)
    if "odometer_km" in changes and changes["odometer_km"] is not None and changes["odometer_km"] < v.odometer_km:
        raise ValidationFailed("Odometer cannot go backwards", code="ODOMETER_DECREASE")
    for k, val in changes.items():
        setattr(v, k, val)
    audit(db, p, "vehicle.updated", "vehicle", v.id, changes)
    return v


def set_status(db: Session, v: Vehicle, to: str, *, reason: str | None, user_id: uuid.UUID | None = None,
               related_type: str | None = None, related_id: Any = None) -> None:
    if to not in STATUSES:
        raise ValidationFailed("Unknown vehicle status")
    if v.status == to:
        return
    frm = v.status
    v.status = to
    db.add(VehicleStatusHistory(org_id=v.org_id, vehicle_id=v.id, from_status=frm, to_status=to, reason=reason,
                                changed_by=user_id, related_type=related_type,
                                related_id=str(related_id) if related_id else None))
    emit(db, "VehicleStatusChanged", {"vehicle_id": v.id, "org_id": v.org_id, "from_status": frm, "to_status": to,
                                      "reason": reason}, aggregate_type="vehicle", aggregate_id=v.id, tenant_id=v.org_id)


def change_status_manual(db: Session, p: Principal, vehicle_id: uuid.UUID, to: str, reason: str) -> Vehicle:
    """Fleet manager marks a vehicle out of service / back in service. Operational statuses (IN_TRANSIT, LOADING...)
    are driven by trips, not set by hand."""
    p.require(P.FLEET_MANAGE)
    v = get_owned(db, p, vehicle_id, lock=True)
    if to not in ("AVAILABLE", "OUT_OF_SERVICE", "MAINTENANCE"):
        raise ValidationFailed("Only AVAILABLE, MAINTENANCE or OUT_OF_SERVICE can be set manually")
    if to == "AVAILABLE" and v.status in ("IN_TRANSIT", "LOADING", "UNLOADING"):
        raise Conflict("Vehicle is on an active trip")
    if to != "AVAILABLE" and v.status in ("IN_TRANSIT", "LOADING", "UNLOADING"):
        raise Conflict("Vehicle is on an active trip; report an incident instead", code="VEHICLE_ON_TRIP")
    set_status(db, v, to, reason=reason, user_id=p.user_id)
    audit(db, p, "vehicle.status_changed", "vehicle", v.id, {"to": to, "reason": reason})
    return v


def status_history(db: Session, p: Principal, vehicle_id: uuid.UUID) -> list[VehicleStatusHistory]:
    v = get_owned(db, p, vehicle_id)
    return list(db.execute(select(VehicleStatusHistory).where(VehicleStatusHistory.vehicle_id == v.id)
                           .order_by(VehicleStatusHistory.created_at.desc()).limit(200)).scalars())


# ----------------------------------------------------------------------------------------- eligibility
def eligibility_issues(v: Vehicle, *, category_required: str, weight_kg: Decimal, hazardous: bool,
                       until: datetime | None) -> list[str]:
    issues = []
    if v.status in UNAVAILABLE:
        issues.append(f"Vehicle is {v.status.replace('_', ' ').lower()}")
    if v.category not in compatible_categories(category_required):
        issues.append(f"{v.category} cannot serve a {category_required} load")
    if v.capacity_kg < weight_kg:
        issues.append(f"Capacity {v.capacity_kg} kg < cargo {weight_kg} kg")
    if hazardous and "NO_HAZMAT" in (v.restrictions or []):
        issues.append("Vehicle is restricted from hazardous cargo")
    check = (until or _now()).date()
    for label, exp in (("Registration", v.registration_expiry), ("Insurance", v.insurance_expiry),
                       ("Fitness certificate", v.fitness_expiry), ("Route permit", v.route_permit_expiry)):
        if exp is not None and exp < check:
            issues.append(f"{label} expired on {exp.isoformat()}")
    return issues


# ---------------------------------------------------------------------------------------- reservations
def reserve(db: Session, v: Vehicle, *, start: datetime, end: datetime, trip_id: uuid.UUID | None,
            saga_id: uuid.UUID | None) -> VehicleReservation:
    """Insert an active reservation. The EXCLUDE constraint rejects any overlap atomically, even across
    concurrent transactions."""
    r = VehicleReservation(org_id=v.org_id, vehicle_id=v.id, trip_id=trip_id, saga_id=saga_id,
                           period=Range(start, end, "[)"))
    try:
        with db.begin_nested():
            db.add(r)
            db.flush()
    except IntegrityError as e:
        raise Conflict(f"Vehicle {v.fleet_code} is already reserved for an overlapping trip",
                       code="VEHICLE_DOUBLE_BOOKED", details={"vehicle_id": str(v.id)}) from e
    return r


def release(db: Session, *, trip_id: uuid.UUID | None = None, saga_id: uuid.UUID | None = None, reason: str) -> int:
    q = update(VehicleReservation).where(VehicleReservation.active.is_(True))
    q = q.where(VehicleReservation.trip_id == trip_id) if trip_id else q.where(VehicleReservation.saga_id == saga_id)
    return db.execute(q.values(active=False, released_at=_now(), release_reason=reason)).rowcount or 0


def attach_trip(db: Session, saga_id: uuid.UUID, trip_id: uuid.UUID) -> None:
    db.execute(update(VehicleReservation).where(VehicleReservation.saga_id == saga_id).values(trip_id=trip_id))


def upcoming_reservations(db: Session, vehicle_id: uuid.UUID) -> list[VehicleReservation]:
    return list(db.execute(select(VehicleReservation).where(
        VehicleReservation.vehicle_id == vehicle_id, VehicleReservation.active.is_(True))).scalars())


# ---------------------------------------------------------------------------------------- documents
def add_document(db: Session, p: Principal, vehicle_id: uuid.UUID, *, doc_type: str, number: str | None,
                 issued_at: date | None, expires_at: date | None, file: UploadFile | None) -> VehicleDocument:
    p.require(P.FLEET_MANAGE)
    v = get_owned(db, p, vehicle_id)
    stored = storage.store(file, org_id=v.org_id, area=f"vehicles/{v.id}") if file else None
    d = VehicleDocument(org_id=v.org_id, vehicle_id=v.id, doc_type=doc_type, number=number, issued_at=issued_at,
                        expires_at=expires_at, file_key=stored.key if stored else None,
                        file_name=stored.file_name if stored else None,
                        content_type=stored.content_type if stored else None)
    db.add(d)
    field = {"REGISTRATION": "registration_expiry", "INSURANCE": "insurance_expiry", "FITNESS": "fitness_expiry",
             "ROUTE_PERMIT": "route_permit_expiry"}.get(doc_type)
    if field and expires_at:
        setattr(v, field, expires_at)
    if doc_type == "INSURANCE" and number:
        v.insurance_policy_number = number
    db.flush()
    audit(db, p, "vehicle.document_added", "vehicle_document", d.id, {"doc_type": doc_type, "expires_at": expires_at})
    return d


def documents(db: Session, p: Principal, vehicle_id: uuid.UUID) -> list[VehicleDocument]:
    v = get_owned(db, p, vehicle_id)
    return list(db.execute(select(VehicleDocument).where(VehicleDocument.vehicle_id == v.id)
                           .order_by(VehicleDocument.expires_at)).scalars())


# --------------------------------------------------------------------------------------- inspections
def record_inspection(db: Session, p: Principal, vehicle_id: uuid.UUID, *, kind: str, checklist: dict[str, str],
                      defects: str | None, odometer_km: Decimal | None, driver_id: uuid.UUID | None,
                      trip_id: uuid.UUID | None, client_id: str | None) -> VehicleInspection:
    if client_id:
        dup = db.execute(select(VehicleInspection).where(VehicleInspection.client_id == client_id)).scalar_one_or_none()
        if dup:
            return dup  # offline queue replay
    v = get_owned(db, p, vehicle_id, lock=True)
    bad = {k: val for k, val in checklist.items() if val not in ("OK", "DEFECT", "NA")}
    if bad:
        raise ValidationFailed("Checklist values must be OK, DEFECT or NA")
    defect_items = [k for k, val in checklist.items() if val == "DEFECT"]
    critical = {"brakes", "steering", "tyres"} & set(defect_items)
    result = "FAIL" if critical else "PASS_WITH_DEFECTS" if defect_items else "PASS"
    if defect_items and not defects:
        defects = ", ".join(defect_items)
    insp = VehicleInspection(org_id=v.org_id, vehicle_id=v.id, driver_id=driver_id, trip_id=trip_id,
                             inspected_by=p.user_id, kind=kind, checklist=checklist, defects=defects,
                             odometer_km=odometer_km, result=result, client_id=client_id)
    db.add(insp)
    if odometer_km is not None and odometer_km > v.odometer_km:
        v.odometer_km = odometer_km
        from roados.modules.maintenance.service import record_odometer

        record_odometer(db, v, odometer_km, "INSPECTION", p.user_id)
    db.flush()
    audit(db, p, "vehicle.inspection_recorded", "vehicle_inspection", insp.id, {"result": result})
    return insp


def inspections(db: Session, p: Principal, vehicle_id: uuid.UUID) -> list[VehicleInspection]:
    v = get_owned(db, p, vehicle_id)
    return list(db.execute(select(VehicleInspection).where(VehicleInspection.vehicle_id == v.id)
                           .order_by(VehicleInspection.inspected_at.desc()).limit(100)).scalars())


def latest_inspection(db: Session, vehicle_id: uuid.UUID) -> VehicleInspection | None:
    return db.execute(select(VehicleInspection).where(VehicleInspection.vehicle_id == vehicle_id)
                      .order_by(VehicleInspection.inspected_at.desc()).limit(1)).scalar_one_or_none()


# ------------------------------------------------------------------------------------------ trailers
def create_trailer(db: Session, p: Principal, data: dict[str, Any]) -> Trailer:
    p.require(P.FLEET_MANAGE)
    org_id = p.require_active_org(OrgType.CARRIER)
    data["registration_number"] = data["registration_number"].upper()
    if db.execute(select(Trailer.id).where(Trailer.registration_number == data["registration_number"])).first():
        raise Conflict("Trailer registration already exists", code="REGISTRATION_TAKEN")
    if data.get("attached_vehicle_id"):
        get_owned(db, p, data["attached_vehicle_id"])
    t = Trailer(org_id=org_id, **data)
    db.add(t)
    db.flush()
    audit(db, p, "trailer.created", "trailer", t.id, {"code": t.code})
    return t


def list_trailers(db: Session, p: Principal) -> list[Trailer]:
    p.require(P.FLEET_READ)
    return list(db.execute(select(Trailer).where(Trailer.org_id == p.require_org()).order_by(Trailer.code)).scalars())


# ----------------------------------------------------------------------------------------- analytics
def utilisation(db: Session, org_id: uuid.UUID, days: int = 30) -> list[dict]:
    """Per vehicle over the window: share of time reserved for trips and downtime (maintenance/breakdown), computed
    from reservations and the status history."""
    from sqlalchemy import text

    rows = db.execute(text("""
        WITH win AS (SELECT now() - make_interval(days => :days) AS s, now() AS e),
        res AS (
          SELECT r.vehicle_id,
                 sum(EXTRACT(EPOCH FROM (LEAST(upper(r.period), (SELECT e FROM win)) -
                                         GREATEST(lower(r.period), (SELECT s FROM win))))) AS reserved_s
          FROM vehicle_reservations r
          WHERE r.org_id = :org AND r.period && tstzrange((SELECT s FROM win), (SELECT e FROM win))
            AND (r.active OR r.release_reason IN ('TRIP_COMPLETED'))
          GROUP BY r.vehicle_id),
        hist AS (
          SELECT h.vehicle_id, h.to_status, h.created_at AS start_at,
                 lead(h.created_at, 1, now()) OVER (PARTITION BY h.vehicle_id ORDER BY h.created_at) AS end_at
          FROM vehicle_status_history h WHERE h.org_id = :org),
        down AS (
          SELECT vehicle_id, sum(EXTRACT(EPOCH FROM (LEAST(end_at, (SELECT e FROM win)) -
                                                     GREATEST(start_at, (SELECT s FROM win))))) AS down_s
          FROM hist WHERE to_status IN ('MAINTENANCE','BREAKDOWN','OUT_OF_SERVICE')
            AND end_at > (SELECT s FROM win) GROUP BY vehicle_id)
        SELECT v.id, v.fleet_code, v.category, v.status,
               COALESCE(res.reserved_s, 0) AS reserved_s, COALESCE(down.down_s, 0) AS down_s
        FROM vehicles v LEFT JOIN res ON res.vehicle_id = v.id LEFT JOIN down ON down.vehicle_id = v.id
        WHERE v.org_id = :org ORDER BY v.fleet_code
    """), {"org": org_id, "days": days}).all()
    window = days * 86400
    return [{"vehicle_id": r.id, "fleet_code": r.fleet_code, "category": r.category, "status": r.status,
             "utilisation_pct": round(min(100.0, float(r.reserved_s) / window * 100), 1),
             "downtime_hours": round(float(r.down_s) / 3600, 1)} for r in rows]


def vehicle_out(db: Session, v: Vehicle) -> dict:
    from roados.modules.tracking import service as tracking

    pos = tracking.latest_position(v.id)
    driver = None
    if v.current_driver_id:
        from roados.modules.drivers.models import Driver

        d = db.get(Driver, v.current_driver_id)
        driver = {"id": d.id, "full_name": d.full_name} if d else None
    today = date.today()
    expiring = [label for label, exp in (("registration", v.registration_expiry), ("insurance", v.insurance_expiry),
                                         ("fitness", v.fitness_expiry), ("route_permit", v.route_permit_expiry))
                if exp is not None and exp <= today + timedelta(days=30)]
    return {**{c: getattr(v, c) for c in (
        "id", "org_id", "fleet_code", "registration_number", "vin", "make", "model", "year", "category", "capacity_kg",
        "capacity_m3", "length_m", "width_m", "height_m", "axle_count", "fuel_type", "tank_capacity_l", "ownership",
        "status", "home_city", "odometer_km", "insurance_policy_number", "insurance_expiry", "registration_expiry",
        "fitness_expiry", "route_permit_expiry", "restrictions", "notes", "created_at", "updated_at")},
        "home_location": to_latlon(v.home_location), "current_driver": driver, "position": pos,
        "documents_expiring": expiring}


def count_by_status(db: Session, org_id: uuid.UUID | None) -> dict[str, int]:
    q = select(Vehicle.status, func.count()).group_by(Vehicle.status)
    if org_id:
        q = q.where(Vehicle.org_id == org_id)
    return {s: int(n) for s, n in db.execute(q).all()}
