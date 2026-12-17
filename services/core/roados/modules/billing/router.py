from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from roados.modules.billing import service
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.tx import commit, run_idempotent

router = APIRouter(prefix="/api/v1", tags=["billing"])


class InvoiceCreate(BaseModel):
    shipment_id: uuid.UUID


class PaymentIn(BaseModel):
    invoice_id: uuid.UUID
    amount: Decimal = Field(gt=0, le=Decimal("1000000000"))
    method: Literal["BANK_TRANSFER", "CHEQUE", "CASH", "SIMULATED_GATEWAY"]
    reference: str | None = Field(default=None, max_length=80)
    received_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=500)


class RefundIn(BaseModel):
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)


@router.get("/invoices")
def invoices(direction: str | None = Query(default=None, pattern="^(issued|received)$"),
             status_: str | None = Query(default=None, alias="status"), p: Principal = Depends(current_principal),
             db: Session = Depends(get_db)) -> list[dict]:
    return [service.invoice_out(db, i) for i in service.list_invoices(db, p, direction=direction, status=status_)]


@router.post("/invoices", status_code=status.HTTP_201_CREATED,
             summary="Issue the freight invoice for a COMPLETED shipment (also generated automatically from events)")
def create_invoice(req: InvoiceCreate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    inv = service.create_manual_invoice(db, p, shipment_id=req.shipment_id)
    commit(db)
    return service.invoice_out(db, inv, detail=True)


@router.get("/invoices/{invoice_id}")
def invoice(invoice_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    p.require("billing:read")
    inv, _ = service.get_visible(db, p, invoice_id)
    return service.invoice_out(db, inv, detail=True)


@router.post("/payments", status_code=status.HTTP_201_CREATED,
             summary="Record a payment (issuer: bank/cheque/cash) or pay via the SIMULATED gateway (payer). "
                     "Send an Idempotency-Key to make retries safe.")
def pay(req: PaymentIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict:
    def run() -> dict:
        pmt = service.record_payment(db, p, req.invoice_id, amount=req.amount, method=req.method, reference=req.reference,
                                     received_at=req.received_at, notes=req.notes)
        inv, _ = service.get_visible(db, p, req.invoice_id)
        return {"payment_id": str(pmt.id), "status": pmt.status, "is_simulated": pmt.is_simulated,
                "reference": pmt.reference, "invoice": service.invoice_out(db, inv)}

    return run_idempotent(db, p, idempotency_key, "POST /payments", req.model_dump(mode="json"), run, 201)


@router.post("/invoices/{invoice_id}/refunds", status_code=status.HTTP_201_CREATED)
def refund(invoice_id: uuid.UUID, req: RefundIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    pay = service.refund(db, p, invoice_id, req.amount, req.reason)
    commit(db)
    return {"payment_id": pay.id, "amount": pay.amount}


@router.get("/settlements")
def settlements(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    return [{c: getattr(s, c) for c in ("id", "payer_org_id", "payee_org_id", "source_type", "source_id", "amount",
                                        "currency", "status", "is_simulated", "paid_at", "reference", "created_at")}
            for s in service.list_settlements(db, p)]


@router.get("/finance/summary")
def summary(days: int = Query(default=30, ge=1, le=366), p: Principal = Depends(current_principal),
            db: Session = Depends(get_db)) -> dict:
    return service.financial_summary(db, p, days)


@router.get("/finance/ledger")
def ledger(limit: int = Query(default=100, ge=1, le=500), p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> dict:
    return service.ledger(db, p, limit)
