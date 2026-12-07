"""Verify comment snapshots against authoritative academic writes on PostgreSQL."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.academic_jobs import operations, worker
from app.modules.academic_jobs.cancellation import can_cancel, cancel_locked_job
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_audit_service import TeacherCommentAuditService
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
from app.modules.report_cards.models import ReportCard, ReportCardSubjectLine
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.schemas import ReportCardGenerateRequest
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.curriculum_models import (
    CurriculumElectiveGroup,
    CurriculumSubject,
)
from app.modules.student_academics.curriculum_v2_schemas import CurriculumSubjectCreate
from app.modules.student_academics.elective_service import ElectiveAwareCurriculumService
from app.modules.student_academics.models import (
    AcademicLifecycleAudit,
    AcademicResultStatus,
    GradingScale,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.modules.student_academics.service import StudentAcademicService
from app.modules.subjects.models import Subject
from app.modules.subjects.service import SubjectService
from app.modules.tma.models import TMAActorType, TMAAssignment, TMAAssignmentStatus


async def seed_locked(w):
    teacher = w.teachers[0]
    w.rooms[0].teacher_membership_id = teacher.id
    student, enrollment = await w.student()
    grade = await w.add(GradingScale(tenant_id=w.tenant.id, min_score=70, max_score=100, grade="A"))
    await w.add(
        GradingScale(tenant_id=w.tenant.id, min_score=0, max_score=Decimal("69.99"), grade="B")
    )
    now = datetime.now(timezone.utc)
    result = await w.add(
        StudentSubjectResult(
            tenant_id=w.tenant.id,
            student_id=student.id,
            class_id=w.rooms[0].id,
            subject_id=w.subject.id,
            teacher_membership_id=teacher.id,
            curriculum_subject_id=w.cs.id,
            teacher_assignment_id=w.teaching[0].id,
            student_enrollment_id=enrollment.id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            grading_scale_id=grade.id,
            assessment_scheme_id=w.scheme.id,
            grade="A",
            total_score=Decimal("15"),
            status=AcademicResultStatus.LOCKED,
            recorded_by_actor_type="teacher",
            recorded_by_actor_id=teacher.id,
            submitted_at=now,
            submitted_by_actor_type="teacher",
            submitted_by_actor_id=teacher.id,
            approved_at=now,
            approved_by_admin_id=w.admin.id,
            locked_at=now,
            locked_by_admin_id=w.admin.id,
        )
    )
    await w.add(
        StudentAssessmentScore(
            tenant_id=w.tenant.id,
            student_subject_result_id=result.id,
            assessment_component_id=w.component.id,
            score=Decimal("15"),
        )
    )
    return student, enrollment, grade


def payload(w):
    return TeacherCommentWrite(
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
        comment_text="Academic evidence checked.",
    )


@pytest.mark.asyncio
async def test_grade_gap_preserves_legacy_and_accepts_new_comments_and_effective_evidence(
    tma_world, monkeypatch
):
    w = tma_world
    student, _, grade = await seed_locked(w)
    fake_cache = AsyncMock(side_effect=AssertionError("Writes must not use Redis readiness"))
    monkeypatch.setattr(ReportReadinessCache, "get", fake_cache)
    saved = await ReportCommentService.save_teacher_comment(
        w.db,
        teacher=w.teachers[0],
        student_id=student.id,
        payload=payload(w),
        submit=True,
    )
    assert saved.grade_snapshot is None
    existing = await w.db.get(StudentTermTeacherComment, saved.id)
    assert existing is not None
    existing.grade_snapshot = "A"  # Simulate a legacy persisted snapshot.
    await w.db.flush()
    other, other_enrollment = await w.student()
    kept = await w.add(
        StudentTermTeacherComment(
            tenant_id=w.tenant.id,
            student_id=other.id,
            student_enrollment_id=other_enrollment.id,
            class_id=w.rooms[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            teacher_membership_id=w.teachers[0].id,
            average_snapshot=Decimal("60"),
            grade_snapshot="B",
            comment_text="Unaffected range",
            status=TeacherCommentStatus.SUBMITTED,
            submitted_at=datetime.now(timezone.utc),
        )
    )
    await StudentAcademicService.deactivate_grading_scale(w.db, w.tenant.id, grade.id)
    changed = (
        await w.db.execute(
            select(StudentTermTeacherComment).where(
                StudentTermTeacherComment.student_id == student.id
            )
        )
    ).scalar_one()
    assert changed.status == TeacherCommentStatus.SUBMITTED
    assert changed.grade_snapshot == "A"
    assert kept.status == TeacherCommentStatus.SUBMITTED
    submitted_in_gap = await ReportCommentService.save_teacher_comment(
        w.db,
        teacher=w.teachers[0],
        student_id=student.id,
        payload=payload(w),
        submit=True,
        enforce_public_readiness=True,
    )
    assert submitted_in_gap.grade_snapshot == "A"
    assert submitted_in_gap.average_snapshot == Decimal("75.00")
    effective = await ReportCommentService.effective_teacher_comment(
        w.db,
        tenant_id=w.tenant.id,
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    assert effective[0] == payload(w).comment_text
    fake_cache.assert_not_awaited()


@pytest.mark.parametrize("rollback", [False, True])
@pytest.mark.asyncio
async def test_concurrent_curriculum_change_and_comment_submission(
    tma_committed_world, test_engine, monkeypatch, rollback
):
    w = tma_committed_world
    student, _, _ = await seed_locked(w)
    new_subject = await w.add(
        Subject(
            tenant_id=w.tenant.id,
            name="History",
            normalized_name="history",
            code="HISTORY",
            normalized_code="history",
        )
    )
    await w.db.commit()
    fake_cache = AsyncMock(side_effect=AssertionError("Submission read stale Redis"))
    monkeypatch.setattr(ReportReadinessCache, "get", fake_cache)
    started = asyncio.Event()

    async def submit():
        async with AsyncSession(test_engine, expire_on_commit=False) as db:
            started.set()
            return await ReportCommentService.save_teacher_comment(
                db,
                teacher=w.teachers[0],
                student_id=student.id,
                payload=payload(w),
                submit=True,
            )

    try:
        async with AsyncSession(test_engine, expire_on_commit=False) as writer:
            await acquire_academic_lifecycle_lock(writer, tenant_id=w.tenant.id)
            task = asyncio.create_task(submit())
            try:
                await asyncio.wait_for(started.wait(), 2)
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), 0.1)

                if rollback:
                    await writer.rollback()
                    assert (
                        await asyncio.wait_for(task, 3)
                    ).status == TeacherCommentStatus.SUBMITTED.value
                else:
                    await ElectiveAwareCurriculumService.add_subject(
                        writer,
                        w.tenant.id,
                        w.level.id,
                        CurriculumSubjectCreate(subject_id=new_subject.id, is_elective=False),
                    )
                    with pytest.raises(
                        BadRequestException, match="all expected results are locked"
                    ):
                        await asyncio.wait_for(task, 3)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
    finally:
        for model in (
            StudentTermTeacherComment,
            StudentAssessmentScore,
            StudentSubjectResult,
            GradingScale,
        ):
            await w.db.execute(delete(model).where(model.tenant_id == w.tenant.id))
        await w.db.commit()
    fake_cache.assert_not_awaited()


@pytest.mark.asyncio
async def test_mandatory_subject_change_reconciles_an_already_submitted_comment(tma_world):
    w = tma_world
    student, _, _ = await seed_locked(w)
    saved = await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    new_subject = await w.add(
        Subject(
            tenant_id=w.tenant.id,
            name="History",
            normalized_name="history",
            code="HISTORY",
            normalized_code="history",
        )
    )
    await ElectiveAwareCurriculumService.add_subject(
        w.db,
        w.tenant.id,
        w.level.id,
        CurriculumSubjectCreate(subject_id=new_subject.id, is_elective=False),
    )
    state = await w.db.get(StudentTermTeacherComment, saved.id, populate_existing=True)
    assert state.status == TeacherCommentStatus.NEEDS_REVIEW


@pytest.mark.asyncio
@pytest.mark.parametrize("elective", [False, True])
async def test_activate_legacy_subject_with_active_curriculum_link(tma_world, elective):
    w = tma_world
    student, _, _ = await seed_locked(w)
    legacy = await w.add(
        Subject(
            tenant_id=w.tenant.id,
            name="Civic Education",
            normalized_name="civic education",
            is_active=False,
        )
    )
    group = None
    if elective:
        group = await w.add(
            CurriculumElectiveGroup(
                tenant_id=w.tenant.id,
                curriculum_id=w.cs.curriculum_id,
                name="Legacy elective group",
                maximum_choices=1,
            )
        )
    await w.add(
        CurriculumSubject(
            tenant_id=w.tenant.id,
            curriculum_id=w.cs.curriculum_id,
            subject_id=legacy.id,
            is_elective=elective,
            elective_group_id=group.id if group else None,
        )
    )
    saved = await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    await SubjectService.activate_subject(w.db, w.admin, legacy.id)
    state = await w.db.get(StudentTermTeacherComment, saved.id, populate_existing=True)
    assert state.status == (
        TeacherCommentStatus.SUBMITTED if elective else TeacherCommentStatus.NEEDS_REVIEW
    )


@pytest.mark.parametrize("bulk", [False, True])
@pytest.mark.asyncio
async def test_report_generation_uses_teacher_submission_after_override_withdrawal(
    tma_world, monkeypatch, bulk
):
    w = tma_world
    student, _, _ = await seed_locked(w)
    scope = {
        "student_id": student.id,
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
    }
    for text in ("Earlier administrator comment.", "Current administrator comment."):
        active = await ReportCommentService.create_override(
            w.db,
            admin=w.admin,
            payload=TeacherCommentOverrideRequest(
                **scope, comment_text=text, reason="Audit reason"
            ),
        )
    assert (
        await ReportCommentService.effective_teacher_comment(w.db, tenant_id=w.tenant.id, **scope)
    )[:2] == (active.comment_text, TeacherCommentSource.ADMIN_OVERRIDE)
    await ReportCommentService.withdraw_override(w.db, admin=w.admin, override_id=active.id)
    assert await ReportCommentService.get_active_override(w.db, admin=w.admin, **scope) is None
    with pytest.raises(BadRequestException, match="Teacher comment is missing"):
        await ReportCommentService.effective_teacher_comment(w.db, tenant_id=w.tenant.id, **scope)
    audit = await TeacherCommentAuditService.list_overrides(w.db, admin=w.admin, **scope)
    assert len(audit) == 2
    assert all(row.withdrawn_at and row.withdrawn_by_admin_id == w.admin.id for row in audit)

    submitted = await ReportCommentService.save_teacher_comment(
        w.db,
        teacher=w.teachers[0],
        student_id=student.id,
        payload=payload(w),
        submit=True,
        enforce_public_readiness=True,
    )
    if bulk:
        await w.add(
            CommentTemplate(
                tenant_id=w.tenant.id,
                owner_type=CommentTemplateOwnerType.TENANT_ADMIN,
                tenant_admin_id=w.admin.id,
                minimum_score=Decimal("70"),
                maximum_score=Decimal("79"),
                text="Principal default.",
                status=CommentTemplateStatus.ACTIVE,
                is_default=True,
            )
        )
        monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
        generated = await operations.execute_batch(
            w.db,
            w.admin,
            "report.generate",
            ReportCardGenerateRequest(
                class_id=w.rooms[0].id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
                apply_default_principal_template=True,
            ),
            [student.id],
        )
        assert generated == {student.id: None}
        card = await ReportCardRepository.get_current_draft(
            w.db, w.tenant.id, student.id, w.session.id, w.term.id
        )
    else:
        card = await ReportCardService.generate_for_student(
            w.db, w.admin, **scope, principal_comment="Principal manual comment."
        )
    assert card is not None
    assert card.class_teacher_comment == submitted.comment_text
    assert card.teacher_comment_source == TeacherCommentSource.TEACHER_SUBMISSION.value


@pytest.mark.parametrize("later_change", [None, "score", "tma"])
@pytest.mark.asyncio
async def test_cancel_running_reopen_restores_only_unchanged_committed_targets(
    tma_committed_world, test_engine, monkeypatch, later_change
):
    w = tma_committed_world
    student, _, _ = await seed_locked(w)
    result = await w.db.scalar(
        select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
    )
    assert result is not None
    original_lock = result.locked_at
    job = await w.add(
        AcademicJob(
            tenant_id=w.tenant.id,
            requested_by_id=w.admin.id,
            actor_id=w.admin.id,
            request_id=uuid4(),
            kind="result.reopen",
            payload={
                "class_id": str(w.rooms[0].id),
                "academic_session_id": str(w.session.id),
                "academic_term_id": str(w.term.id),
                "confirmation": "BULK_REOPEN_RESULTS",
                "reason": "Academic cancellation fixture.",
            },
            class_id=w.rooms[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            class_name="Test class",
            session_name="Test session",
            term_name="Test term",
            status="running",
            total=2,
        )
    )
    await w.add(AcademicJobItem(job_id=job.id, target_id=result.id))
    await w.db.commit()

    monkeypatch.setattr(worker, "_load_actor", AsyncMock(return_value=w.admin))
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    async with AsyncSession(test_engine, expire_on_commit=False) as db:
        active = await worker._locked_job(db, job.tenant_id, job.id, 0)
        assert active is not None
        await worker._run_chunk(db, active)
        assert active.processed == active.undoable_processed == 1
        assert can_cancel(active)
        await db.commit()

    # A later score edit from a separately committed transaction must survive,
    # even if that writer never touched the aggregate result's updated_at.
    if later_change == "score":
        async with AsyncSession(test_engine) as db:
            await db.execute(
                update(StudentAssessmentScore)
                .where(StudentAssessmentScore.student_subject_result_id == result.id)
                .values(score=Decimal("14"))
            )
            await db.commit()
    elif later_change == "tma":
        async with AsyncSession(test_engine) as db:
            db.add(
                TMAAssignment(
                    tenant_id=w.tenant.id,
                    academic_level_id=w.level.id,
                    curriculum_subject_id=w.cs.id,
                    academic_session_id=w.session.id,
                    academic_term_id=w.term.id,
                    assessment_component_id=w.component.id,
                    status=TMAAssignmentStatus.ACTIVE,
                    created_by_actor_type=TMAActorType.TENANT_ADMIN,
                    created_by_actor_id=w.admin.id,
                    closes_at=datetime.now(timezone.utc) + timedelta(hours=1),
                )
            )
            await db.commit()

    async with AsyncSession(test_engine, expire_on_commit=False) as db:
        active = await db.scalar(
            select(AcademicJob).where(AcademicJob.id == job.id).with_for_update()
        )
        assert active is not None
        if later_change is not None:
            message = "Nothing was cancelled" if later_change == "score" else "TMA"
            with pytest.raises(ConflictException, match=message):
                await cancel_locked_job(db, active, actor_id=w.admin.id, actor_type="tenant_admin")
            await db.rollback()
        else:
            assert await cancel_locked_job(
                db, active, actor_id=w.admin.id, actor_type="tenant_admin"
            )
            await db.commit()
            assert not await cancel_locked_job(
                db, active, actor_id=w.admin.id, actor_type="tenant_admin"
            )

    async with AsyncSession(test_engine) as db:
        stored = await db.get(StudentSubjectResult, result.id)
        saved_job = await db.get(AcademicJob, job.id)
        assert stored is not None and saved_job is not None
        if later_change is not None:
            assert stored.status == AcademicResultStatus.DRAFT
            assert saved_job.status == "running"
            assert saved_job.cancelled_by_id is None
            assert await db.scalar(
                select(StudentAssessmentScore.score).where(
                    StudentAssessmentScore.student_subject_result_id == result.id
                )
            ) == Decimal("14" if later_change == "score" else "15")
        else:
            assert stored.status == AcademicResultStatus.LOCKED
            assert stored.locked_at == original_lock
            assert saved_job.status == "cancelled"
            assert saved_job.processed == 1
            assert saved_job.cancelled_by_id == w.admin.id
            assert await worker._locked_job(db, job.tenant_id, job.id, 1) is None
            actions = set(
                await db.scalars(
                    select(AcademicLifecycleAudit.action).where(
                        AcademicLifecycleAudit.entity_id == result.id
                    )
                )
            )
            assert {"bulk_reopen", "bulk_reopen_cancelled"} <= actions


@pytest.mark.parametrize("kind", ["report.generate", "teacher_comment.draft"])
@pytest.mark.parametrize("direct_edit", [False, True])
@pytest.mark.asyncio
async def test_cancel_removes_only_pristine_job_created_drafts(
    tma_committed_world, test_engine, monkeypatch, kind, direct_edit
):
    w = tma_committed_world
    student, _, _ = await seed_locked(w)
    report = kind == "report.generate"
    actor = w.admin if report else w.teachers[0]
    if report:
        await ReportCommentService.save_teacher_comment(
            w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
        )
        ownership = {
            "tenant_admin_id": actor.id,
            "owner_type": CommentTemplateOwnerType.TENANT_ADMIN,
        }
    else:
        ownership = {
            "teacher_membership_id": actor.id,
            "owner_type": CommentTemplateOwnerType.TEACHER,
        }
    await w.add(
        CommentTemplate(
            tenant_id=w.tenant.id,
            minimum_score=Decimal("0"),
            maximum_score=Decimal("100"),
            text="Draft cancellation fixture.",
            status=CommentTemplateStatus.ACTIVE,
            is_default=True,
            **ownership,
        )
    )
    job_payload = {
        "class_id": str(w.rooms[0].id),
        "academic_session_id": str(w.session.id),
        "academic_term_id": str(w.term.id),
    }
    if report:
        job_payload["apply_default_principal_template"] = True
    job = await w.add(
        AcademicJob(
            tenant_id=w.tenant.id,
            requested_by_id=actor.id,
            actor_id=actor.id,
            request_id=uuid4(),
            kind=kind,
            payload=job_payload,
            class_id=w.rooms[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            class_name="Test class",
            session_name="Test session",
            term_name="Test term",
            status="running",
            total=2,
        )
    )
    await w.add(AcademicJobItem(job_id=job.id, target_id=student.id))
    await w.db.commit()

    monkeypatch.setattr(worker, "_load_actor", AsyncMock(return_value=actor))
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    async with AsyncSession(test_engine, expire_on_commit=False) as db:
        active = await worker._locked_job(db, job.tenant_id, job.id, 0)
        assert active is not None
        await worker._run_chunk(db, active)
        assert active.processed == active.undoable_processed == 1
        item = await db.get(AcademicJobItem, (job.id, student.id))
        assert item is not None and item.undo_evidence is not None
        draft_id = UUID(item.undo_evidence["record_id"])
        assert item.undo_evidence["versions"]
        await db.commit()

    model = ReportCard if report else StudentTermTeacherComment
    if direct_edit:
        async with AsyncSession(test_engine) as db:
            if report:
                await db.execute(
                    update(ReportCardSubjectLine)
                    .where(ReportCardSubjectLine.report_card_id == draft_id)
                    .values(grade="B", updated_at=ReportCardSubjectLine.updated_at)
                )
            else:
                await db.execute(
                    update(StudentTermTeacherComment)
                    .where(StudentTermTeacherComment.id == draft_id)
                    .values(comment_text="Later wording.", updated_at=model.updated_at)
                )
            await db.commit()

    async with AsyncSession(test_engine) as db:
        active = await db.scalar(
            select(AcademicJob).where(AcademicJob.id == job.id).with_for_update()
        )
        assert active is not None
        actor_type = "tenant_admin" if report else "teacher"
        if direct_edit:
            with pytest.raises(ConflictException, match="Nothing was cancelled"):
                await cancel_locked_job(db, active, actor_id=actor.id, actor_type=actor_type)
            await db.rollback()
        else:
            assert await cancel_locked_job(db, active, actor_id=actor.id, actor_type=actor_type)
            await db.commit()

    async with AsyncSession(test_engine) as db:
        stored = await db.get(model, draft_id)
        saved_job = await db.get(AcademicJob, job.id)
        assert saved_job is not None
        if direct_edit:
            assert stored is not None and saved_job.status == "running"
        else:
            assert stored is None and saved_job.status == "cancelled"
            assert saved_job.processed == 1
