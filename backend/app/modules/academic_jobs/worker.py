"""Execute one fenced, transactional chunk on the existing ARQ Heavy queue."""

import asyncio
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config.database import AsyncSessionLocal
from app.config.logging import get_logger
from app.config.sentry import capture_exception
from app.config.settings import settings
from app.core.cache.events import flush_cache_invalidation_events
from app.core.dependencies.route_guards import get_current_teacher, get_current_tenant_admin
from app.core.exceptions import AppException, ForbiddenException
from app.modules.academic_jobs import operations, teacher_comments
from app.modules.academic_jobs.cancellation import (
    MAX_UNDO_ITEMS,
    add_draft_sql_versions,
    reopen_after,
    reopen_before,
)
from app.modules.academic_jobs.dispatch import dispatch, publish_change, publish_teacher_change
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.academic_jobs.scheduling import (
    dispatch_priority,
    lock_school_admission,
    unfinished_predecessor,
)
from app.modules.realtime.publisher import RealtimePublisher
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.subscriptions.subscription_enums import FeatureCode
from app.modules.teachers.models import TeacherMembership
from app.modules.report_cards.school_stamp import StampSnapshot, capture_stamp
from app.modules.tenant_admins.models import TenantAdmin
from app.shared.mixins import utc_now

logger = get_logger(__name__)

BATCH_SIZE = 8
RECOVERY_BATCH_SIZE = 25


async def _claim(db: AsyncSession, job: AcademicJob) -> bool:
    # Serialize admission for a tenant across worker replicas; this is not a
    # school-wide execution lock. It is released before any academic work.
    await lock_school_admission(db, job.tenant_id)
    blocking_job = await db.scalar(
        select(AcademicJob.id).where(
            AcademicJob.id == job.id,
            AcademicJob.tenant_id == job.tenant_id,
            unfinished_predecessor(),
        )
    )
    if blocking_job is not None:
        return False

    if job.targets_pending:
        # Same-school predecessors are terminal now. Select under the existing
        # lifecycle write lock and persist the IDs in this claim transaction.
        actor = await _load_actor(db, job)
        await ensure_academic_write_window(db, tenant_id=job.tenant_id)
        if isinstance(actor, TeacherMembership):
            teacher_scope = teacher_comments.scope_from_payload(job.payload)
            await operations.ensure_entitlement(db, job.tenant_id)
            selected = await teacher_comments.select_targets(db, actor, teacher_scope)
        else:
            payload = operations.validate_payload(job.kind, job.payload)
            selected = await operations.select_targets(db, actor, job.kind, payload)
        if job.kind == "report.publish":
            job.stamp_snapshot = (await capture_stamp(db, job.tenant_id)).model_dump(mode="json")
        ids = list(dict.fromkeys(selected))
        for offset in range(0, len(ids), 1000):
            await db.execute(
                insert(AcademicJobItem),
                [{"job_id": job.id, "target_id": target} for target in ids[offset : offset + 1000]],
            )
        job.total = len(ids)
        job.targets_pending = False
    job.status = "running"
    job.attempt += 1
    job.revision += 1
    return True


async def _locked_job(
    db: AsyncSession,
    tenant_id: UUID,
    job_id: UUID,
    revision: int,
) -> AcademicJob | None:
    return await db.scalar(
        select(AcademicJob)
        .where(
            AcademicJob.tenant_id == tenant_id,
            AcademicJob.id == job_id,
            AcademicJob.revision == revision,
            AcademicJob.status.in_(("queued", "running")),
        )
        .with_for_update(skip_locked=True)
    )


async def _load_actor(db: AsyncSession, job: AcademicJob) -> TenantAdmin | TeacherMembership:
    if job.kind in teacher_comments.TEACHER_COMMENT_KINDS:
        teacher = await db.scalar(
            select(TeacherMembership)
            .where(
                TeacherMembership.id == job.actor_id,
                TeacherMembership.tenant_id == job.tenant_id,
            )
            .options(selectinload(TeacherMembership.teacher_account))
        )
        if teacher is None or job.requested_by_id != teacher.id:
            raise ForbiddenException("The requesting teacher no longer has access.")
        return await get_current_teacher(teacher, db)

    actor = await db.scalar(
        select(TenantAdmin).where(
            TenantAdmin.id == job.actor_id,
            TenantAdmin.tenant_id == job.tenant_id,
        )
    )
    if actor is None:
        raise ForbiddenException("The requesting administrator no longer has access.")
    await get_current_tenant_admin(actor, db)
    return actor


async def _run_chunk(db: AsyncSession, job: AcademicJob) -> None:
    actor = await _load_actor(db, job)
    await operations.ensure_entitlement(db, job.tenant_id)
    await ensure_academic_write_window(db, tenant_id=job.tenant_id)
    items = list(
        await db.scalars(
            select(AcademicJobItem)
            .where(AcademicJobItem.job_id == job.id, AcademicJobItem.status == "pending")
            .order_by(AcademicJobItem.target_id)
            .limit(BATCH_SIZE)
        )
    )
    ids = [item.target_id for item in items]
    undo_evidence: dict[UUID, dict] = {}
    refreshed_targets: set[UUID] = set()
    if job.kind == "report.generate" and job.refreshed is None:
        job.refreshed = 0
    record_undo = job.total <= MAX_UNDO_ITEMS and job.undoable_processed == job.processed
    if ids:
        if isinstance(actor, TeacherMembership):
            teacher_scope = teacher_comments.scope_from_payload(job.payload)
            if job.kind == teacher_comments.SUBMIT_KIND:
                versions = job.payload.get("draft_versions")
                if not isinstance(versions, dict):
                    raise RuntimeError("Submission job has no frozen draft versions")
                outcomes = await teacher_comments.execute_submission_batch(
                    db, actor, teacher_scope, ids, draft_versions=versions
                )
            else:
                outcomes = await teacher_comments.execute_batch(
                    db,
                    actor,
                    teacher_scope,
                    ids,
                    undo_evidence=undo_evidence if record_undo else None,
                )
        else:
            payload = operations.validate_payload(job.kind, job.payload)
            if job.kind == "result.reopen" and record_undo:
                before = await reopen_before(db, job, ids)
                outcomes = await operations.execute_batch(db, actor, job.kind, payload, ids)
                undo_evidence = await reopen_after(db, job, before, outcomes)
            elif job.kind == "report.publish":
                # Old, partially completed jobs predate stamps. Keep the rest unstamped too.
                outcomes = await operations.execute_batch(
                    db,
                    actor,
                    job.kind,
                    payload,
                    ids,
                    stamp=StampSnapshot.model_validate(job.stamp_snapshot or {}),
                )
            elif job.kind == "report.generate":
                outcomes = await operations.execute_batch(
                    db,
                    actor,
                    job.kind,
                    payload,
                    ids,
                    undo_evidence=undo_evidence if record_undo else None,
                    refreshed_targets=refreshed_targets,
                )
            else:
                outcomes = await operations.execute_batch(db, actor, job.kind, payload, ids)
        if job.kind in {"report.generate", teacher_comments.KIND}:
            undo_evidence = await add_draft_sql_versions(db, job, undo_evidence)
        if outcomes.keys() != set(ids):
            raise RuntimeError("A job chunk did not report exactly one outcome per target")
        if refreshed_targets:
            job.refreshed = (job.refreshed or 0) + len(refreshed_targets)
        for item in items:
            reason = outcomes[item.target_id]
            if reason is None:
                item.status = "processed"
                job.processed += 1
                if item.target_id in undo_evidence:
                    item.undo_evidence = undo_evidence[item.target_id]
                    job.undoable_processed += 1
            else:
                item.status = "skipped"
                item.reason = reason[:500]
                job.skipped += 1
    if job.processed + job.skipped == job.total:
        if isinstance(actor, TeacherMembership):
            if not ids:
                # Validate scope even if claiming a class with no students.
                await teacher_comments.validate_scope(
                    db,
                    actor,
                    teacher_comments.scope_from_payload(job.payload),
                    require_current=job.kind == teacher_comments.SUBMIT_KIND,
                )
        else:
            await operations.finalize_job(
                db, actor, job.kind, operations.validate_payload(job.kind, job.payload)
            )
        job.status = "completed"
        job.finished_at = await _completion_time(db, job)
    elif not items:
        raise RuntimeError("Academic job counters do not match their durable targets")
    job.revision += 1


async def _step(tenant_id: UUID, job_id: UUID, revision: int) -> tuple[str, int] | None:
    async with AsyncSessionLocal() as db:
        job = await _locked_job(db, tenant_id, job_id, revision)
        if job is None:
            return None
        if job.status == "queued":
            if not await _claim(db, job):
                return None
        else:
            await _run_chunk(db, job)

        # This transaction contains both domain changes and progress; the next
        # delivery may only hold the incremented revision after commit.
        await db.commit()
        try:
            await flush_cache_invalidation_events(db)
            await RealtimePublisher.publish_deferred_after_commit(db)
        except Exception:
            logger.warning("Academic job post-commit notifications unavailable")
        state, version = job.status, job.revision
        teacher_id = job.actor_id if job.kind in teacher_comments.TEACHER_COMMENT_KINDS else None
    await _publish_job_change(tenant_id, job_id, teacher_id=teacher_id, status=state)
    return state, version


async def _publish_job_change(
    tenant_id: UUID, job_id: UUID, *, teacher_id: UUID | None, status: str
) -> None:
    if teacher_id is None:
        await publish_change(tenant_id)
    else:
        await publish_teacher_change(tenant_id, teacher_id, job_id=job_id, status=status)


async def _completion_time(db: AsyncSession, job: AcademicJob):
    # Successful ranking finalization and failed partial generations can come
    # from different worker replicas. Compare them against one database clock.
    if job.kind == "report.generate":
        return await db.scalar(select(func.clock_timestamp()))
    return utc_now()


async def _mark_failed(
    tenant_id: UUID,
    job_id: UUID,
    revision: int,
    *,
    message: str,
    retryable: bool,
) -> bool:
    async with AsyncSessionLocal() as db:
        job = await _locked_job(db, tenant_id, job_id, revision)
        if job is None:
            return False
        job.status = "failed"
        job.error = message[:500]
        job.retryable = retryable
        job.finished_at = await _completion_time(db, job)
        job.revision += 1
        await db.commit()
        teacher_id = job.actor_id if job.kind in teacher_comments.TEACHER_COMMENT_KINDS else None
    await _publish_job_change(tenant_id, job_id, teacher_id=teacher_id, status="failed")
    return True


async def process_academic_job(
    ctx: dict[str, Any],
    tenant_id: str,
    job_id: str,
    revision: int,
) -> None:
    """A stale queue message cannot repeat a committed academic chunk."""
    tenant, job = UUID(tenant_id), UUID(job_id)
    try:
        async with asyncio.timeout(100):
            next_step = await _step(tenant, job, revision)
    except AppException as exc:
        failed = await _mark_failed(
            tenant,
            job,
            revision,
            message=exc.detail,
            retryable=exc.status_code >= 500 or bool(exc.payload.get("writes_paused")),
        )
        if failed:
            await _wake_next_schools(ctx)
        return
    except Exception as exc:
        entitlement_denied = (
            isinstance(exc, HTTPException)
            and exc.status_code == status.HTTP_403_FORBIDDEN
            and isinstance(exc.detail, dict)
            and exc.detail.get("feature") == FeatureCode.BULK_ACADEMIC_OPERATIONS.value
        )
        if entitlement_denied:
            message = "Bulk academic operations are not available on your current plan."
        else:
            message = "The job could not finish. Retry to resume the remaining records."
            logger.error(
                "Academic job chunk failed",
                extra={"job_id": job_id, "error_type": type(exc).__name__},
            )
            # Raw exception strings or chained exceptions can embed SQL and
            # academic data. Report the stack, never the original exception.
            capture_exception(
                RuntimeError("Unexpected academic job chunk failure").with_traceback(
                    exc.__traceback__
                ),
                tags={"operation": "academic_job_chunk", "error_type": type(exc).__name__},
            )
        failed = await _mark_failed(
            tenant,
            job,
            revision,
            message=message,
            retryable=not entitlement_denied,
        )
        if failed:
            await _wake_next_schools(ctx)
        return
    if next_step is None:
        return
    next_status, version = next_step
    if next_status == "running":
        # Dispatch a separate ARQ job to release the shared Heavy slot between chunks.
        await dispatch(tenant, job, version, pool=ctx.get("redis"))
    else:
        # Offer available schools a turn before this school's next job.
        await _wake_next_schools(ctx)


async def wake_next_schools() -> None:
    await _wake_next_schools({})


async def _wake_next_schools(ctx: dict[str, Any]) -> None:
    try:
        # Between full cron sweeps, only refill available turns. Do not resend
        # every running school's continuation on each successful chunk or job.
        await recover_academic_jobs(ctx, queued_only=True, limit=settings.HEAVY_WORKER_MAX_JOBS)
    except Exception:
        logger.warning("Academic job queue wake deferred to recovery")


async def recover_academic_jobs(
    ctx: dict[str, Any],
    *,
    tenant_id: UUID | None = None,
    queued_only: bool = False,
    limit: int = RECOVERY_BATCH_SIZE,
) -> None:
    """Recover any lost dispatch, including a restart between chunks."""
    queued_head = and_(AcademicJob.status == "queued", ~unfinished_predecessor())
    stmt = (
        select(AcademicJob.tenant_id, AcademicJob.id, AcademicJob.revision)
        .where(queued_head if queued_only else or_(AcademicJob.status == "running", queued_head))
        .order_by(dispatch_priority(), AcademicJob.created_at, AcademicJob.id)
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(AcademicJob.tenant_id == tenant_id)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(stmt)).all()
    for tenant, job, revision in rows:
        await dispatch(tenant, job, revision, pool=ctx.get("redis"), recover=True)
