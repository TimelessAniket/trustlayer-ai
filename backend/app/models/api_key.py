from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.agent import Agent
    from app.models.project import Project
    from app.models.user import User


class AgentAPIKey(Base):
    """Scoped, hashed machine-to-machine credential for agent trace ingestion."""

    __tablename__ = "agent_api_keys"
    __table_args__ = (
        UniqueConstraint("key_hash", name="uq_agent_api_keys_key_hash"),
        ForeignKeyConstraint(
            ["agent_id", "project_id"],
            ["agents.id", "agents.project_id"],
            name="fk_agent_api_keys_agent_id_project_id_agents",
            ondelete="CASCADE",
        ),
        CheckConstraint("length(trim(name)) > 0", name="name_not_empty"),
        CheckConstraint("length(trim(key_prefix)) > 0", name="key_prefix_not_empty"),
        CheckConstraint("length(key_hash) = 64", name="key_hash_len"),
        CheckConstraint("key_hash ~ '^[0-9a-f]{64}$'", name="key_hash_hex"),
        CheckConstraint("pepper_version >= 1", name="pepper_version_positive"),
        CheckConstraint(
            "expires_at IS NULL OR expires_at > created_at",
            name="expires_at_gt_created_at",
        ),
        Index("ix_agent_api_keys_agent_id_revoked_at", "agent_id", "revoked_at"),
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
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pepper_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="api_keys",
        overlaps="agent,api_keys",
    )
    agent: Mapped[Agent] = relationship(
        "Agent",
        back_populates="api_keys",
        overlaps="api_keys,project",
    )
    created_by_user: Mapped[User | None] = relationship(
        "User",
        back_populates="created_api_keys",
        foreign_keys=[created_by_user_id],
    )
    revoked_by_user: Mapped[User | None] = relationship(
        "User",
        back_populates="revoked_api_keys",
        foreign_keys=[revoked_by_user_id],
    )

    def __repr__(self) -> str:
        return (
            f"<AgentAPIKey id={self.id!r} agent_id={self.agent_id!r} "
            f"key_prefix={self.key_prefix!r} revoked={self.revoked_at is not None}>"
        )
