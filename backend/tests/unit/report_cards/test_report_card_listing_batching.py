"""Regression coverage for batched report card listing reads."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import ForbiddenException
from app.modules.parents.models import Parent
from app.modules.report_cards.models import ReportCardStatus
from app.modules.report_cards.repository import ReportCardMetadata, ReportCardRepository
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import AcademicTermName
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.students.models import Student
from app.modules.students.repository import StudentRepository
from app.modules.tenant_admins.models import TenantAdmin


def _card(tenant_id):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=tenant_id,
        student_id=uuid4(),
        class_id=uuid4(),
        academic_level_id=uuid4(),
        academic_level_department_id=None,
        class_name_snapshot="SS3",
        class_arm_snapshot="A",
        department_name_snapshot="Science",
        teacher_name_snapshot="Original teacher",
        academic_session_id=uuid4(),
        academic_term_id=uuid4(),
        total_score=Decimal("70.50"),
        average_score=Decimal("70.50"),
        position=2,
        position_out_of=30,
        class_teacher_comment="Good work",
        teacher_comment_source="teacher_submission",
        teacher_comment_source_id=uuid4(),
        principal_comment="Keep improving",
        principal_comment_source_template_id=None,
        version=2,
        replaces_report_card_id=uuid4(),
        school_stamp_asset_id=uuid4(),
        school_stamp_date=now.date(),
        published_at=now,
        published_by=uuid4(),
        is_outdated=True,
        superseded_at=None,
        status=ReportCardStatus.PUBLISHED,
        created_at=now,
        updated_at=now,
    )


def _line(card, name):
    return SimpleNamespace(
        id=uuid4(),
        report_card_id=card.id,
        subject_id=uuid4(),
        subject_name=name,
        subject_code=None,
        teacher_name="Snapshot teacher",
        total_score=Decimal("70.50"),
        grade="A",
        remark="Excellent",
    )


def _component(position, score):
    return SimpleNamespace(
        assessment_component_id=uuid4(),
        name=f"Component {position}",
        code=None,
        position=position,
        maximum_score=Decimal("50"),
        score=Decimal(score),
    )


@pytest.mark.asyncio
async def test_metadata_projection_scopes_tenant_and_excludes_archived_students():
    tenant_id = uuid4()
    card_ids = {uuid4() for _ in range(100)}
    missing_id, blank_name_id = uuid4(), uuid4()
    rows = MagicMock()
    rows.all.return_value = [
        (
            card_id,
            uuid4(),
            "Ada",
            "Okafor",
            "A123",
            "https://example.com/photo.png",
            "2026/2027",
            AcademicTermName.FIRST_TERM,
        )
        for card_id in card_ids
    ] + [
        (missing_id, None, None, None, None, None, None, None),
        (blank_name_id, uuid4(), None, None, "A124", None, None, None),
    ]
    requested = card_ids | {missing_id, blank_name_id}
    db = SimpleNamespace(execute=AsyncMock(return_value=rows))

    metadata = await ReportCardRepository.get_listing_metadata(db, tenant_id, requested)

    assert set(metadata) == requested
    assert metadata[missing_id] == ReportCardMetadata()
    assert metadata[blank_name_id].student_name == ""
    assert all(metadata[key].student_name == "Ada Okafor" for key in card_ids)
    assert all(metadata[key].academic_term_name == "first_term" for key in card_ids)
    db.execute.assert_awaited_once()
    query = db.execute.await_args.args[0]
    sql = str(query)
    params = query.compile().params.values()
    assert any(isinstance(value, list) and set(value) == requested for value in params)
    assert sum(value == tenant_id for value in params) == 4
    for table in ("report_cards", "students", "academic_sessions", "academic_terms"):
        assert f"{table}.tenant_id =" in sql
    assert str(Student.is_archived.is_(False)) in sql
    assert sql.count("LEFT OUTER JOIN") == 3


@pytest.mark.asyncio
async def test_subject_lines_are_grouped_by_card_in_one_scoped_query():
    tenant_id = uuid4()
    first, second = _card(tenant_id), _card(tenant_id)
    english, maths = _line(first, "English"), _line(first, "Mathematics")
    other = _line(second, "English")
    rows = MagicMock()
    rows.scalars.return_value = [english, maths, other]
    db = SimpleNamespace(execute=AsyncMock(return_value=rows))

    grouped = await ReportCardRepository.list_lines_batch(db, tenant_id, {first.id, second.id})

    assert grouped == {first.id: [english, maths], second.id: [other]}
    db.execute.assert_awaited_once()
    query = db.execute.await_args.args[0]
    sql = str(query)
    params = query.compile().params.values()
    assert tenant_id in params
    assert any(isinstance(value, list) and set(value) == {first.id, second.id} for value in params)
    assert "report_card_subject_lines.tenant_id =" in sql
    assert "report_card_subject_lines.subject_name ASC" in sql


@pytest.mark.asyncio
async def test_empty_batch_reads_skip_database():
    db = SimpleNamespace(execute=AsyncMock())
    tenant_id = uuid4()
    assert await ReportCardRepository.get_listing_metadata(db, tenant_id, set()) == {}
    assert await ReportCardRepository.list_lines_batch(db, tenant_id, set()) == {}
    assert await ReportCardRepository.list_line_components_batch(db, tenant_id, []) == {}
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("page_size", [1, 100])
async def test_listing_uses_page_wide_batches_and_keeps_versions(monkeypatch, page_size):
    actor = TenantAdmin(id=uuid4(), tenant_id=uuid4())
    db = SimpleNamespace(execute=AsyncMock())
    cards = [_card(actor.tenant_id) for _ in range(page_size)]
    lines = {card.id: [_line(card, "English"), _line(card, "Mathematics")] for card in cards}
    components = {
        line.id: [_component(1, "0"), _component(2, "40.50")]
        for card_lines in lines.values()
        for line in card_lines
    }
    listing = AsyncMock(return_value=(cards, 225))
    metadata = AsyncMock(return_value={card.id: ReportCardMetadata() for card in cards})
    line_batch = AsyncMock(return_value=lines)
    component_batch = AsyncMock(return_value=components)
    single = AsyncMock(side_effect=AssertionError("Per-card reads are forbidden"))
    monkeypatch.setattr(ReportCardRepository, "list_cards", listing)
    monkeypatch.setattr(ReportCardRepository, "get_listing_metadata", metadata)
    monkeypatch.setattr(ReportCardRepository, "list_lines_batch", line_batch)
    monkeypatch.setattr(ReportCardRepository, "list_line_components_batch", component_batch)
    monkeypatch.setattr(ReportCardService, "_response", single)
    class_id = uuid4()

    items, total = await ReportCardService.list_cards(
        db,
        actor,
        skip=100,
        limit=page_size,
        class_id=class_id,
        status=ReportCardStatus.PUBLISHED,
        is_outdated=True,
        search="Ada",
    )

    assert total == 225
    assert all(item.has_school_stamp and item.school_stamp_date for item in items)
    assert all("school_stamp_asset_id" not in item.model_dump() for item in items)
    assert [item.id for item in items] == [card.id for card in cards]
    assert all(item.version == 2 and item.is_outdated for item in items)
    assert all(item.position == 2 and item.position_out_of == 30 for item in items)
    assert all(item.class_teacher_name == "Original teacher" for item in items)
    assert all(item.lines[0].components[0].score == Decimal("0") for item in items)
    assert all(item.lines[1].components[1].score == Decimal("40.50") for item in items)
    assert all(item.lines[0].subject_name == "English" for item in items)
    assert all(item.lines[1].subject_name == "Mathematics" for item in items)
    assert listing.await_args.args[1] == actor.tenant_id
    assert listing.await_args.kwargs["skip"] == 100
    assert listing.await_args.kwargs["limit"] == page_size
    assert listing.await_args.kwargs["class_id"] == class_id
    assert listing.await_args.kwargs["is_outdated"] is True
    assert listing.await_args.kwargs["search"] == "Ada"
    assert listing.await_args.kwargs["status"] == ReportCardStatus.PUBLISHED
    ids = {card.id for card in cards}
    metadata.assert_awaited_once_with(db, actor.tenant_id, ids)
    line_batch.assert_awaited_once_with(db, actor.tenant_id, ids)
    component_batch.assert_awaited_once_with(
        db, actor.tenant_id, [line.id for card_lines in lines.values() for line in card_lines]
    )
    single.assert_not_awaited()
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_page_retains_total_without_hydration(monkeypatch):
    actor = TenantAdmin(id=uuid4(), tenant_id=uuid4())
    listing = AsyncMock(return_value=([], 225))
    monkeypatch.setattr(ReportCardRepository, "list_cards", listing)
    db = SimpleNamespace(execute=AsyncMock())

    assert await ReportCardService.list_cards(db, actor, skip=300) == ([], 225)
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_student_and_parent_visibility_is_preserved(monkeypatch):
    tenant_id = uuid4()
    student = Student(id=uuid4(), tenant_id=tenant_id)
    parent = Parent(id=uuid4(), tenant_id=tenant_id)
    db = SimpleNamespace()
    listing = AsyncMock(return_value=([], 0))
    authorize = AsyncMock()
    monkeypatch.setattr(ReportCardRepository, "list_cards", listing)
    monkeypatch.setattr(ReportCardService, "_ensure_parent_can_view", authorize)

    await ReportCardService.list_cards(db, student, student_id=uuid4())
    assert listing.await_args.kwargs["student_id"] == student.id
    assert listing.await_args.kwargs["published_only"] is True

    await ReportCardService.list_cards(db, parent, student_id=student.id)
    authorize.assert_awaited_once_with(db, parent, student.id)
    assert listing.await_args.kwargs["student_id"] == student.id
    assert listing.await_args.kwargs["published_only"] is True

    listing.reset_mock()
    authorize.side_effect = ForbiddenException("Parent access denied")
    with pytest.raises(ForbiddenException):
        await ReportCardService.list_cards(db, parent, student_id=uuid4())
    listing.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("has_student", [True, False])
async def test_single_and_batched_response_preserve_snapshot_fields(monkeypatch, has_student):
    card = _card(uuid4())
    line = _line(card, "Mathematics")
    components = {line.id: [_component(1, "0"), _component(2, "40.50")]}
    student = (
        SimpleNamespace(
            first_name="Ada",
            last_name="Okafor",
            admission_number="A123",
            passport_photo_url="https://example.com/photo.png",
        )
        if has_student
        else None
    )
    session = SimpleNamespace(name="2026/2027")
    term = SimpleNamespace(name=AcademicTermName.FIRST_TERM)
    for repository, method, value in (
        (StudentRepository, "get_student_by_id", student),
        (StudentAcademicRepository, "get_academic_session_by_id", session),
        (StudentAcademicRepository, "get_term_by_id", term),
        (ReportCardRepository, "list_lines", [line]),
        (ReportCardRepository, "list_line_components_batch", components),
    ):
        monkeypatch.setattr(repository, method, AsyncMock(return_value=value))

    detail = await ReportCardService._response(SimpleNamespace(), card)
    batch = ReportCardService._assemble_response(
        card,
        ReportCardMetadata(
            student_name="Ada Okafor" if has_student else None,
            admission_number="A123" if has_student else None,
            student_passport_photo_url=student.passport_photo_url if student else None,
            academic_session_name="2026/2027",
            academic_term_name="first_term",
        ),
        [line],
        components,
    )

    assert batch.model_dump() == detail.model_dump()
    assert batch.lines[0].teacher_name == "Snapshot teacher"
    assert batch.lines[0].components[0].score == Decimal("0")
    assert batch.replaces_report_card_id == card.replaces_report_card_id
    assert batch.published_at == card.published_at
    assert batch.average_score == Decimal("70.50")
