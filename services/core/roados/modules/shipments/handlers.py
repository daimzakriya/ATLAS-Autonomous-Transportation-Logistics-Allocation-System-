"""Shipments consumer group: reacts to operational events from other modules."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from roados.modules.shipments import service
from roados.modules.shipments.state import ON_TRIP, SYSTEM, TRANSITIONS, S
from roados.platform.events import Event, handles


@handles("shipments", "VehicleBreakdownReported")
def on_breakdown(db: Session, event: Event) -> None:
    sid = event.payload.get("shipment_id")
    if not sid:
        return
    s = service.get(db, uuid.UUID(sid), lock=True)
    if S(s.status) in ON_TRIP and S.INCIDENT_REPORTED in TRANSITIONS[S(s.status)]:
        service.transition(db, s, S.INCIDENT_REPORTED, actor=SYSTEM,
                           note=f"{event.payload['category'].replace('_', ' ').title()} reported "
                                f"({event.payload['reference']}, severity {event.payload['severity']})",
                           lat=event.payload.get("lat"), lon=event.payload.get("lon"),
                           data={"incident_id": event.payload["incident_id"]})
