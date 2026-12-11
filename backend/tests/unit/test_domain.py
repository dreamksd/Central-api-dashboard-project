"""Classification (customer naming), normalization and mock generator."""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime

import pytest

from app.collectors import normalize as n
from app.collectors.classification import DeviceClassifier, device_class
from app.core.config import Settings
from app.core.logging import mask_secrets
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.mock.generator import MockNetwork

clf = DeviceClassifier(Settings())


@pytest.mark.parametrize(
    ("dtype", "name", "srole", "grole", "bldg", "floor"),
    [
        ("switch", "DC1-CORE", "core", None, "DC1", None),
        ("switch", "HQ-CORE", "core", None, "HQ", None),
        ("switch", "HQ-CORE-1", "core", None, "HQ", None),
        ("switch", "MAIN-B1-CORE", "core", None, "MAIN", None),
        ("switch", "CORE", "core", None, None, None),
        ("switch", "ENG-AGG-01", "aggregation", None, "ENG", None),
        ("switch", "eng-agg-2", "aggregation", None, "ENG", None),
        ("switch", "ENG-ACC-17", "access", None, "ENG", None),
        ("switch", "random-switch", "access", None, None, None),
        ("ap", "ENG-3F-AP-07", None, None, "ENG", "3F"),
        ("ap", "ENG-B1-AP-01", None, None, "ENG", "B1"),
        ("gateway", "UBT-1", None, "ubt", None, None),
        ("gateway", "WLC-2", None, "wireless", None, None),
        ("gateway", "GW-01", None, "unknown", None, None),
    ],
)
def test_classification_follows_naming_convention(
    dtype: str,
    name: str,
    srole: str | None,
    grole: str | None,
    bldg: str | None,
    floor: str | None,
) -> None:
    c = clf.classify(dtype, name)
    assert (c.switch_role, c.gateway_role, c.building, c.floor) == (srole, grole, bldg, floor)


def test_traffic_ports_parsing() -> None:
    from app.core.config import parse_traffic_ports

    ports = parse_traffic_ports("DC1-CORE:1/3/11:wired:유선트래픽-01, DC2-CORE:1/4/11:wireless:W2")
    assert [(p.device, p.port, p.group, p.label) for p in ports] == [
        ("DC1-CORE", "1/3/11", "wired", "유선트래픽-01"),
        ("DC2-CORE", "1/4/11", "wireless", "W2"),
    ]
    with pytest.raises(ValueError):
        parse_traffic_ports("DC1-CORE:1/3/11:fiber:x")
    assert len(Settings(_env_file=None).traffic_port_list) == 4


def test_device_class() -> None:
    assert device_class("switch", "core", None) == "switch-core"
    assert device_class("gateway", None, "ubt") == "gateway-ubt"
    assert device_class("ap", None, None) == "ap"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ONLINE", "up"),
        ("Online", "up"),
        ("Up", "up"),
        ("OFFLINE", "down"),
        ("Offline", "down"),
        (None, "unknown"),
        ("Provisioning", "unknown"),
    ],
)
def test_status_normalization(raw: str | None, expected: str) -> None:
    assert n.norm_status(raw) == expected


def test_interface_trends_delta_and_counter_modes() -> None:
    body = {
        "items": [
            {
                "interfaceId": "1/1/49",
                "keys": ["RX bytes", "TX bytes"],
                "samples": [
                    {"timestamp": "2026-12-11T00:00:00Z", "data": [1000, 2000]},
                    {"timestamp": "2026-12-11T00:05:00Z", "data": [37500000, 75000000]},
                ],
            }
        ]
    }
    pts = n.interface_trends(body, "delta")
    assert len(pts) == 1 and pts[0].port_name == "1/1/49"
    assert pts[0].in_bps == 1_000_000 and pts[0].out_bps == 2_000_000  # bytes*8/300
    pts = n.interface_trends(body, "counter")
    assert pts[0].in_bps == (37500000 - 1000) * 8 // 300


def test_physical_ports_only() -> None:
    rx = re.compile("(?i)uplink")
    assert n.port({"name": "1/1/1", "operStatus": "Up", "speed": 1000}, rx) is not None
    assert n.port({"name": "lag1"}, rx) is None
    assert n.port({"name": "vlan10"}, rx) is None
    p = n.port({"name": "1/1/49", "description": "UPLINK-TO-AGG"}, rx)
    assert p is not None and p.is_uplink


def test_alert_device_name_matching() -> None:
    names = {"ENG-3F-AP-07": 7, "ENG-ACC-01": 1}
    assert n.find_device_name("Access Point ENG-3F-AP-07 is down", names) == 7
    assert n.find_device_name("Port 1/1/3 flapping on eng-acc-01", names) == 1
    assert n.find_device_name("Something else", names) is None


def test_health_label_and_alerts() -> None:
    assert (
        n.health_label({"groups": [{"name": "Good", "value": 90}, {"name": "Poor", "value": 10}]})
        == "good"
    )
    a = n.alert(
        {
            "id": "a1",
            "severity": "Critical",
            "status": "Deferred",
            "createdAt": "2026-12-11T00:00:00Z",
        },
        datetime.now(UTC),
    )
    assert a is not None and a.severity == "critical" and a.status == "active"


def test_mock_network_matches_production_scale_and_naming() -> None:
    net = MockNetwork(seed=42)
    kinds = Counter(d.device_type for d in net.devices)
    assert kinds == {"SWITCH": 180, "GATEWAY": 4, "ACCESS_POINT": 650}
    assert len(net.sites) == 4
    roles = Counter()
    for d in net.devices:
        dtype = {"SWITCH": "switch", "GATEWAY": "gateway", "ACCESS_POINT": "ap"}[d.device_type]
        c = clf.classify(dtype, d.name)
        if dtype == "switch":
            assert c.switch_role == d.role, d.name
            roles[c.switch_role] += 1
        elif dtype == "gateway":
            assert c.gateway_role == d.role, d.name
        else:
            assert (c.building, c.floor) == (d.building, d.floor), d.name
    assert roles["core"] == 2 and roles["aggregation"] > 0
    assert len({d.serial for d in net.devices}) == len(net.devices)
    assert [d.name for d in MockNetwork(seed=42).devices] == [d.name for d in net.devices]


def test_password_hashing_and_jwt() -> None:
    h = hash_password("correct horse battery")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "correct horse battery")
    assert not verify_password(h, "wrong")
    s = Settings(jwt_secret="k" * 40)  # type: ignore[arg-type]
    tok, _ = create_token(s, user_id=5, role="admin", token_type="access", token_version=2)
    claims = decode_token(s, tok, "access")
    assert (claims.user_id, claims.role, claims.token_version) == (5, "admin", 2)
    with pytest.raises(Exception):  # noqa: B017
        decode_token(s, tok, "refresh")


def test_log_masking() -> None:
    assert "abc.def" not in mask_secrets("Authorization: Bearer abc.def")
    assert "s3cr3t" not in mask_secrets("client_secret=s3cr3t&x=1")
    assert "hunter2" not in mask_secrets('{"password": "hunter2"}')
