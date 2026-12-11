"""Device status queries: KPI summary, per-site matrix, outage list, device list/detail."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, Text, and_, case, cast, func, null, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.classification import DEVICE_CLASSES, IMPACT_RANK, device_class
from app.core.errors import ApiError
from app.models import Alert, ClientCountSample, Device, DeviceStatusEvent, Site, SwitchPort
from app.schemas.common import SiteRef, UpDown
from app.schemas.dashboard import (
    AlertOut,
    ClientTotals,
    DeviceDetail,
    DeviceDot,
    DeviceOut,
    DeviceTotals,
    DownDeviceOut,
    PortTotals,
    SiteStatus,
    StatusEventOut,
    Summary,
)

SEVERITIES = ("critical", "major", "minor", "warning", "info")

# SQL expression mirroring classification.device_class()
DEVICE_CLASS_SQL = case(
    (
        Device.device_type == "switch",
        func.concat("switch-", func.coalesce(Device.switch_role, "access")),
    ),
    (
        Device.device_type == "gateway",
        func.concat("gateway-", func.coalesce(Device.gateway_role, "unknown")),
    ),
    else_="ap",
)


def _class_filter(q: Select[Any], classes: list[str]) -> Select[Any]:
    bad = [c for c in classes if c not in DEVICE_CLASSES]
    if bad:
        raise ApiError(400, f"Unknown device_class: {', '.join(bad)}")
    return q.where(DEVICE_CLASS_SQL.in_(classes))


async def site_map(session: AsyncSession) -> dict[int, str]:
    return dict((await session.execute(select(Site.id, Site.name))).all())


def device_out(d: Device, sites: dict[int, str]) -> dict[str, Any]:
    return {
        "serial": d.serial,
        "name": d.name,
        "device_type": d.device_type,
        "device_class": device_class(d.device_type, d.switch_role, d.gateway_role),
        "model": d.model,
        "ip_address": d.ip_address,
        "firmware": d.firmware,
        "site": SiteRef(id=d.site_id, name=sites.get(d.site_id, "?")) if d.site_id else None,
        "building": d.building,
        "floor": d.floor,
        "status": d.status,
        "status_changed_at": d.status_changed_at,
        "last_seen_at": d.last_seen_at,
        "uptime_s": d.uptime_s,
        "client_count": d.client_count,
        "role_source": d.role_source,
    }


async def latest_clients(session: AsyncSession, site_id: int | None) -> list[tuple[int, str, int]]:
    """Most recent client count per (site, connection_type) within the last hour."""
    sub = (
        select(
            ClientCountSample.site_id,
            ClientCountSample.connection_type,
            ClientCountSample.client_count,
        )
        .ext(distinct_on(ClientCountSample.site_id, ClientCountSample.connection_type))
        .where(ClientCountSample.ts > func.now() - func.make_interval(0, 0, 0, 0, 1))
        .order_by(
            ClientCountSample.site_id,
            ClientCountSample.connection_type,
            ClientCountSample.ts.desc(),
        )
    )
    if site_id is not None:
        sub = sub.where(ClientCountSample.site_id == site_id)
    return [tuple(r) for r in (await session.execute(sub)).all()]  # type: ignore[misc]


async def summary(session: AsyncSession, site_id: int | None) -> Summary:
    q = (
        select(DEVICE_CLASS_SQL.label("cls"), Device.status, func.count())
        .where(Device.is_present)
        .group_by("cls", Device.status)
    )
    if site_id is not None:
        q = q.where(Device.site_id == site_id)
    by_class: dict[str, UpDown] = {}
    totals = {"up": 0, "down": 0, "unknown": 0}
    for cls, status, cnt in (await session.execute(q)).all():
        ud = by_class.setdefault(cls, UpDown())
        setattr(ud, status, getattr(ud, status) + cnt)
        totals[status] += cnt

    clients = {"wired": 0, "wireless": 0}
    for _sid, conn, cnt in await latest_clients(session, site_id):
        clients[conn] = clients.get(conn, 0) + cnt

    aq = (
        select(Alert.severity, func.count())
        .where(Alert.status == "active")
        .group_by(Alert.severity)
    )
    if site_id is not None:
        aq = aq.where(Alert.site_id == site_id)
    alerts = dict.fromkeys(SEVERITIES, 0) | dict((await session.execute(aq)).all())

    pq = (
        select(func.count(), func.count().filter(SwitchPort.oper_status == "up"))
        .select_from(SwitchPort)
        .join(Device, Device.id == SwitchPort.device_id)
        .where(Device.is_present)
    )
    if site_id is not None:
        pq = pq.where(Device.site_id == site_id)
    total_ports, active_ports = (await session.execute(pq)).one()

    return Summary(
        devices=DeviceTotals(total=sum(totals.values()), **totals, by_class=by_class),
        clients=ClientTotals(
            wired=clients["wired"],
            wireless=clients["wireless"],
            total=clients["wired"] + clients["wireless"],
        ),
        alerts_active=alerts,
        ports=PortTotals(
            total=total_ports,
            active=active_ports,
            utilization_pct=round(100 * active_ports / total_ports, 1) if total_ports else 0.0,
        ),
    )


def _health(by_class: dict[str, UpDown]) -> str:
    critical_classes = ("switch-core", "switch-aggregation", "gateway-ubt", "gateway-wireless")
    if any(by_class.get(c, UpDown()).down for c in critical_classes):
        return "critical"
    if any(ud.down for ud in by_class.values()):
        return "degraded"
    return "ok"


async def status_summary(session: AsyncSession, group_by: str) -> list[SiteStatus]:
    if group_by not in ("site", "building"):
        raise ApiError(400, "group_by must be 'site' or 'building'")
    group_col = Device.building if group_by == "building" else cast(null(), Text)
    cls_col = DEVICE_CLASS_SQL.label("cls")
    grp_col = group_col.label("grp")
    q = (
        select(Device.site_id, grp_col, cls_col, Device.status, func.count())
        .where(Device.is_present, Device.site_id.is_not(None))
        .group_by(Device.site_id, grp_col, cls_col, Device.status)
    )
    sites = await site_map(session)
    groups: dict[tuple[int, str | None], dict[str, UpDown]] = {}
    for site_id, grp, cls, status, cnt in (await session.execute(q)).all():
        ud = groups.setdefault((site_id, grp), {}).setdefault(cls, UpDown())
        setattr(ud, status, getattr(ud, status) + cnt)
    out = [
        SiteStatus(
            site=SiteRef(id=sid, name=sites.get(sid, "?")),
            group=grp,
            by_class=bc,
            down_count=sum(ud.down for ud in bc.values()),
            health=_health(bc),
        )  # type: ignore[arg-type]
        for (sid, grp), bc in groups.items()
    ]
    out.sort(key=lambda s: (s.site.name, s.group or ""))
    return out


async def list_devices(
    session: AsyncSession,
    *,
    site_id: int | None,
    device_type: list[str],
    device_class_: list[str],
    status: list[str],
    q: str | None,
    sort: str,
    page: int,
    page_size: int,
) -> tuple[list[DeviceOut], int]:
    query = select(Device).where(Device.is_present)
    if site_id is not None:
        query = query.where(Device.site_id == site_id)
    if device_type:
        query = query.where(Device.device_type.in_(device_type))
    if device_class_:
        query = _class_filter(query, device_class_)
    if status:
        query = query.where(Device.status.in_(status))
    if q:
        like = f"%{q.strip()}%"
        query = query.where(
            or_(Device.name.ilike(like), Device.serial.ilike(like), Device.ip_address.ilike(like))
        )
    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    order = {
        "name": [Device.name],
        "status": [Device.status, Device.name],
        "-status_changed_at": [Device.status_changed_at.desc().nulls_last(), Device.name],
    }.get(sort)
    if order is None:
        raise ApiError(400, "sort must be one of name, status, -status_changed_at")
    rows = (
        (
            await session.execute(
                query.order_by(*order).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    sites = await site_map(session)
    return [DeviceOut(**device_out(d, sites)) for d in rows], total


async def status_map(session: AsyncSession) -> list[DeviceDot]:
    rows = (
        await session.execute(
            select(
                Device.serial,
                Device.name,
                DEVICE_CLASS_SQL,
                Device.site_id,
                Device.building,
                Device.status,
            )
            .where(Device.is_present)
            .order_by(Device.site_id, Device.building.nulls_first(), Device.name)
        )
    ).all()
    return [
        DeviceDot(serial=a, name=b, device_class=c, site_id=d, building=e, status=f)
        for a, b, c, d, e, f in rows
    ]


async def down_devices(session: AsyncSession, site_id: int | None) -> list[DownDeviceOut]:
    query = select(Device).where(Device.is_present, Device.status != "up")
    if site_id is not None:
        query = query.where(Device.site_id == site_id)
    devices = (await session.execute(query)).scalars().all()
    alert_counts = (
        dict(
            (
                await session.execute(
                    select(Alert.device_id, func.count())
                    .where(Alert.status == "active", Alert.device_id.in_([d.id for d in devices]))
                    .group_by(Alert.device_id)
                )
            ).all()
        )
        if devices
        else {}
    )
    sites = await site_map(session)
    now = datetime.now(UTC)
    out = []
    for d in devices:
        base = device_out(d, sites)
        out.append(
            DownDeviceOut(
                **base,
                down_duration_s=int((now - d.status_changed_at).total_seconds())
                if d.status_changed_at
                else None,
                active_alerts_count=alert_counts.get(d.id, 0),
            )
        )
    out.sort(key=lambda d: (IMPACT_RANK.get(d.device_class, 9), -(d.down_duration_s or 0)))
    return out


def alert_out(a: Alert, sites: dict[int, str], devices: dict[int, Device]) -> AlertOut:
    dev = devices.get(a.device_id) if a.device_id else None
    return AlertOut(
        id=a.id,
        severity=a.severity,
        status=a.status,
        category=a.category,
        alert_type=a.alert_type,
        summary=a.summary,
        device={
            "serial": dev.serial,
            "name": dev.name,
            "device_class": device_class(dev.device_type, dev.switch_role, dev.gateway_role),
        }
        if dev
        else None,
        site=SiteRef(id=a.site_id, name=sites.get(a.site_id, "?")) if a.site_id else None,
        raised_at=a.raised_at,
        cleared_at=a.cleared_at,
    )


async def device_detail(session: AsyncSession, serial: str) -> DeviceDetail:
    d = (await session.execute(select(Device).where(Device.serial == serial))).scalar_one_or_none()
    if d is None:
        raise ApiError(404, "Device not found")
    sites = await site_map(session)
    events = (
        (
            await session.execute(
                select(DeviceStatusEvent)
                .where(DeviceStatusEvent.device_id == d.id)
                .order_by(DeviceStatusEvent.occurred_at.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    alerts = (
        (
            await session.execute(
                select(Alert)
                .where(Alert.device_id == d.id, Alert.status == "active")
                .order_by(Alert.raised_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    port_summary = None
    if d.device_type == "switch":
        total, active, uplinks = (
            await session.execute(
                select(
                    func.count(),
                    func.count().filter(SwitchPort.oper_status == "up"),
                    func.count().filter(and_(SwitchPort.is_uplink)),
                ).where(SwitchPort.device_id == d.id)
            )
        ).one()
        port_summary = {"total": total, "active": active, "uplinks": uplinks}
    return DeviceDetail(
        **device_out(d, sites),
        recent_events=[
            StatusEventOut(
                old_status=e.old_status, new_status=e.new_status, occurred_at=e.occurred_at
            )
            for e in events
        ],
        active_alerts=[alert_out(a, sites, {d.id: d}) for a in alerts],
        port_summary=port_summary,
    )


async def set_role(
    session: AsyncSession,
    serial: str,
    *,
    switch_role: str | None,
    gateway_role: str | None,
    reset_to_auto: bool,
    classifier: Any,
) -> DeviceOut:
    """Local metadata only - never touches HPE Central."""
    d = (await session.execute(select(Device).where(Device.serial == serial))).scalar_one_or_none()
    if d is None:
        raise ApiError(404, "Device not found")
    if reset_to_auto:
        c = classifier.classify(d.device_type, d.name)
        d.switch_role, d.gateway_role, d.role_source = c.switch_role, c.gateway_role, "auto"
    elif d.device_type == "switch" and switch_role:
        d.switch_role, d.role_source = switch_role, "manual"
    elif d.device_type == "gateway" and gateway_role:
        d.gateway_role, d.role_source = gateway_role, "manual"
    else:
        raise ApiError(
            400, "Provide switch_role for switches, gateway_role for gateways, or reset_to_auto"
        )
    await session.commit()
    return DeviceOut(**device_out(d, await site_map(session)))
