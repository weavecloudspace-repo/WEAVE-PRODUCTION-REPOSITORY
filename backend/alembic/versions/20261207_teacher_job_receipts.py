"""Keep teacher Jobs catch-up acknowledgements separate from admin receipts."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_teacher_job_receipts"
down_revision = "20261207_job_outcome_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teacher_job_outcome_receipts",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        sa.Column("teacher_membership_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_id",
            sa.Uuid(),
            sa.ForeignKey("public.academic_jobs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "teacher_membership_id"],
            ["public.teacher_memberships.tenant_id", "public.teacher_memberships.id"],
            ondelete="CASCADE",
            name="fk_teacher_job_outcome_receipts_teacher",
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_table("teacher_job_outcome_receipts", schema="public")
