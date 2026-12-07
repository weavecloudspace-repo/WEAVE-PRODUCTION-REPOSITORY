"""Check that grading lifecycle decisions serialize across database connections."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache.events import flush_cache_invalidation_events
from app.core.exceptions import BadRequestException, ConflictException
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import StudentTermTeacherComment, TeacherCommentStatus
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.grading_scale_lifecycle_router import (
    GradingScaleDeleteRequest,
    delete_grading_scale,
)
from app.modules.student_academics.models import (
    AcademicLifecycleAudit,
    GradingScale,
    StudentAssessmentScore,
    StudentSubjectResult,
)
from app.modules.student_academics.schemas import (
    GradingScaleUpdate,
    StudentSubjectResultReopenRequest,
)
from app.modules.student_academics.service import StudentAcademicService
from app.modules.tma.academic_guard import TMAAcademicGuard
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["edit", "delete"])
async def test_inactive_grading_scale_mutation_rechecks_after_concurrent_activation(
    tma_committed_world, test_engine, operation
):
    world = tma_committed_world
    scale = await world.add(
        GradingScale(
            tenant_id=world.tenant.id,
            min_score=70,
            max_score=100,
            grade="A",
            is_active=False,
        )
    )
    await world.db.commit()
    started = asyncio.Event()

    async def mutate():
        async with AsyncSession(test_engine, expire_on_commit=False) as db:
            started.set()
            if operation == "delete":
                await delete_grading_scale(
                    scale.id,
                    GradingScaleDeleteRequest(confirmation="DELETE_GRADING_SCALE"),
                    db,
                    world.admin,
                )
                return
            await StudentAcademicService.update_grading_scale(
                db,
                world.tenant.id,
                scale.id,
                GradingScaleUpdate(min_score=60),
            )

    try:
        async with AsyncSession(test_engine, expire_on_commit=False) as activation:
            await acquire_academic_lifecycle_lock(activation, tenant_id=world.tenant.id)
            task = asyncio.create_task(mutate())
            try:
                await asyncio.wait_for(started.wait(), timeout=3)
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), timeout=0.2)

                await StudentAcademicService.activate_grading_scale(
                    activation, world.tenant.id, scale.id
                )
                with pytest.raises(
                    ConflictException,
                    match="Active grading scales cannot be modified|Deactivate this grading scale before deleting",
                ):
                    await asyncio.wait_for(task, timeout=5)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        stored = await world.db.get(GradingScale, scale.id, populate_existing=True)
        assert stored.is_active
        assert stored.min_score == Decimal("70.00")
    finally:
        await world.db.execute(
            delete(GradingScale).where(GradingScale.tenant_id == world.tenant.id)
        )
        await world.db.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["deactivate_grade", "reopen_result"])
async def test_comment_submission_uses_committed_evidence_after_concurrent_mutation(
    tma_committed_world, test_engine, monkeypatch, mutation
):
    world = tma_committed_world
    student, _, scale = await seed_locked(world)
    result_id = (
        await world.db.execute(
            select(StudentSubjectResult.id).where(
                StudentSubjectResult.tenant_id == world.tenant.id,
                StudentSubjectResult.student_id == student.id,
            )
        )
    ).scalar_one()
    await world.db.commit()
    original = await ReportCommentService.save_teacher_comment(
        world.db,
        teacher=world.teachers[0],
        student_id=student.id,
        payload=payload(world),
        submit=True,
    )

    # Simulate both a cache outage during invalidation and an older reader
    # publishing a pre-mutation snapshot afterward. Submissions shouldn't read it.
    redis = SimpleNamespace(
        scan=AsyncMock(side_effect=ConnectionError("Redis unavailable")),
        unlink=AsyncMock(side_effect=ConnectionError("Redis unavailable")),
        delete=AsyncMock(side_effect=ConnectionError("Redis unavailable")),
    )
    monkeypatch.setattr("app.core.cache.manager.get_redis", lambda: redis)
    monkeypatch.setattr("app.modules.report_cards.cache.get_redis", lambda: redis)
    stale = AsyncMock(
        return_value={
            "expected_count": 1,
            "locked_count": 1,
            "performance_percentage": "75.00",
            "grading_scale_id": str(scale.id),
            "overall_grade": "A",
        }
    )
    monkeypatch.setattr(ReportReadinessCache, "get", stale)
    started = asyncio.Event()

    async def submit():
        async with AsyncSession(test_engine, expire_on_commit=False) as db:
            started.set()
            return await ReportCommentService.save_teacher_comment(
                db,
                teacher=world.teachers[0],
                student_id=student.id,
                payload=payload(world),
                submit=True,
            )

    try:
        async with AsyncSession(test_engine, expire_on_commit=False) as writer:
            if mutation == "deactivate_grade":
                await acquire_academic_lifecycle_lock(writer, tenant_id=world.tenant.id)
            else:
                await TMAAcademicGuard.lock(writer, world.tenant.id)
            task = asyncio.create_task(submit())
            try:
                await asyncio.wait_for(started.wait(), timeout=3)
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), timeout=0.2)
                if mutation == "deactivate_grade":
                    await StudentAcademicService.deactivate_grading_scale(
                        writer, world.tenant.id, scale.id
                    )
                else:
                    await StudentAcademicService.reopen_result(
                        writer,
                        world.admin,
                        result_id,
                        StudentSubjectResultReopenRequest(reason="Correct recorded score"),
                    )
                    # Redis invalidation is deferred to the enclosing request/worker boundary.
                    for operation in (redis.scan, redis.unlink, redis.delete):
                        operation.assert_not_awaited()
                assert await flush_cache_invalidation_events(writer) == 0
                if mutation == "deactivate_grade":
                    updated = await asyncio.wait_for(task, timeout=5)
                    assert updated.status == TeacherCommentStatus.SUBMITTED
                    assert updated.grade_snapshot is None
                else:
                    with pytest.raises(
                        BadRequestException, match="all expected results are locked"
                    ):
                        await asyncio.wait_for(task, timeout=5)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        if mutation == "reopen_result":
            assert any(call.await_count for call in (redis.scan, redis.unlink, redis.delete))
        stale.assert_not_awaited()
        stored = await world.db.get(StudentTermTeacherComment, original.id, populate_existing=True)
        assert stored.status == (
            TeacherCommentStatus.SUBMITTED
            if mutation == "deactivate_grade"
            else TeacherCommentStatus.NEEDS_REVIEW
        )
    finally:
        for model in (
            AcademicLifecycleAudit,
            StudentTermTeacherComment,
            StudentAssessmentScore,
            StudentSubjectResult,
            GradingScale,
        ):
            await world.db.execute(delete(model).where(model.tenant_id == world.tenant.id))
        await world.db.commit()
