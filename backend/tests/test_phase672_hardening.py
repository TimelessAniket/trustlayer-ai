from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.db.session import get_engine
from app.main import app
from app.models import Agent, EvaluationDefinition, Project, ProjectRole
from tests.auth_helpers import create_test_user, grant_project_role


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Isolated PostgreSQL session rolled back completely after each test."""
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


def _make_client(db_session: Session, user) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_patch_project_returns_authoritative_current_user_role(db_session: Session) -> None:
    project = Project(name="Role Echo Project", description="Initial")
    db_session.add(project)
    db_session.flush()

    owner = create_test_user(db_session, email="patch-owner@example.com")
    admin = create_test_user(db_session, email="patch-admin@example.com")
    grant_project_role(db_session, project, owner, role=ProjectRole.OWNER)
    grant_project_role(db_session, project, admin, role=ProjectRole.ADMIN)

    try:
        with _make_client(db_session, admin) as client:
            resp = client.patch(
                f"/api/v1/projects/{project.id}",
                json={"name": "Updated By Admin"},
            )
            assert resp.status_code == 200
            assert resp.json()["current_user_role"] == "admin"

        with _make_client(db_session, owner) as client:
            resp = client.patch(
                f"/api/v1/projects/{project.id}",
                json={"name": "Updated By Owner"},
            )
            assert resp.status_code == 200
            assert resp.json()["current_user_role"] == "owner"
    finally:
        app.dependency_overrides.clear()


def test_list_evaluation_definitions_validates_agent_ownership(db_session: Session) -> None:
    project = Project(name="Def Owner Project")
    other_project = Project(name="Def Foreign Project")
    db_session.add_all([project, other_project])
    db_session.flush()

    valid_agent = Agent(project_id=project.id, name="Valid Agent", framework="custom")
    foreign_agent = Agent(project_id=other_project.id, name="Foreign Agent", framework="custom")
    db_session.add_all([valid_agent, foreign_agent])
    db_session.flush()

    db_session.add(
        EvaluationDefinition(
            project_id=project.id,
            agent_id=valid_agent.id,
            name="agent-def",
            version="1.0.0",
            criteria=[
                {
                    "type": "trace_execution_success",
                    "metric_name": "exec_ok",
                    "category": "task_completion",
                    "params": {},
                    "weight": "1",
                }
            ],
            is_active=True,
        )
    )
    db_session.flush()

    viewer = create_test_user(db_session, email="def-viewer@example.com")
    outsider = create_test_user(db_session, email="def-outsider@example.com")
    grant_project_role(db_session, project, viewer, role=ProjectRole.VIEWER)

    try:
        with _make_client(db_session, viewer) as client:
            # Valid project agent succeeds and filters
            ok_resp = client.get(
                f"/api/v1/projects/{project.id}/evaluation-definitions?agent_id={valid_agent.id}"
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["total"] == 1
            assert ok_resp.json()["items"][0]["name"] == "agent-def"

            # Nonexistent agent returns 404
            missing_resp = client.get(
                f"/api/v1/projects/{project.id}/evaluation-definitions?agent_id={uuid.uuid4()}"
            )
            assert missing_resp.status_code == 404

            # Foreign project agent returns 404
            foreign_resp = client.get(
                f"/api/v1/projects/{project.id}/evaluation-definitions?agent_id={foreign_agent.id}"
            )
            assert foreign_resp.status_code == 404

        with _make_client(db_session, outsider) as client:
            # Unauthorized user cannot access project definitions at all
            unauth_resp = client.get(
                f"/api/v1/projects/{project.id}/evaluation-definitions?agent_id={valid_agent.id}"
            )
            assert unauth_resp.status_code == 404
    finally:
        app.dependency_overrides.clear()
