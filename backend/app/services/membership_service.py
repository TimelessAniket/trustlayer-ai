"""Project membership management service with transactional last-owner protection."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models import Project, ProjectMembership, ProjectRole, User
from app.schemas.membership import (
    ProjectMemberAddRequest,
    ProjectMemberResponse,
    ProjectMemberRoleUpdateRequest,
)
from app.services.auth_service import normalize_email
from app.services.authorization_service import ProjectAccess


def _to_response(membership: ProjectMembership, user: User) -> ProjectMemberResponse:
    return ProjectMemberResponse(
        id=membership.id,
        project_id=membership.project_id,
        user_id=membership.user_id,
        email=user.email,
        full_name=user.full_name,
        role=ProjectRole(membership.role),
        invited_by_user_id=membership.invited_by_user_id,
        created_at=membership.created_at,
        updated_at=membership.updated_at,
    )


def _lock_project_row(db: Session, project_id: uuid.UUID) -> None:
    """Serialize concurrent owner mutations for a project via SELECT ... FOR UPDATE."""
    locked = db.scalar(
        select(Project.id).where(Project.id == project_id).with_for_update()
    )
    if locked is None:
        raise NotFoundError(f"Project '{project_id}' not found.")


def _count_project_owners(db: Session, project_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count(ProjectMembership.id)).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.role == ProjectRole.OWNER.value,
            )
        )
        or 0
    )


def list_project_members(
    db: Session,
    access: ProjectAccess,
    *,
    limit: int,
    offset: int,
) -> tuple[list[ProjectMemberResponse], int]:
    """List paginated members for a project accessible to the caller."""
    project_id = access.project.id
    total = (
        db.scalar(
            select(func.count(ProjectMembership.id)).where(
                ProjectMembership.project_id == project_id
            )
        )
        or 0
    )
    rows = db.execute(
        select(ProjectMembership, User)
        .join(User, ProjectMembership.user_id == User.id)
        .where(ProjectMembership.project_id == project_id)
        .order_by(ProjectMembership.created_at.asc(), ProjectMembership.id.asc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [_to_response(m, u) for m, u in rows], total


def add_project_member(
    db: Session,
    access: ProjectAccess,
    payload: ProjectMemberAddRequest,
) -> ProjectMemberResponse:
    """Add an existing registered user to a project (admin or owner).

    Only owners may assign the ``owner`` role. Prevents duplicate memberships.
    """
    if payload.role == ProjectRole.OWNER and access.role != ProjectRole.OWNER:
        raise ForbiddenError("Only project owners can assign the owner role.")

    email = normalize_email(payload.email)
    target_user = db.scalar(select(User).where(func.lower(User.email) == email))
    if target_user is None:
        raise NotFoundError("No registered user matches the provided email.")

    existing = db.scalar(
        select(ProjectMembership.id).where(
            ProjectMembership.project_id == access.project.id,
            ProjectMembership.user_id == target_user.id,
        )
    )
    if existing is not None:
        raise ConflictError("User is already a member of this project.")

    membership = ProjectMembership(
        project_id=access.project.id,
        user_id=target_user.id,
        role=payload.role.value,
        invited_by_user_id=access.user.id,
    )
    db.add(membership)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("User is already a member of this project.") from exc
    db.refresh(membership)
    return _to_response(membership, target_user)


def update_project_member_role(
    db: Session,
    access: ProjectAccess,
    target_user_id: uuid.UUID,
    payload: ProjectMemberRoleUpdateRequest,
) -> ProjectMemberResponse:
    """Change a project member's role (owner only) while preserving at least one owner."""
    project_id = access.project.id
    _lock_project_row(db, project_id)

    row = db.execute(
        select(ProjectMembership, User)
        .join(User, ProjectMembership.user_id == User.id)
        .where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.user_id == target_user_id,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Project member not found.")

    membership, target_user = row
    if (
        membership.role == ProjectRole.OWNER.value
        and payload.role != ProjectRole.OWNER
        and _count_project_owners(db, project_id) <= 1
    ):
        raise ConflictError("Cannot demote the last owner of the project.")

    membership.role = payload.role.value
    db.commit()
    db.refresh(membership)
    return _to_response(membership, target_user)


def remove_project_member(
    db: Session,
    access: ProjectAccess,
    target_user_id: uuid.UUID,
) -> None:
    """Remove a member from a project (owner only) while preserving at least one owner."""
    project_id = access.project.id
    _lock_project_row(db, project_id)

    membership = db.scalar(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.user_id == target_user_id,
        )
    )
    if membership is None:
        raise NotFoundError("Project member not found.")

    if (
        membership.role == ProjectRole.OWNER.value
        and _count_project_owners(db, project_id) <= 1
    ):
        raise ConflictError("Cannot remove the last owner of the project.")

    db.delete(membership)
    db.commit()
