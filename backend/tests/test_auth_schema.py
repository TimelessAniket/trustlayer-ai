"""PostgreSQL integration tests for Phase 5A.3 auth schema, bootstrap, and migration."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Agent,
    AgentAPIKey,
    Project,
    ProjectMembership,
    ProjectRole,
    RefreshToken,
    User,
)
from scripts.bootstrap_owner import assign_project_owners

BACKEND_DIR = Path(__file__).resolve().parents[1]
PREV_REVISION = "4f92a7c1d8b3"
NEW_REVISION = "7c3e91a2b4f0"
VALID_HEX_A = "a" * 64
VALID_HEX_B = "b" * 64
DUMMY_PW_HASH = "$argon2id$v=19$m=65536,t=3,p=4$dummysalt$dummyhashvalue"


@pytest.fixture(scope="module")
def migrated_tmp_engine() -> Generator[object, None, None]:
    """Create an isolated temp PostgreSQL DB migrated to head and drop it afterward."""
    db_name, admin_url, tmp_url = _temp_db_urls("trustlayer_auth_5a3_schema")
    admin_eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    tmp_eng = None
    created = False
    try:
        with admin_eng.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        created = True
        res = _run_alembic(tmp_url, "upgrade", "head")
        assert res.returncode == 0, res.stderr
        tmp_eng = create_engine(tmp_url)
        yield tmp_eng
    finally:
        if tmp_eng is not None:
            tmp_eng.dispose()
        if created:
            with admin_eng.connect() as conn:
                conn.execute(text(f'DROP DATABASE "{db_name}" WITH (FORCE)'))
        admin_eng.dispose()


@pytest.fixture()
def db_session(migrated_tmp_engine: object) -> Generator[Session, None, None]:
    """Isolated session bound to the temporary head-migrated PostgreSQL DB."""
    connection = migrated_tmp_engine.connect()  # type: ignore[attr-defined]
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _make_user(email: str, *, full_name: str | None = "Test User") -> User:
    return User(
        email=email,
        full_name=full_name,
        password_hash=DUMMY_PW_HASH,
        is_active=True,
    )


def _temp_db_urls(prefix: str) -> tuple[str, str, str]:
    parts = urlsplit(get_settings().database_url)
    db_name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    admin_url = urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, parts.fragment))
    tmp_url = urlunsplit((parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment))
    return db_name, admin_url, tmp_url


def _run_alembic(tmp_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = tmp_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *args],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


# ---------------------------------------------------------------------------
# User & ProjectMembership constraints
# ---------------------------------------------------------------------------


def test_user_creation_email_constraints_and_repr_redaction(db_session: Session) -> None:
    email = f"owner-{uuid.uuid4().hex[:8]}@example.com"
    user = _make_user(email)
    db_session.add(user)
    db_session.flush()

    assert user.id is not None
    assert user.is_active is True
    assert user.last_login_at is None
    assert DUMMY_PW_HASH not in repr(user)

    # Duplicate email (even differing case in raw SQL check) is rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(_make_user(email))
        db_session.flush()

    # Unnormalized uppercase email rejected by CHECK constraint.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(_make_user(f"UPPER-{uuid.uuid4().hex[:6]}@EXAMPLE.COM"))
        db_session.flush()


def test_membership_uniqueness_and_role_validation(db_session: Session) -> None:
    project = Project(name="Auth Schema Project")
    user = _make_user(f"member-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add_all([project, user])
    db_session.flush()

    membership = ProjectMembership(
        project_id=project.id,
        user_id=user.id,
        role=ProjectRole.OWNER.value,
    )
    db_session.add(membership)
    db_session.flush()

    # Duplicate (project_id, user_id) rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ProjectMembership(
                project_id=project.id,
                user_id=user.id,
                role=ProjectRole.VIEWER.value,
            )
        )
        db_session.flush()

    # Invalid role rejected by CHECK constraint.
    other_user = _make_user(f"other-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add(other_user)
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ProjectMembership(
                project_id=project.id,
                user_id=other_user.id,
                role="superuser",
            )
        )
        db_session.flush()


# ---------------------------------------------------------------------------
# RefreshToken constraints & relationships
# ---------------------------------------------------------------------------


def test_refresh_token_constraints_and_replacement_chain(db_session: Session) -> None:
    user = _make_user(f"rt-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add(user)
    db_session.flush()

    now = datetime.now(UTC)
    family_id = uuid.uuid4()
    t1 = RefreshToken(
        user_id=user.id,
        family_id=family_id,
        token_hash=VALID_HEX_A,
        expires_at=now + timedelta(days=14),
        created_at=now,
        user_agent="pytest-client/1.0",
    )
    t2 = RefreshToken(
        user_id=user.id,
        family_id=family_id,
        token_hash=VALID_HEX_B,
        expires_at=now + timedelta(days=14),
        created_at=now,
    )
    db_session.add_all([t1, t2])
    db_session.flush()
    t1.replaced_by_id = t2.id
    t1.revoked_at = now
    db_session.flush()

    assert t1.replaced_by is not None and t1.replaced_by.id == t2.id
    assert VALID_HEX_A not in repr(t1)

    # Duplicate token_hash rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            RefreshToken(
                user_id=user.id,
                family_id=family_id,
                token_hash=VALID_HEX_A,
                expires_at=now + timedelta(days=14),
                created_at=now,
            )
        )
        db_session.flush()

    # Non-hex / bad-length hash rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            RefreshToken(
                user_id=user.id,
                family_id=family_id,
                token_hash="not-a-sha256-hex-digest",
                expires_at=now + timedelta(days=14),
                created_at=now,
            )
        )
        db_session.flush()

    # expires_at <= created_at rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            RefreshToken(
                user_id=user.id,
                family_id=family_id,
                token_hash="c" * 64,
                expires_at=now,
                created_at=now,
            )
        )
        db_session.flush()


# ---------------------------------------------------------------------------
# AgentAPIKey composite FK, constraints, and cascade/SET NULL behavior
# ---------------------------------------------------------------------------


def test_agent_api_key_constraints_and_composite_fk(db_session: Session) -> None:
    p1 = Project(name="Project One")
    p2 = Project(name="Project Two")
    user = _make_user(f"keyadmin-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add_all([p1, p2, user])
    db_session.flush()

    a1 = Agent(project_id=p1.id, name="Agent One", framework="custom")
    db_session.add(a1)
    db_session.flush()

    now = datetime.now(UTC)
    key = AgentAPIKey(
        project_id=p1.id,
        agent_id=a1.id,
        name="prod-key",
        key_prefix="tl_live_010203040506",
        key_hash=VALID_HEX_A,
        pepper_version=1,
        created_by_user_id=user.id,
        expires_at=now + timedelta(days=90),
        created_at=now,
    )
    db_session.add(key)
    db_session.flush()
    assert VALID_HEX_A not in repr(key)
    assert key.key_prefix in repr(key)

    # Mismatched (agent_id from p1, project_id from p2) rejected by composite FK.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            AgentAPIKey(
                project_id=p2.id,
                agent_id=a1.id,
                name="cross-project-bad",
                key_prefix="tl_live_abcdefabcdef",
                key_hash=VALID_HEX_B,
                pepper_version=1,
                created_at=now,
            )
        )
        db_session.flush()

    # Non-positive pepper_version rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            AgentAPIKey(
                project_id=p1.id,
                agent_id=a1.id,
                name="bad-pepper",
                key_prefix="tl_live_111111111111",
                key_hash="d" * 64,
                pepper_version=0,
                created_at=now,
            )
        )
        db_session.flush()

    # Bad hash format rejected.
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            AgentAPIKey(
                project_id=p1.id,
                agent_id=a1.id,
                name="bad-hash",
                key_prefix="tl_live_222222222222",
                key_hash="Z" * 64,
                pepper_version=1,
                created_at=now,
            )
        )
        db_session.flush()


def test_cascades_on_agent_and_user_deletion(db_session: Session) -> None:
    project = Project(name="Cascade Auth Project")
    owner = _make_user(f"cascade-owner-{uuid.uuid4().hex[:8]}@example.com")
    member = _make_user(f"cascade-member-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add_all([project, owner, member])
    db_session.flush()

    agent = Agent(project_id=project.id, name="Cascade Agent", framework="custom")
    db_session.add(agent)
    db_session.flush()

    m1 = ProjectMembership(
        project_id=project.id,
        user_id=member.id,
        role=ProjectRole.MEMBER.value,
        invited_by_user_id=owner.id,
    )
    rt = RefreshToken(
        user_id=owner.id,
        family_id=uuid.uuid4(),
        token_hash=VALID_HEX_A,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    key = AgentAPIKey(
        project_id=project.id,
        agent_id=agent.id,
        name="audit-key",
        key_prefix="tl_live_999999999999",
        key_hash=VALID_HEX_B,
        pepper_version=1,
        created_by_user_id=owner.id,
        revoked_by_user_id=owner.id,
    )
    db_session.add_all([m1, rt, key])
    db_session.flush()

    owner_id, key_id, rt_id, m1_id = owner.id, key.id, rt.id, m1.id

    # Deleting user cascades refresh_tokens, nulls audit FKs on memberships & API keys.
    db_session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": owner_id})
    db_session.expire_all()

    assert db_session.get(RefreshToken, rt_id) is None
    reloaded_m1 = db_session.get(ProjectMembership, m1_id)
    assert reloaded_m1 is not None and reloaded_m1.invited_by_user_id is None
    reloaded_key = db_session.get(AgentAPIKey, key_id)
    assert reloaded_key is not None
    assert reloaded_key.created_by_user_id is None
    assert reloaded_key.revoked_by_user_id is None

    # Deleting agent cascades its API keys.
    db_session.execute(text("DELETE FROM agents WHERE id = :aid"), {"aid": agent.id})
    db_session.expire_all()
    assert db_session.get(AgentAPIKey, key_id) is None


# ---------------------------------------------------------------------------
# Bootstrap owner helper (explicit selection + idempotency)
# ---------------------------------------------------------------------------


def test_bootstrap_owner_explicit_selection_and_idempotency(db_session: Session) -> None:
    p_selected = Project(name="Selected Project")
    p_unselected = Project(name="Unselected Project")
    user = _make_user(f"boot-{uuid.uuid4().hex[:8]}@example.com")
    db_session.add_all([p_selected, p_unselected, user])
    db_session.flush()

    # Empty project list rejected.
    with pytest.raises(ValueError, match="At least one"):
        assign_project_owners(db_session, email=user.email, project_ids=[], commit=False)

    # First run assigns only the explicitly selected project.
    r1 = assign_project_owners(
        db_session,
        email=user.email.upper(),
        project_ids=[p_selected.id],
        commit=False,
    )
    assert r1.assigned_project_ids == (p_selected.id,)
    assert r1.skipped_project_ids == ()

    # Unselected project remains unassigned.
    unselected_count = db_session.scalars(
        select(ProjectMembership).where(ProjectMembership.project_id == p_unselected.id)
    ).all()
    assert unselected_count == []

    # Second run is idempotent.
    r2 = assign_project_owners(
        db_session,
        email=user.email,
        project_ids=[p_selected.id],
        commit=False,
    )
    assert r2.assigned_project_ids == ()
    assert r2.skipped_project_ids == (p_selected.id,)

    # Non-owner existing membership requires explicit promote=True.
    m_other = ProjectMembership(
        project_id=p_unselected.id,
        user_id=user.id,
        role=ProjectRole.VIEWER.value,
    )
    db_session.add(m_other)
    db_session.flush()

    with pytest.raises(ValueError, match="promote"):
        assign_project_owners(
            db_session,
            email=user.email,
            project_ids=[p_unselected.id],
            commit=False,
        )

    r3 = assign_project_owners(
        db_session,
        email=user.email,
        project_ids=[p_unselected.id],
        promote=True,
        commit=False,
    )
    assert r3.promoted_project_ids == (p_unselected.id,)


# ---------------------------------------------------------------------------
# Temporary database migration upgrade / downgrade / existing-data preservation
# ---------------------------------------------------------------------------


def test_migration_fresh_upgrade_downgrade_and_existing_data_preservation() -> None:
    db_name, admin_url, tmp_url = _temp_db_urls("trustlayer_auth_5a3")
    admin_eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    tmp_eng = None
    created = False

    try:
        with admin_eng.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        created = True

        # 1. Fresh empty DB upgraded to previous head and seeded with existing project/agent.
        res_prev = _run_alembic(tmp_url, "upgrade", PREV_REVISION)
        assert res_prev.returncode == 0, res_prev.stderr

        tmp_eng = create_engine(tmp_url)
        existing_project_id = uuid.uuid4()
        existing_agent_id = uuid.uuid4()
        with tmp_eng.begin() as conn:
            conn.execute(
                text("INSERT INTO projects (id, name) VALUES (:id, :name)"),
                {"id": existing_project_id, "name": "Legacy Project"},
            )
            conn.execute(
                text(
                    "INSERT INTO agents (id, project_id, name, framework) "
                    "VALUES (:id, :pid, :name, :fw)"
                ),
                {
                    "id": existing_agent_id,
                    "pid": existing_project_id,
                    "name": "Legacy Agent",
                    "fw": "custom",
                },
            )

        # 2. Upgrade to new head — all 4 new tables created, existing rows intact.
        res_up = _run_alembic(tmp_url, "upgrade", "head")
        assert res_up.returncode == 0, res_up.stderr

        tables_after_up = set(inspect(tmp_eng).get_table_names())
        assert {
            "users",
            "project_memberships",
            "refresh_tokens",
            "agent_api_keys",
        }.issubset(tables_after_up)

        with tmp_eng.connect() as conn:
            p_name = conn.scalar(
                text("SELECT name FROM projects WHERE id = :id"),
                {"id": existing_project_id},
            )
            a_name = conn.scalar(
                text("SELECT name FROM agents WHERE id = :id"),
                {"id": existing_agent_id},
            )
        assert p_name == "Legacy Project"
        assert a_name == "Legacy Agent"

        # 3. Downgrade cleanly removes only the 4 new tables; existing rows stay intact.
        res_down = _run_alembic(tmp_url, "downgrade", PREV_REVISION)
        assert res_down.returncode == 0, res_down.stderr

        tables_after_down = set(inspect(tmp_eng).get_table_names())
        assert not (
            {"users", "project_memberships", "refresh_tokens", "agent_api_keys"}
            & tables_after_down
        )
        assert {"projects", "agents", "traces", "evaluation_runs"}.issubset(tables_after_down)

        with tmp_eng.connect() as conn:
            assert (
                conn.scalar(
                    text("SELECT name FROM projects WHERE id = :id"),
                    {"id": existing_project_id},
                )
                == "Legacy Project"
            )

        # 4. Re-upgrade to head succeeds cleanly.
        res_reup = _run_alembic(tmp_url, "upgrade", "head")
        assert res_reup.returncode == 0, res_reup.stderr
        cur = _run_alembic(tmp_url, "current")
        assert NEW_REVISION in cur.stdout
    finally:
        if tmp_eng is not None:
            tmp_eng.dispose()
        if created:
            with admin_eng.connect() as conn:
                conn.execute(text(f'DROP DATABASE "{db_name}" WITH (FORCE)'))
        admin_eng.dispose()
