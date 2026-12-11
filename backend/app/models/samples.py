"""Append-only time-series tables.

PK column order = (filters..., ts) so range queries are served by the PK index.
Every table also has a BRIN index on ts for wide scans and retention deletes.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _brin(table: str) -> Index:
    return Index(f"ix_{table}_ts_brin", "ts", postgresql_using="brin")


class DeviceStatusSample(Base):
    __tablename__ = "device_status_samples"
    __table_args__ = (_brin("device_status_samples"),)

    site_id: Mapped[int] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True
    )
    device_class: Mapped[str] = mapped_column(Text, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    up_count: Mapped[int] = mapped_column(Integer)
    down_count: Mapped[int] = mapped_column(Integer)
    unknown_count: Mapped[int] = mapped_column(Integer)


class ClientCountSample(Base):
    __tablename__ = "client_count_samples"
    __table_args__ = (_brin("client_count_samples"),)

    site_id: Mapped[int] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True
    )
    connection_type: Mapped[str] = mapped_column(Text, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    client_count: Mapped[int] = mapped_column(Integer)


class PortTrafficSample(Base):
    __tablename__ = "port_traffic_samples"
    __table_args__ = (_brin("port_traffic_samples"),)

    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    port_name: Mapped[str] = mapped_column(Text, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    in_bps: Mapped[int | None] = mapped_column(BigInteger)
    out_bps: Mapped[int | None] = mapped_column(BigInteger)
    in_errors: Mapped[int | None] = mapped_column(BigInteger)
    out_errors: Mapped[int | None] = mapped_column(BigInteger)


class PortUsageSample(Base):
    __tablename__ = "port_usage_samples"
    __table_args__ = (_brin("port_usage_samples"),)

    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    total_ports: Mapped[int] = mapped_column(Integer)
    active_ports: Mapped[int] = mapped_column(Integer)


class AppUsageSample(Base):
    __tablename__ = "app_usage_samples"
    __table_args__ = (
        _brin("app_usage_samples"),
        Index("ix_app_usage_samples_type_ts", "connection_type", "ts"),
    )

    site_id: Mapped[int] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True
    )
    # wired | wireless | all (when the API cannot split by connection type)
    connection_type: Mapped[str] = mapped_column(Text, primary_key=True)
    app_name: Mapped[str] = mapped_column(Text, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    category: Mapped[str | None] = mapped_column(Text)
    health: Mapped[str | None] = mapped_column(Text)  # good | fair | poor
    tx_bytes: Mapped[int] = mapped_column(BigInteger)
    rx_bytes: Mapped[int] = mapped_column(BigInteger)
