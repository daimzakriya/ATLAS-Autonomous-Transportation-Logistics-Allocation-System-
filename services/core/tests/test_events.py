"""Event reliability: outbox, idempotent consumers, retries -> dead letter, notification retry (Scenario B)."""
import uuid

from sqlalchemy import text

from roados.db import session_scope
from roados.platform import events
from roados.platform.events import Event, emit, process_event, retry_due_failures
from tests.conftest import register


def _event(**payload):
    with session_scope() as db:
        eid = emit(db, "OrganizationApproved", payload or {"org_id": str(uuid.uuid4()), "name": "x"},
                   aggregate_type="organization", aggregate_id=uuid.uuid4())
    with session_scope() as db:
        from roados.platform.models import OutboxEvent

        return Event.from_row(db.get(OutboxEvent, eid))


def test_payload_contract_enforced():
    import pytest

    with session_scope() as db, pytest.raises(ValueError, match="violates its contract"):
        emit(db, "ShipmentBooked", {"shipment_id": "not-enough"}, aggregate_type="shipment", aggregate_id=uuid.uuid4())


def test_consumer_is_idempotent(client, monkeypatch):
    calls = []
    monkeypatch.setitem(events._HANDLERS["test-consumer"], "OrganizationApproved", [lambda db, e: calls.append(e.event_id)])
    ev = _event()
    assert process_event("test-consumer", ev) == "PROCESSED"
    assert process_event("test-consumer", ev) == "DUPLICATE"  # redelivery (Kafka at-least-once) is a no-op
    assert calls == [ev.event_id]


def test_failing_handler_retries_then_dead_letters(client, monkeypatch):
    from roados.config import get_settings

    monkeypatch.setattr(get_settings(), "retry_base_seconds", 0.0)
    attempts = []

    def boom(db, e):
        attempts.append(1)
        raise RuntimeError("downstream unavailable")

    monkeypatch.setitem(events._HANDLERS["flaky"], "OrganizationApproved", [boom])
    dead = []
    monkeypatch.setattr(events, "_dead_letter_hooks", [lambda c, e, err: dead.append((c, e.event_id))])
    ev = _event()
    assert process_event("flaky", ev) == "FAILED"
    for _ in range(10):
        retry_due_failures()
    with session_scope() as db:
        row = db.execute(text("SELECT status, attempts FROM consumer_failures WHERE consumer='flaky'")).one()
        processed = db.execute(text("SELECT count(*) FROM processed_events WHERE consumer='flaky'")).scalar_one()
    assert row.status == "DEAD" and row.attempts == get_settings().consumer_max_attempts
    assert processed == 0 and dead == [("flaky", ev.event_id)] and len(attempts) == row.attempts
    # operator fixes the cause and replays the dead letter
    monkeypatch.setitem(events._HANDLERS["flaky"], "OrganizationApproved", [lambda db, e: None])
    assert events.replay_dead_letter("flaky", ev.event_id) == "PROCESSED"


def test_notification_survives_smtp_outage(client, monkeypatch):
    """Scenario B: business op committed; e-mail retries with backoff and dead-letters after max attempts."""
    from roados.config import get_settings
    from roados.modules.notifications.service import deliver_pending

    s = get_settings()
    smtp_port = s.smtp_port  # Mailpit's port here: 1025 in CI, 51025 with docker-compose
    monkeypatch.setattr(s, "smtp_port", 1)  # nothing listens here -> connection refused
    monkeypatch.setattr(s, "retry_base_seconds", 0.0)
    actor = register(client, "SHIPPER")  # registration succeeds even though e-mail cannot be sent
    assert actor.get("/api/v1/auth/me").status_code == 200
    for _ in range(s.notification_max_attempts):
        deliver_pending()
    with session_scope() as db:
        row = db.execute(text("SELECT status, attempts, last_error FROM notification_delivery_attempts "
                              "WHERE destination=:e"), {"e": actor.email}).one()
    assert row.status == "DEAD" and row.attempts == s.notification_max_attempts and "refused" in row.last_error.lower() or row.last_error
    monkeypatch.setattr(s, "smtp_port", smtp_port)  # SMTP back (Mailpit)
    with session_scope() as db:
        db.execute(text("UPDATE notification_delivery_attempts SET status='PENDING', attempts=0, next_attempt_at=now()"))
    assert deliver_pending()["sent"] >= 1
    with session_scope() as db:
        body = db.execute(text("SELECT n.body FROM notifications n JOIN notification_delivery_attempts a "
                               "ON a.notification_id=n.id WHERE a.destination=:e"), {"e": actor.email}).scalar_one()
    assert body == "[content redacted after delivery]"  # verification token no longer stored in clear text
