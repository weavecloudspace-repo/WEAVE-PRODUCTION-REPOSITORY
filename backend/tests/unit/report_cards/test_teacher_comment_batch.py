"""Query budgets and semantics for teacher comment dashboard reads."""

from collections import namedtuple
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import ForbiddenException
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import TeacherCommentStatus
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.comment_summary_service import TeacherCommentSummaryService


RosterRow = namedtuple("RosterRow", "enrollment student has_admin_override")
SummaryRow = namedtuple("SummaryRow", "enrollment has_admin_override")


class Rows(list):
    def all(self):
        return self

    def scalars(self):
        return self

    def scalar_one_or_none(self):
        return self[0] if self else None


def statement_sql(statement):
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.parametrize("size", [1, 120])
@pytest.mark.asyncio
async def test_warm_summary_uses_a_fixed_query_budget_across_two_classes(monkeypatch, size):
    teacher = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    session_id, term_id, scale_id = uuid4(), uuid4(), uuid4()
    classrooms = [
        (
            SimpleNamespace(id=uuid4(), academic_level_id=uuid4()),
            SimpleNamespace(name="JSS1"),
            SimpleNamespace(label=arm),
        )
        for arm in ("A", "B")
    ]
    enrollments = [
        SimpleNamespace(id=uuid4(), student_id=uuid4(), class_id=classrooms[i % 2][0].id)
        for i in range(size)
    ]
    stale = SimpleNamespace(
        student_id=enrollments[0].student_id,
        student_enrollment_id=enrollments[0].id,
        status=TeacherCommentStatus.SUBMITTED,
        grade_snapshot="A",
        average_snapshot=Decimal("70"),
    )
    hits = {
        item.student_id: {
            "expected_count": 3,
            "locked_count": 3,
            "performance_percentage": "70",
            "grading_scale_id": str(scale_id),
            "overall_grade": "A",
        }
        for item in enrollments
    }
    get_many = AsyncMock(return_value=hits)
    monkeypatch.setattr(ReportReadinessCache, "get_many", get_many)
    monkeypatch.setattr(ReportReadinessCache, "set_many", AsyncMock())
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                Rows(classrooms),
                Rows([SimpleNamespace(id=session_id)]),
                Rows([SimpleNamespace(id=term_id)]),
                Rows([SummaryRow(item, False) for item in enrollments]),
                Rows([stale]),
            ]
        ),
        commit=AsyncMock(),
    )
    result = await TeacherCommentSummaryService.build(db, teacher=teacher)
    assert result.class_teacher_class_count == 2
    assert result.students_requiring_comments == size - 1
    assert result.needs_review_comments == 0
    assert stale.status == TeacherCommentStatus.SUBMITTED
    assert db.execute.await_count == 5
    db.commit.assert_not_awaited()  # final persistence belongs to the request transaction
    assert get_many.await_args.kwargs["student_ids"] == set(hits)
    roster_statement = statement_sql(db.execute.await_args_list[3].args[0])
    assert "classes.teacher_membership_id" in roster_statement
    assert "students.tenant_id" in roster_statement
    assert "students.is_archived IS false" in roster_statement
    assert "students.first_name" not in roster_statement
    assert "teacher_comment_overrides.withdrawn_at IS NULL" in roster_statement
    comment_statement = statement_sql(db.execute.await_args_list[4].args[0])
    assert "student_term_teacher_comments.tenant_id" in comment_statement
    assert "student_term_teacher_comments.teacher_membership_id" in comment_statement


@pytest.mark.parametrize("size", [1, 120])
@pytest.mark.asyncio
async def test_warm_roster_uses_one_template_query_and_keeps_suggestions(monkeypatch, size):
    teacher = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    class_id, session_id, term_id, scale_id = uuid4(), uuid4(), uuid4(), uuid4()
    students = [
        SimpleNamespace(id=uuid4(), first_name="Test", last_name=str(i), admission_number=f"F-{i}")
        for i in range(size)
    ]
    pairs = [
        RosterRow(
            SimpleNamespace(id=uuid4(), student_id=student.id, class_id=class_id),
            student,
            index == 0,
        )
        for index, student in enumerate(students)
    ]
    get_many = AsyncMock(
        return_value={
            student.id: {
                "expected_count": 1,
                "locked_count": 1,
                "performance_percentage": "75",
                "grading_scale_id": str(scale_id),
            }
            for student in students
        }
    )
    monkeypatch.setattr(ReportReadinessCache, "get_many", get_many)
    monkeypatch.setattr(ReportReadinessCache, "set_many", AsyncMock())
    now = datetime.now(timezone.utc)
    template = SimpleNamespace(
        id=uuid4(),
        tenant_id=teacher.tenant_id,
        text="Well done",
        minimum_score=Decimal("70"),
        maximum_score=Decimal("75"),
        is_default=True,
        owner_type="teacher",
        status="active",
        created_at=now,
        updated_at=now,
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                Rows([class_id]),
                Rows(pairs),
                Rows(),
                Rows([template]),
            ]
        ),
        commit=AsyncMock(),
    )
    result = await ReportCommentService.list_teacher_students(
        db,
        teacher=teacher,
        class_id=class_id,
        academic_session_id=session_id,
        academic_term_id=term_id,
    )
    assert len(result.items) == size
    assert all(item.suggested_template.id == template.id for item in result.items)
    assert [item.has_admin_override for item in result.items] == [True] + [False] * (size - 1)
    roster_stmt = db.execute.await_args_list[1].args[0]
    assert "EXISTS" in str(roster_stmt.compile(dialect=postgresql.dialect()))
    assert "teacher_comment_overrides" in str(roster_stmt)
    assert all(
        item.overall_grade is None and item.average == Decimal("75") for item in result.items
    )
    assert all(
        item.expected_count == 1 and item.locked_count == 1 and not item.missing_subject_names
        for item in result.items
    )
    assert db.execute.await_count == 4
    db.commit.assert_not_awaited()
    get_many.assert_awaited_once()


@pytest.mark.asyncio
async def test_unauthorized_roster_stops_before_readiness_or_students(monkeypatch):
    get_many = AsyncMock()
    monkeypatch.setattr(ReportReadinessCache, "get_many", get_many)
    db = SimpleNamespace(execute=AsyncMock(return_value=Rows()))
    with pytest.raises(ForbiddenException):
        await ReportCommentService.list_teacher_students(
            db,
            teacher=SimpleNamespace(id=uuid4(), tenant_id=uuid4()),
            class_id=uuid4(),
            academic_session_id=uuid4(),
            academic_term_id=uuid4(),
        )
    assert db.execute.await_count == 1
    get_many.assert_not_awaited()


@pytest.mark.asyncio
async def test_broadsheet_scope_bootstrap_only_reads_classes_and_period(monkeypatch):
    teacher = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    session_id, term_id, class_id = uuid4(), uuid4(), uuid4()
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                Rows(
                    [
                        (
                            SimpleNamespace(id=class_id, academic_level_id=uuid4()),
                            SimpleNamespace(name="JSS1"),
                            SimpleNamespace(label="A"),
                        )
                    ]
                ),
                Rows([SimpleNamespace(id=session_id)]),
                Rows([SimpleNamespace(id=term_id)]),
            ]
        )
    )
    roster = AsyncMock()
    monkeypatch.setattr(ReportCommentService, "load_teacher_comment_states", roster)
    result = await TeacherCommentSummaryService.build(db, teacher=teacher, scope_only=True)
    assert [scope.class_id for scope in result.classes] == [class_id]
    assert result.academic_session_id == session_id
    assert result.academic_term_id == term_id
    roster.assert_not_awaited()
    assert db.execute.await_count == 3
