"""Private school stamps. Existing issuances deliberately remain unstamped."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "20261217_school_stamps"
down_revision = "20261210_auth_predecessor_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TYPE public.media_purpose ADD VALUE IF NOT EXISTS 'school_stamp'")
    op.add_column("media_assets", sa.Column("stamp_key", sa.LargeBinary()), schema="public")
    # Avoid referencing the new enum label until this transaction commits.
    op.create_index(
        "uq_current_private_tenant_media",
        "media_assets",
        ["tenant_id", "purpose"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("is_current AND owner_type = 'tenant' AND visibility = 'private'"),
    )
    op.add_column(
        "tenants",
        sa.Column("school_stamp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="public",
    )
    op.add_column("academic_jobs", sa.Column("stamp_snapshot", postgresql.JSONB()), schema="public")
    op.add_column("report_cards", sa.Column("school_stamp_asset_id", sa.Uuid()), schema="public")
    op.add_column("report_cards", sa.Column("school_stamp_date", sa.Date()), schema="public")
    # Enforce all new references without scanning historical report rows.
    op.create_foreign_key(
        "fk_report_cards_school_stamp",
        "report_cards",
        "media_assets",
        ["school_stamp_asset_id"],
        ["id"],
        source_schema="public",
        referent_schema="public",
        ondelete="RESTRICT",
        postgresql_not_valid=True,
    )


def downgrade() -> None:
    # Destroying keys would make historical issuances unrecoverable.
    raise RuntimeError("Preserve stamp keys and issued reports. Roll back application code only.")
