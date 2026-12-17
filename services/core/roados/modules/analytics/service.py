"""Analytics: every number is computed from live application records at request time (no hard-coded metrics).
Demo organisations are flagged (is_demo) so the UI can label demo data."""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from roados.platform.auth import Principal
from roados.platform.rbac import OrgType, P


def _one(db: Session, sql: str, **params: Any) -> Any:
    return db.execute(text(sql), params).one()


def _scalar(db: Session, sql: str, **params: Any) -> Any:
    return db.execute(text(sql), params).scalar()


def _status_counts(db: Session, col: str, org: uuid.UUID) -> dict[str, int]:
    return {s: int(n) for s, n in db.execute(text(f"SELECT status, count(*) FROM shipments WHERE {col} = :o GROUP BY status"),  # noqa: S608
                                             {"o": org}).all()}


def carrier_dashboard(db: Session, org: uuid.UUID, days: int) -> dict:
    v = _one(db, """SELECT count(*) total, count(*) FILTER (WHERE status='AVAILABLE') available,
                           count(*) FILTER (WHERE status IN ('IN_TRANSIT','LOADING','UNLOADING')) active,
                           count(*) FILTER (WHERE status='ASSIGNED') assigned,
                           count(*) FILTER (WHERE status='MAINTENANCE') maintenance,
                           count(*) FILTER (WHERE status='BREAKDOWN') breakdown,
                           count(*) FILTER (WHERE status='OUT_OF_SERVICE') out_of_service
                    FROM vehicles WHERE org_id = :o""", o=org)
    statuses = _status_counts(db, "carrier_org_id", org)
    active = sum(n for s, n in statuses.items() if s not in ("COMPLETED", "CANCELLED", "DRAFT", "REQUESTED",
                                                             "QUOTATION_PENDING"))
    completed = _scalar(db, "SELECT count(*) FROM shipments WHERE carrier_org_id=:o AND status='COMPLETED' "
                            "AND completed_at > now() - make_interval(days => :d)", o=org, d=days)
    revenue = _scalar(db, "SELECT COALESCE(sum(total),0) FROM invoices WHERE org_id=:o AND kind='FREIGHT' AND status<>'VOID' "
                          "AND issued_at > now() - make_interval(days => :d)", o=org, d=days)
    expenses = db.execute(text("""SELECT a.code, COALESCE(sum(e.debit - e.credit),0) FROM ledger_entries e
                                  JOIN ledger_accounts a ON a.id = e.account_id
                                  JOIN ledger_transactions t ON t.id = e.transaction_id
                                  WHERE a.org_id = :o AND a.type='EXPENSE' AND t.occurred_at > now() - make_interval(days => :d)
                                  GROUP BY a.code"""), {"o": org, "d": days}).all()
    breakdowns = _scalar(db, "SELECT count(*) FROM incidents WHERE org_id=:o AND reported_at > now() - make_interval(days => :d)",
                         o=org, d=days)
    avg_hours = _scalar(db, """SELECT avg(EXTRACT(EPOCH FROM (actual_delivery_at - actual_pickup_at))/3600) FROM trips
                               WHERE org_id=:o AND status='COMPLETED' AND actual_pickup_at IS NOT NULL
                               AND completed_at > now() - make_interval(days => :d)""", o=org, d=days)
    on_time = _one(db, """SELECT count(*) FILTER (WHERE actual_delivery_at <= planned_delivery_at) ok, count(*) n FROM trips
                          WHERE org_id=:o AND status='COMPLETED' AND completed_at > now() - make_interval(days => :d)""",
                   o=org, d=days)
    util = _scalar(db, """SELECT COALESCE(sum(EXTRACT(EPOCH FROM (LEAST(upper(period), now()) -
                                 GREATEST(lower(period), now() - make_interval(days => :d))))), 0)
                          FROM vehicle_reservations WHERE org_id=:o AND (active OR release_reason='TRIP_COMPLETED')
                          AND period && tstzrange(now() - make_interval(days => :d), now())""", o=org, d=days)
    utilisation = float(util) / (int(v.total) * days * 86400) * 100 if v.total else 0
    delayed = statuses.get("DELAYED", 0)
    open_incidents = _scalar(db, "SELECT count(*) FROM incidents WHERE org_id=:o AND status NOT IN ('RESOLVED','CLOSED','CANCELLED')",
                             o=org)
    return {
        "period_days": days,
        "fleet": {"total": v.total, "available": v.available, "active": v.active, "assigned": v.assigned,
                  "maintenance": v.maintenance, "breakdown": v.breakdown, "out_of_service": v.out_of_service,
                  "utilisation_pct": round(utilisation, 1)},
        "shipments": {"by_status": statuses, "active": active, "delayed": delayed, "completed_in_period": completed,
                      "awaiting_assignment": statuses.get("AWAITING_ASSIGNMENT", 0)},
        "finance": {"revenue": Decimal(revenue), "expenses": {c: Decimal(a) for c, a in expenses},
                    "operating_expenses": sum((Decimal(a) for _, a in expenses), Decimal("0")), "currency": "PKR"},
        "operations": {"breakdowns_in_period": breakdowns, "open_incidents": open_incidents,
                       "avg_delivery_hours": round(float(avg_hours), 1) if avg_hours else None,
                       "on_time_rate_pct": round(on_time.ok / on_time.n * 100, 1) if on_time.n else None,
                       "trips_completed": on_time.n},
        "open_exceptions": _scalar(db, "SELECT count(*) FROM trip_exceptions WHERE org_id=:o AND status<>'RESOLVED'", o=org),
        "open_fleet_alerts": _scalar(db, "SELECT count(*) FROM fleet_alerts WHERE org_id=:o AND status<>'RESOLVED'", o=org),
    }


def shipper_dashboard(db: Session, org: uuid.UUID, days: int) -> dict:
    statuses = _status_counts(db, "shipper_org_id", org)
    pending_quotes = _scalar(db, """SELECT count(*) FROM freight_offers o JOIN freight_requests r ON r.id=o.freight_request_id
                                    WHERE r.shipper_org_id=:o AND r.status='OPEN' AND o.status IN ('SUBMITTED','COUNTERED')""", o=org)
    spend = _scalar(db, "SELECT COALESCE(sum(total),0) FROM invoices WHERE bill_to_org_id=:o AND status<>'VOID' "
                        "AND issued_at > now() - make_interval(days => :d)", o=org, d=days)
    outstanding = _scalar(db, "SELECT COALESCE(sum(total-amount_paid),0) FROM invoices WHERE bill_to_org_id=:o "
                              "AND status IN ('ISSUED','PARTIALLY_PAID','ON_HOLD')", o=org)
    providers = db.execute(text("""
        SELECT o.id, o.name, count(s.id) shipments,
               count(*) FILTER (WHERE t.actual_delivery_at <= t.planned_delivery_at) on_time,
               count(t.id) FILTER (WHERE t.status='COMPLETED') completed,
               (SELECT avg(score) FROM provider_ratings r WHERE r.rated_org_id=o.id) rating
        FROM shipments s JOIN organizations o ON o.id = s.carrier_org_id
        LEFT JOIN trips t ON t.shipment_id = s.id AND t.status='COMPLETED'
        WHERE s.shipper_org_id = :o GROUP BY o.id, o.name ORDER BY shipments DESC LIMIT 10"""), {"o": org}).all()
    active = sum(n for s, n in statuses.items() if s not in ("COMPLETED", "CANCELLED", "DRAFT"))
    return {"period_days": days, "shipments": {"by_status": statuses, "active": active,
                                               "delayed": statuses.get("DELAYED", 0) + statuses.get("INCIDENT_REPORTED", 0),
                                               "completed": statuses.get("COMPLETED", 0),
                                               "awaiting_quotes": statuses.get("REQUESTED", 0) + statuses.get("QUOTATION_PENDING", 0)},
            "pending_quotations": pending_quotes,
            "finance": {"transport_spend": Decimal(spend), "outstanding": Decimal(outstanding), "currency": "PKR"},
            "provider_performance": [{"carrier_org_id": r.id, "name": r.name, "shipments": r.shipments,
                                      "completed": r.completed,
                                      "on_time_rate_pct": round(r.on_time / r.completed * 100, 1) if r.completed else None,
                                      "rating": round(float(r.rating), 2) if r.rating else None} for r in providers]}


def provider_dashboard(db: Session, org: uuid.UUID, days: int) -> dict:
    r = _one(db, """SELECT count(*) FILTER (WHERE status='OFFERED') offered,
                           count(*) FILTER (WHERE status IN ('ACCEPTED','AWAITING_APPROVAL','APPROVED','EN_ROUTE','ARRIVED','IN_PROGRESS')) active,
                           count(*) FILTER (WHERE status='COMPLETED' AND completed_at > now() - make_interval(days => :d)) completed,
                           avg(EXTRACT(EPOCH FROM (responded_at - offered_at))/60) FILTER (WHERE responded_at IS NOT NULL) resp,
                           avg(EXTRACT(EPOCH FROM (arrived_at - responded_at))/60) FILTER (WHERE arrived_at IS NOT NULL) arrive
                    FROM roadside_assignments WHERE provider_org_id=:o""", o=org, d=days)
    revenue = _scalar(db, "SELECT COALESCE(sum(total_amount),0) FROM repair_orders WHERE provider_org_id=:o AND status='APPROVED' "
                          "AND created_at > now() - make_interval(days => :d)", o=org, d=days)
    unpaid = _scalar(db, "SELECT COALESCE(sum(amount),0) FROM settlements WHERE payee_org_id=:o AND status='PENDING'", o=org)
    return {"period_days": days, "jobs": {"incoming": r.offered, "active": r.active, "completed_in_period": r.completed},
            "avg_response_minutes": round(float(r.resp), 1) if r.resp else None,
            "avg_arrival_minutes": round(float(r.arrive), 1) if r.arrive else None,
            "earnings": {"revenue": Decimal(revenue), "pending_settlement": Decimal(unpaid), "currency": "PKR"}}


def platform_dashboard(db: Session, days: int) -> dict:
    orgs = {f"{t}:{s}": int(n) for t, s, n in db.execute(text(
        "SELECT type, status, count(*) FROM organizations WHERE type <> 'PLATFORM' GROUP BY type, status")).all()}
    r = _one(db, """SELECT (SELECT count(*) FROM vehicles) vehicles, (SELECT count(*) FROM drivers) drivers,
                           (SELECT count(*) FROM shipments) shipments, (SELECT count(*) FROM users) users,
                           (SELECT count(*) FROM trips WHERE status='IN_PROGRESS') active_trips,
                           (SELECT count(*) FROM incidents WHERE reported_at > now() - make_interval(days => :d)) incidents,
                           (SELECT count(*) FROM freight_requests WHERE status='OPEN') open_freight,
                           (SELECT count(*) FROM organizations WHERE status='PENDING_VERIFICATION') pending_orgs,
                           (SELECT count(*) FROM disputes WHERE status IN ('OPEN','UNDER_REVIEW')) open_disputes,
                           (SELECT COALESCE(sum(total),0) FROM invoices WHERE status<>'VOID' AND issued_at > now() - make_interval(days => :d)) gmv,
                           (SELECT count(*) FROM organizations WHERE is_demo) demo_orgs""", d=days)
    gps = _one(db, """SELECT count(*) n, count(*) FILTER (WHERE source='SIMULATED') sim FROM vehicle_locations
                      WHERE received_at > now() - interval '1 hour'""")
    return {"period_days": days, "organizations": orgs, "totals": {"users": r.users, "vehicles": r.vehicles,
                                                                    "drivers": r.drivers, "shipments": r.shipments},
            "active_trips": r.active_trips, "incidents_in_period": r.incidents, "open_freight_requests": r.open_freight,
            "pending_verifications": r.pending_orgs, "open_disputes": r.open_disputes,
            "invoiced_value": Decimal(r.gmv), "demo_organisations": r.demo_orgs,
            "gps_points_last_hour": {"total": gps.n, "simulated": gps.sim}}


def dashboard(db: Session, p: Principal, days: int) -> dict:
    p.require(P.ANALYTICS_READ)
    if p.is_platform_admin and p.org_type == OrgType.PLATFORM:
        return {"kind": "PLATFORM", **platform_dashboard(db, days)}
    org = p.require_org()
    is_demo = bool(_scalar(db, "SELECT is_demo FROM organizations WHERE id=:o", o=org))
    data = {OrgType.CARRIER: carrier_dashboard, OrgType.SHIPPER: shipper_dashboard,
            OrgType.ROADSIDE_PROVIDER: provider_dashboard}[p.org_type](db, org, days)  # type: ignore[index]
    return {"kind": p.org_type.value, "is_demo_data": is_demo, **data}  # type: ignore[union-attr]


def recent_activity(db: Session, p: Principal, limit: int) -> list[dict]:
    p.require(P.ANALYTICS_READ)
    org = p.require_org()
    rows = db.execute(text("""
        SELECT e.occurred_at, e.title, e.kind, s.reference, s.id shipment_id, e.to_status
        FROM shipment_events e JOIN shipments s ON s.id = e.shipment_id
        WHERE s.shipper_org_id = :o OR s.carrier_org_id = :o
        ORDER BY e.occurred_at DESC LIMIT :n"""), {"o": org, "n": limit}).all()
    return [{"occurred_at": r.occurred_at, "title": r.title, "kind": r.kind, "reference": r.reference,
             "shipment_id": r.shipment_id, "status": r.to_status} for r in rows]
