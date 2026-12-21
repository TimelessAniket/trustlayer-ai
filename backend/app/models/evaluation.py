from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.agent import Agent
    from app.models.project import Project
    from app.models.trace import Trace


class EvaluationRunStatus(StrEnum):
    """Execution lifecycle status for an evaluation run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class EvaluationResultStatus(StrEnum):
    """Outcome status for an individual evaluation criterion result."""

    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    SKIPPED = "skipped"
    ERROR = "error"


def _default_result_status(context: Any) -> str:
    """Derive compatible default status when legacy callers supply ``passed`` only."""
    params = context.get_current_parameters()
    passed = params.get("passed")
    if passed is True:
        return EvaluationResultStatus.PASSED.value
    if passed is False:
        return EvaluationResultStatus.FAILED.value
    return EvaluationResultStatus.SKIPPED.value


class EvaluationDefinition(Base):
    """Project-scoped, versioned reusable evaluation definition."""

    __tablename__ = "evaluation_definitions"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_empty"),
        CheckConstraint("length(trim(version)) > 0", name="version_not_empty"),
        UniqueConstraint(
            "project_id",
            "name",
            "version",
            name="uq_evaluation_definitions_project_name_version",
        ),
        ForeignKeyConstraint(
            ["agent_id", "project_id"],
            ["agents.id", "agents.project_id"],
            name="fk_evaluation_definitions_agent_id_project_id_agents",
            ondelete="CASCADE",
        ),
        Index(
            "ix_evaluation_definitions_project_id_is_active",
            "project_id",
            "is_active",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    project: Mapped[Project] = relationship("Project")
    agent: Mapped[Agent | None] = relationship("Agent", overlaps="project")
    evaluation_runs: Mapped[list[EvaluationRun]] = relationship(
        "EvaluationRun",
        back_populates="definition",
        passive_deletes=True,
    )


class EvaluationRun(Base):
    """Evaluation execution over a trace.

    ``overall_score`` uses a normalized ``0.0`` to ``1.0`` scale.
    """

    __tablename__ = "evaluation_runs"
    __table_args__ = (
        CheckConstraint(
            "length(trim(evaluator_version)) > 0",
            name="evaluator_version_not_empty",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 1)",
            name="overall_score_range",
        ),
        CheckConstraint(
            "completed_at IS NULL OR started_at IS NULL OR completed_at >= started_at",
            name="completed_at_gte_started_at",
        ),
        Index("ix_evaluation_runs_trace_id_created_at", "trace_id", "created_at"),
        Index(
            "uq_evaluation_runs_trace_id_idempotency_key",
            "trace_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    trace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("traces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    definition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evaluation_definitions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    evaluator_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=EvaluationRunStatus.PENDING.value,
        server_default=EvaluationRunStatus.PENDING.value,
        index=True,
    )
    overall_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    definition_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    category_scores: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    trace: Mapped[Trace] = relationship("Trace", back_populates="evaluation_runs")
    definition: Mapped[EvaluationDefinition | None] = relationship(
        "EvaluationDefinition",
        back_populates="evaluation_runs",
    )
    results: Mapped[list[EvaluationResult]] = relationship(
        "EvaluationResult",
        back_populates="evaluation_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class EvaluationResult(Base):
    """Per-metric result produced during an evaluation run.

    ``score`` and ``confidence`` use normalized ``0.0`` to ``1.0`` scales.
    ``score`` and ``passed`` are nullable so skipped, errored, and warning
    criteria are never forced to carry fabricated numeric scores.
    Note: ``metadata_`` maps to the PostgreSQL ``metadata`` JSONB column because
    ``metadata`` is reserved on SQLAlchemy's ``DeclarativeBase``.
    """

    __tablename__ = "evaluation_results"
    __table_args__ = (
        CheckConstraint("length(trim(metric_name)) > 0", name="metric_name_not_empty"),
        CheckConstraint(
            "status IN ('passed', 'failed', 'warning', 'skipped', 'error')",
            name="status_valid",
        ),
        CheckConstraint(
            "score IS NULL OR (score >= 0 AND score <= 1)",
            name="score_range",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
        CheckConstraint(
            "(status = 'passed' AND score IS NOT NULL AND passed IS TRUE) OR "
            "(status = 'failed' AND score IS NOT NULL AND passed IS FALSE) OR "
            "(status = 'warning' AND passed IS NULL) OR "
            "(status = 'skipped' AND score IS NULL AND passed IS NULL) OR "
            "(status = 'error' AND score IS NULL AND passed IS NULL)",
            name="status_score_passed_consistent",
        ),
        UniqueConstraint(
            "evaluation_run_id",
            "metric_name",
            name="uq_evaluation_results_run_id_metric_name",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    evaluation_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evaluation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    metric_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=_default_result_status,
        index=True,
    )
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True, index=True)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    evaluation_run: Mapped[EvaluationRun] = relationship(
        "EvaluationRun",
        back_populates="results",
    )