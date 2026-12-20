import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.project import Project
from app.schemas.project import ProjectCreate, ProjectUpdate


def create_project(db: Session, payload: ProjectCreate) -> Project:
    """Create and persist a new project."""
    project = Project(
        name=payload.name,
        description=payload.description,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def list_projects(db: Session, *, limit: int, offset: int) -> tuple[list[Project], int]:
    """Return a paginated list of projects ordered newest first."""
    total = db.scalar(select(func.count(Project.id))) or 0
    stmt = (
        select(Project)
        .order_by(Project.created_at.desc(), Project.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return items, total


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
