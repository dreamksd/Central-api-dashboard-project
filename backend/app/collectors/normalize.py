"""Pure functions: New Central JSON -> internal normalized records.

Central field names/enums are not fully consistent across endpoints (e.g. status is
ONLINE/OFFLINE on devices & APs but Online/Offline on gateways), so every accessor is
defensive. Keep all Central-specific field knowledge in this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

JSON = dict[str, Any]

_UP = {"ONLINE", "UP", "CONNECTED"}
_DOWN = {"OFFLINE", "DOWN", "DISCONNECTED"}
_SEVERITY = {"critical", "major", "minor", "warning", "info"}
_PHYSICAL_PORT = re.compile(r"^\d+/\d+/\d+$")


def first(d: JSON, *keys: str) -> Any:
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return None


def parse_ts(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, int | float):
        # epoch seconds or milliseconds
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def norm_status(value: Any) -> str:
    v = str(value or "").strip().upper()
    if v in _UP:
        return "up"
    if v in _DOWN:
        return "down"
    return "unknown"


def norm_severity(value: Any) -> str:
    v = str(value or "").strip().lower()
    return v if v in _SEVERITY else "info"


def norm_alert_status(value: Any) -> str:
    # Central: Active | Deferred | Cleared. Deferred is still an open problem.
    return "cleared" if str(value or "").strip().lower() == "cleared" else "active"


def address_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        parts = [str(v) for v in value.values() if v not in (None, "") and not isinstance(v, dict)]
        return ", ".join(parts) or None
    return str(value)


def health_label(value: Any) -> str | None:
    """`{"groups": [{"name": "Good", "value": 90}, ...]}` -> dominant group, lowercased."""
    if isinstance(value, str):
        return value.lower()
    if isinstance(value, dict):
        groups = value.get("groups")
        if isinstance(groups, list) and groups:
            best = max(
                (g for g in groups if isinstance(g, dict)),
                key=lambda g: float(g.get("value") or g.get("count") or 0),
                default=None,
            )
            if best and best.get("name"):
                return str(best["name"]).lower()
        for key in ("health", "label", "status"):
            if isinstance(value.get(key), str):
                return str(value[key]).lower()
    return None


@dataclass
class NormDevice:
    serial: str
    name: str
    device_type: str  # switch | ap | gateway
    status: str
    mac: str | None
    model: str | None
    firmware: str | None
    ip_address: str | None
    central_site_id: str | None
    site_name: str | None
    client_count: int | None
    uptime_s: int | None
    last_seen_at: datetime | None
    raw: JSON


def device(item: JSON, device_type: str) -> NormDevice | None:
    serial = first(item, "serialNumber", "serial", "id")
    if not serial:
        return None
    uptime_ms = first(item, "uptimeInMillis")
    clients = first(item, "clientCount")
    return NormDevice(
        serial=str(serial),
        name=str(first(item, "deviceName", "name") or serial),
        device_type=device_type,
        status=norm_status(item.get("status")),
        mac=first(item, "macAddress", "mac"),
        model=first(item, "model"),
        firmware=first(item, "firmwareVersion", "firmware"),
        ip_address=first(item, "ipv4", "ipAddress", "ip"),
        central_site_id=(str(first(item, "siteId")) if first(item, "siteId") else None),
        site_name=first(item, "siteName"),
        client_count=int(clients) if isinstance(clients, int | float) else None,
        uptime_s=int(uptime_ms) // 1000 if isinstance(uptime_ms, int | float) else None,
        last_seen_at=parse_ts(first(item, "lastSeenAt", "lastSeen")),
        raw=item,
    )


@dataclass
class NormPort:
    port_name: str
    central_interface_id: str | None
    port_index: int | None
    admin_status: str | None
    oper_status: str | None
    speed_mbps: int | None
    is_uplink: bool
    description: str | None
    vlan_mode: str | None
    neighbour: str | None


def port(item: JSON, uplink_desc_re: re.Pattern[str]) -> NormPort | None:
    """Returns None for non-physical interfaces (LAG, VLAN, loopback...)."""
    name = str(first(item, "name", "port", "id") or "")
    if not _PHYSICAL_PORT.match(name):
        return None
    desc = first(item, "description", "alias")
    uplink_flag = item.get("uplink")
    is_uplink = (
        bool(uplink_flag)
        if isinstance(uplink_flag, bool)
        else bool(desc and uplink_desc_re.search(str(desc)))
    )
    speed = first(item, "speed")
    index = first(item, "index")
    oper = first(item, "operStatus", "status")
    admin = first(item, "adminStatus")
    iface_id = item.get("id")
    return NormPort(
        port_name=name,
        central_interface_id=str(iface_id) if iface_id not in (None, "") else None,
        port_index=int(index) if isinstance(index, int | float) else None,
        admin_status=norm_status(admin) if admin else None,
        oper_status=norm_status(oper) if oper else None,
        speed_mbps=int(speed) if isinstance(speed, int | float) else None,
        is_uplink=is_uplink,
        description=str(desc) if desc else None,
        vlan_mode=first(item, "vlanMode"),
        neighbour=first(item, "neighbour", "neighbor"),
    )


@dataclass
class TrafficPoint:
    port_name: str
    ts: datetime
    in_bps: int
    out_bps: int
    errors: int | None


def interface_trends(body: JSON, mode: str = "delta") -> list[TrafficPoint]:
    """Parse switch interface-trends. Accepts a single trend object or {"items": [...]}.

    Samples carry byte values aligned with `keys`. In "delta" mode each value is bytes
    transferred since the previous sample; in "counter" mode values are cumulative.
    """
    entries = body.get("items") if isinstance(body.get("items"), list) else [body]
    points: list[TrafficPoint] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        keys = [str(k).lower().replace(" ", "") for k in entry.get("keys") or []]
        rx_i = next((i for i, k in enumerate(keys) if "rx" in k and "byte" in k), None)
        tx_i = next((i for i, k in enumerate(keys) if "tx" in k and "byte" in k), None)
        err_i = next((i for i, k in enumerate(keys) if k.startswith("error")), None)
        if rx_i is None or tx_i is None:
            continue
        port_name = str(entry.get("interfaceId") or "uplinks")
        samples = sorted(
            (s for s in entry.get("samples") or [] if isinstance(s, dict)),
            key=lambda s: str(s.get("timestamp")),
        )
        prev_ts: datetime | None = None
        prev_vals: tuple[float, float] | None = None
        for s in samples:
            ts = parse_ts(s.get("timestamp"))
            data = s.get("data") or []
            if ts is None or len(data) <= max(rx_i, tx_i):
                continue
            rx, tx = float(data[rx_i] or 0), float(data[tx_i] or 0)
            if prev_ts is not None:
                interval = (ts - prev_ts).total_seconds()
                if interval > 0:
                    if mode == "counter":
                        assert prev_vals is not None
                        d_rx, d_tx = rx - prev_vals[0], tx - prev_vals[1]
                        if d_rx < 0 or d_tx < 0:  # counter reset
                            prev_ts, prev_vals = ts, (rx, tx)
                            continue
                    else:
                        d_rx, d_tx = rx, tx
                    errors = data[err_i] if err_i is not None and len(data) > err_i else None
                    points.append(
                        TrafficPoint(
                            port_name=port_name,
                            ts=ts,
                            in_bps=int(d_rx * 8 / interval),
                            out_bps=int(d_tx * 8 / interval),
                            errors=int(errors) if isinstance(errors, int | float) else None,
                        )
                    )
            prev_ts, prev_vals = ts, (rx, tx)
    return points


@dataclass
class NormApp:
    name: str
    category: str | None
    tx_bytes: int
    rx_bytes: int
    health: str | None


def application(item: JSON) -> NormApp | None:
    name = first(item, "name", "appName")
    if not name:
        return None
    cats = item.get("categories")
    category = cats[0] if isinstance(cats, list) and cats else first(item, "category")
    return NormApp(
        name=str(name),
        category=str(category) if category else None,
        tx_bytes=int(item.get("txBytes") or 0),
        rx_bytes=int(item.get("rxBytes") or 0),
        health=health_label(item.get("experience")),
    )


@dataclass
class NormAlert:
    central_alert_id: str
    severity: str
    status: str
    category: str | None
    alert_type: str | None
    summary: str | None
    device_type: str | None
    central_site_id: str | None
    raised_at: datetime
    cleared_at: datetime | None
    raw: JSON


def alert(item: JSON, now: datetime) -> NormAlert | None:
    aid = first(item, "id", "key")
    if not aid:
        return None
    status = norm_alert_status(item.get("status"))
    raised = parse_ts(first(item, "createdAt", "timestamp")) or now
    cleared = parse_ts(item.get("updatedAt")) if status == "cleared" else None
    site = first(item, "siteId")
    return NormAlert(
        central_alert_id=str(aid),
        severity=norm_severity(item.get("severity")),
        status=status,
        category=first(item, "category"),
        alert_type=first(item, "name", "type"),
        summary=first(item, "summary", "description"),
        device_type=first(item, "deviceType"),
        central_site_id=str(site) if site else None,
        raised_at=raised,
        cleared_at=cleared,
        raw=item,
    )


_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]*[A-Za-z0-9]")


def find_device_name(summary: str | None, names: dict[str, int]) -> int | None:
    """Alerts carry no device serial; match device names (case-insensitive) in the text."""
    if not summary:
        return None
    for token in _TOKEN_RE.findall(summary):
        hit = names.get(token.upper())
        if hit is not None:
            return hit
    return None
