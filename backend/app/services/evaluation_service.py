import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError, ValidationAppError
from app.models.evaluation import EvaluationResult, EvaluationRun
from app.schemas.evaluation import (
    EvaluationResultResponse,
    EvaluationRunDetailResponse,
    EvaluationRunSummaryResponse,
)


def _ensure_evaluation_run_exists(db: Session, evaluation_run_id: uuid.UUID) -> None:
    exists_id = db.scalar(select(EvaluationRun.id).where(EvaluationRun.id == evaluation_run_id))
    if exists_id is None:
        raise NotFoundError(f"Evaluation run '{evaluation_run_id}' not found.")


def list_evaluation_runs(
    db: Session,
    *,
    limit: int,
    offset: int,
    trace_id: uuid.UUID | None = None,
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
    if trace_id is not None:
        conditions.append(EvaluationRun.trace_id == trace_id)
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
    if conditions:
        stmt = stmt.where(*conditions)

    rows = db.execute(stmt).all()
    items = [
        EvaluationRunSummaryResponse(
            id=run.id,
            trace_id=run.trace_id,
            evaluator_version=run.evaluator_version,
            status=run.status,
            overall_score=run.overall_score,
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
        evaluator_version=run.evaluator_version,
        status=run.status,
        overall_score=run.overall_score,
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
