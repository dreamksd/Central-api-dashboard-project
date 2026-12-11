"""MockCentralTransport: an in-process fake of GreenLake SSO + New Central.

Plugged in at the httpx transport layer (USE_MOCK_DATA=true), so the real CentralClient
code path - ReadOnlyTransport, token manager, rate limiter, retries, pagination - runs
unchanged. Responses mimic New Central's JSON envelopes.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.central import endpoints as ep
from app.mock.generator import SAMPLE_S, MockDevice, MockNetwork, MockSite, _iso, floor_to

_TOKEN_PREFIX = "mock-token-"
_CONN_RE = re.compile(r"clientConnectionType\s+eq\s+'(\w+)'", re.I)
_STATUS_RE = re.compile(r"status\s+eq\s+'(\w+)'", re.I)
_TS_GT_RE = re.compile(r"timestamp\s+gt\s+(\S+)", re.I)


def _route(template: str) -> re.Pattern[str]:
    return re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", template) + "$")


class MockCentralTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        network: MockNetwork,
        *,
        token_url: str,
        rate_limit_prob: float = 0.0,
        hourly_quota: int = 20000,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        seed: int = 0,
    ) -> None:
        self.net = network
        self._token_url = httpx.URL(token_url)
        self._rate_limit_prob = rate_limit_prob
        self._quota = hourly_quota
        self._now = now
        self._rng = random.Random(seed)
        self._issued = 0
        self._calls_by_hour: dict[int, int] = {}
        self.requests: list[httpx.Request] = []  # for tests
        self._routes: list[tuple[re.Pattern[str], Callable[..., httpx.Response]]] = [
            (_route(ep.SWITCHES.path), self._switches),
            (_route(ep.ACCESS_POINTS.path), self._aps),
            (_route(ep.GATEWAYS.path), self._gateways),
            (_route(ep.SITES_HEALTH.path), self._sites_health),
            (_route(ep.CLIENTS.path), self._clients),
            (_route(ep.SWITCH_INTERFACES.path), self._interfaces),
            (_route(ep.SWITCH_INTERFACE_TRENDS.path), self._interface_trends),
            (_route(ep.APPLICATIONS.path), self._applications),
            (_route(ep.ALERTS.path), self._alerts),
        ]

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == self._token_url.host and request.url.path == self._token_url.path:
            return self._token(request)
        if request.method != "GET":
            return _json(405, {"message": "Method not allowed"})
        auth = request.headers.get("authorization", "")
        if not auth.startswith(f"Bearer {_TOKEN_PREFIX}"):
            return _json(401, {"message": "Unauthorized"})
        hour = int(self._now().timestamp()) // 3600
        used = self._calls_by_hour.get(hour, 0) + 1
        self._calls_by_hour = {hour: used}
        quota_headers = {
            "X-RateLimit-Limit": str(self._quota),
            "X-RateLimit-Remaining": str(max(0, self._quota - used)),
            "X-RateLimit-Reset": _iso(datetime.fromtimestamp((hour + 1) * 3600, UTC)),
        }
        if self._rate_limit_prob and self._rng.random() < self._rate_limit_prob:
            return _json(
                429, {"message": "API Rate Limit Exceeded"}, {**quota_headers, "Retry-After": "1"}
            )
        for pattern, handler in self._routes:
            m = pattern.match(request.url.path)
            if m:
                resp = handler(request, **m.groupdict())
                resp.headers.update(quota_headers)
                return resp
        return _json(404, {"message": f"No mock for {request.url.path}"})

    # ------------------------------------------------------------- auth
    def _token(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return _json(405, {"error": "method_not_allowed"})
        form = dict(httpx.QueryParams(request.content.decode()))
        if form.get("grant_type") != "client_credentials" or not form.get("client_id"):
            return _json(400, {"error": "invalid_request"})
        self._issued += 1
        return _json(
            200,
            {
                "access_token": f"{_TOKEN_PREFIX}{self._issued}",
                "token_type": "Bearer",
                "expires_in": 7199,
            },
        )

    # ------------------------------------------------------------- inventory
    def _device_common(self, d: MockDevice, now: datetime) -> dict[str, Any]:
        down = self.net.is_down(d, now)
        return {
            "id": d.serial,
            "serialNumber": d.serial,
            "macAddress": d.mac,
            "deviceName": d.name,
            "model": d.model,
            "firmwareVersion": d.firmware,
            "siteId": d.site.id,
            "siteName": d.site.name,
            "uptimeInMillis": None
            if down
            else int((now.timestamp() % (200 * 86400) + d.boot_epoch) * 1000),
            "lastSeenAt": _iso(now - timedelta(minutes=25 if down else 1)),
        }

    def _list(
        self, request: httpx.Request, items: list[dict[str, Any]], paging: ep.Paging
    ) -> httpx.Response:
        params = request.url.params
        limit = int(params.get("limit", "100"))
        if paging is ep.Paging.OFFSET:
            start = int(params.get("offset", "0"))
        else:
            start = int(params.get("next") or 0)
        page = items[start : start + limit]
        body: dict[str, Any] = {"items": page, "count": len(page), "total": len(items)}
        more = start + limit < len(items)
        if paging is ep.Paging.OFFSET:
            body["offset"] = start + limit if more else None
        else:
            body["next"] = str(start + limit) if more else None
        return _json(200, body)

    def _switches(self, request: httpx.Request) -> httpx.Response:
        now = self._now()
        items = []
        for d in self.net.devices:
            if d.device_type != "SWITCH":
                continue
            items.append(
                {
                    **self._device_common(d, now),
                    "status": "OFFLINE" if self.net.is_down(d, now) else "ONLINE",
                    "ipv4": d.ip,
                    "deployment": "Standalone",
                    "type": "network-monitoring/switch",
                }
            )
        return self._list(request, items, ep.Paging.CURSOR)

    def _aps(self, request: httpx.Request) -> httpx.Response:
        now = self._now()
        items = []
        for d in self.net.devices:
            if d.device_type != "ACCESS_POINT":
                continue
            items.append(
                {
                    **self._device_common(d, now),
                    "status": "OFFLINE" if self.net.is_down(d, now) else "ONLINE",
                    "ipv4": d.ip,
                    "deployment": "Campus",
                    "clusterName": "WLC-CLUSTER",
                    "clientCount": self.net.ap_clients(d, now),
                    "buildingId": d.building,
                    "floorId": d.floor,
                    "type": "network-monitoring/access-point-monitoring",
                }
            )
        return self._list(request, items, ep.Paging.CURSOR)

    def _gateways(self, request: httpx.Request) -> httpx.Response:
        now = self._now()
        items = []
        for d in self.net.devices:
            if d.device_type != "GATEWAY":
                continue
            items.append(
                {
                    **self._device_common(d, now),
                    # The gateways schema uses "Online"/"Offline" (differs from other endpoints).
                    "status": "Offline" if self.net.is_down(d, now) else "Online",
                    "ipAddress": d.ip,
                    "mode": "Cluster",
                    "clusterName": "UBT-CLUSTER" if d.role == "ubt" else "WLC-CLUSTER",
                    "deviceFunction": "Mobility Controller",
                    "role": "Member",
                    "type": "network-monitoring/gateway",
                }
            )
        return self._list(request, items, ep.Paging.CURSOR)

    def _sites_health(self, request: httpx.Request) -> httpx.Response:
        now = self._now()
        items = []
        for s in self.net.sites:
            devs = [d for d in self.net.devices if d.site is s]
            down = sum(1 for d in devs if self.net.is_down(d, now))
            items.append(
                {
                    "id": s.id,
                    "type": "network-monitoring/site-health",
                    "siteName": s.name,
                    "address": {"city": s.city, "country": "South Korea"},
                    "devices": {"count": len(devs)},
                    "clients": {"count": self.net.site_clients(s, "wireless", now)},
                    "health": {
                        "groups": [
                            {"name": "Poor", "value": down},
                            {"name": "Good", "value": len(devs) - down},
                        ]
                    },
                }
            )
        return self._list(request, items, ep.Paging.OFFSET)

    # ------------------------------------------------------------- clients
    def _site_param(self, request: httpx.Request) -> MockSite | None:
        sid = request.url.params.get("site-id")
        return next((s for s in self.net.sites if s.id == sid), None)

    def _clients(self, request: httpx.Request) -> httpx.Response:
        now = self._now()
        filt = request.url.params.get("filter", "")
        m = _CONN_RE.search(filt)
        kinds = [m.group(1).lower()] if m else ["wired", "wireless"]
        site = self._site_param(request)
        sites = [site] if site else self.net.sites
        total = sum(
            self.net.site_clients(s, k, now)
            for s in sites
            for k in kinds
            if k in ("wired", "wireless")
        )
        limit = int(request.url.params.get("limit", "100"))
        start = int(request.url.params.get("next") or 0)
        n = max(0, min(limit, total - start))
        items = [
            {
                "clientName": f"client-{start + i}",
                "status": "Connected",
                "clientConnectionType": kinds[0].capitalize(),
                "macAddress": f"02:00:00:00:{i:04x}",
            }
            for i in range(n)
        ]
        nxt = str(start + n) if start + n < total else None
        return _json(200, {"items": items, "count": n, "total": total, "next": nxt})

    # ------------------------------------------------------------- ports
    def _switch(self, serial: str) -> MockDevice | None:
        d = self.net.by_serial.get(serial)
        return d if d and d.device_type == "SWITCH" else None

    def _interfaces(self, request: httpx.Request, serial: str) -> httpx.Response:
        d = self._switch(serial)
        if d is None:
            return _json(404, {"message": "Switch not found"})
        return self._list(request, self.net.ports(d, self._now()), ep.Paging.OFFSET)

    def _interface_trends(self, request: httpx.Request, serial: str) -> httpx.Response:
        d = self._switch(serial)
        if d is None:
            return _json(404, {"message": "Switch not found"})
        now = self._now()
        m = _TS_GT_RE.search(request.url.params.get("filter", ""))
        start = (
            datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
            if m
            else now - timedelta(hours=3)
        )
        uplink_only = request.url.params.get("uplink", "").lower() == "true"
        iface = request.url.params.get("interface-id")
        ports = [
            p
            for p in self.net.ports(d, now)
            if (p["uplink"] or not uplink_only) and (not iface or iface in (p["id"], p["name"]))
        ]
        items = []
        for p in ports:
            samples = []
            t = floor_to(start, SAMPLE_S) + timedelta(seconds=SAMPLE_S)
            while t <= now:
                rx_bps, tx_bps = self.net.uplink_bps(d, p, t)
                samples.append(
                    {
                        "timestamp": _iso(t),
                        "data": [rx_bps * SAMPLE_S // 8, tx_bps * SAMPLE_S // 8, 0],
                    }
                )
                t += timedelta(seconds=SAMPLE_S)
            items.append(
                {
                    "id": f"{d.serial}-{p['name']}-trend",
                    "type": "network-monitoring/trend",
                    "metric": "SwitchNetworkInterfaceTrends",
                    "interfaceId": p["name"],
                    "uplink": p["uplink"],
                    "keys": ["rxBytes", "txBytes", "errors"],
                    "samples": samples,
                    "units": "bytes",
                }
            )
        return _json(200, {"items": items, "count": len(items)})

    # ------------------------------------------------------------- apps
    def _applications(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        site = self._site_param(request)
        if site is None or "start-at" not in params or "end-at" not in params:
            return _json(400, {"message": "site-id, start-at and end-at are required"})
        start = datetime.fromisoformat(params["start-at"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(params["end-at"].replace("Z", "+00:00"))
        m = _CONN_RE.search(params.get("filter", ""))
        items = self.net.applications(site, m.group(1).lower() if m else None, start, end)
        return self._list(request, items, ep.Paging.CURSOR)

    # ------------------------------------------------------------- alerts
    def _alerts(self, request: httpx.Request) -> httpx.Response:
        alerts = self.net.alerts(self._now())
        m = _STATUS_RE.search(request.url.params.get("filter", ""))
        if m:
            alerts = [a for a in alerts if str(a["status"]).lower() == m.group(1).lower()]
        return self._list(request, alerts, ep.Paging.CURSOR)


def _json(
    status: int, body: dict[str, Any], headers: dict[str, str] | None = None
) -> httpx.Response:
    return httpx.Response(
        status,
        content=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
