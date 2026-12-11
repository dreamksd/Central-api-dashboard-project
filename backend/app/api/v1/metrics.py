"""/clients, /switches, /applications - read from DB only (no Central calls)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.schemas.common import Envelope, Meta
from app.schemas.dashboard import (
    AppTop,
    AppTrend,
    ClientsCurrent,
    ClientsTrend,
    MonitoredTraffic,
    MonitoredTrend,
    PortOut,
    SwitchPortUsage,
    TrafficSeries,
)
from app.services import metrics as svc
from app.services.common import last_success, resolve_bucket, resolve_range, resolve_window

router = APIRouter(tags=["metrics"])

SiteId = Annotated[int | None, Query()]
From = Annotated[datetime | None, Query(alias="from")]
To = Annotated[datetime | None, Query(alias="to")]
Bucket = Annotated[str | None, Query(description="5m | 15m | 1h | 1d (auto if omitted)")]


# ---------------------------------------------------------------- clients
@router.get("/clients/current", response_model=Envelope[ClientsCurrent], tags=["clients"])
async def clients_current(
    _: CurrentUser, session: SessionDep, site_id: SiteId = None
) -> Envelope[ClientsCurrent]:
    return Envelope(
        data=await svc.clients_current(session, site_id),
        meta=Meta(data_as_of=await last_success(session, "poll_clients")),
    )


@router.get("/clients/trend", response_model=Envelope[ClientsTrend], tags=["clients"])
async def clients_trend(
    _: CurrentUser,
    session: SessionDep,
    site_id: SiteId = None,
    frm: From = None,
    to: To = None,
    bucket: Bucket = None,
) -> Envelope[ClientsTrend]:
    f, t = resolve_range(frm, to)
    name, seconds = resolve_bucket(bucket, f, t)
    return Envelope(data=await svc.clients_trend(session, site_id, f, t, name, seconds))


# ---------------------------------------------------------------- switches
@router.get(
    "/switches/port-usage", response_model=Envelope[list[SwitchPortUsage]], tags=["switches"]
)
async def port_usage(
    _: CurrentUser,
    session: SessionDep,
    site_id: SiteId = None,
    switch_role: Annotated[str | None, Query(pattern="^(core|aggregation|access)$")] = None,
    sort: str = "-utilization",
) -> Envelope[list[SwitchPortUsage]]:
    items, summary = await svc.port_usage(session, site_id, switch_role, sort)
    return Envelope(
        data=items,
        meta=Meta(
            total=len(items),
            summary=summary,
            data_as_of=await last_success(session, "poll_all_ports"),
        ),
    )


@router.get("/traffic/monitored", response_model=Envelope[MonitoredTraffic], tags=["traffic"])
async def monitored_traffic(
    _: CurrentUser, session: SessionDep, settings: SettingsDep
) -> Envelope[MonitoredTraffic]:
    """Latest in/out of the configured monitored ports (TRAFFIC_PORTS)."""
    data = await svc.monitored_traffic(session, settings.traffic_port_list)
    return Envelope(data=data, meta=Meta(data_as_of=await last_success(session, "poll_traffic")))


@router.get("/traffic/monitored/trend", response_model=Envelope[MonitoredTrend], tags=["traffic"])
async def monitored_trend(
    _: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    frm: From = None,
    to: To = None,
    bucket: Bucket = None,
) -> Envelope[MonitoredTrend]:
    f, t = resolve_range(frm, to)
    name, seconds = resolve_bucket(bucket, f, t)
    data = await svc.monitored_trend(session, settings.traffic_port_list, f, t, name, seconds)
    return Envelope(data=data)


@router.get("/switches/{serial}/ports", response_model=Envelope[list[PortOut]], tags=["switches"])
async def switch_ports(serial: str, _: CurrentUser, session: SessionDep) -> Envelope[list[PortOut]]:
    ports = await svc.list_ports(session, serial)
    data = [PortOut.model_validate(p, from_attributes=True) for p in ports]
    return Envelope(data=data, meta=Meta(total=len(data)))


@router.get(
    "/switches/{serial}/ports/{port_name:path}/traffic",
    response_model=Envelope[TrafficSeries],
    tags=["switches"],
)
async def port_traffic(
    serial: str,
    port_name: str,
    _: CurrentUser,
    session: SessionDep,
    frm: From = None,
    to: To = None,
    bucket: Bucket = None,
) -> Envelope[TrafficSeries]:
    f, t = resolve_range(frm, to)
    name, seconds = resolve_bucket(bucket, f, t)
    return Envelope(data=await svc.port_traffic(session, serial, port_name, f, t, name, seconds))


# ---------------------------------------------------------------- applications
@router.get("/applications/top", response_model=Envelope[AppTop], tags=["applications"])
async def apps_top(
    _: CurrentUser,
    session: SessionDep,
    site_id: SiteId = None,
    window: str = "1h",
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> Envelope[AppTop]:
    data = await svc.apps_top(session, window, resolve_window(window), limit, site_id)
    return Envelope(data=data, meta=Meta(data_as_of=await last_success(session, "poll_apps")))


@router.get("/applications/trend", response_model=Envelope[AppTrend], tags=["applications"])
async def apps_trend(
    _: CurrentUser,
    session: SessionDep,
    app_name: Annotated[str, Query(min_length=1, max_length=128)],
    frm: From = None,
    to: To = None,
    bucket: Bucket = None,
) -> Envelope[AppTrend]:
    f, t = resolve_range(frm, to)
    name, seconds = resolve_bucket(bucket, f, t)
    return Envelope(data=await svc.app_trend(session, app_name, f, t, name, seconds))
