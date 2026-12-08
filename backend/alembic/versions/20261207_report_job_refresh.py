"""Track in-place workflow refresh counts separately from new report drafts."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_report_job_refresh"
down_revision = "20261207_academic_job_cancel"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Legacy jobs retain NULL because they did not record outcome subtypes.
    op.add_column("academic_jobs", sa.Column("refreshed", sa.Integer()), schema="public")
    op.create_check_constraint(
        "ck_academic_jobs_refreshed_count",
        "academic_jobs",
        "refreshed IS NULL OR (refreshed >= 0 AND refreshed <= processed)",
        schema="public",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_academic_jobs_refreshed_count", "academic_jobs", type_="check", schema="public"
    )
    op.drop_column("academic_jobs", "refreshed", schema="public")
