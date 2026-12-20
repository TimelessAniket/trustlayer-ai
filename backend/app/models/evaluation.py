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
    Index,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.trace import Trace


class EvaluationRunStatus(StrEnum):
    """Execution lifecycle status for an evaluation run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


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
    evaluator_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=EvaluationRunStatus.PENDING.value,
        server_default=EvaluationRunStatus.PENDING.value,
        index=True,
    )
    overall_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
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
    results: Mapped[list[EvaluationResult]] = relationship(
        "EvaluationResult",
        back_populates="evaluation_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class EvaluationResult(Base):
    """Per-metric result produced during an evaluation run.

    ``score`` uses a normalized ``0.0`` to ``1.0`` scale.
    Note: ``metadata_`` maps to the PostgreSQL ``metadata`` JSONB column because
    ``metadata`` is reserved on SQLAlchemy's ``DeclarativeBase``.
    """

    __tablename__ = "evaluation_results"
    __table_args__ = (
        CheckConstraint("length(trim(metric_name)) > 0", name="metric_name_not_empty"),
        CheckConstraint("score >= 0 AND score <= 1", name="score_range"),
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
    score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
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
