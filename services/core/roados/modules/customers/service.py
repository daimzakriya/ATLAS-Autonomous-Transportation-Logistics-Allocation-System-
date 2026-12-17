"""Carrier CRM: customers, contacts, contracts (customer-specific pricing), credit limits and activity history."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from roados.modules.customers.models import Customer, CustomerContact, CustomerContract
from roados.modules.customers.schemas import ContactIn, ContractIn, CustomerIn, CustomerUpdate
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, NotFound, ValidationFailed
from roados.platform.rbac import OrgType, P
from roados.platform.tx import audit


def get_owned(db: Session, p: Principal, customer_id: uuid.UUID) -> Customer:
    c = db.get(Customer, customer_id)
    if c is None or c.org_id != p.org_id:
        raise NotFound("Customer not found")
    return c


def list_customers(db: Session, p: Principal, q: str | None) -> list[Customer]:
    p.require(P.CUSTOMERS_READ)
    stmt = select(Customer).where(Customer.org_id == p.require_org(OrgType.CARRIER))
    if q:
        stmt = stmt.where(or_(Customer.name.ilike(f"%{q}%"), Customer.code.ilike(f"%{q}%")))
    return list(db.execute(stmt.order_by(Customer.name)).scalars())


def create_customer(db: Session, p: Principal, req: CustomerIn) -> Customer:
    p.require(P.CUSTOMERS_MANAGE)
    org_id = p.require_org(OrgType.CARRIER)
    if db.execute(select(Customer.id).where(Customer.org_id == org_id, Customer.code == req.code)).first():
        raise Conflict("Customer code already exists", code="CUSTOMER_CODE_TAKEN")
    if req.linked_org_id:
        from roados.modules.organizations.service import get_org

        if get_org(db, req.linked_org_id).type != OrgType.SHIPPER.value:
            raise ValidationFailed("Linked organisation must be a shipper (business customer)")
    c = Customer(org_id=org_id, **req.model_dump(mode="python"))
    if c.billing_email:
        c.billing_email = str(c.billing_email)
    db.add(c)
    db.flush()
    audit(db, p, "customer.created", "customer", c.id, {"code": c.code, "name": c.name})
    return c


def ensure_customer_for_shipper(db: Session, carrier_org_id: uuid.UUID, shipper_org_id: uuid.UUID) -> Customer:
    """When a carrier wins a marketplace booking, the shipper becomes a CRM customer (activity history)."""
    c = db.execute(select(Customer).where(Customer.org_id == carrier_org_id,
                                          Customer.linked_org_id == shipper_org_id)).scalar_one_or_none()
    if c:
        return c
    from roados.modules.organizations.service import get_org

    org = get_org(db, shipper_org_id)
    c = Customer(org_id=carrier_org_id, linked_org_id=shipper_org_id, code=f"MKT-{str(shipper_org_id)[:8].upper()}",
                 name=org.name, billing_email=org.email, city=org.city, notes="Created from a marketplace booking")
    db.add(c)
    db.flush()
    return c


def update_customer(db: Session, p: Principal, customer_id: uuid.UUID, req: CustomerUpdate) -> Customer:
    p.require(P.CUSTOMERS_MANAGE)
    c = get_owned(db, p, customer_id)
    changes = req.model_dump(exclude_unset=True, mode="python")
    for k, v in changes.items():
        setattr(c, k, str(v) if k == "billing_email" and v else v)
    audit(db, p, "customer.updated", "customer", c.id, changes)
    return c


def detail(db: Session, p: Principal, customer_id: uuid.UUID) -> dict:
    from roados.modules.billing.models import Invoice
    from roados.modules.shipments.models import Shipment

    p.require(P.CUSTOMERS_READ)
    c = get_owned(db, p, customer_id)
    counts = db.execute(select(func.count(), func.count().filter(Shipment.status.notin_(["COMPLETED", "CANCELLED"])))
                        .where(Shipment.customer_id == c.id)).one()
    billed, outstanding = db.execute(select(func.coalesce(func.sum(Invoice.total), 0),
                                            func.coalesce(func.sum(Invoice.total - Invoice.amount_paid), 0))
                                     .where(Invoice.customer_id == c.id, Invoice.status != "VOID")).one()
    outstanding = Decimal(outstanding)
    return {**{k: getattr(c, k) for k in ("id", "code", "name", "linked_org_id", "billing_email", "billing_address", "city",
                                          "tax_number", "credit_limit", "payment_terms_days", "currency", "status", "notes",
                                          "created_at")},
            "shipment_count": counts[0], "active_shipments": counts[1], "total_billed": Decimal(billed),
            "outstanding_balance": outstanding, "available_credit": max(Decimal("0"), c.credit_limit - outstanding)}


def add_contact(db: Session, p: Principal, customer_id: uuid.UUID, req: ContactIn) -> CustomerContact:
    p.require(P.CUSTOMERS_MANAGE)
    c = get_owned(db, p, customer_id)
    ct = CustomerContact(org_id=c.org_id, customer_id=c.id, name=req.name, email=str(req.email) if req.email else None,
                         phone=req.phone, role=req.role)
    db.add(ct)
    db.flush()
    return ct


def contacts(db: Session, p: Principal, customer_id: uuid.UUID) -> list[CustomerContact]:
    p.require(P.CUSTOMERS_READ)
    c = get_owned(db, p, customer_id)
    return list(db.execute(select(CustomerContact).where(CustomerContact.customer_id == c.id)).scalars())


def add_contract(db: Session, p: Principal, customer_id: uuid.UUID, req: ContractIn) -> CustomerContract:
    p.require(P.CUSTOMERS_MANAGE)
    c = get_owned(db, p, customer_id)
    if req.valid_to and req.valid_to < req.valid_from:
        raise ValidationFailed("valid_to must be after valid_from")
    ct = CustomerContract(org_id=c.org_id, customer_id=c.id, currency=c.currency, **req.model_dump())
    db.add(ct)
    db.flush()
    audit(db, p, "customer.contract_added", "customer_contract", ct.id, req.model_dump(mode="json"))
    return ct


def contracts(db: Session, p: Principal, customer_id: uuid.UUID) -> list[CustomerContract]:
    p.require(P.CUSTOMERS_READ)
    c = get_owned(db, p, customer_id)
    return list(db.execute(select(CustomerContract).where(CustomerContract.customer_id == c.id)
                           .order_by(CustomerContract.valid_from.desc())).scalars())


def contract_price(db: Session, customer_id: uuid.UUID, vehicle_category: str, distance_km: Decimal | None) -> Decimal | None:
    """Customer-specific pricing: rate_per_km x route distance, at least the minimum charge."""
    if distance_km is None:
        return None
    today = date.today()
    rows = db.execute(select(CustomerContract).where(
        CustomerContract.customer_id == customer_id, CustomerContract.status == "ACTIVE",
        CustomerContract.valid_from <= today,
        or_(CustomerContract.valid_to.is_(None), CustomerContract.valid_to >= today),
        or_(CustomerContract.vehicle_category.is_(None), CustomerContract.vehicle_category == vehicle_category),
    ).order_by(CustomerContract.vehicle_category.is_(None))).scalars().all()
    if not rows:
        return None
    ct = rows[0]
    price = (ct.rate_per_km * distance_km).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return max(price, ct.minimum_charge)
