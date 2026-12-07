"""Verify principal comment provenance on regenerated PostgreSQL report snapshots."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.modules.report_cards.comment_models import CommentTemplate, CommentTemplateOwnerType
from app.modules.report_cards.comment_service import ReportCommentService
from app.modules.report_cards.models import ReportCard, ReportCardStatus
from app.modules.report_cards.principal_comment_policy import (
    refresh_principal_comment_for_performance,
)
from app.modules.report_cards.service import ReportCardService
from app.modules.student_academics.models import StudentAssessmentScore, StudentSubjectResult
from app.modules.tenant_admins.models import TenantAdmin
from tests.integration.tma.test_comment_authoritative_transactions import payload, seed_locked


@pytest.mark.parametrize("mode", ["bulk_draft", "published_revision", "bulk_published_revision"])
@pytest.mark.parametrize(
    "scenario", ["matching", "replacement", "no_matching", "manual", "absent"]
)
@pytest.mark.asyncio
async def test_regeneration_revalidates_principal_comment_provenance(tma_world, mode, scenario):
    w = tma_world
    student, _, _ = await seed_locked(w)
    context = dict(
        student_id=student.id,
        academic_session_id=w.session.id,
        academic_term_id=w.term.id,
    )

    def add_template(text, lower, upper):
        template = CommentTemplate(
            tenant_id=w.tenant.id,
            tenant_admin_id=w.admin.id,
            owner_type=CommentTemplateOwnerType.TENANT_ADMIN,
            text=text,
            minimum_score=Decimal(lower),
            maximum_score=Decimal(upper),
            is_default=True,
        )
        w.db.add(template)
        return template

    original = add_template(
        "Wording for the original range.", "70", "85" if scenario == "matching" else "79"
    )
    replacement = None
    if scenario in {"replacement", "manual", "absent"}:
        replacement = add_template("Wording for the corrected range.", "80", "100")
    await w.db.flush()
    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )
    if scenario == "manual":
        initial = {"principal_comment": original.text}
    elif scenario == "absent":
        initial = {}
    else:
        initial = {"principal_template_id": original.id}
    first = await ReportCardService.generate_for_student(w.db, w.admin, **context, **initial)
    if mode != "bulk_draft":
        await ReportCardService.publish(w.db, w.admin, first.id)

    old = await w.db.get(ReportCard, first.id, populate_existing=True)
    assert old is not None
    old.is_outdated = True
    subject_result = await w.db.scalar(
        select(StudentSubjectResult).where(StudentSubjectResult.student_id == student.id)
    )
    assert subject_result is not None
    score = await w.db.scalar(
        select(StudentAssessmentScore).where(
            StudentAssessmentScore.student_subject_result_id == subject_result.id
        )
    )
    assert score is not None
    score.score = Decimal("16")
    subject_result.total_score = Decimal("16")
    await w.db.flush()
    await ReportCommentService.save_teacher_comment(
        w.db, teacher=w.teachers[0], student_id=student.id, payload=payload(w), submit=True
    )

    if mode == "published_revision":
        revised = await ReportCardService.regenerate(w.db, w.admin, first.id)
    else:
        revised, refreshed = await ReportCardService.generate_or_refresh_for_student(
            w.db,
            w.admin,
            **context,
            expected_class_id=w.rooms[0].id,
            apply_default_principal_template=scenario == "absent",
        )
        assert refreshed == (mode == "bulk_draft")

    assert revised.average_score == Decimal("80")
    if scenario == "manual":
        assert revised.principal_comment == original.text
        assert revised.principal_comment_source_template_id is None
    elif scenario == "matching":
        assert revised.principal_comment == original.text
        assert revised.principal_comment_source_template_id == original.id
    elif scenario == "replacement" or (scenario == "absent" and mode == "bulk_published_revision"):
        assert replacement is not None
        assert revised.principal_comment == replacement.text
        assert revised.principal_comment_source_template_id == replacement.id
    else:
        assert revised.principal_comment is None
        assert revised.principal_comment_source_template_id is None

    if mode != "bulk_draft":
        await w.db.refresh(old)
        assert old.status == ReportCardStatus.PUBLISHED
        assert old.superseded_at is None
        assert old.average_score == Decimal("75")
        assert old.principal_comment == (None if scenario == "absent" else original.text)
        assert old.principal_comment_source_template_id == (
            None if scenario in {"manual", "absent"} else original.id
        )


@pytest.mark.asyncio
async def test_regeneration_does_not_expose_private_edits_by_another_admin(tma_world):
    w = tma_world
    other_admin = TenantAdmin(
        tenant_id=w.tenant.id, email=f"admin-{uuid4()}@example.com", password_hash="test-only"
    )
    source = CommentTemplate(
        tenant_id=w.tenant.id,
        tenant_admin_id=w.admin.id,
        owner_type=CommentTemplateOwnerType.TENANT_ADMIN,
        text="Previously published wording.",
        minimum_score=Decimal("70"),
        maximum_score=Decimal("85"),
        is_default=True,
    )
    w.db.add_all([other_admin, source])
    await w.db.flush()
    saved_text = source.text

    kwargs = dict(
        admin=other_admin,
        saved_text=saved_text,
        source_template_id=source.id,
        performance_percentage=Decimal("80"),
    )
    assert await refresh_principal_comment_for_performance(w.db, **kwargs) == (
        saved_text,
        source.id,
    )
    source.text = "Another admin's private edit."
    await w.db.flush()
    assert await refresh_principal_comment_for_performance(w.db, **kwargs) == (None, None)
