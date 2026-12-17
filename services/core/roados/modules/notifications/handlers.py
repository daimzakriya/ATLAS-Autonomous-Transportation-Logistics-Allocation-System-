"""Notifications consumer group: maps domain events to recipients, titles and links."""
from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from roados.modules.notifications.service import notify_email_address, notify_users
from roados.modules.organizations.service import member_user_ids
from roados.platform.events import Event, handles

OPS = {"ORG_OWNER", "ORG_ADMIN", "DISPATCHER"}
FLEET = {"ORG_OWNER", "ORG_ADMIN", "FLEET_MANAGER", "DISPATCHER"}
SHIPPER = {"ORG_OWNER", "ORG_ADMIN", "SHIPPER_USER"}
FINANCE = {"ORG_OWNER", "ORG_ADMIN", "FINANCE"}
PROVIDER = {"ORG_OWNER", "ORG_ADMIN", "TECHNICIAN"}
OWNERS = {"ORG_OWNER", "ORG_ADMIN"}


def _uuid(x: Any) -> uuid.UUID | None:
    return uuid.UUID(x) if x else None


def _send(db: Session, event: Event, org: Any, roles: set[str] | None, title: str, body: str, *, severity: str = "INFO",
          entity: tuple[str, Any] | None = None, link: str | None = None) -> None:
    oid = _uuid(org) if not isinstance(org, uuid.UUID) else org
    if oid is None:
        return
    notify_users(db, member_user_ids(db, oid, roles), event_type=event.event_type, title=title, body=body,
                 source_event_id=event.event_id, org_id=oid, severity=severity,
                 entity_type=entity[0] if entity else None, entity_id=str(entity[1]) if entity else None, link=link)


def _platform_admins(db: Session) -> list[uuid.UUID]:
    from sqlalchemy import text

    return list(db.execute(text("""SELECT DISTINCT m.user_id FROM organization_members m
                                   JOIN member_roles r ON r.member_id = m.id WHERE r.role_code = 'PLATFORM_ADMIN'
                                   AND m.status = 'ACTIVE'""")).scalars())


H: dict[str, Callable[[Session, Event, dict], None]] = {}


def on(*names: str):  # type: ignore[no-untyped-def]
    def deco(fn):  # type: ignore[no-untyped-def]
        for n in names:
            H[n] = fn
        return fn
    return deco


@on("OrganizationCreated")
def _org_created(db, e, p):  # type: ignore[no-untyped-def]
    notify_users(db, _platform_admins(db), event_type=e.event_type, title=f"New {p['type'].lower().replace('_', ' ')} awaiting verification",
                 body=f"{p['name']} registered and is pending verification.", source_event_id=e.event_id,
                 entity_type="organization", entity_id=p["org_id"], link=f"/admin/organizations/{p['org_id']}")


@on("OrganizationApproved")
def _org_approved(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["org_id"], OWNERS, "Your organisation is verified", "You can now use the RoadOS marketplace and operations.")


@on("OrganizationSuspended")
def _org_suspended(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["org_id"], OWNERS, "Your organisation was suspended", p.get("reason") or "", severity="CRITICAL")


@on("FreightRequestCreated")
def _freight(db, e, p):  # type: ignore[no-untyped-def]
    for cid in p["eligible_carrier_ids"]:
        _send(db, e, cid, OPS, f"New freight: {p.get('pickup_city')} → {p.get('delivery_city')}",
              f"{p.get('shipment_reference')}: {p.get('weight_kg')} kg, {str(p.get('vehicle_category', '')).replace('_', ' ').lower()}. Submit a quotation.",
              entity=("freight_request", p["freight_request_id"]), link=f"/marketplace/{p['freight_request_id']}")


@on("FreightOfferSubmitted")
def _offer(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, "New quotation received" if p.get("revision", 1) == 1 else "Quotation revised",
          f"{p['amount']} {p.get('currency', 'PKR')} for your freight request.",
          entity=("freight_request", p["freight_request_id"]), link=f"/marketplace/{p['freight_request_id']}")


@on("FreightOfferCountered")
def _counter(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], OPS, "Shipper requested a better price",
          f"Counter-offer: {p.get('counter_amount')} PKR.", entity=("freight_offer", p["offer_id"]))


@on("FreightOfferAccepted")
def _accepted(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], OPS | {"FINANCE"}, "Your quotation was accepted",
          f"Booking confirmed at {p['amount']} {p.get('currency', 'PKR')}. Assign a truck and driver.",
          entity=("shipment", p["shipment_id"]), link=f"/dispatch?shipment={p['shipment_id']}")
    for cid in p.get("rejected_carrier_ids", []):
        _send(db, e, cid, OPS, "Quotation not selected", "The shipper accepted another quotation.")


@on("ShipmentBooked")
def _booked(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, f"Booking confirmed: {p.get('reference')}",
          f"Agreed price {p.get('agreed_price')} PKR.", entity=("shipment", p["shipment_id"]), link=f"/shipments/{p['shipment_id']}")


@on("ShipmentAssigned")
def _assigned(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, "Truck and driver assigned", "Your shipment has been dispatched.",
          entity=("shipment", p["shipment_id"]), link=f"/shipments/{p['shipment_id']}")
    if p.get("driver_user_id"):
        notify_users(db, [uuid.UUID(p["driver_user_id"])], event_type=e.event_type, title="New job assigned",
                     body="Open the driver app to review and accept the job.", source_event_id=e.event_id,
                     org_id=_uuid(p["carrier_org_id"]), entity_type="trip", entity_id=p["trip_id"],
                     link=f"/driver/jobs/{p['trip_id']}")


@on("DriverAssignmentAccepted")
def _drv_ok(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], {"DISPATCHER"}, "Driver accepted the job", "", entity=("trip", p["trip_id"]),
          link=f"/trips/{p['trip_id']}")


@on("DriverAssignmentRejected")
def _drv_no(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], OPS, "Driver declined a job", p.get("reason", ""), severity="WARNING",
          entity=("shipment", p["shipment_id"]), link=f"/dispatch?shipment={p['shipment_id']}")


@on("TripStarted")
def _trip_started(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, "Truck is on its way to pickup", "", entity=("shipment", p["shipment_id"]),
          link=f"/shipments/{p['shipment_id']}")


@on("PickupCompleted")
def _pickup(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, "Cargo picked up", "Your shipment is now in transit.",
          entity=("shipment", p["shipment_id"]), link=f"/shipments/{p['shipment_id']}")
    _recipient(db, e, p["shipment_id"], "Your shipment is on its way")


@on("DeliveryCompleted")
def _delivered(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, "Shipment delivered", "Proof of delivery will follow.",
          entity=("shipment", p["shipment_id"]), link=f"/shipments/{p['shipment_id']}")
    _recipient(db, e, p["shipment_id"], "Your shipment has been delivered")


def _recipient(db: Session, e: Event, shipment_id: str, title: str) -> None:
    from roados.modules.shipments import service as shipments

    s = shipments.get(db, uuid.UUID(shipment_id))
    if s.recipient_email:
        notify_email_address(db, s.recipient_email, event_type=e.event_type, title=f"{title} ({s.reference})",
                             body=f"Track your shipment: {shipments.tracking_url(s)}", source_event_id=e.event_id,
                             org_id=s.shipper_org_id)


@on("ProofOfDeliveryUploaded")
def _pod(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["shipper_org_id"], SHIPPER, "Proof of delivery ready for review",
          "Review and confirm the delivery to complete the shipment.", entity=("shipment", p["shipment_id"]),
          link=f"/shipments/{p['shipment_id']}")


@on("ShipmentCompleted")
def _completed(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], FINANCE | {"DISPATCHER"}, f"{p.get('reference')} completed",
          "Delivery confirmed by the shipper; the invoice is being issued.", entity=("shipment", p["shipment_id"]),
          link=f"/shipments/{p['shipment_id']}")


@on("ShipmentCancelled")
def _cancelled(db, e, p):  # type: ignore[no-untyped-def]
    if p.get("carrier_org_id"):
        _send(db, e, p["carrier_org_id"], OPS, f"{p.get('reference')} cancelled", p.get("reason") or "",
              severity="WARNING", entity=("shipment", p["shipment_id"]))


@on("RouteDeviationDetected", "StationaryVehicleDetected", "GpsSignalLost")
def _tracking(db, e, p):  # type: ignore[no-untyped-def]
    title = {"RouteDeviationDetected": f"Route deviation ({p.get('distance_from_route_m')} m off route)",
             "StationaryVehicleDetected": f"Vehicle stationary {p.get('stationary_minutes')} min in transit",
             "GpsSignalLost": f"GPS signal lost for {p.get('silent_minutes')} min"}[e.event_type]
    _send(db, e, p["carrier_org_id"], {"DISPATCHER", "ORG_OWNER"}, title, "Review the trip in the control tower.",
          severity="WARNING", entity=("trip", p["trip_id"]), link=f"/control-tower?trip={p['trip_id']}")


@on("ShipmentDelayed")
def _delayed(db, e, p):  # type: ignore[no-untyped-def]
    body = f"Estimated {p['delay_minutes']} min late ({str(p.get('eta_basis', '')).replace('_', ' ').lower()})."
    _send(db, e, p["carrier_org_id"], {"DISPATCHER", "ORG_OWNER"}, "Shipment running late", body, severity="WARNING",
          entity=("trip", p["trip_id"]), link=f"/control-tower?trip={p['trip_id']}")
    _send(db, e, p["shipper_org_id"], SHIPPER, "Your shipment is delayed", body, severity="WARNING",
          entity=("shipment", p["shipment_id"]), link=f"/shipments/{p['shipment_id']}")


@on("VehicleBreakdownReported")
def _breakdown(db, e, p):  # type: ignore[no-untyped-def]
    sev = "CRITICAL" if p["severity"] in ("CRITICAL", "HIGH") else "WARNING"
    roles = FLEET | ({"ORG_OWNER"} if p["severity"] == "CRITICAL" else set())
    _send(db, e, p["carrier_org_id"], roles, f"{p['reference']}: {p['category'].replace('_', ' ').title()} ({p['severity']})",
          "A driver reported an incident. Open the incident to arrange roadside assistance.", severity=sev,
          entity=("incident", p["incident_id"]), link=f"/incidents/{p['incident_id']}")


@on("RoadsideRequestCreated")
def _roadside_req(db, e, p):  # type: ignore[no-untyped-def]
    for oid in p["provider_org_ids"]:
        _send(db, e, oid, PROVIDER, f"New roadside job: {p['service_category'].replace('_', ' ').lower()}",
              "Accept with your ETA and quote.", severity="WARNING", entity=("incident", p["incident_id"]),
              link="/provider/jobs")


@on("RoadsideProviderAssigned")
def _roadside_assigned(db, e, p):  # type: ignore[no-untyped-def]
    extra = " Quote exceeds your approval limit — approval required." if p.get("requires_approval") else ""
    _send(db, e, p["carrier_org_id"], {"DISPATCHER", "ORG_OWNER"}, f"Provider accepted: ETA {p['eta_minutes']} min",
          f"Roadside provider is assigned.{extra}", severity="WARNING" if extra else "INFO",
          entity=("incident", p["incident_id"]), link=f"/incidents/{p['incident_id']}")


@on("RoadsideJobStatusChanged")
def _roadside_status(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], {"DISPATCHER"}, f"Roadside job: {p['status'].replace('_', ' ').lower()}", "",
          entity=("incident", p["incident_id"]), link=f"/incidents/{p['incident_id']}")


@on("RepairCompleted")
def _repair(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], {"DISPATCHER", "FLEET_MANAGER", "ORG_OWNER"}, "Roadside service completed",
          f"Charges {p['total_amount']} {p.get('currency', 'PKR')}. Vehicle operational: {'yes' if p['vehicle_operational'] else 'no'}.",
          entity=("incident", p["incident_id"]), link=f"/incidents/{p['incident_id']}")


@on("IncidentResolved")
def _resolved(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], {"DISPATCHER", "FLEET_MANAGER"}, "Incident resolved",
          p["resolution"].replace("_", " ").lower(), entity=("incident", p["incident_id"]))


@on("VehicleReassigned")
def _reassigned(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["carrier_org_id"], {"DISPATCHER", "ORG_OWNER"}, "Load reassigned to another vehicle", p["reason"],
          entity=("trip", p["new_trip_id"]), link=f"/trips/{p['new_trip_id']}")


@on("MaintenanceAlertRaised")
def _alert(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["org_id"], {"FLEET_MANAGER", "ORG_OWNER"}, p["kind"].replace("_", " ").title(), p["message"],
          severity="WARNING", entity=("fleet_alert", p["alert_id"]), link="/maintenance")


@on("InvoiceGenerated")
def _invoice(db, e, p):  # type: ignore[no-untyped-def]
    _send(db, e, p["issuer_org_id"], FINANCE, f"Invoice {p['number']} issued", f"Total {p['total']} {p['currency']}.",
          entity=("invoice", p["invoice_id"]), link=f"/finance/invoices/{p['invoice_id']}")
    if p.get("bill_to_org_id"):
        _send(db, e, p["bill_to_org_id"], FINANCE | {"SHIPPER_USER"}, f"New invoice {p['number']}",
              f"Amount due {p['total']} {p['currency']}.", entity=("invoice", p["invoice_id"]),
              link=f"/finance/invoices/{p['invoice_id']}")


@on("PaymentRecorded")
def _payment(db, e, p):  # type: ignore[no-untyped-def]
    sim = " (simulated)" if p.get("is_simulated") else ""
    _send(db, e, p["org_id"], FINANCE, f"{p['kind'].title()} recorded{sim}", f"{p['amount']} {p['currency']}.",
          entity=("invoice", p["invoice_id"]), link=f"/finance/invoices/{p['invoice_id']}")


@on("DisputeOpened", "DisputeResolved")
def _dispute(db, e, p):  # type: ignore[no-untyped-def]
    from roados.modules.shipments import service as shipments

    s = shipments.get(db, uuid.UUID(p["shipment_id"]))
    title = "Dispute opened" if e.event_type == "DisputeOpened" else f"Dispute {p.get('outcome', '').lower()}"
    for oid in {s.shipper_org_id, s.carrier_org_id} - {None}:
        _send(db, e, oid, OWNERS | {"FINANCE"}, f"{title}: {s.reference}", "", severity="WARNING",
              entity=("shipment", s.id), link=f"/shipments/{s.id}")
    if e.event_type == "DisputeOpened":
        notify_users(db, _platform_admins(db), event_type=e.event_type, title=f"Dispute to review: {s.reference}",
                     body=p.get("category", ""), source_event_id=e.event_id, entity_type="shipment", entity_id=str(s.id),
                     link="/admin/disputes")


@handles("notifications", *H.keys())
def dispatch(db: Session, event: Event) -> None:
    H[event.event_type](db, event, event.payload)
