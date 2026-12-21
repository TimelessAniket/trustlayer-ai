"""Safely assign an existing (or explicitly created) user as owner of selected projects.

Never hardcodes credentials, never invents a default password, never assigns
ownership to every project automatically, and is safe to rerun idempotently.

Usage (from backend/):
    python -m scripts.bootstrap_owner \\
        --email owner@example.com \\
        --project-id <UUID> [--project-id <UUID> ...]

Optional user creation (password prompted interactively or read from env var):
    python -m scripts.bootstrap_owner \\
        --email owner@example.com \\
        --project-id <UUID> \\
        --create-user \\
        --password-env TRUSTLAYER_BOOTSTRAP_OWNER_PASSWORD
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models import Project, ProjectMembership, ProjectRole, User


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    """Summary of project owner assignments performed by the bootstrap helper."""

    user_id: uuid.UUID
    assigned_project_ids: tuple[uuid.UUID, ...]
    skipped_project_ids: tuple[uuid.UUID, ...]
    promoted_project_ids: tuple[uuid.UUID, ...]


def normalize_email(email: str) -> str:
    """Normalize an email address to lowercase trimmed form."""
    cleaned = email.strip().lower()
    if not cleaned:
        raise ValueError("Email must not be empty.")
    return cleaned


def assign_project_owners(
    db: Session,
    *,
    email: str,
    project_ids: Sequence[uuid.UUID],
    promote: bool = False,
    commit: bool = True,
) -> BootstrapResult:
    """Assign an existing user as ``owner`` of explicitly selected projects.

    Idempotent when the user is already an owner of a selected project.
    Raises ``ValueError`` if the user or any selected project does not exist,
    if no projects are specified, or if an existing non-owner membership would
    be modified without ``promote=True``.
    """
    if not project_ids:
        raise ValueError("At least one explicit project_id is required.")

    # Deduplicate while preserving input order.
    unique_project_ids = list(dict.fromkeys(project_ids))
    normalized = normalize_email(email)

    user = db.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None:
        raise ValueError(f"User '{normalized}' does not exist.")

    existing_projects = {
        pid
        for pid in db.scalars(select(Project.id).where(Project.id.in_(unique_project_ids))).all()
    }
    missing = [str(pid) for pid in unique_project_ids if pid not in existing_projects]
    if missing:
        raise ValueError(f"Project(s) not found: {', '.join(missing)}")

    assigned: list[uuid.UUID] = []
    skipped: list[uuid.UUID] = []
    promoted: list[uuid.UUID] = []

    for pid in unique_project_ids:
        membership = db.scalar(
            select(ProjectMembership).where(
                ProjectMembership.project_id == pid,
                ProjectMembership.user_id == user.id,
            )
        )
        if membership is None:
            db.add(
                ProjectMembership(
                    project_id=pid,
                    user_id=user.id,
                    role=ProjectRole.OWNER.value,
                )
            )
            assigned.append(pid)
        elif membership.role == ProjectRole.OWNER.value:
            skipped.append(pid)
        elif promote:
            membership.role = ProjectRole.OWNER.value
            promoted.append(pid)
        else:
            raise ValueError(
                f"User '{normalized}' already has role '{membership.role}' on project '{pid}'. "
                "Re-run with --promote to upgrade this membership to owner."
            )

    if commit:
        db.commit()
    else:
        db.flush()

    return BootstrapResult(
        user_id=user.id,
        assigned_project_ids=tuple(assigned),
        skipped_project_ids=tuple(skipped),
        promoted_project_ids=tuple(promoted),
    )


def _parse_project_ids(raw_values: list[str], env_value: str | None) -> list[uuid.UUID]:
    candidates: list[str] = list(raw_values)
    if not candidates and env_value:
        candidates = [item.strip() for item in env_value.split(",") if item.strip()]
    if not candidates:
        raise ValueError(
            "Provide at least one --project-id (or TRUSTLAYER_BOOTSTRAP_PROJECT_IDS)."
        )
    parsed: list[uuid.UUID] = []
    for raw in candidates:
        parsed.append(uuid.UUID(raw.strip()))
    return parsed


def _create_user_if_requested(
    db: Session,
    *,
    email: str,
    full_name: str | None,
    password_env: str | None,
) -> User:
    normalized = normalize_email(email)
    existing = db.scalar(select(User).where(func.lower(User.email) == normalized))
    if existing is not None:
        return existing

    if password_env:
        password = os.environ.get(password_env, "")
        if not password:
            raise ValueError(f"Environment variable '{password_env}' is empty or unset.")
    else:
        password = getpass.getpass(f"Enter password for new owner '{normalized}': ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            raise ValueError("Passwords do not match.")

    user = User(
        email=normalized,
        full_name=full_name.strip() if full_name and full_name.strip() else None,
        password_hash=hash_password(password),
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assign an owner user to explicitly selected existing TrustLayer projects."
    )
    parser.add_argument(
        "--email",
        default=os.environ.get("TRUSTLAYER_BOOTSTRAP_OWNER_EMAIL"),
        help="Email of the user to assign as owner (or TRUSTLAYER_BOOTSTRAP_OWNER_EMAIL).",
    )
    parser.add_argument(
        "--project-id",
        action="append",
        default=[],
        help="Explicit project UUID to assign ownership for (repeatable).",
    )
    parser.add_argument(
        "--create-user",
        action="store_true",
        help="Create the user if absent using --password-env or interactive prompt.",
    )
    parser.add_argument(
        "--full-name",
        default=None,
        help="Optional full name when creating a new user with --create-user.",
    )
    parser.add_argument(
        "--password-env",
        default=None,
        help="Environment variable holding password for --create-user (never hardcoded).",
    )
    parser.add_argument(
        "--promote",
        action="store_true",
        help="Upgrade an existing non-owner membership for this user to owner.",
    )
    args = parser.parse_args(argv)

    if not args.email:
        print("Error: --email (or TRUSTLAYER_BOOTSTRAP_OWNER_EMAIL) is required.", file=sys.stderr)
        return 2

    try:
        project_ids = _parse_project_ids(
            args.project_id,
            os.environ.get("TRUSTLAYER_BOOTSTRAP_PROJECT_IDS"),
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    with get_session_factory()() as db:
        try:
            if args.create_user:
                _create_user_if_requested(
                    db,
                    email=args.email,
                    full_name=args.full_name,
                    password_env=args.password_env,
                )
            result = assign_project_owners(
                db,
                email=args.email,
                project_ids=project_ids,
                promote=args.promote,
                commit=True,
            )
        except Exception as exc:
            db.rollback()
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    print(
        f"Bootstrap complete for user {result.user_id}: "
        f"assigned={len(result.assigned_project_ids)}, "
        f"promoted={len(result.promoted_project_ids)}, "
        f"skipped={len(result.skipped_project_ids)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
