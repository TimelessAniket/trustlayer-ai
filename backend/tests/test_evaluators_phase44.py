"""Tests for Phase 4.4 task completion & response correctness evaluators."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.session import get_engine
from app.evaluation import (
    CriterionConfig,
    EvaluationCategory,
    EvaluationDefinitionCreate,
    EvaluationEngine,
    EvaluationStatus,
    ExecutionCompletenessEvaluator,
    ExpectedOutputMatchEvaluator,
    ExpectedValueComparisonEvaluator,
    RequiredPhrasesEvaluator,
    SpanEvidence,
    TraceEvidence,
    TraceExecutionSuccessEvaluator,
    build_default_registry,
)
from app.evaluation.evidence import freeze_mapping, freeze_optional_mapping
from app.main import app
from app.models import (
    Agent,
    Project,
    Span,
    SpanStatus,
    SpanType,
    Trace,
    TraceStatus,
)


def _make_evidence(
    *,
    status: str = "completed",
    output_data: dict[str, Any] | None = None,
    end_time: datetime | None = None,
    spans: tuple[SpanEvidence, ...] = (),
) -> TraceEvidence:
    now = datetime.now(UTC)
    return TraceEvidence(
        trace_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_name="test-agent",
        agent_framework="langgraph",
        external_trace_id="ext-1",
        status=status,
        input_data=None,
        output_data=freeze_optional_mapping(output_data),
        error_message=None,
        start_time=now,
        end_time=end_time,
        total_latency_ms=100 if end_time is not None else None,
        created_at=now,
        spans=spans,
        llm_calls=(),
        tool_calls=(),
    )


def _make_span(
    *,
    status: str = "completed",
    parent_span_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> SpanEvidence:
    now = datetime.now(UTC)
    return SpanEvidence(
        id=uuid.uuid4(),
        parent_span_id=parent_span_id,
        name="step",
        span_type="chain",
        status=status,
        input_data=None,
        output_data=None,
        metadata=freeze_mapping(metadata),
        start_time=now,
        end_time=now + timedelta(milliseconds=10) if status != "running" else None,
        latency_ms=10 if status != "running" else None,
    )


def _cfg(
    eval_type: str,
    metric: str,
    category: EvaluationCategory,
    params: dict[str, Any] | None = None,
) -> CriterionConfig:
    return CriterionConfig(
        type=eval_type,
        metric_name=metric,
        category=category,
        params={} if params is None else params,
    )


def test_registry_factory_and_isolation() -> None:
    r1 = build_default_registry()
    r2 = build_default_registry()
    assert r1 is not r2
    assert {
        "execution_completeness",
        "expected_output_match",
        "expected_value_comparison",
        "required_phrases",
        "trace_execution_success",
    }.issubset(set(r1.list_types()))
    assert r1.get("trace_execution_success").version == "1.0.0"
    assert r1.get("trace_execution_success").category is EvaluationCategory.TASK_COMPLETION
    assert r1.get("expected_output_match").category is EvaluationCategory.RESPONSE_CORRECTNESS


def test_trace_execution_success_semantics() -> None:
    ev = TraceExecutionSuccessEvaluator()
    cfg = _cfg("trace_execution_success", "exec_ok", EvaluationCategory.TASK_COMPLETION)

    passed = ev.evaluate(_make_evidence(status="completed"), cfg)
    assert passed.status is EvaluationStatus.PASSED
    assert passed.score == Decimal("1.0000")
    assert passed.passed is True
    assert passed.metadata["semantic_goal_verified"] is False

    failed = ev.evaluate(_make_evidence(status="failed"), cfg)
    assert failed.status is EvaluationStatus.FAILED
    assert failed.score == Decimal("0.0000")
    assert failed.metadata["interrupted"] is False

    interrupted_root = _make_span(status="failed", metadata={"interrupted": True})
    failed_int = ev.evaluate(_make_evidence(status="failed", spans=(interrupted_root,)), cfg)
    assert failed_int.status is EvaluationStatus.FAILED
    assert failed_int.metadata["interrupted"] is True

    running = ev.evaluate(_make_evidence(status="running"), cfg)
    assert running.status is EvaluationStatus.SKIPPED
    assert running.score is None

    with pytest.raises(ValueError):
        ev.evaluate(
            _make_evidence(),
            _cfg(
                "trace_execution_success",
                "exec_ok",
                EvaluationCategory.TASK_COMPLETION,
                {"unexpected": True},
            ),
        )


def test_execution_completeness_semantics() -> None:
    ev = ExecutionCompletenessEvaluator()
    now = datetime.now(UTC)
    root = _make_span(status="completed")
    child_ok = _make_span(status="completed", parent_span_id=root.id)
    child_fail = _make_span(status="failed", parent_span_id=root.id)
    child_run = _make_span(status="running", parent_span_id=root.id)
    child_int = _make_span(
        status="failed",
        parent_span_id=root.id,
        metadata={"interrupted": True},
    )

    cfg = _cfg("execution_completeness", "complete", EvaluationCategory.TASK_COMPLETION)
    assert ev.evaluate(_make_evidence(end_time=now, spans=(root, child_ok)), cfg).status is (
        EvaluationStatus.PASSED
    )

    # Running trace or no spans & no end_time -> skipped
    assert ev.evaluate(_make_evidence(status="running"), cfg).status is EvaluationStatus.SKIPPED
    assert ev.evaluate(_make_evidence(end_time=None, spans=()), cfg).status is (
        EvaluationStatus.SKIPPED
    )

    # Missing end_time -> failed
    miss_end = ev.evaluate(_make_evidence(end_time=None, spans=(root,)), cfg)
    assert miss_end.status is EvaluationStatus.FAILED

    # Running or interrupted spans -> failed
    assert ev.evaluate(_make_evidence(end_time=now, spans=(root, child_run)), cfg).status is (
        EvaluationStatus.FAILED
    )
    assert ev.evaluate(_make_evidence(end_time=now, spans=(root, child_int)), cfg).status is (
        EvaluationStatus.FAILED
    )

    # Failed child span -> failed by default, warning when configured
    res_fail = ev.evaluate(_make_evidence(end_time=now, spans=(root, child_fail)), cfg)
    assert res_fail.status is EvaluationStatus.FAILED
    assert res_fail.score == Decimal("0.5000")

    cfg_warn = _cfg(
        "execution_completeness",
        "complete",
        EvaluationCategory.TASK_COMPLETION,
        {"fail_on_failed_span": False},
    )
    res_warn = ev.evaluate(_make_evidence(end_time=now, spans=(root, child_fail)), cfg_warn)
    assert res_warn.status is EvaluationStatus.WARNING
    assert res_warn.passed is None

    # require_output=True with unavailable output_data -> skipped
    cfg_req = _cfg(
        "execution_completeness",
        "complete",
        EvaluationCategory.TASK_COMPLETION,
        {"require_output": True},
    )
    assert ev.evaluate(_make_evidence(end_time=now, spans=(root,), output_data=None), cfg_req).status is (  # noqa: E501
        EvaluationStatus.SKIPPED
    )


def test_expected_output_match_semantics() -> None:
    ev = ExpectedOutputMatchEvaluator()

    # Missing output_data -> skipped
    cfg_exact = _cfg(
        "expected_output_match",
        "match",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"expected": {"answer": "Shipped"}},
    )
    assert ev.evaluate(_make_evidence(output_data=None), cfg_exact).status is (
        EvaluationStatus.SKIPPED
    )
    assert ev.evaluate(_make_evidence(output_data={"answer": "Shipped"}), cfg_exact).status is (
        EvaluationStatus.PASSED
    )
    assert ev.evaluate(_make_evidence(output_data={"answer": "Delayed"}), cfg_exact).status is (
        EvaluationStatus.FAILED
    )

    # bool vs int strictness
    cfg_int = _cfg(
        "expected_output_match",
        "match",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"expected": 1, "output_path": "count"},
    )
    assert ev.evaluate(_make_evidence(output_data={"count": True}), cfg_int).status is (
        EvaluationStatus.FAILED
    )

    # normalized_text
    cfg_norm = _cfg(
        "expected_output_match",
        "match",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {
            "expected": "Your Order Is Shipped",
            "output_path": "reply.text",
            "match_mode": "normalized_text",
        },
    )
    assert (
        ev.evaluate(
            _make_evidence(output_data={"reply": {"text": "  your   order\nis shipped  "}}),
            cfg_norm,
        ).status
        is EvaluationStatus.PASSED
    )
    assert ev.evaluate(_make_evidence(output_data={"reply": {}}), cfg_norm).status is (
        EvaluationStatus.FAILED
    )

    # Invalid configs
    for bad in (
        {},
        {"expected": "x", "match_mode": "fuzzy"},
        {"expected": 123, "match_mode": "normalized_text"},
        {"expected": "a" * 10_005},
        {"expected": "x", "extra_key": 1},
    ):
        with pytest.raises(ValueError):
            ev.validate_params(bad)


def test_required_phrases_and_value_comparison() -> None:
    rp = RequiredPhrasesEvaluator()
    cfg_all = _cfg(
        "required_phrases",
        "phrases",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"phrases": ["order", "shipped"], "output_path": "answer"},
    )
    assert rp.evaluate(_make_evidence(output_data=None), cfg_all).status is (
        EvaluationStatus.SKIPPED
    )
    assert rp.evaluate(_make_evidence(output_data={"answer": "Order shipped."}), cfg_all).score == (
        Decimal("1.0000")
    )
    partial = rp.evaluate(_make_evidence(output_data={"answer": "Order pending."}), cfg_all)
    assert partial.status is EvaluationStatus.FAILED
    assert partial.score == Decimal("0.5000")
    assert partial.metadata["missing_phrases"] == ["shipped"]

    cfg_any = _cfg(
        "required_phrases",
        "phrases",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"phrases": ["order", "shipped"], "match_all": False, "case_sensitive": True},
    )
    any_res = rp.evaluate(_make_evidence(output_data={"nested": "order confirmed"}), cfg_any)
    assert any_res.status is EvaluationStatus.PASSED
    assert any_res.score == Decimal("0.5000")

    assert rp.evaluate(_make_evidence(output_data={"count": 5}), _cfg(
        "required_phrases",
        "phrases",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"phrases": ["order"]},
    )).status is EvaluationStatus.SKIPPED

    with pytest.raises(ValueError):
        rp.validate_params({"phrases": []})
    with pytest.raises(ValueError):
        rp.validate_params({"phrases": ["   "]})

    vc = ExpectedValueComparisonEvaluator()
    cfg_tol = _cfg(
        "expected_value_comparison",
        "score_check",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"output_path": "confidence", "operator": "eq", "expected": 0.9, "tolerance": 0.05},
    )
    assert vc.evaluate(_make_evidence(output_data={"confidence": 0.92}), cfg_tol).status is (
        EvaluationStatus.PASSED
    )
    assert vc.evaluate(_make_evidence(output_data={"confidence": "0.9"}), cfg_tol).status is (
        EvaluationStatus.FAILED
    )

    cfg_gt = _cfg(
        "expected_value_comparison",
        "gt_check",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"output_path": "items", "operator": "gte", "expected": 2},
    )
    assert vc.evaluate(_make_evidence(output_data={"items": 3}), cfg_gt).status is (
        EvaluationStatus.PASSED
    )
    assert vc.evaluate(_make_evidence(output_data={"items": "bad"}), cfg_gt).status is (
        EvaluationStatus.FAILED
    )

    cfg_set = _cfg(
        "expected_value_comparison",
        "set_check",
        EvaluationCategory.RESPONSE_CORRECTNESS,
        {"output_path": "tier", "operator": "in_set", "expected": ["gold", "silver"]},
    )
    assert vc.evaluate(_make_evidence(output_data={"tier": "gold"}), cfg_set).status is (
        EvaluationStatus.PASSED
    )

    with pytest.raises(ValueError):
        vc.validate_params({"output_path": "x", "operator": "gt", "expected": True})
    with pytest.raises(ValueError):
        vc.validate_params({"output_path": "x", "operator": "in_set", "expected": []})


def test_phase44_evaluators_end_to_end_with_engine_and_postgres() -> None:
    engine_db = get_engine()
    conn = engine_db.connect()
    tx = conn.begin()
    db_session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        def override_get_db() -> Generator[Session, None, None]:
            yield db_session

        from app.api.deps import get_current_user
        from tests.auth_helpers import create_test_user, grant_project_role

        owner = create_test_user(db_session)
        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_current_user] = lambda: owner
        now = datetime.now(UTC)
        project = Project(name="P44 Project")
        db_session.add(project)
        db_session.flush()
        grant_project_role(db_session, project, owner)
        agent = Agent(project=project, name="P44 Agent", framework="langgraph")
        trace = Trace(
            agent=agent,
            status=TraceStatus.COMPLETED.value,
            output_data={
                "answer": "  Your order ORD-7 is SHIPPED  ",
                "confidence": 0.94,
            },
            start_time=now,
            end_time=now + timedelta(milliseconds=120),
            total_latency_ms=120,
        )
        root = Span(
            trace=trace,
            name="LangGraph",
            span_type=SpanType.AGENT.value,
            status=SpanStatus.COMPLETED.value,
            start_time=now,
            end_time=now + timedelta(milliseconds=120),
            latency_ms=120,
        )
        db_session.add_all([project, agent, trace, root])
        db_session.flush()

        registry = build_default_registry()
        eval_engine = EvaluationEngine(registry)
        outcome = eval_engine.evaluate_trace(
            db_session,
            trace.id,
            definition=EvaluationDefinitionCreate(
                project_id=project.id,
                name="Phase 4.4 Full Suite",
                version="1.0.0",
                criteria=[
                    _cfg(
                        "trace_execution_success",
                        "exec_success",
                        EvaluationCategory.TASK_COMPLETION,
                    ),
                    _cfg(
                        "execution_completeness",
                        "exec_complete",
                        EvaluationCategory.TASK_COMPLETION,
                    ),
                    _cfg(
                        "expected_output_match",
                        "answer_match",
                        EvaluationCategory.RESPONSE_CORRECTNESS,
                        {
                            "expected": "your order ord-7 is shipped",
                            "output_path": "answer",
                            "match_mode": "normalized_text",
                        },
                    ),
                    _cfg(
                        "required_phrases",
                        "answer_phrases",
                        EvaluationCategory.RESPONSE_CORRECTNESS,
                        {"phrases": ["ORD-7", "shipped"], "output_path": "answer"},
                    ),
                    _cfg(
                        "expected_value_comparison",
                        "conf_check",
                        EvaluationCategory.RESPONSE_CORRECTNESS,
                        {"output_path": "confidence", "operator": "gte", "expected": 0.9},
                    ),
                ],
            ),
        )

        assert outcome.status == "completed"
        assert outcome.summary.passed == 5
        assert outcome.summary.overall_score == Decimal("1.0000")

        with TestClient(app) as client:
            res = client.get(f"/api/v1/evaluations/{outcome.run_id}")
            assert res.status_code == 200
            body = res.json()
            assert body["overall_score"] == "1.0000"
            assert len(body["results"]) == 5
            assert set(body["category_scores"].keys()) == {
                "task_completion",
                "response_correctness",
            }
    finally:
        app.dependency_overrides.clear()
        db_session.close()
        tx.rollback()
        conn.close()
