"""School-wide FIFO eligibility and fair discovery over durable academic jobs."""

from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.academic_jobs.models import AcademicJob


async def lock_school_admission(db: AsyncSession, tenant_id: UUID) -> None:
    """Coordinate worker admission and failed-job retries across all replicas."""
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(f"academic-job-admission:{tenant_id}", 0),
            )
        )
    )


async def has_started_successor(db: AsyncSession, job: AcademicJob) -> bool:
    """An old retry must not jump back into a class/period that has moved on."""
    return (
        await db.scalar(
            select(AcademicJob.id)
            .where(
                AcademicJob.tenant_id == job.tenant_id,
                AcademicJob.class_id == job.class_id,
                AcademicJob.academic_session_id == job.academic_session_id,
                AcademicJob.academic_term_id == job.academic_term_id,
                tuple_(AcademicJob.created_at, AcademicJob.id) > (job.created_at, job.id),
                AcademicJob.attempt > 0,
            )
            .limit(1)
        )
    ) is not None


def unfinished_predecessor() -> ColumnElement[bool]:
    """Only the head may run, even if Redis deliveries arrive out of order."""
    blocker = aliased(AcademicJob)
    return (
        select(blocker.id)
        .where(
            blocker.tenant_id == AcademicJob.tenant_id,
            blocker.id != AcademicJob.id,
            or_(
                blocker.status == "running",
                and_(
                    blocker.status == "queued",
                    tuple_(blocker.created_at, blocker.id)
                    < tuple_(AcademicJob.created_at, AcademicJob.id),
                ),
            ),
        )
        .correlate(AcademicJob)
        .exists()
    )


def dispatch_priority() -> ColumnElement:
    """Yield the next turn to schools which have waited since a school last finished.

    Only terminal jobs ordered before this head count as previous turns. The
    tenant/created index bounds that lookup; history visibility is immaterial.
    Running chunks stay recoverable without treating their waiting siblings as
    candidates. This is a discovery priority, not a cross-school database lock.
    """
    previous = aliased(AcademicJob)
    last_finished = (
        select(func.max(previous.finished_at))
        .where(
            previous.tenant_id == AcademicJob.tenant_id,
            previous.status.in_(("completed", "failed", "cancelled")),
            tuple_(previous.created_at, previous.id)
            < tuple_(AcademicJob.created_at, AcademicJob.id),
        )
        .correlate(AcademicJob)
        .scalar_subquery()
    )
    return case(
        (AcademicJob.status == "running", AcademicJob.updated_at),
        else_=func.greatest(AcademicJob.created_at, last_finished),
    )
