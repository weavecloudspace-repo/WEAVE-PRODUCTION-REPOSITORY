from datetime import date, datetime, timezone
from io import BytesIO
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import UploadFile
from PIL import Image
import pytest

from app.core.exceptions import AppException, BadRequestException, ConflictException
from app.core.storage.local import LocalMediaStorage
from app.modules.report_cards import school_stamp as stamps
from app.modules.media.validators import STAMP_MAX_BYTES


def png() -> bytes:
    stream = BytesIO()
    Image.new("RGBA", (130, 70), (0, 0, 240, 100)).save(stream, "PNG")
    return stream.getvalue()


def test_snapshot_pins_date_in_school_timezone_across_job_retries():
    instant = datetime(2026, 12, 17, 23, 30, tzinfo=timezone.utc)
    original = stamps.StampSnapshot(asset_id=uuid4(), timezone="Africa/Lagos")
    frozen = stamps.StampSnapshot.model_validate(original.model_dump(mode="json"))
    assert frozen == original
    assert frozen.publication_date(instant) == date(2026, 12, 18)
    assert stamps.StampSnapshot().publication_date(instant) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [b"bad image", b"a" * (STAMP_MAX_BYTES + 1), b"<svg/>"])
async def test_invalid_uploads_cannot_replace_current_stamp(data):
    db = AsyncMock()
    with pytest.raises(BadRequestException):
        await stamps.save_stamp(
            db, SimpleNamespace(), UploadFile(BytesIO(data), filename="x.png"), None
        )
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_private_storage_roundtrip_and_tampering(monkeypatch, tmp_path):
    storage = LocalMediaStorage()
    storage.storage_root = tmp_path
    monkeypatch.setattr(stamps, "get_media_storage", lambda: storage)
    monkeypatch.setattr(stamps.settings, "MEDIA_STORAGE_PROVIDER", "local")
    actor = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    tenant = SimpleNamespace()
    db = AsyncMock()
    db.add = MagicMock()
    db.scalar.side_effect = [tenant, None]
    data = png()
    state = await stamps.save_stamp(db, actor, UploadFile(BytesIO(data), filename="ink.png"), None)
    asset = db.add.call_args.args[0]
    assert state.enabled and tenant.school_stamp_enabled
    assert asset.public_url is None and asset.cdn_url is None
    path = tmp_path / asset.object_key
    assert path.read_bytes() != data
    db.scalar.side_effect = None
    db.scalar.return_value = asset
    assert await stamps.read_stamp(db, actor.tenant_id, state.asset_id) == (data, "image/png")
    with pytest.raises(AppException, match="could not be loaded"):
        await stamps.read_stamp(db, uuid4(), state.asset_id)
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(AppException, match="could not be loaded"):
        await stamps.read_stamp(db, actor.tenant_id, state.asset_id)


@pytest.mark.asyncio
async def test_stale_removal_cannot_delete_a_replacement():
    db = AsyncMock()
    actor = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    db.scalar.side_effect = [SimpleNamespace(), SimpleNamespace(id=uuid4())]
    with pytest.raises(ConflictException):
        await stamps.change_stamp(db, actor, uuid4(), None)
    db.commit.assert_not_awaited()
