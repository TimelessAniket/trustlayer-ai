import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.evaluation.definitions import (
    _VERSION_PATTERN,
    CriterionConfig,
    _validate_non_empty_text,
    _validate_unique_criteria,
)


class EvaluationDefinitionCreateRequest(BaseModel):
    """Project-scoped request payload for creating an immutable definition version."""

    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID | None = None
    name: str = Field(..., min_length=1, max_length=255)
    version: str = Field(..., min_length=1, max_length=32)
    description: str | None = None
    criteria: list[CriterionConfig] = Field(..., min_length=1)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _validate_non_empty_text(value, "name", 255)

    @field_validator("version")
    @classmethod
    def check_version(cls, value: str) -> str:
        cleaned = _validate_non_empty_text(value, "version", 32)
        if not _VERSION_PATTERN.match(cleaned):
            raise ValueError(
                "version must start with an alphanumeric character and contain only "
                "alphanumeric characters, '.', '_', '+', or '-'."
            )
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("criteria")
    @classmethod
    def check_unique_criteria(cls, value: list[CriterionConfig]) -> list[CriterionConfig]:
        return _validate_unique_criteria(value)


class EvaluationDefinitionStatusUpdate(BaseModel):
    """Request payload for activating or deactivating an evaluation definition."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool


class EvaluationDefinitionSummaryResponse(BaseModel):
    """Lightweight definition summary for paginated list endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    agent_id: uuid.UUID | None
    name: str
    version: str
    description: str | None
    is_active: bool
    criterion_count: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime


class EvaluationRunCreateRequest(BaseModel):
    """Request payload triggering a synchronous evaluation run on an existing trace."""

    model_config = ConfigDict(extra="forbid")

    trace_id: uuid.UUID
    definition_id: uuid.UUID
    idempotency_key: str | None = Field(default=None, max_length=255)

    @field_validator("idempotency_key")
    @classmethod
    def normalize_idempotency_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("idempotency_key must not be empty or whitespace.")
        return cleaned


class EvaluationResultResponse(BaseModel):
    """Per-metric evaluation result including status, score, and explanation."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    evaluation_run_id: uuid.UUID
    metric_name: str
    status: str
    category: str | None = None
    score: Decimal | None
    passed: bool | None
    confidence: Decimal | None = None
    explanation: str | None
    metadata: dict[str, Any] = Field(validation_alias="metadata_")
    created_at: datetime


class EvaluationRunSummaryResponse(BaseModel):
    """Lightweight evaluation run summary for list endpoints."""

    id: uuid.UUID
    trace_id: uuid.UUID
    definition_id: uuid.UUID | None = None
    evaluator_version: str
    status: str
    overall_score: Decimal | None
    error_message: str | None = None
    idempotency_key: str | None = None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    result_count: int = Field(ge=0)


class EvaluationRunDetailResponse(BaseModel):
    """Detailed evaluation run including all associated metric results."""

    id: uuid.UUID
    trace_id: uuid.UUID
    definition_id: uuid.UUID | None = None
    evaluator_version: str
    status: str
    overall_score: Decimal | None
    definition_snapshot: dict[str, Any] = Field(default_factory=dict)
    category_scores: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    idempotency_key: str | None = None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    results: list[EvaluationResultResponse]
