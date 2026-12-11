"""Alert feed and poller status queries."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ApiError
from app.models import Alert, Device, PollRun
from app.schemas.dashboard import AlertOut, AlertSummary, ApiUsage, JobStatus, PollerStatus
from app.services.devices import SEVERITIES, alert_out, site_map


def encode_cursor(raised_at: datetime, alert_id: int) -> str:
    return base64.urlsafe_b64encode(f"{raised_at.isoformat()}|{alert_id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        ts, aid = base64.urlsafe_b64decode(cursor.encode()).decode().rsplit("|", 1)
        return datetime.fromisoformat(ts), int(aid)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ApiError(400, "Invalid cursor") from exc


async def list_alerts(
    session: AsyncSession,
    *,
    severity: list[str],
    status: str,
    site_id: int | None,
    device_serial: str | None,
    since: datetime | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[AlertOut], str | None, int]:
    bad = [s for s in severity if s not in SEVERITIES]
    if bad:
        raise ApiError(400, f"Unknown severity: {', '.join(bad)}")
    if status not in ("active", "cleared", "all"):
        raise ApiError(400, "status must be active, cleared or all")
    q = select(Alert)
    if severity:
        q = q.where(Alert.severity.in_(severity))
    if status != "all":
        q = q.where(Alert.status == status)
    if site_id is not None:
        q = q.where(Alert.site_id == site_id)
    if device_serial:
        q = q.join(Device, Device.id == Alert.device_id).where(Device.serial == device_serial)
    if since:
        q = q.where(Alert.raised_at > since)
    total = (await session.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    if cursor:
        c_ts, c_id = decode_cursor(cursor)
        q = q.where(tuple_(Alert.raised_at, Alert.id) < tuple_(c_ts, c_id))
    rows = (
        (
            await session.execute(
                q.order_by(Alert.raised_at.desc(), Alert.id.desc()).limit(limit + 1)
            )
        )
        .scalars()
        .all()
    )
    page, more = rows[:limit], len(rows) > limit
    dev_ids = {a.device_id for a in page if a.device_id}
    devices = (
        {
            d.id: d
            for d in (await session.execute(select(Device).where(Device.id.in_(dev_ids)))).scalars()
        }
        if dev_ids
        else {}
    )
    sites = await site_map(session)
    next_cursor = encode_cursor(page[-1].raised_at, page[-1].id) if more and page else None
    return [alert_out(a, sites, devices) for a in page], next_cursor, total


async def alert_summary(session: AsyncSession, site_id: int | None) -> AlertSummary:
    q = select(Alert.severity, func.count()).where(Alert.status == "active")
    r = (
        select(func.count())
        .select_from(Alert)
        .where(Alert.raised_at >= datetime.now(UTC) - timedelta(hours=24))
    )
    if site_id is not None:
        q = q.where(Alert.site_id == site_id)
        r = r.where(Alert.site_id == site_id)
    active = dict.fromkeys(SEVERITIES, 0) | dict(
        (await session.execute(q.group_by(Alert.severity))).all()
    )
    return AlertSummary(active=active, last_24h_raised=(await session.execute(r)).scalar_one())


async def poller_status(session: AsyncSession, settings: Settings) -> PollerStatus:
    intervals = settings.job_intervals() | {"retention": 86400}
    latest = {
        r.job_name: r
        for r in (
            await session.execute(
                select(PollRun)
                .ext(distinct_on(PollRun.job_name))
                .order_by(PollRun.job_name, PollRun.started_at.desc())
            )
        ).scalars()
    }
    last_ok = dict(
        (
            await session.execute(
                select(PollRun.job_name, func.max(PollRun.finished_at))
                .where(PollRun.status.in_(("success", "partial")))
                .group_by(PollRun.job_name)
            )
        ).all()
    )
    now = datetime.now(UTC)
    jobs = []
    for name, interval in intervals.items():
        run = latest.get(name)
        ok_at = last_ok.get(name)
        stale = name != "retention" and (
            ok_at is None or (now - ok_at).total_seconds() > 3 * interval + 60
        )
        jobs.append(
            JobStatus(
                job_name=name,
                interval_s=interval,
                last_status=run.status if run else None,
                last_started_at=run.started_at if run else None,
                last_finished_at=run.finished_at if run else None,
                last_success_at=ok_at,
                last_duration_ms=int((run.finished_at - run.started_at).total_seconds() * 1000)
                if run and run.finished_at
                else None,
                api_calls=run.api_calls if run else None,
                rate_limited_count=run.rate_limited_count if run else None,
                last_error=run.error_message if run else None,
                next_run_at=run.started_at + timedelta(seconds=interval) if run else None,
                stale=stale,
            )
        )
    hour_ago = now - timedelta(hours=1)
    calls, limited = (
        await session.execute(
            select(
                func.coalesce(func.sum(PollRun.api_calls), 0),
                func.coalesce(func.sum(PollRun.rate_limited_count), 0),
            ).where(PollRun.started_at >= hour_ago)
        )
    ).one()
    quota = (
        await session.execute(
            select(PollRun.quota_limit, PollRun.quota_remaining)
            .where(PollRun.quota_limit.is_not(None), or_(PollRun.finished_at.is_not(None)))
            .order_by(PollRun.started_at.desc())
            .limit(1)
        )
    ).first()
    return PollerStatus(
        mode="mock" if settings.use_mock_data else "live",
        jobs=jobs,
        api_usage=ApiUsage(
            calls_last_hour=int(calls),
            rate_limited_last_hour=int(limited),
            quota_limit=quota[0] if quota else None,
            quota_remaining=quota[1] if quota else None,
        ),
    )
