"""`roados` command: api | tracking | tracking-consumer | worker | migrate | seed."""
from __future__ import annotations

import argparse
import os
import threading


def main() -> None:
    ap = argparse.ArgumentParser(prog="roados")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("api", "tracking"):
        sp = sub.add_parser(name)
        sp.add_argument("--host", default="0.0.0.0")  # noqa: S104 - containers bind all interfaces
        sp.add_argument("--port", type=int, default=8000)
        sp.add_argument("--workers", type=int, default=int(os.environ.get("WEB_CONCURRENCY", "1")))
        sp.add_argument("--with-worker", action="store_true",
                        help="also run background jobs in-process (single-process local development)")
        sp.add_argument("--reload", action="store_true")
        if name == "tracking":
            sp.add_argument("--no-consumer", action="store_true",
                            help="HTTP ingestion only; run `roados tracking-consumer` as its own deployment")
            sp.add_argument("--metrics-port", type=int, default=0,
                            help="serve the in-process GPS consumer's metrics on this port (needed with --workers > 1:"
                                 " the consumer runs in the supervisor, /metrics in the HTTP workers)")
    tc = sub.add_parser("tracking-consumer", help="GPS stream consumer only (persist + detect), scaled separately")
    tc.add_argument("--metrics-port", type=int, default=9101)
    w = sub.add_parser("worker")
    w.add_argument("--consumers", default=None, help="comma-separated consumer groups (default: all)")
    w.add_argument("--no-jobs", action="store_true")
    w.add_argument("--metrics-port", type=int, default=9100)
    sub.add_parser("migrate")
    sd = sub.add_parser("seed")
    sd.add_argument("--reset", action="store_true")
    sd.add_argument("--profile", default="demo", choices=["demo", "small"])
    args = ap.parse_args()

    if args.cmd in ("api", "tracking"):
        import uvicorn

        raw_points = args.cmd == "tracking" and not args.no_consumer
        if args.with_worker or raw_points:
            from roados.worker import start_background

            stop = threading.Event()
            # With --workers > 1 this runs in uvicorn's supervisor process, separate from the HTTP worker processes.
            start_background(stop, consumers=[] if args.cmd == "tracking" else None, jobs=args.with_worker,
                             raw_points=raw_points)
            if raw_points and getattr(args, "metrics_port", 0):
                from prometheus_client import start_http_server

                start_http_server(args.metrics_port)
        target = "roados.app:create_app" if args.cmd == "api" else "roados.app:create_tracking_app"
        # proxy_headers off: the client address is derived from X-Forwarded-For with a trusted hop count
        # (platform.observability.client_ip); trusting every proxy here would make it spoofable again.
        uvicorn.run(target, factory=True, host=args.host, port=args.port, workers=args.workers, reload=args.reload,
                    proxy_headers=False, access_log=False)
    elif args.cmd == "tracking-consumer":
        from roados.worker import run_tracking_consumer

        run_tracking_consumer(args.metrics_port)
    elif args.cmd == "worker":
        from roados.worker import run_worker

        run_worker(args.consumers.split(",") if args.consumers else None, not args.no_jobs, args.metrics_port)
    elif args.cmd == "migrate":
        from alembic import command
        from alembic.config import Config

        # alembic.ini + alembic/ live in services/core (the image's working directory), not inside the installed
        # package: look in the working directory first, then next to the source tree (editable installs).
        candidates = (os.getcwd(), os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        here = next((p for p in candidates if os.path.exists(os.path.join(p, "alembic.ini"))), None)
        if here is None:
            raise SystemExit(f"alembic.ini not found in {' or '.join(candidates)}")
        cfg = Config(os.path.join(here, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(here, "alembic"))
        command.upgrade(cfg, "head")
        from roados.db import session_scope
        from roados.platform.rbac_sync import sync_rbac

        with session_scope() as db:
            sync_rbac(db)
    elif args.cmd == "seed":
        from roados.seed import run_seed

        run_seed(reset=args.reset, profile=args.profile)


if __name__ == "__main__":
    main()
