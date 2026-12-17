from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, Numeric, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class MaintenanceSchedule(IdMixin, TimestampMixin, Base):
    __tablename__ = "maintenance_schedules"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    service_type: Mapped[str] = mapped_column(String(32), nullable=False)  # OIL_CHANGE|GENERAL_SERVICE|BRAKES|TYRES|...
    interval_km: Mapped[int | None] = mapped_column(Integer)
    interval_days: Mapped[int | None] = mapped_column(Integer)
    last_service_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    last_service_date: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class MaintenanceOrder(IdMixin, TimestampMixin, Base):
    """Work order / repair order (preventive or corrective)."""

    __tablename__ = "maintenance_orders"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False, index=True)
    reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PREVENTIVE|CORRECTIVE
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("maintenance_schedules.id"))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id"))
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fleet_alerts.id"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)  # OPEN|IN_PROGRESS|COMPLETED|CANCELLED
    workshop_name: Mapped[str | None] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    takes_vehicle_offline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    previous_vehicle_status: Mapped[str | None] = mapped_column(String(16))
    opened_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    labour_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    parts_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    downtime_minutes: Mapped[int | None] = mapped_column(Integer)
    completion_notes: Mapped[str | None] = mapped_column(Text)


class MaintenanceOrderItem(IdMixin, Base):
    """Parts usage and labour lines (maintenance_records / maintenance_expenses)."""

    __tablename__ = "maintenance_order_items"
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maintenance_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PART|LABOUR|OTHER
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    part_number: Mapped[str | None] = mapped_column(String(64))
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("1"))
    unit_cost: Mapped[Decimal] = mapped_column(nullable=False)
    amount: Mapped[Decimal] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class OdometerReading(IdMixin, Base):
    __tablename__ = "odometer_readings"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    reading_km: Mapped[Decimal] = mapped_column(Numeric(10, 1), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # MANUAL|INSPECTION|FUEL|TRIP|MAINTENANCE
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class FuelRecord(IdMixin, TimestampMixin, Base):
    __tablename__ = "fuel_records"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False, index=True)
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"))
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id"))
    filled_at: Mapped[datetime] = mapped_column(nullable=False)
    litres: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    price_per_litre: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    odometer_km: Mapped[Decimal] = mapped_column(Numeric(10, 1), nullable=False)
    full_tank: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    station: Mapped[str | None] = mapped_column(String(120))
    city: Mapped[str | None] = mapped_column(String(80))
    km_per_litre: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    is_anomaly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    client_id: Mapped[str | None] = mapped_column(String(64), unique=True)


class FleetAlert(IdMixin, TimestampMixin, Base):
    __tablename__ = "fleet_alerts"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id", ondelete="CASCADE"))
    # SERVICE_DUE|SERVICE_OVERDUE|DOCUMENT_EXPIRING|DOCUMENT_EXPIRED|LICENCE_EXPIRING|FUEL_ANOMALY|REPEATED_BREAKDOWNS
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")  # OPEN|ACKNOWLEDGED|RESOLVED
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    data: Mapped[dict[str, Any] | None]
    resolved_at: Mapped[datetime | None]

    __table_args__ = (
        Index("uq_fleet_alerts_open_dedupe", "dedupe_key", unique=True, postgresql_where=text("status <> 'RESOLVED'")),
    )
