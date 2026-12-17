"""Request/workflow context propagated through logs, events and traces."""
from __future__ import annotations

import uuid
from contextvars import ContextVar

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_causation_id: ContextVar[str | None] = ContextVar("causation_id", default=None)


def get_correlation_id() -> str:
    cid = _correlation_id.get()
    if cid is None:
        cid = str(uuid.uuid4())
        _correlation_id.set(cid)
    return cid


def set_correlation_id(value: str | None) -> None:
    _correlation_id.set(value)


def get_causation_id() -> str | None:
    return _causation_id.get()


def set_causation_id(value: str | None) -> None:
    _causation_id.set(value)
