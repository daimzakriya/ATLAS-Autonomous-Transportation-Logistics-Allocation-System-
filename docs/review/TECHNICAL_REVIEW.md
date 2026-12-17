# RoadOS pre-launch technical review

**Date:** 2026-12-17 · **Baseline:** commit `15c426a` · **Scope:** backend (`services/core`), web and driver app
(`apps/web`), gateway, Kafka pipeline, Helm/Kubernetes, Terraform/AWS, CI/CD, operations

Reviewed the way a platform team signs off a launch: read the security-sensitive and data-path code, probed the
running stack, profiled the hot path, load-tested it, ran a restore drill, and re-ran every test suite after the
fixes. Every finding was reproduced or read in the code. Two first-pass findings turned out to be wrong and are
recorded as corrections rather than silently dropped.

## Verdict

**Before:** solid foundations, not launch-ready. One header let anyone bypass login rate limiting; the GPS path
saturated one CPU core at ~70 fixes/s; a driver or truck could be on two trips at once, which misfiled breakdowns
and GPS; the worker could not run more than one copy; event bookkeeping tables grew forever; the production event
bus was a single non-durable broker; there was no restore procedure.

**After:** all Critical/High findings and all Medium findings except L5 are fixed and covered by tests. The same
load now passes every latency objective with headroom. What remains before real users is listed at the end.

## Results

| Check | Before | After |
|---|---|---|
| Backend tests (real PostGIS, Redis, S3, SMTP, Redpanda) | 49 passed | **69 passed** (20 new regression tests) |
| Web unit tests | 7 passed | **10 passed** |
| Browser end-to-end (Playwright, desktop + mobile driver) | 5 passed, 1 skipped | **6 passed** |
| Business scenarios 1–5 (Kafka stack) | 5/5 (on a fresh seed) | **5/5**, now re-runnable on a used database |
| Migrations vs models (`alembic check`), ruff, tsc | clean | clean |
| Helm lint: local / staging / production · kubeconform | 2 profiles | **3 profiles**, production render 20/20 valid |
| Terraform validate | staging | **staging + production** |
| Restore drill | never done | **pass** (see `docs/operations/BACKUP_RESTORE.md`) |

### Load test (same load, same machine, same method)

40 dispatchers polling the screens + 400 GPS devices reporting every 5 s, 90 s, through the nginx gateway, run
inside the Docker network as 4 parallel generators (`simulation/load_test`, merged with `load_test.merge`). The
"before" run used the baseline code mounted into the same image.

| Endpoint (p50 / p95 ms) | Before | After | Objective (p95) |
|---|---|---|---|
| GPS ingest | 129 / **780** | 20 / **100** | 300 |
| Control-tower positions | 217 / **938** | 40 / **208** | 400 |
| Active trips | 58 / 228 | 65 / 261 | 500 |
| Shipments list | 89 / 338 | 88 / 339 | 500 |
| Dashboard | 44 / 178 | 45 / 206 | 800 |
| Throughput | 106 req/s, 72 fixes/s | 111 req/s, 75 fixes/s | |
| Tracking service CPU | 117 % (saturated, GIL-bound) | 72 % over 2 processes | |
| Verdict | **FAIL** (GPS, control tower) | **PASS** | |

Profiling showed why: each GPS request spent 8.7 of 19 ms authenticating the API key, which committed
`last_used_at` (an fsync) on every request, and the tracking service was one process that also ran the GPS consumer.

Two measurement lessons are written into `docs/testing/TESTING.md`: Docker Desktop's port forwarder on Windows adds
seconds of latency (run load tests inside the Docker network), and one Python generator saturates near 100 req/s
(a first single-generator run blamed RoadOS for the generator's own queueing).

## Findings and status

Severity: **Critical** = launch blocker · **High** = must fix before real users · **Medium** = fix before scale ·
**Low** = hygiene / accepted.

### High

| ID | Finding | Evidence | Fix | Status |
|---|---|---|---|---|
| H1 | **Rate limiting and audit IPs could be spoofed.** The app trusted the first `X-Forwarded-For` entry, nginx appended to the client's header, and uvicorn trusted every proxy. | 25 failed logins with forged headers: all 401, never 429. | Trust only the last `TRUSTED_PROXY_HOPS` entries (1 local, 2 on AWS: ALB + gateway); uvicorn proxy headers off. | Fixed; forged headers now hit 429 after 20 |
| H2 | **GPS ingestion saturated at ~70 fixes/s.** API-key auth committed on every request; one process for HTTP + consumer. | Profile + load test above. | Verified keys cached 30 s (revocation immediate in the revoking process), `last_used_at` at most once a minute, tracking runs 2 processes per pod, `roados tracking-consumer` as an optional separate deployment. | Fixed; p95 780 → 100 ms |
| H3 | **GPS points could be lost; one bad point stalled tracking.** On a failed batch the consumer rewound only one partition (next commit skipped the others) and a poison point failed every retry. | `RawPointsConsumer` | Rewind every partition; on failure retry point by point and dead-letter points that fail on their own; infrastructure errors re-read the batch. | Fixed, 3 tests |
| H4 | **Worker could not be highly available.** Every replica would run every job: duplicate detections and out-of-order events. Relay shared a thread with slow jobs. | `worker.py`, Helm `replicas: 1` | Postgres advisory-lock leader election for singleton jobs (failover in ~5 s), relay in its own thread, 2 replicas + PDB. | Fixed, 2 tests |
| H5 | **Unbounded table growth** of outbox, processed-event markers, delivery attempts, resolved failures. | No retention job. | Hourly batched purge with configurable windows; markers kept longer than Kafka retention; dead-lettered events keep their outbox row. Indexes in migration 0004. | Fixed, 1 test |
| H6 | **Web pages had no security headers; no CSP; no compression.** nginx drops server-level `add_header` in any location with its own. | `curl -I /login` | Shared header include in every location, Content-Security-Policy, COOP, gzip, source maps not served. | Fixed; main bundle 1.26 MB → 28 KB on the wire |
| H7 | **No backup/restore procedure.** | — | Runbook (RDS point-in-time restore, RPO/RTO), `scripts/db-backup.sh` / `db-restore.sh` (refuses to overwrite live data), restore drill recorded. | Fixed |
| H9 | **Production event bus was one dev-mode Redpanda pod** (no replication, relaxed fsync) — a single pod loss means an event outage and possible loss. *(Raised first as "no Kafka on AWS"; see corrections.)* | `values.yaml`, `dataplane.yaml` | Terraform `msk` module (TLS + SASL/SCRAM, credentials in Secrets Manager, RF 3, `min.insync.replicas` 2); app Kafka security settings; `values-production.yaml`. Staging keeps the cheap pod, labelled as such (`enable_msk` to switch). | Fixed (validated; not applied to AWS) |
| D1 | **A driver or truck could be on two running trips at once** (found while verifying). Reservations only cover each trip's *planned* window, so after a trip ran late its driver/truck could start another; breakdown reports, the driver's phone GPS and device GPS then attached to an arbitrary one. A query also preferred *accepted* over *in-progress* trips. | 3 demo drivers were in this state; breakdown INC-2026-000004 was filed against a stale trip. | Partial unique indexes (one running trip per driver and per vehicle, migration 0005 refuses to run until duplicates are resolved), start-trip check with a clear error, matching/assignment treat an overdue running trip as busy, ordering fixed. | Fixed, 3 tests; demo data repaired through the normal driver/dispatcher flow |

### Medium

| ID | Finding | Fix | Status |
|---|---|---|---|
| M1 | Control-tower positions scanned **all tenants'** active trips and ran 2 queries + 1 Redis call per truck. | Org-scoped joined query + one Redis pipeline: constant query count. | Fixed, test asserts constant queries |
| M2 | Delay detection evaluated every trip on the platform in one transaction. | One short transaction per trip; failures isolated. | Fixed |
| M3 | No `statement_timeout` / `lock_timeout` / idle-in-transaction timeout. | Connection-level timeouts (30 s / 10 s / 60 s, configurable), pool timeout and recycle. | Fixed |
| M4 | Development secrets accepted in `staging`. | Refused in staging and production (and Kafka SASL credentials required with SASL_SSL). | Fixed, test |
| M5 | A member manager could demote or remove an owner. | Only owners (or platform admins) change or remove owners. | Fixed, test |
| M6 | Web app: no error boundary, public source maps, one 1.26 MB bundle. | App-level + per-page error boundary (explains stale deploys), hidden source maps, route-level code splitting (map library only on map pages). | Fixed, 3 tests |
| M7 | Driver app hid location failures; breakdowns could be sent without a location. Seen in practice: the phone test sent 0 positions. | Live sharing status (last sent, accuracy, blocked-permission guidance, upload errors), retry, and a required description when no location was captured. | Fixed |
| M8 | Two browser tabs refreshing at once triggered refresh-token reuse detection and signed the user out. | Refresh serialised across tabs (Web Locks) and adopts a token another tab already rotated; tabs sync sign-in/out. | Fixed |
| M9 | Kafka replication factor hard-coded to 1. | `KAFKA_REPLICATION_FACTOR`, partitions configurable. | Fixed |
| M10 | Only a staging Terraform environment. | `envs/production`: 3 AZs, Multi-AZ RDS with 14-day PITR, Performance Insights, deletion protection, Redis failover, MSK, private nodes. | Fixed (validated; not applied) |
| M11 | Strict login rate limit also covered `/auth/me` (loaded on every page) and all limits were per IP: an office or a mobile carrier's shared address (CGNAT) would lock out many users; the app then hung on "Loading your workspace…". *(Found while verifying H1.)* | Strict limit only on credential endpoints; signed-in traffic limited per credential; the app shows an error with retry instead of hanging. | Fixed, test |

### Low / accepted

| ID | Finding | Decision |
|---|---|---|
| L1 | Per-account lockout lets an attacker lock a known user out for 15 min. | Accepted (standard trade-off); the IP limit (H1) is the first line. |
| L2 | Reference numbers come from one counter row per scope. | Fine to thousands of bookings/min; sharded counters if ever needed. |
| L3 | API docs were public. | Fixed: off when `ROADOS_ENV=production` (spec published in `docs/api`). |
| L4 | NetworkPolicies restrict ingress only. | Add egress policies per cluster once DNS/AWS endpoints are fixed. |
| L5 | Access and refresh tokens live in `localStorage`. | Open. Mitigated by the CSP (H6). Planned: refresh token in an httpOnly, SameSite cookie. |

### Corrections to the first pass

* **"C1: no Kafka on AWS" was wrong.** Redpanda is enabled separately from the dev data plane, so AWS would have had
  a broker: a single dev-mode pod. Re-classified as H9 (durability), fixed with MSK for production.
* **"H8: pods run without a security context" was wrong.** Every workload already sets `runAsNonRoot`, a read-only
  root filesystem, dropped capabilities and the RuntimeDefault seccomp profile through shared Helm helpers that the
  first search missed. No change needed.

## What was verified as solid

* Tenant isolation: every by-ID lookup checks the caller's organisation (404 otherwise).
* Money: payments lock the invoice row, refuse overpayment and post balanced double-entry journals in `NUMERIC(18,2)`.
* Double booking of planned windows: Postgres exclusion constraints (now complemented by D1 for running trips).
* Auth: argon2id, timing-equalised login, 15-minute access tokens, rotating refresh tokens with family revocation.
* Events: outbox in the business transaction, idempotent consumers, retries with backoff, dead-lettering, replay.
* Containers non-root; RDS/S3/Redis encrypted; S3 public access blocked; CI scans images, dependencies and secrets.

## Still open before real users

1. Deploy to AWS (staging, then production) and run the failure drills there; nothing here has run on AWS yet.
2. Run CI on GitHub (never run: the repository is not pushed).
3. L5: move the refresh token to an httpOnly cookie.
4. External penetration test and a load test at real target scale on AWS-sized infrastructure.
5. Real integrations remain simulated by design: payment gateway, SMS, telematics devices.
