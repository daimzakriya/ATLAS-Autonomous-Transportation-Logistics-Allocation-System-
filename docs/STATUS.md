# ATLAS — implementation status

_Last updated 2026-12-30. Evidence for every "verified" claim is a test or a command listed below._

## Summary

A working, integrated platform runs on AWS (EKS, Sydney region) and locally in two modes: host processes with an in-process event bus, and a
containerised stack with Kafka (Redpanda), a separately deployed tracking service, a worker and an nginx gateway.
Freight → booking → dispatch → tracking → delivery → invoice and breakdown → roadside recovery work end to end through
the UI and the API. The AWS staging environment is created with Terraform, deployed with Helm and updated by GitHub
Actions on every push to `main`. It has been **paused since 2026-12-25** to save cost, so the live site is offline until it
is resumed.

## Implemented and verified

| Area | What works | Evidence |
|---|---|---|
| Identity & tenancy | Registration with org, login, rotating refresh tokens with reuse detection, logout, e-mail verification, password reset, lockout, sessions, invitations, multi-role memberships, org approval/suspension, API keys | test_identity, test_tenant_isolation |
| RBAC & isolation | 9 roles × 4 org types; server-side checks; cross-tenant reads/writes return 404 | test_tenant_isolation (5 tests) |
| Marketplace | Publish with PostGIS eligibility, notifications, quotes, counter/revise/withdraw, comparison, idempotent accept, concurrent-accept safety, losing offers closed, ratings | test_freight_marketplace, scenario 3 |
| Shipments | 22-state machine with actor rules, timeline, S3 documents with sniffing, POD, extra charges with approval, cancellation, disputes, recipient tracking page | test_shipment_state_machine, test_dispatch |
| Fleet & drivers | Vehicles, compliance expiry, inspections (failing inspection blocks departure), status history, utilisation/downtime, drivers with licence classes and availability windows | test_dispatch, test_maintenance |
| Dispatch | Explainable rule-based matching, assignment saga with compensation, DB exclusion constraints, driver accept/reject, trip lifecycle, reassignment with confirmation, exceptions | test_dispatch (5 tests incl. concurrency and injected failure) |
| Tracking | Batch ingestion with validation, Redis CAS (late points), monthly partitions, progress, deviation (distance+duration, accuracy filter), stationary, geofences, signal loss, simulation runs | test_tracking (4), scenario 5, live simulator |
| Routing | OSRM on the real Pakistan road network (docker compose and both AWS profiles), corridor graph (42 towns, 46 edges) as fallback, alternatives, Redis cache, honest labels | unit checks, UI |
| Roadside | Driver/dispatcher reporting (offline-safe), configurable priority rules, escalation, provider directory + verification, PostGIS matching with cost/ETA, approval limit, job lifecycle, repair orders, evidence, resolution (repaired / towed / replacement) | test_roadside (2), scenario 2 |
| Maintenance & fuel | Schedules, rule-based alerts (service due/overdue, documents, licences, fuel anomaly, repeated breakdowns), work orders with parts/labour, odometer, fuel efficiency | test_maintenance (3), scenario 4 |
| Billing | Event-driven invoices with tax and approved extras, recorded and **simulated** payments, idempotent payments, refunds, settlements, balanced double-entry ledger, reports, dispute holds | test_billing (2) |
| Events | Catalogue with JSON-schema validation, transactional outbox, Kafka relay, 4 consumer groups, idempotency, retries, dead letters (+ `roados.dlq`), replay | test_events (4), test_kafka_integration |
| Notifications | In-app inbox, e-mail via SMTP (Mailpit locally), preferences, retries/DLQ, redaction of secret links | test_events |
| Analytics | Carrier, shipper, provider and platform dashboards from live SQL | UI, e2e |
| Web app | Role-aware app for every role, control tower map, dispatch, marketplace, shipments, fleet, drivers, incidents, maintenance, finance, customers, settings, admin console, provider console | browser checks, Playwright (5 passed) |
| Driver PWA | Mobile layout, jobs, milestones, inspection, breakdown report, POD with camera, phone-location sharing (MANUAL_UPDATE), IndexedDB offline queue, service worker | browser check, e2e (mobile project) |
| Simulator & seed | External simulator (7 profiles, time acceleration, run reclaim after crash); seed builds the full demo dataset through the API | live runs, scenario runner |
| Containers | Backend + web/gateway images, compose profiles (app, observability, routing) | compose stack running; drill A |
| CI/CD | GitHub Actions: lint, migrations check, tests with service containers, web build/tests, image build + Trivy, gitleaks, audits, helm lint + kubeconform, terraform validate; OIDC deploy workflow; manual infra workflow | CI and Deploy pass on GitHub (2026-12-25) |

## Test results (this environment)

Latest full local verification: 2026-12-17, after the pre-launch review (`docs/review/TECHNICAL_REVIEW.md`). The table
shows those results; the last two rows are newer.

| Suite | Result |
|---|---|
| Backend pytest (real PostGIS, Redis, S3, SMTP, Redpanda) | **69 passed** |
| Web unit tests (Vitest) | **10 passed** |
| Playwright E2E against the container stack (desktop + mobile driver) | **6 passed** |
| Scenario runner (scenarios 1–5) against the Kafka stack | **5 / 5 pass** (re-runnable: cleans up its own trips) |
| Load test: 40 dispatchers + 400 GPS devices (75 fixes/s) | **all p95 objectives met** (GPS ingest p95 100 ms) |
| Restore drill (backup → new database, row counts compared) | pass |
| `alembic check` (models vs migrations) | clean |
| `ruff` / `tsc -b` / `vite build` | clean (web build runs in a container: Windows Application Control blocks Rollup's native module on this PC) |
| `helm lint` (local, staging, production) / kubeconform (production render) | pass / 20 valid |
| `terraform validate` (staging, production) | valid |
| Failure drill A (kill tracking container) | restarted healthy in ~12 s, ingestion continued, lag 0 |
| Load test inside EKS: 42 dispatchers + 420 GPS trucks, 4 minutes (2026-12-19) | 0 errors at 117 requests/s after the connection-budget fix; **GPS ingest p95 717 ms misses its 300 ms target** |
| GitHub Actions CI (2026-12-25) | all jobs pass: backend, web, Terraform, Helm, security scans, image builds |

Bugs found and fixed while verifying: extracted tracking service failed to map cross-module foreign keys (now
covered by a standalone-boot test); nginx gateway kept stale upstream IPs after container recreation; simulated payment
status exceeded its column; refunds wrongly re-opened settled invoices; simulator could not reclaim runs after a crash;
simulations could be started for broken-down trucks. The review fixed a further 20 findings (rate-limit spoofing, GPS
throughput, GPS loss on failed batches, worker HA, two running trips per driver, and more).

## Partially implemented

* **Kubernetes:** the Helm chart runs on EKS. The local kind cluster and the Kubernetes failure drills
  (`scripts/kind-up.sh`, `scripts/drill-k8s.sh`) are scripted but have not been run.
* **Observability stack:** Prometheus and all 7 Grafana dashboards run in the EKS cluster and show live data.
  Loki/Promtail and Jaeger exist only in the local `observability` profile, which has not been verified.
* **HTTPS:** the AWS site uses plain HTTP because no domain or certificate is set up, so browsers block phone location
  sharing there. The demo uses the GPS simulator.
* **Kafka on AWS:** staging runs one Redpanda broker inside the cluster. Amazon MSK is written in Terraform but not
  available on the current AWS account.
* **Offline driver app:** actions are queued and replayed safely; job details are only available offline if already
  loaded (API responses are not cached by the service worker).
* **UI coverage of secondary APIs:** trailers, driver/vehicle document uploads, customer contacts, shipment line items,
  per-event notification preferences and provider ratings for roadside jobs exist in the API but have minimal or no UI.
* **Delay detection:** compares remaining route distance against observed straight-line ground speed (or the planned
  average); good enough to flag delays, not a traffic-aware prediction.
* **Demo analytics:** historical deliveries are back-dated by the seed, so "average delivery time" on demo data is not
  meaningful.

## Not implemented

Real payment gateway · push notifications · SSO/MFA · PostgreSQL row-level security · native mobile apps · predictive
(ML) maintenance · a running production environment (Terraform code only) · External Secrets manifests (documented manual
secret creation) · real telematics device integrations · custom/depot geofences ·
PDF invoice generation (print view only) · platform-wide vehicle list page for admins.

## Deployment status

| Target | Status |
|---|---|
| Local, host processes | running and verified |
| Local, Docker Compose with Kafka | running and verified (gateway on :8080) |
| Local Kubernetes (kind) | scripted, not executed |
| AWS staging (EKS, RDS, ElastiCache, S3, ECR, ALB; `ap-southeast-2`) | **paused** since 2026-12-25 to save cost (servers and database stopped, data kept); ran from 2026-12-19, deployed by GitHub Actions |
| AWS production | Terraform code validated, not provisioned |

Estimated AWS cost: ~USD 6–7/day running, ~USD 3/day paused — see `docs/deployment/COST.md`.

## Suggested next milestones

1. Add a domain and HTTPS for the AWS site.
2. Bring GPS ingest under its 300 ms target (cluster autoscaling or larger nodes), then measure again; run the
   Kubernetes failure drills.
3. httpOnly-cookie refresh tokens, PostgreSQL RLS as defence in depth, MFA for admins.
4. Cache job details for offline drivers; UI for trailers/documents/contacts.
5. Pause or destroy AWS staging after the demo to stop the cost.
