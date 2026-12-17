from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from roados.modules.dispatch import service
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.errors import PermissionDenied
from roados.platform.geo import LatLon
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1", tags=["dispatch"])


class AssignIn(BaseModel):
    shipment_id: uuid.UUID
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    trailer_id: uuid.UUID | None = None
    planned_start_at: datetime
    planned_pickup_at: datetime
    planned_delivery_at: datetime
    notes: str | None = Field(default=None, max_length=1000)
    explanation: dict | None = None


class ReassignIn(BaseModel):
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ProgressIn(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=1000)
    location: LatLon | None = None
    client_id: str | None = Field(default=None, max_length=64)


class InspectionIn(BaseModel):
    kind: Literal["PRE_TRIP", "POST_TRIP"] = "PRE_TRIP"
    checklist: dict[str, Literal["OK", "DEFECT", "NA"]]
    defects: str | None = None
    odometer_km: Decimal | None = Field(default=None, ge=0)
    client_id: str | None = Field(default=None, max_length=64)


class RerouteIn(BaseModel):
    from_location: LatLon | None = None


class ExceptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    trip_id: uuid.UUID
    shipment_id: uuid.UUID
    vehicle_id: uuid.UUID
    type: str
    severity: str
    status: str
    title: str
    details: dict | None
    opened_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolution_note: str | None


class ExceptionAction(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.get("/dispatch/shipments/{shipment_id}/matches",
            summary="Explainable truck matching: ranked eligible vehicles with reasons, plus ineligible ones and why")
def matches(shipment_id: uuid.UUID, start: datetime | None = None, end: datetime | None = None,
            p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return service.match_vehicles(db, p, shipment_id, start, end)


@router.post("/trips", status_code=status.HTTP_201_CREATED,
             summary="Assign a vehicle and driver to a booked shipment (assignment saga; double-booking safe)")
def create_trip(req: AssignIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    trip_id = service.assign(p, shipment_id=req.shipment_id, vehicle_id=req.vehicle_id, driver_id=req.driver_id,
                             planned_start_at=req.planned_start_at, planned_pickup_at=req.planned_pickup_at,
                             planned_delivery_at=req.planned_delivery_at, trailer_id=req.trailer_id, notes=req.notes,
                             explanation=req.explanation)
    return service.trip_out(db, service.get_trip(db, trip_id), detail=True)


@router.get("/trips")
def list_trips(status_: list[str] | None = Query(default=None, alias="status"), mine: bool = False,
               vehicle_id: uuid.UUID | None = None, limit: int = Query(default=100, ge=1, le=500),
               p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [service.trip_out(db, t) for t in service.list_trips(db, p, status=status_, driver_mine=mine,
                                                                 vehicle_id=vehicle_id, limit=limit)]


@router.get("/trips/{trip_id}")
def get_trip(trip_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    trip, _ = service.get_visible(db, p, trip_id)
    return service.trip_out(db, trip, detail=True)


def _act(db: Session, fn, *args) -> dict:  # type: ignore[no-untyped-def]
    trip = fn(db, *args)
    commit(db)
    return service.trip_out(db, service.get_trip(db, trip.id), detail=True)


@router.post("/trips/{trip_id}/accept", summary="Driver accepts the assignment")
def accept(trip_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _act(db, service.driver_accept, p, trip_id)


@router.post("/trips/{trip_id}/reject", summary="Driver rejects the assignment (load returns to the dispatch queue)")
def reject(trip_id: uuid.UUID, req: ReasonIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _act(db, service.driver_reject, p, trip_id, req.reason)


@router.post("/trips/{trip_id}/start")
def start(trip_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _act(db, service.start_trip, p, trip_id)


@router.post("/trips/{trip_id}/progress", summary="Driver milestone (arrived at pickup, loading, picked up, ...)")
def progress(trip_id: uuid.UUID, req: ProgressIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _act(db, service.driver_progress, p, trip_id, req.status, req.note,
                req.location.lat if req.location else None, req.location.lon if req.location else None)


@router.post("/trips/{trip_id}/complete")
def complete(trip_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _act(db, service.complete_trip, p, trip_id)


@router.post("/trips/{trip_id}/cancel")
def cancel(trip_id: uuid.UUID, req: ReasonIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _act(db, service.cancel_trip, p, trip_id, req.reason)


@router.get("/trips/{trip_id}/reassignment-options")
def reassignment_options(trip_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return service.reassignment_options(db, p, trip_id)


@router.post("/trips/{trip_id}/reassign", status_code=status.HTTP_201_CREATED,
             summary="Dispatcher-confirmed reassignment to another vehicle/driver (creates a new trip)")
def reassign(trip_id: uuid.UUID, req: ReassignIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    new_id = service.reassign(p, trip_id, req.vehicle_id, req.driver_id, req.reason)
    return service.trip_out(db, service.get_trip(db, new_id), detail=True)


@router.post("/trips/{trip_id}/reroute")
def reroute(trip_id: uuid.UUID, req: RerouteIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.tracking import service as tracking

    trip, _ = service.get_visible(db, p, trip_id)
    loc = req.from_location or (LatLon(**{k: tracking.latest_position(trip.vehicle_id)[k] for k in ("lat", "lon")})
                                if tracking.latest_position(trip.vehicle_id) else None)
    if loc is None:
        from roados.platform.errors import ValidationFailed

        raise ValidationFailed("No current position known; pass from_location")
    service.reroute(db, p, trip_id, loc.lat, loc.lon)
    commit(db)
    return service.trip_out(db, service.get_trip(db, trip_id), detail=True)


@router.post("/trips/{trip_id}/inspection", status_code=status.HTTP_201_CREATED, summary="Driver submits an inspection")
def driver_inspection(trip_id: uuid.UUID, req: InspectionIn, p: Principal = Depends(current_principal),
                      db: Session = Depends(get_db)) -> dict:
    from roados.modules.fleet import service as fleet

    trip, role = service.get_visible(db, p, trip_id)
    if role not in ("DRIVER", "DISPATCH"):
        raise PermissionDenied("Not allowed")
    i = fleet.record_inspection(db, p, trip.vehicle_id, kind=req.kind, checklist=req.checklist, defects=req.defects,
                                odometer_km=req.odometer_km, driver_id=trip.driver_id, trip_id=trip.id,
                                client_id=req.client_id) if role == "DISPATCH" else _driver_inspection(db, p, trip, req)
    commit(db)
    return {"id": i.id, "result": i.result, "defects": i.defects}


def _driver_inspection(db: Session, p: Principal, trip, req: InspectionIn):  # type: ignore[no-untyped-def]
    """Drivers do not hold fleet:manage; the trip relationship authorises the inspection for their own vehicle."""
    from roados.modules.fleet import service as fleet

    proxy = Principal(kind="USER", user_id=p.user_id, org_id=trip.org_id, org_type=p.org_type, permissions=p.permissions)
    return fleet.record_inspection(db, proxy, trip.vehicle_id, kind=req.kind, checklist=req.checklist,
                                   defects=req.defects, odometer_km=req.odometer_km, driver_id=trip.driver_id,
                                   trip_id=trip.id, client_id=req.client_id)


@router.post("/trips/{trip_id}/pod", status_code=status.HTTP_201_CREATED,
             summary="Driver uploads proof of delivery (photos/signature) -> POD_PENDING_REVIEW, trip completed")
def driver_pod(trip_id: uuid.UUID, received_by_name: str = Form(..., min_length=2, max_length=120),
               notes: str | None = Form(default=None), lat: float | None = Form(default=None),
               lon: float | None = Form(default=None), files: list[UploadFile] = File(default=[]),
               p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.shipments import service as shipments

    trip, role = service.get_visible(db, p, trip_id, lock=True)
    if role not in ("DRIVER", "DISPATCH"):
        raise PermissionDenied("Not allowed")
    s = shipments.get(db, trip.shipment_id, lock=True)
    if s.status == "POD_PENDING_REVIEW":
        return {"shipment_status": s.status, "trip_status": trip.status, "duplicate": True}
    docs = [shipments.upload_document_as_driver(db, p, s, "DELIVERY_PHOTO", f) for f in files[:5]]
    shipments.submit_pod(db, p, s, received_by=received_by_name, notes=notes, document_ids=[d.id for d in docs],
                         lat=lat, lon=lon)
    service.complete_trip(db, p, trip.id)
    commit(db)
    return {"shipment_status": s.status, "trip_status": trip.status, "documents": len(docs)}


@router.get("/trip-exceptions", response_model=list[ExceptionOut])
def exceptions(status_: str | None = Query(default=None, alias="status"), type_: str | None = Query(default=None, alias="type"),
               p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list:
    return service.list_exceptions(db, p, status_, type_)


@router.post("/trip-exceptions/{exc_id}/{action}", response_model=ExceptionOut)
def exception_action(exc_id: uuid.UUID, action: Literal["acknowledge", "resolve"], req: ExceptionAction | None = None,
                     p: Principal = Depends(current_principal), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    ex = service.act_on_exception(db, p, exc_id, action, req.note if req else None)
    commit(db)
    return ex
