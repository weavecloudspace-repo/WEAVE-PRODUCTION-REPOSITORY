from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.report_cards.comment_models import TeacherCommentStatus
from app.modules.report_cards.comment_router import save_teacher_comment_draft
from app.modules.report_cards.comment_schemas import CommentTemplateCreate, TeacherCommentWrite
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.teachers.models import TeacherMembership


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


def _comment(*, teacher_id, student_id, enrollment_id, class_id, session_id, term_id):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid4(),
        student_id=student_id,
        student_enrollment_id=enrollment_id,
        class_id=class_id,
        academic_session_id=session_id,
        academic_term_id=term_id,
        teacher_membership_id=teacher_id,
        average_snapshot=Decimal("0"),
        grade_snapshot="Pending",
        comment_text="Draft",
        source_template_id=None,
        status=TeacherCommentStatus.DRAFT,
        submitted_at=None,
        created_at=now,
        updated_at=now,
    )


def test_public_comment_contract_uses_inclusive_score_range() -> None:
    payload = CommentTemplateCreate(
        text="Strong effort this term.",
        minimum_score=Decimal("60"),
        maximum_score=Decimal("70"),
        is_default=False,
    )

    assert payload.minimum_score == Decimal("60")
    assert payload.maximum_score == Decimal("70")
    assert not hasattr(payload, "grading_scale_id")


@pytest.mark.asyncio
async def test_subject_teacher_cannot_use_class_teacher_comment_capability(monkeypatch) -> None:
    teacher = TeacherMembership(id=uuid4(), tenant_id=uuid4())
    monkeypatch.setattr(
        ReportCommentService,
        "_is_current_class_teacher",
        AsyncMock(return_value=False),
    )

    with pytest.raises(ForbiddenException, match="class teacher"):
        await ReportCommentService._require_class_teacher_capability(
            SimpleNamespace(),
            teacher,
            class_id=uuid4(),
        )


@pytest.mark.asyncio
async def test_public_draft_routes_through_authoritative_service(monkeypatch):
    teacher = TeacherMembership(id=uuid4(), tenant_id=uuid4())
    db = SimpleNamespace()
    student_id = uuid4()
    payload = TeacherCommentWrite(
        academic_session_id=uuid4(), academic_term_id=uuid4(), comment_text="Draft"
    )
    save = AsyncMock()
    monkeypatch.setattr(ReportCommentService, "save_teacher_comment", save)
    await save_teacher_comment_draft(student_id, payload, db, teacher)
    save.assert_awaited_once_with(
        db,
        teacher=teacher,
        student_id=student_id,
        payload=payload,
        submit=False,
        enforce_public_readiness=True,
    )


@pytest.mark.parametrize("score,expected_match", [(Decimal("70"), True), (Decimal("80"), False)])
@pytest.mark.asyncio
async def test_public_write_validates_template_after_authoritative_read(
    monkeypatch, score, expected_match
):
    teacher = TeacherMembership(id=uuid4(), tenant_id=uuid4())
    template_id = uuid4()
    classroom = SimpleNamespace(id=uuid4(), teacher_membership_id=teacher.id)
    db = SimpleNamespace(
        execute=AsyncMock(return_value=ScalarResult(None)),
        add=Mock(),
        commit=AsyncMock(side_effect=RuntimeError("ready to commit")),
    )
    monkeypatch.setattr(
        ReportCommentService,
        "_current_comment_context",
        AsyncMock(return_value=(SimpleNamespace(id=uuid4()), classroom)),
    )
    monkeypatch.setattr(ReportCommentService, "_require_class_teacher_capability", AsyncMock())
    readiness = AsyncMock(return_value=(True, score, SimpleNamespace(grade="A")))
    monkeypatch.setattr(ReportCommentService, "_academic_readiness", readiness)
    monkeypatch.setattr(
        ReportCommentService,
        "templates_for_performance",
        AsyncMock(return_value=[SimpleNamespace(id=template_id)] if expected_match else []),
    )
    monkeypatch.setattr(ReportCardRepository, "mark_outdated_for_student_period", AsyncMock())
    with pytest.raises(
        RuntimeError if expected_match else BadRequestException,
        match="ready to commit" if expected_match else "performance range",
    ):
        await ReportCommentService.save_teacher_comment(
            db,
            teacher=teacher,
            student_id=uuid4(),
            submit=True,
            enforce_public_readiness=True,
            payload=TeacherCommentWrite(
                academic_session_id=uuid4(),
                academic_term_id=uuid4(),
                comment_text="Selected",
                source_template_id=template_id,
            ),
        )
    assert readiness.await_args.kwargs["use_cache"] is False
    assert db.execute.await_count >= 2  # the two existing guards run before readiness


@pytest.mark.asyncio
async def test_submitted_comment_snapshots_weighted_performance_percentage(monkeypatch) -> None:
    teacher = TeacherMembership(id=uuid4(), tenant_id=uuid4())
    student_id = uuid4()
    class_id = uuid4()
    enrollment_id = uuid4()
    session_id = uuid4()
    term_id = uuid4()
    comment = _comment(
        teacher_id=teacher.id,
        student_id=student_id,
        enrollment_id=enrollment_id,
        class_id=class_id,
        session_id=session_id,
        term_id=term_id,
    )
    classroom = SimpleNamespace(id=class_id, teacher_membership_id=teacher.id)
    enrollment = SimpleNamespace(id=enrollment_id, class_id=class_id)
    grading_scale = SimpleNamespace(id=uuid4(), grade="A")
    db = SimpleNamespace(
        execute=AsyncMock(return_value=ScalarResult(comment)),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    monkeypatch.setattr(
        ReportCommentService,
        "_current_comment_context",
        AsyncMock(return_value=(enrollment, classroom)),
    )
    monkeypatch.setattr(
        ReportCommentService,
        "_require_class_teacher_capability",
        AsyncMock(),
    )
    monkeypatch.setattr(
        ReportCommentService,
        "_academic_readiness",
        AsyncMock(return_value=(True, Decimal("84.50"), grading_scale)),
    )
    mark_outdated = AsyncMock()
    monkeypatch.setattr(
        ReportCardRepository,
        "mark_outdated_for_student_period",
        mark_outdated,
    )

    response = await ReportCommentService.save_teacher_comment(
        db,
        teacher=teacher,
        student_id=student_id,
        payload=TeacherCommentWrite(
            academic_session_id=session_id,
            academic_term_id=term_id,
            comment_text="Excellent work this term.",
        ),
        submit=True,
    )

    assert response.average_snapshot == Decimal("84.50")
    assert response.grade_snapshot == "A"
    assert response.status == TeacherCommentStatus.SUBMITTED.value
    assert comment.average_snapshot == Decimal("84.50")
    assert comment.grade_snapshot == "A"
    mark_outdated.assert_awaited_once_with(
        db,
        teacher.tenant_id,
        student_id,
        session_id,
        term_id,
    )
