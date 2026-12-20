import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.agent import AgentFramework

FRAMEWORK_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


def normalize_framework(value: str) -> str:
    """Validate and normalize an agent framework identifier."""
    cleaned = value.strip().lower()
    if not cleaned:
        raise ValueError("Framework identifier must not be empty or whitespace.")
    if not FRAMEWORK_PATTERN.match(cleaned):
        raise ValueError(
            "Framework identifier must start with a lowercase letter and contain only "
            "lowercase letters, digits, hyphens, or underscores (max 64 chars)."
        )
    return cleaned


class AgentCreate(BaseModel):
    """Request payload for registering an agent under a project.

    Do not store API keys or sensitive credentials in ``configuration``.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    framework: str = Field(default=AgentFramework.CUSTOM.value, min_length=1, max_length=64)
    configuration: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Agent name must not be empty or whitespace.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("framework")
    @classmethod
    def validate_framework(cls, value: str) -> str:
        return normalize_framework(value)


class AgentUpdate(BaseModel):
    """Request payload for partially updating mutable agent fields."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    framework: str | None = Field(default=None, min_length=1, max_length=64)
    configuration: dict[str, Any] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: object) -> object:
        if value is None:
            raise ValueError("Agent name cannot be null.")
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Agent name must not be empty or whitespace.")
            return cleaned
        return value

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("framework", mode="before")
    @classmethod
    def validate_framework(cls, value: object) -> object:
        if value is None:
            raise ValueError("Framework identifier cannot be null.")
        if isinstance(value, str):
            return normalize_framework(value)
        return value

    @field_validator("configuration", mode="before")
    @classmethod
    def validate_configuration(cls, value: object) -> object:
        if value is None:
            raise ValueError("Agent configuration cannot be null.")
        return value


class AgentStatusUpdate(BaseModel):
    """Request payload for activating or deactivating an agent."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool


class AgentSummaryResponse(BaseModel):
    """Lightweight agent representation for list endpoints (omits JSONB configuration)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None
    framework: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AgentResponse(AgentSummaryResponse):
    """Full agent representation including configuration JSON."""

    configuration: dict[str, Any]
