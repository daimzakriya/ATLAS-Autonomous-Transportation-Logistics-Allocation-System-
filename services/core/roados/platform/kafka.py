"""Kafka/Redpanda integration: outbox relay, consumer groups (one per consuming module), the raw GPS stream and the
dead-letter topic. Used when EVENT_BUS=kafka. Kafka gives at-least-once delivery; consumers are idempotent."""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
from datetime import UTC, datetime
from functools import lru_cache

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from sqlalchemy import select

from roados.config import get_settings
from roados.db import session_scope
from roados.platform import metrics
from roados.platform.event_catalog import CATALOG
from roados.platform.events import Event, dumps, on_dead_letter, process_event, topic_for
from roados.platform.models import OutboxEvent

log = logging.getLogger(__name__)


def _prefix() -> str:
    return get_settings().kafka_topic_prefix


def raw_topic() -> str:
    return f"{_prefix()}.tracking.raw"


def dlq_topic() -> str:
    return f"{_prefix()}.dlq"


def all_event_topics() -> list[str]:
    return sorted({topic_for(e) for e in CATALOG})


def client_config(**extra: object) -> dict:
    """Connection settings shared by every Kafka client: PLAINTEXT locally, SASL_SSL/SCRAM on Amazon MSK."""
    s = get_settings()
    cfg: dict = {"bootstrap.servers": s.kafka_bootstrap_servers, "security.protocol": s.kafka_security_protocol}
    if s.kafka_security_protocol == "SASL_SSL":
        cfg |= {"sasl.mechanism": s.kafka_sasl_mechanism, "sasl.username": s.kafka_sasl_username,
                "sasl.password": s.kafka_sasl_password}
    return cfg | extra


@lru_cache
def producer() -> Producer:
    return Producer(client_config(**{"enable.idempotence": True, "acks": "all", "linger.ms": 5,
                                     "client.id": f"roados-{socket.gethostname()}"}))


def ensure_topics() -> None:
    s = get_settings()
    admin = AdminClient(client_config())
    wanted = [*all_event_topics(), raw_topic(), dlq_topic()]
    existing = set(admin.list_topics(timeout=10).topics)
    new = [NewTopic(t, num_partitions=s.kafka_raw_partitions if t == raw_topic() else s.kafka_event_partitions,
                    replication_factor=s.kafka_replication_factor,
                    # acks=all must survive one broker being down: 2 in-sync of 3, 1 of 1-2
                    config={"min.insync.replicas": "2" if s.kafka_replication_factor >= 3 else "1"})
           for t in wanted if t not in existing]
    if new:
        for t, f in admin.create_topics(new).items():
            try:
                f.result()
            except KafkaException as e:
                if e.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                    raise
            log.info("kafka_topic_created", extra={"topic": t})


def produce_raw_points(points: list[dict]) -> None:
    p = producer()
    for pt in points:
        p.produce(raw_topic(), key=pt["vehicle_id"], value=json.dumps(pt).encode())
    remaining = p.flush(10)
    if remaining:
        from roados.platform.errors import ServiceUnavailable

        raise ServiceUnavailable("Tracking stream unavailable; retry", code="STREAM_UNAVAILABLE")


def _publish_dead_letter(consumer: str, event: Event, error: str) -> None:
    env = event.envelope() | {"dead_letter": {"consumer": consumer, "error": error[:2000],
                                              "at": datetime.now(UTC).isoformat()}}
    producer().produce(dlq_topic(), key=str(event.event_id), value=json.dumps(env).encode())
    producer().flush(5)


def relay_outbox(batch: int = 200) -> int:
    """Publish unpublished outbox rows in order. A row is marked published only after the broker acknowledged it."""
    with session_scope() as db:
        rows = db.execute(select(OutboxEvent).where(OutboxEvent.published_at.is_(None)).order_by(OutboxEvent.occurred_at)
                          .limit(batch).with_for_update(skip_locked=True)).scalars().all()
        if not rows:
            return 0
        errors: dict = {}

        def cb(row_id):  # type: ignore[no-untyped-def]
            def _cb(err, _msg):  # type: ignore[no-untyped-def]
                if err is not None:
                    errors[row_id] = str(err)
            return _cb

        p = producer()
        for r in rows:
            p.produce(topic_for(r.event_type), key=r.aggregate_id, value=dumps(Event.from_row(r)),
                      headers={"event_type": r.event_type, "correlation_id": r.correlation_id}, on_delivery=cb(r.id))
        p.flush(10)
        now = datetime.now(UTC)
        ok = 0
        for r in rows:
            r.publish_attempts += 1
            if r.id in errors:
                r.last_error = errors[r.id]
            else:
                r.published_at = now
                ok += 1
        metrics.EVENTS_PUBLISHED.labels("kafka").inc(ok)
        return ok


class ConsumerGroup(threading.Thread):
    """One consumer group = one consuming module. Offsets are committed after the event was processed or recorded
    for retry; if even recording fails (DB down) the offset is not committed and the message is re-read."""

    def __init__(self, name: str, stop: threading.Event):
        super().__init__(name=f"consumer-{name}", daemon=True)
        self.group, self.stop = name, stop

    def run(self) -> None:
        c = Consumer(client_config(**{"group.id": f"{_prefix()}.{self.group}", "enable.auto.commit": False,
                                      "auto.offset.reset": "earliest", "max.poll.interval.ms": 300000}))
        c.subscribe(all_event_topics())
        last_lag = 0.0
        while not self.stop.is_set():
            msg = c.poll(1.0)
            if time.monotonic() - last_lag > 15:
                _report_lag(c, self.group)
                last_lag = time.monotonic()
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    log.warning("kafka_error", extra={"error": str(msg.error())})
                continue
            try:
                event = Event.from_envelope(json.loads(msg.value()))
            except Exception:  # noqa: BLE001 - poison message: dead-letter it and move on
                producer().produce(dlq_topic(), value=msg.value())
                c.commit(message=msg, asynchronous=False)
                continue
            try:
                process_event(self.group, event)
                c.commit(message=msg, asynchronous=False)
            except Exception:  # noqa: BLE001
                log.exception("consumer_cannot_record_failure", extra={"group": self.group})
                c.seek(TopicPartition(msg.topic(), msg.partition(), msg.offset()))
                time.sleep(2)
        c.close()


class RawPointsConsumer(threading.Thread):
    """Tracking service: batch-consumes raw GPS points, persists and analyses them.

    Offsets are committed only after a batch is stored. If a batch fails, every partition in it is rewound (so no
    point is skipped by the next commit) and the batch is retried point by point: points that still fail on their
    own are dead-lettered, so one malformed or poisonous point cannot stall tracking for the whole fleet."""

    def __init__(self, stop: threading.Event):
        super().__init__(name="consumer-tracking-raw", daemon=True)
        self.stop = stop

    def run(self) -> None:
        c = Consumer(client_config(**{"group.id": f"{_prefix()}.tracking-ingest", "enable.auto.commit": False,
                                      "auto.offset.reset": "earliest"}))
        c.subscribe([raw_topic()])
        last_lag = 0.0
        while not self.stop.is_set():
            msgs = c.consume(num_messages=500, timeout=1.0)
            if time.monotonic() - last_lag > 15:
                _report_lag(c, "tracking-ingest")
                last_lag = time.monotonic()
            good = [m for m in msgs if not m.error()]
            if not good:
                continue
            if handle_raw_batch(good):
                c.commit(asynchronous=False)
            else:
                rewind(c, good)
                time.sleep(2)
        c.close()


def handle_raw_batch(msgs: list) -> bool:
    """Store a batch; on failure fall back to one point at a time and dead-letter the points that fail alone.
    Returns False only when nothing could be recorded (e.g. the database is down) and the batch must be re-read."""
    from roados.modules.tracking.service import GpsPoint, process_points

    try:
        process_points([GpsPoint.from_json(json.loads(m.value())) for m in msgs])
        return True
    except Exception:  # noqa: BLE001
        log.exception("raw_points_batch_failed", extra={"size": len(msgs)})
    stored = poisoned = 0
    for m in msgs:
        try:
            process_points([GpsPoint.from_json(json.loads(m.value()))])
            stored += 1
        except Exception as e:  # noqa: BLE001
            if not _is_poison(e):
                return False  # infrastructure failure: re-read the whole batch later
            poisoned += 1
            metrics.GPS_POINTS.labels("?", "dead_lettered").inc()
            producer().produce(dlq_topic(), key=m.key(), value=m.value(),
                               headers={"source_topic": m.topic(), "error": repr(e)[:500]})
    producer().flush(5)
    log.warning("raw_points_batch_split", extra={"stored": stored, "dead_lettered": poisoned})
    return True


def _is_poison(e: Exception) -> bool:
    """Errors caused by the point itself (bad JSON/fields/values) rather than by the database or Redis."""
    from sqlalchemy.exc import DataError, IntegrityError, OperationalError

    if isinstance(e, OperationalError):
        return False
    return isinstance(e, ValueError | KeyError | TypeError | DataError | IntegrityError)


def rewind(c: Consumer, msgs: list) -> None:
    """Seek every partition in the batch back to its first message (not just the first partition)."""
    first: dict[tuple[str, int], int] = {}
    for m in msgs:
        k = (m.topic(), m.partition())
        first[k] = min(first.get(k, m.offset()), m.offset())
    for (topic, partition), offset in first.items():
        c.seek(TopicPartition(topic, partition, offset))


def _report_lag(c: Consumer, group: str) -> None:
    try:
        per_topic: dict[str, int] = {}
        for tp in c.assignment():
            committed = c.committed([tp], timeout=5)[0].offset
            low, high = c.get_watermark_offsets(tp, timeout=5, cached=False)
            lag = high - committed if committed >= 0 else high - low
            per_topic[tp.topic] = per_topic.get(tp.topic, 0) + max(lag, 0)
        for topic, lag in per_topic.items():
            metrics.CONSUMER_LAG.labels(group, topic).set(lag)
    except Exception:  # noqa: BLE001 - lag reporting is best-effort
        log.debug("lag_report_failed")


def install_dead_letter_publisher() -> None:
    on_dead_letter(_publish_dead_letter)
