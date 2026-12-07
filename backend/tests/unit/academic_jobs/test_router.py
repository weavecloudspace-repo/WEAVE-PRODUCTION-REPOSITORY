from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy.dialects.postgresql import dialect

from app.core.exceptions import ConflictException, NotFoundException
from app.modules.academic_jobs import router
from app.modules.academic_jobs.schemas import AcademicJobCreate


def sample():
    actor = SimpleNamespace(id=uuid4(), tenant_id=uuid4())
    request = AcademicJobCreate(
        request_id=uuid4(),
        kind="result.transition",
        payload={
            "class_id": str(uuid4()),
            "academic_session_id": str(uuid4()),
            "academic_term_id": str(uuid4()),
            "target_status": "submitted",
            "confirmation": "BULK_TRANSITION_RESULTS",
        },
    )
    payload = router.operations.validate_payload(request.kind, request.payload)
    now = datetime.now(timezone.utc)
    job = SimpleNamespace(
        id=uuid4(),
        tenant_id=actor.tenant_id,
        requested_by_id=actor.id,
        actor_id=actor.id,
        request_id=request.request_id,
        kind=request.kind,
        payload=payload.model_dump(mode="json"),
        class_id=payload.class_id,
        academic_session_id=payload.academic_session_id,
        academic_term_id=payload.academic_term_id,
        class_name="JSS1 A",
        session_name="2026/2027",
        term_name="First term",
        status="queued",
        total=2,
        processed=0,
        skipped=0,
        error=None,
        retryable=False,
        attempt=0,
        revision=0,
        created_at=now,
        updated_at=now,
        finished_at=None,
    )
    return actor, request, job


@pytest.mark.asyncio
async def test_idempotent_resubmission_returns_job_without_loading_targets(monkeypatch):
    actor, request, job = sample()
    db = SimpleNamespace(scalar=AsyncMock(return_value=job), commit=AsyncMock())
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    targets = AsyncMock()
    monkeypatch.setattr(router.operations, "select_targets", targets)
    background = BackgroundTasks()
    response = await router.create_job(request, db, actor, background)
    assert response.id == job.id
    assert response.target_status == "submitted"
    assert response.class_name == "JSS1 A"
    assert background.tasks == []
    targets.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_same_request_id_rejects_changed_business_payload(monkeypatch):
    actor, request, job = sample()
    request.payload["target_status"] = "approved"
    db = SimpleNamespace(scalar=AsyncMock(return_value=job))
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    with pytest.raises(ConflictException):
        await router.create_job(request, db, actor, BackgroundTasks())


@pytest.mark.asyncio
async def test_job_lookup_cannot_cross_tenant():
    actor, _, job = sample()
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))
    with pytest.raises(NotFoundException):
        await router._lookup(db, actor, job.id, lock=True)
    statement = db.scalar.await_args.args[0].compile(dialect=dialect())
    assert "academic_jobs.tenant_id" in str(statement)
    assert actor.tenant_id in statement.params.values()


@pytest.mark.asyncio
async def test_retry_resumes_existing_progress_and_preserves_original_requester(monkeypatch):
    actor, _, job = sample()
    retry_actor = SimpleNamespace(id=uuid4(), tenant_id=actor.tenant_id)
    job.status = "failed"
    job.retryable = True
    job.revision = 12
    job.processed = 1
    job.attempt = 1
    db = SimpleNamespace(
        scalar=AsyncMock(side_effect=[job, None]),
        execute=AsyncMock(),
        commit=AsyncMock(),
        flush=AsyncMock(),
    )
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    background = BackgroundTasks()
    response = await router.retry_job(job.id, db, retry_actor, background)
    assert (response.id, response.status, response.attempt, response.processed) == (
        job.id,
        "queued",
        1,
        1,
    )
    assert (job.requested_by_id, job.actor_id, job.revision) == (actor.id, retry_actor.id, 13)
    db.commit.assert_awaited_once()
    assert len(background.tasks) == 1
    assert background.tasks[0].args == (job.tenant_id, job.id, 13)


@pytest.mark.asyncio
@pytest.mark.parametrize("category,prefix", [("results", "result."), ("reports", "report.")])
async def test_clear_history_updates_only_completed_jobs_in_scope(monkeypatch, category, prefix):
    actor, _, _ = sample()
    db = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(rowcount=2)), commit=AsyncMock()
    )
    entitlement = AsyncMock()
    monkeypatch.setattr(router.operations, "ensure_entitlement", entitlement)
    background = BackgroundTasks()

    response = await router.clear_completed_history(db, actor, category, background)

    statement = db.execute.await_args.args[0].compile(dialect=dialect())
    assert str(statement).startswith("UPDATE public.academic_jobs SET ")
    assert "academic_jobs.history_cleared_at IS NULL" in str(statement)
    assert actor.tenant_id in statement.params.values()
    assert prefix in statement.params.values()
    assert "completed" in statement.params.values()
    assert response.cleared == 2
    entitlement.assert_awaited_once_with(db, actor.tenant_id)
    db.commit.assert_awaited_once()
    assert len(background.tasks) == 1
    assert background.tasks[0].args == (actor.tenant_id,)
