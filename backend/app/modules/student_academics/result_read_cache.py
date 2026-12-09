"""Staff result reads with an authoritative check ahead of the Redis lookup."""

from typing import TypedDict
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache.redis import get_redis
from app.modules.academic_sync.cache import cached_authorized_read
from app.modules.classes.models import ClassRoom
from app.modules.student_academics.models import (
    AcademicResultStatus,
    AcademicSession,
    AcademicTerm,
    TeacherAssignment,
)
from app.modules.student_academics.schemas import StudentSubjectResultListResponse
from app.modules.student_academics.service import StudentAcademicService
from app.modules.teachers.models import TeacherMembership
from app.modules.tenant_admins.models import TenantAdmin


class ResultReadFilters(TypedDict, total=False):
    student_id: UUID | None
    class_id: UUID | None
    teacher_id: UUID | None
    subject_id: UUID | None
    teacher_assignment_id: UUID | None
    academic_session_id: UUID | None
    academic_term_id: UUID | None
    status: AcademicResultStatus | None
    search: str | None
    is_complete: bool | None
    has_grade: bool | None
    skip: int
    limit: int


async def _has_current_cache_scope(
    db: AsyncSession,
    actor: TenantAdmin | TeacherMembership,
    filters: ResultReadFilters,
) -> UUID | None:
    """Read scope without trusting a stale cached assignment or term."""
    session_id = filters.get("academic_session_id")
    term_id = filters.get("academic_term_id")
    class_id = filters.get("class_id")
    assignment_id = filters.get("teacher_assignment_id")
    teacher = isinstance(actor, TeacherMembership)
    if (
        session_id is None
        or term_id is None
        or (teacher and assignment_id is None)
        or (not teacher and class_id is None)
    ):
        return None

    tenant_id = actor.tenant_id
    query = (
        select(ClassRoom.id)
        .select_from(AcademicTerm)
        .join(
            AcademicSession,
            and_(
                AcademicSession.tenant_id == tenant_id,
                AcademicSession.id == AcademicTerm.academic_session_id,
            ),
        )
        .where(
            AcademicTerm.tenant_id == tenant_id,
            AcademicTerm.id == term_id,
            AcademicTerm.is_current.is_(True),
            AcademicSession.id == session_id,
            AcademicSession.is_current.is_(True),
        )
    )
    if teacher:
        query = query.join(
            TeacherAssignment,
            and_(
                TeacherAssignment.tenant_id == tenant_id,
                TeacherAssignment.id == assignment_id,
                TeacherAssignment.teacher_membership_id == actor.id,
                TeacherAssignment.is_active.is_(True),
            ),
        ).join(
            ClassRoom,
            and_(ClassRoom.tenant_id == tenant_id, ClassRoom.id == TeacherAssignment.class_id),
        )
    else:
        query = query.join(
            ClassRoom, and_(ClassRoom.tenant_id == tenant_id, ClassRoom.id == class_id)
        )
    if teacher and class_id is not None:
        query = query.where(ClassRoom.id == class_id)
    query = query.where(ClassRoom.is_active.is_(True), ClassRoom.archived_at.is_(None))
    return (await db.execute(query)).scalar_one_or_none()


async def read_staff_results(
    db: AsyncSession,
    actor: TenantAdmin | TeacherMembership,
    filters: ResultReadFilters,
) -> StudentSubjectResultListResponse:
    """The calling route has already authenticated an active staff membership."""

    async def fetch() -> StudentSubjectResultListResponse:
        items, total = await StudentAcademicService.list_results(db, actor, **filters)
        return StudentSubjectResultListResponse(items=items, total=total)

    # Preserve the existing behavior of historical or partially scoped requests,
    # but never reuse a cached list without an authoritative current scope.
    if (
        get_redis() is None
        or (filters.get("search") or "").strip()
        or filters.get("skip", 0) >= 500
    ):
        return await fetch()
    class_id = await _has_current_cache_scope(db, actor, filters)
    if class_id is None:
        return await fetch()
    return await cached_authorized_read(
        db=db,
        tenant_id=actor.tenant_id,
        domain="results",
        actor_role="teacher" if isinstance(actor, TeacherMembership) else "tenant_admin",
        actor_id=actor.id,
        resource="staff-list",
        params={**filters, "_cache_class_id": class_id},
        ttl=60,
        response_model=StudentSubjectResultListResponse,
        fetch=fetch,
    )
