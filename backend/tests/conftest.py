"""Test configuration.

Unit tests need nothing external. Integration tests (marked `integration`) need PostgreSQL:
  * CI: set TEST_DATABASE_URL (postgresql://user:pass@host:5432/db)
  * local without Docker: `pip install -e .[localdb]` -> an embedded PostgreSQL is started
If neither is available, integration tests are skipped.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

# Must be set before app settings are first read.
os.environ.update(
    {
        "APP_ENV": "test",
        "USE_MOCK_DATA": "true",
        "JWT_SECRET": "test-secret-" + "x" * 40,
        "ADMIN_USERNAME": "admin",
        "ADMIN_PASSWORD": "admin-password-123",
        "COOKIE_SECURE": "false",
        "CENTRAL_MAX_RPS": "10000",
        "MOCK_RATE_LIMIT_PROB": "0",
        "LOG_LEVEL": "WARNING",
        "CORS_ORIGINS": "",
    }
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _start_embedded_pg() -> str | None:
    try:
        import pgserver  # type: ignore[import-not-found]
    except ImportError:
        return None
    data_dir = Path(tempfile.gettempdir()) / "central-dashboard-test-pg"
    srv = pgserver.get_server(str(data_dir), cleanup_mode="stop")
    srv.psql("DROP DATABASE IF EXISTS cd_test;")
    srv.psql("CREATE DATABASE cd_test;")
    return f"postgresql://postgres@/cd_test?host={data_dir}"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL") or _start_embedded_pg()
    if not url:
        pytest.skip("No PostgreSQL available (set TEST_DATABASE_URL or install .[localdb])")
    os.environ["DATABASE_URL"] = url
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield url


@pytest.fixture(scope="session")
def migrated_db(database_url: str) -> str:
    """Fresh schema via the real Alembic migrations (also tests the migration itself)."""
    import asyncio

    from alembic.config import Config
    from sqlalchemy.ext.asyncio import create_async_engine

    from alembic import command
    from app.core.config import get_settings

    url = get_settings().sqlalchemy_url

    async def reset() -> None:
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            from sqlalchemy import text

            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset())
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["sqlalchemy_url"] = url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    return url


class Clock:
    def __init__(self) -> None:
        self.value: datetime | None = None

    def __call__(self) -> datetime:
        return self.value or datetime.now(UTC)


@pytest.fixture(scope="session")
def clock() -> Clock:
    return Clock()


@pytest.fixture(scope="session")
async def ctx(migrated_db: str, clock: Clock) -> AsyncIterator[object]:
    from app.central.client import CentralClient
    from app.collectors.base import CollectorContext
    from app.collectors.classification import DeviceClassifier
    from app.core.config import get_settings
    from app.db.session import dispose_engine, get_sessionmaker
    from app.mock.generator import MockNetwork
    from app.mock.transport import MockCentralTransport

    settings = get_settings()

    async def no_sleep(_: float) -> None:
        return None

    transport = MockCentralTransport(
        MockNetwork(seed=settings.mock_seed), token_url=settings.hpe_token_url, now=clock
    )
    client = CentralClient(settings, transport=transport, sleep=no_sleep)
    context = CollectorContext(
        settings=settings,
        client=client,
        sessionmaker=get_sessionmaker(),
        classifier=DeviceClassifier(settings),
        now=clock,
    )
    yield context
    await client.aclose()
    await dispose_engine()


@pytest.fixture(scope="session")
async def seeded(ctx: object) -> object:
    """Run every collector once against the mock Central, then seed the admin."""
    from app.core.config import get_settings
    from app.scheduler.runner import JOBS, run_job
    from app.services.auth import seed_admin

    for name in (
        "poll_sites",
        "poll_devices",
        "poll_alerts",
        "poll_clients",
        "poll_all_ports",
        "poll_key_ports",
        "poll_apps",
    ):
        status = await run_job(ctx, JOBS[name])  # type: ignore[arg-type]
        assert status == "success", name
    async with ctx.sessionmaker() as s:  # type: ignore[attr-defined]
        await seed_admin(s, get_settings())
    return ctx


@pytest.fixture
async def api(seeded: object) -> AsyncIterator[object]:
    import httpx

    from app.main import create_app

    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def login(api: object) -> Callable[..., object]:
    async def _login(username: str = "admin", password: str = "admin-password-123") -> dict:
        r = await api.post(
            "/api/v1/auth/login",  # type: ignore[attr-defined]
            json={"username": username, "password": password},
        )
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}

    return _login
