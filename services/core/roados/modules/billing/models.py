"""Billing and the double-entry ledger. All amounts are NUMERIC(18,2) and handled as Decimal."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from roados.db import Base, IdMixin, TimestampMixin


class Invoice(IdMixin, TimestampMixin, Base):
    __tablename__ = "invoices"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)  # issuer
    number: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # FREIGHT|ROADSIDE_SERVICE
    bill_to_org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"), index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id"))
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shipments.id"), index=True)
    repair_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("repair_orders.id"))
    # DRAFT|ISSUED|PARTIALLY_PAID|PAID|ON_HOLD|VOID
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ISSUED", index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    subtotal: Mapped[Decimal] = mapped_column(nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal("0"))
    tax_amount: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(nullable=False)
    amount_paid: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    amount_refunded: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    issued_at: Mapped[datetime | None]
    due_at: Mapped[datetime | None]
    notes: Mapped[str | None] = mapped_column(Text)
    hold_reason: Mapped[str | None] = mapped_column(String(255))

    items: Mapped[list[InvoiceItem]] = relationship(cascade="all, delete-orphan", lazy="selectin")

    __table_args__ = (
        UniqueConstraint("org_id", "number"),
        Index("uq_invoices_freight_per_shipment", "shipment_id", unique=True, postgresql_where=text("kind = 'FREIGHT' AND status <> 'VOID'")),
        CheckConstraint("total >= 0", name="total_non_negative"),
    )


class InvoiceItem(IdMixin, Base):
    __tablename__ = "invoice_items"
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("1"))
    unit_price: Mapped[Decimal] = mapped_column(nullable=False)
    amount: Mapped[Decimal] = mapped_column(nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(32))
    source_id: Mapped[str | None] = mapped_column(String(64))


class Payment(IdMixin, TimestampMixin, Base):
    """A recorded payment or refund. No payment gateway is integrated: method SIMULATED_GATEWAY is a simulation."""

    __tablename__ = "payments"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)  # receiving org
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id"), nullable=False, index=True)
    payer_org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    kind: Mapped[str] = mapped_column(String(8), nullable=False, default="PAYMENT")  # PAYMENT|REFUND
    amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    method: Mapped[str] = mapped_column(String(24), nullable=False)  # BANK_TRANSFER|CHEQUE|CASH|SIMULATED_GATEWAY
    reference: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RECORDED")
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    received_at: Mapped[datetime] = mapped_column(nullable=False)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)


class LedgerAccount(IdMixin, TimestampMixin, Base):
    __tablename__ = "ledger_accounts"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)  # ASSET|LIABILITY|EQUITY|REVENUE|EXPENSE
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")

    __table_args__ = (UniqueConstraint("org_id", "code", "currency"),)


class LedgerTransaction(IdMixin, Base):
    """A balanced journal entry. (source_type, source_id, kind) makes postings idempotent."""

    __tablename__ = "ledger_transactions"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")

    entries: Mapped[list[LedgerEntry]] = relationship(cascade="all, delete-orphan", lazy="selectin")

    __table_args__ = (UniqueConstraint("org_id", "source_type", "source_id", "kind"),)


class LedgerEntry(IdMixin, Base):
    __tablename__ = "ledger_entries"
    transaction_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger_transactions.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger_accounts.id"), nullable=False, index=True)
    debit: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(nullable=False, default=Decimal("0"))

    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0 AND (debit = 0 OR credit = 0) AND (debit + credit) > 0",
                        name="one_sided_positive"),
    )


class Settlement(IdMixin, TimestampMixin, Base):
    """Amount a carrier owes a roadside provider (provider settlement / payout). Payout is recorded, not executed."""

    __tablename__ = "settlements"
    payer_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    payee_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    amount: Mapped[Decimal] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PKR")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")  # PENDING|PAID
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    paid_at: Mapped[datetime | None]
    reference: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (UniqueConstraint("source_type", "source_id"),)
