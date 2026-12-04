"""Regression tests for the academic result listing read model."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import ForbiddenException
from app.modules.classes.repository import ClassRoomRepository
from app.modules.parents.models import ParentMembership
from app.modules.student_academics.assessment_repository import AssessmentRepository
from app.modules.student_academics.models import AcademicResultStatus, AcademicTermName
from app.modules.student_academics.repository import (
    ResultResponseMetadata,
    StudentAcademicRepository,
)
from app.modules.student_academics.service import StudentAcademicService
from app.modules.students.models import Student
from app.modules.students.repository import StudentRepository
from app.modules.subjects.repository import SubjectRepository
from app.modules.teachers.models import TeacherMembership
from app.modules.teachers.repository import TeacherMembershipRepository
from app.modules.tenant_admins.models import TenantAdmin


def _result(tenant_id):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=tenant_id,
        student_id=uuid4(),
        class_id=uuid4(),
        subject_id=uuid4(),
        teacher_membership_id=uuid4(),
        curriculum_subject_id=uuid4(),
        teacher_assignment_id=uuid4(),
        academic_session_id=uuid4(),
        academic_term_id=uuid4(),
        assessment_scheme_id=uuid4(),
        total_score=Decimal("45.50"),
        grade=None,
        remark=None,
        status=AcademicResultStatus.DRAFT,
        recorded_by_actor_type="teacher",
        recorded_by_actor_id=uuid4(),
        submitted_at=None,
        submitted_by_actor_type=None,
        submitted_by_actor_id=None,
        approved_at=None,
        approved_by_admin_id=None,
        locked_at=None,
        locked_by_admin_id=None,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_metadata_projection_is_one_tenant_scoped_query():
    tenant_id = uuid4()
    ids = {uuid4() for _ in range(100)}
    rows = MagicMock()
    rows.all.return_value = [
        (
            key,
            "Ada",
            "Okafor",
            "A123",
            "SS3",
            "A",
            "Mathematics",
            "MTH",
            "Tunde",
            None,
            "2026/2027",
            AcademicTermName.FIRST_TERM,
        )
        for key in ids
    ]
    db = SimpleNamespace(execute=AsyncMock(return_value=rows))

    metadata = await StudentAcademicRepository.get_result_listing_metadata(db, tenant_id, ids)

    assert set(metadata) == ids
    assert all(
        value
        == ResultResponseMetadata(
            student_name="Ada Okafor",
            admission_number="A123",
            class_name="SS3",
            class_arm="A",
            subject_name="Mathematics",
            subject_code="MTH",
            teacher_name="Tunde",
            academic_session_name="2026/2027",
            academic_term_name="first_term",
        )
        for value in metadata.values()
    )
    db.execute.assert_awaited_once()
    query = db.execute.await_args.args[0]
    sql = str(query)
    params = query.compile().params.values()
    assert any(isinstance(value, list) and set(value) == ids for value in params)
    for table in (
        "student_subject_results",
        "students",
        "classes",
        "academic_levels",
        "arm_labels",
        "subjects",
        "teacher_memberships",
        "academic_sessions",
        "academic_terms",
    ):
        assert f"{table}.tenant_id =" in sql
    assert sum(value == tenant_id for value in params) == 9
    assert sql.count("LEFT OUTER JOIN") == 9


@pytest.mark.asyncio
async def test_empty_metadata_projection_uses_no_query():
    db = SimpleNamespace(execute=AsyncMock())
    assert await StudentAcademicRepository.get_result_listing_metadata(db, uuid4(), set()) == {}
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_metadata_preserves_result():
    row = _result(uuid4())
    data = MagicMock()
    data.all.return_value = [(row.id, *([None] * 11))]
    db = SimpleNamespace(execute=AsyncMock(return_value=data))

    metadata = await StudentAcademicRepository.get_result_listing_metadata(
        db, row.tenant_id, {row.id}
    )
    response = StudentAcademicService._assemble_result_response(row, metadata[row.id], [], None)

    assert response.id == row.id
    assert response.student_name is None
    assert response.teacher_name is None
    assert response.assessment_scheme_name == "Assessment scheme"
    assert response.total_score == Decimal("45.50")


@pytest.mark.asyncio
@pytest.mark.parametrize("page_size", [1, 100])
async def test_listing_uses_fixed_batches_and_preserves_pagination(monkeypatch, page_size):
    db = SimpleNamespace(execute=AsyncMock())
    actor = TenantAdmin(id=uuid4(), tenant_id=uuid4())
    rows = [_result(actor.tenant_id) for _ in range(page_size)]
    listing = AsyncMock(return_value=(rows, 225))
    scores = AsyncMock(return_value={})
    schemes = AsyncMock(return_value={})
    metadata = AsyncMock(
        return_value={row.id: ResultResponseMetadata(student_name="Ada") for row in rows}
    )
    single_builder = AsyncMock(side_effect=AssertionError("Per-result retrieval is forbidden"))
    monkeypatch.setattr(StudentAcademicRepository, "list_results", listing)
    monkeypatch.setattr(StudentAcademicRepository, "list_result_component_scores_batch", scores)
    monkeypatch.setattr(AssessmentRepository, "get_schemes_by_id", schemes)
    monkeypatch.setattr(StudentAcademicRepository, "get_result_listing_metadata", metadata)
    monkeypatch.setattr(StudentAcademicService, "_build_result_response", single_builder)
    class_id = uuid4()

    items, total = await StudentAcademicService.list_results(
        db, actor, skip=100, limit=page_size, class_id=class_id, search="Ada"
    )

    assert total == 225
    assert [item.id for item in items] == [row.id for row in rows]
    assert all(item.student_name == "Ada" for item in items)
    assert all(item.total_score == Decimal("45.50") for item in items)
    assert listing.await_args.kwargs["skip"] == 100
    assert listing.await_args.kwargs["limit"] == page_size
    assert listing.await_args.kwargs["class_id"] == class_id
    assert listing.await_args.kwargs["search"] == "Ada"
    assert listing.await_args.args[1] == actor.tenant_id
    scores.assert_awaited_once_with(db, actor.tenant_id, rows)
    schemes.assert_awaited_once_with(db, actor.tenant_id, {r.assessment_scheme_id for r in rows})
    metadata.assert_awaited_once_with(db, actor.tenant_id, {r.id for r in rows})
    single_builder.assert_not_awaited()
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_page_preserves_total_without_metadata_queries(monkeypatch):
    actor = TenantAdmin(id=uuid4(), tenant_id=uuid4())
    monkeypatch.setattr(
        StudentAcademicRepository, "list_results", AsyncMock(return_value=([], 225))
    )
    metadata = AsyncMock()
    scores = AsyncMock()
    schemes = AsyncMock()
    monkeypatch.setattr(StudentAcademicRepository, "get_result_listing_metadata", metadata)
    monkeypatch.setattr(StudentAcademicRepository, "list_result_component_scores_batch", scores)
    monkeypatch.setattr(AssessmentRepository, "get_schemes_by_id", schemes)
    assert await StudentAcademicService.list_results(SimpleNamespace(), actor, skip=300) == (
        [],
        225,
    )
    metadata.assert_not_awaited()
    scores.assert_not_awaited()
    schemes.assert_not_awaited()


@pytest.mark.asyncio
async def test_student_parent_and_teacher_scope_is_preserved(monkeypatch):
    tenant_id = uuid4()
    student = Student(id=uuid4(), tenant_id=tenant_id)
    parent = ParentMembership(id=uuid4(), tenant_id=tenant_id)
    teacher = TeacherMembership(id=uuid4(), tenant_id=tenant_id)
    db = SimpleNamespace()
    listing = AsyncMock(return_value=([], 0))
    authorize = AsyncMock()
    monkeypatch.setattr(StudentAcademicRepository, "list_results", listing)
    monkeypatch.setattr(StudentAcademicService, "_ensure_parent_can_view_student", authorize)

    await StudentAcademicService.list_results(db, student, student_id=uuid4())
    assert listing.await_args.kwargs["student_id"] == student.id
    assert listing.await_args.kwargs["finalized_only"] is True

    await StudentAcademicService.list_results(db, parent, student_id=student.id)
    authorize.assert_awaited_once_with(db, parent, student.id)
    assert listing.await_args.kwargs["student_id"] == student.id
    assert listing.await_args.kwargs["finalized_only"] is True

    await StudentAcademicService.list_results(db, teacher)
    assert listing.await_args.kwargs["teacher_id"] == teacher.id
    assert listing.await_args.kwargs["finalized_only"] is False

    listing.reset_mock()
    authorize.side_effect = ForbiddenException("Parent access denied")
    with pytest.raises(ForbiddenException):
        await StudentAcademicService.list_results(db, parent, student_id=uuid4())
    listing.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_and_single_response_preserve_hybrid_scores(monkeypatch):
    row = _result(uuid4())
    db = SimpleNamespace()
    student = SimpleNamespace(first_name="Ada", last_name="Okafor", admission_number="A123")
    classroom = SimpleNamespace(academic_level_name="SS3", arm="A")
    subject = SimpleNamespace(name="Mathematics", code="MTH")
    teacher = SimpleNamespace(teacher_account=SimpleNamespace(first_name="Tunde", last_name=None))
    session = SimpleNamespace(name="2026/2027")
    term = SimpleNamespace(name=AcademicTermName.FIRST_TERM)
    scheme = SimpleNamespace(name="Standard")
    component = SimpleNamespace(
        id=uuid4(),
        name="Exam",
        code="EX",
        position=1,
        maximum_score=Decimal("60"),
        is_hybrid=True,
    )
    score = SimpleNamespace(
        score=Decimal("45.50"),
        cbt_score=Decimal("30.50"),
        cbt_maximum_score=Decimal("40"),
        theory_score=Decimal("15"),
        source_exam_id=uuid4(),
    )
    component_rows = [(component, score)]
    for repository, method, value in (
        (StudentRepository, "get_by_id", student),
        (ClassRoomRepository, "get_by_id", classroom),
        (SubjectRepository, "get_subject_by_id", subject),
        (TeacherMembershipRepository, "get_by_id", teacher),
        (StudentAcademicRepository, "get_academic_session_by_id", session),
        (StudentAcademicRepository, "get_term_by_id", term),
    ):
        monkeypatch.setattr(repository, method, AsyncMock(return_value=value))
    single = await StudentAcademicService._build_result_response(db, row, component_rows, scheme)
    batch = StudentAcademicService._assemble_result_response(
        row,
        ResultResponseMetadata(
            student_name="Ada Okafor",
            admission_number="A123",
            class_name="SS3",
            class_arm="A",
            subject_name="Mathematics",
            subject_code="MTH",
            teacher_name="Tunde",
            academic_session_name="2026/2027",
            academic_term_name="first_term",
        ),
        component_rows,
        scheme,
    )

    assert single.model_dump() == batch.model_dump()
    assert batch.components[0].cbt_score == Decimal("30.50")
    assert batch.components[0].theory_score == Decimal("15")
    assert batch.components[0].theory_maximum_score == Decimal("20")
    assert batch.components[0].is_complete is True


@pytest.mark.parametrize("page_size", [1, 50])
@pytest.mark.asyncio
async def test_scored_results_resolve_tma_provenance_once_for_the_whole_page(
    monkeypatch, page_size
):
    actor = TenantAdmin(id=uuid4(), tenant_id=uuid4())
    rows = [_result(actor.tenant_id) for _ in range(page_size)]
    component = SimpleNamespace(
        id=uuid4(),
        name="CA1",
        code="CA1",
        position=1,
        maximum_score=Decimal("20"),
        is_hybrid=False,
    )
    scores = [SimpleNamespace(id=uuid4(), score=Decimal("0")) for _ in rows]
    data = {row.id: [(component, score)] for row, score in zip(rows, scores, strict=True)}
    query_result = MagicMock()
    query_result.scalars.return_value = [scores[0].id]
    db = SimpleNamespace(execute=AsyncMock(return_value=query_result))
    monkeypatch.setattr(
        StudentAcademicRepository, "list_results", AsyncMock(return_value=(rows, len(rows)))
    )
    monkeypatch.setattr(
        StudentAcademicRepository,
        "list_result_component_scores_batch",
        AsyncMock(return_value=data),
    )
    monkeypatch.setattr(AssessmentRepository, "get_schemes_by_id", AsyncMock(return_value={}))
    monkeypatch.setattr(
        StudentAcademicRepository, "get_result_listing_metadata", AsyncMock(return_value={})
    )

    response, _ = await StudentAcademicService.list_results(db, actor, limit=page_size)

    db.execute.assert_awaited_once()
    sql = db.execute.await_args.args[0]
    parameters = list(sql.compile().params.values())
    assert actor.tenant_id in parameters
    assert set(next(value for value in parameters if isinstance(value, list))) == {
        score.id for score in scores
    }
    assert "score_reversed_at IS NULL" in str(sql)
    assert response[0].components[0].is_tma_managed is True
    assert not any(row.components[0].is_tma_managed for row in response[1:])
