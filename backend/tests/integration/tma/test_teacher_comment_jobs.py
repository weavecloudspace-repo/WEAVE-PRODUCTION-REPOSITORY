"""PostgreSQL-backed verification of teacher comments and private job outcomes."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, Response
from sqlalchemy import select

from app.core.exceptions import ForbiddenException, NotFoundException
from app.modules.academic_jobs import router as admin_jobs
from app.modules.academic_jobs import teacher_comments, teacher_router
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.job_outcomes import service as outcomes
from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
    StudentTermTeacherComment,
    TeacherCommentSource,
    TeacherCommentStatus,
)
from app.modules.report_cards.comment_schemas import (
    TeacherCommentOverrideRequest,
    TeacherCommentWrite,
)
from app.modules.report_cards.comment_service import ReportCommentService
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
from tests.integration.tma.test_comment_authoritative_transactions import seed_locked


@pytest.mark.asyncio
async def test_authoritative_draft_is_transactional_and_replay_preserves_old_comment(tma_world):
    w = tma_world
    ready, _, _ = await seed_locked(w)
    unlocked, _ = await w.student()
    actor = w.teachers[0]
    scope = teacher_comments.TeacherCommentDraftScope(
        class_id=w.rooms[0].id, academic_session_id=w.session.id, academic_term_id=w.term.id
    )
    template = await w.add(
        CommentTemplate(
            tenant_id=w.tenant.id,
            owner_type=CommentTemplateOwnerType.TEACHER,
            teacher_membership_id=actor.id,
            minimum_score=0,
            maximum_score=100,
            text="Draft template.",
            is_default=True,
            status=CommentTemplateStatus.ACTIVE,
        )
    )
    job_result = await teacher_comments.execute_batch(w.db, actor, scope, [ready.id, unlocked.id])
    assert job_result[ready.id] is None
    assert job_result[unlocked.id] == "All expected results must be finalized and locked."

    comment = await w.db.scalar(
        select(StudentTermTeacherComment).where(StudentTermTeacherComment.student_id == ready.id)
    )
    assert comment is not None
    assert comment.status == TeacherCommentStatus.DRAFT
    assert comment.grade_snapshot is None
    assert comment.submitted_at is None
    assert comment.source_template_id == template.id
    comment.comment_text = "A teacher's own wording."
    await w.db.flush()
    replay = await teacher_comments.execute_batch(w.db, actor, scope, [ready.id])
    assert replay[ready.id] == "A comment or admin override already exists."
    await w.db.refresh(comment)
    assert comment.comment_text == "A teacher's own wording."


@pytest.mark.asyncio
async def test_teacher_queue_history_and_receipts_are_membership_private(tma_world, monkeypatch):
    w = tma_world
    actor, other = w.teachers[:2]
    w.rooms[0].teacher_membership_id = actor.id
    await w.db.flush()
    monkeypatch.setattr(teacher_router, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(
        outcomes.SubscriptionFeatureService,
        "check_feature",
        AsyncMock(return_value=SimpleNamespace(allowed=True)),
    )
    monkeypatch.setattr(
        teacher_router.settings, "ACADEMIC_JOB_TEACHER_COMMENT_DRAFTS_ENABLED", True
    )
    scope = teacher_comments.TeacherCommentDraftScope(
        class_id=w.rooms[0].id, academic_session_id=w.session.id, academic_term_id=w.term.id
    )
    body = teacher_comments.TeacherCommentJobCreate(
        request_id=uuid4(), kind="teacher_comment.draft", payload=scope
    )
    queued = await teacher_router.create_teacher_comment_job(body, w.db, actor, BackgroundTasks())
    duplicate = await teacher_router.create_teacher_comment_job(
        body, w.db, actor, BackgroundTasks()
    )
    assert queued.id == duplicate.id
    assert queued.total == 0
    assert queued.targets_pending
    with pytest.raises(ForbiddenException):
        await teacher_router.create_teacher_comment_job(body, w.db, other, BackgroundTasks())
    with pytest.raises(NotFoundException):
        await teacher_router._lookup(w.db, other, queued.id)
    with pytest.raises(NotFoundException):
        await admin_jobs._lookup(w.db, w.admin, queued.id)

    job = await w.db.get(AcademicJob, queued.id)
    assert job is not None
    job.status = "completed"
    job.targets_pending = False
    job.finished_at = datetime.now(timezone.utc)
    await w.db.flush()
    [unseen] = (await outcomes.list_unseen(w.db, actor)).items
    assert unseen.job_id == queued.id and unseen.source == "academic"
    assert (await outcomes.list_unseen(w.db, other)).items == []
    assert (await outcomes.list_unseen(w.db, w.admin)).items == []
    assert await outcomes.acknowledge(w.db, other, [unseen]) == 0
    assert await outcomes.acknowledge(w.db, actor, [unseen, unseen]) == 1
    assert (await outcomes.list_unseen(w.db, actor)).items == []

    assert (
        await teacher_router.clear_teacher_comment_job_history(w.db, actor, BackgroundTasks())
    ).cleared == 1
    assert (
        await teacher_router.list_teacher_comment_jobs(
            w.db, actor, Response(), offset=0, limit=10, status_filter=None
        )
    ).items == []
    assert await w.db.get(AcademicJob, queued.id) is not None


@pytest.mark.asyncio
async def test_submission_freezes_reviewed_draft_versions_and_rechecks_performance(
    tma_world, monkeypatch
):
    w = tma_world
    student, enrollment, _ = await seed_locked(w)
    teacher = w.teachers[0]
    monkeypatch.setattr(teacher_router, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(
        teacher_router.settings, "ACADEMIC_JOB_TEACHER_COMMENT_SUBMISSION_ENABLED", False
    )
    scope = teacher_comments.TeacherCommentDraftScope(
        class_id=w.rooms[0].id, academic_session_id=w.session.id, academic_term_id=w.term.id
    )
    draft = await w.add(
        StudentTermTeacherComment(
            tenant_id=w.tenant.id,
            student_id=student.id,
            student_enrollment_id=enrollment.id,
            class_id=scope.class_id,
            academic_session_id=scope.academic_session_id,
            academic_term_id=scope.academic_term_id,
            teacher_membership_id=teacher.id,
            average_snapshot=Decimal("74"),
            grade_snapshot=None,
            comment_text="Original draft",
            status=TeacherCommentStatus.DRAFT,
        )
    )

    async def queue():
        body = teacher_comments.TeacherCommentJobCreate(
            request_id=uuid4(), kind="teacher_comment.submit", payload=scope
        )
        summary = await teacher_router.create_teacher_comment_job(
            body, w.db, teacher, BackgroundTasks()
        )
        assert summary.total == 1 and not summary.targets_pending
        assert await w.db.get(AcademicJobItem, (summary.id, draft.id)) is not None
        job = await w.db.get(AcademicJob, summary.id)
        assert job is not None and "Original draft" not in str(job.payload)
        return job.payload["draft_versions"]

    with pytest.raises(ForbiddenException):
        await queue()
    monkeypatch.setattr(
        teacher_router.settings, "ACADEMIC_JOB_TEACHER_COMMENT_SUBMISSION_ENABLED", True
    )
    stale_score = await queue()
    rejected = await teacher_comments.execute_submission_batch(
        w.db, teacher, scope, [draft.id], draft_versions=stale_score
    )
    assert "Performance changed" in (rejected[draft.id] or "")
    assert draft.status == TeacherCommentStatus.DRAFT

    draft.average_snapshot = Decimal("75")
    draft.comment_text = "Reviewed wording"
    await w.db.flush()
    unchanged = await queue()
    edited = await teacher_comments.execute_submission_batch(
        w.db, teacher, scope, [draft.id], draft_versions=stale_score
    )
    assert "draft changed" in (edited[draft.id] or "")
    assert draft.status == TeacherCommentStatus.DRAFT

    accepted = await teacher_comments.execute_submission_batch(
        w.db, teacher, scope, [draft.id], draft_versions=unchanged
    )
    assert accepted == {draft.id: None}
    assert draft.status == TeacherCommentStatus.SUBMITTED
    assert draft.submitted_at is not None
    assert draft.grade_snapshot is None
    assert draft.comment_text == "Reviewed wording"


@pytest.mark.asyncio
@pytest.mark.parametrize("template_case", ["manual", "matching", "out_of_band"])
async def test_relocked_result_can_redraft_and_resubmit_teacher_comment(tma_world, template_case):
    w = tma_world
    student, _, _ = await seed_locked(w)
    teacher = w.teachers[0]
    scope = teacher_comments.TeacherCommentDraftScope(
        class_id=w.rooms[0].id, academic_session_id=w.session.id, academic_term_id=w.term.id
    )
    period = {
        "student_id": student.id,
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
    }
    template_id = None
    if template_case != "manual":
        template = await w.add(
            CommentTemplate(
                tenant_id=w.tenant.id,
                owner_type=CommentTemplateOwnerType.TEACHER,
                teacher_membership_id=teacher.id,
                minimum_score=70,
                maximum_score=79 if template_case == "out_of_band" else 89,
                text="Original template wording.",
                is_default=True,
                status=CommentTemplateStatus.ACTIVE,
            )
        )
        template_id = template.id
    saved = await ReportCommentService.save_teacher_comment(
        w.db,
        teacher=teacher,
        student_id=student.id,
        payload=TeacherCommentWrite(
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            comment_text="Keep this teacher's reviewed wording.",
            source_template_id=template_id,
        ),
        submit=True,
        enforce_public_readiness=True,
    )
    original = await w.db.get(StudentTermTeacherComment, saved.id)
    assert original.status == TeacherCommentStatus.SUBMITTED
    assert original.average_snapshot == Decimal("75")
    result_id = await w.db.scalar(
        select(StudentSubjectResult.id).where(StudentSubjectResult.student_id == student.id)
    )
    await StudentAcademicService.reopen_result(
        w.db, w.admin, result_id, StudentSubjectResultReopenRequest(reason="Fix evidence")
    )
    await w.db.refresh(original)
    assert original.status == TeacherCommentStatus.NEEDS_REVIEW
    blocked = await teacher_comments.execute_batch(w.db, teacher, scope, [student.id])
    assert blocked == {student.id: "All expected results must be finalized and locked."}

    score = await w.db.scalar(
        select(StudentAssessmentScore).where(
            StudentAssessmentScore.student_subject_result_id == result_id
        )
    )
    score.score = Decimal("17")
    await w.db.flush()
    for status in (
        AcademicResultStatus.SUBMITTED,
        AcademicResultStatus.APPROVED,
        AcademicResultStatus.LOCKED,
    ):
        await StudentAcademicService.update_result_status(
            w.db, w.admin, result_id, StudentSubjectResultStatusUpdate(status=status)
        )

    override = await ReportCommentService.create_override(
        w.db,
        admin=w.admin,
        payload=TeacherCommentOverrideRequest(
            **period, comment_text="Use the admin comment.", reason="Check override protection"
        ),
    )
    blocked = await teacher_comments.execute_batch(w.db, teacher, scope, [student.id])
    assert blocked == {student.id: "A comment or admin override already exists."}
    assert original.status == TeacherCommentStatus.NEEDS_REVIEW
    await ReportCommentService.withdraw_override(w.db, admin=w.admin, override_id=override.id)

    undo_evidence = {}
    redrafted = await teacher_comments.execute_batch(
        w.db, teacher, scope, [student.id], undo_evidence=undo_evidence
    )
    assert redrafted == {student.id: None}
    assert not undo_evidence
    await w.db.flush()
    updated = await w.db.scalar(
        select(StudentTermTeacherComment).where(StudentTermTeacherComment.student_id == student.id)
    )
    assert updated.id == saved.id
    assert updated.status == TeacherCommentStatus.DRAFT
    assert updated.submitted_at is None
    assert updated.average_snapshot == Decimal("85")
    assert updated.comment_text == saved.comment_text
    assert updated.source_template_id == (template_id if template_case == "matching" else None)
    versions = await teacher_comments.freeze_submission_targets(w.db, teacher, scope)
    assert versions.keys() == {str(updated.id)}
    submitted = await teacher_comments.execute_submission_batch(
        w.db, teacher, scope, [updated.id], draft_versions=versions
    )
    assert submitted == {updated.id: None}
    card = await ReportCardService.generate_for_student(
        w.db, w.admin, **period, principal_comment="Principal reviewed."
    )
    assert card.class_teacher_comment == saved.comment_text
    assert card.teacher_comment_source == TeacherCommentSource.TEACHER_SUBMISSION.value
