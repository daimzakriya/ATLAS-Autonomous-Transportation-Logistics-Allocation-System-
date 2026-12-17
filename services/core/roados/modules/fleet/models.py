from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSTZRANGE, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class Vehicle(IdMixin, TimestampMixin, Base):
    __tablename__ = "vehicles"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    fleet_code: Mapped[str] = mapped_column(String(24), nullable=False)
    registration_number: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    vin: Mapped[str | None] = mapped_column(String(32))
    make: Mapped[str] = mapped_column(String(60), nullable=False)
    model: Mapped[str] = mapped_column(String(60), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    capacity_kg: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    capacity_m3: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    length_m: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    width_m: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    height_m: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    axle_count: Mapped[int | None] = mapped_column(Integer)
    fuel_type: Mapped[str] = mapped_column(String(16), nullable=False, default="DIESEL")
    tank_capacity_l: Mapped[Decimal | None] = mapped_column(Numeric(8, 1))
    ownership: Mapped[str] = mapped_column(String(16), nullable=False, default="OWNED")  # OWNED|LEASED|OWNER_OPERATOR
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="AVAILABLE", index=True)
    home_city: Mapped[str | None] = mapped_column(String(80))
    home_location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    odometer_km: Mapped[Decimal] = mapped_column(Numeric(10, 1), nullable=False, default=Decimal("0"))
    current_driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id", use_alter=True))
    insurance_policy_number: Mapped[str | None] = mapped_column(String(64))
    insurance_expiry: Mapped[date | None] = mapped_column(Date)
    registration_expiry: Mapped[date | None] = mapped_column(Date)
    fitness_expiry: Mapped[date | None] = mapped_column(Date)
    route_permit_expiry: Mapped[date | None] = mapped_column(Date)
    restrictions: Mapped[list[Any]] = mapped_column(nullable=False, default=list)  # e.g. ["NO_HAZMAT", "CITY_ONLY"]
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("org_id", "fleet_code"),)


class Trailer(IdMixin, TimestampMixin, Base):
    __tablename__ = "trailers"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(24), nullable=False)
    registration_number: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    trailer_type: Mapped[str] = mapped_column(String(24), nullable=False)  # FLATBED|BOX|REEFER|TANKER|LOWBED|CONTAINER_CHASSIS
    capacity_kg: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="AVAILABLE")
    attached_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"))
    registration_expiry: Mapped[date | None] = mapped_column(Date)

    __table_args__ = (UniqueConstraint("org_id", "code"),)


class VehicleDocument(IdMixin, TimestampMixin, Base):
    __tablename__ = "vehicle_documents"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)  # REGISTRATION|INSURANCE|FITNESS|ROUTE_PERMIT|TAX|OTHER
    number: Mapped[str | None] = mapped_column(String(64))
    issued_at: Mapped[date | None] = mapped_column(Date)
    expires_at: Mapped[date | None] = mapped_column(Date)
    file_key: Mapped[str | None] = mapped_column(String(255))
    file_name: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(80))


class VehicleInspection(IdMixin, TimestampMixin, Base):
    __tablename__ = "vehicle_inspections"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"))
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id"))
    inspected_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PRE_TRIP|POST_TRIP|PERIODIC
    checklist: Mapped[dict[str, Any]] = mapped_column(nullable=False)  # {"brakes": "OK", "tyres": "DEFECT", ...}
    defects: Mapped[str | None] = mapped_column(Text)
    odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    result: Mapped[str] = mapped_column(String(24), nullable=False)  # PASS|PASS_WITH_DEFECTS|FAIL
    inspected_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    client_id: Mapped[str | None] = mapped_column(String(64), unique=True)  # offline-queue idempotency


class VehicleStatusHistory(IdMixin, Base):
    __tablename__ = "vehicle_status_history"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255))
    related_type: Mapped[str | None] = mapped_column(String(24))
    related_id: Mapped[str | None] = mapped_column(String(64))
    changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)

    __table_args__ = (Index("ix_vehicle_status_history_vehicle_time", "vehicle_id", "created_at"),)


class VehicleReservation(IdMixin, TimestampMixin, Base):
    """Hard guarantee against double-booking: overlapping active reservations for one vehicle are rejected
    by the database exclusion constraint, regardless of how many dispatchers race."""

    __tablename__ = "vehicle_reservations"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    saga_id: Mapped[uuid.UUID | None]
    period = mapped_column(TSTZRANGE(), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    released_at: Mapped[datetime | None]
    release_reason: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        ExcludeConstraint(("vehicle_id", "="), ("period", "&&"), where=text("active"), using="gist",
                          name="ex_vehicle_reservations_no_overlap"),
    )
