"""Execute one fenced, transactional chunk on the existing ARQ Heavy queue."""

import asyncio
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, insert, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.config.database import AsyncSessionLocal
from app.config.logging import get_logger
from app.core.cache.events import flush_cache_invalidation_events
from app.core.dependencies.route_guards import get_current_teacher, get_current_tenant_admin
from app.core.exceptions import AppException, ForbiddenException
from app.modules.academic_jobs import operations, teacher_comments
from app.modules.academic_jobs.dispatch import dispatch, publish_change, publish_teacher_change
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.realtime.publisher import RealtimePublisher
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin
from app.shared.mixins import utc_now

logger = get_logger(__name__)

BATCH_SIZE = 8
MAX_RUNNING_PER_TENANT = 2  # WorkerSettings.max_jobs remains unchanged.
RECOVERY_BATCH_SIZE = 25


async def _claim(db: AsyncSession, job: AcademicJob) -> bool:
    # Serialize admission for a tenant across worker replicas; this is not a
    # school-wide execution lock. It is released before any academic work.
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(f"academic-job-admission:{job.tenant_id}", 0),
            )
        )
    )
    running = await db.scalar(
        select(func.count())
        .select_from(AcademicJob)
        .where(
            AcademicJob.tenant_id == job.tenant_id,
            AcademicJob.status == "running",
        )
    )
    if (running or 0) >= MAX_RUNNING_PER_TENANT:
        return False
    blocking_job = await db.scalar(
        select(AcademicJob.id)
        .where(
            AcademicJob.tenant_id == job.tenant_id,
            AcademicJob.class_id == job.class_id,
            AcademicJob.academic_session_id == job.academic_session_id,
            AcademicJob.academic_term_id == job.academic_term_id,
            AcademicJob.id != job.id,
            or_(
                AcademicJob.status == "running",
                (
                    (AcademicJob.status == "queued")
                    & (tuple_(AcademicJob.created_at, AcademicJob.id) < (job.created_at, job.id))
                ),
            ),
        )
        .limit(1)
    )
    if blocking_job is not None:
        return False

    if job.targets_pending:
        # Same-class predecessors are terminal now. Select under the existing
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
                outcomes = await teacher_comments.execute_batch(db, actor, teacher_scope, ids)
        else:
            payload = operations.validate_payload(job.kind, job.payload)
            outcomes = await operations.execute_batch(db, actor, job.kind, payload, ids)
        if outcomes.keys() != set(ids):
            raise RuntimeError("A job chunk did not report exactly one outcome per target")
        for item in items:
            reason = outcomes[item.target_id]
            if reason is None:
                item.status = "processed"
                job.processed += 1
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
        job.finished_at = utc_now()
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
            await RealtimePublisher.publish_deferred_after_commit(db)
            await flush_cache_invalidation_events(db)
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
        job.finished_at = utc_now()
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
        await _mark_failed(
            tenant,
            job,
            revision,
            message=exc.detail,
            retryable=exc.status_code >= 500 or bool(exc.payload.get("writes_paused")),
        )
        return
    except Exception as exc:
        logger.error(
            "Academic job chunk failed",
            extra={"job_id": job_id, "error_type": type(exc).__name__},
        )
        await _mark_failed(
            tenant,
            job,
            revision,
            message="The job could not finish. Retry to resume the remaining records.",
            retryable=True,
        )
        return
    if next_step is None:
        return
    status, version = next_step
    if status == "running":
        # Dispatch a separate ARQ job to release the shared Heavy slot between chunks.
        await dispatch(tenant, job, version, pool=ctx.get("redis"))
    else:
        await recover_academic_jobs(ctx, tenant_id=tenant)


async def recover_academic_jobs(ctx: dict[str, Any], *, tenant_id: UUID | None = None) -> None:
    """Recover any lost dispatch, including a restart between chunks."""
    blocking = aliased(AcademicJob)
    running = aliased(AcademicJob)
    earlier_same_scope = (
        select(blocking.id)
        .where(
            blocking.tenant_id == AcademicJob.tenant_id,
            blocking.class_id == AcademicJob.class_id,
            blocking.academic_session_id == AcademicJob.academic_session_id,
            blocking.academic_term_id == AcademicJob.academic_term_id,
            or_(
                blocking.status == "running",
                and_(
                    blocking.status == "queued",
                    tuple_(blocking.created_at, blocking.id)
                    < tuple_(AcademicJob.created_at, AcademicJob.id),
                ),
            ),
        )
        .exists()
    )
    running_count = (
        select(func.count())
        .select_from(running)
        .where(
            running.tenant_id == AcademicJob.tenant_id,
            running.status == "running",
        )
        .scalar_subquery()
    )
    stmt = (
        select(AcademicJob.tenant_id, AcademicJob.id, AcademicJob.revision)
        .where(
            or_(
                AcademicJob.status == "running",
                and_(
                    AcademicJob.status == "queued",
                    ~earlier_same_scope,
                    running_count < MAX_RUNNING_PER_TENANT,
                ),
            )
        )
        .order_by(AcademicJob.updated_at, AcademicJob.id)
        .limit(RECOVERY_BATCH_SIZE)
    )
    if tenant_id is not None:
        stmt = stmt.where(AcademicJob.tenant_id == tenant_id)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(stmt)).all()
    for tenant, job, revision in rows:
        await dispatch(tenant, job, revision, pool=ctx.get("redis"), recover=True)
