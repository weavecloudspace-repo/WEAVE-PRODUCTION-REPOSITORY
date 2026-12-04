"""Verify the school-wide TMA recorded-marks gate on PostgreSQL."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.exceptions import ConflictException
from app.modules.student_academics.curriculum_models import CurriculumSubject
from app.modules.student_academics.models import (
    AcademicResultStatus,
    AssessmentComponent,
    StudentAssessmentScore,
    StudentSubjectResult,
    TeacherAssignment,
)
from app.modules.subjects.models import Subject
from app.modules.tma.assignment_service import TMAAssignmentService
from app.modules.tma.lifecycle_service import TMALifecycleService
from app.modules.tma.models import TMAAssignmentStatus
from app.modules.tma.recorded_marks_repository import (
    RECORDED_MARKS_CODE,
    list_recorded_marks,
    require_no_recorded_marks,
)
from app.modules.tma.schemas import TMAAssignmentCreate
from tests.integration.tma.test_query_batching import select_queries


def scope(w, component=None):
    return {
        "tenant_id": w.tenant.id,
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
        "assessment_component_id": (component or w.component).id,
    }


def creation(w):
    return TMAAssignmentCreate(
        **{key: value for key, value in scope(w).items() if key != "tenant_id"},
        academic_level_id=w.level.id,
        curriculum_subject_id=w.cs.id,
        closes_at=datetime.now(timezone.utc) + timedelta(hours=2),
    )


async def draft_result(w, *, subject=None, curriculum_subject=None, assignment=None):
    student, enrollment = await w.student(room=1)
    result = await w.add(
        StudentSubjectResult(
            tenant_id=w.tenant.id,
            student_id=student.id,
            class_id=w.rooms[1].id,
            subject_id=(subject or w.subject).id,
            teacher_membership_id=w.teachers[1].id,
            curriculum_subject_id=(curriculum_subject or w.cs).id,
            teacher_assignment_id=(assignment or w.teaching[1]).id,
            student_enrollment_id=enrollment.id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            assessment_scheme_id=w.scheme.id,
            total_score=Decimal("0"),
            status=AcademicResultStatus.DRAFT,
            recorded_by_actor_type="teacher",
            recorded_by_actor_id=w.teachers[1].id,
        )
    )
    return result


async def mark(w, result, component=None):
    return await w.add(
        StudentAssessmentScore(
            tenant_id=w.tenant.id,
            student_subject_result_id=result.id,
            assessment_component_id=(component or w.component).id,
            score=Decimal("0"),
        )
    )


@pytest.mark.asyncio
async def test_school_wide_zero_blocks_creation_until_cleared(tma_world, test_engine):
    w = tma_world
    subject = await w.add(Subject(tenant_id=w.tenant.id, name="Physics", normalized_name="physics"))
    cs = await w.add(
        CurriculumSubject(
            tenant_id=w.tenant.id, curriculum_id=w.cs.curriculum_id, subject_id=subject.id
        )
    )
    teacher_assignment = await w.add(
        TeacherAssignment(
            tenant_id=w.tenant.id,
            class_id=w.rooms[1].id,
            curriculum_subject_id=cs.id,
            teacher_membership_id=w.teachers[1].id,
            effective_from=date.today() - timedelta(days=1),
        )
    )
    result = await draft_result(
        w, subject=subject, curriculum_subject=cs, assignment=teacher_assignment
    )
    # A result row with no mark is not a conflict.
    await require_no_recorded_marks(w.db, **scope(w))
    zero = await mark(w, result)
    with pytest.raises(ConflictException) as conflict:
        await TMAAssignmentService.create_assignment(w.db, actor=w.admin, payload=creation(w))
    assert conflict.value.payload["code"] == RECORDED_MARKS_CODE
    with select_queries(test_engine) as sql:
        with pytest.raises(ConflictException):
            await require_no_recorded_marks(w.db, **scope(w))
    assert len(sql) == 1
    assert "EXISTS" in sql[0].upper()
    await w.db.delete(zero)
    await w.db.flush()
    result = await TMAAssignmentService.create_assignment(w.db, actor=w.admin, payload=creation(w))
    assert result.status == TMAAssignmentStatus.DRAFT


@pytest.mark.asyncio
async def test_publish_rechecks_marks_written_after_draft(tma_world):
    w = tma_world
    assignment, _ = await w.assignment(publish=False)
    zero = await mark(w, await draft_result(w))
    with pytest.raises(ConflictException) as conflict:
        await TMALifecycleService.activate_assignment(
            w.db, actor=w.admin, assignment_id=assignment.id
        )
    assert conflict.value.payload["code"] == RECORDED_MARKS_CODE
    assert assignment.status == TMAAssignmentStatus.DRAFT
    await w.db.delete(zero)
    await w.db.flush()
    await TMALifecycleService.activate_assignment(w.db, actor=w.admin, assignment_id=assignment.id)
    assert assignment.status == TMAAssignmentStatus.ACTIVE


@pytest.mark.asyncio
async def test_recorded_marks_admin_listing_uses_fixed_queries_and_preserves_zero(
    tma_world, test_engine
):
    w = tma_world
    other = await w.add(
        AssessmentComponent(
            tenant_id=w.tenant.id,
            assessment_scheme_id=w.scheme.id,
            name="CA2",
            maximum_score=Decimal("20"),
            position=2,
            is_examinable=False,
        )
    )
    await mark(w, await draft_result(w), other)
    await require_no_recorded_marks(w.db, **scope(w))
    first = await mark(w, await draft_result(w))
    with select_queries(test_engine) as one:
        page = await list_recorded_marks(w.db, **scope(w), skip=0, limit=10)
    assert page.total == 1 and page.items[0].score == 0 and page.items[0].score_id == first.id
    assert page.items[0].class_name == "JSS1 B"
    assert page.items[0].is_tma_owned is False
    for _ in range(6):
        await mark(w, await draft_result(w))
    with select_queries(test_engine) as more:
        page = await list_recorded_marks(w.db, **scope(w), skip=2, limit=3)
    assert page.total == 7 and len(page.items) == 3
    assert len(more) == len(one) == 5
