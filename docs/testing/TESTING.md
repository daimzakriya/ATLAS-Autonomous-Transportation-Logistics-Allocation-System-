# Testing guide

| Layer | Tooling | Location | Run |
|---|---|---|---|
| Backend unit + integration (real PostGIS, Redis, S3, SMTP; schema built by Alembic) | pytest | `services/core/tests` | `make test` |
| Kafka integration (real Redpanda) | pytest `-m kafka` | `tests/test_kafka_integration.py` | included in `make test` when Redpanda is up; skipped otherwise |
| Web unit/component | Vitest + Testing Library | `apps/web/src/__tests__` | `make test-web` |
| End-to-end UI | Playwright (desktop + mobile driver) | `apps/web/e2e` | `npx --prefix apps/web playwright test` against `make stack && make seed` |
| End-to-end business scenarios | scenario runner (HTTP) | `simulation/scenario_runner` | `python -m scenario_runner all --api http://localhost:8080` |
| Load / performance | asyncio load generator with SLOs (p95 per endpoint, error rate) | `simulation/load_test` | see below |
| Backup / restore | restore drill (pg_dump → new database, row counts compared) | `scripts/db-backup.sh`, `db-restore.sh` | `docs/operations/BACKUP_RESTORE.md` |
| Infrastructure | helm lint, kubeconform, terraform validate, docker compose config | CI | `.github/workflows/ci.yml` |

Backend suites: identity, freight marketplace, shipment state machine, dispatch (matching, full delivery to invoice,
concurrent double-booking, saga compensation, driver rejection), tracking (validation, late points, deviation,
stationary, geofences, simulation runs), roadside (breakdown → recovery, replacement vehicle), maintenance (alerts →
work order → availability, fuel anomalies, expiring documents), billing (tax, simulated/recorded payments,
idempotency, refunds, ledger balance, dispute hold), events (contract validation, idempotent consumers, retry →
dead letter → replay, SMTP outage), tenant isolation (cross-tenant reads/writes, role enforcement, forged/revoked
tokens, malicious uploads), architecture (module boundaries, event catalogue completeness, standalone service boot).

Each test starts from empty tables (TRUNCATE) in the separate `roados_test` database; the demo database is untouched.

## Load testing

`python -m load_test` simulates dispatchers polling the screens and GPS devices reporting through the telematics API,
then checks p95 latency and error-rate objectives (`SLO_P95_MS` in `simulation/load_test/__main__.py`). It only drives
parked vehicles, so demo trips get no false alerts. Run it **inside the Docker network** (Docker Desktop's port
forwarding on Windows/macOS adds seconds of latency of its own) and **with the rate limiter off** for the target,
because all virtual users share one client address:

```bash
RATE_LIMIT_ENABLED=false docker compose --profile app up -d api tracking
# one Python generator saturates at ~100 req/s, so run shards in parallel and merge them
for n in 1 2 3 4; do docker run -d --rm --network roados_default -v "$PWD/simulation:/sim:ro" \
  -v "$PWD/.demo-keys.json:/keys.json:ro" -v "$PWD/backups:/out" -w /sim roados/backend:local \
  python -m load_test --base http://gateway:8080 --keys-file /keys.json --users 10 --trucks 100 \
  --duration 90 --raw --no-slo --json /out/shard$n.json; done
# when they finish:
(cd simulation && python -m load_test.merge ../backups/shard*.json)
docker compose --profile app up -d api tracking      # rate limiter back on
```

Results are recorded in `docs/review/TECHNICAL_REVIEW.md`.

A feature counts as done only when business logic, persistence, validation, authorization, API, UI and tests work
together — see `docs/STATUS.md` for where that is and is not yet the case.
