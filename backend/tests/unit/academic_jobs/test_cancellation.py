"""Academic cancellation cannot cross authorization or fenced execution boundaries."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from app.core.exceptions import ConflictException, NotFoundException
from app.modules.academic_jobs import router, teacher_router
from app.modules.academic_jobs.cancellation import can_cancel, cancel_locked_job


def _job(**overrides):
    return SimpleNamespace(
        **(
            dict(
                kind="result.reopen",
                status="running",
                processed=0,
                skipped=1,
                targets_pending=False,
                undoable_processed=0,
                revision=8,
                retryable=True,
            )
            | overrides
        )
    )


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"status": "queued"}, True),
        ({}, True),
        ({"processed": 2}, False),
        ({"processed": 2, "undoable_processed": 2}, True),
        ({"processed": 5001, "undoable_processed": 5001}, False),
        ({"kind": "report.publish", "processed": 1, "undoable_processed": 1}, False),
        ({"status": "completed"}, False),
        ({"status": "cancelled"}, False),
    ],
)
def test_cancellation_capability(values, expected):
    assert can_cancel(_job(**values)) is expected


@pytest.mark.asyncio
async def test_cancellation_boundary_fences_a_stale_delivery_and_is_idempotent():
    job = _job(status="queued", targets_pending=True)
    db = SimpleNamespace(execute=AsyncMock())
    actor_id = uuid4()

    assert await cancel_locked_job(db, job, actor_id=actor_id, actor_type="teacher")
    assert job.status == "cancelled"
    assert job.processed == 0 and job.skipped == 1
    assert not job.targets_pending and not job.retryable
    assert job.revision == 9
    assert job.cancelled_by_id == actor_id and job.cancelled_by_actor_type == "teacher"
    assert not await cancel_locked_job(db, job, actor_id=actor_id, actor_type="teacher")
    assert job.revision == 9
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_reopen_and_publication_refuse_untracked_committed_changes():
    db = SimpleNamespace(execute=AsyncMock())
    for job in [_job(processed=2), _job(kind="report.publish", processed=2)]:
        with pytest.raises(ConflictException, match="Nothing was cancelled"):
            await cancel_locked_job(db, job, actor_id=uuid4(), actor_type="tenant_admin")
        assert job.status == "running" and job.revision == 8
    db.execute.assert_not_awaited()


@pytest.mark.parametrize(("module", "teacher"), [(router, False), (teacher_router, True)])
@pytest.mark.asyncio
async def test_cancel_lookup_locks_only_roles_authorized_job(module, teacher):
    actor = SimpleNamespace(tenant_id=uuid4(), id=uuid4())
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))
    job_id = uuid4()
    with pytest.raises(NotFoundException):
        await module._lookup(db, actor, job_id, lock=True)
    statement = db.scalar.await_args.args[0].compile(dialect=dialect())
    where = str(statement).split("WHERE")[-1]
    assert "FOR UPDATE" in where
    assert "academic_jobs.tenant_id" in where
    assert "academic_jobs.kind" in where
    assert actor.tenant_id in statement.params.values()
    assert job_id in statement.params.values()
    if teacher:
        assert "academic_jobs.requested_by_id" in where
        assert "academic_jobs.actor_id" in where
        assert actor.id in statement.params.values()
    else:
        assert "NOT IN" in where
