"""Service layer for scoped agent API-key management and ingestion authentication.

Never stores or logs plaintext API keys or HMAC hashes. Uses indexed
``key_prefix`` lookups and constant-time HMAC-SHA-256 verification via
``app.core.security``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.security import generate_api_key, parse_api_key, verify_api_key
from app.models import Agent, AgentAPIKey
from app.schemas.api_key import AgentAPIKeyCreateRequest

INVALID_API_KEY_ERROR = "Invalid API key."
LAST_USED_THROTTLE_SECONDS = 60


@dataclass(frozen=True, slots=True)
class AuthenticatedAgentKey:
    """Verified machine credential context for scoped trace ingestion."""

    key_id: uuid.UUID
    project_id: uuid.UUID
    agent_id: uuid.UUID
    key_prefix: str
    pepper_version: int
    agent_is_active: bool


def _require_pepper(settings: Settings) -> str:
    pepper = settings.auth_api_key_pepper.get_secret_value()
    if not pepper:
        raise ServiceUnavailableError("API-key authentication is not configured.")
    return pepper


def _resolve_key_environment(settings: Settings) -> str:
    env = settings.app_env.strip().lower()
    if env == "production":
        return "live"
    if env in ("test", "testing"):
        return "test"
    return "dev"


def _ensure_agent_in_project(
    db: Session,
    *,
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
) -> Agent:
    agent = db.scalar(
        select(Agent).where(
            Agent.id == agent_id,
            Agent.project_id == project_id,
        )
    )
    if agent is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")
    return agent


def create_agent_api_key(
    db: Session,
    *,
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    created_by_user_id: uuid.UUID,
    payload: AgentAPIKeyCreateRequest,
    settings: Settings,
) -> tuple[AgentAPIKey, str]:
    """Create and persist a scoped agent API key, returning ``(record, raw_key)`` once."""
    _ensure_agent_in_project(db, project_id=project_id, agent_id=agent_id)
    _require_pepper(settings)

    now = datetime.now(UTC)
    if payload.expires_at is not None and payload.expires_at.astimezone(UTC) <= now:
        raise ValidationAppError("expires_at must be in the future.")

    generated = generate_api_key(
        environment=_resolve_key_environment(settings),
        pepper=settings.auth_api_key_pepper,
        pepper_version=settings.auth_api_key_pepper_version,
    )
    record = AgentAPIKey(
        project_id=project_id,
        agent_id=agent_id,
        name=payload.name,
        key_prefix=generated.prefix,
        key_hash=generated.key_hash,
        pepper_version=generated.pepper_version,
        created_by_user_id=created_by_user_id,
        expires_at=payload.expires_at.astimezone(UTC) if payload.expires_at is not None else None,
        created_at=now,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record, generated.raw_key


def list_agent_api_keys(
    db: Session,
    *,
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    limit: int,
    offset: int,
) -> tuple[list[AgentAPIKey], int]:
    """Return paginated metadata records for API keys belonging to an agent."""
    _ensure_agent_in_project(db, project_id=project_id, agent_id=agent_id)

    conditions = [
        AgentAPIKey.project_id == project_id,
        AgentAPIKey.agent_id == agent_id,
    ]
    total = db.scalar(select(func.count(AgentAPIKey.id)).where(*conditions)) or 0
    stmt = (
        select(AgentAPIKey)
        .where(*conditions)
        .order_by(AgentAPIKey.created_at.desc(), AgentAPIKey.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(stmt).all()), total


def revoke_agent_api_key(
    db: Session,
    *,
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    revoked_by_user_id: uuid.UUID,
) -> AgentAPIKey:
    """Idempotently revoke an agent API key inside a row-locked transaction."""
    _ensure_agent_in_project(db, project_id=project_id, agent_id=agent_id)

    record = db.scalar(
        select(AgentAPIKey)
        .where(
            AgentAPIKey.id == key_id,
            AgentAPIKey.project_id == project_id,
            AgentAPIKey.agent_id == agent_id,
        )
        .with_for_update()
    )
    if record is None:
        raise NotFoundError(f"API key '{key_id}' not found.")

    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        record.revoked_by_user_id = revoked_by_user_id
        db.commit()
        db.refresh(record)
    return record


def authenticate_agent_api_key(
    db: Session,
    *,
    raw_api_key: str | None,
    settings: Settings,
) -> AuthenticatedAgentKey:
    """Authenticate an ``X-API-Key`` header directly against PostgreSQL.

    Never caches revoked keys, never echoes raw keys, and rejects unknown,
    malformed, wrong-secret, pepper-mismatched, revoked, and expired keys with
    the same generic HTTP 401 message. Inactive agents return HTTP 403.
    """
    if not raw_api_key or not isinstance(raw_api_key, str):
        raise UnauthorizedError(INVALID_API_KEY_ERROR)

    parsed = parse_api_key(raw_api_key)
    if parsed is None:
        raise UnauthorizedError(INVALID_API_KEY_ERROR)

    _require_pepper(settings)

    rows = db.execute(
        select(AgentAPIKey, Agent.is_active)
        .join(Agent, AgentAPIKey.agent_id == Agent.id)
        .where(AgentAPIKey.key_prefix == parsed.prefix)
    ).all()

    matched_row: AgentAPIKey | None = None
    agent_is_active = False
    for key_row, is_active in rows:
        # Fail securely on pepper-version mismatch against current configured pepper version.
        if key_row.pepper_version != settings.auth_api_key_pepper_version:
            continue
        if verify_api_key(
            raw_api_key,
            key_row.key_hash,
            pepper=settings.auth_api_key_pepper,
            pepper_version=key_row.pepper_version,
        ):
            matched_row = key_row
            agent_is_active = bool(is_active)
            break

    if matched_row is None:
        raise UnauthorizedError(INVALID_API_KEY_ERROR)

    now = datetime.now(UTC)
    if matched_row.revoked_at is not None:
        raise UnauthorizedError(INVALID_API_KEY_ERROR)
    if matched_row.expires_at is not None and matched_row.expires_at <= now:
        raise UnauthorizedError(INVALID_API_KEY_ERROR)

    if not agent_is_active:
        raise ForbiddenError("Agent is inactive and cannot ingest traces.")

    # Throttled last_used_at update inside the current transaction (no extra commit).
    cutoff = now - timedelta(seconds=LAST_USED_THROTTLE_SECONDS)
    db.execute(
        update(AgentAPIKey)
        .where(
            AgentAPIKey.id == matched_row.id,
            (AgentAPIKey.last_used_at.is_(None)) | (AgentAPIKey.last_used_at < cutoff),
        )
        .values(last_used_at=now)
    )
    db.flush()

    return AuthenticatedAgentKey(
        key_id=matched_row.id,
        project_id=matched_row.project_id,
        agent_id=matched_row.agent_id,
        key_prefix=matched_row.key_prefix,
        pepper_version=matched_row.pepper_version,
        agent_is_active=agent_is_active,
    )
