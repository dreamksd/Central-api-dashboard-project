"""Job runner: records every execution in poll_runs and applies quota-based skipping."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert

from app.central.client import CallStats, current_stats
from app.collectors.alerts import collect_alerts
from app.collectors.base import CollectorContext, PartialFailure
from app.collectors.inventory import collect_devices, collect_sites
from app.collectors.metrics import (
    collect_all_ports,
    collect_apps,
    collect_clients,
    collect_key_ports,
)
from app.collectors.retention import run_retention
from app.models import PollRun

logger = logging.getLogger(__name__)

CollectorFn = Callable[[CollectorContext], Awaitable[int]]


@dataclass(frozen=True)
class JobSpec:
    name: str
    fn: CollectorFn
    low_priority: bool = False  # skipped first when the hourly API quota runs low


JOBS: dict[str, JobSpec] = {
    spec.name: spec
    for spec in (
        JobSpec("poll_sites", collect_sites),
        JobSpec("poll_devices", collect_devices),
        JobSpec("poll_alerts", collect_alerts),
        JobSpec("poll_clients", collect_clients),
        JobSpec("poll_key_ports", collect_key_ports, low_priority=True),
        JobSpec("poll_all_ports", collect_all_ports, low_priority=True),
        JobSpec("poll_apps", collect_apps, low_priority=True),
        JobSpec("retention", run_retention),
    )
}


async def mark_interrupted_runs(ctx: CollectorContext) -> int:
    """Close runs left 'running' by a crashed poller. Only call while holding the lock."""
    async with ctx.sessionmaker() as s:
        result = await s.execute(
            update(PollRun)
            .where(PollRun.status == "running")
            .values(status="failed", finished_at=ctx.now(), error_message="Interrupted")
        )
        await s.commit()
    return result.rowcount or 0  # type: ignore[attr-defined]


def quota_low(ctx: CollectorContext) -> bool:
    pct = ctx.client.quota.remaining_pct()
    return pct is not None and pct < ctx.settings.central_quota_reserve_pct


async def run_job(ctx: CollectorContext, spec: JobSpec) -> str:
    """Execute one job; never raises. Returns the final status."""
    started = ctx.now()
    quota = ctx.client.quota
    if spec.low_priority and quota_low(ctx):
        async with ctx.sessionmaker() as s:
            await s.execute(
                insert(PollRun).values(
                    job_name=spec.name,
                    started_at=started,
                    finished_at=started,
                    status="skipped",
                    quota_limit=quota.limit,
                    quota_remaining=quota.remaining,
                    error_message="Skipped: hourly API quota below reserve",
                )
            )
            await s.commit()
        logger.warning(
            "Job skipped (quota low)", extra={"job": spec.name, "remaining": quota.remaining}
        )
        return "skipped"

    async with ctx.sessionmaker() as s:
        run_id = (
            await s.execute(
                insert(PollRun)
                .values(job_name=spec.name, started_at=started, status="running")
                .returning(PollRun.id)
            )
        ).scalar_one()
        await s.commit()

    stats = CallStats()
    token = current_stats.set(stats)
    status, processed, error = "success", 0, None
    cancelled = False
    try:
        processed = await spec.fn(ctx)
    except asyncio.CancelledError:
        # Poller shutting down. run_job is the scheduler's top-level task, so record the
        # interruption and end quietly instead of surfacing a scheduler error.
        status, error, cancelled = "failed", "Cancelled (poller shutdown)", True
    except PartialFailure as exc:
        status, processed, error = "partial", exc.processed, str(exc)
        logger.warning("Job partially failed", extra={"job": spec.name, "error": error})
    except Exception as exc:
        status, error = "failed", f"{type(exc).__name__}: {exc}"
        logger.exception("Job failed", extra={"job": spec.name})
    finally:
        current_stats.reset(token)

    finished = ctx.now()
    async with ctx.sessionmaker() as s:
        await s.execute(
            update(PollRun)
            .where(PollRun.id == run_id)
            .values(
                finished_at=finished,
                status=status,
                items_processed=processed,
                api_calls=stats.api_calls,
                rate_limited_count=stats.rate_limited,
                retry_count=stats.retries,
                quota_limit=quota.limit,
                quota_remaining=quota.remaining,
                error_message=(error or "")[:2000] or None,
            )
        )
        await s.commit()
    if cancelled:
        logger.info("Job cancelled by shutdown", extra={"job": spec.name})
        return status
    logger.info(
        "Job finished",
        extra={
            "job": spec.name,
            "status": status,
            "items": processed,
            "api_calls": stats.api_calls,
            "rate_limited": stats.rate_limited,
            "duration_ms": int((finished - started).total_seconds() * 1000),
        },
    )
    return status
