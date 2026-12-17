"""Billing & finance: invoices, payments/refunds (recorded or simulated - no real gateway is integrated), provider
settlements and a double-entry ledger. All money is Decimal / NUMERIC(18,2); every posting is balanced and idempotent."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from roados.db import next_reference
from roados.modules.billing.models import (
    Invoice,
    InvoiceItem,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    Payment,
    Settlement,
)
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, InvalidTransition, NotFound, PermissionDenied, ValidationFailed
from roados.platform.events import emit
from roados.platform.rbac import P
from roados.platform.tx import audit

CENT = Decimal("0.01")
CHART = {
    "CASH": ("Cash and bank", "ASSET"), "AR": ("Accounts receivable", "ASSET"), "AP": ("Accounts payable", "LIABILITY"),
    "TAX_PAYABLE": ("Sales tax payable", "LIABILITY"), "FREIGHT_REVENUE": ("Freight revenue", "REVENUE"),
    "ROADSIDE_REVENUE": ("Roadside service revenue", "REVENUE"), "REFUNDS": ("Refunds and allowances", "REVENUE"),
    "FREIGHT_COST": ("Freight cost", "EXPENSE"), "ROADSIDE_EXPENSE": ("Roadside assistance expense", "EXPENSE"),
    "MAINTENANCE_EXPENSE": ("Maintenance expense", "EXPENSE"), "FUEL_EXPENSE": ("Fuel expense", "EXPENSE"),
}


def _now() -> datetime:
    return datetime.now(UTC)


def q2(x: Decimal) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------------------------- ledger
def _account(db: Session, org_id: uuid.UUID, code: str, currency: str = "PKR") -> LedgerAccount:
    acc = db.execute(select(LedgerAccount).where(LedgerAccount.org_id == org_id, LedgerAccount.code == code,
                                                 LedgerAccount.currency == currency)).scalar_one_or_none()
    if acc is None:
        name, type_ = CHART[code]
        acc = LedgerAccount(org_id=org_id, code=code, name=name, type=type_, currency=currency)
        db.add(acc)
        db.flush()
    return acc


def post(db: Session, org_id: uuid.UUID, *, kind: str, source_type: str, source_id: Any, description: str,
         lines: list[tuple[str, Decimal, Decimal]], currency: str = "PKR") -> LedgerTransaction | None:
    """Post a balanced journal entry. lines = [(account_code, debit, credit)]. Idempotent per (source, kind)."""
    if db.execute(select(LedgerTransaction.id).where(
            LedgerTransaction.org_id == org_id, LedgerTransaction.source_type == source_type,
            LedgerTransaction.source_id == str(source_id), LedgerTransaction.kind == kind)).first():
        return None
    lines = [(c, q2(d), q2(cr)) for c, d, cr in lines if q2(d) > 0 or q2(cr) > 0]
    debits, credits = sum((d for _, d, _ in lines), Decimal("0")), sum((c for _, _, c in lines), Decimal("0"))
    if debits != credits:
        raise ValueError(f"Unbalanced journal {kind}: debits {debits} != credits {credits}")
    if not lines:
        return None
    tx = LedgerTransaction(org_id=org_id, kind=kind, source_type=source_type, source_id=str(source_id),
                           description=description[:255], currency=currency)
    tx.entries = [LedgerEntry(account_id=_account(db, org_id, code, currency).id, debit=d, credit=c) for code, d, c in lines]
    db.add(tx)
    db.flush()
    return tx


def post_expense(db: Session, org_id: uuid.UUID, code: str, amount: Decimal, source_type: str, source_id: Any,
                 description: str) -> None:
    if amount and amount > 0:
        post(db, org_id, kind="EXPENSE_PAID", source_type=source_type, source_id=source_id, description=description,
             lines=[(code, amount, Decimal("0")), ("CASH", Decimal("0"), amount)])


def balances(db: Session, org_id: uuid.UUID) -> list[dict]:
    rows = db.execute(select(LedgerAccount.code, LedgerAccount.name, LedgerAccount.type, LedgerAccount.currency,
                             func.coalesce(func.sum(LedgerEntry.debit), 0), func.coalesce(func.sum(LedgerEntry.credit), 0))
                      .outerjoin(LedgerEntry, LedgerEntry.account_id == LedgerAccount.id)
                      .where(LedgerAccount.org_id == org_id)
                      .group_by(LedgerAccount.id).order_by(LedgerAccount.code)).all()
    out = []
    for code, name, type_, cur, d, c in rows:
        d, c = Decimal(d), Decimal(c)
        bal = q2(d - c if type_ in ("ASSET", "EXPENSE") else c - d)
        out.append({"code": code, "name": name, "type": type_, "currency": cur, "debits": d, "credits": c, "balance": bal})
    return out


def trial_balance_ok(db: Session, org_id: uuid.UUID) -> bool:
    d, c = db.execute(select(func.coalesce(func.sum(LedgerEntry.debit), 0), func.coalesce(func.sum(LedgerEntry.credit), 0))
                      .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
                      .where(LedgerTransaction.org_id == org_id)).one()
    return Decimal(d) == Decimal(c)


# -------------------------------------------------------------------------------------------- invoices
def _number(db: Session, org_id: uuid.UUID) -> str:
    year = _now().year
    return f"INV-{year}-{next_reference(db, f'invoice:{org_id}:{year}'):06d}"


def invoice_for_shipment(db: Session, shipment_id: uuid.UUID) -> Invoice | None:
    """Creates the freight invoice once the shipment is COMPLETED (POD accepted). Idempotent."""
    from roados.modules.customers.models import Customer
    from roados.modules.organizations.service import get_settings_for
    from roados.modules.shipments import service as shipments

    existing = db.execute(select(Invoice).where(Invoice.shipment_id == shipment_id, Invoice.kind == "FREIGHT",
                                                Invoice.status != "VOID")).scalar_one_or_none()
    if existing:
        return existing
    s = shipments.get(db, shipment_id)
    if s.carrier_org_id is None or s.agreed_price is None:
        return None
    cfg = get_settings_for(db, s.carrier_org_id)
    cust = db.get(Customer, s.customer_id) if s.customer_id else None
    terms = cust.payment_terms_days if cust else int(cfg["invoice_payment_terms_days"])
    items = [InvoiceItem(description=f"Freight {s.reference}: {s.pickup_city} to {s.delivery_city} "
                                     f"({s.cargo_description[:60]})", quantity=Decimal("1"), unit_price=s.agreed_price,
                         amount=q2(s.agreed_price), source_type="shipment", source_id=str(s.id))]
    for ch in shipments.approved_charges(db, s.id):
        items.append(InvoiceItem(description=f"{ch.charge_type.replace('_', ' ').title()}: {ch.description}",
                                 quantity=Decimal("1"), unit_price=ch.amount, amount=q2(ch.amount),
                                 source_type="shipment_charge", source_id=str(ch.id)))
    subtotal = sum((i.amount for i in items), Decimal("0"))
    rate = Decimal(cfg["invoice_tax_rate"]) / 100  # setting is a percentage, e.g. "16.00"
    tax = q2(subtotal * rate)
    bill_to = s.shipper_org_id if s.shipper_org_id != s.carrier_org_id else None
    inv = Invoice(org_id=s.carrier_org_id, number=_number(db, s.carrier_org_id), kind="FREIGHT", bill_to_org_id=bill_to,
                  customer_id=s.customer_id, shipment_id=s.id, status="ISSUED", currency=s.currency, subtotal=subtotal,
                  tax_rate=rate, tax_amount=tax, total=subtotal + tax, issued_at=_now(),
                  due_at=_now() + timedelta(days=terms))
    inv.items = items
    db.add(inv)
    db.flush()
    post(db, inv.org_id, kind="INVOICE_ISSUED", source_type="invoice", source_id=inv.id,
         description=f"{inv.number} {s.reference}", currency=inv.currency,
         lines=[("AR", inv.total, Decimal("0")), ("FREIGHT_REVENUE", Decimal("0"), subtotal),
                ("TAX_PAYABLE", Decimal("0"), tax)])
    if bill_to:
        post(db, bill_to, kind="BILL_RECEIVED", source_type="invoice", source_id=inv.id,
             description=f"{inv.number} {s.reference}", currency=inv.currency,
             lines=[("FREIGHT_COST", inv.total, Decimal("0")), ("AP", Decimal("0"), inv.total)])
    shipments.add_timeline_entry(db, s.id, "BILLING", f"Invoice {inv.number} issued", data={"total": str(inv.total)})
    _emit_invoice(db, inv)
    return inv


def _emit_invoice(db: Session, inv: Invoice) -> None:
    emit(db, "InvoiceGenerated", {"invoice_id": inv.id, "number": inv.number, "issuer_org_id": inv.org_id,
                                  "bill_to_org_id": inv.bill_to_org_id, "shipment_id": inv.shipment_id,
                                  "total": inv.total, "currency": inv.currency},
         aggregate_type="invoice", aggregate_id=inv.id, tenant_id=inv.org_id)


def create_manual_invoice(db: Session, p: Principal, *, shipment_id: uuid.UUID) -> Invoice:
    """POST /invoices: issue the freight invoice for a completed shipment now (normally automatic)."""
    from roados.modules.shipments import service as shipments

    p.require(P.BILLING_MANAGE)
    s = shipments.get_visible(db, p, shipment_id)
    if s.carrier_org_id != p.org_id:
        raise PermissionDenied("Only the carrier invoices its shipments")
    if s.status != "COMPLETED":
        raise InvalidTransition("Invoices are issued once delivery is confirmed (COMPLETED)", code="NOT_COMPLETED")
    inv = invoice_for_shipment(db, s.id)
    if inv is None:
        raise Conflict("Shipment has no agreed price")
    return inv


def get_visible(db: Session, p: Principal, invoice_id: uuid.UUID, lock: bool = False) -> tuple[Invoice, str]:
    q = select(Invoice).where(Invoice.id == invoice_id)
    if lock:
        q = q.with_for_update()
    inv = db.execute(q).scalar_one_or_none()
    if inv is None:
        raise NotFound("Invoice not found")
    if p.is_platform_admin:
        return inv, "ADMIN"
    if p.org_id == inv.org_id:
        return inv, "ISSUER"
    if p.org_id == inv.bill_to_org_id:
        return inv, "PAYER"
    raise NotFound("Invoice not found")


def list_invoices(db: Session, p: Principal, *, direction: str | None, status: str | None) -> list[Invoice]:
    p.require(P.BILLING_READ)
    q = select(Invoice)
    if not p.is_platform_admin:
        org = p.require_org()
        if direction == "issued":
            q = q.where(Invoice.org_id == org)
        elif direction == "received":
            q = q.where(Invoice.bill_to_org_id == org)
        else:
            q = q.where(or_(Invoice.org_id == org, Invoice.bill_to_org_id == org))
    if status:
        q = q.where(Invoice.status == status)
    return list(db.execute(q.order_by(Invoice.issued_at.desc().nullslast()).limit(500)).scalars())


def _recompute_status(inv: Invoice) -> None:
    if inv.status in ("VOID", "ON_HOLD"):
        return
    # Refunds reduce revenue (REFUNDS account); they do not re-open a settled receivable.
    inv.status = "PAID" if inv.amount_paid >= inv.total else "PARTIALLY_PAID" if inv.amount_paid > 0 else "ISSUED"


def record_payment(db: Session, p: Principal, invoice_id: uuid.UUID, *, amount: Decimal, method: str,
                   reference: str | None, received_at: datetime | None, notes: str | None) -> Payment:
    p.require(P.PAYMENTS_RECORD)
    inv, role = get_visible(db, p, invoice_id, lock=True)
    if inv.status in ("VOID", "PAID"):
        raise Conflict(f"Invoice is {inv.status}", code="INVOICE_NOT_PAYABLE")
    if inv.status == "ON_HOLD":
        raise Conflict("Invoice is on hold because of an open dispute", code="INVOICE_ON_HOLD")
    if role == "PAYER" and method != "SIMULATED_GATEWAY":
        raise PermissionDenied("Payers can only pay through the (simulated) payment gateway; the issuer records "
                               "bank transfers, cheques and cash")
    if role == "ISSUER" and method == "SIMULATED_GATEWAY":
        raise ValidationFailed("SIMULATED_GATEWAY payments are initiated by the payer")
    outstanding = inv.total - inv.amount_paid
    amount = q2(amount)
    if amount > outstanding:
        raise ValidationFailed(f"Amount exceeds the outstanding balance ({outstanding})", code="OVERPAYMENT")
    simulated = method == "SIMULATED_GATEWAY"
    pay = Payment(org_id=inv.org_id, invoice_id=inv.id, payer_org_id=inv.bill_to_org_id, kind="PAYMENT", amount=amount,
                  currency=inv.currency, method=method, reference=reference or (f"SIM-{uuid.uuid4().hex[:10].upper()}" if simulated else None),
                  status="SIMULATED_PAID" if simulated else "RECORDED", is_simulated=simulated,
                  received_at=received_at or _now(), recorded_by=p.user_id, notes=notes)
    db.add(pay)
    db.flush()
    inv.amount_paid += amount
    _recompute_status(inv)
    post(db, inv.org_id, kind="PAYMENT_RECEIVED", source_type="payment", source_id=pay.id,
         description=f"Payment {inv.number}", currency=inv.currency,
         lines=[("CASH", amount, Decimal("0")), ("AR", Decimal("0"), amount)])
    if inv.bill_to_org_id:
        post(db, inv.bill_to_org_id, kind="PAYMENT_MADE", source_type="payment", source_id=pay.id,
             description=f"Payment {inv.number}", currency=inv.currency,
             lines=[("AP", amount, Decimal("0")), ("CASH", Decimal("0"), amount)])
    emit(db, "PaymentRecorded", {"payment_id": pay.id, "invoice_id": inv.id, "org_id": inv.org_id,
                                 "payer_org_id": inv.bill_to_org_id, "amount": amount, "currency": inv.currency,
                                 "kind": "PAYMENT", "is_simulated": simulated},
         aggregate_type="invoice", aggregate_id=inv.id, tenant_id=inv.org_id)
    if inv.kind == "ROADSIDE_SERVICE" and inv.status == "PAID":
        db.execute(text("UPDATE settlements SET status='PAID', paid_at=now(), reference=:r WHERE source_type='repair_order' "
                        "AND source_id=:s"), {"r": pay.reference, "s": str(inv.repair_order_id)})
    audit(db, p, "payment.recorded", "payment", pay.id, {"invoice": inv.number, "amount": amount, "method": method,
                                                         "simulated": simulated})
    return pay


def refund(db: Session, p: Principal, invoice_id: uuid.UUID, amount: Decimal, reason: str) -> Payment:
    p.require(P.BILLING_MANAGE)
    inv, role = get_visible(db, p, invoice_id, lock=True)
    if role != "ISSUER":
        raise PermissionDenied("Only the issuer can refund")
    amount = q2(amount)
    if amount > inv.amount_paid - inv.amount_refunded:
        raise ValidationFailed("Refund exceeds the amount paid", code="REFUND_EXCEEDS_PAID")
    pay = Payment(org_id=inv.org_id, invoice_id=inv.id, payer_org_id=inv.bill_to_org_id, kind="REFUND", amount=amount,
                  currency=inv.currency, method="BANK_TRANSFER", status="RECORDED", received_at=_now(),
                  recorded_by=p.user_id, notes=reason)
    db.add(pay)
    db.flush()
    inv.amount_refunded += amount
    _recompute_status(inv)
    post(db, inv.org_id, kind="REFUND_ISSUED", source_type="payment", source_id=pay.id, description=f"Refund {inv.number}",
         currency=inv.currency, lines=[("REFUNDS", amount, Decimal("0")), ("CASH", Decimal("0"), amount)])
    if inv.bill_to_org_id:
        post(db, inv.bill_to_org_id, kind="REFUND_RECEIVED", source_type="payment", source_id=pay.id,
             description=f"Refund {inv.number}", currency=inv.currency,
             lines=[("CASH", amount, Decimal("0")), ("FREIGHT_COST", Decimal("0"), amount)])
    emit(db, "PaymentRecorded", {"payment_id": pay.id, "invoice_id": inv.id, "org_id": inv.org_id,
                                 "payer_org_id": inv.bill_to_org_id, "amount": amount, "currency": inv.currency,
                                 "kind": "REFUND", "is_simulated": False},
         aggregate_type="invoice", aggregate_id=inv.id, tenant_id=inv.org_id)
    audit(db, p, "payment.refunded", "payment", pay.id, {"invoice": inv.number, "amount": amount, "reason": reason})
    return pay


def payments_for(db: Session, invoice_id: uuid.UUID) -> list[Payment]:
    return list(db.execute(select(Payment).where(Payment.invoice_id == invoice_id).order_by(Payment.received_at)).scalars())


def set_hold(db: Session, shipment_id: uuid.UUID, hold: bool, reason: str | None) -> None:
    for inv in db.execute(select(Invoice).where(Invoice.shipment_id == shipment_id, Invoice.status != "VOID")).scalars():
        if hold and inv.status != "PAID":
            inv.status, inv.hold_reason = "ON_HOLD", reason
        elif not hold and inv.status == "ON_HOLD":
            inv.status, inv.hold_reason = "ISSUED", None
            _recompute_status(inv)


def void_for_shipment(db: Session, shipment_id: uuid.UUID, reason: str) -> None:
    for inv in db.execute(select(Invoice).where(Invoice.shipment_id == shipment_id, Invoice.status != "VOID")).scalars():
        if inv.amount_paid - inv.amount_refunded > 0:
            inv.status, inv.hold_reason = "ON_HOLD", f"Void requested but payments exist: {reason}"
            continue
        inv.status, inv.hold_reason = "VOID", reason
        post(db, inv.org_id, kind="INVOICE_VOIDED", source_type="invoice", source_id=inv.id,
             description=f"Void {inv.number}", currency=inv.currency,
             lines=[("FREIGHT_REVENUE", inv.subtotal, Decimal("0")), ("TAX_PAYABLE", inv.tax_amount, Decimal("0")),
                    ("AR", Decimal("0"), inv.total)])
        if inv.bill_to_org_id:
            post(db, inv.bill_to_org_id, kind="BILL_VOIDED", source_type="invoice", source_id=inv.id,
                 description=f"Void {inv.number}", currency=inv.currency,
                 lines=[("AP", inv.total, Decimal("0")), ("FREIGHT_COST", Decimal("0"), inv.total)])


# ------------------------------------------------------------------------------------------ roadside
def on_repair_approved(db: Session, ro: Any) -> None:
    """Approved roadside charges: provider invoices the carrier and a settlement (payable) is created."""
    if db.execute(select(Settlement.id).where(Settlement.source_type == "repair_order",
                                              Settlement.source_id == str(ro.id))).first():
        return
    st = Settlement(payer_org_id=ro.carrier_org_id, payee_org_id=ro.provider_org_id, source_type="repair_order",
                    source_id=str(ro.id), amount=ro.total_amount, currency=ro.currency)
    db.add(st)
    inv = Invoice(org_id=ro.provider_org_id, number=_number(db, ro.provider_org_id), kind="ROADSIDE_SERVICE",
                  bill_to_org_id=ro.carrier_org_id, repair_order_id=ro.id, status="ISSUED", currency=ro.currency,
                  subtotal=ro.total_amount, tax_amount=Decimal("0"), total=ro.total_amount, issued_at=_now(),
                  due_at=_now() + timedelta(days=15))
    items = []
    if ro.labour_amount:
        items.append(InvoiceItem(description="Labour", unit_price=ro.labour_amount, amount=ro.labour_amount))
    for part in ro.parts or []:
        amt = q2(Decimal(str(part["quantity"])) * Decimal(str(part["unit_price"])))
        items.append(InvoiceItem(description=f"Part: {part['description']}", quantity=Decimal(str(part["quantity"])),
                                 unit_price=Decimal(str(part["unit_price"])), amount=amt))
    if ro.other_amount:
        items.append(InvoiceItem(description="Call-out / other", unit_price=ro.other_amount, amount=ro.other_amount))
    inv.items = items or [InvoiceItem(description="Roadside service", unit_price=ro.total_amount, amount=ro.total_amount)]
    db.add(inv)
    db.flush()
    post(db, ro.provider_org_id, kind="INVOICE_ISSUED", source_type="invoice", source_id=inv.id,
         description=f"{inv.number} roadside service", lines=[("AR", ro.total_amount, Decimal("0")),
                                                              ("ROADSIDE_REVENUE", Decimal("0"), ro.total_amount)])
    post(db, ro.carrier_org_id, kind="BILL_RECEIVED", source_type="invoice", source_id=inv.id,
         description=f"{inv.number} roadside service", lines=[("ROADSIDE_EXPENSE", ro.total_amount, Decimal("0")),
                                                              ("AP", Decimal("0"), ro.total_amount)])
    _emit_invoice(db, inv)


def list_settlements(db: Session, p: Principal) -> list[Settlement]:
    p.require(P.BILLING_READ)
    org = p.require_org()
    return list(db.execute(select(Settlement).where(or_(Settlement.payer_org_id == org, Settlement.payee_org_id == org))
                           .order_by(Settlement.created_at.desc())).scalars())


# -------------------------------------------------------------------------------------------- reports
def financial_summary(db: Session, p: Principal, days: int) -> dict:
    p.require(P.BILLING_READ)
    org = p.require_org()
    since = _now() - timedelta(days=days)
    issued = db.execute(select(func.coalesce(func.sum(Invoice.total), 0), func.count())
                        .where(Invoice.org_id == org, Invoice.status != "VOID", Invoice.issued_at >= since)).one()
    outstanding = db.execute(select(func.coalesce(func.sum(Invoice.total - Invoice.amount_paid), 0))
                             .where(Invoice.org_id == org, Invoice.status.in_(("ISSUED", "PARTIALLY_PAID", "ON_HOLD")))).scalar_one()
    payable = db.execute(select(func.coalesce(func.sum(Invoice.total - Invoice.amount_paid), 0))
                         .where(Invoice.bill_to_org_id == org, Invoice.status.in_(("ISSUED", "PARTIALLY_PAID", "ON_HOLD")))).scalar_one()
    aging = db.execute(text("""
        SELECT CASE WHEN due_at >= now() THEN 'current' WHEN due_at >= now() - interval '30 days' THEN '1-30'
                    WHEN due_at >= now() - interval '60 days' THEN '31-60' ELSE '60+' END bucket,
               sum(total - amount_paid) amt
        FROM invoices WHERE org_id = :o AND status IN ('ISSUED','PARTIALLY_PAID','ON_HOLD') GROUP BY 1"""), {"o": org}).all()
    expenses = db.execute(text("""
        SELECT a.code, sum(e.debit - e.credit) amt FROM ledger_entries e
        JOIN ledger_accounts a ON a.id = e.account_id JOIN ledger_transactions t ON t.id = e.transaction_id
        WHERE a.org_id = :o AND a.type = 'EXPENSE' AND t.occurred_at >= :s GROUP BY a.code"""), {"o": org, "s": since}).all()
    collected = db.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.org_id == org, Payment.kind == "PAYMENT", Payment.received_at >= since)).scalar_one()
    return {"period_days": days, "currency": "PKR", "invoiced": q2(issued[0]), "invoice_count": issued[1],
            "collected": q2(collected), "receivables_outstanding": q2(outstanding),
            "payables_outstanding": q2(payable),
            "aging": {b: q2(a or 0) for b, a in aging},
            "expenses": {c: q2(a or 0) for c, a in expenses},
            "ledger_balanced": trial_balance_ok(db, org),
            "note": "Payments are recorded or simulated; no real payment processor is integrated."}


def ledger(db: Session, p: Principal, limit: int) -> dict:
    p.require(P.BILLING_READ)
    org = p.require_org()
    txs = db.execute(select(LedgerTransaction).where(LedgerTransaction.org_id == org)
                     .order_by(LedgerTransaction.occurred_at.desc()).limit(limit)).scalars().all()
    codes = {a.id: a.code for a in db.execute(select(LedgerAccount).where(LedgerAccount.org_id == org)).scalars()}
    return {"accounts": balances(db, org), "balanced": trial_balance_ok(db, org),
            "transactions": [{"id": t.id, "occurred_at": t.occurred_at, "kind": t.kind, "description": t.description,
                              "source_type": t.source_type, "source_id": t.source_id,
                              "entries": [{"account": codes.get(e.account_id), "debit": e.debit, "credit": e.credit}
                                          for e in t.entries]} for t in txs]}


def invoice_out(db: Session, inv: Invoice, detail: bool = False) -> dict:
    from roados.modules.organizations.models import Organization
    from roados.modules.shipments.models import Shipment

    names = dict(db.execute(select(Organization.id, Organization.name).where(
        Organization.id.in_([x for x in (inv.org_id, inv.bill_to_org_id) if x]))).all())
    s = db.get(Shipment, inv.shipment_id) if inv.shipment_id else None
    out = {**{c: getattr(inv, c) for c in ("id", "org_id", "number", "kind", "bill_to_org_id", "customer_id", "shipment_id",
                                           "repair_order_id", "status", "currency", "subtotal", "tax_rate", "tax_amount",
                                           "total", "amount_paid", "amount_refunded", "issued_at", "due_at", "notes",
                                           "hold_reason", "created_at")},
           "issuer_name": names.get(inv.org_id), "bill_to_name": names.get(inv.bill_to_org_id),
           "shipment_reference": s.reference if s else None,
           "balance_due": q2(inv.total - inv.amount_paid),
           "overdue": bool(inv.due_at and inv.due_at < _now() and inv.status in ("ISSUED", "PARTIALLY_PAID"))}
    if detail:
        out["items"] = [{"description": i.description, "quantity": i.quantity, "unit_price": i.unit_price, "amount": i.amount}
                        for i in inv.items]
        out["payments"] = [{"id": x.id, "kind": x.kind, "amount": x.amount, "method": x.method, "reference": x.reference,
                            "status": x.status, "is_simulated": x.is_simulated, "received_at": x.received_at}
                           for x in payments_for(db, inv.id)]
    return out
