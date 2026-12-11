from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Meta(BaseModel):
    model_config = ConfigDict(extra="allow")

    total: int | None = None
    page: int | None = None
    page_size: int | None = None
    generated_at: datetime | None = None
    data_as_of: datetime | None = None
    next_cursor: str | None = None


class Envelope(BaseModel, Generic[T]):
    data: T
    meta: Meta = Field(default_factory=Meta)


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class SiteRef(BaseModel):
    id: int
    name: str


class UpDown(BaseModel):
    up: int = 0
    down: int = 0
    unknown: int = 0
