import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trustlayer import (
    MAX_LLM_CALLS_PER_TRACE,
    MAX_SPAN_DEPTH,
    MAX_SPANS_PER_TRACE,
    MAX_TOOL_CALLS_PER_TRACE,
    LLMCallRecord,
    SpanRecord,
    SpanStatus,
    SpanType,
    ToolCallRecord,
    TraceRecord,
    TraceStatus,
    TrustLayerStateError,
    TrustLayerValidationError,
    serialize_trace,
)


def _completed_trace() -> tuple[TraceRecord, SpanRecord]:
    now = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    later = now + timedelta(milliseconds=500)
    trace = TraceRecord(
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        external_trace_id="ext-serial-1",
        status=TraceStatus.COMPLETED,
        input_data={"query": "hello"},
        output_data={"reply": "world"},
        start_time=now,
        end_time=later,
        total_latency_ms=500,
    )
    span = SpanRecord(
        name="root",
        span_type=SpanType.AGENT,
        status=SpanStatus.COMPLETED,
        metadata={"k": "v"},
        start_time=now,
        end_time=later,
        latency_ms=500,
    )
    return trace, span


def test_exact_phase_3a_payload_structure_and_decimal_format() -> None:
    trace, root = _completed_trace()
    child = SpanRecord(
        name="llm",
        span_type=SpanType.LLM,
        parent_span_id=root.span_id,
        status=SpanStatus.COMPLETED,
        start_time=root.start_time,
        end_time=root.end_time,
        latency_ms=200,
    )
    llm = LLMCallRecord(
        span_id=child.span_id,
        provider="openai",
        model_name="gpt-4o-mini",
        input_tokens=10,
        output_tokens=5,
        estimated_cost=Decimal("0.000010"),
        latency_ms=190,
    )
    tool = ToolCallRecord(
        span_id=root.span_id,
        tool_name="ping",
        arguments={"target": "db"},
        result={"ok": True},
        latency_ms=30,
    )

    # Pass child before root to verify topological ordering
    payload = serialize_trace(trace, [child, root], [llm], [tool])

    assert set(payload.keys()) == {
        "project_id",
        "agent_id",
        "external_trace_id",
        "status",
        "input_data",
        "output_data",
        "error_message",
        "start_time",
        "end_time",
        "total_latency_ms",
        "spans",
        "llm_calls",
        "tool_calls",
    }
    assert payload["start_time"].endswith("Z")
    assert payload["end_time"].endswith("Z")
    assert [s["span_id"] for s in payload["spans"]] == [root.span_id, child.span_id]
    assert set(payload["spans"][0].keys()) == {
        "span_id",
        "parent_span_id",
        "name",
        "span_type",
        "status",
        "input_data",
        "output_data",
        "metadata",
        "start_time",
        "end_time",
        "latency_ms",
    }
    assert payload["llm_calls"][0]["total_tokens"] == 15
    assert payload["llm_calls"][0]["estimated_cost"] == "0.000010"
    assert set(payload["llm_calls"][0].keys()) == {
        "span_id",
        "provider",
        "model_name",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "estimated_cost",
        "latency_ms",
        "request_metadata",
        "response_metadata",
    }
    assert set(payload["tool_calls"][0].keys()) == {
        "span_id",
        "tool_name",
        "arguments",
        "result",
        "status",
        "error_message",
        "latency_ms",
    }


def test_serializer_rejects_incomplete_open_and_discarded_traces() -> None:
    trace, span = _completed_trace()
    running_trace = TraceRecord(
        project_id=trace.project_id,
        agent_id=trace.agent_id,
        status=TraceStatus.RUNNING,
    )
    running_span = SpanRecord(name="open", status=SpanStatus.RUNNING)

    with pytest.raises(TrustLayerStateError):
        serialize_trace(running_trace, [])
    with pytest.raises(TrustLayerStateError):
        serialize_trace(trace, [running_span])
    with pytest.raises(TrustLayerStateError):
        serialize_trace(trace, [span], discarded=True)
    with pytest.raises(TrustLayerStateError):
        serialize_trace(trace, [span], open_span_count=1)


def test_serializer_rejects_graph_and_reference_errors() -> None:
    trace, root = _completed_trace()

    # Duplicate span_id
    dup = SpanRecord(
        name="dup",
        span_id=root.span_id,
        status=SpanStatus.COMPLETED,
        start_time=root.start_time,
        end_time=root.end_time,
    )
    with pytest.raises(TrustLayerValidationError, match="Duplicate"):
        serialize_trace(trace, [root, dup])

    # Orphan parent_span_id
    orphan = SpanRecord(
        name="orphan",
        parent_span_id=str(uuid.uuid4()),
        status=SpanStatus.COMPLETED,
        start_time=root.start_time,
        end_time=root.end_time,
    )
    with pytest.raises(TrustLayerValidationError, match="unknown parent_span_id"):
        serialize_trace(trace, [orphan])

    # Cycle A -> B -> A
    id_a, id_b = str(uuid.uuid4()), str(uuid.uuid4())
    span_a = SpanRecord(
        name="a",
        span_id=id_a,
        parent_span_id=id_b,
        status=SpanStatus.COMPLETED,
        start_time=root.start_time,
        end_time=root.end_time,
    )
    span_b = SpanRecord(
        name="b",
        span_id=id_b,
        parent_span_id=id_a,
        status=SpanStatus.COMPLETED,
        start_time=root.start_time,
        end_time=root.end_time,
    )
    with pytest.raises(TrustLayerValidationError, match="Circular"):
        serialize_trace(trace, [span_a, span_b])

    # Invalid LLM/tool references
    missing_id = str(uuid.uuid4())
    with pytest.raises(TrustLayerValidationError, match="LLM call"):
        serialize_trace(
            trace,
            [root],
            llm_calls=[LLMCallRecord(span_id=missing_id, provider="openai", model_name="m")],
        )
    with pytest.raises(TrustLayerValidationError, match="Tool call"):
        serialize_trace(
            trace,
            [root],
            tool_calls=[ToolCallRecord(span_id=missing_id, tool_name="t")],
        )


def test_serializer_enforces_count_and_depth_limits() -> None:
    trace, root = _completed_trace()

    too_many_spans = [
        SpanRecord(
            name=f"s-{i}",
            status=SpanStatus.COMPLETED,
            start_time=root.start_time,
            end_time=root.end_time,
        )
        for i in range(MAX_SPANS_PER_TRACE + 1)
    ]
    with pytest.raises(TrustLayerValidationError, match="spans"):
        serialize_trace(trace, too_many_spans)

    too_many_llms = [
        LLMCallRecord(span_id=root.span_id, provider="openai", model_name="m")
        for _ in range(MAX_LLM_CALLS_PER_TRACE + 1)
    ]
    with pytest.raises(TrustLayerValidationError, match="LLM calls"):
        serialize_trace(trace, [root], llm_calls=too_many_llms)

    too_many_tools = [
        ToolCallRecord(span_id=root.span_id, tool_name="t")
        for _ in range(MAX_TOOL_CALLS_PER_TRACE + 1)
    ]
    with pytest.raises(TrustLayerValidationError, match="tool calls"):
        serialize_trace(trace, [root], tool_calls=too_many_tools)

    # Exceed MAX_SPAN_DEPTH
    chain: list[SpanRecord] = []
    parent_id: str | None = None
    for i in range(MAX_SPAN_DEPTH + 1):
        s = SpanRecord(
            name=f"d-{i}",
            parent_span_id=parent_id,
            status=SpanStatus.COMPLETED,
            start_time=root.start_time,
            end_time=root.end_time,
        )
        chain.append(s)
        parent_id = s.span_id
    with pytest.raises(TrustLayerValidationError, match="depth"):
        serialize_trace(trace, chain)


def test_serializer_rejects_non_json_serializable_values() -> None:
    trace, root = _completed_trace()
    root.metadata["bad"] = object()
    with pytest.raises(TrustLayerValidationError, match="JSON-serializable"):
        serialize_trace(trace, [root])
