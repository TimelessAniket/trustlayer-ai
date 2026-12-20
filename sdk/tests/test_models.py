import uuid
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trustlayer import (
    IngestionReceipt,
    LLMCallRecord,
    SpanRecord,
    SpanStatus,
    SpanType,
    ToolCallRecord,
    ToolCallStatus,
    TraceRecord,
    TraceStatus,
    TrustLayerAPIError,
    TrustLayerConflictError,
    TrustLayerError,
    TrustLayerStateError,
    TrustLayerTransportError,
    TrustLayerValidationError,
)


def test_enum_values_match_phase_3a_contract() -> None:
    assert [s.value for s in TraceStatus] == ["running", "completed", "failed"]
    assert [s.value for s in SpanType] == ["agent", "llm", "tool", "chain", "custom"]
    assert [s.value for s in SpanStatus] == ["running", "completed", "failed"]
    assert [s.value for s in ToolCallStatus] == ["running", "completed", "failed"]


def test_exception_hierarchy_and_metadata() -> None:
    assert issubclass(TrustLayerValidationError, TrustLayerError)
    assert issubclass(TrustLayerStateError, TrustLayerError)
    assert issubclass(TrustLayerTransportError, TrustLayerError)
    assert issubclass(TrustLayerAPIError, TrustLayerError)
    assert issubclass(TrustLayerConflictError, TrustLayerAPIError)

    api_err = TrustLayerAPIError("Missing project", status_code=404, code="not_found")
    assert api_err.status_code == 404
    assert api_err.code == "not_found"
    assert api_err.detail == "Missing project"
    assert "404" in str(api_err)

    conflict = TrustLayerConflictError("Duplicate trace")
    assert conflict.status_code == 409
    assert conflict.code == "conflict"
    assert "Duplicate trace" in str(conflict)


def test_trace_and_span_records_defaults_and_validation() -> None:
    project_id = str(uuid.uuid4())
    agent_id = str(uuid.uuid4())

    trace = TraceRecord(
        project_id=project_id,
        agent_id=agent_id,
        external_trace_id="  ext-001  ",
        input_data={"query": "hello"},
    )
    assert trace.external_trace_id == "ext-001"
    assert trace.status is TraceStatus.RUNNING
    assert trace.start_time.tzinfo is not None
    assert trace.start_time.utcoffset() == timedelta(0)

    root = SpanRecord(name="root-step", span_type=SpanType.AGENT)
    uuid.UUID(root.span_id)
    assert root.parent_span_id is None
    assert root.status is SpanStatus.RUNNING
    assert root.metadata == {}
    assert root.start_time.tzinfo is not None

    child = SpanRecord(name="child-step", span_type=SpanType.LLM, parent_span_id=root.span_id)
    assert child.parent_span_id == root.span_id

    # Naive datetime rejected
    with pytest.raises(TrustLayerValidationError):
        TraceRecord(
            project_id=project_id,
            agent_id=agent_id,
            start_time=datetime(2026, 12, 20, 10, 0),
        )

    # End before start rejected
    now = datetime.now(UTC)
    with pytest.raises(TrustLayerValidationError):
        SpanRecord(
            name="bad-time",
            start_time=now,
            end_time=now - timedelta(seconds=1),
        )

    # Self-parent rejected
    self_id = str(uuid.uuid4())
    with pytest.raises(TrustLayerValidationError):
        SpanRecord(name="loop", span_id=self_id, parent_span_id=self_id)

    # Non-dict JSON payload rejected
    with pytest.raises(TrustLayerValidationError):
        SpanRecord(name="bad-input", input_data="not-a-dict")  # type: ignore[arg-type]

    # Raw string status not silently accepted
    with pytest.raises(TrustLayerValidationError):
        TraceRecord(
            project_id=project_id,
            agent_id=agent_id,
            status="completed",  # type: ignore[arg-type]
        )


def test_llm_call_and_tool_call_records() -> None:
    span_id = str(uuid.uuid4())

    llm = LLMCallRecord(
        span_id=span_id,
        provider="openai",
        model_name="gpt-4o-mini",
        input_tokens=100,
        output_tokens=25,
        total_tokens=125,
        estimated_cost=Decimal("0.000185"),
        latency_ms=250,
    )
    assert llm.estimated_cost == Decimal("0.000185")
    assert llm.request_metadata == {}
    assert llm.response_metadata == {}

    # Float cost not silently accepted
    with pytest.raises(TrustLayerValidationError):
        LLMCallRecord(
            span_id=span_id,
            provider="openai",
            model_name="gpt-4o-mini",
            estimated_cost=0.001,  # type: ignore[arg-type]
        )

    # Negative tokens rejected
    with pytest.raises(TrustLayerValidationError):
        LLMCallRecord(
            span_id=span_id,
            provider="openai",
            model_name="gpt-4o-mini",
            input_tokens=-1,
        )

    # total_tokens < sum rejected
    with pytest.raises(TrustLayerValidationError):
        LLMCallRecord(
            span_id=span_id,
            provider="openai",
            model_name="gpt-4o-mini",
            input_tokens=50,
            output_tokens=50,
            total_tokens=80,
        )

    # Cost exceeding NUMERIC(12, 6) rejected
    with pytest.raises(TrustLayerValidationError):
        LLMCallRecord(
            span_id=span_id,
            provider="openai",
            model_name="gpt-4o-mini",
            estimated_cost=Decimal("0.1234567"),
        )

    tool = ToolCallRecord(
        span_id=span_id,
        tool_name="search_kb",
        arguments={"q": "refund policy"},
        result={"hits": 2},
    )
    assert tool.status is ToolCallStatus.COMPLETED

    with pytest.raises(TrustLayerValidationError):
        ToolCallRecord(span_id=span_id, tool_name="search_kb", latency_ms=-5)

    with pytest.raises(TrustLayerValidationError):
        ToolCallRecord(
            span_id=span_id,
            tool_name="search_kb",
            arguments=["invalid"],  # type: ignore[arg-type]
        )


def test_ingestion_receipt_validation_and_immutability() -> None:
    persisted_span = str(uuid.uuid4())
    receipt = IngestionReceipt(
        id=str(uuid.uuid4()),
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        external_trace_id="ext-1",
        status=TraceStatus.COMPLETED,
        span_count=1,
        llm_call_count=0,
        tool_call_count=0,
        span_id_map={"root": persisted_span},
        created_at=datetime.now(UTC),
    )
    assert receipt.span_id_map["root"] == persisted_span

    with pytest.raises(FrozenInstanceError):
        receipt.span_count = 2  # type: ignore[misc]
