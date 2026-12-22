from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.db.session import get_engine
from app.main import app
from app.models import (
    Agent,
    EvaluationRun,
    EvaluationRunStatus,
    LLMCall,
    Project,
    ProjectRole,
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


def _make_client(db_session: Session, user=None) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db_session
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    else:
        app.dependency_overrides.pop(get_current_user, None)
    return TestClient(app)


def test_analytics_requires_authentication_and_enforces_rbac(db_session: Session) -> None:
    project = Project(name="Analytics Auth Project")
    other_project = Project(name="Other Project")
    db_session.add_all([project, other_project])
    db_session.flush()

    other_agent = Agent(project_id=other_project.id, name="Foreign Agent", framework="custom")
    db_session.add(other_agent)
    db_session.flush()

    viewer = create_test_user(db_session, email="analytics-viewer@example.com")
    outsider = create_test_user(db_session, email="analytics-outsider@example.com")
    grant_project_role(db_session, project, viewer, role=ProjectRole.VIEWER)

    try:
        # Anonymous rejected with 401
        with _make_client(db_session, None) as anon_client:
            assert (
                anon_client.get(f"/api/v1/projects/{project.id}/analytics/summary").status_code
                == 401
            )
            assert (
                anon_client.get(f"/api/v1/projects/{project.id}/analytics/trends").status_code
                == 401
            )
            assert (
                anon_client.get(f"/api/v1/projects/{project.id}/agents/metrics").status_code == 401
            )

        # Outsider blocked with 404
        with _make_client(db_session, outsider) as out_client:
            assert (
                out_client.get(f"/api/v1/projects/{project.id}/analytics/summary").status_code
                == 404
            )
            assert (
                out_client.get(f"/api/v1/projects/{project.id}/analytics/trends").status_code == 404
            )
            assert (
                out_client.get(f"/api/v1/projects/{project.id}/agents/metrics").status_code == 404
            )

        # Viewer allowed & empty project returns honest zeros/nulls
        with _make_client(db_session, viewer) as viewer_client:
            summary_resp = viewer_client.get(f"/api/v1/projects/{project.id}/analytics/summary")
            assert summary_resp.status_code == 200
            summary = summary_resp.json()
            assert summary["traces"]["total"] == 0
            assert summary["traces"]["success_rate"] is None
            assert summary["latency_ms"]["sample_count"] == 0
            assert summary["latency_ms"]["avg"] is None
            assert summary["latency_ms"]["p50"] is None
            assert summary["latency_ms"]["p95"] is None
            assert summary["tokens"]["total_tokens"] == 0
            assert summary["cost"]["total_estimated_cost"] is None
            assert summary["cost"]["priced_call_count"] == 0
            assert summary["cost"]["total_call_count"] == 0
            assert summary["tool_calls"]["failure_rate"] is None
            assert summary["evaluations"]["avg_overall_score"] is None

            # Cross-project agent_id rejected with 404
            assert (
                viewer_client.get(
                    f"/api/v1/projects/{project.id}/analytics/summary?agent_id={other_agent.id}"
                ).status_code
                == 404
            )
            # Non-existent agent_id rejected with 404
            assert (
                viewer_client.get(
                    f"/api/v1/projects/{project.id}/analytics/summary?agent_id={uuid.uuid4()}"
                ).status_code
                == 404
            )
            # Reversed date range rejected with 422
            assert (
                viewer_client.get(
                    f"/api/v1/projects/{project.id}/analytics/summary"
                    "?start_from=2026-12-20T00:00:00Z&start_to=2026-12-10T00:00:00Z"
                ).status_code
                == 422
            )
            # Naive datetime rejected with 422
            assert (
                viewer_client.get(
                    f"/api/v1/projects/{project.id}/analytics/trends?start_from=2026-12-10T00:00:00"
                ).status_code
                == 422
            )
    finally:
        app.dependency_overrides.clear()


def test_analytics_aggregations_no_cartesian_duplication_and_null_handling(
    db_session: Session,
) -> None:
    project = Project(name="Analytics Math Project")
    db_session.add(project)
    db_session.flush()

    viewer = create_test_user(db_session, email="analytics-math@example.com")
    grant_project_role(db_session, project, viewer, role=ProjectRole.VIEWER)

    agent_active = Agent(
        project_id=project.id, name="Alpha Bot", framework="langgraph", is_active=True
    )
    agent_empty = Agent(project_id=project.id, name="Idle Bot", framework="custom", is_active=True)
    db_session.add_all([agent_active, agent_empty])
    db_session.flush()

    day1 = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    day2 = datetime(2026, 12, 11, 14, 0, tzinfo=UTC)

    # Trace 1: completed, latency 100ms, 2 spans, 2 LLM calls (1 priced, 1 unpriced),
    # 2 tool calls, 2 eval runs (1 scored, 1 null)
    t1 = Trace(
        agent_id=agent_active.id,
        status=TraceStatus.COMPLETED.value,
        start_time=day1,
        end_time=day1 + timedelta(milliseconds=100),
        total_latency_ms=100,
    )
    # Trace 2: completed, latency 300ms
    t2 = Trace(
        agent_id=agent_active.id,
        status=TraceStatus.COMPLETED.value,
        start_time=day1 + timedelta(hours=1),
        end_time=day1 + timedelta(hours=1, milliseconds=300),
        total_latency_ms=300,
    )
    # Trace 3: failed, latency 500ms
    t3 = Trace(
        agent_id=agent_active.id,
        status=TraceStatus.FAILED.value,
        start_time=day2,
        end_time=day2 + timedelta(milliseconds=500),
        total_latency_ms=500,
    )
    # Trace 4: running, null latency (excluded from terminal denominator & latency stats)
    t4 = Trace(
        agent_id=agent_active.id,
        status=TraceStatus.RUNNING.value,
        start_time=day2 + timedelta(hours=2),
        end_time=None,
        total_latency_ms=None,
    )
    db_session.add_all([t1, t2, t3, t4])
    db_session.flush()

    s1 = Span(
        trace_id=t1.id,
        name="s1",
        span_type=SpanType.AGENT.value,
        status=SpanStatus.COMPLETED.value,
        start_time=day1,
    )
    s2 = Span(
        trace_id=t1.id,
        name="s2",
        span_type=SpanType.TOOL.value,
        status=SpanStatus.COMPLETED.value,
        start_time=day1,
    )
    s3 = Span(
        trace_id=t3.id,
        name="s3",
        span_type=SpanType.LLM.value,
        status=SpanStatus.FAILED.value,
        start_time=day2,
    )
    db_session.add_all([s1, s2, s3])
    db_session.flush()

    # LLM calls (partially priced)
    db_session.add_all(
        [
            LLMCall(
                span_id=s1.id,
                provider="openai",
                model_name="gpt-4o-mini",
                input_tokens=100,
                output_tokens=50,
                total_tokens=150,
                estimated_cost=Decimal("0.001250"),
            ),
            LLMCall(
                span_id=s2.id,
                provider="openai",
                model_name="gpt-4o-mini",
                input_tokens=200,
                output_tokens=100,
                total_tokens=300,
                estimated_cost=None,
            ),
        ]
    )

    # Tool calls: 1 completed, 1 failed, 1 running (failure rate = 1 / 2 = 0.5000)
    db_session.add_all(
        [
            ToolCall(span_id=s1.id, tool_name="search", status=ToolCallStatus.COMPLETED.value),
            ToolCall(span_id=s2.id, tool_name="lookup", status=ToolCallStatus.FAILED.value),
            ToolCall(span_id=s3.id, tool_name="pending_tool", status=ToolCallStatus.RUNNING.value),
        ]
    )

    # Evaluation runs: 1 scored (0.8000), 1 null score, 1 scored on day2 (0.6000)
    db_session.add_all(
        [
            EvaluationRun(
                trace_id=t1.id,
                evaluator_version="1.0.0",
                status=EvaluationRunStatus.COMPLETED.value,
                overall_score=Decimal("0.8000"),
            ),
            EvaluationRun(
                trace_id=t1.id,
                evaluator_version="1.0.0",
                status=EvaluationRunStatus.COMPLETED.value,
                overall_score=None,
            ),
            EvaluationRun(
                trace_id=t3.id,
                evaluator_version="1.0.0",
                status=EvaluationRunStatus.COMPLETED.value,
                overall_score=Decimal("0.6000"),
            ),
        ]
    )
    db_session.flush()

    try:
        with _make_client(db_session, viewer) as client:
            # Summary check
            summary = client.get(f"/api/v1/projects/{project.id}/analytics/summary").json()
            assert summary["traces"] == {
                "total": 4,
                "completed": 2,
                "failed": 1,
                "running": 1,
                "terminal_count": 3,
                "success_rate": "0.6667",
            }
            assert summary["latency_ms"]["sample_count"] == 3
            assert summary["latency_ms"]["avg"] == 300.0
            assert summary["latency_ms"]["p50"] == 300.0
            assert summary["latency_ms"]["p95"] == 480.0
            assert summary["tokens"] == {
                "llm_call_count": 2,
                "input_tokens": 300,
                "output_tokens": 150,
                "total_tokens": 450,
            }
            assert summary["cost"] == {
                "total_estimated_cost": "0.001250",
                "priced_call_count": 1,
                "total_call_count": 2,
            }
            assert summary["tool_calls"] == {
                "total": 3,
                "completed": 1,
                "failed": 1,
                "running": 1,
                "terminal_count": 2,
                "failure_rate": "0.5000",
            }
            assert summary["evaluations"] == {
                "run_count": 3,
                "scored_run_count": 2,
                "avg_overall_score": "0.7000",
            }

            # Trends check (daily UTC buckets)
            trends = client.get(f"/api/v1/projects/{project.id}/analytics/trends?bucket=day").json()
            assert trends["bucket"] == "day"
            assert len(trends["items"]) == 2
            b1, b2 = trends["items"]
            assert b1["bucket_start"].startswith("2026-12-10T00:00:00")
            assert b1["trace_count"] == 2
            assert b1["total_tokens"] == 450
            assert b1["total_estimated_cost"] == "0.001250"
            assert b1["priced_call_count"] == 1
            assert b1["avg_overall_score"] == "0.8000"
            assert b1["scored_run_count"] == 1

            assert b2["bucket_start"].startswith("2026-12-11T00:00:00")
            assert b2["trace_count"] == 2
            assert b2["failed_count"] == 1
            assert b2["running_count"] == 1
            assert b2["total_tokens"] == 0
            assert b2["total_estimated_cost"] is None
            assert b2["priced_call_count"] == 0
            assert b2["avg_overall_score"] == "0.6000"
            assert b2["scored_run_count"] == 1

            # Agent metrics includes zero-trace agent
            agents_metrics = client.get(f"/api/v1/projects/{project.id}/agents/metrics").json()
            assert len(agents_metrics["items"]) == 2
            first, second = agents_metrics["items"]
            assert first["agent_name"] == "Alpha Bot"
            assert first["trace_count"] == 4
            assert first["completed_count"] == 2
            assert first["failed_count"] == 1
            assert first["running_count"] == 1
            assert first["avg_latency_ms"] == 300.0
            assert first["last_trace_at"] is not None

            assert second["agent_name"] == "Idle Bot"
            assert second["trace_count"] == 0
            assert second["avg_latency_ms"] is None
            assert second["last_trace_at"] is None
    finally:
        app.dependency_overrides.clear()


def test_analytics_all_running_and_completely_unpriced(db_session: Session) -> None:
    project = Project(name="Unpriced Running Project")
    db_session.add(project)
    db_session.flush()

    viewer = create_test_user(db_session, email="analytics-unpriced@example.com")
    grant_project_role(db_session, project, viewer, role=ProjectRole.VIEWER)

    agent = Agent(project_id=project.id, name="Runner", framework="custom")
    db_session.add(agent)
    db_session.flush()

    now = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    trace = Trace(
        agent_id=agent.id,
        status=TraceStatus.RUNNING.value,
        start_time=now,
        total_latency_ms=None,
    )
    db_session.add(trace)
    db_session.flush()

    span = Span(
        trace_id=trace.id,
        name="s",
        span_type=SpanType.LLM.value,
        status=SpanStatus.RUNNING.value,
        start_time=now,
    )
    db_session.add(span)
    db_session.flush()

    db_session.add(
        LLMCall(
            span_id=span.id,
            provider="openai",
            model_name="gpt-4o",
            input_tokens=10,
            output_tokens=20,
            total_tokens=30,
            estimated_cost=None,
        )
    )
    db_session.flush()

    try:
        with _make_client(db_session, viewer) as client:
            summary = client.get(f"/api/v1/projects/{project.id}/analytics/summary").json()
            assert summary["traces"]["terminal_count"] == 0
            assert summary["traces"]["success_rate"] is None
            assert summary["latency_ms"]["sample_count"] == 0
            assert summary["latency_ms"]["avg"] is None
            assert summary["cost"]["total_estimated_cost"] is None
            assert summary["cost"]["priced_call_count"] == 0
            assert summary["cost"]["total_call_count"] == 1
            assert summary["tokens"]["total_tokens"] == 30
    finally:
        app.dependency_overrides.clear()
