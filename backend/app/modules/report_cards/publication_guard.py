"""Protect official issuance while a class ranking snapshot is incomplete."""

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import BadRequestException
from app.modules.academic_jobs.models import AcademicJob
from app.modules.report_cards.models import ReportCard, ReportCardStatus


async def require_finalized_class_positions(db: AsyncSession, card: ReportCard) -> None:
    """Check committed generation progress under the caller's academic write lock.

    A future, never-started job does not invalidate an existing rank. A failed
    partial job does until a successful full-class batch for the same scope
    finalizes positions again. We do not lock job rows: workers lock the job
    row before taking the academic lock, so taking these locks in reverse
    order would risk a deadlock.
    """
    if card.class_id is None:
        return

    complete = aliased(AcademicJob)
    repaired = (
        select(1)
        .select_from(complete)
        .where(
            complete.tenant_id == AcademicJob.tenant_id,
            complete.class_id == AcademicJob.class_id,
            complete.academic_session_id == AcademicJob.academic_session_id,
            complete.academic_term_id == AcademicJob.academic_term_id,
            complete.kind == "report.generate",
            complete.status == "completed",
            complete.finished_at > AcademicJob.finished_at,
        )
        .correlate(AcademicJob)
        .exists()
    )
    unfinished = (
        select(1)
        .select_from(AcademicJob)
        .where(
            AcademicJob.tenant_id == card.tenant_id,
            AcademicJob.class_id == card.class_id,
            AcademicJob.academic_session_id == card.academic_session_id,
            AcademicJob.academic_term_id == card.academic_term_id,
            AcademicJob.kind == "report.generate",
            or_(
                AcademicJob.status == "running",
                (AcademicJob.status == "queued") & (AcademicJob.processed > 0),
                (AcademicJob.status == "failed") & (AcademicJob.processed > 0) & ~repaired,
            ),
        )
        .exists()
    )
    # Recognize legacy drafts from an interrupted synchronous class generation
    # too. Those commits did not have academic job markers.
    unranked = (
        select(1)
        .select_from(ReportCard)
        .where(
            ReportCard.tenant_id == card.tenant_id,
            ReportCard.class_id == card.class_id,
            ReportCard.academic_session_id == card.academic_session_id,
            ReportCard.academic_term_id == card.academic_term_id,
            ReportCard.status == ReportCardStatus.DRAFT,
            ReportCard.superseded_at.is_(None),
            or_(ReportCard.position.is_(None), ReportCard.position_out_of.is_(None)),
        )
        .exists()
    )
    if await db.scalar(select(or_(unfinished, unranked))):
        raise BadRequestException(
            "Class report rankings are not finalized. "
            "Finish or retry full-class generation before publishing."
        )
