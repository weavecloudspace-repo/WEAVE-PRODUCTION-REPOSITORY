"""Record dashboard outcome acknowledgements without modifying job history."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_job_outcome_receipts"
down_revision = "20261207_academic_job_targets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_outcome_receipts",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "admin_id",
            sa.Uuid(),
            sa.ForeignKey("public.tenant_admins.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("source", sa.String(8), primary_key=True),
        sa.Column("job_id", sa.Uuid(), primary_key=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "source IN ('academic', 'import')", name="ck_job_outcome_receipts_source"
        ),
        schema="public",
    )


def downgrade() -> None:
    op.drop_table("job_outcome_receipts", schema="public")
