"""Integration and concurrency tests for Phase 5A.6 scoped agent API keys."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_agent_api_key, get_current_user, get_db, get_settings
from app.core.config import Settings
from app.core.exceptions import UnauthorizedError
from app.core.security import create_access_token, hash_api_key
from app.db.session import get_engine, get_session_factory
from app.main import app
from app.models import Agent, AgentAPIKey, Project, ProjectRole, User
from app.schemas.api_key import AgentAPIKeyCreateRequest
from app.services import api_key_service
from tests.auth_helpers import create_test_user, grant_project_role

TEST_JWT_SECRET = "phase-5a6-test-jwt-secret-key-at-least-32-bytes!"
TEST_API_PEPPER = "phase-5a6-test-api-pepper-at-least-32-bytes!"


def _make_settings(*, pepper_version: int = 1) -> Settings:
    return Settings(
        app_env="test",
        auth_jwt_secret_key=TEST_JWT_SECRET,
        auth_api_key_pepper=TEST_API_PEPPER,
        auth_api_key_pepper_version=pepper_version,
        auth_jwt_issuer="trustlayer-ai-5a6",
        auth_jwt_audience="trustlayer-ai-api-5a6",
    )


def _jwt_header(user: User, settings: Settings) -> dict[str, str]:
    token = create_access_token(
        subject=user.id,
        secret_key=settings.auth_jwt_secret_key,
        issuer=settings.auth_jwt_issuer,
        audience=settings.auth_jwt_audience,
        ttl_minutes=15,
    )
    return {"Authorization": f"Bearer {token}"}


def _trace_payload(project_id: uuid.UUID, agent_id: uuid.UUID, ext_id: str | None = None) -> dict:
    return {
        "project_id": str(project_id),
        "agent_id": str(agent_id),
        "external_trace_id": ext_id or f"ext-{uuid.uuid4().hex[:10]}",
        "status": "completed",
        "start_time": "2026-12-21T10:00:00Z",
        "end_time": "2026-12-21T10:00:00.250Z",
        "spans": [
            {
                "span_id": "root",
                "parent_span_id": None,
                "name": "agent",
                "span_type": "agent",
                "status": "completed",
                "start_time": "2026-12-21T10:00:00Z",
                "end_time": "2026-12-21T10:00:00.250Z",
            }
        ],
        "llm_calls": [],
        "tool_calls": [],
    }


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def api_client(db_session: Session) -> Generator[tuple[TestClient, Settings], None, None]:
    settings = _make_settings()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_agent_api_key, None)
    try:
        with TestClient(app) as client:
            yield client, settings
    finally:
        app.dependency_overrides.clear()


def test_api_key_lifecycle_rbac_and_no_secret_leakage(
    api_client: tuple[TestClient, Settings],
    db_session: Session,
) -> None:
    client, settings = api_client
    owner = create_test_user(db_session)
    admin = create_test_user(db_session)
    member = create_test_user(db_session)
    viewer = create_test_user(db_session)
    outsider = create_test_user(db_session)

    p1 = Project(name="Key Project 1")
    p2 = Project(name="Key Project 2")
    db_session.add_all([p1, p2])
    db_session.flush()
    grant_project_role(db_session, p1, owner, role=ProjectRole.OWNER)
    grant_project_role(db_session, p1, admin, role=ProjectRole.ADMIN)
    grant_project_role(db_session, p1, member, role=ProjectRole.MEMBER)
    grant_project_role(db_session, p1, viewer, role=ProjectRole.VIEWER)
    grant_project_role(db_session, p2, outsider, role=ProjectRole.OWNER)

    a1 = Agent(project_id=p1.id, name="Agent 1", framework="custom")
    a2 = Agent(project_id=p1.id, name="Agent 2", framework="custom")
    b1 = Agent(project_id=p2.id, name="Agent B1", framework="custom")
    db_session.add_all([a1, a2, b1])
    db_session.flush()

    base = f"/api/v1/projects/{p1.id}/agents/{a1.id}/api-keys"

    # Viewer and member cannot create keys.
    assert (
        client.post(base, json={"name": "v-key"}, headers=_jwt_header(viewer, settings)).status_code
        == 403
    )
    assert (
        client.post(base, json={"name": "m-key"}, headers=_jwt_header(member, settings)).status_code
        == 403
    )
    # Outsider gets 404.
    outsider_res = client.post(
        base,
        json={"name": "o-key"},
        headers=_jwt_header(outsider, settings),
    )
    assert outsider_res.status_code == 404

    # Admin creates key -> plaintext returned ONCE, HMAC hash persisted.
    create_res = client.post(
        base,
        json={"name": "prod-ingest"},
        headers=_jwt_header(admin, settings),
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    raw_key = created["api_key"]
    key_id = created["id"]
    assert raw_key.startswith("tl_test_")
    assert "key_hash" not in created

    db_key = db_session.get(AgentAPIKey, uuid.UUID(key_id))
    assert db_key is not None
    assert db_key.key_hash != raw_key
    assert db_key.key_hash == hash_api_key(
        raw_key, pepper=TEST_API_PEPPER, pepper_version=1
    ).key_hash

    # Viewer can list metadata; neither raw key nor key_hash appears.
    list_res = client.get(base, headers=_jwt_header(viewer, settings))
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert raw_key not in list_res.text
    assert db_key.key_hash not in list_res.text
    assert "api_key" not in list_res.json()["items"][0]

    # Cross-agent & cross-project management returns 404.
    assert (
        client.delete(
            f"/api/v1/projects/{p1.id}/agents/{a2.id}/api-keys/{key_id}",
            headers=_jwt_header(owner, settings),
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/projects/{p2.id}/agents/{b1.id}/api-keys/{key_id}",
            headers=_jwt_header(outsider, settings),
        ).status_code
        == 404
    )

    # Valid key ingests trace for its own agent -> 201.
    ok_res = client.post(
        "/api/v1/traces",
        json=_trace_payload(p1.id, a1.id),
        headers={"X-API-Key": raw_key},
    )
    assert ok_res.status_code == 201, ok_res.text

    # Same key cannot ingest for Agent 2 or Project 2 -> 403.
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p1.id, a2.id),
            headers={"X-API-Key": raw_key},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p2.id, b1.id),
            headers={"X-API-Key": raw_key},
        ).status_code
        == 403
    )

    # Missing, malformed, wrong-secret keys, and user JWTs all return 401.
    assert client.post("/api/v1/traces", json=_trace_payload(p1.id, a1.id)).status_code == 401
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p1.id, a1.id),
            headers={"X-API-Key": "not-a-valid-key"},
        ).status_code
        == 401
    )
    wrong_secret = raw_key[:-1] + ("A" if raw_key[-1] != "A" else "B")
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p1.id, a1.id),
            headers={"X-API-Key": wrong_secret},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p1.id, a1.id),
            headers=_jwt_header(owner, settings),
        ).status_code
        == 401
    )

    # Inactive agent rejects ingestion with 403.
    a1.is_active = False
    db_session.flush()
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p1.id, a1.id),
            headers={"X-API-Key": raw_key},
        ).status_code
        == 403
    )
    a1.is_active = True
    db_session.flush()

    # Viewer and member cannot revoke keys; owner revokes -> subsequent ingestion 401.
    assert (
        client.delete(f"{base}/{key_id}", headers=_jwt_header(viewer, settings)).status_code == 403
    )
    assert (
        client.delete(f"{base}/{key_id}", headers=_jwt_header(member, settings)).status_code == 403
    )
    assert (
        client.delete(f"{base}/{key_id}", headers=_jwt_header(owner, settings)).status_code == 204
    )
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(p1.id, a1.id),
            headers={"X-API-Key": raw_key},
        ).status_code
        == 401
    )


def test_expired_key_and_pepper_version_mismatch_rejected(
    api_client: tuple[TestClient, Settings],
    db_session: Session,
) -> None:
    client, settings = api_client
    owner = create_test_user(db_session)
    project = Project(name="Expiry Project")
    db_session.add(project)
    db_session.flush()
    grant_project_role(db_session, project, owner, role=ProjectRole.OWNER)
    agent = Agent(project_id=project.id, name="Expiry Agent", framework="custom")
    db_session.add(agent)
    db_session.flush()

    base = f"/api/v1/projects/{project.id}/agents/{agent.id}/api-keys"
    created = client.post(
        base,
        json={"name": "short-lived"},
        headers=_jwt_header(owner, settings),
    ).json()
    raw_key = created["api_key"]
    key_row = db_session.get(AgentAPIKey, uuid.UUID(created["id"]))
    assert key_row is not None

    # Force expiry in the past -> 401.
    past = datetime.now(UTC) - timedelta(hours=1)
    key_row.created_at = past - timedelta(days=1)
    key_row.expires_at = past
    db_session.flush()
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(project.id, agent.id),
            headers={"X-API-Key": raw_key},
        ).status_code
        == 401
    )

    # Restore expiry, bump server pepper_version -> 401 (fails securely on mismatch).
    key_row.expires_at = datetime.now(UTC) + timedelta(days=1)
    db_session.flush()
    rotated_settings = _make_settings(pepper_version=2)
    app.dependency_overrides[get_settings] = lambda: rotated_settings
    assert (
        client.post(
            "/api/v1/traces",
            json=_trace_payload(project.id, agent.id),
            headers={"X-API-Key": raw_key},
        ).status_code
        == 401
    )


def test_concurrent_revocation_and_authentication() -> None:
    """Authoritative DB check immediately rejects key after concurrent revocation."""
    factory = get_session_factory()
    settings = _make_settings()
    with factory() as db:
        owner = create_test_user(db)
        project = Project(name=f"ConcKey {uuid.uuid4().hex[:6]}")
        db.add(project)
        db.flush()
        grant_project_role(db, project, owner, role=ProjectRole.OWNER)
        agent = Agent(project_id=project.id, name="Conc Agent", framework="custom")
        db.add(agent)
        db.commit()
        uid, pid, aid = owner.id, project.id, agent.id

        record, raw_key = api_key_service.create_agent_api_key(
            db,
            project_id=pid,
            agent_id=aid,
            created_by_user_id=uid,
            payload=AgentAPIKeyCreateRequest(name="conc-key"),
            settings=settings,
        )
        kid = record.id

    def do_revoke() -> str:
        with factory() as rdb:
            api_key_service.revoke_agent_api_key(
                rdb,
                project_id=pid,
                agent_id=aid,
                key_id=kid,
                revoked_by_user_id=uid,
            )
            return "revoked"

    def do_auth() -> str:
        with factory() as adb:
            try:
                api_key_service.authenticate_agent_api_key(
                    adb,
                    raw_api_key=raw_key,
                    settings=settings,
                )
                return "ok"
            except UnauthorizedError:
                return "unauthorized"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_rev = pool.submit(do_revoke)
            f_auth = pool.submit(do_auth)
            assert f_rev.result() == "revoked"
            assert f_auth.result() in ("ok", "unauthorized")

        # After revocation completes, key MUST be rejected immediately.
        with factory() as vdb, pytest.raises(UnauthorizedError):
            api_key_service.authenticate_agent_api_key(
                vdb,
                raw_api_key=raw_key,
                settings=settings,
            )
    finally:
        with factory() as cdb:
            cdb.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": pid})
            cdb.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": uid})
            cdb.commit()
