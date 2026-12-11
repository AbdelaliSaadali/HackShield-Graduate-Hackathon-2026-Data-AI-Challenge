"""Durable worker process: `python -m app.worker [--once]`. Uses DATABASE_URL from env / .env."""

from __future__ import annotations

import argparse
import logging
import signal
import time

from .orchestration.pipeline import Pipeline
from .services.jobs import Worker
from .settings import get_settings
from .storage.db import Database
from .storage.objects import ObjectStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vericlaim-worker")
    ap.add_argument("--once", action="store_true", help="process the ready jobs, then exit")
    ap.add_argument("--poll-seconds", type=float, default=1.0)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    worker = Worker(Database(settings.database_url or ""), ObjectStore(settings.object_store_root), settings,
                    Pipeline())
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        processed = worker.drain(max_jobs=10)
        for status in processed:
            logging.info("job finished status=%s worker=%s", status, worker.worker_id)
        if args.once and not processed:
            break
        if not processed:
            time.sleep(args.poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
