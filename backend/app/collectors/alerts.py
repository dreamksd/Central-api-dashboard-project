"""Alerts collector.

Each run fetches the full set of Active alerts and upserts them; alerts that are active
in our DB but no longer reported as active are marked cleared. On the very first run
recent Cleared alerts are imported too, so the feed has history immediately.
Limitation: an alert raised and cleared within one poll interval may be missed.
"""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.central import endpoints as ep
from app.collectors import normalize as n
from app.collectors.base import CollectorContext, chunks
from app.models import Alert, Device, Site

BOOTSTRAP_CLEARED_PAGES = 5


async def collect_alerts(ctx: CollectorContext) -> int:
    now = ctx.now()
    active_items = [
        i async for i in ctx.client.paginate(ep.ALERTS, {"filter": "status eq 'Active'"})
    ]
    async with ctx.sessionmaker() as s:
        has_history = (await s.execute(select(func.count()).select_from(Alert))).scalar_one() > 0
    cleared_items = []
    if not has_history:
        cleared_items = [
            i
            async for i in ctx.client.paginate(
                ep.ALERTS, {"filter": "status eq 'Cleared'"}, max_pages=BOOTSTRAP_CLEARED_PAGES
            )
        ]

    alerts = [a for a in (n.alert(i, now) for i in active_items + cleared_items) if a]
    async with ctx.sessionmaker() as s:
        names = {
            name.upper(): (dev_id, site_id)
            for name, dev_id, site_id in (
                await s.execute(select(Device.name, Device.id, Device.site_id))
            ).all()
        }
        name_index = {k: v[0] for k, v in names.items()}
        device_site = {v[0]: v[1] for v in names.values()}
        sites = dict((await s.execute(select(Site.central_site_id, Site.id))).all())

        rows = []
        for a in alerts:
            dev_id = n.find_device_name(a.summary, name_index)
            site_id = sites.get(a.central_site_id) if a.central_site_id else None
            rows.append(
                {
                    "central_alert_id": a.central_alert_id,
                    "severity": a.severity,
                    "status": a.status,
                    "category": a.category,
                    "alert_type": a.alert_type,
                    "summary": a.summary,
                    "device_type": a.device_type,
                    "device_id": dev_id,
                    "site_id": site_id or (device_site.get(dev_id) if dev_id else None),
                    "raised_at": a.raised_at,
                    "cleared_at": a.cleared_at,
                    "raw": a.raw,
                }
            )
        for chunk in chunks(rows):
            stmt = insert(Alert).values(list(chunk))
            cols = (
                "severity",
                "status",
                "category",
                "alert_type",
                "summary",
                "device_type",
                "device_id",
                "site_id",
                "raised_at",
                "cleared_at",
                "raw",
            )
            await s.execute(
                stmt.on_conflict_do_update(
                    index_elements=[Alert.central_alert_id],
                    set_={c: stmt.excluded[c] for c in cols} | {"updated_at": func.now()},
                )
            )
        active_ids = [r["central_alert_id"] for r in rows if r["status"] == "active"]
        await s.execute(
            update(Alert)
            .where(Alert.status == "active", Alert.central_alert_id.not_in(active_ids))
            .values(status="cleared", cleared_at=now, updated_at=func.now())
        )
        await s.commit()
    return len(rows)
