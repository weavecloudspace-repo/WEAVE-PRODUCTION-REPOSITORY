"""Page-wide reads for the administrative readiness overview.

Single-student generation and comment workflows retain their existing authority.
The batch result derivation is also shared with class-teacher reads.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictException, NotFoundException
from app.modules.classes.models import ClassRoom
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
    StudentTermTeacherComment,
    TeacherCommentOverride,
    TeacherCommentStatus,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.performance_service import calculate_report_performance
from app.modules.report_cards.readiness_service import (
    ReportReadinessService,
    StudentResultReadiness,
)
from app.modules.student_academics.curriculum_service import (
    CurriculumResolutionService,
    ResolvedCurriculumSubject,
)
from app.modules.student_academics.models import (
    AcademicResultStatus,
    GradingScale,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.students.models import StudentEnrollment
from app.modules.subjects.models import Subject
from app.modules.tenant_admins.models import TenantAdmin


@dataclass(frozen=True, slots=True)
class OverviewStudentReadiness:
    result: StudentResultReadiness
    teacher_status: str
    principal_available: bool


async def _enrollments(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    student_ids: set[uuid.UUID],
    session_id: uuid.UUID,
) -> dict[uuid.UUID, StudentEnrollment]:
    if not student_ids:
        return {}
    rows = (
        await db.execute(
            select(StudentEnrollment)
            .where(
                StudentEnrollment.tenant_id == tenant_id,
                StudentEnrollment.student_id.in_(student_ids),
                StudentEnrollment.academic_session_id == session_id,
                StudentEnrollment.is_current.is_(True),
            )
            .execution_options(populate_existing=True)
        )
    ).scalars()
    output: dict[uuid.UUID, StudentEnrollment] = {}
    for row in rows:
        if row.student_id in output:
            raise MultipleResultsFound("Multiple authoritative enrollments for a student.")
        output[row.student_id] = row
    return output


async def _expected_curricula(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    student_ids: set[uuid.UUID],
    session_id: uuid.UUID,
    term_id: uuid.UUID,
    enrollments: dict[uuid.UUID, StudentEnrollment],
    *,
    skip_unresolvable: bool = False,
) -> dict[uuid.UUID, list[ResolvedCurriculumSubject]]:
    term = await CurriculumResolutionService._term(
        db, tenant_id=tenant_id, academic_term_id=term_id
    )
    if term.academic_session_id != session_id:
        enrollments = await _enrollments(db, tenant_id, student_ids, term.academic_session_id)
    class_by_student: dict[uuid.UUID, uuid.UUID] = {}
    for student_id in student_ids:
        enrollment = enrollments.get(student_id)
        if enrollment is None or enrollment.class_id is None:
            raise ConflictException(
                "Student enrollment and class placement are required for curriculum resolution."
            )
        class_by_student[student_id] = enrollment.class_id
    curricula = await CurriculumResolutionService.resolve_classes_subjects(
        db,
        tenant_id=tenant_id,
        class_ids=set(class_by_student.values()),
        academic_term_id=term_id,
        skip_unresolvable=skip_unresolvable,
    )
    electives = {
        item.curriculum_subject_id
        for subjects in curricula.values()
        for item in subjects
        if item.is_elective
    }
    participation: set[tuple[uuid.UUID, uuid.UUID]] = set()
    if electives:
        rows = await db.execute(
            select(StudentSubjectResult.student_id, StudentSubjectResult.curriculum_subject_id)
            .join(
                StudentAssessmentScore,
                StudentAssessmentScore.student_subject_result_id == StudentSubjectResult.id,
            )
            .where(
                StudentSubjectResult.tenant_id == tenant_id,
                StudentSubjectResult.student_id.in_(student_ids),
                StudentSubjectResult.academic_term_id == term_id,
                StudentSubjectResult.curriculum_subject_id.in_(electives),
                StudentAssessmentScore.tenant_id == tenant_id,
                StudentAssessmentScore.score.is_not(None),
            )
            .distinct()
        )
        participation = {(student_id, curriculum_id) for student_id, curriculum_id in rows.all()}
    return {
        student_id: [
            item
            for item in curricula[class_id]
            if not item.is_elective or (student_id, item.curriculum_subject_id) in participation
        ]
        for student_id, class_id in class_by_student.items()
    }


async def _cold_snapshots(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    session_id: uuid.UUID,
    term_id: uuid.UUID,
    student_ids: set[uuid.UUID],
    enrollments: dict[uuid.UUID, StudentEnrollment],
    scales: list[GradingScale],
    *,
    skip_unresolvable: bool = False,
) -> dict[uuid.UUID, StudentResultReadiness]:
    if not student_ids:
        return {}
    expected = await _expected_curricula(
        db,
        tenant_id,
        student_ids,
        session_id,
        term_id,
        enrollments,
        **({"skip_unresolvable": True} if skip_unresolvable else {}),
    )
    with_subjects = {student_id for student_id, subjects in expected.items() if subjects}
    by_student: dict[uuid.UUID, list[StudentSubjectResult]] = {}
    if with_subjects:
        rows = (
            await db.execute(
                select(StudentSubjectResult)
                .where(
                    StudentSubjectResult.tenant_id == tenant_id,
                    StudentSubjectResult.student_id.in_(with_subjects),
                    StudentSubjectResult.academic_session_id == session_id,
                    StudentSubjectResult.academic_term_id == term_id,
                    StudentSubjectResult.status == AcademicResultStatus.LOCKED,
                )
                .order_by(
                    StudentSubjectResult.student_id,
                    StudentSubjectResult.created_at.desc(),
                )
            )
        ).scalars()
        for result in rows:
            student_results = by_student.setdefault(result.student_id, [])
            # Preserve the existing single-student resolver's result window.
            if len(student_results) < 500:
                student_results.append(result)

    locked: dict[uuid.UUID, list[StudentSubjectResult]] = {}
    missing: dict[uuid.UUID, list[uuid.UUID]] = {}
    complete_results: list[StudentSubjectResult] = []
    for student_id, subjects in expected.items():
        by_curriculum = {row.curriculum_subject_id: row for row in by_student.get(student_id, [])}
        locked[student_id] = []
        missing[student_id] = []
        for item in subjects:
            result = by_curriculum.get(item.curriculum_subject_id)
            if result is None:
                missing[student_id].append(item.subject_id)
            else:
                locked[student_id].append(result)
        if subjects and not missing[student_id]:
            complete_results.extend(locked[student_id])

    missing_ids = {subject_id for ids in missing.values() for subject_id in ids}
    subject_names: dict[uuid.UUID, str] = {}
    if missing_ids:
        rows = await db.execute(
            select(Subject.id, Subject.name).where(
                Subject.tenant_id == tenant_id,
                Subject.id.in_(missing_ids),
            )
        )
        subject_names = dict(rows.all())
    scores = await StudentAcademicRepository.list_result_component_scores_batch(
        db, tenant_id, complete_results
    )

    snapshots: dict[uuid.UUID, StudentResultReadiness] = {}
    for student_id, subjects in expected.items():
        percentage = None
        scale = None
        if subjects and not missing[student_id]:
            performance = calculate_report_performance(locked[student_id], scores)
            if performance is not None:
                percentage = performance.percentage
                matches = [
                    item
                    for item in scales
                    if item.is_active and item.min_score <= percentage <= item.max_score
                ]
                if len(matches) > 1:
                    raise MultipleResultsFound("Overlapping active grading scales.")
                scale = matches[0] if matches else None
        snapshots[student_id] = StudentResultReadiness(
            expected_count=len(subjects),
            locked_count=len(locked[student_id]),
            missing_subject_names=tuple(
                subject_names.get(subject_id, str(subject_id)) for subject_id in missing[student_id]
            ),
            performance_percentage=percentage,
            grading_scale_id=scale.id if scale is not None else None,
            overall_grade=scale.grade if scale is not None else None,
        )
    return snapshots


def _principal_available(
    snapshot: StudentResultReadiness, templates: list[CommentTemplate]
) -> bool:
    score = snapshot.performance_percentage
    if score is None:
        return False
    matches = [row for row in templates if row.minimum_score <= score <= row.maximum_score]
    if not matches:
        return False
    ranges = {(row.minimum_score, row.maximum_score) for row in matches}
    if len(ranges) > 1:
        raise ConflictException(
            "Overlapping active performance comment ranges exist. Resolve the range configuration."
        )
    if sum(row.is_default for row in matches) != 1:
        raise ConflictException(
            "Every active performance range must have exactly one default comment."
        )
    return True


async def _teacher_statuses(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    session_id: uuid.UUID,
    term_id: uuid.UUID,
    snapshots: dict[uuid.UUID, StudentResultReadiness],
    enrollments: dict[uuid.UUID, StudentEnrollment],
    scales: list[GradingScale],
) -> dict[uuid.UUID, str]:
    class_ids = {row.class_id for row in enrollments.values() if row.class_id is not None}
    classrooms: dict[uuid.UUID, ClassRoom] = {}
    if class_ids:
        rows = (
            await db.execute(
                select(ClassRoom).where(
                    ClassRoom.tenant_id == tenant_id, ClassRoom.id.in_(class_ids)
                )
            )
        ).scalars()
        classrooms = {row.id: row for row in rows}

    contexts: dict[uuid.UUID, tuple[StudentEnrollment, ClassRoom]] = {}
    statuses = dict.fromkeys(snapshots, "missing")
    for student_id in snapshots:
        enrollment = enrollments.get(student_id)
        if enrollment is None or enrollment.class_id is None:
            continue
        classroom = classrooms.get(enrollment.class_id)
        if classroom is None:
            raise NotFoundException("Student class not found.")
        contexts[student_id] = (enrollment, classroom)
    if not contexts:
        return statuses

    enrollment_ids = {enrollment.id for enrollment, _ in contexts.values()}
    overrides = (
        await db.execute(
            select(TeacherCommentOverride)
            .where(
                TeacherCommentOverride.tenant_id == tenant_id,
                TeacherCommentOverride.student_id.in_(contexts),
                TeacherCommentOverride.student_enrollment_id.in_(enrollment_ids),
                TeacherCommentOverride.academic_session_id == session_id,
                TeacherCommentOverride.academic_term_id == term_id,
            )
            .order_by(TeacherCommentOverride.created_at.desc())
        )
    ).scalars()
    overridden: set[uuid.UUID] = set()
    for row in overrides:
        enrollment, classroom = contexts[row.student_id]
        if row.student_enrollment_id == enrollment.id and row.class_id == classroom.id:
            overridden.add(row.student_id)
            statuses[row.student_id] = "submitted_or_overridden"

    pending = {
        student_id: (enrollment, classroom)
        for student_id, (enrollment, classroom) in contexts.items()
        if student_id not in overridden and classroom.teacher_membership_id is not None
    }
    if not pending:
        return statuses
    comments = (
        await db.execute(
            select(StudentTermTeacherComment)
            .where(
                StudentTermTeacherComment.tenant_id == tenant_id,
                StudentTermTeacherComment.student_id.in_(pending),
                StudentTermTeacherComment.student_enrollment_id.in_(
                    {enrollment.id for enrollment, _ in pending.values()}
                ),
                StudentTermTeacherComment.academic_session_id == session_id,
                StudentTermTeacherComment.academic_term_id == term_id,
                StudentTermTeacherComment.status == TeacherCommentStatus.SUBMITTED,
            )
            .order_by(StudentTermTeacherComment.submitted_at.desc())
        )
    ).scalars()
    latest: dict[uuid.UUID, StudentTermTeacherComment] = {}
    for comment in comments:
        enrollment, classroom = pending[comment.student_id]
        if (
            comment.student_enrollment_id == enrollment.id
            and comment.class_id == classroom.id
            and comment.teacher_membership_id == classroom.teacher_membership_id
        ):
            latest.setdefault(comment.student_id, comment)

    scales_by_id = {row.id: row for row in scales}
    stale: list[StudentTermTeacherComment] = []
    for student_id in pending:
        statuses[student_id] = "needs_review"
        comment = latest.get(student_id)
        if comment is None:
            continue
        snapshot = snapshots[student_id]
        scale = scales_by_id.get(snapshot.grading_scale_id) if snapshot.grading_scale_id else None
        if (
            not snapshot.complete
            or snapshot.performance_percentage is None
            or snapshot.performance_percentage != comment.average_snapshot
            or scale is None
            or scale.grade != comment.grade_snapshot
        ):
            comment.status = TeacherCommentStatus.NEEDS_REVIEW
            stale.append(comment)
        else:
            statuses[student_id] = "submitted_or_overridden"
    if stale:
        db.add_all(stale)
        await db.flush()
    return statuses


async def resolve_result_readiness_batch(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    student_ids: set[uuid.UUID],
    academic_session_id: uuid.UUID,
    academic_term_id: uuid.UUID,
    enrollments: dict[uuid.UUID, StudentEnrollment],
    use_cache: bool = True,
    skip_unresolvable: bool = False,
) -> tuple[dict[uuid.UUID, StudentResultReadiness], list[GradingScale]]:
    """Share readiness derivation and existing Redis keys across overview and teacher reads."""
    if not student_ids:
        return {}, []
    cache_context = {
        "tenant_id": tenant_id,
        "academic_session_id": academic_session_id,
        "academic_term_id": academic_term_id,
    }
    cached = (
        await ReportReadinessCache.get_many(student_ids=student_ids, **cache_context)
        if use_cache
        else {}
    )
    snapshots: dict[uuid.UUID, StudentResultReadiness] = {}
    for student_id, payload in cached.items():
        try:
            snapshots[student_id] = ReportReadinessService.snapshot_from_cache(payload)
        except (ValueError, TypeError, ArithmeticError):
            continue
    scales = list(
        (
            await db.execute(select(GradingScale).where(GradingScale.tenant_id == tenant_id))
        ).scalars()
    )
    cold = await _cold_snapshots(
        db,
        tenant_id,
        academic_session_id,
        academic_term_id,
        student_ids - snapshots.keys(),
        enrollments,
        scales,
        **({"skip_unresolvable": True} if skip_unresolvable else {}),
    )
    if use_cache:
        await ReportReadinessCache.set_many(
            {key: ReportReadinessService.snapshot_payload(value) for key, value in cold.items()},
            **cache_context,
        )
    snapshots.update(cold)
    return snapshots, scales


class ReportOverviewBatch:
    @staticmethod
    async def resolve(
        db: AsyncSession,
        actor: TenantAdmin,
        *,
        student_ids: set[uuid.UUID],
        academic_session_id: uuid.UUID,
        academic_term_id: uuid.UUID,
    ) -> dict[uuid.UUID, OverviewStudentReadiness]:
        if not student_ids:
            return {}
        tenant_id = actor.tenant_id
        enrollments = await _enrollments(db, tenant_id, student_ids, academic_session_id)
        snapshots, scales = await resolve_result_readiness_batch(
            db,
            tenant_id=tenant_id,
            student_ids=student_ids,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
            enrollments=enrollments,
        )
        statuses = await _teacher_statuses(
            db, tenant_id, academic_session_id, academic_term_id, snapshots, enrollments, scales
        )
        templates: list[CommentTemplate] = []
        if any(row.performance_percentage is not None for row in snapshots.values()):
            templates = list(
                (
                    await db.execute(
                        select(CommentTemplate).where(
                            CommentTemplate.tenant_id == tenant_id,
                            CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                            *ReportCommentService._owner_filters(
                                CommentTemplateOwnerType.TENANT_ADMIN, actor.id
                            ),
                        )
                    )
                ).scalars()
            )
        return {
            student_id: OverviewStudentReadiness(
                result=snapshot,
                teacher_status=statuses[student_id],
                principal_available=_principal_available(snapshot, templates),
            )
            for student_id, snapshot in snapshots.items()
        }
