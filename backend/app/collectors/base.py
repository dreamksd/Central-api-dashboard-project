"""Shared collector plumbing."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.central.client import CentralClient
from app.collectors.classification import DeviceClassifier
from app.core.config import Settings

T = TypeVar("T")
R = TypeVar("R")


class PartialFailure(Exception):
    """Some sub-requests failed; data that was collected has been stored."""

    def __init__(self, processed: int, message: str) -> None:
        self.processed = processed
        super().__init__(message)


@dataclass
class CollectorContext:
    settings: Settings
    client: CentralClient
    sessionmaker: async_sessionmaker[AsyncSession]
    classifier: DeviceClassifier
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    # Learned at runtime: does /applications accept a clientConnectionType filter?
    app_split_supported: bool | None = None


def bucket(t: datetime, seconds: int) -> datetime:
    """Align a timestamp to the start of its polling interval (idempotent re-polls)."""
    epoch = int(t.timestamp())
    return datetime.fromtimestamp(epoch - epoch % max(1, seconds), UTC)


def chunks(rows: Sequence[T], size: int = 500) -> Iterable[Sequence[T]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


async def gather_limited(
    items: Iterable[T], fn: Callable[[T], Awaitable[R]], limit: int
) -> list[R | BaseException]:
    """Run fn over items with bounded concurrency; exceptions are returned, not raised."""
    sem = asyncio.Semaphore(max(1, limit))

    async def run(item: T) -> R:
        async with sem:
            return await fn(item)

    return await asyncio.gather(*(run(i) for i in items), return_exceptions=True)


def iso_z(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def errors_of(results: Sequence[Any]) -> list[BaseException]:
    return [r for r in results if isinstance(r, BaseException)]
