from functools import lru_cache
from typing import Annotated

import redis
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.db.session import get_db
from app.models import User
from app.services import api_key_service, auth_service
from app.services.api_key_service import AuthenticatedAgentKey
from app.services.rate_limiter import LoginRateLimiter, RedisLoginRateLimiter

_bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache
def _get_redis_client(redis_url: str) -> redis.Redis:  # type: ignore[type-arg]
    return redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2.0)


def get_login_rate_limiter(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginRateLimiter:
    """Provide the fail-closed Redis-backed login rate limiter."""
    client = _get_redis_client(settings.redis_url)
    return RedisLoginRateLimiter(
        redis_client=client,
        max_attempts=settings.auth_login_rate_limit_max_attempts,
        window_seconds=settings.auth_login_rate_limit_window_seconds,
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """Authenticate a Bearer JWT access token and return the active user."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Authentication required.")
    return auth_service.get_authenticated_user(
        db,
        access_token=credentials.credentials,
        settings=settings,
    )


def get_current_agent_api_key(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> AuthenticatedAgentKey:
    """Authenticate an agent ingestion request via ``X-API-Key`` (never accepts user JWTs)."""
    return api_key_service.authenticate_agent_api_key(
        db,
        raw_api_key=x_api_key,
        settings=settings,
    )


CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentAgentKey = Annotated[AuthenticatedAgentKey, Depends(get_current_agent_api_key)]

__all__ = [
    "CurrentAgentKey",
    "CurrentUser",
    "Settings",
    "get_current_agent_api_key",
    "get_current_user",
    "get_db",
    "get_login_rate_limiter",
    "get_settings",
]

