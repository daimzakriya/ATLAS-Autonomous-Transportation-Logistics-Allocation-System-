"""Platform operations: audit logs, users, system health, dead letters, routing reference data."""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.models import AuditLog, ConsumerFailure
from roados.platform.rbac import P
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1", tags=["platform-admin"])


@router.get("/audit-logs", summary="Organisation audit trail (platform admins: all tenants)")
def audit_logs(entity_type: str | None = None, entity_id: str | None = None, action: str | None = None,
               org_id: uuid.UUID | None = None, since: datetime | None = None, limit: int = Query(default=100, le=500),
               p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    p.require(P.AUDIT_READ)
    q = select(AuditLog)
    if p.is_platform_admin:
        if org_id:
            q = q.where(AuditLog.org_id == org_id)
    else:
        q = q.where(AuditLog.org_id == p.require_org())
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if action:
        q = q.where(AuditLog.action.ilike(f"{action}%"))
    if since:
        q = q.where(AuditLog.occurred_at >= since)
    rows = db.execute(q.order_by(AuditLog.occurred_at.desc()).limit(limit)).scalars().all()
    from roados.modules.identity.models import User

    names = dict(db.execute(select(User.id, User.email).where(User.id.in_({r.actor_user_id for r in rows if r.actor_user_id}))).all())
    return [{"id": r.id, "occurred_at": r.occurred_at, "org_id": r.org_id, "actor": names.get(r.actor_user_id, r.actor_type),
             "actor_type": r.actor_type, "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id,
             "changes": r.changes, "ip_address": r.ip_address, "correlation_id": r.correlation_id} for r in rows]


@router.get("/admin/users")
def users(q: str | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    p.require(P.PLATFORM_ADMIN)
    sql = """SELECT u.id, u.email, u.full_name, u.is_active, u.email_verified_at, u.last_login_at, u.created_at,
                    COALESCE(json_agg(json_build_object('org', o.name, 'type', o.type, 'roles',
                       (SELECT array_agg(role_code) FROM member_roles WHERE member_id = m.id)))
                       FILTER (WHERE o.id IS NOT NULL), '[]') memberships
             FROM users u LEFT JOIN organization_members m ON m.user_id = u.id AND m.status='ACTIVE'
             LEFT JOIN organizations o ON o.id = m.org_id
             WHERE (CAST(:q AS text) IS NULL OR u.email ILIKE '%' || :q || '%' OR u.full_name ILIKE '%' || :q || '%')
             GROUP BY u.id ORDER BY u.created_at DESC LIMIT 300"""
    return [dict(r._mapping) for r in db.execute(text(sql), {"q": q})]


@router.post("/admin/users/{user_id}/active")
def set_active(user_id: uuid.UUID, active: bool, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.identity.models import User
    from roados.modules.identity.service import ensure_not_self
    from roados.platform.errors import NotFound
    from roados.platform.tx import audit

    p.require(P.PLATFORM_ADMIN)
    ensure_not_self(p, user_id)
    u = db.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    u.is_active = active
    if not active:
        db.execute(text("UPDATE sessions SET revoked_at=now(), revoked_reason='ADMIN_DISABLED' WHERE user_id=:u AND revoked_at IS NULL"),
                   {"u": user_id})
    audit(db, p, "user.activated" if active else "user.deactivated", "user", user_id)
    commit(db)
    return {"id": user_id, "is_active": active}


@router.get("/admin/system-health", summary="Service health, event pipeline and data-plane status")
def system_health(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.notifications.service import delivery_stats
    from roados.modules.routing.service import provider_status
    from roados.platform.events import outbox_backlog
    from roados.platform.redis_client import redis_available

    p.require(P.PLATFORM_ADMIN)
    s = get_settings()
    kafka = {"configured": s.event_bus == "kafka", "reachable": None}
    if s.event_bus == "kafka":
        try:
            from confluent_kafka.admin import AdminClient

            AdminClient({"bootstrap.servers": s.kafka_bootstrap_servers}).list_topics(timeout=3)
            kafka["reachable"] = True
        except Exception:  # noqa: BLE001
            kafka["reachable"] = False
    failures = dict(db.execute(select(ConsumerFailure.status, func.count()).group_by(ConsumerFailure.status)).all())
    oldest = db.execute(text("SELECT EXTRACT(EPOCH FROM now() - min(occurred_at)) FROM outbox_events WHERE published_at IS NULL")).scalar()
    sagas = dict(db.execute(text("SELECT status, count(*) FROM saga_instances GROUP BY status")).all())
    from roados.modules.tracking.service import simulation_active

    return {"database": True, "redis": redis_available(), "event_bus": s.event_bus, "kafka": kafka,
            "outbox": {"backlog": outbox_backlog(db), "oldest_unpublished_seconds": round(float(oldest), 1) if oldest else 0},
            "consumer_failures": failures, "notification_deliveries": delivery_stats(db), "sagas": sagas,
            "routing": provider_status(), "simulation": simulation_active(db, None),
            "gps_partitions": [r[0] for r in db.execute(text(
                "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid JOIN pg_class p ON p.oid=i.inhparent "
                "WHERE p.relname='vehicle_locations' ORDER BY 1"))]}


@router.get("/admin/dead-letters")
def dead_letters(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.notifications.service import delivery_failures

    p.require(P.PLATFORM_ADMIN)
    events = db.execute(select(ConsumerFailure).where(ConsumerFailure.status.in_(("DEAD", "RETRYING")))
                        .order_by(ConsumerFailure.updated_at.desc()).limit(200)).scalars().all()
    return {"events": [{"id": f.id, "consumer": f.consumer, "event_id": f.event_id, "event_type": f.event_type,
                        "status": f.status, "attempts": f.attempts, "last_error": f.last_error,
                        "next_attempt_at": f.next_attempt_at, "updated_at": f.updated_at} for f in events],
            "notifications": [{"id": a.id, "channel": a.channel, "destination": a.destination, "status": a.status,
                               "attempts": a.attempts, "last_error": a.last_error, "updated_at": a.updated_at}
                              for a in delivery_failures(db, p)]}


@router.post("/admin/dead-letters/{consumer}/{event_id}/replay")
def replay(consumer: str, event_id: uuid.UUID, p: Principal = Depends(current_principal)) -> dict:
    from roados.platform.events import replay_dead_letter

    p.require(P.PLATFORM_ADMIN)
    return {"outcome": replay_dead_letter(consumer, event_id)}


@router.post("/admin/notification-deliveries/{attempt_id}/retry")
def retry_delivery(attempt_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.modules.notifications.service import retry_dead_delivery

    retry_dead_delivery(db, p, attempt_id)
    commit(db)
    return {"status": "PENDING"}


@router.get("/reference/cities", tags=["routing"])
def cities() -> list[dict]:
    from roados.modules.routing.service import known_cities

    return known_cities()


@router.get("/routing/routes", tags=["routing"], summary="Route + alternatives with distance and ETA basis (no live traffic)")
def routes(from_lat: float, from_lon: float, to_lat: float, to_lon: float, alternatives: int = Query(default=2, ge=0, le=3),
           p: Principal = Depends(current_principal)) -> dict:
    from roados.modules.routing.service import calculate_routes, provider_status

    rs = calculate_routes(from_lat, from_lon, to_lat, to_lon, alternatives)
    return {"routes": [r.to_dict() for r in rs], "provider": provider_status()}


@router.get("/events/catalog", tags=["events"])
def catalog() -> list[dict]:
    from roados.platform.event_catalog import CATALOG

    return [{"name": e.name, "version": e.version, "producer": e.producer, "consumers": list(e.consumers),
             "description": e.description, "schema": e.schema} for e in CATALOG.values()]
