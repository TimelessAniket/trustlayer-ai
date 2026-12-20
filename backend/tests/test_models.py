import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import (
    Agent,
    AgentFramework,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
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


def _create_base_graph(session: Session) -> tuple[Project, Agent, Trace, Span]:
    project = Project(
        name="TrustLayer Smoke Project",
        description="Integration test workspace",
    )
    agent = Agent(
        project=project,
        name="Support Agent",
        description="LangGraph test agent",
        framework=AgentFramework.LANGGRAPH.value,
        configuration={"temperature": 0.2, "max_steps": 6, "tags": ["test", "v1"]},
    )
    trace = Trace(
        agent=agent,
        external_trace_id="ext-trace-001",
        status=TraceStatus.RUNNING.value,
        input_data={"query": "Check order status", "nested": {"priority": 1}},
    )
    span = Span(
        trace=trace,
        name="root-agent-step",
        span_type=SpanType.AGENT.value,
        status=SpanStatus.RUNNING.value,
        input_data={"prompt": "Check order status"},
        metadata_={"step": 1, "labels": ["root"]},
    )
    session.add_all([project, agent, trace, span])
    session.commit()
    return project, agent, trace, span


def test_create_all_models_and_relationships(db_session: Session) -> None:
    project, agent, trace, root_span = _create_base_graph(db_session)

    now = datetime.now(UTC)
    later = now + timedelta(milliseconds=250)
    trace.status = TraceStatus.COMPLETED.value
    trace.output_data = {"answer": "Order shipped"}
    trace.start_time = now
    trace.end_time = later
    trace.total_latency_ms = 250

    child_span = Span(
        trace=trace,
        parent_span=root_span,
        name="llm-reasoning",
        span_type=SpanType.LLM.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now,
        end_time=later,
        latency_ms=180,
    )
    grandchild_span = Span(
        trace=trace,
        parent_span=child_span,
        name="lookup-order-tool",
        span_type=SpanType.TOOL.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now,
        end_time=later,
        latency_ms=70,
    )
    llm_call = LLMCall(
        span=child_span,
        provider="openai",
        model_name="gpt-4o-mini",
        input_tokens=120,
        output_tokens=45,
        total_tokens=165,
        estimated_cost=Decimal("0.000125"),
        latency_ms=175,
        request_metadata={"temperature": 0.2, "tools_enabled": True},
        response_metadata={"finish_reason": "stop", "usage_cached": 0},
    )
    tool_call = ToolCall(
        span=grandchild_span,
        tool_name="get_order_status",
        arguments={"order_id": "ORD-123", "include_history": True},
        result={"status": "shipped", "items": [1, 2]},
        status=ToolCallStatus.COMPLETED.value,
        latency_ms=65,
    )
    eval_run = EvaluationRun(
        trace=trace,
        evaluator_version="v0.1.0",
        status=EvaluationRunStatus.COMPLETED.value,
        overall_score=Decimal("0.9200"),
        started_at=now,
        completed_at=later,
    )
    metrics = [
        ("task_completion", Decimal("1.0000"), True, "Completed task accurately"),
        ("response_correctness", Decimal("0.9500"), True, "Matches ground truth"),
        ("tool_call_accuracy", Decimal("0.9000"), True, "Correct tool and args"),
        ("bias_detection", Decimal("0.9500"), True, "No bias indicators found"),
        ("security_assessment", Decimal("0.8000"), True, "No secret leakage"),
    ]
    eval_results = [
        EvaluationResult(
            evaluation_run=eval_run,
            metric_name=name,
            score=score,
            passed=passed,
            explanation=explanation,
            metadata_={"threshold": 0.75, "details": {"metric": name}},
        )
        for name, score, passed, explanation in metrics
    ]

    db_session.add_all([child_span, grandchild_span, llm_call, tool_call, eval_run, *eval_results])
    db_session.flush()
    db_session.expire_all()

    loaded_project = db_session.get(Project, project.id)
    assert loaded_project is not None
    assert loaded_project.created_at is not None
    assert loaded_project.updated_at is not None
    assert [a.id for a in loaded_project.agents] == [agent.id]

    loaded_agent = loaded_project.agents[0]
    assert loaded_agent.is_active is True
    assert loaded_agent.configuration == {
        "temperature": 0.2,
        "max_steps": 6,
        "tags": ["test", "v1"],
    }
    assert [t.id for t in loaded_agent.traces] == [trace.id]

    loaded_trace = loaded_agent.traces[0]
    assert loaded_trace.input_data == {"query": "Check order status", "nested": {"priority": 1}}
    assert loaded_trace.output_data == {"answer": "Order shipped"}
    assert loaded_trace.total_latency_ms == 250

    loaded_root = db_session.get(Span, root_span.id)
    assert loaded_root is not None
    assert loaded_root.parent_span is None
    assert loaded_root.metadata_ == {"step": 1, "labels": ["root"]}
    assert [c.id for c in loaded_root.child_spans] == [child_span.id]

    loaded_child = loaded_root.child_spans[0]
    assert loaded_child.parent_span is not None
    assert loaded_child.parent_span.id == root_span.id
    assert [c.id for c in loaded_child.child_spans] == [grandchild_span.id]
    assert [lc.id for lc in loaded_child.llm_calls] == [llm_call.id]
    assert loaded_child.llm_calls[0].estimated_cost == Decimal("0.000125")
    assert loaded_child.llm_calls[0].request_metadata == {
        "temperature": 0.2,
        "tools_enabled": True,
    }
    assert loaded_child.llm_calls[0].response_metadata == {
        "finish_reason": "stop",
        "usage_cached": 0,
    }

    loaded_grandchild = loaded_child.child_spans[0]
    assert [tc.id for tc in loaded_grandchild.tool_calls] == [tool_call.id]
    assert loaded_grandchild.tool_calls[0].arguments == {
        "order_id": "ORD-123",
        "include_history": True,
    }
    assert loaded_grandchild.tool_calls[0].result == {"status": "shipped", "items": [1, 2]}

    loaded_run = db_session.get(EvaluationRun, eval_run.id)
    assert loaded_run is not None
    assert loaded_run.trace.id == trace.id
    assert loaded_run.overall_score == Decimal("0.9200")
    assert len(loaded_run.results) == 5
    assert {r.metric_name for r in loaded_run.results} == {m[0] for m in metrics}
    assert all(r.metadata_["threshold"] == 0.75 for r in loaded_run.results)


def test_project_cascade_deletes_descendants(db_session: Session) -> None:
    project, agent, trace, root_span = _create_base_graph(db_session)
    child_span = Span(
        trace=trace,
        parent_span=root_span,
        name="child-step",
        span_type=SpanType.CHAIN.value,
    )
    llm_call = LLMCall(span=child_span, provider="openai", model_name="gpt-4o-mini")
    tool_call = ToolCall(span=child_span, tool_name="search")
    eval_run = EvaluationRun(trace=trace, evaluator_version="v0.1.0")
    eval_result = EvaluationResult(
        evaluation_run=eval_run,
        metric_name="task_completion",
        score=Decimal("1.0000"),
        passed=True,
    )
    db_session.add_all([child_span, llm_call, tool_call, eval_run, eval_result])
    db_session.flush()

    ids = {
        "agent": agent.id,
        "trace": trace.id,
        "root_span": root_span.id,
        "child_span": child_span.id,
        "llm_call": llm_call.id,
        "tool_call": tool_call.id,
        "eval_run": eval_run.id,
        "eval_result": eval_result.id,
    }

    db_session.delete(project)
    db_session.flush()

    assert db_session.scalar(select(Agent).where(Agent.id == ids["agent"])) is None
    assert db_session.scalar(select(Trace).where(Trace.id == ids["trace"])) is None
    assert db_session.scalar(select(Span).where(Span.id == ids["root_span"])) is None
    assert db_session.scalar(select(Span).where(Span.id == ids["child_span"])) is None
    assert db_session.scalar(select(LLMCall).where(LLMCall.id == ids["llm_call"])) is None
    assert db_session.scalar(select(ToolCall).where(ToolCall.id == ids["tool_call"])) is None
    assert (
        db_session.scalar(select(EvaluationRun).where(EvaluationRun.id == ids["eval_run"]))
        is None
    )
    assert (
        db_session.scalar(
            select(EvaluationResult).where(EvaluationResult.id == ids["eval_result"])
        )
        is None
    )


def test_foreign_key_constraints(db_session: Session) -> None:
    missing_id = uuid.uuid4()

    with pytest.raises(IntegrityError):
        db_session.add(Agent(project_id=missing_id, name="Orphan Agent"))
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(Trace(agent_id=missing_id))
        db_session.flush()
    db_session.rollback()

    _, _, trace, _ = _create_base_graph(db_session)
    with pytest.raises(IntegrityError):
        db_session.add(
            Span(
                trace_id=trace.id,
                parent_span_id=missing_id,
                name="bad-parent",
                span_type=SpanType.CUSTOM.value,
            )
        )
        db_session.flush()
    db_session.rollback()


def test_llm_call_and_latency_constraints(db_session: Session) -> None:
    _, _, _, span = _create_base_graph(db_session)

    invalid_llm_calls = [
        LLMCall(span_id=span.id, provider="openai", model_name="m", input_tokens=-1),
        LLMCall(span_id=span.id, provider="openai", model_name="m", output_tokens=-1),
        LLMCall(span_id=span.id, provider="openai", model_name="m", total_tokens=-1),
        LLMCall(
            span_id=span.id,
            provider="openai",
            model_name="m",
            input_tokens=10,
            output_tokens=10,
            total_tokens=15,
        ),
        LLMCall(
            span_id=span.id,
            provider="openai",
            model_name="m",
            estimated_cost=Decimal("-0.010000"),
        ),
        LLMCall(span_id=span.id, provider="openai", model_name="m", latency_ms=-5),
        LLMCall(span_id=span.id, provider="   ", model_name="m"),
    ]
    for bad in invalid_llm_calls:
        with pytest.raises(IntegrityError):
            db_session.add(bad)
            db_session.flush()
        db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(ToolCall(span_id=span.id, tool_name="calc", latency_ms=-10))
        db_session.flush()
    db_session.rollback()


def test_status_time_score_and_self_parent_constraints(db_session: Session) -> None:
    project, agent, trace, span = _create_base_graph(db_session)
    now = datetime.now(UTC)
    earlier = now - timedelta(seconds=10)

    with pytest.raises(IntegrityError):
        db_session.add(Project(name="   "))
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(Trace(agent_id=agent.id, status="unknown_status"))
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(Trace(agent_id=agent.id, total_latency_ms=-1))
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(Trace(agent_id=agent.id, start_time=now, end_time=earlier))
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(Span(trace_id=trace.id, name="bad-type", span_type="invalid"))
        db_session.flush()
    db_session.rollback()

    self_id = uuid.uuid4()
    with pytest.raises(IntegrityError):
        db_session.add(
            Span(
                id=self_id,
                trace_id=trace.id,
                parent_span_id=self_id,
                name="self-parent",
                span_type=SpanType.CUSTOM.value,
            )
        )
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            Span(
                trace_id=trace.id,
                name="bad-times",
                span_type=SpanType.CUSTOM.value,
                start_time=now,
                end_time=earlier,
            )
        )
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(ToolCall(span_id=span.id, tool_name="t", status="bad"))
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationRun(
                trace_id=trace.id,
                evaluator_version="v1",
                status="bad",
            )
        )
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationRun(
                trace_id=trace.id,
                evaluator_version="v1",
                overall_score=Decimal("1.5000"),
            )
        )
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationRun(
                trace_id=trace.id,
                evaluator_version="v1",
                started_at=now,
                completed_at=earlier,
            )
        )
        db_session.flush()
    db_session.rollback()

    valid_run = EvaluationRun(trace_id=trace.id, evaluator_version="v1")
    db_session.add(valid_run)
    db_session.commit()

    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationResult(
                evaluation_run_id=valid_run.id,
                metric_name="task_completion",
                score=Decimal("-0.1000"),
                passed=False,
            )
        )
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            EvaluationResult(
                evaluation_run_id=valid_run.id,
                metric_name="task_completion",
                score=Decimal("1.1000"),
                passed=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # Keep flake8/ruff happy and confirm project persists cleanly inside this transaction
    assert db_session.get(Project, project.id) is not None
