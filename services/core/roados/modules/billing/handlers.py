"""Billing consumer group."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from roados.modules.billing import service
from roados.platform.events import Event, handles


@handles("billing", "ShipmentCompleted")
def on_completed(db: Session, event: Event) -> None:
    service.invoice_for_shipment(db, uuid.UUID(event.payload["shipment_id"]))


@handles("billing", "DisputeOpened")
def on_dispute(db: Session, event: Event) -> None:
    service.set_hold(db, uuid.UUID(event.payload["shipment_id"]), True, "Dispute open")


@handles("billing", "DisputeResolved")
def on_dispute_resolved(db: Session, event: Event) -> None:
    from roados.modules.shipments import service as shipments

    sid = uuid.UUID(event.payload["shipment_id"])
    s = shipments.get(db, sid)
    if s.status == "CANCELLED":
        service.void_for_shipment(db, sid, "Dispute upheld: shipment cancelled")
    else:
        service.set_hold(db, sid, False, None)
        if s.status == "COMPLETED":
            service.invoice_for_shipment(db, sid)
