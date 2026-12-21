import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.core.exceptions import NotFoundError
from app.models.agent import Agent
from app.schemas.agent import AgentCreate, AgentStatusUpdate, AgentUpdate
from app.services.project_service import get_project


def create_agent(db: Session, project_id: uuid.UUID, payload: AgentCreate) -> Agent:
    """Register a new agent under an existing project."""
    get_project(db, project_id)
    agent = Agent(
        project_id=project_id,
        name=payload.name,
        description=payload.description,
        framework=payload.framework,
        configuration=payload.configuration,
        is_active=payload.is_active,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def list_project_agents(
    db: Session,
    project_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
    framework: str | None = None,
    is_active: bool | None = None,
    search: str | None = None,
) -> tuple[list[Agent], int]:
    """Return a paginated, filtered list of agents for a project.

    Defers loading ``configuration`` JSONB to keep list queries lightweight.
    """
    get_project(db, project_id)

    conditions = [Agent.project_id == project_id]
    if framework is not None:
        conditions.append(Agent.framework == framework.strip().lower())
    if is_active is not None:
        conditions.append(Agent.is_active == is_active)
    if search is not None:
        cleaned = search.strip()
        if cleaned:
            escaped = (
                cleaned.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            conditions.append(Agent.name.ilike(f"%{escaped}%", escape="\\"))

    total = db.scalar(select(func.count(Agent.id)).where(*conditions)) or 0
    stmt = (
        select(Agent)
        .options(defer(Agent.configuration))
        .where(*conditions)
        .order_by(Agent.created_at.desc(), Agent.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return items, total


def get_agent(db: Session, agent_id: uuid.UUID) -> Agent:
    """Retrieve an agent by ID or raise NotFoundError."""
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")
    return agent


def update_agent(db: Session, agent_id: uuid.UUID, payload: AgentUpdate) -> Agent:
    """Partially update mutable fields on an existing agent."""
    agent = get_agent(db, agent_id)
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(agent, field, value)
    db.commit()
    db.refresh(agent)
    return agent


def update_agent_status(
    db: Session,
    agent_id: uuid.UUID,
    payload: AgentStatusUpdate,
) -> Agent:
    """Activate or deactivate an existing agent."""
    agent = get_agent(db, agent_id)
    agent.is_active = payload.is_active
    db.commit()
    db.refresh(agent)
    return agent


def delete_agent(db: Session, agent_id: uuid.UUID) -> None:
    """Delete an agent and its cascading records."""
    agent = get_agent(db, agent_id)
    db.delete(agent)
    db.commit()
