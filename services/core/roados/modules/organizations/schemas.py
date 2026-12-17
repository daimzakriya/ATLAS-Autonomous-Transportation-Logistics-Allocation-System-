from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from roados.platform.geo import LatLon


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    legal_name: str | None
    slug: str
    type: str
    status: str
    registration_number: str | None
    email: str | None
    phone: str | None
    city: str | None
    country: str
    default_currency: str
    is_demo: bool
    approved_at: datetime | None
    suspended_reason: str | None
    created_at: datetime


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    type: Literal["SHIPPER", "CARRIER", "ROADSIDE_PROVIDER"]
    city: str = Field(min_length=2, max_length=80)
    registration_number: str | None = None
    phone: str | None = None
    email: EmailStr | None = None


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    legal_name: str | None = None
    registration_number: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    city: str | None = None


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    roles: list[str]
    status: str
    title: str | None
    created_at: datetime


class MemberUpdate(BaseModel):
    roles: list[str] = Field(min_length=1)
    title: str | None = None


class InvitationCreate(BaseModel):
    email: EmailStr
    roles: list[str] = Field(min_length=1)


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    roles: list[str]
    status: str
    expires_at: datetime
    created_at: datetime


class InvitationAccept(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    password: str | None = None


class AddressIn(BaseModel):
    label: str = Field(min_length=2, max_length=120)
    kind: Literal["HQ", "BRANCH", "WAREHOUSE", "DEPOT", "BILLING"] = "BRANCH"
    line1: str = Field(min_length=3, max_length=255)
    city: str = Field(min_length=2, max_length=80)
    province: str | None = None
    postal_code: str | None = None
    location: LatLon | None = None
    contact_name: str | None = None
    contact_phone: str | None = None


class AddressOut(AddressIn):
    id: uuid.UUID
    created_at: datetime


class ServiceAreaIn(BaseModel):
    city: str = Field(min_length=2, max_length=80)
    center: LatLon | None = None  # defaults to the known city centre
    radius_km: Decimal = Field(default=Decimal("100"), gt=0, le=1500)


class ServiceAreaOut(BaseModel):
    id: uuid.UUID
    city: str
    center: LatLon
    radius_km: Decimal


class VerificationSubmit(BaseModel):
    registration_number: str = Field(min_length=3, max_length=64)
    notes: str | None = None
    documents: dict[str, Any] | None = None


class VerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: str
    notes: str | None
    reviewed_at: datetime | None
    created_at: datetime


class AdminDecision(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class SettingsOut(BaseModel):
    settings: dict[str, Any]
    defaults: dict[str, Any]


class SettingsUpdate(BaseModel):
    settings: dict[str, Any]
