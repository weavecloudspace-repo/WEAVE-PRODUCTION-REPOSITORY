"""Redis-backed cache for report-card readiness derivations.

Readiness is derived state, never authority. Cache failures therefore fail open
and callers always retain the database-backed computation path.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config.logging import get_logger
from app.core.cache.events import queue_cache_key_invalidation, queue_cache_pattern_invalidation
from app.core.cache.redis import get_redis

if TYPE_CHECKING:
    from app.modules.student_academics.models import StudentSubjectResult

logger = get_logger(__name__)

# Keep percentage-only cache entries separate from legacy grade-aware readers.
READINESS_CACHE_VERSION = "v2"
READINESS_CACHE_TTL_SECONDS = 120


def _context_key(
    *,
    tenant_id: UUID,
    student_id: UUID,
    academic_session_id: UUID,
    academic_term_id: UUID,
) -> str:
    return (
        f"report-readiness:{READINESS_CACHE_VERSION}:"
        f"{tenant_id}:{student_id}:{academic_session_id}:{academic_term_id}"
    )


def _session_pattern(
    *,
    tenant_id: UUID,
    student_id: UUID,
    academic_session_id: UUID,
) -> str:
    return (
        f"report-readiness:{READINESS_CACHE_VERSION}:"
        f"{tenant_id}:{student_id}:{academic_session_id}:*"
    )


class ReportReadinessCache:
    """Small fail-open cache for one student/session/term readiness context."""

    @staticmethod
    async def get(
        *,
        tenant_id: UUID,
        student_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        generation: str | None = None,
    ) -> dict[str, Any] | None:
        redis = get_redis()
        if redis is None:
            return None
        key = _context_key(
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        if generation is not None:
            key = f"{key}:{generation}"
        try:
            raw = await redis.get(key)
            if not raw:
                return None
            value = json.loads(raw)
            return value if isinstance(value, dict) else None
        except Exception:
            logger.exception("Failed to read report readiness cache.")
            return None

    @staticmethod
    async def set(
        payload: dict[str, Any],
        *,
        tenant_id: UUID,
        student_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        generation: str | None = None,
    ) -> None:
        redis = get_redis()
        if redis is None:
            return
        key = _context_key(
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        if generation is not None:
            key = f"{key}:{generation}"
        try:
            await redis.set(
                key,
                json.dumps(payload, separators=(",", ":"), sort_keys=True),
                ex=READINESS_CACHE_TTL_SECONDS,
            )
        except Exception:
            logger.exception("Failed to write report readiness cache.")

    @staticmethod
    async def get_many(
        *,
        tenant_id: UUID,
        student_ids: set[UUID],
        academic_session_id: UUID,
        academic_term_id: UUID,
        generation: str | None = None,
    ) -> dict[UUID, dict[str, Any]]:
        redis = get_redis()
        if redis is None or not student_ids:
            return {}
        ids = sorted(student_ids)
        keys = [
            _context_key(
                tenant_id=tenant_id,
                student_id=student_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
            )
            for student_id in ids
        ]
        if generation is not None:
            keys = [f"{key}:{generation}" for key in keys]
        try:
            values = await redis.mget(keys)
        except Exception:
            logger.exception("Failed to batch-read report readiness cache.")
            return {}
        output: dict[UUID, dict[str, Any]] = {}
        for student_id, raw in zip(ids, values, strict=True):
            if not raw:
                continue
            try:
                value = json.loads(raw)
                if isinstance(value, dict):
                    output[student_id] = value
            except (ValueError, TypeError):
                logger.warning("Ignoring malformed report readiness cache entry.")
        return output

    @staticmethod
    async def set_many(
        payloads: dict[UUID, dict[str, Any]],
        *,
        tenant_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
        generation: str | None = None,
    ) -> None:
        redis = get_redis()
        if redis is None or not payloads:
            return
        try:
            async with redis.pipeline(transaction=False) as pipeline:
                for student_id, payload in payloads.items():
                    key = _context_key(
                        tenant_id=tenant_id,
                        student_id=student_id,
                        academic_session_id=academic_session_id,
                        academic_term_id=academic_term_id,
                    )
                    if generation is not None:
                        key = f"{key}:{generation}"
                    pipeline.set(
                        key,
                        json.dumps(payload, separators=(",", ":"), sort_keys=True),
                        ex=READINESS_CACHE_TTL_SECONDS,
                    )
                await pipeline.execute()
        except Exception:
            logger.exception("Failed to batch-write report readiness cache.")

    @staticmethod
    def defer_result_invalidation(db: AsyncSession, result: StudentSubjectResult) -> None:
        """Drop a readiness snapshot only after its result change commits."""
        ReportReadinessCache.defer_context_invalidation(
            db,
            tenant_id=result.tenant_id,
            student_id=result.student_id,
            academic_session_id=result.academic_session_id,
            academic_term_id=result.academic_term_id,
        )

    @staticmethod
    def defer_context_invalidation(
        db: AsyncSession,
        *,
        tenant_id: UUID,
        student_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
    ) -> None:
        """Register the cache key with the caller's transaction boundary."""
        queue_cache_key_invalidation(
            db,
            _context_key(
                tenant_id=tenant_id,
                student_id=student_id,
                academic_session_id=academic_session_id,
                academic_term_id=academic_term_id,
            ),
        )

    @staticmethod
    def defer_tenant_invalidation(db: AsyncSession, tenant_id: UUID) -> None:
        """Drop tenant readiness after a committed curriculum change."""
        queue_cache_pattern_invalidation(
            db, f"report-readiness:{READINESS_CACHE_VERSION}:{tenant_id}:*"
        )

    @staticmethod
    async def invalidate_context(
        *,
        tenant_id: UUID,
        student_id: UUID,
        academic_session_id: UUID,
        academic_term_id: UUID,
    ) -> None:
        redis = get_redis()
        if redis is None:
            return
        key = _context_key(
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
            academic_term_id=academic_term_id,
        )
        try:
            await redis.delete(key)
        except Exception:
            logger.exception("Failed to invalidate report readiness cache context.")

    @staticmethod
    async def invalidate_student_session(
        *,
        tenant_id: UUID,
        student_id: UUID,
        academic_session_id: UUID,
    ) -> None:
        """Invalidate every term cache entry for one student's session."""

        redis = get_redis()
        if redis is None:
            return
        pattern = _session_pattern(
            tenant_id=tenant_id,
            student_id=student_id,
            academic_session_id=academic_session_id,
        )
        try:
            batch: list[str] = []
            async for key in redis.scan_iter(match=pattern, count=100):
                batch.append(key)
                if len(batch) >= 100:
                    await redis.delete(*batch)
                    batch.clear()
            if batch:
                await redis.delete(*batch)
        except Exception:
            logger.exception("Failed to invalidate report readiness cache session.")
