from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from roados.modules.fleet import service
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.geo import LatLon
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1", tags=["fleet"])

Category = Literal["PICKUP", "SMALL_TRUCK", "MEDIUM_TRUCK", "HEAVY_TRUCK", "FLATBED", "CONTAINER_CARRIER",
                   "REFRIGERATED", "TANKER", "SPECIALIZED"]


class VehicleIn(BaseModel):
    fleet_code: str = Field(min_length=2, max_length=24, pattern=r"^[A-Za-z0-9-]+$")
    registration_number: str = Field(min_length=3, max_length=24)
    vin: str | None = Field(default=None, max_length=32)
    make: str = Field(min_length=2, max_length=60)
    model: str = Field(min_length=1, max_length=60)
    year: int | None = Field(default=None, ge=1970, le=2100)
    category: Category
    capacity_kg: Decimal = Field(gt=0, le=Decimal("80000"))
    capacity_m3: Decimal | None = Field(default=None, gt=0)
    length_m: Decimal | None = None
    width_m: Decimal | None = None
    height_m: Decimal | None = None
    axle_count: int | None = Field(default=None, ge=2, le=12)
    fuel_type: Literal["DIESEL", "PETROL", "CNG", "ELECTRIC"] = "DIESEL"
    tank_capacity_l: Decimal | None = None
    ownership: Literal["OWNED", "LEASED", "OWNER_OPERATOR"] = "OWNED"
    home_city: str | None = None
    home_location: LatLon | None = None
    odometer_km: Decimal = Field(default=Decimal("0"), ge=0)
    insurance_policy_number: str | None = None
    insurance_expiry: date | None = None
    registration_expiry: date | None = None
    fitness_expiry: date | None = None
    route_permit_expiry: date | None = None
    restrictions: list[str] = []
    notes: str | None = None


class VehicleUpdate(BaseModel):
    make: str | None = None
    model: str | None = None
    capacity_kg: Decimal | None = Field(default=None, gt=0)
    capacity_m3: Decimal | None = None
    odometer_km: Decimal | None = Field(default=None, ge=0)
    home_city: str | None = None
    restrictions: list[str] | None = None
    notes: str | None = None
    insurance_expiry: date | None = None
    registration_expiry: date | None = None
    fitness_expiry: date | None = None
    route_permit_expiry: date | None = None


class StatusIn(BaseModel):
    status: Literal["AVAILABLE", "MAINTENANCE", "OUT_OF_SERVICE"]
    reason: str = Field(min_length=3, max_length=255)


class InspectionIn(BaseModel):
    kind: Literal["PRE_TRIP", "POST_TRIP", "PERIODIC"] = "PRE_TRIP"
    checklist: dict[str, Literal["OK", "DEFECT", "NA"]]
    defects: str | None = None
    odometer_km: Decimal | None = Field(default=None, ge=0)
    trip_id: uuid.UUID | None = None
    client_id: str | None = Field(default=None, max_length=64)


class InspectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID | None
    trip_id: uuid.UUID | None
    kind: str
    checklist: dict[str, Any]
    defects: str | None
    odometer_km: Decimal | None
    result: str
    inspected_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    doc_type: str
    number: str | None
    issued_at: date | None
    expires_at: date | None
    file_name: str | None
    created_at: datetime


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    from_status: str | None
    to_status: str
    reason: str | None
    related_type: str | None
    related_id: str | None
    created_at: datetime


class TrailerIn(BaseModel):
    code: str = Field(min_length=2, max_length=24)
    registration_number: str = Field(min_length=3, max_length=24)
    trailer_type: Literal["FLATBED", "BOX", "REEFER", "TANKER", "LOWBED", "CONTAINER_CHASSIS"]
    capacity_kg: Decimal = Field(gt=0)
    attached_vehicle_id: uuid.UUID | None = None
    registration_expiry: date | None = None


class TrailerOut(TrailerIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: str


@router.get("/vehicles")
def list_vehicles(status_: str | None = Query(default=None, alias="status"), category: str | None = None,
                  q: str | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [service.vehicle_out(db, v) for v in service.list_vehicles(db, p, status=status_, category=category, q=q)]


@router.post("/vehicles", status_code=status.HTTP_201_CREATED)
def create_vehicle(req: VehicleIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    data = req.model_dump()
    data["home_location"] = req.home_location.model_dump() if req.home_location else None
    v = service.create_vehicle(db, p, data)
    commit(db)
    return service.vehicle_out(db, v)


@router.get("/vehicles/utilisation")
def utilisation(days: int = Query(default=30, ge=1, le=365), p: Principal = Depends(current_principal),
                db: Session = Depends(get_db)) -> list[dict]:
    p.require("fleet:read")
    return service.utilisation(db, p.require_org(), days)


@router.get("/vehicles/{vehicle_id}")
def get_vehicle(vehicle_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require("fleet:read")
    return service.vehicle_out(db, service.get_owned(db, p, vehicle_id))


@router.patch("/vehicles/{vehicle_id}")
def update_vehicle(vehicle_id: uuid.UUID, req: VehicleUpdate, p: Principal = Depends(current_principal),
                   db: Session = Depends(get_db)) -> dict:
    v = service.update_vehicle(db, p, vehicle_id, req.model_dump(exclude_unset=True))
    commit(db)
    return service.vehicle_out(db, v)


@router.post("/vehicles/{vehicle_id}/status")
def set_status(vehicle_id: uuid.UUID, req: StatusIn, p: Principal = Depends(current_principal),
               db: Session = Depends(get_db)) -> dict:
    v = service.change_status_manual(db, p, vehicle_id, req.status, req.reason)
    commit(db)
    return service.vehicle_out(db, v)


@router.get("/vehicles/{vehicle_id}/status-history", response_model=list[HistoryOut])
def history(vehicle_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list:
    p.require("fleet:read")
    return service.status_history(db, p, vehicle_id)


@router.get("/vehicles/{vehicle_id}/documents", response_model=list[DocumentOut])
def documents(vehicle_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list:
    p.require("fleet:read")
    return service.documents(db, p, vehicle_id)


@router.post("/vehicles/{vehicle_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def add_document(vehicle_id: uuid.UUID, doc_type: Literal["REGISTRATION", "INSURANCE", "FITNESS", "ROUTE_PERMIT", "TAX", "OTHER"] = Form(...),
                 number: str | None = Form(default=None), issued_at: date | None = Form(default=None),
                 expires_at: date | None = Form(default=None), file: UploadFile | None = File(default=None),
                 p: Principal = Depends(current_principal), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    d = service.add_document(db, p, vehicle_id, doc_type=doc_type, number=number, issued_at=issued_at,
                             expires_at=expires_at, file=file)
    commit(db)
    return d


@router.get("/vehicles/{vehicle_id}/inspections", response_model=list[InspectionOut])
def inspections(vehicle_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list:
    p.require("fleet:read")
    return service.inspections(db, p, vehicle_id)


@router.post("/vehicles/{vehicle_id}/inspections", response_model=InspectionOut, status_code=status.HTTP_201_CREATED)
def inspect(vehicle_id: uuid.UUID, req: InspectionIn, p: Principal = Depends(current_principal),
            db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    p.require("fleet:manage")
    i = service.record_inspection(db, p, vehicle_id, kind=req.kind, checklist=req.checklist, defects=req.defects,
                                  odometer_km=req.odometer_km, driver_id=None, trip_id=req.trip_id, client_id=req.client_id)
    commit(db)
    return i


@router.get("/trailers", response_model=list[TrailerOut])
def trailers(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list:
    return service.list_trailers(db, p)


@router.post("/trailers", response_model=TrailerOut, status_code=status.HTTP_201_CREATED)
def create_trailer(req: TrailerIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    t = service.create_trailer(db, p, req.model_dump())
    commit(db)
    return t


@router.get("/reference/vehicle-categories")
def categories() -> list[dict]:
    return [{"code": c, "compatible_with": sorted(service.compatible_categories(c)),
             "licence_required": sorted(service.REQUIRED_LICENCE[c])} for c in service.CATEGORIES]
