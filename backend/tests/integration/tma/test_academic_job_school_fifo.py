"""Real PostgreSQL: academic job turns and admission across independent workers."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import ConflictException
from app.modules.academic_jobs import router as admin_jobs
from app.modules.academic_jobs import worker
from app.modules.academic_jobs.models import AcademicJob
from app.modules.academic_jobs.scheduling import dispatch_priority, unfinished_predecessor
from app.tenant_management.models import Tenant
from tests.fixtures.tenants import tenant as tenant_fixture


def make_job(tenant_id, actor_id, created_at, **kwargs):
    return AcademicJob(
        **(
            dict(
                tenant_id=tenant_id,
                actor_id=actor_id,
                requested_by_id=actor_id,
                request_id=uuid4(),
                kind="report.generate",
                payload={},
                # Deliberately distinct class and period, even within a school.
                class_id=uuid4(),
                academic_session_id=uuid4(),
                academic_term_id=uuid4(),
                class_name="Fixture Class",
                session_name="Fixture Session",
                term_name="Fixture Term",
                status="queued",
                created_at=created_at,
                updated_at=created_at,
                total=0,
            )
            | kwargs
        )
    )


@pytest.mark.asyncio
async def test_postgres_serializes_school_heads_but_allows_other_schools(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    other_tenant = await tenant_fixture.__wrapped__(w.db)
    now = datetime.now(timezone.utc)
    first = make_job(w.tenant.id, w.admin.id, now - timedelta(minutes=3))
    second = make_job(w.tenant.id, w.admin.id, now - timedelta(minutes=2))
    other = make_job(other_tenant.id, w.admin.id, now - timedelta(minutes=1))
    for job in (first, second, other):
        await w.add(job)
    await w.db.commit()
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)

    async def claim(job):
        async with sessions() as db:
            current = await worker._locked_job(db, job.tenant_id, job.id, job.revision)
            assert current is not None
            admitted = await worker._claim(db, current)
            await db.commit()
            return admitted

    try:
        assert not await claim(second)
        admitted = await asyncio.wait_for(
            asyncio.gather(claim(first), claim(second), claim(other)), timeout=10
        )
        assert admitted == [True, False, True]

        # Only a running head and a head from a different ready school are candidates.
        dispatched = AsyncMock()
        monkeypatch.setattr(worker, "dispatch", dispatched)
        monkeypatch.setattr(worker, "AsyncSessionLocal", sessions)
        await worker.recover_academic_jobs({}, tenant_id=w.tenant.id)
        assert [call.args[1] for call in dispatched.await_args_list] == [first.id]

        async with sessions() as db:
            prior = await db.get(AcademicJob, first.id)
            assert prior is not None and prior.status == "running"
            prior.status = "completed"
            prior.finished_at = now
            await db.commit()
        assert await claim(second)

        # Check the recovery turn order after a school has yielded once.
        async with sessions() as db:
            second_row = await db.get(AcademicJob, second.id)
            other_row = await db.get(AcademicJob, other.id)
            assert second_row is not None and other_row is not None
            second_row.status = "queued"
            other_row.status = "queued"
            await db.commit()

        # Avoid shared fixtures in the catch-up view while using the real SQL.
        async with sessions() as db:
            ordered = (
                await db.scalars(
                    select(AcademicJob.id)
                    .where(
                        AcademicJob.id.in_((second.id, other.id)),
                        ~unfinished_predecessor(),
                    )
                    .order_by(dispatch_priority(), AcademicJob.created_at, AcademicJob.id)
                )
            ).all()
        assert list(ordered) == [other.id, second.id]
    finally:
        await w.db.rollback()
        await w.db.execute(delete(AcademicJob).where(AcademicJob.tenant_id == other_tenant.id))
        await w.db.execute(delete(Tenant).where(Tenant.id == other_tenant.id))
        await w.db.commit()


@pytest.mark.asyncio
async def test_queued_cancel_serializes_with_claim_and_fences_old_delivery(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    now = datetime.now(timezone.utc)
    starting = await w.add(make_job(w.tenant.id, w.admin.id, now - timedelta(seconds=1)))
    queued = await w.add(make_job(w.tenant.id, w.admin.id, now))
    await w.db.commit()
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)
    monkeypatch.setattr(admin_jobs.operations, "ensure_entitlement", AsyncMock())
    entered = asyncio.Event()

    async def try_to_cancel_starting():
        async with sessions() as db:
            entered.set()
            with pytest.raises(ConflictException, match="Only queued"):
                await admin_jobs.cancel_job(starting.id, db, w.admin, BackgroundTasks())

    async with sessions() as db:
        claimed = await worker._locked_job(db, starting.tenant_id, starting.id, 0)
        assert claimed is not None and await worker._claim(db, claimed)
        request = asyncio.create_task(try_to_cancel_starting())
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            assert not request.done()
            await db.commit()
            await asyncio.wait_for(request, timeout=5)
        finally:
            if not request.done():
                request.cancel()
                with suppress(asyncio.CancelledError):
                    await request

    async with sessions() as db:
        started = await db.get(AcademicJob, starting.id)
        assert started is not None and started.status == "running" and started.processed == 0
        assert started.cancelled_by_id is None

    async with sessions() as db:
        background = BackgroundTasks()
        response = await admin_jobs.cancel_job(queued.id, db, w.admin, background)
        assert response.status == "cancelled" and not response.can_cancel
        assert len(background.tasks) == 1
        replay = await admin_jobs.cancel_job(queued.id, db, w.admin, background)
        assert replay.status == "cancelled"
        assert len(background.tasks) == 1
        assert await worker._locked_job(db, queued.tenant_id, queued.id, 0) is None
