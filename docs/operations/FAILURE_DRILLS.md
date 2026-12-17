# Failure & recovery drills

| # | Scenario | How to run | Expected (verified?) |
|---|---|---|---|
| A | Tracking service crashes | `docker exec roados-tracking-1 sh -c 'kill 1'` (compose) or `kubectl delete pod` (k8s) | Restart policy / ReplicaSet restarts it; simulator retries with backoff and buffers points; raw-stream consumer resumes from committed offsets. **Verified (compose):** container back to healthy in ~12 s, ingestion continued the same minute, consumer lag 0. |
| B | Notification service (SMTP) unavailable | `pytest tests/test_events.py -k smtp` | Business operation committed; deliveries FAILED with exponential backoff, DEAD after 5 attempts; retry from System health once SMTP is back; secret links redacted after delivery. **Verified (automated test).** |
| C | Duplicate booking request | `pytest tests/test_freight_marketplace.py` | Same Idempotency-Key → the same booking is replayed (`Idempotency-Replayed: true`); concurrent accepts → exactly one 200, one 409. **Verified (automated test).** |
| D | Kafka consumer failure | `docker compose stop worker`, create bookings, `docker compose start worker` | Outbox rows accumulate (backlog metric), events are relayed on restart and consumers process them from their committed offsets; lag visible via `rpk group describe`. Handler failures retry then dead-letter (`tests/test_events.py`). **Retry/DLQ verified by test; stop/start drill documented, not automated.** |
| E | GPS update arrives late | `pytest tests/test_tracking.py` | Older point stored with `is_late=true`; latest position unchanged. **Verified (automated test, and observed live in the scenario runner).** |
| F | Breakdown during an active shipment | `python -m scenario_runner breakdown` | Incident, dispatcher alert, provider matching/assignment, shipment INCIDENT_REPORTED → resumes; replacement vehicle path in `tests/test_roadside.py`. **Verified.** |
| 6 | Infrastructure failure on Kubernetes | `make drills` | Pod replaced, rollout without downtime, HPA status. **Scripted; not executed in this environment (no cluster created).** |
