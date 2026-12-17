from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from roados.modules.maintenance import service
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1/maintenance", tags=["maintenance"])


class ScheduleIn(BaseModel):
    service_type: Literal["OIL_CHANGE", "GENERAL_SERVICE", "BRAKES", "TYRES", "TRANSMISSION", "COOLING_SYSTEM",
                          "REEFER_UNIT", "INSPECTION"]
    interval_km: int | None = Field(default=None, gt=0)
    interval_days: int | None = Field(default=None, gt=0)
    last_service_km: Decimal | None = Field(default=None, ge=0)
    last_service_date: date | None = None


class OrderIn(BaseModel):
    vehicle_id: uuid.UUID
    kind: Literal["PREVENTIVE", "CORRECTIVE"]
    description: str = Field(min_length=3, max_length=2000)
    workshop_name: str | None = None
    schedule_id: uuid.UUID | None = None
    alert_id: uuid.UUID | None = None
    takes_vehicle_offline: bool = True


class ItemIn(BaseModel):
    kind: Literal["PART", "LABOUR", "OTHER"]
    description: str = Field(min_length=2, max_length=255)
    part_number: str | None = None
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_cost: Decimal = Field(ge=0)


class CompleteIn(BaseModel):
    odometer_km: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3)


class FuelIn(BaseModel):
    vehicle_id: uuid.UUID
    filled_at: datetime
    litres: Decimal = Field(gt=0, le=Decimal("2000"))
    price_per_litre: Decimal = Field(gt=0, le=Decimal("2000"))
    odometer_km: Decimal = Field(ge=0)
    full_tank: bool = True
    station: str | None = None
    city: str | None = None
    trip_id: uuid.UUID | None = None
    client_id: str | None = Field(default=None, max_length=64)


class AlertUpdate(BaseModel):
    status: Literal["ACKNOWLEDGED", "RESOLVED"]


@router.post("/orders", status_code=status.HTTP_201_CREATED, summary="Open a work order (vehicle goes offline if needed)")
def open_order(req: OrderIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    o = service.open_order(db, p, vehicle_id=req.vehicle_id, kind=req.kind, description=req.description,
                           workshop_name=req.workshop_name, schedule_id=req.schedule_id,
                           takes_vehicle_offline=req.takes_vehicle_offline, alert_id=req.alert_id)
    commit(db)
    return service.order_out(db, o)


@router.get("/orders")
def orders(vehicle_id: uuid.UUID | None = None, status_: str | None = Query(default=None, alias="status"),
           p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [service.order_out(db, o) for o in service.list_orders(db, p, vehicle_id, status_)]


@router.post("/orders/{order_id}/items", status_code=status.HTTP_201_CREATED)
def add_item(order_id: uuid.UUID, req: ItemIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    service.add_item(db, p, order_id, req.kind, req.description, req.part_number, req.quantity, req.unit_cost)
    commit(db)
    return service.order_out(db, service._get_order(db, p, order_id))


@router.post("/orders/{order_id}/start")
def start(order_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    o = service.start_order(db, p, order_id)
    commit(db)
    return service.order_out(db, o)


@router.post("/orders/{order_id}/complete")
def complete(order_id: uuid.UUID, req: CompleteIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    o = service.complete_order(db, p, order_id, req.odometer_km, req.notes)
    commit(db)
    return service.order_out(db, o)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: uuid.UUID, req: ReasonIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    o = service.cancel_order(db, p, order_id, req.reason)
    commit(db)
    return service.order_out(db, o)


@router.get("/vehicles/{vehicle_id}", summary="Schedules, work orders, fuel and odometer history for a vehicle")
def vehicle(vehicle_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require("maintenance:read")
    return service.vehicle_maintenance(db, p, vehicle_id)


@router.post("/vehicles/{vehicle_id}/schedules", status_code=status.HTTP_201_CREATED)
def add_schedule(vehicle_id: uuid.UUID, req: ScheduleIn, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    s = service.add_schedule(db, p, vehicle_id, req.model_dump())
    commit(db)
    return {"id": s.id}


@router.get("/schedules")
def schedules(vehicle_id: uuid.UUID | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return service.schedules(db, p, vehicle_id)


@router.post("/fuel", status_code=status.HTTP_201_CREATED)
def fuel(req: FuelIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    f = service.record_fuel(db, p, **req.model_dump())
    commit(db)
    return service.fuel_out(f)


@router.get("/fuel")
def fuel_list(vehicle_id: uuid.UUID | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [service.fuel_out(f) for f in service.list_fuel(db, p, vehicle_id)]


@router.get("/fuel/report")
def fuel_report(days: int = Query(default=30, ge=1, le=365), p: Principal = Depends(current_principal),
                db: Session = Depends(get_db)) -> list[dict]:
    return service.fuel_report(db, p, days)


@router.get("/alerts")
def alerts(status_: str | None = Query(default=None, alias="status"), p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> list[dict]:
    return [{c: getattr(a, c) for c in ("id", "vehicle_id", "driver_id", "kind", "severity", "message", "status", "data",
                                        "created_at", "resolved_at")} for a in service.list_alerts(db, p, status_)]


@router.post("/alerts/evaluate", summary="Run the alert rules now (also runs on a schedule in the worker)")
def evaluate(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require("maintenance:manage")
    n = service.evaluate_alerts(p.require_org())
    from roados.platform.tx import commit as _commit

    db.info["has_events"] = n > 0
    _commit(db)
    return {"alerts_raised": n}


@router.patch("/alerts/{alert_id}")
def update_alert(alert_id: uuid.UUID, req: AlertUpdate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    a = service.update_alert(db, p, alert_id, req.status)
    commit(db)
    return {"id": a.id, "status": a.status}
