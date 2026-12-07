"""Class-teacher draft and submission jobs, with private history."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError

from app.config.settings import settings
from app.core.dependencies.db import DbSession
from app.core.dependencies.route_guards import get_current_teacher
from app.core.exceptions import ConflictException, ForbiddenException, NotFoundException
from app.modules.academic_jobs.cancellation import (
    busy_cancel_error,
    cancel_locked_job,
    is_lock_timeout,
    set_lock_timeout,
)
from app.modules.academic_jobs.dispatch import dispatch, publish_teacher_change
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.academic_jobs.operations import ensure_entitlement
from app.modules.academic_jobs.router import job_detail, job_scope_names, job_summary
from app.modules.academic_jobs.schemas import (
    AcademicJobDetail,
    AcademicJobHistoryClear,
    AcademicJobList,
    AcademicJobStatus,
    AcademicJobSummary,
)
from app.modules.academic_jobs.teacher_comments import (
    KIND,
    SUBMIT_KIND,
    TEACHER_COMMENT_KINDS,
    TeacherCommentJobCapability,
    TeacherCommentJobCreate,
    freeze_submission_targets,
    scope_from_payload,
    validate_scope,
)
from app.modules.academic_jobs.worker import wake_next_schools
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.subscriptions.service import SubscriptionFeatureService
from app.modules.subscriptions.subscription_enums import FeatureCode
from app.modules.teachers.models import TeacherMembership

router = APIRouter(prefix="/teachers/me/student-comments/jobs", tags=["Teacher Comment Jobs"])
TeacherActor = Annotated[TeacherMembership, Depends(get_current_teacher)]


def _owned(actor: TeacherMembership):
    return (
        AcademicJob.kind.in_(TEACHER_COMMENT_KINDS),
        AcademicJob.tenant_id == actor.tenant_id,
        AcademicJob.requested_by_id == actor.id,
        AcademicJob.actor_id == actor.id,
    )


async def _lookup(
    db: DbSession, actor: TeacherMembership, job_id: UUID, *, lock: bool = False
) -> AcademicJob:
    stmt = select(AcademicJob).where(*_owned(actor), AcademicJob.id == job_id)
    job = await db.scalar(stmt.with_for_update() if lock else stmt)
    if job is None:
        raise NotFoundException("Teacher comment job not found.")
    return job


async def _require_view(db: DbSession, actor: TeacherMembership) -> None:
    await ensure_entitlement(db, actor.tenant_id)
    await ReportCommentService._require_class_teacher_capability(db, actor)


def _require_queue_enabled(kind: str) -> None:
    if kind == SUBMIT_KIND:
        if not settings.ACADEMIC_JOB_TEACHER_COMMENT_SUBMISSION_ENABLED:
            raise ForbiddenException("Bulk comment submission is not available.")
    elif not settings.ACADEMIC_JOB_TEACHER_COMMENT_DRAFTS_ENABLED:
        raise ForbiddenException("Bulk comment drafting is not available.")


async def _schedule(tenant_id: UUID, actor_id: UUID, job_id: UUID, revision: int) -> None:
    await dispatch(tenant_id, job_id, revision, queued_head_only=True)
    await publish_teacher_change(tenant_id, actor_id, job_id=job_id, status="queued")


@router.get("/capability")
async def teacher_comment_job_capability(
    db: DbSession, actor: TeacherActor, response: Response
) -> TeacherCommentJobCapability:
    response.headers["Cache-Control"] = "private, no-store"
    entitled = await SubscriptionFeatureService.check_feature(
        db, actor.tenant_id, FeatureCode.BULK_ACADEMIC_OPERATIONS
    )
    can_view = entitled.allowed and await ReportCommentService._is_current_class_teacher(
        db, tenant_id=actor.tenant_id, teacher_membership_id=actor.id
    )
    return TeacherCommentJobCapability(
        can_view=can_view,
        enabled=can_view and settings.ACADEMIC_JOB_TEACHER_COMMENT_DRAFTS_ENABLED,
        submission_enabled=can_view and settings.ACADEMIC_JOB_TEACHER_COMMENT_SUBMISSION_ENABLED,
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_teacher_comment_job(
    body: TeacherCommentJobCreate,
    db: DbSession,
    actor: TeacherActor,
    background: BackgroundTasks,
) -> AcademicJobSummary:
    _require_queue_enabled(body.kind)
    await ensure_entitlement(db, actor.tenant_id)
    await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
    payload = body.payload
    is_submit = body.kind == SUBMIT_KIND
    await validate_scope(db, actor, payload, require_current=is_submit)
    prior = await db.scalar(
        select(AcademicJob).where(*_owned(actor), AcademicJob.request_id == body.request_id)
    )
    if prior is not None:
        if prior.kind != body.kind or scope_from_payload(prior.payload) != payload:
            raise ConflictException("This request ID was already used for another academic action.")
        return job_summary(prior)

    snapshot = payload.model_dump(mode="json")
    frozen = await freeze_submission_targets(db, actor, payload) if is_submit else {}
    if is_submit:
        snapshot["draft_versions"] = frozen
    names = await job_scope_names(db, actor.tenant_id, payload)
    job_id = await db.scalar(
        insert(AcademicJob)
        .values(
            tenant_id=actor.tenant_id,
            actor_id=actor.id,
            requested_by_id=actor.id,
            kind=body.kind,
            request_id=body.request_id,
            payload=snapshot,
            class_id=payload.class_id,
            academic_session_id=payload.academic_session_id,
            academic_term_id=payload.academic_term_id,
            class_name=names[0],
            session_name=names[1],
            term_name=names[2],
            total=len(frozen),
            targets_pending=body.kind == KIND,
        )
        .on_conflict_do_nothing(constraint="uq_academic_jobs_tenant_request")
        .returning(AcademicJob.id)
    )
    if job_id is None:
        prior = await db.scalar(
            select(AcademicJob).where(*_owned(actor), AcademicJob.request_id == body.request_id)
        )
        if prior is None or prior.kind != body.kind or scope_from_payload(prior.payload) != payload:
            raise ConflictException("This request ID was already used for another academic action.")
        return job_summary(prior)

    targets = list(frozen)
    for start in range(0, len(targets), 1000):
        await db.execute(
            insert(AcademicJobItem),
            [{"job_id": job_id, "target_id": UUID(item)} for item in targets[start : start + 1000]],
        )
    job = await _lookup(db, actor, job_id)
    summary = job_summary(job)
    await db.commit()
    background.add_task(_schedule, actor.tenant_id, actor.id, job.id, job.revision)
    return summary


@router.get("")
async def list_teacher_comment_jobs(
    db: DbSession,
    actor: TeacherActor,
    response: Response,
    active: bool = False,
    class_id: UUID | None = None,
    academic_session_id: UUID | None = None,
    academic_term_id: UUID | None = None,
    status_filter: AcademicJobStatus | None = Query(default=None, alias="status"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> AcademicJobList:
    response.headers["Cache-Control"] = "private, no-store"
    await _require_view(db, actor)
    stmt = select(AcademicJob).where(*_owned(actor), AcademicJob.history_cleared_at.is_(None))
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
    jobs = await db.scalars(
        stmt.order_by(AcademicJob.created_at.desc(), AcademicJob.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return AcademicJobList(
        total=total or 0, items=[job_summary(job) for job in jobs]
    )


@router.delete("/history")
async def clear_teacher_comment_job_history(
    db: DbSession, actor: TeacherActor, background: BackgroundTasks
) -> AcademicJobHistoryClear:
    await _require_view(db, actor)
    result = await db.execute(
        update(AcademicJob)
        .where(
            *_owned(actor),
            AcademicJob.status == "completed",
            AcademicJob.history_cleared_at.is_(None),
        )
        .values(history_cleared_at=func.now(), updated_at=AcademicJob.updated_at)
        .execution_options(synchronize_session=False)
    )
    cleared = result.rowcount
    await db.commit()
    if cleared:
        background.add_task(publish_teacher_change, actor.tenant_id, actor.id)
    return AcademicJobHistoryClear(cleared=cleared)


@router.get("/{job_id}")
async def get_teacher_comment_job(
    job_id: UUID,
    db: DbSession,
    actor: TeacherActor,
    response: Response,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    outcome_status: Literal["processed", "skipped"] | None = None,
) -> AcademicJobDetail:
    response.headers["Cache-Control"] = "private, no-store"
    await _require_view(db, actor)
    job = await _lookup(db, actor, job_id)
    # A job summary is personal history, but student-level details still require
    # current duty for that exact class.
    await ReportCommentService._require_class_teacher_capability(db, actor, class_id=job.class_id)
    return await job_detail(db, job, offset=offset, limit=limit, outcome_status=outcome_status)


async def _notify_cancellation(tenant_id: UUID, actor_id: UUID, job_id: UUID) -> None:
    await publish_teacher_change(tenant_id, actor_id, job_id=job_id, status="cancelled")
    await wake_next_schools()


@router.post("/{job_id}/cancel")
async def cancel_teacher_comment_job(
    job_id: UUID, db: DbSession, actor: TeacherActor, background: BackgroundTasks
) -> AcademicJobSummary:
    await _require_view(db, actor)
    try:
        await set_lock_timeout(db)
        job = await _lookup(db, actor, job_id, lock=True)
        changed = await cancel_locked_job(db, job, actor_id=actor.id, actor_type="teacher")
        if changed:
            await db.flush()
        response = job_summary(job)
        await db.commit()
    except DBAPIError as exc:
        if is_lock_timeout(exc):
            raise busy_cancel_error() from exc
        raise
    if changed:
        background.add_task(_notify_cancellation, actor.tenant_id, actor.id, job_id)
    return response


@router.post("/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_teacher_comment_job(
    job_id: UUID, db: DbSession, actor: TeacherActor, background: BackgroundTasks
) -> AcademicJobSummary:
    await ensure_entitlement(db, actor.tenant_id)
    job = await _lookup(db, actor, job_id, lock=True)
    _require_queue_enabled(job.kind)
    await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
    await validate_scope(
        db, actor, scope_from_payload(job.payload), require_current=job.kind == SUBMIT_KIND
    )
    if job.status in ("queued", "running"):
        return job_summary(job)
    if job.status != "failed" or not job.retryable:
        raise ConflictException("This teacher comment job cannot be retried.")
    job.status = "queued"
    job.error = None
    job.retryable = False
    job.finished_at = None
    job.revision += 1
    await db.flush()
    summary = job_summary(job)
    await db.commit()
    background.add_task(_schedule, actor.tenant_id, actor.id, job.id, job.revision)
    return summary
