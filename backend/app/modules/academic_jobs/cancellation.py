"""Guarded compensation for academic mutations with durable per-item evidence."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import String, delete, exists, literal_column, select, text, tuple_
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import ConflictException
from app.modules.academic_jobs.models import AcademicJob, AcademicJobItem
from app.modules.classes.models import ClassRoom
from app.modules.report_cards.cache import ReportReadinessCache
from app.modules.report_cards.comment_models import StudentTermTeacherComment, TeacherCommentStatus
from app.modules.report_cards.models import (
    ReportCard,
    ReportCardStatus,
    ReportCardSubjectComponent,
    ReportCardSubjectLine,
)
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.bulk_results_router import (
    AdminBulkReopenRequest,
    BulkResultLifecycleService,
)
from app.modules.student_academics.curriculum_models import CurriculumSubject
from app.modules.student_academics.models import (
    AcademicLifecycleAudit,
    AcademicResultStatus,
    AcademicSession,
    AcademicTerm,
    AssessmentComponent,
    AssessmentScheme,
    GradingScale,
    StudentAssessmentScore,
    StudentSubjectResult,
    TeacherAssignment,
)
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.students.models import Student, StudentEnrollment
from app.modules.tma.academic_guard import TMAAcademicGuard
from app.shared.mixins import utc_now

MAX_UNDO_ITEMS = 5000
SUPPORTED = {"result.reopen", "report.generate", "teacher_comment.draft"}
PROTECTED = "This job has changes Weave cannot safely undo. Nothing was cancelled."


def can_cancel(job: AcademicJob) -> bool:
    return job.status in ("queued", "running") and (
        job.processed == 0
        or (
            job.kind in SUPPORTED
            and job.processed == job.undoable_processed
            and job.processed <= MAX_UNDO_ITEMS
        )
    )


async def set_lock_timeout(db: AsyncSession) -> None:
    # Lock only at a committed worker boundary; a busy chunk must not hang HTTP.
    await db.execute(text("SET LOCAL lock_timeout = '3s'"))
    await db.execute(text("SET LOCAL statement_timeout = '8s'"))


def is_lock_timeout(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) in {"55P03", "57014"}


def busy_cancel_error() -> ConflictException:
    return ConflictException("This job is finishing a batch. Try cancelling again in a moment.")


def _version(model, *, alias: str | None = None):
    table = model.__table__
    prefix = alias or f"{table.schema}.{table.name}"
    return literal_column(f"{prefix}.xmin::text", String())


def _stamp(value: datetime) -> str:
    return value.isoformat()


def draft_evidence(record_id: UUID, updated_at: datetime) -> dict:
    return {"record_id": str(record_id), "updated_at": _stamp(updated_at)}


async def _protected_students(
    db: AsyncSession, job: AcademicJob, student_ids: Iterable[UUID]
) -> set[UUID]:
    students = tuple(student_ids)
    if not students:
        return set()

    def in_scope(model):
        return (
            model.tenant_id == job.tenant_id,
            model.student_id.in_(students),
            model.academic_session_id == job.academic_session_id,
            model.academic_term_id == job.academic_term_id,
        )

    # Reopen can invalidate submitted comments and current report cards. With
    # these present we cannot prove later invalidations are absent, notably
    # when setting an already-outdated card would be a no-op.
    rows = await db.scalars(
        select(StudentTermTeacherComment.student_id)
        .where(*in_scope(StudentTermTeacherComment))
        .union(select(ReportCard.student_id).where(*in_scope(ReportCard)))
    )
    return set(rows)


async def _result_rows(
    db: AsyncSession, job: AcademicJob, result_ids: Iterable[UUID], status: AcademicResultStatus
):
    return (
        await db.execute(
            select(StudentSubjectResult, _version(StudentSubjectResult))
            .where(
                StudentSubjectResult.tenant_id == job.tenant_id,
                StudentSubjectResult.id.in_(tuple(result_ids)),
                StudentSubjectResult.class_id == job.class_id,
                StudentSubjectResult.academic_session_id == job.academic_session_id,
                StudentSubjectResult.academic_term_id == job.academic_term_id,
                StudentSubjectResult.status == status,
            )
            .order_by(StudentSubjectResult.id)
            .with_for_update(of=StudentSubjectResult)
        )
    ).all()


async def _result_context(
    db: AsyncSession, job: AcademicJob, result_ids: Iterable[UUID]
) -> dict[UUID, list[str]]:
    ids = tuple(result_ids)
    if not ids:
        return {}
    result = StudentSubjectResult
    models = (
        Student,
        ClassRoom,
        AcademicSession,
        AcademicTerm,
        StudentEnrollment,
        TeacherAssignment,
        CurriculumSubject,
        AssessmentScheme,
        GradingScale,
    )
    keys = (
        result.student_id,
        result.class_id,
        result.academic_session_id,
        result.academic_term_id,
        result.student_enrollment_id,
        result.teacher_assignment_id,
        result.curriculum_subject_id,
        result.assessment_scheme_id,
        result.grading_scale_id,
    )
    query = select(result.id, *(_version(model) for model in models)).select_from(result)
    for model, key in zip(models, keys, strict=True):
        query = query.join(model, (model.id == key) & (model.tenant_id == job.tenant_id))
    rows = await db.execute(query.where(result.tenant_id == job.tenant_id, result.id.in_(ids)))
    versions = {row[0]: list(row[1:]) for row in rows}
    # Catch component edits, added/deleted components, and edits to scores even
    # when another writer did not change the aggregate result row.
    score = aliased(StudentAssessmentScore, name="cancel_score")
    result_scores = await db.execute(
        select(
            result.id,
            AssessmentComponent.id,
            _version(AssessmentComponent),
            score.id,
            _version(StudentAssessmentScore, alias="cancel_score"),
        )
        .select_from(result)
        .join(
            AssessmentComponent,
            (AssessmentComponent.assessment_scheme_id == result.assessment_scheme_id)
            & (AssessmentComponent.tenant_id == job.tenant_id),
        )
        .outerjoin(
            score,
            (score.student_subject_result_id == result.id)
            & (score.assessment_component_id == AssessmentComponent.id)
            & (score.tenant_id == job.tenant_id),
        )
        .where(result.tenant_id == job.tenant_id, result.id.in_(ids))
        .order_by(result.id, AssessmentComponent.id, score.id)
    )
    seen = set()
    for result_id, component_id, component_version, score_id, score_version in result_scores:
        if result_id not in versions:
            continue
        seen.add(result_id)
        versions[result_id].extend(
            [str(component_id), component_version, str(score_id), score_version or ""]
        )
    return {result_id: versions[result_id] for result_id in seen}


async def reopen_before(
    db: AsyncSession, job: AcademicJob, result_ids: list[UUID]
) -> dict[UUID, dict]:
    await acquire_academic_lifecycle_lock(db, tenant_id=job.tenant_id)
    await TMAAcademicGuard.lock(db, job.tenant_id)
    rows = await _result_rows(db, job, result_ids, AcademicResultStatus.LOCKED)
    protected = await _protected_students(db, job, {row.student_id for row, _ in rows})
    eligible = [row for row, _ in rows if row.student_id not in protected]
    context = await _result_context(db, job, [row.id for row in eligible])
    return {
        row.id: {
            "context": context[row.id],
            "submitted_at": _stamp(row.submitted_at),
            "submitted_by_actor_type": row.submitted_by_actor_type,
            "submitted_by_actor_id": str(row.submitted_by_actor_id),
            "approved_at": _stamp(row.approved_at),
            "approved_by_admin_id": str(row.approved_by_admin_id),
            "locked_at": _stamp(row.locked_at),
            "locked_by_admin_id": str(row.locked_by_admin_id),
        }
        for row in eligible
        if row.id in context
        and row.submitted_at
        and row.submitted_by_actor_type
        and row.submitted_by_actor_id
        and row.approved_at
        and row.approved_by_admin_id
        and row.locked_at
        and row.locked_by_admin_id
    }


async def reopen_after(
    db: AsyncSession, job: AcademicJob, before: dict[UUID, dict], outcomes: dict[UUID, str | None]
) -> dict[UUID, dict]:
    ids = [result_id for result_id in before if outcomes.get(result_id) is None]
    if not ids:
        return {}
    rows = await _result_rows(db, job, ids, AcademicResultStatus.DRAFT)
    return {row.id: {**before[row.id], "result_version": version} for row, version in rows}


async def _undo_reopen(
    db: AsyncSession, job: AcademicJob, records: dict[UUID, dict], canceller_id: UUID
) -> None:
    payload = AdminBulkReopenRequest.model_validate(job.payload)
    await BulkResultLifecycleService._validate_period(db, job.tenant_id, payload)
    rows = await _result_rows(db, job, records, AcademicResultStatus.DRAFT)
    if len(rows) != len(records):
        raise ConflictException(PROTECTED)
    if await _protected_students(db, job, {row.student_id for row, _ in rows}):
        raise ConflictException(PROTECTED)
    context = await _result_context(db, job, records)
    for row, version in rows:
        record = records[row.id]
        if version != record["result_version"] or context.get(row.id) != record["context"]:
            raise ConflictException(PROTECTED)
    # Reopening a TMA may not touch the journaled result or score rows. The
    # caller holds the same academic guard as TMA lifecycle and result locking.
    # One lookup per class/subject/period suffices, not one per student.
    # This job already freezes class, session and term, so group by subject.
    scopes = {row.curriculum_subject_id: row for row, _ in rows}
    for row in scopes.values():
        await TMAAcademicGuard.require_grading_finalized(db, row)
    # No state is written until every target and dependency has been checked.
    for row, _ in rows:
        record = records[row.id]
        row.status = AcademicResultStatus.LOCKED
        row.submitted_at = datetime.fromisoformat(record["submitted_at"])
        row.submitted_by_actor_type = record["submitted_by_actor_type"]
        row.submitted_by_actor_id = UUID(record["submitted_by_actor_id"])
        row.approved_at = datetime.fromisoformat(record["approved_at"])
        row.approved_by_admin_id = UUID(record["approved_by_admin_id"])
        row.locked_at = datetime.fromisoformat(record["locked_at"])
        row.locked_by_admin_id = UUID(record["locked_by_admin_id"])
        ReportReadinessCache.defer_result_invalidation(db, row)
        db.add(
            AcademicLifecycleAudit(
                tenant_id=job.tenant_id,
                entity_type="student_result",
                entity_id=row.id,
                action="bulk_reopen_cancelled",
                previous_status="draft",
                new_status="locked",
                acting_admin_id=canceller_id,
                metadata_json={"job_id": str(job.id)},
            )
        )


async def _draft_sql_versions(
    db: AsyncSession, job: AcademicJob, record_ids: Iterable[UUID], *, lock: bool
) -> dict[UUID, list[str]]:
    ids = tuple(record_ids)
    model: type[ReportCard] | type[StudentTermTeacherComment]
    if job.kind == "report.generate":
        model = ReportCard
    else:
        model = StudentTermTeacherComment
    header = (
        select(model.id, _version(model))
        .where(model.tenant_id == job.tenant_id, model.id.in_(ids))
        .order_by(model.id)
    )
    if lock:
        header = header.with_for_update(of=model)
    versions: dict[UUID, list[str]] = {
        record_id: [version] for record_id, version in await db.execute(header)
    }
    if job.kind != "report.generate":
        return versions

    # Report drafts own child lines and components that will cascade on deletion.
    # Protect their exact versions as well, never silently remove a newer edit.
    line = ReportCardSubjectLine
    component = ReportCardSubjectComponent
    lines = (
        select(line.report_card_id, line.id, _version(line))
        .where(line.tenant_id == job.tenant_id, line.report_card_id.in_(ids))
        .order_by(line.id)
    )
    components = (
        select(line.report_card_id, component.id, _version(component))
        .select_from(component)
        .join(line, component.report_card_subject_line_id == line.id)
        .where(
            line.tenant_id == job.tenant_id,
            component.tenant_id == job.tenant_id,
            line.report_card_id.in_(ids),
        )
        .order_by(component.id)
    )
    if lock:
        lines = lines.with_for_update(of=line)
        components = components.with_for_update(of=component)
    for query in (lines, components):
        for record_id, child_id, version in await db.execute(query):
            versions[record_id].extend([str(child_id), version])
    return versions


async def add_draft_sql_versions(
    db: AsyncSession, job: AcademicJob, evidence: dict[UUID, dict]
) -> dict[UUID, dict]:
    if not evidence:
        return {}
    ids = {target: UUID(record["record_id"]) for target, record in evidence.items()}
    versions = await _draft_sql_versions(db, job, ids.values(), lock=False)
    return {
        target: {**record, "versions": versions[ids[target]]}
        for target, record in evidence.items()
        if ids[target] in versions
    }


async def _undo_drafts(db: AsyncSession, job: AcademicJob, records: dict[UUID, dict]) -> None:
    by_id = {
        UUID(evidence["record_id"]): (target, evidence) for target, evidence in records.items()
    }
    model: type[ReportCard] | type[StudentTermTeacherComment]
    if len(by_id) != len(records):
        raise ConflictException(PROTECTED)
    if job.kind == "report.generate":
        model = ReportCard
        replacement = aliased(ReportCard)
        extra = (
            model.status == ReportCardStatus.DRAFT,
            model.published_at.is_(None),
            model.superseded_at.is_(None),
            ~exists().where(replacement.replaces_report_card_id == model.id).correlate(model),
        )
    else:
        model = StudentTermTeacherComment
        extra = (
            model.status == TeacherCommentStatus.DRAFT,
            model.teacher_membership_id == job.actor_id,
            model.submitted_at.is_(None),
            ~exists()
            .where(
                ReportCard.tenant_id == job.tenant_id,
                ReportCard.teacher_comment_source_id == model.id,
            )
            .correlate(model),
        )
    rows = (
        await db.execute(
            select(model.id, model.student_id, model.updated_at)
            .where(
                model.id.in_(by_id),
                model.tenant_id == job.tenant_id,
                model.class_id == job.class_id,
                model.academic_session_id == job.academic_session_id,
                model.academic_term_id == job.academic_term_id,
                *extra,
            )
            .order_by(model.id)
            .with_for_update(of=model)
        )
    ).all()
    if len(rows) != len(by_id) or any(
        student_id != by_id[record_id][0] or _stamp(updated_at) != by_id[record_id][1]["updated_at"]
        for record_id, student_id, updated_at in rows
    ):
        raise ConflictException(PROTECTED)
    versions = await _draft_sql_versions(db, job, by_id, lock=True)
    if any(
        versions.get(record_id) != record.get("versions")
        for record_id, (_, record) in by_id.items()
    ):
        raise ConflictException(PROTECTED)
    # Only pristine objects that this specific job created are removed.
    # The AcademicJobItem retains their IDs, outcomes and provenance.
    await db.execute(delete(model).where(model.tenant_id == job.tenant_id, model.id.in_(by_id)))


async def cancel_locked_job(
    db: AsyncSession, job: AcademicJob, *, actor_id: UUID, actor_type: str
) -> bool:
    """Cancel with the job row already locked, using the worker's lock order.

    Returns false for an idempotent replay. The caller commits before notifying.
    """
    if job.status == "cancelled":
        return False
    if not can_cancel(job):
        raise ConflictException(PROTECTED)
    if job.processed:
        await acquire_academic_lifecycle_lock(db, tenant_id=job.tenant_id)
        await ensure_academic_write_window(db, tenant_id=job.tenant_id)
        await TMAAcademicGuard.lock(db, job.tenant_id)
        rows = (
            await db.execute(
                select(AcademicJobItem.target_id, AcademicJobItem.undo_evidence)
                .where(
                    AcademicJobItem.job_id == job.id,
                    AcademicJobItem.status == "processed",
                    AcademicJobItem.undo_evidence.is_not(None),
                )
                .limit(MAX_UNDO_ITEMS + 1)
            )
        ).all()
        if len(rows) != job.processed or len(rows) > MAX_UNDO_ITEMS:
            raise ConflictException(PROTECTED)
        records = {target_id: evidence for target_id, evidence in rows}
        if any(not isinstance(evidence, dict) for evidence in records.values()):
            raise ConflictException(PROTECTED)
        if job.kind == "result.reopen":
            await _undo_reopen(db, job, records, actor_id)
        else:
            await _undo_drafts(db, job, records)
    job.status = "cancelled"
    job.targets_pending = False
    job.cancelled_by_id = actor_id
    job.cancelled_by_actor_type = actor_type
    job.retryable = False
    job.finished_at = utc_now()
    job.revision += 1
    return True
