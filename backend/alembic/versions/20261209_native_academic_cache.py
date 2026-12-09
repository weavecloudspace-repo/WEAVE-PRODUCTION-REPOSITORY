"""Remove the staging-only PostgreSQL academic cache infrastructure.

The previous revision has already run on staging. Keep its revision intact and
remove only the objects it created, leaving the report-card index untouched.
"""

from pathlib import Path
from runpy import run_path

revision = "20261209_native_academic_cache"
down_revision = "20261209_academic_cache_epochs"
branch_labels = None
depends_on = None


def _previous_revision():
    # Reuse the immutable previous revision's exact object inventory and
    # reversible DDL, rather than maintaining a second list of trigger names.
    return run_path(str(Path(__file__).with_name("20261209_academic_cache_epochs.py")))


def upgrade() -> None:
    _previous_revision()["downgrade"]()


def downgrade() -> None:
    _previous_revision()["upgrade"]()
