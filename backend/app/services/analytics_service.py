from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationAppError
from app.models.agent import Agent
from app.models.evaluation import EvaluationRun
from app.models.llm_call import LLMCall
from app.models.span import Span
from app.models.tool_call import ToolCall
from app.models.trace import Trace
from app.schemas.analytics import (
    AgentMetricsItemResponse,
    AnalyticsBucket,
    AnalyticsTrendPointResponse,
    CostAnalyticsSummary,
    EvaluationAnalyticsSummary,
    LatencyAnalyticsSummary,
    ProjectAgentsMetricsResponse,
    ProjectAnalyticsSummaryResponse,
    ProjectAnalyticsTrendsResponse,
    TokenAnalyticsSummary,
    ToolCallAnalyticsSummary,
    TraceAnalyticsSummary,
)

_QUANTIZE_RATE = Decimal("0.0001")
_QUANTIZE_COST = Decimal("0.000001")


def _quantize_rate(numerator: int, denominator: int) -> Decimal | None:
    if denominator <= 0:
        return None
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        _QUANTIZE_RATE,
        rounding=ROUND_HALF_UP,
    )


def _quantize_decimal(value: Any, quantum: Decimal) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)


def _normalize_utc(dt: datetime | None, field_name: str) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValidationAppError(
            f"'{field_name}' must be a timezone-aware ISO 8601 timestamp."
        )
    return dt.astimezone(UTC)


def _validate_date_range(
    start_from: datetime | None,
    start_to: datetime | None,
) -> tuple[datetime | None, datetime | None]:
    norm_from = _normalize_utc(start_from, "start_from")
    norm_to = _normalize_utc(start_to, "start_to")
    if norm_from is not None and norm_to is not None and norm_from > norm_to:
        raise ValidationAppError("'start_from' must be less than or equal to 'start_to'.")
    return norm_from, norm_to


def _validate_project_agent(
    db: Session,
    project_id: uuid.UUID,
    agent_id: uuid.UUID | None,
) -> None:
    if agent_id is None:
        return
    exists = db.scalar(
        select(Agent.id).where(Agent.id == agent_id, Agent.project_id == project_id)
    )
    if exists is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")


def _filtered_traces_subquery(
    project_id: uuid.UUID,
    *,
    agent_id: uuid.UUID | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
):
    conditions = [Agent.project_id == project_id]
    if agent_id is not None:
        conditions.append(Trace.agent_id == agent_id)
    if start_from is not None:
        conditions.append(Trace.start_time >= start_from)
    if start_to is not None:
        conditions.append(Trace.start_time <= start_to)

    return (
        select(
            Trace.id.label("trace_id"),
            Trace.agent_id.label("agent_id"),
            Trace.status.label("status"),
            Trace.start_time.label("start_time"),
            Trace.total_latency_ms.label("total_latency_ms"),
        )
        .join(Agent, Trace.agent_id == Agent.id)
        .where(*conditions)
        .subquery("filtered_traces")
    )


def _as_utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def get_project_analytics_summary(
    db: Session,
    project_id: uuid.UUID,
    *,
    agent_id: uuid.UUID | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
) -> ProjectAnalyticsSummaryResponse:
    """Compute exact SQL-aggregated project KPIs without Cartesian join duplication."""
    norm_from, norm_to = _validate_date_range(start_from, start_to)
    _validate_project_agent(db, project_id, agent_id)

    ft = _filtered_traces_subquery(
        project_id,
        agent_id=agent_id,
        start_from=norm_from,
        start_to=norm_to,
    )

    # 1. Traces + latency percentiles (PostgreSQL native percentile_cont)
    trace_row = db.execute(
        select(
            func.count(ft.c.trace_id).label("total"),
            func.count(ft.c.trace_id).filter(ft.c.status == "completed").label("completed"),
            func.count(ft.c.trace_id).filter(ft.c.status == "failed").label("failed"),
            func.count(ft.c.trace_id).filter(ft.c.status == "running").label("running"),
            func.count(ft.c.total_latency_ms).label("latency_sample_count"),
            func.avg(ft.c.total_latency_ms).label("avg_latency_ms"),
            func.percentile_cont(0.5).within_group(ft.c.total_latency_ms).label("p50_latency_ms"),
            func.percentile_cont(0.95).within_group(ft.c.total_latency_ms).label("p95_latency_ms"),
        )
    ).one()

    trace_total = int(trace_row.total or 0)
    trace_completed = int(trace_row.completed or 0)
    trace_failed = int(trace_row.failed or 0)
    trace_running = int(trace_row.running or 0)
    trace_terminal = trace_completed + trace_failed
    latency_samples = int(trace_row.latency_sample_count or 0)

    # 2. LLM tokens & estimated cost (scoped through spans -> filtered traces)
    llm_row = db.execute(
        select(
            func.count(LLMCall.id).label("llm_call_count"),
            func.coalesce(func.sum(LLMCall.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(LLMCall.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(LLMCall.total_tokens), 0).label("total_tokens"),
            func.sum(LLMCall.estimated_cost).label("total_cost"),
            func.count(LLMCall.estimated_cost).label("priced_call_count"),
        )
        .join(Span, LLMCall.span_id == Span.id)
        .join(ft, Span.trace_id == ft.c.trace_id)
    ).one()

    llm_call_count = int(llm_row.llm_call_count or 0)
    priced_call_count = int(llm_row.priced_call_count or 0)
    total_cost = (
        _quantize_decimal(llm_row.total_cost, _QUANTIZE_COST)
        if priced_call_count > 0
        else None
    )

    # 3. Tool calls (scoped through spans -> filtered traces)
    tool_row = db.execute(
        select(
            func.count(ToolCall.id).label("total"),
            func.count(ToolCall.id).filter(ToolCall.status == "completed").label("completed"),
            func.count(ToolCall.id).filter(ToolCall.status == "failed").label("failed"),
            func.count(ToolCall.id).filter(ToolCall.status == "running").label("running"),
        )
        .join(Span, ToolCall.span_id == Span.id)
        .join(ft, Span.trace_id == ft.c.trace_id)
    ).one()

    tool_total = int(tool_row.total or 0)
    tool_completed = int(tool_row.completed or 0)
    tool_failed = int(tool_row.failed or 0)
    tool_running = int(tool_row.running or 0)
    tool_terminal = tool_completed + tool_failed

    # 4. Evaluation runs (scoped to filtered trace cohort by trace.start_time)
    eval_row = db.execute(
        select(
            func.count(EvaluationRun.id).label("run_count"),
            func.count(EvaluationRun.overall_score).label("scored_run_count"),
            func.avg(EvaluationRun.overall_score).label("avg_overall_score"),
        ).join(ft, EvaluationRun.trace_id == ft.c.trace_id)
    ).one()

    eval_run_count = int(eval_row.run_count or 0)
    scored_run_count = int(eval_row.scored_run_count or 0)
    avg_eval_score = (
        _quantize_decimal(eval_row.avg_overall_score, _QUANTIZE_RATE)
        if scored_run_count > 0
        else None
    )

    return ProjectAnalyticsSummaryResponse(
        project_id=project_id,
        agent_id=agent_id,
        start_from=norm_from,
        start_to=norm_to,
        traces=TraceAnalyticsSummary(
            total=trace_total,
            completed=trace_completed,
            failed=trace_failed,
            running=trace_running,
            terminal_count=trace_terminal,
            success_rate=_quantize_rate(trace_completed, trace_terminal),
        ),
        latency_ms=LatencyAnalyticsSummary(
            sample_count=latency_samples,
            avg=(
                float(round(trace_row.avg_latency_ms, 2))
                if latency_samples > 0 and trace_row.avg_latency_ms is not None
                else None
            ),
            p50=(
                float(round(trace_row.p50_latency_ms, 2))
                if latency_samples > 0 and trace_row.p50_latency_ms is not None
                else None
            ),
            p95=(
                float(round(trace_row.p95_latency_ms, 2))
                if latency_samples > 0 and trace_row.p95_latency_ms is not None
                else None
            ),
        ),
        tokens=TokenAnalyticsSummary(
            llm_call_count=llm_call_count,
            input_tokens=int(llm_row.input_tokens or 0),
            output_tokens=int(llm_row.output_tokens or 0),
            total_tokens=int(llm_row.total_tokens or 0),
        ),
        cost=CostAnalyticsSummary(
            total_estimated_cost=total_cost,
            priced_call_count=priced_call_count,
            total_call_count=llm_call_count,
        ),
        tool_calls=ToolCallAnalyticsSummary(
            total=tool_total,
            completed=tool_completed,
            failed=tool_failed,
            running=tool_running,
            terminal_count=tool_terminal,
            failure_rate=_quantize_rate(tool_failed, tool_terminal),
        ),
        evaluations=EvaluationAnalyticsSummary(
            run_count=eval_run_count,
            scored_run_count=scored_run_count,
            avg_overall_score=avg_eval_score,
        ),
    )


def get_project_analytics_trends(
    db: Session,
    project_id: uuid.UUID,
    *,
    bucket: AnalyticsBucket = "day",
    agent_id: uuid.UUID | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
) -> ProjectAnalyticsTrendsResponse:
    """Return populated UTC time buckets for traces, latency, tokens, cost, and evaluations."""
    norm_from, norm_to = _validate_date_range(start_from, start_to)
    _validate_project_agent(db, project_id, agent_id)

    ft = _filtered_traces_subquery(
        project_id,
        agent_id=agent_id,
        start_from=norm_from,
        start_to=norm_to,
    )
    bucket_expr = func.date_trunc(bucket, func.timezone("UTC", ft.c.start_time)).label("bucket")

    # 1. Trace bucket counts & average latency
    trace_rows = db.execute(
        select(
            bucket_expr,
            func.count(ft.c.trace_id).label("trace_count"),
            func.count(ft.c.trace_id).filter(ft.c.status == "completed").label("completed_count"),
            func.count(ft.c.trace_id).filter(ft.c.status == "failed").label("failed_count"),
            func.count(ft.c.trace_id).filter(ft.c.status == "running").label("running_count"),
            func.avg(ft.c.total_latency_ms).label("avg_latency_ms"),
        )
        .group_by(bucket_expr)
        .order_by(bucket_expr.asc())
    ).all()

    buckets: dict[datetime, dict[str, Any]] = {}
    for row in trace_rows:
        ts = _as_utc_aware(row.bucket)
        buckets[ts] = {
            "bucket_start": ts,
            "trace_count": int(row.trace_count or 0),
            "completed_count": int(row.completed_count or 0),
            "failed_count": int(row.failed_count or 0),
            "running_count": int(row.running_count or 0),
            "avg_latency_ms": (
                float(round(row.avg_latency_ms, 2))
                if row.avg_latency_ms is not None
                else None
            ),
            "total_tokens": 0,
            "total_estimated_cost": None,
            "priced_call_count": 0,
            "avg_overall_score": None,
            "scored_run_count": 0,
        }

    # 2. LLM tokens & cost bucketed by parent trace's start_time
    llm_rows = db.execute(
        select(
            bucket_expr,
            func.coalesce(func.sum(LLMCall.total_tokens), 0).label("total_tokens"),
            func.sum(LLMCall.estimated_cost).label("total_cost"),
            func.count(LLMCall.estimated_cost).label("priced_call_count"),
        )
        .join(Span, LLMCall.span_id == Span.id)
        .join(ft, Span.trace_id == ft.c.trace_id)
        .group_by(bucket_expr)
    ).all()

    for row in llm_rows:
        ts = _as_utc_aware(row.bucket)
        if ts in buckets:
            priced = int(row.priced_call_count or 0)
            buckets[ts]["total_tokens"] = int(row.total_tokens or 0)
            buckets[ts]["priced_call_count"] = priced
            buckets[ts]["total_estimated_cost"] = (
                _quantize_decimal(row.total_cost, _QUANTIZE_COST) if priced > 0 else None
            )

    # 3. Evaluation scores bucketed by parent trace's start_time
    eval_rows = db.execute(
        select(
            bucket_expr,
            func.count(EvaluationRun.overall_score).label("scored_run_count"),
            func.avg(EvaluationRun.overall_score).label("avg_overall_score"),
        )
        .join(ft, EvaluationRun.trace_id == ft.c.trace_id)
        .group_by(bucket_expr)
    ).all()

    for row in eval_rows:
        ts = _as_utc_aware(row.bucket)
        if ts in buckets:
            scored = int(row.scored_run_count or 0)
            buckets[ts]["scored_run_count"] = scored
            buckets[ts]["avg_overall_score"] = (
                _quantize_decimal(row.avg_overall_score, _QUANTIZE_RATE)
                if scored > 0
                else None
            )

    items = [
        AnalyticsTrendPointResponse(**buckets[ts])
        for ts in sorted(buckets.keys())
    ]
    return ProjectAnalyticsTrendsResponse(
        project_id=project_id,
        agent_id=agent_id,
        bucket=bucket,
        start_from=norm_from,
        start_to=norm_to,
        items=items,
    )


def get_project_agents_metrics(
    db: Session,
    project_id: uuid.UUID,
    *,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
) -> ProjectAgentsMetricsResponse:
    """Return trace performance rollups for every agent in a project (including zero-trace)."""
    norm_from, norm_to = _validate_date_range(start_from, start_to)

    trace_conditions = [Trace.agent_id == Agent.id]
    if norm_from is not None:
        trace_conditions.append(Trace.start_time >= norm_from)
    if norm_to is not None:
        trace_conditions.append(Trace.start_time <= norm_to)

    rows = db.execute(
        select(
            Agent.id.label("agent_id"),
            Agent.name.label("agent_name"),
            Agent.framework.label("framework"),
            Agent.is_active.label("is_active"),
            func.count(Trace.id).label("trace_count"),
            func.count(Trace.id).filter(Trace.status == "completed").label("completed_count"),
            func.count(Trace.id).filter(Trace.status == "failed").label("failed_count"),
            func.count(Trace.id).filter(Trace.status == "running").label("running_count"),
            func.avg(Trace.total_latency_ms).label("avg_latency_ms"),
            func.max(Trace.start_time).label("last_trace_at"),
        )
        .outerjoin(Trace, and_(*trace_conditions))
        .where(Agent.project_id == project_id)
        .group_by(Agent.id, Agent.name, Agent.framework, Agent.is_active)
        .order_by(func.count(Trace.id).desc(), Agent.name.asc())
    ).all()

    items = [
        AgentMetricsItemResponse(
            agent_id=row.agent_id,
            agent_name=row.agent_name,
            framework=row.framework,
            is_active=row.is_active,
            trace_count=int(row.trace_count or 0),
            completed_count=int(row.completed_count or 0),
            failed_count=int(row.failed_count or 0),
            running_count=int(row.running_count or 0),
            avg_latency_ms=(
                float(round(row.avg_latency_ms, 2))
                if row.avg_latency_ms is not None
                else None
            ),
            last_trace_at=row.last_trace_at,
        )
        for row in rows
    ]
    return ProjectAgentsMetricsResponse(
        project_id=project_id,
        start_from=norm_from,
        start_to=norm_to,
        items=items,
    )
