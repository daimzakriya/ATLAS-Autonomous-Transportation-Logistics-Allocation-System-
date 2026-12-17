from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from roados.modules.roadside import service
from roados.modules.roadside.models import RepairOrder, RoadsideAssignment, RoadsideRequest
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.geo import LatLon
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1", tags=["roadside"])

IncidentCategory = Literal["ENGINE_FAILURE", "TIRE_PUNCTURE", "BATTERY_FAILURE", "ELECTRICAL_ISSUE", "FUEL_SHORTAGE",
                           "ACCIDENT", "VEHICLE_OVERHEATING", "MECHANICAL_FAILURE", "TOWING_REQUIREMENT",
                           "OTHER_EMERGENCY"]
ServiceCategory = Literal["MECHANICAL", "TIRE", "BATTERY", "FUEL_DELIVERY", "TOWING", "ELECTRICAL", "EMERGENCY_RECOVERY"]


class IncidentIn(BaseModel):
    category: IncidentCategory
    description: str | None = Field(default=None, max_length=2000)
    vehicle_id: uuid.UUID | None = None
    location: LatLon | None = None
    injuries_reported: bool = False
    road_blocked: bool = False
    cargo_at_risk: bool = False
    client_id: str | None = Field(default=None, max_length=64)


class AssistIn(BaseModel):
    service_category: ServiceCategory
    provider_ids: list[uuid.UUID] = Field(min_length=1, max_length=5)
    notes: str | None = Field(default=None, max_length=1000)


class AcceptIn(BaseModel):
    eta_minutes: int = Field(ge=1, le=24 * 60)
    quoted_amount: Decimal = Field(gt=0, le=Decimal("5000000"))


class DeclineIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


class ProgressIn(BaseModel):
    status: Literal["EN_ROUTE", "ARRIVED", "IN_PROGRESS"]
    eta_minutes: int | None = Field(default=None, ge=1)


class PartIn(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_price: Decimal = Field(ge=0)


class CompleteIn(BaseModel):
    work_summary: str = Field(min_length=5, max_length=4000)
    parts: list[PartIn] = []
    labour_amount: Decimal = Field(ge=0)
    other_amount: Decimal = Field(default=Decimal("0"), ge=0)
    outcome: Literal["REPAIRED", "TOWED", "NOT_REPAIRABLE"]
    vehicle_operational: bool


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=1000)


class ResolveIn(BaseModel):
    resolution: Literal["REPAIRED_ON_SITE", "TOWED", "REPLACEMENT_VEHICLE", "SELF_RESOLVED", "OTHER"]
    note: str | None = Field(default=None, max_length=2000)


class EscalateIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ServiceIn(BaseModel):
    category: ServiceCategory
    callout_fee: Decimal = Field(ge=0)
    per_km_fee: Decimal = Field(default=Decimal("0"), ge=0)


class ProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=160)
    base_city: str = Field(min_length=2, max_length=80)
    base_location: LatLon
    coverage_radius_km: Decimal = Field(gt=0, le=500)
    phone: str = Field(min_length=7, max_length=32)
    operating_hours: str | None = None
    services: list[ServiceIn] = Field(min_length=1)


@router.post("/incidents", status_code=status.HTTP_201_CREATED,
             summary="Report an incident/breakdown (driver app or dispatcher). client_id makes offline retries safe.")
def report(req: IncidentIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    inc = service.report(db, p, category=req.category, description=req.description, vehicle_id=req.vehicle_id,
                         lat=req.location.lat if req.location else None, lon=req.location.lon if req.location else None,
                         injuries=req.injuries_reported, road_blocked=req.road_blocked, cargo_at_risk=req.cargo_at_risk,
                         client_id=req.client_id)
    commit(db)
    return service.incident_out(db, inc, "CARRIER", detail=True)


@router.get("/incidents")
def list_incidents(status_: list[str] | None = Query(default=None, alias="status"), open_only: bool = False,
                   p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    role = "PROVIDER" if p.org_type == "ROADSIDE_PROVIDER" else "CARRIER"
    return [service.incident_out(db, i, role) for i in service.list_incidents(db, p, status=status_, open_only=open_only)]


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    inc, role = service.get_incident(db, p, incident_id)
    return service.incident_out(db, inc, role, detail=True, viewer_org_id=p.org_id)


@router.post("/incidents/{incident_id}/acknowledge")
def acknowledge(incident_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    inc = service.acknowledge(db, p, incident_id)
    commit(db)
    return service.incident_out(db, inc, "CARRIER", detail=True)


@router.post("/incidents/{incident_id}/escalate")
def escalate(incident_id: uuid.UUID, req: EscalateIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    inc = service.escalate(db, p, incident_id, req.reason)
    commit(db)
    return service.incident_out(db, inc, "CARRIER", detail=True)


@router.get("/incidents/{incident_id}/providers", summary="Verified, available providers in range, nearest first")
def providers(incident_id: uuid.UUID, service_category: str | None = None, p: Principal = Depends(current_principal),
              db: Session = Depends(get_db)) -> list[dict]:
    return service.nearby_providers(db, p, incident_id, service_category)


@router.post("/incidents/{incident_id}/resolve")
def resolve(incident_id: uuid.UUID, req: ResolveIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    inc = service.resolve(db, p, incident_id, req.resolution, req.note)
    commit(db)
    return service.incident_out(db, inc, "CARRIER", detail=True)


@router.post("/incidents/{incident_id}/evidence", status_code=status.HTTP_201_CREATED)
def evidence(incident_id: uuid.UUID, kind: str = Form(...), assignment_id: uuid.UUID | None = Form(default=None),
             file: UploadFile = File(...), p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    ev = service.add_evidence(db, p, incident_id, kind, file, assignment_id)
    commit(db)
    return {"id": ev.id, "kind": ev.kind, "file_name": ev.file_name}


@router.post("/incidents/{incident_id}/roadside-requests", status_code=status.HTTP_201_CREATED,
             summary="Request assistance from 1-5 eligible providers (offers are sent; first to accept wins)")
def request_assistance(incident_id: uuid.UUID, req: AssistIn, p: Principal = Depends(current_principal),
                       db: Session = Depends(get_db)) -> dict:
    r = service.request_assistance(db, p, incident_id, req.service_category, req.provider_ids, req.notes)
    commit(db)
    return {"id": r.id, "status": r.status, "incident_id": r.incident_id, "approval_limit": r.approval_limit}


class AssistWithIncident(AssistIn):
    incident_id: uuid.UUID


@router.post("/roadside-requests", status_code=status.HTTP_201_CREATED)
def request_assistance_flat(req: AssistWithIncident, p: Principal = Depends(current_principal),
                            db: Session = Depends(get_db)) -> dict:
    return request_assistance(req.incident_id, req, p, db)


@router.post("/roadside-jobs/{assignment_id}/approval", summary="Carrier approves/rejects a quote above its limit")
def decide_quote(assignment_id: uuid.UUID, req: DecisionIn, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    a = service.decide_quote(db, p, assignment_id, req.approve, req.note)
    commit(db)
    return {"id": a.id, "status": a.status, "approved_amount": a.approved_amount}


@router.post("/repair-orders/{repair_order_id}/approval", summary="Carrier approves charges above the approved amount")
def decide_repair(repair_order_id: uuid.UUID, req: DecisionIn, p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)) -> dict:
    ro = service.decide_repair_charges(db, p, repair_order_id, req.approve, req.note)
    commit(db)
    return {"id": ro.id, "status": ro.status, "total_amount": ro.total_amount}


# ---------------------------------------------------------------------------------------- provider side
@router.get("/provider/jobs")
def provider_jobs(status_: list[str] | None = Query(default=None, alias="status"), p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)) -> list[dict]:
    return service.provider_jobs(db, p, status_)


def _job(db: Session, a: RoadsideAssignment) -> dict:
    req = db.get(RoadsideRequest, a.request_id)
    from roados.modules.roadside.models import Incident

    inc = db.get(Incident, req.incident_id)  # type: ignore[union-attr]
    return service.job_out(db, a, req, inc, provider_view=True)  # type: ignore[arg-type]


@router.post("/provider/jobs/{assignment_id}/accept")
def accept(assignment_id: uuid.UUID, req: AcceptIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    a = service.provider_accept(db, p, assignment_id, req.eta_minutes, req.quoted_amount)
    commit(db)
    return _job(db, a)


@router.post("/provider/jobs/{assignment_id}/decline")
def decline(assignment_id: uuid.UUID, req: DeclineIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    a = service.provider_decline(db, p, assignment_id, req.reason)
    commit(db)
    return _job(db, a)


@router.post("/provider/jobs/{assignment_id}/progress")
def progress(assignment_id: uuid.UUID, req: ProgressIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    a = service.provider_progress(db, p, assignment_id, req.status, req.eta_minutes)
    commit(db)
    return _job(db, a)


@router.post("/provider/jobs/{assignment_id}/complete")
def complete(assignment_id: uuid.UUID, req: CompleteIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    parts_amount = sum((pt.quantity * pt.unit_price for pt in req.parts), Decimal("0")).quantize(Decimal("0.01"))
    ro: RepairOrder = service.provider_complete(
        db, p, assignment_id, work_summary=req.work_summary, parts=[pt.model_dump(mode="json") for pt in req.parts],
        labour=req.labour_amount, parts_amount=parts_amount, other=req.other_amount, outcome=req.outcome,
        vehicle_operational=req.vehicle_operational)
    commit(db)
    return _job(db, db.get(RoadsideAssignment, ro.assignment_id))  # type: ignore[arg-type]


@router.get("/provider/profile")
def get_profile(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict | None:
    sp = service.provider_profile(db, p)
    return service.provider_out(db, sp) if sp else None


@router.put("/provider/profile")
def put_profile(req: ProfileIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    data = req.model_dump()
    sp = service.upsert_profile(db, p, data)
    commit(db)
    return service.provider_out(db, sp)


@router.post("/provider/availability")
def availability(available: bool, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    sp = service.set_availability(db, p, available)
    commit(db)
    return service.provider_out(db, sp)


@router.get("/admin/service-providers", tags=["platform-admin"])
def admin_providers(verified: bool | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [service.provider_out(db, sp) for sp in service.admin_list_providers(db, p, verified)]


@router.post("/admin/service-providers/{provider_id}/verify", tags=["platform-admin"])
def admin_verify(provider_id: uuid.UUID, verified: bool = True, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    sp = service.admin_verify(db, p, provider_id, verified)
    commit(db)
    return service.provider_out(db, sp)
