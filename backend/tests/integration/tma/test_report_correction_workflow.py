"""Run report correction and publication against real PostgreSQL."""

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.exceptions import BadRequestException
from app.modules.report_cards.comment_models import StudentTermTeacherComment, TeacherCommentStatus
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import (
    AcademicResultStatus,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.modules.student_academics.schemas import (
    StudentSubjectResultReopenRequest,
    StudentSubjectResultStatusUpdate,
)
from app.modules.student_academics.service import StudentAcademicService
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


@pytest.mark.asyncio
async def test_reopen_correct_and_replace_published_card(tma_world):
    w = tma_world
    student, _, _ = await seed_locked(w)
    context = dict(
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    result = (
        await w.db.execute(
            select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
        )
    ).scalar_one()
    first_comment = await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    first = await ReportCardService.generate_for_student(
        w.db, w.admin, principal_comment="Original principal comment.", **context
    )
    await ReportCardService.publish(w.db, w.admin, first.id)
    assert first.average_score == Decimal("75")

    await StudentAcademicService.reopen_result(
        w.db,
        w.admin,
        result.id,
        StudentSubjectResultReopenRequest(reason="Correct the recorded assessment score."),
    )
    comment = await w.db.get(StudentTermTeacherComment, first_comment.id, populate_existing=True)
    assert comment.status == TeacherCommentStatus.NEEDS_REVIEW
    first_snapshot = await w.db.get(ReportCard, first.id, populate_existing=True)
    assert first_snapshot.is_outdated
    assert first_snapshot.status == ReportCardStatus.PUBLISHED

    score = (
        await w.db.execute(
            select(StudentAssessmentScore).where(
                StudentAssessmentScore.student_subject_result_id == result.id
            )
        )
    ).scalar_one()
    score.score = Decimal("16")
    result.total_score = Decimal("16")
    await w.db.flush()
    for status in (
        AcademicResultStatus.SUBMITTED,
        AcademicResultStatus.APPROVED,
        AcademicResultStatus.LOCKED,
    ):
        await StudentAcademicService.update_result_status(
            w.db, w.admin, result.id, StudentSubjectResultStatusUpdate(status=status)
        )

    with pytest.raises(BadRequestException, match="missing or needs review"):
        await ReportCardService.regenerate(w.db, w.admin, first.id)

    revised_payload = payload(w).model_copy(update={"comment_text": "Corrected teacher comment."})
    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=revised_payload, submit=True
    )
    second = await ReportCardService.regenerate(w.db, w.admin, first.id)
    assert second.version == first.version + 1
    assert second.average_score == Decimal("80")
    await ReportCardService.publish(w.db, w.admin, second.id)

    await w.db.refresh(first_snapshot)
    assert first_snapshot.status == ReportCardStatus.PUBLISHED
    assert first_snapshot.superseded_at is not None
    assert first_snapshot.average_score == Decimal("75")
    assert first_snapshot.class_teacher_comment == payload(w).comment_text
