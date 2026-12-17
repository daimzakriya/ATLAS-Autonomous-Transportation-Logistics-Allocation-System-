"""Dispatch: explainable truck matching, the assignment saga, trip lifecycle, reassignment (dynamic dispatch),
trip exceptions and delay detection."""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from roados.db import next_reference, session_scope
from roados.modules.dispatch.models import (
    TRIP_ACTIVE_STATUSES,
    SagaInstance,
    Trip,
    TripAssignment,
    TripException,
    TripRoute,
    TripStop,
)
from roados.modules.drivers import service as drivers
from roados.modules.drivers.models import Driver
from roados.modules.fleet import service as fleet
from roados.modules.fleet.models import Vehicle
from roados.modules.shipments import service as shipments
from roados.modules.shipments.state import CARGO_ON_BOARD, CARRIER, DRIVER_PROGRESS, SYSTEM, S
from roados.platform import metrics
from roados.platform.auth import Principal
from roados.platform.errors import (
    Conflict,
    DomainError,
    InvalidTransition,
    NotFound,
    PermissionDenied,
    ServiceUnavailable,
    ValidationFailed,
)
from roados.platform.events import emit
from roados.platform.geo import haversine_m, line_coords, linestring, to_latlon
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit

log = logging.getLogger(__name__)
RESERVATION_BUFFER = timedelta(hours=2)

# Test / drill hook: name of a saga step after which to inject a failure (exercises compensation).
FAIL_AFTER_STEP: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------------------------------------ queries
def active_trip_for_shipment(db: Session, shipment_id: uuid.UUID) -> Trip | None:
    return db.execute(select(Trip).where(Trip.shipment_id == shipment_id, Trip.status.in_(TRIP_ACTIVE_STATUSES))
                      ).scalar_one_or_none()


def latest_trip_for_shipment(db: Session, shipment_id: uuid.UUID) -> Trip | None:
    return db.execute(select(Trip).where(Trip.shipment_id == shipment_id).order_by(Trip.created_at.desc()).limit(1)
                      ).scalar_one_or_none()


def active_trip_for_vehicle(db: Session, vehicle_id: uuid.UUID) -> Trip | None:
    return db.execute(select(Trip).where(Trip.vehicle_id == vehicle_id, Trip.status.in_(TRIP_ACTIVE_STATUSES))
                      .order_by(Trip.status.in_(("IN_PROGRESS", "PAUSED")).desc(), Trip.planned_start_at).limit(1)
                      ).scalar_one_or_none()


RUNNING = ("IN_PROGRESS", "PAUSED")


def running_trip(db: Session, *, driver_id: uuid.UUID | None = None, vehicle_id: uuid.UUID | None = None,
                 exclude: uuid.UUID | None = None) -> Trip | None:
    """The trip a driver or truck is on right now (at most one, enforced by partial unique indexes)."""
    q = select(Trip).where(Trip.status.in_(RUNNING))
    q = q.where(Trip.driver_id == driver_id) if driver_id else q.where(Trip.vehicle_id == vehicle_id)
    if exclude:
        q = q.where(Trip.id != exclude)
    return db.execute(q.limit(1)).scalars().first()


def busy_issue(db: Session, *, driver_id: uuid.UUID | None = None, vehicle_id: uuid.UUID | None = None,
               start: datetime, exclude: uuid.UUID | None = None) -> str | None:
    """A running trip that is overdue, or planned to end after `start`, makes the driver/truck unavailable even though
    its reservation window may already have passed."""
    t = running_trip(db, driver_id=driver_id, vehicle_id=vehicle_id, exclude=exclude)
    if t is None:
        return None
    if t.planned_delivery_at < _now():
        return f"Still on trip {t.reference}, overdue since {t.planned_delivery_at:%d %b %H:%M} UTC; finish it first"
    if t.planned_delivery_at + RESERVATION_BUFFER > start:
        return f"On trip {t.reference} until {t.planned_delivery_at:%d %b %H:%M} UTC"
    return None


def get_trip(db: Session, trip_id: uuid.UUID, lock: bool = False) -> Trip:
    q = select(Trip).where(Trip.id == trip_id)
    if lock:
        q = q.with_for_update()
    t = db.execute(q).scalar_one_or_none()
    if t is None:
        raise NotFound("Trip not found")
    return t


def trip_role(db: Session, p: Principal, trip: Trip) -> str:
    if p.is_platform_admin:
        return "ADMIN"
    if p.org_id == trip.org_id and p.has(P.DISPATCH_READ):
        return "DISPATCH"
    if p.org_id == trip.org_id and p.has(P.TRIPS_DRIVE):
        d = db.get(Driver, trip.driver_id)
        if d is not None and d.user_id == p.user_id:
            return "DRIVER"
    raise NotFound("Trip not found")


def get_visible(db: Session, p: Principal, trip_id: uuid.UUID, lock: bool = False) -> tuple[Trip, str]:
    t = get_trip(db, trip_id, lock)
    return t, trip_role(db, p, t)


def list_trips(db: Session, p: Principal, *, status: list[str] | None, driver_mine: bool, vehicle_id: uuid.UUID | None,
               limit: int) -> list[Trip]:
    q = select(Trip)
    if driver_mine:
        d = drivers.for_user(db, p)
        q = q.where(Trip.driver_id == d.id)
    else:
        p.require(P.DISPATCH_READ)
        if not p.is_platform_admin:
            q = q.where(Trip.org_id == p.require_org(OrgType.CARRIER))
    if status:
        q = q.where(Trip.status.in_(status))
    if vehicle_id:
        q = q.where(Trip.vehicle_id == vehicle_id)
    return list(db.execute(q.order_by(Trip.planned_start_at.desc()).limit(limit)).scalars())


def planned_route(db: Session, trip_id: uuid.UUID) -> TripRoute | None:
    return db.execute(select(TripRoute).where(TripRoute.trip_id == trip_id, TripRoute.kind == "PLANNED",
                                              TripRoute.is_active.is_(True)).order_by(TripRoute.created_at.desc()).limit(1)
                      ).scalar_one_or_none()


def planned_route_coords(db: Session, trip_id: uuid.UUID) -> list[tuple[float, float]]:
    r = planned_route(db, trip_id)
    return line_coords(r.geometry) if r else []


# ----------------------------------------------------------------------------------------------- matching
def _overlapping(db: Session, table: str, col: str, rid: uuid.UUID, start: datetime, end: datetime) -> bool:
    return db.execute(text(f"SELECT 1 FROM {table} WHERE {col} = :id AND active AND period && tstzrange(:s, :e) LIMIT 1"),  # noqa: S608 - fixed identifiers
                      {"id": rid, "s": start, "e": end}).first() is not None


def match_vehicles(db: Session, p: Principal, shipment_id: uuid.UUID, start: datetime | None, end: datetime | None,
                   limit: int = 10) -> dict:
    """Rule-based, explainable scoring of the carrier's trucks for a shipment."""
    from roados.modules.tracking import service as tracking

    p.require(P.DISPATCH_READ)
    org_id = p.require_org(OrgType.CARRIER)
    s = shipments.get_visible(db, p, shipment_id)
    if shipments.party_of(p, s) not in ("CARRIER", "ADMIN"):
        raise PermissionDenied("Only the booked carrier can dispatch this shipment")
    pick = to_latlon(s.pickup_location)
    start = start or max(_now(), s.pickup_window_start or _now()) - timedelta(hours=1)
    end = end or (s.delivery_deadline or start + timedelta(days=2))
    r_end = end + RESERVATION_BUFFER
    vehicles = db.execute(select(Vehicle).where(Vehicle.org_id == org_id)).scalars().all()
    all_drivers = db.execute(select(Driver).where(Driver.org_id == org_id, Driver.employment_status == "ACTIVE")).scalars().all()
    eligible, rejected = [], []
    for v in vehicles:
        issues = fleet.eligibility_issues(v, category_required=s.vehicle_category_required, weight_kg=s.weight_kg,
                                          hazardous=s.hazardous, until=end)
        if _overlapping(db, "vehicle_reservations", "vehicle_id", v.id, start, r_end):
            issues.append("Already reserved for an overlapping trip")
        elif busy := busy_issue(db, vehicle_id=v.id, start=start):
            issues.append(busy)
        pos = tracking.latest_position(v.id)
        src = "LIVE_POSITION" if pos else "HOME_BASE"
        loc = (pos["lat"], pos["lon"]) if pos else ((lambda h: (h.lat, h.lon) if h else None)(to_latlon(v.home_location)))
        dist_km = round(haversine_m(loc[0], loc[1], pick.lat, pick.lon) / 1000, 1) if loc and pick else None
        if issues:
            rejected.append({"vehicle_id": v.id, "fleet_code": v.fleet_code, "reasons": issues})
            continue
        driver, driver_note = None, "No eligible driver available for this window"
        ordered = sorted(all_drivers, key=lambda d: (d.id != v.current_driver_id, d.full_name))
        for d in ordered:
            d_issues = drivers.eligibility_issues(db, d, vehicle_category=v.category, start=start, end=end)
            if (not d_issues and not _overlapping(db, "driver_reservations", "driver_id", d.id, start, r_end)
                    and not busy_issue(db, driver_id=d.id, start=start)):
                driver = d
                driver_note = "regular driver of this truck" if d.id == v.current_driver_id else "available pool driver"
                break
        waste = float((v.capacity_kg - s.weight_kg) / v.capacity_kg)
        score = 100.0 - (dist_km or 300) * 0.1 - waste * 20 + (10 if v.category == s.vehicle_category_required else 0)
        score += 5 if driver and driver.id == v.current_driver_id else 0
        score -= 0 if driver else 40
        reasons = [f"capacity {v.capacity_kg:.0f} kg fits {s.weight_kg:.0f} kg ({(1 - waste) * 100:.0f}% load factor)",
                   f"{v.category.replace('_', ' ').lower()} matches {s.vehicle_category_required.replace('_', ' ').lower()} requirement",
                   "available for the planned window", "documents valid"]
        if dist_km is not None:
            reasons.append(f"{dist_km} km from pickup ({'live GPS' if src == 'LIVE_POSITION' else 'home base'})")
        eligible.append({
            "vehicle_id": v.id, "fleet_code": v.fleet_code, "registration_number": v.registration_number,
            "category": v.category, "capacity_kg": v.capacity_kg, "status": v.status, "distance_to_pickup_km": dist_km,
            "position_source": src, "score": round(score, 1),
            "suggested_driver": {"id": driver.id, "full_name": driver.full_name, "note": driver_note} if driver else None,
            "reasons": reasons,
        })
    eligible.sort(key=lambda c: -c["score"])
    for i, c in enumerate(eligible):
        others = "than other eligible vehicles" if len(eligible) > 1 else ""
        c["explanation"] = (f"Truck {c['fleet_code']} {'selected' if i == 0 else 'ranked #' + str(i + 1)} because it "
                            f"meets the required capacity, is available"
                            + (f", and is {c['distance_to_pickup_km']} km from the pickup" if c["distance_to_pickup_km"] is not None else "")
                            + (f" — closer {others}" if i == 0 and others else "") + ".")
    return {"shipment_id": s.id, "window": {"start": start, "end": end}, "candidates": eligible[:limit],
            "ineligible": rejected, "method": "RULES_V1 (capacity, category, availability, distance, driver)"}


# ---------------------------------------------------------------------------------------- assignment saga
def _saga_step(saga_id: uuid.UUID, name: str, fn: Callable[[Session, SagaInstance], None]) -> None:
    with session_scope() as db:
        saga = db.get(SagaInstance, saga_id, with_for_update=True)
        fn(db, saga)  # type: ignore[arg-type]
        saga.completed_steps = [*saga.completed_steps, name]  # type: ignore[union-attr]
    if FAIL_AFTER_STEP == name:
        raise RuntimeError(f"Injected failure after saga step {name}")


def _compensate(saga_id: uuid.UUID, error: str) -> None:
    with session_scope() as db:
        saga = db.get(SagaInstance, saga_id, with_for_update=True)
        if saga is None or saga.status in ("COMPENSATED", "COMPLETED"):
            return
        saga.status = "COMPENSATING"
        saga.error = error[:2000]
        steps = list(saga.completed_steps)
    for step in reversed(steps):
        with session_scope() as db:
            if step == "reserve_driver":
                drivers.release(db, saga_id=saga_id, reason="SAGA_COMPENSATION")
            elif step == "reserve_vehicle":
                fleet.release(db, saga_id=saga_id, reason="SAGA_COMPENSATION")
    with session_scope() as db:
        saga = db.get(SagaInstance, saga_id, with_for_update=True)
        saga.status = "COMPENSATED"  # type: ignore[union-attr]
    metrics.SAGA_OUTCOMES.labels("assignment", "compensated").inc()
    log.warning("assignment_saga_compensated", extra={"saga_id": str(saga_id), "error": error})


def assign(p: Principal, *, shipment_id: uuid.UUID, vehicle_id: uuid.UUID, driver_id: uuid.UUID,
           planned_start_at: datetime, planned_pickup_at: datetime, planned_delivery_at: datetime,
           trailer_id: uuid.UUID | None = None, notes: str | None = None, replaces_trip_id: uuid.UUID | None = None,
           reason: str | None = None, explanation: dict | None = None, time_scale: Decimal = Decimal("1")) -> uuid.UUID:
    """Assignment saga. Steps commit independently so that, once Fleet/Driver services are extracted, each step maps
    to a remote call; any failure runs compensations in reverse and returns the shipment to an assignable state.
    Hard double-booking protection comes from the exclusion constraints on reservations."""
    from roados.modules.routing.service import calculate_routes

    p.require(P.DISPATCH_ASSIGN)
    org_id = p.require_active_org(OrgType.CARRIER)
    if not (planned_start_at <= planned_pickup_at < planned_delivery_at):
        raise ValidationFailed("Planned times must satisfy start <= pickup < delivery")
    res_end = planned_delivery_at + RESERVATION_BUFFER
    saga_id = uuid.uuid4()
    with session_scope() as db:
        s = shipments.get_visible(db, p, shipment_id, lock=True)
        if shipments.party_of(p, s) != "CARRIER":
            raise PermissionDenied("Only the booked carrier can dispatch this shipment")
        if replaces_trip_id is None:
            if s.status != S.AWAITING_ASSIGNMENT:
                raise InvalidTransition(f"Shipment is {s.status}; only AWAITING_ASSIGNMENT shipments can be assigned",
                                        code="SHIPMENT_NOT_ASSIGNABLE")
            if active_trip_for_shipment(db, s.id):
                raise Conflict("Shipment already has an active trip", code="SHIPMENT_ALREADY_ASSIGNED")
        v = fleet.get_owned(db, p, vehicle_id)
        d = drivers.get_owned(db, p, driver_id)
        v_issues = fleet.eligibility_issues(v, category_required=s.vehicle_category_required, weight_kg=s.weight_kg,
                                            hazardous=s.hazardous, until=planned_delivery_at)
        d_issues = drivers.eligibility_issues(db, d, vehicle_category=v.category, start=planned_start_at,
                                              end=planned_delivery_at)
        if busy := busy_issue(db, vehicle_id=v.id, start=planned_start_at, exclude=replaces_trip_id):
            v_issues.append(busy)
        if busy := busy_issue(db, driver_id=d.id, start=planned_start_at, exclude=replaces_trip_id):
            d_issues.append(busy)
        if v_issues or d_issues:
            metrics.SAGA_OUTCOMES.labels("assignment", "rejected").inc()
            raise ValidationFailed("Vehicle or driver is not eligible for this shipment", code="ASSIGNMENT_NOT_ELIGIBLE",
                                   details={"vehicle": v_issues, "driver": d_issues})
        pick, drop = to_latlon(s.pickup_location), to_latlon(s.delivery_location)
        db.add(SagaInstance(id=saga_id, org_id=org_id, saga_type="ASSIGNMENT", status="RUNNING", context={
            "shipment_id": str(s.id), "vehicle_id": str(v.id), "driver_id": str(d.id),
            "replaces_trip_id": str(replaces_trip_id) if replaces_trip_id else None}, completed_steps=[]))
    routes = calculate_routes(pick.lat, pick.lon, drop.lat, drop.lon, alternatives=2)  # type: ignore[union-attr]
    trip_id = uuid.uuid4()

    def reserve_vehicle(db: Session, _: SagaInstance) -> None:
        fleet.reserve(db, fleet.get(db, vehicle_id, lock=True), start=planned_start_at, end=res_end, trip_id=None,
                      saga_id=saga_id)

    def reserve_driver(db: Session, _: SagaInstance) -> None:
        drivers.reserve(db, drivers.get(db, driver_id, lock=True), start=planned_start_at, end=res_end, trip_id=None,
                        saga_id=saga_id)

    def create_trip(db: Session, saga: SagaInstance) -> None:
        s = shipments.get(db, shipment_id, lock=True)
        v = fleet.get(db, vehicle_id, lock=True)
        d = drivers.get(db, driver_id)
        old: Trip | None = None
        if replaces_trip_id:
            old = get_trip(db, replaces_trip_id, lock=True)
            if old.status not in TRIP_ACTIVE_STATUSES:
                raise Conflict("The trip being replaced is no longer active")
            _close_trip(db, old, "CANCELLED", reason=f"Reassigned: {reason or 'replacement vehicle'}", p=p)
        elif s.status != S.AWAITING_ASSIGNMENT:
            raise InvalidTransition("Shipment changed while assigning", code="SHIPMENT_NOT_ASSIGNABLE")
        year = _now().year
        primary = routes[0]
        trip = Trip(id=trip_id, org_id=org_id, reference=f"TRP-{year}-{next_reference(db, f'trip:{year}'):06d}",
                    shipment_id=s.id, vehicle_id=v.id, driver_id=d.id, trailer_id=trailer_id,
                    dispatcher_user_id=p.user_id, status="ASSIGNED", planned_start_at=planned_start_at,
                    planned_pickup_at=planned_pickup_at, planned_delivery_at=planned_delivery_at,
                    planned_distance_m=primary.distance_m, planned_duration_s=primary.duration_s, saga_id=saga_id,
                    eta_at=planned_delivery_at, eta_basis="PLANNED", remaining_distance_m=primary.distance_m,
                    progress_pct=Decimal("0"), notes=notes, time_scale=time_scale)
        db.add(trip)
        db.flush()
        db.add_all([
            TripStop(trip_id=trip.id, kind="PICKUP", sequence=1, address=s.pickup_address, city=s.pickup_city,
                     location=s.pickup_location, planned_arrival_at=planned_pickup_at),
            TripStop(trip_id=trip.id, kind="DELIVERY", sequence=2, address=s.delivery_address, city=s.delivery_city,
                     location=s.delivery_location, planned_arrival_at=planned_delivery_at),
        ])
        for i, r in enumerate(routes):
            db.add(TripRoute(trip_id=trip.id, kind="PLANNED" if i == 0 else "ALTERNATIVE", provider=r.provider,
                             geometry_quality=r.geometry_quality, geometry=linestring(r.coordinates),
                             distance_m=r.distance_m, duration_s=r.duration_s, summary=r.summary[:255], is_active=i == 0))
        db.add(TripAssignment(trip_id=trip.id, vehicle_id=v.id, driver_id=d.id,
                              action="REASSIGNED" if old else "ASSIGNED", reason=reason, explanation=explanation,
                              actor_user_id=p.user_id))
        fleet.attach_trip(db, saga_id, trip.id)
        drivers.attach_trip(db, saga_id, trip.id)
        if v.status == "AVAILABLE":
            fleet.set_status(db, v, "ASSIGNED", reason=f"Assigned to {trip.reference}", user_id=p.user_id,
                             related_type="trip", related_id=trip.id)
        if old is None:
            shipments.transition(db, s, S.ASSIGNED, actor=SYSTEM, p=p,
                                 data={"trip_id": str(trip.id), "vehicle": v.fleet_code, "driver": d.full_name})
        else:
            shipments.add_timeline_entry(db, s.id, "NOTE", f"Load reassigned to {v.fleet_code}",
                                         note=reason, data={"old_trip_id": str(old.id), "new_trip_id": str(trip.id)},
                                         visible=True)
            emit(db, "VehicleReassigned", {"trip_id": old.id, "new_trip_id": trip.id, "shipment_id": s.id,
                                           "old_vehicle_id": old.vehicle_id, "new_vehicle_id": v.id,
                                           "reason": reason or "replacement", "carrier_org_id": org_id},
                 aggregate_type="trip", aggregate_id=trip.id, tenant_id=org_id)
        from roados.modules.tracking import service as tracking

        tracking.create_trip_geofences(db, trip, s)
        emit(db, "ShipmentAssigned", {"trip_id": trip.id, "shipment_id": s.id, "vehicle_id": v.id, "driver_id": d.id,
                                      "carrier_org_id": org_id, "shipper_org_id": s.shipper_org_id,
                                      "driver_user_id": d.user_id},
             aggregate_type="trip", aggregate_id=trip.id, tenant_id=org_id)
        audit(db, p, "dispatch.assigned", "trip", trip.id,
              {"shipment": s.reference, "vehicle": v.fleet_code, "driver": d.full_name, "replaces": str(old.id) if old else None})
        saga.status = "COMPLETED"

    try:
        _saga_step(saga_id, "reserve_vehicle", reserve_vehicle)
        _saga_step(saga_id, "reserve_driver", reserve_driver)
        _saga_step(saga_id, "create_trip", create_trip)
    except Exception as e:
        _compensate(saga_id, repr(e))
        if isinstance(e, DomainError):
            raise
        log.exception("assignment_saga_failed", extra={"saga_id": str(saga_id)})
        raise ServiceUnavailable("Assignment failed and was rolled back; it is safe to retry",
                                 code="ASSIGNMENT_ROLLED_BACK", details={"saga_id": str(saga_id)}) from e
    metrics.SAGA_OUTCOMES.labels("assignment", "completed").inc()
    from roados.config import get_settings

    if get_settings().event_bus == "inline":
        from roados.platform.events import dispatch_pending_inline

        dispatch_pending_inline()
    return trip_id


def recover_stuck_sagas(older_than: timedelta = timedelta(minutes=5)) -> int:
    """Worker job: sagas left RUNNING by a crashed process are compensated."""
    with session_scope() as db:
        ids = list(db.execute(select(SagaInstance.id).where(SagaInstance.status.in_(("RUNNING", "COMPENSATING")),
                                                            SagaInstance.updated_at < _now() - older_than)).scalars())
    for sid in ids:
        _compensate(sid, "Recovered: saga abandoned mid-flight")
    return len(ids)


# --------------------------------------------------------------------------------------- trip lifecycle
def _refresh_vehicle_status(db: Session, v: Vehicle, reason: str, related: uuid.UUID | None) -> None:
    if v.status in fleet.UNAVAILABLE:
        return
    other = db.execute(text("SELECT 1 FROM vehicle_reservations WHERE vehicle_id=:v AND active LIMIT 1"), {"v": v.id}).first()
    fleet.set_status(db, v, "ASSIGNED" if other else "AVAILABLE", reason=reason, related_type="trip", related_id=related)


def _close_trip(db: Session, trip: Trip, status: str, *, reason: str, p: Principal | None) -> None:
    trip.status = status
    if status == "COMPLETED":
        trip.completed_at = _now()
    else:
        trip.cancel_reason = reason
    rel = "TRIP_COMPLETED" if status == "COMPLETED" else f"TRIP_{status}"
    fleet.release(db, trip_id=trip.id, reason=rel)
    drivers.release(db, trip_id=trip.id, reason=rel)
    v = fleet.get(db, trip.vehicle_id, lock=True)
    _refresh_vehicle_status(db, v, f"{trip.reference} {status.lower()}", trip.id)
    d = drivers.get(db, trip.driver_id, lock=True)
    if d.availability == "ON_TRIP":
        d.availability = "AVAILABLE"
    db.add(TripAssignment(trip_id=trip.id, vehicle_id=trip.vehicle_id, driver_id=trip.driver_id, action="RELEASED",
                          reason=reason, actor_user_id=p.user_id if p else None))
    from roados.modules.tracking import service as tracking

    tracking.close_session(db, trip)


def driver_accept(db: Session, p: Principal, trip_id: uuid.UUID) -> Trip:
    trip, role = get_visible(db, p, trip_id, lock=True)
    if role != "DRIVER":
        raise PermissionDenied("Only the assigned driver can accept this trip")
    if trip.status == "ACCEPTED":
        return trip  # idempotent (offline replays)
    if trip.status != "ASSIGNED":
        raise InvalidTransition(f"Trip is {trip.status}")
    trip.status = "ACCEPTED"
    db.add(TripAssignment(trip_id=trip.id, vehicle_id=trip.vehicle_id, driver_id=trip.driver_id,
                          action="DRIVER_ACCEPTED", actor_user_id=p.user_id))
    s = shipments.get(db, trip.shipment_id, lock=True)
    if s.status == S.ASSIGNED:
        shipments.transition(db, s, S.DRIVER_ACCEPTED, actor=SYSTEM, p=p)
    emit(db, "DriverAssignmentAccepted", {"trip_id": trip.id, "shipment_id": trip.shipment_id,
                                          "driver_id": trip.driver_id, "carrier_org_id": trip.org_id},
         aggregate_type="trip", aggregate_id=trip.id, tenant_id=trip.org_id)
    return trip


def driver_reject(db: Session, p: Principal, trip_id: uuid.UUID, reason: str) -> Trip:
    trip, role = get_visible(db, p, trip_id, lock=True)
    if role != "DRIVER":
        raise PermissionDenied("Only the assigned driver can reject this trip")
    if trip.status not in ("ASSIGNED", "ACCEPTED"):
        raise InvalidTransition(f"Trip is {trip.status} and can no longer be rejected")
    _close_trip(db, trip, "REJECTED", reason=reason, p=p)
    db.add(TripAssignment(trip_id=trip.id, vehicle_id=trip.vehicle_id, driver_id=trip.driver_id,
                          action="DRIVER_REJECTED", reason=reason, actor_user_id=p.user_id))
    s = shipments.get(db, trip.shipment_id, lock=True)
    if s.status in (S.ASSIGNED, S.DRIVER_ACCEPTED):
        shipments.transition(db, s, S.AWAITING_ASSIGNMENT, actor=SYSTEM, p=p, note=f"Driver declined: {reason}")
    emit(db, "DriverAssignmentRejected", {"trip_id": trip.id, "shipment_id": trip.shipment_id,
                                          "driver_id": trip.driver_id, "carrier_org_id": trip.org_id, "reason": reason},
         aggregate_type="trip", aggregate_id=trip.id, tenant_id=trip.org_id)
    return trip


def start_trip(db: Session, p: Principal, trip_id: uuid.UUID) -> Trip:
    from roados.modules.tracking import service as tracking

    trip, role = get_visible(db, p, trip_id, lock=True)
    if role not in ("DRIVER", "DISPATCH", "ADMIN"):
        raise PermissionDenied("Not allowed")
    if trip.status == "IN_PROGRESS":
        return trip
    if trip.status != "ACCEPTED":
        raise InvalidTransition("The driver must accept the trip before it can start", code="TRIP_NOT_ACCEPTED")
    for kw, code, who in (({"driver_id": trip.driver_id}, "DRIVER_ON_ANOTHER_TRIP", "The driver"),
                          ({"vehicle_id": trip.vehicle_id}, "VEHICLE_ON_ANOTHER_TRIP", "This truck")):
        other = running_trip(db, **kw, exclude=trip.id)  # type: ignore[arg-type]
        if other is not None:
            raise Conflict(f"{who} is still on trip {other.reference}; finish or hand it over before starting this one",
                           code=code, details={"trip_id": str(other.id), "reference": other.reference})
    last = fleet.latest_inspection(db, trip.vehicle_id)
    if last is not None and last.result == "FAIL":
        raise Conflict("The latest inspection of this vehicle failed; a passing inspection is required before departure",
                       code="INSPECTION_FAILED")
    trip.status, trip.actual_start_at = "IN_PROGRESS", _now()
    s = shipments.get(db, trip.shipment_id, lock=True)
    if s.status == S.DRIVER_ACCEPTED:
        shipments.transition(db, s, S.READY_FOR_PICKUP, actor=CARRIER, p=p, trip_id=trip.id)
    v = fleet.get(db, trip.vehicle_id, lock=True)
    fleet.set_status(db, v, "IN_TRANSIT", reason=f"{trip.reference} started", user_id=p.user_id, related_type="trip",
                     related_id=trip.id)
    d = drivers.get(db, trip.driver_id, lock=True)
    d.availability = "ON_TRIP"
    tracking.open_session(db, trip)
    emit(db, "TripStarted", {"trip_id": trip.id, "shipment_id": s.id, "vehicle_id": v.id, "carrier_org_id": trip.org_id,
                             "shipper_org_id": s.shipper_org_id}, aggregate_type="trip", aggregate_id=trip.id,
         tenant_id=trip.org_id)
    return trip


def driver_progress(db: Session, p: Principal, trip_id: uuid.UUID, to: str, note: str | None, lat: float | None,
                    lon: float | None) -> Trip:
    """Driver milestone updates. Replays of already-passed milestones are no-ops (offline queue safety)."""
    trip, role = get_visible(db, p, trip_id, lock=True)
    if role not in ("DRIVER", "DISPATCH", "ADMIN"):
        raise PermissionDenied("Not allowed")
    try:
        target = S(to)
    except ValueError as e:
        raise ValidationFailed("Unknown status") from e
    if target not in DRIVER_PROGRESS:
        raise ValidationFailed(f"Drivers can report: {', '.join(x.value for x in DRIVER_PROGRESS)}")
    if trip.status != "IN_PROGRESS":
        raise InvalidTransition("Start the trip first", code="TRIP_NOT_STARTED")
    s = shipments.get(db, trip.shipment_id, lock=True)
    order = {st: i for i, st in enumerate(DRIVER_PROGRESS)}
    cur = S(s.status)
    cur_idx = order.get(S.IN_TRANSIT if cur == S.DELAYED else cur)
    if cur_idx is not None and order[target] <= cur_idx:
        return trip  # already there (duplicate submission)
    if cur == S.INCIDENT_REPORTED:
        raise Conflict("An incident is open on this trip; the dispatcher must resolve it first", code="INCIDENT_OPEN")
    if cur == S.DELAYED and target == S.ARRIVED_AT_DESTINATION:
        pass
    shipments.transition(db, s, target, actor=CARRIER, p=p, note=note, lat=lat, lon=lon, trip_id=trip.id)
    on_shipment_milestone(db, trip, target)
    return trip


def on_shipment_milestone(db: Session, trip: Trip, status: S) -> None:
    now = _now()
    stops = {st.kind: st for st in db.execute(select(TripStop).where(TripStop.trip_id == trip.id)).scalars()}
    v = fleet.get(db, trip.vehicle_id, lock=True)
    if status == S.ARRIVED_AT_PICKUP and "PICKUP" in stops:
        stops["PICKUP"].arrived_at = stops["PICKUP"].arrived_at or now
    elif status == S.LOADING:
        fleet.set_status(db, v, "LOADING", reason=f"{trip.reference} loading", related_type="trip", related_id=trip.id)
    elif status == S.PICKED_UP:
        trip.actual_pickup_at = now
        if "PICKUP" in stops:
            stops["PICKUP"].departed_at = now
        fleet.set_status(db, v, "IN_TRANSIT", reason=f"{trip.reference} departed pickup", related_type="trip",
                         related_id=trip.id)
    elif status == S.ARRIVED_AT_DESTINATION and "DELIVERY" in stops:
        stops["DELIVERY"].arrived_at = stops["DELIVERY"].arrived_at or now
    elif status == S.UNLOADING:
        fleet.set_status(db, v, "UNLOADING", reason=f"{trip.reference} unloading", related_type="trip", related_id=trip.id)
    elif status == S.DELIVERED:
        trip.actual_delivery_at = now
        trip.progress_pct, trip.remaining_distance_m = Decimal("100"), 0
        if "DELIVERY" in stops:
            stops["DELIVERY"].departed_at = now


def complete_trip(db: Session, p: Principal, trip_id: uuid.UUID) -> Trip:
    trip, role = get_visible(db, p, trip_id, lock=True)
    if role not in ("DRIVER", "DISPATCH", "ADMIN"):
        raise PermissionDenied("Not allowed")
    if trip.status == "COMPLETED":
        return trip
    if trip.status != "IN_PROGRESS":
        raise InvalidTransition(f"Trip is {trip.status}")
    s = shipments.get(db, trip.shipment_id)
    if s.status not in (S.DELIVERED, S.POD_PENDING_REVIEW, S.COMPLETED, S.DISPUTED):
        raise InvalidTransition("A trip can be completed after the cargo is delivered", code="NOT_DELIVERED")
    _close_trip(db, trip, "COMPLETED", reason="Delivered", p=p)
    from roados.modules.tracking import service as tracking

    km = tracking.session_distance_km(db, trip.id)
    if km:
        v = fleet.get(db, trip.vehicle_id, lock=True)
        v.odometer_km = v.odometer_km + Decimal(str(km)).quantize(Decimal("0.1"))
        from roados.modules.maintenance.service import record_odometer

        record_odometer(db, v, v.odometer_km, "TRIP", p.user_id)
    audit(db, p, "trip.completed", "trip", trip.id)
    return trip


def cancel_trip(db: Session, p: Principal, trip_id: uuid.UUID, reason: str) -> Trip:
    p.require(P.DISPATCH_ASSIGN)
    trip, role = get_visible(db, p, trip_id, lock=True)
    if role not in ("DISPATCH", "ADMIN"):
        raise PermissionDenied("Not allowed")
    if trip.status not in TRIP_ACTIVE_STATUSES:
        raise InvalidTransition(f"Trip is {trip.status}")
    s = shipments.get(db, trip.shipment_id, lock=True)
    if S(s.status) in CARGO_ON_BOARD or s.status == S.INCIDENT_REPORTED and s.picked_up_at:
        raise Conflict("Cargo is on board: reassign the load to another vehicle instead of cancelling the trip",
                       code="CARGO_ON_BOARD")
    _close_trip(db, trip, "CANCELLED", reason=reason, p=p)
    if s.status in (S.ASSIGNED, S.DRIVER_ACCEPTED, S.READY_FOR_PICKUP, S.ARRIVED_AT_PICKUP, S.INCIDENT_REPORTED):
        if s.status == S.INCIDENT_REPORTED:
            s.status_before_exception = None
        shipments.transition(db, s, S.AWAITING_ASSIGNMENT, actor=SYSTEM, p=p, note=f"Trip cancelled: {reason}")
    audit(db, p, "trip.cancelled", "trip", trip.id, {"reason": reason})
    return trip


def on_shipment_cancelled(db: Session, shipment_id: uuid.UUID, reason: str) -> None:
    trip = active_trip_for_shipment(db, shipment_id)
    if trip is not None:
        _close_trip(db, trip, "CANCELLED", reason=f"Shipment cancelled: {reason}", p=None)


def reassignment_options(db: Session, p: Principal, trip_id: uuid.UUID) -> dict:
    """Dynamic dispatch: alternative vehicles for an affected trip. Nothing is changed until a dispatcher confirms."""
    trip, role = get_visible(db, p, trip_id)
    if role not in ("DISPATCH", "ADMIN"):
        raise PermissionDenied("Not allowed")
    start = max(_now(), trip.planned_start_at)
    end = max(trip.planned_delivery_at, start + timedelta(hours=1))
    res = match_vehicles(db, p, trip.shipment_id, start, end)
    res["candidates"] = [c for c in res["candidates"] if c["vehicle_id"] != trip.vehicle_id]
    res["current_vehicle_id"] = trip.vehicle_id
    res["requires_confirmation"] = True
    return res


def reassign(p: Principal, trip_id: uuid.UUID, vehicle_id: uuid.UUID, driver_id: uuid.UUID, reason: str) -> uuid.UUID:
    p.require(P.DISPATCH_ASSIGN)
    with session_scope() as db:
        trip, role = get_visible(db, p, trip_id)
        if role not in ("DISPATCH", "ADMIN"):
            raise PermissionDenied("Not allowed")
        if trip.status not in TRIP_ACTIVE_STATUSES:
            raise InvalidTransition(f"Trip is {trip.status}")
        s = shipments.get(db, trip.shipment_id)
        start = _now()
        end = max(trip.planned_delivery_at, start + timedelta(hours=2))
        pickup = max(trip.planned_pickup_at, start) if not s.picked_up_at else start
        shipment_id, cargo_moved = trip.shipment_id, bool(s.picked_up_at)
        time_scale = trip.time_scale
    if not cargo_moved:
        # Before pickup: release the old trip, then a normal assignment.
        with session_scope() as db:
            cancel_trip(db, p, trip_id, f"Reassigned: {reason}")
        return assign(p, shipment_id=shipment_id, vehicle_id=vehicle_id, driver_id=driver_id, planned_start_at=start,
                      planned_pickup_at=pickup, planned_delivery_at=end, reason=reason, time_scale=time_scale)
    return assign(p, shipment_id=shipment_id, vehicle_id=vehicle_id, driver_id=driver_id, planned_start_at=start,
                  planned_pickup_at=pickup, planned_delivery_at=end, replaces_trip_id=trip_id, reason=reason,
                  time_scale=time_scale)


# ------------------------------------------------------------------------------------------- exceptions
def open_exception(db: Session, trip: Trip, type_: str, title: str, severity: str, details: dict) -> TripException | None:
    existing = db.execute(select(TripException).where(TripException.trip_id == trip.id, TripException.type == type_,
                                                      TripException.status.in_(("OPEN", "ACKNOWLEDGED")))).scalar_one_or_none()
    if existing:
        existing.details = {**(existing.details or {}), **details, "last_seen_at": _now().isoformat()}
        return None
    ex = TripException(org_id=trip.org_id, trip_id=trip.id, shipment_id=trip.shipment_id, vehicle_id=trip.vehicle_id,
                       type=type_, severity=severity, title=title, details=details)
    db.add(ex)
    db.flush()
    shipments.add_timeline_entry(db, trip.shipment_id, "EXCEPTION", title, data={"exception_id": str(ex.id), **details})
    return ex


def resolve_exceptions(db: Session, trip_id: uuid.UUID, type_: str, note: str) -> int:
    rows = db.execute(select(TripException).where(TripException.trip_id == trip_id, TripException.type == type_,
                                                  TripException.status.in_(("OPEN", "ACKNOWLEDGED")))).scalars().all()
    for r in rows:
        r.status, r.resolved_at, r.resolution_note = "RESOLVED", _now(), note
    return len(rows)


def list_exceptions(db: Session, p: Principal, status: str | None, type_: str | None) -> list[TripException]:
    p.require(P.DISPATCH_READ)
    q = select(TripException).where(TripException.org_id == p.require_org(OrgType.CARRIER))
    q = q.where(TripException.status == status) if status else q.where(TripException.status.in_(("OPEN", "ACKNOWLEDGED")))
    if type_:
        q = q.where(TripException.type == type_)
    return list(db.execute(q.order_by(TripException.opened_at.desc()).limit(200)).scalars())


def act_on_exception(db: Session, p: Principal, exc_id: uuid.UUID, action: str, note: str | None) -> TripException:
    p.require(P.INCIDENTS_MANAGE)
    ex = db.get(TripException, exc_id)
    if ex is None or ex.org_id != p.org_id:
        raise NotFound("Exception not found")
    if action == "acknowledge" and ex.status == "OPEN":
        ex.status, ex.acknowledged_by, ex.acknowledged_at = "ACKNOWLEDGED", p.user_id, _now()
    elif action == "resolve" and ex.status in ("OPEN", "ACKNOWLEDGED"):
        if not note:
            raise ValidationFailed("A resolution note is required")
        ex.status, ex.resolved_by, ex.resolved_at, ex.resolution_note = "RESOLVED", p.user_id, _now(), note
        if ex.type == "ROUTE_DEVIATION":
            from roados.modules.tracking import service as tracking

            tracking.reset_deviation_state(db, ex.trip_id)
    else:
        raise InvalidTransition(f"Cannot {action} an exception that is {ex.status}")
    shipments.add_timeline_entry(db, ex.shipment_id, "EXCEPTION", f"{ex.title} — {ex.status.lower()}", note=note)
    audit(db, p, f"trip_exception.{action}", "trip_exception", ex.id, {"note": note})
    return ex


def reroute(db: Session, p: Principal, trip_id: uuid.UUID, from_lat: float, from_lon: float) -> TripRoute:
    """Recalculate the planned route from the vehicle's current position (closing a deviation)."""
    from roados.modules.routing.service import primary_route

    trip, role = get_visible(db, p, trip_id, lock=True)
    if role not in ("DISPATCH", "ADMIN"):
        raise PermissionDenied("Not allowed")
    s = shipments.get(db, trip.shipment_id)
    target = to_latlon(s.delivery_location if s.picked_up_at else s.pickup_location)
    r = primary_route(from_lat, from_lon, target.lat, target.lon)  # type: ignore[union-attr]
    db.execute(text("UPDATE trip_routes SET is_active = false WHERE trip_id = :t AND kind = 'PLANNED'"), {"t": trip.id})
    tr = TripRoute(trip_id=trip.id, kind="PLANNED", provider=r.provider, geometry_quality=r.geometry_quality,
                   geometry=linestring(r.coordinates), distance_m=r.distance_m, duration_s=r.duration_s,
                   summary=f"Re-planned: {r.summary}"[:255], is_active=True)
    db.add(tr)
    trip.remaining_distance_m = r.distance_m
    resolve_exceptions(db, trip.id, "ROUTE_DEVIATION", "Route recalculated from current position")
    from roados.modules.tracking import service as tracking

    tracking.reset_deviation_state(db, trip.id)
    shipments.add_timeline_entry(db, trip.shipment_id, "NOTE", "Route recalculated by dispatcher",
                                 data={"distance_km": round(r.distance_m / 1000, 1)})
    audit(db, p, "trip.rerouted", "trip", trip.id, {"distance_m": r.distance_m})
    db.flush()
    return tr


# ---------------------------------------------------------------------------------------- progress & ETA
def update_progress(db: Session, trip: Trip, remaining_m: int, progress_pct: float) -> None:
    trip.remaining_distance_m = max(0, int(remaining_m))
    trip.progress_pct = Decimal(str(round(min(100.0, max(0.0, progress_pct)), 2)))


def detect_delays() -> int:
    """Worker job: ETA = now + remaining distance / observed ground speed (falls back to planned average speed).
    Raises/clears DELAY exceptions using the carrier's delay_threshold_minutes. ETAs are estimates; no traffic data."""
    flagged = 0
    with session_scope() as db:
        trip_ids = list(db.execute(select(Trip.id).where(Trip.status == "IN_PROGRESS")).scalars())
    # One short transaction per trip: a slow or failing trip cannot hold locks on, or roll back, the others.
    for trip_id in trip_ids:
        try:
            flagged += _detect_delay_for_trip(trip_id)
        except Exception:  # noqa: BLE001
            log.exception("delay_detection_failed", extra={"trip_id": str(trip_id)})
    return flagged


def _detect_delay_for_trip(trip_id: uuid.UUID) -> int:
    from roados.modules.organizations.service import get_settings_for

    flagged = 0
    with session_scope() as db:
        trip = db.get(Trip, trip_id, with_for_update=True)
        if trip is None or trip.status != "IN_PROGRESS":
            return 0
        s = shipments.get(db, trip.shipment_id)
        if s.status not in (S.IN_TRANSIT, S.DELAYED, S.PICKED_UP, S.READY_FOR_PICKUP):
            return 0
        remaining = trip.remaining_distance_m if trip.remaining_distance_m is not None else trip.planned_distance_m or 0
        speed = db.execute(text("""
            SELECT ST_Distance(first_value(location) OVER w, last_value(location) OVER w) /
                   NULLIF(EXTRACT(EPOCH FROM (max(recorded_at) OVER w2 - min(recorded_at) OVER w2)), 0) AS mps
            FROM vehicle_locations WHERE vehicle_id = :v AND recorded_at > now() - interval '10 minutes'
            WINDOW w AS (ORDER BY recorded_at ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING),
                   w2 AS (ORDER BY recorded_at ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
            LIMIT 1"""), {"v": trip.vehicle_id}).scalar()
        basis = "OBSERVED_SPEED_ESTIMATE"
        if not speed or speed < 0.5:
            planned = (trip.planned_distance_m or 0) / max(trip.planned_duration_s or 1, 1)
            speed = planned * float(trip.time_scale)
            basis = "ROUTING_ESTIMATE"
        eta = _now() + timedelta(seconds=remaining / max(float(speed), 0.5))
        trip.eta_at, trip.eta_basis = eta, basis
        delay = int((eta - trip.planned_delivery_at).total_seconds() // 60)
        trip.delay_minutes = max(0, delay)
        threshold = int(get_settings_for(db, trip.org_id)["delay_threshold_minutes"])
        if delay > threshold:
            ex = open_exception(db, trip, "DELAY", f"{trip.reference} running {delay} min late", "MEDIUM",
                                {"delay_minutes": delay, "eta_at": eta.isoformat(), "eta_basis": basis})
            if s.status == S.IN_TRANSIT:
                shipments.transition(db, s, S.DELAYED, actor=SYSTEM, note=f"Estimated {delay} min late ({basis})")
            if ex is not None:
                flagged += 1
                metrics.TRACKING_DETECTIONS.labels("DELAY").inc()
                emit(db, "ShipmentDelayed", {"trip_id": trip.id, "shipment_id": s.id, "carrier_org_id": trip.org_id,
                                             "shipper_org_id": s.shipper_org_id, "delay_minutes": delay,
                                             "eta_at": eta, "eta_basis": basis},
                     aggregate_type="trip", aggregate_id=trip.id, tenant_id=trip.org_id)
        elif s.status == S.DELAYED and delay < threshold // 2:
            shipments.transition(db, s, S.IN_TRANSIT, actor=SYSTEM, note="Back on schedule")
            resolve_exceptions(db, trip.id, "DELAY", "ETA recovered")
    if flagged:
        from roados.config import get_settings

        if get_settings().event_bus == "inline":
            from roados.platform.events import dispatch_pending_inline

            dispatch_pending_inline()
    return flagged


# ------------------------------------------------------------------------------------------- read model
def trip_out(db: Session, trip: Trip, detail: bool = False) -> dict:
    from roados.modules.tracking import service as tracking

    v = db.get(Vehicle, trip.vehicle_id)
    d = db.get(Driver, trip.driver_id)
    s = shipments.get(db, trip.shipment_id)
    out: dict[str, Any] = {
        **{c: getattr(trip, c) for c in (
            "id", "org_id", "reference", "shipment_id", "vehicle_id", "driver_id", "trailer_id", "status",
            "planned_start_at", "planned_pickup_at", "planned_delivery_at", "actual_start_at", "actual_pickup_at",
            "actual_delivery_at", "completed_at", "planned_distance_m", "planned_duration_s", "time_scale", "eta_at",
            "eta_basis", "remaining_distance_m", "progress_pct", "delay_minutes", "cancel_reason", "notes", "created_at")},
        "vehicle": {"id": v.id, "fleet_code": v.fleet_code, "registration_number": v.registration_number,
                    "category": v.category, "status": v.status} if v else None,
        "driver": {"id": d.id, "full_name": d.full_name, "phone": d.phone} if d else None,
        "shipment": {"id": s.id, "reference": s.reference, "status": s.status, "pickup_city": s.pickup_city,
                     "delivery_city": s.delivery_city, "cargo_description": s.cargo_description,
                     "weight_kg": s.weight_kg, "pickup_address": s.pickup_address, "delivery_address": s.delivery_address,
                     "pickup_contact_name": s.pickup_contact_name, "pickup_contact_phone": s.pickup_contact_phone,
                     "delivery_contact_name": s.delivery_contact_name, "delivery_contact_phone": s.delivery_contact_phone,
                     "special_instructions": s.special_instructions, "loading_requirements": s.loading_requirements,
                     "pickup_location": to_latlon(s.pickup_location), "delivery_location": to_latlon(s.delivery_location)},
        "position": tracking.latest_position(trip.vehicle_id),
        "open_exceptions": [{"id": e.id, "type": e.type, "title": e.title, "severity": e.severity, "status": e.status}
                            for e in db.execute(select(TripException).where(
                                TripException.trip_id == trip.id, TripException.status.in_(("OPEN", "ACKNOWLEDGED")))).scalars()],
    }
    if detail:
        out["stops"] = [{"id": st.id, "kind": st.kind, "sequence": st.sequence, "address": st.address, "city": st.city,
                         "location": to_latlon(st.location), "planned_arrival_at": st.planned_arrival_at,
                         "arrived_at": st.arrived_at, "departed_at": st.departed_at}
                        for st in db.execute(select(TripStop).where(TripStop.trip_id == trip.id).order_by(TripStop.sequence)).scalars()]
        out["routes"] = [{"id": r.id, "kind": r.kind, "provider": r.provider, "geometry_quality": r.geometry_quality,
                          "distance_m": r.distance_m, "duration_s": r.duration_s, "summary": r.summary,
                          "is_active": r.is_active, "coordinates": [[a, b] for a, b in line_coords(r.geometry)]}
                         for r in db.execute(select(TripRoute).where(TripRoute.trip_id == trip.id)
                                             .order_by(TripRoute.created_at)).scalars()]
        out["assignments"] = [{"action": a.action, "vehicle_id": a.vehicle_id, "driver_id": a.driver_id, "reason": a.reason,
                               "explanation": a.explanation, "created_at": a.created_at}
                              for a in db.execute(select(TripAssignment).where(TripAssignment.trip_id == trip.id)
                                                  .order_by(TripAssignment.created_at)).scalars()]
    return out
