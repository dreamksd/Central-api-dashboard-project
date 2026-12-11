"""Transport-level read-only guard for every request sent towards HPE.

Policy (CLAUDE.md §2.1):
  * GET            -> allowed
  * POST token URL -> allowed (OAuth2 client_credentials; the ONLY write-method exception)
  * anything else  -> ReadOnlyViolationError, raised before any byte leaves the process
"""

from __future__ import annotations

import logging

import httpx

from app.central.errors import ReadOnlyViolationError

logger = logging.getLogger(__name__)

ALLOWED_METHOD = "GET"


def _endpoint_key(url: httpx.URL) -> tuple[str, str, int | None, str]:
    port = url.port or (443 if url.scheme == "https" else 80)
    return (url.scheme.lower(), url.host.lower(), port, url.path.rstrip("/"))


class ReadOnlyTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport, token_url: str) -> None:
        self._inner = inner
        self._token_key = _endpoint_key(httpx.URL(token_url))

    def is_allowed(self, request: httpx.Request) -> bool:
        method = request.method.upper()
        if method == ALLOWED_METHOD:
            return True
        return method == "POST" and _endpoint_key(request.url) == self._token_key

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if not self.is_allowed(request):
            logger.error(
                "Blocked non-read-only request to HPE Central",
                extra={"method": request.method, "path": request.url.path},
            )
            raise ReadOnlyViolationError(
                f"Read-only policy: {request.method} {request.url.path} is not permitted"
            )
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()
