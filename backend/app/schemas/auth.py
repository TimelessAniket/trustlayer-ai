from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RegisterRequest(BaseModel):
    """Request payload for creating a new user account."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


class LoginRequest(BaseModel):
    """Request payload for email/password authentication."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class RefreshTokenRequest(BaseModel):
    """Request payload for rotating an opaque refresh token (optional for cookie clients)."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=1, max_length=512)


class LogoutRequest(BaseModel):
    """Request payload for revoking a single refresh token (optional for cookie clients)."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=1, max_length=512)


class UserResponse(BaseModel):
    """Safe public representation of a user account (never includes password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str | None
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TokenPairResponse(BaseModel):
    """JSON access token (and optional refresh token for non-browser JSON clients)."""

    access_token: str
    refresh_token: str | None = None
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(ge=1, description="Access token lifetime in seconds")


class LoginResponse(TokenPairResponse):
    """Authenticated login response containing token pair and user profile."""

    user: UserResponse


class LogoutResponse(BaseModel):
    """Result of revoking a single refresh token."""

    revoked: bool


class LogoutAllResponse(BaseModel):
    """Result of revoking all active refresh tokens for the current user."""

    revoked_count: int = Field(ge=0)
