"""A real worker commit must invalidate Redis before broadcasting academic changes."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock
from urllib.parse import urlparse

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import database
from app.config.settings import settings
from app.core.cache import redis as cache_redis
from app.core.queue import heavy_worker
from app.modules.academic_jobs import router, worker
from app.modules.academic_sync.generations import generation_key
from app.modules.realtime import publisher
from app.modules.realtime.broker import REALTIME_CHANNEL, RealtimeRedisBroker
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.student_academics.models import AcademicResultStatus, StudentSubjectResult
from app.modules.student_academics.schemas import StudentSubjectResultReopenRequest
from app.modules.student_academics.service import StudentAcademicService
from tests.integration.tma.test_academic_job_dependent_targets import enqueue
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


@pytest.mark.asyncio
async def test_worker_result_and_report_changes_reach_redis(
    tma_committed_world, test_engine, monkeypatch
):
    w = tma_committed_world
    url = settings.REDIS_URL
    if not url or urlparse(url).hostname not in ("localhost", "127.0.0.1"):
        pytest.skip("Requires isolated local Redis, as provided by integration CI.")
    monkeypatch.setattr(settings, "CACHE_ENABLED", True)
    monkeypatch.setattr(settings, "REALTIME_REDIS_URL", url)
    monkeypatch.setattr(cache_redis, "_redis_client", None)
    monkeypatch.setattr(cache_redis, "_runtime_redis_client", None)
    monkeypatch.setattr(heavy_worker, "initialize_sentry", Mock())
    monkeypatch.setattr(router.operations, "ensure_entitlement", AsyncMock())
    monkeypatch.setattr(worker, "_load_actor", AsyncMock(return_value=w.admin))
    monkeypatch.setattr(router.settings, "ACADEMIC_JOB_DEFER_RESULT_TARGETS", True)
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(database, "AsyncSessionLocal", sessions)
    broker = RealtimeRedisBroker()
    monkeypatch.setattr(publisher, "realtime_broker", broker)

    student, _, _ = await seed_locked(w)
    result = await w.db.scalar(
        select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
    )
    assert result is not None
    await StudentAcademicService.reopen_result(
        w.db, w.admin, result.id, StudentSubjectResultReopenRequest(reason="Reset fixture")
    )
    await w.db.commit()
    tenant_id, class_id = w.tenant.id, w.rooms[0].id
    keys = {
        "results": generation_key(tenant_id, f"results:class:{class_id}"),
        "report_cards": generation_key(tenant_id, f"report_cards:class:{class_id}"),
    }

    await heavy_worker.WorkerSettings.on_startup({})
    try:
        redis = cache_redis.get_redis()
        assert redis is not None

        async def perform(job, domain, expected_status):
            claimed = await worker._step(tenant_id, job.id, job.revision)
            assert claimed is not None and claimed[0] == "running"
            # Subscribe after the claim: setup/comment writes may publish their own hints.
            # A fresh subscription can only observe this committed job chunk.
            async with redis.pubsub() as subscription:
                await subscription.subscribe(REALTIME_CHANNEL)
                acknowledgement = await subscription.get_message(timeout=2)
                assert acknowledgement is not None and acknowledgement["type"] == "subscribe"
                await redis.set(keys[domain], "old-generation", ex=60)
                committed = await worker._step(tenant_id, job.id, claimed[1])
                assert committed is not None and committed[0] == "completed"
                async with asyncio.timeout(5):
                    while True:
                        message = await subscription.get_message(
                            ignore_subscribe_messages=True, timeout=1
                        )
                        if message is None:
                            continue
                        frame = json.loads(message["data"])
                        event, audience = frame["event"], frame["audience"]
                        if (
                            event["type"] == "academic.changed"
                            and audience["kind"] == "tenant_admins"
                            and audience["tenant_id"] == str(tenant_id)
                            and domain in event["data"]["domains"]
                        ):
                            break
            assert str(class_id) in event["data"]["class_ids"]
            assert str(w.term.id) in event["data"]["term_ids"]
            assert await redis.get(keys[domain]) is None
            async with sessions() as reader:
                if domain == "results":
                    current = await reader.get(StudentSubjectResult, result.id)
                else:
                    current = await reader.scalar(
                        select(ReportCard).where(
                            ReportCard.student_id == student.id,
                            ReportCard.superseded_at.is_(None),
                        )
                    )
                assert current is not None and current.status == expected_status

        for age, status in enumerate(
            (
                AcademicResultStatus.SUBMITTED,
                AcademicResultStatus.APPROVED,
                AcademicResultStatus.LOCKED,
            )
        ):
            job = await enqueue(
                w,
                "result.transition",
                age,
                target_status=status.value,
                confirmation="BULK_TRANSITION_RESULTS",
            )
            await perform(job, "results", status)

        await w.db.refresh(result)
        await ReportCommentService.save_teacher_comment(
            w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
        )
        await w.db.commit()
        generation = await enqueue(w, "report.generate", 3)
        await perform(generation, "report_cards", ReportCardStatus.DRAFT)
        publication = await enqueue(
            w, "report.publish", 4, confirmation="BULK_PUBLISH_REPORT_CARDS"
        )
        await perform(publication, "report_cards", ReportCardStatus.PUBLISHED)
    finally:
        redis = cache_redis.get_redis()
        if redis is not None:
            await redis.delete(*keys.values())
        await broker.stop()
        await cache_redis.close_redis()
