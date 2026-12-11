"""Retry policy helpers: exponential backoff with full jitter, Retry-After parsing."""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def backoff_delay(
    attempt: int, base: float, cap: float, rng: Callable[[], float] = random.random
) -> float:
    """Full jitter: uniform(0, min(cap, base * 2**attempt)). `attempt` starts at 0."""
    return min(cap, base * (2**attempt)) * rng()


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Retry-After may be delta-seconds or an HTTP-date. Returns seconds (>= 0) or None."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - (now or datetime.now(UTC))).total_seconds())
