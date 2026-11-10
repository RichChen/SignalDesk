"""Run investigations off the durable queue.

Two modes, and the difference is the whole point:

* ``--once`` — claim and execute **one** run, then exit. This is what a cron job or a
  container one-shot uses, and it is also how the Docker/Coolify deployment would run it.
* default — loop forever, sleeping when the queue is empty.

A worker that dies is handled by ``recover_stale``, not by this script: the lease expires
and any later worker (or the same one after a restart) requeues the run. That ordering
matters — a worker recovering its own crashed predecessors is what makes a single
container restart-safe.

Usage:

    python -m app.worker --once
    python -m app.worker --name worker-1 --lease 120
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import time
from typing import Any

from .config import settings
from .db import Database
from .demo import seed_demo
from .investigator import InvestigationEngine
from .model_provider import provider_from_settings
from .queue import DEFAULT_LEASE_SECONDS, DEFAULT_MAX_ATTEMPTS, Worker, recover_stale, stats

LOG = logging.getLogger("signaldsk.worker")


def build(settings_obj: Any = settings) -> tuple[Database, InvestigationEngine]:
    db = Database(settings_obj.db_path)
    seed_demo(db)
    # dispatch="queue": the engine writes the run and queue rows, and this worker executes
    # it. Leaving dispatch at "thread" here would race the very worker doing the claiming.
    engine = InvestigationEngine(
        db, provider=provider_from_settings(settings_obj), settings=settings_obj, dispatch="queue"
    )
    return db, engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SignalDesk queue worker")
    parser.add_argument("--once", action="store_true", help="claim and run a single job, then exit")
    parser.add_argument("--name", default="worker-1")
    parser.add_argument("--lease", type=int, default=DEFAULT_LEASE_SECONDS)
    parser.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS)
    parser.add_argument("--idle-sleep", type=float, default=1.0)
    parser.add_argument(
        "--recover",
        action="store_true",
        help="requeue runs whose lease expired before claiming new work",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    db, engine = build()
    if args.recover:
        requeued = recover_stale(db, max_attempts=args.max_attempts)
        LOG.info("requeued %d stale run(s): %s", len(requeued), requeued)

    worker = Worker(
        db,
        engine,
        name=args.name,
        lease_seconds=args.lease,
        max_attempts=args.max_attempts,
        idle_sleep=args.idle_sleep,
    )

    if args.once:
        job = worker.run_once()
        print(json.dumps({"worker": args.name, "job": job.run_id if job else None, "queue": stats(db)}))
        return 0

    def _stop(signum: int, frame: Any) -> None:
        LOG.info("signal %s received; finishing the current job then stopping", signum)
        worker.stop()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    LOG.info("worker %s starting (lease=%ss, max_attempts=%s)", args.name, args.lease, args.max_attempts)
    while True:
        try:
            job = worker.run_once()
        except Exception:  # pragma: no cover - defensive worker boundary
            LOG.exception("worker iteration failed")
            time.sleep(args.idle_sleep)
            continue
        if job is None:
            time.sleep(args.idle_sleep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
