"""Scoped reconciliation for mutations to the active curriculum."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.classes.models import ClassRoom
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import StudentTermTeacherComment, TeacherCommentStatus
from app.modules.report_cards.comment_service import ReportCommentService, TeacherCommentReadState
from app.modules.report_cards.overview_batch import resolve_result_readiness_batch
from app.modules.student_academics.models import (
    AcademicSession,
    AcademicSessionStatus,
    AcademicTerm,
    AcademicTermStatus,
)
from app.modules.students.models import Student, StudentEnrollment


async def reconcile_current_curriculum_change(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    level_id: UUID | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
) -> None:
    """Run under the caller's existing academic lifecycle lock, before commit.

    Only current, open academic evidence is reconciled here. Do not rewrite
    old placements, old authorship, or historical/published report snapshots.
    """
    if (level_id is None) == (class_id is None):
        raise ValueError("Provide exactly one curriculum scope.")
    ReportReadinessCache.defer_tenant_invalidation(db, tenant_id)
    term_filters = [
        AcademicTerm.tenant_id == tenant_id,
        AcademicTerm.is_current.is_(True),
        AcademicTerm.status == AcademicTermStatus.OPEN,
        AcademicSession.tenant_id == tenant_id,
        AcademicSession.is_current.is_(True),
        AcademicSession.status == AcademicSessionStatus.OPEN,
    ]
    if term_id is not None:
        term_filters.append(AcademicTerm.id == term_id)
    term = (
        await db.execute(
            select(AcademicTerm)
            .join(AcademicSession, AcademicSession.id == AcademicTerm.academic_session_id)
            .where(*term_filters)
        )
    ).scalar_one_or_none()
    if term is None:
        return

    comment = StudentTermTeacherComment
    scope = (
        ClassRoom.academic_level_id == level_id
        if level_id is not None
        else ClassRoom.id == class_id
    )
    pairs = (
        await db.execute(
            select(comment, StudentEnrollment)
            .join(StudentEnrollment, StudentEnrollment.id == comment.student_enrollment_id)
            .join(Student, Student.id == comment.student_id)
            .join(ClassRoom, ClassRoom.id == StudentEnrollment.class_id)
            .where(
                comment.tenant_id == tenant_id,
                comment.academic_session_id == term.academic_session_id,
                comment.academic_term_id == term.id,
                comment.status == TeacherCommentStatus.SUBMITTED,
                StudentEnrollment.tenant_id == tenant_id,
                StudentEnrollment.student_id == comment.student_id,
                StudentEnrollment.academic_session_id == term.academic_session_id,
                StudentEnrollment.is_current.is_(True),
                Student.tenant_id == tenant_id,
                Student.is_archived.is_(False),
                ClassRoom.tenant_id == tenant_id,
                ClassRoom.id == comment.class_id,
                ClassRoom.is_active.is_(True),
                ClassRoom.archived_at.is_(None),
                ClassRoom.teacher_membership_id == comment.teacher_membership_id,
                scope,
            )
        )
    ).all()
    if not pairs:
        return
    enrollments = {enrollment.student_id: enrollment for _, enrollment in pairs}
    snapshots, scales = await resolve_result_readiness_batch(
        db,
        tenant_id=tenant_id,
        student_ids=set(enrollments),
        academic_session_id=term.academic_session_id,
        academic_term_id=term.id,
        enrollments=enrollments,
        use_cache=False,
        skip_unresolvable=True,
    )
    grades = {scale.id: scale.grade for scale in scales}
    stale = []
    for saved, enrollment in pairs:
        snapshot = snapshots[enrollment.student_id]
        grade = (
            grades.get(snapshot.grading_scale_id) if snapshot.grading_scale_id is not None else None
        )
        if TeacherCommentReadState(enrollment, snapshot, grade, saved).stale_submission:
            stale.append(saved)
    await ReportCommentService._mark_confirmed_stale(db, tenant_id=tenant_id, comments=stale)
