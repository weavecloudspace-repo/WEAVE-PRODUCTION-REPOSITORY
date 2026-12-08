"""Implied fractional comment bands use the current active owner, never another profile."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.report_cards.comment_models import (
    CommentTemplate,
    CommentTemplateOwnerType,
    CommentTemplateStatus,
)
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.overview_batch import _principal_available
from app.modules.report_cards.principal_comment_policy import require_admin_template_for_performance


@pytest.mark.asyncio
async def test_comment_decimal_bridge_matches_batch_and_sql_without_crossing_owners(tma_world):
    w = tma_world

    async def add(minimum, maximum, *, admin=True, is_default=True, status="active"):
        return await w.add(
            CommentTemplate(
                tenant_id=w.tenant.id,
                owner_type=(
                    CommentTemplateOwnerType.TENANT_ADMIN
                    if admin
                    else CommentTemplateOwnerType.TEACHER
                ),
                tenant_admin_id=w.admin.id if admin else None,
                teacher_membership_id=None if admin else w.teachers[0].id,
                minimum_score=Decimal(minimum),
                maximum_score=Decimal(maximum),
                text="Test wording",
                is_default=is_default,
                status=CommentTemplateStatus(status),
            )
        )

    async def sql_match(score):
        return await ReportCommentService.templates_for_performance(
            w.db,
            tenant_id=w.tenant.id,
            owner_type=CommentTemplateOwnerType.TENANT_ADMIN,
            owner_id=w.admin.id,
            performance_percentage=Decimal(score),
        )

    low = await add("40", "49")
    alternate = await add("40", "49", is_default=False)
    await add("50", "59", admin=False)
    await add("50", "59", status="archived", is_default=False)
    score = Decimal("49.81")
    snapshot = SimpleNamespace(performance_percentage=score)
    assert await sql_match(score) == []
    assert not _principal_available(snapshot, [low, alternate])

    high = await add("50", "59")
    assert {item.id for item in await sql_match(score)} == {low.id, alternate.id}
    assert _principal_available(snapshot, [low, alternate, high])
    assert [item.id for item in await sql_match("50.00")] == [high.id]
    chosen = await require_admin_template_for_performance(
        w.db, admin=w.admin, template_id=alternate.id, performance_percentage=score
    )
    assert chosen.id == alternate.id
    default = await ReportCommentService.principal_default_for_performance(
        w.db, admin=w.admin, performance_percentage=score
    )
    assert default is not None and default.id == low.id

    fraction = await add("49.25", "49.75")
    assert await sql_match(score) == []
    assert not _principal_available(snapshot, [low, alternate, fraction, high])
    assert [item.id for item in await sql_match("49.50")] == [fraction.id]
    assert {item.id for item in await sql_match("49.00")} == {low.id, alternate.id}
