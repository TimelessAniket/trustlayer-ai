from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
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
    from app.models.api_key import AgentAPIKey
    from app.models.project import Project
    from app.models.trace import Trace


class AgentFramework(StrEnum):
    """Common agent orchestration frameworks."""

    LANGGRAPH = "langgraph"
    CUSTOM = "custom"
    OTHER = "other"


class Agent(Base):
    """Registered AI agent belonging to a project."""

    __tablename__ = "agents"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_empty"),
        CheckConstraint("length(trim(framework)) > 0", name="framework_not_empty"),
        UniqueConstraint("id", "project_id", name="uq_agents_id_project_id"),
        Index("ix_agents_project_id_is_active", "project_id", "is_active"),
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
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    framework: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=AgentFramework.CUSTOM.value,
        server_default=AgentFramework.CUSTOM.value,
        index=True,
    )
    configuration: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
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

    project: Mapped[Project] = relationship("Project", back_populates="agents")
    traces: Mapped[list[Trace]] = relationship(
        "Trace",
        back_populates="agent",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    api_keys: Mapped[list[AgentAPIKey]] = relationship(
        "AgentAPIKey",
        back_populates="agent",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="api_keys,project",
    )
