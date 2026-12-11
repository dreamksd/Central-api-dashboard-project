"""Dashboard REST API against the seeded database."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

V1 = "/api/v1"


async def test_health_is_public(api) -> None:  # type: ignore[no-untyped-def]
    r = await api.get(f"{V1}/system/health")
    assert r.status_code == 200 and r.json()["db"] == "ok"


@pytest.mark.parametrize(
    "path",
    [
        "/dashboard/summary",
        "/devices",
        "/alerts",
        "/users",
        "/clients/current",
        "/system/poller-status",
    ],
)
async def test_endpoints_require_auth(api, path: str) -> None:  # type: ignore[no-untyped-def]
    r = await api.get(V1 + path)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


async def test_login_me_refresh_logout(api) -> None:  # type: ignore[no-untyped-def]
    r = await api.post(
        f"{V1}/auth/login", json={"username": "ADMIN", "password": "admin-password-123"}
    )
    assert r.status_code == 200
    body = r.json()["data"]
    assert body["user"]["role"] == "admin" and body["expires_in"] == 1800
    assert "refresh_token" in r.cookies
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert (await api.get(f"{V1}/auth/me", headers=headers)).json()["data"]["username"] == "admin"

    r = await api.post(f"{V1}/auth/refresh")
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['data']['access_token']}"}

    assert (await api.post(f"{V1}/auth/logout", headers=headers)).status_code == 204
    api.cookies.clear()
    assert (await api.post(f"{V1}/auth/refresh")).status_code == 401


async def test_wrong_password_and_lockout(api, login) -> None:  # type: ignore[no-untyped-def]
    admin = await login()
    r = await api.post(
        f"{V1}/users",
        headers=admin,
        json={"username": "locktest", "password": "lock-password-1", "role": "viewer"},
    )
    assert r.status_code == 201
    for _ in range(5):
        r = await api.post(f"{V1}/auth/login", json={"username": "locktest", "password": "bad"})
        assert r.status_code == 401
    r = await api.post(
        f"{V1}/auth/login", json={"username": "locktest", "password": "lock-password-1"}
    )
    assert r.status_code == 423
    r = await api.post(f"{V1}/auth/login", json={"username": "nobody", "password": "x"})
    assert r.status_code == 401


async def test_dashboard_summary(api, login) -> None:  # type: ignore[no-untyped-def]
    r = await api.get(f"{V1}/dashboard/summary", headers=await login())
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["devices"]["total"] == 834
    assert d["devices"]["up"] + d["devices"]["down"] + d["devices"]["unknown"] == 834
    assert set(d["devices"]["by_class"]) >= {
        "switch-core",
        "switch-aggregation",
        "switch-access",
        "ap",
        "gateway-ubt",
        "gateway-wireless",
    }
    assert d["clients"]["total"] == d["clients"]["wired"] + d["clients"]["wireless"] > 0
    assert d["ports"]["total"] > 8000 and 0 < d["ports"]["utilization_pct"] < 100
    assert set(d["alerts_active"]) == {"critical", "major", "minor", "warning", "info"}
    assert r.json()["meta"]["data_as_of"] is not None


async def test_status_summary_by_site_and_building(api, login) -> None:  # type: ignore[no-untyped-def]
    h = await login()
    sites = (await api.get(f"{V1}/devices/status-summary", headers=h)).json()["data"]
    assert len(sites) == 4 and all(s["group"] is None for s in sites)
    assert all(s["health"] in ("ok", "degraded", "critical") for s in sites)
    bldg = (await api.get(f"{V1}/devices/status-summary?group_by=building", headers=h)).json()[
        "data"
    ]
    assert len(bldg) > 4


async def test_device_list_filters_and_detail(api, login) -> None:  # type: ignore[no-untyped-def]
    h = await login()
    r = await api.get(f"{V1}/devices?device_class=switch-core&page_size=100", headers=h)
    data = r.json()["data"]
    assert r.json()["meta"]["total"] == 2 and {d["name"] for d in data} == {"DC1-CORE", "DC2-CORE"}
    r = await api.get(f"{V1}/devices?q=-AGG-&device_type=switch", headers=h)
    assert r.json()["meta"]["total"] == 22
    serial = data[0]["serial"]
    detail = (await api.get(f"{V1}/devices/{serial}", headers=h)).json()["data"]
    assert detail["port_summary"]["total"] == 96
    assert (await api.get(f"{V1}/devices/NOPE", headers=h)).status_code == 404
    assert (await api.get(f"{V1}/devices?device_class=bogus", headers=h)).status_code == 400


async def test_down_devices_sorted_by_impact(api, login) -> None:  # type: ignore[no-untyped-def]
    data = (await api.get(f"{V1}/devices/down", headers=await login())).json()["data"]
    rank = {
        "switch-core": 0,
        "switch-aggregation": 1,
        "gateway-ubt": 2,
        "gateway-wireless": 2,
        "switch-access": 3,
        "ap": 4,
    }
    ranks = [rank[d["device_class"]] for d in data]
    assert ranks == sorted(ranks)
    assert all(d["status"] != "up" for d in data)


async def test_clients_current_and_trend(api, login) -> None:  # type: ignore[no-untyped-def]
    h = await login()
    cur = (await api.get(f"{V1}/clients/current", headers=h)).json()["data"]
    assert len(cur["by_site"]) == 4 and cur["total"] > 0
    trend = (await api.get(f"{V1}/clients/trend", headers=h)).json()["data"]
    assert trend["bucket"] == "15m" and len(trend["series"]) >= 1
    r = await api.get(
        f"{V1}/clients/trend?from=2026-01-02T00:00:00Z&to=2026-01-01T00:00:00Z", headers=h
    )
    assert r.status_code == 400


async def test_switch_ports_and_traffic(api, login) -> None:  # type: ignore[no-untyped-def]
    h = await login()
    r = await api.get(f"{V1}/switches/port-usage?switch_role=access", headers=h)
    usage = r.json()
    assert usage["meta"]["total"] == 156
    assert usage["data"][0]["utilization_pct"] >= usage["data"][-1]["utilization_pct"]
    mon = (await api.get(f"{V1}/traffic/monitored", headers=h)).json()["data"]
    assert [p["label"] for p in mon["ports"]] == [
        "유선트래픽-01",
        "무선트래픽-01",
        "유선트래픽-02",
        "무선트래픽-02",
    ]
    assert all(p["in_bps"] and p["speed_mbps"] == 40000 for p in mon["ports"])
    wired = [p for p in mon["ports"] if p["group"] == "wired"]
    assert mon["totals"]["wired"]["in_bps"] == sum(p["in_bps"] for p in wired)
    trend = (await api.get(f"{V1}/traffic/monitored/trend", headers=h)).json()["data"]
    assert len(trend["series"]) == 4 and all(s["points"] for s in trend["series"])
    first = mon["ports"][0]
    ports = (await api.get(f"{V1}/switches/{first['serial']}/ports", headers=h)).json()["data"]
    assert any(p["port_name"] == "1/3/11" and p["is_uplink"] for p in ports)
    series = (
        await api.get(f"{V1}/switches/{first['serial']}/ports/1/3/11/traffic", headers=h)
    ).json()["data"]["series"]
    assert len(series) >= 1


async def test_status_map(api, login) -> None:  # type: ignore[no-untyped-def]
    r = await api.get(f"{V1}/devices/status-map", headers=await login())
    data = r.json()["data"]
    assert len(data) == 834 and r.json()["meta"]["total"] == 834
    assert {d["status"] for d in data} <= {"up", "down", "unknown"}
    assert any(d["device_class"] == "gateway-ubt" for d in data)


async def test_applications_top(api, login) -> None:  # type: ignore[no-untyped-def]
    h = await login()
    d = (await api.get(f"{V1}/applications/top?limit=5", headers=h)).json()["data"]
    assert len(d["items"]) == 6 and d["items"][-1]["app_name"] == "Others"
    assert abs(sum(i["share_pct"] for i in d["items"]) - 100) < 1
    assert d["items"][0]["health"] in ("good", "fair", "poor")
    assert d["items"][0]["total_bytes"] >= d["items"][1]["total_bytes"]
    app = d["items"][0]["app_name"]
    trend = (await api.get(f"{V1}/applications/trend", params={"app_name": app}, headers=h)).json()[
        "data"
    ]
    assert trend["series"]


async def test_alerts_feed_filter_and_cursor(api, login) -> None:  # type: ignore[no-untyped-def]
    h = await login()
    r = await api.get(f"{V1}/alerts?status=all&limit=5", headers=h)
    body = r.json()
    assert len(body["data"]) == 5 and body["meta"]["next_cursor"]
    page2 = (
        await api.get(
            f"{V1}/alerts?status=all&limit=5&cursor={body['meta']['next_cursor']}", headers=h
        )
    ).json()["data"]
    assert {a["id"] for a in body["data"]}.isdisjoint({a["id"] for a in page2})
    assert page2[0]["raised_at"] <= body["data"][-1]["raised_at"]
    minor = (await api.get(f"{V1}/alerts?severity=minor,warning&status=all", headers=h)).json()[
        "data"
    ]
    assert minor and all(a["severity"] in ("minor", "warning") for a in minor)
    summary = (await api.get(f"{V1}/alerts/summary", headers=h)).json()["data"]
    assert summary["last_24h_raised"] > 0


async def test_poller_status(api, login) -> None:  # type: ignore[no-untyped-def]
    d = (await api.get(f"{V1}/system/poller-status", headers=await login())).json()["data"]
    assert d["mode"] == "mock"
    jobs = {j["job_name"]: j for j in d["jobs"]}
    assert jobs["poll_devices"]["last_status"] == "success"
    assert jobs["poll_devices"]["stale"] is False
    assert d["api_usage"]["calls_last_hour"] > 0
    assert d["api_usage"]["quota_limit"] is not None


async def test_role_override_admin_only(api, login) -> None:  # type: ignore[no-untyped-def]
    admin = await login()
    r = await api.post(
        f"{V1}/users", headers=admin, json={"username": "viewer1", "password": "viewer-password-1"}
    )
    assert r.status_code == 201 and r.json()["data"]["role"] == "viewer"
    viewer = await login("viewer1", "viewer-password-1")
    dev = (await api.get(f"{V1}/devices?q=-ACC-02&device_type=switch", headers=admin)).json()[
        "data"
    ][0]
    url = f"{V1}/devices/{dev['serial']}/role"
    assert (await api.put(url, headers=viewer, json={"switch_role": "core"})).status_code == 403
    assert (await api.get(f"{V1}/users", headers=viewer)).status_code == 403
    r = await api.put(url, headers=admin, json={"switch_role": "core"})
    assert r.json()["data"]["device_class"] == "switch-core"
    assert r.json()["data"]["role_source"] == "manual"
    r = await api.put(url, headers=admin, json={"reset_to_auto": True})
    assert r.json()["data"]["device_class"] == "switch-access"


async def test_user_management_guards(api, login) -> None:  # type: ignore[no-untyped-def]
    admin = await login()
    users = (await api.get(f"{V1}/users", headers=admin)).json()["data"]
    me = next(u for u in users if u["username"] == "admin")
    assert (await api.delete(f"{V1}/users/{me['id']}", headers=admin)).status_code == 400
    r = await api.patch(f"{V1}/users/{me['id']}", headers=admin, json={"role": "viewer"})
    assert r.status_code == 400  # last admin
    r = await api.post(
        f"{V1}/users", headers=admin, json={"username": "short", "password": "tooshort"}
    )
    assert r.status_code == 422
    r = await api.post(
        f"{V1}/users", headers=admin, json={"username": "viewer1", "password": "viewer-password-1"}
    )
    assert r.status_code in (201, 409)
