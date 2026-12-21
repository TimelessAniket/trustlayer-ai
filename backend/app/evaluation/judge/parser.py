"""Strict parser and Pydantic schema for structured LLM judge verdicts."""

from __future__ import annotations

import json
from collections.abc import Set as AbstractSet
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_EXPLANATION_LENGTH = 2_000
MAX_EVIDENCE_REFERENCES = 20
MAX_REFERENCE_LENGTH = 256
MAX_LIMITATIONS = 10
MAX_LIMITATION_LENGTH = 500


class JudgeParseError(Exception):
    """Raised when model output is not a valid structured ``JudgeVerdict``."""


def _reject_json_constant(token: str) -> Any:
    raise JudgeParseError(f"Disallowed JSON constant '{token}' in judge output.")


def _parse_bounded_decimal(value: object, field_name: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be numeric between 0 and 1, not a boolean.")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float, str)):
        try:
            dec = Decimal(str(value))
        except Exception as exc:
            raise ValueError(f"{field_name} must be a valid decimal number.") from exc
    else:
        raise ValueError(f"{field_name} must be numeric between 0 and 1.")
    if not dec.is_finite():
        raise ValueError(f"{field_name} must be finite.")
    if dec < Decimal("0") or dec > Decimal("1"):
        raise ValueError(f"{field_name} must be between 0 and 1 inclusive.")
    return dec


def _validate_string_tuple(
    items: tuple[str, ...],
    *,
    field_name: str,
    max_items: int,
    max_item_length: int,
) -> tuple[str, ...]:
    if len(items) > max_items:
        raise ValueError(f"{field_name} must contain at most {max_items} entries.")
    cleaned: list[str] = []
    for entry in items:
        if not isinstance(entry, str):
            raise ValueError(f"All entries in {field_name} must be strings.")
        text = entry.strip()
        if not text:
            raise ValueError(f"Entries in {field_name} must not be empty or whitespace.")
        if len(text) > max_item_length:
            raise ValueError(
                f"Each entry in {field_name} must be at most {max_item_length} characters."
            )
        cleaned.append(text)
    return tuple(cleaned)


class JudgeVerdict(BaseModel):
    """Frozen, strictly validated structured output emitted by an LLM judge.

    The model cannot supply ``passed``, ``metric_name``, ``category``,
    ``evaluator_type``, or ``weight``; those are strictly controlled by code.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    score: Decimal
    confidence: Decimal | None = None
    explanation: str = Field(..., min_length=1, max_length=MAX_EXPLANATION_LENGTH)
    evidence_references: tuple[str, ...] = Field(default=(), max_length=MAX_EVIDENCE_REFERENCES)
    limitations: tuple[str, ...] = Field(default=(), max_length=MAX_LIMITATIONS)

    @field_validator("score", mode="before")
    @classmethod
    def check_score(cls, value: object) -> Decimal:
        parsed = _parse_bounded_decimal(value, "score")
        if parsed is None:
            raise ValueError("score must not be null.")
        return parsed

    @field_validator("confidence", mode="before")
    @classmethod
    def check_confidence(cls, value: object) -> Decimal | None:
        return _parse_bounded_decimal(value, "confidence")

    @field_validator("explanation")
    @classmethod
    def check_explanation(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("explanation must not be empty or whitespace.")
        if len(cleaned) > MAX_EXPLANATION_LENGTH:
            raise ValueError(f"explanation must be at most {MAX_EXPLANATION_LENGTH} characters.")
        return cleaned

    @field_validator("evidence_references")
    @classmethod
    def check_evidence_refs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_string_tuple(
            value,
            field_name="evidence_references",
            max_items=MAX_EVIDENCE_REFERENCES,
            max_item_length=MAX_REFERENCE_LENGTH,
        )

    @field_validator("limitations")
    @classmethod
    def check_limitations(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_string_tuple(
            value,
            field_name="limitations",
            max_items=MAX_LIMITATIONS,
            max_item_length=MAX_LIMITATION_LENGTH,
        )


def parse_judge_verdict(
    raw_text: str,
    *,
    allowed_references: AbstractSet[str] | None = None,
) -> JudgeVerdict:
    """Strictly parse a raw JSON object string into a validated ``JudgeVerdict``.

    Rejects prose-wrapped JSON, markdown code fences, NaN/Infinity, unknown
    fields, oversized entries, and fabricated evidence references.
    """
    if not isinstance(raw_text, str):
        raise JudgeParseError("Judge response must be a JSON string.")
    stripped = raw_text.strip()
    if not stripped.startswith("{") or not stripped.endswith("}"):
        raise JudgeParseError("Judge response must be a single raw JSON object.")

    try:
        parsed_obj = json.loads(stripped, parse_constant=_reject_json_constant)
    except JudgeParseError:
        raise
    except (ValueError, TypeError) as exc:
        raise JudgeParseError("Judge response is not valid JSON.") from exc

    if not isinstance(parsed_obj, dict):
        raise JudgeParseError("Judge response JSON root must be an object.")

    try:
        verdict = JudgeVerdict.model_validate(parsed_obj)
    except ValidationError as exc:
        raise JudgeParseError("Judge response failed structured schema validation.") from exc

    if allowed_references is not None:
        unknown = [ref for ref in verdict.evidence_references if ref not in allowed_references]
        if unknown:
            raise JudgeParseError(
                "Judge cited evidence reference(s) not supplied in the request."
            )

    return verdict
