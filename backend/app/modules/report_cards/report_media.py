"""Media for a report whose tenant, student and report access are already verified."""

from typing import Literal, TypeAlias
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.core.storage.factory import MediaStorageConfigurationError, get_media_storage
from app.core.storage.local import LocalMediaStorage
from app.core.storage.r2 import CloudflareR2MediaStorage, CloudflareR2StorageError
from app.modules.media.models import (
    MediaAsset,
    MediaOwnerType,
    MediaPurpose,
    MediaStorageProvider,
    MediaVisibility,
)
from app.modules.media.repository import MediaAssetRepository

ReportMediaKind: TypeAlias = Literal["logo", "passport", "stamp"]
_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_PASSPORT_URL_DURATION = 300
_STORAGE_ERRORS = (MediaStorageConfigurationError, CloudflareR2StorageError, OSError, ValueError)


async def _get_report_media(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    student_id: UUID,
    kind: ReportMediaKind,
) -> MediaAsset | None:
    if kind == "stamp":
        return None  # Stamps require an authorized issuance binding.
    if kind == "logo":
        owner_type, owner_id = MediaOwnerType.TENANT, tenant_id
        purpose, visibility = MediaPurpose.SCHOOL_LOGO, MediaVisibility.PUBLIC
    else:
        owner_type, owner_id = MediaOwnerType.STUDENT, student_id
        purpose, visibility = MediaPurpose.STUDENT_PASSPORT, MediaVisibility.PRIVATE
    return await MediaAssetRepository.get_current_for_owner(
        db,
        tenant_id=tenant_id,
        owner_type=owner_type,
        owner_id=owner_id,
        purpose=purpose,
        visibility=visibility,
    )


def _storage_for_asset(asset: MediaAsset) -> CloudflareR2MediaStorage | LocalMediaStorage | None:
    storage = get_media_storage()
    if isinstance(storage, CloudflareR2MediaStorage):
        expected = MediaStorageProvider.R2
    elif isinstance(storage, LocalMediaStorage):
        expected = MediaStorageProvider.LOCAL
    else:
        return None
    if storage.bucket != asset.bucket or asset.storage_provider != expected:
        return None
    return storage


async def resolve_report_student_passport_url(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    student_id: UUID,
    existing_url: str | None,
) -> str | None:
    """Keep a renderable URL or presign the current private asset without updating it."""
    if existing_url:
        return existing_url
    asset = await _get_report_media(db, tenant_id=tenant_id, student_id=student_id, kind="passport")
    if asset is None:
        return None
    try:
        storage = _storage_for_asset(asset)
        if storage is None:
            return None
        return await storage.create_signed_url(
            object_key=asset.object_key, expires_in_seconds=_PASSPORT_URL_DURATION
        )
    except _STORAGE_ERRORS:
        # A stale/misconfigured attachment must not hide academic results.
        return None


async def read_report_media(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    student_id: UUID,
    kind: ReportMediaKind,
) -> tuple[bytes, str] | None:
    """Read bounded raster bytes from the current owned object; never request a stored URL."""
    asset = await _get_report_media(db, tenant_id=tenant_id, student_id=student_id, kind=kind)
    return await read_report_media_asset(asset, kind=kind)


async def read_report_media_asset(
    asset: MediaAsset | None, *, kind: ReportMediaKind
) -> tuple[bytes, str] | None:
    """Read an asset selected by an already-authorized, owner-scoped query."""
    limit = min(
        settings.MEDIA_MAX_LOGO_SIZE_BYTES
        if kind == "logo"
        else settings.MEDIA_MAX_PASSPORT_SIZE_BYTES,
        2 * 1024 * 1024,
    )
    if asset is None or asset.content_type not in _IMAGE_TYPES or not 0 < asset.size_bytes <= limit:
        return None
    try:
        storage = _storage_for_asset(asset)
        if storage is None:
            return None
        data = await storage.read_object(object_key=asset.object_key, max_bytes=limit)
        if not data or len(data) != asset.size_bytes:
            return None
        return data, asset.content_type
    except _STORAGE_ERRORS:
        return None
