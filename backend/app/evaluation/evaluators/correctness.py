"""Deterministic, reference-based response correctness evaluators.

Limitations of deterministic matching:
- Exact and normalized text matching cannot verify semantic equivalence,
  paraphrases, negation handling, or factual grounding of arbitrary prose.
- Missing ``output_data`` (e.g. privacy defaults) or missing reference data
  always results in ``skipped`` rather than fabricated failure.
- No external API calls, LLMs, expressions, or arbitrary code are executed.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.evaluation.base import BaseEvaluator
from app.evaluation.definitions import CriterionConfig
from app.evaluation.evidence import TraceEvidence
from app.evaluation.types import (
    CriterionResult,
    EvaluationCategory,
    EvaluationStatus,
    RequiredEvidence,
)

MAX_REFERENCE_LENGTH = 10_000
MAX_PHRASE_LENGTH = 1_000
MAX_PHRASES_COUNT = 50
MAX_PATH_LENGTH = 256
MAX_PATH_DEPTH = 10
MAX_TEXT_LEAVES = 500
_WHITESPACE_RE = re.compile(r"\s+")
_QUANTIZE_4 = Decimal("0.0001")
_MISSING = object()


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANTIZE_4, rounding=ROUND_HALF_UP)


def _normalize_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text.strip()).casefold()


def _validate_path(path: str | None) -> str | None:
    if path is None:
        return None
    if not isinstance(path, str):
        raise ValueError("output_path must be a string.")
    cleaned = path.strip()
    if not cleaned:
        raise ValueError("output_path must not be empty or whitespace.")
    if len(cleaned) > MAX_PATH_LENGTH:
        raise ValueError(f"output_path must be at most {MAX_PATH_LENGTH} characters.")
    parts = cleaned.split(".")
    if len(parts) > MAX_PATH_DEPTH or any(not part for part in parts):
        raise ValueError("output_path must contain non-empty dot-separated keys (max depth 10).")
    return cleaned


def _extract_path(data: Mapping[str, Any], path: str | None) -> Any:
    if path is None:
        return data
    current: Any = data
    for segment in path.split("."):
        if isinstance(current, Mapping) and segment in current:
            current = current[segment]
        else:
            return _MISSING
    return current


def _to_plain_json_compatible(value: Any) -> Any:
    """Convert frozen MappingProxyType / tuple back to dict / list for comparison."""
    if isinstance(value, Mapping):
        return {k: _to_plain_json_compatible(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain_json_compatible(item) for item in value]
    return value


def _collect_strings(value: Any, out: list[str], *, depth: int = 0) -> None:
    if len(out) >= MAX_TEXT_LEAVES or depth > MAX_PATH_DEPTH:
        return
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, Mapping):
        for item in value.values():
            _collect_strings(item, out, depth=depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_strings(item, out, depth=depth + 1)


def _check_serialized_size(value: Any, field_name: str) -> None:
    encoded = json.dumps(value, allow_nan=False)
    if len(encoded) > MAX_REFERENCE_LENGTH:
        raise ValueError(f"{field_name} exceeds maximum allowed size ({MAX_REFERENCE_LENGTH}).")


def _is_real_number(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


class ExpectedOutputMatchParams(BaseModel):
    """Parameters for ``ExpectedOutputMatchEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    expected: dict[str, Any] | list[Any] | str | int | float | bool
    output_path: str | None = None
    match_mode: Literal["exact", "normalized_text"] = "exact"

    @field_validator("output_path")
    @classmethod
    def check_path(cls, value: str | None) -> str | None:
        return _validate_path(value)

    @model_validator(mode="after")
    def validate_reference(self) -> ExpectedOutputMatchParams:
        _check_serialized_size(self.expected, "expected")
        if self.match_mode == "normalized_text":
            if not isinstance(self.expected, str) or not self.expected.strip():
                raise ValueError(
                    "normalized_text mode requires a non-empty string 'expected' value."
                )
        return self


class RequiredPhrasesParams(BaseModel):
    """Parameters for ``RequiredPhrasesEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    phrases: tuple[str, ...] = Field(..., min_length=1, max_length=MAX_PHRASES_COUNT)
    output_path: str | None = None
    case_sensitive: bool = False
    match_all: bool = True

    @field_validator("output_path")
    @classmethod
    def check_path(cls, value: str | None) -> str | None:
        return _validate_path(value)

    @field_validator("phrases")
    @classmethod
    def validate_phrases(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned_list: list[str] = []
        total_len = 0
        for phrase in value:
            if not isinstance(phrase, str):
                raise ValueError("All entries in 'phrases' must be strings.")
            cleaned = phrase.strip()
            if not cleaned:
                raise ValueError("Entries in 'phrases' must not be empty or whitespace.")
            if len(cleaned) > MAX_PHRASE_LENGTH:
                raise ValueError(f"Each phrase must be at most {MAX_PHRASE_LENGTH} characters.")
            total_len += len(cleaned)
            cleaned_list.append(cleaned)
        if total_len > MAX_REFERENCE_LENGTH:
            raise ValueError(
                f"Combined phrase length exceeds maximum allowed ({MAX_REFERENCE_LENGTH})."
            )
        return tuple(cleaned_list)


ScalarValue = int | float | str | bool


class ExpectedValueComparisonParams(BaseModel):
    """Parameters for ``ExpectedValueComparisonEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    output_path: str
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in_set"]
    expected: ScalarValue | list[ScalarValue]
    tolerance: float | None = Field(default=None, ge=0)

    @field_validator("output_path")
    @classmethod
    def check_path(cls, value: str) -> str:
        validated = _validate_path(value)
        assert validated is not None
        return validated

    @model_validator(mode="after")
    def validate_operator_and_expected(self) -> ExpectedValueComparisonParams:
        _check_serialized_size(self.expected, "expected")
        if self.operator in ("gt", "gte", "lt", "lte"):
            if not _is_real_number(self.expected):
                raise ValueError(
                    f"Operator '{self.operator}' requires a finite numeric 'expected' value."
                )
            if not math.isfinite(float(self.expected)):
                raise ValueError("'expected' must be finite.")
        elif self.operator == "in_set":
            if not isinstance(self.expected, list) or not self.expected:
                raise ValueError("Operator 'in_set' requires a non-empty list 'expected' value.")
        else:
            if isinstance(self.expected, list):
                raise ValueError(f"Operator '{self.operator}' requires a scalar 'expected' value.")

        if self.tolerance is not None:
            if self.operator not in ("eq", "ne") or not _is_real_number(self.expected):
                raise ValueError(
                    "tolerance is only supported with numeric 'eq' or 'ne' comparisons."
                )
            if not math.isfinite(self.tolerance):
                raise ValueError("tolerance must be finite.")
        return self


class ExpectedOutputMatchEvaluator(BaseEvaluator):
    """Compares captured trace output against an explicitly configured reference."""

    evaluator_type = "expected_output_match"
    version = "1.0.0"
    category = EvaluationCategory.RESPONSE_CORRECTNESS
    required_evidence = RequiredEvidence(outputs=True)

    def validate_params(self, params: dict[str, Any]) -> ExpectedOutputMatchParams:
        try:
            return ExpectedOutputMatchParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)

        if evidence.output_data is None:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation="Trace output_data is unavailable (not captured).",
                metadata={"match_mode": params.match_mode, "output_available": False},
            )

        extracted = _extract_path(evidence.output_data, params.output_path)
        if extracted is _MISSING:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.FAILED,
                score=Decimal("0.0000"),
                passed=False,
                confidence=Decimal("1.0000"),
                explanation=f"Configured output_path '{params.output_path}' was not found.",
                metadata={
                    "match_mode": params.match_mode,
                    "output_path": params.output_path,
                    "path_found": False,
                },
            )

        actual = _to_plain_json_compatible(extracted)
        if params.match_mode == "normalized_text":
            if not isinstance(actual, str):
                return CriterionResult(
                    metric_name=config.metric_name,
                    category=config.category,
                    status=EvaluationStatus.FAILED,
                    score=Decimal("0.0000"),
                    passed=False,
                    confidence=Decimal("1.0000"),
                    explanation=(
                        "normalized_text match requires the extracted output to be a string."
                    ),
                    metadata={
                        "match_mode": params.match_mode,
                        "output_path": params.output_path,
                        "actual_type": type(actual).__name__,
                    },
                )
            assert isinstance(params.expected, str)
            matched = _normalize_text(actual) == _normalize_text(params.expected)
        else:
            # Avoid Python's True == 1 / False == 0 equality quirk.
            matched = type(actual) is type(params.expected) and actual == params.expected

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if matched else EvaluationStatus.FAILED,
            score=Decimal("1.0000") if matched else Decimal("0.0000"),
            passed=matched,
            confidence=Decimal("1.0000"),
            explanation=(
                f"Output matched expected reference using '{params.match_mode}' mode."
                if matched
                else f"Output did not match expected reference using '{params.match_mode}' mode."
            ),
            metadata={
                "match_mode": params.match_mode,
                "output_path": params.output_path,
                "matched": matched,
                "actual_type": type(actual).__name__,
            },
        )


class RequiredPhrasesEvaluator(BaseEvaluator):
    """Checks presence of explicitly configured required phrases in trace output."""

    evaluator_type = "required_phrases"
    version = "1.0.0"
    category = EvaluationCategory.RESPONSE_CORRECTNESS
    required_evidence = RequiredEvidence(outputs=True)

    def validate_params(self, params: dict[str, Any]) -> RequiredPhrasesParams:
        try:
            return RequiredPhrasesParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)

        if evidence.output_data is None:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation="Trace output_data is unavailable (not captured).",
                metadata={"output_available": False},
            )

        extracted = _extract_path(evidence.output_data, params.output_path)
        if extracted is _MISSING:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.FAILED,
                score=Decimal("0.0000"),
                passed=False,
                confidence=Decimal("1.0000"),
                explanation=f"Configured output_path '{params.output_path}' was not found.",
                metadata={"output_path": params.output_path, "path_found": False},
            )

        if params.output_path is not None:
            if not isinstance(extracted, str):
                return CriterionResult(
                    metric_name=config.metric_name,
                    category=config.category,
                    status=EvaluationStatus.FAILED,
                    score=Decimal("0.0000"),
                    passed=False,
                    confidence=Decimal("1.0000"),
                    explanation="Value at configured output_path is not a string.",
                    metadata={
                        "output_path": params.output_path,
                        "actual_type": type(extracted).__name__,
                    },
                )
            haystack_parts = [extracted]
        else:
            haystack_parts = []
            _collect_strings(extracted, haystack_parts)
            if not haystack_parts:
                return CriterionResult(
                    metric_name=config.metric_name,
                    category=config.category,
                    status=EvaluationStatus.SKIPPED,
                    explanation="Trace output_data contains no text values to inspect.",
                    metadata={"text_values_found": 0},
                )

        haystack = "\n".join(haystack_parts)
        norm_haystack = haystack if params.case_sensitive else haystack.casefold()

        missing: list[str] = []
        matched_count = 0
        for phrase in params.phrases:
            needle = phrase if params.case_sensitive else phrase.casefold()
            if needle in norm_haystack:
                matched_count += 1
            else:
                missing.append(phrase)

        total = len(params.phrases)
        score = _quantize(Decimal(matched_count) / Decimal(total))
        passed = matched_count == total if params.match_all else matched_count > 0

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=score,
            passed=passed,
            confidence=Decimal("1.0000"),
            explanation=(
                f"Matched {matched_count}/{total} required phrase(s)."
            ),
            metadata={
                "output_path": params.output_path,
                "case_sensitive": params.case_sensitive,
                "match_all": params.match_all,
                "matched_count": matched_count,
                "required_count": total,
                "missing_phrases": missing,
            },
        )


class ExpectedValueComparisonEvaluator(BaseEvaluator):
    """Performs explicit scalar/numeric/set comparison at a required ``output_path``."""

    evaluator_type = "expected_value_comparison"
    version = "1.0.0"
    category = EvaluationCategory.RESPONSE_CORRECTNESS
    required_evidence = RequiredEvidence(outputs=True)

    def validate_params(self, params: dict[str, Any]) -> ExpectedValueComparisonParams:
        try:
            return ExpectedValueComparisonParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def _compare(
        self,
        actual: Any,
        params: ExpectedValueComparisonParams,
    ) -> tuple[bool, str]:
        op = params.operator
        exp = params.expected

        if op == "in_set":
            assert isinstance(exp, list)
            matched = any(type(actual) is type(item) and actual == item for item in exp)
            return matched, "in_set"

        if op in ("gt", "gte", "lt", "lte"):
            if not _is_real_number(actual) or not math.isfinite(float(actual)):
                return False, "type_mismatch"
            assert _is_real_number(exp)
            left, right = float(actual), float(exp)
            checks = {
                "gt": left > right,
                "gte": left >= right,
                "lt": left < right,
                "lte": left <= right,
            }
            return checks[op], op

        # eq / ne
        if _is_real_number(actual) and _is_real_number(exp) and params.tolerance is not None:
            if not math.isfinite(float(actual)):
                return False, "type_mismatch"
            equal = math.isclose(float(actual), float(exp), abs_tol=params.tolerance)
        else:
            equal = type(actual) is type(exp) and actual == exp
        return (equal if op == "eq" else not equal), op

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)

        if evidence.output_data is None:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation="Trace output_data is unavailable (not captured).",
                metadata={"operator": params.operator, "output_available": False},
            )

        extracted = _extract_path(evidence.output_data, params.output_path)
        if extracted is _MISSING:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.FAILED,
                score=Decimal("0.0000"),
                passed=False,
                confidence=Decimal("1.0000"),
                explanation=f"Configured output_path '{params.output_path}' was not found.",
                metadata={
                    "output_path": params.output_path,
                    "operator": params.operator,
                    "path_found": False,
                },
            )

        matched, reason = self._compare(extracted, params)
        if reason == "type_mismatch":
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.FAILED,
                score=Decimal("0.0000"),
                passed=False,
                confidence=Decimal("1.0000"),
                explanation=(
                    f"Extracted value type '{type(extracted).__name__}' is incompatible "
                    f"with operator '{params.operator}'."
                ),
                metadata={
                    "output_path": params.output_path,
                    "operator": params.operator,
                    "actual_type": type(extracted).__name__,
                },
            )

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if matched else EvaluationStatus.FAILED,
            score=Decimal("1.0000") if matched else Decimal("0.0000"),
            passed=matched,
            confidence=Decimal("1.0000"),
            explanation=(
                f"Comparison '{params.operator}' passed for output_path '{params.output_path}'."
                if matched
                else (
                    f"Comparison '{params.operator}' failed for "
                    f"output_path '{params.output_path}'."
                )
            ),
            metadata={
                "output_path": params.output_path,
                "operator": params.operator,
                "matched": matched,
                "actual_type": type(extracted).__name__,
            },
        )
