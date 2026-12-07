from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from app.core.exceptions import NotFoundException
from app.modules.report_cards import broadsheet_service
from app.modules.report_cards.broadsheet_service import TeacherBroadsheetService
from app.modules.report_cards.schemas import ReportCardClassOverviewRow
from app.modules.report_cards.service import ReportCardService


@pytest.mark.asyncio
async def test_admin_roster_filters_in_sql_and_passes_only_page_to_readiness(monkeypatch):
    tenant_id, session_id, term_id, level_id, class_id, student_id = (uuid4() for _ in range(6))
    student = SimpleNamespace(
        student_id=student_id,
        class_id=class_id,
        level_name="JSS 2",
        arm_label="B",
        passport_photo_url="/media/fake.png",
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(one_or_none=lambda: object()),
                SimpleNamespace(scalar_one=lambda: 51),
                SimpleNamespace(all=lambda: [student]),
            ]
        ),
    )
    overview = AsyncMock(
        return_value=[
            ReportCardClassOverviewRow(
                student_id=student_id,
                submitted_count=2,
                expected_count=3,
                results_readiness="incomplete",
                teacher_comment_status="submitted_or_overridden",
                admin_commented=True,
                principal_comment_status="manual",
                report_readiness="waiting_for_results",
            )
        ]
    )
    monkeypatch.setattr(ReportCardService, "_overview_rows", overview)
    actor = SimpleNamespace(tenant_id=tenant_id)
    response = await ReportCardService.admin_broadsheet(
        db,
        actor,
        academic_session_id=session_id,
        academic_term_id=term_id,
        class_id=class_id,
        academic_level_id=level_id,
        search="Ade %",
        offset=30,
        limit=30,
    )
    assert response.total == 51
    assert response.items[0].class_name == "JSS2B"
    assert response.items[0].passport_photo_url == "/media/fake.png"
    assert response.items[0].report_readiness == "waiting_for_results"
    assert response.items[0].admin_commented is True
    assert overview.await_args.kwargs["students"] == [student]
    page_sql = db.execute.await_args.args[0].compile(dialect=dialect())
    assert "student_enrollments.tenant_id" in str(page_sql)
    assert "student_enrollments.class_id" in str(page_sql)
    assert "academic_levels.id =" in str(page_sql)
    assert "ILIKE" in str(page_sql)
    assert "LIMIT" in str(page_sql) and "OFFSET" in str(page_sql)
    assert tenant_id in page_sql.params.values()
    assert "/%" in page_sql.params.values()


@pytest.mark.asyncio
async def test_admin_result_requires_tenant_enrollment_and_locked_marks(monkeypatch):
    tenant_id, session_id, term_id, class_id, student_id = (uuid4() for _ in range(5))
    guard = AsyncMock()
    monkeypatch.setattr(
        broadsheet_service.ReportCommentService, "_require_class_teacher_capability", guard
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(one_or_none=lambda: SimpleNamespace(session_name="Fixture")),
                SimpleNamespace(all=lambda: []),
            ]
        )
    )
    with pytest.raises(NotFoundException):
        await TeacherBroadsheetService.read_admin_student(
            db,
            actor=SimpleNamespace(tenant_id=tenant_id),
            class_id=class_id,
            academic_session_id=session_id,
            academic_term_id=term_id,
            student_id=student_id,
        )
    compiled = db.execute.await_args.args[0].compile(dialect=dialect())
    sql = str(compiled)
    for fragment in (
        "student_enrollments.tenant_id",
        "student_enrollments.class_id",
        "student_subject_results.tenant_id",
        "student_subject_results.status",
        "student_subject_results.academic_term_id",
        "media_assets.tenant_id",
    ):
        assert fragment in sql
    assert "classes.teacher_membership_id" not in sql
    assert tenant_id in compiled.params.values()
    assert term_id in compiled.params.values()
    guard.assert_not_called()


@pytest.mark.asyncio
async def test_admin_readiness_filter_paginates_matches_not_raw_roster(monkeypatch):
    tenant_id, session_id, term_id, class_id = (uuid4() for _ in range(4))
    students = [
        SimpleNamespace(
            student_id=uuid4(),
            class_id=class_id,
            level_name="JSS 2",
            arm_label="B",
            passport_photo_url="/media/fake.png",
        )
        for _ in range(3)
    ]
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(one_or_none=lambda: object()),
                SimpleNamespace(scalar_one=lambda: len(students)),
                SimpleNamespace(all=lambda: students),
            ]
        ),
    )
    rows = [
        ReportCardClassOverviewRow(
            student_id=student.student_id,
            submitted_count=1 if i == 1 else 2,
            expected_count=2,
            results_readiness="incomplete" if i == 1 else "complete",
            teacher_comment_status="submitted_or_overridden",
            principal_comment_status="manual",
            report_readiness="waiting_for_results" if i == 1 else "ready",
        )
        for i, student in enumerate(students)
    ]
    overview = AsyncMock(return_value=rows)
    monkeypatch.setattr(ReportCardService, "_overview_rows", overview)
    response = await ReportCardService.admin_broadsheet(
        db,
        SimpleNamespace(tenant_id=tenant_id),
        academic_session_id=session_id,
        academic_term_id=term_id,
        class_id=class_id,
        academic_level_id=None,
        search=None,
        offset=1,
        limit=1,
        readiness_status="ready",
    )
    assert response.total == 2
    assert [row.student_id for row in response.items] == [students[2].student_id]
    assert response.items[0].admin_commented is False
    overview.assert_awaited_once()
