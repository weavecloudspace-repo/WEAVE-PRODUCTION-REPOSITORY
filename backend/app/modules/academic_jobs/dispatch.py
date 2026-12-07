"""Best-effort ARQ dispatch backed by PostgreSQL recovery."""

import asyncio
from time import time
from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis
from arq.constants import result_key_prefix
from sqlalchemy import select

from app.config.database import AsyncSessionLocal
from app.config.logging import get_logger
from app.core.queue.arq import HEAVY_QUEUE_NAME, get_arq_redis_settings
from app.modules.academic_jobs.models import AcademicJob
from app.modules.academic_jobs.scheduling import unfinished_predecessor

logger = get_logger(__name__)


async def dispatch(
    tenant_id: UUID,
    job_id: UUID,
    revision: int,
    *,
    pool: ArqRedis | None = None,
    recover: bool = False,
    queued_head_only: bool = False,
) -> None:
    pool_owner = pool is None
    try:
        async with asyncio.timeout(4):
            if queued_head_only:
                # Do not flood Redis with younger jobs from a busy school.
                # Admission still rechecks under a lock after this best-effort hint.
                async with AsyncSessionLocal() as db:
                    ready = await db.scalar(
                        select(AcademicJob.id).where(
                            AcademicJob.id == job_id,
                            AcademicJob.tenant_id == tenant_id,
                            AcademicJob.revision == revision,
                            AcademicJob.status == "queued",
                            ~unfinished_predecessor(),
                        )
                    )
                if ready is None:
                    return
            if pool is None:
                pool = await create_pool(
                    get_arq_redis_settings(),
                    default_queue_name=HEAVY_QUEUE_NAME,
                    retry=0,
                )
            job_key = f"academic:{job_id}:{revision}"
            delivery = await pool.enqueue_job(
                "process_academic_job",
                str(tenant_id),
                str(job_id),
                revision,
                _queue_name=HEAVY_QUEUE_NAME,
                _job_id=job_key,
                _expires=3600,
            )
            if recover and delivery is None and await pool.exists(result_key_prefix + job_key):
                # A worker from before this handler existed can retain an "unknown
                # function" result. Stay fenced by the same database revision, but
                # give recovery a fresh, bounded delivery ID instead of deleting Redis state.
                await pool.enqueue_job(
                    "process_academic_job",
                    str(tenant_id),
                    str(job_id),
                    revision,
                    _queue_name=HEAVY_QUEUE_NAME,
                    _job_id=f"{job_key}:recover:{int(time()) // 60}",
                    _expires=120,
                )
    except Exception:
        # An active row remains discoverable in PostgreSQL even during a Redis outage.
        logger.warning("Academic job dispatch deferred", extra={"job_id": str(job_id)})
    finally:
        if pool_owner and pool is not None:
            try:
                async with asyncio.timeout(1):
                    await pool.aclose()
            except Exception:
                logger.warning("Academic job dispatch connection close failed")


async def publish_change(tenant_id: UUID) -> None:
    from app.modules.realtime.publisher import RealtimePublisher

    try:
        async with asyncio.timeout(3):
            await RealtimePublisher.to_tenant_admins(
                event_type="academic_job.changed",
                tenant_id=tenant_id,
                data={},
            )
    except Exception:
        # A missed notification must not lose/retry already committed academic writes.
        logger.warning("Academic job live notification unavailable")


async def publish_teacher_change(
    tenant_id: UUID,
    teacher_id: UUID,
    *,
    job_id: UUID | None = None,
    status: str | None = None,
) -> None:
    from app.modules.realtime.publisher import RealtimePublisher

    try:
        async with asyncio.timeout(3):
            await RealtimePublisher.to_actor(
                event_type="academic_job.changed",
                tenant_id=tenant_id,
                actor_type="teacher",
                actor_id=teacher_id,
                data={"job_id": str(job_id), "status": status} if job_id else {},
            )
    except Exception:
        logger.warning("Teacher academic job live notification unavailable")
