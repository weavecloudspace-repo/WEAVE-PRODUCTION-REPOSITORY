"""Real PostgreSQL coverage for stale draft writes on both staff paths."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import ConflictException, ForbiddenException, NotFoundException
from app.modules.student_academics.models import AssessmentComponent, TeacherAssignment
from app.modules.student_academics.schemas import StudentSubjectResultUpsert
from app.modules.student_academics.service import StudentAcademicService
from app.modules.student_academics.teacher_result_service import TeacherResultService
from app.modules.student_academics.teacher_workspace_read import read_teacher_workspace_results


@pytest.mark.asyncio
@pytest.mark.parametrize("same_teacher", [False, True])
async def test_staff_writes_reject_old_versions_even_when_total_is_unchanged(tma_world, same_teacher):
    w = tma_world
    student, _ = await w.student()
    second = await w.add(
        AssessmentComponent(
            tenant_id=w.tenant.id,
            assessment_scheme_id=w.scheme.id,
            name="Manual CA",
            code="CA2",
            maximum_score=Decimal("100") - w.component.maximum_score,
            position=2,
            is_examinable=False,
        )
    )

    def payload(first, other, timestamp):
        return StudentSubjectResultUpsert(
            student_id=student.id,
            teacher_assignment_id=w.teaching[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            component_scores=[
                {"assessment_component_id": w.component.id, "score": first},
                {"assessment_component_id": second.id, "score": other},
            ],
            expected_updated_at=timestamp,
        )

    async def teacher_save(request):
        return await TeacherResultService.upsert_manual_scores(
            w.db, teacher=w.teachers[0], payload=request
        )

    async def admin_save(request):
        return await StudentAcademicService.upsert_student_result(w.db, w.admin, request)

    initial = await teacher_save(payload(10, 8, None))
    # Same author, total, status, grade and remark, but different child scores.
    updated = await teacher_save(payload(9, 9, initial.updated_at))
    assert initial.total_score == updated.total_score == 18
    assert initial.updated_at != updated.updated_at

    for save in (teacher_save, admin_save):
        for expected in (None, initial.updated_at):
            with pytest.raises(ConflictException) as exc:
                await save(payload(1, 1, expected))
            assert exc.value.payload["conflict_code"] == "result_version_mismatch"

    teacher_partial = payload(9, 10, updated.updated_at)
    teacher_partial.component_scores = teacher_partial.component_scores[1:]
    patched = await teacher_save(teacher_partial)
    assert {part.assessment_component_id: part.score for part in patched.components} == {
        w.component.id: Decimal("9"),
        second.id: Decimal("10"),
    }

    admin_updated = await admin_save(payload(10, 10, patched.updated_at))
    assert admin_updated.total_score == 20

    previous = w.teaching[0]
    successor = w.teachers[0] if same_teacher else w.teachers[1]
    unauthorized = w.teachers[1] if same_teacher else w.teachers[0]
    previous.effective_to = date.today() - timedelta(days=1)
    await w.db.flush()
    current = await w.add(
        TeacherAssignment(
            tenant_id=w.tenant.id,
            class_id=previous.class_id,
            curriculum_subject_id=previous.curriculum_subject_id,
            teacher_membership_id=successor.id,
            effective_from=date.today(),
        )
    )
    hidden = await StudentAcademicService.list_results(
        w.db, successor, teacher_assignment_id=current.id
    )
    assert hidden == ([], 0), "Do not widen ordinary historical listing access."

    workspace = await read_teacher_workspace_results(
        w.db,
        successor,
        teacher_assignment_id=current.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    assert workspace.total == 1
    assert workspace.items[0].id == admin_updated.id
    assert workspace.items[0].teacher_assignment_id == previous.id
    assert workspace.items[0].updated_at == admin_updated.updated_at
    assert {part.assessment_component_id: part.score for part in workspace.items[0].components} == {
        w.component.id: Decimal("10"),
        second.id: Decimal("10"),
    }
    for actor, assignment in ((unauthorized, current), (w.teachers[0], previous)):
        with pytest.raises(ForbiddenException):
            await read_teacher_workspace_results(
                w.db,
                actor,
                teacher_assignment_id=assignment.id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
            )

    with pytest.raises(NotFoundException) as inactive:
        await teacher_save(payload(9, 11, None))
    assert "current_result" not in inactive.value.payload

    inherited = payload(9, 11, None)
    inherited.teacher_assignment_id = current.id
    with pytest.raises(ForbiddenException) as denied:
        await TeacherResultService.upsert_manual_scores(
            w.db, teacher=unauthorized, payload=inherited
        )
    assert "current_result" not in denied.value.payload

    with pytest.raises(ConflictException) as conflict:
        await TeacherResultService.upsert_manual_scores(
            w.db, teacher=successor, payload=inherited
        )
    authorized_baseline = conflict.value.payload["current_result"]
    assert authorized_baseline["id"] == str(admin_updated.id)
    assert authorized_baseline["student_id"] == str(student.id)
    retry = StudentSubjectResultUpsert.model_validate(
        {
            **inherited.model_dump(mode="json"),
            "expected_updated_at": authorized_baseline["updated_at"],
        }
    )
    saved = await TeacherResultService.upsert_manual_scores(
        w.db, teacher=successor, payload=retry
    )
    assert saved.id == admin_updated.id
    assert saved.teacher_assignment_id == current.id
