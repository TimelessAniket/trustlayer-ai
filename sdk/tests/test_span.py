import time
import uuid
from decimal import Decimal

import pytest

from trustlayer import (
    MAX_SPAN_DEPTH,
    SDKConfig,
    SpanStatus,
    SpanType,
    ToolCallStatus,
    TraceContext,
    TrustLayerStateError,
    TrustLayerValidationError,
)
from trustlayer.context import get_current_span_id, get_span_stack


def _make_config() -> SDKConfig:
    return SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    )


def test_span_lifecycle_and_nesting() -> None:
    trace = TraceContext(_make_config())

    with trace.span("root", SpanType.AGENT, metadata={"step": 0}) as root:
        root.set_input({"query": "hi"})
        assert root.is_active is True
        assert root.parent_span_id is None
        assert get_current_span_id() == root.span_id

        with trace.span("llm-call", SpanType.LLM) as child:
            time.sleep(0.01)
            assert child.parent_span_id == root.span_id
            assert get_current_span_id() == child.span_id
            child.set_metadata({"attempt": 1})
            child.set_output({"text": "hello"})

        assert child.is_finished is True
        assert child.status is SpanStatus.COMPLETED
        assert child.record.latency_ms is not None and child.record.latency_ms >= 0
        assert child.record.end_time is not None
        assert child.record.end_time >= child.record.start_time
        assert get_current_span_id() == root.span_id

        root.set_output({"reply": "hello"})

    assert root.status is SpanStatus.COMPLETED
    assert get_span_stack() == ()
    assert len(trace.spans) == 2


def test_span_exception_marks_failed_and_restores_context() -> None:
    trace = TraceContext(_make_config())

    with trace.span("root", SpanType.AGENT) as root:
        with pytest.raises(ValueError, match="tool exploded"):
            with trace.span("failing-tool", SpanType.TOOL) as child:
                raise ValueError("tool exploded")

        assert child.status is SpanStatus.FAILED
        assert child.record.metadata["error_type"] == "ValueError"
        assert child.record.metadata["error_message"] == "tool exploded"
        assert child.record.end_time is not None
        assert get_current_span_id() == root.span_id

    assert get_span_stack() == ()


def test_span_llm_and_tool_call_recording() -> None:
    trace = TraceContext(_make_config())

    with trace.span("llm-step", SpanType.LLM) as llm_span:
        llm = llm_span.record_llm_call(
            provider="openai",
            model_name="gpt-4o-mini",
            input_tokens=100,
            output_tokens=25,
            estimated_cost=Decimal("0.000185"),
            latency_ms=210,
            request_metadata={"temperature": 0.0},
            response_metadata={"finish_reason": "stop"},
        )
        assert llm.span_id == llm_span.span_id
        assert llm.total_tokens == 125
        assert llm.estimated_cost == Decimal("0.000185")

        with pytest.raises(TrustLayerValidationError):
            llm_span.record_llm_call(
                provider="openai",
                model_name="gpt-4o-mini",
                input_tokens=-1,
            )

        with pytest.raises(TrustLayerValidationError):
            llm_span.record_llm_call(
                provider="openai",
                model_name="gpt-4o-mini",
                estimated_cost=0.001,  # type: ignore[arg-type]
            )

    with trace.span("tool-step", SpanType.TOOL) as tool_span:
        tool = tool_span.record_tool_call(
            tool_name="search_docs",
            arguments={"query": "billing"},
            result={"hits": 2},
            status=ToolCallStatus.COMPLETED,
            latency_ms=55,
        )
        assert tool.span_id == tool_span.span_id
        assert tool.tool_name == "search_docs"
        assert tool.result == {"hits": 2}

    assert len(trace.llm_calls) == 1
    assert len(trace.tool_calls) == 1


def test_span_manual_lifecycle_and_duplicate_id_protection() -> None:
    trace = TraceContext(_make_config())
    custom_id = str(uuid.uuid4())

    s1 = trace.span("first", span_id=custom_id)
    s1.start()
    with pytest.raises(TrustLayerStateError):
        s1.start()

    s2 = trace.span("duplicate", span_id=custom_id)
    with pytest.raises(TrustLayerValidationError):
        s2.start()

    s1.finish(output_data={"ok": True})
    assert get_span_stack() == ()
    with pytest.raises(TrustLayerStateError):
        s1.set_output({"late": True})
    with pytest.raises(TrustLayerStateError):
        s1.finish()


def test_span_depth_limit_enforced() -> None:
    trace = TraceContext(_make_config())
    opened = []
    try:
        for i in range(MAX_SPAN_DEPTH):
            s = trace.span(f"depth-{i}")
            s.start()
            opened.append(s)

        too_deep = trace.span("overflow")
        with pytest.raises(TrustLayerValidationError, match="depth"):
            too_deep.start()
    finally:
        for s in reversed(opened):
            s.finish()

    assert get_span_stack() == ()
