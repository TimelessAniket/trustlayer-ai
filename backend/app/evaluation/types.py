"""Core evaluation engine types, statuses, and result validation."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EvaluationStatus(StrEnum):
    """Outcome status for an individual evaluation criterion."""

    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    SKIPPED = "skipped"
    ERROR = "error"


class EvaluationCategory(StrEnum):
    """Supported evaluation categories for Phase 4.

    Bias and fairness evaluation is intentionally excluded from the initial
    implementation because it requires benchmark datasets and multi-trace
    statistical sampling.
    """

    EXECUTION_QUALITY = "execution_quality"
    TASK_COMPLETION = "task_completion"
    RESPONSE_CORRECTNESS = "response_correctness"
    TOOL_ACCURACY = "tool_accuracy"
    SECURITY = "security"


def _parse_bounded_decimal(value: object, field_name: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a number between 0 and 1, not a boolean.")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float, str)):
        try:
            dec = Decimal(str(value))
        except Exception as exc:
            raise ValueError(f"{field_name} must be a valid decimal value.") from exc
    else:
        raise ValueError(f"{field_name} must be a numeric value between 0 and 1.")

    if not dec.is_finite():
        raise ValueError(f"{field_name} must be finite.")
    if dec < Decimal("0") or dec > Decimal("1"):
        raise ValueError(f"{field_name} must be between 0 and 1 inclusive.")
    return dec


class RequiredEvidence(BaseModel):
    """Declares which trace fields an evaluator requires to run meaningfully."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inputs: bool = False
    outputs: bool = False
    spans: bool = False
    llm_calls: bool = False
    tool_calls: bool = False
    tool_arguments: bool = False
    tool_results: bool = False


class CriterionResult(BaseModel):
    """Validated result emitted by a single evaluator criterion.

    Enforces exact consistency between ``status``, ``score``, and ``passed``:
    - ``passed``  -> numeric ``score`` in [0, 1], ``passed=True``
    - ``failed``  -> numeric ``score`` in [0, 1], ``passed=False``
    - ``warning`` -> optional numeric ``score`` in [0, 1], ``passed=None``
    - ``skipped`` -> ``score=None``, ``passed=None``
    - ``error``   -> ``score=None``, ``passed=None``
    """

    model_config = ConfigDict(extra="forbid")

    metric_name: str = Field(..., min_length=1, max_length=128)
    category: EvaluationCategory
    status: EvaluationStatus
    score: Decimal | None = None
    passed: bool | None = None
    confidence: Decimal | None = None
    explanation: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("metric_name")
    @classmethod
    def validate_metric_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("metric_name must not be empty or whitespace.")
        return cleaned

    @field_validator("score", mode="before")
    @classmethod
    def validate_score(cls, value: object) -> Decimal | None:
        return _parse_bounded_decimal(value, "score")

    @field_validator("confidence", mode="before")
    @classmethod
    def validate_confidence(cls, value: object) -> Decimal | None:
        return _parse_bounded_decimal(value, "confidence")

    @model_validator(mode="after")
    def validate_status_consistency(self) -> CriterionResult:
        if self.status is EvaluationStatus.PASSED:
            if self.score is None:
                raise ValueError("A 'passed' result must include a numeric score.")
            if self.passed is not True:
                raise ValueError("A 'passed' result must have passed=True.")
        elif self.status is EvaluationStatus.FAILED:
            if self.score is None:
                raise ValueError("A 'failed' result must include a numeric score.")
            if self.passed is not False:
                raise ValueError("A 'failed' result must have passed=False.")
        elif self.status is EvaluationStatus.WARNING:
            if self.passed is not None:
                raise ValueError("A 'warning' result must have passed=None.")
        elif self.status in (EvaluationStatus.SKIPPED, EvaluationStatus.ERROR):
            if self.score is not None:
                raise ValueError(f"A '{self.status.value}' result must have score=None.")
            if self.passed is not None:
                raise ValueError(f"A '{self.status.value}' result must have passed=None.")
        return self


class CategorySummary(BaseModel):
    """Aggregated score and outcome counts for a single evaluation category."""

    model_config = ConfigDict(extra="forbid")

    score: Decimal | None = None
    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    warning: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    error: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)


class EvaluationSummary(BaseModel):
    """Deterministic aggregate summary for a set of criterion results."""

    model_config = ConfigDict(extra="forbid")

    overall_score: Decimal | None = None
    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    warning: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    error: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    include_warnings: bool = True
    category_scores: dict[str, CategorySummary] = Field(default_factory=dict)
