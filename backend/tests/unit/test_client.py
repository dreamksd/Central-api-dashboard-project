"""CentralClient: retries/backoff, token handling, pagination, quota headers."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from app.central import endpoints as ep
from app.central.auth import TokenManager
from app.central.client import CallStats, CentralClient, current_stats
from app.central.errors import CentralAPIError, CentralRetryExhaustedError
from app.central.ratelimit import AsyncTokenBucket
from app.central.retry import backoff_delay, parse_retry_after
from app.core.config import Settings

TOKEN_URL = "https://sso.common.cloud.hpe.com/as/token.oauth2"


class Scripted(httpx.AsyncBaseTransport):
    """Token endpoint always succeeds; API responses come from a script/handler."""

    def __init__(self, handler: Callable[[httpx.Request, int], httpx.Response]) -> None:
        self.handler = handler
        self.api_calls = 0
        self.token_calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/as/token.oauth2":
            self.token_calls += 1
            return httpx.Response(
                200, json={"access_token": f"t{self.token_calls}", "expires_in": 7199}
            )
        self.api_calls += 1
        return self.handler(request, self.api_calls)


def make_client(
    handler: Callable[[httpx.Request, int], httpx.Response], **overrides: object
) -> tuple[CentralClient, Scripted, list[float]]:
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    settings = Settings(central_max_rps=10000, central_max_retries=3, **overrides)  # type: ignore[arg-type]
    transport = Scripted(handler)
    client = CentralClient(settings, transport=transport, sleep=fake_sleep, rng=lambda: 1.0)
    return client, transport, sleeps


async def test_retries_429_honouring_retry_after() -> None:
    def handler(_: httpx.Request, n: int) -> httpx.Response:
        if n < 3:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"ok": 1})

    client, t, sleeps = make_client(handler)
    stats = CallStats()
    token = current_stats.set(stats)
    try:
        assert await client.get("/x") == {"ok": 1}
    finally:
        current_stats.reset(token)
    assert t.api_calls == 3
    assert sleeps == [7.0, 7.0]
    assert (stats.api_calls, stats.rate_limited, stats.retries) == (3, 2, 2)


async def test_exponential_backoff_on_5xx_then_gives_up() -> None:
    client, t, sleeps = make_client(lambda _r, _n: httpx.Response(503))
    with pytest.raises(CentralRetryExhaustedError):
        await client.get("/x")
    assert t.api_calls == 4  # 1 + 3 retries
    assert sleeps == [1.0, 2.0, 4.0]  # base * 2**attempt with rng=1.0


async def test_non_retryable_4xx_raises_immediately() -> None:
    client, t, sleeps = make_client(lambda _r, _n: httpx.Response(404, text="nope"))
    with pytest.raises(CentralAPIError) as exc:
        await client.get("/x")
    assert exc.value.status_code == 404
    assert t.api_calls == 1 and sleeps == []


async def test_401_forces_one_token_refresh() -> None:
    def handler(r: httpx.Request, _n: int) -> httpx.Response:
        if r.headers["authorization"] == "Bearer t1":
            return httpx.Response(401)
        return httpx.Response(200, json={"ok": 1})

    client, t, _ = make_client(handler)
    assert await client.get("/x") == {"ok": 1}
    assert t.token_calls == 2


async def test_persistent_401_is_not_retried_forever() -> None:
    client, t, _ = make_client(lambda _r, _n: httpx.Response(401))
    with pytest.raises(CentralAPIError):
        await client.get("/x")
    assert t.token_calls == 2 and t.api_calls == 2


async def test_cursor_pagination_follows_next_until_null() -> None:
    def handler(r: httpx.Request, _n: int) -> httpx.Response:
        cur = int(r.url.params.get("next") or 0)
        assert r.url.params["limit"] == "2"
        items = [{"i": i} for i in range(cur, min(cur + 2, 5))]
        nxt = str(cur + 2) if cur + 2 < 5 else None
        return httpx.Response(200, json={"items": items, "count": len(items), "next": nxt})

    client, t, _ = make_client(handler)
    got = [i["i"] async for i in client.paginate(ep.SWITCHES, page_size=2)]
    assert got == [0, 1, 2, 3, 4]
    assert t.api_calls == 3


async def test_offset_pagination_stops_on_short_page() -> None:
    def handler(r: httpx.Request, _n: int) -> httpx.Response:
        off = int(r.url.params["offset"])
        items = [{"i": i} for i in range(off, min(off + 3, 7))]
        return httpx.Response(200, json={"items": items, "count": len(items)})

    client, t, _ = make_client(handler)
    got = [
        i["i"]
        async for i in client.paginate(
            ep.SWITCH_INTERFACES, page_size=3, path_params={"serial": "S1"}
        )
    ]
    assert got == list(range(7))
    assert t.api_calls == 3


async def test_repeated_cursor_does_not_loop_forever() -> None:
    client, t, _ = make_client(
        lambda _r, _n: httpx.Response(200, json={"items": [{"a": 1}], "next": "same"})
    )
    got = [i async for i in client.paginate(ep.SWITCHES)]
    assert len(got) == 2 and t.api_calls == 2


async def test_page_size_is_capped_by_endpoint_max() -> None:
    seen: list[str] = []

    def handler(r: httpx.Request, _n: int) -> httpx.Response:
        seen.append(r.url.params["limit"])
        return httpx.Response(200, json={"items": []})

    client, _, _ = make_client(handler)
    _ = [i async for i in client.paginate(ep.ALERTS, page_size=1000)]
    assert seen == ["100"]


async def test_quota_headers_are_tracked() -> None:
    client, _, _ = make_client(
        lambda _r, _n: httpx.Response(
            200, json={}, headers={"X-RateLimit-Limit": "1000", "X-RateLimit-Remaining": "100"}
        )
    )
    await client.get("/x")
    assert client.quota.limit == 1000 and client.quota.remaining == 100
    assert client.quota.remaining_pct() == 10.0


async def test_token_is_refreshed_before_expiry_margin() -> None:
    now = [0.0]
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"access_token": f"tok{len(calls)}", "expires_in": 1000})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tm = TokenManager(
        http,
        token_url=TOKEN_URL,
        client_id="a",
        client_secret="b",
        refresh_margin_s=300,
        clock=lambda: now[0],
    )
    assert await tm.get_token() == "tok1"
    now[0] = 699
    assert await tm.get_token() == "tok1"
    now[0] = 701  # inside the 300s margin before expiry at 1000
    assert await tm.get_token() == "tok2"


def test_backoff_and_retry_after_parsing() -> None:
    assert backoff_delay(0, 1, 60, lambda: 1.0) == 1
    assert backoff_delay(10, 1, 60, lambda: 1.0) == 60
    assert backoff_delay(3, 1, 60, lambda: 0.5) == 4
    assert parse_retry_after("12") == 12
    assert parse_retry_after("garbage") is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0


async def test_token_bucket_limits_rate() -> None:
    t = [0.0]

    async def sleep(s: float) -> None:
        t[0] += s

    bucket = AsyncTokenBucket(5, capacity=5, clock=lambda: t[0], sleep=sleep)
    for _ in range(15):
        await bucket.acquire()
    assert t[0] == pytest.approx(2.0, abs=0.01)  # 5 burst + 10 at 5/s
