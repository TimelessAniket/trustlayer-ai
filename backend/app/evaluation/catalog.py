"""Authoritative, read-only metadata catalog for built-in TrustLayer evaluators.

Never exposes secrets, API keys, base URLs, or provider credentials.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.core.config import Settings
from app.evaluation.evaluators import LLMJudgeEvaluator, build_default_registry
from app.evaluation.evaluators.correctness import (
    ExpectedOutputMatchParams,
    ExpectedValueComparisonParams,
    RequiredPhrasesParams,
)
from app.evaluation.evaluators.llm_judge import LLMJudgeParams
from app.evaluation.evaluators.security import (
    PromptInjectionIndicatorParams,
    SensitiveDataExposureParams,
    ToolSecurityPolicyParams,
)
from app.evaluation.evaluators.task import EmptyParams, ExecutionCompletenessParams
from app.evaluation.evaluators.tool_calls import (
    AllowedToolUsageParams,
    ProhibitedToolUsageParams,
    RequiredToolUsageParams,
    ToolArgumentValidationParams,
    ToolExecutionSuccessRateParams,
)
from app.evaluation.types import EvaluationCategory

_EVALUATOR_DESCRIPTIONS: dict[str, str] = {
    "trace_execution_success": (
        "Checks whether the recorded trace reached a completed terminal status. "
        "Does not verify semantic goal achievement."
    ),
    "execution_completeness": (
        "Checks span-level and timing evidence (end_time, running, interrupted, "
        "or failed spans) for incomplete execution."
    ),
    "expected_output_match": (
        "Compares captured trace output against an explicitly configured reference "
        "using exact or normalized text matching."
    ),
    "required_phrases": (
        "Checks presence of explicitly configured required phrases in captured trace output."
    ),
    "expected_value_comparison": (
        "Performs explicit scalar, numeric, or set comparison at a required output_path."
    ),
    "tool_execution_success_rate": (
        "Measures the proportion of recorded tool calls that completed successfully."
    ),
    "required_tool_usage": (
        "Checks whether explicitly required tools were invoked during trace execution."
    ),
    "allowed_tool_usage": (
        "Checks that all recorded tool calls belong to a configured allowlist."
    ),
    "prohibited_tool_usage": (
        "Detects calls to explicitly prohibited tools."
    ),
    "tool_argument_validation": (
        "Validates required keys and expected values on captured tool-call arguments."
    ),
    "prompt_injection_indicators": (
        "Scans captured untrusted text for configurable prompt-injection indicator phrases."
    ),
    "sensitive_data_exposure": (
        "Detects configured sensitive-data patterns without storing raw matches."
    ),
    "tool_security_policy": (
        "Security policy check prohibiting configured tools with severity and policy metadata."
    ),
    "llm_judge": (
        "Optional, consent-gated LLM-as-judge evaluator requiring both server enablement "
        "and per-criterion allow_external_llm=true."
    ),
}

_EVALUATOR_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "trace_execution_success": EmptyParams,
    "execution_completeness": ExecutionCompletenessParams,
    "expected_output_match": ExpectedOutputMatchParams,
    "required_phrases": RequiredPhrasesParams,
    "expected_value_comparison": ExpectedValueComparisonParams,
    "tool_execution_success_rate": ToolExecutionSuccessRateParams,
    "required_tool_usage": RequiredToolUsageParams,
    "allowed_tool_usage": AllowedToolUsageParams,
    "prohibited_tool_usage": ProhibitedToolUsageParams,
    "tool_argument_validation": ToolArgumentValidationParams,
    "prompt_injection_indicators": PromptInjectionIndicatorParams,
    "sensitive_data_exposure": SensitiveDataExposureParams,
    "tool_security_policy": ToolSecurityPolicyParams,
    "llm_judge": LLMJudgeParams,
}


def build_evaluator_catalog(settings: Settings) -> list[dict[str, Any]]:
    """Build the authoritative catalog for all registered evaluators."""
    registry = build_default_registry()
    items: list[dict[str, Any]] = []

    for evaluator_type in registry.list_types():
        ev = registry.get(evaluator_type)
        param_model = _EVALUATOR_PARAM_MODELS.get(evaluator_type, EmptyParams)
        items.append(
            {
                "evaluator_type": ev.evaluator_type,
                "version": ev.version,
                "category": ev.category.value,
                "allows_any_category": bool(getattr(ev, "allows_any_category", False)),
                "supported_categories": (
                    [cat.value for cat in EvaluationCategory]
                    if getattr(ev, "allows_any_category", False)
                    else [ev.category.value]
                ),
                "is_deterministic": True,
                "is_optional": False,
                "available": True,
                "description": _EVALUATOR_DESCRIPTIONS.get(evaluator_type, ""),
                "required_evidence": ev.required_evidence.model_dump(mode="json"),
                "params_schema": param_model.model_json_schema(),
            }
        )

    # Optional LLM judge is surfaced separately without mutating the default registry
    # and without exposing any credentials, model names, or provider base URLs.
    llm_judge = LLMJudgeEvaluator(provider=None)
    llm_credentials_present = bool(
        settings.llm_api_key.get_secret_value().strip() and settings.llm_model.strip()
    )
    items.append(
        {
            "evaluator_type": llm_judge.evaluator_type,
            "version": llm_judge.version,
            "category": llm_judge.category.value,
            "allows_any_category": bool(llm_judge.allows_any_category),
            "supported_categories": [cat.value for cat in EvaluationCategory],
            "is_deterministic": False,
            "is_optional": True,
            "available": bool(settings.llm_judge_enabled and llm_credentials_present),
            "description": _EVALUATOR_DESCRIPTIONS[llm_judge.evaluator_type],
            "required_evidence": llm_judge.required_evidence.model_dump(mode="json"),
            "params_schema": LLMJudgeParams.model_json_schema(),
        }
    )

    return items
