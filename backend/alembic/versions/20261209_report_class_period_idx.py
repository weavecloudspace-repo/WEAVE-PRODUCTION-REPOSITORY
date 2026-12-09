"""Index class-scoped report-card reads and lifecycle selection."""

from alembic import op

revision = "20261209_report_class_period_idx"
down_revision = "20261207_report_job_refresh"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_report_cards_class_period_status"
COLUMNS = ["tenant_id", "class_id", "academic_session_id", "academic_term_id", "status"]


def upgrade() -> None:
    # The deployment runner supplies a connection in a guarded transaction.
    # Do not use CONCURRENTLY or autocommit here: retain the migration lock
    # and atomic rollback with Alembic's version stamp on failure.
    op.create_index(INDEX_NAME, "report_cards", COLUMNS, schema="public")


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="report_cards", schema="public")
