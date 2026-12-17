"""Domain errors and their HTTP mapping. Every API error has the same shape:

    {"error": {"code": "SHIPMENT_INVALID_TRANSITION", "message": "...", "details": {...}}, "correlation_id": "..."}
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from roados.platform.context import get_correlation_id

log = logging.getLogger(__name__)


class DomainError(Exception):
    status_code = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details or {}


class ValidationFailed(DomainError):
    status_code = 422
    code = "VALIDATION_FAILED"


class NotAuthenticated(DomainError):
    status_code = 401
    code = "NOT_AUTHENTICATED"


class PermissionDenied(DomainError):
    status_code = 403
    code = "PERMISSION_DENIED"


class NotFound(DomainError):
    status_code = 404
    code = "NOT_FOUND"


class Conflict(DomainError):
    status_code = 409
    code = "CONFLICT"


class InvalidTransition(Conflict):
    code = "INVALID_STATE_TRANSITION"


class RateLimited(DomainError):
    status_code = 429
    code = "RATE_LIMITED"


class ServiceUnavailable(DomainError):
    status_code = 503
    code = "SERVICE_UNAVAILABLE"


def _body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {
        "error": {"code": code, "message": message, "details": details or {}},
        "correlation_id": get_correlation_id(),
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content=_body("VALIDATION_FAILED", "Request validation failed", {"errors": errors}))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(status_code=exc.status_code, content=_body(code, str(exc.detail)))

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        # Constraint violations that slipped past application checks (e.g. concurrent inserts) are conflicts,
        # never 500s. The constraint name is safe to expose; the raw SQL is not.
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        log.warning("integrity_error", extra={"constraint": constraint})
        return JSONResponse(
            status_code=409,
            content=_body("CONFLICT", "The operation conflicts with existing data", {"constraint": constraint}),
        )

    @app.exception_handler(DataError)
    async def _data(_: Request, exc: DataError) -> JSONResponse:
        log.warning("data_error", extra={"error": str(exc.orig)[:200]})
        return JSONResponse(status_code=422, content=_body("INVALID_DATA", "A value is out of range or too long"))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error")
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "An unexpected error occurred"))
