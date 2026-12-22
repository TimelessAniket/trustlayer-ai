import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.evaluation import (
    CriterionConfig,
    EvaluationEngine,
    EvaluatorRegistry,
    LLMJudgeEvaluator,
    UnknownEvaluatorError,
    build_default_registry,
    register_llm_judge_evaluator,
)
from app.evaluation.judge import JudgeProvider
from app.evaluation.judge.providers import create_judge_provider_from_settings
from app.models.agent import Agent
from app.models.evaluation import (
    EvaluationDefinition,
    EvaluationResult,
    EvaluationRun,
)
from app.models.project import Project
from app.models.trace import Trace
from app.schemas.evaluation import (
    EvaluationDefinitionCreateRequest,
    EvaluationDefinitionSummaryResponse,
    EvaluationResultResponse,
    EvaluationRunCreateRequest,
    EvaluationRunDetailResponse,
    EvaluationRunSummaryResponse,
)


def _ensure_project_exists(db: Session, project_id: uuid.UUID) -> None:
    if db.scalar(select(Project.id).where(Project.id == project_id)) is None:
        raise NotFoundError(f"Project '{project_id}' not found.")


def _ensure_evaluation_run_exists(db: Session, evaluation_run_id: uuid.UUID) -> None:
    exists_id = db.scalar(select(EvaluationRun.id).where(EvaluationRun.id == evaluation_run_id))
    if exists_id is None:
        raise NotFoundError(f"Evaluation run '{evaluation_run_id}' not found.")


def _validate_definition_criteria(criteria: list[CriterionConfig]) -> None:
    """Validate criterion types and parameters against built-in evaluators."""
    registry = build_default_registry()
    # Allow llm_judge definitions to be validated structurally without enabling external calls.
    for criterion in criteria:
        if criterion.type == LLMJudgeEvaluator.evaluator_type:
            validator_ev = LLMJudgeEvaluator(provider=None)
        else:
            try:
                validator_ev = registry.get(criterion.type)
            except UnknownEvaluatorError as exc:
                raise ValidationAppError(
                    f"Unknown evaluator type '{criterion.type}'."
                ) from exc
        if (
            not getattr(validator_ev, "allows_any_category", False)
            and criterion.category is not validator_ev.category
        ):
            raise ValidationAppError(
                f"Criterion '{criterion.metric_name}' uses category "
                f"'{criterion.category.value}', but evaluator '{criterion.type}' "
                f"requires category '{validator_ev.category.value}'."
            )
        if hasattr(validator_ev, "validate_params"):
            try:
                validator_ev.validate_params(criterion.params)
            except ValueError as exc:
                raise ValidationAppError(str(exc)) from exc


def build_registry_for_run(
    settings: Settings,
    *,
    includes_llm_judge: bool,
    requires_llm_provider: bool = False,
    injected_provider: JudgeProvider | None = None,
) -> EvaluatorRegistry:
    """Construct one registry per run, registering ``llm_judge`` only when needed.

    Never mutates or adds ``llm_judge`` to ``build_default_registry()``, never
    validates/constructs an external provider when no criterion grants
    ``allow_external_llm=True``, and never falls back silently on invalid config.
    """
    registry = build_default_registry()
    if not includes_llm_judge:
        return registry

    if not requires_llm_provider:
        register_llm_judge_evaluator(
            registry,
            None,  # type: ignore[arg-type]
            server_enabled=settings.llm_judge_enabled,
            credentials_configured=False,
        )
        return registry

    has_creds = bool(
        settings.llm_api_key.get_secret_value().strip() and settings.llm_model.strip()
    )
    if injected_provider is not None:
        register_llm_judge_evaluator(
            registry,
            injected_provider,
            server_enabled=settings.llm_judge_enabled,
            credentials_configured=has_creds,
        )
        return registry

    provider: JudgeProvider | None = None
    if settings.llm_judge_enabled:
        try:
            provider = create_judge_provider_from_settings(settings)
        except ValueError as exc:
            raise ValidationAppError(
                f"Invalid LLM judge provider configuration: {exc}"
            ) from exc

    register_llm_judge_evaluator(
        registry,
        provider,  # type: ignore[arg-type]
        server_enabled=settings.llm_judge_enabled,
        credentials_configured=provider is not None,
    )
    return registry


def create_evaluation_definition(
    db: Session,
    project_id: uuid.UUID,
    payload: EvaluationDefinitionCreateRequest,
) -> EvaluationDefinition:
    """Create a new immutable project-scoped evaluation definition version."""
    _ensure_project_exists(db, project_id)

    if payload.agent_id is not None:
        agent_row = db.execute(
            select(Agent.id, Agent.project_id).where(Agent.id == payload.agent_id)
        ).one_or_none()
        if agent_row is None:
            raise NotFoundError(f"Agent '{payload.agent_id}' not found.")
        if agent_row[1] != project_id:
            raise ValidationAppError(
                f"Agent '{payload.agent_id}' does not belong to project '{project_id}'."
            )

    _validate_definition_criteria(payload.criteria)

    existing_id = db.scalar(
        select(EvaluationDefinition.id).where(
            EvaluationDefinition.project_id == project_id,
            EvaluationDefinition.name == payload.name,
            EvaluationDefinition.version == payload.version,
        )
    )
    if existing_id is not None:
        raise ConflictError(
            f"Evaluation definition '{payload.name}' version '{payload.version}' "
            f"already exists in project '{project_id}'."
        )

    record = EvaluationDefinition(
        project_id=project_id,
        agent_id=payload.agent_id,
        name=payload.name,
        version=payload.version,
        description=payload.description,
        criteria=[c.model_dump(mode="json") for c in payload.criteria],
        is_active=payload.is_active,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except IntegrityError as exc:
        db.rollback()
        if "uq_evaluation_definitions_project_name_version" in str(exc.orig):
            raise ConflictError(
                f"Evaluation definition '{payload.name}' version '{payload.version}' "
                f"already exists in project '{project_id}'."
            ) from None
        raise
    except Exception:
        db.rollback()
        raise
    return record


def list_evaluation_definitions(
    db: Session,
    project_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
    agent_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    name: str | None = None,
) -> tuple[list[EvaluationDefinitionSummaryResponse], int]:
    """Return paginated evaluation definition summaries for a project."""
    _ensure_project_exists(db, project_id)

    conditions = [EvaluationDefinition.project_id == project_id]
    if agent_id is not None:
        agent_exists = db.scalar(
            select(Agent.id).where(Agent.id == agent_id, Agent.project_id == project_id)
        )
        if agent_exists is None:
            raise NotFoundError(f"Agent '{agent_id}' not found.")
        conditions.append(EvaluationDefinition.agent_id == agent_id)
    if is_active is not None:
        conditions.append(EvaluationDefinition.is_active == is_active)
    if name is not None and name.strip():
        conditions.append(EvaluationDefinition.name == name.strip())

    total = db.scalar(select(func.count(EvaluationDefinition.id)).where(*conditions)) or 0
    stmt = (
        select(EvaluationDefinition)
        .where(*conditions)
        .order_by(EvaluationDefinition.created_at.desc(), EvaluationDefinition.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = list(db.scalars(stmt).all())
    items = [
        EvaluationDefinitionSummaryResponse(
            id=row.id,
            project_id=row.project_id,
            agent_id=row.agent_id,
            name=row.name,
            version=row.version,
            description=row.description,
            is_active=row.is_active,
            criterion_count=len(row.criteria) if isinstance(row.criteria, list) else 0,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
    ]
    return items, total


def get_evaluation_definition(
    db: Session,
    definition_id: uuid.UUID,
) -> EvaluationDefinition:
    """Retrieve a single evaluation definition by ID."""
    record = db.get(EvaluationDefinition, definition_id)
    if record is None:
        raise NotFoundError(f"Evaluation definition '{definition_id}' not found.")
    return record


def update_evaluation_definition_status(
    db: Session,
    definition_id: uuid.UUID,
    *,
    is_active: bool,
) -> EvaluationDefinition:
    """Activate or deactivate an evaluation definition without altering criteria."""
    record = get_evaluation_definition(db, definition_id)
    record.is_active = is_active
    try:
        db.commit()
        db.refresh(record)
    except Exception:
        db.rollback()
        raise
    return record


def run_evaluation(
    db: Session,
    payload: EvaluationRunCreateRequest,
    settings: Settings,
    *,
    injected_judge_provider: JudgeProvider | None = None,
) -> tuple[EvaluationRunDetailResponse, bool]:
    """Execute an active persisted definition against a trace and return ``(detail, replayed)``.

    Exact idempotent replays (same ``trace_id``, ``definition_id``, and
    ``idempotency_key``) return the previously persisted run without checking
    current ``is_active`` status or re-executing evaluators. Reusing the same
    ``idempotency_key`` for a different ``definition_id`` raises ``ConflictError``.
    """
    if payload.idempotency_key is not None:
        existing = db.execute(
            select(EvaluationRun.id, EvaluationRun.definition_id).where(
                EvaluationRun.trace_id == payload.trace_id,
                EvaluationRun.idempotency_key == payload.idempotency_key,
            )
        ).one_or_none()
        if existing is not None:
            existing_id, existing_def_id = existing
            if existing_def_id == payload.definition_id:
                return get_evaluation_run_detail(db, existing_id), True
            raise ConflictError(
                f"Evaluation run with idempotency_key '{payload.idempotency_key}' "
                f"already exists for trace '{payload.trace_id}' with a different definition."
            )

    defn = get_evaluation_definition(db, payload.definition_id)
    if not defn.is_active:
        raise ValidationAppError(
            f"Evaluation definition '{payload.definition_id}' is inactive and cannot be executed."
        )

    raw_criteria = defn.criteria if isinstance(defn.criteria, list) else []
    includes_llm_judge = any(
        isinstance(item, dict) and item.get("type") == LLMJudgeEvaluator.evaluator_type
        for item in raw_criteria
    )
    requires_llm_provider = any(
        isinstance(item, dict)
        and item.get("type") == LLMJudgeEvaluator.evaluator_type
        and isinstance(item.get("params"), dict)
        and item["params"].get("allow_external_llm") is True
        for item in raw_criteria
    )
    registry = build_registry_for_run(
        settings,
        includes_llm_judge=includes_llm_judge,
        requires_llm_provider=requires_llm_provider,
        injected_provider=injected_judge_provider,
    )
    engine = EvaluationEngine(registry)
    try:
        outcome = engine.evaluate_trace(
            db,
            payload.trace_id,
            definition_id=payload.definition_id,
            idempotency_key=payload.idempotency_key,
        )
    except ConflictError:
        if payload.idempotency_key is not None:
            existing = db.execute(
                select(EvaluationRun.id, EvaluationRun.definition_id).where(
                    EvaluationRun.trace_id == payload.trace_id,
                    EvaluationRun.idempotency_key == payload.idempotency_key,
                )
            ).one_or_none()
            if existing is not None and existing[1] == payload.definition_id:
                return get_evaluation_run_detail(db, existing[0]), True
        raise
    return get_evaluation_run_detail(db, outcome.run_id), False


def list_evaluation_runs(
    db: Session,
    *,
    limit: int,
    offset: int,
    user_id: uuid.UUID | None = None,
    trace_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    definition_id: uuid.UUID | None = None,
    status: str | None = None,
    metric_name: str | None = None,
    passed: bool | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    sort_order: Literal["asc", "desc"] = "desc",
) -> tuple[list[EvaluationRunSummaryResponse], int]:
    """Return paginated, filtered evaluation run summaries."""
    if created_from is not None and created_to is not None and created_from > created_to:
        raise ValidationAppError("'created_from' must be less than or equal to 'created_to'.")

    conditions = []
    needs_trace_join = user_id is not None or agent_id is not None or project_id is not None
    needs_agent_join = user_id is not None or project_id is not None

    if user_id is not None:
        from app.services.authorization_service import accessible_project_ids_subquery

        conditions.append(Agent.project_id.in_(accessible_project_ids_subquery(user_id)))
    if trace_id is not None:
        conditions.append(EvaluationRun.trace_id == trace_id)
    if agent_id is not None:
        conditions.append(Trace.agent_id == agent_id)
    if project_id is not None:
        conditions.append(Agent.project_id == project_id)
    if definition_id is not None:
        conditions.append(EvaluationRun.definition_id == definition_id)
    if status is not None:
        conditions.append(EvaluationRun.status == status)
    if created_from is not None:
        conditions.append(EvaluationRun.created_at >= created_from)
    if created_to is not None:
        conditions.append(EvaluationRun.created_at <= created_to)

    cleaned_metric = metric_name.strip() if metric_name is not None else ""
    if cleaned_metric or passed is not None:
        result_conditions = [EvaluationResult.evaluation_run_id == EvaluationRun.id]
        if cleaned_metric:
            result_conditions.append(EvaluationResult.metric_name == cleaned_metric)
        if passed is not None:
            result_conditions.append(EvaluationResult.passed == passed)
        conditions.append(exists(select(EvaluationResult.id).where(*result_conditions)))

    count_stmt = select(func.count(EvaluationRun.id))
    if needs_trace_join:
        count_stmt = count_stmt.join(Trace, EvaluationRun.trace_id == Trace.id)
    if needs_agent_join:
        count_stmt = count_stmt.join(Agent, Trace.agent_id == Agent.id)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
    total = db.scalar(count_stmt) or 0

    result_count_sq = (
        select(func.count(EvaluationResult.id))
        .where(EvaluationResult.evaluation_run_id == EvaluationRun.id)
        .correlate(EvaluationRun)
        .scalar_subquery()
    )
    order_clauses = (
        (EvaluationRun.created_at.asc(), EvaluationRun.id.asc())
        if sort_order == "asc"
        else (EvaluationRun.created_at.desc(), EvaluationRun.id.desc())
    )
    stmt = (
        select(EvaluationRun, result_count_sq)
        .order_by(*order_clauses)
        .limit(limit)
        .offset(offset)
    )
    if needs_trace_join:
        stmt = stmt.join(Trace, EvaluationRun.trace_id == Trace.id)
    if needs_agent_join:
        stmt = stmt.join(Agent, Trace.agent_id == Agent.id)
    if conditions:
        stmt = stmt.where(*conditions)

    rows = db.execute(stmt).all()
    items = [
        EvaluationRunSummaryResponse(
            id=run.id,
            trace_id=run.trace_id,
            definition_id=run.definition_id,
            evaluator_version=run.evaluator_version,
            status=run.status,
            overall_score=run.overall_score,
            error_message=run.error_message,
            idempotency_key=run.idempotency_key,
            started_at=run.started_at,
            completed_at=run.completed_at,
            created_at=run.created_at,
            result_count=result_count or 0,
        )
        for run, result_count in rows
    ]
    return items, total


def get_evaluation_run_detail(
    db: Session,
    evaluation_run_id: uuid.UUID,
) -> EvaluationRunDetailResponse:
    """Retrieve an evaluation run with all associated metric results."""
    stmt = (
        select(EvaluationRun)
        .options(selectinload(EvaluationRun.results))
        .where(EvaluationRun.id == evaluation_run_id)
    )
    run = db.scalar(stmt)
    if run is None:
        raise NotFoundError(f"Evaluation run '{evaluation_run_id}' not found.")

    sorted_results = sorted(
        run.results,
        key=lambda r: (r.created_at, r.metric_name, str(r.id)),
    )
    return EvaluationRunDetailResponse(
        id=run.id,
        trace_id=run.trace_id,
        definition_id=run.definition_id,
        evaluator_version=run.evaluator_version,
        status=run.status,
        overall_score=run.overall_score,
        definition_snapshot=run.definition_snapshot or {},
        category_scores=run.category_scores or {},
        error_message=run.error_message,
        idempotency_key=run.idempotency_key,
        started_at=run.started_at,
        completed_at=run.completed_at,
        created_at=run.created_at,
        results=[EvaluationResultResponse.model_validate(r) for r in sorted_results],
    )


def list_evaluation_results(
    db: Session,
    evaluation_run_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
    metric_name: str | None = None,
    passed: bool | None = None,
    status: str | None = None,
    category: str | None = None,
) -> tuple[list[EvaluationResult], int]:
    """Return paginated, filtered metric results for a single evaluation run."""
    _ensure_evaluation_run_exists(db, evaluation_run_id)

    conditions = [EvaluationResult.evaluation_run_id == evaluation_run_id]
    if metric_name is not None:
        cleaned_metric = metric_name.strip()
        if cleaned_metric:
            conditions.append(EvaluationResult.metric_name == cleaned_metric)
    if passed is not None:
        conditions.append(EvaluationResult.passed == passed)
    if status is not None:
        conditions.append(EvaluationResult.status == status)
    if category is not None:
        conditions.append(EvaluationResult.category == category)

    total = db.scalar(select(func.count(EvaluationResult.id)).where(*conditions)) or 0
    stmt = (
        select(EvaluationResult)
        .where(*conditions)
        .order_by(EvaluationResult.created_at.asc(), EvaluationResult.metric_name.asc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return items, total
