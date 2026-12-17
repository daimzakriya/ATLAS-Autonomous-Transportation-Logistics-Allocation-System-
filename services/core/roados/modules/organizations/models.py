from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import Boolean, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from roados.db import Base, IdMixin, TimestampMixin


class Organization(IdMixin, TimestampMixin, Base):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    legal_name: Mapped[str | None] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)  # OrgType
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_VERIFICATION", index=True)
    registration_number: Mapped[str | None] = mapped_column(String(64))  # NTN / SECP number
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(32))
    city: Mapped[str | None] = mapped_column(String(80))
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="PK")
    default_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    suspended_reason: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None]

    members: Mapped[list[OrganizationMember]] = relationship(back_populates="organization", lazy="selectin")


class OrganizationMember(IdMixin, TimestampMixin, Base):
    __tablename__ = "organization_members"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")  # ACTIVE | REMOVED
    title: Mapped[str | None] = mapped_column(String(80))

    organization: Mapped[Organization] = relationship(back_populates="members")
    roles: Mapped[list[MemberRole]] = relationship(cascade="all, delete-orphan", lazy="selectin")

    __table_args__ = (UniqueConstraint("org_id", "user_id"),)


class MemberRole(Base):
    """user_roles: a membership may carry several roles."""

    __tablename__ = "member_roles"
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organization_members.id", ondelete="CASCADE"), primary_key=True)
    role_code: Mapped[str] = mapped_column(ForeignKey("roles.code"), primary_key=True)


class OrganizationInvitation(IdMixin, TimestampMixin, Base):
    __tablename__ = "organization_invitations"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    roles: Mapped[list[Any]] = mapped_column(nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")  # PENDING|ACCEPTED|REVOKED|EXPIRED
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    accepted_at: Mapped[datetime | None]


class OrganizationAddress(IdMixin, TimestampMixin, Base):
    """Branches, warehouses, depots and billing addresses (multi-location businesses)."""

    __tablename__ = "organization_addresses"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="BRANCH")  # HQ|BRANCH|WAREHOUSE|DEPOT|BILLING
    line1: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    province: Mapped[str | None] = mapped_column(String(80))
    postal_code: Mapped[str | None] = mapped_column(String(16))
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="PK")
    location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(120))
    contact_phone: Mapped[str | None] = mapped_column(String(32))


class OrganizationVerification(IdMixin, TimestampMixin, Base):
    __tablename__ = "organization_verifications"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")  # PENDING|APPROVED|REJECTED
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    documents: Mapped[dict[str, Any] | None]
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None]
    notes: Mapped[str | None] = mapped_column(Text)


class ServiceArea(IdMixin, TimestampMixin, Base):
    """Cities / radii a carrier or roadside provider serves. Used for marketplace eligibility."""

    __tablename__ = "service_areas"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    center = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    radius_km: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("100"))


class OrgSettings(TimestampMixin, Base):
    """Per-organization configurable thresholds (deviation, delay, approval limits, maintenance, fuel...)."""

    __tablename__ = "org_settings"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    settings: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
