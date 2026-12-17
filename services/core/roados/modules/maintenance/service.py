"""Maintenance & fuel: preventive schedules, work orders (parts/labour), odometer, fuel efficiency, and rules-based
fleet alerts (service due/overdue, expiring documents and licences, abnormal fuel consumption, repeated breakdowns).
These are threshold rules, not AI predictions."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from roados.db import next_reference, session_scope
from roados.modules.fleet import service as fleet
from roados.modules.fleet.models import Vehicle
from roados.modules.maintenance.models import (
    FleetAlert,
    FuelRecord,
    MaintenanceOrder,
    MaintenanceOrderItem,
    MaintenanceSchedule,
    OdometerReading,
)
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, InvalidTransition, NotFound, ValidationFailed
from roados.platform.events import emit
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit


def _now() -> datetime:
    return datetime.now(UTC)


def record_odometer(db: Session, v: Vehicle, km: Decimal, source: str, user_id: uuid.UUID | None) -> None:
    db.add(OdometerReading(org_id=v.org_id, vehicle_id=v.id, reading_km=km, source=source, recorded_by=user_id))


# ------------------------------------------------------------------------------------------- schedules
def add_schedule(db: Session, p: Principal, vehicle_id: uuid.UUID, data: dict[str, Any]) -> MaintenanceSchedule:
    p.require(P.MAINTENANCE_MANAGE)
    v = fleet.get_owned(db, p, vehicle_id)
    if not data.get("interval_km") and not data.get("interval_days"):
        raise ValidationFailed("Provide interval_km and/or interval_days")
    sch = MaintenanceSchedule(org_id=v.org_id, vehicle_id=v.id, **data)
    sch.last_service_km = sch.last_service_km if sch.last_service_km is not None else v.odometer_km
    sch.last_service_date = sch.last_service_date or date.today()
    db.add(sch)
    db.flush()
    audit(db, p, "maintenance.schedule_added", "maintenance_schedule", sch.id, data)
    return sch


def schedule_status(v: Vehicle, s: MaintenanceSchedule, cfg: dict) -> dict:
    km_left = days_left = None
    if s.interval_km:
        km_left = float((s.last_service_km or 0) + s.interval_km - v.odometer_km)
    if s.interval_days and s.last_service_date:
        days_left = (s.last_service_date + timedelta(days=s.interval_days) - date.today()).days
    overdue = (km_left is not None and km_left < 0) or (days_left is not None and days_left < 0)
    due = not overdue and ((km_left is not None and km_left <= cfg["service_due_km_threshold"])
                           or (days_left is not None and days_left <= cfg["service_due_days_threshold"]))
    return {"id": s.id, "vehicle_id": s.vehicle_id, "service_type": s.service_type, "interval_km": s.interval_km,
            "interval_days": s.interval_days, "last_service_km": s.last_service_km, "last_service_date": s.last_service_date,
            "km_remaining": round(km_left) if km_left is not None else None, "days_remaining": days_left,
            "state": "OVERDUE" if overdue else "DUE_SOON" if due else "OK", "active": s.active}


def schedules(db: Session, p: Principal, vehicle_id: uuid.UUID | None) -> list[dict]:
    from roados.modules.organizations.service import get_settings_for

    p.require(P.MAINTENANCE_READ)
    org_id = p.require_org(OrgType.CARRIER)
    cfg = get_settings_for(db, org_id)
    q = select(MaintenanceSchedule, Vehicle).join(Vehicle, Vehicle.id == MaintenanceSchedule.vehicle_id).where(
        MaintenanceSchedule.org_id == org_id, MaintenanceSchedule.active.is_(True))
    if vehicle_id:
        q = q.where(MaintenanceSchedule.vehicle_id == vehicle_id)
    return [{**schedule_status(v, s, cfg), "fleet_code": v.fleet_code} for s, v in db.execute(q).all()]


# ------------------------------------------------------------------------------------------ work orders
def open_order(db: Session, p: Principal, *, vehicle_id: uuid.UUID, kind: str, description: str,
               workshop_name: str | None, schedule_id: uuid.UUID | None, takes_vehicle_offline: bool,
               incident_id: uuid.UUID | None = None, alert_id: uuid.UUID | None = None) -> MaintenanceOrder:
    p.require(P.MAINTENANCE_MANAGE)
    v = fleet.get_owned(db, p, vehicle_id, lock=True)
    if kind not in ("PREVENTIVE", "CORRECTIVE"):
        raise ValidationFailed("kind must be PREVENTIVE or CORRECTIVE")
    if takes_vehicle_offline and v.status in ("IN_TRANSIT", "LOADING", "UNLOADING"):
        raise Conflict("Vehicle is on a trip; schedule the work order for after the trip", code="VEHICLE_ON_TRIP")
    year = _now().year
    o = MaintenanceOrder(org_id=v.org_id, vehicle_id=v.id, reference=f"WO-{year}-{next_reference(db, f'wo:{year}'):06d}",
                         kind=kind, schedule_id=schedule_id, incident_id=incident_id, alert_id=alert_id,
                         workshop_name=workshop_name, description=description, odometer_km=v.odometer_km,
                         takes_vehicle_offline=takes_vehicle_offline, previous_vehicle_status=v.status,
                         opened_by=p.user_id)
    db.add(o)
    db.flush()
    if takes_vehicle_offline and v.status != "MAINTENANCE":
        fleet.set_status(db, v, "MAINTENANCE", reason=f"{o.reference}: {description[:80]}", user_id=p.user_id,
                         related_type="maintenance_order", related_id=o.id)
    if alert_id:
        a = db.get(FleetAlert, alert_id)
        if a and a.org_id == v.org_id:
            a.status = "ACKNOWLEDGED"
    audit(db, p, "maintenance.order_opened", "maintenance_order", o.id, {"vehicle": v.fleet_code, "kind": kind})
    return o


def open_corrective_from_incident(db: Session, p: Principal, inc: Any) -> MaintenanceOrder:
    existing = db.execute(select(MaintenanceOrder).where(MaintenanceOrder.incident_id == inc.id)).scalar_one_or_none()
    if existing:
        return existing
    proxy = Principal(kind="USER", user_id=p.user_id, org_id=inc.org_id, org_type=OrgType.CARRIER,
                      permissions=p.permissions | {P.MAINTENANCE_MANAGE.value})
    v = fleet.get(db, inc.vehicle_id)
    if v.status in ("IN_TRANSIT", "LOADING", "UNLOADING"):
        fleet.set_status(db, v, "BREAKDOWN", reason=f"{inc.reference}: towed", user_id=p.user_id)
    return open_order(db, proxy, vehicle_id=inc.vehicle_id, kind="CORRECTIVE",
                      description=f"Repair after {inc.reference} ({inc.category.replace('_', ' ').lower()})",
                      workshop_name=None, schedule_id=None, takes_vehicle_offline=True, incident_id=inc.id)


def _get_order(db: Session, p: Principal, order_id: uuid.UUID) -> MaintenanceOrder:
    o = db.execute(select(MaintenanceOrder).where(MaintenanceOrder.id == order_id).with_for_update()).scalar_one_or_none()
    if o is None or o.org_id != p.org_id:
        raise NotFound("Work order not found")
    return o


def add_item(db: Session, p: Principal, order_id: uuid.UUID, kind: str, description: str, part_number: str | None,
             quantity: Decimal, unit_cost: Decimal) -> MaintenanceOrderItem:
    p.require(P.MAINTENANCE_MANAGE)
    o = _get_order(db, p, order_id)
    if o.status in ("COMPLETED", "CANCELLED"):
        raise InvalidTransition("Work order is closed")
    item = MaintenanceOrderItem(order_id=o.id, kind=kind, description=description, part_number=part_number,
                                quantity=quantity, unit_cost=unit_cost,
                                amount=(quantity * unit_cost).quantize(Decimal("0.01"), ROUND_HALF_UP))
    db.add(item)
    db.flush()
    _recalc(db, o)
    return item


def _recalc(db: Session, o: MaintenanceOrder) -> None:
    rows = db.execute(select(MaintenanceOrderItem.kind, func.coalesce(func.sum(MaintenanceOrderItem.amount), 0))
                      .where(MaintenanceOrderItem.order_id == o.id).group_by(MaintenanceOrderItem.kind)).all()
    by = {k: Decimal(v) for k, v in rows}
    o.labour_amount = by.get("LABOUR", Decimal("0"))
    o.parts_amount = by.get("PART", Decimal("0"))
    o.total_amount = sum(by.values(), Decimal("0"))


def start_order(db: Session, p: Principal, order_id: uuid.UUID) -> MaintenanceOrder:
    p.require(P.MAINTENANCE_MANAGE)
    o = _get_order(db, p, order_id)
    if o.status != "OPEN":
        raise InvalidTransition(f"Work order is {o.status}")
    o.status, o.started_at = "IN_PROGRESS", _now()
    return o


def complete_order(db: Session, p: Principal, order_id: uuid.UUID, odometer_km: Decimal | None, notes: str | None) -> MaintenanceOrder:
    p.require(P.MAINTENANCE_MANAGE)
    o = _get_order(db, p, order_id)
    if o.status not in ("OPEN", "IN_PROGRESS"):
        raise InvalidTransition(f"Work order is {o.status}")
    v = fleet.get(db, o.vehicle_id, lock=True)
    if odometer_km is not None:
        if odometer_km < v.odometer_km:
            raise ValidationFailed("Odometer cannot go backwards", code="ODOMETER_DECREASE")
        v.odometer_km = odometer_km
        record_odometer(db, v, odometer_km, "MAINTENANCE", p.user_id)
    _recalc(db, o)
    o.status, o.completed_at, o.completion_notes = "COMPLETED", _now(), notes
    o.downtime_minutes = int((o.completed_at - o.created_at).total_seconds() // 60)
    if o.schedule_id:
        sch = db.get(MaintenanceSchedule, o.schedule_id)
        if sch:
            sch.last_service_km, sch.last_service_date = v.odometer_km, date.today()
    db.execute(text("UPDATE fleet_alerts SET status='RESOLVED', resolved_at=now() WHERE vehicle_id=:v "
                    "AND kind IN ('SERVICE_DUE','SERVICE_OVERDUE','REPEATED_BREAKDOWNS') AND status <> 'RESOLVED'"),
               {"v": v.id})
    if o.takes_vehicle_offline and v.status in ("MAINTENANCE", "BREAKDOWN"):
        other_open = db.execute(select(MaintenanceOrder.id).where(
            MaintenanceOrder.vehicle_id == v.id, MaintenanceOrder.id != o.id,
            MaintenanceOrder.status.in_(("OPEN", "IN_PROGRESS")), MaintenanceOrder.takes_vehicle_offline.is_(True))).first()
        if not other_open:
            reserved = db.execute(text("SELECT 1 FROM vehicle_reservations WHERE vehicle_id=:v AND active LIMIT 1"),
                                  {"v": v.id}).first()
            fleet.set_status(db, v, "ASSIGNED" if reserved else "AVAILABLE", reason=f"{o.reference} completed",
                             user_id=p.user_id, related_type="maintenance_order", related_id=o.id)
    emit(db, "MaintenanceCompleted", {"order_id": o.id, "vehicle_id": v.id, "org_id": o.org_id,
                                      "total_amount": o.total_amount, "currency": o.currency},
         aggregate_type="vehicle", aggregate_id=v.id, tenant_id=o.org_id)
    from roados.modules.billing import service as billing

    billing.post_expense(db, o.org_id, "MAINTENANCE_EXPENSE", o.total_amount, "maintenance_order", o.id,
                         f"{o.reference} maintenance")
    audit(db, p, "maintenance.order_completed", "maintenance_order", o.id, {"total": o.total_amount})
    return o


def cancel_order(db: Session, p: Principal, order_id: uuid.UUID, reason: str) -> MaintenanceOrder:
    p.require(P.MAINTENANCE_MANAGE)
    o = _get_order(db, p, order_id)
    if o.status not in ("OPEN", "IN_PROGRESS"):
        raise InvalidTransition(f"Work order is {o.status}")
    o.status, o.completion_notes = "CANCELLED", reason
    v = fleet.get(db, o.vehicle_id, lock=True)
    if o.takes_vehicle_offline and v.status == "MAINTENANCE":
        fleet.set_status(db, v, "AVAILABLE", reason=f"{o.reference} cancelled", user_id=p.user_id)
    return o


def list_orders(db: Session, p: Principal, vehicle_id: uuid.UUID | None, status: str | None) -> list[MaintenanceOrder]:
    p.require(P.MAINTENANCE_READ)
    q = select(MaintenanceOrder).where(MaintenanceOrder.org_id == p.require_org(OrgType.CARRIER))
    if vehicle_id:
        q = q.where(MaintenanceOrder.vehicle_id == vehicle_id)
    if status:
        q = q.where(MaintenanceOrder.status == status)
    return list(db.execute(q.order_by(MaintenanceOrder.created_at.desc()).limit(300)).scalars())


def order_items(db: Session, order_id: uuid.UUID) -> list[MaintenanceOrderItem]:
    return list(db.execute(select(MaintenanceOrderItem).where(MaintenanceOrderItem.order_id == order_id)
                           .order_by(MaintenanceOrderItem.created_at)).scalars())


# ------------------------------------------------------------------------------------------------- fuel
def record_fuel(db: Session, p: Principal, *, vehicle_id: uuid.UUID, filled_at: datetime, litres: Decimal,
                price_per_litre: Decimal, odometer_km: Decimal, full_tank: bool, station: str | None, city: str | None,
                trip_id: uuid.UUID | None, client_id: str | None) -> FuelRecord:
    from roados.modules.drivers.models import Driver
    from roados.modules.organizations.service import get_settings_for

    p.require(P.FUEL_RECORD)
    if client_id:
        dup = db.execute(select(FuelRecord).where(FuelRecord.client_id == client_id)).scalar_one_or_none()
        if dup:
            return dup
    v = fleet.get_owned(db, p, vehicle_id, lock=True)
    if v.tank_capacity_l and litres > v.tank_capacity_l * Decimal("1.05"):
        raise ValidationFailed(f"{litres} L exceeds the tank capacity ({v.tank_capacity_l} L)", code="FUEL_EXCEEDS_TANK")
    driver = db.execute(select(Driver).where(Driver.user_id == p.user_id, Driver.org_id == v.org_id)).scalar_one_or_none()
    prev = db.execute(select(FuelRecord).where(FuelRecord.vehicle_id == v.id, FuelRecord.full_tank.is_(True))
                      .order_by(FuelRecord.odometer_km.desc()).limit(1)).scalar_one_or_none()
    if prev and odometer_km <= prev.odometer_km:
        raise ValidationFailed("Odometer must be greater than at the previous fill-up", code="ODOMETER_DECREASE")
    rec = FuelRecord(org_id=v.org_id, vehicle_id=v.id, driver_id=driver.id if driver else None, trip_id=trip_id,
                     filled_at=filled_at, litres=litres, price_per_litre=price_per_litre,
                     total_amount=(litres * price_per_litre).quantize(Decimal("0.01"), ROUND_HALF_UP),
                     odometer_km=odometer_km, full_tank=full_tank, station=station, city=city, recorded_by=p.user_id,
                     client_id=client_id)
    cfg = get_settings_for(db, v.org_id)
    if full_tank and prev:
        # full-to-full method: litres added now cover the distance since the previous full tank
        partials = db.execute(select(func.coalesce(func.sum(FuelRecord.litres), 0)).where(
            FuelRecord.vehicle_id == v.id, FuelRecord.full_tank.is_(False), FuelRecord.odometer_km > prev.odometer_km)).scalar_one()
        used = litres + Decimal(partials)
        rec.km_per_litre = ((odometer_km - prev.odometer_km) / used).quantize(Decimal("0.01"))
        avg = db.execute(select(func.avg(FuelRecord.km_per_litre)).where(
            FuelRecord.vehicle_id == v.id, FuelRecord.km_per_litre.isnot(None), FuelRecord.is_anomaly.is_(False))).scalar()
        if avg and rec.km_per_litre < Decimal(avg) * (1 - Decimal(cfg["fuel_anomaly_pct"]) / 100):
            rec.is_anomaly = True
    db.add(rec)
    db.flush()
    if odometer_km > v.odometer_km:
        v.odometer_km = odometer_km
        record_odometer(db, v, odometer_km, "FUEL", p.user_id)
    if rec.is_anomaly:
        _raise_alert(db, v.org_id, kind="FUEL_ANOMALY", severity="WARNING", vehicle_id=v.id,
                     message=f"{v.fleet_code}: {rec.km_per_litre} km/L is more than {cfg['fuel_anomaly_pct']}% below "
                             f"the vehicle's average", dedupe=f"fuel:{rec.id}", data={"fuel_record_id": str(rec.id)})
    emit(db, "FuelRecorded", {"fuel_record_id": rec.id, "vehicle_id": v.id, "org_id": v.org_id,
                              "total_amount": rec.total_amount, "currency": rec.currency, "is_anomaly": rec.is_anomaly},
         aggregate_type="vehicle", aggregate_id=v.id, tenant_id=v.org_id)
    from roados.modules.billing import service as billing

    billing.post_expense(db, v.org_id, "FUEL_EXPENSE", rec.total_amount, "fuel_record", rec.id, f"Fuel {v.fleet_code}")
    audit(db, p, "fuel.recorded", "fuel_record", rec.id, {"litres": litres, "km_per_litre": rec.km_per_litre})
    return rec


def list_fuel(db: Session, p: Principal, vehicle_id: uuid.UUID | None) -> list[FuelRecord]:
    p.require(P.MAINTENANCE_READ)
    q = select(FuelRecord).where(FuelRecord.org_id == p.require_org(OrgType.CARRIER))
    if vehicle_id:
        q = q.where(FuelRecord.vehicle_id == vehicle_id)
    return list(db.execute(q.order_by(FuelRecord.filled_at.desc()).limit(500)).scalars())


def fuel_report(db: Session, p: Principal, days: int) -> list[dict]:
    p.require(P.MAINTENANCE_READ)
    rows = db.execute(text("""
        SELECT v.id, v.fleet_code, count(f.id) fills, COALESCE(sum(f.litres),0) litres,
               COALESCE(sum(f.total_amount),0) cost, avg(f.km_per_litre) kmpl, count(*) FILTER (WHERE f.is_anomaly) anomalies
        FROM vehicles v LEFT JOIN fuel_records f ON f.vehicle_id = v.id AND f.filled_at > now() - make_interval(days => :d)
        WHERE v.org_id = :o GROUP BY v.id, v.fleet_code ORDER BY cost DESC"""), {"o": p.require_org(), "d": days}).all()
    return [{"vehicle_id": r.id, "fleet_code": r.fleet_code, "fills": r.fills, "litres": r.litres, "cost": r.cost,
             "avg_km_per_litre": round(float(r.kmpl), 2) if r.kmpl else None, "anomalies": r.anomalies} for r in rows]


# ----------------------------------------------------------------------------------------------- alerts
def _raise_alert(db: Session, org_id: uuid.UUID, *, kind: str, severity: str, message: str, dedupe: str,
                 vehicle_id: uuid.UUID | None = None, driver_id: uuid.UUID | None = None, data: dict | None = None) -> bool:
    row = db.execute(pg_insert(FleetAlert).values(
        id=uuid.uuid4(), org_id=org_id, vehicle_id=vehicle_id, driver_id=driver_id, kind=kind, severity=severity,
        message=message, status="OPEN", dedupe_key=dedupe, data=data,
    ).on_conflict_do_nothing(index_elements=["dedupe_key"], index_where=text("status <> 'RESOLVED'"))
        .returning(FleetAlert.id)).first()
    if row is None:
        return False
    emit(db, "MaintenanceAlertRaised", {"alert_id": row[0], "org_id": org_id, "kind": kind, "vehicle_id": vehicle_id,
                                        "message": message}, aggregate_type="fleet_alert", aggregate_id=row[0], tenant_id=org_id)
    return True


def evaluate_alerts(org_id: uuid.UUID | None = None) -> int:
    """Worker job (also callable on demand): evaluates every configured threshold rule."""
    from roados.modules.drivers.models import Driver
    from roados.modules.organizations.models import Organization
    from roados.modules.organizations.service import get_settings_for

    raised = 0
    with session_scope() as db:
        orgs = [org_id] if org_id else list(db.execute(select(Organization.id).where(
            Organization.type == "CARRIER", Organization.status == "ACTIVE")).scalars())
        for oid in orgs:
            cfg = get_settings_for(db, oid)
            vehicles = {v.id: v for v in db.execute(select(Vehicle).where(Vehicle.org_id == oid)).scalars()}
            for sch in db.execute(select(MaintenanceSchedule).where(MaintenanceSchedule.org_id == oid,
                                                                    MaintenanceSchedule.active.is_(True))).scalars():
                v = vehicles.get(sch.vehicle_id)
                if v is None:
                    continue
                st = schedule_status(v, sch, cfg)
                if st["state"] == "OVERDUE":
                    raised += _raise_alert(db, oid, kind="SERVICE_OVERDUE", severity="HIGH", vehicle_id=v.id,
                                           message=f"{v.fleet_code}: {sch.service_type.replace('_', ' ').lower()} overdue",
                                           dedupe=f"svc-over:{sch.id}", data=_jsonable(st))
                elif st["state"] == "DUE_SOON":
                    raised += _raise_alert(db, oid, kind="SERVICE_DUE", severity="MEDIUM", vehicle_id=v.id,
                                           message=f"{v.fleet_code}: {sch.service_type.replace('_', ' ').lower()} due soon",
                                           dedupe=f"svc-due:{sch.id}", data=_jsonable(st))
            warn = date.today() + timedelta(days=cfg["document_expiry_warning_days"])
            for v in vehicles.values():
                for label, exp in (("registration", v.registration_expiry), ("insurance", v.insurance_expiry),
                                   ("fitness certificate", v.fitness_expiry), ("route permit", v.route_permit_expiry)):
                    if exp is None or exp > warn:
                        continue
                    expired = exp < date.today()
                    raised += _raise_alert(db, oid, kind="DOCUMENT_EXPIRED" if expired else "DOCUMENT_EXPIRING",
                                           severity="HIGH" if expired else "MEDIUM", vehicle_id=v.id,
                                           message=f"{v.fleet_code}: {label} {'expired' if expired else 'expires'} on {exp}",
                                           dedupe=f"doc:{v.id}:{label}:{exp}")
            for d in db.execute(select(Driver).where(Driver.org_id == oid, Driver.employment_status == "ACTIVE",
                                                     Driver.licence_expiry <= warn)).scalars():
                raised += _raise_alert(db, oid, kind="LICENCE_EXPIRING", severity="MEDIUM", driver_id=d.id,
                                       message=f"{d.full_name}: driving licence expires on {d.licence_expiry}",
                                       dedupe=f"lic:{d.id}:{d.licence_expiry}")
            rows = db.execute(text("""SELECT vehicle_id, count(*) n FROM incidents WHERE org_id = :o
                                      AND category <> 'OTHER_EMERGENCY'
                                      AND reported_at > now() - make_interval(days => :d) GROUP BY vehicle_id
                                      HAVING count(*) >= :n"""),
                              {"o": oid, "d": cfg["repeated_breakdown_days"], "n": cfg["repeated_breakdown_count"]}).all()
            for r in rows:
                v = vehicles.get(r.vehicle_id)
                if v:
                    raised += _raise_alert(db, oid, kind="REPEATED_BREAKDOWNS", severity="HIGH", vehicle_id=v.id,
                                           message=f"{v.fleet_code}: {r.n} breakdowns in {cfg['repeated_breakdown_days']} days "
                                                   "- inspection recommended (rule-based)",
                                           dedupe=f"rep:{v.id}")
    return raised


def _jsonable(d: dict) -> dict:
    from roados.platform.events import to_jsonable

    return to_jsonable(d)


def list_alerts(db: Session, p: Principal, status: str | None) -> list[FleetAlert]:
    p.require(P.MAINTENANCE_READ)
    q = select(FleetAlert).where(FleetAlert.org_id == p.require_org(OrgType.CARRIER))
    q = q.where(FleetAlert.status == status) if status else q.where(FleetAlert.status != "RESOLVED")
    return list(db.execute(q.order_by(FleetAlert.created_at.desc()).limit(300)).scalars())


def update_alert(db: Session, p: Principal, alert_id: uuid.UUID, status: str) -> FleetAlert:
    p.require(P.MAINTENANCE_MANAGE)
    a = db.get(FleetAlert, alert_id)
    if a is None or a.org_id != p.org_id:
        raise NotFound("Alert not found")
    a.status = status
    if status == "RESOLVED":
        a.resolved_at = _now()
    return a


def vehicle_maintenance(db: Session, p: Principal, vehicle_id: uuid.UUID) -> dict:
    v = fleet.get_owned(db, p, vehicle_id)
    return {"vehicle": {"id": v.id, "fleet_code": v.fleet_code, "odometer_km": v.odometer_km, "status": v.status},
            "schedules": schedules(db, p, v.id),
            "orders": [order_out(db, o) for o in list_orders(db, p, v.id, None)],
            "fuel": [fuel_out(f) for f in list_fuel(db, p, v.id)[:50]],
            "odometer": [{"reading_km": r.reading_km, "source": r.source, "recorded_at": r.recorded_at}
                         for r in db.execute(select(OdometerReading).where(OdometerReading.vehicle_id == v.id)
                                             .order_by(OdometerReading.recorded_at.desc()).limit(50)).scalars()]}


def order_out(db: Session, o: MaintenanceOrder) -> dict:
    v = db.get(Vehicle, o.vehicle_id)
    return {**{c: getattr(o, c) for c in ("id", "vehicle_id", "reference", "kind", "schedule_id", "incident_id", "status",
                                          "workshop_name", "description", "odometer_km", "takes_vehicle_offline",
                                          "started_at", "completed_at", "labour_amount", "parts_amount", "total_amount",
                                          "currency", "downtime_minutes", "completion_notes", "created_at")},
            "fleet_code": v.fleet_code if v else None,
            "items": [{"id": i.id, "kind": i.kind, "description": i.description, "part_number": i.part_number,
                       "quantity": i.quantity, "unit_cost": i.unit_cost, "amount": i.amount} for i in order_items(db, o.id)]}


def fuel_out(f: FuelRecord) -> dict:
    return {c: getattr(f, c) for c in ("id", "vehicle_id", "driver_id", "trip_id", "filled_at", "litres",
                                       "price_per_litre", "total_amount", "currency", "odometer_km", "full_tank",
                                       "station", "city", "km_per_litre", "is_anomaly", "created_at")}
