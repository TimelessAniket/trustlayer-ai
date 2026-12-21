from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.membership import ProjectRole


class ProjectMemberAddRequest(BaseModel):
    """Request payload for adding an existing registered user to a project."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    role: ProjectRole = ProjectRole.VIEWER


class ProjectMemberRoleUpdateRequest(BaseModel):
    """Request payload for updating a project member's RBAC role."""

    model_config = ConfigDict(extra="forbid")

    role: ProjectRole


class ProjectMemberResponse(BaseModel):
    """Safe representation of a project membership with basic member identity."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str | None
    role: ProjectRole
    invited_by_user_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
