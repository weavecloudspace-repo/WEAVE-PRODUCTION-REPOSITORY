"""Ownership of individual academic marks recorded by TMA grading."""

from collections.abc import Iterable, Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenException
from app.modules.student_academics.models import StudentAssessmentScore
from app.modules.student_academics.schemas import StudentAssessmentScoreUpsert


async def tma_managed_score_ids(
    db: AsyncSession, tenant_id: UUID, score_ids: Iterable[UUID]
) -> set[UUID]:
    """Resolve active provenance for a whole page or write in one query."""
    from app.modules.tma.models import TMAAttempt

    ids = set(score_ids)
    if not ids:
        return set()
    result = await db.execute(
        select(TMAAttempt.score_id).where(
            TMAAttempt.tenant_id == tenant_id,
            TMAAttempt.score_id.in_(ids),
            TMAAttempt.score_reversed_at.is_(None),
        )
    )
    return {score_id for score_id in result.scalars() if score_id is not None}


def score_row_ids(rows) -> set[UUID]:
    return {score_id for _, score in rows if (score_id := getattr(score, "id", None)) is not None}


def reject_tma_mark_changes(
    existing: Mapping[UUID, StudentAssessmentScore],
    incoming: Mapping[UUID, StudentAssessmentScoreUpsert],
    managed_ids: set[UUID],
) -> None:
    """An omitted or unchanged TMA mark is safe; any overwrite or clear is not."""
    for component_id, record in existing.items():
        if getattr(record, "id", None) not in managed_ids or component_id not in incoming:
            continue
        change = incoming[component_id]
        if (
            change.score != record.score
            or change.cbt_score is not None
            or change.theory_score is not None
        ):
            raise ForbiddenException("Marks graded by TMA cannot be changed or cleared in Results.")
