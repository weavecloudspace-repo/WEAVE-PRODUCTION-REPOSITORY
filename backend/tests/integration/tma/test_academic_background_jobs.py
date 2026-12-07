"""Exercise the real database and ARQ Heavy runner on an isolated academic class."""

from uuid import uuid4

import pytest
from arq import create_pool
from arq.constants import result_key_prefix
from arq.worker import Worker, func
from fastapi import BackgroundTasks, Response
from sqlalchemy import select

from app.core.queue.arq import HEAVY_QUEUE_NAME, get_arq_redis_settings
from app.modules.academic_jobs import operations
from app.modules.academic_jobs.router import create_job, get_job
from app.modules.academic_jobs.schemas import AcademicJobCreate
from app.modules.academic_jobs.worker import process_academic_job, recover_academic_jobs
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.student_academics.models import AcademicResultStatus, StudentSubjectResult
from app.modules.tenant_admins.models import TenantAdminStatus
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


@pytest.mark.asyncio
async def test_bulk_academic_lifecycle_runs_on_heavy_queue(tma_committed_world, monkeypatch):
    w = tma_committed_world

    # This fixture intentionally has no billing subscription; exercise every other real guard.
    async def approved_plan(*_args):
        return None

    monkeypatch.setattr(operations, "ensure_entitlement", approved_plan)
    w.admin.is_active = True
    w.admin.is_verified = True
    w.admin.account_status = TenantAdminStatus.ACTIVE
    student, _, _ = await seed_locked(w)
    student.class_id = w.rooms[0].id
    result = (
        await w.db.scalars(
            select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
        )
    ).one()
    await w.db.commit()

    # The dispatch path is real, but isolate its queue from other tests on the same Redis.
    queue = f"{HEAVY_QUEUE_NAME}:academic-integration:{uuid4()}"
    monkeypatch.setattr("app.modules.academic_jobs.dispatch.HEAVY_QUEUE_NAME", queue)
    scope = {
        "class_id": str(w.rooms[0].id),
        "academic_session_id": str(w.session.id),
        "academic_term_id": str(w.term.id),
    }

    async def run(kind, *, simulate_old_worker=False, **details):
        request = AcademicJobCreate(request_id=uuid4(), kind=kind, payload={**scope, **details})
        tasks = BackgroundTasks()
        job = await create_job(request, w.db, w.admin, tasks)
        assert job.status == "queued" and job.total == 1
        repeated = BackgroundTasks()
        assert (await create_job(request, w.db, w.admin, repeated)).id == job.id
        assert repeated.tasks == []
        if simulate_old_worker:
            pool = await create_pool(get_arq_redis_settings(), default_queue_name=queue)
            try:
                await pool.setex(f"{result_key_prefix}academic:{job.id}:0", 600, b"old-worker")
                await tasks()
                await recover_academic_jobs({"redis": pool}, tenant_id=w.tenant.id)
            finally:
                await pool.aclose()
        else:
            await tasks()

        worker = Worker(
            [func(process_academic_job, keep_result=0, max_tries=1)],
            redis_settings=get_arq_redis_settings(),
            queue_name=queue,
            burst=True,
            poll_delay=0.03,
            max_jobs=1,
            handle_signals=False,
        )
        try:
            await worker.async_run()
        finally:
            await worker.close()
        await w.db.commit()
        finished = await get_job(job.id, w.db, w.admin, Response(), 0, 100)
        assert (finished.status, finished.processed, finished.skipped, finished.attempt) == (
            "completed",
            1,
            0,
            1,
        ), finished
        assert finished.outcomes[0].status == "processed"
        assert finished.outcomes[0].admission_number == student.admission_number
        if kind.startswith("result."):
            assert finished.outcomes[0].subject_name == w.subject.name
        return finished

    await run(
        "result.reopen",
        simulate_old_worker=True,
        confirmation="BULK_REOPEN_RESULTS",
        reason="Integration test",
    )
    await w.db.refresh(result)
    assert result.status == AcademicResultStatus.DRAFT

    for status in ("submitted", "approved", "locked"):
        await run("result.transition", confirmation="BULK_TRANSITION_RESULTS", target_status=status)
        await w.db.refresh(result)
        assert result.status == AcademicResultStatus(status)

    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    await w.db.commit()
    await run("report.generate")
    card = (await w.db.scalars(select(ReportCard).where(ReportCard.student_id == student.id))).one()
    assert card.status == ReportCardStatus.DRAFT
    await run("report.archive", confirmation="BULK_ARCHIVE_REPORT_CARDS", reason="Integration test")
    await w.db.refresh(card)
    assert card.status == ReportCardStatus.ARCHIVED
    await run("report.reopen", confirmation="BULK_REOPEN_REPORT_CARDS", reason="Integration test")
    await w.db.refresh(card)
    assert card.status == ReportCardStatus.DRAFT
    await run("report.publish", confirmation="BULK_PUBLISH_REPORT_CARDS")
    await w.db.refresh(card)
    assert card.status == ReportCardStatus.PUBLISHED
