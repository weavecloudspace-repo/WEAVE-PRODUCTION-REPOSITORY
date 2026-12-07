"""PostgreSQL regressions for dependent jobs and durable target materialization."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.exceptions import ConflictException
from app.modules.academic_jobs import router, worker
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.academic_jobs.schemas import AcademicJobCreate
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import AcademicResultStatus, StudentSubjectResult
from app.modules.student_academics.schemas import StudentSubjectResultReopenRequest
from app.modules.student_academics.service import StudentAcademicService
from tests.integration.tma.test_academic_job_school_fifo import make_job
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


def scope(world):
    return dict(
        class_id=world.rooms[0].id,
        academic_session_id=world.session.id,
        academic_term_id=world.term.id,
    )


async def enqueue(world, kind, age, **parameters):
    response = await router.create_job(
        AcademicJobCreate(request_id=uuid4(), kind=kind, payload={**scope(world), **parameters}),
        world.db,
        world.admin,
        BackgroundTasks(),
    )
    job = await world.db.get(AcademicJob, response.id)
    # The rollback fixture uses a single outer database transaction, so set
    # explicit queue order instead of relying on its identical server NOW().
    job.created_at = datetime.now(timezone.utc) + timedelta(seconds=age)
    await world.db.commit()
    return job


async def perform(world, job, expected_target):
    locked = await worker._locked_job(world.db, job.tenant_id, job.id, job.revision)
    assert locked is job and await worker._claim(world.db, locked)
    assert not job.targets_pending and job.total == 1
    await world.db.commit()
    item = await world.db.get(AcademicJobItem, (job.id, expected_target))
    assert item is not None and item.status == "pending"
    await worker._run_chunk(world.db, job)
    await world.db.commit()
    assert job.status == "completed" and job.processed == 1


@pytest.mark.asyncio
async def test_submit_approve_lock_then_reopen_materialize_at_each_turn(tma_world, monkeypatch):
    w = tma_world
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(worker, "_load_actor", AsyncMock(return_value=w.admin))
    monkeypatch.setattr(router.settings, "ACADEMIC_JOB_DEFER_RESULT_TARGETS", True)
    student, _, _ = await seed_locked(w)
    result = await w.db.scalar(
        select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
    )
    await StudentAcademicService.reopen_result(
        w.db, w.admin, result.id, StudentSubjectResultReopenRequest(reason="Fixture reset to draft")
    )

    jobs = [
        await enqueue(
            w,
            "result.transition",
            i,
            target_status=status,
            confirmation="BULK_TRANSITION_RESULTS",
        )
        for i, status in enumerate(("submitted", "approved", "locked"))
    ]
    jobs.append(
        await enqueue(
            w,
            "result.reopen",
            3,
            confirmation="BULK_REOPEN_RESULTS",
            reason="Fixture reopen after locking",
        )
    )
    assert all(job.targets_pending and job.total == 0 for job in jobs)
    assert not await worker._claim(w.db, jobs[-1])
    for job, status in zip(
        jobs,
        (
            AcademicResultStatus.SUBMITTED,
            AcademicResultStatus.APPROVED,
            AcademicResultStatus.LOCKED,
            AcademicResultStatus.DRAFT,
        ),
        strict=True,
    ):
        await perform(w, job, result.id)
        await w.db.refresh(result)
        assert result.status == status


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh", [False, True])
async def test_publish_materializes_created_or_replacement_draft(tma_world, monkeypatch, refresh):
    w = tma_world
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(worker, "_load_actor", AsyncMock(return_value=w.admin))
    student, _, _ = await seed_locked(w)
    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    previous = None
    if refresh:
        prior = await ReportCardService.generate_for_student(
            w.db,
            w.admin,
            student_id=student.id,
            academic_session_id=w.session.id,
            academic_term_id=w.term.id,
            principal_comment="Fixture principal comment",
        )
        previous = await w.db.get(ReportCard, prior.id)
        assert previous is not None
        previous.is_outdated = True
        await w.db.flush()

    generation = await enqueue(w, "report.generate", 0)
    publication = await enqueue(w, "report.publish", 1, confirmation="BULK_PUBLISH_REPORT_CARDS")
    assert not generation.targets_pending and generation.total == 1
    assert publication.targets_pending and publication.total == 0
    assert not await worker._claim(w.db, publication)
    await perform(w, generation, student.id)

    draft = await ReportCardRepository.get_current_draft(
        w.db, w.tenant.id, student.id, w.session.id, w.term.id
    )
    assert draft is not None and (previous is None or draft.id != previous.id)
    await perform(w, publication, draft.id)
    await w.db.refresh(draft)
    assert draft.status == ReportCardStatus.PUBLISHED
    if previous is not None:
        previous = await w.db.get(ReportCard, previous.id, populate_existing=True)
        assert previous.status == ReportCardStatus.ARCHIVED


@pytest.mark.asyncio
async def test_retry_cannot_jump_a_later_started_job_in_its_academic_scope(tma_world, monkeypatch):
    w = tma_world
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    now = datetime.now(timezone.utc)
    older = await w.add(
        make_job(
            w.tenant.id, w.admin.id, now, status="failed", retryable=True, revision=4, **scope(w)
        )
    )
    # An unrelated completed job and a same-scope queued successor are not blockers.
    await w.add(
        make_job(
            w.tenant.id,
            w.admin.id,
            now + timedelta(seconds=1),
            status="completed",
            attempt=1,
        )
    )
    successor = await w.add(
        make_job(w.tenant.id, w.admin.id, now + timedelta(seconds=2), **scope(w))
    )
    first = await router.retry_job(older.id, w.db, w.admin, BackgroundTasks())
    assert first.status == "queued" and older.revision == 5

    older.status = "failed"
    older.retryable = True
    successor.status = "completed"
    successor.attempt = 1
    await w.db.commit()
    background = BackgroundTasks()
    with pytest.raises(ConflictException, match="queue a fresh action"):
        await router.retry_job(older.id, w.db, w.admin, background)
    assert older.status == "failed" and older.revision == 5 and not background.tasks


@pytest.mark.asyncio
async def test_stale_retry_cannot_race_a_successor_claim(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    now = datetime.now(timezone.utc)
    older = await w.add(
        make_job(w.tenant.id, w.admin.id, now, status="failed", retryable=True, **scope(w))
    )
    successor = await w.add(
        make_job(w.tenant.id, w.admin.id, now + timedelta(seconds=1), **scope(w))
    )
    await w.db.commit()
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)
    entered = asyncio.Event()
    acquire_from_retry = router.lock_school_admission

    async def observed_retry_lock(db, tenant_id):
        entered.set()
        await acquire_from_retry(db, tenant_id)

    monkeypatch.setattr(router, "lock_school_admission", observed_retry_lock)

    async def retry_older():
        async with sessions() as db:
            with pytest.raises(ConflictException, match="queue a fresh action"):
                await router.retry_job(older.id, db, w.admin, BackgroundTasks())

    async with sessions() as db:
        candidate = await worker._locked_job(db, w.tenant.id, successor.id, 0)
        assert candidate is not None and await worker._claim(db, candidate)
        # The newer worker holds admission across its uncommitted claim. The
        # retry must wait and then observe the claim, rather than jump the queue.
        request = asyncio.create_task(retry_older())
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert not request.done()
            await db.commit()
            await asyncio.wait_for(request, timeout=5)
        finally:
            if not request.done():
                request.cancel()
                with suppress(asyncio.CancelledError):
                    await request

    async with sessions() as db:
        actual = await db.get(AcademicJob, older.id)
        assert actual.status == "failed" and actual.revision == 0
