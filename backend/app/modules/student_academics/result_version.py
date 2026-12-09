"""Optional optimistic concurrency for callers editing a known result snapshot."""

from app.core.exceptions import ConflictException
from app.modules.student_academics.models import StudentSubjectResult
from app.modules.student_academics.schemas import StudentSubjectResultUpsert


def require_expected_result_version(
    payload: StudentSubjectResultUpsert, current: StudentSubjectResult | None
) -> None:
    """Check only after acquiring the same result write locks used by mutations."""
    if "expected_updated_at" not in payload.model_fields_set:
        return

    expected = payload.expected_updated_at
    if (current is None and expected is None) or (
        current is not None and expected is not None and current.updated_at == expected
    ):
        return

    raise ConflictException(
        "Someone changed this result while you were editing. Review the latest scores before saving again.",
        payload={"conflict_code": "result_version_mismatch"},
    )
