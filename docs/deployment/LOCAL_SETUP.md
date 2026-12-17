# Local setup

Prerequisites: Docker Desktop (≥ 8 GB memory for the full stack), Python 3.12, Node 22+, Git Bash (Windows) or a
POSIX shell. Optional: kind + kubectl (local Kubernetes), Terraform (validation only).

## Option A — everything in containers (closest to production)

```bash
cp .env.example .env                       # set JWT_SECRET
docker compose up -d                       # postgres/postgis, redis, redpanda, s3 (seaweedfs), mailpit
docker compose --profile app up -d --build # migrate job, api, tracking, worker, gateway, simulator (Kafka event bus)
docker compose --profile app run --rm -v "$PWD:/out" -e ROADOS_DEMO_KEYS_FILE=/out/.demo-keys.json api roados seed --reset
docker compose restart simulator           # picks up the simulator keys written to .demo-keys.json
```

Open **http://localhost:8080**. Sign in with a demo account (password `RoadOS-Demo-2026!`, see the login page).
The simulator reads `.demo-keys.json` written by `make seed`; restart it after seeding: `docker compose restart simulator`.

## Option B — host processes (fastest edit/run loop)

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -e "services/core[dev]"   # bin/ on macOS/Linux
npm --prefix apps/web ci
docker compose up -d
make migrate && make seed
make api        # API + all background jobs in one process, inline event bus, http://127.0.0.1:8010
make web        # Vite dev server http://localhost:5173 (proxies /api to :8010)
make simulator  # drives the queued demo trips with SIMULATED GPS
```

## Ports

| Service | Port | Notes |
|---|---|---|
| Web + API gateway (containers) | 8080 | |
| API (host dev) | 8010 | 8000 is often taken |
| Vite dev server | 5173 | |
| PostgreSQL | 55432 | db `roados` (demo), `roados_test` (tests) |
| Redis | 56379 | |
| Redpanda (Kafka) | 19092 | `docker exec roados-redpanda-1 rpk group list` |
| S3 (SeaweedFS) | 58333 | |
| Mailpit UI | 58025 | every e-mail RoadOS sends locally lands here |
| Prometheus / Grafana / Jaeger | 59090 / 53000 / 56686 | `make observability` |
| OSRM | 55000 | `make routing` (downloads ~160 MB OpenStreetMap extract for Pakistan) |

## Real road-network routing (optional)

```bash
docker compose --profile routing up -d osrm   # one-off: downloads the Geofabrik Pakistan extract (~160 MB)
                                              # and builds the OSRM graph (~5-10 min); later starts are instant
echo "OSRM_URL=http://osrm:5000" >> .env       # containers; host dev: OSRM_URL=http://localhost:55000
docker compose --profile app up -d             # recreates api/tracking/worker with the new setting
```

New routes then follow real roads and are labelled `ROAD_NETWORK` / provider `osrm` (car-profile durations ×1.25 for
trucks; still no live traffic). Trips created before switching keep the route they were planned with; use
**Recalculate route** on a trip to re-plan it. Without OSRM, routes use the built-in corridor graph and are labelled
`APPROXIMATE_CORRIDOR`. If OSRM stops responding, RoadOS falls back to the corridor graph automatically.

## Reset the demo

`make seed` truncates every table (refused outside `local`/`test` unless `ROADOS_ALLOW_RESET=1`) and recreates the
dataset through the public API in about 2 minutes.
