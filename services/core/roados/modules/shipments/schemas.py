from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from roados.platform.geo import LatLon

VehicleCategory = Literal["PICKUP", "SMALL_TRUCK", "MEDIUM_TRUCK", "HEAVY_TRUCK", "FLATBED", "CONTAINER_CARRIER",
                          "REFRIGERATED", "TANKER", "SPECIALIZED"]
CargoCategory = Literal["GENERAL", "FMCG", "TEXTILES", "ELECTRONICS", "CONSTRUCTION", "AGRICULTURE", "FROZEN_FOOD",
                        "PHARMACEUTICALS", "CHEMICALS", "PETROLEUM", "AUTOMOTIVE", "MACHINERY", "CONTAINERIZED", "OTHER"]


class StopIn(BaseModel):
    address: str = Field(min_length=3, max_length=255)
    city: str = Field(min_length=2, max_length=80)
    location: LatLon | None = None  # defaults to the known city centre
    contact_name: str | None = Field(default=None, max_length=120)
    contact_phone: str | None = Field(default=None, max_length=32)


class ItemIn(BaseModel):
    description: str = Field(min_length=1, max_length=255)
    quantity: int = Field(default=1, ge=1, le=100000)
    weight_kg: Decimal | None = Field(default=None, gt=0)
    volume_m3: Decimal | None = Field(default=None, gt=0)
    packaging: str | None = None


class ShipmentCreate(BaseModel):
    pickup: StopIn
    delivery: StopIn
    pickup_window_start: datetime | None = None
    pickup_window_end: datetime | None = None
    delivery_deadline: datetime | None = None
    cargo_category: CargoCategory
    cargo_description: str = Field(min_length=3, max_length=2000)
    weight_kg: Decimal = Field(gt=0, le=Decimal("60000"))
    volume_m3: Decimal | None = Field(default=None, gt=0, le=Decimal("200"))
    package_count: int | None = Field(default=None, ge=1)
    vehicle_category_required: VehicleCategory
    loading_requirements: str | None = Field(default=None, max_length=1000)
    special_instructions: str | None = Field(default=None, max_length=2000)
    required_documents: list[str] = []
    hazardous: bool = False
    temperature_controlled: bool = False
    budget_amount: Decimal | None = Field(default=None, gt=0)
    currency: Literal["PKR", "USD", "AED"] = "PKR"
    recipient_name: str | None = Field(default=None, max_length=120)
    recipient_phone: str | None = Field(default=None, max_length=32)
    recipient_email: EmailStr | None = None
    items: list[ItemIn] = []
    # Carrier direct booking (no marketplace): carrier creates the shipment for one of its CRM customers.
    customer_id: uuid.UUID | None = None
    agreed_price: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _windows(self) -> ShipmentCreate:
        if self.pickup_window_start and self.pickup_window_end and self.pickup_window_end < self.pickup_window_start:
            raise ValueError("pickup_window_end must be after pickup_window_start")
        if self.delivery_deadline and self.pickup_window_start and self.delivery_deadline <= self.pickup_window_start:
            raise ValueError("delivery_deadline must be after the pickup window")
        if self.temperature_controlled and self.vehicle_category_required not in ("REFRIGERATED", "SPECIALIZED"):
            raise ValueError("Temperature-controlled cargo requires a REFRIGERATED (or SPECIALIZED) vehicle")
        return self


class ShipmentUpdate(BaseModel):
    """Only allowed while DRAFT."""

    pickup_window_start: datetime | None = None
    pickup_window_end: datetime | None = None
    delivery_deadline: datetime | None = None
    cargo_description: str | None = Field(default=None, min_length=3, max_length=2000)
    weight_kg: Decimal | None = Field(default=None, gt=0, le=Decimal("60000"))
    volume_m3: Decimal | None = Field(default=None, gt=0)
    package_count: int | None = Field(default=None, ge=1)
    loading_requirements: str | None = None
    special_instructions: str | None = None
    budget_amount: Decimal | None = Field(default=None, gt=0)
    recipient_name: str | None = None
    recipient_phone: str | None = None
    recipient_email: EmailStr | None = None


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    description: str
    quantity: int
    weight_kg: Decimal | None
    volume_m3: Decimal | None
    packaging: str | None


class ShipmentOut(BaseModel):
    id: uuid.UUID
    reference: str
    status: str
    shipper_org_id: uuid.UUID
    shipper_name: str | None = None
    carrier_org_id: uuid.UUID | None
    carrier_name: str | None = None
    customer_id: uuid.UUID | None
    pickup_address: str
    pickup_city: str
    pickup_location: LatLon
    pickup_contact_name: str | None
    pickup_contact_phone: str | None
    pickup_window_start: datetime | None
    pickup_window_end: datetime | None
    delivery_address: str
    delivery_city: str
    delivery_location: LatLon
    delivery_contact_name: str | None
    delivery_contact_phone: str | None
    delivery_deadline: datetime | None
    cargo_category: str
    cargo_description: str
    weight_kg: Decimal
    volume_m3: Decimal | None
    package_count: int | None
    vehicle_category_required: str
    loading_requirements: str | None
    special_instructions: str | None
    required_documents: list[str]
    hazardous: bool
    temperature_controlled: bool
    budget_amount: Decimal | None
    agreed_price: Decimal | None
    currency: str
    route_distance_km: Decimal | None
    recipient_name: str | None
    recipient_phone: str | None
    recipient_email: str | None
    tracking_url: str | None = None
    booked_at: datetime | None
    picked_up_at: datetime | None
    delivered_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    created_at: datetime
    updated_at: datetime
    items: list[ItemOut]
    freight_request_id: uuid.UUID | None = None
    active_trip_id: uuid.UUID | None = None
    allowed_actions: list[str] = []


class ShipmentEventOut(BaseModel):
    id: uuid.UUID
    kind: str
    from_status: str | None
    to_status: str | None
    title: str
    note: str | None
    actor_org_id: uuid.UUID | None
    location: LatLon | None
    data: dict[str, Any] | None
    occurred_at: datetime


class TransitionIn(BaseModel):
    to_status: str
    note: str | None = Field(default=None, max_length=1000)
    location: LatLon | None = None


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    doc_type: str
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    org_id: uuid.UUID
    created_at: datetime


class PodOut(BaseModel):
    id: uuid.UUID
    received_by_name: str
    notes: str | None
    document_ids: list[str]
    delivered_at: datetime
    location: LatLon | None
    status: str
    reviewed_at: datetime | None
    review_note: str | None


class PodReview(BaseModel):
    accept: bool
    note: str | None = Field(default=None, max_length=1000)


class ChargeIn(BaseModel):
    charge_type: Literal["DETENTION", "LOADING", "UNLOADING", "TOLL", "WAITING", "ROADSIDE_PASS_THROUGH", "OTHER"]
    description: str = Field(min_length=3, max_length=255)
    amount: Decimal = Field(gt=0, le=Decimal("10000000"))


class ChargeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    charge_type: str
    description: str
    amount: Decimal
    currency: str
    status: str
    created_at: datetime
    decided_at: datetime | None


class ChargeDecision(BaseModel):
    approve: bool


class DisputeIn(BaseModel):
    category: Literal["DAMAGE", "SHORTAGE", "LATE_DELIVERY", "BILLING", "OTHER"]
    description: str = Field(min_length=10, max_length=4000)


class DisputeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    shipment_id: uuid.UUID
    raised_by_org_id: uuid.UUID
    category: str
    description: str
    status: str
    previous_shipment_status: str
    resolution: str | None
    resolved_at: datetime | None
    created_at: datetime


class DisputeResolve(BaseModel):
    outcome: Literal["UPHELD", "REJECTED"]
    resolution: str = Field(min_length=5, max_length=4000)
    restore_status: Literal["DELIVERED", "POD_PENDING_REVIEW", "COMPLETED", "CANCELLED"] | None = None


class PublicTracking(BaseModel):
    reference: str
    status: str
    status_label: str
    pickup_city: str
    delivery_city: str
    delivery_deadline: datetime | None
    eta_at: datetime | None
    eta_basis: str | None
    last_position: LatLon | None
    last_position_at: datetime | None
    position_source: str | None
    carrier_name: str | None
    timeline: list[dict[str, Any]]
    can_confirm_delivery: bool


class RecipientProblem(BaseModel):
    description: str = Field(min_length=5, max_length=2000)
    name: str | None = Field(default=None, max_length=120)


class RecipientConfirm(BaseModel):
    received_by_name: str = Field(min_length=2, max_length=120)
