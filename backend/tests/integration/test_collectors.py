"""Collectors end-to-end: mock Central -> real client stack -> PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import (
    Alert,
    AppUsageSample,
    ClientCountSample,
    Device,
    DeviceStatusEvent,
    PollRun,
    PortTrafficSample,
    Site,
    SwitchPort,
)
from app.scheduler.runner import JOBS, run_job

pytestmark = pytest.mark.integration


async def scalar(ctx, q):  # type: ignore[no-untyped-def]
    async with ctx.sessionmaker() as s:
        return (await s.execute(q)).scalar_one()


async def test_inventory_counts_and_classification(seeded) -> None:  # type: ignore[no-untyped-def]
    assert await scalar(seeded, select(func.count()).select_from(Site)) == 4
    async with seeded.sessionmaker() as s:
        rows = dict(
            (
                await s.execute(
                    select(Device.device_type, func.count()).group_by(Device.device_type)
                )
            ).all()
        )
        roles = dict(
            (
                await s.execute(
                    select(Device.switch_role, func.count())
                    .where(Device.device_type == "switch")
                    .group_by(Device.switch_role)
                )
            ).all()
        )
        gws = dict(
            (
                await s.execute(
                    select(Device.gateway_role, func.count())
                    .where(Device.device_type == "gateway")
                    .group_by(Device.gateway_role)
                )
            ).all()
        )
        ap_bldg = (
            await s.execute(
                select(func.count()).where(
                    Device.device_type == "ap",
                    Device.building.is_not(None),
                    Device.floor.is_not(None),
                )
            )
        ).scalar_one()
    assert rows == {"switch": 180, "ap": 650, "gateway": 4}
    assert roles["core"] == 2 and roles["aggregation"] == 22 and roles["access"] == 156
    assert gws == {"ubt": 2, "wireless": 2}
    assert ap_bldg == 650


async def test_metrics_were_collected(seeded) -> None:  # type: ignore[no-untyped-def]
    assert await scalar(seeded, select(func.count()).select_from(ClientCountSample)) == 8
    assert await scalar(seeded, select(func.count()).select_from(SwitchPort)) > 8000
    assert await scalar(seeded, select(func.count()).select_from(PortTrafficSample)) > 0
    assert await scalar(seeded, select(func.count()).select_from(AppUsageSample)) > 0
    # Only the 4 configured monitored ports get traffic samples.
    async with seeded.sessionmaker() as s:
        ports = set(
            (
                await s.execute(
                    select(Device.name, PortTrafficSample.port_name)
                    .join(Device, Device.id == PortTrafficSample.device_id)
                    .distinct()
                )
            ).all()
        )
    assert ports == {
        ("DC1-CORE", "1/3/11"),
        ("DC1-CORE", "1/4/11"),
        ("DC2-CORE", "1/3/11"),
        ("DC2-CORE", "1/4/11"),
    }
    assert await scalar(seeded, select(func.count()).select_from(Alert)) > 0
    # Alerts are linked to devices via names found in the summary text.
    assert (
        await scalar(
            seeded, select(func.count()).select_from(Alert).where(Alert.device_id.is_not(None))
        )
        > 0
    )


async def test_every_job_logged_api_usage(seeded) -> None:  # type: ignore[no-untyped-def]
    async with seeded.sessionmaker() as s:
        runs = (await s.execute(select(PollRun))).scalars().all()
    assert {r.status for r in runs} == {"success"}
    devices_run = next(r for r in runs if r.job_name == "poll_devices")
    assert devices_run.api_calls == 3  # switches + aps + gateways, 1000 per page
    assert all(r.quota_remaining is not None for r in runs if r.api_calls)


async def test_manual_role_survives_repoll_and_status_change_logs_event(
    seeded,
    clock,  # type: ignore[no-untyped-def]
) -> None:
    async with seeded.sessionmaker() as s:
        dev = (
            await s.execute(select(Device).where(Device.name.like("%-ACC-01")).limit(1))
        ).scalar_one()
        dev.switch_role, dev.role_source = "aggregation", "manual"
        await s.commit()
        target = dev.id

    # Re-poll at several future windows; the mock changes device states every 20 min.
    events_before = await scalar(seeded, select(func.count()).select_from(DeviceStatusEvent))
    base = datetime.now(UTC)
    try:
        for hours in (1, 2, 3):
            clock.value = base + timedelta(hours=hours)
            assert await run_job(seeded, JOBS["poll_devices"]) == "success"
            assert await run_job(seeded, JOBS["poll_alerts"]) == "success"
    finally:
        clock.value = None
        assert await run_job(seeded, JOBS["poll_devices"]) == "success"
        assert await run_job(seeded, JOBS["poll_alerts"]) == "success"

    async with seeded.sessionmaker() as s:
        d = await s.get(Device, target)
        assert d is not None
        await s.refresh(d)
        assert (d.switch_role, d.role_source) == ("aggregation", "manual")
        d.role_source = "auto"
        d.switch_role = "access"
        await s.commit()
    assert await scalar(seeded, select(func.count()).select_from(DeviceStatusEvent)) > events_before
    assert (
        await scalar(
            seeded, select(func.count()).select_from(Alert).where(Alert.status == "cleared")
        )
        > 0
    )


async def test_quota_low_skips_low_priority_jobs(seeded) -> None:  # type: ignore[no-untyped-def]
    quota = seeded.client.quota
    saved = (quota.limit, quota.remaining)
    quota.limit, quota.remaining = 1000, 10
    try:
        assert await run_job(seeded, JOBS["poll_apps"]) == "skipped"
        assert await run_job(seeded, JOBS["poll_alerts"]) == "success"  # high priority runs
    finally:
        quota.limit, quota.remaining = saved
