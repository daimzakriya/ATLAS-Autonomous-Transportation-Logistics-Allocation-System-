"""Role-based access control: the single source of truth for roles and permissions.

Permissions are granted by (organization type, role). A user may hold several roles in one organization and may be
a member of several organizations; every request runs in exactly one *active* organization (X-Org-Id header).
The roles/permissions/role_permissions tables mirror this mapping (seeded by migration) for admin visibility.
"""
from __future__ import annotations

from enum import StrEnum


class OrgType(StrEnum):
    PLATFORM = "PLATFORM"
    SHIPPER = "SHIPPER"  # business customer
    CARRIER = "CARRIER"  # trucking company / owner-operator
    ROADSIDE_PROVIDER = "ROADSIDE_PROVIDER"


class Role(StrEnum):
    PLATFORM_ADMIN = "PLATFORM_ADMIN"
    ORG_OWNER = "ORG_OWNER"
    ORG_ADMIN = "ORG_ADMIN"
    SHIPPER_USER = "SHIPPER_USER"
    FLEET_MANAGER = "FLEET_MANAGER"
    DISPATCHER = "DISPATCHER"
    DRIVER = "DRIVER"
    FINANCE = "FINANCE"
    TECHNICIAN = "TECHNICIAN"


class P(StrEnum):
    """Permissions."""

    ORG_READ = "org:read"
    ORG_MANAGE = "org:manage"
    MEMBERS_MANAGE = "members:manage"
    CUSTOMERS_READ = "customers:read"
    CUSTOMERS_MANAGE = "customers:manage"
    SHIPMENTS_READ = "shipments:read"
    SHIPMENTS_CREATE = "shipments:create"
    SHIPMENTS_CANCEL = "shipments:cancel"
    SHIPMENTS_CONFIRM = "shipments:confirm_delivery"
    SHIPMENTS_OPERATE = "shipments:operate"
    POD_UPLOAD = "pod:upload"
    POD_REVIEW = "pod:review"
    FREIGHT_BROWSE = "freight:browse"
    FREIGHT_PUBLISH = "freight:publish"
    OFFERS_SUBMIT = "offers:submit"
    OFFERS_ACCEPT = "offers:accept"
    FLEET_READ = "fleet:read"
    FLEET_MANAGE = "fleet:manage"
    DRIVERS_READ = "drivers:read"
    DRIVERS_MANAGE = "drivers:manage"
    DISPATCH_READ = "dispatch:read"
    DISPATCH_ASSIGN = "dispatch:assign"
    TRIPS_DRIVE = "trips:drive"
    TRACKING_READ = "tracking:read"
    TRACKING_INGEST = "tracking:ingest"
    SIMULATION_MANAGE = "simulation:manage"
    INCIDENTS_REPORT = "incidents:report"
    INCIDENTS_READ = "incidents:read"
    INCIDENTS_MANAGE = "incidents:manage"
    ROADSIDE_JOBS = "roadside:jobs"
    ROADSIDE_PROFILE = "roadside:profile"
    MAINTENANCE_READ = "maintenance:read"
    MAINTENANCE_MANAGE = "maintenance:manage"
    FUEL_RECORD = "fuel:record"
    BILLING_READ = "billing:read"
    BILLING_MANAGE = "billing:manage"
    PAYMENTS_RECORD = "payments:record"
    ANALYTICS_READ = "analytics:read"
    AUDIT_READ = "audit:read"
    DISPUTES_RAISE = "disputes:raise"
    PLATFORM_ADMIN = "platform:admin"


_ORG_BASE = {P.ORG_READ}

_SHIPPER_ALL = _ORG_BASE | {
    P.ORG_MANAGE, P.MEMBERS_MANAGE, P.SHIPMENTS_READ, P.SHIPMENTS_CREATE, P.SHIPMENTS_CANCEL, P.SHIPMENTS_CONFIRM,
    P.POD_REVIEW, P.FREIGHT_PUBLISH, P.OFFERS_ACCEPT, P.TRACKING_READ, P.BILLING_READ, P.PAYMENTS_RECORD,
    P.ANALYTICS_READ, P.AUDIT_READ, P.DISPUTES_RAISE,
}
_CARRIER_ALL = _ORG_BASE | {
    P.ORG_MANAGE, P.MEMBERS_MANAGE, P.CUSTOMERS_READ, P.CUSTOMERS_MANAGE, P.SHIPMENTS_READ, P.SHIPMENTS_CREATE,
    P.SHIPMENTS_CANCEL, P.SHIPMENTS_OPERATE, P.POD_UPLOAD, P.FREIGHT_BROWSE, P.OFFERS_SUBMIT, P.FLEET_READ,
    P.FLEET_MANAGE, P.DRIVERS_READ, P.DRIVERS_MANAGE, P.DISPATCH_READ, P.DISPATCH_ASSIGN, P.TRACKING_READ,
    P.SIMULATION_MANAGE, P.INCIDENTS_READ, P.INCIDENTS_MANAGE, P.INCIDENTS_REPORT, P.MAINTENANCE_READ,
    P.MAINTENANCE_MANAGE, P.FUEL_RECORD, P.BILLING_READ, P.BILLING_MANAGE, P.PAYMENTS_RECORD, P.ANALYTICS_READ,
    P.AUDIT_READ, P.DISPUTES_RAISE,
}
_PROVIDER_ALL = _ORG_BASE | {
    P.ORG_MANAGE, P.MEMBERS_MANAGE, P.ROADSIDE_JOBS, P.ROADSIDE_PROFILE, P.BILLING_READ, P.ANALYTICS_READ, P.AUDIT_READ,
}

ROLE_PERMISSIONS: dict[tuple[OrgType, Role], frozenset[P]] = {
    (OrgType.PLATFORM, Role.PLATFORM_ADMIN): frozenset(set(P)),
    # Shipper (business customer)
    (OrgType.SHIPPER, Role.ORG_OWNER): frozenset(_SHIPPER_ALL),
    (OrgType.SHIPPER, Role.ORG_ADMIN): frozenset(_SHIPPER_ALL),
    (OrgType.SHIPPER, Role.SHIPPER_USER): frozenset(
        _ORG_BASE | {P.SHIPMENTS_READ, P.SHIPMENTS_CREATE, P.SHIPMENTS_CANCEL, P.SHIPMENTS_CONFIRM, P.POD_REVIEW,
                     P.FREIGHT_PUBLISH, P.OFFERS_ACCEPT, P.TRACKING_READ, P.BILLING_READ, P.ANALYTICS_READ,
                     P.DISPUTES_RAISE}
    ),
    (OrgType.SHIPPER, Role.FINANCE): frozenset(_ORG_BASE | {P.SHIPMENTS_READ, P.BILLING_READ, P.PAYMENTS_RECORD,
                                                            P.ANALYTICS_READ}),
    # Carrier (trucking company)
    (OrgType.CARRIER, Role.ORG_OWNER): frozenset(_CARRIER_ALL),
    (OrgType.CARRIER, Role.ORG_ADMIN): frozenset(_CARRIER_ALL),
    (OrgType.CARRIER, Role.FLEET_MANAGER): frozenset(
        _ORG_BASE | {P.FLEET_READ, P.FLEET_MANAGE, P.DRIVERS_READ, P.DRIVERS_MANAGE, P.DISPATCH_READ,
                     P.TRACKING_READ, P.INCIDENTS_READ, P.MAINTENANCE_READ, P.MAINTENANCE_MANAGE, P.FUEL_RECORD,
                     P.SHIPMENTS_READ, P.ANALYTICS_READ}
    ),
    (OrgType.CARRIER, Role.DISPATCHER): frozenset(
        _ORG_BASE | {P.SHIPMENTS_READ, P.SHIPMENTS_OPERATE, P.CUSTOMERS_READ, P.FREIGHT_BROWSE, P.OFFERS_SUBMIT,
                     P.FLEET_READ, P.DRIVERS_READ, P.DISPATCH_READ, P.DISPATCH_ASSIGN, P.TRACKING_READ,
                     P.SIMULATION_MANAGE, P.INCIDENTS_READ, P.INCIDENTS_MANAGE, P.MAINTENANCE_READ,
                     P.ANALYTICS_READ}
    ),
    (OrgType.CARRIER, Role.DRIVER): frozenset(
        _ORG_BASE | {P.TRIPS_DRIVE, P.POD_UPLOAD, P.INCIDENTS_REPORT, P.FUEL_RECORD}
    ),
    (OrgType.CARRIER, Role.FINANCE): frozenset(_ORG_BASE | {P.SHIPMENTS_READ, P.CUSTOMERS_READ, P.BILLING_READ,
                                                            P.BILLING_MANAGE, P.PAYMENTS_RECORD, P.ANALYTICS_READ}),
    # Roadside service provider
    (OrgType.ROADSIDE_PROVIDER, Role.ORG_OWNER): frozenset(_PROVIDER_ALL),
    (OrgType.ROADSIDE_PROVIDER, Role.ORG_ADMIN): frozenset(_PROVIDER_ALL),
    (OrgType.ROADSIDE_PROVIDER, Role.TECHNICIAN): frozenset(_ORG_BASE | {P.ROADSIDE_JOBS}),
    (OrgType.ROADSIDE_PROVIDER, Role.FINANCE): frozenset(_ORG_BASE | {P.BILLING_READ, P.ANALYTICS_READ}),
}


def allowed_roles(org_type: OrgType) -> list[Role]:
    return [role for (ot, role) in ROLE_PERMISSIONS if ot == org_type]


def permissions_for(org_type: OrgType, roles: list[str] | set[str]) -> frozenset[P]:
    perms: set[P] = set()
    for r in roles:
        perms |= ROLE_PERMISSIONS.get((org_type, Role(r)), frozenset())
    return frozenset(perms)


# API key scopes for machine clients (telematics providers, GPS simulator)
API_KEY_SCOPES = {P.TRACKING_INGEST.value, "simulation:read"}
