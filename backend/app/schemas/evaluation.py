import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvaluationResultResponse(BaseModel):
    """Per-metric evaluation result including score, pass/fail, and explanation."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    evaluation_run_id: uuid.UUID
    metric_name: str
    score: Decimal
    passed: bool
    explanation: str | None
    metadata: dict[str, Any] = Field(validation_alias="metadata_")
    created_at: datetime


class EvaluationRunSummaryResponse(BaseModel):
    """Lightweight evaluation run summary for list endpoints."""

    id: uuid.UUID
    trace_id: uuid.UUID
    evaluator_version: str
    status: str
    overall_score: Decimal | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    result_count: int = Field(ge=0)


class EvaluationRunDetailResponse(BaseModel):
    """Detailed evaluation run including all associated metric results."""

    id: uuid.UUID
    trace_id: uuid.UUID
    evaluator_version: str
    status: str
    overall_score: Decimal | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    results: list[EvaluationResultResponse]
