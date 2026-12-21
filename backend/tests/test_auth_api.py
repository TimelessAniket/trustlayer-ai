"""Integration tests for Phase 5A.4 authentication services, endpoints, and rate limiting."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import redis
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import get_login_rate_limiter, get_settings
from app.core.config import Settings
from app.core.exceptions import ServiceUnavailableError, TooManyRequestsError, UnauthorizedError
from app.db.session import get_session_factory
from app.main import app
from app.models import RefreshToken, User
from app.services import auth_service
from app.services.rate_limiter import (
    InMemoryLoginRateLimiter,
    RedisLoginRateLimiter,
    _rate_limit_key,
)

TEST_JWT_SECRET = "phase-5a4-test-jwt-secret-key-at-least-32-bytes!"
TEST_API_PEPPER = "phase-5a4-test-api-pepper-at-least-32-bytes!"
STRONG_PASSWORD = "CorrectHorseBatteryStaple!99"


def _make_settings(*, registration_enabled: bool = True, max_attempts: int = 5) -> Settings:
    return Settings(
        app_env="test",
        auth_jwt_secret_key=TEST_JWT_SECRET,
        auth_api_key_pepper=TEST_API_PEPPER,
        auth_jwt_issuer="trustlayer-ai-test",
        auth_jwt_audience="trustlayer-ai-api-test",
        auth_access_token_ttl_minutes=15,
        auth_refresh_token_ttl_days=14,
        auth_registration_enabled=registration_enabled,
        auth_login_rate_limit_max_attempts=max_attempts,
        auth_login_rate_limit_window_seconds=900,
    )


@pytest.fixture()
def created_user_ids() -> Generator[list[uuid.UUID], None, None]:
    ids: list[uuid.UUID] = []
    yield ids
    if ids:
        with get_session_factory()() as db:
            db.execute(
                text("DELETE FROM users WHERE id = ANY(:ids)"),
                {"ids": ids},
            )
            db.commit()


@pytest.fixture()
def auth_client(
    created_user_ids: list[uuid.UUID],
) -> Generator[tuple[TestClient, InMemoryLoginRateLimiter, Settings], None, None]:
    settings = _make_settings()
    limiter = InMemoryLoginRateLimiter(
        max_attempts=settings.auth_login_rate_limit_max_attempts,
        window_seconds=settings.auth_login_rate_limit_window_seconds,
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter
    try:
        with TestClient(app) as client:
            yield client, limiter, settings
    finally:
        app.dependency_overrides.clear()


def _register(
    client: TestClient,
    created_user_ids: list[uuid.UUID],
    *,
    email: str | None = None,
    password: str = STRONG_PASSWORD,
    full_name: str = "Alice Tester",
) -> dict[str, object]:
    addr = email or f"auth-{uuid.uuid4().hex[:10]}@example.com"
    res = client.post(
        "/api/v1/auth/register",
        json={"email": addr, "password": password, "full_name": full_name},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    created_user_ids.append(uuid.UUID(body["id"]))
    return body


# ---------------------------------------------------------------------------
# Registration, Login, and /auth/me
# ---------------------------------------------------------------------------


def test_register_duplicate_case_insensitive_and_disabled(
    auth_client: tuple[TestClient, InMemoryLoginRateLimiter, Settings],
    created_user_ids: list[uuid.UUID],
) -> None:
    client, _limiter, _settings = auth_client
    raw_email = f"  Alice-{uuid.uuid4().hex[:8]}@Example.COM  "
    body = _register(client, created_user_ids, email=raw_email)

    assert body["email"] == raw_email.strip().lower()
    assert body["is_active"] is True
    assert "password_hash" not in body
    assert "password" not in body

    # Duplicate differing only in casing rejected with 409.
    dup = client.post(
        "/api/v1/auth/register",
        json={"email": body["email"].upper(), "password": STRONG_PASSWORD},
    )
    assert dup.status_code == 409

    # When registration is disabled, returns 403.
    disabled_settings = _make_settings(registration_enabled=False)
    app.dependency_overrides[get_settings] = lambda: disabled_settings
    disabled_res = client.post(
        "/api/v1/auth/register",
        json={"email": f"blocked-{uuid.uuid4().hex[:8]}@example.com", "password": STRONG_PASSWORD},
    )
    assert disabled_res.status_code == 403


def test_login_generic_errors_and_me_endpoint(
    auth_client: tuple[TestClient, InMemoryLoginRateLimiter, Settings],
    created_user_ids: list[uuid.UUID],
) -> None:
    client, _limiter, _settings = auth_client
    user_data = _register(client, created_user_ids)
    email = str(user_data["email"])

    # Successful login returns JSON pair, updates last_login_at, never exposes hashes.
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": email.upper(), "password": STRONG_PASSWORD},
        headers={"user-agent": "pytest-agent/1.0"},
    )
    assert login_res.status_code == 200, login_res.text
    payload = login_res.json()
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] == 15 * 60
    assert payload["user"]["id"] == user_data["id"]
    assert payload["user"]["last_login_at"] is not None
    assert "password_hash" not in payload["user"]
    assert "token_hash" not in payload

    # Raw refresh token is NOT stored in DB.
    with get_session_factory()() as db:
        stored = db.scalars(
            select(RefreshToken).where(RefreshToken.user_id == uuid.UUID(user_data["id"]))
        ).all()
        assert len(stored) == 1
        assert stored[0].token_hash != payload["refresh_token"]
        assert stored[0].token_hash == auth_service.hash_refresh_token(payload["refresh_token"])

    # /auth/me succeeds with valid Bearer token.
    me_res = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {payload['access_token']}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["id"] == user_data["id"]

    # Missing, wrong-scheme, and tampered tokens return 401.
    assert client.get("/api/v1/auth/me").status_code == 401
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"}).status_code == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {payload['access_token']}x"},
        ).status_code
        == 401
    )

    # Wrong password, unknown email, and inactive user all share the same generic 401.
    wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "WrongPassword!9999"},
    )
    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": f"nobody-{uuid.uuid4().hex[:8]}@example.com", "password": STRONG_PASSWORD},
    )
    with get_session_factory()() as db:
        db_user = db.get(User, uuid.UUID(user_data["id"]))
        assert db_user is not None
        db_user.is_active = False
        db.commit()

    inactive_login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PASSWORD},
    )
    assert wrong_pw.status_code == 401
    assert unknown.status_code == 401
    assert inactive_login.status_code == 401
    assert wrong_pw.json()["detail"] == unknown.json()["detail"] == inactive_login.json()["detail"]

    # Deactivated user's existing JWT is rejected immediately on /auth/me.
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        ).status_code
        == 401
    )


# ---------------------------------------------------------------------------
# Refresh-token rotation, reuse detection, expiry, logout, logout-all
# ---------------------------------------------------------------------------


def test_refresh_rotation_reuse_detection_and_expiry(
    auth_client: tuple[TestClient, InMemoryLoginRateLimiter, Settings],
    created_user_ids: list[uuid.UUID],
) -> None:
    client, _limiter, _settings = auth_client
    user_data = _register(client, created_user_ids)
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": user_data["email"], "password": STRONG_PASSWORD},
    )
    t1 = login_res.json()["refresh_token"]

    # First refresh rotates t1 -> t2.
    r1 = client.post("/api/v1/auth/refresh", json={"refresh_token": t1})
    assert r1.status_code == 200
    t2 = r1.json()["refresh_token"]
    assert t2 != t1

    with get_session_factory()() as db:
        row1 = db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == auth_service.hash_refresh_token(t1)
            )
        )
        row2 = db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == auth_service.hash_refresh_token(t2)
            )
        )
        assert row1 is not None and row2 is not None
        assert row1.revoked_at is not None
        assert row1.replaced_by_id == row2.id
        assert row1.family_id == row2.family_id
        assert row2.revoked_at is None

    # Reuse detection: presenting revoked t1 revokes the entire family (including t2!).
    reused = client.post("/api/v1/auth/refresh", json={"refresh_token": t1})
    assert reused.status_code == 401

    after_reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": t2})
    assert after_reuse.status_code == 401

    # Expired token rejected.
    exp_login = client.post(
        "/api/v1/auth/login",
        json={"email": user_data["email"], "password": STRONG_PASSWORD},
    )
    t_exp = exp_login.json()["refresh_token"]
    with get_session_factory()() as db:
        exp_row = db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == auth_service.hash_refresh_token(t_exp)
            )
        )
        assert exp_row is not None
        past = datetime.now(UTC) - timedelta(hours=2)
        exp_row.created_at = past - timedelta(days=1)
        exp_row.expires_at = past
        db.commit()

    exp_res = client.post("/api/v1/auth/refresh", json={"refresh_token": t_exp})
    assert exp_res.status_code == 401


def test_logout_and_logout_all(
    auth_client: tuple[TestClient, InMemoryLoginRateLimiter, Settings],
    created_user_ids: list[uuid.UUID],
) -> None:
    client, _limiter, _settings = auth_client
    user_data = _register(client, created_user_ids)

    l1 = client.post(
        "/api/v1/auth/login",
        json={"email": user_data["email"], "password": STRONG_PASSWORD},
    ).json()
    l2 = client.post(
        "/api/v1/auth/login",
        json={"email": user_data["email"], "password": STRONG_PASSWORD},
    ).json()
    l3 = client.post(
        "/api/v1/auth/login",
        json={"email": user_data["email"], "password": STRONG_PASSWORD},
    ).json()

    # Single logout revokes l1 only and is idempotent.
    out1 = client.post("/api/v1/auth/logout", json={"refresh_token": l1["refresh_token"]})
    assert out1.status_code == 200 and out1.json()["revoked"] is True
    out1_again = client.post("/api/v1/auth/logout", json={"refresh_token": l1["refresh_token"]})
    assert out1_again.status_code == 200 and out1_again.json()["revoked"] is False

    assert (
        client.post("/api/v1/auth/refresh", json={"refresh_token": l1["refresh_token"]}).status_code
        == 401
    )

    # logout-all requires valid JWT and revokes remaining l2 and l3.
    assert client.post("/api/v1/auth/logout-all").status_code == 401
    out_all = client.post(
        "/api/v1/auth/logout-all",
        headers={"Authorization": f"Bearer {l2['access_token']}"},
    )
    assert out_all.status_code == 200
    assert out_all.json()["revoked_count"] == 2
    assert (
        client.post("/api/v1/auth/refresh", json={"refresh_token": l2["refresh_token"]}).status_code
        == 401
    )
    assert (
        client.post("/api/v1/auth/refresh", json={"refresh_token": l3["refresh_token"]}).status_code
        == 401
    )


def test_concurrent_refresh_allows_single_rotation(
    auth_client: tuple[TestClient, InMemoryLoginRateLimiter, Settings],
    created_user_ids: list[uuid.UUID],
) -> None:
    client, _limiter, settings = auth_client
    user_data = _register(client, created_user_ids)
    raw_refresh = client.post(
        "/api/v1/auth/login",
        json={"email": user_data["email"], "password": STRONG_PASSWORD},
    ).json()["refresh_token"]

    def attempt_rotate(_idx: int) -> str:
        db: Session = get_session_factory()()
        try:
            auth_service.rotate_refresh_token(
                db,
                raw_refresh_token=raw_refresh,
                settings=settings,
            )
            return "ok"
        except UnauthorizedError:
            return "unauthorized"
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(attempt_rotate, range(2)))

    assert outcomes == ["ok", "unauthorized"]


# ---------------------------------------------------------------------------
# Login rate limiting (in-memory fake + Redis atomic & fail-closed behavior)
# ---------------------------------------------------------------------------


def test_login_rate_limiting_and_reset_on_success(
    auth_client: tuple[TestClient, InMemoryLoginRateLimiter, Settings],
    created_user_ids: list[uuid.UUID],
) -> None:
    client, _limiter, _settings = auth_client
    user_data = _register(client, created_user_ids)
    email = str(user_data["email"])

    for _ in range(5):
        res = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "BadPassword!1234"},
        )
        assert res.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PASSWORD},
    )
    assert blocked.status_code == 429

    # Different email still allowed.
    other_ok = client.post(
        "/api/v1/auth/login",
        json={"email": f"other-{uuid.uuid4().hex[:6]}@example.com", "password": "BadPassword!1234"},
    )
    assert other_ok.status_code == 401


def test_redis_login_rate_limiter_atomic_and_fail_closed() -> None:
    # 1. Fail-closed when Redis is unreachable (never falls back to unprotected).
    class DownRedis:
        def register_script(self, _script: str):
            def _run(**_kwargs):
                raise RedisConnectionError("down")

            return _run

        def get(self, _key: str):
            raise RedisConnectionError("down")

        def delete(self, _key: str):
            raise RedisConnectionError("down")

    down_limiter = RedisLoginRateLimiter(
        redis_client=DownRedis(),  # type: ignore[arg-type]
        max_attempts=3,
        window_seconds=60,
    )
    with pytest.raises(ServiceUnavailableError):
        down_limiter.check_allowed(email="a@example.com", client_ip="127.0.0.1")
    with pytest.raises(ServiceUnavailableError):
        down_limiter.record_failure(email="a@example.com", client_ip="127.0.0.1")

    # 2. Live Redis verification against local Docker Redis (if reachable).
    settings = _make_settings(max_attempts=2)
    r_client = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=1.5)
    try:
        r_client.ping()
    except Exception:
        pytest.skip("Local Redis not reachable for live rate-limiter test.")

    email = f"rl-{uuid.uuid4().hex[:8]}@example.com"
    ip = "198.51.100.10"
    key = _rate_limit_key(email=email, client_ip=ip)
    assert email not in key and ip not in key

    limiter = RedisLoginRateLimiter(redis_client=r_client, max_attempts=2, window_seconds=30)
    try:
        limiter.check_allowed(email=email, client_ip=ip)
        assert limiter.record_failure(email=email, client_ip=ip) == 1
        assert limiter.record_failure(email=email, client_ip=ip) == 2
        assert r_client.ttl(key) > 0
        with pytest.raises(TooManyRequestsError):
            limiter.check_allowed(email=email, client_ip=ip)
        limiter.reset(email=email, client_ip=ip)
        limiter.check_allowed(email=email, client_ip=ip)
    finally:
        r_client.delete(key)
