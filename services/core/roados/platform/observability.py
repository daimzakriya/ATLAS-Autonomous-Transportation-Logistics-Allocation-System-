"""Structured JSON logging, correlation IDs, HTTP metrics, rate limiting and OpenTelemetry tracing."""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware

from roados.config import get_settings
from roados.platform import metrics
from roados.platform.context import get_correlation_id, set_correlation_id
from roados.platform.tx import request_meta

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "service": self.service,
            "msg": record.getMessage(),
            "correlation_id": get_correlation_id(),
        }
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS and not k.startswith("_"):
                payload[k] = v if isinstance(v, str | int | float | bool | type(None)) else str(v)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(service: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for noisy in ("uvicorn.access", "botocore", "urllib3", "kafka"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def configure_tracing(app: FastAPI | None, service: str) -> None:
    endpoint = get_settings().otel_exporter_otlp_endpoint
    if not endpoint:
        return
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    from roados.db import get_engine

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
    trace.set_tracer_provider(provider)
    SQLAlchemyInstrumentor().instrument(engine=get_engine())
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")


def client_ip(request: Request) -> str | None:
    """The caller's address as seen by the outermost trusted proxy.

    Each trusted proxy appends the address it received the request from, so with N trusted hops the client is the
    N-th entry from the right. Entries further left were supplied by the client and are ignored (they would let
    anyone pick their own rate-limit bucket or forge audit-log addresses)."""
    peer = request.client.host if request.client else None
    hops = get_settings().trusted_proxy_hops
    if hops <= 0:
        return peer
    chain = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
    if len(chain) >= hops:
        return chain[-hops]
    return chain[0] if chain else peer


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Correlation ID in/out, request metadata for audit logs, per-route metrics, rate limiting."""

    def __init__(self, app, service: str):  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.service = service

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        cid = request.headers.get("X-Correlation-ID")
        try:
            cid = str(uuid.UUID(cid)) if cid else str(uuid.uuid4())
        except ValueError:
            cid = str(uuid.uuid4())
        set_correlation_id(cid)
        ip = client_ip(request)
        request_meta.set({"ip": ip, "ua": request.headers.get("User-Agent")})

        limited = _rate_limited(request, ip)
        if limited is not None:
            return limited

        start = time.perf_counter()
        status = 500
        try:
            response: Response = await call_next(request)
            status = response.status_code
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            if path not in ("/metrics", "/health/live", "/health/ready"):
                metrics.HTTP_REQUESTS.labels(self.service, request.method, path, str(status)).inc()
                metrics.HTTP_LATENCY.labels(self.service, request.method, path).observe(time.perf_counter() - start)
        response.headers["X-Correlation-ID"] = cid
        return response


# Endpoints that check a credential or send mail: the strict per-IP limit (brute force / enumeration / mail bombing).
CREDENTIAL_PATHS = ("/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/password-reset/",
                    "/api/v1/auth/verify-email", "/api/v1/auth/resend-verification", "/api/v1/invitations/accept")


def _rate_key(request: Request, ip: str | None) -> tuple[str, int]:
    """Bucket and limit for a request. Signed-in traffic is limited per credential, not per IP: offices and mobile
    carriers (CGNAT) put many legitimate users behind one address. A forged token still lands in its own bucket,
    but it is rejected by signature verification before touching the database."""
    import hashlib

    s = get_settings()
    path = request.url.path
    if path.startswith(CREDENTIAL_PATHS):
        return f"auth:{ip}", s.auth_rate_limit_per_minute
    api_key = request.headers.get("X-API-Key")
    if api_key:
        return "key:" + hashlib.sha256(api_key.encode()).hexdigest()[:24], s.rate_limit_per_minute * 20
    authz = request.headers.get("Authorization", "")
    if authz.lower().startswith("bearer "):
        return "tok:" + hashlib.sha256(authz.encode()).hexdigest()[:24], s.rate_limit_per_minute
    return f"ip:{ip}", s.rate_limit_per_minute


def _rate_limited(request: Request, ip: str | None) -> Response | None:
    """Fixed one-minute window per bucket (see _rate_key). Fails open if Redis is unavailable."""
    s = get_settings()
    if not s.rate_limit_enabled or s.roados_env == "test" or request.url.path.startswith(("/health", "/metrics")):
        return None
    bucket, limit = _rate_key(request, ip)
    try:
        from roados.platform.redis_client import get_redis

        window = int(time.time() // 60)
        key = f"rl:{bucket}:{window}"
        r = get_redis()
        pipe = r.pipeline()
        pipe.incr(key)
        pipe.expire(key, 70)
        count = pipe.execute()[0]
    except Exception:  # noqa: BLE001
        return None
    if count > limit:
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=429, headers={"Retry-After": str(60 - int(time.time()) % 60)}, content={
            "error": {"code": "RATE_LIMITED", "message": "Too many requests, slow down", "details": {}},
            "correlation_id": get_correlation_id()})
    return None


def install_observability(app: FastAPI, service: str) -> None:
    app.add_middleware(RequestContextMiddleware, service=service)

    @app.get("/metrics", include_in_schema=False)
    def _metrics() -> Response:
        try:
            from roados.db import get_engine

            metrics.DB_POOL_CHECKED_OUT.labels(service).set(get_engine().pool.checkedout())  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - metrics must never fail the scrape
            logging.getLogger(__name__).debug("pool_gauge_failed")
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
