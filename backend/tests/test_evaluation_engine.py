"""PostgreSQL integration tests for Phase 4.3 evidence loader and evaluation engine."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.db.session import get_engine
from app.evaluation import (
    BaseEvaluator,
    CriterionConfig,
    CriterionResult,
    EvaluationCategory,
    EvaluationDefinitionCreate,
    EvaluationEngine,
    EvaluationStatus,
    EvaluatorRegistry,
    TraceEvidence,
    load_trace_evidence,
)
from app.main import app
from app.models import (
    Agent,
    EvaluationDefinition,
    EvaluationResult,
    EvaluationRun,
    LLMCall,
    Project,
    Span,
    SpanStatus,
    SpanType,
    ToolCall,
    ToolCallStatus,
    Trace,
    TraceStatus,
)
from tests.auth_helpers import create_test_user, grant_project_role


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Provide a PostgreSQL session isolated in a rolled-back outer transaction."""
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


def _seed_trace(
    session: Session,
    *,
    input_data: dict[str, Any] | None = None,
    output_data: dict[str, Any] | None = None,
    usage_reported: bool | None = False,
    tool_result: dict[str, Any] | None = None,
) -> tuple[Project, Agent, Trace]:
    now = datetime.now(UTC)
    project = Project(name="Engine Test Project")
    session.add(project)
    session.flush()
    if "test_owner" in session.info:
        grant_project_role(session, project, session.info["test_owner"])
    agent = Agent(project=project, name="Engine Agent", framework="langgraph")
    trace = Trace(
        agent=agent,
        external_trace_id=f"ext-{uuid.uuid4().hex[:8]}",
        status=TraceStatus.COMPLETED.value,
        input_data=input_data,
        output_data=output_data,
        start_time=now,
        end_time=now + timedelta(milliseconds=150),
        total_latency_ms=150,
    )
    root = Span(
        trace=trace,
        name="LangGraph",
        span_type=SpanType.AGENT.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now,
        end_time=now + timedelta(milliseconds=150),
        latency_ms=150,
        metadata_={"tags": ["root"], "nested": {"items": [1, 2]}},
    )
    llm_span = Span(
        trace=trace,
        parent_span=root,
        name="chat",
        span_type=SpanType.LLM.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now + timedelta(milliseconds=10),
        end_time=now + timedelta(milliseconds=90),
        latency_ms=80,
    )
    tool_span = Span(
        trace=trace,
        parent_span=root,
        name="lookup",
        span_type=SpanType.TOOL.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now + timedelta(milliseconds=95),
        end_time=now + timedelta(milliseconds=140),
        latency_ms=45,
    )
    resp_meta: dict[str, Any] = {}
    if usage_reported is not None:
        resp_meta["usage_reported"] = usage_reported
    llm = LLMCall(
        span=llm_span,
        provider="fake",
        model_name="fake-model",
        input_tokens=10 if usage_reported else 0,
        output_tokens=5 if usage_reported else 0,
        total_tokens=15 if usage_reported else 0,
        estimated_cost=Decimal("0.000125"),
        latency_ms=80,
        request_metadata={"temperature": 0.0},
        response_metadata=resp_meta,
    )
    tool = ToolCall(
        span=tool_span,
        tool_name="order_lookup",
        arguments={"order_id": "ORD-1"},
        result=tool_result,
        status=ToolCallStatus.COMPLETED.value,
        latency_ms=40,
    )
    session.add_all([project, agent, trace, root, llm_span, tool_span, llm, tool])
    session.flush()
    return project, agent, trace


class _RecordingEvaluator(BaseEvaluator):
    evaluator_type = "test_pass"
    version = "1.2.0"
    category = EvaluationCategory.EXECUTION_QUALITY

    def __init__(self, order_log: list[str], score: Decimal = Decimal("1.0")) -> None:
        self._order_log = order_log
        self._score = score

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        assert isinstance(evidence, TraceEvidence)
        self._order_log.append(config.metric_name)
        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=(
                EvaluationStatus.PASSED
                if self._score >= Decimal("0.5")
                else EvaluationStatus.FAILED
            ),
            score=self._score,
            passed=self._score >= Decimal("0.5"),
            explanation="test evaluator",
        )


class _SkippingEvaluator(BaseEvaluator):
    evaluator_type = "test_skip"
    version = "1.0.0"
    category = EvaluationCategory.TASK_COMPLETION

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        _ = evidence
        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.SKIPPED,
            explanation="evidence unavailable",
        )


class _RaisingEvaluator(BaseEvaluator):
    evaluator_type = "test_boom"
    version = "1.0.0"
    category = EvaluationCategory.SECURITY

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        _ = (evidence, config)
        raise RuntimeError("SECRET_INTERNAL_TOKEN_SHOULD_NOT_LEAK")


class _BadOutputEvaluator(BaseEvaluator):
    evaluator_type = "test_bad_output"
    version = "1.0.0"
    category = EvaluationCategory.TOOL_ACCURACY

    def __init__(self, mode: str) -> None:
        self._mode = mode

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> Any:
        _ = evidence
        if self._mode == "type":
            return {"metric_name": config.metric_name, "score": 1.0}
        if self._mode == "metric":
            return CriterionResult(
                metric_name="hijacked_metric",
                category=config.category,
                status=EvaluationStatus.PASSED,
                score=Decimal("1.0"),
                passed=True,
            )
        return CriterionResult(
            metric_name=config.metric_name,
            category=EvaluationCategory.SECURITY,
            status=EvaluationStatus.PASSED,
            score=Decimal("1.0"),
            passed=True,
        )


def test_evidence_loader_immutability_missing_data_and_query_count(db_session: Session) -> None:
    project, agent, trace = _seed_trace(
        db_session,
        input_data=None,
        output_data={},
        usage_reported=None,
        tool_result=None,
    )

    statements: list[str] = []

    def count_queries(_conn: Any, _cursor: Any, stmt: str, *_args: Any) -> None:
        if stmt.lstrip().upper().startswith("SELECT"):
            statements.append(stmt)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", count_queries)
    try:
        evidence = load_trace_evidence(db_session, trace.id)
    finally:
        event.remove(engine, "before_cursor_execute", count_queries)

    # Flat bounded query count (trace+agent, spans, llm_calls, tool_calls)
    assert len(statements) == 4
    assert evidence.trace_id == trace.id
    assert evidence.project_id == project.id
    assert evidence.agent_id == agent.id
    # Missing None vs empty dict preserved distinctly
    assert evidence.input_data is None
    assert evidence.output_data == {}
    assert evidence.llm_calls[0].usage_reported is None
    assert evidence.llm_calls[0].estimated_cost == Decimal("0.000125")
    assert evidence.tool_calls[0].result is None
    assert evidence.spans[0].name == "LangGraph"
    assert len(evidence.spans) == 3

    # Deep immutability & zero ORM exposure
    assert not hasattr(evidence, "_sa_instance_state")
    with pytest.raises(AttributeError):
        evidence.status = "failed"  # type: ignore[misc]
    with pytest.raises(TypeError):
        evidence.spans[0].metadata["tags"] = []  # type: ignore[index]
    assert isinstance(evidence.spans[0].metadata["nested"]["items"], tuple)

    with pytest.raises(NotFoundError):
        load_trace_evidence(db_session, uuid.uuid4())


def test_engine_executes_deterministically_snapshots_and_persists(
    db_session: Session,
    client: TestClient,
) -> None:
    project, agent, trace = _seed_trace(
        db_session,
        input_data={"q": "hi"},
        output_data={"a": "hello"},
        usage_reported=True,
        tool_result={"status": "ok"},
    )
    defn = EvaluationDefinition(
        project_id=project.id,
        agent_id=agent.id,
        name="Determinism Eval",
        version="1.0.0",
        criteria=[
            {
                "type": "test_pass",
                "metric_name": "first_metric",
                "category": "execution_quality",
                "weight": "3",
            },
            {
                "type": "test_pass",
                "metric_name": "second_metric",
                "category": "execution_quality",
                "weight": "1",
            },
            {
                "type": "test_skip",
                "metric_name": "third_skip",
                "category": "task_completion",
            },
        ],
    )
    db_session.add(defn)
    db_session.flush()

    order: list[str] = []
    registry = EvaluatorRegistry()
    registry.register(_RecordingEvaluator(order, score=Decimal("1.0")))
    registry.register(_SkippingEvaluator())

    engine = EvaluationEngine(registry)
    outcome = engine.evaluate_trace(
        db_session,
        trace.id,
        definition_id=defn.id,
        idempotency_key="run-1",
    )

    assert order == ["first_metric", "second_metric"]
    assert outcome.status == "completed"
    assert outcome.summary.overall_score == Decimal("1.0000")
    assert outcome.summary.passed == 2
    assert outcome.summary.skipped == 1

    # Persisted snapshot includes exact evaluator versions and survives GET endpoint
    api_res = client.get(f"/api/v1/evaluations/{outcome.run_id}")
    assert api_res.status_code == 200
    body = api_res.json()
    assert body["definition_id"] == str(defn.id)
    assert body["definition_snapshot"]["evaluator_versions"]["first_metric"]["version"] == "1.2.0"
    assert body["overall_score"] == "1.0000"
    assert len(body["results"]) == 3

    # Duplicate idempotency_key rejected with ConflictError
    with pytest.raises(ConflictError):
        engine.evaluate_trace(
            db_session,
            trace.id,
            definition_id=defn.id,
            idempotency_key="run-1",
        )


def test_engine_handles_validation_errors_malformed_outputs_and_all_skipped(
    db_session: Session,
) -> None:
    project_a, agent_a, trace_a = _seed_trace(db_session)
    project_b = Project(name="Other")
    agent_b = Agent(project=project_b, name="Other Agent", framework="custom")
    db_session.add_all([project_b, agent_b])
    db_session.flush()

    order: list[str] = []
    registry = EvaluatorRegistry()
    registry.register(_RecordingEvaluator(order, score=Decimal("0.8")))
    registry.register(_SkippingEvaluator())
    registry.register(_RaisingEvaluator())
    registry.register(_BadOutputEvaluator("type"))

    engine = EvaluationEngine(registry)

    # Project mismatch
    with pytest.raises(ValidationAppError):
        engine.evaluate_trace(
            db_session,
            trace_a.id,
            definition=EvaluationDefinitionCreate(
                project_id=project_b.id,
                name="Wrong Project",
                version="1.0.0",
                criteria=[
                    CriterionConfig(
                        type="test_pass",
                        metric_name="m",
                        category=EvaluationCategory.EXECUTION_QUALITY,
                    )
                ],
            ),
        )

    # Agent mismatch
    agent_a2 = Agent(project=project_a, name="Second Agent", framework="custom")
    db_session.add(agent_a2)
    db_session.flush()
    with pytest.raises(ValidationAppError):
        engine.evaluate_trace(
            db_session,
            trace_a.id,
            definition=EvaluationDefinitionCreate(
                project_id=project_a.id,
                agent_id=agent_a2.id,
                name="Wrong Agent",
                version="1.0.0",
                criteria=[
                    CriterionConfig(
                        type="test_pass",
                        metric_name="m",
                        category=EvaluationCategory.EXECUTION_QUALITY,
                    )
                ],
            ),
        )

    # Missing evaluator type -> rejected before creating any run
    runs_before = db_session.scalar(select(func.count(EvaluationRun.id))) or 0
    with pytest.raises(ValidationAppError, match="not registered"):
        engine.evaluate_trace(
            db_session,
            trace_a.id,
            definition=EvaluationDefinitionCreate(
                project_id=project_a.id,
                name="Missing Eval",
                version="1.0.0",
                criteria=[
                    CriterionConfig(
                        type="unregistered_eval",
                        metric_name="m",
                        category=EvaluationCategory.EXECUTION_QUALITY,
                    )
                ],
            ),
        )
    assert (db_session.scalar(select(func.count(EvaluationRun.id))) or 0) == runs_before

    # Empty persisted definition rejected
    empty_def = EvaluationDefinition(
        project_id=project_a.id,
        name="Empty Def",
        version="1.0.0",
        criteria=[],
    )
    db_session.add(empty_def)
    db_session.flush()
    with pytest.raises(ValidationAppError, match="no criteria"):
        engine.evaluate_trace(db_session, trace_a.id, definition_id=empty_def.id)

    # Missing definition ID -> NotFoundError
    with pytest.raises(NotFoundError):
        engine.evaluate_trace(db_session, trace_a.id, definition_id=uuid.uuid4())

    # Exception isolation + malformed output -> ERROR without leaking secret message
    outcome = engine.evaluate_trace(
        db_session,
        trace_a.id,
        definition=EvaluationDefinitionCreate(
            project_id=project_a.id,
            name="Fault Tolerance",
            version="1.0.0",
            criteria=[
                CriterionConfig(
                    type="test_pass",
                    metric_name="ok_metric",
                    category=EvaluationCategory.EXECUTION_QUALITY,
                ),
                CriterionConfig(
                    type="test_boom",
                    metric_name="boom_metric",
                    category=EvaluationCategory.SECURITY,
                ),
                CriterionConfig(
                    type="test_bad_output",
                    metric_name="bad_metric",
                    category=EvaluationCategory.TOOL_ACCURACY,
                ),
            ],
        ),
    )
    assert outcome.summary.overall_score == Decimal("0.8000")
    assert outcome.summary.passed == 1
    assert outcome.summary.error == 2
    by_name = {r.metric_name: r for r in outcome.results}
    assert by_name["boom_metric"].status is EvaluationStatus.ERROR
    assert "SECRET_INTERNAL_TOKEN_SHOULD_NOT_LEAK" not in (
        by_name["boom_metric"].explanation or ""
    )
    assert by_name["bad_metric"].status is EvaluationStatus.ERROR

    # Mismatched metric_name and category rejected as ERROR
    mismatch_reg = EvaluatorRegistry()
    mismatch_reg.register(_BadOutputEvaluator("metric"))
    mismatch_engine = EvaluationEngine(mismatch_reg)
    mm_outcome = mismatch_engine.evaluate_trace(
        db_session,
        trace_a.id,
        definition=EvaluationDefinitionCreate(
            project_id=project_a.id,
            name="Mismatch",
            version="1.0.0",
            criteria=[
                CriterionConfig(
                    type="test_bad_output",
                    metric_name="expected_metric",
                    category=EvaluationCategory.TOOL_ACCURACY,
                )
            ],
        ),
    )
    assert mm_outcome.results[0].status is EvaluationStatus.ERROR
    assert mm_outcome.summary.overall_score is None

    # All skipped -> completed run with overall_score=None
    skip_outcome = engine.evaluate_trace(
        db_session,
        trace_a.id,
        definition=EvaluationDefinitionCreate(
            project_id=project_a.id,
            name="All Skipped",
            version="1.0.0",
            criteria=[
                CriterionConfig(
                    type="test_skip",
                    metric_name="skip_only",
                    category=EvaluationCategory.TASK_COMPLETION,
                )
            ],
        ),
    )
    assert skip_outcome.status == "completed"
    assert skip_outcome.summary.overall_score is None


def test_engine_rolls_back_atomically_on_persistence_failure(db_session: Session) -> None:
    project, _agent, trace = _seed_trace(db_session)
    db_session.commit()

    registry = EvaluatorRegistry()
    registry.register(_RecordingEvaluator([]))
    engine = EvaluationEngine(registry)

    runs_before = db_session.scalar(select(func.count(EvaluationRun.id))) or 0
    results_before = db_session.scalar(select(func.count(EvaluationResult.id))) or 0

    with patch.object(db_session, "commit", side_effect=RuntimeError("simulated commit failure")):
        with pytest.raises(RuntimeError, match="simulated commit failure"):
            engine.evaluate_trace(
                db_session,
                trace.id,
                definition=EvaluationDefinitionCreate(
                    project_id=project.id,
                    name="Rollback Test",
                    version="1.0.0",
                    criteria=[
                        CriterionConfig(
                            type="test_pass",
                            metric_name="m1",
                            category=EvaluationCategory.EXECUTION_QUALITY,
                        )
                    ],
                ),
            )

    assert (db_session.scalar(select(func.count(EvaluationRun.id))) or 0) == runs_before
    assert (db_session.scalar(select(func.count(EvaluationResult.id))) or 0) == results_before
