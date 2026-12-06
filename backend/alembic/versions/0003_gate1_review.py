"""Gate 1 review: field decisions, approval columns, project settings

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("settings", postgresql.JSONB(), nullable=False, server_default="{}"),
    )
    op.add_column("profile_versions", sa.Column("approved_profile", postgresql.JSONB()))
    op.add_column("profile_versions", sa.Column("approved_at", sa.DateTime(timezone=True)))
    op.add_column("profile_versions", sa.Column("approved_by", sa.String(200)))
    op.add_column("profile_versions", sa.Column("approval_note", sa.Text()))
    op.create_table(
        "field_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "profile_version_id",
            sa.Uuid(),
            sa.ForeignKey("profile_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_key", sa.String(300), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("choice", postgresql.JSONB(), nullable=True),
        sa.Column("input", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.String(200), nullable=False),
        sa.Column(
            "decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("carried_from", sa.Integer(), nullable=True),
        sa.UniqueConstraint("profile_version_id", "field_key", name="uq_field_decisions_field"),
    )
    op.create_index(
        "ix_field_decisions_profile_version_id", "field_decisions", ["profile_version_id"]
    )


def downgrade() -> None:
    op.drop_table("field_decisions")
    for col in ("approval_note", "approved_by", "approved_at", "approved_profile"):
        op.drop_column("profile_versions", col)
    op.drop_column("projects", "settings")
