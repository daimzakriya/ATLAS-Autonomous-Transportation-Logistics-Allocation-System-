"""Prometheus metrics. Exposed at /metrics by every process (api, tracking, worker)."""
from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter("roados_http_requests_total", "HTTP requests", ["service", "method", "route", "status"])
HTTP_LATENCY = Histogram(
    "roados_http_request_duration_seconds", "HTTP request latency", ["service", "method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
EVENTS_PUBLISHED = Counter("roados_events_published_total", "Outbox events published", ["bus"])
EVENTS_CONSUMED = Counter("roados_events_consumed_total", "Events consumed", ["consumer", "event_type", "outcome"])
EVENT_PROCESSING_SECONDS = Histogram("roados_event_processing_seconds", "Handler time", ["consumer", "event_type"])
EVENT_END_TO_END_SECONDS = Histogram(
    "roados_event_end_to_end_seconds", "Time from event occurrence to processing", ["consumer"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300),
)
DEAD_LETTERS = Counter("roados_dead_letters_total", "Events dead-lettered", ["consumer", "event_type"])
OUTBOX_BACKLOG = Gauge("roados_outbox_backlog", "Unpublished outbox rows")
CONSUMER_LAG = Gauge("roados_kafka_consumer_lag", "Kafka consumer lag (messages)", ["consumer", "topic"])
GPS_POINTS = Counter("roados_gps_points_total", "GPS points received", ["source", "outcome"])
GPS_INGEST_LATENCY = Histogram("roados_gps_ingest_seconds", "GPS batch ingestion latency")
TRACKING_DETECTIONS = Counter("roados_tracking_detections_total", "Tracking exceptions detected", ["type"])
SHIPMENT_TRANSITIONS = Counter("roados_shipment_transitions_total", "Shipment state transitions", ["to_status"])
SHIPMENT_FAILURES = Counter("roados_shipment_operation_failures_total", "Rejected shipment operations", ["reason"])
SAGA_OUTCOMES = Counter("roados_saga_outcomes_total", "Saga outcomes", ["saga", "outcome"])
INCIDENTS = Counter("roados_incidents_reported_total", "Incidents reported", ["category", "severity"])
ROADSIDE_RESPONSE_SECONDS = Histogram(
    "roados_roadside_response_seconds", "Time from roadside request to provider acceptance",
    buckets=(30, 60, 120, 300, 600, 900, 1800, 3600),
)
NOTIFICATION_DELIVERIES = Counter("roados_notification_deliveries_total", "Notification deliveries", ["channel", "outcome"])
DB_POOL_CHECKED_OUT = Gauge("roados_db_pool_checked_out", "DB connections in use", ["service"])
JOB_RUNS = Counter("roados_worker_job_runs_total", "Background job runs", ["job", "outcome"])
