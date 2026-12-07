"""Catch up on current persisted outcomes without replaying legacy history."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic_jobs.models import AcademicJob
from app.modules.academic_jobs.schemas import AcademicJobSummary
from app.modules.academic_jobs.teacher_comments import TEACHER_COMMENT_KINDS
from app.modules.bulk_imports.models import ImportJob, ImportJobStatus
from app.modules.job_outcomes.models import JobOutcomeReceipt, TeacherJobOutcomeReceipt
from app.modules.job_outcomes.schemas import (
    MAX_OUTCOMES,
    ImportOutcomeSummary,
    OutcomeKey,
    Source,
    UnseenOutcome,
    UnseenOutcomes,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.subscriptions.service import SubscriptionFeatureService
from app.modules.subscriptions.subscription_enums import FeatureCode
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin

_CUTOVER = datetime(2026, 12, 7, 13, 21, tzinfo=timezone.utc)
_RETENTION = timedelta(days=7)
_IMPORT_TERMINAL = (
    ImportJobStatus.COMPLETED,
    ImportJobStatus.PARTIALLY_COMPLETED,
    ImportJobStatus.FAILED,
    ImportJobStatus.CANCELLED,
)
_FEATURES: dict[Source, FeatureCode] = {
    "academic": FeatureCode.BULK_ACADEMIC_OPERATIONS,
    "import": FeatureCode.BULK_IMPORT,
}


Actor = TenantAdmin | TeacherMembership


def _scope(source: Source, actor: Actor, now: datetime):
    cutoff = max(_CUTOVER, now - _RETENTION)
    if source == "academic":
        model, finished = AcademicJob, AcademicJob.finished_at
        teacher = isinstance(actor, TeacherMembership)
        predicates = (
            AcademicJob.kind.in_(TEACHER_COMMENT_KINDS)
            if teacher
            else AcademicJob.kind.not_in(TEACHER_COMMENT_KINDS),
            AcademicJob.requested_by_id == actor.id if teacher else True,
            AcademicJob.actor_id == actor.id,
            AcademicJob.status.in_(("completed", "failed")),
            AcademicJob.history_cleared_at.is_(None),
        )
        attention = (
            (AcademicJob.status == "failed")
            | (AcademicJob.skipped > 0)
            | ((AcademicJob.kind == "result.transition") & (AcademicJob.total == 0))
        )
    else:
        model, finished = ImportJob, ImportJob.completed_at
        predicates = (
            ImportJob.metadata_json["outcome_actor_id"].astext == str(actor.id),
            ImportJob.confirmed_fingerprint.is_not(None),
            ImportJob.status.in_(_IMPORT_TERMINAL),
        )
        attention = (
            (ImportJob.status != ImportJobStatus.COMPLETED)
            | (ImportJob.failed_rows > 0)
            | (ImportJob.skipped_rows > 0)
        )
    return (
        model,
        finished,
        attention,
        (
            model.tenant_id == actor.tenant_id,
            finished >= cutoff,
            finished <= now,
            *predicates,
        ),
    )


async def _allowed(db: AsyncSession, actor: Actor, source: Source) -> bool:
    if isinstance(actor, TeacherMembership):
        if source != "academic" or not await ReportCommentService._is_current_class_teacher(
            db, tenant_id=actor.tenant_id, teacher_membership_id=actor.id
        ):
            return False
    check = await SubscriptionFeatureService.check_feature(db, actor.tenant_id, _FEATURES[source])
    return check.allowed


async def _list_source(db: AsyncSession, actor: Actor, source: Source, now: datetime):
    if not await _allowed(db, actor, source):
        return [], 0
    model, finished, attention, predicates = _scope(source, actor, now)
    if isinstance(actor, TeacherMembership):
        seen = (
            select(TeacherJobOutcomeReceipt.job_id)
            .where(
                TeacherJobOutcomeReceipt.tenant_id == actor.tenant_id,
                TeacherJobOutcomeReceipt.teacher_membership_id == actor.id,
                TeacherJobOutcomeReceipt.job_id == model.id,
                TeacherJobOutcomeReceipt.finished_at == finished,
            )
            .exists()
        )
    else:
        seen = (
            select(JobOutcomeReceipt.job_id)
            .where(
                JobOutcomeReceipt.tenant_id == actor.tenant_id,
                JobOutcomeReceipt.admin_id == actor.id,
                JobOutcomeReceipt.source == source,
                JobOutcomeReceipt.job_id == model.id,
                JobOutcomeReceipt.finished_at == finished,
            )
            .exists()
        )
    # Import metadata can contain the entire result sheet: never select that
    # document merely to render a brief completion notice.
    columns = (
        (AcademicJob,)
        if source == "academic"
        else (
            ImportJob.id,
            ImportJob.status,
            ImportJob.resource_type,
            ImportJob.total_rows,
            ImportJob.processed_rows,
            ImportJob.successful_rows,
            ImportJob.failed_rows,
            ImportJob.skipped_rows,
        )
    )
    rows = (
        await db.execute(
            select(
                *columns,
                finished.label("outcome_at"),
                attention.label("attention"),
                func.count().over().label("total"),
            )
            .where(*predicates, ~seen)
            .order_by(attention.desc(), finished.desc(), model.id.desc())
            .limit(MAX_OUTCOMES)
        )
    ).all()
    items: list[tuple[bool, UnseenOutcome]] = []
    for row in rows:
        if source == "academic":
            record = row[0]
            summary = AcademicJobSummary.model_validate(record)
            if record.kind == "result.transition":
                summary = summary.model_copy(
                    update={"target_status": record.payload.get("target_status")}
                )
        else:
            summary = ImportOutcomeSummary(
                id=row.id,
                status=row.status,
                resource_type=row.resource_type,
                finished_at=row.outcome_at,
                completed_at=row.outcome_at,
                total_rows=row.total_rows,
                processed_rows=row.processed_rows,
                successful_rows=row.successful_rows,
                failed_rows=row.failed_rows,
                skipped_rows=row.skipped_rows,
            )
        items.append(
            (
                row.attention,
                UnseenOutcome(
                    source=source, job_id=summary.id, finished_at=row.outcome_at, job=summary
                ),
            )
        )
    return items, rows[0].total if rows else 0


async def list_unseen(db: AsyncSession, actor: Actor) -> UnseenOutcomes:
    now = datetime.now(timezone.utc)
    academic, academic_total = await _list_source(db, actor, "academic", now)
    imports, import_total = await _list_source(db, actor, "import", now)
    ranked = sorted(
        [*academic, *imports],
        key=lambda entry: (entry[0], entry[1].finished_at, entry[1].source, entry[1].job_id),
        reverse=True,
    )
    return UnseenOutcomes(
        items=[item for _, item in ranked[:MAX_OUTCOMES]], total=academic_total + import_total
    )


async def acknowledge(db: AsyncSession, actor: Actor, items: list[OutcomeKey]) -> int:
    now = datetime.now(timezone.utc)
    receipts = []
    teacher = isinstance(actor, TeacherMembership)
    # Stable source and row order to avoid taking job locks in opposite orders.
    for source in _FEATURES:
        requested = {(item.job_id, item.finished_at) for item in items if item.source == source}
        if not requested or not await _allowed(db, actor, source):
            continue
        model, finished, _, predicates = _scope(source, actor, now)
        rows = (
            await db.execute(
                select(model.id, finished)
                .where(*predicates, tuple_(model.id, finished).in_(requested))
                .order_by(model.id)
                .with_for_update()
            )
        ).all()
        receipts.extend(
            {
                "tenant_id": actor.tenant_id,
                **(
                    {"teacher_membership_id": actor.id}
                    if teacher
                    else {"admin_id": actor.id, "source": source}
                ),
                "job_id": job_id,
                "finished_at": finished_at,
            }
            for job_id, finished_at in rows
        )
    if not receipts:
        return 0
    receipt_model = TeacherJobOutcomeReceipt if teacher else JobOutcomeReceipt
    await db.execute(insert(receipt_model).values(receipts).on_conflict_do_nothing())
    # A retry of an already acknowledged key is itself a successful acknowledgement.
    return len(receipts)
