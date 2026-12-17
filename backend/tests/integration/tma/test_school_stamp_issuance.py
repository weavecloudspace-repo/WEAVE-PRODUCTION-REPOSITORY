from io import BytesIO
from uuid import uuid4

from fastapi import UploadFile
from PIL import Image
import pytest

from app.core.exceptions import NotFoundException
from app.core.storage.local import LocalMediaStorage
from app.modules.report_cards import school_stamp as stamps
from app.modules.report_cards.schemas import ReportCardGenerateRequest
from app.modules.report_cards.service import ReportCardService
from tests.integration.tma.test_comment_authoritative_transactions import seed_locked
from tests.integration.tma.test_report_publication_integrity import save_comment


def _upload(color):
    stream = BytesIO()
    Image.new("RGB", (128, 80), color).save(stream, "PNG")
    return stream.getvalue()


@pytest.mark.asyncio
async def test_issued_stamp_survives_replacement_and_removal(tma_world, tmp_path, monkeypatch):
    w = tma_world
    storage = LocalMediaStorage()
    storage.storage_root = tmp_path
    monkeypatch.setattr(stamps, "get_media_storage", lambda: storage)
    monkeypatch.setattr(stamps.settings, "MEDIA_STORAGE_PROVIDER", "local")
    student, _, _ = await seed_locked(w)
    await save_comment(w, student.id)
    await ReportCardService.generate(
        w.db,
        w.admin,
        ReportCardGenerateRequest(
            class_id=w.rooms[0].id, academic_session_id=w.session.id, academic_term_id=w.term.id
        ),
    )
    from app.modules.report_cards.repository import ReportCardRepository

    draft = await ReportCardRepository.get_current_draft(
        w.db, w.tenant.id, student.id, w.session.id, w.term.id
    )
    assert draft.school_stamp_asset_id is None
    data = _upload("blue")
    current = await stamps.save_stamp(
        w.db, w.admin, UploadFile(BytesIO(data), filename="ink.png"), None
    )
    assert (await stamps.get_state(w.db, w.tenant.id)).enabled
    await stamps.change_stamp(w.db, w.admin, current.asset_id, False)
    assert (await stamps.capture_stamp(w.db, w.tenant.id)).asset_id is None
    await stamps.change_stamp(w.db, w.admin, current.asset_id, True)
    issued = await ReportCardService.publish(w.db, w.admin, draft.id)
    assert issued.has_school_stamp and issued.school_stamp_date
    assert "school_stamp_asset_id" not in issued.model_dump()
    replacement = await stamps.save_stamp(
        w.db, w.admin, UploadFile(BytesIO(_upload("red")), filename="new.png"), current.asset_id
    )
    assert replacement.asset_id != current.asset_id
    await stamps.change_stamp(w.db, w.admin, replacement.asset_id, None)
    assert (await stamps.get_state(w.db, w.tenant.id)).asset_id is None
    with pytest.raises(NotFoundException):
        await stamps.read_stamp(w.db, w.tenant.id, current.asset_id, current_only=True)
    with pytest.raises(NotFoundException):
        await stamps.read_stamp(w.db, uuid4(), current.asset_id)
    report = await ReportCardService.get(w.db, w.admin, draft.id)
    assert report.school_stamp_asset_id == current.asset_id
    assert await stamps.read_stamp(w.db, w.tenant.id, report.school_stamp_asset_id) == (
        data,
        "image/png",
    )
