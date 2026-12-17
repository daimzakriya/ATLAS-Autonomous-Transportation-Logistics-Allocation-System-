from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class CustomerIn(BaseModel):
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=160)
    linked_org_id: uuid.UUID | None = None
    billing_email: EmailStr | None = None
    billing_address: str | None = None
    city: str | None = None
    tax_number: str | None = None
    credit_limit: Decimal = Field(default=Decimal("0"), ge=0)
    payment_terms_days: int = Field(default=30, ge=0, le=180)
    notes: str | None = None


class CustomerUpdate(BaseModel):
    name: str | None = None
    billing_email: EmailStr | None = None
    billing_address: str | None = None
    city: str | None = None
    credit_limit: Decimal | None = Field(default=None, ge=0)
    payment_terms_days: int | None = Field(default=None, ge=0, le=180)
    status: str | None = Field(default=None, pattern="^(ACTIVE|ON_HOLD|INACTIVE)$")
    notes: str | None = None


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    name: str
    linked_org_id: uuid.UUID | None
    billing_email: str | None
    billing_address: str | None
    city: str | None
    tax_number: str | None
    credit_limit: Decimal
    payment_terms_days: int
    currency: str
    status: str
    notes: str | None
    created_at: datetime


class CustomerDetail(CustomerOut):
    outstanding_balance: Decimal = Decimal("0")
    available_credit: Decimal = Decimal("0")
    shipment_count: int = 0
    active_shipments: int = 0
    total_billed: Decimal = Decimal("0")


class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr | None = None
    phone: str | None = None
    role: str | None = None


class ContactOut(ContactIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class ContractIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    vehicle_category: str | None = None
    rate_per_km: Decimal = Field(gt=0)
    minimum_charge: Decimal = Field(default=Decimal("0"), ge=0)
    valid_from: date
    valid_to: date | None = None


class ContractOut(ContractIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    currency: str
    status: str
