from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.orm import Session

from roados.modules.drivers import service
from roados.modules.identity.schemas import _strong
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1/drivers", tags=["drivers"])


class DriverLogin(BaseModel):
    email: EmailStr
    password: str


class DriverIn(BaseModel):
    employee_code: str = Field(min_length=2, max_length=24)
    full_name: str = Field(min_length=2, max_length=160)
    phone: str = Field(min_length=7, max_length=32)
    national_id: str | None = Field(default=None, pattern=r"^\d{5}-\d{7}-\d$")
    licence_number: str = Field(min_length=4, max_length=32)
    licence_category: Literal["LTV", "HTV", "PSV"]
    licence_expiry: date
    home_city: str | None = None
    hired_on: date | None = None
    assigned_vehicle_id: uuid.UUID | None = None
    login: DriverLogin | None = None


class DriverUpdate(BaseModel):
    phone: str | None = None
    licence_category: Literal["LTV", "HTV", "PSV"] | None = None
    licence_expiry: date | None = None
    employment_status: Literal["ACTIVE", "ON_LEAVE", "SUSPENDED", "TERMINATED"] | None = None
    availability: Literal["AVAILABLE", "OFF_DUTY"] | None = None
    assigned_vehicle_id: uuid.UUID | None = None
    home_city: str | None = None
    notes: str | None = None


class UnavailabilityIn(BaseModel):
    kind: Literal["LEAVE", "OFF_DUTY", "TRAINING"]
    start: datetime
    end: datetime
    note: str | None = None


class DriverDocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    doc_type: str
    number: str | None
    expires_at: date | None
    file_name: str | None
    created_at: datetime


@router.get("")
def list_drivers(availability: str | None = None, q: str | None = None, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> list[dict]:
    return [service.driver_out(d) for d in service.list_drivers(db, p, availability=availability, q=q)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_driver(req: DriverIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    login = None
    if req.login:
        _strong(req.login.password)
        login = {"email": str(req.login.email), "password": req.login.password}
    d = service.create_driver(db, p, req.model_dump(exclude={"login"}), login)
    commit(db)
    return service.driver_out(d)


@router.get("/me", summary="Driver app: the signed-in driver's profile")
def me(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    d = service.for_user(db, p)
    return {**service.driver_out(d), "performance": service.performance(db, d.id)}


@router.get("/{driver_id}")
def get_driver(driver_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require("drivers:read")
    d = service.get_owned(db, p, driver_id)
    return {**service.driver_out(d), "performance": service.performance(db, d.id)}


@router.patch("/{driver_id}")
def update_driver(driver_id: uuid.UUID, req: DriverUpdate, p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)) -> dict:
    d = service.update_driver(db, p, driver_id, req.model_dump(exclude_unset=True))
    commit(db)
    return service.driver_out(d)


@router.post("/{driver_id}/unavailability", status_code=status.HTTP_201_CREATED)
def unavailability(driver_id: uuid.UUID, req: UnavailabilityIn, p: Principal = Depends(current_principal),
                   db: Session = Depends(get_db)) -> dict:
    a = service.add_unavailability(db, p, driver_id, req.kind, req.start, req.end, req.note)
    commit(db)
    return {"id": a.id}


@router.get("/{driver_id}/documents", response_model=list[DriverDocOut])
def documents(driver_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list:
    p.require("drivers:read")
    return service.documents(db, p, driver_id)


@router.post("/{driver_id}/documents", response_model=DriverDocOut, status_code=status.HTTP_201_CREATED)
def add_document(driver_id: uuid.UUID, doc_type: Literal["LICENCE", "NATIONAL_ID", "MEDICAL", "TRAINING", "OTHER"] = Form(...),
                 number: str | None = Form(default=None), expires_at: date | None = Form(default=None),
                 file: UploadFile | None = File(default=None), p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    d = service.add_document(db, p, driver_id, doc_type=doc_type, number=number, expires_at=expires_at, file=file)
    commit(db)
    return d

