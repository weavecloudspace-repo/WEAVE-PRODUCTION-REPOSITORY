"""Bridge existing async commit boundaries to the academic realtime publisher."""

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.config.logging import get_logger

logger = get_logger(__name__)

_ACADEMIC_DML = "academic_change_possible"
# If a relevant write uses bulk SQL rather than the identity map, there still
# needs to be a post-commit refresh signal. The DB migration independently
# fences the cache for all writes, including maintenance SQL.
_TABLES = frozenset(
    {
        "student_subject_results",
        "student_assessment_scores",
        "tma_attempts",
        "student_enrollments",
        "teacher_assignments",
        "teacher_accounts",
        "classes",
        "academic_levels",
        "arm_labels",
        "students",
        "subjects",
        "academic_sessions",
        "academic_terms",
        "curricula",
        "curriculum_subjects",
        "curriculum_elective_groups",
        "curriculum_subject_departments",
        "student_elective_selections",
        "class_term_department_assignments",
        "departments",
        "academic_level_departments",
        "assessment_schemes",
        "assessment_components",
        "grading_scales",
        "student_term_teacher_comments",
        "teacher_comment_overrides",
        "comment_templates",
        "report_cards",
        "report_card_subject_lines",
        "report_card_subject_components",
    }
)


class _AcademicSyncSession(Session):
    pass


@event.listens_for(_AcademicSyncSession, "before_flush")
def _mark_orm_work(session, _context, _instances):
    if any(
        getattr(obj, "__tablename__", None) in _TABLES
        for obj in (*session.new, *session.dirty, *session.deleted)
    ):
        session.info[_ACADEMIC_DML] = True


@event.listens_for(_AcademicSyncSession, "do_orm_execute")
def _mark_bulk_work(state):
    if (state.is_insert or state.is_update or state.is_delete) and getattr(
        getattr(state.statement, "table", None), "name", None
    ) in _TABLES:
        state.session.info[_ACADEMIC_DML] = True


class AcademicAsyncSession(AsyncSession):
    sync_session_class = _AcademicSyncSession

    async def commit(self) -> None:
        from app.core.cache.events import flush_cache_invalidation_events
        from app.modules.academic_sync.events import (
            collect_academic_changes,
            publish_academic_changes,
        )

        changes = set()
        if self.new or self.dirty or self.deleted:
            await self.flush()
        if self.info.pop(_ACADEMIC_DML, False):
            # Read the transaction-local trigger buffer before commit. A
            # failed commit will never reach the publish path. Savepoint
            # rollbacks also roll back the buffer.
            changes = await collect_academic_changes(self)
        await super().commit()
        if changes:
            try:
                await flush_cache_invalidation_events(self)
                await publish_academic_changes(changes)
            except Exception:
                logger.warning("Post-commit academic refresh unavailable", exc_info=True)

    async def rollback(self) -> None:
        self.info.pop(_ACADEMIC_DML, None)
        await super().rollback()
