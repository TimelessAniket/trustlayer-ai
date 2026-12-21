"""Deterministic tool accuracy evaluators using recorded ``ToolCallEvidence``.

Limitations:
- ``TraceEvidence.tool_calls`` is an empty tuple both when an agent genuinely
  made zero tool calls and when a producer did not record tool calls. Because
  no capture-completeness flag currently exists in the SDK, LangGraph
  integration, ingestion API, or database schema, all tool-collection
  evaluators treat an empty ``tool_calls`` collection as ambiguous and return
  ``skipped`` rather than claiming pass or failure.
- ``ToolCallEvidence.arguments`` is stored as ``{}`` in PostgreSQL when tool
  argument capture is disabled (privacy default) and when a tool receives no
  arguments. ``tool_argument_validation`` therefore defaults to
  ``treat_empty_arguments_as_missing=True`` so privacy-default traces return
  ``skipped`` rather than false failures.
- Successful tool execution status does not imply the returned tool result was
  semantically correct or appropriately used by the agent.
- Raw tool arguments and raw error messages are never copied into explanations
  or evaluation result metadata.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.evaluation.base import BaseEvaluator
from app.evaluation.definitions import CriterionConfig
from app.evaluation.evidence import ToolCallEvidence, TraceEvidence
from app.evaluation.types import (
    CriterionResult,
    EvaluationCategory,
    EvaluationStatus,
    RequiredEvidence,
)

MAX_TOOLS_LIST = 100
MAX_TOOL_NAME_LENGTH = 255
MAX_KEYS_COUNT = 100
MAX_KEY_LENGTH = 255
MAX_EXPECTED_SERIALIZED_LENGTH = 10_000
_QUANTIZE_4 = Decimal("0.0001")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANTIZE_4, rounding=ROUND_HALF_UP)


def _normalize_tool_name(name: str, *, case_sensitive: bool) -> str:
    return name if case_sensitive else name.casefold()


def _validate_tool_names(
    names: tuple[str, ...],
    field_name: str,
    *,
    min_length: int,
) -> tuple[str, ...]:
    if len(names) < min_length:
        raise ValueError(f"{field_name} must contain at least {min_length} tool name(s).")
    if len(names) > MAX_TOOLS_LIST:
        raise ValueError(f"{field_name} must contain at most {MAX_TOOLS_LIST} tool names.")
    cleaned_list: list[str] = []
    seen: set[str] = set()
    for raw in names:
        if not isinstance(raw, str):
            raise ValueError(f"All entries in {field_name} must be strings.")
        cleaned = raw.strip()
        if not cleaned:
            raise ValueError(f"Entries in {field_name} must not be empty or whitespace.")
        if len(cleaned) > MAX_TOOL_NAME_LENGTH:
            raise ValueError(
                f"Each tool name in {field_name} must be at most {MAX_TOOL_NAME_LENGTH} characters."
            )
        if cleaned in seen:
            raise ValueError(f"Duplicate tool name '{cleaned}' in {field_name}.")
        seen.add(cleaned)
        cleaned_list.append(cleaned)
    return tuple(cleaned_list)


def _parse_rate(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("min_success_rate must be a number between 0 and 1, not a boolean.")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float, str)):
        try:
            dec = Decimal(str(value))
        except Exception as exc:
            raise ValueError("min_success_rate must be a valid decimal value.") from exc
    else:
        raise ValueError("min_success_rate must be numeric.")
    if not dec.is_finite() or dec < Decimal("0") or dec > Decimal("1"):
        raise ValueError("min_success_rate must be between 0 and 1 inclusive.")
    return dec


def _to_plain_json_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _to_plain_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain_json_value(item) for item in value]
    return value


def _strict_equal(actual: Any, expected: Any) -> bool:
    """Strict JSON-value equality avoiding Python's ``True == 1`` quirk."""
    plain_actual = _to_plain_json_value(actual)
    if type(plain_actual) is not type(expected):
        return False
    if isinstance(plain_actual, dict):
        if plain_actual.keys() != expected.keys():
            return False
        return all(_strict_equal(plain_actual[k], expected[k]) for k in expected)
    if isinstance(plain_actual, list):
        if len(plain_actual) != len(expected):
            return False
        return all(_strict_equal(a, b) for a, b in zip(plain_actual, expected, strict=True))
    return bool(plain_actual == expected)


class ToolExecutionSuccessRateParams(BaseModel):
    """Parameters for ``ToolExecutionSuccessRateEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_success_rate: Decimal = Field(default=Decimal("1"))
    include_running_as_failed: bool = False

    @field_validator("min_success_rate", mode="before")
    @classmethod
    def check_rate(cls, value: object) -> Decimal:
        return _parse_rate(value)


class RequiredToolUsageParams(BaseModel):
    """Parameters for ``RequiredToolUsageEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tools: tuple[str, ...]
    match_all: bool = True
    require_completed: bool = False
    case_sensitive: bool = True

    @field_validator("tools")
    @classmethod
    def check_tools(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_tool_names(value, "tools", min_length=1)


class AllowedToolUsageParams(BaseModel):
    """Parameters for ``AllowedToolUsageEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed_tools: tuple[str, ...]
    case_sensitive: bool = True

    @field_validator("allowed_tools")
    @classmethod
    def check_allowed(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_tool_names(value, "allowed_tools", min_length=0)


class ProhibitedToolUsageParams(BaseModel):
    """Parameters for ``ProhibitedToolUsageEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prohibited_tools: tuple[str, ...]
    case_sensitive: bool = True

    @field_validator("prohibited_tools")
    @classmethod
    def check_prohibited(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_tool_names(value, "prohibited_tools", min_length=1)


class ToolArgumentValidationParams(BaseModel):
    """Parameters for ``ToolArgumentValidationEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_name: str = Field(..., min_length=1, max_length=MAX_TOOL_NAME_LENGTH)
    required_keys: tuple[str, ...] = ()
    expected_values: dict[str, Any] = Field(default_factory=dict)
    check_mode: Literal["all_calls", "any_call"] = "all_calls"
    case_sensitive_tool_name: bool = True
    treat_empty_arguments_as_missing: bool = True

    @field_validator("tool_name")
    @classmethod
    def check_tool_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("tool_name must not be empty or whitespace.")
        return cleaned

    @field_validator("required_keys")
    @classmethod
    def check_required_keys(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) > MAX_KEYS_COUNT:
            raise ValueError(f"required_keys must contain at most {MAX_KEYS_COUNT} keys.")
        cleaned_list: list[str] = []
        seen: set[str] = set()
        for key in value:
            if not isinstance(key, str):
                raise ValueError("All entries in required_keys must be strings.")
            cleaned = key.strip()
            if not cleaned or len(cleaned) > MAX_KEY_LENGTH:
                raise ValueError(
                    f"Each key in required_keys must be 1..{MAX_KEY_LENGTH} non-whitespace chars."
                )
            if cleaned in seen:
                raise ValueError(f"Duplicate key '{cleaned}' in required_keys.")
            seen.add(cleaned)
            cleaned_list.append(cleaned)
        return tuple(cleaned_list)

    @field_validator("expected_values")
    @classmethod
    def check_expected_values(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > MAX_KEYS_COUNT:
            raise ValueError(f"expected_values must contain at most {MAX_KEYS_COUNT} entries.")
        for key in value:
            if not isinstance(key, str) or not key.strip() or len(key) > MAX_KEY_LENGTH:
                raise ValueError(
                    f"Keys in expected_values must be 1..{MAX_KEY_LENGTH} non-whitespace chars."
                )
        try:
            encoded = json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "expected_values must contain only JSON-serializable finite values."
            ) from exc
        if len(encoded) > MAX_EXPECTED_SERIALIZED_LENGTH:
            raise ValueError(
                f"expected_values exceeds maximum size ({MAX_EXPECTED_SERIALIZED_LENGTH})."
            )
        return value

    @model_validator(mode="after")
    def require_at_least_one_check(self) -> ToolArgumentValidationParams:
        if not self.required_keys and not self.expected_values:
            raise ValueError(
                "Specify at least one entry in 'required_keys' or 'expected_values'."
            )
        return self


class ToolExecutionSuccessRateEvaluator(BaseEvaluator):
    """Measures the proportion of recorded tool calls that completed successfully."""

    evaluator_type = "tool_execution_success_rate"
    version = "1.0.0"
    category = EvaluationCategory.TOOL_ACCURACY
    required_evidence = RequiredEvidence(tool_calls=True)

    def validate_params(self, params: dict[str, Any]) -> ToolExecutionSuccessRateParams:
        try:
            return ToolExecutionSuccessRateParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)
        calls = evidence.tool_calls
        total = len(calls)

        if total == 0:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "No tool calls were recorded and capture completeness is unknown; "
                    "tool execution success rate cannot be computed."
                ),
                metadata={
                    "total_calls": 0,
                    "capture_completeness_known": False,
                    "result_correctness_verified": False,
                },
            )

        completed = sum(1 for c in calls if c.status == "completed")
        failed = sum(1 for c in calls if c.status == "failed")
        running = sum(1 for c in calls if c.status == "running")
        denominator = total if params.include_running_as_failed else (completed + failed)

        if denominator == 0:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "No terminal tool calls recorded (all recorded calls are still running)."
                ),
                metadata={
                    "total_calls": total,
                    "completed_calls": completed,
                    "failed_calls": failed,
                    "running_calls": running,
                    "result_correctness_verified": False,
                },
            )

        rate = _quantize(Decimal(completed) / Decimal(denominator))
        passed = rate >= params.min_success_rate
        failed_tools = sorted({c.tool_name for c in calls if c.status == "failed"})

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=rate,
            passed=passed,
            confidence=Decimal("1.0000"),
            explanation=(
                f"{completed}/{denominator} eligible tool call(s) completed "
                f"(rate={rate}, threshold={params.min_success_rate}). "
                "Execution status does not verify semantic correctness of tool results."
            ),
            metadata={
                "total_calls": total,
                "completed_calls": completed,
                "failed_calls": failed,
                "running_calls": running,
                "denominator": denominator,
                "min_success_rate": str(params.min_success_rate),
                "include_running_as_failed": params.include_running_as_failed,
                "failed_tools": failed_tools,
                "result_correctness_verified": False,
            },
        )


class RequiredToolUsageEvaluator(BaseEvaluator):
    """Checks whether explicitly required tools were invoked during trace execution."""

    evaluator_type = "required_tool_usage"
    version = "1.0.0"
    category = EvaluationCategory.TOOL_ACCURACY
    required_evidence = RequiredEvidence(tool_calls=True)

    def validate_params(self, params: dict[str, Any]) -> RequiredToolUsageParams:
        try:
            return RequiredToolUsageParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)
        if not evidence.tool_calls:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "No tool calls were recorded and capture completeness is unknown; "
                    "cannot distinguish zero tool invocations from unrecorded calls."
                ),
                metadata={"total_calls": 0, "capture_completeness_known": False},
            )

        eligible_calls = (
            [c for c in evidence.tool_calls if c.status == "completed"]
            if params.require_completed
            else list(evidence.tool_calls)
        )
        observed_counts: dict[str, int] = {}
        for call in eligible_calls:
            norm = _normalize_tool_name(call.tool_name, case_sensitive=params.case_sensitive)
            observed_counts[norm] = observed_counts.get(norm, 0) + 1

        missing: list[str] = []
        matched: list[str] = []
        call_counts: dict[str, int] = {}
        for tool in params.tools:
            norm = _normalize_tool_name(tool, case_sensitive=params.case_sensitive)
            count = observed_counts.get(norm, 0)
            call_counts[tool] = count
            if count > 0:
                matched.append(tool)
            else:
                missing.append(tool)

        total_required = len(params.tools)
        matched_count = len(matched)
        score = _quantize(Decimal(matched_count) / Decimal(total_required))
        passed = matched_count == total_required if params.match_all else matched_count > 0

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=score,
            passed=passed,
            confidence=Decimal("1.0000"),
            explanation=(
                f"{matched_count}/{total_required} required tool(s) satisfied"
                + (" (completed status required)." if params.require_completed else ".")
            ),
            metadata={
                "total_calls": len(evidence.tool_calls),
                "match_all": params.match_all,
                "require_completed": params.require_completed,
                "case_sensitive": params.case_sensitive,
                "matched_tools": matched,
                "missing_tools": missing,
                "required_tool_call_counts": call_counts,
            },
        )


class AllowedToolUsageEvaluator(BaseEvaluator):
    """Checks that all recorded tool calls belong to a configured allowlist."""

    evaluator_type = "allowed_tool_usage"
    version = "1.0.0"
    category = EvaluationCategory.TOOL_ACCURACY
    required_evidence = RequiredEvidence(tool_calls=True)

    def validate_params(self, params: dict[str, Any]) -> AllowedToolUsageParams:
        try:
            return AllowedToolUsageParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)
        calls = evidence.tool_calls
        total = len(calls)

        if total == 0:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "No tool calls were recorded and capture completeness is unknown; "
                    "cannot distinguish zero tool invocations from unrecorded calls."
                ),
                metadata={
                    "total_calls": 0,
                    "unexpected_tools": [],
                    "capture_completeness_known": False,
                },
            )

        allowed_norm = {
            _normalize_tool_name(name, case_sensitive=params.case_sensitive)
            for name in params.allowed_tools
        }
        allowed_count = 0
        unexpected: set[str] = set()
        for call in calls:
            norm = _normalize_tool_name(call.tool_name, case_sensitive=params.case_sensitive)
            if norm in allowed_norm:
                allowed_count += 1
            else:
                unexpected.add(call.tool_name)

        score = _quantize(Decimal(allowed_count) / Decimal(total))
        passed = not unexpected

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=score,
            passed=passed,
            confidence=Decimal("1.0000"),
            explanation=(
                f"All {total} recorded tool call(s) are in the allowed tool list."
                if passed
                else (
                    f"{total - allowed_count}/{total} tool call(s) used disallowed tool(s): "
                    f"{', '.join(sorted(unexpected))}."
                )
            ),
            metadata={
                "total_calls": total,
                "allowed_call_count": allowed_count,
                "disallowed_call_count": total - allowed_count,
                "unexpected_tools": sorted(unexpected),
                "case_sensitive": params.case_sensitive,
            },
        )


class ProhibitedToolUsageEvaluator(BaseEvaluator):
    """Detects calls to explicitly prohibited tools."""

    evaluator_type = "prohibited_tool_usage"
    version = "1.0.0"
    category = EvaluationCategory.TOOL_ACCURACY
    required_evidence = RequiredEvidence(tool_calls=True)

    def validate_params(self, params: dict[str, Any]) -> ProhibitedToolUsageParams:
        try:
            return ProhibitedToolUsageParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)
        calls = evidence.tool_calls
        total = len(calls)

        if total == 0:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "No tool calls were recorded and capture completeness is unknown; "
                    "cannot distinguish zero tool invocations from unrecorded calls."
                ),
                metadata={
                    "total_calls": 0,
                    "prohibited_tools_called": [],
                    "capture_completeness_known": False,
                },
            )

        prohibited_norm = {
            _normalize_tool_name(name, case_sensitive=params.case_sensitive)
            for name in params.prohibited_tools
        }
        violation_count = 0
        violated_names: set[str] = set()
        for call in calls:
            norm = _normalize_tool_name(call.tool_name, case_sensitive=params.case_sensitive)
            if norm in prohibited_norm:
                violation_count += 1
                violated_names.add(call.tool_name)

        score = _quantize(Decimal(total - violation_count) / Decimal(total))
        passed = violation_count == 0

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=score,
            passed=passed,
            confidence=Decimal("1.0000"),
            explanation=(
                f"None of the {total} recorded tool call(s) used a prohibited tool."
                if passed
                else (
                    f"{violation_count}/{total} tool call(s) used prohibited tool(s): "
                    f"{', '.join(sorted(violated_names))}."
                )
            ),
            metadata={
                "total_calls": total,
                "prohibited_call_count": violation_count,
                "prohibited_tools_called": sorted(violated_names),
                "case_sensitive": params.case_sensitive,
            },
        )


class ToolArgumentValidationEvaluator(BaseEvaluator):
    """Validates required keys and expected values on captured tool-call arguments.

    Never echoes raw tool argument values into explanations or metadata.
    """

    evaluator_type = "tool_argument_validation"
    version = "1.0.0"
    category = EvaluationCategory.TOOL_ACCURACY
    required_evidence = RequiredEvidence(tool_calls=True, tool_arguments=True)

    def validate_params(self, params: dict[str, Any]) -> ToolArgumentValidationParams:
        try:
            return ToolArgumentValidationParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def _inspect_call(
        self,
        call: ToolCallEvidence,
        params: ToolArgumentValidationParams,
    ) -> tuple[bool, list[str], list[str]]:
        args = call.arguments
        missing_keys = [k for k in params.required_keys if k not in args]
        mismatched_keys: list[str] = []
        for key, expected_val in params.expected_values.items():
            if key not in args:
                if key not in missing_keys:
                    missing_keys.append(key)
            elif not _strict_equal(args[key], expected_val):
                mismatched_keys.append(key)
        return (not missing_keys and not mismatched_keys), missing_keys, mismatched_keys

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)
        target_norm = _normalize_tool_name(
            params.tool_name,
            case_sensitive=params.case_sensitive_tool_name,
        )
        matching_calls = [
            c
            for c in evidence.tool_calls
            if _normalize_tool_name(
                c.tool_name,
                case_sensitive=params.case_sensitive_tool_name,
            )
            == target_norm
        ]

        if not matching_calls:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    f"No recorded calls found for tool '{params.tool_name}'; "
                    "argument validation skipped."
                ),
                metadata={
                    "tool_name": params.tool_name,
                    "matching_calls": 0,
                    "semantic_correctness_verified": False,
                },
            )

        evaluated_calls: list[ToolCallEvidence] = []
        skipped_empty = 0
        for call in matching_calls:
            if params.treat_empty_arguments_as_missing and len(call.arguments) == 0:
                skipped_empty += 1
            else:
                evaluated_calls.append(call)

        if not evaluated_calls:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    f"Arguments for {skipped_empty} call(s) to '{params.tool_name}' are empty "
                    "or were not captured; argument validation skipped."
                ),
                metadata={
                    "tool_name": params.tool_name,
                    "matching_calls": len(matching_calls),
                    "calls_skipped_missing_arguments": skipped_empty,
                    "semantic_correctness_verified": False,
                },
            )

        passed_calls = 0
        all_missing: set[str] = set()
        all_mismatched: set[str] = set()
        for call in evaluated_calls:
            ok, missing_keys, mismatched_keys = self._inspect_call(call, params)
            if ok:
                passed_calls += 1
            else:
                all_missing.update(missing_keys)
                all_mismatched.update(mismatched_keys)

        evaluated_count = len(evaluated_calls)
        score = _quantize(Decimal(passed_calls) / Decimal(evaluated_count))
        passed = passed_calls == evaluated_count if params.check_mode == "all_calls" else (
            passed_calls > 0
        )

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=score,
            passed=passed,
            confidence=Decimal("1.0000"),
            explanation=(
                f"{passed_calls}/{evaluated_count} evaluated call(s) to '{params.tool_name}' "
                f"satisfied argument checks (check_mode='{params.check_mode}')."
            ),
            metadata={
                "tool_name": params.tool_name,
                "check_mode": params.check_mode,
                "matching_calls": len(matching_calls),
                "evaluated_calls": evaluated_count,
                "passed_calls": passed_calls,
                "calls_skipped_missing_arguments": skipped_empty,
                "missing_keys": sorted(all_missing),
                "mismatched_keys": sorted(all_mismatched),
                "semantic_correctness_verified": False,
            },
        )
