"""FastAPI application (dashboard API). This process never calls HPE Central."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.errors import install_error_handlers
from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.security import check_jwt_secret
from app.db.session import dispose_engine, get_sessionmaker
from app.services.auth import seed_admin


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.log_level)
    check_jwt_secret(settings)
    async with get_sessionmaker()() as session:
        await seed_admin(session, settings)
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = settings.enable_api_docs
    app = FastAPI(
        title="Central API Dashboard",
        version=__version__,
        description="Read-only NOC dashboard API backed by data polled from HPE New Central.",
        lifespan=lifespan,
        docs_url="/api/v1/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json" if docs else None,
    )
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
    install_error_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
