"""Query helpers shared by services."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.models import PollRun

BUCKETS = {"5m": 300, "15m": 900, "1h": 3600, "1d": 86400}
WINDOWS = {"15m": 900, "1h": 3600, "24h": 86400, "7d": 7 * 86400}
MAX_RANGE = timedelta(days=90)


def resolve_range(
    frm: datetime | None, to: datetime | None, default: timedelta = timedelta(hours=24)
) -> tuple[datetime, datetime]:
    to = (to or datetime.now(UTC)).astimezone(UTC)
    frm = (frm or to - default).astimezone(UTC)
    if frm >= to:
        raise ApiError(400, "'from' must be earlier than 'to'")
    if to - frm > MAX_RANGE:
        raise ApiError(400, "Time range must not exceed 90 days")
    return frm, to


def resolve_bucket(bucket: str | None, frm: datetime, to: datetime) -> tuple[str, int]:
    if bucket:
        if bucket not in BUCKETS:
            raise ApiError(400, f"bucket must be one of {', '.join(BUCKETS)}")
        return bucket, BUCKETS[bucket]
    span = to - frm
    if span <= timedelta(hours=6):
        name = "5m"
    elif span <= timedelta(hours=48):
        name = "15m"
    elif span <= timedelta(days=14):
        name = "1h"
    else:
        name = "1d"
    return name, BUCKETS[name]


def resolve_window(window: str) -> int:
    if window not in WINDOWS:
        raise ApiError(400, f"window must be one of {', '.join(WINDOWS)}")
    return WINDOWS[window]


def split_csv(value: str | None) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()] if value else []


async def last_success(session: AsyncSession, *jobs: str) -> datetime | None:
    """`data_as_of`: newest successful/partial finish time of the given jobs."""
    return (
        await session.execute(
            select(func.max(PollRun.finished_at)).where(
                PollRun.job_name.in_(jobs), PollRun.status.in_(("success", "partial"))
            )
        )
    ).scalar_one_or_none()
