from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 100


class ErrorResponse(BaseModel):
    """Consistent error response schema for domain and server errors."""

    detail: str
    code: str


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic offset/limit pagination wrapper."""

    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=MAX_PAGE_LIMIT)
    offset: int = Field(ge=0)
