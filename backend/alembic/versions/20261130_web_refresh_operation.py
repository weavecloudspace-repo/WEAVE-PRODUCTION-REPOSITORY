"""Record the logical operation which consumed a web refresh token."""

import sqlalchemy as sa
from alembic import op

revision = "20261130_web_refresh_operation"
down_revision = "20261105_tma_closure_eligibility"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "auth_refresh_tokens",
        sa.Column("refresh_operation_id", sa.UUID(as_uuid=True), nullable=True),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("auth_refresh_tokens", "refresh_operation_id", schema="public")
