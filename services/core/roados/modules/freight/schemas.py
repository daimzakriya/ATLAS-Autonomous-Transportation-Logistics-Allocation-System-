from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PublishIn(BaseModel):
    shipment_id: uuid.UUID
    quote_deadline_hours: int = Field(default=24, ge=1, le=24 * 14)
    notes: str | None = Field(default=None, max_length=2000)


class OfferIn(BaseModel):
    amount: Decimal = Field(gt=0, le=Decimal("100000000"))
    vehicle_category: str
    estimated_pickup_at: datetime | None = None
    estimated_delivery_at: datetime | None = None
    valid_hours: int | None = Field(default=None, ge=1, le=24 * 14)
    notes: str | None = Field(default=None, max_length=2000)


class CounterIn(BaseModel):
    counter_amount: Decimal = Field(gt=0)
    message: str | None = Field(default=None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class OfferEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    amount: Decimal | None
    message: str | None
    actor_org_id: uuid.UUID
    created_at: datetime


class OfferOut(BaseModel):
    id: uuid.UUID
    freight_request_id: uuid.UUID
    carrier_org_id: uuid.UUID
    carrier_name: str
    carrier_rating: Decimal | None = None
    carrier_completed_shipments: int = 0
    amount: Decimal
    currency: str
    vehicle_category: str
    estimated_pickup_at: datetime | None
    estimated_delivery_at: datetime | None
    valid_until: datetime
    notes: str | None
    status: str
    counter_amount: Decimal | None
    revision: int
    created_at: datetime
    updated_at: datetime
    history: list[OfferEventOut] = []
    is_lowest: bool = False


class FreightRequestOut(BaseModel):
    id: uuid.UUID
    shipment_id: uuid.UUID
    shipper_org_id: uuid.UUID
    shipper_name: str | None = None
    status: str
    published_at: datetime
    quote_deadline: datetime
    budget_amount: Decimal | None
    currency: str
    notes: str | None
    eligible_carrier_count: int
    offer_count: int = 0
    lowest_offer: Decimal | None = None
    my_offer: OfferOut | None = None
    is_eligible: bool | None = None
    shipment: dict[str, Any]
    offers: list[OfferOut] | None = None
    booking_id: uuid.UUID | None = None


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    reference: str
    freight_request_id: uuid.UUID | None
    offer_id: uuid.UUID | None
    shipment_id: uuid.UUID
    shipper_org_id: uuid.UUID
    carrier_org_id: uuid.UUID
    source: str
    agreed_amount: Decimal
    currency: str
    status: str
    created_at: datetime


class AcceptOut(BaseModel):
    booking: BookingOut
    shipment_id: uuid.UUID
    shipment_status: str
    rejected_offer_ids: list[uuid.UUID]


class RatingIn(BaseModel):
    score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)
