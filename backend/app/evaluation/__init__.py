"""Foundational types, registry, evidence loader, scoring, and engine for evaluations."""

from app.evaluation.base import BaseEvaluator
from app.evaluation.definitions import (
    CriterionConfig,
    EvaluationDefinitionCreate,
    EvaluationDefinitionResponse,
    EvaluationDefinitionSnapshot,
)
from app.evaluation.engine import (
    ENGINE_VERSION,
    EvaluationEngine,
    EvaluationExecutionOutcome,
)
from app.evaluation.evaluators import (
    AllowedToolUsageEvaluator,
    ExecutionCompletenessEvaluator,
    ExpectedOutputMatchEvaluator,
    ExpectedValueComparisonEvaluator,
    LLMJudgeEvaluator,
    ProhibitedToolUsageEvaluator,
    PromptInjectionIndicatorEvaluator,
    RequiredPhrasesEvaluator,
    RequiredToolUsageEvaluator,
    SensitiveDataExposureEvaluator,
    ToolArgumentValidationEvaluator,
    ToolExecutionSuccessRateEvaluator,
    ToolSecurityPolicyEvaluator,
    TraceExecutionSuccessEvaluator,
    build_default_registry,
    register_llm_judge_evaluator,
    register_security_evaluators,
    register_task_and_correctness_evaluators,
    register_tool_accuracy_evaluators,
)
from app.evaluation.evidence import (
    LLMCallEvidence,
    SpanEvidence,
    ToolCallEvidence,
    TraceEvidence,
)
from app.evaluation.evidence_loader import load_trace_evidence
from app.evaluation.registry import (
    EvaluatorAlreadyRegisteredError,
    EvaluatorRegistry,
    EvaluatorRegistryError,
    UnknownEvaluatorError,
)
from app.evaluation.scoring import aggregate_results, round_score
from app.evaluation.types import (
    CategorySummary,
    CriterionResult,
    EvaluationCategory,
    EvaluationStatus,
    EvaluationSummary,
    RequiredEvidence,
)

__all__ = [
    "AllowedToolUsageEvaluator",
    "BaseEvaluator",
    "CategorySummary",
    "CriterionConfig",
    "CriterionResult",
    "ENGINE_VERSION",
    "EvaluationCategory",
    "EvaluationDefinitionCreate",
    "EvaluationDefinitionResponse",
    "EvaluationDefinitionSnapshot",
    "EvaluationEngine",
    "EvaluationExecutionOutcome",
    "EvaluationStatus",
    "EvaluationSummary",
    "EvaluatorAlreadyRegisteredError",
    "EvaluatorRegistry",
    "EvaluatorRegistryError",
    "ExpectedOutputMatchEvaluator",
    "ExpectedValueComparisonEvaluator",
    "ExecutionCompletenessEvaluator",
    "LLMCallEvidence",
    "LLMJudgeEvaluator",
    "ProhibitedToolUsageEvaluator",
    "PromptInjectionIndicatorEvaluator",
    "RequiredEvidence",
    "RequiredPhrasesEvaluator",
    "RequiredToolUsageEvaluator",
    "SensitiveDataExposureEvaluator",
    "SpanEvidence",
    "ToolArgumentValidationEvaluator",
    "ToolCallEvidence",
    "ToolExecutionSuccessRateEvaluator",
    "ToolSecurityPolicyEvaluator",
    "TraceEvidence",
    "TraceExecutionSuccessEvaluator",
    "UnknownEvaluatorError",
    "aggregate_results",
    "build_default_registry",
    "load_trace_evidence",
    "register_llm_judge_evaluator",
    "register_security_evaluators",
    "register_task_and_correctness_evaluators",
    "register_tool_accuracy_evaluators",
    "round_score",
]
