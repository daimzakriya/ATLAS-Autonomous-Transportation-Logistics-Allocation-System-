# RoadOS

**Intelligent Freight, Fleet & Roadside Operations Platform** — one multi-tenant system where businesses book freight,
trucking companies quote, dispatch and track trucks, drivers run trips from their phones, roadside providers rescue
broken-down vehicles, recipients track deliveries, and everything is invoiced on a double-entry ledger. Built for
Pakistan's freight corridors (PKR, Karachi–Lahore–Islamabad–Peshawar routes, LTV/HTV licences).

| | |
|---|---|
| **FreightOS** | marketplace with comparable quotations, idempotent bookings, 22-state shipment lifecycle, documents, POD, disputes, invoices |
| **FleetOS** | vehicles & drivers, explainable truck matching, double-booking-proof dispatch (saga + DB exclusion constraints), live control tower, route deviation / stationary / delay detection, maintenance & fuel |
| **RoadAssist** | breakdown reporting from the driver app, rule-based triage, PostGIS provider matching, quotes with approval limits, repair orders, settlements |

> Honest by design: simulated GPS, routing estimates (no live traffic) and simulated payments are labelled as such in
> the API and UI. Current status, test evidence and gaps: **[docs/STATUS.md](docs/STATUS.md)**.

## Quick start (local)

```bash
cp .env.example .env
docker compose up -d                          # PostGIS, Redis, Redpanda, S3 (SeaweedFS), Mailpit
docker compose --profile app up -d --build    # api, tracking, worker, gateway, simulator  -> http://localhost:8080
docker compose --profile app run --rm -v "$PWD:/out" -e ROADOS_DEMO_KEYS_FILE=/out/.demo-keys.json api roados seed --reset
docker compose restart simulator
```

Sign in with a demo account — password `RoadOS-Demo-2026!`: `owner@indus.roados.demo` (trucking company),
`dispatcher@indus.roados.demo`, `driver1@indus.roados.demo` (open on a phone-sized window), `logistics@blue.roados.demo`
(business customer), `ops@highway-rescue-karachi.roados.demo` (roadside provider), `admin@roados.demo`.

Developer loop without containers for the app: see [docs/deployment/LOCAL_SETUP.md](docs/deployment/LOCAL_SETUP.md)
(`make api`, `make web`, `make simulator`). Run the demo scenarios: `python -m scenario_runner all` (from
`simulation/`).

## Architecture in one paragraph

A modular monolith (`services/core/roados`, FastAPI + SQLAlchemy + PostgreSQL/PostGIS) with 15 domain modules that
own their tables and expose service functions, deployed as three roles: **api**, **tracking** (GPS ingestion, scaled
separately) and **worker** (transactional-outbox relay to Kafka, idempotent consumer groups with retries and dead
letters, schedulers). Redis holds the latest vehicle positions (late-point safe), S3 stores documents, an external GPS
simulator posts through the same ingestion API as real devices, and an nginx gateway serves the React/MapLibre web
app and routes `/api/v1/tracking/*` to the tracking service. Details: [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md).

## Repository

```
apps/web/                 React + TypeScript + Vite + Tailwind + MapLibre (web app, driver PWA at /driver, Playwright e2e)
services/core/            Python backend: roados/ (platform + modules), alembic/ migrations, tests/
simulation/               gps_simulator/ (external device emulator), scenario_runner/ (scripted end-to-end scenarios)
packages/shared-contracts/ generated event JSON schemas
infrastructure/           docker/ (Dockerfiles, nginx gateway), helm/roados, kubernetes/ (kind), terraform/ (AWS), monitoring/
scripts/                  gen_docs.py, kind-up, k8s drills, AWS pause/resume/destroy
docs/                     product, architecture, database, api, deployment, operations, testing, STATUS
.github/workflows/        ci.yml, deploy.yml (OIDC → ECR → Helm), infra.yml (manual Terraform)
```

## Documentation

| Topic | Document |
|---|---|
| Status, tests, gaps | [docs/STATUS.md](docs/STATUS.md) |
| Product requirements / SRS / roadmap | [docs/product/](docs/product) |
| Architecture, ADRs, diagrams, security | [ARCHITECTURE](docs/architecture/ARCHITECTURE.md) · [DIAGRAMS](docs/architecture/DIAGRAMS.md) · [SECURITY](docs/architecture/SECURITY.md) |
| Event catalogue (generated) | [docs/architecture/EVENTS.md](docs/architecture/EVENTS.md) |
| Shipment lifecycle (generated) | [docs/architecture/SHIPMENT_LIFECYCLE.md](docs/architecture/SHIPMENT_LIFECYCLE.md) |
| Database schema + ER diagram (generated) | [docs/database/SCHEMA.md](docs/database/SCHEMA.md) |
| HTTP API (generated) + OpenAPI | [docs/api/API.md](docs/api/API.md) · live at `/api/docs` |
| Local setup · AWS · Terraform · cost | [docs/deployment/](docs/deployment) |
| Kubernetes · monitoring · failure drills · troubleshooting | [docs/operations/](docs/operations) |
| Testing · demo scenarios | [docs/testing/TESTING.md](docs/testing/TESTING.md) · [docs/DEMO_SCENARIOS.md](docs/DEMO_SCENARIOS.md) |

Regenerate the generated docs after changing models, events or endpoints: `.venv/Scripts/python scripts/gen_docs.py`.
