import time
import uuid
from decimal import Decimal

import pytest

from trustlayer import (
    SDKConfig,
    SpanStatus,
    SpanType,
    TraceContext,
    TraceStatus,
    TrustLayerStateError,
)
from trustlayer.context import get_span_stack


def _make_config() -> SDKConfig:
    return SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    )


def test_normal_trace_lifecycle_and_convenience_methods() -> None:
    cfg = _make_config()
    with TraceContext(cfg, external_trace_id="ext-100") as trace:
        trace.set_input({"query": "status"})
        with trace.span("agent-root", SpanType.AGENT) as root:
            llm = trace.record_llm_call(
                provider="openai",
                model_name="gpt-4o-mini",
                input_tokens=40,
                output_tokens=15,
                estimated_cost=Decimal("0.000050"),
            )
            tool = trace.record_tool_call(
                tool_name="get_status",
                arguments={"id": "42"},
                result={"state": "shipped"},
            )
            assert llm.span_id == root.span_id
            assert tool.span_id == root.span_id
            assert llm.total_tokens == 55
        time.sleep(0.01)
        trace.set_output({"answer": "shipped"})

    assert trace.is_finished is True
    assert trace.status is TraceStatus.COMPLETED
    assert trace.record.end_time is not None
    assert trace.record.total_latency_ms is not None and trace.record.total_latency_ms >= 0

    payload = trace.to_payload()
    assert payload["external_trace_id"] == "ext-100"
    assert payload["status"] == "completed"
    assert len(payload["spans"]) == 1
    assert len(payload["llm_calls"]) == 1
    assert len(payload["tool_calls"]) == 1


def test_trace_convenience_requires_active_span() -> None:
    trace = TraceContext(_make_config())
    with pytest.raises(TrustLayerStateError):
        trace.record_llm_call(provider="openai", model_name="gpt-4o-mini")
    with pytest.raises(TrustLayerStateError):
        trace.record_tool_call(tool_name="lookup")


def test_trace_exception_marks_failed_and_propagates() -> None:
    cfg = _make_config()
    with pytest.raises(RuntimeError, match="agent crashed"):
        with TraceContext(cfg) as trace:
            manual_span = trace.span("unclosed-manual", SpanType.CHAIN)
            manual_span.start()
            raise RuntimeError("agent crashed")

    assert trace.is_finished is True
    assert trace.status is TraceStatus.FAILED
    assert trace.record.error_message == "RuntimeError: agent crashed"
    assert manual_span.status is SpanStatus.FAILED
    assert get_span_stack() == ()


def test_trace_submit_without_transport_and_incomplete_guards() -> None:
    trace = TraceContext(_make_config())
    with pytest.raises(TrustLayerStateError):
        trace.submit()

    manual_span = trace.span("still-open")
    manual_span.start()
    with pytest.raises(TrustLayerStateError):
        trace.finish()

    manual_span.finish()
    trace.finish()
    with pytest.raises(TrustLayerStateError, match="No HTTP transport"):
        trace.submit()


def test_trace_discard_cleans_open_spans_and_blocks_reuse() -> None:
    trace = TraceContext(_make_config())
    span = trace.span("open-before-discard")
    span.start()
    assert get_span_stack() == (span.span_id,)

    trace.discard()
    assert trace.is_discarded is True
    assert get_span_stack() == ()
    assert trace.spans == []

    with pytest.raises(TrustLayerStateError):
        trace.to_payload()
    with pytest.raises(TrustLayerStateError):
        trace.submit()
    with pytest.raises(TrustLayerStateError):
        trace.span("after-discard")
