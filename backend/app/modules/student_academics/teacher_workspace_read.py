"""Current-assignment result reads for the teacher grading workspace only."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenException, NotFoundException
from app.modules.student_academics.assessment_repository import AssessmentRepository
from app.modules.student_academics.curriculum_models import StudentElectiveSelection
from app.modules.student_academics.curriculum_service import CurriculumResolutionService
from app.modules.student_academics.models import StudentSubjectResult, TeacherAssignment
from app.modules.student_academics.repository import (
    ResultResponseMetadata,
    StudentAcademicRepository,
)
from app.modules.student_academics.schemas import StudentSubjectResultListResponse
from app.modules.student_academics.service import StudentAcademicService
from app.modules.student_academics.tma_score_ownership import score_row_ids, tma_managed_score_ids
from app.modules.students.models import Student, StudentEnrollment
from app.modules.teachers.models import TeacherMembership


async def read_teacher_workspace_results(
    db: AsyncSession,
    teacher: TeacherMembership,
    *,
    teacher_assignment_id: UUID,
    academic_session_id: UUID,
    academic_term_id: UUID,
    skip: int = 0,
    limit: int = 100,
) -> StudentSubjectResultListResponse:
    """Authorize the current assignment, not the result's historical owner."""
    tenant_id = teacher.tenant_id
    assignment = await StudentAcademicRepository.get_teacher_assignment_by_id(
        db, tenant_id, teacher_assignment_id
    )
    if (
        assignment is None
        or not assignment.is_active
        or assignment.teacher_membership_id != teacher.id
    ):
        raise ForbiddenException("You may view results only for your current assignments.")

    session = await StudentAcademicRepository.get_academic_session_by_id(
        db, tenant_id, academic_session_id
    )
    term = await StudentAcademicRepository.get_term_by_id(db, tenant_id, academic_term_id)
    if (
        session is None
        or term is None
        or term.academic_session_id != session.id
        or not session.is_current
        or not term.is_current
    ):
        raise NotFoundException("Current academic session or term not found.")
    if (term.end_date and assignment.effective_from > term.end_date) or (
        assignment.effective_to and term.start_date and assignment.effective_to < term.start_date
    ):
        raise ForbiddenException("Teacher assignment does not overlap the current term.")

    subjects = await CurriculumResolutionService.resolve_class_subjects(
        db,
        tenant_id=tenant_id,
        class_id=assignment.class_id,
        academic_term_id=term.id,
    )
    subject = next(
        (
            item
            for item in subjects
            if item.curriculum_subject_id == assignment.curriculum_subject_id
        ),
        None,
    )
    if subject is None:
        raise ForbiddenException("Subject is not available for this class and term.")

    result = StudentSubjectResult
    enrollment = StudentEnrollment
    # Recheck effective assignment in the result query as well. The stored
    # historical assignment/membership is intentionally not a result filter.
    active_assignment = (
        select(TeacherAssignment.id)
        .where(
            TeacherAssignment.id == teacher_assignment_id,
            TeacherAssignment.tenant_id == tenant_id,
            TeacherAssignment.teacher_membership_id == teacher.id,
            TeacherAssignment.class_id == result.class_id,
            TeacherAssignment.curriculum_subject_id == result.curriculum_subject_id,
            TeacherAssignment.is_active.is_(True),
        )
        .exists()
    )
    eligible_enrollment = (
        select(enrollment.id)
        .where(
            enrollment.id == result.student_enrollment_id,
            enrollment.tenant_id == tenant_id,
            enrollment.student_id == result.student_id,
            enrollment.class_id == assignment.class_id,
            enrollment.academic_session_id == session.id,
            enrollment.is_current.is_(True),
        )
        .exists()
    )
    active_student = (
        select(Student.id)
        .where(
            Student.id == result.student_id,
            Student.tenant_id == tenant_id,
            Student.is_archived.is_(False),
        )
        .exists()
    )
    filters = [
        result.tenant_id == tenant_id,
        result.class_id == assignment.class_id,
        result.curriculum_subject_id == subject.curriculum_subject_id,
        result.subject_id == subject.subject_id,
        result.academic_session_id == session.id,
        result.academic_term_id == term.id,
        active_assignment,
        eligible_enrollment,
        active_student,
    ]
    if subject.is_elective and subject.elective_group_id is not None:
        filters.append(
            select(StudentElectiveSelection.id)
            .where(
                StudentElectiveSelection.tenant_id == tenant_id,
                StudentElectiveSelection.student_id == result.student_id,
                StudentElectiveSelection.curriculum_subject_id == subject.curriculum_subject_id,
            )
            .exists()
        )

    total = await db.scalar(select(func.count()).select_from(result).where(*filters))
    rows = list(
        (
            await db.scalars(
                select(result)
                .where(*filters)
                .order_by(result.created_at.desc(), result.id)
                .offset(skip)
                .limit(limit)
            )
        ).all()
    )
    if not rows:
        return StudentSubjectResultListResponse(items=[], total=int(total or 0))

    component_rows = await StudentAcademicRepository.list_result_component_scores_batch(
        db, tenant_id, rows
    )
    managed_ids = await tma_managed_score_ids(
        db,
        tenant_id,
        score_row_ids(pair for parts in component_rows.values() for pair in parts),
    )
    schemes = await AssessmentRepository.get_schemes_by_id(
        db, tenant_id, {row.assessment_scheme_id for row in rows}
    )
    metadata = await StudentAcademicRepository.get_result_listing_metadata(
        db, tenant_id, {row.id for row in rows}
    )
    items = [
        StudentAcademicService._assemble_result_response(
            row,
            metadata.get(row.id, ResultResponseMetadata()),
            component_rows.get(row.id, []),
            schemes.get(row.assessment_scheme_id),
            managed_ids,
        )
        for row in rows
    ]
    return StudentSubjectResultListResponse(items=items, total=int(total or 0))
