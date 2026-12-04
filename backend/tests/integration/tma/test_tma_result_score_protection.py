"""A graded TMA mark stays immutable in the ordinary Results editors."""

from decimal import Decimal

import pytest

from app.core.exceptions import ForbiddenException
from app.modules.student_academics.models import AssessmentComponent
from app.modules.student_academics.schemas import StudentSubjectResultUpsert
from app.modules.student_academics.service import StudentAcademicService
from app.modules.student_academics.teacher_result_service import TeacherResultService
from app.modules.tma.attempt_service import TMAAttemptService
from app.modules.tma.repository import TMAQuestionRepository
from app.modules.tma.schemas import TMAAnswerSaveRequest


@pytest.mark.asyncio
async def test_tma_zero_is_read_only_but_another_ca_can_be_saved(tma_world):
    w = tma_world
    student, _ = await w.student()
    manual = await w.add(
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
    assignment, _ = await w.assignment()
    started = await TMAAttemptService.start_or_resume_attempt(
        w.db, student=student, assignment_id=assignment.id
    )
    question, options = (
        await TMAQuestionRepository.list_for_revision_with_options(
            w.db, w.tenant.id, started.attempt.revision_id
        )
    )[0]
    wrong = next(option for option in options if not option.is_correct)
    await TMAAttemptService.save_answer(
        w.db,
        student=student,
        attempt_id=started.attempt.id,
        payload=TMAAnswerSaveRequest(question_id=question.id, selected_option_id=wrong.id),
    )
    graded = await TMAAttemptService.submit_attempt(
        w.db, student=student, attempt_id=started.attempt.id
    )
    assert graded.component_score == Decimal("0")

    def payload(items):
        return StudentSubjectResultUpsert(
            student_id=student.id,
            teacher_assignment_id=w.teaching[0].id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            component_scores=items,
        )

    for new_score in (None, Decimal("5")):
        edit = payload([{"assessment_component_id": w.component.id, "score": new_score}])
        with pytest.raises(ForbiddenException, match="graded by TMA"):
            await TeacherResultService.upsert_manual_scores(
                w.db, teacher=w.teachers[0], payload=edit
            )
        with pytest.raises(ForbiddenException, match="graded by TMA"):
            await StudentAcademicService.upsert_student_result(w.db, w.admin, edit)

    response = await StudentAcademicService.upsert_student_result(
        w.db, w.admin, payload([{"assessment_component_id": manual.id, "score": 12}])
    )
    parts = {part.assessment_component_id: part for part in response.components}
    assert parts[w.component.id].is_tma_managed
    assert parts[w.component.id].score == Decimal("0")
    assert not parts[manual.id].is_tma_managed
    assert parts[manual.id].score == Decimal("12")

    rows, total = await StudentAcademicService.list_results(
        w.db, w.teachers[0], student_id=student.id
    )
    assert total == 1
    assert next(
        p for p in rows[0].components if p.assessment_component_id == w.component.id
    ).is_tma_managed
