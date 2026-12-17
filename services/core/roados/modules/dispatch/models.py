from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import Boolean, ForeignKey, Index, Integer, Numeric, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin

TRIP_ACTIVE_STATUSES = ("ASSIGNED", "ACCEPTED", "IN_PROGRESS", "PAUSED")


class Trip(IdMixin, TimestampMixin, Base):
    __tablename__ = "trips"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False, index=True)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), nullable=False, index=True)
    trailer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trailers.id"))
    dispatcher_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    # ASSIGNED -> ACCEPTED -> IN_PROGRESS <-> PAUSED -> COMPLETED ; ASSIGNED/ACCEPTED -> REJECTED/CANCELLED
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ASSIGNED", index=True)
    planned_start_at: Mapped[datetime] = mapped_column(nullable=False)
    planned_pickup_at: Mapped[datetime] = mapped_column(nullable=False)
    planned_delivery_at: Mapped[datetime] = mapped_column(nullable=False)
    actual_start_at: Mapped[datetime | None]
    actual_pickup_at: Mapped[datetime | None]
    actual_delivery_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    planned_distance_m: Mapped[int | None] = mapped_column(Integer)
    planned_duration_s: Mapped[int | None] = mapped_column(Integer)
    # Simulation only: how many simulated seconds one wall-clock second represents (1 for real trips).
    time_scale: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("1"))
    eta_at: Mapped[datetime | None]
    eta_basis: Mapped[str | None] = mapped_column(String(32))  # ROUTING_ESTIMATE | OBSERVED_SPEED_ESTIMATE
    remaining_distance_m: Mapped[int | None] = mapped_column(Integer)
    progress_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    delay_minutes: Mapped[int | None] = mapped_column(Integer)
    saga_id: Mapped[uuid.UUID | None]
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("uq_trips_one_active_per_shipment", "shipment_id", unique=True,
              postgresql_where=text("status IN ('ASSIGNED','ACCEPTED','IN_PROGRESS','PAUSED')")),
        # A driver drives, and a truck carries, one trip at a time. Reservations stop overlapping *plans*; these stop
        # a second trip from starting while an overdue one is still running.
        Index("uq_trips_one_running_per_driver", "driver_id", unique=True,
              postgresql_where=text("status IN ('IN_PROGRESS','PAUSED')")),
        Index("uq_trips_one_running_per_vehicle", "vehicle_id", unique=True,
              postgresql_where=text("status IN ('IN_PROGRESS','PAUSED')")),
    )


class TripStop(IdMixin, TimestampMixin, Base):
    __tablename__ = "trip_stops"
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PICKUP|DELIVERY
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    planned_arrival_at: Mapped[datetime | None]
    arrived_at: Mapped[datetime | None]
    departed_at: Mapped[datetime | None]
    geofence_radius_m: Mapped[int] = mapped_column(Integer, nullable=False, default=500)


class TripRoute(IdMixin, Base):
    __tablename__ = "trip_routes"
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PLANNED|ALTERNATIVE|ACTUAL
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    geometry_quality: Mapped[str] = mapped_column(String(24), nullable=False)  # ROAD_NETWORK|APPROXIMATE_CORRIDOR|GPS_TRACE
    geometry = mapped_column(Geography(geometry_type="LINESTRING", srid=4326), nullable=False)
    distance_m: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_s: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class TripAssignment(IdMixin, Base):
    """Assignment history (initial assignment, driver accept/reject, reassignments)."""

    __tablename__ = "trip_assignments"
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)  # ASSIGNED|DRIVER_ACCEPTED|DRIVER_REJECTED|REASSIGNED|RELEASED
    reason: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[dict[str, Any] | None]
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class TripException(IdMixin, TimestampMixin, Base):
    __tablename__ = "trip_exceptions"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id"), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(24), nullable=False)  # ROUTE_DEVIATION|DELAY|STATIONARY|GPS_LOST|BREAKDOWN
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")  # OPEN|ACKNOWLEDGED|RESOLVED
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    details: Mapped[dict[str, Any] | None]
    opened_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None]
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None]
    resolution_note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("uq_trip_exceptions_open_per_type", "trip_id", "type", unique=True,
              postgresql_where=text("status IN ('OPEN','ACKNOWLEDGED')")),
    )


class SagaInstance(IdMixin, TimestampMixin, Base):
    """Persisted orchestration state for multi-step workflows (assignment saga)."""

    __tablename__ = "saga_instances"
    org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    saga_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RUNNING")  # RUNNING|COMPLETED|COMPENSATING|COMPENSATED|FAILED
    context: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    completed_steps: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_saga_instances_running", "updated_at", postgresql_where=text("status IN ('RUNNING','COMPENSATING')")),)
