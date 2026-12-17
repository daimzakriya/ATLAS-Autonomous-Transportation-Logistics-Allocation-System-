from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from roados.modules.freight import service
from roados.modules.freight.schemas import (
    AcceptOut,
    BookingOut,
    CounterIn,
    FreightRequestOut,
    OfferIn,
    OfferOut,
    PublishIn,
    RatingIn,
    ReasonIn,
)
from roados.modules.organizations.models import Organization
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.pagination import Page
from roados.platform.tx import commit, run_idempotent

router = APIRouter(prefix="/api/v1", tags=["freight-marketplace"])


def _offer(db: Session, offer) -> dict:  # type: ignore[no-untyped-def]
    name = db.get(Organization, offer.carrier_org_id)
    return service.offer_out(db, offer, {offer.carrier_org_id: name.name if name else ""},
                             service.carrier_stats(db, [offer.carrier_org_id]))


@router.post("/freight-requests", response_model=FreightRequestOut, status_code=status.HTTP_201_CREATED,
             summary="Publish a DRAFT shipment to the marketplace; eligible carriers are notified")
def publish(req: PublishIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    fr = service.publish(db, p, req)
    commit(db)
    return service.request_out(db, p, fr, "SHIPPER", detail=True)


@router.get("/freight-requests", response_model=Page[FreightRequestOut],
            summary="Carriers: open marketplace (filters). Shippers: their own requests.")
def list_(scope: str = Query(default="market", pattern="^(market|mine|all)$"), pickup_city: str | None = None,
          delivery_city: str | None = None, vehicle_category: str | None = None, max_weight_kg: Decimal | None = None,
          eligible_only: bool = False, status_: str | None = Query(default=None, alias="status"),
          limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
          p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    rows, total = service.list_requests(db, p, scope=scope, pickup_city=pickup_city, delivery_city=delivery_city,
                                        vehicle_category=vehicle_category, max_weight_kg=max_weight_kg,
                                        eligible_only=eligible_only, status=status_, limit=limit, offset=offset)
    items = []
    for fr in rows:
        view = "SHIPPER" if fr.shipper_org_id == p.org_id else "ADMIN" if p.is_platform_admin else "CARRIER"
        items.append(service.request_out(db, p, fr, view))
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/freight-requests/{request_id}", response_model=FreightRequestOut,
            summary="Shippers see every quotation (comparison); carriers see only their own")
def get(request_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    fr, view = service.get_request(db, p, request_id)
    return service.request_out(db, p, fr, view, detail=True)


@router.post("/freight-requests/{request_id}/offers", response_model=OfferOut, status_code=status.HTTP_201_CREATED,
             summary="Submit a quotation, or revise your live quotation")
def submit_offer(request_id: uuid.UUID, req: OfferIn, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    offer = service.submit_offer(db, p, request_id, req)
    commit(db)
    return _offer(db, offer)


@router.post("/offers/{offer_id}/accept", response_model=AcceptOut,
             summary="Accept a quotation -> booking. Send an Idempotency-Key: retries return the same booking.")
def accept(offer_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db),
           idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict:
    def run() -> dict:
        r = service.accept_offer(db, p, offer_id)
        return AcceptOut(booking=BookingOut.model_validate(r["booking"]), shipment_id=r["shipment_id"],
                         shipment_status=r["shipment_status"], rejected_offer_ids=r["rejected_offer_ids"]).model_dump(mode="json")

    return run_idempotent(db, p, idempotency_key, f"POST /offers/{offer_id}/accept", {"offer_id": str(offer_id)}, run)


@router.post("/offers/{offer_id}/counter", response_model=OfferOut)
def counter(offer_id: uuid.UUID, req: CounterIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    offer = service.counter_offer(db, p, offer_id, req.counter_amount, req.message)
    commit(db)
    return _offer(db, offer)


@router.post("/offers/{offer_id}/reject", response_model=OfferOut)
def reject(offer_id: uuid.UUID, req: ReasonIn | None = None, p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> dict:
    offer = service.reject_offer(db, p, offer_id, req.reason if req else None)
    commit(db)
    return _offer(db, offer)


@router.post("/offers/{offer_id}/withdraw", response_model=OfferOut)
def withdraw(offer_id: uuid.UUID, req: ReasonIn | None = None, p: Principal = Depends(current_principal),
             db: Session = Depends(get_db)) -> dict:
    offer = service.withdraw_offer(db, p, offer_id, req.reason if req else None)
    commit(db)
    return _offer(db, offer)


@router.post("/shipments/{shipment_id}/rating", status_code=status.HTTP_201_CREATED)
def rate(shipment_id: uuid.UUID, req: RatingIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    r = service.rate_carrier(db, p, shipment_id, req.score, req.comment)
    commit(db)
    return {"id": r.id, "score": r.score}
