from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile, status
from sqlalchemy.orm import Session

from roados.modules.shipments import service
from roados.modules.shipments.schemas import (
    CancelIn,
    ChargeDecision,
    ChargeIn,
    ChargeOut,
    DisputeIn,
    DisputeOut,
    DisputeResolve,
    DocumentOut,
    PodOut,
    PodReview,
    PublicTracking,
    RecipientConfirm,
    RecipientProblem,
    ShipmentCreate,
    ShipmentEventOut,
    ShipmentOut,
    ShipmentUpdate,
    TransitionIn,
)
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.pagination import Page
from roados.platform.tx import commit, run_idempotent

router = APIRouter(prefix="/api/v1", tags=["shipments"])


@router.post("/shipments", response_model=ShipmentOut, status_code=status.HTTP_201_CREATED,
             summary="Create a shipment (shipper: DRAFT; carrier: direct booking for a CRM customer)")
def create(req: ShipmentCreate, p: Principal = Depends(current_principal), db: Session = Depends(get_db),
           idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict:
    def run() -> dict:
        s = service.create(db, p, req)
        db.flush()
        return ShipmentOut(**service.to_out(db, s, p)).model_dump(mode="json")

    return run_idempotent(db, p, idempotency_key, "POST /shipments", req.model_dump(mode="json"), run, 201)


@router.get("/shipments", response_model=Page[ShipmentOut])
def list_(status_: list[str] | None = Query(default=None, alias="status"), q: str | None = None,
          role: str | None = Query(default=None, pattern="^(shipper|carrier)$"),
          limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
          p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    rows, total = service.list_shipments(db, p, status=status_, q=q, role=role, limit=limit, offset=offset)
    return {"items": [service.to_out(db, s, p) for s in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/shipments/{shipment_id}", response_model=ShipmentOut)
def get(shipment_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require("shipments:read")
    return service.to_out(db, service.get_visible(db, p, shipment_id), p)


@router.patch("/shipments/{shipment_id}", response_model=ShipmentOut)
def update(shipment_id: uuid.UUID, req: ShipmentUpdate, p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> dict:
    s = service.update_draft(db, p, shipment_id, req)
    commit(db)
    return service.to_out(db, s, p)


@router.post("/shipments/{shipment_id}/transition", response_model=ShipmentOut,
             summary="Carrier operations: move the shipment through pickup / transit / delivery milestones")
def transition(shipment_id: uuid.UUID, req: TransitionIn, p: Principal = Depends(current_principal),
               db: Session = Depends(get_db)) -> dict:
    s = service.operate(db, p, shipment_id, req.to_status, req.note,
                        req.location.lat if req.location else None, req.location.lon if req.location else None)
    commit(db)
    return service.to_out(db, s, p)


@router.post("/shipments/{shipment_id}/cancel", response_model=ShipmentOut)
def cancel(shipment_id: uuid.UUID, req: CancelIn, p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> dict:
    s = service.cancel(db, p, shipment_id, req.reason)
    commit(db)
    return service.to_out(db, s, p)


@router.get("/shipments/{shipment_id}/timeline", response_model=list[ShipmentEventOut])
def timeline(shipment_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [service.event_out(e) for e in service.timeline(db, p, shipment_id)]


@router.post("/shipments/{shipment_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload(shipment_id: uuid.UUID, doc_type: str = Form(...), file: UploadFile = File(...),
           p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> DocumentOut:
    doc = service.upload_document(db, p, shipment_id, doc_type, file)
    commit(db)
    return DocumentOut.model_validate(doc)


@router.get("/shipments/{shipment_id}/documents", response_model=list[DocumentOut])
def documents(shipment_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in service.list_documents(db, p, shipment_id)]


@router.get("/shipments/{shipment_id}/documents/{doc_id}/url")
def document_url(shipment_id: uuid.UUID, doc_id: uuid.UUID, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    return {"url": service.document_url(db, p, shipment_id, doc_id), "expires_in": 300}


@router.post("/shipments/{shipment_id}/pod", response_model=PodOut, status_code=status.HTTP_201_CREATED)
def submit_pod(shipment_id: uuid.UUID, received_by_name: str = Form(...), notes: str | None = Form(default=None),
               document_ids: str = Form(default=""), p: Principal = Depends(current_principal),
               db: Session = Depends(get_db)) -> dict:
    ids = [uuid.UUID(x) for x in document_ids.split(",") if x.strip()]
    pod = service.carrier_submit_pod(db, p, shipment_id, received_by_name, notes, ids)
    commit(db)
    return service.pod_out(pod)


@router.get("/shipments/{shipment_id}/pod", response_model=PodOut)
def get_pod(shipment_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return service.pod_out(service.get_pod(db, p, shipment_id))


@router.post("/shipments/{shipment_id}/pod/review", response_model=ShipmentOut)
def review_pod(shipment_id: uuid.UUID, req: PodReview, p: Principal = Depends(current_principal),
               db: Session = Depends(get_db)) -> dict:
    s = service.review_pod(db, p, shipment_id, req.accept, req.note)
    commit(db)
    return service.to_out(db, s, p)


@router.get("/shipments/{shipment_id}/charges", response_model=list[ChargeOut])
def charges(shipment_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[ChargeOut]:
    return [ChargeOut.model_validate(c) for c in service.list_charges(db, p, shipment_id)]


@router.post("/shipments/{shipment_id}/charges", response_model=ChargeOut, status_code=status.HTTP_201_CREATED)
def propose_charge(shipment_id: uuid.UUID, req: ChargeIn, p: Principal = Depends(current_principal),
                   db: Session = Depends(get_db)) -> ChargeOut:
    c = service.propose_charge(db, p, shipment_id, req)
    commit(db)
    return ChargeOut.model_validate(c)


@router.post("/shipments/{shipment_id}/charges/{charge_id}/decision", response_model=ChargeOut)
def decide_charge(shipment_id: uuid.UUID, charge_id: uuid.UUID, req: ChargeDecision,
                  p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> ChargeOut:
    c = service.decide_charge(db, p, shipment_id, charge_id, req.approve)
    commit(db)
    return ChargeOut.model_validate(c)


@router.post("/shipments/{shipment_id}/disputes", response_model=DisputeOut, status_code=status.HTTP_201_CREATED)
def open_dispute(shipment_id: uuid.UUID, req: DisputeIn, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> DisputeOut:
    d = service.open_dispute(db, p, shipment_id, req)
    commit(db)
    return DisputeOut.model_validate(d)


@router.get("/disputes", response_model=list[DisputeOut])
def disputes(status_: str | None = Query(default=None, alias="status"), p: Principal = Depends(current_principal),
             db: Session = Depends(get_db)) -> list[DisputeOut]:
    return [DisputeOut.model_validate(d) for d in service.list_disputes(db, p, status_)]


@router.post("/admin/disputes/{dispute_id}/resolve", response_model=DisputeOut, tags=["platform-admin"])
def resolve_dispute(dispute_id: uuid.UUID, req: DisputeResolve, p: Principal = Depends(current_principal),
                    db: Session = Depends(get_db)) -> DisputeOut:
    d = service.resolve_dispute(db, p, dispute_id, req.outcome, req.resolution, req.restore_status)
    commit(db)
    return DisputeOut.model_validate(d)


# --------------------------------------------------------------------- public recipient tracking (token link)
public = APIRouter(prefix="/api/v1/public", tags=["recipient-tracking"])


@public.get("/track/{token}", response_model=PublicTracking)
def track(token: str, db: Session = Depends(get_db)) -> dict:
    return service.public_tracking(db, token)


@public.post("/track/{token}/confirm", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def confirm(token: str, req: RecipientConfirm, db: Session = Depends(get_db)) -> None:
    service.recipient_confirm(db, token, req.received_by_name)
    commit(db)


@public.post("/track/{token}/problem", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def problem(token: str, req: RecipientProblem, db: Session = Depends(get_db)) -> None:
    service.recipient_problem(db, token, req.description, req.name)
    commit(db)
