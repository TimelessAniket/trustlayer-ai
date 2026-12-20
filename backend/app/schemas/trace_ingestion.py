from __future__ import annotations

import uuid
from collections import deque
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.span import SpanStatus, SpanType
from app.models.tool_call import ToolCallStatus
from app.models.trace import TraceStatus

MAX_SPANS_PER_TRACE = 500
MAX_LLM_CALLS_PER_TRACE = 500
MAX_TOOL_CALLS_PER_TRACE = 500
MAX_SPAN_DEPTH = 64


def _require_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty or whitespace.")
    return cleaned


def _require_tz_aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include timezone information (e.g. 'Z' or '+00:00').")
    return value


def order_spans_topologically(spans: list[SpanIngest]) -> list[SpanIngest]:
    """Validate span hierarchy and return spans ordered with parents before children.

    Raises ``ValueError`` for duplicate IDs, self-parenting, missing parent references,
    circular relationships, or trees exceeding ``MAX_SPAN_DEPTH``.
    """
    if not spans:
        return []

    by_id: dict[str, SpanIngest] = {}
    for span in spans:
        if span.span_id in by_id:
            raise ValueError(f"Duplicate span_id '{span.span_id}' in trace submission.")
        by_id[span.span_id] = span

    children: dict[str, list[str]] = {span.span_id: [] for span in spans}
    queue: deque[tuple[str, int]] = deque()

    for span in spans:
        if span.parent_span_id is None:
            queue.append((span.span_id, 1))
            continue
        if span.parent_span_id == span.span_id:
            raise ValueError(f"Span '{span.span_id}' cannot reference itself as parent_span_id.")
        if span.parent_span_id not in by_id:
            raise ValueError(
                f"Span '{span.span_id}' references unknown parent_span_id '{span.parent_span_id}'."
            )
        children[span.parent_span_id].append(span.span_id)

    ordered: list[SpanIngest] = []
    while queue:
        current_id, depth = queue.popleft()
        if depth > MAX_SPAN_DEPTH:
            raise ValueError(f"Span nesting depth exceeds maximum allowed ({MAX_SPAN_DEPTH}).")
        ordered.append(by_id[current_id])
        for child_id in children[current_id]:
            queue.append((child_id, depth + 1))

    if len(ordered) != len(spans):
        raise ValueError("Circular span parent-child relationship detected.")

    return ordered


class LLMCallIngest(BaseModel):
    """Framework-neutral LLM invocation attached to a submitted span.

    Do not include API keys or credentials in metadata dictionaries.
    """

    model_config = ConfigDict(extra="forbid")

    span_id: str = Field(..., min_length=1, max_length=255)
    provider: str = Field(..., min_length=1, max_length=100)
    model_name: str = Field(..., min_length=1, max_length=255)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    estimated_cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=6)
    latency_ms: int | None = Field(default=None, ge=0)
    request_metadata: dict[str, Any] = Field(default_factory=dict)
    response_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("span_id")
    @classmethod
    def validate_span_id(cls, value: str) -> str:
        return _require_non_empty(value, "span_id")

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, value: str) -> str:
        return _require_non_empty(value, "provider")

    @field_validator("model_name")
    @classmethod
    def validate_model_name(cls, value: str) -> str:
        return _require_non_empty(value, "model_name")

    @field_validator("estimated_cost", mode="before")
    @classmethod
    def coerce_estimated_cost(cls, value: object) -> object:
        if isinstance(value, float):
            return Decimal(str(value))
        return value

    @model_validator(mode="after")
    def validate_tokens(self) -> LLMCallIngest:
        token_sum = self.input_tokens + self.output_tokens
        if self.total_tokens is None:
            self.total_tokens = token_sum
        elif self.total_tokens < token_sum:
            raise ValueError("total_tokens must be greater than or equal to input + output tokens.")
        return self


class ToolCallIngest(BaseModel):
    """Framework-neutral tool invocation attached to a submitted span."""

    model_config = ConfigDict(extra="forbid")

    span_id: str = Field(..., min_length=1, max_length=255)
    tool_name: str = Field(..., min_length=1, max_length=255)
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    status: ToolCallStatus = ToolCallStatus.COMPLETED
    error_message: str | None = None
    latency_ms: int | None = Field(default=None, ge=0)

    @field_validator("span_id")
    @classmethod
    def validate_span_id(cls, value: str) -> str:
        return _require_non_empty(value, "span_id")

    @field_validator("tool_name")
    @classmethod
    def validate_tool_name(cls, value: str) -> str:
        return _require_non_empty(value, "tool_name")


class SpanIngest(BaseModel):
    """Framework-neutral execution span within a trace submission."""

    model_config = ConfigDict(extra="forbid")

    span_id: str = Field(..., min_length=1, max_length=255)
    parent_span_id: str | None = Field(default=None, max_length=255)
    name: str = Field(..., min_length=1, max_length=255)
    span_type: SpanType
    status: SpanStatus = SpanStatus.COMPLETED
    input_data: dict[str, Any] | None = None
    output_data: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    start_time: datetime
    end_time: datetime | None = None
    latency_ms: int | None = Field(default=None, ge=0)

    @field_validator("span_id")
    @classmethod
    def validate_span_id(cls, value: str) -> str:
        return _require_non_empty(value, "span_id")

    @field_validator("parent_span_id")
    @classmethod
    def validate_parent_span_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _require_non_empty(value, "parent_span_id")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _require_non_empty(value, "name")

    @field_validator("start_time")
    @classmethod
    def validate_start_time(cls, value: datetime) -> datetime:
        return _require_tz_aware(value, "start_time")

    @field_validator("end_time")
    @classmethod
    def validate_end_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return _require_tz_aware(value, "end_time")

    @model_validator(mode="after")
    def validate_timing_and_parent(self) -> SpanIngest:
        if self.parent_span_id == self.span_id:
            raise ValueError(f"Span '{self.span_id}' cannot reference itself as parent_span_id.")
        if self.end_time is not None:
            if self.end_time < self.start_time:
                raise ValueError(
                    f"Span '{self.span_id}' end_time must be greater than or equal to start_time."
                )
            if self.latency_ms is None:
                self.latency_ms = int((self.end_time - self.start_time).total_seconds() * 1000)
        return self


class TraceIngestRequest(BaseModel):
    """Complete framework-neutral trace ingestion request payload.

    Note: The current database schema does not include a trace-level ``metadata``
    column; store structured step metadata on individual spans.
    """

    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID
    agent_id: uuid.UUID
    external_trace_id: str | None = Field(default=None, max_length=255)
    status: TraceStatus = TraceStatus.COMPLETED
    input_data: dict[str, Any] | None = None
    output_data: dict[str, Any] | None = None
    error_message: str | None = None
    start_time: datetime
    end_time: datetime | None = None
    total_latency_ms: int | None = Field(default=None, ge=0)
    spans: list[SpanIngest] = Field(default_factory=list, max_length=MAX_SPANS_PER_TRACE)
    llm_calls: list[LLMCallIngest] = Field(
        default_factory=list,
        max_length=MAX_LLM_CALLS_PER_TRACE,
    )
    tool_calls: list[ToolCallIngest] = Field(
        default_factory=list,
        max_length=MAX_TOOL_CALLS_PER_TRACE,
    )

    @field_validator("external_trace_id")
    @classmethod
    def normalize_external_trace_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("start_time")
    @classmethod
    def validate_start_time(cls, value: datetime) -> datetime:
        return _require_tz_aware(value, "start_time")

    @field_validator("end_time")
    @classmethod
    def validate_end_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return _require_tz_aware(value, "end_time")

    @model_validator(mode="after")
    def validate_graph(self) -> TraceIngestRequest:
        if self.end_time is not None:
            if self.end_time < self.start_time:
                raise ValueError("Trace end_time must be greater than or equal to start_time.")
            if self.total_latency_ms is None:
                self.total_latency_ms = int(
                    (self.end_time - self.start_time).total_seconds() * 1000
                )

        order_spans_topologically(self.spans)
        span_ids = {span.span_id for span in self.spans}

        for llm_call in self.llm_calls:
            if llm_call.span_id not in span_ids:
                raise ValueError(
                    f"LLM call references unknown span_id '{llm_call.span_id}' not in submission."
                )

        for tool_call in self.tool_calls:
            if tool_call.span_id not in span_ids:
                raise ValueError(
                    f"Tool call references unknown span_id '{tool_call.span_id}' not in submission."
                )

        return self


class TraceIngestResponse(BaseModel):
    """Response returned after atomically persisting a submitted trace."""

    id: uuid.UUID
    project_id: uuid.UUID
    agent_id: uuid.UUID
    external_trace_id: str | None
    status: str
    span_count: int = Field(ge=0)
    llm_call_count: int = Field(ge=0)
    tool_call_count: int = Field(ge=0)
    span_id_map: dict[str, uuid.UUID]
    created_at: datetime
