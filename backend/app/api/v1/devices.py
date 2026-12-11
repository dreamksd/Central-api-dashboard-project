"""/sites, /dashboard, /devices - read from DB only (no Central calls)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import AdminUser, CurrentUser, SessionDep, SettingsDep
from app.collectors.classification import DeviceClassifier
from app.models import Device, Site
from app.schemas.common import Envelope, Meta
from app.schemas.dashboard import (
    DeviceDetail,
    DeviceDot,
    DeviceOut,
    DownDeviceOut,
    RoleUpdate,
    SiteStatus,
    Summary,
)
from app.services import devices as svc
from app.services.common import last_success, split_csv

router = APIRouter(tags=["devices"])

SiteId = Annotated[int | None, Query(description="Internal site id; omit for all sites")]


@router.get("/sites", response_model=Envelope[list[dict]])
async def list_sites(_: CurrentUser, session: SessionDep) -> Envelope[list[dict]]:
    sites = (
        (await session.execute(select(Site).where(Site.is_present).order_by(Site.name)))
        .scalars()
        .all()
    )
    counts: dict[int, dict[str, int]] = {}
    for sid, dtype, cnt in (
        await session.execute(
            select(Device.site_id, Device.device_type, func.count())
            .where(Device.is_present)
            .group_by(Device.site_id, Device.device_type)
        )
    ).all():
        counts.setdefault(sid, {})[dtype] = cnt
    data = [
        {
            "id": s.id,
            "name": s.name,
            "address": s.address,
            "health": s.health,
            "device_counts": {"switch": 0, "ap": 0, "gateway": 0} | counts.get(s.id, {}),
        }
        for s in sites
    ]
    return Envelope(data=data, meta=Meta(total=len(data)))


@router.get("/dashboard/summary", response_model=Envelope[Summary])
async def dashboard_summary(
    _: CurrentUser, session: SessionDep, site_id: SiteId = None
) -> Envelope[Summary]:
    data = await svc.summary(session, site_id)
    return Envelope(
        data=data,
        meta=Meta(
            generated_at=datetime.now(UTC),
            data_as_of=await last_success(session, "poll_devices", "poll_clients", "poll_alerts"),
        ),
    )


@router.get("/devices/status-summary", response_model=Envelope[list[SiteStatus]])
async def status_summary(
    _: CurrentUser,
    session: SessionDep,
    group_by: Annotated[str, Query(pattern="^(site|building)$")] = "site",
) -> Envelope[list[SiteStatus]]:
    return Envelope(
        data=await svc.status_summary(session, group_by),
        meta=Meta(data_as_of=await last_success(session, "poll_devices")),
    )


@router.get("/devices/status-map", response_model=Envelope[list[DeviceDot]])
async def status_map(_: CurrentUser, session: SessionDep) -> Envelope[list[DeviceDot]]:
    """Every present device with its status - feeds the dashboard LED matrix."""
    data = await svc.status_map(session)
    return Envelope(
        data=data,
        meta=Meta(total=len(data), data_as_of=await last_success(session, "poll_devices")),
    )


@router.get("/devices/down", response_model=Envelope[list[DownDeviceOut]])
async def down_devices(
    _: CurrentUser, session: SessionDep, site_id: SiteId = None
) -> Envelope[list[DownDeviceOut]]:
    data = await svc.down_devices(session, site_id)
    return Envelope(
        data=data,
        meta=Meta(total=len(data), data_as_of=await last_success(session, "poll_devices")),
    )


@router.get("/devices", response_model=Envelope[list[DeviceOut]])
async def list_devices(
    _: CurrentUser,
    session: SessionDep,
    site_id: SiteId = None,
    device_type: Annotated[str | None, Query(description="switch,ap,gateway")] = None,
    device_class: Annotated[str | None, Query(description="e.g. switch-core,ap")] = None,
    status: Annotated[str | None, Query(description="up,down,unknown")] = None,
    q: Annotated[str | None, Query(max_length=64)] = None,
    sort: str = "name",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 50,
) -> Envelope[list[DeviceOut]]:
    items, total = await svc.list_devices(
        session,
        site_id=site_id,
        device_type=split_csv(device_type),
        device_class_=split_csv(device_class),
        status=split_csv(status),
        q=q,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return Envelope(
        data=items,
        meta=Meta(
            total=total,
            page=page,
            page_size=page_size,
            data_as_of=await last_success(session, "poll_devices"),
        ),
    )


@router.get("/devices/{serial}", response_model=Envelope[DeviceDetail])
async def device_detail(serial: str, _: CurrentUser, session: SessionDep) -> Envelope[DeviceDetail]:
    return Envelope(data=await svc.device_detail(session, serial))


@router.put("/devices/{serial}/role", response_model=Envelope[DeviceOut])
async def set_device_role(
    serial: str, body: RoleUpdate, _: AdminUser, session: SessionDep, settings: SettingsDep
) -> Envelope[DeviceOut]:
    """Manual role override stored in the local DB only. Does NOT call HPE Central."""
    data = await svc.set_role(
        session,
        serial,
        switch_role=body.switch_role,
        gateway_role=body.gateway_role,
        reset_to_auto=body.reset_to_auto,
        classifier=DeviceClassifier(settings),
    )
    return Envelope(data=data)
