"""Publication sees only finalized class rankings, including across committed chunks."""

import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.academic_jobs import operations, worker
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.report_cards import bulk_service, service
from app.modules.report_cards.bulk_schemas import ReportCardBulkPublishRequest
from app.modules.report_cards.bulk_service import BulkReportCardService
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.schemas import ReportCardGenerateRequest
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import AcademicSession, AcademicSessionStatus
from app.modules.tenant_admins.models import TenantAdminStatus
from app.shared.mixins import utc_now
from tests.integration.tma.test_academic_job_school_fifo import make_job
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


@pytest.mark.asyncio
async def test_committed_prefix_cannot_publish_until_generation_retry_finalizes(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    w.admin.account_status = TenantAdminStatus.ACTIVE
    w.admin.is_verified = True
    student, _, _ = await seed_locked(w)
    await save_comment(w, student.id)
    scope = {
        "class_id": w.rooms[0].id,
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
    }
    generation = ReportCardGenerateRequest(**scope)
    bulk = ReportCardBulkPublishRequest(**scope, confirmation="BULK_PUBLISH_REPORT_CARDS")
    job = await w.add(
        make_job(
            w.tenant.id,
            w.admin.id,
            utc_now(),
            total=2,
            payload=generation.model_dump(mode="json"),
            **scope,
        )
    )
    # The absent target sorts last and is safely skipped, leaving a genuinely
    # committed first chunk for read-only observations on another connection.
    for target in (student.id, UUID(int=(1 << 128) - 1)):
        await w.add(AcademicJobItem(job_id=job.id, target_id=target))
    await w.db.commit()

    sessions = async_sessionmaker(test_engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(worker, "BATCH_SIZE", 1)
    monkeypatch.setattr(worker, "_publish_job_change", AsyncMock())
    monkeypatch.setattr(worker, "flush_cache_invalidation_events", AsyncMock())
    monkeypatch.setattr(worker.RealtimePublisher, "publish_deferred_after_commit", AsyncMock())
    monkeypatch.setattr(operations, "ensure_entitlement", AsyncMock())
    assert await worker._step(w.tenant.id, job.id, 0) == ("running", 1)

    written_uncommitted = asyncio.Event()
    release_writer = asyncio.Event()
    trying_to_publish = asyncio.Event()
    run_chunk = worker._run_chunk
    uncommitted_card_ids = []

    async def hold_first_chunk(db, locked_job):
        await run_chunk(db, locked_job)
        card = await ReportCardRepository.get_current_draft(
            db, w.tenant.id, student.id, w.session.id, w.term.id
        )
        assert card is not None and card.position is None
        uncommitted_card_ids.append(card.id)
        written_uncommitted.set()
        await release_writer.wait()

    async def publish_while_chunk_runs(card_id):
        async with sessions() as db:
            trying_to_publish.set()
            return await ReportCardService.publish(db, w.admin, card_id)

    with monkeypatch.context() as hold:
        hold.setattr(worker, "_run_chunk", hold_first_chunk)
        writer = asyncio.create_task(worker._step(w.tenant.id, job.id, 1))
        reader = None
        try:
            await asyncio.wait_for(written_uncommitted.wait(), 5)
            reader = asyncio.create_task(publish_while_chunk_runs(uncommitted_card_ids[0]))
            await asyncio.wait_for(trying_to_publish.wait(), 2)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(asyncio.shield(reader), 0.1)
            release_writer.set()
            assert await asyncio.wait_for(writer, 5) == ("running", 2)
            with pytest.raises(BadRequestException, match="rankings are not finalized"):
                await asyncio.wait_for(reader, 5)
        finally:
            release_writer.set()
            for task in (writer, reader):
                if task is not None and not task.done():
                    task.cancel()
            await asyncio.gather(
                *(task for task in (writer, reader) if task is not None),
                return_exceptions=True,
            )

    async with sessions() as db:
        card = await ReportCardRepository.get_current_draft(
            db, w.tenant.id, student.id, w.session.id, w.term.id
        )
        assert card is not None and card.position is None
        card_id = card.id
        with pytest.raises(BadRequestException, match="rankings are not finalized"):
            await ReportCardService.publish(db, w.admin, card_id)
        await db.rollback()

        synchronous = await BulkReportCardService.publish(db, w.admin, bulk)
        assert synchronous.processed == 0
        assert "rankings are not finalized" in synchronous.skipped[0].reason
        background = await operations.execute_batch(db, w.admin, "report.publish", bulk, [card_id])
        assert "rankings are not finalized" in background[card_id]

    assert await worker._mark_failed(
        w.tenant.id, job.id, 2, message="Synthetic interruption.", retryable=True
    )
    # Incidental reranking alone must not release the failed-prefix fence.
    async with sessions() as db:
        await ReportCardService._lock_academic_evidence(db, w.tenant.id)
        await ReportCardService._apply_class_positions(
            db, w.tenant.id, w.rooms[0].id, w.session.id, w.term.id
        )
        await db.commit()
        with pytest.raises(BadRequestException, match="rankings are not finalized"):
            await ReportCardService.publish(db, w.admin, card_id)

    # Give the failed job a normally requeued turn without replacing its pinned
    # checkpoint/targets. The worker then completes the still-pending item.
    async with sessions() as db:
        retry = await db.get(AcademicJob, job.id)
        assert retry is not None and retry.processed == 1
        retry.status = "queued"
        retry.finished_at = None
        retry.revision += 1
        await db.commit()
    assert await worker._step(w.tenant.id, job.id, 4) == ("running", 5)
    assert await worker._step(w.tenant.id, job.id, 5) == ("completed", 6)
    async with sessions() as db:
        published = await ReportCardService.publish(db, w.admin, card_id)
        assert published.position == 1 and published.position_out_of == 1


async def save_comment(w, student_id):
    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student_id, payload=payload(w), submit=True
    )


@pytest.mark.asyncio
async def test_full_class_ranking_repairs_legacy_partial_but_leaves_published_rank(
    tma_world, monkeypatch
):
    w = tma_world
    student, _, _ = await seed_locked(w)
    await save_comment(w, student.id)
    scope = {
        "class_id": w.rooms[0].id,
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
    }
    # Legacy synchronous generation could commit a draft with no position.
    draft, _ = await ReportCardService.generate_or_refresh_for_student(
        w.db,
        w.admin,
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
        expected_class_id=w.rooms[0].id,
    )
    await w.db.commit()
    with pytest.raises(BadRequestException, match="rankings are not finalized"):
        await ReportCardService.publish(w.db, w.admin, draft.id)

    await ReportCardService.generate(w.db, w.admin, ReportCardGenerateRequest(**scope))
    first = await ReportCardService.publish(w.db, w.admin, draft.id)
    assert first.position == 1 and first.position_out_of == 1
    other, _ = await w.student()
    other_card = await w.add(
        ReportCard(
            tenant_id=w.tenant.id,
            student_id=other.id,
            total_score=18,
            average_score=90,
            status=ReportCardStatus.DRAFT,
            generated_by_actor_type="tenant_admin",
            generated_by_actor_id=w.admin.id,
            **scope,
        )
    )
    writes = AsyncMock(wraps=ReportCardRepository.save)
    monkeypatch.setattr(ReportCardRepository, "save", writes)
    await ReportCardService._apply_class_positions(
        w.db, w.tenant.id, w.rooms[0].id, w.session.id, w.term.id
    )
    assert (other_card.position, other_card.position_out_of) == (1, 2)
    official = await w.db.get(ReportCard, first.id, populate_existing=True)
    assert (official.position, official.position_out_of) == (1, 1)
    writes.assert_not_awaited()  # one flush for every changed draft
    await w.db.refresh(other_card)
    assert (other_card.position, other_card.position_out_of) == (1, 2)


@pytest.mark.asyncio
async def test_old_failed_prefix_does_not_block_after_same_scope_generation_succeeds(tma_world):
    w = tma_world
    student, _, _ = await seed_locked(w)
    await save_comment(w, student.id)
    scope = {
        "class_id": w.rooms[0].id,
        "academic_session_id": w.session.id,
        "academic_term_id": w.term.id,
    }
    draft = await ReportCardService.generate_for_student(
        w.db,
        w.admin,
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    failed_at = utc_now()
    await w.add(
        make_job(
            w.tenant.id,
            w.admin.id,
            failed_at,
            status="failed",
            total=2,
            processed=1,
            finished_at=failed_at,
            **scope,
        )
    )
    await w.add(
        make_job(
            w.tenant.id,
            w.admin.id,
            utc_now(),
            status="completed",
            finished_at=utc_now(),
            **(scope | {"class_id": w.rooms[1].id}),
        )
    )
    with pytest.raises(BadRequestException, match="rankings are not finalized"):
        await ReportCardService.publish(w.db, w.admin, draft.id)
    await w.add(
        make_job(
            w.tenant.id, w.admin.id, utc_now(), status="completed", finished_at=utc_now(), **scope
        )
    )
    await w.add(make_job(w.tenant.id, w.admin.id, utc_now(), **scope))
    published = await ReportCardService.publish(w.db, w.admin, draft.id)
    assert published.position == 1 and published.position_out_of == 1


@pytest.mark.asyncio
async def test_sync_bulk_publish_rechecks_write_window_after_commit(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    student, _, _ = await seed_locked(w)
    await save_comment(w, student.id)
    draft = await ReportCardService.generate_for_student(
        w.db,
        w.admin,
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    bulk = ReportCardBulkPublishRequest(
        class_id=w.rooms[0].id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
        confirmation="BULK_PUBLISH_REPORT_CARDS",
    )
    monkeypatch.setattr(bulk_service, "BULK_REPORT_LIFECYCLE_BATCH_SIZE", 1)
    monkeypatch.setattr(
        BulkReportCardService,
        "_scope_card_ids",
        AsyncMock(return_value=[draft.id, UUID(int=(1 << 128) - 1)]),
    )
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)

    async with sessions() as db:
        commit = db.commit

        async def close_session_between_batches():
            await commit()
            async with sessions() as state_writer:
                session = await state_writer.get(AcademicSession, w.session.id)
                assert session is not None
                session.status = AcademicSessionStatus.CLOSING
                session.closing_started_at = utc_now()
                await state_writer.commit()

        monkeypatch.setattr(db, "commit", close_session_between_batches)
        with pytest.raises(ConflictException, match="current session is closing"):
            await BulkReportCardService.publish(db, w.admin, bulk)

    async with sessions() as db:
        official = await db.get(ReportCard, draft.id)
        assert official is not None and official.status == ReportCardStatus.PUBLISHED


@pytest.mark.asyncio
async def test_sync_class_generation_rolls_back_a_prefix_on_unexpected_failure(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    ready, _, _ = await seed_locked(w)
    await save_comment(w, ready.id)
    later, _ = await w.student(id=UUID(int=(1 << 128) - 1))
    await w.db.commit()
    form = ReportCardGenerateRequest(
        class_id=w.rooms[0].id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )
    generate_one = ReportCardService.generate_for_student
    attempted = []

    async def generate_or_fail(db, actor, **options):
        student_id = options["student_id"]
        attempted.append(student_id)
        if student_id == later.id:
            raise RuntimeError("Synthetic unexpected failure after the first chunk.")
        return await generate_one(db, actor, **options)

    monkeypatch.setattr(service, "BULK_REPORT_GENERATION_BATCH_SIZE", 1)
    monkeypatch.setattr(ReportCardService, "generate_for_student", generate_or_fail)
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)
    async with sessions() as db:
        with pytest.raises(RuntimeError, match="after the first chunk"):
            await ReportCardService.generate(db, w.admin, form)
        await db.rollback()
    assert attempted == [ready.id, later.id]
    async with sessions() as db:
        assert (
            await ReportCardRepository.get_current_draft(
                db, w.tenant.id, ready.id, w.session.id, w.term.id
            )
            is None
        )


@pytest.mark.parametrize("bulk", [False, True], ids=["student", "class"])
@pytest.mark.asyncio
async def test_sync_generation_refuses_a_closing_current_session(tma_world, bulk):
    w = tma_world
    student, _ = await w.student()
    w.session.status = AcademicSessionStatus.CLOSING
    w.session.closing_started_at = utc_now()
    await w.db.flush()
    target = {"class_id": w.rooms[0].id} if bulk else {"student_id": student.id}
    form = ReportCardGenerateRequest(
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
        **target,
    )
    with pytest.raises(ConflictException, match="current session is closing"):
        await ReportCardService.generate(w.db, w.admin, form)
    assert (
        await ReportCardRepository.get_current_draft(
            w.db, w.tenant.id, student.id, w.session.id, w.term.id
        )
        is None
    )
