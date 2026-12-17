"""Retention: purge rows that only exist for delivery guarantees once they can no longer matter.

Runs hourly on the worker leader, in small batches so it never holds long locks. Windows come from settings:

* outbox_events      - published rows older than OUTBOX_RETENTION_DAYS, unless a consumer still needs the row to
                       retry or replay it (consumer_failures RETRYING/DEAD).
* processed_events   - idempotency markers older than PROCESSED_EVENT_RETENTION_DAYS. Keep this longer than Kafka
                       topic retention, so a message can never be redelivered after its marker is gone.
* notification_delivery_attempts - SENT/FAILED rows older than NOTIFICATION_ATTEMPT_RETENTION_DAYS (the
                       notification itself, shown in the inbox, is kept).
* consumer_failures  - RESOLVED rows older than CONSUMER_FAILURE_RETENTION_DAYS (DEAD rows stay until replayed).

Business records (shipments, trips, invoices, ledger, audit log) are never purged here. GPS history is partitioned
and dropped by partition (tracking.maintain_partitions, GPS_RETENTION_DAYS).
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from roados.config import get_settings
from roados.db import session_scope

log = logging.getLogger(__name__)

BATCH = 5000

_PURGES = {
    "outbox_events": ("outbox_retention_days", """
        DELETE FROM outbox_events WHERE id IN (
            SELECT o.id FROM outbox_events o
            WHERE o.published_at IS NOT NULL AND o.published_at < now() - make_interval(days => :days)
              AND NOT EXISTS (SELECT 1 FROM consumer_failures f
                              WHERE f.event_id = o.id AND f.status IN ('RETRYING', 'DEAD'))
            LIMIT :batch)"""),
    "processed_events": ("processed_event_retention_days", """
        DELETE FROM processed_events WHERE (consumer, event_id) IN (
            SELECT consumer, event_id FROM processed_events
            WHERE processed_at < now() - make_interval(days => :days) LIMIT :batch)"""),
    "notification_delivery_attempts": ("notification_attempt_retention_days", """
        DELETE FROM notification_delivery_attempts WHERE id IN (
            SELECT id FROM notification_delivery_attempts
            WHERE status IN ('SENT', 'FAILED') AND updated_at < now() - make_interval(days => :days) LIMIT :batch)"""),
    "consumer_failures": ("consumer_failure_retention_days", """
        DELETE FROM consumer_failures WHERE id IN (
            SELECT id FROM consumer_failures
            WHERE status = 'RESOLVED' AND updated_at < now() - make_interval(days => :days) LIMIT :batch)"""),
}


def purge_expired(max_batches: int = 20) -> dict[str, int]:
    s = get_settings()
    deleted: dict[str, int] = {}
    for table, (setting, sql) in _PURGES.items():
        days = int(getattr(s, setting))
        total = 0
        for _ in range(max_batches):
            with session_scope() as db:
                n = db.execute(text(sql), {"days": days, "batch": BATCH}).rowcount or 0
            total += n
            if n < BATCH:
                break
        deleted[table] = total
    if any(deleted.values()):
        log.info("retention_purged", extra={k: v for k, v in deleted.items()})
    return deleted
