"""Read-only HPE New Central API client.

Public surface is deliberately limited to `get()` and `paginate()`.
DO NOT add post/put/patch/delete methods (CLAUDE.md §2.1).
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from app.central.auth import TokenManager
from app.central.endpoints import Endpoint, Paging
from app.central.errors import CentralAPIError, CentralRetryExhaustedError
from app.central.ratelimit import AsyncTokenBucket
from app.central.readonly import ReadOnlyTransport
from app.central.retry import RETRYABLE_STATUS, backoff_delay, parse_retry_after
from app.core.config import Settings

logger = logging.getLogger(__name__)

JSON = dict[str, Any]


@dataclass
class CallStats:
    api_calls: int = 0
    rate_limited: int = 0
    retries: int = 0


# Per-job statistics (set by the scheduler's job runner); jobs may run concurrently.
current_stats: ContextVar[CallStats | None] = ContextVar("central_call_stats", default=None)


@dataclass
class QuotaState:
    """Hourly quota as reported by X-RateLimit-* response headers."""

    limit: int | None = None
    remaining: int | None = None
    reset_at: str | None = None
    updated: datetime | None = field(default=None, repr=False)

    def remaining_pct(self) -> float | None:
        if not self.limit or self.remaining is None:
            return None
        return 100.0 * self.remaining / self.limit

    def update(self, headers: httpx.Headers) -> None:
        def pick(*names: str) -> str | None:
            for n in names:
                if n in headers:
                    return headers[n]
            return None

        limit = pick("x-ratelimit-limit", "x-rate-limit-limit")
        remaining = pick("x-ratelimit-remaining", "x-rate-limit-remaining")
        reset = pick("x-ratelimit-reset", "x-rate-limit-reset")
        try:
            if limit is not None:
                self.limit = int(limit)
            if remaining is not None:
                self.remaining = int(remaining)
        except ValueError:
            return
        if reset is not None:
            self.reset_at = reset


class CentralClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._settings = settings
        self._sleep = sleep
        self._rng = rng
        inner = transport or httpx.AsyncHTTPTransport(retries=0)
        self._http = httpx.AsyncClient(
            base_url=settings.effective_central_base_url,
            transport=ReadOnlyTransport(inner, settings.hpe_token_url),
            timeout=httpx.Timeout(settings.central_timeout_s),
            headers={"Accept": "application/json", "User-Agent": "central-dashboard/readonly"},
        )
        self._tokens = TokenManager(
            self._http,
            token_url=settings.hpe_token_url,
            client_id=settings.hpe_client_id.get_secret_value() or "mock-client",
            client_secret=settings.hpe_client_secret.get_secret_value() or "mock-secret",
            refresh_margin_s=settings.token_refresh_margin_s,
        )
        self._bucket = AsyncTokenBucket(settings.central_max_rps, sleep=sleep)
        self.quota = QuotaState()
        self.totals = CallStats()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> CentralClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ stats
    def _count(self, attr: str) -> None:
        setattr(self.totals, attr, getattr(self.totals, attr) + 1)
        stats = current_stats.get()
        if stats is not None:
            setattr(stats, attr, getattr(stats, attr) + 1)

    # ------------------------------------------------------------------ public
    async def get(self, path: str, params: dict[str, Any] | None = None) -> JSON:
        """GET a Central path with rate limiting, token handling and retries."""
        s = self._settings
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        last_status: int | None = None
        auth_retried = False
        attempt = 0
        while True:
            await self._bucket.acquire()
            token = await self._tokens.get_token()
            self._count("api_calls")
            try:
                resp = await self._http.get(
                    path, params=clean, headers={"Authorization": f"Bearer {token}"}
                )
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_status = None
                logger.warning(
                    "Central request failed", extra={"path": path, "error": type(exc).__name__}
                )
                delay = backoff_delay(
                    attempt, s.central_backoff_base_s, s.central_backoff_max_s, self._rng
                )
            else:
                self.quota.update(resp.headers)
                status = resp.status_code
                if status == 200:
                    return resp.json()  # type: ignore[no-any-return]
                if status == 401 and not auth_retried:
                    auth_retried = True
                    await self._tokens.get_token(force=True, stale_token=token)
                    continue
                if status not in RETRYABLE_STATUS:
                    raise CentralAPIError(status, str(resp.url.copy_with(query=None)), resp.text)
                last_status = status
                if status == 429:
                    self._count("rate_limited")
                retry_after = parse_retry_after(resp.headers.get("retry-after"))
                delay = (
                    min(retry_after, s.central_backoff_max_s)
                    if retry_after is not None
                    else backoff_delay(
                        attempt, s.central_backoff_base_s, s.central_backoff_max_s, self._rng
                    )
                )
                logger.warning(
                    "Central returned retryable status",
                    extra={
                        "path": path,
                        "status": status,
                        "attempt": attempt,
                        "delay_s": round(delay, 2),
                    },
                )
            if attempt >= s.central_max_retries:
                raise CentralRetryExhaustedError(path, last_status, attempt + 1)
            attempt += 1
            self._count("retries")
            await self._sleep(delay)

    async def paginate(
        self,
        endpoint: Endpoint,
        params: dict[str, Any] | None = None,
        *,
        path_params: dict[str, str] | None = None,
        page_size: int | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[JSON]:
        """Yield every item across all pages of a list endpoint."""
        path = endpoint.format(**(path_params or {}))
        limit = min(page_size or self._settings.central_page_size, endpoint.max_limit)
        page_cap = max_pages or self._settings.central_max_pages
        base = dict(params or {})

        if endpoint.paging is Paging.NONE:
            body = await self.get(path, base)
            for item in body.get("items") or []:
                yield item
            return

        cursor: str | None = None
        offset = 0
        seen_cursors: set[str] = set()
        fetched = 0
        for _page in range(page_cap):
            query = {**base, "limit": limit}
            if endpoint.paging is Paging.CURSOR and cursor:
                query["next"] = cursor
            elif endpoint.paging is Paging.OFFSET:
                query["offset"] = offset
            body = await self.get(path, query)
            items = body.get("items") or []
            for item in items:
                yield item
            fetched += len(items)
            total = body.get("total")
            if not items or (isinstance(total, int) and fetched >= total):
                return
            if endpoint.paging is Paging.CURSOR:
                nxt = body.get("next")
                if not nxt:
                    return
                nxt = str(nxt)
                if nxt in seen_cursors:
                    logger.warning("Repeated pagination cursor; stopping", extra={"path": path})
                    return
                seen_cursors.add(nxt)
                cursor = nxt
            else:
                if len(items) < limit:
                    return
                offset += len(items)
        logger.warning("Pagination hit max_pages", extra={"path": path, "max_pages": page_cap})
