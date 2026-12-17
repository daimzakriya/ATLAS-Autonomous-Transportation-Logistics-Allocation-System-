"""RoadOS load test: concurrent dispatcher screens + GPS telematics ingestion through the public gateway.

    python -m load_test --base http://localhost:8080 --users 40 --trucks 400 --duration 120

* Readers: N virtual dispatchers (spread over the demo carriers) loop over the screens the web app polls
  (control tower positions, trips, shipments, dashboard, notifications) with a short think time.
* Writers: M virtual trucks report a GPS fix every `--gps-interval` seconds through the telematics API
  (X-API-Key, source DEVICE_REPORTED). Only parked (AVAILABLE, no active trip) vehicles are used and fixes jitter
  around their current position, so the run does not create deviation/delay alerts in demo data. Trucks are
  multiplexed over the carriers' real vehicles; each virtual truck keeps its own monotonic timestamps.

The rate limiter must be off for the target (RATE_LIMIT_ENABLED=false), otherwise one client IP is throttled.
Prints throughput, latency percentiles and error counts per endpoint; exits non-zero if any SLO is breached.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import httpx

READ_ENDPOINTS = [
    ("tracking.vehicles", "/api/v1/tracking/vehicles", {}),
    ("trips.active", "/api/v1/trips", {"status": "IN_PROGRESS"}),
    ("shipments.list", "/api/v1/shipments", {"limit": 25}),
    ("analytics.dashboard", "/api/v1/analytics/dashboard", {}),
    ("notifications", "/api/v1/notifications", {"limit": 20}),
]
# p95 latency objectives (ms) at the tested load; breaching any one fails the run.
SLO_P95_MS = {"tracking.vehicles": 400, "trips.active": 500, "shipments.list": 500, "analytics.dashboard": 800,
              "notifications": 300, "gps.ingest": 300}
SLO_ERROR_RATE = 0.01


class Stats:
    def __init__(self) -> None:
        self.lat: dict[str, list[float]] = defaultdict(list)
        self.err: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def add(self, name: str, ms: float, status: int | str) -> None:
        self.lat[name].append(ms)
        if not (isinstance(status, int) and status < 400):
            self.err[name][str(status)] += 1


async def login(c: httpx.AsyncClient, email: str, password: str) -> str:
    r = await c.post("/api/v1/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    return r.json()["access_token"]


async def reader(c: httpx.AsyncClient, token: str, stats: Stats, stop: float) -> None:
    h = {"Authorization": f"Bearer {token}"}
    while time.monotonic() < stop:
        name, path, params = random.choice(READ_ENDPOINTS)
        t0 = time.perf_counter()
        try:
            r = await c.get(path, params=params, headers=h)
            status: int | str = r.status_code
        except httpx.HTTPError as e:
            status = type(e).__name__
        stats.add(name, (time.perf_counter() - t0) * 1000, status)
        await asyncio.sleep(random.uniform(0.5, 1.5))  # think time between screen refreshes


async def truck(c: httpx.AsyncClient, key: str, vehicle: dict, stats: Stats, stop: float, interval: float) -> None:
    lat, lon = vehicle["lat"], vehicle["lon"]
    await asyncio.sleep(random.uniform(0, interval))  # spread the fleet over the interval
    while time.monotonic() < stop:
        lat += random.uniform(-0.00005, 0.00005)
        lon += random.uniform(-0.00005, 0.00005)
        body = {"points": [{"vehicle_id": vehicle["id"], "lat": round(lat, 6), "lon": round(lon, 6),
                            "recorded_at": datetime.now(UTC).isoformat(), "speed_kph": 0, "heading": 0,
                            "accuracy_m": 8, "source": "DEVICE_REPORTED"}]}
        t0 = time.perf_counter()
        try:
            r = await c.post("/api/v1/tracking/locations", json=body, headers={"X-API-Key": key})
            status: int | str = r.status_code
        except httpx.HTTPError as e:
            status = type(e).__name__
        stats.add("gps.ingest", (time.perf_counter() - t0) * 1000, status)
        await asyncio.sleep(interval)


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--keys-file", default=str(Path(__file__).resolve().parents[2] / ".demo-keys.json"))
    ap.add_argument("--users", type=int, default=40, help="concurrent dispatcher sessions")
    ap.add_argument("--trucks", type=int, default=400, help="virtual GPS devices")
    ap.add_argument("--gps-interval", type=float, default=5.0, help="seconds between fixes per truck")
    ap.add_argument("--duration", type=int, default=120, help="seconds")
    ap.add_argument("--json", help="also write the report to this file")
    ap.add_argument("--raw", action="store_true", help="include raw latencies in --json (to merge parallel runs)")
    ap.add_argument("--no-slo", action="store_true", help="report only (when merging shards)")
    a = ap.parse_args()

    keys = json.loads(Path(a.keys_file).read_text(encoding="utf-8"))
    password = keys["password"]
    limits = httpx.Limits(max_connections=a.users + a.trucks, max_keepalive_connections=a.users + a.trucks)
    async with httpx.AsyncClient(base_url=a.base, timeout=30, limits=limits) as c:
        carriers = []  # (slug, api key, parked vehicles)
        for org_name, api_key in keys["simulator_api_keys"].items():
            slug = org_name.split()[0].lower()
            tok = await login(c, f"owner@{slug}.roados.demo", password)  # only Indus has a separate dispatcher
            r = await c.get("/api/v1/tracking/vehicles", headers={"Authorization": f"Bearer {tok}"})
            r.raise_for_status()
            parked = [{"id": v["vehicle_id"], **{k: (v.get("position") or v["home_location"])[k] for k in ("lat", "lon")}}
                      for v in r.json() if (v.get("position") or v.get("home_location")) and not v.get("trip")
                      and v.get("status") == "AVAILABLE"]
            carriers.append((slug, api_key, tok, parked))
        if not any(p for *_, p in carriers):
            print("no parked vehicles with a GPS position to drive", file=sys.stderr)
            return 2

        stats = Stats()
        stop = time.monotonic() + a.duration
        tasks = []
        for i in range(a.users):
            slug, _, tok, _ = carriers[i % len(carriers)]
            tasks.append(reader(c, tok, stats, stop))
        pool = [(key, v) for _, key, _, parked in carriers for v in parked]
        for i in range(a.trucks):
            key, v = pool[i % len(pool)]
            tasks.append(truck(c, key, dict(v, id=v["id"]), stats, stop, a.gps_interval))
        print(f"running {a.users} dispatchers + {a.trucks} trucks (fix every {a.gps_interval}s over "
              f"{len(pool)} real vehicles) for {a.duration}s against {a.base} ...", flush=True)
        started = time.monotonic()
        await asyncio.gather(*tasks)
        elapsed = time.monotonic() - started

    report, failed = {}, []
    print(f"\n{'endpoint':22} {'reqs':>7} {'rps':>7} {'p50':>7} {'p95':>7} {'p99':>7} {'max':>7}  errors")
    for name in sorted(stats.lat):
        v = stats.lat[name]
        errs = sum(stats.err[name].values())
        row = {"requests": len(v), "rps": round(len(v) / elapsed, 1), "p50_ms": round(pct(v, 50)),
               "p95_ms": round(pct(v, 95)), "p99_ms": round(pct(v, 99)), "max_ms": round(max(v)),
               "mean_ms": round(statistics.fmean(v)), "errors": dict(stats.err[name])}
        report[name] = row
        print(f"{name:22} {row['requests']:>7} {row['rps']:>7} {row['p50_ms']:>7} {row['p95_ms']:>7} "
              f"{row['p99_ms']:>7} {row['max_ms']:>7}  {dict(stats.err[name]) or '-'}")
        if row["p95_ms"] > SLO_P95_MS.get(name, 1000):
            failed.append(f"{name} p95 {row['p95_ms']} ms > {SLO_P95_MS.get(name)} ms")
        if errs / len(v) > SLO_ERROR_RATE:
            failed.append(f"{name} error rate {errs / len(v):.1%}")
    total = sum(len(v) for v in stats.lat.values())
    print(f"\ntotal {total} requests in {elapsed:.0f}s = {total / elapsed:.0f} req/s; "
          f"GPS fixes/s = {len(stats.lat['gps.ingest']) / elapsed:.0f}")
    if a.json:
        out = {"elapsed_s": round(elapsed), "endpoints": report, "slo_failures": failed}
        if a.raw:
            out["raw_ms"] = {k: [round(x, 1) for x in v] for k, v in stats.lat.items()}
            out["errors"] = {k: dict(v) for k, v in stats.err.items()}
        Path(a.json).write_text(json.dumps(out), encoding="utf-8")
    if a.no_slo:
        return 0
    print("SLO: " + ("PASS" if not failed else "FAIL\n  - " + "\n  - ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
