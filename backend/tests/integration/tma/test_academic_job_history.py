"""Completed job history must not erase request IDs, outcomes or work in progress."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, Response

from app.modules.academic_jobs import router
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from tests.fixtures.tenants import tenant as tenant_fixture


@pytest.mark.asyncio
async def test_completed_history_is_cleared_per_tenant_and_category(
    db_session, tenant, monkeypatch
):
    other_tenant = await tenant_fixture.__wrapped__(db_session)
    actor = SimpleNamespace(id=uuid4(), tenant_id=tenant.id)
    other_actor = SimpleNamespace(id=uuid4(), tenant_id=other_tenant.id)
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())

    def seed(kind, status, owner=actor):
        job = AcademicJob(
            id=uuid4(),
            tenant_id=owner.tenant_id,
            actor_id=owner.id,
            requested_by_id=owner.id,
            request_id=uuid4(),
            kind=kind,
            status=status,
            payload={},
            class_id=uuid4(),
            academic_session_id=uuid4(),
            academic_term_id=uuid4(),
            class_name="JSS 1 A",
            session_name="2026/2027",
            term_name="Second term",
            total=1,
            processed=int(status == "completed"),
            retryable=status == "failed",
            finished_at=datetime.now(timezone.utc) if status == "completed" else None,
        )
        db_session.add(job)
        return job

    completed = seed("result.reopen", "completed")
    queued = seed("result.reopen", "queued")
    running = seed("result.reopen", "running")
    failed = seed("result.reopen", "failed")
    report = seed("report.generate", "completed")
    other = seed("result.reopen", "completed", other_actor)
    await db_session.flush()
    target_id = uuid4()
    original_request_id = completed.request_id
    db_session.add(AcademicJobItem(job_id=completed.id, target_id=target_id, status="processed"))
    await db_session.commit()

    first = await router.clear_completed_history(db_session, actor, "results", BackgroundTasks())
    second = await router.clear_completed_history(db_session, actor, "results", BackgroundTasks())
    assert (first.cleared, second.cleared) == (1, 0)

    async def jobs(owner, category, *, active=False):
        page = await router.list_jobs(
            db_session, owner, Response(), category, active, status_filter=None, offset=0, limit=25
        )
        assert page.total == len(page.items)
        return {row.id for row in page.items}

    assert await jobs(actor, "results") == {queued.id, running.id, failed.id}
    assert await jobs(actor, "results", active=True) == {queued.id, running.id}
    assert await jobs(actor, "reports") == {report.id}
    assert await jobs(other_actor, "results") == {other.id}
    detail = await router.get_job(completed.id, db_session, actor, Response(), offset=0, limit=25)
    assert [item.target_id for item in detail.outcomes] == [target_id]
    await db_session.refresh(completed)
    assert completed.request_id == original_request_id
    assert completed.history_cleared_at is not None
