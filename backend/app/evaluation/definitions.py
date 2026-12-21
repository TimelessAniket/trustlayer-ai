"""Validated Pydantic schemas for reusable, versioned evaluation definitions."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.evaluation.types import EvaluationCategory

_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,31}$")
_EVALUATOR_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")


def _parse_non_negative_weight(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("weight must be a non-negative number, not a boolean.")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float, str)):
        try:
            dec = Decimal(str(value))
        except Exception as exc:
            raise ValueError("weight must be a valid decimal value.") from exc
    else:
        raise ValueError("weight must be a non-negative numeric value.")

    if not dec.is_finite():
        raise ValueError("weight must be finite.")
    if dec < Decimal("0"):
        raise ValueError("weight must be greater than or equal to 0.")
    return dec


def _validate_non_empty_text(value: str, field_name: str, max_length: int) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty or whitespace.")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} must be at most {max_length} characters.")
    return cleaned


def _validate_json_serializable_params(params: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(params, dict):
        raise ValueError("params must be a JSON object dictionary.")
    try:
        json.dumps(params, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "params must contain only JSON-serializable finite values."
        ) from exc
    return params


class CriterionConfig(BaseModel):
    """Immutable configuration for a single evaluation criterion."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str = Field(..., min_length=1, max_length=64)
    metric_name: str = Field(..., min_length=1, max_length=128)
    category: EvaluationCategory
    params: dict[str, Any] = Field(default_factory=dict)
    weight: Decimal = Field(default=Decimal("1"))

    @field_validator("type")
    @classmethod
    def validate_type(cls, value: str) -> str:
        cleaned = _validate_non_empty_text(value, "type", 64)
        if not _EVALUATOR_TYPE_PATTERN.match(cleaned):
            raise ValueError(
                "type must start with a lowercase letter and contain only lowercase letters, "
                "digits, '_', '-', '.', or ':'."
            )
        return cleaned

    @field_validator("metric_name")
    @classmethod
    def validate_metric_name(cls, value: str) -> str:
        return _validate_non_empty_text(value, "metric_name", 128)

    @field_validator("params")
    @classmethod
    def validate_params(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_json_serializable_params(value)

    @field_validator("weight", mode="before")
    @classmethod
    def validate_weight(cls, value: object) -> Decimal:
        return _parse_non_negative_weight(value)


def _validate_unique_criteria(criteria: list[CriterionConfig]) -> list[CriterionConfig]:
    seen: set[str] = set()
    for criterion in criteria:
        if criterion.metric_name in seen:
            raise ValueError(
                f"Duplicate metric_name '{criterion.metric_name}' within evaluation definition."
            )
        seen.add(criterion.metric_name)
    return criteria


class EvaluationDefinitionCreate(BaseModel):
    """Input schema for creating a project-scoped, versioned evaluation definition."""

    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID
    agent_id: uuid.UUID | None = None
    name: str = Field(..., min_length=1, max_length=255)
    version: str = Field(..., min_length=1, max_length=32)
    description: str | None = None
    criteria: list[CriterionConfig] = Field(..., min_length=1)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_non_empty_text(value, "name", 255)

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: str) -> str:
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

    @model_validator(mode="after")
    def validate_criteria_uniqueness(self) -> EvaluationDefinitionCreate:
        _validate_unique_criteria(self.criteria)
        return self


class EvaluationDefinitionResponse(BaseModel):
    """Read-only response schema representing a persisted evaluation definition."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    agent_id: uuid.UUID | None
    name: str
    version: str
    description: str | None
    criteria: list[CriterionConfig]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class EvaluationDefinitionSnapshot(BaseModel):
    """Frozen, JSONB-serializable snapshot stored on each evaluation run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    definition_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    name: str = Field(..., min_length=1, max_length=255)
    version: str = Field(..., min_length=1, max_length=32)
    criteria: tuple[CriterionConfig, ...] = Field(..., min_length=1)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_non_empty_text(value, "name", 255)

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: str) -> str:
        cleaned = _validate_non_empty_text(value, "version", 32)
        if not _VERSION_PATTERN.match(cleaned):
            raise ValueError(
                "version must start with an alphanumeric character and contain only "
                "alphanumeric characters, '.', '_', '+', or '-'."
            )
        return cleaned

    @model_validator(mode="after")
    def validate_unique_criteria(self) -> EvaluationDefinitionSnapshot:
        _validate_unique_criteria(list(self.criteria))
        return self

    def to_json_dict(self) -> dict[str, Any]:
        """Serialize the snapshot into a JSONB-safe dictionary."""
        return self.model_dump(mode="json")
