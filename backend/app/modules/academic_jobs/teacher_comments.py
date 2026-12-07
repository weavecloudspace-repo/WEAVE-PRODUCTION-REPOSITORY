"""Create only missing class-teacher draft comments from current grade evidence."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, union
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundException
from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
    StudentTermTeacherComment,
    TeacherCommentOverride,
    TeacherCommentStatus,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.overview_batch import _enrollments, resolve_result_readiness_batch
from app.modules.student_academics.models import AcademicTerm, AcademicTermStatus
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.students.models import Student, StudentEnrollment
from app.modules.teachers.models import TeacherMembership
from app.modules.tma.academic_guard import TMAAcademicGuard

KIND = "teacher_comment.draft"


class TeacherCommentDraftScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: UUID
    academic_session_id: UUID
    academic_term_id: UUID


class TeacherCommentJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    kind: Literal["teacher_comment.draft"]
    payload: TeacherCommentDraftScope


class TeacherCommentJobCapability(BaseModel):
    can_view: bool
    enabled: bool


async def validate_scope(
    db: AsyncSession, teacher: TeacherMembership, scope: TeacherCommentDraftScope
) -> None:
    await ReportCommentService._require_class_teacher_capability(
        db, teacher, class_id=scope.class_id
    )
    term_id = await db.scalar(
        select(AcademicTerm.id).where(
            AcademicTerm.id == scope.academic_term_id,
            AcademicTerm.tenant_id == teacher.tenant_id,
            AcademicTerm.academic_session_id == scope.academic_session_id,
            AcademicTerm.status == AcademicTermStatus.OPEN,
        )
    )
    if term_id is None:
        raise NotFoundException("An open academic term in the selected session is required.")


async def select_targets(
    db: AsyncSession, teacher: TeacherMembership, scope: TeacherCommentDraftScope
) -> list[UUID]:
    await validate_scope(db, teacher, scope)
    return list(
        await db.scalars(
            select(StudentEnrollment.student_id)
            .join(Student, Student.id == StudentEnrollment.student_id)
            .where(
                StudentEnrollment.tenant_id == teacher.tenant_id,
                StudentEnrollment.academic_session_id == scope.academic_session_id,
                StudentEnrollment.class_id == scope.class_id,
                StudentEnrollment.is_current.is_(True),
                Student.tenant_id == teacher.tenant_id,
                Student.is_archived.is_(False),
            )
            .order_by(StudentEnrollment.student_id)
        )
    )


async def execute_batch(
    db: AsyncSession,
    teacher: TeacherMembership,
    scope: TeacherCommentDraftScope,
    target_ids: list[UUID],
) -> dict[UUID, str | None]:
    await ensure_academic_write_window(db, tenant_id=teacher.tenant_id)
    await TMAAcademicGuard.lock(db, teacher.tenant_id)
    await validate_scope(db, teacher, scope)

    ids = set(target_ids)
    tenant_id = teacher.tenant_id
    enrollments = await _enrollments(db, tenant_id, ids, scope.academic_session_id)
    active_students = set(
        await db.scalars(
            select(Student.id).where(
                Student.tenant_id == tenant_id, Student.id.in_(ids), Student.is_archived.is_(False)
            )
        )
    )
    in_class = {
        student_id
        for student_id, enrollment in enrollments.items()
        if enrollment.class_id == scope.class_id and student_id in active_students
    }
    outcomes: dict[UUID, str | None] = {
        student_id: "The student no longer belongs to this class." for student_id in ids - in_class
    }
    if not in_class:
        return outcomes

    # Do not put a draft alongside any prior comment or admin override for this period.
    existing = set(
        await db.scalars(
            union(
                *(
                    select(model.student_id).where(
                        model.tenant_id == tenant_id,
                        model.academic_session_id == scope.academic_session_id,
                        model.academic_term_id == scope.academic_term_id,
                        model.student_id.in_(in_class),
                    )
                    for model in (StudentTermTeacherComment, TeacherCommentOverride)
                )
            )
        )
    )
    for student_id in existing:
        outcomes[student_id] = "A comment or admin override already exists."

    remaining = in_class - existing
    if not remaining:
        return outcomes

    snapshots, scales = await resolve_result_readiness_batch(
        db,
        tenant_id=tenant_id,
        student_ids=remaining,
        academic_session_id=scope.academic_session_id,
        academic_term_id=scope.academic_term_id,
        enrollments=enrollments,
        use_cache=False,
        skip_unresolvable=True,
    )
    grades = {scale.id: scale.grade for scale in scales}
    templates = list(
        await db.scalars(
            select(CommentTemplate)
            .where(
                CommentTemplate.tenant_id == tenant_id,
                CommentTemplate.status == CommentTemplateStatus.ACTIVE,
                *ReportCommentService._owner_filters(CommentTemplateOwnerType.TEACHER, teacher.id),
            )
            .order_by(CommentTemplate.id)
            .with_for_update(read=True)
        )
    )
    rows: dict[UUID, dict[str, object]] = {}
    for student_id in sorted(remaining):
        snapshot = snapshots.get(student_id)
        if (
            snapshot is None
            or not snapshot.complete
            or snapshot.performance_percentage is None
            or snapshot.grading_scale_id not in grades
        ):
            outcomes[student_id] = "All expected results must be finalized and locked."
            continue
        score = snapshot.performance_percentage
        matches = [item for item in templates if item.minimum_score <= score <= item.maximum_score]
        defaults = [item for item in matches if item.is_default]
        if not defaults:
            outcomes[student_id] = "No default teacher comment matches this performance."
            continue
        if (
            len(defaults) != 1
            or len({(item.minimum_score, item.maximum_score) for item in matches}) != 1
        ):
            outcomes[student_id] = "Resolve the matching teacher comment template ranges."
            continue
        template = defaults[0]
        rows[student_id] = {
            "tenant_id": tenant_id,
            "student_id": student_id,
            "student_enrollment_id": enrollments[student_id].id,
            "class_id": scope.class_id,
            "academic_session_id": scope.academic_session_id,
            "academic_term_id": scope.academic_term_id,
            "teacher_membership_id": teacher.id,
            "average_snapshot": score,
            "grade_snapshot": grades[snapshot.grading_scale_id],
            "comment_text": template.text,
            "source_template_id": template.id,
            "status": TeacherCommentStatus.DRAFT,
            "submitted_at": None,
        }
    if rows:
        # Share the worker's transaction with job-item checkpoints. A newly
        # written manual comment is preserved even on a unique-key collision.
        created = set(
            await db.scalars(
                insert(StudentTermTeacherComment)
                .values(list(rows.values()))
                .on_conflict_do_nothing(constraint="uq_student_term_teacher_comment_context")
                .returning(StudentTermTeacherComment.student_id)
            )
        )
        for student_id in rows:
            outcomes[student_id] = None if student_id in created else "A comment already exists."
    # Drafts do not change an effective submitted comment or any report snapshot.
    return outcomes
