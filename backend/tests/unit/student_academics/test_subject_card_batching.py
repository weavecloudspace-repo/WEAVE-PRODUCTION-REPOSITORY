"""Regression coverage for batched student subject-card reads."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import MultipleResultsFound

from app.modules.classes.repository import ClassRoomRepository
from app.modules.student_academics.assessment_repository import AssessmentRepository
from app.modules.student_academics.curriculum_service import CurriculumResolutionService
from app.modules.student_academics.models import AcademicResultStatus, TeacherAssignment
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.student_academics.schemas import (
    StudentSubjectCardContextResponse,
    StudentSubjectCardListResponse,
    StudentSubjectCardResponse,
)
from app.modules.student_academics.service import StudentAcademicService
from app.modules.student_academics.subject_card_service import StudentSubjectCardService
from app.modules.students.models import Student
from app.modules.students.repository import StudentEnrollmentRepository, StudentRepository


@pytest.mark.asyncio
async def test_metadata_batches_subjects_and_assignments_with_tenant_scope():
    tenant_id, class_id = uuid4(), uuid4()
    subject_ids = {uuid4() for _ in range(12)}
    curriculum_ids = {uuid4() for _ in range(12)}
    membership_id = uuid4()
    subject_rows = MagicMock()
    subject_rows.all.return_value = [(key, "Mathematics", "MTH") for key in subject_ids]
    assignment_rows = MagicMock()
    assignment_rows.all.return_value = [
        (key, membership_id, "Ada", "Okafor") for key in curriculum_ids
    ]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[subject_rows, assignment_rows]))

    subjects, assignments = await StudentAcademicRepository.get_subject_card_metadata(
        db, tenant_id, subject_ids, curriculum_ids, class_id
    )

    assert db.execute.await_count == 2
    assert set(subjects) == subject_ids
    assert set(assignments) == curriculum_ids
    assert all(value == ("Mathematics", "MTH") for value in subjects.values())
    assert all(value == (membership_id, "Ada Okafor") for value in assignments.values())
    subject_query, assignment_query = [call.args[0] for call in db.execute.await_args_list]
    assert tenant_id in subject_query.compile().params.values()
    assert tenant_id in assignment_query.compile().params.values()
    assert class_id in assignment_query.compile().params.values()
    assert str(TeacherAssignment.is_active.is_(True)) in str(assignment_query)
    assert "LEFT OUTER JOIN" in str(assignment_query)


@pytest.mark.asyncio
async def test_empty_subject_card_batches_do_not_query_database():
    db = SimpleNamespace(execute=AsyncMock())
    tenant_id, student_id, session_id, term_id = (uuid4() for _ in range(4))

    assert await StudentAcademicRepository.get_subject_card_metadata(
        db, tenant_id, set(), set(), None
    ) == ({}, {})
    assert (
        await StudentAcademicRepository.get_subject_card_results(
            db, tenant_id, student_id, session_id, term_id, set()
        )
        == {}
    )
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_subject_card_results_query_is_scoped_and_batched():
    tenant_id, student_id, session_id, term_id = (uuid4() for _ in range(4))
    curriculum_ids = {uuid4() for _ in range(10)}
    results = [SimpleNamespace(curriculum_subject_id=key) for key in curriculum_ids]
    rows = MagicMock()
    rows.scalars.return_value.all.return_value = results
    db = SimpleNamespace(execute=AsyncMock(return_value=rows))

    found = await StudentAcademicRepository.get_subject_card_results(
        db, tenant_id, student_id, session_id, term_id, curriculum_ids
    )

    assert found == {row.curriculum_subject_id: row for row in results}
    db.execute.assert_awaited_once()
    params = db.execute.await_args.args[0].compile().params.values()
    assert all(key in params for key in (tenant_id, student_id, session_id, term_id))
    assert any(isinstance(value, list) and set(value) == curriculum_ids for value in params)


@pytest.mark.asyncio
async def test_duplicate_active_assignments_are_not_silently_selected():
    tenant_id, class_id, curriculum_id = uuid4(), uuid4(), uuid4()
    rows = MagicMock()
    rows.all.return_value = [
        (curriculum_id, uuid4(), "Ada", None),
        (curriculum_id, uuid4(), "Tunde", None),
    ]
    db = SimpleNamespace(execute=AsyncMock(return_value=rows))

    with pytest.raises(MultipleResultsFound):
        await StudentAcademicRepository.get_subject_card_metadata(
            db, tenant_id, set(), {curriculum_id}, class_id
        )


@pytest.mark.asyncio
async def test_base_cards_preserve_draft_zero_and_locked_total_visibility(monkeypatch):
    db = SimpleNamespace(execute=AsyncMock())
    actor = Student(id=uuid4(), tenant_id=uuid4())
    session = SimpleNamespace(id=uuid4(), name="2026/2027")
    term = SimpleNamespace(id=uuid4(), name="FIRST")
    classroom = SimpleNamespace(id=uuid4(), academic_level_name="SS3", arm="A")
    scheme = SimpleNamespace(id=uuid4(), name="Standard")
    component = SimpleNamespace(
        id=uuid4(),
        name="CA",
        code="CA",
        position=1,
        maximum_score=Decimal("20"),
        is_hybrid=False,
    )
    curriculum = [
        SimpleNamespace(curriculum_subject_id=uuid4(), subject_id=uuid4()) for _ in range(3)
    ]
    draft = SimpleNamespace(
        id=uuid4(),
        status=AcademicResultStatus.DRAFT,
        assessment_scheme_id=scheme.id,
        total_score=Decimal("0"),
    )
    locked = SimpleNamespace(
        id=uuid4(),
        status=AcademicResultStatus.LOCKED,
        assessment_scheme_id=scheme.id,
        total_score=Decimal("18"),
        grade="A",
        remark="Excellent",
    )
    draft_score = SimpleNamespace(score=Decimal("0"), cbt_score=None, theory_score=None)
    locked_score = SimpleNamespace(score=Decimal("18"), cbt_score=None, theory_score=None)
    result_map = {
        curriculum[0].curriculum_subject_id: draft,
        curriculum[1].curriculum_subject_id: locked,
    }
    metadata = AsyncMock(
        return_value=(
            {item.subject_id: ("Subject", None) for item in curriculum},
            {},
        )
    )
    batch_results = AsyncMock(return_value=result_map)
    batch_scores = AsyncMock(
        return_value={
            draft.id: [(component, draft_score)],
            locked.id: [(component, locked_score)],
        }
    )
    monkeypatch.setattr(StudentRepository, "get_by_id", AsyncMock(return_value=actor))
    monkeypatch.setattr(
        StudentAcademicRepository, "get_current_academic_session", AsyncMock(return_value=session)
    )
    monkeypatch.setattr(StudentAcademicRepository, "get_current_term", AsyncMock(return_value=term))
    monkeypatch.setattr(
        StudentEnrollmentRepository,
        "get_authoritative_for_session",
        AsyncMock(return_value=SimpleNamespace(class_id=classroom.id)),
    )
    monkeypatch.setattr(ClassRoomRepository, "get_by_id", AsyncMock(return_value=classroom))
    monkeypatch.setattr(
        CurriculumResolutionService,
        "resolve_student_curriculum",
        AsyncMock(return_value=curriculum),
    )
    monkeypatch.setattr(AssessmentRepository, "get_active_scheme", AsyncMock(return_value=scheme))
    monkeypatch.setattr(
        AssessmentRepository, "list_components", AsyncMock(return_value=[component])
    )
    monkeypatch.setattr(StudentAcademicRepository, "get_subject_card_metadata", metadata)
    monkeypatch.setattr(StudentAcademicRepository, "get_subject_card_results", batch_results)
    monkeypatch.setattr(
        StudentAcademicRepository, "list_result_component_scores_batch", batch_scores
    )

    response = await StudentAcademicService.list_student_subject_cards(db, actor=actor)

    assert response.total == 3
    first, second, third = response.items
    assert first.status == "in_progress"
    assert first.components[0].score == Decimal("0")
    assert first.total_score is None
    assert first.result_id is None
    assert first.grade is None
    assert second.status == "locked"
    assert second.total_score == Decimal("18")
    assert second.grade == "A"
    assert second.result_id == locked.id
    assert third.status == "pending"
    assert third.components[0].score is None
    assert third.maximum_score == Decimal("20")
    metadata.assert_awaited_once()
    batch_results.assert_awaited_once()
    batch_scores.assert_awaited_once_with(db, actor.tenant_id, [draft, locked])
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_elective_overlay_batches_only_new_selections(monkeypatch):
    db = SimpleNamespace()
    actor = Student(id=uuid4(), tenant_id=uuid4())
    class_id, term_id, membership_id = uuid4(), uuid4(), uuid4()
    existing = StudentSubjectCardResponse(
        id=uuid4(), subject_id=uuid4(), subject_name="Mathematics"
    )
    existing.curriculum_subject_id = existing.id
    base = StudentSubjectCardListResponse(
        items=[existing],
        total=1,
        context=StudentSubjectCardContextResponse(class_id=class_id, academic_term_id=term_id),
    )
    new = SimpleNamespace(
        curriculum_subject_id=uuid4(),
        subject_id=uuid4(),
        is_elective=True,
        elective_group_id=uuid4(),
    )
    repeated = SimpleNamespace(
        curriculum_subject_id=existing.id,
        subject_id=existing.subject_id,
        is_elective=True,
        elective_group_id=uuid4(),
    )
    metadata = AsyncMock(
        return_value=(
            {new.subject_id: ("Biology", "BIO")},
            {new.curriculum_subject_id: (membership_id, "Ada Okafor")},
        )
    )
    monkeypatch.setattr(
        StudentAcademicService, "list_student_subject_cards", AsyncMock(return_value=base)
    )
    monkeypatch.setattr(
        CurriculumResolutionService,
        "resolve_student_subjects",
        AsyncMock(return_value=[repeated, new]),
    )
    monkeypatch.setattr(AssessmentRepository, "get_active_scheme", AsyncMock(return_value=None))
    monkeypatch.setattr(StudentAcademicRepository, "get_subject_card_metadata", metadata)

    response = await StudentSubjectCardService.list_current_subject_cards(db, actor=actor)

    assert response.total == 2
    assert [card.subject_name for card in response.items] == ["Biology", "Mathematics"]
    assert response.items[0].teacher_membership_id == membership_id
    assert response.items[0].teacher_name == "Ada Okafor"
    assert response.items[0].status == "pending"
    metadata.assert_awaited_once_with(
        db, actor.tenant_id, {new.subject_id}, {new.curriculum_subject_id}, class_id
    )
