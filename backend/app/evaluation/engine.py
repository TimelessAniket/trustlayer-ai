"""Synchronous evaluation orchestration engine with atomic persistence."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.evaluation.base import BaseEvaluator
from app.evaluation.definitions import (
    CriterionConfig,
    EvaluationDefinitionCreate,
    EvaluationDefinitionSnapshot,
)
from app.evaluation.evidence import TraceEvidence
from app.evaluation.evidence_loader import load_trace_evidence
from app.evaluation.registry import EvaluatorRegistry, UnknownEvaluatorError
from app.evaluation.scoring import aggregate_results
from app.evaluation.types import (
    CriterionResult,
    EvaluationStatus,
    EvaluationSummary,
)
from app.models.evaluation import (
    EvaluationDefinition,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
)

ENGINE_VERSION = "0.1.0"
MAX_IDEMPOTENCY_KEY_LENGTH = 255


@dataclass(frozen=True, slots=True)
class EvaluationExecutionOutcome:
    """Returned summary after an evaluation run has been persisted."""

    run_id: uuid.UUID
    trace_id: uuid.UUID
    definition_id: uuid.UUID | None
    evaluator_version: str
    status: str
    summary: EvaluationSummary
    results: tuple[CriterionResult, ...]
    error_message: str | None
    idempotency_key: str | None


def _normalize_idempotency_key(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationAppError("idempotency_key must be a string.")
    cleaned = value.strip()
    if not cleaned:
        raise ValidationAppError("idempotency_key must not be empty or whitespace.")
    if len(cleaned) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise ValidationAppError(
            f"idempotency_key must be at most {MAX_IDEMPOTENCY_KEY_LENGTH} characters."
        )
    return cleaned


def _build_error_result(
    criterion: CriterionConfig,
    evaluator: BaseEvaluator,
    explanation: str,
    *,
    error_type: str,
) -> CriterionResult:
    return CriterionResult(
        metric_name=criterion.metric_name,
        category=criterion.category,
        status=EvaluationStatus.ERROR,
        score=None,
        passed=None,
        confidence=None,
        explanation=explanation,
        metadata={
            "evaluator_type": criterion.type,
            "evaluator_version": evaluator.version,
            "error_type": error_type,
        },
    )


def _validate_criterion_output(
    raw: Any,
    criterion: CriterionConfig,
    evaluator: BaseEvaluator,
) -> CriterionResult:
    if not isinstance(raw, CriterionResult):
        return _build_error_result(
            criterion,
            evaluator,
            "Evaluator returned invalid result type.",
            error_type="InvalidResultType",
        )

    if raw.metric_name != criterion.metric_name:
        return _build_error_result(
            criterion,
            evaluator,
            "Evaluator returned mismatched metric_name.",
            error_type="MetricNameMismatch",
        )

    if raw.category is not criterion.category:
        return _build_error_result(
            criterion,
            evaluator,
            "Evaluator returned mismatched category.",
            error_type="CategoryMismatch",
        )

    try:
        validated = CriterionResult.model_validate(raw.model_dump())
    except ValidationError:
        return _build_error_result(
            criterion,
            evaluator,
            "Evaluator returned result failing validation constraints.",
            error_type="ResultValidationError",
        )

    enriched_meta = dict(validated.metadata)
    enriched_meta["evaluator_type"] = criterion.type
    enriched_meta["evaluator_version"] = evaluator.version
    return validated.model_copy(update={"metadata": enriched_meta})


class EvaluationEngine:
    """Orchestrates evidence loading, evaluator execution, scoring, and persistence."""

    def __init__(
        self,
        registry: EvaluatorRegistry,
        *,
        engine_version: str = ENGINE_VERSION,
        include_warnings: bool = True,
    ) -> None:
        if not isinstance(registry, EvaluatorRegistry):
            raise TypeError("registry must be an EvaluatorRegistry instance.")
        if not isinstance(engine_version, str) or not engine_version.strip():
            raise ValueError("engine_version must be a non-empty string.")
        self._registry = registry
        self._engine_version = engine_version.strip()
        self._include_warnings = bool(include_warnings)

    def _resolve_definition(
        self,
        db: Session,
        evidence: TraceEvidence,
        *,
        definition_id: uuid.UUID | None,
        definition: EvaluationDefinitionCreate | None,
    ) -> tuple[uuid.UUID | None, EvaluationDefinitionSnapshot]:
        if (definition_id is None) == (definition is None):
            raise ValidationAppError(
                "Provide exactly one of 'definition_id' or 'definition'."
            )

        if definition_id is not None:
            record = db.get(EvaluationDefinition, definition_id)
            if record is None:
                raise NotFoundError(f"Evaluation definition '{definition_id}' not found.")
            if record.project_id != evidence.project_id:
                raise ValidationAppError(
                    f"Evaluation definition '{definition_id}' does not belong to "
                    f"project '{evidence.project_id}'."
                )
            if record.agent_id is not None and record.agent_id != evidence.agent_id:
                raise ValidationAppError(
                    f"Evaluation definition '{definition_id}' is scoped to agent "
                    f"'{record.agent_id}', not '{evidence.agent_id}'."
                )
            if not record.is_active:
                raise ValidationAppError(
                    f"Evaluation definition '{definition_id}' is inactive and cannot be executed."
                )
            if not record.criteria:
                raise ValidationAppError(
                    f"Evaluation definition '{definition_id}' contains no criteria."
                )
            try:
                parsed_criteria = tuple(
                    CriterionConfig.model_validate(item) for item in record.criteria
                )
                snapshot = EvaluationDefinitionSnapshot(
                    definition_id=record.id,
                    project_id=record.project_id,
                    agent_id=record.agent_id,
                    name=record.name,
                    version=record.version,
                    criteria=parsed_criteria,
                )
            except ValidationError as exc:
                raise ValidationAppError(
                    f"Evaluation definition '{definition_id}' contains invalid criteria."
                ) from exc
            return record.id, snapshot

        assert definition is not None
        if definition.project_id != evidence.project_id:
            raise ValidationAppError(
                f"Evaluation definition project '{definition.project_id}' does not match "
                f"trace project '{evidence.project_id}'."
            )
        if definition.agent_id is not None and definition.agent_id != evidence.agent_id:
            raise ValidationAppError(
                f"Evaluation definition agent '{definition.agent_id}' does not match "
                f"trace agent '{evidence.agent_id}'."
            )
        if not definition.criteria:
            raise ValidationAppError("Evaluation definition contains no criteria.")

        snapshot = EvaluationDefinitionSnapshot(
            definition_id=None,
            project_id=definition.project_id,
            agent_id=definition.agent_id,
            name=definition.name,
            version=definition.version,
            criteria=tuple(definition.criteria),
        )
        return None, snapshot

    def evaluate_trace(
        self,
        db: Session,
        trace_id: uuid.UUID,
        *,
        definition_id: uuid.UUID | None = None,
        definition: EvaluationDefinitionCreate | None = None,
        idempotency_key: str | None = None,
        commit: bool = True,
    ) -> EvaluationExecutionOutcome:
        """Evaluate one persisted trace synchronously and persist results atomically.

        When ``commit=True`` (default), this method owns the session transaction
        (commits on success, rolls back on failure). Set ``commit=False`` when
        a caller manages an outer transaction; results are flushed without commit.

        Note on idempotency semantics: direct engine calls check definition
        ``is_active`` first and raise ``ConflictError`` on duplicate
        ``(trace_id, idempotency_key)``. The REST API layer
        (``evaluation_service.run_evaluation``) performs exact-replay lookup
        first and returns HTTP 200 for identical ``(trace_id, definition_id,
        idempotency_key)`` requests even after definition deactivation.
        """
        clean_key = _normalize_idempotency_key(idempotency_key)
        evidence = load_trace_evidence(db, trace_id)
        resolved_def_id, snapshot = self._resolve_definition(
            db,
            evidence,
            definition_id=definition_id,
            definition=definition,
        )

        if clean_key is not None:
            existing_id = db.scalar(
                select(EvaluationRun.id).where(
                    EvaluationRun.trace_id == trace_id,
                    EvaluationRun.idempotency_key == clean_key,
                )
            )
            if existing_id is not None:
                raise ConflictError(
                    f"Evaluation run with idempotency_key '{clean_key}' "
                    f"already exists for trace '{trace_id}'."
                )

        # Resolve all evaluators before executing or persisting anything.
        resolved_pairs: list[tuple[CriterionConfig, BaseEvaluator]] = []
        evaluator_versions: dict[str, dict[str, str]] = {}
        for criterion in snapshot.criteria:
            try:
                evaluator = self._registry.get(criterion.type)
            except UnknownEvaluatorError as exc:
                raise ValidationAppError(
                    f"Evaluator type '{criterion.type}' is not registered."
                ) from exc
            if (
                not getattr(evaluator, "allows_any_category", False)
                and criterion.category is not evaluator.category
            ):
                raise ValidationAppError(
                    f"Criterion '{criterion.metric_name}' uses category "
                    f"'{criterion.category.value}', but evaluator '{criterion.type}' "
                    f"requires category '{evaluator.category.value}'."
                )
            resolved_pairs.append((criterion, evaluator))
            evaluator_versions[criterion.metric_name] = {
                "type": criterion.type,
                "version": evaluator.version,
            }

        started_at = datetime.now(UTC)
        results: list[CriterionResult] = []
        for criterion, evaluator in resolved_pairs:
            try:
                raw_result = evaluator.evaluate(evidence, criterion)
            except Exception as exc:
                results.append(
                    _build_error_result(
                        criterion,
                        evaluator,
                        f"Evaluator execution failed ({type(exc).__name__}).",
                        error_type=type(exc).__name__,
                    )
                )
                continue
            results.append(_validate_criterion_output(raw_result, criterion, evaluator))

        weights = {criterion.metric_name: criterion.weight for criterion in snapshot.criteria}
        summary = aggregate_results(
            results,
            weights=weights,
            include_warnings=self._include_warnings,
        )
        completed_at = datetime.now(UTC)
        if completed_at < started_at:
            completed_at = started_at

        snapshot_payload = snapshot.to_json_dict()
        snapshot_payload["evaluator_versions"] = evaluator_versions
        snapshot_payload["include_warnings"] = self._include_warnings
        category_scores_payload = summary.model_dump(mode="json")["category_scores"]

        run = EvaluationRun(
            trace_id=trace_id,
            definition_id=resolved_def_id,
            evaluator_version=self._engine_version,
            status=EvaluationRunStatus.COMPLETED.value,
            overall_score=summary.overall_score,
            definition_snapshot=snapshot_payload,
            category_scores=category_scores_payload,
            error_message=None,
            idempotency_key=clean_key,
            started_at=started_at,
            completed_at=completed_at,
        )
        result_rows = [
            EvaluationResult(
                evaluation_run=run,
                metric_name=r.metric_name,
                status=r.status.value,
                category=r.category.value,
                score=r.score,
                passed=r.passed,
                confidence=r.confidence,
                explanation=r.explanation,
                metadata_=r.metadata,
            )
            for r in results
        ]

        try:
            db.add(run)
            db.flush()
            db.add_all(result_rows)
            if commit:
                db.commit()
                db.refresh(run)
            else:
                db.flush()
        except IntegrityError as exc:
            if commit:
                db.rollback()
            if clean_key is not None and "uq_evaluation_runs_trace_id_idempotency_key" in str(
                exc.orig
            ):
                raise ConflictError(
                    f"Evaluation run with idempotency_key '{clean_key}' "
                    f"already exists for trace '{trace_id}'."
                ) from None
            raise
        except Exception:
            if commit:
                db.rollback()
            raise

        return EvaluationExecutionOutcome(
            run_id=run.id,
            trace_id=run.trace_id,
            definition_id=run.definition_id,
            evaluator_version=run.evaluator_version,
            status=run.status,
            summary=summary,
            results=tuple(results),
            error_message=run.error_message,
            idempotency_key=run.idempotency_key,
        )
