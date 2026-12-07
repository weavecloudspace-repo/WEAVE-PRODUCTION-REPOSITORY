"""Record irreversible/compensable academic job outcomes without rewriting history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261207_academic_job_cancel"
down_revision = "20261207_comment_override_void"
branch_labels = None
depends_on = None

SCHEMA = "public"
JOBS = "academic_jobs"
ITEMS = "academic_job_items"
STATUS = "ck_academic_jobs_status"
COUNTS = "ck_academic_jobs_undoable_counts"


def upgrade() -> None:
    op.drop_constraint(STATUS, JOBS, type_="check", schema=SCHEMA)
    op.create_check_constraint(
        STATUS,
        JOBS,
        "status IN ('queued','running','completed','failed','cancelled')",
        schema=SCHEMA,
    )
    op.add_column(
        JOBS,
        sa.Column("undoable_processed", sa.Integer(), server_default="0", nullable=False),
        schema=SCHEMA,
    )
    op.add_column(JOBS, sa.Column("cancelled_by_id", postgresql.UUID()), schema=SCHEMA)
    op.add_column(JOBS, sa.Column("cancelled_by_actor_type", sa.String(16)), schema=SCHEMA)
    op.create_check_constraint(
        COUNTS,
        JOBS,
        "undoable_processed >= 0 AND undoable_processed <= processed",
        schema=SCHEMA,
    )
    op.add_column(ITEMS, sa.Column("undo_evidence", postgresql.JSONB()), schema=SCHEMA)


def downgrade() -> None:
    evidence = sa.text(
        "SELECT EXISTS (SELECT 1 FROM public.academic_jobs "
        "WHERE status = 'cancelled' OR undoable_processed > 0)"
    )
    if op.get_bind().execute(evidence).scalar_one():
        raise RuntimeError("Cannot discard academic cancellation history or undo evidence.")
    op.drop_column(ITEMS, "undo_evidence", schema=SCHEMA)
    op.drop_constraint(COUNTS, JOBS, type_="check", schema=SCHEMA)
    op.drop_column(JOBS, "cancelled_by_actor_type", schema=SCHEMA)
    op.drop_column(JOBS, "cancelled_by_id", schema=SCHEMA)
    op.drop_column(JOBS, "undoable_processed", schema=SCHEMA)
    op.drop_constraint(STATUS, JOBS, type_="check", schema=SCHEMA)
    op.create_check_constraint(
        STATUS, JOBS, "status IN ('queued','running','completed','failed')", schema=SCHEMA
    )
