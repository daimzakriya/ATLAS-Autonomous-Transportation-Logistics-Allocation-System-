"""Background worker: outbox relay, event consumer groups, retries, notification delivery and scheduled jobs.

`roados worker` runs everything; `--consumers a,b` and `--no-jobs` allow splitting deployments (e.g. a dedicated
notifications worker). With EVENT_BUS=inline the relay/consumers are replaced by in-process dispatch.
"""
from __future__ import annotations

import logging
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from prometheus_client import start_http_server

from roados.config import get_settings
from roados.platform import metrics

log = logging.getLogger(__name__)


@dataclass
class Job:
    name: str
    interval_s: float
    fn: Callable[[], object]
    last: float = 0.0


def default_jobs() -> list[Job]:
    from roados.modules.dispatch.service import detect_delays, recover_stuck_sagas
    from roados.modules.freight.service import expire_offers
    from roados.modules.maintenance.service import evaluate_alerts
    from roados.modules.notifications.service import deliver_pending
    from roados.modules.tracking.service import detect_signal_loss, maintain_partitions
    from roados.platform.events import dispatch_pending_inline, retry_due_failures

    jobs = [
        Job("event_retries", 5, retry_due_failures),
        Job("notification_delivery", 3, deliver_pending),
        Job("delay_detection", 30, detect_delays),
        Job("gps_signal_loss", 60, detect_signal_loss),
        Job("offer_expiry", 60, expire_offers),
        Job("saga_recovery", 60, recover_stuck_sagas),
        Job("fleet_alerts", 900, evaluate_alerts),
        Job("partition_maintenance", 6 * 3600, maintain_partitions),
        Job("outbox_backlog_gauge", 15, _backlog_gauge),
    ]
    if get_settings().event_bus == "inline":
        jobs.append(Job("inline_dispatch", 2, dispatch_pending_inline))
    else:
        from roados.platform.kafka import relay_outbox

        jobs.append(Job("outbox_relay", 0.5, relay_outbox))
    return jobs


def _backlog_gauge() -> int:
    from roados.db import session_scope
    from roados.platform.events import outbox_backlog

    with session_scope() as db:
        n = outbox_backlog(db)
    metrics.OUTBOX_BACKLOG.set(n)
    return n


class Scheduler(threading.Thread):
    def __init__(self, jobs: list[Job], stop: threading.Event):
        super().__init__(name="scheduler", daemon=True)
        self.jobs, self.stop = jobs, stop

    def run(self) -> None:
        while not self.stop.is_set():
            now = time.monotonic()
            for job in self.jobs:
                if now - job.last >= job.interval_s:
                    job.last = now
                    try:
                        job.fn()
                        metrics.JOB_RUNS.labels(job.name, "ok").inc()
                    except Exception:  # noqa: BLE001 - one failing job must not stop the others
                        metrics.JOB_RUNS.labels(job.name, "error").inc()
                        log.exception("job_failed", extra={"job": job.name})
            self.stop.wait(0.25)


def start_background(stop: threading.Event, *, consumers: list[str] | None, jobs: bool, raw_points: bool) -> list[threading.Thread]:
    from roados.platform.events import consumers as all_consumers

    threads: list[threading.Thread] = []
    if jobs:
        threads.append(Scheduler(default_jobs(), stop))
    if get_settings().event_bus == "kafka":
        from roados.platform.kafka import (
            ConsumerGroup,
            RawPointsConsumer,
            ensure_topics,
            install_dead_letter_publisher,
        )

        ensure_topics()
        install_dead_letter_publisher()
        for name in consumers if consumers is not None else all_consumers():
            threads.append(ConsumerGroup(name, stop))
        if raw_points:
            threads.append(RawPointsConsumer(stop))
    for t in threads:
        t.start()
    return threads


def run_worker(consumers: list[str] | None, jobs: bool, metrics_port: int) -> None:
    import roados.models  # noqa: F401
    from roados.platform.observability import configure_logging, configure_tracing

    configure_logging("roados-worker")
    configure_tracing(None, "roados-worker")
    start_http_server(metrics_port)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threads = start_background(stop, consumers=consumers, jobs=jobs, raw_points=False)
    log.info("worker_started", extra={"threads": [t.name for t in threads]})
    while not stop.is_set():
        stop.wait(1)
        dead = [t.name for t in threads if not t.is_alive()]
        if dead:
            log.error("worker_thread_died", extra={"threads": dead})
            raise SystemExit(1)  # let the orchestrator restart the pod
    log.info("worker_stopping")
