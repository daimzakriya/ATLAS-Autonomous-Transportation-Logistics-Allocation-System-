"""Event emission (transactional outbox) and idempotent, retrying consumption.

Producers call `emit(session, ...)` inside their business transaction. The row commits (or rolls back) with the
business change. Delivery to consumers happens afterwards, either:

* EVENT_BUS=kafka  - the worker's outbox relay publishes rows to Kafka; consumer groups (one per consuming module)
                     call `process_event`.
* EVENT_BUS=inline - `dispatch_pending_inline()` (called after each API commit and by tests) feeds the same
                     `process_event` directly.

`process_event` gives *effectively-once* semantics per consumer: the handler's DB writes and the
`processed_events` marker commit in one transaction, so redelivery is a no-op. Failures go to the
`consumer_failures` retry table with exponential backoff and become DEAD (dead-lettered) after
CONSUMER_MAX_ATTEMPTS.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import traceback
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from functools import cache
from typing import Any

from jsonschema import Draft202012Validator
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.db import session_scope
from roados.platform import metrics
from roados.platform.context import get_causation_id, get_correlation_id, set_causation_id, set_correlation_id
from roados.platform.event_catalog import CATALOG
from roados.platform.models import ConsumerFailure, OutboxEvent, ProcessedEvent

log = logging.getLogger(__name__)


def to_jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [to_jsonable(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    return value


@cache
def _validator(event_type: str) -> Draft202012Validator:
    return Draft202012Validator(CATALOG[event_type].schema)


@dataclass(frozen=True)
class Event:
    event_id: uuid.UUID
    event_type: str
    event_version: int
    occurred_at: datetime
    producer: str
    tenant_id: uuid.UUID | None
    correlation_id: str
    causation_id: str | None
    aggregate_type: str
    aggregate_id: str
    payload: dict[str, Any]

    def envelope(self) -> dict[str, Any]:
        return to_jsonable({
            "event_id": self.event_id, "event_type": self.event_type, "event_version": self.event_version,
            "occurred_at": self.occurred_at, "producer": self.producer, "tenant_id": self.tenant_id,
            "correlation_id": self.correlation_id, "causation_id": self.causation_id,
            "aggregate_type": self.aggregate_type, "aggregate_id": self.aggregate_id, "payload": self.payload,
        })

    @classmethod
    def from_row(cls, row: OutboxEvent) -> Event:
        return cls(row.id, row.event_type, row.event_version, row.occurred_at, row.producer, row.tenant_id,
                   row.correlation_id, row.causation_id, row.aggregate_type, row.aggregate_id, row.payload)

    @classmethod
    def from_envelope(cls, env: dict[str, Any]) -> Event:
        for key in ("event_id", "event_type", "event_version", "occurred_at", "producer", "correlation_id", "payload"):
            if key not in env:
                raise ValueError(f"event envelope missing {key}")
        return cls(
            uuid.UUID(env["event_id"]), env["event_type"], int(env["event_version"]),
            datetime.fromisoformat(env["occurred_at"].replace("Z", "+00:00")), env["producer"],
            uuid.UUID(env["tenant_id"]) if env.get("tenant_id") else None, env["correlation_id"],
            env.get("causation_id"), env.get("aggregate_type", ""), env.get("aggregate_id", ""), env["payload"],
        )


def topic_for(event_type: str) -> str:
    return f"{get_settings().kafka_topic_prefix}.{CATALOG[event_type].producer}.events"


def emit(session: Session, event_type: str, payload: dict[str, Any], *, aggregate_type: str,
         aggregate_id: uuid.UUID | str, tenant_id: uuid.UUID | None = None) -> uuid.UUID:
    """Append a domain event to the outbox in the caller's transaction. Payload must satisfy the catalogue schema."""
    if event_type not in CATALOG:
        raise ValueError(f"Unknown event type {event_type}; add it to event_catalog.py")
    body = to_jsonable(payload)
    errors = sorted(_validator(event_type).iter_errors(body), key=lambda e: e.path)
    if errors:
        raise ValueError(f"{event_type} payload violates its contract: {errors[0].message}")
    event_id = uuid.uuid4()
    session.add(OutboxEvent(
        id=event_id, event_type=event_type, event_version=CATALOG[event_type].version,
        producer=f"roados.{CATALOG[event_type].producer}", aggregate_type=aggregate_type,
        aggregate_id=str(aggregate_id), tenant_id=tenant_id, correlation_id=get_correlation_id(),
        causation_id=get_causation_id(), payload=body, occurred_at=datetime.now(UTC),
    ))
    session.info["has_events"] = True
    return event_id


# --------------------------------------------------------------------------------------------------- consumers
Handler = Callable[[Session, Event], None]
_HANDLERS: dict[str, dict[str, list[Handler]]] = defaultdict(lambda: defaultdict(list))


def handles(consumer: str, *event_types: str) -> Callable[[Handler], Handler]:
    """Register an event handler for a consumer group (one group per consuming module)."""

    def deco(fn: Handler) -> Handler:
        for et in event_types:
            if et not in CATALOG:
                raise ValueError(f"{fn.__name__} handles unknown event {et}")
            _HANDLERS[consumer][et].append(fn)
        return fn

    return deco


def consumers() -> list[str]:
    import roados.handlers  # noqa: F401  (registers every module's handlers)

    return sorted(_HANDLERS.keys())


def handlers_for(consumer: str, event_type: str) -> list[Handler]:
    return list(_HANDLERS.get(consumer, {}).get(event_type, []))


DeadLetterHook = Callable[[str, Event, str], None]
_dead_letter_hooks: list[DeadLetterHook] = []


def on_dead_letter(hook: DeadLetterHook) -> None:
    _dead_letter_hooks.append(hook)


def process_event(consumer: str, event: Event) -> str:
    """Apply one event for one consumer. Returns PROCESSED, DUPLICATE, SKIPPED or FAILED. Never raises for handler
    errors (they are recorded for retry); raises only if the failure itself cannot be recorded (DB down)."""
    handlers = handlers_for(consumer, event.event_type)
    if not handlers:
        return "SKIPPED"
    started = time.perf_counter()
    set_correlation_id(event.correlation_id)
    set_causation_id(str(event.event_id))
    try:
        with session_scope() as s:
            claimed = s.execute(
                pg_insert(ProcessedEvent).values(consumer=consumer, event_id=event.event_id)
                .on_conflict_do_nothing().returning(ProcessedEvent.event_id)
            ).first()
            if claimed is None:
                metrics.EVENTS_CONSUMED.labels(consumer, event.event_type, "duplicate").inc()
                return "DUPLICATE"
            for handler in handlers:
                handler(s, event)
            s.execute(update(ConsumerFailure).where(ConsumerFailure.consumer == consumer,
                                                    ConsumerFailure.event_id == event.event_id)
                      .values(status="RESOLVED", next_attempt_at=None))
        if get_settings().event_bus == "inline":
            dispatch_pending_inline()
        metrics.EVENTS_CONSUMED.labels(consumer, event.event_type, "processed").inc()
        metrics.EVENT_PROCESSING_SECONDS.labels(consumer, event.event_type).observe(time.perf_counter() - started)
        lag = (datetime.now(UTC) - event.occurred_at).total_seconds()
        metrics.EVENT_END_TO_END_SECONDS.labels(consumer).observe(max(lag, 0))
        return "PROCESSED"
    except Exception as exc:  # noqa: BLE001 - handler failures are data, recorded for retry
        log.warning("event_handler_failed", extra={"consumer": consumer, "event_type": event.event_type,
                                                   "event_id": str(event.event_id), "error": repr(exc)})
        _record_failure(consumer, event, "".join(traceback.format_exception_only(type(exc), exc)).strip())
        metrics.EVENTS_CONSUMED.labels(consumer, event.event_type, "failed").inc()
        return "FAILED"
    finally:
        set_causation_id(None)


def _record_failure(consumer: str, event: Event, error: str) -> None:
    s = get_settings()
    with session_scope() as db:
        row = db.execute(
            select(ConsumerFailure).where(ConsumerFailure.consumer == consumer,
                                          ConsumerFailure.event_id == event.event_id).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            row = ConsumerFailure(consumer=consumer, event_id=event.event_id, event_type=event.event_type, attempts=0)
            db.add(row)
        row.attempts += 1
        row.last_error = error[:2000]
        if row.attempts >= s.consumer_max_attempts:
            row.status = "DEAD"
            row.next_attempt_at = None
        else:
            row.status = "RETRYING"
            row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=s.retry_base_seconds * (2 ** (row.attempts - 1)))
        dead = row.status == "DEAD"
    if dead:
        metrics.DEAD_LETTERS.labels(consumer, event.event_type).inc()
        log.error("event_dead_lettered", extra={"consumer": consumer, "event_id": str(event.event_id),
                                                "event_type": event.event_type})
        for hook in _dead_letter_hooks:
            try:
                hook(consumer, event, error)
            except Exception:  # noqa: BLE001
                log.exception("dead_letter_hook_failed")


def retry_due_failures(limit: int = 100) -> int:
    """Re-run handlers whose retry time has come. The stored outbox row is the source of the event."""
    with session_scope() as db:
        due = db.execute(
            select(ConsumerFailure.consumer, OutboxEvent)
            .join(OutboxEvent, OutboxEvent.id == ConsumerFailure.event_id)
            .where(ConsumerFailure.status == "RETRYING", ConsumerFailure.next_attempt_at <= datetime.now(UTC))
            .order_by(ConsumerFailure.next_attempt_at).limit(limit)
        ).all()
        work = [(consumer, Event.from_row(row)) for consumer, row in due]
    for consumer, event in work:
        process_event(consumer, event)
    return len(work)


def replay_dead_letter(consumer: str, event_id: uuid.UUID) -> str:
    """Operator action: move a dead-lettered event back to the retry queue and run it now."""
    with session_scope() as db:
        db.execute(update(ConsumerFailure).where(ConsumerFailure.consumer == consumer,
                                                 ConsumerFailure.event_id == event_id)
                   .values(status="RETRYING", attempts=0, next_attempt_at=datetime.now(UTC)))
        row = db.get(OutboxEvent, event_id)
        if row is None:
            raise ValueError("event not found in outbox")
        event = Event.from_row(row)
    return process_event(consumer, event)


# --------------------------------------------------------------------------------------------- inline bus
_inline = threading.local()


def dispatch_pending_inline(max_rounds: int = 25) -> int:
    """Deliver unpublished outbox rows to every consumer in-process (EVENT_BUS=inline). Re-entrant safe: events
    emitted by handlers are picked up by the outer loop of the same thread."""
    if getattr(_inline, "depth", 0) > 0:
        return 0
    _inline.depth = 1
    total = 0
    try:
        groups = consumers()
        for _ in range(max_rounds):
            with session_scope() as db:
                rows = db.execute(
                    select(OutboxEvent).where(OutboxEvent.published_at.is_(None))
                    .order_by(OutboxEvent.occurred_at).limit(200).with_for_update(skip_locked=True)
                ).scalars().all()
                if not rows:
                    break
                events = [Event.from_row(r) for r in rows]
                for event in events:
                    for consumer in groups:
                        process_event(consumer, event)
                for r in rows:
                    r.published_at = datetime.now(UTC)
                total += len(rows)
                metrics.EVENTS_PUBLISHED.labels("inline").inc(len(rows))
    finally:
        _inline.depth = 0
    return total


def outbox_backlog(db: Session) -> int:
    return int(db.execute(text("SELECT count(*) FROM outbox_events WHERE published_at IS NULL")).scalar_one())


def dumps(event: Event) -> bytes:
    return json.dumps(event.envelope(), separators=(",", ":")).encode()
