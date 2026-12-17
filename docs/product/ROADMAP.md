# RoadOS — Implementation Roadmap & Backlog

Each phase ends with a demonstrable acceptance test. "Done" follows the Definition of Done in the product brief:
documented, persisted, API + UI working, authorization enforced, validated, errors handled, tests passing,
events/metrics wired, docs updated. Current progress: `docs/STATUS.md`.

| Phase | Scope | Acceptance (automated where possible) |
|---|---|---|
| 0 Discovery | Architecture, boundaries, schema, events, workflows, roadmap | This document set |
| 1 Foundation | FastAPI core, settings, DB/migrations, auth (argon2, JWT + rotating refresh), orgs, membership, invitations, RBAC, tenancy, audit, idempotency, docker compose, CI skeleton | `test_identity.py`, `test_tenant_isolation.py` |
| 2 Freight & shipments | Shipment aggregate + state machine, freight requests, eligibility, offers, negotiation, acceptance → booking, documents (S3), cancellation, disputes, customers CRM | `test_freight_marketplace.py`, `test_shipment_state_machine.py` |
| 3 Fleet & dispatch | Vehicles, trailers, documents, inspections, drivers, licences, reservations w/ exclusion constraints, assignment saga + compensation, truck matching (explainable), trips, driver acceptance | `test_dispatch.py` (incl. concurrent double-booking test) |
| 4 GPS & routing | Routing providers (OSRM + corridor graph), ingestion API, Redis CAS latest position, partitioned history, deviation/stationary/stale/geofence detection, delay detection, simulator, control tower map | `test_tracking.py`, simulator run |
| 5 Roadside | Incidents, priority rules, providers, PostGIS matching, requests, approval limits, job lifecycle, evidence, resolution / replacement vehicle | `test_roadside.py` |
| 6 Maintenance & finance | Schedules, work orders, odometer, fuel + efficiency, alerts, invoices, payments (simulated), settlements, ledger, reports | `test_maintenance.py`, `test_billing.py` |
| 7 Events | Outbox relay → Redpanda, idempotent consumers, retries, DLQ, correlation IDs, OTel traces | `test_events.py`, `-m kafka` integration test |
| 8 Cloud | Dockerfiles, Helm chart, kind deployment, Terraform modules (network, eks, rds, redis, s3, ecr, iam), GitHub Actions (CI, build, deploy, infra) | `helm lint`, `terraform validate`, kind smoke test |
| 9 Hardening | Security tests, E2E (Playwright), failure drills, seed/reset, docs, cost review | Scenario runner, Playwright suite |

## Backlog

The phase backlog has been delivered except for the items listed under *Partially implemented* and *Not
implemented* in `docs/STATUS.md`, which is the maintained source of truth for what is left.
