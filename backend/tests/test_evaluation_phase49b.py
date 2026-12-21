"""Regression tests for Phase 4.9B category validation and snapshot reproducibility."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.exceptions import ValidationAppError
from app.db.session import get_engine
from app.evaluation import (
    CriterionConfig,
    EvaluationCategory,
    EvaluationDefinitionCreate,
    EvaluationEngine,
    build_default_registry,
    register_llm_judge_evaluator,
)
from app.evaluation.judge import JudgeRequest, JudgeResponse, JudgeUsage
from app.main import app
from app.models import Agent, EvaluationRun, Project, Trace, TraceStatus
from tests.auth_helpers import create_test_user, grant_project_role


class _StubJudgeProvider:
    provider_name = "stub"
    model_name = "stub-model"

    def evaluate(self, request: JudgeRequest) -> JudgeResponse:
        _ = request
        return JudgeResponse(
            provider=self.provider_name,
            model=self.model_name,
            raw_text=(
                '{"score": 0.9, "confidence": 0.8, "explanation": "ok", '
                '"evidence_references": [], "limitations": []}'
            ),
            latency_ms=5,
            usage=JudgeUsage(),
        )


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
def client(db_session: Session) -> Generator[TestClient, None, None]:
    owner = create_test_user(db_session)
    db_session.info["test_owner"] = owner

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: owner
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _seed_trace(session: Session) -> tuple[Project, Trace]:
    now = datetime.now(UTC)
    project = Project(name="P49B Project")
    session.add(project)
    session.flush()
    if "test_owner" in session.info:
        grant_project_role(session, project, session.info["test_owner"])
    agent = Agent(project=project, name="P49B Agent", framework="langgraph")
    trace = Trace(
        agent=agent,
        status=TraceStatus.COMPLETED.value,
        output_data={"answer": "Order shipped."},
        start_time=now,
        end_time=now + timedelta(milliseconds=20),
        total_latency_ms=20,
    )
    session.add_all([project, agent, trace])
    session.flush()
    return project, trace


def test_category_validation_api_and_engine(client: TestClient, db_session: Session) -> None:
    project, trace = _seed_trace(db_session)

    # Correct category accepted via API
    ok_res = client.post(
        f"/api/v1/projects/{project.id}/evaluation-definitions",
        json={
            "name": "Valid Category",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "trace_execution_success",
                    "metric_name": "exec_ok",
                    "category": "task_completion",
                    "params": {},
                }
            ],
        },
    )
    assert ok_res.status_code == 201
    assert ok_res.json()["criteria"][0]["category"] == "task_completion"

    # Mismatched category rejected via API (422) — never silently rewritten
    bad_res = client.post(
        f"/api/v1/projects/{project.id}/evaluation-definitions",
        json={
            "name": "Spoofed Category",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "trace_execution_success",
                    "metric_name": "fake_sec",
                    "category": "security",
                    "params": {},
                }
            ],
        },
    )
    assert bad_res.status_code == 422
    assert "requires category 'task_completion'" in bad_res.json()["detail"]

    # Direct engine invocation also rejects mismatched category without persisting a run
    runs_before = db_session.scalar(select(func.count(EvaluationRun.id))) or 0
    engine = EvaluationEngine(build_default_registry())
    with pytest.raises(ValidationAppError, match="requires category 'task_completion'"):
        engine.evaluate_trace(
            db_session,
            trace.id,
            definition=EvaluationDefinitionCreate(
                project_id=project.id,
                name="Direct Spoof",
                version="1.0.0",
                criteria=[
                    CriterionConfig(
                        type="trace_execution_success",
                        metric_name="fake_sec",
                        category=EvaluationCategory.SECURITY,
                        params={},
                    )
                ],
            ),
        )
    assert (db_session.scalar(select(func.count(EvaluationRun.id))) or 0) == runs_before

    # LLM judge remains allowed across supported categories
    for cat in ("task_completion", "response_correctness", "security"):
        res = client.post(
            f"/api/v1/projects/{project.id}/evaluation-definitions",
            json={
                "name": f"Judge {cat}",
                "version": "1.0.0",
                "criteria": [
                    {
                        "type": "llm_judge",
                        "metric_name": f"judge_{cat}",
                        "category": cat,
                        "params": {"rubric": "Check criterion."},
                    }
                ],
            },
        )
        assert res.status_code == 201
        assert res.json()["criteria"][0]["category"] == cat

    # Direct engine execution of llm_judge with non-default category succeeds cleanly
    reg = build_default_registry()
    register_llm_judge_evaluator(
        reg,
        _StubJudgeProvider(),
        server_enabled=False,
        credentials_configured=False,
    )
    outcome = EvaluationEngine(reg).evaluate_trace(
        db_session,
        trace.id,
        definition=EvaluationDefinitionCreate(
            project_id=project.id,
            name="Judge Direct Security",
            version="1.0.0",
            criteria=[
                CriterionConfig(
                    type="llm_judge",
                    metric_name="sec_judge",
                    category=EvaluationCategory.SECURITY,
                    params={"rubric": "Check policy compliance."},
                )
            ],
        ),
    )
    assert outcome.results[0].category is EvaluationCategory.SECURITY


def test_definition_snapshot_preserves_include_warnings(db_session: Session) -> None:
    project, trace = _seed_trace(db_session)
    registry = build_default_registry()
    criterion = CriterionConfig(
        type="trace_execution_success",
        metric_name="exec_ok",
        category=EvaluationCategory.TASK_COMPLETION,
        params={},
    )

    for label, engine in (
        ("default", EvaluationEngine(registry)),
        ("explicit_true", EvaluationEngine(registry, include_warnings=True)),
        ("explicit_false", EvaluationEngine(registry, include_warnings=False)),
    ):
        expected = label != "explicit_false"
        outcome = engine.evaluate_trace(
            db_session,
            trace.id,
            definition=EvaluationDefinitionCreate(
                project_id=project.id,
                name=f"Snap {label}",
                version="1.0.0",
                criteria=[criterion],
            ),
        )
        persisted = db_session.get(EvaluationRun, outcome.run_id)
        assert persisted is not None
        assert persisted.definition_snapshot["include_warnings"] is expected
        assert persisted.overall_score == Decimal("1.0000")
