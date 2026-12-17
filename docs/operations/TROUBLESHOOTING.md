# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| API `/health/ready` 503 `database: False` | Docker Desktop stopped or postgres container down: `docker compose up -d` |
| Login returns 429 | Auth rate limit (20/min per IP). Wait a minute; the seed and scenario runner reuse sessions |
| Map tiles blank for a few seconds | OpenFreeMap tiles load slowly on first view; set `VITE_MAP_STYLE_URL` to another MapLibre style if needed |
| "Simulation mode — N trips queued; simulator not reporting" | Start the simulator (`make simulator` or `docker compose up -d simulator`); after re-seeding restart it so it reads the new `.demo-keys.json` |
| Simulated trucks don't move after a restart | Runs abandoned by a crashed simulator are reclaimed after 2 minutes |
| Gateway 502 after recreating containers | Fixed: nginx re-resolves upstreams (`resolver` + variables). Rebuild the web image if you run an old one |
| Port 8000 already in use | Another local app uses it; RoadOS dev API runs on 8010 |
| Dispatch shows "no eligible trucks" | Expand "why?" — every exclusion has a reason (capacity, category, expired documents, overlapping reservation, maintenance) |
| Events not processed in containers | `docker exec roados-redpanda-1 rpk group list`; check worker logs; System health → dead letters (Replay) |
| `alembic check` fails in CI | Models changed without a migration: `alembic revision --autogenerate -m "..."` and review it |
| Tests fail with connection refused | Tests need `docker compose up -d` (PostGIS on 55432, Redis 56379, SeaweedFS 58333, Mailpit 51025) |
