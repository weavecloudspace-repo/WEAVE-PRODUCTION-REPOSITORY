"""Validation for performance-range principal comment selection."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestException
from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
)
from app.modules.report_cards.comment_range_policy import template_score_match
from app.modules.report_cards.comment_schemas import CommentTemplateResponse
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.tenant_admins.models import TenantAdmin


async def require_admin_template_for_performance(
    db: AsyncSession,
    *,
    admin: TenantAdmin,
    template_id: UUID,
    performance_percentage: Decimal,
) -> CommentTemplateResponse:
    """Require an active admin comment covering the calculated performance."""

    matches = await ReportCommentService.templates_for_performance(
        db,
        tenant_id=admin.tenant_id,
        owner_type=CommentTemplateOwnerType.TENANT_ADMIN,
        owner_id=admin.id,
        performance_percentage=performance_percentage,
    )
    template = next((item for item in matches if item.id == template_id), None)
    if template is None:
        raise BadRequestException(
            "The selected principal comment does not match this student's overall performance range."
        )
    return template


async def refresh_principal_comment_for_performance(
    db: AsyncSession,
    *,
    admin: TenantAdmin,
    saved_text: str | None,
    source_template_id: UUID | None,
    performance_percentage: Decimal,
) -> tuple[str | None, UUID | None]:
    """Keep manual wording; reselect a recorded template against current performance."""
    if source_template_id is None:
        # Older versions sometimes lost provenance. Never infer it from wording.
        return saved_text, None

    # The source was already selected on this report. It may belong to a
    # different admin. Reusing wording already present on this report is safe;
    # do not expose edits to a different admin's private template.
    original = await db.scalar(
        select(CommentTemplate).where(
            CommentTemplate.id == source_template_id,
            CommentTemplate.tenant_id == admin.tenant_id,
            CommentTemplate.owner_type == CommentTemplateOwnerType.TENANT_ADMIN,
            CommentTemplate.status == CommentTemplateStatus.ACTIVE,
            or_(CommentTemplate.tenant_admin_id == admin.id, CommentTemplate.text == saved_text),
            template_score_match(performance_percentage),
        )
    )
    if original is not None:
        return original.text, original.id

    replacement = await ReportCommentService.principal_default_for_performance(
        db, admin=admin, performance_percentage=performance_percentage
    )
    if replacement is not None:
        return replacement.text, replacement.id

    # A missing comment is preferable to stale wording presented as manual.
    return None, None
