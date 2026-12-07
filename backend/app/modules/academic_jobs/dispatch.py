"""Best-effort ARQ dispatch backed by PostgreSQL recovery."""

import asyncio
from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis

from app.config.logging import get_logger
from app.core.queue.arq import HEAVY_QUEUE_NAME, get_arq_redis_settings

logger = get_logger(__name__)


async def dispatch(
    tenant_id: UUID,
    job_id: UUID,
    revision: int,
    *,
    pool: ArqRedis | None = None,
) -> None:
    pool_owner = pool is None
    try:
        async with asyncio.timeout(4):
            if pool is None:
                pool = await create_pool(
                    get_arq_redis_settings(),
                    default_queue_name=HEAVY_QUEUE_NAME,
                    retry=0,
                )
            await pool.enqueue_job(
                "process_academic_job",
                str(tenant_id),
                str(job_id),
                revision,
                _queue_name=HEAVY_QUEUE_NAME,
                _job_id=f"academic:{job_id}:{revision}",
                _expires=3600,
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
