"""Integration tests for Phase 5A.5 project membership, RBAC, and cross-tenant isolation."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_settings
from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.core.security import create_access_token
from app.db.session import get_engine, get_session_factory
from app.main import app
from app.models import (
    Agent,
    EvaluationDefinition,
    EvaluationResult,
    EvaluationRun,
    Project,
    ProjectMembership,
    ProjectRole,
    Span,
    SpanStatus,
    SpanType,
    Trace,
    TraceStatus,
    User,
)
from app.schemas.membership import ProjectMemberRoleUpdateRequest
from app.services import authorization_service, membership_service
from tests.auth_helpers import create_test_user, grant_project_role

TEST_JWT_SECRET = "phase-5a5-rbac-test-jwt-secret-key-32-bytes!"
TEST_API_PEPPER = "phase-5a5-rbac-test-api-pepper-key-32-bytes!"


def _test_settings() -> Settings:
    return Settings(
        app_env="test",
        auth_jwt_secret_key=TEST_JWT_SECRET,
        auth_api_key_pepper=TEST_API_PEPPER,
        auth_jwt_issuer="trustlayer-ai-rbac-test",
        auth_jwt_audience="trustlayer-ai-api-rbac-test",
        auth_access_token_ttl_minutes=15,
        auth_refresh_token_ttl_days=14,
    )


def _auth_header(user: User, settings: Settings) -> dict[str, str]:
    token = create_access_token(
        subject=user.id,
        secret_key=settings.auth_jwt_secret_key,
        issuer=settings.auth_jwt_issuer,
        audience=settings.auth_jwt_audience,
        ttl_minutes=settings.auth_access_token_ttl_minutes,
    )
    return {"Authorization": f"Bearer {token}"}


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
    settings = _test_settings()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    # Ensure no test override leaks into real JWT checks.
    app.dependency_overrides.pop(get_current_user, None)
    try:
        with TestClient(app) as client:
            yield client, settings
    finally:
        app.dependency_overrides.clear()


def _seed_project_graph(
    db: Session,
    owner: User,
    *,
    name: str = "RBAC Project",
) -> dict[str, object]:
    now = datetime.now(UTC)
    project = Project(name=name)
    db.add(project)
    db.flush()
    grant_project_role(db, project, owner, role=ProjectRole.OWNER)

    agent = Agent(project_id=project.id, name="Scoped Agent", framework="custom")
    trace = Trace(
        agent=agent,
        status=TraceStatus.COMPLETED.value,
        input_data={"q": "hi"},
        output_data={"a": "hello"},
        start_time=now,
        end_time=now + timedelta(milliseconds=10),
        total_latency_ms=10,
    )
    span = Span(
        trace=trace,
        name="root",
        span_type=SpanType.AGENT.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now,
        end_time=now + timedelta(milliseconds=10),
        latency_ms=10,
    )
    defn = EvaluationDefinition(
        project_id=project.id,
        name="Exec Suite",
        version="1.0.0",
        criteria=[
            {
                "type": "trace_execution_success",
                "metric_name": "exec_ok",
                "category": "task_completion",
                "params": {},
            }
        ],
    )
    run = EvaluationRun(
        trace=trace,
        definition=defn,
        evaluator_version="0.1.0",
        status="completed",
    )
    result = EvaluationResult(
        evaluation_run=run,
        metric_name="exec_ok",
        status="passed",
        score=1,
        passed=True,
    )
    db.add_all([agent, trace, span, defn, run, result])
    db.flush()
    return {
        "project": project,
        "agent": agent,
        "trace": trace,
        "defn": defn,
        "run": run,
    }


def test_unauthenticated_access_returns_401_except_public_and_deferred_ingest(
    api_client: tuple[TestClient, Settings],
) -> None:
    client, _settings = api_client
    rid = uuid.uuid4()

    # Health stays public.
    assert client.get("/api/v1/health").status_code == 200

    protected = [
        ("GET", "/api/v1/projects"),
        ("POST", "/api/v1/projects"),
        ("GET", f"/api/v1/projects/{rid}"),
        ("PATCH", f"/api/v1/projects/{rid}"),
        ("DELETE", f"/api/v1/projects/{rid}"),
        ("GET", f"/api/v1/projects/{rid}/members"),
        ("POST", f"/api/v1/projects/{rid}/members"),
        ("PATCH", f"/api/v1/projects/{rid}/members/{rid}"),
        ("DELETE", f"/api/v1/projects/{rid}/members/{rid}"),
        ("GET", f"/api/v1/projects/{rid}/agents"),
        ("POST", f"/api/v1/projects/{rid}/agents"),
        ("GET", f"/api/v1/agents/{rid}"),
        ("PATCH", f"/api/v1/agents/{rid}"),
        ("PATCH", f"/api/v1/agents/{rid}/status"),
        ("DELETE", f"/api/v1/agents/{rid}"),
        ("GET", "/api/v1/traces"),
        ("GET", f"/api/v1/traces/{rid}"),
        ("GET", f"/api/v1/traces/{rid}/spans"),
        ("GET", f"/api/v1/traces/{rid}/llm-calls"),
        ("GET", f"/api/v1/traces/{rid}/tool-calls"),
        ("GET", f"/api/v1/projects/{rid}/evaluation-definitions"),
        ("POST", f"/api/v1/projects/{rid}/evaluation-definitions"),
        ("GET", f"/api/v1/evaluation-definitions/{rid}"),
        ("PATCH", f"/api/v1/evaluation-definitions/{rid}/status"),
        ("GET", "/api/v1/evaluations"),
        ("POST", "/api/v1/evaluations"),
        ("GET", f"/api/v1/evaluations/{rid}"),
        ("GET", f"/api/v1/evaluations/{rid}/results"),
    ]
    for method, path in protected:
        res = client.request(method, path)
        assert res.status_code == 401, f"{method} {path} returned {res.status_code}"


def test_role_hierarchy_and_cross_project_isolation(
    api_client: tuple[TestClient, Settings],
    db_session: Session,
) -> None:
    client, settings = api_client
    owner = create_test_user(db_session)
    admin = create_test_user(db_session)
    member = create_test_user(db_session)
    viewer = create_test_user(db_session)
    outsider = create_test_user(db_session)

    ws_a = _seed_project_graph(db_session, owner, name="Project A")
    ws_b = _seed_project_graph(db_session, outsider, name="Project B")

    proj_a: Project = ws_a["project"]  # type: ignore[assignment]
    agent_a: Agent = ws_a["agent"]  # type: ignore[assignment]
    trace_a: Trace = ws_a["trace"]  # type: ignore[assignment]
    defn_a: EvaluationDefinition = ws_a["defn"]  # type: ignore[assignment]
    run_a: EvaluationRun = ws_a["run"]  # type: ignore[assignment]
    proj_b: Project = ws_b["project"]  # type: ignore[assignment]
    defn_b: EvaluationDefinition = ws_b["defn"]  # type: ignore[assignment]

    grant_project_role(db_session, proj_a, admin, role=ProjectRole.ADMIN)
    grant_project_role(db_session, proj_a, member, role=ProjectRole.MEMBER)
    grant_project_role(db_session, proj_a, viewer, role=ProjectRole.VIEWER)

    # Project list is automatically scoped per user.
    owner_list = client.get("/api/v1/projects", headers=_auth_header(owner, settings))
    assert owner_list.status_code == 200
    assert [p["id"] for p in owner_list.json()["items"]] == [str(proj_a.id)]

    # Outsider receives 404 (not 403) on EVERY project A resource and nested UUID.
    out_h = _auth_header(outsider, settings)
    assert client.get(f"/api/v1/projects/{proj_a.id}", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/projects/{proj_a.id}/members", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/projects/{proj_a.id}/agents", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/agents/{agent_a.id}", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/traces/{trace_a.id}", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/traces/{trace_a.id}/spans", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/traces/{trace_a.id}/llm-calls", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/traces/{trace_a.id}/tool-calls", headers=out_h).status_code == 404
    assert (
        client.get(f"/api/v1/evaluation-definitions/{defn_a.id}", headers=out_h).status_code == 404
    )
    assert client.get(f"/api/v1/evaluations/{run_a.id}", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/evaluations/{run_a.id}/results", headers=out_h).status_code == 404
    assert client.get(f"/api/v1/traces?project_id={proj_a.id}", headers=out_h).status_code == 404
    assert (
        client.get(f"/api/v1/evaluations?project_id={proj_a.id}", headers=out_h).status_code == 404
    )

    # Viewer can read, cannot mutate anything.
    view_h = _auth_header(viewer, settings)
    assert client.get(f"/api/v1/projects/{proj_a.id}", headers=view_h).status_code == 200
    assert client.get(f"/api/v1/traces/{trace_a.id}/spans", headers=view_h).status_code == 200
    assert (
        client.patch(
            f"/api/v1/projects/{proj_a.id}",
            json={"name": "Nope"},
            headers=view_h,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{proj_a.id}/agents",
            json={"name": "Viewer Agent"},
            headers=view_h,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/evaluations",
            json={"trace_id": str(trace_a.id), "definition_id": str(defn_a.id)},
            headers=view_h,
        ).status_code
        == 403
    )

    # Member can create/update agents & run evaluations, cannot do admin/owner operations.
    mem_h = _auth_header(member, settings)
    created_agent = client.post(
        f"/api/v1/projects/{proj_a.id}/agents",
        json={"name": "Member Agent", "framework": "custom"},
        headers=mem_h,
    )
    assert created_agent.status_code == 201
    assert (
        client.patch(
            f"/api/v1/agents/{agent_a.id}/status",
            json={"is_active": False},
            headers=mem_h,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/projects/{proj_a.id}",
            json={"name": "Member Rename"},
            headers=mem_h,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/evaluation-definitions/{defn_a.id}/status",
            json={"is_active": False},
            headers=mem_h,
        ).status_code
        == 403
    )
    eval_res = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": str(defn_a.id)},
        headers=mem_h,
    )
    assert eval_res.status_code == 201

    # Cross-project evaluation (even for user who owns both projects!) rejected with 422.
    grant_project_role(db_session, proj_b, member, role=ProjectRole.MEMBER)
    cross_eval = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": str(defn_b.id)},
        headers=mem_h,
    )
    assert cross_eval.status_code == 422

    # Admin can update project, toggle agent status, and manage definitions,
    # but CANNOT delete project/agent or change membership roles / assign owner.
    adm_h = _auth_header(admin, settings)
    assert (
        client.patch(
            f"/api/v1/projects/{proj_a.id}",
            json={"name": "Admin Renamed"},
            headers=adm_h,
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/agents/{agent_a.id}/status",
            json={"is_active": True},
            headers=adm_h,
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/evaluation-definitions/{defn_a.id}/status",
            json={"is_active": False},
            headers=adm_h,
        ).status_code
        == 200
    )
    assert client.delete(f"/api/v1/projects/{proj_a.id}", headers=adm_h).status_code == 403
    assert client.delete(f"/api/v1/agents/{agent_a.id}", headers=adm_h).status_code == 403
    assert (
        client.patch(
            f"/api/v1/projects/{proj_a.id}/members/{viewer.id}",
            json={"role": "admin"},
            headers=adm_h,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/projects/{proj_a.id}/members/{viewer.id}",
            headers=adm_h,
        ).status_code
        == 403
    )

    # Admin cannot add someone as owner.
    extra = create_test_user(db_session)
    assert (
        client.post(
            f"/api/v1/projects/{proj_a.id}/members",
            json={"email": extra.email, "role": "owner"},
            headers=adm_h,
        ).status_code
        == 403
    )

    # Owner can delete agent and project.
    own_h = _auth_header(owner, settings)
    assert client.delete(f"/api/v1/agents/{agent_a.id}", headers=own_h).status_code == 204
    assert client.delete(f"/api/v1/projects/{proj_a.id}", headers=own_h).status_code == 204


def test_membership_api_creator_ownership_and_last_owner_invariant(
    api_client: tuple[TestClient, Settings],
    db_session: Session,
) -> None:
    client, settings = api_client
    creator = create_test_user(db_session)
    second = create_test_user(db_session)
    own_h = _auth_header(creator, settings)

    # Creating a project automatically assigns creator as owner.
    pr = client.post("/api/v1/projects", json={"name": "Creator Workspace"}, headers=own_h)
    assert pr.status_code == 201
    pid = pr.json()["id"]

    members = client.get(f"/api/v1/projects/{pid}/members", headers=own_h)
    assert members.status_code == 200
    assert members.json()["total"] == 1
    assert members.json()["items"][0]["user_id"] == str(creator.id)
    assert members.json()["items"][0]["role"] == "owner"

    # Last owner cannot demote or remove themselves.
    assert (
        client.patch(
            f"/api/v1/projects/{pid}/members/{creator.id}",
            json={"role": "admin"},
            headers=own_h,
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/v1/projects/{pid}/members/{creator.id}",
            headers=own_h,
        ).status_code
        == 409
    )

    # Add second user as member (case-insensitive email); duplicate returns 409.
    added = client.post(
        f"/api/v1/projects/{pid}/members",
        json={"email": second.email.upper(), "role": "member"},
        headers=own_h,
    )
    assert added.status_code == 201
    dup = client.post(
        f"/api/v1/projects/{pid}/members",
        json={"email": second.email, "role": "viewer"},
        headers=own_h,
    )
    assert dup.status_code == 409

    # Promote second to owner; now creator can step down to admin.
    assert (
        client.patch(
            f"/api/v1/projects/{pid}/members/{second.id}",
            json={"role": "owner"},
            headers=own_h,
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/projects/{pid}/members/{creator.id}",
            json={"role": "admin"},
            headers=own_h,
        ).status_code
        == 200
    )


def test_concurrent_owner_demotions_preserve_last_owner() -> None:
    """Two co-owners concurrently demoting each other must leave >= 1 owner."""
    factory = get_session_factory()
    with factory() as setup_db:
        owner1 = create_test_user(setup_db)
        owner2 = create_test_user(setup_db)
        project = Project(name=f"Concurrent Owner {uuid.uuid4().hex[:6]}")
        setup_db.add(project)
        setup_db.flush()
        grant_project_role(setup_db, project, owner1, role=ProjectRole.OWNER)
        grant_project_role(setup_db, project, owner2, role=ProjectRole.OWNER)
        pid, u1, u2 = project.id, owner1.id, owner2.id
        setup_db.commit()

    def attempt_demote(pair: tuple[uuid.UUID, uuid.UUID]) -> str:
        actor_id, target_id = pair
        with factory() as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            access = authorization_service.get_project_access(
                db, actor, pid, min_role=ProjectRole.OWNER
            )
            try:
                membership_service.update_project_member_role(
                    db,
                    access,
                    target_id,
                    ProjectMemberRoleUpdateRequest(role=ProjectRole.ADMIN),
                )
                return "ok"
            except ConflictError:
                db.rollback()
                return "conflict"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = sorted(pool.map(attempt_demote, [(u1, u2), (u2, u1)]))

        assert outcomes == ["conflict", "ok"]
        with factory() as verify_db:
            owner_count = verify_db.scalar(
                select(func.count(ProjectMembership.id)).where(
                    ProjectMembership.project_id == pid,
                    ProjectMembership.role == ProjectRole.OWNER.value,
                )
            )
            assert owner_count == 1
    finally:
        with factory() as cleanup_db:
            cleanup_db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": pid})
            cleanup_db.execute(
                text("DELETE FROM users WHERE id = ANY(:ids)"),
                {"ids": [u1, u2]},
            )
            cleanup_db.commit()
