"""core tables: users, applications, application_status_history, resumes (ADR 0001 phase 1)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03

Hand reviewed. Status columns are VARCHAR(16) + named CHECK constraints (the DDL that
``sa.Enum(native_enum=False, create_constraint=True)`` produces), spelled out here so the
migration is frozen and does not depend on the Python enum. Constraint names follow
``app.db.base.NAMING_CONVENTION``; op.f() marks them as final.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'APPLIED', 'INTERVIEW', 'OFFER', 'REJECTED'"
HASH_PATTERN = "^[0-9a-f]{64}$"


def _timestamps(*, updated: bool) -> list[sa.Column[datetime]]:
    columns = [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        )
    ]
    if updated:
        columns.append(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            )
        )
    return columns


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        *_timestamps(updated=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(
        "uq_users_email_lower", "users", [sa.literal_column("lower(email)")], unique=True
    )

    op.create_table(
        "applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=200), nullable=False),
        sa.Column("job_url", sa.String(length=2048), nullable=True),
        sa.Column("job_description", sa.Text(), nullable=True),
        sa.Column("job_hash", sa.CHAR(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("board_position", sa.Integer(), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=50), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_timestamps(updated=True),
        sa.CheckConstraint(
            "char_length(job_description) <= 50000",
            name=op.f("ck_applications_job_description_length"),
        ),
        sa.CheckConstraint(
            "char_length(notes) <= 10000", name=op.f("ck_applications_notes_length")
        ),
        sa.CheckConstraint(
            f"job_hash IS NULL OR job_hash ~ '{HASH_PATTERN}'",
            name=op.f("ck_applications_job_hash_format"),
        ),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_applications_status")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_applications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_applications")),
    )
    op.create_index(
        "ix_applications_user_status_position",
        "applications",
        ["user_id", "status", "board_position"],
    )
    op.create_index(
        "ix_applications_user_applied_at",
        "applications",
        ["user_id", sa.literal_column("applied_at DESC")],
    )
    op.create_index("ix_applications_user_job_hash", "applications", ["user_id", "job_hash"])

    op.create_table(
        "application_status_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=True),
        sa.Column("to_status", sa.String(length=16), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        *_timestamps(updated=False),
        sa.CheckConstraint(
            f"from_status IN ({STATUSES})",
            name=op.f("ck_application_status_history_from_status"),
        ),
        sa.CheckConstraint(
            f"to_status IN ({STATUSES})",
            name=op.f("ck_application_status_history_to_status"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_status_history_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_status_history")),
    )
    op.create_index(
        "ix_application_status_history_app_changed_at",
        "application_status_history",
        ["application_id", "changed_at"],
    )

    op.create_table(
        "resumes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_timestamps(updated=True),
        sa.CheckConstraint(
            "char_length(raw_text) <= 50000", name=op.f("ck_resumes_raw_text_length")
        ),
        sa.CheckConstraint(
            f"content_hash ~ '{HASH_PATTERN}'", name=op.f("ck_resumes_content_hash_format")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_resumes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resumes")),
        sa.UniqueConstraint("user_id", "content_hash", name=op.f("uq_resumes_user_content_hash")),
    )
    # At most one active resume per user.
    op.create_index(
        "uq_resumes_user_active",
        "resumes",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )


def downgrade() -> None:
    op.drop_index("uq_resumes_user_active", table_name="resumes")
    op.drop_table("resumes")
    op.drop_index(
        "ix_application_status_history_app_changed_at", table_name="application_status_history"
    )
    op.drop_table("application_status_history")
    op.drop_index("ix_applications_user_job_hash", table_name="applications")
    op.drop_index("ix_applications_user_applied_at", table_name="applications")
    op.drop_index("ix_applications_user_status_position", table_name="applications")
    op.drop_table("applications")
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_table("users")
