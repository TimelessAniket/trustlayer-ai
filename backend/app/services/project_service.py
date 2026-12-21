import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.membership import ProjectMembership, ProjectRole
from app.models.project import Project
from app.models.user import User
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services.authorization_service import accessible_project_ids_subquery


def create_project(
    db: Session,
    payload: ProjectCreate,
    *,
    owner_user: User | None = None,
) -> Project:
    """Create a project and (when ``owner_user`` is provided) its owner membership atomically."""
    project = Project(
        name=payload.name,
        description=payload.description,
    )
    db.add(project)
    if owner_user is not None:
        db.flush()
        db.add(
            ProjectMembership(
                project_id=project.id,
                user_id=owner_user.id,
                role=ProjectRole.OWNER.value,
                invited_by_user_id=owner_user.id,
            )
        )
    db.commit()
    db.refresh(project)
    return project


def list_projects(
    db: Session,
    *,
    limit: int,
    offset: int,
    user_id: uuid.UUID | None = None,
) -> tuple[list[Project], int]:
    """Return a paginated list of projects ordered newest first."""
    conditions = []
    if user_id is not None:
        conditions.append(Project.id.in_(accessible_project_ids_subquery(user_id)))

    count_stmt = select(func.count(Project.id))
    stmt = (
        select(Project)
        .order_by(Project.created_at.desc(), Project.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        stmt = stmt.where(*conditions)

    total = db.scalar(count_stmt) or 0
    items = list(db.scalars(stmt).all())
    return items, total


def list_projects_with_roles(
    db: Session,
    *,
    user_id: uuid.UUID,
    limit: int,
    offset: int,
) -> tuple[list[tuple[Project, str]], int]:
    """Return paginated projects accessible to ``user_id`` paired with their role."""
    total = (
        db.scalar(
            select(func.count(ProjectMembership.id)).where(
                ProjectMembership.user_id == user_id
            )
        )
        or 0
    )
    rows = db.execute(
        select(Project, ProjectMembership.role)
        .join(ProjectMembership, ProjectMembership.project_id == Project.id)
        .where(ProjectMembership.user_id == user_id)
        .order_by(Project.created_at.desc(), Project.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [(proj, str(role)) for proj, role in rows], total


def get_project(db: Session, project_id: uuid.UUID) -> Project:
    """Retrieve a project by ID or raise NotFoundError."""
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"Project '{project_id}' not found.")
    return project


def update_project(db: Session, project_id: uuid.UUID, payload: ProjectUpdate) -> Project:
    """Partially update an existing project."""
    project = get_project(db, project_id)
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    return project


def delete_project(db: Session, project_id: uuid.UUID) -> None:
    """Delete a project and its cascading descendants."""
    project = get_project(db, project_id)
    db.delete(project)
    db.commit()
