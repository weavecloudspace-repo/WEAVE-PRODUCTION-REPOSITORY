"""Make legacy aggregate teacher-comment grades optional without backfilling."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_nullable_comment_grade"
down_revision = "20261207_teacher_job_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "student_term_teacher_comments",
        "grade_snapshot",
        existing_type=sa.String(length=10),
        nullable=True,
        schema="public",
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM public.student_term_teacher_comments "
            "WHERE grade_snapshot IS NULL)"
        )
    ).scalar_one():
        raise RuntimeError(
            "Cannot restore mandatory aggregate grades while percentage-only comments exist."
        )
    op.alter_column(
        "student_term_teacher_comments",
        "grade_snapshot",
        existing_type=sa.String(length=10),
        nullable=False,
        schema="public",
    )
