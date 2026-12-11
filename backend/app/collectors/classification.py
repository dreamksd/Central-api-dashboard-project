"""Device role / location classification from device names.

Naming convention (customer standard, configurable via env regex):
  Core switch        *-CORE            e.g. HQ-CORE-1
  Aggregation switch <BLDG>-AGG-<n>    e.g. HQA-AGG-01
  Access switch      <BLDG>-ACC-<n>    e.g. HQA-ACC-12
  AP                 <BLDG>-<FLOOR>-AP-<n>  e.g. HQA-3F-AP-07
  Wired (UBT) GW     UBT-<n>
  Wireless GW        WLC-<n>
Named group `building` (and `floor` for APs) is extracted when present.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import Settings


@dataclass(frozen=True)
class Classification:
    switch_role: str | None = None  # core | aggregation | access
    gateway_role: str | None = None  # ubt | wireless | unknown
    building: str | None = None
    floor: str | None = None


class DeviceClassifier:
    def __init__(self, settings: Settings) -> None:
        self._switch_rules = [
            ("core", re.compile(settings.switch_core_regex)),
            ("aggregation", re.compile(settings.switch_agg_regex)),
            ("access", re.compile(settings.switch_access_regex)),
        ]
        self._ap_rule = re.compile(settings.ap_name_regex)
        self._gw_rules = [
            ("ubt", re.compile(settings.gateway_ubt_regex)),
            ("wireless", re.compile(settings.gateway_wireless_regex)),
        ]

    @staticmethod
    def _group(m: re.Match[str], name: str) -> str | None:
        value = m.groupdict().get(name)
        return value.upper() if value else None

    def classify(self, device_type: str, name: str) -> Classification:
        name = (name or "").strip()
        if device_type == "switch":
            for role, rx in self._switch_rules:
                m = rx.search(name)
                if m:
                    return Classification(switch_role=role, building=self._group(m, "building"))
            # Unknown naming: treat as access (most common) - can be overridden manually.
            return Classification(switch_role="access")
        if device_type == "gateway":
            for role, rx in self._gw_rules:
                if rx.search(name):
                    return Classification(gateway_role=role)
            return Classification(gateway_role="unknown")
        if device_type == "ap":
            m = self._ap_rule.search(name)
            if m:
                return Classification(
                    building=self._group(m, "building"), floor=self._group(m, "floor")
                )
        return Classification()


def device_class(device_type: str, switch_role: str | None, gateway_role: str | None) -> str:
    """Derived dashboard class: switch-core | ... | ap | gateway-ubt | gateway-wireless..."""
    if device_type == "switch":
        return f"switch-{switch_role or 'access'}"
    if device_type == "gateway":
        return f"gateway-{gateway_role or 'unknown'}"
    return "ap"


DEVICE_CLASSES = (
    "switch-core",
    "switch-aggregation",
    "switch-access",
    "ap",
    "gateway-ubt",
    "gateway-wireless",
    "gateway-unknown",
)

# Lower = more impact (used to order the outage highlight list).
IMPACT_RANK = {
    "switch-core": 0,
    "switch-aggregation": 1,
    "gateway-ubt": 2,
    "gateway-wireless": 2,
    "gateway-unknown": 2,
    "switch-access": 3,
    "ap": 4,
}
