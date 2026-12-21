"""Project-scoped RBAC authorization helpers and resource access resolvers.

Role hierarchy: ``owner > admin > member > viewer``.
Non-members receive HTTP 404 (never revealing whether a project UUID exists).
Members with insufficient role receive HTTP 403.
No superuser bypass exists.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenError, NotFoundError
from app.models import (
    Agent,
    EvaluationDefinition,
    EvaluationRun,
    Project,
    ProjectMembership,
    ProjectRole,
    Trace,
    User,
)

ROLE_RANK: dict[ProjectRole, int] = {
    ProjectRole.VIEWER: 1,
    ProjectRole.MEMBER: 2,
    ProjectRole.ADMIN: 3,
    ProjectRole.OWNER: 4,
}


@dataclass(frozen=True, slots=True)
class ProjectAccess:
    """Resolved project membership context for an authenticated user."""

    user: User
    project: Project
    role: ProjectRole
    membership: ProjectMembership


def has_min_role(role: ProjectRole, min_role: ProjectRole) -> bool:
    """Compare roles explicitly using ``ROLE_RANK`` (never lexicographically)."""
    return ROLE_RANK[role] >= ROLE_RANK[min_role]


def require_role(access: ProjectAccess, min_role: ProjectRole) -> ProjectAccess:
    """Ensure resolved project membership satisfies ``min_role`` or raise 403."""
    if not has_min_role(access.role, min_role):
        raise ForbiddenError(f"This action requires project role '{min_role.value}' or higher.")
    return access


def require_owner(access: ProjectAccess) -> ProjectAccess:
    """Require project ``owner`` role."""
    return require_role(access, ProjectRole.OWNER)


def require_admin_or_owner(access: ProjectAccess) -> ProjectAccess:
    """Require project ``admin`` or ``owner`` role."""
    return require_role(access, ProjectRole.ADMIN)


def require_member_or_above(access: ProjectAccess) -> ProjectAccess:
    """Require project ``member``, ``admin``, or ``owner`` role."""
    return require_role(access, ProjectRole.MEMBER)


def require_viewer_or_above(access: ProjectAccess) -> ProjectAccess:
    """Require any valid project membership (``viewer`` or above)."""
    return require_role(access, ProjectRole.VIEWER)


def accessible_project_ids_subquery(user_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    """Return a SELECT subquery of project IDs accessible to ``user_id``."""
    return select(ProjectMembership.project_id).where(ProjectMembership.user_id == user_id)


def get_project_access(
    db: Session,
    user: User,
    project_id: uuid.UUID,
    *,
    min_role: ProjectRole = ProjectRole.VIEWER,
) -> ProjectAccess:
    """Resolve user membership for ``project_id`` and enforce ``min_role``.

    Raises ``NotFoundError`` (404) when the project does not exist OR when the
    user is not a member, preventing cross-project UUID enumeration.
    """
    row = db.execute(
        select(Project, ProjectMembership)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(
            Project.id == project_id,
            ProjectMembership.user_id == user.id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError(f"Project '{project_id}' not found.")

    project, membership = row
    role = ProjectRole(membership.role)
    access = ProjectAccess(user=user, project=project, role=role, membership=membership)
    return require_role(access, min_role)


def require_agent_access(
    db: Session,
    user: User,
    agent_id: uuid.UUID,
    *,
    min_role: ProjectRole = ProjectRole.VIEWER,
) -> tuple[Agent, ProjectAccess]:
    """Resolve an agent and enforce membership/role on its owning project."""
    row = db.execute(
        select(Agent, Project, ProjectMembership)
        .join(Project, Agent.project_id == Project.id)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(
            Agent.id == agent_id,
            ProjectMembership.user_id == user.id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")

    agent, project, membership = row
    access = ProjectAccess(
        user=user,
        project=project,
        role=ProjectRole(membership.role),
        membership=membership,
    )
    require_role(access, min_role)
    return agent, access


def require_trace_access(
    db: Session,
    user: User,
    trace_id: uuid.UUID,
    *,
    min_role: ProjectRole = ProjectRole.VIEWER,
) -> tuple[Trace, ProjectAccess]:
    """Resolve a trace and enforce membership/role on its owning project."""
    row = db.execute(
        select(Trace, Project, ProjectMembership)
        .join(Agent, Trace.agent_id == Agent.id)
        .join(Project, Agent.project_id == Project.id)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(
            Trace.id == trace_id,
            ProjectMembership.user_id == user.id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError(f"Trace '{trace_id}' not found.")

    trace, project, membership = row
    access = ProjectAccess(
        user=user,
        project=project,
        role=ProjectRole(membership.role),
        membership=membership,
    )
    require_role(access, min_role)
    return trace, access


def require_evaluation_definition_access(
    db: Session,
    user: User,
    definition_id: uuid.UUID,
    *,
    min_role: ProjectRole = ProjectRole.VIEWER,
) -> tuple[EvaluationDefinition, ProjectAccess]:
    """Resolve an evaluation definition and enforce membership/role on its project."""
    row = db.execute(
        select(EvaluationDefinition, Project, ProjectMembership)
        .join(Project, EvaluationDefinition.project_id == Project.id)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(
            EvaluationDefinition.id == definition_id,
            ProjectMembership.user_id == user.id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError(f"Evaluation definition '{definition_id}' not found.")

    definition, project, membership = row
    access = ProjectAccess(
        user=user,
        project=project,
        role=ProjectRole(membership.role),
        membership=membership,
    )
    require_role(access, min_role)
    return definition, access


def require_evaluation_run_access(
    db: Session,
    user: User,
    evaluation_run_id: uuid.UUID,
    *,
    min_role: ProjectRole = ProjectRole.VIEWER,
) -> tuple[EvaluationRun, ProjectAccess]:
    """Resolve an evaluation run and enforce membership/role on its owning project."""
    row = db.execute(
        select(EvaluationRun, Project, ProjectMembership)
        .join(Trace, EvaluationRun.trace_id == Trace.id)
        .join(Agent, Trace.agent_id == Agent.id)
        .join(Project, Agent.project_id == Project.id)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(
            EvaluationRun.id == evaluation_run_id,
            ProjectMembership.user_id == user.id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError(f"Evaluation run '{evaluation_run_id}' not found.")

    run, project, membership = row
    access = ProjectAccess(
        user=user,
        project=project,
        role=ProjectRole(membership.role),
        membership=membership,
    )
    require_role(access, min_role)
    return run, access
