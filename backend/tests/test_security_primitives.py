"""Unit tests for Phase 5A.2 core security primitives and auth configuration."""

from __future__ import annotations

import hmac
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import jwt
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.exceptions import ForbiddenError, UnauthorizedError, ValidationAppError
from app.core.security import (
    JWT_ALGORITHM,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    create_access_token,
    decode_access_token,
    extract_api_key_prefix,
    generate_api_key,
    hash_api_key,
    hash_password,
    parse_api_key,
    password_needs_rehash,
    validate_api_key_format,
    validate_password_policy,
    verify_api_key,
    verify_dummy_password,
    verify_password,
)

TEST_JWT_SECRET = SecretStr("test-jwt-secret-key-at-least-32-bytes-long!")
TEST_API_PEPPER = SecretStr("test-api-key-pepper-at-least-32-bytes-long!")
TEST_ISSUER = "trustlayer-ai-test"
TEST_AUDIENCE = "trustlayer-ai-api-test"


# ---------------------------------------------------------------------------
# Configuration validation & secret redaction
# ---------------------------------------------------------------------------


def test_settings_registration_defaults_by_environment() -> None:
    dev = Settings(app_env="development")
    prod = Settings(
        app_env="production",
        auth_jwt_secret_key=TEST_JWT_SECRET.get_secret_value(),
        auth_api_key_pepper=TEST_API_PEPPER.get_secret_value(),
    )
    explicit_prod = Settings(
        app_env="production",
        auth_registration_enabled=True,
        auth_jwt_secret_key=TEST_JWT_SECRET.get_secret_value(),
        auth_api_key_pepper=TEST_API_PEPPER.get_secret_value(),
    )

    assert dev.auth_registration_enabled is True
    assert prod.auth_registration_enabled is False
    assert explicit_prod.auth_registration_enabled is True


def test_settings_requires_auth_secrets_in_production() -> None:
    with pytest.raises(ValidationError, match="AUTH_JWT_SECRET_KEY"):
        Settings(
            app_env="production",
            auth_jwt_secret_key="",
            auth_api_key_pepper=TEST_API_PEPPER.get_secret_value(),
        )

    with pytest.raises(ValidationError, match="AUTH_API_KEY_PEPPER"):
        Settings(
            app_env="production",
            auth_jwt_secret_key=TEST_JWT_SECRET.get_secret_value(),
            auth_api_key_pepper="",
        )


def test_settings_validates_secret_strength_and_redacts_repr() -> None:
    short_secret = "too-short-secret"
    with pytest.raises(ValidationError) as jwt_exc:
        Settings(auth_jwt_secret_key=short_secret)
    assert short_secret not in str(jwt_exc.value)

    with pytest.raises(ValidationError) as pepper_exc:
        Settings(auth_api_key_pepper=short_secret)
    assert short_secret not in str(pepper_exc.value)

    settings = Settings(
        auth_jwt_secret_key=TEST_JWT_SECRET.get_secret_value(),
        auth_api_key_pepper=TEST_API_PEPPER.get_secret_value(),
    )
    rendered = repr(settings)
    assert TEST_JWT_SECRET.get_secret_value() not in rendered
    assert TEST_API_PEPPER.get_secret_value() not in rendered


def test_settings_validates_ttl_consistency_and_blank_issuer_audience() -> None:
    with pytest.raises(ValidationError):
        Settings(auth_access_token_ttl_minutes=1440, auth_refresh_token_ttl_days=1)

    with pytest.raises(ValidationError):
        Settings(auth_jwt_issuer="   ")

    with pytest.raises(ValidationError):
        Settings(auth_jwt_audience="")


def test_auth_exceptions_status_codes_and_codes() -> None:
    unauth = UnauthorizedError()
    forb = ForbiddenError("Missing required role.")

    assert unauth.status_code == 401
    assert unauth.code == "unauthorized"
    assert forb.status_code == 403
    assert forb.code == "forbidden"
    assert forb.detail == "Missing required role."


# ---------------------------------------------------------------------------
# Password security (Argon2id)
# ---------------------------------------------------------------------------


def test_password_hash_verify_and_wrong_password() -> None:
    raw = "CorrectHorseBatteryStaple!"
    hashed = hash_password(raw)

    assert hashed.startswith("$argon2id$")
    assert raw not in hashed
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPassword12345!", hashed) is False
    assert verify_password(raw, "not-a-valid-hash") is False
    assert password_needs_rehash(hashed) is False


def test_password_policy_length_boundaries() -> None:
    min_pw = "a" * PASSWORD_MIN_LENGTH
    max_pw = "z" * PASSWORD_MAX_LENGTH
    validate_password_policy(min_pw)
    validate_password_policy(max_pw)

    with pytest.raises(ValidationAppError):
        validate_password_policy("a" * (PASSWORD_MIN_LENGTH - 1))

    with pytest.raises(ValidationAppError) as exc_info:
        too_long = "SecretTooLong!" * 20
        validate_password_policy(too_long)
    assert "SecretTooLong!" not in exc_info.value.detail

    with pytest.raises(ValidationAppError):
        validate_password_policy("   " * 6)

    with pytest.raises(ValidationAppError):
        validate_password_policy(123456789012)  # type: ignore[arg-type]


def test_dummy_password_verify_returns_false() -> None:
    assert verify_dummy_password("anything-goes-here") is False
    assert verify_dummy_password("") is False


# ---------------------------------------------------------------------------
# JWT access tokens
# ---------------------------------------------------------------------------


def test_jwt_create_and_decode_valid_token() -> None:
    user_id = uuid.uuid4()
    now = datetime.now(UTC)
    token = create_access_token(
        subject=user_id,
        secret_key=TEST_JWT_SECRET,
        issuer=TEST_ISSUER,
        audience=TEST_AUDIENCE,
        ttl_minutes=15,
        now=now,
    )

    claims = decode_access_token(
        token,
        secret_key=TEST_JWT_SECRET,
        issuer=TEST_ISSUER,
        audience=TEST_AUDIENCE,
    )
    assert claims.sub == user_id
    assert claims.iss == TEST_ISSUER
    assert claims.aud == TEST_AUDIENCE
    assert claims.typ == "access"
    assert claims.exp - claims.iat == 15 * 60
    assert uuid.UUID(claims.jti)


def test_jwt_rejects_expired_and_tampered_tokens() -> None:
    user_id = uuid.uuid4()
    past = datetime.now(UTC) - timedelta(minutes=20)
    expired = create_access_token(
        subject=user_id,
        secret_key=TEST_JWT_SECRET,
        issuer=TEST_ISSUER,
        audience=TEST_AUDIENCE,
        ttl_minutes=5,
        now=past,
    )
    with pytest.raises(UnauthorizedError, match="expired"):
        decode_access_token(
            expired,
            secret_key=TEST_JWT_SECRET,
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
        )

    valid = create_access_token(
        subject=user_id,
        secret_key=TEST_JWT_SECRET,
        issuer=TEST_ISSUER,
        audience=TEST_AUDIENCE,
        ttl_minutes=15,
    )
    tampered = valid[:-1] + ("A" if valid[-1] != "A" else "B")
    with pytest.raises(UnauthorizedError) as exc_info:
        decode_access_token(
            tampered,
            secret_key=TEST_JWT_SECRET,
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
        )
    assert tampered not in exc_info.value.detail
    assert TEST_JWT_SECRET.get_secret_value() not in exc_info.value.detail


def test_jwt_rejects_wrong_issuer_audience_typ_and_subject() -> None:
    now = datetime.now(UTC)
    token = create_access_token(
        subject=uuid.uuid4(),
        secret_key=TEST_JWT_SECRET,
        issuer=TEST_ISSUER,
        audience=TEST_AUDIENCE,
        ttl_minutes=15,
        now=now,
    )

    with pytest.raises(UnauthorizedError):
        decode_access_token(
            token,
            secret_key=TEST_JWT_SECRET,
            issuer="wrong-issuer",
            audience=TEST_AUDIENCE,
        )

    with pytest.raises(UnauthorizedError):
        decode_access_token(
            token,
            secret_key=TEST_JWT_SECRET,
            issuer=TEST_ISSUER,
            audience="wrong-audience",
        )

    wrong_typ = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "jti": str(uuid.uuid4()),
            "typ": "refresh",
        },
        TEST_JWT_SECRET.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(
            wrong_typ,
            secret_key=TEST_JWT_SECRET,
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
        )

    bad_sub = jwt.encode(
        {
            "sub": "not-a-uuid",
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "jti": str(uuid.uuid4()),
            "typ": "access",
        },
        TEST_JWT_SECRET.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(
            bad_sub,
            secret_key=TEST_JWT_SECRET,
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
        )


def test_jwt_rejects_disallowed_algorithms_and_empty_secret() -> None:
    now = datetime.now(UTC)
    claims = {
        "sub": str(uuid.uuid4()),
        "iss": TEST_ISSUER,
        "aud": TEST_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
        "jti": str(uuid.uuid4()),
        "typ": "access",
    }

    hs512_key = "x" * 64
    hs512_token = jwt.encode(claims, hs512_key, algorithm="HS512")
    with pytest.raises(UnauthorizedError):
        decode_access_token(
            hs512_token,
            secret_key=hs512_key,
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
        )

    none_token = jwt.encode(claims, key=None, algorithm="none")
    with pytest.raises(UnauthorizedError):
        decode_access_token(
            none_token,
            secret_key=TEST_JWT_SECRET,
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
        )

    with pytest.raises(ValueError, match="AUTH_JWT_SECRET_KEY"):
        create_access_token(
            subject=uuid.uuid4(),
            secret_key="",
            issuer=TEST_ISSUER,
            audience=TEST_AUDIENCE,
            ttl_minutes=15,
        )


# ---------------------------------------------------------------------------
# Agent API-key cryptographic primitives
# ---------------------------------------------------------------------------


def test_api_key_generation_format_and_repr_redaction() -> None:
    generated = generate_api_key(environment="live", pepper=TEST_API_PEPPER, pepper_version=1)

    parsed = parse_api_key(generated.raw_key)
    assert parsed is not None
    assert parsed.environment == "live"
    assert parsed.key_id == generated.key_id
    assert parsed.prefix == generated.prefix
    assert generated.raw_key.startswith(f"{generated.prefix}_")
    assert extract_api_key_prefix(generated.raw_key) == generated.prefix
    assert len(generated.key_hash) == 64
    assert generated.raw_key not in repr(generated)

    with pytest.raises(ValidationAppError) as exc_info:
        bad_key = "tl_live_bad_secretvalue_not_valid!"
        validate_api_key_format(bad_key)
    assert bad_key not in exc_info.value.detail

    with pytest.raises(ValidationAppError):
        generate_api_key(environment="INVALID!", pepper=TEST_API_PEPPER)


def test_api_key_hmac_verification_pepper_version_and_compare_digest() -> None:
    generated = generate_api_key(environment="dev", pepper=TEST_API_PEPPER, pepper_version=1)
    rehashed = hash_api_key(generated.raw_key, pepper=TEST_API_PEPPER, pepper_version=1)
    rotated = hash_api_key(generated.raw_key, pepper=TEST_API_PEPPER, pepper_version=2)

    assert rehashed.key_hash == generated.key_hash
    assert rotated.key_hash != generated.key_hash

    with patch("app.core.security.hmac.compare_digest", wraps=hmac.compare_digest) as spy:
        assert (
            verify_api_key(
                generated.raw_key,
                generated.key_hash,
                pepper=TEST_API_PEPPER,
                pepper_version=1,
            )
            is True
        )
        assert spy.call_count == 1

    wrong_pepper = SecretStr("different-api-key-pepper-at-least-32-bytes!")
    assert (
        verify_api_key(
            generated.raw_key,
            generated.key_hash,
            pepper=wrong_pepper,
            pepper_version=1,
        )
        is False
    )
    assert (
        verify_api_key(
            generated.raw_key,
            generated.key_hash,
            pepper=TEST_API_PEPPER,
            pepper_version=2,
        )
        is False
    )
    assert verify_api_key("malformed", generated.key_hash, pepper=TEST_API_PEPPER) is False
    assert verify_api_key(generated.raw_key, "badhash", pepper=TEST_API_PEPPER) is False
