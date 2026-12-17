from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import BigInteger, Boolean, ForeignKey, Identity, Index, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class VehicleLocation(Base):
    """Historical GPS points. Range-partitioned by month on recorded_at; partitions older than the retention window
    (GPS_RETENTION_DAYS, default 90) are dropped by the worker. No FK constraints: this is an append-only,
    high-volume table and referential checks happen at ingestion."""

    __tablename__ = "vehicle_locations"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    recorded_at: Mapped[datetime] = mapped_column(primary_key=True)
    received_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    org_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    trip_id: Mapped[uuid.UUID | None]
    location = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=False)
    speed_kph: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    heading: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 1))
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # SIMULATED|DEVICE_REPORTED|MANUAL_UPDATE
    is_late: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    telemetry: Mapped[dict[str, Any] | None]

    __table_args__ = (
        Index("ix_vehicle_locations_vehicle_time", "vehicle_id", "recorded_at"),
        Index("ix_vehicle_locations_trip_time", "trip_id", "recorded_at"),
        {"postgresql_partition_by": "RANGE (recorded_at)"},
    )


class TrackingSession(IdMixin, TimestampMixin, Base):
    """One per trip: aggregated tracking statistics and the detection state."""

    __tablename__ = "tracking_sessions"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, unique=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")  # ACTIVE|ENDED
    started_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    ended_at: Mapped[datetime | None]
    point_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    late_point_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_point_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_point_at: Mapped[datetime | None]
    last_source: Mapped[str | None] = mapped_column(String(16))
    distance_travelled_m: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    off_route_since: Mapped[datetime | None]
    off_route_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stationary_since: Mapped[datetime | None]
    stationary_anchor = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True)
    last_lat: Mapped[float | None]
    last_lon: Mapped[float | None]
    deviation_alerted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stationary_alerted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    signal_lost_alerted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_location_event_at: Mapped[datetime | None]


class Geofence(IdMixin, TimestampMixin, Base):
    __tablename__ = "geofences"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PICKUP|DELIVERY|DEPOT|CUSTOM
    center = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    radius_m: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class GeofenceEvent(IdMixin, Base):
    __tablename__ = "geofence_events"
    geofence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("geofences.id", ondelete="CASCADE"), nullable=False, index=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False)
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    event: Mapped[str] = mapped_column(String(8), nullable=False)  # ENTER|EXIT
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=False)


class TrackingDevice(IdMixin, TimestampMixin, Base):
    """Registered telematics units (or the simulator) bound to vehicles."""

    __tablename__ = "tracking_devices"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, unique=True)
    device_identifier: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)  # e.g. ROADOS_SIMULATOR, TELTONIKA
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    last_seen_at: Mapped[datetime | None]


class SimulationRun(IdMixin, TimestampMixin, Base):
    """A request for the external GPS simulator to drive a trip with a given profile."""

    __tablename__ = "simulation_runs"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False)
    profile: Mapped[str] = mapped_column(String(32), nullable=False)
    time_scale: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("60"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")  # PENDING|RUNNING|COMPLETED|STOPPED|FAILED
    options: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    claimed_by: Mapped[str | None] = mapped_column(String(80))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    progress_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    points_sent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500))
