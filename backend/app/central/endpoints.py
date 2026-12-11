"""Single source of truth for HPE New Central API paths.

Verified against https://developer.arubanetworks.com/new-central/ reference (2026-12):
  * monitoring lists use `limit` + `next` cursor, envelope {items, count, total, next}
  * sites-health and switch interfaces use `limit` + `offset`
  * alerts max limit is 100
Only GET endpoints may ever be listed here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Paging(Enum):
    CURSOR = "cursor"  # limit + next
    OFFSET = "offset"  # limit + offset
    NONE = "none"


@dataclass(frozen=True)
class Endpoint:
    name: str
    path: str  # may contain {placeholders}
    paging: Paging
    max_limit: int = 1000

    def format(self, **path_params: str) -> str:
        return self.path.format(**path_params)


SWITCHES = Endpoint("switches", "/network-monitoring/v1/switches", Paging.CURSOR)
ACCESS_POINTS = Endpoint("aps", "/network-monitoring/v1/aps", Paging.CURSOR)
GATEWAYS = Endpoint("gateways", "/network-monitoring/v1/gateways", Paging.CURSOR)
SITES_HEALTH = Endpoint("sites_health", "/network-monitoring/v1/sites-health", Paging.OFFSET)
CLIENTS = Endpoint("clients", "/network-monitoring/v1/clients", Paging.CURSOR)
SWITCH_INTERFACES = Endpoint(
    "switch_interfaces", "/network-monitoring/v1/switches/{serial}/interfaces", Paging.OFFSET
)
SWITCH_INTERFACE_TRENDS = Endpoint(
    "switch_interface_trends",
    "/network-monitoring/v1/switches/{serial}/interface-trends",
    Paging.NONE,
)
APPLICATIONS = Endpoint("applications", "/network-monitoring/v1/applications", Paging.CURSOR)
ALERTS = Endpoint("alerts", "/network-notifications/v1/alerts", Paging.CURSOR, max_limit=100)

ALL_ENDPOINTS = (
    SWITCHES,
    ACCESS_POINTS,
    GATEWAYS,
    SITES_HEALTH,
    CLIENTS,
    SWITCH_INTERFACES,
    SWITCH_INTERFACE_TRENDS,
    APPLICATIONS,
    ALERTS,
)
