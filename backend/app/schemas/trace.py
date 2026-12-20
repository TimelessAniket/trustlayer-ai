from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TraceSummaryResponse(BaseModel):
    """Lightweight trace summary for list endpoints (omits JSONB I/O payloads)."""

    id: uuid.UUID
    agent_id: uuid.UUID
    project_id: uuid.UUID
    external_trace_id: str | None
    status: str
    error_message: str | None
    start_time: datetime
    end_time: datetime | None
    total_latency_ms: int | None
    created_at: datetime


class TraceDetailResponse(TraceSummaryResponse):
    """Detailed trace payload including input/output JSONB and aggregate counts."""

    input_data: dict[str, Any] | None
    output_data: dict[str, Any] | None
    span_count: int = Field(ge=0)
    evaluation_run_count: int = Field(ge=0)


class SpanNodeResponse(BaseModel):
    """Span node arranged in a nested hierarchy via ``children``."""

    id: uuid.UUID
    trace_id: uuid.UUID
    parent_span_id: uuid.UUID | None
    name: str
    span_type: str
    status: str
    input_data: dict[str, Any] | None
    output_data: dict[str, Any] | None
    metadata: dict[str, Any]
    start_time: datetime
    end_time: datetime | None
    latency_ms: int | None
    children: list[SpanNodeResponse] = Field(default_factory=list)


class TraceSpansResponse(BaseModel):
    """Hierarchical span tree belonging to a trace."""

    trace_id: uuid.UUID
    total: int = Field(ge=0)
    items: list[SpanNodeResponse]


class LLMCallResponse(BaseModel):
    """Recorded LLM call metadata for a trace span."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    span_id: uuid.UUID
    provider: str
    model_name: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost: Decimal | None
    latency_ms: int | None
    request_metadata: dict[str, Any]
    response_metadata: dict[str, Any]
    created_at: datetime


class ToolCallResponse(BaseModel):
    """Recorded tool call metadata for a trace span."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    span_id: uuid.UUID
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any] | None
    status: str
    error_message: str | None
    latency_ms: int | None
    created_at: datetime
