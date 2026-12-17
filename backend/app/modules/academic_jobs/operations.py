"""Dispatch academic job work to the same services as the synchronous routes."""

from __future__ import annotations

from typing import TypeAlias
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestException, ConflictException, NotFoundException
from app.modules.academic_jobs.cancellation import draft_evidence
from app.modules.classes.models import ClassRoom
from app.modules.report_cards.bulk_schemas import (
    BulkActionResponse,
    ReportCardBulkArchiveRequest,
    ReportCardBulkPublishRequest,
    ReportCardBulkReopenRequest,
)
from app.modules.report_cards.bulk_service import BulkReportCardService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.schemas import ReportCardGenerateRequest
from app.modules.report_cards.school_stamp import StampSnapshot
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.bulk_results_router import (
    AdminBulkReopenRequest,
    AdminBulkTransitionRequest,
    BulkResultActionResponse,
    BulkResultLifecycleService,
    ResultBulkScope,
)
from app.modules.student_academics.models import AcademicResultStatus, StudentSubjectResult
from app.modules.student_academics.repository import StudentAcademicRepository
from app.modules.students.models import Student
from app.modules.subscriptions.service import SubscriptionFeatureService
from app.modules.subscriptions.subscription_enums import FeatureCode
from app.modules.tenant_admins.models import TenantAdmin

AcademicJobPayload: TypeAlias = (
    AdminBulkTransitionRequest
    | AdminBulkReopenRequest
    | ReportCardGenerateRequest
    | ReportCardBulkPublishRequest
    | ReportCardBulkArchiveRequest
    | ReportCardBulkReopenRequest
)

_PAYLOAD_MODELS: dict[str, type[AcademicJobPayload]] = {
    "result.transition": AdminBulkTransitionRequest,
    "result.reopen": AdminBulkReopenRequest,
    "report.generate": ReportCardGenerateRequest,
    "report.publish": ReportCardBulkPublishRequest,
    "report.archive": ReportCardBulkArchiveRequest,
    "report.reopen": ReportCardBulkReopenRequest,
}


def validate_payload(kind: str, payload: dict[str, object]) -> AcademicJobPayload:
    model = _PAYLOAD_MODELS.get(kind)
    if model is None:
        raise BadRequestException("Unknown academic job action.")
    try:
        validated = model.model_validate(payload)
    except ValidationError as exc:
        # Inputs and assertion context may contain submitted notes. Do not echo them.
        raise BadRequestException("Invalid details for this academic job.") from exc
    if isinstance(validated, ReportCardGenerateRequest) and validated.class_id is None:
        raise BadRequestException("Worker-backed report generation requires a class.")
    return validated


async def ensure_entitlement(db: AsyncSession, tenant_id: UUID) -> None:
    await SubscriptionFeatureService.ensure_feature_enabled(
        db=db, tenant_id=tenant_id, feature=FeatureCode.BULK_ACADEMIC_OPERATIONS
    )


async def validate_target_scope(
    db: AsyncSession,
    actor: TenantAdmin,
    payload: AcademicJobPayload,
) -> None:
    """Validate immutable job scope without loading any student results."""
    await ensure_entitlement(db, actor.tenant_id)
    class_id = payload.class_id
    if class_id is None:
        raise BadRequestException("A class is required for this job.")
    owned_class = await db.scalar(
        select(ClassRoom.id).where(ClassRoom.id == class_id, ClassRoom.tenant_id == actor.tenant_id)
    )
    if owned_class is None:
        raise NotFoundException("Class not found.")
    if isinstance(payload, ResultBulkScope):
        await BulkResultLifecycleService._validate_period(db, actor.tenant_id, payload)
        return

    term = await StudentAcademicRepository.get_term_by_id(
        db, actor.tenant_id, payload.academic_term_id
    )
    if term is None or term.academic_session_id != payload.academic_session_id:
        raise NotFoundException("Academic session or term is invalid.")


async def select_targets(
    db: AsyncSession,
    actor: TenantAdmin,
    kind: str,
    payload: AcademicJobPayload,
) -> list[UUID]:
    """Select IDs for a single durable snapshot; never reselect on a retry."""
    await validate_target_scope(db, actor, payload)
    class_id = payload.class_id
    if isinstance(payload, ResultBulkScope):
        source = (
            BulkResultLifecycleService._PREVIOUS_STATUS[AcademicResultStatus(payload.target_status)]
            if isinstance(payload, AdminBulkTransitionRequest)
            else AcademicResultStatus.LOCKED
        )
        stmt = (
            select(StudentSubjectResult.id)
            .where(
                *BulkResultLifecycleService._scope_filters(
                    tenant_id=actor.tenant_id, payload=payload, result_status=source
                )
            )
            .order_by(StudentSubjectResult.created_at, StudentSubjectResult.id)
        )
        return list((await db.scalars(stmt)).all())

    if isinstance(payload, ReportCardGenerateRequest):
        stmt = (
            select(Student.id)
            .where(
                Student.tenant_id == actor.tenant_id,
                Student.class_id == class_id,
                Student.is_archived.is_(False),
            )
            .order_by(Student.id)
        )
        return list((await db.scalars(stmt)).all())

    stmt = (
        select(ReportCard.id)
        .where(
            ReportCard.tenant_id == actor.tenant_id,
            ReportCard.class_id == class_id,
            ReportCard.academic_session_id == payload.academic_session_id,
            ReportCard.academic_term_id == payload.academic_term_id,
            ReportCard.superseded_at.is_(None),
        )
        .order_by(ReportCard.id)
    )
    if kind == "report.publish":
        stmt = stmt.where(ReportCard.status == ReportCardStatus.DRAFT)
    return list((await db.scalars(stmt)).all())


def _complete_outcomes(
    target_ids: list[UUID], response: BulkResultActionResponse | BulkActionResponse
) -> dict[UUID, str | None]:
    skips = {row.id: row.reason for row in response.skipped}
    outcomes = {target_id: skips.get(target_id) for target_id in target_ids}
    # Never claim success for an item a service silently ignored.
    if set(skips) - outcomes.keys() or response.processed != sum(
        value is None for value in outcomes.values()
    ):
        raise RuntimeError("Academic job service did not account for every frozen target.")
    return outcomes


async def execute_batch(
    db: AsyncSession,
    actor: TenantAdmin,
    kind: str,
    payload: AcademicJobPayload,
    target_ids: list[UUID],
    *,
    stamp: StampSnapshot | None = None,
    undo_evidence: dict[UUID, dict] | None = None,
    refreshed_targets: set[UUID] | None = None,
) -> dict[UUID, str | None]:
    """Apply a bounded batch; the caller commits changes and checkpoints together."""
    await ensure_entitlement(db, actor.tenant_id)
    if isinstance(payload, AdminBulkTransitionRequest):
        return _complete_outcomes(
            target_ids,
            await BulkResultLifecycleService.admin_transition(
                db, actor, payload, target_ids=target_ids, commit=False
            ),
        )
    if isinstance(payload, AdminBulkReopenRequest):
        return _complete_outcomes(
            target_ids,
            await BulkResultLifecycleService.admin_reopen(
                db, actor, payload, target_ids=target_ids, commit=False
            ),
        )
    if isinstance(payload, ReportCardBulkPublishRequest):
        return _complete_outcomes(
            target_ids,
            await BulkReportCardService.publish(
                db, actor, payload, target_ids=target_ids, commit=False, stamp=stamp
            ),
        )
    if isinstance(payload, ReportCardBulkArchiveRequest):
        return _complete_outcomes(
            target_ids,
            await BulkReportCardService.archive(
                db, actor, payload, target_ids=target_ids, commit=False
            ),
        )
    if isinstance(payload, ReportCardBulkReopenRequest):
        return _complete_outcomes(
            target_ids,
            await BulkReportCardService.reopen(
                db, actor, payload, target_ids=target_ids, commit=False
            ),
        )
    if kind != "report.generate" or payload.class_id is None:
        raise BadRequestException("Class report generation requires a class.")
    outcomes: dict[UUID, str | None] = {}
    for student_id in target_ids:
        try:
            async with db.begin_nested():
                card, refreshed = await ReportCardService.generate_or_refresh_for_student(
                    db,
                    actor,
                    student_id=student_id,
                    academic_session_id=payload.academic_session_id,
                    academic_term_id=payload.academic_term_id,
                    apply_default_principal_template=payload.apply_default_principal_template,
                    expected_class_id=payload.class_id,
                )
        except (BadRequestException, ConflictException, NotFoundException) as exc:
            outcomes[student_id] = exc.detail
        else:
            outcomes[student_id] = None
            if refreshed:
                if refreshed_targets is not None:
                    refreshed_targets.add(student_id)
                # Refresh archived a predecessor. Deleting only the replacement
                # is not an undo of that operation.
            elif undo_evidence is not None:
                undo_evidence[student_id] = draft_evidence(card.id, card.updated_at)
    return outcomes


async def finalize_job(
    db: AsyncSession, actor: TenantAdmin, kind: str, payload: AcademicJobPayload
) -> None:
    if kind == "report.generate" and payload.class_id is not None:
        await ReportCardService._lock_academic_evidence(db, actor.tenant_id)
        await ReportCardService._apply_class_positions(
            db,
            actor.tenant_id,
            payload.class_id,
            payload.academic_session_id,
            payload.academic_term_id,
        )
