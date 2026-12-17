"""Cross-cutting platform tables: outbox, consumer idempotency, retries/dead letters, audit, idempotency keys."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Index, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from roados.db import Base, IdMixin, TimestampMixin


class ReferenceCounter(Base):
    __tablename__ = "reference_counters"
    scope: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class OutboxEvent(Base):
    """Events written in the same transaction as the business change (transactional outbox)."""

    __tablename__ = "outbox_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # == event_id
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    event_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    producer: Mapped[str] = mapped_column(String(80), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(40), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[uuid.UUID | None]
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    causation_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    published_at: Mapped[datetime | None]
    publish_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_outbox_unpublished", "occurred_at", postgresql_where=text("published_at IS NULL")),
        Index("ix_outbox_aggregate", "aggregate_type", "aggregate_id"),
        Index("ix_outbox_published", "published_at", postgresql_where=text("published_at IS NOT NULL")),
    )


class ProcessedEvent(Base):
    """Idempotency ledger for consumers: an event is applied at most once per consumer."""

    __tablename__ = "processed_events"
    consumer: Mapped[str] = mapped_column(String(80), primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    __table_args__ = (Index("ix_processed_events_processed_at", "processed_at"),)


class ConsumerFailure(IdMixin, TimestampMixin, Base):
    """Retry queue for failed event handlers. status=DEAD is the dead-letter state (also published to roados.dlq)."""

    __tablename__ = "consumer_failures"
    consumer: Mapped[str] = mapped_column(String(80), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RETRYING")  # RETRYING|DEAD|RESOLVED
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime | None]

    __table_args__ = (
        Index("uq_consumer_failures_consumer_event", "consumer", "event_id", unique=True),
        Index("ix_consumer_failures_due", "next_attempt_at", postgresql_where=text("status = 'RETRYING'")),
        Index("ix_consumer_failures_resolved", "updated_at", postgresql_where=text("status = 'RESOLVED'")),
    )


class AuditLog(IdMixin, Base):
    __tablename__ = "audit_logs"
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False, index=True)
    org_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False, default="USER")  # USER|API_KEY|SYSTEM
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64))
    changes: Mapped[dict[str, Any] | None]
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    correlation_id: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (Index("ix_audit_logs_entity", "entity_type", "entity_id"),)


class IdempotencyRecord(IdMixin, Base):
    __tablename__ = "idempotency_records"
    scope: Mapped[str] = mapped_column(String(80), nullable=False)  # user id or api key id
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)

    __table_args__ = (Index("uq_idempotency_scope_key_endpoint", "scope", "key", "endpoint", unique=True),)
