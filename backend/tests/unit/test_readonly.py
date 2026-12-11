"""The read-only guarantee towards HPE Central. Do not delete or skip (CLAUDE.md §2.1)."""

from __future__ import annotations

import httpx
import pytest

from app.central.client import CentralClient
from app.central.errors import ReadOnlyViolationError
from app.central.readonly import ReadOnlyTransport
from app.core.config import Settings

TOKEN_URL = "https://sso.common.cloud.hpe.com/as/token.oauth2"
API = "https://us4.api.central.arubanetworks.com"


class Recorder(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.sent: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def guarded() -> tuple[httpx.AsyncClient, Recorder]:
    rec = Recorder()
    return httpx.AsyncClient(transport=ReadOnlyTransport(rec, TOKEN_URL)), rec


async def test_get_is_allowed(guarded: tuple[httpx.AsyncClient, Recorder]) -> None:
    client, rec = guarded
    r = await client.get(f"{API}/network-monitoring/v1/switches")
    assert r.status_code == 200
    assert len(rec.sent) == 1


async def test_token_post_is_the_only_allowed_write(
    guarded: tuple[httpx.AsyncClient, Recorder],
) -> None:
    client, rec = guarded
    r = await client.post(TOKEN_URL, data={"grant_type": "client_credentials"})
    assert r.status_code == 200
    assert rec.sent[0].method == "POST"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
async def test_write_methods_are_blocked_before_sending(
    guarded: tuple[httpx.AsyncClient, Recorder], method: str
) -> None:
    client, rec = guarded
    with pytest.raises(ReadOnlyViolationError):
        await client.request(method, f"{API}/network-config/v1/devices/ABC/reboot")
    assert rec.sent == [], "blocked request must never reach the network"


@pytest.mark.parametrize(
    "url",
    [
        "https://sso.common.cloud.hpe.com/as/other",  # same host, other path
        "https://evil.example.com/as/token.oauth2",  # same path, other host
        "http://sso.common.cloud.hpe.com/as/token.oauth2",  # downgrade to http
        f"{API}/as/token.oauth2",
    ],
)
async def test_post_to_anything_but_token_url_is_blocked(
    guarded: tuple[httpx.AsyncClient, Recorder], url: str
) -> None:
    client, rec = guarded
    with pytest.raises(ReadOnlyViolationError):
        await client.post(url, data={"x": "y"})
    assert rec.sent == []


def test_central_client_exposes_no_write_methods() -> None:
    client = CentralClient(Settings(), transport=Recorder())
    for name in ("post", "put", "patch", "delete", "request", "send"):
        assert not hasattr(client, name), f"CentralClient must not expose {name}()"


async def test_central_client_internal_http_is_guarded() -> None:
    """Even reaching into the private httpx client cannot send a write request."""
    rec = Recorder()
    client = CentralClient(Settings(), transport=rec)
    with pytest.raises(ReadOnlyViolationError):
        await client._http.put("/network-config/v1/anything", json={})
    assert rec.sent == []
    await client.aclose()
