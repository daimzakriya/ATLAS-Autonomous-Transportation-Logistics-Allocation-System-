from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class FreightRequest(IdMixin, TimestampMixin, Base):
    """A shipment published to the marketplace for quotations."""

    __tablename__ = "freight_requests"
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, unique=True)
    shipper_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)  # OPEN|BOOKED|CANCELLED|EXPIRED
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    quote_deadline: Mapped[datetime] = mapped_column(nullable=False)
    budget_amount: Mapped[Decimal | None]
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    notes: Mapped[str | None] = mapped_column(Text)
    eligible_carrier_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    closed_at: Mapped[datetime | None]


class FreightRequestRecipient(Base):
    """Eligibility snapshot: carriers that matched the request at publication and were notified."""

    __tablename__ = "freight_request_recipients"
    freight_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("freight_requests.id", ondelete="CASCADE"), primary_key=True)
    carrier_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    match_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    notified_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class FreightOffer(IdMixin, TimestampMixin, Base):
    __tablename__ = "freight_offers"
    freight_request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("freight_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    carrier_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False)
    estimated_pickup_at: Mapped[datetime | None]
    estimated_delivery_at: Mapped[datetime | None]
    valid_until: Mapped[datetime] = mapped_column(nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    # SUBMITTED | COUNTERED (shipper asked for a better price) | WITHDRAWN | ACCEPTED | REJECTED | EXPIRED
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="SUBMITTED", index=True)
    counter_amount: Mapped[Decimal | None]
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        # One live offer per carrier per request; revisions update it in place (history in freight_offer_events).
        Index("uq_freight_offers_live_per_carrier", "freight_request_id", "carrier_org_id", unique=True,
              postgresql_where=text("status IN ('SUBMITTED','COUNTERED','ACCEPTED')")),
    )


class FreightOfferEvent(IdMixin, Base):
    """Negotiation history."""

    __tablename__ = "freight_offer_events"
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("freight_offers.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # SUBMITTED|REVISED|COUNTERED|WITHDRAWN|ACCEPTED|REJECTED|EXPIRED
    amount: Mapped[Decimal | None]
    message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class FreightBooking(IdMixin, TimestampMixin, Base):
    __tablename__ = "freight_bookings"
    reference: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    freight_request_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("freight_requests.id"), unique=True)
    offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("freight_offers.id"), unique=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id"), nullable=False, unique=True)
    shipper_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    carrier_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="MARKETPLACE")  # MARKETPLACE|DIRECT
    agreed_amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    booked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="CONFIRMED")  # CONFIRMED|CANCELLED
    cancelled_at: Mapped[datetime | None]
    cancellation_reason: Mapped[str | None] = mapped_column(Text)


class ProviderRating(IdMixin, TimestampMixin, Base):
    __tablename__ = "provider_ratings"
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    rater_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False)
    rated_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    rated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("shipment_id", "rater_org_id"), UniqueConstraint("incident_id", "rater_org_id"))
