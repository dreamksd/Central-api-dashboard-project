"""/alerts and /system."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import __version__
from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.schemas.common import Envelope, Meta
from app.schemas.dashboard import AlertOut, AlertSummary, PollerStatus
from app.services import alerts_system as svc
from app.services.common import last_success, split_csv

router = APIRouter()


@router.get("/alerts", response_model=Envelope[list[AlertOut]], tags=["alerts"])
async def list_alerts(
    _: CurrentUser,
    session: SessionDep,
    severity: Annotated[str | None, Query(description="critical,major,minor,warning,info")] = None,
    status: Annotated[str, Query(pattern="^(active|cleared|all)$")] = "active",
    site_id: int | None = None,
    device_serial: str | None = None,
    since: datetime | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Envelope[list[AlertOut]]:
    items, next_cursor, total = await svc.list_alerts(
        session,
        severity=split_csv(severity),
        status=status,
        site_id=site_id,
        device_serial=device_serial,
        since=since,
        cursor=cursor,
        limit=limit,
    )
    return Envelope(
        data=items,
        meta=Meta(
            total=total,
            next_cursor=next_cursor,
            data_as_of=await last_success(session, "poll_alerts"),
        ),
    )


@router.get("/alerts/summary", response_model=Envelope[AlertSummary], tags=["alerts"])
async def alert_summary(
    _: CurrentUser, session: SessionDep, site_id: int | None = None
) -> Envelope[AlertSummary]:
    return Envelope(
        data=await svc.alert_summary(session, site_id),
        meta=Meta(data_as_of=await last_success(session, "poll_alerts")),
    )


@router.get("/system/health", tags=["system"])
async def health(session: SessionDep) -> JSONResponse:
    """Unauthenticated liveness/readiness probe."""
    try:
        await session.execute(text("SELECT 1"))
        db = "ok"
    except Exception:
        db = "error"
    return JSONResponse(
        {"status": "ok" if db == "ok" else "degraded", "db": db, "version": __version__},
        status_code=200 if db == "ok" else 503,
    )


@router.get("/system/poller-status", response_model=Envelope[PollerStatus], tags=["system"])
async def poller_status(
    _: CurrentUser, session: SessionDep, settings: SettingsDep
) -> Envelope[PollerStatus]:
    return Envelope(data=await svc.poller_status(session, settings))
