"""ARQ worker for database-heavy bulk import and progression jobs."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from arq import cron, func
from sqlalchemy import select
from typing import Any
from uuid import UUID

import app.models  # noqa: F401

from app.config.database import AsyncSessionLocal, engine  # noqa: E402
from app.config.logging import get_logger  # noqa: E402
from app.config.sentry import flush_sentry, initialize_sentry  # noqa: E402
from app.config.settings import settings  # noqa: E402
from app.core.cache.redis import close_redis, connect_redis  # noqa: E402
from app.core.queue.sentry import capture_worker_exceptions  # noqa: E402
from app.core.queue.arq import HEAVY_QUEUE_NAME, get_arq_redis_settings  # noqa: E402
from app.modules.cbt.results.rollback_worker import (
    process_cbt_result_rollback_job,
    recover_cbt_result_rollbacks,
)  # noqa: E402
from app.core.queue.context import (  # noqa: E402
    reset_current_bulk_import_job_id,
    set_current_bulk_import_job_id,
)
from app.modules.bulk_imports.live_service import BulkImportLiveService  # noqa: E402
from app.modules.bulk_imports.models import ImportJobStatus  # noqa: E402
from app.modules.bulk_imports.repository import ImportJobRepository  # noqa: E402
from app.modules.student_academics.lifecycle_repository import (  # noqa: E402
    StudentProgressionRepository,
)
from app.modules.student_academics.models import (  # noqa: E402
    StudentProgressionRunStatus,
)
from app.modules.students.scheduled_result_continuity import (  # noqa: E402
    ScheduledResultContinuityService,
)
from app.modules.tma.cancellation_service import TMACancellationService  # noqa: E402
from app.modules.tma.models import TMACancellationRun  # noqa: E402
from app.modules.tma.expiration_service import TMAExpirationService  # noqa: E402
from app.modules.tma.deadline_zero_service import TMADeadlineZeroService  # noqa: E402
from app.modules.tma.draft_deletion_service import TMADraftDeletionService  # noqa: E402
from app.modules.student_academics.session_closure_service import (  # noqa: E402
    SessionClosureService,
)
from app.modules.realtime.publisher import RealtimePublisher  # noqa: E402

from app.modules.academic_jobs.worker import (
    process_academic_job,
    recover_academic_jobs,
)  # noqa: E402

logger = get_logger(__name__)


@capture_worker_exceptions(queue_name=HEAVY_QUEUE_NAME)
async def process_bulk_import_job(
    ctx: dict[str, Any],
    job_id: str,
    tenant_id: str,
    actor_id: str,
    notify_on_completion: bool = True,
) -> dict[str, int | str]:
    """Process an import. Keep the unused last argument for old queue messages."""

    _ = ctx
    parsed_job_id = UUID(job_id)
    parsed_tenant_id = UUID(tenant_id)
    parsed_actor_id = UUID(actor_id)
    context_token = set_current_bulk_import_job_id(job_id)
    logger.info(
        "bulk_import.started",
        extra={"job_id": job_id, "tenant_id": tenant_id, "actor_id": actor_id},
    )
    try:
        async with AsyncSessionLocal() as db:
            try:
                result = await BulkImportLiveService.process_confirmed_import_job(
                    db=db,
                    tenant_id=parsed_tenant_id,
                    actor_id=parsed_actor_id,
                    job_id=parsed_job_id,
                )
            except Exception:
                await db.rollback()
                raise
    except Exception as exc:
        logger.exception(
            "bulk_import.failed",
            extra={"job_id": job_id, "tenant_id": tenant_id, "actor_id": actor_id},
        )
        async with AsyncSessionLocal() as failure_db:
            failed_job = await ImportJobRepository.get_job_by_id(
                db=failure_db,
                tenant_id=parsed_tenant_id,
                job_id=parsed_job_id,
                lock=True,
            )
            if failed_job is not None and failed_job.status in {
                ImportJobStatus.PENDING,
                ImportJobStatus.PROCESSING,
            }:
                await BulkImportLiveService._mark_job_failed(
                    db=failure_db,
                    import_job=failed_job,
                    actor_id=parsed_actor_id,
                    error_message=str(exc),
                )
        raise
    finally:
        reset_current_bulk_import_job_id(context_token)

    logger.info(
        "bulk_import.completed",
        extra={"job_id": job_id, "tenant_id": tenant_id, "bulk_import_result": result},
    )
    return result


@capture_worker_exceptions(queue_name=HEAVY_QUEUE_NAME)
async def process_session_progression_job(
    ctx: dict[str, Any],
    run_id: str,
    tenant_id: str,
) -> dict[str, int | str]:
    """Progress eligible students while preserving the existing lifecycle rules."""

    _ = ctx
    parsed_run_id = uuid.UUID(run_id)
    parsed_tenant_id = uuid.UUID(tenant_id)
    failure_exception: Exception | None = None

    logger.info(
        "session_progression.started",
        extra={"run_id": run_id, "tenant_id": tenant_id},
    )

    async with AsyncSessionLocal() as db:
        try:
            result = await SessionClosureService.process_progression_run(
                db,
                tenant_id=parsed_tenant_id,
                run_id=parsed_run_id,
            )
        except Exception as exc:
            failure_exception = exc
            await db.rollback()
        else:
            logger.info(
                "session_progression.completed",
                extra={"run_id": run_id, "tenant_id": tenant_id, **result},
            )
            return result

    if failure_exception is None:
        raise RuntimeError("Session progression failed without an exception.")

    logger.exception(
        "session_progression.failed",
        exc_info=(
            type(failure_exception),
            failure_exception,
            failure_exception.__traceback__,
        ),
        extra={"run_id": run_id, "tenant_id": tenant_id},
    )

    async with AsyncSessionLocal() as failure_db:
        run = await StudentProgressionRepository.get_run_by_id(
            failure_db,
            parsed_tenant_id,
            parsed_run_id,
            lock=True,
        )
        if run is not None and run.status != StudentProgressionRunStatus.COMPLETED:
            run.status = StudentProgressionRunStatus.FAILED
            run.completed_at = datetime.now(timezone.utc)
            run.failed_students = max(run.failed_students, 1)
            run.failure_reason = str(failure_exception)[:1000]
            await StudentProgressionRepository.save_run(failure_db, run)
            if run.initiated_by_admin_id is not None:
                await SessionClosureService._broadcast(
                    failure_db,
                    tenant_id=parsed_tenant_id,
                    actor_id=run.initiated_by_admin_id,
                    title="Academic session progression failed",
                    body=(
                        "The session remains in closing and academic writes remain paused. "
                        f"Review the progression status before retrying. Reason: {str(failure_exception)[:500]}"
                    ),
                    priority="urgent",
                )
            await failure_db.commit()
            await RealtimePublisher.publish_deferred_after_commit(failure_db)
            await SessionClosureService._publish_progression_event(
                run=run,
                event_type="academic_session.progression.failed",
            )
        raise failure_exception


@capture_worker_exceptions(queue_name=HEAVY_QUEUE_NAME)
async def process_tma_cancellation_job(
    ctx: dict[str, Any],
    run_id: str,
    tenant_id: str,
) -> dict[str, int | str]:
    """Reverse only verified TMA-owned scores, atomically."""
    _ = ctx
    parsed_tenant, parsed_run = UUID(tenant_id), UUID(run_id)
    try:
        async with AsyncSessionLocal() as db:
            return await TMACancellationService.process(
                db,
                tenant_id=parsed_tenant,
                run_id=parsed_run,
            )
    except Exception as exc:
        logger.exception("tma.cancellation.failed", extra={"run_id": run_id})
        async with AsyncSessionLocal() as failure_db:
            await TMACancellationService.mark_failed(
                failure_db,
                tenant_id=parsed_tenant,
                run_id=parsed_run,
                message=str(exc),
            )
        return {"status": "failed", "reversed_scores": 0}


async def poll_tma_cancellations(ctx: dict[str, Any]) -> dict[str, int]:
    """Recover pending jobs if enqueueing initially failed."""
    async with AsyncSessionLocal() as db:
        pending = (
            await db.execute(
                select(TMACancellationRun.id, TMACancellationRun.tenant_id)
                .where(TMACancellationRun.status == "pending")
                .order_by(TMACancellationRun.created_at)
                .limit(10)
            )
        ).all()
    for run_id, tenant_id in pending:
        await process_tma_cancellation_job(ctx, str(run_id), str(tenant_id))
    return {"processed": len(pending)}


@capture_worker_exceptions(queue_name=HEAVY_QUEUE_NAME)
async def process_tma_zero_grading_job(
    ctx: dict[str, Any], assignment_id: str, tenant_id: str, closed_at: str
) -> dict[str, int]:
    """Prompt, bounded grading of one immutable closure; never replay onto a new cycle."""
    from time import monotonic

    from app.config.settings import settings

    _ = ctx
    started = monotonic()
    closure_time = datetime.fromisoformat(closed_at)
    if closure_time.tzinfo is None:
        raise ValueError("TMA grading closure timestamp must be timezone-aware")
    totals = {"zeroed": 0, "blocked": 0, "pending": 0}
    logger.info(
        "tma.deadline_zero.job.started",
        extra={"assignment_id": assignment_id, "tenant_id": tenant_id},
    )
    for _batch in range(settings.TMA_ZERO_BATCHES_PER_POLL):
        if monotonic() - started >= settings.TMA_ZERO_POLL_BUDGET_SECONDS:
            break
        async with AsyncSessionLocal() as db:
            graded = await TMADeadlineZeroService.process_pending(
                db,
                tenant_ids={UUID(tenant_id)},
                assignment_id=UUID(assignment_id),
                closed_at=closure_time,
            )
        for key in totals:
            totals[key] += graded[key]
        if graded["blocked"] or not graded["zeroed"] or not graded["pending"]:
            break
    logger.info(
        "tma.deadline_zero.job.finished",
        extra={
            "assignment_id": assignment_id,
            "tenant_id": tenant_id,
            "duration_ms": round((monotonic() - started) * 1000, 2),
            **totals,
        },
    )
    return totals


async def poll_tma_deadlines(ctx: dict[str, Any]) -> dict[str, int]:
    """Bound each transaction and rotate work across tenants and assignments."""
    from time import monotonic
    from app.config.settings import settings

    _ = ctx
    started = monotonic()
    async with AsyncSessionLocal() as db:
        closed = await TMAExpirationService.close_due_assignments(db)
    totals = {"zeroed": 0, "blocked": 0, "pending": 0}
    seen_assignments: set[UUID] = set()
    for _batch in range(settings.TMA_ZERO_BATCHES_PER_POLL):
        if monotonic() - started >= settings.TMA_ZERO_POLL_BUDGET_SECONDS:
            break
        async with AsyncSessionLocal() as db:
            graded = await TMADeadlineZeroService.process_pending(
                db,
                skip_assignment_ids=seen_assignments,
                retry_cooldown_seconds=settings.TMA_ZERO_RETRY_COOLDOWN_SECONDS,
            )
        for key in totals:
            totals[key] += graded[key]
        if not any(graded.values()):
            break
    return {**closed, **totals}


async def poll_due_result_continuity(ctx: dict[str, Any]) -> dict[str, int]:
    """Activate due same-level result ownership changes in bounded transactions."""
    _ = ctx
    async with AsyncSessionLocal() as db:
        candidates = await ScheduledResultContinuityService.due_ids(db, limit=25)
    summary = {"activated": 0, "changed": 0, "failed": 0}
    for audit_id in candidates:
        try:
            async with AsyncSessionLocal() as db:
                changed = await ScheduledResultContinuityService.activate_one(db, audit_id)
            if changed is not None:
                summary["activated"] += 1
                summary["changed"] += changed
        except Exception:
            logger.exception(
                "Scheduled result continuity activation failed for audit %s.", audit_id
            )
            summary["failed"] += 1
            # The failing activation transaction rolls back independently.
            # Persist a short retry delay so other schools receive a turn.
            try:
                async with AsyncSessionLocal() as db:
                    await ScheduledResultContinuityService.defer_failed(db, audit_id)
            except Exception:
                logger.exception(
                    "Unable to record scheduled continuity retry for audit %s.", audit_id
                )
    return summary


async def poll_tma_draft_media_cleanup(ctx: dict[str, Any]) -> dict[str, int]:
    """Retry media cleanup after successful database deletion."""
    _ = ctx
    async with AsyncSessionLocal() as db:
        return await TMADraftDeletionService.cleanup_media(db)


async def startup(ctx: dict[str, Any]) -> None:
    """Initialize monitoring and the shared Redis client for committed writes."""

    _ = ctx

    initialize_sentry(
        service="worker-heavy",
    )
    await connect_redis()
    logger.info("Heavy worker started with %d execution slots.", settings.HEAVY_WORKER_MAX_JOBS)


async def shutdown(ctx: dict[str, Any]) -> None:
    """Dispose the worker's Redis, database and monitoring resources."""

    _ = ctx

    try:
        await close_redis()
    finally:
        try:
            await engine.dispose()
        finally:
            await flush_sentry()


class WorkerSettings:
    """Settings for bounded database-heavy job execution."""

    redis_settings = get_arq_redis_settings()
    queue_name = HEAVY_QUEUE_NAME
    functions = [
        func(process_academic_job, keep_result=0, timeout=120, max_tries=1),
        process_bulk_import_job,
        process_session_progression_job,
        process_cbt_result_rollback_job,
        process_tma_cancellation_job,
        process_tma_zero_grading_job,
    ]
    cron_jobs = [
        cron(recover_academic_jobs, second=40, unique=True, timeout=25),
        cron(
            poll_due_result_continuity,
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=True,
            unique=True,
            timeout=120,
            max_tries=1,
        ),
        cron(
            poll_tma_draft_media_cleanup,
            minute={1, 6, 11, 16, 21, 26, 31, 36, 41, 46, 51, 56},
            run_at_startup=True,
            unique=True,
            timeout=120,
            max_tries=1,
        ),
        cron(
            poll_tma_deadlines,
            minute=set(range(0, 60)),
            run_at_startup=True,
            unique=True,
            timeout=120,
            max_tries=1,
        ),
        cron(recover_cbt_result_rollbacks, minute=set(range(0, 60, 2)), unique=True),
        cron(
            poll_tma_cancellations,
            minute={3, 13, 23, 33, 43, 53},
            run_at_startup=True,
            unique=True,
            timeout=3600,
            max_tries=1,
        ),
    ]

    on_startup = startup
    on_shutdown = shutdown
    max_jobs = settings.HEAVY_WORKER_MAX_JOBS
    job_timeout = 3600
    keep_result = 3600
    max_tries = 3
    health_check_key = f"{HEAVY_QUEUE_NAME}:health"
