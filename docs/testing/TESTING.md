# Testing guide

| Layer | Tooling | Location | Run |
|---|---|---|---|
| Backend unit + integration (real PostGIS, Redis, S3, SMTP; schema built by Alembic) | pytest | `services/core/tests` | `make test` |
| Kafka integration (real Redpanda) | pytest `-m kafka` | `tests/test_kafka_integration.py` | included in `make test` when Redpanda is up; skipped otherwise |
| Web unit/component | Vitest + Testing Library | `apps/web/src/__tests__` | `make test-web` |
| End-to-end UI | Playwright (desktop + mobile driver) | `apps/web/e2e` | `npx --prefix apps/web playwright test` against `make stack && make seed` |
| End-to-end business scenarios | scenario runner (HTTP) | `simulation/scenario_runner` | `python -m scenario_runner all --api http://localhost:8080` |
| Infrastructure | helm lint, kubeconform, terraform validate, docker compose config | CI | `.github/workflows/ci.yml` |

Backend suites: identity, freight marketplace, shipment state machine, dispatch (matching, full delivery to invoice,
concurrent double-booking, saga compensation, driver rejection), tracking (validation, late points, deviation,
stationary, geofences, simulation runs), roadside (breakdown → recovery, replacement vehicle), maintenance (alerts →
work order → availability, fuel anomalies, expiring documents), billing (tax, simulated/recorded payments,
idempotency, refunds, ledger balance, dispute hold), events (contract validation, idempotent consumers, retry →
dead letter → replay, SMTP outage), tenant isolation (cross-tenant reads/writes, role enforcement, forged/revoked
tokens, malicious uploads), architecture (module boundaries, event catalogue completeness, standalone service boot).

Each test starts from empty tables (TRUNCATE) in the separate `roados_test` database; the demo database is untouched.

A feature counts as done only when business logic, persistence, validation, authorization, API, UI and tests work
together — see `docs/STATUS.md` for where that is and is not yet the case.
