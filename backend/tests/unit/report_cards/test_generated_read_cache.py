"""Exercise generated report endpoints through the production cache adapter."""

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import Response

from app.core.exceptions import NotFoundException
from app.modules.academic_sync import cache
from app.modules.report_cards import router, teacher_router
from app.modules.report_cards.models import ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.schemas import ReportCardResponse
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.students.repository import StudentRepository
from app.tenant_management.repository import TenantRepository


@pytest.fixture
def report_cache(monkeypatch):
    payloads = {}
    generations = {}
    redis_enabled = [True]

    async def read_generations(tenant_id, scopes):
        assert scopes[0] == "report_cards"
        return (generations.get(tenant_id, "initial"),)

    async def write(key, value, ttl):
        assert ttl == 300
        payloads[key] = deepcopy(value)

    async def read(key):
        return deepcopy(payloads.get(key))

    monkeypatch.setattr(cache, "get_redis", lambda: object() if redis_enabled[0] else None)
    monkeypatch.setattr(cache, "read_generations", read_generations)
    monkeypatch.setattr(cache.CacheManager, "get_json", read)
    monkeypatch.setattr(cache.CacheManager, "set_json", write)
    return SimpleNamespace(payloads=payloads, generations=generations, redis_enabled=redis_enabled)


def _card(tenant_id):
    return ReportCardResponse(
        id=uuid4(),
        tenant_id=tenant_id,
        student_id=uuid4(),
        class_id=uuid4(),
        academic_session_id=uuid4(),
        academic_term_id=uuid4(),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        status=ReportCardStatus.DRAFT,
        total_score=Decimal("50"),
        average_score=Decimal("50"),
        student_passport_photo_url="https://example.test/private-legacy-passport",
    )


@pytest.mark.asyncio
async def test_admin_list_caches_empty_and_rehydrates_live_media_and_branding(
    report_cache,
    monkeypatch,
):
    actor = SimpleNamespace(id=uuid4(), tenant_id=uuid4())
    card = _card(actor.tenant_id)
    list_cards = AsyncMock(return_value=([], 0))
    monkeypatch.setattr(ReportCardService, "list_cards", list_cards)
    passport = AsyncMock(return_value={card.student_id: "https://example.test/current-passport"})
    monkeypatch.setattr(ReportCardRepository, "get_listing_passport_urls", passport)
    brand = SimpleNamespace(
        school_name="School",
        address=None,
        phone=None,
        email=None,
        logo_url="https://example.test/live-logo",
    )
    monkeypatch.setattr(TenantRepository, "get_by_id", AsyncMock(return_value=brand))

    async def request(admin=actor, *, skip=0, search=None):
        response = Response()
        page = await router.list_report_cards(
            object(),
            admin,
            response,
            student_id=None,
            class_id=card.class_id,
            academic_session_id=card.academic_session_id,
            academic_term_id=card.academic_term_id,
            status=None,
            is_outdated=None,
            search=search,
            skip=skip,
            limit=25,
        )
        assert response.headers["Cache-Control"] == "no-store"
        return page

    assert (await request()).items == []
    assert (await request()).items == []
    assert list_cards.await_count == 1

    list_cards.return_value = ([card], 1)
    report_cache.generations[actor.tenant_id] = "after-creation"
    result = await request()
    assert (
        result.items[0].student_passport_photo_url == "https://example.test/private-legacy-passport"
    )
    assert result.items[0].school_logo_url == brand.logo_url
    assert (await request()).items[0].student_passport_photo_url.endswith("/current-passport")
    passport.return_value = {card.student_id: "https://example.test/replaced-passport"}
    assert (await request()).items[0].student_passport_photo_url.endswith("/replaced-passport")
    assert list_cards.await_count == 2
    assert not any("https://" in str(value) for value in report_cache.payloads.values())

    await request(skip=25)
    await request(SimpleNamespace(id=uuid4(), tenant_id=actor.tenant_id))
    await request(SimpleNamespace(id=actor.id, tenant_id=uuid4()))
    assert list_cards.await_count == 5

    await request(search="  Ada  ")
    assert list_cards.call_args.kwargs["search"] == "Ada"
    await request(search="Ada")
    await request(skip=500)
    assert list_cards.await_count == 8
    report_cache.redis_enabled[0] = False
    await request()
    assert list_cards.await_count == 9


@pytest.mark.asyncio
async def test_teacher_detail_rechecks_authorization_and_does_not_cache_media(
    report_cache,
    monkeypatch,
):
    teacher = SimpleNamespace(id=uuid4(), tenant_id=uuid4())
    card = _card(teacher.tenant_id)
    row = SimpleNamespace(
        **card.model_dump(exclude={"status"}),
        status=ReportCardStatus.PUBLISHED,
        school_stamp_asset_id=uuid4(),
        class_name_snapshot="JSS1",
        class_arm_snapshot="A",
        department_name_snapshot=None,
        teacher_name_snapshot="Teacher",
    )
    authorize = AsyncMock(return_value=row)
    monkeypatch.setattr(teacher_router, "_assigned_published_card", authorize)
    monkeypatch.setattr(
        StudentRepository,
        "get_student_by_id",
        AsyncMock(
            return_value=SimpleNamespace(
                first_name="Ada",
                last_name="Example",
                admission_number="1",
                passport_photo_url=None,
            )
        ),
    )
    monkeypatch.setattr(StudentAcademicRepository, "get_academic_session_by_id", AsyncMock())
    monkeypatch.setattr(StudentAcademicRepository, "get_term_by_id", AsyncMock())
    StudentAcademicRepository.get_academic_session_by_id.return_value = None
    StudentAcademicRepository.get_term_by_id.return_value = None
    monkeypatch.setattr(TenantRepository, "get_by_id", AsyncMock(return_value=None))
    sign = AsyncMock(
        side_effect=[
            "https://example.test/signed-on-first-request",
            "https://example.test/signed-on-second-request",
        ]
    )
    monkeypatch.setattr(router, "resolve_report_student_passport_url", sign)
    fetch_lines = AsyncMock(return_value=[])
    monkeypatch.setattr(ReportCardRepository, "list_lines", fetch_lines)
    monkeypatch.setattr(
        ReportCardRepository, "list_line_components_batch", AsyncMock(return_value={})
    )

    async def request():
        response = Response()
        payload = await teacher_router.get_teacher_report_card(card.id, object(), teacher, response)
        assert payload.has_school_stamp
        assert "school_stamp_asset_id" not in payload.model_dump()
        assert response.headers["Cache-Control"] == "no-store"
        return payload

    assert (await request()).student_passport_photo_url.endswith("first-request")
    assert (await request()).student_passport_photo_url.endswith("second-request")
    assert authorize.await_count == 2
    assert fetch_lines.await_count == 1
    assert list(report_cache.payloads.values()) == [{"lines": []}]

    authorize.side_effect = NotFoundException("Report card not found.")
    with pytest.raises(NotFoundException):
        await request()
    assert authorize.await_count == 3
    assert fetch_lines.await_count == 1
    assert sign.await_count == 2
