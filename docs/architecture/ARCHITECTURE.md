# RoadOS — System Architecture

> Describes the code in this repository as built. Feature-by-feature status and test evidence: `docs/STATUS.md`.
> Generated, always-current references: `EVENTS.md` (event catalogue), `SHIPMENT_LIFECYCLE.md` (state machine),
> `../database/SCHEMA.md` (tables + ER diagram), `../api/API.md` + `../api/openapi.json` (HTTP contract).
> Diagrams: `DIAGRAMS.md`. Security: `SECURITY.md`.

## 1. Context

RoadOS connects shippers (business customers), carriers (trucking companies and owner-operators) with their
dispatchers, fleet managers and drivers, roadside service providers, shipment recipients and platform administrators
in one multi-tenant platform. Three product surfaces share one identity, tenancy, event and billing core:

| Product | Purpose | Modules |
|---|---|---|
| **FreightOS** | Freight requests, marketplace quotations, bookings, shipment lifecycle, invoicing | freight, shipments, customers, billing |
| **FleetOS** | Vehicles, drivers, dispatch, trips, live tracking, routing, maintenance, fuel | fleet, drivers, dispatch, tracking, routing, maintenance |
| **RoadAssist** | Breakdown reporting, triage, provider matching, repair/recovery, settlements | roadside, notifications, billing |

## 2. Architecture decisions

| # | Decision | Rationale | Consequence (as implemented) |
|---|---|---|---|
| ADR-1 | **Modular monolith + separately deployed tracking service + worker** — one codebase (`services/core/roados`), three runtime roles: `roados api`, `roados tracking`, `roados worker` | Fourteen deployables would add pipelines, pools and network hops with no business benefit at this scale. GPS ingestion has a different load profile, so it is its own deployment (own HPA) from day one; asynchronous work runs in the worker. | Each module has `models.py` (tables it owns), `service.py` (its public API), `router.py`, optionally `handlers.py`. **Writes** to a module's tables happen only through that module's service. Other modules may **read** another module's models for joins (shared database) — this is the main cost of a future extraction and is documented per module in `SCHEMA.md`. `tests/test_architecture.py` forbids importing another module's router/handlers/schemas and boots the tracking app and worker standalone. |
| ADR-2 | **PostgreSQL 16 + PostGIS** as the system of record | Provider matching (`ST_DWithin`), service-area eligibility, geofences and route geometry are first-class; exclusion constraints give hard double-booking protection. | One database, table ownership per module. Geography columns with GiST indexes. |
| ADR-3 | **Transactional outbox → Kafka (Redpanda)** | Business changes and their events commit atomically; Kafka is never assumed to give exactly-once workflows. | `emit()` validates the payload against the catalogue schema and inserts into `outbox_events` in the same transaction. The worker relays rows to `roados.<module>.events` (key = aggregate id) and marks them published only after broker acknowledgement. Consumer groups (`notifications`, `billing`, `dispatch`, `shipments`) are idempotent via `processed_events(consumer, event_id)` committed in the same transaction as the handler's writes. Failures go to `consumer_failures` with exponential backoff and become **DEAD** (also published to `roados.dlq`) after 5 attempts; operators can replay them from System health. `EVENT_BUS=inline` runs the same handlers in-process (tests, single-process dev). |
| ADR-4 | **Assignment saga with persisted state and compensations** | Shipment, vehicle and driver reservations will live in different services after extraction. | `dispatch.service.assign()` runs `reserve_vehicle → reserve_driver → create_trip`, each step committing separately and recorded in `saga_instances`. On failure, completed steps are compensated in reverse and the shipment stays assignable; a worker job compensates sagas abandoned by a crashed process. Tested by injecting a failure after `reserve_driver`. |
| ADR-5 | **Double-booking prevented by the database** | Two dispatchers clicking at the same time must not book the same truck. | `vehicle_reservations` / `driver_reservations` have `EXCLUDE USING gist (resource WITH =, period WITH &&) WHERE (active)`. Application checks give friendly reasons; the constraint is the guarantee (concurrent test: exactly one of two parallel assignments succeeds). |
| ADR-6 | **GPS ingestion decoupled from persistence** | Do not run a relational transaction per point at scale. | `POST /tracking/locations` validates a batch (≤500) and, with Kafka, appends to `roados.tracking.raw` and returns 202. The tracking service's raw consumer batch-inserts into **monthly range partitions** of `vehicle_locations`, updates Redis latest-position with a **Lua compare-and-set on `recorded_at`** (late points are stored as `is_late` but never move the vehicle back), and runs detection. Raw points are kept 90 days (partition drop job). |
| ADR-7 | **Pluggable routing, honest labels** | Road-accurate geometry needs an OSM extract (~160 MB) and OSRM preprocessing. | OSRM adapter (opt-in compose profile `routing`) or the built-in Pakistan **corridor graph** (42 towns, 46 corridor edges, Dijkstra with alternatives). Every route carries `provider` and `geometry_quality` (`ROAD_NETWORK` / `APPROXIMATE_CORRIDOR`); every ETA carries `eta_basis` (`ROUTING_ESTIMATE` or `OBSERVED_SPEED_ESTIMATE`). There is no live traffic anywhere and the UI says so. |
| ADR-8 | **The simulator is an external client** | Simulated GPS must exercise the same pipeline as real devices. | `simulation/gps_simulator` uses an integration API key (scopes `tracking:ingest`, `simulation:read`), claims runs, and posts `source=SIMULATED` points to the public ingestion API. Runs abandoned by a crashed simulator are reclaimed after 2 minutes. The UI shows a banner whenever simulated sources are active. |
| ADR-9 | **Application-level tenant isolation, attack-tested** | Marketplace and shipments are legitimately cross-tenant, which makes pure RLS complex. | Visibility rules per aggregate (`party_of`, `get_visible`, `trip_role`, ...); other tenants' records return 404. `tests/test_tenant_isolation.py` attempts cross-tenant reads/writes on every resource type. PostgreSQL RLS is listed as future hardening. |
| ADR-10 | **Money as `NUMERIC(18,2)` + double-entry ledger** | No floats; every financial event auditable. | `Decimal` end-to-end (JSON as strings). Every financial action posts a balanced, idempotent journal (`ledger_transactions` unique per source/kind; DB check: one-sided positive lines). Payments are **recorded** (bank/cheque/cash by the issuer) or **simulated** (`SIMULATED_GATEWAY`, labelled everywhere) — no real payment provider. |
| ADR-11 | **Driver app = mobile PWA at `/driver`** inside the web app | One build/auth/component system; works on any phone browser. | Service worker caches the shell; an IndexedDB queue replays actions with client IDs when connectivity returns. Not a native app; push notifications are not configured. |
| ADR-12 | **Sync SQLAlchemy 2.0 + FastAPI threadpool** | Simple, predictable transactions; demo scale is far below limits. | Revisit async drivers if a pod must exceed ~1k req/s. |

## 3. Runtime components

```mermaid
flowchart LR
  subgraph Clients
    WEB[Web app<br/>React + MapLibre]
    DRV[Driver PWA /driver]
    TRK[Recipient tracking<br/>/track/:token]
    SIM[GPS simulator<br/>external client]
  end
  GW[Gateway<br/>nginx: static + API routing]
  API["roados api<br/>(all modules' HTTP APIs)"]
  TS["roados tracking<br/>ingestion API + raw-stream consumer"]
  WK["roados worker<br/>outbox relay, consumer groups,<br/>retries, notifications, schedulers"]
  PG[(PostgreSQL + PostGIS)]
  RD[(Redis)]
  KF[(Kafka / Redpanda)]
  S3[(S3 / SeaweedFS)]
  OSRM[OSRM<br/>optional]
  SMTP[SMTP<br/>Mailpit locally]

  WEB & DRV & TRK --> GW
  SIM --> GW
  GW -->|/api/v1/tracking/*| TS
  GW -->|/api/*| API
  API --> PG & RD & S3
  API -.-> OSRM
  TS --> PG & RD
  TS -->|raw points| KF
  KF -->|raw points| TS
  WK -->|relay outbox| KF
  KF -->|domain events| WK
  WK --> PG & SMTP
```

Scheduled jobs in the worker: outbox relay (0.5 s), event retries (5 s), notification delivery (3 s), delay detection
(30 s), GPS signal loss (60 s), offer expiry (60 s), saga recovery (60 s), fleet alert rules (15 min), partition
maintenance (6 h), outbox backlog gauge (15 s).

## 4. Module boundaries

Authoritative table ownership: `../database/SCHEMA.md`. Authoritative publishers/consumers: `EVENTS.md`.

| Module | Responsibilities | Consumer group (handlers) |
|---|---|---|
| identity | Users, argon2id passwords, JWT + rotating refresh tokens with reuse detection, e-mail verification, password reset, sessions, API keys | — |
| organizations | Tenancy, memberships with multiple roles, invitations, verification/approval, addresses, service areas, configurable thresholds | — |
| customers | Carrier CRM: customers, contacts, contracts (rate/km + minimum), credit, activity | — |
| freight | Marketplace: publication, eligibility (service area + capable vehicle), quotations, counters/revisions, acceptance → booking, ratings | — |
| shipments | Aggregate + state machine, timeline, documents (S3), POD, additional charges, disputes, recipient tracking | `shipments`: breakdowns → INCIDENT_REPORTED |
| fleet | Vehicles, trailers, documents, inspections, status history, reservations, utilisation | — |
| drivers | Driver records, licences, availability windows, reservations, performance | — |
| dispatch | Explainable matching, assignment saga, trip lifecycle, reassignment, exceptions, ETA/delay detection | `dispatch`: tracking exceptions, vehicle unavailable, shipment cancelled |
| tracking | Ingestion, validation, latest position, history, deviation/stationary/geofence/signal-loss detection, simulation runs | (raw stream consumer) |
| routing | Route calculation, alternatives, ETA basis | — |
| roadside | Incidents, configurable priority rules, providers, PostGIS matching, jobs, quote approval, repair orders, resolution | — |
| maintenance | Schedules, work orders, parts/labour, odometer, fuel efficiency, rule-based alerts | — |
| billing | Invoices, payments/refunds, settlements, ledger, reports | `billing`: completed → invoice; disputes → hold |
| notifications | Fan-out to in-app + e-mail per preferences, retries, dead letters, redaction of secret links after send | `notifications`: ~30 event types |
| analytics | Dashboards computed from live records | — |

## 5. Core workflows

* Marketplace → booking, assignment saga, breakdown → recovery: `DIAGRAMS.md` (sequence diagrams).
* Shipment states and who may trigger each: `SHIPMENT_LIFECYCLE.md`.

## 6. Technical risks and mitigations

| Risk | Mitigation (implemented) |
|---|---|
| No road-accurate geometry without OSRM | Corridor graph labelled APPROXIMATE_CORRIDOR; OSRM compose profile |
| Shared database couples modules | Write-ownership rule, architecture tests, per-module table ownership documented |
| Kafka unavailable / consumer crash | Outbox keeps events until acknowledged; consumers resume from committed offsets; retries + DLQ |
| Late / out-of-order GPS | Redis CAS on `recorded_at`; history keeps late points flagged |
| Gateway caching stale backend IPs | nginx resolves upstreams at runtime (found and fixed during the container drill) |
| Cross-tenant leaks | Central visibility rules + dedicated attack tests |
| AWS cost | Everything runs locally; Terraform defaults to smallest classes, spot nodes, no NAT; pause/destroy scripts (`../deployment/COST.md`) |
