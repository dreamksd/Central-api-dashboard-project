"""Clients, switch ports / traffic and application usage collectors."""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.central import endpoints as ep
from app.collectors import normalize as n
from app.collectors.base import (
    CollectorContext,
    PartialFailure,
    bucket,
    chunks,
    errors_of,
    gather_limited,
    iso_z,
)
from app.core.config import TrafficPort
from app.models import (
    AppUsageSample,
    ClientCountSample,
    Device,
    PortTrafficSample,
    PortUsageSample,
    Site,
    SwitchPort,
)

logger = logging.getLogger(__name__)

APP_COLS = ("category", "health", "tx_bytes", "rx_bytes")
CONNECTION_TYPES = {"wired": "Wired", "wireless": "Wireless"}


def _conn_filter(conn: str) -> str:
    return f"clientConnectionType eq '{CONNECTION_TYPES[conn]}'"


async def _present_sites(ctx: CollectorContext) -> list[tuple[int, str]]:
    async with ctx.sessionmaker() as s:
        return [
            tuple(r)
            for r in (
                await s.execute(  # type: ignore[misc]
                    select(Site.id, Site.central_site_id).where(Site.is_present)
                )
            ).all()
        ]


# ---------------------------------------------------------------- clients
async def collect_clients(ctx: CollectorContext) -> int:
    now = ctx.now()
    sites = await _present_sites(ctx)
    jobs = [(sid, cid, conn) for sid, cid in sites for conn in CONNECTION_TYPES]

    async def count(job: tuple[int, str, str]) -> tuple[int, str, int]:
        site_id, central_id, conn = job
        params = {"site-id": central_id, "filter": _conn_filter(conn)}
        body = await ctx.client.get(ep.CLIENTS.path, {**params, "limit": 1})
        total = body.get("total")
        if not isinstance(total, int):  # `total` is optional in the clients schema
            total = 0
            async for _ in ctx.client.paginate(ep.CLIENTS, params):
                total += 1
        return site_id, conn, total

    results = await gather_limited(jobs, count, ctx.settings.poller_concurrency)
    ok = [r for r in results if not isinstance(r, BaseException)]
    if ok:
        ts = bucket(now, ctx.settings.poll_clients_interval_s)
        values = [
            {"site_id": sid, "connection_type": conn, "ts": ts, "client_count": total}
            for sid, conn, total in ok
        ]
        async with ctx.sessionmaker() as s:
            stmt = insert(ClientCountSample).values(values)
            await s.execute(
                stmt.on_conflict_do_update(
                    constraint="pk_client_count_samples",
                    set_={"client_count": stmt.excluded.client_count},
                )
            )
            await s.commit()
    errs = errors_of(results)
    if errs:
        raise PartialFailure(len(ok), f"{len(errs)} client count requests failed: {errs[0]}")
    return len(ok)


# ---------------------------------------------------------------- ports
async def _switches(ctx: CollectorContext, roles: set[str] | None = None) -> list[tuple[int, str]]:
    q = select(Device.id, Device.serial).where(
        Device.device_type == "switch", Device.is_present, Device.status == "up"
    )
    if roles:
        q = q.where(Device.switch_role.in_(roles))
    async with ctx.sessionmaker() as s:
        return [tuple(r) for r in (await s.execute(q)).all()]  # type: ignore[misc]


async def collect_all_ports(ctx: CollectorContext) -> int:
    """Port inventory/status for every reachable switch -> switch_ports + port usage."""
    now = ctx.now()
    uplink_re = re.compile(ctx.settings.uplink_port_desc_regex)
    switches = await _switches(ctx)

    async def fetch(sw: tuple[int, str]) -> tuple[int, list[n.NormPort]]:
        dev_id, serial = sw
        items = [
            i
            async for i in ctx.client.paginate(ep.SWITCH_INTERFACES, path_params={"serial": serial})
        ]
        return dev_id, [p for p in (n.port(i, uplink_re) for i in items) if p is not None]

    results = await gather_limited(switches, fetch, ctx.settings.poller_concurrency)
    ok: list[tuple[int, list[n.NormPort]]] = [
        r for r in results if not isinstance(r, BaseException)
    ]
    ts = bucket(now, ctx.settings.poll_all_ports_interval_s)
    port_rows: list[dict[str, Any]] = []
    usage_rows: list[dict[str, Any]] = []
    for dev_id, ports in ok:
        for p in ports:
            port_rows.append({"device_id": dev_id, **p.__dict__})
        usage_rows.append(
            {
                "device_id": dev_id,
                "ts": ts,
                "total_ports": len(ports),
                "active_ports": sum(1 for p in ports if p.oper_status == "up"),
            }
        )
    async with ctx.sessionmaker() as s:
        for chunk in chunks(port_rows, 1000):
            stmt = insert(SwitchPort).values(list(chunk))
            cols = (
                "central_interface_id",
                "port_index",
                "admin_status",
                "oper_status",
                "speed_mbps",
                "is_uplink",
                "description",
                "vlan_mode",
                "neighbour",
            )
            await s.execute(
                stmt.on_conflict_do_update(
                    constraint="uq_switch_ports_device_id_port_name",
                    set_={c: stmt.excluded[c] for c in cols} | {"updated_at": now},
                )
            )
        if usage_rows:
            stmt = insert(PortUsageSample).values(usage_rows)
            await s.execute(
                stmt.on_conflict_do_update(
                    constraint="pk_port_usage_samples",
                    set_={c: stmt.excluded[c] for c in ("total_ports", "active_ports")},
                )
            )
        await s.commit()
    errs = errors_of(results)
    if errs:
        raise PartialFailure(
            len(port_rows), f"{len(errs)}/{len(switches)} switches failed: {errs[0]}"
        )
    return len(port_rows)


async def collect_traffic(ctx: CollectorContext) -> int:
    """Traffic time series for the configured monitored ports (TRAFFIC_PORTS)."""
    now = ctx.now()
    targets = ctx.settings.traffic_port_list
    window_start = now - timedelta(seconds=max(900, 3 * ctx.settings.poll_traffic_interval_s))
    names = {t.device.upper() for t in targets}
    async with ctx.sessionmaker() as s:
        devices = {
            name.upper(): (dev_id, serial)
            for name, dev_id, serial in (
                await s.execute(
                    select(Device.name, Device.id, Device.serial).where(
                        Device.device_type == "switch",
                        Device.is_present,
                        func.upper(Device.name).in_(names),
                    )
                )
            ).all()
        }
        iface_ids = {
            (dev_id, port): iid
            for dev_id, port, iid in (
                await s.execute(
                    select(
                        SwitchPort.device_id, SwitchPort.port_name, SwitchPort.central_interface_id
                    )
                )
            ).all()
            if iid
        }
    missing = sorted({t.device for t in targets if t.device.upper() not in devices})

    async def fetch(target: TrafficPort) -> tuple[int, list[n.TrafficPoint]]:
        dev_id, serial = devices[target.device.upper()]
        body = await ctx.client.get(
            ep.SWITCH_INTERFACE_TRENDS.format(serial=serial),
            {
                # Central's interface id when known (from the interfaces list), else the port name
                "interface-id": iface_ids.get((dev_id, target.port), target.port),
                "filter": f"timestamp gt {iso_z(window_start)}",
            },
        )
        points = n.interface_trends(body, ctx.settings.central_trend_bytes_mode)
        mine = [p for p in points if p.port_name in (target.port, "uplinks")]
        for p in mine:
            p.port_name = target.port
        return dev_id, mine

    present = [t for t in targets if t.device.upper() in devices]
    results = await gather_limited(present, fetch, ctx.settings.poller_concurrency)
    ok: list[tuple[int, list[n.TrafficPoint]]] = [
        r for r in results if not isinstance(r, BaseException)
    ]
    rows = [
        {
            "device_id": dev_id,
            "port_name": p.port_name,
            "ts": p.ts,
            "in_bps": p.in_bps,
            "out_bps": p.out_bps,
            "in_errors": p.errors,
            "out_errors": None,
        }
        for dev_id, points in ok
        for p in points
    ]
    async with ctx.sessionmaker() as s:
        for chunk in chunks(rows, 1000):
            stmt = insert(PortTrafficSample).values(list(chunk))
            await s.execute(
                stmt.on_conflict_do_update(
                    constraint="pk_port_traffic_samples",
                    set_={c: stmt.excluded[c] for c in ("in_bps", "out_bps", "in_errors")},
                )
            )
        for dev_id, points in ok:
            if points:
                p = max(points, key=lambda x: x.ts)
                await s.execute(
                    update(SwitchPort)
                    .where(SwitchPort.device_id == dev_id, SwitchPort.port_name == p.port_name)
                    .values(in_bps=p.in_bps, out_bps=p.out_bps, traffic_updated_at=p.ts)
                )
        await s.commit()
    errs = errors_of(results)
    problems = [f"device not found: {', '.join(missing)}"] if missing else []
    if errs:
        problems.append(f"{len(errs)}/{len(present)} ports failed: {errs[0]}")
    if problems:
        raise PartialFailure(len(rows), "; ".join(problems))
    return len(rows)


# ---------------------------------------------------------------- applications
async def collect_apps(ctx: CollectorContext) -> int:
    """Per-site application usage (all clients, no wired/wireless split)."""
    now = ctx.now()
    interval = ctx.settings.poll_apps_interval_s
    start = now - timedelta(seconds=interval)
    sites = await _present_sites(ctx)

    async def fetch(site: tuple[int, str]) -> tuple[int, list[n.NormApp]]:
        site_id, central_id = site
        params = {"site-id": central_id, "start-at": iso_z(start), "end-at": iso_z(now)}
        items = [i async for i in ctx.client.paginate(ep.APPLICATIONS, params, max_pages=1)]
        apps = [a for a in (n.application(i) for i in items) if a is not None]
        apps.sort(key=lambda a: a.tx_bytes + a.rx_bytes, reverse=True)
        return site_id, apps[: ctx.settings.app_top_n_store]

    results = await gather_limited(sites, fetch, ctx.settings.poller_concurrency)
    ts = bucket(now, interval)
    rows = [
        {
            "site_id": site_id,
            "app_name": a.name,
            "ts": ts,
            "category": a.category,
            "health": a.health,
            "tx_bytes": a.tx_bytes,
            "rx_bytes": a.rx_bytes,
        }
        for r in results
        if not isinstance(r, BaseException)
        for site_id, apps in [r]
        for a in apps
    ]
    if rows:
        async with ctx.sessionmaker() as s:
            for chunk in chunks(rows, 1000):
                stmt = insert(AppUsageSample).values(list(chunk))
                await s.execute(
                    stmt.on_conflict_do_update(
                        constraint="pk_app_usage_samples",
                        set_={
                            c: stmt.excluded[c]
                            for c in ("category", "health", "tx_bytes", "rx_bytes")
                        },
                    )
                )
            await s.commit()
    errs = errors_of(results)
    if errs:
        raise PartialFailure(len(rows), f"{len(errs)} site app requests failed: {errs[0]}")
    return len(rows)
