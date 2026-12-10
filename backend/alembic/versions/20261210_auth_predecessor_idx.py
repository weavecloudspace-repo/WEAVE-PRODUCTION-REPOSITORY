"""Index the idempotent refresh predecessor lookup."""

from alembic import op

revision = "20261210_auth_predecessor_idx"
down_revision = "20261209_native_academic_cache"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_auth_refresh_tokens_predecessor"
COLUMNS = ["session_id", "replaced_by_token_id", "refresh_operation_id"]


def upgrade() -> None:
    # Keep DDL and the revision stamp atomic under the guarded migration runner.
    op.create_index(INDEX_NAME, "auth_refresh_tokens", COLUMNS, schema="public")


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="auth_refresh_tokens", schema="public")
