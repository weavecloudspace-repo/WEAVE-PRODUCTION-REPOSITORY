"""Redis generation namespaces for optional academic read caches.

The generation lease is deliberately short and never extended by a cache hit.
A failed post-commit invalidation cannot preserve an old namespace indefinitely.
"""

from __future__ import annotations

from uuid import UUID, uuid4

from app.config.logging import get_logger
from app.core.cache.base import build_cache_key, tenant_prefix
from app.core.cache.redis import get_redis, get_runtime_redis

logger = get_logger(__name__)
GENERATION_LEASE_SECONDS = 120
GLOBAL_GENERATION_KEY = "global:academic:v2:generation"


def generation_key(tenant_id: UUID, scope: str) -> str:
    return build_cache_key(tenant_prefix(str(tenant_id)), "academic", "v2", "generation", scope)


async def read_generations(tenant_id: UUID, scopes: tuple[str, ...]) -> tuple[str, ...] | None:
    redis = get_redis()
    if redis is None:
        return None
    keys = [GLOBAL_GENERATION_KEY, *(generation_key(tenant_id, scope) for scope in scopes)]
    try:
        values = await redis.mget(keys)
        missing = [key for key, value in zip(keys, values, strict=True) if value is None]
        if missing:
            async with redis.pipeline(transaction=True) as pipe:
                for key in missing:
                    pipe.set(key, uuid4().hex, nx=True, ex=GENERATION_LEASE_SECONDS)
                pipe.mget(keys)
                values = (await pipe.execute())[-1]
        if any(value is None for value in values):
            return None
        return tuple(value.decode() if isinstance(value, bytes) else value for value in values)
    except Exception:
        logger.warning("Academic cache generation unavailable", exc_info=True)
        return None


async def invalidate_generations(keys: set[str]) -> bool:
    """Exact-key rotation; callers publish refetch hints only after success."""
    if not keys:
        return True
    redis = get_redis() or get_runtime_redis()
    if redis is None:
        return False
    try:
        ordered = sorted(keys)
        for start in range(0, len(ordered), 500):
            await redis.unlink(*ordered[start : start + 500])
        return True
    except Exception:
        logger.warning("Academic cache invalidation unavailable", exc_info=True)
        return False
