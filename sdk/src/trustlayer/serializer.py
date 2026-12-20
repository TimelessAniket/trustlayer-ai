"""Pure serializer converting completed SDK trace records to the Phase 3A JSON payload."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trustlayer.errors import TrustLayerStateError, TrustLayerValidationError
from trustlayer.models import (
    LLMCallRecord,
    SpanRecord,
    SpanStatus,
    ToolCallRecord,
    TraceRecord,
    TraceStatus,
    _validate_dict,
    _validate_estimated_cost,
    _validate_non_negative_int,
    _validate_tz_aware_datetime,
)

MAX_SPANS_PER_TRACE = 500
MAX_LLM_CALLS_PER_TRACE = 500
MAX_TOOL_CALLS_PER_TRACE = 500
MAX_SPAN_DEPTH = 64


def _format_datetime(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _format_decimal(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _validate_and_order_spans(spans: Sequence[SpanRecord]) -> list[SpanRecord]:
    if len(spans) > MAX_SPANS_PER_TRACE:
        raise TrustLayerValidationError(
            f"Trace contains {len(spans)} spans, exceeding limit of {MAX_SPANS_PER_TRACE}."
        )
    if not spans:
        return []

    by_id: dict[str, SpanRecord] = {}
    for span in spans:
        if not isinstance(span, SpanRecord):
            raise TrustLayerValidationError("All spans must be SpanRecord instances.")
        if span.status is SpanStatus.RUNNING or span.end_time is None:
            raise TrustLayerStateError(
                f"Cannot serialize incomplete span '{span.span_id}' (status={span.status.value})."
            )
        start = _validate_tz_aware_datetime(span.start_time, "span.start_time")
        end = _validate_tz_aware_datetime(span.end_time, "span.end_time")
        assert start is not None and end is not None
        if end < start:
            raise TrustLayerValidationError(
                f"Span '{span.span_id}' end_time must be >= start_time."
            )
        _validate_non_negative_int(span.latency_ms, "span.latency_ms", allow_none=True)
        _validate_dict(span.input_data, "span.input_data", allow_none=True)
        _validate_dict(span.output_data, "span.output_data", allow_none=True)
        _validate_dict(span.metadata, "span.metadata")

        if span.span_id in by_id:
            raise TrustLayerValidationError(
                f"Duplicate span_id '{span.span_id}' in trace submission."
            )
        by_id[span.span_id] = span

    children: dict[str, list[str]] = {span.span_id: [] for span in spans}
    queue: deque[tuple[str, int]] = deque()

    for span in spans:
        if span.parent_span_id is None:
            queue.append((span.span_id, 1))
            continue
        if span.parent_span_id == span.span_id:
            raise TrustLayerValidationError(
                f"Span '{span.span_id}' cannot reference itself as parent_span_id."
            )
        if span.parent_span_id not in by_id:
            raise TrustLayerValidationError(
                f"Span '{span.span_id}' references unknown parent_span_id '{span.parent_span_id}'."
            )
        children[span.parent_span_id].append(span.span_id)

    ordered: list[SpanRecord] = []
    while queue:
        current_id, depth = queue.popleft()
        if depth > MAX_SPAN_DEPTH:
            raise TrustLayerValidationError(
                f"Span nesting depth exceeds maximum allowed ({MAX_SPAN_DEPTH})."
            )
        ordered.append(by_id[current_id])
        for child_id in children[current_id]:
            queue.append((child_id, depth + 1))

    if len(ordered) != len(spans):
        raise TrustLayerValidationError("Circular span parent-child relationship detected.")

    return ordered


def _serialize_llm_call(call: LLMCallRecord, span_ids: set[str]) -> dict[str, Any]:
    if not isinstance(call, LLMCallRecord):
        raise TrustLayerValidationError("All LLM calls must be LLMCallRecord instances.")
    if call.span_id not in span_ids:
        raise TrustLayerValidationError(
            f"LLM call references unknown span_id '{call.span_id}' not in trace."
        )
    input_tokens = _validate_non_negative_int(call.input_tokens, "llm_call.input_tokens")
    output_tokens = _validate_non_negative_int(call.output_tokens, "llm_call.output_tokens")
    assert input_tokens is not None and output_tokens is not None
    token_sum = input_tokens + output_tokens
    total_tokens = _validate_non_negative_int(
        call.total_tokens,
        "llm_call.total_tokens",
        allow_none=True,
    )
    if total_tokens is None:
        total_tokens = token_sum
    elif total_tokens < token_sum:
        raise TrustLayerValidationError(
            "total_tokens must be greater than or equal to input_tokens + output_tokens."
        )
    cost = _validate_estimated_cost(call.estimated_cost)
    latency_ms = _validate_non_negative_int(
        call.latency_ms,
        "llm_call.latency_ms",
        allow_none=True,
    )
    _validate_dict(call.request_metadata, "llm_call.request_metadata")
    _validate_dict(call.response_metadata, "llm_call.response_metadata")

    return {
        "span_id": call.span_id,
        "provider": call.provider,
        "model_name": call.model_name,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated_cost": _format_decimal(cost),
        "latency_ms": latency_ms,
        "request_metadata": call.request_metadata,
        "response_metadata": call.response_metadata,
    }


def _serialize_tool_call(call: ToolCallRecord, span_ids: set[str]) -> dict[str, Any]:
    if not isinstance(call, ToolCallRecord):
        raise TrustLayerValidationError("All tool calls must be ToolCallRecord instances.")
    if call.span_id not in span_ids:
        raise TrustLayerValidationError(
            f"Tool call references unknown span_id '{call.span_id}' not in trace."
        )
    _validate_dict(call.arguments, "tool_call.arguments")
    _validate_dict(call.result, "tool_call.result", allow_none=True)
    latency_ms = _validate_non_negative_int(
        call.latency_ms,
        "tool_call.latency_ms",
        allow_none=True,
    )

    return {
        "span_id": call.span_id,
        "tool_name": call.tool_name,
        "arguments": call.arguments,
        "result": call.result,
        "status": call.status.value,
        "error_message": call.error_message,
        "latency_ms": latency_ms,
    }


def serialize_trace(
    trace: TraceRecord,
    spans: Sequence[SpanRecord],
    llm_calls: Sequence[LLMCallRecord] = (),
    tool_calls: Sequence[ToolCallRecord] = (),
    *,
    discarded: bool = False,
    open_span_count: int = 0,
) -> dict[str, Any]:
    """Convert a completed trace and its child records into the Phase 3A JSON payload."""
    if discarded:
        raise TrustLayerStateError("Cannot serialize a discarded trace.")
    if open_span_count > 0:
        raise TrustLayerStateError(
            f"Cannot serialize a trace with {open_span_count} open span(s)."
        )
    if not isinstance(trace, TraceRecord):
        raise TrustLayerValidationError("trace must be a TraceRecord instance.")
    if trace.status is TraceStatus.RUNNING or trace.end_time is None:
        raise TrustLayerStateError(
            f"Cannot serialize an incomplete trace (status={trace.status.value})."
        )

    start_time = _validate_tz_aware_datetime(trace.start_time, "trace.start_time")
    end_time = _validate_tz_aware_datetime(trace.end_time, "trace.end_time")
    assert start_time is not None and end_time is not None
    if end_time < start_time:
        raise TrustLayerValidationError("Trace end_time must be >= start_time.")
    _validate_non_negative_int(
        trace.total_latency_ms,
        "trace.total_latency_ms",
        allow_none=True,
    )
    _validate_dict(trace.input_data, "trace.input_data", allow_none=True)
    _validate_dict(trace.output_data, "trace.output_data", allow_none=True)

    if len(llm_calls) > MAX_LLM_CALLS_PER_TRACE:
        raise TrustLayerValidationError(
            f"Trace contains {len(llm_calls)} LLM calls, exceeding limit of "
            f"{MAX_LLM_CALLS_PER_TRACE}."
        )
    if len(tool_calls) > MAX_TOOL_CALLS_PER_TRACE:
        raise TrustLayerValidationError(
            f"Trace contains {len(tool_calls)} tool calls, exceeding limit of "
            f"{MAX_TOOL_CALLS_PER_TRACE}."
        )

    ordered_spans = _validate_and_order_spans(spans)
    span_ids = {span.span_id for span in ordered_spans}

    payload: dict[str, Any] = {
        "project_id": trace.project_id,
        "agent_id": trace.agent_id,
        "external_trace_id": trace.external_trace_id,
        "status": trace.status.value,
        "input_data": trace.input_data,
        "output_data": trace.output_data,
        "error_message": trace.error_message,
        "start_time": _format_datetime(start_time),
        "end_time": _format_datetime(end_time),
        "total_latency_ms": trace.total_latency_ms,
        "spans": [
            {
                "span_id": span.span_id,
                "parent_span_id": span.parent_span_id,
                "name": span.name,
                "span_type": span.span_type.value,
                "status": span.status.value,
                "input_data": span.input_data,
                "output_data": span.output_data,
                "metadata": span.metadata,
                "start_time": _format_datetime(span.start_time),
                "end_time": _format_datetime(span.end_time),  # type: ignore[arg-type]
                "latency_ms": span.latency_ms,
            }
            for span in ordered_spans
        ],
        "llm_calls": [_serialize_llm_call(call, span_ids) for call in llm_calls],
        "tool_calls": [_serialize_tool_call(call, span_ids) for call in tool_calls],
    }

    try:
        json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise TrustLayerValidationError(
            "Trace payload contains non-JSON-serializable data."
        ) from exc

    return payload
