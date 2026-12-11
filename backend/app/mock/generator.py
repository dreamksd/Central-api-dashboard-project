"""Deterministic simulated network at production scale.

* Inventory is fixed by `seed` (same names/serials on every start).
* Metrics are pure functions of wall-clock time (diurnal curve + hashed noise), so values
  move naturally between polls and survive restarts without stored state.
* Device names follow the customer's naming convention:
    core  DC1-CORE / DC2-CORE    agg  <BLDG>-AGG-<nn>      access  <BLDG>-ACC-<nn>
    AP    <BLDG>-<FLOOR>-AP-<nn> gw   UBT-<n> / WLC-<n>
  All names are fictional.
"""

from __future__ import annotations

import hashlib
import itertools
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
OUTAGE_WINDOW_S = 1200  # device up/down state changes on 20-minute windows
SAMPLE_S = 300

_SITE_CATALOG = [
    ("HQ", "Headquarters", "Seoul"),
    ("RD", "R&D Center", "Suwon"),
    ("FC", "Factory", "Cheonan"),
    ("LC", "Logistics Center", "Icheon"),
    ("DC", "Data Center", "Pangyo"),
    ("BR", "Branch Office", "Busan"),
    ("TC", "Training Center", "Yongin"),
    ("SC", "Service Center", "Daejeon"),
    ("PC", "Parts Center", "Gwangju"),
    ("EC", "Engineering Center", "Incheon"),
]

# app name, category, wired weight, wireless weight
_APP_CATALOG = [
    ("Microsoft Teams", "Collaboration", 9, 14),
    ("Microsoft 365", "Productivity", 12, 8),
    ("SharePoint Online", "Productivity", 6, 3),
    ("Outlook", "Email", 5, 5),
    ("Zoom", "Collaboration", 4, 6),
    ("Webex", "Collaboration", 2, 3),
    ("SAP ERP", "Business", 8, 1),
    ("Salesforce", "Business", 3, 2),
    ("Windows Update", "Software Update", 10, 4),
    ("SMB File Share", "File Transfer", 11, 1),
    ("OneDrive", "Cloud Storage", 6, 7),
    ("Google Drive", "Cloud Storage", 2, 3),
    ("YouTube", "Streaming Media", 3, 12),
    ("Netflix", "Streaming Media", 0.5, 3),
    ("Instagram", "Social Networking", 0.3, 5),
    ("KakaoTalk", "Messaging", 1, 6),
    ("Naver", "Web", 2, 4),
    ("Google Search", "Web", 2, 3),
    ("AWS", "Cloud Services", 5, 1),
    ("Azure", "Cloud Services", 4, 1),
    ("GitHub", "Software Development", 3, 1),
    ("Jira", "Software Development", 1.5, 0.5),
    ("Slack", "Messaging", 1, 2),
    ("SSL VPN", "Remote Access", 2, 1),
    ("Apple iCloud", "Cloud Storage", 0.5, 4),
    ("Apple Software Update", "Software Update", 0.5, 3),
    ("Antivirus Update", "Software Update", 2, 1),
    ("Print Services", "Business", 1.5, 0.2),
    ("DNS", "Network Service", 0.5, 0.5),
    ("NTP", "Network Service", 0.05, 0.05),
]

# Core chassis ports carrying the campus wired / wireless aggregate traffic.
MONITORED_CORE_PORTS = {"1/3/11": "WIRED-TRAFFIC", "1/4/11": "WIRELESS-TRAFFIC"}

_SWITCH_MODELS = {
    "core": ("CX 8400 Chassis", "10.14.1000", 96, 25000),  # 4 line cards x 24
    "aggregation": ("CX 8325-48Y8C", "10.14.1000", 32, 10000),
    "access": ("CX 6300M 48G", "10.13.1050", 52, 1000),
}
_AP_MODELS = [("AP-635", "10.7.1.0"), ("AP-655", "10.7.1.0"), ("AP-515", "10.6.0.5")]
_GW_MODEL = ("9240", "10.6.0.2")

# Probability that a device is down in a given 20-minute window.
_DOWN_PROB = {
    "core": 0.0,
    "aggregation": 0.0008,
    "access": 0.007,
    "ap": 0.011,
    "ubt": 0.0,
    "wireless": 0.0,
}


@dataclass
class MockSite:
    id: str
    code: str
    name: str
    city: str
    buildings: list[str] = field(default_factory=list)


@dataclass
class MockDevice:
    serial: str
    mac: str
    name: str
    device_type: str  # SWITCH | ACCESS_POINT | GATEWAY
    role: str  # core|aggregation|access|ap|ubt|wireless
    model: str
    firmware: str
    site: MockSite
    building: str | None
    floor: str | None
    ip: str
    port_count: int = 0
    port_speed: int = 0
    capacity: float = 1.0  # relative load factor
    boot_epoch: float = 0.0


def _lerp_curve(h: float, knots: list[tuple[float, float]]) -> float:
    for (x0, y0), (x1, y1) in itertools.pairwise(knots):
        if x0 <= h <= x1:
            return y0 + (y1 - y0) * (h - x0) / (x1 - x0)
    return knots[-1][1]


_WEEKDAY_KNOTS = [
    (0, 0.05),
    (6, 0.05),
    (8, 0.5),
    (9, 0.9),
    (11.5, 0.97),
    (12, 0.72),
    (13, 0.8),
    (13.5, 0.98),
    (17.5, 1.0),
    (19, 0.45),
    (21, 0.18),
    (24, 0.05),
]


def diurnal(t: datetime) -> float:
    """Office activity 0..1 by Korean local time; weekends ~25% of weekday."""
    lt = t.astimezone(KST)
    value = _lerp_curve(lt.hour + lt.minute / 60, _WEEKDAY_KNOTS)
    return value * (0.25 if lt.weekday() >= 5 else 1.0)


def floor_to(t: datetime, seconds: int) -> datetime:
    epoch = int(t.timestamp())
    return datetime.fromtimestamp(epoch - epoch % seconds, UTC)


class MockNetwork:
    def __init__(
        self,
        seed: int = 42,
        site_count: int = 4,
        switch_count: int = 180,
        gateway_count: int = 4,
        ap_count: int = 650,
    ) -> None:
        self.seed = seed
        self.sites: list[MockSite] = []
        self.devices: list[MockDevice] = []
        self._build(random.Random(seed), site_count, switch_count, gateway_count, ap_count)
        self.by_serial = {d.serial: d for d in self.devices}
        self._outage_cache: dict[int, frozenset[str]] = {}

    # ------------------------------------------------------------- hashing
    def h(self, *parts: object) -> float:
        """Stable uniform [0,1) hash of the given parts (independent of PYTHONHASHSEED)."""
        key = ":".join(str(p) for p in (self.seed, *parts)).encode()
        return int.from_bytes(hashlib.blake2b(key, digest_size=8).digest(), "big") / 2**64

    # ------------------------------------------------------------- inventory
    def _build(self, rng: random.Random, n_sites: int, n_sw: int, n_gw: int, n_ap: int) -> None:
        counters = {"SW": 0, "AP": 0, "GW": 0}

        def serial(kind: str) -> str:
            counters[kind] += 1
            return f"MK{kind}{counters[kind]:06d}"

        def mac() -> str:
            return "02:" + ":".join(f"{rng.randrange(256):02x}" for _ in range(5))

        for i in range(n_sites):
            code, name, city = _SITE_CATALOG[i]
            n_bldg = 4 if i == 0 else rng.choice([2, 3, 3])
            site = MockSite(
                id=f"site-{i + 1:04d}",
                code=code,
                name=name,
                city=city,
                buildings=[f"{code}{chr(65 + b)}" for b in range(n_bldg)],
            )
            self.sites.append(site)
        all_buildings = [(s, b) for s in self.sites for b in s.buildings]
        bldg_weight = {b: rng.uniform(0.6, 1.6) for _, b in all_buildings}

        def add(
            kind: str,
            role: str,
            name: str,
            site: MockSite,
            building: str | None,
            floor: str | None,
            model: str,
            fw: str,
            ip: str,
            ports: int = 0,
            speed: int = 0,
        ) -> None:
            self.devices.append(
                MockDevice(
                    serial=serial(kind),
                    mac=mac(),
                    name=name,
                    device_type={"SW": "SWITCH", "AP": "ACCESS_POINT", "GW": "GATEWAY"}[kind],
                    role=role,
                    model=model,
                    firmware=fw,
                    site=site,
                    building=building,
                    floor=floor,
                    ip=ip,
                    port_count=ports,
                    port_speed=speed,
                    capacity=rng.uniform(0.5, 1.5),
                    boot_epoch=rng.uniform(5, 200) * 86400,
                )
            )

        # Switches: 2 campus core chassis (DC1/DC2) at the first site, 2 agg per building,
        # rest access.
        n_core = 2
        n_agg = 2 * len(all_buildings)
        n_acc = max(0, n_sw - n_core - n_agg)
        m, fw, ports, speed = _SWITCH_MODELS["core"]
        for n in (1, 2):
            add(
                "SW",
                "core",
                f"DC{n}-CORE",
                self.sites[0],
                None,
                None,
                m,
                fw,
                f"10.0.0.{n}",
                ports,
                speed,
            )
        for si, site in enumerate(self.sites):
            m, fw, ports, speed = _SWITCH_MODELS["aggregation"]
            for bi, b in enumerate(site.buildings):
                for n in (1, 2):
                    add(
                        "SW",
                        "aggregation",
                        f"{b}-AGG-{n:02d}",
                        site,
                        b,
                        None,
                        m,
                        fw,
                        f"10.{si}.{bi + 1}.{n}",
                        ports,
                        speed,
                    )
        acc_alloc = _allocate(n_acc, [bldg_weight[b] for _, b in all_buildings])
        m, fw, ports, speed = _SWITCH_MODELS["access"]
        for (site, b), count in zip(all_buildings, acc_alloc, strict=True):
            si = self.sites.index(site)
            bi = site.buildings.index(b)
            for n in range(1, count + 1):
                add(
                    "SW",
                    "access",
                    f"{b}-ACC-{n:02d}",
                    site,
                    b,
                    None,
                    m,
                    fw,
                    f"10.{si}.{bi + 1}.{10 + n}",
                    ports,
                    speed,
                )

        # Gateways at the first site: UBT-n and WLC-n alternating.
        hq = self.sites[0]
        ubt = wlc = 0
        for g in range(n_gw):
            if g % 2 == 0:
                ubt += 1
                name, role = f"UBT-{ubt}", "ubt"
            else:
                wlc += 1
                name, role = f"WLC-{wlc}", "wireless"
            add("GW", role, name, hq, None, None, _GW_MODEL[0], _GW_MODEL[1], f"10.0.250.{g + 1}")

        # APs per building, spread over floors.
        ap_alloc = _allocate(n_ap, [bldg_weight[b] for _, b in all_buildings])
        for (site, b), count in zip(all_buildings, ap_alloc, strict=True):
            si = self.sites.index(site)
            floors = ["B1"] + [f"{f}F" for f in range(1, rng.randint(3, 9))]
            for n in range(1, count + 1):
                fl = floors[(n - 1) % len(floors)]
                model, fw = rng.choice(_AP_MODELS)
                add(
                    "AP",
                    "ap",
                    f"{b}-{fl}-AP-{n:02d}",
                    site,
                    b,
                    fl,
                    model,
                    fw,
                    f"10.{si}.{100 + (n // 250)}.{n % 250 + 1}",
                )

    # ------------------------------------------------------------- status
    def _down_set(self, window: int) -> frozenset[str]:
        cached = self._outage_cache.get(window)
        if cached is None:
            down = {
                d.serial
                for d in self.devices
                if self.h("down", d.serial, window) < _DOWN_PROB[d.role]
            }
            # A couple of chronically broken APs (down for days).
            down |= {
                d.serial
                for d in self.devices
                if d.role == "ap" and self.h("chronic", d.serial) < 0.003
            }
            cached = frozenset(down)
            if len(self._outage_cache) > 512:
                self._outage_cache.clear()
            self._outage_cache[window] = cached
        return cached

    @staticmethod
    def window_of(t: datetime) -> int:
        return int(t.timestamp()) // OUTAGE_WINDOW_S

    def is_down(self, d: MockDevice, t: datetime) -> bool:
        return d.serial in self._down_set(self.window_of(t))

    def down_streaks(
        self, d: MockDevice, start: datetime, end: datetime
    ) -> list[tuple[int, int | None]]:
        """[(first_window, last_window_or_None_if_ongoing)] for outages overlapping range."""
        w_start, w_end = self.window_of(start), self.window_of(end)
        streaks: list[tuple[int, int | None]] = []
        current: int | None = None
        for w in range(w_start, w_end + 1):
            down = d.serial in self._down_set(w)
            if down and current is None:
                current = w
            elif not down and current is not None:
                streaks.append((current, w - 1))
                current = None
        if current is not None:
            streaks.append((current, None))
        return streaks

    # ------------------------------------------------------------- metrics
    def ap_clients(self, d: MockDevice, t: datetime) -> int:
        if self.is_down(d, t):
            return 0
        bucket = int(t.timestamp()) // SAMPLE_S
        base = 8 + 22 * self.h("apcap", d.serial)
        noise = 0.85 + 0.3 * self.h("apn", d.serial, bucket)
        return int(base * diurnal(t) * noise)

    def site_clients(self, site: MockSite, connection: str, t: datetime) -> int:
        if connection == "wireless":
            return sum(
                self.ap_clients(d, t) for d in self.devices if d.site is site and d.role == "ap"
            )
        active = sum(
            sum(1 for p in self.ports(d, t) if p["operStatus"] == "Up" and not p["uplink"])
            for d in self.devices
            if d.site is site and d.role == "access"
        )
        return int(active * 0.92)

    def ports(self, d: MockDevice, t: datetime) -> list[dict[str, object]]:
        down = self.is_down(d, t)
        act = diurnal(t)
        day = int(t.timestamp()) // 3600
        ratio = 0.55 + 0.4 * self.h("portratio", d.serial)
        result = []
        for i in range(1, d.port_count + 1):
            # core chassis: member 1, slot 1..4, port 1..24
            name = f"1/{(i - 1) // 24 + 1}/{(i - 1) % 24 + 1}" if d.role == "core" else f"1/1/{i}"
            uplink, desc, speed, neighbour = False, "", d.port_speed, None
            if d.role == "access":
                if i > 48:
                    uplink = True
                    speed = 10000
                    desc = f"UPLINK-TO-AGG-{i - 48:02d}" if i <= 50 else "SPARE-UPLINK"
                    up = i <= 50
                else:
                    always_on = self.h("ap-port", d.serial, i) < 0.15  # APs, printers
                    up = always_on or self.h("port", d.serial, i, day // 24) < ratio * (
                        0.7 + 0.3 * act
                    )
                    desc = "AP" if always_on else ""
            elif d.role == "aggregation":
                uplink = i <= 2
                speed = 100000 if uplink else 10000
                desc = f"UPLINK-TO-DC{i}-CORE" if uplink else "DOWNLINK-ACC"
                up = uplink or i <= 2 + 20 * ratio
            else:  # core: 1/3/11 wired and 1/4/11 wireless aggregate traffic links
                special = MONITORED_CORE_PORTS.get(name)
                uplink = special is not None
                speed = 40000 if uplink else 25000
                desc = special or "DOWNLINK-AGG"
                up = uplink or (name.startswith(("1/1/", "1/2/")) and i % 24 <= 12)
            if uplink and up and desc.startswith("UPLINK-TO-"):
                neighbour = desc.removeprefix("UPLINK-TO-")
            oper = "Up" if (up and not down) else "Down"
            result.append(
                {
                    "id": f"{d.serial}-{name}",
                    "name": name,
                    "index": i,
                    "alias": desc or None,
                    "status": oper,
                    "adminStatus": "Up",
                    "operStatus": oper,
                    "description": desc,
                    "speed": speed,
                    "uplink": uplink,
                    "type": "ETHERNET",
                    "vlanMode": "Trunk" if uplink else "Access",
                    "neighbour": neighbour,
                    "duplex": "Full",
                    "connector": "SFP" if speed >= 10000 else "RJ45",
                }
            )
        return result

    def uplink_bps(self, d: MockDevice, port: dict[str, object], t: datetime) -> tuple[int, int]:
        if port["operStatus"] != "Up":
            return 0, 0
        bucket = int(t.timestamp()) // SAMPLE_S
        speed_bps = int(port["speed"]) * 1_000_000  # type: ignore[call-overload]
        base = {"core": 0.35, "aggregation": 0.18, "access": 0.06}.get(d.role, 0.05)
        if port.get("description") == "WIRED-TRAFFIC":
            base = 0.30
        elif port.get("description") == "WIRELESS-TRAFFIC":
            base = 0.22
        util = base * d.capacity * (0.15 + 0.85 * diurnal(t))
        rx = util * (0.85 + 0.3 * self.h("rx", d.serial, port["name"], bucket))
        tx = util * 0.7 * (0.85 + 0.3 * self.h("tx", d.serial, port["name"], bucket))
        return int(speed_bps * min(rx, 0.97)), int(speed_bps * min(tx, 0.97))

    def applications(
        self, site: MockSite, connection: str | None, start: datetime, end: datetime
    ) -> list[dict[str, object]]:
        seconds = max(60.0, (end - start).total_seconds())
        mid = start + (end - start) / 2
        act = diurnal(mid)
        site_scale = sum(1 for d in self.devices if d.site is site) / 200
        bucket = int(mid.timestamp()) // 900
        items = []
        for idx, (name, category, w_wired, w_wifi) in enumerate(_APP_CATALOG):
            weights = {"wired": w_wired, "wireless": w_wifi}
            kinds = [connection] if connection in weights else ["wired", "wireless"]
            total = 0.0
            for k in kinds:
                total += (
                    weights[k]
                    * site_scale
                    * act
                    * seconds
                    * 120_000
                    * (0.7 + 0.6 * self.h("app", site.id, name, k, bucket))
                )
            if total < 1:
                continue
            rx_share = 0.25 if category in {"File Transfer", "Cloud Storage"} else 0.8
            poor = self.h("app-exp", site.id, name, bucket // 4)
            good_pct = 92 if poor > 0.12 else 55
            items.append(
                {
                    "id": f"app-{idx}",
                    "name": name,
                    "categories": [category],
                    "txBytes": int(total * (1 - rx_share)),
                    "rxBytes": int(total * rx_share),
                    "experience": {
                        "groups": [
                            {"name": "Good", "value": good_pct},
                            {"name": "Fair", "value": (100 - good_pct) * 0.6},
                            {"name": "Poor", "value": (100 - good_pct) * 0.4},
                        ]
                    },
                    "risk": "Low",
                    "state": "Allowed",
                    "lastUsedTime": end.isoformat().replace("+00:00", "Z"),
                }
            )
        return items

    # ------------------------------------------------------------- alerts
    def alerts(
        self, now: datetime, lookback: timedelta = timedelta(hours=24)
    ) -> list[dict[str, object]]:
        start = now - lookback
        out: list[dict[str, object]] = []
        device_type_label = {
            "SWITCH": "Switch",
            "ACCESS_POINT": "Access Point",
            "GATEWAY": "Gateway",
        }
        severity_by_role = {
            "core": "Critical",
            "aggregation": "Critical",
            "ubt": "Critical",
            "wireless": "Critical",
            "access": "Major",
            "ap": "Minor",
        }
        for d in self.devices:
            for first, last in self.down_streaks(d, start, now):
                raised = datetime.fromtimestamp(
                    first * OUTAGE_WINDOW_S + int(30 * self.h("jit", d.serial, first)), UTC
                )
                cleared = (
                    datetime.fromtimestamp((last + 1) * OUTAGE_WINDOW_S, UTC)
                    if last is not None
                    else None
                )
                label = device_type_label[d.device_type]
                out.append(
                    _alert(
                        f"dd-{d.serial}-{first}",
                        "Device Down",
                        "Device",
                        severity_by_role[d.role],
                        f"{label} {d.name} is down (no heartbeat)",
                        raised,
                        cleared,
                        label,
                    )
                )
        # Synthetic non-outage alerts on hourly slots.
        switches = [d for d in self.devices if d.device_type == "SWITCH"]
        aps = [d for d in self.devices if d.role == "ap"]
        gws = [d for d in self.devices if d.device_type == "GATEWAY"]
        templates = [
            # key, name, category, severity, pool, prob/hour, duration hours, summary fmt
            (
                "cpu",
                "High CPU Utilization",
                "System",
                "Major",
                [d for d in switches if d.role in ("core", "aggregation")],
                0.25,
                2,
                "CPU utilization above 90% on {name}",
            ),
            (
                "poe",
                "PoE Power Budget Exceeded",
                "Power",
                "Minor",
                [d for d in switches if d.role == "access"],
                0.4,
                3,
                "PoE budget exceeded on {name}",
            ),
            (
                "flap",
                "Interface Flapping",
                "Interface",
                "Minor",
                switches,
                0.5,
                1,
                "Port 1/1/{port} flapping on {name}",
            ),
            (
                "chan",
                "High Channel Utilization",
                "RF",
                "Warning",
                aps,
                1.5,
                1,
                "Channel utilization above 80% on {name}",
            ),
            (
                "auth",
                "Client Authentication Failures",
                "Clients",
                "Warning",
                aps,
                0.8,
                1,
                "Excessive 802.1X failures on {name}",
            ),
            (
                "psu",
                "Power Supply Failure",
                "Hardware",
                "Critical",
                [d for d in switches if d.role in ("core", "aggregation")],
                0.02,
                12,
                "Power supply 2 failed on {name}",
            ),
            (
                "tun",
                "Tunnel Down",
                "Gateway",
                "Major",
                gws,
                0.05,
                1,
                "GRE tunnel to cluster peer down on {name}",
            ),
            (
                "fw",
                "Firmware Mismatch",
                "Configuration",
                "Info",
                switches,
                0.1,
                24,
                "Firmware differs from group recommendation on {name}",
            ),
        ]
        first_hour = int(start.timestamp()) // 3600 - 24
        last_hour = int(now.timestamp()) // 3600
        for key, name, category, severity, pool, prob, dur_h, fmt in templates:
            if not pool:
                continue
            for hour in range(first_hour, last_hour + 1):
                n_events = int(prob) + (1 if self.h(key, "n", hour) < prob % 1 else 0)
                for k in range(n_events):
                    dev = pool[int(self.h(key, "dev", hour, k) * len(pool))]
                    raised = datetime.fromtimestamp(
                        hour * 3600 + int(3600 * self.h(key, "t", hour, k)), UTC
                    )
                    if raised > now:
                        continue
                    cleared = raised + timedelta(hours=dur_h * (0.3 + self.h(key, "d", hour, k)))
                    if cleared < start:
                        continue
                    port = 1 + int(self.h(key, "p", hour, k) * 48)
                    label = device_type_label[dev.device_type]
                    out.append(
                        _alert(
                            f"{key}-{dev.serial}-{hour}-{k}",
                            name,
                            category,
                            severity,
                            fmt.format(name=dev.name, port=port),
                            raised,
                            cleared if cleared <= now else None,
                            label,
                        )
                    )
        out.sort(key=lambda a: str(a["createdAt"]), reverse=True)
        return out


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _alert(
    aid: str,
    name: str,
    category: str,
    severity: str,
    summary: str,
    raised: datetime,
    cleared: datetime | None,
    device_type: str,
) -> dict[str, object]:
    return {
        "id": aid,
        "key": aid.split("-")[0],
        "category": category,
        "name": name,
        "severity": severity,
        "priority": {"Critical": "Very High", "Major": "High", "Minor": "Medium"}.get(
            severity, "Low"
        ),
        "status": "Cleared" if cleared else "Active",
        "summary": summary,
        "createdAt": _iso(raised),
        "updatedAt": _iso(cleared or raised),
        "updatedBy": "system",
        "type": "network-notifications/alert",
        "deviceType": device_type,
        "clearedReason": "Condition cleared" if cleared else None,
    }


def _allocate(total: int, weights: list[float]) -> list[int]:
    """Split `total` into integer parts proportional to weights (largest remainder)."""
    if not weights:
        return []
    s = sum(weights)
    raw = [total * w / s for w in weights]
    parts = [int(r) for r in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - parts[i], reverse=True)
    for i in order[: total - sum(parts)]:
        parts[i] += 1
    return parts
