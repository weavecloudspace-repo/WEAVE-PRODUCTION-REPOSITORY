"""Private, immutable stamp objects. Only the school's current selection can change."""

from datetime import date, datetime
import os
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.config.settings import settings
from app.core.exceptions import (
    AppException,
    BadRequestException,
    ConflictException,
    NotFoundException,
)
from app.core.storage.factory import get_media_storage
from app.modules.media.models import (
    MediaAsset,
    MediaOwnerType,
    MediaPurpose,
    MediaStatus,
    MediaStorageProvider,
    MediaUploadedByActorType,
    MediaVisibility,
)
from app.modules.media.validators import (
    DEFAULT_ALLOWED_IMAGE_TYPES,
    STAMP_MAX_BYTES,
    MediaValidationError,
    validate_uploaded_image,
)
from app.modules.tenant_admins.models import TenantAdmin
from app.shared.mixins import utc_now
from app.tenant_management.models import Tenant


class StampState(BaseModel):
    asset_id: UUID | None = None
    enabled: bool = False
    uploaded_at: datetime | None = None


class StampToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: UUID
    enabled: bool


class StampSnapshot(BaseModel):
    """Server-only snapshot taken once per issuance or durable job, including no stamp."""

    asset_id: UUID | None = None
    timezone: str = "Africa/Lagos"

    def publication_date(self, instant: datetime) -> date | None:
        if self.asset_id is None:
            return None
        try:
            zone = ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            zone = ZoneInfo("Africa/Lagos")
        return instant.astimezone(zone).date()


def _owned(tenant_id: UUID):
    return (
        MediaAsset.tenant_id == tenant_id,
        MediaAsset.owner_type == MediaOwnerType.TENANT,
        MediaAsset.owner_id == tenant_id,
        MediaAsset.purpose == MediaPurpose.SCHOOL_STAMP,
        MediaAsset.visibility == MediaVisibility.PRIVATE,
    )


def _current(tenant_id: UUID):
    return (
        *_owned(tenant_id),
        MediaAsset.is_current.is_(True),
        MediaAsset.status == MediaStatus.ACTIVE,
    )


async def capture_stamp(db: AsyncSession, tenant_id: UUID) -> StampSnapshot:
    row = (
        await db.execute(
            select(MediaAsset.id, Tenant.timezone)
            .join(Tenant, Tenant.id == MediaAsset.tenant_id)
            .where(*_current(tenant_id), Tenant.school_stamp_enabled.is_(True))
        )
    ).one_or_none()
    return StampSnapshot(asset_id=row[0], timezone=row[1]) if row else StampSnapshot()


async def get_state(db: AsyncSession, tenant_id: UUID) -> StampState:
    row = (
        await db.execute(
            select(MediaAsset.id, MediaAsset.created_at, Tenant.school_stamp_enabled)
            .join(Tenant, Tenant.id == MediaAsset.tenant_id)
            .where(*_current(tenant_id))
        )
    ).one_or_none()
    return StampState(asset_id=row[0], uploaded_at=row[1], enabled=row[2]) if row else StampState()


async def _lock_selection(
    db: AsyncSession, tenant_id: UUID, expected: UUID | None
) -> tuple[Tenant, MediaAsset | None]:
    tenant = await db.scalar(
        select(Tenant)
        .where(Tenant.id == tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if tenant is None:
        raise NotFoundException("School not found.")
    current = await db.scalar(select(MediaAsset).where(*_current(tenant_id)))
    if (current.id if current else None) != expected:
        raise ConflictException(
            "Another administrator changed the stamp. Reload before continuing."
        )
    return tenant, current


def _record(asset: MediaAsset, actor: TenantAdmin, action: str) -> None:
    metadata = asset.metadata_json or {}
    event = {"action": action, "by": str(actor.id), "at": utc_now().isoformat()}
    asset.metadata_json = {**metadata, "history": [*metadata.get("history", []), event]}


async def change_stamp(
    db: AsyncSession, actor: TenantAdmin, expected: UUID, enabled: bool | None
) -> StampState:
    tenant, asset = await _lock_selection(db, actor.tenant_id, expected)
    if asset is None:
        raise NotFoundException("School stamp not found.")
    tenant.school_stamp_enabled = bool(enabled)
    if enabled is None:
        # Logical removal preserves every reference held by issued reports and in-flight jobs.
        asset.is_current = False
        asset.status = MediaStatus.DELETED
        asset.deleted_at = utc_now()
        _record(asset, actor, "removed")
        result = StampState()
    else:
        _record(asset, actor, "activated" if enabled else "deactivated")
        result = StampState(asset_id=asset.id, uploaded_at=asset.created_at, enabled=enabled)
    await db.commit()
    return result


async def save_stamp(
    db: AsyncSession, actor: TenantAdmin, file: UploadFile, expected: UUID | None
) -> StampState:
    try:
        image = await validate_uploaded_image(file=file, purpose=MediaPurpose.SCHOOL_STAMP)
    except MediaValidationError as exc:
        raise BadRequestException(str(exc)) from exc
    tenant_id, asset_id = actor.tenant_id, uuid4()
    # This bucket may also serve public logos. Only ciphertext ever leaves the API.
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    data = nonce + AESGCM(key).encrypt(nonce, image.data, tenant_id.bytes + asset_id.bytes)
    storage = get_media_storage()
    try:
        obj = await storage.upload_object(
            object_key=f"tenants/{tenant_id}/school-stamps/{asset_id}.enc",
            data=data,
            content_type="application/octet-stream",
            visibility=MediaVisibility.PRIVATE,
            cache_control="private, no-store",
        )
    except (RuntimeError, OSError, ValueError) as exc:
        raise AppException(503, "Stamp storage is unavailable. Try again.") from exc
    try:
        tenant, old = await _lock_selection(db, tenant_id, expected)
        if old:
            old.is_current = False
            old.status = MediaStatus.REPLACED
            _record(old, actor, "replaced")
            await db.flush()
        asset = MediaAsset(
            id=asset_id,
            tenant_id=tenant_id,
            owner_type=MediaOwnerType.TENANT,
            owner_id=tenant_id,
            purpose=MediaPurpose.SCHOOL_STAMP,
            visibility=MediaVisibility.PRIVATE,
            storage_provider=MediaStorageProvider(settings.MEDIA_STORAGE_PROVIDER),
            bucket=obj.bucket,
            object_key=obj.object_key,
            stamp_key=key,
            content_type=image.content_type,
            extension=image.extension,
            size_bytes=image.size_bytes,
            width_px=image.width_px,
            height_px=image.height_px,
            checksum_sha256=image.checksum_sha256,
            cache_control="private, no-store",
            uploaded_by_actor_type=MediaUploadedByActorType.TENANT_ADMIN,
            uploaded_by_actor_id=actor.id,
        )
        _record(asset, actor, "uploaded_and_activated")
        db.add(asset)
        tenant.school_stamp_enabled = True
        await db.flush()
        if old:
            old.replaced_by_media_asset_id = asset_id
        result = StampState(asset_id=asset_id, enabled=True, uploaded_at=asset.created_at)
    except Exception:
        await db.rollback()
        try:
            await storage.delete_object(object_key=obj.object_key)
        except (RuntimeError, OSError, ValueError):
            # A failed cleanup leaves only ciphertext with no retained key.
            pass
        raise
    # A lost commit acknowledgement must never delete a possibly committed object.
    await db.commit()
    return result


async def read_stamp(
    db: AsyncSession, tenant_id: UUID, asset_id: UUID | None, *, current_only: bool = False
) -> tuple[bytes, str]:
    """The caller supplies an authorized report binding or requires the current admin selection."""
    if asset_id is None:
        raise NotFoundException("School stamp not found.")
    conditions = _current(tenant_id) if current_only else _owned(tenant_id)
    asset = await db.scalar(
        select(MediaAsset)
        .options(undefer(MediaAsset.stamp_key))
        .where(*conditions, MediaAsset.id == asset_id)
    )
    if (
        asset is None
        or not asset.stamp_key
        or asset.content_type not in DEFAULT_ALLOWED_IMAGE_TYPES
    ):
        raise NotFoundException("School stamp not found.")
    try:
        storage = get_media_storage()
        if (
            asset.bucket != getattr(storage, "bucket", None)
            or asset.storage_provider.value != settings.MEDIA_STORAGE_PROVIDER
        ):
            raise ValueError("Stamp storage mismatch")
        data = await storage.read_object(
            object_key=asset.object_key, max_bytes=STAMP_MAX_BYTES + 28
        )
        image = AESGCM(asset.stamp_key).decrypt(
            data[:12], data[12:], tenant_id.bytes + asset_id.bytes
        )
    except (InvalidTag, RuntimeError, OSError, ValueError) as exc:
        raise AppException(503, "The school stamp could not be loaded. Try again.") from exc
    return image, asset.content_type
