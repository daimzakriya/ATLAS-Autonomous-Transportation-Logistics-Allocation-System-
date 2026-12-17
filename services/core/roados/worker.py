"""Background worker: outbox relay, event consumer groups, retries, notification delivery and scheduled jobs.

`roados worker` runs everything; `--consumers a,b` and `--no-jobs` allow splitting deployments (e.g. a dedicated
notifications worker). With EVENT_BUS=inline the relay/consumers are replaced by in-process dispatch.

High availability: any number of worker replicas can run. Consumer groups share partitions through Kafka. Jobs that
must run in exactly one place (the outbox relay, which preserves event order, and the periodic detectors) run only
on the replica holding a Postgres advisory lock; if that replica dies its connection drops, the lock is released and
another replica takes over within a few seconds. Jobs that are safe everywhere (retries, notification delivery,
both claim rows with SKIP LOCKED / idempotency markers) run on every replica.
"""
from __future__ import annotations

import logging
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from prometheus_client import Gauge, start_http_server
from sqlalchemy import text

from roados.config import get_settings
from roados.platform import metrics

log = logging.getLogger(__name__)

LEADER_LOCK_KEY = 7_042_026_001  # arbitrary, fixed: "roados worker leader"
IS_LEADER = Gauge("roados_worker_leader", "1 if this worker replica currently runs the singleton jobs")


@dataclass
class Job:
    name: str
    interval_s: float
    fn: Callable[[], object]
    singleton: bool = True  # run only on the elected leader
    last: float = 0.0


class Leader:
    """Leader election on a Postgres session-level advisory lock held by a dedicated autocommit connection."""

    def __init__(self) -> None:
        self._conn = None
        self.is_leader = False
        self._checked = 0.0

    def check(self) -> bool:
        now = time.monotonic()
        if now - self._checked < 5:
            return self.is_leader
        self._checked = now
        try:
            if self._conn is None:
                from roados.db import get_engine

                self._conn = get_engine().connect().execution_options(isolation_level="AUTOCOMMIT")
            if self.is_leader:
                self._conn.execute(text("SELECT 1"))  # still connected = still holding the lock
            else:
                self.is_leader = bool(self._conn.execute(text("SELECT pg_try_advisory_lock(:k)"),
                                                         {"k": LEADER_LOCK_KEY}).scalar())
                if self.is_leader:
                    log.info("worker_became_leader")
        except Exception:  # noqa: BLE001 - lost the connection: lost the lock
            if self.is_leader:
                log.warning("worker_lost_leadership")
            self.is_leader = False
            try:
                if self._conn is not None:
                    self._conn.invalidate()
            except Exception:  # noqa: BLE001
                pass
            self._conn = None
        IS_LEADER.set(1 if self.is_leader else 0)
        return self.is_leader


def default_jobs() -> list[Job]:
    from roados.modules.dispatch.service import detect_delays, recover_stuck_sagas
    from roados.modules.freight.service import expire_offers
    from roados.modules.maintenance.service import evaluate_alerts
    from roados.modules.notifications.service import deliver_pending
    from roados.modules.tracking.service import detect_signal_loss, maintain_partitions
    from roados.platform.events import dispatch_pending_inline, retry_due_failures
    from roados.platform.retention import purge_expired

    jobs = [
        Job("event_retries", 5, retry_due_failures, singleton=False),
        Job("notification_delivery", 3, deliver_pending, singleton=False),
        Job("delay_detection", 30, detect_delays),
        Job("gps_signal_loss", 60, detect_signal_loss),
        Job("offer_expiry", 60, expire_offers),
        Job("saga_recovery", 60, recover_stuck_sagas),
        Job("fleet_alerts", 900, evaluate_alerts),
        Job("partition_maintenance", 6 * 3600, maintain_partitions),
        Job("retention_purge", 3600, purge_expired),
        Job("outbox_backlog_gauge", 15, _backlog_gauge),
    ]
    if get_settings().event_bus == "inline":
        jobs.append(Job("inline_dispatch", 2, dispatch_pending_inline))
    return jobs


def relay_jobs() -> list[Job]:
    """The outbox relay runs in its own thread so a slow periodic job can never delay event publication."""
    if get_settings().event_bus != "kafka":
        return []
    from roados.platform.kafka import relay_outbox

    return [Job("outbox_relay", 0.5, relay_outbox)]


def _backlog_gauge() -> int:
    from roados.db import session_scope
    from roados.platform.events import outbox_backlog

    with session_scope() as db:
        n = outbox_backlog(db)
    metrics.OUTBOX_BACKLOG.set(n)
    return n


class Scheduler(threading.Thread):
    def __init__(self, jobs: list[Job], stop: threading.Event, leader: Leader | _SharedLeader | None,
                 name: str = "scheduler"):
        super().__init__(name=name, daemon=True)
        self.jobs, self.stop, self.leader = jobs, stop, leader

    def run(self) -> None:
        while not self.stop.is_set():
            lead = self.leader.check() if self.leader else True
            now = time.monotonic()
            for job in self.jobs:
                if job.singleton and not lead:
                    continue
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
        leader = Leader()  # one advisory lock per process; the relay thread follows the same decision
        threads.append(Scheduler(default_jobs(), stop, leader))
        relay = relay_jobs()
        if relay:
            threads.append(Scheduler(relay, stop, _SharedLeader(leader), name="outbox-relay"))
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


class _SharedLeader:
    """Lets a second thread follow the leadership decided by another thread's Leader (one lock per process)."""

    def __init__(self, leader: Leader) -> None:
        self.leader = leader

    def check(self) -> bool:
        return self.leader.is_leader


def run_tracking_consumer(metrics_port: int) -> None:
    """GPS stream consumer as its own process/deployment (`roados tracking-consumer`)."""
    import roados.models  # noqa: F401
    from roados.platform.observability import configure_logging, configure_tracing

    configure_logging("roados-tracking-consumer")
    configure_tracing(None, "roados-tracking-consumer")
    start_http_server(metrics_port)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threads = start_background(stop, consumers=[], jobs=False, raw_points=True)
    log.info("tracking_consumer_started")
    while not stop.is_set():
        stop.wait(1)
        if any(not t.is_alive() for t in threads):
            log.error("tracking_consumer_thread_died")
            raise SystemExit(1)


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
