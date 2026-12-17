"""Dispatch consumer group: turns tracking/fleet/shipment events into trip exceptions and trip changes."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from roados.modules.dispatch import service
from roados.platform.events import Event, handles


@handles("dispatch", "ShipmentCancelled")
def on_cancelled(db: Session, event: Event) -> None:
    service.on_shipment_cancelled(db, uuid.UUID(event.payload["shipment_id"]), event.payload.get("reason") or "")


_TRACKING = {
    "RouteDeviationDetected": ("ROUTE_DEVIATION", "HIGH",
                               lambda p: f"Route deviation: {p['distance_from_route_m']} m off the planned route"),
    "StationaryVehicleDetected": ("STATIONARY", "MEDIUM",
                                  lambda p: f"Vehicle stationary for {p.get('stationary_minutes', '?')} min in transit"),
    "GpsSignalLost": ("GPS_LOST", "MEDIUM", lambda p: f"No GPS update for {p.get('silent_minutes', '?')} min"),
}


@handles("dispatch", *_TRACKING.keys())
def on_tracking_exception(db: Session, event: Event) -> None:
    type_, severity, title = _TRACKING[event.event_type]
    trip = service.get_trip(db, uuid.UUID(event.payload["trip_id"]))
    if trip.status not in ("IN_PROGRESS", "PAUSED"):
        return
    service.open_exception(db, trip, type_, f"{trip.reference}: {title(event.payload)}", severity,
                           {k: v for k, v in event.payload.items() if k not in ("trip_id", "carrier_org_id")})


@handles("dispatch", "VehicleStatusChanged")
def on_vehicle_status(db: Session, event: Event) -> None:
    """Dynamic dispatch: a vehicle became unavailable -> flag every affected active trip for the dispatcher.
    Nothing is reassigned automatically (reassignment needs a dispatcher's confirmation)."""
    to = event.payload["to_status"]
    if to not in ("MAINTENANCE", "BREAKDOWN", "OUT_OF_SERVICE"):
        return
    from sqlalchemy import select

    from roados.modules.dispatch.models import TRIP_ACTIVE_STATUSES, Trip

    trips = db.execute(select(Trip).where(Trip.vehicle_id == uuid.UUID(event.payload["vehicle_id"]),
                                          Trip.status.in_(TRIP_ACTIVE_STATUSES))).scalars().all()
    for trip in trips:
        kind = "BREAKDOWN" if to == "BREAKDOWN" else "VEHICLE_UNAVAILABLE"
        service.open_exception(db, trip, kind, f"{trip.reference}: vehicle is {to.replace('_', ' ').lower()}",
                               "HIGH", {"vehicle_status": to, "reason": event.payload.get("reason"),
                                        "action": "Review reassignment options"})
