"""Sites and devices collectors."""

from __future__ import annotations

import logging
from collections import Counter

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.central import endpoints as ep
from app.central.errors import CentralError
from app.collectors import normalize as n
from app.collectors.base import CollectorContext, PartialFailure, bucket, chunks
from app.collectors.classification import device_class
from app.models import Device, DeviceStatusEvent, DeviceStatusSample, Site

logger = logging.getLogger(__name__)

DEVICE_SOURCES = ((ep.SWITCHES, "switch"), (ep.ACCESS_POINTS, "ap"), (ep.GATEWAYS, "gateway"))


async def collect_sites(ctx: CollectorContext) -> int:
    items = [i async for i in ctx.client.paginate(ep.SITES_HEALTH)]
    rows = []
    for item in items:
        sid = n.first(item, "id", "siteId")
        if not sid:
            continue
        rows.append(
            {
                "central_site_id": str(sid),
                "name": str(n.first(item, "siteName", "name") or sid),
                "address": n.address_text(item.get("address")),
                "health": n.health_label(item.get("health")),
                "is_present": True,
                "raw": item,
            }
        )
    async with ctx.sessionmaker() as s:
        if rows:
            stmt = insert(Site).values(rows)
            await s.execute(
                stmt.on_conflict_do_update(
                    index_elements=[Site.central_site_id],
                    set_={
                        k: stmt.excluded[k]
                        for k in ("name", "address", "health", "is_present", "raw")
                    }
                    | {"updated_at": func.now()},
                )
            )
            await s.execute(
                update(Site)
                .where(Site.central_site_id.not_in([r["central_site_id"] for r in rows]))
                .values(is_present=False)
            )
        await s.commit()
    return len(rows)


async def _ensure_sites(s: AsyncSession, devices: list[n.NormDevice]) -> dict[str, int]:
    """Make sure every site referenced by a device exists (sites poll may lag)."""
    stubs = {
        d.central_site_id: d.site_name or d.central_site_id for d in devices if d.central_site_id
    }
    if stubs:
        await s.execute(
            insert(Site)
            .values([{"central_site_id": k, "name": v} for k, v in stubs.items()])
            .on_conflict_do_nothing(index_elements=[Site.central_site_id])
        )
    rows = await s.execute(select(Site.central_site_id, Site.id))
    return {cid: sid for cid, sid in rows.all()}


async def collect_devices(ctx: CollectorContext) -> int:
    now = ctx.now()
    fetched: dict[str, list[n.NormDevice]] = {}
    failures: list[str] = []
    for endpoint, dtype in DEVICE_SOURCES:
        try:
            items = [i async for i in ctx.client.paginate(endpoint)]
        except CentralError as exc:
            failures.append(f"{endpoint.name}: {exc}")
            logger.error("Device list failed", extra={"endpoint": endpoint.name, "error": str(exc)})
            continue
        fetched[dtype] = [d for d in (n.device(i, dtype) for i in items) if d is not None]

    all_devices = [d for ds in fetched.values() for d in ds]
    async with ctx.sessionmaker() as s:
        site_ids = await _ensure_sites(s, all_devices)
        existing = {
            serial: (dev_id, status)
            for serial, dev_id, status in (
                await s.execute(select(Device.serial, Device.id, Device.status))
            ).all()
        }
        rows = []
        for d in all_devices:
            c = ctx.classifier.classify(d.device_type, d.name)
            rows.append(
                {
                    "serial": d.serial,
                    "name": d.name,
                    "device_type": d.device_type,
                    "status": d.status,
                    "mac": d.mac,
                    "model": d.model,
                    "firmware": d.firmware,
                    "ip_address": d.ip_address,
                    "site_id": site_ids.get(d.central_site_id) if d.central_site_id else None,
                    "building": c.building,
                    "floor": c.floor,
                    "switch_role": c.switch_role,
                    "gateway_role": c.gateway_role,
                    "client_count": d.client_count,
                    "uptime_s": d.uptime_s,
                    "last_seen_at": d.last_seen_at,
                    "status_changed_at": now,
                    "is_present": True,
                    "raw": d.raw,
                }
            )
        t = Device.__table__.c
        for chunk in chunks(rows):
            stmt = insert(Device).values(list(chunk))
            ex = stmt.excluded
            manual = t.role_source == "manual"
            await s.execute(
                stmt.on_conflict_do_update(
                    index_elements=[Device.serial],
                    set_={
                        **{
                            k: ex[k]
                            for k in (
                                "name",
                                "device_type",
                                "status",
                                "mac",
                                "model",
                                "firmware",
                                "ip_address",
                                "site_id",
                                "building",
                                "floor",
                                "client_count",
                                "uptime_s",
                                "last_seen_at",
                                "is_present",
                                "raw",
                            )
                        },
                        "switch_role": case((manual, t.switch_role), else_=ex.switch_role),
                        "gateway_role": case((manual, t.gateway_role), else_=ex.gateway_role),
                        "status_changed_at": case(
                            (t.status.is_distinct_from(ex.status), ex.status_changed_at),
                            else_=t.status_changed_at,
                        ),
                        "updated_at": func.now(),
                    },
                )
            )
        events = [
            {
                "device_id": existing[d.serial][0],
                "old_status": existing[d.serial][1],
                "new_status": d.status,
                "occurred_at": now,
            }
            for d in all_devices
            if d.serial in existing and existing[d.serial][1] != d.status
        ]
        if events:
            await s.execute(insert(DeviceStatusEvent).values(events))
        # Devices that disappeared from a fully fetched list are no longer present.
        for dtype, devs in fetched.items():
            await s.execute(
                update(Device)
                .where(Device.device_type == dtype, Device.serial.not_in([d.serial for d in devs]))
                .values(is_present=False)
            )
        await _store_status_samples(s, ctx, now)
        await s.commit()
    if failures:
        raise PartialFailure(len(all_devices), "; ".join(failures))
    return len(all_devices)


async def _store_status_samples(s: AsyncSession, ctx: CollectorContext, now) -> None:  # type: ignore[no-untyped-def]
    rows = (
        await s.execute(
            select(
                Device.site_id,
                Device.device_type,
                Device.switch_role,
                Device.gateway_role,
                Device.status,
                func.count(),
            )
            .where(Device.is_present, Device.site_id.is_not(None))
            .group_by(
                Device.site_id,
                Device.device_type,
                Device.switch_role,
                Device.gateway_role,
                Device.status,
            )
        )
    ).all()
    counts: dict[tuple[int, str], Counter[str]] = {}
    for site_id, dtype, srole, grole, status, cnt in rows:
        counts.setdefault((site_id, device_class(dtype, srole, grole)), Counter())[status] += cnt
    if not counts:
        return
    ts = bucket(now, ctx.settings.poll_devices_interval_s)
    values = [
        {
            "site_id": site_id,
            "device_class": cls,
            "ts": ts,
            "up_count": c["up"],
            "down_count": c["down"],
            "unknown_count": c["unknown"],
        }
        for (site_id, cls), c in counts.items()
    ]
    stmt = insert(DeviceStatusSample).values(values)
    await s.execute(
        stmt.on_conflict_do_update(
            constraint="pk_device_status_samples",
            set_={k: stmt.excluded[k] for k in ("up_count", "down_count", "unknown_count")},
        )
    )
