"""Allow admins to clear completed jobs from history without deleting them."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_academic_job_history"
down_revision = "20261207_academic_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "academic_jobs",
        sa.Column("history_cleared_at", sa.DateTime(timezone=True), nullable=True),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("academic_jobs", "history_cleared_at", schema="public")
