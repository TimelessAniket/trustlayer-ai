"""Authentication service: registration, login, JWT issuance, and refresh rotation."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    password_needs_rehash,
    validate_password_policy,
    verify_dummy_password,
    verify_password,
)
from app.models import RefreshToken, User
from app.schemas.auth import RegisterRequest
from app.services.rate_limiter import LoginRateLimiter

GENERIC_LOGIN_ERROR = "Invalid email or password."
GENERIC_REFRESH_ERROR = "Invalid refresh token."
MAX_USER_AGENT_LENGTH = 512


@dataclass(frozen=True, slots=True)
class TokenPairResult:
    """Internal issued token pair returned to endpoint handlers."""

    access_token: str
    refresh_token: str
    expires_in: int


def normalize_email(email: str) -> str:
    """Trim, lowercase, and perform minimal structural email validation."""
    if not isinstance(email, str):
        raise ValidationAppError("Email must be a valid email address.")
    cleaned = email.strip().lower()
    if not cleaned or len(cleaned) > 320 or any(ch.isspace() for ch in cleaned):
        raise ValidationAppError("Email must be a valid email address.")
    if cleaned.count("@") != 1:
        raise ValidationAppError("Email must be a valid email address.")
    local, domain = cleaned.split("@", 1)
    if not local or not domain or "." not in domain:
        raise ValidationAppError("Email must be a valid email address.")
    return cleaned


def generate_refresh_token() -> str:
    """Generate a cryptographically random opaque refresh token (256 bits entropy)."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Return lowercase hex SHA-256 digest of a raw refresh token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _clean_user_agent(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    cleaned = user_agent.strip()
    if not cleaned:
        return None
    return cleaned[:MAX_USER_AGENT_LENGTH]


def _issue_token_pair(
    db: Session,
    *,
    user: User,
    settings: Settings,
    family_id: uuid.UUID | None = None,
    user_agent: str | None = None,
    now: datetime | None = None,
) -> tuple[TokenPairResult, RefreshToken]:
    issued_at = now if now is not None else datetime.now(UTC)
    access_token = create_access_token(
        subject=user.id,
        secret_key=settings.auth_jwt_secret_key,
        issuer=settings.auth_jwt_issuer,
        audience=settings.auth_jwt_audience,
        ttl_minutes=settings.auth_access_token_ttl_minutes,
        now=issued_at,
    )
    raw_refresh = generate_refresh_token()
    refresh_row = RefreshToken(
        user_id=user.id,
        family_id=family_id if family_id is not None else uuid.uuid4(),
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=issued_at + timedelta(days=settings.auth_refresh_token_ttl_days),
        created_at=issued_at,
        user_agent=_clean_user_agent(user_agent),
    )
    db.add(refresh_row)
    db.flush()
    return (
        TokenPairResult(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=settings.auth_access_token_ttl_minutes * 60,
        ),
        refresh_row,
    )


def _revoke_token_family(db: Session, *, family_id: uuid.UUID, now: datetime) -> None:
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.family_id == family_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def register_user(db: Session, payload: RegisterRequest, settings: Settings) -> User:
    """Create a new user account when registration is enabled."""
    if not settings.auth_registration_enabled:
        raise ForbiddenError("User registration is disabled.")

    email = normalize_email(payload.email)
    validate_password_policy(payload.password)

    existing = db.scalar(select(User.id).where(func.lower(User.email) == email))
    if existing is not None:
        raise ConflictError("An account with this email already exists.")

    full_name = payload.full_name.strip() if payload.full_name else None
    user = User(
        email=email,
        full_name=full_name or None,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("An account with this email already exists.") from exc
    db.refresh(user)
    return user


def login_user(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    rate_limiter: LoginRateLimiter,
    client_ip: str,
    user_agent: str | None = None,
) -> tuple[User, TokenPairResult]:
    """Authenticate email/password credentials and issue an access + refresh pair."""
    lookup_email = email.strip().lower() if isinstance(email, str) else ""
    if not lookup_email or not isinstance(password, str) or not password:
        raise UnauthorizedError(GENERIC_LOGIN_ERROR)

    rate_limiter.check_allowed(email=lookup_email, client_ip=client_ip)

    user = db.scalar(select(User).where(func.lower(User.email) == lookup_email))
    if user is None:
        verify_dummy_password(password)
        rate_limiter.record_failure(email=lookup_email, client_ip=client_ip)
        raise UnauthorizedError(GENERIC_LOGIN_ERROR)

    password_ok = verify_password(password, user.password_hash)
    if not password_ok or not user.is_active:
        rate_limiter.record_failure(email=lookup_email, client_ip=client_ip)
        raise UnauthorizedError(GENERIC_LOGIN_ERROR)

    now = datetime.now(UTC)
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = now

    token_pair, _ = _issue_token_pair(
        db,
        user=user,
        settings=settings,
        user_agent=user_agent,
        now=now,
    )
    db.commit()
    db.refresh(user)
    rate_limiter.reset(email=lookup_email, client_ip=client_ip)
    return user, token_pair


def rotate_refresh_token(
    db: Session,
    *,
    raw_refresh_token: str,
    settings: Settings,
    user_agent: str | None = None,
) -> TokenPairResult:
    """Atomically rotate a refresh token with row locking and family reuse detection."""
    if (
        not isinstance(raw_refresh_token, str)
        or not raw_refresh_token.strip()
        or any(ch.isspace() for ch in raw_refresh_token)
    ):
        raise UnauthorizedError(GENERIC_REFRESH_ERROR)

    now = datetime.now(UTC)
    token_hash = hash_refresh_token(raw_refresh_token)
    token_row = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
    )
    if token_row is None:
        raise UnauthorizedError(GENERIC_REFRESH_ERROR)

    # Reuse detection: presenting any already-revoked token revokes the whole family.
    if token_row.revoked_at is not None:
        _revoke_token_family(db, family_id=token_row.family_id, now=now)
        db.commit()
        raise UnauthorizedError(GENERIC_REFRESH_ERROR)

    if token_row.expires_at <= now:
        token_row.revoked_at = now
        db.commit()
        raise UnauthorizedError("Refresh token has expired.")

    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        _revoke_token_family(db, family_id=token_row.family_id, now=now)
        db.commit()
        raise UnauthorizedError(GENERIC_REFRESH_ERROR)

    new_pair, new_row = _issue_token_pair(
        db,
        user=user,
        settings=settings,
        family_id=token_row.family_id,
        user_agent=user_agent,
        now=now,
    )
    token_row.revoked_at = now
    token_row.replaced_by_id = new_row.id
    db.commit()
    return new_pair


def logout_refresh_token(db: Session, *, raw_refresh_token: str) -> bool:
    """Idempotently revoke a single refresh token if present and active."""
    if (
        not isinstance(raw_refresh_token, str)
        or not raw_refresh_token.strip()
        or any(ch.isspace() for ch in raw_refresh_token)
    ):
        return False

    token_hash = hash_refresh_token(raw_refresh_token)
    token_row = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
    )
    if token_row is None or token_row.revoked_at is not None:
        return False

    token_row.revoked_at = datetime.now(UTC)
    db.commit()
    return True


def logout_all_sessions(db: Session, *, user_id: uuid.UUID) -> int:
    """Revoke all active refresh tokens belonging to a user."""
    now = datetime.now(UTC)
    result = db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.commit()
    return int(result.rowcount or 0)


def get_authenticated_user(db: Session, *, access_token: str, settings: Settings) -> User:
    """Validate an access token and return its active ``User`` record."""
    claims = decode_access_token(
        access_token,
        secret_key=settings.auth_jwt_secret_key,
        issuer=settings.auth_jwt_issuer,
        audience=settings.auth_jwt_audience,
    )
    user = db.get(User, claims.sub)
    if user is None or not user.is_active:
        raise UnauthorizedError("Authentication required.")
    return user
