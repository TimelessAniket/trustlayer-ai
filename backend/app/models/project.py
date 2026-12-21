from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.agent import Agent
    from app.models.api_key import AgentAPIKey
    from app.models.membership import ProjectMembership


class Project(Base):
    """Top-level workspace grouping agents for evaluation and governance."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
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

    agents: Mapped[list[Agent]] = relationship(
        "Agent",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    memberships: Mapped[list[ProjectMembership]] = relationship(
        "ProjectMembership",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    api_keys: Mapped[list[AgentAPIKey]] = relationship(
        "AgentAPIKey",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="agent,api_keys",
    )
