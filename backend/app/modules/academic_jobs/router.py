"""Tenant admin endpoints for submitting and tracking background academic work."""

from typing import Annotated, Literal, Protocol
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError

from app.config.settings import settings
from app.core.dependencies.db import DbSession
from app.core.dependencies.route_guards import get_current_tenant_admin
from app.core.exceptions import BadRequestException, ConflictException, NotFoundException
from app.modules.academic_jobs import operations
from app.modules.academic_jobs.cancellation import (
    busy_cancel_error,
    can_cancel,
    cancel_locked_job,
    is_lock_timeout,
    set_lock_timeout,
)
from app.modules.academic_jobs.dispatch import dispatch, publish_change
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.academic_jobs.outcome_labels import label_outcomes
from app.modules.academic_jobs.scheduling import has_started_successor, lock_school_admission
from app.modules.academic_jobs.schemas import (
    AcademicJobCreate,
    AcademicJobDetail,
    AcademicJobHistoryClear,
    AcademicJobList,
    AcademicJobStatus,
    AcademicJobSummary,
)
from app.modules.academic_jobs.teacher_comments import TEACHER_COMMENT_KINDS
from app.modules.academic_jobs.worker import wake_next_schools
from app.modules.classes.models import AcademicLevel, ArmLabel, ClassRoom
from app.modules.student_academics.models import AcademicSession, AcademicTerm
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.tenant_admins.models import TenantAdmin

router = APIRouter(prefix="/tenant-admin/academic/jobs", tags=["Academic Jobs"])
Admin = Annotated[TenantAdmin, Depends(get_current_tenant_admin)]
Category = Literal["results", "reports"]


def _category_filter(category: Category):
    return AcademicJob.kind.startswith("result." if category == "results" else "report.")


def job_summary(job: AcademicJob) -> AcademicJobSummary:
    response = AcademicJobSummary.model_validate(job).model_copy(
        update={"can_cancel": can_cancel(job)}
    )
    if job.kind == "result.transition":
        return response.model_copy(update={"target_status": job.payload.get("target_status")})
    return response


async def _lookup(
    db: DbSession, actor: TenantAdmin, job_id: UUID, *, lock: bool = False
) -> AcademicJob:
    stmt = select(AcademicJob).where(
        AcademicJob.id == job_id,
        AcademicJob.tenant_id == actor.tenant_id,
        AcademicJob.kind.not_in(TEACHER_COMMENT_KINDS),
    )
    if lock:
        stmt = stmt.with_for_update()
    job = await db.scalar(stmt)
    if job is None:
        raise NotFoundException("Academic job not found.")
    return job


async def _schedule(tenant_id: UUID, job_id: UUID, revision: int) -> None:
    await dispatch(tenant_id, job_id, revision, queued_head_only=True)
    await publish_change(tenant_id)


class _JobScope(Protocol):
    @property
    def class_id(self) -> UUID | None: ...

    @property
    def academic_session_id(self) -> UUID: ...

    @property
    def academic_term_id(self) -> UUID: ...


async def job_scope_names(db: DbSession, tenant_id: UUID, scope: _JobScope) -> tuple[str, str, str]:
    names = (
        await db.execute(
            select(AcademicLevel.name, ArmLabel.label, AcademicSession.name, AcademicTerm.name)
            .select_from(ClassRoom)
            .join(
                AcademicLevel,
                and_(
                    AcademicLevel.id == ClassRoom.academic_level_id,
                    AcademicLevel.tenant_id == ClassRoom.tenant_id,
                ),
            )
            .join(
                ArmLabel,
                and_(
                    ArmLabel.id == ClassRoom.arm_label_id,
                    ArmLabel.tenant_id == ClassRoom.tenant_id,
                ),
            )
            .join(
                AcademicSession,
                and_(
                    AcademicSession.id == scope.academic_session_id,
                    AcademicSession.tenant_id == ClassRoom.tenant_id,
                ),
            )
            .join(
                AcademicTerm,
                and_(
                    AcademicTerm.id == scope.academic_term_id,
                    AcademicTerm.tenant_id == ClassRoom.tenant_id,
                    AcademicTerm.academic_session_id == AcademicSession.id,
                ),
            )
            .where(ClassRoom.id == scope.class_id, ClassRoom.tenant_id == tenant_id)
        )
    ).one_or_none()
    if names is None:
        raise NotFoundException("Class or academic period not found.")
    level_name, arm, session_name, term_name = names
    return (
        f"{level_name} {arm}".strip(),
        session_name,
        term_name.value.replace("_", " ").capitalize(),
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_job(
    body: AcademicJobCreate,
    db: DbSession,
    actor: Admin,
    background: BackgroundTasks,
) -> AcademicJobSummary:
    await operations.ensure_entitlement(db, actor.tenant_id)
    payload = operations.validate_payload(body.kind, body.payload)
    snapshot = payload.model_dump(mode="json")
    if payload.class_id is None:
        raise BadRequestException("A class is required for this job.")
    prior = await db.scalar(
        select(AcademicJob).where(
            AcademicJob.tenant_id == actor.tenant_id,
            AcademicJob.request_id == body.request_id,
        )
    )
    if prior is not None:
        if (
            prior.requested_by_id != actor.id
            or prior.kind != body.kind
            or prior.payload != snapshot
        ):
            raise ConflictException("This request ID was already used for another academic action.")
        return job_summary(prior)

    await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
    # These class actions mean "operate on what is eligible when my FIFO
    # turn starts." Publish may need drafts created/replaced by Generate,
    # and Reopen may need results locked by a previous transition.
    # Generate, archive and report revision reopen retain their existing
    # request-time student or report identity snapshots. The active staging
    # worker's generic targets_pending claim supports both of these actions.
    targets_pending = body.kind in {"result.reopen", "report.publish"} or (
        settings.ACADEMIC_JOB_DEFER_RESULT_TARGETS and body.kind == "result.transition"
    )
    if targets_pending:
        # Earlier jobs for this school may still be changing eligibility.
        await operations.validate_target_scope(db, actor, payload)
        targets = []
    else:
        targets = list(
            dict.fromkeys(await operations.select_targets(db, actor, body.kind, payload))
        )
    class_name, session_name, term_name = await job_scope_names(db, actor.tenant_id, payload)
    created_id = await db.scalar(
        insert(AcademicJob)
        .values(
            tenant_id=actor.tenant_id,
            actor_id=actor.id,
            requested_by_id=actor.id,
            request_id=body.request_id,
            kind=body.kind,
            payload=snapshot,
            class_id=payload.class_id,
            academic_session_id=payload.academic_session_id,
            academic_term_id=payload.academic_term_id,
            class_name=class_name,
            session_name=session_name,
            term_name=term_name,
            total=len(targets),
            targets_pending=targets_pending,
        )
        .on_conflict_do_nothing(constraint="uq_academic_jobs_tenant_request")
        .returning(AcademicJob.id)
    )
    if created_id is None:
        prior = await db.scalar(
            select(AcademicJob).where(
                AcademicJob.tenant_id == actor.tenant_id,
                AcademicJob.request_id == body.request_id,
            )
        )
        if (
            prior is None
            or prior.requested_by_id != actor.id
            or prior.kind != body.kind
            or prior.payload != snapshot
        ):
            raise ConflictException("This request ID was already used for another academic action.")
        return job_summary(prior)

    if targets:
        await db.execute(
            insert(AcademicJobItem),
            [{"job_id": created_id, "target_id": target} for target in targets],
        )
    job = await _lookup(db, actor, created_id)
    summary = job_summary(job)
    # Acknowledge only after the job and any preselected targets are durable.
    await db.commit()
    background.add_task(_schedule, actor.tenant_id, job.id, job.revision)
    return summary


@router.get("")
async def list_jobs(
    db: DbSession,
    actor: Admin,
    response: Response,
    category: Category | None = None,
    active: bool = False,
    class_id: UUID | None = None,
    academic_session_id: UUID | None = None,
    academic_term_id: UUID | None = None,
    status_filter: AcademicJobStatus | None = Query(default=None, alias="status"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> AcademicJobList:
    response.headers["Cache-Control"] = "private, no-store"
    await operations.ensure_entitlement(db, actor.tenant_id)
    stmt = select(AcademicJob).where(
        AcademicJob.tenant_id == actor.tenant_id,
        AcademicJob.kind.not_in(TEACHER_COMMENT_KINDS),
        AcademicJob.history_cleared_at.is_(None),
    )
    if category is not None:
        stmt = stmt.where(_category_filter(category))
    if active:
        stmt = stmt.where(AcademicJob.status.in_(("queued", "running")))
    for column, value in (
        (AcademicJob.class_id, class_id),
        (AcademicJob.academic_session_id, academic_session_id),
        (AcademicJob.academic_term_id, academic_term_id),
        (AcademicJob.status, status_filter),
    ):
        if value is not None:
            stmt = stmt.where(column == value)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    pages = await db.scalars(
        stmt.order_by(AcademicJob.created_at.desc(), AcademicJob.id.desc())
        .offset(offset)
        .limit(limit),
    )
    return AcademicJobList(items=[job_summary(job) for job in pages], total=total or 0)


@router.delete("/history")
async def clear_completed_history(
    db: DbSession,
    actor: Admin,
    category: Category,
    background: BackgroundTasks,
) -> AcademicJobHistoryClear:
    await operations.ensure_entitlement(db, actor.tenant_id)
    # Keep the request ID, execution details, and all job targets for audit and
    # idempotency. Only remove terminal successes from the tenant's history view.
    result = await db.execute(
        update(AcademicJob)
        .where(
            AcademicJob.tenant_id == actor.tenant_id,
            _category_filter(category),
            AcademicJob.status == "completed",
            AcademicJob.history_cleared_at.is_(None),
        )
        .values(history_cleared_at=func.now(), updated_at=AcademicJob.updated_at)
        .execution_options(synchronize_session=False)
    )
    cleared = result.rowcount
    await db.commit()
    if cleared:
        background.add_task(publish_change, actor.tenant_id)
    return AcademicJobHistoryClear(cleared=cleared)


@router.get("/{job_id}")
async def get_job(
    job_id: UUID,
    db: DbSession,
    actor: Admin,
    response: Response,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    outcome_status: Literal["processed", "skipped"] | None = None,
) -> AcademicJobDetail:
    response.headers["Cache-Control"] = "private, no-store"
    await operations.ensure_entitlement(db, actor.tenant_id)
    job = await _lookup(db, actor, job_id)
    return await job_detail(db, job, offset=offset, limit=limit, outcome_status=outcome_status)


async def job_detail(
    db: DbSession,
    job: AcademicJob,
    *,
    offset: int,
    limit: int,
    outcome_status: Literal["processed", "skipped"] | None,
) -> AcademicJobDetail:
    stmt = select(AcademicJobItem).where(
        AcademicJobItem.job_id == job.id, AcademicJobItem.status != "pending"
    )
    total = job.processed + job.skipped
    if outcome_status is not None:
        stmt = stmt.where(AcademicJobItem.status == outcome_status)
        total = job.skipped if outcome_status == "skipped" else job.processed
    items = (
        await db.scalars(
            stmt.order_by(AcademicJobItem.status.desc(), AcademicJobItem.target_id)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return AcademicJobDetail(
        **job_summary(job).model_dump(),
        outcomes=await label_outcomes(db, job, items),
        outcomes_total=total,
    )


async def notify_cancellation(tenant_id: UUID) -> None:
    await publish_change(tenant_id)
    await wake_next_schools()


@router.post("/{job_id}/cancel")
async def cancel_job(
    job_id: UUID, db: DbSession, actor: Admin, background: BackgroundTasks
) -> AcademicJobSummary:
    await operations.ensure_entitlement(db, actor.tenant_id)
    try:
        await set_lock_timeout(db)
        job = await _lookup(db, actor, job_id, lock=True)
        changed = cancel_locked_job(job, actor_id=actor.id, actor_type="tenant_admin")
        if changed:
            await db.flush()
        response = job_summary(job)
        await db.commit()
    except DBAPIError as exc:
        if is_lock_timeout(exc):
            raise busy_cancel_error() from exc
        raise
    if changed:
        background.add_task(notify_cancellation, actor.tenant_id)
    return response


@router.post("/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_job(
    job_id: UUID,
    db: DbSession,
    actor: Admin,
    background: BackgroundTasks,
) -> AcademicJobSummary:
    await operations.ensure_entitlement(db, actor.tenant_id)
    job = await _lookup(db, actor, job_id, lock=True)
    if job.status in ("queued", "running"):
        return job_summary(job)
    if job.status != "failed" or not job.retryable:
        raise ConflictException("This academic job cannot be retried.")
    # Take the locks in the same order as a worker claim: job row, then
    # school admission. No newer worker can start between the check and commit.
    await lock_school_admission(db, actor.tenant_id)
    if await has_started_successor(db, job):
        raise ConflictException(
            "A newer academic job already started for this class and period. "
            "Review the current state and queue a fresh action instead."
        )
    # The authorized operator who explicitly retries the remaining work owns its audit attribution.
    job.actor_id = actor.id
    job.status = "queued"
    job.error = None
    job.retryable = False
    job.finished_at = None
    job.revision += 1
    await db.flush()
    summary = job_summary(job)
    await db.commit()
    background.add_task(_schedule, actor.tenant_id, job.id, job.revision)
    return summary
