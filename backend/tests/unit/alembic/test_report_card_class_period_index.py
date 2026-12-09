from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.modules.report_cards.models import ReportCard


def _sql(operation):
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        operation()
    return output.getvalue().strip()


def test_report_class_period_index_matches_model_and_reversible_transactional_ddl():
    path = (
        Path(__file__).resolve().parents[3] / "alembic/versions/20261209_report_class_period_idx.py"
    )
    spec = spec_from_file_location("report_class_period_idx", path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    index = next(
        index for index in ReportCard.__table__.indexes if index.name == migration.INDEX_NAME
    )
    columns = tuple(column.name for column in index.columns)
    assert columns == ("tenant_id", "class_id", "academic_session_id", "academic_term_id", "status")
    assert not index.unique
    assert _sql(migration.upgrade) == (
        f"CREATE INDEX {index.name} ON public.report_cards ({', '.join(columns)});"
    )
    assert _sql(migration.downgrade) == f"DROP INDEX public.{index.name};"
