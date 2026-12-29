<p align="center">
  <img src="docs/assets/atlas-logo.webp" alt="ATLAS" width="420">
</p>

<h3 align="center">Autonomous Transportation, Logistics &amp; Allocation System</h3>

<p align="center">
Freight marketplace · fleet &amp; dispatch · live GPS tracking · roadside assistance · billing<br>
A cloud-native, multi-tenant SaaS for road logistics in Pakistan, deployed on AWS with Terraform, EKS and Helm.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-modular%20monolith-009688?logo=fastapi&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-MapLibre%20%2B%20PWA-61DAFB?logo=react&logoColor=black">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-16%20%2B%20PostGIS-4169E1?logo=postgresql&logoColor=white">
  <img alt="Kafka" src="https://img.shields.io/badge/Kafka-outbox%20%2B%20DLQ-231F20?logo=apachekafka&logoColor=white">
  <img alt="Kubernetes" src="https://img.shields.io/badge/Kubernetes-EKS%201.36-326CE5?logo=kubernetes&logoColor=white">
  <img alt="Terraform" src="https://img.shields.io/badge/Terraform-AWS-7B42BC?logo=terraform&logoColor=white">
</p>

<p align="center">
  <a href="https://drive.google.com/file/d/136PwRHuhuqU-o8XyoV17GLzFawFgsnUZ/view?usp=sharing"><b>▶ Watch the demo video</b></a> (about 12 minutes, captions, no sound)
</p>

---

## What ATLAS does

| Product | What it covers |
|---|---|
| **FreightOS** | Shippers post loads, carriers quote, shipments move through a 22-state lifecycle with documents, proof of delivery, extra charges and a public tracking page |
| **FleetOS** | Vehicles, drivers, licences, inspections, explainable dispatch matching, an assignment saga, live GPS tracking with automatic alerts, maintenance and fuel |
| **RoadAssist** | Breakdown reports from drivers (offline-safe), priority rules, provider matching by distance, cost and ETA, repair / towing / replacement |
| **Platform** | Multi-tenancy, RBAC, double-entry ledger and invoicing, notifications, audit log, event bus, real road routing (OSRM on the Pakistan road network) |

<p align="center"><img src="docs/images/products.jpg" alt="Three products on one platform" width="900"></p>

## Architecture

<p align="center"><img src="docs/images/system-architecture.jpg" alt="System architecture" width="900"></p>

```mermaid
flowchart LR
  subgraph Clients
    W[Operations web app] & D[Driver PWA] & P[Public tracking] & G[GPS devices]
  end
  ALB[AWS Application Load Balancer] --> GW[Gateway · nginx]
  W & D & P & G --> ALB
  GW --> API[API · FastAPI modular monolith]
  GW --> TRK[Tracking service · GPS ingest]
  API & TRK & WRK[Worker · leader-elected] --> PG[(RDS PostgreSQL 16 + PostGIS)]
  API & TRK --> RD[(ElastiCache Redis)]
  API -- outbox --> K[[Kafka]]
  TRK -- raw GPS --> K
  K --> WRK
  API --> S3[(S3 documents)]
  API & WRK --> OSRM[OSRM · Pakistan road network]
```

| Event-driven core | Live tracking pipeline |
|---|---|
| <img src="docs/images/event-flow.jpg" alt="Event flow"> | <img src="docs/images/gps-pipeline.jpg" alt="GPS pipeline"> |
| **Shipment lifecycle (22 states)** | **16 domain modules** |
| <img src="docs/images/shipment-lifecycle.jpg" alt="Shipment lifecycle"> | <img src="docs/images/modules.jpg" alt="Modules"> |

## Running on AWS

<p align="center"><img src="docs/images/aws-architecture.jpg" alt="AWS deployment" width="900"></p>

Everything is created by Terraform (`infrastructure/terraform`) and deployed with Helm (`infrastructure/helm/roados`):
VPC across two availability zones, EKS 1.36, RDS PostgreSQL 16, ElastiCache Redis 7, ECR, S3, Secrets Manager + KMS,
IAM roles per workload (IRSA), an Application Load Balancer, CloudWatch, plus Prometheus and Grafana in the cluster.

### Measured on AWS

A load test ran inside the EKS cluster: 42 dispatchers and 420 GPS trucks for 4 minutes. The first run exposed a real
bottleneck (autoscaled pods exhausted the database's 79 connections); a per-component connection budget, enforced by
Helm at deploy time, fixed it.

<p align="center"><img src="docs/images/aws-load-test.jpg" alt="Load test results on AWS" width="900"></p>

## Screens

| Control tower | Dispatch |
|---|---|
| <img src="docs/images/screens/control-tower-truck.jpg"> | <img src="docs/images/screens/dispatch.jpg"> |
| **Shipments** | **Roadside incidents** |
| <img src="docs/images/screens/shipment-detail.jpg"> | <img src="docs/images/screens/roadside-incident.jpg"> |
| **Finance** | **Platform audit log** |
| <img src="docs/images/screens/finance.jpg"> | <img src="docs/images/screens/admin-audit.jpg"> |

<p align="center">
  <img src="docs/images/screens/driver-app.jpg" width="230">&nbsp;&nbsp;
  <img src="docs/images/screens/driver-job.jpg" width="230">&nbsp;&nbsp;
  <img src="docs/images/screens/driver-report.jpg" width="230"><br>
  <em>Driver app (installable PWA)</em>
</p>

More screens: [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md).

## Delivery

<p align="center"><img src="docs/images/delivery.jpg" alt="CI/CD and infrastructure as code" width="900"></p>

> Simulated parts are labelled as such in the product: the GPS simulator and payments.

## Quick start (local)

```bash
cp .env.example .env
docker compose up -d                          # PostGIS, Redis, Redpanda, S3 (SeaweedFS), Mailpit
docker compose --profile app up -d --build    # api, tracking, worker, gateway, simulator  -> http://localhost:8080
docker compose --profile app run --rm -v "$PWD:/out" -e ROADOS_DEMO_KEYS_FILE=/out/.demo-keys.json api roados seed --reset
docker compose restart simulator
```

Sign in with a demo account: `owner@indus.roados.demo` (trucking company), `dispatcher@indus.roados.demo`,
`driver1@indus.roados.demo` (open on a phone-sized window), `logistics@blue.roados.demo` (business customer),
`ops@highway-rescue-karachi.roados.demo` (roadside provider), `admin@roados.demo`.

All demo accounts share one password, which depends on where ATLAS is running:

| Where | Password |
|---|---|
| Local copy, after the seed command above | `ATLAS-Demo-2026!` |
| Live AWS site | `RoadOS-Demo-2026!` (seeded before the project was renamed to ATLAS) |

The demo account buttons on the sign-in page fill in the live site's password. On a local copy, type the local one.

Developer loop without containers for the app: see [docs/deployment/LOCAL_SETUP.md](docs/deployment/LOCAL_SETUP.md)
(`make api`, `make web`, `make simulator`). Run the demo scenarios: `python -m scenario_runner all` (from
`simulation/`).

## Architecture in one paragraph

A modular monolith (`services/core/roados`, FastAPI + SQLAlchemy + PostgreSQL/PostGIS) with 16 domain modules that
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
| Screenshots | [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md) |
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
