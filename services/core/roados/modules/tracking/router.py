"""Tracking service API (deployed separately; also mounted in the core API for single-process development)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.modules.tracking import service
from roados.modules.tracking.models import SimulationRun
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.errors import Conflict, NotFound, PermissionDenied
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit, commit

router = APIRouter(prefix="/api/v1/tracking", tags=["tracking"])


class PointIn(BaseModel):
    vehicle_id: uuid.UUID
    trip_id: uuid.UUID | None = None
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    recorded_at: datetime
    speed_kph: float | None = Field(default=None, ge=0)
    heading: float | None = Field(default=None, ge=0, lt=360)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    source: Literal["SIMULATED", "DEVICE_REPORTED", "MANUAL_UPDATE"]
    telemetry: dict[str, Any] | None = None


class BatchIn(BaseModel):
    points: list[PointIn] = Field(min_length=1, max_length=500)


class IngestOut(BaseModel):
    accepted: int
    rejected: list[dict]
    stored: int | None = None
    late: int | None = None
    mode: str


@router.post("/locations", response_model=IngestOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Ingest GPS points (telematics API key: SIMULATED/DEVICE_REPORTED; users: MANUAL_UPDATE)")
def ingest(req: BatchIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    restrict = None
    if p.kind == "API_KEY":
        p.require(P.TRACKING_INGEST)
        allowed = {"SIMULATED", "DEVICE_REPORTED"}
    elif p.has(P.TRIPS_DRIVE) and not p.has(P.DISPATCH_READ):
        from roados.modules.drivers import service as drivers

        d = drivers.for_user(db, p)
        from roados.modules.dispatch.models import Trip

        trip = db.execute(select(Trip).where(Trip.driver_id == d.id, Trip.status == "IN_PROGRESS")).scalars().first()
        if trip is None:
            raise Conflict("No trip in progress", code="NO_ACTIVE_TRIP")
        restrict, allowed = trip.vehicle_id, {"MANUAL_UPDATE"}
    else:
        p.require(P.DISPATCH_READ)
        allowed = {"MANUAL_UPDATE"}
    org_id = p.require_active_org(OrgType.CARRIER)
    accepted, rejected = service.validate(db, [pt.model_dump() for pt in req.points], org_id=org_id,
                                          allowed_sources=allowed, restrict_vehicle=restrict)
    db.rollback()
    if get_settings().event_bus == "kafka":
        service.publish_raw(accepted)
        return {"accepted": len(accepted), "rejected": rejected, "mode": "queued"}
    stats = service.process_points(accepted)
    return {"accepted": len(accepted), "rejected": rejected, "stored": stats["stored"], "late": stats["late"],
            "mode": "inline"}


def _org_scope(p: Principal) -> uuid.UUID | None:
    p.require(P.TRACKING_READ)
    if p.is_platform_admin:
        return None
    return p.require_org(OrgType.CARRIER)


@router.get("/vehicles", summary="Latest position of every vehicle (with active trip context)")
def vehicles(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return service.fleet_positions(db, _org_scope(p))


@router.get("/vehicles/{vehicle_id}")
def vehicle(vehicle_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.fleet.service import get_owned

    _org_scope(p)
    v = get_owned(db, p, vehicle_id)
    return {"vehicle_id": v.id, "position": service.latest_position(v.id)}


@router.get("/vehicles/{vehicle_id}/history")
def vehicle_history(vehicle_id: uuid.UUID, trip_id: uuid.UUID | None = None, since: datetime | None = None,
                    until: datetime | None = None, max_points: int = Query(default=2000, ge=10, le=10000),
                    p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    from roados.modules.fleet.service import get_owned

    _org_scope(p)
    get_owned(db, p, vehicle_id)
    return service.history(db, vehicle_id, trip_id=trip_id, since=since, until=until, max_points=max_points)


@router.get("/status", summary="Whether simulated GPS sources are currently active (UI banner)")
def status_(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    org = None if p.is_platform_admin else p.org_id
    return {**service.simulation_active(db, org), "osrm": None}


# ------------------------------------------------------------------------------------- simulation control
PROFILES = ("NORMAL_HIGHWAY", "URBAN_CONGESTION", "TRAFFIC_DELAYS", "UNEXPECTED_STOPS", "ROUTE_DEVIATION",
            "BREAKDOWN", "DELIVERY_ARRIVAL")


class SimRunIn(BaseModel):
    trip_id: uuid.UUID
    profile: Literal["NORMAL_HIGHWAY", "URBAN_CONGESTION", "TRAFFIC_DELAYS", "UNEXPECTED_STOPS", "ROUTE_DEVIATION",
                     "BREAKDOWN", "DELIVERY_ARRIVAL"] = "NORMAL_HIGHWAY"
    time_scale: Decimal = Field(default=Decimal("60"), ge=1, le=600)
    options: dict[str, Any] = {}


class SimProgress(BaseModel):
    status: Literal["RUNNING", "COMPLETED", "STOPPED", "FAILED"] | None = None
    progress_pct: Decimal | None = Field(default=None, ge=0, le=100)
    points_sent: int | None = Field(default=None, ge=0)
    last_error: str | None = None


def _run_out(r: SimulationRun) -> dict:
    return {c: getattr(r, c) for c in ("id", "org_id", "trip_id", "vehicle_id", "profile", "time_scale", "status",
                                       "options", "started_at", "finished_at", "progress_pct", "points_sent",
                                       "last_error", "created_at", "claimed_by")}


@router.post("/simulation/runs", status_code=status.HTTP_201_CREATED,
             summary="Ask the external GPS simulator to drive a trip (SIMULATED source, clearly labelled)")
def create_run(req: SimRunIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.dispatch import service as dispatch

    p.require(P.SIMULATION_MANAGE)
    trip, _ = dispatch.get_visible(db, p, req.trip_id, lock=True)
    if trip.status not in ("ACCEPTED", "IN_PROGRESS"):
        raise Conflict("Only accepted or in-progress trips can be simulated", code="TRIP_NOT_SIMULATABLE")
    from roados.modules.fleet.models import Vehicle

    if (v := db.get(Vehicle, trip.vehicle_id)) is not None and v.status in ("BREAKDOWN", "MAINTENANCE", "OUT_OF_SERVICE"):
        raise Conflict(f"Vehicle is {v.status.lower().replace('_', ' ')}; resolve that before simulating movement",
                       code="VEHICLE_NOT_OPERATIONAL")
    if db.execute(select(SimulationRun.id).where(SimulationRun.trip_id == trip.id,
                                                 SimulationRun.status.in_(("PENDING", "RUNNING")))).first():
        raise Conflict("A simulation is already running for this trip", code="SIMULATION_ALREADY_RUNNING")
    run = SimulationRun(org_id=trip.org_id, trip_id=trip.id, vehicle_id=trip.vehicle_id, profile=req.profile,
                        time_scale=req.time_scale, options=req.options, created_by=p.user_id)
    trip.time_scale = req.time_scale
    db.add(run)
    db.flush()
    service.register_device(db, trip.org_id, trip.vehicle_id, f"SIM-{trip.vehicle_id.hex[:12]}", "ROADOS_SIMULATOR", True)
    audit(db, p, "simulation.run_created", "simulation_run", run.id, {"profile": req.profile, "trip": trip.reference})
    commit(db)
    return _run_out(run)


@router.get("/simulation/runs")
def list_runs(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    q = select(SimulationRun).order_by(SimulationRun.created_at.desc()).limit(100)
    if p.kind != "API_KEY":
        p.require(P.TRACKING_READ)
    if not p.is_platform_admin:
        q = q.where(SimulationRun.org_id == p.org_id)
    return [_run_out(r) for r in db.execute(q).scalars()]


@router.post("/simulation/runs/{run_id}/stop")
def stop_run(run_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require(P.SIMULATION_MANAGE)
    r = db.get(SimulationRun, run_id)
    if r is None or r.org_id != p.org_id:
        raise NotFound("Simulation run not found")
    if r.status in ("PENDING", "RUNNING"):
        r.status, r.finished_at = "STOPPED", datetime.now(UTC)
    commit(db)
    return _run_out(r)


@router.post("/simulation/claim", summary="Simulator: claim the next pending run for this organisation")
def claim(worker: str = Query(min_length=1, max_length=80), p: Principal = Depends(current_principal),
          db: Session = Depends(get_db)) -> dict | None:
    if p.kind != "API_KEY" or "simulation:read" not in p.permissions:
        raise PermissionDenied("Simulator API key with simulation:read scope required")
    from datetime import timedelta

    from sqlalchemy import and_, or_

    # PENDING runs, or RUNNING runs whose simulator stopped reporting (crashed/restarted) for over 2 minutes
    stale = datetime.now(UTC) - timedelta(minutes=2)
    r = db.execute(select(SimulationRun).where(
        SimulationRun.org_id == p.org_id,
        or_(SimulationRun.status == "PENDING", and_(SimulationRun.status == "RUNNING", SimulationRun.updated_at < stale)))
        .order_by(SimulationRun.created_at).limit(1).with_for_update(skip_locked=True)).scalar_one_or_none()
    if r is None:
        return None
    r.status, r.claimed_by, r.started_at = "RUNNING", worker, datetime.now(UTC)
    commit(db)
    return plan(r.id, p, db)


@router.get("/simulation/runs/{run_id}/plan", summary="Simulator: route to follow (planned trip route)")
def plan(run_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.dispatch.service import planned_route, planned_route_coords
    from roados.modules.shipments.models import Shipment
    from roados.platform.geo import to_latlon

    r = db.get(SimulationRun, run_id)
    if r is None or r.org_id != p.org_id:
        raise NotFound("Simulation run not found")
    from roados.modules.dispatch.models import Trip

    trip = db.get(Trip, r.trip_id)
    s = db.get(Shipment, trip.shipment_id)  # type: ignore[union-attr]
    route = planned_route(db, r.trip_id)
    # resume from the vehicle's current progress along the route (e.g. after a simulator restart)
    start_fraction = float(trip.progress_pct or 0) / 100 if trip else 0.0  # type: ignore[union-attr]
    return {"run": _run_out(r), "trip_id": r.trip_id, "vehicle_id": r.vehicle_id, "start_fraction": start_fraction,
            "route": [[a, b] for a, b in planned_route_coords(db, r.trip_id)],
            "route_quality": route.geometry_quality if route else None,
            "pickup": to_latlon(s.pickup_location), "delivery": to_latlon(s.delivery_location)}  # type: ignore[union-attr]


@router.patch("/simulation/runs/{run_id}")
def progress(run_id: uuid.UUID, req: SimProgress, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    r = db.execute(select(SimulationRun).where(SimulationRun.id == run_id).with_for_update()).scalar_one_or_none()
    if r is None or r.org_id != p.org_id:
        raise NotFound("Simulation run not found")
    if p.kind != "API_KEY":
        raise PermissionDenied("Only the simulator reports progress")
    if r.status in ("STOPPED", "COMPLETED", "FAILED"):
        return _run_out(r)  # the simulator polls this to learn it was stopped
    data = req.model_dump(exclude_unset=True)
    if data.get("status") in ("COMPLETED", "FAILED"):
        r.finished_at = datetime.now(UTC)
    for k, v in data.items():
        setattr(r, k, v)
    commit(db)
    return _run_out(r)

