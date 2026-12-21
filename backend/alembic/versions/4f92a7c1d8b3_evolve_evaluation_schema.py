"""evolve_evaluation_schema

Revision ID: 4f92a7c1d8b3
Revises: 2820de76130e
Create Date: 2026-12-21 00:55:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "4f92a7c1d8b3"
down_revision: str | Sequence[str] | None = "2820de76130e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema with evaluation definitions and run/result extensions."""
    # Support composite FK ensuring optional agent_id belongs to project_id.
    op.create_unique_constraint(
        "uq_agents_id_project_id",
        "agents",
        ["id", "project_id"],
    )

    op.create_table(
        "evaluation_definitions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "criteria",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0",
            name=op.f("ck_evaluation_definitions_name_not_empty"),
        ),
        sa.CheckConstraint(
            "length(trim(version)) > 0",
            name=op.f("ck_evaluation_definitions_version_not_empty"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_evaluation_definitions_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id", "project_id"],
            ["agents.id", "agents.project_id"],
            name="fk_evaluation_definitions_agent_id_project_id_agents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluation_definitions")),
        sa.UniqueConstraint(
            "project_id",
            "name",
            "version",
            name="uq_evaluation_definitions_project_name_version",
        ),
    )
    op.create_index(
        op.f("ix_evaluation_definitions_project_id"),
        "evaluation_definitions",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_definitions_agent_id"),
        "evaluation_definitions",
        ["agent_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_definitions_created_at"),
        "evaluation_definitions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_evaluation_definitions_project_id_is_active",
        "evaluation_definitions",
        ["project_id", "is_active"],
        unique=False,
    )

    # Extend evaluation_runs
    op.add_column("evaluation_runs", sa.Column("definition_id", sa.UUID(), nullable=True))
    op.add_column(
        "evaluation_runs",
        sa.Column(
            "definition_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "evaluation_runs",
        sa.Column(
            "category_scores",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("evaluation_runs", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column(
        "evaluation_runs",
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_evaluation_runs_definition_id_evaluation_definitions"),
        "evaluation_runs",
        "evaluation_definitions",
        ["definition_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_evaluation_runs_definition_id"),
        "evaluation_runs",
        ["definition_id"],
        unique=False,
    )
    op.create_index(
        "uq_evaluation_runs_trace_id_idempotency_key",
        "evaluation_runs",
        ["trace_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # Extend evaluation_results with safe backfill before NOT NULL enforcement
    op.add_column("evaluation_results", sa.Column("status", sa.String(length=32), nullable=True))
    op.add_column(
        "evaluation_results",
        sa.Column("category", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "evaluation_results",
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
    )
    op.execute(
        """
        UPDATE evaluation_results
        SET status = CASE WHEN passed IS TRUE THEN 'passed' ELSE 'failed' END
        WHERE status IS NULL
        """
    )
    op.alter_column("evaluation_results", "status", nullable=False)
    op.alter_column("evaluation_results", "score", nullable=True)
    op.alter_column("evaluation_results", "passed", nullable=True)

    op.drop_constraint(
        op.f("ck_evaluation_results_score_range"),
        "evaluation_results",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_evaluation_results_score_range"),
        "evaluation_results",
        "score IS NULL OR (score >= 0 AND score <= 1)",
    )
    op.create_check_constraint(
        op.f("ck_evaluation_results_status_valid"),
        "evaluation_results",
        "status IN ('passed', 'failed', 'warning', 'skipped', 'error')",
    )
    op.create_check_constraint(
        op.f("ck_evaluation_results_confidence_range"),
        "evaluation_results",
        "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
    )
    op.create_check_constraint(
        op.f("ck_evaluation_results_status_score_passed_consistent"),
        "evaluation_results",
        "(status = 'passed' AND score IS NOT NULL AND passed IS TRUE) OR "
        "(status = 'failed' AND score IS NOT NULL AND passed IS FALSE) OR "
        "(status = 'warning' AND passed IS NULL) OR "
        "(status = 'skipped' AND score IS NULL AND passed IS NULL) OR "
        "(status = 'error' AND score IS NULL AND passed IS NULL)",
    )
    op.create_unique_constraint(
        "uq_evaluation_results_run_id_metric_name",
        "evaluation_results",
        ["evaluation_run_id", "metric_name"],
    )
    op.create_index(
        op.f("ix_evaluation_results_status"),
        "evaluation_results",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_results_category"),
        "evaluation_results",
        ["category"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema back to Phase 3A revision."""
    op.drop_index(op.f("ix_evaluation_results_category"), table_name="evaluation_results")
    op.drop_index(op.f("ix_evaluation_results_status"), table_name="evaluation_results")
    op.drop_constraint(
        "uq_evaluation_results_run_id_metric_name",
        "evaluation_results",
        type_="unique",
    )
    op.drop_constraint(
        op.f("ck_evaluation_results_status_score_passed_consistent"),
        "evaluation_results",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_evaluation_results_confidence_range"),
        "evaluation_results",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_evaluation_results_status_valid"),
        "evaluation_results",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_evaluation_results_score_range"),
        "evaluation_results",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_evaluation_results_score_range"),
        "evaluation_results",
        "score >= 0 AND score <= 1",
    )
    op.alter_column("evaluation_results", "passed", nullable=False)
    op.alter_column("evaluation_results", "score", nullable=False)
    op.drop_column("evaluation_results", "confidence")
    op.drop_column("evaluation_results", "category")
    op.drop_column("evaluation_results", "status")

    op.drop_index(
        "uq_evaluation_runs_trace_id_idempotency_key",
        table_name="evaluation_runs",
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.drop_index(op.f("ix_evaluation_runs_definition_id"), table_name="evaluation_runs")
    op.drop_constraint(
        op.f("fk_evaluation_runs_definition_id_evaluation_definitions"),
        "evaluation_runs",
        type_="foreignkey",
    )
    op.drop_column("evaluation_runs", "idempotency_key")
    op.drop_column("evaluation_runs", "error_message")
    op.drop_column("evaluation_runs", "category_scores")
    op.drop_column("evaluation_runs", "definition_snapshot")
    op.drop_column("evaluation_runs", "definition_id")

    op.drop_index(
        "ix_evaluation_definitions_project_id_is_active",
        table_name="evaluation_definitions",
    )
    op.drop_index(
        op.f("ix_evaluation_definitions_created_at"),
        table_name="evaluation_definitions",
    )
    op.drop_index(
        op.f("ix_evaluation_definitions_agent_id"),
        table_name="evaluation_definitions",
    )
    op.drop_index(
        op.f("ix_evaluation_definitions_project_id"),
        table_name="evaluation_definitions",
    )
    op.drop_table("evaluation_definitions")

    op.drop_constraint("uq_agents_id_project_id", "agents", type_="unique")
