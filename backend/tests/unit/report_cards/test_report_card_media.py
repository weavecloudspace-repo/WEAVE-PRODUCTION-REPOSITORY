from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.core.exceptions import ForbiddenException, NotFoundException
from app.core.storage.local import LocalMediaStorage
from app.core.storage.r2 import CloudflareR2MediaStorage
from app.modules.media.models import (
    MediaOwnerType,
    MediaPurpose,
    MediaStorageProvider,
    MediaVisibility,
)
from app.modules.media.repository import MediaAssetRepository
from app.modules.parents.models import Parent
from app.modules.report_cards import report_media, router
from app.modules.report_cards.models import ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.service import ReportCardService
from app.modules.students.models import Student
from app.modules.tenant_admins.models import TenantAdmin


@pytest.mark.asyncio
async def test_stored_passport_url_does_not_add_lookup(monkeypatch):
    lookup = AsyncMock()
    monkeypatch.setattr(MediaAssetRepository, "get_current_for_owner", lookup)
    url = "https://media.example.invalid/passport.png"
    assert (
        await report_media.resolve_report_student_passport_url(
            object(), tenant_id=uuid4(), student_id=uuid4(), existing_url=url
        )
        == url
    )
    lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_passport_fallback_signs_only_current_private_owned_asset(monkeypatch):
    db, tenant_id, student_id = object(), uuid4(), uuid4()
    storage = LocalMediaStorage()
    asset = SimpleNamespace(
        bucket=storage.bucket,
        storage_provider=MediaStorageProvider.LOCAL,
        object_key="trusted/object.webp",
    )
    signer = AsyncMock(return_value="https://media.example.invalid/signed")
    monkeypatch.setattr(storage, "create_signed_url", signer)
    monkeypatch.setattr(report_media, "get_media_storage", lambda: storage)
    lookup = AsyncMock(return_value=asset)
    monkeypatch.setattr(MediaAssetRepository, "get_current_for_owner", lookup)
    save = AsyncMock()
    monkeypatch.setattr(MediaAssetRepository, "save", save)

    assert (
        await report_media.resolve_report_student_passport_url(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            existing_url=None,
        )
        == "https://media.example.invalid/signed"
    )
    lookup.assert_awaited_once_with(
        db,
        tenant_id=tenant_id,
        owner_type=MediaOwnerType.STUDENT,
        owner_id=student_id,
        purpose=MediaPurpose.STUDENT_PASSPORT,
        visibility=MediaVisibility.PRIVATE,
    )
    signer.assert_awaited_once_with(object_key="trusted/object.webp", expires_in_seconds=300)
    save.assert_not_awaited()


@pytest.mark.asyncio
async def test_binary_fallback_reads_bounded_object_not_stored_url(monkeypatch, tmp_path):
    db, tenant_id, student_id = object(), uuid4(), uuid4()
    storage = LocalMediaStorage()
    storage.storage_root = tmp_path
    data = b"\x89PNG\r\n\x1a\nfixture"
    (tmp_path / "logo.png").write_bytes(data)
    asset = SimpleNamespace(
        bucket=storage.bucket,
        storage_provider=MediaStorageProvider.LOCAL,
        object_key="logo.png",
        cdn_url="https://must-not-request.example.invalid/logo.png",
        content_type="image/png",
        size_bytes=len(data),
    )
    lookup = AsyncMock(return_value=asset)
    monkeypatch.setattr(MediaAssetRepository, "get_current_for_owner", lookup)
    monkeypatch.setattr(report_media, "get_media_storage", lambda: storage)

    assert await report_media.read_report_media(
        db,
        tenant_id=tenant_id,
        student_id=student_id,
        kind="logo",
    ) == (data, "image/png")
    lookup.assert_awaited_once_with(
        db,
        tenant_id=tenant_id,
        owner_type=MediaOwnerType.TENANT,
        owner_id=tenant_id,
        purpose=MediaPurpose.SCHOOL_LOGO,
        visibility=MediaVisibility.PUBLIC,
    )
    asset.bucket = "another-bucket"
    assert (
        await report_media.read_report_media(
            db,
            tenant_id=tenant_id,
            student_id=student_id,
            kind="logo",
        )
        is None
    )
    with pytest.raises(ValueError, match="exceeds allowed size"):
        await storage.read_object(object_key="logo.png", max_bytes=len(data) - 1)
    with pytest.raises(ValueError, match="Invalid object key path"):
        await storage.read_object(object_key="../outside.png", max_bytes=100)


@pytest.mark.asyncio
async def test_role_routes_enforce_the_same_report_access_before_reading_image(monkeypatch):
    tenant_id, card_id, student_id = uuid4(), uuid4(), uuid4()
    db = object()
    current_card = SimpleNamespace(status=ReportCardStatus.PUBLISHED, student_id=student_id)
    report = AsyncMock(return_value=current_card)
    monkeypatch.setattr(ReportCardRepository, "get_by_id", report)
    parent_check = AsyncMock()
    monkeypatch.setattr(ReportCardService, "_ensure_parent_can_view", parent_check)
    read = AsyncMock(return_value=(b"fixture", "image/png"))
    monkeypatch.setattr(router, "read_report_media", read)

    parent = Parent(id=uuid4(), tenant_id=tenant_id)
    student = Student(id=student_id, tenant_id=tenant_id)
    admin = TenantAdmin(id=uuid4(), tenant_id=tenant_id)
    response = await router.get_student_report_card_media(card_id, "passport", db, student)
    assert response.body == b"fixture"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    report.assert_awaited_once_with(db, tenant_id, card_id)
    await router.get_parent_report_card_media(student_id, card_id, "logo", db, parent)
    parent_check.assert_awaited_once_with(db, parent, student_id)
    await router.get_tenant_admin_report_card_media(card_id, "logo", db, admin)
    assert read.await_count == 3

    with pytest.raises(ForbiddenException, match="does not belong"):
        await router.get_parent_report_card_media(uuid4(), card_id, "passport", db, parent)
    current_card.status = ReportCardStatus.DRAFT
    with pytest.raises(NotFoundException):
        await router.get_student_report_card_media(card_id, "passport", db, student)
    with pytest.raises(NotFoundException):
        await router.get_parent_report_card_media(student_id, card_id, "passport", db, parent)
    current_card.status = ReportCardStatus.PUBLISHED
    with pytest.raises(NotFoundException):
        await router.get_student_report_card_media(
            card_id,
            "passport",
            db,
            Student(id=uuid4(), tenant_id=tenant_id),
        )
    assert read.await_count == 3


@pytest.mark.asyncio
async def test_r2_read_uses_bounded_range_and_closes_body_even_on_excess():
    storage = object.__new__(CloudflareR2MediaStorage)
    storage.bucket = "fixture-bucket"
    exact, too_large = BytesIO(b"123"), BytesIO(b"1234")
    get_object = Mock(side_effect=[{"Body": exact}, {"Body": too_large}])
    storage.__dict__["client"] = SimpleNamespace(get_object=get_object)

    assert await storage.read_object(object_key="trusted/key.png", max_bytes=3) == b"123"
    assert exact.closed
    with pytest.raises(ValueError, match="exceeds allowed size"):
        await storage.read_object(object_key="trusted/key.png", max_bytes=3)
    assert too_large.closed
    assert all(
        call.kwargs == {"Bucket": "fixture-bucket", "Key": "trusted/key.png", "Range": "bytes=0-3"}
        for call in get_object.call_args_list
    )
