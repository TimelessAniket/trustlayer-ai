"""Integration tests for Phase 5A.7 browser cookie sessions, CSRF, and project roles."""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_login_rate_limiter, get_settings
from app.core.config import Settings
from app.db.session import get_session_factory
from app.main import app
from app.services.rate_limiter import InMemoryLoginRateLimiter

TEST_JWT_SECRET = "phase-5a7-browser-jwt-secret-key-32-bytes!"
TEST_API_PEPPER = "phase-5a7-browser-api-pepper-key-32-bytes!"
STRONG_PASSWORD = "CorrectHorseBatteryStaple!99"


def _settings(*, cookie_secure: bool = False) -> Settings:
    return Settings(
        app_env="test",
        auth_jwt_secret_key=TEST_JWT_SECRET,
        auth_api_key_pepper=TEST_API_PEPPER,
        auth_jwt_issuer="trustlayer-ai-5a7",
        auth_jwt_audience="trustlayer-ai-api-5a7",
        auth_cookie_secure=cookie_secure,
        auth_registration_enabled=True,
    )


@pytest.fixture()
def created_user_ids() -> Generator[list[uuid.UUID], None, None]:
    ids: list[uuid.UUID] = []
    yield ids
    if ids:
        with get_session_factory()() as db:
            db.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids": ids})
            db.commit()


def test_browser_cookie_login_csrf_refresh_logout_and_project_role(
    created_user_ids: list[uuid.UUID],
) -> None:
    settings = _settings(cookie_secure=False)
    limiter = InMemoryLoginRateLimiter(max_attempts=5, window_seconds=900)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter
    try:
        with TestClient(app) as client:
            email = f"browser-{uuid.uuid4().hex[:8]}@example.com"
            reg = client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "Browser User"},
            )
            assert reg.status_code == 201
            created_user_ids.append(uuid.UUID(reg.json()["id"]))

            # Browser login sets HttpOnly refresh cookie + readable CSRF cookie;
            # omits refresh_token from JSON body.
            login_res = client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": STRONG_PASSWORD},
                headers={"X-Client-Type": "browser"},
            )
            assert login_res.status_code == 200, login_res.text
            body = login_res.json()
            assert "refresh_token" not in body
            assert body["access_token"]

            set_cookies = login_res.headers.get_list("set-cookie")
            refresh_hdr = next(h for h in set_cookies if "trustlayer_refresh_token=" in h)
            csrf_hdr = next(h for h in set_cookies if "trustlayer_csrf_token=" in h)
            assert "HttpOnly" in refresh_hdr
            assert "SameSite=lax" in refresh_hdr
            assert "Path=/api/v1/auth" in refresh_hdr
            assert "HttpOnly" not in csrf_hdr

            csrf_value = client.cookies.get("trustlayer_csrf_token")
            assert csrf_value

            # Refresh without CSRF or with wrong CSRF -> 403.
            assert client.post("/api/v1/auth/refresh", json={}).status_code == 403
            assert (
                client.post(
                    "/api/v1/auth/refresh",
                    json={},
                    headers={"X-CSRF-Token": "wrong-csrf"},
                ).status_code
                == 403
            )

            # Valid CSRF rotates cookie + returns new access_token without refresh_token.
            ref_res = client.post(
                "/api/v1/auth/refresh",
                json={},
                headers={"X-Client-Type": "browser", "X-CSRF-Token": csrf_value},
            )
            assert ref_res.status_code == 200, ref_res.text
            ref_body = ref_res.json()
            assert "refresh_token" not in ref_body
            new_access = ref_body["access_token"]
            new_csrf = client.cookies.get("trustlayer_csrf_token")
            assert new_csrf and new_csrf != csrf_value

            # Create project and verify current_user_role is populated.
            pr = client.post(
                "/api/v1/projects",
                json={"name": "Browser Workspace"},
                headers={"Authorization": f"Bearer {new_access}"},
            )
            assert pr.status_code == 201
            pid = pr.json()["id"]
            assert pr.json()["current_user_role"] == "owner"

            listed = client.get(
                "/api/v1/projects",
                headers={"Authorization": f"Bearer {new_access}"},
            )
            assert listed.status_code == 200
            assert listed.json()["items"][0]["current_user_role"] == "owner"

            # Cleanup project inside test.
            assert (
                client.delete(
                    f"/api/v1/projects/{pid}",
                    headers={"Authorization": f"Bearer {new_access}"},
                ).status_code
                == 204
            )

            # Logout without CSRF -> 403; with valid CSRF -> revokes and clears cookies.
            assert client.post("/api/v1/auth/logout", json={}).status_code == 403
            out_res = client.post(
                "/api/v1/auth/logout",
                json={},
                headers={"X-Client-Type": "browser", "X-CSRF-Token": new_csrf},
            )
            assert out_res.status_code == 200 and out_res.json()["revoked"] is True
            assert client.cookies.get("trustlayer_refresh_token") in (None, "")
    finally:
        app.dependency_overrides.clear()


def test_production_cookie_secure_defaults_true() -> None:
    prod = Settings(
        app_env="production",
        auth_jwt_secret_key=TEST_JWT_SECRET,
        auth_api_key_pepper=TEST_API_PEPPER,
    )
    assert prod.auth_cookie_secure is True
    dev = Settings(app_env="development")
    assert dev.auth_cookie_secure is False


def test_csrf_rejects_injected_equal_cookie_and_cross_session_token(
    created_user_ids: list[uuid.UUID],
) -> None:
    settings = _settings(cookie_secure=False)
    limiter = InMemoryLoginRateLimiter(max_attempts=5, window_seconds=900)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter
    try:
        with TestClient(app) as client_a, TestClient(app) as client_b:
            email = f"csrf-{uuid.uuid4().hex[:8]}@example.com"
            reg = client_a.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD},
            )
            assert reg.status_code == 201
            created_user_ids.append(uuid.UUID(reg.json()["id"]))

            assert (
                client_a.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": STRONG_PASSWORD},
                    headers={"X-Client-Type": "browser"},
                ).status_code
                == 200
            )
            assert (
                client_b.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": STRONG_PASSWORD},
                    headers={"X-Client-Type": "browser"},
                ).status_code
                == 200
            )

            csrf_a = client_a.cookies.get("trustlayer_csrf_token")
            assert csrf_a

            # 1. Cross-session substitution: session A's valid signed CSRF token
            # rejected against session B's refresh cookie.
            client_b.cookies.set("trustlayer_csrf_token", csrf_a, path="/")
            assert (
                client_b.post(
                    "/api/v1/auth/refresh",
                    json={},
                    headers={"X-Client-Type": "browser", "X-CSRF-Token": csrf_a},
                ).status_code
                == 403
            )

            # 2. Subdomain cookie injection: matching unsigned attacker cookie+header rejected.
            injected = "attacker-injected-csrf.value"
            client_b.cookies.set("trustlayer_csrf_token", injected, path="/")
            assert (
                client_b.post(
                    "/api/v1/auth/refresh",
                    json={},
                    headers={"X-Client-Type": "browser", "X-CSRF-Token": injected},
                ).status_code
                == 403
            )
    finally:
        app.dependency_overrides.clear()
