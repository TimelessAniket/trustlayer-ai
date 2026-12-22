import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.core.config import Settings
from app.evaluation import build_default_registry
from app.evaluation.catalog import build_evaluator_catalog
from app.main import app
from app.models.user import User


def _fake_user() -> User:
    now = datetime.now(UTC)
    return User(
        id=uuid.uuid4(),
        email="catalog-test@example.com",
        full_name="Catalog Tester",
        password_hash="unused",
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def test_evaluators_catalog_requires_authentication() -> None:
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        resp = client.get("/api/v1/evaluators")
    assert resp.status_code == 401


def test_evaluators_catalog_returns_complete_registry_without_secrets() -> None:
    app.dependency_overrides[get_current_user] = _fake_user
    try:
        with TestClient(app) as client:
            resp = client.get("/api/v1/evaluators")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()

    registry_types = set(build_default_registry().list_types())
    returned_types = {item["evaluator_type"] for item in body["items"]}

    assert body["total"] == len(body["items"])
    assert registry_types.issubset(returned_types)
    assert "llm_judge" in returned_types
    assert body["total"] == len(registry_types) + 1

    by_type = {item["evaluator_type"]: item for item in body["items"]}

    # Deterministic evaluators are always available and locked to their own category
    for ev_type in registry_types:
        entry = by_type[ev_type]
        assert entry["is_deterministic"] is True
        assert entry["is_optional"] is False
        assert entry["available"] is True
        assert entry["allows_any_category"] is False
        assert entry["supported_categories"] == [entry["category"]]
        assert isinstance(entry["params_schema"], dict)
        assert entry["description"]

    # Optional LLM judge is clearly marked optional and non-deterministic
    judge = by_type["llm_judge"]
    assert judge["is_deterministic"] is False
    assert judge["is_optional"] is True
    assert judge["allows_any_category"] is True
    assert len(judge["supported_categories"]) >= 4
    assert "rubric" in judge["params_schema"]["properties"]

    # Never expose server credentials, provider URLs, or model settings in catalog response
    serialized = resp.text.lower()
    assert "llm_api_key" not in serialized
    assert "llm_base_url" not in serialized
    assert "auth_jwt_secret" not in serialized
    assert "base_url" not in serialized


def test_evaluators_catalog_llm_judge_availability_follows_settings() -> None:
    disabled_settings = Settings(
        llm_judge_enabled=False,
        llm_api_key="sk-test-secret-value-123456",
        llm_model="gpt-4o-mini",
    )
    disabled_items = {i["evaluator_type"]: i for i in build_evaluator_catalog(disabled_settings)}
    assert disabled_items["llm_judge"]["available"] is False

    missing_creds = Settings(
        llm_judge_enabled=True,
        llm_api_key="",
        llm_model="gpt-4o-mini",
    )
    missing_items = {i["evaluator_type"]: i for i in build_evaluator_catalog(missing_creds)}
    assert missing_items["llm_judge"]["available"] is False

    enabled_settings = Settings(
        llm_judge_enabled=True,
        llm_api_key="sk-test-secret-value-123456",
        llm_model="gpt-4o-mini",
    )
    enabled_items = {i["evaluator_type"]: i for i in build_evaluator_catalog(enabled_settings)}
    assert enabled_items["llm_judge"]["available"] is True
    assert "sk-test-secret-value" not in str(enabled_items)
