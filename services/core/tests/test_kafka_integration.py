"""Integration with a real Kafka-compatible broker (Redpanda from docker compose). Skipped if no broker."""
import json
import socket
import uuid

import pytest

from roados.db import session_scope
from roados.platform.events import Event, emit, process_event

pytestmark = pytest.mark.kafka


def _broker() -> bool:
    try:
        socket.create_connection(("localhost", 19092), timeout=1).close()
        return True
    except OSError:
        return False


@pytest.fixture
def test_topics(monkeypatch):
    """A throw-away topic prefix, deleted afterwards (each run creates ~12 topics; a dev broker runs out of
    partition memory if they pile up)."""
    from confluent_kafka.admin import AdminClient

    from roados.config import get_settings
    from roados.platform import kafka

    monkeypatch.setattr(get_settings(), "kafka_bootstrap_servers", "localhost:19092")
    monkeypatch.setattr(get_settings(), "kafka_topic_prefix", f"test{uuid.uuid4().hex[:6]}")
    kafka.producer.cache_clear()
    yield
    prefix = get_settings().kafka_topic_prefix
    admin = AdminClient({"bootstrap.servers": "localhost:19092"})
    mine = [t for t in admin.list_topics(timeout=10).topics if t.startswith(prefix + ".")]
    for f in admin.delete_topics(mine).values() if mine else []:
        f.result()
    kafka.producer.cache_clear()


@pytest.mark.skipif(not _broker(), reason="Redpanda/Kafka not running on localhost:19092")
def test_outbox_relay_publishes_and_consumers_are_idempotent(monkeypatch, test_topics):
    from confluent_kafka import Consumer

    from roados.config import get_settings
    from roados.platform import kafka

    kafka.ensure_topics()
    org = uuid.uuid4()
    with session_scope() as db:
        eid = emit(db, "OrganizationApproved", {"org_id": str(org), "name": "Kafka Test"}, aggregate_type="organization",
                   aggregate_id=org)
    assert kafka.relay_outbox() == 1
    assert kafka.relay_outbox() == 0  # published rows are not re-sent
    c = Consumer({"bootstrap.servers": "localhost:19092", "group.id": f"t-{uuid.uuid4()}", "auto.offset.reset": "earliest"})
    c.subscribe([f"{get_settings().kafka_topic_prefix}.organizations.events"])
    msg = None
    for _ in range(30):
        msg = c.poll(1.0)
        if msg is not None and not msg.error():
            break
    c.close()
    assert msg is not None and not msg.error()
    env = json.loads(msg.value())
    assert env["event_id"] == str(eid) and env["event_type"] == "OrganizationApproved" and env["correlation_id"]
    # at-least-once delivery: the same message processed twice has one effect
    from roados.platform import events

    seen = []
    monkeypatch.setitem(events._HANDLERS["kafka-test"], "OrganizationApproved", [lambda db, e: seen.append(e.event_id)])
    ev = Event.from_envelope(env)
    assert process_event("kafka-test", ev) == "PROCESSED"
    assert process_event("kafka-test", ev) == "DUPLICATE"
    assert seen == [eid]
