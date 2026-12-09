"""Optional, generation-fenced Redis cache for authorized academic reads."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache.base import build_cache_key, hash_params, tenant_prefix
from app.core.cache.manager import CacheManager
from app.core.cache.redis import get_redis
from app.modules.academic_sync.generations import read_generations

_Response = TypeVar("_Response", bound=BaseModel)
_MAX_LOCAL_FILL_LOCKS = 128
_fill_locks: dict[str, tuple[asyncio.Lock, int]] = {}


def read_scopes(domain: str, resource: str, params: dict[str, Any]) -> tuple[str, ...]:
    """A broad configuration fence plus the narrow data scope for this read."""
    if domain == "results" and params.get("_cache_class_id"):
        return domain, f"{domain}:class:{params['_cache_class_id']}"
    if domain == "broadsheet" and params.get("student"):
        return domain, f"{domain}:student:{params['student']}"
    if domain == "report_cards":
        if resource == "generated-list":
            if params.get("class_id"):
                return domain, f"{domain}:class:{params['class_id']}"
            return domain, f"{domain}:list"
        if params.get("student_id"):
            return domain, f"{domain}:student:{params['student_id']}"
    return (domain,)


async def cached_authorized_read(
    *,
    db: AsyncSession,
    tenant_id: UUID,
    domain: str,
    actor_role: str,
    actor_id: UUID,
    resource: str,
    params: dict[str, Any],
    ttl: int,
    response_model: type[_Response],
    fetch: Callable[[], Awaitable[_Response]],
    scopes: tuple[str, ...] | None = None,
) -> _Response:
    """Call only after authorization. The loader runs in the caller's session.

    Acquiring an old-generation lock never grants access to new-generation
    data. The lock is bounded and process-local; no cross-replica leases.
    Only pass response models that contain no transient media credentials.
    """
    if get_redis() is None:
        return await fetch()
    scope_keys = scopes or read_scopes(domain, resource, params)
    generation = await read_generations(tenant_id, scope_keys)
    if generation is None:
        return await fetch()
    key = build_cache_key(
        tenant_prefix(str(tenant_id)),
        "academic",
        "v2",
        domain,
        hash_params({"generation": generation}),
        actor_role,
        actor_id,
        resource,
        hash_params(params),
    )

    async def read_cache() -> _Response | None:
        cached = await CacheManager.get_json(key)
        if cached is None:
            return None
        try:
            return response_model.model_validate(cached)
        except ValidationError:
            return None

    cached = await read_cache()
    if cached is not None:
        return cached

    entry = _fill_locks.get(key)
    if entry is None:
        if len(_fill_locks) >= _MAX_LOCAL_FILL_LOCKS:
            return await fetch()
        entry = (asyncio.Lock(), 0)
    lock, users = entry
    _fill_locks[key] = lock, users + 1
    try:
        async with lock:
            if users:
                # Only waiters need to recheck the namespace and leader's fill.
                if await read_generations(tenant_id, scope_keys) != generation:
                    return await fetch()
                cached = await read_cache()
                if cached is not None:
                    return cached
            value = await fetch()
            if await read_generations(tenant_id, scope_keys) == generation:
                await CacheManager.set_json(key, value.model_dump(mode="json"), ttl)
            return value
    finally:
        _, users = _fill_locks[key]
        if users == 1:
            del _fill_locks[key]
        else:
            _fill_locks[key] = lock, users - 1
