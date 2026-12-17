"""Run: python -m gps_simulator run  (env ROADOS_API_URL, SIMULATOR_API_KEY)

Claims PENDING simulation runs for the API key's organisation and drives each one in its own thread. Every point is
posted to POST /api/v1/tracking/locations with source=SIMULATED. Transient API failures are retried; points are
buffered, so a restarted tracking service does not lose the vehicle's path (Scenario A)."""
from __future__ import annotations

import argparse
import logging
import os
import socket
import threading
import time
from datetime import UTC, datetime

import httpx

from gps_simulator.motion import Vehicle

log = logging.getLogger("gps_simulator")


class Client:
    def __init__(self, base: str, key: str):
        self.http = httpx.Client(base_url=base.rstrip("/"), headers={"X-API-Key": key}, timeout=15)

    def call(self, method: str, url: str, **kw):  # type: ignore[no-untyped-def]
        for attempt in range(8):
            try:
                r = self.http.request(method, url, **kw)
                if r.status_code < 500 and r.status_code != 429:
                    return r
                log.warning("api %s %s -> %s, retrying", method, url, r.status_code)
            except httpx.HTTPError as e:
                log.warning("api %s %s failed (%s), retrying", method, url, e)
            time.sleep(min(30, 2 ** attempt))
        raise RuntimeError(f"{method} {url} kept failing")


def drive(api: Client, plan: dict, tick_s: float) -> None:
    run = plan["run"]
    scale = float(run["time_scale"])
    v = Vehicle([tuple(c) for c in plan["route"]], profile=run["profile"], seed=hash(run["id"]) & 0xFFFF,
                start_fraction=float(plan.get("start_fraction") or 0))
    buffer: list[dict] = []
    sent = 0
    log.info("run %s: %s over %.0f km at x%.0f", run["id"], run["profile"], v.total / 1000, scale)
    while True:
        pt = v.step(tick_s * scale)
        buffer.append({"vehicle_id": plan["vehicle_id"], "recorded_at": datetime.now(UTC).isoformat(),
                       "source": "SIMULATED", **pt, "telemetry": {**pt["telemetry"], "sim_time_scale": scale}})
        try:
            r = api.http.post("/api/v1/tracking/locations", json={"points": buffer[-500:]})
            if r.status_code < 500:
                sent += len(buffer)
                buffer.clear()
        except httpx.HTTPError:
            log.warning("ingestion unavailable; buffering %d point(s)", len(buffer))
        if sent and sent % 10 == 0 or v.done:
            st = api.call("PATCH", f"/api/v1/tracking/simulation/runs/{run['id']}",
                          json={"progress_pct": round(v.progress * 100, 2), "points_sent": sent}).json()
            if st.get("status") == "STOPPED":
                log.info("run %s stopped by operator", run["id"])
                return
        if v.done and not buffer:
            api.call("PATCH", f"/api/v1/tracking/simulation/runs/{run['id']}",
                     json={"status": "COMPLETED", "progress_pct": round(v.progress * 100, 2), "points_sent": sent})
            log.info("run %s finished (%s)", run["id"], "breakdown" if v.broken else "arrived")
            return
        time.sleep(tick_s)


def main() -> None:
    ap = argparse.ArgumentParser(prog="gps_simulator")
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--api", default=os.environ.get("ROADOS_API_URL", "http://localhost:8000"))
    ap.add_argument("--key", default=os.environ.get("SIMULATOR_API_KEY", ""),
                    help="one key or a comma-separated list (one per carrier organisation)")
    ap.add_argument("--keys-file", default=os.environ.get("SIMULATOR_KEYS_FILE", ""),
                    help="JSON written by `roados seed` (.demo-keys.json)")
    ap.add_argument("--tick", type=float, default=float(os.environ.get("SIM_TICK_SECONDS", "2")))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    keys = [k.strip() for k in args.key.split(",") if k.strip()]
    if args.keys_file and os.path.exists(args.keys_file):
        import json

        with open(args.keys_file, encoding="utf-8") as f:
            keys += list(json.load(f).get("simulator_api_keys", {}).values())
    if not keys:
        raise SystemExit("SIMULATOR_API_KEY or SIMULATOR_KEYS_FILE is required (integration key with scopes "
                         "tracking:ingest + simulation:read)")
    clients = [Client(args.api, k) for k in keys]
    worker = f"{socket.gethostname()}-{os.getpid()}"
    log.info("GPS simulator %s polling %s for %d organisation(s); all points are labelled SIMULATED",
             worker, args.api, len(clients))
    while True:
        claimed = False
        for api in clients:
            try:
                r = api.call("POST", "/api/v1/tracking/simulation/claim", params={"worker": worker})
                plan = r.json() if r.status_code == 200 else None
            except RuntimeError:
                plan = None
            if plan:
                claimed = True
                threading.Thread(target=drive, args=(api, plan, args.tick), daemon=True).start()
        if not claimed:
            time.sleep(3)


if __name__ == "__main__":
    main()
