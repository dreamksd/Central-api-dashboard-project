"""Current-state tables: sites, devices, switch ports, device status events."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    central_site_id: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str | None] = mapped_column(Text)
    health: Mapped[str | None] = mapped_column(Text)
    is_present: Mapped[bool] = mapped_column(server_default="true")
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("device_type IN ('switch','ap','gateway')", name="device_type"),
        CheckConstraint("status IN ('up','down','unknown')", name="status"),
        CheckConstraint(
            "switch_role IS NULL OR switch_role IN ('core','aggregation','access')",
            name="switch_role",
        ),
        CheckConstraint(
            "gateway_role IS NULL OR gateway_role IN ('ubt','wireless','unknown')",
            name="gateway_role",
        ),
        CheckConstraint("role_source IN ('auto','manual')", name="role_source"),
        Index("ix_devices_site_type_status", "site_id", "device_type", "status"),
        Index(
            "ix_devices_down",
            text("status_changed_at DESC"),
            postgresql_where=text("status <> 'up' AND is_present"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    serial: Mapped[str] = mapped_column(Text, unique=True)
    mac: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    device_type: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    firmware: Mapped[str | None] = mapped_column(Text)
    ip_address: Mapped[str | None] = mapped_column(Text)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="SET NULL"))
    building: Mapped[str | None] = mapped_column(Text)
    floor: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="unknown")
    switch_role: Mapped[str | None] = mapped_column(Text)
    gateway_role: Mapped[str | None] = mapped_column(Text)
    role_source: Mapped[str] = mapped_column(Text, server_default="auto")
    client_count: Mapped[int | None] = mapped_column(Integer)
    uptime_s: Mapped[int | None] = mapped_column(BigInteger)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_present: Mapped[bool] = mapped_column(server_default="true")
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DeviceStatusEvent(Base):
    __tablename__ = "device_status_events"
    __table_args__ = (Index("ix_device_status_events_device_time", "device_id", "occurred_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    old_status: Mapped[str | None] = mapped_column(Text)
    new_status: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class SwitchPort(Base):
    """Physical switch ports only (LAG/VLAN interfaces are not stored)."""

    __tablename__ = "switch_ports"
    __table_args__ = (
        UniqueConstraint("device_id", "port_name"),
        Index("ix_switch_ports_uplink", "device_id", postgresql_where=text("is_uplink")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    port_name: Mapped[str] = mapped_column(Text)
    central_interface_id: Mapped[str | None] = mapped_column(Text)
    port_index: Mapped[int | None] = mapped_column(Integer)
    admin_status: Mapped[str | None] = mapped_column(Text)
    oper_status: Mapped[str | None] = mapped_column(Text)
    speed_mbps: Mapped[int | None] = mapped_column(Integer)
    is_uplink: Mapped[bool] = mapped_column(server_default="false")
    description: Mapped[str | None] = mapped_column(Text)
    vlan_mode: Mapped[str | None] = mapped_column(Text)
    neighbour: Mapped[str | None] = mapped_column(Text)
    in_bps: Mapped[int | None] = mapped_column(BigInteger)
    out_bps: Mapped[int | None] = mapped_column(BigInteger)
    traffic_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
