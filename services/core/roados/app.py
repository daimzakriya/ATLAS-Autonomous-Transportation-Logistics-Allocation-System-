"""FastAPI application factories: the core API and the extracted tracking service share platform middleware."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from roados import __version__
from roados.config import get_settings
from roados.db import get_engine, session_scope
from roados.platform.errors import install_error_handlers
from roados.platform.observability import configure_logging, configure_tracing, install_observability

log = logging.getLogger(__name__)


def _health(app: FastAPI, service: str) -> None:
    @app.get("/health/live", tags=["health"], include_in_schema=False)
    def live() -> dict:
        return {"status": "ok", "service": service}

    @app.get("/health/ready", tags=["health"], include_in_schema=False)
    def ready() -> dict:
        from fastapi import HTTPException

        from roados.platform.redis_client import redis_available

        checks = {"database": False, "redis": redis_available()}
        try:
            with get_engine().connect() as c:
                c.execute(text("SELECT 1"))
            checks["database"] = True
        except Exception:  # noqa: BLE001
            pass
        if not checks["database"]:
            raise HTTPException(status_code=503, detail=f"not ready: {checks}")
        return {"status": "ready", "service": service, "checks": checks, "version": __version__}


def _base_app(service: str, title: str, description: str) -> FastAPI:
    import roados.models  # noqa: F401 - every process needs the full mapper registry (cross-module foreign keys)

    settings = get_settings()
    configure_logging(service)

    @asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        from roados.platform.rbac_sync import sync_rbac

        try:
            with session_scope() as db:
                sync_rbac(db)
        except Exception:  # noqa: BLE001
            log.exception("rbac_sync_failed")
        try:
            from roados.platform.storage import ensure_bucket

            ensure_bucket()
        except Exception as e:  # noqa: BLE001
            log.warning("object_storage_unavailable", extra={"error": repr(e)})
        yield

    public_docs = not settings.is_production  # the OpenAPI spec is published in docs/api instead
    app = FastAPI(title=title, version=__version__, description=description, lifespan=lifespan,
                  docs_url="/api/docs" if public_docs else None, redoc_url="/api/redoc" if public_docs else None,
                  openapi_url="/api/openapi.json" if public_docs else None)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Correlation-ID", "Idempotency-Replayed"])
    install_observability(app, service)
    install_error_handlers(app)
    _health(app, service)
    configure_tracing(app, service)
    return app


def create_app() -> FastAPI:
    app = _base_app(
        "roados-api", "RoadOS API",
        "Intelligent Freight, Fleet & Roadside Operations Platform. All endpoints are versioned under /api/v1. "
        "Authenticate with `Authorization: Bearer <access token>` and select the active organisation with "
        "`X-Org-Id`. Mutating endpoints that create bookings or payments accept an `Idempotency-Key` header.",
    )
    from roados.routers import include_core_routers

    include_core_routers(app)
    return app


def create_tracking_app() -> FastAPI:
    app = _base_app("roados-tracking", "RoadOS Tracking Service",
                    "GPS ingestion and live tracking (separately deployed, separately scaled).")
    from roados.modules.tracking.router import router as tracking_router

    app.include_router(tracking_router)
    return app
