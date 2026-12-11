"""Builds the CentralClient for the configured mode (mock vs live)."""

from __future__ import annotations

import httpx

from app.central.client import CentralClient
from app.core.config import Settings


def build_central_client(settings: Settings) -> CentralClient:
    transport: httpx.AsyncBaseTransport | None = None
    if settings.use_mock_data:
        from app.mock.generator import MockNetwork
        from app.mock.transport import MockCentralTransport

        network = MockNetwork(
            seed=settings.mock_seed,
            site_count=settings.mock_site_count,
            switch_count=settings.mock_switch_count,
            gateway_count=settings.mock_gateway_count,
            ap_count=settings.mock_ap_count,
        )
        transport = MockCentralTransport(
            network,
            token_url=settings.hpe_token_url,
            rate_limit_prob=settings.mock_rate_limit_prob,
            seed=settings.mock_seed,
        )
    return CentralClient(settings, transport=transport)
