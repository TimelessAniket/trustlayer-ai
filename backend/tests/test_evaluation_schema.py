"""PostgreSQL integration tests for Phase 4.2 evaluation schema evolution."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import (
    Agent,
    EvaluationDefinition,
    EvaluationResult,
    EvaluationResultStatus,
    EvaluationRun,
    Project,
    Trace,
    TraceStatus,
)


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Provide a PostgreSQL session isolated in a rolled-back transaction."""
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


def _seed_project_agent_trace(session: Session) -> tuple[Project, Agent, Trace]:
    project = Project(name="Eval Schema Project")
    agent = Agent(project=project, name="Eval Agent", framework="langgraph")
    trace = Trace(agent=agent, status=TraceStatus.COMPLETED.value)
    session.add_all([project, agent, trace])
    session.flush()
    return project, agent, trace


def test_evaluation_definition_relationships_and_constraints(db_session: Session) -> None:
    project_a, agent_a, trace_a = _seed_project_agent_trace(db_session)
    project_b = Project(name="Other Project")
    agent_b = Agent(project=project_b, name="Other Agent", framework="custom")
    db_session.add_all([project_b, agent_b])
    db_session.flush()

    defn = EvaluationDefinition(
        project_id=project_a.id,
        agent_id=agent_a.id,
        name="Support Eval",
        version="1.0.0",
        description="Reusable definition",
        criteria=[
            {
                "type": "max_latency",
                "metric_name": "latency",
                "category": "execution_quality",
            }
        ],
    )
    db_session.add(defn)
    db_session.flush()

    # Duplicate (project_id, name, version) rejected
    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationDefinition(
                project_id=project_a.id,
                name="Support Eval",
                version="1.0.0",
            )
        )
        db_session.flush()
    db_session.rollback()

    # Re-create inside clean savepoint after rollback
    project_a, agent_a, trace_a = _seed_project_agent_trace(db_session)
    project_b = Project(name="Other Project")
    agent_b = Agent(project=project_b, name="Other Agent", framework="custom")
    db_session.add_all([project_b, agent_b])
    db_session.flush()

    # Cross-project agent_id rejected by composite FK
    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationDefinition(
                project_id=project_a.id,
                agent_id=agent_b.id,
                name="Bad Scope",
                version="1.0.0",
            )
        )
        db_session.flush()
    db_session.rollback()

    # Definition deletion sets run.definition_id to NULL while preserving snapshot
    project_a, agent_a, trace_a = _seed_project_agent_trace(db_session)
    defn = EvaluationDefinition(
        project_id=project_a.id,
        agent_id=None,
        name="Project Wide Eval",
        version="1.0.0",
        criteria=[],
    )
    db_session.add(defn)
    db_session.flush()

    run = EvaluationRun(
        trace_id=trace_a.id,
        definition_id=defn.id,
        evaluator_version="0.1.0",
        definition_snapshot={"name": "Project Wide Eval", "version": "1.0.0"},
        category_scores={"execution_quality": {"score": 1.0}},
        idempotency_key="eval-key-1",
    )
    db_session.add(run)
    db_session.flush()
    run_id = run.id

    # Duplicate idempotency_key for same trace rejected
    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationRun(
                trace_id=trace_a.id,
                evaluator_version="0.1.0",
                idempotency_key="eval-key-1",
            )
        )
        db_session.flush()
    db_session.rollback()

    # Verify ON DELETE SET NULL
    project_a, agent_a, trace_a = _seed_project_agent_trace(db_session)
    defn = EvaluationDefinition(
        project_id=project_a.id,
        name="Temp Def",
        version="1.0.0",
    )
    db_session.add(defn)
    db_session.flush()
    run = EvaluationRun(
        trace_id=trace_a.id,
        definition_id=defn.id,
        evaluator_version="0.1.0",
        definition_snapshot={"version": "1.0.0"},
    )
    db_session.add(run)
    db_session.flush()
    run_id = run.id

    db_session.delete(defn)
    db_session.flush()
    db_session.expire_all()
    refreshed = db_session.get(EvaluationRun, run_id)
    assert refreshed is not None
    assert refreshed.definition_id is None
    assert refreshed.definition_snapshot == {"version": "1.0.0"}


def test_evaluation_result_statuses_constraints_and_unique_metric(db_session: Session) -> None:
    _project, _agent, trace = _seed_project_agent_trace(db_session)
    run = EvaluationRun(trace_id=trace.id, evaluator_version="0.1.0")
    db_session.add(run)
    db_session.flush()

    db_session.add_all(
        [
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="m_pass",
                status=EvaluationResultStatus.PASSED.value,
                category="task_completion",
                score=Decimal("1.0000"),
                passed=True,
                confidence=Decimal("0.9000"),
            ),
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="m_fail",
                status=EvaluationResultStatus.FAILED.value,
                category="tool_accuracy",
                score=Decimal("0.0000"),
                passed=False,
            ),
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="m_warn",
                status=EvaluationResultStatus.WARNING.value,
                category="security",
                score=Decimal("0.5000"),
                passed=None,
            ),
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="m_skip",
                status=EvaluationResultStatus.SKIPPED.value,
                category="response_correctness",
                score=None,
                passed=None,
            ),
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="m_err",
                status=EvaluationResultStatus.ERROR.value,
                category="execution_quality",
                score=None,
                passed=None,
            ),
        ]
    )
    db_session.flush()

    # Duplicate metric_name within one run rejected
    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="m_pass",
                status=EvaluationResultStatus.SKIPPED.value,
                score=None,
                passed=None,
            )
        )
        db_session.flush()
    db_session.rollback()

    # Skipped with non-null score rejected by CHECK constraint
    _project, _agent, trace = _seed_project_agent_trace(db_session)
    run = EvaluationRun(trace_id=trace.id, evaluator_version="0.1.0")
    db_session.add(run)
    db_session.flush()
    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name=f"bad-{uuid.uuid4().hex[:6]}",
                status=EvaluationResultStatus.SKIPPED.value,
                score=Decimal("0.0000"),
                passed=None,
            )
        )
        db_session.flush()
    db_session.rollback()

    # Out-of-range confidence rejected
    _project, _agent, trace = _seed_project_agent_trace(db_session)
    run = EvaluationRun(trace_id=trace.id, evaluator_version="0.1.0")
    db_session.add(run)
    db_session.flush()
    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationResult(
                evaluation_run_id=run.id,
                metric_name="bad_conf",
                status=EvaluationResultStatus.PASSED.value,
                score=Decimal("1.0000"),
                passed=True,
                confidence=Decimal("1.2000"),
            )
        )
        db_session.flush()
    db_session.rollback()
