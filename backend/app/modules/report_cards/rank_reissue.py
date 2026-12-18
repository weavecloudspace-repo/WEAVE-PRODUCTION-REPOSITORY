"""Reconcile official class positions under the academic lifecycle lock."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.auth_identity.models import ActorType
from app.modules.report_cards.models import (
    ReportCard,
    ReportCardStatus,
    ReportCardSubjectComponent,
    ReportCardSubjectLine,
)
from app.modules.report_cards.ranking_policy import _dense_rank
from app.modules.student_academics.models import AcademicLifecycleAudit
from app.modules.tenant_admins.models import TenantAdmin


class PublicationRanks:
    """One class snapshot per locked transaction or bulk chunk, never shared across commits."""

    def __init__(self, cards: list[ReportCard]):
        self.drafts = {c.student_id: c for c in cards if c.status == ReportCardStatus.DRAFT}
        self.official = {c.student_id: c for c in cards if c.status == ReportCardStatus.PUBLISHED}

    async def reconcile(
        self,
        db: AsyncSession,
        actor: TenantAdmin,
        card: ReportCard,
        now: datetime,
        *,
        confirmation: str | None,
        batch_ids: set[UUID] | None = None,
    ) -> None:
        # Retain the class generation population, but never use another student's
        # unpublished correction in place of their current issued marks.
        cohort = self.drafts | self.official | {card.student_id: card}
        if any(
            c.tenant_id != actor.tenant_id
            or c.class_id != card.class_id
            or c.academic_session_id != card.academic_session_id
            or c.academic_term_id != card.academic_term_id
            for c in cohort.values()
        ):
            raise BadRequestException("Report ranking scope changed. Refresh and try again.")
        ranks = _dense_rank([(sid, row.average_score) for sid, row in cohort.items()])
        size = len(cohort)
        issuing = batch_ids if batch_ids is not None else {card.id}
        changes = [
            row
            for sid, row in self.official.items()
            if sid != card.student_id
            and row.id not in issuing
            and (row.position, row.position_out_of) != (ranks[sid], size)
        ]
        previous = self.official.get(card.student_id)
        if batch_ids is None and (previous is not None or changes or confirmation is not None):
            # A concurrent correction can change the affected students even if the count is equal.
            state = (
                card.id,
                card.updated_at,
                previous.id if previous else None,
                ranks[card.student_id],
                size,
                sorted(
                    (row.id, row.position, row.position_out_of, ranks[row.student_id])
                    for row in changes
                ),
            )
            token = sha256(repr(state).encode()).hexdigest()
            if confirmation != token:
                raise ConflictException(
                    "Review class positions before publishing this report.",
                    payload={
                        "conflict_code": "report_rank_confirmation",
                        "rank_confirmation": token,
                        "affected_count": len(changes),
                        "position": ranks[card.student_id],
                        "position_out_of": size,
                        "is_revision": previous is not None,
                    },
                )

        # The batch rows are new issues, still inside the same uncommitted transaction.
        for sid, row in cohort.items():
            if row.id in issuing:
                row.position, row.position_out_of = ranks[sid], size
        if changes:
            await self._reissue(db, actor, card, now, changes, ranks, size)
        self.official[card.student_id] = card
        self.drafts.pop(card.student_id, None)

    async def _reissue(
        self,
        db: AsyncSession,
        actor: TenantAdmin,
        card: ReportCard,
        now: datetime,
        changes: list[ReportCard],
        ranks: dict[UUID, int],
        size: int,
    ) -> None:
        # Include archived versions and unrelated open drafts in version allocation.
        versions = dict(
            (
                await db.execute(
                    select(ReportCard.student_id, func.max(ReportCard.version))
                    .where(
                        ReportCard.tenant_id == actor.tenant_id,
                        ReportCard.academic_session_id == card.academic_session_id,
                        ReportCard.academic_term_id == card.academic_term_id,
                        ReportCard.student_id.in_([row.student_id for row in changes]),
                    )
                    .group_by(ReportCard.student_id)
                )
            )
            .tuples()
            .all()
        )
        replacements: list[ReportCard] = []
        for old in changes:
            # Preserve the original evidence, stamp and any outstanding review flag.
            # No grade, comment, stamp or notification workflow is run for a peer.
            new = ReportCard(
                id=uuid4(),
                tenant_id=actor.tenant_id,
                student_id=old.student_id,
                class_id=old.class_id,
                academic_session_id=old.academic_session_id,
                academic_term_id=old.academic_term_id,
                academic_level_id=old.academic_level_id,
                academic_level_department_id=old.academic_level_department_id,
                academic_level_name_snapshot=old.academic_level_name_snapshot,
                class_name_snapshot=old.class_name_snapshot,
                class_arm_snapshot=old.class_arm_snapshot,
                department_name_snapshot=old.department_name_snapshot,
                teacher_name_snapshot=old.teacher_name_snapshot,
                total_score=old.total_score,
                average_score=old.average_score,
                class_teacher_comment=old.class_teacher_comment,
                teacher_comment_source=old.teacher_comment_source,
                teacher_comment_source_id=old.teacher_comment_source_id,
                teacher_comment_override_reason=old.teacher_comment_override_reason,
                teacher_comment_override_admin_id=old.teacher_comment_override_admin_id,
                teacher_comment_override_at=old.teacher_comment_override_at,
                principal_comment=old.principal_comment,
                principal_comment_source_template_id=old.principal_comment_source_template_id,
                school_stamp_asset_id=old.school_stamp_asset_id,
                school_stamp_date=old.school_stamp_date,
                position=ranks[old.student_id],
                position_out_of=size,
                version=versions[old.student_id] + 1,
                replaces_report_card_id=old.id,
                is_outdated=old.is_outdated,
                status=ReportCardStatus.PUBLISHED,
                generated_by_actor_type=ActorType.TENANT_ADMIN.value,
                generated_by_actor_id=actor.id,
                published_at=now,
                published_by=actor.id,
            )
            old.is_outdated = True
            old.superseded_at = now
            replacements.append(new)
            db.add(
                AcademicLifecycleAudit(
                    tenant_id=actor.tenant_id,
                    entity_type="report_card",
                    entity_id=new.id,
                    action="rank_reissue",
                    acting_admin_id=actor.id,
                    previous_status=old.status.value,
                    new_status=new.status.value,
                    metadata_json={
                        "source_card_id": str(card.id),
                        "replaces": str(old.id),
                        "old_position": old.position,
                        "new_position": new.position,
                        "old_size": old.position_out_of,
                        "new_size": size,
                    },
                )
            )
        # Release partial unique indexes before inserting the next official versions.
        await db.flush()
        db.add_all(replacements)
        await db.flush()
        await _copy_evidence(db, actor.tenant_id, [row.id for row in replacements])
        for new in replacements:
            self.official[new.student_id] = new
            pending = self.drafts.get(new.student_id)
            if pending is not None:
                pending.version = new.version + 1
                pending.replaces_report_card_id = new.id


async def _copy_evidence(db: AsyncSession, tenant_id: UUID, new_ids: list[UUID]) -> None:
    """Two INSERT ... SELECT statements regardless of class or subject count."""
    line = ReportCardSubjectLine
    component = ReportCardSubjectComponent
    issued = aliased(line)
    cards = (ReportCard.tenant_id == tenant_id, ReportCard.id.in_(new_ids))
    # Use the transaction's connection: parent ORM writes already invalidate the
    # exact student/class caches. These inserts create immutable children only.
    conn = await db.connection()
    await conn.execute(
        line.__table__.insert().from_select(
            [
                "id",
                "tenant_id",
                "report_card_id",
                "student_subject_result_id",
                "subject_id",
                "subject_name",
                "subject_code",
                "teacher_name",
                "total_score",
                "grade",
                "remark",
            ],
            select(
                func.gen_random_uuid(),
                line.tenant_id,
                ReportCard.id,
                line.student_subject_result_id,
                line.subject_id,
                line.subject_name,
                line.subject_code,
                line.teacher_name,
                line.total_score,
                line.grade,
                line.remark,
            )
            .select_from(ReportCard)
            .join(line, line.report_card_id == ReportCard.replaces_report_card_id)
            .where(*cards, line.tenant_id == tenant_id),
            include_defaults=False,
        )
    )
    await conn.execute(
        component.__table__.insert().from_select(
            [
                "id",
                "tenant_id",
                "report_card_subject_line_id",
                "assessment_component_id",
                "name",
                "code",
                "position",
                "maximum_score",
                "score",
            ],
            select(
                func.gen_random_uuid(),
                component.tenant_id,
                issued.id,
                component.assessment_component_id,
                component.name,
                component.code,
                component.position,
                component.maximum_score,
                component.score,
            )
            .select_from(ReportCard)
            .join(line, line.report_card_id == ReportCard.replaces_report_card_id)
            .join(
                issued,
                (issued.report_card_id == ReportCard.id) & (issued.subject_id == line.subject_id),
            )
            .join(component, component.report_card_subject_line_id == line.id)
            .where(
                *cards,
                line.tenant_id == tenant_id,
                issued.tenant_id == tenant_id,
                component.tenant_id == tenant_id,
            ),
            include_defaults=False,
        )
    )
