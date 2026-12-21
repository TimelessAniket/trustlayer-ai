from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AgentAPIKeyCreateRequest(BaseModel):
    """Request payload for creating a scoped agent ingestion API key."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    expires_at: datetime | None = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("API key name must not be empty or whitespace.")
        return cleaned

    @field_validator("expires_at")
    @classmethod
    def _validate_expires_at(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("expires_at must be a timezone-aware ISO 8601 timestamp.")
        return value


class AgentAPIKeyResponse(BaseModel):
    """Safe API-key metadata (never exposes raw keys or HMAC hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    agent_id: uuid.UUID
    name: str
    key_prefix: str
    pepper_version: int
    created_by_user_id: uuid.UUID | None
    expires_at: datetime | None
    revoked_at: datetime | None
    revoked_by_user_id: uuid.UUID | None
    last_used_at: datetime | None
    created_at: datetime


class AgentAPIKeyCreateResponse(AgentAPIKeyResponse):
    """One-time response returned only when an API key is created."""

    api_key: str = Field(
        description="Plaintext API key returned once at creation; store securely.",
    )
