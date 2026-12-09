"""Flush committed academic cache invalidation before realtime hints."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config.logging import get_logger
from app.modules.academic_sync.events import publish_academic_changes
from app.modules.academic_sync.generations import invalidate_generations
from app.modules.academic_sync.model_events import CHANGE_KEY, GENERATION_KEY, ORIGIN_KEY

logger = get_logger(__name__)


def set_request_origin(db: AsyncSession, request_id: str | None) -> None:
    if request_id is not None:
        try:
            db.info[ORIGIN_KEY] = str(UUID(request_id))
        except ValueError:
            pass


def has_pending_academic_changes(db: AsyncSession) -> bool:
    info = getattr(db, "info", None)
    return isinstance(info, dict) and bool(info.get(GENERATION_KEY) or info.get(CHANGE_KEY))


async def flush_academic_changes(db: AsyncSession) -> None:
    info = getattr(db, "info", None)
    if not isinstance(info, dict):
        return
    keys = info.pop(GENERATION_KEY, set())
    changes = info.pop(CHANGE_KEY, set())
    if not keys and not changes:
        return
    try:
        if not await invalidate_generations(keys):
            # Do not encourage clients to fetch an invalidation we could not
            # complete. The short non-renewing generation lease bounds recovery.
            return
        if changes:
            await publish_academic_changes(changes, origin=info.get(ORIGIN_KEY))
    except Exception:
        logger.warning("Academic post-commit refresh unavailable", exc_info=True)
