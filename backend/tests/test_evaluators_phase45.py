"""Tests for Phase 4.5 deterministic tool accuracy evaluators."""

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
    AllowedToolUsageEvaluator,
    CriterionConfig,
    EvaluationCategory,
    EvaluationDefinitionCreate,
    EvaluationEngine,
    EvaluationStatus,
    ProhibitedToolUsageEvaluator,
    RequiredToolUsageEvaluator,
    ToolArgumentValidationEvaluator,
    ToolCallEvidence,
    ToolExecutionSuccessRateEvaluator,
    TraceEvidence,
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
    ToolCall,
    ToolCallStatus,
    Trace,
    TraceStatus,
)


def _make_call(
    tool_name: str,
    *,
    status: str = "completed",
    arguments: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> ToolCallEvidence:
    return ToolCallEvidence(
        id=uuid.uuid4(),
        span_id=uuid.uuid4(),
        tool_name=tool_name,
        arguments=freeze_mapping(arguments),
        result=freeze_optional_mapping(result),
        status=status,
        error_message=error_message,
        latency_ms=25,
        created_at=datetime.now(UTC),
    )


def _make_evidence(tool_calls: tuple[ToolCallEvidence, ...] = ()) -> TraceEvidence:
    now = datetime.now(UTC)
    return TraceEvidence(
        trace_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_name="tool-agent",
        agent_framework="langgraph",
        external_trace_id="ext-tool-1",
        status="completed",
        input_data=None,
        output_data=None,
        error_message=None,
        start_time=now,
        end_time=now + timedelta(milliseconds=100),
        total_latency_ms=100,
        created_at=now,
        spans=(),
        llm_calls=(),
        tool_calls=tool_calls,
    )


def _cfg(
    eval_type: str,
    metric: str,
    params: dict[str, Any] | None = None,
) -> CriterionConfig:
    return CriterionConfig(
        type=eval_type,
        metric_name=metric,
        category=EvaluationCategory.TOOL_ACCURACY,
        params={} if params is None else params,
    )


def test_registry_registers_phase44_and_phase45_evaluators() -> None:
    reg = build_default_registry()
    expected = {
        "allowed_tool_usage",
        "execution_completeness",
        "expected_output_match",
        "expected_value_comparison",
        "prohibited_tool_usage",
        "required_phrases",
        "required_tool_usage",
        "tool_argument_validation",
        "tool_execution_success_rate",
        "trace_execution_success",
    }
    assert expected.issubset(set(reg.list_types()))
    for name in (
        "tool_execution_success_rate",
        "required_tool_usage",
        "allowed_tool_usage",
        "prohibited_tool_usage",
        "tool_argument_validation",
    ):
        ev = reg.get(name)
        assert ev.version == "1.0.0"
        assert ev.category is EvaluationCategory.TOOL_ACCURACY


def test_tool_execution_success_rate_semantics() -> None:
    ev = ToolExecutionSuccessRateEvaluator()
    cfg = _cfg("tool_execution_success_rate", "rate")

    # No tool calls -> skipped
    no_calls = ev.evaluate(_make_evidence(()), cfg)
    assert no_calls.status is EvaluationStatus.SKIPPED
    assert no_calls.score is None
    assert no_calls.metadata["capture_completeness_known"] is False

    # All running -> skipped when include_running_as_failed=False
    running_only = ev.evaluate(_make_evidence((_make_call("t1", status="running"),)), cfg)
    assert running_only.status is EvaluationStatus.SKIPPED

    # All running -> failed 0.0000 when include_running_as_failed=True
    cfg_incl = _cfg(
        "tool_execution_success_rate",
        "rate",
        {"include_running_as_failed": True},
    )
    run_fail = ev.evaluate(_make_evidence((_make_call("t1", status="running"),)), cfg_incl)
    assert run_fail.status is EvaluationStatus.FAILED
    assert run_fail.score == Decimal("0.0000")

    # All completed -> passed 1.0000
    all_ok = ev.evaluate(
        _make_evidence((_make_call("a"), _make_call("b"))),
        cfg,
    )
    assert all_ok.status is EvaluationStatus.PASSED
    assert all_ok.score == Decimal("1.0000")
    assert all_ok.metadata["result_correctness_verified"] is False

    # All failed -> failed 0.0000
    all_fail = ev.evaluate(
        _make_evidence((_make_call("a", status="failed", error_message="SECRET_ERR"),)),
        cfg,
    )
    assert all_fail.status is EvaluationStatus.FAILED
    assert all_fail.score == Decimal("0.0000")
    assert "SECRET_ERR" not in (all_fail.explanation or "")

    # Mixed 3 completed / 1 failed -> 0.7500
    mixed_ev = _make_evidence(
        (
            _make_call("a"),
            _make_call("b"),
            _make_call("c"),
            _make_call("d", status="failed"),
        )
    )
    assert ev.evaluate(mixed_ev, cfg).status is EvaluationStatus.FAILED
    assert ev.evaluate(mixed_ev, cfg).score == Decimal("0.7500")

    cfg_thresh = _cfg("tool_execution_success_rate", "rate", {"min_success_rate": 0.75})
    assert ev.evaluate(mixed_ev, cfg_thresh).status is EvaluationStatus.PASSED

    for bad in ({"min_success_rate": -0.1}, {"min_success_rate": 1.1}, {"min_success_rate": True}):
        with pytest.raises(ValueError):
            ev.validate_params(bad)


def test_required_allowed_and_prohibited_tool_usage() -> None:
    req = RequiredToolUsageEvaluator()
    allow = AllowedToolUsageEvaluator()
    prohib = ProhibitedToolUsageEvaluator()

    # Empty tool calls are ambiguous without capture-completeness metadata -> SKIPPED
    empty = _make_evidence(())
    req_empty = req.evaluate(empty, _cfg("required_tool_usage", "r", {"tools": ["search"]}))
    assert req_empty.status is EvaluationStatus.SKIPPED
    assert req_empty.score is None
    assert req_empty.passed is None
    assert req_empty.metadata["capture_completeness_known"] is False

    allow_empty = allow.evaluate(
        empty,
        _cfg("allowed_tool_usage", "a", {"allowed_tools": ["search"]}),
    )
    assert allow_empty.status is EvaluationStatus.SKIPPED
    assert allow_empty.score is None
    assert allow_empty.passed is None
    assert allow_empty.metadata["capture_completeness_known"] is False

    prohib_empty = prohib.evaluate(
        empty,
        _cfg("prohibited_tool_usage", "p", {"prohibited_tools": ["delete_db"]}),
    )
    assert prohib_empty.status is EvaluationStatus.SKIPPED
    assert prohib_empty.score is None
    assert prohib_empty.passed is None
    assert prohib_empty.metadata["capture_completeness_known"] is False

    # Repeated calls + partial coverage + require_completed
    calls = _make_evidence(
        (
            _make_call("search", status="completed"),
            _make_call("search", status="completed"),
            _make_call("lookup", status="failed"),
        )
    )
    r_all = req.evaluate(
        calls,
        _cfg("required_tool_usage", "r", {"tools": ["search", "lookup"]}),
    )
    assert r_all.status is EvaluationStatus.PASSED
    assert r_all.metadata["required_tool_call_counts"] == {"search": 2, "lookup": 1}

    r_comp = req.evaluate(
        calls,
        _cfg(
            "required_tool_usage",
            "r",
            {"tools": ["search", "lookup"], "require_completed": True},
        ),
    )
    assert r_comp.status is EvaluationStatus.FAILED
    assert r_comp.score == Decimal("0.5000")
    assert r_comp.metadata["missing_tools"] == ["lookup"]

    r_any = req.evaluate(
        calls,
        _cfg(
            "required_tool_usage",
            "r",
            {"tools": ["search", "other"], "match_all": False},
        ),
    )
    assert r_any.status is EvaluationStatus.PASSED
    assert r_any.score == Decimal("0.5000")

    # Allowlist: 2 of 3 allowed -> 0.6667 failed
    a_res = allow.evaluate(calls, _cfg("allowed_tool_usage", "a", {"allowed_tools": ["search"]}))
    assert a_res.status is EvaluationStatus.FAILED
    assert a_res.score == Decimal("0.6667")
    assert a_res.metadata["unexpected_tools"] == ["lookup"]

    # Prohibited: repeated prohibited call
    p_calls = _make_evidence(
        (
            _make_call("search"),
            _make_call("delete_db"),
            _make_call("delete_db"),
        )
    )
    p_res = prohib.evaluate(
        p_calls,
        _cfg("prohibited_tool_usage", "p", {"prohibited_tools": ["delete_db"]}),
    )
    assert p_res.status is EvaluationStatus.FAILED
    assert p_res.score == Decimal("0.3333")
    assert p_res.metadata["prohibited_call_count"] == 2
    assert p_res.metadata["prohibited_tools_called"] == ["delete_db"]

    # Invalid configs
    with pytest.raises(ValueError):
        req.validate_params({"tools": []})
    with pytest.raises(ValueError):
        req.validate_params({"tools": ["dup", "dup"]})
    with pytest.raises(ValueError):
        prohib.validate_params({"prohibited_tools": ["   "]})


def test_tool_argument_validation_privacy_and_strict_matching() -> None:
    ev = ToolArgumentValidationEvaluator()
    cfg = _cfg(
        "tool_argument_validation",
        "args",
        {
            "tool_name": "order_lookup",
            "required_keys": ["order_id"],
            "expected_values": {"region": "us", "priority": 1},
        },
    )

    # No matching call -> skipped
    assert ev.evaluate(_make_evidence((_make_call("other"),)), cfg).status is (
        EvaluationStatus.SKIPPED
    )

    # Empty {} arguments -> skipped by default (privacy-default protection)
    assert (
        ev.evaluate(_make_evidence((_make_call("order_lookup", arguments={}),)), cfg).status
        is EvaluationStatus.SKIPPED
    )

    # Explicit opt-out treats {} as failing missing keys
    cfg_strict = _cfg(
        "tool_argument_validation",
        "args",
        {
            "tool_name": "order_lookup",
            "required_keys": ["order_id"],
            "treat_empty_arguments_as_missing": False,
        },
    )
    assert (
        ev.evaluate(_make_evidence((_make_call("order_lookup", arguments={}),)), cfg_strict).status
        is EvaluationStatus.FAILED
    )

    # Matching & strict bool vs int + no raw secret values echoed
    ok_call = _make_call(
        "order_lookup",
        arguments={"order_id": "SECRET_ORDER_99", "region": "us", "priority": 1},
    )
    res_ok = ev.evaluate(_make_evidence((ok_call,)), cfg)
    assert res_ok.status is EvaluationStatus.PASSED
    assert "SECRET_ORDER_99" not in (res_ok.explanation or "")
    assert "SECRET_ORDER_99" not in str(res_ok.metadata)

    bool_call = _make_call(
        "order_lookup",
        arguments={"order_id": "ORD-1", "region": "us", "priority": True},
    )
    res_bool = ev.evaluate(_make_evidence((bool_call,)), cfg)
    assert res_bool.status is EvaluationStatus.FAILED
    assert res_bool.metadata["mismatched_keys"] == ["priority"]

    # check_mode='any_call'
    cfg_any = _cfg(
        "tool_argument_validation",
        "args",
        {
            "tool_name": "order_lookup",
            "required_keys": ["order_id"],
            "check_mode": "any_call",
        },
    )
    mixed = _make_evidence(
        (
            _make_call("order_lookup", arguments={"wrong": "x"}),
            _make_call("order_lookup", arguments={"order_id": "ORD-2"}),
        )
    )
    res_any = ev.evaluate(mixed, cfg_any)
    assert res_any.status is EvaluationStatus.PASSED
    assert res_any.score == Decimal("0.5000")

    # Invalid configs
    with pytest.raises(ValueError):
        ev.validate_params({"tool_name": "t"})
    with pytest.raises(ValueError):
        ev.validate_params({"tool_name": "   ", "required_keys": ["a"]})
    with pytest.raises(ValueError):
        ev.validate_params({"tool_name": "t", "required_keys": ["a", "a"]})
    with pytest.raises(ValueError):
        ev.validate_params({"tool_name": "t", "expected_values": {"x": float("nan")}})


def test_phase45_evaluators_end_to_end_with_engine_and_postgres() -> None:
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
        project = Project(name="P45 Project")
        db_session.add(project)
        db_session.flush()
        grant_project_role(db_session, project, owner)
        agent = Agent(project=project, name="P45 Agent", framework="langgraph")
        trace = Trace(
            agent=agent,
            status=TraceStatus.COMPLETED.value,
            start_time=now,
            end_time=now + timedelta(milliseconds=90),
            total_latency_ms=90,
        )
        span = Span(
            trace=trace,
            name="tool_step",
            span_type=SpanType.TOOL.value,
            status=SpanStatus.COMPLETED.value,
            start_time=now,
            end_time=now + timedelta(milliseconds=90),
            latency_ms=90,
        )
        call1 = ToolCall(
            span=span,
            tool_name="order_lookup",
            arguments={"order_id": "ORD-12", "region": "us"},
            result={"status": "shipped"},
            status=ToolCallStatus.COMPLETED.value,
            latency_ms=40,
        )
        call2 = ToolCall(
            span=span,
            tool_name="notify",
            arguments={"channel": "email"},
            result={"sent": True},
            status=ToolCallStatus.COMPLETED.value,
            latency_ms=30,
        )
        db_session.add_all([project, agent, trace, span, call1, call2])
        db_session.flush()

        eval_engine = EvaluationEngine(build_default_registry())
        outcome = eval_engine.evaluate_trace(
            db_session,
            trace.id,
            definition=EvaluationDefinitionCreate(
                project_id=project.id,
                name="Phase 4.5 Tool Suite",
                version="1.0.0",
                criteria=[
                    _cfg("tool_execution_success_rate", "success_rate"),
                    _cfg("required_tool_usage", "required", {"tools": ["order_lookup", "notify"]}),
                    _cfg("allowed_tool_usage", "allowed", {"allowed_tools": ["order_lookup", "notify"]}),  # noqa: E501
                    _cfg("prohibited_tool_usage", "prohibited", {"prohibited_tools": ["delete_order"]}),  # noqa: E501
                    _cfg(
                        "tool_argument_validation",
                        "order_args",
                        {
                            "tool_name": "order_lookup",
                            "required_keys": ["order_id"],
                            "expected_values": {"region": "us"},
                        },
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
            assert set(body["category_scores"].keys()) == {"tool_accuracy"}
    finally:
        app.dependency_overrides.clear()
        db_session.close()
        tx.rollback()
        conn.close()
