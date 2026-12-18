"""Run report correction and publication against real PostgreSQL."""

from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.academic_jobs import operations
from app.modules.report_cards.comment_models import StudentTermTeacherComment, TeacherCommentStatus
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.schemas import ReportCardGenerateRequest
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
    with pytest.raises(ConflictException) as review:
        await ReportCardService.publish(w.db, w.admin, second.id)
    assert review.value.payload["affected_count"] == 0
    await ReportCardService.publish(
        w.db, w.admin, second.id, rank_confirmation=review.value.payload["rank_confirmation"]
    )

    await w.db.refresh(first_snapshot)
    assert first_snapshot.status == ReportCardStatus.PUBLISHED
    assert first_snapshot.superseded_at is not None
    assert first_snapshot.average_score == Decimal("75")
    assert first_snapshot.class_teacher_comment == payload(w).comment_text


@pytest.mark.parametrize(
    "scenario", ["missing", "refresh", "current", "published", "rollback", "scope", "not_ready"]
)
@pytest.mark.asyncio
async def test_bulk_generation_creates_or_refreshes_only_eligible_drafts(
    tma_world, monkeypatch, scenario
):
    w = tma_world
    student, _, _ = await seed_locked(w)
    context = dict(
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    prior = None
    if scenario not in {"missing", "scope"}:
        prior = await ReportCardService.generate_for_student(
            w.db, w.admin, principal_comment="Keep the original principal wording.", **context
        )
        if scenario == "published":
            await ReportCardService.publish(w.db, w.admin, prior.id)
        if scenario == "not_ready":
            locked = await w.db.scalar(
                select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
            )
            assert locked is not None
            await StudentAcademicService.reopen_result(
                w.db,
                w.admin,
                locked.id,
                StudentSubjectResultReopenRequest(
                    reason="Do not regenerate until results are relocked."
                ),
            )
        if scenario in {"refresh", "rollback"}:
            draft = await w.db.get(ReportCard, prior.id)
            assert draft is not None
            draft.is_outdated = True
            result = await w.db.scalar(
                select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
            )
            assert result is not None
            score = await w.db.scalar(
                select(StudentAssessmentScore).where(
                    StudentAssessmentScore.student_subject_result_id == result.id
                )
            )
            assert score is not None
            score.score = Decimal("16")
            result.total_score = Decimal("16")
            await w.db.flush()
            await ReportCommentService.save_teacher_comment(
                w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
            )
        if scenario == "rollback":
            # Force a failure after archive and replacement insert, not just a precheck.
            monkeypatch.setattr(
                ReportCardRepository,
                "create_line",
                AsyncMock(side_effect=BadRequestException("Synthetic subject line rollback.")),
            )

    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    refreshed_targets = set()
    journal = {}
    result = await operations.execute_batch(
        w.db,
        w.admin,
        "report.generate",
        ReportCardGenerateRequest(
            class_id=w.rooms[1 if scenario == "scope" else 0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
        ),
        [student.id],
        undo_evidence=journal,
        refreshed_targets=refreshed_targets,
    )
    current = await ReportCardRepository.get_current_draft(
        w.db, w.tenant.id, student.id, w.session.id, w.term.id
    )
    if scenario == "missing":
        assert result[student.id] is None and current is not None
        assert current.version == 1 and current.superseded_at is None
        assert journal.keys() == {student.id} and not refreshed_targets
        return

    if scenario == "scope":
        assert "scope" in result[student.id]
        assert current is None and not journal and not refreshed_targets
        return

    assert prior is not None
    previous = await w.db.get(ReportCard, prior.id, populate_existing=True)
    assert previous is not None
    assert not journal, "A replacement is not safe to undo by deleting its new draft alone."
    if scenario == "refresh":
        assert result[student.id] is None and refreshed_targets == {student.id}
        assert current is not None and current.version == prior.version + 1
        assert current.replaces_report_card_id == prior.id and not current.is_outdated
        assert current.average_score == Decimal("80")
        assert current.principal_comment == prior.principal_comment
        assert previous.status == ReportCardStatus.ARCHIVED
        assert previous.superseded_at is not None
    else:
        assert not refreshed_targets and previous.superseded_at is None
        if scenario == "published":
            assert "still authoritative" in result[student.id]
            assert current is None and previous.status == ReportCardStatus.PUBLISHED
        elif scenario in {"rollback", "not_ready"}:
            if scenario == "rollback":
                assert "Synthetic subject line rollback" in result[student.id]
            else:
                assert result[student.id] and "locked" in result[student.id].lower()
            assert current is not None and current.id == prior.id and current.is_outdated
            assert previous.status == ReportCardStatus.DRAFT
        else:
            assert "current report draft" in result[student.id]
            assert current is not None and current.id == prior.id and not current.is_outdated
