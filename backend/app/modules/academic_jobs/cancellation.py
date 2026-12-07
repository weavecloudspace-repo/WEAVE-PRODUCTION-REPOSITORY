"""Queued academic job cancellation and durable execution evidence."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import String, literal_column, select, text, tuple_
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import ConflictException
from app.modules.academic_jobs.models import AcademicJob
from app.modules.classes.models import ClassRoom
from app.modules.report_cards.comment_models import StudentTermTeacherComment
from app.modules.report_cards.models import (
    ReportCard,
    ReportCardSubjectComponent,
    ReportCardSubjectLine,
)
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.curriculum_models import CurriculumSubject
from app.modules.student_academics.models import (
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
from app.modules.students.models import Student, StudentEnrollment
from app.modules.tma.academic_guard import TMAAcademicGuard
from app.shared.mixins import utc_now

MAX_UNDO_ITEMS = 5000


def can_cancel(job: AcademicJob) -> bool:
    # A retried job can be queued with earlier committed batches.
    return job.status == "queued" and job.processed == 0


async def set_lock_timeout(db: AsyncSession) -> None:
    # Serialize against the worker's claim without letting a busy request hang.
    await db.execute(text("SET LOCAL lock_timeout = '3s'"))
    await db.execute(text("SET LOCAL statement_timeout = '8s'"))


def is_lock_timeout(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) in {"55P03", "57014"}


def busy_cancel_error() -> ConflictException:
    return ConflictException("This job is being picked up. Refresh to check its status.")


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


async def _draft_sql_versions(
    db: AsyncSession, job: AcademicJob, record_ids: Iterable[UUID]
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
    versions: dict[UUID, list[str]] = {
        record_id: [version] for record_id, version in await db.execute(header)
    }
    if job.kind != "report.generate":
        return versions

    # Retain exact draft and child-row versions in the execution journal.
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
    versions = await _draft_sql_versions(db, job, ids.values())
    return {
        target: {**record, "versions": versions[ids[target]]}
        for target, record in evidence.items()
        if ids[target] in versions
    }


def cancel_locked_job(job: AcademicJob, *, actor_id: UUID, actor_type: str) -> bool:
    """Cancel an unstarted job with its row already locked against worker claims."""
    if job.status == "cancelled":
        return False
    if job.status != "queued":
        raise ConflictException("Only queued academic jobs can be cancelled.")
    if job.processed:
        raise ConflictException(
            "This queued retry has already saved work and cannot be cancelled."
        )
    job.status = "cancelled"
    job.targets_pending = False
    job.cancelled_by_id = actor_id
    job.cancelled_by_actor_type = actor_type
    job.retryable = False
    job.finished_at = utc_now()
    job.revision += 1
    return True
