"""Shipment aggregate: creation, the lifecycle state machine, timeline, documents, POD, charges, disputes and the
recipient's public tracking view."""
from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import UploadFile
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.db import next_reference
from roados.modules.organizations.models import Organization
from roados.modules.shipments.models import (
    Dispute,
    ProofOfDelivery,
    Shipment,
    ShipmentCharge,
    ShipmentDocument,
    ShipmentEvent,
    ShipmentItem,
)
from roados.modules.shipments.schemas import ChargeIn, DisputeIn, ShipmentCreate, ShipmentUpdate
from roados.modules.shipments.state import (
    ADMIN,
    CARGO_ON_BOARD,
    CARRIER,
    PRE_BOOKING,
    RECIPIENT_VISIBLE,
    SHIPPER,
    SYSTEM,
    TERMINAL,
    TRANSITIONS,
    S,
    can_transition,
)
from roados.platform import metrics, storage
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, InvalidTransition, NotFound, PermissionDenied, ValidationFailed
from roados.platform.events import emit
from roados.platform.geo import point, to_latlon
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit

DOC_TYPES = {"BILL_OF_LADING", "PACKING_LIST", "COMMERCIAL_INVOICE", "PERMIT", "PICKUP_PHOTO", "DELIVERY_PHOTO",
             "WEIGHT_SLIP", "OTHER"}


def _now() -> datetime:
    return datetime.now(UTC)


def _resolve_location(stop: Any) -> tuple[float, float]:
    if stop.location:
        return stop.location.lat, stop.location.lon
    from roados.modules.routing.service import city_center

    c = city_center(stop.city)
    if c is None:
        raise ValidationFailed(f"Unknown city '{stop.city}': provide exact coordinates", code="UNKNOWN_CITY")
    return c


# ------------------------------------------------------------------------------------------- visibility
def get(db: Session, shipment_id: uuid.UUID, *, lock: bool = False) -> Shipment:
    q = select(Shipment).where(Shipment.id == shipment_id)
    if lock:
        q = q.with_for_update()
    s = db.execute(q).scalar_one_or_none()
    if s is None:
        raise NotFound("Shipment not found")
    return s


def party_of(p: Principal, s: Shipment) -> str | None:
    if p.is_platform_admin:
        return ADMIN
    if p.org_id == s.shipper_org_id:
        return SHIPPER
    if s.carrier_org_id and p.org_id == s.carrier_org_id:
        return CARRIER
    return None


def get_visible(db: Session, p: Principal, shipment_id: uuid.UUID, *, lock: bool = False) -> Shipment:
    """404 (not 403) for shipments of other tenants, so existence is not revealed."""
    s = get(db, shipment_id, lock=lock)
    if party_of(p, s) is None:
        raise NotFound("Shipment not found")
    return s


def list_shipments(db: Session, p: Principal, *, status: list[str] | None, q: str | None, role: str | None,
                   limit: int, offset: int) -> tuple[list[Shipment], int]:
    from sqlalchemy import func

    p.require(P.SHIPMENTS_READ)
    stmt = select(Shipment)
    if not p.is_platform_admin:
        org = p.require_org()
        if role == "shipper":
            stmt = stmt.where(Shipment.shipper_org_id == org)
        elif role == "carrier":
            stmt = stmt.where(Shipment.carrier_org_id == org)
        else:
            stmt = stmt.where(or_(Shipment.shipper_org_id == org, Shipment.carrier_org_id == org))
    if status:
        stmt = stmt.where(Shipment.status.in_(status))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Shipment.reference.ilike(like), Shipment.pickup_city.ilike(like),
                              Shipment.delivery_city.ilike(like), Shipment.cargo_description.ilike(like)))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Shipment.created_at.desc()).limit(limit).offset(offset)).scalars().all()
    return list(rows), int(total)


# --------------------------------------------------------------------------------------------- creation
def create(db: Session, p: Principal, req: ShipmentCreate) -> Shipment:
    p.require(P.SHIPMENTS_CREATE)
    org_id = p.require_active_org(OrgType.SHIPPER, OrgType.CARRIER)
    pick = _resolve_location(req.pickup)
    drop = _resolve_location(req.delivery)
    if pick == drop:
        raise ValidationFailed("Pickup and delivery locations must differ")
    shipper_org_id, carrier_org_id, customer_id = org_id, None, None
    if p.org_type == OrgType.CARRIER:
        if not req.customer_id:
            raise ValidationFailed("Carriers create shipments for a customer: customer_id is required",
                                   code="CUSTOMER_REQUIRED")
        from roados.modules.customers import service as customers

        cust = customers.get_owned(db, p, req.customer_id)
        if cust.status != "ACTIVE":
            raise Conflict("Customer account is not active", code="CUSTOMER_INACTIVE")
        shipper_org_id = cust.linked_org_id or org_id
        carrier_org_id, customer_id = org_id, cust.id
    year = _now().year
    s = Shipment(
        reference=f"RS-{year}-{next_reference(db, f'shipment:{year}'):06d}",
        shipper_org_id=shipper_org_id, carrier_org_id=None, customer_id=customer_id, created_by=p.user_id,
        status=S.DRAFT.value,
        pickup_address=req.pickup.address, pickup_city=req.pickup.city, pickup_location=point(*pick),
        pickup_contact_name=req.pickup.contact_name, pickup_contact_phone=req.pickup.contact_phone,
        pickup_window_start=req.pickup_window_start, pickup_window_end=req.pickup_window_end,
        delivery_address=req.delivery.address, delivery_city=req.delivery.city, delivery_location=point(*drop),
        delivery_contact_name=req.delivery.contact_name, delivery_contact_phone=req.delivery.contact_phone,
        delivery_deadline=req.delivery_deadline,
        cargo_category=req.cargo_category, cargo_description=req.cargo_description, weight_kg=req.weight_kg,
        volume_m3=req.volume_m3, package_count=req.package_count,
        vehicle_category_required=req.vehicle_category_required, loading_requirements=req.loading_requirements,
        special_instructions=req.special_instructions, required_documents=req.required_documents,
        hazardous=req.hazardous, temperature_controlled=req.temperature_controlled,
        budget_amount=req.budget_amount, currency=req.currency,
        recipient_name=req.recipient_name, recipient_phone=req.recipient_phone,
        recipient_email=str(req.recipient_email) if req.recipient_email else None,
        tracking_token=secrets.token_urlsafe(24),
    )
    s.items = [ShipmentItem(**i.model_dump()) for i in req.items]
    try:
        from roados.modules.routing.service import primary_route

        s.route_distance_km = Decimal(primary_route(*pick, *drop).distance_m / 1000).quantize(Decimal("0.1"))
    except Exception:  # noqa: BLE001 - distance is informative only
        s.route_distance_km = None
    db.add(s)
    db.flush()
    _event(db, s, "STATUS", None, S.DRAFT, "Shipment created", p=p)
    audit(db, p, "shipment.created", "shipment", s.id, {"reference": s.reference})
    if carrier_org_id:
        price = req.agreed_price
        if price is None:
            from roados.modules.customers import service as customers

            price = customers.contract_price(db, customer_id, s.vehicle_category_required, s.route_distance_km)  # type: ignore[arg-type]
        if price is None:
            raise ValidationFailed("agreed_price is required (no active contract rate for this customer)",
                                   code="PRICE_REQUIRED")
        book(db, s, carrier_org_id=carrier_org_id, price=price, source="DIRECT", p=p)
    return s


def update_draft(db: Session, p: Principal, shipment_id: uuid.UUID, req: ShipmentUpdate) -> Shipment:
    p.require(P.SHIPMENTS_CREATE)
    s = get_visible(db, p, shipment_id, lock=True)
    if party_of(p, s) != SHIPPER:
        raise PermissionDenied("Only the shipper can edit the shipment")
    if s.status != S.DRAFT:
        raise Conflict("Shipments can only be edited while DRAFT", code="SHIPMENT_NOT_EDITABLE")
    changes = req.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(s, k, str(v) if k == "recipient_email" and v else v)
    _event(db, s, "NOTE", None, None, "Shipment details updated", p=p, data={"fields": sorted(changes)})
    audit(db, p, "shipment.updated", "shipment", s.id, changes)
    return s


# ------------------------------------------------------------------------------------------- transitions
_TITLES = {
    S.REQUESTED: "Published to the freight marketplace", S.QUOTATION_PENDING: "Quotations received",
    S.OFFER_ACCEPTED: "Quotation accepted", S.BOOKED: "Booking confirmed", S.AWAITING_ASSIGNMENT: "Awaiting dispatch",
    S.ASSIGNED: "Vehicle and driver assigned", S.DRIVER_ACCEPTED: "Driver accepted the job",
    S.READY_FOR_PICKUP: "Vehicle en route to pickup", S.ARRIVED_AT_PICKUP: "Arrived at pickup",
    S.LOADING: "Loading started", S.PICKED_UP: "Cargo picked up", S.IN_TRANSIT: "In transit",
    S.DELAYED: "Shipment delayed", S.INCIDENT_REPORTED: "Incident reported",
    S.ARRIVED_AT_DESTINATION: "Arrived at destination", S.UNLOADING: "Unloading started",
    S.DELIVERED: "Delivered", S.POD_PENDING_REVIEW: "Proof of delivery uploaded", S.COMPLETED: "Completed",
    S.CANCELLED: "Cancelled", S.DISPUTED: "Dispute opened",
}


def _event(db: Session, s: Shipment, kind: str, frm: str | None, to: str | None, title: str, *,
           p: Principal | None = None, note: str | None = None, lat: float | None = None, lon: float | None = None,
           data: dict | None = None, visible: bool | None = None) -> None:
    db.add(ShipmentEvent(
        shipment_id=s.id, kind=kind, from_status=frm, to_status=to, title=title, note=note,
        actor_user_id=p.user_id if p else None, actor_org_id=p.org_id if p else None,
        location=point(lat, lon) if lat is not None and lon is not None else None, data=data,
        visible_to_recipient=visible if visible is not None else (to is not None and S(to) in RECIPIENT_VISIBLE),
        occurred_at=_now(),
    ))


def transition(db: Session, s: Shipment, to: S | str, *, actor: str, p: Principal | None = None,
               note: str | None = None, lat: float | None = None, lon: float | None = None,
               data: dict | None = None, trip_id: uuid.UUID | None = None) -> Shipment:
    to = S(to)
    frm = S(s.status)
    if not can_transition(frm, to, actor):
        metrics.SHIPMENT_FAILURES.labels("invalid_transition").inc()
        allowed = sorted(t.value for t, actors in TRANSITIONS.get(frm, {}).items() if actor in actors)
        raise InvalidTransition(f"Shipment {s.reference} cannot move from {frm} to {to}",
                                details={"from": frm.value, "to": to.value, "allowed": allowed})
    if to == S.INCIDENT_REPORTED:
        s.status_before_exception = frm.value
    s.status = to.value
    now = _now()
    if to == S.BOOKED:
        s.booked_at = now
    elif to == S.PICKED_UP:
        s.picked_up_at = now
    elif to == S.DELIVERED:
        s.delivered_at = s.delivered_at or now
    elif to == S.COMPLETED:
        s.completed_at = now
    elif to == S.CANCELLED:
        s.cancelled_at = now
    _event(db, s, "STATUS", frm.value, to.value, _TITLES.get(to, to.value), p=p, note=note, lat=lat, lon=lon, data=data)
    metrics.SHIPMENT_TRANSITIONS.labels(to.value).inc()
    emit(db, "ShipmentStatusChanged", {"shipment_id": s.id, "reference": s.reference, "from_status": frm.value,
                                       "to_status": to.value, "shipper_org_id": s.shipper_org_id,
                                       "carrier_org_id": s.carrier_org_id},
         aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.shipper_org_id)
    base = {"shipment_id": s.id, "shipper_org_id": s.shipper_org_id, "carrier_org_id": s.carrier_org_id}
    if to == S.PICKED_UP:
        emit(db, "PickupCompleted", {**base, "trip_id": trip_id}, aggregate_type="shipment", aggregate_id=s.id,
             tenant_id=s.carrier_org_id)
    elif to == S.DELIVERED:
        emit(db, "DeliveryCompleted", {**base, "trip_id": trip_id}, aggregate_type="shipment", aggregate_id=s.id,
             tenant_id=s.carrier_org_id)
    elif to == S.COMPLETED:
        emit(db, "ShipmentCompleted", {**base, "reference": s.reference, "customer_id": s.customer_id,
                                       "agreed_price": s.agreed_price or Decimal("0"), "currency": s.currency},
             aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.carrier_org_id)
    return s


def book(db: Session, s: Shipment, *, carrier_org_id: uuid.UUID, price: Decimal, source: str,
         p: Principal | None) -> Shipment:
    """Called by the freight marketplace (offer accepted) or for carrier direct bookings."""
    if s.status not in (S.DRAFT, S.OFFER_ACCEPTED):
        raise InvalidTransition(f"Shipment {s.reference} cannot be booked from {s.status}")
    s.carrier_org_id = carrier_org_id
    s.agreed_price = price
    transition(db, s, S.BOOKED, actor=SYSTEM, p=p, data={"source": source, "agreed_price": str(price)})
    emit(db, "ShipmentBooked", {"shipment_id": s.id, "reference": s.reference, "carrier_org_id": carrier_org_id,
                                "shipper_org_id": s.shipper_org_id, "agreed_price": price, "source": source},
         aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.shipper_org_id)
    transition(db, s, S.AWAITING_ASSIGNMENT, actor=SYSTEM, p=p)
    return s


def resume_after_incident(db: Session, s: Shipment, *, note: str | None = None) -> None:
    if s.status != S.INCIDENT_REPORTED:
        return
    target = S(s.status_before_exception or S.IN_TRANSIT)
    if target == S.DELAYED:
        target = S.IN_TRANSIT
    transition(db, s, target, actor=SYSTEM, note=note or "Incident resolved; journey resumed")
    s.status_before_exception = None


def operate(db: Session, p: Principal, shipment_id: uuid.UUID, to: str, note: str | None,
            lat: float | None, lon: float | None) -> Shipment:
    """Carrier operations staff move a shipment through pickup/transit/delivery milestones (drivers use trips)."""
    p.require(P.SHIPMENTS_OPERATE)
    s = get_visible(db, p, shipment_id, lock=True)
    if party_of(p, s) not in (CARRIER, ADMIN):
        raise PermissionDenied("Only the assigned carrier can update operational status")
    trip_id = None
    from roados.modules.dispatch import service as dispatch

    trip = dispatch.active_trip_for_shipment(db, s.id)
    if trip is not None:
        trip_id = trip.id
    transition(db, s, to, actor=CARRIER, p=p, note=note, lat=lat, lon=lon, trip_id=trip_id)
    if trip is not None:
        dispatch.on_shipment_milestone(db, trip, S(to))
    return s


def cancel(db: Session, p: Principal, shipment_id: uuid.UUID, reason: str) -> Shipment:
    p.require(P.SHIPMENTS_CANCEL)
    s = get_visible(db, p, shipment_id, lock=True)
    party = party_of(p, s)
    if S(s.status) in CARGO_ON_BOARD or S(s.status) in TERMINAL:
        raise InvalidTransition("Shipments cannot be cancelled once cargo is on board or the shipment is closed",
                                code="CANCELLATION_NOT_ALLOWED")
    actor = SHIPPER if party == SHIPPER else CARRIER if party == CARRIER else ADMIN
    if actor == ADMIN:
        actor = SHIPPER
    if actor == CARRIER and S(s.status) in PRE_BOOKING:
        raise PermissionDenied("Carrier cannot cancel a shipment it has not booked")
    s.cancellation_reason = reason
    transition(db, s, S.CANCELLED, actor=actor, p=p, note=reason)
    emit(db, "ShipmentCancelled", {"shipment_id": s.id, "reference": s.reference, "shipper_org_id": s.shipper_org_id,
                                   "carrier_org_id": s.carrier_org_id, "reason": reason},
         aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.shipper_org_id)
    from roados.modules.freight import service as freight

    freight.on_shipment_cancelled(db, s)
    audit(db, p, "shipment.cancelled", "shipment", s.id, {"reason": reason})
    return s


def allowed_actions(p: Principal, s: Shipment) -> list[str]:
    party = party_of(p, s)
    actor = {SHIPPER: SHIPPER, CARRIER: CARRIER, ADMIN: ADMIN}.get(party or "", None)
    if actor is None:
        return []
    acts = [f"transition:{t.value}" for t, actors in TRANSITIONS.get(S(s.status), {}).items()
            if actor in actors and t not in (S.CANCELLED, S.DISPUTED)]
    if S(s.status) not in CARGO_ON_BOARD and S(s.status) not in TERMINAL and s.status != S.DISPUTED:
        if p.has(P.SHIPMENTS_CANCEL) and not (actor == CARRIER and S(s.status) in PRE_BOOKING):
            acts.append("cancel")
    if s.status == S.DRAFT and actor == SHIPPER:
        acts += ["edit", "publish"]
    if s.status in (S.DELIVERED, S.POD_PENDING_REVIEW, S.COMPLETED) and p.has(P.DISPUTES_RAISE):
        acts.append("dispute")
    if s.status == S.POD_PENDING_REVIEW and actor == SHIPPER:
        acts.append("review_pod")
    if s.status == S.DELIVERED and actor == CARRIER:
        acts.append("upload_pod")
    return acts


# ------------------------------------------------------------------------------------------- timeline
def timeline(db: Session, p: Principal, shipment_id: uuid.UUID) -> list[ShipmentEvent]:
    s = get_visible(db, p, shipment_id)
    return list(db.execute(select(ShipmentEvent).where(ShipmentEvent.shipment_id == s.id)
                           .order_by(ShipmentEvent.occurred_at, ShipmentEvent.id)).scalars())


def add_timeline_entry(db: Session, shipment_id: uuid.UUID, kind: str, title: str, *, note: str | None = None,
                       lat: float | None = None, lon: float | None = None, data: dict | None = None,
                       visible: bool = False) -> None:
    """Used by other modules (tracking exceptions, roadside, billing) to append to the timeline."""
    s = get(db, shipment_id)
    _event(db, s, kind, None, None, title, note=note, lat=lat, lon=lon, data=data, visible=visible)


# ------------------------------------------------------------------------------------------- documents
def upload_document(db: Session, p: Principal, shipment_id: uuid.UUID, doc_type: str, file: UploadFile) -> ShipmentDocument:
    s = get_visible(db, p, shipment_id)
    if doc_type not in DOC_TYPES:
        raise ValidationFailed(f"doc_type must be one of {sorted(DOC_TYPES)}")
    if not (p.has(P.SHIPMENTS_CREATE) or p.has(P.SHIPMENTS_OPERATE) or p.has(P.POD_UPLOAD)):
        raise PermissionDenied("Not allowed to upload documents")
    stored = storage.store(file, org_id=p.org_id, area=f"shipments/{s.id}")  # type: ignore[arg-type]
    doc = ShipmentDocument(shipment_id=s.id, org_id=p.org_id, uploaded_by=p.user_id, doc_type=doc_type,  # type: ignore[arg-type]
                           file_key=stored.key, file_name=stored.file_name, content_type=stored.content_type,
                           size_bytes=stored.size_bytes, sha256=stored.sha256)
    db.add(doc)
    db.flush()
    _event(db, s, "DOCUMENT", None, None, f"Document uploaded: {doc_type.replace('_', ' ').title()}", p=p,
           data={"document_id": str(doc.id), "file_name": doc.file_name})
    audit(db, p, "shipment.document_uploaded", "shipment_document", doc.id, {"shipment_id": str(s.id)})
    return doc


def upload_document_as_driver(db: Session, p: Principal, s: Shipment, doc_type: str, file: UploadFile) -> ShipmentDocument:
    stored = storage.store(file, org_id=p.org_id, area=f"shipments/{s.id}")  # type: ignore[arg-type]
    doc = ShipmentDocument(shipment_id=s.id, org_id=p.org_id, uploaded_by=p.user_id, doc_type=doc_type,  # type: ignore[arg-type]
                           file_key=stored.key, file_name=stored.file_name, content_type=stored.content_type,
                           size_bytes=stored.size_bytes, sha256=stored.sha256)
    db.add(doc)
    db.flush()
    _event(db, s, "DOCUMENT", None, None, f"Driver uploaded {doc_type.replace('_', ' ').lower()}", p=p,
           data={"document_id": str(doc.id)})
    return doc


def list_documents(db: Session, p: Principal, shipment_id: uuid.UUID) -> list[ShipmentDocument]:
    s = get_visible(db, p, shipment_id)
    return list(db.execute(select(ShipmentDocument).where(ShipmentDocument.shipment_id == s.id)
                           .order_by(ShipmentDocument.created_at)).scalars())


def document_url(db: Session, p: Principal, shipment_id: uuid.UUID, doc_id: uuid.UUID) -> str:
    s = get_visible(db, p, shipment_id)
    doc = db.get(ShipmentDocument, doc_id)
    if doc is None or doc.shipment_id != s.id:
        raise NotFound("Document not found")
    return storage.presigned_url(doc.file_key, doc.file_name)


# ---------------------------------------------------------------------------------------------- POD
def submit_pod(db: Session, p: Principal | None, s: Shipment, *, received_by: str, notes: str | None,
               document_ids: list[uuid.UUID], lat: float | None, lon: float | None) -> ProofOfDelivery:
    if s.status != S.DELIVERED:
        raise InvalidTransition("Proof of delivery can be submitted once the shipment is DELIVERED")
    for d in document_ids:
        doc = db.get(ShipmentDocument, d)
        if doc is None or doc.shipment_id != s.id:
            raise ValidationFailed("POD documents must belong to this shipment")
    pod = db.execute(select(ProofOfDelivery).where(ProofOfDelivery.shipment_id == s.id)).scalar_one_or_none()
    if pod is None:
        pod = ProofOfDelivery(shipment_id=s.id, received_by_name=received_by, delivered_at=s.delivered_at or _now())
        db.add(pod)
    pod.received_by_name, pod.notes, pod.document_ids = received_by, notes, [str(d) for d in document_ids]
    pod.location = point(lat, lon) if lat is not None and lon is not None else None
    pod.uploaded_by = p.user_id if p else None
    pod.status, pod.reviewed_at, pod.review_note = "PENDING_REVIEW", None, None
    db.flush()
    transition(db, s, S.POD_PENDING_REVIEW, actor=CARRIER, p=p, note=f"Received by {received_by}", lat=lat, lon=lon)
    emit(db, "ProofOfDeliveryUploaded", {"shipment_id": s.id, "pod_id": pod.id, "shipper_org_id": s.shipper_org_id,
                                         "carrier_org_id": s.carrier_org_id},
         aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.shipper_org_id)
    return pod


def carrier_submit_pod(db: Session, p: Principal, shipment_id: uuid.UUID, received_by: str, notes: str | None,
                       document_ids: list[uuid.UUID]) -> ProofOfDelivery:
    p.require(P.POD_UPLOAD)
    s = get_visible(db, p, shipment_id, lock=True)
    if party_of(p, s) != CARRIER:
        raise PermissionDenied("Only the carrier submits proof of delivery")
    return submit_pod(db, p, s, received_by=received_by, notes=notes, document_ids=document_ids, lat=None, lon=None)


def get_pod(db: Session, p: Principal, shipment_id: uuid.UUID) -> ProofOfDelivery:
    s = get_visible(db, p, shipment_id)
    pod = db.execute(select(ProofOfDelivery).where(ProofOfDelivery.shipment_id == s.id)).scalar_one_or_none()
    if pod is None:
        raise NotFound("No proof of delivery yet")
    return pod


def review_pod(db: Session, p: Principal, shipment_id: uuid.UUID, accept: bool, note: str | None) -> Shipment:
    p.require(P.POD_REVIEW)
    s = get_visible(db, p, shipment_id, lock=True)
    if party_of(p, s) not in (SHIPPER, ADMIN):
        raise PermissionDenied("Only the shipper reviews proof of delivery")
    pod = get_pod(db, p, shipment_id)
    if pod.status != "PENDING_REVIEW":
        raise Conflict("Proof of delivery is not awaiting review")
    pod.status, pod.reviewed_by, pod.reviewed_at, pod.review_note = (
        "ACCEPTED" if accept else "REJECTED", p.user_id, _now(), note)
    if accept:
        transition(db, s, S.COMPLETED, actor=SHIPPER, p=p, note=note or "Proof of delivery accepted")
    else:
        if not note:
            raise ValidationFailed("Explain why the proof of delivery is rejected")
        transition(db, s, S.DELIVERED, actor=SHIPPER, p=p, note=f"POD rejected: {note}")
    audit(db, p, "shipment.pod_reviewed", "shipment", s.id, {"accepted": accept, "note": note})
    return s


# ------------------------------------------------------------------------------------------- charges
def propose_charge(db: Session, p: Principal, shipment_id: uuid.UUID, req: ChargeIn) -> ShipmentCharge:
    p.require(P.SHIPMENTS_OPERATE)
    s = get_visible(db, p, shipment_id)
    if party_of(p, s) != CARRIER:
        raise PermissionDenied("Only the carrier proposes additional charges")
    if s.status in (S.COMPLETED, S.CANCELLED):
        raise Conflict("Charges cannot be added to a closed shipment")
    c = ShipmentCharge(shipment_id=s.id, carrier_org_id=s.carrier_org_id, charge_type=req.charge_type,  # type: ignore[arg-type]
                       description=req.description, amount=req.amount, currency=s.currency, proposed_by=p.user_id)
    db.add(c)
    db.flush()
    _event(db, s, "BILLING", None, None, f"Additional charge proposed: {req.charge_type}", p=p,
           data={"amount": str(req.amount), "charge_id": str(c.id)})
    audit(db, p, "shipment.charge_proposed", "shipment_charge", c.id, req.model_dump())
    return c


def decide_charge(db: Session, p: Principal, shipment_id: uuid.UUID, charge_id: uuid.UUID, approve: bool) -> ShipmentCharge:
    p.require(P.SHIPMENTS_CREATE)
    s = get_visible(db, p, shipment_id)
    if party_of(p, s) != SHIPPER:
        raise PermissionDenied("Only the shipper approves additional charges")
    c = db.get(ShipmentCharge, charge_id)
    if c is None or c.shipment_id != s.id:
        raise NotFound("Charge not found")
    if c.status != "PROPOSED":
        raise Conflict("Charge already decided")
    c.status, c.decided_by, c.decided_at = ("APPROVED" if approve else "REJECTED"), p.user_id, _now()
    _event(db, s, "BILLING", None, None, f"Additional charge {c.status.lower()}", p=p, data={"charge_id": str(c.id)})
    audit(db, p, "shipment.charge_decided", "shipment_charge", c.id, {"approved": approve})
    return c


def list_charges(db: Session, p: Principal, shipment_id: uuid.UUID) -> list[ShipmentCharge]:
    s = get_visible(db, p, shipment_id)
    return list(db.execute(select(ShipmentCharge).where(ShipmentCharge.shipment_id == s.id)
                           .order_by(ShipmentCharge.created_at)).scalars())


def approved_charges(db: Session, shipment_id: uuid.UUID) -> list[ShipmentCharge]:
    return list(db.execute(select(ShipmentCharge).where(ShipmentCharge.shipment_id == shipment_id,
                                                        ShipmentCharge.status == "APPROVED")).scalars())


# ------------------------------------------------------------------------------------------- disputes
def open_dispute(db: Session, p: Principal, shipment_id: uuid.UUID, req: DisputeIn) -> Dispute:
    p.require(P.DISPUTES_RAISE)
    s = get_visible(db, p, shipment_id, lock=True)
    party = party_of(p, s)
    if party not in (SHIPPER, CARRIER):
        raise PermissionDenied("Only shipment parties can raise disputes")
    d = Dispute(shipment_id=s.id, raised_by_org_id=p.org_id, raised_by_user_id=p.user_id, category=req.category,  # type: ignore[arg-type]
                description=req.description, previous_shipment_status=s.status)
    db.add(d)
    db.flush()
    transition(db, s, S.DISPUTED, actor=party, p=p, note=f"{req.category}: {req.description[:200]}")
    emit(db, "DisputeOpened", {"dispute_id": d.id, "shipment_id": s.id, "raised_by_org_id": p.org_id,
                               "category": req.category},
         aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.shipper_org_id)
    audit(db, p, "dispute.opened", "dispute", d.id, req.model_dump())
    return d


def list_disputes(db: Session, p: Principal, status: str | None) -> list[Dispute]:
    q = select(Dispute).join(Shipment, Shipment.id == Dispute.shipment_id)
    if not p.is_platform_admin:
        org = p.require_org()
        q = q.where(or_(Shipment.shipper_org_id == org, Shipment.carrier_org_id == org))
    if status:
        q = q.where(Dispute.status == status)
    return list(db.execute(q.order_by(Dispute.created_at.desc()).limit(200)).scalars())


def resolve_dispute(db: Session, p: Principal, dispute_id: uuid.UUID, outcome: str, resolution: str,
                    restore_status: str | None) -> Dispute:
    p.require(P.PLATFORM_ADMIN)
    d = db.get(Dispute, dispute_id)
    if d is None:
        raise NotFound("Dispute not found")
    if d.status not in ("OPEN", "UNDER_REVIEW"):
        raise Conflict("Dispute already resolved")
    s = get(db, d.shipment_id, lock=True)
    target = restore_status or d.previous_shipment_status
    d.status = "RESOLVED" if outcome == "UPHELD" else "REJECTED"
    d.resolution, d.resolved_by, d.resolved_at = resolution, p.user_id, _now()
    transition(db, s, target, actor=ADMIN, p=p, note=f"Dispute {d.status.lower()}: {resolution[:200]}")
    emit(db, "DisputeResolved", {"dispute_id": d.id, "shipment_id": s.id, "outcome": outcome},
         aggregate_type="shipment", aggregate_id=s.id, tenant_id=s.shipper_org_id)
    audit(db, p, "dispute.resolved", "dispute", d.id, {"outcome": outcome, "restore_status": target})
    return d


# --------------------------------------------------------------------------------- recipient tracking
_LABELS = {
    "BOOKED": "Booked", "AWAITING_ASSIGNMENT": "Preparing for dispatch", "ASSIGNED": "Truck assigned",
    "DRIVER_ACCEPTED": "Truck assigned", "READY_FOR_PICKUP": "Truck on its way to pickup",
    "ARRIVED_AT_PICKUP": "At pickup", "LOADING": "Loading", "PICKED_UP": "Picked up", "IN_TRANSIT": "On the way",
    "DELAYED": "Delayed", "INCIDENT_REPORTED": "Temporarily stopped", "ARRIVED_AT_DESTINATION": "Arriving",
    "UNLOADING": "Unloading", "DELIVERED": "Delivered", "POD_PENDING_REVIEW": "Delivered",
    "COMPLETED": "Delivered", "CANCELLED": "Cancelled", "DISPUTED": "Under review",
}


def by_tracking_token(db: Session, token: str) -> Shipment:
    s = db.execute(select(Shipment).where(Shipment.tracking_token == token)).scalar_one_or_none()
    if s is None or len(token) < 20:
        raise NotFound("Tracking link not found")
    return s


def public_tracking(db: Session, token: str) -> dict:
    """Limited view for the consignee: no fleet, driver, price or other confidential data."""
    from roados.modules.dispatch import service as dispatch
    from roados.modules.tracking import service as tracking

    s = by_tracking_token(db, token)
    trip = dispatch.active_trip_for_shipment(db, s.id) or dispatch.latest_trip_for_shipment(db, s.id)
    pos = None
    if trip is not None and S(s.status) in {S.PICKED_UP, S.IN_TRANSIT, S.DELAYED, S.INCIDENT_REPORTED,
                                            S.ARRIVED_AT_DESTINATION}:
        pos = tracking.latest_position(trip.vehicle_id)
    events = db.execute(select(ShipmentEvent).where(ShipmentEvent.shipment_id == s.id,
                                                    ShipmentEvent.visible_to_recipient.is_(True))
                        .order_by(ShipmentEvent.occurred_at)).scalars()
    carrier = db.get(Organization, s.carrier_org_id) if s.carrier_org_id else None
    return {
        "reference": s.reference, "status": s.status, "status_label": _LABELS.get(s.status, s.status.title()),
        "pickup_city": s.pickup_city, "delivery_city": s.delivery_city, "delivery_deadline": s.delivery_deadline,
        "eta_at": trip.eta_at if trip else None, "eta_basis": trip.eta_basis if trip else None,
        "last_position": {"lat": pos["lat"], "lon": pos["lon"]} if pos else None,
        "last_position_at": pos["recorded_at"] if pos else None, "position_source": pos["source"] if pos else None,
        "carrier_name": carrier.name if carrier else None,
        "timeline": [{"title": e.title, "status": e.to_status, "occurred_at": e.occurred_at} for e in events],
        "can_confirm_delivery": s.status in (S.DELIVERED, S.POD_PENDING_REVIEW),
    }


def recipient_confirm(db: Session, token: str, received_by: str) -> None:
    s = by_tracking_token(db, token)
    if s.status not in (S.DELIVERED, S.POD_PENDING_REVIEW, S.COMPLETED):
        raise Conflict("Delivery can be confirmed once the shipment has been delivered")
    _event(db, s, "NOTE", None, None, f"Recipient confirmed receipt ({received_by})", data={"source": "RECIPIENT_LINK"},
           visible=True)
    audit(db, None, "shipment.recipient_confirmed", "shipment", s.id, {"received_by": received_by},
          org_id=s.shipper_org_id)


def recipient_problem(db: Session, token: str, description: str, name: str | None) -> None:
    s = by_tracking_token(db, token)
    _event(db, s, "EXCEPTION", None, None, "Recipient reported a delivery problem", note=description[:2000],
           data={"reported_by": name, "source": "RECIPIENT_LINK"}, visible=True)
    from roados.modules.notifications import service as notifications
    from roados.modules.organizations import service as orgs

    users = orgs.member_user_ids(db, s.shipper_org_id)
    if s.carrier_org_id:
        users += orgs.member_user_ids(db, s.carrier_org_id, {"ORG_OWNER", "ORG_ADMIN", "DISPATCHER"})
    notifications.notify_users(db, users, event_type="RecipientProblemReported", title=f"{s.reference}: recipient reported a problem",
                               body=description[:500], severity="WARNING", entity_type="shipment", entity_id=str(s.id),
                               link=f"/shipments/{s.id}")
    audit(db, None, "shipment.recipient_problem", "shipment", s.id, {"description": description[:500]},
          org_id=s.shipper_org_id)


def tracking_url(s: Shipment) -> str:
    return f"{get_settings().public_web_url}/track/{s.tracking_token}"


# ------------------------------------------------------------------------------------------ serialisation
def to_out(db: Session, s: Shipment, p: Principal | None = None) -> dict:
    from roados.modules.dispatch import service as dispatch
    from roados.modules.freight import service as freight

    names = dict(db.execute(select(Organization.id, Organization.name).where(
        Organization.id.in_([x for x in (s.shipper_org_id, s.carrier_org_id) if x]))).all())
    fr = freight.request_for_shipment(db, s.id)
    trip = dispatch.active_trip_for_shipment(db, s.id)
    party = party_of(p, s) if p else None
    return {
        **{c: getattr(s, c) for c in (
            "id", "reference", "status", "shipper_org_id", "carrier_org_id", "customer_id", "pickup_address",
            "pickup_city", "pickup_contact_name", "pickup_contact_phone", "pickup_window_start", "pickup_window_end",
            "delivery_address", "delivery_city", "delivery_contact_name", "delivery_contact_phone",
            "delivery_deadline", "cargo_category", "cargo_description", "weight_kg", "volume_m3", "package_count",
            "vehicle_category_required", "loading_requirements", "special_instructions", "required_documents",
            "hazardous", "temperature_controlled", "budget_amount", "agreed_price", "currency", "route_distance_km",
            "recipient_name", "recipient_phone", "recipient_email", "booked_at", "picked_up_at", "delivered_at",
            "completed_at", "cancelled_at", "cancellation_reason", "created_at", "updated_at")},
        "pickup_location": to_latlon(s.pickup_location), "delivery_location": to_latlon(s.delivery_location),
        "shipper_name": names.get(s.shipper_org_id), "carrier_name": names.get(s.carrier_org_id),
        "items": s.items,
        "tracking_url": tracking_url(s) if party in (SHIPPER, ADMIN) else None,
        "freight_request_id": fr.id if fr else None, "active_trip_id": trip.id if trip else None,
        "allowed_actions": allowed_actions(p, s) if p else [],
        # carriers do not see the shipper's private budget once booked
        **({"budget_amount": None} if party == CARRIER else {}),
    }


def event_out(e: ShipmentEvent) -> dict:
    return {"id": e.id, "kind": e.kind, "from_status": e.from_status, "to_status": e.to_status, "title": e.title,
            "note": e.note, "actor_org_id": e.actor_org_id, "location": to_latlon(e.location), "data": e.data,
            "occurred_at": e.occurred_at}


def pod_out(pod: ProofOfDelivery) -> dict:
    return {"id": pod.id, "received_by_name": pod.received_by_name, "notes": pod.notes,
            "document_ids": pod.document_ids, "delivered_at": pod.delivered_at, "location": to_latlon(pod.location),
            "status": pod.status, "reviewed_at": pod.reviewed_at, "review_note": pod.review_note}


def summary(s: Shipment) -> dict:
    """Marketplace view of a shipment for carriers browsing freight (no recipient/contact data)."""
    return {"id": s.id, "reference": s.reference, "pickup_city": s.pickup_city, "delivery_city": s.delivery_city,
            "pickup_location": to_latlon(s.pickup_location), "delivery_location": to_latlon(s.delivery_location),
            "pickup_window_start": s.pickup_window_start, "pickup_window_end": s.pickup_window_end,
            "delivery_deadline": s.delivery_deadline, "cargo_category": s.cargo_category,
            "cargo_description": s.cargo_description, "weight_kg": s.weight_kg, "volume_m3": s.volume_m3,
            "package_count": s.package_count, "vehicle_category_required": s.vehicle_category_required,
            "loading_requirements": s.loading_requirements, "special_instructions": s.special_instructions,
            "required_documents": s.required_documents, "hazardous": s.hazardous,
            "temperature_controlled": s.temperature_controlled, "route_distance_km": s.route_distance_km,
            "status": s.status}
