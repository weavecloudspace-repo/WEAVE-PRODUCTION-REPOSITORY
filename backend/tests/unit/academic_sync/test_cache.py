import asyncio
from uuid import uuid4

import pytest
from pydantic import BaseModel

from app.modules.academic_sync import cache


class Snapshot(BaseModel):
    marks: list[int]


@pytest.mark.asyncio
async def test_old_inflight_read_cannot_seed_new_generation_or_cross_actor_boundary(monkeypatch):
    entries = {}
    epoch = ("old",)
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def get_json(key):
        return entries.get(key)

    async def set_json(key, data, ttl):
        assert ttl == 60
        entries[key] = data

    async def read_generations(*_):
        return epoch

    async def fetch():
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            await release.wait()
            return Snapshot(marks=[10])
        return Snapshot(marks=[92])

    monkeypatch.setattr(cache, "get_redis", lambda: object())
    monkeypatch.setattr(cache, "read_generations", read_generations)
    monkeypatch.setattr(cache.CacheManager, "get_json", get_json)
    monkeypatch.setattr(cache.CacheManager, "set_json", set_json)

    kwargs = dict(
        db=object(),
        tenant_id=uuid4(),
        domain="results",
        actor_role="teacher",
        actor_id=uuid4(),
        resource="by_assignment",
        params={"assignment": uuid4(), "page": 1},
        ttl=60,
        response_model=Snapshot,
        fetch=fetch,
    )
    slow = asyncio.create_task(cache.cached_authorized_read(**kwargs))
    await entered.wait()
    epoch = ("new",)
    assert (await cache.cached_authorized_read(**kwargs)).marks == [92]
    release.set()
    assert (await slow).marks == [10]
    assert len(entries) == 1
    assert (await cache.cached_authorized_read(**kwargs)).marks == [92]
    assert calls == 2
    await cache.cached_authorized_read(**{**kwargs, "actor_id": uuid4()})
    await cache.cached_authorized_read(**{**kwargs, "tenant_id": uuid4()})
    assert calls == 4
    assert not cache._fill_locks


@pytest.mark.asyncio
async def test_cache_disabled_does_not_read_epoch(monkeypatch):
    async def fetch():
        return Snapshot(marks=[])

    monkeypatch.setattr(cache, "get_redis", lambda: None)
    assert (
        await cache.cached_authorized_read(
            db=object(),
            tenant_id=uuid4(),
            domain="results",
            actor_role="teacher",
            actor_id=uuid4(),
            resource="results",
            params={},
            ttl=60,
            response_model=Snapshot,
            fetch=fetch,
        )
    ).marks == []
