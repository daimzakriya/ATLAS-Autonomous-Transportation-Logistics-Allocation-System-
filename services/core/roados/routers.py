"""Registers every core-API router. The tracking router is also mounted here for single-process development; in
Kubernetes the gateway sends /api/v1/tracking/* to the separately deployed tracking service."""
from __future__ import annotations

from fastapi import FastAPI


def include_core_routers(app: FastAPI) -> None:
    from roados.modules.analytics.router import router as analytics
    from roados.modules.billing.router import router as billing
    from roados.modules.customers.router import router as customers
    from roados.modules.dispatch.router import router as dispatch
    from roados.modules.drivers.router import router as drivers
    from roados.modules.fleet.router import router as fleet
    from roados.modules.freight.router import router as freight
    from roados.modules.identity.router import router as identity
    from roados.modules.maintenance.router import router as maintenance
    from roados.modules.notifications.router import router as notifications
    from roados.modules.organizations.router import admin as org_admin
    from roados.modules.organizations.router import router as organizations
    from roados.modules.roadside.router import router as roadside
    from roados.modules.shipments.router import public as public_tracking
    from roados.modules.shipments.router import router as shipments
    from roados.modules.tracking.router import router as tracking
    from roados.platform.admin_router import router as platform_admin

    for r in (identity, organizations, org_admin, customers, shipments, public_tracking, freight, fleet, drivers,
              dispatch, tracking, roadside, maintenance, billing, notifications, analytics, platform_admin):
        app.include_router(r)
