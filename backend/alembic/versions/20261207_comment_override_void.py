"""Keep withdrawn teacher-comment overrides in the audit history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261207_comment_override_void"
down_revision = "20261207_nullable_comment_grade"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teacher_comment_overrides",
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        schema="public",
    )
    op.add_column(
        "teacher_comment_overrides",
        sa.Column("withdrawn_by_admin_id", postgresql.UUID(as_uuid=True)),
        schema="public",
    )
    op.create_foreign_key(
        "fk_teacher_override_withdrawn_by_admin",
        "teacher_comment_overrides",
        "tenant_admins",
        ["withdrawn_by_admin_id"],
        ["id"],
        source_schema="public",
        referent_schema="public",
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    query = sa.text(
        "SELECT EXISTS (SELECT 1 FROM public.teacher_comment_overrides "
        "WHERE withdrawn_at IS NOT NULL)"
    )
    if op.get_bind().execute(query).scalar_one():
        raise RuntimeError("Cannot downgrade and reactivate withdrawn teacher comment overrides.")
    op.drop_constraint(
        "fk_teacher_override_withdrawn_by_admin",
        "teacher_comment_overrides",
        type_="foreignkey",
        schema="public",
    )
    op.drop_column("teacher_comment_overrides", "withdrawn_by_admin_id", schema="public")
    op.drop_column("teacher_comment_overrides", "withdrawn_at", schema="public")
