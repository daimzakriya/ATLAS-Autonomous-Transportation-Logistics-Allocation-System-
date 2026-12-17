from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import Boolean, ForeignKey, Index, Integer, Numeric, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from roados.db import Base, IdMixin, TimestampMixin


class Shipment(IdMixin, TimestampMixin, Base):
    """The shipment aggregate. Owned by the shipper organisation; the carrier is set at booking."""

    __tablename__ = "shipments"
    reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    shipper_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    carrier_org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"), index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id"), index=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT", index=True)
    status_before_exception: Mapped[str | None] = mapped_column(String(32))

    pickup_address: Mapped[str] = mapped_column(String(255), nullable=False)
    pickup_city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    pickup_location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    pickup_contact_name: Mapped[str | None] = mapped_column(String(120))
    pickup_contact_phone: Mapped[str | None] = mapped_column(String(32))
    pickup_window_start: Mapped[datetime | None]
    pickup_window_end: Mapped[datetime | None]

    delivery_address: Mapped[str] = mapped_column(String(255), nullable=False)
    delivery_city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    delivery_location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    delivery_contact_name: Mapped[str | None] = mapped_column(String(120))
    delivery_contact_phone: Mapped[str | None] = mapped_column(String(32))
    delivery_deadline: Mapped[datetime | None]

    cargo_category: Mapped[str] = mapped_column(String(40), nullable=False)
    cargo_description: Mapped[str] = mapped_column(Text, nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    volume_m3: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    package_count: Mapped[int | None] = mapped_column(Integer)
    vehicle_category_required: Mapped[str] = mapped_column(String(32), nullable=False)
    loading_requirements: Mapped[str | None] = mapped_column(Text)
    special_instructions: Mapped[str | None] = mapped_column(Text)
    required_documents: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    hazardous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    temperature_controlled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    budget_amount: Mapped[Decimal | None]
    agreed_price: Mapped[Decimal | None]
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    route_distance_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))

    recipient_name: Mapped[str | None] = mapped_column(String(120))
    recipient_phone: Mapped[str | None] = mapped_column(String(32))
    recipient_email: Mapped[str | None] = mapped_column(String(254))
    tracking_token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)

    booked_at: Mapped[datetime | None]
    picked_up_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    items: Mapped[list[ShipmentItem]] = relationship(cascade="all, delete-orphan", lazy="selectin",
                                                     order_by="ShipmentItem.created_at")

    __mapper_args__ = {"version_id_col": version}


class ShipmentItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "shipment_items"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    volume_m3: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    packaging: Mapped[str | None] = mapped_column(String(40))


class ShipmentEvent(IdMixin, Base):
    """Append-only shipment timeline."""

    __tablename__ = "shipment_events"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # STATUS|NOTE|DOCUMENT|EXCEPTION|TRACKING|BILLING
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str | None] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    data: Mapped[dict[str, Any] | None]
    visible_to_recipient: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)

    __table_args__ = (Index("ix_shipment_events_shipment_time", "shipment_id", "occurred_at"),)


class ShipmentDocument(IdMixin, TimestampMixin, Base):
    """Shipment and freight documents (bill of lading, packing list, permits, pickup photos...)."""

    __tablename__ = "shipment_documents"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, index=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_key: Mapped[str] = mapped_column(String(255), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class ProofOfDelivery(IdMixin, TimestampMixin, Base):
    __tablename__ = "proof_of_delivery"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, unique=True)
    received_by_name: Mapped[str] = mapped_column(String(120), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    document_ids: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    delivered_at: Mapped[datetime] = mapped_column(nullable=False)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING_REVIEW")  # |ACCEPTED|REJECTED
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str | None] = mapped_column(Text)


class ShipmentCharge(IdMixin, TimestampMixin, Base):
    """Additional transportation charges (detention, tolls, loading...) proposed by the carrier, approved by shipper."""

    __tablename__ = "shipment_charges"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, index=True)
    carrier_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    charge_type: Mapped[str] = mapped_column(String(24), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PROPOSED")  # PROPOSED|APPROVED|REJECTED
    proposed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]


class Dispute(IdMixin, TimestampMixin, Base):
    __tablename__ = "disputes"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, index=True)
    raised_by_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    raised_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    category: Mapped[str] = mapped_column(String(24), nullable=False)  # DAMAGE|SHORTAGE|LATE_DELIVERY|BILLING|OTHER
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")  # OPEN|UNDER_REVIEW|RESOLVED|REJECTED
    previous_shipment_status: Mapped[str] = mapped_column(String(32), nullable=False)
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None]

    __table_args__ = (
        Index("uq_disputes_open_per_shipment", "shipment_id", unique=True,
              postgresql_where=text("status IN ('OPEN','UNDER_REVIEW')")),
    )
