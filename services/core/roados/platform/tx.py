"""Unit-of-work helpers used by API endpoints: commit (+ inline event dispatch), idempotent execution, audit."""
from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.platform.context import get_correlation_id
from roados.platform.errors import Conflict, ValidationFailed
from roados.platform.models import AuditLog, IdempotencyRecord

request_meta: ContextVar[dict[str, str | None]] = ContextVar("request_meta", default={})  # noqa: B039 - read-only default


def commit(db: Session) -> None:
    has_events = db.info.pop("has_events", False)
    db.commit()
    if has_events and get_settings().event_bus == "inline":
        from roados.platform.events import dispatch_pending_inline

        dispatch_pending_inline()


def audit(db: Session, principal: Any, action: str, entity_type: str, entity_id: Any = None,
          changes: dict[str, Any] | None = None, org_id: uuid.UUID | None = None) -> None:
    meta = request_meta.get()
    actor_user = getattr(principal, "user_id", None) if principal else None
    actor_type = "SYSTEM" if principal is None else getattr(principal, "kind", "USER")
    db.add(AuditLog(
        org_id=org_id if org_id is not None else getattr(principal, "org_id", None),
        actor_user_id=actor_user, actor_type=actor_type, action=action, entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        changes=jsonable_encoder(changes) if changes else None,
        ip_address=meta.get("ip"), user_agent=(meta.get("ua") or "")[:255] or None,
        correlation_id=get_correlation_id(),
    ))


def _hash_body(body: Any) -> str:
    return hashlib.sha256(json.dumps(jsonable_encoder(body), sort_keys=True, default=str).encode()).hexdigest()


def run_idempotent(db: Session, principal: Any, key: str | None, endpoint: str, body: Any,
                   fn: Callable[[], Any], status_code: int = 200) -> Any:
    """Execute `fn` at most once per (caller, Idempotency-Key, endpoint).

    The idempotency record is inserted in the *same* transaction as the business change. A concurrent duplicate
    blocks on the unique index until the first commits, then fails and replays the stored response.
    """
    if not key:
        result = fn()
        commit(db)
        return result
    if len(key) > 128:
        raise ValidationFailed("Idempotency-Key must be at most 128 characters")
    scope = principal.scope_id
    request_hash = _hash_body(body)

    def lookup() -> IdempotencyRecord | None:
        return db.execute(select(IdempotencyRecord).where(
            IdempotencyRecord.scope == scope, IdempotencyRecord.key == key, IdempotencyRecord.endpoint == endpoint
        )).scalar_one_or_none()

    def replay(rec: IdempotencyRecord) -> JSONResponse:
        if rec.request_hash != request_hash:
            raise ValidationFailed("Idempotency-Key was already used with a different request",
                                   code="IDEMPOTENCY_KEY_REUSED")
        if rec.status_code is None:
            raise Conflict("A request with this Idempotency-Key is still in progress", code="IDEMPOTENCY_IN_PROGRESS")
        return JSONResponse(status_code=rec.status_code, content=rec.response_body,
                            headers={"Idempotency-Replayed": "true"})

    existing = lookup()
    if existing is not None:
        return replay(existing)
    record = IdempotencyRecord(scope=scope, key=key, endpoint=endpoint, request_hash=request_hash,
                               expires_at=datetime.now(UTC) + timedelta(hours=24))
    try:
        db.add(record)
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = lookup()
        if existing is None:
            raise
        return replay(existing)
    result = fn()
    record.status_code = status_code
    record.response_body = jsonable_encoder(result)
    commit(db)
    return result
