"""Clients, switch port/traffic and application queries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import Float, cast, func, literal, select, text
from sqlalchemy.dialects.postgresql import aggregate_order_by, array_agg
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import TrafficPort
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
    GroupTotal,
    MonitoredPort,
    MonitoredTraffic,
    MonitoredTrend,
    PortSeries,
    SiteClients,
    SwitchPortUsage,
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


async def _monitored_ports(
    session: AsyncSession, targets: list[TrafficPort]
) -> list[tuple[TrafficPort, Device | None, SwitchPort | None]]:
    names = {t.device.upper() for t in targets}
    devices = {
        d.name.upper(): d
        for d in (
            await session.execute(select(Device).where(func.upper(Device.name).in_(names)))
        ).scalars()
    }
    ports = {
        (p.device_id, p.port_name): p
        for p in (
            await session.execute(
                select(SwitchPort).where(SwitchPort.device_id.in_([d.id for d in devices.values()]))
            )
        ).scalars()
    }
    out = []
    for t in targets:
        d = devices.get(t.device.upper())
        out.append((t, d, ports.get((d.id, t.port)) if d else None))
    return out


async def monitored_traffic(session: AsyncSession, targets: list[TrafficPort]) -> MonitoredTraffic:
    items: list[MonitoredPort] = []
    totals = {"wired": GroupTotal(in_bps=0, out_bps=0), "wireless": GroupTotal(in_bps=0, out_bps=0)}
    for t, d, p in await _monitored_ports(session, targets):
        in_bps = p.in_bps if p else None
        out_bps = p.out_bps if p else None
        speed = p.speed_mbps if p else None
        util = (
            round(100 * max(in_bps or 0, out_bps or 0) / (speed * 1e6), 1)
            if speed and in_bps is not None
            else None
        )
        items.append(
            MonitoredPort(
                label=t.label,
                group=t.group,  # type: ignore[arg-type]
                device_name=d.name if d else t.device,
                serial=d.serial if d else None,
                port_name=t.port,
                status=p.oper_status if p else None,
                speed_mbps=speed,
                in_bps=in_bps,
                out_bps=out_bps,
                utilization_pct=util,
                updated_at=p.traffic_updated_at if p else None,
            )
        )
        g = totals[t.group]
        g.in_bps += in_bps or 0
        g.out_bps += out_bps or 0
    return MonitoredTraffic(ports=items, totals=totals)


async def monitored_trend(
    session: AsyncSession,
    targets: list[TrafficPort],
    frm: datetime,
    to: datetime,
    bucket_name: str,
    bucket_s: int,
) -> MonitoredTrend:
    series = []
    for t, d, _p in await _monitored_ports(session, targets):
        points: list[TrafficPoint] = []
        if d is not None:
            points = (
                await port_traffic(session, d.serial, t.port, frm, to, bucket_name, bucket_s)
            ).series
        series.append(PortSeries(label=t.label, group=t.group, points=points))  # type: ignore[arg-type]
    return MonitoredTrend(bucket=bucket_name, series=series)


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
async def apps_top(
    session: AsyncSession, window: str, window_s: int, limit: int, site_id: int | None
) -> AppTop:
    since = datetime.now(UTC) - timedelta(seconds=window_s)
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
        .where(AppUsageSample.ts >= since)
        .group_by(AppUsageSample.app_name)
        .order_by(func.sum(total_expr).desc())
    )
    if site_id is not None:
        q = q.where(AppUsageSample.site_id == site_id)
    rows = (await session.execute(q)).all()
    grand = sum(int(tx) + int(rx) for _, _, tx, rx, _ in rows)

    def share(total: int) -> float:
        return round(100 * total / grand, 1) if grand else 0.0

    items = [
        AppItem(
            app_name=name,
            category=cat,
            health=health,
            tx_bytes=int(tx),
            rx_bytes=int(rx),
            total_bytes=int(tx) + int(rx),
            share_pct=share(int(tx) + int(rx)),
        )
        for name, cat, tx, rx, health in rows[:limit]
    ]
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
                share_pct=share(tx + rx),
            )
        )
    return AppTop(window=window, items=items, total_bytes=grand)


async def app_trend(
    session: AsyncSession,
    app_name: str,
    frm: datetime,
    to: datetime,
    bucket_name: str,
    bucket_s: int,
) -> AppTrend:
    b = _date_bin(bucket_s, AppUsageSample.ts).label("b")
    rows = (
        await session.execute(
            select(b, cast(func.sum(AppUsageSample.tx_bytes + AppUsageSample.rx_bytes), Float))
            .where(
                AppUsageSample.app_name == app_name,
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
