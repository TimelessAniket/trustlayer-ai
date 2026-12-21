"""Explicit registration factory for built-in TrustLayer evaluators.

No evaluators are registered via module import side effects; callers construct
a fresh registry explicitly using ``build_default_registry()``.
"""

from app.evaluation.evaluators.correctness import (
    ExpectedOutputMatchEvaluator,
    ExpectedValueComparisonEvaluator,
    RequiredPhrasesEvaluator,
)
from app.evaluation.evaluators.llm_judge import LLMJudgeEvaluator
from app.evaluation.evaluators.security import (
    PromptInjectionIndicatorEvaluator,
    SensitiveDataExposureEvaluator,
    ToolSecurityPolicyEvaluator,
)
from app.evaluation.evaluators.task import (
    ExecutionCompletenessEvaluator,
    TraceExecutionSuccessEvaluator,
)
from app.evaluation.evaluators.tool_calls import (
    AllowedToolUsageEvaluator,
    ProhibitedToolUsageEvaluator,
    RequiredToolUsageEvaluator,
    ToolArgumentValidationEvaluator,
    ToolExecutionSuccessRateEvaluator,
)
from app.evaluation.judge.contract import JudgeProvider
from app.evaluation.registry import EvaluatorRegistry


def register_task_and_correctness_evaluators(
    registry: EvaluatorRegistry,
) -> EvaluatorRegistry:
    """Register Phase 4.4 task-completion and response-correctness evaluators."""
    registry.register(TraceExecutionSuccessEvaluator())
    registry.register(ExecutionCompletenessEvaluator())
    registry.register(ExpectedOutputMatchEvaluator())
    registry.register(RequiredPhrasesEvaluator())
    registry.register(ExpectedValueComparisonEvaluator())
    return registry


def register_tool_accuracy_evaluators(
    registry: EvaluatorRegistry,
) -> EvaluatorRegistry:
    """Register Phase 4.5 tool-accuracy evaluators."""
    registry.register(ToolExecutionSuccessRateEvaluator())
    registry.register(RequiredToolUsageEvaluator())
    registry.register(AllowedToolUsageEvaluator())
    registry.register(ProhibitedToolUsageEvaluator())
    registry.register(ToolArgumentValidationEvaluator())
    return registry


def register_security_evaluators(
    registry: EvaluatorRegistry,
) -> EvaluatorRegistry:
    """Register Phase 4.6 deterministic security evaluators."""
    registry.register(PromptInjectionIndicatorEvaluator())
    registry.register(SensitiveDataExposureEvaluator())
    registry.register(ToolSecurityPolicyEvaluator())
    return registry


def register_llm_judge_evaluator(
    registry: EvaluatorRegistry,
    provider: JudgeProvider,
    *,
    server_enabled: bool = False,
    credentials_configured: bool = False,
) -> EvaluatorRegistry:
    """Explicitly register ``LLMJudgeEvaluator`` with an injected ``JudgeProvider``."""
    registry.register(
        LLMJudgeEvaluator(
            provider=provider,
            server_enabled=server_enabled,
            credentials_configured=credentials_configured,
        )
    )
    return registry


def build_default_registry() -> EvaluatorRegistry:
    """Construct a fresh ``EvaluatorRegistry`` with all 13 deterministic evaluators.

    Intentionally excludes ``LLMJudgeEvaluator``; callers must inject and
    register a provider explicitly via ``register_llm_judge_evaluator()``.
    """
    registry = EvaluatorRegistry()
    register_task_and_correctness_evaluators(registry)
    register_tool_accuracy_evaluators(registry)
    register_security_evaluators(registry)
    return registry


__all__ = [
    "AllowedToolUsageEvaluator",
    "ExecutionCompletenessEvaluator",
    "ExpectedOutputMatchEvaluator",
    "ExpectedValueComparisonEvaluator",
    "LLMJudgeEvaluator",
    "ProhibitedToolUsageEvaluator",
    "PromptInjectionIndicatorEvaluator",
    "RequiredPhrasesEvaluator",
    "RequiredToolUsageEvaluator",
    "SensitiveDataExposureEvaluator",
    "ToolArgumentValidationEvaluator",
    "ToolExecutionSuccessRateEvaluator",
    "ToolSecurityPolicyEvaluator",
    "TraceExecutionSuccessEvaluator",
    "build_default_registry",
    "register_llm_judge_evaluator",
    "register_security_evaluators",
    "register_task_and_correctness_evaluators",
    "register_tool_accuracy_evaluators",
]
