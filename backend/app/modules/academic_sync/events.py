"""Publish one scoped refetch hint per audience after a committed academic write."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select, text, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.logging import get_logger
from app.modules.classes.models import ClassRoom
from app.modules.realtime.publisher import RealtimePublisher
from app.modules.student_academics.models import TeacherAssignment
from app.modules.teachers.models import TeacherMembership, TeacherMembershipStatus

logger = get_logger(__name__)
EVENT_TYPE = "academic.changed"


@dataclass(frozen=True, slots=True)
class AcademicChange:
    tenant_id: UUID
    domains: frozenset[str]
    class_id: UUID | None
    term_id: UUID | None
    teacher_id: UUID | None
    student_id: UUID | None


def _uuid(value) -> UUID | None:
    return UUID(value) if value else None


async def collect_academic_changes(db: AsyncSession) -> set[AcademicChange]:
    raw = await db.scalar(text("SELECT current_setting('weave.academic_changes', true)"))
    if not raw:
        return set()
    return {
        AcademicChange(
            UUID(row["tenant_id"]),
            frozenset(row["domains"]) - {"readiness"},
            _uuid(row.get("class_id")),
            _uuid(row.get("term_id")),
            _uuid(row.get("teacher_id")),
            _uuid(row.get("student_id")),
        )
        for row in json.loads(raw)
        if row.get("tenant_id")
    }


def _payload(changes: set[AcademicChange], *, with_students: bool = False) -> dict:
    def ids(attribute: str) -> list[str]:
        values = {getattr(change, attribute) for change in changes}
        return [] if None in values or len(values) > 100 else sorted(map(str, values))

    payload = {
        "event_id": uuid4().hex,
        "domains": sorted({domain for change in changes for domain in change.domains}),
        "class_ids": ids("class_id"),
        "term_ids": ids("term_id"),
    }
    if with_students:
        payload["student_ids"] = ids("student_id")
    return payload


async def _teacher_targets(
    db: AsyncSession, tenant_id: UUID, changes: set[AcademicChange]
) -> dict[UUID, set[AcademicChange]]:
    by_class: dict[UUID, set[AcademicChange]] = defaultdict(set)
    explicit: dict[UUID, set[AcademicChange]] = defaultdict(set)
    broad: set[AcademicChange] = set()
    for change in changes:
        if change.class_id is not None:
            by_class[change.class_id].add(change)
        elif change.teacher_id is None:
            broad.add(change)
        if change.teacher_id is not None:
            explicit[change.teacher_id].add(change)

    targets: dict[UUID, set[AcademicChange]] = defaultdict(set)
    if by_class or broad:
        classrooms = select(
            ClassRoom.teacher_membership_id.label("teacher_id"), ClassRoom.id.label("class_id")
        ).where(ClassRoom.tenant_id == tenant_id, ClassRoom.teacher_membership_id.is_not(None))
        subjects = select(
            TeacherAssignment.teacher_membership_id.label("teacher_id"),
            TeacherAssignment.class_id.label("class_id"),
        ).where(TeacherAssignment.tenant_id == tenant_id, TeacherAssignment.is_active)
        if not broad:
            classrooms = classrooms.where(ClassRoom.id.in_(by_class))
            subjects = subjects.where(TeacherAssignment.class_id.in_(by_class))
        candidates = union(classrooms, subjects).subquery()
        for teacher_id, class_id in await db.execute(
            select(candidates.c.teacher_id, candidates.c.class_id)
            .join(TeacherMembership, TeacherMembership.id == candidates.c.teacher_id)
            .join(ClassRoom, ClassRoom.id == candidates.c.class_id)
            .where(
                TeacherMembership.tenant_id == tenant_id,
                TeacherMembership.status == TeacherMembershipStatus.ACTIVE,
                ClassRoom.tenant_id == tenant_id,
                ClassRoom.is_active.is_(True),
                ClassRoom.archived_at.is_(None),
            )
        ):
            targets[teacher_id].update(by_class.get(class_id, ()))
            targets[teacher_id].update(broad)
    if explicit:
        eligible_ids = await db.scalars(
            select(TeacherMembership.id).where(
                TeacherMembership.tenant_id == tenant_id,
                TeacherMembership.id.in_(explicit),
                TeacherMembership.status == TeacherMembershipStatus.ACTIVE,
            )
        )
        for teacher_id in eligible_ids:
            targets[teacher_id].update(explicit[teacher_id])
    return targets


async def publish_academic_changes(changes: set[AcademicChange]) -> None:
    from app.config.database import AsyncSessionLocal

    tenants: dict[UUID, set[AcademicChange]] = defaultdict(set)
    for change in changes:
        if change.domains:
            tenants[change.tenant_id].add(change)
    for tenant_id, scoped in tenants.items():
        try:
            async with asyncio.timeout(3):
                async with AsyncSessionLocal() as db:
                    targets = await _teacher_targets(db, tenant_id, scoped)
                await RealtimePublisher.to_tenant_admins(
                    event_type=EVENT_TYPE,
                    tenant_id=tenant_id,
                    data=_payload(scoped, with_students=True),
                )
                subscriptions = list(targets.items())
                for start in range(0, len(subscriptions), 16):
                    await asyncio.gather(
                        *(
                            RealtimePublisher.to_actor(
                                event_type=EVENT_TYPE,
                                actor_type="teacher",
                                actor_id=teacher_id,
                                tenant_id=tenant_id,
                                data=_payload(teacher_changes),
                            )
                            for teacher_id, teacher_changes in subscriptions[start : start + 16]
                        )
                    )
        except Exception:
            # Failure of a refresh hint must not report a committed write as failed.
            logger.warning("Academic change notification unavailable", exc_info=True)
