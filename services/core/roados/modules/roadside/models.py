from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import (
    Boolean,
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
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class Incident(IdMixin, TimestampMixin, Base):
    __tablename__ = "incidents"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)  # carrier
    reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), nullable=False, index=True)
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id"), index=True)
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shipments.id"), index=True)
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"))
    reported_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # LOW|MEDIUM|HIGH|CRITICAL
    priority_score: Mapped[int] = mapped_column(Integer, nullable=False)
    priority_reasons: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    # OPEN -> ACKNOWLEDGED -> ASSISTANCE_REQUESTED -> PROVIDER_ASSIGNED -> IN_PROGRESS -> RESOLVED -> CLOSED; CANCELLED
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN", index=True)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    location_source: Mapped[str | None] = mapped_column(String(24))  # DEVICE_GPS|LAST_KNOWN|MANUAL
    location_description: Mapped[str | None] = mapped_column(String(255))
    injuries_reported: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    road_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cargo_at_risk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalated_at: Mapped[datetime | None]
    reported_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    resolution: Mapped[str | None] = mapped_column(String(32))  # REPAIRED_ON_SITE|TOWED|REPLACEMENT_VEHICLE|SELF_RESOLVED|OTHER
    resolution_note: Mapped[str | None] = mapped_column(Text)
    client_id: Mapped[str | None] = mapped_column(String(64), unique=True)  # offline-queue idempotency


class ServiceProvider(IdMixin, TimestampMixin, Base):
    """Roadside provider profile (1:1 with a ROADSIDE_PROVIDER organisation)."""

    __tablename__ = "service_providers"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    base_city: Mapped[str] = mapped_column(String(80), nullable=False)
    base_location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    coverage_radius_km: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    operating_hours: Mapped[str | None] = mapped_column(String(80))
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))


class ProviderService(IdMixin, TimestampMixin, Base):
    __tablename__ = "provider_services"
    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    callout_fee: Mapped[Decimal] = mapped_column(nullable=False)
    per_km_fee: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (UniqueConstraint("provider_id", "category"),)


class RoadsideRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "roadside_requests"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    carrier_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    service_category: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    # OPEN -> ASSIGNED -> COMPLETED ; CANCELLED
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    approval_limit: Mapped[Decimal] = mapped_column(nullable=False)


class RoadsideAssignment(IdMixin, TimestampMixin, Base):
    __tablename__ = "roadside_assignments"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roadside_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_providers.id"), nullable=False)
    provider_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    # OFFERED -> ACCEPTED -> (AWAITING_APPROVAL ->) APPROVED -> EN_ROUTE -> ARRIVED -> IN_PROGRESS -> COMPLETED
    # OFFERED -> DECLINED ; any open -> CANCELLED
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OFFERED", index=True)
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    eta_minutes: Mapped[int | None] = mapped_column(Integer)
    quoted_amount: Mapped[Decimal | None]
    approved_amount: Mapped[Decimal | None]
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None]
    offered_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    responded_at: Mapped[datetime | None]
    en_route_at: Mapped[datetime | None]
    arrived_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    decline_reason: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (
        Index("uq_roadside_assignments_one_engaged", "request_id", unique=True,
              postgresql_where=text("status IN ('ACCEPTED','AWAITING_APPROVAL','APPROVED','EN_ROUTE','ARRIVED','IN_PROGRESS','COMPLETED')")),
    )


class RepairOrder(IdMixin, TimestampMixin, Base):
    __tablename__ = "repair_orders"
    assignment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roadside_assignments.id", ondelete="CASCADE"), nullable=False, unique=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), nullable=False, index=True)
    provider_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    carrier_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    work_summary: Mapped[str] = mapped_column(Text, nullable=False)
    parts: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    labour_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    parts_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    other_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)  # REPAIRED|TOWED|NOT_REPAIRABLE
    vehicle_operational: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="SUBMITTED")  # SUBMITTED|APPROVED|DISPUTED
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None]


class RoadsideEvidence(IdMixin, TimestampMixin, Base):
    __tablename__ = "roadside_evidence"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    assignment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("roadside_assignments.id", ondelete="CASCADE"))
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # PHOTO|RECEIPT|REPORT
    file_key: Mapped[str] = mapped_column(String(255), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
