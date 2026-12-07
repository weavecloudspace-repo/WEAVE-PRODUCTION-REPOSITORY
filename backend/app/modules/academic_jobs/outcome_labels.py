"""Resolve current display names for a bounded, tenant-authorized job outcome page."""

from collections.abc import Sequence

from sqlalchemy import and_, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.academic_jobs.schemas import AcademicJobOutcome
from app.modules.report_cards.comment_models import StudentTermTeacherComment
from app.modules.report_cards.models import ReportCard
from app.modules.student_academics.models import StudentSubjectResult
from app.modules.students.models import Student
from app.modules.subjects.models import Subject


async def label_outcomes(
    db: AsyncSession,
    job: AcademicJob,
    items: Sequence[AcademicJobItem],
) -> list[AcademicJobOutcome]:
    if not items:
        return []
    ids = [item.target_id for item in items]
    tenant_id = job.tenant_id
    student_fields = (Student.first_name, Student.last_name, Student.admission_number)
    if job.kind.startswith("result."):
        stmt = (
            select(StudentSubjectResult.id, *student_fields, Subject.name)
            .select_from(StudentSubjectResult)
            .join(
                Student,
                and_(Student.id == StudentSubjectResult.student_id, Student.tenant_id == tenant_id),
            )
            .outerjoin(
                Subject,
                and_(Subject.id == StudentSubjectResult.subject_id, Subject.tenant_id == tenant_id),
            )
            .where(StudentSubjectResult.id.in_(ids), StudentSubjectResult.tenant_id == tenant_id)
        )
    elif job.kind in ("report.generate", "teacher_comment.draft"):
        stmt = select(Student.id, *student_fields, literal(None)).where(
            Student.id.in_(ids), Student.tenant_id == tenant_id
        )
    elif job.kind == "teacher_comment.submit":
        stmt = (
            select(StudentTermTeacherComment.id, *student_fields, literal(None))
            .select_from(StudentTermTeacherComment)
            .join(
                Student,
                and_(
                    Student.id == StudentTermTeacherComment.student_id,
                    Student.tenant_id == tenant_id,
                ),
            )
            .where(
                StudentTermTeacherComment.id.in_(ids),
                StudentTermTeacherComment.tenant_id == tenant_id,
                StudentTermTeacherComment.teacher_membership_id == job.actor_id,
                StudentTermTeacherComment.class_id == job.class_id,
                StudentTermTeacherComment.academic_session_id == job.academic_session_id,
                StudentTermTeacherComment.academic_term_id == job.academic_term_id,
            )
        )
    else:
        stmt = (
            select(ReportCard.id, *student_fields, literal(None))
            .select_from(ReportCard)
            .join(
                Student,
                and_(Student.id == ReportCard.student_id, Student.tenant_id == tenant_id),
            )
            .where(ReportCard.id.in_(ids), ReportCard.tenant_id == tenant_id)
        )

    labels = {
        target_id: {
            "student_name": " ".join(
                part.strip() for part in (first, last) if part and part.strip()
            )
            or None,
            "admission_number": admission,
            "subject_name": subject,
        }
        for target_id, first, last, admission, subject in await db.execute(stmt)
    }
    return [
        AcademicJobOutcome.model_validate(item).model_copy(update=labels.get(item.target_id))
        for item in items
    ]
