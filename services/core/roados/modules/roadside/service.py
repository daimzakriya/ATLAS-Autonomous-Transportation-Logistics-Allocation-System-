"""RoadAssist: incident reporting and triage, provider directory and distance-based matching, the assistance job
lifecycle with charge authorisation, evidence, and resolution (repair on site, tow, or replacement vehicle)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import UploadFile
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from roados.db import next_reference
from roados.modules.roadside.models import (
    Incident,
    ProviderService,
    RepairOrder,
    RoadsideAssignment,
    RoadsideEvidence,
    RoadsideRequest,
    ServiceProvider,
)
from roados.platform import metrics, storage
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, InvalidTransition, NotFound, PermissionDenied, ValidationFailed
from roados.platform.events import emit
from roados.platform.geo import point, to_latlon
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit

CATEGORIES = ("ENGINE_FAILURE", "TIRE_PUNCTURE", "BATTERY_FAILURE", "ELECTRICAL_ISSUE", "FUEL_SHORTAGE", "ACCIDENT",
              "VEHICLE_OVERHEATING", "MECHANICAL_FAILURE", "TOWING_REQUIREMENT", "OTHER_EMERGENCY")
SERVICE_CATEGORIES = ("MECHANICAL", "TIRE", "BATTERY", "FUEL_DELIVERY", "TOWING", "ELECTRICAL", "EMERGENCY_RECOVERY")
SUGGESTED_SERVICE = {
    "ENGINE_FAILURE": "MECHANICAL", "MECHANICAL_FAILURE": "MECHANICAL", "VEHICLE_OVERHEATING": "MECHANICAL",
    "TIRE_PUNCTURE": "TIRE", "BATTERY_FAILURE": "BATTERY", "ELECTRICAL_ISSUE": "ELECTRICAL",
    "FUEL_SHORTAGE": "FUEL_DELIVERY", "ACCIDENT": "EMERGENCY_RECOVERY", "TOWING_REQUIREMENT": "TOWING",
    "OTHER_EMERGENCY": "MECHANICAL",
}
VEHICLE_DISABLING = set(CATEGORIES) - {"OTHER_EMERGENCY"}
ENGAGED = ("ACCEPTED", "AWAITING_APPROVAL", "APPROVED", "EN_ROUTE", "ARRIVED", "IN_PROGRESS")
PKT = ZoneInfo("Asia/Karachi")


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------------------------- priority
def prioritise(category: str, *, injuries: bool, road_blocked: bool, cargo_at_risk: bool, cargo_on_board: bool,
               temperature_controlled: bool, hazardous: bool, deadline_hours: float | None, at: datetime,
               scores: dict[str, int]) -> tuple[int, str, list[str]]:
    """Configurable rule set: base score per category (org setting `incident_category_scores`) + modifiers."""
    score = int(scores.get(category, 40))
    reasons = [f"{category.replace('_', ' ').lower()}: base {score}"]
    rules = [(injuries, 40, "injuries reported"), (road_blocked, 15, "road blocked"),
             (hazardous, 15, "hazardous cargo"), (cargo_at_risk, 10, "cargo at risk"),
             (temperature_controlled and cargo_on_board, 10, "temperature-controlled cargo on board"),
             (cargo_on_board and not temperature_controlled, 5, "cargo on board"),
             (deadline_hours is not None and deadline_hours < 12, 5, "delivery deadline within 12 h"),
             (not 6 <= at.astimezone(PKT).hour < 19, 5, "night time (PKT)")]
    for cond, pts, why in rules:
        if cond:
            score += pts
            reasons.append(f"+{pts} {why}")
    score = min(score, 100)
    severity = "CRITICAL" if injuries or score >= 80 else "HIGH" if score >= 60 else "MEDIUM" if score >= 35 else "LOW"
    return score, severity, reasons


# --------------------------------------------------------------------------------------------- incidents
def get_incident(db: Session, p: Principal, incident_id: uuid.UUID, lock: bool = False) -> tuple[Incident, str]:
    q = select(Incident).where(Incident.id == incident_id)
    if lock:
        q = q.with_for_update()
    inc = db.execute(q).scalar_one_or_none()
    if inc is None:
        raise NotFound("Incident not found")
    if p.is_platform_admin:
        return inc, "ADMIN"
    if p.org_id == inc.org_id and (p.has(P.INCIDENTS_READ) or p.has(P.INCIDENTS_REPORT)):
        return inc, "CARRIER"
    if p.org_type == OrgType.ROADSIDE_PROVIDER and db.execute(
            select(RoadsideAssignment.id).join(RoadsideRequest, RoadsideRequest.id == RoadsideAssignment.request_id)
            .where(RoadsideRequest.incident_id == inc.id, RoadsideAssignment.provider_org_id == p.org_id)).first():
        return inc, "PROVIDER"
    raise NotFound("Incident not found")


def report(db: Session, p: Principal, *, category: str, description: str | None, vehicle_id: uuid.UUID | None,
           lat: float | None, lon: float | None, injuries: bool, road_blocked: bool, cargo_at_risk: bool,
           client_id: str | None) -> Incident:
    from roados.modules.dispatch import service as dispatch
    from roados.modules.drivers import service as drivers
    from roados.modules.fleet import service as fleet
    from roados.modules.organizations.service import get_settings_for
    from roados.modules.shipments import service as shipments
    from roados.modules.shipments.state import CARGO_ON_BOARD, S
    from roados.modules.tracking import service as tracking

    if category not in CATEGORIES:
        raise ValidationFailed(f"category must be one of {', '.join(CATEGORIES)}")
    if client_id:
        dup = db.execute(select(Incident).where(Incident.client_id == client_id)).scalar_one_or_none()
        if dup is not None:
            return dup  # offline queue replay: same incident
    org_id = p.require_org(OrgType.CARRIER)
    driver = None
    if p.has(P.INCIDENTS_MANAGE):
        if vehicle_id is None:
            raise ValidationFailed("vehicle_id is required")
        v = fleet.get_owned(db, p, vehicle_id, lock=True)
    else:
        p.require(P.INCIDENTS_REPORT)
        driver = drivers.for_user(db, p)
        from roados.modules.dispatch.models import Trip

        t = db.execute(select(Trip).where(Trip.driver_id == driver.id, Trip.status.in_(("IN_PROGRESS", "ACCEPTED")))
                       .order_by((Trip.status == "IN_PROGRESS").desc(), Trip.planned_start_at).limit(1)).scalars().first()
        vid = vehicle_id or (t.vehicle_id if t else driver.assigned_vehicle_id)
        if vid is None:
            raise ValidationFailed("No vehicle is associated with you; specify vehicle_id")
        v = fleet.get_owned(db, p, vid, lock=True)
    trip = dispatch.active_trip_for_vehicle(db, v.id)
    s = shipments.get(db, trip.shipment_id) if trip else None
    if driver is None and trip is not None:
        driver = drivers.get(db, trip.driver_id)
    source = "DEVICE_GPS"
    if lat is None or lon is None:
        pos = tracking.latest_position(v.id)
        if pos:
            lat, lon, source = pos["lat"], pos["lon"], "LAST_KNOWN"
        else:
            source = None  # type: ignore[assignment]
    else:
        source = "DEVICE_GPS" if not p.has(P.INCIDENTS_MANAGE) else "MANUAL"
    now = _now()
    on_board = bool(s and S(s.status) in CARGO_ON_BOARD)
    hours_left = (s.delivery_deadline - now).total_seconds() / 3600 if s and s.delivery_deadline else None
    score, severity, reasons = prioritise(
        category, injuries=injuries, road_blocked=road_blocked, cargo_at_risk=cargo_at_risk, cargo_on_board=on_board,
        temperature_controlled=bool(s and s.temperature_controlled), hazardous=bool(s and s.hazardous),
        deadline_hours=hours_left, at=now, scores=get_settings_for(db, org_id)["incident_category_scores"])
    year = now.year
    inc = Incident(org_id=org_id, reference=f"INC-{year}-{next_reference(db, f'incident:{year}'):06d}",
                   vehicle_id=v.id, trip_id=trip.id if trip else None, shipment_id=s.id if s else None,
                   driver_id=driver.id if driver else None, reported_by=p.user_id, category=category,
                   description=description, severity=severity, priority_score=score, priority_reasons=reasons,
                   location=point(lat, lon) if lat is not None and lon is not None else None, location_source=source,
                   injuries_reported=injuries, road_blocked=road_blocked, cargo_at_risk=cargo_at_risk,
                   escalated=severity == "CRITICAL", escalated_at=now if severity == "CRITICAL" else None,
                   client_id=client_id)
    db.add(inc)
    db.flush()
    if category in VEHICLE_DISABLING and v.status not in ("MAINTENANCE", "OUT_OF_SERVICE"):
        fleet.set_status(db, v, "BREAKDOWN", reason=f"{inc.reference}: {category.replace('_', ' ').lower()}",
                         user_id=p.user_id, related_type="incident", related_id=inc.id)
    metrics.INCIDENTS.labels(category, severity).inc()
    emit(db, "VehicleBreakdownReported", {
        "incident_id": inc.id, "reference": inc.reference, "vehicle_id": v.id, "trip_id": inc.trip_id,
        "shipment_id": inc.shipment_id, "carrier_org_id": org_id, "category": category, "severity": severity,
        "lat": lat, "lon": lon}, aggregate_type="incident", aggregate_id=inc.id, tenant_id=org_id)
    audit(db, p, "incident.reported", "incident", inc.id, {"category": category, "severity": severity, "score": score})
    return inc


def list_incidents(db: Session, p: Principal, *, status: list[str] | None, open_only: bool) -> list[Incident]:
    q = select(Incident)
    if p.org_type == OrgType.ROADSIDE_PROVIDER:
        q = q.join(RoadsideRequest, RoadsideRequest.incident_id == Incident.id).join(
            RoadsideAssignment, RoadsideAssignment.request_id == RoadsideRequest.id
        ).where(RoadsideAssignment.provider_org_id == p.org_id).distinct()
    elif not p.is_platform_admin:
        if not (p.has(P.INCIDENTS_READ) or p.has(P.INCIDENTS_REPORT)):
            raise PermissionDenied("Not allowed")
        q = q.where(Incident.org_id == p.require_org())
        if not p.has(P.INCIDENTS_READ):  # drivers see only their own reports
            q = q.where(Incident.reported_by == p.user_id)
    if status:
        q = q.where(Incident.status.in_(status))
    elif open_only:
        q = q.where(Incident.status.notin_(("RESOLVED", "CLOSED", "CANCELLED")))
    return list(db.execute(q.order_by(Incident.priority_score.desc(), Incident.reported_at.desc()).limit(300)).scalars())


def acknowledge(db: Session, p: Principal, incident_id: uuid.UUID) -> Incident:
    p.require(P.INCIDENTS_MANAGE)
    inc, role = get_incident(db, p, incident_id, lock=True)
    if role not in ("CARRIER", "ADMIN"):
        raise PermissionDenied("Not allowed")
    if inc.status == "OPEN":
        inc.status, inc.acknowledged_by, inc.acknowledged_at = "ACKNOWLEDGED", p.user_id, _now()
        audit(db, p, "incident.acknowledged", "incident", inc.id)
    return inc


def escalate(db: Session, p: Principal, incident_id: uuid.UUID, reason: str) -> Incident:
    from roados.modules.notifications import service as notifications
    from roados.modules.organizations import service as orgs

    p.require(P.INCIDENTS_MANAGE)
    inc, _ = get_incident(db, p, incident_id, lock=True)
    inc.escalated, inc.escalated_at = True, _now()
    if inc.severity != "CRITICAL":
        inc.severity = "CRITICAL" if inc.severity == "HIGH" else "HIGH"
    notifications.notify_users(db, orgs.member_user_ids(db, inc.org_id, {"ORG_OWNER", "ORG_ADMIN", "FLEET_MANAGER"}),
                               event_type="IncidentEscalated", title=f"{inc.reference} escalated",
                               body=reason, severity="CRITICAL", entity_type="incident", entity_id=str(inc.id),
                               link=f"/incidents/{inc.id}", org_id=inc.org_id)
    audit(db, p, "incident.escalated", "incident", inc.id, {"reason": reason})
    return inc


# ------------------------------------------------------------------------------------------- providers
def nearby_providers(db: Session, p: Principal, incident_id: uuid.UUID, service_category: str | None) -> list[dict]:
    from roados.modules.organizations.service import get_settings_for

    p.require(P.INCIDENTS_MANAGE)
    inc, _ = get_incident(db, p, incident_id)
    if inc.location is None:
        raise ValidationFailed("Incident has no location; update it before searching providers", code="NO_LOCATION")
    category = service_category or SUGGESTED_SERVICE[inc.category]
    radius_km = int(get_settings_for(db, inc.org_id)["roadside_search_radius_km"])
    rows = db.execute(text("""
        SELECT sp.id, sp.org_id, sp.display_name, sp.base_city, sp.phone, sp.rating, sp.coverage_radius_km,
               ps.callout_fee, ps.per_km_fee,
               ST_Distance(sp.base_location, i.location) / 1000.0 AS km,
               ST_Y(sp.base_location::geometry) lat, ST_X(sp.base_location::geometry) lon
        FROM service_providers sp
        JOIN organizations o ON o.id = sp.org_id AND o.status = 'ACTIVE'
        JOIN provider_services ps ON ps.provider_id = sp.id AND ps.category = :cat AND ps.active
        JOIN incidents i ON i.id = :inc
        WHERE sp.verified AND sp.is_available
          AND ST_DWithin(sp.base_location, i.location, LEAST(sp.coverage_radius_km, :radius) * 1000)
        ORDER BY km LIMIT 15"""), {"cat": category, "inc": inc.id, "radius": radius_km}).all()
    out = []
    for r in rows:
        km = Decimal(str(round(r.km, 1)))
        estimate = (r.callout_fee + r.per_km_fee * km).quantize(Decimal("0.01"))
        out.append({"provider_id": r.id, "provider_org_id": r.org_id, "name": r.display_name, "base_city": r.base_city,
                    "phone": r.phone, "rating": r.rating, "distance_km": km, "service_category": category,
                    "estimated_cost": estimate, "estimated_arrival_minutes": int(float(km) / 45 * 60) + 15,
                    "location": {"lat": r.lat, "lon": r.lon},
                    "explanation": f"{r.display_name} offers {category.lower().replace('_', ' ')}, is verified and "
                                   f"available, {km} km away (coverage {r.coverage_radius_km} km)."})
    return out


def request_assistance(db: Session, p: Principal, incident_id: uuid.UUID, service_category: str,
                       provider_ids: list[uuid.UUID], notes: str | None) -> RoadsideRequest:
    from roados.modules.organizations.service import get_settings_for

    p.require(P.INCIDENTS_MANAGE)
    inc, role = get_incident(db, p, incident_id, lock=True)
    if role != "CARRIER":
        raise PermissionDenied("Only the carrier requests assistance")
    if service_category not in SERVICE_CATEGORIES:
        raise ValidationFailed("Unknown service category")
    if inc.status in ("RESOLVED", "CLOSED", "CANCELLED"):
        raise InvalidTransition("Incident is closed")
    if db.execute(select(RoadsideRequest.id).where(RoadsideRequest.incident_id == inc.id,
                                                   RoadsideRequest.status.in_(("OPEN", "ASSIGNED")))).first():
        raise Conflict("An assistance request is already active for this incident", code="REQUEST_ACTIVE")
    eligible = {c["provider_id"]: c for c in nearby_providers(db, p, incident_id, service_category)}
    bad = [str(x) for x in provider_ids if x not in eligible]
    if bad:
        raise ValidationFailed("Some providers are not eligible (distance, verification, availability or service)",
                               details={"provider_ids": bad})
    req = RoadsideRequest(incident_id=inc.id, carrier_org_id=inc.org_id, service_category=service_category,
                          requested_by=p.user_id, notes=notes,
                          approval_limit=Decimal(get_settings_for(db, inc.org_id)["roadside_approval_limit"]))
    db.add(req)
    db.flush()
    for pid in provider_ids:
        c = eligible[pid]
        db.add(RoadsideAssignment(request_id=req.id, provider_id=pid, provider_org_id=c["provider_org_id"],
                                  distance_km=c["distance_km"]))
    inc.status = "ASSISTANCE_REQUESTED"
    inc.acknowledged_at = inc.acknowledged_at or _now()
    db.flush()
    emit(db, "RoadsideRequestCreated", {"request_id": req.id, "incident_id": inc.id, "carrier_org_id": inc.org_id,
                                        "service_category": service_category,
                                        "provider_org_ids": [eligible[x]["provider_org_id"] for x in provider_ids]},
         aggregate_type="incident", aggregate_id=inc.id, tenant_id=inc.org_id)
    _timeline(db, inc, f"Roadside assistance requested ({service_category.lower().replace('_', ' ')})")
    audit(db, p, "roadside.requested", "roadside_request", req.id, {"providers": len(provider_ids)})
    return req


def _timeline(db: Session, inc: Incident, title: str, note: str | None = None) -> None:
    if inc.shipment_id:
        from roados.modules.shipments.service import add_timeline_entry

        add_timeline_entry(db, inc.shipment_id, "EXCEPTION", f"{inc.reference}: {title}", note=note)


def _assignment_for_provider(db: Session, p: Principal, assignment_id: uuid.UUID) -> tuple[RoadsideAssignment, RoadsideRequest, Incident]:
    p.require(P.ROADSIDE_JOBS)
    a = db.execute(select(RoadsideAssignment).where(RoadsideAssignment.id == assignment_id).with_for_update()).scalar_one_or_none()
    if a is None or a.provider_org_id != p.org_id:
        raise NotFound("Job not found")
    req = db.execute(select(RoadsideRequest).where(RoadsideRequest.id == a.request_id).with_for_update()).scalar_one()
    inc = db.execute(select(Incident).where(Incident.id == req.incident_id).with_for_update()).scalar_one()
    return a, req, inc


def provider_jobs(db: Session, p: Principal, status: list[str] | None) -> list[dict]:
    p.require(P.ROADSIDE_JOBS)
    q = select(RoadsideAssignment, RoadsideRequest, Incident).join(
        RoadsideRequest, RoadsideRequest.id == RoadsideAssignment.request_id).join(
        Incident, Incident.id == RoadsideRequest.incident_id).where(RoadsideAssignment.provider_org_id == p.org_id)
    if status:
        q = q.where(RoadsideAssignment.status.in_(status))
    return [job_out(db, a, req, inc, provider_view=True)
            for a, req, inc in db.execute(q.order_by(RoadsideAssignment.offered_at.desc()).limit(200)).all()]


def provider_accept(db: Session, p: Principal, assignment_id: uuid.UUID, eta_minutes: int, quoted: Decimal) -> RoadsideAssignment:
    a, req, inc = _assignment_for_provider(db, p, assignment_id)
    if a.status != "OFFERED":
        raise InvalidTransition(f"Job is {a.status}")
    if req.status != "OPEN":
        raise Conflict("Another provider has already taken this job", code="JOB_TAKEN")
    needs_approval = quoted > req.approval_limit
    a.status = "AWAITING_APPROVAL" if needs_approval else "APPROVED"
    a.eta_minutes, a.quoted_amount, a.responded_at = eta_minutes, quoted, _now()
    if not needs_approval:
        a.approved_amount, a.approved_at = quoted, _now()  # within the carrier's pre-authorised limit
    for other in db.execute(select(RoadsideAssignment).where(RoadsideAssignment.request_id == req.id,
                                                             RoadsideAssignment.id != a.id,
                                                             RoadsideAssignment.status == "OFFERED")).scalars():
        other.status = "WITHDRAWN"
    req.status = "ASSIGNED"
    inc.status = "PROVIDER_ASSIGNED"
    metrics.ROADSIDE_RESPONSE_SECONDS.observe((a.responded_at - a.offered_at).total_seconds())
    emit(db, "RoadsideProviderAssigned", {"request_id": req.id, "assignment_id": a.id, "incident_id": inc.id,
                                          "provider_org_id": p.org_id, "carrier_org_id": inc.org_id,
                                          "eta_minutes": eta_minutes, "requires_approval": needs_approval},
         aggregate_type="incident", aggregate_id=inc.id, tenant_id=inc.org_id)
    _timeline(db, inc, f"Provider accepted, ETA {eta_minutes} min", note=f"Quote {quoted} PKR"
              + (" (above approval limit: awaiting dispatcher approval)" if needs_approval else ""))
    audit(db, p, "roadside.accepted", "roadside_assignment", a.id, {"eta": eta_minutes, "quote": quoted})
    return a


def provider_decline(db: Session, p: Principal, assignment_id: uuid.UUID, reason: str) -> RoadsideAssignment:
    a, req, inc = _assignment_for_provider(db, p, assignment_id)
    if a.status != "OFFERED":
        raise InvalidTransition(f"Job is {a.status}")
    a.status, a.decline_reason, a.responded_at = "DECLINED", reason, _now()
    audit(db, p, "roadside.declined", "roadside_assignment", a.id, {"reason": reason})
    return a


def decide_quote(db: Session, p: Principal, assignment_id: uuid.UUID, approve: bool, note: str | None) -> RoadsideAssignment:
    p.require(P.INCIDENTS_MANAGE)
    a = db.execute(select(RoadsideAssignment).where(RoadsideAssignment.id == assignment_id).with_for_update()).scalar_one_or_none()
    if a is None:
        raise NotFound("Job not found")
    req = db.get(RoadsideRequest, a.request_id)
    if req is None or req.carrier_org_id != p.org_id:
        raise NotFound("Job not found")
    inc = db.get(Incident, req.incident_id)
    if a.status != "AWAITING_APPROVAL":
        raise InvalidTransition("Nothing to approve")
    if approve:
        a.status, a.approved_amount, a.approved_by, a.approved_at = "APPROVED", a.quoted_amount, p.user_id, _now()
    else:
        a.status = "CANCELLED"
        req.status = "OPEN"  # dispatcher may offer the job to another provider
        inc.status = "ASSISTANCE_REQUESTED"  # type: ignore[union-attr]
    _timeline(db, inc, "Provider quote " + ("approved" if approve else "rejected"), note=note)  # type: ignore[arg-type]
    audit(db, p, "roadside.quote_decided", "roadside_assignment", a.id, {"approved": approve, "amount": a.quoted_amount})
    return a


_PROGRESS = {"EN_ROUTE": ("APPROVED",), "ARRIVED": ("EN_ROUTE",), "IN_PROGRESS": ("ARRIVED",)}


def provider_progress(db: Session, p: Principal, assignment_id: uuid.UUID, status: str, eta_minutes: int | None) -> RoadsideAssignment:
    a, req, inc = _assignment_for_provider(db, p, assignment_id)
    if status not in _PROGRESS or a.status not in _PROGRESS[status]:
        raise InvalidTransition(f"Cannot move job from {a.status} to {status}")
    a.status = status
    now = _now()
    if status == "EN_ROUTE":
        a.en_route_at = now
        if eta_minutes:
            a.eta_minutes = eta_minutes
    elif status == "ARRIVED":
        a.arrived_at = now
    elif status == "IN_PROGRESS":
        a.started_at = now
        inc.status = "IN_PROGRESS"
    emit(db, "RoadsideJobStatusChanged", {"assignment_id": a.id, "incident_id": inc.id, "carrier_org_id": inc.org_id,
                                          "status": status}, aggregate_type="incident", aggregate_id=inc.id,
         tenant_id=inc.org_id)
    _timeline(db, inc, {"EN_ROUTE": "Provider en route", "ARRIVED": "Provider arrived on site",
                        "IN_PROGRESS": "Repair / recovery in progress"}[status])
    return a


def provider_complete(db: Session, p: Principal, assignment_id: uuid.UUID, *, work_summary: str, parts: list[dict],
                      labour: Decimal, parts_amount: Decimal, other: Decimal, outcome: str,
                      vehicle_operational: bool) -> RepairOrder:
    a, req, inc = _assignment_for_provider(db, p, assignment_id)
    if a.status != "IN_PROGRESS":
        raise InvalidTransition("Start the job before completing it")
    total = (labour + parts_amount + other).quantize(Decimal("0.01"))
    within = a.approved_amount is not None and total <= a.approved_amount
    ro = RepairOrder(assignment_id=a.id, incident_id=inc.id, provider_org_id=p.org_id, carrier_org_id=inc.org_id,  # type: ignore[arg-type]
                     work_summary=work_summary, parts=parts, labour_amount=labour, parts_amount=parts_amount,
                     other_amount=other, total_amount=total, outcome=outcome, vehicle_operational=vehicle_operational,
                     status="APPROVED" if within else "SUBMITTED", approved_at=_now() if within else None)
    db.add(ro)
    a.status, a.completed_at = "COMPLETED", _now()
    req.status = "COMPLETED"
    db.flush()
    emit(db, "RepairCompleted", {"repair_order_id": ro.id, "assignment_id": a.id, "incident_id": inc.id,
                                 "vehicle_id": inc.vehicle_id, "carrier_org_id": inc.org_id, "provider_org_id": p.org_id,
                                 "total_amount": total, "currency": ro.currency, "vehicle_operational": vehicle_operational},
         aggregate_type="incident", aggregate_id=inc.id, tenant_id=inc.org_id)
    _timeline(db, inc, f"Service completed: {outcome.lower().replace('_', ' ')}",
              note=f"Charges {total} PKR" + ("" if within else " — exceed the approved amount, carrier review required"))
    if within:
        from roados.modules.billing import service as billing

        billing.on_repair_approved(db, ro)
    audit(db, p, "roadside.completed", "repair_order", ro.id, {"total": total, "outcome": outcome})
    return ro


def decide_repair_charges(db: Session, p: Principal, repair_order_id: uuid.UUID, approve: bool, note: str | None) -> RepairOrder:
    from roados.modules.billing import service as billing

    p.require(P.INCIDENTS_MANAGE)
    ro = db.execute(select(RepairOrder).where(RepairOrder.id == repair_order_id).with_for_update()).scalar_one_or_none()
    if ro is None or ro.carrier_org_id != p.org_id:
        raise NotFound("Repair order not found")
    if ro.status != "SUBMITTED":
        raise InvalidTransition(f"Repair order is {ro.status}")
    ro.status = "APPROVED" if approve else "DISPUTED"
    ro.approved_by, ro.approved_at = p.user_id, _now()
    if approve:
        billing.on_repair_approved(db, ro)
    audit(db, p, "roadside.charges_decided", "repair_order", ro.id, {"approved": approve, "note": note})
    return ro


def resolve(db: Session, p: Principal, incident_id: uuid.UUID, resolution: str, note: str | None) -> Incident:
    """Dispatcher closes the incident. Repaired -> the vehicle and shipment resume. Towed -> vehicle goes to
    maintenance and the load must be reassigned. Replacement -> a new trip must already carry the load."""
    from roados.modules.dispatch import service as dispatch
    from roados.modules.fleet import service as fleet
    from roados.modules.shipments import service as shipments

    p.require(P.INCIDENTS_MANAGE)
    inc, role = get_incident(db, p, incident_id, lock=True)
    if role not in ("CARRIER", "ADMIN"):
        raise PermissionDenied("Not allowed")
    if inc.status in ("RESOLVED", "CLOSED", "CANCELLED"):
        raise InvalidTransition("Incident already resolved")
    if resolution not in ("REPAIRED_ON_SITE", "TOWED", "REPLACEMENT_VEHICLE", "SELF_RESOLVED", "OTHER"):
        raise ValidationFailed("Unknown resolution")
    live = db.execute(select(RoadsideAssignment.status).join(RoadsideRequest, RoadsideRequest.id == RoadsideAssignment.request_id)
                      .where(RoadsideRequest.incident_id == inc.id, RoadsideAssignment.status.in_(ENGAGED))).first()
    if live:
        raise Conflict(f"A provider job is still {live[0]}; wait for completion or cancel it", code="JOB_IN_PROGRESS")
    v = fleet.get(db, inc.vehicle_id, lock=True)
    trip = dispatch.get_trip(db, inc.trip_id) if inc.trip_id else None
    s = shipments.get(db, inc.shipment_id, lock=True) if inc.shipment_id else None
    if resolution in ("REPAIRED_ON_SITE", "SELF_RESOLVED", "OTHER"):
        if v.status == "BREAKDOWN":
            on_trip = trip is not None and trip.status == "IN_PROGRESS"
            fleet.set_status(db, v, "IN_TRANSIT" if on_trip else "AVAILABLE", reason=f"{inc.reference} resolved",
                             user_id=p.user_id, related_type="incident", related_id=inc.id)
        if s is not None and trip is not None and trip.status in ("IN_PROGRESS", "ACCEPTED", "ASSIGNED"):
            shipments.resume_after_incident(db, s, note=f"{inc.reference} resolved: journey resumed")
        if trip is not None:
            dispatch.resolve_exceptions(db, trip.id, "BREAKDOWN", f"{inc.reference} resolved")
    elif resolution == "TOWED":
        from roados.modules.maintenance import service as maintenance

        maintenance.open_corrective_from_incident(db, p, inc)
    elif resolution == "REPLACEMENT_VEHICLE":
        if s is None or dispatch.active_trip_for_shipment(db, s.id) is None or (
                trip is not None and dispatch.active_trip_for_shipment(db, s.id).id == trip.id):  # type: ignore[union-attr]
            raise Conflict("Reassign the load to a replacement vehicle first", code="NO_REPLACEMENT_TRIP")
        from roados.modules.maintenance import service as maintenance

        maintenance.open_corrective_from_incident(db, p, inc)
        shipments.resume_after_incident(db, s, note=f"{inc.reference}: load continues on replacement vehicle")
    inc.status, inc.resolution, inc.resolution_note, inc.resolved_at = "RESOLVED", resolution, note, _now()
    emit(db, "IncidentResolved", {"incident_id": inc.id, "vehicle_id": inc.vehicle_id, "trip_id": inc.trip_id,
                                  "shipment_id": inc.shipment_id, "carrier_org_id": inc.org_id, "resolution": resolution},
         aggregate_type="incident", aggregate_id=inc.id, tenant_id=inc.org_id)
    _timeline(db, inc, f"Incident resolved ({resolution.lower().replace('_', ' ')})", note=note)
    audit(db, p, "incident.resolved", "incident", inc.id, {"resolution": resolution})
    return inc


# --------------------------------------------------------------------------------------------- evidence
def add_evidence(db: Session, p: Principal, incident_id: uuid.UUID, kind: str, file: UploadFile,
                 assignment_id: uuid.UUID | None) -> RoadsideEvidence:
    inc, role = get_incident(db, p, incident_id)
    if kind not in ("PHOTO", "RECEIPT", "REPORT"):
        raise ValidationFailed("kind must be PHOTO, RECEIPT or REPORT")
    if role == "PROVIDER" and assignment_id is None:
        raise ValidationFailed("Providers attach evidence to their job (assignment_id)")
    stored = storage.store(file, org_id=p.org_id, area=f"incidents/{inc.id}")  # type: ignore[arg-type]
    ev = RoadsideEvidence(incident_id=inc.id, assignment_id=assignment_id, org_id=p.org_id, uploaded_by=p.user_id,  # type: ignore[arg-type]
                          kind=kind, file_key=stored.key, file_name=stored.file_name, content_type=stored.content_type,
                          size_bytes=stored.size_bytes)
    db.add(ev)
    db.flush()
    audit(db, p, "incident.evidence_added", "roadside_evidence", ev.id, {"kind": kind})
    return ev


# ------------------------------------------------------------------------------------------- profile
def provider_profile(db: Session, p: Principal) -> ServiceProvider | None:
    p.require_org(OrgType.ROADSIDE_PROVIDER)
    return db.execute(select(ServiceProvider).where(ServiceProvider.org_id == p.org_id)).scalar_one_or_none()


def upsert_profile(db: Session, p: Principal, data: dict[str, Any]) -> ServiceProvider:
    from roados.modules.organizations.service import get_org

    p.require(P.ROADSIDE_PROFILE)
    org_id = p.require_org(OrgType.ROADSIDE_PROVIDER)
    sp = provider_profile(db, p)
    loc = data.pop("base_location")
    services = data.pop("services")
    if sp is None:
        sp = ServiceProvider(org_id=org_id, display_name=data.get("display_name") or get_org(db, org_id).name,
                             base_city=data["base_city"], base_location=point(loc["lat"], loc["lon"]),
                             coverage_radius_km=data["coverage_radius_km"], phone=data["phone"])
        db.add(sp)
        db.flush()
    for k, v in data.items():
        if v is not None:
            setattr(sp, k, v)
    sp.base_location = point(loc["lat"], loc["lon"])
    existing = {s.category: s for s in db.execute(select(ProviderService).where(ProviderService.provider_id == sp.id)).scalars()}
    for svc in services:
        if svc["category"] not in SERVICE_CATEGORIES:
            raise ValidationFailed(f"Unknown service category {svc['category']}")
        row = existing.pop(svc["category"], None) or ProviderService(provider_id=sp.id, category=svc["category"])
        row.callout_fee, row.per_km_fee, row.active = svc["callout_fee"], svc.get("per_km_fee", Decimal("0")), True
        db.add(row)
    for row in existing.values():
        row.active = False
    audit(db, p, "provider.profile_updated", "service_provider", sp.id)
    return sp


def set_availability(db: Session, p: Principal, available: bool) -> ServiceProvider:
    p.require(P.ROADSIDE_JOBS)
    sp = provider_profile(db, p)
    if sp is None:
        raise NotFound("Create your provider profile first")
    sp.is_available = available
    audit(db, p, "provider.availability", "service_provider", sp.id, {"available": available})
    return sp


def admin_list_providers(db: Session, p: Principal, verified: bool | None) -> list[ServiceProvider]:
    p.require(P.PLATFORM_ADMIN)
    q = select(ServiceProvider)
    if verified is not None:
        q = q.where(ServiceProvider.verified.is_(verified))
    return list(db.execute(q.order_by(ServiceProvider.display_name)).scalars())


def admin_verify(db: Session, p: Principal, provider_id: uuid.UUID, verified: bool) -> ServiceProvider:
    p.require(P.PLATFORM_ADMIN)
    sp = db.get(ServiceProvider, provider_id)
    if sp is None:
        raise NotFound("Provider not found")
    sp.verified = verified
    audit(db, p, "provider.verified" if verified else "provider.unverified", "service_provider", sp.id, org_id=sp.org_id)
    return sp


# -------------------------------------------------------------------------------------------- read models
def provider_out(db: Session, sp: ServiceProvider) -> dict:
    services = db.execute(select(ProviderService).where(ProviderService.provider_id == sp.id,
                                                        ProviderService.active.is_(True))).scalars()
    return {**{c: getattr(sp, c) for c in ("id", "org_id", "display_name", "base_city", "coverage_radius_km", "phone",
                                           "is_available", "verified", "operating_hours", "rating", "created_at")},
            "base_location": to_latlon(sp.base_location),
            "services": [{"category": s.category, "callout_fee": s.callout_fee, "per_km_fee": s.per_km_fee}
                         for s in services]}


def job_out(db: Session, a: RoadsideAssignment, req: RoadsideRequest, inc: Incident, provider_view: bool = False) -> dict:
    from roados.modules.fleet.models import Vehicle

    v = db.get(Vehicle, inc.vehicle_id)
    ro = db.execute(select(RepairOrder).where(RepairOrder.assignment_id == a.id)).scalar_one_or_none()
    sp = db.get(ServiceProvider, a.provider_id)
    return {
        **{c: getattr(a, c) for c in ("id", "status", "distance_km", "eta_minutes", "quoted_amount", "approved_amount",
                                      "offered_at", "responded_at", "en_route_at", "arrived_at", "started_at",
                                      "completed_at", "decline_reason", "provider_org_id", "provider_id")},
        "provider_name": sp.display_name if sp else None,
        "request": {"id": req.id, "service_category": req.service_category, "status": req.status, "notes": req.notes,
                    "approval_limit": None if provider_view else req.approval_limit},
        "incident": {"id": inc.id, "reference": inc.reference, "category": inc.category, "severity": inc.severity,
                     "description": inc.description, "location": to_latlon(inc.location),
                     "injuries_reported": inc.injuries_reported, "road_blocked": inc.road_blocked,
                     "reported_at": inc.reported_at},
        "vehicle": {"fleet_code": v.fleet_code, "registration_number": v.registration_number, "category": v.category,
                    "make": v.make, "model": v.model} if v else None,
        "repair_order": {"id": ro.id, "total_amount": ro.total_amount, "status": ro.status, "outcome": ro.outcome,
                         "work_summary": ro.work_summary, "vehicle_operational": ro.vehicle_operational} if ro else None,
    }


def incident_out(db: Session, inc: Incident, role: str, detail: bool = False,
                 viewer_org_id: uuid.UUID | None = None) -> dict:
    from roados.modules.fleet.models import Vehicle

    v = db.get(Vehicle, inc.vehicle_id)
    out: dict[str, Any] = {
        **{c: getattr(inc, c) for c in (
            "id", "org_id", "reference", "vehicle_id", "trip_id", "shipment_id", "driver_id", "category", "description",
            "severity", "priority_score", "priority_reasons", "status", "location_source", "injuries_reported",
            "road_blocked", "cargo_at_risk", "escalated", "reported_at", "acknowledged_at", "resolved_at", "resolution",
            "resolution_note")},
        "location": to_latlon(inc.location),
        "vehicle": {"fleet_code": v.fleet_code, "registration_number": v.registration_number, "status": v.status} if v else None,
        "suggested_service": SUGGESTED_SERVICE[inc.category],
    }
    if detail:
        rows = db.execute(select(RoadsideAssignment, RoadsideRequest).join(
            RoadsideRequest, RoadsideRequest.id == RoadsideAssignment.request_id).where(
            RoadsideRequest.incident_id == inc.id).order_by(RoadsideAssignment.offered_at)).all()
        out["jobs"] = [job_out(db, a, r, inc, provider_view=role == "PROVIDER") for a, r in rows
                       if role != "PROVIDER" or a.provider_org_id == viewer_org_id]
        out["evidence"] = [{"id": e.id, "kind": e.kind, "file_name": e.file_name, "created_at": e.created_at}
                           for e in db.execute(select(RoadsideEvidence).where(RoadsideEvidence.incident_id == inc.id)).scalars()]
    return out

