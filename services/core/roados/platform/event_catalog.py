"""Event catalogue: every domain event RoadOS publishes, with its payload contract.

This module is the source of truth. `scripts/gen_docs.py` renders it to docs/architecture/EVENTS.md and to JSON
Schemas in packages/shared-contracts/events/. Payloads are validated on emit, so a producer cannot publish an event
that violates its contract.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

UUID = {"type": "string", "format": "uuid"}
STR = {"type": "string"}
NUM_STR = {"type": "string", "pattern": r"^-?\d+(\.\d+)?$"}  # decimals travel as strings, never floats
INT = {"type": "integer"}
NUM = {"type": "number"}
BOOL = {"type": "boolean"}
TS = {"type": "string", "format": "date-time"}
NULLABLE_UUID = {"type": ["string", "null"]}


@dataclass(frozen=True)
class EventDef:
    name: str
    producer: str
    description: str
    properties: dict[str, Any]
    required: tuple[str, ...]
    version: int = 1
    consumers: tuple[str, ...] = field(default_factory=tuple)

    @property
    def schema(self) -> dict[str, Any]:
        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": f"{self.name} v{self.version}",
            "type": "object",
            "properties": self.properties,
            "required": list(self.required),
            "additionalProperties": True,
        }


_EVENTS: list[EventDef] = [
    EventDef("UserRegistered", "identity", "A user account was created.",
             {"user_id": UUID, "email": STR}, ("user_id", "email"), consumers=("notifications",)),
    EventDef("OrganizationCreated", "organizations", "An organisation registered and awaits verification.",
             {"org_id": UUID, "name": STR, "type": STR}, ("org_id", "name", "type"), consumers=("notifications",)),
    EventDef("OrganizationApproved", "organizations", "A platform administrator approved an organisation.",
             {"org_id": UUID, "name": STR}, ("org_id",), consumers=("notifications",)),
    EventDef("OrganizationSuspended", "organizations", "An organisation was suspended.",
             {"org_id": UUID, "reason": STR}, ("org_id",), consumers=("notifications",)),
    EventDef("FreightRequestCreated", "freight", "A shipment was published to the marketplace.",
             {"freight_request_id": UUID, "shipment_id": UUID, "shipment_reference": STR, "pickup_city": STR,
              "delivery_city": STR, "vehicle_category": STR, "weight_kg": NUM_STR,
              "eligible_carrier_ids": {"type": "array", "items": UUID}},
             ("freight_request_id", "shipment_id", "eligible_carrier_ids"), consumers=("notifications",)),
    EventDef("FreightOfferSubmitted", "freight", "A carrier submitted or revised a quotation.",
             {"offer_id": UUID, "freight_request_id": UUID, "shipment_id": UUID, "carrier_org_id": UUID,
              "shipper_org_id": UUID, "amount": NUM_STR, "currency": STR, "revision": INT},
             ("offer_id", "freight_request_id", "carrier_org_id", "shipper_org_id", "amount"),
             consumers=("notifications",)),
    EventDef("FreightOfferCountered", "freight", "The shipper asked a carrier to improve its quotation.",
             {"offer_id": UUID, "carrier_org_id": UUID, "counter_amount": NUM_STR},
             ("offer_id", "carrier_org_id"), consumers=("notifications",)),
    EventDef("FreightOfferAccepted", "freight", "The shipper accepted a quotation; other offers were closed.",
             {"offer_id": UUID, "booking_id": UUID, "shipment_id": UUID, "carrier_org_id": UUID,
              "shipper_org_id": UUID, "amount": NUM_STR, "currency": STR,
              "rejected_offer_ids": {"type": "array", "items": UUID},
              "rejected_carrier_ids": {"type": "array", "items": UUID}},
             ("offer_id", "booking_id", "shipment_id", "carrier_org_id", "amount"), consumers=("notifications",)),
    EventDef("ShipmentBooked", "shipments", "A shipment has a confirmed carrier and price and awaits dispatch.",
             {"shipment_id": UUID, "reference": STR, "carrier_org_id": UUID, "shipper_org_id": UUID,
              "agreed_price": NUM_STR, "source": STR},
             ("shipment_id", "carrier_org_id", "shipper_org_id"), consumers=("notifications",)),
    EventDef("ShipmentStatusChanged", "shipments", "Any legal shipment state transition (timeline feed).",
             {"shipment_id": UUID, "reference": STR, "from_status": STR, "to_status": STR,
              "shipper_org_id": UUID, "carrier_org_id": NULLABLE_UUID},
             ("shipment_id", "from_status", "to_status"), consumers=("analytics",)),
    EventDef("ShipmentAssigned", "dispatch", "A vehicle and driver were reserved and a trip created.",
             {"trip_id": UUID, "shipment_id": UUID, "vehicle_id": UUID, "driver_id": UUID, "carrier_org_id": UUID,
              "shipper_org_id": UUID, "driver_user_id": NULLABLE_UUID},
             ("trip_id", "shipment_id", "vehicle_id", "driver_id"), consumers=("notifications",)),
    EventDef("DriverAssignmentAccepted", "dispatch", "The driver accepted the trip.",
             {"trip_id": UUID, "shipment_id": UUID, "driver_id": UUID, "carrier_org_id": UUID},
             ("trip_id", "driver_id"), consumers=("notifications",)),
    EventDef("DriverAssignmentRejected", "dispatch", "The driver rejected the trip; the load needs reassignment.",
             {"trip_id": UUID, "shipment_id": UUID, "driver_id": UUID, "carrier_org_id": UUID, "reason": STR},
             ("trip_id", "driver_id"), consumers=("notifications",)),
    EventDef("TripStarted", "dispatch", "The trip started; tracking session opened.",
             {"trip_id": UUID, "shipment_id": UUID, "vehicle_id": UUID, "carrier_org_id": UUID,
              "shipper_org_id": UUID},
             ("trip_id", "vehicle_id"), consumers=("notifications",)),
    EventDef("PickupCompleted", "shipments", "Cargo was loaded and the shipment is picked up.",
             {"shipment_id": UUID, "trip_id": NULLABLE_UUID, "shipper_org_id": UUID, "carrier_org_id": UUID},
             ("shipment_id",), consumers=("notifications",)),
    EventDef("VehicleReassigned", "dispatch", "A load was moved to a different vehicle/driver.",
             {"trip_id": UUID, "new_trip_id": UUID, "shipment_id": UUID, "old_vehicle_id": UUID,
              "new_vehicle_id": UUID, "reason": STR, "carrier_org_id": UUID},
             ("trip_id", "new_trip_id", "shipment_id"), consumers=("notifications",)),
    EventDef("VehicleLocationUpdated", "tracking", "Aggregated: latest accepted position for a vehicle (sampled).",
             {"vehicle_id": UUID, "trip_id": NULLABLE_UUID, "lat": NUM, "lon": NUM, "recorded_at": TS, "source": STR},
             ("vehicle_id", "lat", "lon", "recorded_at", "source")),
    EventDef("RouteDeviationDetected", "tracking", "Vehicle stayed off the planned route beyond thresholds.",
             {"trip_id": UUID, "shipment_id": UUID, "vehicle_id": UUID, "carrier_org_id": UUID,
              "distance_from_route_m": INT, "off_route_seconds": INT, "lat": NUM, "lon": NUM},
             ("trip_id", "vehicle_id", "distance_from_route_m"), consumers=("dispatch", "notifications")),
    EventDef("StationaryVehicleDetected", "tracking", "Vehicle in transit has not moved beyond thresholds.",
             {"trip_id": UUID, "shipment_id": UUID, "vehicle_id": UUID, "carrier_org_id": UUID,
              "stationary_minutes": INT, "lat": NUM, "lon": NUM},
             ("trip_id", "vehicle_id"), consumers=("dispatch", "notifications")),
    EventDef("GpsSignalLost", "tracking", "No GPS update for an active trip within the configured window.",
             {"trip_id": UUID, "shipment_id": UUID, "vehicle_id": UUID, "carrier_org_id": UUID,
              "last_point_at": {"type": ["string", "null"]}, "silent_minutes": INT},
             ("trip_id", "vehicle_id"), consumers=("dispatch", "notifications")),
    EventDef("GeofenceEntered", "tracking", "Vehicle entered a pickup/delivery geofence.",
             {"trip_id": UUID, "vehicle_id": UUID, "geofence_id": UUID, "kind": STR, "carrier_org_id": UUID},
             ("trip_id", "vehicle_id", "geofence_id", "kind"), consumers=("notifications",)),
    EventDef("ShipmentDelayed", "dispatch", "Estimated arrival exceeds the planned delivery by the threshold.",
             {"trip_id": UUID, "shipment_id": UUID, "carrier_org_id": UUID, "shipper_org_id": UUID,
              "delay_minutes": INT, "eta_at": TS, "eta_basis": STR},
             ("trip_id", "shipment_id", "delay_minutes"), consumers=("notifications",)),
    EventDef("VehicleBreakdownReported", "roadside", "A driver or dispatcher reported an incident.",
             {"incident_id": UUID, "reference": STR, "vehicle_id": UUID, "trip_id": NULLABLE_UUID,
              "shipment_id": NULLABLE_UUID, "carrier_org_id": UUID, "category": STR, "severity": STR,
              "lat": {"type": ["number", "null"]}, "lon": {"type": ["number", "null"]}},
             ("incident_id", "vehicle_id", "carrier_org_id", "category", "severity"),
             consumers=("shipments", "notifications")),
    EventDef("RoadsideRequestCreated", "roadside", "Assistance was requested from one or more providers.",
             {"request_id": UUID, "incident_id": UUID, "carrier_org_id": UUID, "service_category": STR,
              "provider_org_ids": {"type": "array", "items": UUID}},
             ("request_id", "incident_id", "provider_org_ids"), consumers=("notifications",)),
    EventDef("RoadsideProviderAssigned", "roadside", "A provider accepted the job with an ETA.",
             {"request_id": UUID, "assignment_id": UUID, "incident_id": UUID, "provider_org_id": UUID,
              "carrier_org_id": UUID, "eta_minutes": INT, "requires_approval": BOOL},
             ("request_id", "assignment_id", "provider_org_id"), consumers=("notifications",)),
    EventDef("RoadsideJobStatusChanged", "roadside", "Provider job progressed (en route, arrived, in progress).",
             {"assignment_id": UUID, "incident_id": UUID, "carrier_org_id": UUID, "status": STR},
             ("assignment_id", "status"), consumers=("notifications",)),
    EventDef("RepairCompleted", "roadside", "Provider completed the service and submitted charges.",
             {"repair_order_id": UUID, "assignment_id": UUID, "incident_id": UUID, "vehicle_id": UUID,
              "carrier_org_id": UUID, "provider_org_id": UUID, "total_amount": NUM_STR, "currency": STR,
              "vehicle_operational": BOOL},
             ("repair_order_id", "incident_id", "carrier_org_id", "provider_org_id", "total_amount"),
             consumers=("notifications",)),
    EventDef("IncidentResolved", "roadside", "Dispatcher closed the incident with an outcome.",
             {"incident_id": UUID, "vehicle_id": UUID, "trip_id": NULLABLE_UUID, "shipment_id": NULLABLE_UUID,
              "carrier_org_id": UUID, "resolution": STR},
             ("incident_id", "resolution"), consumers=("notifications",)),
    EventDef("DeliveryCompleted", "shipments", "Cargo was unloaded and handed over at the destination.",
             {"shipment_id": UUID, "trip_id": NULLABLE_UUID, "shipper_org_id": UUID, "carrier_org_id": UUID},
             ("shipment_id",), consumers=("notifications",)),
    EventDef("ProofOfDeliveryUploaded", "shipments", "POD was uploaded and awaits the shipper's review.",
             {"shipment_id": UUID, "pod_id": UUID, "shipper_org_id": UUID, "carrier_org_id": UUID},
             ("shipment_id", "pod_id"), consumers=("notifications",)),
    EventDef("ShipmentCompleted", "shipments", "POD accepted; all delivery conditions are satisfied.",
             {"shipment_id": UUID, "reference": STR, "shipper_org_id": UUID, "carrier_org_id": UUID,
              "customer_id": NULLABLE_UUID, "agreed_price": NUM_STR, "currency": STR},
             ("shipment_id", "carrier_org_id", "agreed_price"), consumers=("billing", "notifications")),
    EventDef("ShipmentCancelled", "shipments", "Shipment was cancelled.",
             {"shipment_id": UUID, "reference": STR, "shipper_org_id": UUID, "carrier_org_id": NULLABLE_UUID,
              "reason": STR},
             ("shipment_id",), consumers=("dispatch", "notifications")),
    EventDef("DisputeOpened", "shipments", "A dispute was raised on a shipment.",
             {"dispute_id": UUID, "shipment_id": UUID, "raised_by_org_id": UUID, "category": STR},
             ("dispute_id", "shipment_id"), consumers=("billing", "notifications")),
    EventDef("DisputeResolved", "shipments", "A platform administrator resolved a dispute.",
             {"dispute_id": UUID, "shipment_id": UUID, "outcome": STR},
             ("dispute_id", "shipment_id"), consumers=("billing", "notifications")),
    EventDef("VehicleStatusChanged", "fleet", "Vehicle availability changed.",
             {"vehicle_id": UUID, "org_id": UUID, "from_status": {"type": ["string", "null"]}, "to_status": STR,
              "reason": {"type": ["string", "null"]}},
             ("vehicle_id", "to_status"), consumers=("dispatch",)),
    EventDef("MaintenanceAlertRaised", "maintenance", "A configured maintenance/compliance threshold was crossed.",
             {"alert_id": UUID, "org_id": UUID, "kind": STR, "vehicle_id": NULLABLE_UUID, "message": STR},
             ("alert_id", "kind"), consumers=("notifications",)),
    EventDef("MaintenanceCompleted", "maintenance", "A work order was completed and costs recorded.",
             {"order_id": UUID, "vehicle_id": UUID, "org_id": UUID, "total_amount": NUM_STR, "currency": STR},
             ("order_id", "vehicle_id", "total_amount"), consumers=("billing",)),
    EventDef("FuelRecorded", "maintenance", "A fuel purchase was recorded.",
             {"fuel_record_id": UUID, "vehicle_id": UUID, "org_id": UUID, "total_amount": NUM_STR, "currency": STR,
              "is_anomaly": BOOL},
             ("fuel_record_id", "vehicle_id", "total_amount"), consumers=("billing",)),
    EventDef("InvoiceGenerated", "billing", "An invoice was issued.",
             {"invoice_id": UUID, "number": STR, "issuer_org_id": UUID, "bill_to_org_id": NULLABLE_UUID,
              "shipment_id": NULLABLE_UUID, "total": NUM_STR, "currency": STR},
             ("invoice_id", "issuer_org_id", "total"), consumers=("notifications",)),
    EventDef("PaymentRecorded", "billing", "A payment or refund was recorded against an invoice.",
             {"payment_id": UUID, "invoice_id": UUID, "org_id": UUID, "payer_org_id": NULLABLE_UUID,
              "amount": NUM_STR, "currency": STR, "kind": STR, "is_simulated": BOOL},
             ("payment_id", "invoice_id", "amount"), consumers=("notifications",)),
]

CATALOG: dict[str, EventDef] = {e.name: e for e in _EVENTS}
