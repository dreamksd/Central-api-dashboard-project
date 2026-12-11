"""Clients, switch port/traffic and application queries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import Float, cast, func, literal, select, text
from sqlalchemy.dialects.postgresql import aggregate_order_by, array_agg
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.models import AppUsageSample, ClientCountSample, Device, PortTrafficSample, SwitchPort
from app.schemas.dashboard import (
    AppItem,
    AppPoint,
    AppTop,
    AppTrend,
    ClientPoint,
    ClientsCurrent,
    ClientsTrend,
    SiteClients,
    SwitchPortUsage,
    TopTrafficPort,
    TrafficPoint,
    TrafficSeries,
)
from app.services.devices import latest_clients, site_map

ORIGIN = datetime(2000, 1, 1, tzinfo=UTC)


def _date_bin(seconds: int, col):  # type: ignore[no-untyped-def]
    return func.date_bin(text(f"interval '{int(seconds)} seconds'"), col, literal(ORIGIN))


# ---------------------------------------------------------------- clients
async def clients_current(session: AsyncSession, site_id: int | None) -> ClientsCurrent:
    sites = await site_map(session)
    per_site: dict[int, SiteClients] = {}
    for sid, conn, cnt in await latest_clients(session, site_id):
        sc = per_site.setdefault(
            sid, SiteClients(site_id=sid, name=sites.get(sid, "?"), wired=0, wireless=0)
        )
        setattr(sc, conn, cnt)
    wired = sum(s.wired for s in per_site.values())
    wireless = sum(s.wireless for s in per_site.values())
    return ClientsCurrent(
        wired=wired,
        wireless=wireless,
        total=wired + wireless,
        by_site=sorted(per_site.values(), key=lambda s: s.name),
    )


async def clients_trend(
    session: AsyncSession,
    site_id: int | None,
    frm: datetime,
    to: datetime,
    bucket_name: str,
    bucket_s: int,
) -> ClientsTrend:
    # Sum sites per raw timestamp first, then average those totals within each bucket.
    per_ts = (
        select(
            ClientCountSample.ts,
            ClientCountSample.connection_type,
            func.sum(ClientCountSample.client_count).label("total"),
        )
        .where(ClientCountSample.ts >= frm, ClientCountSample.ts < to)
        .group_by(ClientCountSample.ts, ClientCountSample.connection_type)
    )
    if site_id is not None:
        per_ts = per_ts.where(ClientCountSample.site_id == site_id)
    sub = per_ts.subquery()
    b = _date_bin(bucket_s, sub.c.ts).label("b")
    rows = (
        await session.execute(
            select(b, sub.c.connection_type, func.avg(sub.c.total))
            .group_by(b, sub.c.connection_type)
            .order_by(b)
        )
    ).all()
    points: dict[datetime, ClientPoint] = {}
    for ts, conn, avg in rows:
        p = points.setdefault(ts, ClientPoint(ts=ts, wired=None, wireless=None))
        setattr(p, conn, round(float(avg), 1))
    return ClientsTrend(bucket=bucket_name, series=list(points.values()))


# ---------------------------------------------------------------- switches
async def port_usage(
    session: AsyncSession, site_id: int | None, switch_role: str | None, sort: str
) -> tuple[list[SwitchPortUsage], dict[str, float]]:
    q = (
        select(
            Device.serial,
            Device.name,
            Device.switch_role,
            Device.site_id,
            Device.building,
            Device.status,
            func.count(SwitchPort.id),
            func.count(SwitchPort.id).filter(SwitchPort.oper_status == "up"),
        )
        .join(SwitchPort, SwitchPort.device_id == Device.id, isouter=True)
        .where(Device.device_type == "switch", Device.is_present)
        .group_by(Device.id)
    )
    if site_id is not None:
        q = q.where(Device.site_id == site_id)
    if switch_role:
        q = q.where(Device.switch_role == switch_role)
    items = [
        SwitchPortUsage(
            serial=serial,
            name=name,
            switch_role=role,
            site_id=sid,
            building=bldg,
            status=status,
            total_ports=total,
            active_ports=active,
            utilization_pct=round(100 * active / total, 1) if total else 0.0,
        )
        for serial, name, role, sid, bldg, status, total, active in (await session.execute(q))
    ]
    if sort == "-utilization":
        items.sort(key=lambda i: (-i.utilization_pct, i.name))
    elif sort == "name":
        items.sort(key=lambda i: i.name)
    else:
        raise ApiError(400, "sort must be '-utilization' or 'name'")
    total = sum(i.total_ports for i in items)
    active = sum(i.active_ports for i in items)
    return items, {
        "total_ports": total,
        "active_ports": active,
        "utilization_pct": round(100 * active / total, 1) if total else 0.0,
    }


async def list_ports(session: AsyncSession, serial: str) -> list[SwitchPort]:
    dev_id = (
        await session.execute(
            select(Device.id).where(Device.serial == serial, Device.device_type == "switch")
        )
    ).scalar_one_or_none()
    if dev_id is None:
        raise ApiError(404, "Switch not found")
    return list(
        (
            await session.execute(
                select(SwitchPort)
                .where(SwitchPort.device_id == dev_id)
                .order_by(SwitchPort.port_index.nulls_last(), SwitchPort.port_name)
            )
        )
        .scalars()
        .all()
    )


async def traffic_top(
    session: AsyncSession,
    metric: str,
    limit: int,
    window_s: int,
    uplink_only: bool,
    site_id: int | None,
) -> list[TopTrafficPort]:
    since = datetime.now(UTC) - timedelta(seconds=window_s)
    order = {
        "in": SwitchPort.in_bps,
        "out": SwitchPort.out_bps,
        "total": SwitchPort.in_bps + SwitchPort.out_bps,
    }.get(metric)
    if order is None:
        raise ApiError(400, "metric must be in, out or total")
    q = (
        select(Device.serial, Device.name, Device.switch_role, SwitchPort)
        .join(Device, Device.id == SwitchPort.device_id)
        .where(
            Device.is_present,
            SwitchPort.in_bps.is_not(None),
            SwitchPort.traffic_updated_at >= since,
        )
        .order_by(order.desc())
        .limit(limit)
    )
    if uplink_only:
        q = q.where(SwitchPort.is_uplink)
    if site_id is not None:
        q = q.where(Device.site_id == site_id)
    out = []
    for serial, name, role, p in (await session.execute(q)).all():
        util = (
            round(100 * max(p.in_bps or 0, p.out_bps or 0) / (p.speed_mbps * 1e6), 1)
            if p.speed_mbps
            else None
        )
        out.append(
            TopTrafficPort(
                serial=serial,
                switch_name=name,
                switch_role=role,
                port_name=p.port_name,
                description=p.description,
                in_bps=p.in_bps or 0,
                out_bps=p.out_bps or 0,
                speed_mbps=p.speed_mbps,
                utilization_pct=util,
                updated_at=p.traffic_updated_at,
            )
        )
    return out


async def port_traffic(
    session: AsyncSession,
    serial: str,
    port_name: str,
    frm: datetime,
    to: datetime,
    bucket_name: str,
    bucket_s: int,
) -> TrafficSeries:
    dev_id = (
        await session.execute(select(Device.id).where(Device.serial == serial))
    ).scalar_one_or_none()
    if dev_id is None:
        raise ApiError(404, "Switch not found")
    b = _date_bin(bucket_s, PortTrafficSample.ts).label("b")
    rows = (
        await session.execute(
            select(b, func.avg(PortTrafficSample.in_bps), func.avg(PortTrafficSample.out_bps))
            .where(
                PortTrafficSample.device_id == dev_id,
                PortTrafficSample.port_name == port_name,
                PortTrafficSample.ts >= frm,
                PortTrafficSample.ts < to,
            )
            .group_by(b)
            .order_by(b)
        )
    ).all()
    return TrafficSeries(
        bucket=bucket_name,
        series=[
            TrafficPoint(
                ts=ts,
                in_bps=float(i) if i is not None else None,
                out_bps=float(o) if o is not None else None,
            )
            for ts, i, o in rows
        ],
    )


# ---------------------------------------------------------------- applications
async def _app_source(session: AsyncSession, connection_type: str, since: datetime) -> str:
    """Use wired/wireless rows if collected, else fall back to combined ('all') rows."""
    has = (
        await session.execute(
            select(func.count())
            .select_from(AppUsageSample)
            .where(AppUsageSample.connection_type == connection_type, AppUsageSample.ts >= since)
        )
    ).scalar_one()
    return connection_type if has else "all"


async def apps_top(
    session: AsyncSession,
    connection_type: str,
    window: str,
    window_s: int,
    limit: int,
    site_id: int | None,
) -> AppTop:
    if connection_type not in ("wired", "wireless", "all"):
        raise ApiError(400, "connection_type must be wired, wireless or all")
    since = datetime.now(UTC) - timedelta(seconds=window_s)
    source = (
        connection_type
        if connection_type == "all"
        else await _app_source(session, connection_type, since)
    )
    total_expr = AppUsageSample.tx_bytes + AppUsageSample.rx_bytes
    q = (
        select(
            AppUsageSample.app_name,
            func.max(AppUsageSample.category),
            func.sum(AppUsageSample.tx_bytes),
            func.sum(AppUsageSample.rx_bytes),
            # health reported in the most recent sample
            array_agg(aggregate_order_by(AppUsageSample.health, AppUsageSample.ts.desc()))[1],
        )
        .where(AppUsageSample.connection_type == source, AppUsageSample.ts >= since)
        .group_by(AppUsageSample.app_name)
        .order_by(func.sum(total_expr).desc())
    )
    if site_id is not None:
        q = q.where(AppUsageSample.site_id == site_id)
    rows = (await session.execute(q)).all()
    grand = sum(int(tx) + int(rx) for _, _, tx, rx, _ in rows)
    items = []
    for name, cat, tx, rx, health in rows[:limit]:
        total = int(tx) + int(rx)
        items.append(
            AppItem(
                app_name=name,
                category=cat,
                health=health,
                tx_bytes=int(tx),
                rx_bytes=int(rx),
                total_bytes=total,
                share_pct=round(100 * total / grand, 1) if grand else 0.0,
            )
        )
    rest = rows[limit:]
    if rest:
        tx = sum(int(r[2]) for r in rest)
        rx = sum(int(r[3]) for r in rest)
        items.append(
            AppItem(
                app_name="Others",
                category=None,
                health=None,
                tx_bytes=tx,
                rx_bytes=rx,
                total_bytes=tx + rx,
                share_pct=round(100 * (tx + rx) / grand, 1) if grand else 0.0,
            )
        )
    return AppTop(
        connection_type=connection_type,
        source_connection_type=source,
        window=window,
        items=items,
        total_bytes=grand,
    )


async def app_trend(
    session: AsyncSession,
    app_name: str,
    connection_type: str,
    frm: datetime,
    to: datetime,
    bucket_name: str,
    bucket_s: int,
) -> AppTrend:
    source = (
        connection_type
        if connection_type == "all"
        else await _app_source(session, connection_type, frm)
    )
    b = _date_bin(bucket_s, AppUsageSample.ts).label("b")
    rows = (
        await session.execute(
            select(b, cast(func.sum(AppUsageSample.tx_bytes + AppUsageSample.rx_bytes), Float))
            .where(
                AppUsageSample.app_name == app_name,
                AppUsageSample.connection_type == source,
                AppUsageSample.ts >= frm,
                AppUsageSample.ts < to,
            )
            .group_by(b)
            .order_by(b)
        )
    ).all()
    return AppTrend(
        app_name=app_name,
        bucket=bucket_name,
        series=[AppPoint(ts=ts, total_bytes=int(v or 0)) for ts, v in rows],
    )
