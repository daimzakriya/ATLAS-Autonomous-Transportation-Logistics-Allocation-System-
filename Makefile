# RoadOS developer commands. Windows: run from Git Bash. Python venv: .venv (python -m venv .venv).
PY ?= .venv/Scripts/python
ifeq ($(OS),)
PY = .venv/bin/python
endif
export DATABASE_URL ?= postgresql+psycopg://roados:roados@localhost:55432/roados

.PHONY: up down install migrate seed api web simulator test test-web lint stack stack-down observability routing kind drills

up:            ## start data plane (postgres/postgis, redis, redpanda, s3, mailpit)
	docker compose up -d
down:
	docker compose down
install:       ## backend + web dependencies
	$(PY) -m pip install -e "services/core[dev]" && npm --prefix apps/web ci
migrate:
	cd services/core && ../../$(PY) -m roados.cli migrate
seed:          ## wipe & load the demo dataset (local only)
	cd services/core && ROADOS_DEMO_KEYS_FILE=../../.demo-keys.json ../../$(PY) -m roados.cli seed --reset
api:           ## API + background jobs in one process (dev, inline event bus) on :8010
	cd services/core && EVENT_BUS=inline ../../$(PY) -m roados.cli api --port 8010 --with-worker
web:           ## Vite dev server on :5173 (proxies /api to :8010)
	npm --prefix apps/web run dev
simulator:     ## GPS simulator for all demo carriers
	cd simulation && ../$(PY) -m gps_simulator run --api http://127.0.0.1:8010 --keys-file ../.demo-keys.json
test:          ## backend test-suite (needs `make up`)
	cd services/core && ../../$(PY) -m pytest
test-web:
	npm --prefix apps/web test
lint:
	cd services/core && ../../$(PY) -m ruff check roados tests && npx --prefix apps/web tsc -b apps/web
stack:         ## full containerised stack: Kafka event bus, separate tracking service, gateway on :8080
	docker compose --profile app up -d --build
stack-down:
	docker compose --profile app --profile observability down
observability: ## Prometheus :59090, Grafana :53000, Jaeger :56686, Loki
	OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 docker compose --profile app --profile observability up -d
routing:       ## OSRM with the OpenStreetMap Pakistan extract (~200 MB download, ~10 min preprocessing)
	docker compose --profile routing up -d && echo "then set OSRM_URL=http://osrm:5000 (containers) or http://localhost:55000 (host)"
kind:          ## local Kubernetes deployment
	bash scripts/kind-up.sh
drills:        ## Kubernetes self-healing / rolling update / scaling drills
	bash scripts/drill-k8s.sh
