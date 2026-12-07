"""Add durable tracking for new academic jobs; leave history untouched."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261207_academic_jobs"
down_revision = "20261130_web_refresh_operation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "academic_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("public.tenants.id"), nullable=False),
        sa.Column("requested_by_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("academic_session_id", sa.Uuid(), nullable=False),
        sa.Column("academic_term_id", sa.Uuid(), nullable=False),
        sa.Column("class_name", sa.String(121), nullable=False),
        sa.Column("session_name", sa.String(150), nullable=False),
        sa.Column("term_name", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), server_default="queued", nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("processed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(500)),
        sa.Column("retryable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default="0", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "request_id", name="uq_academic_jobs_tenant_request"),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','failed')", name="ck_academic_jobs_status"
        ),
        sa.CheckConstraint(
            "total >= 0 AND processed >= 0 AND skipped >= 0 AND processed + skipped <= total",
            name="ck_academic_jobs_counts",
        ),
        schema="public",
    )
    op.create_index(
        "ix_academic_jobs_tenant_created",
        "academic_jobs",
        ["tenant_id", "created_at"],
        schema="public",
    )
    op.create_index(
        "ix_academic_jobs_dispatch",
        "academic_jobs",
        ["status", "created_at", "id"],
        schema="public",
    )
    scope = ["tenant_id", "class_id", "academic_session_id", "academic_term_id"]
    op.create_index("ix_academic_jobs_scope", "academic_jobs", [*scope, "status"], schema="public")
    op.create_index(
        "uq_academic_jobs_running_scope",
        "academic_jobs",
        scope,
        schema="public",
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_table(
        "academic_job_items",
        sa.Column(
            "job_id",
            sa.Uuid(),
            sa.ForeignKey("public.academic_jobs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("target_id", sa.Uuid(), primary_key=True),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.CheckConstraint(
            "status IN ('pending','processed','skipped')", name="ck_academic_job_items_status"
        ),
        schema="public",
    )
    op.create_index(
        "ix_academic_job_items_pending",
        "academic_job_items",
        ["job_id", "status", "target_id"],
        schema="public",
    )


def downgrade() -> None:
    op.drop_table("academic_job_items", schema="public")
    op.drop_table("academic_jobs", schema="public")
