"""Deterministic task completion evaluators using recorded trace evidence.

Important distinction: execution completion (``trace.status == 'completed'``)
indicates only that the run terminated without an unhandled failure. It does
not prove that an agent semantically achieved the user's underlying objective.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from app.evaluation.base import BaseEvaluator
from app.evaluation.definitions import CriterionConfig
from app.evaluation.evidence import TraceEvidence
from app.evaluation.types import (
    CriterionResult,
    EvaluationCategory,
    EvaluationStatus,
    RequiredEvidence,
)

_QUANTIZE_4 = Decimal("0.0001")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANTIZE_4, rounding=ROUND_HALF_UP)


class EmptyParams(BaseModel):
    """Strict empty parameter model rejecting unexpected keys."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ExecutionCompletenessParams(BaseModel):
    """Parameters for ``ExecutionCompletenessEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    require_output: bool = False
    fail_on_failed_span: bool = True


def _has_interrupted_root_span(evidence: TraceEvidence) -> bool:
    return any(
        span.parent_span_id is None and span.metadata.get("interrupted") is True
        for span in evidence.spans
    )


class TraceExecutionSuccessEvaluator(BaseEvaluator):
    """Checks whether the recorded trace reached a completed terminal status.

    Never claims semantic goal achievement from status alone.
    """

    evaluator_type = "trace_execution_success"
    version = "1.0.0"
    category = EvaluationCategory.TASK_COMPLETION
    required_evidence = RequiredEvidence()

    def validate_params(self, params: dict[str, Any]) -> EmptyParams:
        try:
            return EmptyParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        self.validate_params(config.params)
        status = evidence.status
        interrupted = _has_interrupted_root_span(evidence)

        if status == "running":
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "Trace is still in 'running' status; terminal execution outcome is unavailable."
                ),
                metadata={"trace_status": status, "semantic_goal_verified": False},
            )

        if status == "completed":
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.PASSED,
                score=Decimal("1.0000"),
                passed=True,
                confidence=Decimal("1.0000"),
                explanation=(
                    "Trace execution finished with status 'completed'. "
                    "Execution completion alone does not verify semantic goal achievement."
                ),
                metadata={"trace_status": status, "semantic_goal_verified": False},
            )

        if status == "failed":
            detail = (
                "Trace execution ended with status 'failed' due to stream interruption."
                if interrupted
                else "Trace execution ended with status 'failed'."
            )
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.FAILED,
                score=Decimal("0.0000"),
                passed=False,
                confidence=Decimal("1.0000"),
                explanation=detail,
                metadata={
                    "trace_status": status,
                    "interrupted": interrupted,
                    "semantic_goal_verified": False,
                },
            )

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.SKIPPED,
            explanation=f"Unrecognized trace status '{status}'; outcome cannot be evaluated.",
            metadata={"trace_status": status, "semantic_goal_verified": False},
        )


class ExecutionCompletenessEvaluator(BaseEvaluator):
    """Checks span-level and timing evidence for incomplete or failed execution.

    Distinct from ``trace_execution_success``: even a trace whose top-level
    status is ``completed`` may still have missing ``end_time``, unfinished
    ``running`` spans, interrupted spans, or failed child spans.
    """

    evaluator_type = "execution_completeness"
    version = "1.0.0"
    category = EvaluationCategory.TASK_COMPLETION
    required_evidence = RequiredEvidence(spans=True)

    def validate_params(self, params: dict[str, Any]) -> ExecutionCompletenessParams:
        try:
            return ExecutionCompletenessParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)

        if evidence.status == "running":
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation="Trace is still running; execution completeness is unavailable.",
                metadata={"trace_status": evidence.status},
            )

        if not evidence.spans and evidence.end_time is None:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "No spans or trace end_time were recorded; completeness cannot be evaluated."
                ),
                metadata={"span_count": 0, "has_end_time": False},
            )

        if params.require_output and evidence.output_data is None:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.SKIPPED,
                explanation=(
                    "output_data is required by criterion configuration but was not captured."
                ),
                metadata={"require_output": True, "output_available": False},
            )

        total_spans = len(evidence.spans)
        completed_spans = sum(1 for s in evidence.spans if s.status == "completed")
        failed_spans = sum(1 for s in evidence.spans if s.status == "failed")
        running_spans = sum(1 for s in evidence.spans if s.status == "running")
        interrupted_spans = sum(
            1 for s in evidence.spans if s.metadata.get("interrupted") is True
        )
        missing_end_time = evidence.end_time is None

        span_ratio = (
            _quantize(Decimal(completed_spans) / Decimal(total_spans))
            if total_spans > 0
            else (Decimal("0.0000") if missing_end_time else Decimal("1.0000"))
        )

        meta: dict[str, Any] = {
            "trace_status": evidence.status,
            "span_count": total_spans,
            "completed_spans": completed_spans,
            "failed_spans": failed_spans,
            "running_spans": running_spans,
            "interrupted_spans": interrupted_spans,
            "has_end_time": not missing_end_time,
        }

        issues: list[str] = []
        if missing_end_time:
            issues.append("missing trace end_time")
        if interrupted_spans:
            issues.append(f"{interrupted_spans} interrupted span(s)")
        if running_spans:
            issues.append(f"{running_spans} span(s) still running")

        if issues:
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.FAILED,
                score=span_ratio,
                passed=False,
                confidence=Decimal("1.0000"),
                explanation=f"Execution appears incomplete: {', '.join(issues)}.",
                metadata=meta,
            )

        if failed_spans > 0:
            if params.fail_on_failed_span:
                return CriterionResult(
                    metric_name=config.metric_name,
                    category=config.category,
                    status=EvaluationStatus.FAILED,
                    score=span_ratio,
                    passed=False,
                    confidence=Decimal("1.0000"),
                    explanation=(
                        f"Execution recorded {failed_spans} failed span(s) "
                        f"out of {total_spans}."
                    ),
                    metadata=meta,
                )
            return CriterionResult(
                metric_name=config.metric_name,
                category=config.category,
                status=EvaluationStatus.WARNING,
                score=span_ratio,
                passed=None,
                confidence=Decimal("1.0000"),
                explanation=(
                    f"Trace finished with {failed_spans} failed span(s) "
                    f"out of {total_spans} (configured as warning)."
                ),
                metadata=meta,
            )

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED,
            score=Decimal("1.0000"),
            passed=True,
            confidence=Decimal("1.0000"),
            explanation=(
                "Recorded execution metadata is complete (end_time present and no "
                "interrupted, running, or failed spans)."
            ),
            metadata=meta,
        )
