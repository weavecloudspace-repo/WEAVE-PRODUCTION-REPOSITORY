"""School-wide component mark checks and bounded admin review."""

from __future__ import annotations

import uuid

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.classes.models import AcademicLevel, ArmLabel, ClassRoom
from app.modules.student_academics.assessment_repository import AssessmentRepository
from app.modules.student_academics.models import StudentAssessmentScore, StudentSubjectResult
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.student_academics.tma_score_ownership import tma_managed_score_ids
from app.modules.students.models import Student
from app.modules.subjects.models import Subject
from app.modules.tma.schemas import TMARecordedMark, TMARecordedMarksResponse

RECORDED_MARKS_CODE = "TMA_COMPONENT_HAS_RECORDED_MARKS"


def _recorded_marks(tenant_id, academic_session_id, academic_term_id, assessment_component_id):
    # Each row is a recorded mark, including an actual zero. No roster, level
    # or subject filter: an assessment component is tenant-wide for the period.
    score = StudentAssessmentScore
    result = StudentSubjectResult
    return (
        select(score.id)
        .join(
            result,
            and_(result.id == score.student_subject_result_id, result.tenant_id == score.tenant_id),
        )
        .where(
            score.tenant_id == tenant_id,
            score.assessment_component_id == assessment_component_id,
            result.academic_session_id == academic_session_id,
            result.academic_term_id == academic_term_id,
        )
    )


async def require_no_recorded_marks(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    academic_session_id: uuid.UUID,
    academic_term_id: uuid.UUID,
    assessment_component_id: uuid.UUID,
) -> None:
    """Call while holding the same academic lock as result score writes."""
    if await db.scalar(
        select(
            _recorded_marks(
                tenant_id, academic_session_id, academic_term_id, assessment_component_id
            ).exists()
        )
    ):
        raise ConflictException(
            "This assessment component already has recorded marks for this academic term.",
            payload={"code": RECORDED_MARKS_CODE},
        )


async def list_recorded_marks(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    academic_session_id: uuid.UUID,
    academic_term_id: uuid.UUID,
    assessment_component_id: uuid.UUID,
    skip: int,
    limit: int,
) -> TMARecordedMarksResponse:
    term = await StudentAcademicRepository.get_term_by_id(db, tenant_id, academic_term_id)
    if term is None or term.academic_session_id != academic_session_id:
        raise BadRequestException("Academic session and term do not match.")
    component = await AssessmentRepository.get_component(db, tenant_id, assessment_component_id)
    if component is None:
        raise BadRequestException("Assessment component not found.")
    score = StudentAssessmentScore
    result = StudentSubjectResult
    marks = _recorded_marks(
        tenant_id, academic_session_id, academic_term_id, assessment_component_id
    )
    total = await db.scalar(marks.with_only_columns(func.count()).select_from(score)) or 0
    if skip >= total:
        return TMARecordedMarksResponse(items=[], total=total, skip=skip, limit=limit)
    page = marks.order_by(score.id).offset(skip).limit(limit).subquery("recorded_mark_page")
    rows = (
        await db.execute(
            select(
                score.id.label("score_id"),
                result.id.label("result_id"),
                result.student_id,
                Student.first_name,
                Student.last_name,
                Student.admission_number,
                result.class_id,
                AcademicLevel.name.label("level_name"),
                ArmLabel.label.label("class_arm"),
                result.subject_id,
                Subject.name.label("subject_name"),
                score.score,
                result.status,
            )
            .select_from(page)
            .join(score, score.id == page.c.id)
            .join(
                result,
                and_(
                    result.id == score.student_subject_result_id,
                    result.tenant_id == score.tenant_id,
                ),
            )
            .join(Student, and_(Student.id == result.student_id, Student.tenant_id == tenant_id))
            .join(
                ClassRoom, and_(ClassRoom.id == result.class_id, ClassRoom.tenant_id == tenant_id)
            )
            .join(
                AcademicLevel,
                and_(
                    AcademicLevel.id == ClassRoom.academic_level_id,
                    AcademicLevel.tenant_id == tenant_id,
                ),
            )
            .join(
                ArmLabel,
                and_(ArmLabel.id == ClassRoom.arm_label_id, ArmLabel.tenant_id == tenant_id),
            )
            .join(Subject, and_(Subject.id == result.subject_id, Subject.tenant_id == tenant_id))
            .order_by(score.id)
        )
    ).all()
    owned = await tma_managed_score_ids(db, tenant_id, {row.score_id for row in rows})
    return TMARecordedMarksResponse(
        items=[
            TMARecordedMark(
                score_id=row.score_id,
                result_id=row.result_id,
                student_id=row.student_id,
                student_name=" ".join(filter(None, [row.first_name, row.last_name]))
                or row.admission_number,
                admission_number=row.admission_number,
                class_id=row.class_id,
                class_name=f"{row.level_name} {row.class_arm}".strip(),
                subject_id=row.subject_id,
                subject_name=row.subject_name,
                score=row.score,
                maximum_score=component.maximum_score,
                is_tma_owned=row.score_id in owned,
                status=row.status,
            )
            for row in rows
        ],
        total=total,
        skip=skip,
        limit=limit,
    )
