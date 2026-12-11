"""Response schemas for dashboard / device / metric endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import SiteRef, UpDown


# ---- devices ------------------------------------------------------------------
class DeviceTotals(BaseModel):
    total: int
    up: int
    down: int
    unknown: int
    by_class: dict[str, UpDown]


class ClientTotals(BaseModel):
    wired: int
    wireless: int
    total: int


class PortTotals(BaseModel):
    total: int
    active: int
    utilization_pct: float


class Summary(BaseModel):
    devices: DeviceTotals
    clients: ClientTotals
    alerts_active: dict[str, int]
    ports: PortTotals


class SiteStatus(BaseModel):
    site: SiteRef
    group: str | None = None  # building code when group_by=building
    by_class: dict[str, UpDown]
    down_count: int
    health: Literal["ok", "degraded", "critical"]


class DeviceOut(BaseModel):
    serial: str
    name: str
    device_type: str
    device_class: str
    model: str | None
    ip_address: str | None
    firmware: str | None
    site: SiteRef | None
    building: str | None
    floor: str | None
    status: str
    status_changed_at: datetime | None
    last_seen_at: datetime | None
    uptime_s: int | None
    client_count: int | None
    role_source: str


class DownDeviceOut(DeviceOut):
    down_duration_s: int | None
    active_alerts_count: int


class StatusEventOut(BaseModel):
    old_status: str | None
    new_status: str
    occurred_at: datetime


class PortOut(BaseModel):
    port_name: str
    port_index: int | None
    admin_status: str | None
    oper_status: str | None
    speed_mbps: int | None
    is_uplink: bool
    description: str | None
    vlan_mode: str | None
    neighbour: str | None
    in_bps: int | None
    out_bps: int | None
    traffic_updated_at: datetime | None


class AlertOut(BaseModel):
    id: int
    severity: str
    status: str
    category: str | None
    alert_type: str | None
    summary: str | None
    device: dict[str, str] | None
    site: SiteRef | None
    raised_at: datetime
    cleared_at: datetime | None


class DeviceDetail(DeviceOut):
    recent_events: list[StatusEventOut]
    active_alerts: list[AlertOut]
    port_summary: dict[str, int] | None


class RoleUpdate(BaseModel):
    switch_role: Literal["core", "aggregation", "access"] | None = None
    gateway_role: Literal["ubt", "wireless", "unknown"] | None = None
    reset_to_auto: bool = False


# ---- clients ------------------------------------------------------------------
class SiteClients(BaseModel):
    site_id: int
    name: str
    wired: int
    wireless: int


class ClientsCurrent(ClientTotals):
    by_site: list[SiteClients]


class ClientPoint(BaseModel):
    ts: datetime
    wired: float | None
    wireless: float | None


class ClientsTrend(BaseModel):
    bucket: str
    series: list[ClientPoint]


# ---- switches -----------------------------------------------------------------
class SwitchPortUsage(BaseModel):
    serial: str
    name: str
    switch_role: str | None
    site_id: int | None
    building: str | None
    status: str
    total_ports: int
    active_ports: int
    utilization_pct: float


class MonitoredPort(BaseModel):
    label: str
    group: Literal["wired", "wireless"]
    device_name: str
    serial: str | None
    port_name: str
    status: str | None  # port oper status
    speed_mbps: int | None
    in_bps: int | None
    out_bps: int | None
    utilization_pct: float | None
    updated_at: datetime | None


class GroupTotal(BaseModel):
    in_bps: int
    out_bps: int


class MonitoredTraffic(BaseModel):
    ports: list[MonitoredPort]
    totals: dict[str, GroupTotal]  # wired | wireless


class TrafficPoint(BaseModel):
    ts: datetime
    in_bps: float | None
    out_bps: float | None


class TrafficSeries(BaseModel):
    bucket: str
    series: list[TrafficPoint]


# ---- applications -------------------------------------------------------------
class AppItem(BaseModel):
    app_name: str
    category: str | None
    health: str | None
    tx_bytes: int
    rx_bytes: int
    total_bytes: int
    share_pct: float


class AppTop(BaseModel):
    window: str
    items: list[AppItem]
    total_bytes: int


class AppPoint(BaseModel):
    ts: datetime
    total_bytes: int


class AppTrend(BaseModel):
    app_name: str
    bucket: str
    series: list[AppPoint]


class PortSeries(BaseModel):
    label: str
    group: Literal["wired", "wireless"]
    points: list[TrafficPoint]


class MonitoredTrend(BaseModel):
    bucket: str
    series: list[PortSeries]


class DeviceDot(BaseModel):
    """Compact per-device status for the dashboard LED matrix."""

    serial: str
    name: str
    device_class: str
    site_id: int | None
    building: str | None
    status: str


# ---- alerts / system -----------------------------------------------------------
class AlertSummary(BaseModel):
    active: dict[str, int]
    last_24h_raised: int


class JobStatus(BaseModel):
    job_name: str
    interval_s: int | None
    last_status: str | None
    last_started_at: datetime | None
    last_finished_at: datetime | None
    last_success_at: datetime | None
    last_duration_ms: int | None
    api_calls: int | None
    rate_limited_count: int | None
    last_error: str | None
    next_run_at: datetime | None
    stale: bool


class ApiUsage(BaseModel):
    calls_last_hour: int
    rate_limited_last_hour: int
    quota_limit: int | None
    quota_remaining: int | None


class PollerStatus(BaseModel):
    mode: Literal["mock", "live"]
    jobs: list[JobStatus]
    api_usage: ApiUsage
