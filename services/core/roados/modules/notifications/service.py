"""Centralised notifications: in-app inbox + e-mail (SMTP), user preferences, asynchronous delivery with retries and
dead-lettering. Push is not configured in this release (documented; no fake push).

Business operations never wait for delivery: they create Notification + NotificationDeliveryAttempt rows in their own
transaction (or a consumer does, from domain events) and the worker's delivery job sends them. If SMTP is down the
business operation is still committed; attempts back off exponentially and end as DEAD after
NOTIFICATION_MAX_ATTEMPTS (Scenario B).
"""
from __future__ import annotations

import logging
import smtplib
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.db import session_scope
from roados.modules.identity.models import User
from roados.modules.notifications.models import (
    Notification,
    NotificationDeliveryAttempt,
    NotificationPreference,
)
from roados.platform import metrics
from roados.platform.auth import Principal
from roados.platform.errors import NotFound, ValidationFailed

log = logging.getLogger(__name__)

CHANNELS = ("IN_APP", "EMAIL", "PUSH")

# Events that e-mail by default (users can opt out per event); all events notify in-app by default.
EMAIL_BY_DEFAULT = {
    "OrganizationApproved", "OrganizationSuspended", "FreightRequestCreated", "FreightOfferAccepted",
    "ShipmentBooked", "ShipmentAssigned", "VehicleBreakdownReported", "ShipmentDelayed", "RoadsideRequestCreated",
    "ProofOfDeliveryUploaded", "InvoiceGenerated", "PaymentRecorded", "DisputeOpened", "DisputeResolved",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _channel_enabled(db: Session, user_id: uuid.UUID, event_type: str, channel: str) -> bool:
    prefs = {(p.event_type, p.channel): p.enabled for p in db.execute(
        select(NotificationPreference).where(NotificationPreference.user_id == user_id,
                                             NotificationPreference.event_type.in_([event_type, "*"]))).scalars()}
    if (event_type, channel) in prefs:
        return prefs[(event_type, channel)]
    if ("*", channel) in prefs:
        return prefs[("*", channel)]
    if channel == "IN_APP":
        return True
    if channel == "EMAIL":
        return event_type in EMAIL_BY_DEFAULT
    return False  # PUSH not configured


def notify_users(db: Session, user_ids: list[uuid.UUID], *, event_type: str, title: str, body: str,
                 source_event_id: uuid.UUID | None = None, org_id: uuid.UUID | None = None, severity: str = "INFO",
                 entity_type: str | None = None, entity_id: str | None = None, link: str | None = None) -> int:
    """Create notifications for users (idempotent per source event) and queue e-mail deliveries per preferences."""
    created = 0
    for uid in dict.fromkeys(user_ids):
        user = db.get(User, uid)
        if user is None or not user.is_active:
            continue
        in_app = _channel_enabled(db, uid, event_type, "IN_APP")
        email = _channel_enabled(db, uid, event_type, "EMAIL")
        if not in_app and not email:
            continue
        row = db.execute(pg_insert(Notification).values(
            id=uuid.uuid4(), user_id=uid, org_id=org_id, event_type=event_type, source_event_id=source_event_id,
            title=title[:200], body=body, severity=severity, entity_type=entity_type, entity_id=entity_id, link=link,
            in_app=in_app, redact_after_send=False,
        ).on_conflict_do_nothing().returning(Notification.id)).first()
        if row is None:
            continue  # already notified for this event
        created += 1
        if email:
            db.add(NotificationDeliveryAttempt(notification_id=row[0], channel="EMAIL", destination=user.email,
                                               status="PENDING", next_attempt_at=_now()))
    return created


def notify_email_address(db: Session, email: str, *, event_type: str, title: str, body: str,
                         source_event_id: uuid.UUID | None = None, org_id: uuid.UUID | None = None,
                         redact_after_send: bool = False) -> None:
    row = db.execute(pg_insert(Notification).values(
        id=uuid.uuid4(), user_id=None, recipient_email=email.lower(), org_id=org_id, event_type=event_type,
        source_event_id=source_event_id, title=title[:200], body=body, severity="INFO", in_app=False,
        redact_after_send=redact_after_send,
    ).on_conflict_do_nothing().returning(Notification.id)).first()
    if row is not None:
        db.add(NotificationDeliveryAttempt(notification_id=row[0], channel="EMAIL", destination=email.lower(),
                                           status="PENDING", next_attempt_at=_now()))


def send_transactional_email(db: Session, user: User, *, subject: str, body: str, kind: str) -> None:
    """Account e-mails (verification, password reset). Body contains a secret link, so it is redacted once sent."""
    n = Notification(user_id=user.id, event_type=kind, title=subject, body=body, in_app=False, redact_after_send=True)
    db.add(n)
    db.flush()
    db.add(NotificationDeliveryAttempt(notification_id=n.id, channel="EMAIL", destination=user.email,
                                       status="PENDING", next_attempt_at=_now()))


def send_email_to_address(db: Session, email: str, *, subject: str, body: str, kind: str) -> None:
    n = Notification(user_id=None, recipient_email=email.lower(), event_type=kind, title=subject, body=body,
                     in_app=False, redact_after_send=True)
    db.add(n)
    db.flush()
    db.add(NotificationDeliveryAttempt(notification_id=n.id, channel="EMAIL", destination=email.lower(),
                                       status="PENDING", next_attempt_at=_now()))


# --------------------------------------------------------------------------------------------- inbox API
def inbox(db: Session, p: Principal, unread_only: bool, limit: int) -> tuple[list[Notification], int]:
    q = select(Notification).where(Notification.user_id == p.user_id, Notification.in_app.is_(True))
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    items = list(db.execute(q.order_by(Notification.created_at.desc()).limit(limit)).scalars())
    unread = db.execute(select(func.count()).select_from(Notification).where(
        Notification.user_id == p.user_id, Notification.in_app.is_(True), Notification.read_at.is_(None))).scalar_one()
    return items, int(unread)


def mark_read(db: Session, p: Principal, ids: list[uuid.UUID] | None) -> int:
    q = update(Notification).where(Notification.user_id == p.user_id, Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_(ids))
    return db.execute(q.values(read_at=_now())).rowcount or 0


def get_preferences(db: Session, p: Principal) -> list[NotificationPreference]:
    return list(db.execute(select(NotificationPreference).where(NotificationPreference.user_id == p.user_id)
                           .order_by(NotificationPreference.event_type, NotificationPreference.channel)).scalars())


def set_preference(db: Session, p: Principal, event_type: str, channel: str, enabled: bool) -> None:
    from roados.platform.event_catalog import CATALOG

    if channel not in CHANNELS:
        raise ValidationFailed("Unknown channel")
    if channel == "PUSH" and enabled:
        raise ValidationFailed("Push notifications are not configured on this deployment", code="CHANNEL_UNAVAILABLE")
    if event_type != "*" and event_type not in CATALOG:
        raise ValidationFailed("Unknown event type")
    db.execute(pg_insert(NotificationPreference).values(
        id=uuid.uuid4(), user_id=p.user_id, event_type=event_type, channel=channel, enabled=enabled)
        .on_conflict_do_update(index_elements=["user_id", "event_type", "channel"], set_={"enabled": enabled}))


def delivery_failures(db: Session, p: Principal, limit: int = 100) -> list[NotificationDeliveryAttempt]:
    p.require("platform:admin")
    return list(db.execute(select(NotificationDeliveryAttempt)
                           .where(NotificationDeliveryAttempt.status.in_(["FAILED", "DEAD"]))
                           .order_by(NotificationDeliveryAttempt.updated_at.desc()).limit(limit)).scalars())


def retry_dead_delivery(db: Session, p: Principal, attempt_id: uuid.UUID) -> None:
    p.require("platform:admin")
    a = db.get(NotificationDeliveryAttempt, attempt_id)
    if a is None:
        raise NotFound("Delivery not found")
    a.status, a.attempts, a.next_attempt_at = "PENDING", 0, _now()


# ------------------------------------------------------------------------------------------- delivery job
def _send_email(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body + "\n\n-- \nRoadOS notifications. Manage preferences in Settings > Notifications.")
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds) as smtp:
        smtp.send_message(msg)


def deliver_pending(limit: int = 50) -> dict[str, int]:
    """Send due deliveries. Safe to run concurrently (SKIP LOCKED)."""
    s = get_settings()
    stats = {"sent": 0, "failed": 0, "dead": 0}
    with session_scope() as db:
        due = db.execute(
            select(NotificationDeliveryAttempt, Notification)
            .join(Notification, Notification.id == NotificationDeliveryAttempt.notification_id)
            .where(NotificationDeliveryAttempt.status.in_(["PENDING", "FAILED"]),
                   or_(NotificationDeliveryAttempt.next_attempt_at.is_(None),
                       NotificationDeliveryAttempt.next_attempt_at <= _now()))
            .order_by(NotificationDeliveryAttempt.next_attempt_at).limit(limit)
            .with_for_update(of=NotificationDeliveryAttempt, skip_locked=True)
        ).all()
        for attempt, notification in due:
            attempt.attempts += 1
            try:
                if attempt.channel != "EMAIL":
                    attempt.status = "SKIPPED"
                    attempt.last_error = f"{attempt.channel} channel not configured"
                    continue
                _send_email(attempt.destination, notification.title, notification.body)
                attempt.status, attempt.sent_at, attempt.next_attempt_at, attempt.last_error = "SENT", _now(), None, None
                if notification.redact_after_send:
                    notification.body = "[content redacted after delivery]"
                stats["sent"] += 1
                metrics.NOTIFICATION_DELIVERIES.labels("EMAIL", "sent").inc()
            except Exception as exc:  # noqa: BLE001 - delivery failures are recorded and retried
                attempt.last_error = repr(exc)[:1000]
                if attempt.attempts >= s.notification_max_attempts:
                    attempt.status, attempt.next_attempt_at = "DEAD", None
                    stats["dead"] += 1
                    metrics.NOTIFICATION_DELIVERIES.labels("EMAIL", "dead").inc()
                    log.error("notification_dead_lettered", extra={"attempt_id": str(attempt.id)})
                else:
                    attempt.status = "FAILED"
                    attempt.next_attempt_at = _now() + timedelta(seconds=s.retry_base_seconds * (2 ** attempt.attempts))
                    stats["failed"] += 1
                    metrics.NOTIFICATION_DELIVERIES.labels("EMAIL", "failed").inc()
    return stats


def delivery_stats(db: Session) -> dict[str, int]:
    rows = db.execute(select(NotificationDeliveryAttempt.status, func.count()).group_by(NotificationDeliveryAttempt.status)).all()
    return {status: int(n) for status, n in rows}
