"""Freight marketplace: publication, carrier eligibility, quotations & negotiation, acceptance -> booking, ratings."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from roados.db import next_reference
from roados.modules.freight.models import (
    FreightBooking,
    FreightOffer,
    FreightOfferEvent,
    FreightRequest,
    FreightRequestRecipient,
    ProviderRating,
)
from roados.modules.freight.schemas import OfferIn, PublishIn
from roados.modules.organizations.models import Organization
from roados.modules.shipments import service as shipments
from roados.modules.shipments.models import Shipment
from roados.modules.shipments.state import SHIPPER, SYSTEM, S
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, InvalidTransition, NotFound, PermissionDenied, ValidationFailed
from roados.platform.events import emit
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit

LIVE_OFFER = ("SUBMITTED", "COUNTERED")


def _now() -> datetime:
    return datetime.now(UTC)


def request_for_shipment(db: Session, shipment_id: uuid.UUID) -> FreightRequest | None:
    return db.execute(select(FreightRequest).where(FreightRequest.shipment_id == shipment_id)).scalar_one_or_none()


def _get_request(db: Session, request_id: uuid.UUID, lock: bool = False) -> FreightRequest:
    q = select(FreightRequest).where(FreightRequest.id == request_id)
    if lock:
        q = q.with_for_update()
    fr = db.execute(q).scalar_one_or_none()
    if fr is None:
        raise NotFound("Freight request not found")
    return fr


def eligible_carriers(db: Session, s: Shipment) -> list[tuple[uuid.UUID, str]]:
    """ACTIVE carriers whose service area covers the pickup point and that own at least one operational vehicle of a
    compatible category with enough capacity. Returns (org_id, explanation)."""
    from roados.modules.fleet.service import compatible_categories

    cats = list(compatible_categories(s.vehicle_category_required))
    rows = db.execute(text("""
        SELECT o.id, min(sa.city) AS city, count(DISTINCT v.id) AS vehicles
        FROM organizations o
        JOIN service_areas sa ON sa.org_id = o.id
        JOIN vehicles v ON v.org_id = o.id
        WHERE o.type = 'CARRIER' AND o.status = 'ACTIVE' AND o.id <> :shipper
          AND ST_DWithin(sa.center, (SELECT pickup_location FROM shipments WHERE id = :sid), sa.radius_km * 1000)
          AND v.category = ANY(:cats) AND v.capacity_kg >= :weight
          AND v.status NOT IN ('OUT_OF_SERVICE')
        GROUP BY o.id
    """), {"sid": s.id, "cats": cats, "weight": s.weight_kg, "shipper": s.shipper_org_id}).all()
    return [(r.id, f"Serves {r.city}; {r.vehicles} capable {s.vehicle_category_required.replace('_', ' ').lower()}"
             f" vehicle(s) >= {s.weight_kg} kg") for r in rows]


def publish(db: Session, p: Principal, req: PublishIn) -> FreightRequest:
    p.require(P.FREIGHT_PUBLISH)
    p.require_active_org(OrgType.SHIPPER)
    s = shipments.get_visible(db, p, req.shipment_id, lock=True)
    if shipments.party_of(p, s) != SHIPPER:
        raise PermissionDenied("Only the shipper can publish its shipment")
    if s.status != S.DRAFT:
        raise InvalidTransition("Only DRAFT shipments can be published to the marketplace")
    if request_for_shipment(db, s.id):
        raise Conflict("Shipment already published", code="ALREADY_PUBLISHED")
    if s.pickup_window_start and s.pickup_window_start < _now() - timedelta(hours=1):
        raise ValidationFailed("Pickup window is in the past; update the shipment first")
    fr = FreightRequest(shipment_id=s.id, shipper_org_id=s.shipper_org_id, published_by=p.user_id,
                        quote_deadline=_now() + timedelta(hours=req.quote_deadline_hours),
                        budget_amount=s.budget_amount, currency=s.currency, notes=req.notes)
    db.add(fr)
    db.flush()
    eligible = eligible_carriers(db, s)
    for org_id, reason in eligible:
        db.add(FreightRequestRecipient(freight_request_id=fr.id, carrier_org_id=org_id, match_reason=reason[:255]))
    fr.eligible_carrier_count = len(eligible)
    shipments.transition(db, s, S.REQUESTED, actor=SHIPPER, p=p,
                         data={"freight_request_id": str(fr.id), "eligible_carriers": len(eligible)})
    emit(db, "FreightRequestCreated", {
        "freight_request_id": fr.id, "shipment_id": s.id, "shipment_reference": s.reference,
        "pickup_city": s.pickup_city, "delivery_city": s.delivery_city,
        "vehicle_category": s.vehicle_category_required, "weight_kg": s.weight_kg,
        "eligible_carrier_ids": [o for o, _ in eligible]},
        aggregate_type="freight_request", aggregate_id=fr.id, tenant_id=s.shipper_org_id)
    audit(db, p, "freight.published", "freight_request", fr.id, {"eligible_carriers": len(eligible)})
    return fr


def _can_view(db: Session, p: Principal, fr: FreightRequest) -> str:
    if p.is_platform_admin:
        return "ADMIN"
    if p.org_id == fr.shipper_org_id:
        return "SHIPPER"
    if p.org_type == OrgType.CARRIER and p.has(P.FREIGHT_BROWSE):
        if fr.status == "OPEN":
            return "CARRIER"
        if db.execute(select(FreightOffer.id).where(FreightOffer.freight_request_id == fr.id,
                                                    FreightOffer.carrier_org_id == p.org_id)).first():
            return "CARRIER"
    raise NotFound("Freight request not found")


def get_request(db: Session, p: Principal, request_id: uuid.UUID) -> tuple[FreightRequest, str]:
    fr = _get_request(db, request_id)
    return fr, _can_view(db, p, fr)


def list_requests(db: Session, p: Principal, *, scope: str, pickup_city: str | None, delivery_city: str | None,
                  vehicle_category: str | None, max_weight_kg: Decimal | None, eligible_only: bool,
                  status: str | None, limit: int, offset: int) -> tuple[list[FreightRequest], int]:
    q = select(FreightRequest).join(Shipment, Shipment.id == FreightRequest.shipment_id)
    if scope == "mine" or p.org_type == OrgType.SHIPPER:
        p.require(P.FREIGHT_PUBLISH)
        q = q.where(FreightRequest.shipper_org_id == p.require_org())
        if status:
            q = q.where(FreightRequest.status == status)
    elif p.is_platform_admin and scope == "all":
        if status:
            q = q.where(FreightRequest.status == status)
    else:
        p.require(P.FREIGHT_BROWSE)
        p.require_org(OrgType.CARRIER)
        q = q.where(FreightRequest.status == "OPEN", FreightRequest.quote_deadline > _now())
        if eligible_only:
            q = q.join(FreightRequestRecipient, (FreightRequestRecipient.freight_request_id == FreightRequest.id)
                       & (FreightRequestRecipient.carrier_org_id == p.org_id))
    if pickup_city:
        q = q.where(Shipment.pickup_city.ilike(pickup_city))
    if delivery_city:
        q = q.where(Shipment.delivery_city.ilike(delivery_city))
    if vehicle_category:
        q = q.where(Shipment.vehicle_category_required == vehicle_category)
    if max_weight_kg:
        q = q.where(Shipment.weight_kg <= max_weight_kg)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(FreightRequest.published_at.desc()).limit(limit).offset(offset)).scalars().all()
    return list(rows), int(total)


# --------------------------------------------------------------------------------------------- offers
def _offer_event(db: Session, offer: FreightOffer, p: Principal | None, kind: str, amount: Decimal | None,
                 message: str | None, org_id: uuid.UUID | None = None) -> None:
    db.add(FreightOfferEvent(offer_id=offer.id, actor_org_id=org_id or p.org_id, actor_user_id=p.user_id if p else None,  # type: ignore[union-attr]
                             kind=kind, amount=amount, message=message))


def submit_offer(db: Session, p: Principal, request_id: uuid.UUID, req: OfferIn) -> FreightOffer:
    from roados.modules.fleet.service import compatible_categories
    from roados.modules.organizations.service import get_settings_for

    p.require(P.OFFERS_SUBMIT)
    org_id = p.require_active_org(OrgType.CARRIER)
    fr = _get_request(db, request_id, lock=True)
    if fr.status != "OPEN":
        raise Conflict("This freight request is no longer accepting quotations", code="REQUEST_CLOSED")
    if fr.quote_deadline < _now():
        raise Conflict("The quotation deadline has passed", code="QUOTE_DEADLINE_PASSED")
    s = shipments.get(db, fr.shipment_id, lock=True)
    if req.vehicle_category not in compatible_categories(s.vehicle_category_required):
        raise ValidationFailed(f"A {req.vehicle_category} cannot carry a load requiring {s.vehicle_category_required}",
                               code="VEHICLE_CATEGORY_INCOMPATIBLE")
    if req.estimated_delivery_at and req.estimated_pickup_at and req.estimated_delivery_at <= req.estimated_pickup_at:
        raise ValidationFailed("Estimated delivery must be after estimated pickup")
    hours = req.valid_hours or int(get_settings_for(db, org_id)["offer_validity_hours"])
    valid_until = min(_now() + timedelta(hours=hours), fr.quote_deadline + timedelta(hours=72))
    offer = db.execute(select(FreightOffer).where(FreightOffer.freight_request_id == fr.id,
                                                  FreightOffer.carrier_org_id == org_id,
                                                  FreightOffer.status.in_(LIVE_OFFER)).with_for_update()).scalar_one_or_none()
    if offer is None:
        offer = FreightOffer(freight_request_id=fr.id, carrier_org_id=org_id, submitted_by=p.user_id,
                             amount=req.amount, currency=fr.currency, vehicle_category=req.vehicle_category,
                             estimated_pickup_at=req.estimated_pickup_at, estimated_delivery_at=req.estimated_delivery_at,
                             valid_until=valid_until, notes=req.notes)
        db.add(offer)
        db.flush()
        _offer_event(db, offer, p, "SUBMITTED", req.amount, req.notes)
    else:
        offer.amount, offer.vehicle_category, offer.notes = req.amount, req.vehicle_category, req.notes
        offer.estimated_pickup_at, offer.estimated_delivery_at = req.estimated_pickup_at, req.estimated_delivery_at
        offer.valid_until, offer.status, offer.revision = valid_until, "SUBMITTED", offer.revision + 1
        offer.counter_amount = None
        _offer_event(db, offer, p, "REVISED", req.amount, req.notes)
    if s.status == S.REQUESTED:
        shipments.transition(db, s, S.QUOTATION_PENDING, actor=SYSTEM)
    emit(db, "FreightOfferSubmitted", {
        "offer_id": offer.id, "freight_request_id": fr.id, "shipment_id": s.id, "carrier_org_id": org_id,
        "shipper_org_id": fr.shipper_org_id, "amount": offer.amount, "currency": offer.currency,
        "revision": offer.revision}, aggregate_type="freight_request", aggregate_id=fr.id, tenant_id=fr.shipper_org_id)
    audit(db, p, "freight.offer_submitted", "freight_offer", offer.id, {"amount": req.amount, "revision": offer.revision})
    return offer


def _offer_for_shipper(db: Session, p: Principal, offer_id: uuid.UUID) -> tuple[FreightOffer, FreightRequest]:
    p.require(P.OFFERS_ACCEPT)
    offer = db.get(FreightOffer, offer_id)
    if offer is None:
        raise NotFound("Offer not found")
    fr = _get_request(db, offer.freight_request_id, lock=True)
    if fr.shipper_org_id != p.org_id and not p.is_platform_admin:
        raise NotFound("Offer not found")
    db.refresh(offer, with_for_update=True)
    return offer, fr


def counter_offer(db: Session, p: Principal, offer_id: uuid.UUID, amount: Decimal, message: str | None) -> FreightOffer:
    offer, fr = _offer_for_shipper(db, p, offer_id)
    if fr.status != "OPEN" or offer.status != "SUBMITTED":
        raise Conflict("Only submitted offers on open requests can be countered")
    if amount >= offer.amount:
        raise ValidationFailed("A counter-offer must be lower than the quotation")
    offer.status, offer.counter_amount = "COUNTERED", amount
    _offer_event(db, offer, p, "COUNTERED", amount, message)
    emit(db, "FreightOfferCountered", {"offer_id": offer.id, "carrier_org_id": offer.carrier_org_id,
                                       "counter_amount": amount},
         aggregate_type="freight_request", aggregate_id=fr.id, tenant_id=fr.shipper_org_id)
    audit(db, p, "freight.offer_countered", "freight_offer", offer.id, {"counter_amount": amount})
    return offer


def reject_offer(db: Session, p: Principal, offer_id: uuid.UUID, reason: str | None) -> FreightOffer:
    offer, fr = _offer_for_shipper(db, p, offer_id)
    if offer.status not in LIVE_OFFER:
        raise Conflict(f"Offer is {offer.status}")
    offer.status = "REJECTED"
    _offer_event(db, offer, p, "REJECTED", None, reason)
    audit(db, p, "freight.offer_rejected", "freight_offer", offer.id, {"reason": reason})
    return offer


def withdraw_offer(db: Session, p: Principal, offer_id: uuid.UUID, reason: str | None) -> FreightOffer:
    p.require(P.OFFERS_SUBMIT)
    offer = db.get(FreightOffer, offer_id)
    if offer is None or offer.carrier_org_id != p.org_id:
        raise NotFound("Offer not found")
    _get_request(db, offer.freight_request_id, lock=True)
    db.refresh(offer, with_for_update=True)
    if offer.status not in LIVE_OFFER:
        raise Conflict(f"Offer is {offer.status} and cannot be withdrawn")
    offer.status = "WITHDRAWN"
    _offer_event(db, offer, p, "WITHDRAWN", None, reason)
    audit(db, p, "freight.offer_withdrawn", "freight_offer", offer.id)
    return offer


def accept_offer(db: Session, p: Principal, offer_id: uuid.UUID) -> dict:
    """Accept a quotation. Locks the request row so concurrent accepts serialise; exactly one booking can exist per
    request (unique constraints back this up). Other live offers are closed as REJECTED."""
    from roados.modules.customers.service import ensure_customer_for_shipper

    p.require_active_org(OrgType.SHIPPER)
    offer, fr = _offer_for_shipper(db, p, offer_id)
    if fr.status != "OPEN":
        raise Conflict("This freight request has already been booked or closed", code="REQUEST_CLOSED")
    if offer.status not in LIVE_OFFER:
        raise Conflict(f"Offer is {offer.status} and cannot be accepted", code="OFFER_NOT_ACCEPTABLE")
    if offer.valid_until < _now():
        offer.status = "EXPIRED"
        raise Conflict("Offer has expired", code="OFFER_EXPIRED")
    carrier = db.get(Organization, offer.carrier_org_id)
    if carrier is None or carrier.status != "ACTIVE":
        raise Conflict("Carrier is no longer active on the platform", code="CARRIER_INACTIVE")
    s = shipments.get(db, fr.shipment_id, lock=True)
    offer.status = "ACCEPTED"
    _offer_event(db, offer, p, "ACCEPTED", offer.amount, None)
    others = db.execute(select(FreightOffer).where(FreightOffer.freight_request_id == fr.id, FreightOffer.id != offer.id,
                                                   FreightOffer.status.in_(LIVE_OFFER))).scalars().all()
    for o in others:
        o.status = "REJECTED"
        _offer_event(db, o, p, "REJECTED", None, "Another quotation was accepted")
    fr.status, fr.closed_at = "BOOKED", _now()
    year = _now().year
    booking = FreightBooking(reference=f"BK-{year}-{next_reference(db, f'booking:{year}'):06d}",
                             freight_request_id=fr.id, offer_id=offer.id, shipment_id=s.id,
                             shipper_org_id=fr.shipper_org_id, carrier_org_id=offer.carrier_org_id,
                             agreed_amount=offer.amount, currency=offer.currency, booked_by=p.user_id)
    db.add(booking)
    db.flush()
    shipments.transition(db, s, S.OFFER_ACCEPTED, actor=SYSTEM, p=p,
                         data={"offer_id": str(offer.id), "amount": str(offer.amount)})
    cust = ensure_customer_for_shipper(db, offer.carrier_org_id, fr.shipper_org_id)
    s.customer_id = cust.id
    shipments.book(db, s, carrier_org_id=offer.carrier_org_id, price=offer.amount, source="MARKETPLACE", p=p)
    emit(db, "FreightOfferAccepted", {
        "offer_id": offer.id, "booking_id": booking.id, "shipment_id": s.id, "carrier_org_id": offer.carrier_org_id,
        "shipper_org_id": fr.shipper_org_id, "amount": offer.amount, "currency": offer.currency,
        "rejected_offer_ids": [o.id for o in others], "rejected_carrier_ids": [o.carrier_org_id for o in others]},
        aggregate_type="freight_request", aggregate_id=fr.id, tenant_id=fr.shipper_org_id)
    audit(db, p, "freight.offer_accepted", "freight_offer", offer.id,
          {"booking": booking.reference, "amount": offer.amount, "rejected": len(others)})
    return {"booking": booking, "shipment_id": s.id, "shipment_status": s.status,
            "rejected_offer_ids": [o.id for o in others]}


def on_shipment_cancelled(db: Session, s: Shipment) -> None:
    fr = request_for_shipment(db, s.id)
    if fr is not None and fr.status == "OPEN":
        fr.status, fr.closed_at = "CANCELLED", _now()
        for o in db.execute(select(FreightOffer).where(FreightOffer.freight_request_id == fr.id,
                                                       FreightOffer.status.in_(LIVE_OFFER))).scalars():
            o.status = "REJECTED"
            _offer_event(db, o, None, "REJECTED", None, "Shipment cancelled by shipper", org_id=s.shipper_org_id)
    db.execute(update(FreightBooking).where(FreightBooking.shipment_id == s.id, FreightBooking.status == "CONFIRMED")
               .values(status="CANCELLED", cancelled_at=_now(), cancellation_reason=s.cancellation_reason))


def expire_offers() -> int:
    """Worker job: live offers past valid_until become EXPIRED."""
    from roados.db import session_scope

    with session_scope() as db:
        rows = db.execute(select(FreightOffer).where(FreightOffer.status.in_(LIVE_OFFER),
                                                     FreightOffer.valid_until < _now()).with_for_update(skip_locked=True)
                          ).scalars().all()
        for o in rows:
            o.status = "EXPIRED"
            _offer_event(db, o, None, "EXPIRED", None, "Validity period ended", org_id=o.carrier_org_id)
        return len(rows)


# ------------------------------------------------------------------------------------------ read models
def carrier_stats(db: Session, org_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[Decimal | None, int]]:
    if not org_ids:
        return {}
    ratings = dict(db.execute(select(ProviderRating.rated_org_id, func.avg(ProviderRating.score))
                              .where(ProviderRating.rated_org_id.in_(org_ids)).group_by(ProviderRating.rated_org_id)).all())
    done = dict(db.execute(select(Shipment.carrier_org_id, func.count()).where(Shipment.carrier_org_id.in_(org_ids),
                                                                               Shipment.status == "COMPLETED")
                           .group_by(Shipment.carrier_org_id)).all())
    return {o: (Decimal(ratings[o]).quantize(Decimal("0.01")) if o in ratings else None, int(done.get(o, 0)))
            for o in org_ids}


def offer_out(db: Session, offer: FreightOffer, names: dict, stats: dict, with_history: bool = True) -> dict:
    history = []
    if with_history:
        history = list(db.execute(select(FreightOfferEvent).where(FreightOfferEvent.offer_id == offer.id)
                                  .order_by(FreightOfferEvent.created_at)).scalars())
    rating, completed = stats.get(offer.carrier_org_id, (None, 0))
    return {**{c: getattr(offer, c) for c in ("id", "freight_request_id", "carrier_org_id", "amount", "currency",
                                              "vehicle_category", "estimated_pickup_at", "estimated_delivery_at",
                                              "valid_until", "notes", "status", "counter_amount", "revision",
                                              "created_at", "updated_at")},
            "carrier_name": names.get(offer.carrier_org_id, "Carrier"), "carrier_rating": rating,
            "carrier_completed_shipments": completed, "history": history}


def request_out(db: Session, p: Principal, fr: FreightRequest, view: str, detail: bool = False) -> dict:
    s = shipments.get(db, fr.shipment_id)
    offers = db.execute(select(FreightOffer).where(FreightOffer.freight_request_id == fr.id)
                        .order_by(FreightOffer.amount)).scalars().all()
    live = [o for o in offers if o.status in (*LIVE_OFFER, "ACCEPTED")]
    org_ids = list({o.carrier_org_id for o in offers} | {fr.shipper_org_id})
    names = dict(db.execute(select(Organization.id, Organization.name).where(Organization.id.in_(org_ids))).all())
    stats = carrier_stats(db, [o.carrier_org_id for o in offers])
    out = {
        **{c: getattr(fr, c) for c in ("id", "shipment_id", "shipper_org_id", "status", "published_at", "quote_deadline",
                                       "currency", "notes", "eligible_carrier_count")},
        "shipper_name": names.get(fr.shipper_org_id),
        "budget_amount": fr.budget_amount if view in ("SHIPPER", "ADMIN") else None,
        "offer_count": len(live), "lowest_offer": min((o.amount for o in live), default=None),
        "shipment": shipments.summary(s),
    }
    booking = db.execute(select(FreightBooking.id).where(FreightBooking.freight_request_id == fr.id)).scalar_one_or_none()
    out["booking_id"] = booking
    if view == "CARRIER":
        mine = next((o for o in offers if o.carrier_org_id == p.org_id and o.status != "WITHDRAWN"), None) or next(
            (o for o in offers if o.carrier_org_id == p.org_id), None)
        out["my_offer"] = offer_out(db, mine, names, stats) if mine else None
        out["is_eligible"] = db.execute(select(FreightRequestRecipient.carrier_org_id).where(
            FreightRequestRecipient.freight_request_id == fr.id,
            FreightRequestRecipient.carrier_org_id == p.org_id)).first() is not None
        out["lowest_offer"] = None  # competitors' prices are not disclosed to carriers
    elif detail:
        lowest = out["lowest_offer"]
        out["offers"] = [{**offer_out(db, o, names, stats), "is_lowest": o.amount == lowest and o in live}
                         for o in offers]
    return out


# --------------------------------------------------------------------------------------------- ratings
def rate_carrier(db: Session, p: Principal, shipment_id: uuid.UUID, score: int, comment: str | None) -> ProviderRating:
    s = shipments.get_visible(db, p, shipment_id)
    if shipments.party_of(p, s) != SHIPPER:
        raise PermissionDenied("Only the shipper rates the carrier")
    if s.status != S.COMPLETED or not s.carrier_org_id:
        raise Conflict("Carriers can be rated after the shipment is completed")
    if db.execute(select(ProviderRating.id).where(ProviderRating.shipment_id == s.id,
                                                  ProviderRating.rater_org_id == p.org_id)).first():
        raise Conflict("You have already rated this shipment", code="ALREADY_RATED")
    r = ProviderRating(shipment_id=s.id, rater_org_id=p.org_id, rated_org_id=s.carrier_org_id, rated_by=p.user_id,  # type: ignore[arg-type]
                       score=score, comment=comment)
    db.add(r)
    db.flush()
    audit(db, p, "freight.carrier_rated", "provider_rating", r.id, {"score": score})
    return r


def booking_for_shipment(db: Session, shipment_id: uuid.UUID) -> FreightBooking | None:
    return db.execute(select(FreightBooking).where(FreightBooking.shipment_id == shipment_id)).scalar_one_or_none()
