"""Unit coverage for the class-scoped passport read and presigning boundary."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from app.modules.report_cards import broadsheet_service
from app.modules.report_cards.broadsheet_service import TeacherBroadsheetService


@pytest.mark.asyncio
async def test_passport_presigning_uses_expiring_links_and_tolerates_storage_failure(monkeypatch):
    student, missing = uuid4(), uuid4()
    sign = AsyncMock(side_effect=["https://synthetic.invalid/avatar", RuntimeError("unavailable")])
    storage = Mock(return_value=SimpleNamespace(create_signed_url=sign))
    monkeypatch.setattr(broadsheet_service, "get_media_storage", storage)

    assert await broadsheet_service._sign_student_passports({}) == {}
    storage.assert_not_called()

    urls = await broadsheet_service._sign_student_passports(
        {student: "fixture/ok", missing: "fixture/missing"}
    )
    assert urls == {student: "https://synthetic.invalid/avatar"}
    assert sign.await_args_list == [
        call(object_key="fixture/ok", expires_in_seconds=300),
        call(object_key="fixture/missing", expires_in_seconds=300),
    ]


@pytest.mark.asyncio
async def test_matrix_photos_use_scoped_roster_even_without_locked_marks(monkeypatch):
    student_id = uuid4()
    teacher = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    class_id = uuid4()
    session_id, term_id = uuid4(), uuid4()
    scope_check = AsyncMock()
    monkeypatch.setattr(
        broadsheet_service.ReportCommentService, "_require_class_teacher_capability", scope_check
    )
    batch = SimpleNamespace(
        student_id=student_id,
        object_key="fixture/x",
        passport_photo_url=None,
        curriculum_subject_id=None,
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(one_or_none=lambda: SimpleNamespace(session_name="Fixture")),
                SimpleNamespace(all=lambda: [batch]),
            ]
        ),
    )
    sign = AsyncMock(return_value={student_id: "https://synthetic.invalid/portrait"})
    monkeypatch.setattr(broadsheet_service, "_sign_student_passports", sign)

    payload = await TeacherBroadsheetService.read(
        db,
        teacher=teacher,
        class_id=class_id,
        academic_session_id=session_id,
        academic_term_id=term_id,
        student_ids=[student_id],
    )
    assert payload.subjects == []
    assert payload.marks == []
    assert payload.student_photo_urls == {student_id: "https://synthetic.invalid/portrait"}
    sign.assert_awaited_once_with({student_id: "fixture/x"})
    scope_check.assert_awaited_once_with(db, teacher, class_id=class_id)
    assert db.execute.await_count == 2  # Period and batch. Production guard adds one.
    sql = str(db.execute.await_args.args[0].compile(dialect=dialect()))
    assert "JOIN broadsheet_roster" in sql
    assert "media_assets.owner_id" in sql
    assert "media_assets.tenant_id" in sql
    assert "media_assets.deleted_at IS NULL" in sql
    assert "media_assets.is_current IS true" in sql
    assert "classes.teacher_membership_id" in sql
    assert "student_enrollments.started_on <= CURRENT_DATE" in sql
    assert "student_enrollments.ended_on IS NULL" in sql
