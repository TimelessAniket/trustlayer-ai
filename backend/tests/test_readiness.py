from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app


def test_readiness_both_dependencies_available() -> None:
    with (
        patch("app.api.v1.endpoints.health._check_database", return_value=True),
        patch("app.api.v1.endpoints.health._check_redis", return_value=True),
        TestClient(app) as client,
    ):
        resp = client.get("/api/v1/health/ready")

    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ready",
        "checks": {"database": "ok", "redis": "ok"},
    }


def test_readiness_database_unavailable_returns_503_safely() -> None:
    with (
        patch(
            "app.api.v1.endpoints.health.get_engine",
            side_effect=RuntimeError("postgresql://secret_user:secret_pass@internal-db:5432/db"),
        ),
        patch("app.api.v1.endpoints.health._check_redis", return_value=True),
        TestClient(app) as client,
    ):
        resp = client.get("/api/v1/health/ready")

    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable", "redis": "ok"},
    }
    lowered = resp.text.lower()
    assert "secret_pass" not in lowered
    assert "internal-db" not in lowered
    assert "postgresql" not in lowered


def test_readiness_redis_unavailable_returns_503_and_closes_client() -> None:
    mock_redis = MagicMock()
    mock_redis.ping.side_effect = ConnectionError("redis://:supersecret@internal-redis:6379/0")

    with (
        patch("app.api.v1.endpoints.health._check_database", return_value=True),
        patch("app.api.v1.endpoints.health.redis.Redis.from_url", return_value=mock_redis),
        TestClient(app) as client,
    ):
        resp = client.get("/api/v1/health/ready")

    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "checks": {"database": "ok", "redis": "unavailable"},
    }
    mock_redis.close.assert_called_once()
    lowered = resp.text.lower()
    assert "supersecret" not in lowered
    assert "internal-redis" not in lowered


def test_readiness_both_unavailable_and_liveness_independent() -> None:
    with (
        patch("app.api.v1.endpoints.health._check_database", return_value=False),
        patch("app.api.v1.endpoints.health._check_redis", return_value=False),
        TestClient(app) as client,
    ):
        ready_resp = client.get("/api/v1/health/ready")
        live_resp = client.get("/api/v1/health")

    assert ready_resp.status_code == 503
    assert ready_resp.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable", "redis": "unavailable"},
    }
    assert live_resp.status_code == 200
    assert live_resp.json()["status"] == "ok"
