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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.llm_call import LLMCall
    from app.models.tool_call import ToolCall
    from app.models.trace import Trace


class SpanType(StrEnum):
    """Supported execution span categories."""

    AGENT = "agent"
    LLM = "llm"
    TOOL = "tool"
    CHAIN = "chain"
    CUSTOM = "custom"


class SpanStatus(StrEnum):
    """Execution lifecycle status for a span."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Span(Base):
    """Tree node representing a step inside an agent trace.

    Note: ``metadata_`` maps to the PostgreSQL ``metadata`` JSONB column because
    ``metadata`` is reserved on SQLAlchemy's ``DeclarativeBase``.
    """

    __tablename__ = "spans"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_empty"),
        CheckConstraint(
            "span_type IN ('agent', 'llm', 'tool', 'chain', 'custom')",
            name="span_type_valid",
        ),
        CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="latency_ms_non_negative",
        ),
        CheckConstraint(
            "end_time IS NULL OR end_time >= start_time",
            name="end_time_gte_start_time",
        ),
        CheckConstraint(
            "parent_span_id IS NULL OR parent_span_id <> id",
            name="no_self_parent",
        ),
        Index("ix_spans_trace_id_start_time", "trace_id", "start_time"),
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
    parent_span_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("spans.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    span_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SpanStatus.RUNNING.value,
        server_default=SpanStatus.RUNNING.value,
        index=True,
    )
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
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
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    trace: Mapped[Trace] = relationship("Trace", back_populates="spans")
    parent_span: Mapped[Span | None] = relationship(
        "Span",
        remote_side="Span.id",
        back_populates="child_spans",
    )
    child_spans: Mapped[list[Span]] = relationship(
        "Span",
        back_populates="parent_span",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    llm_calls: Mapped[list[LLMCall]] = relationship(
        "LLMCall",
        back_populates="span",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    tool_calls: Mapped[list[ToolCall]] = relationship(
        "ToolCall",
        back_populates="span",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
