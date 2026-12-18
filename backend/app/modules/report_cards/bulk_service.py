from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.report_cards.bulk_schemas import (
    BulkActionResponse,
    BulkActionSkippedItem,
    ReportCardBulkScope,
    ReportCardBulkArchiveRequest,
    ReportCardBulkPublishRequest,
    ReportCardBulkReopenRequest,
)
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.rank_reissue import PublicationRanks
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.academic_lock import acquire_academic_lifecycle_lock
from app.modules.student_academics.models import AcademicLifecycleAudit
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.student_academics.write_guard import ensure_academic_write_window
from app.modules.report_cards.school_stamp import StampSnapshot, capture_stamp
from app.modules.tenant_admins.models import TenantAdmin
from app.shared.mixins import utc_now


BULK_REPORT_LIFECYCLE_BATCH_SIZE = 50


class BulkReportCardService:
    @staticmethod
    async def _scope_cards(
        db: AsyncSession,
        actor: TenantAdmin,
        payload: ReportCardBulkPublishRequest
        | ReportCardBulkArchiveRequest
        | ReportCardBulkReopenRequest,
    ):
        return await ReportCardRepository.list_current_cards_for_class_period(
            db,
            actor.tenant_id,
            payload.class_id,
            payload.academic_session_id,
            payload.academic_term_id,
        )

    @staticmethod
    async def _scope_card_ids(
        db: AsyncSession,
        actor: TenantAdmin,
        payload: ReportCardBulkPublishRequest
        | ReportCardBulkArchiveRequest
        | ReportCardBulkReopenRequest,
    ) -> list[uuid.UUID]:
        """Freeze the target set so commits cannot cause offset drift."""

        cards = await BulkReportCardService._scope_cards(db, actor, payload)
        return [card.id for card in cards]

    @staticmethod
    def _matches_frozen_scope(card: ReportCard | None, payload: ReportCardBulkScope) -> bool:
        return bool(
            card is not None
            and card.class_id == payload.class_id
            and card.academic_session_id == payload.academic_session_id
            and card.academic_term_id == payload.academic_term_id
            and card.superseded_at is None
        )

    @staticmethod
    async def _audit(
        db: AsyncSession,
        *,
        actor: TenantAdmin,
        report_card_id: uuid.UUID,
        action: str,
        previous_status: ReportCardStatus,
        new_status: ReportCardStatus,
        reason: str | None = None,
    ) -> None:
        await StudentAcademicRepository.add_academic_lifecycle_audit(
            db,
            AcademicLifecycleAudit(
                tenant_id=actor.tenant_id,
                entity_type="report_card",
                entity_id=report_card_id,
                action=action,
                previous_status=previous_status.value,
                new_status=new_status.value,
                acting_admin_id=actor.id,
                reason=reason,
            ),
        )

    @staticmethod
    async def publish(
        db: AsyncSession,
        actor: TenantAdmin,
        payload: ReportCardBulkPublishRequest,
        *,
        stamp: StampSnapshot | None = None,
        target_ids: list[uuid.UUID] | None = None,
        commit: bool = True,
    ) -> BulkActionResponse:
        card_ids = (
            target_ids
            if target_ids is not None
            else await BulkReportCardService._scope_card_ids(db, actor, payload)
        )
        if stamp is None:
            stamp = await capture_stamp(db, actor.tenant_id)
        matched = 0
        processed = 0
        skipped: list[BulkActionSkippedItem] = []

        for start in range(0, len(card_ids), BULK_REPORT_LIFECYCLE_BATCH_SIZE):
            if commit:
                # The route's write-window lock was released by the prior commit.
                await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
            batch_ids = card_ids[start : start + BULK_REPORT_LIFECYCLE_BATCH_SIZE]
            await ReportCardService._lock_academic_evidence(db, actor.tenant_id)
            issued: list[ReportCard] = []
            for card_id in batch_ids:
                card = await ReportCardRepository.get_by_id(
                    db,
                    actor.tenant_id,
                    card_id,
                    lock=target_ids is not None,
                )
                if not BulkReportCardService._matches_frozen_scope(card, payload):
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card_id, reason="Report card no longer matches this job scope."
                        )
                    )
                    continue
                if card is None or card.status != ReportCardStatus.DRAFT:
                    if target_ids is not None:
                        skipped.append(
                            BulkActionSkippedItem(
                                id=card_id, reason="Report card is no longer a draft."
                            )
                        )
                    continue
                matched += 1
                try:
                    async with db.begin_nested():
                        previous = card.status
                        await ReportCardService.publish(
                            db,
                            actor,
                            card.id,
                            commit=False,
                            stamp=stamp,
                            defer_batch_ranking=True,
                        )
                        await BulkReportCardService._audit(
                            db,
                            actor=actor,
                            report_card_id=card.id,
                            action="bulk_publish",
                            previous_status=previous,
                            new_status=ReportCardStatus.PUBLISHED,
                        )
                    issued.append(card)
                    processed += 1
                except (BadRequestException, NotFoundException) as exc:
                    skipped.append(BulkActionSkippedItem(id=card_id, reason=str(exc)))
            # Only successful savepoints contribute new marks. Reconcile once before the
            # chunk commits so several corrections never create intermediate peer revisions.
            if issued:
                ranks = PublicationRanks(
                    await BulkReportCardService._scope_cards(db, actor, payload)
                )
                await ranks.reconcile(
                    db,
                    actor,
                    issued[0],
                    utc_now(),
                    confirmation=None,
                    batch_ids={row.id for row in issued},
                )
                await db.flush()
            if commit:
                await db.commit()

        return BulkActionResponse(
            matched=len(target_ids) if target_ids is not None else matched,
            processed=processed,
            skipped=skipped,
        )

    @staticmethod
    async def archive(
        db: AsyncSession,
        actor: TenantAdmin,
        payload: ReportCardBulkArchiveRequest,
        *,
        target_ids: list[uuid.UUID] | None = None,
        commit: bool = True,
    ) -> BulkActionResponse:
        card_ids = (
            target_ids
            if target_ids is not None
            else await BulkReportCardService._scope_card_ids(db, actor, payload)
        )
        processed = 0
        skipped: list[BulkActionSkippedItem] = []

        for start in range(0, len(card_ids), BULK_REPORT_LIFECYCLE_BATCH_SIZE):
            if commit:
                # The route's write-window lock was released by the prior commit.
                await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
            batch_ids = card_ids[start : start + BULK_REPORT_LIFECYCLE_BATCH_SIZE]
            await acquire_academic_lifecycle_lock(db, tenant_id=actor.tenant_id)
            for card_id in batch_ids:
                card = await ReportCardRepository.get_by_id(db, actor.tenant_id, card_id, lock=True)
                if target_ids is not None and not BulkReportCardService._matches_frozen_scope(
                    card, payload
                ):
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card_id, reason="Report card no longer matches this job scope."
                        )
                    )
                    continue
                if card is None:
                    skipped.append(
                        BulkActionSkippedItem(id=card_id, reason="Report card no longer exists.")
                    )
                    continue
                if card.status == ReportCardStatus.PUBLISHED:
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card.id,
                            reason=(
                                "Published report revisions are immutable and cannot be "
                                "archived in place."
                            ),
                        )
                    )
                    continue
                if card.status == ReportCardStatus.ARCHIVED:
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card.id,
                            reason="Report card is already archived.",
                        )
                    )
                    continue

                async with db.begin_nested():
                    previous = card.status
                    card.status = ReportCardStatus.ARCHIVED
                    await ReportCardRepository.save(db, card)
                    await BulkReportCardService._audit(
                        db,
                        actor=actor,
                        report_card_id=card.id,
                        action="bulk_archive",
                        previous_status=previous,
                        new_status=ReportCardStatus.ARCHIVED,
                        reason=payload.reason,
                    )
                processed += 1
            if commit:
                await db.commit()

        return BulkActionResponse(
            matched=len(card_ids),
            processed=processed,
            skipped=skipped,
        )

    @staticmethod
    async def reopen(
        db: AsyncSession,
        actor: TenantAdmin,
        payload: ReportCardBulkReopenRequest,
        *,
        target_ids: list[uuid.UUID] | None = None,
        commit: bool = True,
    ) -> BulkActionResponse:
        card_ids = (
            target_ids
            if target_ids is not None
            else await BulkReportCardService._scope_card_ids(db, actor, payload)
        )
        processed = 0
        skipped: list[BulkActionSkippedItem] = []

        for start in range(0, len(card_ids), BULK_REPORT_LIFECYCLE_BATCH_SIZE):
            if commit:
                # The route's write-window lock was released by the prior commit.
                await ensure_academic_write_window(db, tenant_id=actor.tenant_id)
            batch_ids = card_ids[start : start + BULK_REPORT_LIFECYCLE_BATCH_SIZE]
            await acquire_academic_lifecycle_lock(db, tenant_id=actor.tenant_id)
            for card_id in batch_ids:
                card = await ReportCardRepository.get_by_id(db, actor.tenant_id, card_id, lock=True)
                if target_ids is not None and not BulkReportCardService._matches_frozen_scope(
                    card, payload
                ):
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card_id, reason="Report card no longer matches this job scope."
                        )
                    )
                    continue
                if card is None:
                    skipped.append(
                        BulkActionSkippedItem(id=card_id, reason="Report card no longer exists.")
                    )
                    continue
                if card.status != ReportCardStatus.ARCHIVED:
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card.id,
                            reason=(
                                "Only archived drafts can be reopened; current status is "
                                f"{card.status.value}."
                            ),
                        )
                    )
                    continue
                if card.superseded_at is not None or card.published_at is not None:
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card.id,
                            reason=(
                                "Historical or previously published revisions cannot be reopened."
                            ),
                        )
                    )
                    continue
                current_draft = await ReportCardRepository.get_current_draft(
                    db,
                    actor.tenant_id,
                    card.student_id,
                    card.academic_session_id,
                    card.academic_term_id,
                )
                if current_draft is not None and current_draft.id != card.id:
                    skipped.append(
                        BulkActionSkippedItem(
                            id=card.id,
                            reason="A current draft already exists.",
                        )
                    )
                    continue

                async with db.begin_nested():
                    previous = card.status
                    card.status = ReportCardStatus.DRAFT
                    await ReportCardRepository.save(db, card)
                    await BulkReportCardService._audit(
                        db,
                        actor=actor,
                        report_card_id=card.id,
                        action="bulk_reopen",
                        previous_status=previous,
                        new_status=ReportCardStatus.DRAFT,
                        reason=payload.reason,
                    )
                processed += 1
            if commit:
                await db.commit()

        return BulkActionResponse(
            matched=len(card_ids),
            processed=processed,
            skipped=skipped,
        )
