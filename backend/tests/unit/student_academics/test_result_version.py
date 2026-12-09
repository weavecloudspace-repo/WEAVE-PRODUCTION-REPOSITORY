"""Optional stale-result safeguard, including explicit create-only semantics."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.core.exceptions import ConflictException
from app.modules.student_academics.models import StudentSubjectResult
from app.modules.student_academics.result_version import require_expected_result_version
from app.modules.student_academics.schemas import StudentSubjectResultUpsert


def test_result_write_precondition_distinguishes_missing_null_and_exact_snapshot():
    timestamp = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc)
    current = StudentSubjectResult(updated_at=timestamp)
    scope = {
        "student_id": str(uuid4()),
        "teacher_assignment_id": str(uuid4()),
        "academic_session_id": str(uuid4()),
        "academic_term_id": str(uuid4()),
    }
    legacy = StudentSubjectResultUpsert.model_validate(scope)
    require_expected_result_version(legacy, None)
    require_expected_result_version(legacy, current)

    absent = StudentSubjectResultUpsert.model_validate({**scope, "expected_updated_at": None})
    require_expected_result_version(absent, None)
    with pytest.raises(ConflictException) as exc:
        require_expected_result_version(absent, current)
    assert exc.value.payload["conflict_code"] == "result_version_mismatch"
    assert exc.value.status_code == 409

    exact = StudentSubjectResultUpsert.model_validate(
        {
            **scope,
            "expected_updated_at": timestamp.astimezone(timezone(timedelta(hours=1))).isoformat(),
        }
    )
    require_expected_result_version(exact, current)
    with pytest.raises(ConflictException):
        require_expected_result_version(exact, None)
    with pytest.raises(ConflictException):
        require_expected_result_version(
            exact, StudentSubjectResult(updated_at=timestamp + timedelta(microseconds=1))
        )
