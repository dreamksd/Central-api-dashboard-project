"""Poller entry point: `python -m app.scheduler`.

Runs as its own container/process (never inside the API workers). A PostgreSQL advisory
lock guarantees a single active poller even if two are started by mistake.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import text

from app.central.factory import build_central_client
from app.collectors.base import CollectorContext
from app.collectors.classification import DeviceClassifier
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import dispose_engine, get_engine, get_sessionmaker
from app.scheduler.runner import JOBS, mark_interrupted_runs, run_job

logger = logging.getLogger("app.scheduler")

ADVISORY_LOCK_KEY = 0x43454E54  # "CENT"
LOCK_RETRY_S = 15


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    engine = get_engine()
    lock_conn = await engine.connect()
    while not stop.is_set():
        got = (
            await lock_conn.execute(
                text("SELECT pg_try_advisory_lock(:k)"), {"k": ADVISORY_LOCK_KEY}
            )
        ).scalar()
        if got:
            break
        logger.warning("Another poller holds the lock; waiting")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), LOCK_RETRY_S)
    if stop.is_set():
        await lock_conn.close()
        await dispose_engine()
        return

    client = build_central_client(settings)
    ctx = CollectorContext(
        settings=settings,
        client=client,
        sessionmaker=get_sessionmaker(),
        classifier=DeviceClassifier(settings),
    )
    logger.info("Poller started", extra={"mode": "mock" if settings.use_mock_data else "live"})

    await mark_interrupted_runs(ctx)
    # Inventory first so the other collectors know the sites and switches.
    await run_job(ctx, JOBS["poll_sites"])
    await run_job(ctx, JOBS["poll_devices"])

    scheduler = AsyncIOScheduler(timezone=UTC)
    now = datetime.now(UTC)
    for name, interval in settings.job_intervals().items():
        first = (
            now + timedelta(seconds=interval)
            if name in ("poll_sites", "poll_devices")
            else now + timedelta(seconds=2)
        )
        scheduler.add_job(
            run_job,
            IntervalTrigger(seconds=interval),
            args=[ctx, JOBS[name]],
            id=name,
            next_run_time=first,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
    # 03:00 KST
    scheduler.add_job(
        run_job,
        CronTrigger(hour=18, minute=0, timezone=UTC),
        args=[ctx, JOBS["retention"]],
        id="retention",
        max_instances=1,
    )
    scheduler.start()

    await stop.wait()
    logger.info("Poller stopping")
    scheduler.shutdown(wait=False)
    # Let cancelled jobs record their interruption before closing resources.
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if pending:
        await asyncio.wait(pending, timeout=10)
    await client.aclose()
    await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": ADVISORY_LOCK_KEY})
    await lock_conn.close()
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
