from typing import Annotated, Literal, TypeAlias
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.dependencies.db import DbSession
from app.core.dependencies.route_guards import get_current_tenant_admin
from app.modules.report_cards.broadsheet_service import TeacherBroadsheetService
from app.modules.report_cards.comment_schemas import (
    TeacherBroadsheetPassportsResponse,
    TeacherBroadsheetStudentResult,
)
from app.modules.report_cards.schemas import (
    AdminBroadsheetResponse,
    ReportCardBulkGenerateResponse,
    ReportCardClassOverviewResponse,
    ReportCardGenerateRequest,
    ReportCardResponse,
)
from app.modules.report_cards.service import ReportCardService
from app.modules.subscriptions.service import SubscriptionFeatureService
from app.modules.subscriptions.subscription_enums import FeatureCode
from app.modules.tenant_admins.models import TenantAdmin

router = APIRouter(
    prefix="/tenant-admin/academic/report-cards",
    tags=["Tenant Admin Report Cards"],
)
CurrentTenantAdmin: TypeAlias = Annotated[TenantAdmin, Depends(get_current_tenant_admin)]


@router.post("/generate", status_code=status.HTTP_201_CREATED)
async def generate_report_card(
    payload: ReportCardGenerateRequest,
    db: DbSession,
    current_admin: CurrentTenantAdmin,
) -> ReportCardResponse | ReportCardBulkGenerateResponse:
    feature = (
        FeatureCode.BULK_ACADEMIC_OPERATIONS
        if payload.class_id is not None
        else FeatureCode.REPORT_CARDS
    )
    await SubscriptionFeatureService.ensure_feature_enabled(
        db=db,
        tenant_id=current_admin.tenant_id,
        feature=feature,
    )
    # Explicit/default performance-range comment validation is centralized in
    # ReportCardService so single and bulk generation cannot drift.
    return await ReportCardService.generate(db, current_admin, payload)


@router.get("/overview", response_model=ReportCardClassOverviewResponse)
async def report_card_class_overview(
    db: DbSession,
    current_admin: CurrentTenantAdmin,
    class_id: UUID = Query(...),
    academic_session_id: UUID = Query(...),
    academic_term_id: UUID = Query(...),
    search: str | None = Query(default=None, max_length=120),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> ReportCardClassOverviewResponse:
    return await ReportCardService.class_overview(
        db,
        current_admin,
        class_id=class_id,
        academic_session_id=academic_session_id,
        academic_term_id=academic_term_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get("/broadsheet", response_model=AdminBroadsheetResponse)
async def admin_broadsheet(
    db: DbSession,
    response: Response,
    current_admin: CurrentTenantAdmin,
    academic_session_id: UUID,
    academic_term_id: UUID,
    class_id: UUID | None = None,
    academic_level_id: UUID | None = None,
    search: str | None = Query(default=None, max_length=120),
    readiness_status: Literal["ready", "waiting_for_results", "override_required"] | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=50),
) -> AdminBroadsheetResponse:
    response.headers["Cache-Control"] = "private, no-store"
    return await ReportCardService.admin_broadsheet(
        db,
        current_admin,
        academic_session_id=academic_session_id,
        academic_term_id=academic_term_id,
        class_id=class_id,
        academic_level_id=academic_level_id,
        search=search,
        offset=offset,
        limit=limit,
        readiness_status=readiness_status,
    )


@router.get("/broadsheet/passports", response_model=TeacherBroadsheetPassportsResponse)
async def admin_broadsheet_passports(
    db: DbSession,
    response: Response,
    current_admin: CurrentTenantAdmin,
    student_ids: Annotated[list[UUID], Query(min_length=1, max_length=6)],
    class_id: UUID,
    academic_session_id: UUID,
    academic_term_id: UUID,
) -> TeacherBroadsheetPassportsResponse:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return await TeacherBroadsheetService.read_admin_passports(
        db,
        actor=current_admin,
        class_id=class_id,
        academic_session_id=academic_session_id,
        academic_term_id=academic_term_id,
        student_ids=student_ids,
    )


@router.get("/broadsheet/{student_id}", response_model=TeacherBroadsheetStudentResult)
async def admin_broadsheet_student(
    db: DbSession,
    response: Response,
    current_admin: CurrentTenantAdmin,
    student_id: UUID,
    class_id: UUID,
    academic_session_id: UUID,
    academic_term_id: UUID,
) -> TeacherBroadsheetStudentResult:
    response.headers["Cache-Control"] = "private, no-store"
    return await TeacherBroadsheetService.read_admin_student(
        db,
        actor=current_admin,
        class_id=class_id,
        academic_session_id=academic_session_id,
        academic_term_id=academic_term_id,
        student_id=student_id,
    )
