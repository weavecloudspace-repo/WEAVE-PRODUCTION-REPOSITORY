from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import Response

from app.core.exceptions import NotFoundException
from app.modules.academic_sync import cache
from app.modules.report_cards import teacher_router
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository


async def make_card(world, room, *, version=1, status=ReportCardStatus.PUBLISHED, superseded=False):
    student, _ = await world.student(room=room)
    published = status == ReportCardStatus.PUBLISHED
    return await world.add(
        ReportCard(
            tenant_id=world.tenant.id,
            student_id=student.id,
            class_id=world.rooms[room].id,
            academic_session_id=world.session.id,
            academic_term_id=world.term.id,
            class_name_snapshot=f"JSS1 {room}",
            generated_by_actor_type="tenant_admin",
            generated_by_actor_id=world.admin.id,
            total_score=Decimal("42"),
            average_score=Decimal("42"),
            version=version,
            status=status,
            published_at=datetime.now(timezone.utc) if published else None,
            published_by=world.admin.id if published else None,
            is_outdated=superseded,
            superseded_at=datetime.now(timezone.utc) if superseded else None,
        )
    )


async def list_cards(world, teacher, **filters):
    return await teacher_router.list_teacher_report_cards(
        world.db,
        teacher,
        Response(),
        class_id=filters.get("class_id"),
        academic_session_id=filters.get("academic_session_id"),
        academic_term_id=filters.get("academic_term_id"),
        skip=filters.get("skip", 0),
        limit=filters.get("limit", 25),
    )


@pytest.mark.asyncio
async def test_teacher_report_card_scope_and_pagination(tma_world):
    world = tma_world
    teacher = world.teachers[0]
    world.rooms[0].teacher_membership_id = teacher.id
    world.rooms[1].teacher_membership_id = world.teachers[1].id
    own = await make_card(world, 0)
    other = await make_card(world, 1)
    draft = await make_card(world, 0, status=ReportCardStatus.DRAFT)
    superseded = await make_card(world, 0, superseded=True)
    await world.db.flush()

    page = await list_cards(world, teacher, limit=1)
    assert page.total == 1
    assert [row.id for row in page.items] == [own.id]
    assert not (await list_cards(world, teacher, class_id=world.rooms[1].id)).items
    assert not (await list_cards(world, teacher, academic_session_id=uuid4())).items
    assert not (await list_cards(world, teacher, academic_term_id=uuid4())).items
    scoped = await list_cards(
        world,
        teacher,
        class_id=world.rooms[0].id,
        academic_session_id=world.session.id,
        academic_term_id=world.term.id,
        skip=1,
    )
    assert scoped.total == 1
    assert not scoped.items

    filters = await teacher_router.get_teacher_report_card_filters(world.db, teacher, Response())
    assert [row.id for row in filters.classes] == [world.rooms[0].id]
    assert [row.id for row in filters.sessions] == [world.session.id]
    assert [row.id for row in filters.terms] == [world.term.id]

    report = await teacher_router.get_teacher_report_card(own.id, world.db, teacher, Response())
    assert report.id == own.id
    for hidden in (other, draft, superseded):
        with pytest.raises(NotFoundException):
            await teacher_router.get_teacher_report_card(hidden.id, world.db, teacher, Response())
        with pytest.raises(NotFoundException):
            await teacher_router.get_teacher_report_card_media(hidden.id, "logo", world.db, teacher)

    world.rooms[1].teacher_membership_id = teacher.id
    await world.db.flush()
    combined = await list_cards(world, teacher)
    assert {row.id for row in combined.items} == {own.id, other.id}
    assert (await list_cards(world, teacher, class_id=world.rooms[1].id)).items[0].id == other.id

    world.rooms[0].is_active = False
    await world.db.flush()
    assert {row.id for row in (await list_cards(world, teacher)).items} == {other.id}
    with pytest.raises(NotFoundException):
        await teacher_router.get_teacher_report_card(own.id, world.db, teacher, Response())

    outsider = SimpleNamespace(id=teacher.id, tenant_id=uuid4())
    assert not (await list_cards(world, outsider)).items
    with pytest.raises(NotFoundException):
        await teacher_router.get_teacher_report_card(other.id, world.db, outsider, Response())


def test_teacher_report_card_router_is_read_only():
    assert {method for route in teacher_router.router.routes for method in route.methods} == {"GET"}


@pytest.mark.asyncio
async def test_warm_teacher_detail_still_checks_current_class_assignment(tma_world, monkeypatch):
    world = tma_world
    teacher = world.teachers[0]
    world.rooms[0].teacher_membership_id = teacher.id
    card = await make_card(world, 0)
    payloads = {}

    async def get_cache(key):
        return deepcopy(payloads.get(key))

    async def set_cache(key, value, ttl):
        assert ttl == 300
        payloads[key] = deepcopy(value)

    async def read_generations(*_):
        return ("generation",)

    monkeypatch.setattr(cache, "read_generations", read_generations)
    monkeypatch.setattr(cache, "get_redis", object)
    monkeypatch.setattr(cache.CacheManager, "get_json", get_cache)
    monkeypatch.setattr(cache.CacheManager, "set_json", set_cache)
    for _ in range(2):
        response = Response()
        detail = await teacher_router.get_teacher_report_card(card.id, world.db, teacher, response)
        assert detail.id == card.id
        assert response.headers["Cache-Control"] == "no-store"
    assert list(payloads.values()) == [{"lines": []}]

    world.rooms[0].teacher_membership_id = world.teachers[1].id
    await world.db.flush()
    with pytest.raises(NotFoundException):
        await teacher_router.get_teacher_report_card(card.id, world.db, teacher, Response())


@pytest.mark.asyncio
async def test_admin_record_state_filters_distinguish_current_outdated_and_superseded(tma_world):
    world = tma_world
    current = await make_card(world, 0)
    outdated = await make_card(world, 0)
    outdated.is_outdated = True
    superseded = await make_card(world, 0, superseded=True)
    archived = await make_card(world, 0, status=ReportCardStatus.ARCHIVED, superseded=True)
    draft = await make_card(world, 0, status=ReportCardStatus.DRAFT)
    await make_card(world, 1)
    await world.db.flush()

    scope = {
        "class_id": world.rooms[0].id,
        "academic_session_id": world.session.id,
        "academic_term_id": world.term.id,
    }
    for state, expected in (
        ("current", {current.id, draft.id}),
        ("outdated", {outdated.id}),
        ("superseded", {superseded.id, archived.id}),
    ):
        rows, total = await ReportCardRepository.list_cards(
            world.db, world.tenant.id, record_state=state, **scope
        )
        assert {row.id for row in rows} == expected
        assert total == len(expected)
        page, page_total = await ReportCardRepository.list_cards(
            world.db, world.tenant.id, record_state=state, limit=1, **scope
        )
        assert len(page) == 1
        assert page[0].id in expected
        assert page_total == len(expected)
