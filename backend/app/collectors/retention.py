"""Daily retention cleanup (batched deletes to avoid long locks)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from app.collectors.base import CollectorContext

BATCH = 10_000

_SAMPLE_TABLES = (
    "device_status_samples",
    "client_count_samples",
    "port_traffic_samples",
    "port_usage_samples",
    "app_usage_samples",
)


async def _batched_delete(ctx: CollectorContext, table: str, where: str, cutoff) -> int:  # type: ignore[no-untyped-def]
    # Table/column names come from the constants above, never from user input.
    sql = text(
        f"DELETE FROM {table} WHERE ctid IN "  # noqa: S608
        f"(SELECT ctid FROM {table} WHERE {where} LIMIT {BATCH})"
    )
    total = 0
    while True:
        async with ctx.sessionmaker() as s:
            result = await s.execute(sql, {"cutoff": cutoff})
            await s.commit()
        deleted = result.rowcount or 0  # type: ignore[attr-defined]
        total += deleted
        if deleted < BATCH:
            return total


async def run_retention(ctx: CollectorContext) -> int:
    now = ctx.now()
    st = ctx.settings
    samples_cut = now - timedelta(days=st.retention_days)
    events_cut = now - timedelta(days=st.event_retention_days)
    runs_cut = now - timedelta(days=st.poll_run_retention_days)
    total = 0
    for table in _SAMPLE_TABLES:
        total += await _batched_delete(ctx, table, "ts < :cutoff", samples_cut)
    total += await _batched_delete(ctx, "device_status_events", "occurred_at < :cutoff", events_cut)
    total += await _batched_delete(
        ctx, "alerts", "status = 'cleared' AND raised_at < :cutoff", events_cut
    )
    total += await _batched_delete(ctx, "poll_runs", "started_at < :cutoff", runs_cut)
    return total
