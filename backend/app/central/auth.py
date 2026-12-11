"""OAuth2 client_credentials token manager for HPE GreenLake SSO.

New Central tokens live ~2h (expires_in=7199) and there is no refresh token: we simply
request a new one `TOKEN_REFRESH_MARGIN_S` before expiry, or immediately after a 401.
Tokens are kept in memory only.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

import httpx

from app.central.errors import CentralAuthError

logger = logging.getLogger(__name__)


class TokenManager:
    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        token_url: str,
        client_id: str,
        client_secret: str,
        refresh_margin_s: float = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._token_url = token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._margin = refresh_margin_s
        self._clock = clock
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()
        self.refresh_count = 0

    def _valid(self) -> bool:
        return self._token is not None and self._clock() < self._expires_at - self._margin

    async def get_token(self, *, force: bool = False, stale_token: str | None = None) -> str:
        """Return a valid token. With force=True, refresh unless another coroutine already
        replaced `stale_token` while we were waiting for the lock."""
        if not force and self._valid():
            assert self._token is not None
            return self._token
        async with self._lock:
            if force and self._token is not None and self._token != stale_token:
                return self._token
            if not force and self._valid():
                assert self._token is not None
                return self._token
            await self._fetch()
            assert self._token is not None
            return self._token

    async def _fetch(self) -> None:
        # The ONLY POST this application ever sends to HPE (allowed by ReadOnlyTransport).
        try:
            resp = await self._http.post(
                self._token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise CentralAuthError(f"Token endpoint unreachable: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise CentralAuthError(f"Token request failed with HTTP {resp.status_code}")
        try:
            body = resp.json()
            token = str(body["access_token"])
            expires_in = float(body.get("expires_in", 7199))
        except (ValueError, KeyError, TypeError) as exc:
            raise CentralAuthError("Malformed token response") from exc
        self._token = token
        self._expires_at = self._clock() + expires_in
        self.refresh_count += 1
        logger.info("Obtained HPE access token", extra={"expires_in": int(expires_in)})
