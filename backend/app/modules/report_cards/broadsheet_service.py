"""Read-only, class-teacher-scoped view of finalized result evidence."""

from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundException
from app.modules.classes.models import AcademicLevel, ArmLabel, ClassRoom
from app.modules.report_cards.comment_schemas import (
    TeacherBroadsheetComponent,
    TeacherBroadsheetMark,
    TeacherBroadsheetResponse,
    TeacherBroadsheetStudentResult,
    TeacherBroadsheetSubject,
    TeacherBroadsheetSubjectResult,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.student_academics.models import (
    AcademicResultStatus,
    AcademicSession,
    AcademicTerm,
    AssessmentComponent,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.modules.students.models import Student, StudentEnrollment
from app.modules.subjects.models import Subject
from app.modules.teachers.models import TeacherMembership


class TeacherBroadsheetService:
    @staticmethod
    async def read(
        db: AsyncSession,
        *,
        teacher: TeacherMembership,
        class_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        student_id: UUID | None = None,
        student_ids: list[UUID] | None = None,
    ) -> TeacherBroadsheetResponse | TeacherBroadsheetStudentResult:
        await ReportCommentService._require_class_teacher_capability(db, teacher, class_id=class_id)
        tenant_id = teacher.tenant_id
        period = (
            await db.execute(
                select(
                    AcademicSession.name.label("session_name"), AcademicTerm.name.label("term_name")
                )
                .join(AcademicSession, AcademicSession.id == AcademicTerm.academic_session_id)
                .where(
                    AcademicSession.tenant_id == tenant_id,
                    AcademicSession.id == academic_session_id,
                    AcademicTerm.tenant_id == tenant_id,
                    AcademicTerm.id == academic_term_id,
                )
            )
        ).one_or_none()
        if period is None:
            raise NotFoundException("Academic term not found in this session.")

        # Repeat the live class/tenant authorization on the query that returns marks.
        # Do not use cached readiness or a supplied student ID as proof of access.
        scoped_students = (
            select(
                Student.id.label("student_id"),
                Student.first_name,
                Student.last_name,
                Student.admission_number,
                AcademicLevel.name.label("level_name"),
                ArmLabel.label.label("arm_label"),
            )
            .select_from(StudentEnrollment)
            .join(Student, Student.id == StudentEnrollment.student_id)
            .join(ClassRoom, ClassRoom.id == StudentEnrollment.class_id)
            .join(AcademicLevel, AcademicLevel.id == ClassRoom.academic_level_id)
            .join(ArmLabel, ArmLabel.id == ClassRoom.arm_label_id)
            .where(
                StudentEnrollment.tenant_id == tenant_id,
                StudentEnrollment.academic_session_id == academic_session_id,
                StudentEnrollment.class_id == class_id,
                StudentEnrollment.is_current.is_(True),
                Student.tenant_id == tenant_id,
                Student.is_archived.is_(False),
                ClassRoom.tenant_id == tenant_id,
                ClassRoom.teacher_membership_id == teacher.id,
                ClassRoom.is_active.is_(True),
                ClassRoom.archived_at.is_(None),
                AcademicLevel.tenant_id == tenant_id,
                ArmLabel.tenant_id == tenant_id,
            )
        )
        if student_id is not None:
            scoped_students = scoped_students.where(Student.id == student_id)

        else:
            scoped_students = scoped_students.where(Student.id.in_(student_ids or []))

        roster = scoped_students.subquery()
        results = (
            select(
                StudentSubjectResult.id,
                StudentSubjectResult.student_id,
                StudentSubjectResult.assessment_scheme_id,
                StudentSubjectResult.curriculum_subject_id,
                Subject.id.label("subject_id"),
                Subject.name.label("subject_name"),
                StudentSubjectResult.total_score,
                StudentSubjectResult.grade,
            )
            .join(Subject, Subject.id == StudentSubjectResult.subject_id)
            .where(
                Subject.tenant_id == tenant_id,
                StudentSubjectResult.tenant_id == tenant_id,
                StudentSubjectResult.class_id == class_id,
                StudentSubjectResult.academic_session_id == academic_session_id,
                StudentSubjectResult.academic_term_id == academic_term_id,
                StudentSubjectResult.status == AcademicResultStatus.LOCKED,
            )
        )
        if student_id is not None:
            results = results.where(StudentSubjectResult.student_id == student_id)
        else:
            results = results.where(StudentSubjectResult.student_id.in_(student_ids or []))
        results = results.subquery()
        result_join = results.c.student_id == roster.c.student_id
        if student_id is None:
            rows = (
                await db.execute(
                    select(
                        results.c.student_id,
                        results.c.subject_id,
                        results.c.curriculum_subject_id,
                        results.c.subject_name,
                        results.c.total_score,
                        results.c.grade,
                    )
                    .select_from(roster)
                    .join(results, result_join)
                    .order_by(
                        results.c.subject_name,
                        results.c.curriculum_subject_id,
                        results.c.student_id,
                    )
                )
            ).all()
            subjects = {
                row.curriculum_subject_id: TeacherBroadsheetSubject(
                    curriculum_subject_id=row.curriculum_subject_id,
                    subject_id=row.subject_id,
                    subject_name=row.subject_name,
                )
                for row in rows
            }
            return TeacherBroadsheetResponse(
                subjects=list(subjects.values()),
                marks=[
                    TeacherBroadsheetMark(
                        student_id=row.student_id,
                        curriculum_subject_id=row.curriculum_subject_id,
                        score=row.total_score,
                        grade=row.grade,
                    )
                    for row in rows
                ],
            )

        rows = (
            await db.execute(
                select(
                    roster,
                    results,
                    AssessmentComponent.name.label("component_name"),
                    AssessmentComponent.maximum_score,
                    StudentAssessmentScore.score,
                )
                .select_from(roster)
                .outerjoin(results, result_join)
                .outerjoin(
                    StudentAssessmentScore,
                    and_(
                        StudentAssessmentScore.tenant_id == tenant_id,
                        StudentAssessmentScore.student_subject_result_id == results.c.id,
                    ),
                )
                .outerjoin(
                    AssessmentComponent,
                    and_(
                        AssessmentComponent.tenant_id == tenant_id,
                        AssessmentComponent.id == StudentAssessmentScore.assessment_component_id,
                        AssessmentComponent.assessment_scheme_id == results.c.assessment_scheme_id,
                    ),
                )
                .order_by(results.c.subject_name, results.c.id, AssessmentComponent.position)
            )
        ).all()
        if not rows:
            raise NotFoundException("Student not found in this class and academic session.")
        student = rows[0]
        subjects: dict[UUID, TeacherBroadsheetSubjectResult] = {}
        for row in rows:
            if row.id is None:
                continue
            subject = subjects.setdefault(
                row.id,
                TeacherBroadsheetSubjectResult(
                    result_id=row.id,
                    curriculum_subject_id=row.curriculum_subject_id,
                    subject_id=row.subject_id,
                    subject_name=row.subject_name,
                    score=row.total_score,
                    grade=row.grade,
                    components=[],
                ),
            )
            if row.component_name is not None:
                subject.components.append(
                    TeacherBroadsheetComponent(
                        name=row.component_name,
                        score=row.score,
                        maximum_score=row.maximum_score,
                    )
                )
        return TeacherBroadsheetStudentResult(
            student_name=" ".join(part for part in (student.first_name, student.last_name) if part)
            or student.admission_number,
            admission_number=student.admission_number,
            class_name=f"{student.level_name} {student.arm_label}".strip(),
            academic_session_name=period.session_name,
            academic_term_name=period.term_name.value,
            results=list(subjects.values()),
        )
