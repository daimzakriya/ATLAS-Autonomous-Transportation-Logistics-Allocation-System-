"""Runtime configuration. Every environment-specific value comes from environment variables (12-factor)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    roados_env: Literal["local", "test", "staging", "production"] = "local"
    service_name: str = "roados-api"

    database_url: str = "postgresql+psycopg://roados:roados@localhost:55432/roados"
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_timeout_seconds: int = 10
    # Server-side guards so one stuck query or forgotten transaction cannot exhaust the pool (0 disables).
    db_statement_timeout_ms: int = 30_000
    db_lock_timeout_ms: int = 10_000
    db_idle_in_transaction_timeout_ms: int = 60_000
    redis_url: str = "redis://localhost:56379/0"

    # Event bus: "inline" dispatches outbox rows in-process after commit (tests / single-process dev);
    # "kafka" relays them through Kafka/Redpanda via the worker.
    event_bus: Literal["inline", "kafka"] = "inline"
    kafka_bootstrap_servers: str = "localhost:19092"
    kafka_topic_prefix: str = "roados"
    # Managed Kafka (Amazon MSK): SASL_SSL + SCRAM-SHA-512. Empty = PLAINTEXT (local Redpanda).
    kafka_security_protocol: Literal["PLAINTEXT", "SSL", "SASL_SSL"] = "PLAINTEXT"
    kafka_sasl_mechanism: str = "SCRAM-SHA-512"
    kafka_sasl_username: str | None = None
    kafka_sasl_password: str | None = None
    kafka_replication_factor: int = 1   # 3 on a 3-broker MSK cluster
    kafka_event_partitions: int = 3
    kafka_raw_partitions: int = 6

    jwt_secret: str = Field(default="local-dev-only-change-me-0123456789abcdef", min_length=32)
    jwt_issuer: str = "roados"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 14
    login_max_failures: int = 5
    login_lockout_seconds: int = 900

    s3_endpoint_url: str | None = "http://localhost:58333"
    s3_bucket: str = "roados-documents"
    s3_access_key: str = "roados"
    s3_secret_key: str = "roados-dev-secret"
    s3_region: str = "us-east-1"
    max_upload_bytes: int = 10 * 1024 * 1024

    smtp_host: str = "localhost"
    smtp_port: int = 51025
    smtp_from: str = "RoadOS <no-reply@roados.local>"
    smtp_timeout_seconds: float = 5.0

    osrm_url: str | None = None
    otel_exporter_otlp_endpoint: str | None = None
    public_web_url: str = "http://localhost:5173"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]

    rate_limit_enabled: bool = True
    # Reverse proxies in front of the app that append to X-Forwarded-For (1 = the nginx gateway; 2 = ALB + gateway).
    # Only the last N entries are trusted; anything a client puts before them is ignored.
    trusted_proxy_hops: int = 1
    rate_limit_per_minute: int = 300
    auth_rate_limit_per_minute: int = 20

    # Tracking
    gps_max_future_skew_seconds: int = 120
    gps_max_age_seconds: int = 7 * 24 * 3600
    gps_max_speed_kph: float = 200.0
    gps_retention_days: int = 90

    # Retry policy for event consumers and notification delivery
    consumer_max_attempts: int = 5
    notification_max_attempts: int = 5
    retry_base_seconds: float = 2.0

    # Retention (worker purge job). Processed-event markers must outlive Kafka topic retention (7 days by default),
    # otherwise a redelivered message could be applied twice.
    outbox_retention_days: int = 7
    processed_event_retention_days: int = 21
    notification_attempt_retention_days: int = 30
    consumer_failure_retention_days: int = 30

    # Cached API-key verification (telematics hot path). A revoked key stops working within this many seconds.
    api_key_cache_seconds: int = 30

    @field_validator("osrm_url", "otel_exporter_otlp_endpoint", "s3_endpoint_url", mode="before")
    @classmethod
    def _empty_to_none(cls, v: str | None) -> str | None:
        return v or None

    @property
    def is_production(self) -> bool:
        return self.roados_env == "production"


_DEV_DEFAULTS = {"jwt_secret": "local-dev-only-change-me-0123456789abcdef", "s3_secret_key": "roados-dev-secret"}


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.roados_env in ("staging", "production"):
        weak = [k for k, v in _DEV_DEFAULTS.items() if getattr(settings, k) == v and
                not (k == "s3_secret_key" and settings.s3_endpoint_url is None)]  # AWS S3 uses the IAM role
        if weak:
            raise RuntimeError(f"Refusing to start in {settings.roados_env} with development defaults for: "
                               f"{', '.join(k.upper() for k in weak)}")
        if settings.kafka_security_protocol == "SASL_SSL" and not (settings.kafka_sasl_username and settings.kafka_sasl_password):
            raise RuntimeError("KAFKA_SASL_USERNAME and KAFKA_SASL_PASSWORD are required with SASL_SSL")
    return settings
