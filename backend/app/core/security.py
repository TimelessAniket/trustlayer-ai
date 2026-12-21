"""Core cryptographic and token security primitives for TrustLayer AI.

Provides reusable, side-effect-light helpers for:
- Argon2id password policy validation, hashing, verification, and dummy checks
- HS256 JWT access-token issuance and strict claim validation
- Scoped agent API-key generation, format parsing, HMAC-SHA-256 hashing, and
  constant-time verification with pepper-version domain separation

This module never logs passwords, JWTs, raw API keys, or secret keys/peppers.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import SecretStr

from app.core.config import MIN_AUTH_SECRET_BYTES
from app.core.exceptions import UnauthorizedError, ValidationAppError

# ---------------------------------------------------------------------------
# Password security (Argon2id — OWASP-aligned baseline)
# ---------------------------------------------------------------------------

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,  # 64 MiB
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def validate_password_policy(password: str) -> None:
    """Validate password type and length bounds without echoing the value."""
    if not isinstance(password, str):
        raise ValidationAppError("Password must be a string.")
    if not password or not password.strip():
        raise ValidationAppError("Password must not be empty or whitespace.")
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValidationAppError(
            f"Password must be at least {PASSWORD_MIN_LENGTH} characters long."
        )
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValidationAppError(
            f"Password must be at most {PASSWORD_MAX_LENGTH} characters long."
        )


def hash_password(password: str) -> str:
    """Validate policy and return an Argon2id password hash."""
    validate_password_policy(password)
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a candidate password against an Argon2id hash.

    Returns ``False`` for invalid input types, oversized passwords, empty
    values, malformed hashes, or mismatches without leaking details.
    """
    if (
        not isinstance(password, str)
        or not isinstance(password_hash, str)
        or not password
        or not password_hash
        or len(password) > PASSWORD_MAX_LENGTH
    ):
        return False
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """Return True if an existing Argon2id hash should be upgraded on login."""
    if not isinstance(password_hash, str) or not password_hash:
        return False
    try:
        return bool(_PASSWORD_HASHER.check_needs_rehash(password_hash))
    except InvalidHashError:
        return False


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return _PASSWORD_HASHER.hash(secrets.token_urlsafe(24))


def verify_dummy_password(password: str = "dummy-timing-check") -> bool:
    """Perform a dummy Argon2id verification to equalize login timing.

    Always returns ``False``.
    """
    candidate = password if isinstance(password, str) and password else "dummy-timing-check"
    if len(candidate) > PASSWORD_MAX_LENGTH:
        candidate = candidate[:PASSWORD_MAX_LENGTH]
    verify_password(candidate, _dummy_password_hash())
    return False


# ---------------------------------------------------------------------------
# JWT access tokens (strictly HS256)
# ---------------------------------------------------------------------------

JWT_ALGORITHM = "HS256"
JWT_ACCESS_TOKEN_TYPE = "access"
_REQUIRED_JWT_CLAIMS: tuple[str, ...] = ("sub", "iss", "aud", "iat", "exp", "jti", "typ")


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """Validated claims extracted from a TrustLayer JWT access token."""

    sub: uuid.UUID
    iss: str
    aud: str
    iat: int
    exp: int
    jti: str
    typ: str


def _extract_secret(secret: SecretStr | str, *, env_name: str) -> str:
    raw = secret.get_secret_value() if isinstance(secret, SecretStr) else secret
    if not isinstance(raw, str) or not raw:
        raise ValueError(f"{env_name} must be configured.")
    if len(raw.encode("utf-8")) < MIN_AUTH_SECRET_BYTES:
        raise ValueError(f"{env_name} must be at least {MIN_AUTH_SECRET_BYTES} bytes.")
    return raw


def create_access_token(
    *,
    subject: uuid.UUID | str,
    secret_key: SecretStr | str,
    issuer: str,
    audience: str,
    ttl_minutes: int,
    now: datetime | None = None,
) -> str:
    """Create a signed HS256 JWT access token with required standard claims."""
    secret = _extract_secret(secret_key, env_name="AUTH_JWT_SECRET_KEY")

    try:
        sub_uuid = subject if isinstance(subject, uuid.UUID) else uuid.UUID(str(subject))
    except (TypeError, ValueError) as exc:
        raise ValueError("subject must be a valid UUID.") from exc

    clean_issuer = issuer.strip() if isinstance(issuer, str) else ""
    clean_audience = audience.strip() if isinstance(audience, str) else ""
    if not clean_issuer:
        raise ValueError("issuer must not be empty.")
    if not clean_audience:
        raise ValueError("audience must not be empty.")
    if isinstance(ttl_minutes, bool) or not isinstance(ttl_minutes, int) or ttl_minutes < 1:
        raise ValueError("ttl_minutes must be a positive integer.")

    issued_at = now.astimezone(UTC) if now is not None else datetime.now(UTC)
    if now is not None and now.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    expires_at = issued_at + timedelta(minutes=ttl_minutes)

    payload: dict[str, Any] = {
        "sub": str(sub_uuid),
        "iss": clean_issuer,
        "aud": clean_audience,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
        "typ": JWT_ACCESS_TOKEN_TYPE,
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def decode_access_token(
    token: str,
    *,
    secret_key: SecretStr | str,
    issuer: str,
    audience: str,
    leeway_seconds: int = 0,
) -> AccessTokenClaims:
    """Decode and strictly validate an HS256 JWT access token.

    Never trusts the ``alg`` header supplied by the token and never includes
    raw tokens, secrets, or library tracebacks in raised errors.
    """
    secret = _extract_secret(secret_key, env_name="AUTH_JWT_SECRET_KEY")

    if not isinstance(token, str) or not token.strip() or any(ch.isspace() for ch in token):
        raise UnauthorizedError("Invalid access token.")

    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid access token.") from exc

    # Explicitly reject any algorithm other than HS256 (including 'none').
    if header.get("alg") != JWT_ALGORITHM:
        raise UnauthorizedError("Invalid access token.")

    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            issuer=issuer.strip(),
            audience=audience.strip(),
            leeway=leeway_seconds,
            options={"require": list(_REQUIRED_JWT_CLAIMS)},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Access token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid access token.") from exc

    if claims.get("typ") != JWT_ACCESS_TOKEN_TYPE:
        raise UnauthorizedError("Invalid access token.")

    raw_sub = claims.get("sub")
    raw_jti = claims.get("jti")
    raw_iat = claims.get("iat")
    raw_exp = claims.get("exp")
    if not isinstance(raw_sub, str) or not isinstance(raw_jti, str) or not raw_jti.strip():
        raise UnauthorizedError("Invalid access token.")
    if (
        isinstance(raw_iat, bool)
        or not isinstance(raw_iat, int)
        or isinstance(raw_exp, bool)
        or not isinstance(raw_exp, int)
    ):
        raise UnauthorizedError("Invalid access token.")

    try:
        sub_uuid = uuid.UUID(raw_sub)
    except ValueError as exc:
        raise UnauthorizedError("Invalid access token.") from exc

    return AccessTokenClaims(
        sub=sub_uuid,
        iss=str(claims["iss"]),
        aud=str(claims["aud"]),
        iat=raw_iat,
        exp=raw_exp,
        jti=raw_jti,
        typ=JWT_ACCESS_TOKEN_TYPE,
    )


# ---------------------------------------------------------------------------
# Agent API-key cryptographic primitives
# Format: tl_<environment>_<key_id>_<secret>
# ---------------------------------------------------------------------------

API_KEY_SCHEME = "tl"
_ENV_PATTERN = re.compile(r"^[a-z0-9]{2,16}$")
_API_KEY_PATTERN = re.compile(
    r"^tl_([a-z0-9]{2,16})_([0-9a-f]{12})_([A-Za-z0-9_-]{32,128})$"
)
_HEX_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class ParsedAPIKey:
    """Safe, non-secret metadata parsed from a formatted agent API key."""

    environment: str
    key_id: str
    prefix: str


@dataclass(frozen=True, slots=True)
class APIKeyDigest:
    """Versioned HMAC-SHA-256 digest supporting future pepper rotation."""

    key_hash: str
    pepper_version: int


@dataclass(frozen=True, slots=True)
class GeneratedAPIKey:
    """Newly created agent API key bundle.

    ``raw_key`` is excluded from ``repr()`` to avoid accidental leakage in
    logs, tracebacks, or debug output.
    """

    raw_key: str = field(repr=False)
    prefix: str
    key_id: str
    environment: str
    key_hash: str
    pepper_version: int


def _validate_pepper_version(pepper_version: int) -> int:
    if isinstance(pepper_version, bool) or not isinstance(pepper_version, int):
        raise ValueError("pepper_version must be a positive integer.")
    if pepper_version < 1:
        raise ValueError("pepper_version must be a positive integer.")
    return pepper_version


def parse_api_key(raw_key: str) -> ParsedAPIKey | None:
    """Parse ``tl_<environment>_<key_id>_<secret>`` without raising raw input."""
    if not isinstance(raw_key, str) or not raw_key or any(ch.isspace() for ch in raw_key):
        return None
    match = _API_KEY_PATTERN.fullmatch(raw_key)
    if match is None:
        return None
    env_label, key_id = match.group(1), match.group(2)
    return ParsedAPIKey(
        environment=env_label,
        key_id=key_id,
        prefix=f"{API_KEY_SCHEME}_{env_label}_{key_id}",
    )


def validate_api_key_format(raw_key: str) -> ParsedAPIKey:
    """Validate API-key structure and return safe parsed metadata."""
    parsed = parse_api_key(raw_key)
    if parsed is None:
        raise ValidationAppError("Invalid API key format.")
    return parsed


def extract_api_key_prefix(raw_key: str) -> str:
    """Return the non-secret lookup prefix ``tl_<env>_<key_id>``."""
    return validate_api_key_format(raw_key).prefix


def hash_api_key(
    raw_key: str,
    *,
    pepper: SecretStr | str,
    pepper_version: int = 1,
) -> APIKeyDigest:
    """Compute a pepper-version-scoped HMAC-SHA-256 hex digest for an API key."""
    validate_api_key_format(raw_key)
    secret_pepper = _extract_secret(pepper, env_name="AUTH_API_KEY_PEPPER")
    version = _validate_pepper_version(pepper_version)

    # Prefix message with pepper version for cryptographic domain separation.
    message = f"v{version}:{raw_key}".encode()
    digest = hmac.new(secret_pepper.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return APIKeyDigest(key_hash=digest, pepper_version=version)


def generate_api_key(
    *,
    environment: str,
    pepper: SecretStr | str,
    pepper_version: int = 1,
) -> GeneratedAPIKey:
    """Generate a cryptographically random scoped agent API key and its digest."""
    if not isinstance(environment, str) or _ENV_PATTERN.fullmatch(environment) is None:
        raise ValidationAppError(
            "API key environment must be 2 to 16 lowercase alphanumeric characters."
        )
    key_id = secrets.token_hex(6)  # 12 lowercase hex characters
    secret_part = secrets.token_urlsafe(32)  # 256 bits of CSPRNG entropy
    raw_key = f"{API_KEY_SCHEME}_{environment}_{key_id}_{secret_part}"
    digest = hash_api_key(raw_key, pepper=pepper, pepper_version=pepper_version)
    return GeneratedAPIKey(
        raw_key=raw_key,
        prefix=f"{API_KEY_SCHEME}_{environment}_{key_id}",
        key_id=key_id,
        environment=environment,
        key_hash=digest.key_hash,
        pepper_version=digest.pepper_version,
    )


def verify_api_key(
    raw_key: str,
    expected_hash: str,
    *,
    pepper: SecretStr | str,
    pepper_version: int = 1,
) -> bool:
    """Verify a candidate API key against its stored HMAC-SHA-256 digest.

    Uses ``hmac.compare_digest`` for constant-time comparison and returns
    ``False`` for malformed inputs without leaking secrets.
    """
    secret_pepper = _extract_secret(pepper, env_name="AUTH_API_KEY_PEPPER")
    version = _validate_pepper_version(pepper_version)
    if parse_api_key(raw_key) is None:
        return False
    if not isinstance(expected_hash, str):
        return False
    normalized_expected = expected_hash.lower()
    if _HEX_SHA256_PATTERN.fullmatch(normalized_expected) is None:
        return False

    message = f"v{version}:{raw_key}".encode()
    computed = hmac.new(secret_pepper.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(computed, normalized_expected)


__all__ = [
    "API_KEY_SCHEME",
    "APIKeyDigest",
    "AccessTokenClaims",
    "GeneratedAPIKey",
    "JWT_ACCESS_TOKEN_TYPE",
    "JWT_ALGORITHM",
    "PASSWORD_MAX_LENGTH",
    "PASSWORD_MIN_LENGTH",
    "ParsedAPIKey",
    "create_access_token",
    "decode_access_token",
    "extract_api_key_prefix",
    "generate_api_key",
    "hash_api_key",
    "hash_password",
    "parse_api_key",
    "password_needs_rehash",
    "validate_api_key_format",
    "validate_password_policy",
    "verify_api_key",
    "verify_dummy_password",
    "verify_password",
]
