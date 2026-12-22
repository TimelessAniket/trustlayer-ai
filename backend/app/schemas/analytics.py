from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

AnalyticsBucket = Literal["hour", "day"]


class TraceAnalyticsSummary(BaseModel):
    total: int = Field(ge=0)
    completed: int = Field(ge=0)
    failed: int = Field(ge=0)
    running: int = Field(ge=0)
    terminal_count: int = Field(ge=0)
    success_rate: Decimal | None = None


class LatencyAnalyticsSummary(BaseModel):
    sample_count: int = Field(ge=0)
    avg: float | None = None
    p50: float | None = None
    p95: float | None = None


class TokenAnalyticsSummary(BaseModel):
    llm_call_count: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class CostAnalyticsSummary(BaseModel):
    """Estimated cost totals without implying a currency symbol."""

    total_estimated_cost: Decimal | None = None
    priced_call_count: int = Field(ge=0)
    total_call_count: int = Field(ge=0)


class ToolCallAnalyticsSummary(BaseModel):
    total: int = Field(ge=0)
    completed: int = Field(ge=0)
    failed: int = Field(ge=0)
    running: int = Field(ge=0)
    terminal_count: int = Field(ge=0)
    failure_rate: Decimal | None = None


class EvaluationAnalyticsSummary(BaseModel):
    run_count: int = Field(ge=0)
    scored_run_count: int = Field(ge=0)
    avg_overall_score: Decimal | None = None


class ProjectAnalyticsSummaryResponse(BaseModel):
    project_id: uuid.UUID
    agent_id: uuid.UUID | None = None
    start_from: datetime | None = None
    start_to: datetime | None = None
    traces: TraceAnalyticsSummary
    latency_ms: LatencyAnalyticsSummary
    tokens: TokenAnalyticsSummary
    cost: CostAnalyticsSummary
    tool_calls: ToolCallAnalyticsSummary
    evaluations: EvaluationAnalyticsSummary


class AnalyticsTrendPointResponse(BaseModel):
    bucket_start: datetime
    trace_count: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    running_count: int = Field(ge=0)
    avg_latency_ms: float | None = None
    total_tokens: int = Field(ge=0)
    total_estimated_cost: Decimal | None = None
    priced_call_count: int = Field(ge=0)
    avg_overall_score: Decimal | None = None
    scored_run_count: int = Field(ge=0)


class ProjectAnalyticsTrendsResponse(BaseModel):
    project_id: uuid.UUID
    agent_id: uuid.UUID | None = None
    bucket: AnalyticsBucket
    start_from: datetime | None = None
    start_to: datetime | None = None
    items: list[AnalyticsTrendPointResponse]


class AgentMetricsItemResponse(BaseModel):
    agent_id: uuid.UUID
    agent_name: str
    framework: str
    is_active: bool
    trace_count: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    running_count: int = Field(ge=0)
    avg_latency_ms: float | None = None
    last_trace_at: datetime | None = None


class ProjectAgentsMetricsResponse(BaseModel):
    project_id: uuid.UUID
    start_from: datetime | None = None
    start_to: datetime | None = None
    items: list[AgentMetricsItemResponse]
