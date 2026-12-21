"""Test helpers for creating isolated users and project memberships."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.models import Project, ProjectMembership, ProjectRole, User

DUMMY_ARGON2_HASH = "$argon2id$v=19$m=65536,t=3,p=4$dummysalt$dummyhashvalue"


def create_test_user(
    session: Session,
    *,
    email: str | None = None,
    full_name: str = "Test Owner",
    is_active: bool = True,
) -> User:
    """Create and flush an isolated test user inside the caller's session."""
    addr = (email or f"test-{uuid.uuid4().hex[:10]}@example.com").strip().lower()
    user = User(
        email=addr,
        full_name=full_name,
        password_hash=DUMMY_ARGON2_HASH,
        is_active=is_active,
    )
    session.add(user)
    session.flush()
    return user


def grant_project_role(
    session: Session,
    project: Project,
    user: User,
    *,
    role: ProjectRole = ProjectRole.OWNER,
) -> ProjectMembership:
    """Create and flush a project membership inside the caller's session."""
    membership = ProjectMembership(
        project_id=project.id,
        user_id=user.id,
        role=role.value,
    )
    session.add(membership)
    session.flush()
    return membership
