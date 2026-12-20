"""Preserve classification origins without reinterpreting existing records."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "project_files",
        sa.Column("classification_origin", sa.String(16), nullable=False, server_default="legacy"),
    )


def downgrade():
    op.drop_column("project_files", "classification_origin")
