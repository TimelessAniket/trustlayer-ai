from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.agent import Agent
    from app.models.evaluation import EvaluationRun
    from app.models.span import Span


class TraceStatus(StrEnum):
    """Execution lifecycle status for a trace."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Trace(Base):
    """Single end-to-end execution trace for an AI agent."""

    __tablename__ = "traces"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "total_latency_ms IS NULL OR total_latency_ms >= 0",
            name="total_latency_ms_non_negative",
        ),
        CheckConstraint(
            "end_time IS NULL OR end_time >= start_time",
            name="end_time_gte_start_time",
        ),
        Index("ix_traces_agent_id_start_time", "agent_id", "start_time"),
        Index(
            "uq_traces_agent_id_external_trace_id",
            "agent_id",
            "external_trace_id",
            unique=True,
            postgresql_where=text("external_trace_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    external_trace_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TraceStatus.RUNNING.value,
        server_default=TraceStatus.RUNNING.value,
        index=True,
    )
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    end_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    total_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    agent: Mapped[Agent] = relationship("Agent", back_populates="traces")
    spans: Mapped[list[Span]] = relationship(
        "Span",
        back_populates="trace",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    evaluation_runs: Mapped[list[EvaluationRun]] = relationship(
        "EvaluationRun",
        back_populates="trace",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
