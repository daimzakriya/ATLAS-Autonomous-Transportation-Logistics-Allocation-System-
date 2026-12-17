from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import TSTZRANGE, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class Driver(IdMixin, TimestampMixin, Base):
    __tablename__ = "drivers"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), unique=True)
    employee_code: Mapped[str] = mapped_column(String(24), nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    national_id: Mapped[str | None] = mapped_column(String(20))  # CNIC; demo data uses obviously fake values
    licence_number: Mapped[str] = mapped_column(String(32), nullable=False)
    licence_category: Mapped[str] = mapped_column(String(8), nullable=False)  # LTV | HTV | PSV
    licence_expiry: Mapped[date] = mapped_column(Date, nullable=False)
    employment_status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")  # ACTIVE|ON_LEAVE|SUSPENDED|TERMINATED
    availability: Mapped[str] = mapped_column(String(16), nullable=False, default="AVAILABLE")  # AVAILABLE|ON_TRIP|OFF_DUTY
    assigned_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"))
    home_city: Mapped[str | None] = mapped_column(String(80))
    hired_on: Mapped[date | None] = mapped_column(Date)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("org_id", "employee_code"), UniqueConstraint("org_id", "licence_number"))


class DriverDocument(IdMixin, TimestampMixin, Base):
    __tablename__ = "driver_documents"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)  # LICENCE|NATIONAL_ID|MEDICAL|TRAINING|OTHER
    number: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[date | None] = mapped_column(Date)
    file_key: Mapped[str | None] = mapped_column(String(255))
    file_name: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(80))


class DriverAvailability(IdMixin, TimestampMixin, Base):
    """Planned unavailability windows (leave, rest periods). Checked by assignment eligibility."""

    __tablename__ = "driver_availability"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # LEAVE|OFF_DUTY|TRAINING
    period = mapped_column(TSTZRANGE(), nullable=False)
    note: Mapped[str | None] = mapped_column(String(255))


class DriverReservation(IdMixin, TimestampMixin, Base):
    __tablename__ = "driver_reservations"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id", ondelete="CASCADE"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    saga_id: Mapped[uuid.UUID | None]
    period = mapped_column(TSTZRANGE(), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    released_at: Mapped[datetime | None]
    release_reason: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        ExcludeConstraint(("driver_id", "="), ("period", "&&"), where=text("active"), using="gist",
                          name="ex_driver_reservations_no_overlap"),
    )
