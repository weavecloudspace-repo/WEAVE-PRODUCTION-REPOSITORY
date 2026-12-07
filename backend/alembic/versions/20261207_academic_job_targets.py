"""Defer result-transition targets until the worker can admit the job."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_academic_job_targets"
down_revision = "20261207_academic_job_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "academic_jobs",
        sa.Column("targets_pending", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="public",
    )
    # Old workers cannot claim an unmaterialized job as an empty batch.
    op.create_check_constraint(
        "ck_academic_jobs_pending_targets",
        "academic_jobs",
        "NOT targets_pending OR (status IN ('queued','failed') AND total = 0)",
        schema="public",
    )


def downgrade() -> None:
    connection = op.get_bind()
    op.execute(sa.text("LOCK TABLE public.academic_jobs IN ACCESS EXCLUSIVE MODE"))
    if connection.scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM public.academic_jobs WHERE targets_pending)")
    ):
        raise RuntimeError(
            "Drain or explicitly resolve pending academic job targets before downgrade."
        )
    op.drop_constraint(
        "ck_academic_jobs_pending_targets", "academic_jobs", schema="public", type_="check"
    )
    op.drop_column("academic_jobs", "targets_pending", schema="public")
