"""Exercise actual staff Results handlers and Redis cache keys without external services."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.dependencies.db import get_db
from app.core.dependencies.route_guards import get_current_teacher, get_current_tenant_admin
from app.modules.academic_sync import cache
from app.modules.student_academics import result_read_cache, router
from app.modules.student_academics.service import StudentAcademicService
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["teacher", "tenant_admin"])
async def test_staff_results_cache_is_scoped_and_requires_fresh_database_guard(monkeypatch, role):
    teacher = role == "teacher"
    actor_class = TeacherMembership if teacher else TenantAdmin
    actor = actor_class(id=uuid4(), tenant_id=uuid4())
    app = FastAPI()
    app.include_router(router.teacher_router if teacher else router.tenant_admin_router)
    class_scope = uuid4()
    db_result = SimpleNamespace(scalar_one_or_none=lambda: class_scope)
    db = SimpleNamespace(execute=AsyncMock(return_value=db_result))
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_teacher if teacher else get_current_tenant_admin] = (
        lambda: actor
    )

    stored = {}
    epoch = 1

    def write(key, value, _ttl):
        stored[key] = value

    monkeypatch.setattr(cache, "read_generations", AsyncMock(side_effect=lambda *_: (epoch,)))
    monkeypatch.setattr(cache, "get_redis", object)
    monkeypatch.setattr(result_read_cache, "get_redis", object)
    monkeypatch.setattr(cache.CacheManager, "get_json", AsyncMock(side_effect=stored.get))
    monkeypatch.setattr(cache.CacheManager, "set_json", AsyncMock(side_effect=write))
    source = AsyncMock(return_value=([], 7))
    monkeypatch.setattr(StudentAcademicService, "list_results", source)

    term_id, session_id, scope_id = uuid4(), uuid4(), uuid4()
    params = {
        "academic_term_id": str(term_id),
        "academic_session_id": str(session_id),
        ("teacher_assignment_id" if teacher else "class_id"): str(scope_id),
    }
    route = f"/{'teachers' if teacher else 'tenant-admin'}/academics/results"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for _ in range(2):
            response = await client.get(route, params=params)
            assert response.status_code == 200, response.text
            assert response.json() == {"items": [], "total": 7}
            assert response.headers["cache-control"] == "private, no-store"
        assert source.await_count == 1  # Warm hit skips result and component assembly.
        assert db.execute.await_count == 2  # Membership scope is checked again on the hit.
        statement = db.execute.await_args.args[0]
        sql = str(statement)
        compiled = statement.compile().params.values()
        assert actor.tenant_id in compiled
        assert {term_id, session_id, scope_id}.issubset(compiled)
        assert "academic_terms.is_current IS true" in sql
        assert "academic_sessions.is_current IS true" in sql
        if teacher:
            assert actor.id in compiled
            assert "teacher_assignments.effective_from <= CURRENT_DATE" in sql
            assert "teacher_assignments.effective_to >= CURRENT_DATE" in sql

        assert (await client.get(route, params={**params, "skip": "10"})).status_code == 200
        assert source.await_count == 2  # The page is part of the key.
        epoch = 2
        assert (await client.get(route, params=params)).status_code == 200
        assert source.await_count == 3  # The authoritative generation changed.

        # Former or unavailable scopes still use the preexisting permissions and
        # loader, but do not read even a populated cache entry.
        db_result.scalar_one_or_none = lambda: None
        reads = cache.CacheManager.get_json.await_count
        source.return_value = ([], 0)
        response = await client.get(route, params=params)
        assert response.status_code == 200
        assert response.json() == {"items": [], "total": 0}
        assert cache.CacheManager.get_json.await_count == reads
        assert source.await_count == 4
        response = await client.get(route, params={"academic_term_id": str(term_id)})
        assert response.status_code == 200
        assert source.await_count == 5
        assert cache.CacheManager.get_json.await_count == reads
