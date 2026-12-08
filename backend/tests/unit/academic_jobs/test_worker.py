from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from app.core.exceptions import ConflictException
from app.modules.academic_jobs import worker


def _job(**kwargs):
    return SimpleNamespace(
        **(
            dict(
                id=uuid4(),
                tenant_id=uuid4(),
                class_id=uuid4(),
                academic_session_id=uuid4(),
                academic_term_id=uuid4(),
                actor_id=uuid4(),
                payload={},
                kind="report.generate",
                revision=4,
                attempt=1,
                status="running",
                total=2,
                targets_pending=False,
                processed=1,
                undoable_processed=0,
                skipped=0,
                refreshed=None,
                created_at=datetime.now(timezone.utc),
            )
            | kwargs
        )
    )


def _session_factory(db):
    @asynccontextmanager
    async def fake_session():
        yield db

    return fake_session


@pytest.mark.asyncio
async def test_admission_is_serialized_and_school_stays_ordered():
    job = _job(status="queued", attempt=0)
    db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock(side_effect=[uuid4()]))
    assert not await worker._claim(db, job)
    assert job.status == "queued"
    advisory = db.execute.await_args.args[0].compile(dialect=dialect())
    assert "pg_advisory_xact_lock" in str(advisory)
    blocking = db.scalar.await_args.args[0].compile(dialect=dialect())
    assert "tenant_id" in str(blocking)
    assert "created_at" in str(blocking)
    for key in ("class_id", "academic_session_id", "academic_term_id"):
        assert key not in str(blocking)
    db.scalar.side_effect = [None]
    assert await worker._claim(db, job)
    assert (job.status, job.attempt, job.revision) == ("running", 1, 5)


@pytest.mark.asyncio
async def test_chunk_accounts_for_all_targets_and_finalizes_only_at_end(monkeypatch):
    job = _job()
    target = SimpleNamespace(target_id=uuid4(), status="pending", reason=None)
    db = SimpleNamespace(
        scalar=AsyncMock(return_value=object()), scalars=AsyncMock(return_value=[target])
    )
    monkeypatch.setattr(worker, "get_current_tenant_admin", AsyncMock())
    monkeypatch.setattr(worker, "ensure_academic_write_window", AsyncMock())
    monkeypatch.setattr(worker.operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(worker.operations, "validate_payload", lambda *_: object())
    execute = AsyncMock(return_value={target.target_id: "No approved evidence."})
    finalize = AsyncMock()
    monkeypatch.setattr(worker.operations, "execute_batch", execute)
    monkeypatch.setattr(worker.operations, "finalize_job", finalize)
    await worker._run_chunk(db, job)
    assert target.status == "skipped"
    assert target.reason == "No approved evidence."
    assert (job.status, job.processed, job.skipped, job.revision) == ("completed", 1, 1, 5)
    finalize.assert_awaited_once()


@pytest.mark.asyncio
async def test_stale_delivery_cannot_execute_or_commit(monkeypatch):
    db = SimpleNamespace(scalar=AsyncMock(return_value=None), commit=AsyncMock())
    monkeypatch.setattr(worker, "AsyncSessionLocal", _session_factory(db))
    run = AsyncMock()
    monkeypatch.setattr(worker, "_run_chunk", run)
    assert await worker._step(uuid4(), uuid4(), 19) is None
    statement = db.scalar.await_args.args[0].compile(dialect=dialect())
    assert "academic_jobs.revision" in str(statement)
    assert "FOR UPDATE SKIP LOCKED" in str(statement)
    run.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_finalize_and_outcome_are_committed_by_same_step(monkeypatch):
    job = _job()
    events = []
    db = SimpleNamespace(
        scalar=AsyncMock(return_value=job),
        commit=AsyncMock(side_effect=lambda: events.append("commit")),
    )
    monkeypatch.setattr(worker, "AsyncSessionLocal", _session_factory(db))

    async def finish(session, current):
        assert session is db and current is job
        current.revision += 1
        current.status = "completed"
        events.append("domain+outcome")

    publish = AsyncMock(side_effect=lambda _: events.append("notify"))
    monkeypatch.setattr(worker, "_run_chunk", finish)
    monkeypatch.setattr(worker.RealtimePublisher, "publish_deferred_after_commit", publish)
    monkeypatch.setattr(worker, "flush_cache_invalidation_events", AsyncMock())
    assert await worker._step(job.tenant_id, job.id, job.revision) == ("completed", 5)
    assert events == ["domain+outcome", "commit", "notify"]


@pytest.mark.asyncio
async def test_failed_dispatch_does_not_reuse_commit_or_expose_exception(monkeypatch):
    tenant_id, job_id = uuid4(), uuid4()
    monkeypatch.setattr(worker, "_step", AsyncMock(side_effect=RuntimeError("private")))
    failure = AsyncMock(return_value=True)
    monkeypatch.setattr(worker, "_mark_failed", failure)
    monkeypatch.setattr(worker, "publish_change", AsyncMock())
    recover = AsyncMock()
    monkeypatch.setattr(worker, "_wake_next_schools", recover)
    await worker.process_academic_job({}, str(tenant_id), str(job_id), 1)
    assert failure.await_args.args == (tenant_id, job_id, 1)
    assert failure.await_args.kwargs["retryable"]
    assert "private" not in failure.await_args.kwargs["message"]
    recover.assert_awaited_once_with({})


@pytest.mark.asyncio
async def test_closed_academic_window_is_retryable_not_a_silent_skip(monkeypatch):
    tenant_id, job_id = uuid4(), uuid4()
    monkeypatch.setattr(
        worker,
        "_step",
        AsyncMock(side_effect=ConflictException("Writes paused.", payload={"writes_paused": True})),
    )
    failure = AsyncMock(return_value=True)
    monkeypatch.setattr(worker, "_mark_failed", failure)
    monkeypatch.setattr(worker, "publish_change", AsyncMock())
    recover = AsyncMock()
    monkeypatch.setattr(worker, "_wake_next_schools", recover)
    await worker.process_academic_job({}, str(tenant_id), str(job_id), 1)
    assert failure.await_args.kwargs == {"message": "Writes paused.", "retryable": True}
    recover.assert_awaited_once_with({})


@pytest.mark.asyncio
async def test_targets_are_frozen_only_when_admitted_then_reused(monkeypatch):
    job = _job(status="queued", targets_pending=True, total=0, processed=0, attempt=0)
    db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock(side_effect=[uuid4(), None, None]))
    actor = object()
    targets = AsyncMock(return_value=[uuid4(), uuid4()])
    monkeypatch.setattr(worker, "_load_actor", AsyncMock(return_value=actor))
    monkeypatch.setattr(worker, "ensure_academic_write_window", AsyncMock())
    monkeypatch.setattr(worker.operations, "validate_payload", lambda *_: object())
    monkeypatch.setattr(worker.operations, "select_targets", targets)

    assert not await worker._claim(db, job)
    assert job.targets_pending
    targets.assert_not_awaited()
    assert await worker._claim(db, job)
    assert (job.status, job.total, job.targets_pending) == ("running", 2, False)
    assert {row["target_id"] for row in db.execute.await_args.args[1]} == set(targets.return_value)
    job.status = "queued"  # A retry after target selection must not select again.
    assert await worker._claim(db, job)
    targets.assert_awaited_once()


@pytest.mark.asyncio
async def test_report_chunk_counts_refreshes_without_double_counting_processed(monkeypatch):
    job = _job(processed=0, total=2)
    targets = [SimpleNamespace(target_id=uuid4()) for _ in range(2)]
    db = SimpleNamespace(
        scalar=AsyncMock(return_value=object()), scalars=AsyncMock(return_value=targets)
    )
    monkeypatch.setattr(worker, "get_current_tenant_admin", AsyncMock())
    monkeypatch.setattr(worker, "ensure_academic_write_window", AsyncMock())
    monkeypatch.setattr(worker.operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(worker.operations, "validate_payload", lambda *_: object())

    async def execute(*_, refreshed_targets, **__):
        refreshed_targets.add(targets[1].target_id)
        return {target.target_id: None for target in targets}

    monkeypatch.setattr(worker.operations, "execute_batch", execute)
    monkeypatch.setattr(worker.operations, "finalize_job", AsyncMock())
    await worker._run_chunk(db, job)
    assert (job.status, job.processed, job.refreshed, job.skipped) == ("completed", 2, 1, 0)
